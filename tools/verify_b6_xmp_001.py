# -*- coding: utf-8 -*-
"""BT-XMP-001 验证：XMP 合并写回 + 完整文件级保护（V12 §3.4 10 场景矩阵）。

覆盖（合成 Pillow JPEG，纯本地临时目录，不碰真实照片/真实图库）：
  [1] 无 XMP 新增：插入标准 APP1，其余字节逐字节不变，Pillow 可解码
  [2] 已有鸟迹 XMP 更新：旧鸟名移除、日期/版权/星级更新、单 xmpmeta
  [3] 第三方/Lightroom/未知命名空间字段完整保留；第三方关键词保留+去重合并
  [4] 多 APP1（EXIF+APP2 ICC+未知 APP1）只替换 XMP 段，其余逐字节不变
  [5] 扩展 XMP APP1 → 中止（extended_xmp），原文件逐字节不变
  [6] 多个标准 XMP APP1 → 中止（multiple_xmp），原文件逐字节不变
  [7] 损坏/非预期 XMP → 中止（xmp_corrupt/xmp_structure），原文件不变
  [8] 合并后超过 65533 APP1 上限 → 中止（xmp_too_large），原文件不变
  [9] 验证失败/备份失败/替换失败 → 中止且原文件逐字节不变、无 tmp 残留
 [10] 幂等+备份原始 XMP 包+非 JPEG 跳过+显式开关（5.10 默认关）+第三方字段
      再次写回不被冲掉
退出码 0=ALL PASS，1=有失败。
"""
from __future__ import annotations

import hashlib
import os
import shutil
import struct
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'PASS' if cond else 'FAIL'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


XMP_HDR = b"http://ns.adobe.com/xap/1.0/\x00"
EXT_HDR = b"http://ns.adobe.com/xmp/extension/\x00"


def seg(marker: int, payload: bytes) -> bytes:
    return bytes((0xFF, marker)) + struct.pack(">H", len(payload) + 2) + payload


def packet(inner: str) -> bytes:
    x = ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
         '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
         '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
         + inner + "\n</rdf:RDF></x:xmpmeta>\n"
         '<?xpacket end="w"?>')
    return x.encode("utf-8")


def make_base_jpeg(path: Path):
    from PIL import Image
    im = Image.new("RGB", (64, 48), (90, 140, 70))
    im.save(path, "JPEG", quality=80)
    return path.read_bytes()


def inject_after_app0(data: bytes, chunks: bytes) -> bytes:
    """把 chunks 插在 SOI(+APP0 之后)、其余段之前（不改其他字节）。"""
    from app.core.xmp_write import _jpeg_tokens
    toks, err = _jpeg_tokens(data)
    if toks is None:
        raise AssertionError(err)
    pos = 2
    if toks and toks[0]["marker"] == 0xE0:
        pos = toks[0]["end"]
    return data[:pos] + chunks + data[pos:]


def make_jpeg(path: Path, *, xmp: bytes | None = None,
              extra_segments: bytes = b"") -> Path:
    data = make_base_jpeg(path)
    chunks = extra_segments
    if xmp is not None:
        chunks += seg(0xE1, XMP_HDR + xmp)
    if chunks:
        data = inject_after_app0(data, chunks)
    path.write_bytes(data)
    return path


def non_xmp_bytes(data: bytes) -> bytes:
    from app.core.xmp_write import _jpeg_tokens, _is_xmp_token
    toks, err = _jpeg_tokens(data)
    if toks is None:
        raise AssertionError(err)
    out = bytearray(data[:2])
    pos = 2
    for t in toks:
        if _is_xmp_token(t):
            out += data[pos:t["start"]]
            pos = t["end"]
        # continue; at end append trailing slice from pos
    # 简化：直接删掉所有标准 XMP 段原始字节
    pieces = []
    pos = 2
    for t in toks:
        if _is_xmp_token(t):
            pieces.append(data[pos:t["start"]])
            pos = t["end"]
    pieces.append(data[pos:])
    return b"".join(pieces)


def third_party_xmp() -> bytes:
    inner = (
        '<rdf:Description rdf:about="" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
        'xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/" '
        'xmlns:MicrosoftPhoto="http://ns.microsoft.com/photo/1.0/" '
        'xmlns:lr="http://ns.adobe.com/lightroom/1.0/" '
        'xmlns:ex="urn:example:custom">'
        '<dc:title><rdf:Alt><rdf:li xml:lang="x-default">My Title</rdf:li>'
        '</rdf:Alt></dc:title>'
        '<dc:description><rdf:Alt><rdf:li xml:lang="x-default">My Desc'
        '</rdf:li></rdf:Alt></dc:description>'
        '<dc:subject><rdf:Bag><rdf:li>ThirdPartyKey</rdf:li>'
        '<rdf:li>鸟类</rdf:li></rdf:Bag></dc:subject>'
        '<photoshop:City>Shanghai</photoshop:City>'
        '<lr:hierarchicalSubject><rdf:Bag><rdf:li>Trips|2026</rdf:li>'
        '</rdf:Bag></lr:hierarchicalSubject>'
        '<ex:customField ex:flag="keep">value-123</ex:customField>'
        '<xmp:CreatorTool>Lightroom Classic 14.0</xmp:CreatorTool>'
        '<xmp:Rating>3</xmp:Rating>'
        '<MicrosoftPhoto:Rating>50</MicrosoftPhoto:Rating>'
        '<photoshop:DateCreated>2020-01-01</photoshop:DateCreated>'
        '<dc:rights><rdf:Alt><rdf:li xml:lang="x-default">Old Rights'
        '</rdf:li></rdf:Alt></dc:rights>'
        '</rdf:Description>'
    )
    return packet(inner)


DC = "{http://purl.org/dc/elements/1.1/}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
XMPNS = "{http://ns.adobe.com/xap/1.0/}"
PS = "{http://ns.adobe.com/photoshop/1.0/}"
MS = "{http://ns.microsoft.com/photo/1.0/}"
LR = "{http://ns.adobe.com/lightroom/1.0/}"
EX = "{urn:example:custom}"
BT = "{https://birdtrace.app/ns/1.0/}"


def parse_xmp_root(text: str):
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True,
                                                insert_pis=True))
    return ET.fromstring(text.encode("utf-8"), parser=parser)


def values(root, ns, local):
    return [el.text or "" for el in root.iter(ns + local)]


def li_texts(root, ns, local):
    out = []
    for el in root.iter(ns + local):
        out.extend(li.text or "" for li in el.iter(RDF + "li"))
    return out


def main() -> int:
    from PIL import Image
    from app.core import xmp_write as xw

    td = Path(tempfile.mkdtemp(prefix="bt_b6_xmp_"))
    try:
        bk = td / "xmp_backup"
        xmp = xw.build_xmp(["斑头大翠鸟", "Crested Kingfisher",
                            "Megaceryle lugubris"], "2026-05-20", "© 苏坡慢",
                           rating=4)
        src_xmp = "斑头大翠鸟"

        # ---------- [1] 无 XMP 新增 ----------
        print("[1] 无 XMP 新增（插入标准 APP1，其余字节逐字节不变）")
        p1 = make_jpeg(td / "no_xmp.jpg")
        orig = p1.read_bytes()
        r = xw.write_xmp_detailed(p1, xmp, backup_dir=bk)
        check(r["ok"], f"写入成功({r['reason']} {r['detail']})")
        out = p1.read_bytes()
        check(non_xmp_bytes(out) == non_xmp_bytes(orig),
              "除新建 XMP 段外原文件字节逐字节不变")
        with Image.open(p1) as im:
            im.load()
            check(im.size == (64, 48), "Pillow 完整解码成功")
        txt = xw.read_xmp(p1) or ""
        check(src_xmp in txt and "2026-05-20" in txt and "© 苏坡慢" in txt,
              "关键词/日期/版权已写入 XMP")
        check("<xmp:Rating>4</xmp:Rating>" in txt
              and "<MicrosoftPhoto:Rating>75</MicrosoftPhoto:Rating>" in txt,
              "星级双字段写入")
        check(not list(td.glob("*.birdtrace-xmp-tmp")), "无临时文件残留")

        # ---------- [2] 已有鸟迹 XMP 更新 ----------
        print("[2] 已有鸟迹 XMP 更新（旧关键词清理/新字段更新）")
        xmp2 = xw.build_xmp(["普通翠鸟", "Common Kingfisher",
                             "Alcedo atthis"], "2026-06-01", "© New", rating=5)
        r2 = xw.write_xmp_detailed(p1, xmp2, backup_dir=bk)
        check(r2["ok"], f"更新成功({r2['reason']})")
        t2 = xw.read_xmp(p1) or ""
        check("普通翠鸟" in t2 and src_xmp not in t2, "旧鸟迹关键词被替换")
        check("2026-06-01" in t2 and "© New" in t2 and
              "<xmp:Rating>5</xmp:Rating>" in t2, "日期/版权/星级更新")
        check(t2.count("<x:xmpmeta") == 1, "单份 xmpmeta")
        bk_files = sorted(bk.glob("*.xmp"))
        check(bool(bk_files), f"写前备份原始 XMP 包({len(bk_files)} 份)")
        if bk_files:
            # 第一次写前无既有 XMP；第二次写前应有第一版原始包
            check(any("斑头大翠鸟".encode("utf-8") in p.read_bytes()
                      for p in bk_files),
                  "备份内容含原始 XMP 包（未写入前的旧包）")

        # ---------- [3] Lightroom/第三方字段完整保留 ----------
        print("[3] 第三方/Lightroom/未知命名空间保留 + 第三方关键词合并")
        p3 = make_jpeg(td / "third.jpg", xmp=third_party_xmp())
        before_xmp = third_party_xmp()
        r3 = xw.write_xmp_detailed(p3, xmp, backup_dir=bk / "third")
        check(r3["ok"], f"第三方文件写入成功({r3['reason']} {r3['detail']})")
        t3 = xw.read_xmp(p3) or ""
        root3 = parse_xmp_root(t3)
        check(li_texts(root3, DC, "title") == ["My Title"], "dc:title 保留")
        check(li_texts(root3, DC, "description") == ["My Desc"],
              "dc:description 保留")
        check(values(root3, PS, "City") == ["Shanghai"], "photoshop:City 保留")
        check(li_texts(root3, LR, "hierarchicalSubject") == ["Trips|2026"],
              "Lightroom 命名空间字段保留")
        check(values(root3, EX, "customField") == ["value-123"]
              and any(e.attrib.get(EX + "flag") == "keep"
                      for e in root3.iter(EX + "customField")),
              "未知命名空间元素/属性保留")
        check(values(root3, XMPNS, "CreatorTool")
              == ["Lightroom Classic 14.0"], "第三方 CreatorTool 保留")
        kws = li_texts(root3, DC, "subject")
        check(kws[:2] == ["ThirdPartyKey", "鸟类"]
              and "斑头大翠鸟" in kws and "Crested Kingfisher" in kws
              and "Megaceryle lugubris" in kws,
              f"第三方关键词保留并去重合并({kws})")
        check(values(root3, XMPNS, "Rating") == ["4"]
              and values(root3, MS, "Rating") == ["75"],
              "受管星级字段更新为 4/75")
        check(values(root3, PS, "DateCreated") == ["2026-05-20"]
              and li_texts(root3, DC, "rights") == ["© 苏坡慢"],
              "受管日期/版权更新")
        # 备份内容是原始第三方 XMP 包
        bp = list((bk / "third").glob("*.xmp"))
        check(bp and bp[-1].read_bytes() == before_xmp,
              "写前备份为原始第三方 XMP 包（字节一致）")
        # 再次写回不同鸟种：旧鸟迹关键词移除、第三方关键词/字段保留
        xmp_b = xw.build_xmp(["新种B", "New Bird B", "Novus b"],
                             "2026-07-01", "© B", rating=2)
        r3b = xw.write_xmp_detailed(p3, xmp_b, backup_dir=bk / "third")
        check(r3b["ok"], "第三方文件二次写回成功")
        t3b = xw.read_xmp(p3) or ""
        root3b = parse_xmp_root(t3b)
        kws_b = li_texts(root3b, DC, "subject")
        check("ThirdPartyKey" in kws_b and "鸟类" in kws_b
              and "新种B" in kws_b and "斑头大翠鸟" not in kws_b,
              f"第三方关键词仍在、旧鸟迹关键词已移除({kws_b})")
        check(li_texts(root3b, DC, "title") == ["My Title"]
              and values(root3b, PS, "City") == ["Shanghai"]
              and li_texts(root3b, LR, "hierarchicalSubject") == ["Trips|2026"]
              and "Lightroom Classic 14.0"
              in values(root3b, XMPNS, "CreatorTool"),
              "二次写回仍保留第三方字段")

        # ---------- [4] 多 APP1 / EXIF / APP2 只改 XMP 段 ----------
        print("[4] 多 APP1(未知 APP1 + APP2) 只替换 XMP 段")
        extra = seg(0xE2, b"ICC_PROFILE\x00dummy-profile" * 4)
        extra += seg(0xE1, b"http://ns.adobe.com/Unknown/1.0/\x00keepme")
        p4 = make_jpeg(td / "multi_app1.jpg", xmp=third_party_xmp(),
                       extra_segments=extra)
        orig4 = p4.read_bytes()
        r4 = xw.write_xmp_detailed(p4, xmp, backup_dir=bk / "multi")
        check(r4["ok"], f"多 APP1 文件写入成功({r4['reason']})")
        out4 = p4.read_bytes()
        check(non_xmp_bytes(out4) == non_xmp_bytes(orig4),
              "其余 APP1/APP2/SOS 等字节逐字节不变")
        check(out4.count(HDR_PREFIX := b"http://ns.adobe.com/xap/1.0/\x00") == 1,
              "标准 XMP APP1 仍恰一份")
        with Image.open(p4) as im4:
            im4.load()
            check(True, "多 APP1 输出 Pillow 仍可完整解码")

        # ---------- [5] 扩展 XMP 中止 ----------
        print("[5] 扩展 XMP APP1 → 中止")
        p5 = make_jpeg(td / "ext_xmp.jpg")
        data5 = p5.read_bytes()
        data5 = inject_after_app0(data5, seg(
            0xE1, EXT_HDR + b"GUID" + b"\x00" * 32))
        p5.write_bytes(data5)
        h5 = hashlib.sha256(p5.read_bytes()).hexdigest()
        r5 = xw.write_xmp_detailed(p5, xmp, backup_dir=bk / "ext")
        check(not r5["ok"] and r5["reason"] == "extended_xmp",
              f"扩展 XMP → 中止({r5['reason']})")
        check(hashlib.sha256(p5.read_bytes()).hexdigest() == h5,
              "原文件逐字节不变")
        check(not list(td.glob("*.birdtrace-xmp-tmp")), "无临时文件残留")

        # ---------- [6] 多标准 XMP 中止 ----------
        print("[6] 多个标准 XMP APP1 → 中止")
        p6 = make_jpeg(td / "two_xmp.jpg")
        data6 = p6.read_bytes()
        data6 = inject_after_app0(
            data6, seg(0xE1, XMP_HDR + third_party_xmp())
            + seg(0xE1, XMP_HDR + third_party_xmp()))
        p6.write_bytes(data6)
        h6 = hashlib.sha256(p6.read_bytes()).hexdigest()
        r6 = xw.write_xmp_detailed(p6, xmp, backup_dir=bk / "two")
        check(not r6["ok"] and r6["reason"] == "multiple_xmp",
              f"多 XMP 段 → 中止({r6['reason']})")
        check(hashlib.sha256(p6.read_bytes()).hexdigest() == h6,
              "原文件逐字节不变")

        # ---------- [7] 损坏/非预期 XMP 中止 ----------
        print("[7] 损坏/非预期 XMP → 中止")
        p7 = make_jpeg(td / "corrupt.jpg",
                       xmp=b"<?xpacket <x:xmpm <rdf:Des")
        h7 = hashlib.sha256(p7.read_bytes()).hexdigest()
        r7 = xw.write_xmp_detailed(p7, xmp, backup_dir=bk / "corrupt")
        check(not r7["ok"] and r7["reason"] == "xmp_corrupt",
              f"损坏包 → 中止({r7['reason']})")
        check(hashlib.sha256(p7.read_bytes()).hexdigest() == h7,
              "原文件逐字节不变")
        p7b = make_jpeg(td / "unexpected_root.jpg",
                        xmp=b"<foo><bar/></foo>")
        h7b = hashlib.sha256(p7b.read_bytes()).hexdigest()
        r7b = xw.write_xmp_detailed(p7b, xmp, backup_dir=bk / "unexp")
        check(not r7b["ok"] and r7b["reason"] == "xmp_structure",
              f"非 xmpmeta/RDF 结构 → 中止({r7b['reason']})")
        check(hashlib.sha256(p7b.read_bytes()).hexdigest() == h7b,
              "原文件逐字节不变")

        # ---------- [8] 超长中止 ----------
        print("[8] 合并后超 65533 APP1 上限 → 中止")
        p8 = make_jpeg(td / "too_big.jpg")
        h8 = hashlib.sha256(p8.read_bytes()).hexdigest()
        huge = xw.build_xmp(["k" * 66000], "2026-01-01")
        r8 = xw.write_xmp_detailed(p8, huge, backup_dir=bk / "big")
        check(not r8["ok"] and r8["reason"] == "xmp_too_large",
              f"超长 → 中止({r8['reason']})")
        check(hashlib.sha256(p8.read_bytes()).hexdigest() == h8,
              "原文件逐字节不变")

        # ---------- [9] 验证/备份/替换失败中止 ----------
        print("[9] 验证/备份/替换失败 → 中止且原件不变")
        p9 = make_jpeg(td / "fail1.jpg", xmp=third_party_xmp())
        h9 = hashlib.sha256(p9.read_bytes()).hexdigest()
        orig_validate = xw._validate_written

        def _boom_validate(*a, **kw):
            raise xw._XmpAbort("validate_failed", "injected")
        xw._validate_written = _boom_validate
        try:
            r9 = xw.write_xmp_detailed(p9, xmp, backup_dir=bk / "v")
        finally:
            xw._validate_written = orig_validate
        check(not r9["ok"] and r9["reason"] == "validate_failed",
              f"验证失败 → 中止({r9['reason']})")
        check(hashlib.sha256(p9.read_bytes()).hexdigest() == h9,
              "验证失败原文件逐字节不变")
        check(not list(td.glob("*.birdtrace-xmp-tmp")), "无临时文件残留")

        orig_backup = xw._backup_xmp_packet

        def _boom_backup(*a, **kw):
            raise xw._XmpAbort("backup_failed", "injected")
        xw._backup_xmp_packet = _boom_backup
        try:
            r9b = xw.write_xmp_detailed(p9, xmp, backup_dir=bk / "b")
        finally:
            xw._backup_xmp_packet = orig_backup
        check(not r9b["ok"] and r9b["reason"] == "backup_failed",
              f"备份失败 → 中止({r9b['reason']})")
        check(hashlib.sha256(p9.read_bytes()).hexdigest() == h9,
              "备份失败原文件逐字节不变")

        orig_replace = os.replace

        def _fail_replace(a, b):
            raise FileNotFoundError(2, "not found")
        os.replace = _fail_replace
        try:
            r9c = xw.write_xmp_detailed(p9, xmp, backup_dir=bk / "r")
        finally:
            os.replace = orig_replace
        check(not r9c["ok"] and r9c["reason"] == "replace_failed",
              f"替换失败 → 中止({r9c['reason']})")
        check(hashlib.sha256(p9.read_bytes()).hexdigest() == h9,
              "替换失败原文件逐字节不变")
        check(not list(td.glob("*.birdtrace-xmp-tmp")), "无临时文件残留")

        # ---------- [10] 幂等/非JPEG/显式开关 ----------
        print("[10] 幂等/非JPEG/显式开关(5.10 不自动重写)")
        p10 = make_jpeg(td / "idem.jpg", xmp=third_party_xmp())
        ra = xw.write_xmp_detailed(p10, xmp, backup_dir=bk / "idem")
        ta = xw.read_xmp(p10) or ""
        rb = xw.write_xmp_detailed(p10, xmp, backup_dir=bk / "idem")
        tb = xw.read_xmp(p10) or ""
        check(ra["ok"] and rb["ok"] and ta == tb,
              "相同内容写两次 → 幂等（XMP 文本一致）")
        root10 = parse_xmp_root(tb)
        kws10 = li_texts(root10, DC, "subject")
        check(kws10.count("ThirdPartyKey") == 1
              and kws10.count("斑头大翠鸟") == 1
              and len(kws10) == 5,
              f"关键词无重复({kws10})")
        png = td / "x.png"
        Image.new("RGB", (8, 8), (1, 2, 3)).save(png, "PNG")
        hp = hashlib.sha256(png.read_bytes()).hexdigest()
        rp = xw.write_xmp_detailed(png, xmp, backup_dir=bk / "png")
        check(not rp["ok"] and rp["reason"] == "not_jpeg",
              "非 JPEG → 跳过")
        check(hashlib.sha256(png.read_bytes()).hexdigest() == hp,
              "PNG 未被修改")
        # 显式开关：xmp_writeback 关 → 不写；开 → 合并写回并备份到 lib/xmp_backup
        p10b = make_jpeg(td / "hook.jpg", xmp=third_party_xmp())
        ph = hashlib.sha256(p10b.read_bytes()).hexdigest()

        class _Cur:
            def __init__(self, row):
                self.row = row

            def fetchone(self):
                return self.row

        class _FakeLib:
            def __init__(self, lib_root):
                self.root = Path(lib_root)
                self.store = {"xmp_writeback": "0"}
                self.conn = type("C", (), {"execute": lambda s, *a: _Cur({
                    "path": str(p10b), "rating": 4, "eff_code": "codeX",
                    "ts": "2026-05-20 10:00:00"})})()

            def get_setting(self, k, d=""):
                return self.store.get(k, d)

            def set_setting(self, k, v):
                self.store[k] = v

            def species_info(self, code):
                return {"cn": "测试鸟", "en": "Test Bird", "sci": "Testus avis"}

            def effective_copyright(self, pid):
                return {"copyright_notice": "© Hook"}

        fl = _FakeLib(td / "lib")
        dis = xw.maybe_write_for_photo_detail(fl, 1)
        check(not dis["ok"] and dis["reason"] == "disabled",
              "xmp_writeback=0 → 不写")
        check(hashlib.sha256(p10b.read_bytes()).hexdigest() == ph,
              "开关关闭文件不变（5.10 不自动重写）")
        fl.set_setting("xmp_writeback", "1")
        en = xw.maybe_write_for_photo_detail(fl, 1)
        check(en["ok"], f"显式开启后写回成功({en['reason']})")
        th = xw.read_xmp(p10b) or ""
        check("测试鸟" in th and "ThirdPartyKey" in th
              and "My Title" in th,
              "写回保留第三方字段和关键词")
        check(list((fl.root / "xmp_backup").glob("*.xmp")),
              "库内 xmp_backup/ 保留原始 XMP 包")

    finally:
        shutil.rmtree(td, ignore_errors=True)
    print()
    print("FAILED" if FAILED["v"] else "ALL PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
