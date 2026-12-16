# -*- coding: utf-8 -*-
"""第三轮 P0 验证：reconcile 文件删除/改名/移动边界（归属证明 + needs_user 阻断）。

覆盖：
- import_move / import_copy tmp 被外部替换（不同内容 / 同身份内容被改 / 同内容不同身份 /
  无 tmp_identity）
- copy_export part 被外部替换 / part 哈希不符仍存在 / part 身份未知 /
  final 已存在且 part 是外部文件 / final 身份未知
- import_move src 删除需要 src_identity 证明；rename_batch tmp/src 需要身份证明
- 所有不确定情况进入 needs_user；外部文件内容/身份/目录快照不变；
  startup_gate 不进入 T10/T11、不迁移、.forced_exit.marker 保留
- 正向对照：哈希+身份都能证明时既有安全路径仍可收敛（删除自有 tmp / part 落定）
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker, StubUI, S, R, make_valid_db, mkroot  # noqa: E402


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


def snap_root(root):
    """除系统文件（锁/forced/attention/backups/ops_journal/DB+wal+shm）外的文件内容快照。"""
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


def make_root(base, name):
    root = mkroot(os.path.join(base, name), "r")
    db = root / "catalog.db"
    make_valid_db(db, rows=2)
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-exit-round3")
    jdir = root / "ops_journal"
    jdir.mkdir()
    media = root / "media"
    media.mkdir()
    return root, db, P, jdir, media


def put_journal(jdir, op):
    jf = jdir / (op["op_id"] + ".json")
    jf.write_text(json.dumps(op, ensure_ascii=False), encoding="utf-8")
    return jf


def run_gate(root):
    called = []
    ui = StubUI()
    gate = R.startup_gate(
        root, ui=ui,
        library_factory=lambda r: (called.append(1), FakeLib(r))[1])
    return gate, called, ui


def jdir_bytes(jdir):
    return {p.name: p.read_bytes() for p in sorted(jdir.iterdir()) if p.is_file()}


def assert_blocked(c, label, root, db, P, jdir, db_rec, tbl_before,
                   snap_before, med_before, jbytes_before, gate, called, ui):
    c.check("%s: startup_gate blocked/recovery_not_converged" % label,
            gate.status == "blocked" and gate.reason == "recovery_not_converged",
            "%s/%s" % (gate.status, gate.reason))
    c.check("%s: Library factory NOT called (no T11/migration)" % label,
            len(called) == 0)
    normal = [p.name for p in (root / "backups").glob("catalog-*.db")
              if not p.name.startswith("catalog-protect-")]
    protect = [p.name for p in (root / "backups").glob("catalog-protect-*.db")]
    c.check("%s: no T10 normal backup; T3 protect retained" % label,
            normal == [] and len(protect) >= 1, "normal=%s protect=%s" % (normal, protect))
    c.check("%s: forced_exit.marker retained; no recovery marker" % label,
            P["forced"].exists() and not P["marker"].exists())
    c.check("%s: original DB unchanged (identity/size/sha); schema unchanged" % label,
            S.record_matches(P["db"], db_rec) and db_tables(db) == tbl_before)
    c.check("%s: unrelated root files snapshot unchanged" % label,
            snap_root(root) == snap_before)
    c.check("%s: external files content + identity + dir listing unchanged" % label,
            media_state(root / "media") == med_before)
    c.check("%s: valid journal preserved byte-identical (needs_user scene kept)" % label,
            jdir_bytes(jdir) == jbytes_before)
    att = root / "_needs_attention.json"
    c.check("%s: _needs_attention.json records needs_user" % label,
            att.exists() and len(json.loads(att.read_text(encoding="utf-8"))) >= 1)
    c.check("%s: blocked_action kind t10_restricted" % label,
            bool(ui.blocked) and ui.blocked[-1].get("kind") == "t10_restricted")


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_reconcile_file_safety")
    os.makedirs(base, exist_ok=True)
    c = Checker("FILE_SAFETY")

    def prep(name):
        root, db, P, jdir, media = make_root(base, name)
        db_rec = S.file_record(P["db"])
        tbl_before = db_tables(db)
        snap_before = snap_root(root)
        return root, db, P, jdir, media, db_rec, tbl_before, snap_before

    # ---------- 1. import_move tmp 被外部替换为不同内容 ----------
    root, db, P, jdir, media, db_rec, tbl, snap = prep("s1_im_tmp_replaced")
    src = media / "src.jpg"
    src.write_bytes(b"MOVE-SRC-PAYLOAD")
    h = S.sha256_file(src)
    tmp = media / ".op.tmp"
    tmp.write_bytes(b"MOVE-SRC-PAYLOAD")
    ti = S.current_identity(tmp)
    os.remove(tmp)
    tmp.write_bytes(b"EXTERNAL-TMP-CONTENT")
    op = {"op_id": "s1", "kind": "import_move", "state": "verified", "entries": [
        {"idx": 0, "state": "verified", "src": str(src), "tmp": str(tmp),
         "dst": str(media / "dst.jpg"), "hash": h, "batch_id": 1,
         "size": 16, "mtime": 1.0, "width": 10, "height": 10,
         "tmp_identity": ti}]}
    put_journal(jdir, op)
    snap = snap_root(root)
    med_before = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "S1 import_move tmp replaced", root, db, P, jdir,
                   db_rec, tbl, snap, med_before, jb, gate, called, ui)
    c.check("S1 external tmp still exists with external bytes (not deleted)",
            tmp.exists() and tmp.read_bytes() == b"EXTERNAL-TMP-CONTENT")

    # ---------- 2. import_copy tmp 被外部替换 ----------
    root, db, P, jdir, media, db_rec, tbl, snap = prep("s2_ic_tmp_replaced")
    src = media / "src.jpg"
    src.write_bytes(b"COPY-SRC-PAYLOAD")
    h = S.sha256_file(src)
    tmp = media / ".op.tmp"
    tmp.write_bytes(b"COPY-SRC-PAYLOAD")
    ti = S.current_identity(tmp)
    os.remove(tmp)
    tmp.write_bytes(b"EXTERNAL-COPY-TMP")
    op = {"op_id": "s2", "kind": "import_copy", "state": "verified", "entries": [
        {"idx": 0, "state": "verified", "src": str(src), "tmp": str(tmp),
         "dst": str(media / "dst.jpg"), "hash": h, "batch_id": 1,
         "tmp_identity": ti}]}
    put_journal(jdir, op)
    snap = snap_root(root)
    med_before = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "S2 import_copy tmp replaced", root, db, P, jdir,
                   db_rec, tbl, snap, med_before, jb, gate, called, ui)
    c.check("S2 external copy tmp preserved",
            tmp.exists() and tmp.read_bytes() == b"EXTERNAL-COPY-TMP")

    # ---------- 3. import_move tmp 哈希不符（同一文件被改写，身份未变）----------
    root, db, P, jdir, media, db_rec, tbl, snap = prep("s3_im_tmp_hash_mismatch")
    src = media / "src.jpg"
    src.write_bytes(b"SRC-HASH-MISMATCH")
    h = S.sha256_file(src)
    tmp = media / ".op.tmp"
    tmp.write_bytes(b"SRC-HASH-MISMATCH")
    ti = S.current_identity(tmp)
    with open(tmp, "wb") as f:
        f.write(b"CHANGED-CONTENT-SAME-FILE")
    op = {"op_id": "s3", "kind": "import_move", "state": "verified", "entries": [
        {"idx": 0, "state": "verified", "src": str(src), "tmp": str(tmp),
         "dst": str(media / "dst.jpg"), "hash": h, "batch_id": 1,
         "tmp_identity": ti}]}
    put_journal(jdir, op)
    snap = snap_root(root)
    med_before = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "S3 import_move tmp hash mismatch", root, db, P, jdir,
                   db_rec, tbl, snap, med_before, jb, gate, called, ui)
    c.check("S3 tmp with mismatched hash preserved (same identity, modified bytes)",
            tmp.exists() and tmp.read_bytes() == b"CHANGED-CONTENT-SAME-FILE"
            and S.identity_equal(S.current_identity(tmp), ti))

    # ---------- 4. import_move tmp 同内容但身份不同（外部替换同 hash 文件）----------
    root, db, P, jdir, media, db_rec, tbl, snap = prep("s4_im_tmp_identity_diff")
    src = media / "src.jpg"
    src.write_bytes(b"SAME-CONTENT")
    h = S.sha256_file(src)
    tmp = media / ".op.tmp"
    tmp.write_bytes(b"SAME-CONTENT")
    ti = S.current_identity(tmp)
    os.remove(tmp)
    tmp.write_bytes(b"SAME-CONTENT")        # 同 hash，新身份
    op = {"op_id": "s4", "kind": "import_move", "state": "verified", "entries": [
        {"idx": 0, "state": "verified", "src": str(src), "tmp": str(tmp),
         "dst": str(media / "dst.jpg"), "hash": h, "batch_id": 1,
         "tmp_identity": ti}]}
    put_journal(jdir, op)
    snap = snap_root(root)
    med_before = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "S4 import_move tmp identity mismatch", root, db, P, jdir,
                   db_rec, tbl, snap, med_before, jb, gate, called, ui)
    c.check("S4 same-hash external tmp preserved (identity mismatch)",
            tmp.exists() and tmp.read_bytes() == b"SAME-CONTENT"
            and not S.identity_equal(S.current_identity(tmp), ti))

    # ---------- 5. import_move tmp 无 tmp_identity（身份无法确认，hash 匹配）----------
    root, db, P, jdir, media, db_rec, tbl, snap = prep("s5_im_tmp_no_identity")
    src = media / "src.jpg"
    src.write_bytes(b"NO-IDENTITY-PAYLOAD")
    h = S.sha256_file(src)
    tmp = media / ".op.tmp"
    tmp.write_bytes(b"NO-IDENTITY-PAYLOAD")
    op = {"op_id": "s5", "kind": "import_move", "state": "verified", "entries": [
        {"idx": 0, "state": "verified", "src": str(src), "tmp": str(tmp),
         "dst": str(media / "dst.jpg"), "hash": h, "batch_id": 1,
         "src_identity": S.current_identity(src)}]}
    put_journal(jdir, op)
    snap = snap_root(root)
    med_before = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "S5 import_move tmp identity unknown", root, db, P, jdir,
                   db_rec, tbl, snap, med_before, jb, gate, called, ui)
    c.check("S5 tmp preserved when identity not recorded (path alone not proof)",
            tmp.exists() and tmp.read_bytes() == b"NO-IDENTITY-PAYLOAD")

    # ---------- 6. copy_export part 被外部替换（不同内容/身份）----------
    root, db, P, jdir, media, db_rec, tbl, snap = prep("s6_ce_part_replaced")
    part = media / ".part.bin"
    final = media / "final.bin"
    part.write_bytes(b"EXPORT-PAYLOAD")
    h = S.sha256_file(part)
    pi = S.current_identity(part)
    os.remove(part)
    part.write_bytes(b"EXTERNAL-REPLACED-PART")
    op = {"op_id": "s6", "kind": "copy_export", "state": "verified", "entries": [
        {"idx": 0, "state": "dst_ready", "part": str(part), "final": str(final),
         "hash": h, "part_identity": pi}]}
    put_journal(jdir, op)
    snap = snap_root(root)
    med_before = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "S6 copy_export part replaced", root, db, P, jdir,
                   db_rec, tbl, snap, med_before, jb, gate, called, ui)
    c.check("S6 replaced part preserved; final not created",
            part.exists() and part.read_bytes() == b"EXTERNAL-REPLACED-PART"
            and not final.exists())

    # ---------- 7. copy_export final 已存在且 part 是外部文件 ----------
    root, db, P, jdir, media, db_rec, tbl, snap = prep("s7_ce_final_exists_part_external")
    part = media / ".part.bin"
    final = media / "final.bin"
    part.write_bytes(b"EXPORT-OWNED-PAYLOAD")
    h = S.sha256_file(part)
    pi = S.current_identity(part)
    os.rename(part, final)                      # 模拟 part→final 已落定，身份保留
    part.write_bytes(b"EXTERNAL-PART-BESIDE-FINAL")
    op = {"op_id": "s7", "kind": "copy_export", "state": "dst_ready", "entries": [
        {"idx": 0, "state": "dst_ready", "part": str(part), "final": str(final),
         "hash": h, "part_identity": pi}]}
    put_journal(jdir, op)
    snap = snap_root(root)
    med_before = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "S7 copy_export final exists + external part", root, db, P, jdir,
                   db_rec, tbl, snap, med_before, jb, gate, called, ui)
    c.check("S7 final and external part both preserved",
            final.exists() and final.read_bytes() == b"EXPORT-OWNED-PAYLOAD"
            and part.exists() and part.read_bytes() == b"EXTERNAL-PART-BESIDE-FINAL")

    # ---------- 8. copy_export part 哈希不符但文件仍存在（身份同）----------
    root, db, P, jdir, media, db_rec, tbl, snap = prep("s8_ce_hash_mismatch")
    part = media / ".part.bin"
    final = media / "final.bin"
    part.write_bytes(b"EXPORT-ORIGINAL-CONTENT")
    h = "0" * 64
    pi = S.current_identity(part)
    op = {"op_id": "s8", "kind": "copy_export", "state": "verified", "entries": [
        {"idx": 0, "state": "dst_ready", "part": str(part), "final": str(final),
         "hash": h, "part_identity": pi}]}
    put_journal(jdir, op)
    snap = snap_root(root)
    med_before = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "S8 copy_export part hash mismatch", root, db, P, jdir,
                   db_rec, tbl, snap, med_before, jb, gate, called, ui)
    c.check("S8 part with mismatched hash preserved (not deleted)",
            part.exists() and part.read_bytes() == b"EXPORT-ORIGINAL-CONTENT"
            and not final.exists())

    # ---------- 9. copy_export part 无身份记录（hash 匹配也不能动）----------
    root, db, P, jdir, media, db_rec, tbl, snap = prep("s9_ce_part_no_identity")
    part = media / ".part.bin"
    final = media / "final.bin"
    part.write_bytes(b"EXPORT-NO-IDENTITY")
    h = S.sha256_file(part)
    op = {"op_id": "s9", "kind": "copy_export", "state": "verified", "entries": [
        {"idx": 0, "state": "dst_ready", "part": str(part), "final": str(final),
         "hash": h}]}
    put_journal(jdir, op)
    snap = snap_root(root)
    med_before = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "S9 copy_export part identity unknown", root, db, P, jdir,
                   db_rec, tbl, snap, med_before, jb, gate, called, ui)
    c.check("S9 part preserved and not renamed to final when identity unknown",
            part.exists() and part.read_bytes() == b"EXPORT-NO-IDENTITY"
            and not final.exists())

    # ---------- 10. copy_export final 已存在但身份未知 + part 存在 ----------
    root, db, P, jdir, media, db_rec, tbl, snap = prep("s10_ce_final_unknown")
    part = media / ".part.bin"
    final = media / "final.bin"
    final.write_bytes(b"SOME-FINAL-CONTENT")
    part.write_bytes(b"EXTERNAL-PART-OTHER")
    h = S.sha256_file(final)
    op = {"op_id": "s10", "kind": "copy_export", "state": "dst_ready", "entries": [
        {"idx": 0, "state": "dst_ready", "part": str(part), "final": str(final),
         "hash": h}]}
    put_journal(jdir, op)
    snap = snap_root(root)
    med_before = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "S10 copy_export final identity unknown", root, db, P, jdir,
                   db_rec, tbl, snap, med_before, jb, gate, called, ui)
    c.check("S10 final & part preserved when final identity cannot be proven",
            final.exists() and final.read_bytes() == b"SOME-FINAL-CONTENT"
            and part.exists() and part.read_bytes() == b"EXTERNAL-PART-OTHER")

    # ---------- 11. import_move 补删 src 需要 src_identity 证明 ----------
    root, db, P, jdir, media, db_rec, tbl, snap = prep("s11_im_src_no_identity")
    src = media / "src.jpg"
    dst = media / "dst.jpg"
    src.write_bytes(b"SRC-TO-DELETE")
    h = S.sha256_file(src)
    dst.write_bytes(b"SRC-TO-DELETE")
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, file_hash=? WHERE id=1", (str(dst), h))
    con.commit()
    con.close()
    # DB 修改后重新取 db_rec / tbl / snap（场景准备）
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    op = {"op_id": "s11", "kind": "import_move", "state": "dst_ready", "entries": [
        {"idx": 0, "state": "dst_ready", "src": str(src), "dst": str(dst),
         "hash": h, "batch_id": 1}]}
    put_journal(jdir, op)
    snap = snap_root(root)
    med_before = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "S11 import_move src delete without src_identity", root, db, P, jdir,
                   db_rec, tbl, snap, med_before, jb, gate, called, ui)
    c.check("S11 src preserved when src_identity missing (no blind delete)",
            src.exists() and src.read_bytes() == b"SRC-TO-DELETE"
            and dst.exists())

    # ---------- 12. rename_batch tmp 无 tmp_identity（不能凭路径改名为 dst）----------
    root, db, P, jdir, media, db_rec, tbl, snap = prep("s12_rb_tmp_no_identity")
    tmp = media / ".rename.tmp"
    dst = media / "renamed.jpg"
    tmp.write_bytes(b"RENAME-TMP-DATA")
    h = S.sha256_file(tmp)
    op = {"op_id": "s12", "kind": "rename_batch", "state": "planned", "entries": [
        {"idx": 0, "state": "tmp_renamed", "photo_id": 1, "src": str(media / "old.jpg"),
         "tmp": str(tmp), "dst": str(dst), "hash": h}]}
    put_journal(jdir, op)
    snap = snap_root(root)
    med_before = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "S12 rename_batch tmp identity unknown", root, db, P, jdir,
                   db_rec, tbl, snap, med_before, jb, gate, called, ui)
    c.check("S12 tmp preserved; dst not created without identity proof",
            tmp.exists() and tmp.read_bytes() == b"RENAME-TMP-DATA"
            and not dst.exists())

    # ---------- 13. rename_batch src 无 src_identity ----------
    root, db, P, jdir, media, db_rec, tbl, snap = prep("s13_rb_src_no_identity")
    src = media / "old.jpg"
    dst = media / "renamed.jpg"
    src.write_bytes(b"RENAME-SRC-DATA")
    h = S.sha256_file(src)
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET path=?, file_hash=? WHERE id=1", (str(src), h))
    con.commit()
    con.close()
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    op = {"op_id": "s13", "kind": "rename_batch", "state": "planned", "entries": [
        {"idx": 0, "state": "verified", "photo_id": 1, "src": str(src),
         "dst": str(dst), "hash": h}]}
    put_journal(jdir, op)
    snap = snap_root(root)
    med_before = media_state(media)
    jb = jdir_bytes(jdir)
    gate, called, ui = run_gate(root)
    assert_blocked(c, "S13 rename_batch src identity unknown", root, db, P, jdir,
                   db_rec, tbl, snap, med_before, jb, gate, called, ui)
    c.check("S13 src preserved; dst not created without src_identity",
            src.exists() and src.read_bytes() == b"RENAME-SRC-DATA"
            and not dst.exists())

    # ---------- 14. 正向对照：tmp 哈希+身份都匹配 → 允许删自有 tmp 回滚并收敛 ----------
    root, db, P, jdir, media = make_root(base, "s14_positive_tmp_rollback")
    src = media / "src.jpg"
    tmp = media / ".op.tmp"
    src.write_bytes(b"POSITIVE-OWN-TMP")
    h = S.sha256_file(src)
    tmp.write_bytes(b"POSITIVE-OWN-TMP")
    ti = S.current_identity(tmp)
    op = {"op_id": "s14", "kind": "import_copy", "state": "verified", "entries": [
        {"idx": 0, "state": "verified", "src": str(src), "tmp": str(tmp),
         "dst": str(media / "dst.jpg"), "hash": h, "batch_id": 1,
         "tmp_identity": ti, "src_identity": S.current_identity(src)}]}
    put_journal(jdir, op)
    gate, called, ui = run_gate(root)
    c.check("S14 positive: owned tmp (hash+identity) rollback deletes only tmp and converges",
            gate.status == "ready" and len(called) == 1
            and not tmp.exists() and src.exists()
            and not (jdir / "s14.json").exists()
            and not P["forced"].exists(),
            "%s/%s tmp=%s src=%s" % (gate.status, gate.reason, tmp.exists(), src.exists()))
    if gate.library:
        gate.library.close()

    # ---------- 15. 正向对照：copy_export part 哈希+身份匹配 → 无覆盖落定 final ----------
    root, db, P, jdir, media = make_root(base, "s15_positive_part_landing")
    part = media / ".part.bin"
    final = media / "final.bin"
    part.write_bytes(b"POSITIVE-EXPORT")
    h = S.sha256_file(part)
    pi = S.current_identity(part)
    op = {"op_id": "s15", "kind": "copy_export", "state": "verified", "entries": [
        {"idx": 0, "state": "dst_ready", "part": str(part), "final": str(final),
         "hash": h, "part_identity": pi}]}
    put_journal(jdir, op)
    gate, called, ui = run_gate(root)
    c.check("S15 positive: owned part lands to final (no overwrite) and converges",
            gate.status == "ready" and len(called) == 1
            and final.exists() and final.read_bytes() == b"POSITIVE-EXPORT"
            and not part.exists() and not (jdir / "s15.json").exists(),
            "%s/%s final=%s part=%s" % (gate.status, gate.reason,
                                        final.exists(), part.exists()))
    if gate.library:
        gate.library.close()

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
