# -*- coding: utf-8 -*-
"""使用指南对话框(WP-Q4): 左侧章节列表 + 右侧只读文本。

内容来自 assets/data/help_guide.txt(中文界面)/help_guide_en.txt(英文界面,
文件不存在时退回中文), 章节按「行首是 ## 」切分; 末尾固定追加一节
「快捷键」(静态表, 与查看器/时间线现状一致)。两个内容文件都不存在时
显示「使用指南尚未随包提供」。入口: 侧栏「帮助」/ 主窗口 F1 / 关于页
「使用指南」, 三处共用主窗口 show_help() 里的同一个非模态实例;
设置页「申请方法详见使用说明」链接经 show_help(chapter="申请") 定位
到标题含关键字的那一章(WP-KEYS)。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QListWidget,
                               QTextBrowser, QVBoxLayout)

from ..i18n import t, lang


class HelpDialog(QDialog):
    """使用指南: 章节列表(左) + QTextBrowser只读文本(右)。"""

    def __init__(self, lib, parent=None):
        super().__init__(parent)
        self.lib = lib
        self.setWindowTitle(t("使用指南", "User guide"))
        self.resize(880, 620)
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 14, 14, 14)
        body = QHBoxLayout()
        body.setSpacing(10)
        self.chapter_list = QListWidget()
        self.chapter_list.setFixedWidth(190)
        self.text = QTextBrowser()
        self.text.setReadOnly(True)
        self.text.setOpenExternalLinks(True)
        body.addWidget(self.chapter_list)
        body.addWidget(self.text, 1)
        v.addLayout(body, 1)

        self._chapters = self._load_chapters()
        for title, _txt in self._chapters:
            self.chapter_list.addItem(title)
        self.chapter_list.currentRowChanged.connect(self._show_chapter)
        if self._chapters:
            self.chapter_list.setCurrentRow(0)
        else:
            self.text.setPlainText(t("使用指南尚未随包提供",
                                     "The user guide is not included in "
                                     "this package"))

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

    def _shortcuts_chapter(self) -> tuple[str, str]:
        """固定快捷键表(不随内容文件变): 查看器/时间线多选现有按键。"""
        rows = (
            (t("查看器", "Photo viewer"),
             t("← → 切换照片 · Esc 关闭 · 1~5 打星 · 0 清星 · "
               "K/P/X/U 保留/待定/拒绝/清除标记",
               "← → switch photos · Esc close · 1–5 rate · 0 clear · "
               "K/P/X/U keep/pending/reject/unmark")),
            (t("时间线多选", "Timeline select mode"),
             t("同样支持 1~5 打星与 0 / K / P / X / U；选区 Shift+点击选范围",
               "Same keys: 1–5 and 0 / K / P / X / U; Shift+click extends "
               "the selection by range")),
        )
        lines = [t("以下快捷键在照片查看器与时间线多选里通用：",
                   "These shortcuts work in the photo viewer and the "
                   "timeline's select mode:")]
        for name, desc in rows:
            lines.append(f"{name}\n    {desc}")
        return (t("快捷键", "Shortcuts"), "\n".join(lines))

    # ---- 行为 ----
    def _show_chapter(self, row: int):
        if not (0 <= row < len(self._chapters)):
            return
        _title, txt = self._chapters[row]
        self.text.setPlainText(txt)

    def show_chapter_containing(self, text: str) -> bool:
        """公开接口(WP-KEYS): 选中标题里含 text 的第一章并显示正文
        (setCurrentRow 触发 currentRowChanged → _show_chapter);
        找不到返回 False 且当前章不动。"""
        for row, (title, _txt) in enumerate(self._chapters):
            if text in title:
                self.chapter_list.setCurrentRow(row)
                return True
        return False
