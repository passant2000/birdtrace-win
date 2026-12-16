# -*- coding: utf-8 -*-
"""BT-CULL-001 验证：自动预选四态判定（rec_fail=0/1/2/3 不混淆）。"""
import sys
from pathlib import Path
PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
from app.core.auto_cull import plan_auto_cull

FAILED = []
def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILED.append(msg)

def cand(i, **kw):
    c = {"id": i, "species_code": "", "taken_at": None, "phash": None,
         "aesthetic": 6.0, "sharpness": 300.0, "confidence": None,
         "has_bird": False, "rec_fail": 0}
    c.update(kw)
    return c

def main():
    # 无鸟记录 / 识别失败 / 未识别
    p = plan_auto_cull([
        cand(1, has_bird=False, rec_fail=3),
        cand(2, has_bird=False, rec_fail=1),
        cand(3, has_bird=False, rec_fail=2),
        cand(4, has_bird=False, rec_fail=0),
        cand(5, has_bird=True, species_code="SP", confidence=0.4),
        cand(6, has_bird=True, species_code="SP", confidence=0.9,
             aesthetic=6.0, sharpness=300.0),
    ], keep_ratio=100, reject_ratio=0)
    want = {
        1: ("reject", "nobird"),
        2: ("pending", "fail"),
        3: ("pending", "fail"),
        4: ("pending", "unrecognized"),
        5: ("pending", "low_conf"),
        6: ("keep", "tier_keep"),
    }
    for pid, (tier, reason) in want.items():
        check(p["tiers"].get(pid) == tier and p["reasons"].get(pid) == reason,
              "id=%d -> %s/%s (got %s/%s)" % (
                  pid, tier, reason, p["tiers"].get(pid), p["reasons"].get(pid)))
    check(p["stats"]["reject"] == 1, "仅确认无鸟(rec_fail=3)进入 reject")
    check(p["stats"]["pending"] == 4, "识别失败/未识别/低把握进入 pending")
    print("CULL_001 SUMMARY: %d failed" % len(FAILED))
    print("CULL_001 RESULT:", "PASS" if not FAILED else "FAIL")
    sys.exit(0 if not FAILED else 1)

if __name__ == "__main__":
    main()
