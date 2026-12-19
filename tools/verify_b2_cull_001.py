# -*- coding: utf-8 -*-
"""BT-CULL-001 验证（2026-12-19 随自动预选重做改版）：
自动预选不再做批内百分比配额与数值门档（旧的 rec_fail 四态→pending/
reject、低把握→pending、GATE_TOPIQ/GATE_SHARPNESS、same_pose 同姿态簇、
keep_ratio/reject_ratio 配额接口全部移除，见 app/core/auto_cull.py）。
新契约（与查重取舍窗口同一套分组/建议，core/dup_rules.py）：
· 识别不到鸟（species_code 为空）的候选 → plan["unrecognized"] 单列，
  绝不进任何自动写入；
· 不在任何被处理组里的候选（无论有无鸟/识别把握/有无分数）→ 不进
  keep/reject，也不进 pending（全部留给人工），只计 singles；
· pending 恒为空 dict（识别不到鸟的「待定」由界面按用户选择填）；
· plan_auto_cull 不再接受 keep_ratio / reject_ratio 关键字参数
  （TypeError=配额接口已移除）；
· 模块源码不出现 "GATE_TOPIQ"/"same_pose"/"keep_ratio"（旧逻辑无残留）。
"""
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILED.append(msg)


def cand(i, species="", conf=None, aes=None, sharp=None, rec_fail=0):
    """候选行（对话框 _cands() 的键口径；候选按定义 rating==0 且 pick=''）。
    默认 species=""=识别不到鸟（无 rank=1 记录）。"""
    return {"id": i, "species_code": species, "taken_at": None,
            "phash": None, "aesthetic": aes, "sharpness": sharp,
            "confidence": conf, "has_bird": bool(species),
            "rec_fail": rec_fail, "rating": 0, "pick": ""}


def main():
    from app.core.auto_cull import plan_auto_cull

    print("[1] 各类候选（无鸟 rec_fail=3 / 识别失败 1、2 / 未识别 / 低把握 / "
          "缺美学 / 缺清晰度）不在组里 → 全部留给人工")
    cands = {
        1: cand(1, rec_fail=3),                 # 确认无鸟（旧规则曾→reject）
        2: cand(2, rec_fail=1),                 # 识别失败（旧规则曾→pending）
        3: cand(3, rec_fail=2),                 # 识别失败
        4: cand(4),                             # 未识别（无记录）
        5: cand(5, species="SP", conf=0.4,      # 低把握（旧规则曾→pending）
                aes=6.0, sharp=300.0),
        6: cand(6, species="SP", aes=None,      # 缺美学分
                sharp=300.0),
        7: cand(7, species="SP", aes=6.0,       # 缺清晰度分
                sharp=None),
    }
    p = plan_auto_cull(dict(cands), [])
    check(p["keep"] == {} and p["reject"] == {} and p["pending"] == {},
          f"零写入：keep/reject/pending 全空 (got {p['keep']}/"
          f"{p['reject']}/{p['pending']})")
    check(p["manual"] == [], "无 manual 组（没有传入任何组）")
    check(p["unrecognized"] == [1, 2, 3, 4],
          f"species_code 为空的 4 张进 unrecognized (got {p['unrecognized']})")
    check(p["singles"] == 3,
          f"有鸟种的 3 张（低把握/缺美学/缺清晰度）计 singles=3 "
          f"(got {p['singles']})")
    check(p["groups"] == {"exact": 0, "similar": 0}
          and p["skipped_groups"] == 0, "无组：组计数与跳过计数为 0")

    print("[2] 空输入 → 空结构")
    empty = plan_auto_cull({}, [])
    check(empty == {"keep": {}, "reject": {}, "pending": {}, "manual": [],
                    "unrecognized": [], "singles": 0,
                    "groups": {"exact": 0, "similar": 0},
                    "skipped_groups": 0},
          f"空输入空结构 (got {empty})")

    print("[3] 配额接口已移除：keep_ratio / reject_ratio 不再被接受")
    try:
        plan_auto_cull(dict(cands), [], keep_ratio=100)
        check(False, "keep_ratio 关键字应报 TypeError")
    except TypeError:
        check(True, "keep_ratio 关键字 → TypeError（配额接口已移除）")
    try:
        plan_auto_cull(dict(cands), [], reject_ratio=30)
        check(False, "reject_ratio 关键字应报 TypeError")
    except TypeError:
        check(True, "reject_ratio 关键字 → TypeError（配额接口已移除）")

    print("[4] 模块源码无旧逻辑残留")
    src = (PROJ / "app" / "core" / "auto_cull.py").read_text(encoding="utf-8")
    for bad in ("GATE_TOPIQ", "same_pose", "keep_ratio"):
        check(bad not in src, f"源码无 {bad!r} 字样")

    print("CULL_001 SUMMARY: %d failed" % len(FAILED))
    print("CULL_001 RESULT:", "PASS" if not FAILED else "FAIL")
    sys.exit(0 if not FAILED else 1)


if __name__ == "__main__":
    main()
