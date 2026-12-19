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
    · keep: suggest_keep(g)——「建议保留」的照片 id。
    取不到行的 id 丢弃, 不足 2 张的组丢弃。"""
    groups = []
    for kind in ("exact", "similar"):
        for ids in res.get(kind) or []:
            rows = load_photo_rows(lib, ids)
            ids2 = sorted((i for i in ids if i in rows),
                          key=lambda p: (rows[p]["taken_at"] or "", p))
            if len(ids2) < 2:
                continue
            g = {"kind": kind, "ids": ids2, "rows": rows,
                 "ts": max((rows[p]["taken_at"] or "") for p in ids2),
                 "key": tuple(ids2)}
            g["keep"] = suggest_keep(g)
            groups.append(g)
    exact = [g for g in groups if g["kind"] == "exact"]
    sim = sorted((g for g in groups if g["kind"] == "similar"),
                 key=lambda g: g["ts"], reverse=True)
    return exact + sim
