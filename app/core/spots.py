# -*- coding: utf-8 -*-
"""鸟点: GPS距离计算 + 导入时自动归组(300m内并入最近点, 否则新建)
+ 批量挂点对话框的纯函数时间分段(不依赖Qt)。"""
from __future__ import annotations

import math
from datetime import datetime

from ..i18n import t

AUTO_GROUP_M = 300.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """两经纬度间的地表距离(米)。"""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def format_coord(lat: float | None, lon: float | None) -> str:
    if lat is None or lon is None:
        return t("无坐标", "No coordinates")
    return f"{lat:.4f}, {lon:.4f}"


def _parse_taken_at(s: str | None):
    """'YYYY-MM-DD HH:MM:SS'(容忍无秒) → datetime; 其余返回None。"""
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s[:19] if fmt.endswith("%S") else s[:16],
                                     fmt)
        except ValueError:
            continue
    return None


def segment_by_time(items, gap_min: int | None) -> list[dict]:
    """按拍摄时间把照片分成段(批量挂点的"分段挂载"核心, 纯函数不依赖Qt)。

    items: (photo_id, taken_at) 可迭代; taken_at 为 'YYYY-MM-DD HH:MM:SS'
    或 None(未知时间, 排最前按id, 自成一段且 date/t0/t1 为空串)。
    排序后逐张扫描: 遇到 日期变化, 或 与前一张间隔 ≥ gap_min 分钟
    (gap_min 为 0/None 表示只按天), 即另起一段。
    返回 [{"date": "YYYY-MM-DD", "ids": [...], "t0": "HH:MM",
           "t1": "HH:MM"}, ...], 段内顺序=排序顺序。
    """
    dated, unknown = [], []
    for pid, ts in items:
        dt = _parse_taken_at(ts)
        (dated if dt is not None else unknown).append((pid, dt, ts))
    unknown.sort(key=lambda x: x[0])                       # 无时间: 按id
    dated.sort(key=lambda x: (x[1], x[0]))                 # 有时间: 时间, id
    ordered = unknown + dated

    only_by_day = not gap_min          # 0/None → 只按天拆段
    segs: list[dict] = []
    for pid, dt, ts in ordered:
        date = ts[:10] if dt is not None else ""
        hhmm = ts[11:16] if dt is not None else ""
        new = True
        if segs:
            last = segs[-1]
            prev_dt = last["_dt"]      # 段内最后一张的时间(None=无时间)
            if dt is None and prev_dt is None:
                new = False            # 连续无时间照: 同一段
            elif dt is None or prev_dt is None:
                new = True             # 无时间↔有时间交界: 另起一段
            elif last["date"] != date:
                new = True             # 日期变化(跨天)
            elif only_by_day:
                new = False
            else:
                gap = (dt - prev_dt).total_seconds() / 60.0
                new = gap >= gap_min   # 间隔达到阈值
        if new:
            segs.append({"date": date, "ids": [pid], "t0": hhmm, "t1": hhmm,
                         "_dt": dt})
        else:
            last = segs[-1]
            last["ids"].append(pid)
            if dt is not None:
                last["t1"] = hhmm
                last["_dt"] = dt
    for s in segs:
        s.pop("_dt", None)
    return segs


def auto_assign_spot(lib, photo_id: int, lat: float, lon: float) -> tuple[int, bool]:
    """把照片归组到300m内的鸟点; 没有则自动新建"鸟点 N"。

    返回 (spot_id, 是否新建)。逐张导入顺序调用即可完成批量聚类:
    同一批同地照片会并入同一个先建出来的点。
    """
    spot, _d = lib.nearest_spot(lat, lon, AUTO_GROUP_M)
    if spot is not None:
        lib.set_photo_spot(photo_id, spot["id"])
        return spot["id"], False
    n = lib.conn.execute("SELECT COUNT(*) FROM spots").fetchone()[0] + 1
    name = f"鸟点 {n}"  # i18n:ok
    while lib.conn.execute("SELECT 1 FROM spots WHERE name=?", (name,)).fetchone():
        n += 1
        name = f"鸟点 {n}"  # i18n:ok
    sid = lib.create_spot(name, lat, lon, note="按GPS自动创建")  # i18n:ok
    lib.set_photo_spot(photo_id, sid)
    return sid, True
