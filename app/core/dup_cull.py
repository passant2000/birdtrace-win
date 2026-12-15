# -*- coding: utf-8 -*-
"""查重取舍的只读数据助手(WP-DUPCULL, 2026-12-15): find_duplicates 只回
照片 id, 查重对话框要并排对比+取舍, 还需要每张的路径/星级/标记/美学/
宽高/拍摄时间/主鸟种名。本模块一条 SQL 把一组 id 的展示字段整行取回——
只读, 绝不写库; 与 app/db.py 的查重口径解耦(不改 db.py)。

取法口径与时间线 timeline() 一致:
· 拍摄时间 = COALESCE(e.dt_original, p.added_at);
· 主鸟 = v_records 里 rank=1 的 eff_code 联 species 取 cn/en。
"""
from __future__ import annotations


def load_photo_rows(lib, ids) -> dict[int, dict]:
    """按 id 批量取照片展示字段, 返回 {pid: 行dict}。库里已不存在的 id
    不出现在结果里。字段: id, path, file_hash, added_at, rating, pick,
    pick_note, aesthetic, width, height, is_video, taken_at, main_code,
    sp_cn, sp_en。"""
    ids = [int(i) for i in (ids or [])]
    if not ids:
        return {}
    q = ",".join("?" * len(ids))
    rows = lib.conn.execute(
        "SELECT p.id, p.path, p.file_hash, p.added_at, p.rating, p.pick, "
        "  p.pick_note, p.aesthetic, p.width, p.height, "
        "  IFNULL(p.is_video,0) AS is_video, "
        "  COALESCE(e.dt_original, p.added_at) AS taken_at, "
        "  v0.eff_code AS main_code, sc.cn AS sp_cn, sc.en AS sp_en "
        "FROM photos p "
        "LEFT JOIN exif e ON e.photo_id=p.id "
        "LEFT JOIN (SELECT photo_id, eff_code FROM v_records "
        "           WHERE rank=1 GROUP BY photo_id) v0 ON v0.photo_id=p.id "
        "LEFT JOIN species sc ON sc.code=v0.eff_code "
        f"WHERE p.id IN ({q})", ids).fetchall()
    out: dict[int, dict] = {}
    for r in rows:
        out[int(r["id"])] = {
            "id": int(r["id"]),
            "path": r["path"] or "",
            "file_hash": r["file_hash"] or "",
            "added_at": r["added_at"] or "",
            "rating": int(r["rating"] or 0),
            "pick": r["pick"] or "",
            "pick_note": r["pick_note"] or "",
            "aesthetic": r["aesthetic"],
            "width": int(r["width"] or 0),
            "height": int(r["height"] or 0),
            "is_video": int(r["is_video"] or 0),
            "taken_at": r["taken_at"] or "",
            "main_code": r["main_code"] or "",
            "sp_cn": r["sp_cn"] or "",
            "sp_en": r["sp_en"] or ""}
    return out
