# -*- coding: utf-8 -*-
"""B1/B3 操作日志统一契约（ops_journal v2，V12 §3.2.1 B-1 / §3.2.3 / §3.8）。

职责：
- 统一日志字段、状态、文件身份记录规则与校验；
- 提供 B3 运行时写入 helper（原子创建/更新、身份记录、复制完成校验、
  重命名后新路径身份核验、完成/清理）；
- 供 B1 恢复读取端（db_reconcile）复用同一套校验与归属证明逻辑。

字段约定（详见 docs/b1/B1-B3-ops-journal-contract-2026-12-16.md）：
- 日志级：op_id, op_type, state, created_at, updated_at, entries；
  兼容旧字段 kind（op_type 别名，二者同时存在必须一致）。
- entry 级：
  - 路径：src, dst, tmp, part；旧别名 path→dst（import/rename）、
    final→dst（copy_export）。
  - expected_hash（64 位 hex sha256）；旧别名 hash / file_hash。
  - 身份（由真实文件 stat 得到）：src_identity, tmp_identity,
    part_identity, final_identity（旧别名 dst_identity）。
- 所有身份字段对应“真实文件对象”（卷序列号 + file_index + created_ns）；
  临时文件必须独占创建后 fstat 取身份；重命名后必须读取新路径身份并确认
  与预期对象一致，不能直接照抄旧路径身份。
- 日志更新：同一目录唯一临时文件 → 完整写入 + fsync → 原子落定，
  保证崩溃后只有完整旧版或完整新版，不出现半截/矛盾日志。
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import db_safety as S

CONTRACT_VERSION = 2

OP_TYPES = ("import_move", "import_copy", "copy_export", "rename_batch", "relink")
TERMINAL_ENTRY_STATES = ("done", "aborted", "rolled_back")
HASH_FIELDS = ("expected_hash", "hash", "file_hash")
IDENTITY_FIELDS = ("src_identity", "tmp_identity", "part_identity",
                   "final_identity", "dst_identity")

ENTRY_STATES = frozenset({
    "planned", "running", "verified",
    "tmp_created", "tmp_ready", "part_created", "part_ready",
    "dst_ready", "src_deleted", "db_done", "db_updated",
    "tmp_renamed", "dst_renamed", "files_done",
    "done", "completed", "aborted", "rolled_back", "needs_user",
})
OP_STATES = frozenset({
    "planned", "running", "verified", "files_done", "db_done",
    "dst_ready", "done", "completed", "aborted", "rolled_back", "needs_user",
})

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_DB_HASH_RE = re.compile(r"^(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})$")
_OP_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


class JournalError(Exception):
    """操作日志写入/契约错误。"""


class IdentityError(JournalError):
    """文件身份无法读取、记录或与预期对象不一致。"""


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def nonempty_str(v) -> bool:
    return isinstance(v, str) and bool(v.strip())


def norm_path(p) -> str:
    if not isinstance(p, str):
        return ""
    return p.replace("\\", "/").rstrip("/").lower()


def valid_hash(h) -> bool:
    return isinstance(h, str) and _SHA256_RE.match(h) is not None


def valid_db_hash(h) -> bool:
    """DB photos.file_hash 指纹校验：兼容 media.file_hash 的 SHA1(40hex)
    与历史/合成数据的 sha256(64hex)；不接受空值/空白/其它长度/垃圾字符。"""
    return (isinstance(h, str) and h.strip() != ""
            and _DB_HASH_RE.match(h.strip()) is not None)


def hash_eq(a, b) -> bool:
    return isinstance(a, str) and isinstance(b, str) and a.lower() == b.lower()


def identity_rec_ok(ident) -> bool:
    if not isinstance(ident, dict):
        return False
    vs = ident.get("volume_serial")
    fi = ident.get("file_index")
    if not is_int(vs) or not is_int(fi):
        return False
    if "created_ns" in ident and ident.get("created_ns") is not None:
        if not is_int(ident.get("created_ns")):
            return False
    return True


def resolve_op_type(op):
    """返回 (op_type|None, error|None)。兼容旧字段 kind（与新 op_type 同时存在须一致）。"""
    vals = []
    if "op_type" in op and op.get("op_type") is not None:
        v = op.get("op_type")
        if not nonempty_str(v):
            return None, "op_type must be non-empty string"
        vals.append(v)
    if "kind" in op and op.get("kind") is not None:
        v = op.get("kind")
        if not nonempty_str(v):
            return None, "kind must be non-empty string"
        vals.append(v)
    if not vals:
        return None, "missing op_type"
    if len(set(vals)) > 1:
        return None, "conflicting op_type/kind"
    return vals[0], None


def entry_db_hash(e):
    """DB photos.file_hash 期望值：db_file_hash（trim 后）优先，缺省时回退
    expected_hash（旧日志/既有契约测试兼容）。"""
    v = e.get("db_file_hash")
    if isinstance(v, str) and v.strip():
        return v.strip()
    h, _err = entry_hash(e)
    return h


def entry_hash(e):
    """返回 (lower_hash|None, error|None)；expected_hash 优先，兼容 hash/file_hash。"""
    vals = []
    for k in HASH_FIELDS:
        if k in e and e.get(k) is not None:
            v = e.get(k)
            if not valid_hash(v):
                return None, "%s must be 64 hex sha256" % k
            vals.append(v.lower())
    if not vals:
        return None, "missing expected_hash"
    if len(set(vals)) > 1:
        return None, "conflicting expected_hash/hash/file_hash"
    return vals[0], None


def _path_field(e, keys, label):
    vals = []
    for k in keys:
        if k in e and e.get(k) is not None:
            v = e.get(k)
            if not nonempty_str(v):
                return None, "%s must be non-empty string" % k
            vals.append((k, v))
    if not vals:
        return None, "missing %s" % label
    if len(vals) > 1 and len({norm_path(v) for _, v in vals}) > 1:
        return None, "conflicting %s fields" % label
    return vals[0][1], None


def entry_dst(e):
    return _path_field(e, ("dst", "path"), "dst")


def entry_final(e):
    return _path_field(e, ("dst", "final"), "dst/final")


def entry_part(e):
    return _path_field(e, ("part", "tmp"), "part")


def entry_src(e):
    return _path_field(e, ("src",), "src")


def _optional_identity_err(e, key):
    if key not in e or e.get(key) is None:
        return None
    if not identity_rec_ok(e.get(key)):
        return ("%s must be an identity object "
                "(volume_serial/file_index[/created_ns])" % key)
    return None


def validate_entry(op_type, e, pos, seen_idx):
    """校验单条 entry；返回错误字符串或 None。终态 entry 仅做最小校验（兼容旧日志）。"""
    if not isinstance(e, dict):
        return "entry #%d is not an object (%s)" % (pos, type(e).__name__)
    if "idx" not in e:
        return "missing idx"
    if not is_int(e["idx"]) or e["idx"] < 0:
        return "idx must be int >= 0"
    if e["idx"] in seen_idx:
        return "duplicate idx %r" % (e["idx"],)
    seen_idx.add(e["idx"])
    st = e.get("state")
    if not isinstance(st, str) or st not in ENTRY_STATES:
        return "missing/invalid state"
    if "created_at" in e and e.get("created_at") is not None \
            and not nonempty_str(e.get("created_at")):
        return "created_at must be non-empty string"
    if "updated_at" in e and e.get("updated_at") is not None \
            and not nonempty_str(e.get("updated_at")):
        return "updated_at must be non-empty string"
    if st in TERMINAL_ENTRY_STATES:
        # 已完成/已回滚/已终止的历史 entry：不处理、不做文件操作；
        # 仅要求 dict/idx/state，其余旧字段缺失不阻断兼容清理。
        return None
    h, herr = entry_hash(e)
    if herr:
        return herr
    if "db_file_hash" in e and e.get("db_file_hash") is not None:
        v = e.get("db_file_hash")
        if not isinstance(v, str) or not v.strip():
            return "db_file_hash must be non-empty string"
        if not valid_db_hash(v):
            return "db_file_hash must be 40 or 64 hex chars"
    if "mtime" in e and e.get("mtime") is not None and not is_num(e["mtime"]):
        return "mtime must be number"
    for f in ("size", "width", "height"):
        if f in e and e.get(f) is not None:
            if not is_int(e[f]) or e[f] < 0:
                return "%s must be non-negative int" % f
    if "photo_id" in e and e.get("photo_id") is not None:
        if not is_int(e["photo_id"]) or e["photo_id"] <= 0:
            return "photo_id must be positive int"
    if "main_photo_id" in e and e.get("main_photo_id") is not None:
        if not is_int(e["main_photo_id"]) or e["main_photo_id"] <= 0:
            return "main_photo_id must be positive int"
    for k in IDENTITY_FIELDS:
        err = _optional_identity_err(e, k)
        if err:
            return err
    if op_type in ("import_move", "import_copy"):
        src, serr = entry_src(e)
        if serr:
            return "missing/invalid src"
        dst, derr = entry_dst(e)
        if derr:
            return "missing/invalid dst"
        if norm_path(src) == norm_path(dst):
            return "src and dst are the same path"
        if "tmp" in e and e.get("tmp") is not None and not nonempty_str(e.get("tmp")):
            return "tmp must be non-empty string or null"
        if not is_int(e.get("batch_id")) or e.get("batch_id") <= 0:
            return "missing/invalid batch_id"
    elif op_type == "rename_batch":
        src, serr = entry_src(e)
        if serr:
            return "missing/invalid src"
        dst, derr = entry_dst(e)
        if derr:
            return "missing/invalid dst"
        if norm_path(src) == norm_path(dst):
            return "src and dst are the same path"
        if "tmp" in e and e.get("tmp") is not None and not nonempty_str(e.get("tmp")):
            return "tmp must be non-empty string or null"
        # photo_id: 照片行必填正整数；同名成对附属文件（配对的 RAW 等）
        # 无独立 DB 行，允许 photo_id=null（字段仍必须存在）
        if "photo_id" not in e:
            return "missing photo_id"
        if e.get("photo_id") is not None and (
                not is_int(e.get("photo_id")) or e.get("photo_id") <= 0):
            return "photo_id must be positive int or null"
    elif op_type == "copy_export":
        part, perr = entry_part(e)
        if perr:
            return "missing/invalid part"
        final, ferr = entry_final(e)
        if ferr:
            return "missing/invalid final"
        if norm_path(part) == norm_path(final):
            return "part and final are the same path"
        if "src" in e and e.get("src") is not None and not nonempty_str(e.get("src")):
            return "src must be non-empty string or null"
    elif op_type == "relink":
        if not is_int(e.get("photo_id")) or e.get("photo_id") <= 0:
            return "missing/invalid photo_id"
        if not nonempty_str(e.get("old_path")):
            return "missing/invalid old_path"
        if not nonempty_str(e.get("new_path")):
            return "missing/invalid new_path"
        if norm_path(e.get("old_path")) == norm_path(e.get("new_path")):
            return "old_path and new_path are the same path"
    else:
        return "unknown op_type"
    return None


def validate_journal_op(op):
    """在 B1/B3 任何文件或 DB 动作前校验日志结构与语义；返回错误串或 None。"""
    if not isinstance(op, dict):
        return "journal root is not an object"
    if not nonempty_str(op.get("op_id")):
        return "missing/invalid op_id"
    if not _OP_ID_RE.match(op.get("op_id")):
        return "invalid op_id characters"
    op_type, terr = resolve_op_type(op)
    if terr:
        return terr
    if op_type not in OP_TYPES:
        return "unknown op_type %r" % (op_type,)
    if "contract_version" in op and op.get("contract_version") is not None:
        if not is_int(op.get("contract_version")) or op["contract_version"] < 1:
            return "contract_version must be positive int"
    if "state" in op and op.get("state") is not None:
        st = op.get("state")
        if not isinstance(st, str) or st not in OP_STATES:
            return "missing/invalid state"
    for ts in ("created_at", "updated_at"):
        if ts in op and op.get(ts) is not None and not nonempty_str(op.get(ts)):
            return "%s must be non-empty string" % ts
    if "meta" in op and op.get("meta") is not None and not isinstance(op.get("meta"), dict):
        return "meta must be object"
    if "entries" not in op or not isinstance(op.get("entries"), list):
        return "entries must be a list"
    seen = set()
    for pos, e in enumerate(op["entries"]):
        err = validate_entry(op_type, e, pos, seen)
        if err:
            return "entry #%d: %s" % (pos, err)
    return None


def file_owned(path, entry, identity_keys, expected_hash):
    """证明路径上的文件属于当前操作（存在 + 哈希 + 记录身份匹配）。

    路径/文件名本身不构成归属证明。返回 (owned, reason)。
    """
    if path is None or not nonempty_str(str(path)):
        return False, "path missing"
    if not os.path.exists(str(path)):
        return False, "file missing"
    if not valid_hash(expected_hash):
        return False, "journal hash missing/invalid"
    try:
        actual = S.sha256_file(path)
    except OSError:
        return False, "cannot read/hash file"
    if not hash_eq(actual, expected_hash):
        return False, "hash != journal record"
    recs = []
    bad = []
    for k in identity_keys:
        if k in entry and entry.get(k) is not None:
            v = entry.get(k)
            if not identity_rec_ok(v):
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


# ================================================================ writer (B3)
def journal_dir(root) -> Path:
    p = Path(root) / "ops_journal"
    p.mkdir(parents=True, exist_ok=True)
    return p


def journal_path(root, op_id) -> Path:
    if not isinstance(op_id, str) or not _OP_ID_RE.match(op_id):
        raise JournalError("invalid op_id: %r" % (op_id,))
    return Path(root) / "ops_journal" / (op_id + ".json")


def new_op_id(op_type: str) -> str:
    if op_type not in OP_TYPES:
        raise JournalError("unknown op_type: %r" % (op_type,))
    return "%s-%s-%s" % (op_type.replace("_", "-"),
                         time.strftime("%Y%m%d-%H%M%S"),
                         uuid.uuid4().hex[:8])


def _dumps(op) -> bytes:
    return json.dumps(op, ensure_ascii=False, sort_keys=True).encode("utf-8")


def create_operation(root, op_type, entries, *, op_id=None,
                     state="planned") -> dict:
    """创建并持久化新操作日志（独占创建目标日志，不覆盖已有文件）。

    entries 必须已包含路径与 expected_hash（新日志契约）；身份字段允许在
    后续阶段由 record_* helper 记录（禁止伪造）。
    """
    if op_type not in OP_TYPES:
        raise JournalError("unknown op_type: %r" % (op_type,))
    if state not in OP_STATES:
        raise JournalError("invalid op state: %r" % (state,))
    if not isinstance(entries, list) or not entries:
        raise JournalError("entries must be non-empty list")
    ts = now_iso()
    norm_entries = []
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            raise JournalError("entry #%d must be object" % i)
        ee = dict(e)
        ee.setdefault("idx", i)
        ee.setdefault("state", "planned")
        norm_entries.append(ee)
    op = {
        "contract_version": CONTRACT_VERSION,
        "op_id": op_id or new_op_id(op_type),
        "op_type": op_type,
        "state": state,
        "created_at": ts,
        "updated_at": ts,
        "entries": norm_entries,
    }
    err = validate_journal_op(op)
    if err:
        raise JournalError("invalid journal contract: %s" % err)
    path = journal_path(root, op["op_id"])
    try:
        S.write_new_atomic(path, _dumps(op))
    except Exception as e:
        raise JournalError("journal create failed: %s" % e) from e
    return op


def load_operation(root, op_id) -> dict:
    path = journal_path(root, op_id)
    try:
        op = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        raise JournalError("journal read failed: %s" % e) from e
    err = validate_journal_op(op)
    if err:
        raise JournalError("invalid journal contract: %s" % err)
    return op


def save_operation(root, op, *, touch=True) -> dict:
    """原子更新日志（唯一 tmp + fsync + os.replace 自己的日志文件）。"""
    if not isinstance(op, dict):
        raise JournalError("op must be object")
    if touch:
        op["updated_at"] = now_iso()
    err = validate_journal_op(op)
    if err:
        raise JournalError("invalid journal contract: %s" % err)
    path = journal_path(root, op["op_id"])
    if not path.exists():
        raise JournalError("journal does not exist: %s" % path)
    try:
        S.write_replace_atomic(path, _dumps(op))
    except Exception as e:
        raise JournalError("journal update failed: %s" % e) from e
    return op


def _entry(op, idx):
    for e in op.get("entries", []):
        if e.get("idx") == idx:
            return e
    raise JournalError("entry idx %r not found" % (idx,))


def entry_exists(op, idx) -> bool:
    return any(e.get("idx") == idx for e in op.get("entries", []))


def set_op_state(root, op, state) -> dict:
    if state not in OP_STATES:
        raise JournalError("invalid op state: %r" % (state,))
    op["state"] = state
    return save_operation(root, op)


def start_operation(root, op) -> dict:
    """op 状态 planned → running（开始文件/DB 动作前持久化）。"""
    if op.get("state") not in ("planned", "running"):
        raise JournalError("cannot start operation from state %r" % (op.get("state"),))
    op["state"] = "running"
    return save_operation(root, op)


def set_entry_state(root, op, idx, state, *, save=True) -> dict:
    if state not in ENTRY_STATES:
        raise JournalError("invalid entry state: %r" % (state,))
    e = _entry(op, idx)
    e["state"] = state
    e["updated_at"] = now_iso()
    if save:
        save_operation(root, op)
    return e


def require_identity(path) -> dict:
    """读取真实文件对象身份；无法读取/结构不合法 → IdentityError（不得伪造）。"""
    ident = S.current_identity(path)
    if not identity_rec_ok(ident):
        raise IdentityError("cannot read file identity: %s" % path)
    return ident


def record_src_identity(root, op, idx, *, verify_hash=True) -> dict:
    """锁内复验 src 身份/内容后持久化 src_identity（state planned/running → verified）。"""
    e = _entry(op, idx)
    src = e.get("src")
    if not nonempty_str(src):
        raise IdentityError("entry has no src path")
    if not os.path.isfile(str(src)):
        raise IdentityError("src missing: %s" % src)
    ident = require_identity(src)
    if verify_hash:
        h, herr = entry_hash(e)
        if herr:
            raise IdentityError(herr)
        try:
            actual = S.sha256_file(src)
        except OSError as ex:
            raise IdentityError("cannot hash src: %s" % ex) from ex
        if not hash_eq(actual, h):
            raise IdentityError("src hash != expected_hash (source changed)")
    e["src_identity"] = ident
    if e.get("state") in ("planned", "running"):
        e["state"] = "verified"
    e["updated_at"] = now_iso()
    save_operation(root, op)
    return ident


def exclusive_create_temp(tmp_path):
    """独占创建临时文件（O_CREAT|O_EXCL|O_WRONLY|O_BINARY）并返回 (fd, identity)。"""
    p = Path(tmp_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    flags = (os.O_CREAT | os.O_EXCL | os.O_WRONLY
             | getattr(os, "O_BINARY", 0))
    try:
        fd = os.open(str(p), flags, 0o600)
    except FileExistsError as e:
        raise JournalError("temp already exists (not created by this op): %s" % p) from e
    except OSError as e:
        raise JournalError("cannot create temp %s: %s" % (p, e)) from e
    try:
        ident = S._identity_from_stat(os.fstat(fd))
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise IdentityError("cannot read fstat identity for temp: %s" % p)
    if not identity_rec_ok(ident):
        try:
            os.close(fd)
        except OSError:
            pass
        raise IdentityError("invalid fstat identity for temp: %s" % p)
    return fd, ident


def record_file_identity(root, op, idx, path, field, *,
                         expected_identity=None, path_field=None) -> dict:
    """读取真实路径身份并持久化到 entry[field]（可同时写 path_field）。

    - tmp_identity/part_identity 必须由本次操作独占创建后记录，且必须传入
      独占创建时 fstat 得到的 expected_identity（不允许仅凭路径记录身份）。
    - final_identity 必须由 verify_and_record_final() 在重命名/落定后核验写入。
    - 读取失败/不一致一律抛 IdentityError，不写入伪造或旧身份。
    """
    if field not in IDENTITY_FIELDS:
        raise JournalError("invalid identity field: %r" % (field,))
    if field == "final_identity":
        raise IdentityError("final_identity must be recorded via verify_and_record_final")
    if field in ("tmp_identity", "part_identity"):
        if expected_identity is None:
            raise IdentityError(
                "%s requires expected_identity from exclusive temp creation" % field)
        if not identity_rec_ok(expected_identity):
            raise IdentityError("expected_identity invalid for %s" % field)
    e = _entry(op, idx)
    ident = require_identity(path)
    if expected_identity is not None:
        if not identity_rec_ok(expected_identity) or not S.identity_equal(ident, expected_identity):
            raise IdentityError(
                "%s mismatch at %s (new path is not expected file object)" % (field, path))
    if path_field:
        e[path_field] = str(path)
    e[field] = ident
    e["updated_at"] = now_iso()
    save_operation(root, op)
    return ident


def create_temp_and_record(root, op, idx, tmp_path, field, *,
                           path_field=None):
    """独占创建临时文件 → fstat 身份 → 立即持久化身份字段 → 返回 (fd, identity)。

    调用方在身份字段落盘后，才通过返回的 fd 写入/复制内容；任何身份记录失败
    都不返回 fd（关闭并只按身份清理自有临时文件），不继续文件操作。
    """
    if field not in ("tmp_identity", "part_identity"):
        raise JournalError("field must be tmp_identity or part_identity")
    fd, ident = exclusive_create_temp(tmp_path)
    try:
        record_file_identity(root, op, idx, tmp_path, field,
                             expected_identity=ident,
                             path_field=path_field)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            S._discard_own_tmp(Path(tmp_path), ident)
        except Exception:
            pass
        raise
    return fd, ident


def verify_copy_complete(root, op, idx, path, *, identity_field,
                         state=None) -> dict:
    """复制完成校验：size/hash == expected_hash 且文件身份仍 == 记录身份。"""
    e = _entry(op, idx)
    if not os.path.isfile(str(path)):
        raise IdentityError("copied file missing: %s" % path)
    h, herr = entry_hash(e)
    if herr:
        raise IdentityError(herr)
    try:
        actual = S.sha256_file(path)
    except OSError as ex:
        raise IdentityError("cannot hash copied file: %s" % ex) from ex
    if not hash_eq(actual, h):
        raise IdentityError("copied file hash != expected_hash")
    ident = e.get(identity_field)
    if not identity_rec_ok(ident):
        raise IdentityError("recorded %s missing; cannot verify copy" % identity_field)
    if not S.identity_matches(path, ident):
        raise IdentityError("copied file identity changed (external modification)")
    if state is not None:
        if state not in ENTRY_STATES:
            raise JournalError("invalid entry state: %r" % (state,))
        e["state"] = state
    e["updated_at"] = now_iso()
    save_operation(root, op)
    return {"hash": actual, "identity": ident}


def verify_and_record_final(root, op, idx, dst_path, *,
                            expected_identity, state=None) -> dict:
    """重命名/落定后读取新路径身份：必须等于预期文件对象且内容 hash 匹配。

    expected_identity 必填（来自 tmp_identity/part_identity/src_identity）；
    最终路径身份总是从 dst_path 真实 stat 读取并比对，不照抄旧路径身份。
    """
    if expected_identity is None or not identity_rec_ok(expected_identity):
        raise IdentityError("verify_and_record_final requires valid expected_identity")
    e = _entry(op, idx)
    if not os.path.isfile(str(dst_path)):
        raise IdentityError("final path missing: %s" % dst_path)
    h, herr = entry_hash(e)
    if herr:
        raise IdentityError(herr)
    try:
        actual_hash = S.sha256_file(dst_path)
    except OSError as ex:
        raise IdentityError("cannot hash final path: %s" % ex) from ex
    if not hash_eq(actual_hash, h):
        raise IdentityError("final path hash != expected_hash")
    actual = require_identity(dst_path)
    if not S.identity_equal(actual, expected_identity):
        raise IdentityError("final path is not expected file object (identity mismatch)")
    e["final_identity"] = actual
    if state is not None:
        if state not in ENTRY_STATES:
            raise JournalError("invalid entry state: %r" % (state,))
        e["state"] = state
    e["updated_at"] = now_iso()
    save_operation(root, op)
    return actual


def rename_file_verified(root, op, idx, src_path, dst_path, *,
                         expected_identity, state) -> dict:
    """无覆盖重命名 + 新路径身份/内容核验 + 持久化 final_identity/state。

    只允许目标不存在（os.rename 无覆盖；已存在 → JournalError，不删不动）。
    """
    if os.path.exists(str(dst_path)):
        raise JournalError("destination exists (no overwrite): %s" % dst_path)
    ident = require_identity(src_path)
    if not identity_rec_ok(expected_identity) or not S.identity_equal(ident, expected_identity):
        raise IdentityError("source path identity != expected file object")
    try:
        os.rename(str(src_path), str(dst_path))
    except FileExistsError as e:
        raise JournalError("destination exists (no overwrite): %s" % dst_path) from e
    except OSError as e:
        raise JournalError("rename failed: %s" % e) from e
    # NTFS tunneling 可能改写新路径 created_ns；恢复记录创建时刻后再核身份
    S.restore_created_time(dst_path, (expected_identity or {}).get("created_ns"))
    return verify_and_record_final(root, op, idx, dst_path,
                                   expected_identity=expected_identity,
                                   state=state)


def delete_verified_source(root, op, idx, src_path, dst_path) -> None:
    """import_move 复制落定/DB 写入后删除源文件。

    删除前同时确认：目标已安全落定且真实身份 == final_identity、目标 hash
    == expected_hash；源文件存在且 hash == expected_hash、真实身份 ==
    src_identity。任一无法证明 → IdentityError（保留源文件，不删除）。
    删除失败 → JournalError（不把失败伪装成成功）。成功后持久化
    state=src_deleted（若 saving 失败，由调用方/恢复矩阵继续对账）。
    """
    e = _entry(op, idx)
    h, herr = entry_hash(e)
    if herr:
        raise IdentityError(herr)
    fident = e.get("final_identity")
    if not identity_rec_ok(fident):
        raise IdentityError("destination final_identity missing; refuse source delete")
    if not os.path.isfile(str(dst_path)):
        raise IdentityError("destination missing; refuse source delete")
    if not S.identity_matches(dst_path, fident):
        raise IdentityError("destination identity mismatch; refuse source delete")
    try:
        if not hash_eq(S.sha256_file(dst_path), h):
            raise IdentityError("destination hash mismatch; refuse source delete")
    except OSError as ex:
        raise IdentityError("cannot hash destination: %s" % ex) from ex
    owned, why = file_owned(src_path, e, ("src_identity",), h)
    if not owned:
        raise IdentityError("source not verifiably ours; refuse delete: %s" % why)
    try:
        os.remove(str(src_path))
    except OSError as ex:
        raise JournalError("source delete failed: %s" % ex) from ex
    e["state"] = "src_deleted"
    e["updated_at"] = now_iso()
    save_operation(root, op)


def all_entries_terminal(op) -> bool:
    entries = op.get("entries") or []
    return bool(entries) and all(e.get("state") in TERMINAL_ENTRY_STATES
                                 for e in entries)


def finish_operation(root, op) -> dict:
    """所有 entry 终态后持久化 op 终态（done→completed / rolled_back / aborted）。"""
    if not all_entries_terminal(op):
        raise JournalError("cannot finish operation: unfinished entries")
    states = [e.get("state") for e in op.get("entries") or []]
    if all(s == "done" for s in states):
        op["state"] = "completed"
    elif any(s == "rolled_back" for s in states):
        op["state"] = "rolled_back"
    else:
        op["state"] = "aborted"
    return save_operation(root, op)


def delete_completed_journal(root, op_id) -> None:
    """只删除已终态日志（所有 entry done/aborted/rolled_back 且 op 已终态）。"""
    path = journal_path(root, op_id)
    if not path.is_file():
        raise JournalError("journal missing: %s" % path)
    op = load_operation(root, op_id)
    if not all_entries_terminal(op):
        raise JournalError("refuse to delete journal with unfinished entries")
    if op.get("state") not in ("completed", "aborted", "rolled_back"):
        raise JournalError("refuse to delete journal before op terminal state")
    try:
        os.remove(str(path))
    except OSError as e:
        raise JournalError("journal delete failed: %s" % e) from e
