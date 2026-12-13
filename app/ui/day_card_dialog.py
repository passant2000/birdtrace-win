# -*- coding: utf-8 -*-
"""今日收获卡对话框(WP-CARD, 收口与长远§9): 一张卡告诉鸟友今天拍了什么。

日期下拉(默认参数日期, 否则库里最新一天)+鸟点下拉(当天多点多「全部」)
+显示鸟点开关(旁注「发稀有鸟之前记得关」)+版式/主题, 左侧实时预览,
「复制到剪贴板」「保存为图片…」。选项经 prefs 记忆(键 dlg:day_card),
保存起始目录用途名 day_card。入口: 工具菜单(时间线 actions, WP-TL)、
导入小结「生成今日收获卡」(本包接到 open_day_card_dialog)。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QScrollArea,
                               QVBoxLayout)

from ..core import prefs
from ..core.sharecard import build_day_card
from ..i18n import t
from ..theme.widgets import SegmentedControl, ToggleSwitch, make_card


def day_dates(lib) -> list[str]:
    """可出收获卡的日期(当天有主鸟记录且非拒绝), 最新在前; 口径与
    day_card_data 一致(rank=1, 非拒绝)。"""
    rows = lib.conn.execute(
        "SELECT DISTINCT substr(v.taken_at,1,10) d FROM v_records v "
        "JOIN photos p ON p.id=v.photo_id "
        "WHERE v.rank=1 AND (p.pick IS NULL OR p.pick<>'reject') "
        "ORDER BY d DESC").fetchall()
    return [r["d"] for r in rows if r["d"]]


def open_day_card_dialog(lib, win, date=None, parent=None):
    """打开今日收获卡(模态 exec)。签名固定(WP-TL 工具菜单与导入小结都调)。"""
    dlg = DayCardDialog(lib, win, date=date, parent=parent or win)
    return dlg.exec()


class DayCardDialog(QDialog):
    """范围/样式(右) + 预览(左); 复制与保存不动现有单卡/批量卡逻辑。"""

    def __init__(self, lib, win, date=None, parent=None):
        super().__init__(parent or win)
        self.lib = lib
        self.win = win
        self.setWindowTitle(t("今日收获卡", "Day's haul card"))
        self.setModal(True)
        self.resize(860, 900)
        self._build_ui(date)
        self._update()

    # ---------- 界面 ----------
    def _build_ui(self, date):
        m = prefs.recall(self.lib, "day_card")
        root = QHBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(12)

        # ---- 左: 预览 ----
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.scroll.setWidget(self.preview)
        root.addWidget(self.scroll, 1)

        # ---- 右: 范围 + 样式 + 动作 ----
        right = QVBoxLayout()
        right.setSpacing(10)

        range_card, rg = make_card(t("范围", "Range"))
        drow = QHBoxLayout()
        drow.addWidget(QLabel(t("日期", "Date")))
        self.date_combo = QComboBox()
        self.date_combo.setCursor(Qt.PointingHandCursor)
        for d in self._dates(date):
            self.date_combo.addItem(d, d)
        if date:
            i = self.date_combo.findData(date)
            if i >= 0:
                self.date_combo.setCurrentIndex(i)
        self.date_combo.currentIndexChanged.connect(self._on_date_changed)
        drow.addWidget(self.date_combo, 1)
        rg.addLayout(drow)
        srow = QHBoxLayout()
        srow.addWidget(QLabel(t("鸟点", "Spot")))
        self.spot_combo = QComboBox()
        self.spot_combo.setCursor(Qt.PointingHandCursor)
        self._fill_spots()
        self.spot_combo.currentIndexChanged.connect(lambda _i: self._update())
        srow.addWidget(self.spot_combo, 1)
        rg.addLayout(srow)
        right.addWidget(range_card)

        style_card, sc = make_card(t("样式", "Style"))
        lay_row = QHBoxLayout()
        lay_row.addWidget(QLabel(t("版式", "Layout")))
        self.lay_seg = SegmentedControl(
            [t("竖 3:5", "3:5"), t("横 3:4", "3:4")],
            current=prefs.clamp_idx(m.get("lay"), 0, 2))
        self.lay_seg.changed.connect(lambda _i: self._update())
        lay_row.addWidget(self.lay_seg, 1)
        sc.addLayout(lay_row)
        theme_row = QHBoxLayout()
        theme_row.addWidget(QLabel(t("主题", "Theme")))
        self.theme_seg = SegmentedControl(
            [t("浅色", "Light"), t("深色", "Dark")],
            current=prefs.clamp_idx(m.get("theme"), 0, 2))
        self.theme_seg.changed.connect(lambda _i: self._update())
        theme_row.addWidget(self.theme_seg, 1)
        sc.addLayout(theme_row)
        # 拍摄者(照单卡/批量卡): 默认=上次输入, 没有才落库级默认署名;
        # 留空允许(底行只有「N 种 · M 张」)
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel(t("拍摄者", "Photographer")))
        self.name_edit = QLineEdit(
            m["photographer"] if isinstance(m.get("photographer"), str)
            else self.lib.copyright_defaults_get().get("creator", ""))
        self.name_edit.setPlaceholderText(t("你的名字", "Your name"))
        self.name_edit.setClearButtonEnabled(True)
        self.name_edit.textChanged.connect(lambda _t: self._update())
        name_row.addWidget(self.name_edit, 1)
        sc.addLayout(name_row)
        spot_row = QHBoxLayout()
        spot_row.addWidget(QLabel(t("显示鸟点", "Show birding spot")))
        spot_row.addStretch(1)
        self.spot_toggle = ToggleSwitch(bool(m.get("spot", True)))
        self.spot_toggle.toggled.connect(lambda _on: self._update())
        spot_row.addWidget(self.spot_toggle)
        sc.addLayout(spot_row)
        # 鸟点=精确位置(防盗猎/骚扰), 发稀有鸟前手动关(照批量卡同款提示)
        spot_hint = QLabel(t("发稀有鸟之前记得关",
                             "Turn this off before posting a rarity"))
        spot_hint.setObjectName("Hint")
        spot_hint.setWordWrap(True)
        sc.addWidget(spot_hint)
        right.addWidget(style_card)
        right.addStretch(1)

        row = QHBoxLayout()
        b_copy = QPushButton(t("复制到剪贴板", "Copy to clipboard"))
        b_copy.setObjectName("Primary")
        b_copy.setCursor(Qt.PointingHandCursor)
        b_copy.clicked.connect(self._copy)
        b_save = QPushButton(t("保存为图片…", "Save as image…"))
        b_save.setCursor(Qt.PointingHandCursor)
        b_save.clicked.connect(self._save)
        row.addWidget(b_copy, 1)
        row.addWidget(b_save, 1)
        right.addLayout(row)
        root.addLayout(right)

    def _dates(self, date) -> list[str]:
        """日期下拉全集: 库里可出卡的日子, 参数日期不在库里也补进去。"""
        dates = day_dates(self.lib)
        if date and date not in dates:
            dates.insert(0, date)
        return dates

    def _day_spots(self) -> list[dict]:
        """所选日期(非拒绝、有主鸟记录)照片挂过的鸟点。"""
        d = self._cur_date()
        if not d:
            return []
        rows = self.lib.conn.execute(
            "SELECT DISTINCT p.spot_id, st.name AS name, "
            "  st.short_name AS short_name "
            "FROM photos p JOIN v_records v ON v.photo_id=p.id "
            "LEFT JOIN spots st ON st.id=p.spot_id "
            "WHERE v.rank=1 AND (p.pick IS NULL OR p.pick<>'reject') "
            "AND substr(v.taken_at,1,10)=? AND p.spot_id IS NOT NULL "
            "ORDER BY st.name", (d,)).fetchall()
        return [dict(r) for r in rows]

    def _fill_spots(self):
        """鸟点下拉: 当天多点多「全部」; 换日期尽量保住原选择。"""
        cur = self.spot_combo.currentData() \
            if self.spot_combo.count() else None
        self.spot_combo.blockSignals(True)
        self.spot_combo.clear()
        spots = self._day_spots()
        if len(spots) > 1:
            self.spot_combo.addItem(
                t(f"全部（{len(spots)} 处）", f"All ({len(spots)} spots)"),
                None)
        for r in spots:
            self.spot_combo.addItem(r["short_name"] or r["name"] or "?",
                                    r["spot_id"])
        if self.spot_combo.count() == 0:
            self.spot_combo.addItem(t("（无鸟点）", "(no spot)"), None)
            self.spot_combo.setEnabled(False)
        else:
            self.spot_combo.setEnabled(True)
            i = self.spot_combo.findData(cur)
            self.spot_combo.setCurrentIndex(i if i >= 0 else 0)
        self.spot_combo.blockSignals(False)

    def _cur_date(self):
        return self.date_combo.currentData()

    def _cur_spot(self):
        return self.spot_combo.currentData()

    def _on_date_changed(self, _i):
        self._fill_spots()
        self._update()

    # ---------- 渲染 ----------
    def _update(self):
        d = self._cur_date()
        if not d:
            return                      # 空库: 无日期可渲
        self._img = build_day_card(
            self.lib, d, self._cur_spot(),
            layout=("3:5", "3:4")[self.lay_seg.currentIndex()],
            theme="dark" if self.theme_seg.currentIndex() == 1 else "light",
            show_spot=self.spot_toggle.isChecked(),
            photographer=self.name_edit.text().strip(),
            out_size=2000)
        self._show_preview()

    def _show_preview(self):
        img = getattr(self, "_img", None)
        if img is None or img.isNull():
            return
        pm = QPixmap.fromImage(img)
        vw = max(200, self.scroll.viewport().width() - 16)
        vh = max(240, self.scroll.viewport().height() - 16)
        self.preview.setPixmap(pm.scaled(vw, vh, Qt.KeepAspectRatio,
                                         Qt.SmoothTransformation))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._show_preview()

    # ---------- 动作 ----------
    def _copy(self):
        from PySide6.QtWidgets import QApplication
        img = getattr(self, "_img", None)
        if img is not None and not img.isNull():
            QApplication.clipboard().setPixmap(QPixmap.fromImage(img))

    def _save(self):
        img = getattr(self, "_img", None)
        if img is None or img.isNull():
            return
        # 起始目录=上次保存的文件夹(prefs), 没有才落图片目录
        start = prefs.last_dir(self.lib, "day_card", Path.home() / "Pictures")
        path, _ = QFileDialog.getSaveFileName(
            self, t("保存今日收获卡", "Save day's haul card"),
            str(start / f"bird_day_{self._cur_date() or 'card'}.png"),
            t("PNG 图片 (*.png)", "PNG image (*.png)"))
        if path:
            img.save(path, "PNG")
            prefs.set_last_dir(self.lib, "day_card", path)

    def done(self, r):
        """关窗记住版式/主题/拍摄者/显示鸟点(prefs, WP-P 同款)。"""
        prefs.remember(self.lib, "day_card", {
            "lay": self.lay_seg.currentIndex(),
            "theme": self.theme_seg.currentIndex(),
            "photographer": self.name_edit.text(),
            "spot": self.spot_toggle.isChecked()})
        super().done(r)
