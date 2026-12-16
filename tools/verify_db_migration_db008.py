# -*- coding: utf-8 -*-
"""P1 整改验证：DB-008 关联表异常结构处理（V12 B1 第二轮）。

覆盖：缺表（全部/部分）、缺列（可补列）、缺关键列（人工处理状态）、
异常主键（重建）、异常约束（重建 + 冲突行保留 legacy）。
每场景验证：先备份（备份为迁移前状态）→ 增量修改 → 历史数据不删 →
旧数据仍可被应用访问或明确登记人工处理 → 幂等。
"""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker, S, mkroot  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from app.db import Library  # noqa: E402


def case_root(base, name):
    return mkroot(os.path.join(base, name), "r")


def open_base(base, name, extra_sql=None):
    """建标准库（含标准关联表）并关闭；然后用 raw SQL 改造成异常旧库。"""
    root = case_root(base, name)
    lib = Library(root)
    lib.close()
    if extra_sql:
        con = sqlite3.connect(str(root / "catalog.db"))
        try:
            con.executescript(extra_sql)
            con.commit()
        finally:
            con.close()
    # 夹具准备阶段（首建标准库）产生的备份不计入被测场景
    bdir = root / "backups"
    if bdir.is_dir():
        for f in bdir.iterdir():
            if f.is_file():
                f.unlink()
    for f in (root / "_needs_attention_schema.json",):
        if f.exists():
            f.unlink()
    return root, root / "catalog.db"


def table_sql(db, name):
    con = sqlite3.connect(str(db))
    try:
        r = con.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
            (name,)).fetchone()
        return r[0] if r else None
    finally:
        con.close()


def table_exists(db, name):
    return table_sql(db, name) is not None


def table_info(db, name):
    con = sqlite3.connect(str(db))
    try:
        cols = [(r[1], r[5]) for r in con.execute('PRAGMA table_info("%s")' % name)]
        fks = [(r[3], r[2], (r[6] or "").upper())
               for r in con.execute('PRAGMA foreign_key_list("%s")' % name)]
        return cols, sorted(fks)
    finally:
        con.close()


def backup_list(root):
    return sorted((root / "backups").glob("catalog-pre-migration-*.db")) \
        if (root / "backups").is_dir() else []


def qc_ok(db):
    con = sqlite3.connect(str(db))
    try:
        return [tuple(r) for r in con.execute("PRAGMA quick_check").fetchall()] == [("ok",)]
    finally:
        con.close()


def query(db, sql, args=()):
    con = sqlite3.connect(str(db))
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_migration_db008")
    os.makedirs(base, exist_ok=True)
    c = Checker("MIGRATION_DB008")

    # ---------------- 1. 缺表（全部缺失）----------------
    root, db = open_base(base, "s1_missing_all", """
DROP TABLE photo_tags;
DROP TABLE collection_photos;
DROP TABLE collections;
DROP TABLE tags;
""")
    c.check("S1 fixture: all 4 assoc tables absent",
            all(not table_exists(db, t) for t in
                ("tags", "photo_tags", "collections", "collection_photos")))
    lib = Library(root)
    try:
        baks = backup_list(root)
        c.check("S1: backup created BEFORE migration (pre-migration state has no assoc tables)",
                len(baks) == 1 and all(not table_exists(baks[0], t) for t in
                                       ("tags", "photo_tags", "collections", "collection_photos")),
                [b.name for b in baks])
        c.check("S1: backup quick_check ok", len(baks) == 1 and qc_ok(baks[0]))
        c.check("S1: all 4 standard tables created", all(
            table_exists(db, t) for t in
            ("tags", "photo_tags", "collections", "collection_photos")))
        cols, fks = table_info(db, "photo_tags")
        c.check("S1: photo_tags standard PK/FK",
                sorted([x[0] for x in cols if x[1]]) == ["photo_id", "tag_id"]
                and fks == [("photo_id", "photos", "CASCADE"),
                            ("tag_id", "tags", "CASCADE")], "%s %s" % (cols, fks))
        cols, fks = table_info(db, "collection_photos")
        c.check("S1: collection_photos standard cols/PK/FK",
                [x[0] for x in cols] == ["collection_id", "photo_id",
                                         "sort_order", "added_at"]
                and sorted([x[0] for x in cols if x[1]]) == ["collection_id", "photo_id"]
                and fks == [("collection_id", "collections", "CASCADE"),
                            ("photo_id", "photos", "CASCADE")], "%s %s" % (cols, fks))
        c.check("S1: no schema_attention (clean migration)",
                lib.schema_attention == []
                and not (root / "_needs_attention_schema.json").exists())
    finally:
        lib.close()
    # 幂等：再打开不产生新备份、无变化
    n_bak = len(backup_list(root))
    lib2 = Library(root)
    try:
        c.check("S1: reopen idempotent (no new backup, no attention)",
                len(backup_list(root)) == n_bak and lib2.schema_attention == [])
    finally:
        lib2.close()

    # ---------------- 2. 缺表（部分缺失，保留已有数据）----------------
    root, db = open_base(base, "s2_missing_partial", """
INSERT INTO tags(id, name) VALUES(1, 'keep-tag');
DROP TABLE photo_tags;
""")
    lib = Library(root)
    try:
        baks = backup_list(root)
        c.check("S2: backup before migration contains tags data & no photo_tags",
                len(baks) == 1
                and query(baks[0], "SELECT id,name FROM tags") == [(1, "keep-tag")]
                and not table_exists(baks[0], "photo_tags"))
        c.check("S2: photo_tags recreated; existing tags data preserved/accessible",
                table_exists(db, "photo_tags")
                and query(db, "SELECT id,name FROM tags") == [(1, "keep-tag")])
        c.check("S2: no attention", lib.schema_attention == [])
    finally:
        lib.close()

    # ---------------- 3. 缺列（可补列）----------------
    root, db = open_base(base, "s3_addable_cols", """
INSERT INTO photos(id, path, file_hash) VALUES(1, 'D:/p1.jpg', 'h1'),
                                              (2, 'D:/p2.jpg', 'h2');
DROP TABLE collection_photos;
DROP TABLE collections;
CREATE TABLE collections(id INTEGER PRIMARY KEY AUTOINCREMENT,
                         name TEXT NOT NULL UNIQUE);
INSERT INTO collections(id, name) VALUES(1, 'c1'), (2, 'c2');
CREATE TABLE collection_photos(
    collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
    PRIMARY KEY(collection_id, photo_id));
INSERT INTO collection_photos(collection_id, photo_id) VALUES(1, 1), (1, 2);
""")
    lib = Library(root)
    try:
        baks = backup_list(root)
        old_cols_c = []
        if baks:
            _bc = sqlite3.connect(str(baks[0]))
            try:
                old_cols_c = [r[1] for r in _bc.execute(
                    "PRAGMA table_info(collections)").fetchall()]
            finally:
                _bc.close()
        c.check("S3: backup before migration is pre-change (collections lacks created_at)",
                len(baks) == 1 and "created_at" not in old_cols_c
                and qc_ok(baks[0]), old_cols_c)
        cols_c, _ = table_info(db, "collections")
        cols_cp, _ = table_info(db, "collection_photos")
        c.check("S3: addable columns added (created_at / sort_order / added_at)",
                "created_at" in [x[0] for x in cols_c]
                and "sort_order" in [x[0] for x in cols_cp]
                and "added_at" in [x[0] for x in cols_cp])
        rows_c = query(db, "SELECT id,name FROM collections ORDER BY id")
        rows_cp = query(db, "SELECT collection_id,photo_id,sort_order FROM "
                            "collection_photos ORDER BY photo_id")
        c.check("S3: existing data preserved & accessible; defaults applied",
                rows_c == [(1, "c1"), (2, "c2")]
                and rows_cp == [(1, 1, 0), (1, 2, 0)]
                and all(r[0] is not None for r in query(
                    db, "SELECT created_at FROM collections")),
                "%s %s" % (rows_c, rows_cp))
        c.check("S3: no attention", lib.schema_attention == [])
        _legc = [r[0] for r in query(
            db, "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name LIKE 'collections__legacy_%'")]
        _legcp = [r[0] for r in query(
            db, "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name LIKE 'collection_photos__legacy_%'")]
        c.check("S3: old tables kept as legacy (history not deleted)",
                len(_legc) == 1 and len(_legcp) == 1
                and query(db, 'SELECT id,name FROM "%s" ORDER BY id' % _legc[0])
                == [(1, "c1"), (2, "c2")]
                and query(db, 'SELECT collection_id,photo_id FROM "%s" ORDER BY photo_id'
                          % _legcp[0]) == [(1, 1), (1, 2)],
                "%s %s" % (_legc, _legcp))
    finally:
        lib.close()
    n_bak3 = len(backup_list(root))
    lib3 = Library(root)
    try:
        c.check("S3: reopen idempotent (no new backup)",
                len(backup_list(root)) == n_bak3 and lib3.schema_attention == [])
    finally:
        lib3.close()

    # ---------------- 4. 缺关键列（无法无损重建）→ 人工处理状态 ----------------
    root, db = open_base(base, "s4_missing_key_col", """
DROP TABLE photo_tags;
DROP TABLE tags;
CREATE TABLE tags(name TEXT PRIMARY KEY);
INSERT INTO tags(name) VALUES('keep1'), ('keep2');
""")
    old_tags_sql = table_sql(db, "tags")
    lib = Library(root)
    try:
        c.check("S4: abnormal tags table NOT modified (old schema & data untouched)",
                table_sql(db, "tags") == old_tags_sql
                and query(db, "SELECT name FROM tags ORDER BY name")
                == [("keep1",), ("keep2",)])
        c.check("S4: NO empty replacement tags table created",
                "id" not in [r[0] for r in table_info(db, "tags")[0]])
        att = lib.schema_attention
        c.check("S4: schema_attention explicitly records manual state for tags",
                len(att) == 1 and att[0].get("table") == "tags"
                and "missing key columns" in att[0].get("reason", ""), att)
        p = root / "_needs_attention_schema.json"
        c.check("S4: _needs_attention_schema.json written with tags entry",
                p.exists() and "tags" in p.read_text(encoding="utf-8"))
        baks = backup_list(root)
        c.check("S4: modifications (photo_tags recreated) were backed up first "
                "(backup has old tags schema+data)",
                len(baks) == 1 and baks[0].exists()
                and query(baks[0], "SELECT name FROM tags ORDER BY name")
                == [("keep1",), ("keep2",)])
    finally:
        lib.close()

    # ---------------- 5. 异常主键（重建，可拷回）----------------
    root, db = open_base(base, "s5_bad_pk", """
DROP TABLE collection_photos;
DROP TABLE collections;
CREATE TABLE collections(id INTEGER, name TEXT NOT NULL UNIQUE,
                         created_at TEXT DEFAULT (datetime('now','localtime')));
INSERT INTO collections(id, name) VALUES(1, 'c1'), (2, 'c2');
CREATE TABLE collection_photos(
    collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
    PRIMARY KEY(collection_id, photo_id));
""")
    old_c_sql = table_sql(db, "collections")
    lib = Library(root)
    try:
        baks = backup_list(root)
        c.check("S5: backup before rebuild (pre-migration collections DDL + rows)",
                len(baks) == 1 and qc_ok(baks[0])
                and table_sql(baks[0], "collections") == old_c_sql
                and query(baks[0], "SELECT id,name FROM collections ORDER BY id")
                == [(1, "c1"), (2, "c2")])
        legacy = [r[0] for r in query(
            db, "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name LIKE 'collections__legacy_%'")]
        c.check("S5: legacy table retained (history not deleted; 2 rows)",
                len(legacy) == 1 and query(
                    db, "SELECT id,name FROM \"%s\" ORDER BY id" % legacy[0])
                == [(1, "c1"), (2, "c2")], legacy)
        cols, _ = table_info(db, "collections")
        c.check("S5: new collections has standard PK structure",
                sorted([x[0] for x in cols if x[1]]) == ["id"]
                and [x[0] for x in cols] == ["id", "name", "created_at"], cols)
        c.check("S5: old data copied back & accessible via Library",
                query(db, "SELECT id,name FROM collections ORDER BY id")
                == [(1, "c1"), (2, "c2")]
                and lib.conn.execute(
                    "SELECT group_concat(name) FROM collections").fetchone()[0]
                == "c1,c2")
        c.check("S5: no attention (all rows copied cleanly)", lib.schema_attention == [])
    finally:
        lib.close()
    n_bak5 = len(backup_list(root))
    lib5 = Library(root)
    try:
        c.check("S5: reopen idempotent (no new backup)", len(backup_list(root)) == n_bak5)
    finally:
        lib5.close()

    # ---------------- 6. 异常约束（FK 缺失）+ 孤儿冲突行 ----------------
    root, db = open_base(base, "s6_bad_fk_conflict", """
INSERT INTO photos(id, path, file_hash) VALUES(1, 'D:/p1.jpg', 'h1'),
                                              (2, 'D:/p2.jpg', 'h2');
INSERT INTO tags(id, name) VALUES(1, 't1');
DROP TABLE photo_tags;
CREATE TABLE photo_tags(photo_id INTEGER NOT NULL, tag_id INTEGER NOT NULL,
                        PRIMARY KEY(photo_id, tag_id));
INSERT INTO photo_tags(photo_id, tag_id) VALUES(1, 1), (2, 1), (1, 999);
""")
    old_pt_sql = table_sql(db, "photo_tags")
    lib = Library(root)
    try:
        baks = backup_list(root)
        c.check("S6: backup before rebuild (old photo_tags DDL without FK, 3 rows)",
                len(baks) == 1 and qc_ok(baks[0])
                and table_sql(baks[0], "photo_tags") == old_pt_sql
                and query(baks[0], "SELECT count(*) FROM photo_tags")[0][0] == 3)
        legacy = [r[0] for r in query(
            db, "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name LIKE 'photo_tags__legacy_%'")]
        c.check("S6: legacy retained with all 3 rows (incl. conflict row not deleted)",
                len(legacy) == 1
                and query(db, 'SELECT count(*) FROM "%s"' % legacy[0])[0][0] == 3)
        cols, fks = table_info(db, "photo_tags")
        c.check("S6: new photo_tags has standard PK + both CASCADE FKs",
                sorted([x[0] for x in cols if x[1]]) == ["photo_id", "tag_id"]
                and fks == [("photo_id", "photos", "CASCADE"),
                            ("tag_id", "tags", "CASCADE")], "%s %s" % (cols, fks))
        new_rows = query(db, "SELECT photo_id,tag_id FROM photo_tags ORDER BY photo_id")
        c.check("S6: valid rows copied & accessible via app join (orphan row excluded)",
                new_rows == [(1, 1), (2, 1)]
                and lib.conn.execute(
                    "SELECT count(*) FROM photo_tags pt JOIN tags t ON t.id=pt.tag_id"
                ).fetchone()[0] == 2, new_rows)
        att = lib.schema_attention
        c.check("S6: conflict/attention recorded explicitly (skipped row in legacy)",
                len(att) == 1 and att[0].get("table") == "photo_tags"
                and "conflict" in att[0].get("reason", "")
                and "legacy" in att[0].get("reason", ""), att)
        p = root / "_needs_attention_schema.json"
        c.check("S6: _needs_attention_schema.json contains photo_tags entry",
                p.exists() and "photo_tags" in p.read_text(encoding="utf-8"))
    finally:
        lib.close()

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
