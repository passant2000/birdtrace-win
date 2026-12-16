# -*- coding: utf-8 -*-
"""第三轮 P1 验证：ops_journal 结构/语义完整性（非法日志保留现场 + needs_user 阻断）。

覆盖：entries 为 null / entries 含 null / string / number / entry 缺关键字段 /
字段类型错误 / JSON 合法但语义非法 / 混合合法与非法 entry（不得继续处理）。
每个场景断言：startup_gate blocked/recovery_not_converged；Library factory 未调用；
无 T10 普通备份；.forced_exit.marker 保留；无恢复标记；DB 身份/sha/schema 不变；
外部目录快照不变；日志文件字节原样保留（不删/不改/不改名）；无遗留 tmp；
未执行数据库迁移。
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

    def close(self):
        pass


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


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_journal_integrity")
    os.makedirs(base, exist_ok=True)
    c = Checker("JOURNAL_INTEGRITY")

    H = "a" * 64
    OH = "b" * 64

    def relink_entry(**kw):
        e = {"idx": 0, "state": "verified", "photo_id": 1,
             "old_path": "D:/old.jpg", "new_path": "D:/new.jpg", "hash": H}
        e.update(kw)
        return e

    def import_entry(**kw):
        e = {"idx": 0, "state": "verified", "src": "D:/in/src.jpg",
             "tmp": "D:/in/tmp.part", "dst": "D:/in/dst.jpg", "hash": H,
             "batch_id": 1}
        e.update(kw)
        return e

    cases = [
        ("J1 entries null",
         {"op_id": "j1", "kind": "relink", "entries": None}),
        ("J2 entries contains null",
         {"op_id": "j2", "kind": "relink", "entries": [None]}),
        ("J3 entries contains string",
         {"op_id": "j3", "kind": "relink", "entries": ["not-an-object"]}),
        ("J4 entries contains number",
         {"op_id": "j4", "kind": "relink", "entries": [42]}),
        ("J5 entries is dict",
         {"op_id": "j5", "kind": "relink", "entries": {"0": relink_entry()}}),
        ("J6 entry missing hash",
         {"op_id": "j6", "kind": "relink",
          "entries": [{k: v for k, v in relink_entry().items() if k != "hash"}]}),
        ("J7 entry missing dst (import_copy)",
         {"op_id": "j7", "kind": "import_copy",
          "entries": [{k: v for k, v in import_entry().items()
                       if k not in ("dst", "path")}]}),
        ("J8 entry missing batch_id",
         {"op_id": "j8", "kind": "import_move",
          "entries": [{k: v for k, v in import_entry().items() if k != "batch_id"}]}),
        ("J9 entry missing photo_id (relink)",
         {"op_id": "j9", "kind": "relink",
          "entries": [{k: v for k, v in relink_entry().items() if k != "photo_id"}]}),
        ("J10 entry missing idx",
         {"op_id": "j10", "kind": "relink",
          "entries": [{k: v for k, v in relink_entry().items() if k != "idx"}]}),
        ("J11 field type: idx string",
         {"op_id": "j11", "kind": "relink", "entries": [relink_entry(idx="0")]}),
        ("J12 field type: hash int",
         {"op_id": "j12", "kind": "relink", "entries": [relink_entry(hash=123)]}),
        ("J13 field type: src number",
         {"op_id": "j13", "kind": "import_copy",
          "entries": [import_entry(src=123)]}),
        ("J14 field type: batch_id string",
         {"op_id": "j14", "kind": "import_copy",
          "entries": [import_entry(batch_id="1")]}),
        ("J15 field type: state list",
         {"op_id": "j15", "kind": "relink",
          "entries": [relink_entry(state=["verified"])]}),
        ("J16 field type: tmp_identity string",
         {"op_id": "j16", "kind": "import_copy",
          "entries": [import_entry(tmp_identity="not-a-dict")]}),
        ("J17 semantic: unknown state",
         {"op_id": "j17", "kind": "relink",
          "entries": [relink_entry(state="bogus_state")]}),
        ("J18 semantic: duplicate idx",
         {"op_id": "j18", "kind": "relink",
          "entries": [relink_entry(idx=0), relink_entry(idx=0, old_path="D:/o2.jpg")]}),
        ("J19 semantic: bad hash format",
         {"op_id": "j19", "kind": "relink",
          "entries": [relink_entry(hash="not-a-sha256")]}),
        ("J20 semantic: src == dst",
         {"op_id": "j20", "kind": "import_move",
          "entries": [import_entry(src="D:/same.jpg", dst="D:/same.jpg")]}),
        ("J21 semantic: batch_id <= 0",
         {"op_id": "j21", "kind": "import_copy",
          "entries": [import_entry(batch_id=0)]}),
        ("J22 semantic: op_id missing",
         {"kind": "relink", "entries": [relink_entry()]}),
        ("J23 semantic: root is array",
         [relink_entry()]),
        ("J24 semantic: tmp_identity malformed dict",
         {"op_id": "j24", "kind": "import_copy",
          "entries": [import_entry(tmp_identity={"volume_serial": "x",
                                                  "file_index": 1})]}),
    ]

    for label, op in cases:
        name = "case_%s" % label.split()[0].lower()
        root = mkroot(os.path.join(base, name), "r")
        db = root / "catalog.db"
        make_valid_db(db, rows=2)
        P = S.lib_paths(root)
        P["forced"].write_bytes(b"forced-round3")
        jdir = root / "ops_journal"
        jdir.mkdir()
        media = root / "media"
        media.mkdir()
        ext = media / "external.bin"
        ext.write_bytes(b"EXTERNAL-KEEP")
        jf = jdir / "op.json"
        raw_text = json.dumps(op, ensure_ascii=False, indent=1)
        jf.write_text(raw_text, encoding="utf-8")
        jbytes = jf.read_bytes()
        db_rec = S.file_record(P["db"])
        tbl = db_tables(db)
        snap = snap_root(root)
        med = media_state(media)
        called = []
        ui = StubUI()
        gate = R.startup_gate(
            root, ui=ui,
            library_factory=lambda r: (called.append(1), FakeLib(r))[1])
        c.check("%s: blocked/recovery_not_converged" % label,
                gate.status == "blocked" and gate.reason == "recovery_not_converged",
                "%s/%s" % (gate.status, gate.reason))
        c.check("%s: factory NOT called; no normal backup; protect retained" % label,
                len(called) == 0 and
                [p.name for p in (root / "backups").glob("catalog-*.db")
                 if not p.name.startswith("catalog-protect-")] == [] and
                len([p for p in (root / "backups").glob("catalog-protect-*.db")]) >= 1)
        c.check("%s: forced marker retained; no recovery marker" % label,
                P["forced"].exists() and not P["marker"].exists())
        c.check("%s: DB unchanged (identity/sha) & schema unchanged (no migration)" % label,
                S.record_matches(P["db"], db_rec) and db_tables(db) == tbl)
        c.check("%s: unrelated files & media (sha+identity) unchanged" % label,
                snap_root(root) == snap and media_state(media) == med)
        files_now = sorted(p.name for p in jdir.iterdir())
        c.check("%s: journal preserved byte-identical; no corrupt-rename/tmp" % label,
                files_now == ["op.json"] and jf.read_bytes() == jbytes,
                files_now)
        att = root / "_needs_attention.json"
        att_ok = False
        if att.exists():
            try:
                items = json.loads(att.read_text(encoding="utf-8"))
                att_ok = any(x.get("reason") == "journal_invalid" for x in items
                             if isinstance(x, dict))
            except Exception:
                att_ok = False
        c.check("%s: attention recorded (journal_invalid)" % label, att_ok)
        c.check("%s: blocked_action kind t10_restricted" % label,
                bool(ui.blocked) and ui.blocked[-1].get("kind") == "t10_restricted")

    # ---------- J25 混合合法与非法 entry：不得继续处理同一日志 ----------
    label = "J25 mixed valid+invalid entry not processed"
    root = mkroot(os.path.join(base, "case_j25"), "r")
    db = root / "catalog.db"
    make_valid_db(db, rows=2)
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-round3")
    jdir = root / "ops_journal"
    jdir.mkdir()
    media = root / "media"
    media.mkdir()
    src = media / "src.jpg"
    tmp = media / ".op.tmp"
    src.write_bytes(b"MIXED-VALID-SRC")
    h = S.sha256_file(src)
    tmp.write_bytes(b"MIXED-VALID-SRC")
    ti = S.current_identity(tmp)
    valid_entry = {"idx": 0, "state": "verified", "src": str(src), "tmp": str(tmp),
                   "dst": str(media / "dst.jpg"), "hash": h, "batch_id": 1,
                   "tmp_identity": ti}
    op = {"op_id": "j25", "kind": "import_copy",
          "entries": [valid_entry, None]}
    jf = jdir / "op.json"
    jf.write_text(json.dumps(op, ensure_ascii=False), encoding="utf-8")
    jbytes = jf.read_bytes()
    db_rec = S.file_record(P["db"])
    tbl = db_tables(db)
    snap = snap_root(root)
    med = media_state(media)
    called = []
    ui = StubUI()
    gate = R.startup_gate(
        root, ui=ui, library_factory=lambda r: (called.append(1), FakeLib(r))[1])
    c.check("%s: blocked/recovery_not_converged" % label,
            gate.status == "blocked" and gate.reason == "recovery_not_converged")
    c.check("%s: valid first entry NOT processed (tmp not deleted, no DB write)" % label,
            tmp.exists() and tmp.read_bytes() == b"MIXED-VALID-SRC"
            and src.exists() and len(called) == 0
            and S.record_matches(P["db"], db_rec))
    c.check("%s: journal byte-identical; external snapshot unchanged" % label,
            jf.read_bytes() == jbytes and snap_root(root) == snap
            and media_state(media) == med and db_tables(db) == tbl)
    c.check("%s: forced marker retained" % label, P["forced"].exists())

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
