# -*- coding: utf-8 -*-
"""星级写回(WP-R 2026-12-13, 可选, 默认关): 鸟迹里打的星级同步写进
JPEG 的 XMP xmp:Rating, 供 Lightroom / 资源管理器读取——与「从文件
读星级」(app.exif.read_rating, 只读不写)互为逆操作。

· 开关 = 设置键 rating_writeback("1"开), 默认"0"关; 关闭时 set_rating
  只做原来 lib.set_rating 的事, 行为完全不变;
· 写失败的静默计数(照「XMP 鸟种写回」现在的做法): 不弹窗打断打星
  操作, 失败不回滚库内星级(库里永远以用户操作为准);
· 只写 JPEG; 原子写/失败不动原件由 xmp_write.write_rating 保证;
· write_back_batch 给将来的批量工具用(本包不做界面入口): 把库里当前
  星级批量写回文件, 返回 {"ok","failed","skipped"} 计数。
"""
from __future__ import annotations

from pathlib import Path

import json
from .xmp_write import write_rating, write_rating_detailed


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


def _after_file_write(lib, pid, res):
    if not res.get("ok"):
        if res.get("reason") == "external_modified":
            _record_conflict(lib, pid, res)
        return
    if not res.get("changed"):
        return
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


def set_rating(lib, photo_ids: list[int], rating: int) -> None:
    """打星统一入口(查看器/对比弹窗调用): 先照旧写库, 再在开关打开时
    逐张写回文件。非 JPEG 静默跳过; 外部修改冲突/P1-10 记录提示，
    XMP 成功写回后刷新 DB 文件指纹(P1-11)。"""
    lib.set_rating(photo_ids, rating)
    if lib.get_setting("rating_writeback", "0") != "1":
        return
    for pid in photo_ids or []:
        p = _photo_path(lib, pid)
        if p is not None:
            res = write_rating_detailed(p, rating)
            _after_file_write(lib, pid, res)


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
                _after_file_write(lib, pid, res)
            else:
                failed += 1
                if res.get("reason") == "external_modified":
                    _record_conflict(lib, pid, res)
        done += 1
        if progress_cb is not None:
            progress_cb(done, len(ids))
    return {"ok": ok, "failed": failed, "skipped": skipped}


def _db_rating(lib, photo_id: int) -> int:
    """库里当前星级(无行/空按 0)。"""
    r = lib.conn.execute(
        "SELECT rating FROM photos WHERE id=?", (photo_id,)).fetchone()
    return int(r["rating"] or 0) if r else 0
