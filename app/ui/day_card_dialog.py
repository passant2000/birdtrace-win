# -*- coding: utf-8 -*-
"""今日收获卡对话框(WP-CARD, 收口与长远§9): 一张卡告诉鸟友今天拍了什么。

日期下拉(默认参数日期, 否则库里最新一天)+鸟点下拉(当天多点多「全部」)
+显示鸟点开关(旁注「发稀有鸟之前记得关」)+版式/分辨率/主题, 左侧大预览
(−/＋/适应窗口/100% 缩放, Ctrl+滚轮, 高DPI按设备像素比渲染不糊),
「复制到剪贴板」「保存为图片…」。2026-12-14 重做: 开窗即大预览(不再
邮票小图)、右栏 QGridLayout 严格同列对齐、动作钮宽度随内容自适应不截断、
带最大化按钮与窗口尺寸记忆。选项经 prefs 记忆(键 dlg:day_card),
保存起始目录用途名 day_card。入口: 工具菜单(时间线 actions, WP-TL)、
导入小结「生成今日收获卡」(本包接到 open_day_card_dialog)。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFontMetrics, QGuiApplication, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from ..core import prefs
from ..core.sharecard import XHS_LAYOUTS, build_day_card
from ..i18n import t
from ..theme.widgets import (ElideLabel, SegmentedControl, ToggleSwitch,
                             make_card, panel_width_of, square_button)

PREVIEW_OUT = 2000        # 预览恒为2000(快); 导出按分辨率档位重渲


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


class _DayPreview(QLabel):
    """预览标签(居中贴图); Ctrl+滚轮缩放, 不拦普通滚轮(照常滚动页面)。"""

    def __init__(self, host):
        super().__init__()
        self._host = host
        self.setAlignment(Qt.AlignCenter)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            d = e.angleDelta().y()
            if d:
                self._host._view_zoom(1.1 if d > 0 else 1 / 1.1)
            e.accept()
            return
        e.ignore()


class DayCardDialog(QDialog):
    """范围/样式(右) + 大预览(左); 复制与保存不动现有单卡/批量卡逻辑。"""

    def __init__(self, lib, win, date=None, parent=None):
        super().__init__(parent or win)
        self.lib = lib
        self.win = win
        self.setWindowTitle(t("今日收获卡", "Day's haul card"))
        self.setModal(True)
        # 真窗口(带最大化/最小化钮, 0.8.5 分享卡同款待遇)
        self.setWindowFlags(Qt.Window | Qt.WindowTitleHint
                            | Qt.WindowMinMaxButtonsHint
                            | Qt.WindowCloseButtonHint)
        self.setMinimumSize(920, 620)
        self._view = {"mode": "fit"}     # 预览缩放: fit=适应 | pct=百分比
        self._view_s = 1.0               # 预览逻辑px/卡物理px
        self._img_cache = {}             # 高清解码缓存(换天才清, 见下)
        self._build_ui(date)
        self._update()
        # 开窗尺寸(照 ShareDialog 0.8.5): 竖卡按高适配+右栏宽, 不默认最大化;
        # 上次手动调过则记忆恢复(prefs 键 dlg:day_card 的 w/h/max)
        scr = QGuiApplication.primaryScreen().availableGeometry()
        h = scr.height() - 48
        w = min(scr.width() - 80, round(h * 0.72) + self._panel_w + 64)
        g = prefs.recall(self.lib, "day_card")
        gw, gh = g.get("w"), g.get("h")
        if (isinstance(gw, int) and isinstance(gh, int)
                and gw >= self.minimumWidth()
                and gh >= self.minimumHeight()):
            w, h = gw, gh
        self.resize(w, h)
        if g.get("max"):
            self.setWindowState(self.windowState()
                                | Qt.WindowState.WindowMaximized)

    # ---------- 界面 ----------
    def _build_ui(self, date):
        m = prefs.recall(self.lib, "day_card")
        root = QHBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(12)

        # ---- 左: 缩放工具条 + 预览 ----
        left = QVBoxLayout()
        left.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        # −/＋: square_button 清掉全局按钮内边距(照 ShareDialog, 字形不裁)
        self.vz_out = square_button("−", 38)
        self.vz_out.setToolTip(t("缩小预览", "Zoom out preview"))
        self.vz_out.setAccessibleName(self.vz_out.toolTip())
        self.vz_out.clicked.connect(lambda: self._view_zoom(1 / 1.25))
        self.vz_pct = QLabel(t("适应", "Fit"))
        self.vz_pct.setMinimumWidth(56)
        self.vz_pct.setAlignment(Qt.AlignCenter)
        self.vz_in = square_button("＋", 38)
        self.vz_in.setToolTip(t("放大预览", "Zoom in preview"))
        self.vz_in.setAccessibleName(self.vz_in.toolTip())
        self.vz_in.clicked.connect(lambda: self._view_zoom(1.25))
        self.vz_fit = QPushButton(t("适应窗口", "Fit window"))
        self.vz_fit.setCursor(Qt.PointingHandCursor)
        self.vz_fit.clicked.connect(self._view_fit)
        self.vz_100 = QPushButton("100%")
        self.vz_100.setCursor(Qt.PointingHandCursor)
        self.vz_100.clicked.connect(lambda: self._view_set(1.0))
        for w_ in (self.vz_out, self.vz_pct, self.vz_in, self.vz_fit,
                   self.vz_100):
            bar.addWidget(w_)
        bar.addStretch(1)
        self.zoom_hint = ElideLabel(
            t("Ctrl+滚轮缩放预览", "Ctrl+wheel to zoom preview"))
        self.zoom_hint.setObjectName("Hint")
        bar.addWidget(self.zoom_hint, 1)
        left.addLayout(bar)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.preview = _DayPreview(self)
        self.scroll.setWidget(self.preview)
        left.addWidget(self.scroll, 1)
        root.addLayout(left, 1)

        # ---- 右: 面板(可滚动) + 底部动作钮 ----
        right = QVBoxLayout()
        right.setSpacing(10)
        panel = QScrollArea()
        panel.setWidgetResizable(True)
        # 长标签不顶出横向滚动条(照 ShareDialog 0.8.6)
        panel.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        host = QWidget()
        pv = QVBoxLayout(host)
        pv.setContentsMargins(0, 0, 8, 0)
        pv.setSpacing(10)

        # 两卡标签列同宽: 取两卡全部行标签的最宽文字, 统一定宽——
        # 「日期/鸟点/版式/分辨率/主题/拍摄者」输入控件严格同一起始 X
        probe = QLabel()
        probe.ensurePolished()
        fm = QFontMetrics(probe.font())
        label_w = max(fm.horizontalAdvance(txt) for txt in (
            t("日期", "Date"), t("鸟点", "Spot"), t("版式", "Layout"),
            t("分辨率", "Resolution"), t("主题", "Theme"),
            t("拍摄者", "Photographer"),
            t("显示鸟点", "Show birding spot"))) + 8

        def grow(txt: str) -> QLabel:
            lb = QLabel(txt)
            lb.setFixedWidth(label_w)
            return lb

        range_card, rg = make_card(t("范围", "Range"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)
        grid.addWidget(grow(t("日期", "Date")), 0, 0)
        self.date_combo = QComboBox()
        self.date_combo.setCursor(Qt.PointingHandCursor)
        for d in self._dates(date):
            self.date_combo.addItem(d, d)
        if date:
            i = self.date_combo.findData(date)
            if i >= 0:
                self.date_combo.setCurrentIndex(i)
        self.date_combo.currentIndexChanged.connect(self._on_date_changed)
        grid.addWidget(self.date_combo, 0, 1)
        grid.addWidget(grow(t("鸟点", "Spot")), 1, 0)
        self.spot_combo = QComboBox()
        self.spot_combo.setCursor(Qt.PointingHandCursor)
        self._fill_spots()
        self.spot_combo.currentIndexChanged.connect(lambda _i: self._update())
        grid.addWidget(self.spot_combo, 1, 1)
        rg.addLayout(grid)
        pv.addWidget(range_card)

        style_card, sc = make_card(t("样式", "Style"))
        sgrid = QGridLayout()
        sgrid.setHorizontalSpacing(10)
        sgrid.setVerticalSpacing(10)
        sgrid.setColumnStretch(1, 1)
        r = 0
        sgrid.addWidget(grow(t("版式", "Layout")), r, 0)
        self.lay_seg = SegmentedControl(
            [t("竖 3:5", "3:5"), t("标准 3:4", "3:4")],
            current=prefs.clamp_idx(m.get("lay"), 0, 2))
        self.lay_seg.changed.connect(lambda _i: self._update())
        sgrid.addWidget(self.lay_seg, r, 1)
        r += 1
        sgrid.addWidget(grow(t("分辨率", "Resolution")), r, 0)
        self.res_seg = SegmentedControl(
            [t("标准 2000", "2000"), t("高清 3000", "3000")],
            current=prefs.clamp_idx(m.get("res"), 0, 2))
        self.res_seg.setToolTip(
            t("预览恒为2000; 复制/保存按此档渲染",
              "Preview renders at 2000; copy/save uses this"))
        self.res_seg.changed.connect(lambda _i: self._update_size_hint())
        sgrid.addWidget(self.res_seg, r, 1)
        r += 1
        sgrid.addWidget(grow(t("主题", "Theme")), r, 0)
        self.theme_seg = SegmentedControl(
            [t("浅色", "Light"), t("深色", "Dark")],
            current=prefs.clamp_idx(m.get("theme"), 0, 2))
        self.theme_seg.changed.connect(lambda _i: self._update())
        sgrid.addWidget(self.theme_seg, r, 1)
        r += 1
        sgrid.addWidget(grow(t("拍摄者", "Photographer")), r, 0)
        # 拍摄者(照单卡/批量卡): 默认=上次输入, 没有才落库级默认署名;
        # 留空允许(底行只有「N 种 · M 张」)
        self.name_edit = QLineEdit(
            m["photographer"] if isinstance(m.get("photographer"), str)
            else self.lib.copyright_defaults_get().get("creator", ""))
        self.name_edit.setPlaceholderText(t("你的名字", "Your name"))
        self.name_edit.setClearButtonEnabled(True)
        self.name_edit.textChanged.connect(lambda _t: self._update())
        sgrid.addWidget(self.name_edit, r, 1)
        r += 1
        sgrid.addWidget(grow(t("显示鸟点", "Show birding spot")), r, 0)
        spot_cell = QWidget()
        slot = QHBoxLayout(spot_cell)
        slot.setContentsMargins(0, 0, 0, 0)
        slot.addStretch(1)
        self.spot_toggle = ToggleSwitch(bool(m.get("spot", True)))
        self.spot_toggle.toggled.connect(lambda _on: self._update())
        slot.addWidget(self.spot_toggle)
        sgrid.addWidget(spot_cell, r, 1)
        r += 1
        # 鸟点=精确位置(防盗猎/骚扰), 发稀有鸟前手动关(照批量卡同款提示)
        spot_hint = QLabel(t("发稀有鸟之前记得关",
                             "Turn this off before posting a rarity"))
        spot_hint.setObjectName("Hint")
        spot_hint.setWordWrap(True)
        sgrid.addWidget(spot_hint, r, 0, 1, 2)
        r += 1
        # 导出像素尺寸提示(随版式/分辨率档实时刷新, 说明2000/3000的含义)
        self.size_hint = QLabel()
        self.size_hint.setObjectName("Hint")
        self.size_hint.setWordWrap(True)
        sgrid.addWidget(self.size_hint, r, 0, 1, 2)
        sc.addLayout(sgrid)
        pv.addWidget(style_card)
        pv.addStretch(1)
        panel.setWidget(host)
        right.addWidget(panel, 1)

        # 动作(右栏底部固定, 不随选项滚动)
        row = QHBoxLayout()
        self.b_copy = QPushButton(t("复制到剪贴板", "Copy to clipboard"))
        self.b_copy.setObjectName("Primary")
        self.b_copy.setCursor(Qt.PointingHandCursor)
        self.b_copy.clicked.connect(self._copy)
        self.b_save = QPushButton(t("保存为图片…", "Save as image…"))
        self.b_save.setCursor(Qt.PointingHandCursor)
        self.b_save.clicked.connect(self._save)
        row.addWidget(self.b_copy, 1)
        row.addWidget(self.b_save, 1)
        right.addLayout(row)
        root.addLayout(right)

        # 右栏宽=内容自适应(照 ShareDialog 0.8.6): 滚动内容与底部动作行
        # 取宽者——按钮永不截断(中文/英文、100%/150%缩放都成立)
        w_row = self.b_copy.sizeHint().width() \
            + self.b_save.sizeHint().width() + 20
        self._panel_w = max(panel_width_of(host, 340, 480), w_row)
        panel.setFixedWidth(self._panel_w)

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
        # 换天=换一批照片, 高清解码缓存作废(键里含路径, 不清也只是占内存)
        self._img_cache.clear()
        self._fill_spots()
        self._update()

    # ---------- 渲染 ----------
    def _update_size_hint(self):
        """导出像素尺寸提示: 版式×分辨率档 → 实际 PNG 宽×高(与
        build_day_card 同式: round(设计总高×out/1600))。"""
        lay = ("3:5", "3:4")[self.lay_seg.currentIndex()]
        out = (2000, 3000)[self.res_seg.currentIndex()]
        k = out / 1600
        self.size_hint.setText(
            t(f"导出尺寸 {out} × {round(XHS_LAYOUTS[lay][0] * k)} 像素",
              f"Export size {out} × {round(XHS_LAYOUTS[lay][0] * k)} px"))

    def _update(self):
        self._update_size_hint()
        d = self._cur_date()
        if not d:
            return                      # 空库: 无日期可渲
        self._img = build_day_card(
            self.lib, d, self._cur_spot(),
            layout=("3:5", "3:4")[self.lay_seg.currentIndex()],
            theme="dark" if self.theme_seg.currentIndex() == 1 else "light",
            show_spot=self.spot_toggle.isChecked(),
            photographer=self.name_edit.text().strip(),
            out_size=PREVIEW_OUT,
            _cache=self._img_cache)
        self._show_preview()

    def _export_img(self):
        """导出用整卡: 按分辨率档位(标准2000/高清3000)重渲一版(照片解码
        走同一份缓存, 增量成本只是合成)。"""
        d = self._cur_date()
        if not d:
            return None
        return build_day_card(
            self.lib, d, self._cur_spot(),
            layout=("3:5", "3:4")[self.lay_seg.currentIndex()],
            theme="dark" if self.theme_seg.currentIndex() == 1 else "light",
            show_spot=self.spot_toggle.isChecked(),
            photographer=self.name_edit.text().strip(),
            out_size=(2000, 3000)[self.res_seg.currentIndex()],
            _cache=self._img_cache)

    # ---- 预览缩放(看图辅助, 不影响出片分辨率; 高DPI按设备像素比出图) ----
    def _show_preview(self):
        img = getattr(self, "_img", None)
        if img is None or img.isNull():
            return
        dpr = max(1.0, float(self.devicePixelRatioF()))
        if self._view["mode"] == "fit":
            # 整卡一屏看全: 视口真实尺寸适配(开窗时机见 showEvent)
            vw = max(240, self.scroll.viewport().width() - 24)
            vh = max(300, self.scroll.viewport().height() - 24)
            scaled = img.scaled(round(vw * dpr), round(vh * dpr),
                                Qt.KeepAspectRatio, Qt.SmoothTransformation)
        else:
            pct = self._view["pct"]
            lw = max(40, round(img.width() * pct))
            lh = max(40, round(img.height() * pct))
            scaled = img.scaled(round(lw * dpr), round(lh * dpr),
                                Qt.KeepAspectRatio, Qt.SmoothTransformation)
        pm = QPixmap.fromImage(scaled)
        pm.setDevicePixelRatio(dpr)     # 逻辑尺寸=物理/dpr: 高分屏不再糊
        self.preview.setPixmap(pm)
        self._view_s = (pm.width() / dpr) / max(1, img.width())
        self.vz_pct.setText(t("适应", "Fit")
                            if self._view["mode"] == "fit"
                            else f"{round(self._view_s * 100)}%")

    def _view_zoom(self, factor: float):
        self._view_set(self._view_s * factor)

    def _view_set(self, pct: float):
        self._view = {"mode": "pct", "pct": min(4.0, max(0.1, pct))}
        self._show_preview()

    def _view_fit(self):
        self._view = {"mode": "fit"}
        self._show_preview()

    def showEvent(self, e):
        super().showEvent(e)
        # 开窗即大预览: __init__ 时视口还没布局(旧版靠它算出邮票小图);
        # 显示后立即按真实视口重排, 布局落定后再补一刀(singleShot)
        self._show_preview()
        QTimer.singleShot(0, self._show_preview)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._view["mode"] == "fit":
            self._show_preview()

    # ---------- 动作 ----------
    def _copy(self):
        from PySide6.QtWidgets import QApplication
        img = self._export_img()
        if img is not None and not img.isNull():
            QApplication.clipboard().setPixmap(QPixmap.fromImage(img))

    def _save(self):
        img = self._export_img()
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
        """关窗记住版式/分辨率/主题/拍摄者/显示鸟点+窗口尺寸(prefs, WP-P)。"""
        prefs.remember(self.lib, "day_card", {
            "lay": self.lay_seg.currentIndex(),
            "theme": self.theme_seg.currentIndex(),
            "res": self.res_seg.currentIndex(),
            "photographer": self.name_edit.text(),
            "spot": self.spot_toggle.isChecked(),
            "w": self.width(),
            "h": self.height(),
            "max": bool(self.windowState() & Qt.WindowState.WindowMaximized)})
        super().done(r)
