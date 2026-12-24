# -*- coding: utf-8 -*-
"""使用指南对话框(WP-Q4; 2026-12-14 重设计排版): 左侧章节目录卡 + 右侧阅读卡。

内容来自 assets/data/help_guide.txt(中文界面)/help_guide_en.txt(英文界面,
文件不存在时退回中文), 章节按「行首是 ## 」切分; 末尾固定追加一节
「快捷键」(八种场景全表, 与 packaging/使用指南.txt 一致)。两个内容文件
都不存在时显示「使用指南尚未随包提供」。入口: 侧栏「帮助」/ 主窗口 F1 /
关于页「使用指南」, 三处共用主窗口 show_help() 里的同一个非模态实例;
设置页「申请方法详见使用说明」链接经 show_help(chapter="申请") 定位
到标题含关键字的那一章(WP-KEYS)。

阅读体验(2026-12-14):
· 左侧目录卡: 小标题「目录」+ 舒适内边距的条目, 选中=蓝底白字胶囊,
  过长标题省略号+完整 tooltip;
· 右侧阅读卡: 章节大标题 + A-/字号/A+ (13..20px, 记忆到 prefs) + 分隔线
  + QTextBrowser(无边框, 大内边距), 正文按结构化 HTML 排版——指南 .txt
  的硬折行按 CJK/ASCII 边界重新拼段, 顶级 · 条目/子条目 - 渲染成列表,
  章首导语渲染成柔和 callout, 末尾版权行渲染成弱化页脚;
· 行内排版: **加粗**、`代码`/CLI 参数走等宽药丸、「UI名称」高亮、
  网址可点(占位 https://<项目名>.pages.dev 只做代码样式不做死链);
· 窗口尺寸/最大化/字号记忆在 prefs(键 help_dialog), 带最小化/最大化按钮。
"""
from __future__ import annotations

import html
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFrame, QHBoxLayout,
                               QLabel, QListWidget, QListWidgetItem,
                               QPushButton, QSizePolicy, QTextBrowser,
                               QVBoxLayout)

from .. import theme
from ..core import prefs
from ..i18n import t, lang

_FONT_MIN, _FONT_MAX, _FONT_DEF = 13, 20, 15
_LEADIN_MAX = 48          # 中文冒号前导语超过这个长度就不再加粗
_EN_LEADIN_MAX = 76       # 英文冒号前导语上限(须无句号分隔)

# CJK 汉字/标点/箭头: 相邻两端都在此集合内(或紧贴中文括号/标点)时直接拼接
_CJK_RE = re.compile(
    r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f"
    r"\u2190-\u21ff·—…★「」『』]")
_NO_SPACE_AFTER = set("「『（【《—…")
_NO_SPACE_BEFORE = set("」』）】》、，。；：！？—…")


def _join_wrapped(parts: list[str]) -> str:
    """拼接硬折行: 相邻两端都是 CJK/标点(或紧贴开闭中文括号/标点)直接连,
    中英混排或英文续行补一个空格, 避免单词与 CLI 参数粘连。"""
    s = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if not s:
            s = p
        elif ((_CJK_RE.match(s[-1]) and _CJK_RE.match(p[0]))
              or s[-1] in _NO_SPACE_AFTER
              or p[0] in _NO_SPACE_BEFORE):
            s += p
        else:
            s += " " + p
    return s


class HelpDialog(QDialog):
    """使用指南: 目录卡(左) + 阅读卡(QTextBrowser 富文本, 右)。"""

    def __init__(self, lib, parent=None):
        super().__init__(parent)
        self.lib = lib
        self._title_full = ""
        self.setWindowTitle(t("使用指南", "User guide"))
        self.setWindowFlags(Qt.WindowType.Window
                            | Qt.WindowType.WindowTitleHint
                            | Qt.WindowType.WindowMinMaxButtonsHint
                            | Qt.WindowType.WindowCloseButtonHint)
        self.resize(1040, 700)
        self.setMinimumSize(780, 520)

        # 尺寸/字号接着上次(prefs, 键 help_dialog); lib=None 的调用方不记忆
        self._font_px = _FONT_DEF
        m: dict = {}
        if self.lib is not None:
            m = prefs.recall(self.lib, "help_dialog")
            try:
                w, h = int(m.get("w", 0)), int(m.get("h", 0))
                if w >= 780 and h >= 520:
                    self.resize(w, h)
                if m.get("max"):
                    self.setWindowState(
                        self.windowState() | Qt.WindowState.WindowMaximized)
            except (TypeError, ValueError):
                pass
            try:
                fpx = int(m.get("font_px", _FONT_DEF))
            except (TypeError, ValueError):
                fpx = _FONT_DEF
            self._font_px = min(_FONT_MAX, max(_FONT_MIN, fpx))

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)
        body = QHBoxLayout()
        body.setSpacing(14)
        root.addLayout(body, 1)

        # ---- 左: 目录卡 ----
        side = QFrame()
        side.setObjectName("Card")
        # V08: 目录栏不再截断最长章节标题「五、整理：鸟点、查重、标签与
        # 作品集、隔离区」。实测该 21 字标题宽 273px(13px MiSans), 加列表项
        # 左右内边距 20、竖向滚动条 8、卡片内边距 24 与 1px 边 → 需 ≥326;
        # 规格按 20 字估算的 300 实测仍被省略(截图 b3_help), 取 336 留余量;
        # 保持单行右省略, 对话框默认宽 1040 不变
        side.setFixedWidth(336)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(12, 12, 12, 12)
        sv.setSpacing(6)
        cap = QLabel(t("目录", "Contents"))
        cap.setStyleSheet(f"color:{theme.LABEL_2};font-size:12px;"
                          "font-weight:700;background:transparent;"
                          "padding:2px 4px;")
        sv.addWidget(cap)
        self.chapter_list = QListWidget()
        self.chapter_list.setStyleSheet(
            "QListWidget{background:transparent;border:none;outline:none;}"
            "QListWidget::item{padding:6px 10px;margin:1px 0;"
            f"border-radius:8px;font-size:13px;color:{theme.LABEL};}}"
            f"QListWidget::item:hover{{background:{theme.HOVER};}}"
            "QListWidget::item:selected{"
            f"background:{theme.BLUE};color:white;font-weight:600;}}")
        self.chapter_list.setWordWrap(False)
        self.chapter_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.chapter_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chapter_list.setVerticalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel)
        sv.addWidget(self.chapter_list, 1)
        body.addWidget(side)

        # ---- 右: 阅读卡 ----
        card = QFrame()
        card.setObjectName("Card")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)

        bar_wrap = QFrame()
        bar_wrap.setStyleSheet("background:transparent;border:none;")
        bar = QHBoxLayout(bar_wrap)
        bar.setContentsMargins(24, 14, 20, 12)
        bar.setSpacing(6)
        self._title_lbl = QLabel("")
        self._title_lbl.setStyleSheet(f"color:{theme.LABEL};font-size:18px;"
                                      "font-weight:700;background:transparent;")
        self._title_lbl.setWordWrap(False)
        self._title_lbl.setMinimumWidth(0)
        self._title_lbl.setSizePolicy(QSizePolicy.Policy.Ignored,
                                      QSizePolicy.Policy.Preferred)
        bar.addWidget(self._title_lbl, 1)
        btn_qss = (
            f"QPushButton{{background:{theme.FILL};color:{theme.LABEL};"
            "border:none;padding:4px 0;font-size:13px;font-weight:600;"
            "border-radius:8px;}"
            f"QPushButton:hover{{background:{theme.HOVER};}}"
            f"QPushButton:pressed{{background:{theme.PRESSED};}}"
            f"QPushButton:disabled{{color:{theme.DISABLED_TEXT};}}")
        self._btn_dec = QPushButton("A-")
        self._btn_dec.setToolTip(t("缩小正文字号", "Smaller body text"))
        self._btn_dec.setFixedWidth(36)
        self._btn_dec.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_dec.setAutoDefault(False)
        self._btn_dec.setDefault(False)
        self._btn_dec.setStyleSheet(btn_qss)
        self._btn_dec.clicked.connect(lambda: self._bump_font(-1))
        bar.addWidget(self._btn_dec)
        self._font_lbl = QLabel(f"{self._font_px}px")
        self._font_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._font_lbl.setFixedWidth(40)
        self._font_lbl.setStyleSheet(f"color:{theme.LABEL_2};font-size:12px;"
                                     "background:transparent;")
        bar.addWidget(self._font_lbl)
        self._btn_inc = QPushButton("A+")
        self._btn_inc.setToolTip(t("放大正文字号", "Larger body text"))
        self._btn_inc.setFixedWidth(36)
        self._btn_inc.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_inc.setAutoDefault(False)
        self._btn_inc.setDefault(False)
        self._btn_inc.setStyleSheet(btn_qss)
        self._btn_inc.clicked.connect(lambda: self._bump_font(1))
        bar.addWidget(self._btn_inc)
        self._sync_font_buttons()
        cv.addWidget(bar_wrap)

        div = QFrame()
        div.setFixedHeight(1)
        div.setStyleSheet(f"background:{theme.SEPARATOR};border:none;")
        cv.addWidget(div)

        self.text = QTextBrowser()
        self.text.setReadOnly(True)
        self.text.setFrameShape(QFrame.Shape.NoFrame)
        self.text.setOpenExternalLinks(True)
        self.text.document().setDocumentMargin(22)
        self.text.setStyleSheet(
            f"QTextBrowser{{background:transparent;border:none;"
            f"color:{theme.LABEL_2};}}")
        self.text.viewport().setStyleSheet("background:transparent;")
        cv.addWidget(self.text, 1)
        body.addWidget(card, 1)

        self._chapters = self._load_chapters()
        for title, _txt in self._chapters:
            it = QListWidgetItem(title)
            it.setToolTip(title)    # 目录过长省略时悬停看全名
            self.chapter_list.addItem(it)
        self.chapter_list.currentRowChanged.connect(self._show_chapter)
        if self._chapters:
            self.chapter_list.setCurrentRow(0)
        else:
            self._title_full = ""
            self._title_lbl.setText("")
            self.text.setPlainText(t("使用指南尚未随包提供",
                                     "The user guide is not included in "
                                     "this package"))

    # ---- 窗口记忆 ----
    def _save_prefs(self):
        """记住常规尺寸/最大化/字号(prefs, 键 help_dialog)。"""
        if self.lib is None:
            return
        try:
            g = self.normalGeometry() if self.isMaximized() \
                else self.geometry()
            w, h = max(780, int(g.width())), max(520, int(g.height()))
            prefs.remember(self.lib, "help_dialog",
                           {"w": w, "h": h,
                            "max": bool(self.isMaximized()),
                            "font_px": int(self._font_px)})
        except Exception:
            pass                # 设置表异常不拦关闭

    def done(self, r):
        self._save_prefs()
        super().done(r)

    def closeEvent(self, ev):
        self._save_prefs()
        super().closeEvent(ev)

    # ---- 内容 ----
    def _load_chapters(self) -> list[tuple[str, str]]:
        """读内容文件按 "## " 切章节(英文界面优先取 _en, 缺文件退回中文),
        末尾固定追加「快捷键」一节。"""
        from ..paths import assets_dir
        base = assets_dir() / "data"
        names = (["help_guide_en.txt", "help_guide.txt"]
                 if lang() == "en" else ["help_guide.txt"])
        txt = None
        for nm in names:
            f = base / nm
            if not f.exists():
                continue
            try:
                txt = f.read_text(encoding="utf-8")
                break
            except OSError:
                continue
        chapters: list[tuple[str, str]] = []
        if txt:
            cur_title = None
            cur_lines: list[str] = []
            for line in txt.splitlines():
                if line.startswith("## "):
                    if cur_title is not None:
                        chapters.append(
                            (cur_title, "\n".join(cur_lines).strip()))
                    cur_title = line[3:].strip()
                    cur_lines = []
                elif cur_title is not None:
                    cur_lines.append(line)
            if cur_title is not None:
                chapters.append((cur_title, "\n".join(cur_lines).strip()))
        if txt:
            chapters.append(self._shortcuts_chapter())   # 内容为空=连快捷键节也不挂
        return chapters

    def _shortcut_rows(self) -> list[tuple[str, list[tuple[str, str]]]]:
        """快捷键全表(八场景, 与 packaging/使用指南.txt 一致):
        [(场景, [(按键, 说明), …]), …]。"""
        return [
            (t("查看器", "Photo viewer"), [
                ("← →", t("上一张 / 下一张", "Previous / next photo")),
                ("Esc", t("关闭查看器", "Close the viewer")),
                ("1~5", t("打 1~5 星", "Rate 1–5 stars")),
                ("0", t("清除星级", "Clear the rating")),
                ("K / P / X / U",
                 t("保留 / 待定 / 拒绝 / 清除标记",
                   "Keep / pending / reject / clear mark")),
            ]),
            (t("过片模式", "Culling mode"), [
                ("1~5", t("打星，留在当前张", "Rate, stay on the photo")),
                ("0", t("清除星级", "Clear the rating")),
                ("K / P / X", t("打标记并跳下一张", "Mark and advance")),
                ("U", t("清除标记，不前进", "Clear the mark, stay")),
                ("← →", t("前后一张", "Previous / next photo")),
                ("Enter / Space",
                 t("前进一张，不打标记", "Advance without marking")),
                ("Ctrl+Z", t("撤销上一步", "Undo the last step")),
                ("Esc", t("结束过片", "Finish the session")),
            ]),
            (t("时间线多选", "Timeline select mode"), [
                ("1~5", t("打星", "Rate 1–5 stars")),
                ("0", t("清星", "Clear the rating")),
                ("K / P / X / U",
                 t("保留 / 待定 / 拒绝 / 清除标记",
                   "Keep / pending / reject / clear mark")),
                ("Ctrl+Z", t("撤销上一步", "Undo the last step")),
                ("Shift+Click", t("头尾范围选择", "Select a range")),
            ]),
            (t("待复核页", "Review queue"), [
                ("↑ ↓", t("上一行 / 下一行", "Move up / down")),
                ("1~9", t("选第 n 个候选", "Pick the n-th candidate")),
                ("Enter", t("确认", "Confirm")),
                ("Esc", t("取消高亮", "Clear the highlight")),
            ]),
            (t("查重取舍", "Dedup & cull"), [
                ("Click / ← →", t("选中", "Select")),
                ("Double-click / V", t("查看器打开", "Open in the viewer")),
                ("Space / 1~8", t("标「不要」（=拒绝，再按一次撤回）",
                                  "Mark Drop (=reject; press again to undo)")),
                ("Enter", t("没标记的全保留并下一组",
                            "Keep the unmarked, go to the next group")),
                ("C", t("择优对比", "Pairwise compare")),
                ("D", t("只留建议", "Keep only the suggested photo")),
                ("K", t("撤回本组「不要」（=拒绝）", "Clear this group’s Drop (=reject) marks")),
                ("PgUp / PgDn", t("上一组 / 下一组", "Previous / next group")),
                ("Tab", t("收起 / 展开组列表", "Hide / show the group list")),
                ("Ctrl+Z", t("撤销", "Undo the last step")),
                ("Esc", t("关闭", "Close")),
            ]),
            (t("择优对比", "Pairwise compare"), [
                ("→ / K", t("右边更好", "Right is better")),
                ("X", t("右边不要（=拒绝）", "Drop the right one (=reject)")),
                ("Space", t("跳过", "Skip")),
                ("←", t("回退一步", "Undo a step")),
                ("Enter", t("完成", "Finish")),
                ("Esc", t("退出对比", "Exit compare")),
            ]),
            (t("临时识别页", "Quick ID page"), [
                ("← → ↑ ↓", t("选卡片", "Move between cards")),
                ("Delete", t("从列表移除（不删文件）",
                            "Remove from the list (never the file)")),
                ("Ctrl+V", t("粘贴截图或路径", "Paste a screenshot or paths")),
                ("Esc", t("取消画框（框选识别时）", "Cancel drawing a box")),
            ]),
            (t("全局", "Global"), [
                ("F1", t("打开使用指南", "Open this guide")),
            ]),
        ]

    def _shortcuts_chapter(self) -> tuple[str, str]:
        """固定快捷键表(不随内容文件变): 纯文本一份做正文镜像(排版版走
        _shortcuts_html 键帽药丸渲染)。"""
        lines = [t("以下是各场景的快捷键：", "Shortcuts for each context:")]
        for ctx, entries in self._shortcut_rows():
            lines.append(ctx)
            lines.extend(f"    {k}  {d}" for k, d in entries)
        return (t("快捷键", "Shortcuts"), "\n".join(lines))

    # ---- 行为 ----
    def _show_chapter(self, row: int):
        if not (0 <= row < len(self._chapters)):
            return
        title, txt = self._chapters[row]
        self._title_full = title
        self._title_lbl.setText(title)   # 全名先上; resizeEvent 里再按宽度省略
        self._sync_title_elide()
        is_sc = title == t("快捷键", "Shortcuts")
        self.text.setHtml(self._render_chapter_html(
            title, txt, self._font_px, is_shortcuts=is_sc))

    def show_chapter_containing(self, text: str) -> bool:
        """公开接口(WP-KEYS): 选中标题里含 text 的第一章并显示正文
        (setCurrentRow 触发 currentRowChanged → _show_chapter);
        找不到返回 False 且当前章不动; 已在该章时直接重渲染。"""
        for row, (title, _txt) in enumerate(self._chapters):
            if text in title:
                if self.chapter_list.currentRow() == row:
                    self._show_chapter(row)
                else:
                    self.chapter_list.setCurrentRow(row)
                return True
        return False

    # ---- 字号 ----
    def _sync_font_buttons(self):
        self._btn_dec.setEnabled(self._font_px > _FONT_MIN)
        self._btn_inc.setEnabled(self._font_px < _FONT_MAX)

    def _bump_font(self, delta: int):
        self._set_font_px(self._font_px + delta)

    def _set_font_px(self, px: int):
        new_px = min(_FONT_MAX, max(_FONT_MIN, int(px)))
        if new_px == self._font_px:
            return
        self._font_px = new_px
        self._font_lbl.setText(f"{self._font_px}px")
        self._sync_font_buttons()
        if self.lib is not None:
            prefs.remember(self.lib, "help_dialog",
                           {"font_px": int(self._font_px)})
        sb = self.text.verticalScrollBar()
        ratio = sb.value() / sb.maximum() if sb.maximum() > 0 else 0.0
        self._show_chapter(self.chapter_list.currentRow())
        if sb.maximum() > 0 and ratio > 0:
            sb.setValue(int(round(ratio * sb.maximum())))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._sync_title_elide()

    def _sync_title_elide(self):
        self._title_lbl.setToolTip(self._title_full)
        if not self._title_full:
            self._title_lbl.setText("")
            return
        fm = self._title_lbl.fontMetrics()
        avail = max(80, self._title_lbl.width() - 4)
        self._title_lbl.setText(fm.elidedText(self._title_full,
                                              Qt.TextElideMode.ElideRight,
                                              avail))

    # ---- HTML 排版 ----
    def _render_chapter_html(self, title: str, raw_text: str, font_px: int,
                             is_shortcuts: bool = False) -> str:
        body = (self._shortcuts_html(font_px) if is_shortcuts
                else self._body_html(raw_text, font_px))
        # Qt QTextDocument 认百分比行高(175%)更稳, 不认无单位 1.75
        css = (
            "body{"
            'font-family:"MiSans","HarmonyOS Sans SC","PingFang SC",'
            '"Microsoft YaHei UI","Segoe UI";'
            f"font-size:{font_px}px;line-height:175%;color:{theme.LABEL_2};}}"
            "p{margin:0 0 12px 0;line-height:175%;}"
            "li{margin:0 0 10px 0;line-height:175%;}"
            "ul{margin:4px 0 12px 0;}")
        return (f"<html><head><style>{css}</style></head>"
                f"<body>{body}</body></html>")

    def _body_html(self, raw: str, font_px: int) -> str:
        """把 .txt 正文解析成结构化块: 章首导语=callout, · 条目/- 子条目=
        列表(续行按 CJK/ASCII 边界拼回), 末尾 BirdTrace 版权行=弱化页脚。"""
        para: list[str] = []
        tops: list[list] = []   # [ [顶级条目行], [ [子条目行], … ] ]
        blocks: list[tuple[str, object]] = []

        def flush_para():
            if para:
                blocks.append(("p", _join_wrapped(para)))
                para.clear()

        def flush_bullets():
            if tops:
                blocks.append(("ul", list(tops)))
                tops.clear()

        for s in raw.splitlines():
            if not s.strip():
                flush_para()
                continue
            st = s.strip()
            if st.startswith("· "):
                flush_para()
                tops.append([[st[2:]], []])
            elif st.startswith("- "):
                if tops:
                    tops[-1][1].append([st[2:]])
                else:
                    tops.append([[st[2:]], []])   # 防御: 无顶级条目时当顶级
            elif s[0] in " \u3000" and tops:
                if s.startswith("      ") and tops[-1][1]:
                    tops[-1][1][-1].append(st)     # 子条目续行(6空格)
                else:
                    tops[-1][0].append(st)         # 顶级条目续行(4空格)
            else:
                flush_bullets()
                para.append(st)
        flush_para()
        flush_bullets()

        # 末尾版权行(如「BirdTrace 桌面版 · …」) → 弱化页脚
        footer = ""
        if blocks and blocks[-1][0] == "p":
            txt = str(blocks[-1][1])
            if txt.startswith("BirdTrace") and " · " in txt and len(txt) < 80:
                footer = html.escape(txt, quote=False)
                blocks.pop()

        # 章首导语: 位于第一个列表之前的开头段落 → callout
        ul_idx = next((i for i, (k, _v) in enumerate(blocks) if k == "ul"),
                      None)
        out: list[str] = []
        for i, (kind, payload) in enumerate(blocks):
            if kind == "p":
                inner = _inline(str(payload), font_px)
                if ul_idx is not None and i < ul_idx:
                    out.append(
                        f'<div style="background:{theme.FILL};'
                        f"border-left:3px solid {theme.BLUE};"
                        "border-radius:8px;padding:10px 14px;"
                        'margin:2px 0 14px 0;color:'
                        f'{theme.LABEL_2};">{inner}</div>')
                else:
                    out.append(f"<p>{inner}</p>")
            else:
                out.append(self._ul_html(payload, font_px))
        if footer:
            out.append(
                f'<div style="border-top:1px solid {theme.SEPARATOR};'
                f'margin-top:20px;padding-top:10px;color:{theme.LABEL_2};'
                f'font-size:{max(11, font_px - 2)}px;">{footer}</div>')
        return "".join(out)

    def _ul_html(self, entries: list, font_px: int) -> str:
        """顶级 · 条目列表, 子条目 - 嵌套成 <ul>(颜色跟随正文, 保持层级感)。"""
        parts = ['<ul style="margin:4px 0 14px 0;">']
        for top_lines, subs in entries:
            li = _inline(_join_wrapped(top_lines), font_px)
            if subs:
                sub = "".join(
                    f"<li>{_inline(_join_wrapped(sub_lines), font_px)}</li>"
                    for sub_lines in subs)
                li += f'<ul style="margin:4px 0 2px 0;">{sub}</ul>'
            parts.append(f"<li>{li}</li>")
        parts.append("</ul>")
        return "".join(parts)

    def _shortcuts_html(self, font_px: int) -> str:
        """快捷键节: 场景小标题 + 两列对齐表格(左键帽药丸、右说明;
        toPlainText 仍含全部场景名与按键说明)。"""
        out = [f'<p style="margin:0 0 8px 0;color:{theme.LABEL_2};">'
               f'{html.escape(t("以下是各场景的快捷键：",
                                "Shortcuts for each context:"))}</p>']
        for ctx, entries in self._shortcut_rows():
            out.append(
                f'<div style="font-size:{font_px + 1}px;font-weight:700;'
                f'color:{theme.LABEL};margin:18px 0 8px 0;">'
                f"{html.escape(ctx)}</div>")
            rows = []
            for idx, (keys, desc) in enumerate(entries):
                sep = (f"border-bottom:1px solid {theme.SEPARATOR};"
                       if idx < len(entries) - 1 else "")
                rows.append(
                    "<tr>"
                    f'<td width="210" style="padding:7px 14px 7px 2px;'
                    f'vertical-align:middle;{sep}">{_keys_html(keys, font_px)}</td>'
                    f'<td style="padding:7px 4px;vertical-align:middle;'
                    f'color:{theme.LABEL_2};{sep}">'
                    f"{html.escape(desc)}</td></tr>")
            out.append(
                '<table width="100%" cellspacing="0" cellpadding="0" '
                f'style="border-collapse:collapse;margin-bottom:6px;">'
                + "".join(rows) + "</table>")
        return "".join(out)


# ---- 行内排版 helpers(模块级纯函数) ----
def _code(s: str, font_px: int) -> str:
    """等宽代码药丸(`代码` / CLI 参数 / 占位网址); 短代码不断行。"""
    body = s.replace(" ", "&nbsp;").replace("-", "&#8209;") if len(s) <= 40 else s
    return (f'<code style="background-color:{theme.CHIP_BG};'
            f'color:{theme.LABEL};padding:1px 6px;border-radius:5px;'
            f"font-family:Consolas,'Courier New',monospace;"
            f'font-size:{max(11, int(font_px) - 1)}px;">'
            f"&nbsp;{body}&nbsp;</code>")


def _key(s: str, font_px: int) -> str:
    """键帽药丸(快捷键节)。"""
    return (f'<span style="background-color:{theme.CHIP_BG};'
            f'border:1px solid {theme.SEPARATOR};border-radius:4px;'
            f'padding:1px 6px;'
            f"font-family:Consolas,'Courier New',monospace;"
            f'font-size:{max(11, int(font_px) - 1)}px;'
            f'font-weight:600;color:{theme.LABEL};">'
            f"&nbsp;{html.escape(s)}&nbsp;</span>")


def _keys_html(keys: str, font_px: int) -> str:
    """"K / P / X / U" 拆成一颗颗键帽; "← →"/"1~5" 整串一颗。"""
    parts = [p.strip() for p in keys.split("/")]
    if len(parts) > 1 and all(0 < len(p) <= 12 for p in parts):
        sep = f'<span style="color:{theme.LABEL_3};"> / </span>'
        return sep.join(_key(p, font_px) for p in parts)
    return _key(keys.strip(), font_px)


def _link(url: str, label: str | None = None) -> str:
    return (f'<a href="{url}" style="color:{theme.BLUE};'
            f'text-decoration:none;">{html.escape(label or url)}</a>')


def _split_lead(raw: str) -> tuple[str, str]:
    """切出「导语：」前导(条目扫读的关键): 中文按全角冒号(≤48字且无句号),
    英文按冒号+空格(≤76字且无句末标点+空格)。返回 (前导含冒号, 余下文本)。"""
    i = raw.find("：")
    if 0 < i <= _LEADIN_MAX and "。" not in raw[:i]:
        return raw[:i + 1], raw[i + 1:]
    if raw and raw[0].isascii():
        j = raw.find(": ")
        if (0 < j <= _EN_LEADIN_MAX
                and not re.search(r"[.!?]\s", raw[:j])
                and "://" not in raw[:j + 3]):
            return raw[:j + 1], raw[j + 1:]
    return "", raw


def _inline_core(raw: str, font_px: int) -> str:
    """原始文本的行内排版(占位符保护法, 避免正则串扰已生成的 HTML 标签):
    `代码` / 占位网址 / CLI 参数 / 真实网址 / 裸域名 / **加粗** / 「UI名称」。"""
    tokens: list[str] = []

    def stash(html_frag: str) -> str:
        key = f"\x00T{len(tokens)}\x00"
        tokens.append(html_frag)
        return key

    s = raw
    # 1. `反引号代码`
    s = re.sub(r"`([^`]+)`",
               lambda m: stash(_code(html.escape(m.group(1)), font_px)), s)
    # 2. 占位网址(如 https://<项目名>.pages.dev / https://<project>.pages.dev) → 代码样式
    def _sub_placeholder_url(m: re.Match) -> str:
        full = m.group(0)
        url = full.rstrip(".,;:!?。，；：！？)）")
        tail = full[len(url):]
        return stash(_code(html.escape(url), font_px)) + tail

    s = re.sub(r"https?://[^\s<>（）()「」\"']*<[^>]+>[^\s<>（）()「」\"'。，,]*",
               _sub_placeholder_url, s)
    # 3. CLI 参数(--library <照片库目录> / --no-gpu)
    s = re.sub(r"(?<![\w-])(--[A-Za-z][\w-]*(?:\s+<[^>]+>)?)",
               lambda m: stash(_code(html.escape(m.group(1)), font_px)), s)
    # 4. 真实网址(末尾标点留在链接外)
    def _sub_url(m: re.Match) -> str:
        full = m.group(0)
        url = full.rstrip(".,;:!?。，；：！？)）")
        tail = full[len(url):]
        return stash(_link(url, url)) + tail

    s = re.sub(r"https?://[^\s<>「」\"'（）]+", _sub_url, s)
    # 5. 裸域名(高德官网与控制台)
    s = re.sub(r"(?<![\w./])(?:lbs|console)\.amap\.com",
               lambda m: stash(_link("https://" + m.group(0), m.group(0))), s)
    # 6. **加粗**
    s = re.sub(r"\*\*([^*]+)\*\*",
               lambda m: stash(f'<b style="color:{theme.LABEL};">'
                               f"{html.escape(m.group(1))}</b>"), s)
    # 7. 「UI名称」
    s = re.sub(r"(「[^」]+」)",
               lambda m: stash(f'<span style="color:{theme.LABEL};'
                               f'font-weight:600;">'
                               f"{html.escape(m.group(1))}</span>"), s)

    esc = html.escape(s, quote=False)
    for idx, frag in enumerate(tokens):
        esc = esc.replace(f"\x00T{idx}\x00", frag)
    return esc


def _inline(raw: str, font_px: int, leadin: bool = True) -> str:
    """段落/条目正文 → 行内排版 HTML(前导语加粗便于扫读)。"""
    if leadin:
        lead, rest = _split_lead(raw)
        if lead:
            return (f'<b style="color:{theme.LABEL};">'
                    f"{_inline_core(lead, font_px)}</b>"
                    f"{_inline_core(rest, font_px)}")
    return _inline_core(raw, font_px)
