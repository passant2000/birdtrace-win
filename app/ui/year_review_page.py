# -*- coding: utf-8 -*-
"""年度回顾页(2.0, 四个整屏Tab, 2026-12-14): 用户反馈旧单页太长要滚动、
新种框一屏只看得到5个、首录地区没显示、地图小省只有孤零零一个点——
重排为 总览 / 今年新种 / 年度足迹 / 年度十八图 四个整屏Tab, **全页无
滚动条**(新种改分页翻页, 十八图按窗口高缩放格子, 其余布局自适应),
任何子控件几何都不得超出所在Tab。

数据全部真实只读: yearly_report / year_species / year_geo /
year_month_stats / busiest_day / year_province_species_counts(本模块级
函数), 不虚构任何数字。refresh() 保留签名短路; year_month_stats 与
year_geo 惰性计算(Tab首次显示才算, 换年/数据变化即作废)。
"""
from __future__ import annotations

import re

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QPainter,
                           QPainterPath, QPixmap, QPen)
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import theme
from ..db import _region_short
from ..i18n import sname, t
from ..media import cached_thumbnail, ensure_thumbnail
from ..theme.widgets import (PageHeader, RoundedThumb, SegmentedControl,
                             square_button)

# 逐月刻度/悬浮用英文月份缩写(中文侧用「N月」拼接)
_EN_M = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
         "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _alpha_color(token: str, fallback: str) -> QColor:
    """theme 的 'rgba(0,0,0,14)' 字串是给 QSS 用的; QColor() 不认这种写法
    (得到 invalid color → 画笔描边变成半透明黑), 这里手动解析。"""
    m = re.match(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)"
                 r"(?:\s*,\s*(\d+))?\s*\)", token or "")
    if m:
        return QColor(int(m.group(1)), int(m.group(2)), int(m.group(3)),
                      int(m.group(4)) if m.group(4) else 255)
    c = QColor(token)
    return c if c.isValid() else QColor(fallback)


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


class _ElidedLabel(QWidget):
    """超长文本省略号单行(悬浮给全文): QLabel 不会自动省略, 长名字会把
    布局顶宽挤爆布局——月度详情的新种名/足迹统计的「最多产的鸟点」用。"""

    def __init__(self, text: str = "", size: int = 12, color: str | None = None,
                 bold: bool = False, parent=None):
        super().__init__(parent)
        self._full = text
        self._size = size
        self._bold = bold
        self._color = color or theme.LABEL_2
        from PySide6.QtWidgets import QSizePolicy
        self.setSizePolicy(QSizePolicy.Policy.Ignored,
                           QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(size + 6)
        self.setToolTip(text)

    def set_text(self, text: str):
        self._full = text
        self.setToolTip(text)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        f = QFont(self.font())
        f.setPixelSize(self._size)
        f.setBold(self._bold)
        p.setFont(f)
        fm = QFontMetrics(f)
        txt = fm.elidedText(self._full, Qt.TextElideMode.ElideRight,
                            max(0, self.width()))
        p.setPen(QColor(self._color))
        p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignLeft
                                    | Qt.AlignmentFlag.AlignVCenter), txt)
        p.end()


class _MonthBars(QWidget):
    """逐月双柱(自绘): 照片数=主题强调色, 鸟种数=第二个主题色(橙)。

    两组各自按自身最大值归一(两组数量级常常差一个数量级, 同一根尺子
    会让鸟种柱几乎不可见); 无数据画 2px 浅色基线表示"这个月有参与但
    为零"。悬浮整组高亮 + tooltip 当月小结; 单击选中某月 → month_clicked
    (总览Tab的月度详情条联动, 2.0: 选中月常亮+底部蓝条标记)。"""

    TOP = 24        # 顶部图例带高
    BOTTOM = 22     # 底部月份刻度带高

    def __init__(self, monthly, monthly_species, parent=None):
        super().__init__(parent)
        self._m = [int(x) for x in monthly]
        self._s = [int(x) for x in monthly_species]
        self._hover = -1
        self._sel = -1
        self.setMouseTracking(True)
        self.setMinimumHeight(200)

    month_clicked = Signal(int)

    # ---------- 交互 ----------
    def _group_at(self, x: float) -> int:
        slot = max(1.0, self.width() / 12.0)
        return max(0, min(11, int(x / slot)))

    def set_current(self, idx: int):
        """外部设置常亮选中的月(-1=无), 不发信号。"""
        if idx != self._sel:
            self._sel = idx
            self.update()

    def mouseMoveEvent(self, e):
        idx = self._group_at(e.position().x())
        if idx != self._hover:
            self._hover = idx
            self.update()
        m = self._m[idx]
        s = self._s[idx]
        self.setToolTip(t(f"{idx + 1}月 · {m} 张 · {s} 种",
                          f"{_EN_M[idx]} · {m} photos · {s} species"))
        super().mouseMoveEvent(e)

    def mousePressEvent(self, e):
        self.month_clicked.emit(self._group_at(e.position().x()))
        super().mousePressEvent(e)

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
        c_new = QColor(theme.ORANGE)      # 鸟种数=第二个主题色
        c_base = QColor(theme.SEP)        # 零数据浅色基线
        for i in range(12):
            cx = slot * i + slot / 2
            x1, x2 = cx - bw - 1.5, cx + 1.5
            if i == self._hover or i == self._sel:
                # 悬浮/选中整组淡高亮(主题 token, 深浅主题都对)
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
            if i == self._sel:
                # 选中月: 月份刻度下一小条蓝色下划线(常亮标记)
                p.setPen(Qt.NoPen)
                p.setBrush(c_photos)
                p.drawRoundedRect(QRectF(slot * i + slot * 0.3,
                                         h - self.BOTTOM + 15,
                                         slot * 0.4, 3), 1.5, 1.5)
        # 图例两项(左上)
        f = QFont(self.font())
        f.setPixelSize(11)
        p.setFont(f)
        fm = p.fontMetrics()
        lx = 2.0
        for col, lab in ((c_photos, t("照片", "Photos")),
                         (c_new, t("鸟种", "Species"))):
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


class _MonthDetail(QWidget):
    """月度节奏详情条(总览Tab, 2.0): 「3 月 · 214 张 · 32 种 · 新增 5 种」
    + 新种名(省略号+加号余量) + 当月最佳照最多3张缩略图(year_month_stats
    的 best, 已按选最美档位+美学挑过、连拍去重)。无数据显示提示。"""

    THUMB = 56

    def __init__(self, lib, parent=None):
        super().__init__(parent)
        self.lib = lib
        self.setFixedHeight(self.THUMB + 12)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 4, 0, 2)
        row.setSpacing(10)
        self._thumbs: list[RoundedThumb] = []
        for _i in range(3):
            th = RoundedThumb(QSize(self.THUMB, self.THUMB), cover=True,
                              radius=8)
            self._thumbs.append(th)
            row.addWidget(th)
        col = QVBoxLayout()
        col.setSpacing(2)
        self._sum = QLabel("")
        self._sum.setStyleSheet(
            f"font-size:13px;font-weight:700;color:{theme.LABEL};"
            "background:transparent;")
        col.addWidget(self._sum)
        self._names = _ElidedLabel("", size=11, color=theme.LABEL_2)
        col.addWidget(self._names, 1)
        row.addLayout(col, 1)
        self.set_month(-1, None)

    def set_month(self, idx: int, stat: dict | None):
        """idx<0 或 stat=None → 显示提示文案。"""
        if idx < 0 or not stat:
            for th in self._thumbs:
                th.set_pixmap(None)
            self._sum.setText(t("点击月份查看当月详情", "Click a month "
                                "for its details"))
            self._names.set_text("")
            return
        ph = int(stat.get("photos") or 0)
        sp = int(stat.get("species") or 0)
        new = stat.get("new") or []
        self._sum.setText(t(
            f"{idx + 1} 月 · {ph} 张 · {sp} 种 · 新增 {len(new)} 种",
            f"{_EN_M[idx]} · {ph} photos · {sp} species · "
            f"{len(new)} new"))
        if new:
            head = t("新增：", "New: ")
            shown = new[:3]
            txt = head + sname_join(self.lib, shown)
            if len(new) > 3:
                txt += t(f" +{len(new) - 3}", f" +{len(new) - 3}")
            self._names.set_text(txt)
        else:
            self._names.set_text(t("本月没有新种", "No new species "
                                   "this month"))
        for i, th in enumerate(self._thumbs):
            pm = None
            best = stat.get("best") or []
            b = best[i] if i < len(best) else None
            if b:
                fh = b.get("hash") or ""
                path = b.get("path")
                if path and fh:
                    tp = ensure_thumbnail(self.lib.root, path, fh, 256)
                    if tp is not None:
                        pm = QPixmap(str(tp))
            th.set_pixmap(pm)


def sname_join(lib, codes: list[str]) -> str:
    """鸟种 code 列表 → 界面语言显示名串(月度详情用)。"""
    names = []
    for c in codes:
        row = lib.conn.execute(
            "SELECT cn, en FROM species WHERE code=?", (c,)).fetchone()
        names.append(sname(row["cn"] if row else None,
                           row["en"] if row else None) or c)
    sep = t("、", ", ")
    return sep.join(names)


class _ProvinceBars(QWidget):
    """省份排行(自绘行): 「北京 86 种 · 1,240 张」+ 按照片数比例的横条。
    年度足迹Tab取前10, 多出的画一行「其他 N 个省级地区」(不滚动);
    总览Tab取前6。行数固定 → 高度固定, 不随窗口抖动。
    B10(规格 11.2): 每行右侧直接标出该省照片占全年省级照片的百分比;
    单一省份时为 100%, 不再是无标注的满条。"""

    ROW = 30
    PAD = 4

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[tuple[str, int, int]] = []
        self._other = 0
        self._maxp = 1
        self._total = 0

    def set_rows(self, rows: list[tuple[str, int, int]], other_n: int = 0,
                 total_n: int = 0):
        self._rows = [(str(n), int(sp), int(ph)) for n, sp, ph in rows]
        self._other = int(other_n)
        self._maxp = max([1] + [ph for _n, _s, ph in self._rows])
        total = int(total_n or 0)
        self._total = total if total > 0 else \
            sum(ph for _n, _s, ph in self._rows)
        self.setFixedHeight(self.PAD * 2 + self.ROW * max(1, len(self._rows))
                            + (18 if self._other else 0))
        self.update()

    def _pct_text(self, ph: int) -> str:
        if self._total <= 0:
            return ""
        pct = ph * 100.0 / self._total
        return f"{pct:.1f}%" if pct < 9.95 else f"{pct:.0f}%"

    def paintEvent(self, e):
        if not self._rows:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        f = QFont(self.font())
        f.setPixelSize(12)
        p.setFont(f)
        fm = QFontMetrics(f)
        bar_bg = QColor(theme.SEP)
        bar_fg = QColor(theme.GREEN)
        ink = QColor(theme.LABEL)
        ink2 = QColor(theme.LABEL_2)
        y = float(self.PAD)

        def draw_row(txt: str, ph: int, ty: float):
            pct = self._pct_text(ph)
            pw = (fm.horizontalAdvance(pct) + 8) if pct else 0
            avail = max(20.0, w - pw)
            p.setPen(ink)
            p.drawText(QRectF(0, ty, avail, 15),
                       Qt.AlignmentFlag.AlignLeft
                       | Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(txt, Qt.TextElideMode.ElideRight,
                                     int(avail)))
            if pct:
                p.setPen(ink2)
                p.drawText(QRectF(w - pw, ty, pw - 2, 15),
                           Qt.AlignmentFlag.AlignRight
                           | Qt.AlignmentFlag.AlignVCenter, pct)

        for name, sp, ph in self._rows:
            txt = t(f"{name} {sp} 种 · {ph:,} 张",
                    f"{name} · {sp} species · {ph:,} photos")
            draw_row(txt, ph, y)
            bw = max(6.0, (w - 2) * ph / self._maxp)
            p.setPen(Qt.NoPen)
            p.setBrush(bar_bg)
            p.drawRoundedRect(QRectF(0, y + 18, w - 2, 5), 2.5, 2.5)
            p.setBrush(bar_fg)
            p.drawRoundedRect(QRectF(0, y + 18, bw, 5), 2.5, 2.5)
            y += self.ROW
        if self._other:
            rest = max(0, self._total - sum(ph for _n, _s, ph in self._rows))
            draw_row(t(f"其他 {self._other} 个省级地区",
                       f"+{self._other} more regions"), rest, y + 2)
        p.end()


class _NewCard(QWidget):
    """今年新种卡片(分页网格, 2.0): 方形缩略图(保持纵横比的中心裁切,
    不变形) + 中英名(超宽省略) + 「05-31 · 安徽」首录行(first 取
    MM-DD, 地区取 first_region_short; 完整日期/地区/鸟点/张数走悬浮)。
    悬浮高亮, 单击跳鸟种详情。缩略图懒解码: 卡片随所在页首次显示时才
    ensure_thumbnail——新种上百个, 全量解码会卡住切换。

    文字区高度按 QFontMetrics 实算(验收 F1): drawText 按矩形裁字,
    行高写死 15/13px 会把最后一行切掉一条——每行 = height()+1,
    TEXT_H = 三行之和 + 上下留白(底部 ≥3px)。字体必须用**控件自己的**
    font()(QSS 的 *{font-family:MiSans…} 会在 polish 时改写控件字体,
    与 QApplication.font() 度量不同——用后者算高度照样裁字)。"""

    @staticmethod
    def text_h(font: QFont) -> int:
        """文字区总高(按传入的控件字体实算)。"""
        f_cn = QFont(font)
        f_cn.setPixelSize(13)
        f_cn.setBold(True)
        f_sm = QFont(font)
        f_sm.setPixelSize(11)
        fm_cn, fm_sm = QFontMetrics(f_cn), QFontMetrics(f_sm)
        return 2 + (fm_cn.height() + 1) + (fm_sm.height() + 1) * 2 + 3

    def __init__(self, lib, s: dict, on_open):
        super().__init__()
        self.lib = lib
        self.code = s.get("code") or ""
        self.first_date = (s.get("first") or "")[:10]
        self._mmdd = (self.first_date[5:10]
                      if len(self.first_date) >= 10 else self.first_date)
        self._short = s.get("first_region_short") or ""
        self._cn = s.get("cn") or self.code
        self._en = s.get("en") or ""
        self._n = int(s.get("n") or 0)
        self._region_full = s.get("first_region") or ""
        self._site = s.get("first_site") or ""
        self._on_open = on_open
        self._path = ""
        self._hash = ""
        self._pm: QPixmap | None = None      # 512原图缩略缓存
        self._disp: QPixmap | None = None    # 按卡片尺寸重采样
        self._tried = False
        self._hover = False
        self.setCursor(Qt.PointingHandCursor)
        site = t(f" · {self._site}", f" · {self._site}") if self._site else ""
        self.setToolTip(t(
            f"{self.first_date} · {self._region_full}{site} · {self._n} 张",
            f"{self.first_date} · {self._region_full}{site} · "
            f"{self._n} photos"))

    # ---------- 数据/尺寸 ----------
    def ensure_thumb(self):
        """所在页首次显示才解码缩略图(只做一次)。path/hash 由网格建卡时
        经 set_data_photo 喂入(year_species 行里带的)。"""
        if self._tried:
            return
        self._tried = True
        if self._path and self._hash:
            tp = ensure_thumbnail(self.lib.root, self._path, self._hash, 256)
            if tp is not None:
                self._pm = QPixmap(str(tp))
                self._rescale()
                self.update()

    def set_data_photo(self, path: str | None, fh: str):
        """首录照(优先)没有可用缩略图时退回代表照, 由网格在建卡时喂入。"""
        self._path = path or ""
        self._hash = fh or ""

    def set_cell(self, cell: int):
        # 字体须 polish 后才含 QSS 的 *{font-family}——新建未显示的卡片
        # 直接读 font() 拿到的是应用默认字体, 行高算小 → 末行被裁(F1)
        self.ensurePolished()
        self.setFixedSize(QSize(cell, cell + type(self).text_h(self.font())))
        self._rescale()

    def _rescale(self):
        if self._pm is not None and self.width() > 0:
            self._disp = self._pm.scaled(
                self.width(), self.width(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation)
        else:
            self._disp = None
        self.update()

    # ---------- 交互 ----------
    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        self._on_open(self.code)
        super().mousePressEvent(e)

    # ---------- 绘制 ----------
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        w = self.width()
        th = w  # 缩略图区恒方形
        cell = QRectF(0, 0, w, self.height())
        if self._hover:
            p.setPen(QPen(QColor(theme.BLUE), 1.4))
            p.setBrush(QColor(theme.HOVER))
        else:
            p.setPen(QPen(_alpha_color(theme.CARD_BORDER, theme.SEP), 1.0))
            p.setBrush(QColor(theme.CARD))
        p.drawRoundedRect(cell, 10, 10)
        # 缩略图: 圆角裁切 + 中心裁切填满(纵横比不变形)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(1, 1, w - 2, th - 2), 9, 9)
        p.setClipPath(clip)
        if self._disp is not None and not self._disp.isNull():
            d = self._disp
            p.drawPixmap(QPointF((w - d.width()) / 2,
                                 (th - d.height()) / 2), d)
        else:
            p.fillRect(QRectF(1, 1, w - 2, th - 2), QColor(theme.FILL))
        p.setClipping(False)
        # 文字三行: 中文名(粗)/英文名(能放就放)/「05-31 · 安徽」
        # 行高用 QFontMetrics 实算(F1: 写死 15/13px 会把末行裁掉一条),
        # 行盒高 = height()+1, 总高与 text_h() 同式 → 末行底部留 ≥3px
        f_cn = QFont(self.font())
        f_cn.setPixelSize(13)
        f_cn.setBold(True)
        fm_cn = QFontMetrics(f_cn)
        f_sm = QFont(self.font())
        f_sm.setPixelSize(11)
        fm_sm = QFontMetrics(f_sm)
        lh_cn = fm_cn.height() + 1
        lh_sm = fm_sm.height() + 1
        y = th + 2
        p.setFont(f_cn)
        p.setPen(QColor(theme.LABEL))
        p.drawText(QRectF(6, y, w - 12, lh_cn),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   fm_cn.elidedText(self._cn, Qt.TextElideMode.ElideRight,
                                    w - 12))
        y += lh_cn
        p.setFont(f_sm)
        if self._en:
            p.setPen(QColor(theme.LABEL_2))
            p.drawText(QRectF(6, y, w - 12, lh_sm),
                       Qt.AlignmentFlag.AlignLeft
                       | Qt.AlignmentFlag.AlignVCenter,
                       fm_sm.elidedText(self._en, Qt.TextElideMode.ElideRight,
                                        w - 12))
        y += lh_sm
        line = self._mmdd if not self._short else t(
            f"{self._mmdd} · {self._short}",
            f"{self._mmdd} · {self._short}")
        p.setPen(QColor(theme.LABEL_2))
        p.drawText(QRectF(6, y, w - 12, lh_sm),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   fm_sm.elidedText(line, Qt.TextElideMode.ElideRight, w - 12))
        p.end()


class _NewSpeciesGrid(QWidget):
    """今年新种分页网格(2.0, 用户拒绝滚动条): 列数按宽度算(目标150px、
    下限110px), 行数按高度算(卡片=方图+文字区), 页大小=列×行; 翻页
    只换显示哪一页卡片, 永不出滚动条。滚轮(下=下一页)/左右方向键翻页,
    resize 后重算并夹住当前页。

    列数再加密一档(F9): 基准列数起逐次 +1, 满足「行数增加且卡宽
    ≥132px」才接受——1280×820 从 7列×2行 提到 8列×3行=24张/页, 不再
    上下各空一大条。"""

    GAP = 10
    TARGET = 150
    MIN_CARD = 110      # 基准列数的下限(极窄窗口兜底)
    GROW_MIN = 132      # 加密一档时允许的最小卡宽

    page_changed = Signal()

    def __init__(self, lib, data: list[dict], on_open, parent=None):
        super().__init__(parent)
        self._cards: list[_NewCard] = []
        for s in data:
            c = _NewCard(lib, s, on_open)
            c.set_data_photo(s.get("path"), s.get("hash") or "")
            c.setParent(self)
            c.hide()
            self._cards.append(c)
        self._page = 0
        self._cols = 1
        self._rows = 1
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    # ---------- 尺寸/分页 ----------
    def cards(self) -> list[_NewCard]:
        return list(self._cards)

    def count(self) -> int:
        return len(self._cards)

    def page_size(self) -> int:
        return max(1, self._cols * self._rows)

    def page_count(self) -> int:
        n = self.count()
        return max(1, -(-n // self.page_size()))

    def page(self) -> int:
        return self._page

    def _metrics(self) -> tuple[int, int, int]:
        self.ensurePolished()          # 字体 polish 后才含 QSS 字族(F1)
        w = max(0, self.width())
        h = max(0, self.height())
        text_h = _NewCard.text_h(self.font())
        cols = max(1, (w + self.GAP) // (self.TARGET + self.GAP))
        while cols > 1:
            cell = (w - (cols - 1) * self.GAP) // cols
            if cell >= self.MIN_CARD:
                break
            cols -= 1
        cell = max(48, (w - (cols - 1) * self.GAP) // max(1, cols))
        rows = self._rows_for(w, h, cols, cell, text_h)
        # 加密一档(F9): 列 +1 后「行数增加且卡宽 ≥ GROW_MIN」才接受
        while True:
            ncell = (w - cols * self.GAP) // (cols + 1)
            if ncell < self.GROW_MIN:
                break
            nrows = self._rows_for(w, h, cols + 1, ncell, text_h)
            if nrows <= rows:
                break
            cols, cell, rows = cols + 1, ncell, nrows
        return cols, rows, cell

    def _rows_for(self, w: int, h: int, cols: int, cell: int,
                  text_h: int) -> int:
        row_h = cell + text_h
        return max(1, (max(0, h) + self.GAP) // (row_h + self.GAP))

    def set_page(self, p: int):
        pages = self.page_count()
        p = min(max(p, 0), pages - 1)
        if p != self._page:
            self._page = p
            self._relayout()
            self.page_changed.emit()

    # ---------- 事件 ----------
    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout()
        self.page_changed.emit()

    def wheelEvent(self, e):
        # 滚轮翻页(下=下一页), 吃掉事件保证整页无滚动条
        dy = e.angleDelta().y()
        if dy:
            self.set_page(self._page + (1 if dy < 0 else -1))
        e.accept()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Left:
            self.set_page(self._page - 1)
            e.accept()
            return
        if e.key() == Qt.Key.Key_Right:
            self.set_page(self._page + 1)
            e.accept()
            return
        super().keyPressEvent(e)

    # ---------- 布局 ----------
    def _relayout(self):
        if not self._cards:
            return
        cols, rows, cell = self._metrics()
        self._cols, self._rows = cols, rows
        size = cols * rows
        self._page = min(max(self._page, 0), self.page_count() - 1)
        start = self._page * size
        self.ensurePolished()
        row_h = cell + _NewCard.text_h(self.font())
        # 剩余高度上下均分(垂直居中, 不留一整块下空), 卡片尺寸只由列数
        # 定(列=宽度/目标150), 永不越出网格
        used = rows * row_h + (rows - 1) * self.GAP
        y0 = max(0, (self.height() - used) // 2)
        for i, c in enumerate(self._cards):
            if start <= i < start + size:
                r, col = divmod(i - start, cols)
                c.set_cell(cell)
                c.setGeometry(col * (cell + self.GAP),
                              y0 + r * (row_h + self.GAP),
                              cell, row_h)
                # 显式 show/hide 态必须用 isHidden() 判——isVisible() 级联
                # 祖先(整页隐藏时全是 False), 换页尺寸缩小后上一页多出的
                # 卡片 hide() 会被跳过, 页面一显示就叠出旧位置的鬼影卡
                if c.isHidden():
                    c.show()
                    c.ensure_thumb()
            elif not c.isHidden():
                c.hide()

    def paintEvent(self, e):
        if self._cards:
            return
        p = QPainter(self)
        f = QFont(self.font())
        f.setPixelSize(13)
        p.setFont(f)
        p.setPen(QColor(theme.LABEL_2))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                   t("今年没有新种", "No new species this year"))
        p.end()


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
            from .viewer import open_photo_viewer
            open_photo_viewer(self.lib, self.win, self._pid,
                              list(self._ids), owner=self.win)
        super().mousePressEvent(e)


class _BestGrid(QWidget):
    """方形缩略图网格: 列数随可用宽度自适应(每格约 150px, 夹在 3~6 列),
    行高=列宽(格子恒方形, 缩略图不变形)。

    fit_height=True(十八图整屏Tab, 2.0): 行数=ceil(n/列数), 格子改由
    **宽高共同**约束缩放, 保证 3行×6列 连同图下鸟种名一行整屏放下、
    永不超出控件(即整页无滚动)。图下题注=鸟种名, 由本控件自绘。"""

    GAP = 12
    CELL = 150
    CAPTION_H = 20

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tiles: list[QWidget] = []
        self._captions: list[str] = []
        self._fit_h = False
        sp = self.sizePolicy()
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)

    def set_tiles(self, tiles: list, captions: list[str] | None = None):
        for old in self._tiles:
            old.setParent(None)
            old.deleteLater()
        self._tiles = list(tiles)
        self._captions = list(captions or [])
        for t_ in self._tiles:
            t_.setParent(self)
            t_.show()
        self._relayout()

    def set_fit_height(self, on: bool):
        self._fit_h = bool(on)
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
        extra = self.CAPTION_H if self._fit_h else 0
        return rows * self._cell(w, cols) + (rows - 1) * self.GAP \
            + rows * extra

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout()

    def _relayout(self):
        w = self.width()
        n = len(self._tiles)
        if not n or w <= 0:
            return
        cols = self._cols(w)
        rows = -(-n // cols)
        cap = self.CAPTION_H if self._fit_h else 0
        cell = self._cell(w, cols)
        if self._fit_h and self.height() >= rows:
            # 整屏模式: 高度也算进格子大小, 3×6 连题注必放下(不裁不滚)
            cell = min(cell, (self.height() - (rows - 1) * self.GAP
                              - rows * cap) // rows)
        cell = max(48, cell)
        for i, t_ in enumerate(self._tiles):
            r, c = divmod(i, cols)
            t_.setFixedSize(QSize(cell, cell))
            t_.setGeometry(c * (cell + self.GAP),
                           r * (cell + cap + self.GAP), cell, cell)
            t_.rescale()
        self.update()

    def paintEvent(self, e):
        if not (self._fit_h and self._tiles):
            return
        p = QPainter(self)
        f = QFont(self.font())
        f.setPixelSize(11)
        p.setFont(f)
        fm = QFontMetrics(f)
        p.setPen(QColor(theme.LABEL_2))
        for i, t_ in enumerate(self._tiles):
            if i >= len(self._captions):
                break
            g = t_.geometry()
            txt = fm.elidedText(self._captions[i],
                                Qt.TextElideMode.ElideRight, g.width())
            p.drawText(QRectF(g.x(), g.y() + g.height() + 2, g.width(),
                              self.CAPTION_H - 2),
                       Qt.AlignmentFlag.AlignHCenter
                       | Qt.AlignmentFlag.AlignVCenter, txt)
        p.end()


class YearReviewPage(QWidget):
    def __init__(self, lib, win):
        super().__init__()
        self.lib = lib
        self.win = win
        self._year = None
        self._sig = None              # (year, photos, 鸟种数, 新种, 十八图,…)
        self._rep: dict = {}
        self._species: list = []
        self._month_stats: list | None = None    # 惰性(Tab1 首显才算)
        self._geo: dict | None = None            # 惰性(Tab1/Tab3 首显才算)
        self._counts: dict | None = None         # 惰性(同上)
        self._tab = 0
        self._tab_dirty = [True, True, True, True]
        self._stat_labels: list[QLabel] = []   # 五张统计卡的大数字标签
        self._new_rows: list[QWidget] = []     # 今年新种卡片(全量, 分页显示)
        self._new_grid: _NewSpeciesGrid | None = None
        self._new_prev = self._new_next = None
        self._new_page_lbl: QLabel | None = None
        self._new_total_lbl: QLabel | None = None
        self._geo_map = None                 # Tab3 大图句柄(特写截图用)
        self._overview_map = None            # Tab1 紧凑地图句柄(截图用)
        self._month_bars: _MonthBars | None = None
        self._month_detail: _MonthDetail | None = None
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

        # 整屏Tab(2.0): 分段控件 + 四页堆叠, 全页无滚动区
        self._seg = SegmentedControl(
            [t("总览", "Overview"), t("今年新种", "New this year"),
             t("年度足迹", "Year map"), t("年度十八图", "Best 18")],
            current=0, stretch=False)
        self._seg.changed.connect(self.set_tab)
        lay.addWidget(self._seg)
        self._stack = QStackedWidget()
        self._tabs = []
        self._tab_lays = []
        for _i in range(4):
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(12)
            self._tabs.append(w)
            self._tab_lays.append(v)
            self._stack.addWidget(w)
        lay.addWidget(self._stack, 1)
        self._empty = QLabel("")
        self._empty.setObjectName("Hint")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.hide()
        lay.addWidget(self._empty, 1)

    def on_page_hidden(self):
        pass

    # ---------- 数据 ----------
    def _years(self) -> list[str]:
        rows = self.lib.conn.execute(
            "SELECT DISTINCT substr(COALESCE(e.dt_original, p.added_at),1,4) y "
            "FROM photos p LEFT JOIN exif e ON e.photo_id=p.id "
            "WHERE y IS NOT NULL AND y<>'' ORDER BY y DESC").fetchall()
        return [r["y"] for r in rows]

    def _ensure_geo(self):
        """年度足迹惰性数据(Tab1/Tab3 首次显示才算; 换年/签名变化作废)。

        地图着色/悬浮/省份排行统一用 year_geo 的 species(该省该年全部
        记录的不同鸟种数)——不再用 rank=1 口径的 year_province_species_
        counts, 免得地图标签「16 种」和排行「51 种」对不上; 后者仍保留
        给旧调用方。无省份行(库内没挂地区)时回退 rank=1 口径。"""
        if self._geo is None or self._counts is None:
            self._geo = self.lib.year_geo(self._year) or {}
            provs = self._geo.get("provinces") or []
            if provs:
                self._counts = {p["rid"]: int(p.get("species") or 0)
                                for p in provs}
            else:
                self._counts = year_province_species_counts(
                    self.lib, self._year) or {}

    def _ensure_month_stats(self):
        """逐月小结惰性数据(best 照要经 pick_diverse 去重, 首次才算)。"""
        if self._month_stats is None:
            self._month_stats = self.lib.year_month_stats(self._year) or []

    def _clear_layout(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget() if it else None
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _clear_tabs(self):
        self._stat_labels = []
        self._new_rows = []
        self._new_grid = None
        self._new_prev = self._new_next = None
        self._new_page_lbl = None
        self._month_bars = None
        self._month_detail = None
        self._best_grid = None
        self._geo_map = None
        self._overview_map = None
        for lay in self._tab_lays:
            self._clear_layout(lay)
        self._tab_dirty = [True, True, True, True]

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
            self._clear_tabs()
            self._seg.hide()
            self._stack.hide()
            self._empty.setText(t("还没有照片——导入并识别后，这里生成你的年度回顾",
                                  "Import and identify photos to build your year "
                                  "in review here"))
            self._empty.show()
            self.title.set_title(t("年度回顾", "Year in review"))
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
               tuple((s["code"], s.get("hash")) for s in species),
               # 库内任何写库(改批次地区/鸟点/评星…)都换签名: 惰性的
               # 月度最佳缩略图与足迹图才会重建(F7)
               getattr(self.lib.conn, "total_changes", 0))
        if sig == self._sig:
            return
        self._sig = sig
        self._rep = rep or {}
        self._species = species or []
        self._month_stats = None
        self._geo = None
        self._counts = None
        self._seg.show()
        self._stack.show()
        self._empty.hide()
        self.title.set_title(t(f"年度回顾 · {self._year}",
                               f"Year in review · {self._year}"))
        self._clear_tabs()
        self._show_tab(self._tab)     # 只建当前Tab, 其余切过去再建(惰性)

    # ---------- Tab 切换 ----------
    def set_tab(self, idx: int):
        """切Tab: 分段控件选中块与堆叠页手动对齐(SegmentedControl.setCurrent
        不发 changed——既有坑), 惰性内容首次显示才建。"""
        if not (0 <= idx < len(self._tabs)):
            return
        self._tab = idx
        self._seg.setCurrent(idx)
        self._stack.setCurrentIndex(idx)
        self._show_tab(idx)

    def _show_tab(self, idx: int):
        if not self._year or not self._tab_dirty[idx]:
            return
        self._tab_dirty[idx] = False
        if idx == 0:
            self._build_overview()
        elif idx == 1:
            self._build_new_tab()
        elif idx == 2:
            self._build_geo_tab()
        else:
            self._build_best_tab()

    # ---------- Tab1 总览 ----------
    def _stat_card(self, val, lab: str) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(2)
        n = QLabel(str(val))
        n.setStyleSheet(f"font-size:30px;font-weight:800;"
                        f"color:{theme.LABEL};background:transparent;")
        l = QLabel(lab)
        l.setStyleSheet(f"font-size:12px;color:{theme.LABEL_2};"
                        "background:transparent;")
        v.addWidget(n)
        v.addWidget(l)
        v.addStretch(1)
        self._stat_labels.append(n)
        return card

    def _build_overview(self):
        """总览: 5张统计卡 + 左(月度节奏/点击详情) 右(紧凑足迹图+省份排行)。"""
        self._ensure_geo()
        self._ensure_month_stats()
        rep, species = self._rep, self._species
        geo = self._geo or {}
        lay = self._tab_lays[0]
        new_n = sum(1 for s in species if s.get("first_record"))
        row = QHBoxLayout()
        row.setSpacing(12)
        self._stat_labels = []
        for val, lab in ((rep.get("photos", 0), t("照片", "Photos")),
                         (len(species), t("鸟种", "Species")),
                         (new_n, t("今年新种", "New species")),
                         (len(geo.get("spots") or []), t("鸟点", "Spots")),
                         (rep.get("days", 0), t("拍摄天数", "Days birding"))):
            row.addWidget(self._stat_card(val, lab), 1)
        host = QWidget()
        host.setLayout(row)
        lay.addWidget(host)

        content = QHBoxLayout()
        content.setSpacing(12)

        # 左半: 月度节奏(点月份出详情条)
        lcard = QFrame()
        lcard.setObjectName("Card")
        lv = QVBoxLayout(lcard)
        lv.setContentsMargins(18, 14, 18, 14)
        lv.setSpacing(8)
        lt = QLabel(t("月度节奏", "Monthly rhythm"))
        lt.setObjectName("CardTitle")
        lv.addWidget(lt)
        bars = _MonthBars(rep.get("monthly") or [0] * 12,
                          rep.get("monthly_species") or [0] * 12)
        self._month_bars = bars
        bars.month_clicked.connect(self._select_month)
        lv.addWidget(bars, 1)
        detail = _MonthDetail(self.lib)
        self._month_detail = detail
        lv.addWidget(detail)
        bd = None
        try:
            bd = self.lib.busiest_day(self._year)
        except Exception:
            bd = None
        if bd:
            hint = _ElidedLabel(t(
                f"最忙的一天 {bd.get('date', '')} · {bd.get('n', 0)} 张",
                f"Busiest day {bd.get('date', '')} · {bd.get('n', 0)} photos"),
                size=12, color=theme.LABEL_2)
            hint.setFixedHeight(18)
            lv.addWidget(hint)
        content.addWidget(lcard, 1)

        # 右半: 紧凑年度足迹(省级鸟种数 choropleth) + 省份排行前6
        rcard = QFrame()
        rcard.setObjectName("Card")
        rv = QVBoxLayout(rcard)
        rv.setContentsMargins(18, 14, 18, 14)
        rv.setSpacing(8)
        rt = QLabel(t("年度足迹", "Year footprints"))
        rt.setObjectName("CardTitle")
        rv.addWidget(rt)
        counts = self._counts or {}
        photo_counts = {p["rid"]: int(p.get("n") or 0)
                        for p in (geo.get("provinces") or [])}
        from .china_map_widget import ChinaMapWidget
        cmap = ChinaMapWidget(counts, min_height=150,
                              photo_counts=photo_counts,
                              max_labels=8)   # 小图只标鸟种数前8省(F6)
        cmap.province_clicked.connect(lambda _s: self.set_tab(2))
        self._overview_map = cmap
        rv.addWidget(cmap, 1)
        provs = sorted(geo.get("provinces") or [],
                       key=lambda x: int(x.get("species") or 0), reverse=True)
        rows = [(_region_short(p.get("rid"), p.get("name") or ""),
                 int(p.get("species") or 0), int(p.get("n") or 0))
                for p in provs[:6]]
        total_ph = sum(int(p.get("n") or 0)
                       for p in (geo.get("provinces") or []))
        pb = _ProvinceBars()
        pb.set_rows(rows, total_n=total_ph)
        rv.addWidget(pb)
        content.addWidget(rcard, 1)

        lay.addLayout(content, 1)
        # 默认选中照片最多的一个月(详情条不空着)
        monthly = rep.get("monthly") or []
        if any(monthly):
            self._select_month(max(range(12), key=lambda i: monthly[i]))

    def _select_month(self, idx: int):
        """点击月份 → 高亮柱 + 详情条(张数/鸟种/新增/最佳照)。"""
        if self._month_bars is None or self._month_detail is None:
            return
        self._month_bars.set_current(idx)
        stat = None
        if self._month_stats and 0 <= idx < len(self._month_stats):
            stat = self._month_stats[idx]
        self._month_detail.set_month(idx, stat)

    # ---------- Tab2 今年新种 ----------
    def _build_new_tab(self):
        """今年新种: 分页卡片网格填满整Tab(页大小=列×行, 永不出滚动条)。"""
        lay = self._tab_lays[1]
        new_list = [s for s in self._species if s.get("first_record")]
        if not new_list:
            empty = QLabel(t("今年没有新种", "No new species this year"))
            empty.setObjectName("Hint")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(empty, 1)
            return
        grid = _NewSpeciesGrid(self.lib, new_list,
                               lambda code: self.win.open_species(code))
        self._new_grid = grid
        self._new_rows = grid.cards()
        grid.page_changed.connect(self._update_new_footer)
        lay.addWidget(grid, 1)
        footer = QHBoxLayout()
        footer.setSpacing(8)
        # 方按钮必须走 square_button(theme/widgets): 全局按钮左右各 18px
        # 内边距会把 30px 宽按钮的内容区挤成负数, ‹› 字形整个被裁成空框
        self._new_prev = square_button("‹", 28)
        self._new_next = square_button("›", 28)
        self._new_prev.setToolTip(t("上一页", "Previous page"))
        self._new_next.setToolTip(t("下一页", "Next page"))
        self._new_prev.setAccessibleName(self._new_prev.toolTip())
        self._new_next.setAccessibleName(self._new_next.toolTip())
        self._new_prev.clicked.connect(lambda: self._flip_new(-1))
        self._new_next.clicked.connect(lambda: self._flip_new(1))
        footer.addWidget(self._new_prev)
        self._new_page_lbl = QLabel("")
        footer.addWidget(self._new_page_lbl)
        footer.addWidget(self._new_next)
        footer.addStretch(1)
        total = QLabel(t(f"共 {len(new_list)} 种",
                         f"{len(new_list)} species in total"))
        total.setStyleSheet(f"font-size:12px;color:{theme.LABEL_2};"
                            "background:transparent;")
        footer.addWidget(total)
        self._new_total_lbl = total
        lay.addLayout(footer)
        grid.setFocus()
        self._update_new_footer()

    def _flip_new(self, d: int):
        if self._new_grid is not None:
            self._new_grid.set_page(self._new_grid.page() + d)

    def _update_new_footer(self):
        if self._new_grid is None or self._new_page_lbl is None:
            return
        g = self._new_grid
        p, n = g.page(), g.page_count()
        self._new_page_lbl.setText(t(f"第 {p + 1} / {n} 页",
                                     f"Page {p + 1} / {n}"))
        if self._new_prev is not None:
            self._new_prev.setEnabled(p > 0)
        if self._new_next is not None:
            self._new_next.setEnabled(p < n - 1)

    def keyPressEvent(self, e):
        # 左右方向键翻新种页(网格自己有焦点时由网格处理, 这里兜底)
        if self._tab == 1 and self._new_grid is not None:
            if e.key() == Qt.Key.Key_Left:
                self._flip_new(-1)
                e.accept()
                return
            if e.key() == Qt.Key.Key_Right:
                self._flip_new(1)
                e.accept()
                return
        super().keyPressEvent(e)

    # ---------- Tab3 年度足迹 ----------
    def _build_geo_tab(self):
        """年度足迹: 左70%大图(鸟种数着色+悬浮带张数+小省药丸+鸟点点位),
        右30% 省份排行前10/统计块/脚注, 全部塞进一屏(不滚动)。"""
        self._ensure_geo()
        geo = self._geo or {}
        lay = self._tab_lays[2]
        row = QHBoxLayout()
        row.setSpacing(12)
        counts = self._counts or {}
        photo_counts = {p["rid"]: int(p.get("n") or 0)
                        for p in (geo.get("provinces") or [])}
        spots_dots = [(sp.get("lon"), sp.get("lat"), sp.get("name") or "",
                       int(sp.get("n") or 0))
                      for sp in (geo.get("spots") or [])]
        from .china_map_widget import ChinaMapWidget
        m = ChinaMapWidget(counts, min_height=240,
                           photo_counts=photo_counts, spots=spots_dots)
        self._geo_map = m
        row.addWidget(m, 7)
        rcard = QFrame()
        rcard.setObjectName("Card")
        rv = QVBoxLayout(rcard)
        rv.setContentsMargins(18, 14, 18, 14)
        rv.setSpacing(8)
        rt = QLabel(t("省份排行", "Provinces"))
        rt.setObjectName("CardTitle")
        rv.addWidget(rt)
        provs = sorted(geo.get("provinces") or [],
                       key=lambda x: int(x.get("species") or 0), reverse=True)
        all_rows = [(_region_short(p.get("rid"), p.get("name") or ""),
                     int(p.get("species") or 0), int(p.get("n") or 0))
                    for p in provs]
        pb = _ProvinceBars()
        pb.set_rows(all_rows[:10], other_n=max(0, len(all_rows) - 10),
                    total_n=sum(ph for _n, _s, ph in all_rows))
        rv.addWidget(pb)
        rv.addSpacing(4)
        # 统计块 2×2: 鸟点 / 省级地区 / 拍摄天数 / 最多产的鸟点
        spots = geo.get("spots") or []
        best_spot = max(spots, key=lambda x: int(x.get("n") or 0)) \
            if spots else None
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)

        def cell(r, c, val, cap):
            v = QLabel(str(val))
            v.setStyleSheet(f"font-size:20px;font-weight:800;"
                            f"color:{theme.LABEL};background:transparent;")
            v.setWordWrap(False)
            l = QLabel(cap)
            l.setStyleSheet(f"font-size:11px;color:{theme.LABEL_2};"
                            "background:transparent;")
            box = QVBoxLayout()
            box.setSpacing(0)
            box.addWidget(v)
            box.addWidget(l)
            host = QWidget()
            host.setLayout(box)
            grid.addWidget(host, r, c)

        cell(0, 0, len(spots), t("鸟点", "Spots"))
        cell(0, 1, len(counts), t("省级地区", "Provinces"))
        cell(1, 0, self._rep.get("days", 0), t("拍摄天数", "Days birding"))
        if best_spot:
            cell(1, 1, t(f"{best_spot.get('n', 0)} 张",
                         f"{best_spot.get('n', 0)} photos"),
                 t(f"最多产的鸟点：{best_spot.get('name', '')}",
                   f"Top spot: {best_spot.get('name', '')}"))
        else:
            cell(1, 1, "—", t("最多产的鸟点", "Top spot"))
        rv.addLayout(grid)
        rv.addStretch(1)
        foot = QLabel(t("无坐标的照片不显示在地图上（不虚构位置）。",
                        "Photos without coordinates are not placed "
                        "(no guessing)."))
        foot.setObjectName("Hint")
        foot.setWordWrap(True)
        rv.addWidget(foot)
        row.addWidget(rcard, 3)
        lay.addLayout(row)

    # ---------- Tab4 年度十八图 ----------
    def _build_best_tab(self):
        """年度十八图: 3行×6列 方形格随窗口宽高缩放整屏放下(图下题注=鸟种
        名), 点击进大图查看器; 无入选照片时给提示。"""
        lay = self._tab_lays[3]
        card = QFrame()
        card.setObjectName("Card")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(18, 14, 18, 14)
        cv.setSpacing(10)
        tt = QLabel(t("年度十八图 · 星级优先，同星级按 AI 美学",
                      "Best 18 · star rating first, then AI aesthetic"))
        tt.setObjectName("CardTitle")
        cv.addWidget(tt)
        best = self._rep.get("best18") or []
        if best:
            ids = []
            for b in best:
                r = self.lib.conn.execute(
                    "SELECT id FROM photos WHERE file_hash=? LIMIT 1",
                    (b.get("hash") or "",)).fetchone()
                ids.append(r["id"] if r else None)
            grid = _BestGrid()
            self._best_grid = grid
            grid.set_fit_height(True)
            grid.set_tiles(
                [_BestTile(self.lib, self.win, b, ids[i], ids)
                 for i, b in enumerate(best)],
                captions=[b.get("name") or "" for b in best])
            cv.addWidget(grid, 1)
        else:
            empty = QLabel(t("今年还没有入选的年度最佳照片",
                             "No best photos picked for this year yet"))
            empty.setObjectName("Hint")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cv.addWidget(empty, 1)
        lay.addWidget(card)

    # ---------- 动作 ----------
    def _open_yearbook(self):
        """跳到同一年的「年度年鉴」(A4 排版预览)。"""
        self.win.switch_to("yearbook")
        pg = self.win.pages.get("yearbook")
        if pg is not None and self._year \
                and callable(getattr(pg, "set_year", None)):
            pg.set_year(self._year)
