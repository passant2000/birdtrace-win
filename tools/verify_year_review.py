# -*- coding: utf-8 -*-
"""年度回顾页验证: 屏幕仪表盘(与 A4 年鉴页并列)—— 统计卡数值、今年新种
列表、十八图网格、逐月双柱自绘(深浅主题)、省份数口径核对、年份切换、
导航注册。不跑模型, 约 20 秒。
输出: 断言结果 + data/ui_shots/year_review_{light,dark}.png 供目检。

2026-12-14 四整屏Tab改版同步: 统计卡 4→5 张(照片/鸟种/今年新种/鸟点/
拍摄天数), 新种列表改为分页卡片网格(_new_rows=全量卡片, 顺序不变),
十八图挪进第4个Tab —— 断言只随行为有意变化处调整(先 set_tab 再读对应
Tab 的控件); 分页/翻页/整屏不裁的专项验证在 verify_year_review_tabs.py。
另: 真实 Windows 平台跑(截图/绘制不再用 offscreen)。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_year_review.py
"""
from __future__ import annotations

import os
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


def _make_jpg(path: Path, base, accent):
    """PIL 造一张真实 JPEG(底色+椭圆色块), 内容互不相同保证哈希唯一。"""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (960, 720), base)
    d = ImageDraw.Draw(img)
    d.ellipse([280, 200, 680, 520], fill=accent)
    d.rectangle([0, 620, 960, 720], fill=(accent[2], base[1], base[0]))
    img.save(path, "JPEG", quality=88)


def _code_of(lib, kw: str, used: set) -> str:
    """按英文名关键词取鸟种 code, 取不到就回退任意未用过的种(不失败)。"""
    row = lib.conn.execute(
        "SELECT code FROM species WHERE en LIKE ? LIMIT 1", (kw,)).fetchone()
    if row and row["code"] not in used:
        return row["code"]
    for r in lib.conn.execute(
            "SELECT code FROM species ORDER BY code").fetchall():
        if r["code"] not in used:
            return r["code"]
    raise RuntimeError("species pool exhausted")


def _build_lib(D: Path):
    """临时库: 两个年份(2025/2024) × 两个省级地区(CN-SH/CN-BJ) × 多月份。
    2025 含 6 个今年首见新种 + 3 个去年回归种; 全部照片带美学分(十八图)。"""
    from app.db import Library
    import app.media as media
    lib = Library(D)
    lib.fill_species()
    codes = []
    for kw in ("%kingfisher%", "%mallard%", "%gray heron%", "%blue tit%",
               "%sparrow%", "%hoopoe%", "%long-eared owl%", "%gull%",
               "%egret%"):
        codes.append(_code_of(lib, kw, set(codes)))
    check(len(set(codes)) == len(codes) and all(codes),
          f"夹具鸟种 9 个互不相同: {codes}")
    batches = {}
    for tag, rid in (("sh", "CN-SH"), ("bj", "CN-BJ")):
        cur = lib.conn.execute(
            "INSERT INTO batches(mode,dest,region_id,count) "
            "VALUES('copy',?,?,0)", (str(D / f"src_{tag}"), rid))
        batches[tag] = cur.lastrowid
    # (批次, 鸟种槽, dt_original, 美学分, 底色, 前景色)
    PLAN = [
        ("bj", 0, "2024-09-05 08:10:00", 7.0, (60, 70, 90), (240, 200, 80)),
        ("bj", 1, "2024-10-18 09:30:00", 6.0, (70, 90, 60), (200, 240, 120)),
        ("bj", 2, "2024-10-18 15:05:00", 5.0, (90, 60, 70), (240, 160, 200)),
        ("sh", 0, "2025-01-11 07:50:00", 6.5, (40, 80, 90), (120, 230, 240)),
        ("sh", 1, "2025-02-08 08:20:00", 7.2, (90, 80, 40), (240, 220, 120)),
        ("sh", 2, "2025-03-14 10:00:00", 5.8, (60, 90, 50), (180, 240, 140)),
        ("sh", 3, "2025-03-22 11:30:00", 8.1, (50, 60, 110), (140, 180, 250)),
        ("sh", 4, "2025-04-05 06:40:00", 7.7, (100, 60, 40), (250, 180, 120)),
        ("sh", 5, "2025-04-05 07:15:00", 8.4, (80, 50, 90), (230, 150, 240)),
        ("sh", 6, "2025-05-20 09:00:00", 6.9, (50, 90, 80), (150, 240, 210)),
        ("sh", 7, "2025-06-13 08:45:00", 7.9, (110, 70, 50), (250, 200, 160)),
        ("sh", 0, "2025-06-13 10:30:00", 6.1, (70, 70, 110), (190, 190, 250)),
        ("sh", 8, "2025-08-02 06:20:00", 8.8, (85, 95, 45), (220, 240, 130)),
    ]
    sh_ids = []
    for i, (tag, ci, dt, aest, base, accent) in enumerate(PLAN):
        p = D / f"img{i:02d}.jpg"
        _make_jpg(p, base, accent)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 960, 720, batches[tag])
        lib.add_exif(pid, {"dt_original": dt})
        lib.add_records(pid, [{"species_code": codes[ci], "confidence": 0.9}])
        lib.set_aesthetic(pid, aest)
        if tag == "sh":
            sh_ids.append(pid)
    sp = lib.create_spot("测试鸟点", 31.23, 121.47)
    lib.set_photos_spot(sh_ids, sp)
    lib.conn.commit()
    return lib


def _expect_province_counts(lib, year: str) -> dict:
    """手写对照 SQL(基表, 不经 v_records 视图), Python 侧聚合。"""
    rows = lib.conn.execute(
        "SELECT b.region_id rid, COALESCE(r.confirmed_code, r.species_code) eff "
        "FROM records r JOIN photos p ON p.id=r.photo_id "
        "JOIN batches b ON b.id=p.batch_id "
        "LEFT JOIN exif e ON e.photo_id=p.id "
        "WHERE r.rank=1 AND b.region_id IS NOT NULL "
        "  AND substr(COALESCE(e.dt_original, p.added_at),1,4)=?",
        (year,)).fetchall()
    acc: dict = {}
    for r in rows:
        acc.setdefault(r["rid"], set()).add(r["eff"])
    return {k: len(v) for k, v in acc.items()}


def _bar_nonbg_pixels() -> int:
    """把 _MonthBars 画进 QImage, 统计非底色像素数。"""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QColor, QImage, QPainter
    from app.ui.year_review_page import _MonthBars
    bars = _MonthBars([1, 0, 2, 5, 3, 0, 0, 1, 2, 0, 4, 6],
                      [1, 0, 1, 2, 2, 0, 0, 0, 1, 0, 1, 3])
    bars.resize(460, 234)
    fill = QColor("#102030")
    img = QImage(460, 234, QImage.Format.Format_RGB32)
    img.fill(fill)
    p = QPainter(img)
    bars.render(p, QPoint(0, 0))
    p.end()
    ref = fill.rgb()
    n = 0
    for y in range(img.height()):
        for x in range(img.width()):
            if img.pixel(x, y) != ref:
                n += 1
    return n


def _shot(app, lib, path: Path):
    """按当前主题新建主窗口并切到年度回顾页, 整窗截图(1260×760)。"""
    from app.ui.main_window import MainWindow
    win = MainWindow(lib, PROJ / "assets")
    win.resize(1260, 760)
    win.show()
    win.switch_to("yearreview")
    for _ in range(8):
        app.processEvents()
    pm = win.grab()
    path.parent.mkdir(parents=True, exist_ok=True)
    pm.save(str(path))
    check(not pm.isNull() and path.exists() and path.stat().st_size > 1000,
          f"截图已存 {path.name} ({path.stat().st_size}B)")
    return win




def _settle_before_exit():
    """退出前收尾(照 verify_batch_share 同名函数, 2026-12-13): 批跑时本脚本
    ALL PASS 之后偶发退出码 3221226505 + "QThread: Destroyed while thread is
    still running"——脚本结束时仍有顶层窗口对象未销毁。等全局线程池排空 →
    gc → 事件循环空转约 400ms → 关闭并 deleteLater 顶层窗口 → 再 gc。"""
    import gc
    import time
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication
    QThreadPool.globalInstance().waitForDone(5000)
    gc.collect()
    app = QApplication.instance()
    if app is not None:
        t0 = time.time()
        while time.time() - t0 < 0.4:
            app.processEvents()
            time.sleep(0.02)
        for w in list(app.topLevelWidgets()):
            w.close()
            w.deleteLater()
        app.processEvents()
        gc.collect()


def main():
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt
    app = QApplication(sys.argv)
    app.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    from app import theme, i18n
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    D = PROJ / "data/_year_review_check"
    if D.exists():
        shutil.rmtree(D)
    D.mkdir(parents=True)
    lib = _build_lib(D)
    rep25 = lib.yearly_report("2025")
    sp25 = lib.year_species("2025")
    rep24 = lib.yearly_report("2024")
    sp24 = lib.year_species("2024")

    # ---------- [1] 页面构建 / 标题 / 四张统计卡 ----------
    print("[1] 页面构建与统计卡")
    from app.ui.main_window import MainWindow
    win = MainWindow(lib, PROJ / "assets")
    win.resize(1260, 760)
    win.show()
    win.switch_to("yearreview")
    for _ in range(8):
        app.processEvents()
    page = win.pages["yearreview"]
    check(page is not None and win.stack.currentWidget() is page,
          "年度回顾页注册且可切")
    check(page._year == "2025", f"默认年份=最新一年 ({page._year})")
    check("2025" in page.title.title_label.text(),
          f"标题含年份 ({page.title.title_label.text()})")
    n_spots25 = len(lib.year_geo("2025")["spots"])
    exp_stats = (rep25["photos"], len(sp25), rep25["new"],
                 n_spots25, rep25["days"])
    got_stats = tuple(int(l.text()) for l in page._stat_labels)
    check(len(got_stats) == 5 and got_stats == exp_stats,
          f"五张统计卡={got_stats} 期望={exp_stats}")

    _shot(app, lib, PROJ / "data/ui_shots/year_review_light.png")

    # ---------- [2] 今年新种列表(Tab2, 分页卡片网格) ----------
    print("[2] 今年新种列表")
    page.set_tab(1)
    for _ in range(4):
        app.processEvents()
    exp_rows = [s for s in sp25 if s.get("first_record")]
    check(len(page._new_rows) == len(exp_rows),
          f"新种卡片数={len(page._new_rows)} 期望={len(exp_rows)}")
    ok_rows = all(
        r.code == e["code"]
        and r.first_date == (e.get("first") or "")[:10]
        for r, e in zip(page._new_rows, exp_rows))
    check(ok_rows, "每张卡 code 与首见日期(前10位)一致")

    # ---------- [3] 年度十八图网格(Tab4) ----------
    print("[3] 年度十八图网格")
    page.set_tab(3)
    for _ in range(4):
        app.processEvents()
    n_tiles = len(page._best_grid._tiles) if page._best_grid else 0
    check(n_tiles == len(rep25["best18"]),
          f"格子数={n_tiles} 期望={len(rep25['best18'])}")

    # ---------- [4] _MonthBars 深浅主题自绘 ----------
    print("[4] 逐月双柱自绘(深浅主题)")
    n_light = _bar_nonbg_pixels()
    check(n_light > 0, f"浅色主题绘制非空白 ({n_light} px)")
    theme.apply_theme(app, "dark")
    n_dark = _bar_nonbg_pixels()
    check(n_dark > 0, f"深色主题绘制非空白 ({n_dark} px)")
    win.close()

    # 深色主题截图(新建窗口, 页内样式随主题重建)
    win_d = _shot(app, lib, PROJ / "data/ui_shots/year_review_dark.png")
    win_d.close()

    # ---------- [5] 省份鸟种数口径核对 ----------
    print("[5] year_province_species_counts 口径")
    from app.ui.year_review_page import year_province_species_counts
    for y, rep_y in (("2025", rep25), ("2024", rep24)):
        got = year_province_species_counts(lib, y)
        want = _expect_province_counts(lib, y)
        check(got == want and got, f"{y} 年 {got} == 手写SQL {want}")

    # ---------- [6] 年份切换 ----------
    print("[6] 年份切换")
    # 上面整窗已关, 用独立页面实例验证切换(轻量)
    from app.ui.year_review_page import YearReviewPage
    pg = YearReviewPage(lib, win_d)
    pg.refresh()
    check(pg._year == "2025", f"独立页面默认 2025 ({pg._year})")
    idx24 = pg.year_combo.findData("2024")
    check(idx24 >= 0, "下拉里有 2024")
    pg.year_combo.setCurrentIndex(idx24)
    for _ in range(4):
        app.processEvents()
    check(pg._year == "2024" and "2024" in pg.title.title_label.text(),
          f"标题随年份切换 ({pg.title.title_label.text()})")
    exp_stats24 = (rep24["photos"], len(sp24), rep24["new"], 0,
                   rep24["days"])
    got_stats24 = tuple(int(l.text()) for l in pg._stat_labels)
    check(got_stats24 == exp_stats24,
          f"统计卡切到 2024: {got_stats24} 期望={exp_stats24}")
    pg.set_tab(1)
    for _ in range(4):
        app.processEvents()
    exp_rows24 = [s for s in sp24 if s.get("first_record")]
    ok24 = len(pg._new_rows) == len(exp_rows24) and all(
        r.code == e["code"] and r.first_date == (e.get("first") or "")[:10]
        for r, e in zip(pg._new_rows, exp_rows24))
    check(ok24, f"新种列表切到 2024 ({len(pg._new_rows)} 行)")

    # ---------- [7] 导航注册 ----------
    print("[7] 导航注册")
    from app.ui.main_window import _nav
    items = _nav()
    keys = [k for k, _l, _g in items]
    arch = [k for k, _l, g in items if g == "archive"]
    check(arch == ["life", "collections", "yearreview", "yearbook"],
          f"R9: 档案组默认顺序 life/collections/yearreview/yearbook ({arch})")
    check(win._nav_buttons["yearreview"].toolTip()
          == "这一年的数据与图表：新种、足迹、年度十八图",
          f"R9: 年度回顾导航 tooltip ({win._nav_buttons['yearreview'].toolTip()})")
    check(win._nav_buttons["yearbook"].toolTip()
          == "把这一年的照片排成 A4 年鉴，导出 PDF",
          f"R9: 年度年鉴导航 tooltip ({win._nav_buttons['yearbook'].toolTip()})")
    win.switch_to("life")
    for _ in range(4):
        app.processEvents()
    lp = win.pages["life"]
    check(hasattr(lp, "yearreview_btn")
          and lp.yearreview_btn.text() == "年度回顾 ›"
          and lp.yearreview_btn.isVisibleTo(lp),
          "R9: 生涯页有「年度回顾 ›」入口")
    lp.yearreview_btn.click()
    for _ in range(4):
        app.processEvents()
    check(win.stack.currentWidget() is win.pages["yearreview"],
          "R9: 点「年度回顾 ›」切到年度回顾页")

    # 先收尾再关库: 收尾里 close() 会再走一次主窗口 closeEvent(写窗口几何到库), 库先关会报错
    _settle_before_exit()
    lib.close()
    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
