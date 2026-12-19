# -*- coding: utf-8 -*-
"""过片自动预选(2026-12-19 重做): 不再做批内百分比配额, 改为与查重取舍
窗口(app/ui/dup_dialog.py)共用同一套查重分组与「建议保留」规则
(core/dup_rules.py), 只对重复照片给建议。纯逻辑模块: 不依赖 Qt、不写库,
便于单测; 界面在 ui/auto_cull_dialog。

规则(用户拍板):
· 候选 = 本次范围里 rating==0 且 pick=='' 且非视频且原图在本机的照片
  (is_candidate); 已有星级/人工标记的照片一律不碰、不出现在任何写入里。
· 分组与「建议保留」完全沿用查重取舍窗口: find_duplicates(similar_
  threshold=8) + load_duplicate_groups; 只处理组内候选 ≥2 张的组
  (find_candidate_groups), 恰 1 张候选的组跳过(计入 skipped, 留给查重
  取舍窗口)。
· 完全相同组(kind=exact): 建议保留 g["keep"](最早导入, 是候选才写),
  组内其余候选 → 建议不要(exact_dup); 只是建议, 用户点「应用」才写库。
· 画面相似组(kind=similar): 只建议保留一张(即 g["keep"], 星级>美学>
  拍摄时间), 组内其余照片不自动淘汰、不写任何标记。
· 组的「建议保留」那张不是候选时: 它已被标「不要」(pick=reject) → 整组
  不作任何建议, 列入请手动选择(keep_rejected); 否则(保留/待定/有星级)
  照常处理, 只是没有需要写「保留」的那张。
· 组的「建议保留」那张是候选但识别不到鸟 → 保留落不了库、其余标「不要」
  就没有依据: 整组列入请手动选择(keep_unrecognized), 零写入(exact 与
  similar 同)。
· similar 组所有候选都无星级且无美学分 → 建议没有依据, 整组列入请手动
  选择(no_scores), 不写任何标记; exact 组不依赖评分, 照常处理。
· 识别不到鸟(species_code 为空)的候选单列(unrecognized), 默认不处理,
  由用户在界面选择待定/不要; 绝不默认淘汰, plan 的自动写入集合里没有它。
· 不在任何被处理组里的独立候选不处理, 只计数量(singles)。
"""
from __future__ import annotations

# keep 写入原因: 完全相同组=最早导入 / 画面相似组=星级>美学>拍摄时间
REASON_EXACT_KEEP = "exact_earliest"
REASON_SIMILAR_KEEP = "similar_best"
# exact 组其余候选的「建议不要」原因
REASON_EXACT_DUP = "exact_dup"
# 请手动选择的原因: 建议保留那张已被标「不要」 / 建议保留那张识别不到鸟 /
# similar 组缺评分依据
WHY_KEEP_REJECTED = "keep_rejected"
WHY_KEEP_UNRECOGNIZED = "keep_unrecognized"
WHY_NO_SCORES = "no_scores"
# 识别不到鸟的照片按用户选择写入 pending/reject 时记的原因
REASON_UNREC = "unrecognized"


def is_candidate(row) -> bool:
    """候选口径(与对话框 _load_rows / 应用前复核共用同一份):
    rating==0 且 pick=='' 且非视频且原图在本机(missing==0)。"""
    return (int(row.get("rating") or 0) == 0
            and not (row.get("pick") or "")
            and not int(row.get("is_video") or 0)
            and not int(row.get("missing") or 0))


def find_candidate_groups(cand_ids: set, groups: list) -> dict:
    """把 load_duplicate_groups 的结果按候选集合筛选: 返回
    {"process": 组内候选 ≥2 张的组(原组 dict, 原样透传),
     "skip": 恰 1 张候选的组(跳过, 留给查重取舍窗口)}。
    0 张候选的组与本次范围无关, 不返回。"""
    process: list[dict] = []
    skip: list[dict] = []
    for g in (groups or []):
        n = sum(1 for p in (g.get("ids") or []) if int(p) in cand_ids)
        if n >= 2:
            process.append(g)
        elif n == 1:
            skip.append(g)
    return {"process": process, "skip": skip}


def plan_auto_cull(cands: dict, groups: list) -> dict:
    """候选照片 + 被处理的组(find_candidate_groups 的 process 列表) →
    预选计划(只是建议, 不写库):

    {"keep": {pid: reason},          # reason ∈ "exact_earliest"|"similar_best"
     "reject": {pid: reason},        # 自动原因 "exact_dup"
     "pending": {},                  # 预留给识别不到鸟的「待定」(界面按
                                     # 用户选择填, 这里恒为空)
     "manual": [{"ids": [...], "why": "keep_rejected"|      # 建议保留那张已被标「不要」
                                 "keep_unrecognized"|       # 建议保留那张识别不到鸟
                                 "no_scores"}],             # similar 组缺评分依据
     "unrecognized": [pid, ...],     # 识别不到鸟的候选(species_code 为空)
     "singles": int,                 # 不在任何被处理组里的候选数
     "groups": {"exact": int, "similar": int},   # 被处理的组数(含 manual)
     "skipped_groups": 0}            # 占位: 调用方用 find_candidate_groups
                                     # 的 skip 数覆盖(本函数只见被处理的组)

    cands: {pid: 候选行}, 行至少含 id/species_code/aesthetic(星级/标记
    字段可选——候选按口径已是 rating==0 且 pick==''); groups 的每组须有
    kind/ids/rows/keep(dup_rules.load_duplicate_groups 的产物), keep 的
    pick 从组行里读(它不是候选时用来区分 keep_rejected)。纯函数:
    同输入同输出, 不依赖 Qt, 不写库。"""
    keep: dict[int, str] = {}
    reject: dict[int, str] = {}
    manual: list[dict] = []
    # 识别不到鸟: species_code 为空的候选单列, 绝不进自动写入集合
    unrecognized = sorted(int(pid) for pid, c in (cands or {}).items()
                          if not (c.get("species_code") or ""))
    unrec_set = set(unrecognized)
    n_exact = n_sim = 0
    grouped: set[int] = set()

    for g in (groups or []):
        kind = g.get("kind")
        ids = [int(p) for p in (g.get("ids") or []) if int(p) in cands]
        if len(ids) < 2:            # 防御: 只处理 ≥2 候选的组
            continue
        grouped.update(ids)
        if kind == "exact":
            n_exact += 1
        else:
            n_sim += 1
        kp = int(g.get("keep") or 0)
        keep_row = (g.get("rows") or {}).get(kp) or {}
        keep_is_cand = kp in cands
        # 建议「保留」的那张不是候选: 已被标「不要」→ 整组不动, 请手动选;
        # 否则(保留/待定/有星级)照常处理, 只是没有需要写「保留」的那张。
        if not keep_is_cand and (keep_row.get("pick") or "") == "reject":
            manual.append({"ids": list(ids), "why": WHY_KEEP_REJECTED})
            continue
        # 建议「保留」的那张是候选但识别不到鸟: 保留落不了库, 其余再标
        # 「不要」就没有依据 → 整组转人工, 零写入(exact/similar 同)。
        if keep_is_cand and kp in unrec_set:
            manual.append({"ids": list(ids), "why": WHY_KEEP_UNRECOGNIZED})
            continue
        # similar 组候选全无星级无美学 → 没有依据, 请手动选择(exact 不看评分)
        if kind != "exact" and all(
                int(cands[p].get("rating") or 0) == 0
                and cands[p].get("aesthetic") is None for p in ids):
            manual.append({"ids": list(ids), "why": WHY_NO_SCORES})
            continue
        # 「保留」: 与查重取舍窗口同一张(g["keep"]), 是候选才写
        if keep_is_cand:
            keep[kp] = REASON_EXACT_KEEP if kind == "exact" \
                else REASON_SIMILAR_KEEP
        if kind == "exact":
            # 其余候选 → 建议不要(识别不到鸟的不自动淘汰)
            for p in ids:
                if p != kp and p not in unrec_set:
                    reject[p] = REASON_EXACT_DUP
        # similar 组其余照片不自动淘汰、不写任何标记

    singles = sum(1 for pid in cands
                  if pid not in grouped and int(pid) not in unrec_set)
    return {"keep": keep, "reject": reject, "pending": {},
            "manual": manual, "unrecognized": unrecognized,
            "singles": singles,
            "groups": {"exact": n_exact, "similar": n_sim},
            "skipped_groups": 0}
