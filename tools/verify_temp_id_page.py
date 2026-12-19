# -*- coding: utf-8 -*-
"""临时识别页验证(主窗口侧栏独立页, 2026-12-15): 批量识别不落库全链路。

覆盖:
  [0] 侧栏: _nav()里tools组恰好[临时识别, 查重取舍]且顺序正确;
      侧栏共 15 项, NavItem 固定 15px(不随窗口宽度/DPI 变化);
      1280×820(100%与150% DPI, 浅/深主题)侧栏允许滚动(不要求
      verticalScrollBar()==0), NavItem 不截字/不被压扁, 当前选中项完整可见;
      「打开示例库」入口已移除
  [1] Ctrl+V粘贴路径 / ←→移动选择 / Delete移除卡片(真实键事件)
  [2] 3张图(含1张无鸟图)→卡片状态正确; 前5名概率条数据=响应top5;
      选中卡片时详情面板内容对应; photos/records 零新增
  [3] 批量6张(横竖混合)→逐张识别; 「识别中」与完成两种状态截图
  [4] 停止: 未开始的队列被清掉, 在途那张结果照常显示
  [4b/4c] 编号标签(小图/大图/双框/滚轮) / T5小窗口 / T7识别地区选择
  [4d] B4纯函数: box_request_line格式 / image_box换算(clamp/最小宽高)
  [4e] B1大图框位置: 6000×4000预览缩小到2200后框中心/尺寸相对误差<0.5%
  [4f] B2框选识别: 画框→请求行(5段/第4列空/第5列原图坐标)→响应合并
       (manual追加/自动选中新框/手工框蓝/空记录提示/not ok提示)→候选点选
  [4g] 框选请求排队: _cur在途→入队, 空闲后_pump发出
  [4h/4i] Esc取消画框 / F3轻拖(<8px)不卡画框态 / 切卡取消 / 画框提示态
  [4j] F1 EXIF=6照片: load_preview宽高=转正后 / 预览方向与注入框相对
       位置 / 卡片缩略图同向(R3-1) / 画框请求第5列=转正坐标 / 缓存
       (渲染3次解码1次/切走释放) / 句柄释放(改名删除) / draft提速计时
  [4k] F2 同一张照片重渲染保持用户缩放(m11不变), 换照片才重新适配
  [4l] 真实子进程端到端: 真拖一框→事件循环等真实响应→不卡死
  [5] 查重取舍(dupcull)是动作不是页面: 点击拦截弹对话框, 不切页不写last_page
  [6] 深色主题 / 英文界面(无中文残留) 截图
  [7] 关主窗口后识别子进程不再存活(QProcess态+OS进程表双重确认)
  [8] 150% DPI段含B2/B3四种组合截图(浅/深×manual/hint)

真实窗口(禁offscreen)。截图存 data/_accept/temp_id_shots/; 框选/候选
截图存 data/_accept/shots/(前缀tempid_box_)。
150% DPI段 QT_SCALE_FACTOR=1.5 必须在QApplication创建前生效,
由 --dpi150 子进程承担(父进程负责拉起与断言退出码)。

用法: .venv/Scripts/python.exe tools/verify_temp_id_page.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtTest import QTest

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

SHOTS = PROJ / "data/_accept/temp_id_shots"
SHOTS2 = PROJ / "data/_accept/shots"        # 框选识别/候选点选截图(B6-8)
LIB_DIR = PROJ / "data/_accept/tempid_page_lib"
IMG_DIR = PROJ / "data/_accept/tempid_page_imgs"
TMPV = Path(tempfile.gettempdir()) / "birdtrace_tmpid_verify"   # 仓库外
FAILED = {"v": False}
TERMINAL = ("done", "nobird", "failed")


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


_ESC = {"real": 0, "emit": 0, "why": ""}


def press_esc(pg):
    """按 Esc 取消画框(供各段测试调用)。

    页面快捷键是 WidgetWithChildren 上下文: 只有「主窗口是活动窗口, 且键盘焦点在
    页内」时 Qt 才会触发。无人值守/后台跑批时系统未必给测试窗口前台(用户正在
    别的窗口里操作), 这时 QTest.keyClick 发得出去、快捷键却不触发——是测试环境
    限制, 不是产品缺陷(2026-12-15 后台跑批实测: 其余快捷键段刚启动时窗口还算
    活动, 跑到 Esc 段时已被抢走前台)。
    做法: 先尽量把窗口拉到前台并把焦点收进页面; 仍不满足就直接触发同一条快捷键
    (activated.emit), 取消逻辑照常被验证, 只是「真实按键」改记 SKIP 并在末行汇报。"""
    from PySide6.QtGui import QShortcut
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    win = pg.window()
    win.activateWindow()
    win.raise_()
    pg.setFocus(Qt.FocusReason.OtherFocusReason)
    for _ in range(3):
        app.processEvents()
    fw = QApplication.focusWidget()
    active = QApplication.activeWindow() is win
    focus_in = fw is pg or (fw is not None and pg.isAncestorOf(fw))
    if active and focus_in:
        QTest.keyClick(pg, Qt.Key_Escape)
        _ESC["real"] += 1
        return True
    _ESC["emit"] += 1
    _ESC["why"] = f"active={active} focus_in={focus_in}"
    for sc in pg.findChildren(QShortcut):
        if sc.key().toString() in ("Esc", "Escape"):
            sc.activated.emit()
            return False
    raise AssertionError("找不到页面的 Esc 快捷键")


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


def grab_box(win, name: str):
    """框选识别/候选点选的截图(B6-8): 存 data/_accept/shots/, 前缀tempid_box_。"""
    SHOTS2.mkdir(parents=True, exist_ok=True)
    win.grab().save(str(SHOTS2 / name))
    print(f"  [shot] {SHOTS2 / name}", flush=True)


def inject_done_item(pg, path, records):
    """注入一张done状态的卡片(不启动识别): 大图框位/深色150%截图用。
    records=内存显示数据(与duo双框注入同一做法), 渲染路径全部真实。"""
    from app.ui.temp_id_page import _Item
    it = _Item(Path(path))
    it.work = Path(path)
    it.state = "done"
    it.records = records
    it.load_thumb()
    pg._items.append(it)
    pg._sync_empty()
    pg._rebuild_cards()
    pg._refresh_counts()
    return it


def ensure_second_candidate(pg, it):
    """保证第1条记录top5≥2个候选(候选点选/截图需要第2行可点)。
    GLOBAL等地区先验下引擎可能只回1个候选: 不足时补一条真实鸟种候选
    (仅内存显示数据; code必须是库里真实存在的鸟种代码, 复制断言走
    species_info解析路径)。"""
    if not it.records:
        return
    rec = it.records[0]
    t5 = [a for a in (rec.get("top5") or []) if isinstance(a, dict)]
    if len(t5) >= 2:
        return
    alt = "blutit" if rec.get("species_code") != "blutit" else "gretit1"
    t5.append({"code": alt,
               "en": {"blutit": "Eurasian Blue Tit",
                      "gretit1": "Great Tit"}.get(alt, alt),
               "prob": 0.08, "rank": len(t5) + 1,
               "sci": {"blutit": "Cyanistes caeruleus",
                       "gretit1": "Parus major"}.get(alt, alt)})
    rec["top5"] = t5
    pg._refresh_card(it)
    pg._refresh_detail_if(it, force=True)


def drag_box(pg, avoid_pad=30.0):
    """画框模式下在预览视口拖一个不与已有框重叠的矩形(真实鼠标事件)。
    返回期望的场景矩形(QRectF); 找不到空位/拖完无回调返回None。
    松手回调拿到的实际rect由调用方自己记录(视口取整会有几px场景误差)。"""
    scene = pg.view.sceneRect()
    rects = [r.adjusted(-avoid_pad, -avoid_pad, avoid_pad, avoid_pad)
             for r in pg.view._box_rects]
    w = max(60.0, scene.width() * 0.16)
    h = max(45.0, scene.height() * 0.16)
    cand = None
    for fx, fy in ((0.85, 0.85), (0.15, 0.85), (0.85, 0.12), (0.12, 0.12),
                   (0.5, 0.9), (0.5, 0.08), (0.5, 0.5)):
        r = QRectF(scene.width() * fx - w / 2, scene.height() * fy - h / 2,
                   w, h).intersected(scene)
        if r.width() >= 40 and r.height() >= 40 \
                and not any(r.intersects(br) for br in rects):
            cand = r
            break
    if cand is None:
        return None
    vp1 = pg.view.mapFromScene(cand.topLeft())
    vp2 = pg.view.mapFromScene(cand.bottomRight())
    QTest.mousePress(pg.view.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, vp1)
    QTest.mouseMove(pg.view.viewport(), vp2)
    QTest.mouseRelease(pg.view.viewport(), Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier, vp2)
    return cand


def nav_fits(win) -> tuple[int, int, int]:
    """(滚动最大值, 导航内容自然高, 可见高)。"""
    host = win.nav_scroll.widget()
    return (win.nav_scroll.verticalScrollBar().maximum(),
            host.sizeHint().height(),
            win.nav_scroll.viewport().height())


def nav_no_clip(win) -> bool:
    """每个 NavItem 都不截字/不被压扁(侧栏允许滚动后的新语义)。

    横向: 文字 advance 不超过按钮内容宽(QSS padding 左右各 14px);
    纵向: 高度容纳字体(最小高 30 保留, 宽档字体增大时允许自然增高)。"""
    for b in win._nav_buttons.values():
        if win._nav_lay.indexOf(b) < 0 or not b.isVisible():
            continue
        fm = b.fontMetrics()
        if fm.horizontalAdvance(b.text()) > b.width() - 28 + 1:
            return False
        if b.height() < max(30, fm.height() + 8 - 1):
            return False
    return True


def nav_selected_visible(win) -> bool:
    """当前选中导航项完整落在导航可视区内(可滚动但不遮住当前页入口)。"""
    cur = next((b for b in win._nav_buttons.values() if b.isChecked()), None)
    if cur is None:
        return False
    vp = win.nav_scroll.viewport()
    top = cur.mapTo(vp, cur.rect().topLeft()).y()
    bot = cur.mapTo(vp, cur.rect().bottomRight()).y()
    return top >= 0 and bot <= vp.height()


def main():
    os.environ.pop("QT_QPA_PLATFORM", None)   # 真实窗口, 禁offscreen

    if "--dpi150" in sys.argv:
        segment_dpi150()
        return

    if SHOTS.exists():
        shutil.rmtree(SHOTS)
    SHOTS2.mkdir(parents=True, exist_ok=True)
    for old in SHOTS2.glob("tempid_box_*.png"):   # 只清自己的前缀, 不动他盘
        old.unlink()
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

    print("\n[0] 侧栏: tools组 / 1280×820 可滚动(不截字+选中可见)")
    from app.ui.main_window import _nav
    keys = [k for k, _l, _g in _nav()]
    tools = [k for k, _l, g in _nav() if g == "tools"]
    check(tools == ["tempid", "dupcull"],
          f"_nav() tools组恰好[临时识别,查重取舍] ({tools})")
    check(keys.index("tempid") == keys.index("import") + 1
          and keys.index("dupcull") == keys.index("tempid") + 1,
          "tools组位于整理组之后、bottom之前")
    check("sample" not in keys and "sample" not in win._nav_buttons
          and all("示例库" not in b.text() for b in win._nav_buttons.values()),
          "侧栏不再出现「打开示例库」入口")
    check(len(win._nav_buttons) == 15 and len(keys) == 15,
          f"侧栏 15 项 ({len(win._nav_buttons)} 个)")
    nav_px = {k: b.font().pixelSize() for k, b in win._nav_buttons.items()}
    check(all(px == 15 for px in nav_px.values()),
          f"1280×820 100%浅色 NavItem 固定 15px "
          f"(唯一值={sorted(set(nav_px.values()))})")
    check(win.nav_scroll.verticalScrollBarPolicy()
          == Qt.ScrollBarPolicy.ScrollBarAsNeeded
          and win.nav_scroll.widgetResizable(),
          "侧栏垂直滚动策略允许滚动 (ScrollBarAsNeeded + widgetResizable)")
    from app.i18n import t
    from app.ui import main_window as mw
    check(mw._nav_group_label("tools") == t("工具", "Tools"),
          f"组标题映射 tools→工具 ({mw._nav_group_label('tools')})")
    check("tempid" in win.pages and "dupcull" not in win.pages,
          "tempid是页面; dupcull不是页面")
    mx, content_h, vis_h = nav_fits(win)
    check(nav_no_clip(win),
          f"1280×820 100%浅色 NavItem 不截字/不压扁 (可滚动: 内容自然高"
          f"{content_h}/可见高{vis_h}, max={mx})")
    check(nav_selected_visible(win), "1280×820 100%浅色 当前选中项完整可见")
    win.switch_to("tempid")
    for _ in range(4):
        app.processEvents()
    check(nav_selected_visible(win), "切到「临时识别」后选中项完整可见")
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

    print("\n[4d] B4纯函数: box_request_line / image_box")
    from app.core.temp_id import box_request_line, image_box
    line = box_request_line(7, "D:/x/a b.jpg", "CN-YN", (10, 20, 300, 400))
    check(line == b"7\tD:/x/a b.jpg\tCN-YN\t\t10,20,300,400\n",
          f"box_request_line 字节格式 ({line!r})")
    parts = line.decode("utf-8").rstrip("\n").split("\t")
    check(len(parts) == 5 and parts[3] == "" and parts[4] == "10,20,300,400",
          f"5段/第4列空/第5列原图坐标 ({parts})")
    check(image_box(QRectF(0, 0, 100, 100), 0.5, 6000, 4000) == (0, 0, 200, 200),
          "image_box 除以k换算")
    check(image_box((100, 50, 300, 250), 2.0, 6000, 4000) == (50, 25, 150, 125),
          "image_box 元组输入")
    check(image_box(QRectF(5900, 3900, 500, 500), 1.0, 6000, 4000)
          == (5900, 3900, 6000, 4000), "image_box 越界clamp到图内")
    check(image_box(QRectF(-50, -50, 100, 100), 1.0, 6000, 4000)
          == (0, 0, 50, 50), "image_box 负坐标clamp")
    check(image_box(QRectF(3000, 2000, 0.2, 0.2), 1.0, 6000, 4000)
          == (3000, 2000, 3001, 2001), "image_box 最小宽高≥1")
    check(image_box(QRectF(0, 0, 100, 100), 0.0, 6000, 4000)
          == (0, 0, 100, 100), "image_box k<=0按1处理")

    print("\n[4e] B1大图框位置(6000×4000, 预览缩小到2200后框仍对准)")
    import json as _json
    TMPV.mkdir(parents=True, exist_ok=True)
    big6000 = TMPV / "big6000.jpg"
    from PIL import Image as PILImage
    src01 = PROJ / "data/sample_photos/src/sample_01.jpg"
    check(src01.is_file(), f"sample_01.jpg 存在(只读使用) ({src01})")
    PILImage.open(str(src01)).convert("RGB").resize(
        (6000, 4000)).save(str(big6000), "JPEG", quality=90)
    rec_big = {"box": [4000, 2200, 5600, 3800],
               "species_code": "comkin1", "confidence": 0.9, "top5": []}
    it_big = inject_done_item(pg, big6000, [dict(rec_big)])
    pg.select(it_big)
    for _ in range(6):
        app.processEvents()
    kb = pg._preview_k
    check(0.0 < kb < 1.0, f"预览已缩小 (k={kb:.4f})")
    r0 = pg.view._box_rects[0]
    exp_cx = (rec_big["box"][0] + rec_big["box"][2]) / 2 * kb
    exp_cy = (rec_big["box"][1] + rec_big["box"][3]) / 2 * kb
    exp_w = (rec_big["box"][2] - rec_big["box"][0]) * kb
    exp_h = (rec_big["box"][3] - rec_big["box"][1]) * kb
    err_c = max(abs(r0.center().x() - exp_cx) / max(1.0, exp_cx),
                abs(r0.center().y() - exp_cy) / max(1.0, exp_cy))
    err_s = max(abs(r0.width() - exp_w) / exp_w, abs(r0.height() - exp_h) / exp_h)
    check(err_c < 0.005 and err_s < 0.005,
          f"预览框中心/尺寸相对误差<0.5% (中心{err_c:.2e} 尺寸{err_s:.2e})")
    rc = r0.center().x() / pg.view._pm_w
    ec = (rec_big["box"][0] + rec_big["box"][2]) / 2 / 6000
    check(abs(rc - ec) / ec < 0.005,
          f"框中心/预览宽 ≈ box中心/原图宽 ({rc:.4f} vs {ec:.4f})")
    grab_box(win, "tempid_box_big6000.png")

    print("\n[4f] B2框选识别: 画框→请求行→响应合并→手工框蓝→候选点选")
    from PySide6.QtCore import QProcess
    from PySide6.QtGui import QColor as _QColor
    from app.i18n import sname as _sname
    tgt = next(it for it in pg._items
               if it.state == "done" and it.records and it is not it_big)
    pg.select(tgt)
    ensure_second_candidate(pg, tgt)
    for _ in range(4):
        app.processEvents()

    class _StubProc:
        """QProcess桩: 捕获write(不发真请求); 响应由测试注入_buf走真解析。"""

        def __init__(self):
            self.written = []

        def write(self, data):
            self.written.append(bytes(data))

        def state(self):
            return QProcess.ProcessState.Running

        def readAllStandardOutput(self):
            return b""

    real_proc = pg._proc
    stub = _StubProc()
    pg._proc = stub
    got_rects = []
    orig_on_drawn = pg._on_drawn

    def _capture_on_drawn(rect):
        got_rects.append(QRectF(rect))
        orig_on_drawn(rect)

    pg._on_drawn = _capture_on_drawn
    flow_lay = pg.b_box.parentWidget().layout()
    check(flow_lay.itemAt(0).widget() is pg.b_box, "框选识别是按钮行第一位")
    check(pg.b_box.text() == t("框选识别", "Box && recognize"),
          f"按钮文案 ({pg.b_box.text()})")
    n_written0 = len(stub.written)
    QTest.mouseClick(pg.b_box, Qt.MouseButton.LeftButton)
    for _ in range(3):
        app.processEvents()
    check(pg.view.drawing(), "点框选识别→画框模式")
    check(not pg.b_box.isEnabled(), "画框中按钮禁用")
    check("在图上拖拽框出一只鸟" in pg.top5_title.text()
          and "Esc" in pg.top5_title.text(),
          f"画框提示文案 ({pg.top5_title.text()})")
    r1 = drag_box(pg)
    for _ in range(3):
        app.processEvents()
    check(r1 is not None, "拖出矩形(避开已有框)")
    check(not pg.view.drawing(), "松手→画框模式结束")
    check(bool(got_rects) and len(stub.written) == n_written0 + 1,
          "框选请求已写入子进程stub")
    parts = stub.written[-1].decode("utf-8").rstrip("\n").split("\t")
    exp_box = image_box(got_rects[-1], pg._preview_k, *pg._img_wh)
    check(len(parts) == 5 and parts[3] == "",
          f"请求行5段/第4列空 ({parts})")
    check(parts[4] == ",".join(str(v) for v in exp_box),
          f"第5列=期望原图坐标 ({parts[4]} vs {exp_box})")
    check(int(parts[0]) == tgt.pid and tgt.state == "boxrec"
          and tgt.box_pending and pg._cur is tgt,
          f"pid/state=boxrec/box_pending/_cur ({tgt.pid}/{tgt.state})")
    check(pg.prob_rows[0].isVisible() or not tgt.records[0].get("top5"),
          "识别中详情仍显示原有候选")
    # 响应合并(ok): 追加manual记录+自动选中新框
    n_rec = len(tgt.records)
    w_img, h_img = pg._img_wh
    resp_rec = {"box": [int(w_img * 0.55), int(h_img * 0.55),
                        int(w_img * 0.8), int(h_img * 0.85)],
                "species_code": "gretit1", "confidence": 0.77,
                "top5": [{"code": "gretit1", "en": "Great Tit",
                          "prob": 0.77, "rank": 1, "sci": "Parus major"},
                         {"code": "blutit", "en": "Eurasian Blue Tit",
                          "prob": 0.12, "rank": 2,
                          "sci": "Cyanistes caeruleus"}]}
    pg._buf += _json.dumps({"ok": True, "pid": tgt.pid,
                            "records": [resp_rec]}, ensure_ascii=False) + "\n"
    pg._on_proc_out()
    for _ in range(3):
        app.processEvents()
    check(len(tgt.records) == n_rec + 1,
          f"records +1 ({n_rec}→{len(tgt.records)})")
    check(tgt.records[-1].get("manual") is True, "新记录 manual=True")
    check(pg._sel_box == len(tgt.records) - 1,
          f"_sel_box指向新框 ({pg._sel_box})")
    check(pg._sel_cand == 0 and tgt.state == "done" and pg._cur is None,
          "候选回0/state回done/在途清空")
    check(len(pg.view._box_rects) == len(tgt.records), "预览多了一个框图形")
    # 合并后自动选中的是手工框(绿); 自动框未选中=红
    pen_man_sel = pg.view._box_items[-1][0].pen().color().name().lower()
    check(pen_man_sel == "#12b76a", f"手工框选中=绿 ({pen_man_sel})")
    pen_auto0 = pg.view._box_items[0][0].pen().color().name().lower()
    check(pen_auto0 == "#e5484d", f"自动框未选中=红 ({pen_auto0})")
    # 点回自动框0(真实鼠标点击): 手工框变未选中→主题蓝
    c0 = pg.view._box_rects[0].center()
    QTest.mouseClick(pg.view.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, pg.view.mapFromScene(c0))
    for _ in range(3):
        app.processEvents()
    check(pg._sel_box == 0, f"点自动框→选中0 ({pg._sel_box})")
    pen_man = pg.view._box_items[-1][0].pen().color().name().lower()
    bg_man = pg.view._label_items[-1][1].brush().color().name().lower()
    blue = _QColor(theme.BLUE).name().lower()
    check(pen_man == blue and bg_man == blue,
          f"手工框未选中=主题蓝 ({pen_man}/{bg_man} vs {blue})")
    # 候选点选(B3): 点第2行→选中; 复制鸟名/学名作用于选中候选
    row2 = pg.prob_rows[1]
    check(row2.isVisible(), "候选第2行可见")
    QTest.mouseClick(row2, Qt.MouseButton.LeftButton)
    for _ in range(3):
        app.processEvents()
    check(pg._sel_cand == 1, f"点第2行→_sel_cand=1 ({pg._sel_cand})")
    check(row2.selected and not pg.prob_rows[0].selected,
          "第2行选中态/首行未选")
    t5sel = tgt.records[0]["top5"]
    cand2 = t5sel[min(pg._sel_cand, len(t5sel) - 1)]
    try:
        info2 = lib.species_info(cand2.get("code", ""))
        exp_name = _sname(info2["cn"], info2["en"]) if info2 else ""
    except Exception:
        exp_name = ""
    if not exp_name:
        exp_name = (cand2.get("en") or cand2.get("code") or "?").replace("_", " ")
    QGuiApplication.clipboard().setText("")
    QTest.mouseClick(pg.b_copy_name, Qt.MouseButton.LeftButton)
    for _ in range(2):
        app.processEvents()
    check(QGuiApplication.clipboard().text() == exp_name,
          f"复制鸟名=第2候选名 ({QGuiApplication.clipboard().text()} vs {exp_name})")
    exp_sci = cand2.get("sci") or ""
    if not exp_sci:   # 与页面同一回退链: 选中候选sci→top5首个sci→species_info
        for x in t5sel:
            if isinstance(x, dict) and x.get("sci"):
                exp_sci = x["sci"]
                break
    if not exp_sci:
        try:
            info2 = lib.species_info(cand2.get("code", ""))
            exp_sci = (info2 or {}).get("sci", "")
        except Exception:
            exp_sci = ""
    QGuiApplication.clipboard().setText("")
    QTest.mouseClick(pg.b_copy_sci, Qt.MouseButton.LeftButton)
    for _ in range(2):
        app.processEvents()
    check(QGuiApplication.clipboard().text() == exp_sci,
          f"复制学名=第2候选sci ({QGuiApplication.clipboard().text()} vs {exp_sci})")
    grab_box(win, "tempid_box_manual_100_light.png")
    # 换框→候选选择回0
    c1 = pg.view._box_rects[1].center()
    QTest.mouseClick(pg.view.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, pg.view.mapFromScene(c1))
    for _ in range(3):
        app.processEvents()
    check(pg._sel_box == 1 and pg._sel_cand == 0,
          f"换框→候选回0 (box={pg._sel_box} cand={pg._sel_cand})")
    check(pg.prob_rows[0].selected and not pg.prob_rows[1].selected,
          "回0后第1行选中态")
    # 响应合并(空记录): records不变+提示
    n_rec = len(tgt.records)
    n_w = len(stub.written)
    QTest.mouseClick(pg.b_box, Qt.MouseButton.LeftButton)
    for _ in range(3):
        app.processEvents()
    r2 = drag_box(pg)
    for _ in range(3):
        app.processEvents()
    check(r2 is not None and len(stub.written) == n_w + 1, "第2次画框→发送")
    check(tgt.state == "boxrec", "state=boxrec")
    pg._buf += _json.dumps({"ok": True, "pid": tgt.pid,
                            "records": []}) + "\n"
    pg._on_proc_out()
    for _ in range(3):
        app.processEvents()
    check(len(tgt.records) == n_rec, f"空记录→records不变 ({len(tgt.records)})")
    check(tgt.state == "done" and pg._cur is None, "state回done")
    check("没认出鸟" in pg.top5_title.text(),
          f"空记录提示 ({pg.top5_title.text()})")
    # 响应合并(not ok): records不变+失败提示
    n_w = len(stub.written)
    QTest.mouseClick(pg.b_box, Qt.MouseButton.LeftButton)
    for _ in range(3):
        app.processEvents()
    r3 = drag_box(pg)
    for _ in range(3):
        app.processEvents()
    check(r3 is not None and len(stub.written) == n_w + 1, "第3次画框→发送")
    pg._buf += _json.dumps({"ok": False, "pid": tgt.pid,
                            "error": "boom 测试错误"}) + "\n"
    pg._on_proc_out()
    for _ in range(3):
        app.processEvents()
    check(len(tgt.records) == n_rec, "not ok→records不变")
    check(tgt.state == "done", "not ok→state回done")
    check("识别失败" in pg.top5_title.text() and "boom" in pg.top5_title.text(),
          f"失败提示 ({pg.top5_title.text()})")

    print("\n[4g] 框选请求排队: _cur在途→入队, 空闲后_pump发出")
    other = next(it for it in pg._items
                 if it is not tgt and it.state == "done" and it.records)
    pg._cur = other        # 模拟在途(不发真请求; 真实路径由响应清理驱动)
    n_w = len(stub.written)
    QTest.mouseClick(pg.b_box, Qt.MouseButton.LeftButton)
    for _ in range(3):
        app.processEvents()
    r4 = drag_box(pg)
    for _ in range(3):
        app.processEvents()
    check(r4 is not None, "画第4个框")
    check(len(pg._box_queue) == 1 and pg._box_queue[0][0] is tgt,
          f"在途时框选请求入队 ({len(pg._box_queue)})")
    check(len(stub.written) == n_w and tgt.state == "done",
          "在途期间不发送/state不变")
    pg._cur = None
    pg._pump()
    for _ in range(3):
        app.processEvents()
    check(len(stub.written) == n_w + 1 and tgt.state == "boxrec"
          and pg._cur is tgt and pg._box_queue == [],
          "空闲后_pump发出框选请求")
    pg._buf += _json.dumps({"ok": True, "pid": tgt.pid,
                            "records": [resp_rec]}) + "\n"
    pg._on_proc_out()
    for _ in range(3):
        app.processEvents()
    check(tgt.state == "done" and pg._cur is None and pg._box_queue == [],
          "排队请求响应合并收尾")

    print("\n[4h] Esc取消画框 / 轻拖恢复(F3) / 切卡取消")
    QTest.mouseClick(pg.b_box, Qt.MouseButton.LeftButton)
    for _ in range(2):
        app.processEvents()
    check(pg.view.drawing() and not pg.b_box.isEnabled(), "再次进入画框模式")
    press_esc(pg)
    for _ in range(3):
        app.processEvents()
    check(not pg.view.drawing(), "Esc→画框模式结束")
    check(pg.b_box.isEnabled(), "Esc→按钮恢复可用")
    check("在图上拖拽" not in pg.top5_title.text(),
          f"Esc→标题恢复 ({pg.top5_title.text()})")
    # F3轻拖(<8px场景): 松手不触发识别, 界面恢复——不能卡在画框态
    QTest.mouseClick(pg.b_box, Qt.MouseButton.LeftButton)
    for _ in range(2):
        app.processEvents()
    check(pg.view.drawing(), "画框模式(轻拖前)")
    d_lt = max(1, round(4.0 * pg.view._scale()))   # 场景≈4px < 8px阈值
    vpc = pg.view.viewport().rect().center()
    QTest.mousePress(pg.view.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, vpc)
    QTest.mouseMove(pg.view.viewport(), vpc + QPoint(d_lt, 0))
    QTest.mouseRelease(pg.view.viewport(), Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier, vpc + QPoint(d_lt, 0))
    for _ in range(3):
        app.processEvents()
    check(not pg.view.drawing(), "轻拖→画框模式结束")
    check("在图上拖拽" not in pg.top5_title.text(),
          f"轻拖→提示清掉 ({pg.top5_title.text()})")
    check(pg.b_box.isEnabled(), "轻拖→按钮恢复可用")
    QTest.mouseClick(pg.b_box, Qt.MouseButton.LeftButton)
    for _ in range(2):
        app.processEvents()
    check(pg.view.drawing(), "画框模式(切卡前)")
    pg.select(other)
    for _ in range(3):
        app.processEvents()
    check(not pg.view.drawing(), "切换卡片→取消画框")
    pg.select(tgt)
    for _ in range(3):
        app.processEvents()

    print("\n[4i] 画框提示态截图")
    QTest.mouseClick(pg.b_box, Qt.MouseButton.LeftButton)
    for _ in range(2):
        app.processEvents()
    check(pg.view.drawing(), "画框提示态")
    grab_box(win, "tempid_box_hint_100_light.png")
    press_esc(pg)
    for _ in range(2):
        app.processEvents()
    check(not pg.view.drawing(), "Esc收尾")
    # 恢复真实子进程与回调(后续段落不依赖stub)
    pg._on_drawn = orig_on_drawn
    pg._proc = real_proc
    for _ in range(2):
        app.processEvents()

    print("\n[4j] F1 EXIF方向转正(预览与识别侧同口径) + 预览缓存")
    from app.core.temp_id import load_preview
    from app.ui.temp_id_page import PREVIEW_MAX
    exif_path = TMPV / "exif6_verify.jpg"
    imx = PILImage.open(str(PROJ / "data/sample_photos/src/sample_02.jpg"))
    imx = imx.convert("RGB").resize((3000, 2400))
    ex = imx.getexif()
    ex[0x0112] = 6      # Orientation=6: 存储3000×2400, 转正后2400×3000
    imx.save(str(exif_path), "JPEG", quality=90, exif=ex.tobytes())
    with PILImage.open(str(exif_path)) as _imchk:
        check(int(_imchk.getexif().get(0x0112, 0) or 0) == 6,
              "夹具EXIF=6已写入(样片只读)")
    im_pv, ow_x, oh_x = load_preview(exif_path, PREVIEW_MAX)
    check((ow_x, oh_x) == (2400, 3000),
          f"load_preview宽高=转正后 (ow={ow_x}, oh={oh_x})")
    check(im_pv is not None and max(im_pv.size) <= PREVIEW_MAX
          and abs(im_pv.size[0] / im_pv.size[1] - 2400 / 3000) < 0.01,
          f"load_preview已转正且长边≤{PREVIEW_MAX} ({im_pv.size if im_pv else None})")
    # 缓存: 同一张连续渲染3次, PIL只解码1次
    import app.ui.temp_id_page as _tip
    rec_ex = {"box": [1200, 1500, 2200, 2700],   # 转正坐标系(2400×3000内)
              "species_code": "comkin1", "confidence": 0.9, "top5": []}
    it_ex = inject_done_item(pg, exif_path, [dict(rec_ex)])
    cnt = {"n": 0}
    orig_lp = _tip.load_preview

    def _counting_lp(p, ms):
        cnt["n"] += 1
        return orig_lp(p, ms)

    _tip.load_preview = _counting_lp
    try:
        pg.select(it_ex)
        for _ in range(4):
            app.processEvents()
        pg._render_detail()
        pg._render_detail()
    finally:
        _tip.load_preview = orig_lp
    check(cnt["n"] == 1, f"同一张渲染3次PIL只解码1次 (解码{cnt['n']}次)")
    check(pg._img_wh == (2400, 3000), f"页面_img_wh=转正后 ({pg._img_wh})")
    pmx = it_ex.preview
    check(pmx is not None and pmx.height() > pmx.width()
          and abs(pmx.width() / pmx.height() - 2400 / 3000) < 0.01,
          f"预览为转正后方向(竖版) ({pmx.width() if pmx else None}×"
          f"{pmx.height() if pmx else None})")
    r_x = pg.view._box_rects[0]
    check(abs(r_x.center().x() / pmx.width() - (1200 + 2200) / 2 / 2400) < 0.005
          and abs(r_x.center().y() / pmx.height()
                  - (1500 + 2700) / 2 / 3000) < 0.005,
          "转正坐标系的注入框在预览中相对位置正确")
    # R3-1: 卡片缩略图也按EXIF转正——方向与预览一致(长宽比相对误差<2%)
    th_x = it_ex.thumb
    check(th_x is not None and not th_x.isNull()
          and abs(th_x.width() / th_x.height() - 2400 / 3000) < 0.02
          and abs(th_x.width() / th_x.height()
                  - pmx.width() / pmx.height()) < 0.02,
          f"卡片缩略图方向与预览一致(转正后竖版) "
          f"({th_x.width() if th_x else None}×"
          f"{th_x.height() if th_x else None} vs 预览 "
          f"{pmx.width()}×{pmx.height()})")
    # 模拟画框(第二段stub): 请求行第5列 == 转正坐标系期望值
    stub_x = _StubProc()
    pg._proc = stub_x
    got_x = []
    orig_x = pg._on_drawn

    def _cap_x(rect):
        got_x.append(QRectF(rect))
        orig_x(rect)

    pg._on_drawn = _cap_x
    QTest.mouseClick(pg.b_box, Qt.MouseButton.LeftButton)
    for _ in range(3):
        app.processEvents()
    r_x1 = drag_box(pg)
    for _ in range(3):
        app.processEvents()
    check(r_x1 is not None and len(stub_x.written) == 1,
          "EXIF照片画框→请求写入stub")
    parts_x = stub_x.written[-1].decode("utf-8").rstrip("\n").split("\t")
    exp_x = image_box(got_x[-1], pg._preview_k, *pg._img_wh)
    check(parts_x[4] == ",".join(str(v) for v in exp_x),
          f"请求行第5列=转正坐标系期望值 ({parts_x[4]} vs {exp_x})")
    check(int(parts_x[0]) == it_ex.pid and it_ex.state == "boxrec",
          f"EXIF照片框选请求 pid/state ({it_ex.pid}/{it_ex.state})")
    resp_x = {"box": [int(2400 * 0.10), int(3000 * 0.08),
                      int(2400 * 0.46), int(3000 * 0.30)],
              "species_code": "blutit", "confidence": 0.66,
              "top5": [{"code": "blutit", "en": "Eurasian Blue Tit",
                        "prob": 0.66, "rank": 1,
                        "sci": "Cyanistes caeruleus"},
                       {"code": "gretit1", "en": "Great Tit", "prob": 0.12,
                        "rank": 2, "sci": "Parus major"}]}
    pg._buf += _json.dumps({"ok": True, "pid": it_ex.pid,
                            "records": [resp_x]}) + "\n"
    pg._on_proc_out()
    for _ in range(3):
        app.processEvents()
    check(len(it_ex.records) == 2 and it_ex.records[-1].get("manual") is True
          and pg._sel_box == 1 and it_ex.state == "done",
          "EXIF照片框选响应合并(manual追加/自动选中新框)")
    c_x0 = pg.view._box_rects[0].center()
    QTest.mouseClick(pg.view.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier,
                     pg.view.mapFromScene(c_x0))
    for _ in range(3):
        app.processEvents()
    check(pg._sel_box == 0, "EXIF照片点回自动框(手工框转蓝)")
    # R3-3 截图: EXIF=6的「卡片缩略图+预览+手工框」, 卡片滚入可视区
    cw_x = pg._card_widgets[pg._items.index(it_ex)]
    pg.cards_scroll.ensureWidgetVisible(cw_x)
    for _ in range(4):
        app.processEvents()
    grab_box(win, "tempid_box_exif_100_light.png")
    # R3-2: load_preview返回后句柄已释放(文件可立刻改名/删除)
    h_path = TMPV / "handle_test.jpg"
    im_h0 = PILImage.new("RGB", (64, 48), (120, 160, 90))
    ex_h = im_h0.getexif()
    ex_h[0x0112] = 6
    im_h0.save(str(h_path), "JPEG", quality=85, exif=ex_h.tobytes())
    im_h, ow_h, oh_h = load_preview(h_path, PREVIEW_MAX)
    check((ow_h, oh_h) == (48, 64), f"小图EXIF=6转正 ({ow_h}×{oh_h})")
    h_ren = TMPV / "handle_test_renamed.jpg"
    h_path.rename(h_ren)
    check(h_ren.is_file() and not h_path.exists(),
          "load_preview返回后文件可立刻改名(句柄已释放)")
    h_ren.unlink()
    check(not h_ren.exists(), "改名后的文件随后可删除")
    # R3-2 draft效果: 6000×4000 有draft vs 无draft 耗时(同机同图)
    import time as _time
    from PIL import ImageOps as _IOp
    with PILImage.open(str(big6000)) as _srcb:
        t0 = _time.perf_counter()
        _imb = _IOp.exif_transpose(_srcb.convert("RGB"))
        _rs = getattr(getattr(PILImage, "Resampling", PILImage), "LANCZOS")
        _imb.thumbnail((PREVIEW_MAX, PREVIEW_MAX), _rs)
        t_old = (_time.perf_counter() - t0) * 1000
    t0 = _time.perf_counter()
    im_b, ow_b, oh_b = load_preview(big6000, PREVIEW_MAX)
    t_new = (_time.perf_counter() - t0) * 1000
    check((ow_b, oh_b) == (6000, 4000),
          f"6000×4000无EXIF宽高不变 ({ow_b}×{oh_b})")
    check(0 < t_new < t_old,
          f"6000×4000 draft更快 ({t_new:.0f}ms < 无draft {t_old:.0f}ms)")
    print(f"  [perf] 6000×4000 load_preview: draft {t_new:.0f}ms / "
          f"无draft(改前口径) {t_old:.0f}ms")
    # 收尾: 恢复回调/子进程, 切走(上一张预览缓存释放)
    pg._on_drawn = orig_x
    pg._proc = real_proc
    pg.select(tgt)
    for _ in range(3):
        app.processEvents()
    check(it_ex.preview is None, "切走后上一张预览缓存已释放(F1单张缓存)")

    print("\n[4k] F2 同一张照片重渲染保持用户缩放")
    pg.select(tgt)
    for _ in range(4):
        app.processEvents()
    m0 = pg.view.transform().m11()
    pg.view._zoom_by(2.0)
    for _ in range(2):
        app.processEvents()
    m0b = pg.view.transform().m11()
    check(abs(m0b - 2.0 * m0) < 1e-6, f"滚轮放大2.0生效 ({m0:.4f}→{m0b:.4f})")
    pg._render_detail()      # 同一张照片: refit=False → 不动变换
    for _ in range(3):
        app.processEvents()
    m1 = pg.view.transform().m11()
    check(abs(m1 - m0b) < 1e-6, f"重渲染后视图变换不变 ({m0b:.4f}→{m1:.4f})")
    other2 = next(it for it in pg._items
                  if it.state == "done" and it.records
                  and it is not tgt and it is not it_ex)
    pg.select(other2)        # 换照片 → 重新适配整图
    for _ in range(3):
        app.processEvents()
    m2 = pg.view.transform().m11()
    check(m2 < m1 - 1e-3, f"换照片→回到整图适配 ({m1:.4f}→{m2:.4f})")
    pg.select(tgt)
    for _ in range(3):
        app.processEvents()

    print("\n[4l] 真实子进程端到端: 真拖一框→等真实响应(事件循环, 不qWait)")
    check(pg._proc is real_proc and pg._proc is not None
          and pg._proc.state() != QProcess.ProcessState.NotRunning,
          "真实识别子进程在位")
    n_rec_l = len(tgt.records)
    QTest.mouseClick(pg.b_box, Qt.MouseButton.LeftButton)
    for _ in range(2):
        app.processEvents()
    check(pg.view.drawing(), "进入画框(真实端到端)")
    r_l = drag_box(pg)
    for _ in range(3):
        app.processEvents()
    check(r_l is not None and tgt.state == "boxrec" and pg._cur is tgt,
          f"真实框选请求已发出 (state={tgt.state})")
    from PySide6.QtCore import QEventLoop, QTimer
    loop_l = QEventLoop()
    tm_l = QTimer()
    tm_l.timeout.connect(
        lambda: (tgt.state in ("done", "nobird") and pg._cur is None
                 and loop_l.quit()))
    tm_l.start(150)
    QTimer.singleShot(240000, loop_l.quit)
    loop_l.exec()
    tm_l.stop()
    for _ in range(3):
        app.processEvents()
    check(tgt.state in ("done", "nobird") and pg._cur is None
          and pg._box_queue == [],
          f"真实响应到达且不卡死 ({tgt.state}, _cur={pg._cur})")
    if len(tgt.records) > n_rec_l:
        check(tgt.records[-1].get("manual") is True,
              "真实端到端: 框出鸟→records+1且manual")
        print(f"  [real] 框出了鸟: {tgt.records[-1].get('species_code')} "
              f"({tgt.records[-1].get('confidence', 0):.0%})")
    else:
        check("没认出鸟" in pg.top5_title.text()
              or "识别失败" in pg.top5_title.text(),
              f"真实端到端: 无鸟/失败有提示 ({pg.top5_title.text()})")
        print(f"  [real] 框在空白处无鸟({tgt.state}), 提示: "
              f"{pg.top5_title.text()}")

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
    nav_px_d = {k: b.font().pixelSize() for k, b in win_d._nav_buttons.items()}
    check(all(px == 15 for px in nav_px_d.values()),
          f"深色主题 NavItem 固定 15px (唯一值={sorted(set(nav_px_d.values()))})")
    check(win_d.nav_scroll.verticalScrollBarPolicy()
          == Qt.ScrollBarPolicy.ScrollBarAsNeeded,
          "深色主题 侧栏允许滚动 (ScrollBarAsNeeded)")
    check(nav_no_clip(win_d),
          f"深色主题 NavItem 不截字/不压扁 (可滚动: 内容{content_h}/可见{vis_h})")
    check(nav_selected_visible(win_d),
          f"深色主题 当前选中项完整可见 (max={mx})")
    grab(win_d, "05_dark.png")
    # B2/B3 100%深色: 自动框+手工框+第2候选选中 / 画框提示态
    it_d = next(it for it in pg_d._items if it.state == "done" and it.records)
    pg_d.select(it_d)
    ensure_second_candidate(pg_d, it_d)
    for _ in range(4):
        app.processEvents()
    w_d, h_d = pg_d._img_wh
    it_d.records.append({
        "box": [int(w_d * 0.06), int(h_d * 0.62), int(w_d * 0.34),
                int(h_d * 0.94)],
        "species_code": "gretit1", "confidence": 0.66,
        "top5": [{"code": "gretit1", "en": "Great Tit", "prob": 0.7,
                  "rank": 1, "sci": "Parus major"},
                 {"code": "blutit", "en": "Eurasian Blue Tit",
                  "prob": 0.14, "rank": 2, "sci": "Cyanistes caeruleus"}],
        "manual": True})
    pg_d._refresh_card(it_d)
    pg_d._refresh_detail_if(it_d, force=True)
    for _ in range(4):
        app.processEvents()
    QTest.mouseClick(pg_d.prob_rows[1], Qt.MouseButton.LeftButton)
    for _ in range(3):
        app.processEvents()
    check(pg_d._sel_cand == 1 and pg_d.prob_rows[1].selected,
          f"深色: 点第2候选 ({pg_d._sel_cand})")
    grab_box(win_d, "tempid_box_manual_100_dark.png")
    QTest.mouseClick(pg_d.b_box, Qt.MouseButton.LeftButton)
    for _ in range(3):
        app.processEvents()
    check(pg_d.view.drawing() and not pg_d.b_box.isEnabled(),
          "深色: 画框提示态")
    grab_box(win_d, "tempid_box_hint_100_dark.png")
    press_esc(pg_d)
    for _ in range(2):
        app.processEvents()
    check(not pg_d.view.drawing(), "深色: Esc取消")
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
    out_l = [l for l in (r.stdout or "").splitlines() if l]
    tail = out_l[-6:]
    for l in tail:
        print("   |", l)
    if r.returncode != 0:
        # 失败时多打上下文+stderr, 否则只知道rc=1不知道哪个ok条件挂了
        for l in out_l[-30:-6]:
            print("   |", l)
        err = (r.stderr or "").strip().splitlines()
        for l in err[-12:]:
            print("   |ERR", l)
    check(r.returncode == 0, f"150% DPI段退出码=0 (rc={r.returncode})")
    check((SHOTS / "06_dpi150.png").exists(), "150%截图已存")
    for nm in ("tempid_box_manual_150_light.png",
               "tempid_box_hint_150_light.png",
               "tempid_box_manual_150_dark.png",
               "tempid_box_hint_150_dark.png"):
        check((SHOTS2 / nm).exists(), f"150%框选截图已存 ({nm})")

    print("\n[9] 夹具清理")
    try:
        lib.conn.close()   # 关连接再删, 否则Windows下文件被占用删不掉
    except Exception:
        pass
    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    if IMG_DIR.exists():
        shutil.rmtree(IMG_DIR)
    shutil.rmtree(TMPV, ignore_errors=True)   # 6000×4000大图(仓库外%TEMP%)
    check(not LIB_DIR.exists() and not IMG_DIR.exists(),
          "临时夹具库/图片已删除(截图保留)")

    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    if _ESC["emit"]:
        print(f"SKIP Esc真实按键 {_ESC['emit']}次(测试窗口未获前台 {_ESC['why']}): "
              f"取消逻辑已改为直接触发快捷键验证")
    print("ALL PASS")


def segment_dpi150():
    """QT_SCALE_FACTOR=1.5子进程: 1280×820逻辑尺寸下侧栏不截字/选中可见+截图
    (NavItem 固定 15px, 允许侧栏滚动, 不要求 verticalScrollBar()==0)。"""
    from PySide6.QtCore import Qt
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
    nav_px150 = {k: b.font().pixelSize() for k, b in win._nav_buttons.items()}
    print(f"LIGHT 150% NavItem px: {sorted(set(nav_px150.values()))} "
          f"count={len(win._nav_buttons)}")
    ok &= all(px == 15 for px in nav_px150.values())
    ok &= len(win._nav_buttons) == 15
    ok &= (win.nav_scroll.verticalScrollBarPolicy()
           == Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    ok &= nav_no_clip(win)
    ok &= nav_selected_visible(win)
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
        # B2/B3 150%浅色: 自动框+手工框+第2候选选中 / 画框提示态
        it0 = pg._items[0]
        if it0.records:
            pg.select(it0)
            ensure_second_candidate(pg, it0)
            for _ in range(4):
                app.processEvents()
            w0, h0 = pg._img_wh
            it0.records.append({
                "box": [int(w0 * 0.06), int(h0 * 0.62), int(w0 * 0.34),
                        int(h0 * 0.94)],
                "species_code": "gretit1", "confidence": 0.66,
                "top5": [{"code": "gretit1", "en": "Great Tit",
                          "prob": 0.7, "rank": 1, "sci": "Parus major"},
                         {"code": "blutit", "en": "Eurasian Blue Tit",
                          "prob": 0.14, "rank": 2,
                          "sci": "Cyanistes caeruleus"}],
                "manual": True})
            pg._refresh_card(it0)
            pg._refresh_detail_if(it0, force=True)
            for _ in range(4):
                app.processEvents()
            QTest.mouseClick(pg.prob_rows[1], Qt.MouseButton.LeftButton)
            for _ in range(3):
                app.processEvents()
            ok &= pg._sel_cand == 1 and pg.prob_rows[1].selected
            grab_box(win, "tempid_box_manual_150_light.png")
            QTest.mouseClick(pg.b_box, Qt.MouseButton.LeftButton)
            for _ in range(3):
                app.processEvents()
            ok &= pg.view.drawing() and not pg.b_box.isEnabled()
            grab_box(win, "tempid_box_hint_150_light.png")
            press_esc(pg)
            for _ in range(2):
                app.processEvents()
            ok &= not pg.view.drawing()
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
    nav_px150d = {k: b.font().pixelSize() for k, b in win_d._nav_buttons.items()}
    ok &= all(px == 15 for px in nav_px150d.values())
    ok &= len(win_d._nav_buttons) == 15
    ok &= (win_d.nav_scroll.verticalScrollBarPolicy()
           == Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    ok &= nav_no_clip(win_d)
    ok &= nav_selected_visible(win_d)
    grab(win_d, "06_dpi150_dark.png")
    # B2/B3 150%深色: 注入done卡片(不启动识别, 复用已生成的夹具图), 截两张
    pgd = win_d.pages["tempid"]
    if imgs["batch"]:
        from PySide6.QtGui import QImageReader
        szd = QImageReader(str(imgs["batch"][0])).size()
        wdd, hdd = szd.width(), szd.height()
        t5d = [{"code": "blutit", "en": "Eurasian Blue Tit",
                "prob": 0.81, "rank": 1, "sci": "Cyanistes caeruleus"},
               {"code": "gretit1", "en": "Great Tit", "prob": 0.09,
                "rank": 2, "sci": "Parus major"}]
        recs_d = [{"box": [int(wdd * 0.3), int(hdd * 0.3), int(wdd * 0.62),
                           int(hdd * 0.68)],
                   "species_code": "blutit", "confidence": 0.81,
                   "top5": t5d},
                  {"box": [int(wdd * 0.06), int(hdd * 0.62), int(wdd * 0.34),
                           int(hdd * 0.94)],
                   "species_code": "gretit1", "confidence": 0.66,
                   "top5": list(reversed(t5d)), "manual": True}]
        itdd = inject_done_item(pgd, imgs["batch"][0], recs_d)
        pgd.select(itdd)
        for _ in range(4):
            app.processEvents()
        QTest.mouseClick(pgd.prob_rows[1], Qt.MouseButton.LeftButton)
        for _ in range(3):
            app.processEvents()
        ok &= pgd._sel_cand == 1 and pgd.prob_rows[1].selected
        grab_box(win_d, "tempid_box_manual_150_dark.png")
        QTest.mouseClick(pgd.b_box, Qt.MouseButton.LeftButton)
        for _ in range(3):
            app.processEvents()
        ok &= pgd.view.drawing() and not pgd.b_box.isEnabled()
        grab_box(win_d, "tempid_box_hint_150_dark.png")
        press_esc(pgd)
        for _ in range(2):
            app.processEvents()
        ok &= not pgd.view.drawing()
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
