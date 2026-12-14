# -*- coding: utf-8 -*-
"""年度回顾页(1.0, 屏幕仪表盘): 与「年度年鉴」(A4 打印排版预览)并列的
另一视角——面向屏幕看的年度数据总览: 四项统计 + 逐月双柱图 + 今年新种
+ 年度十八图 + 年度足迹(省级地图)。

数据全部真实只读: yearly_report / year_species / year_geo /
year_province_species_counts(本模块级函数), 不虚构任何数字。
refresh() 做了签名短路: 年份与数据签名未变时不重建内容控件。
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from .. import theme
from ..i18n import t
from ..media import cached_thumbnail, ensure_thumbnail
from ..theme.widgets import PageHeader, RoundedThumb

# 逐月刻度/悬浮用英文月份缩写(中文侧用「N月」拼接)
_EN_M = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
         "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def year_province_species_counts(lib, year: str) -> dict[str, int]:
    """该年各省鸟种数(region_id → distinct 鸟种数, 只算 rank=1 主鸟)。

    口径与 lib.province_species_counts() 一致(photos→batches.region_id),
    加 substr(v.taken_at,1,4)=? 年份限定。只读查询。"""
    rows = lib.conn.execute(
        "SELECT b.region_id rid, COUNT(DISTINCT v.eff_code) c "
        "FROM photos p JOIN batches b ON b.id=p.batch_id "
        "JOIN v_records v ON v.photo_id=p.id AND v.rank=1 "
        "WHERE b.region_id IS NOT NULL AND substr(v.taken_at,1,4)=? "
        "GROUP BY rid ORDER BY c DESC", (year,)).fetchall()
    return {r["rid"]: r["c"] for r in rows}


class _MonthBars(QWidget):
    """逐月双柱(自绘): 照片数=主题强调色, 新种数=第二个主题色(橙)。

    两组各自按自身最大值归一(两组数量级常常差一个数量级, 同一根尺子
    会让新种柱几乎不可见); 无数据画 2px 浅色基线表示"这个月有参与但
    为零"。悬浮整组高亮 + tooltip 当月小结。"""

    TOP = 24        # 顶部图例带高
    BOTTOM = 22     # 底部月份刻度带高

    def __init__(self, monthly, monthly_species, parent=None):
        super().__init__(parent)
        self._m = [int(x) for x in monthly]
        self._s = [int(x) for x in monthly_species]
        self._hover = -1
        self.setMouseTracking(True)
        self.setMinimumHeight(200)

    # ---------- 交互 ----------
    def _group_at(self, x: float) -> int:
        slot = max(1.0, self.width() / 12.0)
        return max(0, min(11, int(x / slot)))

    def mouseMoveEvent(self, e):
        idx = self._group_at(e.position().x())
        if idx != self._hover:
            self._hover = idx
            self.update()
        m = self._m[idx]
        s = self._s[idx]
        self.setToolTip(t(f"{idx + 1}月 · {m} 张 · {s} 新种",
                          f"{_EN_M[idx]} · {m} photos · {s} new"))
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        if self._hover != -1:
            self._hover = -1
            self.update()
        super().leaveEvent(e)

    # ---------- 绘制 ----------
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        # 柱区高度: 最多 220, 控件矮时按剩余空间缩(不低于 60 保可读)
        zone = min(220.0, max(60.0, h - self.TOP - self.BOTTOM - 4))
        base = h - self.BOTTOM
        mmax = max(self._m) if self._m and max(self._m) > 0 else 1
        smax = max(self._s) if self._s and max(self._s) > 0 else 1
        slot = w / 12.0
        bw = max(6.0, min(16.0, slot * 0.28))
        c_photos = QColor(theme.BLUE)     # 照片数=主题强调色
        c_new = QColor(theme.ORANGE)      # 新种数=第二个主题色
        c_base = QColor(theme.SEP)        # 零数据浅色基线
        for i in range(12):
            cx = slot * i + slot / 2
            x1, x2 = cx - bw - 1.5, cx + 1.5
            if i == self._hover:
                # 悬浮整组淡高亮(主题 token, 深浅主题都对)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.HOVER))
                p.drawRoundedRect(
                    QRectF(slot * i + 1, 0, slot - 2, h), 6, 6)
            for x, v, mx, col in ((x1, self._m[i], mmax, c_photos),
                                  (x2, self._s[i], smax, c_new)):
                if v > 0:
                    hh = max(3.0, zone * v / mx)
                    p.setPen(Qt.NoPen)
                    p.setBrush(col)
                    p.drawRoundedRect(QRectF(x, base - hh, bw, hh), 3, 3)
                else:
                    p.setPen(Qt.NoPen)
                    p.setBrush(c_base)
                    p.drawRect(QRectF(x, base - 2.0, bw, 2.0))
        # 图例两项(左上)
        f = QFont(self.font())
        f.setPixelSize(11)
        p.setFont(f)
        fm = p.fontMetrics()
        lx = 2.0
        for col, lab in ((c_photos, t("照片", "Photos")),
                         (c_new, t("新种", "New"))):
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(lx, 6, 10, 10), 3, 3)
            p.setPen(QColor(theme.LABEL_2))
            p.drawText(QRectF(lx + 14, 4, fm.horizontalAdvance(lab) + 6, 14),
                       Qt.AlignmentFlag.AlignLeft
                       | Qt.AlignmentFlag.AlignVCenter, lab)
            lx += 14 + fm.horizontalAdvance(lab) + 12
        # 月份刻度 1~12
        p.setPen(QColor(theme.LABEL_3))
        for i in range(12):
            p.drawText(QRectF(slot * i, h - self.BOTTOM, slot, 16),
                       Qt.AlignmentFlag.AlignCenter, str(i + 1))
        p.end()


class _SpeciesRow(QWidget):
    """今年新种列表行: 40×40 小图 + 中英名 + 首见日期, 点击跳鸟种详情。

    小图只查 256 缓存(没有就留中性底)——绝不在界面线程解码原图生成
    缩略图, 新种可能上百行。"""

    def __init__(self, lib, s: dict, on_open):
        super().__init__()
        self.code = s.get("code") or ""
        self.first_date = (s.get("first") or "")[:10]
        self._on_open = on_open
        self.setCursor(Qt.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 4, 2, 4)
        row.setSpacing(10)
        thumb = RoundedThumb(QSize(40, 40), cover=True, radius=8)
        fh = s.get("hash") or ""
        pm = None
        if fh:
            tp = cached_thumbnail(lib.root, fh, 256)
            if tp is not None:
                pm = QPixmap(str(tp))
        thumb.set_pixmap(pm)
        row.addWidget(thumb)
        col = QVBoxLayout()
        col.setSpacing(0)
        cn = QLabel(s.get("cn") or self.code)
        cn.setStyleSheet(f"font-size:14px;font-weight:700;"
                         f"color:{theme.LABEL};background:transparent;")
        col.addWidget(cn)
        if s.get("en"):
            en = QLabel(s["en"])
            en.setStyleSheet(f"font-size:11px;color:{theme.LABEL_2};"
                             "background:transparent;")
            col.addWidget(en)
        row.addLayout(col, 1)
        d = QLabel(self.first_date)
        d.setStyleSheet(f"font-size:12px;color:{theme.LABEL_2};"
                        "background:transparent;")
        row.addWidget(d)

    def mousePressEvent(self, e):
        self._on_open(self.code)
        super().mousePressEvent(e)


class _BestTile(RoundedThumb):
    """十八图单格: 方形缩略图(512 缓存, 导入时通常已生成),
    悬浮=鸟种·日期, 点击=大图查看器(按十八图顺序左右切换)。"""

    def __init__(self, lib, win, item: dict, pid: int | None, ids: list):
        super().__init__(QSize(150, 150), cover=True, radius=12)
        self.lib = lib
        self.win = win
        self._pid = pid
        self._ids = ids
        self.src = None                       # 原始 QPixmap, 重排后重采样用
        name = item.get("name") or ""
        date = (item.get("taken_at") or "")[:10]
        self.setToolTip(t(f"{name} · {date}", f"{name} · {date}"))
        path = item.get("path")
        fh = item.get("hash") or ""
        if path and fh:
            tp = ensure_thumbnail(lib.root, path, fh, 512)
            if tp is not None:
                self.src = QPixmap(str(tp))
        self.set_pixmap(self.src)
        if pid:
            self.setCursor(Qt.PointingHandCursor)

    def rescale(self):
        """列数变化格子变大/变小时按新尺寸重采样(不重读磁盘)。"""
        self.set_pixmap(self.src)

    def mousePressEvent(self, e):
        if self._pid:
            from .viewer import PhotoViewer
            PhotoViewer(self.lib, self.win, self._pid, list(self._ids)).exec()
        super().mousePressEvent(e)


class _BestGrid(QWidget):
    """方形缩略图网格: 列数随可用宽度自适应(每格约 150px, 夹在 3~6 列),
    行高=列宽(格子恒方形)。用 heightForWidth 把总高报给外层布局。"""

    GAP = 12
    CELL = 150

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tiles: list[QWidget] = []
        sp = self.sizePolicy()
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)

    def set_tiles(self, tiles: list):
        for old in self._tiles:
            old.setParent(None)
            old.deleteLater()
        self._tiles = list(tiles)
        for t_ in self._tiles:
            t_.setParent(self)
            t_.show()
        self._relayout()

    def _cols(self, w: int) -> int:
        n = max(1, len(self._tiles))
        cols = (w + self.GAP) // (self.CELL + self.GAP)
        cols = max(3, min(6, cols))
        return max(1, min(cols, n))

    def _cell(self, w: int, cols: int) -> int:
        return max(72, (w - (cols - 1) * self.GAP) // cols)

    def heightForWidth(self, w: int) -> int:
        n = len(self._tiles)
        if not n:
            return 0
        cols = self._cols(w)
        rows = -(-n // cols)
        return rows * self._cell(w, cols) + (rows - 1) * self.GAP

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout()

    def _relayout(self):
        w = self.width()
        n = len(self._tiles)
        if not n or w <= 0:
            return
        cols = self._cols(w)
        cell = self._cell(w, cols)
        for i, t_ in enumerate(self._tiles):
            r, c = divmod(i, cols)
            t_.setFixedSize(QSize(cell, cell))
            t_.setGeometry(c * (cell + self.GAP), r * (cell + self.GAP),
                           cell, cell)
            t_.rescale()


class YearReviewPage(QWidget):
    def __init__(self, lib, win):
        super().__init__()
        self.lib = lib
        self.win = win
        self._year = None
        self._sig = None              # (year, photos, 鸟种数, 新种, 十八图,…)
        self._stat_labels: list[QLabel] = []   # 四张统计卡的大数字标签
        self._new_rows: list[QWidget] = []     # 今年新种列表行
        self._month_bars: _MonthBars | None = None
        self._best_grid: _BestGrid | None = None
        self._build_ui()

    # ---------- UI ----------
    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 20)
        lay.setSpacing(12)

        head = QHBoxLayout()
        self.title = PageHeader(
            t("年度回顾", "Year in review"),
            subtitle=t("回顾看数据与图表，成品在「年度年鉴」导出 PDF。",
                       "Data and charts live here; the finished PDF "
                       "exports from Yearbook."))
        head.addWidget(self.title, 1)
        self.year_combo = QComboBox()
        self.year_combo.setCursor(Qt.PointingHandCursor)
        self.year_combo.currentIndexChanged.connect(lambda _i: self.refresh())
        self.title.add_action(self.year_combo)
        self.yearbook_btn = QPushButton(t("年度年鉴 ›", "Yearbook ›"))
        self.yearbook_btn.setCursor(Qt.PointingHandCursor)
        self.yearbook_btn.setToolTip(t(
            "同一年的 A4 年鉴排版预览（可与本页对照查看）",
            "A4 yearbook layout preview for the same year (side by side "
            "with this page)"))
        self.yearbook_btn.clicked.connect(self._open_yearbook)
        self.title.add_action(self.yearbook_btn)
        lay.addLayout(head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body = QWidget()
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 0, 16, 24)
        self.body_lay.setSpacing(16)
        self.scroll.setWidget(self.body)
        lay.addWidget(self.scroll, 1)

    def on_page_hidden(self):
        pass

    # ---------- 数据 ----------
    def _years(self) -> list[str]:
        rows = self.lib.conn.execute(
            "SELECT DISTINCT substr(COALESCE(e.dt_original, p.added_at),1,4) y "
            "FROM photos p LEFT JOIN exif e ON e.photo_id=p.id "
            "WHERE y IS NOT NULL AND y<>'' ORDER BY y DESC").fetchall()
        return [r["y"] for r in rows]

    def _clear_body(self):
        self._stat_labels = []
        self._new_rows = []
        self._month_bars = None
        self._best_grid = None
        while self.body_lay.count():
            it = self.body_lay.takeAt(0)
            w = it.widget() if it else None
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def refresh(self):
        years = self._years()
        cur = self.year_combo.currentData()
        # 年份列表变化才重建下拉, 保持当前选择(照 YearbookPage 的机制)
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
        if not self._year:
            self._sig = None
            self._clear_body()
            self.title.set_title(t("年度回顾", "Year in review"))
            empty = QLabel(t("还没有照片——导入并识别后，这里生成你的年度回顾",
                             "Import and identify photos to build your year "
                             "in review here"))
            empty.setObjectName("Hint")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.body_lay.addWidget(empty)
            return
        rep = self.lib.yearly_report(self._year)
        species = self.lib.year_species(self._year)
        # 便宜刷新: 年份与数据签名都没变就直接返回(不重建控件)。
        # 十八图带 id+星级、鸟种带代表照hash: 改评星/选片后十八图与封面
        # 立即刷新, 不被旧签名吞掉(2026-12-14)
        sig = (self._year, rep["photos"], len(species), rep["new"],
               len(rep["best18"]),
               tuple((x["photo_id"], x.get("rating"))
                     for x in rep["best18"]),
               tuple((s["code"], s.get("hash")) for s in species))
        if sig == self._sig:
            return
        self._sig = sig
        self.title.set_title(t(f"年度回顾 · {self._year}",
                               f"Year in review · {self._year}"))
        self._clear_body()
        self._build_stats(rep, species)
        self._build_middle(rep, species)
        self._build_best18(rep)
        self._build_map()
        self.body_lay.addStretch(1)

    # ---------- 内容块 ----------
    def _build_stats(self, rep: dict, species: list):
        """统计行: 作品 / 鸟种 / 新种 / 拍摄天数 四张等宽卡。"""
        new_n = sum(1 for s in species if s.get("first_record"))
        row = QHBoxLayout()
        row.setSpacing(12)
        self._stat_labels = []
        for val, lab in ((rep["photos"], t("作品", "Photos")),
                         (len(species), t("鸟种", "Species")),
                         (new_n, t("新种", "New species")),
                         (rep["days"], t("拍摄天数", "Days birding"))):
            card = QFrame()
            card.setObjectName("Card")
            v = QVBoxLayout(card)
            v.setContentsMargins(20, 14, 20, 14)
            v.setSpacing(2)
            n = QLabel(str(val))
            n.setStyleSheet(f"font-size:34px;font-weight:800;"
                            f"color:{theme.LABEL};background:transparent;")
            l = QLabel(lab)
            l.setStyleSheet(f"font-size:12px;color:{theme.LABEL_2};"
                            "background:transparent;")
            v.addWidget(n)
            v.addWidget(l)
            v.addStretch(1)
            self._stat_labels.append(n)
            row.addWidget(card, 1)
        host = QWidget()
        host.setLayout(row)
        self.body_lay.addWidget(host)

    def _build_middle(self, rep: dict, species: list):
        """中段一行(约300高): 左=逐月双柱图, 右=今年新种列表。"""
        row = QHBoxLayout()
        row.setSpacing(12)

        lcard = QFrame()
        lcard.setObjectName("Card")
        lcard.setFixedHeight(300)
        lv = QVBoxLayout(lcard)
        lv.setContentsMargins(18, 16, 18, 16)
        lv.setSpacing(8)
        lt = QLabel(t("逐月统计", "Monthly"))
        lt.setObjectName("CardTitle")
        lv.addWidget(lt)
        bars = _MonthBars(rep["monthly"], rep["monthly_species"])
        self._month_bars = bars
        lv.addWidget(bars, 1)
        row.addWidget(lcard, 3)

        new_list = [s for s in species if s.get("first_record")]
        rcard = QFrame()
        rcard.setObjectName("Card")
        rcard.setFixedHeight(300)
        rv = QVBoxLayout(rcard)
        rv.setContentsMargins(18, 16, 18, 16)
        rv.setSpacing(8)
        rt = QLabel(t(f"今年新种 · {len(new_list)}",
                      f"New this year · {len(new_list)}"))
        rt.setObjectName("CardTitle")
        rv.addWidget(rt)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setMaximumHeight(260)
        sc.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        hv = QVBoxLayout(host)
        hv.setContentsMargins(0, 0, 4, 0)
        hv.setSpacing(2)
        self._new_rows = []
        if not new_list:
            empty = QLabel(t("今年没有新种", "No new species this year"))
            empty.setObjectName("Hint")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hv.addWidget(empty)
        for s in new_list:
            r = _SpeciesRow(self.lib, s,
                            lambda code: self.win.open_species(code))
            self._new_rows.append(r)
            hv.addWidget(r)
        hv.addStretch(1)
        sc.setWidget(host)
        rv.addWidget(sc, 1)
        row.addWidget(rcard, 2)

        self.body_lay.addLayout(row)

    def _build_best18(self, rep: dict):
        """年度十八图: 方形网格, 列数随宽度自适应; 点击进大图查看器。"""
        best = rep.get("best18") or []
        if not best:
            return
        card = QFrame()
        card.setObjectName("Card")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(18, 16, 18, 18)
        cv.setSpacing(10)
        tt = QLabel(t("年度十八图", "Best of the year"))
        tt.setObjectName("CardTitle")
        cv.addWidget(tt)
        ids = []
        for b in best:
            row = self.lib.conn.execute(
                "SELECT id FROM photos WHERE file_hash=? LIMIT 1",
                (b.get("hash") or "",)).fetchone()
            ids.append(row["id"] if row else None)
        grid = _BestGrid()
        self._best_grid = grid
        grid.set_tiles([_BestTile(self.lib, self.win, b, ids[i], ids)
                        for i, b in enumerate(best)])
        cv.addWidget(grid)
        self.body_lay.addWidget(card)

    def _build_map(self):
        """年度足迹: 该年有省级数据才显示(Choropleth, 只读展示)。"""
        counts = year_province_species_counts(self.lib, self._year)
        if not counts:
            return
        geo = self.lib.year_geo(self._year)
        card = QFrame()
        card.setObjectName("Card")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(18, 16, 18, 18)
        cv.setSpacing(8)
        tt = QLabel(t("年度足迹", "Year footprints"))
        tt.setObjectName("CardTitle")
        cv.addWidget(tt)
        from .china_map_widget import ChinaMapWidget
        cv.addWidget(ChinaMapWidget(counts, min_height=360))
        n = len(counts)
        m = len(geo.get("spots") or [])
        hint = QLabel(t(f"{n} 个省级地区 · {m} 个鸟点",
                        f"{n} provinces · {m} spots"))
        hint.setObjectName("Hint")
        cv.addWidget(hint)
        self.body_lay.addWidget(card)

    # ---------- 动作 ----------
    def _open_yearbook(self):
        """跳到同一年的「年度年鉴」(A4 排版预览)。"""
        self.win.switch_to("yearbook")
        pg = self.win.pages.get("yearbook")
        if pg is not None and self._year \
                and callable(getattr(pg, "set_year", None)):
            pg.set_year(self._year)
