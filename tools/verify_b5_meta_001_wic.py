# -*- coding: utf-8 -*-
"""BT-META-001 Windows 文件分级实测补证（WIC System.SimpleRating 对照）。

构造 XMP Rating=0/-1/乱码/缺失与 EXIF=5 冲突的合成 JPEG，比较
BirdTrace read_rating 与 Windows WIC 读取的 System.SimpleRating 是否一致。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_b5_meta_001_wic.py [base_dir]
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
FAILED = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        FAILED.append(msg)


def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(
        tempfile.mkdtemp(prefix="bt_b5_wic_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True)

    def load_tool(name, rel):
        spec = importlib.util.spec_from_file_location(name, PROJ / rel)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    vfr = load_tool("vfr_wic", "tools/verify_file_rating.py")
    vrw = load_tool("vrw_wic", "tools/verify_rating_writeback.py")
    from app.exif import read_rating, read_exif
    NS = 'xmlns:xmp="http://ns.adobe.com/xap/1.0/"'

    def make(name, inner, exif_rating):
        p = base / name
        kw = dict(exif_rating=exif_rating, xmp_last=True,
                  with_exif_block=True)
        if inner is not None:
            kw["xmp"] = vfr.packet(
                f'<rdf:Description rdf:about="" {NS}>{inner}'
                f"</rdf:Description>")
        vfr.make_jpg(p, **kw)
        return p

    cases = [
        ("xmp0_exif5.jpg", "<xmp:Rating>0</xmp:Rating>", 5, 0),
        ("xmpminus1_exif5.jpg", "<xmp:Rating>-1</xmp:Rating>", 5, 0),
        ("xmp_garbage_exif5.jpg", "<xmp:Rating>abc</xmp:Rating>", 5, 0),
        ("xmp_missing_exif5.jpg", None, 5, 5),
        ("xmp5_exif0.jpg", "<xmp:Rating>5</xmp:Rating>", 0, 5),
        ("xmp4_exif3.jpg", "<xmp:Rating>4</xmp:Rating>", 3, 4),
    ]
    for name, inner, exif_rating, want in cases:
        p = make(name, inner, exif_rating)
        bt = read_rating(str(p))
        ex = read_exif(str(p)).get("rating")
        try:
            wic = vrw.wic_read_ratings(p)
            simple = wic.get("System.SimpleRating")
        except Exception as e:
            simple = f"WIC_ERROR: {e}"
        check(bt == want and ex == want,
              f"{name}: BirdTrace read_rating/read_exif = {want} (got {bt}/{ex})")
        check(simple == want,
              f"{name}: Windows WIC SimpleRating = {want} (got {simple})")
    print("B5_META_WIC SUMMARY: %d failed" % len(FAILED))
    print("B5_META_WIC RESULT:", "PASS" if not FAILED else "FAIL")
    if FAILED:
        for f in FAILED:
            print("  - " + f)
    sys.exit(0 if not FAILED else 1)


if __name__ == "__main__":
    main()
