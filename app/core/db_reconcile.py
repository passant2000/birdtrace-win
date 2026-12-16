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
from pathlib import Path

from . import db_safety as S

MIN_COLS = ("id", "path", "file_hash", "size", "mtime", "width", "height",
            "batch_id", "raw_path", "missing")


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
            "UPDATE photos SET path=?, missing=? WHERE id=? AND path=?",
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
        cur = w.execute("UPDATE photos SET raw_path=? WHERE id=? AND raw_path=?",
                        (new_raw, int(pid), old_raw))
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
def _exists(p):
    return bool(p) and os.path.exists(str(p))


def _sha(p):
    try:
        return S.sha256_file(p)
    except OSError:
        return None


def _ehash(e):
    return e.get("file_hash") or e.get("hash")


def _norm_path(p):
    if not isinstance(p, str):
        return ""
    return p.replace("\\", "/").rstrip("/").lower()


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _nonempty_str(v):
    return isinstance(v, str) and bool(v.strip())


_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_ENTRY_STATES = frozenset({
    "planned", "verified", "tmp_renamed", "dst_ready", "src_deleted",
    "dst_renamed", "db_updated", "files_done", "db_done", "done",
    "aborted", "rolled_back", "needs_user",
})
_IDENTITY_FIELDS = ("src_identity", "tmp_identity", "part_identity",
                    "final_identity", "dst_identity")


def _valid_hash(h):
    return isinstance(h, str) and _SHA256_RE.match(h) is not None


def _hash_eq(a, b):
    return isinstance(a, str) and isinstance(b, str) and a.lower() == b.lower()


def _identity_rec_ok(ident):
    if not isinstance(ident, dict):
        return False
    vs = ident.get("volume_serial")
    fi = ident.get("file_index")
    if not _is_int(vs) or not _is_int(fi):
        return False
    if "created_ns" in ident and ident.get("created_ns") is not None:
        if not _is_int(ident.get("created_ns")):
            return False
    return True


def _optional_identity_err(e, key):
    if key not in e or e.get(key) is None:
        return None
    if not _identity_rec_ok(e.get(key)):
        return ("%s must be an identity object "
                "(volume_serial/file_index[/created_ns])" % key)
    return None


def _file_owned(path, entry, identity_keys, expected_hash):
    """证明路径上的文件属于当前操作（哈希 + 记录身份双条件）。

    路径/文件名本身不构成归属证明。返回 (owned, reason)。
    条件：文件存在；sha256 == 日志记录 hash；entry 中至少一个身份字段记录
    了该文件创建/复验时的身份，且与当前文件身份一致（S.identity_matches）。
    """
    if path is None or not _nonempty_str(str(path)):
        return False, "path missing"
    if not _exists(path):
        return False, "file missing"
    if not _valid_hash(expected_hash):
        return False, "journal hash missing/invalid"
    actual = _sha(path)
    if actual is None:
        return False, "cannot read/hash file"
    if actual.lower() != expected_hash.lower():
        return False, "hash != journal record"
    recs = []
    bad = []
    for k in identity_keys:
        if k in entry and entry.get(k) is not None:
            v = entry.get(k)
            if not _identity_rec_ok(v):
                bad.append(k)
            else:
                recs.append((k, v))
    if bad:
        return False, "identity record invalid: %s" % ",".join(bad)
    if not recs:
        return False, "file identity not recorded (path alone is not ownership proof)"
    for k, v in recs:
        if S.identity_matches(path, v):
            return True, "hash + identity match (%s)" % k
    return False, "file identity mismatch (external or replaced file)"


def _validate_entry(kind, e, pos, seen_idx):
    if not isinstance(e, dict):
        return "entry #%d is not an object (%s)" % (pos, type(e).__name__)
    if "idx" not in e:
        return "missing idx"
    if not _is_int(e["idx"]) or e["idx"] < 0:
        return "idx must be int >= 0"
    if e["idx"] in seen_idx:
        return "duplicate idx %r" % (e["idx"],)
    seen_idx.add(e["idx"])
    if ("state" not in e or not isinstance(e["state"], str)
            or e["state"] not in _ENTRY_STATES):
        return "missing/invalid state"
    if "hash" in e and "file_hash" in e and e.get("hash") != e.get("file_hash"):
        return "conflicting hash/file_hash"
    if not _valid_hash(_ehash(e)):
        return "missing/invalid hash (expect 64 hex sha256)"
    if "mtime" in e and e.get("mtime") is not None and not _is_num(e["mtime"]):
        return "mtime must be number"
    for f in ("size", "width", "height"):
        if f in e and e.get(f) is not None:
            if not _is_int(e[f]) or e[f] < 0:
                return "%s must be non-negative int" % f
    if "photo_id" in e and e.get("photo_id") is not None:
        if not _is_int(e["photo_id"]) or e["photo_id"] <= 0:
            return "photo_id must be positive int"
    for k in _IDENTITY_FIELDS:
        err = _optional_identity_err(e, k)
        if err:
            return err
    if kind in ("import_move", "import_copy"):
        if not _nonempty_str(e.get("src")):
            return "missing/invalid src"
        d = e.get("dst") if e.get("dst") is not None else e.get("path")
        if not _nonempty_str(d):
            return "missing/invalid dst"
        if (e.get("dst") is not None and e.get("path") is not None
                and _norm_path(e.get("dst")) != _norm_path(e.get("path"))):
            return "conflicting dst/path"
        if "tmp" in e and e.get("tmp") is not None and not _nonempty_str(e.get("tmp")):
            return "tmp must be non-empty string or null"
        if not _is_int(e.get("batch_id")) or e.get("batch_id") <= 0:
            return "missing/invalid batch_id"
        if _norm_path(e.get("src")) == _norm_path(d):
            return "src and dst are the same path"
    elif kind == "rename_batch":
        if not _nonempty_str(e.get("src")):
            return "missing/invalid src"
        if not _nonempty_str(e.get("dst")):
            return "missing/invalid dst"
        if "tmp" in e and e.get("tmp") is not None and not _nonempty_str(e.get("tmp")):
            return "tmp must be non-empty string or null"
        if not _is_int(e.get("photo_id")) or e.get("photo_id") <= 0:
            return "missing/invalid photo_id"
        if _norm_path(e.get("src")) == _norm_path(e.get("dst")):
            return "src and dst are the same path"
    elif kind == "copy_export":
        part = e.get("part") if e.get("part") is not None else e.get("tmp")
        final = e.get("final") if e.get("final") is not None else e.get("dst")
        if not _nonempty_str(part):
            return "missing/invalid part"
        if not _nonempty_str(final):
            return "missing/invalid final"
        if _norm_path(part) == _norm_path(final):
            return "part and final are the same path"
    elif kind == "relink":
        if not _is_int(e.get("photo_id")) or e.get("photo_id") <= 0:
            return "missing/invalid photo_id"
        if not _nonempty_str(e.get("old_path")):
            return "missing/invalid old_path"
        if not _nonempty_str(e.get("new_path")):
            return "missing/invalid new_path"
        if _norm_path(e.get("old_path")) == _norm_path(e.get("new_path")):
            return "old_path and new_path are the same path"
    else:
        return "unknown kind"
    return None


def _validate_journal_op(op):
    """Journal structure/semantic validation BEFORE any file/DB action."""
    if not isinstance(op, dict):
        return "journal root is not an object"
    if not _nonempty_str(op.get("op_id")):
        return "missing/invalid op_id"
    kind = op.get("kind")
    if not isinstance(kind, str) or not kind:
        return "missing/invalid kind"
    if "entries" not in op or not isinstance(op.get("entries"), list):
        return "entries must be a list"
    if ("state" in op and op.get("state") is not None
            and not isinstance(op.get("state"), str)):
        return "state must be string"
    if ("meta" in op and op.get("meta") is not None
            and not isinstance(op.get("meta"), dict)):
        return "meta must be object"
    seen = set()
    for pos, e in enumerate(op["entries"]):
        err = _validate_entry(kind, e, pos, seen)
        if err:
            return "entry #%d: %s" % (pos, err)
    return None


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
    """按 §3.2.3-M 矩阵对一条 entry 做对账。返回 ('done'|'pending'|'nu', detail)。

    第三轮加固：任何删除 / 改名 / 移动 / 覆盖动作前，必须先通过
    `_file_owned()`（哈希 == 日志记录 + 文件身份 == entry 记录身份）。
    路径/文件名不是归属证明；无法证明归属一律返回 nu（needs_user）且不动文件。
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
        if dst_exists:
            dh = _sha(dst)
            if dh is None or not _hash_eq(dh, h):
                return "nu", "dst hash != record (target is someone else's file)"
            row_path = rdb.photo_by_path(dst)
            if row_path is not None:
                if not _hash_eq(row_path.get("file_hash"), h):
                    return "nu", "db row at dst has different hash"
                # DB 已有记录（path 已是 dst）→ 收尾
                if kind == "import_move" and src_exists:
                    sh = _sha(src)
                    if sh is not None and _hash_eq(sh, h):
                        ok, why = _safe_remove_src(src, dst, e, h)
                        if not ok:
                            if why.startswith("ownership"):
                                return "nu", why
                            return "pending", why
                return "done", "db already registered"
            # DB 无记录 → 需要受限 INSERT 补登记（条件：batch 存在等）
            if kind == "import_move" and src_exists:
                sh = _sha(src)
                if sh is not None and _hash_eq(sh, h):
                    # os.link 中间态（src 与 dst 同时存在）
                    try:
                        same = os.path.samefile(str(src), str(dst))
                    except OSError:
                        same = False
                    if not same:
                        return "nu", "src and dst both exist with different identities"
                    owned, why = _file_owned(src, e, ("src_identity",), h)
                    if not owned:
                        return "nu", "src ownership unproven (link intermediate): %s" % why
            if bid is None or not rdb.batch_exists(bid):
                return "nu", "batch missing for restricted INSERT"
            ok, new_id, reason = rdb.insert_photo(
                dst, h, sz if sz is not None else os.path.getsize(str(dst)),
                mt if mt is not None else os.path.getmtime(str(dst)),
                w, ht, bid)
            if not ok:
                return "nu", "restricted INSERT failed: %s" % reason
            # 回写日志 actual_photo_id（由调用方负责落盘）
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
        if tmp_exists and src_exists:
            # planned/verified 且 tmp 在 src 在 dst 不在 → 删 tmp 回滚（矩阵）
            # 删除前必须证明：src 仍与记录一致；tmp 哈希+身份属本次操作
            sh = _sha(src)
            if sh is None or not _hash_eq(sh, h):
                return "nu", "src exists but hash != record (external/new file); tmp preserved"
            si = e.get("src_identity")
            if si is not None:
                if not _identity_rec_ok(si) or not S.identity_matches(src, si):
                    return "nu", "src identity mismatch/external file; tmp preserved"
            owned, why = _file_owned(tmp, e, ("tmp_identity",), h)
            if not owned:
                return "nu", "tmp rollback refused: %s" % why
            if not S.identity_matches(tmp, e.get("tmp_identity")):
                return "nu", "tmp identity changed before delete"
            try:
                os.remove(str(tmp))
            except OSError as ex:
                return "nu", "tmp remove failed: %s" % ex
            return "done", "rolled back: tmp removed"
        if kind == "import_move" and state == "dst_ready" and src_exists and not tmp_exists:
            # dst 不在但 src 在（可能被用户动过）→ 不动文件
            return "nu", "dst missing while src exists"
        if not tmp_exists and not dst_exists and src_exists:
            # planned, src 在, tmp/dst 不在 → 文件未动 → 回滚（无副作用）
            return "done", "nothing happened; op closed"
        return "nu", "unknown state (dst=%s src=%s tmp=%s state=%s)" % (
            dst_exists, src_exists, tmp_exists, state)

    # ---------------- rename_batch ----------------
    if kind == "rename_batch":
        src = e.get("src")
        tmp = e.get("tmp")
        dst = e.get("dst")
        pid = e.get("photo_id")
        src_exists = _exists(src)
        tmp_exists = _exists(tmp) if tmp is not None else False
        dst_exists = _exists(dst)
        if dst_exists:
            dh = _sha(dst)
            if dh is None or not _hash_eq(dh, h):
                return "nu", "dst hash != record"
            if src_exists:
                # src 与 dst 同时存在（内容相同也无从判断哪份是目标）→ 交人工，不删不猜
                return "nu", "src and dst both exist (conflict; do not decide which to keep)"
            row = rdb.photo_by_id(pid) if pid is not None else None
            if row is None:
                return "nu", "photo_id missing in DB"
            if row.get("path") == dst:
                return "done", "db already at dst"
            if row.get("path") == src:
                if not _hash_eq(row.get("file_hash"), h):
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
            if src_exists:
                return "nu", "src and tmp both exist (conflict; do not guess)"
            owned, why = _file_owned(tmp, e, ("tmp_identity",), h)
            if not owned:
                return "nu", "rename tmp refused: %s" % why
            try:
                os.rename(str(tmp), str(dst))
            except FileExistsError:
                return "nu", "dst appeared while landing tmp"
            except OSError as ex:
                return "nu", "tmp->dst rename failed: %s" % ex
            e["state"] = "dst_renamed"
            return "pending", "tmp->dst landed, db update next"
        if src_exists:
            owned, why = _file_owned(src, e, ("src_identity",), h)
            if not owned:
                return "nu", "rename src refused: %s" % why
            try:
                os.rename(str(src), str(dst))
            except FileExistsError:
                return "nu", "dst exists (collision)"
            except OSError as ex:
                return "nu", "rename failed: %s" % ex
            e["state"] = "dst_renamed"
            return "pending", "renamed src->dst, db update next"
        return "nu", "rename_batch unknown state"

    # ---------------- copy_export ----------------
    if kind == "copy_export":
        part = e.get("part") if e.get("part") is not None else e.get("tmp")
        final = e.get("final") if e.get("final") is not None else e.get("dst")
        final_exists = _exists(final)
        part_exists = _exists(part)
        if final_exists:
            # final 必须证明是本操作文件（final_identity 或 part_identity：
            # part→final rename 保留身份），否则可能是用户后来放入的同名文件
            f_ok, f_why = _file_owned(
                final, e, ("final_identity", "part_identity"), h)
            if not f_ok:
                return "nu", "copy_export final unverifiable: %s" % f_why
            if part_exists:
                # final 已存在：part 并存时只允许清理同时满足「哈希匹配 +
                # 记录身份匹配」的本操作 part；外部替换/身份不明/哈希不符 → nu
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
            try:
                os.rename(str(part), str(final))
            except FileExistsError:
                return "nu", "final appeared while landing part"
            except OSError as ex:
                return "nu", "part->final rename failed: %s" % ex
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
            if not _hash_eq(row.get("file_hash"), h):
                return "nu", "db hash != record"
            n = rdb.update_path(pid, old, new, missing=0)
            if n != 1:
                return "nu", "update path old-value condition failed"
            return "done", "relink db path updated"
        return "nu", "db path is neither old nor new"

    return "nu", "unknown op kind: %r" % kind


_SKIP_STATES = ("done", "aborted", "rolled_back", "needs_user")


def _safe_remove_src(src, dst, entry, h):
    """import_move 补删 src：仅在哈希与身份都证明属于本次操作时才删。"""
    owned, why = _file_owned(src, entry, ("src_identity",), h)
    if not owned:
        return False, "ownership unproven: %s" % why
    try:
        os.remove(str(src))
        return True, ""
    except OSError as e:
        return False, "src delete failed: %s" % e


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

    收敛判定：
    - 只有「无日志 / 每条 entry 都 done|aborted|rolled_back」才是收敛
      （converged=True 且 ok=True）；
    - 任何 needs_user（日志损坏/结构非法 / 未知操作类型 / 状态未知 /
      hash 不符 / 冲突 / 归属无法证明 / 受限 INSERT 失败等）、仍有未完成
      entry、日志写回失败、日志删除失败、旧库缺最小列集 —— 都使
      converged=False、ok=False；
    - 结构/语义非法或需要人工的日志：保留现场（不改写/不删除日志、不动文件），
      且同一日志内其余 entry 不再继续处理；
    - 调用方（startup_gate）必须检查完全收敛 → 未收敛不得 T10 正常备份 /
      T11 Library / 迁移，保留 .forced_exit.marker 与保护备份。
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
        _unconverged(out, "旧库缺最小列集/表，recovery-mode 无法对账：%s" % e)
        notices.append(out["message"])
        return out
    except Exception as e:
        _unconverged(out, "recovery-mode 打开失败：%s" % e)
        notices.append(out["message"])
        return out
    try:
        files = sorted(f for f in jdir.glob("*.json")
                       if f.name != "_needs_attention.json" and ".corrupt-" not in f.name)
        for jf in files:
            try:
                op = json.loads(jf.read_text(encoding="utf-8"))
            except Exception as e:
                # 日志 JSON 损坏 → 改名留证（不删）、needs_user、不自动动文件；并判未收敛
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
                _unconverged(out, "日志 JSON 损坏，需人工处理：%s" % jf.name)
                continue
            if not isinstance(op, dict):
                # JSON 合法但根不是对象：保留现场（不改名/不改写/不删）
                it = {"op": jf.stem, "reason": "journal_invalid",
                      "detail": "journal root is not an object", "file": str(jf)}
                out["needs_user"].append(it)
                _append_attention(root, it)
                _unconverged(out, "日志结构/语义非法，需人工处理：%s" % jf.name)
                continue
            kind = op.get("kind")
            if kind not in KNOWN_OPS:
                # 未知操作类型：不改日志、不动任何文件 → needs_user + 未收敛
                it = {"op": op.get("op_id") if isinstance(op.get("op_id"), str) else jf.stem,
                      "reason": "unknown_kind", "kind": kind}
                out["needs_user"].append(it)
                _append_attention(root, it)
                _unconverged(out, "未知操作类型 %r（%s）需人工处理" % (kind, jf.name))
                continue
            err = _validate_journal_op(op)
            if err:
                # 结构/语义非法（entries 非 list/entry 非 dict/缺字段/类型错/
                # 语义非法）：保留现场（日志字节不变、不处理该日志任何 entry）
                it = {"op": op.get("op_id") if isinstance(op.get("op_id"), str) else jf.stem,
                      "reason": "journal_invalid", "detail": err, "file": str(jf)}
                out["needs_user"].append(it)
                _append_attention(root, it)
                _unconverged(out, "日志结构/语义非法，需人工处理：%s（%s）"
                             % (jf.name, err))
                continue
            entries = op["entries"]
            failed = False
            # 逐 entry 对账；pending 表示已推进事实（如 tmp→dst）→ 再跑一轮直到无进展
            for _round in range(8):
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
                        _unconverged(out, "entry 需人工处理（%s #%s）：%s"
                                     % (jf.name, e.get("idx", idx), detail))
                        failed = True
                        break
                if failed or not progressed:
                    break
            unfinished = [e for e in entries
                          if e.get("state") not in ("done", "aborted", "rolled_back")]
            if unfinished:
                _unconverged(out, "op %s 仍有 %d 条未完成" % (jf.name, len(unfinished)))
            if failed:
                # 保留现场：不改写/不删除日志文件，后续人工处理
                continue
            all_done = not unfinished
            # 写回日志（state / actual_photo_id）：失败不得当成成功，也不得删日志
            try:
                data = json.dumps(op, ensure_ascii=False).encode("utf-8")
                S.write_replace_atomic(jf, data)       # 唯一 tmp（独占创建）
            except Exception as e:
                _unconverged(out, "日志写回失败（%s）：%s" % (jf.name, e))
                continue
            if all_done:
                try:
                    os.remove(str(jf))                 # 全部 done → 删日志
                except FileNotFoundError:
                    pass
                except OSError as e:
                    _unconverged(out, "日志删除失败（%s）：%s" % (jf.name, e))
        if out["needs_user"]:
            notices.append("上次文件操作有 %d 项需要人工确认（见 _needs_attention.json）"
                           % len(out["needs_user"]))
        if not out["converged"]:
            notices.append("上次未完成操作对账未收敛：%s" % (out.get("message") or ""))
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
        notices.append("sidecar_dirty_json 解析失败，保留原值")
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
        notices.append("Sidecar dirty flush：%d 个目录成功，%d 个目录保留待下次"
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
        notices.append("迁移后 foreign_key_check 未完成：%s" % e)
        return None
    fa = latest.get("fk_after") or {}
    before_total = fa.get("total")
    if before_total is not None and summ["total"] != before_total:
        msg = ("迁移后外键检查结果与恢复时不同：恢复时 %s 条，现在 %d 条"
               % (before_total, summ["total"]))
        notices.append(msg)
        _append_attention(root, {"kind": "post_migration_fk_changed",
                                 "message": msg,
                                 "fk_before": fa, "fk_now": {
                                     "total": summ["total"],
                                     "by_table_parent": summ["by_table_parent"]}})
    return summ
