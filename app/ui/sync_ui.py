# -*- coding: utf-8 -*-
"""云端同步的界面件(2026-12-19): 「同步到云端」从模态进度框改为
非模态独立小窗 + 侧栏状态条(RC1 用户反馈: 同步期间整个软件被
WindowModal 进度框阻断、取消要等建站结束才生效)。

· SyncProgressWindow: 普通顶层小窗(绝不设 WindowModal/ApplicationModal),
  阶段说明 + 0-100 进度条 + 「后台运行」/「取消」; 点标题栏关闭 = 后台
  运行(不取消)。
· SyncStatusBar: 主窗口侧栏底部的状态条——一行文字(「正在同步到云端
  37%」+ 当前阶段)加一条细进度条, 鼠标手型, 点击发 request_show 信号
  (把进度小窗找回来)。
· SyncResultWindow: 同步成功的非模态详细结果窗(2026-12-19 验收补)——
  只读汇总 + 「打开网页」「关闭」, 通知气泡装不下的长正文放这里。

配色取 app.theme(运行期读属性, 深浅主题都按当前值取——本模块在主题
切换后重建窗口即可, 与 NotifyPopup 同款写法)。线程安全: 两个控件只
在界面线程被更新(见 sync_task.py 的信号约定), 后台线程绝不碰控件。
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontMetrics
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QProgressBar,
                               QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from .. import theme
from ..i18n import t


def _prog_bg() -> str:
    """细进度条的轨道底色: PROG_BG 没有模块级常量(apply_theme 只导出
    部分色), 从运行期调色板取——深浅主题各自正确。"""
    c = getattr(theme, "_current", None)
    return (c or {}).get("PROG_BG") or getattr(theme, "SEP", "#888888")


class SyncProgressWindow(QWidget):
    """非模态同步进度小窗(有属主的顶层窗, 不抢断主窗口)。

    属主 = 主窗口: 不计入 quitOnLastWindowClosed(否则主窗口关了进程
    不退, 验收发现), 且不设任何 Modality; Qt.Window 旗标保持独立
    外观(自带标题栏、可独立移动), 仍浮在主窗口之上、随其最小化。"""

    cancel_requested = Signal()      # 点「取消」(任务据此设取消事件)
    background_requested = Signal()  # 点「后台运行」/关闭钮(小窗收起→状态条)

    def __init__(self, parent=None):
        super().__init__(parent)     # 有属主的顶层窗; 模态永不设置
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setWindowTitle(t("同步到云端", "Sync to cloud"))
        self.setMinimumWidth(430)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)
        self._stage = QLabel(t("正在准备同步…", "Preparing sync…"))
        self._stage.setWordWrap(True)
        self._stage.setTextFormat(Qt.TextFormat.PlainText)
        theme.set_inline_style(self._stage,
            f"color:{theme.LABEL};font-size:{theme.fpx(13)}px;background:transparent;")
        lay.addWidget(self._stage)
        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setValue(0)
        self._bar.setTextVisible(False)
        lay.addWidget(self._bar)
        row = QHBoxLayout()
        row.addStretch(1)
        self._bg_btn = QPushButton(t("后台运行", "Run in background"))
        self._cancel_btn = QPushButton(t("取消", "Cancel"))
        for b in (self._bg_btn, self._cancel_btn):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            row.addWidget(b)
        lay.addLayout(row)
        self._bg_btn.clicked.connect(self._go_background)
        self._cancel_btn.clicked.connect(
            lambda: self.cancel_requested.emit())

    # ---------- 更新(仅界面线程调用, 由 sync_task 经 Qt 信号驱动) ----------
    def set_progress(self, pct: int, text: str):
        self._bar.setValue(max(0, min(int(pct), 100)))
        self._stage.setText(text or "")

    def set_cancelling(self):
        """已请求取消: 界面立刻给反馈(真正停下要等下一个安全边界)。"""
        self._stage.setText(t("正在取消…", "Cancelling…"))
        self._cancel_btn.setEnabled(False)

    # ---------- 关闭钮 = 后台运行(不取消) ----------
    def showEvent(self, e):
        # 内联配色按当前主题重取(全局QSS随 apply_theme 自动更新,
        # 内联的几处颜色在每次显示时重设, 深浅主题都可读)
        theme.set_inline_style(self._stage,
            f"color:{theme.LABEL};font-size:{theme.fpx(13)}px;background:transparent;")
        super().showEvent(e)

    def closeEvent(self, e):
        # RC1 反馈: 点窗口关闭 ≠ 取消, 等同「后台运行」
        e.ignore()
        self._go_background()

    def _go_background(self):
        self.hide()
        self.background_requested.emit()

    def bring_to_front(self):
        self.show()
        self.raise_()
        self.activateWindow()


class SyncStatusBar(QWidget):
    """侧栏底部的同步状态条: 一行文字 + 细进度条, 点击回到进度小窗。"""

    request_show = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 8)
        lay.setSpacing(4)
        self._lab = QLabel("")
        self._lab.setTextFormat(Qt.TextFormat.PlainText)
        theme.set_inline_style(self._lab,
            f"color:{theme.LABEL_2};font-size:{theme.fpx(12)}px;background:transparent;")
        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setValue(0)
        self._bar.setTextVisible(False)
        # 侧栏里的细进度条(全局 QSS 是 10px, 这里压成 3px)
        self._bar.setFixedHeight(3)
        self._bar.setStyleSheet(
            f"QProgressBar{{background:{_prog_bg()};border:none;"
            "border-radius:1px;}"
            f"QProgressBar::chunk{{background:{theme.BLUE};"
            "border-radius:1px;}")
        lay.addWidget(self._lab)
        lay.addWidget(self._bar)
        # 子控件不吃鼠标事件: 整条状态条统一收点击(父控件发 request_show)
        for ch in (self._lab, self._bar):
            ch.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    # ---------- 更新(仅界面线程调用) ----------
    def showEvent(self, e):
        self._apply_style()
        super().showEvent(e)

    def _apply_style(self):
        theme.set_inline_style(self._lab,
            f"color:{theme.LABEL_2};font-size:{theme.fpx(12)}px;background:transparent;")
        self._bar.setStyleSheet(
            f"QProgressBar{{background:{_prog_bg()};border:none;"
            "border-radius:1px;}"
            f"QProgressBar::chunk{{background:{theme.BLUE};"
            "border-radius:1px;}")

    def set_progress(self, pct: int, text: str):
        self._bar.setValue(max(0, min(int(pct), 100)))
        full = f"{t('正在同步到云端', 'Syncing to cloud')} {int(pct)}% · {text or ''}"
        w = self._lab.width() or 160
        fm = QFontMetrics(self._lab.font())
        self._lab.setText(fm.elidedText(full, Qt.TextElideMode.ElideRight, w))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.request_show.emit()
        super().mousePressEvent(e)


class SyncResultWindow(QWidget):
    """同步成功的详细结果窗(非模态, 2026-12-19 验收补): 旧模态框的
    详细汇总(正式网址/本次部署/因待定·拒绝·低星未上站张数/低置信
    提示/离线提示)不能丢——但十秒自动消失的通知气泡装不下这么长的
    正文, 故用只读小窗承载: 文本区放不下时内部滚动(不裁切), 配
    「打开网页」「关闭」两个按钮; 绝不设任何 Modality, 不阻断主窗口。
    通知气泡照旧只弹「已同步到云端」+「打开网页」短句。

    属主 = 主窗口(2026-12-19 验收补): 不计入 quitOnLastWindowClosed
    (否则它开着时关主窗口进程不退), 不设任何 Modality, Qt.Window 旗标
    保持独立外观顶层窗、浮在主窗口之上, 随属主销毁而销毁。"""

    def __init__(self, body: str, url: str, parent=None):
        super().__init__(parent)     # 有属主的顶层窗; 模态永不设置
        self.setWindowFlag(Qt.WindowType.Window, True)
        self._url = url or ""
        self.setWindowTitle(t("同步完成", "Sync complete"))
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        self._lab = QLabel(body)
        self._lab.setWordWrap(True)
        self._lab.setTextFormat(Qt.TextFormat.PlainText)
        self._lab.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        # 长文放不下时文本区内部滚动, 窗口本身不无限高(不裁切不撑爆屏幕)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setMaximumHeight(420)
        scroll.setWidget(self._lab)
        lay.addWidget(scroll, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self._open_btn = QPushButton(t("打开网页", "Open site"))
        self._open_btn.setObjectName("Primary")
        self._close_btn = QPushButton(t("关闭", "Close"))
        for b in (self._open_btn, self._close_btn):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            row.addWidget(b)
        lay.addLayout(row)
        self._open_btn.clicked.connect(self._open_site)
        self._close_btn.clicked.connect(self.close)
        self._apply_style()   # 建好就上色定字号: 后面按真实字体算正文高度

    # ---------- 展示 ----------
    def showEvent(self, e):
        # 内联配色按当前主题重取(与进度小窗同款, 深浅主题都可读)
        self._apply_style()
        super().showEvent(e)

    def _apply_style(self):
        theme.set_inline_style(self._lab,
            f"color:{theme.LABEL};font-size:{theme.fpx(13)}px;background:transparent;")

    def place_over(self, anchor):
        """贴锚点窗口(主窗口)内右下角摆放, 夹在屏幕可见范围内。

        高度按正文真实需要算: wordWrap 的 QLabel 在首次布局前
        heightForWidth 不准, 直接 adjustSize 会把窗压矮(深色 x100
        实测正文少了最后 5 行)——这里按标签 heightForWidth 显式定高
        (上限封顶, 再放不下时文本区内部滚动兜底)。"""
        w = None
        try:
            if anchor is not None:
                w = anchor.window()
        except (AttributeError, RuntimeError):
            w = None
        from PySide6.QtWidgets import QApplication
        if isinstance(w, QWidget) and w.isVisible():
            scr = w.screen().availableGeometry()
            geo = w.geometry()
        else:
            scr = QApplication.primaryScreen().availableGeometry()
            geo = scr
        vw = max(self.minimumWidth() - 40, 200)   # 文本视口宽(边距+滚动余量)
        need = self._lab.heightForWidth(vw)
        h = (int(need) + 110) if need and need > 0 \
            else self.sizeHint().height()
        self.resize(self.minimumWidth(), max(240, min(h, 520)))
        x = max(scr.left() + 8, min(geo.right() - self.width() - 16,
                                    scr.right() - self.width() - 8))
        y = max(scr.top() + 8, min(geo.bottom() - self.height() - 16,
                                   scr.bottom() - self.height() - 8))
        self.move(x, y)

    def settle_height(self):
        """显示后再校一次高度: 布局落定后的文本视口宽才是真实换行宽度,
        以 label.heightForWidth(实际宽) 为准把窗补足(仍封顶 520,
        再放不下由文本区内部滚动兜底)。place_over 之后的二次校正。"""
        vw = max(self._lab.width(), 200)
        need = self._lab.heightForWidth(vw)
        if not need or need <= 0:
            return
        chrome = max(self.height() - (self._lab.height() or 0), 110)
        h = max(240, min(int(need) + int(chrome), 520))
        if h != self.height():
            self.resize(self.width(), h)
            # 补高后仍要夹在屏幕内(下缘可能越界)
            scr = self.screen().availableGeometry()
            y = max(scr.top() + 8,
                    min(self.y(), scr.bottom() - self.height() - 8))
            self.move(self.x(), y)

    def _open_site(self):
        if self._url:
            QDesktopServices.openUrl(QUrl(self._url))
        self.close()
