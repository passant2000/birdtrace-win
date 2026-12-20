# -*- coding: utf-8 -*-
"""自动预选验证(2026-12-19 重做 + 第 11 项已评价照片预选): 纯逻辑层
自测, 不启动界面(UI 层另见 tools/verify_auto_cull_dialog.py, 真实窗口)。覆盖:
· is_candidate 口径(第 11 项扩展): 非视频/原图在本机/未标「不要」的照片
  都是候选——已评星(rating>0)与人工 keep/pending 标记也参与; 已 reject
  绝不重新进入候选; is_auto_writable 只允许 pick=='' 的候选被自动写入;
· find_candidate_groups: 组内候选 ≥2 处理 / 恰 1 跳过 / 0 丢弃; 已评星
  成员计入候选; 已 reject 成员不计入候选;
· plan_auto_cull: exact 组建议保留=最早导入(added_at 最小, 并列取小 id)
  且其余可写候选进 reject(exact_dup); similar 组只给一张 keep(星级>美学>
  拍摄时间的优先级各至少一例)、其余候选不出现在任何写入集合; keep 已被
  标 reject → manual(keep_rejected) 且整组零写入; keep 是人工 keep/pending
  候选 → 不覆盖、不写保留、其余可写候选照常; 组内人工已标 keep/pending
  的候选不被建议不要覆盖; 人工星级不改(plan 不产出 rating 写入);
  similar 组候选全无星级无美学 → manual(no_scores); 有已评星成员则不再
  no_scores; exact 组全无评分照常; 识别不到鸟 → unrecognized 且没有任何
  自动写入(即使有星级); 单张候选 → singles 计数零写入; 确定性(乱序两次
  一致); 自动建议只产出 pick 集合、源码不调用删除/评分写入等接口;
· 与真实查重管线的一致性: 临时库上 find_duplicates + load_duplicate_
  groups + find_candidate_groups + plan 的 keep 与 dup_rules.suggest_keep
  同一张; 已评星/人工标记的候选参与建议但原星级/原人工 pick 原样,
  已 reject 不在候选、不在任何写入;
· 纯函数: 模块不 import Qt(源码无 PySide6); 不写库(只读检查);
· MarkUndo: push_pick(label=「自动预选」) 整批一步撤销还原。

自包含: 临时库放 data/_accept/auto_cull_lib, 结束整个删除。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_auto_cull.py
"""
from __future__ import annotations

import random
import shutil
import sys
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_accept" / "auto_cull_lib"
FAILED = {"v": False, "n": 0}


def check(cond, msg):
    FAILED["n"] += 1
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


# ---------- 组/候选构造助手(字段口径与 dup_rules / 对话框一致) ----------
def cand(i, species="SP", aes=None, rating=0, pick=""):
    """候选行(对话框 _cands() 的键; 候选按口径 rating==0 且 pick=='')。"""
    return {"id": i, "species_code": species, "taken_at": None,
            "phash": None, "aesthetic": aes, "sharpness": None,
            "confidence": 0.9, "has_bird": bool(species), "rec_fail": 0,
            "rating": rating, "pick": pick}


def row(i, rating=0, pick="", aes=None, taken_at="", added_at=""):
    """组行(dup_rules.load_photo_rows 的键子集, suggest_key 所需)。"""
    return {"id": i, "rating": rating, "pick": pick, "aesthetic": aes,
            "taken_at": taken_at, "added_at": added_at, "path": f"p{i}.jpg",
            "file_hash": f"h{i}"}


def sim_group(ids, rows):
    """画面相似组: keep 交给共用的 dup_rules.suggest_keep(与查重取舍窗口
    同一张, 不另算)。"""
    from app.core.dup_rules import suggest_keep
    g = {"kind": "similar", "ids": list(ids), "rows": rows,
         "ts": max((rows[p]["taken_at"] or "") for p in ids),
         "key": tuple(ids)}
    g["keep"] = suggest_keep(g)
    return g


def exact_group(ids, rows):
    from app.core.dup_rules import suggest_keep
    g = {"kind": "exact", "ids": list(ids), "rows": rows,
         "ts": max((rows[p]["taken_at"] or "") for p in ids),
         "key": tuple(ids)}
    g["keep"] = suggest_keep(g)
    return g


def written_ids(plan):
    """所有自动写入集合(keep/reject/pending)里的 pid; manual/unrecognized
    不算写入。"""
    return (set(plan["keep"]) | set(plan["reject"]) | set(plan["pending"]))


# ---------- [A] is_candidate / find_candidate_groups ----------
def test_candidate_filter():
    from app.core.auto_cull import (find_candidate_groups, is_auto_writable,
                                    is_candidate)

    print("[A] is_candidate 口径(第 11 项) / is_auto_writable / 组筛选")
    check(is_candidate({"rating": 0, "pick": "", "is_video": 0,
                        "missing": 0}), "全空的行是候选")
    check(is_candidate({"rating": 3, "pick": "", "is_video": 0,
                        "missing": 0}),
          "已有星级 → 仍参与候选(第 11 项扩展)")
    check(is_candidate({"rating": 0, "pick": "keep", "is_video": 0,
                        "missing": 0}), "人工保留标记 → 参与候选(不覆盖)")
    check(is_candidate({"rating": 0, "pick": "pending", "is_video": 0,
                        "missing": 0}), "人工待定标记 → 参与候选(不覆盖)")
    check(not is_candidate({"rating": 0, "pick": "reject", "is_video": 0,
                            "missing": 0}), "已标「不要」→ 不是候选")
    check(not is_candidate({"rating": 4, "pick": "reject", "is_video": 0,
                            "missing": 0}),
          "已评星但标「不要」→ 不得重新进入候选")
    check(not is_candidate({"rating": 0, "pick": "", "is_video": 1,
                            "missing": 0}), "视频 → 不是候选")
    check(not is_candidate({"rating": 0, "pick": "", "is_video": 0,
                            "missing": 1}), "原图不在本机 → 不是候选")
    check(not is_candidate({"rating": 3, "pick": "keep", "is_video": 1,
                            "missing": 0}), "视频即使有星级/标记也不是候选")
    check(is_candidate({"rating": None, "pick": None, "is_video": None,
                        "missing": None}), "NULL 字段按 0/'' 处理")

    check(is_auto_writable({"rating": 3, "pick": "", "is_video": 0,
                            "missing": 0}), "已评星且 pick 为空 → 可自动写")
    check(not is_auto_writable({"rating": 3, "pick": "keep", "is_video": 0,
                                "missing": 0}), "人工保留 → 不可自动写")
    check(not is_auto_writable({"rating": 0, "pick": "pending",
                                "is_video": 0, "missing": 0}),
          "人工待定 → 不可自动写")
    check(not is_auto_writable({"rating": 0, "pick": "reject",
                                "is_video": 0, "missing": 0}),
          "已标不要 → 不可自动写")

    g3 = exact_group([1, 2, 3], {1: row(1), 2: row(2), 3: row(3)})
    # 8 有星级但 pick='' → 第 11 项起计入候选, 与 7 共 2 张 → process
    g1 = exact_group([7, 8], {7: row(7), 8: row(8, rating=4)})
    # 11 已被标「不要」→ 不是候选, 只剩 10 一张 → skip
    g_skip = exact_group([10, 11], {10: row(10),
                                    11: row(11, pick="reject")})
    g0 = exact_group([9, 12], {9: row(9), 12: row(12)})          # 0 候选
    picked = find_candidate_groups({1, 2, 7, 8, 10}, [g3, g1, g_skip,
                                                      g0])
    check([g["key"] for g in picked["process"]] == [g3["key"], g1["key"]],
          "候选 ≥2 的组进 process(已评星成员计入候选)")
    check([g["key"] for g in picked["skip"]] == [g_skip["key"]],
          "恰 1 候选的组进 skip(已 reject 不计入候选, 留给查重取舍)")
    check(g0 not in picked["process"] and g0 not in picked["skip"],
          "0 候选的组不返回")
    check(all(g is g3 or g is g1 or g is g_skip
              for g in picked["process"] + picked["skip"]),
          "原组 dict 原样透传(不改组)")
    check(find_candidate_groups(set(), [g3]) == {"process": [], "skip": []},
          "空候选集 → 全部不返回")


# ---------- [B] plan_auto_cull 规则 ----------
def test_plan_exact():
    from app.core.auto_cull import (REASON_EXACT_DUP, REASON_EXACT_KEEP,
                                    plan_auto_cull)

    print("[B1] exact 组: 保留=最早导入, 其余候选建议不要")
    # added_at 不同: 最早导入的保留
    rows = {1: row(1, added_at="2026-12-03 09:00:00"),
            2: row(2, added_at="2026-12-01 09:00:00"),
            3: row(3, added_at="2026-12-02 09:00:00")}
    g = exact_group([1, 2, 3], rows)
    check(g["keep"] == 2, "组建议保留=added_at 最小(最早导入)")
    cands = {1: cand(1), 2: cand(2), 3: cand(3)}
    p = plan_auto_cull(cands, [g])
    check(p["keep"] == {2: REASON_EXACT_KEEP},
          f"keep 写入={p['keep']} (reason exact_earliest)")
    check(p["reject"] == {1: REASON_EXACT_DUP, 3: REASON_EXACT_DUP},
          f"其余候选进 reject/exact_dup (got {p['reject']})")
    check(p["pending"] == {} and p["manual"] == [] and
          p["unrecognized"] == [], "exact 组无 pending/manual/unrecognized")
    check(p["groups"] == {"exact": 1, "similar": 0}, "组计数 exact=1")
    check(p["singles"] == 0 and p["skipped_groups"] == 0, "无单张无跳过")

    # added_at 并列 → 小 id
    rows = {5: row(5, added_at="2026-12-01 09:00:00"),
            4: row(4, added_at="2026-12-01 09:00:00")}
    g = exact_group([5, 4], rows)
    check(g["keep"] == 4, "added_at 并列 → 建议保留=小 id")
    p = plan_auto_cull({4: cand(4), 5: cand(5)}, [g])
    check(p["keep"] == {4: REASON_EXACT_KEEP} and
          p["reject"] == {5: REASON_EXACT_DUP}, "并列时 keep=小 id, 其余不要")

    # exact 组全无评分(也无美学) → 照常处理(不依赖评分)
    rows = {1: row(1, aes=None), 2: row(2, aes=None), 3: row(3, aes=None)}
    g = exact_group([1, 2, 3], rows)
    p = plan_auto_cull({1: cand(1, aes=None), 2: cand(2, aes=None),
                        3: cand(3, aes=None)}, [g])
    check(len(p["keep"]) == 1 and len(p["reject"]) == 2
          and p["manual"] == [],
          f"exact 全无评分照常 keep+reject (got keep={p['keep']} "
          f"reject={p['reject']} manual={p['manual']})")

    # 第 11 项: 已评星成员参与 exact 组(最早导入的已评星照建议保留;
    # 其余已评星候选建议不要); plan 不产出 rating 写入、原星级不改
    rows = {1: row(1, rating=3, added_at="2026-12-01 09:00:00"),
            2: row(2, added_at="2026-12-02 09:00:00"),
            3: row(3, rating=2, added_at="2026-12-03 09:00:00")}
    g = exact_group([1, 2, 3], rows)
    cands = {1: cand(1, rating=3), 2: cand(2), 3: cand(3, rating=2)}
    p = plan_auto_cull(cands, [g])
    check(p["keep"] == {1: REASON_EXACT_KEEP}
          and p["reject"] == {2: REASON_EXACT_DUP, 3: REASON_EXACT_DUP},
          f"已评星候选参与 exact 建议 (got keep={p['keep']} "
          f"reject={p['reject']})")
    check("rating" not in p and "ratings" not in p,
          "plan 只有 pick 建议集合, 没有 rating 写入(原人工星级不改)")


def test_plan_similar():
    from app.core.auto_cull import (REASON_SIMILAR_KEEP, plan_auto_cull)

    print("[B2] similar 组: 只一张 keep(星级>美学>拍摄时间), 其余零写入")
    # ① 星级优先: 3★ 的那张是建议保留(第 11 项: 已评星也是候选 → 写入)
    rows = {1: row(1, rating=0, aes=9.0, taken_at="2026-12-01 08:00:00"),
            2: row(2, rating=3, aes=1.0, taken_at="2026-12-01 08:05:00"),
            3: row(3, rating=0, aes=9.0, taken_at="2026-12-01 08:02:00")}
    g = sim_group([1, 2, 3], rows)
    check(g["keep"] == 2, "星级优先: 组建议保留=3★ 那张")
    cands = {1: cand(1, aes=9.0), 2: cand(2, aes=1.0, rating=3),
             3: cand(3, aes=9.0)}       # 第 11 项: 已评星照片参与候选
    p = plan_auto_cull(cands, [g])
    check(p["keep"] == {2: REASON_SIMILAR_KEEP},
          f"已评星候选被建议保留 (got {p['keep']})")
    check(written_ids(p) == {2},
          "其余候选不出现在任何写入集合(不自动淘汰)")
    check(p["groups"] == {"exact": 0, "similar": 1} and p["manual"] == [],
          "similar 组计数=1, 无 manual")

    # ② 美学优先: 星级并列(全 0), 美学高者保留(是候选 → 写入)
    rows = {1: row(1, aes=6.0, taken_at="2026-12-01 08:00:00"),
            2: row(2, aes=8.5, taken_at="2026-12-01 08:01:00"),
            3: row(3, aes=7.0, taken_at="2026-12-01 07:00:00")}
    g = sim_group([1, 2, 3], rows)
    check(g["keep"] == 2, "美学优先: 组建议保留=美学最高")
    cands = {1: cand(1, aes=6.0), 2: cand(2, aes=8.5), 3: cand(3, aes=7.0)}
    p = plan_auto_cull(cands, [g])
    check(p["keep"] == {2: REASON_SIMILAR_KEEP},
          f"keep 写入={p['keep']} (reason similar_best)")
    check(written_ids(p) == {2},
          "其余候选不出现在任何写入集合(不自动淘汰)")
    check(p["groups"] == {"exact": 0, "similar": 1}, "组计数 similar=1")

    # ③ 拍摄时间优先: 星级/美学并列, 拍摄最早者保留
    aes = 7.5
    rows = {1: row(1, aes=aes, taken_at="2026-12-01 09:00:00"),
            2: row(2, aes=aes, taken_at="2026-12-01 08:00:00"),
            3: row(3, aes=aes, taken_at="2026-12-01 10:00:00")}
    g = sim_group([1, 2, 3], rows)
    check(g["keep"] == 2, "时间优先: 组建议保留=拍摄最早")
    cands = {1: cand(1, aes=aes), 2: cand(2, aes=aes), 3: cand(3, aes=aes)}
    p = plan_auto_cull(cands, [g])
    check(p["keep"] == {2: REASON_SIMILAR_KEEP} and written_ids(p) == {2},
          "时间优先: keep=拍摄最早, 其余候选零写入")

    # ④ similar 组里人工已标 keep/pending 的候选: 参与分组但不被覆盖
    rows = {1: row(1, aes=6.0, pick="keep"),
            2: row(2, aes=9.0),
            3: row(3, aes=8.0, pick="pending")}
    g = sim_group([1, 2, 3], rows)
    cands = {1: cand(1, aes=6.0, pick="keep"), 2: cand(2, aes=9.0),
             3: cand(3, aes=8.0, pick="pending")}
    p = plan_auto_cull(cands, [g])
    check(g["keep"] == 2 and p["keep"] == {2: REASON_SIMILAR_KEEP}
          and written_ids(p) == {2},
          f"人工 keep/pending 候选不被覆盖 (got keep={p['keep']} "
          f"written={written_ids(p)})")
    check(p["manual"] == [], "人工标记候选照常处理不转 manual")


def test_plan_keep_not_candidate():
    from app.core.auto_cull import (REASON_EXACT_DUP, WHY_KEEP_REJECTED,
                                    plan_auto_cull)

    print("[B3] keep 被标不要 → 改选替代候选; 全不要才 keep_rejected; "
          "人工 keep/pending → 不覆盖")
    # RC4 #5b: exact 组建议保留(最早导入)已被标「不要」→ 排除后按同一
    # 排序规则改选替代候选(2), 只把其余未标记候选(3)建议不要;
    # 已被标 reject 的 1 绝不被覆盖。
    rows = {1: row(1, added_at="2026-12-01 09:00:00", pick="reject"),
            2: row(2, added_at="2026-12-02 09:00:00"),
            3: row(3, added_at="2026-12-03 09:00:00")}
    g = exact_group([1, 2, 3], rows)
    check(g["keep"] == 2, "建议保留排除已标不要后改选替代候选(2)")
    cands = {2: cand(2), 3: cand(3)}     # 1 已标记 reject, 不是候选
    p = plan_auto_cull(cands, [g])
    check(p["manual"] == [] and p["keep"] == {2: "exact_earliest"}
          and p["reject"] == {3: "exact_dup"},
          f"替代候选 2 建议保留, 3 建议不要(1 不写入) (got keep={p['keep']} "
          f"reject={p['reject']} manual={p['manual']})")
    check(1 not in written_ids(p), "已标不要的 1 不在任何自动写入集合")
    check(p["groups"] == {"exact": 1, "similar": 0},
          "替代候选组计入被处理组数")

    # 全部已标「不要」→ 没有可替代候选, 整组零写入 manual(keep_rejected)
    rows_rej = {1: row(1, pick="reject", added_at="2026-12-01 09:00:00"),
                2: row(2, pick="reject", added_at="2026-12-02 09:00:00"),
                3: row(3, pick="reject", added_at="2026-12-03 09:00:00")}
    g_rej = exact_group([1, 2, 3], rows_rej)
    p_rej = plan_auto_cull(
        {2: cand(2, pick="reject"), 3: cand(3, pick="reject")}, [g_rej])
    check(p_rej["manual"] == [{"ids": [2, 3], "why": WHY_KEEP_REJECTED}]
          and not written_ids(p_rej),
          f"全组已标不要 → manual(keep_rejected) 零写入 (got {p_rej['manual']})")

    # similar 组同样: 建议保留(美学最高)被标不要 → 改选替代候选
    rows = {1: row(1, pick="reject", aes=9.0),
            2: row(2, aes=8.0), 3: row(3, aes=7.0)}
    g = sim_group([1, 2, 3], rows)
    check(g["keep"] == 2,
          "similar: 美学最高者被标不要 → 排除后改选美学次高(2)")
    p = plan_auto_cull({2: cand(2, aes=8.0), 3: cand(3, aes=7.0)}, [g])
    check(p["manual"] == [] and p["keep"] == {2: "similar_best"}
          and p["reject"] == {} and 1 not in written_ids(p),
          f"similar 替代候选 2 建议保留, 不写 reject/不覆盖 1 "
          f"(got keep={p['keep']} reject={p['reject']})")

    # 第 11 项: keep 是已评星候选但已有人工 pick='keep' → 不覆盖, 也不写
    # 保留; 其余空 pick 的候选照常建议不要
    rows = {1: row(1, rating=4, pick="keep",
                   added_at="2026-12-01 09:00:00"),
            2: row(2, added_at="2026-12-02 09:00:00"),
            3: row(3, added_at="2026-12-03 09:00:00")}
    g = exact_group([1, 2, 3], rows)
    check(g["keep"] == 1, "建议保留=最早导入(已评星且人工保留)")
    p = plan_auto_cull({1: cand(1, rating=4, pick="keep"), 2: cand(2),
                        3: cand(3)}, [g])
    check(p["keep"] == {} and p["reject"] == {2: REASON_EXACT_DUP,
                                              3: REASON_EXACT_DUP}
          and p["manual"] == [],
          f"keep 人工保留 → 不覆盖不写保留, 其余空 pick 候选建议不要 "
          f"(got keep={p['keep']} reject={p['reject']} manual={p['manual']})")

    # keep 人工待定 → 同样不覆盖, 其余空 pick 候选建议不要
    rows = {1: row(1, rating=2, pick="pending",
                   added_at="2026-12-01 09:00:00"),
            2: row(2, added_at="2026-12-02 09:00:00")}
    g = exact_group([1, 2], rows)
    p = plan_auto_cull({1: cand(1, rating=2, pick="pending"),
                        2: cand(2)}, [g])
    check(p["keep"] == {} and p["reject"] == {2: REASON_EXACT_DUP},
          f"keep 人工待定 → 不覆盖, 其余建议不要 (got {p['keep']}/"
          f"{p['reject']})")

    # exact 组里非 keep 的成员已有人工 keep/pending → 不被建议不要覆盖
    rows = {1: row(1, added_at="2026-12-01 09:00:00"),
            2: row(2, pick="pending", added_at="2026-12-02 09:00:00"),
            3: row(3, pick="keep", added_at="2026-12-03 09:00:00"),
            4: row(4, rating=3, added_at="2026-12-04 09:00:00")}
    g = exact_group([1, 2, 3, 4], rows)
    p = plan_auto_cull({1: cand(1), 2: cand(2, pick="pending"),
                        3: cand(3, pick="keep"), 4: cand(4, rating=3)}, [g])
    check(g["keep"] == 1 and p["keep"] == {1: "exact_earliest"}
          and p["reject"] == {4: REASON_EXACT_DUP},
          f"人工 keep/pending 成员不被建议不要 (got keep={p['keep']} "
          f"reject={p['reject']})")

    # similar 组 keep 已有人工保留标记 → 不写保留, 其余不动
    rows = {1: row(1, pick="keep", aes=9.0), 2: row(2, aes=8.0)}
    g = sim_group([1, 2], rows)
    p = plan_auto_cull({1: cand(1, aes=9.0, pick="keep"),
                        2: cand(2, aes=8.0)}, [g])
    check(g["keep"] == 1 and p["keep"] == {} and p["reject"] == {}
          and p["manual"] == [],
          "keep 已被标保留 → 照常处理(无需写保留), similar 其余不动")


def test_plan_keep_out_of_scope_fallback():
    """建议保留在操作范围外(过片/日期范围之外) → 在范围内按同一排序键
    改选「范围内最佳」作建议保留(范围外只作上下文、不被修改)。"""
    from app.core.auto_cull import (REASON_EXACT_KEEP,
                                     REASON_SIMILAR_KEEP, plan_auto_cull)

    print("[B2b] 建议保留在操作范围外: 范围内改选最佳(不转人工)")
    rows = {1: row(1, rating=5, aes=9.0, taken_at="2026-12-01 08:00:00"),
            2: row(2, rating=0, aes=9.0, taken_at="2026-12-01 08:01:00"),
            3: row(3, rating=0, aes=8.0, taken_at="2026-12-01 08:02:00"),
            4: row(4, rating=0, aes=6.0, taken_at="2026-12-01 08:03:00")}
    g = sim_group([1, 2, 3, 4], rows)
    check(g["keep"] == 1, "全局建议保留=1(5星, 范围外)")
    g["scope_ids"] = [3, 4]
    cands = {3: cand(3, aes=8.0), 4: cand(4, aes=6.0)}
    p = plan_auto_cull(cands, [g])
    check(p["keep"] == {3: REASON_SIMILAR_KEEP},
          f"范围内改选最佳作建议保留 (got {p['keep']})")
    check(p["manual"] == [], f"范围内有候选→不转人工 (manual={p['manual']})")
    check(written_ids(p) == {3},
          "范围外照片不在任何写入集合(只作比较上下文)")

    # exact 组: 全局 keep(最早导入)在范围外 → 范围内最早导入那张保留,
    # 其余范围内可写候选标不要(完全相同组语义不变)
    rows2 = {1: row(1, added_at="2026-12-01 08:00:00"),
             2: row(2, added_at="2026-12-01 09:00:00"),
             3: row(3, added_at="2026-12-01 10:00:00")}
    g2 = exact_group([1, 2, 3], rows2)
    check(g2["keep"] == 1, "exact 全局建议保留=最早导入(范围外)")
    g2["scope_ids"] = [2, 3]
    cands2 = {2: cand(2), 3: cand(3)}
    p2 = plan_auto_cull(cands2, [g2])
    check(p2["keep"] == {2: REASON_EXACT_KEEP},
          f"exact 范围内改选最早导入保留 (got {p2['keep']})")
    check(p2["reject"] == {3: "exact_dup"},
          f"exact 其余范围内候选标不要 (got {p2['reject']})")
    check(p2["manual"] == [], "exact 范围内有候选→不转人工")


def test_plan_manual_no_scores():
    from app.core.auto_cull import WHY_NO_SCORES, plan_auto_cull

    print("[B4] similar 全无星级无美学 → no_scores; 有一个有分 → 照常")
    rows = {1: row(1, aes=None), 2: row(2, aes=None), 3: row(3, aes=None)}
    g = sim_group([1, 2, 3], rows)
    cands = {1: cand(1, aes=None), 2: cand(2, aes=None),
             3: cand(3, aes=None)}
    p = plan_auto_cull(cands, [g])
    check(p["manual"] == [{"ids": [1, 2, 3], "why": WHY_NO_SCORES}],
          f"similar 全无星级无美学 → manual(no_scores) (got {p['manual']})")
    check(not written_ids(p), "no_scores 组零写入")
    # 有一个候选带美学分 → 建议有依据, 照常只留一张
    cands2 = {1: cand(1, aes=6.0), 2: cand(2, aes=None),
              3: cand(3, aes=None)}
    p2 = plan_auto_cull(cands2, [g])
    check(p2["manual"] == [] and len(p2["keep"]) == 1
          and written_ids(p2) == set(p2["keep"]),
          "有一个候选有美学分 → 照常只建议保留一张")
    # 第 11 项: 组内有已评星候选(有星级) → 同样有依据, 不再 no_scores
    rows_r = {1: row(1, rating=3, aes=None), 2: row(2, aes=None),
              3: row(3, aes=None)}
    g_r = sim_group([1, 2, 3], rows_r)
    cands_r = {1: cand(1, rating=3, aes=None), 2: cand(2, aes=None),
               3: cand(3, aes=None)}
    p_r = plan_auto_cull(cands_r, [g_r])
    check(g_r["keep"] == 1 and p_r["manual"] == []
          and p_r["keep"] == {1: "similar_best"},
          f"已评星候选提供评分依据 → 照常建议保留 (got keep={p_r['keep']} "
          f"manual={p_r['manual']})")
    # exact 组不受 no_scores 影响(见 B1 末例), 这里只确认组计数口径
    p3 = plan_auto_cull(cands, [])
    check(p3["manual"] == [] and p3["groups"] == {"exact": 0, "similar": 0}
          and p3["singles"] == 3 and not written_ids(p3),
          "空组列表 → 全部计 singles, 零写入")


def test_plan_unrecognized_and_singles():
    from app.core.auto_cull import (REASON_EXACT_DUP, WHY_KEEP_UNRECOGNIZED,
                                    plan_auto_cull)

    print("[B5] 识别不到鸟 → unrecognized 零自动写入; 单张 → singles")
    # 单张候选(不在任何组)
    p = plan_auto_cull({9: cand(9)}, [])
    check(p["singles"] == 1 and not written_ids(p),
          "单张候选 → singles=1, 零写入")
    # 识别不到鸟: 单列, 任何情况下不进自动写入
    # (keep=最早导入那张是已识别的, 其余候选里 1 张识别不到鸟)
    cands = {1: cand(1, species="SP"), 2: cand(2, species="SP"),
             3: cand(3, species="")}
    rows = {1: row(1), 2: row(2), 3: row(3)}
    g = exact_group([1, 2, 3], rows)
    check(g["keep"] == 1, "exact 组建议保留=小 id(已识别那张)")
    p = plan_auto_cull(cands, [g])
    check(p["unrecognized"] == [3], f"识别不到鸟单列 (got {p['unrecognized']})")
    check(3 not in written_ids(p),
          "识别不到鸟的照片不在任何自动写入里(不默认淘汰)")
    check(p["pending"] == {}, "pending 留空(由界面按用户选择填)")
    # 组内其余已识别候选照常进 reject
    check(p["reject"] == {2: REASON_EXACT_DUP},
          f"已识别的其余候选仍建议不要, 识别不到鸟那张不进 reject "
          f"(got {p['reject']})")
    # keep 恰好是识别不到鸟的那张(候选) → 整组转人工, 零写入(2026-12-19 续修)
    rows2 = {1: row(1, added_at="2026-12-01 09:00:00"),
             2: row(2, added_at="2026-12-02 09:00:00")}
    g2 = exact_group([1, 2], rows2)
    check(g2["keep"] == 1, "最早导入=识别不到鸟那张")
    p2 = plan_auto_cull({1: cand(1, species=""), 2: cand(2)}, [g2])
    check(p2["manual"] == [{"ids": [1, 2], "why": WHY_KEEP_UNRECOGNIZED}]
          and not written_ids(p2) and p2["unrecognized"] == [1],
          f"exact: keep 是候选但识别不到鸟 → 整组 manual(keep_unrecognized) "
          f"零写入 (got {p2['manual']}/{p2['reject']})")
    # similar 同: 建议保留那张识别不到鸟 → 整组 manual 零写入
    rows3 = {1: row(1, aes=9.0), 2: row(2, aes=8.0)}
    g3 = sim_group([1, 2], rows3)
    check(g3["keep"] == 1, "similar 建议保留=美学最高(识别不到鸟那张)")
    p4 = plan_auto_cull({1: cand(1, species="", aes=9.0),
                         2: cand(2, aes=8.0)}, [g3])
    check(p4["manual"] == [{"ids": [1, 2], "why": WHY_KEEP_UNRECOGNIZED}]
          and not written_ids(p4),
          f"similar: keep 是候选但识别不到鸟 → 整组 manual 零写入 "
          f"(got {p4['manual']})")
    # 组内全是识别不到鸟(keep 也是) → 同样整组 manual, 不默认淘汰
    p6 = plan_auto_cull({1: cand(1, species=""), 2: cand(2, species="")},
                        [g2])
    check(p6["manual"] == [{"ids": [1, 2], "why": WHY_KEEP_UNRECOGNIZED}]
          and not written_ids(p6) and p6["unrecognized"] == [1, 2],
          "exact 全组识别不到鸟 → 整组 manual 零写入")
    # 识别不到鸟 + 不在组里 → 计 unrecognized, 不计 singles
    p3 = plan_auto_cull({5: cand(5, species="")}, [])
    check(p3["unrecognized"] == [5] and p3["singles"] == 0
          and not written_ids(p3),
          "识别不到鸟的单张计 unrecognized, 不计 singles")
    # 第 11 项: 已评星但识别不到鸟 → 仍单列 unrecognized, 零自动写入
    p5 = plan_auto_cull({6: cand(6, species="", rating=4),
                         7: cand(7, species="", pick="keep")}, [])
    check(p5["unrecognized"] == [6, 7] and not written_ids(p5),
          "已评星/人工标记的识别不到鸟仍单列且零自动写入")


def test_plan_misc():
    from app.core.auto_cull import plan_auto_cull

    print("[B6] 确定性 / manual ids / 空输入")
    cands = {1: cand(1, aes=6.0), 2: cand(2, aes=None), 3: cand(3, aes=7.0)}
    rows = {1: row(1, aes=6.0, taken_at="2026-12-01 08:00:00"),
            2: row(2, aes=None, taken_at="2026-12-01 08:01:00"),
            3: row(3, aes=7.0, taken_at="2026-12-01 08:02:00")}
    g = sim_group([1, 2, 3], rows)
    g2 = exact_group([4, 5], {4: row(4), 5: row(5)})
    cands[4], cands[5] = cand(4), cand(5)
    base = plan_auto_cull(cands, [g, g2])
    rng = random.Random(11)
    keys = list(cands)
    ok = True
    for _ in range(3):
        shuffled = dict(rng.sample(list(cands.items()), len(cands)))
        p = plan_auto_cull(shuffled, [g2, g])     # 组序也乱
        ok = ok and p == base
    check(ok, "乱序输入多次计算结果一致(确定性)")
    # manual ids = 组内候选(不含已处理过的非候选); 全部已标不要才转 manual
    from app.core.auto_cull import WHY_KEEP_REJECTED
    rows = {1: row(1, pick="reject", added_at="2026-12-01 09:00:00"),
            2: row(2, pick="reject", added_at="2026-12-02 09:00:00"),
            3: row(3, pick="reject", added_at="2026-12-03 09:00:00")}
    g = exact_group([1, 2, 3], rows)
    p = plan_auto_cull({2: cand(2, pick="reject"),
                        3: cand(3, pick="reject")}, [g])
    check(p["manual"] and p["manual"][0]["ids"] == [2, 3]
          and p["manual"][0]["why"] == WHY_KEEP_REJECTED,
          "manual ids=该组的候选清单")
    # 空输入
    empty = plan_auto_cull({}, [])
    check(empty["keep"] == {} and empty["reject"] == {}
          and empty["pending"] == {} and empty["manual"] == []
          and empty["unrecognized"] == [] and empty["singles"] == 0
          and empty["groups"] == {"exact": 0, "similar": 0},
          "空输入 → 空结构")


# ---------- [C] 真实库管线一致性 ----------
def test_fixture_pipeline():
    from PIL import Image
    import app.media as media
    from app.core.auto_cull import (REASON_EXACT_DUP, REASON_EXACT_KEEP,
                                    REASON_SIMILAR_KEEP, find_candidate_groups,
                                    is_candidate, plan_auto_cull)
    from app.core.dup_rules import load_duplicate_groups
    from app.db import Library

    print("[C] 临时库: find_duplicates→load_duplicate_groups→plan 一致")
    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR, ignore_errors=True)
        if LIB_DIR.exists():
            time.sleep(0.5)
            shutil.rmtree(LIB_DIR, ignore_errors=True)
    LIB_DIR.mkdir(parents=True)
    lib = Library(LIB_DIR)
    try:
        lib.fill_species()
        lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
        bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
        code = lib.conn.execute(
            "SELECT code FROM species LIMIT 1").fetchone()["code"]

        seq = [0]

        def make(name, draw):
            seq[0] += 1
            p = LIB_DIR / f"{name}_{seq[0]}.jpg"
            draw().save(p, "JPEG", quality=92)
            return p

        def blue():
            from PIL import ImageDraw
            im = Image.new("RGB", (400, 300), (40, 90, 180))
            ImageDraw.Draw(im).ellipse([150, 90, 260, 200], fill=(240, 200, 60))
            return im

        def green(shift=0):
            from PIL import ImageDraw
            im = Image.new("RGB", (400, 300), (30, 120, 60))
            ImageDraw.Draw(im).rectangle([120 + shift, 100, 280 + shift, 220],
                                         fill=(220, 90, 60))
            return im

        def gray(shift=0):
            from PIL import ImageDraw
            im = Image.new("RGB", (400, 300), (120, 120, 128))
            ImageDraw.Draw(im).ellipse([60 + shift, 60, 340 + shift, 240],
                                       fill=(30, 30, 34))
            return im

        def add(path, dt=None, phash=None, aes=None, code_=code):
            pid = lib.add_photo(str(path), media.file_hash(path),
                                path.stat().st_size, path.stat().st_mtime,
                                400, 300, bid)
            if dt:
                lib.conn.execute(
                    "INSERT OR REPLACE INTO exif(photo_id, dt_original) "
                    "VALUES(?,?)", (pid, dt))
            if code_:
                lib.add_records(pid, [{"species_code": code_,
                                       "confidence": 0.9}])
            if phash:
                lib.conn.execute("UPDATE photos SET phash=? WHERE id=?",
                                 (phash, pid))
            if aes is not None:
                lib.set_aesthetic(pid, aes)
            return pid

        # exact 组: 同内容三份(路径不同、字节相同 → 同 file_hash;
        # 最早导入的 ex_a 保留)
        src = make("ex", blue)
        pids = {}
        copies = [src]
        for suf in ("b", "c"):
            cp = LIB_DIR / f"ex_copy_{suf}.jpg"
            shutil.copyfile(src, cp)
            copies.append(cp)
        for name, path, added in (("ex_a", copies[0],
                                   "2026-12-01 08:00:00"),
                                  ("ex_b", copies[1],
                                   "2026-12-02 08:00:00"),
                                  ("ex_c", copies[2],
                                   "2026-12-03 08:00:00")):
            pid = lib.add_photo(str(path), media.file_hash(path),
                                path.stat().st_size, path.stat().st_mtime,
                                400, 300, bid)
            lib.conn.execute(
                "UPDATE photos SET added_at=? WHERE id=?", (added, pid))
            pids[name] = pid
        for k in ("ex_a", "ex_b", "ex_c"):
            lib.add_records(pids[k], [{"species_code": code,
                                       "confidence": 0.9}])
        # 第 11 项: ex_b 已评星(3★, pick=''), ex_c 人工保留(pick='keep')
        lib.set_rating([pids["ex_b"]], 3)
        lib.set_pick([pids["ex_c"]], "keep")
        # similar 组: 同月哈希接近(美学最高者保留), 距离用 16 位 hex 直接定;
        # 文件内容逐张微移保证 file_hash 不同(否则会进 exact 层)
        h_sim = ("00000000000000ff", "00000000000000f0", "000000000000000f")
        pids["s_a"] = add(make("s", lambda: green(0)), dt="2026-12-05 08:00:00",
                          phash=h_sim[0], aes=6.0)
        pids["s_b"] = add(make("s", lambda: green(1)), dt="2026-12-05 08:01:00",
                          phash=h_sim[1], aes=8.5)
        pids["s_c"] = add(make("s", lambda: green(2)), dt="2026-12-05 08:02:00",
                          phash=h_sim[2], aes=None)
        # s_b 已评星(4★, pick=''), s_c 人工待定(pick='pending')
        lib.set_rating([pids["s_b"]], 4)
        lib.set_pick([pids["s_c"]], "pending")
        # 单张 + 识别不到鸟 + 已有星级 + 已有标记(最后一张 reject 不是候选);
        # 内容逐张微移保证 file_hash 互不相同(否则会凑成 exact 组)
        pids["solo"] = add(make("u", lambda: gray(0)), dt="2026-12-06 08:00:00",
                           phash="5555555555555555")
        pids["unrec"] = add(make("u", lambda: gray(30)),
                            dt="2026-12-06 08:01:00",
                            phash="3333333333333333", code_=None)
        pids["rated"] = add(make("u", lambda: gray(60)),
                            dt="2026-12-06 08:02:00",
                            phash="aaaaaaaaaaaaaaaa")
        lib.set_rating([pids["rated"]], 4)
        pids["marked"] = add(make("u", lambda: gray(90)),
                             dt="2026-12-06 08:03:00",
                             phash="6666666666666666")
        lib.set_pick([pids["marked"]], "reject")
        lib.conn.commit()

        res = lib.find_duplicates(similar_threshold=8)
        groups = load_duplicate_groups(lib, res)
        candidate_names = ("ex_a", "ex_b", "ex_c", "s_a", "s_b", "s_c",
                           "solo", "unrec", "rated")
        picked = find_candidate_groups({pids[k] for k in candidate_names},
                                       groups)
        check(len(picked["process"]) == 2 and len(picked["skip"]) == 0,
              f"被处理 2 组(exact+similar), 无跳过 (got {len(picked['process'])}"
              f"/{len(picked['skip'])})")
        g_exact = next(g for g in picked["process"] if g["kind"] == "exact")
        g_sim = next(g for g in picked["process"] if g["kind"] == "similar")
        check(set(g_exact["ids"]) == {pids["ex_a"], pids["ex_b"],
                                      pids["ex_c"]}
              and g_exact["keep"] == pids["ex_a"],
              "exact 组建议保留=最早导入那张")
        check(g_sim["keep"] == pids["s_b"], "similar 组建议保留=已评星/美学最高")
        # 候选口径与对话框一致(第 11 项): 非视频/本机/未 reject;
        # 已评星与人工 keep/pending 都参与, 已 reject 不在候选
        cand_rows = {}
        for r in lib.cull_candidates(list(pids.values())):
            if is_candidate(r):
                cand_rows[int(r["id"])] = r
        check(set(cand_rows) == {pids[k] for k in candidate_names},
              "候选=9 张(含已评星/人工 keep/pending; 已 reject 不在候选)")
        check(pids["marked"] not in cand_rows,
              "已 reject 照片不得重新进入自动处理候选")
        plan = plan_auto_cull(
            {pid: {"id": pid,
                   "species_code": cand_rows[pid]["species_code"] or "",
                   "aesthetic": cand_rows[pid]["aesthetic"],
                   "rating": int(cand_rows[pid]["rating"] or 0),
                   "pick": cand_rows[pid]["pick"] or ""}
             for pid in cand_rows},
            picked["process"])
        plan["skipped_groups"] = len(picked["skip"])
        check(plan["keep"] == {pids["ex_a"]: REASON_EXACT_KEEP,
                               pids["s_b"]: REASON_SIMILAR_KEEP},
              f"plan keep 与 dup_rules 建议一致 (got {plan['keep']})")
        check(plan["reject"] == {pids["ex_b"]: REASON_EXACT_DUP},
              f"exact 组其余可写候选进 reject; 人工保留 ex_c 不覆盖 "
              f"(got {plan['reject']})")
        check(pids["ex_c"] not in written_ids(plan)
              and pids["s_c"] not in written_ids(plan)
              and pids["rated"] not in written_ids(plan),
              "人工 keep/pending 与单张已评星不在任何写入里")
        check(plan["unrecognized"] == [pids["unrec"]]
              and pids["unrec"] not in written_ids(plan),
              "识别不到鸟单列且零自动写入")
        check(plan["singles"] == 2 and
              written_ids(plan).isdisjoint({pids["solo"], pids["rated"]}),
              "单张(solo + 已评星 rated)计 singles=2, 零写入")
        rated = lib.conn.execute(
            "SELECT rating, pick FROM photos WHERE id=?",
            (pids["rated"],)).fetchone()
        ex_b = lib.conn.execute(
            "SELECT rating, pick FROM photos WHERE id=?",
            (pids["ex_b"],)).fetchone()
        s_b = lib.conn.execute(
            "SELECT rating, pick FROM photos WHERE id=?",
            (pids["s_b"],)).fetchone()
        ex_c = lib.conn.execute(
            "SELECT rating, pick FROM photos WHERE id=?",
            (pids["ex_c"],)).fetchone()
        s_c = lib.conn.execute(
            "SELECT rating, pick FROM photos WHERE id=?",
            (pids["s_c"],)).fetchone()
        marked = lib.conn.execute(
            "SELECT rating, pick FROM photos WHERE id=?",
            (pids["marked"],)).fetchone()
        check(int(rated["rating"]) == 4 and not (rated["pick"] or "")
              and int(ex_b["rating"]) == 3
              and int(s_b["rating"]) == 4
              and (ex_c["pick"] or "") == "keep"
              and (s_c["pick"] or "") == "pending"
              and (marked["pick"] or "") == "reject",
              "已评星/人工标记/已 reject 的原值保持原样")
        check(int(lib.conn.execute(
            "SELECT COUNT(*) c FROM photos WHERE rating<>0 OR pick<>''"
        ).fetchone()["c"]) == 6,
              "纯逻辑 plan 不写库(库里预置标记 6 张原样)")
    finally:
        try:
            lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:
            pass
        lib.close()


# ---------- [D] 纯函数与 MarkUndo ----------
def test_pure_and_undo():
    print("[D] plan_auto_cull 纯函数(无 Qt) / MarkUndo 一步撤销")
    src = (PROJ / "app" / "core" / "auto_cull.py").read_text(encoding="utf-8")
    check("PySide6" not in src and "QtWidgets" not in src
          and "QtCore" not in src,
          "auto_cull.py 源码无 Qt 导入(纯函数)")
    bad_calls = ("remove_photo", "DELETE FROM", "UPDATE photos",
                 "set_rating", "export_", "publish")
    check(not any(b in src for b in bad_calls),
          "自动建议只产出 pick 集合: 源码无删除/评分写入/发布接口调用")
    import app.core.auto_cull as m
    check(not any(v is not None and type(v).__name__.startswith("Q")
                  for v in vars(m).values()),
          "模块命名空间里没有 Qt 对象")

    from PIL import Image
    import app.media as media
    from app.core.mark_undo import MarkUndo
    from app.db import Library
    from app.i18n import t

    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR, ignore_errors=True)
        if LIB_DIR.exists():
            time.sleep(0.5)
            shutil.rmtree(LIB_DIR, ignore_errors=True)
    LIB_DIR.mkdir(parents=True)
    lib = Library(LIB_DIR)
    try:
        lib.fill_species()
        lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
        bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
        pids = []
        for i, col in enumerate(((10, 120, 60), (60, 20, 120),
                                 (200, 150, 30))):
            p = LIB_DIR / f"m{i}.jpg"
            Image.new("RGB", (80, 60), col).save(p, "JPEG")
            pids.append(lib.add_photo(str(p), media.file_hash(p),
                                      p.stat().st_size, p.stat().st_mtime,
                                      80, 60, bid))
        lib.conn.commit()
        mu = MarkUndo.get(lib)
        lib.set_pick([pids[0]], "pending")
        mu.push_pick(pids, "", label=t("自动预选", "Auto preselect"))
        lib.set_pick([pids[0]], "keep")
        lib.set_pick([pids[1]], "reject")
        ent = mu.undo()
        check(ent["label"] == "自动预选" and ent["n"] == 3,
              f"整批一步撤销 label=自动预选 (got {ent['label']!r}/{ent['n']})")
        picks = {r["id"]: r["pick"] or "" for r in lib.conn.execute(
            "SELECT id, pick FROM photos")}
        check(picks[pids[0]] == "pending" and picks[pids[1]] == ""
              and picks[pids[2]] == "",
              "Ctrl+Z 一次全部还原为应用前的值")
    finally:
        lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        lib.close()


def cleanup():
    shutil.rmtree(LIB_DIR, ignore_errors=True)


def main():
    t0 = time.time()
    test_candidate_filter()
    test_plan_exact()
    test_plan_similar()
    test_plan_keep_out_of_scope_fallback()
    test_plan_keep_not_candidate()
    test_plan_manual_no_scores()
    test_plan_unrecognized_and_singles()
    test_plan_misc()
    test_fixture_pipeline()
    test_pure_and_undo()
    cleanup()
    print(f"\n共 {FAILED['n']} 条断言, 用时 {time.time() - t0:.1f}s")
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
