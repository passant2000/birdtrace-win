# -*- coding: utf-8 -*-
"""分享卡纯逻辑 helper（无 Qt 依赖；供 UI 与无 Qt CI 共用）。"""
from __future__ import annotations

import json


def default_photographer(lib, photo_id: int, photo: dict | None = None) -> str:
    """BT-SHARE-001 分享卡默认署名（统一版权单源优先级）：
    照片级覆盖 > 库级默认 > EXIF Artist；照片级明确清空 creator 不回退 Artist。
    手改输入框仍为最高优先（由 UI 保存逻辑处理）。"""
    cp = lib.effective_copyright(photo_id)
    creator = (cp.get("creator") or "").strip()
    raw = None
    artist = None
    if photo is not None:
        raw = photo.get("cp_json")
        artist = photo.get("artist")
    elif photo_id:
        row = lib.conn.execute(
            "SELECT p.cp_json, e.artist FROM photos p "
            "LEFT JOIN exif e ON e.photo_id=p.id WHERE p.id=?",
            (photo_id,)).fetchone()
        if row:
            raw = row["cp_json"]
            artist = row["artist"]
    explicit_clear = False
    if raw:
        try:
            over = json.loads(raw)
        except ValueError:
            over = {}
        if (isinstance(over, dict) and "creator" in over
                and not (over.get("creator") or "").strip()):
            explicit_clear = True
    if creator:
        return creator
    if explicit_clear:
        return ""
    return (artist or "").strip()

