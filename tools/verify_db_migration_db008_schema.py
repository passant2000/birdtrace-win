# -*- coding: utf-8 -*-
"""第三轮 P1 验证：DB-008 标准结构校验（列/类型/NOT NULL/PK 顺序/UNIQUE/FK/ON DELETE/默认值）。

覆盖：
- tags.name 缺少 UNIQUE
- tags.name 缺少 NOT NULL（含 NULL 数据冲突保留 legacy + attention）
- photo_tags 缺少必要 NOT NULL
- 字段类型异常（collections.created_at INTEGER）
- 约束异常但数据可保留（photo_tags ON DELETE NO ACTION）
- 无法无损处理的结构（tags 额外未知列 → manual 原表不动）
- 约束异常重复数据（tags 缺 UNIQUE 且有重复 name → legacy 保留冲突行 + attention）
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


def setup_base(base, name, sql):
    root = case_root(base, name)
    lib = Library(root)
    lib.close()
    db = root / "catalog.db"
    con = sqlite3.connect(str(db))
    try:
        con.executescript(sql)
        con.commit()
    finally:
        con.close()
    # 清掉夹具首建标准库时产生的备份/attention，只统计被测迁移产生的
    bdir = root / "backups"
    if bdir.is_dir():
        for f in bdir.iterdir():
            if f.is_file():
                f.unlink()
    att = root / "_needs_attention_schema.json"
    if att.exists():
        att.unlink()
    return root, db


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


def table_sql(db, name):
    r = query(db, "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,))
    return r[0][0] if r else None


def legacy_tables(db, name):
    return [r[0] for r in query(
        db, "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE ?",
        (name + "__legacy_%",))]


def table_meta(db, name):
    con = sqlite3.connect(str(db))
    try:
        info = [tuple(r) for r in con.execute('PRAGMA table_info("%s")' % name)]
        fks = sorted((r[3], r[2], r[4], (r[6] or "").upper(), (r[5] or "").upper())
                     for r in con.execute('PRAGMA foreign_key_list("%s")' % name))
        uniques = []
        for ix in con.execute('PRAGMA index_list("%s")' % name):
            if not ix[2] or (ix[3] or "").upper() == "PK":
                continue
            cols = [x[2] for x in sorted(
                con.execute('PRAGMA index_info("%s")' % ix[1]), key=lambda r: r[0])]
            uniques.append(cols)
        return info, fks, sorted(uniques)
    finally:
        con.close()


def ensure_standard_meta(c, label, db, table):
    info, fks, uniques = table_meta(db, table)
    cols = {r[1]: r for r in info}
    if table == "tags":
        c.check("%s: tags standard columns/types/NOT NULL/PK/UNIQUE" % label,
                list(cols) == ["id", "name"]
                and cols["id"][2] == "INTEGER" and cols["id"][5] == 1
                and cols["name"][2] == "TEXT" and cols["name"][3] == 1
                and cols["name"][5] == 0
                and uniques == [["name"]] and fks == [],
                "%s %s %s" % (info, uniques, fks))
    elif table == "photo_tags":
        c.check("%s: photo_tags standard columns/NOT NULL/PK/FK CASCADE" % label,
                list(cols) == ["photo_id", "tag_id"]
                and cols["photo_id"][2] == "INTEGER" and cols["photo_id"][3] == 1
                and cols["photo_id"][5] == 1
                and cols["tag_id"][2] == "INTEGER" and cols["tag_id"][3] == 1
                and cols["tag_id"][5] == 2
                and uniques == []
                and fks == [("photo_id", "photos", "id", "CASCADE", "NO ACTION"),
                            ("tag_id", "tags", "id", "CASCADE", "NO ACTION")],
                "%s %s %s" % (info, uniques, fks))
    elif table == "collections":
        c.check("%s: collections standard created_at TEXT default + unique(name)" % label,
                list(cols) == ["id", "name", "created_at"]
                and cols["created_at"][2] == "TEXT"
                and "datetime('now','localtime')" in (cols["created_at"][4] or "")
                and uniques == [["name"]] and fks == [],
                "%s %s %s" % (info, uniques, fks))


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_db008_schema")
    os.makedirs(base, exist_ok=True)
    c = Checker("DB008_SCHEMA")

    # ---------- S1 tags.name 缺少 UNIQUE ----------
    label = "S1 tags.name missing UNIQUE"
    root, db = setup_base(base, "s1_tags_no_unique", """
DROP TABLE tags;
CREATE TABLE tags(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL);
INSERT INTO tags(id, name) VALUES(1, 'alpha'), (2, 'beta');
""")
    lib = Library(root)
    try:
        baks = backup_list(root)
        c.check("%s: backup before rebuild (backup lacks UNIQUE)" % label,
                len(baks) == 1 and qc_ok(baks[0]) and
                table_meta(baks[0], "tags")[2] == [] and
                query(baks[0], "SELECT id,name FROM tags ORDER BY id")
                == [(1, "alpha"), (2, "beta")], [b.name for b in baks])
        ensure_standard_meta(c, label, db, "tags")
        legs = legacy_tables(db, "tags")
        c.check("%s: legacy retained with original 2 rows; new table data accessible" % label,
                len(legs) == 1 and
                query(db, 'SELECT id,name FROM "%s" ORDER BY id' % legs[0])
                == [(1, "alpha"), (2, "beta")]
                and lib.conn.execute(
                    "SELECT group_concat(name) FROM tags ORDER BY id").fetchone()[0]
                == "alpha,beta", legs)
        c.check("%s: no attention (all rows copied cleanly)" % label,
                lib.schema_attention == [])
    finally:
        lib.close()
    nb = len(backup_list(root))
    lib = Library(root)
    try:
        c.check("%s: reopen idempotent (no new backup)" % label,
                len(backup_list(root)) == nb and lib.schema_attention == [])
    finally:
        lib.close()

    # ---------- S2 tags.name 缺少 NOT NULL（含 NULL 行冲突）----------
    label = "S2 tags.name missing NOT NULL"
    root, db = setup_base(base, "s2_tags_no_notnull", """
DROP TABLE tags;
CREATE TABLE tags(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE);
INSERT INTO tags(id, name) VALUES(1, 'alpha'), (2, NULL);
""")
    lib = Library(root)
    try:
        baks = backup_list(root)
        c.check("%s: backup before rebuild (backup name notnull=0, 2 rows)" % label,
                len(baks) == 1 and qc_ok(baks[0]) and
                {r[1]: r for r in table_meta(baks[0], "tags")[0]}["name"][3] == 0 and
                query(baks[0], "SELECT count(*) FROM tags")[0][0] == 2)
        info, _, _ = table_meta(db, "tags")
        cols = {r[1]: r for r in info}
        c.check("%s: new tags name NOT NULL + UNIQUE; legacy keeps NULL row" % label,
                cols["name"][3] == 1 and table_meta(db, "tags")[2] == [["name"]])
        legs = legacy_tables(db, "tags")
        c.check("%s: non-null row accessible; NULL conflict row in legacy + attention" % label,
                len(legs) == 1 and
                query(db, "SELECT id,name FROM tags") == [(1, "alpha")]
                and query(db, 'SELECT count(*) FROM "%s"' % legs[0])[0][0] == 2
                and len(lib.schema_attention) == 1
                and "conflict" in lib.schema_attention[0]["reason"],
                str(lib.schema_attention))
    finally:
        lib.close()

    # ---------- S3 photo_tags 缺少必要 NOT NULL ----------
    label = "S3 photo_tags missing NOT NULL"
    root, db = setup_base(base, "s3_phototags_no_notnull", """
INSERT INTO photos(id, path, file_hash) VALUES(1, 'D:/p1.jpg', 'h1');
INSERT INTO tags(id, name) VALUES(1, 't1');
DROP TABLE photo_tags;
CREATE TABLE photo_tags(
    photo_id INTEGER REFERENCES photos(id) ON DELETE CASCADE,
    tag_id INTEGER REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY(photo_id, tag_id));
INSERT INTO photo_tags(photo_id, tag_id) VALUES(1, 1);
""")
    lib = Library(root)
    try:
        baks = backup_list(root)
        c.check("%s: backup before rebuild (old photo_tags notnull=0)" % label,
                len(baks) == 1 and qc_ok(baks[0]) and
                {r[1]: r for r in table_meta(baks[0], "photo_tags")[0]}["photo_id"][3] == 0)
        ensure_standard_meta(c, label, db, "photo_tags")
        legs = legacy_tables(db, "photo_tags")
        c.check("%s: valid row preserved/accessible; legacy kept" % label,
                query(db, "SELECT photo_id,tag_id FROM photo_tags") == [(1, 1)]
                and len(legs) == 1
                and query(db, 'SELECT count(*) FROM "%s"' % legs[0])[0][0] == 1
                and lib.schema_attention == [], lib.schema_attention)
    finally:
        lib.close()

    # ---------- S4 字段类型异常 (collections.created_at INTEGER) ----------
    label = "S4 collections.created_at wrong type"
    root, db = setup_base(base, "s4_wrong_type", """
DROP TABLE collections;
CREATE TABLE collections(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    created_at INTEGER DEFAULT 0);
INSERT INTO collections(id, name, created_at) VALUES(1, 'c1', 123),
                                                    (2, 'c2', 456);
""")
    lib = Library(root)
    try:
        baks = backup_list(root)
        old_meta = {r[1]: r for r in table_meta(baks[0], "collections")[0]} if baks else {}
        c.check("%s: backup before rebuild (backup created_at type INTEGER)" % label,
                len(baks) == 1 and qc_ok(baks[0])
                and old_meta.get("created_at", (0, 0, None))[2] == "INTEGER",
                str(old_meta.get("created_at")))
        ensure_standard_meta(c, label, db, "collections")
        legs = legacy_tables(db, "collections")
        rows = lib.conn.execute(
            "SELECT id,name FROM collections ORDER BY id").fetchall()
        c.check("%s: rows preserved/accessible; legacy retained" % label,
                [(r[0], r[1]) for r in rows] == [(1, "c1"), (2, "c2")]
                and len(legs) == 1
                and query(db, 'SELECT count(*) FROM "%s"' % legs[0])[0][0] == 2
                and lib.schema_attention == [], lib.schema_attention)
    finally:
        lib.close()

    # ---------- S5 约束异常但数据可保留 (wrong ON DELETE) ----------
    label = "S5 photo_tags wrong ON DELETE"
    root, db = setup_base(base, "s5_wrong_on_delete", """
INSERT INTO photos(id, path, file_hash) VALUES(1, 'D:/p1.jpg', 'h1');
INSERT INTO tags(id, name) VALUES(1, 't1');
DROP TABLE photo_tags;
CREATE TABLE photo_tags(
    photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE NO ACTION,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE NO ACTION,
    PRIMARY KEY(photo_id, tag_id));
INSERT INTO photo_tags(photo_id, tag_id) VALUES(1, 1);
""")
    lib = Library(root)
    try:
        baks = backup_list(root)
        old_fks = table_meta(baks[0], "photo_tags")[1] if baks else []
        c.check("%s: backup before rebuild (backup FK NO ACTION)" % label,
                len(baks) == 1 and qc_ok(baks[0])
                and any("NO ACTION" in f for f in old_fks), old_fks)
        ensure_standard_meta(c, label, db, "photo_tags")
        legs = legacy_tables(db, "photo_tags")
        c.check("%s: rows preserved/accessible; legacy retained" % label,
                query(db, "SELECT photo_id,tag_id FROM photo_tags") == [(1, 1)]
                and len(legs) == 1 and lib.schema_attention == [])
    finally:
        lib.close()

    # ---------- S6 无法无损处理：tags 额外未知列 → manual 原表不动 ----------
    label = "S6 tags extra unknown column -> manual"
    root, db = setup_base(base, "s6_unmappable_extra_col", """
ALTER TABLE tags ADD COLUMN note TEXT DEFAULT '';
INSERT INTO tags(id, name, note) VALUES(1, 'keep-me', 'user-note');
""")
    old_sql = table_sql(db, "tags")
    lib = Library(root)
    try:
        c.check("%s: backup NOT created (no automatic change)" % label,
                backup_list(root) == [], [b.name for b in backup_list(root)])
        c.check("%s: abnormal tags table untouched (schema + data incl. note)" % label,
                table_sql(db, "tags") == old_sql
                and query(db, "SELECT id,name,note FROM tags")
                == [(1, "keep-me", "user-note")])
        c.check("%s: NOT misjudged ok; schema_attention manual state recorded" % label,
                len(lib.schema_attention) == 1
                and lib.schema_attention[0]["table"] == "tags"
                and "unexpected columns" in lib.schema_attention[0]["reason"],
                str(lib.schema_attention))
        p = root / "_needs_attention_schema.json"
        c.check("%s: _needs_attention_schema.json written" % label,
                p.exists() and "tags" in p.read_text(encoding="utf-8"))
    finally:
        lib.close()

    # ---------- S7 约束异常且重复数据：重建保留 legacy + attention ----------
    label = "S7 tags missing UNIQUE with duplicate names"
    root, db = setup_base(base, "s7_dup_names", """
DROP TABLE tags;
CREATE TABLE tags(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL);
INSERT INTO tags(id, name) VALUES(1, 'dup'), (2, 'dup'), (3, 'other');
""")
    lib = Library(root)
    try:
        baks = backup_list(root)
        c.check("%s: backup before rebuild (no UNIQUE, 3 rows)" % label,
                len(baks) == 1 and qc_ok(baks[0])
                and table_meta(baks[0], "tags")[2] == []
                and query(baks[0], "SELECT count(*) FROM tags")[0][0] == 3)
        ensure_standard_meta(c, label, db, "tags")
        legs = legacy_tables(db, "tags")
        c.check("%s: conflict row skipped in new table, kept in legacy + attention" % label,
                len(legs) == 1
                and query(db, 'SELECT count(*) FROM "%s"' % legs[0])[0][0] == 3
                and query(db, "SELECT count(*) FROM tags")[0][0] == 2
                and len(lib.schema_attention) == 1
                and "conflict" in lib.schema_attention[0]["reason"]
                and "legacy" in lib.schema_attention[0]["reason"],
                str(lib.schema_attention))
    finally:
        lib.close()

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
