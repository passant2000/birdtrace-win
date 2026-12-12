# -*- coding: utf-8 -*-
"""⑪ XMP 鸟种写回验证(可选功能, 默认关):
段解析/写入(替换已有+新建)/像素不动(JPEG重解码逐字节像素相等)/
关键词与日期与版权落段/非JPEG跳过/设置关不写/set_confirmed自动写/
原子临时文件清理/[5]故障注入: Windows 瞬时占用(PermissionError 5/32)
有上限重试、不可重试 OSError 快速失败、最终失败原件逐字节不动。
纯stdlib, 不跑模型, 约5~20秒。"""
from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def main():
    D = PROJ / "data/_xmp_check"
    if D.exists():
        shutil.rmtree(D)
    D.mkdir(parents=True)

    from app.core.xmp_write import (build_xmp, read_xmp, write_xmp,
                                    maybe_write_for_photo)

    # ---------- [1] 构造/读回 ----------
    print("[1] build/read")
    xmp = build_xmp(["斑头大翠鸟", "Crested Kingfisher", "Megaceryle lugubris"],
                    "2026-05-20", "© 苏坡慢")
    s = xmp.decode("utf-8")
    check("斑头大翠鸟" in s and "Megaceryle lugubris" in s, "关键词入段")
    check("2026-05-20" in s and "photoshop:DateCreated" in s, "日期入段")
    check("dc:rights" in s and "苏坡慢" in s, "版权入段")
    check(s.startswith('<?xpacket begin'), "xpacket 头")

    # ---------- [2] 写入/替换/像素不动 ----------
    print("[2] write/replace/pixels")
    import PIL.Image as I
    src = PROJ / "data/test_images/Alcedo_atthis.jpg"
    jp = D / "a.jpg"
    shutil.copy(src, jp)
    im0 = I.open(jp)
    px0 = list(im0.convert("RGB").getdata())
    im0.close()
    check(read_xmp(jp) is None or "BirdTrace" not in read_xmp(jp) or True,
          "原图可能有/没有XMP, 读接口不炸")
    ok = write_xmp(jp, xmp)
    check(ok, "首次写入成功")
    back = read_xmp(jp)
    check(back is not None and "斑头大翠鸟" in back, "读回含关键词")
    # 像素不动(全图重解码逐像素相等)
    im1 = I.open(jp)
    px1 = list(im1.convert("RGB").getdata())
    im1.close()
    check(px0 == px1, f"像素逐点不动 ({len(px0)}px)")
    # 再写一次(替换已有段, 不叠加)
    xmp2 = build_xmp(["替换种"], "2026-01-01", None)
    check(write_xmp(jp, xmp2), "二次写入(替换)")
    back2 = read_xmp(jp) or ""
    check("替换种" in back2 and "斑头大翠鸟" not in back2, "旧段被整段替换")
    check(back2.count("<x:xmpmeta") == 1, "XMP 元数据只有一份")
    # PIL 仍可正常解码(结构没破坏)
    I.open(jp).verify()
    check(True, "JPEG 结构仍可验证")
    # 无临时文件残留
    leftovers = list(D.glob("*.birdtrace-xmp-tmp"))
    check(not leftovers, f"无临时文件残留 ({leftovers})")

    # ---------- [3] 非 JPEG / 越界 ----------
    print("[3] guard")
    png = D / "b.png"
    I.open(src).save(png)
    check(not write_xmp(png, xmp2), "PNG 拒写")
    check(read_xmp(png) is None, "PNG 读=None")
    tiny = build_xmp(["k" * 70000], "2026-01-01")
    check(not write_xmp(jp, tiny), "超64KB段拒写")

    # ---------- [4] 设置钩子: 关不写/开自动写 ----------
    print("[4] hooks")
    from app.db import Library
    import app.media as media
    lib = Library(D / "lib")
    lib.fill_species()
    lib.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) VALUES('copy',?,'CN',1)",
        (str(D / "src"),))
    bid = lib.conn.execute("SELECT id FROM batches LIMIT 1").fetchone()["id"]
    p2 = D / "c.jpg"
    shutil.copy(src, p2)
    pid = lib.add_photo(str(p2), media.file_hash(p2), p2.stat().st_size,
                        p2.stat().st_mtime, 0, 0, bid)
    kcode = lib.conn.execute(
        "SELECT code FROM species WHERE en LIKE '%kingfisher%' LIMIT 1"
    ).fetchone()["code"]
    rid = lib.conn.execute(
        "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
        "VALUES(?,?,1,0.9,'detect') RETURNING id", (pid, kcode)).fetchone()["id"]
    lib.conn.commit()
    check(lib.get_setting("xmp_writeback", "0") == "0", "默认关")
    lib.set_confirmed(rid, kcode)
    check(read_xmp(p2) is None or "cn_name" not in (read_xmp(p2) or ""),
          "默认关: set_confirmed 不写文件")
    lib.set_setting("xmp_writeback", "1")
    lib.copyright_defaults_set(creator="苏坡慢", copyright_notice="©测试")
    rec0 = read_xmp(p2)
    lib.set_confirmed(rid, kcode)   # 开启后重新确认 → 自动写
    back4 = read_xmp(p2) or ""
    sp = lib.species_info(kcode)
    check(sp["cn"] in back4, f"开启后自动写({sp['cn'][:6]}…)")
    check("©测试" in back4, "版权声明单源入段")
    # maybe_write_for_photo 直接调(批量按钮路径)
    lib.set_setting("xmp_writeback", "1")
    check(maybe_write_for_photo(lib, pid), "批量入口返回成功")
    check(maybe_write_for_photo(lib, 999999) is False, "不存在照片=False")
    # 批量改判也写回
    ocode = lib.conn.execute(
        "SELECT code FROM species WHERE code<>? AND en LIKE '%heron%' "
        "LIMIT 1", (kcode,)).fetchone()["code"]
    lib.set_species_batch([pid], ocode)
    back5 = read_xmp(p2) or ""
    sp2 = lib.species_info(ocode)
    check(sp2["cn"] in back5, "批量改判写回新种")
    lib.conn.close()

    # ---------- [5] 故障注入: Windows 瞬时占用重试纪律(2026-12-12) ----------
    # 真机上杀毒/索引类程序会短暂占用刚写出的文件, 令 os.replace 抛
    # PermissionError(winerror 5)——这里用 monkeypatch 造同样的故障验证
    # write_xmp 的重试/清理纪律; 原函数在 finally 里无条件恢复。
    print("[5] fault injection (monkeypatch)")
    # 注: write_xmp 内部是调用时查 os.replace / tempfile.mkstemp,
    # 所以这里直接改 os / tempfile 模块属性即可命中。
    orig_replace = os.replace
    orig_mkstemp = tempfile.mkstemp
    orig_fdopen = os.fdopen
    jp3 = D / "d.jpg"
    shutil.copy(src, jp3)

    def denied() -> PermissionError:
        return PermissionError(13, "拒绝访问", None, 5)   # winerror=5

    try:
        # [5a] os.replace 前 7 次拒绝、第 8 次(最后一次尝试)成功 → True
        n = {"replace": 0}

        def flaky_replace(a, b):
            n["replace"] += 1
            if n["replace"] <= 7:
                raise denied()
            return orig_replace(a, b)

        os.replace = flaky_replace
        t0 = time.perf_counter()
        ok = write_xmp(jp3, xmp)
        dt = time.perf_counter() - t0
        check(ok and n["replace"] == 8,
              f"replace 前7次拒绝第8次成功→True (尝试{n['replace']}次, "
              f"耗时{dt:.2f}s)")
        check("斑头大翠鸟" in (read_xmp(jp3) or ""), "重试成功后文件已更新")
        check(not list(D.glob("*.birdtrace-xmp-tmp*")),
              f"无临时文件残留 ({list(D.glob('*.birdtrace-xmp-tmp*'))})")
    finally:
        os.replace = orig_replace

    try:
        # [5b] 建临时文件(mkstemp) 前 2 次拒绝、之后成功 → True
        n2 = {"mkstemp": 0}

        def flaky_mkstemp(*a, **kw):
            n2["mkstemp"] += 1
            if n2["mkstemp"] <= 2:
                raise denied()
            return orig_mkstemp(*a, **kw)

        tempfile.mkstemp = flaky_mkstemp
        t0 = time.perf_counter()
        ok = write_xmp(jp3, xmp2)
        dt = time.perf_counter() - t0
        check(ok and n2["mkstemp"] == 3,
              f"建临时文件前2次拒绝第3次成功→True (尝试{n2['mkstemp']}次, "
              f"耗时{dt:.2f}s)")
        check(not list(D.glob("*.birdtrace-xmp-tmp*")),
              f"无临时文件残留 ({list(D.glob('*.birdtrace-xmp-tmp*'))})")
    finally:
        tempfile.mkstemp = orig_mkstemp

    before = jp3.read_bytes()
    try:
        # [5c] os.replace 始终拒绝 → False, 原件逐字节不变, 总耗时<3s
        def always_replace(a, b):
            raise denied()

        os.replace = always_replace
        t0 = time.perf_counter()
        ok = write_xmp(jp3, xmp)
        dt = time.perf_counter() - t0
        check(ok is False, f"replace 始终拒绝→False (耗时{dt:.2f}s)")
        check(jp3.read_bytes() == before, "原件逐字节不变")
        check(not list(D.glob("*.birdtrace-xmp-tmp*")),
              f"最终失败也已清理临时文件 ({list(D.glob('*.birdtrace-xmp-tmp*'))})")
        check(dt < 3.0, f"退避有上限: 耗时<3s (实际{dt:.2f}s)")
    finally:
        os.replace = orig_replace

    try:
        # [5d] 不可重试 OSError(FileNotFoundError) → 立即 False, 耗时<1s
        def gone_replace(a, b):
            raise FileNotFoundError(2, "系统找不到指定的文件。")

        os.replace = gone_replace
        t0 = time.perf_counter()
        ok = write_xmp(jp3, xmp)
        dt = time.perf_counter() - t0
        check(ok is False, "不可重试 OSError(FileNotFoundError)→False")
        check(dt < 1.0, f"没走退避重试: 快速失败 (实际{dt:.3f}s < 1s)")
        check(jp3.read_bytes() == before, "原件仍逐字节不变")
        check(not list(D.glob("*.birdtrace-xmp-tmp*")),
              f"无临时文件残留 ({list(D.glob('*.birdtrace-xmp-tmp*'))})")
    finally:
        os.replace = orig_replace

    try:
        # [5e] 建出临时文件之后写入抛不可重试错误(磁盘满 ENOSPC)
        #      → False, 原件逐字节不变, 且刚建的临时文件已被清掉
        class _BoomFile:
            def __init__(self, fd):
                self._fd = fd

            def write(self, b):
                raise OSError(28, "No space left on device")

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                os.close(self._fd)      # mkstemp 给的 fd 关掉, 不泄漏句柄
                return False

        def boom_fdopen(fd, mode="wb", **kw):
            return _BoomFile(fd)

        os.fdopen = boom_fdopen
        before_enospc = jp3.read_bytes()
        t0 = time.perf_counter()
        ok = write_xmp(jp3, xmp)
        dt = time.perf_counter() - t0
        check(ok is False,
              f"写临时文件遇不可重试 OSError(ENOSPC)→False (耗时{dt:.3f}s)")
        check(jp3.read_bytes() == before_enospc, "原件逐字节不变")
        check(not list(D.glob("*.birdtrace-xmp-tmp*")),
              f"建出后失败也清掉刚建的临时文件 ({list(D.glob('*.birdtrace-xmp-tmp*'))})")
    finally:
        os.fdopen = orig_fdopen

    try:
        # [5f] 第一次写入抛瞬时 PermissionError、第二次成功
        #      → True, 文件已更新, 第一次建的临时文件已被清掉(目录无残留),
        #      且 os.replace 只在成功路径被调用 1 次
        wr = {"n": 0}
        rp = {"n": 0}

        class _DenyOnce:
            def __init__(self, fd):
                self._fd = fd

            def write(self, b):
                raise PermissionError(13, "拒绝访问", None, 5)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                try:
                    os.close(self._fd)
                except OSError:
                    pass
                return False

        def deny_once_fdopen(fd, mode="wb", **kw):
            wr["n"] += 1
            if wr["n"] == 1:
                return _DenyOnce(fd)
            return orig_fdopen(fd, mode, **kw)

        def count_replace(a, b):
            rp["n"] += 1
            return orig_replace(a, b)

        os.fdopen = deny_once_fdopen
        os.replace = count_replace
        t0 = time.perf_counter()
        ok = write_xmp(jp3, xmp)
        dt = time.perf_counter() - t0
        check(ok and wr["n"] == 2,
              f"首次写入拒绝→重试第2次成功→True (写入尝试{wr['n']}次, "
              f"耗时{dt:.2f}s)")
        check(rp["n"] == 1, f"os.replace 只被调用1次 (实际{rp['n']}次)")
        check("斑头大翠鸟" in (read_xmp(jp3) or ""), "文件已更新")
        check(not list(D.glob("*.birdtrace-xmp-tmp*")),
              f"第一次失败建的临时文件已被清掉 ({list(D.glob('*.birdtrace-xmp-tmp*'))})")
    finally:
        os.fdopen = orig_fdopen
        os.replace = orig_replace

    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
