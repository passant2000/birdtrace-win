# -*- coding: utf-8 -*-
"""时间线网格 AI 建议星角标验证(纯读, 2026-12-25):
① lib.timeline() 返回的每张照片 dict 含 auto_rating 键, 值与库中一致
  (1~3 原样, NULL 保持 None);
② 权威谓词 is_adoptable_suggestion 三态: auto_rating=2/rating=0 → True,
  auto_rating=2/rating=3 → False, auto_rating=None → False。

自包含: 临时库放 data/_grid_ai_badge_test/, 结束整个删除。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_grid_ai_badge.py
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_grid_ai_badge_test"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def main() -> int:
    from app.core.auto_rating import is_adoptable_suggestion
    from app.db import Library

    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    lib = Library(LIB_DIR)
    try:
        rows = [
            ("a.jpg", 2, 0),      # 可采纳建议(2★, 未人工评级)
            ("b.jpg", 2, 3),      # 已有人工星 → 隐藏
            ("c.jpg", None, 0),   # 未评估 → 不显示
        ]
        for name, auto_rating, rating in rows:
            lib.conn.execute(
                "INSERT INTO photos(path, file_hash, rating, auto_rating) "
                "VALUES(?, ?, ?, ?)",
                (str(LIB_DIR / name), f"h_{name}", rating, auto_rating))
        lib.conn.commit()

        tl = lib.timeline()
        photos = [p for group in tl.values() for p in group]
        by_name = {Path(p["path"]).name: p for p in photos}
        check(len(photos) == 3, f"timeline() 返回 3 张照片(实际 {len(photos)})")
        for name, auto_rating, rating in rows:
            ph = by_name.get(name)
            check(ph is not None, f"{name} 出现在 timeline() 中")
            if ph is None:
                continue
            check("auto_rating" in ph, f"{name} dict 含 auto_rating 键")
            check(ph.get("auto_rating") == auto_rating,
                  f"{name} auto_rating={ph.get('auto_rating')!r} "
                  f"(期望 {auto_rating!r})")
            check(ph.get("rating") == rating,
                  f"{name} rating={ph.get('rating')!r}(期望 {rating!r})")

        # 权威谓词: 必须直接复用 core.auto_rating.is_adoptable_suggestion
        check(is_adoptable_suggestion(2, 0) is True,
              "is_adoptable_suggestion(2, 0) 为 True")
        check(is_adoptable_suggestion(2, 3) is False,
              "is_adoptable_suggestion(2, 3) 为 False")
        check(is_adoptable_suggestion(None, 0) is False,
              "is_adoptable_suggestion(None, 0) 为 False")
        # 网格取自 timeline() 的真实值再走谓词
        check(is_adoptable_suggestion(
            by_name["a.jpg"].get("auto_rating"),
            by_name["a.jpg"].get("rating")) is True,
            "timeline a.jpg(2,0) 判为可采纳")
        check(is_adoptable_suggestion(
            by_name["b.jpg"].get("auto_rating"),
            by_name["b.jpg"].get("rating")) is False,
            "timeline b.jpg(2,3) 判为不可采纳")
        check(is_adoptable_suggestion(
            by_name["c.jpg"].get("auto_rating"),
            by_name["c.jpg"].get("rating")) is False,
            "timeline c.jpg(None,0) 判为不可采纳")
    finally:
        try:
            lib.close()
        except Exception:
            pass
        if LIB_DIR.exists():
            shutil.rmtree(LIB_DIR, ignore_errors=True)
    print("FAILED" if FAILED["v"] else "ALL PASS", flush=True)
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
