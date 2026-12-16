# -*- coding: utf-8 -*-
"""文件自带星级(2026-12-13)验证(离线, 合成样本+临时库, 不碰任何真实照片):

  [1] read_rating 单元: 只有EXIF星级(3)/XMP元素形式(4)/XMP属性形式(4)/
      两形式一致(4)/EXIF=3且XMP=4(XMP优先→4)/只有xmp:RatingPercent(80→4,
      95→5)/都没有(0)/-1拒绝旗标(0)/XMP乱码与残缺(0)/非图片(0)/
      不存在路径(0)/自定义命名空间前缀(5)/元素带rdf:datatype属性(4)
  [2] read_exif 返回 dict 带 rating 字段
  [2b] 头部读取(read_xmp_head): EOI后填充60MB的带星级JPEG→结果正确且
      不走整文件读取; XMP被17个最大长度APP2段顶到1MB之后→回退整文件
      读取仍正确; 60MB填充但无星级→0且不走整文件读取; 200次read_rating
      <2秒
  [3] 导入链路: import_files 一个含「有星级/无星级」JPG 的文件夹 →
      库内星级正确 + stats["file_rated"] 正确 + 无星级仍为 0 +
      强制导出 sidecar 后 .birdtrace.json 带星级
  [4] 优先级: .birdtrace.json 已有星级(1) > 文件星级(5), 新库导入=1
  [5] 补带核心逻辑(脱离界面, 从照片文件读取星级工具的同款函数):
      未评星且文件有星级→填上; 已人工评星(2)→不动; 文件无星级→仍0;
      重复执行第二次找不到可补(幂等)
  [6] 照片文件绝不被修改: 操作前后 sha256 一致

纯 stdlib+PIL, 无 Qt 界面依赖; 临时目录 data/_file_rating_test 结束即删。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_file_rating.py
退出码: 0=ALL PASS; 1=有失败
"""
from __future__ import annotations

import hashlib
import shutil
import struct
import sys
import time
from pathlib import Path

from PIL import Image

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


# ---------- 合成样本工具(写法参考 data/_rating_probe.py, 自包含) ----------
XMP_HDR = b"http://ns.adobe.com/xap/1.0/\x00"


def packet(inner: str) -> bytes:
    x = ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
         '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
         '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
         + inner + '\n</rdf:RDF></x:xmpmeta>\n'
         '<?xpacket end="w"?>')
    return x.encode("utf-8")


def seg(marker: int, payload: bytes) -> bytes:
    return bytes((0xFF, marker)) + struct.pack(">H", len(payload) + 2) + payload


def make_jpg(path: Path, xmp: bytes = b"", exif_rating: int | None = None,
             xmp_last: bool = False, with_exif_block: bool = False) -> None:
    """生成合成小图; xmp 有值时把 APP1/XMP 段插进 JPEG(xmp_last=True 时
    插到 APP0/EXIF 段之后, 模拟 Lightroom 写法)。"""
    im = Image.new("RGB", (96, 64), (70, 120, 60))
    kw = {}
    if exif_rating is not None or with_exif_block:
        ex = Image.Exif()
        if exif_rating is not None:
            ex[0x4746] = exif_rating          # EXIF IFD0 Rating
        if with_exif_block:
            ex[271] = "probe"                 # Make: 保证有 EXIF APP1 段
        kw["exif"] = ex
    im.save(path, "JPEG", quality=80, **kw)
    if xmp:
        data = path.read_bytes()
        pos = 2
        if xmp_last:
            while pos + 4 <= len(data) and data[pos] == 0xFF \
                    and data[pos + 1] in (0xE0, 0xE1):
                n = (data[pos + 2] << 8) | data[pos + 3]
                if data[pos + 1] == 0xE1 and data[pos + 4:pos + 8] != b"Exif":
                    break
                pos += 2 + n
        path.write_bytes(data[:pos] + seg(0xE1, XMP_HDR + xmp) + data[pos:])


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    from app.exif import read_exif, read_rating

    D = PROJ / "data/_file_rating_test"
    if D.exists():
        shutil.rmtree(D)
    D.mkdir(parents=True)
    libs = []

    def rating_of(lib, pid):
        return lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                                (pid,)).fetchone()["rating"]

    NS = ('xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
          'xmlns:dc="http://purl.org/dc/elements/1.1/"')
    FOO = 'xmlns:foo="http://ns.adobe.com/xap/1.0/"'

    # ---------- [1] read_rating 单元 ----------
    print("[1] read_rating 单元")
    u = D / "unit"
    u.mkdir()
    cases = [
        # (文件名, make_jpg 参数, 期望星级, 说明)
        ("exif3.jpg", dict(exif_rating=3), 3, "只有 EXIF 星级(3)"),
        ("xmp_elem4.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {NS}>'
                         "<xmp:Rating>4</xmp:Rating></rdf:Description>")),
         4, "XMP 元素形式(4)"),
        ("xmp_attr4.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {NS} '
                         'xmp:Rating="4"/>')),
         4, "XMP 属性形式(4)"),
        ("xmp_both4.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {NS} '
                         'xmp:Rating="4"><xmp:Rating>4</xmp:Rating>'
                         "</rdf:Description>")),
         4, "两种形式都有且一致(4)"),
        ("exif3_xmp4.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {NS}>'
                         "<xmp:Rating>4</xmp:Rating></rdf:Description>"),
              exif_rating=3, xmp_last=True, with_exif_block=True),
         4, "EXIF=3 且 XMP=4 → XMP 优先(4)"),
        # BT-META-001: XMP 明确写值(含 0/-1/非法文本)不回退旧 EXIF 星级
        ("xmp0_exif5.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {NS} '
                         'xmp:Rating="0"/>'),
              exif_rating=5, xmp_last=True, with_exif_block=True),
         0, "XMP=0 且 EXIF=5 → 0(显式无星不回退)"),
        ("xmpelem0_exif5.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {NS}>'
                         "<xmp:Rating>0</xmp:Rating></rdf:Description>"),
              exif_rating=5, xmp_last=True, with_exif_block=True),
         0, "XMP 元素=0 且 EXIF=5 → 0(显式无星不回退)"),
        ("xmpminus1_exif5.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {NS}>'
                         "<xmp:Rating>-1</xmp:Rating></rdf:Description>"),
              exif_rating=5, xmp_last=True, with_exif_block=True),
         0, "XMP=-1(拒绝旗标) 且 EXIF=5 → 0(不回退)"),
        ("xmp5_exif0.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {NS}>'
                         "<xmp:Rating>5</xmp:Rating></rdf:Description>"),
              exif_rating=0, xmp_last=True, with_exif_block=True),
         5, "XMP=5 且 EXIF=0 → 5(XMP 优先)"),
        ("xmp_missing_exif5.jpg",
         dict(exif_rating=5, with_exif_block=True),
         5, "XMP 缺失 且 EXIF=5 → 5(仅缺失回落 EXIF)"),
        ("xmp_garbage_exif5.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {NS}>'
                         "<xmp:Rating>not-a-number</xmp:Rating>"
                         "</rdf:Description>"),
              exif_rating=5, xmp_last=True, with_exif_block=True),
         0, "XMP Rating 乱码 且 EXIF=5 → 0(字段存在=明确结果)"),
        ("xmp_absent_pct80_exif5.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {NS}>'
                         "<xmp:RatingPercent>80</xmp:RatingPercent>"
                         "</rdf:Description>"),
              exif_rating=5, xmp_last=True, with_exif_block=True),
         5, "RatingPercent 存在但 EXIF=5 → EXIF 优先(原优先级不变)"),
        ("pct80.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {NS}>'
                         "<xmp:RatingPercent>80</xmp:RatingPercent>"
                         "</rdf:Description>")),
         4, "只有 xmp:RatingPercent(80)→4"),
        ("pct95_attr.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {NS} '
                         'xmp:RatingPercent="95"/>')),
         5, "RatingPercent 属性形式(95)→5"),
        ("none.jpg", dict(), 0, "都没有星级(0)"),
        ("minus1.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {NS}>'
                         "<xmp:Rating>-1</xmp:Rating></rdf:Description>")),
         0, "xmp:Rating=-1(Lightroom 排除旗标)→0"),
        ("zero_rating.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {NS} '
                         'xmp:Rating="0"/>')),
         0, "xmp:Rating=0→0"),
        ("garbage.jpg", dict(xmp=b"\xff\xfe\x80\x81 not xml \xe4\xb8\xad"),
         0, "XMP 文本乱码→0"),
        ("truncated.jpg", dict(xmp=b'<?xpacket <x:xmpm <rdf:Des'),
         0, "XMP 文本残缺→0"),
        ("fooprefix.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {FOO}>'
                         "<foo:Rating>5</foo:Rating></rdf:Description>")),
         5, "自定义命名空间前缀映射 xap/1.0(5)"),
        ("rating_attr_elem.jpg",
         dict(xmp=packet(f'<rdf:Description rdf:about="" {NS}>'
                         "<xmp:Rating rdf:datatype="
                         '"http://www.w3.org/2001/XMLSchema#integer">4'
                         "</xmp:Rating></rdf:Description>")),
         4, "元素带rdf:datatype属性形式(4)"),
    ]
    for name, kw, want, label in cases:
        make_jpg(u / name, **kw)
        got = read_rating(str(u / name))
        check(got == want, f"{label} (got {got})")
    (u / "notimg.jpg").write_bytes(b"not an image at all")
    check(read_rating(str(u / "notimg.jpg")) == 0, "非图片文件→0")
    check(read_rating(str(u / "不存在.jpg")) == 0, "不存在的路径→0")

    # ---------- [2] read_exif 带 rating ----------
    print("[2] read_exif 带 rating")
    ex = read_exif(str(u / "exif3_xmp4.jpg"))
    check(ex.get("rating") == 4, f"read_exif 带出文件星级({ex.get('rating')})")
    check(ex.get("width") == 96 and ex.get("height") == 64,
          "read_exif 原有字段不受影响(width/height)")
    check(read_exif(str(u / "none.jpg")).get("rating") == 0,
          "无星级文件 read_exif.rating=0")

    # ---------- [2b] 头部读取(read_xmp_head): 大文件不整读 + 超头部回退 ----------
    print("[2b] 头部读取")
    import app.core.xmp_write as xw
    orig_full = xw.read_xmp

    # 口径一致: 头部命中与回退整读返回的都是去掉 29 字节命名空间头后的文本
    check(xw.read_xmp_head(str(u / "xmp_elem4.jpg"))
          == xw.read_xmp(str(u / "xmp_elem4.jpg")),
          "read_xmp_head == read_xmp(头部命中, 均不含命名空间头)")

    def _boom(p):
        # read_rating 吞掉一切异常: 若实现误走整文件读取, 本桩的
        # AssertionError 会被吞成 0, 断言立刻现形
        raise AssertionError("read_xmp 整文件读取被调用")

    big = D / "big"
    big.mkdir()
    PAD = 60 << 20   # 60MB 零字节填充(EOI 之后, 模拟主代理实测场景)

    # (a) 带星级 + EOI 后填充 60MB: 只读头部即得, 绝不整文件读
    fa = big / "pad_rated.jpg"
    make_jpg(fa, xmp=packet(f'<rdf:Description rdf:about="" {NS}>'
                            "<xmp:Rating>4</xmp:Rating></rdf:Description>"))
    with open(fa, "ab") as f:
        f.write(b"\x00" * PAD)
    xw.read_xmp = _boom
    try:
        got_a = read_rating(str(fa))
    finally:
        xw.read_xmp = orig_full
    check(got_a == 4,
          f"(a) EOI后填充60MB+带星级→4 且未走整文件读取 (got {got_a})")

    # (b) XMP 被 17 个最大长度 APP2 段(各 65533B, 共 >1MB)顶到头部之外:
    #     头部装不下 → 回退 read_xmp 整文件读, 结果仍正确
    fb = big / "xmp_after_1mb.jpg"
    make_jpg(fb)
    data = fb.read_bytes()
    app2 = b"\xff\xe2" + struct.pack(">H", 65533) + b"\x00" * (65533 - 2)
    fb.write_bytes(data[:2] + app2 * 17
                   + seg(0xE1, XMP_HDR + packet(
                       f'<rdf:Description rdf:about="" {NS}>'
                       "<xmp:Rating>4</xmp:Rating></rdf:Description>"))
                   + data[2:])
    full_calls = []
    xw.read_xmp = lambda p: (full_calls.append(1), orig_full(p))[1]
    try:
        got_b = read_rating(str(fb))
    finally:
        xw.read_xmp = orig_full
    check(got_b == 4, f"(b) XMP在1MB之后: 回退整读仍得4 (got {got_b})")
    check(bool(full_calls),
          f"(b) 回退路径确实走了整文件读取 ({len(full_calls)}次)")

    # (c) 填充 60MB 但没有 XMP/EXIF 星级: 头部走到 SOS 即判无, 不整读
    fc = big / "pad_plain.jpg"
    make_jpg(fc)
    with open(fc, "ab") as f:
        f.write(b"\x00" * PAD)
    xw.read_xmp = _boom
    try:
        got_c = read_rating(str(fc))
    finally:
        xw.read_xmp = orig_full
    check(got_c == 0,
          f"(c) 60MB填充无星级→0 且未走整文件读取 (got {got_c})")

    # (d) 性能 sanity: 对 (a) 的 60MB 文件连读 200 次共 <2 秒
    t0 = time.perf_counter()
    for _ in range(200):
        read_rating(str(fa))
    dt = time.perf_counter() - t0
    check(dt < 2.0, f"(d) 60MB文件 200次 read_rating 共 {dt:.2f}s < 2s")

    # ---------- [3] 导入链路: import_files 带入星级 + sidecar 导出 ----------
    print("[3] 导入链路")
    from app.db import Library
    from app.media import file_hash
    from app.core.importer import (apply_file_ratings, collect_file_ratings,
                                   file_rating_candidates, import_files,
                                   scan_sources)
    from app.core.sidecar import export_folder, read_sidecar

    src = D / "src"
    src.mkdir()
    make_jpg(src / "rated.jpg",
             xmp=packet(f'<rdf:Description rdf:about="" {NS}>'
                        "<xmp:Rating>4</xmp:Rating></rdf:Description>"))
    make_jpg(src / "plain.jpg")
    sha_before = {f.name: sha256(f) for f in sorted(src.glob("*.jpg"))}

    lib = Library(D / "lib")
    lib.fill_species()
    libs.append(lib)
    stats = import_files(lib, scan_sources([src]), mode="ref")
    check(stats["added"] == 2, f"导入2张({stats['added']})")
    check(stats.get("file_rated") == 1,
          f"stats.file_rated=1(带星级的张数)({stats.get('file_rated')})")
    rows = {Path(r["path"]).name: r["rating"]
            for r in lib.conn.execute("SELECT path, rating FROM photos")}
    check(rows.get("rated.jpg") == 4, f"有星级文件→库内4星({rows})")
    check(rows.get("plain.jpg") == 0, "无星级文件→仍为0")
    export_folder(lib, src)   # 强制导出 sidecar
    sc = read_sidecar(src)
    h_rated = file_hash(src / "rated.jpg")
    check(h_rated in sc and sc[h_rated].get("rating") == 4,
          "sidecar(.birdtrace.json)带上该星级")
    check(all(sha256(f) == sha_before[f.name] for f in src.glob("*.jpg")),
          "[6] 导入前后照片文件 sha256 不变")

    # ---------- [4] 优先级: sidecar 星级 > 文件星级 ----------
    print("[4] sidecar优先于文件星级")
    src2 = D / "src2"
    src2.mkdir()
    make_jpg(src2 / "f5.jpg",
             xmp=packet(f'<rdf:Description rdf:about="" {NS} '
                        'xmp:Rating="5"/>'))
    lib_a = Library(D / "libA")
    lib_a.fill_species()
    libs.append(lib_a)
    f5 = src2 / "f5.jpg"
    pid_a = lib_a.add_photo(str(f5), file_hash(f5), f5.stat().st_size,
                            f5.stat().st_mtime, 96, 64, 0)
    lib_a.set_rating([pid_a], 1)   # 鸟迹里人工评1星(机器A)
    export_folder(lib_a, src2)     # 落一份 sidecar(rating=1)
    lib_b = Library(D / "libB")
    lib_b.fill_species()
    libs.append(lib_b)
    stats_b = import_files(lib_b, scan_sources([src2]), mode="ref")
    pid_b = lib_b.conn.execute("SELECT id FROM photos").fetchone()["id"]
    check(rating_of(lib_b, pid_b) == 1,
          f"sidecar已有星级(1) > 文件星级(5) → 结果1({rating_of(lib_b, pid_b)})")
    check(stats_b.get("file_rated") == 0,
          f"file_rated=0(未被文件星级覆盖)({stats_b.get('file_rated')})")

    # ---------- [5] 补带核心逻辑(脱离界面) ----------
    print("[5] 补带核心逻辑")
    lib_c = Library(D / "libC")
    lib_c.fill_species()
    libs.append(lib_c)
    back = D / "back"
    back.mkdir()
    b1 = back / "b1.jpg"
    b2 = back / "b2.jpg"
    b3 = back / "b3.jpg"
    shutil.copy(u / "xmp_elem4.jpg", b1)   # 文件带4星, 未评
    shutil.copy(u / "none.jpg", b2)        # 文件无星级, 未评
    shutil.copy(u / "exif3.jpg", b3)       # 文件带3星, 但鸟迹里已人工评2星
    sha_back = {p.name: sha256(p) for p in (b1, b2, b3)}
    for p in (b1, b2, b3):
        lib_c.add_photo(str(p), file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 96, 64, 0)
    pids = {Path(r["path"]).name: r["id"]
            for r in lib_c.conn.execute("SELECT id, path FROM photos")}
    lib_c.set_rating([pids["b3.jpg"]], 2)   # 鸟迹里已人工评星
    cands = file_rating_candidates(lib_c)
    check({pid for pid, _ in cands} == {pids["b1.jpg"], pids["b2.jpg"]},
          "候选=未评星且非视频(已评星的b3不在内)")
    prog = []
    found = collect_file_ratings(cands, progress_cb=lambda d, t2: prog.append((d, t2)),
                                 cancelled_cb=lambda: False)
    check(found == [(pids["b1.jpg"], 4)], f"收集到b1的4星({found})")
    check(bool(prog) and prog[-1] == (len(cands), len(cands)),
          f"进度回调完整({prog[:1]}…{prog[-1:]})")
    n = apply_file_ratings(lib_c, found)
    check(n == 1, f"写入1张({n})")
    check(rating_of(lib_c, pids["b1.jpg"]) == 4, "未评星且文件有星级→已填4星")
    check(rating_of(lib_c, pids["b3.jpg"]) == 2, "已人工评星(2)→不被改动")
    check(rating_of(lib_c, pids["b2.jpg"]) == 0, "文件无星级→仍为0")
    # 幂等: 第二次执行找不到可补
    cands2 = file_rating_candidates(lib_c)
    found2 = collect_file_ratings(cands2)
    check(found2 == [], f"第二次无可补({found2})")
    check(apply_file_ratings(lib_c, found2) == 0, "第二次写入0张(幂等)")
    # 补带后 sidecar 导出也带上
    lib_c._sidecar_touch(photo_ids=[pids["b1.jpg"]])
    lib_c.flush_sidecars()
    sc2 = read_sidecar(back)
    check(sc2.get(file_hash(b1), {}).get("rating") == 4,
          "补带后 sidecar(.birdtrace.json)带上4星")
    check(all(sha256(p) == sha_back[p.name] for p in (b1, b2, b3)),
          "[6] 补带前后照片文件 sha256 不变")

    # ---------- 收尾 ----------
    for l in libs:
        try:
            l.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:
            pass
        l.conn.close()
    shutil.rmtree(D, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
