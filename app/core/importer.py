# -*- coding: utf-8 -*-
"""Lightroom式导入: 扫描 -> 去重 -> 引用或复制 -> 编目(含EXIF)。

模式:
  ref   引用原位置, 文件不动
  copy  复制到目标目录 <dest>/<拍摄年月>/文件名, 再引用副本
  move  移动到目标目录(Lightroom式), 原位置不再保留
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

# 主导入链可收的扩展名=成品图 + RAW/DNG(1.0冲刺⑧成对编目:
# 同名对JPG做主文件, RAW挂附属; 纯RAW自己当主文件照常识别)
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


def scan_sources(paths: list[Path], recursive: bool = True) -> list[Path]:
    """从文件/文件夹列表收集支持的照片, 保持顺序去重; 一律转为绝对路径
    (引用模式记录的是原位置, 不能受程序启动目录影响)。"""
    out: list[Path] = []
    seen: set[str] = set()
    for p in paths:
        p = Path(p).resolve()
        if p.is_file():
            if p.suffix.lower() in _IMPORT_EXTS:
                key = str(p).lower()
                if key not in seen:
                    seen.add(key)
                    out.append(p)
        elif p.is_dir():
            it = p.rglob("*") if recursive else p.iterdir()
            for f in it:
                if f.is_file() and f.suffix.lower() in _IMPORT_EXTS:
                    key = str(f).lower()
                    if key not in seen:
                        seen.add(key)
                        out.append(f.resolve())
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
    """把源文件字节写入已独占创建并记录身份的 tmp fd；fsync 由调用方/此处完成。"""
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

    返回已落定的 op（文件已到 target，身份/哈希已验证，日志保留到调用方
    完成 DB/收尾后 finalize；若中途抛错由 _abort_import_journal 清理/留证）。
    """
    root = lib.root
    op_type = "import_move" if mode == "move" else "import_copy"
    op_id = J.new_op_id(op_type)
    same_vol = op_type == "import_move" and _same_volume(f, target.parent)
    tmp = target.with_name(".%s.%s.tmp" % (target.name, op_id))
    if ex is None:
        ex = read_exif(str(f))
    w = ex.get("width") or 0
    ht = ex.get("height") or 0
    if not w and not is_video(f):
        with Image.open(f) as im:
            w, ht = im.size
    try:
        st = os.stat(str(f))
        size, mtime = int(st.st_size), float(st.st_mtime)
    except OSError:
        size, mtime = None, None
    op = None
    try:
        fh_sha = S.sha256_file(f)
        fh_db = file_hash(f)
        entry = {"idx": 0, "state": "planned", "src": str(f), "dst": str(target),
                 "expected_hash": fh_sha,
                 "db_file_hash": fh_db, "batch_id": int(batch_id),
                 "width": int(w or 0), "height": int(ht or 0)}
        if not same_vol:
            entry["tmp"] = str(tmp)
        if size is not None:
            entry["size"] = size
        if mtime is not None:
            entry["mtime"] = mtime
        op = J.create_operation(root, op_type, [entry], op_id=op_id)
        J.start_operation(root, op)
        J.record_src_identity(root, op, 0)
        si = op["entries"][0]["src_identity"]
        if op_type == "import_copy":
            fd, ti = J.create_temp_and_record(root, op, 0, tmp, "tmp_identity",
                                              path_field="tmp")
            try:
                _copy_file_to_fd(f, fd)
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass
            _copy_stat_metadata(f, tmp)
            J.verify_copy_complete(root, op, 0, tmp, identity_field="tmp_identity",
                                   state="tmp_ready")
            J.rename_file_verified(root, op, 0, tmp, target,
                                   expected_identity=ti, state="dst_ready")
        else:
            if same_vol:
                J.rename_file_verified(root, op, 0, f, target,
                                       expected_identity=si, state="dst_ready")
            else:
                fd, ti = J.create_temp_and_record(root, op, 0, tmp, "tmp_identity",
                                                  path_field="tmp")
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
                J.delete_verified_source(root, op, 0, f, target)
        return op
    except Exception:
        # 进程内失败（非崩溃）：按身份证明清理自有 tmp / 留证 needs_user；
        # 真正崩溃（SystemExit/进程终止）不经过这里，日志保留供 B1 恢复。
        if op is not None:
            _abort_import_journal(lib, op, target)
        raise


def _abort_import_journal(lib, op, target):
    """失败回滚/留证：仅清理身份已证明的自有 tmp；无法证明或已落定时保留日志。"""
    if op is None:
        return
    try:
        root = lib.root
        entry = op["entries"][0]
        idx = entry.get("idx", 0)
        h, _err = J.entry_hash(entry)
        target = Path(entry.get("dst") or target)
        if target.exists():
            # 目标已存在：若身份/哈希证明是我们落定的，保留日志交给 B1 恢复；
            # 若是外部占用，标记 needs_user 保留现场（绝不覆盖/删除外部文件）。
            owned_target = False
            ident = entry.get("final_identity") or entry.get("tmp_identity")                 or entry.get("src_identity")
            if ident and J.identity_rec_ok(ident) and S.identity_matches(target, ident):
                try:
                    owned_target = J.hash_eq(S.sha256_file(target), h)
                except OSError:
                    owned_target = False
            if not owned_target:
                try:
                    J.set_entry_state(root, op, idx, "needs_user")
                    J.set_op_state(root, op, "needs_user")
                except Exception:
                    pass
            return
        tmp_raw = entry.get("tmp")
        if tmp_raw:
            tmp_path = Path(tmp_raw)
            if tmp_path.exists():
                ident = entry.get("tmp_identity")
                if not J.identity_rec_ok(ident) or not S.identity_matches(tmp_path, ident):
                    try:
                        J.set_entry_state(root, op, idx, "needs_user")
                        J.set_op_state(root, op, "needs_user")
                    except Exception:
                        pass
                    return
                try:
                    os.remove(str(tmp_path))
                except OSError:
                    try:
                        J.set_entry_state(root, op, idx, "needs_user")
                        J.set_op_state(root, op, "needs_user")
                    except Exception:
                        pass
                    return
        # 无文件变化残留：回滚收敛，标记 aborted/终止并删日志
        J.set_entry_state(root, op, idx, "aborted")
        J.finish_operation(root, op)
        J.delete_completed_journal(root, op["op_id"])
    except Exception:
        pass


def _finish_import_journal(lib, op):
    """文件已落定且 DB/收尾完成后持久化 done/completed 并清理日志。"""
    try:
        root = lib.root
        J.set_entry_state(root, op, 0, "done")
        J.finish_operation(root, op)
        J.delete_completed_journal(root, op["op_id"])
    except Exception:
        # 日志最终态写/删失败：保留日志供下次恢复对账（不把成功操作改判失败）
        pass


def import_files(lib: Library, files: list[Path], mode: str = "ref",
                 dest_root: Path | None = None, region_id: str | None = None,
                 spot_id: int | None = None, auto_spot: bool = True,
                 progress_cb=None, should_stop=None) -> dict:
    """执行导入, 返回 {batch_id, added, skipped_dup, failed, spots_created,
    new_ids, cancelled}。

    spot_id     指定鸟点: 本批全部照片挂到该点
    auto_spot   未指定鸟点时按EXIF GPS自动归组(300m, app.core.spots)
    should_stop 无参回调(WP-T T1 可取消导入): 每张照片处理前检查, 返回
                True 就停下; 已入库的保留, stats 加 "cancelled": True
    """
    cur = lib.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) VALUES(?,?,?,0)",
        (mode, str(dest_root) if dest_root else None, region_id))
    batch_id = cur.lastrowid
    lib.conn.commit()

    stats = {"batch_id": batch_id, "added": 0, "skipped_dup": 0, "failed": 0,
             "spots_created": 0, "new_ids": [], "cancelled": False}
    total = len(files)
    hash_cache: dict[str, str] = {}
    imported: list[tuple[int, str, str]] = []   # (pid, hash, 源文件夹)
    fr_by_pid: dict[int, int] = {}   # pid→文件自带星级(read_exif已顺带读出)

    # 先按路径排除已导入的(统一绝对路径: 相对路径会让识别子进程在
    # 别的cwd下找不到文件; UI的QFileDialog天然绝对, 此处防御脚本/API调用)
    todo: list[Path] = []
    for f in files:
        f = f.resolve()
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
            jop = None
            try:
                if fh and fh in known:
                    stats["skipped_dup"] += 1
                    continue
                target = f
                if mode in ("copy", "move") and dest_root:
                    ex = read_exif(str(f))
                    target = _copy_dest(dest_root, f, ex.get("dt_original"))
                    if not fh:
                        fh = file_hash(f)
                    jop = _journal_import_file(lib, f, target, mode, fh,
                                               batch_id, ex=ex)
                    fh = jop["entries"][0].get("db_file_hash") or fh
                fsize = target.stat().st_size
                fmtime = target.stat().st_mtime
                fh = fh or file_hash(target)
                ex = read_exif(str(target))
                w, h = ex.get("width") or 0, ex.get("height") or 0
                if not w and not is_video(target):
                    with Image.open(target) as im:
                        w, h = im.size
                pid = lib.add_photo(str(target), fh, fsize, fmtime, w, h, batch_id)
                if is_video(target):
                    lib.conn.execute(
                        "UPDATE photos SET is_video=1 WHERE id=?", (pid,))
                lib.add_exif(pid, ex)
                if spot_id is not None:
                    lib.set_photo_spot(pid, spot_id)
                elif auto_spot and ex.get("gps_lat") is not None \
                        and ex.get("gps_lon") is not None:
                    from .spots import auto_assign_spot
                    _sid, created = auto_assign_spot(lib, pid,
                                                     ex["gps_lat"], ex["gps_lon"])
                    if created:
                        stats["spots_created"] += 1
                if not is_video(target):   # 视频缩略图走controller抽帧队列
                    ensure_thumbnail(lib.root, str(target), fh, 512)
                imported.append((pid, fh, str(f.parent)))
                fr_by_pid[pid] = ex.get("rating") or 0
                known.add(fh)
                stats["added"] += 1
                stats["new_ids"].append(pid)   # WP-T T4 导入小结用
                if jop is not None:
                    _finish_import_journal(lib, jop)
            except Exception:
                if os.environ.get("BIRDTRACE_IMPORT_DEBUG"):
                    import traceback
                    traceback.print_exc()
                if jop is not None:
                    _abort_import_journal(lib, jop, target)
                stats["failed"] += 1
            if progress_cb:
                progress_cb(stats["added"] + stats["skipped_dup"] + stats["failed"],
                            total, f.name)

    lib.conn.execute("UPDATE batches SET count=? WHERE id=?",
                     (stats["added"], batch_id))
    lib.conn.commit()
    # 标注随文件夹走(0.8-①): 读源文件夹的 .birdtrace.json 回填
    # (确认码/记录/鸟点/评分/无鸟); 已有编辑优先。引用模式managed目录=
    # 源目录, 之后写回同一份; copy/move的managed目录是库内目标, 导入页
    # 识别完成后的flush会自动在新目录落一份。
    try:
        from .sidecar import apply_for_imports
        stats["sidecar"] = apply_for_imports(lib, imported)
    except Exception:
        stats["sidecar"] = {"restored": 0, "spots": 0, "folders": 0}
    # 文件自带星级带入(2026-12-13): 其他软件(Lightroom/Windows资源管理器等)
    # 写进照片文件的星级(xmp:Rating/EXIF Rating), 导入时一并带入。
    # 放在 sidecar 回填之后、逐张 _sidecar_touch 之前——这样:
    # ① .birdtrace.json 里已有的星级(鸟迹自己打的) > 文件里的星级:
    #   apply 只填 rating 仍为 0 的行, 与 sidecar「已有编辑优先」同一
    #   原则, 本机/另一台机器的人工评星永远不被文件里的星级覆盖;
    # ② 星级落库后紧接的 sidecar 脏标记会把星级带出 .birdtrace.json。
    try:
        stats["file_rated"] = apply_file_ratings(
            lib, [(pid, stars) for pid, stars in fr_by_pid.items() if stars])
    except Exception:
        stats["file_rated"] = 0
    for _pid, _fh, _src in imported:
        lib._sidecar_touch(photo_ids=[_pid])
    try:
        stats["pairs"] = _merge_pairs(lib)
    except Exception:
        stats["pairs"] = 0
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


def _merge_pairs(lib) -> int:
    """RAW/DNG同名成对编目(1.0冲刺⑧, 0.9.0第8条拍板): 本次导入的新照片
    里 同目录同stem的 JPG主文件+RAW附属(DxO降噪DNG/相机RAW) → JPG做主
    文件(识别/美学/缩略图照常, 时间线显示一次), RAW挂 raw_path/raw_hash
    (附属, 不独立参与识别); 只有RAW无JPG时RAW自己当主文件照常识别。
    历史库不受影响(只处理本次导入, 幂等: raw_path已挂的跳过)。"""
    raw_exts = {".arw", ".cr2", ".cr3", ".nef", ".raf", ".orf", ".rw2",
                ".dng", ".pef", ".srw", ".kdc", ".dcr"}
    img_exts = {".jpg", ".jpeg"}
    # 扫全库未挂raw且成对的(jpg侧)——幂等安全(已挂raw_path的jpg跳过)
    rows = lib.conn.execute(
        "SELECT id, path, file_hash FROM photos WHERE raw_path IS NULL").fetchall()
    by_key = {}
    for r in rows:
        p = Path(r["path"])
        by_key.setdefault((str(p.parent).lower(), p.stem.lower(), p.suffix.lower()),
                          r)
    n = 0
    used_raw = set()
    for (d, stem, ext), r in by_key.items():
        if ext not in img_exts:
            continue
        for rext in raw_exts:
            mate = by_key.get((d, stem, rext))
            if mate and mate["id"] not in used_raw:
                lib.conn.execute(
                    "UPDATE photos SET raw_path=?, raw_hash=? WHERE id=?",
                    (mate["path"], mate["file_hash"], r["id"]))
                # 附属行删除: 识别记录/EXIF/标签/作品集关联显式清(与
                # remove_photo同口径), 避免时间线重复出现
                for sql in ("DELETE FROM records WHERE photo_id=?",
                            "DELETE FROM exif WHERE photo_id=?",
                            "DELETE FROM photo_tags WHERE photo_id=?",
                            "DELETE FROM collection_photos WHERE photo_id=?",
                            "DELETE FROM photos WHERE id=?"):
                    lib.conn.execute(sql, (mate["id"],))
                lib._sidecar_touch(photo_ids=[r["id"]])
                used_raw.add(mate["id"])
                n += 1
                break
    if n:
        lib.conn.commit()
    return n
