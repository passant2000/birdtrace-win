# -*- coding: utf-8 -*-
"""B3-A 集成验证：真实 exporter（rename_batch / copy_export）接入 ops_journal。

覆盖 BT-EXP-001 / BT-EXP-002：
- rename_batch 真实 plan_ops→execute_plan→apply_rename_to_db：直接改名、两阶段
  换名、日志字段（expected_hash/db_file_hash/src_identity/final_identity）、DB
  旧值条件、目标冲突 needs_user、源被外部修改拒绝改名；
- 崩溃注入 + reconcile：改名完成后日志未更新、两阶段 phase1 完成后崩溃（换名
  环恢复）、DB 更新旧值条件不匹配；
- copy_export：正常 part 独占创建/fsync/无覆盖落定 final/无半成品；目标被外部
  占用；复制失败清理；part 独占冲突；崩溃（part 就绪未落定 / 复制中 / final
  改名后日志未更新）后 reconcile hash/身份校验收敛。
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker, S, mkroot  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from app.db import Library  # noqa: E402
from app.core import exporter, ops_journal as J  # noqa: E402
from app.core import db_reconcile  # noqa: E402
from app import media  # noqa: E402


class SimCrash(BaseException):
    pass


def make_jpg(path: Path, seed: int = 0, payload: bytes | None = None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if payload is not None:
        path.write_bytes(payload)
        return
    im = Image.new("RGB", (40 + seed % 5, 30), (30 + seed * 11 % 180, 90, 120))
    im.save(str(path), "JPEG")


def new_lib(base, name):
    root = mkroot(os.path.join(base, name), "exporter")
    lib = Library(root)
    lib.conn.execute(
        "INSERT INTO species(code,cn,en,sci) VALUES('sp1','TestBird','TestBird','Testus')")
    lib.conn.commit()
    return lib


def add_photo(lib, path: Path, seed=0, ts="2026-05-01 08:00:00",
              code="sp1", payload=None):
    make_jpg(path, seed, payload=payload)
    p = path.resolve()
    fh = media.file_hash(p)
    pid = lib.add_photo(str(p), fh, p.stat().st_size, p.stat().st_mtime,
                        p and 40, 30, 0)
    lib.conn.execute(
        "INSERT OR REPLACE INTO exif(photo_id,dt_original) VALUES(?,?)",
        (pid, ts))
    lib.add_records(pid, [{"species_code": code, "confidence": 0.9}])
    lib.conn.commit()
    return pid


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


def read_journal(root, name):
    return json.loads((Path(root) / "ops_journal" / name).read_text(
        encoding="utf-8"))


def files_under(directory):
    directory = Path(directory)
    if not directory.is_dir():
        return []
    return [p for p in directory.rglob("*") if p.is_file()]


def parts_under(directory):
    return [p for p in files_under(directory) if ".btpart-" in p.name]


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_b3_journal_exporter")
    base = str(Path(base).resolve())
    os.makedirs(base, exist_ok=True)
    c = Checker("B3_JOURNAL_EXPORTER")

    # ================= E1: rename_batch 直接改名（真实入口） =================
    lib = new_lib(base, "e1_rename_direct")
    root = lib.root
    src = root.parent / "e1_src"
    p1 = src / "old1.jpg"
    p2 = src / "old2.jpg"
    id1 = add_photo(lib, p1, 1, ts="2026-05-01 08:00:00")
    id2 = add_photo(lib, p2, 2, ts="2026-05-02 08:00:00")
    old_hash1 = media.file_hash(p1.resolve())
    rows = exporter.select_range(lib)
    plan = exporter.plan_ops(rows, None, naming="date_name")
    c.check("E1 plan_ops: 2 rename ops carry _lib_root and photo_id",
            len(plan["ops"]) == 2 and plan["errors"] == []
            and all(o.get("_lib_root") == str(root)
                    and o.get("photo_id") is not None for o in plan["ops"]))
    res = exporter.execute_plan(plan["ops"], action="rename")
    jf = journal_files(root)
    c.check("E1 execute_plan rename: done=2 failed=0; files renamed; journal files_done",
            len(res["done"]) == 2 and res["failed"] == [] and len(jf) == 1)
    jd = read_journal(root, jf[0]) if jf else {}
    e0 = jd.get("entries", [{}])[0] if jd else {}
    new_p1 = Path(plan["ops"][0]["dst"])
    c.check("E1 journal contract: op_type rename_batch/files_done; entries dst_renamed with hashes/identities",
            jd.get("op_type") == "rename_batch"
            and jd.get("state") == "files_done"
            and len(jd.get("entries", [])) == 2
            and all(e.get("state") == "dst_renamed" for e in jd.get("entries", []))
            and len(e0.get("expected_hash", "")) == 64
            and len(e0.get("db_file_hash", "")) == 40
            and "src_identity" in e0 and "final_identity" in e0
            and e0.get("db_file_hash") == media.file_hash(new_p1))
    c.check("E1 before DB apply: files renamed, DB paths still old",
            new_p1.exists() and not p1.exists()
            and db_rows(root, "SELECT path FROM photos WHERE id=?", (id1,))[0]["path"] == str(p1.resolve()))
    n = exporter.apply_rename_to_db(lib, res["done"])
    r1 = db_rows(root, "SELECT path,file_hash FROM photos WHERE id=?", (id1,))[0]
    r2 = db_rows(root, "SELECT path,file_hash FROM photos WHERE id=?", (id2,))[0]
    c.check("E1 apply_rename_to_db: DB paths updated old-value condition; hash unchanged; journal removed",
            n == 2 and Path(r1["path"]).exists() and Path(r2["path"]).exists()
            and r1["path"] == str(Path(plan["ops"][0]["dst"]))
            and r2["path"] == str(Path(plan["ops"][1]["dst"]))
            and r1["file_hash"] == media.file_hash(Path(r1["path"]))
            and r1["file_hash"] == old_hash1
            and journal_files(root) == [])
    lib.close()

    # ================= E2: rename_batch 两阶段换名（A↔B） =================
    lib = new_lib(base, "e2_rename_two_phase_swap")
    root = lib.root
    src = root.parent / "e2_src"
    n1 = "2026-05-01_TestBird_0002.jpg"
    n2 = "2026-05-01_TestBird_0001.jpg"
    pa = src / n1
    pb = src / n2
    make_jpg(pa, 21)
    make_jpg(pb, 22)
    ida = lib.add_photo(str(pa.resolve()), media.file_hash(pa),
                        pa.stat().st_size, pa.stat().st_mtime, 40, 30, 0)
    lib.conn.execute("INSERT OR REPLACE INTO exif(photo_id,dt_original) VALUES(?,?)",
                     (ida, "2026-05-01 08:00:00"))
    lib.add_records(ida, [{"species_code": "sp1", "confidence": 0.9}])
    idb = lib.add_photo(str(pb.resolve()), media.file_hash(pb),
                        pb.stat().st_size, pb.stat().st_mtime, 40, 30, 0)
    lib.conn.execute("INSERT OR REPLACE INTO exif(photo_id,dt_original) VALUES(?,?)",
                     (idb, "2026-05-01 08:00:01"))
    lib.add_records(idb, [{"species_code": "sp1", "confidence": 0.9}])
    lib.conn.commit()
    ha, hb = media.file_hash(pa), media.file_hash(pb)
    # 换名计划（A↔B）：与 exporter 旧 verify_export 的 ops_swap 同结构，
    # 带真实库根/照片 id 以覆盖真实 rename_batch 两阶段写入端与 DB 收尾
    plan = {"ops": [
        {"src": str(pa.resolve()), "dst": str(pb.resolve()),
         "pair": False, "photo_id": ida, "_lib_root": str(root)},
        {"src": str(pb.resolve()), "dst": str(pa.resolve()),
         "pair": False, "photo_id": idb, "_lib_root": str(root)},
    ]}
    swap_ok = (len(plan["ops"]) == 2
               and os.path.normcase(plan["ops"][0]["dst"]) == os.path.normcase(str(pb.resolve()))
               and os.path.normcase(plan["ops"][1]["dst"]) == os.path.normcase(str(pa.resolve())))
    res = exporter.execute_plan(plan["ops"], action="rename")
    jf = journal_files(root)
    jd = read_journal(root, jf[0]) if jf else {}
    c.check("E2 two-phase swap: plan reverses names; journal uses tmp + dst_renamed for both",
            swap_ok and len(res["done"]) == 2 and res["failed"] == []
            and len(jf) == 1
            and all(e.get("state") == "dst_renamed"
                    and "tmp" in e and "tmp_identity" in e
                    for e in jd.get("entries", [])))
    n = exporter.apply_rename_to_db(lib, res["done"])
    ra = db_rows(root, "SELECT path,file_hash FROM photos WHERE id=?", (ida,))[0]
    rb = db_rows(root, "SELECT path,file_hash FROM photos WHERE id=?", (idb,))[0]
    c.check("E2 two-phase swap applied: contents swapped to match each DB row; unique path safe; journal removed",
            n == 2
            and Path(ra["path"]).name == "2026-05-01_TestBird_0001.jpg"
            and Path(rb["path"]).name == "2026-05-01_TestBird_0002.jpg"
            and media.file_hash(ra["path"]) == ha == ra["file_hash"]
            and media.file_hash(rb["path"]) == hb == rb["file_hash"]
            and journal_files(root) == [] and parts_under(src) == [])
    lib.close()

    # ================= E3: 目标被外部占用 → needs_user 保留 =================
    lib = new_lib(base, "e3_rename_target_occupied")
    root = lib.root
    src = root.parent / "e3_src"
    p = src / "old.jpg"
    pid = add_photo(lib, p, 31, ts="2026-05-01 08:00:00")
    rows = exporter.select_range(lib)
    plan = exporter.plan_ops(rows, None, naming="date_name")
    dst = Path(plan["ops"][0]["dst"])
    dst.write_bytes(b"EXTERNAL-DST-CONTENT")
    res = exporter.execute_plan(plan["ops"], action="rename")
    jf = journal_files(root)
    jd = read_journal(root, jf[0]) if jf else {}
    tmp_kept = Path(jd["entries"][0].get("tmp", "")) if jd else None
    c.check("E3 target occupied: failed=1, external dst untouched, source preserved in owned tmp, journal kept for recovery",
            res["done"] == [] and len(res["failed"]) == 1
            and "destination exists" in res["failed"][0]["error"]
            and dst.read_bytes() == b"EXTERNAL-DST-CONTENT"
            and not p.exists()
            and tmp_kept is not None and tmp_kept.exists()
            and len(jf) == 1
            and jd.get("state") not in ("done", "finished")
            and jd["entries"][0]["state"] == "tmp_renamed"
            and "tmp_identity" in jd["entries"][0]
            and db_rows(root, "SELECT path FROM photos WHERE id=?", (pid,))[0]["path"] == str(p.resolve()))
    rinfo = db_reconcile.reconcile_ops_journal(root)
    c.check("E3 recovery on target conflict: needs_user, converged False, journal preserved",
            rinfo.get("converged") is False
            and len(rinfo.get("needs_user") or []) >= 1
            and journal_files(root) == jf)
    lib.close()

    # ================= E4: 源被外部修改 → 不改名 =================
    lib = new_lib(base, "e4_rename_source_modified")
    root = lib.root
    src = root.parent / "e4_src"
    p = src / "old.jpg"
    pid = add_photo(lib, p, 41, ts="2026-05-01 08:00:00")
    rows = exporter.select_range(lib)
    plan = exporter.plan_ops(rows, None, naming="date_name")
    make_jpg(p, 42)          # 外部修改内容（媒体指纹变化）
    res = exporter.execute_plan(plan["ops"], action="rename")
    dst = Path(plan["ops"][0]["dst"])
    c.check("E4 source externally modified: failed, no rename, no journal, DB unchanged",
            res["done"] == [] and len(res["failed"]) == 1
            and "externally modified" in res["failed"][0]["error"]
            and p.exists() and not dst.exists()
            and journal_files(root) == []
            and db_rows(root, "SELECT path FROM photos WHERE id=?", (pid,))[0]["path"] == str(p.resolve()))
    lib.close()

    # ================= E5: rename 改名后日志未更新崩溃 → reconcile =========
    lib = new_lib(base, "e5_rename_crash_after_file")
    root = lib.root
    src = root.parent / "e5_src"
    p = src / "old.jpg"
    pid = add_photo(lib, p, 51, ts="2026-05-01 08:00:00")
    rows = exporter.select_range(lib)
    plan = exporter.plan_ops(rows, None, naming="date_name")
    dst = Path(plan["ops"][0]["dst"])
    orig_vf = J.verify_and_record_final

    def crash_vf(*a, **k):
        raise SimCrash("crash after rename before final_identity")

    J.verify_and_record_final = crash_vf
    try:
        try:
            exporter.execute_plan(plan["ops"], action="rename")
            crashed = False
        except SimCrash:
            crashed = True
    finally:
        J.verify_and_record_final = orig_vf
    jf = journal_files(root)
    c.check("E5 rename crash after file rename: dst exists, src gone, journal kept verified, DB old",
            crashed and len(jf) == 1 and dst.exists() and not p.exists()
            and db_rows(root, "SELECT path FROM photos WHERE id=?", (pid,))[0]["path"] == str(p.resolve()))
    lib.close()
    rinfo = db_reconcile.reconcile_ops_journal(root)
    r = db_rows(root, "SELECT path FROM photos WHERE id=?", (pid,))[0]
    c.check("E5 recovery: dst identity==src_identity+hash verified; DB path updated; journal removed",
            rinfo.get("converged") is True and r["path"] == str(dst)
            and journal_files(root) == [])

    # ================= E6: 两阶段 phase1 完成后崩溃恢复 =================
    lib = new_lib(base, "e6_rename_two_phase_crash")
    root = lib.root
    src = root.parent / "e6_src"
    p1 = src / "2026-05-01_TestBird_0002.jpg"
    p2 = src / "2026-05-01_TestBird_0001.jpg"
    make_jpg(p1, 61)
    make_jpg(p2, 62)
    id1 = lib.add_photo(str(p1.resolve()), media.file_hash(p1),
                        p1.stat().st_size, p1.stat().st_mtime, 40, 30, 0)
    lib.conn.execute("INSERT OR REPLACE INTO exif(photo_id,dt_original) VALUES(?,?)",
                     (id1, "2026-05-01 08:00:00"))
    lib.add_records(id1, [{"species_code": "sp1", "confidence": 0.9}])
    id2 = lib.add_photo(str(p2.resolve()), media.file_hash(p2),
                        p2.stat().st_size, p2.stat().st_mtime, 40, 30, 0)
    lib.conn.execute("INSERT OR REPLACE INTO exif(photo_id,dt_original) VALUES(?,?)",
                     (id2, "2026-05-01 08:00:01"))
    lib.add_records(id2, [{"species_code": "sp1", "confidence": 0.9}])
    lib.conn.commit()
    h1, h2 = media.file_hash(p1), media.file_hash(p2)
    plan = {"ops": [
        {"src": str(p1.resolve()), "dst": str(p2.resolve()),
         "pair": False, "photo_id": id1, "_lib_root": str(root)},
        {"src": str(p2.resolve()), "dst": str(p1.resolve()),
         "pair": False, "photo_id": id2, "_lib_root": str(root)},
    ]}
    orig_rfv = J.rename_file_verified

    def crash_phase2(*a, **k):
        raise SimCrash("crash before phase2 rename")

    J.rename_file_verified = crash_phase2
    try:
        try:
            exporter.execute_plan(plan["ops"], action="rename")
            crashed = False
        except SimCrash:
            crashed = True
    finally:
        J.rename_file_verified = orig_rfv
    jf = journal_files(root)
    jd = read_journal(root, jf[0]) if jf else {}
    tmp_files = [e.get("tmp") for e in jd.get("entries", [])]
    c.check("E6 two-phase phase1 crash: both entries tmp_renamed; src/dst absent; tmp files present; DB old",
            crashed and len(jf) == 1
            and all(e.get("state") == "tmp_renamed" for e in jd.get("entries", []))
            and all(t and Path(t).exists() for t in tmp_files)
            and not p1.exists() and not p2.exists()
            and db_rows(root, "SELECT path FROM photos WHERE id=?", (id1,))[0]["path"] == str(p1.resolve()))
    lib.close()
    rinfo = db_reconcile.reconcile_ops_journal(root)
    r1 = db_rows(root, "SELECT path FROM photos WHERE id=?", (id1,))[0]
    r2 = db_rows(root, "SELECT path FROM photos WHERE id=?", (id2,))[0]
    c.check("E6 recovery: tmp->dst for both + cycle DB path swap converges; contents follow ids; journal removed",
            rinfo.get("converged") is True
            and Path(r1["path"]).name == "2026-05-01_TestBird_0001.jpg"
            and Path(r2["path"]).name == "2026-05-01_TestBird_0002.jpg"
            and media.file_hash(r1["path"]) == h1
            and media.file_hash(r2["path"]) == h2
            and journal_files(root) == [])

    # ================= E7: DB 旧值条件不匹配不覆盖 =================
    lib = new_lib(base, "e7_rename_db_old_condition")
    root = lib.root
    src = root.parent / "e7_src"
    p = src / "old.jpg"
    pid = add_photo(lib, p, 71, ts="2026-05-01 08:00:00")
    rows = exporter.select_range(lib)
    plan = exporter.plan_ops(rows, None, naming="date_name")
    dst = Path(plan["ops"][0]["dst"])
    res = exporter.execute_plan(plan["ops"], action="rename")
    lib.conn.execute("UPDATE photos SET path=? WHERE id=?",
                     (str(src / "externally-changed.jpg"), pid))
    lib.conn.commit()
    n = exporter.apply_rename_to_db(lib, res["done"])
    row = db_rows(root, "SELECT path FROM photos WHERE id=?", (pid,))[0]
    c.check("E7 apply DB old-value mismatch: row not overwritten, n=0, journal retained",
            n == 0 and row["path"] == str(src / "externally-changed.jpg")
            and dst.exists() and journal_files(root) != [])
    lib.close()

    # ================= E8: copy_export 正常 + fsync + part 无最终半成品 =====
    lib = new_lib(base, "e8_copy_export")
    root = lib.root
    src = root.parent / "e8_src"
    p = src / "a.jpg"
    pid = add_photo(lib, p, 81, ts="2026-05-01 08:00:00")
    rows = exporter.select_range(lib)
    out = root.parent / "e8_out"
    plan = exporter.plan_ops(rows, out, hierarchy="flat", naming="date_name")
    dst = Path(plan["ops"][0]["dst"])
    fsync_calls = {"n": 0}
    orig_fsync = os.fsync

    def spy_fsync(fd):
        fsync_calls["n"] += 1
        return orig_fsync(fd)

    os.fsync = spy_fsync
    try:
        res = exporter.execute_plan(plan["ops"], action="copy")
    finally:
        os.fsync = orig_fsync
    c.check("E8 copy_export: done=1 failed=0; final complete/no part/journal; src intact; fsync invoked",
            len(res["done"]) == 1 and res["failed"] == []
            and dst.exists() and dst.read_bytes() == p.read_bytes()
            and p.exists() and parts_under(out) == []
            and journal_files(root) == [] and fsync_calls["n"] > 0)
    lib.close()

    # ================= E9: copy_export part 独占创建冲突不覆盖 ==============
    lib = new_lib(base, "e9_copy_part_conflict")
    root = lib.root
    src = root.parent / "e9_src"
    p = src / "a.jpg"
    pid = add_photo(lib, p, 91, ts="2026-05-01 08:00:00")
    rows = exporter.select_range(lib)
    out = root.parent / "e9_out"
    plan = exporter.plan_ops(rows, out, hierarchy="flat", naming="date_name")
    dst = Path(plan["ops"][0]["dst"])
    orig_new_id = J.new_op_id

    def fixed_op_id(op_type):
        return "copy-export-fixed"

    J.new_op_id = fixed_op_id
    try:
        part = dst.with_name(".%s.btpart-copy-export-fixed-0" % dst.name)
        part.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(b"EXTERNAL-PART-CONTENT")
        res = exporter.execute_plan(plan["ops"], action="copy")
    finally:
        J.new_op_id = orig_new_id
    jf = journal_files(root)
    jd = read_journal(root, jf[0]) if jf else {}
    c.check("E9 copy part exclusive conflict: external part untouched, final absent, journal needs_user",
            res["done"] == [] and len(res["failed"]) == 1
            and part.read_bytes() == b"EXTERNAL-PART-CONTENT"
            and not dst.exists() and len(jf) == 1
            and jd.get("state") == "needs_user"
            and jd["entries"][0]["state"] == "needs_user")
    lib.close()

    # ================= E10: copy_export 目标被外部占用 =================
    lib = new_lib(base, "e10_copy_target_occupied")
    root = lib.root
    src = root.parent / "e10_src"
    p = src / "a.jpg"
    pid = add_photo(lib, p, 101, ts="2026-05-01 08:00:00")
    rows = exporter.select_range(lib)
    out = root.parent / "e10_out"
    plan = exporter.plan_ops(rows, out, hierarchy="flat", naming="date_name")
    dst = Path(plan["ops"][0]["dst"])
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(b"EXTERNAL-FINAL")
    res = exporter.execute_plan(plan["ops"], action="copy")
    jf = journal_files(root)
    jd = read_journal(root, jf[0]) if jf else {}
    c.check("E10 copy target occupied: external final untouched, no overwrite, journal needs_user, own part preserved",
            res["done"] == [] and len(res["failed"]) == 1
            and dst.read_bytes() == b"EXTERNAL-FINAL"
            and len(jf) == 1 and jd.get("state") == "needs_user"
            and len(parts_under(out)) == 1)
    lib.close()

    # ================= E11: copy_export 复制失败清理 part/journal ==========
    lib = new_lib(base, "e11_copy_failure")
    root = lib.root
    src = root.parent / "e11_src"
    p = src / "a.jpg"
    pid = add_photo(lib, p, 111, ts="2026-05-01 08:00:00")
    rows = exporter.select_range(lib)
    out = root.parent / "e11_out"
    plan = exporter.plan_ops(rows, out, hierarchy="flat", naming="date_name")
    dst = Path(plan["ops"][0]["dst"])
    orig_copy = exporter._copy_file_to_fd

    def partial_fail(srcp, fd):
        os.write(fd, b"PARTIAL-ONLY")
        raise OSError(28, "simulated disk full")

    exporter._copy_file_to_fd = partial_fail
    try:
        res = exporter.execute_plan(plan["ops"], action="copy")
    finally:
        exporter._copy_file_to_fd = orig_copy
    c.check("E11 copy failure: failed=1, no final/part/journal residue, src intact, no half final",
            res["done"] == [] and len(res["failed"]) == 1
            and "disk full" in res["failed"][0]["error"]
            and not dst.exists() and parts_under(out) == []
            and journal_files(root) == [] and p.exists())
    lib.close()

    # ================= E12: copy_export 崩溃（part ready 未落定）→ reconcile
    lib = new_lib(base, "e12_copy_crash_part_ready")
    root = lib.root
    src = root.parent / "e12_src"
    p = src / "a.jpg"
    pid = add_photo(lib, p, 121, ts="2026-05-01 08:00:00")
    rows = exporter.select_range(lib)
    out = root.parent / "e12_out"
    plan = exporter.plan_ops(rows, out, hierarchy="flat", naming="date_name")
    dst = Path(plan["ops"][0]["dst"])
    orig_rfv = J.rename_file_verified

    def crash_rename(*a, **k):
        raise SimCrash("crash before part->final")

    J.rename_file_verified = crash_rename
    try:
        try:
            exporter.execute_plan(plan["ops"], action="copy")
            crashed = False
        except SimCrash:
            crashed = True
    finally:
        J.rename_file_verified = orig_rfv
    jf = journal_files(root)
    jd = read_journal(root, jf[0]) if jf else {}
    c.check("E12 copy crash with part ready: journal part_ready + part_identity; part preserved; final absent",
            crashed and len(jf) == 1
            and jd["entries"][0]["state"] == "part_ready"
            and "part_identity" in jd["entries"][0]
            and len(parts_under(out)) == 1 and not dst.exists())
    lib.close()
    rinfo = db_reconcile.reconcile_ops_journal(root)
    c.check("E12 recovery: part hash+part_identity verified -> final landed; journal removed; src intact",
            rinfo.get("converged") is True
            and dst.exists() and dst.read_bytes() == p.read_bytes()
            and parts_under(out) == [] and journal_files(root) == [])

    # ================= E13: copy_export 复制中崩溃（hash 不符）→ needs_user
    lib = new_lib(base, "e13_copy_crash_partial")
    root = lib.root
    src = root.parent / "e13_src"
    p = src / "a.jpg"
    pid = add_photo(lib, p, 131, ts="2026-05-01 08:00:00")
    rows = exporter.select_range(lib)
    out = root.parent / "e13_out"
    plan = exporter.plan_ops(rows, out, hierarchy="flat", naming="date_name")
    dst = Path(plan["ops"][0]["dst"])
    orig_copy = exporter._copy_file_to_fd

    def crash_partial(srcp, fd):
        os.write(fd, b"PARTIAL-ONLY")
        raise SimCrash("crash mid-copy")

    exporter._copy_file_to_fd = crash_partial
    try:
        try:
            exporter.execute_plan(plan["ops"], action="copy")
            crashed = False
        except SimCrash:
            crashed = True
    finally:
        exporter._copy_file_to_fd = orig_copy
    jf = journal_files(root)
    parts_before = parts_under(out)
    lib.close()
    rinfo = db_reconcile.reconcile_ops_journal(root)
    c.check("E13 copy crash partial part: reconcile needs_user, final absent, part/journal preserved",
            crashed and len(jf) == 1 and len(parts_before) == 1 and not dst.exists()
            and rinfo.get("converged") is False
            and len(rinfo.get("needs_user") or []) >= 1
            and parts_under(out) == parts_before
            and journal_files(root) == jf)

    # ================= E14: copy part->final 后日志未更新崩溃 → reconcile ==
    lib = new_lib(base, "e14_copy_crash_after_final")
    root = lib.root
    src = root.parent / "e14_src"
    p = src / "a.jpg"
    pid = add_photo(lib, p, 141, ts="2026-05-01 08:00:00")
    rows = exporter.select_range(lib)
    out = root.parent / "e14_out"
    plan = exporter.plan_ops(rows, out, hierarchy="flat", naming="date_name")
    dst = Path(plan["ops"][0]["dst"])
    orig_vf = J.verify_and_record_final

    def crash_vf(*a, **k):
        raise SimCrash("crash after part->final before final_identity")

    J.verify_and_record_final = crash_vf
    try:
        try:
            exporter.execute_plan(plan["ops"], action="copy")
            crashed = False
        except SimCrash:
            crashed = True
    finally:
        J.verify_and_record_final = orig_vf
    jf = journal_files(root)
    c.check("E14 copy crash after final rename: final exists full content, part gone, journal part_ready kept",
            crashed and len(jf) == 1 and dst.exists()
            and dst.read_bytes() == p.read_bytes()
            and parts_under(out) == [])
    lib.close()
    rinfo = db_reconcile.reconcile_ops_journal(root)
    c.check("E14 recovery: final verified via part_identity+hash -> done; journal removed; src intact",
            rinfo.get("converged") is True and dst.exists()
            and p.exists() and parts_under(out) == []
            and journal_files(root) == [])

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
