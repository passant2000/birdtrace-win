# -*- coding: utf-8 -*-
"""B1 启动门覆盖：T0–T14 关键场景（v6 三态/等待、v7 1–5、v8 A 的 B1 部分）。"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import (Checker, StubUI, S, R, make_backup,  # noqa: E402
                                  make_valid_db, mkroot)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

LOCK_CHILD = (
    "import sys, time\n"
    "sys.path.insert(0, sys.argv[3])\n"
    "from app.core.db_safety import LibraryLock\n"
    "L = LibraryLock(sys.argv[1], wait=0.3)\n"
    "ok = L.acquire()\n"
    "open(sys.argv[2], 'wb').write(b'1' if ok else b'0')\n"
    "if ok:\n"
    "    time.sleep(60)\n"
)


class FakeLib:
    """T11 的假 Library：只给 get_setting/set_setting（真读写 settings 表）+ root。"""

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


def spawn_lock_holder(root, base, tag):
    sig = str(Path(base) / ("lock_sig_%s.txt" % tag))
    if os.path.exists(sig):
        os.remove(sig)
    proc = subprocess.Popen([sys.executable, "-c", LOCK_CHILD, str(root), sig, ROOT],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.perf_counter() + 15
    while not os.path.exists(sig) and time.perf_counter() < deadline:
        time.sleep(0.01)
    return proc, sig


def kill(proc):
    try:
        proc.kill()
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_startup_gate")
    os.makedirs(base, exist_ok=True)
    c = Checker("STARTUP")

    # ============ S1: 无异常退出标记的正常启动（v7 测试 5）============
    root = mkroot(base, "s1")
    make_valid_db(root / "catalog.db", rows=2)
    seen = {}

    def factory(r):
        seen["normal_exists"] = bool([p for p in (Path(r) / "backups").glob("catalog-*.db")
                                      if not p.name.startswith("catalog-protect-")])
        return FakeLib(r)
    gate = R.startup_gate(root, ui=StubUI(), library_factory=factory)
    P = S.lib_paths(root)
    bfiles = sorted(p.name for p in P["backups"].glob("*.db"))
    protect = [p for p in P["backups"].glob("catalog-protect-*.db")]
    normal = [p for p in P["backups"].glob("catalog-*.db")
              if not p.name.startswith("catalog-protect-")]
    c.check("S1 normal startup ready", gate.status == "ready", gate.reason)
    c.check("S1 T3 protect + T10 normal backups both created & quick_check ok",
            len(protect) >= 1 and len(normal) >= 1
            and R._quick_check(normal[0]) == "ok" and R._quick_check(protect[0]) == "ok",
            "files=%s" % bfiles[:5])
    c.check("S1 T10 normal backup exists BEFORE T11 Library construction",
            seen.get("normal_exists") is True)
    c.check("S1 lock released after startup (second acquire ok)",
            S.LibraryLock(root, wait=0.2).acquire())
    c.check("S1 no recovery marker/forced marker left",
            not P["marker"].exists() and not P["forced"].exists())
    if gate.library:
        gate.library.close()

    # ============ S2: 流程 C - C-A（原库健康但备份失败）============
    root = mkroot(base, "s2")
    make_valid_db(root / "catalog.db", rows=2)
    orig_backup = S.make_startup_safety_backup

    def fail_backup(*a, **k):
        raise S.BackupError("mock backup failure")
    S.make_startup_safety_backup = fail_backup
    ui = StubUI()
    try:
        gate = R.startup_gate(root, ui=ui, library_factory=lambda r: FakeLib(r))
    finally:
        S.make_startup_safety_backup = orig_backup
    c.check("S2 C-A: blocked with c_a kind, no recovery option offered",
            gate.status == "blocked" and gate.reason == "c_a_backup_failed"
            and ui.blocked and ui.blocked[-1].get("kind") == "c_a"
            and not any(x.get("kind") == "c_b_blocked" for x in ui.blocked),
            "%s/%s" % (gate.status, gate.reason))

    # ============ S3: 流程 C - C-C（无法判定）============
    root = mkroot(base, "s3")
    make_valid_db(root / "catalog.db", rows=2)
    orig_cls = R._classify_db_readonly
    S.make_startup_safety_backup = fail_backup
    R._classify_db_readonly = lambda p: ("unknown", "access denied (mock)")
    ui = StubUI()
    try:
        gate = R.startup_gate(root, ui=ui, library_factory=lambda r: FakeLib(r))
    finally:
        S.make_startup_safety_backup = orig_backup
        R._classify_db_readonly = orig_cls
    c.check("S3 C-C: blocked, no recovery option, original preserved",
            gate.status == "blocked" and gate.reason == "c_c_unknown"
            and ui.blocked and ui.blocked[-1].get("kind") == "c_c",
            "%s/%s" % (gate.status, gate.reason))

    # ============ S4: v7 测试 1 —— 异常退出标记 + 锁被占用（T5'）============
    root = mkroot(base, "s4")
    make_valid_db(root / "catalog.db", rows=2)
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-exit test")
    db_rec = S.file_record(P["db"])
    proc, sig = spawn_lock_holder(root, base, "s4")
    called = []
    ui = StubUI()
    try:
        gate = R.startup_gate(root, ui=ui,
                              library_factory=lambda r: (called.append(1), FakeLib(r))[1])
    finally:
        kill(proc)
    c.check("S4 lock busy: startup blocked at lock (T5'), library not constructed",
            gate.status == "blocked" and gate.reason == "lock_busy" and not called
            and ui.blocked and ui.blocked[-1].get("kind") == "lock_busy",
            "%s/%s" % (gate.status, gate.reason))
    c.check("S4 D unchanged; forced marker kept; no marker",
            S.record_matches(P["db"], db_rec) and P["forced"].exists()
            and not P["marker"].exists())
    # 释放锁 → 重试成功，T14 删 forced marker
    gate2 = R.startup_gate(root, ui=StubUI(), library_factory=lambda r: FakeLib(r))
    c.check("S4 retry after lock released -> ready; T14 deletes forced marker",
            gate2.status == "ready" and not P["forced"].exists(),
            "%s/%s" % (gate2.status, gate2.reason))
    if gate2.library:
        gate2.library.close()

    # ============ S5: v7 测试 2 —— 异常退出标记 + 取锁成功（T6–T9 / T12 / T14）==========
    root = mkroot(base, "s5")
    db = root / "catalog.db"
    make_valid_db(db, rows=2)
    media = root / "media"
    media.mkdir()
    old_p = str(media / "IMG_0.jpg")
    new_p = str(media / "IMG_0_renamed.jpg")
    payload = b"rename-batch-payload"
    (media / "IMG_0_renamed.jpg").write_bytes(payload)
    h = S.sha256_file(media / "IMG_0_renamed.jpg")
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, file_hash=? WHERE id=1", (old_p, h))
    con.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
                ("sidecar_dirty_json", json.dumps([str(media)])))
    con.commit()
    con.close()
    jdir = root / "ops_journal"
    jdir.mkdir()
    (jdir / "op1.json").write_text(json.dumps({
        "op_id": "op1", "kind": "rename_batch", "state": "files_done",
        "entries": [{"idx": 0, "photo_id": 1, "src": old_p, "dst": new_p,
                     "hash": h, "state": "dst_renamed",
                     "final_identity": S.current_identity(media / "IMG_0_renamed.jpg")}]}), encoding="utf-8")
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-exit test")
    export_log = []
    import app.core.sidecar as sidecar_mod
    orig_export = sidecar_mod.export_folder
    sidecar_mod.export_folder = lambda lib, d: (export_log.append(str(d)) or
                                                (Path(d) / ".birdtrace.json"))
    order = []

    def factory2(r):
        cx = sqlite3.connect(str(Path(r) / "catalog.db"))
        p = cx.execute("SELECT path FROM photos WHERE id=1").fetchone()[0]
        dirty = cx.execute("SELECT value FROM settings WHERE key='sidecar_dirty_json'").fetchone()
        cx.close()
        order.append(("factory", p, dirty[0] if dirty else None))
        return FakeLib(r)
    try:
        gate = R.startup_gate(root, ui=StubUI(), library_factory=factory2)
    finally:
        sidecar_mod.export_folder = orig_export
    c.check("S5 startup ready with forced_exit reconcile", gate.status == "ready",
            "%s/%s" % (gate.status, gate.reason))
    c.check("S5 T7 reconcile before T11: DB path updated to dst before Library built",
            order and order[0][1] == new_p, str(order[:1]))
    dirty_at_factory = json.loads(order[0][2]) if (order and order[0][2]) else []
    c.check("S5 T8 dirty kept until after T11 (still present at factory time)",
            order and str(media) in dirty_at_factory,
            "dirty=%s" % dirty_at_factory)
    c.check("S5 T12 flush after T11: export_folder called & dirty cleared",
            export_log == [str(media)]
            and gate.library.get_setting("sidecar_dirty_json", "") in ("[]", ""))
    c.check("S5 op journal removed after done",
            not (jdir / "op1.json").exists())
    c.check("S5 T14 forced marker deleted last (absent now)", not P["forced"].exists())
    if gate.library:
        gate.library.close()

    # ============ S6: v7 测试 3 —— 旧库缺最小列集 → 受限状态（不迁移）============
    root = mkroot(base, "s6")
    db = root / "catalog.db"
    con = sqlite3.connect(str(db))
    con.executescript(
        "CREATE TABLE photos(id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT UNIQUE,"
        " file_hash TEXT, size INTEGER, mtime REAL, width INTEGER, height INTEGER,"
        " batch_id INTEGER);"
        "CREATE TABLE batches(id INTEGER PRIMARY KEY AUTOINCREMENT, mode TEXT);"
        "CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);"
        "INSERT INTO photos(path,file_hash,size) VALUES('x','y',1);")
    con.commit()
    con.close()
    cols_before = [r[1] for r in sqlite3.connect(str(db)).execute("PRAGMA table_info(photos)").fetchall()]
    jdir = root / "ops_journal"
    jdir.mkdir()
    (jdir / "op1.json").write_text(json.dumps({
        "op_id": "op1", "kind": "relink", "entries": []}), encoding="utf-8")
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced")
    called6 = []
    ui6 = StubUI()
    gate = R.startup_gate(root, ui=ui6,
                          library_factory=lambda r: (called6.append(1), FakeLib(r))[1])
    con = sqlite3.connect(str(db))
    cols_after = [r[1] for r in con.execute("PRAGMA table_info(photos)").fetchall()]
    con.close()
    c.check("S6 old db missing minimal columns -> restricted state, no migration/DDL",
            gate.status == "blocked" and gate.reason == "recovery_not_converged"
            and not called6 and cols_before == cols_after
            and "raw_path" not in cols_after,
            "%s/%s" % (gate.status, gate.reason))
    c.check("S6 forced marker kept; no recover-failed/rollback",
            P["forced"].exists() and not P["marker"].exists()
            and not list(root.glob("catalog.restore-failed-*")))
    c.check("S6 blocked kind t10_restricted", ui6.blocked
            and ui6.blocked[-1].get("kind") == "t10_restricted")

    # ============ S7: v8 A 的 B1 部分 —— C-B 时另一实例持锁 ============
    root = mkroot(base, "s7")
    P = S.lib_paths(root)
    P["db"].write_bytes(b"ORIGINAL-CORRUPT-DB::" + bytes(range(256)) * 3)
    P["wal"].write_bytes(b"ORIGINAL-WAL::" + b"W" * 300)
    P["shm"].write_bytes(b"ORIGINAL-SHM::" + b"S" * 200)
    bp, brec = make_backup(root)
    db_before = S.file_record(P["db"])
    proc, sig = spawn_lock_holder(root, base, "s7")
    ui7 = StubUI(on_choose=lambda ctx: (ctx.get('candidates') or [{}])[0].get('path'))
    try:
        gate = R.startup_gate(root, ui=ui7, library_factory=lambda r: FakeLib(r))
    finally:
        kill(proc)
    c.check("S7 C-B with lock held -> blocked (no recovery started)",
            gate.status == "blocked" and gate.reason == "c_b_blocked"
            and S.record_matches(P["db"], db_before)
            and not list(root.glob("catalog.corrupt-*"))
            and not P["marker"].exists(),
            "%s/%s" % (gate.status, gate.reason))
    # 锁释放后重试 → 恢复完成
    ui8 = StubUI(on_choose=lambda ctx: (ctx.get("candidates") or [{}])[0].get("path"))
    gate2 = R.startup_gate(root, ui=ui8, library_factory=lambda r: FakeLib(r))
    c.check("S7 retry after lock released -> C-B recovery completes, startup ready",
            gate2.status == "ready"
            and S.sha256_file(P["db"]) == brec["sha256"]
            and not P["marker"].exists(),
            "%s/%s" % (gate2.status, gate2.reason))
    if gate2.library:
        gate2.library.close()

    # ============ S8: reconcile 幂等（第二次无变化）============
    root = mkroot(base, "s8")
    from _db_recovery_testkit import make_valid_db as mkd
    db = root / "catalog.db"
    mkd(db, rows=2)
    oldp = str(root / "a.jpg")
    newp = str(root / "b.jpg")
    (root / "b.jpg").write_bytes(b"photo-file-b")
    h = S.sha256_file(root / "b.jpg")
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, file_hash=? WHERE id=1", (oldp, h))
    con.commit()
    con.close()
    jdir = root / "ops_journal"
    jdir.mkdir()
    (jdir / "opx.json").write_text(json.dumps({
        "op_id": "opx", "kind": "relink",
        "entries": [{"idx": 0, "photo_id": 1, "old_path": oldp,
                     "new_path": newp, "hash": h, "state": "verified"}]}),
        encoding="utf-8")
    from app.core.db_reconcile import reconcile_ops_journal
    r1 = reconcile_ops_journal(root)
    r2 = reconcile_ops_journal(root)
    con = sqlite3.connect(str(db))
    p_now = con.execute("SELECT path FROM photos WHERE id=1").fetchone()[0]
    con.close()
    c.check("S8 reconcile: relink updated path; journal removed; 2nd call no-op",
            r1.get("ok") and r1.get("processed", 0) >= 1
            and r2.get("processed", 0) == 0 and p_now == newp
            and not (jdir / "opx.json").exists())

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
