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


def suggest_keep(g: dict, pick_of=None, *, exclude_reject: bool = True) -> int:
    """组内「建议保留」的照片 id = 按建议排序键取最小的那张: 完全相同
    组=最早导入; 画面相似组=星级最高 → AI美学最高 → 拍摄最早。
    只是提示, 不写库。

    2026-12-20 RC4 #5b: 默认排除已标「不要」(pick='reject') 的照片后重选
    ——建议保留那张被人工标掉时自动改选替代候选, 不把其余照片误标成
    「不要」。pick_of 可传当前 pick 读取函数(界面 _marks/事务内 DB 值);
    不传时读组行 rows 里的 pick 快照。组内全部已标「不要」时退回原始
    最小(调用方用 resolve_keep 识别 all_rejected 并转人工)。
    兼容只带 ids/keep 的测试桩: 组行完全缺失时沿用 g['keep']。"""
    ids = [int(p) for p in (g.get("ids") or [])]
    if not ids:
        raise ValueError("empty duplicate group")
    rows = g.get("rows") or {}

    def _pick(p):
        if pick_of is not None:
            try:
                return (pick_of(p) or "")
            except Exception:
                return ""
        return ((rows.get(p) or {}).get("pick") or "")

    if all(p not in rows for p in ids):
        k = g.get("keep")
        k = int(k) if k is not None and int(k) in ids else ids[0]
        if exclude_reject and _pick(k) == "reject":
            live = [p for p in ids if _pick(p) != "reject"]
            return live[0] if live else k
        return k
    pool = ids
    if exclude_reject:
        live = [p for p in ids if _pick(p) != "reject"]
        if live:
            pool = live
    return min(pool, key=lambda p: suggest_key(rows, g["kind"], p))


def resolve_keep(g: dict, pick_of=None, scope=None) -> tuple[int | None, str]:
    """统一解析「当前有效建议保留」(查重窗口四个采用建议入口共用):

    返回 (pid, status):
    · status='ok'             pid 是排除 reject 后的建议保留, 且在操作范围内;
    · status='keep_out_of_scope' pid 在操作范围(日期范围)外, 无法安全自动
                              处置 → 转人工比较;
    · status='all_rejected'   组内全部已标「不要」, 没有可保留候选 → 转人工;
    · status='empty'          空组(防御)。

    scope 不传时取组自带 scope_ids(没带=整组)。"""
    ids = [int(p) for p in (g.get("ids") or [])]
    if not ids:
        return None, "empty"
    if scope is None:
        scope = group_scope_ids(g)
    scope = {int(p) for p in scope}
    rows = g.get("rows") or {}

    def _pick(p):
        if pick_of is not None:
            try:
                return (pick_of(p) or "")
            except Exception:
                return ""
        return ((rows.get(p) or {}).get("pick") or "")

    live = [p for p in ids if _pick(p) != "reject"]
    if not live:
        return None, "all_rejected"
    kp = suggest_keep(g, pick_of, exclude_reject=True)
    if kp not in scope:
        return kp, "keep_out_of_scope"
    return kp, "ok"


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
