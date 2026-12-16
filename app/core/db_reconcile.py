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
    """按 §3.2.3-M 矩阵对一条 entry 做对账。返回 ('done'|'pending'|'nu', detail)。"""
    state = e.get("state") or e.get("status") or "planned"
    h = _ehash(e)

    # ---------------- import_move / import_copy ----------------
    if kind in ("import_move", "import_copy"):
        src = e.get("src")
        tmp = e.get("tmp")
        dst = e.get("dst") or e.get("path")
        w = e.get("width")
        ht = e.get("height")
        sz = e.get("size")
        mt = e.get("mtime")
        bid = e.get("batch_id")
        dst_exists = _exists(dst)
        src_exists = _exists(src)
        tmp_exists = _exists(tmp)
        if dst_exists:
            dh = _sha(dst)
            if h and dh != h:
                return "nu", "dst hash != record (target is someone else's file)"
            row_path = rdb.photo_by_path(dst)
            if row_path is not None:
                if row_path.get("file_hash") != h:
                    return "nu", "db row at dst has different hash"
                # DB 已有记录（path 已是 dst）→ 收尾
                if kind == "import_move":
                    pid = e.get("photo_id") or row_path.get("id")
                    if src_exists and _sha(src) == h:
                        if not _safe_remove_src(src, dst):
                            return "pending", "src delete failed"
                return "done", "db already registered"
            # DB 无记录 → 需要受限 INSERT 补登记（条件：batch 存在等）
            if not h:
                return "nu", "missing hash in journal"
            # os.link 中间态（src 与 dst 同时在）
            if kind == "import_move" and src_exists and _sha(src) == h:
                try:
                    same = os.path.samefile(str(src), str(dst))
                except OSError:
                    same = False
                if not same:
                    return "nu", "src and dst both exist with different identities"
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
            if kind == "import_move":
                if src_exists and _sha(src) == h:
                    if not _safe_remove_src(src, dst):
                        return "pending", "src delete failed after insert"
            return "done", "inserted photo id=%s" % new_id
        # dst 不存在
        if tmp_exists and src_exists:
            # planned/verified 且 tmp 在 src 在 dst 不在 → 删 tmp 回滚（矩阵）
            try:
                os.remove(str(tmp))
            except OSError as ex:
                return "nu", "tmp remove failed: %s" % ex
            return "done", "rolled back: tmp removed"
        if kind == "import_move" and state == "dst_ready" and src_exists and not _exists(tmp):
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
        tmp_exists = _exists(tmp)
        dst_exists = _exists(dst)
        if dst_exists:
            dh = _sha(dst)
            if h and dh != h:
                return "nu", "dst hash != record"
            if _exists(src):
                # src 与 dst 同时存在（内容相同也无从判断哪份是目标）→ 交人工，不删不猜
                return "nu", "src and dst both exist (conflict; do not decide which to keep)"
            row = rdb.photo_by_id(pid) if pid is not None else None
            if row is None:
                return "nu", "photo_id missing in DB"
            if row.get("path") == dst:
                return "done", "db already at dst"
            if row.get("path") == src:
                if not h or row.get("file_hash") != h:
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
            th = _sha(tmp)
            if h and th != h:
                return "nu", "tmp hash != record"
            try:
                os.rename(str(tmp), str(dst))
            except FileExistsError:
                return "nu", "dst appeared while landing tmp"
            except OSError as ex:
                return "nu", "tmp->dst rename failed: %s" % ex
            e["state"] = "dst_renamed"
            return "pending", "tmp->dst landed, db update next"
        if src_exists and not tmp_exists:
            sh = _sha(src)
            if h and sh != h:
                return "nu", "src hash != record (modified externally)"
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
        part = e.get("part") or e.get("tmp")
        final = e.get("final") or e.get("dst")
        if _exists(final):
            fh = _sha(final)
            if h and fh != h:
                return "nu", "final hash != record (do not touch)"
            if _exists(part):
                try:
                    os.remove(str(part))
                except OSError:
                    pass
            return "done", "export already landed"
        if _exists(part):
            ph = _sha(part)
            if h and ph == h:
                try:
                    os.rename(str(part), str(final))
                except OSError as ex:
                    return "nu", "part->final rename failed: %s" % ex
                return "done", "part landed to final"
            try:
                os.remove(str(part))
            except OSError:
                pass
            return "done", "bad part removed (rollback)"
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
        if h and nh != h:
            return "nu", "new_path hash differs (by-name relink not allowed in recovery-mode)"
        if row.get("path") == new:
            return "done", "db already at new path"
        if row.get("path") == old:
            if h and row.get("file_hash") != h:
                return "nu", "db hash != record"
            n = rdb.update_path(pid, old, new, missing=0)
            if n != 1:
                return "nu", "update path old-value condition failed"
            return "done", "relink db path updated"
        return "nu", "db path is neither old nor new"

    return "nu", "unknown op kind: %r" % kind


def _safe_remove_src(src, dst):
    """import_move 补删 src：只当 src 与 dst 内容一致（hash 相等已由调用方核）才删。"""
    try:
        os.remove(str(src))
        return True
    except OSError:
        return False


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

    收敛判定（P0 整改）：
    - 只有「无日志 / 每条 entry 都 done|aborted|rolled_back」才是收敛
      （converged=True 且 ok=True）；
    - 任何 needs_user（日志损坏 / 未知操作类型 / 状态未知 / hash 不符 / 冲突 /
      受限 INSERT 失败等）、仍有未完成 entry、日志写回失败、日志删除失败、
      旧库缺最小列集 —— 都使 converged=False、ok=False；
    - 调用方（startup_gate）必须检查 converged（不能只看 ok）→ 未收敛不得
      T10 正常备份 / T11 Library / 迁移，保留 .forced_exit.marker 与保护备份。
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
                if not isinstance(op, dict) or not isinstance(op.get("entries"), list):
                    raise ValueError("journal structure invalid")
            except Exception as e:
                # 日志损坏 → 改名留证（不删）、needs_user、不自动动文件；并判未收敛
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
            kind = op.get("kind")
            entries = op.get("entries") or []
            if kind not in KNOWN_OPS:
                # 未知操作类型：不改日志、不动任何文件 → needs_user + 未收敛
                it = {"op": op.get("op_id") or jf.stem, "reason": "unknown_kind",
                      "kind": kind}
                out["needs_user"].append(it)
                _append_attention(root, it)
                _unconverged(out, "未知操作类型 %r（%s）需人工处理" % (kind, jf.name))
                continue
            # 逐 entry 对账；pending 表示已推进事实（如 tmp→dst）→ 再跑一轮直到无进展
            for _round in range(8):
                progressed = False
                for idx, e in enumerate(entries):
                    if e.get("state") in ("done", "aborted", "rolled_back",
                                          "needs_user"):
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
                        it = {"op": op.get("op_id") or op.get("id") or jf.stem,
                              "idx": e.get("idx", idx), "reason": detail,
                              "src": e.get("src"), "dst": e.get("dst"),
                              "photo_id": e.get("photo_id")}
                        out["needs_user"].append(it)
                        _append_attention(root, it)
                        _unconverged(out, "entry 需人工处理（%s #%s）：%s"
                                     % (jf.name, e.get("idx", idx), detail))
                if not progressed:
                    break
            unfinished = [e for e in entries
                          if e.get("state") not in ("done", "aborted", "rolled_back")]
            if unfinished:
                _unconverged(out, "op %s 仍有 %d 条未完成" % (jf.name, len(unfinished)))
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
