# -*- coding: utf-8 -*-
"""最小窗口 / 高 DPI / 对话框尺寸 / 数据不变量验证(批次 3, 规格 15.4 / 15.6)。

一、子进程 QT_SCALE_FACTOR=1.0 与 1.5(真实平台, 不设 QT_QPA_PLATFORM):
   主窗口 resize(860, 540), 逐页断言:
     · 页面滚动区 horizontalScrollBar().maximum() == 0(可见滚动区无横向溢出);
     · 页头(PageHeader)高度 ≤ 120 逻辑像素（年鉴页接受 3 行 147px 现状，
       改验功能入口可见可点 + 预览区不被页头遮挡 + 布局协调，P2-6）;
     · 侧栏滚动区 verticalScrollBar() 存在、允许滚动、当前选中项完整可见，
       且首项「首页」不被视口上缘裁成半截（P2-1）;
     · 首页「照片+下一步」主按钮文案完整不省略、带完整 tooltip（P2-1），
       不再有与侧栏/工具重复的「快速开始」胶囊墙;
   另查 R10/V05/B1: 鸟种详情 860×540 档位「特大」无横向滚动条、页签行
   仅在概览页签有筛选/档位、文化空页签头部卡高度与概览一致; 作品集详情
   随宽度重排、860 无横向滚动条。
   对话框集合(查看器、过片、对比、隔离区、记录中心、自动预选、版权、帮助、
   导入小结、批量分享): resize(1024, 600) 后不超出该尺寸, 且对话框内没有
   可见的横向滚动条。导入小结喂 12 行首见鸟种: 高度 ≤ 可用屏幕高 − 80,
   首见列表可滚动; 3 行时不出现竖向滚动条。

二、--invariant(15.6 数据不变量): 用两个同构临时库 A(走界面操作) 与
   S(直接调用数据层接口), 依次执行查看器打星/三态、时间线多选标记/打星、
   工具条桩化路径(改鸟种/移除/隔离区/重新自动评星/重新识别), 每步之后
   比对 SELECT id, rating, pick, auto_rating, auto_reason, pick_note
   FROM photos ORDER BY id 逐行相同; 测试前后 PRAGMA user_version 与
   sqlite_master 表清单相同。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_ui_min_size.py
"""
from __future__ import annotations

import gc
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

PAGES = ["home", "timeline", "species", "map", "life", "collections",
         "yearbook", "yearreview", "review", "import", "tempid",
         "settings", "about"]
PAGE_WAIT = {"map": 650, "yearbook": 1300, "yearreview": 900,
             "collections": 650, "species": 650, "life": 650}
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True
    return bool(cond)


def make_img(path: Path, i: int, color=None):
    from PIL import Image, ImageDraw
    base = color or (70 + (i * 31) % 140, 105, 150)
    im = Image.new("RGB", (320, 240), base)
    d = ImageDraw.Draw(im)
    d.ellipse([25 + (i * 17) % 80, 40, 175 + (i * 17) % 80, 200],
              fill=(235, 200, 115))
    im.save(path, "JPEG")


def seed_lib(root: Path, n_photos: int = 16, n_codes: int | None = None,
             one_batch: bool = True):
    """建一个确定性临时库(照片 id 连续), 返回 (lib, bid, ids, codes)。"""
    from app.db import Library
    from app.media import file_hash
    lib = Library(root)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    codes = [r["code"] for r in lib.conn.execute(
        "SELECT code FROM species ORDER BY code LIMIT ?",
        (n_codes or max(1, n_photos),)).fetchall()]
    ids = []
    for i in range(n_photos):
        p = root / f"p{i}.jpg"
        make_img(p, i)
        pid = lib.add_photo(str(p), file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-{5 + (i % 2):02d}-{10 + i:02d} 08:00:00"))
        lib.add_records(pid, [{"species_code": codes[i % len(codes)],
                               "confidence": 0.9}])
        ids.append(pid)
    lib.conn.commit()
    return lib, bid, ids, codes


def pump(app, ms: int = 300):
    from PySide6.QtCore import QEvent, QEventLoop, QTimer
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()
    for _ in range(3):
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()


def _visible_scroll_overflows(page):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QAbstractScrollArea
    bad = []
    for sa in page.findChildren(QAbstractScrollArea):
        try:
            if not sa.isVisible():
                continue
            if sa.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff:
                continue
            hb = sa.horizontalScrollBar()
            if hb is not None and hb.maximum() > 0:
                bad.append((type(sa).__name__, sa.objectName(), hb.maximum()))
        except RuntimeError:
            continue
    return bad


def _visible_headers(page):
    from app.theme.widgets import PageHeader
    return [h for h in page.findChildren(PageHeader) if h.isVisible()]


def _nav_selected_visible(win):
    cur = next((b for b in win._nav_buttons.values() if b.isChecked()), None)
    if cur is None:
        return False
    vp = win.nav_scroll.viewport()
    top = cur.mapTo(vp, cur.rect().topLeft()).y()
    bot = cur.mapTo(vp, cur.rect().bottomRight()).y()
    return top >= 0 and bot <= vp.height()


def _nav_first_geometry(win):
    """侧栏首项「首页」相对滚动视口的 (top, bottom)。"""
    vp = win.nav_scroll.viewport()
    home = win._nav_buttons.get("home")
    if home is None:
        return None
    top = home.mapTo(vp, home.rect().topLeft()).y()
    bot = home.mapTo(vp, home.rect().bottomRight()).y()
    return top, bot


def _nav_first_not_clipped(win):
    """首项要么完整可见(top>=0)，要么完整滚出(bottom<=0)，绝不露半截。"""
    g = _nav_first_geometry(win)
    if g is None:
        return False
    top, bot = g
    return top >= 0 or bot <= 0


def _rect_in(widget, ancestor):
    """widget 映射到 ancestor 坐标系后的 (x1, y1, x2, y2)。"""
    tl = widget.mapTo(ancestor, widget.rect().topLeft())
    br = widget.mapTo(ancestor, widget.rect().bottomRight())
    return tl.x(), tl.y(), br.x(), br.y()


def _overlap(a, b):
    return (min(a[2], b[2]) > max(a[0], b[0])
            and min(a[3], b[3]) > max(a[1], b[1]))


def _yearbook_checks(win, scale_s):
    """P2-6: 年鉴 860×540 页头接受 3 行(147px)现状，改验真实可用性。"""
    page = win.pages["yearbook"]
    headers = _visible_headers(page)
    hh = [h.height() for h in headers]
    hdr = headers[0] if headers else None
    check(hdr is not None and 0 < hh[0] <= 180,
          f"[{scale_s}] 页 yearbook: 页头存在且为可接受 3 行布局 "
          f"(实际高度 {hh}，目标 ≤120 的机械豁免已移除)")
    scroll = getattr(page, "scroll", None)
    check(scroll is not None and scroll.isVisible()
          and scroll.height() > 0 and scroll.viewport().height() > 0,
          f"[{scale_s}] 页 yearbook: 预览滚动区可见且高度>0 "
          f"(scroll={getattr(scroll, 'height', lambda: -1)()}, "
          f"viewport={scroll.viewport().height() if scroll is not None else -1})")
    if hdr is not None and scroll is not None:
        _hx1, _hy1, _hx2, hbot = _rect_in(hdr, page)
        sx1, stop, sx2, sbot = _rect_in(scroll, page)
        check(stop >= hbot - 1,
              f"[{scale_s}] 页 yearbook: 预览区不被页头遮挡 "
              f"(页头底 {hbot} ≤ 滚动区顶 {stop})")
        check(sx1 >= 0 and stop >= 0 and sx2 <= page.width() + 1
              and sbot <= page.height() + 1,
              f"[{scale_s}] 页 yearbook: 预览区在页面内 "
              f"({sx1},{stop}..{sx2},{sbot} / {page.width()}×{page.height()})")
        check(scroll.height() >= 150,
              f"[{scale_s}] 页 yearbook: 预览区高度 {scroll.height()} ≥ 150 "
              f"(布局协调，不被工具栏挤没)")
    # 5 个下拉 + 导出 PDF 必须可见可点、互不重叠、都在页面内
    names = ("year_combo", "chapter_combo", "theme_combo", "cover_combo",
             "zoom_combo", "pdf_btn")
    controls, bad = [], []
    for n in names:
        w = getattr(page, n, None)
        if w is None or not w.isVisible() or not w.isEnabled() \
                or w.width() <= 0 or w.height() <= 0:
            bad.append(n)
            continue
        r = _rect_in(w, page)
        if r[0] < 0 or r[1] < 0 or r[2] > page.width() \
                or r[3] > page.height():
            bad.append(f"{n}越界{r}")
        controls.append((n, r))
    check(not bad,
          f"[{scale_s}] 页 yearbook: 5 下拉 + 导出 PDF 可见可点且不越界 "
          f"(坏项={bad})")
    ov = []
    for i in range(len(controls)):
        for j in range(i + 1, len(controls)):
            if _overlap(controls[i][1], controls[j][1]):
                ov.append((controls[i][0], controls[j][0]))
    check(not ov,
          f"[{scale_s}] 页 yearbook: 页头各控件互不重叠 (重叠={ov})")
    poster = getattr(page, "poster_btn", None)
    more = getattr(page, "more_btn", None)
    if poster is not None and poster.isVisible():
        r = _rect_in(poster, page)
        ok = (poster.isEnabled() and r[0] >= 0 and r[1] >= 0
              and r[2] <= page.width() and r[3] <= page.height())
        check(ok, f"[{scale_s}] 页 yearbook: 导出长图按钮可见可点 {r}")
    else:
        acts = [a.text() for a in more.menu().actions()] \
            if more is not None and more.menu() is not None else []
        ok = (more is not None and more.isVisible() and more.isEnabled()
              and poster is not None and poster.text() in acts)
        check(ok,
              f"[{scale_s}] 页 yearbook: 窄宽下导出长图收进「更多」可点 "
              f"(more={getattr(more, 'isVisible', lambda: False)()}, "
              f"菜单项={acts})")


def _home_quick_checks(win, scale_s, app):
    """P2-1: 首页聚焦「照片 + 下一步」——有照片时主按钮=打开时间线,
    按钮文案完整不省略、tooltip 完整; 不再有重复的「快速开始」胶囊墙。"""
    from PySide6.QtWidgets import QFrame, QLabel, QPushButton
    from app.i18n import t
    win.switch_to("home")
    pump(app, 500)
    hp = win.pages["home"]
    cards = [w for w in hp.content.findChildren(QFrame)
             if w.property("homeSection") == "next"]
    check(len(cards) == 1,
          f"[{scale_s}] 首页「下一步」卡存在 (实际 {len(cards)})")
    if cards:
        btns = cards[0].findChildren(QPushButton)
        prim = [b for b in btns if b.objectName() == "Primary"]
        check(len(prim) == 1
              and prim[0].text() == t("打开时间线", "Open timeline"),
              f"[{scale_s}] 有照片时主按钮=打开时间线 "
              f"({[b.text() for b in btns]})")
        bad = []
        for b in btns:
            tw = b.fontMetrics().horizontalAdvance(b.text())
            need = tw + (19 if not b.icon().isNull() else 0)  # 图标15 + 间距4
            pad = 52 if b.objectName() == "Primary" else 36  # QSS 左右 padding
            avail = b.width() - pad
            if avail < need or b.toolTip() != b.text():
                bad.append((b.text(), b.width(), tw, avail, need,
                            b.toolTip() == b.text()))
        check(not bad,
              f"[{scale_s}] 下一步按钮不省略 (可用宽≥文本+图标, "
              f"tooltip=全文; 坏项={bad})")
    labels = " ".join(w.text() for w in hp.content.findChildren(QLabel))
    chips = [b for b in hp.content.findChildren(QPushButton)
             if b.objectName() == "Chip" and b.isVisible()]
    check(t("快速开始", "Quick start") not in labels and not chips,
          f"[{scale_s}] P2-1: 已删「快速开始」重复胶囊墙 "
          f"(可见胶囊={len(chips)})")


def _wcag_lum(hex_color):
    h = hex_color.lstrip("#")
    vals = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255.0
        vals.append(c / 12.92 if c <= 0.03928
                    else ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = vals
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _wcag_ratio(a, b):
    la, lb = _wcag_lum(a), _wcag_lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _disabled_contrast_checks():
    """P2-3: 浅/深禁用态按钮文字对比度 WCAG 实算 ≥ 3:1。"""
    from app.theme import theme
    for mode, c in (("light", theme.LIGHT), ("dark", theme.DARK)):
        for fg_key, bg_key in (
                ("DISABLED_TEXT", "FILL"),
                ("DISABLED_TEXT", "CARD"),
                ("DISABLED_TEXT", "BG"),
                ("PRIMARY_DISABLED_TEXT", "PRIMARY_DISABLED")):
            r = _wcag_ratio(c[fg_key], c[bg_key])
            check(r >= 3.0,
                  f"[P2-3 {mode}] {fg_key} {c[fg_key]} vs {bg_key} "
                  f"{c[bg_key]} = {r:.2f}:1 ≥ 3:1")
        qss = theme._build_qss(c, mode)
        need = {
            "QPushButton:disabled": c["DISABLED_TEXT"],
            "QPushButton#Primary:disabled": c["PRIMARY_DISABLED_TEXT"],
            "QToolButton:disabled": c["DISABLED_TEXT"],
            "QMenu::item:disabled": c["DISABLED_TEXT"],
        }
        miss = []
        for sel, color in need.items():
            marker = f"{sel} {{"
            idx = qss.find(marker)
            block = qss[idx:qss.find("}", idx) + 1] if idx >= 0 else ""
            if idx < 0 or color.lower() not in block.lower():
                miss.append(sel)
        check(not miss,
              f"[P2-3 {mode}] 全局 QSS 禁用态使用新令牌 (缺={miss})")


def check_dialog(app, name, dlg, log):
    """resize(1024,600) 后: 不超出该尺寸 + 对话框内无可见横向滚动条。"""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QAbstractScrollArea
    try:
        dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        dlg.show()
        pump(app, 260)
        dlg.setWindowState(Qt.WindowState.WindowNoState)
        dlg.resize(1024, 600)
        pump(app, 360)
        w, h = dlg.width(), dlg.height()
        fg = dlg.frameGeometry()
        bad = []
        for sa in dlg.findChildren(QAbstractScrollArea):
            try:
                if not sa.isVisible():
                    continue
                if sa.horizontalScrollBarPolicy() == \
                        Qt.ScrollBarPolicy.ScrollBarAlwaysOff:
                    continue
                hb = sa.horizontalScrollBar()
                if hb is not None and hb.isVisible() and hb.maximum() > 0:
                    bad.append((type(sa).__name__, sa.objectName(),
                                hb.maximum()))
            except RuntimeError:
                continue
        ok = w <= 1024 and h <= 600 and not bad
        check(ok, f"[对话框 {name}] 1024×600: 实际 {w}×{h} (frame "
                  f"{fg.width()}×{fg.height()}), 横向滚动条:{bad}")
        log.append((name, w, h, fg.width(), fg.height(), bad))
    except Exception as e:
        check(False, f"[对话框 {name}] 打开/尺寸检查异常: {e!r}")
    finally:
        try:
            dlg.close()
        except Exception:
            pass
        pump(app, 150)
        try:
            dlg.deleteLater()
        except Exception:
            pass
        pump(app, 80)


def child_main(scale_s: str) -> int:
    os.environ.pop("QT_QPA_PLATFORM", None)
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QWidget
    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication([sys.argv[0]])
    from app import i18n, theme
    i18n.set_lang("zh")
    theme.apply_theme(app, "light")
    print(f"\n================ 子进程 QT_SCALE_FACTOR={scale_s} "
          f"dpr={app.devicePixelRatio():.2f} ================", flush=True)
    root = Path(tempfile.mkdtemp(prefix="birdtrace-min-"))
    root2 = Path(tempfile.mkdtemp(prefix="birdtrace-min-lifers-"))
    lib = None
    lib2 = None
    try:
        lib, bid, ids, codes = seed_lib(root, 16, 4)
        cid = lib.collection_create("测试作品集")
        lib.collection_set_photos(cid, ids[:6])

        # 地图页 WebEngine stub(避免拉起真实引擎; 与 verify_i18n 同款)
        import app.ui.amap_view as amv
        from PySide6.QtCore import Signal as _S

        class _StubAmap(QWidget):
            spot_clicked = _S(dict)
            center_moved = _S(float, float, float)
            picked_wgs84 = _S(float, float)
            _center_state = (35.0, 105.0, 4.0)

            def __init__(self, lib_, parent=None):
                super().__init__(parent)

            def ensure_keys(self):
                return False

            def set_spots(self, *a, **k):
                pass

            def focus_wgs84(self, *a, **k):
                pass

            def fit_wgs84(self, *a, **k):
                pass

            def set_pick(self, on):
                pass

        real_amap = amv.AmapView
        amv.AmapView = _StubAmap
        try:
            from app.ui.main_window import MainWindow
            win = MainWindow(lib, PROJ / "assets")
            win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            win.show()
            pump(app, 900)
            win.resize(860, 540)
            pump(app, 700)
            check(win.width() == 860 and win.height() == 540,
                  f"[{scale_s}] 主窗口逻辑尺寸 860×540 "
                  f"(实际 {win.width()}×{win.height()})")
            check(win.nav_scroll.verticalScrollBar() is not None
                  and win.nav_scroll.verticalScrollBarPolicy()
                  == Qt.ScrollBarPolicy.ScrollBarAsNeeded,
                  f"[{scale_s}] 侧栏滚动区存在且允许滚动")

            for key in PAGES:
                win.switch_to(key)
                pump(app, PAGE_WAIT.get(key, 450))
                page = win.pages[key]
                bad = _visible_scroll_overflows(page)
                check(not bad,
                      f"[{scale_s}] 页 {key}: 无横向滚动条 max>0 {bad}")
                headers = _visible_headers(page)
                hh = [h.height() for h in headers]
                if key == "yearbook":
                    # P2-6: 接受 860 宽 3 行(147px)现状，改验真实可用性：
                    # 主入口可见可点 + 预览区不被遮挡 + 布局协调
                    _yearbook_checks(win, scale_s)
                else:
                    check(bool(headers) and all(x <= 120 for x in hh),
                          f"[{scale_s}] 页 {key}: 页头高 {hh} ≤ 120 逻辑像素")
                check(_nav_selected_visible(win),
                      f"[{scale_s}] 页 {key}: 侧栏当前选中项完整可见")
                check(_nav_first_not_clipped(win),
                      f"[{scale_s}] 页 {key}: 侧栏首项「首页」不被上缘裁成半截 "
                      f"(几何={_nav_first_geometry(win)})")

            # ---- P2-1: 860×540 @150% 首项裁切复现场景（两行状态条 + 临时识别） ----
            print(f"[{scale_s}] P2-1 侧栏首项裁切场景")
            win.switch_to("home")
            pump(app, 250)
            old_status = win.status_chip.text()
            win.status_chip.setText("库内 123456 张照片\n1234 鸟种 · 已同步")
            pump(app, 250)
            win.switch_to("tempid")
            pump(app, 350)
            vp = win.nav_scroll.viewport()
            home = win._nav_buttons["home"]
            ht = home.mapTo(vp, home.rect().topLeft()).y()
            hb = home.mapTo(vp, home.rect().bottomRight()).y()
            check(ht >= 0 and _nav_selected_visible(win),
                  f"[{scale_s}] 860×540 P2-1: 两行状态条下切「临时识别」，"
                  f"首项顶部 y={ht} ≥ 0（底部 {hb}），选中项完整可见="
                  f"{_nav_selected_visible(win)}")
            # 三行状态条更矮：确实要滚一点时，首项要么完整可见要么整项滚出，
            # 不允许只露下半截；选中项仍完整可见
            win.switch_to("home")
            pump(app, 200)
            win.status_chip.setText(
                "库内 123456 张照片\n1234 鸟种 · 已同步\n导入与识别并行进行")
            pump(app, 250)
            win.switch_to("tempid")
            pump(app, 350)
            g3 = _nav_first_geometry(win)
            check(g3 is not None and _nav_selected_visible(win)
                  and (g3[0] >= 0 or g3[1] <= 0),
                  f"[{scale_s}] 860×540 P2-1: 三行状态条下首项不露半截 "
                  f"(几何={g3})、选中项完整可见="
                  f"{_nav_selected_visible(win)}")
            win.switch_to("home")
            pump(app, 200)
            win.status_chip.setText(old_status)
            pump(app, 250)

            # ---- P2-1: 首页「照片+下一步」主按钮 ----
            print(f"[{scale_s}] P2-1 首页下一步按钮")
            _home_quick_checks(win, scale_s, app)

            # ---- R10 / V05 / B1 鸟种详情专项 ----
            print(f"[{scale_s}] 鸟种详情 R10/V05/B1")
            # R10 最小窗口验收用档位「特大」(320px)
            lib.set_setting("grid_tile", "320")
            win.resize(860, 540)
            pump(app, 300)
            win.switch_to("species")
            pump(app, 500)
            sp = win.pages["species"]
            ov = [x for x in sp.lib.species_overview() if x["n"] > 0]
            check(bool(ov), f"[{scale_s}] 鸟种库有带照片的鸟种")
            code0 = ov[0]["code"]
            sp._open_detail(code0)
            pump(app, 800)
            bad = _visible_scroll_overflows(sp)
            check(not bad and sp.scroll.horizontalScrollBar().maximum() == 0,
                  f"[{scale_s}] 鸟种详情 860×540(档位特大): 无横向滚动条 "
                  f"(max={sp.scroll.horizontalScrollBar().maximum()}, 其它={bad})")
            check(sp._tab_tools is not None and sp._tab_tools.count() > 0,
                  f"[{scale_s}] 概览页签: 筛选/档位控件在位 "
                  f"(count={getattr(sp._tab_tools, 'count', lambda: -1)()})")
            sp._tab_changed(1)
            pump(app, 600)
            check(sp._tab_tools is not None and sp._tab_tools.count() == 0,
                  f"[{scale_s}] 图鉴页签: 页签行右侧无筛选/档位 "
                  f"(count={sp._tab_tools.count()})")
            sp._tab_changed(2)
            pump(app, 600)
            check(sp._tab_tools is not None and sp._tab_tools.count() == 0,
                  f"[{scale_s}] 文化页签: 页签行右侧无筛选/档位 "
                  f"(count={sp._tab_tools.count()})")

            from app.core.culture import get_culture
            cul = get_culture()
            empty_code = None
            for x in ov:
                if not cul.stories_for(x["code"]) and \
                        not cul.display_associations(x["code"]):
                    empty_code = x["code"]
                    break
            if empty_code:
                sp._open_detail(empty_code)
                sp._tab_changed(0)
                pump(app, 700)
                head0 = sp.content_lay.itemAt(0).widget()
                h0 = head0.height() if head0 is not None else -1
                sp._tab_changed(2)
                pump(app, 700)
                head2 = sp.content_lay.itemAt(0).widget()
                h2 = head2.height() if head2 is not None else -1
                check(abs(h0 - h2) <= 2 and h0 > 0,
                      f"[{scale_s}] 文化空页签头部卡高 {h2} ≈ 概览头部卡高 {h0}"
                      f" (不拉高, V05)")
                bad = _visible_scroll_overflows(sp)
                check(not bad,
                      f"[{scale_s}] 文化空页签 860×540 无横向滚动条 {bad}")
            else:
                check(True, f"[{scale_s}] 无文化空页签鸟种可测(跳过 V05)")

            # ---- R10 作品集详情随宽度重排 ----
            print(f"[{scale_s}] 作品集详情 R10")
            win.switch_to("collections")
            pump(app, 600)
            cp = win.pages["collections"]
            cp._open_detail(cid)
            pump(app, 700)
            check(cp.scroll.horizontalScrollBar().maximum() == 0,
                  f"[{scale_s}] 作品集详情 860×540: 无横向滚动条 "
                  f"(max={cp.scroll.horizontalScrollBar().maximum()})")
            from app.theme.widgets import PhotoGridItem

            def grid_cols(page):
                xs = sorted({it.x() for it in page.findChildren(PhotoGridItem)
                             if it.isVisible()})
                return len(xs)

            c860 = grid_cols(cp)
            win.resize(1280, 820)
            pump(app, 900)
            c1280 = grid_cols(cp)
            check(c1280 > c860 and c860 >= 1,
                  f"[{scale_s}] 作品集详情列数随宽度重排: 860 宽 {c860} 列 → "
                  f"1280 宽 {c1280} 列")
            win.resize(860, 540)
            pump(app, 500)

            # ---- 对话框 1024×600 ----
            print(f"[{scale_s}] 对话框 1024×600")
            from app.ui.viewer import PhotoViewer
            from app.ui.cull_dialog import CullDialog
            from app.ui.compare_dialog import CompareDialog
            from app.ui.quarantine_dialog import QuarantineDialog
            from app.ui.birdreport_dialog import BirdReportDialog
            from app.ui.auto_cull_dialog import AutoCullDialog
            from app.ui.copyright_dialog import CopyrightDialog
            from app.ui.help_dialog import HelpDialog
            from app.ui.import_summary import ImportSummaryDialog
            from app.ui.batch_share_dialog import BatchShareDialog

            log = []
            check_dialog(app, "viewer",
                         PhotoViewer(lib, win, ids[0], ids), log)
            check_dialog(app, "cull",
                         CullDialog(lib, win, ids, parent=win, handlers={}),
                         log)
            check_dialog(app, "compare",
                         CompareDialog(lib, win, ids[0], ids=ids[:4]), log)
            check_dialog(app, "quarantine",
                         QuarantineDialog(lib, win, selected=ids[:3]), log)
            check_dialog(app, "birdreport", BirdReportDialog(lib, win), log)
            check_dialog(app, "copyright",
                         CopyrightDialog(lib, win, ids[0]), log)
            check_dialog(app, "help", HelpDialog(lib, win), log)
            check_dialog(app, "batchshare",
                         BatchShareDialog(lib, win, photo_ids=ids[:6]), log)

            # 自动预选(扫描线程: 等它结束再量尺寸)
            ac = AutoCullDialog(lib, win, ids[:4], win)
            try:
                t0 = time.time()
                while time.time() - t0 < 30 and \
                        getattr(ac, "_worker", None) is not None:
                    pump(app, 300)
            except Exception:
                pass
            check_dialog(app, "autocull", ac, log)

            # 导入小结: 12 行首见鸟种(新库, 12 个不同鸟种同一批)
            lib2, bid2, ids2, _c2 = seed_lib(root2, 12, 12)
            win2 = win
            d12 = ImportSummaryDialog(lib2, bid2, new_ids=ids2, win=win2)
            from PySide6.QtGui import QGuiApplication
            avail = QGuiApplication.primaryScreen().availableGeometry().height()
            h12 = d12.height()
            check(len(d12.lifers) == 12,
                  f"[{scale_s}] 导入小结喂 12 行首见鸟种 (lifers={len(d12.lifers)})")
            check(h12 <= avail - 80,
                  f"[{scale_s}] 导入小结 12 行高 {h12} ≤ 可用屏幕高 {avail} − 80 "
                  f"= {avail - 80}")
            sc = getattr(d12, "lifer_scroll", None)
            check(sc is not None and sc.maximumHeight() <= 260,
                  f"[{scale_s}] 首见列表在滚动区且最大高 ≤ 260 "
                  f"(maxH={getattr(sc, 'maximumHeight', lambda: -1)()})")
            if sc is not None:
                d12.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
                d12.show()
                pump(app, 300)
                vsb = sc.verticalScrollBar()
                check(vsb is not None and vsb.maximum() > 0,
                      f"[{scale_s}] 12 行首见列表可滚动 (max={vsb.maximum() if vsb else None})")
                check_dialog(app, "importsummary12", d12, log)
            # 5 行(≤5)首见: 不出现竖向滚动条(规格 V03)
            root3 = Path(tempfile.mkdtemp(prefix="birdtrace-min-l5-"))
            lib3, bid3, ids3, _c3 = seed_lib(root3, 5, 5)
            d3 = ImportSummaryDialog(lib3, bid3, new_ids=ids3, win=win2)
            d3.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            d3.show()
            pump(app, 300)
            sc3 = getattr(d3, "lifer_scroll", None)
            vsb3 = sc3.verticalScrollBar() if sc3 is not None else None
            check(len(d3.lifers) == 5 and vsb3 is not None
                  and vsb3.maximum() == 0,
                  f"[{scale_s}] 5 行首见列表不出现竖向滚动条 "
                  f"(lifers={len(d3.lifers)}, "
                  f"max={vsb3.maximum() if vsb3 else None})")
            d3.close()
            try:
                d3.deleteLater()
            except Exception:
                pass
            pump(app, 150)
            lib3.close()
            shutil.rmtree(root3, ignore_errors=True)

            # 打印对话框实测表
            print(f"  对话框实测(1024×600 目标):")
            for row in log:
                print(f"    {row[0]:<16} {row[1]}×{row[2]} "
                      f"frame {row[3]}×{row[4]} 横滚:{row[5]}")
            win.close()
            pump(app, 150)
        finally:
            amv.AmapView = real_amap
    finally:
        for lb in (lib2, lib):
            try:
                if lb is not None:
                    lb.close()
            except Exception:
                pass
        gc.collect()
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(root2, ignore_errors=True)
    return 1 if FAILED["v"] else 0


# ====================================================================
# 15.6 数据不变量
# ====================================================================
def _rows(lib):
    return [tuple(r) for r in lib.conn.execute(
        "SELECT id, rating, pick, auto_rating, auto_reason, pick_note "
        "FROM photos ORDER BY id").fetchall()]


def _schema(lib):
    uv = lib.conn.execute("PRAGMA user_version").fetchone()[0]
    tables = [r[0] for r in lib.conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "ORDER BY name").fetchall()]
    return uv, tables


def invariant_main() -> int:
    os.environ.pop("QT_QPA_PLATFORM", None)
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QWidget
    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication([sys.argv[0]])
    from app import i18n, theme
    i18n.set_lang("zh")
    theme.apply_theme(app, "light")
    print("\n================ 子进程 数据不变量(15.6) ================",
          flush=True)
    base = Path(tempfile.mkdtemp(prefix="birdtrace-inv-"))
    root_a = base / "a"
    root_s = base / "s"
    root_a.mkdir()
    root_s.mkdir()
    libA = libS = None
    page = pv = None
    try:
        libA, bidA, idsA, codesA = seed_lib(root_a, 10, 3)
        libS, bidS, idsS, codesS = seed_lib(root_s, 10, 3)
        check(idsA == idsS and codesA == codesS,
              "两库夹具同构(id 与鸟种一致)")
        # 给两张预置建议星(夹具状态, 两边一致)
        for lb in (libA, libS):
            lb.conn.execute(
                "UPDATE photos SET auto_rating=2, auto_reason='top_quota' "
                "WHERE id=?", (idsA[0],))
            lb.conn.execute(
                "UPDATE photos SET auto_rating=0, auto_reason='top_quota' "
                "WHERE id=?", (idsA[1],))
            lb.conn.commit()
        check(_rows(libA) == _rows(libS), "初始照片行逐行一致")
        schema_before = _schema(libA)

        from app.core import rating_sync
        import app.ui.last_usable as lu_mod
        import app.ui.timeline.select_bar as sb_mod
        from app.ui.timeline import TimelinePage
        from app.ui.viewer import PhotoViewer
        from app.ui.notify_popup import NotifyPopup
        from PySide6.QtCore import Signal

        class _Win(QWidget):
            worker = None
            pages = {}
            library_changed = Signal()

            def start_recognition(self):
                pass

        def step(name, ui_fn, direct_fn):
            try:
                ui_fn()
            except Exception as e:
                check(False, f"[{name}] 界面操作异常: {e!r}")
                return
            direct_fn()
            same = _rows(libA) == _rows(libS)
            check(same, f"[{name}] 界面操作后 photos 行 == 直接接口期望")
            if not same:
                ra, rs = _rows(libA), _rows(libS)
                diff = [(a, s) for a, s in zip(ra, rs) if a != s]
                print(f"      差异: {diff[:3]}", flush=True)

        # ---- R4 查看器打星/三态 ----
        pv = PhotoViewer(libA, None, idsA[0], list(idsA))
        p1 = idsA[0]
        step("查看器打星 4",
             lambda: pv._rate(4),
             lambda: rating_sync.set_rating(libS, [p1], 4))
        step("查看器保留",
             lambda: pv._pick("keep"),
             lambda: libS.set_pick([p1], "keep", ""))
        step("查看器待定",
             lambda: pv._pick("pending"),
             lambda: libS.set_pick([p1], "pending", ""))
        real_lu = lu_mod.confirm_last_usable
        lu_mod.confirm_last_usable = lambda *a, **k: (True, set())
        try:
            step("查看器拒绝",
                 lambda: pv._pick("reject"),
                 lambda: libS.set_pick_checked(
                     [p1], "reject", confirmed_risks=set(), note=""))
        finally:
            lu_mod.confirm_last_usable = real_lu
        step("查看器清除标记",
             lambda: pv._pick(""),
             lambda: libS.set_pick([p1], "", ""))
        step("查看器清星",
             lambda: pv._rate(0),
             lambda: rating_sync.set_rating(libS, [p1], 0))

        # ---- R6 时间线多选标记/打星 ----
        win = _Win()
        page = TimelinePage(libA, win)
        page.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        page.resize(1200, 800)
        page.show()
        pump(app, 600)
        page.refresh(force=True)
        pump(app, 500)
        page._enter_select()
        page._selected = {idsA[1], idsA[2]}
        page._sync_sel_ui()
        pump(app, 100)
        check(page._select_mode and len(page._selected) == 2,
              "时间线进入多选并选 2 张")
        step("多选标记保留",
             lambda: page._mark_apply("keep"),
             lambda: libS.set_pick([idsA[1], idsA[2]], "keep"))
        step("多选打星 5",
             lambda: page._rate_apply(5),
             lambda: rating_sync.set_rating(libS, [idsA[1], idsA[2]], 5))
        step("多选标记待定",
             lambda: page._mark_apply("pending"),
             lambda: libS.set_pick([idsA[1], idsA[2]], "pending"))
        step("多选清星",
             lambda: page._rate_apply(0),
             lambda: rating_sync.set_rating(libS, [idsA[1], idsA[2]], 0))
        page._cancel_select()
        pump(app, 100)

        # 捕获提示条文案
        toasts = []
        real_show = NotifyPopup.show
        NotifyPopup.show = staticmethod(
            lambda parent, text, **kw: toasts.append(text))
        from PySide6.QtWidgets import QDialog, QMessageBox
        real_q = QMessageBox.question
        QMessageBox.question = staticmethod(
            lambda *a, **k: QMessageBox.Yes)
        try:
            # 改鸟种(桩化选鸟器)
            import app.ui.species_pick as spick_mod

            class _FakePick:
                def __init__(self, *a, **k):
                    self.selected_code = codesA[1]

                def exec(self):
                    return True

            real_pick = spick_mod.SpeciesPickDialog
            spick_mod.SpeciesPickDialog = _FakePick
            try:
                toasts.clear()
                page._selected = {idsA[3], idsA[4]}
                page._sync_sel_ui()
                step("工具条改鸟种(桩)",
                     lambda: page._batch_change_species(),
                     lambda: libS.set_species_batch(
                         [idsA[3], idsA[4]], codesA[1]))
                check(any("（选区已清除）" in x and "已把 2 张改为" in x
                          for x in toasts),
                      f"改鸟种完成提示条带选区已清除 ({toasts[-1:]})")
                check(not page._selected and page._sel_state() == "browse",
                      "改鸟种成功后选区清空")
            finally:
                spick_mod.SpeciesPickDialog = real_pick

            # 移除(确认框桩化)
            toasts.clear()
            real_lu = lu_mod.confirm_last_usable
            lu_mod.confirm_last_usable = lambda *a, **k: (True, set())
            try:
                step("工具条移除 1 张",
                     lambda: page._batch_remove_ids([idsA[5]]),
                     lambda: libS.remove_photos_checked(
                         [idsA[5]], confirmed_risks=set()))
            finally:
                lu_mod.confirm_last_usable = real_lu
            check(any("已从鸟迹移除 1 张" in x and "（选区已清除）" in x
                      for x in toasts),
                  f"移除完成提示条带选区已清除 ({toasts[-1:]})")

            # 隔离区(对话框桩化为移入 1 张, 不真动文件)
            toasts.clear()
            import app.ui.quarantine_dialog as qd_mod

            class _FakeQuar:
                def __init__(self, lib_, win_, selected=None):
                    self.moved = True
                    self.moved_n = len(selected or [])

                def exec(self):
                    return 0

            real_qd = qd_mod.QuarantineDialog
            qd_mod.QuarantineDialog = _FakeQuar
            try:
                page._selected = {idsA[6]}
                page._sync_sel_ui()
                step("工具条隔离区(桩)",
                     lambda: page._open_quarantine(),
                     lambda: None)
            finally:
                qd_mod.QuarantineDialog = real_qd
            check(any("已移入隔离区 1 张，可随时恢复（选区已清除）" in x
                      for x in toasts),
                  f"隔离区完成提示条 ({toasts[-1:]})")
            check(not page._selected and page._sel_state() == "browse",
                  "隔离区移入后选区清空")

            # 重新自动评星(桩化数据层: 只返回计数, 不写库)
            toasts.clear()
            orig_closure = libA.auto_rating_closure
            orig_rerate = libA.rerate_auto_rating
            libA.auto_rating_closure = lambda ids: {
                "photo_ids": list(ids), "species": ["x"], "groups": []}
            libA.rerate_auto_rating = lambda ids, dry_run=False: {
                "closure_total": len(ids), "processed": len(ids),
                "updated": 1, "skipped": 0, "skipped_reasons": {}}
            try:
                page._selected = {idsA[7]}
                page._sync_sel_ui()
                step("工具条重新自动评星(桩)",
                     lambda: page._batch_rerate_auto_rating(),
                     lambda: None)
            finally:
                libA.auto_rating_closure = orig_closure
                libA.rerate_auto_rating = orig_rerate
            check(any("（选区已清除）" in x for x in toasts),
                  f"重新自动评星完成提示条带选区已清除 ({toasts[-1:]})")

            # 重新识别(对话框 exec 桩化; reset_recognition 两边同调)
            toasts.clear()
            real_qexec = QDialog.exec
            QDialog.exec = lambda self: 1
            try:
                page._selected = {idsA[8]}
                page._sync_sel_ui()
                step("工具条重新识别",
                     lambda: page._batch_rerecognize(),
                     lambda: libS.reset_recognition([idsA[8]],
                                                    scope="pending"))
            finally:
                QDialog.exec = real_qexec
            check(any("已把 1 张送入识别（选区已清除）" in x for x in toasts),
                  f"重新识别完成提示条 ({toasts[-1:]})")
            check(not page._selected and page._sel_state() == "browse",
                  "重新识别后选区清空")
        finally:
            NotifyPopup.show = real_show
            QMessageBox.question = real_q

        schema_after = _schema(libA)
        check(schema_after == schema_before,
              f"测试前后 user_version/表清单相同 (user_version="
              f"{schema_after[0]}, {len(schema_after[1])} 表)")
        check(_rows(libA) == _rows(libS), "流程结束后两库照片行仍逐行一致")
        print(f"  最终照片行 {len(_rows(libA))} 行, user_version="
              f"{schema_after[0]}, 表 {len(schema_after[1])} 个", flush=True)
        page.close()
        pump(app, 150)
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(False, f"数据不变量用例异常: {e!r}")
    finally:
        for lb in (libS, libA):
            try:
                if lb is not None:
                    lb.close()
            except Exception:
                pass
        gc.collect()
        shutil.rmtree(base, ignore_errors=True)
    return 1 if FAILED["v"] else 0


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] == "--child":
        return child_main(args[1])
    if args and args[0] == "--invariant":
        return invariant_main()
    print("\n================ P2-3 禁用态对比度(WCAG 实算) ================",
          flush=True)
    _disabled_contrast_checks()
    os.environ.pop("QT_QPA_PLATFORM", None)
    env = os.environ.copy()
    env.pop("QT_QPA_PLATFORM", None)
    bad = []
    for scale in ("1.0", "1.5"):
        e2 = env.copy()
        e2["QT_SCALE_FACTOR"] = scale
        r = subprocess.run(
            [sys.executable, "-X", "utf8", str(Path(__file__).resolve()),
             "--child", scale], cwd=str(PROJ), env=e2)
        if r.returncode != 0:
            bad.append(f"scale={scale}(rc={r.returncode})")
    r = subprocess.run(
        [sys.executable, "-X", "utf8", str(Path(__file__).resolve()),
         "--invariant"], cwd=str(PROJ), env=env)
    if r.returncode != 0:
        bad.append(f"invariant(rc={r.returncode})")
    if bad:
        print(f"\nUI_MIN_SIZE FAILED: {bad}")
        return 1
    print("\nALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
