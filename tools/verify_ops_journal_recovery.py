# -*- coding: utf-8 -*-
"""第四轮验证：B1 恢复端与 B1/B3 操作日志契约闭环（崩溃恢复矩阵 + 旧日志兼容）。

覆盖四类操作（import_copy/import_move/copy_export/rename_batch）：
- 新日志完整身份字段：复制完成后崩溃、重命名完成后崩溃 → 自动收敛/重复恢复
- 身份字段写入前崩溃、身份字段写入后状态更新前崩溃
- 身份字段与实际文件不匹配、路径被其他文件占用
- 旧日志（kind/hash 旧字段，缺少身份字段）→ needs_user、不删文件、不跳过处理；
  已完成/已回滚/已终止历史日志兼容清理；旧 relink 兼容
- needs_user 状态（op/entry）阻止自动恢复继续
- 恢复失败后原始文件、保护备份保留；连续两次恢复幂等
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker, StubUI, S, R, make_valid_db, mkroot  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from app.core import ops_journal as J  # noqa: E402
from app.core.db_reconcile import reconcile_ops_journal  # noqa: E402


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


def write_file(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return S.sha256_file(path)


def snap_root(root):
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


def media_state(media):
    out = {}
    for p in sorted(Path(media).rglob("*")):
        if p.is_file():
            rel = str(p.relative_to(media)).replace("\\", "/")
            out[rel] = {"sha": S.sha256_file(p), "identity": S.current_identity(p)}
    return out


def db_tables(db):
    con = sqlite3.connect(str(db))
    try:
        return sorted((r[0], r[1]) for r in con.execute(
            "SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
    finally:
        con.close()


def query_db(db, sql, args=()):
    con = sqlite3.connect(str(db))
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


def make_root(base, name):
    root = mkroot(os.path.join(base, name), "r")
    db = root / "catalog.db"
    make_valid_db(db, rows=2)
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-exit-round4")
    jdir = root / "ops_journal"
    jdir.mkdir()
    media = root / "media"
    media.mkdir()
    return root, db, P, jdir, media


def run_gate(root):
    called = []
    ui = StubUI()
    gate = R.startup_gate(
        root, ui=ui,
        library_factory=lambda r: (called.append(1), FakeLib(r))[1])
    return gate, called, ui


def jdir_bytes(jdir):
    return {p.name: p.read_bytes() for p in sorted(Path(jdir).iterdir()) if p.is_file()}


def protect_files(root):
    bdir = Path(root) / "backups"
    return sorted(bdir.glob("catalog-protect-*.db")) if bdir.is_dir() else []


def normal_backups(root):
    bdir = Path(root) / "backups"
    if not bdir.is_dir():
        return []
    return sorted(p.name for p in bdir.glob("catalog-*.db")
                  if not p.name.startswith("catalog-protect-"))


def assert_blocked(c, label, root, db, P, jdir, db_rec, tbl_before,
                   snap_before, med_before, jb_before, gate, called, ui):
    c.check("%s: startup_gate blocked/recovery_not_converged" % label,
            gate.status == "blocked" and gate.reason == "recovery_not_converged",
            "%s/%s" % (gate.status, gate.reason))
    c.check("%s: Library factory NOT called (no T11/migration)" % label,
            len(called) == 0)
    c.check("%s: no T10 normal backup; T3 protect retained" % label,
            normal_backups(root) == [] and len(protect_files(root)) >= 1)
    c.check("%s: forced marker retained; no recovery marker" % label,
            P["forced"].exists() and not P["marker"].exists())
    c.check("%s: original DB unchanged; schema unchanged" % label,
            S.record_matches(P["db"], db_rec) and db_tables(db) == tbl_before)
    c.check("%s: unrelated files & media (sha+identity) unchanged" % label,
            snap_root(root) == snap_before and media_state(root / "media") == med_before)
    c.check("%s: journal preserved byte-identical (no delete/rewrite)" % label,
            jdir_bytes(jdir) == jb_before)
    c.check("%s: _needs_attention.json recorded needs_user" % label,
            (root / "_needs_attention.json").exists())
    c.check("%s: blocked_action kind t10_restricted" % label,
            bool(ui.blocked) and ui.blocked[-1].get("kind") == "t10_restricted")


def assert_ready(c, label, root, P, jdir, gate, called):
    c.check("%s: startup_gate ready, factory called once, forced marker removed" % label,
            gate.status == "ready" and len(called) == 1
            and not P["forced"].exists(), "%s/%s called=%d" % (
                gate.status, gate.reason, len(called)))
    c.check("%s: journal removed after convergence" % label,
            not list(Path(jdir).glob("*.json")))


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_ops_journal_recovery")
    os.makedirs(base, exist_ok=True)
    c = Checker("OPS_JOURNAL_RECOVERY")

    # ================= R1: import_copy 复制完成、状态更新前崩溃 =================
    root, db, P, jdir, media = make_root(base, "r1_ic_copy_complete")
    src = media / "src.jpg"
    dst = media / "dst.jpg"
    tmp = media / ".dst.tmp"
    payload = b"R1-IMPORT-COPY-PAYLOAD"
    h = write_file(src, payload)
    op = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(dst), "tmp": str(tmp),
        "expected_hash": h, "batch_id": 1}])
    J.record_src_identity(root, op, 0)
    fd, ti = J.exclusive_create_temp(tmp)
    os.write(fd, payload)
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, tmp, "tmp_identity",
                           expected_identity=ti, path_field="tmp")
    # crash here: copy complete + tmp_identity persisted, state still verified
    gate, called, ui = run_gate(root)
    assert_ready(c, "R1 import_copy copy-complete crash", root, P, jdir, gate, called)
    rows = query_db(db, "SELECT id,path,file_hash FROM photos WHERE path=?", (str(dst),))
    c.check("R1: tmp landed to dst with identity preserved; DB registered; src intact",
            dst.exists() and S.sha256_file(dst) == h
            and S.identity_equal(S.current_identity(dst), ti)
            and not tmp.exists() and src.exists()
            and len(rows) == 1 and rows[0]["file_hash"] == h)
    if gate.library:
        gate.library.close()

    # ================= R2: 身份字段写入后、复制未完成（内容 hash 不符）崩=================
    root, db, P, jdir, media = make_root(base, "r2_ic_identity_partial")
    src = media / "src.jpg"
    dst = media / "dst.jpg"
    tmp = media / ".dst.tmp"
    h = write_file(src, b"R2-COMPLETE-CONTENT")
    op = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(dst), "tmp": str(tmp),
        "expected_hash": h, "batch_id": 1}])
    J.record_src_identity(root, op, 0)
    fd, ti = J.exclusive_create_temp(tmp)
    os.write(fd, b"PARTIAL-ONLY")
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, tmp, "tmp_identity",
                           expected_identity=ti, path_field="tmp")
    # crash: tmp identity recorded but hash mismatch -> needs_user, preserve
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R2 identity written before copy complete", root, db, P, jdir,
                   db_rec, tbl, snap, med, jb, gate, called, ui)
    c.check("R2: partial tmp preserved with identity; src untouched; dst absent",
            tmp.exists() and tmp.read_bytes() == b"PARTIAL-ONLY"
            and S.identity_equal(S.current_identity(tmp), ti)
            and src.exists() and not dst.exists())
    if gate.library:
        gate.library.close()

    # ================= R2b: 新契约日志在身份字段写入前崩溃 =================
    root, db, P, jdir, media = make_root(base, "r2b_newlog_before_identity")
    src = media / "src.jpg"
    dst = media / "dst.jpg"
    tmp = media / ".dst.tmp"
    payload = b"R2B-FULL-CONTENT-NO-TMP-IDENTITY"
    h = write_file(src, payload)
    op = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(dst), "tmp": str(tmp),
        "expected_hash": h, "batch_id": 1}])
    J.start_operation(root, op)
    J.record_src_identity(root, op, 0)
    # 复制内容已写完，但 tmp_identity 尚未写入日志时崩溃
    write_file(tmp, payload)
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R2b new log crash before tmp_identity persisted", root, db, P,
                   jdir, db_rec, tbl, snap, med, jb, gate, called, ui)
    c.check("R2b: tmp with full hash but no recorded identity preserved; dst absent",
            tmp.exists() and tmp.read_bytes() == payload and not dst.exists())
    if gate.library:
        gate.library.close()

    # ================= R3: import_move 复制完成后崩溃（tmp_ready）=================
    root, db, P, jdir, media = make_root(base, "r3_im_copy_complete")
    src = media / "m_src.jpg"
    dst = media / "m_dst.jpg"
    tmp = media / ".m_dst.tmp"
    payload = b"R3-IMPORT-MOVE"
    h = write_file(src, payload)
    op = J.create_operation(root, "import_move", [{
        "src": str(src), "dst": str(dst), "tmp": str(tmp),
        "expected_hash": h, "batch_id": 1}])
    J.record_src_identity(root, op, 0)
    fd, ti = J.exclusive_create_temp(tmp)
    os.write(fd, payload)
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, tmp, "tmp_identity",
                           expected_identity=ti, path_field="tmp")
    J.verify_copy_complete(root, op, 0, tmp, identity_field="tmp_identity",
                           state="tmp_ready")
    gate, called, ui = run_gate(root)
    assert_ready(c, "R3 import_move copy-complete crash", root, P, jdir, gate, called)
    rows = query_db(db, "SELECT id,path,file_hash FROM photos WHERE path=?", (str(dst),))
    c.check("R3: import_move landed, DB registered, verified src deleted, tmp gone",
            dst.exists() and S.sha256_file(dst) == h
            and S.identity_equal(S.current_identity(dst), ti)
            and not tmp.exists() and not src.exists()
            and len(rows) == 1 and rows[0]["file_hash"] == h)
    if gate.library:
        gate.library.close()

    # ================= R4: import_move 重命名完成后崩溃（日志未更新）===========
    root, db, P, jdir, media = make_root(base, "r4_im_rename_complete")
    src = media / "m_src.jpg"
    dst = media / "m_dst.jpg"
    tmp = media / ".m_dst.tmp"
    payload = b"R4-IMPORT-MOVE-RENAME"
    h = write_file(src, payload)
    op = J.create_operation(root, "import_move", [{
        "src": str(src), "dst": str(dst), "tmp": str(tmp),
        "expected_hash": h, "batch_id": 1}])
    J.record_src_identity(root, op, 0)
    fd, ti = J.exclusive_create_temp(tmp)
    os.write(fd, payload)
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, tmp, "tmp_identity",
                           expected_identity=ti, path_field="tmp")
    J.verify_copy_complete(root, op, 0, tmp, identity_field="tmp_identity",
                           state="tmp_ready")
    os.rename(tmp, dst)            # crash after rename, before journal update
    gate, called, ui = run_gate(root)
    assert_ready(c, "R4 import_move rename-complete crash", root, P, jdir, gate, called)
    rows = query_db(db, "SELECT path,file_hash FROM photos WHERE path=?", (str(dst),))
    c.check("R4: dst identity matches tmp_identity; DB registered; src deleted after verify",
            dst.exists() and S.identity_equal(S.current_identity(dst), ti)
            and not src.exists() and len(rows) == 1 and rows[0]["file_hash"] == h)
    if gate.library:
        gate.library.close()

    # ================= R5: import_copy 重命名完成后崩溃（日志未更新）===========
    root, db, P, jdir, media = make_root(base, "r5_ic_rename_complete")
    src = media / "src.jpg"
    dst = media / "dst.jpg"
    tmp = media / ".dst.tmp"
    payload = b"R5-IMPORT-COPY-RENAME"
    h = write_file(src, payload)
    op = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(dst), "tmp": str(tmp),
        "expected_hash": h, "batch_id": 1}])
    J.record_src_identity(root, op, 0)
    fd, ti = J.exclusive_create_temp(tmp)
    os.write(fd, payload)
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, tmp, "tmp_identity",
                           expected_identity=ti, path_field="tmp")
    J.verify_copy_complete(root, op, 0, tmp, identity_field="tmp_identity",
                           state="tmp_ready")
    os.rename(tmp, dst)            # crash after rename, before journal update
    gate, called, ui = run_gate(root)
    assert_ready(c, "R5 import_copy rename-complete crash", root, P, jdir, gate, called)
    rows = query_db(db, "SELECT path,file_hash FROM photos WHERE path=?", (str(dst),))
    c.check("R5: dst identity matches tmp_identity; DB registered; src intact (copy mode)",
            dst.exists() and S.identity_equal(S.current_identity(dst), ti)
            and src.exists() and len(rows) == 1 and rows[0]["file_hash"] == h)
    if gate.library:
        gate.library.close()

    # ================= R6: copy_export 复制完成后崩溃（part_ready）===============
    root, db, P, jdir, media = make_root(base, "r6_ce_part_ready")
    src = media / "photo.jpg"
    dst = media / "export.jpg"
    part = media / ".export.btpart"
    payload = b"R6-COPY-EXPORT"
    h = write_file(src, payload)
    op = J.create_operation(root, "copy_export", [{
        "src": str(src), "dst": str(dst), "part": str(part),
        "expected_hash": h}])
    J.record_src_identity(root, op, 0)
    fd, pi = J.exclusive_create_temp(part)
    os.write(fd, payload)
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, part, "part_identity",
                           expected_identity=pi, path_field="part")
    J.verify_copy_complete(root, op, 0, part, identity_field="part_identity",
                           state="part_ready")
    gate, called, ui = run_gate(root)
    assert_ready(c, "R6 copy_export part_ready crash", root, P, jdir, gate, called)
    c.check("R6: part landed to final with same identity; src unchanged",
            dst.exists() and S.sha256_file(dst) == h
            and S.identity_equal(S.current_identity(dst), pi)
            and not part.exists() and src.exists())
    if gate.library:
        gate.library.close()

    # ================= R7: copy_export 重命名完成后崩溃（日志未更新）===========
    root, db, P, jdir, media = make_root(base, "r7_ce_rename_complete")
    src = media / "photo.jpg"
    dst = media / "export.jpg"
    part = media / ".export.btpart"
    payload = b"R7-COPY-EXPORT-RENAME"
    h = write_file(src, payload)
    op = J.create_operation(root, "copy_export", [{
        "src": str(src), "dst": str(dst), "part": str(part),
        "expected_hash": h}])
    J.record_src_identity(root, op, 0)
    fd, pi = J.exclusive_create_temp(part)
    os.write(fd, payload)
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, part, "part_identity",
                           expected_identity=pi, path_field="part")
    J.verify_copy_complete(root, op, 0, part, identity_field="part_identity",
                           state="part_ready")
    os.rename(part, dst)           # crash after rename, before journal update
    gate, called, ui = run_gate(root)
    assert_ready(c, "R7 copy_export rename-complete crash", root, P, jdir, gate, called)
    c.check("R7: final verified via part_identity+hash; src unchanged; part gone",
            dst.exists() and S.identity_equal(S.current_identity(dst), pi)
            and S.sha256_file(dst) == h and not part.exists() and src.exists())
    if gate.library:
        gate.library.close()

    # ================= R8: rename_batch 重命名完成后崩溃（日志未更新）===========
    root, db, P, jdir, media = make_root(base, "r8_rb_rename_complete")
    src = media / "old.jpg"
    dst = media / "new.jpg"
    payload = b"R8-RENAME-BATCH"
    h = write_file(src, payload)
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, file_hash=? WHERE id=1", (str(src), h))
    con.commit()
    con.close()
    op = J.create_operation(root, "rename_batch", [{
        "src": str(src), "dst": str(dst), "photo_id": 1, "expected_hash": h}])
    J.record_src_identity(root, op, 0)
    si = op["entries"][0]["src_identity"]
    os.rename(src, dst)            # crash after rename, before journal update
    gate, called, ui = run_gate(root)
    assert_ready(c, "R8 rename_batch rename-complete crash", root, P, jdir, gate, called)
    rows = query_db(db, "SELECT path FROM photos WHERE id=1")
    c.check("R8: dst identity matches src_identity; DB path updated to dst; src gone",
            dst.exists() and S.identity_equal(S.current_identity(dst), si)
            and not src.exists() and rows and rows[0]["path"] == str(dst))
    if gate.library:
        gate.library.close()

    # ================= R8b: rename_batch 两阶段 tmp 已改名但 tmp_identity 未写=== 
    root, db, P, jdir, media = make_root(base, "r8b_rb_two_phase_crash")
    src = media / "old2.jpg"
    tmp = media / ".old2.tmp"
    dst = media / "new2.jpg"
    payload = b"R8B-TWO-PHASE"
    h = write_file(src, payload)
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, file_hash=? WHERE id=1", (str(src), h))
    con.commit()
    con.close()
    op = J.create_operation(root, "rename_batch", [{
        "src": str(src), "tmp": str(tmp), "dst": str(dst),
        "photo_id": 1, "expected_hash": h}])
    J.record_src_identity(root, op, 0)
    si = op["entries"][0]["src_identity"]
    os.rename(src, tmp)             # crash after src->tmp, before tmp_identity persisted
    gate, called, ui = run_gate(root)
    assert_ready(c, "R8b rename_batch two-phase tmp crash", root, P, jdir, gate, called)
    rows = query_db(db, "SELECT path FROM photos WHERE id=1")
    c.check("R8b: tmp verified against src_identity then landed; DB path updated",
            dst.exists() and S.identity_equal(S.current_identity(dst), si)
            and not tmp.exists() and not src.exists()
            and rows and rows[0]["path"] == str(dst))
    if gate.library:
        gate.library.close()

    # ================= R9: rename_batch 目标被其他同内容文件占用 =================
    root, db, P, jdir, media = make_root(base, "r9_rb_dst_occupied")
    payload = b"R9-SAME-CONTENT-OTHER-FILE"
    orig = media / "orig.jpg"
    h = write_file(orig, payload)
    si = S.current_identity(orig)
    os.remove(orig)
    src = media / "old_missing.jpg"
    dst = media / "new_occupied.jpg"
    write_file(dst, payload)       # 同 hash，不同文件对象
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, file_hash=? WHERE id=1", (str(src), h))
    con.commit()
    con.close()
    jpath = jdir / "r9.json"
    jpath.write_text(json.dumps({
        "contract_version": 2, "op_id": "r9", "op_type": "rename_batch",
        "state": "running", "created_at": J.now_iso(), "updated_at": J.now_iso(),
        "entries": [{"idx": 0, "state": "verified", "src": str(src),
                     "dst": str(dst), "photo_id": 1, "expected_hash": h,
                     "src_identity": si}]}), encoding="utf-8")
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R9 rename dst occupied by same-hash other file", root, db, P,
                   jdir, db_rec, tbl, snap, med, jb, gate, called, ui)
    rows = query_db(db, "SELECT path FROM photos WHERE id=1")
    c.check("R9: DB path unchanged; occupied dst preserved (do not claim rename success)",
            rows and rows[0]["path"] == str(src)
            and dst.exists() and S.sha256_file(dst) == h)

    # ================= R9b: import_copy 目标路径被其他内容文件占用 =================
    root, db, P, jdir, media = make_root(base, "r9b_ic_dst_occupied")
    src = media / "src.jpg"
    dst = media / "dst.jpg"
    tmp = media / ".dst.tmp"
    payload = b"R9B-OWNED-TMP"
    h = write_file(src, payload)
    op = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(dst), "tmp": str(tmp),
        "expected_hash": h, "batch_id": 1}])
    J.record_src_identity(root, op, 0)
    fd, ti = J.exclusive_create_temp(tmp)
    os.write(fd, payload)
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, tmp, "tmp_identity",
                           expected_identity=ti, path_field="tmp")
    J.verify_copy_complete(root, op, 0, tmp, identity_field="tmp_identity",
                           state="tmp_ready")
    write_file(dst, b"USER-OCCUPIED-DIFFERENT-CONTENT")
    dst_ident = S.current_identity(dst)
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R9b import_copy dst occupied by other content", root, db, P,
                   jdir, db_rec, tbl, snap, med, jb, gate, called, ui)
    c.check("R9b: occupied dst and owned tmp both preserved (no overwrite/delete)",
            dst.exists() and dst.read_bytes() == b"USER-OCCUPIED-DIFFERENT-CONTENT"
            and S.identity_equal(S.current_identity(dst), dst_ident)
            and tmp.exists() and tmp.read_bytes() == payload)

    # ================= R10: 身份字段与实际文件不匹配 =================
    root, db, P, jdir, media = make_root(base, "r10_identity_mismatch")
    src = media / "src.jpg"
    tmp = media / ".dst.tmp"
    dst = media / "dst.jpg"
    payload = b"R10-IDENTITY-MISMATCH"
    h = write_file(src, payload)
    write_file(tmp, payload)       # tmp exists with same content but different object
    other = media / "other.jpg"
    write_file(other, payload)
    ti_other = S.current_identity(other)
    tmp_ident_before = S.current_identity(tmp)
    jpath = jdir / "r10.json"
    jpath.write_text(json.dumps({
        "contract_version": 2, "op_id": "r10", "op_type": "import_copy",
        "state": "running", "created_at": J.now_iso(), "updated_at": J.now_iso(),
        "entries": [{"idx": 0, "state": "verified", "src": str(src),
                     "dst": str(dst), "tmp": str(tmp), "expected_hash": h,
                     "batch_id": 1, "src_identity": S.current_identity(src),
                     "tmp_identity": ti_other}]}), encoding="utf-8")
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R10 identity fields mismatch actual file", root, db, P, jdir,
                   db_rec, tbl, snap, med, jb, gate, called, ui)
    c.check("R10: mismatched tmp preserved (same content+identity); dst not created; src preserved",
            tmp.exists() and tmp.read_bytes() == payload
            and S.identity_equal(S.current_identity(tmp), tmp_ident_before)
            and not dst.exists() and src.exists())

    # ================= R11: copy_export part 身份不符 =================
    root, db, P, jdir, media = make_root(base, "r11_ce_part_mismatch")
    src = media / "photo.jpg"
    part = media / ".part"
    dst = media / "final.jpg"
    payload = b"R11-PART-MISMATCH"
    h = write_file(src, payload)
    write_file(part, payload)
    other = media / "other.jpg"
    write_file(other, payload)
    jpath = jdir / "r11.json"
    jpath.write_text(json.dumps({
        "contract_version": 2, "op_id": "r11", "op_type": "copy_export",
        "state": "running", "created_at": J.now_iso(), "updated_at": J.now_iso(),
        "entries": [{"idx": 0, "state": "part_ready", "src": str(src),
                     "part": str(part), "dst": str(dst), "expected_hash": h,
                     "part_identity": S.current_identity(other)}]}), encoding="utf-8")
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R11 copy_export part identity mismatch", root, db, P, jdir,
                   db_rec, tbl, snap, med, jb, gate, called, ui)
    c.check("R11: part preserved; final not created",
            part.exists() and part.read_bytes() == payload and not dst.exists())

    # ================= R12: 旧日志缺少身份字段（kind/hash 旧字段）=================
    # R12a old import_copy
    root, db, P, jdir, media = make_root(base, "r12a_old_import_copy")
    src = media / "src.jpg"
    tmp = media / ".tmp"
    dst = media / "dst.jpg"
    payload = b"R12-OLD-IMPORT"
    h = write_file(src, payload)
    write_file(tmp, payload)
    jpath = jdir / "old1.json"
    jpath.write_text(json.dumps({
        "op_id": "old1", "kind": "import_copy", "state": "verified",
        "entries": [{"idx": 0, "state": "verified", "src": str(src),
                     "tmp": str(tmp), "dst": str(dst), "hash": h,
                     "batch_id": 1}]}), encoding="utf-8")
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R12a old import_copy missing identity", root, db, P, jdir,
                   db_rec, tbl, snap, med, jb, gate, called, ui)
    c.check("R12a: old tmp preserved (no ownership guess), src preserved, dst absent",
            tmp.exists() and tmp.read_bytes() == payload and src.exists() and not dst.exists())

    # R12b old rename_batch dst exists, no identity
    root, db, P, jdir, media = make_root(base, "r12b_old_rename")
    old_p = media / "old.jpg"
    dst = media / "new.jpg"
    payload = b"R12-OLD-RENAME"
    h = write_file(dst, payload)
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, file_hash=? WHERE id=1", (str(old_p), h))
    con.commit()
    con.close()
    jpath = jdir / "old2.json"
    jpath.write_text(json.dumps({
        "op_id": "old2", "kind": "rename_batch", "state": "files_done",
        "entries": [{"idx": 0, "state": "dst_renamed", "photo_id": 1,
                     "src": str(old_p), "dst": str(dst), "hash": h}]}),
        encoding="utf-8")
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R12b old rename_batch missing identity", root, db, P, jdir,
                   db_rec, tbl, snap, med, jb, gate, called, ui)
    rows = query_db(db, "SELECT path FROM photos WHERE id=1")
    c.check("R12b: old rename NOT accepted by path alone; DB path unchanged; dst preserved",
            rows and rows[0]["path"] == str(old_p)
            and dst.exists() and S.sha256_file(dst) == h)

    # R12c old copy_export final+part present, no identity
    root, db, P, jdir, media = make_root(base, "r12c_old_export")
    final = media / "final.jpg"
    part = media / ".part"
    payload = b"R12-OLD-EXPORT"
    h = write_file(final, payload)
    write_file(part, payload)
    jpath = jdir / "old3.json"
    jpath.write_text(json.dumps({
        "op_id": "old3", "kind": "copy_export", "state": "dst_ready",
        "entries": [{"idx": 0, "state": "dst_ready", "part": str(part),
                     "final": str(final), "hash": h}]}), encoding="utf-8")
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R12c old copy_export missing identity", root, db, P, jdir,
                   db_rec, tbl, snap, med, jb, gate, called, ui)
    c.check("R12c: final & part both preserved (no blind part delete)",
            final.exists() and final.read_bytes() == payload
            and part.exists() and part.read_bytes() == payload)

    # R12d old terminal log (no hash/identity) compatible cleanup
    root, db, P, jdir, media = make_root(base, "r12d_old_terminal")
    jpath = jdir / "old4.json"
    jpath.write_text(json.dumps({
        "op_id": "old4", "kind": "relink", "state": "done",
        "entries": [{"idx": 0, "state": "done"}]}), encoding="utf-8")
    gate, called, ui = run_gate(root)
    c.check("R12d old terminal log: accepted/cleaned without identity; startup ready",
            gate.status == "ready" and len(called) == 1
            and not jpath.exists() and not P["forced"].exists(),
            "%s/%s" % (gate.status, gate.reason))
    if gate.library:
        gate.library.close()

    # R12e old relink legacy fields still works
    root, db, P, jdir, media = make_root(base, "r12e_old_relink")
    oldp = str(media / "a.jpg")
    newp = media / "b.jpg"
    payload = b"R12-OLD-RELINK"
    h = write_file(newp, payload)
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, file_hash=? WHERE id=1", (oldp, h))
    con.commit()
    con.close()
    jpath = jdir / "old5.json"
    jpath.write_text(json.dumps({
        "op_id": "old5", "kind": "relink", "state": "verified",
        "entries": [{"idx": 0, "state": "verified", "photo_id": 1,
                     "old_path": oldp, "new_path": str(newp), "hash": h}]}),
        encoding="utf-8")
    gate, called, ui = run_gate(root)
    rows = query_db(db, "SELECT path FROM photos WHERE id=1")
    c.check("R12e old relink (kind/hash aliases) still recovers DB path",
            gate.status == "ready" and len(called) == 1
            and rows and rows[0]["path"] == str(newp)
            and not jpath.exists(), "%s/%s" % (gate.status, gate.reason))
    if gate.library:
        gate.library.close()

    # R12f old planned no-op (no file changes) safe close
    root, db, P, jdir, media = make_root(base, "r12f_old_planned_noop")
    src = media / "src.jpg"
    payload = b"R12-PLANNED-NOOP"
    h = write_file(src, payload)
    jpath = jdir / "old6.json"
    jpath.write_text(json.dumps({
        "op_id": "old6", "kind": "import_move", "state": "planned",
        "entries": [{"idx": 0, "state": "planned", "src": str(src),
                     "dst": str(media / "dst.jpg"), "hash": h,
                     "batch_id": 1}]}), encoding="utf-8")
    gate, called, ui = run_gate(root)
    c.check("R12f old planned no-op: safely closed without file action; src untouched",
            gate.status == "ready" and len(called) == 1 and not jpath.exists()
            and src.exists() and src.read_bytes() == payload
            and not (media / "dst.jpg").exists(),
            "%s/%s" % (gate.status, gate.reason))
    if gate.library:
        gate.library.close()

    # ================= R13: needs_user 状态阻止自动恢复继续 =================
    # R13a entry state needs_user mixed with otherwise-recoverable entry
    root, db, P, jdir, media = make_root(base, "r13a_entry_needs_user")
    src1 = media / "s1.jpg"
    dst1 = media / "d1.jpg"
    tmp1 = media / ".d1.tmp"
    payload1 = b"R13-OWNED-TMP-MUST-NOT-LAND"
    h1 = write_file(src1, payload1)
    h2 = "a" * 64
    op = J.create_operation(root, "import_copy", [
        {"idx": 0, "state": "needs_user", "src": str(media / "n.jpg"),
         "dst": str(media / "n_dst.jpg"), "expected_hash": h2, "batch_id": 1},
        {"idx": 1, "state": "planned", "src": str(src1), "dst": str(dst1),
         "tmp": str(tmp1), "expected_hash": h1, "batch_id": 1},
    ])
    J.record_src_identity(root, op, 1)
    fd, ti = J.exclusive_create_temp(tmp1)
    os.write(fd, payload1)
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 1, tmp1, "tmp_identity",
                           expected_identity=ti, path_field="tmp")
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R13a entry needs_user blocks whole journal", root, db, P, jdir,
                   db_rec, tbl, snap, med, jb, gate, called, ui)
    c.check("R13a: recoverable second entry NOT processed (tmp not landed, no DB row)",
            tmp1.exists() and tmp1.read_bytes() == payload1 and not dst1.exists()
            and query_db(db, "SELECT id FROM photos WHERE path=?", (str(dst1),)) == [])

    # R13b op state needs_user
    root, db, P, jdir, media = make_root(base, "r13b_op_needs_user")
    src1 = media / "s1.jpg"
    dst1 = media / "d1.jpg"
    tmp1 = media / ".d1.tmp"
    payload1 = b"R13-OP-NEEDS-USER"
    h1 = write_file(src1, payload1)
    op = J.create_operation(root, "import_copy", [{
        "src": str(src1), "dst": str(dst1), "tmp": str(tmp1),
        "expected_hash": h1, "batch_id": 1}])
    J.record_src_identity(root, op, 0)
    fd, ti = J.exclusive_create_temp(tmp1)
    os.write(fd, payload1)
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, tmp1, "tmp_identity",
                           expected_identity=ti, path_field="tmp")
    J.set_op_state(root, op, "needs_user")
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R13b op needs_user blocks automatic recovery", root, db, P, jdir,
                   db_rec, tbl, snap, med, jb, gate, called, ui)
    c.check("R13b: no file/DB action when op state needs_user",
            tmp1.exists() and not dst1.exists()
            and query_db(db, "SELECT id FROM photos WHERE path=?", (str(dst1),)) == [])

    # ================= R14: 重复恢复幂等 + 失败后原文/备份保留 =================
    # R14a positive repeat: reuse R1 root? R1 root already ready; run reconcile & gate again
    root, db, P, jdir, media = make_root(base, "r14a_repeat_positive")
    src = media / "src.jpg"
    dst = media / "dst.jpg"
    tmp = media / ".dst.tmp"
    payload = b"R14-POSITIVE-REPEAT"
    h = write_file(src, payload)
    op = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(dst), "tmp": str(tmp),
        "expected_hash": h, "batch_id": 1}])
    J.record_src_identity(root, op, 0)
    fd, ti = J.exclusive_create_temp(tmp)
    os.write(fd, payload)
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, tmp, "tmp_identity",
                           expected_identity=ti, path_field="tmp")
    gate1, called1, ui1 = run_gate(root)
    c.check("R14a: first recovery completes", gate1.status == "ready" and len(called1) == 1)
    if gate1.library:
        gate1.library.close()
    r1 = reconcile_ops_journal(root)
    db_rec = S.file_record(P["db"])
    snap = snap_root(root)
    med = media_state(media)
    gate2, called2, ui2 = run_gate(root)
    c.check("R14a: repeated recovery no-op/idempotent (converged True processed 0; ready; files unchanged)",
            r1.get("converged") is True and r1.get("processed", 0) == 0
            and gate2.status == "ready" and not P["forced"].exists()
            and S.record_matches(P["db"], db_rec)
            and snap_root(root) == snap and media_state(media) == med)
    if gate2.library:
        gate2.library.close()

    # R14b failure repeat preserves originals & protect backup
    root, db, P, jdir, media = make_root(base, "r14b_repeat_failure")
    src = media / "src.jpg"
    dst = media / "dst.jpg"
    tmp = media / ".dst.tmp"
    h = write_file(src, b"R14-FAIL-COMPLETE")
    op = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(dst), "tmp": str(tmp),
        "expected_hash": h, "batch_id": 1}])
    J.record_src_identity(root, op, 0)
    fd, ti = J.exclusive_create_temp(tmp)
    os.write(fd, b"R14-PARTIAL")
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, tmp, "tmp_identity",
                           expected_identity=ti, path_field="tmp")
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate1, called1, ui1 = run_gate(root)
    assert_blocked(c, "R14b first failure blocked", root, db, P, jdir,
                   db_rec, tbl, snap, med, jb, gate1, called1, ui1)
    protect = protect_files(root)
    protect_recs = {str(p): S.file_record(p) for p in protect}
    # validate backup quick_check
    try:
        S._validate_backup_file(protect[0])
        qc_ok = True
    except Exception:
        qc_ok = False
    c.check("R14b: protect backup exists & quick_check ok before repeat",
            bool(protect) and qc_ok)
    gate2, called2, ui2 = run_gate(root)
    assert_blocked(c, "R14b second recovery still blocked", root, db, P, jdir,
                   db_rec, tbl, snap, med, jb, gate2, called2, ui2)
    c.check("R14b: original source/tmp preserved; protect backup unchanged; forced marker kept",
            src.exists() and src.read_bytes() == b"R14-FAIL-COMPLETE"
            and tmp.exists() and tmp.read_bytes() == b"R14-PARTIAL"
            and all(S.record_matches(p, rec) for p, rec in protect_recs.items())
            and P["forced"].exists() and not P["marker"].exists())
    if gate1.library:
        gate1.library.close()
    if gate2.library:
        gate2.library.close()

    # ================= R15: db_file_hash 校验/回退/冲突/非法 =================
    import hashlib
    root, db, P, jdir, media = make_root(base, "r15a_db_hash_40_trim")
    src = media / "src.jpg"
    dst = media / "dst.jpg"
    tmp = media / ".dst.tmp"
    payload = b"R15-DB-HASH-40"
    h = write_file(src, payload)
    dbh = hashlib.sha1(payload).hexdigest()
    op = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(dst), "tmp": str(tmp),
        "expected_hash": h, "db_file_hash": "  " + dbh + "  ",
        "batch_id": 1}])
    J.record_src_identity(root, op, 0)
    fd, ti = J.exclusive_create_temp(tmp)
    os.write(fd, payload)
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, tmp, "tmp_identity",
                           expected_identity=ti, path_field="tmp")
    gate, called, ui = run_gate(root)
    assert_ready(c, "R15a db_file_hash 40hex (trimmed) recovery", root, P, jdir,
                 gate, called)
    rows = query_db(db, "SELECT file_hash FROM photos WHERE path=?", (str(dst),))
    c.check("R15a: restricted INSERT uses trimmed db_file_hash (40hex), not expected_hash",
            len(rows) == 1 and rows[0]["file_hash"] == dbh
            and rows[0]["file_hash"] != h)
    if gate.library:
        gate.library.close()

    root, db, P, jdir, media = make_root(base, "r15b_db_hash_fallback")
    src = media / "src.jpg"
    dst = media / "dst.jpg"
    tmp = media / ".dst.tmp"
    payload = b"R15-DB-HASH-FALLBACK"
    h = write_file(src, payload)
    op = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(dst), "tmp": str(tmp),
        "expected_hash": h, "batch_id": 1}])
    J.record_src_identity(root, op, 0)
    fd, ti = J.exclusive_create_temp(tmp)
    os.write(fd, payload)
    os.fsync(fd)
    os.close(fd)
    J.record_file_identity(root, op, 0, tmp, "tmp_identity",
                           expected_identity=ti, path_field="tmp")
    gate, called, ui = run_gate(root)
    assert_ready(c, "R15b missing db_file_hash fallback recovery", root, P, jdir,
                 gate, called)
    rows = query_db(db, "SELECT file_hash FROM photos WHERE path=?", (str(dst),))
    c.check("R15b: no db_file_hash falls back to expected_hash for DB row",
            len(rows) == 1 and rows[0]["file_hash"] == h)
    if gate.library:
        gate.library.close()

    root, db, P, jdir, media = make_root(base, "r15c_db_hash_conflict")
    src = media / "src.jpg"
    dst = media / "dst.jpg"
    payload = b"R15-DB-HASH-CONFLICT"
    h = write_file(src, payload)
    dbh = "a" * 40
    write_file(dst, payload)
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, file_hash=? WHERE id=1",
                (str(dst), "b" * 40))
    con.commit()
    con.close()
    op = J.create_operation(root, "import_copy", [{
        "src": str(src), "dst": str(dst), "expected_hash": h,
        "db_file_hash": dbh, "batch_id": 1, "state": "dst_ready",
        "final_identity": S.current_identity(dst)}])
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R15c db_file_hash conflicts with DB row hash", root, db, P,
                   jdir, db_rec, tbl, snap, med, jb, gate, called, ui)
    rows = query_db(db, "SELECT file_hash FROM photos WHERE id=1")
    c.check("R15c: conflicting DB row hash preserved; dst preserved; not silently accepted",
            rows and rows[0]["file_hash"] == "b" * 40
            and dst.exists() and S.sha256_file(dst) == h)

    root, db, P, jdir, media = make_root(base, "r15d_db_hash_invalid")
    src = media / "src.jpg"
    dst = media / "dst.jpg"
    payload = b"R15-BAD-DB-HASH"
    h = write_file(src, payload)
    write_file(dst, payload)
    jpath = jdir / "bad-dbh.json"
    jpath.write_text(json.dumps({
        "contract_version": 2, "op_id": "bad-dbh", "op_type": "import_copy",
        "state": "verified", "created_at": J.now_iso(), "updated_at": J.now_iso(),
        "entries": [{"idx": 0, "state": "verified", "src": str(src),
                     "dst": str(dst), "expected_hash": h,
                     "db_file_hash": "not-a-hash", "batch_id": 1}]}),
        encoding="utf-8")
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R15d invalid db_file_hash journal rejected", root, db, P,
                   jdir, db_rec, tbl, snap, med, jb, gate, called, ui)
    c.check("R15d: invalid db_file_hash journal preserved byte-identical; files untouched",
            jdir_bytes(jdir) == jb and dst.exists() and S.sha256_file(dst) == h)

    # ================= R16: rename_batch photo_id=null 成对附属文件 ==========
    # R16a dst already renamed, no DB rows at src/dst, main raw_path old->new
    root, db, P, jdir, media = make_root(base, "r16a_pair_dst_ok_raw_sync")
    oldraw = media / "old.arw"
    newraw = media / "new.arw"
    payload = b"R16-PAIRED-RAW"
    h = write_file(newraw, payload)
    jp = media / "photo.jpg"
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, raw_path=?, file_hash=? WHERE id=1",
                (str(jp), str(oldraw), "c" * 40))
    con.commit()
    con.close()
    op = J.create_operation(root, "rename_batch", [{
        "src": str(oldraw), "dst": str(newraw), "expected_hash": h,
        "photo_id": None, "main_photo_id": 1, "state": "dst_renamed",
        "final_identity": S.current_identity(newraw)}])
    gate, called, ui = run_gate(root)
    assert_ready(c, "R16a paired photo_id=null dst verified + raw_path sync",
                 root, P, jdir, gate, called)
    row = query_db(db, "SELECT path, raw_path FROM photos WHERE id=1")[0]
    c.check("R16a: raw_path updated old->new via main_photo_id; dst preserved; journal removed",
            row["raw_path"] == str(newraw) and row["path"] == str(jp)
            and newraw.exists() and S.sha256_file(newraw) == h
            and not list(jdir.glob("*.json")))
    if gate.library:
        gate.library.close()

    # R16b DB row still at raw src -> needs_user (not silent done)
    root, db, P, jdir, media = make_root(base, "r16b_pair_db_row_at_src")
    oldraw = media / "old.arw"
    newraw = media / "new.arw"
    payload = b"R16-PAIR-DB-SRC"
    h = write_file(newraw, payload)
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, raw_path=? WHERE id=1",
                (str(media / "photo.jpg"), str(oldraw)))
    con.execute("UPDATE photos SET path=? WHERE id=2", (str(oldraw),))
    con.commit()
    con.close()
    op = J.create_operation(root, "rename_batch", [{
        "src": str(oldraw), "dst": str(newraw), "expected_hash": h,
        "photo_id": None, "main_photo_id": 1, "state": "dst_renamed",
        "final_identity": S.current_identity(newraw)}])
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R16b paired photo_id=null DB row still at src", root, db, P,
                   jdir, db_rec, tbl, snap, med, jb, gate, called, ui)
    rows = query_db(db, "SELECT id,path,raw_path FROM photos WHERE id IN (1,2) ORDER BY id")
    c.check("R16b: DB row at raw src preserved; raw_path unchanged; dst preserved",
            len(rows) == 2 and rows[1]["path"] == str(oldraw)
            and rows[0]["raw_path"] == str(oldraw)
            and newraw.exists() and S.sha256_file(newraw) == h)

    # R16c DB row still at raw dst -> needs_user (not silent done)
    root, db, P, jdir, media = make_root(base, "r16c_pair_db_row_at_dst")
    oldraw = media / "old.arw"
    newraw = media / "new.arw"
    payload = b"R16-PAIR-DB-DST"
    h = write_file(newraw, payload)
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, raw_path=? WHERE id=1",
                (str(media / "photo.jpg"), str(oldraw)))
    con.execute("UPDATE photos SET path=? WHERE id=2", (str(newraw),))
    con.commit()
    con.close()
    op = J.create_operation(root, "rename_batch", [{
        "src": str(oldraw), "dst": str(newraw), "expected_hash": h,
        "photo_id": None, "main_photo_id": 1, "state": "dst_renamed",
        "final_identity": S.current_identity(newraw)}])
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R16c paired photo_id=null DB row still at dst", root, db, P,
                   jdir, db_rec, tbl, snap, med, jb, gate, called, ui)
    rows = query_db(db, "SELECT id,path FROM photos WHERE id IN (1,2) ORDER BY id")
    c.check("R16c: DB row at raw dst preserved; raw_path unchanged; journal preserved",
            len(rows) == 2 and rows[1]["path"] == str(newraw)
            and newraw.exists() and S.sha256_file(newraw) == h)

    # R16d paired src rename recovery (src present, dst absent) + raw_path sync
    root, db, P, jdir, media = make_root(base, "r16d_pair_src_rename")
    oldraw = media / "old.arw"
    newraw = media / "new.arw"
    payload = b"R16-PAIR-SRC-RENAME"
    h = write_file(oldraw, payload)
    jp = media / "photo.jpg"
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, raw_path=? WHERE id=1",
                (str(jp), str(oldraw)))
    con.commit()
    con.close()
    op = J.create_operation(root, "rename_batch", [{
        "src": str(oldraw), "dst": str(newraw), "expected_hash": h,
        "photo_id": None, "main_photo_id": 1, "state": "verified",
        "src_identity": S.current_identity(oldraw)}])
    gate, called, ui = run_gate(root)
    assert_ready(c, "R16d paired src->dst recovery + raw_path sync", root, P, jdir,
                 gate, called)
    row = query_db(db, "SELECT path, raw_path FROM photos WHERE id=1")[0]
    c.check("R16d: raw renamed with identity/hash verified; DB raw_path updated; src gone",
            newraw.exists() and not oldraw.exists() and S.sha256_file(newraw) == h
            and row["raw_path"] == str(newraw) and row["path"] == str(jp)
            and not list(jdir.glob("*.json")))
    if gate.library:
        gate.library.close()

    # R16e paired tmp branch with DB row at src -> needs_user, no rename
    root, db, P, jdir, media = make_root(base, "r16e_pair_tmp_db_row")
    oldraw = media / "old.arw"
    newraw = media / "new.arw"
    tmp = media / ".old.tmp"
    payload = b"R16-PAIR-TMP"
    h = write_file(tmp, payload)
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, raw_path=? WHERE id=1",
                (str(media / "photo.jpg"), str(oldraw)))
    con.execute("UPDATE photos SET path=? WHERE id=2", (str(oldraw),))
    con.commit()
    con.close()
    op = J.create_operation(root, "rename_batch", [{
        "src": str(oldraw), "tmp": str(tmp), "dst": str(newraw),
        "expected_hash": h, "photo_id": None, "main_photo_id": 1,
        "state": "tmp_renamed", "tmp_identity": S.current_identity(tmp)}])
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R16e paired tmp branch DB row still at src", root, db, P,
                   jdir, db_rec, tbl, snap, med, jb, gate, called, ui)
    c.check("R16e: tmp not renamed to dst when paired DB row remains; tmp preserved",
            tmp.exists() and tmp.read_bytes() == payload and not newraw.exists()
            and not oldraw.exists())

    # ================= R17: 成对 raw_path 历史值/主行缺失 =================
    # R17a unrelated historical raw_path must not be overwritten/deleted
    root, db, P, jdir, media = make_root(base, "r17a_pair_historical_raw")
    oldraw = media / "old.arw"
    newraw = media / "new.arw"
    hist = "D:/history/other.arw"
    payload = b"R17-PAIR-HIST"
    h = write_file(newraw, payload)
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, raw_path=? WHERE id=1",
                (str(media / "photo.jpg"), hist))
    con.commit()
    con.close()
    op = J.create_operation(root, "rename_batch", [{
        "src": str(oldraw), "dst": str(newraw), "expected_hash": h,
        "photo_id": None, "main_photo_id": 1, "state": "dst_renamed",
        "final_identity": S.current_identity(newraw)}])
    gate, called, ui = run_gate(root)
    assert_ready(c, "R17a paired file with unrelated historical raw_path",
                 root, P, jdir, gate, called)
    row = query_db(db, "SELECT raw_path FROM photos WHERE id=1")[0]
    c.check("R17a: historical raw_path preserved unchanged; paired file done",
            row["raw_path"] == hist and newraw.exists()
            and S.sha256_file(newraw) == h)
    if gate.library:
        gate.library.close()

    # R17b main_photo_id row missing -> needs_user
    root, db, P, jdir, media = make_root(base, "r17b_pair_missing_main_row")
    oldraw = media / "old.arw"
    newraw = media / "new.arw"
    payload = b"R17-PAIR-MISSING-MAIN"
    h = write_file(newraw, payload)
    op = J.create_operation(root, "rename_batch", [{
        "src": str(oldraw), "dst": str(newraw), "expected_hash": h,
        "photo_id": None, "main_photo_id": 999, "state": "dst_renamed",
        "final_identity": S.current_identity(newraw)}])
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "R17b paired main_photo_id row missing", root, db, P,
                   jdir, db_rec, tbl, snap, med, jb, gate, called, ui)
    c.check("R17b: paired dst preserved; no rows modified",
            newraw.exists() and S.sha256_file(newraw) == h)

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
