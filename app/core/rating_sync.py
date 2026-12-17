# -*- coding: utf-8 -*-
"""星级写回(WP-R 2026-12-13, 可选, 默认关): 鸟迹里打的星级同步写进
JPEG 的 XMP xmp:Rating, 供支持 XMP 的第三方软件 / 资源管理器读取——与
「从文件读星级」(app.exif.read_rating, 只读不写)互为逆操作。

· 开关 = 设置键 rating_writeback("1"开), 默认"0"关; 关闭时 set_rating
  只做原来 lib.set_rating 的事, 行为完全不变;
· C6: 文件写回失败不弹窗打断打星, 不回滚库内星级, 但会把失败原因持久化
  到设置 xmp_writeback_failures 与 lib.xmp_writeback_failures，供查看器/
  对比弹窗显示“库内星级已保存、文件写回失败”，重试成功后清除;
· 只写 JPEG; 原子写/失败不动原件由 xmp_write.write_rating 保证;
· write_back_batch 给将来的批量工具用(本包不做界面入口): 把库里当前
  星级批量写回文件, 返回 {"ok","failed","skipped"} 计数。
"""
from __future__ import annotations

from pathlib import Path

import json
import time
from .xmp_write import write_rating, write_rating_detailed

FAILURES_SETTING = "xmp_writeback_failures"


def _photo_path(lib, photo_id: int) -> Path | None:
    """照片文件路径(仅存在的 .jpg/.jpeg), 其余返回 None(算跳过)。"""
    r = lib.conn.execute(
        "SELECT path FROM photos WHERE id=?", (photo_id,)).fetchone()
    if not r or not r["path"]:
        return None
    p = Path(r["path"])
    if p.suffix.lower() not in (".jpg", ".jpeg") or not p.is_file():
        return None
    return p


def _record_conflict(lib, pid, res):
    """P1-10: 外部修改冲突记录到库属性与设置，供界面明确提示。"""
    item = {"photo_id": pid, "reason": res.get("reason") or "",
            "detail": res.get("detail") or "",
            "conflict_path": res.get("conflict_path") or ""}
    try:
        cur = list(getattr(lib, "xmp_conflicts", []) or [])
        cur.append(item)
        lib.xmp_conflicts = cur
    except Exception:
        pass
    try:
        raw = lib.get_setting("xmp_conflict_notice", "")
        arr = json.loads(raw) if raw else []
        if not isinstance(arr, list):
            arr = []
        arr.append(item)
        lib.set_setting("xmp_conflict_notice",
                        json.dumps(arr[-20:], ensure_ascii=False))
    except Exception:
        pass


def _load_writeback_failures(lib) -> dict:
    data: dict = {}
    try:
        raw = lib.get_setting(FAILURES_SETTING, "")
        obj = json.loads(raw) if raw else {}
        if isinstance(obj, dict):
            data.update({str(k): v for k, v in obj.items()})
    except Exception:
        pass
    attr = getattr(lib, "xmp_writeback_failures", None)
    if isinstance(attr, dict):
        for k, v in attr.items():
            data[str(k)] = v
    return data


def _save_writeback_failures(lib, data: dict):
    try:
        # 最多保留最近 200 条，避免设置无限增长
        if len(data) > 200:
            items = sorted(data.items(),
                           key=lambda kv: str((kv[1] or {}).get("at") or ""))
            data = dict(items[-200:])
        lib.xmp_writeback_failures = dict(data)
    except Exception:
        pass
    try:
        lib.set_setting(FAILURES_SETTING,
                        json.dumps(data, ensure_ascii=False))
    except Exception:
        pass


def record_writeback_failure(lib, photo_id: int, reason: str, detail: str = "",
                             path: str = "", db_rating: int | None = None):
    """C6: 持久化单张写回失败状态（库内星级保持，不回滚用户操作）。"""
    try:
        data = _load_writeback_failures(lib)
        if db_rating is None:
            try:
                r = lib.conn.execute(
                    "SELECT rating FROM photos WHERE id=?",
                    (int(photo_id),)).fetchone()
                db_rating = int(r["rating"] or 0) if r else None
            except Exception:
                db_rating = None
        data[str(int(photo_id))] = {
            "photo_id": int(photo_id),
            "reason": str(reason or "write_failed"),
            "detail": str(detail or ""),
            "path": str(path or ""),
            "db_rating": db_rating,
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        _save_writeback_failures(lib, data)
    except Exception:
        pass


def clear_writeback_failure(lib, photo_id: int):
    try:
        data = _load_writeback_failures(lib)
        if str(int(photo_id)) in data:
            data.pop(str(int(photo_id)), None)
            _save_writeback_failures(lib, data)
    except Exception:
        pass


def writeback_failure(lib, photo_id: int | None = None):
    """C6: 查询失败状态；photo_id=None 返回全部 dict。"""
    data = _load_writeback_failures(lib)
    if photo_id is None:
        return data
    v = data.get(str(int(photo_id)))
    return v if isinstance(v, dict) else None


def _after_file_write(lib, pid, res, path: str | None = None):
    """写回后统一收尾：记录失败/冲突；成功时刷新完整文件身份并清除失败状态。"""
    pstr = path or ""
    if not pstr:
        try:
            r = lib.conn.execute("SELECT path FROM photos WHERE id=?",
                                 (pid,)).fetchone()
            pstr = str(r["path"]) if r and r["path"] else ""
        except Exception:
            pass
    if not res.get("ok"):
        reason = res.get("reason") or "write_failed"
        if reason == "external_modified":
            _record_conflict(lib, pid, res)
        record_writeback_failure(
            lib, pid, reason, res.get("detail") or "", pstr)
        return {"ok": False, "reason": reason,
                "detail": res.get("detail") or ""}
    if not res.get("changed"):
        clear_writeback_failure(lib, pid)
        return {"ok": True, "changed": False}
    refresh = getattr(lib, "refresh_photo_file_identity", None)
    if callable(refresh):
        try:
            rr = refresh(pid) or {}
        except Exception as exc:
            rr = {"ok": False, "error": str(exc)}
        if not rr.get("ok"):
            _record_conflict(lib, pid, {
                "reason": "db_refresh_failed",
                "detail": rr.get("error") or "",
                "conflict_path": rr.get("diagnostics") or ""})
            record_writeback_failure(
                lib, pid, "db_refresh_failed", rr.get("error") or "", pstr)
            return {"ok": False, "reason": "db_refresh_failed",
                    "detail": rr.get("error") or ""}
    clear_writeback_failure(lib, pid)
    return {"ok": True, "changed": True}


def set_rating(lib, photo_ids: list[int], rating: int) -> dict:
    """打星统一入口(查看器/对比弹窗调用): 先照旧写库, 再在开关打开时
    逐张写回文件。非 JPEG 静默跳过; 外部修改冲突/P1-10 记录提示，
    XMP 成功写回后刷新 DB 文件指纹(P1-11)。

    C6: 返回结构化结果（writeback失败不撤销库内星级，失败状态可持久化查看）。
    """
    lib.set_rating(photo_ids, rating)
    out = {"ok": True, "db_updated": True, "writeback_enabled": False,
           "results": [], "failed": []}
    if lib.get_setting("rating_writeback", "0") != "1":
        return out
    out["writeback_enabled"] = True
    for pid in photo_ids or []:
        p = _photo_path(lib, pid)
        if p is None:
            out["results"].append({
                "photo_id": pid, "ok": True, "skipped": True,
                "reason": "not_jpeg_or_missing"})
            continue
        res = write_rating_detailed(p, rating)
        fr = _after_file_write(lib, pid, res, path=str(p))
        ok = bool(res.get("ok") and fr.get("ok"))
        item = {"photo_id": pid, "ok": ok, "path": str(p),
                "reason": (res.get("reason") or fr.get("reason") or ""),
                "detail": (res.get("detail") or fr.get("detail") or ""),
                "changed": bool(res.get("changed"))}
        out["results"].append(item)
        if not ok:
            out["ok"] = False
            out["failed"].append(item)
    return out


def write_back_batch(lib, photo_ids, progress_cb=None,
                     cancelled_cb=None) -> dict:
    """批量把库里当前星级写回照片文件(将来批量工具用, 本包无界面入口):
    ok=写成功; failed=JPEG 但写失败(磁盘/占用等); skipped=非 JPEG/
    无路径/文件不存在; cancelled_cb() 返回真时提前中止。
    progress_cb(已完成数, 总数) 每张回调一次。"""
    ok = failed = skipped = 0
    ids = list(photo_ids or [])
    done = 0
    for pid in ids:
        if cancelled_cb is not None and cancelled_cb():
            break
        p = _photo_path(lib, pid)
        if p is None:
            skipped += 1
        else:
            res = write_rating_detailed(p, _db_rating(lib, pid))
            if res.get("ok"):
                ok += 1
                _after_file_write(lib, pid, res, path=str(p))
            else:
                failed += 1
                if res.get("reason") == "external_modified":
                    _record_conflict(lib, pid, res)
                record_writeback_failure(
                    lib, pid, res.get("reason") or "write_failed",
                    res.get("detail") or "", str(p))
        done += 1
        if progress_cb is not None:
            progress_cb(done, len(ids))
    return {"ok": ok, "failed": failed, "skipped": skipped}


def _db_rating(lib, photo_id: int) -> int:
    """库里当前星级(无行/空按 0)。"""
    r = lib.conn.execute(
        "SELECT rating FROM photos WHERE id=?", (photo_id,)).fetchone()
    return int(r["rating"] or 0) if r else 0
