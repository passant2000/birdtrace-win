# -*- coding: utf-8 -*-
"""iOS风格控件: 开关 / 分段控件 / 徽章 / 缩略图网格项。"""
from __future__ import annotations

from PySide6.QtCore import (QDate, QEasingCurve, QEvent, QPointF, Property,
                            QPropertyAnimation, QRectF, QSize, Qt, Signal,
                               QPoint, QRect)
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QCalendarWidget, QComboBox, QDialog,
                               QGridLayout, QHeaderView,
                               QFrame, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget, QLayout)

from . import theme
from ..i18n import t
from ..core.auto_rating import is_adoptable_suggestion


class ToggleSwitch(QWidget):
    """iOS样式开关。"""
    toggled = Signal(bool)

    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self._checked = checked
        self._pos = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.setFixedSize(51, 31)
        self.setCursor(Qt.PointingHandCursor)

    def isChecked(self):
        return self._checked

    def setChecked(self, v: bool, animate=True):
        if v == self._checked:
            return
        self._checked = v
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if v else 0.0)
        if animate:
            self._anim.start()
        else:
            self.setKnob(1.0 if v else 0.0)
        self.toggled.emit(v)

    def mousePressEvent(self, e):
        self.setChecked(not self._checked)

    def getKnob(self):
        return self._pos

    def setKnob(self, v):
        self._pos = v
        self.update()

    knob = Property(float, getKnob, setKnob)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        track = QColor(theme.BLUE) if self._checked else QColor(theme.TRACK_OFF)
        # 未选中时轨道随knob微亮, 选中时即BLUE
        p.setPen(Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 6
        x = 3 + self._pos * (r.width() - d - 6)
        # 旋钮四周留3px轨道 + 一圈极淡描边: 150%缩放下旋钮几乎撑满轨道,
        # 蓝底上看不出这是个"可以拨的圆钮"
        p.setBrush(QColor("white"))
        p.setPen(QPen(QColor(0, 0, 0, 38), 1))
        p.drawEllipse(QPointF(x + d / 2, r.height() / 2 + 0.5), d / 2, d / 2)
        p.end()


class SegmentedControl(QWidget):
    """iOS分段控件。

    stretch=True(默认): 各段平分可用宽度(窄面板里的版式/分辨率等, 同旧版
    行为); stretch=False: 只占内容自然宽、靠左——放在整页宽的行里(设置页
    语言/主题、生涯四Tab、导入方式)时, 几个两字词不再被拉开几百像素。
    选中块颜色=SEG_ON(放在白卡片上也能看见), 轨道=SEG_BG 由 paintEvent
    自绘——旧版选中块用 CARD, 在白卡片上和卡片同色, 选中态整个消失。
    注意setCurrent不发changed(既有坑), 初值手动对齐。"""
    changed = Signal(int)

    def __init__(self, items: list[str], current: int = 0, parent=None,
                 stretch: bool = True):
        super().__init__(parent)
        self.buttons: list[QPushButton] = []
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        for i, text in enumerate(items):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(30)
            b.clicked.connect(lambda _=False, idx=i: self._on_click(idx))
            lay.addWidget(b, 1 if stretch else 0)
            self.buttons.append(b)
        self.setCurrent(current)
        from PySide6.QtWidgets import QSizePolicy
        # 竖向固定高度: 同行有会折行的控件把行撑高时, 分段控件不会被拉成两行高
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding if stretch else QSizePolicy.Policy.Maximum,
            QSizePolicy.Policy.Fixed)
        if not stretch:
            from PySide6.QtWidgets import QSizePolicy
            self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        # 各段不许被布局压到比文字还窄: 压窄=文字被裁, 窄窗口下整个控件
        # 会塌成一颗空胶囊(2026-11-30审视: 860宽下档位控件只剩空壳)
        for b in self.buttons:
            b.ensurePolished()
            b.setMinimumWidth(b.sizeHint().width())

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.SEG_BG))
        p.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 10, 10)
        p.end()

    def _on_click(self, idx):
        self.setCurrent(idx)
        self.changed.emit(idx)

    def setCurrent(self, idx: int):
        for i, b in enumerate(self.buttons):
            b.setChecked(i == idx)
            if i == idx:
                b.setStyleSheet(
                    f"QPushButton{{background:{theme.SEG_ON};color:{theme.LABEL};font-weight:600;"
                    f"border:none;border-radius:8px;padding:5px 14px;}}")
            else:
                b.setStyleSheet(
                    f"QPushButton{{background:transparent;color:{theme.LABEL_2};"
                    f"border:none;border-radius:8px;padding:5px 14px;}}"
                    f"QPushButton:hover{{color:{theme.LABEL};}}")

    def currentIndex(self) -> int:
        for i, b in enumerate(self.buttons):
            if b.isChecked():
                return i
        return 0


def make_card(title: str | None = None) -> tuple[QFrame, QVBoxLayout]:
    """白色圆角卡片容器, 返回(卡片, 内容布局)。"""
    card = QFrame()
    card.setObjectName("Card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(18, 16, 18, 18)
    lay.setSpacing(12)
    if title:
        t = QLabel(title)
        t.setObjectName("CardTitle")
        lay.addWidget(t)
    return card, lay


def pick_button_style(on_token: str | None = None) -> str:
    """三态选片按钮(保留/待定/拒绝/清除)的统一内联样式(K1, 规格 5.4-b/12)。

    未选中 = 透明底 + SEP 描边、圆角 8、padding 3px 8px; 选中 =
    on_token(GREEN/ORANGE/RED 等模块色名)填充 + ON_ACCENT 深色字
    (原白字对比度只有 2.0~3.4)。on_token=None(「清除」)永远中性描边、
    不做选中填充——与 setCheckable(False) 配套。颜色在调用时读 theme
    模块常量, 主题切换后下一次 _sync 会拿到新值。
    查看器 _sync_pick_ui 与过片 _sync_mark_ui 都调它, 不再各写一份。
    """
    base = ("QPushButton{background:transparent;border:1px solid %s;"
            "border-radius:8px;padding:3px 8px;}" % theme.SEP)
    if not on_token:
        return base
    on = getattr(theme, on_token, theme.BLUE)
    return base + ("QPushButton:checked{color:%s;background:%s;"
                   "border:1px solid %s;}" % (theme.ON_ACCENT, on, on))


def make_star_bar(parent: QWidget | None = None, on_rate=None) -> tuple:
    """星条(K2, 规格 12): 5 个 #StarBtn 方框星按钮 + 「清星」, 一条横排。

    返回 (容器 QWidget, 星按钮列表[1..5 星], 清星按钮); on_rate(n) 在
    点击第 n 颗(1~5)或清星(0)时回调。查看器/过片/对比三处统一用,
    星按钮外观由全局 QSS 的 #StarBtn 规则给(未选 SEP 框灰星、悬停橙、
    选中金星金框)。"""
    w = QWidget(parent)
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(4)
    btns: list[QPushButton] = []
    for n in range(1, 6):
        b = QPushButton("★")
        b.setObjectName("StarBtn")
        b.setCheckable(True)
        b.setAutoDefault(False)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFixedSize(36, 32)
        b.setToolTip(t(f"{n} 星（快捷键 {n}）", f"{n} star (shortcut {n})"))
        b.setAccessibleName(b.toolTip())     # B18: 纯图标按钮配 accessibleName
        if on_rate is not None:
            b.clicked.connect(lambda _=False, _n=n: on_rate(_n))
        btns.append(b)
        h.addWidget(b)
    clear = QPushButton(t("清星", "Clear"))
    clear.setAutoDefault(False)
    clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    clear.setCursor(Qt.CursorShape.PointingHandCursor)
    clear.setToolTip(t("清除星级（快捷键 0）", "Clear rating (shortcut 0)"))
    clear.setAccessibleName(clear.toolTip())
    if on_rate is not None:
        clear.clicked.connect(lambda: on_rate(0))
    h.addWidget(clear)
    return w, btns, clear


def make_empty_state(title: str, desc: str | None = None,
                     action_text: str | None = None, action_fn=None,
                     card: bool = True) -> QWidget:
    """空态占位(K4, 规格 12): 居中标题 + 可选说明 + 可选单个动作按钮。

    card=True 包一张 #Card 圆角卡(页面/表格空态), 返回整体已居中的
    容器; card=False 裸排(过片对话框「都已完成」的大图占位页等自带
    底色的场合), 调用方自行决定摆放位置。需要多个动作按钮时调用方
    自己在返回布局里加(过片占位页的「继续处理 X (N)」)。"""
    inner = QWidget()
    v = QVBoxLayout(inner)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(8)
    title_lab = QLabel(title)
    title_lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
    # 不开 wordWrap: 折行标签的 sizeHint 与实际两行高度不一致, 在对齐
    # 摆放时第二行会被裁掉(2026-12-23 过片占位页实测); 文案短, 单行即可
    title_lab.setStyleSheet(f"color:{theme.LABEL};font-size:16px;"
                            "font-weight:600;background:transparent;")
    v.addWidget(title_lab)
    if desc:
        desc_lab = QLabel(desc)
        desc_lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        desc_lab.setStyleSheet(f"color:{theme.LABEL_2};font-size:13px;"
                               "background:transparent;")
        v.addWidget(desc_lab)
    if action_text and action_fn is not None:
        b = QPushButton(action_text)
        b.setAutoDefault(False)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(action_fn)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
    if not card:
        return inner
    card_w = QFrame()
    card_w.setObjectName("Card")
    cv = QVBoxLayout(card_w)
    cv.setContentsMargins(32, 28, 32, 28)
    cv.addWidget(inner)
    outer = QWidget()
    ov = QVBoxLayout(outer)
    ov.setContentsMargins(0, 0, 0, 0)
    ov.addStretch(1)
    row = QHBoxLayout()
    row.addStretch(1)
    row.addWidget(card_w)
    row.addStretch(1)
    ov.addLayout(row)
    ov.addStretch(1)
    return outer


class PageHeader(QWidget):
    """页面统一标题行(UI重设计c1): 大标题 + 可选副题 + 右侧动作区。
    收敛原先 8 页各自手写的 26px 标题(见各页面顶部)。
    动态计数用 set_title() 改文本; 动作按钮用 add_action() 塞右侧。

    窄窗口适配(2026-11-30审视): 动作区是可换行布局, "标题+动作"一行放不下
    时整条动作区自动折到标题下方(再放不下继续折行)。此前窄窗口下动作区
    控件被布局压扁, 文字成片被截。宽窗口下外观同旧版: 动作靠右一行。"""

    def __init__(self, title: str, subtitle: str | None = None, *,
                 subtitle_below: bool = False):
        super().__init__()
        self._lay = QGridLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setHorizontalSpacing(10)
        self._lay.setVerticalSpacing(10)
        self._sub_below = bool(subtitle_below)
        self.text_col = QVBoxLayout()
        self.text_col.setSpacing(2)
        self.title_label = QLabel(title)
        self.title_label.setStyleSheet(
            f"font-size:26px;font-weight:800;color:{theme.LABEL};"
            "background:transparent;")
        self.text_col.addWidget(self.title_label)
        self.subtitle_label: QLabel | None = None
        if subtitle:
            # 允许调用方传入现成 QLabel(如 ElideLabel)
            if isinstance(subtitle, QLabel):
                self.subtitle_label = subtitle
                self.subtitle_label.setObjectName("Hint")
            else:
                self.subtitle_label = QLabel(subtitle)
                self.subtitle_label.setObjectName("Hint")
            if self._sub_below:
                # R8: 长说明副标题独占标题/动作行下方一整行并自动换行,
                # 不在窄列里被截断也不挤高页头
                self.subtitle_label.setWordWrap(True)
                self._lay.addWidget(self.subtitle_label, 1, 0, 1, 2)
            else:
                self.text_col.addWidget(self.subtitle_label)
        self._lay.addLayout(self.text_col, 0, 0)
        self._lay.setColumnStretch(0, 1)
        # 动作区放在一个宿主widget里: 折行/不折行只搬动这个宿主在网格里的
        # 位置, 动作布局本身不动(子布局不能从父布局摘掉再加回去)
        self._actions_host = QWidget(self)
        self._actions = FlowLayout(self._actions_host, spacing=8,
                                   compact_hint=True)
        self._wrapped = False
        self._lay.addWidget(self._actions_host, 0, 1)
        self._sync_min()

    def _sync_min(self):
        # 标题不参与布局压缩(否则页面按钮挤过来会把文字截断);
        # 窗口极窄时折到下一行的是动作区, 标题始终完整
        self.title_label.setMinimumSize(self.title_label.sizeHint())
        self._relayout()

    def _need_single(self) -> int:
        """标题+动作排成一行所需的宽度。"""
        return (self.title_label.sizeHint().width() + 10
                + self._actions_host.sizeHint().width())

    def _relayout(self):
        # 还没显示(width()=0)时按"一行"摆, 首次resize再按真实宽度决定
        want = self.width() > 0 and self._need_single() > self.width()
        if want == self._wrapped:
            self._lay.invalidate()
            self.updateGeometry()
            return
        self._lay.removeWidget(self._actions_host)
        if self._sub_below and self.subtitle_label is not None:
            self._lay.removeWidget(self.subtitle_label)
        if want:
            self._lay.addWidget(self._actions_host, 1, 0, 1, 2)
            if self._sub_below and self.subtitle_label is not None:
                self._lay.addWidget(self.subtitle_label, 2, 0, 1, 2)
        else:
            self._lay.addWidget(self._actions_host, 0, 1)
            if self._sub_below and self.subtitle_label is not None:
                self._lay.addWidget(self.subtitle_label, 1, 0, 1, 2)
        self._wrapped = want
        self._lay.invalidate()
        self.updateGeometry()

    def minimumSizeHint(self) -> QSize:
        """最小宽只按"标题"与"最宽的一个动作控件"取大——动作区自己会折行,
        这样页面/窗口能缩到比"标题+动作一行"更窄。"""
        w = max(self.title_label.minimumWidth(),
                self._actions_host.minimumSizeHint().width())
        return QSize(w, self._lay.minimumSize().height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        want = self._need_single() > self.width()
        if want != self._wrapped:
            self._relayout()

    def event(self, e):
        if e.type() == QEvent.Type.LayoutRequest:
            # 动作区里某个控件的自然宽变了(按钮换文字/下拉加项): 子布局的
            # 宽度缓存不会自己重算, 这里发现不一致就让它重算。
            # 只在不一致时invalidate——每次都做会和LayoutRequest互相触发
            # 形成死循环
            try:
                if self._actions.sizeHint() != self._actions_host.sizeHint():
                    self._actions.invalidate()
            except RuntimeError:
                pass
        return super().event(e)

    def set_title(self, text: str):
        self.title_label.setText(text)
        self._sync_min()

    def set_subtitle(self, text: str):
        if self.subtitle_label is not None:
            self.subtitle_label.setText(text)

    def add_action(self, w: QWidget):
        """右侧动作区加入一个控件(按钮/下拉等), 从左到右排列。"""
        self._actions.addWidget(w)
        self._relayout()


class ElideLabel(QLabel):
    """放不下时末尾自动省略号的标签(普通QLabel放不下是硬裁半个字)。
    只支持纯文本; 完整文字进悬停提示。"""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._full = text
        # 水平方向允许被压到比文字窄(否则父布局会按整行文字给它留位置)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,
                           QSizePolicy.Policy.Preferred)

    def setText(self, text: str):
        self._full = text
        super().setText(text)
        self.setToolTip(text)

    def minimumSizeHint(self) -> QSize:
        s = super().minimumSizeHint()
        return QSize(0, s.height())

    def paintEvent(self, e):
        if self.sizeHint().width() <= self.width():
            return super().paintEvent(e)
        from PySide6.QtGui import QFontMetrics, QPainter
        p = QPainter(self)
        f = self.font()
        fm = QFontMetrics(f)
        txt = fm.elidedText(self._full, Qt.TextElideMode.ElideRight,
                            max(0, self.width()))
        p.setFont(f)
        # 颜色取palette: QSS里的color:在polish时会写进控件palette
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(self.rect(), int(self.alignment().value), txt)
        p.end()


class RoundedThumb(QWidget):
    """圆角缩略图: 整图可见(信纸式, 与照片网格同一规则)+FILL衬底+圆角裁切。
    cover=True 时改为中心裁切填满(封面用)。

    QLabel 贴图不会被自己的圆角背景裁到——首页最近导入/待复核/地图弹卡/
    作品集封面此前贴上去的图都是直角, 且首页与待复核是硬裁 4:3(鸟头可能
    被切掉, 与网格"整图可见"的规则不一致)。"""

    def __init__(self, size: QSize | int, cover: bool = False,
                 radius: float = 10.0, parent=None):
        super().__init__(parent)
        if isinstance(size, int):
            size = QSize(size, size)
        self._cover = cover
        self._radius = radius
        self._disp: QPixmap | None = None
        self.setFixedSize(size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def set_pixmap(self, pm: QPixmap | None):
        if pm is None or pm.isNull():
            self._disp = None
        elif self._cover:
            self._disp = pm.scaled(self.width(), self.height(),
                                   Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                   Qt.TransformationMode.SmoothTransformation)
        else:
            self._disp = pm.scaled(self.width(), self.height(),
                                   Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = QRectF(0, 0, self.width(), self.height())
        clip = QPainterPath()
        clip.addRoundedRect(rect, self._radius, self._radius)
        p.setClipPath(clip)
        p.fillRect(rect, QColor(theme.FILL))
        d = self._disp
        if d is not None:
            x = (self.width() - d.width()) / 2
            y = (self.height() - d.height()) / 2
            p.drawPixmap(QPointF(x, y), d)
        p.end()


def badge(text: str, color: str | None = None) -> QLabel:
    lb = QLabel(text)
    lb.setObjectName("Badge")
    if color:
        lb.setStyleSheet(f"color:white;background:{color};border-radius:9px;"
                         "font-size:12px;font-weight:700;padding:2px 8px;")
    lb.setAlignment(Qt.AlignCenter)
    return lb


class PhotoGridItem(QWidget):
    """缩略图网格项: 图片 + 角标(已导入/lifer) + 选中框。
    tile=缩略图边长(0.8.5档位, 默认120=历史尺寸; 标签/角标随tile缩放)。

    P2-4: 支持 tooltip、hover 高亮、键盘焦点(StrongFocus); 方向键 emit
    move_requested(dx,dy)(时间线网格接住做相邻格移动), Enter emit activated
    (时间线网格打开照片); 缩略图未生成时画占位图标而不是空白。"""

    activated = Signal()
    move_requested = Signal(int, int)   # dx, dy: -1/0/+1 (网格方向)

    def __init__(self, pixmap: QPixmap | None, label: str = "",
                 corner: str | None = None, parent=None, stack: int = 0,
                 tile: int = 120, stars: int = 0, pick: str = "",
                 auto_rating=None, tooltip: str = ""):
        super().__init__(parent)
        self.tile = max(48, int(tile))
        self.selected = False
        self.pixmap = pixmap
        self.label = label
        self.corner = corner
        self.stack = stack          # 连拍封面: 组内张数(≥2才画 ×N 角标)
        self.stars = stars          # 人工评分1~5(1.0冲刺①): 左上★
        self.pick = pick            # 选片三态(1.0冲刺⑨): keep/pending/reject
        self.auto_rating = auto_rating  # AI 建议星1~3(None=无/未评估)
        self._hover = False
        self._lh = max(18, round(self.tile / 6))    # 标签带高
        self.setFixedSize(self.tile, self.tile + self._lh)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if tooltip:
            self.setToolTip(tooltip)
        self._disp = self._scaled_disp()

    def _scaled_disp(self):
        """预缩放显示图(0.8.5: 信纸式**整图可见**——用户要Windows超大图标
        那种横竖图都不裁; 旧paintEvent每次重采样→只在set时做一次,
        传入更大缓存(如512)自动降到tile)。"""
        if self.pixmap and not self.pixmap.isNull():
            return self.pixmap.scaled(self.tile, self.tile,
                                      Qt.KeepAspectRatio,
                                      Qt.SmoothTransformation)
        return None

    def set_selected(self, v: bool):
        self.selected = v
        self.update()

    def set_pixmap(self, pixmap: QPixmap | None):
        """后台缩略图补齐后更新图片(异步加载场景)。"""
        self.pixmap = pixmap
        self._disp = self._scaled_disp()
        self.update()

    # ---------- P2-4: hover / 键盘焦点 / 方向键 / Enter ----------
    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.update()

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.activated.emit()
            event.accept()
            return
        moves = {
            Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
            Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1),
        }
        if key in moves:
            dx, dy = moves[key]
            self.move_requested.emit(dx, dy)
            event.accept()
            return
        super().keyPressEvent(event)

    def _paint_placeholder(self, p: QPainter, s: int):
        """缩略图还没生成/读不出时画一个淡色图片占位图标(不空白)。"""
        c = QColor(theme.LABEL_3)
        c.setAlpha(165)
        pen = QPen(c, max(1.5, s / 54))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        w = s * 0.42
        h = s * 0.30
        x = (s - w) / 2
        y = (s - h) / 2
        p.drawRoundedRect(QRectF(x, y, w, h), max(3.0, s * 0.05),
                          max(3.0, s * 0.05))
        r = max(2.0, s * 0.045)
        p.drawEllipse(QPointF(x + w * 0.72, y + h * 0.30), r, r)
        mp = QPainterPath()
        mp.moveTo(x + w * 0.10, y + h * 0.82)
        mp.lineTo(x + w * 0.36, y + h * 0.48)
        mp.lineTo(x + w * 0.54, y + h * 0.68)
        mp.lineTo(x + w * 0.70, y + h * 0.54)
        mp.lineTo(x + w * 0.90, y + h * 0.82)
        p.drawPath(mp)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        s = self.tile
        rect = QRectF(0, 0, s, s)
        path = QPainterPath()
        path.addRoundedRect(rect, 12, 12)
        p.setClipPath(path)
        # 信纸式整图可见(0.8.5用户实测: Windows超大图标式, 横图竖图都
        # 不裁切): 短边方向留主题底色, 照片完整居中
        # B9(规格 11.2): 信箱底色 FILL 偏亮(竖图两侧像灰板) → 页面底 BG
        p.fillRect(rect, QColor(theme.BG))
        if self._disp:
            p.drawPixmap(QPointF((s - self._disp.width()) / 2,
                                 (s - self._disp.height()) / 2), self._disp)
        else:
            self._paint_placeholder(p, s)
        p.setClipping(False)
        bh = max(20, s // 8)         # 角标胶囊高(随档位)
        if self.corner:
            p.setPen(Qt.NoPen)
            c = QColor(theme.LABEL_3) if self.corner == t("已导入", "Imported") \
                else QColor(theme.ORANGE)
            p.setBrush(c)
            f = QFont(self.font())
            f.setPointSize(max(7, s // 22))
            f.setBold(True)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(self.corner) + 14
            pr = QPainterPath()
            pr.addRoundedRect(QRectF(s - tw - 6, 6, tw, bh), bh / 2, bh / 2)
            p.drawPath(pr)
            # V07-③/硬规则3: 压在亮色填充上的文字用 ON_ACCENT 不用白字
            # (白字压 ORANGE 只有 2.06:1); 填充色本身不变(硬规则1①只豁免蓝)
            p.setPen(QColor(theme.ON_ACCENT))
            p.drawText(QRectF(s - tw - 6, 6, tw, bh), Qt.AlignCenter, self.corner)
        if self.stack and self.stack > 1:
            # 连拍封面角标(右下): 叠层小图标 + ×N (0.8-③)
            txt = f"❐ ×{self.stack}"
            f = QFont(self.font())
            f.setPointSize(max(7, s // 22))
            f.setBold(True)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(txt) + 14
            yb = s - bh - 6
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 150))
            pr = QPainterPath()
            pr.addRoundedRect(QRectF(s - tw - 6, yb, tw, bh), bh / 2, bh / 2)
            p.drawPath(pr)
            p.setPen(QColor("white"))
            p.drawText(QRectF(s - tw - 6, yb, tw, bh), Qt.AlignCenter, txt)
        if self.stars and self.stars > 0:
            # 人工星级角标(左上, 1.0冲刺①): 半透明黑胶囊+金星; 右上被
            # corner(已导入/lifer)占用, 左上空闲
            txt = "★" * min(5, int(self.stars))
            f = QFont(self.font())
            f.setPointSize(max(7, s // 22))
            f.setBold(True)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(txt) + 14
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 150))
            pr = QPainterPath()
            pr.addRoundedRect(QRectF(6, 6, tw, bh), bh / 2, bh / 2)
            p.drawPath(pr)
            p.setPen(QColor("#FFD60A"))
            p.drawText(QRectF(6, 6, tw, bh), Qt.AlignCenter, txt)
        if is_adoptable_suggestion(self.auto_rating, self.stars):
            # AI 建议星角标(左上, 人工星正下方): 空心灰星, 可采纳(1~3星且
            # 未人工评级)才显示; 采纳后 rating>0 自动隐藏
            txt = "☆" * int(self.auto_rating)
            f = QFont(self.font())
            f.setPointSize(max(7, s // 22))
            f.setBold(True)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(txt) + 14
            y = 6 + bh + 4 if (self.stars and self.stars > 0) else 6
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 150))
            pr = QPainterPath()
            pr.addRoundedRect(QRectF(6, y, tw, bh), bh / 2, bh / 2)
            p.drawPath(pr)
            p.setPen(QColor("#C7C7CC"))
            p.drawText(QRectF(6, y, tw, bh), Qt.AlignCenter, txt)
        if self.pick in ("keep", "pending", "reject"):
            # 选片三态(1.0冲刺⑨): 左下色点(保留绿/待定橙/拒绝红)+拒绝红框
            dot = {"keep": "#34C759", "pending": "#FF9F0A",
                   "reject": "#FF453A"}[self.pick]
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(dot))
            r = max(5, s // 24)
            p.drawEllipse(QRectF(6, s - r - 6, r, r))
            if self.pick == "reject":
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor("#FF453A"), 2))
                p.drawRoundedRect(QRectF(1, 1, s - 2, s - 2), 12, 12)
        if self.label:
            p.setPen(QColor(theme.LABEL_2))
            f = QFont(self.font())
            f.setPointSize(max(8, s // 20))
            p.setFont(f)
            p.drawText(QRectF(0, s + 1, s, self._lh - 2), Qt.AlignCenter,
                       p.fontMetrics().elidedText(self.label, Qt.ElideMiddle,
                                                  s - 2))
        if self.selected:
            pen = QPen(QColor(theme.BLUE), 2.5)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(1, 1, s - 2, s - 2), 12, 12)
        elif self.hasFocus():
            # 键盘焦点: 蓝色描边(比选中框略细, 与 hover 更亮) — 方向键移动
            # 后用户能看清当前落点
            pen = QPen(QColor(theme.BLUE), 2.0)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(1.5, 1.5, s - 3, s - 3), 11, 11)
        elif self._hover:
            hc = QColor(theme.BLUE)
            hc.setAlpha(135)
            pen = QPen(hc, 2.0)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(1.5, 1.5, s - 3, s - 3), 11, 11)
        p.end()


# ---------------- 面板自适应宽(0.8.6用户: 别按语言硬编码) ----------------
def panel_width_of(host: QWidget, lo: int = 320, hi: int = 520,
                   pad: int = 26) -> int:
    """信息面板宽度=内容sizeHint推导(文字/语言/DPI变了自动跟), 只夹宽松界。

    0.8.6英文界面实测: 固定宽(368/340)下分段按钮与底部动作钮两端裁切
    ("Orig…"/"reate share car")。为什么不是完全自由: ①可换行QLabel的
    sizeHint不可靠(会报很窄的宽, 把面板压扁); ②不设上限时宽内容会吃掉
    左侧预览。QLayout聚合取各控件行的max——分段/按钮/输入框的文字宽度
    才是宽度真来源, 换行标签hint偏小不影响结果。pad=滚动条+边框余量。
    """
    return max(lo, min(hi, host.sizeHint().width() + pad))


# ---------------- 网格档位(0.8.5: Windows超大图标式缩略图大小) ----------------
GRID_TIERS = [132, 180, 240, 320]


def grid_tile_of(lib) -> int:
    """全局网格档位: 库设置grid_tile; 非法/未设回退132(≈0.8.4视觉)。"""
    try:
        v = int((lib.get_setting("grid_tile", "") or "").strip() or 0)
        if v in GRID_TIERS:
            return v
    except Exception:
        pass
    return 132


def grid_cols_for(width: int, tile: int, gap: int = 10, pad: int = 80,
                  lo: int = 1) -> int:
    """网格列数(K9, 规格 10.3/12): max(lo, (可用宽 − 边距) // (档位 + 间距))。

    原来鸟种详情与作品集详情各写一份 max(3, ...), 最小窗口 860 宽时
    3 列放不下→整页出横向滚动条(R10); 统一收在这里, 下限可调(默认 1)。
    """
    try:
        return max(int(lo),
                   (int(width) - int(pad)) // (max(1, int(tile)) + int(gap)))
    except (TypeError, ValueError):
        return int(lo)


def make_form_row(label, field, *, label_width: int = 150,
                  field_min: int = 260, field_max: int = 560) -> QHBoxLayout:
    """表单行(K6, 规格 12): 标签列 150 定宽 + 字段 Expanding(最小 260 /
    最大 560)。替代 setFixedWidth(520) 的定宽输入框(V01: 860 宽卡片内
    不再被撑出横向滚动条); label 可为 str 或现成 QLabel。"""
    row = QHBoxLayout()
    if isinstance(label, str):
        lab = QLabel(label)
        lab.setObjectName("RowLabel")
    else:
        lab = label
    if label_width:
        lab.setFixedWidth(label_width)
    if field is not None and hasattr(field, "setMinimumWidth"):
        if field_min:
            field.setMinimumWidth(field_min)
        if field_max:
            field.setMaximumWidth(field_max)
    row.addWidget(lab)
    if field is not None:
        row.addWidget(field, 1)
    row.addStretch(1)
    return row


def make_grid_tier_control(lib, on_change):
    """档位切换控件(小/中/大/特大): 写库持久化+回调刷新所在页面。
    注意setCurrent不发changed(SegmentedControl既有坑), 初值手动对齐。"""
    seg = SegmentedControl([t("小", "S"), t("中", "M"),
                            t("大", "L"), t("特大", "XL")])

    def _apply(idx: int):
        lib.set_setting("grid_tile", str(GRID_TIERS[idx]))
        on_change()

    seg.changed.connect(_apply)
    seg.setCurrent(GRID_TIERS.index(grid_tile_of(lib)))
    seg.setToolTip(t("缩略图大小（照片网格全局通用，自动记忆）",
                     "Thumbnail size (shared across photo grids, "
                     "remembered)"))
    return seg


# ---------------- 日期选择(主题化, 年份/月份都用下拉) ----------------
_EN_MONTHS = ["January", "February", "March", "April", "May", "June",
              "July", "August", "September", "October", "November", "December"]


class _DatePopup(QDialog):
    """日期弹层: 年份/月份下拉 + 日网格(纯主题配色)。

    QDateEdit原生日历弹层在深色主题下导航栏配色不跟随(月份下拉黑底、
    年份只能上下箭头点), 用户2026-11-05反馈; 这里自绘弹层:
    年份、月份都是一点直达的下拉, 日网格走当前主题。"""

    date_selected = Signal(QDate)

    def __init__(self, date: QDate, edit):
        super().__init__(edit, Qt.Popup)
        self.setObjectName("DatePopup")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        lo, hi = edit.minimumDate(), edit.maximumDate()
        y_lo = lo.year() if lo.isValid() else 1970
        y_hi = hi.year() if hi.isValid() else QDate.currentDate().year() + 1
        # 下拉年份范围收敛到"照片可能的年份"(QDateEdit默认1752~9999
        # 会塞八千多项): 前80年~后10年, 并尊重显式日期范围
        y_lo = max(y_lo, date.year() - 80)
        y_hi = min(y_hi, date.year() + 10)
        y_lo = min(y_lo, date.year())
        y_hi = max(y_hi, date.year())
        self.year_combo = QComboBox()
        for y in range(y_hi, y_lo - 1, -1):
            self.year_combo.addItem(str(y), y)
        self.year_combo.setCurrentIndex(
            max(0, self.year_combo.findData(date.year())))
        self.year_combo.setMinimumWidth(88)
        self.month_combo = QComboBox()
        for m in range(1, 13):
            self.month_combo.addItem(t(f"{m}月", _EN_MONTHS[m - 1]), m)
        self.month_combo.setCurrentIndex(date.month() - 1)
        self.month_combo.setMinimumWidth(96)
        prev_btn = QPushButton("‹")
        next_btn = QPushButton("›")
        for b in (prev_btn, next_btn):
            # SquareBtn=清掉水平内边距; 旧版固定宽32却继承全局按钮的左右各
            # 18px 内边距, 「‹」「›」被整个裁掉=两颗空胶囊
            b.setObjectName("SquareBtn")
            b.setFixedSize(34, 34)
            b.setCursor(Qt.PointingHandCursor)
        # B18: 纯图标翻月按钮配 tooltip + accessibleName
        prev_btn.setToolTip(t("上个月", "Previous month"))
        next_btn.setToolTip(t("下个月", "Next month"))
        prev_btn.setAccessibleName(prev_btn.toolTip())
        next_btn.setAccessibleName(next_btn.toolTip())
        bar.addWidget(self.year_combo)
        bar.addWidget(self.month_combo)
        bar.addStretch(1)
        bar.addWidget(prev_btn)
        bar.addWidget(next_btn)
        lay.addLayout(bar)

        self.cal = QCalendarWidget()
        self.cal.setNavigationBarVisible(False)
        self.cal.setGridVisible(False)
        self.cal.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        # 原生星期表头是QCalendarWidget自绘的黑条(QSS改不动) → 关闭,
        # 用_week_header()自绘的7个标签跟随主题(2026-11-06)
        self.cal.setHorizontalHeaderFormat(
            QCalendarWidget.HorizontalHeaderFormat.NoHorizontalHeader)
        if lo.isValid():
            self.cal.setMinimumDate(lo)
        if hi.isValid():
            self.cal.setMaximumDate(hi)
        hv = self.cal.findChild(QHeaderView)
        if hv is not None:
            hv.hide()          # 原生黑条表头彻底隐藏(见_week_header)
        self.cal.setCurrentPage(date.year(), date.month())
        lay.addLayout(self._week_header())
        lay.addWidget(self.cal)
        self.setStyleSheet(
            f"QDialog#DatePopup{{background:{theme.CARD};"
            f"border:1px solid {theme.CARD_BORDER};border-radius:12px;}}"
            f"QCalendarWidget QWidget{{background:{theme.CARD};"
            f"color:{theme.LABEL};}}"
            f"QCalendarWidget QAbstractItemView{{background:{theme.CARD};"
            f"color:{theme.LABEL};outline:none;"
            f"selection-background-color:{theme.BLUE};"
            f"selection-color:white;}}"
            f"QCalendarWidget QAbstractItemView:disabled{{"
            f"color:{theme.DISABLED_TEXT};}}"
            f"QCalendarWidget QTableView{{background:{theme.CARD};"
            f"color:{theme.LABEL};selection-background-color:{theme.BLUE};}}"
            f"QCalendarWidget QHeaderView::section{{background:{theme.CARD};"
            f"color:{theme.LABEL_2};border:none;padding:4px 2px;"
            f"font-size:12px;}}"
            f"QCalendarWidget QToolButton{{background:transparent;"
            f"color:{theme.LABEL};border:none;padding:4px 8px;}}")
        self.year_combo.currentIndexChanged.connect(self._sync_page)
        self.month_combo.currentIndexChanged.connect(self._sync_page)
        prev_btn.clicked.connect(lambda: self._step(-1))
        next_btn.clicked.connect(lambda: self._step(1))
        self.cal.clicked.connect(self._pick)
        self.cal.activated.connect(self._pick)

    def _week_header(self) -> QHBoxLayout:
        """自绘星期表头(周一开头由firstDayOfWeek决定, 周末红色)。"""
        zh = ["一", "二", "三", "四", "五", "六", "日"]  # i18n:ok (走t配对en)
        en = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        first = self.cal.firstDayOfWeek().value   # Qt.Monday=1
        row = QHBoxLayout()
        row.setSpacing(0)
        row.setContentsMargins(0, 0, 0, 2)
        for i in range(7):
            idx = (first - 1 + i) % 7            # 0=周一 ... 6=周日
            lab = QLabel(t(zh[idx], en[idx]))
            color = theme.RED if idx >= 5 else theme.LABEL_2
            lab.setAlignment(Qt.AlignCenter)
            lab.setStyleSheet(
                f"color:{color};font-size:12px;background:transparent;")
            row.addWidget(lab, 1)
        return row

    def _sync_page(self, *_):
        self.cal.setCurrentPage(int(self.year_combo.currentData()),
                                int(self.month_combo.currentData()))

    def _step(self, delta: int):
        y = int(self.year_combo.currentData())
        m = int(self.month_combo.currentData()) + delta
        if m < 1:
            m, y = 12, y - 1
        elif m > 12:
            m, y = 1, y + 1
        self.year_combo.setCurrentIndex(max(0, self.year_combo.findData(y)))
        self.month_combo.setCurrentIndex(m - 1)

    def _pick(self, qdate: QDate):
        self.date_selected.emit(qdate)
        self.accept()


class ThemedDateEdit(QPushButton):
    """日期输入(自绘按钮式, 非QDateEdit)。

    为什么不用QDateEdit: 只要QSS里出现QDateEdit选择器, Qt会把内部
    输入框宽度压成1px→日期文字完全不可见(2026-11-06用户实测0.8.0
    日期框全空白)。改用QPushButton自绘: 配色完全跟主题、点击弹
    _DatePopup(年份/月份都是下拉)。

    API与QDateEdit兼容: date()/setDate()/dateChanged/minimumDate/
    setMinimumDate/maximumDate/setMaximumDate/setDateRange/
    setSpecialValueText/setDisplayFormat/setCalendarPopup。
    """

    dateChanged = Signal(QDate)

    def __init__(self, date: QDate | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("DateEdit")
        self.setCursor(Qt.PointingHandCursor)
        self._date = QDate(date) if date is not None else QDate.currentDate()
        self._min = QDate(1752, 9, 14)
        self._max = QDate(9999, 12, 31)
        self._special = ""
        self._apply_style()
        self.clicked.connect(self._open_popup)
        self._refresh()

    def _apply_style(self):
        self.setStyleSheet(
            f"QPushButton#DateEdit{{background:{theme.FILL};"
            f"color:{theme.LABEL};border:none;border-radius:10px;"
            f"padding:9px 14px;font-size:14px;text-align:left;}}"
            f"QPushButton#DateEdit:hover{{background:{theme.HOVER};}}"
            f"QPushButton#DateEdit:pressed{{background:{theme.PRESSED};}}"
            f"QPushButton#DateEdit:focus{{border:2px solid {theme.BLUE};"
            f"padding:7px 12px;}}")

    def _refresh(self):
        if self._special and self._date == self._min:
            self.setText(self._special)
        else:
            self.setText(self._date.toString("yyyy-MM-dd"))
        self.setMinimumWidth(120)

    # ---- QDateEdit兼容API ----
    def date(self) -> QDate:
        return QDate(self._date)

    def setDate(self, d: QDate):
        if not isinstance(d, QDate):
            d = QDate(d)
        if not d.isValid():
            return
        if self._min.isValid() and d < self._min:
            d = self._min
        if self._max.isValid() and d > self._max:
            d = self._max
        if d == self._date:
            self._refresh()
            return
        self._date = QDate(d)
        self._refresh()
        self.dateChanged.emit(QDate(self._date))

    def minimumDate(self) -> QDate:
        return QDate(self._min)

    def maximumDate(self) -> QDate:
        return QDate(self._max)

    def setMinimumDate(self, d: QDate):
        self._min = QDate(d)

    def setMaximumDate(self, d: QDate):
        self._max = QDate(d)

    def setDateRange(self, lo: QDate, hi: QDate):
        self._min, self._max = QDate(lo), QDate(hi)
        self.setDate(self._date)

    def setSpecialValueText(self, text: str):
        self._special = text
        self._refresh()

    def setDisplayFormat(self, _fmt: str):
        pass                      # 固定 yyyy-MM-dd 展示

    def setCalendarPopup(self, _on: bool):
        pass                      # 兼容旧调用; 弹层始终自绘

    def calendarPopup(self) -> bool:
        return False

    def setButtonSymbols(self, *_a):
        pass                      # 兼容旧调用; 没有上下箭头

    def lineEdit(self):
        return None               # 兼容旧调用(自绘控件无内部输入框)

    # ---- 弹层 ----
    def _open_popup(self):
        popup = _DatePopup(self._date, self)
        popup.date_selected.connect(self._on_picked)
        popup.setAttribute(Qt.WA_DeleteOnClose)
        popup.adjustSize()
        g = self.mapToGlobal(self.rect().bottomLeft())
        screen = QGuiApplication.screenAt(g)
        if screen is not None:
            avail = screen.availableGeometry()
            if g.y() + popup.height() > avail.bottom():
                g.setY(self.mapToGlobal(self.rect().topLeft()).y()
                       - popup.height())
            if g.x() + popup.width() > avail.right():
                g.setX(avail.right() - popup.width())
        popup.move(g)
        self._popup = popup          # 持有引用防GC(非exec的弹出层)
        popup.show()

    def _on_picked(self, qdate: QDate):
        self.setDate(qdate)


# ---------------- 菜单 / 带菜单的按钮 / 纯图标方按钮 ----------------
def make_menu(parent=None):
    """主题化菜单。圆角/浅底/淡蓝悬停由全局QSS负责, 这里只补一件事: 弹层
    背景透明——否则圆角外的四个角会露出窗口底色, 看着还是方角。"""
    from PySide6.QtWidgets import QMenu
    m = QMenu(parent)
    m.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    m.setWindowFlags(m.windowFlags() | Qt.WindowType.FramelessWindowHint
                     | Qt.WindowType.NoDropShadowWindowHint)
    return m


def mark_menu_button(btn: QPushButton):
    """带菜单的 QPushButton: 置属性 menu=true, 全局QSS据此在右侧留出箭头位
    并用主题色自绘箭头(此前是系统原生小三角)。属性须在polish前设——已经
    polish过的重刷一次。"""
    btn.setProperty("menu", "true")
    btn.style().unpolish(btn)
    btn.style().polish(btn)


def square_button(text: str, size: int = 36,
                  accessible_name: str = "") -> QPushButton:
    """纯图标方按钮(− ＋ × ‹ ›): objectName=SquareBtn 清掉全局按钮的左右
    内边距——固定宽 < 36px 的按钮一旦继承那 18px, 内容区为负, 字形整个
    被裁掉只剩空框(2026-11-30审视: 打星/日期翻页/分享卡缩放三处同病)。
    B18: 纯图标按钮应给 accessible_name(或调用方随后 setAccessibleName);
    有可读文字时默认取文字本身。"""
    b = QPushButton(text)
    b.setObjectName("SquareBtn")
    b.setFixedSize(size, size)
    b.setCursor(Qt.PointingHandCursor)
    if accessible_name:
        b.setAccessibleName(accessible_name)
    elif any(ch.isalnum() or 0x4E00 <= ord(ch) <= 0x9FFF for ch in text):
        b.setAccessibleName(text)
    return b


class AdaptiveGrid(QLayout):
    """一行等宽瓦片(生涯总览的 6 个数字卡这类): 列数随可用宽度变(每格不窄于
    min_w), 行数定下来后各行列数均衡(6 格在窄窗口下是 3+3, 不是 4+2), 每格
    拉伸填满整行。宽窗口下就是原来的一行等宽卡片。"""

    def __init__(self, parent=None, min_w: int = 140, spacing: int = 12,
                 margin: int = 0):
        super().__init__(parent)
        self.setContentsMargins(margin, margin, margin, margin)
        self._min_w, self._gap = min_w, spacing
        self._items: list = []

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(Qt.Orientation.Horizontal)

    def hasHeightForWidth(self):
        return True

    def _cols(self, avail: int) -> int:
        n = max(1, len(self._items))
        cols = max(1, (avail + self._gap) // (self._min_w + self._gap))
        cols = min(cols, n)
        rows = -(-n // cols)                      # ceil
        return min(n, -(-n // rows))              # 各行均衡

    def _item_h(self) -> int:
        return max([it.sizeHint().height() for it in self._items] or [0])

    def heightForWidth(self, w):
        m = self.contentsMargins()
        n = max(1, len(self._items))
        cols = self._cols(max(1, w - m.left() - m.right()))
        rows = -(-n // cols)
        return rows * self._item_h() + (rows - 1) * self._gap \
            + m.top() + m.bottom()

    def setGeometry(self, rect):
        super().setGeometry(rect)
        if not self._items:
            return
        m = self.contentsMargins()
        avail = max(1, rect.width() - m.left() - m.right())
        cols = self._cols(avail)
        w = max(self._min_w, (avail - (cols - 1) * self._gap) // cols)
        h = self._item_h()
        x0, y0 = rect.x() + m.left(), rect.y() + m.top()
        for i, it in enumerate(self._items):
            r, c = divmod(i, cols)
            it.setGeometry(QRect(QPoint(x0 + c * (w + self._gap),
                                        y0 + r * (h + self._gap)),
                                 QSize(w, h)))

    def sizeHint(self):
        m = self.contentsMargins()
        n = max(1, len(self._items))
        return QSize(n * self._min_w + (n - 1) * self._gap
                     + m.left() + m.right(),
                     self._item_h() + m.top() + m.bottom())

    def minimumSize(self):
        m = self.contentsMargins()
        return QSize(self._min_w + m.left() + m.right(),
                     self._item_h() + m.top() + m.bottom())


class _FlowFillWidget(QWidget):
    """FlowLayout.add_fill_remainder() 的透明占位控件(R6): 自然宽 0、
    高 1, 实际宽度在 FlowLayout._do_layout 里按本行剩余宽度动态分配。"""

    def sizeHint(self):
        return QSize(0, 1)

    def minimumSizeHint(self):
        return QSize(0, 1)


class FlowLayout(QLayout):
    """流式布局: 子项按宽度自动换行(鸟种胶囊/标签云用)。
    Qt经典FlowLayout样例的PySide移植, 精简为只管item几何。

    compact_hint=True(可换行工具条用): sizeHint 按"排成一行"报宽。放进
    QHBoxLayout 时先拿到单行宽度(与普通按钮行无异), 窗口不够宽才被压窄、
    自动折行; 默认False保持旧行为(sizeHint=minimumSize, 胶囊云贴左)。

    两个默认关闭的可选项(规格 5.6 R6; 胶囊云等其它使用处不变):
    · add_fill_remainder(): 加一个占满本行剩余宽度的透明占位项——它把
      后面的项推到本行最右; 后面项放不下时占位宽 0、照常整体折行;
    · avoid_orphan_last=True: 排完后若最后一行只剩 1 项, 把倒数第二项
      一起带到最后一行(防「从鸟迹移除…」孤行)。"""

    def __init__(self, parent=None, margin=0, spacing=8,
                 compact_hint: bool = False,
                 avoid_orphan_last: bool = False):
        super().__init__(parent)
        self.setContentsMargins(margin, margin, margin, margin)
        self._spacing = spacing
        self._items: list = []
        self._compact_hint = compact_hint
        self._avoid_orphan_last = bool(avoid_orphan_last)
        self._fill_widgets: list = []

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def addStretch(self, stretch=0):
        from PySide6.QtWidgets import QSpacerItem
        self.addItem(QSpacerItem(0, 0))   # 流式布局里占位无宽, 兼容QBox风格调用

    def add_fill_remainder(self, object_name: str = "FlowFillRemainder"):
        """加一个占满本行剩余宽度的透明占位项(默认不调用=旧行为)。"""
        w = _FlowFillWidget()
        w.setObjectName(object_name)
        w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        w.setFixedHeight(1)
        self._fill_widgets.append(w)
        self.addWidget(w)
        return w

    def _is_fill(self, w) -> bool:
        return w is not None and any(w is x for x in self._fill_widgets)

    def _active(self):
        """可见/参与排版的项: 跳过空项(hidden 控件/空 stretch), 保留占位项。"""
        out = []
        for it in self._items:
            w = it.widget() if hasattr(it, "widget") else None
            is_fill = self._is_fill(w)
            if not is_fill and it.isEmpty():
                continue
            out.append((it, w, is_fill))
        return out

    def expandingDirections(self):
        return Qt.Orientations(Qt.Horizontal)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._do_layout(QRect(0, 0, w, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        if self._compact_hint:
            w = h = 0
            n = 0
            for it, _w, is_fill in self._active():
                if is_fill:
                    continue
                s = it.sizeHint()
                w += s.width()
                h = max(h, s.height())
                n += 1
            m = self.contentsMargins()
            return QSize(w + max(0, n - 1) * self._spacing
                         + m.left() + m.right(),
                         h + m.top() + m.bottom())
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for it, _w, is_fill in self._active():
            if is_fill:
                continue
            size = size.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        x0 = rect.x() + m.left()
        x, y = x0, rect.y() + m.top()
        line_h = 0
        # 右边界取"不含"的那一列(rect.x()+width)。Qt 样例用的是 rect.right()
        # =最右一列, 恰好排满时最后一项会被判成超宽而折行(差 1px)
        right = rect.x() + rect.width() - m.right()
        active = self._active()
        spacing = self._spacing

        # avoid_orphan_last: 先贪心模拟, 末行只剩 1 项时强制在倒数第二项前换行
        force_break_idx = None
        if self._avoid_orphan_last:
            nonfill = [k for k, (_it, _w, f) in enumerate(active) if not f]
            if len(nonfill) >= 2:
                avail = right - x0
                lines: list[list[int]] = []
                cur: list[int] = []
                cur_w = 0
                for k in nonfill:
                    hw = active[k][0].sizeHint().width()
                    add = hw if not cur else hw + spacing
                    if cur and cur_w + add > avail:
                        lines.append(cur)
                        cur, cur_w = [k], hw
                    else:
                        cur.append(k)
                        cur_w += add
                if cur:
                    lines.append(cur)
                if len(lines) >= 2 and len(lines[-1]) == 1:
                    pos = nonfill.index(lines[-1][0])
                    if pos > 0:
                        force_break_idx = nonfill[pos - 1]

        for idx, (it, _wgt, is_fill) in enumerate(active):
            if is_fill:
                # 占位项: 后续项能整体留在本行时占满剩余宽(把后续项推右);
                # 放不下时宽 0、不消耗间距, 后续项照常折行
                tail = 0
                cnt = 0
                for j in range(idx + 1, len(active)):
                    if active[j][2]:
                        continue
                    hw = active[j][0].sizeHint().width()
                    tail += hw if cnt == 0 else hw + spacing
                    cnt += 1
                fw, new_x = 0, x
                if cnt and line_h > 0 and x + tail <= right:
                    fw = max(0, right - tail - x)
                    new_x = right - tail
                if not test_only:
                    it.setGeometry(QRect(QPoint(x, y), QSize(fw, 1)))
                x = new_x
                continue
            hint = it.sizeHint()
            if force_break_idx is not None and idx == force_break_idx \
                    and line_h > 0:
                x = x0
                y += line_h + spacing
                line_h = 0
            nx = x + hint.width() + spacing
            if nx - spacing > right and line_h > 0:
                x = x0
                y = y + line_h + spacing
                nx = x + hint.width() + spacing
                line_h = 0
            if not test_only:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x = nx
            line_h = max(line_h, hint.height())
        return y + line_h + m.bottom() - rect.y()
