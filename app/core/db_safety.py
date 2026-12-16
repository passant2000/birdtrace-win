# -*- coding: utf-8 -*-
"""B1 数据库安全底座（执行规格 V12 §3.1 / §3.8.4-F / §3.8.5 / §3.8.6）。

纯原语与文件级操作：卷/文件系统探测、文件身份（卷序列号 + file index）、
SHA-256、无覆盖原子落定、跨进程字节锁、启动保护备份、外键基线与恢复报告
文件、残留扫描。不依赖 Qt、不 import Library（避免循环依赖）。

所有会改文件的函数都只在调用方给出的 <库> 目录内操作；不碰任何真实图库
（测试里由调用方传入临时目录）。
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import uuid
from pathlib import Path

# ---------------------------------------------------------------- names
MARKER_NAME = ".db_recovery.json"
MARKER_LOCK_NAME = ".birdtrace.lock"
FORCED_EXIT_NAME = ".forced_exit.marker"

STAGES = (
    "planned", "archiving_db", "archiving_wal", "archiving_shm", "archived",
    "copying_backup", "backup_tmp_ready", "new_db_installed", "validating",
    "validated", "completed", "rollback", "rollback_failed", "needs_user",
)

_DRIVE_TYPE_NAMES = {
    0: "DRIVE_UNKNOWN", 1: "DRIVE_NO_ROOT_DIR", 2: "DRIVE_REMOVABLE",
    3: "DRIVE_FIXED", 4: "DRIVE_REMOTE", 5: "DRIVE_CDROM", 6: "DRIVE_RAMDISK",
}


class SafetyError(Exception):
    """B1 安全层错误基类。"""


class BackupError(SafetyError):
    """启动备份失败（T3 触发流程 C；T10 进入受限状态）。"""


# ---------------------------------------------------------------- paths
def lib_paths(root) -> dict:
    """返回 <库> 目录下所有 B1 相关路径（不创建任何文件/目录）。"""
    root = Path(root)
    return {
        "root": root,
        "db": root / "catalog.db",
        "wal": root / "catalog.db-wal",
        "shm": root / "catalog.db-shm",
        "marker": root / MARKER_NAME,
        "lock": root / MARKER_LOCK_NAME,
        "forced": root / FORCED_EXIT_NAME,
        "backups": root / "backups",
        "reports": root / "recovery_reports",
        "journal": root / "ops_journal",
    }


def marker_tmp_path(root, recovery_id: str) -> Path:
    return Path(root) / (".db_recovery.json.%s.tmp" % recovery_id)


def archive_paths(root, recovery_id: str) -> dict:
    root = Path(root)
    return {
        "db": root / ("catalog.corrupt-%s.db" % recovery_id),
        "wal": root / ("catalog.corrupt-%s.db-wal" % recovery_id),
        "shm": root / ("catalog.corrupt-%s.db-shm" % recovery_id),
    }


def restore_failed_paths(root, recovery_id: str) -> dict:
    root = Path(root)
    return {
        "db": root / ("catalog.restore-failed-%s.db" % recovery_id),
        "wal": root / ("catalog.restore-failed-%s.db-wal" % recovery_id),
        "shm": root / ("catalog.restore-failed-%s.db-shm" % recovery_id),
        "tmp": root / ("catalog.restore-failed-%s.tmp" % recovery_id),
    }


def restoring_tmp_path(root, recovery_id: str) -> Path:
    return Path(root) / ("catalog.restoring-%s.tmp" % recovery_id)


def baseline_file_path(root, recovery_id: str) -> Path:
    return Path(root) / "recovery_reports" / ("%s-baseline.json" % recovery_id)


def report_file_path(root, recovery_id: str) -> Path:
    return Path(root) / "recovery_reports" / ("%s.json" % recovery_id)


# ---------------------------------------------------------------- volume
def volume_info(path) -> dict:
    """Win32 卷信息（只读）。"""
    k = ctypes.windll.kernel32
    p = os.path.abspath(str(path))
    drive, _ = os.path.splitdrive(p)
    root = (drive + "\\") if drive else None
    info = {
        "path": p, "root": root, "drive_type": None,
        "drive_type_name": None, "filesystem": None,
        "volume_serial": None, "supported_for_auto_recovery": False,
    }
    if not root:
        return info
    try:
        dt = k.GetDriveTypeW(root)
    except Exception:
        return info
    info["drive_type"] = dt
    info["drive_type_name"] = _DRIVE_TYPE_NAMES.get(dt, "DRIVE_OTHER")
    if dt in (0, 1):
        return info
    fs = ctypes.create_unicode_buffer(64)
    serial = ctypes.c_uint32(0)
    ok = k.GetVolumeInformationW(
        ctypes.c_wchar_p(root), None, 0, ctypes.byref(serial), None, None, fs, 64)
    if ok:
        info["filesystem"] = fs.value
        info["volume_serial"] = int(serial.value)
    info["supported_for_auto_recovery"] = (
        dt == 3 and (info["filesystem"] or "").upper() == "NTFS")
    return info


def supports_auto_recovery(path) -> bool:
    """§3.8.6-D2：自动 C-B 恢复仅对 NTFS 本地盘放行；探测不到按不支持。"""
    try:
        return bool(volume_info(path)["supported_for_auto_recovery"])
    except Exception:
        return False


# ---------------------------------------------------------------- identity
def _identity_from_stat(st) -> dict:
    d = {"volume_serial": int(st.st_dev), "file_index": int(st.st_ino)}
    bns = getattr(st, "st_birthtime_ns", None)
    if bns is not None:
        d["created_ns"] = int(bns)
    else:
        bt = getattr(st, "st_birthtime", None)
        if bt is not None:
            try:
                d["created_ns"] = int(round(float(bt) * 1e9))
            except Exception:
                pass
    return d


def current_identity(path):
    """os.stat 的 (卷序列号, file index[, 创建时刻])；不存在/读不到返回 None。"""
    try:
        st = os.stat(str(path))
    except OSError:
        return None
    try:
        return _identity_from_stat(st)
    except Exception:
        return None


def identity_equal(a, b) -> bool:
    if not a or not b:
        return False
    try:
        if int(a.get("volume_serial")) != int(b.get("volume_serial")):
            return False
        if int(a.get("file_index")) != int(b.get("file_index")):
            return False
    except Exception:
        return False
    if "created_ns" in a and "created_ns" in b:
        if a["created_ns"] != b["created_ns"]:
            return False
    return True


def identity_matches(path, rec_identity) -> bool:
    """路径当前身份是否等于记录（T 归属判定的唯一依据，§3.8.4-F）。"""
    if not rec_identity:
        return False
    cur = current_identity(path)
    return bool(cur) and identity_equal(cur, rec_identity)


def restore_created_time(path, created_ns) -> bool:
    """把文件的创建时刻恢复为记录值（仅 Windows；用于对抗 NTFS 文件系统隧道）。

    NTFS tunneling：同一路径在 15s 内被重新创建/改名落定时，系统会把该路径
    「旧文件」的创建时刻沿用给新文件。恢复流程 T → D 落定后，D 的 created_ns
    会变成先前损坏 D 的创建时刻（file_index/卷序列号仍是 T 的），导致已记录的
    T 身份（含 created_ns）在落定后不再相等。落定后把创建时刻写回 T 记录值，
    使 T 的身份记录在 D 上继续成立。失败不致命（返回 False，由调用方忽略）。
    """
    if os.name != "nt" or created_ns is None:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        ft_val = int(created_ns) // 100 + 116444736000000000
        ft = wintypes.FILETIME(ft_val & 0xFFFFFFFF, (ft_val >> 32) & 0xFFFFFFFF)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CreateFileW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        k32.SetFileTime.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME)]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        h = k32.CreateFileW(str(path), 0x100, 7, None, 3, 0x80, None)
        if not h or h == wintypes.HANDLE(-1).value:
            return False
        try:
            return bool(k32.SetFileTime(h, ctypes.byref(ft), None, None))
        finally:
            k32.CloseHandle(h)
    except Exception:
        return False


# ---------------------------------------------------------------- hashing
def sha256_file(path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(str(path), "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def file_record(path) -> dict:
    """文件身份记录（可 JSON 化）：path/existed/file_identity/size/sha256。"""
    path = Path(path)
    if not path.exists():
        return {"path": str(path), "existed": False, "file_identity": None,
                "size": None, "sha256": None}
    st = os.stat(str(path))
    return {
        "path": str(path), "existed": True,
        "file_identity": current_identity(path),
        "size": int(st.st_size), "sha256": sha256_file(path),
    }


def record_matches(path, rec: dict) -> bool:
    """文件当前状态是否与记录相符（存在/身份/大小/SHA-256 逐项）。

    rec.existed=False → 要求文件不存在；否则要求存在且各字段（有记录时）一致。
    """
    if not rec:
        return False
    path = Path(path)
    if rec.get("existed") is False:
        return not path.exists()
    if not path.exists():
        return False
    if rec.get("file_identity") and not identity_matches(path, rec["file_identity"]):
        return False
    if rec.get("size") is not None:
        try:
            if os.path.getsize(str(path)) != int(rec["size"]):
                return False
        except OSError:
            return False
    if rec.get("sha256"):
        try:
            if sha256_file(path) != rec["sha256"]:
                return False
        except OSError:
            return False
    return True


def existence_matches(path, rec: dict) -> bool:
    """只比存在性（-shm 只比存在性，§3.8.1 T4b ②）。"""
    if not rec:
        return False
    exists = Path(path).exists()
    return exists == bool(rec.get("existed"))


# ---------------------------------------------------------------- atomic io
class TempFileConflict(SafetyError):
    """目标临时路径已存在且不能证明属于本次操作（不删除、不覆盖，停下报告）。"""


def _tmp_default(target: Path) -> Path:
    return target.parent / ("%s.%s.tmp" % (target.name, uuid.uuid4().hex[:12]))


def _exclusive_create_tmp(tmp: Path):
    """独占创建临时文件并返回 (fd, identity)。

    - 路径已存在 → TempFileConflict（绝不删除/覆盖/重用已有文件）
    - 创建后 fstat 记录身份（卷序列号 + file index）；之后失败清理先核身份
    """
    tmp = Path(tmp)
    tmp.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(tmp), os.O_CREAT | os.O_EXCL | os.O_WRONLY
                     | getattr(os, "O_BINARY", 0), 0o600)
    except FileExistsError as e:
        raise TempFileConflict(
            "temp file already exists and is not owned by this operation: %s"
            % tmp) from e
    try:
        ident = _identity_from_stat(os.fstat(fd))
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise
    return fd, ident


def _write_all_fsync(fd, data: bytes):
    mv = memoryview(data)
    while mv:
        n = os.write(fd, mv)
        mv = mv[n:]
    os.fsync(fd)


def _discard_own_tmp(tmp: Path, ident: dict):
    """只删除本次操作独占创建且身份仍一致的临时文件；否则不动（绝不按路径盲删）。"""
    try:
        tmp = Path(tmp)
        if tmp.exists() and identity_matches(tmp, ident):
            os.remove(str(tmp))
    except OSError:
        pass


def _atomic_write(target, data: bytes, tmp_path=None, *, replace: bool = False) -> Path:
    target = Path(target)
    if tmp_path is not None:
        tmp = Path(tmp_path)
        if tmp.exists():
            raise TempFileConflict(
                "temp path already exists (not owned by this operation): %s" % tmp)
    else:
        tmp = _tmp_default(target)
    fd, ident = _exclusive_create_tmp(tmp)      # 独占创建；已存在 → TempFileConflict
    try:
        _write_all_fsync(fd, data)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        _discard_own_tmp(tmp, ident)
        raise
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        if replace:
            os.replace(str(tmp), str(target))
        else:
            os.rename(str(tmp), str(target))    # 无覆盖：目标已存在 → FileExistsError
    except Exception:
        _discard_own_tmp(tmp, ident)
        raise
    return target


def write_new_atomic(target, data: bytes, tmp_path=None) -> Path:
    """独占创建 tmp → 完整写入 → fsync → os.rename 无覆盖落定（目标已存在即失败）。

    临时文件所有权：O_CREAT|O_EXCL 独占创建 + fstat 身份；给定的临时路径已存在
    → TempFileConflict（不删除、不覆盖、不重用）；失败时只清理本次创建且身份
    一致的 tmp。**崩溃残留的 tmp 不由后续调用清理**（不按路径删未知文件；
    由 T0 残留扫描列出）。
    """
    return _atomic_write(target, data, tmp_path=tmp_path, replace=False)


def write_replace_atomic(target, data: bytes, tmp_path=None) -> Path:
    """独占创建 tmp → 完整写入 → fsync → os.replace 原子替换（A-5 允许场景）。

    同 write_new_atomic 的独占创建/身份/冲突规则；仅落定方式为 os.replace。
    """
    return _atomic_write(target, data, tmp_path=tmp_path, replace=True)


def file_sha_or_none(path):
    try:
        return sha256_file(path)
    except OSError:
        return None


# ---------------------------------------------------------------- lock
class LibraryLock:
    """`.birdtrace.lock` 跨进程字节锁（§3.2.1 B-3 / v12 §3.8）。

    msvcrt.locking 锁第 0 字节；进程死亡由 OS 自动释放；锁文件残留不影响。
    """

    def __init__(self, root, wait: float = 10.0, poll: float = 0.05):
        self.root = Path(root)
        self.lock_path = self.root / MARKER_LOCK_NAME
        self.wait = float(wait)
        self.poll = poll
        self._fd = None
        self.held = False

    def acquire(self) -> bool:
        if self.held:
            return True
        if sys.platform != "win32":
            raise SafetyError("LibraryLock requires Windows msvcrt")
        import msvcrt
        self.root.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self.lock_path), os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0))
        deadline = time.monotonic() + self.wait
        while True:
            try:
                os.lseek(fd, 0, 0)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                self._fd = fd
                self.held = True
                return True
            except OSError:
                if time.monotonic() >= deadline:
                    os.close(fd)
                    return False
                time.sleep(self.poll)

    def release(self):
        if not self.held or self._fd is None:
            return
        try:
            import msvcrt
            try:
                os.lseek(self._fd, 0, 0)
                msvcrt.locking(self._fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        finally:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None
            self.held = False

    def __enter__(self):
        if not self.acquire():
            raise SafetyError("lock busy")
        return self

    def __exit__(self, *a):
        self.release()
        return False


# ---------------------------------------------------------------- backups
def _unique_backup_name(backups_dir: Path, base: str) -> str:
    """同秒多次备份不覆盖（DB-002 v11 前置 P-1/P-8 断言）。"""
    dst = backups_dir / base
    if not dst.exists():
        return base
    stem, ext = os.path.splitext(base)
    for n in range(2, 1000):
        cand = "%s-%d%s" % (stem, n, ext)
        if not (backups_dir / cand).exists():
            return cand
    raise BackupError("backup name collision")


def _validate_backup_file(path) -> None:
    """quick_check 必须 ok 且 sqlite_master 可读；否则抛 BackupError。"""
    try:
        c = sqlite3.connect(str(path), timeout=10.0)
        try:
            rows = c.execute("PRAGMA quick_check").fetchall()
            c.execute("SELECT count(*) FROM sqlite_master").fetchone()
        finally:
            c.close()
    except Exception as e:
        raise BackupError("backup validation failed: %s" % e) from e
    if [tuple(r) for r in rows] != [("ok",)]:
        raise BackupError("backup quick_check not ok: %r" % (rows[:3],))


def _sqlite_ro_uri(db_path) -> str:
    """SQLite URI 只读打开（WAL 场景合规的只读源，§3.1）。"""
    p = str(Path(db_path).resolve()).replace("\\", "/")
    return "file:%s?mode=ro" % p


def _exclusive_make_part(backups_dir: Path, base: str):
    """本次独占创建 .part（随机 token，碰撞时加序号换名）；已有 .part 一律不删不用。

    O_CREAT|O_EXCL 保证「不存在才创建」；已存在的路径（无论是否为外来文件）
    只跳过、绝不打开/覆盖/删除。返回 (path, identity)。
    """
    for attempt in range(100):
        token = uuid.uuid4().hex[:10]
        if attempt:
            token = "%s-%d" % (token, attempt)
        part = backups_dir / ("%s.%s.part" % (base, token))
        try:
            fd = os.open(str(part), os.O_CREAT | os.O_EXCL | os.O_WRONLY
                         | getattr(os, "O_BINARY", 0), 0o600)
        except FileExistsError:
            continue
        except OSError as e:
            raise BackupError("cannot create .part file %s: %s" % (part, e)) from e
        try:
            ident = _identity_from_stat(os.fstat(fd))
        except Exception as e:
            try:
                os.close(fd)
            except OSError:
                pass
            _discard_own_tmp(part, None)
            raise BackupError("cannot read .part identity %s: %s" % (part, e)) from e
        try:
            os.close(fd)
        except OSError:
            pass
        return part, ident
    raise BackupError("cannot create unique .part file under %s" % backups_dir)


def _land_backup_noverwrite(part: Path, ident: dict, backups_dir: Path, base: str) -> Path:
    """已校验 .part → 正式备份名：先核身份；绝不覆盖已有备份；并发占用则换唯一名重试。"""
    if not identity_matches(part, ident):
        raise BackupError("backup .part identity mismatch before landing: %s" % part)
    for _ in range(100):
        if not identity_matches(part, ident):
            raise BackupError("backup .part identity changed during landing: %s" % part)
        name = _unique_backup_name(backups_dir, base)
        final = backups_dir / name
        try:
            os.rename(str(part), str(final))     # 无覆盖
            return final
        except FileExistsError:
            continue                              # 并发出现同名 → 换下一个唯一名
        except OSError as e:
            if getattr(e, "winerror", None) in (183, 32, 5):
                continue                          # 目标被占用/已存在 → 换名重试
            raise
    raise BackupError("cannot land backup without overwriting an existing file")


def make_startup_safety_backup(db_path, backups_dir, kind: str = "protect",
                               now=None) -> Path:
    """V12 §3.1 T3（protect）/ T10（normal）启动备份（第二轮整改：只读源）。

    - 源连接：SQLite URI `file:...?mode=ro` 只读打开（WAL 场景合规；不使用可写连接）
    - SQLite Backup API 复制到本次独占创建的 `.part`（随机 token；不删已有 .part）
    - 关闭 → quick_check 验证 → os.rename 无覆盖落定为正式名（不覆盖已有备份；
      被并发占用时换唯一名重试）
    - 失败只清理本次创建且身份一致的 .part，抛 BackupError
    - 不依赖 Library（循环依赖消除，§3.1 第 5 条）
    """
    if kind not in ("protect", "normal"):
        raise ValueError("kind must be protect|normal")
    db_path = Path(db_path)
    backups_dir = Path(backups_dir)
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S",
                          time.localtime(now if now is not None else time.time()))
    if kind == "protect":
        base = "catalog-protect-%s-%d.db" % (stamp, os.getpid())
    else:
        base = "catalog-%s.db" % stamp
    part = None
    part_ident = None
    try:
        part, part_ident = _exclusive_make_part(backups_dir, base)
        src = sqlite3.connect(_sqlite_ro_uri(db_path), uri=True, timeout=30.0)
        try:
            dst = sqlite3.connect(str(part))
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        _validate_backup_file(part)
        final = _land_backup_noverwrite(part, part_ident, backups_dir, base)
        part = None                       # 已落定（改名走），无需清理
    except BackupError:
        if part is not None:
            _discard_own_tmp(part, part_ident)
        raise
    except Exception as e:
        if part is not None:
            _discard_own_tmp(part, part_ident)
        raise BackupError("startup backup failed: %s" % e) from e
    if kind == "normal":
        try:
            prune_normal_backups(backups_dir)
        except OSError:
            pass
    return final


_NORMAL_BACKUP_RE = re.compile(r"^catalog-\d{8}-\d{6}(?:-\d+)?\.db$")
_PROTECT_BACKUP_RE = re.compile(
    r"^catalog-protect-\d{8}-\d{6}-\d+(?:-\d+)?\.db$")


def prune_normal_backups(backups_dir, keep: int = 7):
    """normal 备份保留最近 keep 份（严格匹配本程序 catalog-YYYYMMDD-HHMMSS[-n].db 命名）。

    不匹配命名规则的文件（pre-migration 备份、外来文件等）一律不删。
    """
    backups_dir = Path(backups_dir)
    if not backups_dir.is_dir():
        return
    files = sorted(f for f in backups_dir.iterdir()
                   if f.is_file() and _NORMAL_BACKUP_RE.match(f.name))
    for old in files[:-keep] if len(files) > keep else []:
        try:
            old.unlink()
        except OSError:
            pass


def prune_protect_backups(backups_dir, keep: int = 3):
    """protect 备份最多保留 3 份（只在恢复成功/正常启动完成后调用）。

    只匹配本程序 catalog-protect-YYYYMMDD-HHMMSS-<pid>[-n].db 命名；不删其他文件。
    """
    backups_dir = Path(backups_dir)
    if not backups_dir.is_dir():
        return
    files = sorted(f for f in backups_dir.iterdir()
                   if f.is_file() and _PROTECT_BACKUP_RE.match(f.name))
    for old in files[:-keep] if len(files) > keep else []:
        try:
            old.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------- foreign key baseline
def fk_rows(db_path) -> list:
    """只读连接执行 PRAGMA foreign_key_check，返回排序后的普通列表。"""
    p = str(db_path).replace("\\", "/")
    con = sqlite3.connect("file:%s?mode=ro" % p, uri=True, timeout=10.0)
    try:
        rows = con.execute("PRAGMA foreign_key_check").fetchall()
    finally:
        con.close()
    out = []
    for r in rows:
        out.append([str(r[0]), int(r[1]), str(r[2]), int(r[3])])
    out.sort()
    return out


def fk_summary(rows) -> dict:
    """rows → {total, by_table_parent, list_sha256}（§3.8.5 规则 2）。"""
    rows = sorted([[str(r[0]), int(r[1]), str(r[2]), int(r[3])] for r in rows])
    by = {}
    for t, _rid, parent, _fkid in rows:
        k = "%s|%s" % (t, parent)
        by[k] = by.get(k, 0) + 1
    payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return {
        "total": len(rows),
        "by_table_parent": by,
        "list_sha256": hashlib.sha256(payload).hexdigest(),
    }


def _baseline_doc(root, recovery_id, backup_path, backup_rec, rows) -> dict:
    return {
        "recovery_id": recovery_id,
        "backup": {"path": str(backup_path), "sha256": backup_rec.get("sha256")},
        "total": len(rows),
        "by_table_parent": fk_summary(rows)["by_table_parent"],
        "rows": rows,
    }


def write_baseline_file(root, recovery_id, backup_path, backup_rec, rows) -> Path:
    """§3.8.5 规则 2：同目录 tmp → 完整写入 → flush+fsync → 重读校验 → os.rename 无覆盖落定。"""
    root = Path(root)
    rep_dir = root / "recovery_reports"
    rep_dir.mkdir(parents=True, exist_ok=True)
    final = baseline_file_path(root, recovery_id)
    doc = _baseline_doc(root, recovery_id, backup_path, backup_rec, rows)
    data = json.dumps(doc, ensure_ascii=False).encode("utf-8")
    # 唯一 tmp + 独占创建；失败时由 write_new_atomic 只清理本次创建且身份一致的 tmp
    write_new_atomic(final, data)
    # 重新读取校验：JSON 可解析、rows 排序后 sha256 == list_sha256、计数一致
    back = json.loads(final.read_text(encoding="utf-8"))
    s = fk_summary(back.get("rows") or [])
    want = fk_summary(rows)
    if (s["total"] != want["total"] or s["list_sha256"] != want["list_sha256"]
            or s["by_table_parent"] != want["by_table_parent"]
            or back.get("total") != want["total"]):
        raise SafetyError("baseline file verification failed")
    return final


def read_baseline_file_check(root, fk_baseline) -> tuple:
    """校验基线文件与 M.fk_baseline 逐项一致。返回 (ok, rows|None, reason)。"""
    if not fk_baseline:
        return False, None, "no fk_baseline in marker"
    rel = fk_baseline.get("file")
    if not rel:
        return False, None, "fk_baseline.file missing"
    p = Path(root) / rel
    if not p.is_file():
        return False, None, "baseline file missing"
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        return False, None, "baseline file unreadable: %s" % e
    rows = doc.get("rows")
    if not isinstance(rows, list):
        return False, None, "baseline file rows invalid"
    try:
        s = fk_summary(rows)
    except Exception as e:
        return False, None, "baseline rows invalid: %s" % e
    for k in ("total", "by_table_parent", "list_sha256"):
        if s[k] != fk_baseline.get(k):
            return False, None, "baseline %s mismatch" % k
    return True, rows, ""


def rebuild_baseline_from_backup(root, M) -> tuple:
    """§3.8.5 规则 2a：从已验证的备份 B 重算 foreign_key_check 并逐项比对 M.fk_baseline。

    一致 → 原子写回基线文件（os.replace）→ (True, rows, ''）。
    不一致/无法重建 → (False, None, reason)，不动任何文件。
    """
    root = Path(root)
    rid = M.get("recovery_id")
    b_rec = M.get("backup") or {}
    b_path = b_rec.get("path")
    if not b_path or not Path(b_path).is_file():
        return False, None, "backup missing"
    if not record_matches(b_path, b_rec):
        return False, None, "backup changed"
    try:
        rows = fk_rows(b_path)
    except Exception as e:
        return False, None, "foreign_key_check failed: %s" % e
    try:
        s = fk_summary(rows)
    except Exception as e:
        return False, None, "fk summary failed: %s" % e
    fb = M.get("fk_baseline") or {}
    for k in ("total", "by_table_parent", "list_sha256"):
        if s[k] != fb.get(k):
            return False, None, "rebuilt baseline %s mismatch" % k
    try:
        rep_dir = root / "recovery_reports"
        rep_dir.mkdir(parents=True, exist_ok=True)
        rel = fb.get("file") or ("recovery_reports/%s-baseline.json" % rid)
        target = root / rel
        doc = {
            "recovery_id": rid,
            "backup": {"path": str(b_path), "sha256": b_rec.get("sha256")},
            "total": len(rows), "by_table_parent": s["by_table_parent"],
            "rows": rows,
        }
        data = json.dumps(doc, ensure_ascii=False).encode("utf-8")
        write_replace_atomic(target, data)
        ok, _rows, reason = read_baseline_file_check(root, fb)
        if not ok:
            return False, None, "rebuilt baseline verify failed: %s" % reason
    except Exception as e:
        return False, None, "baseline rebuild write failed: %s" % e
    return True, rows, ""


def check_or_rebuild_baseline(root, M) -> tuple:
    """验证基线文件可用；缺失/损坏/不一致 → 从 B 重建。

    返回 (ok: bool, rows|None, rebuilt: bool, reason: str)。
    """
    ok, rows, reason = read_baseline_file_check(root, M.get("fk_baseline"))
    if ok:
        return True, rows, False, ""
    ok2, rows2, reason2 = rebuild_baseline_from_backup(root, M)
    if ok2:
        return True, rows2, True, "rebuilt"
    return False, None, False, "%s; rebuild: %s" % (reason, reason2)


def write_recovery_report(root, M, *, result: str = "completed",
                          fk_after=None, added=None, missing=None,
                          extra: dict | None = None) -> Path:
    """§3.8.5 规则 5：恢复/回退报告写 <库>/recovery_reports/<recovery_id>.json。"""
    root = Path(root)
    rid = M.get("recovery_id")
    rep_dir = root / "recovery_reports"
    rep_dir.mkdir(parents=True, exist_ok=True)
    fb = M.get("fk_baseline") or {}
    b_rec = M.get("backup") or {}
    doc = {
        "recovery_id": rid,
        "result": result,
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "backup": {"path": b_rec.get("path"), "sha256": b_rec.get("sha256")},
        "quick_check": "ok" if result == "completed" else (M.get("results", {}).get("quick_check") or ""),
        "fk_baseline": {"total": fb.get("total"), "by_table_parent": fb.get("by_table_parent")},
        "fk_after": (fk_after or M.get("results", {}).get("fk_after") or {}),
        "added": added if added is not None else [],
        "missing": missing if missing is not None else [],
        # Recovery-report JSON contract field (data, not UI copy); consumed by
        # diagnostic export, never rendered as a UI label.
        "history_orphan_note": "fk_baseline 为原始备份的历史外键异常，恢复保留、不删除任何记录",  # i18n:ok -- JSON data field
    }
    if extra:
        doc.update(extra)
    write_replace_atomic(report_file_path(root, rid),
                         json.dumps(doc, ensure_ascii=False).encode("utf-8"))
    return report_file_path(root, rid)


# ---------------------------------------------------------------- startup backups residue scan (R-a..R-d)
def scan_startup_residues(root) -> dict:
    """T0 残留扫描（§3.8.6-D1）。返回 {blocking_reason, blocking_files, notices, ...}。

    - R-a: catalog.db 不存在，且库目录里有 catalog.corrupt-*.db 存档，且没有可读标记
    - R-b: 库目录里有 catalog.restoring-*.tmp，且没有可读标记
    - R-c: 只有标记 tmp（.db_recovery.json.*.tmp）→ 不阻塞，列出
    - R-d: catalog.db 在、有存档、没有标记，且存档的 recovery_id 没有对应报告 → 非阻塞提示
    只在 T0 且「标记不存在」时调用（标记存在由状态机处理）。
    """
    root = Path(root)
    out = {"blocking_reason": "", "blocking_files": [], "notices": [], "r": {}}
    entries = list(root.iterdir()) if root.is_dir() else []
    archives = [p for p in entries
                if p.name.startswith("catalog.corrupt-")
                and p.name.endswith(".db") and p.is_file()]
    tmps = [p for p in entries if p.name.startswith("catalog.restoring-") and p.name.endswith(".tmp")]
    marker_tmps = [p for p in entries if p.name.startswith(".db_recovery.json.") and p.name.endswith(".tmp")]
    db_exists = (root / "catalog.db").exists()

    if not db_exists and archives:
        out["blocking_reason"] = "R-a: catalog.db missing but archive present without readable marker"
        out["blocking_files"] = [str(p) for p in archives]
        out["r"]["R-a"] = True
        return out
    if tmps:
        out["blocking_reason"] = "R-b: catalog.restoring-*.tmp present without readable marker"
        out["blocking_files"] = [str(p) for p in tmps]
        out["r"]["R-b"] = True
        return out
    if marker_tmps:
        out["r"]["R-c"] = True
        out["notices"].append("residual marker tmp listed: %s" % ", ".join(p.name for p in marker_tmps))
    if db_exists and archives:
        # R-d: archive recovery_id has no matching recovery report → non-blocking notice
        unknown = []
        for a in archives:
            name = a.name[len("catalog.corrupt-"):]
            rid = name[:-3] if name.endswith(".db") else name
            if not rid:
                continue
            if not (root / "recovery_reports" / ("%s.json" % rid)).is_file():
                unknown.append(rid)
        if unknown:
            out["r"]["R-d"] = True
            out["notices"].append(
                "detected a recovery that left no report (recovery_id=%s); "
                "continuing normal startup" % ",".join(sorted(set(unknown))))
    return out
