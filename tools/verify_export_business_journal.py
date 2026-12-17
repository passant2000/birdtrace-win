# -*- coding: utf-8 -*-
"""第五轮验证：copy_export / rename_batch 真实业务入口接入 ops_journal v2。

通过真实 exporter.execute_plan(..., lib=lib) / apply_rename_to_db(lib, done)
及导出 worker 取消路径验证：
- copy_export 成功（命名/冲突编号/RAW+JPG 成对 + 完整日志字段/身份/清理）
- copy_export 中断（自有 part 清理/不落目标）
- copy_export part 复制完成后崩溃（SystemExit）→ B1 恢复落定 + 重复恢复幂等
- 目标文件被外部占用 → 不覆盖、needs_user 保留现场、B1 阻止后续恢复
- 日志写入失败（create）→ 不执行复制
- rename_batch 成功（文件+DB 逐条旧值条件更新、日志清理）
- 两阶段 rename_batch 中途崩溃（phase1 tmp_identity 已落盘）→ B1 恢复完成换名+DB
- DB 更新失败 / 旧值不匹配 → 不标记 done、不覆盖已变更 DB 记录、日志保留
- 改名文件成功后未 apply DB 崩溃 → B1 恢复更新 DB 并清日志
- 导出 worker 取消（批间停止；已完成批次保留、后续不执行、无日志残留）
"""
from __future__ import annotations

import copy as _copy
import json
import os
import sqlite3
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker, StubUI, S, R, mkroot  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from app.core import exporter  # noqa: E402
from app.core import ops_journal as J  # noqa: E402
from app.db import Library  # noqa: E402
from app.media import file_hash  # noqa: E402


class FakeLib:
    def __init__(self, root):
        self.root = Path(root)
        self._db = sqlite3.connect(str(self.root / "catalog.db"))
        self._db.row_factory = sqlite3.Row

    def get_setting(self, key, default=""):
        r = self._db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

    def set_setting(self, key, value):
        cur = self._db.execute("UPDATE settings SET value=? WHERE key=?", (value, key))
        if cur.rowcount == 0:
            self._db.execute("INSERT INTO settings(key,value) VALUES(?,?)", (key, value))
        self._db.commit()

    def close(self):
        self._db.close()


def case_lib(base, name):
    root = mkroot(os.path.join(base, name), "lib")
    return root, root.parent, Library(root)


def make_img(path, seed=0, size=(64, 48)):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", size, (60 + seed * 13 % 120, 100, 140))
    d = ImageDraw.Draw(im)
    d.ellipse([5 + seed % 20, 5, 40 + seed % 20, 38], fill=(230, 200, 120))
    im.save(path, "JPEG", quality=85)
    return path


def journal_logs(root):
    d = Path(root) / "ops_journal"
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir()
                  if p.is_file() and (p.name.endswith(".json") or p.name.endswith(".tmp")))


def no_files(d, pattern="*"):
    d = Path(d)
    return (not d.exists()) or not list(d.rglob(pattern))


def run_gate(root):
    called = []
    ui = StubUI()
    gate = R.startup_gate(
        root, ui=ui, library_factory=lambda r: (called.append(1), FakeLib(r))[1])
    return gate, called, ui


def add_photo_row(lib, path):
    h = file_hash(path)
    pid = lib.add_photo(str(path), h, path.stat().st_size,
                        path.stat().st_mtime, 64, 48, 0)
    lib.conn.commit()
    return pid, h


def rows_for(paths_info):
    """paths_info: [(pid, path, name, taken_at)] -> plan_ops rows。"""
    out = []
    for pid, p, name, taken in paths_info:
        out.append({"photo_id": pid, "path": str(p), "name": name,
                    "eff_code": "sp1", "en_name": name, "taken_at": taken,
                    "rating": 0, "spot_id": None, "spot_name": None,
                    "confidence": 0.9})
    return out


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_export_business_journal")
    os.makedirs(base, exist_ok=True)
    c = Checker("EXPORT_BUSINESS")

    # ================= X1: copy_export 成功 + 命名/冲突编号/成对 =================
    root, work, lib = case_lib(base, "x1_copy_success")
    src = work / "src"
    dest = work / "dest"
    fa = make_img(src / "a.jpg", 1)
    fb = make_img(src / "b.jpg", 2)
    fp = make_img(src / "p.jpg", 3)
    fraw = make_img(src / "p.ARW", 4)
    rows = rows_for([(101, fa, "鸟A", "2026-05-01 08:00:00"),
                     (102, fb, "鸟B", "2026-05-02 08:00:00"),
                     (103, fp, "鸟P", "2026-05-03 08:00:00")])
    # 预先占用 p.jpg → 冲突编号 p (1).jpg / p (1).arw
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "p.jpg").write_bytes(b"USER-EXISTING-FILE")
    plan = exporter.plan_ops(rows, dest, hierarchy="flat", naming="original")
    names = sorted(Path(o["dst"]).name for o in plan["ops"])
    c.check("X1 plan naming/conflict/pair: p.jpg 让位 p (1).jpg + pair p.arw",
            names == ["a.jpg", "b.jpg", "p (1).jpg", "p.arw"], str(names))
    created, saved, deleted_final = [], [], []
    orig_create, orig_save, orig_del = (
        J.create_operation, J.save_operation, J.delete_completed_journal)

    def spy_create(*a, **kw):
        op = orig_create(*a, **kw)
        created.append(_copy.deepcopy(op))
        return op

    def spy_save(root_, op, **kw):
        ret = orig_save(root_, op, **kw)
        saved.append(_copy.deepcopy(op))
        return ret

    def spy_del(root_, op_id):
        jp = J.journal_path(root_, op_id)
        if jp.exists():
            deleted_final.append(json.loads(jp.read_text(encoding="utf-8")))
        return orig_del(root_, op_id)

    J.create_operation = spy_create
    J.save_operation = spy_save
    J.delete_completed_journal = spy_del
    try:
        res = exporter.execute_plan(plan["ops"], action="copy", lib=lib)
    finally:
        J.create_operation = orig_create
        J.save_operation = orig_save
        J.delete_completed_journal = orig_del
    c.check("X1 copy success: all done, no failed; files copied, existing target untouched, src intact",
            len(res["done"]) == 4 and res["failed"] == []
            and (dest / "a.jpg").exists() and (dest / "b.jpg").exists()
            and (dest / "p (1).jpg").exists() and (dest / "p.arw").exists()
            and (dest / "p.jpg").read_bytes() == b"USER-EXISTING-FILE"
            and S.sha256_file(dest / "a.jpg") == S.sha256_file(fa)
            and S.sha256_file(dest / "p.arw") == S.sha256_file(fraw)
            and fa.exists() and fraw.exists())
    c.check("X1 journal: one copy_export log with full identities/expected_hash; cleaned after done",
            len(created) == 1 and created[0]["op_type"] == "copy_export"
            and len(deleted_final) == 1
            and deleted_final[0]["state"] == "completed"
            and all(e["state"] == "done"
                    and len(e.get("expected_hash", "")) == 64
                    and "src_identity" in e and "part_identity" in e
                    and "final_identity" in e
                    and S.identity_equal(e["final_identity"],
                                         S.current_identity(e["dst"]))
                    for e in deleted_final[0]["entries"])
            and journal_logs(root) == []
            and no_files(dest, "*.btpart") and no_files(dest, "*.tmp"))
    lib.close()

    # ================= X2: copy_export 中断（部分写 part 失败）=================
    root, work, lib = case_lib(base, "x2_copy_interrupt")
    src = work / "src"
    dest = work / "dest"
    fa = make_img(src / "a.jpg", 5)
    rows = rows_for([(1, fa, "鸟A", "2026-05-01 08:00:00")])
    plan = exporter.plan_ops(rows, dest, hierarchy="flat", naming="original")
    orig_copy = exporter._copy_file_to_fd

    def partial_fail(src_path, fd):
        os.write(fd, b"PARTIAL-PART")
        raise OSError(5, "simulated export copy interruption")

    exporter._copy_file_to_fd = partial_fail
    try:
        res = exporter.execute_plan(plan["ops"], action="copy", lib=lib)
    finally:
        exporter._copy_file_to_fd = orig_copy
    c.check("X2 copy interruption: failed=1 done=0; no final; own part cleaned; source intact; no logs",
            len(res["done"]) == 0 and len(res["failed"]) == 1
            and not (dest / "a.jpg").exists() and fa.exists()
            and no_files(dest, "*.btpart") and no_files(dest, "*.tmp")
            and journal_logs(root) == [])
    lib.close()

    # ================= X3: copy_export part 完成后崩溃 → B1 恢复 =================
    root, work, lib = case_lib(base, "x3_copy_crash_part_ready")
    src = work / "src"
    dest = work / "dest"
    fa = make_img(src / "a.jpg", 6)
    bytes_a = fa.read_bytes()
    rows = rows_for([(1, fa, "鸟A", "2026-05-01 08:00:00")])
    plan = exporter.plan_ops(rows, dest, hierarchy="flat", naming="original")
    orig_rename = J.rename_file_verified
    J.rename_file_verified = lambda *a, **kw: (_ for _ in ()).throw(SystemExit(99))
    crashed = None
    try:
        try:
            exporter.execute_plan(plan["ops"], action="copy", lib=lib)
        except SystemExit as e:
            crashed = e
    finally:
        J.rename_file_verified = orig_rename
    logs = journal_logs(root)
    parts = list(dest.rglob("*.btpart")) if dest.exists() else []
    c.check("X3 copy crash after part complete: SystemExit; part exists; final absent; journal part_ready",
            crashed is not None and len(logs) == 1 and len(parts) == 1
            and not (dest / "a.jpg").exists())
    log_obj = json.loads((root / "ops_journal" / logs[0]).read_text(encoding="utf-8")) if logs else {}
    c.check("X3 crash journal: copy_export entry part_ready with part_identity/expected_hash",
            log_obj.get("op_type") == "copy_export"
            and log_obj["entries"][0]["state"] == "part_ready"
            and "part_identity" in log_obj["entries"][0]
            and "src_identity" in log_obj["entries"][0]
            and len(log_obj["entries"][0].get("expected_hash", "")) == 64)
    lib.close()
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-exit-round5")
    gate, called, ui = run_gate(root)
    c.check("X3 B1 recovery: part landed to final (same bytes), journal cleared, ready",
            gate.status == "ready" and len(called) == 1
            and (dest / "a.jpg").exists()
            and (dest / "a.jpg").read_bytes() == bytes_a
            and no_files(dest, "*.btpart") and journal_logs(root) == []
            and not P["forced"].exists(), "%s/%s" % (gate.status, gate.reason))
    if gate.library:
        gate.library.close()
    r2 = __import__("app.core.db_reconcile", fromlist=["reconcile_ops_journal"]).reconcile_ops_journal(root)
    gate2, called2, ui2 = run_gate(root)
    c.check("X3 repeated recovery idempotent", r2.get("converged") is True
            and r2.get("processed", 0) == 0 and gate2.status == "ready")
    if gate2.library:
        gate2.library.close()

    # ================= X4: 导出目标被外部占用 → needs_user + B1 阻断 =============
    root, work, lib = case_lib(base, "x4_target_occupied")
    src = work / "src"
    dest = work / "dest"
    fa = make_img(src / "a.jpg", 7)
    rows = rows_for([(1, fa, "鸟A", "2026-05-01 08:00:00")])
    plan = exporter.plan_ops(rows, dest, hierarchy="flat", naming="original")
    target = dest / "a.jpg"
    orig_rename = J.rename_file_verified

    def occupy_then_rename(root_, jop, idx, src_path, dst_path, **kw):
        Path(dst_path).parent.mkdir(parents=True, exist_ok=True)
        Path(dst_path).write_bytes(b"EXTERNAL-EXPORT-TARGET")
        return orig_rename(root_, jop, idx, src_path, dst_path, **kw)

    J.rename_file_verified = occupy_then_rename
    try:
        res = exporter.execute_plan(plan["ops"], action="copy", lib=lib)
    finally:
        J.rename_file_verified = orig_rename
    logs = journal_logs(root)
    c.check("X4 export target occupied: failed=1, external target preserved, needs_user journal retained",
            len(res["failed"]) == 1 and len(res["done"]) == 0
            and target.exists() and target.read_bytes() == b"EXTERNAL-EXPORT-TARGET"
            and fa.exists() and len(logs) == 1)
    log_obj = json.loads((root / "ops_journal" / logs[0]).read_text(encoding="utf-8")) if logs else {}
    c.check("X4 target occupied: log/entry needs_user (not done)",
            log_obj.get("state") == "needs_user"
            and log_obj["entries"][0]["state"] == "needs_user")
    lib.close()
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-exit-round5")
    jbytes = {p.name: p.read_bytes() for p in (root / "ops_journal").iterdir()
              if p.is_file()}
    gate, called, ui = run_gate(root)
    c.check("X4 needs_user blocks B1 recovery; target/log/forced preserved",
            gate.status == "blocked" and gate.reason == "recovery_not_converged"
            and len(called) == 0 and P["forced"].exists()
            and target.read_bytes() == b"EXTERNAL-EXPORT-TARGET"
            and all((root / "ops_journal" / n).read_bytes() == b
                    for n, b in jbytes.items()))

    # ================= X5: 日志写入失败（export）=================
    root, work, lib = case_lib(base, "x5_log_write_fail")
    src = work / "src"
    dest = work / "dest"
    fa = make_img(src / "a.jpg", 8)
    rows = rows_for([(1, fa, "鸟A", "2026-05-01 08:00:00")])
    plan = exporter.plan_ops(rows, dest, hierarchy="flat", naming="original")
    orig_new = S.write_new_atomic

    def fail_j_new(target, data, **kw):
        if "ops_journal" in str(target):
            raise OSError(5, "simulated export journal create failure")
        return orig_new(target, data, **kw)

    S.write_new_atomic = fail_j_new
    try:
        res = exporter.execute_plan(plan["ops"], action="copy", lib=lib)
    finally:
        S.write_new_atomic = orig_new
    c.check("X5 export journal write failure: no file copied, all failed, no journal/tmp",
            len(res["done"]) == 0 and len(res["failed"]) == 1
            and not (dest / "a.jpg").exists() and fa.exists()
            and journal_logs(root) == [] and no_files(dest, "*"))
    lib.close()

    # ================= X6: rename_batch 成功（文件+DB 逐条对应）=================
    root, work, lib = case_lib(base, "x6_rename_success")
    src = work / "src"
    f1 = make_img(src / "DSC001.jpg", 10)
    f2 = make_img(src / "DSC002.jpg", 11)
    fp = make_img(src / "P.jpg", 12)
    fraw = make_img(src / "P.ARW", 13)
    p1, _ = add_photo_row(lib, f1)
    p2, _ = add_photo_row(lib, f2)
    p3, _ = add_photo_row(lib, fp)
    rows = rows_for([(p1, f1, "鸟甲", "2026-05-01 08:00:00"),
                     (p2, f2, "鸟乙", "2026-05-02 08:00:00"),
                     (p3, fp, "鸟丙", "2026-05-03 08:00:00")])
    plan = exporter.plan_ops(rows, None, naming="date_name")
    c.check("X6 plan rename includes pair RAW entry", len(plan["ops"]) == 4,
            len(plan["ops"]))
    created, deleted_final = [], []
    orig_create, orig_del = J.create_operation, J.delete_completed_journal

    def spy_create(*a, **kw):
        op = orig_create(*a, **kw)
        created.append(_copy.deepcopy(op))
        return op

    def spy_del(root_, op_id):
        jp = J.journal_path(root_, op_id)
        if jp.exists():
            deleted_final.append(json.loads(jp.read_text(encoding="utf-8")))
        return orig_del(root_, op_id)

    J.create_operation = spy_create
    J.delete_completed_journal = spy_del
    try:
        res = exporter.execute_plan(plan["ops"], action="rename", lib=lib)
        # rename 后 DB 尚未更新：日志必须仍在/entry 未 done
        logs_mid = journal_logs(root)
        mid_entry_states = []
        if logs_mid:
            mid = json.loads((root / "ops_journal" / logs_mid[0]).read_text(encoding="utf-8"))
            mid_entry_states = [e.get("state") for e in mid["entries"]]
        n = exporter.apply_rename_to_db(lib, res["done"])
    finally:
        J.create_operation = orig_create
        J.delete_completed_journal = orig_del
    rows_db = [dict(r) for r in lib.conn.execute(
        "SELECT id,path FROM photos ORDER BY id").fetchall()]
    paths_db = {r["id"]: r["path"] for r in rows_db}
    new_files = sorted(p.name for p in src.iterdir() if p.is_file())
    c.check("X6 rename success: files renamed incl pair; DB paths updated; n=photo rows=3; journal cleaned",
            len(res["failed"]) == 0 and len(res["done"]) == 4 and n == 3
            and len(logs_mid) == 1 and all(st in ("dst_renamed", "done")
                                           for st in mid_entry_states)
            and all(not Path(paths_db[pid]).name.startswith("DSC") for pid in (p1, p2, p3))
            and len(paths_db) == 3 and any(nm.lower().endswith(".arw") for nm in new_files)
            and journal_logs(root) == [])
    c.check("X6 journal: rename_batch complete identities incl pair entry (no photo_id), cleaned",
            len(created) == 1 and created[0]["op_type"] == "rename_batch"
            and len(deleted_final) == 1
            and deleted_final[0]["state"] == "completed"
            and len(deleted_final[0]["entries"]) == 4
            and all(e["state"] == "done" and len(e["expected_hash"]) == 64
                    and "src_identity" in e and "final_identity" in e
                    and S.identity_equal(e["final_identity"],
                                         S.current_identity(e["dst"]))
                    for e in deleted_final[0]["entries"])
            and sum(1 for e in deleted_final[0]["entries"] if "photo_id" not in e) == 1)
    lib.close()

    # ================= X7: 两阶段 rename_batch 中途崩溃 → B1 恢复 =============
    root, work, lib = case_lib(base, "x7_two_phase_crash")
    src = work / "src"
    A = make_img(src / "A.jpg", 21)
    B = make_img(src / "B.jpg", 22)
    bytes_a, bytes_b = A.read_bytes(), B.read_bytes()
    pidA, _ = add_photo_row(lib, A)
    pidB, _ = add_photo_row(lib, B)
    ops = [{"src": str(A), "dst": str(B), "pair": False, "photo_id": pidA},
           {"src": str(B), "dst": str(A), "pair": False, "photo_id": pidB}]
    orig_rename = J.rename_file_verified
    J.rename_file_verified = lambda *a, **kw: (_ for _ in ()).throw(SystemExit(98))
    crashed = None
    try:
        try:
            exporter.execute_plan(ops, action="rename", lib=lib)
        except SystemExit as e:
            crashed = e
    finally:
        J.rename_file_verified = orig_rename
    logs = journal_logs(root)
    log_obj = json.loads((root / "ops_journal" / logs[0]).read_text(encoding="utf-8")) if logs else {}
    c.check("X7 two-phase crash: SystemExit after phase1 (both tmp_identity persisted, entries tmp_renamed)",
            crashed is not None and len(logs) == 1
            and not A.exists() and not B.exists()
            and len([p for p in src.iterdir() if "__bt" in p.name]) == 2
            and log_obj.get("op_type") == "rename_batch"
            and all(e["state"] == "tmp_renamed" and "tmp_identity" in e
                    and "src_identity" in e and e.get("tmp")
                    for e in log_obj.get("entries", [])))
    lib.close()
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-exit-round5")
    gate, called, ui = run_gate(root)
    con = sqlite3.connect(str(root / "catalog.db"))
    rows_db = {r[0]: r[1] for r in con.execute("SELECT id,path FROM photos").fetchall()}
    con.close()
    c.check("X7 B1 recovery: tmp->dst swap completed, DB paths updated, journal cleared, ready",
            gate.status == "ready" and len(called) == 1
            and A.exists() and B.exists()
            and A.read_bytes() == bytes_b and B.read_bytes() == bytes_a
            and rows_db.get(pidA) == str(B) and rows_db.get(pidB) == str(A)
            and journal_logs(root) == [] and not P["forced"].exists(),
            "%s/%s rows=%s" % (gate.status, gate.reason, rows_db))
    if gate.library:
        gate.library.close()

    # ================= X8: DB 更新失败 / 旧值不匹配 =================
    root, work, lib = case_lib(base, "x8_db_oldvalue_mismatch")
    src = work / "src"
    A = make_img(src / "A.jpg", 31)
    pid, _ = add_photo_row(lib, A)
    dst = src / "renamed.jpg"
    ops = [{"src": str(A), "dst": str(dst), "pair": False, "photo_id": pid}]
    res = exporter.execute_plan(ops, action="rename", lib=lib)
    # 模拟 DB 旧值已被外部改动：path 改为另一值
    lib.conn.execute("UPDATE photos SET path=? WHERE id=?", ("X:/external/other.jpg", pid))
    lib.conn.commit()
    n = exporter.apply_rename_to_db(lib, res["done"])
    cur_path = lib.conn.execute("SELECT path FROM photos WHERE id=?", (pid,)).fetchone()["path"]
    logs = journal_logs(root)
    log_obj = json.loads((root / "ops_journal" / logs[0]).read_text(encoding="utf-8")) if logs else {}
    c.check("X8 DB old-value mismatch: n=0, DB path not overwritten, journal kept entry NOT done",
            n == 0 and cur_path == "X:/external/other.jpg"
            and len(logs) == 1
            and log_obj["entries"][0]["state"] == "dst_renamed"
            and dst.exists() and not A.exists())
    lib.close()

    # ================= X9: rename 文件完成后未 apply DB 崩溃 → B1 恢复 =========
    root, work, lib = case_lib(base, "x9_rename_db_pending_crash")
    src = work / "src"
    A = make_img(src / "A.jpg", 32)
    B = src / "B.jpg"
    bytes_a = A.read_bytes()
    pid, _ = add_photo_row(lib, A)
    ops = [{"src": str(A), "dst": str(B), "pair": False, "photo_id": pid}]
    res = exporter.execute_plan(ops, action="rename", lib=lib)
    c.check("X9 setup: file renamed, journal retained before DB update",
            B.exists() and not A.exists() and len(journal_logs(root)) == 1)
    lib.close()
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-exit-round5")
    gate, called, ui = run_gate(root)
    con = sqlite3.connect(str(root / "catalog.db"))
    row = con.execute("SELECT path,file_hash FROM photos WHERE id=?", (pid,)).fetchone()
    con.close()
    c.check("X9 B1 recovery updates DB path from rename_batch journal & clears log",
            gate.status == "ready" and len(called) == 1
            and row[0] == str(B) and row[1] == file_hash(B)
            and B.read_bytes() == bytes_a and journal_logs(root) == [])
    if gate.library:
        gate.library.close()
    r2 = __import__("app.core.db_reconcile", fromlist=["reconcile_ops_journal"]).reconcile_ops_journal(root)
    c.check("X9 repeated recovery idempotent", r2.get("converged") is True
            and r2.get("processed", 0) == 0)

    # ================= X10: 导出 worker 取消（批间停止）=================
    root, work, lib = case_lib(base, "x10_worker_cancel")
    sdir = work / "many_src"
    ddir = work / "many_dst"
    sdir.mkdir(parents=True)
    ops = []
    for i in range(201):
        sp = sdir / f"f{i:03d}.bin"
        sp.write_bytes(b"DATA-%d" % i)
        ops.append({"src": str(sp), "dst": str(ddir / f"f{i:03d}.bin"),
                    "pair": False, "photo_id": None})
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication([])
    from app.ui.export_dialog import _ExportWorker
    w = _ExportWorker(lib, ops, "copy")
    got = []
    w.done.connect(lambda d, f, cancelled, err: got.append((d, f, cancelled, err)))
    orig_exec = exporter.execute_plan
    calls = []

    def wrapped_exec(ops_, action="copy", lib=None, root=None, should_stop=None):
        res = orig_exec(ops_, action=action, lib=lib)
        calls.append(len(res["done"]))
        if len(calls) == 1:
            w._cancel = True
        return res

    exporter.execute_plan = wrapped_exec
    try:
        w.run()
    finally:
        exporter.execute_plan = orig_exec
    # 注：worker.done 信号无事件循环时直接连接也应同步触发(direct connection)
    if not got:
        # 兼容需要事件循环投递: 处理一次队列
        app.processEvents()
    c.check("X10 worker cancel between batches: first chunk 200 copied, 201st not, cancelled=True, no logs",
            len(got) == 1 and len(got[0][0]) == 200
            and got[0][2] is True and got[0][3] == ""
            and len(got[0][1]) == 0
            and (ddir / "f000.bin").exists()
            and (ddir / "f199.bin").exists()
            and not (ddir / "f200.bin").exists()
            and journal_logs(root) == [])
    lib.close()

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
