# -*- coding: utf-8 -*-
"""R1/R2 补充整改专项测试（无 Qt/无模型）:
R1 A5 隔离区恢复日志路径归属语义校验（图库外/DB 不一致/restore 不一致/
   tmp 越界/qpart 清理越界/中英切换/规范化逃逸/junction 故障注入）；
R2 Sidecar partial/failed 结果传递到导入统计（全未知/混合/未知 major/正常/
   多张混合不误报整批失败）。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        FAILED["v"] = True


def sha_file(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def make_jpg(path: Path, color=(120, 160, 90)):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (320, 240), color).save(path, "JPEG", quality=90)
    return path


def add_species(lib, *codes):
    for c in codes:
        lib.conn.execute(
            "INSERT OR IGNORE INTO species(code,cn,en) VALUES(?,?,?)",
            (c, c, c))
    lib.conn.commit()


def make_photo(lib, folder: Path, name="q.jpg", raw=False, pick=""):
    import app.media as media
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    make_jpg(p)
    rawp = None
    if raw:
        rawp = folder / (p.stem + ".DNG")
        rawp.write_bytes(b"RAW:" + name.encode() + b":" +
                         str(p.stat().st_size).encode())
    bid = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','ref')").lastrowid)
    pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 320, 240, bid)
    if rawp is not None:
        lib.conn.execute(
            "UPDATE photos SET raw_path=?, raw_hash=? WHERE id=?",
            (str(rawp), sha_file(rawp), pid))
    if pick:
        lib.set_pick([pid], pick)
    lib.conn.commit()
    return pid, p, rawp


def snap(paths):
    out = {}
    for p in paths:
        p = Path(p)
        try:
            out[str(p)] = (p.exists(), p.read_bytes() if p.is_file() else None)
        except OSError as exc:
            out[str(p)] = ("ERR", str(exc))
    return out


def write_journal(root: Path, op: dict) -> Path:
    jd = Path(root) / "quarantine_ops"
    jd.mkdir(parents=True, exist_ok=True)
    jp = jd / (op["op_id"] + ".json")
    jp.write_text(json.dumps(op, ensure_ascii=False), encoding="utf-8")
    return jp


def make_move_op(op_id, pid, src, dst, tmp=None, raw=None):
    files = [{"role": "main", "src": str(src), "dst": str(dst),
              "sha256": sha_file(src), "size": Path(src).stat().st_size,
              "mode": "same_volume", "state": "planned", "tmp": tmp}]
    if raw is not None:
        rsrc, rdst = raw
        files.append({"role": "raw", "src": str(rsrc), "dst": str(rdst),
                      "sha256": sha_file(rsrc),
                      "size": Path(rsrc).stat().st_size,
                      "mode": "same_volume", "state": "planned", "tmp": None})
    return {"format": "quarantine-op/1", "op_id": op_id, "kind": "move",
            "created_at": "2026-12-17T15:00:00", "state": "planned",
            "entries": [{"idx": 0, "photo_id": pid, "state": "planned",
                         "files": files}]}


def make_restore_op(op_id, qid, pid, src, dst, tmp=None, raw=None):
    files = [{"role": "main", "src": str(src), "dst": str(dst),
              "sha256": sha_file(src), "size": Path(src).stat().st_size,
              "mode": "same_volume", "state": "planned", "tmp": tmp}]
    if raw is not None:
        rsrc, rdst = raw
        files.append({"role": "raw", "src": str(rsrc), "dst": str(rdst),
                      "sha256": sha_file(rsrc),
                      "size": Path(rsrc).stat().st_size,
                      "mode": "same_volume", "state": "planned", "tmp": None})
    return {"format": "quarantine-op/1", "op_id": op_id, "kind": "restore",
            "created_at": "2026-12-17T15:00:00", "state": "planned",
            "entries": [{"idx": 0, "qid": qid, "photo_id": pid,
                         "state": "planned", "files": files}]}


def mk_junction(link: Path, target: Path) -> bool:
    if os.name != "nt":
        try:
            os.symlink(str(target), str(link), target_is_directory=True)
            return True
        except OSError:
            return False
    try:
        r = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0 and link.exists()
    except Exception:
        return False


# =====================================================================
# R1
# =====================================================================
def test_r1_dst_outside(base: Path):
    print("\n[R1-1] 结构合法 move 日志 dst 指向图库外同内容文件")
    from app.db import Library
    from app.core import quarantine_ops as qo
    root = base / "r1_1_lib"
    lib = Library(root)
    add_species(lib, "TSP")
    pid, p, _ = make_photo(lib, base / "r1_1_src", "q.jpg")
    outside = base / "r1_1_out" / "q.jpg"
    outside.parent.mkdir(parents=True)
    shutil.copy2(p, outside)
    op_id = "QEVIL1"
    jp = write_journal(root, make_move_op(op_id, pid, p, outside))
    before = snap([p, outside, jp])
    rec = qo.recover_quarantine_ops(lib, wait=2.0)
    after = snap([p, outside, jp])
    check(rec.get("ok") is False
          and any("outside this quarantine operation directory" in e
                  or "semantic validation failed" in e
                  for e in (rec.get("errors") or [])),
          f"R1: 图库外 dst 被语义校验拒绝 ({rec.get('errors')})")
    check(before == after,
          "R1: 图库外同内容文件/原文件/日志逐字节保留，未移动未删除")
    lib.close()


def test_r1_src_dst_db_mismatch(base: Path):
    print("\n[R1-2] move 日志 src/RAW src/dst 与数据库照片路径不一致")
    from app.db import Library
    from app.core import quarantine_ops as qo
    root = base / "r1_2_lib"
    lib = Library(root)
    add_species(lib, "TSP")
    pid, p, rawp = make_photo(lib, base / "r1_2_src", "q.jpg", raw=True)
    other = base / "r1_2_other" / "other.jpg"
    make_jpg(other)
    other_raw = base / "r1_2_other" / "other.DNG"
    other_raw.write_bytes(b"OTHERRAW")
    # 2a: main src 与 DB photos.path 不一致
    op_id = "QBADSRC"
    dst = root / "隔离区" / op_id / "q.jpg"
    jp = write_journal(root, make_move_op(op_id, pid, other, dst))
    before = snap([p, rawp, other, other_raw, jp])
    rec = qo.recover_quarantine_ops(lib, wait=2.0)
    after = snap([p, rawp, other, other_raw, jp])
    check(rec.get("ok") is False and any(
        "semantic validation failed" in e for e in (rec.get("errors") or [])),
        f"R1: main src 与 DB photos.path 不一致被拒绝 ({rec.get('errors')})")
    check(before == after, "R1: src 不一致场景所有受保护文件/日志逐字节不变")
    jp.unlink()
    # 2b: RAW src 与 DB raw_path 不一致
    op_id = "QBADRAW"
    dst = root / "隔离区" / op_id / "q.jpg"
    raw_dst = root / "隔离区" / op_id / "q.DNG"
    jp = write_journal(root, make_move_op(
        op_id, pid, p, dst, raw=(other_raw, raw_dst)))
    before = snap([p, rawp, other, other_raw, jp])
    rec = qo.recover_quarantine_ops(lib, wait=2.0)
    after = snap([p, rawp, other, other_raw, jp])
    check(rec.get("ok") is False and any(
        "raw src does not match database raw_path" in e
        for e in (rec.get("errors") or [])),
        f"R1: RAW src 与 DB raw_path 不一致被拒绝 ({rec.get('errors')})")
    check(before == after, "R1: RAW src 不一致场景所有文件/日志不变")
    jp.unlink()
    # 2c: dst 属于别的 op 目录（不是本次 op_id）
    op_id = "QDSTA"
    other_op_dir = root / "隔离区" / "QOTHER" / "q.jpg"
    other_op_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(p, other_op_dir)
    jp = write_journal(root, make_move_op(op_id, pid, p, other_op_dir))
    before = snap([p, rawp, other_op_dir, jp])
    rec = qo.recover_quarantine_ops(lib, wait=2.0)
    after = snap([p, rawp, other_op_dir, jp])
    check(rec.get("ok") is False
          and any("outside this quarantine operation directory" in e
                  for e in (rec.get("errors") or [])),
          f"R1: dst 与 op_id 不对应被拒绝 ({rec.get('errors')})")
    check(before == after, "R1: dst op_id 不对应场景所有文件/日志不变")
    jp.unlink()
    # 2d: 已提交状态 quarantine.orig_path 与日志 src 不一致
    op_id = "QCOMMIT"
    dst = root / "隔离区" / op_id / "q.jpg"
    dst.parent.mkdir(parents=True, exist_ok=True)
    raw_dst = root / "隔离区" / op_id / "q.DNG"
    op_commit = make_move_op(op_id, pid, p, dst, raw=(rawp, raw_dst))
    shutil.move(str(p), str(dst))
    shutil.move(str(rawp), str(raw_dst))
    lib.conn.execute("UPDATE photos SET path=?, raw_path=? WHERE id=?",
                     (str(dst), str(raw_dst), pid))
    lib.conn.execute(
        "INSERT INTO quarantine(photo_id, op_no, quar_path, orig_path, "
        "file_hash, raw_quar_path, raw_orig_path, raw_hash) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (pid, op_id, str(dst), str(p) + ".wrong", "h",
         str(raw_dst), str(rawp) + ".wrong", "rh"))
    lib.conn.commit()
    jp = write_journal(root, op_commit)
    before = snap([dst, raw_dst, jp])
    rec = qo.recover_quarantine_ops(lib, wait=2.0)
    after = snap([dst, raw_dst, jp])
    check(rec.get("ok") is False and any(
        "does not match quarantine.orig_path" in e
        for e in (rec.get("errors") or [])),
        f"R1: 已提交 quarantine.orig_path 不匹配被拒绝 ({rec.get('errors')})")
    check(before == after, "R1: orig_path 不匹配场景隔离文件/日志不变")
    lib.close()


def test_r1_restore_mismatch(base: Path):
    print("\n[R1-3] restore 日志 qid/photo_id/quar_path/orig_path 不匹配")
    from app.db import Library
    from app.core import quarantine_ops as qo
    root = base / "r1_3_lib"
    lib = Library(root)
    add_species(lib, "TSP")
    orig = base / "r1_3_orig" / "q.jpg"
    orig.parent.mkdir(parents=True)
    quar = root / "隔离区" / "Q0" / "q.jpg"
    quar.parent.mkdir(parents=True)
    make_jpg(quar)
    wrong_quar = root / "隔离区" / "Q0" / "other.jpg"
    make_jpg(wrong_quar, color=(10, 20, 30))
    wrong_orig = base / "r1_3_orig" / "wrong.jpg"
    make_jpg(wrong_orig, color=(30, 20, 10))
    import app.media as media
    bid = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','ref')").lastrowid)
    pid = lib.add_photo(str(quar), media.file_hash(quar), quar.stat().st_size,
                        quar.stat().st_mtime, 320, 240, bid)
    lib.conn.commit()
    cur = lib.conn.execute(
        "INSERT INTO quarantine(photo_id, op_no, quar_path, orig_path, "
        "file_hash, prev_pick, prev_note) VALUES(?,?,?,?,?,?,?)",
        (pid, "Q0", str(quar), str(orig), sha_file(quar), "keep", ""))
    qid = int(cur.lastrowid)
    lib.conn.commit()

    cases = [
        ("RQBADQID", make_restore_op("RQBADQID", 99999, pid, quar, orig),
         "not found in quarantine database"),
        ("RQBADPID", make_restore_op("RQBADPID", qid, pid + 999, quar, orig),
         "does not match quarantine record"),
        ("RQBADSRC", make_restore_op("RQBADSRC", qid, pid, wrong_quar, orig),
         "does not match quarantine.quar_path"),
        ("RQBADDST", make_restore_op("RQBADDST", qid, pid, quar, wrong_orig),
         "does not match quarantine.orig_path"),
    ]
    for op_id, op, expect in cases:
        jp = write_journal(root, op)
        before = snap([quar, wrong_quar, orig, wrong_orig, jp])
        rec = qo.recover_quarantine_ops(lib, wait=2.0)
        after = snap([quar, wrong_quar, orig, wrong_orig, jp])
        qrow = lib.conn.execute(
            "SELECT restored_at FROM quarantine WHERE id=?", (qid,)).fetchone()
        prow = lib.conn.execute(
            "SELECT path FROM photos WHERE id=?", (pid,)).fetchone()
        check(rec.get("ok") is False and any(
            expect in e for e in (rec.get("errors") or [])),
            f"R1: restore {op_id} 不匹配被拒绝 ({rec.get('errors')})")
        check(before == after and qrow["restored_at"] is None
              and prow["path"] == str(quar),
              f"R1: restore {op_id} 场景文件/日志/DB 全部不变")
        jp.unlink()
    lib.close()


def test_r1_tmp_and_qparts(base: Path):
    print("\n[R1-4] tmp 越界 .qpart 用户文件 / dst 越界目录 qparts 清理")
    from app.db import Library
    from app.core import quarantine_ops as qo
    root = base / "r1_4_lib"
    lib = Library(root)
    add_species(lib, "TSP")
    pid, p, _ = make_photo(lib, base / "r1_4_src", "q.jpg")
    outside_dir = base / "r1_4_out"
    outside_dir.mkdir(parents=True)
    user_tmp = outside_dir / ".q.jpg.qpart-deadbeef"
    user_tmp.write_bytes(b"USER-TMP-DO-NOT-DELETE")
    op_id = "QTMPBAD"
    dst = root / "隔离区" / op_id / "q.jpg"
    jp = write_journal(root, make_move_op(
        op_id, pid, p, dst, tmp=str(user_tmp)))
    before = snap([p, dst, user_tmp, jp])
    rec = qo.recover_quarantine_ops(lib, wait=2.0)
    after = snap([p, dst, user_tmp, jp])
    check(rec.get("ok") is False and any(
        "tmp is outside verified operation directory" in e
        for e in (rec.get("errors") or [])),
        f"R1: tmp 指向图库外 .qpart 用户文件被拒绝 ({rec.get('errors')})")
    check(before == after,
          "R1: 图库外 .qpart 用户文件/源文件/日志逐字节不变")
    jp.unlink()
    qo._cleanup_tmp([str(user_tmp)])
    qo._cleanup_qparts_for({"dst": str(outside_dir / "q.jpg")})
    check(user_tmp.is_file()
          and user_tmp.read_bytes() == b"USER-TMP-DO-NOT-DELETE",
          "R1: _cleanup_tmp/_cleanup_qparts_for 无验证上下文时不删除外部文件")
    user_qpart = outside_dir / ".q.jpg.qpart-cafebabe"
    user_qpart.write_bytes(b"USER-QPART-KEEP")
    op_id2 = "QDSTBAD"
    evil_dst = outside_dir / "q.jpg"
    jp2 = write_journal(root, make_move_op(op_id2, pid, p, evil_dst))
    before2 = snap([p, user_tmp, user_qpart, jp2])
    rec2 = qo.recover_quarantine_ops(lib, wait=2.0)
    after2 = snap([p, user_tmp, user_qpart, jp2])
    check(rec2.get("ok") is False
          and any("outside this quarantine operation directory" in e
                  for e in (rec2.get("errors") or [])),
          f"R1: dst 指向图库外目录被拒绝 ({rec2.get('errors')})")
    check(before2 == after2,
          "R1: 图库外目录内 .qpart 命名用户文件未被清理/修改")
    lib.close()


def test_r1_language_switch(base: Path):
    print("\n[R1-5] 中文创建隔离日志→英文恢复 / 英文创建→中文恢复")
    from app.db import Library
    from app.core import quarantine_ops as qo
    from app import i18n
    orig_lang = i18n.lang()
    try:
        for create_lang, recover_lang, dname in (
                ("zh", "en", "隔离区"), ("en", "zh", "Quarantine")):
            tag = f"{create_lang}_{recover_lang}"
            i18n.set_lang(create_lang)
            root = base / f"r1_5_{tag}" / "lib"
            lib = Library(root)
            add_species(lib, "TSP")
            pid, p, rawp = make_photo(
                lib, base / f"r1_5_{tag}" / "src", "q.jpg", raw=True)
            main_bytes, raw_bytes = p.read_bytes(), rawp.read_bytes()
            op_id = "QLANG" + tag.upper()
            dest_dir = root / dname / op_id
            dest_dir.mkdir(parents=True)
            dst = dest_dir / p.name
            raw_dst = dest_dir / rawp.name
            op = make_move_op(op_id, pid, p, dst, raw=(rawp, raw_dst))
            shutil.move(str(p), str(dst))
            shutil.move(str(rawp), str(raw_dst))
            op["state"] = "files_ready"
            op["entries"][0]["state"] = "files_ready"
            op["entries"][0]["files"][0]["state"] = "dst_ready"
            op["entries"][0]["files"][1]["state"] = "dst_ready"
            jp = write_journal(root, op)
            i18n.set_lang(recover_lang)
            rec = qo.recover_quarantine_ops(lib, wait=2.0)
            check(rec.get("ok") is True and not rec.get("errors"),
                  f"R1: 语言切换 {create_lang}->{recover_lang} 恢复成功 ({rec})")
            check(p.is_file() and p.read_bytes() == main_bytes
                  and rawp.is_file() and rawp.read_bytes() == raw_bytes
                  and not dst.exists() and not raw_dst.exists()
                  and not jp.exists()
                  and not list((root / "quarantine_ops").glob("*.json")),
                  f"R1: 语言切换 {create_lang}->{recover_lang} 原文件回滚完整、日志清理")
            lib.close()
    finally:
        i18n.set_lang(orig_lang)


def test_r1_escape_and_reparse(base: Path):
    print("\n[R1-6] 路径规范化逃逸 / junction 越界 fail closed")
    from app.db import Library
    from app.core import quarantine_ops as qo
    root = base / "r1_6_lib"
    lib = Library(root)
    add_species(lib, "TSP")
    pid, p, _ = make_photo(lib, base / "r1_6_src", "q.jpg")
    outside_dir = base / "r1_6_out"
    outside_dir.mkdir(parents=True)
    out_file = outside_dir / "q.jpg"
    shutil.copy2(p, out_file)
    op_id = "QESC1"
    dst_escape = str(root / "隔离区" / op_id / ".." / ".." / "r1_6_out" / "q.jpg")
    jp = write_journal(root, make_move_op(op_id, pid, p, dst_escape))
    before = snap([p, out_file, jp])
    rec = qo.recover_quarantine_ops(lib, wait=2.0)
    after = snap([p, out_file, jp])
    check(rec.get("ok") is False
          and any("outside this quarantine operation directory" in e
                  for e in (rec.get("errors") or [])),
          f"R1: 规范化..越界路径被拒绝 ({rec.get('errors')})")
    check(before == after, "R1: 规范化越界场景外部同内容文件逐字节保留")
    jp.unlink()
    qbase = root / "隔离区"
    qbase.mkdir(parents=True, exist_ok=True)
    junc = qbase / "QJUNC1"
    made = mk_junction(junc, outside_dir)
    if made:
        jp2 = write_journal(root, make_move_op(
            "QJUNC1", pid, p, junc / "q.jpg"))
        before2 = snap([p, out_file, jp2])
        rec2 = qo.recover_quarantine_ops(lib, wait=2.0)
        after2 = snap([p, out_file, jp2])
        check(rec2.get("ok") is False
              and any("reparse" in e or "symlink/junction" in e
                      for e in (rec2.get("errors") or [])),
              f"R1: junction 指向库外时 dst 被拒绝 ({rec2.get('errors')})")
        check(before2 == after2,
              "R1: junction 场景库外同内容文件逐字节保留")
        try:
            os.rmdir(str(junc))
        except OSError:
            pass
        jp2.unlink(missing_ok=True)
    else:
        print("SKIP R1: 本机无法创建 junction 夹具（已由规范化逃逸及既有 junction 测试覆盖）")
    lib.close()


def test_r1_mixed_journals_fail_closed(base: Path):
    print("\n[R1-7] 存在非法日志时整体阻断：合法日志/文件也不处理不清理")
    from app.db import Library
    from app.core import quarantine_ops as qo
    root = base / "r1_7_lib"
    lib = Library(root)
    add_species(lib, "TSP")
    pid, p, _ = make_photo(lib, base / "r1_7_src", "q.jpg")
    p_bytes = p.read_bytes()
    # 一份合法的未提交 move 日志（若单独恢复应把 dst 回滚到 src）
    op_id = "QGOOD1"
    dest_dir = root / "隔离区" / op_id
    dest_dir.mkdir(parents=True)
    dst = dest_dir / "q.jpg"
    op_good = make_move_op(op_id, pid, p, dst)
    op_good["state"] = "files_ready"
    op_good["entries"][0]["state"] = "files_ready"
    op_good["entries"][0]["files"][0]["state"] = "dst_ready"
    jp_good = write_journal(root, op_good)
    shutil.move(str(p), str(dst))
    # 一份非法日志：dst 指向图库外同内容文件
    out_file = base / "r1_7_out" / "q.jpg"
    out_file.parent.mkdir(parents=True)
    out_file.write_bytes(p_bytes)
    jp_bad = write_journal(root, make_move_op(
        "QBADMIX", pid, dst, out_file))
    before = snap([dst, out_file, jp_good, jp_bad, p])
    rec = qo.recover_quarantine_ops(lib, wait=2.0)
    after = snap([dst, out_file, jp_good, jp_bad, p])
    check(rec.get("ok") is False and rec.get("processed") == 0
          and any("QBADMIX" in e for e in (rec.get("errors") or [])),
          f"R1: 混合目录存在非法日志时整体阻断恢复 ({rec})")
    check(before == after and not p.exists() and dst.is_file(),
          "R1: 整体阻断时合法日志也不回滚/不移动任何文件，日志原件全部保留")
    lib.close()


# =====================================================================
# R2 core / importer
# =====================================================================
def _write_sidecar(folder: Path, entries: dict, fmt="birdtrace-sidecar/1"):
    p = folder / ".birdtrace.json"
    data = {"format": fmt, "app": "BirdTrace Test", "photos": entries}
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


def test_r2_sidecar_import_stats(base: Path):
    print("\n[R2-core] Sidecar partial/failed 结果传递到导入统计")
    from app.db import Library
    from app.core.importer import import_files
    import app.media as media

    def run_case(name, build_entries, files_count=1, fmt="birdtrace-sidecar/1"):
        lib = Library(base / f"r2_{name}_lib")
        add_species(lib, "KNOWN1", "KNOWN2")
        folder = base / f"r2_{name}_src"
        folder.mkdir(parents=True)
        files = []
        hashes = []
        for i in range(files_count):
            p = make_jpg(folder / f"p{i}.jpg", color=(20 + i * 30, 60, 90))
            files.append(p)
            hashes.append(media.file_hash(p))
        entries = build_entries(hashes, folder)
        scp = _write_sidecar(folder, entries, fmt=fmt)
        sc_before = scp.read_bytes()
        stats = import_files(lib, files, mode="ref", region_id="GLOBAL",
                             auto_spot=False)
        return lib, folder, scp, sc_before, stats

    # 1) 全部未知 code
    def entries_unknown(hs, folder):
        return {hs[0]: {"file": "p0.jpg", "records": [
            {"code": "FUTURE_A", "rank": 1, "confidence": 0.9, "source": "sidecar"},
            {"code": "FUTURE_B", "rank": 2, "confidence": 0.8, "source": "sidecar"},
        ], "rating": 4}}
    lib, folder, scp, sc_before, stats = run_case("unknown", entries_unknown)
    sc = stats.get("sidecar") or {}
    failed = sc.get("failed") or []
    check(stats.get("added") == 1 and stats.get("failed") == 0,
          f"R2: 全未知 Sidecar 不阻止照片导入 (added={stats.get('added')}, failed={stats.get('failed')})")
    check(len(failed) == 1 and len(sc.get("partial") or []) == 0
          and failed[0].get("photo_id")
          and "FUTURE_A" in (failed[0].get("unrecognized_codes") or [])
          and "FUTURE_B" in (failed[0].get("unrecognized_codes") or [])
          and failed[0].get("records_skipped") == 2
          and failed[0].get("diagnostic")
          and "unrecognized" in str(failed[0].get("error", "")),
          f"R2: 全未知进入 failed 并保留 未识别代码/跳过数/诊断 ({failed})")
    check(scp.read_bytes() == sc_before,
          "R2: 全未知回填后原 Sidecar 文件保留（字节不变）")
    prow = lib.conn.execute(
        "SELECT rating FROM photos WHERE id=?", (failed[0]["photo_id"],)).fetchone()
    check(prow is not None and prow["rating"] == 4,
          "R2: 全未知时其他安全字段（rating）仍正常回填")
    lib.close()

    # 2) 已知+未知混合
    def entries_mixed(hs, folder):
        return {hs[0]: {"file": "p0.jpg", "records": [
            {"code": "UNKNOWN_X", "rank": 1, "confidence": 0.9, "source": "sidecar"},
            {"code": "KNOWN2", "rank": 2, "confidence": 0.8, "source": "sidecar"},
            {"code": "UNKNOWN_Y", "rank": 3, "confidence": 0.7, "source": "sidecar"},
        ]}}
    lib, folder, scp, sc_before, stats = run_case("mixed", entries_mixed)
    sc = stats.get("sidecar") or {}
    partial = sc.get("partial") or []
    check(stats.get("added") == 1 and stats.get("failed") == 0,
          "R2: 混合 Sidecar 照片正常入库（不整批失败）")
    check(len(partial) == 1 and partial[0].get("photo_id")
          and partial[0].get("file_hash")
          and partial[0].get("records_skipped") == 2
          and set(partial[0].get("unrecognized_codes") or [])
          == {"UNKNOWN_X", "UNKNOWN_Y"}
          and partial[0].get("diagnostic")
          and not (sc.get("failed") or []),
          f"R2: 混合条目进入 partial 并保留诊断 ({partial})")
    recs = lib.conn.execute(
        "SELECT species_code FROM records WHERE photo_id=? ORDER BY rank",
        (partial[0]["photo_id"],)).fetchall()
    check([r["species_code"] for r in recs] == ["KNOWN2"],
          f"R2: 混合条目只入库当前物种库可识别记录 ({[r['species_code'] for r in recs]})")
    lib.close()

    # 3) 未知 major
    def entries_major(hs, folder):
        return {hs[0]: {"file": "p0.jpg", "records": [
            {"code": "KNOWN1", "rank": 1, "confidence": 0.9, "source": "sidecar"}]}}
    lib, folder, scp, sc_before, stats = run_case(
        "major", entries_major, fmt="birdtrace-sidecar/2")
    sc = stats.get("sidecar") or {}
    failed = sc.get("failed") or []
    check(stats.get("added") == 1 and stats.get("failed") == 0,
          "R2: 未知 major Sidecar 不阻止照片导入")
    check(len(failed) == 1 and len(sc.get("partial") or []) == 0
          and "unsupported_version" in str(failed[0].get("error", ""))
          and "unsupported sidecar major" in str(failed[0].get("error", "")),
          f"R2: 未知 major 明确进入 failed 且错误含 unsupported_version ({failed})")
    check(scp.read_bytes() == sc_before,
          "R2: 未知 major 原始 Sidecar 逐字节保留")
    lib.close()

    # 4) 正常完整回填
    def entries_ok(hs, folder):
        return {hs[0]: {"file": "p0.jpg", "records": [
            {"code": "KNOWN1", "rank": 1, "confidence": 0.9, "source": "sidecar"}],
            "rating": 5}}
    lib, folder, scp, sc_before, stats = run_case("normal", entries_ok)
    sc = stats.get("sidecar") or {}
    check(stats.get("added") == 1 and stats.get("failed") == 0
          and sc.get("restored") == 1
          and not (sc.get("failed") or []), f"R2: 正常回填无失败/无部分 ({sc})")
    check(not (sc.get("partial") or []),
          "R2: 正常完整回填 partial 为空")
    pid = stats["new_ids"][0]
    rr = lib.conn.execute(
        "SELECT species_code FROM records WHERE photo_id=?", (pid,)).fetchall()
    pr = lib.conn.execute(
        "SELECT rating FROM photos WHERE id=?", (pid,)).fetchone()
    check([x["species_code"] for x in rr] == ["KNOWN1"] and pr["rating"] == 5,
          "R2: 正常回填记录与星级正确")
    lib.close()

    # 5) 多张照片混合成功/部分/失败
    lib = Library(base / "r2_multi_lib")
    add_species(lib, "KNOWN1", "KNOWN2")
    folder_ok = base / "r2_multi_ok"
    folder_bad = base / "r2_multi_bad"
    folder_ok.mkdir(parents=True)
    folder_bad.mkdir(parents=True)
    p_ok = make_jpg(folder_ok / "ok.jpg", color=(10, 80, 120))
    p_part = make_jpg(folder_ok / "part.jpg", color=(40, 100, 140))
    p_fail = make_jpg(folder_ok / "fail.jpg", color=(70, 120, 160))
    p_major = make_jpg(folder_bad / "major.jpg", color=(90, 140, 180))
    entries_ok_folder = {
        media.file_hash(p_ok): {"file": "ok.jpg", "records": [
            {"code": "KNOWN1", "rank": 1, "confidence": 0.9, "source": "sidecar"}],
            "rating": 5},
        media.file_hash(p_part): {"file": "part.jpg", "records": [
            {"code": "UNKNOWN_X", "rank": 1, "confidence": 0.9, "source": "sidecar"},
            {"code": "KNOWN2", "rank": 2, "confidence": 0.8, "source": "sidecar"}]},
        media.file_hash(p_fail): {"file": "fail.jpg", "records": [
            {"code": "FUTURE_Z", "rank": 1, "confidence": 0.9, "source": "sidecar"}]},
    }
    _write_sidecar(folder_ok, entries_ok_folder)
    scp_major = _write_sidecar(folder_bad, {
        media.file_hash(p_major): {"file": "major.jpg", "records": [
            {"code": "KNOWN1", "rank": 1, "confidence": 0.9, "source": "sidecar"}]},
    }, fmt="birdtrace-sidecar/2")
    major_before = scp_major.read_bytes()
    stats = import_files(lib, [p_ok, p_part, p_fail, p_major], mode="ref",
                         region_id="GLOBAL", auto_spot=False)
    sc = stats.get("sidecar") or {}
    check(stats.get("added") == 4 and stats.get("failed") == 0
          and stats.get("skipped_dup") == 0,
          f"R2: 多张混合导入成功计 4、整批失败 0 (added={stats.get('added')}, failed={stats.get('failed')})")
    check(sc.get("restored") == 2
          and len(sc.get("partial") or []) == 1
          and len(sc.get("failed") or []) == 2,
          f"R2: 多张混合 Sidecar 计数正确 restored=2 partial=1 failed=2 ({sc.get('restored')}/{len(sc.get('partial') or [])}/{len(sc.get('failed') or [])})")
    parts = sc.get("partial") or []
    check(parts and set(parts[0].get("unrecognized_codes") or []) == {"UNKNOWN_X"}
          and parts[0].get("records_skipped") == 1,
          f"R2: 多张混合 partial 条目精确到照片/代码 ({parts})")
    check(scp_major.read_bytes() == major_before,
          "R2: 多张混合中未知 major 原文件保留")
    lib.close()


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="bt_r1r2_data_"))
    try:
        test_r1_dst_outside(base)
        test_r1_src_dst_db_mismatch(base)
        test_r1_restore_mismatch(base)
        test_r1_tmp_and_qparts(base)
        test_r1_language_switch(base)
        test_r1_escape_and_reparse(base)
        test_r1_mixed_journals_fail_closed(base)
        test_r2_sidecar_import_stats(base)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("\nR1R2_DATA RESULT:", "FAILED" if FAILED["v"] else "PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
