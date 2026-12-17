# -*- coding: utf-8 -*-
"""post-audit cross-check 整改专项测试（无 Qt/无模型）:
A1-A3 身份刷新/队列，A4-A5 隔离区提交后不回滚/日志校验，A6-A7 启动门禁，
A8-A9 data_pack 恢复校验，A10 公开凭据门禁，A11 Sidecar 未知鸟种保护，
B3 scan_sources 目录错误报告，C5 MarkUndo 弱引用/生命周期，C7 Sidecar 版本，
D1 静态站恢复清理 TOCTOU 竞态注入。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
sys.path.insert(0, str(PROJ / "tools"))

FAILED = {"v": False}


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + str(msg), flush=True)
    if not cond:
        FAILED["v"] = True


def shab(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha_file(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def make_jpg(path: Path, color=(120, 160, 90), size=(320, 240)):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", size, color)
    im.save(path, "JPEG", quality=90)
    return path


def make_big_file(path: Path, mid_byte: bytes = b"A") -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    head = b"H" * 262144
    tail = b"T" * 262144
    mid = mid_byte * (700 * 1024 - 524288)
    data = head + mid + tail
    path.write_bytes(data)
    return data


def add_species(lib, *codes):
    for c in codes:
        lib.conn.execute(
            "INSERT OR IGNORE INTO species(code,cn,en) VALUES(?,?,?)",
            (c, c, c))
    lib.conn.commit()


# =====================================================================
# A1 / A2 / A3
# =====================================================================
def test_a1_identity_xmp_sidecar(base: Path):
    print("\n[A1] XMP 写回后完整身份刷新 + Sidecar 导出/回填强指纹一致")
    from app.db import Library
    from app.core import rating_sync
    from app.core.sidecar import read_sidecar_detailed, apply_for_imports
    import app.media as media
    root = base / "a1_lib"
    lib = Library(root)
    add_species(lib, "TSP")
    bid = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
    src = make_jpg(base / "a1_src" / "bird.jpg")
    h0 = media.file_hash(src)
    pid = lib.add_photo(str(src), h0, src.stat().st_size,
                        src.stat().st_mtime, 320, 240, bid)
    lib.conn.execute(
        "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
        "VALUES(?, 'TSP', 1, 0.9, 'ai')", (pid,))
    lib.conn.commit()
    lib.set_setting("rating_writeback", "1")
    res = rating_sync.set_rating(lib, [pid], 4)
    check(res.get("ok") is True, f"XMP/EXIF 星级写回成功 ({res.get('failed')})")
    row = lib.conn.execute(
        "SELECT path, file_hash, strong_hash, size, mtime FROM photos WHERE id=?",
        (pid,)).fetchone()
    ident = media.file_identity(src)
    st = src.stat()
    check(row["file_hash"] == ident["file_hash"] == media.file_hash(src),
          "DB file_hash 与当前文件快速指纹一致")
    check(row["strong_hash"] == ident["strong_hash"]
          == media.strong_file_hash(src),
          "A1: DB strong_hash 与当前文件完整 SHA-256 一致（不再保留旧强哈希）")
    check(int(row["size"]) == st.st_size
          and abs(float(row["mtime"]) - st.st_mtime) < 1e-6,
          "DB size/mtime 与同一份文件一致")
    check(row["strong_hash"] == shab(src.read_bytes()),
          "strong_hash 等于整个新文件字节 SHA-256")
    lib._mark_dirty_tx(photo_ids=[pid], commit=True)
    lib.flush_sidecars()
    sc = read_sidecar_detailed(src.parent)
    entry = (sc.get("photos") or {}).get(row["file_hash"])
    check(sc["status"] == "ok" and entry is not None
          and entry.get("content_sha256") == row["strong_hash"],
          "Sidecar 条目包含刷新后的 fast hash 与一致 content_sha256")
    f2 = base / "a1_other" / "folder"
    f2.mkdir(parents=True)
    p2 = f2 / "bird.jpg"
    shutil.copy2(src, p2)
    shutil.copy2(src.parent / ".birdtrace.json", f2 / ".birdtrace.json")
    lib2 = Library(base / "a1_lib2")
    add_species(lib2, "TSP")
    bid2 = int(lib2.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
    h2 = media.file_hash(p2)
    pid2 = lib2.add_photo(str(p2), h2, p2.stat().st_size,
                          p2.stat().st_mtime, 320, 240, bid2)
    lib2.conn.commit()
    imp = apply_for_imports(lib2, [(pid2, h2, str(f2))])
    rating2 = lib2.conn.execute(
        "SELECT rating FROM photos WHERE id=?", (pid2,)).fetchone()["rating"]
    check(imp.get("restored", 0) >= 1 and rating2 == 4,
          f"Sidecar 跨库回填通过强指纹校验并恢复星级 ({imp}, rating={rating2})")

    # 仅中间字节变化（快速指纹/大小/mtime 全不变）也必须刷新 strong_hash
    big = base / "a1_big" / "mid.jpg"
    make_big_file(big, b"A")
    st0 = big.stat()
    old_fast = media.file_hash(big)
    pid3 = lib.add_photo(str(big), old_fast, st0.st_size,
                         st0.st_mtime, 100, 100, 0)
    old_strong = media.strong_file_hash(big)
    lib.conn.commit()
    make_big_file(big, b"B")
    os.utime(big, ns=(st0.st_atime_ns, st0.st_mtime_ns))
    check(media.file_hash(big) == old_fast
          and big.stat().st_size == st0.st_size,
          "构造快速指纹/大小/mtime不变的文件")
    rr = lib.refresh_photo_file_identity(pid3)
    row3 = lib.conn.execute(
        "SELECT strong_hash FROM photos WHERE id=?", (pid3,)).fetchone()
    check(rr.get("ok") and rr.get("changed")
          and row3["strong_hash"] == media.strong_file_hash(big)
          and row3["strong_hash"] != old_strong,
          "A1: 中间字节变化时即使快速指纹/size/mtime不变也刷新 strong_hash")
    lib.close()
    lib2.close()


def test_a2_a3_identity_queue(base: Path):
    print("\n[A2/A3] 身份刷新失败可靠入队 + 坏条目保留/诊断/不阻塞有效条目")
    from app.db import Library
    from app.core.diagnostic_store import read_json_list
    import app.media as media
    lib = Library(base / "a2_lib")
    add_species(lib, "TSP")
    bid = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
    # A2-1: 文件缺失/读取失败 → 入队
    p1 = make_jpg(base / "a2_src" / "p1.jpg")
    pid1 = lib.add_photo(str(p1), media.file_hash(p1), p1.stat().st_size,
                         p1.stat().st_mtime, 320, 240, bid)
    lib.conn.commit()
    content1 = p1.read_bytes()
    p1.unlink()
    rf1 = lib.refresh_photo_file_identity(pid1)
    qp = lib.root / "xmp_identity_pending.json"
    check(rf1.get("ok") is False and rf1.get("queued") is True
          and qp.is_file(), f"文件缺失也可靠入队 ({rf1})")
    p1.write_bytes(content1)
    lib.set_rating([pid1], 3)
    # 重新修改文件内容后处理队列
    make_jpg(p1, color=(10, 20, 30))
    pr1 = lib.process_pending_file_identities()
    row1 = lib.conn.execute(
        "SELECT file_hash, strong_hash, size, mtime FROM photos WHERE id=?",
        (pid1,)).fetchone()
    ident1 = media.file_identity(p1)
    check(pr1.get("ok") and pid1 in (pr1.get("updated") or [])
          and not qp.exists(), f"恢复文件后队列处理成功并清理 ({pr1})")
    check(row1["file_hash"] == ident1["file_hash"]
          and row1["strong_hash"] == ident1["strong_hash"]
          and int(row1["size"]) == ident1["size"],
          "队列恢复完整刷新 fast/strong/size/mtime")

    # A2-2: DB更新失败 → 回滚+入队，不丢任务
    p2 = make_jpg(base / "a2_src" / "p2.jpg")
    pid2 = lib.add_photo(str(p2), media.file_hash(p2), p2.stat().st_size,
                         p2.stat().st_mtime, 320, 240, bid)
    lib.conn.commit()
    old_hash2 = media.file_hash(p2)
    make_jpg(p2, color=(200, 80, 40))
    lib.conn.execute(
        "CREATE TRIGGER fail_identity_a2 BEFORE UPDATE OF file_hash ON photos "
        "WHEN OLD.id=%d BEGIN SELECT RAISE(ABORT, 'injected identity'); END"
        % pid2)
    lib.conn.commit()
    rf2 = lib.refresh_photo_file_identity(pid2)
    lib.conn.execute("DROP TRIGGER fail_identity_a2")
    lib.conn.commit()
    row2 = lib.conn.execute(
        "SELECT file_hash FROM photos WHERE id=?", (pid2,)).fetchone()
    check(rf2.get("ok") is False and rf2.get("queued") is True
          and row2["file_hash"] == old_hash2,
          f"DB 更新失败回滚并可靠入队 ({rf2})")
    pr2 = lib.process_pending_file_identities()
    row2b = lib.conn.execute(
        "SELECT file_hash, strong_hash FROM photos WHERE id=?",
        (pid2,)).fetchone()
    check(pr2.get("ok") and row2b["file_hash"] == media.file_hash(p2)
          and row2b["strong_hash"] == media.strong_file_hash(p2),
          "DB 触发器移除后队列恢复成功")

    # A2-3: _mark_dirty_tx 失败（dirty 状态损坏）也回滚+入队，不丢失任务
    p6 = make_jpg(base / "a2_src" / "p6.jpg")
    pid6 = lib.add_photo(str(p6), media.file_hash(p6), p6.stat().st_size,
                         p6.stat().st_mtime, 320, 240, bid)
    lib.conn.commit()
    old_h6 = media.file_hash(p6)
    make_jpg(p6, color=(33, 66, 99))
    lib.set_setting("sidecar_dirty_json", "{CORRUPT-DIRTY")
    try:
        rf6 = lib.refresh_photo_file_identity(pid6)
    finally:
        lib.set_setting("sidecar_dirty_json", "[]")
        lib.set_setting("sidecar_dirty_gen_json", "{}")
    row6 = lib.conn.execute(
        "SELECT file_hash FROM photos WHERE id=?", (pid6,)).fetchone()
    check(rf6.get("ok") is False and rf6.get("queued") is True
          and row6["file_hash"] == old_h6,
          f"dirty 标记失败也回滚并可靠入队 ({rf6})")
    pr6 = lib.process_pending_file_identities()
    row6b = lib.conn.execute(
        "SELECT file_hash, strong_hash FROM photos WHERE id=?",
        (pid6,)).fetchone()
    check(pr6.get("ok") and row6b["file_hash"] == media.file_hash(p6)
          and row6b["strong_hash"] == media.strong_file_hash(p6),
          "dirty 修复后队列恢复成功")

    # A2-4: hash 计算失败（公开指纹函数被注入故障）也可靠入队
    p7 = make_jpg(base / "a2_src" / "p7.jpg")
    pid7 = lib.add_photo(str(p7), media.file_hash(p7), p7.stat().st_size,
                         p7.stat().st_mtime, 320, 240, bid)
    lib.conn.commit()
    old_h7 = media.file_hash(p7)
    make_jpg(p7, color=(44, 55, 66))
    orig_fh = media.file_hash

    def boom_hash(path):
        raise OSError("injected hash failure")

    media.file_hash = boom_hash
    try:
        rf7 = lib.refresh_photo_file_identity(pid7)
    finally:
        media.file_hash = orig_fh
    row7 = lib.conn.execute(
        "SELECT file_hash FROM photos WHERE id=?", (pid7,)).fetchone()
    check(rf7.get("ok") is False and rf7.get("queued") is True
          and row7["file_hash"] == old_h7,
          f"hash 计算故障也可靠入队 ({rf7})")
    pr7 = lib.process_pending_file_identities()
    row7b = lib.conn.execute(
        "SELECT file_hash, strong_hash FROM photos WHERE id=?",
        (pid7,)).fetchone()
    check(pr7.get("ok") and row7b["file_hash"] == media.file_hash(p7)
          and row7b["strong_hash"] == media.strong_file_hash(p7),
          "hash 故障排除后队列恢复成功")

    # A3: 混合有效/无效条目 + 已删除照片 + 缺文件有效条目
    p3 = make_jpg(base / "a2_src" / "p3.jpg")
    pid3 = lib.add_photo(str(p3), media.file_hash(p3), p3.stat().st_size,
                         p3.stat().st_mtime, 320, 240, bid)
    p4 = make_jpg(base / "a2_src" / "p4.jpg")
    pid4 = lib.add_photo(str(p4), media.file_hash(p4), p4.stat().st_size,
                         p4.stat().st_mtime, 320, 240, bid)
    p5 = make_jpg(base / "a2_src" / "p5.jpg")
    pid5 = lib.add_photo(str(p5), media.file_hash(p5), p5.stat().st_size,
                         p5.stat().st_mtime, 320, 240, bid)
    lib.conn.commit()
    make_jpg(p3, color=(5, 90, 200))
    p5.unlink()
    lib.conn.execute("DELETE FROM photos WHERE id=?", (pid4,))
    lib.conn.commit()
    mixed = [
        {"photo_id": pid3, "path": str(p3)},
        None,
        "bad-string",
        123,
        {"photo_id": pid3},                 # 缺 path
        {"photo_id": "abc", "path": "x"},
        {"photo_id": True, "path": str(p3)},
        {"photo_id": pid4, "path": str(p4)},  # 已删除照片 → 可移除
        {"photo_id": pid5, "path": str(p5)},  # 有效 schema 但文件缺失 → 保留
    ]
    qp.write_text(json.dumps(mixed, ensure_ascii=False), encoding="utf-8")
    pr3 = lib.process_pending_file_identities()
    row3 = lib.conn.execute(
        "SELECT file_hash, strong_hash FROM photos WHERE id=?",
        (pid3,)).fetchone()
    check(pr3.get("ok") is False and pid3 in (pr3.get("updated") or []),
          f"坏条目存在时仍处理有效条目 ({pr3})")
    check(row3["file_hash"] == media.file_hash(p3)
          and row3["strong_hash"] == media.strong_file_hash(p3),
          "混合队列中的有效条目完整刷新身份")
    check(pr3.get("invalid", 0) >= 5 and pr3.get("remaining", 0) >= 6,
          f"无效条目计数/保留 ({pr3})")
    q = read_json_list(qp)
    check(q["status"] == "ok" and None in q["items"]
          and "bad-string" in q["items"] and 123 in q["items"],
          "无效条目原样保留在队列，不静默丢弃")
    check(not any(isinstance(x, dict) and x.get("photo_id") == pid3
                  and x.get("path") == str(p3) for x in q["items"])
          and not any(isinstance(x, dict) and x.get("photo_id") == pid4
                      for x in q["items"])
          and any(isinstance(x, dict) and x.get("photo_id") == pid5
                  for x in q["items"]),
          "成功/已删除任务被移除；缺文件有效任务保留")
    check(bool(pr3.get("diagnostics")) and Path(pr3["diagnostics"]).is_file(),
          "无效条目另存诊断证据")
    # 第二次处理：坏条目仍保留，仍不阻塞
    pr3b = lib.process_pending_file_identities()
    check(pr3b.get("ok") is False and pr3b.get("invalid", 0) >= 5,
          "第二次启动仍识别未解决坏条目（不冒充成功）")

    # 队列文件整体损坏：不覆盖、保留原件、写证据
    qp.write_text("{BROKEN-QUEUE", encoding="utf-8")
    pr4 = lib.process_pending_file_identities()
    check(pr4.get("ok") is False and qp.read_text(encoding="utf-8") == "{BROKEN-QUEUE",
          "A3: 损坏队列文件不被覆盖/当空")
    check(bool(pr4.get("diagnostics")) and Path(pr4["diagnostics"]).is_file(),
          "损坏队列文件另存诊断证据")
    # 损坏队列存在时 refresh 失败不能丢弃任务/不覆盖损坏文件
    make_jpg(p2, color=(77, 88, 99))
    rf5 = lib.refresh_photo_file_identity(pid2)
    # 这里文件身份读取/更新成功会尝试清队列(pending_clear_error)，但原件仍保留
    check(qp.read_text(encoding="utf-8") == "{BROKEN-QUEUE",
          "损坏队列文件在 refresh 成功路径下仍原样保留")
    lib.close()


# =====================================================================
# A11
# =====================================================================
def test_a11_sidecar_unknown_species(base: Path):
    print("\n[A11] Sidecar 未知鸟种不清空原有标注/混合只应用已知/SAVEPOINT回滚/人工保护")
    from app.db import Library
    from app.core.sidecar import apply_entry, apply_for_imports
    import app.media as media
    lib = Library(base / "a11_lib")
    add_species(lib, "KNOWN1", "KNOWN2", "OLD1")
    bid = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)

    def new_photo(name):
        p = make_jpg(base / "a11_src" / name)
        import app.media as media
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.conn.commit()
        return pid, p

    # 1) 全未知 species code：保留原有非人工标注
    pid1, p1 = new_photo("u1.jpg")
    lib.conn.execute(
        "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
        "VALUES(?, 'OLD1', 1, 0.91, 'detect')", (pid1,))
    lib.conn.commit()
    entry_unknown = {"records": [
        {"code": "FUTURE_A", "rank": 1, "confidence": 0.9, "source": "sidecar"},
        {"code": "FUTURE_B", "rank": 2, "confidence": 0.8, "source": "sidecar"},
    ], "rating": 4}
    done = apply_entry(lib, pid1, entry_unknown)
    recs = lib.conn.execute(
        "SELECT species_code, confidence, source FROM records WHERE photo_id=?",
        (pid1,)).fetchall()
    check(done["records"] is False and done.get("unsupported") is True
          and done.get("unrecognized") is True
          and done.get("records_status") == "unrecognized"
          and done.get("unrecognized_codes"),
          f"A11: 全部未知返回明确 unsupported/unrecognized + 诊断 ({done})")
    check(len(recs) == 1 and recs[0]["species_code"] == "OLD1"
          and recs[0]["source"] == "detect",
          "A11: 原有非人工标注保持不变（不清空）")
    check(done.get("rating") is True,
          "未知 records 不影响其他可安全回填字段")
    # apply_for_imports 对未知记录明确列入 failed，不得静默当作成功
    pid1b, p1b = new_photo("u1b.jpg")
    lib.conn.execute(
        "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
        "VALUES(?, 'OLD1', 1, 0.9, 'detect')", (pid1b,))
    lib.conn.commit()
    fh1b = media.file_hash(p1b)
    sc_path = Path(p1b.parent) / ".birdtrace.json"
    sc_path.write_text(json.dumps({
        "format": "birdtrace-sidecar/1",
        "photos": {fh1b: {
            "file": p1b.name,
            "records": [
                {"code": "FUTURE_A", "rank": 1, "confidence": 0.9,
                 "source": "sidecar"},
                {"code": "FUTURE_B", "rank": 2, "confidence": 0.8,
                 "source": "sidecar"},
            ]}},
    }), encoding="utf-8")
    imp = apply_for_imports(lib, [(pid1b, fh1b, str(p1b.parent))])
    imp_err = str((imp.get("failed") or [{}])[0].get("error", ""))
    old1b = lib.conn.execute(
        "SELECT species_code, source FROM records WHERE photo_id=?",
        (pid1b,)).fetchall()
    check("unrecognized" in imp_err and len(old1b) == 1
          and old1b[0]["species_code"] == "OLD1",
          f"A11: 导入回填全未知时不静默成功且保留原标注 ({imp})")
    sc_path.unlink()

    # 2) 已知 + 未知混合：只应用可识别记录
    pid2, p2 = new_photo("mix.jpg")
    lib.conn.execute(
        "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
        "VALUES(?, 'OLD1', 1, 0.85, 'detect')", (pid2,))
    lib.conn.commit()
    entry_mix = {"records": [
        {"code": "UNKNOWN_X", "rank": 1, "confidence": 0.9, "source": "sidecar"},
        {"code": "KNOWN2", "rank": 2, "confidence": 0.8, "source": "sidecar"},
        {"code": "UNKNOWN_Y", "confirmed": "KNOWN1", "rank": 3,
         "confidence": 0.7, "source": "sidecar"},
    ]}
    done2 = apply_entry(lib, pid2, entry_mix)
    recs2 = lib.conn.execute(
        "SELECT species_code, confirmed_code, rank FROM records WHERE photo_id=? "
        "ORDER BY rank", (pid2,)).fetchall()
    check(done2["records"] is True and done2.get("unsupported") is False
          and done2.get("records_status") == "partial"
          and done2.get("records_skipped") == 1
          and "UNKNOWN_X" in (done2.get("unrecognized_codes") or []),
          f"A11: 混合条目返回 partial + 跳过诊断 ({done2})")
    check([(r["species_code"], r["confirmed_code"]) for r in recs2]
          == [("KNOWN2", None), ("KNOWN1", "KNOWN1")],
          f"A11: 只应用可识别有效记录（未知代码不可入库） ({[dict(r) for r in recs2]})")

    # 3) 人工确认记录保护
    pid3, p3 = new_photo("human.jpg")
    lib.conn.execute(
        "INSERT INTO records(photo_id,species_code,rank,confidence,source,"
        "confirmed_code,reviewed) VALUES(?, 'KNOWN1', 1, 0.99, 'manual', "
        "'KNOWN2', 1)", (pid3,))
    lib.conn.commit()
    done3 = apply_entry(lib, pid3, {"records": [
        {"code": "KNOWN1", "rank": 1, "confidence": 0.9, "source": "sidecar"}]})
    recs3 = lib.conn.execute(
        "SELECT species_code, confirmed_code, source, review_ok FROM ("
        "SELECT species_code, confirmed_code, source, reviewed AS review_ok "
        "FROM records WHERE photo_id=?)", (pid3,)).fetchall()
    check(done3["records"] is False
          and done3.get("records_status") == "human_kept"
          and len(recs3) == 1
          and recs3[0]["species_code"] == "KNOWN1"
          and recs3[0]["confirmed_code"] == "KNOWN2"
          and recs3[0]["source"] == "manual",
          "A11: 人工确认记录继续受保护，不被 Sidecar 覆盖")

    # 4) 应用过程中异常 → SAVEPOINT 整条回滚（含旧记录与 rating）
    pid4, p4 = new_photo("fail.jpg")
    lib.conn.execute(
        "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
        "VALUES(?, 'OLD1', 1, 0.88, 'detect')", (pid4,))
    lib.conn.commit()
    lib.conn.execute(
        "CREATE TRIGGER fail_a11 BEFORE INSERT ON records "
        "WHEN NEW.photo_id=%d BEGIN SELECT RAISE(ABORT, 'injected_a11'); END"
        % pid4)
    lib.conn.commit()
    raised = False
    try:
        apply_entry(lib, pid4, {
            "records": [{"code": "KNOWN2", "rank": 1, "confidence": 0.9,
                         "source": "sidecar"}],
            "rating": 5, "aesthetic": 8.5})
    except Exception as exc:
        raised = "injected_a11" in str(exc)
    lib.conn.execute("DROP TRIGGER fail_a11")
    lib.conn.commit()
    recs4 = lib.conn.execute(
        "SELECT species_code FROM records WHERE photo_id=?", (pid4,)).fetchall()
    row4 = lib.conn.execute(
        "SELECT rating, aesthetic FROM photos WHERE id=?", (pid4,)).fetchone()
    check(raised, "A11: 注入异常正常传播")
    check(len(recs4) == 1 and recs4[0]["species_code"] == "OLD1"
          and row4["rating"] == 0 and row4["aesthetic"] is None,
          "A11: 异常时 SAVEPOINT 回滚旧记录与同条 rating/aesthetic 修改")
    lib.close()


# =====================================================================
# C5 / C7 / B3 / D1
# =====================================================================
def test_c5_mark_undo_lifecycle(base: Path):
    print("\n[C5] MarkUndo 弱引用/gc/关闭图库/重新打开同路径")
    import gc
    import weakref
    from app.db import Library
    from app.core.mark_undo import MarkUndo
    root = base / "c5_lib"
    lib = Library(root)
    add_species(lib, "TSP")
    bid = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
    p = make_jpg(base / "c5_src" / "a.jpg")
    import app.media as media
    pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 320, 240, bid)
    lib.conn.commit()
    mu = MarkUndo.get(lib)
    mu.push_rating([pid], 4)
    lib.set_rating([pid], 4)
    ref = weakref.ref(lib)
    del lib
    gc.collect()
    check(ref() is None, "C5: 缓存/撤销实例不间接强引用 Library（可被 gc）")
    lib2 = Library(root)
    mu2 = MarkUndo.get(lib2)
    check(mu2 is not mu and mu2.can_undo() is False,
          "C5: 重新打开同路径图库得到新撤销实例（旧栈不串库）")
    # 旧实例指向已销毁库 → 不可操作
    fail = mu.undo()
    check(isinstance(fail, dict) and fail.get("ok") is False
          and fail.get("error") == "library_closed",
          f"C5: 旧 MarkUndo 不可继续操作已销毁图库 ({fail})")
    mu2.push_rating([pid], 3)
    lib2.set_rating([pid], 3)
    lib2.close()
    check(MarkUndo.__module__  # keep import used
          and not any(getattr(v[1], "_lib_ref", lambda: None)() is lib2
                      for v in __import__("app.core.mark_undo", fromlist=["_CACHE"])._CACHE.values()),
          "C5: Library.close() 清理撤销缓存")
    try:
        MarkUndo.get(lib2)
        check(False, "C5: 已关闭 Library 的 MarkUndo.get 应拒绝")
    except RuntimeError:
        check(True, "C5: 已关闭 Library 的 MarkUndo.get 明确拒绝")
    # 关闭后旧实例 undo 失败不误操作
    close_fail = mu2.undo()
    check(isinstance(close_fail, dict) and close_fail.get("ok") is False
          and close_fail.get("error") == "library_closed",
          "C5: 已关闭图库的撤销实例不可被错误使用")


def test_c7_sidecar_version(base: Path):
    print("\n[C7] Sidecar 版本解析/未知 major 不降级/未知字段保留")
    from app.db import Library
    from app.core import sidecar as sc
    import app.media as media
    root = base / "c7_lib"
    lib = Library(root)
    add_species(lib, "TSP")
    bid = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
    folder = base / "c7_folder"
    p = make_jpg(folder / "bird.jpg")
    pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 320, 240, bid)
    lib.conn.commit()
    # 未知 major /2
    f2 = {"format": "birdtrace-sidecar/2", "future_top": {"a": 1},
          "photos": {media.file_hash(p): {"file": "bird.jpg", "rating": 5,
                                          "content_sha256": media.strong_file_hash(p)}}}
    sp = sc.sidecar_path(folder)
    raw2 = json.dumps(f2).encode("utf-8")
    sp.write_bytes(raw2)
    st = sc.read_sidecar_detailed(folder)
    check(st["status"] == "unsupported_version" and st.get("major") == 2,
          f"C7: 明确识别未知 major 版本 ({st['status']}, {st.get('error')})")
    exp = sc.export_folder(lib, folder)
    check(exp is None and sp.read_bytes() == raw2,
          "C7: 未知 major 不得按旧格式重写/降级（原件逐字节保留）")
    lib2 = Library(base / "c7_lib2")
    add_species(lib2, "TSP")
    pid2 = lib2.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                          p.stat().st_mtime, 320, 240, 0)
    lib2.conn.commit()
    imp = sc.apply_for_imports(lib2, [(pid2, media.file_hash(p), str(folder))])
    check(imp.get("failed") and "unsupported" in
          str(imp["failed"][0].get("error", "")).lower(),
          f"C7: 新版本文件被旧版本回填时明确失败并保留原件 ({imp})")
    check(int(lib2.conn.execute(
        "SELECT rating FROM photos WHERE id=?", (pid2,)).fetchone()["rating"]) == 0,
        "C7: 未知版本 Sidecar 不被静默应用")
    # /1 未知顶层字段/条目字段保留
    h = media.file_hash(p)
    f1 = {"format": "birdtrace-sidecar/1", "unknown_top": "keep-top",
          "photos": {h: {"file": "bird.jpg", "unknown_photo": "keep-photo",
                         "tags": ["stale-tag"],
                         "rating": 3, "content_sha256": media.strong_file_hash(p)}}}
    sp.write_text(json.dumps(f1), encoding="utf-8")
    exp1 = sc.export_folder(lib, folder)
    doc = json.loads(sp.read_text(encoding="utf-8"))
    check(exp1 == sp and doc.get("unknown_top") == "keep-top"
          and doc["photos"].get(h, {}).get("unknown_photo") == "keep-photo",
          "C7: major=1 导出保留未知顶层/照片条目字段")
    check("tags" not in doc["photos"].get(h, {}),
          "C7: 本库已清空的已知条目字段（tags）不从旧 Sidecar 回填")
    lib.close()
    lib2.close()


def test_b3_scan_sources_errors(base: Path):
    print("\n[B3] scan_sources 目录遍历错误报告与部分结果")
    import app.core.importer as imp
    from pathlib import Path
    src = base / "b3_src"
    (src / "good").mkdir(parents=True)
    make_jpg(src / "good" / "a.jpg")
    make_jpg(src / "top.jpg")
    orig_walk = imp.os.walk

    def bad_walk(root_path, *a, **k):
        onerror = k.get("onerror")
        for dp, dns, fns in orig_walk(root_path, *a, **k):
            if onerror is not None:
                onerror(PermissionError(13, "injected unreadable", str(Path(dp) / "blocked")))
            for nm in sorted(fns):
                yield dp, dns, [nm]
            return

    imp.os.walk = bad_walk
    try:
        res = imp.scan_sources([src], recursive=True)
    finally:
        imp.os.walk = orig_walk
    names = sorted(x.name for x in res)
    check(isinstance(res, list) and set(names) >= {"top.jpg"}
          or "a.jpg" in names,
          f"B3: 单目录读取错误时保留已成功扫描结果 ({names})")
    check(res.complete is False and res.errors
          and any("injected unreadable" in e.get("error", "")
                  for e in res.errors),
          f"B3: 返回结果表达扫描不完整并记录目录错误 ({res.errors})")
    # 非递归 scandir 失败 + 另一目录成功
    src2 = base / "b3_src2"
    src2.mkdir()
    make_jpg(src2 / "ok.jpg")
    orig_scandir = imp.os.scandir

    def bad_scandir(p):
        if os.path.normcase(str(p)) == os.path.normcase(str(src)):
            raise PermissionError(13, "injected scandir denied", str(p))
        return orig_scandir(p)

    imp.os.scandir = bad_scandir
    try:
        res2 = imp.scan_sources([src, src2 / "ok.jpg"], recursive=False)
    finally:
        imp.os.scandir = orig_scandir
    check(any(x.name == "ok.jpg" for x in res2)
          and res2.complete is False
          and any(e.get("stage") == "scandir" for e in res2.errors),
          f"B3: 部分路径失败不丢弃其他成功结果 ({[x.name for x in res2]}, {res2.errors})")
    # 全部成功 complete=True 无 errors
    res3 = imp.scan_sources([src2], recursive=True)
    check(res3.complete is True and not res3.errors and len(res3) == 1,
          "B3: 完整扫描 complete=True")


def test_d1_static_recovery_race(base: Path):
    print("\n[D1] 静态站恢复清理 TOCTOU 竞态注入（身份检查后替换目标）")
    from app.core import static_site as ss
    from app.core.fs_safety import norm_key as _nk
    parent = base / "d1" / "out_root"
    parent.mkdir(parents=True)
    dest = parent / "site"
    dest.mkdir()
    (dest / ss.SITE_MARKER_NAME).write_text(
        json.dumps(ss._site_marker_doc()), encoding="utf-8")
    (dest / "index.html").write_text("new", encoding="utf-8")
    stale = parent / ".site.old-abcdef12"
    stale.mkdir()
    (stale / ss.SITE_MARKER_NAME).write_text(
        json.dumps(ss._site_marker_doc()), encoding="utf-8")
    (stale / "old.txt").write_text("managed old", encoding="utf-8")
    sentinel = stale / "user_sentinel.txt"
    backup_stale = parent / "stale_saved_by_race"
    orig_rename = ss.os.rename
    swapped = {"done": False}

    def racing_rename(src, dst):
        # 身份复核通过、即将改名清理前，模拟 stale 被替换成用户目录
        try:
            hit = (_nk(Path(src)) == _nk(stale)
                   and ".cleanup-" in Path(dst).name
                   and not swapped["done"])
        except Exception:
            hit = False
        if hit:
            swapped["done"] = True
            orig_rename(stale, backup_stale)
            stale.mkdir()
            sentinel.write_text("user data must survive", encoding="utf-8")
        return orig_rename(src, dst)

    ss.os.rename = racing_rename
    try:
        ss._recover_interrupted_swap(dest)
    finally:
        ss.os.rename = orig_rename
    check(swapped["done"], "D1: 竞态注入已触发（清理改名时替换目录）")
    check(sentinel.is_file()
          and sentinel.read_text(encoding="utf-8") == "user data must survive",
          "D1: 检查后替换成用户目录 → 清理被身份复核阻止，用户文件未被删除")
    check(backup_stale.is_dir() and (backup_stale / "old.txt").is_file(),
          "D1: 原托管旧目录也未被误删")
    check((dest / "index.html").is_file(), "D1: 当前站点目录保持不变")

    # 恢复改名路径竞态：dest 不存在时 stale 被替换，不得把用户目录改名成 dest
    dest2 = parent / "site2"
    stale2 = parent / ".site2.old-12345678"
    stale2.mkdir()
    (stale2 / ss.SITE_MARKER_NAME).write_text(
        json.dumps(ss._site_marker_doc()), encoding="utf-8")
    backup2 = parent / "stale2_saved"
    swapped2 = {"done": False}

    def racing_rename2(src, dst):
        try:
            hit = (_nk(Path(src)) == _nk(stale2)
                   and _nk(Path(dst)) == _nk(dest2)
                   and not swapped2["done"])
        except Exception:
            hit = False
        if hit:
            swapped2["done"] = True
            orig_rename(stale2, backup2)
            stale2.mkdir()
            (stale2 / "user2.txt").write_text("user2", encoding="utf-8")
        return orig_rename(src, dst)

    ss.os.rename = racing_rename2
    try:
        ss._recover_interrupted_swap(dest2)
    finally:
        ss.os.rename = orig_rename
    check(swapped2["done"], "D1: 恢复改名竞态注入已触发")
    check((stale2 / "user2.txt").is_file() and not dest2.exists(),
          "D1: 恢复改名路径同样复核身份（竞态目标不被移动成站点）")


# =====================================================================
# A4 / A5
# =====================================================================
def test_a4_a5_quarantine(base: Path):
    print("\n[A4/A5] 隔离区 DB 提交后不反向回滚 + 日志逐项结构校验")
    from app.db import Library
    from app.core import quarantine_ops as qo
    import app.media as media
    root = base / "a4_lib"
    lib = Library(root)
    add_species(lib, "TSP")
    bid = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
    p = make_jpg(base / "a4_src" / "q.jpg")
    sha0 = sha_file(p)
    pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 320, 240, bid)
    lib.conn.commit()

    # A4 move: DB 已提交后写 db_committed 日志失败 → 不回滚文件
    orig_wj = qo._write_journal

    def flaky_journal(root_arg, op):
        if any(e.get("state") == "db_committed"
               for e in (op.get("entries") or [])):
            raise OSError("injected post-commit journal failure")
        return orig_wj(root_arg, op)

    qo._write_journal = flaky_journal
    try:
        res = lib.quarantine_move([pid])
    finally:
        qo._write_journal = orig_wj
    prow = lib.conn.execute(
        "SELECT path FROM photos WHERE id=?", (pid,)).fetchone()
    qrow = lib.conn.execute(
        "SELECT id, quar_path, orig_path FROM quarantine WHERE photo_id=? "
        "AND restored_at IS NULL", (pid,)).fetchone()
    jfiles = list((root / "quarantine_ops").glob("*.json"))
    check(pid in [x[0] for x in res["failed"]] and pid not in res["moved"],
          f"A4: 提交后日志写失败返回明确失败 ({res['failed']})")
    check(qrow is not None and prow["path"] == qrow["quar_path"]
          and Path(prow["path"]).is_file()
          and sha_file(Path(prow["path"])) == sha0,
          "A4: DB/文件都停在已隔离位置，未执行反向回滚")
    check(not p.exists(), "A4: 同卷源文件仍已被移走（未回到原路径造成 DB 不一致）")
    check(bool(jfiles), "A4: 恢复日志保留，可被重启恢复")
    rec = qo.recover_quarantine_ops(lib, wait=2.0)
    check(rec.get("ok") is True
          and not list((root / "quarantine_ops").glob("*.json"))
          and Path(prow["path"]).is_file() and not p.exists(),
          f"A4: 重启恢复识别 DB 已提交并安全收尾 ({rec})")

    # A4 restore: DB 已提交后日志写失败 → 不回滚文件
    qid = qrow["id"]
    qo._write_journal = flaky_journal
    try:
        rres = lib.quarantine_restore([qid])
    finally:
        qo._write_journal = orig_wj
    prow2 = lib.conn.execute(
        "SELECT path FROM photos WHERE id=?", (pid,)).fetchone()
    q2 = lib.conn.execute(
        "SELECT restored_at FROM quarantine WHERE id=?", (qid,)).fetchone()
    check(qid in [x[0] for x in rres["failed"]] and qid not in rres["restored"],
          f"A4: 恢复提交后日志失败返回明确失败 ({rres['failed']})")
    check(prow2["path"] == str(p) and p.is_file() and sha_file(p) == sha0
          and q2 is not None and q2["restored_at"],
          "A4: 恢复 DB 已提交且文件位于原路径，未反向回滚回隔离区")
    check(bool(list((root / "quarantine_ops").glob("*.json"))),
          "A4: 恢复日志保留待重启收尾")
    rec2 = qo.recover_quarantine_ops(lib, wait=2.0)
    check(rec2.get("ok") is True
          and not list((root / "quarantine_ops").glob("*.json"))
          and p.is_file() and prow2["path"] == str(p),
          f"A4: 恢复重启后安全收尾 ({rec2})")

    # A4 cleanup 失败（提交后）也不回滚
    p2 = make_jpg(base / "a4_src" / "q2.jpg")
    sha2 = sha_file(p2)
    pid2 = lib.add_photo(str(p2), media.file_hash(p2), p2.stat().st_size,
                         p2.stat().st_mtime, 320, 240, bid)
    lib.conn.commit()
    orig_cleanup = qo._cleanup_committed_entry

    def fail_cleanup(entry):
        raise OSError("injected cleanup failure after commit")

    qo._cleanup_committed_entry = fail_cleanup
    try:
        res2 = lib.quarantine_move([pid2])
    finally:
        qo._cleanup_committed_entry = orig_cleanup
    prow3 = lib.conn.execute(
        "SELECT path FROM photos WHERE id=?", (pid2,)).fetchone()
    check(pid2 in [x[0] for x in res2["failed"]]
          and prow3["path"] != str(p2) and Path(prow3["path"]).is_file()
          and sha_file(Path(prow3["path"])) == sha2,
          "A4: DB 提交后清理失败不回滚文件，保留在隔离区")
    rec3 = qo.recover_quarantine_ops(lib, wait=2.0)
    check(rec3.get("ok") is True
          and Path(prow3["path"]).is_file()
          and not list((root / "quarantine_ops").glob("*.json")),
          f"A4: 清理失败后重启恢复完成 ({rec3})")

    # A5: 构造合法 JSON 但各类非法 journal（不得移动文件/不得删除/改名）
    jd = root / "quarantine_ops"
    jd.mkdir(exist_ok=True)
    srcf = base / "a5_src" / "stay.jpg"
    make_jpg(srcf)
    dstf = base / "a5_dest" / "stay.jpg"
    def mk(kind="move", fmt="quarantine-op/1"):
        return {
            "format": fmt, "op_id": "x", "kind": kind,
            "entries": [{"idx": 0, "photo_id": 999, "state": "planned",
                         "files": [{"role": "main", "src": str(srcf),
                                    "dst": str(dstf), "sha256": sha_file(srcf),
                                    "size": srcf.stat().st_size, "mode": "",
                                    "state": "planned", "tmp": None}]}],
        }
    base_op = mk()
    bad_ops = {
        "q_null_entry": {**mk(), "entries": [None]},
        "q_str_entry": {**mk(), "entries": ["x"]},
        "q_num_entry": {**mk(), "entries": [42]},
        "q_empty_obj": {**mk(), "entries": [{}]},
        "q_missing_fields": {**mk(), "entries": [{"idx": 0, "state": "planned"}]},
        "q_bad_kind": {**mk(), "kind": "unknown_move_kind"},
        "q_bad_entry_state": {**mk(), "entries": [
            {**base_op["entries"][0], "state": "mystery"}]},
        "q_bad_file_type": {**mk(), "entries": [
            {**base_op["entries"][0], "files": [None]}]},
        "q_missing_role": {**mk(), "entries": [
            {**base_op["entries"][0], "files": [
                {k: v for k, v in base_op["entries"][0]["files"][0].items()
                 if k != "role"}]}]},
        "q_bad_sha": {**mk(), "entries": [
            {**base_op["entries"][0], "files": [
                {**base_op["entries"][0]["files"][0], "sha256": "xyz"}]}]},
        "q_relative_src": {**mk(), "entries": [
            {**base_op["entries"][0], "files": [
                {**base_op["entries"][0]["files"][0], "src": "relative.jpg"}]}]},
        "q_restore_no_qid": {**mk(kind="restore"), "entries": [
            {**base_op["entries"][0], "state": "planned"}]},
        "q_bad_format": {**mk(), "format": "quarantine-op/9"},
        "q_empty_entries": {**mk(), "entries": []},
        "q_dup_idx": {**mk(), "entries": [
            base_op["entries"][0], {**base_op["entries"][0],
                                    "files": [{**base_op["entries"][0]["files"][0],
                                              "dst": str(dstf) + ".2"}]}]},
    }
    qop_id = "Q" + "".join(ch for ch in "0" if False)
    paths = {}
    for i, (name, op) in enumerate(bad_ops.items()):
        op = json.loads(json.dumps(op))
        op["op_id"] = "bad%02d" % i
        pth = jd / (op["op_id"] + ".json")
        pth.write_text(json.dumps(op, ensure_ascii=False), encoding="utf-8")
        paths[op["op_id"]] = (pth, pth.read_bytes())
    corrupt = jd / "badcorrupt.json"
    corrupt.write_text("{BROKEN JSON", encoding="utf-8")
    paths["badcorrupt"] = (corrupt, corrupt.read_bytes())
    before_bytes = {k: v[1] for k, v in paths.items()}
    rec5 = qo.recover_quarantine_ops(lib, wait=2.0)
    check(rec5.get("ok") is False and len(rec5.get("errors") or []) >= len(paths),
          f"A5: 非法日志全部报错进入人工处理 ({len(rec5.get('errors') or [])} errors)")
    check(all(p.is_file() and p.read_bytes() == before_bytes[k]
              for k, (p, _b) in paths.items()),
          "A5: 损坏/非法日志原件逐字节保留，不跳过不删除不改名")
    check(srcf.is_file() and not dstf.exists(),
          "A5: 未知 kind/非法 entry 不得落入默认文件移动分支（文件未动）")
    lib.close()


# =====================================================================
# A6 / A7
# =====================================================================
def test_a6_a7_startup_gate(base: Path):
    print("\n[A6/A7] 恢复失败启动门禁 + 持久 attention/.corrupt 检查 + 审计解除")
    from _db_recovery_testkit import StubUI
    from app.db import Library
    from app.core import db_recovery as R
    from app.core import db_reconcile as RC
    import app.media as media
    from pathlib import Path

    # A6: quarantine recovery 失败阻断启动
    root = base / "a6_quar_root"
    lib = Library(root)
    add_species(lib, "TSP")
    lib.close()
    qd = root / "quarantine_ops"
    qd.mkdir(exist_ok=True)
    (qd / "Qbad.json").write_text(json.dumps({
        "format": "quarantine-op/1", "op_id": "Qbad", "kind": "weird",
        "entries": []}), encoding="utf-8")
    ui = StubUI()
    gate = R.startup_gate(root, ui=ui, lock_wait=2.0)
    check(gate.status == "blocked" and gate.reason == "recovery_incomplete",
          f"A6: 隔离区恢复失败阻断启动 ({gate.status}/{gate.reason})")
    check(bool(ui.blocked) and "quarantine" in str(ui.blocked[-1]).lower(),
          f"A6: 给出明确用户可见说明 ({ui.blocked[-1] if ui.blocked else None})")
    check((qd / "Qbad.json").is_file(), "A6: 隔离区损坏日志证据保留")

    # A6: identity recovery 失败阻断启动 + 证据保留
    root2 = base / "a6_ident_root"
    lib2 = Library(root2)
    add_species(lib2, "TSP")
    lib2.close()
    pend = root2 / "xmp_identity_pending.json"
    pend.write_text("{CORRUPT-PENDING", encoding="utf-8")
    ui2 = StubUI()
    gate2 = R.startup_gate(root2, ui=ui2, lock_wait=2.0)
    check(gate2.status == "blocked" and gate2.reason == "recovery_incomplete",
          f"A6: 身份刷新恢复失败阻断启动 ({gate2.status}/{gate2.reason})")
    check(bool(ui2.blocked) and "identity" in str(ui2.blocked[-1]).lower(),
          "A6: 身份恢复失败有明确用户可见处理")
    check(pend.read_text(encoding="utf-8") == "{CORRUPT-PENDING",
          "A6: 损坏身份队列原件保留")
    check(bool(list((root2 / "recovery_reports").glob("diag_corrupt_*"))),
          "A6: 损坏身份队列另存诊断证据")

    # A7: corrupt ops journal → 第一次启动发现 → 第二次仍阻断 → 审计解除
    root3 = base / "a7_root"
    lib3 = Library(root3)
    add_species(lib3, "TSP")
    lib3.close()
    jdir = root3 / "ops_journal"
    jdir.mkdir(exist_ok=True)
    bad = jdir / "bad.json"
    bad.write_text("{BROKEN_OPS_JOURNAL", encoding="utf-8")
    notices = []
    rinfo = RC.reconcile_ops_journal(root3, notices=notices)
    check(rinfo.get("converged") is False and rinfo.get("needs_user"),
          f"A7: 第一次遇到损坏日志不收敛 ({rinfo.get('message')})")
    cfiles = list(jdir.glob("*.corrupt-*"))
    check(bool(cfiles) and not bad.exists(),
          "A7: 损坏日志改名留证（.corrupt-*）")
    att = root3 / "_needs_attention.json"
    check(att.is_file(), "A7: 根目录 _needs_attention.json 已记录")
    ui3a = StubUI()
    gate3a = R.startup_gate(root3, ui=ui3a, lock_wait=2.0)
    check(gate3a.status == "blocked" and gate3a.reason in (
        "attention_pending", "attention_state_unknown"),
        f"A7: 第一次启动仍阻断 ({gate3a.status}/{gate3a.reason})")
    ui3b = StubUI()
    gate3b = R.startup_gate(root3, ui=ui3b, lock_wait=2.0)
    check(gate3b.status == "blocked" and gate3b.reason in (
        "attention_pending", "attention_state_unknown"),
        f"A7: 第二次启动仍识别未解决状态并阻断 ({gate3b.status}/{gate3b.reason})")
    # 仅删除 attention 文件但 corrupt 文件仍在 → 仍阻断
    att.unlink()
    ui3c = StubUI()
    gate3c = R.startup_gate(root3, ui=ui3c, lock_wait=2.0)
    check(gate3c.status == "blocked" and gate3c.reason == "attention_pending",
          f"A7: .corrupt-* 持续参与启动安全判断 ({gate3c.status}/{gate3c.reason})")
    # 明确审计解除
    res_att = R.resolve_attention(root3, "人工确认损坏日志已处理并留档")
    check(res_att.get("ok") is True and Path(res_att.get("audit", "")).is_file(),
          f"A7: 明确处理并写审计后端解除 ({res_att})")
    check(cfiles[0].is_file(), "A7: 解除 attention 后 .corrupt-* 原件仍保留")
    ui3d = StubUI()
    gate3d = R.startup_gate(root3, ui=ui3d, lock_wait=2.0)
    check(gate3d.status == "ready" and gate3d.library is not None,
          f"A7: 记录审计后再次启动放行 ({gate3d.status}/{gate3d.reason})")
    if gate3d.library is not None:
        gate3d.library.close()
    # A7: 根 _needs_attention.json 自身损坏 → 不视为 clean
    root4 = base / "a7_att_corrupt"
    lib4 = Library(root4)
    lib4.close()
    (root4 / "_needs_attention.json").write_text("{BAD-ATTENTION", encoding="utf-8")
    ui4 = StubUI()
    gate4 = R.startup_gate(root4, ui=ui4, lock_wait=2.0)
    check(gate4.status == "blocked" and gate4.reason == "attention_state_unknown",
          f"A7: 损坏 attention 文件阻断启动 ({gate4.status}/{gate4.reason})")
    check((root4 / "_needs_attention.json").read_text(encoding="utf-8")
          == "{BAD-ATTENTION", "A7: 损坏 attention 原件保留")
    check(bool(list((root4 / "recovery_reports").glob("diag_corrupt_*"))),
          "A7: 损坏 attention 另存诊断证据")


# =====================================================================
# A8 / A9
# =====================================================================
def test_a8_a9_data_pack(base: Path):
    print("\n[A8/A9] data_pack apply_state 逐项校验 + committed 写入失败 fail closed")
    from app.core import data_pack as dp
    from app.core import data_pack as _dp

    class FakeLib:
        def __init__(self, root):
            self.root = root
            self.store = {}
            root.mkdir(parents=True, exist_ok=True)

        def get_setting(self, k, default=""):
            return self.store.get(k, default)

        def set_setting(self, k, v):
            self.store[k] = v

    def env(tag):
        b = base / "a8" / tag
        app = b / "assets" / "data"
        app.mkdir(parents=True)
        (app / "regions.json").write_bytes(b'{"v":0}')
        (app / "cn_name_overrides.json").write_bytes(b'{"c":0}')
        lib = FakeLib(b / "lib")
        ud = lib.root / "data_update"
        pend = ud / "pending"
        pend.mkdir(parents=True)
        (pend / "regions.json").write_bytes(b'{"v":1}')
        (pend / "manifest.json").write_text(json.dumps({
            "format": "birdtrace-data", "data_version": "v-test",
            "files": [{"path": "regions.json", "sha256": shab(b'{"v":1}'),
                       "size": len(b'{"v":1}')}]}), encoding="utf-8")
        return app, lib, ud, pend

    def state_for(app, lib, ud, tag_state="replacing", path="regions.json",
                  existed=True, old_sha=None, new_sha=None, backup=None):
        old_b = b'{"v":0}'
        new_b = b'{"v":1}'
        bdir = lib.root / "data_backup" / "old"
        bdir.mkdir(parents=True, exist_ok=True)
        (bdir / "regions.json").write_bytes(old_b)
        st = {
            "format": "birdtrace-data-apply/1", "state": tag_state,
            "ts": "20261217-120000",
            "backup": str(backup if backup is not None else bdir),
            "data_version": "v-test",
            "files": [{"path": path, "existed": existed,
                       "old_sha256": old_sha if old_sha is not None else shab(old_b),
                       "new_sha256": new_sha if new_sha is not None else shab(new_b)}],
        }
        dp._write_apply_state(ud, st)
        return st

    # malformed entries
    for tag, mutate in [
        ("entry_null", lambda s: s["files"].__setitem__(0, None)),
        ("path_escape", lambda s: s["files"][0].__setitem__("path", "../evil.json")),
        ("sha_bad", lambda s: s["files"][0].__setitem__("new_sha256", "xyz")),
        ("state_unknown", lambda s: s.__setitem__("state", "future_state")),
        ("backup_escape", lambda s: s.__setitem__(
            "backup", str(base / "a8" / "outside_backup"))),
        ("format_bad", lambda s: s.__setitem__("format", "birdtrace-data-apply/9")),
    ]:
        app, lib, ud, pend = env(tag)
        (app / "regions.json").write_bytes(b'{"v":0}')
        old_app = {p.name: p.read_bytes() for p in app.iterdir()}
        st = state_for(app, lib, ud)
        mutate(st)
        dp._write_apply_state(ud, st)
        sp = ud / "apply_state.json"
        raw_st = sp.read_bytes()
        out = dp.apply_pending(app, lib, log=lambda *a: None)
        check(out.get("blocked") is True and out.get("reason") == "apply_state_corrupt",
              f"A8[{tag}]: 非结构/越界状态 fail closed blocked ({out.get('reason')})")
        check({p.name: p.read_bytes() for p in app.iterdir()} == old_app,
              f"A8[{tag}]: 未修改任何程序文件")
        check(sp.is_file() and sp.read_bytes() == raw_st,
              f"A8[{tag}]: 原始 apply_state 保留（不当作不存在）")
        # 第二次启动仍阻断
        out2 = dp.apply_pending(app, lib, log=lambda *a: None)
        check(out2.get("blocked") is True,
              f"A8[{tag}]: 第二次启动仍 fail closed")

    # backup 文件缺失：state 合法但回滚源缺失 → blocked rollback_failed，旧文件保持
    app, lib, ud, pend = env("backup_missing")
    (app / "regions.json").write_bytes(b'{"v":0}')
    (app / "regions.json").write_bytes(b'{"v":1}')  # 模拟已替换一半
    st = state_for(app, lib, ud)
    bdir = Path(st["backup"])
    (bdir / "regions.json").unlink()
    out = dp.apply_pending(app, lib, log=lambda *a: None)
    check(out.get("blocked") is True and out.get("reason") == "rollback_failed"
          and out.get("rollback_errors"),
          f"A8[backup_missing]: 备份缺失 fail closed ({out.get('reason')})")
    out2 = dp.apply_pending(app, lib, log=lambda *a: None)
    check(out2.get("blocked") is True, "A8[backup_missing]: 重复启动仍阻断")

    # A9: committed 状态写入异常 → 回滚、不更新 applied/pending
    app, lib, ud, pend = env("commit_fail")
    old_app = {p.name: p.read_bytes() for p in app.iterdir()}
    orig_was = dp._write_apply_state

    def fail_on_commit(ud_arg, st_arg):
        if isinstance(st_arg, dict) and st_arg.get("state") == "committed":
            raise OSError("injected committed write failure")
        return orig_was(ud_arg, st_arg)

    dp._write_apply_state = fail_on_commit
    try:
        out = dp.apply_pending(app, lib, log=lambda *a: None)
    finally:
        dp._write_apply_state = orig_was
    check(out.get("applied") is False and out.get("reason") == "replace_failed"
          and "committed" in (out.get("detail") or ""),
          f"A9: committed 写入失败返回失败不冒充成功 ({out.get('reason')})")
    check({p.name: p.read_bytes() for p in app.iterdir()} == old_app,
          "A9: committed 写入失败后全部文件回滚到旧内容")
    check(lib.get_setting("data_version_applied", "") == ""
          and not (ud / "applied.json").exists()
          and (pend / "manifest.json").is_file(),
          "A9: 未更新已应用版本/未清理 pending")
    check(not (ud / "apply_state.json").exists(),
          "A9: 回滚成功后状态日志清理")
    # 恢复后下次启动正常应用
    out_retry = dp.apply_pending(app, lib, log=lambda *a: None)
    check(out_retry.get("applied") is True
          and lib.get_setting("data_version_applied") == "v-test",
          f"A9: 故障排除后再次启动正常应用 ({out_retry})")

    # A9: _write_apply_state 被替换为 no-op（未真正持久化）也必须回读发现
    app, lib, ud, pend = env("commit_noop")
    old_app = {p.name: p.read_bytes() for p in app.iterdir()}

    def noop_commit(ud_arg, st_arg):
        if isinstance(st_arg, dict) and st_arg.get("state") == "committed":
            return None
        return orig_was(ud_arg, st_arg)

    dp._write_apply_state = noop_commit
    try:
        outn = dp.apply_pending(app, lib, log=lambda *a: None)
    finally:
        dp._write_apply_state = orig_was
    check(outn.get("applied") is False
          and {p.name: p.read_bytes() for p in app.iterdir()} == old_app,
          f"A9: committed 写入未落盘被回读校验发现并回滚 ({outn.get('reason')})")

    # A9: 进程在 committed 写入前中断（磁盘仍 replacing）→ 下次启动回滚
    app, lib, ud, pend = env("commit_crash")
    old_app = {p.name: p.read_bytes() for p in app.iterdir()}
    child = r'''
import os, sys
from pathlib import Path
sys.path.insert(0, r"%s")
from app.core import data_pack as dp
app = Path(r"%s"); root = Path(r"%s")
class L:
    def __init__(self, root): self.root = root; self.store = {}
    def get_setting(self, k, default=""): return self.store.get(k, default)
    def set_setting(self, k, v): self.store[k] = v
lib = L(root)
orig = dp._write_apply_state
def st_wrap(ud, st):
    if isinstance(st, dict) and st.get("state") == "committed":
        os._exit(77)
    return orig(ud, st)
dp._write_apply_state = st_wrap
dp.apply_pending(app, lib, log=lambda *a: None)
os._exit(78)
''' % (str(PROJ), str(app), str(lib.root))
    pr = subprocess.run([sys.executable, "-c", child], capture_output=True,
                        text=True, timeout=60)
    check(pr.returncode == 77, f"A9: 子进程在 committed 落盘前中断 (rc={pr.returncode})")
    st_disk = json.loads((ud / "apply_state.json").read_text(encoding="utf-8"))
    check(st_disk.get("state") == "replacing",
          "A9: 中断后磁盘状态仍为 replacing（committed 尚未落盘）")
    rec_c = dp._recover_interrupted_apply(app, ud, lib)
    check(rec_c.get("ok") and rec_c.get("rolled_back")
          and {p.name: p.read_bytes() for p in app.iterdir()} == old_app,
          f"A9: committed 落盘前中断的下次恢复准确选择回滚 ({rec_c})")


# =====================================================================
# A10
# =====================================================================
def test_a10_credential_gate(base: Path):
    print("\n[A10] 公开凭据门禁失败关闭")
    sys.path.insert(0, str(PROJ / "packaging"))
    import credential_gate as cg
    dist = base / "a10_dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "assets" / "x.json").write_text("{}", encoding="utf-8")
    secret = b"SECRET_AMAP_TEST_1234567890"
    # 1) 正常显式值扫描命中/干净
    check(cg.verify_public_dist(dist, values=[secret], run_assert_pkg=False)["ok"],
          "A10: 干净包通过")
    # 2) 产物读取异常 → fail closed
    orig_read_bytes = cg.Path.read_bytes

    def bad_read(self):
        if self.name == "x.json":
            raise OSError(13, "injected read denied")
        return orig_read_bytes(self)

    cg.Path.read_bytes = bad_read
    try:
        res = cg.verify_public_dist(dist, values=[secret], run_assert_pkg=False)
    finally:
        cg.Path.read_bytes = orig_read_bytes
    check(res["ok"] is False
          and any("cannot read dist file" in x for x in res["problems"]),
          f"A10: 产物读取失败不得跳过 ({res['problems']})")
    # 3) 本机凭据 AST 解析失败 → fail closed，且错误不含密钥文本
    proj = base / "a10_proj"
    (proj / "app" / "core").mkdir(parents=True)
    bad_src = "def broken(:\n    SECRET = 'SECRET_TOKEN_VALUE_123456789'\n"  # secrets:ok
    (proj / "app" / "core" / "credentials_local.py").write_text(
        bad_src, encoding="utf-8")
    res2 = cg.verify_public_dist(dist, proj=proj, run_assert_pkg=False)
    txt = " ".join(res2.get("problems") or [])
    check(res2["ok"] is False
          and "local credential sources could not be verified" in txt
          and "SECRET_TOKEN_VALUE_123456789" not in txt,
          f"A10: AST 解析失败 fail closed 且错误信息不泄露密钥内容 ({txt[:120]})")
    # 4) 凭据读取 helper 加载/调用异常 → fail closed
    proj2 = base / "a10_proj2"
    (proj2 / "tools").mkdir(parents=True)
    (proj2 / "tools" / "_pkg_secrets.py").write_text(
        "def plain_keys():\n    raise RuntimeError('SECRET_FAIL_123456789')\n"
        "def mt_key():\n    return b''\n", encoding="utf-8")
    res3 = cg.verify_public_dist(dist, proj=proj2, run_assert_pkg=False)
    txt3 = " ".join(res3.get("problems") or [])
    check(res3["ok"] is False and "local credential sources" in txt3
          and "SECRET_FAIL" not in txt3,
          f"A10: 凭据来源读取异常 fail closed ({txt3[:100]})")
    # 5) 扫描范围无法确认（walk 错误）→ fail closed
    orig_walk = cg.os.walk

    def err_walk(top, *a, **k):
        onerror = k.get("onerror")
        if callable(onerror):
            try:
                onerror(PermissionError(13, "injected walk denied", str(top)))
            except Exception:
                pass
        return iter(())

    cg.os.walk = err_walk
    try:
        res4 = cg.verify_public_dist(dist, values=[secret], run_assert_pkg=False)
    finally:
        cg.os.walk = orig_walk
    check(res4["ok"] is False
          and any("cannot scan dist directory" in x for x in res4["problems"]),
          f"A10: 扫描范围不完整 fail closed ({res4['problems']})")


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="bt_crosscheck_data_"))
    try:
        test_a1_identity_xmp_sidecar(base)
        test_a2_a3_identity_queue(base)
        test_a11_sidecar_unknown_species(base)
        test_c5_mark_undo_lifecycle(base)
        test_c7_sidecar_version(base)
        test_b3_scan_sources_errors(base)
        test_d1_static_recovery_race(base)
        test_a4_a5_quarantine(base)
        test_a6_a7_startup_gate(base)
        test_a8_a9_data_pack(base)
        test_a10_credential_gate(base)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("\nCROSSCHECK_DATA RESULT:", "FAILED" if FAILED["v"] else "PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
