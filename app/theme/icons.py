# -*- coding: utf-8 -*-
"""单色图标: 用 Windows 自带的图标字体画矢量字形, 颜色跟主题走。

为什么用字体: Segoe Fluent Icons(Win11)/Segoe MDL2 Assets(Win10 起)是系统
自带的一套上千个单色图标, 是矢量、随 DPI 缩放清晰、颜色随便染, 而且不用往
安装包里带任何图标文件。此前界面图标全是 emoji(约80行): Windows 上渲染成
彩色表情, 风格与整体的简洁感不搭, 深浅主题下也不变。

本机没有图标字体时(理论上只有精简版系统)一律回落到调用点给出的 emoji,
所以每个调用都保留了原来的 emoji 文案作第二参数。

码位都对着字形表逐个目检核对过(2026-11-30), 名字按字形含义起。
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QIcon, \
    QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from . import theme

FONT_FAMILIES = ("Segoe Fluent Icons", "Segoe MDL2 Assets")

GLYPHS: dict[str, int] = {
    # 方向/展开
    "chevron_down": 0xE70D, "chevron_up": 0xE70E,
    "chevron_left": 0xE76B, "chevron_right": 0xE76C,
    "chevron_left_thin": 0xE760, "chevron_right_thin": 0xE761,
    "caret_up": 0xE812, "caret_down": 0xE813, "triangle_up": 0xE877,
    "next": 0xE72A, "back": 0xE72B, "up": 0xE74A, "down": 0xE74B,
    "prev": 0xE892, "next_track": 0xE893,
    # 通用动作
    "menu": 0xE700, "edit": 0xE70F, "add": 0xE710, "close": 0xE711,
    "more": 0xE712, "more_v": 0xE796, "settings": 0xE713, "filter": 0xE71C,
    "funnel": 0xE76D, "list": 0xE71D, "search": 0xE721, "zoom_in": 0xE71E,
    "zoom_out": 0xE71F, "refresh": 0xE72C, "sync": 0xE777, "share": 0xE72D,
    "send": 0xE724, "check": 0xE73E, "check_big": 0xE8FB,
    "check_list": 0xE8C4, "clear": 0xE894, "blocked": 0xE733,
    "blocked2": 0xE871, "remove": 0xE738, "delete": 0xE74D, "trash": 0xE74D,
    "save": 0xE74E, "copy": 0xE7C4, "undo": 0xE845, "expand": 0xE740,
    "crop": 0xE7FE, "scissors": 0xE8C6, "move": 0xE7C2, "sort": 0xE8CB,
    "shuffle": 0xE8B1, "pushpin": 0xE718, "pin": 0xE840, "lock": 0xE72E,
    "print": 0xE749, "record": 0xE7C8, "pointer": 0xE7C9,
    # 文件/数据
    "document": 0xE7C3, "folder": 0xE838, "photo": 0xE91B, "library": 0xE8F1,
    "book": 0xE736, "book2": 0xE82D, "tag": 0xE8EC, "grid": 0xE7CA,
    "bulleted": 0xE8A4, "import": 0xE8B5, "export": 0xE8B6,
    "download": 0xE896, "upload": 0xE898, "cloud": 0xE753, "key": 0xE8D7,
    "link": 0xE71B, "code": 0xE943, "translate": 0xE8AC,
    # 媒体/设备
    "camera": 0xE722, "video": 0xE714, "play": 0xE768, "pause": 0xE769,
    "stop": 0xE71A, "tv": 0xE7F4, "headphones": 0xE7F6, "mic": 0xE720,
    "volume": 0xE767, "music": 0xE8D6, "gamepad": 0xE7FC, "airplane": 0xE709,
    "train": 0xE7C0, "ship": 0xE7E3, "car": 0xE804, "bus": 0xE806,
    "walk": 0xE805, "hiking": 0xEA8D,
    # 位置/自然
    "map": 0xE800, "globe": 0xE774, "earth": 0xE909, "location": 0xE7B7,
    "home": 0xE80F, "sun": 0xE706, "moon": 0xE708, "leaf": 0xE83D,
    "drop": 0xEB42, "lightbulb": 0xE82F, "bolt": 0xE945, "flag": 0xE7C1,
    # 评价/成就
    "star": 0xE734, "star_fill": 0xE735, "heart": 0xEB51,
    "heart_fill": 0xEB52, "target": 0xEB44, "sparkles": 0xE794,
    "thumb": 0xE8E0, "thumb_fill": 0xE8E1, "diamond": 0xE82C,
    "education": 0xE7BE, "alert": 0xE783, "warning": 0xE7BA,
    "info": 0xE946, "help": 0xE897, "smiley": 0xE899,
    # 人/统计
    "people": 0xE716, "group": 0xE902, "group_add": 0xE912,
    "contact": 0xE77B, "mail": 0xE715, "message": 0xE7E7,
    "chart": 0xE9F9, "pie": 0xEB05, "ruler": 0xEB3C, "calculator": 0xE8EF,
    "clock": 0xE823, "history": 0xE81C, "calendar": 0xEA89,
    "layers": 0xE81E, "briefcase": 0xE821, "shop": 0xE7B8, "cart": 0xE7BF,
    "bank": 0xE825, "eye": 0xE7B3, "shield": 0xE705, "gear": 0xE835,
    "wrench": 0xE90F, "bell_off": 0xE7ED,
}

_available: bool | None = None
_family: str | None = None
_cache: dict[tuple, QPixmap] = {}


def available() -> bool:
    """本机是否有系统图标字体。只在首次调用时查一次。"""
    global _available, _family
    if _available is None:
        try:
            fams = set(QFontDatabase.families())
            _family = next((f for f in FONT_FAMILIES if f in fams), None)
            _available = _family is not None
        except Exception:
            _family, _available = None, False
    return _available


def family() -> str | None:
    available()
    return _family


def glyph(name: str) -> str:
    return chr(GLYPHS[name])


def char(name: str, fallback: str = "") -> str:
    """图标字形的单个字符; 没有图标字体时返回 fallback(一般是原 emoji)。"""
    return glyph(name) if available() else fallback


def markup(name: str, fallback: str = "", color: str | None = None,
           size: int | None = None) -> str:
    """富文本里嵌图标: <span style="font-family:'Segoe Fluent Icons'">字形</span>。
    没有图标字体时原样返回 fallback。

    图标字体的字形墨迹约占字号的 3/4, 正文旁边想视觉等大时 size 给正文的
    1.25 倍左右(13px 正文传 16)。"""
    if not available():
        return fallback
    # 属性用单引号、字体名用双引号——两边都用单引号会在字体名的空格前把
    # style 属性截断, 字形落到回退字体里变成一个小黑块
    st = f'font-family:"{family()}";color:{color or theme.LABEL_2}'
    if size:
        st += f";font-size:{size}px"
    return f"<span style='{st}'>&#x{GLYPHS[name]:X};</span>"


def pixmap(name: str, color: str | None = None, size: int = 16,
           dpr: float = 1.0) -> QPixmap:
    """把字形画成透明底的位图(墨迹居中、不超出 size)。"""
    color = color or theme.LABEL_2
    key = (name, color, size, round(dpr, 2))
    pm = _cache.get(key)
    if pm is not None:
        return pm
    px = max(1, round(size * dpr))
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    f = QFont(family())
    f.setPixelSize(max(1, round(px * 1.25)))        # 字形墨迹≈字号的3/4
    fm = QFontMetrics(f)
    ch = glyph(name)
    br = fm.boundingRect(ch)
    if br.width() > px:                             # 宽字形(如≡)按宽收缩
        f.setPixelSize(max(1, round(px * 1.25 * px / br.width())))
        fm = QFontMetrics(f)
        br = fm.boundingRect(ch)
    p.setFont(f)
    p.setPen(QColor(color))
    p.drawText(QPointF((px - br.width()) / 2 - br.left(),
                       (px - br.height()) / 2 - br.top()), ch)
    p.end()
    pm.setDevicePixelRatio(dpr)
    _cache[key] = pm
    return pm


def icon(name: str, color: str | None = None, size: int = 16) -> QIcon:
    """多倍率图标(1x/1.5x/2x/3x), 高 DPI 下清晰。"""
    ic = QIcon()
    for dpr in (1.0, 1.5, 2.0, 3.0):
        ic.addPixmap(pixmap(name, color, size, dpr))
    return ic


def set_icon(target, name: str, color: str | None = None, size: int = 16):
    """给按钮/QAction 设图标。QPushButton 用图标后不再依赖文字里的 emoji。"""
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QAbstractButton
    if not available():
        return target
    if isinstance(target, QAbstractButton):
        target.setIcon(icon(name, color, size))
        target.setIconSize(QSize(size, size))
    elif isinstance(target, QAction):
        target.setIcon(icon(name, color, size))
    return target


class IconTile(QWidget):
    """带底色的图标瓦片(徽章、无照片时的占位): 圆形或圆角方形底 + 居中字形。
    没有图标字体时把 fallback(emoji)当文字画, 不至于空着。"""

    def __init__(self, name: str, fallback: str = "", size: int = 40,
                 color: str | None = None, bg: str | None = None,
                 shape: str = "circle", parent=None):
        super().__init__(parent)
        self.name, self.fallback = name, fallback
        self._color, self._bg = color, bg
        self._shape = shape
        self.setFixedSize(size, size)

    def set_color(self, color: str | None):
        self._color = color
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s, m = self.width(), max(2.0, self.width() * 0.06)
        bg = QColor(self._bg or theme.SEG_BG)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        if self._shape == "circle":
            p.drawEllipse(QRectF(m, m, s - 2 * m, s - 2 * m))
        else:
            p.drawRoundedRect(QRectF(m, m, s - 2 * m, s - 2 * m), s * 0.22, s * 0.22)
        if available():
            pm = pixmap(self.name, self._color or theme.LABEL_2,
                        int(s * 0.5), self.devicePixelRatioF())
            p.drawPixmap(QPointF((s - pm.width() / pm.devicePixelRatio()) / 2,
                                 (s - pm.height() / pm.devicePixelRatio()) / 2), pm)
        elif self.fallback:
            f = QFont(self.font())
            f.setPixelSize(int(s * 0.5))
            p.setFont(f)
            p.setPen(QColor(theme.LABEL_2))
            p.drawText(self.rect(), Qt.Alignment(Qt.AlignmentFlag.AlignCenter),
                       self.fallback)
        p.end()
