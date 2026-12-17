# -*- coding: utf-8 -*-
"""照片导入: 扫描 -> 去重 -> 引用或复制/移动 -> 编目(含EXIF)。

模式:
  ref   引用原位置, 文件不动
  copy  复制到目标目录 <dest>/<拍摄年月>/文件名, 再引用副本
  move  移动到目标目录, 原位置不再保留
"""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from PIL import Image, ImageOps

from ..db import Library
from ..exif import SUPPORTED_EXTS, read_exif, read_rating
from . import db_safety as S
from . import ops_journal as J
from .exporter import RAW_EXTS

# 主导入链可收的扩展名=成品图 + RAW/DNG(成对编目: 同名 JPG 做主文件,
# RAW 挂附属)。2026-12-16 拍板 6.3: 纯 RAW 不进库（仅同目录有同名 JPG 时
# 才作为配对候选，见 _paired_raw_ok）。
_IMPORT_EXTS = SUPPORTED_EXTS | RAW_EXTS
# 公开别名(2026-12-13 WP-T): 拖拽判定用(页面侧不引私有名)
IMPORT_EXTS = _IMPORT_EXTS

# 视频归档(1.0冲刺⑬): mp4/mov/avi/mkv 像照片一样编目(时长+抽帧缩略图+
# 抽帧识别+播放); 识别worker跳过视频(pending排除), 抽帧识别走时间线
# 「识别视频帧…」入口(core/video.py, Qt自带多媒体后端, 零新增打包依赖)
from .video import VIDEO_EXTS, is_video
_IMPORT_EXTS = _IMPORT_EXTS | VIDEO_EXTS

from ..i18n import t
from ..media import ensure_thumbnail, file_hash


class _StageError(Exception):
    """带阶段标记的内部异常（IMP-004 失败明细用）。"""

    def __init__(self, stage, exc):
        super().__init__(str(exc))
        self.stage = stage
        self.exc = exc


def _short_reason(exc) -> str:
    s = str(exc).strip()
    if s:
        s = s.splitlines()[0].strip()
    return (s or type(exc).__name__)[:300]


def _failure(f, stage, exc, target=None) -> dict:
    d = {"path": str(f), "stage": stage,
         "error": type(exc).__name__, "reason": _short_reason(exc)}
    if target is not None and str(target) != str(f):
        d["target"] = str(target)
    return d


def _warning(path, stage, exc) -> dict:
    return {"path": str(path), "stage": stage,
            "error": type(exc).__name__, "reason": _short_reason(exc)}


def _rollback_quiet(lib):
    try:
        lib.conn.rollback()
    except Exception:
        pass


def _paired_raw_ok(f: Path) -> bool:
    """拍板 6.3: RAW 仅在同目录存在同名 JPG/JPEG 时才是导入/配对候选；
    孤立纯 RAW 不进入导入候选。"""
    if f.suffix.lower() not in RAW_EXTS:
        return True
    for ext in (".jpg", ".jpeg"):
        try:
            if f.with_suffix(ext).is_file():
                return True
        except OSError:
            pass
    return False


def _is_link_path(p: Path) -> bool:
    """符号链接/reparse point 检测（不解析链接目标）。"""
    try:
        if p.is_symlink():
            return True
        from .fs_safety import is_reparse_point
        return bool(is_reparse_point(p))
    except OSError:
        return False


class ScanResult(list):
    """B3: 可表达扫描完整性的 Path 列表（行为兼容 list）。

    errors: [{"path", "stage", "error"}]；complete: 无遍历/读取错误才为 True。
    """

    def __init__(self, errors=None):
        super().__init__()
        self.errors: list[dict] = list(errors or [])

    @property
    def complete(self) -> bool:
        return not self.errors


def scan_sources(paths: list[Path], recursive: bool = True) -> ScanResult:
    """从文件/文件夹列表收集支持的照片, 保持顺序去重; 一律转为绝对路径
    (引用模式记录的是原位置, 不能受程序启动目录影响)。
    P1-13：不得对源路径调用 resolve() 静默改变用户选择的符号链接对象；
    保留链接自身路径，由 import_files 按模式决定拒绝/复制目标内容。
    P1-14：目录遍历使用 os.walk(followlinks=False)，不跟随目录链接。
    B3：显式收集目录遍历/读取错误（os.walk onerror + scandir/stat 异常），
    返回 ScanResult：保留成功扫描到的文件，errors 记录失败路径与原因，
    complete=False 表示部分扫描，调用方必须明确告知用户。
    拍板 6.3：孤立纯 RAW 不再作为导入候选。"""
    import stat as _statmod
    out = ScanResult()
    errors = out.errors
    seen: set[str] = set()

    def _err(path, exc, stage):
        errors.append({"path": str(path), "stage": stage,
                       "error": str(exc) or type(exc).__name__})

    for p in paths:
        try:
            p = Path(os.path.abspath(str(p)))
        except Exception as exc:
            _err(p, exc, "abspath")
            continue
        try:
            st = os.stat(str(p))
        except OSError as exc:
            _err(p, exc, "stat")
            continue
        if _statmod.S_ISREG(st.st_mode):
            if p.suffix.lower() in _IMPORT_EXTS and _paired_raw_ok(p):
                key = os.path.normcase(str(p))
                if key not in seen:
                    seen.add(key)
                    out.append(p)
        elif _statmod.S_ISDIR(st.st_mode):
            dirs_files = []
            if recursive:
                def _onerror(exc, root_path=p):
                    _err(getattr(exc, "filename", None) or root_path, exc,
                         "walk")
                try:
                    for dp, dns, fns in os.walk(str(p), topdown=True,
                                                followlinks=False,
                                                onerror=_onerror):
                        # P1-13/14: 不跟随目录符号链接/junction/reparse point
                        keep = []
                        for d in dns:
                            try:
                                if _is_link_path(Path(dp) / d):
                                    continue
                            except Exception as exc:
                                _err(Path(dp) / d, exc, "walk_link_check")
                                continue
                            keep.append(d)
                        dns[:] = keep
                        for nm in sorted(fns):
                            dirs_files.append(Path(dp) / nm)
                except OSError as exc:
                    _err(p, exc, "walk")
            else:
                try:
                    with os.scandir(str(p)) as it:
                        for e in it:
                            try:
                                if e.is_file(follow_symlinks=False) \
                                        or Path(e.path).is_symlink():
                                    dirs_files.append(Path(e.path))
                            except OSError as exc:
                                _err(e.path, exc, "scandir")
                except OSError as exc:
                    _err(p, exc, "scandir")
            for f in dirs_files:
                try:
                    isf = f.is_file() or f.is_symlink()
                except OSError as exc:
                    _err(f, exc, "stat")
                    continue
                if isf and f.suffix.lower() in _IMPORT_EXTS \
                        and _paired_raw_ok(f):
                    key = os.path.normcase(str(f))
                    if key not in seen:
                        seen.add(key)
                        out.append(f)
    return out


def _copy_dest(dest_root: Path, src: Path, dt_original: str | None) -> Path:
    ym = dt_original[:7].replace("-", "/") if dt_original and len(dt_original) >= 7 \
        else time.strftime("%Y/%m")
    target_dir = dest_root / ym
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / src.name
    stem, suffix = src.stem, src.suffix
    i = 1
    while target.exists():
        target = target_dir / f"{stem} ({i}){suffix}"
        i += 1
    return target


def _same_volume(src, dst_parent) -> bool:
    try:
        return os.stat(str(src)).st_dev == os.stat(str(dst_parent)).st_dev
    except OSError:
        return False


def _copy_file_to_fd(src, fd):
    """把源文件字节写入已独占创建并记录身份的 tmp fd，fsync 由此处完成。"""
    with open(str(src), "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            mv = memoryview(chunk)
            while mv:
                n = os.write(fd, mv)
                mv = mv[n:]
    os.fsync(fd)


def _copy_stat_metadata(src, dst):
    """保留 mtime/atime 等元数据（等价 shutil.copy2 的元数据部分）。"""
    try:
        shutil.copystat(str(src), str(dst))
    except OSError:
        try:
            st = os.stat(str(src))
            os.utime(str(dst), ns=(st.st_atime_ns, st.st_mtime_ns))
        except OSError:
            pass


def _journal_import_file(lib, f, target, mode, fh_db, batch_id, ex=None):
    """import_copy / import_move：按 ops_journal v2 契约完成文件落定。

    文件落定后返回已持久化的 op（跨盘 move 的源删除由调用方在 DB 写入后
    通过 J.delete_verified_source 执行，避免 DB 失败时源已删且无恢复路径）。
    本 helper 自持异常清理：任何异常都会在内部调用
    `_abort_import_journal()` 回滚自有文件/收敛日志后再抛出，避免
    `jop = _journal_import_file(...)` 右侧抛异常时外部拿不到 op 造成 tmp/
    journal 泄漏（P1 回归）。
    """
    root = Path(lib.root)
    op_type = "import_move" if mode == "move" else "import_copy"
    op_id = J.new_op_id(op_type)
    if ex is None:
        try:
            ex = read_exif(str(f))
        except Exception:
            ex = {}
    w = ex.get("width") or 0
    ht = ex.get("height") or 0
    if not w and not is_video(f):
        try:
            with Image.open(f) as im:
                w, ht = im.size
        except Exception:
            w, ht = 0, 0
    st = os.stat(str(f))
    size, mtime = int(st.st_size), float(st.st_mtime)
    expected_hash = S.sha256_file(f)
    if not J.valid_db_hash(fh_db):
        fh_db = file_hash(f)
    tmp = target.with_name(".%s.%s.tmp" % (target.name, op_id))
    use_tmp = (op_type == "import_copy") or not _same_volume(f, target.parent)
    entry = {"idx": 0, "state": "planned", "src": str(f), "dst": str(target),
             "tmp": str(tmp) if use_tmp else None,
             "expected_hash": expected_hash,
             "db_file_hash": str(fh_db).strip(), "batch_id": int(batch_id),
             "width": int(w or 0), "height": int(ht or 0),
             "size": size, "mtime": mtime}
    op = J.create_operation(root, op_type, [entry], op_id=op_id)
    try:
        J.start_operation(root, op)
        J.record_src_identity(root, op, 0)
        si = op["entries"][0]["src_identity"]
        if op_type == "import_copy":
            fd, ti = J.create_temp_and_record(
                root, op, 0, tmp, "tmp_identity", path_field="tmp")
            try:
                _copy_file_to_fd(f, fd)
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass
            _copy_stat_metadata(f, tmp)
            J.verify_copy_complete(root, op, 0, tmp,
                                   identity_field="tmp_identity",
                                   state="tmp_ready")
            J.rename_file_verified(root, op, 0, tmp, target,
                                   expected_identity=ti, state="dst_ready")
        elif use_tmp:
            fd, ti = J.create_temp_and_record(
                root, op, 0, tmp, "tmp_identity", path_field="tmp")
            try:
                _copy_file_to_fd(f, fd)
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass
            _copy_stat_metadata(f, tmp)
            J.verify_copy_complete(root, op, 0, tmp,
                                   identity_field="tmp_identity",
                                   state="tmp_ready")
            J.rename_file_verified(root, op, 0, tmp, target,
                                   expected_identity=ti, state="dst_ready")
        else:
            J.rename_file_verified(root, op, 0, f, target,
                                   expected_identity=si, state="dst_ready")
        return op
    except Exception:
        try:
            _abort_import_journal(lib, op, target=target)
        except Exception:
            pass
        raise


def _abort_import_journal(lib, op, target=None):
    """失败回滚/留证（IMP-001 P1/P2 闭环）。

    - 目标已落定且能证明是本操作文件对象：
      * move（同卷改名后 src 缺失）→ 无覆盖改回 src；失败则 needs_user；
      * move 跨盘 / copy（src 仍在且 hash+身份完好）→ 删除本次创建的 dst；
        源被外部修改/缺失 → 不删 dst，needs_user 保留现场；
    - 目标不存在：仅删除身份证明为本次独占创建的 tmp，然后收敛
      aborted/rolled_back 并删终态日志；tmp 身份不明/删除失败 → needs_user；
    - 外部占用目标：绝不覆盖/删除，needs_user 保留日志与现场。
    """
    if op is None:
        return
    root = Path(lib.root)
    try:
        persisted = J.load_operation(root, op["op_id"])
    except Exception:
        persisted = op
    try:
        entry = persisted["entries"][0]
        idx = entry.get("idx", 0)
        h, _err = J.entry_hash(entry)
        dst = entry.get("dst") or (str(target) if target is not None else None)
        src = entry.get("src")
        is_move = (persisted.get("op_type") == "import_move")
        jpath = J.journal_path(root, persisted["op_id"])
        if not jpath.is_file():
            return

        def _needs_user():
            try:
                J.set_entry_state(root, persisted, idx, "needs_user")
            except Exception:
                pass
            try:
                J.set_op_state(root, persisted, "needs_user")
            except Exception:
                pass

        def _finish(state):
            try:
                J.set_entry_state(root, persisted, idx, state)
                J.finish_operation(root, persisted)
                J.delete_completed_journal(root, persisted["op_id"])
            except Exception:
                pass

        def _owned(path):
            if not path or not os.path.exists(str(path)):
                return False
            ident = (entry.get("final_identity") or entry.get("tmp_identity")
                     or entry.get("src_identity"))
            if not ident or not J.identity_rec_ok(ident) or not h:
                return False
            if not S.identity_matches(path, ident):
                return False
            try:
                return J.hash_eq(S.sha256_file(path), h)
            except OSError:
                return False

        def _src_intact():
            if not src or not os.path.isfile(str(src)):
                return False
            si = entry.get("src_identity")
            if not si or not J.identity_rec_ok(si) or not h:
                return False
            if not S.identity_matches(src, si):
                return False
            try:
                return J.hash_eq(S.sha256_file(src), h)
            except OSError:
                return False

        if dst and os.path.exists(str(dst)):
            if not _owned(dst):
                _needs_user()
                return
            if is_move:
                if not os.path.exists(str(src)):
                    # 同卷直接改名已落定：无覆盖移回 src
                    try:
                        os.rename(str(dst), str(src))
                    except OSError:
                        _needs_user()
                        return
                    ident = (entry.get("final_identity")
                             or entry.get("src_identity"))
                    S.restore_created_time(src, (ident or {}).get("created_ns"))
                    if not _owned(src):
                        _needs_user()
                        return
                    _finish("rolled_back")
                    return
                if not _src_intact():
                    _needs_user()
                    return
                try:
                    os.remove(str(dst))
                except OSError:
                    _needs_user()
                    return
                _finish("rolled_back")
                return
            # copy：源必须仍完好才删除本次创建的副本
            if not _src_intact():
                _needs_user()
                return
            try:
                os.remove(str(dst))
            except OSError:
                _needs_user()
                return
            _finish("rolled_back")
            return

        # dst 不存在
        changed = False
        tmp = entry.get("tmp")
        if tmp and os.path.exists(str(tmp)):
            ident = entry.get("tmp_identity")
            if not ident or not J.identity_rec_ok(ident) \
                    or not S.identity_matches(tmp, ident):
                _needs_user()
                return
            try:
                os.remove(str(tmp))
                changed = True
            except OSError:
                _needs_user()
                return
        _finish("rolled_back" if changed else "aborted")
    except Exception:
        pass


def _finish_import_journal(lib, op) -> bool:
    """文件已落定且 DB/收尾完成后持久化 done/completed 并清理日志。"""
    if op is None:
        return True
    try:
        root = lib.root
        J.set_entry_state(root, op, 0, "done")
        J.finish_operation(root, op)
        J.delete_completed_journal(root, op["op_id"])
        return True
    except Exception:
        # 日志最终态写/删失败：保留日志供下次恢复对账（不把成功操作改判失败）
        return False


def _import_metadata(target: Path, fh: str | None, is_vid: bool):
    """读取目标 stat/EXIF/尺寸；EXIF/尺寸读取失败降级为 warning 信号。"""
    fsize = target.stat().st_size
    fmtime = target.stat().st_mtime
    if not fh:
        fh = file_hash(target)
    ex_warn = None
    try:
        ex = read_exif(str(target))
    except Exception as exc:
        ex = {}
        ex_warn = _warning(target, "exif_read", exc)
    w = ex.get("width") or 0
    h = ex.get("height") or 0
    img_warn = None
    if not w and not is_vid:
        try:
            with Image.open(target) as im:
                w, h = im.size
        except Exception as exc:
            w, h = 0, 0
            img_warn = _warning(target, "image", exc)
    return fsize, fmtime, fh, ex, w, h, ex_warn, img_warn


def import_files(lib: Library, files: list[Path], mode: str = "ref",
                 dest_root: Path | None = None, region_id: str | None = None,
                 spot_id: int | None = None, auto_spot: bool = True,
                 progress_cb=None, should_stop=None) -> dict:
    """执行导入, 返回 {batch_id, added, skipped_dup, failed, spots_created,
    new_ids, cancelled, pure_raw_skipped, failures, warnings}。

    spot_id     指定鸟点: 本批全部照片挂到该点
    auto_spot   未指定鸟点时按EXIF GPS自动归组(300m, app.core.spots)
    should_stop 无参回调(WP-T T1 可取消导入): 每张照片处理前检查, 返回
                True 就停下; 已入库的保留, stats 加 "cancelled": True
    IMP-002: added 只统计真正 add_photo 成功的照片；入库后的 EXIF/鸟点/
             缩略图等后处理异常只进 warnings，不改判 failed。
    IMP-004: failures=[{path,stage,error,reason[,target]}]（未入库失败）；
             warnings=[{path,stage,error,reason}]（已入库但后处理失败）。
    """
    cur = lib.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) VALUES(?,?,?,0)",
        (mode, str(dest_root) if dest_root else None, region_id))
    batch_id = cur.lastrowid
    lib.conn.commit()

    stats = {"batch_id": batch_id, "added": 0, "skipped_dup": 0, "failed": 0,
             "spots_created": 0, "new_ids": [], "cancelled": False,
             "pure_raw_skipped": [], "failures": [], "warnings": [],
             "symlink_dereferenced": []}
    total = len(files)
    imported: list[tuple[int, str, str]] = []   # (pid, hash, 源文件夹)
    fr_by_pid: dict[int, int] = {}   # pid→文件自带星级(read_exif已顺带读出)

    # 先按路径排除已导入的(统一绝对路径: 相对路径会让识别子进程在
    # 别的cwd下找不到文件; UI的QFileDialog天然绝对, 此处防御脚本/API调用)
    todo: list[Path] = []
    for f in files:
        try:
            f = Path(os.path.abspath(str(f)))
        except OSError:
            f = Path(f)
        is_link = _is_link_path(f)
        if is_link and mode != "copy":
            # P1-13: 移动模式拒绝符号链接（不静默移动/改变未选择的目标或链接）；
            # 引用模式也拒绝，避免之后写回/操作沿链接落到未选择的文件对象。
            reason = (t("符号链接不支持移动导入：请先在文件管理器处理链接或改用复制导入",
                        "Symbolic link cannot be moved; resolve it yourself or use copy import")
                      if mode == "move" else
                      t("引用导入不支持符号链接：请使用复制导入（复制目标文件内容）",
                        "Reference import does not support symbolic links; use copy import (copies target content)"))
            stats["failed"] += 1
            stats["failures"].append(_failure(f, "symlink", OSError(reason)))
            if progress_cb:
                progress_cb(stats["added"] + stats["skipped_dup"]
                            + stats["failed"], total, f.name)
            continue
        if f.suffix.lower() in RAW_EXTS and not _paired_raw_ok(f):
            # 拍板 6.3: 孤立纯 RAW 不自动入库，由导入小结提示走临时识别/先出 JPG
            stats["pure_raw_skipped"].append(str(f))
            continue
        if lib.photo_by_path(str(f)) is None:
            todo.append(f)
        else:
            stats["skipped_dup"] += 1
        if progress_cb:
            progress_cb(stats["added"] + stats["skipped_dup"] + stats["failed"], total,
                        t(f"检查 {f.name}", f"Checking {f.name}") )

    # 按内容hash去重(分批查库)
    CHUNK = 400
    stopped = False
    for i in range(0, len(todo), CHUNK):
        if stopped:
            break
        chunk = todo[i:i + CHUNK]
        hashes = {}
        for f in chunk:
            try:
                hashes[f] = file_hash(f)
            except OSError:
                hashes[f] = None
        known = lib.existing_hashes([h for h in hashes.values() if h])
        for f, fh in zip(chunk, hashes.values()):
            # 每张照片处理前检查取消(WP-T T1): 逐张入库本就一张一提交,
            # 停下时已入库的保留
            if should_stop is not None and should_stop():
                stopped = True
                stats["cancelled"] = True
                break
            if fh and fh in known:
                # P2-01: 快速指纹命中后做完整 SHA-256 二次校验，
                # 中间内容不同（首尾/大小相同的碰撞文件）不得误判重复。
                strong_new = None
                try:
                    from .. import media as _media
                    strong_new = _media.strong_file_hash(f)
                    rows = lib.conn.execute(
                        "SELECT id, path, strong_hash FROM photos WHERE file_hash=?",
                        (fh,)).fetchall()
                    same = False
                    for rr in rows:
                        sh = rr["strong_hash"]
                        if not sh:
                            rp = Path(rr["path"])
                            if rp.is_file():
                                try:
                                    sh = _media.strong_file_hash(rp)
                                except OSError:
                                    sh = None
                        if sh and sh == strong_new:
                            same = True
                            break
                    if same:
                        stats["skipped_dup"] += 1
                        continue
                    # 快速指纹碰撞但内容不同：使用基于强哈希的唯一键继续导入
                    if rows:
                        fh = _media.collision_fingerprint(strong_new)
                except OSError:
                    stats["skipped_dup"] += 1
                    continue
                else:
                    pass
            target = f
            jop = None
            lock = S.LibraryLock(lib.root)
            if not lock.acquire():
                stats["failed"] += 1
                stats["failures"].append(_failure(
                    f, "lock", S.SafetyError("library lock busy")))
                if progress_cb:
                    progress_cb(stats["added"] + stats["skipped_dup"]
                                + stats["failed"], total, f.name)
                continue
            try:
                stage = "prepare"
                try:
                    if mode in ("copy", "move") and dest_root:
                        stage = "prepare"
                        try:
                            ex = read_exif(str(f))
                        except Exception:
                            ex = {}
                        try:
                            target = _copy_dest(dest_root, f,
                                                ex.get("dt_original"))
                        except Exception as exc:
                            raise _StageError("prepare", exc)
                        if not fh:
                            try:
                                fh = file_hash(f)
                            except Exception as exc:
                                raise _StageError("read", exc)
                        stage = "file"
                        try:
                            jop = _journal_import_file(
                                lib, f, target, mode, fh, batch_id, ex=ex)
                        except Exception as exc:
                            # helper 内部已自持清理/留证；此处仅记录失败
                            raise _StageError("file", exc)
                    stage = "read"
                    is_vid = is_video(target)
                    try:
                        (fsize, fmtime, fh, ex, w, h,
                         ex_warn, img_warn) = _import_metadata(
                            target, fh, is_vid)
                    except Exception as exc:
                        raise _StageError("read", exc)
                    stage = "db"
                    try:
                        try:
                            from .. import media as _media
                            strong_h = _media.strong_file_hash(target)
                        except OSError:
                            strong_h = None
                        if jop is None:
                            # ref 路径无 ops_journal 兜底：照片登记与 Sidecar
                            # 回填待办必须在同一事务内提交/回滚（A4 返修）。
                            conn = lib.conn
                            try:
                                conn.execute("BEGIN IMMEDIATE")
                                pid = lib.add_photo(
                                    str(target), fh, fsize, fmtime, w, h,
                                    batch_id, strong_hash=strong_h,
                                    commit=False)
                                lib._sidecar_import_pending_add(
                                    [{"photo_id": pid, "file_hash": fh,
                                      "source_folder": str(f.parent)}],
                                    commit=False)
                                conn.commit()
                            except BaseException:
                                try:
                                    if conn.in_transaction:
                                        conn.rollback()
                                except Exception:
                                    pass
                                raise
                        else:
                            pid = lib.add_photo(
                                str(target), fh, fsize, fmtime, w, h, batch_id,
                                strong_hash=strong_h)
                    except Exception as exc:
                        raise _StageError("db", exc)
                except _StageError as se:
                    if jop is not None:
                        try:
                            _abort_import_journal(lib, jop, target=target)
                        except Exception:
                            pass
                    stats["failed"] += 1
                    stats["failures"].append(
                        _failure(f, se.stage, se.exc,
                                 target if str(target) != str(f) else None))
                else:
                    # ---------- 已真正入库：之后的失败只记 warning ----------
                    stats["added"] += 1
                    stats["new_ids"].append(pid)   # WP-T T4 导入小结用
                    if is_link and mode == "copy":
                        # 明确记录：复制模式复制的是链接目标文件内容，链接本身保持不变
                        stats["symlink_dereferenced"].append({
                            "source_link": str(f), "target": str(target),
                            "policy": "copied_target_content_link_unchanged"})
                    imported.append((pid, fh, str(f.parent)))
                    # A4: copy/move 路径在 add_photo 提交后、_finish_import_journal
                    # 删除日志前持久化 Sidecar 回填待办；失败则保留 journal 供
                    # 恢复端据 src/expected_hash 补登记，不静默丢失。ref 路径的
                    # 照片登记+待办已在上面同一事务提交，无需重复写入。
                    pending_ok = True
                    if jop is not None:
                        try:
                            lib._sidecar_import_pending_add(
                                [{"photo_id": pid, "file_hash": fh,
                                  "source_folder": str(f.parent)}], commit=True)
                        except Exception as exc:
                            pending_ok = False
                            stats["warnings"].append(
                                _warning(f, "sidecar_pending", exc))
                    fr_by_pid[pid] = ex.get("rating") or 0
                    known.add(fh)
                    if ex_warn:
                        stats["warnings"].append(ex_warn)
                    if img_warn:
                        stats["warnings"].append(img_warn)
                    # move: DB 写入成功后再删源（跨盘复制落定后源仍在）
                    if jop is not None:
                        journal_done = True
                        if mode == "move" and os.path.exists(str(f)):
                            try:
                                J.delete_verified_source(
                                    lib.root, jop, 0, str(f), str(target))
                            except Exception as exc:
                                stats["warnings"].append(
                                    _warning(f, "src_delete", exc))
                                journal_done = False
                        if journal_done and pending_ok \
                                and not _finish_import_journal(lib, jop):
                            stats["warnings"].append({
                                "path": str(target), "stage": "journal",
                                "error": "JournalError",
                                "reason": "journal finalize failed; kept for recovery"})
                    # 视频标记
                    if is_vid:
                        try:
                            lib.conn.execute(
                                "UPDATE photos SET is_video=1 WHERE id=?", (pid,))
                            lib.conn.commit()
                        except Exception as exc:
                            _rollback_quiet(lib)
                            stats["warnings"].append(
                                _warning(target, "video_flag", exc))
                    # EXIF
                    try:
                        lib.add_exif(pid, ex)
                    except Exception as exc:
                        _rollback_quiet(lib)
                        stats["warnings"].append(
                            _warning(target, "exif", exc))
                    # 鸟点
                    if spot_id is not None:
                        try:
                            lib.set_photo_spot(pid, spot_id)
                        except Exception as exc:
                            _rollback_quiet(lib)
                            stats["warnings"].append(
                                _warning(target, "spot", exc))
                    elif auto_spot and ex.get("gps_lat") is not None \
                            and ex.get("gps_lon") is not None:
                        try:
                            from .spots import auto_assign_spot
                            _sid, created = auto_assign_spot(
                                lib, pid, ex["gps_lat"], ex["gps_lon"])
                            if created:
                                stats["spots_created"] += 1
                        except Exception as exc:
                            _rollback_quiet(lib)
                            stats["warnings"].append(
                                _warning(target, "spot", exc))
                    # 缩略图
                    if not is_vid:   # 视频缩略图走controller抽帧队列
                        try:
                            ensure_thumbnail(lib.root, str(target), fh, 512)
                        except Exception as exc:
                            stats["warnings"].append(
                                _warning(target, "thumbnail", exc))
            finally:
                lock.release()
                if progress_cb:
                    progress_cb(stats["added"] + stats["skipped_dup"]
                                + stats["failed"], total, f.name)

    # 标注随文件夹走(0.8-①): 读源文件夹的 .birdtrace.json 回填
    # (确认码/记录/鸟点/评分/无鸟); 已有编辑优先。引用模式managed目录=
    # 源目录, 之后写回同一份; copy/move的managed目录是库内目标, 导入页
    # 识别完成后的flush会自动在新目录落一份。
    try:
        from .sidecar import apply_for_imports
        # A4: 消费持久待办（settings.sidecar_import_pending），不再依赖内存
        # imported 列表；成功提交 DB 后才从待办移除。
        sidecar_res = apply_for_imports(lib)
        sidecar_res.setdefault("failed", [])
        sidecar_res.setdefault("partial", [])
        stats["sidecar"] = sidecar_res
    except Exception as exc:
        stats["sidecar"] = {"restored": 0, "spots": 0, "folders": 0,
                            "failed": [], "partial": []}
        stats["warnings"].append(_warning("", "sidecar", exc))
    # 文件自带星级带入(2026-12-13): 其他软件(支持 XMP/EXIF 分级的软件/Windows 资源管理器等)
    # 写进照片文件的星级(xmp:Rating/EXIF Rating), 导入时一并带入。
    # 放在 sidecar 回填之后、逐张 _sidecar_touch 之前——这样:
    # ① .birdtrace.json 里已有的星级(鸟迹自己打的) > 文件里的星级:
    #   apply 只填 rating 仍为 0 的行, 与 sidecar「已有编辑优先」同一
    #   原则, 本机/另一台机器的人工评星永远不被文件里的星级覆盖;
    # ② 星级落库后紧接的 sidecar 脏标记会把星级带出 .birdtrace.json。
    try:
        stats["file_rated"] = apply_file_ratings(
            lib, [(pid, stars) for pid, stars in fr_by_pid.items() if stars])
    except Exception as exc:
        stats["file_rated"] = 0
        stats["warnings"].append(_warning("", "rating", exc))
    if imported:
        try:
            lib._mark_dirty_tx(photo_ids=[_pid for _pid, _fh, _src in imported])
            lib.conn.commit()
        except Exception as exc:
            _rollback_quiet(lib)
            stats["warnings"].append(_warning("", "sidecar_dirty", exc))
    try:
        stats["pairs"] = _merge_pairs(lib, batch_id)
    except Exception as exc:
        stats["pairs"] = 0
        stats["warnings"].append(_warning("", "pairs", exc))
    # IMP-002: batches.count 与数据库实际 batch 行数一致（_merge_pairs 可能
    # 删除配对的 RAW 独立行，故在配对之后按实际行数回填）。
    try:
        lib.conn.execute(
            "UPDATE batches SET count=(SELECT COUNT(*) FROM photos "
            "WHERE batch_id=?) WHERE id=?", (batch_id, batch_id))
        lib.conn.commit()
    except Exception:
        _rollback_quiet(lib)
    return stats


# ---------- 文件自带星级(2026-12-13): 导入链与「从照片文件读取星级…」共用 ----------

def file_rating_candidates(lib) -> list[tuple[int, str]]:
    """待补星级候选: 库内 rating 为 0/NULL 且非视频的 (id, path)。
    已评过星的照片一律不进候选——人工评星优先于文件星级。"""
    rows = lib.conn.execute(
        "SELECT id, path FROM photos WHERE IFNULL(rating,0)=0 "
        "AND IFNULL(is_video,0)=0 ORDER BY id").fetchall()
    return [(r["id"], r["path"]) for r in rows]


def collect_file_ratings(candidates: list[tuple[int, str]],
                         progress_cb=None, cancelled_cb=None
                         ) -> list[tuple[int, int]]:
    """逐张 read_rating 收集文件自带星级。只读文件、绝不碰数据库
    (可整段放进后台线程); 文件不存在/无星级跳过。progress_cb(已完成,
    总数)/cancelled_cb()→bool 供界面进度框用。返回 [(photo_id, 星级)]。"""
    out: list[tuple[int, int]] = []
    total = len(candidates)
    for i, (pid, path) in enumerate(candidates, 1):
        if cancelled_cb and cancelled_cb():
            break
        stars = read_rating(path)
        if stars:
            out.append((pid, stars))
        if progress_cb:
            progress_cb(i, total)
    return out


def apply_file_ratings(lib, found: list[tuple[int, int]]) -> int:
    """把 [(photo_id, 星级)] 一次性写库(同一事务, 末尾一次 commit),
    返回实际写入张数。WHERE 限定 rating 仍为 0 且非视频——只补空,
    在鸟迹里已评过星的照片绝不改动; 绝不调用 set_rating(那是人工评星
    入口, 自带逐张 _sidecar_touch), 脏标记由调用方统一 _sidecar_touch。"""
    n = 0
    for pid, stars in found:
        cur = lib.conn.execute(
            "UPDATE photos SET rating=? WHERE id=? AND IFNULL(rating,0)=0 "
            "AND IFNULL(is_video,0)=0",
            (max(0, min(5, int(stars))), pid))
        if cur.rowcount and cur.rowcount > 0:
            n += cur.rowcount
    lib.conn.commit()
    return n


def _merge_pairs(lib, batch_id: int | None = None) -> int:
    """RAW/DNG 同名成对编目（IMP-003 收紧范围）。

    - 只处理本批新导入照片及其所在目录的库内候选；历史上已分别入库的
      JPG+RAW 不会因导入无关照片而被自动合并（历史库不重复处理）；
    - 新 JPG 仍可与库内已有 RAW 配对；新 RAW 与库内已有 JPG 同目录同名
      也可配对（RAW 行按既有口径删除并挂 raw_path/raw_hash 到主文件）；
    - 幂等：raw_path 已挂的 JPG 跳过。返回配对成功数。
    """
    raw_exts = {".arw", ".cr2", ".cr3", ".nef", ".raf", ".orf", ".rw2",
                ".dng", ".pef", ".srw", ".kdc", ".dcr"}
    img_exts = {".jpg", ".jpeg"}
    if batch_id is None:
        row = lib.conn.execute(
            "SELECT MAX(id) AS id FROM batches").fetchone()
        batch_id = row["id"] if row else None
    if batch_id is None:
        return 0
    batch_rows = lib.conn.execute(
        "SELECT id, path, file_hash FROM photos "
        "WHERE batch_id=? AND raw_path IS NULL", (batch_id,)).fetchall()
    if not batch_rows:
        return 0
    batch_ids = {r["id"] for r in batch_rows}
    dirs = {os.path.normcase(str(Path(r["path"]).parent)) for r in batch_rows}
    cand: dict[int, dict] = {r["id"]: r for r in batch_rows}
    # 同目录库内候选（仅查本批涉及的目录，不全库扫描）
    for d in dirs:
        try:
            rows = lib.conn.execute(
                "SELECT id, path, file_hash FROM photos "
                "WHERE raw_path IS NULL AND path LIKE ?", (d + "%",)).fetchall()
        except Exception:
            rows = []
        for r in rows:
            if os.path.normcase(str(Path(r["path"]).parent)) == d:
                cand[r["id"]] = r
    by_key = {}
    for r in cand.values():
        p = Path(r["path"])
        by_key.setdefault(
            (os.path.normcase(str(p.parent)), p.stem.lower(),
             p.suffix.lower()), r)
    n = 0
    used_raw = set()
    for (d, stem, ext), r in list(by_key.items()):
        if ext not in img_exts:
            continue
        for rext in raw_exts:
            mate = by_key.get((d, stem, rext))
            if not mate or mate["id"] in used_raw:
                continue
            # 至少一方属于本批；否则视为历史记录不处理
            if r["id"] not in batch_ids and mate["id"] not in batch_ids:
                continue
            lib.conn.execute(
                "UPDATE photos SET raw_path=?, raw_hash=? WHERE id=?",
                (mate["path"], mate["file_hash"], r["id"]))
            for sql in ("DELETE FROM records WHERE photo_id=?",
                        "DELETE FROM exif WHERE photo_id=?",
                        "DELETE FROM photo_tags WHERE photo_id=?",
                        "DELETE FROM collection_photos WHERE photo_id=?",
                        "DELETE FROM photos WHERE id=?"):
                lib.conn.execute(sql, (mate["id"],))
            lib._mark_dirty_tx(photo_ids=[r["id"]])
            used_raw.add(mate["id"])
            n += 1
            break
    if n:
        lib.conn.commit()
    return n
