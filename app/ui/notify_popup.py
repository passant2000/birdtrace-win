# -*- coding: utf-8 -*-
"""通知弹窗(TL1, 2026-12-13): 重要结果(识别收尾等)的额外提醒——无边框
小窗贴在主窗口内右下角, 不抢焦点(WA_ShowWithoutActivating + 不接收
焦点, 用户正在按的快捷键照常有效), 淡入淡出; 没有动作按钮时 ms 毫秒
后自动关, 有按钮时最长停 10 秒, 点按钮执行 action_fn 并关闭; 点别处
关闭; 同时最多叠 3 条, 多了关最早的。侧栏状态栏里原有的提示文字照常
保留, 弹窗与侧栏并存(用户 2026-12-13 拍板)。配色取 app.theme。"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QPropertyAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)

from .. import theme

MARGIN = 16            # 距主窗口右下角的留白
GAP = 10               # 多条弹出之间的间距
POPUP_W = 400          # 文字区最大宽度(再多就换行)
MAX_STACK = 3          # 同时最多叠几条
WITH_ACTION_MS = 10000 # 带动作按钮时的最长停留
FADE_MS = 150          # 淡入淡出时长


class _OutsideCloser(QObject):
    """应用级鼠标按下监视: 点在所有弹窗之外→全部关闭(点弹窗本身不动,
    点动作按钮走按钮自己的槽)。只观察不消费, 点击照常送达原控件。"""

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.MouseButtonPress:
            try:
                alive = [p for p in NotifyPopup._alive if p.isVisible()]
            except RuntimeError:
                return False
            if alive:
                gpos = ev.globalPosition().toPoint()
                if not any(p.geometry().contains(gpos) for p in alive):
                    for p in alive:
                        p.close_now()
        return False


_closer: _OutsideCloser | None = None


def _install_closer():
    global _closer
    if _closer is None:
        _closer = _OutsideCloser()
        QApplication.instance().installEventFilter(_closer)


class NotifyPopup(QWidget):
    # 当前存活的弹窗(旧→新); show 为类静态入口(契约签名), 实例显隐
    # 一律走 setVisible, 避免与 QWidget.show 撞名
    _alive: list = []

    def __init__(self):
        super().__init__(None)      # 顶层独立小窗; parent 只用于定位
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._parent_ref = None     # 定位锚(parent), 不持有所有权
        self._closing = False       # 防淡出期间重复触发
        self._anim = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._auto_close)

    # ---------- 组装 ----------
    def _build(self, text: str, action_text: str | None, action_fn):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)
        lab = QLabel(text)
        lab.setWordWrap(True)
        lab.setTextFormat(Qt.TextFormat.PlainText)
        lab.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        theme.set_inline_style(lab, f"color:{theme.LABEL};font-size:{theme.fpx(13)}px;"
                          "background:transparent;")
        lab.setMaximumWidth(POPUP_W)
        lay.addWidget(lab)
        if action_text and action_fn is not None:
            row = QHBoxLayout()
            row.addStretch(1)
            btn = QPushButton(action_text)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setAutoDefault(False)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            theme.set_inline_style(btn,
                f"QPushButton{{background:{theme.BLUE};color:white;border:none;"
                f"border-radius:8px;padding:5px 16px;font-size:{theme.fpx(13)}px;"
                "font-weight:600;}"
                f"QPushButton:hover{{background:{theme.BLUE};}}")
            btn.clicked.connect(self._action_clicked)
            self._action_fn = action_fn
            row.addWidget(btn)
            lay.addLayout(row)
        self.adjustSize()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(0.5, 0.5, self.width() - 1.0,
                            self.height() - 1.0, 12, 12)
        p.fillPath(path, QColor(theme.CARD))
        p.setPen(QColor(theme.SEP))     # 描边: CARD_BORDER 是 QSS 串, QColor 不认
        p.drawPath(path)

    # ---------- 静态入口(接口契约, 签名不得更改) ----------
    @staticmethod
    def show(parent, text: str, action_text: str | None = None,
             action_fn=None, ms: int = 6000) -> None:
        """弹一条通知: parent 用于定位(主窗口或任意控件, 取其顶层窗口);
        有 action_text/action_fn 时最长停 10 秒, 否则 ms 毫秒后自动关。"""
        NotifyPopup._prune()
        pop = NotifyPopup()
        pop._parent_ref = parent
        pop._build(text, action_text, action_fn)
        pop._timeout_ms = ms if action_fn is None else WITH_ACTION_MS
        # 叠加上限: 多了立刻关最早的(不占动画与计时器)
        while len(NotifyPopup._alive) >= MAX_STACK:
            NotifyPopup._alive[0].close_now()
        NotifyPopup._alive.append(pop)
        _install_closer()
        pop.setWindowOpacity(0.0)
        NotifyPopup._relayout()     # 显示前先放到位, 不闪默认位置
        pop.setVisible(True)        # 不激活(WA_ShowWithoutActivating)
        pop._fade(True)
        pop._timer.start(pop._timeout_ms)

    # ---------- 定位 ----------
    @staticmethod
    def _prune():
        alive = []
        for p in NotifyPopup._alive:
            try:
                p.isVisible()       # 仅探活: 已被外部销毁的挤出去
                alive.append(p)
            except RuntimeError:
                pass
        NotifyPopup._alive = alive

    @staticmethod
    def _anchor_of(parent):
        w = None
        try:
            if parent is not None:
                w = parent.window()
        except (AttributeError, RuntimeError):
            w = None
        if not isinstance(w, QWidget) or not w.isVisible():
            w = QApplication.activeWindow()
        return w if isinstance(w, QWidget) and w.isVisible() else None

    @staticmethod
    def _relayout():
        """按旧→新自上而下重排: 最新的贴主窗口内右下角, 其余往上叠;
        一律夹在屏幕可见范围内(主窗口被挤出屏幕/贴边时不丢弹窗)。"""
        NotifyPopup._prune()
        if not NotifyPopup._alive:
            return
        anchor = NotifyPopup._anchor_of(NotifyPopup._alive[-1]._parent_ref)
        if anchor is not None:
            geo = anchor.geometry()
            scr = anchor.screen().availableGeometry()
        else:
            scr = QApplication.primaryScreen().availableGeometry()
            geo = scr
        right = geo.right() - MARGIN
        bottom = geo.bottom() - MARGIN
        for pop in reversed(NotifyPopup._alive):
            pop.adjustSize()
            x = max(scr.left() + 8,
                    min(right - pop.width(), scr.right() - pop.width() - 8))
            y = max(scr.top() + 8,
                    min(bottom - pop.height(), scr.bottom() - pop.height() - 8))
            pop.move(x, y)
            bottom = y - GAP

    # ---------- 关闭 ----------
    def _action_clicked(self):
        fn = getattr(self, "_action_fn", None)
        self.close_now()
        if fn is not None:
            try:
                fn()
            except Exception:
                pass            # 动作出错不拖垮界面(与点击别处同待遇)

    def _auto_close(self):
        if self._closing:
            return
        self._closing = True
        self._fade(False, then=self.close_now)

    def close_now(self):
        """立即关闭(不淡出): 到时/点别处/叠满挤掉/动作已执行。"""
        self._timer.stop()
        try:
            if self in NotifyPopup._alive:
                NotifyPopup._alive.remove(self)
        except RuntimeError:
            pass
        self.setVisible(False)
        self.deleteLater()

    def _fade(self, show: bool, then=None):
        anim = QPropertyAnimation(self, b"windowOpacity", self)
        anim.setDuration(FADE_MS)
        anim.setStartValue(0.0 if show else self.windowOpacity())
        anim.setEndValue(1.0 if show else 0.0)
        if then is not None:
            anim.finished.connect(then)
        anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
        self._anim = anim        # 持引用防中途被回收
