# -*- coding: utf-8 -*-
"""Sidecar dirty 状态三态读取（P1-01）。

状态：
- pending：确认存在待处理目录；
- clean：确认不存在待处理目录；
- unknown：读取失败/JSON 损坏/类型非法/数据库不可读 —— 不得当成空列表。
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path


class SidecarDirtyStateError(RuntimeError):
    """无法确认 Sidecar dirty 状态（不得静默按空列表处理）。"""


def parse_dirty_value(raw) -> dict:
    """把 settings.sidecar_dirty_json 原始值解析为三态。

    返回 {"status": "clean"|"pending"|"unknown", "dirs": [...],
          "error": str, "raw": raw}
    """
    if raw is None or raw == "":
        return {"status": "clean", "dirs": [], "error": "", "raw": raw}
    if not isinstance(raw, str):
        return {"status": "unknown", "dirs": [],
                "error": "value is not text", "raw": raw}
    if not raw.strip():
        return {"status": "clean", "dirs": [], "error": "", "raw": raw}
    try:
        v = json.loads(raw)
    except ValueError as exc:
        return {"status": "unknown", "dirs": [],
                "error": "invalid json: %s" % exc, "raw": raw}
    if isinstance(v, list):
        if not all(isinstance(x, str) for x in v):
            return {"status": "unknown", "dirs": [],
                    "error": "dirty list contains non-string entries", "raw": raw}
        dirs = list(v)
    elif isinstance(v, dict) and isinstance(v.get("dirs"), list):
        if not all(isinstance(x, str) for x in v["dirs"]):
            return {"status": "unknown", "dirs": [],
                    "error": "dirty dict dirs contains non-string entries",
                    "raw": raw}
        dirs = list(v["dirs"])
    else:
        return {"status": "unknown", "dirs": [],
                "error": "unexpected dirty json structure", "raw": raw}
    return {"status": "pending" if dirs else "clean", "dirs": dirs,
            "error": "", "raw": raw}


def read_sidecar_dirty_state(root) -> dict:
    """只读读取 catalog.db 的 sidecar_dirty_json，返回三态（绝不改库/文件）。"""
    root = Path(root)
    db = root / "catalog.db"
    if not db.exists():
        return {"status": "clean", "dirs": [], "error": "", "raw": None}
    p = str(db).replace("\\", "/")
    try:
        con = sqlite3.connect("file:%s?mode=ro" % p, uri=True, timeout=10.0)
        try:
            r = con.execute(
                "SELECT value FROM settings WHERE key='sidecar_dirty_json'"
            ).fetchone()
        finally:
            con.close()
    except Exception as exc:
        return {"status": "unknown", "dirs": [],
                "error": "cannot read dirty state: %s" % exc, "raw": None}
    if not r:
        return {"status": "clean", "dirs": [], "error": "", "raw": None}
    return parse_dirty_value(r[0])


def preserve_dirty_state_evidence(root, raw, error: str) -> str:
    """把无法解析的 dirty 原始值另存独立诊断文件；失败返回空串。"""
    try:
        from .diagnostic_store import preserve_corrupt_evidence
        p = preserve_corrupt_evidence(
            Path(root), Path(root) / "catalog.db#sidecar_dirty_json",
            str(raw).encode("utf-8"), error)
        return str(p)
    except Exception:
        return ""


def parse_gens_value(raw) -> dict:
    """sidecar_dirty_gen_json：{dir: int}；无效/缺失返回 {} 并注明错误。"""
    if not raw:
        return {"gens": {}, "error": ""}
    try:
        v = json.loads(raw)
    except ValueError as exc:
        return {"gens": {}, "error": "invalid json: %s" % exc}
    if not isinstance(v, dict):
        return {"gens": {}, "error": "not an object"}
    out = {}
    for k, val in v.items():
        if not isinstance(k, str):
            return {"gens": {}, "error": "non-string dir key"}
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            return {"gens": {}, "error": "non-integer generation"}
        out[k] = val
    return {"gens": out, "error": ""}
