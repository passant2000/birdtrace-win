# -*- coding: utf-8 -*-
"""WP-R 星级写回照片验证(可选功能, 默认关; 2026-12-13):

  [1] build_xmp(rating=): 1~5 写入 xmp:Rating; 0/越界不写
  [2] write_rating 四种 JPEG: 元素形式星级(相机EXIF在前+XMP在后)/
      属性形式/完全没有XMP/只有RatingPercent——写入1~5后
      app.exif.read_rating 读回同值; 字节层面除 XMP 段外逐字节不变
      (含 xmpmeta 只有一份: 相机序 EXIF+XMP 文件不重复插段)且像素
      重解码逐点相等
  [3] 写 0 移除星级: 元素/属性两种形式都移除; RatingPercent 文件
      移除 Rating 后 read_rating 回落到百分比换算(Windows 同口径)
  [4] 无变化(已是目标星级)→True 且文件逐字节不动(不无谓重写);
      越界星级/不存在路径/非 JPEG→False
  [5] 开关关闭(rating_writeback=0): rating_sync.set_rating 只写库,
      文件逐字节不变; 打开后写文件, read_rating=库里星级;
      非 JPEG 照片跳过且不炸
  [6] 鸟种写回不冲掉星级: 写回星级后触发 maybe_write_for_photo
      (xmp_writeback=1), 关键词入段且星级仍在
  [7] write_back_batch: ok/failed/skipped 计数 + progress_cb +
      cancelled_cb 提前中止
  [8] 查看器打星(真实窗口): 开关打开后点 4 星→文件 xmp:Rating=4,
      点「清星」→文件星级移除

自包含: 临时库与合成照片放 data/_rating_wb/, 结束整个删除;
真实窗口平台(不设 QT_QPA_PLATFORM), 不跑模型。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_rating_writeback.py
退出码: 0=ALL PASS; 1=有失败
"""
from __future__ import annotations

import hashlib
import shutil
import struct
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_rating_wb"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# ---------- 合成样本工具(写法照 verify_file_rating.py, 自包含) ----------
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


def make_jpg(path: Path, xmp: bytes = b"", with_exif_block: bool = False,
             xmp_last: bool = False) -> None:
    """合成小图; xmp 有值时把 APP1/XMP 段插进 JPEG(xmp_last=True 时插到
    APP0/EXIF 段之后=相机/Lightroom 的常规段序)。"""
    from PIL import Image
    im = Image.new("RGB", (96, 64), (70 + (len(path.name) * 17) % 120, 120, 60))
    kw = {}
    if with_exif_block:
        ex = Image.Exif()
        ex[271] = "rating_wb"           # Make: 保证有 EXIF APP1 段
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


def strip_xmp(data: bytes) -> tuple[bytes, int]:
    """剥掉全部 APP1/XMP 段后的字节 + XMP 段数: 与写入后的结果比较,
    证明「只有 XMP 段变化, 其余逐字节不变」。"""
    from app.core.xmp_write import XMP_NS_HDR, _segments
    out = [data[:2]]
    n = 0
    for m, s, e in _segments(data):
        if m == 0xE1 and data[s + 4:s + 4 + len(XMP_NS_HDR)] == XMP_NS_HDR:
            n += 1
            continue
        if m == 0xDA:
            out.append(data[s:])
            break
        out.append(data[s:e])
    return b"".join(out), n


def px_of(p: Path):
    """JPEG 重解码像素(逐点比较用, 写法照 verify_xmp.py)。"""
    import PIL.Image as I
    im = I.open(p)
    px = list(im.convert("RGB").getdata())
    im.close()
    return px


NS = ('xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
      'xmlns:dc="http://purl.org/dc/elements/1.1/"')

# 四种 JPEG(验收规定的四种味道):
#   a 元素形式星级 + 相机段序(EXIF 在前 XMP 在后)
#   b 属性形式星级(自闭合 Description)
#   c 完全没有 XMP 段
#   d 只有 xmp:RatingPercent
FLAVOURS = {
    "a_elem_camorder": dict(
        xmp=packet(f'<rdf:Description rdf:about="" {NS}>'
                   "<xmp:Rating>3</xmp:Rating>"
                   "<dc:subject><rdf:Bag><rdf:li>旧关键词</rdf:li></rdf:Bag>"
                   "</dc:subject></rdf:Description>"),
        with_exif_block=True, xmp_last=True, pre=3),
    "b_attr": dict(
        xmp=packet(f'<rdf:Description rdf:about="" {NS} '
                   'xmp:Rating="4"><dc:subject><rdf:Bag><rdf:li>老种</rdf:li>'
                   "</rdf:Bag></dc:subject></rdf:Description>"),
        pre=4),
    "c_noxmp": dict(pre=0),
    "d_pct": dict(
        xmp=packet(f'<rdf:Description rdf:about="" {NS}>'
                   "<xmp:RatingPercent>63</xmp:RatingPercent>"
                   "</rdf:Description>"),
        pre=4),   # 63% → 4星(Windows 口径)
}


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts,
                              True)
    app = QApplication(sys.argv)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    LIB_DIR.mkdir(parents=True)
    opened = {}          # run() 把库连接登记进来, 保证异常路径也能关闭
    try:
        run(app, opened)
    finally:
        settle_before_exit()
        lib = opened.get("lib")
        if lib is not None:
            try:
                lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception:
                pass
            try:
                lib.conn.close()
            except Exception:
                pass
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


def settle_before_exit():
    """收尾(照 verify_culling_fix.settle_before_exit): 防退出阶段偶发
    0xC0000409/段错误——等线程池排空→关顶层窗口→processEvents。"""
    import gc
    import time
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication
    QThreadPool.globalInstance().waitForDone(5000)
    gc.collect()
    app = QApplication.instance()
    if app is not None:
        t0 = time.time()
        while time.time() - t0 < 0.3:
            app.processEvents()
            time.sleep(0.02)
        for w in list(app.topLevelWidgets()):
            w.close()
            w.deleteLater()
        app.processEvents()
        gc.collect()


def run(app, opened):
    from app.exif import read_rating
    from app.core import rating_sync
    from app.core.xmp_write import (build_xmp, maybe_write_for_photo,
                                    read_xmp, write_rating)
    import app.media as media
    from app.db import Library

    D = LIB_DIR
    u = D / "unit"
    u.mkdir()

    # ---------- [1] build_xmp(rating=) ----------
    print("[1] build_xmp(rating=)")
    s = build_xmp(["鸟"], "2026-05-20", "© 测试", rating=4).decode("utf-8")
    check("<xmp:Rating>4</xmp:Rating>" in s, "rating=4 → xmp:Rating 元素入包")
    check('xmlns:xmp="http://ns.adobe.com/xap/1.0/"' in s, "xmp 命名空间已声明")
    s0 = build_xmp(["鸟"], "2026-05-20", None, rating=0).decode("utf-8")
    check("xmp:Rating>" not in s0 and "xmp:Rating=" not in s0,
          "rating=0 → 不写星级项")
    s7 = build_xmp([], "", None, rating=7).decode("utf-8")
    check("xmp:Rating>" not in s7 and "xmp:Rating=" not in s7,
          "rating=7(越界) → 不写星级项")
    check("鸟" in s and "2026-05-20" in s, "原有字段不受影响(关键词/日期)")

    # ---------- [2] 四种 JPEG: 写 1~5 读回 + 字节级只动 XMP 段 ----------
    print("[2] 四种JPEG写入/读回/字节级证明")
    files = {}
    for name, kw in FLAVOURS.items():
        p = u / f"{name}.jpg"
        make_jpg(p, xmp=kw.get("xmp", b""), with_exif_block=kw.get(
            "with_exif_block", False), xmp_last=kw.get("xmp_last", False))
        files[name] = p
        got = read_rating(str(p))
        check(got == kw["pre"], f"{name} 预置星级读出 {kw['pre']} (got {got})")
    px_before = {n: px_of(p) for n, p in files.items()}
    stripped = {}
    for n, p in files.items():
        b0 = p.read_bytes()
        st, nseg = strip_xmp(b0)
        stripped[n] = (st, nseg, len(b0), sha256(p))

    for n, p in files.items():
        for r in range(1, 6):
            ok = write_rating(p, r)
            got = read_rating(str(p))
            if not (ok and got == r):
                check(False, f"{n} 写{r}读回 (ok={ok}, got={got})")
                break
        else:
            check(True, f"{n} 写入1~5逐个读回同值")
    # 字节级: 除 XMP 段外逐字节不变; XMP 段数不增不减(原本没有XMP的
    # c 允许从 0 → 1 新建, 相机序文件绝不重复插段)
    for n, p in files.items():
        st0, nseg0, _len0, _h0 = stripped[n]
        b1 = p.read_bytes()
        st1, nseg1 = strip_xmp(b1)
        check(st1 == st0, f"{n} 除XMP段外逐字节不变")
        check(nseg1 == max(nseg0, 1),
              f"{n} XMP 段数 {nseg0}→{nseg1}"
              + ("(新建)" if nseg0 == 0 else "(不重复插段)"))
        check(b1.count(b"<x:xmpmeta") == 1, f"{n} x:xmpmeta 只有一份")
        check(px_of(p) == px_before[n], f"{n} 像素重解码逐点相等")
    # 形式随文件走: a/b 写后仍是原有形式, 且其他字段没丢
    xa = read_xmp(files["a_elem_camorder"]) or ""
    check("<xmp:Rating>5</xmp:Rating>" in xa and "旧关键词" in xa,
          "a 元素形式原地改值, 旧关键词保留")
    xb = read_xmp(files["b_attr"]) or ""
    check('xmp:Rating="5"' in xb and "老种" in xb,
          "b 属性形式原地改值, 旧关键词保留")
    # 双写形式(极少数文件同时带属性+元素): 一起改值/移除, 不留矛盾旧值
    pb2 = u / "e_both.jpg"
    make_jpg(pb2, xmp=packet(f'<rdf:Description rdf:about="" {NS} '
                             'xmp:Rating="4"><xmp:Rating>4</xmp:Rating>'
                             "</rdf:Description>"))
    check(read_rating(str(pb2)) == 4, "双写形式预置读出4")
    write_rating(pb2, 2)
    xe = read_xmp(pb2) or ""
    check('xmp:Rating="2"' in xe and "<xmp:Rating>2</xmp:Rating>" in xe,
          "双写形式: 属性与元素一起改值")
    write_rating(pb2, 0)
    xe0 = read_xmp(pb2) or ""
    check("Rating" not in xe0, "双写形式: 写0两种形式一起移除")
    check(read_rating(str(pb2)) == 0, "双写形式: 写0后读回0")

    # ---------- [3] 写 0 移除星级 ----------
    print("[3] 写0移除")
    write_rating(files["a_elem_camorder"], 0)
    check(read_rating(str(files["a_elem_camorder"])) == 0, "a 写0→读回0")
    check("xmp:Rating" not in (read_xmp(files["a_elem_camorder"]) or ""),
          "a 星级元素已从包中移除")
    write_rating(files["b_attr"], 0)
    check("Rating" not in (read_xmp(files["b_attr"]) or ""),
          "b 属性形式星级已移除")
    write_rating(files["d_pct"], 0)
    xd = read_xmp(files["d_pct"]) or ""
    check("xmp:Rating" not in xd.replace("xmp:RatingPercent", ""),
          "d 只移除 Rating 项, RatingPercent 不动")
    check(read_rating(str(files["d_pct"])) == 4,
          "d 移除后 read_rating 回落百分比换算4(Windows 同口径)")
    write_rating(files["c_noxmp"], 0)
    check(read_rating(str(files["c_noxmp"])) == 0, "c 无星级写0→仍0")

    # ---------- [4] 幂等/守卫 ----------
    print("[4] 幂等与守卫")
    p = files["a_elem_camorder"]
    write_rating(p, 2)
    h0, m0 = sha256(p), p.stat().st_mtime_ns
    check(write_rating(p, 2) is True and sha256(p) == h0
          and p.stat().st_mtime_ns == m0,
          "已是目标星级→True 且文件逐字节/mtime不动(不无谓重写)")
    check(write_rating(p, 6) is False and write_rating(p, -1) is False,
          "星级越界(6/-1)→False")
    check(write_rating(u / "不存在.jpg", 3) is False, "不存在的路径→False")
    png = u / "p.png"
    from PIL import Image
    Image.new("RGB", (8, 8), (1, 2, 3)).save(png, "PNG")
    check(write_rating(png, 3) is False, "PNG→False")
    (u / "fake.jpg").write_bytes(b"\x89PNG-not-a-jpeg-but-jpg-name")
    check(write_rating(u / "fake.jpg", 3) is False, "假 JPEG(非SOI)→False")

    # ---------- [5] 开关: 关只写库/开写文件/非JPEG跳过 ----------
    print("[5] rating_sync.set_rating 开关")
    lib = Library(D / "lib")
    opened["lib"] = lib   # 登记给 main 的 finally: 异常时也关连接再删目录
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    kcode = lib.conn.execute(
        "SELECT code FROM species LIMIT 1").fetchone()["code"]

    added = [0]

    def add(src: Path) -> int:
        i = added[0]
        added[0] += 1
        dst = D / f"ph{i}{src.suffix.lower()}"
        shutil.copy(src, dst)
        return lib.add_photo(str(dst), media.file_hash(dst),
                             dst.stat().st_size, dst.stat().st_mtime,
                             96, 64, bid)

    pid_a = add(files["a_elem_camorder"])
    pid_c = add(files["c_noxmp"])
    pid_png = add(png)
    for pid in (pid_a, pid_c, pid_png):
        lib.add_records(pid, [{"species_code": kcode, "confidence": 0.9}])
    lib.conn.commit()

    check(lib.get_setting("rating_writeback", "0") == "0",
          "开关默认关")
    pa = Path(lib.conn.execute("SELECT path FROM photos WHERE id=?",
                               (pid_a,)).fetchone()["path"])
    write_rating(pa, 1)
    h0 = sha256(pa)
    lib.set_rating([pid_a], 4)
    rating_sync.set_rating(lib, [pid_a], 4)
    check(sha256(pa) == h0, "开关关闭: 两次打星文件逐字节不变")
    check(lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                           (pid_a,)).fetchone()["rating"] == 4,
          "开关关闭: 库内星级照常写4")
    lib.set_setting("rating_writeback", "1")
    rating_sync.set_rating(lib, [pid_a], 5)
    check(read_rating(str(pa)) == 5, "开关打开: 打5星→文件 xmp:Rating=5")
    pp = Path(lib.conn.execute("SELECT path FROM photos WHERE id=?",
                               (pid_png,)).fetchone()["path"])
    hpng = sha256(pp)
    rating_sync.set_rating(lib, [pid_png], 3)
    check(sha256(pp) == hpng, "非 JPEG(PNG): 开关打开也跳过, 文件不变")
    check(lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                           (pid_png,)).fetchone()["rating"] == 3,
          "非 JPEG: 库内星级照常写(静默跳过文件)")

    # ---------- [6] 鸟种写回不冲掉星级 ----------
    print("[6] 鸟种写回保留星级")
    check("xmp:Rating" in (read_xmp(pa) or ""), "写回后文件带星级项")
    lib.set_setting("xmp_writeback", "1")
    check(maybe_write_for_photo(lib, pid_a), "触发鸟种写回(整段重建包)")
    xa2 = read_xmp(pa) or ""
    sp = lib.species_info(kcode)
    check(sp["cn"] in xa2 or sp["en"] in xa2, "鸟种关键词入段")
    check(read_rating(str(pa)) == 5, "重建包后星级仍为5(不被冲掉)")

    # ---------- [7] write_back_batch ----------
    print("[7] write_back_batch")
    lib.conn.execute("UPDATE photos SET rating=3 WHERE id=?", (pid_a,))
    lib.conn.execute("UPDATE photos SET rating=2 WHERE id=?", (pid_c,))
    lib.conn.execute("UPDATE photos SET rating=1 WHERE id=?", (pid_png,))
    lib.conn.commit()
    prog = []
    prog_n = [0]
    r = rating_sync.write_back_batch(lib, [pid_a, pid_c, pid_png],
                                     progress_cb=lambda d, t2: (
                                         prog_n.__setitem__(0, d),
                                         prog.append((d, t2))))
    check(r == {"ok": 2, "failed": 0, "skipped": 1},
          f"计数 ok=2 failed=0 skipped=1(PNG) ({r})")
    check(read_rating(str(pa)) == 3 and read_rating(str(Path(
        lib.conn.execute("SELECT path FROM photos WHERE id=?",
                         (pid_c,)).fetchone()["path"]))) == 2,
        "两张 JPEG 的库里星级已写回文件")
    check(bool(prog) and prog[-1] == (3, 3), f"进度回调完整({prog})")
    # 取消: 有状态计数——第2张开写前的询问为真(第1张之后停)
    calls = [0]

    def cancelled():
        calls[0] += 1
        return calls[0] > 1

    r2 = rating_sync.write_back_batch(lib, [pid_a, pid_c],
                                      cancelled_cb=cancelled)
    check(r2 == {"ok": 1, "failed": 0, "skipped": 0},
          f"cancelled_cb 第1张处理后中止({r2})")
    # 写失败计入 failed: 名为 .jpg 的非 JPEG(库路径指向假 JPEG)
    fake = D / "fakeLib"
    fake.mkdir()
    fp_ = fake / "broken.jpg"
    fp_.write_bytes(b"\x89PNG-not-a-jpeg-but-jpg-name")
    pid_f = lib.add_photo(str(fp_), media.file_hash(fp_), fp_.stat().st_size,
                          fp_.stat().st_mtime, 96, 64, bid)
    lib.conn.execute("UPDATE photos SET rating=4 WHERE id=?", (pid_f,))
    lib.conn.commit()
    r3 = rating_sync.write_back_batch(lib, [pid_f])
    check(r3 == {"ok": 0, "failed": 1, "skipped": 0},
          f"写失败计入 failed({r3})")

    # ---------- [8] 查看器打星 ----------
    print("[8] 查看器打星(真实窗口)")
    from app.ui.viewer import PhotoViewer
    pc = Path(lib.conn.execute("SELECT path FROM photos WHERE id=?",
                               (pid_c,)).fetchone()["path"])
    write_rating(pc, 0)
    h0 = sha256(pc)
    check("xmp:Rating" not in (read_xmp(pc) or ""), "查看器用图先清到无星级")
    dlg = PhotoViewer(lib, None, pid_c, [pid_c])
    dlg.show()
    app.processEvents()
    # 开关此时为开([5]打开)——点4星 → 文件应出现 xmp:Rating=4
    dlg.star_btns[3].click()
    app.processEvents()
    check(read_rating(str(pc)) == 4, "查看器点4星→文件 xmp:Rating=4")
    check(lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                           (pid_c,)).fetchone()["rating"] == 4,
          "查看器点4星→库内星级=4")
    # 清星 → 文件星级移除
    dlg.star_clear.click()
    app.processEvents()
    check(read_rating(str(pc)) == 0, "查看器清星→文件星级移除(读回0)")
    dlg.close()
    dlg.deleteLater()
    app.processEvents()
    # 开关关掉再打星: 文件不再变化
    lib.set_setting("rating_writeback", "0")
    write_rating(pc, 4)
    h1 = sha256(pc)
    dlg2 = PhotoViewer(lib, None, pid_c, [pid_c])
    dlg2.show()
    app.processEvents()
    dlg2.star_btns[1].click()
    app.processEvents()
    check(sha256(pc) == h1, "开关关闭: 查看器打星文件不变")
    dlg2.close()
    dlg2.deleteLater()
    app.processEvents()

    print("\n[ok] 全部场景执行完毕")


if __name__ == "__main__":
    sys.exit(main())
