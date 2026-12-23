# -*- coding: utf-8 -*-
"""年度年鉴页(1.0, 2026-11-20 按设计稿重做; 2026-12-23 YS-1…YS-8 整改):
软件内直接预览 **A4 页面**——与导出的 PDF 同一套排版(app/core/yearbook.py,
规范 §3.4 单一边界)。

YS-1 页面导航: 章节下拉直达、「第 N / M 页」随滚动更新、
PageUp/PageDown 逐页、Home/End 到首尾(松键吸附页边界), 滚轮不变。
YS-2 所见即所得: 主题(浅/深)与封面(满版/分栏)做成工具栏下拉, 预览
即时切换, 沿用导出对话框原有的记忆键(yearbook_pdf); 导出直接用当前
设置, 不再弹选项对话框。YS-3 文案; YS-4 「导出长图…」; YS-7 缩放加
「整页」+ Ctrl+滚轮在 50%–200% 档位间切换; 窄窗口(860×540、150%)
下「导出长图」收进「更多」菜单。

数据全部真实: yearly_report / year_species / year_geo / year_timeline
/ year_month_stats / busiest_day(老库缺哪个字段/方法就降级省略),
不虚构位置、不重复照片填格。预览按窗口实际尺寸×DPR 取高清图, 缺的
大图后台线程补(绝不卡界面解码原图), 高分屏不再发糊。

页序与导出 PDF 完全一致(见 app/core/yearbook.py 模块头):
封面 → 年度回顾 → 年度节奏 → 年度足迹 → 今年新种 → 鸟种档案 → 十八图。
"""
from __future__ import annotations

import math

from PySide6.QtCore import (QEvent, QObject, QRunnable, QSize, Qt, QThreadPool,
                            QTimer, Signal)
from PySide6.QtGui import QColor, QGuiApplication, QPainter
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel,
                               QMenu, QPushButton, QScrollArea,
                               QToolButton, QVBoxLayout, QWidget)

from .. import media, theme
from ..core import prefs, yearbook as YB
from ..i18n import t

_ZOOM_WHEEL_KEYS = (4, 1, 2, 3, 5, 6)   # 缩放下拉里 50%…200% 的档位序号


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
        self.fit = True                 # True=适应宽度(随窗口重排)
        self.factor = 1.0
        self.cap_provider = None        # 页面注入: 按缩放算取图上限
        self.setMinimumHeight(400)

    def set_doc(self, doc: YB.YearbookDoc | None):
        self.doc = doc
        self._relayout()

    def set_zoom(self, fit: bool, factor: float = 1.0):
        """fit=True 适应宽度(随窗口重排); False=定倍率(3.7795px/mm×factor,
        「整页」由页面按视口算好倍率传入, 窗口变化由页面重算)。"""
        self.fit, self.factor = bool(fit), float(factor)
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
        self._mode = "width"            # 预览缩放模式: width / free / page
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
            subtitle=t("把这一年的照片排成 A4 年鉴，可导出 PDF。",
                       "Lay out this year's photos into an A4 yearbook, "
                       "ready to export as PDF."))
        head.addWidget(self.title, 1)

        # YS-2: 主题/封面记忆沿用导出对话框原有的键(dlg:yearbook_pdf)
        memo = prefs.recall(self.lib, "yearbook_pdf")
        self.year_combo = QComboBox()
        self.year_combo.setCursor(Qt.PointingHandCursor)
        self.year_combo.currentIndexChanged.connect(lambda _i: self.refresh())
        self.title.add_action(self.year_combo)
        # YS-1: 章节下拉(选中即滚到该章第一页); 收起态限宽省略
        # (英文章节名较长, 下拉展开仍是全名)
        self.chapter_combo = QComboBox()
        self.chapter_combo.setCursor(Qt.PointingHandCursor)
        self.chapter_combo.setMaximumWidth(150)
        self.chapter_combo.currentIndexChanged.connect(self._chapter_jump)
        self.title.add_action(self.chapter_combo)
        # YS-2: 主题(浅/深)与封面(满版/分栏)直接摆上工具栏(文案紧凑)
        self.theme_combo = QComboBox()
        self.theme_combo.setCursor(Qt.PointingHandCursor)
        self.theme_combo.addItem(t("浅色", "Light"), "light")
        self.theme_combo.addItem(t("深色", "Dark"), "dark")
        if memo.get("theme") in ("light", "dark"):
            i = self.theme_combo.findData(memo["theme"])
            if i >= 0:
                self.theme_combo.setCurrentIndex(i)
        self.theme_combo.currentIndexChanged.connect(self._look_changed)
        self.title.add_action(self.theme_combo)
        self.cover_combo = QComboBox()
        self.cover_combo.setCursor(Qt.PointingHandCursor)
        self.cover_combo.setToolTip(t("封面样式：满版照片（推荐）或上下分栏",
                                      "Cover style: full-bleed photo "
                                      "(recommended) or split"))
        self.cover_combo.addItem(t("满版", "Full-bleed"), "full")
        self.cover_combo.addItem(t("分栏", "Split"), "split")
        if memo.get("cover") in ("full", "split"):
            i = self.cover_combo.findData(memo["cover"])
            if i >= 0:
                self.cover_combo.setCurrentIndex(i)
        self.cover_combo.currentIndexChanged.connect(self._look_changed)
        self.title.add_action(self.cover_combo)
        # YS-7: 缩放下拉增加「整页」; Ctrl+滚轮在 50%–200% 档位间切换。
        # (下拉序号 0=适应宽度/1=75%/2=100%/3=125% 保持不变——既有断言与
        # 记忆值兼容; 50/150/200/整页 依次追加在后面)
        self.zoom_combo = QComboBox()
        self.zoom_combo.setCursor(Qt.PointingHandCursor)
        for label, data in ((t("适应宽度", "Fit width"), ("width", 1.0)),
                            ("75%", ("free", 0.75)), ("100%", ("free", 1.0)),
                            ("125%", ("free", 1.25)), ("50%", ("free", 0.5)),
                            ("150%", ("free", 1.5)), ("200%", ("free", 2.0)),
                            (t("整页", "Whole page"), ("page", 1.0))):
            self.zoom_combo.addItem(label, data)
        # WP-P: 记住上次的年份与预览缩放档
        m = prefs.recall(self.lib, "yearbook_page")
        if isinstance(m.get("year"), str):
            self._memo_year = m["year"]
        self.zoom_combo.setCurrentIndex(
            prefs.clamp_idx(m.get("zoom"), 0, self.zoom_combo.count()))
        self.zoom_combo.currentIndexChanged.connect(self._zoom_changed)
        self.title.add_action(self.zoom_combo)
        # YS-4: 「报告长图…」改名「导出长图…」; 窄窗口收进「更多」菜单
        self.poster_btn = QPushButton(t("导出长图…", "Export long image…"))
        self.poster_btn.setCursor(Qt.PointingHandCursor)
        self.poster_btn.setToolTip(t(
            "导出年度回顾的长图（PNG）",
            "Export the year in review as a tall PNG image"))
        self.poster_btn.clicked.connect(self._export_poster)
        self.title.add_action(self.poster_btn)
        self.more_btn = QToolButton()
        self.more_btn.setText(t("更多", "More"))
        self.more_btn.setCursor(Qt.PointingHandCursor)
        self.more_btn.setPopupMode(QToolButton.ToolButtonPopupMode
                                   .InstantPopup)
        more_menu = QMenu(self.more_btn)
        more_menu.addAction(self.poster_btn.text(), self._export_poster)
        self.more_btn.setMenu(more_menu)
        self.more_btn.hide()
        self.title.add_action(self.more_btn)
        self.pdf_btn = QPushButton(t("导出年鉴 PDF…", "Export yearbook PDF…"))
        self.pdf_btn.setObjectName("Primary")
        self.pdf_btn.setCursor(Qt.PointingHandCursor)
        self.pdf_btn.clicked.connect(self._export_pdf)
        self.title.add_action(self.pdf_btn)
        lay.addLayout(head)

        # 提示行: 左=排版说明, 右=YS-1 的「第 N / M 页」(随滚动更新;
        # 任何窗口尺寸都可见, 不参与工具栏收纳)
        self.hint = QLabel(t("下方为 A4 页面预览，与导出的 PDF 排版一致。",
                             "A4 page preview below — same layout as the "
                             "exported PDF."))
        self.hint.setObjectName("Hint")
        self.page_label = QLabel("")
        self.page_label.setObjectName("Hint")
        hint_row = QHBoxLayout()
        hint_row.setContentsMargins(0, 0, 0, 0)
        hint_row.addWidget(self.hint, 1)
        hint_row.addWidget(self.page_label)
        lay.addLayout(hint_row)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.preview = _Preview()
        self.preview.cap_provider = self._preview_cap
        self.scroll.setWidget(self.preview)
        lay.addWidget(self.scroll, 1)
        self.scroll.verticalScrollBar().valueChanged.connect(
            self._sync_page_label)
        # YS-1/YS-7: 键盘翻页 + Ctrl+滚轮缩放(滚轮不带 Ctrl 时行为不变)
        self.scroll.installEventFilter(self)
        self.scroll.viewport().installEventFilter(self)
        self._zoom_changed(self.zoom_combo.currentIndex())   # 套用记住的档位

    def on_page_hidden(self):
        pass

    # ---------- 布局收纳(860×540、150% 下工具栏放不下 → 长图收进更多) ----------
    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync_toolbar_collapse()
        if self._mode == "page":
            self._apply_page_zoom()

    def _row_width(self, collapsed: bool) -> int:
        """动作区一行所需的宽度(collapsed=长图收进「更多」)。
        页码标签在提示行右端, 不占工具栏宽度。"""
        ws = [self.year_combo, self.chapter_combo, self.theme_combo,
              self.cover_combo, self.zoom_combo,
              self.more_btn if collapsed else self.poster_btn,
              self.pdf_btn]
        sp = 8
        return (sum(w.sizeHint().width() for w in ws)
                + sp * (len(ws) - 1))

    def _sync_toolbar_collapse(self):
        """窄窗口收纳(860×540 与 150% 布局检查): 与标题放不下时把
        「导出长图」收进「更多」; 再放不下由 PageHeader 的动作区折行
        兜底(标题一行/动作整齐两行, 无遮挡)。
        (resizeEvent 阶段子布局还没重排, 用页面自身的新宽算可用空间)"""
        avail = self.width() - 56                # 页面左右边距 28×2
        if avail <= 0:
            return
        title_w = self.title.title_label.sizeHint().width() + 10
        collapsed = title_w + self._row_width(False) > avail
        # 目标态(长图按钮可见 = not collapsed)与现状不同才翻转
        if self.poster_btn.isVisible() == collapsed:
            self.poster_btn.setVisible(not collapsed)
            self.more_btn.setVisible(collapsed)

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
                # 工具栏空间按真实宽度精打细算, 年份不带「年」后缀
                self.year_combo.addItem(str(y), y)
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
            self._sync_chapters()
            return
        self.title.set_title(t(f"年度年鉴 · {self._year}",
                               f"Yearbook · {self._year}"))
        self._tried = set()             # 新文档=新一轮补图
        sb = self.scroll.verticalScrollBar()
        keep = sb.value()
        # 预览不传 max_px: 上限由 _preview_cap 按实际窗宽×DPR 给,
        # 缺的大图走 on_missing 后台补(绝不卡界面解码原图)
        pal = YB.DARK if self.theme_combo.currentData() == "dark" \
            else YB.LIGHT
        self._doc = YB.build_doc(self.lib, self._year, pal,
                                 self.cover_combo.currentData() or "full",
                                 on_missing=self._request_thumb)
        self.preview.set_doc(self._doc)
        # 切主题/封面重建文档后回到原滚动位置(布局事件走一圈后再设)
        QTimer.singleShot(0, lambda: sb.setValue(min(keep,
                                                     sb.maximum())))
        self.hint.setText(t(
            f"共 {self._doc.page_count} 页 · A4 · 与导出的 PDF 排版一致",
            f"{self._doc.page_count} pages · A4 · same layout as the "
            f"exported PDF"))
        self._sync_chapters()
        self._sync_page_label(sb.value())
        self._sync_toolbar_collapse()   # 标题(年份)变了, 收纳态重算

    # ---------- YS-1: 章节导航 / 页码 ----------
    def _chapters(self) -> list[tuple[str, int]]:
        """(章节名, 首页 0 基)。今年新种没有页就不出现。"""
        doc = self._doc
        if doc is None:
            return []
        out = [(t("封面", "Cover"), 0),
               (t("年度回顾", "A Year in Review"), 1),
               (t("年度节奏", "Month by Month"), 2),
               (t("年度足迹", "Where I Went Birding"), 3)]
        if doc.new_pages:
            out.append((t("今年新种", "New This Year"), 4))
        out.append((t("鸟种档案", "Species Archive"), 4 + doc.new_pages))
        out.append((t("年度精选", "Selected Works"), doc.page_count - 1))
        return out

    def _sync_chapters(self):
        chapters = self._chapters()
        cur = self.chapter_combo.currentData() if self.chapter_combo.count() \
            else None
        self.chapter_combo.blockSignals(True)
        self.chapter_combo.clear()
        for name, page in chapters:
            self.chapter_combo.addItem(name, page)
        if cur is not None:
            i = self.chapter_combo.findData(cur)
            if i >= 0:
                self.chapter_combo.setCurrentIndex(i)
        self.chapter_combo.setEnabled(bool(chapters))
        self.chapter_combo.blockSignals(False)

    def _chapter_jump(self, _i):
        page = self.chapter_combo.currentData()
        if page is None or self._doc is None:
            return
        self._scroll_to_page(int(page))

    def _page_top(self, i: int) -> int:
        ph = self.preview._ph()
        gap = self.preview.GAP
        return int(min(gap + i * (ph + gap),
                       self.scroll.verticalScrollBar().maximum()))

    def _scroll_to_page(self, i: int):
        self.scroll.verticalScrollBar().setValue(self._page_top(i))

    def _current_page(self) -> int:
        doc = self._doc
        if doc is None:
            return 0
        sb = self.scroll.verticalScrollBar()
        ph = self.preview._ph()
        gap = self.preview.GAP
        center = sb.value() + self.scroll.viewport().height() / 2
        return max(0, min(doc.page_count - 1,
                          int((center - gap) // (ph + gap))))

    def _sync_page_label(self, _v=None):
        total = self._doc.page_count if self._doc else 0
        if not total:
            self.page_label.setText("")
            return
        n = self._current_page() + 1
        self.page_label.setText(t(f"第 {n} / {total} 页",
                                  f"Page {n} / {total}"))

    # ---------- YS-1/YS-7: 键盘翻页 + Ctrl+滚轮 ----------
    _PAGE_KEYS = (Qt.Key.Key_PageDown, Qt.Key.Key_PageUp, Qt.Key.Key_Home,
                  Qt.Key.Key_End)

    def eventFilter(self, obj, ev):
        typ = ev.type()
        if obj in (self.scroll, self.scroll.viewport()):
            if typ == QEvent.Type.KeyPress and ev.key() in self._PAGE_KEYS:
                self._page_key_jump(ev.key())
                return True             # 不再让滚动区按半页滚
            if typ == QEvent.Type.KeyRelease and ev.key() in self._PAGE_KEYS:
                self._snap_to_page()    # 松键吸附到页边界
            if typ == QEvent.Type.Wheel and ev.modifiers() \
                    & Qt.KeyboardModifier.ControlModifier:
                self._zoom_wheel(ev.angleDelta().y())
                return True             # Ctrl+滚轮=切缩放档; 普通滚轮不变
        return super().eventFilter(obj, ev)

    def _page_key_jump(self, key):
        doc = self._doc
        if doc is None:
            return
        cur = self._current_page()
        if key == Qt.Key.Key_PageDown:
            target = min(cur + 1, doc.page_count - 1)
        elif key == Qt.Key.Key_PageUp:
            target = max(cur - 1, 0)
        elif key == Qt.Key.Key_Home:
            target = 0
        else:
            target = doc.page_count - 1
        self._scroll_to_page(target)

    def _snap_to_page(self):
        sb = self.scroll.verticalScrollBar()
        ph = self.preview._ph()
        gap = self.preview.GAP
        i = max(0, round((sb.value() - gap) / (ph + gap)))
        sb.setValue(self._page_top(i))

    def _zoom_wheel(self, delta):
        keys = _ZOOM_WHEEL_KEYS
        cur = self.zoom_combo.currentIndex()
        pos = keys.index(cur) if cur in keys else 2    # 缺省视作 100%
        nxt = keys[max(0, min(len(keys) - 1, pos + (1 if delta > 0 else -1)))]
        self.zoom_combo.setCurrentIndex(nxt)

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
        from .report_dialog import open_yearly_report
        open_yearly_report(self.lib, self.win, self._year or None,
                           owner=self.win)

    # ---------- YS-2/YS-7: 外观与缩放切换 ----------
    def _look_changed(self, _i):
        """主题/封面变化: 记忆(沿用 yearbook_pdf 键) + 预览即时重排。"""
        prefs.remember(self.lib, "yearbook_pdf",
                       {"theme": self.theme_combo.currentData(),
                        "cover": self.cover_combo.currentData()})
        if self._year:
            self.refresh()

    def _zoom_changed(self, _i):
        mode, factor = self.zoom_combo.currentData() or ("width", 1.0)
        self._mode = mode
        if mode == "page":
            self._apply_page_zoom()
        else:
            self.preview.set_zoom(mode == "width", factor)
        prefs.remember(self.lib, "yearbook_page",
                       {"zoom": self.zoom_combo.currentIndex()})

    def _apply_page_zoom(self):
        """「整页」: 一整页落进视口(窗口变化时随 resizeEvent 重算)。"""
        vw = self.scroll.viewport().width() - 24
        vh = self.scroll.viewport().height() - 24
        k = max(0.5, min(vw / YB.PAGE_W, vh / YB.PAGE_H))
        self.preview.set_zoom(False, k / 3.7795)

    # ---------- 动作 ----------
    def _export_pdf(self):
        """YS-2: 直接用当前主题/封面设置导出, 不再弹选项对话框。"""
        if not self._year:
            return
        from .yearbook_pdf import export_yearbook_pdf
        pal = YB.DARK if self.theme_combo.currentData() == "dark" else YB.LIGHT
        export_yearbook_pdf(self.lib, self.win, self._year, pal,
                            self.cover_combo.currentData() or "full")
