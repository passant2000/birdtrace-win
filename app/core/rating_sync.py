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

from .xmp_write import write_rating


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


def set_rating(lib, photo_ids: list[int], rating: int) -> None:
    """打星统一入口(查看器/对比弹窗调用): 先照旧写库, 再在开关打开时
    逐张写回文件。非 JPEG 静默跳过; 写失败静默(不打断界面)。"""
    lib.set_rating(photo_ids, rating)
    if lib.get_setting("rating_writeback", "0") != "1":
        return
    for pid in photo_ids or []:
        p = _photo_path(lib, pid)
        if p is not None:
            write_rating(p, rating)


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
        elif write_rating(p, _db_rating(lib, pid)):
            ok += 1
        else:
            failed += 1
        done += 1
        if progress_cb is not None:
            progress_cb(done, len(ids))
    return {"ok": ok, "failed": failed, "skipped": skipped}


def _db_rating(lib, photo_id: int) -> int:
    """库里当前星级(无行/空按 0)。"""
    r = lib.conn.execute(
        "SELECT rating FROM photos WHERE id=?", (photo_id,)).fetchone()
    return int(r["rating"] or 0) if r else 0
