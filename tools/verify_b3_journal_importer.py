# -*- coding: utf-8 -*-
"""B3-A 集成验证：真实 importer.import_files 接入 ops_journal。

覆盖 BT-IMP-001 / BT-IMP-002 / BT-IMP-004：
- copy / 同卷 move / 跨盘 move 真实文件落定 + DB 登记 + 日志清理；
- 取消 / 重复执行 / 目标被外部占用 / DB 写入失败回滚；P1 回归（helper 内
  异常自持清理：rename/复制失败不泄漏 tmp/journal）；
- 崩溃注入（BaseException 模拟进程崩溃不触发清理）：dst 落定未写 DB、
  改名前/改名后、跨盘 move DB 后删源前、复制中 tmp 不完整 → reconcile 收敛/needs_user；
- IMP-002：add_photo 成功后 add_exif/鸟点/缩略图异常只记 warnings，不计 failed，
  added/new_ids/batches.count/DB 行一致；
- IMP-004：failures 含 path/stage/error/reason；
- 拍板 6.3：孤立纯 RAW 不入库；成对 JPG+RAW 配对后 batch count 与 DB 行一致。
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker, S, mkroot  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from app.db import Library  # noqa: E402
from app.core import importer  # noqa: E402
from app.core import db_reconcile  # noqa: E402
from app import media  # noqa: E402


class SimCrash(BaseException):
    """模拟进程崩溃：不是 Exception，不被业务 except 清理，文件/日志停留现场。"""


def make_jpg(path: Path, seed: int = 0):
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (40 + seed % 5, 30), (20 + seed * 7 % 200, 80, 140))
    im.save(str(path), "JPEG")


def new_lib(base, name):
    root = mkroot(os.path.join(base, name), "importer")
    lib = Library(root)
    lib.conn.execute(
        "INSERT INTO species(code,cn,en,sci) VALUES('sp1','TestBird','TestBird','Testus')")
    lib.conn.commit()
    return lib


def db_rows(root, sql, args=()):
    con = sqlite3.connect(str(Path(root) / "catalog.db"))
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


def journal_files(root):
    d = Path(root) / "ops_journal"
    return sorted(p.name for p in d.glob("*.json")) if d.is_dir() else []


def files_under(directory):
    directory = Path(directory)
    if not directory.is_dir():
        return []
    return [p for p in directory.rglob("*") if p.is_file()]


def tmp_residue(directory):
    directory = Path(directory)
    if not directory.is_dir():
        return []
    return [str(p.relative_to(directory)) for p in directory.rglob("*")
            if p.is_file() and (p.name.endswith(".tmp") or ".tmp" in p.name)]


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_b3_journal_importer")
    base = str(Path(base).resolve())
    os.makedirs(base, exist_ok=True)
    c = Checker("B3_JOURNAL_IMPORTER")

    # ================= I1: copy 正常导入（真实 import_files） =================
    lib = new_lib(base, "i1_copy")
    root = lib.root
    src = root.parent / "i1_src"
    make_jpg(src / "a.jpg", 1)
    dest = root.parent / "i1_dest"
    stats = importer.import_files(lib, [src / "a.jpg"], mode="copy",
                                  dest_root=dest)
    row = db_rows(root, "SELECT id,path,file_hash,batch_id FROM photos")[0]
    tgt = Path(row["path"])
    c.check("I1 copy: added=1 failed=0 failures/warnings empty; source intact; dst exists",
            stats["added"] == 1 and stats["failed"] == 0
            and stats["failures"] == [] and stats["warnings"] == []
            and (src / "a.jpg").exists() and tgt.exists()
            and tgt != (src / "a.jpg"))
    c.check("I1 copy: DB row hash=media.file_hash; batch count=1; journal removed; no tmp",
            row["file_hash"] == media.file_hash(tgt)
            and db_rows(root, "SELECT count FROM batches WHERE id=?",
                        (stats["batch_id"],))[0]["count"] == 1
            and journal_files(root) == [] and tmp_residue(dest) == [])
    lib.close()

    # ================= I2: 同卷 move 正常导入 =================
    lib = new_lib(base, "i2_move_same_vol")
    root = lib.root
    src = root.parent / "i2_src"
    make_jpg(src / "m.jpg", 2)
    dest = root.parent / "i2_dest"
    stats = importer.import_files(lib, [src / "m.jpg"], mode="move",
                                  dest_root=dest)
    row = db_rows(root, "SELECT path FROM photos")[0]
    tgt = Path(row["path"])
    c.check("I2 same-volume move: src moved to dst, DB registered, journal removed",
            stats["added"] == 1 and stats["failed"] == 0
            and not (src / "m.jpg").exists() and tgt.exists()
            and media.file_hash(tgt) == db_rows(
                root, "SELECT file_hash FROM photos")[0]["file_hash"]
            and journal_files(root) == [] and tmp_residue(dest) == [])
    lib.close()

    # ================= I3: 跨盘 move（真实 C:→D: 卷） =================
    cbase = Path(tempfile.mkdtemp(prefix="bt_b3_crossvol_"))
    try:
        lib = new_lib(base, "i3_move_cross_vol")
        root = lib.root
        diff_vol = os.stat(str(cbase)).st_dev != os.stat(str(root)).st_dev
        c.check("I3 cross-volume test source and library are on different volumes",
                diff_vol, "%s vs %s" % (os.stat(str(cbase)).st_dev,
                                        os.stat(str(root)).st_dev))
        csrc = cbase / "cross_src"
        make_jpg(csrc / "x.jpg", 3)
        dest = root.parent / "i3_dest"
        stats = importer.import_files(lib, [csrc / "x.jpg"], mode="move",
                                      dest_root=dest)
        row = db_rows(root, "SELECT path FROM photos")[0]
        tgt = Path(row["path"])
        c.check("I3 cross-volume move: copy->tmp->dst, DB inserted, src deleted, journal removed",
                diff_vol and stats["added"] == 1 and stats["failed"] == 0
                and not (csrc / "x.jpg").exists() and tgt.exists()
                and not (tgt.parent / ("." + tgt.name)).exists()
                and journal_files(root) == []
                and tmp_residue(dest) == [])
        lib.close()
    finally:
        shutil.rmtree(cbase, ignore_errors=True)

    # ================= I4: 取消 + 重复执行 =================
    lib = new_lib(base, "i4_cancel_dup")
    root = lib.root
    src = root.parent / "i4_src"
    make_jpg(src / "c1.jpg", 4)
    make_jpg(src / "c2.jpg", 5)
    dest = root.parent / "i4_dest"
    n = {"i": 0}

    def stop_after_one():
        n["i"] += 1
        return n["i"] > 1

    st1 = importer.import_files(lib, [src / "c1.jpg", src / "c2.jpg"],
                                mode="copy", dest_root=dest,
                                should_stop=stop_after_one)
    c.check("I4 cancel: stopped after 1 added; cancelled=True; source intact; no tmp/journal",
            st1["cancelled"] is True and st1["added"] == 1
            and st1["failed"] == 0 and (src / "c1.jpg").exists()
            and (src / "c2.jpg").exists()
            and journal_files(root) == [] and tmp_residue(dest) == [])
    st2 = importer.import_files(lib, [src / "c1.jpg", src / "c2.jpg"],
                                mode="copy", dest_root=dest)
    c.check("I4 repeat: already-copied file skipped as dup, second imported, no overwrite",
            st2["cancelled"] is False and st2["failed"] == 0
            and st2["skipped_dup"] == 1 and st2["added"] == 1
            and len(list(dest.rglob("*.jpg"))) == 2
            and journal_files(root) == [])
    lib.close()

    # ================= I5: 目标被外部占用（needs_user 保留现场） =================
    lib = new_lib(base, "i5_target_occupied")
    root = lib.root
    src = root.parent / "i5_src"
    make_jpg(src / "occ.jpg", 6)
    dest = root.parent / "i5_dest"
    orig_copy_dest = importer._copy_dest
    occupied = {}

    def racing_copy_dest(dest_root, f, dt):
        t = orig_copy_dest(dest_root, f, dt)
        t.write_bytes(b"EXTERNAL-OCCUPIED-CONTENT")
        occupied["t"] = t
        return t

    importer._copy_dest = racing_copy_dest
    try:
        st = importer.import_files(lib, [src / "occ.jpg"], mode="copy",
                                   dest_root=dest)
    finally:
        importer._copy_dest = orig_copy_dest
    jfs = journal_files(root)
    jdata = None
    if jfs:
        import json
        jdata = json.loads((Path(root) / "ops_journal" / jfs[0]).read_text(
            encoding="utf-8"))
    c.check("I5 external target occupied: added=0 failed=1, external untouched, no overwrite",
            st["added"] == 0 and st["failed"] == 1
            and len(st["failures"]) == 1
            and st["failures"][0]["stage"] == "file"
            and occupied["t"].read_bytes() == b"EXTERNAL-OCCUPIED-CONTENT"
            and not db_rows(root, "SELECT id FROM photos"))
    c.check("I5 target occupied: journal kept needs_user with verified owned tmp preserved",
            len(jfs) == 1 and jdata is not None
            and jdata["state"] == "needs_user"
            and jdata["entries"][0]["state"] == "needs_user"
            and "tmp_identity" in jdata["entries"][0]
            and Path(jdata["entries"][0]["tmp"]).exists())
    lib.close()

    # ================= I6: DB 写入失败 → 回滚文件/日志（copy + move） =========
    lib = new_lib(base, "i6_db_fail_copy")
    root = lib.root
    src = root.parent / "i6_src"
    make_jpg(src / "dbf.jpg", 7)
    dest = root.parent / "i6_dest"
    orig_add = lib.add_photo

    def fail_add(*a, **k):
        raise RuntimeError("simulated add_photo failure")

    lib.add_photo = fail_add
    try:
        st = importer.import_files(lib, [src / "dbf.jpg"], mode="copy",
                                   dest_root=dest)
    finally:
        lib.add_photo = orig_add
    c.check("I6 copy DB failure: failed=1 stage=db, source intact, no orphan dst/tmp/journal",
            st["added"] == 0 and st["failed"] == 1
            and len(st["failures"]) == 1 and st["failures"][0]["stage"] == "db"
            and st["failures"][0]["error"] == "RuntimeError"
            and (src / "dbf.jpg").exists()
            and journal_files(root) == []
            and files_under(dest) == [])
    c.check("I6 copy DB failure: no photos row, journal removed, batch count=0",
            not db_rows(root, "SELECT id FROM photos")
            and journal_files(root) == []
            and db_rows(root, "SELECT count FROM batches")[0]["count"] == 0)
    lib.close()

    lib = new_lib(base, "i6b_db_fail_move")
    root = lib.root
    src = root.parent / "i6b_src"
    make_jpg(src / "dbm.jpg", 8)
    dest = root.parent / "i6b_dest"
    orig_add = lib.add_photo
    lib.add_photo = fail_add
    try:
        st = importer.import_files(lib, [src / "dbm.jpg"], mode="move",
                                   dest_root=dest)
    finally:
        lib.add_photo = orig_add
    c.check("I6b same-volume move DB failure: target rolled back to source, no orphan/journal",
            st["added"] == 0 and st["failed"] == 1
            and st["failures"][0]["stage"] == "db"
            and (src / "dbm.jpg").exists()
            and not (src / "dbm.jpg").read_bytes() == b""
            and journal_files(root) == []
            and not db_rows(root, "SELECT id FROM photos")
            and files_under(dest) == [])
    lib.close()

    # ================= I7: P1 回归（复制失败 / 改名失败自持清理） =================
    lib = new_lib(base, "i7_copy_fail")
    root = lib.root
    src = root.parent / "i7_src"
    make_jpg(src / "cf.jpg", 9)
    dest = root.parent / "i7_dest"
    orig_copy = importer._copy_file_to_fd

    def partial_fail(srcp, fd):
        os.write(fd, b"PARTIAL")
        raise OSError(28, "simulated disk full")

    importer._copy_file_to_fd = partial_fail
    try:
        st = importer.import_files(lib, [src / "cf.jpg"], mode="copy",
                                   dest_root=dest)
    finally:
        importer._copy_file_to_fd = orig_copy
    c.check("I7 copy failure (P1): helper aborts internally; tmp/journal cleaned; failure detail",
            st["added"] == 0 and st["failed"] == 1
            and len(st["failures"]) == 1
            and st["failures"][0]["stage"] == "file"
            and "disk full" in st["failures"][0]["reason"]
            and (src / "cf.jpg").exists()
            and journal_files(root) == [] and tmp_residue(dest) == []
            and not db_rows(root, "SELECT id FROM photos"))
    lib.close()

    lib = new_lib(base, "i7b_rename_fail")
    root = lib.root
    src = root.parent / "i7b_src"
    make_jpg(src / "rf.jpg", 10)
    dest = root.parent / "i7b_dest"
    orig_rename_verified = importer.J.rename_file_verified

    def fail_rename(*a, **k):
        raise OSError(5, "simulated rename failure")

    importer.J.rename_file_verified = fail_rename
    try:
        st = importer.import_files(lib, [src / "rf.jpg"], mode="copy",
                                   dest_root=dest)
    finally:
        importer.J.rename_file_verified = orig_rename_verified
    c.check("I7b rename failure (P1): helper aborts internally; owned tmp cleaned; journal removed",
            st["added"] == 0 and st["failed"] == 1
            and len(st["failures"]) == 1
            and st["failures"][0]["stage"] == "file"
            and "rename failure" in st["failures"][0]["reason"]
            and (src / "rf.jpg").exists()
            and journal_files(root) == [] and tmp_residue(dest) == []
            and files_under(dest) == [])
    lib.close()

    # ================= I8: 崩溃注入 + reconcile 收敛 =================
    # I8a: copy tmp→dst 完成后、DB 写入前崩溃（BaseException 不触发清理）
    lib = new_lib(base, "i8a_crash_before_db")
    root = lib.root
    src = root.parent / "i8a_src"
    make_jpg(src / "cb.jpg", 11)
    dest = root.parent / "i8a_dest"
    orig_add = lib.add_photo

    def crash_add(*a, **k):
        raise SimCrash("crash before DB insert")

    lib.add_photo = crash_add
    try:
        try:
            importer.import_files(lib, [src / "cb.jpg"], mode="copy",
                                  dest_root=dest)
            crashed = False
        except SimCrash:
            crashed = True
    finally:
        lib.add_photo = orig_add
    jf = journal_files(root)
    lib.close()
    rinfo = db_reconcile.reconcile_ops_journal(root)
    rows = db_rows(root, "SELECT path,file_hash FROM photos")
    c.check("I8a crash before DB insert: journal/dst persisted for recovery; reconcile converges",
            crashed and len(jf) == 1
            and rinfo.get("converged") is True and rinfo.get("ok") is True
            and not rinfo.get("needs_user")
            and len(rows) == 1 and Path(rows[0]["path"]).exists()
            and rows[0]["file_hash"] == media.file_hash(rows[0]["path"])
            and (src / "cb.jpg").exists()
            and journal_files(root) == [])

    # I8b: tmp→dst 改名完成后、日志 final_identity 写入前崩溃
    lib = new_lib(base, "i8b_crash_after_rename")
    root = lib.root
    src = root.parent / "i8b_src"
    make_jpg(src / "cr.jpg", 12)
    dest = root.parent / "i8b_dest"
    orig_verify_final = importer.J.verify_and_record_final

    def crash_verify_final(*a, **k):
        raise SimCrash("crash after rename before journal final_identity")

    importer.J.verify_and_record_final = crash_verify_final
    try:
        try:
            importer.import_files(lib, [src / "cr.jpg"], mode="copy",
                                  dest_root=dest)
            crashed = False
        except SimCrash:
            crashed = True
    finally:
        importer.J.verify_and_record_final = orig_verify_final
    jfs = journal_files(root)
    jstate = None
    if jfs:
        import json
        jstate = json.loads((Path(root) / "ops_journal" / jfs[0]).read_text(
            encoding="utf-8"))["entries"][0]["state"]
    lib.close()
    rinfo = db_reconcile.reconcile_ops_journal(root)
    rows = db_rows(root, "SELECT path,file_hash FROM photos")
    c.check("I8b crash after tmp->dst rename before journal update: state tmp_ready; reconcile inserts DB",
            crashed and jstate == "tmp_ready"
            and rinfo.get("converged") is True
            and len(rows) == 1 and Path(rows[0]["path"]).exists()
            and rows[0]["file_hash"] == media.file_hash(rows[0]["path"])
            and journal_files(root) == [])

    # I8c: 跨盘 move DB 写入后、删源前崩溃（第二崩溃窗口）
    cbase2 = Path(tempfile.mkdtemp(prefix="bt_b3_crossvol2_"))
    try:
        lib = new_lib(base, "i8c_crash_before_src_delete")
        root = lib.root
        make_jpg(cbase2 / "cm.jpg", 13)
        dest = root.parent / "i8c_dest"
        orig_del = importer.J.delete_verified_source

        def crash_del(*a, **k):
            raise SimCrash("crash after DB insert before delete_verified_source")

        importer.J.delete_verified_source = crash_del
        try:
            try:
                importer.import_files(lib, [cbase2 / "cm.jpg"], mode="move",
                                      dest_root=dest)
                crashed = False
            except SimCrash:
                crashed = True
        finally:
            importer.J.delete_verified_source = orig_del
        src_still = (cbase2 / "cm.jpg").exists()
        lib.close()
        rinfo = db_reconcile.reconcile_ops_journal(root)
        rows = db_rows(root, "SELECT path FROM photos")
        c.check("I8c cross-volume move crash after DB before src delete: recovery deletes verified src",
                crashed and src_still and len(rows) == 1
                and Path(rows[0]["path"]).exists()
                and not (cbase2 / "cm.jpg").exists()
                and rinfo.get("converged") is True
                and journal_files(root) == [])
    finally:
        shutil.rmtree(cbase2, ignore_errors=True)

    # I8d: 复制中崩溃，tmp 内容不完整 → reconcile needs_user 保留现场
    lib = new_lib(base, "i8d_crash_partial_tmp")
    root = lib.root
    src = root.parent / "i8d_src"
    make_jpg(src / "pt.jpg", 14)
    dest = root.parent / "i8d_dest"
    orig_copy = importer._copy_file_to_fd

    def crash_partial(srcp, fd):
        os.write(fd, b"INCOMPLETE")
        raise SimCrash("crash mid-copy")

    importer._copy_file_to_fd = crash_partial
    try:
        try:
            importer.import_files(lib, [src / "pt.jpg"], mode="copy",
                                  dest_root=dest)
            crashed = False
        except SimCrash:
            crashed = True
    finally:
        importer._copy_file_to_fd = orig_copy
    jf = journal_files(root)
    jdata = None
    if jf:
        import json
        jdata = json.loads((Path(root) / "ops_journal" / jf[0]).read_text(
            encoding="utf-8"))
    tmp_path = Path(jdata["entries"][0]["tmp"]) if jdata else None
    lib.close()
    rinfo = db_reconcile.reconcile_ops_journal(root)
    c.check("I8d mid-copy crash leaves partial owned tmp: reconcile needs_user, preserves tmp/journal",
            crashed and len(jf) == 1 and tmp_path is not None and tmp_path.exists()
            and tmp_path.read_bytes() == b"INCOMPLETE"
            and rinfo.get("converged") is False
            and len(rinfo.get("needs_user") or []) >= 1
            and journal_files(root) == jf
            and not db_rows(root, "SELECT id FROM photos")
            and (src / "pt.jpg").exists()
            and not [p for p in files_under(dest) if p.suffix.lower() == ".jpg"])

    # ================= I9: IMP-002 入库成功后后处理失败只记 warnings =========
    lib = new_lib(base, "i9_imp002_postprocess")
    root = lib.root
    src = root.parent / "i9_src"
    make_jpg(src / "pp.jpg", 15)
    dest = root.parent / "i9_dest"
    orig_add_exif = lib.add_exif
    orig_set_spot = lib.set_photo_spot
    orig_thumb = importer.ensure_thumbnail

    def bad_exif(*a, **k):
        raise RuntimeError("exif boom")

    def bad_spot(*a, **k):
        raise RuntimeError("spot boom")

    def bad_thumb(*a, **k):
        raise RuntimeError("thumb boom")

    lib.add_exif = bad_exif
    lib.set_photo_spot = bad_spot
    importer.ensure_thumbnail = bad_thumb
    try:
        st = importer.import_files(lib, [src / "pp.jpg"], mode="copy",
                                   dest_root=dest, spot_id=1)
    finally:
        lib.add_exif = orig_add_exif
        lib.set_photo_spot = orig_set_spot
        importer.ensure_thumbnail = orig_thumb
    rows = db_rows(root, "SELECT id,path,batch_id FROM photos")
    warn_stages = sorted(w["stage"] for w in st["warnings"])
    c.check("I9 IMP-002: photo counted as added, not failed; failures empty; warnings have exif/spot/thumbnail",
            st["added"] == 1 and st["failed"] == 0 and st["failures"] == []
            and len(st["new_ids"]) == 1
            and warn_stages == ["exif", "spot", "thumbnail"]
            and len(rows) == 1 and rows[0]["id"] == st["new_ids"][0]
            and all("path" in w and "reason" in w and "error" in w
                    for w in st["warnings"]))
    c.check("I9 IMP-002: DB row/batch count consistent; new_ids includes inserted; sidecar dirty set",
            len(rows) == 1 and rows[0]["batch_id"] == st["batch_id"]
            and db_rows(root, "SELECT count FROM batches WHERE id=?",
                        (st["batch_id"],))[0]["count"] == 1
            and lib.sidecar_dirty_count() > 0
            and journal_files(root) == [])
    lib.close()

    # ================= I10: IMP-004 失败明细 path/stage/error/reason =========
    lib = new_lib(base, "i10_imp004_details")
    root = lib.root
    missing = root.parent / "i10_missing" / "nope.jpg"
    st = importer.import_files(lib, [missing], mode="ref")
    d = st["failures"][0] if st["failures"] else {}
    c.check("I10 IMP-004 missing file: failure detail has path/stage/error/reason",
            st["added"] == 0 and st["failed"] == 1 and len(st["failures"]) == 1
            and d.get("path") == str(missing.resolve())
            and d.get("stage") == "read"
            and d.get("error") == "FileNotFoundError"
            and bool(d.get("reason"))
            and journal_files(root) == [])
    src = root.parent / "i10_src"
    make_jpg(src / "p.jpg", 16)
    orig_copy_dest = importer._copy_dest

    def denied(*a, **k):
        raise PermissionError("dest denied")

    importer._copy_dest = denied
    try:
        st2 = importer.import_files(lib, [src / "p.jpg"], mode="copy",
                                    dest_root=root.parent / "i10_dest")
    finally:
        importer._copy_dest = orig_copy_dest
    d2 = st2["failures"][0] if st2["failures"] else {}
    c.check("I10 IMP-004 prepare failure: path/stage/reason populated; no journal/target",
            st2["added"] == 0 and st2["failed"] == 1
            and d2.get("path") == str((src / "p.jpg").resolve())
            and d2.get("stage") == "prepare"
            and d2.get("error") == "PermissionError"
            and "denied" in d2.get("reason", "")
            and journal_files(root) == [])
    lib.close()

    # ================= I11: 拍板 6.3 纯 RAW 跳过 + 成对导入 batch count =====
    lib = new_lib(base, "i11_raw_pair_policy")
    root = lib.root
    pair_dir = root.parent / "i11_pair"
    make_jpg(pair_dir / "orphan.arw", 17)
    st = importer.import_files(lib, [pair_dir / "orphan.arw"], mode="ref")
    c.check("I11 pure RAW without same-name JPG skipped (not added, no photos row)",
            st["added"] == 0 and len(st["pure_raw_skipped"]) == 1
            and not db_rows(root, "SELECT id FROM photos"))
    make_jpg(pair_dir / "p.jpg", 18)
    make_jpg(pair_dir / "p.dng", 19)
    st2 = importer.import_files(lib, [pair_dir / "p.jpg", pair_dir / "p.dng"],
                                mode="ref")
    rows = db_rows(root, "SELECT id,path,raw_path FROM photos")
    cnt = db_rows(root, "SELECT count FROM batches WHERE id=?",
                  (st2["batch_id"],))[0]["count"]
    c.check("I11 paired JPG+RAW: added=2 pairs=1, one DB row with raw_path; batch count == actual rows",
            st2["added"] == 2 and st2["failed"] == 0
            and st2.get("pairs") == 1 and len(rows) == 1
            and rows[0]["raw_path"] == str((pair_dir / "p.dng").resolve())
            and cnt == 1
            and journal_files(root) == [])
    lib.close()

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
