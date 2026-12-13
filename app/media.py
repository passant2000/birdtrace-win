# -*- coding: utf-8 -*-
"""缩略图缓存与图像加载。

缓存: <库>/thumbnails/<hash前2位>/<hash>_<size>.webp
"""
from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path

from PIL import Image, ImageOps


def file_hash(path: str | Path) -> str:
    """内容指纹: 大小 + 首尾256KB 的 SHA1 (快速去重足够)。"""
    p = Path(path)
    h = hashlib.sha1()
    size = p.stat().st_size
    h.update(str(size).encode())
    with open(p, "rb") as f:
        head = f.read(262144)
        h.update(head)
        if size > 262144:
            f.seek(-262144, 2)
            h.update(f.read())
    return h.hexdigest()


def thumb_path(lib_root: Path, fhash: str, size: int) -> Path:
    d = lib_root / "thumbnails" / fhash[:2]
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{fhash}_{size}.webp"


def thumb_file(lib_root: Path, fhash: str, size: int) -> Path:
    """缩略图路径(纯拼路径: 不建目录、不碰磁盘)。调用方紧接着自己读这个
    文件, 读不出(不存在/损坏)再走生成——比「先查存在再读」少一次磁盘访问。"""
    return lib_root / "thumbnails" / fhash[:2] / f"{fhash}_{size}.webp"


def cached_thumbnail(lib_root: Path, fhash: str, size: int) -> Path | None:
    """只查缓存: 精确尺寸缩略图已存在则返回路径, 缺失不生成。"""
    tp = thumb_file(lib_root, fhash, size)
    return tp if tp.exists() else None


def _cached_usable(lib_root: Path, fhash: str, size: int) -> Path | None:
    """找一张已缓存且尺寸≥size的最小缩略图(作降采样源), 无则None。"""
    best: Path | None = None
    best_sz = 10 ** 9
    try:
        for p in (lib_root / "thumbnails" / fhash[:2]).glob(f"{fhash}_*.webp"):
            try:
                sz = int(p.stem.rsplit("_", 1)[1])
            except (IndexError, ValueError):
                continue
            if size <= sz < best_sz:
                best, best_sz = p, sz
    except OSError:
        return None
    return best


def _save_thumb(im: Image.Image, tp: Path) -> None:
    """缩略图落盘: 先写临时文件, 再原子替换到目标路径。

    2026-12-13 起时间线在后台线程生成缩略图, 可能与界面线程同时写同一张
    ——直接写目标路径会留下半截文件(之后永远读不出图, 也不会再重生成)。"""
    tmp = tp.with_name(f"{tp.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        im.save(tmp, "WEBP", quality=82)
        os.replace(tmp, tp)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def ensure_thumbnail(lib_root: Path, path: str | Path, fhash: str,
                     size: int = 512) -> Path | None:
    """生成(若缺)并返回缩略图路径。

    缺失时优先用已有的更大尺寸缓存缩略图降采样——导入时已生成512px,
    各页面要的尺寸(96~336)不必再解码高像素原图(首次打开大量图卡的
    卡顿根源); 没有任何可用缓存才回退解码原文件。
    """
    tp = thumb_path(lib_root, fhash, size)
    if tp.exists():
        return tp
    # 视频归档(⑬): 缩略图由 controller 抽帧队列用 Qt 多媒体生成后写入
    # 同一缓存; 这里绝不碰视频文件本身
    if Path(str(path)).suffix.lower() in (".mp4", ".mov", ".avi", ".mkv"):
        return None
    try:
        src = _cached_usable(lib_root, fhash, size)
        if src is not None:
            with Image.open(src) as im:
                im = im.convert("RGB")
                im.thumbnail((size, size), Image.LANCZOS)
                _save_thumb(im, tp)
            return tp
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((size, size), Image.LANCZOS)
            _save_thumb(im, tp)
        return tp
    except Exception:
        return None
