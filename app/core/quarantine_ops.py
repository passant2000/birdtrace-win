# -*- coding: utf-8 -*-
"""隔离区移动/恢复的可恢复操作日志与跨磁盘安全流程（P1-08）。

状态机：
  planned -> files_ready (目标已复制/改名并校验，源仍保留或同卷已改名)
          -> db_committed (数据库事务已提交)
          -> done (跨卷源文件在确认 DB 后清理)

每个操作在 <库>/quarantine_ops/<op>.json 原子记录；恢复时根据日志、
文件指纹与数据库实际状态判断推进到哪一步，能回滚回滚、能完成完成，
绝不删除未在目标校验成功且 DB 确认前的源文件。
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path

from ..i18n import t
from .db_safety import sha256_file, write_replace_atomic
from .fs_safety import (InterProcessFileLock, canonical_path,
                        is_reparse_point, norm_key)

JOURNAL_DIR_NAME = "quarantine_ops"
LOCK_NAME = ".lock"
LOCK_WAIT = 5.0
# A5/R1: 合法隔离目录名（中文/英文界面切换后历史日志仍可恢复）
_QUARANTINE_DIR_NAMES = ("隔离区", "Quarantine")
_QP_TMP_SUFFIX_RE = re.compile(r"^[0-9a-fA-F]{4,32}$")


def _journal_dir(root) -> Path:
    return Path(root) / JOURNAL_DIR_NAME


def _journal_path(root, op_id) -> Path:
    return _journal_dir(root) / (op_id + ".json")


def _strip_private(obj):
    """R1: 内存里的校验上下文 (_allowed_dirs 等) 不写入磁盘日志。"""
    if isinstance(obj, dict):
        return {k: _strip_private(v) for k, v in obj.items()
                if not (isinstance(k, str) and k.startswith("_"))}
    if isinstance(obj, list):
        return [_strip_private(x) for x in obj]
    return obj


def _write_journal(root, op: dict):
    jd = _journal_dir(root)
    jd.mkdir(parents=True, exist_ok=True)
    data = json.dumps(_strip_private(op), ensure_ascii=False,
                      indent=1).encode("utf-8")
    write_replace_atomic(_journal_path(root, op["op_id"]), data)


def _remove_journal(root, op_id):
    try:
        _journal_path(root, op_id).unlink()
    except FileNotFoundError:
        pass


def _all_terminal(op: dict) -> bool:
    return all(e.get("state") in ("done", "rolled_back")
               for e in op.get("entries") or [])


def _same_volume(a, b) -> bool:
    try:
        return os.stat(str(a)).st_dev == os.stat(str(b)).st_dev
    except OSError:
        da, db = os.path.splitdrive(os.path.abspath(str(a)))
        db2, _ = os.path.splitdrive(os.path.abspath(str(b)))
        return os.path.normcase(da) == os.path.normcase(db2)


def _verify_file(path, sha: str, size: int) -> bool:
    try:
        p = Path(path)
        if not p.is_file() or p.stat().st_size != int(size):
            return False
        return sha256_file(p).lower() == str(sha).lower()
    except OSError:
        return False


def _copy_verify(src: Path, dst: Path, sha: str, size: int) -> None:
    """跨卷：唯一临时名复制 → fsync → 校验哈希/大小 → 不覆盖原子落定。"""
    if os.path.lexists(str(dst)):
        raise FileExistsError("destination exists: %s" % dst)
    tmp = dst.parent / (".%s.qpart-%s" % (dst.name, uuid.uuid4().hex[:8]))
    try:
        h = sha256_file(src)
        if h.lower() != str(sha).lower():
            raise OSError("source hash changed before copy: %s" % src)
        with open(str(src), "rb") as fi, open(str(tmp), "xb") as fo:
            while True:
                chunk = fi.read(1 << 20)
                if not chunk:
                    break
                fo.write(chunk)
            fo.flush()
            os.fsync(fo.fileno())
        if not _verify_file(tmp, sha, size):
            raise OSError("copied temp verification failed: %s" % tmp)
        if os.path.lexists(str(dst)):
            raise FileExistsError("destination appeared during copy: %s" % dst)
        os.replace(str(tmp), str(dst))
        if not _verify_file(dst, sha, size):
            raise OSError("destination verification failed: %s" % dst)
    except BaseException:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def _move_file_verified(src: Path, dst: Path, sha: str, size: int) -> str:
    """执行单文件移动/复制并校验；返回 mode（same_volume/cross_volume）。"""
    if os.path.lexists(str(dst)):
        raise FileExistsError("destination already exists: %s" % dst)
    if not src.is_file():
        raise FileNotFoundError("source missing: %s" % src)
    if not _verify_file(src, sha, size):
        raise OSError("source verification failed: %s" % src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if _same_volume(src, dst.parent):
        os.rename(str(src), str(dst))
        if not _verify_file(dst, sha, size):
            raise OSError("renamed destination verification failed: %s" % dst)
        return "same_volume"
    _copy_verify(src, dst, sha, size)
    return "cross_volume"


def _reparse_in_path(path) -> bool:
    """R1: 路径自身或任一现存祖先是否符号链接/junction/reparse point。"""
    try:
        p = Path(os.path.abspath(str(path)))
    except Exception:
        return True
    cur = p
    for _ in range(512):
        try:
            if os.path.lexists(str(cur)) and is_reparse_point(cur):
                return True
        except Exception:
            return True
        parent = cur.parent
        if parent == cur:
            return False
        cur = parent
    return True


def _allowed_dir_list(allowed_dirs) -> list[str]:
    out = []
    for d in allowed_dirs or []:
        try:
            out.append(norm_key(Path(d)))
        except Exception:
            continue
    return out


def _in_allowed_dir(allowed_dirs, parent) -> bool:
    allowed = _allowed_dir_list(allowed_dirs)
    if not allowed:
        return False
    try:
        key = norm_key(Path(parent))
    except Exception:
        return False
    return key in allowed


def _valid_qpart_name(name: str, dst_name: str) -> bool:
    prefix = "." + str(dst_name) + ".qpart-"
    if not isinstance(name, str) or not name.startswith(prefix):
        return False
    suffix = name[len(prefix):]
    return bool(_QP_TMP_SUFFIX_RE.match(suffix))


def _validate_tmp_value(tmp_value, dst_value) -> str:
    """R1: tmp 必须位于已验证目标文件的同目录且符合受管 .qpart 命名。"""
    if tmp_value is None:
        return ""
    if not _valid_abs_path(tmp_value):
        return "tmp invalid path"
    try:
        tmp = Path(tmp_value)
        dst = Path(dst_value)
    except Exception:
        return "tmp invalid path"
    if str(tmp_value).endswith(("/", "\\")) or not tmp.name \
            or tmp.name in (".", ".."):
        return "tmp invalid filename"
    if _reparse_in_path(tmp_value):
        return "tmp path contains symlink/junction/reparse point"
    try:
        same_parent = norm_key(tmp.parent) == norm_key(dst.parent)
    except Exception:
        return "tmp path normalization failed"
    if not same_parent:
        return "tmp is outside verified operation directory: %s" % tmp
    if not _valid_qpart_name(tmp.name, dst.name):
        return "tmp filename is not a legal managed temp name: %s" % tmp.name
    return ""


def _cleanup_tmp(paths, allowed_dirs=None, dst_path=None):
    """R1: 仅清理经过验证的操作目录内、匹配受管命名的临时文件。"""
    if dst_path is None or not _in_allowed_dir(
            allowed_dirs, Path(dst_path).parent):
        return
    for tmp in paths or []:
        if not tmp:
            continue
        perr = _validate_tmp_value(tmp, dst_path)
        if perr:
            continue
        try:
            p = Path(tmp)
            if p.is_file() and not is_reparse_point(p):
                p.unlink()
        except OSError:
            pass


def _cleanup_qparts_for(f: dict, allowed_dirs=None):
    """R1: 只在已验证的操作目录清理受管 .qpart 临时文件，不再仅凭日志 dst 清理。"""
    if not allowed_dirs:
        return
    try:
        dst = Path(f["dst"])
        if not _in_allowed_dir(allowed_dirs, dst.parent):
            return
        if _reparse_in_path(dst.parent):
            return
        if not dst.parent.is_dir():
            return
        for p in dst.parent.iterdir():
            if not _valid_qpart_name(p.name, dst.name):
                continue
            try:
                if p.is_file() and not is_reparse_point(p):
                    p.unlink()
            except OSError:
                pass
    except OSError:
        pass


def _file_rollback(f: dict, allowed_dirs=None) -> str:
    """把单个已移动/复制的文件恢复原位；返回错误消息（空串=成功）。

    R1: 无已验证操作目录上下文 / 路径含链接或越界时 fail closed，不移动不删除。
    """
    if not allowed_dirs:
        return "cannot rollback: missing validated operation directory context"
    src = Path(f["src"])
    dst = Path(f["dst"])
    if not _in_allowed_dir(allowed_dirs, dst.parent):
        return "cannot rollback: destination outside verified operation directory: %s" % dst
    if _reparse_in_path(src) or _reparse_in_path(dst):
        return "cannot rollback: symlink/junction/reparse point in path"
    tmperr = _validate_tmp_value(f.get("tmp"), f["dst"])
    if tmperr:
        return "cannot rollback: %s" % tmperr
    sha = f["sha256"]
    size = f["size"]
    mode = f.get("mode") or (
        "same_volume" if _same_volume(src, dst.parent) else "cross_volume")
    try:
        src_e = os.path.lexists(str(src))
        dst_e = os.path.lexists(str(dst))
        if dst_e and not src_e:
            if mode == "same_volume":
                if not _verify_file(dst, sha, size):
                    return "cannot rollback: moved file changed: %s" % dst
                src.parent.mkdir(parents=True, exist_ok=True)
                if os.path.lexists(str(src)):
                    return "cannot rollback: original path occupied: %s" % src
                os.rename(str(dst), str(src))
            else:
                return "cross-volume source missing, copy kept at %s" % dst
        elif dst_e and src_e:
            if not _verify_file(dst, sha, size):
                return "cannot remove changed destination copy: %s" % dst
            os.remove(str(dst))
        elif not dst_e and not src_e:
            return "both source and destination missing: %s" % src
        _cleanup_tmp([f.get("tmp")], allowed_dirs, f["dst"])
        _cleanup_qparts_for(f, allowed_dirs)
        f["tmp"] = None
        return ""
    except OSError as exc:
        return str(exc)


def _rollback_entry_files(entry: dict) -> list[str]:
    allowed = entry.get("_allowed_dirs")
    if not allowed:
        return ["cannot rollback: missing validated operation directory context"]
    errs = []
    for f in reversed(entry.get("files") or []):
        err = _file_rollback(f, allowed)
        if err:
            errs.append(err)
    return errs


def _cleanup_committed_entry(entry: dict):
    """DB 已确认提交后：跨卷清理源文件（校验哈希一致才删）；同卷无源可删。

    R1: 必须带经过验证的 allowed_dirs；路径含链接/越界/临时文件不合法时 fail closed。
    """
    allowed = entry.get("_allowed_dirs")
    if not allowed:
        raise OSError("unvalidated cleanup context for committed quarantine entry")
    warnings = []
    for f in entry.get("files") or []:
        src = Path(f["src"])
        dst = Path(f["dst"])
        if not _in_allowed_dir(allowed, dst.parent):
            raise OSError("committed destination outside verified operation directory: %s" % dst)
        if _reparse_in_path(src) or _reparse_in_path(dst):
            raise OSError("committed path contains symlink/junction/reparse point")
        tmperr = _validate_tmp_value(f.get("tmp"), f["dst"])
        if tmperr:
            raise OSError("invalid temp path in committed entry: %s" % tmperr)
        if not _verify_file(dst, f["sha256"], f["size"]):
            raise OSError("committed destination missing/changed: %s" % dst)
        if f.get("mode") == "cross_volume":
            if os.path.lexists(str(src)):
                if _verify_file(src, f["sha256"], f["size"]):
                    os.remove(str(src))
                    f["state"] = "source_cleaned"
                else:
                    # 外部修改了源文件：不删除，保留两者的内容，不丢数据
                    f["state"] = "source_kept_changed"
                    warnings.append(
                        "source changed after copy, kept both: %s" % src)
        else:
            if os.path.lexists(str(src)):
                # 同卷不应同时存在；不删除源，避免丢数据
                f["state"] = "source_kept"
                warnings.append("source still exists after DB commit: %s" % src)
            else:
                f["state"] = "source_cleaned"
        _cleanup_tmp([f.get("tmp")], allowed, f["dst"])
        _cleanup_qparts_for(f, allowed)
        f["tmp"] = None
    return warnings


def _commit_move_db(lib, op: dict, entry: dict):
    """数据库事务：更新 photos 路径(+raw_path)、写 quarantine 行、标 dirty。"""
    conn = lib.conn
    files = {f["role"]: f for f in entry["files"]}
    fm = files["main"]
    fr = files.get("raw")
    row = conn.execute(
        "SELECT path, raw_path, pick, pick_note FROM photos WHERE id=?",
        (entry["photo_id"],)).fetchone()
    if not row:
        raise RuntimeError("photo record missing: %s" % entry["photo_id"])
    if norm_key(row["path"]) != norm_key(fm["src"]):
        raise RuntimeError("photo path changed concurrently: %s" % row["path"])
    try:
        new_raw = fr["dst"] if fr else (row["raw_path"] if "raw_path" in row.keys() else None)
        cur = conn.execute(
            "UPDATE photos SET path=?, raw_path=? WHERE id=? AND path=?",
            (fm["dst"], new_raw, entry["photo_id"], row["path"]))
        if cur.rowcount != 1:
            raise RuntimeError("photo path update affected %d rows" % cur.rowcount)
        prev_pick = None if (row["pick"] or "") == "reject" \
            else (row["pick"] or "")
        if prev_pick is None:
            conn.execute(
                "INSERT INTO quarantine(photo_id, op_no, quar_path, "
                "orig_path, file_hash, raw_quar_path, raw_orig_path, raw_hash) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (entry["photo_id"], op["op_id"], fm["dst"], fm["src"],
                 entry.get("file_hash") or fm["sha256"],
                 fr["dst"] if fr else None, fr["src"] if fr else None,
                 (entry.get("raw_hash") or fr["sha256"]) if fr else None))
        else:
            conn.execute(
                "UPDATE photos SET pick='reject' WHERE id=?",
                (entry["photo_id"],))
            conn.execute(
                "INSERT INTO quarantine(photo_id, op_no, quar_path, "
                "orig_path, file_hash, prev_pick, prev_note, "
                "raw_quar_path, raw_orig_path, raw_hash) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (entry["photo_id"], op["op_id"], fm["dst"], fm["src"],
                 entry.get("file_hash") or fm["sha256"],
                 prev_pick, row["pick_note"] or "",
                 fr["dst"] if fr else None, fr["src"] if fr else None,
                 (entry.get("raw_hash") or fr["sha256"]) if fr else None))
        lib._mark_dirty_tx(photo_ids=[entry["photo_id"]])
        conn.commit()
    except BaseException:
        try:
            conn.rollback()
        except Exception:
            pass
        raise


def _commit_restore_db(lib, op: dict, entry: dict):
    conn = lib.conn
    files = {f["role"]: f for f in entry["files"]}
    fm = files["main"]
    fr = files.get("raw")
    qrow = conn.execute(
        "SELECT id, photo_id, quar_path, orig_path, prev_pick, prev_note, "
        "raw_quar_path, raw_orig_path FROM quarantine "
        "WHERE id=? AND restored_at IS NULL", (entry["qid"],)).fetchone()
    if not qrow:
        raise RuntimeError("quarantine record missing or already restored")
    if qrow["photo_id"] is None:
        raise RuntimeError("linked photo was removed")
    prow = conn.execute("SELECT path, raw_path FROM photos WHERE id=?",
                        (qrow["photo_id"],)).fetchone()
    if not prow:
        raise RuntimeError("linked photo record missing")
    if norm_key(prow["path"]) not in (
            norm_key(fm["src"]), norm_key(fm["dst"])):
        raise RuntimeError("photo path changed concurrently: %s" % prow["path"])
    try:
        new_raw = fr["dst"] if fr else (
            prow["raw_path"] if "raw_path" in prow.keys() else None)
        cur = conn.execute(
            "UPDATE photos SET path=?, raw_path=? WHERE id=? AND path=?",
            (fm["dst"], new_raw, qrow["photo_id"], prow["path"]))
        if cur.rowcount != 1:
            raise RuntimeError("photo path restore affected %d rows" % cur.rowcount)
        if qrow["prev_pick"] is not None:
            conn.execute(
                "UPDATE photos SET pick=?, pick_note=? WHERE id=?",
                (qrow["prev_pick"], qrow["prev_note"] or "", qrow["photo_id"]))
        cur2 = conn.execute(
            "UPDATE quarantine SET restored_at=datetime('now','localtime') "
            "WHERE id=? AND restored_at IS NULL", (entry["qid"],))
        if cur2.rowcount != 1:
            raise RuntimeError("quarantine restore update affected %d rows" % cur2.rowcount)
        lib._mark_dirty_tx(photo_ids=[qrow["photo_id"]])
        conn.commit()
    except BaseException:
        try:
            conn.rollback()
        except Exception:
            pass
        raise


def _new_op_id(prefix="Q"):
    return prefix + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]


def _entry_files_for_photo(lib, pid, r, dest_dir: Path, used: set,
                           reverse=False):
    """构造主文件(+RAW)文件清单；reverse=恢复时目标为 orig 路径。"""
    src_main = Path(r["path"])
    raw_src = None
    if "raw_path" in r.keys() and r["raw_path"]:
        raw_src = Path(r["raw_path"])
    files = []
    main_dst = dest_dir / src_main.name
    k = 1
    while str(main_dst) in used or os.path.lexists(str(main_dst)):
        main_dst = dest_dir / ("%s_%d%s" % (src_main.stem, k, src_main.suffix))
        k += 1
    if not src_main.is_file():
        raise FileNotFoundError("source file missing: %s" % src_main)
    if raw_src is not None and not raw_src.is_file():
        raise FileNotFoundError("RAW attachment missing: %s" % raw_src)
    used.add(str(main_dst))
    main_sha = sha256_file(src_main)
    main_size = src_main.stat().st_size
    files.append({"role": "main", "src": str(src_main), "dst": str(main_dst),
                  "sha256": main_sha, "size": main_size,
                  "mode": "", "state": "planned", "tmp": None})
    if raw_src is not None:
        raw_dst = dest_dir / raw_src.name
        k = 1
        while str(raw_dst) in used or os.path.lexists(str(raw_dst)):
            raw_dst = dest_dir / ("%s_%d%s" % (raw_src.stem, k, raw_src.suffix))
            k += 1
        used.add(str(raw_dst))
        raw_sha = sha256_file(raw_src)
        raw_size = raw_src.stat().st_size
        files.append({"role": "raw", "src": str(raw_src), "dst": str(raw_dst),
                      "sha256": raw_sha, "size": raw_size,
                      "mode": "", "state": "planned", "tmp": None})
    return files


def _recover_move_entry(lib, op, entry):
    """恢复一个 move entry：返回 (state, warnings, error)。"""
    files = entry.get("files") or []
    fm = next((f for f in files if f.get("role") == "main"), None)
    if not fm:
        return "rolled_back", [], ""
    prow = lib.conn.execute("SELECT path FROM photos WHERE id=?",
                            (entry["photo_id"],)).fetchone()
    qrow = lib.conn.execute(
        "SELECT 1 FROM quarantine WHERE op_no=? AND photo_id=?",
        (op.get("op_id"), entry["photo_id"])).fetchone()
    committed = bool(
        prow and qrow and norm_key(prow["path"]) == norm_key(fm["dst"]))
    if committed:
        try:
            warns = _cleanup_committed_entry(entry)
            return "done", warns, ""
        except Exception as exc:
            return "db_committed", [], str(exc)
    # 未提交：若 DB 路径已变成别的值，不能猜
    if prow and norm_key(prow["path"]) != norm_key(fm["src"]):
        return "failed", [], "photo path inconsistent during recovery: %s" % prow["path"]
    errs = _rollback_entry_files(entry)
    if errs:
        return "failed", [], "; ".join(errs)
    return "rolled_back", [], ""


def _recover_restore_entry(lib, op, entry):
    files = entry.get("files") or []
    fm = next((f for f in files if f.get("role") == "main"), None)
    if not fm:
        return "rolled_back", [], ""
    qrow = lib.conn.execute(
        "SELECT id, photo_id, quar_path, orig_path, restored_at "
        "FROM quarantine WHERE id=?", (entry["qid"],)).fetchone()
    prow = None
    if qrow and qrow["photo_id"] is not None:
        prow = lib.conn.execute("SELECT path FROM photos WHERE id=?",
                                (qrow["photo_id"],)).fetchone()
    committed = bool(
        qrow and qrow["restored_at"] and prow
        and norm_key(prow["path"]) == norm_key(fm["dst"]))
    if committed:
        try:
            warns = _cleanup_committed_entry(entry)
            return "done", warns, ""
        except Exception as exc:
            return "db_committed", [], str(exc)
    if qrow and qrow["restored_at"]:
        return "failed", [], "quarantine restored_at set but photo path inconsistent"
    errs = _rollback_entry_files(entry)
    if errs:
        return "failed", [], "; ".join(errs)
    return "rolled_back", [], ""


_SHA_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_OP_KINDS = ("move", "restore")
_ENTRY_STATES = {"planned", "files_ready", "db_committed", "done",
                 "rolled_back", "failed"}
_FILE_STATES = {"planned", "dst_ready", "source_cleaned", "source_kept",
                "source_kept_changed"}
_FILE_MODES = {"", "same_volume", "cross_volume"}
_OP_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _valid_abs_path(v) -> bool:
    if not isinstance(v, str) or not v.strip() or "\x00" in v:
        return False
    try:
        return os.path.isabs(v)
    except Exception:
        return False


def _row_value(row, key):
    try:
        return row[key]
    except Exception:
        return None


def _same_journal_path(a, b) -> bool:
    if not _valid_abs_path(a) or not _valid_abs_path(b):
        return False
    try:
        return norm_key(a) == norm_key(b)
    except Exception:
        return False


def _safe_file_component(v) -> bool:
    if not isinstance(v, str) or not v.strip() or str(v).endswith(("/", "\\")):
        return False
    try:
        p = Path(v)
        return bool(p.name) and p.name not in (".", "..")
    except Exception:
        return False


def _is_legal_move_dst(root, op_id, dst) -> bool:
    if not _valid_abs_path(dst) or not _safe_file_component(dst):
        return False
    if _reparse_in_path(dst):
        return False
    try:
        dstp = Path(dst)
        parent_key = norm_key(dstp.parent)
        rootp = Path(root)
        croot = canonical_path(rootp)
        cdst = canonical_path(dstp)
        if norm_key(cdst) == norm_key(croot):
            return False
        try:
            if os.path.commonpath([norm_key(croot), norm_key(cdst)]) \
                    != norm_key(croot):
                return False
        except ValueError:
            return False
        for lang in _QUARANTINE_DIR_NAMES:
            exp = rootp / lang / op_id
            if parent_key == norm_key(exp):
                return True
    except Exception:
        return False
    return False


def _validate_move_semantics(lib, op, entry) -> str:
    """R1: move 日志路径归属校验（DB 路径 + 本次 op 隔离目录）。"""
    root = Path(lib.root)
    pid = entry["photo_id"]
    files = entry["files"]
    by_role = {f["role"]: f for f in files}
    fm = by_role.get("main")
    fr = by_role.get("raw")
    if fm is None:
        return "move entry missing main file"
    for f in files:
        if not _safe_file_component(f.get("src")):
            return "move source has invalid filename: %r" % (f.get("src"),)
        if not _safe_file_component(f.get("dst")):
            return "move destination has invalid filename: %r" % (f.get("dst"),)
        if _reparse_in_path(f["src"]) or _reparse_in_path(f["dst"]):
            return "move path contains symlink/junction/reparse point"
        if not _is_legal_move_dst(root, op["op_id"], f["dst"]):
            return "move dst is outside this quarantine operation directory: %s" % f["dst"]
        terr = _validate_tmp_value(f.get("tmp"), f["dst"])
        if terr:
            return terr

    prow = lib.conn.execute(
        "SELECT path, raw_path FROM photos WHERE id=?", (pid,)).fetchone()
    if not prow:
        return "move photo_id %s not found in database" % pid
    db_path = prow["path"]
    db_raw = _row_value(prow, "raw_path")
    if not _valid_abs_path(db_path):
        return "database photo path is invalid"
    qrows = lib.conn.execute(
        "SELECT id, photo_id, op_no, quar_path, orig_path, restored_at, "
        "raw_quar_path, raw_orig_path FROM quarantine "
        "WHERE op_no=? AND photo_id=?", (op["op_id"], pid)).fetchall()
    if len(qrows) > 1:
        return "multiple quarantine records for move op/photo"
    qrow = qrows[0] if qrows else None

    main_src_match = _same_journal_path(fm["src"], db_path)
    main_dst_match = _same_journal_path(fm["dst"], db_path)
    if main_src_match:
        # 未提交状态：DB 仍指向原路径，且不应有本 op 的隔离记录
        if qrow is not None:
            return "move photo path is original but quarantine record already exists"
        if db_raw:
            if fr is None:
                return "move journal missing raw entry for database raw_path"
            if not _same_journal_path(fr["src"], db_raw):
                return "move raw src does not match database raw_path"
        else:
            if fr is not None:
                return "move journal has raw entry but database raw_path is empty"
    elif main_dst_match:
        # 已提交状态：DB 指向隔离目标，必须有匹配的 quarantine 记录
        if qrow is None:
            return "move dst matches photo path but quarantine record is missing"
        if not _same_journal_path(qrow["orig_path"], fm["src"]):
            return "move main src does not match quarantine.orig_path"
        if not _same_journal_path(qrow["quar_path"], fm["dst"]):
            return "move main dst does not match quarantine.quar_path"
        rq = _row_value(qrow, "raw_quar_path")
        ro = _row_value(qrow, "raw_orig_path")
        if db_raw:
            if fr is None:
                return "move journal missing raw entry for committed raw_path"
            if not _same_journal_path(fr["dst"], db_raw):
                return "move raw dst does not match database raw_path"
            if not (rq and ro and _same_journal_path(fr["src"], ro)
                    and _same_journal_path(fr["dst"], rq)):
                return "move raw paths do not match quarantine RAW record"
        else:
            if fr is not None:
                return "move journal has raw entry but database raw_path is empty"
            if rq or ro:
                return "quarantine RAW record present but database raw_path is empty"
    else:
        return "move main src/dst does not match database photo path"
    return ""


def _validate_restore_semantics(lib, op, entry) -> str:
    """R1: restore 日志路径归属校验（quarantine 记录逐项 + 照片记录）。"""
    pid = entry["photo_id"]
    qid = entry["qid"]
    qrow = lib.conn.execute(
        "SELECT id, photo_id, op_no, quar_path, orig_path, restored_at, "
        "raw_quar_path, raw_orig_path FROM quarantine WHERE id=?",
        (qid,)).fetchone()
    if not qrow:
        return "restore qid %s not found in quarantine database" % qid
    if qrow["photo_id"] is None or int(qrow["photo_id"]) != int(pid):
        return "restore photo_id %s does not match quarantine record" % pid
    files = entry["files"]
    by_role = {f["role"]: f for f in files}
    fm = by_role.get("main")
    fr = by_role.get("raw")
    if fm is None:
        return "restore entry missing main file"
    for f in files:
        if not _safe_file_component(f.get("src")):
            return "restore source has invalid filename: %r" % (f.get("src"),)
        if not _safe_file_component(f.get("dst")):
            return "restore destination has invalid filename: %r" % (f.get("dst"),)
        if _reparse_in_path(f["src"]) or _reparse_in_path(f["dst"]):
            return "restore path contains symlink/junction/reparse point"
        terr = _validate_tmp_value(f.get("tmp"), f["dst"])
        if terr:
            return terr
    if not _same_journal_path(fm["src"], qrow["quar_path"]):
        return "restore main src does not match quarantine.quar_path"
    if not _same_journal_path(fm["dst"], qrow["orig_path"]):
        return "restore main dst does not match quarantine.orig_path"
    rq = _row_value(qrow, "raw_quar_path")
    ro = _row_value(qrow, "raw_orig_path")
    if rq or ro:
        if not (rq and ro):
            return "quarantine RAW path pair is incomplete"
        if fr is None:
            return "restore journal missing raw entry for quarantine RAW paths"
        if not _same_journal_path(fr["src"], rq):
            return "restore raw src does not match quarantine.raw_quar_path"
        if not _same_journal_path(fr["dst"], ro):
            return "restore raw dst does not match quarantine.raw_orig_path"
    elif fr is not None:
        return "restore journal has raw entry but quarantine record has no RAW paths"
    prow = lib.conn.execute(
        "SELECT path, raw_path FROM photos WHERE id=?", (pid,)).fetchone()
    if not prow:
        return "restore photo record missing from database"
    db_path = prow["path"]
    if not _valid_abs_path(db_path):
        return "restore database photo path is invalid"
    if not (_same_journal_path(db_path, fm["src"])
            or _same_journal_path(db_path, fm["dst"])):
        return "restore photo path inconsistent with quarantine record/journal"
    if fr is not None:
        db_raw = _row_value(prow, "raw_path")
        if not db_raw or not (_same_journal_path(db_raw, fr["src"])
                             or _same_journal_path(db_raw, fr["dst"])):
            return "restore database raw_path inconsistent with journal"
    return ""


def _validate_journal_op(jp: Path, op, lib=None) -> str:
    """A5/R1: 严格校验日志结构；传入 lib 时进一步校验路径归属/DB 一致性。"""
    if not isinstance(op, dict):
        return "journal root is not an object"
    fmt = op.get("format")
    if fmt != "quarantine-op/1":
        return "unsupported/invalid format: %r" % (fmt,)
    op_id = op.get("op_id")
    if not isinstance(op_id, str) or not _OP_ID_RE.match(op_id) \
            or op_id in (".", ".."):
        return "invalid op_id"
    if jp.stem != op_id:
        return "op_id does not match journal filename"
    kind = op.get("kind")
    if kind not in _OP_KINDS:
        return "unknown operation kind: %r" % (kind,)
    if "created_at" in op and op.get("created_at") is not None \
            and not isinstance(op.get("created_at"), str):
        return "created_at must be string"
    if "state" in op and op.get("state") is not None:
        st = op.get("state")
        if st not in ("running", "planned", "files_ready", "db_committed",
                      "done", "rolled_back", "failed"):
            return "invalid op state: %r" % (st,)
    entries = op.get("entries")
    if not isinstance(entries, list) or not entries:
        return "entries must be a non-empty list"
    seen_idx = set()
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            return "entries[%d] is not an object" % i
        idx = e.get("idx")
        if isinstance(idx, bool) or not isinstance(idx, int) or idx < 0:
            return "entries[%d].idx invalid" % i
        if idx in seen_idx:
            return "duplicate entry idx: %s" % idx
        seen_idx.add(idx)
        st = e.get("state")
        if st not in _ENTRY_STATES:
            return "entries[%d].state invalid: %r" % (i, st)
        pid = e.get("photo_id")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            return "entries[%d].photo_id invalid" % i
        if kind == "restore":
            qid = e.get("qid")
            if isinstance(qid, bool) or not isinstance(qid, int) or qid <= 0:
                return "entries[%d].qid invalid for restore" % i
        files = e.get("files")
        if not isinstance(files, list) or not files:
            return "entries[%d].files must be a non-empty list" % i
        roles = []
        for j, f in enumerate(files):
            if not isinstance(f, dict):
                return "entries[%d].files[%d] is not an object" % (i, j)
            role = f.get("role")
            if role not in ("main", "raw"):
                return "entries[%d].files[%d].role invalid: %r" % (i, j, role)
            roles.append(role)
            if not _valid_abs_path(f.get("src")):
                return "entries[%d].files[%d].src invalid path" % (i, j)
            if not _valid_abs_path(f.get("dst")):
                return "entries[%d].files[%d].dst invalid path" % (i, j)
            if norm_key(f["src"]) == norm_key(f["dst"]):
                return "entries[%d].files[%d] src equals dst" % (i, j)
            sha = f.get("sha256")
            if not isinstance(sha, str) or not _SHA_RE.match(sha):
                return "entries[%d].files[%d].sha256 invalid" % (i, j)
            size = f.get("size")
            if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                return "entries[%d].files[%d].size invalid" % (i, j)
            if f.get("mode") not in _FILE_MODES:
                return "entries[%d].files[%d].mode invalid: %r" % (
                    i, j, f.get("mode"))
            if f.get("state") not in _FILE_STATES:
                return "entries[%d].files[%d].state invalid: %r" % (
                    i, j, f.get("state"))
            tmp = f.get("tmp")
            if tmp is not None and (not isinstance(tmp, str)
                                    or not _valid_abs_path(tmp)):
                return "entries[%d].files[%d].tmp invalid" % (i, j)
        if roles.count("main") != 1 or roles.count("raw") > 1:
            return "entries[%d].files role set invalid: %r" % (i, roles)
    if lib is not None:
        seen_paths = set()
        for i, e in enumerate(entries):
            if kind == "move":
                err = _validate_move_semantics(lib, op, e)
            else:
                err = _validate_restore_semantics(lib, op, e)
            if err:
                return "entries[%d] semantic validation failed: %s" % (i, err)
            for f in e["files"]:
                for key in (norm_key(f["src"]), norm_key(f["dst"])):
                    if key in seen_paths:
                        return ("entries[%d] duplicates a file path across "
                                "entries" % i)
                    seen_paths.add(key)
    else:
        # 即使只调用结构校验器，也先做不依赖 DB 的路径归属/链接安全检查
        root = (jp.parent.parent if jp.parent.name == JOURNAL_DIR_NAME
                else jp.parent)
        for i, e in enumerate(entries):
            for f in e["files"]:
                if _reparse_in_path(f["src"]) or _reparse_in_path(f["dst"]):
                    return ("entries[%d] semantic validation failed: path "
                            "contains symlink/junction/reparse point" % i)
                terr = _validate_tmp_value(f.get("tmp"), f["dst"])
                if terr:
                    return ("entries[%d] semantic validation failed: %s"
                            % (i, terr))
                if kind == "move" and not _is_legal_move_dst(
                        root, op_id, f["dst"]):
                    return ("entries[%d] semantic validation failed: move dst "
                            "is outside this quarantine operation directory"
                            % i)
    return ""


def _recover_locked(lib) -> dict:
    root = Path(lib.root)
    jd = _journal_dir(root)
    out = {"ok": True, "errors": [], "warnings": [], "processed": 0}
    if not jd.is_dir():
        return out
    try:
        legacy_corrupt = sorted(
            p.name for p in jd.iterdir()
            if p.is_file() and ".corrupt-" in p.name)
    except OSError as exc:
        out["ok"] = False
        out["errors"].append("cannot scan quarantine journal dir: %s" % exc)
        return out
    if legacy_corrupt:
        out["ok"] = False
        out["errors"].append(
            "unresolved corrupt quarantine journal(s) preserved: %s"
            % ", ".join(legacy_corrupt))
    # R1: 先校验全部日志；任一日志解析/路径归属校验失败时整体 fail closed：
    # 不处理任何 journal、不移动/删除/清理任何文件、保留全部原件并返回诊断。
    valid_ops = []
    for jp in sorted(jd.glob("*.json")):
        try:
            raw = jp.read_text(encoding="utf-8")
            op = json.loads(raw)
        except Exception as exc:
            # A5: 损坏日志不跳过、不改名、不删除；保留原件阻断人工处理
            out["ok"] = False
            out["errors"].append(
                "corrupt quarantine journal %s: %s" % (jp.name, exc))
            continue
        verr = _validate_journal_op(jp, op, lib)
        if verr:
            out["ok"] = False
            out["errors"].append(
                "invalid quarantine journal %s: %s" % (jp.name, verr))
            continue
        try:
            for entry in op["entries"]:
                entry["_allowed_dirs"] = sorted({
                    str(canonical_path(Path(f["dst"]).parent))
                    for f in entry["files"]})
        except Exception as exc:
            out["ok"] = False
            out["errors"].append(
                "invalid quarantine journal %s: cannot derive operation "
                "directory context: %s" % (jp.name, exc))
            continue
        valid_ops.append((jp, op))
    if out["errors"]:
        return out
    for jp, op in valid_ops:
        changed = False
        for entry in op["entries"]:
            if entry.get("state") in ("done", "rolled_back"):
                continue
            out["processed"] += 1
            try:
                if op.get("kind") == "restore":
                    st, warns, err = _recover_restore_entry(lib, op, entry)
                else:
                    st, warns, err = _recover_move_entry(lib, op, entry)
            except Exception as exc:
                st, warns, err = "failed", [], str(exc)
            entry["state"] = st
            out["warnings"].extend(warns)
            if err:
                out["ok"] = False
                out["errors"].append("op %s #%s: %s" % (
                    op.get("op_id"), entry.get("idx"), err))
            changed = True
        if _all_terminal(op):
            try:
                _remove_journal(root, op["op_id"])
            except OSError as exc:
                out["ok"] = False
                out["errors"].append(
                    "journal delete failed for %s: %s" % (jp.name, exc))
        elif changed:
            try:
                _write_journal(root, op)
            except Exception as exc:
                out["ok"] = False
                out["errors"].append("journal write failed: %s" % exc)
    return out


def recover_quarantine_ops(lib, wait: float = 3.0) -> dict:
    lock = InterProcessFileLock(_journal_dir(lib.root) / LOCK_NAME, wait=wait)
    if not lock.acquire():
        return {"ok": False, "errors": ["quarantine lock busy"],
                "warnings": [], "processed": 0}
    try:
        return _recover_locked(lib)
    finally:
        lock.release()


def quarantine_move(lib, photo_ids: list[int]) -> dict:
    import shutil
    root = Path(lib.root)
    op_id = _new_op_id("Q")
    op = {"format": "quarantine-op/1", "op_id": op_id, "kind": "move",
          "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
          "state": "running", "entries": []}
    dest_dir = root / t("隔离区", "Quarantine") / op_id
    moved, failed = [], []
    lock = InterProcessFileLock(_journal_dir(root) / LOCK_NAME, wait=LOCK_WAIT)
    if not lock.acquire():
        return {"op_no": op_id, "dest": str(dest_dir), "moved": [],
                "failed": [(pid, t("另一个隔离操作正在进行", "Another quarantine operation is in progress"))
                           for pid in photo_ids]}
    try:
        rec = _recover_locked(lib)
        if rec.get("errors"):
            return {"op_no": op_id, "dest": str(dest_dir), "moved": [],
                    "failed": [(pid, t("隔离区恢复未完成：%s", "Quarantine recovery incomplete: %s")
                                % rec["errors"][0]) for pid in photo_ids]}
        dest_dir.mkdir(parents=True, exist_ok=True)
        used: set = set()
        entries = []
        for idx, pid in enumerate(photo_ids):
            try:
                r = lib.conn.execute(
                    "SELECT path, file_hash, pick, pick_note, raw_path, raw_hash "
                    "FROM photos WHERE id=?", (pid,)).fetchone()
                if not r:
                    failed.append((pid, t("无记录", "No record")))
                    continue
                qrows = lib.conn.execute(
                    "SELECT 1 FROM quarantine WHERE photo_id=? AND restored_at "
                    "IS NULL", (pid,)).fetchall()
                if qrows:
                    failed.append((pid, t("已在隔离区", "Already quarantined")))
                    continue
                files = _entry_files_for_photo(lib, pid, r, dest_dir, used)
                entries.append({
                    "idx": idx, "photo_id": pid, "file_hash": r["file_hash"],
                    "raw_hash": (r["raw_hash"] if "raw_hash" in r.keys() else None),
                    "state": "planned", "files": files,
                    "_allowed_dirs": [str(canonical_path(dest_dir))],
                })
            except Exception as exc:
                failed.append((pid, t("校验/准备失败: %s", "Validation/prepare failed: %s") % exc))
        op["entries"] = entries
        if not entries:
            return {"op_no": op_id, "dest": str(dest_dir), "moved": [], "failed": failed}
        _write_journal(root, op)
        for entry in entries:
            pid = entry["photo_id"]
            committed = False
            try:
                for f in entry["files"]:
                    src, dst = Path(f["src"]), Path(f["dst"])
                    mode = _move_file_verified(src, dst, f["sha256"], f["size"])
                    f["mode"] = mode
                    f["state"] = "dst_ready"
                    _write_journal(root, op)
                entry["state"] = "files_ready"
                _write_journal(root, op)
                _commit_move_db(lib, op, entry)
                committed = True
                entry["state"] = "db_committed"
                _write_journal(root, op)
                warns = _cleanup_committed_entry(entry)
                for w in warns:
                    lib.conn.execute(
                        "INSERT INTO settings(key,value) VALUES('last_quarantine_warning',?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (w,))
                lib.conn.commit()
                entry["state"] = "done"
                _write_journal(root, op)
                moved.append(pid)
                if _all_terminal(op):
                    _remove_journal(root, op["op_id"])
            except Exception as exc:
                if committed:
                    # A4: DB 已提交后禁止反向回滚文件；保留恢复证据等待恢复流程收尾
                    entry["state"] = "db_committed"
                    entry["last_error"] = str(exc)
                    try:
                        _write_journal(root, op)
                    except Exception:
                        pass
                    failed.append((pid, t(
                        "数据库已提交，但收尾失败（已保留恢复证据，将在下次启动恢复）：%s",
                        "Database committed but cleanup failed (recovery evidence kept; will recover on next start): %s") % exc))
                    continue
                rb_errs = _rollback_entry_files(entry)
                if rb_errs:
                    entry["state"] = "failed"
                    entry["last_error"] = str(exc)
                    try:
                        _write_journal(root, op)
                    except Exception:
                        pass
                    failed.append((pid, t("移动失败且回滚失败: %s (%s)",
                                          "Move failed and rollback failed: %s (%s)")
                                   % (exc, "; ".join(rb_errs))))
                else:
                    entry["state"] = "rolled_back"
                    try:
                        _write_journal(root, op)
                    except Exception:
                        pass
                    failed.append((pid, t("移动失败: %s", "Move failed: %s") % exc))
        if _all_terminal(op):
            _remove_journal(root, op["op_id"])
        return {"op_no": op_id, "dest": str(dest_dir), "moved": moved,
                "failed": failed}
    finally:
        lock.release()


def quarantine_restore(lib, qids: list[int]) -> dict:
    root = Path(lib.root)
    op_id = _new_op_id("R")
    op = {"format": "quarantine-op/1", "op_id": op_id, "kind": "restore",
          "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
          "state": "running", "entries": []}
    restored, failed = [], []
    lock = InterProcessFileLock(_journal_dir(root) / LOCK_NAME, wait=LOCK_WAIT)
    if not lock.acquire():
        return {"restored": [],
                "failed": [(qid, t("另一个隔离操作正在进行", "Another quarantine operation is in progress"))
                           for qid in qids]}
    try:
        rec = _recover_locked(lib)
        if rec.get("errors"):
            return {"restored": [],
                    "failed": [(qid, t("隔离区恢复未完成：%s", "Quarantine recovery incomplete: %s")
                                % rec["errors"][0]) for qid in qids]}
        entries = []
        for idx, qid in enumerate(qids):
            try:
                q = lib.conn.execute(
                    "SELECT q.id, q.photo_id, q.quar_path, q.orig_path, "
                    "q.file_hash, q.prev_pick, q.prev_note, q.raw_quar_path, "
                    "q.raw_orig_path FROM quarantine q "
                    "WHERE q.id=? AND q.restored_at IS NULL", (qid,)).fetchone()
                if not q:
                    failed.append((qid, t("无此隔离记录或已恢复",
                                          "No such quarantine record or restored")))
                    continue
                if q["photo_id"] is None:
                    failed.append((qid, t("关联照片已移除，无法恢复",
                                          "Linked photo was removed; cannot restore")))
                    continue
                prow = lib.conn.execute(
                    "SELECT path, raw_path FROM photos WHERE id=?",
                    (q["photo_id"],)).fetchone()
                if not prow:
                    failed.append((qid, t("关联照片记录缺失", "Linked photo record missing")))
                    continue
                main_src = Path(q["quar_path"])
                main_dst = Path(q["orig_path"])
                if os.path.lexists(str(main_dst)):
                    failed.append((qid, t(f"原路径已被占用: {main_dst}",
                                          f"Original path occupied: {main_dst}")))
                    continue
                if not main_src.is_file():
                    failed.append((qid, t(f"隔离文件缺失: {main_src}",
                                          f"Quarantined file missing: {main_src}")))
                    continue
                if norm_key(prow["path"]) not in (
                        norm_key(main_src), norm_key(main_dst)):
                    failed.append((qid, t("照片路径与隔离记录不一致",
                                          "Photo path does not match quarantine record")))
                    continue
                files = [{
                    "role": "main", "src": str(main_src), "dst": str(main_dst),
                    "sha256": sha256_file(main_src),
                    "size": main_src.stat().st_size,
                    "mode": "", "state": "planned", "tmp": None}]
                raw_quar = (q["raw_quar_path"] if "raw_quar_path" in q.keys() else None)
                raw_orig = (q["raw_orig_path"] if "raw_orig_path" in q.keys() else None)
                if raw_quar:
                    rq, ro = Path(raw_quar), Path(raw_orig or "")
                    if not ro.name:
                        failed.append((qid, t("RAW 恢复路径缺失", "RAW restore path missing")))
                        continue
                    if os.path.lexists(str(ro)):
                        failed.append((qid, t(f"RAW 原路径已被占用: {ro}",
                                              f"RAW original path occupied: {ro}")))
                        continue
                    if not rq.is_file():
                        failed.append((qid, t(f"隔离 RAW 缺失: {rq}",
                                              f"Quarantined RAW missing: {rq}")))
                        continue
                    files.append({
                        "role": "raw", "src": str(rq), "dst": str(ro),
                        "sha256": sha256_file(rq),
                        "size": rq.stat().st_size,
                        "mode": "", "state": "planned", "tmp": None})
                entries.append({"idx": idx, "qid": qid,
                                "photo_id": q["photo_id"], "state": "planned",
                                "files": files,
                                "_allowed_dirs": sorted({
                                    str(canonical_path(Path(f["dst"]).parent))
                                    for f in files})})
            except Exception as exc:
                failed.append((qid, t("恢复准备失败: %s", "Restore prepare failed: %s") % exc))
        op["entries"] = entries
        if not entries:
            return {"restored": [], "failed": failed}
        _write_journal(root, op)
        for entry in entries:
            qid = entry["qid"]
            committed = False
            try:
                for f in entry["files"]:
                    mode = _move_file_verified(Path(f["src"]), Path(f["dst"]),
                                               f["sha256"], f["size"])
                    f["mode"] = mode
                    f["state"] = "dst_ready"
                    _write_journal(root, op)
                entry["state"] = "files_ready"
                _write_journal(root, op)
                _commit_restore_db(lib, op, entry)
                committed = True
                entry["state"] = "db_committed"
                _write_journal(root, op)
                _cleanup_committed_entry(entry)
                entry["state"] = "done"
                _write_journal(root, op)
                restored.append(qid)
                if _all_terminal(op):
                    _remove_journal(root, op["op_id"])
            except Exception as exc:
                if committed:
                    # A4: DB 已提交后禁止反向回滚文件；保留恢复证据等待恢复流程收尾
                    entry["state"] = "db_committed"
                    entry["last_error"] = str(exc)
                    try:
                        _write_journal(root, op)
                    except Exception:
                        pass
                    failed.append((qid, t(
                        "数据库已提交，但收尾失败（已保留恢复证据，将在下次启动恢复）：%s",
                        "Database committed but cleanup failed (recovery evidence kept; will recover on next start): %s") % exc))
                    continue
                rb_errs = _rollback_entry_files(entry)
                if rb_errs:
                    entry["state"] = "failed"
                    entry["last_error"] = str(exc)
                    try:
                        _write_journal(root, op)
                    except Exception:
                        pass
                    failed.append((qid, t("恢复失败且回滚失败: %s (%s)",
                                          "Restore failed and rollback failed: %s (%s)")
                                   % (exc, "; ".join(rb_errs))))
                else:
                    entry["state"] = "rolled_back"
                    try:
                        _write_journal(root, op)
                    except Exception:
                        pass
                    failed.append((qid, t("恢复失败: %s", "Restore failed: %s") % exc))
        if _all_terminal(op):
            _remove_journal(root, op["op_id"])
        return {"restored": restored, "failed": failed}
    finally:
        lock.release()
