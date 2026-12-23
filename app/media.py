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
    """快速内容指纹: 大小 + 首尾各 256KB 的 SHA1。

    P2-01: 这不是完整文件内容哈希——中间内容变化而首尾/大小不变时可能
    相同。用于快速去重/缓存键；关键去重、重链与跨机回填另做
    strong_file_hash() 二次强校验。"""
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


def strong_file_hash(path: str | Path) -> str:
    """P2-01 二次强校验：完整文件内容 SHA-256（流式读取）。"""
    h = hashlib.sha256()
    with open(str(path), "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def file_identity(path: str | Path) -> dict:
    """A1: 从同一次文件读取取得快速指纹+完整 SHA-256+大小/mtime。

    同时校验读取前后 stat 未变化，确保 strong_hash / file_hash / size / mtime
    对应同一份文件内容；文件在读取期间变化则抛 OSError，由调用方入队重试。
    """
    p = Path(path)
    st0 = p.stat()
    size = int(st0.st_size)
    fast = hashlib.sha1(str(size).encode())
    strong = hashlib.sha256()
    head = bytearray()
    tail = bytearray()
    keep = 262144
    total = 0
    with open(str(p), "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            strong.update(b)
            total += len(b)
            if len(head) < keep:
                head.extend(b[:keep - len(head)])
            if len(b) >= keep:
                tail = bytearray(b[-keep:])
            else:
                tail.extend(b)
                if len(tail) > keep:
                    del tail[:-keep]
        st1 = p.stat()
    if total != size or int(st1.st_size) != size \
            or st1.st_mtime_ns != st0.st_mtime_ns:
        raise OSError("file changed during identity snapshot: %s" % p)
    fast.update(head)
    if size > keep:
        fast.update(tail)
    return {"file_hash": fast.hexdigest(), "strong_hash": strong.hexdigest(),
            "size": size, "mtime": float(st0.st_mtime)}


# 保留原始函数引用，供调用方识别测试/外部对公开指纹函数的故障注入替换
_ORIG_FILE_HASH = file_hash
_ORIG_STRONG_HASH = strong_file_hash


def collision_fingerprint(strong_sha256: str) -> str:
    """快速指纹碰撞且完整内容不同时使用的 40 位唯一键（与快速指纹同为 hex）。"""
    return hashlib.sha1(("bt-strong:" + str(strong_sha256)).encode("ascii")).hexdigest()


def files_same_content(a: str | Path, b: str | Path) -> bool:
    """快速指纹 + 完整 SHA-256 双重确认两个路径内容相同。"""
    pa, pb = Path(a), Path(b)
    if not pa.is_file() or not pb.is_file():
        return False
    if pa.stat().st_size != pb.stat().st_size:
        return False
    if file_hash(pa) != file_hash(pb):
        return False
    return strong_file_hash(pa) == strong_file_hash(pb)


def thumb_path(lib_root: Path, fhash: str, size: int) -> Path:
    d = lib_root / "thumbnails" / fhash[:2]
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{fhash}_{size}.webp"


def thumb_file(lib_root: Path, fhash: str, size: int) -> Path:
    """缩略图路径(纯拼路径: 不建目录、不碰磁盘)。调用方紧接着自己读这个
    文件, 读不出(不存在/损坏)再走生成——比「先查存在再读」少一次磁盘访问。"""
    return lib_root / "thumbnails" / fhash[:2] / f"{fhash}_{size}.webp"


def _is_decodable(p: Path) -> bool:
    """BT-MED-002: 校验图片/缩略图缓存能被 Pillow 完整解码。"""
    try:
        if not p.is_file() or p.stat().st_size <= 0:
            return False
        with Image.open(p) as im:
            im.load()
            return im.width > 0 and im.height > 0
    except Exception:
        return False


def _remove_own_cache(p: Path) -> None:
    """仅清理确认损坏的自有缩略图缓存；绝不删原图。"""
    try:
        p.unlink(missing_ok=True)
    except OSError:
        pass


def cached_thumbnail(lib_root: Path, fhash: str, size: int) -> Path | None:
    """只查缓存: 精确尺寸缩略图存在且可解码才返回路径; 缺失/损坏返回None。"""
    tp = thumb_file(lib_root, fhash, size)
    return tp if tp.exists() and _is_decodable(tp) else None


def _cached_candidates(lib_root: Path, fhash: str, size: int) -> list[Path]:
    """尺寸≥size的缓存缩略图，按尺寸从小到大排序（降采样源候选）。"""
    out: list[tuple[int, Path]] = []
    try:
        for p in (lib_root / "thumbnails" / fhash[:2]).glob(f"{fhash}_*.webp"):
            try:
                sz = int(p.stem.rsplit("_", 1)[1])
            except (IndexError, ValueError):
                continue
            if sz >= size:
                out.append((sz, p))
    except OSError:
        return []
    out.sort(key=lambda x: (x[0], x[1].name))
    return [p for _, p in out]


def _cached_usable(lib_root: Path, fhash: str, size: int) -> Path | None:
    """找一张已缓存、尺寸≥size且可解码的最小缩略图(作降采样源); 损坏缓存跳过并清理。"""
    for p in _cached_candidates(lib_root, fhash, size):
        if _is_decodable(p):
            return p
        _remove_own_cache(p)
    return None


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


_VIDEO_EXTS = (".mp4", ".mov", ".avi", ".mkv")

# 同一进程内缩略图生成的分条带锁: 锁数量固定(16), 按目标路径哈希取条带,
# 不随路径数无限增长。两个线程同时生成同一张缩略图时, Windows 下
# os.replace 会撞上另一个线程正打开校验(_is_decodable)的文件句柄
# (PermissionError), 失败分支若再无条件删缓存, 就会把对方刚写好的文件
# 删掉, 对方随后 QImage 得到空图 → 界面显示「无缩略图」。同路径串行后,
# 后来者直接走 exists+decodable 快路径返回 ok。
_THUMB_LOCK_COUNT = 16
_THUMB_LOCKS = [threading.Lock() for _ in range(_THUMB_LOCK_COUNT)]


def ensure_thumbnail_status(lib_root: Path, path: str | Path, fhash: str,
                            size: int = 512) -> tuple[Path | None, str]:
    """BT-MED-002: 生成(若缺/损坏自愈)缩略图并返回 (路径, 明确状态)。

    状态: ok / rebuilt_from_cache / rebuilt_from_source /
    repaired_corrupt_cache / video / source_missing / source_unreadable /
    failed。损坏缓存会被检测并原子重建；缓存/原图均不可读时返回明确失败
    状态且不删除原图。同一目标路径在进程内串行(见 _THUMB_LOCKS)。"""
    tp = thumb_path(lib_root, fhash, size)
    with _THUMB_LOCKS[hash(str(tp)) % _THUMB_LOCK_COUNT]:
        return _ensure_thumb_locked(lib_root, path, fhash, size, tp)


def _ensure_thumb_locked(lib_root: Path, path: str | Path, fhash: str,
                         size: int, tp: Path) -> tuple[Path | None, str]:
    """ensure_thumbnail_status 的实现体; 调用方已持有该路径的条带锁。"""
    repaired = False
    is_video = Path(str(path)).suffix.lower() in _VIDEO_EXTS
    if tp.exists():
        if _is_decodable(tp):
            return tp, "ok"
        # 确认损坏的自有缓存：删除后自愈重建（不碰原图）
        _remove_own_cache(tp)
        repaired = True
    # 1) 优先用可解码的更大缓存降采样（损坏的更大缓存跳过并清理）。
    # 2026-12-20 RC4 #5a: 视频归档(⑬)的 256/512 首帧缩略图也走这里——
    # 列表 96 档优先复用 256/512 缓存降采样; 视频缓存不存在时下面返回
    # (None, "video"), 绝不碰视频文件本身, 由调用方给占位并支持重试。
    for src in _cached_candidates(lib_root, fhash, size):
        try:
            if not _is_decodable(src):
                _remove_own_cache(src)
                continue
            with Image.open(src) as im:
                im = im.convert("RGB")
                im.thumbnail((size, size), Image.LANCZOS)
                _save_thumb(im, tp)
            if _is_decodable(tp):
                return tp, ("repaired_corrupt_cache" if repaired
                            else "rebuilt_from_cache")
            _remove_own_cache(tp)
        except Exception:
            continue
    # 视频归档(⑬): 缩略图由 controller 抽帧队列用 Qt 多媒体生成后写入
    # 同一缓存; 没有 256/512 缓存时这里绝不碰视频文件本身
    if is_video:
        return None, "video"
    # 2) 所有缓存不可用/降采样失败 → 回退原图重建
    source = Path(str(path))
    if not source.exists():
        return None, "source_missing"
    try:
        with Image.open(source) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((size, size), Image.LANCZOS)
            _save_thumb(im, tp)
        if _is_decodable(tp):
            return tp, ("repaired_corrupt_cache" if repaired
                        else "rebuilt_from_source")
        # 失败也只在「此刻确实解不出」时才删: 并发下这可能已是别的线程/
        # 进程刚写好的文件, 不许误删(原图绝不删)
        if not _is_decodable(tp):
            _remove_own_cache(tp)
        return None, "failed"
    except Exception:
        # 同上: 只清理确实损坏/解不出的自有缓存, 不无条件删
        if tp.exists() and not _is_decodable(tp):
            _remove_own_cache(tp)
        return None, ("source_unreadable" if not _is_decodable(source)
                      else "failed")


def ensure_thumbnail(lib_root: Path, path: str | Path, fhash: str,
                     size: int = 512) -> Path | None:
    """生成(若缺)并返回缩略图路径（兼容旧调用方；状态见 ensure_thumbnail_status）。"""
    tp, _status = ensure_thumbnail_status(lib_root, path, fhash, size)
    return tp
