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
from .fs_safety import InterProcessFileLock, norm_key

JOURNAL_DIR_NAME = "quarantine_ops"
LOCK_NAME = ".lock"
LOCK_WAIT = 5.0


def _journal_dir(root) -> Path:
    return Path(root) / JOURNAL_DIR_NAME


def _journal_path(root, op_id) -> Path:
    return _journal_dir(root) / (op_id + ".json")


def _write_journal(root, op: dict):
    jd = _journal_dir(root)
    jd.mkdir(parents=True, exist_ok=True)
    data = json.dumps(op, ensure_ascii=False, indent=1).encode("utf-8")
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


def _cleanup_tmp(paths):
    for tmp in paths or []:
        if not tmp:
            continue
        try:
            p = Path(tmp)
            if p.name.startswith(".") and ".qpart-" in p.name and p.is_file():
                p.unlink()
        except OSError:
            pass


def _cleanup_qparts_for(f: dict):
    try:
        dst = Path(f["dst"])
        prefix = "." + dst.name + ".qpart-"
        if dst.parent.is_dir():
            for p in dst.parent.glob(prefix + "*"):
                try:
                    if p.is_file():
                        p.unlink()
                except OSError:
                    pass
    except OSError:
        pass


def _file_rollback(f: dict) -> str:
    """把单个已移动/复制的文件恢复原位；返回错误消息（空串=成功）。"""
    src = Path(f["src"])
    dst = Path(f["dst"])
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
        _cleanup_tmp([f.get("tmp")])
        _cleanup_qparts_for(f)
        f["tmp"] = None
        return ""
    except OSError as exc:
        return str(exc)


def _rollback_entry_files(entry: dict) -> list[str]:
    errs = []
    for f in reversed(entry.get("files") or []):
        err = _file_rollback(f)
        if err:
            errs.append(err)
    return errs


def _cleanup_committed_entry(entry: dict):
    """DB 已确认提交后：跨卷清理源文件（校验哈希一致才删）；同卷无源可删。"""
    warnings = []
    for f in entry.get("files") or []:
        src = Path(f["src"])
        dst = Path(f["dst"])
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
        _cleanup_tmp([f.get("tmp")])
        _cleanup_qparts_for(f)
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


def _validate_journal_op(jp: Path, op) -> str:
    """A5: 严格校验隔离区操作日志顶层与每个 entry/file。返回错误串（空=有效）。"""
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
        verr = _validate_journal_op(jp, op)
        if verr:
            out["ok"] = False
            out["errors"].append(
                "invalid quarantine journal %s: %s" % (jp.name, verr))
            continue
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
                                "files": files})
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
