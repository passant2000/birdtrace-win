# -*- coding: utf-8 -*-
"""P1-10/11/12: XMP 外部修改保护、DB 文件指纹刷新与恢复、备份上限稳定分组。"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
FAILED = {"v": False}


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + str(msg), flush=True)
    if not cond:
        FAILED["v"] = True


def sha_file(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def make_jpg(dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    from PIL import Image
    Image.new("RGB", (96, 64), (100, 150, 120)).save(dst, "JPEG", quality=88)
    return dst


def main() -> int:
    from app.core import xmp_write as xw
    import app.media as media
    from app.db import Library
    from app.core import rating_sync
    from app.core.sidecar import read_sidecar_detailed, apply_for_imports

    td = Path(tempfile.mkdtemp(prefix="bt_p1_xmp_"))
    try:
        # ---------- [1] P1-10 外部修改冲突 ----------
        print("\n[1] P1-10 替换重试期间外部修改 → 不覆盖并保留冲突证据")
        p = make_jpg(td / "conflict" / "bird.jpg")
        xmp1 = xw.build_xmp(["普通翠鸟"], "2026-05-20", "© A", rating=4)
        r = xw.write_xmp_detailed(p, xmp1, backup_dir=td / "bk")
        check(r["ok"], "预置首次 XMP 写入成功")
        before = p.read_bytes()
        external = before + b"\x00"   # 外部新版本（字节已变，未被覆盖）
        ext_tmp = td / "conflict" / "ext_new.tmp"
        ext_tmp.write_bytes(external)
        orig_replace = os.replace
        calls = {"n": 0}

        def replace_then_modify(a, b):
            calls["n"] += 1
            if calls["n"] == 1:
                orig_replace(str(ext_tmp), str(b))   # 外部程序写入新版本
                raise PermissionError(13, "denied", None, 5)
            return orig_replace(a, b)

        os.replace = replace_then_modify
        try:
            res = xw.write_xmp_detailed(
                p, xw.build_xmp(["新种"], "2026-06-01", "© B", rating=5),
                backup_dir=td / "bk_conflict")
        finally:
            os.replace = orig_replace
        check(not res["ok"] and res["reason"] == "external_modified",
              f"重试中发现外部修改 → external_modified ({res.get('reason')})")
        check(calls["n"] == 1, f"冲突后立即中止，不再继续替换尝试 (calls={calls['n']})")
        check(p.read_bytes() == external, "外部软件的新版本被完整保留（未覆盖）")
        cp = res.get("conflict_path") or ""
        check(bool(cp) and Path(cp).is_file(), f"冲突证据文件已保存 ({cp})")
        if cp and Path(cp).is_file():
            doc = json.loads(Path(cp).read_text(encoding="utf-8"))
            check(doc.get("current_sha256") == hashlib.sha256(external).hexdigest()
                  and doc.get("expected_sha256") == hashlib.sha256(before).hexdigest(),
                  "冲突证据记录期望/当前内容指纹")
        check(not list((td / "conflict").glob("*.birdtrace-xmp-tmp")),
              "冲突中止后临时文件清理")
        # write_rating 同样不覆盖外部新版本
        p2 = make_jpg(td / "conflict" / "rating.jpg")
        xw.write_rating(p2, 2)
        before2 = p2.read_bytes()
        external2 = before2 + b"\x01"
        ext_tmp2 = td / "conflict" / "ext_new2.tmp"
        ext_tmp2.write_bytes(external2)
        calls2 = {"n": 0}

        def replace_then_modify2(a, b):
            calls2["n"] += 1
            if calls2["n"] == 1:
                orig_replace(str(ext_tmp2), str(b))
                raise PermissionError(13, "denied", None, 5)
            return orig_replace(a, b)

        os.replace = replace_then_modify2
        try:
            ok2 = xw.write_rating(p2, 5)
        finally:
            os.replace = orig_replace
        check(ok2 is False and calls2["n"] == 1,
              "write_rating 检测外部修改后中止（返回 False）")
        check(p2.read_bytes() == external2, "write_rating 不覆盖外部新版本")
        cdir2 = td / "conflict" / ".birdtrace_xmp_backup"
        check(bool(list(cdir2.glob("conflict_*.json"))),
              "write_rating 冲突证据另存")
        # 正常瞬时占用重试仍能成功
        p3 = make_jpg(td / "conflict" / "retry_ok.jpg")
        xw.write_xmp_detailed(p3, xmp1, backup_dir=td / "bk")
        calls3 = {"n": 0}

        def transient_then_ok(a, b):
            calls3["n"] += 1
            if calls3["n"] <= 2:
                raise PermissionError(13, "denied", None, 5)
            return orig_replace(a, b)

        os.replace = transient_then_ok
        try:
            r3 = xw.write_xmp_detailed(
                p3, xw.build_xmp(["新种"], "2026-06-01", "© B", rating=3),
                backup_dir=td / "bk_retry")
        finally:
            os.replace = orig_replace
        check(r3.get("ok") and calls3["n"] == 3,
              f"正常重试（无外部修改）成功 ({calls3['n']})")

        # ---------- [2] P1-11 XMP 写回后 DB 指纹刷新 + Sidecar 一致性 ----------
        print("\n[2] P1-11 写回后刷新 file_hash/size/mtime、Sidecar 导出与回填")
        root = td / "lib"
        lib = Library(root)
        lib.conn.execute(
            "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP','普通翠鸟','Common Kingfisher')")
        lib.conn.commit()
        src = make_jpg(td / "src" / "bird.jpg")
        bid = int(lib.conn.execute(
            "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
        old_hash = media.file_hash(src)
        pid = lib.add_photo(str(src), old_hash, src.stat().st_size,
                            src.stat().st_mtime, 64, 48, bid)
        lib.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
            "VALUES(?,?,1,0.9,'ai')", (pid, "TSP"))
        lib.conn.commit()
        lib.conn.execute(
            "UPDATE settings SET value='1' WHERE key='rating_writeback'")
        lib.conn.commit()
        # 打开开关（可能无 key 行）
        lib.conn.execute(
            "INSERT INTO settings(key,value) VALUES('rating_writeback','1') "
            "ON CONFLICT(key) DO UPDATE SET value='1'")
        # 写回星级（XMP 改变文件）
        rating_sync.set_rating(lib, [pid], 4)
        row = lib.conn.execute(
            "SELECT file_hash, size, mtime FROM photos WHERE id=?", (pid,)).fetchone()
        fresh_hash = media.file_hash(src)
        st = src.stat()
        check(row["file_hash"] == fresh_hash and fresh_hash != old_hash,
              f"DB file_hash 已刷新为新指纹 ({old_hash[:8]}→{fresh_hash[:8]})")
        check(int(row["size"]) == st.st_size
              and abs(float(row["mtime"]) - st.st_mtime) < 1e-5,
              "DB size/mtime 与写回后文件一致")
        # Sidecar 导出使用新 hash，不含旧 hash 同文件项
        sc_state = read_sidecar_detailed(src.parent)
        check(sc_state["status"] in ("missing", "ok", "empty"), "sidecar 状态正常")
        # 标记 dirty 并 flush（写回后刷新应已标 dirty）
        lib._mark_dirty_tx(photo_ids=[pid], commit=True)
        lib.flush_sidecars()
        sc_state = read_sidecar_detailed(src.parent)
        check(sc_state["status"] == "ok" and fresh_hash in sc_state["photos"]
              and old_hash not in sc_state["photos"],
              "Sidecar 只保留刷新后的照片身份（旧 hash 项已清理）")
        # 跨机器回填：新库复制文件与 sidecar
        root2 = td / "lib2"
        lib2 = Library(root2)
        lib2.conn.execute(
            "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP','普通翠鸟','Common Kingfisher')")
        lib2.conn.commit()
        f2 = td / "other_machine" / "folder2"
        f2.mkdir(parents=True)
        p2c = f2 / "bird.jpg"
        shutil.copy2(src, p2c)
        shutil.copy2(src.parent / ".birdtrace.json", f2 / ".birdtrace.json")
        bid2 = int(lib2.conn.execute(
            "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
        h2 = media.file_hash(p2c)
        pid2 = lib2.add_photo(str(p2c), h2, p2c.stat().st_size,
                              p2c.stat().st_mtime, 64, 48, bid2)
        lib2.conn.commit()
        res_imp = apply_for_imports(lib2, [(pid2, h2, str(f2))])
        r2 = lib2.conn.execute(
            "SELECT rating FROM photos WHERE id=?", (pid2,)).fetchone()["rating"]
        check(res_imp.get("restored", 0) >= 1 and r2 == 4,
              f"跨机器用新指纹回填成功 ({res_imp}, rating={r2})")

        # 2b: DB 指纹更新失败 → 明确状态 + 队列恢复
        print("\n[2b] DB 指纹刷新失败 → 记录失败状态并在下次启动恢复")
        srcb = make_jpg(td / "src" / "bird_b.jpg")
        hb0 = media.file_hash(srcb)
        pidb = lib.add_photo(str(srcb), hb0, srcb.stat().st_size,
                             srcb.stat().st_mtime, 64, 48, bid)
        lib.conn.commit()
        lib.conn.execute(
            "CREATE TRIGGER fail_identity BEFORE UPDATE OF file_hash ON photos "
            "WHEN OLD.id=%d BEGIN SELECT RAISE(ABORT, 'injected identity fail'); END"
            % pidb)
        lib.conn.commit()
        rating_sync.set_rating(lib, [pidb], 5)
        lib.conn.execute("DROP TRIGGER fail_identity")
        lib.conn.commit()
        rowb = lib.conn.execute(
            "SELECT file_hash FROM photos WHERE id=?", (pidb,)).fetchone()
        hb1 = media.file_hash(srcb)
        check(rowb["file_hash"] == hb0 and hb1 != hb0,
              "注入失败时 DB 仍为旧指纹（未伪装成功）")
        check(bool(getattr(lib, "xmp_conflicts", None))
              and any(x.get("reason") == "db_refresh_failed"
                      for x in lib.xmp_conflicts),
              "DB 刷新失败已记录在 xmp_conflicts（明确状态）")
        check((root / "xmp_identity_pending.json").is_file(),
              "待刷新队列文件保留")
        # 重启 Library 自动恢复
        lib.close()
        lib_re = Library(root)
        rowb2 = lib_re.conn.execute(
            "SELECT file_hash FROM photos WHERE id=?", (pidb,)).fetchone()
        check(rowb2["file_hash"] == hb1,
              "重启后待刷新队列恢复：DB 指纹等于当前文件")
        check(not (root / "xmp_identity_pending.json").exists(),
              "恢复后队列文件清理")
        lib_re.close()

        # ---------- [3] P1-12 备份保留上限稳定分组 ----------
        print("\n[3] P1-12 连续写回超过 20 份备份上限生效、不误删其他照片")
        p_a = make_jpg(td / "backup_test" / "photo_a.jpg")
        p_b = make_jpg(td / "backup_test" / "photo_b.jpg")
        bk = td / "xmp_backup_limit"
        # 两文件各写一次使既有 XMP 存在，再各写一次产生备份
        xw.write_xmp_detailed(p_a, xw.build_xmp(["A0"], "2026-01-01", "©", rating=1), backup_dir=bk)
        xw.write_xmp_detailed(p_b, xw.build_xmp(["B0"], "2026-01-01", "©", rating=1), backup_dir=bk)
        xw.write_xmp_detailed(p_a, xw.build_xmp(["A1"], "2026-01-02", "©", rating=2), backup_dir=bk)
        xw.write_xmp_detailed(p_b, xw.build_xmp(["B1"], "2026-01-02", "©", rating=2), backup_dir=bk)
        key_a = xw._stable_photo_key(p_a)
        key_b = xw._stable_photo_key(p_b)
        # 放一个不属于本照片的伪备份和无关文件，验证清理归属校验
        fake = bk / f"{key_a}_00000000-000000_fake.xmp"
        fake.write_bytes(b"not an xmp packet")
        unrelated = bk / "user_note.txt"
        unrelated.write_bytes(b"keep me")
        for i in range(3, 28):   # 再写 25 次，总备份应被压到 <= XMP_BACKUP_KEEP
            r = xw.write_xmp_detailed(
                p_a, xw.build_xmp([f"A{i}"], "2026-01-03", "©", rating=(i % 5) + 1),
                backup_dir=bk)
            check(r["ok"] or False, f"第 {i} 次写回成功") if not r["ok"] else None
        baks_a = sorted(bk.glob(f"{key_a}_*.xmp"))
        baks_a_valid = [x for x in baks_a if x.name != fake.name]
        baks_b = sorted(bk.glob(f"{key_b}_*.xmp"))
        check(len(baks_a_valid) <= xw.XMP_BACKUP_KEEP,
              f"照片A备份数量受上限约束 ({len(baks_a_valid)} <= {xw.XMP_BACKUP_KEEP})")
        check(len(baks_a_valid) == xw.XMP_BACKUP_KEEP,
              f"保留最近 {xw.XMP_BACKUP_KEEP} 份备份")
        check(len(baks_b) == 1 and baks_b[0].is_file(),
              "照片B的备份未被误删")
        check(fake.is_file(), "非 XMP 内容/伪同名前缀文件清理时不被误删")
        check(unrelated.is_file(), "无关文件不被删除")
        # 确认备份内容为最近写回前的 XMP
        if baks_a_valid:
            txt = baks_a_valid[-1].read_bytes()
            check(b"<x:xmpmeta" in txt or b"xpacket" in txt,
                  "清理后保留的备份是有效 XMP 包")
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("\nP1_XMP RESULT:", "FAILED" if FAILED["v"] else "PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
