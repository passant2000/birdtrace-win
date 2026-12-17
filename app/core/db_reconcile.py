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

from ..i18n import t
from . import db_safety as S

MIN_COLS = ("id", "path", "file_hash", "size", "mtime", "width", "height",
            "batch_id", "raw_path", "missing")

# 受限写 SQL（带旧值条件；常量集中定义，保证静态 SQL 审计只有授权语句）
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
            _SQL_UPDATE_PATH,
            (new_path, int(missing), int(pid), old_path))
        w.commit()
        return cur.rowcount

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


def _append_attention(root, item):
    """写 _needs_attention.json（列表；保留既有条目）。"""
    p = Path(root) / "_needs_attention.json"
    items = []
    try:
        if p.is_file():
            v = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(v, list):
                items = v
    except Exception:
        pass
    items.append(item)
    try:
        from .db_safety import write_replace_atomic
        write_replace_atomic(p, json.dumps(items, ensure_ascii=False).encode("utf-8"))
    except Exception:
        pass


# ================================================================ reconcile
def _reconcile_entry(rdb, kind, e, root, needs):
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
            if src_exists and e.get("tmp") is None:
                # 直接改名：src 与 dst 同时存在（内容相同也无从判断哪份是目标）→ 交人工
                # 两阶段改名（e["tmp"] 已登记）：dst 落定后旧 src 路径可能已被
                # 另一条 entry（如 A↔B 换名）占用，不算冲突，按 dst 身份核验继续。
                return "nu", "src and dst both exist (conflict; do not decide which to keep)"
            d_owned, d_why = _file_owned(
                dst, e,
                ("final_identity", "dst_identity", "tmp_identity", "src_identity"), h)
            if not d_owned:
                return "nu", "rename destination not verifiably ours: %s" % d_why
            if pid is None:
                # 同名成对附属文件（配对 RAW 等）不占 photos 行：文件身份已验证即成
                return "done", "renamed file verified (no DB row)"
            row = rdb.photo_by_id(pid)
            if row is None:
                return "nu", "photo_id missing in DB"
            if row.get("path") == dst:
                return "done", "db already at dst"
            if row.get("path") == src:
                if not _hash_eq(row.get("file_hash"), dbh):
                    return "nu", "db hash != record at src"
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
            # tmp 已由本操作独占/改名产生并用身份证明时，只移动 tmp→dst；
            # src 路径可能存在（用户新文件或另一条换名 entry 的落定目标），不删除。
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


def _rename_dst_prepare(rdb, e, h, dst):
    """rename_batch 目标已存在时的身份/DB 前置校验（不写 DB）。

    返回 (status, detail, upd)：status ∈ done|update|nu。
    """
    dh = _sha(dst)
    if dh is None or not _hash_eq(dh, h):
        return "nu", "dst hash != record", None
    if _exists(e.get("src")) and e.get("tmp") is None:
        return "nu", "src and dst both exist (conflict; do not decide which to keep)", None
    d_owned, d_why = _file_owned(
        dst, e, ("final_identity", "dst_identity", "tmp_identity", "src_identity"), h)
    if not d_owned:
        return "nu", "rename destination not verifiably ours: %s" % d_why, None
    pid = e.get("photo_id")
    if pid is None:
        return "done", "renamed file verified (no DB row)", None
    row = rdb.photo_by_id(pid)
    if row is None:
        return "nu", "photo_id missing in DB", None
    if row.get("path") == dst:
        return "done", "db already at dst", None
    src = e.get("src")
    if row.get("path") == src:
        if not _hash_eq(row.get("file_hash"), _dbhash(e)):
            return "nu", "db hash != record at src", None
        return "update", "db path pending batch update", {
            "pid": int(pid), "src": src, "dst": dst,
            "raw_sync": row.get("raw_path") == src}
    return "nu", "db path is neither src nor dst", None


def _batch_update_paths(rdb, updates):
    """同事务批量更新 photos.path（支持 A↔B 换名：先临时名再目标名）。

    每次 UPDATE 都带旧值条件；任一失败整体 rollback，不留下半更新。
    返回 (ok, error_message)。
    """
    if not updates:
        return True, ""
    w = rdb._writer()
    prepared = []
    try:
        for i, u in enumerate(updates):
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
            pid = int(u["pid"])
            cur = w.execute(_SQL_UPDATE_PATH, (u["dst"], 0, pid, tmp))
            if cur.rowcount != 1:
                raise RuntimeError(
                    "update path final condition failed (id=%s)" % pid)
            if u.get("raw_sync"):
                w.execute(_SQL_UPDATE_RAW, (u["dst"], pid, u["src"]))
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
    _append_attention(root, it)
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
        # 已在阶段二落定（含 crash 于 tmp→dst 后、状态写回前）：阶段一已完成
        if e.get("state") in ("dst_renamed", "done"):
            continue
        if dst_exists:
            owned, _why = _file_owned(
                dst, e, ("final_identity", "dst_identity",
                         "tmp_identity", "src_identity"), h)
            if owned:
                continue
        if tmp_exists:
            # tmp 已存在：阶段一已完成；src 路径可能已被另一条 entry 的落定目标占用，
            # 不能因为 src 存在而误判或再次移动（必须用 tmp 身份+hash 证明确属本 entry）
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
            # 目标存在但无法证明归属：留给阶段二 _rename_dst_prepare 报错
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
    # 计划级两阶段协调：只要存在阶段一未解决条目，不得进入阶段二
    if any(e.get("tmp") for e in entries):
        failed, _p1 = _reconcile_rename_phase1(
            entries, root, out, jf_name, op_id)
        if failed:
            return True
    for _round in range(8):
        progressed = False
        # 阶段二：先把所有可落定的 tmp/src 落定到 dst；全部落定前不做 DB 批量更新
        for idx, e in enumerate(entries):
            if e.get("state") in _SKIP_STATES:
                continue
            dst = e.get("dst") if e.get("dst") is not None else e.get("path")
            if _exists(dst):
                continue
            try:
                st, detail = _reconcile_entry(rdb, "rename_batch", e, root,
                                              out["needs_user"])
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
        # 严格检查：仍有未终态 entry 缺 dst → 不得进入 DB 更新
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
        # 阶段三：全部文件落定后，统一准备并批量更新 DB
        pending = []
        for idx, e in enumerate(entries):
            if e.get("state") in _SKIP_STATES:
                continue
            dst = e.get("dst") if e.get("dst") is not None else e.get("path")
            h = _ehash(e)
            if isinstance(h, str):
                h = h.lower()
            status, detail, upd = _rename_dst_prepare(rdb, e, h, dst)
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
                _append_attention(root, it)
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
        _unconverged(out, t("旧库缺最小列集/表，recovery-mode 无法对账：%s",
                            "Legacy DB lacks minimal columns/tables; "
                            "recovery-mode cannot reconcile: %s") % e)
        notices.append(out["message"])
        return out
    except Exception as e:
        _unconverged(out, t("recovery-mode 打开失败：%s",
                            "recovery-mode open failed: %s") % e)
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
                _append_attention(root, it)
                _unconverged(out, t("日志 JSON 损坏，需人工处理：%s",
                                    "Journal JSON corrupt; manual handling required: %s")
                             % jf.name)
                continue
            if not isinstance(op, dict):
                it = {"op": jf.stem, "reason": "journal_invalid",
                      "detail": "journal root is not an object", "file": str(jf)}
                out["needs_user"].append(it)
                _append_attention(root, it)
                _unconverged(out, t("日志结构/语义非法，需人工处理：%s",
                                    "Journal structure/semantics invalid; "
                                    "manual handling required: %s") % jf.name)
                continue
            kind, kerr = J.resolve_op_type(op)
            if kerr:
                it = {"op": op.get("op_id") if isinstance(op.get("op_id"), str) else jf.stem,
                      "reason": "journal_invalid", "detail": kerr, "file": str(jf)}
                out["needs_user"].append(it)
                _append_attention(root, it)
                _unconverged(out, t("日志结构/语义非法，需人工处理：%s（%s）",
                                    "Journal structure/semantics invalid; "
                                    "manual handling required: %s (%s)")
                             % (jf.name, kerr))
                continue
            if kind not in KNOWN_OPS:
                it = {"op": op.get("op_id") if isinstance(op.get("op_id"), str) else jf.stem,
                      "reason": "unknown_kind", "kind": kind}
                out["needs_user"].append(it)
                _append_attention(root, it)
                _unconverged(out, t("未知操作类型 %r（%s）需人工处理",
                                    "Unknown operation type %r (%s) requires "
                                    "manual handling") % (kind, jf.name))
                continue
            err = J.validate_journal_op(op)
            if err:
                it = {"op": op.get("op_id") if isinstance(op.get("op_id"), str) else jf.stem,
                      "reason": "journal_invalid", "detail": err, "file": str(jf)}
                out["needs_user"].append(it)
                _append_attention(root, it)
                _unconverged(out, t("日志结构/语义非法，需人工处理：%s（%s）",
                                    "Journal structure/semantics invalid; "
                                    "manual handling required: %s (%s)")
                             % (jf.name, err))
                continue
            entries = op["entries"]
            # needs_user 状态阻止自动恢复继续（整份日志不处理、保留现场）
            if op.get("state") == "needs_user" or any(
                    e.get("state") == "needs_user" for e in entries):
                it = {"op": op.get("op_id") or jf.stem, "reason": "needs_user_state",
                      "detail": "journal/entry state is needs_user; no automatic action"}
                out["needs_user"].append(it)
                _append_attention(root, it)
                _unconverged(out, t("日志/条目处于 needs_user，不自动继续：%s",
                                    "Journal/entry in needs_user; no automatic "
                                    "continuation: %s") % jf.name)
                continue
            failed = False
            if kind == "rename_batch":
                failed = _reconcile_renames(
                    rdb, entries, root, out, jf.name,
                    op.get("op_id") or jf.stem)
            # 其余操作逐 entry 对账；pending 表示已推进事实（如 tmp→dst）
            for _round in ([] if kind == "rename_batch" else range(8)):
                progressed = False
                for idx, e in enumerate(entries):
                    if e.get("state") in _SKIP_STATES:
                        continue
                    try:
                        st, detail = _reconcile_entry(rdb, kind, e, root,
                                                      out["needs_user"])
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
                        _append_attention(root, it)
                        _unconverged(out, t("entry 需人工处理（%s #%s）：%s",
                                            "Entry requires manual handling (%s #%s): %s")
                                     % (jf.name, e.get("idx", idx), detail))
                        failed = True
                        break
                if failed or not progressed:
                    break
            unfinished = [e for e in entries
                          if e.get("state") not in ("done", "aborted", "rolled_back")]
            if unfinished:
                _unconverged(out, t("op %s 仍有 %d 条未完成",
                                    "op %s still has %d unfinished entry(ies)")
                             % (jf.name, len(unfinished)))
            if failed:
                # 保留现场：不改写/不删除日志文件，后续人工处理
                continue
            all_done = not unfinished
            # 写回日志（state / actual_photo_id / final_identity）：失败不得当成成功
            try:
                data = json.dumps(op, ensure_ascii=False, sort_keys=True).encode("utf-8")
                S.write_replace_atomic(jf, data)       # 唯一 tmp（独占创建）
            except Exception as e:
                _unconverged(out, t("日志写回失败（%s）：%s",
                                    "Journal write-back failed (%s): %s")
                             % (jf.name, e))
                continue
            if all_done:
                try:
                    os.remove(str(jf))                 # 全部 done → 删日志
                except FileNotFoundError:
                    pass
                except OSError as e:
                    _unconverged(out, t("日志删除失败（%s）：%s",
                                        "Journal delete failed (%s): %s")
                                 % (jf.name, e))
        if out["needs_user"]:
            notices.append(t("上次文件操作有 %d 项需要人工确认（见 _needs_attention.json）",
                             "Previous file operations left %d item(s) requiring "
                             "manual confirmation (see _needs_attention.json)")
                           % len(out["needs_user"]))
        if not out["converged"]:
            notices.append(t("上次未完成操作对账未收敛：%s",
                             "Previous unfinished operation reconciliation did "
                             "not converge: %s") % (out.get("message") or ""))
    finally:
        rdb.close()
    return out


# ================================================================ sidecar dirty (T8 / T12)
def read_sidecar_dirty(root) -> list:
    """T8：从 settings.sidecar_dirty_json 读 dirty 目录列表（只读，不改）。"""
    try:
        p = str(Path(root) / "catalog.db").replace("\\", "/")
        con = sqlite3.connect("file:%s?mode=ro" % p, uri=True, timeout=10.0)
        try:
            r = con.execute(
                "SELECT value FROM settings WHERE key='sidecar_dirty_json'").fetchone()
        finally:
            con.close()
    except Exception:
        return []
    if not r or not r[0]:
        return []
    try:
        v = json.loads(r[0])
        if isinstance(v, list):
            return [str(x) for x in v]
        if isinstance(v, dict):
            return [str(x) for x in v.get("dirs", [])]
    except Exception:
        return []
    return []


def flush_sidecar_dirty(lib, notices=None) -> int:
    """T12：迁移后对 T8 保留的 dirty 目录逐个 export_folder；成功才清。"""
    notices = notices if notices is not None else []
    try:
        raw = lib.get_setting("sidecar_dirty_json", "")
    except Exception:
        return 0
    if not raw:
        return 0
    try:
        v = json.loads(raw)
    except Exception:
        notices.append(t("sidecar_dirty_json 解析失败，保留原值",
                         "Failed to parse sidecar_dirty_json; original value preserved"))
        return 0
    dirs = v if isinstance(v, list) else (v.get("dirs", []) if isinstance(v, dict) else [])
    dirs = [str(x) for x in dirs]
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
        lib.set_setting("sidecar_dirty_json", json.dumps(remaining, ensure_ascii=False))
    except Exception:
        pass
    if remaining:
        notices.append(t("Sidecar dirty flush：%d 个目录成功，%d 个目录保留待下次",
                         "Sidecar dirty flush: %d directory(ies) succeeded, "
                         "%d kept for next time") % (len(done), len(remaining)))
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
        notices.append(t("迁移后 foreign_key_check 未完成：%s",
                         "Post-migration foreign_key_check did not finish: %s") % e)
        return None
    fa = latest.get("fk_after") or {}
    before_total = fa.get("total")
    if before_total is not None and summ["total"] != before_total:
        msg = (t("迁移后外键检查结果与恢复时不同：恢复时 %s 条，现在 %d 条",
                 "Post-migration foreign key check differs from recovery: "
                 "%s then, %d now") % (before_total, summ["total"]))
        notices.append(msg)
        _append_attention(root, {"kind": "post_migration_fk_changed",
                                 "message": msg,
                                 "fk_before": fa, "fk_now": {
                                     "total": summ["total"],
                                     "by_table_parent": summ["by_table_parent"]}})
    return summ
