# -*- coding: utf-8 -*-
"""查重分组与「建议保留」规则(WP-DUPCULL 共用模块, 2026-12-19): 从查重
取舍窗口(app/ui/dup_dialog.py)的 _build_groups/_sugg_key/_suggest 原样
抽出, 让查重取舍窗口与过片自动预选共用同一套分组/建议逻辑。

纯逻辑模块: 不依赖 Qt, 不 import 任何 app.ui 下的模块(避免循环导入)。
· 分组输入是 Library.find_duplicates() 的返回值
  ({"exact": [[ids]...], "similar": [[ids]...], "scanned": n}), 只读;
· 行数据用 core/dup_cull.load_photo_rows(查重窗口用的同一个取法);
· 「建议保留」只是提示, 不写库。
"""
from __future__ import annotations

from .dup_cull import load_photo_rows


def has_shot_time(taken_at) -> bool:
    """是否有拍摄时间(空/纯空白视为无)。"""
    return bool((taken_at or "").strip())


def in_shot_date_range(taken_at, date_from: str | None = None,
                       date_to: str | None = None) -> bool:
    """拍摄时间是否落在日期范围(YYYY-MM-DD, 两端均包含)。

    口径与 find_duplicates 一致: 直接取现有拍摄时间字段
    COALESCE(e.dt_original, p.added_at) 的字符串日期部分, 不做时区转换;
    无拍摄时间(false)不纳入范围; 两个边界都为空时视为全库(true)。
    """
    s = (taken_at or "").strip()
    if not s:
        return False
    if not (date_from or date_to):
        return True
    d = s[:10]
    if date_from and d < str(date_from):
        return False
    if date_to and d > str(date_to):
        return False
    return True


def group_scope_ids(g: dict) -> set[int]:
    """组的操作范围(可被本次修改)照片 id 集合。没带 scope_ids 的旧/
    手工构造分组默认整组都在操作范围(保持既有行为)。"""
    s = g.get("scope_ids")
    if s is None:
        return {int(p) for p in (g.get("ids") or [])}
    return {int(p) for p in s}


def suggest_key(rows: dict, kind: str, pid: int) -> tuple:
    """建议排序键: exact(完全相同组)= 最早导入(added_at 升序, 并列取
    小 id); similar(画面相似组)= 星级降序 → 美学降序(缺美学视为最低)
    → 拍摄时间升序 → 小 id。"""
    if kind == "exact":
        return (rows[pid]["added_at"] or "", pid)
    r = rows[pid]
    aes = r["aesthetic"]
    return (-int(r["rating"] or 0),
            -(float(aes) if aes is not None else -1.0),
            r["taken_at"] or "", pid)


def suggest_keep(g: dict) -> int:
    """组内「建议保留」的照片 id = 按建议排序键取最小的那张: 完全相同
    组=最早导入; 画面相似组=星级最高 → AI美学最高 → 拍摄最早。
    只是提示, 不写库。"""
    return min(g["ids"], key=lambda p: suggest_key(g["rows"], g["kind"], p))


def load_duplicate_groups(lib, res: dict) -> list[dict]:
    """与查重取舍窗口完全一致的分组结果。res 是 Library.find_duplicates()
    的返回值({"exact": [[ids]...], "similar": [[ids]...], "scanned": n})。

    返回列表: exact 组在前(保持 res 内顺序), similar 组按组内最新拍摄
    时间 ts 倒序。每组 dict:
    · kind: "exact" | "similar";
    · ids: 按 taken_at 升序、同刻按 id 升序的照片 id;
    · rows: {id: 行数据}(load_photo_rows 的返回值);
    · ts: 组内最大 taken_at;
    · key: tuple(ids);
    · keep: suggest_keep(g)——「建议保留」的照片 id(判断上下文含范围外);
    · scope_ids: 组内属于操作范围(允许被本次修改)的 id; 日期范围查重时
      不含范围外照片, 全库模式/旧结果无 scope 时等于 ids。
    取不到行的 id 丢弃, 不足 2 张的组丢弃。"""
    scope = res.get("scope") if isinstance(res, dict) else None
    op_set = None
    if isinstance(scope, dict) and scope.get("enabled"):
        op_set = {int(p) for p in (scope.get("op_ids") or [])}
    groups = []
    for kind in ("exact", "similar"):
        for ids in res.get(kind) or []:
            rows = load_photo_rows(lib, ids)
            ids2 = sorted((i for i in ids if i in rows),
                          key=lambda p: (rows[p]["taken_at"] or "", p))
            if len(ids2) < 2:
                continue
            if op_set is not None and not any(p in op_set for p in ids2):
                continue        # 与操作范围无交集的组不属于本次日期范围
            g = {"kind": kind, "ids": ids2, "rows": rows,
                 "ts": max((rows[p]["taken_at"] or "") for p in ids2),
                 "key": tuple(ids2),
                 "scope_ids": ([p for p in ids2 if p in op_set]
                               if op_set is not None else list(ids2))}
            g["keep"] = suggest_keep(g)
            groups.append(g)
    exact = [g for g in groups if g["kind"] == "exact"]
    sim = sorted((g for g in groups if g["kind"] == "similar"),
                 key=lambda g: g["ts"], reverse=True)
    return exact + sim
