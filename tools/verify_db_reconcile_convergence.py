# -*- coding: utf-8 -*-
"""P0 整改验证：对账未收敛必须阻断普通启动（V12 B1 第二轮）。

7 个场景（日志 JSON 损坏 / 未知操作类型 / import_move 目标 Hash 不匹配 /
rename_batch 目标冲突 / relink 状态无法判定 / restricted INSERT 失败 /
日志写回失败）均经 startup_gate 走：
  强制退出标记 → T3 protect 备份 → T5 锁 → T6–T9 reconcile（未收敛）
  → blocked（recovery_not_converged），不得 T10 normal 备份 / T11 Library / 迁移。
"""
from __future__ import annotations

import errno
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker, StubUI, S, R, make_valid_db, mkroot  # noqa: E402


class FakeLib:
    def __init__(self, root):
        self.root = Path(root)

    def close(self):
        pass


def snapshot_non_system(root):
    """除锁/标记/backups/ops_journal/DB(shm/wal) 之外的文件内容快照。"""
    out = {}
    for p in Path(root).rglob("*"):
        if not p.is_file():
            continue
        rel = str(p.relative_to(root)).replace("\\", "/")
        if rel in (".birdtrace.lock", ".forced_exit.marker",
                   "_needs_attention.json", "_needs_attention_schema.json"):
            continue
        if rel.startswith("backups/") or rel.startswith("ops_journal/"):
            continue
        if rel.startswith("catalog.db"):
            continue
        out[rel] = S.sha256_file(p)
    return out


def make_root(base, name):
    root = mkroot(os.path.join(base, name), "r")
    db = root / "catalog.db"
    make_valid_db(db, rows=2)
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-exit-test")
    jdir = root / "ops_journal"
    jdir.mkdir()
    return root, db, P, jdir


def run_gate(root):
    called = []

    def factory(r):
        called.append(1)
        return FakeLib(r)
    ui = StubUI()
    gate = R.startup_gate(root, ui=ui, library_factory=factory)
    return gate, called, ui


def common_assert(c, label, root, P, db_rec_before, snap_before, gate, called, ui,
                  db):
    c.check("%s: startup_gate blocked (recovery_not_converged)" % label,
            gate.status == "blocked" and gate.reason == "recovery_not_converged",
            "%s/%s" % (gate.status, gate.reason))
    c.check("%s: Library factory NOT called (no migration / no Library)" % label,
            len(called) == 0)
    normal = [p.name for p in (root / "backups").glob("catalog-*.db")
              if not p.name.startswith("catalog-protect-")]
    c.check("%s: normal backup NOT created (only T3 protect allowed)" % label,
            normal == [], "normal=%s" % normal)
    protect = [p.name for p in (root / "backups").glob("catalog-protect-*.db")]
    c.check("%s: T3 protect backup retained" % label, len(protect) >= 1,
            protect)
    c.check("%s: .forced_exit.marker retained" % label, P["forced"].exists())
    c.check("%s: no recovery marker created" % label, not P["marker"].exists())
    c.check("%s: original DB unchanged (identity/size/sha)" % label,
            S.record_matches(P["db"], db_rec_before))
    c.check("%s: schema unchanged (no migration DDL)" % label,
            db_tables(db) == db_tables_before[0])
    c.check("%s: unrelated files unchanged/not deleted" % label,
            snapshot_non_system(root) == snap_before)
    c.check("%s: blocked_action kind t10_restricted raised" % label,
            bool(ui.blocked) and ui.blocked[-1].get("kind") == "t10_restricted")


def db_tables(db_path):
    con = sqlite3.connect(str(db_path))
    try:
        return sorted((r[0], r[1]) for r in con.execute(
            "SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"))
    finally:
        con.close()


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_reconcile_convergence")
    os.makedirs(base, exist_ok=True)
    c = Checker("CONVERGENCE")
    global db_tables_before

    # ---------------- S1 日志 JSON 损坏 ----------------
    root, db, P, jdir = make_root(base, "s1_journal_corrupt")
    (jdir / "bad.json").write_text("{not-json", encoding="utf-8")
    db_rec = S.file_record(P["db"])
    snap = snapshot_non_system(root)
    db_tables_before = [db_tables(db)]
    gate, called, ui = run_gate(root)
    common_assert(c, "S1 corrupt journal", root, P, db_rec, snap, gate, called, ui, db)
    c.check("S1 corrupt journal renamed for evidence (.corrupt-*)",
            any(p.name.startswith("bad.corrupt-") for p in jdir.glob("*.json")),
            [p.name for p in jdir.glob("*")])

    # ---------------- S2 未知操作类型 ----------------
    root, db, P, jdir = make_root(base, "s2_unknown_kind")
    opf = jdir / "u1.json"
    op_json = json.dumps({"op_id": "u1", "kind": "weird_unknown_op",
                          "entries": [{"idx": 0, "src": "x", "dst": "y"}]})
    opf.write_text(op_json, encoding="utf-8")
    db_rec = S.file_record(P["db"])
    snap = snapshot_non_system(root)
    db_tables_before = [db_tables(db)]
    gate, called, ui = run_gate(root)
    common_assert(c, "S2 unknown kind", root, P, db_rec, snap, gate, called, ui, db)
    c.check("S2 unknown-kind journal kept untouched (not deleted/modified)",
            opf.exists() and opf.read_text(encoding="utf-8") == op_json)
    na = json.loads((root / "_needs_attention.json").read_text(encoding="utf-8"))
    c.check("S2 needs_attention recorded unknown_kind",
            any(x.get("reason") == "unknown_kind" for x in na), str(na[-1:]))

    # ---------------- S3 import_move 目标 Hash 不匹配 ----------------
    root, db, P, jdir = make_root(base, "s3_import_move_hash")
    media = root / "media"
    media.mkdir()
    src = media / "old.jpg"
    dst = media / "new.jpg"
    src.write_bytes(b"SRC-DATA")
    dst.write_bytes(b"OTHER-CONTENT")
    h_expect = "0" * 64   # 与 dst 实测 hash 不相同
    (jdir / "im1.json").write_text(json.dumps({
        "op_id": "im1", "kind": "import_move", "state": "dst_ready",
        "entries": [{"idx": 0, "src": str(src), "dst": str(dst),
                     "hash": h_expect, "batch_id": 1, "size": 5,
                     "mtime": 1.0, "width": 10, "height": 10,
                     "state": "dst_ready"}]}), encoding="utf-8")
    db_rec = S.file_record(P["db"])
    snap = snapshot_non_system(root)
    db_tables_before = [db_tables(db)]
    con = sqlite3.connect(str(db))
    n_photos = con.execute("SELECT count(*) FROM photos").fetchone()[0]
    con.close()
    gate, called, ui = run_gate(root)
    common_assert(c, "S3 import_move hash mismatch", root, P, db_rec, snap, gate, called, ui, db)
    con = sqlite3.connect(str(db))
    n_after3 = con.execute("SELECT count(*) FROM photos").fetchone()[0]
    con.close()
    c.check("S3 dst/src unchanged; no photo inserted",
            dst.read_bytes() == b"OTHER-CONTENT" and src.read_bytes() == b"SRC-DATA"
            and n_after3 == n_photos)

    # ---------------- S4 rename_batch 目标冲突（src 与 dst 并存）----------------
    root, db, P, jdir = make_root(base, "s4_rename_conflict")
    media = root / "media"
    media.mkdir()
    oldp, newp = media / "a.jpg", media / "b.jpg"
    payload = b"RENAME-CONFLICT-PAYLOAD"
    oldp.write_bytes(payload)
    newp.write_bytes(payload)
    h = S.sha256_file(newp)
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, file_hash=? WHERE id=1",
                (str(oldp), h))
    con.commit(); con.close()
    (jdir / "rn1.json").write_text(json.dumps({
        "op_id": "rn1", "kind": "rename_batch", "state": "files_done",
        "entries": [{"idx": 0, "photo_id": 1, "src": str(oldp),
                     "dst": str(newp), "hash": h, "state": "dst_renamed"}]}),
        encoding="utf-8")
    db_rec = S.file_record(P["db"])
    snap = snapshot_non_system(root)
    db_tables_before = [db_tables(db)]
    gate, called, ui = run_gate(root)
    common_assert(c, "S4 rename_batch conflict", root, P, db_rec, snap, gate, called, ui, db)
    con = sqlite3.connect(str(db))
    row = con.execute("SELECT path FROM photos WHERE id=1").fetchone()
    con.close()
    c.check("S4 src & dst both unchanged; DB path still src (no auto decision)",
            oldp.read_bytes() == payload and newp.read_bytes() == payload
            and row[0] == str(oldp))

    # ---------------- S5 relink 状态无法判定 ----------------
    root, db, P, jdir = make_root(base, "s5_relink_unknown")
    media = root / "media"
    media.mkdir()
    newp = media / "relinked.jpg"
    newp.write_bytes(b"RELINK-PAYLOAD")
    h = S.sha256_file(newp)
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, file_hash=? WHERE id=1",
                (str(media / "third_unexpected.jpg"), h))
    con.commit(); con.close()
    (jdir / "rl1.json").write_text(json.dumps({
        "op_id": "rl1", "kind": "relink", "state": "verified",
        "entries": [{"idx": 0, "photo_id": 1,
                     "old_path": str(media / "old.jpg"),
                     "new_path": str(newp), "hash": h, "state": "verified"}]}),
        encoding="utf-8")
    db_rec = S.file_record(P["db"])
    snap = snapshot_non_system(root)
    db_tables_before = [db_tables(db)]
    gate, called, ui = run_gate(root)
    common_assert(c, "S5 relink unknown state", root, P, db_rec, snap, gate, called, ui, db)
    con = sqlite3.connect(str(db))
    row = con.execute("SELECT path FROM photos WHERE id=1").fetchone()
    con.close()
    c.check("S5 relink: DB path unchanged; new file unchanged",
            row[0] == str(media / "third_unexpected.jpg")
            and newp.read_bytes() == b"RELINK-PAYLOAD")

    # ---------------- S6 restricted INSERT 失败（batch 不存在）----------------
    root, db, P, jdir = make_root(base, "s6_insert_fail")
    media = root / "media"
    media.mkdir()
    dst = media / "newfile.jpg"
    dst.write_bytes(b"INSERT-PAYLOAD")
    h = S.sha256_file(dst)
    (jdir / "ic1.json").write_text(json.dumps({
        "op_id": "ic1", "kind": "import_copy", "state": "dst_ready",
        "entries": [{"idx": 0, "src": str(media / "src_missing.jpg"),
                     "dst": str(dst), "hash": h, "size": 14, "mtime": 1.0,
                     "width": 10, "height": 10, "batch_id": 999,
                     "state": "dst_ready"}]}), encoding="utf-8")
    db_rec = S.file_record(P["db"])
    snap = snapshot_non_system(root)
    db_tables_before = [db_tables(db)]
    con = sqlite3.connect(str(db))
    n_photos = con.execute("SELECT count(*) FROM photos").fetchone()[0]
    con.close()
    gate, called, ui = run_gate(root)
    common_assert(c, "S6 restricted INSERT fail", root, P, db_rec, snap, gate, called, ui, db)
    con = sqlite3.connect(str(db))
    n_after = con.execute("SELECT count(*) FROM photos").fetchone()[0]
    con.close()
    c.check("S6 no photo inserted (batch missing); dst unchanged",
            n_after == n_photos and dst.read_bytes() == b"INSERT-PAYLOAD")
    na = json.loads((root / "_needs_attention.json").read_text(encoding="utf-8"))
    c.check("S6 needs_attention recorded", len(na) >= 1, str(na[-1:]))

    # ---------------- S7 日志写回失败 ----------------
    root, db, P, jdir = make_root(base, "s7_journal_writeback_fail")
    opf = jdir / "wb1.json"
    op_obj = {"op_id": "wb1", "kind": "relink", "state": "verified",
              "entries": [{"idx": 0, "photo_id": 1,
                           "old_path": str(root / "o.jpg"),
                           "new_path": str(root / "n.jpg"),
                           "hash": "0" * 64, "state": "done"}]}
    op_str = json.dumps(op_obj)
    opf.write_text(op_str, encoding="utf-8")
    db_rec = S.file_record(P["db"])
    snap = snapshot_non_system(root)
    db_tables_before = [db_tables(db)]
    orig_w = S.write_replace_atomic

    def fail_journal(target, data, tmp_path=None):
        if "ops_journal" in str(target):
            raise OSError(errno.ENOSPC, "journal write-back failed (mock)")
        return orig_w(target, data, tmp_path=tmp_path)
    S.write_replace_atomic = fail_journal
    try:
        gate, called, ui = run_gate(root)
    finally:
        S.write_replace_atomic = orig_w
    common_assert(c, "S7 journal write-back failure", root, P, db_rec, snap,
                  gate, called, ui, db)
    c.check("S7 journal kept (not deleted) & unchanged",
            opf.exists() and opf.read_text(encoding="utf-8") == op_str)
    c.check("S7 no leftover temp file in ops_journal",
            not [p for p in jdir.glob("*.tmp")])

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
