# -*- coding: utf-8 -*-
"""年度年鉴页(1.0, 2026-11-20 按设计稿重做): 软件内直接预览 **A4 页面**
——与导出的 PDF 同一套排版(app/core/yearbook.py, 规范 §3.4 单一边界),
支持适应宽度/缩放预览; 页头选年份与导出(导出可选深浅主题+封面样式)。

数据全部真实: yearly_report / year_species / year_geo / year_timeline
/ year_month_stats / busiest_day(老库缺哪个字段/方法就降级省略),
不虚构位置、不重复照片填格。预览按窗口实际尺寸×DPR 取高清图, 缺的
大图后台线程补(绝不卡界面解码原图), 高分屏不再发糊。

页序与导出 PDF 完全一致(见 app/core/yearbook.py 模块头):
封面 → 年度回顾 → 年度节奏 → 年度足迹 → 今年新种 → 鸟种档案 → 十八图。
"""
from __future__ import annotations

import math

from PySide6.QtCore import (QObject, QRunnable, QSize, Qt, Signal,
                            QThreadPool)
from PySide6.QtGui import QColor, QGuiApplication, QPainter
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .. import media, theme
from ..core import prefs, yearbook as YB
from ..i18n import t


def preview_cap_px(need: float) -> int:
    """预览取图上限分档: 页面宽×缩放×DPR 决定实际需要多少像素
    (高分屏大窗取大图不发糊, 小窗取小图省内存)。"""
    if need <= 1024:
        return 1024
    if need <= 1536:
        return 1536
    return 2048


class _ThumbReady(QObject):
    """补图完成信号(工作线程 emit, 界面线程收): 只带 hash+尺寸。"""
    ready = Signal(str, int)


class _Preview(QWidget):
    """A4 页面竖向排布的预览画布(按毫米坐标系绘制, 与 PDF 同源)。"""

    GAP = 12

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc: YB.YearbookDoc | None = None
        self.fit = True
        self.factor = 1.0
        self.cap_provider = None        # 页面注入: 按缩放算取图上限
        self.setMinimumHeight(400)

    def set_doc(self, doc: YB.YearbookDoc | None):
        self.doc = doc
        self._relayout()

    def set_zoom(self, fit: bool, factor: float = 1.0):
        self.fit, self.factor = fit, factor
        self._relayout()

    def _k(self) -> float:
        if self.fit:
            return max(self.width(), 200) / YB.PAGE_W
        return 3.7795 * self.factor          # A4 @96dpi × 缩放

    def _ph(self) -> float:
        return YB.PAGE_H * self._k()

    def _apply_cap(self):
        """按当前缩放调整取图上限(值相同则 loader 内部不动)。"""
        if self.cap_provider is None or self.doc is None:
            return
        loader = self.doc.photo
        if hasattr(loader, "set_cap"):
            loader.set_cap(self.cap_provider())

    def _relayout(self):
        self._apply_cap()
        n = self.doc.page_count if self.doc else 1
        h = int(n * (self._ph() + self.GAP) + self.GAP)
        self.setMinimumHeight(h)
        self.updateGeometry()
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.fit:
            self._relayout()

    def sizeHint(self) -> QSize:
        n = self.doc.page_count if self.doc else 1
        return QSize(int(YB.PAGE_W * self._k()),
                     int(n * (self._ph() + self.GAP) + self.GAP))

    def paintEvent(self, e):
        self._apply_cap()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        # 预览台底色/页框线随主题(旧版写死浅灰, 深色主题下一块亮灰)
        p.fillRect(self.rect(), QColor(theme.VIEWER_BG))
        if self.doc is None:
            return
        k = self._k()
        pw, ph = YB.PAGE_W * k, YB.PAGE_H * k
        x = (self.width() - pw) / 2
        for i in range(self.doc.page_count):
            y = self.GAP + i * (ph + self.GAP)
            p.save()
            p.translate(x, y)
            self.doc.draw(p, i, k)
            p.restore()
            p.setPen(QColor(theme.SEP))
            p.drawRect(int(x), int(y), int(pw), int(ph))


class YearbookPage(QWidget):
    def __init__(self, lib, win):
        super().__init__()
        self.lib = lib
        self.win = win
        self._year = None
        self._doc = None
        self._memo_year = None          # 上次年份(WP-P): 首次 refresh 时套用
        self._tried: set = set()        # (hash, px) 本次文档已补过的图
        self._thumb_sig = _ThumbReady()
        self._thumb_sig.ready.connect(self._thumb_ready)
        self._build_ui()

    # ---------- UI ----------
    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 20)
        lay.setSpacing(12)

        from ..theme.widgets import PageHeader
        head = QHBoxLayout()
        self.title = PageHeader(
            t("年度年鉴", "Yearbook"),
            subtitle=t("回顾看数据与图表，这里出可导出 PDF 的成品。",
                       "The review page shows data and charts; this one "
                       "makes the exportable PDF."))
        head.addWidget(self.title, 1)
        self.year_combo = QComboBox()
        self.year_combo.setCursor(Qt.PointingHandCursor)
        self.year_combo.currentIndexChanged.connect(lambda _i: self.refresh())
        self.title.add_action(self.year_combo)
        self.zoom_combo = QComboBox()
        self.zoom_combo.setCursor(Qt.PointingHandCursor)
        for label, data in ((t("适应宽度", "Fit width"), ("fit", 1.0)),
                            ("75%", (False, 0.75)), ("100%", (False, 1.0)),
                            ("125%", (False, 1.25))):
            self.zoom_combo.addItem(label, data)
        # WP-P: 记住上次的年份与预览缩放档
        m = prefs.recall(self.lib, "yearbook_page")
        if isinstance(m.get("year"), str):
            self._memo_year = m["year"]
        self.zoom_combo.setCurrentIndex(prefs.clamp_idx(m.get("zoom"), 0, 4))
        self.zoom_combo.currentIndexChanged.connect(self._zoom_changed)
        self.title.add_action(self.zoom_combo)
        # 旧「年度报告」对话框现在只作为年鉴的长图导出形式保留(发朋友圈/
        # 群里的竖版长图); 年度功能的入口统一是本页(2026-11-30审视)
        self.poster_btn = QPushButton(t("报告长图…", "Report image…"))
        self.poster_btn.setCursor(Qt.PointingHandCursor)
        self.poster_btn.setToolTip(t(
            "导出适合发朋友圈/群里的竖版年度长图（年鉴的另一种形式）",
            "Export a tall annual report image for sharing (the yearbook "
            "in image form)"))
        self.poster_btn.clicked.connect(self._export_poster)
        self.title.add_action(self.poster_btn)
        self.pdf_btn = QPushButton(t("导出年鉴 PDF…", "Export yearbook PDF…"))
        self.pdf_btn.setObjectName("Primary")
        self.pdf_btn.setCursor(Qt.PointingHandCursor)
        self.pdf_btn.clicked.connect(self._export_pdf)
        self.title.add_action(self.pdf_btn)
        lay.addLayout(head)

        self.hint = QLabel(t("下方为 A4 页面预览，与导出的 PDF 排版一致（浅色主题）。",
                             "A4 page preview below — identical layout to the "
                             "exported PDF (light theme)."))
        self.hint.setObjectName("Hint")
        lay.addWidget(self.hint)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.preview = _Preview()
        self.preview.cap_provider = self._preview_cap
        self.scroll.setWidget(self.preview)
        lay.addWidget(self.scroll, 1)
        self._zoom_changed(self.zoom_combo.currentIndex())   # 套用记住的缩放档

    def on_page_hidden(self):
        pass

    # ---------- 数据 ----------
    def _years(self) -> list[str]:
        rows = self.lib.conn.execute(
            "SELECT DISTINCT substr(COALESCE(e.dt_original, p.added_at),1,4) y "
            "FROM photos p LEFT JOIN exif e ON e.photo_id=p.id "
            "WHERE y IS NOT NULL AND y<>'' ORDER BY y DESC").fetchall()
        return [r["y"] for r in rows]

    def refresh(self):
        years = self._years()
        cur = self.year_combo.currentData() or self._memo_year   # WP-P: 上次年
        if [self.year_combo.itemData(i) for i in range(
                self.year_combo.count())] != years:
            self.year_combo.blockSignals(True)
            self.year_combo.clear()
            for y in years:
                self.year_combo.addItem(t(f"{y} 年", str(y)), y)
            if cur in years:
                self.year_combo.setCurrentIndex(
                    self.year_combo.findData(cur))
            self.year_combo.blockSignals(False)
        self._year = self.year_combo.currentData() or (
            years[0] if years else None)
        if self._year and self._year != self._memo_year:
            self._memo_year = None
        if self._year:
            prefs.remember(self.lib, "yearbook_page",
                           {"year": self._year,
                            "zoom": self.zoom_combo.currentIndex()})
        if not self._year:
            self.title.set_title(t("年度年鉴", "Yearbook"))
            self._doc = None
            self.preview.set_doc(None)
            self.hint.setText(t("还没有照片——导入并识别后，这里生成你的年度年鉴",
                                "Import and identify photos to build your "
                                "yearbook here"))
            return
        self.title.set_title(t(f"年度年鉴 · {self._year}",
                               f"Yearbook · {self._year}"))
        self._tried = set()             # 新文档=新一轮补图
        # 预览不传 max_px: 上限由 _preview_cap 按实际窗宽×DPR 给,
        # 缺的大图走 on_missing 后台补(绝不卡界面解码原图)
        self._doc = YB.build_doc(self.lib, self._year, YB.LIGHT, "full",
                                 on_missing=self._request_thumb)
        self.preview.set_doc(self._doc)
        self.hint.setText(t(
            f"共 {self._doc.page_count} 页 · A4 210×297mm · 与导出的 PDF 排版"
            f"一致；右上角可切换缩放",
            f"{self._doc.page_count} pages · A4 210×297mm · same layout as "
            f"the exported PDF; switch zoom in the top-right corner"))

    # ---------- 预览高清取图 ----------
    def _preview_cap(self) -> int:
        """当前需要的取图上限: 页宽×缩放×DPR(高分屏放大几倍就要多大图)。"""
        dpr = self.preview.devicePixelRatioF()
        if not dpr:
            scr = QGuiApplication.primaryScreen()
            dpr = scr.devicePixelRatio() if scr else 0
        need = math.ceil(YB.PAGE_W * self.preview._k() * (dpr or 1.0))
        return preview_cap_px(need)

    def _request_thumb(self, h: str, path: str, px: int):
        """预览缺图回调(界面线程): 同一文档每个尺寸只补一次, 投后台线程
        解码原图生成缩略图; 线程里绝不碰控件, 完成走信号回界面。"""
        if (h, px) in self._tried:
            return
        self._tried.add((h, px))
        lib, sig = self.lib, self._thumb_sig

        class _Job(QRunnable):
            def run(self):
                try:
                    media.ensure_thumbnail(lib.root, path, h, px)
                except Exception:
                    pass                # 原图离线等: 本轮放弃, 不无限重试
                try:
                    sig.ready.emit(h, px)
                except RuntimeError:
                    pass                # 页面已销毁: 信号对象失效, 静默退出

        QThreadPool.globalInstance().start(_Job())

    def _thumb_ready(self, h: str, px: int):
        doc = self._doc
        if doc is not None and hasattr(doc.photo, "forget"):
            doc.photo.forget(h, px)     # 只对当前文档操作, 换年后旧回调安全
            self.preview.update()

    def set_year(self, year: str):
        """从别处(生涯页年度卡)跳过来时选中某一年。"""
        idx = self.year_combo.findData(str(year))
        if idx >= 0 and idx != self.year_combo.currentIndex():
            self.year_combo.setCurrentIndex(idx)    # 触发 refresh
        else:
            self.refresh()
        sb = self.scroll.verticalScrollBar()
        if sb is not None:
            sb.setValue(0)

    def _export_poster(self):
        """年鉴的另一种形式: 竖版年度长图(旧「年度报告」对话框)。"""
        from .report_dialog import YearlyReportDialog
        dlg = YearlyReportDialog(self.lib, self.win, self.win)
        if self._year:
            dlg.set_year(str(self._year))
        dlg.show()

    def _zoom_changed(self, _i):
        fit, factor = self.zoom_combo.currentData() or (True, 1.0)
        self.preview.set_zoom(fit, factor)
        prefs.remember(self.lib, "yearbook_page",
                       {"zoom": self.zoom_combo.currentIndex()})

    # ---------- 动作 ----------
    def _export_pdf(self):
        if not self._year:
            return
        from .yearbook_pdf import export_yearbook_pdf
        export_yearbook_pdf(self.lib, self.win, self._year)
