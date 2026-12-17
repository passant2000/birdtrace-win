# -*- coding: utf-8 -*-
"""诊断/人工处理记录文件的安全读写（P1-05 / P2-06）。

原则：
- 读取结果区分 missing / ok / corrupt / unreadable（不把损坏当空列表）；
- 损坏原件绝不静默覆盖：保留原文件原样，另存独立诊断副本；
- 写入使用 db_safety.write_replace_atomic（唯一 tmp + fsync + replace）；
- 写入失败显式抛 DiagnosticStoreError，由调用方报告用户。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from pathlib import Path


class DiagnosticStoreError(RuntimeError):
    """诊断记录读写/写入失败（不得静默当成成功）。"""


def read_json_list(path: str | Path) -> dict:
    """返回 {status, items, raw, error}；status=missing/ok/corrupt/unreadable。"""
    p = Path(path)
    if not p.exists():
        return {"status": "missing", "items": [], "raw": None,
                "raw_bytes": None, "error": ""}
    try:
        raw_bytes = p.read_bytes()
    except OSError as exc:
        return {"status": "unreadable", "items": [], "raw": None,
                "raw_bytes": None, "error": str(exc)}
    try:
        raw = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        return {"status": "corrupt", "items": [], "raw": None,
                "raw_bytes": raw_bytes,
                "error": "invalid utf-8: %s" % exc}
    if not raw.strip():
        return {"status": "corrupt", "items": [], "raw": raw,
                "raw_bytes": raw_bytes, "error": "empty file"}
    try:
        data = json.loads(raw)
    except ValueError as exc:
        return {"status": "corrupt", "items": [], "raw": raw,
                "raw_bytes": raw_bytes, "error": "invalid json: %s" % exc}
    if not isinstance(data, list):
        return {"status": "corrupt", "items": [], "raw": raw,
                "raw_bytes": raw_bytes, "error": "root is not a list"}
    return {"status": "ok", "items": data, "raw": raw,
            "raw_bytes": raw_bytes, "error": ""}


def preserve_corrupt_evidence(root: str | Path, source: str | Path,
                              raw_bytes: bytes | None, error: str,
                              raw_text: str | None = None) -> Path:
    """把损坏原件完整保存为独立诊断文件（不改原文件），返回诊断副本路径。"""
    root = Path(root)
    rep = root / "recovery_reports"
    rep.mkdir(parents=True, exist_ok=True)
    base = Path(source).name
    safe = "".join(c if (c.isalnum() or c in "._-") else "_" for c in base)
    name = "diag_corrupt_%s_%s_%s.json" % (
        safe, time.strftime("%Y%m%d-%H%M%S"), uuid.uuid4().hex[:8])
    target = rep / name
    if raw_bytes is None and raw_text is not None:
        raw_bytes = raw_text.encode("utf-8")
    b = raw_bytes or b""
    doc = {
        "source": str(source),
        "preserved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "error": str(error),
        "sha256": hashlib.sha256(b).hexdigest(),
        "size": len(b),
        "raw_text": raw_text if raw_text is not None else
                    b.decode("utf-8", errors="replace"),
        "raw_hex": b.hex(),
    }
    data = json.dumps(doc, ensure_ascii=False, indent=1).encode("utf-8")
    from .db_safety import write_new_atomic
    try:
        return write_new_atomic(target, data)
    except Exception as exc:
        raise DiagnosticStoreError(
            "failed to preserve corrupt diagnostics for %s: %s"
            % (source, exc)) from exc


def append_json_list(root: str | Path, path: str | Path, item,
                     *, source_name: str = "") -> Path:
    """向 JSON 列表文件原子追加一条记录。

    - 缺失文件：创建 [item]；
    - 合法列表：旧条目 + item 原子替换，保留全部旧条目；
    - 损坏/不可读：绝不覆盖原文件；另存诊断副本后抛 DiagnosticStoreError；
    - 原子写入失败：抛 DiagnosticStoreError（调用方必须报告）。
    """
    p = Path(path)
    st = read_json_list(p)
    if st["status"] in ("corrupt", "unreadable"):
        copy_path = None
        if st["status"] == "corrupt":
            try:
                copy_path = preserve_corrupt_evidence(
                    root, p, st.get("raw_bytes"), st["error"])
            except DiagnosticStoreError:
                copy_path = None
        raise DiagnosticStoreError(
            "%s corrupt/unreadable (%s); original preserved%s"
            % (p, st["error"],
               " at %s" % copy_path if copy_path else ""))
    old = st["items"] if st["status"] == "ok" else []
    new = list(old) + [item]
    data = json.dumps(new, ensure_ascii=False, indent=1).encode("utf-8")
    from .db_safety import write_replace_atomic
    try:
        return write_replace_atomic(p, data)
    except Exception as exc:
        raise DiagnosticStoreError(
            "failed to write %s: %s" % (p, exc)) from exc
