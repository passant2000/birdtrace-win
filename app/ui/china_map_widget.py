# -*- coding: utf-8 -*-
"""省级足迹图·自绘版(实测反馈8, 2026-11-19): QPaint 直接画 choropleth
——色深=该省收录鸟种数, 有数据的省**直接标注省名+数字**(不用悬浮才能看),
悬浮仍有 tooltip。免 WebEngine(生涯页轻加载)。几何复用 DataV 省界
GeoJSON(distribution_map 同源)。投影=等距圆柱+经度中纬cos压缩, **等比
缩放居中**(test3反馈: 原各自铺满宽高把中国拉宽~2.6倍); 支持滚轮缩放
(光标锚点1-8倍)+拖动平移+双击复位(test3反馈"不能缩放")。"""
from __future__ import annotations

import json
import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ..i18n import t
from .. import theme

# 色阶(与生涯页热力图同系绿档)
TIERS = [(1, "#D7EEDD"), (3, "#A8E0BC"), (6, "#6FC992"), (12, "#34C759")]
# 兼容旧引用; 实际底色走 _map_colors()["land"]
LAND = "#F1F2F5"


def _map_colors() -> dict:
    """足迹图配色随主题。

    旧版陆地/省界/界线/标注色全是写死的浅色值: 浅色主题下省界与陆地几乎
    同色看不见, 深色主题下整块中国是纯白大色块(2026-11-30审视)。
    """
    dark = theme.current_mode() == "dark"
    if dark:
        return {"land": "#3A3A3C", "border": "#63636A",
                "line": "#8A8A92", "ink": "#CFE6D6"}
    return {"land": "#F1F2F5", "border": "#BFC5CF",
            "line": "#A9B0BC", "ink": "#1F4D3F"}

# 太小省不画文字标注(悬浮可见); 名单=DataV properties.name
# i18n:ok 以下省名对照表=数据(GeoJSON properties.name 匹配键, 不翻译)
TINY = {"北京市", "天津市", "上海市", "重庆市", "香港特别行政区",  # i18n:ok
        "澳门特别行政区", "宁夏回族自治区", "海南省"}  # i18n:ok
SHORT = {"北京市": "北京", "天津市": "天津", "上海市": "上海",  # i18n:ok
         "重庆市": "重庆", "河北省": "河北", "山西省": "山西",  # i18n:ok
         "内蒙古自治区": "内蒙古", "辽宁省": "辽宁", "吉林省": "吉林",  # i18n:ok
         "黑龙江省": "黑龙江", "江苏省": "江苏", "浙江省": "浙江",  # i18n:ok
         "安徽省": "安徽", "福建省": "福建", "江西省": "江西",  # i18n:ok
         "山东省": "山东", "河南省": "河南", "湖北省": "湖北",  # i18n:ok
         "湖南省": "湖南", "广东省": "广东", "广西壮族自治区": "广西",  # i18n:ok
         "四川省": "四川", "贵州省": "贵州", "云南省": "云南",  # i18n:ok
         "西藏自治区": "西藏", "陕西省": "陕西", "甘肃省": "甘肃",  # i18n:ok
         "青海省": "青海", "宁夏回族自治区": "宁夏",  # i18n:ok
         "新疆维吾尔自治区": "新疆", "台湾省": "台湾",  # i18n:ok
         "香港特别行政区": "香港", "澳门特别行政区": "澳门",  # i18n:ok
         "海南省": "海南"}  # i18n:ok

# 小省药丸引出的首选方向(2.0): 键=GeoJSON省名, 值=(dx,dy)
# dx: -1左/1右/0水平居中对齐锚点; dy 同理。按各省在版面上的位置定死——
# 北京在右上→药丸往左上, 上海在海岸线→往右, 海南/澳门往南不留头。
# 首选方向被占时再试其余 7 个方向(见 _place_pill), 都不行才隐藏。
_PILL_DIR = {"北京市": (-1, -1), "天津市": (1, 0), "上海市": (1, 0),  # i18n:ok
             "重庆市": (-1, 1), "香港特别行政区": (1, 1),  # i18n:ok
             "澳门特别行政区": (0, 1), "宁夏回族自治区": (-1, 0),  # i18n:ok
             "海南省": (1, 1)}  # i18n:ok
# 药丸候选方向全集(逆时针从左上起, 供 _place_pill 遍历)
_ALL_DIRS = ((-1, -1), (1, -1), (-1, 1), (1, 1),
             (-1, 0), (1, 0), (0, -1), (0, 1))

_LON0, _LON1 = 72.5, 136.0
_LAT0, _LAT1 = 17.0, 54.5
# 等比投影画布(test3反馈"比例不对"): 原实现经/纬各自独立铺满控件宽高,
# 宽扁控件上中国被横向拉宽~2.6倍。改为经度按中纬度cos压缩进"等距圆柱"
# 画布, 统一缩放居中(不满宽留白), 形状比例恒定; 再叠加缩放/平移视口。
_KX = math.cos(math.radians((_LAT0 + _LAT1) / 2))   # ≈0.81 中纬度经度压缩
_CW = (_LON1 - _LON0) * _KX                          # 画布全宽(度)
_CH = _LAT1 - _LAT0                                  # 画布全高(度)
_feats_cache: list | None = None


def _load_features() -> list:
    """解析省界 GeoJSON → [(name, adcode, QPainterPath构造点集, type)]。
    path 用未投影的 (lon,lat) 原始点, 投影在 paint 时按当前尺寸做。"""
    global _feats_cache
    if _feats_cache is not None:
        return _feats_cache
    from .distribution_map import _load_geojson
    gj = _load_geojson()
    out = []
    for feat in gj.get("features", []):
        props = feat.get("properties", {}) or {}
        name = str(props.get("name") or "")
        adcode = str(props.get("adcode") or props.get("id") or "")
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        rings = []
        if gtype == "Polygon":
            rings = list(geom.get("coordinates") or [])   # [环,环…]=孔洞
        elif gtype == "MultiPolygon":
            rings = [poly[0] for poly in (geom.get("coordinates") or [])
                     if poly]
        elif gtype in ("LineString", "MultiLineString"):
            lines = (geom.get("coordinates") if gtype == "MultiLineString"
                     else [geom.get("coordinates")]) or []
            out.append((name, adcode, lines, "line"))
            continue
        if not rings:
            continue
        out.append((name, adcode, rings, "poly"))
    _feats_cache = out
    return out


class ChinaMapWidget(QWidget):
    """省级 choropleth。counts: {region_id(CN-XX): 鸟种数}。

    photo_counts(可选, 2.0年度回顾): 各省照片数映射, tooltip 由
    「北京市：86 种」升级为「北京 · 86 种 · 1,240 张」; 键支持
    GeoJSON 省名/简称(北京)/region_id 三种, 查不到就没有张数段。
    spots(可选): [(lon, lat, 名称, 张数)…], 有坐标鸟点在投影位置画
    白描边圆点(投影=本控件 _proj, 与省界同坐标系, 随缩放平移走);
    圆点落在省标签/药丸矩形内时不画(标签优先)。
    max_labels(可选, 总览小图传 8): 只给鸟种数前 N 的省画标签/药丸,
    其余只着色——小图上 30 多个标签必然互相压。

    province_clicked(省名): 单击省份(非拖动)时发出, 供外部筛选列表;
    再次点击同一省/点空白 = 取消选中(发空串)。"""

    province_clicked = Signal(str)

    def __init__(self, counts: dict[str, int], parent=None,
                 min_height: int = 430, photo_counts: dict | None = None,
                 spots: list | None = None, max_labels: int | None = None):
        super().__init__(parent)
        self._counts = counts
        self._photo_counts = photo_counts or {}
        self._spots = [tuple(x) for x in (spots or [])]
        self._max_labels = max_labels
        self._hover: str | None = None   # 悬浮省名
        self._paths_cache: list | None = None
        self._w = 0
        self._h = 0
        # 视口状态(test3反馈"不能缩放"): 滚轮缩放(光标锚点)+拖动平移+双击复位
        self._zoom = 1.0                 # 1=全图, 上限8
        self._vx, self._vy = _CW / 2, _CH / 2   # 视口中心(画布坐标)
        self._drag = None                # 拖动平移: 上次按下的鼠标位置
        self._press = None               # 按下位置(判断单击/拖动)
        self._moved = False
        self._sel: str | None = None     # 选中省名(点击筛选)
        # 最小高可调(足迹Tab改版: 由外部按布局给小值, 其余调用方默认 430 不变)
        self.setMinimumHeight(min_height)
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)
        self._name_for_region = {}
        from .distribution_map import ADCODE_TO_REGION
        from ..core import regions
        for adcode, rid in ADCODE_TO_REGION.items():
            # GeoJSON adcode 解析为 str, 映射键是 int——统一 str 化
            self._name_for_region[str(adcode)] = rid

    # ---------- 投影(等比+视口) ----------
    def _view_scale(self) -> float:
        """像素/画布度。min(宽高比)适配+0.96留白边, 全图时地图完整居中。"""
        w, h = max(self._w, 1.0), max(self._h, 1.0)
        return min(w / _CW, h / _CH) * 0.96 * self._zoom

    def _clamp_view(self):
        """视口中心夹在全图范围内(缩小时回中)。"""
        self._zoom = min(max(self._zoom, 1.0), 8.0)
        s = self._view_scale()
        hw, hh = self._w / (2 * s), self._h / (2 * s)
        self._vx = min(max(self._vx, min(hw, _CW / 2)), max(_CW - hw, _CW / 2))
        self._vy = min(max(self._vy, min(hh, _CH / 2)), max(_CH - hh, _CH / 2))

    def _proj(self, lon, lat):
        # 等距圆柱(经度cos压缩)+等比缩放居中, 视口偏移(_vx,_vy)*zoom
        s = self._view_scale()
        return (self._w / 2 + ((lon - _LON0) * _KX - self._vx) * s,
                self._h / 2 + ((_LAT1 - lat) - self._vy) * s)

    def _unproj(self, sx, sy) -> tuple[float, float]:
        """屏幕坐标→画布坐标(缩放锚点用)。"""
        s = self._view_scale()
        return (self._vx + (sx - self._w / 2) / s,
                self._vy + (sy - self._h / 2) / s)

    def _region_count(self, adcode: str) -> int:
        rid = self._name_for_region.get(adcode)
        return self._counts.get(rid, 0) if rid else 0

    def _photo_count(self, adcode: str, name: str) -> int:
        """photo_counts 里查该省照片数: 键兼容 GeoJSON 省名/简称/region_id。"""
        if not self._photo_counts:
            return 0
        rid = self._name_for_region.get(adcode)
        for k in (name, SHORT.get(name, ""), rid):
            if k and k in self._photo_counts:
                try:
                    return int(self._photo_counts[k])
                except (TypeError, ValueError):
                    return 0
        return 0

    def _tier_color(self, n: int) -> QColor:
        c = QColor(_map_colors()["land"])
        for th, col in TIERS:
            if n >= th:
                c = QColor(col)
        return c

    # ---------- 省标签布局(2.0年度回顾; F5/F6) ----------
    def _poly_bbox(self, ring) -> QRectF:
        """省多边形外接矩形(控件坐标, 按当前缩放/平移)。等距圆柱投影对
        经/纬单调 → 投影经纬极值的两个角即可, 不必逐点投影。"""
        xs = [pt[0] for pt in ring]
        ys = [pt[1] for pt in ring]
        x0, y0 = self._proj(min(xs), max(ys))
        x1, y1 = self._proj(max(xs), min(ys))
        return QRectF(QPointF(x0, y0), QPointF(x1, y1)).normalized()

    def _fonts(self, k: float):
        """标签字体(F4): 必须 QFont(self.font()) 起底——QFont("") 会解析成
        MS Sans Serif, 中文回落宋体衬线, 与全应用无衬线字体不一致。"""
        f_big = QFont(self.font())
        f_big.setPixelSize(max(8, round(8 * k)))
        f_big.setBold(True)
        f_pill = QFont(self.font())
        f_pill.setPixelSize(max(8, round(9 * k)))
        f_pill.setBold(True)
        return f_big, f_pill, QFontMetrics(f_big), QFontMetrics(f_pill)

    def _place_pill(self, anchor: QPointF, pw: float, ph: float, gap: float,
                    first_dir, taken: list[QRectF]) -> QRectF | None:
        """药丸定位: 首选方向被占/越界时再试其余 7 个方向, 取第一个
        「夹在控件内且不与已放置标签/药丸重叠」的位置; 都不行返回 None
        (该省隐藏标签, 只留悬浮 tooltip)。"""
        dirs = [first_dir] + [d for d in _ALL_DIRS if d != first_dir]
        for dx, dy in dirs:
            if dx > 0:
                x = anchor.x() + gap
            elif dx < 0:
                x = anchor.x() - gap - pw
            else:
                x = anchor.x() - pw / 2
            if dy > 0:
                y = anchor.y() + gap
            elif dy < 0:
                y = anchor.y() - gap - ph
            else:
                y = anchor.y() - ph / 2
            # 夹在控件内(留2px), 引线仍指向真实锚点
            x = min(max(2.0, x), max(2.0, self._w - pw - 2.0))
            y = min(max(2.0, y), max(2.0, self._h - ph - 2.0))
            rect = QRectF(x, y, pw, ph)
            if not any(rect.intersects(r) for r in taken):
                return rect
        return None

    def _label_layout(self) -> dict[str, tuple[str, QRectF, QPointF, int]]:
        """全部省标签统一布局, 两两互不重叠(F5/F6):

        · 按鸟种数降序逐省放置(数大的先挑位置; max_labels 有值时只取
          前 N 省——总览小图传 8, 其余省只着色不出标签);
        · 大省: 省多边形外接矩形装得下「两行标签+4px 内边距」才画省内
          (不再按省中心硬塞 52×30 出省界); 装不下或被占 → 8 方向药丸;
        · 小省: 一律药丸, 首选 _PILL_DIR 方向, 被占再试其余 7 向;
        · 都放不下 → 该省不出标签(只留悬浮)。
        返回 {GeoJSON省名: (kind='inner'|'pill', rect, anchor, 种数)}。"""
        self._w = float(self.width() or 1)
        self._h = float(self.height() or 1)
        k = min(self._zoom, 2.0)
        _f_big, f_pill, fm_big, fm_pill = self._fonts(k)
        gap = 10.0 * k
        provs = []
        for name, adcode, rings, kind in _load_features():
            if kind != "poly":
                continue
            n = self._region_count(adcode)
            if n > 0:
                provs.append((n, name, adcode, rings[0]))
        provs.sort(key=lambda it: (-it[0], it[1]))
        if self._max_labels is not None:
            provs = provs[:self._max_labels]
        out: dict[str, tuple[str, QRectF, QPointF, int]] = {}
        taken: list[QRectF] = []
        wr = QRectF(0, 0, self._w, self._h)
        for n, name, adcode, ring in provs:
            ax, ay = self._ring_center(ring)
            # 锚点出控件(缩放/平移后被移出视野的省)不出标签——只剩底色
            if not (0 <= ax <= self._w and 0 <= ay <= self._h):
                continue
            anchor = QPointF(ax, ay)
            short = SHORT.get(name, name[:2])
            pw = fm_pill.horizontalAdvance(
                t(f"{short} {n} 种", f"{short} {n}")) + 14.0 * k
            ph = fm_pill.height() + 6.0 * k
            if name in TINY:
                rect = self._place_pill(anchor, pw, ph, gap,
                                        _PILL_DIR.get(name, (1, 1)), taken)
                if rect is not None:
                    taken.append(rect)
                    out[name] = ("pill", rect, anchor, n)
                continue
            # 大省: 先试省内两行(标签+4px 内边距须整个落在外接矩形内,
            # 且整个落在控件内——锚点在边上时改走药丸)
            l2 = t(f"{n} 种", str(n))
            tw = max(fm_big.horizontalAdvance(short),
                     fm_big.horizontalAdvance(l2)) + 10.0
            th = fm_big.height() * 2.0 + 2.0
            inner = QRectF(ax - tw / 2, ay - th / 2, tw, th)
            if (wr.contains(inner)
                    and self._poly_bbox(ring).adjusted(-4, -4, -4, -4)
                    .contains(inner)
                    and not any(inner.intersects(r) for r in taken)):
                taken.append(inner)
                out[name] = ("inner", inner, anchor, n)
                continue
            rect = self._place_pill(anchor, pw, ph, gap, (1, 0), taken)
            if rect is not None:
                taken.append(rect)
                out[name] = ("pill", rect, anchor, n)
        return out

    def tiny_label_rects(self) -> dict[str, QRectF]:
        """有数据小省**实际画出的**药丸矩形(控件坐标, 键=GeoJSON省名)。
        防重叠挤不下的省不出药丸(只留悬浮), 所以可能少于有数据的小省数;
        不依赖 paintEvent 是否已跑, 按当前尺寸/缩放即时计算。"""
        return {name: QRectF(rect)
                for name, (_kind, rect, _a, _n) in self._label_layout().items()
                if name in TINY}

    def label_rects(self) -> dict[str, QRectF]:
        """全部实际画出的省标签矩形(大省省内/药丸 + 小省药丸)——测试
        「药丸不压省内标签」与鸟点避让用。"""
        return {name: QRectF(rect)
                for name, (_kind, rect, _a, _n) in self._label_layout().items()}

    def inner_label_rects(self) -> dict[str, QRectF]:
        """实际画在**省内**的两行标签矩形(不含药丸)——药丸不得压它们。"""
        return {name: QRectF(rect)
                for name, (kind, rect, _a, _n) in self._label_layout().items()
                if kind == "inner"}

    # ---------- 事件 ----------
    def _feature_at(self, pos) -> str | None:
        for name, adcode, rings, kind in (self._paths_cache or []):
            if kind != "poly":
                continue
            path = QPainterPath()
            path.setFillRule(Qt.OddEvenFill)
            for ring in rings:
                poly = [QPointF(*self._proj(x, y)) for x, y in ring]
                path.addPolygon(_make_polygon(poly))
                path.closeSubpath()
            if path.contains(QPointF(pos.x(), pos.y())):
                return name
        return None

    # ---------- 事件: 拖动平移/滚轮缩放/双击复位(test3反馈"不能缩放") ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press = e.position()
            self._moved = False
            self._drag = e.position()
            self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        was_drag = self._moved
        if self._drag is not None:
            self._drag = None
            self.setCursor(Qt.OpenHandCursor)
        # 单击(没拖动)= 选中省份 → 通知外部筛选; 再点同一省/空白=取消
        if not was_drag and self._press is not None:
            name = self._feature_at(e.position())
            self._sel = None if name == self._sel else name
            self.update()
            self.province_clicked.emit(self._sel or "")
        self._press = None
        super().mouseReleaseEvent(e)

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self._drag is not None:
            if (abs(pos.x() - self._press.x()) > 3
                    or abs(pos.y() - self._press.y()) > 3):
                self._moved = True
            s = self._view_scale()
            self._vx -= (pos.x() - self._drag.x()) / s
            self._vy -= (pos.y() - self._drag.y()) / s
            self._drag = pos
            self._clamp_view()
            self.update()
            super().mouseMoveEvent(e)
            return
        name = self._feature_at(pos)
        if name != self._hover:
            self._hover = name
        n = 0
        pc = 0
        for name2, adcode, _r, _k in (self._paths_cache or []):
            if name2 == name:
                n = self._region_count(adcode)
                pc = self._photo_count(adcode, name)
                break
        if name:
            if self._photo_counts and n:
                # 带照片数映射的调用方(年度足迹): 「北京 · 86 种 · 1,240 张」
                short = SHORT.get(name, name)
                tip = t(f"{short} · {n} 种", f"{short} · {n} species")
                if pc:
                    tip += t(f" · {pc:,} 张", f" · {pc:,} photos")
            else:
                tip = t(f"{name}：{n} 种" if n else f"{name}：尚无收录",
                        f"{name}: {n} species" if n
                        else f"{name}: no records")
            self.setToolTip(tip)
        else:
            self.setToolTip("")
        self.update()
        super().mouseMoveEvent(e)

    def wheelEvent(self, e):
        # 滚轮缩放(光标锚点); accept吃掉事件, 不让外层页面跟着滚
        pos = e.position()
        cx, cy = self._unproj(pos.x(), pos.y())
        self._zoom = min(max(
            self._zoom * (1.25 if e.angleDelta().y() > 0 else 0.8),
            1.0), 8.0)
        s = self._view_scale()
        self._vx = cx - (pos.x() - self._w / 2) / s
        self._vy = cy - (pos.y() - self._h / 2) / s
        self._clamp_view()
        self.update()
        e.accept()

    def mouseDoubleClickEvent(self, e):
        self._moved = True          # 双击不算单击(不触发省份筛选)
        self._zoom = 1.0
        self._vx, self._vy = _CW / 2, _CH / 2
        self.update()
        e.accept()

    def set_selection(self, name: str | None):
        """外部设置选中省(空=清除), 只重绘不重发信号。"""
        if name != self._sel:
            self._sel = name
            self.update()

    # ---------- 绘制 ----------
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self._w = float(self.width())
        self._h = float(self.height())
        k = min(self._zoom, 2.0)   # 线宽/字号/圆点随缩放放大, 封顶2倍
        if self._paths_cache is None:
            self._paths_cache = []
            for name, adcode, rings, kind in _load_features():
                self._paths_cache.append((name, adcode, rings, kind))
        # 底: 全部省份填色
        mc = _map_colors()
        for name, adcode, rings, kind in self._paths_cache:
            if kind != "poly":
                continue
            n = self._region_count(adcode)
            path = QPainterPath()
            path.setFillRule(Qt.OddEvenFill)
            for ring in rings:
                poly = [QPointF(*self._proj(x, y)) for x, y in ring]
                path.addPolygon(_make_polygon(poly))
                path.closeSubpath()
            fill = self._tier_color(n)
            if name == self._sel:
                p.setPen(QPen(QColor(theme.GREEN), 2.2 * k))
                fill = QColor(fill).lighter(108) if n else QColor(mc["land"]).lighter(104)
            elif name == self._hover:
                p.setPen(QPen(QColor(theme.BLUE), 1.4 * k))
                fill = QColor(fill).lighter(105) if n else QColor(mc["land"]).lighter(104)
            else:
                p.setPen(QPen(QColor(mc["border"]), 0.8 * k))
            p.setBrush(fill)
            p.drawPath(path)
        # 九段线/界线
        for name, adcode, lines, kind in self._paths_cache:
            if kind != "line":
                continue
            p.setPen(QPen(QColor(mc["line"]), 1.0 * k))
            for line in lines:
                pts = [QPointF(*self._proj(x, y)) for x, y in line]
                for i in range(len(pts) - 1):
                    p.drawLine(pts[i], pts[i + 1])
        # 省标签统一布局(F5/F6): 大省「装得下才画省内, 否则药丸」; 小省
        # 一律药丸; 8 方向防重叠; max_labels 限制小图标签数。文字字体走
        # 控件自身字体(F4: QFont("") 会回落宋体)。
        layout = self._label_layout()
        f_big, f_pill, _fm_big, _fm_pill = self._fonts(k)
        for name, (kind, rect, anchor, n) in layout.items():
            short = SHORT.get(name, name[:2])
            if kind == "inner":
                # 省内两行标签(短名+数字, 反馈8)
                p.setFont(f_big)
                p.setPen(QColor(mc["ink"]))
                p.drawText(rect, Qt.AlignCenter,
                           t(f"{short}\n{n} 种", f"{short}\n{n}"))
                continue
            # 药丸(小省 / 大省装不下时): 引线+锚点小圆+圆角胶囊
            hot = name in (self._hover, self._sel)
            p.setPen(QPen(QColor(mc["line"]), 1.0 * k))
            p.drawLine(anchor,
                       QPointF(min(max(anchor.x(), rect.left()), rect.right()),
                               min(max(anchor.y(), rect.top()),
                                   rect.bottom())))
            p.setPen(QPen(QColor(mc["ink"]), 1.2 * k))
            p.setBrush(QColor("#34C759"))
            p.drawEllipse(anchor, 2.6 * k, 2.6 * k)
            if hot:
                p.setPen(QPen(QColor(theme.BLUE), 1.4 * k))
                bg = QColor(theme.SEG_ON) if theme.current_mode() == "light" \
                    else QColor("#4A4A52")
                p.setBrush(bg)
            else:
                p.setPen(QPen(QColor(mc["border"]), 1.0 * k))
                p.setBrush(QColor(mc["land"]))
            p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
            p.setFont(f_pill)
            p.setPen(QColor(mc["ink"]) if not hot else QColor(theme.LABEL))
            p.drawText(rect, Qt.AlignCenter,
                       t(f"{short} {n} 种", f"{short} {n}"))
        # 鸟点点位(有坐标才画; 2.0年度足迹): 白描边圆点, 随缩放平移走;
        # 落在省标签/药丸矩形内的不画(标签优先, F5)
        lab_rects = [r for (_kd, r, _a, _n) in layout.values()]
        for lon, lat, _nm, _n in self._spots:
            if lon is None or lat is None:
                continue
            x, y = self._proj(lon, lat)
            if any(r.contains(x, y) for r in lab_rects):
                continue
            p.setPen(QPen(QColor("#FFFFFF"), 1.6 * k))
            p.setBrush(QColor(theme.BLUE))
            p.drawEllipse(QPointF(x, y), 4.2 * k, 4.2 * k)
        p.end()

    def _ring_center(self, ring) -> tuple[float, float]:
        if not ring:
            return self._w / 2, self._h / 2
        xs = [x for x, _y in ring]
        ys = [y for _x, y in ring]
        return self._proj((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)


def _make_polygon(pts: list[QPointF]):
    from PySide6.QtGui import QPolygonF
    return QPolygonF(pts)


def map_legend() -> QLabel:
    """色阶图例(紧凑行)。"""
    swatch = "  ".join(
        f'<span style="background:{c};color:{c}">▉▉</span>'
        f'<span style="color:{theme.LABEL_2}">{lb}</span>'
        for lb, c in zip(
            (t("1-2 种", "1-2"), t("3-5 种", "3-5"), t("6-11 种", "6-11"),
             t("≥12 种", "12+")),
            ("#D7EEDD", "#A8E0BC", "#6FC992", "#34C759")))
    lb = QLabel(t(f"收录鸟种数：{swatch}　·　滚轮缩放 / 拖动平移 / 双击复位",
                  f"Species recorded: {swatch}  ·  wheel zoom / drag pan / "
                  f"double-click reset"))
    lb.setTextFormat(Qt.RichText)
    theme.set_inline_style(lb, f"background:transparent;font-size:{theme.fpx(12)}px;")
    return lb
