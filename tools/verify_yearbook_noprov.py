# -*- coding: utf-8 -*-
"""P1-3(=A-6) 年鉴「年度足迹」无省市数据地图降级验证。

规格: docs/UI_DESIGN_DIRECTION_REVIEW_V1.md §10.4。
夹具: 6 种 / 1 个带坐标鸟点(极小库, 复用 verify_yearbook_v2.build_fixture),
同一库依次切换批次地区态:
  · CN-BJ            有省市数据 → 地图照常(省轮廓/填色图例/标注/鸟点)
  · region_id NULL   无省市数据 → 不画省轮廓, 说明「照片没有省市信息」,
                     鸟点与统计仍显示; 浅色/深色/英文三套渲染都检查
  · region_id CN     国家级、无省映射(WS-12 同款夹具) → 同上, 且省份
                     排行「中国」仍显示
  · NULL + 无鸟点    全空态 → 说明仍在, 原有引导文案保留, 不画地图/鸟点
跑完即删夹具。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_yearbook_noprov.py
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from verify_yearbook_v2 import (  # noqa: E402
    YEAR, build_fixture, capture_text, paint_probe,
)

FIX = PROJ / "data/_accept/_yb_noprov"
FAILED = {"v": False}
# 无数据省旧的 pal.card 填充在浅色下=#FFFFFF; 取几个远离说明文字/鸟点的
# 省中心, 新实现应只剩地图底色(不再有白色省轮廓)。
PROV_CENTERS = ("新疆维吾尔自治区", "西藏自治区", "黑龙江省", "广东省",
                "青海省")


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def _px(img, x, y):
    c = img.pixelColor(int(x), int(y))
    return (c.red(), c.green(), c.blue())


def _map_white_ratio(img, box, k):
    """地图框内近白像素(>=250,250,250)占比 —— 旧版白色省轮廓占一大片。"""
    x0, x1 = int(box.left() * k), int(box.right() * k)
    y0, y1 = int(box.top() * k), int(box.bottom() * k)
    tot = white = 0
    for yy in range(y0, y1, 2):
        for xx in range(x0, x1, 2):
            r, g, b = _px(img, xx, yy)
            tot += 1
            if r >= 250 and g >= 250 and b >= 250:
                white += 1
    return white / max(1, tot)


def _prov_center_px(doc, name, k):
    box, ox, oy, scale = doc._map_geom()
    from app.core import yearbook as YB
    path = dict(YB.province_paths())[name]
    c = path.boundingRect().center()
    return (ox + c.x() * scale) * k, (oy + c.y() * scale) * k


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv)
    app.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    if FIX.exists():
        shutil.rmtree(FIX)
    fx = build_fixture(FIX, regions=[("CN-BJ", 6)],
                       spots={"CN-BJ": ("测试鸟点", 39.9, 116.4)},
                       species_n=6, cluster=False, special=False)
    lib = fx["lib"]
    from app.core import yearbook as YB
    try:
        # ---------- [0] 有省市数据: 地图照常 ----------
        print("[0] 有省市数据(CN-BJ): 地图照常显示")
        doc0 = YB.build_doc(lib, YEAR, YB.LIGHT, "full", max_px=384)
        check(len(doc0.geo.get("provinces") or []) == 1
              and len(doc0.geo.get("spots") or []) == 1,
              f"provinces=1 / spots=1 ({doc0.geo})")
        spy0 = paint_probe(doc0, 3, 2.0)
        check(len(spy0.paths) == len(YB.province_paths()) > 0,
              f"省轮廓照常绘制 ({len(spy0.paths)} 个 drawPath)")
        check(len(spy0.ellipses) == 1, "鸟点照常绘制")
        labs0 = doc0.map_labels()
        check(len(labs0) > 0 and len(spy0.rounds) >= len(labs0),
              f"省标注照常绘制 (方案 {len(labs0)} 条)")
        t0, _img0 = capture_text(doc0, 3, 2.0)
        b0 = "\n".join(t0)
        check("省份填色 · 鸟种数" in b0, "省填色图例仍在")
        check("照片没有省市信息" not in b0, "有省市数据时不显示无省市说明")
        check(any("北京" in s for s in t0) and
              any(re.search(r"\d+ 种 · [\d,]+ 张", s) for s in t0),
              "省份标注/排行照常")

        # ---------- [1] 无省市数据(NULL): 不画省轮廓, 显示说明 ----------
        print("[1] 无省市数据(region_id=NULL): 地图降级")
        lib.conn.execute("UPDATE batches SET region_id=NULL")
        lib.conn.commit()
        geo1 = lib.year_geo(YEAR)
        check(geo1["provinces"] == [] and len(geo1["spots"]) == 1,
              f"provinces 为空且 spots=1 ({geo1})")
        doc1 = YB.build_doc(lib, YEAR, YB.LIGHT, "full", max_px=384)
        check(doc1.geo.get("provinces") == [], "文档 geo.provinces 为空")
        check(doc1.map_labels() == [], "无省份标注方案")
        spy1 = paint_probe(doc1, 3, 2.0)
        check(spy1.paths == [], f"无任何省轮廓绘制 (drawPath={len(spy1.paths)})")
        check(len(spy1.ellipses) == 1, "鸟点仍绘制 (drawEllipse=1)")
        check(len(spy1.rounds) == 1,          # 仅地图底色圆角框
              f"无残留省标注框 (roundRect={len(spy1.rounds)})")
        check(len(spy1.lines) <= 1,           # 仅统计行上方分隔线
              f"无残留省标注引线 (drawLine={len(spy1.lines)})")
        t1, img1 = capture_text(doc1, 3, 2.0)
        b1 = "\n".join(t1)
        check("照片没有省市信息" in b1, "显示说明「照片没有省市信息」")
        check("省份填色 · 鸟种数" not in b1, "省填色图例隐藏")
        check("● 鸟点 · 大小 = 拍摄张数" in b1, "鸟点图例保留")
        check(any("最多产的鸟点" in s for s in t1)
              and any("测试鸟点" in s for s in t1),
              "统计行/最多产鸟点保留")
        check(not any(re.search(r"\d+ 种 · [\d,]+ 张", s) for s in t1),
              "无省份排行行(provinces 为空)")
        box1, *_ = doc1._map_geom()
        ratio_l = _map_white_ratio(img1, box1, 2.0)
        check(ratio_l < 0.02,
              f"浅色地图框内无白色省轮廓 (近白像素占比 {ratio_l:.4f})")
        bg_l = (0xED, 0xF2, 0xF5)          # LIGHT.map_bg
        px_l = [_px(img1, *_prov_center_px(doc1, nm, 2.0))
                for nm in PROV_CENTERS]
        check(all(p == bg_l for p in px_l),
              f"抽查省中心=地图底色非白色 ({px_l})")
        from app.ui.yearbook_pdf import write_pdf
        out_pdf = FIX / "noprov.pdf"
        d_pdf = write_pdf(lib, YEAR, str(out_pdf), YB.LIGHT, "full")
        check(out_pdf.exists() and out_pdf.stat().st_size > 5_000
              and d_pdf.page_count == doc1.page_count,
              f"浅色 PDF 导出成功 ({out_pdf.stat().st_size}B, "
              f"{d_pdf.page_count} 页)")

        # ---------- [1b] 深色主题同夹具: 无残留浅色白块 ----------
        print("[1b] 深色主题同夹具: 无残留浅色白块")
        doc1d = YB.build_doc(lib, YEAR, YB.DARK, "full", max_px=384)
        spy1d = paint_probe(doc1d, 3, 2.0)
        check(spy1d.paths == [] and len(spy1d.ellipses) == 1,
              "深色: 不画省轮廓、鸟点仍绘制")
        t1d, img1d = capture_text(doc1d, 3, 2.0)
        check("照片没有省市信息" in "\n".join(t1d),
              "深色: 显示说明「照片没有省市信息」")
        ratio_d = _map_white_ratio(img1d, box1, 2.0)
        check(ratio_d < 0.02,
              f"深色: 地图框内无白色块 (近白像素占比 {ratio_d:.4f})")
        bg_d = (0x20, 0x2C, 0x36)          # DARK.map_bg
        px_d = [_px(img1d, *_prov_center_px(doc1d, nm, 2.0))
                for nm in PROV_CENTERS]
        check(all(p == bg_d for p in px_d),
              f"深色: 抽查省中心=地图底色 ({px_d})")

        # ---------- [1c] 英文文案成对 ----------
        print("[1c] 英文文案成对")
        i18n.set_lang("en")
        try:
            doc1e = YB.build_doc(lib, YEAR, YB.LIGHT, "full", max_px=384)
            t1e, _img1e = capture_text(doc1e, 3, 1.6)
            b1e = "\n".join(t1e)
            check("No province info in photos" in b1e,
                  "EN: No province info in photos")
            check("照片没有省市信息" not in b1e,
                  "EN: 不残留中文说明")
        finally:
            i18n.set_lang("zh")

        # ---------- [2] 国家级 region(CN, 无省映射): 降级且排行保留 ----------
        print("[2] 国家级 region(CN, 无省映射, WS-12 同款): 降级且排行保留")
        lib.conn.execute("UPDATE batches SET region_id='CN'")
        lib.conn.commit()
        geo2 = lib.year_geo(YEAR)
        check(len(geo2["provinces"]) == 1
              and geo2["provinces"][0]["rid"] == "CN",
              f"provinces 为国家级 CN ({geo2['provinces']})")
        doc2 = YB.build_doc(lib, YEAR, YB.LIGHT, "full", max_px=384)
        spy2 = paint_probe(doc2, 3, 2.0)
        check(spy2.paths == [], "无省映射: 不画空白省轮廓")
        check(len(spy2.ellipses) == 1, "无省映射: 鸟点仍绘制")
        t2, _img2 = capture_text(doc2, 3, 2.0)
        b2 = "\n".join(t2)
        check("照片没有省市信息" in b2, "无省映射: 显示说明")
        check("省份填色 · 鸟种数" not in b2, "无省映射: 不显示填色图例")
        check(any("中国" in s for s in t2)
              and any(re.search(r"\d+ 种 · [\d,]+ 张", s) for s in t2),
              "无省映射: 省份排行「中国」仍显示")
        check(any("最多产的鸟点" in s for s in t2),
              "无省映射: 鸟点统计仍显示")

        # ---------- [3] 全空态(无省市、无鸟点) ----------
        print("[3] 全空态(无省市、无鸟点)")
        lib.conn.execute("UPDATE batches SET region_id=NULL")
        lib.conn.execute("UPDATE photos SET spot_id=NULL")
        lib.conn.commit()
        doc3 = YB.build_doc(lib, YEAR, YB.LIGHT, "full", max_px=384)
        spy3 = paint_probe(doc3, 3, 2.0)
        check(spy3.paths == [] and spy3.ellipses == [],
              "空态: 不画地图也不画鸟点")
        t3, _img3 = capture_text(doc3, 3, 2.0)
        b3 = "\n".join(t3)
        check("照片没有省市信息" in b3, "空态: 显示说明")
        check(any("还没有带地区/坐标" in s for s in t3),
              "空态: 原有引导文案保留")
    finally:
        try:
            lib.close()
        except Exception:
            pass
        shutil.rmtree(FIX, ignore_errors=True)
        print("夹具已清理:", FIX, "存在=", FIX.exists())

    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
