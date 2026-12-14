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
  [9] 真实世界 JPEG / 无损 EXIF / Windows 11 WIC 实测(2026-12-14):
      纯白板 JPEG 写4★→read_rating/XMP双字段/Pillow 0x4746+0x4749/真实
      WIC(IWICMetadataQueryReader) System.Rating=75+SimpleRating=4;
      自闭合 rdf:Description(Lightroom) 展开且 CreatorTool 保留(WIC 99/5);
      多 Description(首个自闭合并存)写3★(WIC 50/3); 单引号 xmlns +
      0xFF 填充字节; 丰富 EXIF(Make/Model/ExifIFD/GPS+旧2★) 写5★后
      相机/GPS/SOS..EOI 像素流逐字节完好; 反复改星 EXIF 段体积封顶;
      清0★→WIC None/None; 大端(MM) EXIF; 白板写0★→文件字节不动

自包含: 临时库与合成照片放 data/_rating_wb/, 结束整个删除;
真实窗口平台(不设 QT_QPA_PLATFORM), 不跑模型。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_rating_writeback.py
退出码: 0=ALL PASS; 1=有失败
"""
from __future__ import annotations

import ctypes
import hashlib
import shutil
import struct
import sys
import uuid
import xml.etree.ElementTree as ET
from ctypes import POINTER, Structure, byref, c_long, c_ubyte, c_uint, c_uint64, c_ulong, c_ushort, c_void_p, c_wchar_p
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


def strip_app1_meta(data: bytes) -> tuple[bytes, int, int]:
    """剥掉全部 APP1/XMP 与 APP1/EXIF 段后的字节 + (XMP段数, EXIF段数):
    与写入后的结果比较, 证明「只有 APP1 元数据段变化, 其余段与 SOS..EOI
    逐字节不变」。"""
    from app.core.xmp_write import EXIF_HDR, XMP_NS_HDR, _segments
    out = [data[:2]]
    n_xmp = 0
    n_exif = 0
    for m, s, e in _segments(data):
        if m == 0xE1 and data[s + 4:s + 4 + len(XMP_NS_HDR)] == XMP_NS_HDR:
            n_xmp += 1
            continue
        if m == 0xE1 and data[s + 4:s + 4 + len(EXIF_HDR)] == EXIF_HDR:
            n_exif += 1
            continue
        if m == 0xDA:
            out.append(data[s:])
            break
        out.append(data[s:e])
    return b"".join(out), n_xmp, n_exif


def sos_bytes(data: bytes) -> bytes:
    """提取 SOS(0xFF 0xDA) 到文件末尾(含 EOI)的压缩扫描流字节。"""
    from app.core.xmp_write import _segments
    for m, s, _e in _segments(data):
        if m == 0xDA:
            return data[s:]
    return b""


def exif_seg_len(data: bytes) -> int:
    """返回首个 EXIF APP1 段的总字节数(无 EXIF 则 0)。"""
    from app.core.xmp_write import EXIF_HDR, _segments
    for m, s, e in _segments(data):
        if m == 0xE1 and data[s + 4:s + 4 + len(EXIF_HDR)] == EXIF_HDR:
            return e - s
    return 0


def parse_xmp_xml(xmp: str | None) -> bool:
    """校验 XMP 内层 <x:xmpmeta> 可被 ElementTree 干净解析。"""
    if not xmp:
        return False
    s = xmp.find("<x:xmpmeta")
    e = xmp.rfind("</x:xmpmeta>")
    if s < 0 or e <= s:
        return False
    try:
        ET.fromstring(xmp[s:e + len("</x:xmpmeta>")])
        return True
    except ET.ParseError:
        return False


class _GUID(Structure):
    _fields_ = [
        ("Data1", c_ulong),
        ("Data2", c_ushort),
        ("Data3", c_ushort),
        ("Data4", c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, s: str) -> "_GUID":
        g = cls()
        ctypes.memmove(byref(g), uuid.UUID(s).bytes_le, 16)
        return g


class _PROPVARIANT(Structure):
    _fields_ = [
        ("vt", c_ushort),
        ("r1", c_ushort),
        ("r2", c_ushort),
        ("r3", c_ushort),
        ("val", c_uint64),
        ("pad", c_uint64),
    ]


_CLSID_WIC = _GUID.from_str("{CACAF262-9370-4615-A13B-9F5539DA4C0A}")
_IID_WIC = _GUID.from_str("{EC5EC8A9-C395-4314-9C77-54D7A935FF70}")


def _com_vcall(obj, idx, restype, *argtypes):
    vtbl = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(restype, c_void_p, *argtypes)(vtbl[idx])
    return lambda *args: fn(obj, *args)


def _com_release(obj):
    if obj:
        _com_vcall(obj, 2, c_ulong)()


def wic_read_ratings(path: Path) -> dict[str, int | None]:
    """实时调用 Windows WIC IWICMetadataQueryReader 读取资源管理器口径的
    System.Rating(1/25/50/75/99) 与 System.SimpleRating(1..5)。"""
    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx.argtypes = [c_void_p, c_ulong]
    ole32.CoInitializeEx.restype = c_long
    ole32.CoCreateInstance.argtypes = [
        POINTER(_GUID), c_void_p, c_ulong, POINTER(_GUID), POINTER(c_void_p)
    ]
    ole32.CoCreateInstance.restype = c_long
    ole32.PropVariantClear.argtypes = [POINTER(_PROPVARIANT)]
    ole32.PropVariantClear.restype = c_long

    hr_init = ole32.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED
    factory = c_void_p()
    decoder = c_void_p()
    frame = c_void_p()
    reader = c_void_p()
    try:
        hr = ole32.CoCreateInstance(
            byref(_CLSID_WIC), None, 1, byref(_IID_WIC), byref(factory))
        if hr < 0:
            raise RuntimeError(f"CoCreateInstance failed: {hr:#x}")
        hr = _com_vcall(
            factory, 3, c_long, c_wchar_p, POINTER(_GUID),
            c_ulong, c_uint, POINTER(c_void_p),
        )(str(path), None, 0x80000000, 0, byref(decoder))
        if hr < 0:
            raise RuntimeError(f"CreateDecoderFromFilename failed: {hr:#x}")
        hr = _com_vcall(
            decoder, 13, c_long, c_uint, POINTER(c_void_p)
        )(0, byref(frame))
        if hr < 0:
            raise RuntimeError(f"GetFrame failed: {hr:#x}")
        hr = _com_vcall(
            frame, 8, c_long, POINTER(c_void_p)
        )(byref(reader))
        if hr < 0:
            raise RuntimeError(f"GetMetadataQueryReader failed: {hr:#x}")
        out: dict[str, int | None] = {}
        for key in ("System.Rating", "System.SimpleRating"):
            pv = _PROPVARIANT()
            hr = _com_vcall(
                reader, 5, c_long, c_wchar_p, POINTER(_PROPVARIANT)
            )(key, byref(pv))
            if hr == 0:
                if pv.vt in (2, 18):    # VT_I2 / VT_UI2
                    out[key] = int(pv.val & 0xFFFF)
                elif pv.vt in (3, 19):  # VT_I4 / VT_UI4
                    out[key] = int(pv.val & 0xFFFFFFFF)
                else:
                    out[key] = int(pv.val)
                ole32.PropVariantClear(byref(pv))
            else:
                out[key] = None
        return out
    finally:
        _com_release(reader)
        _com_release(frame)
        _com_release(decoder)
        _com_release(factory)
        if hr_init in (0, 1):
            ole32.CoUninitialize()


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
    from app.exif import read_exif, read_rating
    from app.core import rating_sync
    from app.core.xmp_write import (build_xmp, maybe_write_for_photo,
                                    read_xmp, read_xmp_head, write_rating)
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
    check("<MicrosoftPhoto:Rating>75</MicrosoftPhoto:Rating>" in s,
          "rating=4 → MicrosoftPhoto:Rating=75 入包")
    check('xmlns:MicrosoftPhoto="http://ns.microsoft.com/photo/1.0/"' in s,
          "MicrosoftPhoto 命名空间已声明")
    check(parse_xmp_xml(s), "build_xmp(rating=4) XML 合法")
    s0 = build_xmp(["鸟"], "2026-05-20", None, rating=0).decode("utf-8")
    check("xmp:Rating>" not in s0 and "xmp:Rating=" not in s0
          and "MicrosoftPhoto:Rating" not in s0,
          "rating=0 → 不写星级项")
    s7 = build_xmp([], "", None, rating=7).decode("utf-8")
    check("xmp:Rating>" not in s7 and "xmp:Rating=" not in s7
          and "MicrosoftPhoto:Rating" not in s7,
          "rating=7(越界) → 不写星级项")
    check("鸟" in s and "2026-05-20" in s, "原有字段不受影响(关键词/日期)")

    # ---------- [2] 四种 JPEG: 写 1~5 读回 + 字节级只动 APP1 段 ----------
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
        st, nxmp, nexif = strip_app1_meta(b0)
        stripped[n] = (st, nxmp, nexif, sos_bytes(b0))

    for n, p in files.items():
        for r in range(1, 6):
            ok = write_rating(p, r)
            got = read_rating(str(p))
            if not (ok and got == r):
                check(False, f"{n} 写{r}读回 (ok={ok}, got={got})")
                break
        else:
            check(True, f"{n} 写入1~5逐个读回同值")
    # 字节级: 除 APP1(EXIF/XMP) 段外逐字节不变; SOS..EOI 扫描流逐字节不变;
    # XMP/EXIF 段不重复插段
    for n, p in files.items():
        st0, nxmp0, _nexif0, sos0 = stripped[n]
        b1 = p.read_bytes()
        st1, nxmp1, nexif1 = strip_app1_meta(b1)
        check(st1 == st0, f"{n} 除APP1段外逐字节不变")
        check(sos_bytes(b1) == sos0, f"{n} SOS..EOI 压缩像素流逐字节不变")
        check(nxmp1 == max(nxmp0, 1),
              f"{n} XMP 段数 {nxmp0}→{nxmp1}"
              + ("(新建)" if nxmp0 == 0 else "(不重复插段)"))
        check(nexif1 == 1, f"{n} EXIF 段数=1 (got {nexif1})")
        check(b1.count(b"<x:xmpmeta") == 1, f"{n} x:xmpmeta 只有一份")
        check(parse_xmp_xml(read_xmp(p)), f"{n} XMP 为合法 XML")
        check(px_of(p) == px_before[n], f"{n} 像素重解码逐点相等")
    # 原有关键词保留 + XMP 同时带 xmp:Rating 与 MicrosoftPhoto:Rating
    xa = read_xmp(files["a_elem_camorder"]) or ""
    check("<xmp:Rating>5</xmp:Rating>" in xa
          and "<MicrosoftPhoto:Rating>99</MicrosoftPhoto:Rating>" in xa
          and "旧关键词" in xa,
          "a 写入5星含 xmp:Rating+MicrosoftPhoto:Rating, 旧关键词保留")
    xb = read_xmp(files["b_attr"]) or ""
    check("<xmp:Rating>5</xmp:Rating>" in xb
          and "<MicrosoftPhoto:Rating>99</MicrosoftPhoto:Rating>" in xb
          and 'xmp:Rating="4"' not in xb and "老种" in xb,
          "b 属性旧值清除并写入双字段, 旧关键词保留")
    # 双写形式(极少数文件同时带属性+元素): 统一清理后写新值, 不留矛盾旧值
    pb2 = u / "e_both.jpg"
    make_jpg(pb2, xmp=packet(f'<rdf:Description rdf:about="" {NS} '
                             'xmp:Rating="4"><xmp:Rating>4</xmp:Rating>'
                             "</rdf:Description>"))
    check(read_rating(str(pb2)) == 4, "双写形式预置读出4")
    write_rating(pb2, 2)
    xe = read_xmp(pb2) or ""
    check("<xmp:Rating>2</xmp:Rating>" in xe
          and "<MicrosoftPhoto:Rating>25</MicrosoftPhoto:Rating>" in xe
          and 'xmp:Rating="4"' not in xe and "<xmp:Rating>4</xmp:Rating>" not in xe
          and parse_xmp_xml(xe),
          "双写形式: 旧属性与旧元素一并替换且 XML 合法")
    check(read_rating(str(pb2)) == 2, "双写形式: 写2后读回2")
    write_rating(pb2, 0)
    xe0 = read_xmp(pb2) or ""
    check("Rating" not in xe0 and parse_xmp_xml(xe0),
          "双写形式: 写0两种形式一起移除")
    check(read_rating(str(pb2)) == 0, "双写形式: 写0后读回0")

    # ---------- [3] 写 0 移除星级 ----------
    print("[3] 写0移除")
    write_rating(files["a_elem_camorder"], 0)
    check(read_rating(str(files["a_elem_camorder"])) == 0, "a 写0→读回0")
    xa0 = read_xmp(files["a_elem_camorder"]) or ""
    check("xmp:Rating" not in xa0 and "MicrosoftPhoto:Rating" not in xa0,
          "a 星级元素已从包中移除")
    write_rating(files["b_attr"], 0)
    check("Rating" not in (read_xmp(files["b_attr"]) or ""),
          "b 属性形式星级已移除")
    write_rating(files["d_pct"], 0)
    xd = read_xmp(files["d_pct"]) or ""
    check("xmp:Rating" not in xd.replace("xmp:RatingPercent", "")
          and "MicrosoftPhoto:Rating" not in xd,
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
    broken_xmp = u / "broken_xmp.jpg"
    make_jpg(broken_xmp, xmp=b"<?xpacket <x:xmpm <rdf:Des")
    h_bx = sha256(broken_xmp)
    check(write_rating(broken_xmp, 4) is False and sha256(broken_xmp) == h_bx,
          "残缺 XMP→False 且原件逐字节不动")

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
    check("<xmp:Rating>5</xmp:Rating>" in xa2
          and "<MicrosoftPhoto:Rating>99</MicrosoftPhoto:Rating>" in xa2,
          "重建包后同时保留 xmp:Rating 与 MicrosoftPhoto:Rating")
    check(read_rating(str(pa)) == 5, "重建包后星级仍为5(不被冲掉)")
    w6 = wic_read_ratings(pa)
    check(w6 == {"System.Rating": 99, "System.SimpleRating": 5},
          f"重建包后 Windows WIC 仍读出 99/5 ({w6})")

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
    # 开关此时为开([5]打开)——点4星 → 文件应出现 xmp:Rating=4 + WIC=75/4
    dlg.star_btns[3].click()
    app.processEvents()
    check(read_rating(str(pc)) == 4, "查看器点4星→文件 read_rating=4")
    w8 = wic_read_ratings(pc)
    check(w8 == {"System.Rating": 75, "System.SimpleRating": 4},
          f"查看器点4星→Windows WIC 读出 75/4 ({w8})")
    check(lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                           (pid_c,)).fetchone()["rating"] == 4,
          "查看器点4星→库内星级=4")
    # 清星 → 文件星级移除 + WIC=None
    dlg.star_clear.click()
    app.processEvents()
    check(read_rating(str(pc)) == 0, "查看器清星→文件星级移除(读回0)")
    w8_0 = wic_read_ratings(pc)
    check(w8_0 == {"System.Rating": None, "System.SimpleRating": None},
          f"查看器清星→Windows WIC 读出 None/None ({w8_0})")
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

    # ---------- [9] 真实世界 JPEG + 无损 EXIF + Windows 11 WIC 实测 ----------
    print("[9] 真实世界 JPEG / 无损 EXIF / Windows WIC 实测")
    rw = D / "realworld"
    rw.mkdir()

    # [9a] 纯白板 JPEG(无 XMP 无 EXIF) → 写 4★
    p_plain = rw / "plain.jpg"
    make_jpg(p_plain)
    # 先测无 XMP 无 EXIF 清 0★ → 文件逐字节/mtime 不动
    h_p0, m_p0 = sha256(p_plain), p_plain.stat().st_mtime_ns
    check(write_rating(p_plain, 0) is True and sha256(p_plain) == h_p0
          and p_plain.stat().st_mtime_ns == m_p0,
          "[9a] 纯白板 JPEG 写 0★ → True 且文件逐字节/mtime 不动(不注入空 XMP)")
    sos_plain0 = sos_bytes(p_plain.read_bytes())
    check(write_rating(p_plain, 4) is True, "[9a] 纯白板 JPEG 写 4★ 成功")
    check(read_rating(str(p_plain)) == 4, "[9a] app.exif.read_rating() == 4")
    xh = read_xmp_head(p_plain) or ""
    check("<xmp:Rating>4</xmp:Rating>" in xh
          and "<MicrosoftPhoto:Rating>75</MicrosoftPhoto:Rating>" in xh
          and parse_xmp_xml(xh),
          "[9a] read_xmp_head 含 xmp:Rating=4 与 MicrosoftPhoto:Rating=75 且 XML 合法")
    with Image.open(p_plain) as im_p:
        ex_p = im_p.getexif()
        check(ex_p.get(0x4746) == 4 and ex_p.get(0x4749) == 75,
              f"[9a] Pillow getexif() 0x4746=4, 0x4749=75 (got {ex_p.get(0x4746)}, {ex_p.get(0x4749)})")
    w_p = wic_read_ratings(p_plain)
    check(w_p == {"System.Rating": 75, "System.SimpleRating": 4},
          f"[9a] Windows WIC System.Rating=75, SimpleRating=4 ({w_p})")
    check(sos_bytes(p_plain.read_bytes()) == sos_plain0,
          "[9a] SOS..EOI 扫描流逐字节不变")

    # [9b] 自闭合 <rdf:Description ... xmp:CreatorTool="Lightroom" /> → 写 5★
    p_sc = rw / "self_closing.jpg"
    make_jpg(p_sc, xmp=packet(
        '<rdf:Description rdf:about="" '
        'xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
        'xmp:CreatorTool="Lightroom" />'))
    check(write_rating(p_sc, 5) is True, "[9b] 自闭合 Description 写 5★ 成功")
    x_sc = read_xmp(p_sc) or ""
    check('xmp:CreatorTool="Lightroom"' in x_sc and parse_xmp_xml(x_sc)
          and "<xmp:Rating>5</xmp:Rating>" in x_sc
          and "<MicrosoftPhoto:Rating>99</MicrosoftPhoto:Rating>" in x_sc,
          "[9b] 自闭合展开成功: 保留 CreatorTool, XML 合法")
    check(read_rating(str(p_sc)) == 5, "[9b] read_rating() == 5")
    w_sc = wic_read_ratings(p_sc)
    check(w_sc == {"System.Rating": 99, "System.SimpleRating": 5},
          f"[9b] Windows WIC 返回 99/5 ({w_sc})")

    # [9c] 多 <rdf:Description>(第一个自闭合, 第二个开闭) → 写 3★
    p_multi = rw / "multi_desc.jpg"
    make_jpg(p_multi, xmp=packet(
        '<rdf:Description rdf:about="" '
        'xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
        'xmp:CreatorTool="Adobe Camera Raw"/>\n'
        '<rdf:Description rdf:about="" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        '  <dc:subject><rdf:Bag><rdf:li>翠鸟</rdf:li></rdf:Bag></dc:subject>\n'
        '</rdf:Description>'))
    check(write_rating(p_multi, 3) is True, "[9c] 多 Description 写 3★ 成功")
    x_mu = read_xmp(p_multi) or ""
    check(parse_xmp_xml(x_mu)
          and 'xmp:CreatorTool="Adobe Camera Raw"/>' in x_mu
          and "翠鸟" in x_mu
          and "<xmp:Rating>3</xmp:Rating>" in x_mu
          and "<MicrosoftPhoto:Rating>50</MicrosoftPhoto:Rating>" in x_mu,
          "[9c] 多 Description: 前置自闭合未破坏, XML 合法, 字段完整")
    check(read_rating(str(p_multi)) == 3, "[9c] read_rating() == 3")
    w_mu = wic_read_ratings(p_multi)
    check(w_mu == {"System.Rating": 50, "System.SimpleRating": 3},
          f"[9c] Windows WIC 返回 50/3 ({w_mu})")

    # [9d] 单引号 xmlns + 旧 xap:Rating + JPEG 0xFF 填充字节 → 写 4★ 与清 0★
    p_sq = rw / "single_quote_fill.jpg"
    make_jpg(p_sq, xmp=packet(
        "<rdf:Description rdf:about='' "
        "xmlns:xap='http://ns.adobe.com/xap/1.0/' "
        "xmlns:xmp='http://ns.adobe.com/xap/1.0/' "
        "xap:Rating='2'/>"))
    # 在 SOI 与首段之间注入 JPEG 规范允许的 0xFF 填充字节
    raw_sq = p_sq.read_bytes()
    p_sq.write_bytes(raw_sq[:2] + b"\xff\xff" + raw_sq[2:])
    check(write_rating(p_sq, 4) is True,
          "[9d] 单引号 xmlns + xap:Rating + 0xFF 填充字节写 4★ 成功")
    x_sq = read_xmp(p_sq) or ""
    check(parse_xmp_xml(x_sq) and "xap:Rating" not in x_sq
          and read_rating(str(p_sq)) == 4,
          "[9d] 单引号 xmlns 不重复声明, 旧 xap:Rating 清除, XML 合法")
    w_sq = wic_read_ratings(p_sq)
    check(w_sq == {"System.Rating": 75, "System.SimpleRating": 4},
          f"[9d] Windows WIC 返回 75/4 ({w_sq})")

    # [9e] 丰富 EXIF(Make/Model/ExifIFD DateTimeOriginal/GPS IFD + 旧 EXIF 2★)
    p_rich = rw / "rich_exif.jpg"
    im_r = Image.new("RGB", (96, 64), (40, 90, 140))
    ex_r = Image.Exif()
    ex_r[271] = "Canon"
    ex_r[272] = "EOS R5"
    ex_r[0x4746] = 2
    ex_r[0x4749] = 25
    ex_ifd = ex_r.get_ifd(0x8769)
    ex_ifd[36867] = "2026:05:20 08:30:00"
    ex_ifd[34855] = 800
    gps_ifd = ex_r.get_ifd(0x8825)
    gps_ifd[1] = "N"
    gps_ifd[2] = (39.0, 54.0, 15.0)
    gps_ifd[3] = "E"
    gps_ifd[4] = (116.0, 24.0, 27.0)
    im_r.save(p_rich, "JPEG", quality=85, exif=ex_r)
    sos_rich0 = sos_bytes(p_rich.read_bytes())
    px_rich0 = px_of(p_rich)
    check(read_rating(str(p_rich)) == 2, "[9e] 丰富 EXIF 预置旧星级=2")
    check(write_rating(p_rich, 5) is True, "[9e] 丰富 EXIF 写 5★ 成功")
    check(sos_bytes(p_rich.read_bytes()) == sos_rich0
          and px_of(p_rich) == px_rich0,
          "[9e] 写 5★ 后 SOS..EOI 与像素逐字节/逐点不变")
    with Image.open(p_rich) as im_r2:
        g_r = im_r2.getexif()
        check(g_r.get(0x4746) == 5 and g_r.get(0x4749) == 99,
              f"[9e] Pillow getexif() 0x4746=5, 0x4749=99 (got {g_r.get(0x4746)}, {g_r.get(0x4749)})")
        check(g_r.get(271) == "Canon" and g_r.get(272) == "EOS R5"
              and g_r.get_ifd(0x8769).get(36867) == "2026:05:20 08:30:00"
              and g_r.get_ifd(0x8769).get(34855) == 800
              and g_r.get_ifd(0x8825).get(1) == "N"
              and g_r.get_ifd(0x8825).get(3) == "E",
              "[9e] Make/Model/ExifIFD(DateTimeOriginal,ISO)/GPS IFD 全部完好")
    ex_read5 = read_exif(str(p_rich))
    check(ex_read5.get("make") == "Canon" and ex_read5.get("model") == "EOS R5"
          and ex_read5.get("dt_original") == "2026-05-20 08:30:00"
          and ex_read5.get("iso") == 800
          and abs((ex_read5.get("gps_lat") or 0) - 39.904167) < 1e-4
          and abs((ex_read5.get("gps_lon") or 0) - 116.4075) < 1e-4,
          "[9e] app.exif.read_exif() 相机与 GPS 字段全保真")
    w_r5 = wic_read_ratings(p_rich)
    check(w_r5 == {"System.Rating": 99, "System.SimpleRating": 5},
          f"[9e] Windows WIC 返回 99/5 ({w_r5})")

    # [9f] 丰富 EXIF(原无星级, 触发追加 IFD0 路径) + 反复改星不无限增长 + 清 0★
    p_rich2 = rw / "rich_exif_norating.jpg"
    ex_r2 = Image.Exif()
    ex_r2[271] = "Sony"
    ex_r2[272] = "ILCE-1"
    ex_r2.get_ifd(0x8769)[36867] = "2026:06:01 06:15:00"
    ex_r2.get_ifd(0x8825)[1] = "N"
    ex_r2.get_ifd(0x8825)[2] = (30.0, 15.0, 0.0)
    ex_r2.get_ifd(0x8825)[3] = "E"
    ex_r2.get_ifd(0x8825)[4] = (120.0, 10.0, 0.0)
    im_r.save(p_rich2, "JPEG", quality=85, exif=ex_r2)
    sos_r2_0 = sos_bytes(p_rich2.read_bytes())
    exif_sizes = []
    for step in (1, 3, 5, 2, 4, 0, 5, 0, 3, 0):
        check(write_rating(p_rich2, step) is True,
              f"[9f] 反复改星 step={step} 成功")
        exif_sizes.append(exif_seg_len(p_rich2.read_bytes()))
    # 首次加星后 IFD0 位于末尾, 后续增删/改星体积严格封顶不再增长
    check(max(exif_sizes) == exif_sizes[0] and exif_sizes[0] > 0,
          f"[9f] 反复改星 EXIF 段体积封顶不增长 (sizes={exif_sizes})")
    # 最后一步为 0★ → 验证清星后 WIC=None, read_rating=0, 相机/GPS/像素完好
    w_r2_0 = wic_read_ratings(p_rich2)
    check(w_r2_0 == {"System.Rating": None, "System.SimpleRating": None},
          f"[9f] 清 0★ 后 Windows WIC 返回 None/None ({w_r2_0})")
    check(read_rating(str(p_rich2)) == 0, "[9f] 清 0★ 后 read_rating() == 0")
    ex_r2_after = read_exif(str(p_rich2))
    check(ex_r2_after.get("make") == "Sony"
          and ex_r2_after.get("model") == "ILCE-1"
          and ex_r2_after.get("dt_original") == "2026-06-01 06:15:00"
          and abs((ex_r2_after.get("gps_lat") or 0) - 30.25) < 1e-4
          and sos_bytes(p_rich2.read_bytes()) == sos_r2_0,
          "[9f] 清 0★ 后相机 EXIF/GPS 与 SOS..EOI 像素流完好")
    # 也把 [9e] 的 rich_exif 清 0★ 并验证 WIC/read_rating/相机/像素
    check(write_rating(p_rich, 0) is True, "[9e] 丰富 EXIF 清 0★ 成功")
    w_r0 = wic_read_ratings(p_rich)
    check(w_r0 == {"System.Rating": None, "System.SimpleRating": None}
          and read_rating(str(p_rich)) == 0
          and read_exif(str(p_rich)).get("make") == "Canon"
          and sos_bytes(p_rich.read_bytes()) == sos_rich0,
          f"[9e] 丰富 EXIF 清 0★ 后 WIC=None/read_rating=0/Canon+像素完好 ({w_r0})")

    # [9g] 大端(MM) EXIF 相机照片 → 写 4★ 再清 0★
    p_be = rw / "be_exif.jpg"
    make_jpg(p_be)
    make_val = b"Nikon\x00"
    # MM TIFF: header(8) + IFD0(2 + 1*12 + 4 = 18) + Make string at offset 26
    tiff_be = (b"MM" + struct.pack(">HI", 42, 8)
               + struct.pack(">H", 1)
               + struct.pack(">HHII", 271, 2, len(make_val), 26)
               + struct.pack(">I", 0)
               + make_val)
    d_be = p_be.read_bytes()
    p_be.write_bytes(d_be[:2] + seg(0xE1, b"Exif\x00\x00" + tiff_be) + d_be[2:])
    check(write_rating(p_be, 4) is True, "[9g] 大端 MM EXIF 写 4★ 成功")
    w_be = wic_read_ratings(p_be)
    with Image.open(p_be) as im_be:
        g_be = im_be.getexif()
        check(g_be.get(271) == "Nikon" and g_be.get(0x4746) == 4
              and g_be.get(0x4749) == 75
              and w_be == {"System.Rating": 75, "System.SimpleRating": 4},
              f"[9g] 大端 EXIF: Nikon 保留, 0x4746=4/0x4749=75, WIC={w_be}")
    check(write_rating(p_be, 0) is True
          and wic_read_ratings(p_be) == {"System.Rating": None,
                                         "System.SimpleRating": None}
          and read_exif(str(p_be)).get("make") == "Nikon",
          "[9g] 大端 EXIF 清 0★ 后 WIC=None 且 Nikon 保留")

    # [9h] 接近 64KB 上限的 EXIF 段 → 回退纯 XMP 写回且不失败
    p_bigex = rw / "near_64k_exif.jpg"
    make_jpg(p_bigex)
    pad_len = 65500 - 26
    tiff_big = (b"II" + struct.pack("<HI", 42, 8)
                + struct.pack("<H", 1)
                + struct.pack("<HHII", 271, 2, 6, 26)
                + struct.pack("<I", 0)
                + b"Leica\x00" + b"\x00" * (pad_len - 6))
    d_big = p_bigex.read_bytes()
    p_bigex.write_bytes(
        d_big[:2] + seg(0xE1, b"Exif\x00\x00" + tiff_big) + d_big[2:])
    check(write_rating(p_bigex, 3) is True
          and read_rating(str(p_bigex)) == 3
          and wic_read_ratings(p_bigex) == {"System.Rating": 50,
                                            "System.SimpleRating": 3}
          and read_exif(str(p_bigex)).get("make") == "Leica",
          "[9h] 接近 64KB EXIF 回退纯 XMP 写回成功且 WIC=50/3, Leica 保留")

    # [9i] 嵌套 <rdf:Description>(如 Lightroom xmpMM:History) → 写到顶层而非历史节点
    p_nest = rw / "nested_desc.jpg"
    make_jpg(p_nest, xmp=packet(
        '<rdf:Description rdf:about="" '
        'xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
        'xmlns:xmpMM="http://ns.adobe.com/xap/1.0/mm/" '
        'xmlns:stEvt="http://ns.adobe.com/xap/1.0/sType/ResourceEvent#">'
        '<xmpMM:History><rdf:Seq><rdf:li>'
        '<rdf:Description stEvt:action="saved"/>'
        '</rdf:li></rdf:Seq></xmpMM:History>'
        '</rdf:Description>'))
    check(write_rating(p_nest, 5) is True, "[9i] 嵌套 Description 写 5★ 成功")
    x_ne = read_xmp(p_nest) or ""
    check(parse_xmp_xml(x_ne)
          and x_ne.find("<xmp:Rating>5</xmp:Rating>") > x_ne.find("</xmpMM:History>")
          and wic_read_ratings(p_nest) == {"System.Rating": 99,
                                           "System.SimpleRating": 5},
          "[9i] 嵌套 Description: 星级写入顶层 Description(非 History 内)且 WIC=99/5")

    print("\n[ok] 全部场景执行完毕")


if __name__ == "__main__":
    sys.exit(main())
