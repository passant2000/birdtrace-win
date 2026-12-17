# -*- coding: utf-8 -*-
"""B1 C-B 数据库恢复持久化状态机 + 启动保护时序（执行规格 V12 §3.8 / §3.1）。

- `.db_recovery.json` 恢复标记（独立于 catalog.db）：14 个持久化状态、
  G1–G20 + G9a 崩溃节点判定、回滚四态、needs_user、残留扫描 R-a..R-d。
- T0–T14 启动时序：先恢复标记 → 保护备份(protect) → quick_check →
  (C-B) → 锁 → 锁内重读 → recovery-mode 对账/dirty → normal 备份 →
  Library(迁移) → Sidecar flush → foreign_key_check 报告 → 删退出标记。
- C-B 恢复：T4b 锁外只读扫描候选 → 用户选择 → T5 取锁 → T5b 锁内二次检查
  → 先写基线文件 → planned 标记 → 状态机 → completed → 回 T1。

不依赖 Qt；UI 通过 StartupUI 回调注入（main.py 接入 Qt 对话框，测试用 stub）。
所有文件操作只在传入的 <库> 目录内进行。
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import db_safety as S
from ..i18n import t

_O_BIN = getattr(os, "O_BINARY", 0)


# ================================================================ outcome types
@dataclass
class Outcome:
    status: str                 # no_marker | completed | rolled_back | needs_user |
                               # rollback_failed | lock_busy | blocked
    stage: str = ""
    reason: str = ""
    message: str = ""
    files: list = field(default_factory=list)
    marker: dict | None = None


@dataclass
class StartupResult:
    status: str                 # ready | blocked
    library: object = None
    reason: str = ""
    message: str = ""
    notices: list = field(default_factory=list)


class MarkerCorrupt(Exception):
    pass


class MarkerWriteError(Exception):
    pass


class _RollbackFail(Exception):
    pass


class StartupUI:
    """启动/恢复阶段的用户交互回调（默认无交互：阻塞即 exit）。"""

    def notify(self, message: str):
        print(message)

    def progress(self, message: str):
        pass

    def blocked_action(self, ctx: dict) -> str:
        """返回 'retry' 或 'exit'。ctx: {kind, reason, message, files, ...}"""
        return "exit"

    def choose_backup(self, ctx: dict):
        """C-B 对话框：ctx={evidence, candidates}；返回候选 path 或 None（退出）。"""
        return None


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ================================================================ marker io
def read_marker(root):
    p = S.lib_paths(root)["marker"]
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_bytes().decode("utf-8"))
    except Exception as e:
        raise MarkerCorrupt("marker unreadable: %s" % e)
    if not isinstance(data, dict) or "stage" not in data or "recovery_id" not in data:
        raise MarkerCorrupt("marker fields missing")
    if data["stage"] not in S.STAGES:
        raise MarkerCorrupt("unknown stage %r" % data.get("stage"))
    return data


def _marker_bytes(M: dict) -> bytes:
    return json.dumps(M, ensure_ascii=False, sort_keys=True).encode("utf-8")


def write_marker_new(root, M: dict):
    # 唯一 tmp（独占创建）；崩溃残留的旧 marker tmp 不自动清理（T0 残留扫描列出）
    S.write_new_atomic(S.lib_paths(root)["marker"], _marker_bytes(M))


def persist_update(root, M: dict, *, stage=None, results_update=None, bump=True):
    if stage is not None:
        M["stage"] = stage
    if results_update:
        M.setdefault("results", {}).update(results_update)
    if bump:
        M["seq"] = int(M.get("seq", 0)) + 1
    M["updated_at"] = _now_iso()
    S.write_replace_atomic(S.lib_paths(root)["marker"], _marker_bytes(M))


def _persist(root, M, **kw):
    try:
        persist_update(root, M, **kw)
    except Exception as e:
        raise MarkerWriteError(str(e))


# ================================================================ small helpers
def _orig_paths(root):
    p = S.lib_paths(root)
    return {"db": p["db"], "wal": p["wal"], "shm": p["shm"]}


def _arch(M, root, part):
    ap = M.get("archive_paths") or {}
    v = ap.get(part)
    if v:
        return Path(v)
    return S.archive_paths(root, M["recovery_id"])[part]


def _tmp(root, M):
    p = M.get("tmp_path")
    if p:
        return Path(p)
    return S.restoring_tmp_path(root, M["recovery_id"])


def _content_matches(path, rec: dict) -> bool:
    """只比 size + sha256（T / 新库 vs 备份：身份本来就不同）。"""
    path = Path(path)
    try:
        st = os.stat(str(path))
    except OSError:
        return False
    if rec.get("size") is not None and int(st.st_size) != int(rec["size"]):
        return False
    if rec.get("sha256"):
        try:
            if S.sha256_file(path) != rec["sha256"]:
                return False
        except OSError:
            return False
    return True


def _quick_check(path) -> str:
    try:
        con = sqlite3.connect("file:%s?mode=ro" % str(path).replace("\\", "/"),
                              uri=True, timeout=10.0)
    except sqlite3.Error as e:
        return "open_failed: %s" % e
    try:
        rows = [tuple(r)[0] for r in con.execute("PRAGMA quick_check").fetchall()]
    except sqlite3.Error as e:
        return "error: %s" % e
    finally:
        con.close()
    return "ok" if rows == ["ok"] else "; ".join(str(x) for x in rows[:3])


def _copy_into_fd(src_path, fd) -> tuple:
    """把 src 内容写入已打开的 fd（独占创建的 T），fsync 并返回 (size, sha256)。"""
    import hashlib
    h = hashlib.sha256()
    size = 0
    with open(str(src_path), "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
            size += len(b)
            mv = memoryview(b)
            while mv:
                n = os.write(fd, mv)
                mv = mv[n:]
    os.fsync(fd)
    return size, h.hexdigest()


def _check_originals(root, M) -> bool:
    op = _orig_paths(root)
    for part in ("db", "wal", "shm"):
        rec = (M.get("original") or {}).get(part) or {}
        if not S.record_matches(op[part], rec):
            return False
        if _arch(M, root, part).exists():
            return False
    return True


def _check_archived_all(root, M) -> tuple:
    op = _orig_paths(root)
    for part in ("db", "wal", "shm"):
        rec = (M.get("original") or {}).get(part) or {}
        if op[part].exists():
            return False, "%s still at original path" % part
        arch = _arch(M, root, part)
        if rec.get("existed"):
            # G7 特例：S 不在且 S′ 也不在 → 已记 shm_absent（-shm 可由 WAL 重建）
            if (part == "shm" and not arch.exists()
                    and (M.get("results") or {}).get("shm_archive") == "shm_absent"):
                continue
            if not S.record_matches(arch, rec):
                return False, "%s archive mismatch" % part
        else:
            if arch.exists():
                return False, "%s archive unexpected" % part
    return True, ""


def _needs(root, M, reason, message="", files=None, resume_stage=None):
    prev = M.get("stage")
    M.setdefault("results", {})["needs_user"] = {
        "reason": reason, "message": message, "files": list(files or []),
        "resume_stage": resume_stage or prev,
    }
    _persist(root, M, stage="needs_user")
    return Outcome("needs_user", stage="needs_user", reason=reason,
                   message=message, files=list(files or []))


def _enter_rollback(root, M, failed_stage, reason):
    M.setdefault("results", {})["rollback_ctx"] = {
        "failed_stage": failed_stage, "reason": reason, "message": reason}
    _persist(root, M, stage="rollback")


# ================================================================ state machine
def _advance(root, M):
    """按 stage 推进状态机，直到终态 / needs_user / rollback_failed。"""
    root = Path(root)
    P = S.lib_paths(root)
    rid = M.get("recovery_id") or ""

    while True:
        stage = M.get("stage")

        # ---------------------------------------------------------- planned (G1)
        if stage == "planned":
            if not _check_originals(root, M):
                return _needs(root, M, "original_mismatch",
                              t("原始文件组与标记记录不一致", "Original file group differs from marker record"))
            if _tmp(root, M).exists():
                return _needs(root, M, "tmp_exists_unexpected",
                              t("planned 阶段不应存在 T", "T must not exist in planned stage"),
                              files=[str(_tmp(root, M))])
            if not S.record_matches(M["backup"]["path"], M["backup"]):
                return _needs(root, M, "backup_mismatch", t("选定备份与记录不一致", "Selected backup differs from marker record"))
            _persist(root, M, stage="archiving_db")
            continue

        # ---------------------------------------------------------- archiving_db (G2/G3)
        if stage == "archiving_db":
            orig = M["original"]["db"]
            arch = _arch(M, root, "db")
            D = P["db"]
            if not orig.get("existed"):
                if D.exists() or arch.exists():
                    return _needs(root, M, "db_state_unexpected", t("D 状态与记录不符", "Database state differs from marker record"))
                M.setdefault("results", {})["db_archive"] = "skipped"
                _persist(root, M, stage="archiving_wal")
                continue
            if D.exists() and not arch.exists():
                if not S.record_matches(D, orig):
                    return _needs(root, M, "db_original_mismatch", t("原库与记录不一致", "Original database differs from marker record"))
                try:
                    os.rename(str(D), str(arch))
                except OSError as e:
                    _enter_rollback(root, M, "archiving_db", "db_rename_failed: %s" % e)
                    continue
                M.setdefault("results", {})["db_archive"] = {
                    "path": str(arch), "size": orig.get("size"),
                    "sha256": orig.get("sha256")}
                _persist(root, M, stage="archiving_wal")
                continue
            if (not D.exists()) and arch.exists():
                if not S.record_matches(arch, orig):
                    return _needs(root, M, "db_archive_mismatch", t("存档与记录不一致", "Archive differs from marker record"))
                M.setdefault("results", {})["db_archive"] = {
                    "path": str(arch), "size": orig.get("size"),
                    "sha256": orig.get("sha256")}
                _persist(root, M, stage="archiving_wal")
                continue
            return _needs(root, M, "db_archive_state",
                          t("D 与存档状态无法判定（D=%s arch=%s）", "Cannot determine D/archive state (D=%s arch=%s)")
                          % (D.exists(), arch.exists()))

        # ---------------------------------------------------------- archiving_wal (G4/G5)
        if stage == "archiving_wal":
            orig = M["original"]["wal"]
            arch = _arch(M, root, "wal")
            W = P["wal"]
            if not orig.get("existed"):
                if W.exists() or arch.exists():
                    return _needs(root, M, "wal_state_unexpected", t("W 状态与记录不符", "WAL state differs from marker record"))
                M.setdefault("results", {})["wal_archive"] = "skipped"
                _persist(root, M, stage="archiving_shm")
                continue
            if W.exists() and not arch.exists():
                if not S.record_matches(W, orig):
                    return _needs(root, M, "wal_original_mismatch", t("原 WAL 与记录不一致", "Original WAL differs from marker record"))
                try:
                    os.rename(str(W), str(arch))
                except OSError as e:
                    _enter_rollback(root, M, "archiving_wal", "wal_rename_failed: %s" % e)
                    continue
                M.setdefault("results", {})["wal_archive"] = {
                    "path": str(arch), "size": orig.get("size"),
                    "sha256": orig.get("sha256")}
                _persist(root, M, stage="archiving_shm")
                continue
            if (not W.exists()) and arch.exists():
                if not S.record_matches(arch, orig):
                    return _needs(root, M, "wal_archive_mismatch", t("WAL 存档与记录不一致", "WAL archive differs from marker record"))
                M.setdefault("results", {})["wal_archive"] = {
                    "path": str(arch), "size": orig.get("size"),
                    "sha256": orig.get("sha256")}
                _persist(root, M, stage="archiving_shm")
                continue
            if (not W.exists()) and (not arch.exists()):
                return _needs(root, M, "wal_missing",
                              t("WAL 不在且存档也不在，不猜测", "WAL and its archive are both absent; refusing to guess"))
            return _needs(root, M, "wal_archive_state",
                          t("W 与存档状态无法判定（W=%s arch=%s）", "Cannot determine WAL/archive state (W=%s arch=%s)")
                          % (W.exists(), arch.exists()))

        # ---------------------------------------------------------- archiving_shm (G6/G7)
        if stage == "archiving_shm":
            orig = M["original"]["shm"]
            arch = _arch(M, root, "shm")
            Sf = P["shm"]
            if not orig.get("existed"):
                if Sf.exists() or arch.exists():
                    return _needs(root, M, "shm_state_unexpected", t("S 状态与记录不符", "SHM state differs from marker record"))
                M.setdefault("results", {})["shm_archive"] = "skipped"
                _persist(root, M, stage="archived")
                continue
            if Sf.exists() and not arch.exists():
                if not S.record_matches(Sf, orig):
                    return _needs(root, M, "shm_original_mismatch", t("原 SHM 与记录不一致", "Original SHM differs from marker record"))
                try:
                    os.rename(str(Sf), str(arch))
                except OSError as e:
                    _enter_rollback(root, M, "archiving_shm", "shm_rename_failed: %s" % e)
                    continue
                M.setdefault("results", {})["shm_archive"] = {
                    "path": str(arch), "size": orig.get("size"),
                    "sha256": orig.get("sha256")}
                _persist(root, M, stage="archived")
                continue
            if (not Sf.exists()) and arch.exists():
                if not S.record_matches(arch, orig):
                    return _needs(root, M, "shm_archive_mismatch", t("SHM 存档与记录不一致", "SHM archive differs from marker record"))
                M.setdefault("results", {})["shm_archive"] = {
                    "path": str(arch), "size": orig.get("size"),
                    "sha256": orig.get("sha256")}
                _persist(root, M, stage="archived")
                continue
            if (not Sf.exists()) and (not arch.exists()):
                # G7 条件：S 不在且 S′ 也不在 → 记 shm_absent 后推进
                M.setdefault("results", {})["shm_archive"] = "shm_absent"
                _persist(root, M, stage="archived")
                continue
            return _needs(root, M, "shm_archive_state",
                          t("S 与存档状态无法判定（S=%s arch=%s）", "Cannot determine SHM/archive state (S=%s arch=%s)")
                          % (Sf.exists(), arch.exists()))

        # ---------------------------------------------------------- archived (G8)
        if stage == "archived":
            ok, why = _check_archived_all(root, M)
            if not ok:
                return _needs(root, M, "archived_state", why)
            if _tmp(root, M).exists():
                return _needs(root, M, "tmp_exists_at_archived",
                              t("archived 阶段 T 不应存在", "T must not exist in archived stage"),
                              files=[str(_tmp(root, M))])
            if not S.record_matches(M["backup"]["path"], M["backup"]):
                return _needs(root, M, "backup_mismatch", t("选定备份与记录不一致", "Selected backup differs from marker record"))
            M["tmp_path"] = str(_tmp(root, M))
            M["tmp_identity"] = None
            _persist(root, M, stage="copying_backup")
            continue

        # ---------------------------------------------------------- copying_backup (G9/G9a/G10/G11)
        if stage == "copying_backup":
            B = M["backup"]
            tmp = _tmp(root, M)
            if not S.record_matches(B["path"], B):
                return _needs(root, M, "backup_mismatch", t("选定备份与记录不一致", "Selected backup differs from marker record"))
            ti = M.get("tmp_identity")
            if not ti:
                # milestone #1：tmp_identity == null
                if tmp.exists():
                    return _needs(root, M, "tmp_identity_unrecorded",
                                  t("T 已存在但身份尚未写入标记（G9a）— 不猜归属、不删除", "T exists but its identity is not recorded in marker (G9a); refusing to guess or delete"),
                                  files=[str(tmp)])
                try:
                    fd = os.open(str(tmp), os.O_CREAT | os.O_EXCL | os.O_WRONLY | _O_BIN)
                except FileExistsError:
                    return _needs(root, M, "tmp_identity_unrecorded",
                                  t("独占创建 T 失败：目标已存在", "Exclusive creation of T failed: target already exists"), files=[str(tmp)])
                except OSError as e:
                    _enter_rollback(root, M, "copying_backup",
                                    "tmp_create_failed: %s" % e)
                    continue
                try:
                    M["tmp_identity"] = S._identity_from_stat(os.fstat(fd))
                except Exception as e:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    _enter_rollback(root, M, "copying_backup",
                                    "tmp_fstat_failed: %s" % e)
                    continue
                try:
                    _persist(root, M)          # copying_backup #2 (identity recorded)
                except MarkerWriteError:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    raise
                try:
                    size, sha = _copy_into_fd(B["path"], fd)
                except OSError as e:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    _enter_rollback(root, M, "copying_backup",
                                    "copy_failed: %s" % e)
                    continue
                try:
                    os.close(fd)
                except OSError:
                    pass
                if size != B.get("size") or sha != B.get("sha256"):
                    _enter_rollback(root, M, "copying_backup",
                                    "copy_verify_failed")
                    continue
                M.setdefault("results", {})["tmp"] = {"size": size, "sha256": sha}
                _persist(root, M, stage="backup_tmp_ready")
                continue
            # milestone #2：tmp_identity 已记
            if not tmp.exists():
                # A1：T 已删、重建前 → 直接独占创建
                try:
                    fd = os.open(str(tmp), os.O_CREAT | os.O_EXCL | os.O_WRONLY | _O_BIN)
                except OSError as e:
                    _enter_rollback(root, M, "copying_backup",
                                    "tmp_create_failed: %s" % e)
                    continue
                M["tmp_identity"] = S._identity_from_stat(os.fstat(fd))
                try:
                    _persist(root, M)
                except MarkerWriteError:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    raise
                try:
                    size, sha = _copy_into_fd(B["path"], fd)
                except OSError as e:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    _enter_rollback(root, M, "copying_backup",
                                    "copy_failed: %s" % e)
                    continue
                try:
                    os.close(fd)
                except OSError:
                    pass
                if size != B.get("size") or sha != B.get("sha256"):
                    _enter_rollback(root, M, "copying_backup", "copy_verify_failed")
                    continue
                M.setdefault("results", {})["tmp"] = {"size": size, "sha256": sha}
                _persist(root, M, stage="backup_tmp_ready")
                continue
            # T exists：唯一依据 = 身份 == M.tmp_identity（非空）
            if not S.identity_matches(tmp, ti):
                return _needs(root, M, "tmp_identity_mismatch",
                              t("T 身份与标记记录不一致 — 不动 T", "T identity differs from marker record; leaving T untouched"),
                              files=[str(tmp)])
            try:
                size = os.stat(str(tmp)).st_size
                sha = S.sha256_file(tmp)
            except OSError as e:
                return _needs(root, M, "tmp_unreadable", str(e), files=[str(tmp)])
            if size == B.get("size") and sha == B.get("sha256"):
                # G11：复制完成、下一状态未持久化 → 只补记
                M.setdefault("results", {})["tmp"] = {"size": size, "sha256": sha}
                _persist(root, M, stage="backup_tmp_ready")
                continue
            # G10：身份核验通过 → 删 T → 独占重建 → 新身份 → 持久化 #2 → 复制
            try:
                os.remove(str(tmp))
            except OSError as e:
                _enter_rollback(root, M, "copying_backup", "tmp_remove_failed: %s" % e)
                continue
            try:
                fd = os.open(str(tmp), os.O_CREAT | os.O_EXCL | os.O_WRONLY | _O_BIN)
            except OSError as e:
                _enter_rollback(root, M, "copying_backup",
                                "tmp_recreate_failed: %s" % e)
                continue
            M["tmp_identity"] = S._identity_from_stat(os.fstat(fd))
            try:
                _persist(root, M)
            except MarkerWriteError:
                try:
                    os.close(fd)
                except OSError:
                    pass
                raise
            try:
                size, sha = _copy_into_fd(B["path"], fd)
            except OSError as e:
                try:
                    os.close(fd)
                except OSError:
                    pass
                _enter_rollback(root, M, "copying_backup", "copy_failed: %s" % e)
                continue
            try:
                os.close(fd)
            except OSError:
                pass
            if size != B.get("size") or sha != B.get("sha256"):
                _enter_rollback(root, M, "copying_backup", "copy_verify_failed")
                continue
            M.setdefault("results", {})["tmp"] = {"size": size, "sha256": sha}
            _persist(root, M, stage="backup_tmp_ready")
            continue

        # ---------------------------------------------------------- backup_tmp_ready (G12/G13)
        if stage == "backup_tmp_ready":
            B = M["backup"]
            tmp = _tmp(root, M)
            D = P["db"]
            if not S.record_matches(B["path"], B):
                return _needs(root, M, "backup_mismatch", t("选定备份与记录不一致", "Selected backup differs from marker record"))
            t_exists = tmp.exists()
            d_exists = D.exists()
            ti = M.get("tmp_identity")
            if t_exists:
                if not S.identity_matches(tmp, ti):
                    return _needs(root, M, "tmp_identity_mismatch",
                                  t("T 身份与标记记录不一致 — 不动 T", "T identity differs from marker record; leaving T untouched"),
                                  files=[str(tmp)])
                if not d_exists:
                    if not _content_matches(tmp, B):
                        return _needs(root, M, "tmp_sha_mismatch",
                                      t("T 内容与备份不一致", "T content differs from backup"), files=[str(tmp)])
                    try:
                        os.rename(str(tmp), str(D))
                    except OSError as e:
                        _enter_rollback(root, M, "backup_tmp_ready",
                                        "land_failed: %s" % e)
                        continue
                    # NTFS tunneling 会把旧 D 的创建时刻沿用给刚落定的 D；把 T 的
                    # 创建时刻恢复回去，保持 M.tmp_identity 对 D 仍成立
                    S.restore_created_time(D, (ti or {}).get("created_ns"))
                    if not _content_matches(D, B):
                        return _needs(root, M, "d_verify_failed",
                                      t("落定后 D 与备份不一致", "Database differs from backup after landing"))
                    M.setdefault("results", {})["D"] = {
                        "path": str(D), "sha256": B.get("sha256")}
                    _persist(root, M, stage="new_db_installed")
                    continue
                # D 与 T 都在
                if _content_matches(D, B) and S.identity_matches(tmp, ti):
                    try:
                        os.remove(str(tmp))
                    except OSError as e:
                        _enter_rollback(root, M, "backup_tmp_ready",
                                        "tmp_remove_failed: %s" % e)
                        continue
                    M.setdefault("results", {})["D"] = {
                        "path": str(D), "sha256": B.get("sha256")}
                    _persist(root, M, stage="new_db_installed")
                    continue
                return _needs(root, M, "backup_tmp_ready_both_mismatch",
                              t("D 与 T 同时存在且无法判定", "Both D and T exist and cannot be disambiguated"),
                              files=[str(D), str(tmp)])
            if d_exists and _content_matches(D, B):
                M.setdefault("results", {})["D"] = {
                    "path": str(D), "sha256": B.get("sha256")}
                _persist(root, M, stage="new_db_installed")
                continue
            return _needs(root, M, "d_missing_or_mismatch",
                          t("D 缺失或与备份不一致（T 也不存在）", "Database missing or differs from backup (and T is absent)"))

        # ---------------------------------------------------------- new_db_installed (G14)
        if stage == "new_db_installed":
            if not _content_matches(P["db"], M["backup"]):
                return _needs(root, M, "d_sha_mismatch", t("新库与备份不一致", "New database differs from backup"))
            _persist(root, M, stage="validating")
            continue

        # ---------------------------------------------------------- validating (G15)
        if stage == "validating":
            D = P["db"]
            B = M["backup"]
            if not _content_matches(D, B):
                return _needs(root, M, "d_sha_mismatch", t("新库与备份不一致", "New database differs from backup"))
            ok, rows, rebuilt, reason = S.check_or_rebuild_baseline(root, M)
            if not ok:
                return _needs(root, M, "baseline_unverifiable", reason,
                              resume_stage="validating")
            if rebuilt:
                M.setdefault("results", {})["baseline_rebuilt"] = True
            qc = _quick_check(D)
            if qc != "ok":
                _enter_rollback(root, M, "validating",
                                "quick_check_failed: %s" % qc)
                continue
            try:
                fk_after = S.fk_rows(D)
            except Exception as e:
                return _needs(root, M, "fk_check_failed", str(e))
            after_sum = S.fk_summary(fk_after)
            fb = M["fk_baseline"]
            base_sum = {"total": fb.get("total"),
                        "by_table_parent": fb.get("by_table_parent"),
                        "list_sha256": fb.get("list_sha256")}
            if after_sum != base_sum:
                base_rows = sorted([list(r) for r in (rows or [])])
                added = [r for r in fk_after if r not in base_rows]
                missing = [r for r in base_rows if r not in fk_after]
                M.setdefault("results", {})["fk_diff"] = {
                    "added": added, "missing": missing}
                return _needs(root, M, "fk_differs_from_baseline",
                              t("外键结果与基线不一致（新增% d、消失 %d）", "Foreign-key result differs from baseline (added %d, removed %d)")
                              % (len(added), len(missing)),
                              resume_stage="validating")
            M.setdefault("results", {})["quick_check"] = "ok"
            M["results"]["fk_after"] = {
                "total": after_sum["total"],
                "by_table_parent": after_sum["by_table_parent"]}
            M["results"]["fk_after_list_sha256"] = after_sum["list_sha256"]
            _persist(root, M, stage="validated")
            continue

        # ---------------------------------------------------------- validated (G16)
        if stage == "validated":
            D = P["db"]
            B = M["backup"]
            if not _content_matches(D, B):
                return _needs(root, M, "d_sha_mismatch", t("新库与备份不一致", "New database differs from backup"))
            ok, rows, rebuilt, reason = S.check_or_rebuild_baseline(root, M)
            if not ok:
                return _needs(root, M, "baseline_unverifiable", reason,
                              resume_stage="validated")
            fk_after = M.get("results", {}).get("fk_after") or {}
            last_err = None
            for attempt in range(3):
                try:
                    S.write_recovery_report(root, M, result="completed",
                                            fk_after=fk_after)
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
                    time.sleep(0.02)
            if last_err is not None:
                M.setdefault("results", {})["report_error"] = str(last_err)
                try:
                    _persist(root, M)
                except MarkerWriteError:
                    pass
                return Outcome("blocked", stage="validated",
                               reason="report_write_failed",
                               message=str(last_err))
            _persist(root, M, stage="completed")
            continue

        # ---------------------------------------------------------- completed (G17)
        if stage == "completed":
            D = P["db"]
            B = M["backup"]
            if not _content_matches(D, B):
                return _needs(root, M, "d_sha_mismatch", t("新库与备份不一致", "New database differs from backup"))
            rp = S.report_file_path(root, rid)
            if not rp.is_file():
                ok, rows, rebuilt, reason = S.check_or_rebuild_baseline(root, M)
                if not ok:
                    return _needs(root, M, "baseline_unverifiable", reason,
                                  resume_stage="completed")
                fk_after = M.get("results", {}).get("fk_after") or {}
                try:
                    S.write_recovery_report(root, M, result="completed",
                                            fk_after=fk_after)
                except Exception as e:
                    return _needs(root, M, "report_write_failed", str(e),
                                  resume_stage="completed")
            # 删除 M 与残留标记 tmp（同进程重试 ≤5）
            ok = False
            last = ""
            for i in range(5):
                try:
                    os.remove(str(P["marker"]))
                    ok = True
                    break
                except FileNotFoundError:
                    ok = True
                    break
                except OSError as e:
                    last = str(e)
                    time.sleep(0.05 * (i + 1))
            if not ok:
                return Outcome("blocked", stage="completed",
                               reason="marker_delete_failed", message=last)
            # 残留标记 tmp（.db_recovery.json.<token>.tmp）不在 completed 自动删除：
            # 不按路径清理未知/无法证明归属的文件，由 T0 残留扫描列出（R-c）。
            return Outcome("completed", stage="completed")

        # ---------------------------------------------------------- rollback (G18/G19/G20)
        if stage == "rollback":
            return _rollback(root, M)

        # ---------------------------------------------------------- rollback_failed / needs_user
        if stage == "rollback_failed":
            files = M.get("results", {}).get("rollback_failed", {}).get("files") or []
            return Outcome("rollback_failed", stage="rollback_failed",
                           reason="rollback_failed", files=list(files))
        if stage == "needs_user":
            nu = M.get("results", {}).get("needs_user") or {}
            return Outcome("needs_user", stage="needs_user",
                           reason=nu.get("reason", "needs_user"),
                           message=nu.get("message", ""),
                           files=list(nu.get("files") or []))

        # unknown stage
        return _needs(root, M, "unknown_stage", t("未知状态 %r", "Unknown stage %r") % stage)


def _rollback(root, M):
    """回退（§3.8.4-E）：四态判定、先记后做、不删除存档/留证；失败 → rollback_failed。"""
    root = Path(root)
    P = S.lib_paths(root)
    rid = M["recovery_id"]
    rf = S.restore_failed_paths(root, rid)
    tmp = _tmp(root, M)
    res = M.setdefault("results", {})
    steps = res.setdefault("rollback_steps", [])

    def _rec(step):
        steps.append(step)
        _persist(root, M)

    try:
        # (1) 新库已落定 → 改名留证；其 W/S 衍生文件同样留证
        if P["db"].exists() and _content_matches(P["db"], M["backup"]):
            if rf["db"].exists():
                raise _RollbackFail("restore-failed db already exists")
            try:
                os.rename(str(P["db"]), str(rf["db"]))
            except OSError as e:
                raise _RollbackFail("rename D->restore-failed failed: %s" % e)
            _rec("db->restore-failed")
        for part in ("wal", "shm"):
            op = P[part]
            arch = _arch(M, root, part)
            rfp = rf[part]
            if op.exists():
                orig_existed = bool(M["original"][part].get("existed"))
                is_new_derivative = arch.exists() or (not orig_existed)
                if is_new_derivative:
                    if rfp.exists():
                        raise _RollbackFail("restore-failed %s already exists" % part)
                    try:
                        os.rename(str(op), str(rfp))
                    except OSError as e:
                        raise _RollbackFail("rename %s->restore-failed failed: %s"
                                            % (part, e))
                    _rec("%s->restore-failed" % part)
        # (2) T：先核身份（§3.8.4-F 第 10 条）
        if tmp.exists():
            if S.identity_matches(tmp, M.get("tmp_identity")):
                if rf["tmp"].exists():
                    raise _RollbackFail("restore-failed tmp already exists")
                try:
                    os.rename(str(tmp), str(rf["tmp"]))
                except OSError as e:
                    raise _RollbackFail("rename T->restore-failed failed: %s" % e)
                _rec("tmp->restore-failed")
            else:
                res["tmp_unverified"] = True
                _persist(root, M)
        # (3) 存档回原名（S′→S、W′→W、D′→D），四态判定
        for part in ("shm", "wal", "db"):
            orig = M["original"][part]
            op = P[part]
            arch = _arch(M, root, part)
            eo = op.exists()
            ea = arch.exists()
            if not orig.get("existed"):
                if ea or eo:
                    raise _RollbackFail("%s unexpected file (orig-existed=False)" % part)
                continue
            if (part == "shm" and not eo and not ea
                    and (M.get("results") or {}).get("shm_archive") == "shm_absent"):
                continue       # G7 特例：S 与 S′ 都不在（shm_absent，可重建）
            if eo and not ea:
                if not S.record_matches(op, orig):
                    raise _RollbackFail("%s content mismatch after rollback" % part)
                continue
            if (not eo) and ea:
                if not S.record_matches(arch, orig):
                    raise _RollbackFail("%s archive mismatch" % part)
                try:
                    os.rename(str(arch), str(op))
                except OSError as e:
                    raise _RollbackFail("restore %s failed: %s" % (part, e))
                S.restore_created_time(
                    op, (orig.get("file_identity") or {}).get("created_ns"))
                _rec("%s archive->original" % part)
                continue
            raise _RollbackFail("%s four-state conflict (orig=%s archive=%s)"
                                % (part, eo, ea))
        # verify all originals restored
        for part in ("db", "wal", "shm"):
            if (part == "shm" and not P[part].exists()
                    and not _arch(M, root, part).exists()
                    and (M.get("results") or {}).get("shm_archive") == "shm_absent"):
                continue
            if not S.record_matches(P[part], M["original"][part]):
                raise _RollbackFail("%s not restored to original" % part)
    except (_RollbackFail, MarkerWriteError) as e:
        if isinstance(e, MarkerWriteError):
            raise
        res["rollback_failed"] = {"reason": str(e), "files": _rollback_state_files(root, M)}
        _persist(root, M, stage="rollback_failed")
        return Outcome("rollback_failed", stage="rollback_failed",
                       reason=str(e), files=res["rollback_failed"]["files"])

    if res.get("tmp_unverified"):
        try:
            S.write_recovery_report(root, M, result="rolled_back",
                                    extra={"tmp_unverified": True})
        except Exception:
            pass
        res["needs_user"] = {"reason": "tmp_identity_unverified",
                             "message": t("回退完成但 T 身份无法证明，未改名", "Rollback finished but T identity could not be proven; not renamed"),
                             "files": [str(tmp)], "resume_stage": "rollback"}
        _persist(root, M, stage="needs_user")
        return Outcome("needs_user", stage="needs_user",
                       reason="tmp_identity_unverified",
                       message=t("回退完成但 T 身份无法证明，未改名", "Rollback finished but T identity could not be proven; not renamed"),
                       files=[str(tmp)])
    try:
        S.write_recovery_report(root, M, result="rolled_back")
    except Exception as e:
        return Outcome("blocked", stage="rollback", reason="report_write_failed",
                       message=str(e))
    try:
        os.remove(str(P["marker"]))
    except FileNotFoundError:
        pass
    except OSError as e:
        return Outcome("blocked", stage="rollback",
                       reason="marker_delete_failed", message=str(e))
    return Outcome("rolled_back", stage="rollback")


def _rollback_state_files(root, M):
    out = []
    for p in list(S.lib_paths(root).values()):
        if isinstance(p, Path) and p.exists() and p.is_file() and p.name != S.MARKER_NAME:
            if "corrupt-" in p.name or "restore-failed-" in p.name or "restoring-" in p.name:
                out.append(p.name)
    return sorted(out)


def _drive(root, M, ui):
    """推进状态机 + 处理 needs_user/rollback_failed 的 retry。"""
    attempts = 0
    while True:
        attempts += 1
        if attempts > 80:
            return Outcome("blocked", stage=M.get("stage"),
                           reason="too_many_retries")
        try:
            out = _advance(root, M)
        except MarkerWriteError as e:
            return Outcome("blocked", stage=M.get("stage"),
                           reason="marker_write_failed", message=str(e))
        if out.status in ("completed", "rolled_back"):
            return out
        action = "exit"
        if ui is not None:
            try:
                action = ui.blocked_action({
                    "kind": out.status, "reason": out.reason,
                    "message": out.message, "files": out.files,
                    "stage": out.stage}) or "exit"
            except Exception:
                action = "exit"
        if action != "retry":
            out.marker = M
            return out
        # retry：重新读盘上标记，恢复 resume_stage 后继续
        try:
            M2 = read_marker(root)
        except MarkerCorrupt as e:
            return Outcome("needs_user", stage="needs_user",
                           reason="marker_corrupt", message=str(e))
        if M2 is None:
            return Outcome("no_marker")
        M.clear()
        M.update(M2)
        st = M.get("stage")
        if st == "needs_user":
            rs = (M.get("results", {}).get("needs_user") or {}).get("resume_stage")
            if rs and rs in S.STAGES and rs not in (
                    "needs_user", "rollback_failed", "completed", "rollback"):
                M["stage"] = rs
            else:
                M["stage"] = "planned"
            try:
                _persist(root, M)
            except MarkerWriteError as e:
                return Outcome("blocked", stage=M.get("stage"),
                               reason="marker_write_failed", message=str(e))
        elif st == "rollback_failed":
            M["stage"] = "rollback"
            try:
                _persist(root, M)
            except MarkerWriteError as e:
                return Outcome("blocked", stage=M.get("stage"),
                               reason="marker_write_failed", message=str(e))
        else:
            # 状态被外部改动或仍是 needs_user 之外 → 继续按当前 stage
            pass


def _recover_locked(root, ui):
    """调用方已持锁：读取已存在的标记并驱动状态机。"""
    try:
        M = read_marker(root)
    except MarkerCorrupt as e:
        return Outcome("needs_user", stage="needs_user",
                       reason="marker_corrupt", message=str(e))
    if M is None:
        return Outcome("no_marker")
    return _drive(root, M, ui)


def recover_on_startup(root, ui=None, *, lock_wait=10.0):
    """T0 发现恢复标记后的入口：取锁 → 锁内重读/状态机。"""
    root = Path(root)
    P = S.lib_paths(root)
    if not P["marker"].exists():
        return Outcome("no_marker")
    lock = S.LibraryLock(root, wait=lock_wait)
    if not lock.acquire():
        return Outcome("lock_busy")
    try:
        return _recover_locked(root, ui)
    finally:
        lock.release()


# ================================================================ C-B flow
def _classify_db_readonly(db_path) -> tuple:
    """C-0 / T4 只读 quick_check 分类：('ok'|'corrupt'|'unknown', detail)。"""
    p = str(db_path).replace("\\", "/")
    try:
        con = sqlite3.connect("file:%s?mode=ro" % p, uri=True, timeout=5.0)
    except sqlite3.Error as e:
        return "unknown", "%s: %s" % (type(e).__name__, e)
    try:
        try:
            rows = con.execute("PRAGMA quick_check").fetchall()
        except sqlite3.Error as e:
            code = getattr(e, "sqlite_errorcode", None)
            msg = str(e)
            low = msg.lower()
            if code in (11, 26) or "malformed" in low or "not a database" in low:
                return "corrupt", msg
            return "unknown", "%s (code=%s)" % (msg, code)
        vals = [tuple(r)[0] for r in rows]
        if vals == ["ok"]:
            return "ok", ""
        return "corrupt", "quick_check: %s" % (vals[:5],)
    except sqlite3.Error as e:
        code = getattr(e, "sqlite_errorcode", None)
        msg = str(e)
        low = msg.lower()
        if code in (11, 26) or "malformed" in low or "not a database" in low:
            return "corrupt", msg
        return "unknown", "%s (code=%s)" % (msg, code)
    finally:
        con.close()


def scan_backup_candidates(backups_dir) -> list:
    """T4b ③：扫描候选备份（normal 优先 > protect），只读验证 + 外键结果记录。

    返回候选列表（只含可恢复的：quick_check == ok 且 foreign_key_check 可执行）；
    每个 dict: {path, kind, file_record, fk_rows, fk_count}。
    打不开/验证失败的标在返回值的 '_invalid' 里（附加属性，列表元素仍是 dict）。
    """
    backups_dir = Path(backups_dir)
    if not backups_dir.is_dir():
        return []
    normal = sorted(backups_dir.glob("catalog-*.db"),
                    key=lambda p: p.name, reverse=True)
    normal = [p for p in normal if not p.name.startswith("catalog-protect-")]
    protect = sorted(backups_dir.glob("catalog-protect-*.db"),
                     key=lambda p: p.name, reverse=True)
    cands = []
    invalid = []
    for kind, group in (("normal", normal), ("protect", protect)):
        for p in group:
            cls, detail = _classify_db_readonly(p)
            if cls != "ok":
                invalid.append({"path": str(p), "kind": kind, "reason": detail})
                continue
            try:
                rows = S.fk_rows(p)
            except Exception as e:
                invalid.append({"path": str(p), "kind": kind,
                                "reason": "foreign_key_check failed: %s" % e})
                continue
            cands.append({
                "path": str(p), "kind": kind,
                "file_record": S.file_record(p),
                "fk_rows": rows, "fk_count": len(rows),
            })
    scan_backup_candidates.invalid = invalid
    return cands


def _cb_flow(root, ui, *, lock_wait=10.0, allow_auto_recovery=None):
    """C-B 恢复流程（T4b 锁外 → 对话框 → T5 锁 → T5b 二次检查 → 基线+planned → 状态机）。

    返回字符串：'completed'（恢复完成，回 T1）| 'rolled_back'（回 T4b 重来）|
    'ok'（原库变回健康，回 T1）| 'blocked'（需人工处理/退出）。
    """
    root = Path(root)
    P = S.lib_paths(root)
    if allow_auto_recovery is None:
        allow_auto_recovery = S.supports_auto_recovery(root)
    rescan = 0
    while True:
        # ---- T4b 锁外只读 ----
        cls, evidence = _classify_db_readonly(P["db"])
        if cls == "ok":
            return "ok"
        if cls == "unknown":
            return "blocked"
        plan = {
            "db": S.file_record(P["db"]),
            "wal": S.file_record(P["wal"]),
            "shm": S.file_record(P["shm"]),
        }
        cands = scan_backup_candidates(P["backups"])
        if not cands:
            ui.notify("[c_b_no_candidate] database corrupt and no usable backup; do not continue without support or manual restore")
            act = ui.blocked_action({"kind": "c_b_no_candidate",
                                     "message": t("数据库损坏且无可用备份", "Database is corrupt and no usable backup exists"),
                                     "evidence": evidence})
            return "blocked" if act != "retry" else _cb_flow_retry(root, ui, lock_wait, allow_auto_recovery)
        if not allow_auto_recovery:
            ui.notify("[c_b_fs_unsupported] automatic recovery requires local NTFS")
            act = ui.blocked_action({"kind": "c_b_fs_unsupported",
                                     "message": t("当前文件系统不支持自动恢复", "Current filesystem does not support automatic recovery")})
            return "blocked" if act != "retry" else _cb_flow_retry(root, ui, lock_wait, allow_auto_recovery)
        chosen = ui.choose_backup({"evidence": evidence, "candidates": cands})
        if not chosen:
            return "blocked"
        cand = next((c for c in cands
                     if str(c["path"]) == str(chosen)), None)
        if cand is None:
            return "blocked"
        # ---- T5 取锁 ----
        lock = S.LibraryLock(root, wait=lock_wait)
        if not lock.acquire():
            act = ui.blocked_action({"kind": "lock_busy",
                                     "message": t("另一个鸟迹窗口正在使用此图库 / 恢复等待", "Another BirdTrace window is using this library / recovery is waiting")})
            if act == "retry":
                continue
            return "blocked"
        try:
            # T5b：先重读恢复标记
            if P["marker"].exists():
                oc = _recover_locked(root, ui)
                if oc.status == "completed":
                    return "completed"
                if oc.status == "rolled_back":
                    rescan = 0
                    continue
                if oc.status == "no_marker":
                    rescan = 0
                    continue
                if oc.status == "blocked":
                    act = ui.blocked_action({"kind": oc.reason,
                                             "message": oc.message})
                    if act == "retry":
                        continue
                return "blocked"
            # 锁内重读文件组 + 候选，与锁外 plan 比对
            why = ""
            for part in ("db", "wal", "shm"):
                rec = S.file_record(P[part])
                if part == "shm":
                    if not S.existence_matches(P[part], plan["shm"]):
                        why = "shm changed"
                        break
                else:
                    if rec != plan[part]:
                        why = "%s changed" % part
                        break
            if not why:
                if not S.record_matches(chosen, cand["file_record"]):
                    why = "candidate changed"
            rows2 = None
            if not why:
                try:
                    rows2 = S.fk_rows(chosen)
                except Exception as e:
                    why = "foreign_key_check failed: %s" % e
                else:
                    if rows2 != cand["fk_rows"]:
                        why = "candidate foreign_key_check changed"
            if why:
                rescan += 1
                if rescan >= 3:
                    ui.notify("[c_b_rescan_limit] file group kept changing; manual action required: %s" % why)
                    act = ui.blocked_action({"kind": "c_b_rescan_limit",
                                             "message": why})
                    if act == "retry":
                        rescan = 0
                        continue
                    return "blocked"
                continue   # 回 T4b 重扫（finally 释放锁）
            # 全部一致：先写基线文件，再写 planned 标记
            rid = str(uuid.uuid4())
            summary = S.fk_summary(rows2)
            try:
                S.write_baseline_file(root, rid, chosen, cand["file_record"], rows2)
            except Exception as e:
                ui.notify("[cb_baseline_write_failed] %s" % e)
                act = ui.blocked_action({"kind": "cb_baseline_write_failed",
                                         "message": str(e)})
                if act == "retry":
                    rescan = 0
                    continue
                return "blocked"
            arch = S.archive_paths(root, rid)
            M = {
                "recovery_id": rid,
                "started_at": _now_iso(),
                "original": plan,
                "backup": dict(cand["file_record"]),
                "stage": "planned",
                "results": {},
                "tmp_path": str(S.restoring_tmp_path(root, rid)),
                "tmp_identity": None,
                "archive_paths": {
                    "db": str(arch["db"]),
                    "wal": str(arch["wal"]) if plan["wal"].get("existed") else None,
                    "shm": str(arch["shm"]) if plan["shm"].get("existed") else None,
                },
                "updated_at": _now_iso(),
                "seq": 1,
                "fk_baseline": {
                    "total": summary["total"],
                    "by_table_parent": summary["by_table_parent"],
                    "list_sha256": summary["list_sha256"],
                    "file": "recovery_reports/%s-baseline.json" % rid,
                },
            }
            try:
                write_marker_new(root, M)
            except FileExistsError:
                continue
            except Exception as e:
                ui.notify("[cb_marker_write_failed] %s" % e)
                act = ui.blocked_action({"kind": "cb_marker_write_failed",
                                         "message": str(e)})
                if act == "retry":
                    rescan = 0
                    continue
                return "blocked"
            oc = _drive(root, M, ui)
            if oc.status == "completed":
                return "completed"
            if oc.status == "rolled_back":
                rescan = 0
                continue
            if oc.status == "no_marker":
                return "ok"
            return "blocked"
        finally:
            lock.release()


def _cb_flow_retry(root, ui, lock_wait, allow_auto_recovery):
    """helper: 用户选 retry 后重新进入 C-B 流程（避免深层递归）。"""
    return _cb_flow(root, ui, lock_wait=lock_wait,
                    allow_auto_recovery=allow_auto_recovery)


# ================================================================ startup gate
def _build_library(root, library_factory=None):
    if library_factory is not None:
        return library_factory(Path(root))
    from ..db import Library           # lazy import: 避免 db.py ↔ 本模块循环
    return Library(Path(root))


def _fk_startup_report(lib_or_root, notices):
    """T13：启动 foreign_key_check 只报告（不删、不改）。"""
    try:
        db_path = Path(lib_or_root.root) / "catalog.db" if hasattr(lib_or_root, "root") \
            else Path(lib_or_root) / "catalog.db"
        rows = S.fk_rows(db_path)
        if rows:
            msg = (t("启动完整性检查：发现 %d 条历史外键孤立记录（只报告，不删除）", "Startup integrity check: found %d historical foreign-key orphan row(s) (report only; nothing deleted)")
                   % len(rows))
            notices.append(msg)
        return rows
    except Exception as e:
        notices.append(t("启动 foreign_key_check 未完成：%s", "Startup foreign_key_check did not complete: %s") % e)
        return None


def _library_recovery_problems(lib) -> list[str]:
    """A6: 检查 Library 启动时隔离区/身份刷新恢复结果，失败/未知不得放行。"""
    problems: list[str] = []
    qrec = getattr(lib, "_quarantine_recovery", None)
    if isinstance(qrec, dict) and qrec.get("ok") is not True:
        errs = [str(x) for x in (qrec.get("errors") or []) if x]
        detail = "; ".join(errs) or "quarantine recovery failed or state unknown"
        problems.append("quarantine recovery incomplete: " + detail)
    if isinstance(qrec, dict):
        warns = [str(x) for x in (qrec.get("warnings") or []) if x]
        if warns:
            lib._startup_quarantine_warnings = warns
    irec = getattr(lib, "_identity_recovery", None)
    if isinstance(irec, dict) and irec.get("ok") is not True:
        err = str(irec.get("error") or "")
        errs = [str(x) for x in (irec.get("errors") or []) if x]
        detail = "; ".join([x for x in [err] + errs if x]) \
            or "identity refresh recovery incomplete"
        extra = []
        if irec.get("remaining") is not None:
            extra.append("remaining=%s" % irec.get("remaining"))
        if irec.get("invalid"):
            extra.append("invalid=%s" % irec.get("invalid"))
        if irec.get("diagnostics"):
            extra.append("diagnostics=%s" % irec.get("diagnostics"))
        if extra:
            detail += " (" + ", ".join(extra) + ")"
        problems.append("identity refresh recovery incomplete: " + detail)
    return problems


def _handle_library_recovery_block(lib, ui, notices):
    """返回 None（恢复成功）或 (action, message)；action='retry'/'blocked'。"""
    problems = _library_recovery_problems(lib)
    if not problems:
        warns = list(getattr(lib, "_startup_quarantine_warnings", []) or [])
        if warns:
            notices.append(t("隔离区恢复警告：%s", "Quarantine recovery warning: %s")
                           % "; ".join(warns))
        return None
    msg = t("数据恢复未完成或结果未知，已阻断启动（不会进入正常使用状态）：\n%s",
            "Recovery did not complete or its result is unknown; startup is "
            "blocked (normal use is not allowed yet):\n%s") \
        % "\n".join("- " + p for p in problems)
    ctx = {"kind": "recovery_incomplete", "message": msg,
           "detail": "; ".join(problems)}
    try:
        act = ui.blocked_action(ctx)
    except Exception:
        act = "exit"
    return ("retry" if act == "retry" else "blocked", msg)


def _ops_journal_state(root) -> dict:
    """P1-01: ops_journal 三态（pending/clean/unknown）。读取异常不得当 False。"""
    try:
        P = S.lib_paths(Path(root))
        jdir = P["journal"]
        if not os.path.exists(str(jdir)):
            return {"status": "clean", "files": [], "error": ""}
        if not jdir.is_dir():
            return {"status": "unknown", "files": [],
                    "error": "journal path is not a directory"}
        files = []
        with os.scandir(str(jdir)) as it:
            for ent in it:
                name = ent.name
                if not name.endswith(".json"):
                    continue
                if name == "_needs_attention.json" or ".corrupt-" in name:
                    continue
                if ent.is_file(follow_symlinks=False):
                    files.append(str(Path(jdir) / name))
        return {"status": "pending" if files else "clean",
                "files": sorted(files), "error": ""}
    except Exception as exc:
        return {"status": "unknown", "files": [],
                "error": "cannot enumerate ops_journal: %s" % exc}


def _has_pending_ops_journal(root) -> bool:
    """兼容入口：仅当状态可确认时返回 bool；unknown 抛错（不得静默 False）。"""
    st = _ops_journal_state(root)
    if st["status"] == "unknown":
        raise RuntimeError(st.get("error") or "ops_journal state unknown")
    return st["status"] == "pending"


def _resolved_corrupt_keys(root) -> tuple[set, list[str]]:
    """读取 recovery_reports/attention_resolved_*.json 的审计解除记录。"""
    from .fs_safety import norm_key
    rep = Path(root) / "recovery_reports"
    keys: set = set()
    errors: list[str] = []
    if not rep.is_dir():
        return keys, errors
    try:
        files = sorted(rep.glob("attention_resolved_*.json"))
    except OSError as exc:
        return keys, ["cannot list attention audit files: %s" % exc]
    for p in files:
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append("corrupt attention audit %s: %s" % (p.name, exc))
            continue
        if not isinstance(doc, dict) or doc.get("format") != \
                "birdtrace-attention-resolution/1":
            errors.append("invalid attention audit %s" % p.name)
            continue
        cfs = doc.get("corrupt_files")
        if not isinstance(cfs, list):
            errors.append("invalid attention audit corrupt_files %s" % p.name)
            continue
        for c in cfs:
            if isinstance(c, dict) and isinstance(c.get("path"), str) \
                    and isinstance(c.get("sha256"), str):
                try:
                    keys.add((norm_key(c["path"]),
                              c["sha256"].lower()))
                except Exception:
                    pass
    return keys, errors


def attention_state(root) -> dict:
    """A7: 根目录 _needs_attention.json 与 ops_journal 的 .corrupt-* 持续检查。

    返回 {status: clean/pending/unknown, attention_items, corrupt_files,
    errors, evidence}。任何损坏/不可读/未解决项目都不得视为 clean。
    """
    root = Path(root)
    from .diagnostic_store import preserve_corrupt_evidence, read_json_list
    from .fs_safety import norm_key
    out = {"status": "clean", "attention_items": [], "corrupt_files": [],
           "errors": [], "evidence": ""}
    ap = root / "_needs_attention.json"
    st = read_json_list(ap)
    if st["status"] in ("corrupt", "unreadable"):
        ev = ""
        if st["status"] == "corrupt":
            try:
                ev = str(preserve_corrupt_evidence(
                    root, ap, st.get("raw_bytes"), st.get("error") or "corrupt"))
            except Exception:
                ev = ""
        out["status"] = "unknown"
        out["evidence"] = ev
        out["errors"].append("attention file %s: %s"
                             % (st["status"], st.get("error") or ""))
    elif st["status"] == "ok" and st["items"]:
        out["attention_items"] = list(st["items"])
    jdir = S.lib_paths(root)["journal"]
    if os.path.exists(str(jdir)):
        if not jdir.is_dir():
            out["status"] = "unknown"
            out["errors"].append("ops_journal path is not a directory")
        else:
            try:
                entries = sorted(jdir.iterdir(), key=lambda p: p.name)
            except OSError as exc:
                out["status"] = "unknown"
                out["errors"].append("cannot list ops_journal: %s" % exc)
                entries = []
            resolved, rerrs = _resolved_corrupt_keys(root)
            if rerrs:
                out["status"] = "unknown"
                out["errors"].extend(rerrs)
            for p in entries:
                try:
                    if not p.is_file() or ".corrupt-" not in p.name:
                        continue
                except OSError as exc:
                    out["status"] = "unknown"
                    out["errors"].append("cannot stat journal entry %s: %s"
                                         % (p.name, exc))
                    continue
                try:
                    sha = S.sha256_file(p)
                except OSError as exc:
                    out["corrupt_files"].append({
                        "path": str(p), "sha256": "", "name": p.name,
                        "error": str(exc)})
                    out["status"] = "unknown"
                    out["errors"].append(
                        "cannot read corrupt journal %s: %s" % (p.name, exc))
                    continue
                key = (norm_key(str(p)), sha.lower())
                if key in resolved:
                    continue
                out["corrupt_files"].append({
                    "path": str(p), "sha256": sha, "name": p.name})
    if out["status"] != "unknown" and (
            out["attention_items"] or out["corrupt_files"]):
        out["status"] = "pending"
    return out


def resolve_attention(root, note: str) -> dict:
    """A7: 明确处理后记录审计结果，才允许解除 attention/corrupt 门禁。

    - 必须提供非空 note（处理说明）；
    - 先原子写 recovery_reports/attention_resolved_*.json 审计；
    - 审计成功后才清空 _needs_attention.json；不删除 .corrupt-* 原件。
    """
    import uuid
    from .diagnostic_store import read_json_list
    if not isinstance(note, str) or not note.strip():
        return {"ok": False, "error": "resolution note is required"}
    root = Path(root)
    st = attention_state(root)
    if st["status"] == "unknown":
        return {"ok": False, "error": "; ".join(st["errors"])
                or "attention state unknown", "state": st}
    if st["status"] == "clean":
        return {"ok": True, "audit": "", "resolved_attention": 0,
                "resolved_corrupt": 0}
    rep = root / "recovery_reports"
    rep.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    audit_path = rep / ("attention_resolved_%s_%s.json"
                        % (ts, uuid.uuid4().hex[:8]))
    doc = {
        "format": "birdtrace-attention-resolution/1",
        "resolved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "note": note.strip(),
        "attention_items": st["attention_items"],
        "corrupt_files": [{"path": c["path"], "sha256": c["sha256"],
                           "name": c.get("name") or Path(c["path"]).name}
                          for c in st["corrupt_files"]],
    }
    data = json.dumps(doc, ensure_ascii=False, indent=1).encode("utf-8")
    try:
        S.write_new_atomic(audit_path, data)
    except Exception as exc:
        return {"ok": False, "error": "cannot write attention audit: %s" % exc}
    ap = root / "_needs_attention.json"
    try:
        cur = read_json_list(ap)
        if cur["status"] == "ok" and cur["items"]:
            S.write_replace_atomic(
                ap, json.dumps([], ensure_ascii=False).encode("utf-8"))
    except Exception as exc:
        return {"ok": False, "audit": str(audit_path),
                "error": "audit recorded but cannot clear attention list: %s"
                         % exc}
    return {"ok": True, "audit": str(audit_path),
            "resolved_attention": len(st["attention_items"]),
            "resolved_corrupt": len(st["corrupt_files"])}


def startup_gate(root, ui=None, *, lock_wait=10.0, library_factory=None):
    """V12 T0–T14 启动保护时序（main.py 调用；QApplication 创建后）。

    返回 StartupResult：status='ready' + library，或 status='blocked'（调用方退出/提示）。
    """
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    (root / "thumbnails").mkdir(exist_ok=True)
    ui = ui if ui is not None else StartupUI()
    P = S.lib_paths(root)
    notices = []
    recovery_done_this_run = False

    for loop in range(40):
        # ---------------- T0：恢复标记 / 残留（优先于一切） ----------------
        if P["marker"].exists():
            oc = recover_on_startup(root, ui=ui, lock_wait=lock_wait)
            st = oc.status
            if st in ("no_marker", "completed"):
                recovery_done_this_run = recovery_done_this_run or (st == "completed")
                continue
            if st == "rolled_back":
                continue
            if st == "lock_busy":
                act = ui.blocked_action({
                    "kind": "lock_busy",
                    "message": t("另一个鸟迹窗口正在使用此图库 / 上次退出未收尾，正在等待图库锁", "Another BirdTrace window is using this library / previous exit was not cleaned up; waiting for library lock")})
                if act == "retry":
                    continue
                return StartupResult("blocked", reason="lock_busy")
            if st == "blocked":
                act = ui.blocked_action({
                    "kind": oc.reason or "blocked",
                    "message": oc.message or oc.reason,
                    "stage": oc.stage})
                if act == "retry":
                    continue
                return StartupResult("blocked", reason=oc.reason or "blocked",
                                     message=oc.message)
            # needs_user / rollback_failed：ui 已在 _drive 中问过；选择 exit → 阻塞
            return StartupResult("blocked", reason=oc.reason,
                                 message=oc.message)
        # 标记不存在 → 残留扫描（R-a/R-b/R-c/R-d）
        res = S.scan_startup_residues(root)
        notices.extend(res.get("notices") or [])
        if res.get("blocking_reason"):
            ctx = {"kind": "residue", "reason": res["blocking_reason"],
                   "message": res["blocking_reason"],
                   "files": res.get("blocking_files") or []}
            act = ui.blocked_action(ctx)
            if act == "retry":
                continue
            return StartupResult("blocked", reason=res["blocking_reason"])

        # ---------------- T1：强制退出标记（纯读，不删） ----------------
        had_forced_exit = P["forced"].exists()

        # ---------------- T2：分支判定（只取路径，不碰数据库） ----------------
        db_exists = P["db"].exists()

        if not db_exists:
            # ---------------- 新库流程 B（T11'） ----------------
            lock = S.LibraryLock(root, wait=lock_wait)
            if not lock.acquire():
                act = ui.blocked_action({
                    "kind": "lock_busy",
                    "message": t("另一个鸟迹窗口正在使用此图库", "Another BirdTrace window is using this library")})
                if act == "retry":
                    continue
                return StartupResult("blocked", reason="lock_busy")
            try:
                # 锁内重读 M 并重新确认 catalog.db 仍不存在
                if P["marker"].exists():
                    continue
                if P["db"].exists():
                    continue
                lib = _build_library(root, library_factory)
                rg = _handle_library_recovery_block(lib, ui, notices)
                if rg:
                    rg_act, rg_msg = rg
                    try:
                        lib.close()
                    except Exception:
                        pass
                    if rg_act == "retry":
                        continue
                    return StartupResult("blocked", reason="recovery_incomplete",
                                         message=rg_msg)
                _fk_startup_report(lib, notices)
                if had_forced_exit:
                    try:
                        os.remove(str(P["forced"]))
                    except OSError as e:
                        notices.append(t("退出标记删除失败：%s", "Failed to remove exit marker: %s") % e)
                return StartupResult("ready", library=lib, notices=notices)
            finally:
                lock.release()

        # ---------------- T3：原始保护备份（protect） ----------------
        try:
            try:
                S.make_startup_safety_backup(P["db"], P["backups"], kind="protect")
            except S.BackupError:
                # 重试 1 次
                S.make_startup_safety_backup(P["db"], P["backups"], kind="protect")
        except S.BackupError as e:
            # 流程 C：C-0 只读分类
            cls, detail = _classify_db_readonly(P["db"])
            if cls == "ok":
                act = ui.blocked_action({
                    "kind": "c_a", "message": t("数据库备份失败（原库健康）：%s", "Database backup failed (original database is healthy): %s") % e})
                if act == "retry":
                    continue
                return StartupResult("blocked", reason="c_a_backup_failed",
                                     message=str(e))
            if cls == "unknown":
                act = ui.blocked_action({
                    "kind": "c_c",
                    "message": t("无法判定数据库状态（%s），保留原件，不恢复", "Cannot determine database state (%s); keeping original files and not restoring") % detail})
                if act == "retry":
                    continue
                return StartupResult("blocked", reason="c_c_unknown",
                                     message=detail)
            # C-B
            r = _cb_flow(root, ui, lock_wait=lock_wait)
            if r == "completed":
                recovery_done_this_run = True
                continue
            if r in ("rolled_back", "ok"):
                continue
            act = ui.blocked_action({"kind": "c_b_blocked",
                                     "message": t("数据库损坏恢复未完成", "Database corruption recovery did not complete")})
            if act == "retry":
                continue
            return StartupResult("blocked", reason="c_b_blocked")

        # ---------------- T4：只读 quick_check ----------------
        cls, detail = _classify_db_readonly(P["db"])
        if cls == "corrupt":
            r = _cb_flow(root, ui, lock_wait=lock_wait)
            if r == "completed":
                recovery_done_this_run = True
                continue
            if r in ("rolled_back", "ok"):
                continue
            act = ui.blocked_action({"kind": "c_b_blocked",
                                     "message": t("数据库损坏恢复未完成", "Database corruption recovery did not complete")})
            if act == "retry":
                continue
            return StartupResult("blocked", reason="c_b_blocked")
        if cls == "unknown":
            act = ui.blocked_action({
                "kind": "c_c",
                "message": t("无法判定数据库状态（%s），保留原件，不重新检查", "Cannot determine database state (%s); keeping original files and not rechecking") % detail})
            if act == "retry":
                continue
            return StartupResult("blocked", reason="c_c_unknown", message=detail)
        # ok → 继续

        # ---------------- T5：取 .birdtrace.lock ----------------
        lock = S.LibraryLock(root, wait=lock_wait)
        if not lock.acquire():
            act = ui.blocked_action({
                "kind": "lock_busy",
                "message": t("另一个鸟迹窗口正在使用此图库 / 上次退出未收尾，正在等待图库锁", "Another BirdTrace window is using this library / previous exit was not cleaned up; waiting for library lock")})
            if act == "retry":
                continue
            return StartupResult("blocked", reason="lock_busy")
        try:
            # T5：取锁成功后第一件事是锁内重读 M 并重扫残留
            if P["marker"].exists():
                continue          # finally 释放锁；回到 T0 由 recover_on_startup 走状态机
            res2 = S.scan_startup_residues(root)
            if res2.get("blocking_reason"):
                act = ui.blocked_action({
                    "kind": "residue", "reason": res2["blocking_reason"],
                    "message": res2["blocking_reason"],
                    "files": res2.get("blocking_files") or []})
                if act == "retry":
                    continue
                return StartupResult("blocked", reason=res2["blocking_reason"])
            notices.extend(res2.get("notices") or [])

            # ---------------- A7：持久 attention / .corrupt-* 日志持续门禁 ----------------
            astate = attention_state(root)
            if astate["status"] != "clean":
                if astate["status"] == "unknown":
                    arsn = "attention_state_unknown"
                    amsg = t(
                        "无法确认人工处理记录/损坏日志状态（不会视为正常，已保留原始证据）：%s",
                        "Cannot confirm manual-attention/corrupt-journal state "
                        "(not treated as clean; original evidence preserved): %s") \
                        % "; ".join(astate.get("errors") or [])
                    actx = {"kind": arsn, "message": amsg,
                            "detail": "; ".join(astate.get("errors") or [])}
                else:
                    arsn = "attention_pending"
                    bits = []
                    if astate.get("attention_items"):
                        bits.append("needs_attention=%d"
                                    % len(astate["attention_items"]))
                    if astate.get("corrupt_files"):
                        bits.append("corrupt_journals=%s" % ", ".join(
                            c.get("name") or Path(c["path"]).name
                            for c in astate["corrupt_files"]))
                    amsg = t(
                        "上次恢复仍有未解决的人工处理记录或损坏日志，已阻断启动；"
                        "请先完成处理并记录审计结果后重试：%s",
                        "Unresolved manual-attention item(s) or corrupt "
                        "journal(s) remain from the previous recovery; "
                        "startup is blocked. Resolve them and record an audit "
                        "result, then retry: %s") % "; ".join(bits)
                    actx = {"kind": arsn, "message": amsg,
                            "detail": "; ".join(bits),
                            "attention_items": astate.get("attention_items"),
                            "corrupt_files": astate.get("corrupt_files")}
                act = ui.blocked_action(actx)
                if act == "retry":
                    continue
                return StartupResult("blocked", reason=arsn, message=amsg)

            # ---------------- T6–T9：recovery-mode 对账（强制退出或发现未终态日志/dirty） ----------------
            # F2/F3 无强制退出标记时也检查残留 ops_journal 与持久 dirty：
            # 否则进程崩溃后的未完成文件操作/待写 sidecar 会被正常路径直接越过。
            from .db_reconcile import reconcile_ops_journal
            from .sidecar_state import read_sidecar_dirty_state, preserve_dirty_state_evidence
            j_state = _ops_journal_state(root)
            if P["db"].exists():
                d_state = read_sidecar_dirty_state(root)
            else:
                d_state = {"status": "clean", "dirs": [], "error": "",
                           "raw": None, "evidence": ""}
            unknown_msgs = []
            if j_state["status"] == "unknown":
                unknown_msgs.append("ops_journal: " + (j_state.get("error") or "unknown"))
            if d_state["status"] == "unknown":
                ev = d_state.get("evidence") or preserve_dirty_state_evidence(
                    root, d_state.get("raw"), d_state.get("error") or "unknown")
                unknown_msgs.append(
                    "sidecar dirty: %s%s" % (
                        d_state.get("error") or "unknown",
                        " (evidence: %s)" % ev if ev else ""))
            if unknown_msgs:
                msg = t("无法确认恢复状态（不会自动视为正常，已保留原始状态与诊断证据）：%s",
                        "Cannot confirm recovery state (not treated as clean; original state and diagnostic evidence preserved): %s") \
                    % "; ".join(unknown_msgs)
                ctx = {"kind": "recovery_state_unknown",
                       "message": msg, "detail": "; ".join(unknown_msgs)}
                act = ui.blocked_action(ctx)
                if act == "retry":
                    continue
                return StartupResult("blocked", reason="recovery_state_unknown",
                                     message=msg)
            pending_journal = j_state["status"] == "pending"
            dirty_dirs = list(d_state["dirs"])
            need_reconcile = bool(had_forced_exit or pending_journal or dirty_dirs)
            recovery_ok = True
            if need_reconcile:
                rinfo = reconcile_ops_journal(root, ui=ui, notices=notices)
                # P0: 必须显式检查「完全收敛」——converged + ok + 无 needs_user，
                # 不能只看 ok 字段；未收敛 → 不做 T10 备份 / T11 Library / 迁移
                needs = rinfo.get("needs_user") or []
                recovery_ok = (rinfo.get("converged") is True
                               and rinfo.get("ok") is True
                               and not needs)
                if not recovery_ok:
                    ui.notify("[recovery_not_converged] %s"
                              % (rinfo.get("message") or "unfinished or needs-attention items"))
            # T9 → T10' 受限状态：恢复未收敛 → 不做 T10、不迁移，保留 protect 与标记
            if need_reconcile and not recovery_ok:
                act = ui.blocked_action({
                    "kind": "t10_restricted",
                    "message": t("恢复未收敛（T7/T8/T9 失败），保留保护备份，不迁移", "Recovery did not converge (T7/T8/T9 failed); keeping protection backup and not migrating")})
                if act == "retry":
                    continue
                return StartupResult("blocked", reason="recovery_not_converged")
            # ---------------- T10：正常安全备份（normal） ----------------
            try:
                S.make_startup_safety_backup(P["db"], P["backups"], kind="normal")
            except S.BackupError as e:
                act = ui.blocked_action({
                    "kind": "t10_failed",
                    "message": t("正常安全备份失败：%s", "Normal safety backup failed: %s") % e})
                if act == "retry":
                    continue
                return StartupResult("blocked", reason="t10_failed", message=str(e))

            # ---------------- T11：构造 Library（首次 DDL） ----------------
            lib = _build_library(root, library_factory)
            rg = _handle_library_recovery_block(lib, ui, notices)
            if rg:
                rg_act, rg_msg = rg
                try:
                    lib.close()
                except Exception:
                    pass
                if rg_act == "retry":
                    continue
                return StartupResult("blocked", reason="recovery_incomplete",
                                     message=rg_msg)

            # ---------------- A2/A3/A4：消费恢复 Sidecar 移交点 + 残留导入待办 ----------------
            sidecar_handoff_dirs = 0
            try:
                from .db_reconcile import consume_sidecar_handoff
                hres = consume_sidecar_handoff(lib, notices=notices)
                sidecar_handoff_dirs = int(hres.get("dirs") or 0)
            except Exception as e:
                notices.append(t("Sidecar 同步移交点处理失败（已保留待下次启动）：%s",
                                 "Failed to process Sidecar sync handoff "
                                 "(kept for next start): %s") % e)
            try:
                from .sidecar import process_pending_imports
                process_pending_imports(lib, notices=notices)
            except Exception as e:
                notices.append(t("导入 Sidecar 待办处理失败（已保留待下次启动）：%s",
                                 "Failed to process pending import Sidecar items "
                                 "(kept for next start): %s") % e)

            # ---------------- T12：Sidecar dirty flush（迁移后） ----------------
            if need_reconcile or sidecar_handoff_dirs:
                try:
                    from .db_reconcile import flush_sidecar_dirty
                    flush_sidecar_dirty(lib, notices=notices)
                except Exception as e:
                    notices.append(t("Sidecar dirty flush 失败：%s", "Sidecar dirty flush failed: %s") % e)

            # ---------------- T13：foreign_key_check 只报告 ----------------
            fk_now = _fk_startup_report(lib, notices)
            if recovery_done_this_run:
                try:
                    from .db_reconcile import compare_post_migration_fk
                    compare_post_migration_fk(lib, notices)
                except Exception:
                    pass

            # ---------------- T14：恢复完成才删 .forced_exit.marker ----------------
            if had_forced_exit and recovery_ok:
                try:
                    os.remove(str(P["forced"]))
                except OSError as e:
                    notices.append(t("退出标记删除失败（下次重试）：%s", "Failed to remove exit marker (will retry next start): %s") % e)

            # 成功启动后：protect 备份保留 ≤3 份（受限状态不清理）
            try:
                S.prune_protect_backups(P["backups"], keep=3)
            except OSError:
                pass
            for n in notices:
                try:
                    ui.notify(n)
                except Exception:
                    pass
            return StartupResult("ready", library=lib, notices=notices)
        finally:
            lock.release()
    return StartupResult("blocked", reason="startup_loop_limit")
