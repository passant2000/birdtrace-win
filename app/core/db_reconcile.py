# -*- coding: utf-8 -*-
"""B1 recovery-mode 受限数据库访问 + ops_journal 文件对账（V12 §3.2.2 / §3.2.3-M / §3.8.2）。

- RecoveryDB：只读最小列集；写只允许「带旧值条件的 UPDATE」与「仅 photos
  补登记的受限 INSERT」（不写 id、不 INSERT OR REPLACE、不 DELETE、不 SCHEMA）。
- reconcile_ops_journal：T6–T9（强制退出后、T11 普通迁移之前、锁内）按
  §3.2.3-M 读写矩阵逐 entry 三方对账。
- read_sidecar_dirty / flush_sidecar_dirty：T8 只保留 dirty；T12 迁移后 flush。
- compare_post_migration_fk：T13 迁移后外键结果与本次恢复报告 fk_after 复比。
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import uuid
from pathlib import Path

from . import db_safety as S
from ..i18n import t

MIN_COLS = ("id", "path", "file_hash", "size", "mtime", "width", "height",
            "batch_id", "raw_path", "missing")
_SQL_UPDATE_PATH = "UPDATE photos SET path=?, missing=? WHERE id=? AND path=?"
_SQL_UPDATE_RAW = "UPDATE photos SET raw_path=? WHERE id=? AND raw_path=?"


class RestrictedLayerUnavailable(Exception):
    """旧库缺最小列集/表 → 不执行 reconcile，停留受限状态（§3.8.2）。"""


class RecoveryDB:
    """recovery-mode 受限数据访问层（§3.8.2 最小权限清单：R / U / I）。"""

    def __init__(self, db_path):
        self.db_path = str(db_path)
        p = self.db_path.replace("\\", "/")
        self.ro = sqlite3.connect("file:%s?mode=ro" % p, uri=True, timeout=30.0)
        self.ro.row_factory = sqlite3.Row
        self.rw = None
        self._check_schema()

    def _check_schema(self):
        pcols = {r["name"] for r in self.ro.execute("PRAGMA table_info(photos)")}
        miss = [c for c in MIN_COLS if c not in pcols]
        if miss:
            raise RestrictedLayerUnavailable(
                "photos missing minimal columns: %s" % ",".join(miss))
        tables = {r[0] for r in self.ro.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        for t in ("batches", "settings"):
            if t not in tables:
                raise RestrictedLayerUnavailable("missing table: %s" % t)

    def _writer(self):
        if self.rw is None:
            self.rw = sqlite3.connect(self.db_path, timeout=30.0)
            self.rw.execute("PRAGMA foreign_keys=ON")
            self.rw.execute("PRAGMA busy_timeout=30000")
            self.rw.row_factory = sqlite3.Row
        return self.rw

    def close(self):
        for c in (self.ro, self.rw):
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass
        self.ro = None
        self.rw = None

    # ---------------- reads (minimal columns) ----------------
    def photo_by_path(self, path):
        r = self.ro.execute(
            "SELECT id,path,file_hash,size,mtime,width,height,batch_id,raw_path,missing "
            "FROM photos WHERE path=?", (path,)).fetchone()
        return dict(r) if r else None

    def photo_by_id(self, pid):
        r = self.ro.execute(
            "SELECT id,path,file_hash,size,mtime,width,height,batch_id,raw_path,missing "
            "FROM photos WHERE id=?", (pid,)).fetchone()
        return dict(r) if r else None

    def photo_by_hash(self, h):
        r = self.ro.execute(
            "SELECT id,path,file_hash,size,mtime,width,height,batch_id,raw_path,missing "
            "FROM photos WHERE file_hash=?", (h,)).fetchone()
        return dict(r) if r else None

    def batch_exists(self, batch_id):
        if batch_id is None:
            return False
        r = self.ro.execute("SELECT 1 FROM batches WHERE id=?", (batch_id,)).fetchone()
        return r is not None

    def get_setting(self, key):
        r = self.ro.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r["value"] if r else None

    # ---------------- restricted writes ----------------
    def update_path(self, pid, old_path, new_path, missing=0):
        """U：带旧值条件（WHERE id=? AND path=<old>）。返回是否更新到 1 行。"""
        w = self._writer()
        cur = w.execute(
            _SQL_UPDATE_PATH, (new_path, int(missing), int(pid), old_path))
        w.commit()
        return cur.rowcount

    def _update_paths_batch(self, updates):
        """U（批量、单事务）：[(pid, old_path, new_path)] 带旧值条件。

        换名/环（A↔B）时 photos.path UNIQUE 不能逐条直改：先在事务内改到
        唯一临时 path，再落定最终 path；任一步失败整体回滚。返回 bool。
        """
        if not updates:
            return True
        w = self._writer()
        token = uuid.uuid4().hex[:12]
        temps = []
        try:
            for pid, old_path, new_path in updates:
                tmp = str(old_path) + ".__bt_recovery_" + token
                cur = w.execute(
                    _SQL_UPDATE_PATH, (tmp, 0, int(pid), old_path))
                if cur.rowcount != 1:
                    w.rollback()
                    return False
                temps.append((int(pid), tmp, new_path))
            for pid, tmp, new_path in temps:
                cur = w.execute(
                    _SQL_UPDATE_PATH, (new_path, 0, pid, tmp))
                if cur.rowcount != 1:
                    w.rollback()
                    return False
            w.commit()
            return True
        except Exception:
            try:
                w.rollback()
            except Exception:
                pass
            return False

    def update_missing(self, pid, path):
        w = self._writer()
        cur = w.execute("UPDATE photos SET missing=1 WHERE id=? AND path=?",
                        (int(pid), path))
        w.commit()
        return cur.rowcount

    def update_raw_path(self, pid, old_raw, new_raw):
        w = self._writer()
        cur = w.execute(_SQL_UPDATE_RAW, (new_raw, int(pid), old_raw))
        w.commit()
        return cur.rowcount

    def insert_photo(self, path, file_hash, size, mtime, width, height, batch_id):
        """I（受限 INSERT）：仅 photos，最小列，不写 id，不 INSERT OR REPLACE。

        条件（§3.2.3-M 十二条）：batch 存在、path 不存在、只写最小列。
        返回 (ok, new_id|None, reason)。
        """
        if not self.batch_exists(batch_id):
            return False, None, "batch_missing"
        if self.photo_by_path(path) is not None:
            return False, None, "path_exists"
        w = self._writer()
        try:
            cur = w.execute(
                "INSERT INTO photos(path,file_hash,size,mtime,width,height,batch_id) "
                "VALUES(?,?,?,?,?,?,?)",
                (path, file_hash, int(size or 0), float(mtime or 0.0),
                 int(width or 0), int(height or 0), int(batch_id)))
            w.commit()
            return True, int(cur.lastrowid), ""
        except sqlite3.IntegrityError as e:
            try:
                w.rollback()
            except Exception:
                pass
            return False, None, "integrity_error: %s" % e

# ================================================================ helpers
from . import ops_journal as J


def _exists(p):
    return bool(p) and os.path.exists(str(p))


def _sha(p):
    try:
        return S.sha256_file(p)
    except OSError:
        return None


def _ehash(e):
    h, _err = J.entry_hash(e)
    return h


def _dbhash(e):
    """DB photos.file_hash 期望值（db_file_hash 优先，缺省回退 expected_hash）。"""
    return J.entry_db_hash(e)


def _norm_path(p):
    return J.norm_path(p)


def _is_int(v):
    return J.is_int(v)


def _is_num(v):
    return J.is_num(v)


def _nonempty_str(v):
    return J.nonempty_str(v)


_ENTRY_STATES = J.ENTRY_STATES
_IDENTITY_FIELDS = J.IDENTITY_FIELDS
_SKIP_STATES = ("done", "aborted", "rolled_back", "needs_user")


def _valid_hash(h):
    return J.valid_hash(h)


def _hash_eq(a, b):
    return J.hash_eq(a, b)


def _identity_rec_ok(ident):
    return J.identity_rec_ok(ident)


def _file_owned(path, entry, identity_keys, expected_hash):
    return J.file_owned(path, entry, identity_keys, expected_hash)


def _append_attention(root, item, result=None):
    """写 _needs_attention.json（列表；保留既有条目；原子写入）。

    P1-05: 原文件损坏/不可读时绝不覆盖，另存诊断副本并明确报错；写失败
    必须报告：有 result 时记录 errors 并标记未收敛，否则抛出异常。
    """
    p = Path(root) / "_needs_attention.json"
    try:
        from .diagnostic_store import append_json_list
        append_json_list(root, p, item, source_name="_needs_attention.json")
        return True
    except Exception as exc:
        msg = "attention record write failed: %s" % exc
        if result is not None:
            result.setdefault("errors", []).append(msg)
            _unconverged(result, msg)
            return False
        raise


# ================================================================ reconcile
def _reconcile_entry(rdb, kind, e, root, needs, entries=None):
    """按统一契约（ops_journal v2）对一条 entry 做三方对账。

    返回 ('done'|'pending'|'nu', detail)。任何删除/改名/落定前必须通过
    `_file_owned()`（hash + 日志记录的真实文件身份）；无法证明 → nu（needs_user）。
    """
    state = e.get("state") or "planned"
    h = _ehash(e)
    if isinstance(h, str):
        h = h.lower()

    # ---------------- import_move / import_copy ----------------
    if kind in ("import_move", "import_copy"):
        src = e.get("src")
        tmp = e.get("tmp")
        dst = e.get("dst") if e.get("dst") is not None else e.get("path")
        w = e.get("width")
        ht = e.get("height")
        sz = e.get("size")
        mt = e.get("mtime")
        bid = e.get("batch_id")
        dst_exists = _exists(dst)
        src_exists = _exists(src)
        tmp_exists = _exists(tmp) if tmp is not None else False
        dbh = _dbhash(e)
        if dst_exists:
            dh = _sha(dst)
            if dh is None or not _hash_eq(dh, h):
                return "nu", "dst hash != record (target is someone else's file)"
            d_owned, d_why = _file_owned(
                dst, e,
                ("final_identity", "dst_identity", "tmp_identity", "src_identity"), h)
            if not d_owned:
                return "nu", "dst not verifiably ours: %s" % d_why
            row_path = rdb.photo_by_path(dst)
            if row_path is not None:
                if not _hash_eq(row_path.get("file_hash"), dbh):
                    return "nu", "db row at dst has different hash"
                if kind == "import_move" and src_exists:
                    sh = _sha(src)
                    if sh is not None and _hash_eq(sh, h):
                        ok, why = _safe_remove_src(src, dst, e, h)
                        if not ok:
                            if why.startswith("ownership"):
                                return "nu", why
                            return "pending", why
                return "done", "db already registered"
            # DB 无记录 → 受限 INSERT 补登记；import_move 补删 src 前核验源对象
            if kind == "import_move" and src_exists:
                sh = _sha(src)
                if sh is not None and _hash_eq(sh, h):
                    si = e.get("src_identity")
                    if si is None or not _identity_rec_ok(si) \
                            or not S.identity_matches(src, si):
                        return "nu", ("src exists with matching hash but src identity unproven "
                                      "(do not delete src)")
                    tmp_id = e.get("tmp_identity")
                    if tmp_id is not None:
                        # 跨盘复制：dst 必须是 tmp 落定后的同一文件对象
                        if not (S.identity_matches(dst, tmp_id) or
                                (e.get("final_identity") is not None and
                                 S.identity_matches(dst, e.get("final_identity")))):
                            return "nu", "dst identity != tmp_identity/final_identity"
                    else:
                        # 同卷直接 rename / os.link 中间态：dst 必须就是 src 原对象
                        if not S.identity_matches(dst, si):
                            return "nu", ("dst identity != src_identity "
                                          "(path occupied by other file)")
                        try:
                            same = os.path.samefile(str(src), str(dst))
                        except OSError:
                            same = False
                        if not same:
                            return "nu", "src and dst both exist with different identities"
            if bid is None or not rdb.batch_exists(bid):
                return "nu", "batch missing for restricted INSERT"
            ok, new_id, reason = rdb.insert_photo(
                dst, dbh, sz if sz is not None else os.path.getsize(str(dst)),
                mt if mt is not None else os.path.getmtime(str(dst)),
                w, ht, bid)
            if not ok:
                return "nu", "restricted INSERT failed: %s" % reason
            e["actual_photo_id"] = new_id
            if kind == "import_move" and src_exists:
                sh = _sha(src)
                if sh is not None and _hash_eq(sh, h):
                    ok2, why = _safe_remove_src(src, dst, e, h)
                    if not ok2:
                        if why.startswith("ownership"):
                            return "nu", why
                        return "pending", why
            return "done", "inserted photo id=%s" % new_id
        # dst 不存在
        if tmp_exists:
            owned, why = _file_owned(tmp, e, ("tmp_identity",), h)
            if not owned:
                return "nu", "tmp not verifiably ours: %s" % why
            if not src_exists:
                return "nu", "tmp exists but src missing (cannot verify source object)"
            sh = _sha(src)
            if sh is None or not _hash_eq(sh, h):
                return "nu", "src hash != record; refusing tmp landing"
            si = e.get("src_identity")
            if si is None:
                return "nu", "src identity not recorded; refusing tmp landing"
            if not _identity_rec_ok(si) or not S.identity_matches(src, si):
                return "nu", "src identity mismatch; refusing tmp landing"
            if _exists(dst):
                return "nu", "dst exists (collision)"
            try:
                os.rename(str(tmp), str(dst))
            except FileExistsError:
                return "nu", "dst appeared while landing tmp"
            except OSError as ex:
                return "nu", "tmp->dst rename failed: %s" % ex
            S.restore_created_time(dst, (e.get("tmp_identity") or {}).get("created_ns"))
            actual = S.current_identity(dst)
            if not _identity_rec_ok(actual) \
                    or not S.identity_equal(actual, e.get("tmp_identity")):
                return "nu", "dst identity after rename != recorded tmp_identity"
            dh2 = _sha(dst)
            if dh2 is None or not _hash_eq(dh2, h):
                return "nu", "dst hash after rename mismatch"
            e["final_identity"] = actual
            e["state"] = "dst_ready"
            return "pending", "tmp->dst landed, db update next"
        if state in ("tmp_created", "tmp_ready", "dst_ready", "src_deleted", "db_done"):
            return "nu", "tmp/dst missing in state %s" % state
        if not tmp_exists and not dst_exists and src_exists:
            # planned/verified 且未创建任何临时/目标文件 → 文件未动，关闭操作
            return "done", "nothing happened; op closed"
        return "nu", "unknown state (dst=%s src=%s tmp=%s state=%s)" % (
            dst_exists, src_exists, tmp_exists, state)

    # ---------------- rename_batch ----------------
    if kind == "rename_batch":
        src = e.get("src")
        tmp = e.get("tmp")
        dst = e.get("dst") if e.get("dst") is not None else e.get("path")
        pid = e.get("photo_id")
        dbh = _dbhash(e)
        src_exists = _exists(src)
        tmp_exists = _exists(tmp) if tmp is not None else False
        dst_exists = _exists(dst)
        if dst_exists:
            dh = _sha(dst)
            if dh is None or not _hash_eq(dh, h):
                return "nu", "dst hash != record"
            if src_exists:
                # src 与 dst 同时存在：若 src 路径是同批另一条 entry 已验证的
                # dst（A↔B 换名/链式改名），不是本条的冲突；否则交人工不删不猜
                if not _src_is_batch_dst(src, e, entries):
                    return "nu", "src and dst both exist (conflict; do not decide which to keep)"
            d_owned, d_why = _file_owned(
                dst, e,
                ("final_identity", "dst_identity", "tmp_identity", "src_identity"), h)
            if not d_owned:
                return "nu", "rename destination not verifiably ours: %s" % d_why
            if pid is None:
                # 同名成对附属文件（配对 RAW 等）不占 photos 行：dst 身份/hash
                # 校验通过后还必须确认 DB 没有相关脏行（src/dst 任一命中 →
                # needs_user，不静默 done）；只有两者都无行才允许同步 raw_path
                # 并 done。
                why = _paired_rename_db_check(rdb, e, src, dst, apply_raw=True)
                if why:
                    return "nu", why
                return "done", "renamed paired file verified (no DB row)"
            row = rdb.photo_by_id(pid)
            if row is None:
                return "nu", "photo_id missing in DB"
            if row.get("path") == dst:
                return "done", "db already at dst"
            if row.get("path") == src:
                if not _hash_eq(row.get("file_hash"), dbh):
                    return "nu", "db hash != record at src"
                dst_row = rdb.photo_by_path(dst)
                if dst_row is not None and dst_row.get("id") != pid:
                    updates = _plan_rename_cycle(rdb, e, pid, src, dst, dbh,
                                                 entries)
                    if not updates:
                        return "nu", ("update path old-value condition failed "
                                      "(destination path occupied)")
                    if not rdb._update_paths_batch(updates):
                        return "nu", "batch path update old-value condition failed"
                    return "done", "db paths updated (batch/cycle)"
                n = rdb.update_path(pid, src, dst, missing=0)
                if n != 1:
                    return "nu", "update path old-value condition failed"
                # RAW-001：raw_path 若仍为旧 src 路径 → 同步
                if row.get("raw_path") == src:
                    rdb.update_raw_path(pid, src, dst)
                return "done", "db path updated"
            return "nu", "db path is neither src nor dst"
        # dst 不存在
        if tmp_exists:
            if src_exists:
                if not _src_is_batch_dst(src, e, entries):
                    return "nu", "src and tmp both exist (conflict; do not guess)"
            if pid is None:
                why = _paired_rename_db_check(rdb, e, src, dst, apply_raw=False)
                if why:
                    return "nu", why
            # 两阶段改名：tmp 身份应有 tmp_identity；若崩溃发生在 src→tmp
            # 改名后、tmp_identity 持久化前且日志留有 src_identity：只在
            # 当前 tmp 真实身份 == src_identity（新路径仍指向预期对象）时接受
            owned, why = _file_owned(tmp, e, ("tmp_identity", "src_identity"), h)
            if not owned:
                return "nu", "rename tmp refused: %s" % why
            pident = e.get("tmp_identity") or e.get("src_identity")
            if _exists(dst):
                return "nu", "dst exists (collision)"
            try:
                os.rename(str(tmp), str(dst))
            except FileExistsError:
                return "nu", "dst appeared while landing tmp"
            except OSError as ex:
                return "nu", "tmp->dst rename failed: %s" % ex
            S.restore_created_time(dst, (pident or {}).get("created_ns"))
            actual = S.current_identity(dst)
            if not _identity_rec_ok(actual) or not S.identity_equal(actual, pident):
                return "nu", "dst identity after rename != recorded tmp/src identity"
            th = _sha(dst)
            if th is None or not _hash_eq(th, h):
                return "nu", "dst hash after rename mismatch"
            e["final_identity"] = actual
            e["state"] = "dst_renamed"
            return "pending", "tmp->dst landed, db update next"
        if src_exists:
            if pid is None:
                why = _paired_rename_db_check(rdb, e, src, dst, apply_raw=False)
                if why:
                    return "nu", why
            owned, why = _file_owned(src, e, ("src_identity",), h)
            if not owned:
                return "nu", "rename src refused: %s" % why
            if _exists(dst):
                return "nu", "dst exists (collision)"
            try:
                os.rename(str(src), str(dst))
            except FileExistsError:
                return "nu", "dst exists (collision)"
            except OSError as ex:
                return "nu", "rename failed: %s" % ex
            S.restore_created_time(dst, (e.get("src_identity") or {}).get("created_ns"))
            actual = S.current_identity(dst)
            if not _identity_rec_ok(actual) \
                    or not S.identity_equal(actual, e.get("src_identity")):
                return "nu", "dst identity after rename != recorded src_identity"
            sh = _sha(dst)
            if sh is None or not _hash_eq(sh, h):
                return "nu", "dst hash after rename mismatch"
            e["final_identity"] = actual
            e["state"] = "dst_renamed"
            return "pending", "renamed src->dst, db update next"
        return "nu", "rename_batch unknown state"

    # ---------------- copy_export ----------------
    if kind == "copy_export":
        part = e.get("part") if e.get("part") is not None else e.get("tmp")
        final = e.get("dst") if e.get("dst") is not None else e.get("final")
        final_exists = _exists(final)
        part_exists = _exists(part)
        if final_exists:
            # final 必须证明是本操作文件对象（final_identity / dst_identity /
            # part_identity：part→final rename 保留同一文件对象），且 hash 匹配
            f_ok, f_why = _file_owned(
                final, e, ("final_identity", "dst_identity", "part_identity"), h)
            if not f_ok:
                return "nu", "copy_export final unverifiable: %s" % f_why
            if part_exists:
                # final 已存在时，part 也必须同时满足 hash + 身份；外部 part 不删
                p_ok, p_why = _file_owned(
                    part, e, ("part_identity", "tmp_identity"), h)
                if not p_ok:
                    return "nu", ("copy_export part beside final unverifiable: %s"
                                  % p_why)
                try:
                    os.remove(str(part))
                except OSError as ex:
                    return "nu", "copy_export part cleanup failed: %s" % ex
            return "done", "export already landed (verified)"
        if part_exists:
            p_ok, p_why = _file_owned(
                part, e, ("part_identity", "tmp_identity"), h)
            if not p_ok:
                return "nu", "copy_export part unverifiable: %s" % p_why
            if _exists(final):
                return "nu", "final exists (collision)"
            try:
                os.rename(str(part), str(final))
            except FileExistsError:
                return "nu", "final appeared while landing part"
            except OSError as ex:
                return "nu", "part->final rename failed: %s" % ex
            pident = e.get("part_identity") or e.get("tmp_identity")
            S.restore_created_time(final, (pident or {}).get("created_ns"))
            actual = S.current_identity(final)
            if not _identity_rec_ok(actual) or not S.identity_equal(actual, pident):
                return "nu", "final identity after rename != part_identity"
            fh = _sha(final)
            if fh is None or not _hash_eq(fh, h):
                return "nu", "final hash after rename mismatch"
            e["final_identity"] = actual
            return "done", "part landed to final"
        return "done", "nothing to do (export rolled back)"

    # ---------------- relink ----------------
    if kind == "relink":
        pid = e.get("photo_id")
        old = e.get("old_path")
        new = e.get("new_path")
        row = rdb.photo_by_id(pid) if pid is not None else None
        if row is None:
            return "nu", "photo_id missing in DB"
        if not _exists(new):
            if row.get("path") == new:
                return "done", "db already at new path"
            return "done", "new_path missing -> rollback (aborted)"
        nh = _sha(new)
        if nh is None or not _hash_eq(nh, h):
            return "nu", "new_path hash differs (by-name relink not allowed in recovery-mode)"
        if row.get("path") == new:
            return "done", "db already at new path"
        if row.get("path") == old:
            if not _hash_eq(row.get("file_hash"), _dbhash(e)):
                return "nu", "db hash != record"
            n = rdb.update_path(pid, old, new, missing=0)
            if n != 1:
                return "nu", "update path old-value condition failed"
            return "done", "relink db path updated"
        return "nu", "db path is neither old nor new"

    return "nu", "unknown op kind: %r" % kind


def _src_is_batch_dst(path, e, entries):
    """rename_batch 换名/链式改名：src 路径可能是同批另一条 entry 的目标路径。

    仅当存在同批 entry 以该路径为 dst 且该文件 hash+身份证明属于该 entry
    时返回 True（不是本条的冲突同名文件）；否则 False（交给冲突 needs_user）。
    """
    if not entries or not path:
        return False
    pnorm = _norm_path(path)
    cur_idx = e.get("idx")
    for x in entries:
        if x is e or (cur_idx is not None and x.get("idx") == cur_idx):
            continue
        d = x.get("dst") if x.get("dst") is not None else x.get("path")
        if not d or _norm_path(d) != pnorm:
            continue
        h2, _herr = J.entry_hash(x)
        if not h2 or not _exists(d):
            continue
        owned, _why = _file_owned(
            d, x,
            ("final_identity", "dst_identity", "tmp_identity", "src_identity"),
            h2)
        if owned:
            return True
    return False


def _plan_rename_cycle(rdb, e, pid, src, dst, dbh, entries):
    """为 rename_batch 路径更新规划批次（含 A↔B 等环/链）更新列表。

    dst 路径被另一 photos 行占用时，若该行在同一个 rename_batch 日志里且
    其 dst 文件已校验就绪，可连同后续链/环一起在单事务内更新（先临时 path
    再落定）；任何一环无法证明（不在日志/哈希不符/目标文件未就绪）返回
    None → needs_user。返回 [(pid, old_path, new_path)] 或 None。
    """
    if not entries:
        return None
    updates = [(int(pid), src, dst)]
    seen = {int(pid)}
    cur_dst = dst
    while True:
        other = rdb.photo_by_path(cur_dst)
        if other is None:
            return updates
        oid = int(other["id"])
        if oid in seen:
            if oid == int(pid):
                return updates if len(updates) > 1 else None
            return None
        e2 = None
        for x in entries:
            if x.get("photo_id") == oid:
                e2 = x
                break
        if e2 is None:
            return None
        h2, _herr = J.entry_hash(e2)
        dbh2 = J.entry_db_hash(e2)
        src2 = e2.get("src")
        dst2 = e2.get("dst") if e2.get("dst") is not None else e2.get("path")
        if not h2 or not src2 or not dst2:
            return None
        if _norm_path(src2) != _norm_path(other.get("path")):
            return None
        if not _hash_eq(other.get("file_hash"), dbh2):
            return None
        # 该环上另一条 entry 的最终内容必须已就绪或可验证地继续落定：
        # 已落定 dst / 已验证 tmp / 未改名的已验证 src（三者之一，hash+身份）
        ready = False
        if _exists(dst2):
            ready, _w = _file_owned(
                dst2, e2,
                ("final_identity", "dst_identity", "tmp_identity", "src_identity"),
                h2)
        tmp2 = e2.get("tmp")
        if not ready and tmp2 and _exists(tmp2):
            ready, _w = _file_owned(
                tmp2, e2, ("tmp_identity", "src_identity"), h2)
        if not ready and _exists(src2) and not (tmp2 and _exists(tmp2)):
            ready, _w = _file_owned(src2, e2, ("src_identity",), h2)
        if not ready:
            return None
        updates.append((oid, other["path"], dst2))
        seen.add(oid)
        cur_dst = dst2


def _paired_rename_db_check(rdb, e, src, dst, *, apply_raw):
    """rename_batch photo_id=null 成对附属文件的 DB 检查/raw_path 同步。

    返回 None 表示可继续/已完成；返回字符串表示 needs_user 原因。
    - photo_by_path(src) / photo_by_path(dst) 任一仍存在 → 不得静默 done；
    - main_photo_id 指向主照片行：仅当该行 raw_path 仍等于旧 src 路径时
      带旧值条件同步为 dst（历史无关 raw_path 原样保留，不删除）。
    """
    if rdb.photo_by_path(src) is not None             or rdb.photo_by_path(dst) is not None:
        return "paired file entry still has a photos row at src/dst"
    mid = e.get("main_photo_id")
    if mid is None:
        return None
    row = rdb.photo_by_id(mid)
    if row is None:
        return "main photo row missing for paired file entry"
    rp = row.get("raw_path")
    if not rp:
        return None
    if _norm_path(rp) == _norm_path(src):
        if apply_raw:
            n = rdb.update_raw_path(mid, rp, dst)
            if n != 1:
                return "raw_path update old-value condition failed"
    elif _norm_path(rp) == _norm_path(dst):
        pass
    # 其它（历史/无关）raw_path 不覆盖、不删除
    return None


def _safe_remove_src(src, dst, entry, h):
    """import_move 补删 src：仅在 hash 与 src_identity 都证明属于本次操作时才删。"""
    owned, why = _file_owned(src, entry, ("src_identity",), h)
    if not owned:
        return False, "ownership unproven: %s" % why
    try:
        os.remove(str(src))
        return True, ""
    except OSError as e:
        return False, "src delete failed: %s" % e


def _rename_dst_prepare(rdb, e, h, dst, rename_map=None):
    """rename_batch 目标已存在时的身份/DB 前置校验（不写 DB）。

    返回 (status, detail, upd)：status ∈ done|update|nu。
    保留 A 的 RAW-001 能力：photo_id=null 的成对附属文件校验主照片行并
    通过批次事务同步 raw_path；主照片行 raw_path 若在本次 rename_map 内
    也一并在批次事务中旧值条件同步（历史无关 raw_path 不覆盖）。
    """
    dh = _sha(dst)
    if dh is None or not _hash_eq(dh, h):
        return "nu", "dst hash != record", None
    if _exists(e.get("src")) and e.get("tmp") is None:
        return "nu", ("src and dst both exist (conflict; do not decide which "
                      "to keep)"), None
    d_owned, d_why = _file_owned(
        dst, e, ("final_identity", "dst_identity", "tmp_identity",
                 "src_identity"), h)
    if not d_owned:
        return "nu", "rename destination not verifiably ours: %s" % d_why, None
    src = e.get("src")
    pid = e.get("photo_id")
    if pid is None:
        why = _paired_rename_db_check(rdb, e, src, dst, apply_raw=False)
        if why:
            return "nu", why, None
        mid = e.get("main_photo_id")
        if mid is not None:
            row = rdb.photo_by_id(mid)
            if row is None:
                return "nu", "main photo row missing for paired file entry", None
            rp = row.get("raw_path")
            if rp and _norm_path(rp) == _norm_path(src) \
                    and _norm_path(rp) != _norm_path(dst):
                return "update", "raw_path pending batch update", {
                    "raw_only": int(mid), "old": rp, "new": dst}
        return "done", "renamed paired file verified (no DB row)", None
    row = rdb.photo_by_id(pid)
    if row is None:
        return "nu", "photo_id missing in DB", None
    if row.get("path") == dst:
        return "done", "db already at dst", None
    if row.get("path") == src:
        if not _hash_eq(row.get("file_hash"), _dbhash(e)):
            return "nu", "db hash != record at src", None
        upd = {"pid": int(pid), "src": src, "dst": dst, "raw_sync": None}
        rp = row.get("raw_path")
        if rp and rename_map:
            mapped = rename_map.get(_norm_path(rp))
            if mapped and _norm_path(mapped) != _norm_path(rp):
                upd["raw_sync"] = {"old": rp, "new": mapped}
        return "update", "db path pending batch update", upd
    return "nu", "db path is neither src nor dst", None


def _batch_update_paths(rdb, updates):
    """同事务批量更新 photos.path（支持 A↔B 换名：先临时名再目标名）。

    每次 UPDATE 都带旧值条件；任一失败整体 rollback，不留下半更新。
    raw_only 更新为成对 RAW 的 raw_path 同步；若同一事务内主照片行已由
    raw_sync 更新到新值，则按当前值确认后跳过重复更新。
    返回 (ok, error_message)。
    """
    if not updates:
        return True, ""
    w = rdb._writer()
    prepared = []
    try:
        for i, u in enumerate(updates):
            if "raw_only" in u:
                prepared.append((u, None))
                continue
            pid = int(u["pid"])
            src = u["src"]
            dst = u["dst"]
            tmp = "%s.__bt_rename_%s_%d" % (dst, uuid.uuid4().hex[:8], i)
            cur = w.execute(_SQL_UPDATE_PATH, (tmp, 0, pid, src))
            if cur.rowcount != 1:
                raise RuntimeError(
                    "update path old-value condition failed (id=%s)" % pid)
            prepared.append((u, tmp))
        for u, tmp in prepared:
            if "raw_only" in u:
                pid = int(u["raw_only"])
                old = u["old"]
                new = u["new"]
                cur = w.execute(_SQL_UPDATE_RAW, (new, pid, old))
                if cur.rowcount != 1:
                    r = w.execute(
                        "SELECT raw_path FROM photos WHERE id=?", (pid,)).fetchone()
                    if r and r["raw_path"] and _norm_path(
                            r["raw_path"]) == _norm_path(new):
                        continue
                    raise RuntimeError(
                        "update raw_path old-value condition failed (id=%s)"
                        % pid)
                continue
            pid = int(u["pid"])
            cur = w.execute(_SQL_UPDATE_PATH, (u["dst"], 0, pid, tmp))
            if cur.rowcount != 1:
                raise RuntimeError(
                    "update path final condition failed (id=%s)" % pid)
            rs = u.get("raw_sync")
            if rs:
                cur = w.execute(_SQL_UPDATE_RAW, (rs["new"], pid, rs["old"]))
                if cur.rowcount != 1:
                    r = w.execute(
                        "SELECT raw_path FROM photos WHERE id=?", (pid,)).fetchone()
                    if not (r and r["raw_path"] and _norm_path(
                            r["raw_path"]) == _norm_path(rs["new"])):
                        raise RuntimeError(
                            "update raw_path old-value condition failed (id=%s)"
                            % pid)
        w.commit()
        return True, ""
    except Exception as e:
        try:
            w.rollback()
        except Exception:
            pass
        return False, "reconcile exception: %s" % e


def _rename_reconcile_nu(out, root, op_id, jf_name, e, idx, detail):
    e["state"] = "needs_user"
    it = {"op": op_id, "idx": e.get("idx", idx), "reason": detail,
          "src": e.get("src"), "dst": e.get("dst"),
          "photo_id": e.get("photo_id")}
    out["needs_user"].append(it)
    _append_attention(root, it, out)
    _unconverged(
        out, t("entry 需人工处理（%s #%s）：%s",
               "Entry requires manual handling (%s #%s): %s")
        % (jf_name, e.get("idx", idx), detail))


def _reconcile_rename_phase1(entries, root, out, jf_name, op_id):
    """两阶段 rename_batch 恢复：先完成完整计划阶段一 src→tmp。

    在全部阶段一未解决条目完成前不进入阶段二。任何身份/路径无法证明 →
    needs_user、保留现场与 journal；不覆盖、不猜测。返回 (failed, progressed)。
    """
    failed = False
    progressed = False
    for idx, e in enumerate(entries):
        if e.get("state") in _SKIP_STATES:
            continue
        tmp = e.get("tmp")
        if not tmp:
            continue
        src = e.get("src")
        dst = e.get("dst") if e.get("dst") is not None else e.get("path")
        h = _ehash(e)
        if isinstance(h, str):
            h = h.lower()
        src_exists = _exists(src)
        tmp_exists = _exists(tmp)
        dst_exists = _exists(dst)
        if e.get("state") in ("dst_renamed", "done"):
            continue
        if dst_exists:
            owned, _why = _file_owned(
                dst, e, ("final_identity", "dst_identity",
                         "tmp_identity", "src_identity"), h)
            if owned:
                continue
        if tmp_exists:
            owned, why = _file_owned(
                tmp, e, ("tmp_identity", "src_identity"), h)
            if not owned:
                _rename_reconcile_nu(
                    out, root, op_id, jf_name, e, idx,
                    "phase1 tmp not verifiably ours: %s" % why)
                failed = True
                break
            if e.get("state") != "tmp_renamed":
                e["state"] = "tmp_renamed"
                progressed = True
            if not e.get("tmp_identity"):
                try:
                    actual = S.current_identity(tmp)
                    if _identity_rec_ok(actual):
                        e["tmp_identity"] = actual
                except Exception:
                    pass
            continue
        if src_exists:
            owned, why = _file_owned(src, e, ("src_identity",), h)
            if not owned:
                _rename_reconcile_nu(
                    out, root, op_id, jf_name, e, idx,
                    "phase1 src not verifiably ours: %s" % why)
                failed = True
                break
            try:
                os.rename(str(src), str(tmp))
            except FileExistsError:
                _rename_reconcile_nu(
                    out, root, op_id, jf_name, e, idx,
                    "tmp exists during phase1 recovery")
                failed = True
                break
            except OSError as ex:
                _rename_reconcile_nu(
                    out, root, op_id, jf_name, e, idx,
                    "phase1 src->tmp failed: %s" % ex)
                failed = True
                break
            si = e.get("src_identity")
            S.restore_created_time(tmp, (si or {}).get("created_ns"))
            actual = S.current_identity(tmp)
            if not _identity_rec_ok(actual) \
                    or not S.identity_equal(actual, si):
                _rename_reconcile_nu(
                    out, root, op_id, jf_name, e, idx,
                    "tmp identity after phase1 rename != src_identity")
                failed = True
                break
            th = _sha(tmp)
            if th is None or not _hash_eq(th, h):
                _rename_reconcile_nu(
                    out, root, op_id, jf_name, e, idx,
                    "tmp hash after phase1 rename mismatch")
                failed = True
                break
            e["tmp_identity"] = actual
            e["state"] = "tmp_renamed"
            out["processed"] += 1
            progressed = True
            continue
        if dst_exists:
            continue
        _rename_reconcile_nu(
            out, root, op_id, jf_name, e, idx,
            "rename_batch unknown state (src/tmp/dst missing)")
        failed = True
        break
    return failed, progressed


def _reconcile_renames(rdb, entries, root, out, jf_name, op_id):
    """rename_batch 专用：先完成全计划阶段一，再阶段二落定，最后 DB 批量更新。"""
    failed = False
    if any(e.get("tmp") for e in entries):
        failed, _p1 = _reconcile_rename_phase1(
            entries, root, out, jf_name, op_id)
        if failed:
            return True
    rename_map = {}
    for e in entries:
        if e.get("state") in ("aborted", "rolled_back", "needs_user"):
            continue
        src = e.get("src")
        dst = e.get("dst") if e.get("dst") is not None else e.get("path")
        if src and dst:
            rename_map[_norm_path(src)] = dst
    for _round in range(8):
        progressed = False
        for idx, e in enumerate(entries):
            if e.get("state") in _SKIP_STATES:
                continue
            dst = e.get("dst") if e.get("dst") is not None else e.get("path")
            if _exists(dst):
                continue
            try:
                st, detail = _reconcile_entry(
                    rdb, "rename_batch", e, root, out["needs_user"],
                    entries=entries)
            except Exception as ex:
                st, detail = "nu", "reconcile exception: %s" % ex
            out["processed"] += 1
            if st == "done":
                e["state"] = "done"
                progressed = True
            elif st == "pending":
                progressed = True
            else:
                _rename_reconcile_nu(
                    out, root, op_id, jf_name, e, idx, detail)
                failed = True
                break
        if failed:
            break
        unresolved = [e for e in entries
                      if e.get("state") not in _SKIP_STATES
                      and not _exists(e.get("dst") if e.get("dst") is not None
                                      else e.get("path"))]
        if unresolved:
            e = unresolved[0]
            idx = entries.index(e)
            _rename_reconcile_nu(
                out, root, op_id, jf_name, e, idx,
                "rename file landing incomplete: dst missing")
            failed = True
            break
        pending = []
        for idx, e in enumerate(entries):
            if e.get("state") in _SKIP_STATES:
                continue
            dst = e.get("dst") if e.get("dst") is not None else e.get("path")
            h = _ehash(e)
            if isinstance(h, str):
                h = h.lower()
            status, detail, upd = _rename_dst_prepare(
                rdb, e, h, dst, rename_map=rename_map)
            if status == "nu":
                _rename_reconcile_nu(
                    out, root, op_id, jf_name, e, idx, detail)
                failed = True
                break
            if status == "done":
                e["state"] = "done"
                out["processed"] += 1
                progressed = True
            else:
                pending.append((e, upd))
        if failed:
            break
        if pending:
            ok, err = _batch_update_paths(rdb, [u for _, u in pending])
            out["processed"] += len(pending)
            if not ok:
                for e, _u in pending:
                    e["state"] = "needs_user"
                it = {"op": op_id, "idx": pending[0][0].get("idx", 0),
                      "reason": err, "src": pending[0][0].get("src"),
                      "dst": pending[0][0].get("dst"),
                      "photo_id": pending[0][0].get("photo_id")}
                out["needs_user"].append(it)
                _append_attention(root, it, out)
                _unconverged(
                    out, t("entry 需人工处理（%s）：%s",
                           "Entry requires manual handling (%s): %s")
                    % (jf_name, err))
                failed = True
                break
            for e, _u in pending:
                e["state"] = "done"
            progressed = True
        if not progressed:
            break
    return failed


KNOWN_OPS = ("import_move", "import_copy", "rename_batch", "copy_export", "relink")


def _unconverged(out: dict, msg: str):
    """记录「对账未收敛」：ok=False + converged=False + message（首条）。"""
    out["converged"] = False
    out["ok"] = False
    out["errors"].append(msg)
    if not out["message"]:
        out["message"] = msg


def reconcile_ops_journal(root, ui=None, notices=None) -> dict:
    """T6–T9：读 ops_journal，逐 entry 对账（recovery-mode 受限层）。

    契约：ops_journal v2（见 app/core/ops_journal.py 与集成契约文档）。
    - 旧日志兼容字段：kind→op_type、hash/file_hash→expected_hash、
      path/final→dst 别名；缺失 created_at/updated_at 容忍；缺身份字段不伪造，
      需要文件动作时一律进入 needs_user；终态 entry（done/aborted/rolled_back）
      不要求身份且不执行文件操作。
    - 结构/语义非法：日志字节原样保留（不改名/不改写/不删），needs_user；
      同一日志任何 entry 不处理。
    - op/entry 处于 needs_user：不自动继续，整份日志保留现场。
    - entry 对账出现 needs_user：停止该日志剩余 entry，不写回/不删日志。
    - 只有「无日志 / 每条 entry 都 done|aborted|rolled_back」且无错误才收敛。
    """
    root = Path(root)
    P = S.lib_paths(root)
    notices = notices if notices is not None else []
    out = {"ok": True, "converged": True, "processed": 0,
           "needs_user": [], "errors": [], "message": ""}
    jdir = P["journal"]
    if not jdir.is_dir():
        return out                       # 无日志 = 无待对账操作（收敛）
    try:
        rdb = RecoveryDB(P["db"])
    except RestrictedLayerUnavailable as e:
        _unconverged(out, t("旧库缺最小列集/表，recovery-mode 无法对账：%s", "Old library lacks minimum columns/tables; recovery-mode cannot reconcile: %s") % e)
        notices.append(out["message"])
        return out
    except Exception as e:
        _unconverged(out, t("recovery-mode 打开失败：%s", "Failed to open recovery-mode: %s") % e)
        notices.append(out["message"])
        return out
    try:
        files = sorted(f for f in jdir.glob("*.json")
                       if f.name != "_needs_attention.json" and ".corrupt-" not in f.name)
        for jf in files:
            try:
                op = json.loads(jf.read_text(encoding="utf-8"))
            except Exception as e:
                # 日志 JSON 损坏 → 改名留证（不删）、needs_user、不自动动文件
                try:
                    dst = jf.with_name("%s.corrupt-%s.json"
                                       % (jf.stem, time.strftime("%Y%m%d-%H%M%S")))
                    os.rename(str(jf), str(dst))
                except OSError:
                    dst = jf
                it = {"op": jf.stem, "reason": "journal_corrupt", "detail": str(e),
                      "file": str(dst)}
                out["needs_user"].append(it)
                _append_attention(root, it, out)
                _unconverged(out, t("日志 JSON 损坏，需人工处理：%s", "Journal JSON is corrupt; manual action required: %s") % jf.name)
                continue
            if not isinstance(op, dict):
                it = {"op": jf.stem, "reason": "journal_invalid",
                      "detail": "journal root is not an object", "file": str(jf)}
                out["needs_user"].append(it)
                _append_attention(root, it, out)
                _unconverged(out, t("日志结构/语义非法，需人工处理：%s", "Journal structure/semantics are invalid; manual action required: %s") % jf.name)
                continue
            kind, kerr = J.resolve_op_type(op)
            if kerr:
                it = {"op": op.get("op_id") if isinstance(op.get("op_id"), str) else jf.stem,
                      "reason": "journal_invalid", "detail": kerr, "file": str(jf)}
                out["needs_user"].append(it)
                _append_attention(root, it, out)
                _unconverged(out, t("日志结构/语义非法，需人工处理：%s（%s）", "Journal structure/semantics are invalid; manual action required: %s (%s)")
                             % (jf.name, kerr))
                continue
            if kind not in KNOWN_OPS:
                it = {"op": op.get("op_id") if isinstance(op.get("op_id"), str) else jf.stem,
                      "reason": "unknown_kind", "kind": kind}
                out["needs_user"].append(it)
                _append_attention(root, it, out)
                _unconverged(out, t("未知操作类型 %r（%s）需人工处理", "Unknown operation type %r (%s); manual action required") % (kind, jf.name))
                continue
            err = J.validate_journal_op(op)
            if err:
                it = {"op": op.get("op_id") if isinstance(op.get("op_id"), str) else jf.stem,
                      "reason": "journal_invalid", "detail": err, "file": str(jf)}
                out["needs_user"].append(it)
                _append_attention(root, it, out)
                _unconverged(out, t("日志结构/语义非法，需人工处理：%s（%s）", "Journal structure/semantics are invalid; manual action required: %s (%s)")
                             % (jf.name, err))
                continue
            entries = op["entries"]
            # needs_user 状态阻止自动恢复继续（整份日志不处理、保留现场）
            if op.get("state") == "needs_user" or any(
                    e.get("state") == "needs_user" for e in entries):
                it = {"op": op.get("op_id") or jf.stem, "reason": "needs_user_state",
                      "detail": "journal/entry state is needs_user; no automatic action"}
                out["needs_user"].append(it)
                _append_attention(root, it, out)
                _unconverged(out, t("日志/条目处于 needs_user，不自动继续：%s", "Journal/entry is in needs_user; not continuing automatically: %s") % jf.name)
                continue
            failed = False
            if kind == "rename_batch":
                failed = _reconcile_renames(
                    rdb, entries, root, out, jf.name,
                    op.get("op_id") or jf.stem)
            # 其余操作逐 entry 对账；pending 表示已推进事实（如 tmp→dst）→ 再跑一轮直到无进展
            for _round in ([] if kind == "rename_batch" else range(8)):
                progressed = False
                for idx, e in enumerate(entries):
                    if e.get("state") in _SKIP_STATES:
                        continue
                    try:
                        st, detail = _reconcile_entry(rdb, kind, e, root,
                                                      out["needs_user"],
                                                      entries=entries)
                    except Exception as ex:      # 单项异常 → 交人工，不猜
                        st, detail = "nu", "reconcile exception: %s" % ex
                    out["processed"] += 1
                    if st == "done":
                        e["state"] = "done"
                        progressed = True
                    elif st == "pending":
                        progressed = True
                    else:
                        e["state"] = "needs_user"
                        it = {"op": op.get("op_id") or jf.stem,
                              "idx": e.get("idx", idx), "reason": detail,
                              "src": e.get("src"), "dst": e.get("dst"),
                              "photo_id": e.get("photo_id")}
                        out["needs_user"].append(it)
                        _append_attention(root, it, out)
                        _unconverged(out, t("entry 需人工处理（%s #%s）：%s", "Entry needs manual action (%s #%s): %s")
                                     % (jf.name, e.get("idx", idx), detail))
                        failed = True
                        break
                if failed or not progressed:
                    break
            unfinished = [e for e in entries
                          if e.get("state") not in ("done", "aborted", "rolled_back")]
            if unfinished:
                _unconverged(out, t("op %s 仍有 %d 条未完成", "Operation %s still has %d unfinished entr(y/ies)") % (jf.name, len(unfinished)))
            if failed:
                # 保留现场：不改写/不删除日志文件，后续人工处理
                continue
            all_done = not unfinished
            # A2/A3/A4: 结清日志前先把受影响 Sidecar 目录 / 导入回填待办
            # 可靠持久化到耐久移交点；失败则保留 journal 不结清。
            if all_done:
                try:
                    _record_sidecar_handoff_for_op(rdb, kind, entries, root)
                except Exception as e:
                    _unconverged(
                        out, t("Sidecar 同步移交点写入失败（%s）：%s",
                               "Failed to persist Sidecar sync handoff (%s): %s")
                        % (jf.name, e))
                    continue
            # 写回日志（state / actual_photo_id / final_identity）：失败不得当成成功
            try:
                data = json.dumps(op, ensure_ascii=False, sort_keys=True).encode("utf-8")
                S.write_replace_atomic(jf, data)       # 唯一 tmp（独占创建）
            except Exception as e:
                _unconverged(out, t("日志写回失败（%s）：%s", "Failed to write back journal (%s): %s") % (jf.name, e))
                continue
            if all_done:
                try:
                    os.remove(str(jf))                 # 全部 done → 删日志
                except FileNotFoundError:
                    pass
                except OSError as e:
                    _unconverged(out, t("日志删除失败（%s）：%s", "Failed to delete journal (%s): %s") % (jf.name, e))
        if out["needs_user"]:
            notices.append(t("上次文件操作有 %d 项需要人工确认（见 _needs_attention.json）", "Previous file operations: %d item(s) need manual confirmation (see _needs_attention.json)")
                           % len(out["needs_user"]))
        if not out["converged"]:
            notices.append(t("上次未完成操作对账未收敛：%s", "Previous unfinished operations did not converge: %s") % (out.get("message") or ""))
    finally:
        rdb.close()
    return out


# ================================================================ sidecar sync handoff (A2/A3/A4)
SIDECAR_HANDOFF_NAME = "_sidecar_sync_pending.handoff"
SIDECAR_HANDOFF_VERSION = 1


def sidecar_handoff_path(root) -> Path:
    """恢复期 Sidecar 同步待办移交点（ops_journal 下非 .json 专用文件）。

    放在 ops_journal 目录中：journal 文件扫描只看 *.json，不会把它误当
    op 日志；「跨进程崩溃后、T11 Library 登记前」它作为耐久事实源保留，
    由 startup_gate 在主库连接上消费（登记 dirty / 追加导入待办）后清除。
    """
    return Path(root) / "ops_journal" / SIDECAR_HANDOFF_NAME


def _read_sidecar_handoff(root) -> dict:
    p = sidecar_handoff_path(root)
    if not p.is_file():
        return {"exists": False, "ok": True, "dirs": [],
                "import_pending": [], "error": ""}
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"exists": True, "ok": False, "dirs": [],
                "import_pending": [], "error": str(exc)}
    if not isinstance(obj, dict):
        return {"exists": True, "ok": False, "dirs": [],
                "import_pending": [], "error": "handoff root is not an object"}
    dirs = obj.get("dirs")
    pending = obj.get("import_pending")
    if dirs is None:
        dirs = []
    if pending is None:
        pending = []
    if not isinstance(dirs, list) or not all(
            isinstance(x, str) and x.strip() for x in dirs):
        return {"exists": True, "ok": False, "dirs": [],
                "import_pending": [], "error": "invalid handoff dirs"}
    if not isinstance(pending, list):
        return {"exists": True, "ok": False, "dirs": [],
                "import_pending": [], "error": "invalid handoff import_pending"}
    valid_pending = []
    for i, x in enumerate(pending):
        if not isinstance(x, dict):
            return {"exists": True, "ok": False, "dirs": [],
                    "import_pending": [],
                    "error": "handoff import_pending #%d not object" % i}
        pid = x.get("photo_id")
        fh = x.get("file_hash")
        sf = x.get("source_folder")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0 \
                or not isinstance(fh, str) or not fh.strip() \
                or not isinstance(sf, str) or not sf.strip():
            return {"exists": True, "ok": False, "dirs": [],
                    "import_pending": [],
                    "error": "handoff import_pending #%d invalid fields" % i}
        valid_pending.append({"photo_id": int(pid), "file_hash": fh,
                              "source_folder": sf})
    return {"exists": True, "ok": True, "dirs": list(dirs),
            "import_pending": valid_pending, "error": ""}


def _merge_sidecar_handoff(root, *, dirs=(), import_pending=()) -> None:
    """幂等合并写入移交点（原子替换）；损坏移交点不静默覆盖。"""
    from .sidecar_state import import_pending_key
    cur = _read_sidecar_handoff(root)
    if cur.get("exists") and not cur.get("ok"):
        raise RuntimeError("sidecar handoff corrupt: %s" % cur.get("error"))
    merged_dirs = list(cur.get("dirs") or [])
    seen_dirs = set(merged_dirs)
    for d in dirs or []:
        if isinstance(d, str) and d.strip() and d not in seen_dirs:
            merged_dirs.append(d)
            seen_dirs.add(d)
    merged_pending = list(cur.get("import_pending") or [])
    seen_pending = {import_pending_key(x["photo_id"], x["file_hash"],
                                       x["source_folder"])
                    for x in merged_pending}
    for it in import_pending or []:
        if not isinstance(it, dict):
            continue
        pid = it.get("photo_id")
        fh = it.get("file_hash")
        sf = it.get("source_folder")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0 \
                or not isinstance(fh, str) or not fh.strip() \
                or not isinstance(sf, str) or not sf.strip():
            raise ValueError("invalid import pending entry for handoff")
        k = import_pending_key(pid, fh, sf)
        if k in seen_pending:
            continue
        seen_pending.add(k)
        merged_pending.append({"photo_id": int(pid), "file_hash": fh,
                               "source_folder": sf})
    doc = {"version": SIDECAR_HANDOFF_VERSION,
           "dirs": merged_dirs, "import_pending": merged_pending}
    data = json.dumps(doc, ensure_ascii=False, sort_keys=True,
                      indent=1).encode("utf-8")
    p = sidecar_handoff_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    S.write_replace_atomic(p, data)


def _record_sidecar_handoff_for_op(rdb, kind, entries, root) -> None:
    """在 ops journal 结清前收集本 op 的 Sidecar 同步待办并持久化。"""
    dirs = []
    pending = []

    def _add_dir(path):
        if _nonempty_str(path):
            d = os.path.dirname(str(path))
            if d:
                dirs.append(d)

    if kind == "rename_batch":
        for e in entries or []:
            if e.get("state") != "done":
                continue
            dst = e.get("dst") if e.get("dst") is not None else e.get("path")
            _add_dir(e.get("src"))
            _add_dir(dst)
    elif kind == "relink":
        for e in entries or []:
            if e.get("state") != "done":
                continue
            _add_dir(e.get("old_path"))
            _add_dir(e.get("new_path"))
    elif kind in ("import_move", "import_copy"):
        for e in entries or []:
            if e.get("state") != "done":
                continue
            src = e.get("src")
            dst = e.get("dst") if e.get("dst") is not None else e.get("path")
            if not _nonempty_str(src) or not _nonempty_str(dst):
                continue
            row = rdb.photo_by_path(dst)
            if row is None:
                continue
            folder = os.path.dirname(str(src))
            fh = row.get("file_hash") or _dbhash(e) or ""
            if not _nonempty_str(folder) or not _nonempty_str(fh):
                continue
            pid = row.get("id")
            if not _is_int(pid) or pid <= 0:
                continue
            pending.append({"photo_id": int(pid), "file_hash": str(fh),
                            "source_folder": folder})
    if not dirs and not pending:
        return
    _merge_sidecar_handoff(root, dirs=dirs, import_pending=pending)


def consume_sidecar_handoff(lib, notices=None) -> dict:
    """T11 后消费恢复移交点：登记 dirty 目录 + 追加导入待办，成功才清除。

    - 先 lib._mark_dirty_tx(dirs=...)（保留既有 generation/原子写/失败保留），
      提交后才算目录登记成功；
    - 再 lib._sidecar_import_pending_add(...)（自身 BEGIN IMMEDIATE+commit）；
    - 任一步失败/异常：移交点保留（重复执行幂等），不静默丢弃；
    - FakeLib 等无对应主库接口的宿主不做假登记，返回未消费让移交点保留。
    """
    notices = notices if notices is not None else []
    p = sidecar_handoff_path(lib.root)
    if not p.is_file():
        return {"ok": True, "present": False, "dirs": 0,
                "import_pending": 0}
    h = _read_sidecar_handoff(lib.root)
    if not h.get("ok"):
        notices.append(t("Sidecar 同步移交点损坏，已保留待处理：%s",
                         "Sidecar sync handoff is corrupt; kept for attention: %s")
                       % h.get("error"))
        return {"ok": False, "present": True, "dirs": 0,
                "import_pending": 0, "error": h.get("error")}
    dirs = list(h["dirs"])
    pending = list(h["import_pending"])
    if not dirs and not pending:
        try:
            os.remove(str(p))
        except FileNotFoundError:
            pass
        except OSError as e:
            notices.append(t("Sidecar 同步移交点清除失败（下次重试）：%s",
                             "Failed to clear Sidecar sync handoff (will retry): %s") % e)
        return {"ok": True, "present": True, "dirs": 0, "import_pending": 0}
    dirs_done = 0
    pending_done = 0
    if dirs:
        mark = getattr(lib, "_mark_dirty_tx", None)
        if not callable(mark):
            return {"ok": False, "present": True, "dirs": 0,
                    "import_pending": 0, "reason": "library lacks _mark_dirty_tx"}
        try:
            mark(dirs=list(dirs))
            lib.conn.commit()
        except Exception as e:
            try:
                conn = getattr(lib, "conn", None)
                if conn is not None and conn.in_transaction:
                    conn.rollback()
            except Exception:
                pass
            notices.append(t("恢复后的 Sidecar 目录登记失败（移交点已保留）：%s",
                             "Failed to register recovered Sidecar folders "
                             "(handoff kept): %s") % e)
            return {"ok": False, "present": True, "dirs": 0,
                    "import_pending": 0, "error": str(e)}
        dirs_done = len(dirs)
    if pending:
        add_pending = getattr(lib, "_sidecar_import_pending_add", None)
        if not callable(add_pending):
            return {"ok": False, "present": True, "dirs": dirs_done,
                    "import_pending": 0,
                    "reason": "library lacks _sidecar_import_pending_add"}
        try:
            add_pending(pending, commit=True)
        except Exception as e:
            notices.append(t("恢复后的导入 Sidecar 待办登记失败（移交点已保留）：%s",
                             "Failed to register recovered import Sidecar "
                             "pending items (handoff kept): %s") % e)
            return {"ok": False, "present": True, "dirs": dirs_done,
                    "import_pending": 0, "error": str(e)}
        pending_done = len(pending)
    try:
        os.remove(str(p))
    except FileNotFoundError:
        pass
    except OSError as e:
        notices.append(t("Sidecar 同步移交点清除失败（下次重试）：%s",
                         "Failed to clear Sidecar sync handoff (will retry): %s") % e)
        return {"ok": False, "present": True, "dirs": dirs_done,
                "import_pending": pending_done, "error": str(e)}
    return {"ok": True, "present": True, "dirs": dirs_done,
            "import_pending": pending_done}


# ================================================================ sidecar dirty (T8 / T12)
def read_sidecar_dirty_state(root) -> dict:
    """P1-01: T8 dirty 三态读取（pending/clean/unknown），unknown 不转空列表。"""
    from .sidecar_state import read_sidecar_dirty_state as _read_state
    return _read_state(root)


def read_sidecar_dirty(root) -> list:
    """T8 兼容入口：仅当状态可确认时返回目录列表；unknown 抛错。"""
    from .sidecar_state import SidecarDirtyStateError
    st = read_sidecar_dirty_state(root)
    if st["status"] == "unknown":
        raise SidecarDirtyStateError(str(st.get("error") or "unknown"))
    return list(st["dirs"])


def flush_sidecar_dirty(lib, notices=None) -> int:
    """T12：迁移后对 T8 保留的 dirty 目录逐个 export_folder；成功才清。

    P1-01/03: 状态无法确认时不静默清空；真实 Library 走带 generation 校验的
    flush_sidecars_detailed；FakeLib 兼容入口保留原值并在失败时报告。
    """
    notices = notices if notices is not None else []
    if hasattr(lib, "flush_sidecars_detailed"):
        try:
            rep = lib.flush_sidecars_detailed()
        except Exception as exc:
            notices.append(t("Sidecar dirty 状态无法确认，保留原值：%s",
                             "Sidecar dirty state cannot be confirmed; keeping original value: %s") % exc)
            return 0
        for e in rep.get("errors") or []:
            notices.append(t("Sidecar 写出失败（%s）：%s",
                             "Sidecar export failed (%s): %s")
                           % (e.get("dir"), e.get("error")))
        if rep.get("remaining"):
            notices.append(t("Sidecar dirty flush：%d 个目录成功，%d 个目录保留待下次",
                             "Sidecar dirty flush: %d folder(s) succeeded, %d folder(s) kept for next run")
                           % (len(rep.get("flushed") or []), len(rep.get("remaining") or [])))
        return len(rep.get("flushed") or [])
    # FakeLib / 兼容路径
    from .sidecar_state import parse_dirty_value
    try:
        raw = lib.get_setting("sidecar_dirty_json", "")
    except Exception as exc:
        notices.append(t("Sidecar dirty 状态无法确认，保留原值：%s",
                         "Sidecar dirty state cannot be confirmed; keeping original value: %s") % exc)
        return 0
    st = parse_dirty_value(raw)
    if st["status"] == "unknown":
        notices.append(t("sidecar_dirty_json 解析失败，保留原值",
                         "Failed to parse sidecar_dirty_json; keeping original value"))
        return 0
    dirs = list(st["dirs"])
    if not dirs:
        return 0
    from .sidecar import export_folder
    done = []
    remaining = []
    for d in dirs:
        try:
            ok = export_folder(lib, d) is not None
        except Exception:
            ok = False
        if ok:
            done.append(d)
        else:
            remaining.append(d)
    try:
        lib.set_setting("sidecar_dirty_json",
                        json.dumps(remaining, ensure_ascii=False))
    except Exception as exc:
        notices.append(t("Sidecar dirty 清除失败，保留原值：%s",
                         "Failed to clear sidecar dirty; keeping original value: %s") % exc)
        return 0
    if remaining:
        notices.append(t("Sidecar dirty flush：%d 个目录成功，%d 个目录保留待下次",
                         "Sidecar dirty flush: %d folder(s) succeeded, %d folder(s) kept for next run")
                       % (len(done), len(remaining)))
    return len(done)


# ================================================================ T13 fk re-compare
def compare_post_migration_fk(lib, notices=None):
    """T13：迁移后 foreign_key_check 与本次恢复报告 fk_after 再比一次。

    有新增 → 显著提示 + 写入 _needs_attention.json（只报告，不回滚、不删除）。
    """
    notices = notices if notices is not None else []
    root = Path(lib.root)
    rep_dir = root / "recovery_reports"
    if not rep_dir.is_dir():
        return None
    reports = sorted(rep_dir.glob("*.json"),
                     key=lambda p: p.stat().st_mtime, reverse=True)
    latest = None
    for p in reports:
        if p.name.endswith("-baseline.json"):
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if doc.get("result") == "completed":
            latest = doc
            break
    if not latest:
        return None
    try:
        rows = S.fk_rows(root / "catalog.db")
        summ = S.fk_summary(rows)
    except Exception as e:
        notices.append(t("迁移后 foreign_key_check 未完成：%s", "Post-migration foreign_key_check did not complete: %s") % e)
        return None
    fa = latest.get("fk_after") or {}
    before_total = fa.get("total")
    if before_total is not None and summ["total"] != before_total:
        msg = (t("迁移后外键检查结果与恢复时不同：恢复时 %s 条，现在 %d 条", "Post-migration foreign-key check differs from recovery baseline: %s row(s) then, %d row(s) now")
               % (before_total, summ["total"]))
        notices.append(msg)
        try:
            _append_attention(root, {"kind": "post_migration_fk_changed",
                                     "message": msg,
                                     "fk_before": fa, "fk_now": {
                                         "total": summ["total"],
                                         "by_table_parent": summ["by_table_parent"]}})
        except Exception as exc:
            notices.append(t("人工处理记录写入失败：%s", "Failed to write manual-attention record: %s") % exc)
    return summ
