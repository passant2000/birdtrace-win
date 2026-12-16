# -*- coding: utf-8 -*-
"""中国省界几何纯 Python 辅助(无 Qt 依赖)。

地图页(Qt)、年鉴(Qt)、静态站(无 Qt)共用同一份 GeoJSON 投影/省界环/省中心/
省名映射。禁止在此模块导入 PySide6，避免静态站等纯 Python 调用链间接拉入 Qt。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from ..paths import assets_dir

# DataV省级adcode -> priors区域码 (34省级行政区, 与priors表CN-*一一对应;
# GeoJSON里的九段线feature(adcode=100000_JD)不参与着色, 仅由线层绘制)
ADCODE_TO_REGION = {
    110000: "CN-BJ", 120000: "CN-TJ", 130000: "CN-HE", 140000: "CN-SX",
    150000: "CN-NM", 210000: "CN-LN", 220000: "CN-JL", 230000: "CN-HL",
    310000: "CN-SH", 320000: "CN-JS", 330000: "CN-ZJ", 340000: "CN-AH",
    350000: "CN-FJ", 360000: "CN-JX", 370000: "CN-SD", 410000: "CN-HA",
    420000: "CN-HB", 430000: "CN-HN", 440000: "CN-GD", 450000: "CN-GX",
    460000: "CN-HI", 500000: "CN-CQ", 510000: "CN-SC", 520000: "CN-GZ",
    530000: "CN-YN", 540000: "CN-XZ", 610000: "CN-SN", 620000: "CN-GS",
    630000: "CN-QH", 640000: "CN-NX", 650000: "CN-XJ", 710000: "CN-TW",
    810000: "CN-HK", 820000: "CN-MO",
}


# ---------------- 省界几何(地图页共用) ----------------
_LON0, _LON1, _LAT0, _LAT1 = 72.5, 136.0, 17.0, 54.5
_KX = math.cos(math.radians(35.0))
_MAP_UNITS = 1000.0
_geo_cache: dict | None = None


def _load_geo():
    global _geo_cache
    if _geo_cache is not None:
        return _geo_cache
    p = assets_dir() / "map" / "china_provinces.json"
    feats = []
    if p.is_file():
        gj = json.loads(p.read_text(encoding="utf-8"))
        for f in gj.get("features", []):
            props = f.get("properties") or {}
            g = f.get("geometry") or {}
            gt = g.get("type")
            cs = g.get("coordinates") or []
            polys = [cs] if gt == "Polygon" else (
                [x for x in cs if x] if gt == "MultiPolygon" else [])
            if polys:
                feats.append({"name": str(props.get("name") or ""),
                              "adcode": str(props.get("adcode") or ""),
                              "polys": polys})
    raw = [((x - _LON0) * _KX, _LAT1 - y) for f in feats for poly in f["polys"]
           for ring in poly for x, y in ring]
    if raw:
        xs = [q[0] for q in raw]
        ys = [q[1] for q in raw]
        box = (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
    else:
        box = (0.0, 0.0, 1.0, 1.0)
    _geo_cache = {"feats": feats, "box": box}
    return _geo_cache


def map_box() -> tuple[float, float]:
    """地图坐标空间宽高(1 单位 = box 的 1/1000)。"""
    b = _load_geo()["box"]
    return _MAP_UNITS, _MAP_UNITS * b[3] / b[2] if b[2] else _MAP_UNITS


def proj_geo(lon: float, lat: float) -> tuple[float, float]:
    b = _load_geo()["box"]
    x = (lon - _LON0) * _KX
    y = _LAT1 - lat
    return ((x - b[0]) / b[2] * _MAP_UNITS,
            (y - b[1]) / b[3] * _MAP_UNITS)


def province_rings() -> list[tuple[str, list[list[tuple[float, float]]]]]:
    """省界环列表(地图坐标空间, 未缩放) —— 静态站生成 SVG 用。"""
    g = _load_geo()
    if "rings" in g:
        return g["rings"]
    out = []
    for f in g["feats"]:
        rings = []
        for poly in f["polys"]:
            for ring in poly:
                pts = [proj_geo(x, y) for x, y in ring]
                if len(pts) >= 3:
                    rings.append(pts)
        if rings:
            out.append((f["name"], rings))
    g["rings"] = out
    return out


def province_centers() -> dict[str, tuple[float, float]]:
    """省名 → 面积最大环的外接框中心(静态站点位用; 隐私=只到省)。"""
    g = _load_geo()
    if "centers" in g:
        return g["centers"]
    out = {}
    for name, rings in province_rings():
        best = max(rings, key=lambda r: (max(p[0] for p in r) -
                                         min(p[0] for p in r)) *
                   (max(p[1] for p in r) - min(p[1] for p in r)))
        xs = [p[0] for p in best]
        ys = [p[1] for p in best]
        out[name] = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
    g["centers"] = out
    return out


def region_province_name() -> dict[str, str]:
    """region_id(CN-XX) → 省名(highlight 与静态站点位共用)。"""
    g = _load_geo()
    if "rid_name" in g:
        return g["rid_name"]
    m = {}
    for f in g["feats"]:
        try:
            adcode = int(f["adcode"] or 0)
        except (TypeError, ValueError):
            continue          # 九段线等特殊要素 adcode 形如 "100000_JD"
        rid = ADCODE_TO_REGION.get(adcode)
        if rid:
            m[rid] = f["name"]
    g["rid_name"] = m
    return m


