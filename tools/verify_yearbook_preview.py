# -*- coding: utf-8 -*-
"""年鉴预览高清取图验证: 预览 loader 绝不解码原图(降级显示+后台补图)、
cap 分档、DPR 缩放缓存、今年新种页页序、PDF 路径不变、页面级串测。
不跑模型, 约 10 秒。
输出: 断言结果 + data/ui_shots/yearbook_ns_n*.png 供目检。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_yearbook_preview.py
"""
from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def _make_jpg(path: Path, w=2400, h=1600):
    """PIL 造一张带明显纹理的真实 JPEG(纯色块测不出缩放清晰度)。"""
    import random

    from PIL import Image, ImageDraw
    rnd = random.Random(42)
    im = Image.new("RGB", (w, h), (200, 210, 200))
    d = ImageDraw.Draw(im)
    for _ in range(4000):
        x, y = rnd.randrange(w), rnd.randrange(h)
        r = rnd.randrange(4, 60)
        d.ellipse((x - r, y - r, x + r, y + r),
                  fill=(rnd.randrange(256), rnd.randrange(256),
                        rnd.randrange(256)))
    im.save(path, "JPEG", quality=90)


def _render(doc, index, k=2.0):
    from PySide6.QtGui import QColor, QImage, QPainter
    from app.core import yearbook as YB
    img = QImage(int(YB.PAGE_W * k), int(YB.PAGE_H * k),
                 QImage.Format_RGB32)
    img.fill(QColor("#FFFFFF"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    doc.draw(p, index, k)
    p.end()
    return img


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
    from PySide6.QtCore import QThreadPool
    from PySide6.QtGui import QColor, QImage, QPainter
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    import app.media as media
    from app.core import yearbook as YB

    D = PROJ / "data/_yearbook_preview_check"
    if D.exists():
        shutil.rmtree(D)
    D.mkdir(parents=True)
    from app.db import Library
    lib = Library(D)
    lib.fill_species()

    def code_of(kw):
        r = lib.conn.execute(
            "SELECT code FROM species WHERE en LIKE ? LIMIT 1",
            (kw,)).fetchone()
        return r["code"] if r else ""

    # 2024: 翠鸟(该年首录) / 2025: 绿头鸭+苍鹭(该年新种) /
    # 2026: 翠鸟复拍(全是老鸟种 → 无新种页)
    plan = [("2024", "%kingfisher%"), ("2025-03", "%mallard%"),
            ("2025-08", "%gray heron%"), ("2026-05", "%kingfisher%")]
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('CN-AH')")
    bid = lib.conn.execute(
        "SELECT id FROM batches LIMIT 1").fetchone()["id"]
    made = []                               # (pid, hash, path)
    for i, (dt, kw) in enumerate(plan):
        p = D / f"b{i}.jpg"
        _make_jpg(p)
        h = media.file_hash(p)
        pid = lib.add_photo(str(p), h, p.stat().st_size, p.stat().st_mtime,
                            2400, 1600, bid)
        lib.add_exif(pid, {"dt_original": f"{dt}-10 08:00:00"})
        lib.add_records(pid, [{"species_code": code_of(kw),
                               "confidence": 0.9, "rank": 1}])
        lib.set_aesthetic(pid, 7.0 + i)
        made.append((pid, h, str(p)))
    lib.conn.commit()
    code_mall, code_heron = code_of("%mallard%"), code_of("%gray heron%")
    orig_ensure = media.ensure_thumbnail

    # ---------- [1] 预览 loader: 绝不解码原图 + 降级 + forget 重取 ----------
    print("[1] 预览 loader")
    calls = {"ensure": 0}

    def counting_ensure(*a, **k):
        calls["ensure"] += 1
        return orig_ensure(*a, **k)

    media.ensure_thumbnail = counting_ensure
    missed = {"n": 0}

    def on_missing(h, path, px):
        missed["n"] += 1

    h_mall, path_mall = made[1][1], made[1][2]
    orig_ensure(lib.root, path_mall, h_mall, 336)   # 预置一张小图作降级源
    doc = YB.build_doc(lib, "2025", YB.LIGHT, "full", on_missing=on_missing)
    loader = doc.photo
    check(getattr(loader, "cap", "x") is None, "预览 loader 初始 cap=None")
    pm = loader(h_mall, path_mall, 1024)
    check(calls["ensure"] == 0,
          f"预览取图绝不调 ensure_thumbnail (calls={calls['ensure']})")
    check(pm is not None and not pm.isNull()
          and 0 < max(pm.width(), pm.height()) < 1024,
          f"返回降级 pixmap(最长边<1024) "
          f"({max(pm.width(), pm.height()) if pm else None})")
    loader(h_mall, path_mall, 1024)
    check(missed["n"] == 1 and calls["ensure"] == 0,
          f"同 (h, px) 再取不重复回调 (missed={missed['n']})")
    orig_ensure(lib.root, path_mall, h_mall, 1024)  # 模拟后台补图真正完成
    loader.forget(h_mall, 1024)
    pm = loader(h_mall, path_mall, 1024)
    check(calls["ensure"] == 0 and missed["n"] == 1
          and pm is not None and max(pm.width(), pm.height()) >= 1000,
          f"补图+forget 后取到高清(最长边≥1000, 请求 1024) "
          f"({max(pm.width(), pm.height()) if pm else None})")
    media.ensure_thumbnail = orig_ensure

    # ---------- [2] preview_cap_px 分档 ----------
    print("[2] preview_cap_px")
    from app.ui.yearbook_page import preview_cap_px
    check(preview_cap_px(800) == 1024 and preview_cap_px(1024) == 1024,
          "need≤1024 → 1024")
    check(preview_cap_px(1300) == 1536 and preview_cap_px(1536) == 1536,
          "need≤1536 → 1536")
    check(preview_cap_px(2000) == 2048 and preview_cap_px(9999) == 2048,
          "need>1536 → 2048")

    # ---------- [3] DPR: 缩放到设备像素并带 DPR 标记 ----------
    print("[3] DPR 缩放缓存")
    orig_ensure(lib.root, made[1][2], made[1][1], 1024)   # 2025 两张真图
    orig_ensure(lib.root, made[2][2], made[2][1], 1024)
    doc25 = YB.build_doc(lib, "2025", YB.LIGHT, "full", on_missing=on_missing)
    k = 2.0
    img = QImage(int(YB.PAGE_W * k * 2), int(YB.PAGE_H * k * 2),
                 QImage.Format_RGB32)
    img.setDevicePixelRatio(2.0)
    p = QPainter(img)
    doc25.draw(p, 0, k)                     # 封面: 走 Pg.photo 缩放缓存
    p.end()
    check(any(pm.devicePixelRatio() == 2.0
              for pm in doc25._scaled.values()),
          "DPR=2 绘制后 _scaled 存在 devicePixelRatio=2.0 的缩放结果")

    # ---------- [4] 今年新种页 ----------
    print("[4] 今年新种页")
    doc24 = YB.build_doc(lib, "2024", YB.LIGHT, "full")
    doc25b = YB.build_doc(lib, "2025", YB.LIGHT, "full")
    doc26 = YB.build_doc(lib, "2026", YB.LIGHT, "full")
    got_codes = [s["code"] for s in doc25b.new_species]
    check(got_codes == [code_mall, code_heron],
          f"2025 新种恰为绿头鸭+苍鹭且按首见日期升序 ({got_codes})")
    check(doc25b.page_count == 2 + 1 + doc25b.sp_pages + 3,
          f"2025 页数=封面+回顾+新种+档案+地图+时间线+十八图 "
          f"({doc25b.page_count})")
    ok = True
    try:
        _render(doc25b, 2, 1.2)             # 第 3 页=今年新种
    except Exception as e:                  # noqa: BLE001
        ok = False
        print("   new species page render failed:", e)
    check(ok, "2025 第 3 页(今年新种)可渲染")
    check(doc24.new_pages == 1
          and doc24.page_count == 2 + 1 + doc24.sp_pages + 3,
          f"2024 有首录种同样有新种页 ({doc24.page_count})")
    check(doc26.new_species == []
          and doc26.page_count == 2 + doc26.sp_pages + 3,
          f"2026 全是老鸟种: 无新种页 ({doc26.page_count})")

    # ---------- [5] PDF 路径不变 ----------
    print("[5] PDF 路径")
    from app.ui.yearbook_pdf import build_doc as pdf_build
    dpdf = pdf_build(lib, "2025")
    check(getattr(dpdf.photo, "cap", "x") is None,
          "PDF loader 不设上限 (cap=None)")
    check(not hasattr(dpdf.photo, "set_cap") or dpdf.photo.cap is None,
          "PDF 仍为按需生成大图的旧行为")

    # ---------- [6] 页面级: refresh + 后台补图 → 高清 ----------
    print("[6] 页面级预览")
    from app.ui.yearbook_page import YearbookPage
    page = YearbookPage(lib, None)
    page.refresh()
    check(page._doc is not None, "refresh 后文档已建")
    check(page._doc.photo.cap in (1024, 1536, 2048),
          f"预览取图上限按窗口分档 ({page._doc.photo.cap})")
    hero = page._doc.rep["best18"][0]
    page._doc.photo(hero["hash"], hero["path"], 1700)   # 触发缺图回调
    QThreadPool.globalInstance().waitForDone(20000)
    for _ in range(5):
        app.processEvents()
    got = page._doc.photo(hero["hash"], hero["path"], 1700)
    check(got is not None and max(got.width(), got.height()) >= 1024,
          f"后台补图完成后封面取到高清(最长边≥1024) "
          f"({max(got.width(), got.height()) if got else None})")

    # ---------- [7] 新种页分档版式 ----------
    print("[7] 新种页分档版式")

    def fake_new_doc(n):
        sp = [{"cn": f"测试新种{i + 1}", "en": f"Species {i + 1}",
               "first": f"2025-{(i % 12) + 1:02d}-{(i % 27) + 1:02d} 08:00",
               "n": 1, "hash": "", "path": None, "first_record": True}
              for i in range(n)]
        return YB.YearbookDoc({"best18": [], "monthly": [0] * 12}, sp,
                              {"provinces": [], "spots": []}, [], "2025")

    docs = [fake_new_doc(n) for n in (1, 4, 10, 25, 40, 121)]
    check([d.new_pages for d in docs] == [1, 1, 1, 1, 1, 2],
          f"n=1/4/10/25/40/121 → 新种页数 1/1/1/1/1/2 "
          f"({[d.new_pages for d in docs]})")
    ok = True
    for d in docs:
        for i in range(d.page_count):
            try:
                _render(d, i, 1.2)
            except Exception as e:      # noqa: BLE001
                ok = False
                print("   render failed (n pages", d.page_count, "):", e)
    check(ok, "六个分档文档全部页面可渲染")
    DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
    orig_text = YB.Pg.text
    counted = {"n": 0}

    def counting_text(self, rect, s, h_mm, color, *a, **k):
        if DATE.search(s):              # 首见日期串=纯文字清单的每一条
            counted["n"] += 1
        return orig_text(self, rect, s, h_mm, color, *a, **k)

    YB.Pg.text = counting_text
    try:
        counted["n"] = 0
        _render(docs[5], 2, 1.2)        # n=121 第 1 页新种(文档第 3 页)
        check(counted["n"] == 120, f"121 种第 1 页恰好画 120 条 "
                                   f"({counted['n']})")
        counted["n"] = 0
        _render(docs[5], 3, 1.2)        # 第 2 页新种(续页)
        check(counted["n"] == 1, f"121 种第 2 页恰好画 1 条 ({counted['n']})")
    finally:
        YB.Pg.text = orig_text

    # ---------- [8] 分档版式离屏截图 ----------
    print("[8] 分档版式截图")
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap
    shots = PROJ / "data/ui_shots"
    shots.mkdir(parents=True, exist_ok=True)

    def direct_photo(h, path, px):
        if not path:
            return None
        pm = QPixmap(str(path))
        if pm.isNull():
            return None
        return pm.scaled(px, px, Qt.KeepAspectRatio,
                         Qt.SmoothTransformation)

    imgs = sorted((PROJ / "data/test_images").glob("*.jpg"))

    def photo_doc(n):
        d = fake_new_doc(n)
        for i, s in enumerate(d.new_species):
            s["hash"], s["path"] = "shot", str(imgs[i % len(imgs)])
        d.photo = direct_photo
        return d

    k = 900 / YB.PAGE_W                 # 页宽 900px
    for n in (1, 4, 10, 25, 40):
        img = QImage(int(YB.PAGE_W * k), int(YB.PAGE_H * k),
                     QImage.Format_RGB32)
        img.fill(QColor("#FFFFFF"))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        photo_doc(n).draw(p, 2, k)      # 第 3 页=今年新种
        p.end()
        out = shots / f"yearbook_ns_n{n}.png"
        img.save(str(out))
        check(out.exists() and out.stat().st_size > 5000,
              f"n={n} 截图 {out.relative_to(PROJ).as_posix()} "
              f"({out.stat().st_size}B)")

    lib.conn.close()
    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
