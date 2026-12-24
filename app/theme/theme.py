# -*- coding: utf-8 -*-
"""iOS风格主题: 明/暗调色板 + 全局QSS + QPalette + 字体。

用法: theme.apply_theme(app, mode)  —— mode: "system"|"light"|"dark"
必须在构建任何窗口之前调用(main.py在import ui前完成)。
页面内联样式引用本模块的颜色常量(from ..theme import LABEL等),
切换主题需重启(常量在ui模块import时绑定)。

2026-11-30 UI审视补齐:
- QSS 图片(下拉箭头/树形展开箭头/复选框对勾等)走磁盘 SVG——Qt 样式表的
  url() 只认文件, data: URI 在 PySide6 实测不渲染(原先用 CSS border 画
  三角, Qt 也不认, 结果全应用下拉箭头是实心小方块);
- 全局 QSS 覆盖到 QMenu/QToolButton/QTreeView/QSlider/QCheckBox 等此前
  走系统原生外观的控件;
- 深色主题下把窗口标题栏交给 DWM 画成深色(immersive dark mode)。
"""
from __future__ import annotations

import sys

FONT_FAMILIES = ["MiSans", "HarmonyOS Sans SC", "PingFang SC",
                 "Microsoft YaHei UI", "Segoe UI"]

LIGHT = {
    "BG": "#F2F2F7", "CARD": "#FFFFFF", "SIDEBAR": "#E9E9EE",
    "SEP": "#E3E3E8", "LABEL": "#1C1C1E", "LABEL_2": "#6D6D72",
    "LABEL_3": "#AEAEB2", "BLUE": "#007AFF", "GREEN": "#34C759",
    "RED": "#FF3B30", "ORANGE": "#FF9500", "FILL": "#EFEFF3",
    "HOVER": "#E4E4EA", "PRESSED": "#D8D8DE", "VIEWER_BG": "#E9E9EE",
    "CARD_BORDER": "rgba(0,0,0,14)", "NAV_HOVER": "rgba(0,0,0,28)",
    "SCROLL": "rgba(0,0,0,58)", "SCROLL_HOVER": "rgba(0,0,0,100)",
    "SEL_BG": "rgba(0,122,255,36)", "CHIP_BG": "#EAF3FF", "CHIP_FG": "#007AFF",
    "PROG_BG": "rgba(0,0,0,28)", "INPUT_FOCUS_BG": "#FFFFFF",
    # UX/UI整改V07(2026-12-23): GREEN/ORANGE/RED 当文字色时的专用令牌
    # (原令牌只够填充/描边用, 作小字对比度 2.0 左右); ON_ACCENT=压在
    # GREEN/ORANGE/RED 填充上的文字色(替代白字, 硬规则3)。对比度实算见
    # 规格 10.1/5.12 V07: GREEN_TEXT 浅5.40/深6.89, ORANGE_TEXT 浅5.20/深
    # 6.78, RED_TEXT 浅5.38/深6.10, ON_ACCENT 压三色填充 浅4.99~8.28
    "GREEN_TEXT": "#1E7A34", "ORANGE_TEXT": "#B25000", "RED_TEXT": "#D70015",
    "ON_ACCENT": "#1C1C1E",
    # 侧栏上的次级文字(规格 10.1 令牌表未覆盖的组合): AppSubtitle 与侧栏
    # 底部状态条压在 SIDEBAR 上, 用通用 LABEL_2 浅色只有 4.25:1, 专色
    # #66666B 约 4.7:1 达标; 深色与 LABEL_2 相同(#98989F 压 #161618 约 6.3:1)
    "LABEL_2_ON_SIDEBAR": "#66666B",
    # B14(规格 10.1/11.2): 橄榄色在本软件里只作文字/图标前景色, 浅色主题
    # 原 #8A9455 在白底仅 3.26:1 → 改 #6F7A3E(白底 4.64:1, 达标)
    "OLIVE": "#6F7A3E",
    "PRIMARY_HOVER": "#0071EB", "PRIMARY_PRESSED": "#0062CC",
    "PRIMARY_DISABLED": "#B8D6FF", "LINK_HOVER": "#0062CC",
    # P2-3: 禁用态文字专用令牌（原 LABEL_3 #AEAEB2 压 FILL #EFEFF3 仅 1.93:1）。
    # 浅色 DISABLED_TEXT #7C7C80 压 FILL 3.62:1 / 压 CARD 4.16:1；
    # PRIMARY_DISABLED_TEXT #56565B 压 PRIMARY_DISABLED #B8D6FF 4.90:1。
    "DISABLED_TEXT": "#7C7C80",
    "PRIMARY_DISABLED_TEXT": "#56565B",
    "DANGER_BG": "rgba(255,59,48,26)",
    # 开关关状态轨道(此前写死浅灰, 深色下成了整卡最亮的元素)
    "TRACK_OFF": "#E9E9EA",
    # 分段控件: 轨道底色 + 选中块。选中块原先用 CARD——放在白色卡片上
    # 就和卡片同色, 选中态整个消失(设置页/鸟点详情档位)
    "SEG_BG": "#E3E3E9", "SEG_ON": "#FFFFFF",
}

DARK = {
    "BG": "#1C1C1E", "CARD": "#2C2C2E", "SIDEBAR": "#161618",
    "SEP": "#38383A", "LABEL": "#F2F2F7", "LABEL_2": "#98989F",
    "LABEL_3": "#7C7C80", "BLUE": "#0A84FF", "GREEN": "#30D158",
    "RED": "#FF453A", "ORANGE": "#FF9F0A", "FILL": "#3A3A3C",
    "HOVER": "#48484A", "PRESSED": "#545456", "VIEWER_BG": "#111113",
    "CARD_BORDER": "rgba(255,255,255,26)", "NAV_HOVER": "rgba(255,255,255,24)",
    "OLIVE": "#A8B36E",
    "SCROLL": "rgba(255,255,255,58)", "SCROLL_HOVER": "rgba(255,255,255,100)",
    "SEL_BG": "rgba(10,132,255,52)", "CHIP_BG": "#0E2A47", "CHIP_FG": "#6FB2FF",
    "PROG_BG": "rgba(255,255,255,30)", "INPUT_FOCUS_BG": "#3A3A3C",
    "GREEN_TEXT": "#30D158", "ORANGE_TEXT": "#FF9F0A", "RED_TEXT": "#FF8A80",
    "ON_ACCENT": "#111113",
    # 侧栏上的次级文字: 深色与 LABEL_2 同值(压 SIDEBAR #161618 约 6.3:1)
    "LABEL_2_ON_SIDEBAR": "#98989F",
    "PRIMARY_HOVER": "#2A94FF", "PRIMARY_PRESSED": "#1180E8",
    "PRIMARY_DISABLED": "#274568", "LINK_HOVER": "#6FB2FF",
    # P2-3: 深色禁用态文字 #8E8E93 压 FILL #3A3A3C 3.48:1 / CARD 4.27:1；
    # 主按钮禁用白字压 #274568 9.82:1（保持原高对比）。
    "DISABLED_TEXT": "#8E8E93",
    "PRIMARY_DISABLED_TEXT": "#FFFFFF",
    "DANGER_BG": "rgba(255,69,58,44)",
    "TRACK_OFF": "#39393D",
    "SEG_BG": "#3A3A3C", "SEG_ON": "#636366",
}

# 兼容既有引用: 模块级常量在apply_theme时按当前模式覆盖
BG = LIGHT["BG"]
BG_SECONDARY = LIGHT["CARD"]
SIDEBAR_BG = LIGHT["SIDEBAR"]
SEPARATOR = LIGHT["SEP"]
LABEL = LIGHT["LABEL"]
OLIVE = LIGHT["OLIVE"]
LABEL_2 = LIGHT["LABEL_2"]
LABEL_3 = LIGHT["LABEL_3"]
BLUE = LIGHT["BLUE"]
GREEN = LIGHT["GREEN"]
RED = LIGHT["RED"]
ORANGE = LIGHT["ORANGE"]
GREEN_TEXT = LIGHT["GREEN_TEXT"]
ORANGE_TEXT = LIGHT["ORANGE_TEXT"]
RED_TEXT = LIGHT["RED_TEXT"]
ON_ACCENT = LIGHT["ON_ACCENT"]
DISABLED_TEXT = LIGHT["DISABLED_TEXT"]
PRIMARY_DISABLED_TEXT = LIGHT["PRIMARY_DISABLED_TEXT"]
LABEL_2_ON_SIDEBAR = LIGHT["LABEL_2_ON_SIDEBAR"]
FILL = LIGHT["FILL"]
CARD = LIGHT["CARD"]
HOVER = LIGHT["HOVER"]
PRESSED = LIGHT["PRESSED"]
VIEWER_BG = LIGHT["VIEWER_BG"]
CHIP_BG = LIGHT["CHIP_BG"]
CHIP_FG = LIGHT["CHIP_FG"]
CARD_BORDER = LIGHT["CARD_BORDER"]
SCROLL = LIGHT["SCROLL"]            # 滚动条滑块(map侧栏细滚动条用)
SCROLL_HOVER = LIGHT["SCROLL_HOVER"]
TRACK_OFF = LIGHT["TRACK_OFF"]
SEG_BG = LIGHT["SEG_BG"]
SEG_ON = LIGHT["SEG_ON"]
SEP = SEPARATOR   # 短别名

_current = dict(LIGHT)
_current_mode = "light"

# ---- QSS 内嵌图片 ----
# 目录名带版本号: 改了图形/配色规则后换个版本号, 旧文件不会被误用
_IMG_VERSION = "v1"


def current_mode() -> str:
    return _current_mode


def _img_dir(mode: str):
    """QSS 图片目录(写不成返回None, 调用方退化成不带图)。

    Qt 样式表的 url() 在 PySide6 实测只认磁盘文件(data: URI 不渲染),
    所以把几张小 SVG 按当前主题色写到临时目录, 再按绝对路径引用。
    便携版/安装包都不用带这些文件, 临时目录不可写时只是少了箭头。
    """
    try:
        from pathlib import Path
        from PySide6.QtCore import QStandardPaths
        base = Path(QStandardPaths.writableLocation(
            QStandardPaths.TempLocation)) / "BirdTrace" / f"theme-{_IMG_VERSION}-{mode}"
        base.mkdir(parents=True, exist_ok=True)
        return base
    except Exception:
        return None


def _svg_url(d, name: str, body: str, color: str):
    """把一段 SVG( viewBox 0 0 12 12 )写到图片目录, 返回 QSS 的 url(...)。"""
    if d is None:
        return None
    try:
        svg = ("<svg xmlns='http://www.w3.org/2000/svg' width='12' height='12' "
               "viewBox='0 0 12 12'>"
               f"<g fill='none' stroke='{color}' stroke-width='1.5' "
               "stroke-linecap='round' stroke-linejoin='round'>"
               f"{body}</g></svg>")
        p = d / f"{name}.svg"
        if not p.exists() or p.read_text(encoding="utf-8") != svg:
            p.write_text(svg, encoding="utf-8")
        # 样式表里路径一律正斜杠+双引号(临时目录可能带空格/中文)
        return f'url("{p.as_posix()}")'
    except Exception:
        return None


def _build_qss(c: dict, mode: str) -> str:
    d = _img_dir(mode)
    col2 = c["LABEL_2"]
    chev_down = _svg_url(d, "chev_down",
                         "<path d='M3 4.7 L6 7.7 L9 4.7'/>", col2) or "none"
    chev_up = _svg_url(d, "chev_up",
                       "<path d='M3 7.3 L6 4.3 L9 7.3'/>", col2) or "none"
    chev_right = _svg_url(d, "chev_right",
                          "<path d='M4.3 3 L7.3 6 L4.3 9'/>", col2) or "none"
    # 复选框对勾/横杠画在指示器中央(白色)
    check = _svg_url(d, "check",
                     "<path d='M2.6 6.4 L5 8.8 L9.6 3.6'/>", "#FFFFFF") or "none"
    dash = _svg_url(d, "dash",
                    "<path d='M3.2 6 H8.8'/>", "#FFFFFF") or "none"
    dot = _svg_url(d, "dot",
                   "<path d='M6 3.6 A2.4 2.4 0 1 0 6 8.4 A2.4 2.4 0 1 0 6 3.6 Z' "
                   "fill='#FFFFFF' stroke='none'/>", "#FFFFFF") or "none"

    def img(u):
        return f"image: {u};" if u != "none" else ""

    return f"""
* {{
    font-family: "MiSans", "HarmonyOS Sans SC", "PingFang SC",
                 "Microsoft YaHei UI", "Segoe UI";
    outline: none;
}}
QMainWindow, QDialog {{ background: {c["BG"]}; }}
QWidget#Root {{ background: {c["BG"]}; }}

/* ---- 侧栏 ---- */
QFrame#Sidebar {{
    background: {c["SIDEBAR"]};
    border-right: 1px solid {c["SEP"]};
}}
QWidget#SidebarScroll {{ background: transparent; }}
QWidget#SidebarNav {{ background: transparent; }}
QLabel#AppTitle {{
    color: {c["LABEL"]}; font-size: 20px; font-weight: 700;
    background: transparent; padding: 4px 0 0 0;
}}
QLabel#AppSubtitle {{ color: {c["LABEL_2_ON_SIDEBAR"]}; font-size: 12px; background: transparent; }}
/* 侧栏底部状态条(库内 N 张照片): 同 AppSubtitle, 压 SIDEBAR 要 ≥4.5:1 */
QLabel#StatusChip {{ color: {c["LABEL_2_ON_SIDEBAR"]}; font-size: 12px; background: transparent; }}
/* 分组侧栏(UI重设计c2): 组标题小字+分隔线 */
QLabel#SidebarGroup {{
    color: {c["LABEL_3"]}; font-size: 12px; font-weight: 700;
    background: transparent; padding: 2px 6px 0 6px;
}}
QFrame#SidebarSep {{ color: {c["SEP"]}; background: {c["SEP"]}; max-height: 1px; border: none; }}

QPushButton#NavItem {{
    color: {c["LABEL"]}; background: transparent; border: none;
    border-radius: 10px; padding: 4px 14px; text-align: left;
    font-size: 15px;   /* 固定字号: 不随窗口宽度分档, 高 DPI 由 Qt 自动缩放 */
}}
QPushButton#NavItem:hover {{ background: {c["NAV_HOVER"]}; }}
QPushButton#NavItem:checked {{
    background: {c["BLUE"]}; color: white; font-weight: 600;
}}

/* ---- 卡片 ---- */
QFrame#Card {{
    background: {c["CARD"]};
    border-radius: 14px;
    border: 1px solid {c["CARD_BORDER"]};
}}
QLabel#CardTitle {{
    color: {c["LABEL"]}; font-size: 15px; font-weight: 700; background: transparent;
}}
QLabel#SectionHeader {{
    color: {c["LABEL_2"]}; font-size: 13px; font-weight: 600;
    background: transparent; padding: 2px 4px;
}}

/* ---- 按钮 ---- */
QPushButton {{
    background: {c["FILL"]}; color: {c["LABEL"]}; border: none;
    border-radius: 10px; padding: 9px 18px; font-size: 14px;
}}
QPushButton:hover {{ background: {c["HOVER"]}; }}
QPushButton:pressed {{ background: {c["PRESSED"]}; }}
QPushButton:disabled {{ color: {c["DISABLED_TEXT"]}; }}

QPushButton#Primary {{
    background: {c["BLUE"]}; color: white; font-weight: 600; font-size: 15px;
    padding: 11px 26px; border-radius: 12px;
}}
QPushButton#Primary:hover {{ background: {c["PRIMARY_HOVER"]}; }}
QPushButton#Primary:pressed {{ background: {c["PRIMARY_PRESSED"]}; }}
QPushButton#Primary:disabled {{ background: {c["PRIMARY_DISABLED"]}; color: {c["PRIMARY_DISABLED_TEXT"]}; }}

QPushButton#Danger {{ background: {c["DANGER_BG"]}; color: {c["RED"]}; }}
QPushButton#Link {{ background: transparent; color: {c["BLUE"]}; padding: 4px 8px; }}
QPushButton#Link:hover {{ background: transparent; color: {c["LINK_HOVER"]}; }}
/* 小胶囊按钮(快捷入口/导览条目/鸟种筛选): 比普通按钮矮一档, 一行能放好几个。
   :checked = 选中的筛选项(蓝底白字)——此前各页胶囊的选中态各写各的 */
QPushButton#Chip {{
    background: {c["FILL"]}; color: {c["LABEL"]}; border: none;
    border-radius: 9px; padding: 6px 12px; font-size: 13px;
}}
QPushButton#Chip:hover {{ background: {c["HOVER"]}; }}
QPushButton#Chip:pressed {{ background: {c["PRESSED"]}; }}
QPushButton#Chip:checked {{
    background: {c["BLUE"]}; color: white; font-weight: 600;
}}
QPushButton#Chip:checked:hover {{ background: {c["PRIMARY_HOVER"]}; }}
/* 可勾选的切换按钮(选点模式/连拍折叠/各页「选择」): 勾上要有反馈——
   此前 setCheckable 的普通按钮勾上后外观不变, 看不出开着没有 */
QPushButton:checked {{
    background: {c["SEL_BG"]}; color: {c["BLUE"]}; font-weight: 600;
}}
/* 纯图标方按钮(− ＋ × ‹ › ★): 清掉水平内边距——全局按钮的左右各 18px
   会让固定宽 < 36px 的按钮内容区为负, 字形整个被裁掉(只剩空框) */
QPushButton#SquareBtn {{ padding: 0; font-size: 16px; }}
/* 查看器打星按钮: 空框→金星(颜色不随主题, 星就是金星) */
QPushButton#StarBtn {{
    padding: 0; font-size: 17px; background: transparent;
    border: 1px solid {c["SEP"]}; border-radius: 8px; color: {c["LABEL_3"]};
}}
QPushButton#StarBtn:hover {{ color: {c["ORANGE"]}; border-color: {c["ORANGE"]}; }}
QPushButton#StarBtn:checked {{ color: #FFD60A; border-color: #FFD60A; }}

/* 带菜单的按钮: 右侧留出箭头位, 箭头用主题色自绘(此前是系统原生小三角) */
QPushButton[menu="true"] {{ padding-right: 30px; }}
QPushButton::menu-indicator {{
    {img(chev_down)} width: 10px; height: 10px;
    subcontrol-origin: padding; subcontrol-position: center right; right: 10px;
}}
QToolButton {{
    background: {c["FILL"]}; color: {c["LABEL"]}; border: none;
    border-radius: 10px; padding: 7px 12px; font-size: 14px;
}}
QToolButton:hover {{ background: {c["HOVER"]}; }}
QToolButton:pressed {{ background: {c["PRESSED"]}; }}
QToolButton:disabled {{ color: {c["DISABLED_TEXT"]}; }}
/* 「工具▾」(InstantPopup): 右侧留出箭头位 */
QToolButton#ToolsBtn {{ padding-right: 28px; }}
QToolButton::menu-indicator {{
    {img(chev_down)} width: 10px; height: 10px;
    subcontrol-origin: padding; subcontrol-position: center right; right: 8px;
}}

/* ---- 菜单 ---- */
QMenu {{
    background: {c["CARD"]}; color: {c["LABEL"]};
    border: 1px solid {c["CARD_BORDER"]}; border-radius: 12px;
    padding: 6px; font-size: 14px;
}}
QMenu::item {{ padding: 7px 30px 7px 14px; border-radius: 8px; background: transparent; }}
QMenu::item:selected {{ background: {c["SEL_BG"]}; }}
QMenu::item:disabled {{ color: {c["DISABLED_TEXT"]}; }}
QMenu::separator {{ height: 1px; background: {c["SEP"]}; margin: 6px 10px; }}
QMenu::icon {{ margin-left: 8px; }}

/* ---- 输入 ---- */
QLineEdit, QComboBox {{
    background: {c["FILL"]}; border: none; border-radius: 10px;
    padding: 9px 14px; font-size: 14px; color: {c["LABEL"]};
}}
QComboBox:hover {{ background: {c["HOVER"]}; }}
QLineEdit:focus {{ background: {c["INPUT_FOCUS_BG"]}; border: 2px solid {c["BLUE"]}; padding: 7px 12px; }}
QComboBox::drop-down {{ border: none; width: 30px; }}
QComboBox::down-arrow {{ {img(chev_down)} width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{
    background: {c["CARD"]}; color: {c["LABEL"]};
    border: 1px solid {c["SEP"]}; border-radius: 10px;
    padding: 4px; outline: none;
    selection-background-color: {c["SEL_BG"]}; selection-color: {c["LABEL"]};
}}
QComboBox QAbstractItemView::item {{ min-height: 30px; padding: 0 10px; border-radius: 8px; }}
QComboBox QAbstractItemView::item:hover {{ background: {c["HOVER"]}; }}
QSpinBox, QDoubleSpinBox {{
    background: {c["FILL"]}; border: none; border-radius: 10px; padding: 8px 28px 8px 12px;
    color: {c["LABEL"]};
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border; subcontrol-position: top right;
    width: 24px; border: none; background: transparent;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border; subcontrol-position: bottom right;
    width: 24px; border: none; background: transparent;
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ {img(chev_up)} width: 10px; height: 10px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ {img(chev_down)} width: 10px; height: 10px; }}

/* ---- 滚动条 ---- */
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{
    background: transparent; width: 8px; margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {c["SCROLL"]}; border-radius: 4px; min-height: 40px;
}}
QScrollBar::handle:vertical:hover {{ background: {c["SCROLL_HOVER"]}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:horizontal {{
    background: transparent; height: 8px; margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {c["SCROLL"]}; border-radius: 4px; min-width: 40px;
}}

/* ---- 进度条 ---- */
QProgressBar {{
    background: {c["PROG_BG"]}; border: none; border-radius: 4px;
    height: 10px; text-align: center; color: transparent; font-size: 9px;
}}
QProgressBar::chunk {{ background: {c["BLUE"]}; border-radius: 4px; }}

/* ---- 列表/树 ---- */
QListWidget {{
    background: transparent; border: none; color: {c["LABEL"]};
}}
QListWidget::item {{ border-radius: 12px; margin: 4px; }}
QListWidget::item:hover {{ background: {c["NAV_HOVER"]}; }}
/* 2026-12-12修: 只设底色不设文字色, 选中项文字回落到调色板HighlightedText(白),
   浅色主题下"浅蓝底+白字"不可读(深色正常)。显式给文字色, 全软件QListWidget受益。 */
QListWidget::item:selected {{ background: {c["SEL_BG"]}; color: {c["LABEL"]}; }}
QTreeView, QTreeWidget {{
    background: transparent; border: none; color: {c["LABEL_2"]};
    font-size: 14px; outline: none;
}}
QTreeView::item {{ padding: 4px 4px; border-radius: 8px; }}
QTreeView::item:hover {{ background: {c["NAV_HOVER"]}; }}
QTreeView::item:selected {{ background: {c["SEL_BG"]}; color: {c["BLUE"]}; }}
QTreeView::branch {{ background: transparent; }}
QTreeView::branch:has-children:closed {{ {img(chev_right)} }}
QTreeView::branch:has-children:open {{ {img(chev_down)} }}

/* ---- 表格(复核页/隔离区/记录中心) ---- */
QTableWidget {{
    background: {c["CARD"]}; border-radius: 14px; border: 1px solid {c["CARD_BORDER"]};
    gridline-color: {c["SEP"]}; color: {c["LABEL"]};
    selection-background-color: {c["SEL_BG"]}; selection-color: {c["LABEL"]};
}}
QTableWidget::item {{ padding: 6px; }}
QTableWidget::item:hover {{ background: {c["HOVER"]}; }}
QHeaderView::section {{
    background: {c["BG"]}; border: none; border-bottom: 1px solid {c["SEP"]};
    padding: 8px; font-weight: 600; color: {c["LABEL_2"]};
}}

/* ---- 复选框/单选 ---- */
QCheckBox, QRadioButton {{ background: transparent; color: {c["LABEL"]}; font-size: 14px; spacing: 8px; }}
QCheckBox::indicator {{
    width: 18px; height: 18px; border-radius: 4px;
    border: 1px solid {c["LABEL_3"]}; background: {c["FILL"]};
}}
QCheckBox::indicator:hover {{ border-color: {c["LABEL_2"]}; }}
QCheckBox::indicator:checked {{ background: {c["BLUE"]}; border-color: {c["BLUE"]}; {img(check)} }}
QCheckBox::indicator:indeterminate {{ background: {c["BLUE"]}; border-color: {c["BLUE"]}; {img(dash)} }}
QRadioButton::indicator {{
    width: 18px; height: 18px; border-radius: 9px;
    border: 1px solid {c["LABEL_3"]}; background: {c["FILL"]};
}}
QRadioButton::indicator:hover {{ border-color: {c["LABEL_2"]}; }}
QRadioButton::indicator:checked {{ border-color: {c["BLUE"]}; {img(dot)} }}

/* ---- 滑杆 ---- */
QSlider::groove:horizontal {{ height: 4px; background: {c["PROG_BG"]}; border-radius: 4px; }}
QSlider::sub-page:horizontal {{ background: {c["BLUE"]}; border-radius: 4px; }}
QSlider::handle:horizontal {{
    width: 16px; height: 16px; margin: -6px 0; border-radius: 8px;
    background: {c["CARD"]}; border: 1px solid {c["CARD_BORDER"]};
}}
QSlider::handle:horizontal:hover {{ background: {c["HOVER"]}; }}

/* ---- 文字 ---- */
QLabel#RowLabel {{ color: {c["LABEL"]}; font-size: 14px; background: transparent; }}
QLabel#RowValue {{ color: {c["LABEL_2"]}; font-size: 13px; background: transparent; }}
QLabel#Hint {{ color: {c["LABEL_2"]}; font-size: 12px; background: transparent; }}
QLabel#Badge {{
    color: white; background: {c["ORANGE"]}; border-radius: 9px;
    font-size: 12px; font-weight: 700; padding: 2px 8px;
}}
QToolTip {{
    background: {c["CARD"]}; color: {c["LABEL"]};
    border: 1px solid {c["SEP"]}; border-radius: 8px; padding: 6px 10px;
}}
"""


def _set_module_colors(c: dict):
    g = globals()
    g["BG"], g["BG_SECONDARY"], g["SIDEBAR_BG"], g["SEPARATOR"] = \
        c["BG"], c["CARD"], c["SIDEBAR"], c["SEP"]
    g["LABEL"], g["LABEL_2"], g["LABEL_3"] = c["LABEL"], c["LABEL_2"], c["LABEL_3"]
    g["OLIVE"] = c["OLIVE"]
    g["BLUE"], g["GREEN"], g["RED"], g["ORANGE"] = \
        c["BLUE"], c["GREEN"], c["RED"], c["ORANGE"]
    g["GREEN_TEXT"], g["ORANGE_TEXT"], g["RED_TEXT"], g["ON_ACCENT"] = \
        c["GREEN_TEXT"], c["ORANGE_TEXT"], c["RED_TEXT"], c["ON_ACCENT"]
    g["DISABLED_TEXT"] = c["DISABLED_TEXT"]
    g["PRIMARY_DISABLED_TEXT"] = c["PRIMARY_DISABLED_TEXT"]
    g["LABEL_2_ON_SIDEBAR"] = c["LABEL_2_ON_SIDEBAR"]
    g["FILL"], g["CARD"], g["HOVER"], g["PRESSED"] = \
        c["FILL"], c["CARD"], c["HOVER"], c["PRESSED"]
    g["VIEWER_BG"], g["CHIP_BG"], g["CHIP_FG"] = \
        c["VIEWER_BG"], c["CHIP_BG"], c["CHIP_FG"]
    g["CARD_BORDER"] = c["CARD_BORDER"]
    g["SCROLL"], g["SCROLL_HOVER"] = c["SCROLL"], c["SCROLL_HOVER"]
    g["TRACK_OFF"], g["SEG_BG"], g["SEG_ON"] = \
        c["TRACK_OFF"], c["SEG_BG"], c["SEG_ON"]


def _apply_palette(app, c: dict):
    """显式QPalette: 下拉/菜单/提示等原生弹层的文字底色不再跟随系统深浅。"""
    from PySide6.QtGui import QColor, QPalette
    p = QPalette()
    bg, card, label, l2 = QColor(c["BG"]), QColor(c["CARD"]), \
        QColor(c["LABEL"]), QColor(c["LABEL_2"])
    blue = QColor(c["BLUE"])
    for role, color in (
            (QPalette.ColorRole.Window, bg),
            (QPalette.ColorRole.Base, card),
            (QPalette.ColorRole.AlternateBase, bg),
            (QPalette.ColorRole.Text, label),
            (QPalette.ColorRole.WindowText, label),
            (QPalette.ColorRole.ButtonText, label),
            (QPalette.ColorRole.Button, QColor(c["FILL"])),
            (QPalette.ColorRole.ToolTipBase, card),
            (QPalette.ColorRole.ToolTipText, label),
            (QPalette.ColorRole.Highlight, blue),
            (QPalette.ColorRole.HighlightedText, QColor("white")),
            (QPalette.ColorRole.PlaceholderText, QColor(c["LABEL_3"]))):
        p.setColor(role, color)
    # V07(2026-12-23)修: 原先把 Active/Inactive/Disabled 三组的
    # Text/WindowText/ButtonText 全设成 LABEL_3——没有 QSS 规则兜底的
    # 普通 QLabel(如「第 1 / 5」「范围」)整片变成 1.98:1 的浅灰。
    # 现在正文组用 LABEL; P2-3 起 Disabled 组用 DISABLED_TEXT（浅色压
    # FILL 3.62:1 / 深色 3.48:1，与全局 QSS 的 :disabled 规则同一档）。
    for grp in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        p.setColor(grp, QPalette.ColorRole.Text, QColor(c["LABEL"]))
        p.setColor(grp, QPalette.ColorRole.WindowText, QColor(c["LABEL"]))
        p.setColor(grp, QPalette.ColorRole.ButtonText, QColor(c["LABEL"]))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText,
                 QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role,
                   QColor(c["DISABLED_TEXT"]))
    app.setPalette(p)


# ---- 深色标题栏(Windows) ----
def set_dark_title_bar(widget, dark: bool):
    """让 DWM 把这个窗口的原生标题栏画成深色(Win10 20H1+/Win11)。

    深色主题下窗口内容全黑、标题栏却是系统浅色, 一截白条很扎眼。
    属性编号 20 是 DWMWA_USE_IMMERSIVE_DARK_MODE 的现行值, 旧预览版是 19,
    两个都试; 非Windows/旧系统/调用失败一律静默(只是标题栏不跟随)。
    """
    if sys.platform != "win32" or not dark:
        return
    try:
        import ctypes
        from PySide6.QtWidgets import QWidget
        if not isinstance(widget, QWidget) or not widget.isWindow():
            return
        hwnd = int(widget.winId())
        val = ctypes.c_int(1)
        dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
        for attr in (20, 19):
            if dwm(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                break
    except Exception:
        pass


def install_dark_title_bars(app):
    """深色主题: 之后每个顶层窗口(主窗/对话框/菜单/提示)一显示就把
    标题栏切深色。只在深色模式装事件过滤器——浅色模式零开销。"""
    if sys.platform != "win32":
        return
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QWidget

    class _Filter(QObject):
        def eventFilter(self, obj, ev):
            # 先比事件类型(整数比较最便宜), 再做类型判断
            if ev.type() == QEvent.Type.Show and isinstance(obj, QWidget) \
                    and obj.isWindow():
                set_dark_title_bar(obj, True)
            return False

    f = _Filter(app)
    app.installEventFilter(f)
    app._dark_title_filter = f      # 持有引用防GC


def resolve_mode(mode: str) -> str:
    if mode in ("light", "dark"):
        return mode
    # system
    try:
        from PySide6.QtGui import QGuiApplication
        scheme = QGuiApplication.styleHints().colorScheme()
        return "dark" if scheme.name == "Dark" else "light"
    except Exception:
        return "light"


def apply_theme(app, mode: str = "system"):
    global _current, _current_mode
    resolved = resolve_mode(mode)
    _current_mode = resolved
    _current = dict(LIGHT if resolved == "light" else DARK)
    _set_module_colors(_current)
    app.setStyleSheet(_build_qss(_current, resolved))
    _apply_palette(app, _current)
    from PySide6.QtGui import QFont
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    f.setPointSize(10)
    app.setFont(f)
    if resolved == "dark":
        install_dark_title_bars(app)
