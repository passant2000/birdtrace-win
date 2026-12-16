# -*- coding: utf-8 -*-
"""过片自动预选(2026-12-15): 批内相对排名配额分档(保留/待定/不要) +
同姿态近重复去重。纯逻辑不依赖 Qt, 便于单测; 界面在 ui/auto_cull_dialog。

规则(用户拍板):
· 门档先行: 识别失败→待定; 无鸟→不要; 低把握(<50%)→待定; 缺美学分/
  缺清晰度→待定; 美学 <GATE_TOPIQ→不要; 清晰度 <GATE_SHARPNESS→不要。
· 其余进 pool: 按 Q = W_SHARP×清晰度百分位 + W_TOPIQ×美学百分位 降序,
  前 keep_ratio% → 保留, 后 reject_ratio% → 不要, 中间 → 待定。
  百分位是本批(pool 内)相对排名, 不同批之间不可比——这正是需求
  「按本批相对排名分档」。
· 同姿态簇去重(pool 内): 同鸟种、时间排序后 |Δt|≤120s 且 dHash 汉距
  ≤6 连边成簇; 每簇只留排序最优的一张(保留它原 tier), 其余一律不要
  (same_pose)——不同姿态的好照片都留, 同一姿态只留最优。
"""
from __future__ import annotations

from .burst import parse_ts
from .phash import hamming

DEFAULT_KEEP_RATIO = 30.0       # 默认保留比例(%)
DEFAULT_REJECT_RATIO = 30.0     # 默认不要比例(%)
GATE_TOPIQ = 3.5                # 美学分门: <3.5 不要
GATE_SHARPNESS = 100.0          # 清晰度门: <100 不要
LOW_CONF = 0.5                  # 识别把握门: <50% 待定
CLUSTER_HAM = 6                 # 同姿态簇: 汉距 ≤6 视为近重复
CLUSTER_GAP_S = 120.0           # 同姿态簇: |Δt| ≤ 120 秒
W_SHARP = 0.65                  # Q 权重: 清晰度
W_TOPIQ = 0.35                  # Q 权重: 美学

TIER_KEEP = "keep"
TIER_PENDING = "pending"
TIER_REJECT = "reject"


def _percentile(items: list[tuple[int, float]]) -> dict[int, float]:
    """(id, 值) 列表 → {id: 0–1 百分位}。确定性: 升序排序后
    (名次+0.5)/n, 并列值取平均名次。"""
    if not items:
        return {}
    srt = sorted(items, key=lambda kv: (kv[1], kv[0]))
    n = len(srt)
    out: dict[int, float] = {}
    i = 0
    while i < n:
        j = i
        while j + 1 < n and srt[j + 1][1] == srt[i][1]:
            j += 1
        avg_rank = (i + j) / 2.0
        for k in range(i, j + 1):
            out[srt[k][0]] = (avg_rank + 0.5) / n
        i = j + 1
    return out


def _sort_key(c: dict, q: dict[int, float]):
    """pool 排序键: Q 降序, 并列依次比美学、清晰度(降序)、id 小者优先。"""
    cid = int(c["id"])
    aes = c.get("aesthetic")
    sharp = c.get("sharpness")
    return (-q[cid],
            -(float(aes) if aes is not None else -1.0),
            -(float(sharp) if sharp is not None else -1.0),
            cid)


def _quotas(n: int, keep_ratio: float, reject_ratio: float) -> tuple[int, int]:
    """配额取整: round(n*ratio/100), 夹到 [0, n]; 两者之和超 n 时按比例
    缩(四舍五入后仍超则从较大一方逐个减), 至少各 0。"""
    n_keep = int(round(n * float(keep_ratio) / 100.0))
    n_rej = int(round(n * float(reject_ratio) / 100.0))
    n_keep = max(0, min(n, n_keep))
    n_rej = max(0, min(n, n_rej))
    if n_keep + n_rej > n:
        total = n_keep + n_rej
        n_keep = int(round(n * n_keep / total))
        n_rej = int(round(n * n_rej / total))
        while n_keep + n_rej > n:      # 取整后仍可能超 1: 从大的减
            if n_keep >= n_rej and n_keep > 0:
                n_keep -= 1
            elif n_rej > 0:
                n_rej -= 1
            else:
                break
    return n_keep, n_rej


def _pose_clusters(pool: list[dict]) -> list[list[dict]]:
    """同姿态簇: pool 里同时具备鸟种/哈希/可解析时间的照片, 按鸟种分组、
    时间排序, |Δt|≤CLUSTER_GAP_S 且汉距≤CLUSTER_HAM 连边(并查集),
    只返回 ≥2 张的簇(簇内按时间序)。"""
    by_sp: dict[str, list[tuple[float, dict]]] = {}
    for c in pool:
        ts = parse_ts(c.get("taken_at"))
        sp = c.get("species_code")
        ph = c.get("phash")
        if ts is None or not sp or not ph:
            continue
        by_sp.setdefault(str(sp), []).append((ts, c))
    clusters: list[list[dict]] = []
    for sp, items in by_sp.items():
        items.sort(key=lambda tc: (tc[0], int(tc[1]["id"])))
        parent = {int(c["id"]): int(c["id"]) for _, c in items}

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for i in range(len(items)):
            ts_i, c_i = items[i]
            for j in range(i + 1, len(items)):
                ts_j, c_j = items[j]
                if ts_j - ts_i > CLUSTER_GAP_S:
                    break               # 已按时间排序: 后面只会更远
                d = hamming(c_i.get("phash"), c_j.get("phash"))
                if d is not None and d <= CLUSTER_HAM:
                    ri, rj = find(int(c_i["id"])), find(int(c_j["id"]))
                    if ri != rj:
                        parent[max(ri, rj)] = min(ri, rj)
        groups: dict[int, list[dict]] = {}
        for _, c in items:
            groups.setdefault(find(int(c["id"])), []).append(c)
        for members in groups.values():
            if len(members) >= 2:
                clusters.append(members)
    return clusters


def plan_auto_cull(cands: list[dict], keep_ratio: float = DEFAULT_KEEP_RATIO,
                   reject_ratio: float = DEFAULT_REJECT_RATIO) -> dict:
    """候选照片 → {'tiers': {id: tier}, 'reasons': {id: reason},
    'stats': {tier: n}}。候选 dict 至少含 id + 门档/排序所需字段
    (species_code/taken_at/phash/aesthetic/sharpness/confidence/
    has_bird/rec_fail)。输入为空返回空结构。"""
    tiers: dict[int, str] = {}
    reasons: dict[int, str] = {}
    pool: list[dict] = []
    for c in (cands or []):
        try:
            cid = int(c["id"])
        except (KeyError, TypeError, ValueError):
            continue
        has_bird = bool(c.get("has_bird"))
        try:
            rec_fail = int(c.get("rec_fail") or 0)
        except (TypeError, ValueError):
            rec_fail = 0
        aes = c.get("aesthetic")
        sharp = c.get("sharpness")
        conf = c.get("confidence")
        # BT-CULL-001 四态表：无鸟记录时按 rec_fail 精确区分，不能布尔化。
        if not has_bird:
            if rec_fail >= 3:
                tier, reason = TIER_REJECT, "nobird"
            elif rec_fail in (1, 2):
                tier, reason = TIER_PENDING, "fail"
            else:
                tier, reason = TIER_PENDING, "unrecognized"
        elif conf is not None and float(conf) < LOW_CONF:
            tier, reason = TIER_PENDING, "low_conf"
        elif aes is None:
            tier, reason = TIER_PENDING, "no_aesthetic"
        elif sharp is None:
            tier, reason = TIER_PENDING, "no_sharp"
        elif float(aes) < GATE_TOPIQ:
            tier, reason = TIER_REJECT, "gate_aes"
        elif float(sharp) < GATE_SHARPNESS:
            tier, reason = TIER_REJECT, "gate_sharp"
        else:
            pool.append(c)      # 门档全过: 进 pool 按配额分档
            continue
        tiers[cid] = tier
        reasons[cid] = reason

    n = len(pool)
    if n:
        pct_sharp = _percentile([(int(c["id"]), float(c["sharpness"]))
                                 for c in pool])
        pct_aes = _percentile([(int(c["id"]), float(c["aesthetic"]))
                               for c in pool])
        q = {int(c["id"]): W_SHARP * pct_sharp[int(c["id"])]
             + W_TOPIQ * pct_aes[int(c["id"])]
             for c in pool}
        order = sorted(pool, key=lambda c: _sort_key(c, q))
        n_keep, n_rej = _quotas(n, keep_ratio, reject_ratio)
        for i, c in enumerate(order):
            cid = int(c["id"])
            if i < n_keep:
                tiers[cid], reasons[cid] = TIER_KEEP, "tier_keep"
            elif i >= n - n_rej:
                tiers[cid], reasons[cid] = TIER_REJECT, "tier_reject"
            else:
                tiers[cid], reasons[cid] = TIER_PENDING, "tier_pending"
        # 同姿态近重复: 每簇只留排序最优(代表保留原 tier), 其余不要
        for members in _pose_clusters(pool):
            best = min(members, key=lambda c: _sort_key(c, q))
            for c in members:
                if c is best:
                    continue
                cid = int(c["id"])
                tiers[cid] = TIER_REJECT
                reasons[cid] = "same_pose"

    stats = {TIER_KEEP: 0, TIER_PENDING: 0, TIER_REJECT: 0}
    for tier in tiers.values():
        stats[tier] += 1
    return {"tiers": tiers, "reasons": reasons, "stats": stats}
