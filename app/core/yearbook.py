# -*- coding: utf-8 -*-
"""年鉴 A4 页面模型与绘制(设计规范-年鉴与静态站 §3; 2026-12-14 二次重做)。

**单一排版真相**: 页面一律按毫米绘制, 调用方只给 k(每毫米多少设备像素)
——PDF(150dpi→5.906 px/mm)与软件内预览(任意缩放)走同一套 draw()。
规范 §3.4「不要为软件预览和 PDF 分别维护两套布局」由此保证。

页面序(2026-12-14 用户拍板): 封面 → 年度回顾 → 年度节奏(12 行逐月,
替代旧时间线, 一月都不丢) → 年度足迹(省份填色按鸟种数+小省引线气泡
+双栏排行) → 今年新种(纯文字清单, 按首录月分组; 档案页已给每种配图,
这里不再放照片) → 鸟种档案(2列, 自动分页) → 年度精选十八图(3×6,
统一 5:3 裁切)。

数据源: yearly_report / year_species / year_geo / year_timeline /
year_month_stats / busiest_day(db.py 2026-12-14 增补)。缺失字段一律
.get() 降级(缺什么省什么), 不虚构。

色板只用规范值(浅色/深色两套); 照片不做任何滤镜/调色(规范 §3.5)。
"""
from __future__ import annotations

import json
import math
import threading
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QImage,
                           QLinearGradient, QPainter, QPainterPath, QPen)

from ..i18n import t, sname
from ..paths import assets_dir

# ---------------- 版面常量(规范 §3.1) ----------------
PAGE_W, PAGE_H = 210.0, 297.0     # mm, A4 竖版
MARGIN = 14.0                     # mm, 四边安全边距
CONTENT_W = PAGE_W - 2 * MARGIN   # 182mm
CONTENT_H = PAGE_H - 2 * MARGIN   # 269mm
GUTTER = 4.0                      # mm, 12 列栅格间距
COL = (CONTENT_W - 11 * GUTTER) / 12.0

SP_PER_PAGE = 4                   # 鸟种档案每页卡数(2列×2行, 大图)
GRID_COLS, GRID_ROWS = 3, 6       # 十八图 3×6
GRID_RATIO = 5 / 3                # 统一裁切比例(宽/高)

NS_HDR_H, NS_ENT_H = 7.6, 5.2     # 今年新种文字清单: 月组头/条目行高(mm)
NS_COL_GAP = 6.0                  # 新种清单栏距
MAP_H = 148.0                     # 年度足迹: 地图框高(mm, 约页面上 2/3)
MAP_FILL = 0.97                   # 地图在框内的填充系数(2026-12-14 调大)

# 小省名单(2026-12-14 用户反馈: 多边形太小, 数字直接画会挤成一团)
_TINY_PROVS = ("北京市", "天津市", "上海市", "重庆市", "香港特别行政区",   # i18n:ok
               "澳门特别行政区", "宁夏回族自治区", "海南省")  # i18n:ok
# 引线气泡方向(固定, 用户指定): (dx, dy), 1=右/下 -1=左/上 0=居中
_PILL_DIR = {"北京市": (-1, -1), "天津市": (1, 0), "上海市": (1, 0),   # i18n:ok
             "重庆市": (-1, 1), "香港特别行政区": (1, 1),              # i18n:ok
             "澳门特别行政区": (0, 1), "宁夏回族自治区": (-1, 0),      # i18n:ok
             "海南省": (1, 1)}                                        # i18n:ok
# 防重叠搜索的备选方向全集(首选方向被占/出框时按此顺序试其余 7 个)
_ALL_DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1),
             (1, 1), (-1, -1), (1, -1), (-1, 1))
_MONTHS_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class Palette:
    """规范 §1.3 色板(浅/深两套, 信息层级一致)。"""

    def __init__(self, bg, card, ink, ink2, ink3, line, accent, map_bg,
                 hi, scrim=(0, 0, 0)):
        self.bg, self.card = bg, card
        self.ink, self.ink2, self.ink3 = ink, ink2, ink3
        self.line, self.accent, self.map_bg = line, accent, map_bg
        self.hi = hi          # 有数据省份浅填充
        self.scrim = scrim    # 封面色调(0=黑)


LIGHT = Palette(bg="#FFFFFF", card="#FFFFFF", ink="#20252B", ink2="#68727D",
                ink3="#929BA5", line="#E7EBEF", accent="#527C70",
                map_bg="#EDF2F5", hi="#E2EFE8")
DARK = Palette(bg="#111820", card="#1B2630", ink="#F3F5F7", ink2="#A6B0BA",
               ink3="#77838F", line="#303C47", accent="#83B5A2",
               map_bg="#202C36", hi="#26352F")


# ---------------- 纯文本/纯数值小助手(建文档期分页决策用, 不碰 Qt) ----------------
def _est_w(text: str, h_mm: float) -> float:
    """mm 字宽估算(建文档期没有绘制设备, 用字宽模型做分栏/分页决策):
    CJK≈1.02em, 其余≈0.62em, 空格≈0.32em。绘制期仍以 QFontMetrics 实测,
    放不下的行一律绘制期省略, 所以估算偏差不会造成溢出。"""
    w = 0.0
    for ch in text:
        if ord(ch) >= 0x2E80:
            w += 1.02
        elif ch == " ":
            w += 0.32
        else:
            w += 0.62
    return w * h_mm


def _mix(c1: str, c2: str, t: float) -> QColor:
    """两个规范色板色之间的线性插值(地图填色强度用)。"""
    a, b = QColor(c1), QColor(c2)
    return QColor(round(a.red() + (b.red() - a.red()) * t),
                  round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


def _prov_short(name: str) -> str:
    """geojson 省名 → 简称(北京市→北京 / 新疆维吾尔自治区→新疆 /
    香港特别行政区→香港)。地图标注兜底用; 有 region_display 名时优先
    走 _rid_short(随界面语言)。"""
    for suf in ("特别行政区", "维吾尔自治区", "壮族自治区", "回族自治区",   # i18n:ok
                "自治区", "省", "市"):                        # i18n:ok
        if name.endswith(suf) and len(name) > len(suf):
            return name[:-len(suf)]
    return name


def _rid_short(rid, display: str) -> str:
    """region_display() 的短版(与 db._region_short 同款规则):
    中国省级去掉「中国·」前缀只留省名, 外国保留完整显示名。"""
    if rid and str(rid).upper().startswith("CN-") and "·" in (display or ""):
        return display.rsplit("·", 1)[-1]
    return display or ""


# ---------------- 取图状态(PD-2/PD-3) ----------------
# 失败原因键(源自 media.ensure_thumbnail_status 的状态, 归成四类)
_FAIL_STATES = ("source_missing", "source_unreadable", "video", "failed")
_REASON_TEXT = {
    "source_missing": ("文件不存在", "file missing"),         # i18n:ok 原因表
    "source_unreadable": ("无法解码", "cannot decode"),       # i18n:ok 原因表
    "video": ("视频", "video"),                               # i18n:ok 原因表
    "failed": ("失败", "failed"),                             # i18n:ok 原因表
}


def reason_text(key: str) -> str:
    """失败原因键 → 用户可读原因(PD-3/PD-4 清单用)。"""
    pair = _REASON_TEXT.get(key) or _REASON_TEXT["failed"]
    return t(pair[0], pair[1])


class PhotoResult:
    """加载器单次取图的结果(PD-3): 图 + 状态。
    status: "ok" / "degraded" / "degraded:<原因键>" / "missing" /
    "missing:<原因键>"(原因键 ∈ _FAIL_STATES, 展示经 reason_text())。
    img: QImage | None。兼容旧调用契约: isNull/width/height/
    devicePixelRatio/cacheKey 转发到 img(缺图时宽高=0)。"""

    __slots__ = ("img", "status", "kind", "hash", "name")

    def __init__(self, img, status: str, fhash: str = "", name: str = ""):
        self.img = img
        self.status = status
        self.kind = status.split(":", 1)[0]
        self.hash = fhash
        self.name = name              # 照片文件名(汇总清单展示用)

    def isNull(self) -> bool:
        return self.img is None or self.img.isNull()

    def width(self) -> int:
        return self.img.width() if self.img is not None else 0

    def height(self) -> int:
        return self.img.height() if self.img is not None else 0

    def devicePixelRatio(self) -> float:
        return self.img.devicePixelRatio() if self.img is not None else 1.0

    def cacheKey(self):
        return self.img.cacheKey() if self.img is not None else 0

    @property
    def reason(self) -> str:
        """失败原因键(没有冒号部分时为空串)。"""
        return self.status.split(":", 1)[1] if ":" in self.status else ""


# ---------------- QPainter 毫米助手 ----------------
class Pg:
    """按毫米作画的迷你包装: 所有坐标/字号都乘 k(px per mm)。"""

    def __init__(self, p: QPainter, k: float, pal: Palette, scaled=None,
                 report=None, page=0, drawn=None):
        self.p, self.k, self.pal = p, k, pal
        self.scaled = scaled            # 照片缩放结果缓存(YearbookDoc._scaled)
        self.report = report            # 取图状态汇总回调(YearbookDoc, PD-3)
        self.page = page                # 当前页(1 基, 汇总清单用)
        self.drawn = drawn              # 实际画过的字符集(PD-6 收集)
        dev = self.p.device()           # QPdfWriter=1.0, 屏幕预览=真实DPR
        self.dpr = dev.devicePixelRatioF() if dev is not None else 1.0
        if not self.dpr:
            self.dpr = 1.0

    def r(self, x, y, w, h) -> QRectF:
        return QRectF(x * self.k, y * self.k, w * self.k, h * self.k)

    def mm(self, v: float) -> float:
        return v * self.k

    def font(self, h_mm: float, bold=False, serif=False, tracking=0.0):
        f = QFont("Georgia" if serif else "Microsoft YaHei")
        if serif:
            f.setFamilies(["Georgia", "Noto Serif SC", "SimSun"])
        else:
            f.setFamilies(["Microsoft YaHei", "Segoe UI", "Noto Sans SC"])
        f.setPixelSize(max(1, round(h_mm * self.k)))
        f.setBold(bold)
        if tracking:
            f.setLetterSpacing(QFont.AbsoluteSpacing, tracking * self.k)
        return f

    def advance(self, s: str, h_mm: float, bold=False, serif=False) -> float:
        """文本实测宽度(mm) —— 年度节奏/今年新种的省略与排布用。"""
        fm = QFontMetrics(self.font(h_mm, bold, serif))
        return fm.horizontalAdvance(s) / self.k

    def elided(self, s: str, w_mm: float, h_mm: float, bold=False,
               serif=False) -> str:
        """按实测字宽把文本省略到 w_mm 内(单行)。"""
        fm = QFontMetrics(self.font(h_mm, bold, serif))
        return fm.elidedText(s, Qt.ElideRight, max(1, int(self.mm(w_mm))))

    def text(self, rect: QRectF, s: str, h_mm: float, color: str,
             bold=False, serif=False, align=Qt.AlignLeft | Qt.AlignVCenter,
             tracking=0.0):
        if self.drawn is not None and s:
            self.drawn.update(s)    # PD-6: 收集实际画过的字符
        self.p.setFont(self.font(h_mm, bold, serif, tracking))
        self.p.setPen(QColor(color))
        self.p.drawText(rect, int(align), s)

    def fill(self, rect: QRectF, color, radius=0.0):
        self.p.setPen(Qt.NoPen)
        self.p.setBrush(QColor(color) if isinstance(color, str) else color)
        if radius:
            self.p.drawRoundedRect(rect, self.mm(radius), self.mm(radius))
        else:
            self.p.drawRect(rect)

    def line(self, x1, y1, x2, y2, color: str, w_mm=0.25):
        self.p.setPen(QPen(QColor(color), max(1.0, self.mm(w_mm))))
        self.p.drawLine(QPointF(self.mm(x1), self.mm(y1)),
                        QPointF(self.mm(x2), self.mm(y2)))

    def scrim(self, rect: QRectF, stops):
        """半透明渐变压暗层(PD-1): 先把渐变画进 Format_ARGB32_Premultiplied
        的 QImage 再 drawImage。QPdfWriter 把「带透明度的线性渐变笔刷」写成
        不透明纯色渐变+蒙版, 两个主流阅读引擎都按字面渲染成整层不透明
        (D1 根因: 封面照片被盖住); 位图路径在 PDFium/MuPDF 下都正确,
        软件内预览走同一函数, 观感不变。
        rect: 设备像素矩形(渐变沿竖直方向); stops: [(位置0~1, QColor)]。
        任一边超过 1024(封面整页)时用 2×512 竖条拉伸, 避免整页位图撑大
        文件; 小面积(年度精选标题条)按实际设备尺寸生成。"""
        if not stops:
            return
        dw = max(1, int(rect.width()))
        dh = max(1, int(rect.height()))
        if dw > 1024 or dh > 1024:
            w, h = 2, 512
        else:
            w, h = dw, dh
        img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        ip = QPainter(img)
        lg = QLinearGradient(0.0, 0.0, 0.0, float(h))
        for pos, color in stops:
            lg.setColorAt(pos, color)
        ip.fillRect(0, 0, w, h, lg)
        ip.end()
        self.p.drawImage(rect, img, QRectF(0, 0, w, h))

    def photo(self, pm, rect: QRectF, radius=0.0,
              pos=(0.5, 0.5), fit=False) -> bool:
        """照片填充。默认 cover 裁切(pos 控取景重心); fit=True=**整图可见**
        (KeepAspectRatio 居中, 中性底垫底——竖版鸟照不被裁掉头尾)。
        缺图=占位底色。缩放到**设备像素**(逻辑尺寸×DPR)再按 DPR 回画——
        高分屏预览不发糊; 结果按 (cacheKey, 设备宽, 设备高, fit) 缓存,
        重绘不再重采样。
        PD-5: 取图/缩放缓存/绘制一律 QImage(QImage 允许在界面线程之外
        读取与缩放, QPixmap 不保证)——缓存基图入库后只做读取与 scaled()
        这类 const 操作; scaled() 结果经 setDevicePixelRatio 内部 detach
        分离成独享副本后才入缓存, 隐式共享对象绝不被原地改写。
        pm: PhotoResult(加载器返回, PD-3) 或 QImage/QPixmap/None。"""
        res = pm if isinstance(pm, PhotoResult) else None
        img = res.img if res is not None else pm
        if self.report is not None and res is not None \
                and res.kind != "ok":
            self.report(res, self.page)     # PD-3: 降级/缺图都进汇总
        if img is None or img.isNull():
            self.fill(rect, self.pal.card if self.pal.bg != self.pal.card
                      else "#F0F1F4", radius)
            if res is not None and res.kind == "missing" \
                    and rect.width() >= self.mm(16):
                # YS-8: 预览连一张缓存都取不到的占位块, 写明原图不可用
                self.text(rect, t("原图不可用", "Original unavailable"),
                          2.6, self.pal.ink3, align=Qt.AlignCenter)
            return False
        dpr = self.dpr
        tw = max(1, int(rect.width() * dpr))
        th = max(1, int(rect.height() * dpr))
        key = (img.cacheKey(), tw, th, bool(fit))
        scaled = self.scaled.get(key) if self.scaled is not None else None
        if scaled is None:
            scaled = img.scaled(tw, th, Qt.KeepAspectRatio if fit
                                else Qt.KeepAspectRatioByExpanding,
                                Qt.SmoothTransformation)
            scaled.setDevicePixelRatio(dpr)
            if self.scaled is not None:
                if len(self.scaled) > 300:
                    self.scaled.clear()
                self.scaled[key] = scaled
        w = scaled.width() / dpr            # 之后的居中/裁切全按逻辑尺寸
        h = scaled.height() / dpr
        self.p.save()
        if radius:
            clip = QPainterPath()
            clip.addRoundedRect(rect, self.mm(radius), self.mm(radius))
            self.p.setClipPath(clip)
        else:
            self.p.setClipRect(rect)
        if fit:
            pad = self.pal.card            # YS-6: 垫底色与卡片同色, 消卡内第二层矩形
            self.p.setPen(Qt.NoPen)
            self.p.setBrush(QColor(pad))
            self.p.drawRect(rect)
            tgt = QRectF(rect.x() + (rect.width() - w) / 2,
                         rect.y() + (rect.height() - h) / 2, w, h)
        else:
            sx = (w - rect.width()) * pos[0]
            sy = (h - rect.height()) * pos[1]
            tgt = QRectF(rect.x() - sx, rect.y() - sy, w, h)
        src = QRectF(0, 0, scaled.width(), scaled.height())
        if isinstance(scaled, QImage):
            self.p.drawImage(tgt, scaled, src)
        else:                       # 兼容测试注入的 QPixmap 降级源
            self.p.drawPixmap(tgt, scaled, src)
        self.p.restore()
        return True


# ---------------- 省界几何(地图页共用; 纯几何在 china_geo, 本模块保留 Qt 路径) ----------------
from .china_geo import (  # noqa: F401  (re-export for existing imports/tests)
    _load_geo, map_box, proj_geo, province_rings, province_centers,
    region_province_name,
)


def province_paths() -> list[tuple[str, QPainterPath]]:
    """省界 → QPainterPath(地图坐标空间); 一次构建缓存。"""
    g = _load_geo()
    if "paths" in g:
        return g["paths"]
    out = []
    for f in g["feats"]:
        path = QPainterPath()
        path.setFillRule(Qt.OddEvenFill)
        for poly in f["polys"]:
            for ring in poly:
                if len(ring) < 3:
                    continue
                pts = [QPointF(*proj_geo(x, y)) for x, y in ring]
                path.moveTo(pts[0])
                for q in pts[1:]:
                    path.lineTo(q)
                path.closeSubpath()
        out.append((f["name"], path))
    g["paths"] = out
    return out


# ---------------- 文档 ----------------
class YearbookDoc:
    """一本年鉴: 页数 + 逐页绘制。数据全部真实(不做填充/不重复照片)。

    页序(0 基): 0 封面 / 1 回顾 / 2 节奏 / 3 足迹 /
    4..4+np-1 今年新种(np=首录种清单页数, 无首录=0) /
    4+np..+sp-1 鸟种档案 / 末页 十八图。
    """

    def __init__(self, rep: dict, species: list[dict], geo: dict,
                 timeline: list[dict], year: str, pal: Palette = LIGHT,
                 cover: str = "full", creator: str = "",
                 photo=None, month_stats=None, busiest=None):
        self.rep, self.species, self.geo = rep, species, geo
        self.timeline, self.year = timeline, year
        self.pal, self.cover, self.creator = pal, cover, creator
        self.photo = photo or (lambda h, path, px: None)
        self._scaled: dict = {}            # photo() 缩放结果缓存(随文档生灭)
        self.drawn_chars: set[str] = set() # 实际画过的字符(PD-6 CMap 修正)
        self._photo_issues: list[dict] = []   # 取图降级/缺图汇总(PD-3)
        self._issue_seen: set = set()
        self.month_stats, self.busiest = month_stats, busiest
        self._sp_by_code = {s.get("code"): s for s in species
                            if s.get("code")}
        # 今年新种=该年首录(lifer)的鸟种, species 已按首见日期升序
        self.new_species = [s for s in species if s.get("first_record")]
        self.month_rows = self._norm_months(month_stats)
        self._ns_plan = self._plan_new()   # 文字清单分栏/分页方案
        self.new_pages = len(self._ns_plan) if self.new_species else 0
        self.sp_pages = max(1, math.ceil(len(species) / SP_PER_PAGE))
        self._map_labels: list[dict] | None = None   # 足迹页标注(惰性)

    @property
    def page_count(self) -> int:
        # 封面 / 回顾 / 节奏 / 足迹固定 4 页 + 今年新种(有首录种才有)
        # + 鸟种档案(自动分页) + 十八图
        return 5 + self.new_pages + self.sp_pages

    # ---------- 取图状态汇总(PD-3) ----------
    def _note_issue(self, res: PhotoResult, page: int):
        """加载器返回降级/缺图时记一条(同图同页同状态只记一次)。"""
        if res is None or res.kind == "ok":
            return
        key = (res.hash, page, res.kind)
        if key in self._issue_seen:
            return
        self._issue_seen.add(key)
        self._photo_issues.append({"hash": res.hash, "file": res.name,
                                   "page": page, "kind": res.kind,
                                   "reason": res.reason})

    @property
    def photo_issues(self) -> list[dict]:
        """本次绘制取到 degraded/missing 的图(每条含 hash/file/page/kind/
        reason; reason 为失败原因键, 展示经 yearbook.reason_text())。"""
        return list(self._photo_issues)

    def photo_issue_counts(self) -> tuple[int, int]:
        """(降级照片数 X, 缺失照片数 Y)——按照片 hash 去重(PD-4 文案)。"""
        deg = {i["hash"] for i in self._photo_issues
               if i["kind"] == "degraded"}
        mis = {i["hash"] for i in self._photo_issues if i["kind"] == "missing"}
        return len(deg), len(mis)

    def draw(self, p: QPainter, index: int, k: float):
        pg = Pg(p, k, self.pal, scaled=self._scaled,
                report=self._note_issue, page=index + 1,
                drawn=self.drawn_chars)
        i = index + 1
        off = self.new_pages
        if i == 1:
            self._cover(pg)
        elif i == 2:
            self._overview(pg)
        elif i == 3:
            self._rhythm(pg)
        elif i == 4:
            self._map(pg)
        elif i <= 4 + off:
            self._new_species(pg, i - 5)
        elif i <= 4 + off + self.sp_pages:
            self._species(pg, i - 5 - off)
        else:
            self._grid(pg)
        self._footer(pg, i)

    # ---------- 通用 ----------
    def _footer(self, pg: Pg, no: int):
        pg.text(pg.r(MARGIN, PAGE_H - MARGIN + 4, 80, 4),
                f"BirdTrace · {self.year}", 2.6, pg.pal.ink3,
                tracking=0.08)
        pg.text(pg.r(PAGE_W - MARGIN - 20, PAGE_H - MARGIN + 4, 20, 4),
                str(no), 2.6, pg.pal.ink3, align=Qt.AlignRight |
                Qt.AlignVCenter)

    def _head(self, pg: Pg, eyebrow: str, title: str, sub: str = ""):
        pg.text(pg.r(MARGIN, MARGIN, CONTENT_W, 5), eyebrow, 2.6,
                pg.pal.accent, bold=True, tracking=0.22)
        pg.text(pg.r(MARGIN, MARGIN + 7, CONTENT_W, 12), title, 9,
                pg.pal.ink, bold=True, serif=True)
        if sub:
            pg.text(pg.r(MARGIN, MARGIN + 21, CONTENT_W, 5), sub, 3.1,
                    pg.pal.ink2, tracking=0.14)

    # ---------- 1 封面 ----------
    def _cover(self, pg: Pg):
        best = self.rep.get("best18") or []
        hero = best[0] if best else None
        pal = pg.pal
        pm = self.photo(hero["hash"], hero["path"], 1700) if hero else None
        if self.cover == "split":
            pg.fill(pg.r(0, 0, PAGE_W, PAGE_H), pal.bg)
            box = pg.r(0, 0, PAGE_W, PAGE_H * 0.69)
            pg.photo(pm, box, pos=(0.5, 0.4))
            pg.text(pg.r(MARGIN, MARGIN, 60, 4), "BirdTrace", 3.2,
                    "#FFFFFF", serif=True, tracking=0.06)
            pg.text(pg.r(MARGIN + 22, MARGIN, 60, 4), "ANNUAL YEARBOOK",
                    2.2, "#FFFFFF", tracking=0.2)
            y = PAGE_H * 0.69 + 12
            pg.text(pg.r(MARGIN, y, CONTENT_W, 34), self.year, 33,
                    pal.ink, serif=True)
            pg.text(pg.r(MARGIN, y + 34, CONTENT_W, 8),
                    t("年度摄影年鉴", "Annual Photobook"), 6.2, pal.ink,
                    bold=True, tracking=0.28)
            pg.text(pg.r(MARGIN, y + 46, CONTENT_W, 4), "ANNUAL PHOTOBOOK",
                    2.2, pal.ink3, tracking=0.28)
            self._cover_stats(pg, y + 58, pal.ink, pal.ink2)
            return
        # 满版: 深色压暗 + 白字(照片提供色彩, 不做滤镜)
        pg.photo(pm, pg.r(0, 0, PAGE_W, PAGE_H), pos=(0.5, 0.42))
        # 压暗层走 PD-1 scrim: 先成带透明通道的图像再贴图(色标不变)
        pg.scrim(pg.r(0, 0, PAGE_W, PAGE_H),
                 ((0.0, QColor(8, 10, 10, 150)),
                  (0.26, QColor(8, 10, 10, 30)),
                  (0.44, QColor(8, 10, 10, 0)),
                  (0.74, QColor(8, 10, 10, 140)),
                  (1.0, QColor(8, 10, 10, 225))))
        pg.text(pg.r(MARGIN, MARGIN, 40, 4), "BirdTrace", 3.4, "#FFFFFF",
                serif=True, tracking=0.06)
        pg.line(MARGIN + 26, MARGIN + 2.2, PAGE_W - MARGIN - 60,
                MARGIN + 2.2, "#FFFFFF", 0.2)
        pg.text(pg.r(PAGE_W - MARGIN - 62, MARGIN, 62, 4),
                t("年度摄影年鉴 · ANNUAL YEARBOOK",
                  "ANNUAL YEARBOOK"), 2.4, "#FFFFFF",
                align=Qt.AlignRight | Qt.AlignVCenter, tracking=0.16)
        y = PAGE_H - MARGIN - 72
        pg.text(pg.r(MARGIN - 1, y, CONTENT_W, 40), self.year, 34,
                "#FFFFFF", serif=True)
        pg.text(pg.r(MARGIN, y + 40, CONTENT_W, 9),
                t("年度摄影年鉴", "Annual Photobook"), 6.6, "#FFFFFF",
                bold=True, tracking=0.3)
        pg.text(pg.r(MARGIN, y + 51, CONTENT_W, 4), "ANNUAL PHOTOBOOK",
                2.2, "#E8ECEF", tracking=0.3)
        self._cover_stats(pg, y + 62, "#FFFFFF", "#D8DEE3")
        if self.creator:
            pg.text(pg.r(PAGE_W - MARGIN - 80, y + 65, 80, 4),
                    t(f"摄影 · {self.creator}", f"Photography · {self.creator}"),
                    2.3, "#C9D0D6", align=Qt.AlignRight | Qt.AlignVCenter,
                    tracking=0.08)

    def _cover_stats(self, pg: Pg, y: float, ink: str, ink2: str):
        rep = self.rep
        items = [(rep.get("photos", 0), t("作品", "Photos")),
                 (rep.get("total_species", 0), t("鸟种", "Species")),
                 (len(self.geo.get("spots") or []), t("鸟点", "Spots"))]
        x = MARGIN
        for val, label in items:
            pg.text(pg.r(x, y, 16, 7), str(val), 5.2, ink, serif=True)
            pg.text(pg.r(x + 13, y + 1.4, 18, 5), label, 2.5, ink2,
                    tracking=0.1)
            x += 26

    # ---------- 2 年度回顾 ----------
    def _overview(self, pg: Pg):
        pal = pg.pal
        pg.fill(pg.r(0, 0, PAGE_W, PAGE_H), pal.bg)
        self._head(pg, f"{self.year} YEAR IN REVIEW",
                   t("年度回顾", "A Year in Review"),
                   t("一年的野外记录", "A year in the field"))
        rep = self.rep
        monthly = rep.get("monthly") or [0] * 12
        nums = [(rep.get("photos", 0), t("年度作品", "Photos")),
                (rep.get("new", 0), t("年度新种", "New species")),
                (len(self.geo.get("spots") or []), t("鸟点", "Spots")),
                (sum(1 for v in monthly if v), t("活跃月份", "Active months"))]
        y = MARGIN + 32
        for idx, (val, label) in enumerate(nums):
            x = MARGIN + idx * (COL * 3 + GUTTER)
            pg.text(pg.r(x, y, COL * 3, 16), str(val), 12, pal.ink,
                    serif=True)
            pg.text(pg.r(x, y + 16, COL * 3, 4), label, 2.6, pal.ink2,
                    tracking=0.1)
            pg.line(x, y + 23, x + 7, y + 23, pal.accent, 0.5)
        # 月度双图: 作品分布 + 鸟种发现趋势(规范 §3.2)
        y = MARGIN + 66
        half = (CONTENT_W - 10) / 2
        for ci, (vals, cap) in enumerate(((monthly, t(
                "月度作品分布 · PHOTOS BY MONTH", "PHOTOS BY MONTH")),
                (rep.get("monthly_species") or [0] * 12, t(
                 "月度鸟种发现 · SPECIES BY MONTH", "SPECIES BY MONTH")))):
            x0 = MARGIN + ci * (half + 10)
            pg.text(pg.r(x0, y, half, 4), cap, 2.4, pal.ink3,
                    tracking=0.14)
            pg.line(x0, y + 6, x0 + half, y + 6, pal.line, 0.2)
            ch, base = 32.0, y + 44
            mx = max(vals) or 1
            slot = half / 12
            for i, v in enumerate(vals):
                cx = x0 + slot * i + slot / 2
                bh = (ch - 4) * v / mx if v else 0.6
                bw = min(4.6, slot * 0.52)
                pg.fill(pg.r(cx - bw / 2, base - bh, bw, bh),
                        pal.accent if v else pal.line, 0.4)
                pg.text(pg.r(cx - slot / 2, base + 1.4, slot, 3.2),
                        str(i + 1), 1.9, pal.ink3, align=Qt.AlignCenter)
                if v:
                    pg.text(pg.r(cx - slot / 2, base - bh - 4.2, slot, 3.2),
                            str(v), 1.9, pal.ink2, align=Qt.AlignCenter)
        y = y + 50
        # 年度之最 + 关键词
        pg.line(MARGIN, y, PAGE_W - MARGIN, y, pal.line, 0.2)
        y += 6
        pg.text(pg.r(MARGIN, y, COL * 5, 4),
                t("年度之最 · HIGHLIGHTS", "HIGHLIGHTS"), 2.4, pal.ink3,
                tracking=0.16)
        top = self._top_species()
        busy = self._busy_line()
        rows = []
        if top:
            rows.append((top[0], t(f"拍摄最多 · {top[1]} 张",
                                   f"Most shot · {top[1]} photos")))
        if busy:
            rows.append(busy)
        if rep.get("days"):
            rows.append((t(f"{rep['days']} 天", f"{rep['days']} days"),
                         t("有记录的拍摄日", "Days with records")))
        yy = y + 7
        for main, sub in rows:
            pg.text(pg.r(MARGIN, yy, COL * 6, 6), main, 4.2, pal.ink,
                    serif=True)
            pg.text(pg.r(MARGIN + COL * 6, yy + 1.2, COL * 6, 4), sub, 2.5,
                    pal.ink2)
            yy += 8
        # 通栏代表作(有则画, 没有就留白——不虚构)
        best = (rep.get("best18") or [])
        if best:
            r = best[min(1, len(best) - 1)]
            by = yy + 6                      # 紧跟年度之最, 通栏收尾
            bh = min(88.0, PAGE_H - MARGIN - by)
            pm = self.photo(r["hash"], r["path"], 1400)
            pg.photo(pm, pg.r(MARGIN, by, CONTENT_W, bh), 0.8,
                     pos=(0.5, 0.45))
            cap = f"{r['name']} · {(r.get('taken_at') or '')[:10]}"
            pg.text(pg.r(MARGIN + 3, by + bh - 8, CONTENT_W - 6, 5),
                    cap, 2.4, "#FFFFFF")

    def _top_species(self):
        if self.species:
            s = max(self.species, key=lambda x: x["n"])
            return s["cn"], s["n"]
        return None

    def _busy_line(self) -> tuple[str, str] | None:
        """「年度之最」的最忙一行: 真最忙一天优先(db.busiest_day),
        拿不到再退回最忙月并如实标「最忙一月」——不再把月当「天」。
        返回 (主值, 说明) 或 None。"""
        bd = self.busiest if isinstance(self.busiest, dict) else {}
        d = str(bd.get("date") or "")
        n = bd.get("n") or 0
        if len(d) >= 10 and n:
            return d[5:10], t(f"最忙一天 · {n} 张",
                              f"Biggest day · {n} photos")
        monthly = self.rep.get("monthly") or [0] * 12
        if any(monthly):
            i = max(range(12), key=lambda x: monthly[x])
            return (t(f"{i + 1} 月", _MONTHS_EN[i]),
                    t(f"最忙一月 · {monthly[i]} 张",
                      f"Biggest month · {monthly[i]} photos"))
        return None

    # ---------- 3 年度节奏 ----------
    def _norm_months(self, month_stats) -> list[dict]:
        """归一成恒 12 条(1~12月, 一月不丢): year_month_stats 为主,
        缺的字段从 timeline / new_species 兜底(旧库降级), 再缺按空月画。"""
        by: dict[str, dict] = {}
        for r in (month_stats or []):
            try:
                ym = str(r.get("ym") or "")
            except AttributeError:
                continue
            if len(ym) >= 7:
                by.setdefault(ym[5:7], r)
        tl = {str(m.get("ym")): m for m in (self.timeline or [])}
        rows = []
        for i in range(1, 13):
            ym = f"{self.year}-{i:02d}"
            r = by.get(f"{i:02d}") or {}
            photos = r.get("photos")
            if photos is None:
                photos = (tl.get(ym) or {}).get("n", 0)
            new_codes = r.get("new")
            if new_codes is None:
                new_codes = [s.get("code") for s in self.new_species
                             if (s.get("first") or "")[:7] == ym]
            best = r.get("best")
            if not best:
                best = [{"hash": it.get("hash"), "path": it.get("path")}
                        for it in (tl.get(ym) or {}).get("items") or []
                        if it.get("hash") or it.get("path")]
            rows.append({"ym": ym, "photos": int(photos or 0),
                         "species": r.get("species"),
                         "new": [c for c in (new_codes or []) if c],
                         "best": list(best or [])[:3]})
        return rows

    def _code_name(self, code: str) -> str:
        s = self._sp_by_code.get(code)
        if not s:
            return code
        en = s.get("en")
        if en is not None:
            return sname(s.get("cn"), en)
        return s.get("cn") or code

    def rhythm_row_rects(self) -> list[QRectF]:
        """年度节奏 12 行的行矩形(mm 逻辑坐标) —— 绘制与验证共用。"""
        top = MARGIN + 32
        bottom = PAGE_H - MARGIN - 8
        h = (bottom - top) / 12.0
        return [QRectF(MARGIN, top + i * h, CONTENT_W, h) for i in range(12)]

    def _rhythm(self, pg: Pg):
        pal = pg.pal
        pg.fill(pg.r(0, 0, PAGE_W, PAGE_H), pal.bg)
        self._head(pg, "MONTH BY MONTH",
                   t(f"年度节奏 · {self.year}",
                     f"The Year, Month by Month · {self.year}"),
                   t("十二个月，一月一行",
                     "Twelve months, one row each"))
        rects = self.rhythm_row_rects()
        tw, th, tgap = 19.0, 12.4, 2.0
        thumbs_w = 3 * tw + 2 * tgap
        for i, (rect, m) in enumerate(zip(rects, self.month_rows)):
            y, h = rect.top(), rect.height()
            dim = m["photos"] <= 0
            ink = pal.ink3 if dim else pal.ink
            # 月份标签
            pg.text(pg.r(MARGIN, y + h / 2 - 3.4, 16, 7),
                    t(f"{i + 1} 月", _MONTHS_EN[i]), 4.6, ink, serif=True)
            if dim:
                pg.text(pg.r(MARGIN + 20, y + h / 2 - 2.2, 70, 4.4),
                        t("— 无拍摄", "— no photos"), 2.8, pal.ink3)
            else:
                # 统计行: N 张 · N 种 · 新增 N 种
                parts = [t(f"{m['photos']} 张", f"{m['photos']} photos")]
                if m["species"] is not None:
                    parts.append(t(f"{m['species']} 种",
                                   f"{m['species']} species"))
                if m["new"]:
                    parts.append(t(f"新增 {len(m['new'])} 种",
                                   f"+{len(m['new'])} new"))
                tx = MARGIN + 20
                zone_w = CONTENT_W - 20 - thumbs_w - 6
                pg.text(pg.r(tx, y + 3.2, zone_w, 4.2),
                        " · ".join(parts), 2.9, pal.ink2)
                # 当月新种名单: 逗号连接, 一行放不下以「… +N」收尾
                if m["new"]:
                    sep = t("、", ", ")
                    names = [self._code_name(c) for c in m["new"]]
                    hidden = 0
                    line = sep.join(names)
                    while hidden < len(names) - 1 and \
                            pg.advance(line, 2.3) > zone_w:
                        hidden += 1
                        line = (sep.join(names[:-hidden])
                                + t(f" … +{hidden}", f" … +{hidden}"))
                    if pg.advance(line, 2.3) > zone_w:
                        line = pg.elided(line, zone_w, 2.3)
                    pg.text(pg.r(tx, y + 9.4, zone_w, 3.8), line, 2.3,
                            pal.accent)
                # 当月最佳 3 张(右对齐)
                best = [b for b in (m["best"] or [])
                        if b.get("hash") or b.get("path")]
                bx = PAGE_W - MARGIN - thumbs_w
                for j, b in enumerate(best[:3]):
                    pm = self.photo(b.get("hash"), b.get("path"),
                                    int(tw * 8))
                    pg.photo(pm, pg.r(bx + j * (tw + tgap), y + 3.0,
                                      tw, th), 0.4)
            if i < 11:
                pg.line(MARGIN, rect.bottom(), PAGE_W - MARGIN,
                        rect.bottom(), pal.line, 0.2)

    # ---------- 4 年度足迹 ----------
    def _prov_value(self, p: dict) -> int:
        """省份排行/填色/标注的数值: 鸟种数(缺该字段时退回照片数)。"""
        v = p.get("species")
        if v is None:
            v = p.get("n") or 0
        return int(v)

    # 排行区几何(必须与 _map 里的绘制值保持一致)
    _RANK_ROW_H = 8.6
    _RANK_TOP = MARGIN + 32 + MAP_H + 4.5 + 7.5
    _RANK_STATS_Y = PAGE_H - MARGIN - 22

    def _other_plan(self, hidden: list[dict]) -> tuple[list[list[dict]], int]:
        """「其他 N 个省级地区」行的折行方案(≤2 行; 还装不下的省只计作
        +N)。用字宽模型(_est_w, 略放 6% 余量)计算, 绘制与验证同源,
        离线可复算。返回 (每行的省份列表, 未点名数)。"""
        label = t(f"其他 {len(hidden)} 个省级地区：",
                  f"Other {len(hidden)} provinces: ")
        label_w = _est_w(label, 2.4) * 1.06
        sep_w = _est_w(t(" · ", " · "), 2.4) * 1.06
        lines: list[list[dict]] = [[]]
        for p in hidden:
            nm = _rid_short(p.get("rid"), p.get("name")) or ""
            s_w = _est_w(t(f"{nm} {self._prov_value(p)} 种",
                           f"{nm} {self._prov_value(p)}"), 2.4) * 1.06
            li = len(lines) - 1
            cur = lines[li]
            used = sum(_est_w(t(f"{_rid_short(q.get('rid'), q.get('name')) or ''} "
                                f"{self._prov_value(q)} 种",
                                f"{_rid_short(q.get('rid'), q.get('name')) or ''} "
                                f"{self._prov_value(q)}"), 2.4) * 1.06
                       for q in cur) + sep_w * max(0, len(cur) - 1)
            limit = CONTENT_W - label_w if li == 0 else CONTENT_W
            if cur and used + sep_w + s_w > limit:
                if len(lines) < 2:
                    lines.append([p])
                else:
                    break                      # 装不下 → 计入 +N
            else:
                lines[li].append(p)
        hid = len(hidden) - sum(len(x) for x in lines)
        return lines, hid

    def rank_other_plan(self) -> tuple[int, list[list[dict]], int]:
        """足迹页「排行 + 其他行」容量方案(2026-12-15 验收 Y6): 每个有
        数据的省 = 地图标签 / 排行 / 其他行, 至少出现一处。
        返回 (排行显示省份数, 其他行折行, 其他行未点名数)。
        绘制与验证共用同一份计算, 离线可复算。"""
        provs = sorted(self.geo.get("provinces") or [],
                       key=lambda p: (-self._prov_value(p),
                                      -int(p.get("n") or 0)))

        def cap(reserve: float) -> int:
            return max(0, int((self._RANK_STATS_Y - 3 - self._RANK_TOP
                               - reserve) / self._RANK_ROW_H)) * 2

        fit = cap(0.0)
        lines: list[list[dict]] = []
        hid = 0
        if fit < len(provs):
            for reserve in (5.8, 11.2):        # 其他行 1 行 / 2 行的预留
                fit = cap(reserve)
                lines, hid = self._other_plan(provs[fit:])
                if not hid and len(lines) <= 2:
                    break
        return fit, lines, hid

    def _map_geom(self) -> tuple[QRectF, float, float, float]:
        """地图框与投影参数(mm): 框 / 原点x / 原点y / 比例。绘制、
        标注方案与验证共用同一份几何, 不会各画各的。"""
        box = QRectF(MARGIN, MARGIN + 32, CONTENT_W, MAP_H)
        mw, mh = map_box()
        scale = min(box.width() / mw, box.height() / mh) * MAP_FILL
        ox = box.x() + (box.width() - mw * scale) / 2
        oy = box.y() + (box.height() - mh * scale) / 2
        return box, ox, oy, scale

    def map_labels(self) -> list[dict]:
        """足迹页省份标注方案 —— 每个有数据的省份**至多**一条(放不下就
        隐藏, 宁缺毋叠):
        · kind="label" 多边形外接框装得下「标签 + 1.5mm 内边距」才画省内
          (小省名单一律不走这条路);
        · kind="pill" 其余用引线气泡 —— 先试该省固定方向(_PILL_DIR,
          没有的省默认向右), 再试其余 7 个方向, 取第一个与已放置标签
          不重叠、且收在地图框内的位置, 全都不行则不画。
        mm 坐标, 绘制与验证共用。"""
        if self._map_labels is not None:
            return self._map_labels
        out: list[dict] = []
        provs = self.geo.get("provinces") or []
        if provs:
            rid_name = region_province_name()
            paths = dict(province_paths())
            box, ox, oy, scale = self._map_geom()
            inner = box.adjusted(2.0, 2.0, -2.0, -2.0)
            placed: list[QRectF] = []

            def free(rect: QRectF) -> bool:
                if not inner.contains(rect):
                    return False
                for q in placed:
                    if rect.adjusted(-0.8, -0.8, 0.8, 0.8).intersects(q):
                        return False
                return True

            for p in provs:
                gname = rid_name.get(p.get("rid"))
                path = paths.get(gname)
                if path is None:
                    continue        # 几何里没有的省: 只进排行列表
                bb = path.boundingRect()
                x0 = ox + bb.left() * scale
                x1 = ox + bb.right() * scale
                y0 = oy + bb.top() * scale
                y1 = oy + bb.bottom() * scale
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                short = _rid_short(p.get("rid"), p.get("name")) \
                    or _prov_short(gname)
                text = t(f"{short} {self._prov_value(p)} 种",
                         f"{short} {self._prov_value(p)}")
                w = _est_w(text, 2.6) + 5.5
                # 省内标签: 外接框装得下「标签 + 1.5mm 内边距」才画
                lab_rect = QRectF(cx - w / 2, cy - 2.9, w, 5.8)
                if gname not in _TINY_PROVS \
                        and (x1 - x0) >= lab_rect.width() + 3.0 \
                        and (y1 - y0) >= lab_rect.height() + 3.0 \
                        and free(lab_rect):
                    out.append({"kind": "label", "name": gname,
                                "rid": p.get("rid"), "text": text,
                                "anchor": QPointF(cx, cy), "dir": (0, 0),
                                "rect": lab_rect})
                    placed.append(lab_rect)
                    continue
                # 引线气泡: 首选方向 → 其余 7 个方向, 都不行则隐藏
                first = _PILL_DIR.get(gname, (1, 0))
                dirs = [first] + [d for d in _ALL_DIRS if d != first]
                done = False
                for d in dirs:
                    ax = cx + d[0] * 11.0
                    ay = cy + d[1] * 11.0
                    h = 6.2
                    rx = ax if d[0] > 0 else (ax - w if d[0] < 0
                                              else ax - w / 2)
                    ry = ay if d[1] > 0 else (ay - h if d[1] < 0
                                              else ay - h / 2)
                    rect = QRectF(rx, ry, w, h)
                    rect.moveLeft(max(inner.left(),
                                      min(rect.left(),
                                          inner.right() - rect.width())))
                    rect.moveTop(max(inner.top(),
                                     min(rect.top(),
                                         inner.bottom() - rect.height())))
                    if free(rect):
                        out.append({"kind": "pill", "name": gname,
                                    "rid": p.get("rid"), "text": text,
                                    "anchor": QPointF(cx, cy), "dir": d,
                                    "rect": rect})
                        placed.append(rect)
                        done = True
                        break
                # done=False → 该省不画标注(位置都叠/出框)
        self._map_labels = out
        return out

    def _map(self, pg: Pg):
        pal = pg.pal
        pg.fill(pg.r(0, 0, PAGE_W, PAGE_H), pal.bg)
        self._head(pg, "FOOTPRINTS", t("年度足迹", "Where I Went Birding"),
                   t("省份与鸟点分布", "Provinces & hotspots"))
        box, ox, oy, scale = self._map_geom()
        pg.fill(pg.r(box.left(), box.top(), box.width(), box.height()),
                pal.map_bg, 1.0)
        provs = self.geo.get("provinces") or []
        spots = self.geo.get("spots") or []
        rid_name = region_province_name()
        hi: dict[str, int] = {}
        for p in provs:
            g = rid_name.get(p.get("rid"))
            if g:
                hi[g] = self._prov_value(p)
        max_v = max(hi.values()) if hi else 1
        # P1-3(=A-6, WS-12 同规则): 没有任何能落到中国省界的省市数据时
        # (provinces 为空, 或只有国家级等无省映射的 region), 不画省轮廓
        # ——否则无数据省一律填 pal.card, 浅色主题下就是一张白色中国
        # 轮廓(像地图没加载出来); 改为说明文字, 鸟点与排行仍照常绘制。
        has_prov = bool(hi)
        if not has_prov:
            pg.text(pg.r(box.left(), box.top() + MAP_H / 2 - 5,
                         box.width(), 10),
                    t("照片没有省市信息", "No province info in photos"),
                    3.2, pal.ink2, align=Qt.AlignCenter)
        pg.p.save()
        pg.p.setRenderHint(QPainter.Antialiasing)
        # 坐标系整体搬到地图单位: 平移/缩放都要按设备像素(mm→px 乘 k)。
        # 旧版把 mm 数值直接当像素平移, 整张地图缩在页面左上角
        # (预览/PDF 全都中招, 2026-12-14 重做时修掉)。
        pg.p.translate(pg.mm(ox), pg.mm(oy))
        sc = scale * pg.k
        pg.p.scale(sc, sc)
        pen_units = 0.3 / scale             # 变换后 ≈0.3mm 的省界细线
        if has_prov:
            for name, path in province_paths():
                if name in hi:
                    # 填色强度按鸟种数(2026-12-14: 以前只分「有/无」两档)
                    frac = (hi[name] / max_v) ** 0.7 if max_v else 0.0
                    fill = _mix(pal.hi, pal.accent, 0.12 + 0.88 * frac)
                else:
                    fill = QColor(pal.card)
                pg.p.setBrush(fill)
                pg.p.setPen(QPen(QColor("#C9D4DC" if pal is LIGHT
                                        else "#2E3C48"), pen_units))
                pg.p.drawPath(path)
        # 鸟点(有坐标才画; 点径按照片数, 白描边) —— 半径 mm→地图单位。
        # 最大 2.2mm + 0.8 透明填充(2026-12-15 验收: 旧 3.5mm 实心点把
        # 北京/天津整省盖住); 标签在 restore 之后画, 永远压不到点。
        ns = [int(s.get("n") or 0) for s in spots]
        max_n = max(ns) if ns and max(ns) else 1
        for s in spots:
            x, y = proj_geo(s["lon"], s["lat"])
            frac = max(0, int(s.get("n") or 0)) / max_n
            r_mm = 1.1 + 1.1 * math.sqrt(frac)
            dot = QColor(pal.accent)
            dot.setAlphaF(0.8)
            pg.p.setPen(QPen(QColor("#FFFFFF"), 0.25 / scale))
            pg.p.setBrush(dot)
            pg.p.drawEllipse(QPointF(x, y), r_mm / scale, r_mm / scale)
        pg.p.restore()      # ← 回页面毫米坐标。标签/引线绝不能再吃一遍
        pg.p.setRenderHint(QPainter.Antialiasing)   # 地图变换(2026-12-15)
        # 省份标注/引线气泡(方案与验证共用 map_labels(); 页面毫米坐标)
        for lab in self.map_labels():
            rect = lab["rect"]
            if lab["kind"] == "pill":
                a = lab["anchor"]
                ex = min(max(a.x(), rect.left()), rect.right())
                ey = min(max(a.y(), rect.top()), rect.bottom())
                pg.line(a.x(), a.y(), ex, ey, pal.accent, 0.25)
            pg.p.setPen(QPen(QColor(pal.line), max(1.0, pg.mm(0.25))))
            pg.p.setBrush(QColor(pal.card))
            rad = 3.1 if lab["kind"] == "pill" else 1.0
            pg.p.drawRoundedRect(
                pg.r(rect.left(), rect.top(), rect.width(), rect.height()),
                pg.mm(rad), pg.mm(rad))
            pg.text(pg.r(rect.left(), rect.top(), rect.width(),
                         rect.height()), lab["text"], 2.6, pal.ink,
                    align=Qt.AlignCenter)
        # 图例行: 左=省份填色(鸟种数 少→多), 右=鸟点点径
        ly = box.bottom() + 4.5
        lx = MARGIN
        if has_prov:
            pg.text(pg.r(lx, ly, 34, 3.6),
                    t("省份填色 · 鸟种数", "Province fill · species"),
                    2.4, pal.ink3)
            lx += 35.5
            pg.text(pg.r(lx, ly + 0.4, 5, 3.4), t("少", "Few"), 2.2,
                    pal.ink3)
            lx += 5.5
            bar_w = 22.0
            lg = QLinearGradient(pg.mm(lx), 0, pg.mm(lx + bar_w), 0)
            lg.setColorAt(0.0, _mix(pal.hi, pal.accent, 0.12))
            lg.setColorAt(1.0, QColor(pal.accent))
            pg.fill(pg.r(lx, ly + 0.9, bar_w, 2.2), lg)
            pg.text(pg.r(lx + bar_w + 1.0, ly + 0.4, 6, 3.4),
                    t("多", "Many"), 2.2, pal.ink3)
        if spots:
            pg.text(pg.r(PAGE_W - MARGIN - 64, ly, 64, 3.6),
                    t("● 鸟点 · 大小 = 拍摄张数",
                      "● Hotspots · size = photo count"), 2.4, pal.ink2,
                    align=Qt.AlignRight | Qt.AlignVCenter)
        # 双栏排行: 「安徽  86 种 · 1,240 张」+ 比例条(放得下多少画多少),
        # 容量与「其他」行由 rank_other_plan() 统一计算(Y6: 排行没列到的
        # 省在下方「其他 N 个省级地区」行点名, 不许哪儿都不出现)
        rank_top = ly + 7.5
        stats_y = PAGE_H - MARGIN - 22
        row_h = 8.6
        if provs:
            rows = sorted(provs, key=lambda p: (-self._prov_value(p),
                                                -int(p.get("n") or 0)))
            fit, other_lines, hid = self.rank_other_plan()
            shown = rows[:fit]
            col_w = (CONTENT_W - 8) / 2
            max_shown = max((self._prov_value(p) for p in shown), default=1)\
                or 1
            half = (len(shown) + 1) // 2
            items = []
            for p in shown:
                gname = rid_name.get(p.get("rid"))
                nm = _rid_short(p.get("rid"), p.get("name")) \
                    or (gname or "")
                items.append((p, nm))
            # 名字列自适应(2026-12-15 验收: 英文省名不再一律截成 "…"):
            # 取本页最长名字的实测宽, 上限 30mm; 超过 30mm 才真省略
            name_w = min(30.0, max((pg.advance(nm, 3.0)
                                    for _p, nm in items), default=12.0)
                         + 1.0)
            for j, (p, nm) in enumerate(items):
                ci, ri = (0, j) if j < half else (1, j - half)
                x = MARGIN + ci * (col_w + 8)
                y = rank_top + ri * row_h
                v = self._prov_value(p)
                n = int(p.get("n") or 0)
                pg.text(pg.r(x, y + 0.6, name_w, 4.6),
                        pg.elided(nm, name_w, 3.0), 3.0, pal.ink)
                track_x = x + name_w + 1.5
                track_w = max(6.0, col_w - name_w - 1.5 - 40)
                pg.fill(pg.r(track_x, y + 2.4, track_w, 2.6), pal.line,
                        1.3)
                frac = v / max_shown
                if frac > 0:
                    pg.fill(pg.r(track_x, y + 2.4,
                                 max(1.5, track_w * frac), 2.6),
                            pal.accent, 1.3)
                pg.text(pg.r(x + col_w - 40, y + 1.0, 40, 4.4),
                        t(f"{v} 种 · {n:,} 张",
                          f"{v} species · {n:,} photos"), 2.4, pal.ink2,
                        align=Qt.AlignRight | Qt.AlignVCenter)
            # 「其他 N 个省级地区」行(Y6): 排行没列到的省在这里点名
            if other_lines:
                label = t(f"其他 {len(rows) - fit} 个省级地区：",
                          f"Other {len(rows) - fit} provinces: ")
                y_other = rank_top + max(1, math.ceil(min(fit, len(rows))
                                                     / 2)) * row_h + 1.0
                pg.text(pg.r(MARGIN, y_other, CONTENT_W, 4), label, 2.4,
                        pal.ink3)
                off = MARGIN + pg.advance(label, 2.4)
                for li, line in enumerate(other_lines):
                    txt = t(" · ", " · ").join(
                        t(f"{_rid_short(p.get('rid'), p.get('name')) or ''}"
                          f" {self._prov_value(p)} 种",
                          f"{_rid_short(p.get('rid'), p.get('name')) or ''}"
                          f" {self._prov_value(p)}") for p in line)
                    if hid and li == len(other_lines) - 1:
                        txt += t(f" … +{hid}", f" … +{hid}")
                    pg.text(pg.r(MARGIN if li else off,
                                 y_other + li * 5.2, CONTENT_W, 4),
                            txt, 2.4, pal.ink2)
        elif not spots:
            pg.text(pg.r(MARGIN, rank_top + 4, CONTENT_W, 10),
                    t("这一年还没有带地区/坐标的记录——导入带 GPS 的照片后"
                      "这里会显示省份分布。",
                      "No geo-tagged records this year — import photos with "
                      "GPS to see provinces here."), 2.8, pal.ink2)
        # 统计行: 鸟点 / 省级地区 / 拍摄天数 / 最多产的鸟点
        pg.line(MARGIN, stats_y - 4, PAGE_W - MARGIN, stats_y - 4,
                pal.line, 0.2)
        y = stats_y
        n_prov = len(hi)
        top_spot = spots[0] if spots else None    # year_geo 已按张数降序
        stats = [(len(spots), t("鸟点", "Hotspots")),
                 (n_prov, t("省级地区", "Provinces")),
                 (self.rep.get("days", 0), t("拍摄天数", "Days out"))]
        for idx, (val, label) in enumerate(stats):
            x = MARGIN + idx * (COL * 3 + GUTTER)
            pg.text(pg.r(x, y, COL * 3, 10), str(val), 8.5, pal.ink,
                    serif=True)
            pg.text(pg.r(x, y + 10.5, COL * 3, 4), label, 2.5, pal.ink2,
                    tracking=0.1)
        x4 = MARGIN + 3 * (COL * 3 + GUTTER)
        w4 = PAGE_W - MARGIN - x4
        if top_spot:
            nm = str(top_spot.get("name") or "")
            pg.text(pg.r(x4, y + 2.2, w4, 7), pg.elided(nm, w4 - 2, 4.2),
                    4.2, pal.ink, serif=True)
            pg.text(pg.r(x4, y + 10.5, w4, 4),
                    t(f"最多产的鸟点 · {int(top_spot.get('n') or 0)} 张",
                      f"Top hotspot · {int(top_spot.get('n') or 0)} photos"),
                    2.3, pal.ink2, tracking=0.02)
        else:
            pg.text(pg.r(x4, y, w4, 10), "—", 8.5, pal.ink3, serif=True)
            pg.text(pg.r(x4, y + 10.5, w4, 4), t("最多产的鸟点",
                                                 "Top hotspot"), 2.5,
                    pal.ink3, tracking=0.1)
        pg.text(pg.r(MARGIN, PAGE_H - MARGIN - 6.5, CONTENT_W, 3.6),
                t("无坐标的照片不显示在地图上。",
                  "Photos without coordinates are not shown on the map."),
                2.2, pal.ink3)

    # ---------- 5.. 今年新种(纯文字清单) ----------
    def _new_groups(self) -> list[tuple[int, list[dict]]]:
        """新种按首录月分组(月内按日期, new_species 本就升序)。"""
        g: dict[int, list[dict]] = {}
        for s in self.new_species:
            m = 0
            try:
                m = int((s.get("first") or "")[5:7])
            except ValueError:
                m = 0
            if not 1 <= m <= 12:
                m = 0
            g.setdefault(m, []).append(s)
        return sorted(g.items())

    def _ns_text(self, s: dict) -> str:
        """条目全文(分栏宽度决策用的估算输入)。"""
        f = s.get("first") or ""
        d = f[5:10] if len(f) >= 10 else f
        en = s.get("en")
        nm = sname(s.get("cn"), en) if en is not None \
            else (s.get("cn") or "")
        reg = s.get("first_region_short") or ""
        return " ".join(x for x in (nm, d, reg) if x)

    def _new_cols(self) -> int:
        """4 栏起步; 估出的最宽条目装不下就降 3 栏、再不行 2 栏
        (全名单一条不截断优先于栏数)。真装不下时绘制期仍会省略兜底。"""
        if not self.new_species:
            return 3
        widest = max(_est_w(self._ns_text(s), 2.6)
                     for s in self.new_species)
        for cols in (4, 3, 2):
            col_w = (CONTENT_W - (cols - 1) * NS_COL_GAP) / cols
            if widest <= col_w - 2.0:
                return cols
        return 2

    def _plan_new(self) -> list[list[list[tuple]]]:
        """文字清单的分页/分栏方案: 页 → 栏 → 块("h", 月, 数)/("e", 种)。
        组头不许孤行(后头至少跟一条); 组跨栏/跨页时重复组头。"""
        groups = self._new_groups()
        if not groups:
            return []
        cols = self._new_cols()
        cap0 = PAGE_H - MARGIN - (MARGIN + 30) - 6     # 首页有大标题
        cap1 = PAGE_H - MARGIN - (MARGIN + 14) - 6     # 续页只有细头
        pages: list[list[list[tuple]]] = [[[]]]
        pi, ci, y = 0, 0, 0.0
        cap = cap0

        def next_col() -> bool:
            nonlocal ci, y
            if ci < cols - 1:
                ci += 1
                pages[pi].append([])
                y = 0.0
                return True
            return False

        def next_page():
            nonlocal pi, ci, y, cap
            pi += 1
            pages.append([[]])
            ci, y = 0, 0.0
            cap = cap1

        for m, items in groups:
            pending_hdr = True
            i = 0
            while i < len(items):
                if pending_hdr and y + NS_HDR_H + NS_ENT_H > cap:
                    if not next_col():
                        next_page()
                if pending_hdr:
                    pages[pi][ci].append(("h", m, len(items)))
                    y += NS_HDR_H
                    pending_hdr = False
                while i < len(items) and y + NS_ENT_H <= cap:
                    pages[pi][ci].append(("e", items[i]))
                    y += NS_ENT_H
                    i += 1
                if i < len(items):        # 栏满/页满, 该组未完 → 重复组头
                    if not next_col():
                        next_page()
                    pending_hdr = True
        return pages

    def new_layout(self) -> list[list[list[tuple]]]:
        """今年新种的分页方案(页→栏→块), 供验证脚本核对分页数学。"""
        return self._ns_plan

    def _new_species(self, pg: Pg, page: int):
        pal = pg.pal
        pg.fill(pg.r(0, 0, PAGE_W, PAGE_H), pal.bg)
        n = len(self.new_species)
        plan = self._ns_plan
        page = min(max(0, page), len(plan) - 1)
        cols = max(1, len(plan[0]))
        col_w = (CONTENT_W - (cols - 1) * NS_COL_GAP) / cols
        if page == 0:
            self._head(pg, "NEW THIS YEAR", t("今年新种", "New this year"),
                       t(f"{n} 种 · 按首见日期",
                         f"{n} species · by first date"))
            top = MARGIN + 30
        else:
            pg.text(pg.r(MARGIN, MARGIN, CONTENT_W, 5),
                    t("今年新种 · 续", "New this Year · cont."), 2.6,
                    pal.accent, bold=True, tracking=0.22)
            pg.line(MARGIN, MARGIN + 8, PAGE_W - MARGIN, MARGIN + 8,
                    pal.line, 0.2)
            top = MARGIN + 14
        for ci, col in enumerate(plan[page]):
            x = MARGIN + ci * (col_w + NS_COL_GAP)
            y = top
            for b in col:
                if b[0] == "h":
                    m, k = b[1], b[2]
                    if 1 <= m <= 12:
                        cap = t(f"{m} 月 · {k} 种",
                                f"{_MONTHS_EN[m - 1]} · {k} species")
                    else:
                        cap = t(f"其他 · {k} 种", f"Other · {k} species")
                    pg.text(pg.r(x, y, col_w, 4.6), cap, 3.0, pal.accent,
                            bold=True)
                    y += NS_HDR_H
                else:
                    self._ns_entry(pg, x, y, col_w, b[1])
                    y += NS_ENT_H

    def _ns_entry(self, pg: Pg, x: float, y: float, w: float, s: dict):
        """一条: 「中文名  05-31 安徽」——名为主色, 日期/地区次色。"""
        pal = pg.pal
        f = s.get("first") or ""
        d = f[5:10] if len(f) >= 10 else f
        en = s.get("en")
        nm = sname(s.get("cn"), en) if en is not None \
            else (s.get("cn") or "")
        reg = s.get("first_region_short") or ""
        tail = "  " + " ".join(v for v in ([d] if d else []) +
                               ([reg] if reg else []))
        nm_w = pg.advance(nm, 2.6)
        tail_w = pg.advance(tail, 2.6)
        if tail.strip() and nm_w + tail_w > w:
            nm = pg.elided(nm, max(6.0, w - tail_w), 2.6)
            nm_w = pg.advance(nm, 2.6)
        pg.text(pg.r(x, y, w, 4.2), nm, 2.6, pal.ink)
        if tail.strip():
            pg.text(pg.r(x + nm_w, y, max(1.0, w - nm_w), 4.2), tail,
                    2.6, pal.ink3)

    # ---------- 档案 ----------
    def sp_sizes(self) -> list[int]:
        """档案每页张数(每页行满: 6 或 4, 不再出现"缺一个角")。
        50 种/9 页 → 6,6,6,6,6,6,6,4,4。"""
        n, pages = len(self.species), self.sp_pages
        if n == 0:
            return [0]
        sizes, rem = [], n
        for i in range(pages):
            left = pages - i - 1
            if left == 0:
                sz = rem
            else:
                sz = min(SP_PER_PAGE, rem - 2 * left)
                if sz % 2:
                    sz -= 1
                sz = max(2, sz)
            sizes.append(sz)
            rem -= sz
        return sizes

    def _species(self, pg: Pg, page: int):
        pal = pg.pal
        pg.fill(pg.r(0, 0, PAGE_W, PAGE_H), pal.bg)
        total = len(self.species)
        first = page == 0
        if first:
            pg.text(pg.r(MARGIN, MARGIN, CONTENT_W, 5), "SPECIES ARCHIVE",
                    2.6, pal.accent, bold=True, tracking=0.22)
            pg.text(pg.r(MARGIN, MARGIN + 7, 120, 12),
                    t("年度鸟种档案", "Species Archive"), 9, pal.ink,
                    bold=True, serif=True)
            pg.text(pg.r(PAGE_W - MARGIN - 70, MARGIN + 11, 70, 5),
                    t(f"共 {total} 种 · 按首见日期",
                      f"{total} species · by first sighting"), 2.6,
                    pal.ink2, align=Qt.AlignRight | Qt.AlignVCenter)
            pg.line(MARGIN, MARGIN + 24, PAGE_W - MARGIN, MARGIN + 24,
                    pal.line, 0.2)
            top = MARGIN + 30
        else:
            pg.text(pg.r(MARGIN, MARGIN, CONTENT_W, 5),
                    t(f"年度鸟种档案 · 续", "Species Archive · cont."), 2.6,
                    pal.accent, bold=True, tracking=0.22)
            pg.line(MARGIN, MARGIN + 8, PAGE_W - MARGIN, MARGIN + 8,
                    pal.line, 0.2)
            top = MARGIN + 14
        # 分页表(偶数, 行满): 6 或 4 张/页
        sizes = self.sp_sizes()
        start = sum(sizes[:page])
        items = self.species[start:start + sizes[page]]
        cw = (CONTENT_W - GUTTER * 2) / 2
        # 行数少时照片放大填满版面(4 张=2 行 → 大图; 6 张=3 行 → 87×52mm)
        rows = max(1, math.ceil(len(items) / 2))
        avail = PAGE_H - MARGIN - top - 4
        ph_h = (avail - (rows - 1) * 8 - rows * 22) / rows
        cap = 88.0 if rows > 1 else 150.0     # 单行(收尾页)照片放大填版面
        ph_h = max(min(ph_h, cap), cw * 0.60)
        odd_tail = len(items) % 2 == 1
        if rows == 1 and items:
            # 单行收尾页且这一行全是横图: 格子高度收到"刚好装下横图"。
            # 150mm 的格子里横图只能占到约 1/3, 上下是大块中性衬底
            # (2026-11-30审视); 竖图/方图仍用 150mm——照片放大是实测反馈②
            # 的要求, 不动。单张通栏时按通栏宽度算。
            wide = CONTENT_W if (odd_tail and len(items) == 1) else cw
            asps = []
            for s in items:
                pm = self.photo(s.get("hash"), s.get("path"), int(wide * 8))
                if pm is not None and pm.height() > 0:
                    asps.append(pm.width() / pm.height())
            if asps and min(asps) >= 1.2:            # 全是横图
                h_need = max(wide / a for a in asps)
                ph_h = max(min(ph_h, h_need + 8), cw * 0.60)
        row_h = ph_h + 22
        # 单行收尾页: 整行垂直居中(留白上下均分, 不显得"堆在顶上")
        base_y = top
        if rows == 1:
            base_y = top + max(0.0, (avail - (ph_h + 22)) / 2)
        for idx, s in enumerate(items):
            full = odd_tail and idx == len(items) - 1   # 单张收尾=通栏大图
            if full:
                cx, c_w, c_ph = MARGIN, CONTENT_W, ph_h * 0.92
            else:
                cx = MARGIN + (idx % 2) * (cw + GUTTER * 2)
                c_w, c_ph = cw, ph_h
            cy = base_y + (idx // 2) * (row_h + GUTTER * 2)
            box = pg.r(cx, cy, c_w, c_ph)
            pm = self.photo(s.get("hash"), s.get("path"),
                            int(c_w * 8) if not full else int(CONTENT_W * 8))
            # 档案卡=整图可见(竖版鸟照不裁头尾)
            pg.photo(pm, box, 0.6, fit=True)
            pg.text(pg.r(cx, cy + c_ph + 2.5, c_w, 5.4), s["cn"], 4.2,
                    pal.ink, bold=True)
            if s.get("en"):
                pg.text(pg.r(cx, cy + c_ph + 8.4, c_w, 4), s["en"], 2.4,
                        pal.ink2)
            meta_y = cy + c_ph + 13.5
            if s.get("first_record"):
                bw = 9.0
                pg.p.setPen(QPen(QColor(pal.accent), max(1, pg.mm(0.2))))
                pg.p.setBrush(Qt.NoBrush)
                pg.p.drawRoundedRect(pg.r(cx, meta_y, bw, 4.2),
                                     pg.mm(2.1), pg.mm(2.1))
                pg.text(pg.r(cx, meta_y, bw, 4.2), t("首录", "1st"), 2.0,
                        pal.accent, align=Qt.AlignCenter, tracking=0.08)
                meta_x = cx + bw + 2.5
            else:
                meta_x = cx
            # 行读法: 「N 张 · 首录 05-31 · 安徽」——日期=该年最早一张,
            # 地区=最早一张的 first_region_short(2026-12-14 用户反馈:
            # 此前把最早照片的日期和代表照的地区拼在一起, 是错的)
            f = s.get("first") or ""
            bits = [t(f"{s['n']} 张", f"{s['n']} photos"),
                    t("首录", "1st") + " " + (f[5:10] if len(f) >= 10
                                              else f)]
            reg = s.get("first_region_short") or ""
            if reg:
                bits.append(reg)
            pg.text(pg.r(meta_x, meta_y, c_w - (meta_x - cx), 4.2),
                    " · ".join(b for b in bits if b), 2.2, pal.ink3,
                    tracking=0.04)
            site = s.get("first_site") or ""
            if site:
                pg.text(pg.r(meta_x, meta_y + 4.6,
                             c_w - (meta_x - cx), 3),
                        pg.elided(site, c_w - (meta_x - cx), 1.9),
                        1.9, pal.ink3)

    # ---------- 十八图 ----------
    def _grid(self, pg: Pg):
        pal = pg.pal
        pg.fill(pg.r(0, 0, PAGE_W, PAGE_H), pal.bg)
        pg.text(pg.r(MARGIN, MARGIN, CONTENT_W, 5), "SELECTED WORKS", 2.6,
                pal.accent, bold=True, tracking=0.22)
        pg.text(pg.r(MARGIN, MARGIN + 7, 130, 12),
                t("年度精选 · 十八图", "Selected Works"), 9, pal.ink,
                bold=True, serif=True)
        # 选择口径如实标注: 星级优先, 同星级按 AI 美学(db.best_of_year)
        pg.text(pg.r(PAGE_W - MARGIN - 96, MARGIN + 11, 96, 5),
                t("星级优先 · 同星级按 AI 美学",
                  "Star rating first, then AI aesthetic"), 2.4, pal.ink3,
                align=Qt.AlignRight | Qt.AlignVCenter)
        pg.line(MARGIN, MARGIN + 24, PAGE_W - MARGIN, MARGIN + 24, pal.line,
                0.2)
        items = (self.rep.get("best18") or [])[:GRID_COLS * GRID_ROWS]
        if not items:
            pg.text(pg.r(MARGIN, MARGIN + 40, CONTENT_W, 12),
                    t("这一年还没有可参与评选的照片（需要打过星，"
                      "或有 AI 美学评分）",
                      "No eligible photos this year (rate some, or photos "
                      "need an AI aesthetic score)"), 3.0, pal.ink2)
            return
        top = MARGIN + 29
        cw = (CONTENT_W - (GRID_COLS - 1) * 3.5) / GRID_COLS
        ch = cw / GRID_RATIO
        for i, r in enumerate(items):
            cx = MARGIN + (i % GRID_COLS) * (cw + 3.5)
            cy = top + (i // GRID_COLS) * (ch + 5.4)
            box = pg.r(cx, cy, cw, ch)
            pm = self.photo(r["hash"], r["path"], int(cw * 7))
            pg.photo(pm, box, 0.4, pos=(0.5, 0.45))
            # 底部渐变压暗 + 名字/日期(只叠在图上, 不占额外高度)
            # PD-1: 小面积压暗条同样先成图像再贴图(色标不变)
            grad = QRectF(box.x(), box.bottom() - pg.mm(9), box.width(),
                          pg.mm(9))
            pg.p.save()
            clip = QPainterPath()
            clip.addRoundedRect(box, pg.mm(0.4), pg.mm(0.4))
            pg.p.setClipPath(clip)
            pg.scrim(grad, ((0.0, QColor(0, 0, 0, 0)),
                            (1.0, QColor(0, 0, 0, 150))))
            pg.p.restore()
            nm = sname(r["name"], r.get("en", "")) if r.get("en") is not None \
                else r["name"]
            pg.text(QRectF(box.x() + pg.mm(2), box.bottom() - pg.mm(7),
                           box.width() - pg.mm(4), pg.mm(3.4)),
                    nm, 2.3, "#FFFFFF", bold=True)
            pg.text(QRectF(box.x() + pg.mm(2), box.bottom() - pg.mm(3.6),
                           box.width() - pg.mm(4), pg.mm(3)),
                    (r.get("taken_at") or "")[:10], 1.9, "#D5DBE0")


# ---------------- 组装 ----------------
def _fallback_thumb(root, fhash: str, px_eff: int):
    """预览降级图: 该 hash 已缓存的最大一张且尺寸 ≤ px_eff 的缩略图;
    一张都没有再用任意已缓存的一张(有图总比灰底占位强)。绝不解码原图。"""
    best = fallback = None
    best_sz = fb_sz = -1
    try:
        for p in (Path(root) / "thumbnails" / fhash[:2]).glob(
                f"{fhash}_*.webp"):
            try:
                sz = int(p.stem.rsplit("_", 1)[1])
            except (IndexError, ValueError):
                continue
            if sz <= px_eff and sz > best_sz:
                best, best_sz = p, sz
            if sz > fb_sz:
                fallback, fb_sz = p, sz
    except OSError:
        return None
    return best or fallback


def make_loader(lib, max_px: int | None = None, on_missing=None):
    """照片加载器(带内存缓存)。
    PDF 不传 on_missing=缓存缺了就地生成大图, 生成失败再用已缓存的最大
    一张缩略图降级(PD-2: 只要有缓存就绝不留空白), 全都没有才缺图——状态
    随图返回(PD-3: PhotoResult, 原因沿用缩略图模块的四类); 软件内预览传
    on_missing=绝不解码原图(卡顿根源): 缓存缺了先回调给调用方后台补,
    同时用已缓存的较小图降级显示, 补好后调用 forget(h, px) 弹掉降级缓存
    重取。cap 可随预览缩放调(set_cap), 变了即清缓存。
    PD-5: 缓存一律 QImage(允许在界面线程之外解码与缩放)。线程约定:
    锁只护字典读写, 解码/缩放在锁外; 缓存基图入库后只被读(隐式共享对象
    绝不被原地改写), Pg.photo 对缩放副本 setDevicePixelRatio 前会先经
    detach 分离成独享副本。"""
    import threading

    from ..media import cached_thumbnail, ensure_thumbnail_status
    cache: dict[tuple[str, int], PhotoResult | None] = {}
    lock = threading.Lock()
    state = {"cap": max_px}

    def px_eff_of(px: int) -> int:
        cap = state["cap"]
        return min(px, cap) if cap else px

    def f(h, path, px):
        if not h:
            return None
        px_eff = px_eff_of(px)
        key = (h, px_eff)
        with lock:
            if key in cache:
                return cache[key]
        name = Path(str(path)).name if path else ""
        reason = ""                      # 失败原因键(四类之一)
        try:
            tp = cached_thumbnail(lib.root, h, px_eff)
            if tp is None:
                if on_missing is not None:
                    # 预览模式: 不生成不解码, 交给调用方后台补, 先降级显示
                    if path:
                        on_missing(h, path, px_eff)
                    tp = _fallback_thumb(lib.root, h, px_eff)
                    reason = "degraded" if tp is not None else "missing"
                elif path:
                    tp, st = ensure_thumbnail_status(lib.root, path, h,
                                                     px_eff)
                    if tp is None:
                        reason = st if st in _FAIL_STATES else "failed"
                        # PD-2: 原图读不到 → 预览降级用的同一张小缩略图
                        tp = _fallback_thumb(lib.root, h, px_eff)
                        if tp is not None:
                            reason = f"degraded:{reason}"
                        else:
                            reason = f"missing:{reason}"
        except OSError:
            tp = None
            reason = "missing:failed"   # 缓存/原图都读不到(盘/权限类异常)
        pm = QImage(str(tp)) if tp else None
        if pm is not None and pm.isNull():
            # 半写入文件: 不缓存, 下次重读
            return PhotoResult(None, f"missing:{reason or 'failed'}",
                               h, name)
        status = reason if reason else "ok"
        res = PhotoResult(pm, status, h, name)
        with lock:
            cache[key] = res             # 降级结果也入缓存(避免重复回调)
        return res

    f.cap = max_px

    def set_cap(v):
        if v != state["cap"]:
            state["cap"] = v
            f.cap = v
            cache.clear()

    def forget(h, px):
        cache.pop((h, px_eff_of(px)), None)

    f.set_cap = set_cap
    f.forget = forget
    return f


def build_doc(lib, year: str, pal: Palette = LIGHT, cover: str = "full",
              max_px: int | None = None, on_missing=None) -> YearbookDoc:
    """按年份组装文档(软件内预览与 PDF 导出共用同一份数据与排版)。
    year_month_stats / busiest_day 是 2026-12-14 新增的数据源, 老库没有
    这两个方法时降级为 None(节奏页走 timeline 兜底, 回顾页标最忙一月)。"""
    rep = lib.yearly_report(year)
    species = lib.year_species(year)
    geo = lib.year_geo(year)
    tl = lib.year_timeline(year)
    creator = lib.copyright_defaults_get().get("creator") or ""
    ms = bd = None
    try:
        f = getattr(lib, "year_month_stats", None)
        if f:
            ms = f(year)
    except Exception:
        ms = None
    try:
        f = getattr(lib, "busiest_day", None)
        if f:
            bd = f(year)
    except Exception:
        bd = None
    return YearbookDoc(rep, species, geo, tl, year, pal, cover, creator,
                       photo=make_loader(lib, max_px, on_missing),
                       month_stats=ms, busiest=bd)
