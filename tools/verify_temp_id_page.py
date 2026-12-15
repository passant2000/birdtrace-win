# -*- coding: utf-8 -*-
"""临时识别页验证(主窗口侧栏独立页, 2026-12-15): 批量识别不落库全链路。

覆盖:
  [0] 侧栏: _nav()里tools组恰好[临时识别, 查重取舍]且顺序正确;
      1280×820(100%与150% DPI, 浅/深主题)导航区 verticalScrollBar()==0,
      「首页」到「打开示例库」全部可见(含最底部的「帮助」)
  [1] Ctrl+V粘贴路径 / ←→移动选择 / Delete移除卡片(真实键事件)
  [2] 3张图(含1张无鸟图)→卡片状态正确; 前5名概率条数据=响应top5;
      选中卡片时详情面板内容对应; photos/records 零新增
  [3] 批量6张(横竖混合)→逐张识别; 「识别中」与完成两种状态截图
  [4] 停止: 未开始的队列被清掉, 在途那张结果照常显示
  [5] 查重取舍(dupcull)是动作不是页面: 点击拦截弹对话框, 不切页不写last_page
  [6] 深色主题 / 英文界面(无中文残留) 截图
  [7] 关主窗口后识别子进程不再存活(QProcess态+OS进程表双重确认)

真实窗口(禁offscreen)。截图存 data/_accept/temp_id_shots/。
150% DPI段 QT_SCALE_FACTOR=1.5 必须在QApplication创建前生效,
由 --dpi150 子进程承担(父进程负责拉起与断言退出码)。

用法: .venv/Scripts/python.exe tools/verify_temp_id_page.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

SHOTS = PROJ / "data/_accept/temp_id_shots"
LIB_DIR = PROJ / "data/_accept/tempid_page_lib"
IMG_DIR = PROJ / "data/_accept/tempid_page_imgs"
FAILED = {"v": False}
TERMINAL = ("done", "nobird", "failed")


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def make_fixture_images() -> dict[str, list[Path]]:
    """测试图: 6张真实鸟照(横竖混合) + 纯色无鸟图 + 缩小版(停止测试用)。"""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QTransform
    out: dict[str, list[Path]] = {"batch": [], "plain": [], "small": []}
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    srcs = ["data/demo_src/Alcedo_atthis.jpg",
            "data/demo_src/Anas_platyrhynchos.jpg",
            "data/demo_src/Ardea_cinerea.jpg",
            "data/demo_src/Cyanistes_caeruleus.jpg",
            "data/demo_src/Passer_montanus.jpg",
            "data/demo_src/Upupa_epops.jpg"]
    i = 0
    for k, name in enumerate(srcs):
        p = PROJ / name
        if not p.exists():
            continue
        img = QImage(str(p))
        if img.isNull():
            continue
        i += 1
        if k % 2 == 1:   # 隔一张转竖版(混合方向)
            img = img.transformed(QTransform().rotate(90))
        dst = IMG_DIR / f"bird{i}.jpg"
        img.save(str(dst), "JPG", 92)
        out["batch"].append(dst)
        # 停止测试用小图(内容相同, 缩到400px)
        small = IMG_DIR / f"small{i}.jpg"
        img.scaled(400, 400, Qt.AspectRatioMode.KeepAspectRatio,
                   Qt.TransformationMode.SmoothTransformation
                   ).save(str(small), "JPG", 88)
        out["small"].append(small)
    # 纯色"无鸟"图
    img = QImage(640, 480, QImage.Format_RGB32)
    img.fill(QColor(90, 140, 90))
    plain = IMG_DIR / "plain.png"
    img.save(str(plain))
    out["plain"].append(plain)
    return out


def compose_canvas(srcs, out_path, w: int, h: int):
    """多张源图等分横排拼一张画布(等比缩进半格内, 拼接缝留底色)。
    T4大图/双框验证用(2400×1600大图与1800×600双鸟拼图)。"""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    n = max(1, len(srcs))
    cw = w // n
    canvas = QImage(w, h, QImage.Format_RGB32)
    canvas.fill(QColor(228, 230, 226))
    p = QPainter(canvas)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    for i, s in enumerate(srcs):
        img = QImage(str(s))
        if img.isNull():
            continue
        sc = img.scaled(cw, h, Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)
        p.drawImage(QRect(i * cw + (cw - sc.width()) // 2,
                          (h - sc.height()) // 2, sc.width(), sc.height()), sc)
    p.end()
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    canvas.save(str(out_path), "JPG", 92)
    return out_path


def wait_terminal(app, page, timeout_ms=240000):
    """等所有卡片到达终态(顶层事件循环, 不嵌套)。"""
    from PySide6.QtCore import QEventLoop, QTimer
    loop = QEventLoop()

    def poll():
        if page._items and all(it.state in TERMINAL for it in page._items):
            loop.quit()
    tm = QTimer()
    tm.timeout.connect(poll)
    tm.start(300)
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    tm.stop()


def wait_any_state(app, page, states, timeout_ms=60000):
    from PySide6.QtCore import QEventLoop, QTimer
    loop = QEventLoop()

    def poll():
        if any(it.state in states for it in page._items):
            loop.quit()
    tm = QTimer()
    tm.timeout.connect(poll)
    tm.start(200)
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    tm.stop()


def grab(win, name: str):
    SHOTS.mkdir(parents=True, exist_ok=True)
    win.grab().save(str(SHOTS / name))
    print(f"  [shot] {name}", flush=True)


def nav_fits(win) -> tuple[int, int, int]:
    """(滚动最大值, 导航内容自然高, 可见高)。"""
    host = win.nav_scroll.widget()
    return (win.nav_scroll.verticalScrollBar().maximum(),
            host.sizeHint().height(),
            win.nav_scroll.viewport().height())


def nav_all_visible(win) -> bool:
    """首页到最后一项的按钮全部完整落在导航可视区内(「帮助」没被挡)。"""
    vp = win.nav_scroll.viewport()
    for k, b in win._nav_buttons.items():
        if win._nav_lay.indexOf(b) < 0:
            continue
        top = b.mapTo(vp, b.rect().topLeft()).y()
        bot = b.mapTo(vp, b.rect().bottomRight()).y()
        if top < 0 or bot > vp.height():
            return False
    return True


def main():
    os.environ.pop("QT_QPA_PLATFORM", None)   # 真实窗口, 禁offscreen

    if "--dpi150" in sys.argv:
        segment_dpi150()
        return

    if SHOTS.exists():
        shutil.rmtree(SHOTS)
    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    if IMG_DIR.exists():
        shutil.rmtree(IMG_DIR)

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")
    from app.db import Library
    lib = Library(LIB_DIR)
    lib.fill_species()
    # 用户真实场景: 设置里选了地区(识别引擎给全5个候选)。夹具用云南
    # (regions.json 省级行 id=CN-YN; 实测演示图在 CN-SH 只回3个候选,
    # CN-YN 两张演示图都回满5个), 空库GLOBAL时引擎只回1个候选,
    # 排版验收需要5行(验收单T2)
    lib.set_setting("default_region", "CN-YN")
    from app.ui.main_window import MainWindow
    win = MainWindow(lib, PROJ / "assets")
    win.show()
    for _ in range(4):
        app.processEvents()
    win.resize(1280, 820)
    for _ in range(6):
        app.processEvents()

    print("\n[0] 侧栏: tools组 / 1280×820 不滚动")
    from app.ui.main_window import _nav
    keys = [k for k, _l, _g in _nav()]
    tools = [k for k, _l, g in _nav() if g == "tools"]
    check(tools == ["tempid", "dupcull"],
          f"_nav() tools组恰好[临时识别,查重取舍] ({tools})")
    check(keys.index("tempid") == keys.index("import") + 1
          and keys.index("dupcull") == keys.index("tempid") + 1,
          "tools组位于整理组之后、bottom之前")
    from app.i18n import t
    from app.ui import main_window as mw
    check(mw._nav_group_label("tools") == t("工具", "Tools"),
          f"组标题映射 tools→工具 ({mw._nav_group_label('tools')})")
    check("tempid" in win.pages and "dupcull" not in win.pages,
          "tempid是页面; dupcull不是页面")
    mx, content_h, vis_h = nav_fits(win)
    check(mx == 0, f"1280×820 100%浅色 导航区不滚动 (内容自然高{content_h}"
                   f"/可见高{vis_h}, max={mx})")
    check(nav_all_visible(win), "「首页」到「打开示例库」全部可见")
    win.switch_to("tempid")
    for _ in range(4):
        app.processEvents()
    pg = win.pages["tempid"]
    check(pg.isVisible() and pg.body.currentIndex() == 0,
          "切到临时识别页, 显示空状态大投放框")
    grab(win, "01_empty.png")
    grab(win, "08_main_window_1280x820.png")

    print("\n[1] 粘贴路径 / 方向键 / Delete")
    n_photos0 = lib.photo_count()
    n_rec0 = lib.conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    p1 = str((PROJ / "data/demo_src/Alcedo_atthis.jpg").resolve())
    p2 = str((PROJ / "data/demo_src/Anas_platyrhynchos.jpg").resolve())
    pg.setFocus()
    app.processEvents()
    QGuiApplication.clipboard().setText(p1)
    QTest.keyClick(pg, Qt.Key_V, Qt.ControlModifier)
    for _ in range(3):
        app.processEvents()
    check(len(pg._items) == 1, f"Ctrl+V粘贴路径→1张卡片 ({len(pg._items)})")
    check(pg._items[0].state in ("queued", "decoding", "recognizing")
          or pg._items[0].state in TERMINAL,
          f"卡片入队 (state={pg._items[0].state})")
    pg.add_paths([p2])
    for _ in range(3):
        app.processEvents()
    check(len(pg._items) == 2, "再入队1张(共2张)")
    pg.select(pg._items[0])
    sel0 = pg._sel
    QTest.keyClick(pg, Qt.Key_Right)
    app.processEvents()
    check(pg._sel is pg._items[1], f"→键移动选择 ({pg._sel.path.name})")
    QTest.keyClick(pg, Qt.Key_Left)
    app.processEvents()
    check(pg._sel is pg._items[0], "←键移回")
    QTest.keyClick(pg, Qt.Key_Delete)
    for _ in range(3):
        app.processEvents()
    check(len(pg._items) == 1
          and (pg._sel is None or pg._sel is pg._items[0]),
          f"Delete移除当前卡片 (剩{len(pg._items)}张)")
    wait_terminal(app, pg)
    check(all(it.state in TERMINAL for it in pg._items),
          f"单张识别完成 ({[it.state for it in pg._items]})")
    grab(win, "02_single.png")

    print("\n[2] 3张图(含无鸟图)状态与详情面板")
    birds = [it for it in pg._items if it.state == "done"]
    check(len(birds) == 1 and birds[0].records,
          "鸟图→done且有检测记录")
    card_widget = pg._card_widgets[pg._items.index(birds[0])]
    QTest.mouseClick(card_widget, Qt.MouseButton.LeftButton)
    app.processEvents()
    check(pg._sel is birds[0], "点击卡片→选中")
    check(pg.detail_stack.currentIndex() == 1, "详情面板显示")
    check(pg.f_name.text() == birds[0].path.name,
          f"详情=选中卡的文件名 ({pg.f_name.text()})")
    check(str(birds[0].path) in pg.f_path.toolTip(), "路径可查看(悬停全文)")
    check("识别地区" in pg.f_region.text(), f"识别地区行 ({pg.f_region.text()})")
    rec0 = birds[0].records[0]
    top5 = rec0.get("top5") or []
    vis_rows = [r for r in pg.prob_rows if r.isVisible()]
    check(len(vis_rows) == min(5, len(top5)) and len(vis_rows) > 0,
          f"前5名概率条行数=响应top5 ({len(vis_rows)})")
    check(vis_rows[0].prob == top5[0]["prob"],
          f"首行概率值来自响应 ({vis_rows[0].prob} vs {top5[0]['prob']})")
    # T2验收: 设地区后引擎给全5个候选, 5行都显示, 底部两行按钮不被挤出面板
    check(len(top5) == 5, f"地区先验(CN-YN)下响应top5有5个候选 ({len(top5)})")
    vis5 = sum(1 for r in pg.prob_rows if r.isVisible())
    check(vis5 == 5, f"候选列表5行全部显示 ({vis5})")
    btns_w = pg.b_remove.parentWidget()
    btns_bottom = btns_w.mapTo(pg.detail_panel,
                               btns_w.rect().bottomLeft()).y()
    check(btns_bottom <= pg.detail_panel.height() - 1,
          f"两行操作按钮完整在面板内 (底边{btns_bottom} ≤ "
          f"面板高{pg.detail_panel.height()})")
    grab(win, "09_five_candidates.png")
    # T5验收: 详情面板套了无边框滚动壳——高度足够时无滚动条,
    # 页面最小高不再被面板内容撑爆(≤500, 主窗口仍可缩到860×540)
    sb = pg.detail_scroll.verticalScrollBar()
    check(sb.maximum() == 0,
          f"1280×820下详情面板无滚动条 (max={sb.maximum()})")
    msh = pg.minimumSizeHint().height()
    check(msh <= 500, f"5行候选时页面minimumSizeHint高度≤500 ({msh})")
    n_before = lib.photo_count()
    r_before = lib.conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    imgs = make_fixture_images()
    check(len(imgs["batch"]) >= 4 and imgs["plain"],
          f"夹具图就绪 (batch={len(imgs['batch'])})")
    three = imgs["batch"][2:3] + imgs["batch"][4:5] + imgs["plain"]
    # 2鸟+1无鸟(苍鹭/麻雀竖版在列; bird4=蓝山雀在云南先验外会被
    # 丢弃成无鸟, 不能选它——地区先验会过滤域外物种的记录)
    pg.add_paths(three)
    for _ in range(3):
        app.processEvents()
    check(len(pg._items) == 4, f"加入3张后共4张 ({len(pg._items)})")
    wait_terminal(app, pg)
    states = {it.path.name: it.state for it in pg._items}
    new_states = [states[Path(p).name] for p in three]
    check(new_states.count("done") == 2 and new_states.count("nobird") == 1,
          f"3张卡片状态正确(2鸟+1无鸟) ({new_states})")
    nobird = next(it for it in pg._items if it.state == "nobird")
    check("没有检测到鸟" in nobird.line2(), f"无鸟卡副行 ({nobird.line2()})")
    check(lib.photo_count() == n_before
          and lib.conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
          == r_before, "photos/records 表零新增(临时识别不落库)")

    print("\n[3] 批量6张(横竖混合)")
    six = imgs["batch"][:6] if len(imgs["batch"]) >= 6 else imgs["batch"]
    pg.add_paths(six)
    for _ in range(3):
        app.processEvents()
    check(len(pg._items) == 4 + len(six), f"队尾追加 (共{len(pg._items)}张)")
    wait_any_state(app, pg, ("recognizing", "decoding"))
    doing = [it for it in pg._items
             if it.state in ("recognizing", "decoding", "queued")]
    check(len(doing) > 0, "批量识别中(有在途/排队卡片)")
    grab(win, "03_batch6_recognizing.png")
    wait_terminal(app, pg)
    check(all(it.state in TERMINAL for it in pg._items),
          f"批量全部完成 ({[it.state for it in pg._items]})")
    if pg._sel is not None and pg._sel.records:
        pg.select(pg._sel, 0)
        app.processEvents()
    grab(win, "04_batch6_done.png")

    print("\n[4] 停止: 清掉未开始的队列, 在途照常")
    n0 = len(pg._items)
    pg.add_paths(imgs["small"][:4])
    for _ in range(3):
        app.processEvents()
    check(len(pg._items) == n0 + 4, "追加4张(1在途+3排队)")
    wait_any_state(app, pg, ("recognizing", "decoding"))
    pg._stop_queue()
    for _ in range(3):
        app.processEvents()
    check(len(pg._items) == n0 + 1,
          f"排队3张被清掉 (剩{len(pg._items)})")
    check(not [it for it in pg._items if it.state == "queued"],
          "无排队状态残留")
    wait_terminal(app, pg)
    check(pg._items[-1].state in TERMINAL,
          f"在途那张结果照常显示 ({pg._items[-1].state})")

    print("\n[4b] T4编号标签(小图/大图/双框/滚轮) + T5小窗口")
    # (1) 小图(demo): 标签视口高度12~18逻辑px, 框线≈2逻辑px
    anas = pg._items[0]
    pg.select(anas)
    for _ in range(3):
        app.processEvents()
    lr = pg.view.label_viewport_rect(0)
    check(12 <= lr.height() <= 18,
          f"标签视口高度(小图) {lr.height():.1f}px ∈ [12,18]")
    s0 = pg.view._scale()
    pen_screen = pg.view._box_items[0][0].pen().widthF() * s0
    check(abs(pen_screen - 2.0) <= 0.3,
          f"框线换算宽度(小图) {pen_screen:.2f}px ≈ 2")
    grab(win, "10_box_label_small.png")
    # (2) 大图 2400×1600(两张demo拼大画布): 预览降采样后标签依旧恒定大小
    big = compose_canvas([PROJ / "data/demo_src/Anas_platyrhynchos.jpg",
                          PROJ / "data/demo_src/Alcedo_atthis.jpg"],
                         IMG_DIR / "big2400.jpg", 2400, 1600)
    pg.add_paths([big])
    wait_terminal(app, pg)
    big_it = pg._items[-1]
    pg.select(big_it)
    for _ in range(3):
        app.processEvents()
    check(bool(big_it.records), f"2400×1600大图识别出检测框 "
                                f"({len(big_it.records)}个)")
    lr = pg.view.label_viewport_rect(0)
    check(12 <= lr.height() <= 18,
          f"标签视口高度(大图2400×1600) {lr.height():.1f}px ∈ [12,18]")
    grab(win, "11_box_label_big.png")
    # (3) 双框: 1800×600两张demo左右拼图。识别管线按"主鸟"设计整图只回
    # 1条记录(app/ai/pipeline.recognize 0或1条, 只读不可改), 第二个框的
    # 记录用协议第5列的画框语义注入(克隆真记录换半幅框坐标)——页面侧
    # 的多框UI(编号标签/点击切换/标题)走的是完全真实的路径
    duo = compose_canvas([PROJ / "data/demo_src/Ardea_cinerea.jpg",
                          PROJ / "data/demo_src/Alcedo_atthis.jpg"],
                         IMG_DIR / "duo1800.jpg", 1800, 600)
    pg.add_paths([duo])
    wait_terminal(app, pg)
    duo_it = pg._items[-1]
    pg.select(duo_it)
    for _ in range(3):
        app.processEvents()
    rec0 = duo_it.records[0]
    b0 = rec0.get("box") or [0, 0, 900, 600]
    left = (b0[0] + b0[2]) / 2 < 900
    import json
    rec1 = json.loads(json.dumps(rec0))
    rec1["box"] = [912, 12, 1788, 588] if left else [12, 12, 888, 588]
    t51 = rec1.get("top5") or []
    if len(t51) > 1:
        rec1["species_code"] = t51[1]["code"]
    duo_it.records.append(rec1)
    pg._refresh_card(duo_it)
    pg._refresh_detail_if(duo_it, force=True)
    for _ in range(3):
        app.processEvents()
    check(len(duo_it.records) == 2 and len(pg.view._box_rects) == 2,
          f"双框记录+2个检测框图形 ({len(duo_it.records)}/"
          f"{len(pg.view._box_rects)})")
    lr0 = pg.view.label_viewport_rect(0)
    lr1 = pg.view.label_viewport_rect(1)
    check(12 <= lr0.height() <= 18 and 12 <= lr1.height() <= 18,
          f"双框标签高度 {lr0.height():.1f}/{lr1.height():.1f}px ∈ [12,18]")
    # 点第2个框(真实鼠标事件, 命中容差6逻辑px)
    c = pg.view._box_rects[1].center()
    vp = pg.view.mapFromScene(c)
    QTest.mouseClick(pg.view.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, vp)
    for _ in range(3):
        app.processEvents()
    check(pg._sel_box == 1, f"点击第2框→选中 (sel_box={pg._sel_box})")
    check("第 2 框" in pg.top5_title.text(),
          f"标题切到第2框 ({pg.top5_title.text()})")
    grab(win, "12_multi_box.png")
    # (4) 滚轮放大两档: 标签高度不变, 框线仍≈2逻辑px
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    m0 = pg.view._scale()
    for _ in range(2):
        ev = QWheelEvent(QPointF(pg.view.viewport().rect().center()),
                         QPointF(0, 0), QPoint(0, 0), QPoint(0, 120),
                         Qt.MouseButton.NoButton,
                         Qt.KeyboardModifier.NoModifier,
                         Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(pg.view.viewport(), ev)
    for _ in range(3):
        app.processEvents()
    m1 = pg.view._scale()
    check(m1 > m0, f"滚轮放大两档生效 ({m0:.2f}→{m1:.2f})")
    lr = pg.view.label_viewport_rect(1)
    check(12 <= lr.height() <= 18,
          f"滚轮放大后标签高度不变 {lr.height():.1f}px ∈ [12,18]")
    pen_screen = pg.view._box_items[0][0].pen().widthF() * pg.view._scale()
    check(abs(pen_screen - 2.0) <= 0.3,
          f"滚轮放大后框线换算宽度 {pen_screen:.2f}px ≈ 2")
    pg.view.fit()      # 双击复位同款
    for _ in range(3):
        app.processEvents()
    # (5) T5: 主窗口仍能缩到860×540; 1024×600下面板可滚到按钮
    win.resize(860, 540)
    for _ in range(6):
        app.processEvents()
    check(win.height() == 540,
          f"主窗口仍能resize到860×540 (实际{win.height()})")
    win.resize(1024, 600)
    for _ in range(6):
        app.processEvents()
    pg.select(anas)      # 5行候选那张
    for _ in range(3):
        app.processEvents()
    pg.detail_scroll.ensureWidgetVisible(pg.b_remove)
    for _ in range(4):
        app.processEvents()
    check(not pg.b_remove.visibleRegion().isEmpty(),
          "1024×600下ensureWidgetVisible把底部按钮滚入可视区")
    grab(win, "13_small_1024x600.png")
    win.resize(1280, 820)
    for _ in range(6):
        app.processEvents()

    print("\n[4c] T7识别地区选择")
    check(lib.get_setting("default_region") == "CN-YN",
          f"夹具default_region仍为CN-YN ({lib.get_setting('default_region')})")
    check(pg.current_region() == "CN-YN",
          f"选择器初始值=设置地区 ({pg.current_region()})")
    # 先断言问题成立: bird4(蓝山雀)在云南先验下是域外物种→无鸟
    bird4 = next(it for it in pg._items if it.path.name == "bird4.jpg")
    check(bird4.state == "nobird",
          f"改地区前蓝山雀=无鸟 (bird4={bird4.state})")
    # 用户路径: 改国家下拉→activated信号→联动+重排(接线一并验证)
    i = pg.region_country.findData("GLOBAL")
    pg.region_country.setCurrentIndex(i)
    pg.region_country.activated.emit(i)
    for _ in range(3):
        app.processEvents()
    check(lib.get_setting("default_region") == "CN-YN",
          "页内改地区不写回default_region设置")
    check(pg.current_region() == "GLOBAL",
          f"选择器=全球 ({pg.current_region()})")
    wait_terminal(app, pg)
    check(all(it.state in TERMINAL for it in pg._items),
          f"重排后全部到终态 ({[it.state for it in pg._items]})")
    check(all(it.region == "" for it in pg._items),
          f"各item.region=新地区(GLOBAL存'') "
          f"({sorted(set(it.region for it in pg._items))})")
    check(bird4.state == "done",
          f"切地区后蓝山雀=完成 (bird4={bird4.state})")
    check(pg.b_clip.x() + pg.b_clip.width() <= pg.drop_bar.width(),
          f"投放条一行放得下 (按钮右缘{pg.b_clip.x() + pg.b_clip.width()}"
          f" ≤ 条宽{pg.drop_bar.width()})")
    # T8b: 省级下拉禁用时隐藏(不留空灰框); 重选有省级国家时恢复显示。
    # 只调级联不走_on_region_picked: 纯可见性检查, 不触发整队重排
    pg.region_country.setCurrentIndex(pg.region_country.findData("CN"))
    pg._country_changed()
    for _ in range(2):
        app.processEvents()
    check(pg.region_sub.isVisible() and pg.region_sub.count() > 1,
          f"选中国后省级下拉恢复显示 ({pg.region_sub.count()}项)")
    pg.region_country.setCurrentIndex(pg.region_country.findData("GLOBAL"))
    pg._country_changed()
    for _ in range(2):
        app.processEvents()
    check(not pg.region_sub.isVisible(),
          "全球时省级下拉隐藏(无空灰框)")
    # T8a: 投放条短提示完整显示, 不被地区选择挤到省略(zh 100%)
    from PySide6.QtGui import QFontMetrics
    fml = QFontMetrics(pg.drop_lab.font())
    tw = fml.horizontalAdvance(pg.drop_lab.text())
    check(tw <= pg.drop_lab.width(),
          f"投放条提示完整显示 (文字{tw}px ≤ 标签{pg.drop_lab.width()}px, "
          f"文本「{pg.drop_lab.text()}」)")
    pg.select(bird4)
    cw4 = pg._card_widgets[pg._items.index(bird4)]
    pg.cards_scroll.ensureWidgetVisible(cw4)
    for _ in range(4):
        app.processEvents()
    grab(win, "14_region_picker.png")

    print("\n[5] 查重取舍=动作项拦截")
    # 注: dup_dialog.py 可能正被其他人重写(构造签名(lib, win)不变),
    # 这里向 sys.modules 塞一个桩模块来验 main_window 的拦截逻辑,
    # 不真 import 对方正在改的文件。
    import types
    calls = {"n": 0}

    class _StubDup:
        def __init__(self, *a, **k):
            calls["args"] = a

        def exec(self):
            calls["n"] += 1

    fake_mod = types.ModuleType("app.ui.dup_dialog")
    fake_mod.DupDialog = _StubDup
    saved_mod = sys.modules.get("app.ui.dup_dialog")
    sys.modules["app.ui.dup_dialog"] = fake_mod
    try:
        before = win.stack.currentWidget()
        win._nav_click("dupcull")
        for _ in range(3):
            app.processEvents()
        check(calls["n"] == 1, "点击查重取舍→弹对话框(拦截生效)")
        check(calls.get("args") and calls["args"] == (lib, win),
              "DupDialog按(lib, win)构造")
        check(win.stack.currentWidget() is before,
              "当前页不变(没有switch_to)")
        check(lib.get_setting("last_page", "") != "dupcull",
              f"last_page未写入dupcull (={lib.get_setting('last_page', '')})")
        check(win.pages.get("dupcull") is None, "pages里没有dupcull页面")
    finally:
        if saved_mod is not None:
            sys.modules["app.ui.dup_dialog"] = saved_mod
        else:
            sys.modules.pop("app.ui.dup_dialog", None)

    print("\n[6] 清空全部")
    pg._clear_all()
    for _ in range(3):
        app.processEvents()
    check(pg._items == [] and pg.body.currentIndex() == 0,
          "清空全部→回到空状态")

    print("\n[6b] 深色主题(整窗重建, 与设置页切主题同路径)")
    win.close()
    for _ in range(6):
        app.processEvents()
    theme.apply_theme(app, "dark")
    win_d = MainWindow(lib, PROJ / "assets")
    win_d.show()
    for _ in range(4):
        app.processEvents()
    win_d.resize(1280, 820)
    for _ in range(6):
        app.processEvents()
    win_d.switch_to("tempid")
    pg_d = win_d.pages["tempid"]
    for _ in range(3):
        app.processEvents()
    pg_d.add_paths([imgs["batch"][0], imgs["plain"][0]])
    wait_terminal(app, pg_d)
    mx, content_h, vis_h = nav_fits(win_d)
    check(mx == 0, f"深色主题导航区也不滚动 (内容{content_h}/可见{vis_h})")
    grab(win_d, "05_dark.png")
    win_d.close()
    for _ in range(6):
        app.processEvents()
    theme.apply_theme(app, "light")

    print("\n[7] 英文界面")
    i18n.set_lang("en")
    win2 = MainWindow(lib, PROJ / "assets")
    win2.show()
    for _ in range(4):
        app.processEvents()
    win2.resize(1280, 820)
    for _ in range(4):
        app.processEvents()
    win2.switch_to("tempid")
    pg2 = win2.pages["tempid"]
    for _ in range(4):
        app.processEvents()
    import re
    zh_re = re.compile(r"[\u4e00-\u9fff]")
    texts = []
    for lab in pg2.findChildren(type(pg2.f_name)):
        if lab.isVisible():
            texts.append(lab.text())
    for btn in win2.findChildren(type(pg.stop_btn)):
        if btn.isVisible():
            texts.append(btn.text())
    for cb in pg2.findChildren(type(pg.region_country)):
        if cb.isVisible():
            texts.append(cb.currentText())   # 地区下拉当前项(EN=英文名)
    # T8a: EN投放条短提示完整显示
    from PySide6.QtGui import QFontMetrics as _FM
    fml = _FM(pg2.drop_lab.font())
    tw_en = fml.horizontalAdvance(pg2.drop_lab.text())
    check(tw_en <= pg2.drop_lab.width(),
          f"EN投放条提示完整显示 (文字{tw_en}px ≤ "
          f"标签{pg2.drop_lab.width()}px, 「{pg2.drop_lab.text()}」)")
    from app.ui.temp_id_page import _badge_of
    texts += [_badge_of(s)[0] for s in
              ("queued", "decoding", "recognizing", "done", "nobird",
               "failed")]
    bad = [x for x in texts if x and zh_re.search(x)]
    check(not bad, f"英文界面无中文残留 ({bad[:3]})")
    pg2.add_paths([imgs["batch"][1], imgs["plain"][0]])
    wait_terminal(app, pg2)
    grab(win2, "07_en.png")
    proc2 = pg2._proc
    win2.close()
    for _ in range(8):
        app.processEvents()
    from PySide6.QtCore import QProcess
    check(proc2 is None or proc2.state() == QProcess.ProcessState.NotRunning,
          "关主窗口后子进程QProcess=NotRunning")
    if proc2 is not None and proc2.processId() > 0:
        pid = proc2.processId()
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"],
                             capture_output=True, text=True).stdout
        check(str(pid) not in out, f"OS进程表已无识别子进程 (pid={pid})")

    print("\n[8] 150% DPI(子进程 QT_SCALE_FACTOR=1.5)")
    env = dict(os.environ)
    env["QT_SCALE_FACTOR"] = "1.5"
    env["PYTHONIOENCODING"] = "utf-8"
    r = subprocess.run(
        [sys.executable, "-X", "utf8", str(Path(__file__).resolve()),
         "--dpi150"],
        env=env, cwd=str(PROJ), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=420)
    tail = [l for l in (r.stdout or "").splitlines() if l][-6:]
    for l in tail:
        print("   |", l)
    check(r.returncode == 0, f"150% DPI段退出码=0 (rc={r.returncode})")
    check((SHOTS / "06_dpi150.png").exists(), "150%截图已存")

    print("\n[9] 夹具清理")
    try:
        lib.conn.close()   # 关连接再删, 否则Windows下文件被占用删不掉
    except Exception:
        pass
    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    if IMG_DIR.exists():
        shutil.rmtree(IMG_DIR)
    check(not LIB_DIR.exists() and not IMG_DIR.exists(),
          "临时夹具库/图片已删除(截图保留)")

    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


def segment_dpi150():
    """QT_SCALE_FACTOR=1.5子进程: 1280×820逻辑尺寸下导航区不滚动+截图。"""
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv)
    print(f"dpr = {app.devicePixelRatio()}")
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")
    from app.db import Library
    lib = Library(LIB_DIR)
    lib.fill_species()
    # 独立跑(--dpi150直接调)时夹具库是新库: 补上地区设置,
    # five-candidates断言依赖它(父进程跑时与父进程写入值一致, 幂等)
    lib.set_setting("default_region", "CN-YN")
    from app.ui.main_window import MainWindow
    win = MainWindow(lib, PROJ / "assets")
    win.show()
    for _ in range(4):
        app.processEvents()
    win.resize(1280, 820)     # show后resize: 逻辑高820(物理屏不够高由Qt裁,
    for _ in range(8):        # 但布局按1280×820逻辑尺寸算——正是要测的)
        app.processEvents()
    win.switch_to("tempid")
    for _ in range(4):
        app.processEvents()
    ok = True
    mx, content_h, vis_h = nav_fits(win)
    print(f"LIGHT 150%: max={mx} content={content_h} viewport={vis_h}")
    ok &= mx == 0
    ok &= nav_all_visible(win)
    grab(win, "06_dpi150.png")
    # T2验收: 150%逻辑尺寸下 5行候选+两行操作按钮 也要完整在面板内
    # (夹具库的default_region=CN-YN由父进程写入, 走一次真实识别)
    imgs = make_fixture_images()
    if imgs["batch"]:
        pg = win.pages["tempid"]
        pg.add_paths(imgs["batch"][:1])
        wait_terminal(app, pg)
        rec0 = (pg._items[0].records or [{}])[0]
        t5 = rec0.get("top5") or []
        vis5 = sum(1 for r in pg.prob_rows if r.isVisible())
        btns_w = pg.b_remove.parentWidget()
        btns_bottom = btns_w.mapTo(pg.detail_panel,
                                   btns_w.rect().bottomLeft()).y()
        print(f"150% five-candidates: top5={len(t5)} vis_rows={vis5} "
              f"btns_bottom={btns_bottom} panel_h={pg.detail_panel.height()}")
        ok &= len(t5) == 5 and vis5 == 5
        ok &= btns_bottom <= pg.detail_panel.height() - 1
        # T7: 150%下投放条仍一行(高度56不变, 末位按钮在条内); T8a: 提示完整
        from PySide6.QtGui import QFontMetrics
        fml = QFontMetrics(pg.drop_lab.font())
        tw = fml.horizontalAdvance(pg.drop_lab.text())
        print(f"150% drop bar: h={pg.drop_bar.height()} "
              f"b_clip_right={pg.b_clip.x() + pg.b_clip.width()} "
              f"bar_w={pg.drop_bar.width()} | hint text={tw}px "
              f"label={pg.drop_lab.width()}px")
        ok &= pg.drop_bar.height() <= 60
        ok &= pg.b_clip.x() + pg.b_clip.width() <= pg.drop_bar.width() + 1
        ok &= tw <= pg.drop_lab.width()
        # T4: 150%下编号标签同为12~18逻辑px, 框线≈2逻辑px
        if pg.view._label_items and pg.view._box_items:
            lr = pg.view.label_viewport_rect(0)
            s = pg.view._scale()
            pen_screen = pg.view._box_items[0][0].pen().widthF() * s
            print(f"150% label height = {lr.height():.1f}px | "
                  f"pen*m11 = {pen_screen:.2f}px")
            ok &= 12 <= lr.height() <= 18
            ok &= abs(pen_screen - 2.0) <= 0.3
        else:
            ok &= False
        pg._clear_all()
        for _ in range(4):
            app.processEvents()
    win.close()
    for _ in range(4):
        app.processEvents()
    # 深色段: 整窗重建(与设置页切主题同路径), 避免 PageHeader 内联样式
    # 停在浅色配色造成"标题看不见"的假象。几何记忆清掉再开: 前一扇窗
    # 关闭时存的物理屏裁剪后的几何会把这扇窗压矮(150%下<820逻辑高),
    # 与"1280×820逻辑尺寸"的断言对象不符
    lib.set_setting("win_geometry", "")
    lib.set_setting("win_max", "")
    theme.apply_theme(app, "dark")
    win_d = MainWindow(lib, PROJ / "assets")
    win_d.show()
    for _ in range(4):
        app.processEvents()
    win_d.resize(1280, 820)
    for _ in range(8):
        app.processEvents()
    win_d.switch_to("tempid")
    for _ in range(4):
        app.processEvents()
    mx2, _c, _v = nav_fits(win_d)
    print(f"DARK 150%: max={mx2}")
    ok &= mx2 == 0
    ok &= nav_all_visible(win_d)
    grab(win_d, "06_dpi150_dark.png")
    win_d.close()
    for _ in range(4):
        app.processEvents()
    # T8a: EN@150% 投放条短提示也要完整显示(中英×两档缩放四组合的最后一格)
    lib.set_setting("win_geometry", "")
    i18n.set_lang("en")
    win_e = MainWindow(lib, PROJ / "assets")
    win_e.show()
    for _ in range(4):
        app.processEvents()
    win_e.resize(1280, 820)
    for _ in range(8):
        app.processEvents()
    win_e.switch_to("tempid")
    for _ in range(4):
        app.processEvents()
    pg_e = win_e.pages["tempid"]
    # 无照片时页面停在空状态(工作页隐藏, 条宽是占位值): 量布局前先亮出
    # 工作态投放条(不添加照片, 不启动worker); 宽度等到布局稳定再读
    pg_e.body.setCurrentIndex(1)
    last_w = -1
    for _ in range(12):
        app.processEvents()
        w_now = pg_e.drop_lab.width()
        if w_now == last_w and w_now > 0:
            break
        last_w = w_now
    from PySide6.QtGui import QFontMetrics
    fme = QFontMetrics(pg_e.drop_lab.font())
    tw_e = fme.horizontalAdvance(pg_e.drop_lab.text())
    lw_e = pg_e.drop_lab.width()
    print(f"150% EN drop hint: text={tw_e}px label={lw_e}px "
          f"({pg_e.drop_lab.text()}) | bar h={pg_e.drop_bar.height()} "
          f"w={pg_e.drop_bar.width()} visible={pg_e.drop_bar.isVisible()}")
    ok &= pg_e.drop_bar.isVisible()
    ok &= tw_e <= lw_e
    ok &= pg_e.drop_bar.height() <= 60
    grab(win_e, "07_en_dpi150.png")
    win_e.close()
    print("DPI150", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
