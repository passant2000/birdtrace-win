# -*- coding: utf-8 -*-
"""主窗口: iOS风格侧栏导航 + 六个功能页。"""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QMainWindow, QPushButton, QSizePolicy,
                               QStackedWidget, QVBoxLayout, QWidget)

from ..db import Library
from ..i18n import t
from ..paths import proj_root
from .. import theme
from ..theme import icons
from . import life_page, map_page, species_page
from .timeline import TimelinePage
from .home_page import HomePage
from .import_page import ImportPage
from .review_page import ReviewPage
from .settings_page import SettingsPage


def _nav() -> list[tuple[str, str, str]]:
    """导航项(key, 标签, 分组)。构建时求值t(), 语言切换整窗重建后随新语言。
    分组(UI重设计c2): gallery图库 / archive档案 / tidy整理 / bottom底部
    ——档案组=生涯/作品集/年度回顾/年度年鉴; 首页(c7)置顶无分组。
    R9: 年度回顾在前、年度年鉴在后(先看数据再出成品)。"""
    return [
        ("home", t("首页", "Home"), ""),
        ("timeline", t("时间线", "Timeline"), "gallery"),
        ("species", t("鸟种库", "Species"), "gallery"),
        ("map", t("鸟点地图", "Map"), "gallery"),
        ("life", t("观鸟生涯", "Birding life"), "archive"),
        ("collections", t("作品集", "Collections"), "archive"),
        ("yearreview", t("年度回顾", "Year in review"), "archive"),
        ("yearbook", t("年度年鉴", "Yearbook"), "archive"),
        ("review", t("待复核", "Pending review"), "tidy"),
        ("import", t("导入", "Import"), "tidy"),
        # 工具组(2026-12-15): 临时识别独立成页 + 查重取舍入口——
        # dupcull不是页面, _nav_click里拦截弹DupDialog(见下)
        ("tempid", t("临时识别", "Quick ID"), "tools"),
        # EN侧&&转义: 裸&会被QPushButton当助记符吞掉(显示成"Dedup cull")
        ("dupcull", t("查重取舍", "Dedup && cull"), "tools"),
        ("settings", t("设置", "Settings"), "bottom"),
        ("about", t("关于", "About"), "bottom"),
        # 帮助(WP-Q4): 不是页面, 点击开对话框(_nav_click里拦截)
        ("help", t("帮助", "Help"), "bottom"),
    ]


def _nav_tooltip(key: str) -> str:
    """R9(8.9 C-33): 年度回顾/年度年鉴两个导航项的悬停说明(随语言求值)。
    P2-6: 动作项(查重取舍/帮助)也给出说明, 与页面项区分。"""
    return {
        "yearreview": t(
            "这一年的数据与图表：新种、足迹、年度十八图",
            "Your year in numbers and charts — new species, footprint, "
            "top 18"),
        "yearbook": t(
            "把这一年的照片排成 A4 年鉴，导出 PDF",
            "Turn this year's photos into an A4 yearbook PDF"),
        "dupcull": t(
            "动作：打开查重取舍窗口（不切换页面）",
            "Action: opens the Dedup & cull dialog (does not switch pages)"),
        "help": t("动作：打开使用指南（F1）",
                  "Action: opens the guide (F1)"),
    }.get(key, "")


# P2-6: 侧栏动作项(不是页面): 加图标/悬停说明与页面项区分; 结构/顺序/名称不动
NAV_ACTION_KEYS = frozenset({"dupcull", "help"})

# P2-7: 启动只恢复内容页; 设置/关于/导入/临时识别等回落到首页
STARTUP_CONTENT_PAGES = frozenset({
    "timeline", "species", "collections", "review", "life", "map",
    "yearreview", "yearbook",
})


def _nav_group_label(group: str) -> str:
    """分组标题(组内拖排/持久化按组; bottom组不显示标题, 用分隔线)。"""
    return {
        "gallery": t("图库", "Gallery"),
        "archive": t("档案", "Archive"),
        "tidy": t("整理", "Organize"),
        "tools": t("工具", "Tools"),
    }.get(group, "")


def _sample_library_dir() -> Path | None:
    """随包示例库目录(WP-SAMPLE): 便携包=exe旁「示例库/」; 源码运行兼容
    packaging/dist/sample_library(构建产物名, 打包时整个拷成「示例库/」)。
    都没有→None, 菜单项据此置灰。"""
    d = proj_root() / "示例库"   # i18n:ok(随包目录名, 固定中文, 非界面文字)
    if d.is_dir():
        return d
    import sys
    if not getattr(sys, "frozen", False):
        d = proj_root() / "packaging" / "dist" / "sample_library"
        if d.is_dir():
            return d
    return None


class MainWindow(QMainWindow):
    library_changed = Signal()   # 照片/记录变化后刷新各页

    def __init__(self, lib: Library, assets_dir: Path):
        super().__init__()
        self.lib = lib
        self.assets = assets_dir
        # V12 §3.9 统一退出状态
        self._allow_close = False
        self._closing_started = False
        self._close_state_saved = False
        # 后台编排(UI重设计c12): 识别/美学/连拍/sidecar定时/状态文案
        # 迁入 AppController(纯搬家); 同名方法/property 委托, 调用点零改动
        from ..controller import AppController
        self._ctl = AppController(self)
        self._ctl.shutdown_progress.connect(self._on_shutdown_progress)
        self._ctl.shutdown_timeout.connect(self._on_shutdown_timeout)
        self._ctl.shutdown_finished.connect(self._on_shutdown_finished)
        self.setWindowTitle(t("鸟迹 · 鸟类照片管理", "BirdTrace · Bird photo manager"))
        self.setWindowIcon(QIcon(str(assets_dir / "brand" / "logo.png")))
        self.setMinimumSize(860, 540)
        # 字号固定不随窗口宽度变化; 系统 DPI 缩放由 Qt 自动处理。
        self.resize(1280, 820)
        self._build_ui()
        # 拖拽转发(WP-Q5): 整窗接受图片/视频/文件夹, dropEvent转给导入页
        self.setAcceptDrops(True)
        # 帮助(WP-Q4): F1(QKeySequence.HelpContents)开使用指南
        from PySide6.QtGui import QKeySequence, QShortcut
        sc = QShortcut(QKeySequence.HelpContents, self)
        sc.activated.connect(self.show_help)
        self.library_changed.connect(self._refresh_pages)
        self._refresh_pages()
        # 状态记忆(WP-Q1): 几何/最大化恢复 + 启动页=上次顶层页(没有则首页)
        geo = self.lib.get_setting("win_geometry", "")
        if geo:
            from PySide6.QtCore import QByteArray
            self.restoreGeometry(QByteArray.fromHex(geo.encode("ascii")))
            if self.lib.get_setting("win_max", "") == "1" \
                    and not self.isMaximized():
                self.setWindowState(self.windowState() | Qt.WindowMaximized)
        last = self.lib.get_setting("last_page", "")
        if last == "stats":            # 旧键=观鸟生涯(内容页), 仍按内容页恢复
            last = "life"
        self.switch_to(last if last in STARTUP_CONTENT_PAGES else "home")
        # 老库美学分回填: 延后到启动稳定后安静跑(导入/识别进行中会自动让路)
        QTimer.singleShot(8000, self.start_aesthetic_backfill)
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.instance().aboutToQuit.connect(self._on_about_to_quit)

    def eventFilter(self, obj, ev):
        # 侧边栏导航按钮拖动重排(2026-11-06重做): 光标拖到哪就插到哪——
        # 旧实现按"移动超过18px交换一格并重置起点", 拖快一点就一格一格
        # 顿着走, 且交换后按钮跳位会让阈值反复触发(用户反馈不顺畅)。
        # 现在直接按光标Y相对各按钮中心算目标位置, 一次到位、无抖动。
        from PySide6.QtCore import QEvent, Qt
        if obj is self and ev.type() == QEvent.Type.Resize:
            # B4: 矮窗口品牌区收紧(走 eventFilter: verify_font_tiers 断言
            # main_window 无窗口分档 resize 钩子方法)
            if hasattr(self, "_brand_lay"):
                self._apply_brand_compact(self.height() < 700)
            return super().eventFilter(obj, ev)
        nav_vp = getattr(self, "nav_scroll", None)
        if nav_vp is not None and obj is nav_vp.viewport():
            # 导航滚动区视口: 画完内容后叠顶/底淡出带(放不下要滚时)
            r = super().eventFilter(obj, ev)
            if ev.type() == QEvent.Type.Paint:
                self._paint_nav_fades(obj)
            return r
        if obj not in self._nav_buttons.values():
            return super().eventFilter(obj, ev)
        et = ev.type()
        if et == QEvent.MouseButtonPress:
            if ev.button() == Qt.LeftButton:
                self._nav_drag_btn = obj
                self._nav_drag_origin = ev.globalPosition().toPoint()
                self._nav_dragged = False
                # 组内拖排(c2): 记住拖的是哪个键, 插入位只在同组内算
                self._nav_drag_key = next(
                    (k for k, b in self._nav_buttons.items() if b is obj),
                    None)
        elif et == QEvent.MouseMove and getattr(self, "_nav_drag_btn", None):
            pos = ev.globalPosition().toPoint()
            if not self._nav_dragged:
                if abs(pos.y() - self._nav_drag_origin.y()) < 5:
                    return super().eventFilter(obj, ev)
                self._nav_dragged = True
                self._nav_drag_btn.setCursor(Qt.ClosedHandCursor)
            self._nav_drag_to(pos.y())
        elif et == QEvent.MouseButtonRelease \
                and getattr(self, "_nav_drag_btn", None):
            if self._nav_dragged:
                self._save_nav_order()
                self._nav_drag_btn.setCursor(Qt.PointingHandCursor)
                # clicked在release处理内同步发出, 先保留标志吞掉这一次;
                # 事件循环下一拍再清(拖到按钮外松手时不会吞掉下次点击)
                from PySide6.QtCore import QTimer
                QTimer.singleShot(
                    0, lambda: setattr(self, "_nav_dragged", False))
            self._nav_drag_btn = None
            self._nav_drag_origin = None
        return super().eventFilter(obj, ev)

    def _nav_drag_to(self, cursor_y: int):
        """按光标全局Y把拖动中的按钮插到目标位置(以其他按钮中心为界)。
        c2起限制在分组内: others=同组按钮, 跨组拖动不动。"""
        b = self._nav_drag_btn
        lay = self._nav_lay
        if b is None or lay.indexOf(b) < 0:
            return
        drag_group = self._nav_group.get(getattr(self, "_nav_drag_key", ""), None)
        others = [w for k, w in self._nav_buttons.items()
                  if w is not b and lay.indexOf(w) >= 0
                  and self._nav_group.get(k) == drag_group]
        others.sort(key=lay.indexOf)
        pos = 0
        for w in others:
            if w.mapToGlobal(w.rect().center()).y() < cursor_y:
                pos += 1
        cur_pos = sum(1 for w in others if lay.indexOf(w) < lay.indexOf(b))
        if pos == cur_pos:
            return
        # 注意: 导航布局前面还有标题/副标题/间距项, 按钮的布局索引不从0
        # 开始——必须按"其他按钮的实际布局索引"插入(2026-11-06实测:
        # 直接insertWidget(pos)会插到标题区, 拖动只挪一格)
        lay.removeWidget(b)
        others = [w for k, w in self._nav_buttons.items()
                  if w is not b and lay.indexOf(w) >= 0
                  and self._nav_group.get(k) == drag_group]
        others.sort(key=lay.indexOf)
        if not others:
            lay.insertWidget(0, b)
        elif pos <= 0:
            lay.insertWidget(lay.indexOf(others[0]), b)
        elif pos >= len(others):
            lay.insertWidget(lay.indexOf(others[-1]) + 1, b)
        else:
            lay.insertWidget(lay.indexOf(others[pos]), b)
        lay.activate()

    def _save_nav_order(self):
        # c2起按组持久化(nav_order:<group>); 旧版整条nav_order(无冒号)
        # 是分组前顺序, 不再适用——读到处直接丢弃, 不迁移
        for g in set(self._nav_group.values()):
            keys = [k for k, b in self._nav_buttons.items()
                    if self._nav_group[k] == g
                    and self._nav_lay.indexOf(b) >= 0]
            keys.sort(key=lambda k: self._nav_lay.indexOf(self._nav_buttons[k]))
            self.lib.set_setting(f"nav_order:{g}", ",".join(keys))

    def _nav_click(self, key: str):
        # 拖动重排刚发生过: 松手仍落在按钮内会触发clicked——不切页
        if getattr(self, "_nav_dragged", False):
            self._nav_dragged = False
            return
        if key == "help":          # 帮助(WP-Q4): 是动作不是页面
            self.show_help()
            return
        if key == "sample":        # 示例库(WP-SAMPLE): 是动作不是页面
            self.open_sample_library()
            return
        if key == "dupcull":       # 查重取舍(工具组): 是动作不是页面, 弹对话框
            import app.ui.dup_dialog as _dd
            opener = getattr(_dd, "open_dup_dialog", None)
            if callable(opener):
                opener(self.lib, self, owner=self)
            else:
                # 测试桩可能只替换了 DupDialog 类（旧 exec 协议兼容）
                _dd.DupDialog(self.lib, self).exec()
            return
        self.switch_to(key)

    # ---- 后台编排委托(c12): 同签名, 调用点零改动 ----
    @property
    def worker(self):
        return self._ctl.worker

    @property
    def aes_worker(self):
        return self._ctl.aes_worker

    @property
    def burst_worker(self):
        return self._ctl.burst_worker

    @property
    def auto_rating_worker(self):
        return self._ctl.auto_rating_worker

    def start_recognition(self):
        self._ctl.start_recognition()

    def start_aesthetic_backfill(self):
        self._ctl.start_aesthetic_backfill()

    def start_burst_regroup(self, force: bool = False):
        self._ctl.start_burst_regroup(force=force)

    def _update_status(self):
        self._ctl._update_status()

    def _refresh_skipped(self):
        self._ctl._refresh_skipped()

    def _import_progress_tick(self, done: int, total: int):
        self._ctl._import_progress_tick(done, total)

    def _stop_bg_workers(self):
        self._ctl.stop_bg_workers()

    def _on_about_to_quit(self):
        # aboutToQuit 兜底：正常 closeEvent 流程已完成时为空操作
        self._ctl.handle_app_quit()

    # ---------- UI ----------
    def _build_ui(self):
        central = QWidget()
        central.setObjectName("Root")
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.setCentralWidget(central)

        root.addWidget(self._build_sidebar())

        self.stack = QStackedWidget()
        self.pages: dict[str, QWidget] = {}
        self.pages["home"] = HomePage(self.lib, self)
        self.pages["timeline"] = TimelinePage(self.lib, self)
        self.pages["import"] = ImportPage(self.lib, self.assets, self)
        self.pages["species"] = species_page.SpeciesPage(self.lib, self)
        # 地图页含WebEngine(重), 首次切入时才创建
        self.pages["map"] = None
        self.pages["review"] = ReviewPage(self.lib, self)
        self.pages["life"] = life_page.LifePage(self.lib, self)
        from .collections_page import CollectionsPage
        self.pages["collections"] = CollectionsPage(self.lib, self)
        from .yearbook_page import YearbookPage
        self.pages["yearbook"] = YearbookPage(self.lib, self)
        from .year_review_page import YearReviewPage
        self.pages["yearreview"] = YearReviewPage(self.lib, self)
        from .about_page import AboutPage
        self.pages["about"] = AboutPage(self.lib, self, self.assets)
        self.pages["settings"] = SettingsPage(self.lib, self)
        # 临时识别(2026-12-15): 从导入页小对话框升级为侧栏独立页(工具组)
        from .temp_id_page import TempIdPage
        self.pages["tempid"] = TempIdPage(self.lib, self)
        for key, _l, _g in _nav():
            if self.pages.get(key) is not None:   # help(WP-Q4)不是页面
                self.stack.addWidget(self.pages[key])
        root.addWidget(self.stack, 1)

    def _build_sidebar(self) -> QFrame:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(190)
        lay = QVBoxLayout(side)
        # 上下留白收一点(2026-12-15临时识别进侧栏后16个导航项, 1280×820
        # 150%缩放下导航区再无富余——见 tools/verify_temp_id_page.py 断言)
        lay.setContentsMargins(14, 12, 14, 10)
        lay.setSpacing(4)

        logo = QLabel()
        lp = str(self.assets / "brand" / "logo.png")
        pm = QIcon(lp).pixmap(60, 60)
        self._brand_icon = None if pm.isNull() else QIcon(lp)
        if self._brand_icon is not None:
            logo.setPixmap(pm)
            logo.setAlignment(Qt.AlignHCenter)
            logo.setCursor(Qt.PointingHandCursor)
            logo.setToolTip(t("回到首页", "Back to home"))
            logo.mousePressEvent = lambda e: self.switch_to("home")

        # 品牌区整体居中: 旧版logo居中而「鸟迹」/副标题左对齐, 头部错位
        title = QLabel(t("鸟迹", "BirdTrace"))
        title.setObjectName("AppTitle")
        title.setAlignment(Qt.AlignHCenter)
        sub = QLabel("BirdTrace for Windows")
        sub.setObjectName("AppSubtitle")
        sub.setAlignment(Qt.AlignHCenter)
        self._brand_logo = logo
        self._brand_title = title
        self._brand_sub = sub
        self._brand_lay = QGridLayout()
        self._brand_lay.setContentsMargins(0, 0, 0, 0)
        self._brand_lay.setHorizontalSpacing(6)
        self._brand_lay.setVerticalSpacing(2)
        lay.addLayout(self._brand_lay)
        self._brand_compact = None
        self._apply_brand_compact(False)
        self.installEventFilter(self)      # B4: 自身 Resize 事件在 eventFilter 处理
        lay.addSpacing(6)

        # 导航区可滚动(2026-11-30审视): 导航项+组标题自然高超窗口最小高
        # 时按钮会被压扁、文字切成一条条, 所以放不下就在导航区内部滚动。
        # NavItem 固定 15px(不随窗口宽度分档), 仍保留允许滚动语义:
        # 保证 NavItem 不截字/不被压扁且选中项完整可见;
        # 断言在 tools/verify_temp_id_page.py 与 tools/verify_font_tiers.py。
        from PySide6.QtWidgets import QScrollArea
        self.nav_scroll = QScrollArea()
        self.nav_scroll.setObjectName("SidebarScroll")
        self.nav_scroll.setWidgetResizable(True)
        self.nav_scroll.setFrameShape(QFrame.NoFrame)
        self.nav_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav_scroll.viewport().setAutoFillBackground(False)
        nav_host = QWidget()
        nav_host.setObjectName("SidebarNav")
        self._nav_lay = QVBoxLayout(nav_host)
        self._nav_lay.setContentsMargins(0, 0, 0, 0)
        # P2-1: 项间距 2→1，给矮窗口/150%多留一截余量（15 项累计约 20px），
        # 避免只差十几像素就触发滚动、把首项「首页」顶部裁成半截
        self._nav_lay.setSpacing(1)
        self.nav_scroll.setWidget(nav_host)
        lay.addWidget(self.nav_scroll, 1)

        self._nav_buttons: dict[str, QPushButton] = {}
        self._nav_group: dict[str, str] = {}
        # 分组渲染(UI重设计c2): 组标题+组内按钮; bottom组用分隔线不用标题
        nav_items = _nav()
        groups: list[tuple[str | None, list[tuple[str, str]]]] = []
        seen: dict[str | None, int] = {}
        for key, label, group in nav_items:
            if group not in seen:
                seen[group] = len(groups)
                groups.append((group, []))
            groups[seen[group]][1].append((key, label))
        # 组内自定义顺序(nav_order:<group>, 拖动重排持久化);
        # 旧版nav_order(无冒号)=分组前整条顺序, 不再适用——丢弃按默认序
        for gi, (g, members) in enumerate(groups):
            if g:
                raw = self.lib.get_setting(f"nav_order:{g}", "")
                if raw:
                    names = dict(members)
                    order = [k for k in raw.split(",") if k in names]
                    order += [k for k, _l in members if k not in order]
                    groups[gi] = (g, [(k, names[k]) for k in order])
        nlay = self._nav_lay
        for gi, (g, members) in enumerate(groups):
            if gi:
                nlay.addSpacing(4)
            glab_text = _nav_group_label(g) if g else ""
            if g == "":
                pass   # 首页(c7): 置顶无分组, 不渲染标题/分隔线
            elif glab_text:
                glab = QLabel(glab_text)
                glab.setObjectName("SidebarGroup")
                nlay.addWidget(glab)
            else:
                # bottom组(设置/关于): 分隔线隔开, 不设组标题
                sep = QFrame()
                sep.setFrameShape(QFrame.HLine)
                sep.setObjectName("SidebarSep")
                nlay.addWidget(sep)
            for key, label in members:
                b = QPushButton(label)
                b.setObjectName("NavItem")
                if key in NAV_ACTION_KEYS:      # P2-6: 动作项带图标区分
                    b.setProperty("navAction", True)
                    icons.set_icon(b, "layers" if key == "dupcull" else "help",
                                   theme.LABEL_2, 15)
                b.setCheckable(True)
                b.setCursor(Qt.PointingHandCursor)
                # 最小高 30 保留(不许被布局压到比一行文字还矮); 不设固定高,
                # 允许按 sizeHint 自然增高, 放不下时由导航区滚动承接
                b.setMinimumHeight(30)
                b.clicked.connect(lambda _=False, k=key: self._nav_click(k))
                tip = _nav_tooltip(key)
                if tip:
                    b.setToolTip(tip)
                nlay.addWidget(b)
                self._nav_buttons[key] = b
                self._nav_group[key] = g or ""
                b.installEventFilter(self)

        self.status_chip = QLabel("")
        # 专属 objectName: 压在侧栏底色上, 用 LABEL_2_ON_SIDEBAR 的 QSS 规则
        # (theme.py), 浅色 4.7:1 / 深色 6.3:1; controller 只 setText, 不动
        self.status_chip.setObjectName("StatusChip")
        self.status_chip.setWordWrap(True)
        self.status_chip.setAlignment(Qt.AlignHCenter)
        lay.addWidget(self.status_chip)

        # 云端同步状态条(2026-12-19 RC1 反馈, app/ui/sync_task.py 最小接入):
        # 同步进后台时显示「正在同步到云端 37%」+ 细进度条, 点击回进度小窗;
        # 默认隐藏。仅创建与两个开关方法, 不动现有布局。
        from .sync_ui import SyncStatusBar
        self.sync_status = SyncStatusBar()
        lay.addWidget(self.sync_status)
        self.sync_status.setVisible(False)
        self._sync_status_task = None   # 当前占用状态条的任务(防旧收尾误藏)

        # 导航区上下淡出带: 放不下要滚时, 露半截的那一项看着像被压住
        # (150%缩放实测); 朝那一边还能滚就画一条渐变到侧栏底色的过渡带
        self.nav_scroll.viewport().installEventFilter(self)
        self.nav_scroll.verticalScrollBar().valueChanged.connect(
            lambda _v: self.nav_scroll.viewport().update())

        self.review_badge_btn = self._nav_buttons["review"]
        return side

    # ---------- B4: 矮窗口品牌区收紧 ----------
    def _apply_brand_compact(self, compact: bool):
        """B4(规格 11.2): 窗口高 < 700 时品牌区收紧为「小图标 + 名称」一行,
        隐藏副标题, 让约 3 个导航项回到可视区(导航区仍可滚动, 不改变现状
        的下限行为)。"""
        if getattr(self, "_brand_compact", None) == compact:
            return
        self._brand_compact = compact
        lay = self._brand_lay
        for w in (self._brand_logo, self._brand_title, self._brand_sub):
            lay.removeWidget(w)
        if self._brand_icon is not None:
            px = 30 if compact else 60
            self._brand_logo.setPixmap(self._brand_icon.pixmap(px, px))
        self._brand_logo.setVisible(self._brand_icon is not None)
        if compact:
            self._brand_sub.setVisible(False)
            self._brand_logo.setAlignment(Qt.AlignCenter)
            self._brand_title.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
            lay.addWidget(self._brand_logo, 0, 0, 1, 1, Qt.AlignVCenter)
            lay.addWidget(self._brand_title, 0, 1, 1, 1,
                          Qt.AlignVCenter | Qt.AlignLeft)
            lay.setColumnStretch(0, 0)
            lay.setColumnStretch(1, 1)
        else:
            self._brand_sub.setVisible(True)
            self._brand_logo.setAlignment(Qt.AlignHCenter)
            self._brand_title.setAlignment(Qt.AlignHCenter)
            self._brand_sub.setAlignment(Qt.AlignHCenter)
            lay.addWidget(self._brand_logo, 0, 0, 1, 2, Qt.AlignHCenter)
            lay.addWidget(self._brand_title, 1, 0, 1, 2, Qt.AlignHCenter)
            lay.addWidget(self._brand_sub, 2, 0, 1, 2, Qt.AlignHCenter)
            lay.setColumnStretch(0, 1)
            lay.setColumnStretch(1, 0)

    # ---------- 云端同步状态条(sync_task 最小接入, 2026-12-19) ----------
    def show_sync_status(self, task):
        """同步任务转后台: 状态条接到任务进度并显示(任务对象自己发进度信号)。"""
        self._sync_status_task = task
        self.sync_status.setVisible(True)
        # 状态条占掉侧栏底部一截后, 当前选中的导航项可能被下缘压住半截
        # (150%缩放实测「设置」被压); 把它滚回完整可见(没有选中项就跳过)
        try:
            cur = next((b for b in self._nav_buttons.values()
                        if b.isChecked()), None)
            if cur is not None:
                self._ensure_nav_visible(cur)
        except Exception:
            pass

    def hide_sync_status(self, task=None):
        """同步结束(成功/失败/取消): 收起状态条。

        旧任务的结束回调可能在新任务开始后才执行(finished 信号排队)——
        报上 task 身份, 只有没人认领(收尾兜底)或正是占用者时才真的藏,
        不许把新任务刚显示的状态条误藏掉。"""
        if task is not None and getattr(self, "_sync_status_task",
                                        None) is not task:
            return
        self._sync_status_task = None
        self.sync_status.setVisible(False)

    def _paint_nav_fades(self, vp):
        """导航区顶/底淡出带: 各画一条从侧栏底色渐变到透明的窄带。"""
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
        sb = self.nav_scroll.verticalScrollBar()
        h = 22
        base = QColor(theme.SIDEBAR_BG)
        p = QPainter(vp)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(Qt.PenStyle.NoPen))
        if sb.value() > sb.minimum():
            g = QLinearGradient(0, 0, 0, h)
            c0, c1 = QColor(base), QColor(base)
            c0.setAlpha(255)
            c1.setAlpha(0)
            g.setColorAt(0.0, c0)
            g.setColorAt(1.0, c1)
            p.setBrush(g)
            p.drawRect(QRectF(0, 0, vp.width(), h))
        if sb.value() < sb.maximum():
            g = QLinearGradient(0, vp.height() - h, 0, vp.height())
            c0, c1 = QColor(base), QColor(base)
            c0.setAlpha(0)
            c1.setAlpha(255)
            g.setColorAt(0.0, c0)
            g.setColorAt(1.0, c1)
            p.setBrush(g)
            p.drawRect(QRectF(0, vp.height() - h, vp.width(), h))
        p.end()

    # ---------- 侧栏滚动 ----------
    def _nav_item_visible(self, btn) -> bool:
        """导航项完整落在滚动视口内（不含额外的淡出带余量）。"""
        vp = self.nav_scroll.viewport()
        top = btn.mapTo(vp, btn.rect().topLeft()).y()
        bot = btn.mapTo(vp, btn.rect().bottomRight()).y()
        return top >= 0 and bot <= vp.height()

    def _ensure_nav_visible(self, btn):
        """把导航项滚入可视区，且不让视口上缘停在导航项中间(P2-1)。

        `QScrollArea.ensureWidgetVisible` 只滚最小距离：矮窗口/150%下
        有时只滚十几像素，把首项「首页」顶部笔画裁掉（观感「自贝」）。
        这里滚完把上缘吸附到导航项边界：先试该被切项顶部（首项即 0），
        选中项仍完整可见就停；否则把该项整体滚出上缘，绝不露半截。"""
        self.nav_scroll.ensureWidgetVisible(btn, 0, 8)
        sb = self.nav_scroll.verticalScrollBar()
        v = sb.value()
        if v <= sb.minimum():
            return
        vp = self.nav_scroll.viewport()
        host = self.nav_scroll.widget()
        crossing = None
        for b in self._nav_buttons.values():
            if self._nav_lay.indexOf(b) < 0 or not b.isVisible():
                continue
            top = b.mapTo(vp, b.rect().topLeft()).y()
            bot = b.mapTo(vp, b.rect().bottomRight()).y()
            if top < 0 < bot:
                crossing = b
                break
        if crossing is None:
            return
        item_top = crossing.mapTo(host, crossing.rect().topLeft()).y()
        sb.setValue(item_top)
        if self._nav_item_visible(btn):
            return
        sb.setValue(item_top + crossing.height())
        if not self._nav_item_visible(btn):
            sb.setValue(v)

    # ---------- 行为 ----------
    def switch_to(self, key: str):
        # 旧键映射(UI重设计c5): 成就页已并入生涯页, 旧调用/--open-page
        # stats 继续可用
        if key == "stats":
            key = "life"
        # 离开当前页的清理钩子(如鸟种页停掉后台缩略图任务, 释放线程池
        # 与磁盘给即将到来的重页——2026-10-31地图首切卡顿治理的一环)
        old = self.stack.currentWidget()
        if old is not None and old is not self.pages.get(key):
            hook = getattr(old, "on_page_hidden", None)
            if callable(hook):
                hook()
        if key == "map" and self.pages["map"] is None:
            self.pages["map"] = map_page.MapPage(self.lib, self)
            self.stack.addWidget(self.pages["map"])
        if self.pages.get(key) is None:
            # 非页面动作项(help/示例库/查重取舍——正常在_nav_click已被拦截,
            # 这里兜底: 不切页不记last_page, 否则setCurrentWidget(None)崩)
            return
        for k, b in self._nav_buttons.items():
            b.setChecked(k == key)
        # 选中的导航项滚入可视范围(侧栏放不下要滚时, 否则当前页对应的
        # 那一项可能被淡出带盖住半截——150%缩放实测)
        btn = self._nav_buttons.get(key)
        if btn is not None:
            self._ensure_nav_visible(btn)
        # 离开时间线时退出多选模式(用户预期: 切页回来=浏览状态)
        if key != "timeline":
            tl = self.pages.get("timeline")
            if tl is not None and getattr(tl, "_select_mode", False):
                tl._toggle_select()
        self.stack.setCurrentWidget(self.pages[key])
        page = self.pages[key]
        if page is not None and hasattr(page, "refresh"):
            page.refresh()
        # 启动页记忆(WP-Q1): 顶层页面切换成功后写入(子页面态不单独记);
        # 动作项(help/示例库/查重取舍)不是页面, 不写
        if self.pages.get(key) is not None:
            self.lib.set_setting("last_page", key)

    def _refresh_pages(self):
        # 后台任务(导入线程/识别worker)运行中: 跳过重型页refresh,
        # 防与写库抢锁导致UI假死(用户实测: 导入完挂点后切页卡死)
        imp = self.pages.get("import")
        importing = imp is not None and imp.import_thread is not None             and imp.import_thread.isRunning()
        recognizing = self._ctl.worker is not None and self._ctl.worker.isRunning()
        skip = set()
        if importing:
            skip |= {"timeline", "species", "life", "review"}
        if recognizing:
            skip |= {"timeline", "review"}
        self._ctl._skipped_pages = (skip if skip else getattr(self._ctl, "_skipped_pages", set()) & set())
        # 只刷当前可见页(2026-12-13 待复核性能): 切页时 switch_to 本来就会
        # refresh 目标页, 隐藏页的整页重算纯属浪费——6000 张库实测, 一次
        # 待复核「确认」里 8 个隐藏页合计重算约 1.6~2s(时间线单独就 1.6s)。
        # 页面自己刚做过增量更新的, 用 _skip_next_refresh 标记跳过(否则整页
        # 重建会把增量更新的收益抵消掉)。
        cur_widget = self.stack.currentWidget()
        for key, page in self.pages.items():
            if page is None or key == "settings" or page is not cur_widget:
                continue
            if getattr(page, "_skip_next_refresh", False):
                page._skip_next_refresh = False
                continue
            if key in skip:
                continue
            if hasattr(page, "refresh"):
                page.refresh()
        # 待复核角标: 统一走 review_pending_sql 口径(全 rank), 按照片数计
        n = self.lib.review_pending_counts()["photos"]
        self.review_badge_btn.setText(t("待复核", "Pending review") + (f"  ● {n}" if n else ""))
        # 待定角标(WP-Q2): 时间线导航项, 照「待复核 ● N」同款写法
        n_pend = self.lib.conn.execute(
            "SELECT COUNT(*) FROM photos WHERE pick='pending'").fetchone()[0]
        tl_btn = self._nav_buttons.get("timeline")
        if tl_btn is not None:
            tl_btn.setText(t("时间线", "Timeline")
                           + (f"  ● {n_pend}" if n_pend else ""))
            tl_btn.setToolTip(t(f"{n_pend} 张照片标了待定",
                                f"{n_pend} photos marked as pending")
                              if n_pend else "")
        self._update_status()
        self._ctl.wake_video_queue()   # ⑬新视频入队补时长/缩略图

    # ---- 帮助与筛选跳转(WP-Q4/Q2 公开接口) ----
    def show_help(self, chapter: str = ""):
        """使用指南对话框(非模态): 重复触发复用已开的那个。
        chapter 非空(WP-KEYS 设置页「申请方法详见使用说明」链接)时,
        新建或复用都切到标题含该关键字的第一章——新实例章节在构造时
        已加载, 可直接定位。"""
        from .help_dialog import HelpDialog
        from .window_registry import get_window_registry
        reg = get_window_registry()
        dlg = getattr(self, "_help_dlg", None)
        alive = False
        if dlg is not None:
            try:
                dlg.isVisible()
                alive = True
            except RuntimeError:
                alive = False
        if not alive:
            dlg = HelpDialog(self.lib, self)
            self._help_dlg = dlg
            try:
                dlg.destroyed.connect(
                    lambda *_: setattr(self, "_help_dlg", None))
            except Exception:
                pass
        # 保留旧语义：关闭后的隐藏实例仍可被再次 show_help 复用（不删除）；
        # 仅登记到统一注册表（主窗退出/整窗重建时统一关闭）。
        if not (reg.has("help") and reg.get("help") is dlg):
            reg.open_or_register(dlg, key="help", owner=self, category="A",
                                 delete_on_close=False)
        else:
            reg.present(dlg)
        if chapter:
            dlg.show_chapter_containing(chapter)

    def open_sample_library(self):
        """另起一个程序实例打开随包示例库(WP-SAMPLE): 以 --library 指向
        示例库目录, 当前实例与真实图库完全不动。便携版直接重启同一exe;
        源码运行用 -m app.main(cwd=项目根, 与启动脚本一致)。不等待。"""
        d = _sample_library_dir()
        if d is None:
            return
        import subprocess
        import sys
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--library", str(d)]
        else:
            cmd = [sys.executable, "-X", "utf8", "-m", "app.main",
                   "--library", str(d)]
        subprocess.Popen(cmd, cwd=str(proj_root()))

    def show_timeline_filtered(self, **kw):
        """公开接口: 切到时间线并套用筛选(首页待办卡/作品集页调用)。
        参数取值见 timeline.filters.set_filters; 页面没有该方法时只切页。
        跳转默认 reset=True: 先清掉其它筛选维度/鸟种胶囊/日聚焦, 只保留
        本次目标筛选(智能视图卡显示的是全库实时计数, 不能与旧筛选取交集
        导致空结果)。"""
        self.switch_to("timeline")
        tl = self.pages.get("timeline")
        fn = getattr(tl, "set_filters", None)
        if callable(fn):
            kw = dict(kw)
            kw.setdefault("reset", True)
            fn(**kw)

    def open_timeline_for_collection(self, cid: int, enter_select: bool = True):
        """P2-13 公开接口: 作品集详情「添加照片」→ 切到时间线、进入选择模式,
        并把目标作品集上下文记在 `tl._collection_add_target`(页面据此提示
        用户随后点「加入作品集…」加入本集)。"""
        self.switch_to("timeline")
        tl = self.pages.get("timeline")
        if tl is None:
            return
        if enter_select and not getattr(tl, "_select_mode", False):
            enter = getattr(tl, "_enter_select", None)
            if callable(enter):
                enter()
            else:
                toggle = getattr(tl, "_toggle_select", None)
                if callable(toggle):
                    toggle()
        try:
            tl._collection_add_target = cid
        except Exception:
            pass

    # ---- 拖拽转发(WP-Q5): 整窗接受图片/视频/文件夹, 转给导入页 ----
    # 后缀与导入页口径一致(import_page._pick_files + importer视频四种)
    _DROP_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif",
                  ".bmp", ".tif", ".tiff", ".dng", ".arw", ".cr2", ".cr3",
                  ".nef", ".raf", ".orf", ".rw2", ".pef", ".srw",
                  ".mp4", ".mov", ".avi", ".mkv")

    def _drop_local_paths(self, mime) -> list[str]:
        """拖拽事件mimeData里的本地路径(统一 / 分隔)。"""
        out = []
        for u in mime.urls():
            p = u.toLocalFile()
            if p:
                out.append(Path(p).as_posix())
        return out

    def _drop_acceptable(self, paths: list[str]) -> bool:
        """含受支持的图片/视频文件或文件夹就接受。"""
        for p in paths:
            fp = Path(p)
            if fp.is_dir() or fp.suffix.lower() in self._DROP_EXTS:
                return True
        return False

    def dragEnterEvent(self, e):
        if self._drop_acceptable(self._drop_local_paths(e.mimeData())):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        paths = self._drop_local_paths(e.mimeData())
        if not paths or not self._drop_acceptable(paths):
            e.ignore()
            return
        e.acceptProposedAction()
        self.switch_to("import")
        fn = getattr(self.pages.get("import"), "accept_dropped_paths", None)
        if callable(fn):
            fn(paths)               # WP-T 在导入页实现该方法
        else:                       # 该方法就绪前的兜底指引
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(
                self, t("拖拽导入", "Drag & drop import"),
                t("请到导入页选择文件夹",
                  "Please pick a folder on the Import page"))

    def _save_close_state(self):
        """状态记忆(WP-Q1): 几何/最大化 + 时间线筛选与地图视角落库（仅一次）。"""
        if self._close_state_saved:
            return
        self._close_state_saved = True
        self.lib.set_setting(
            "win_geometry", self.saveGeometry().toHex().data().decode("ascii"))
        self.lib.set_setting("win_max", "1" if self.isMaximized() else "0")
        tl = self.pages.get("timeline")
        if tl is not None and hasattr(tl, "on_page_hidden"):
            tl.on_page_hidden()     # 筛选值不等300ms防抖, 立即落库
        mp = self.pages.get("map")
        if mp is not None and hasattr(mp, "on_page_hidden"):
            mp.on_page_hidden()     # 地图视角存 map_view_<引擎>，并取消在飞搜索

    # ---------- V12 §3.9 统一退出流程 ----------
    @staticmethod
    def _format_stop_elapsed(elapsed: float) -> str:
        try:
            return f"{float(elapsed):.1f}s"
        except (TypeError, ValueError):
            return "0.0s"

    def _on_shutdown_progress(self, text: str, remaining: list, elapsed: float):
        if text:
            self.status_chip.setText(text)

    def _unsynced_exit_message(self, report: dict) -> str:
        """P1-07: 退出时未同步 Sidecar 的明确提示文案。"""
        dirty = report.get("dirty_left")
        err = report.get("flush_error") or ""
        n = "?" if dirty is None else str(dirty)
        return t(
            f"退出时仍有 {n} 个目录的 Sidecar 标注未能写回磁盘。\n\n"
            f"失败原因：{err or '目录不可写、文件损坏或磁盘离线'}\n\n"
            "未同步的 dirty 标记已保留，下次启动或再次运行可重试；"
            "不会把未同步状态当作成功。",
            f"At exit, Sidecar annotations for {n} folder(s) could not be "
            f"written.\n\nReason: {err or 'folder unwritable, file corrupt, or disk offline'}\n\n"
            "Dirty markers are kept so the next start or retry can sync them; "
            "this is not treated as success.")

    def _ask_unsynced_exit(self, report: dict) -> str:
        """提示用户选择重试写回或稍后处理并退出（测试可替换）。"""
        from PySide6.QtWidgets import QMessageBox
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(t("有未同步的 Sidecar 标注", "Unsynced Sidecar annotations"))
        box.setText(self._unsynced_exit_message(report))
        b_retry = box.addButton(t("重试写回", "Retry flush"),
                                QMessageBox.ButtonRole.AcceptRole)
        b_later = box.addButton(t("稍后处理并退出", "Exit and resolve later"),
                                QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(b_retry)
        box.exec()
        return "retry" if box.clickedButton() is b_retry else "later"

    def _on_shutdown_finished(self):
        if self._allow_close:
            return
        report = dict(getattr(self._ctl, "last_shutdown_report", {}) or {})
        dirty = report.get("dirty_left")
        needs_warn = (report.get("flush_ok") is False or dirty is None
                      or (isinstance(dirty, int) and dirty > 0))
        if needs_warn:
            action = self._ask_unsynced_exit(report)
            if action == "retry":
                try:
                    report = self._ctl.retry_sidecar_flush()
                except Exception as exc:
                    report = dict(report)
                    report["flush_ok"] = False
                    report["flush_error"] = str(exc)
                    report["flush_errors"] = [{"dir": "*", "error": str(exc)}]
                self._ctl.last_shutdown_report = report
                dirty2 = report.get("dirty_left")
                if report.get("flush_ok") is False or dirty2 is None \
                        or (isinstance(dirty2, int) and dirty2 > 0):
                    # 重试仍失败：再次明确提示（仅提供稍后处理路径，不冒充成功）
                    self._ask_unsynced_exit(report)
        self._allow_close = True
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self.close)

    def _build_timeout_box(self, remaining, elapsed):
        """构建超时对话框（列出仍在运行的 worker、已等待时长 + 三按钮）。"""
        from PySide6.QtWidgets import QMessageBox
        names = list(remaining or [])
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(t("正在退出", "Exiting"))
        box.setText(t(
            "后台任务尚未停止，暂时不能安全退出。\n\n"
            f"仍在运行：{'、'.join(names) if names else '—'}\n"
            f"已等待：{self._format_stop_elapsed(elapsed)}\n\n"
            "此时不会写入标注文件，也不会关闭数据库；"
            "继续等待可让任务安全结束。若选择强制退出，"
            "将在图库目录写独立退出标记，下次启动会自动对账恢复。",
            "Background tasks are still running; exiting is not safe yet.\n\n"
            f"Still running: {', '.join(names) if names else '—'}\n"
            f"Elapsed: {self._format_stop_elapsed(elapsed)}\n\n"
            "Sidecars are not flushed and the database is not closed while "
            "tasks run. Keep waiting to let them finish. Force exit writes "
            "an independent marker into the library folder, and the next "
            "startup will reconcile automatically."))
        b_cont = box.addButton(t("继续等待", "Keep waiting"),
                               QMessageBox.ButtonRole.AcceptRole)
        b_retry = box.addButton(t("重试等待", "Retry wait"),
                                QMessageBox.ButtonRole.ActionRole)
        b_force = box.addButton(t("强制退出", "Force exit"),
                                QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(b_cont)
        box.setEscapeButton(b_cont)
        return box, b_cont, b_retry, b_force

    def _ask_timeout_action(self, remaining, elapsed) -> str:
        """弹超时对话框并返回 'continue' | 'retry' | 'force'。测试可替换。"""
        box, b_cont, b_retry, b_force = self._build_timeout_box(remaining, elapsed)
        box.exec()
        clicked = box.clickedButton()
        if clicked is b_force:
            return "force"
        if clicked is b_retry:
            return "retry"
        return "continue"

    def _confirm_force_exit(self, remaining) -> bool:
        """强制退出二次确认（说明风险与下次启动自动对账）。测试可替换。"""
        from PySide6.QtWidgets import QMessageBox
        names = "、".join(remaining or [])
        ans = QMessageBox.question(
            self, t("确认强制退出", "Confirm force exit"),
            t(
                "强制退出会立即终止进程，不写入尚未落盘的标注，也不关闭数据库连接；"
                "程序会在图库目录写一个独立退出标记，下次启动时按启动恢复流程"
                "自动对账（可能提示人工处理未完成操作）。\n\n"
                f"仍在运行：{names or '—'}\n\n确定要强制退出吗？",
                "Force exit terminates the process immediately without "
                "flushing pending sidecars or closing database connections. "
                "An independent exit marker will be written to the library "
                "folder so the next startup can reconcile automatically "
                "(unfinished operations may require manual attention).\n\n"
                f"Still running: {names or '—'}\n\nForce exit now?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        return ans == QMessageBox.StandardButton.Yes

    def _show_marker_write_failed(self, err: str):
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.warning(
            self, t("无法写入退出标记", "Cannot write exit marker"),
            t("无法写入退出标记，为保护数据请等待后台任务结束后再关闭。\n\n"
              f"原因：{err}",
              "Cannot write the exit marker. To protect your data, please "
              "wait for background tasks to finish before closing.\n\n"
              f"Reason: {err}"))

    def _on_shutdown_timeout(self, remaining, elapsed):
        """超时对话框流程：继续等待 / 重试等待 / 强制退出（仅确认后）。"""
        if self._allow_close:
            return
        ctl = self._ctl
        names = list(remaining or [])
        wait_elapsed = float(elapsed or 0.0)
        while True:
            action = self._ask_timeout_action(names, wait_elapsed)
            if action == "retry":
                ctl.retry_waiting()
                return
            if action == "force":
                if not self._confirm_force_exit(names):
                    continue        # 回到等待对话框（不退出）
                ok, err = ctl.force_exit(names)
                if ok:
                    return          # 生产路径 os._exit(1) 已终止进程
                # 标记写入失败：保守策略，不强制退出，提示后回到等待对话框
                self._show_marker_write_failed(err)
                names = ctl.remaining_names() or names
                wait_elapsed = ctl.shutdown_elapsed()
                if not names:
                    ctl.continue_waiting()
                    return
                continue
            ctl.continue_waiting()
            return

    def _close_sync_windows(self):
        """放行关闭前收掉云端同步的属主小窗(结果窗/进度窗)。

        两个小窗都挂主窗口名下(有属主的顶层窗不拦
        quitOnLastWindowClosed, 2026-12-19 验收补), 但主窗口既然关了
        就不该留着孤窗——Qt 不会因父窗口 hide 自动收起这类子顶层窗,
        这里显式关掉。幂等、容忍已销毁。"""
        for attr in ("_sync_result_win", "_sync_progress_win"):
            try:
                w = getattr(self, attr, None)
                if w is not None:
                    w.close()
            except RuntimeError:
                pass

    def closeEvent(self, e):
        """V12 §3.9: 先拦截关闭，全部后台 worker 停止后才 flush/关库放行。"""
        if self._allow_close:
            self._close_sync_windows()
            super().closeEvent(e)
            return
        ctl = self._ctl
        if ctl.is_shutdown_completed():
            self._allow_close = True
            self._close_sync_windows()
            super().closeEvent(e)
            return
        if self._closing_started or ctl.is_shutting_down():
            e.ignore()          # 退出中：不允许重复关闭打断等待/对话框
            return
        # 窗口专项：先关闭所有注册表中的独立工作窗口（在 flush/关库前），
        # 清空其引用并避免孤儿窗口在 DB 关闭后继续访问。
        from .window_registry import get_window_registry
        get_window_registry().close_all(owner=self)
        self._save_close_state()
        self._closing_started = True
        res = ctl.begin_shutdown()
        if res == "done":
            # 无后台 worker：同步完成 flush+关连接，直接放行
            self._allow_close = True
            self._close_sync_windows()
            super().closeEvent(e)
            return
        e.ignore()


    def open_species(self, code: str):
        """从时间线/每日一鸟跳转到鸟种详情。"""
        self.switch_to('species')
        self.pages['species']._open_detail(code)


