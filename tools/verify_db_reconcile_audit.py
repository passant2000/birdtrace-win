# -*- coding: utf-8 -*-
"""P1 整改验证：RecoveryDB 权限收紧 SQL 审计（V12 B1 第二轮）。

证明：
- set_setting 已移除；RecoveryDB 公开方法仅有授权的最小读写集合；
- 运行期 SQL trace：无 DELETE / REPLACE / SCHEMA / settings 写；SELECT 仅
  photos/batches/settings/sqlite_master 且 photos 只取最小列；
  INSERT 仅 photos(path,file_hash,size,mtime,width,height,batch_id)（无 id、
  非 OR REPLACE）；UPDATE 全为带旧值条件的 WHERE id=? AND ...；
- ro 连接为真只读（写尝试抛只读错误）；
- 源码 SQL 字面量静态扫描无越权语句。
"""
from __future__ import annotations

import ast
import io
import os
import re
import sqlite3
import sys
import tokenize
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker, S, make_valid_db, mkroot  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from app.core import db_reconcile as C  # noqa: E402

ALLOWED_PUBLIC = {
    "photo_by_path", "photo_by_id", "photo_by_hash", "batch_exists",
    "get_setting", "update_path", "update_missing", "update_raw_path",
    "insert_photo", "close",
}

FORBIDDEN_SQL_RE = re.compile(
    r"\b(DELETE\s+FROM|INSERT\s+OR\s+REPLACE|INSERT\s+OR\s+IGNORE|REPLACE\s+INTO"
    r"|DROP\s+TABLE|DROP\s+INDEX|ALTER\s+TABLE|CREATE\s+TABLE|CREATE\s+INDEX"
    r"|CREATE\s+TRIGGER|CREATE\s+VIEW|ATTACH|VACUUM|PRAGMA\s+\w+\s*=)\b",
    re.I)
ALLOWED_TABLES = {"photos", "batches", "settings", "sqlite_master"}


def table_refs(sql):
    return {t.lower() for t in re.findall(
        r"\b(?:FROM|INTO|UPDATE)\s+([A-Za-z_][A-Za-z0-9_]*)", sql, re.I)}


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_reconcile_audit")
    os.makedirs(base, exist_ok=True)
    c = Checker("RECONCILE_AUDIT")

    # 1) 方法集合：set_setting 移除、公开方法仅授权集合
    c.check("set_setting removed (class & instance)",
            not hasattr(C.RecoveryDB, "set_setting"))
    public = {n for n in dir(C.RecoveryDB)
              if not n.startswith("_") and callable(getattr(C.RecoveryDB, n))}
    c.check("RecoveryDB public methods == authorized minimal set",
            public == ALLOWED_PUBLIC, "public=%s" % sorted(public))

    root = mkroot(os.path.join(base, "audit"), "r")
    db = root / "catalog.db"
    make_valid_db(db, rows=3)
    # 夹具准备（非 RecoveryDB）：给 photo 2 一个非空 raw_path 以测试旧值条件 UPDATE
    con = sqlite3.connect(str(db))
    con.execute("UPDATE photos SET raw_path='D:/raw/IMG_1.CR3' WHERE id=2")
    con.commit()
    con.close()

    rdb = C.RecoveryDB(db)
    c.check("instance has no set_setting", not hasattr(rdb, "set_setting"))
    trace = []
    rdb.ro.set_trace_callback(trace.append)
    w = rdb._writer()
    w.set_trace_callback(trace.append)

    # ---- reads (minimal columns)
    r1 = rdb.photo_by_path("D:/photos/IMG_0.CR3")
    r2 = rdb.photo_by_id(2)
    r3 = rdb.photo_by_hash("%064x" % 1)
    be1 = rdb.batch_exists(1)
    be2 = rdb.batch_exists(999)
    st = rdb.get_setting("k")
    c.check("reads work (photo_by_path/id/hash, batch_exists, get_setting)",
            r1 and r1["id"] == 1 and r2 and r2["raw_path"] == "D:/raw/IMG_1.CR3"
            and r3 and r3["id"] == 1 and be1 is True and be2 is False
            and st == "v")

    # ---- allowed writes + old-value conditions
    u1 = rdb.update_path(1, "D:/photos/IMG_0.CR3", "D:/photos/NEW_0.CR3")
    u2 = rdb.update_path(1, "D:/photos/IMG_0.CR3", "D:/photos/STALE.CR3")  # 旧值不匹配 → 0
    u3 = rdb.update_missing(1, "D:/photos/NEW_0.CR3")
    u4 = rdb.update_missing(1, "D:/photos/WRONG.CR3")                       # 旧值不匹配 → 0
    u5 = rdb.update_raw_path(2, "D:/raw/IMG_1.CR3", "D:/raw/NEW_1.CR3")
    u6 = rdb.update_raw_path(2, "D:/raw/IMG_1.CR3", "D:/raw/STALE_1.CR3")   # 旧值不匹配 → 0
    c.check("old-value-condition UPDATEs: match=1, stale old value=0",
            (u1, u2, u3, u4, u5, u6) == (1, 0, 1, 0, 1, 0), repr((u1, u2, u3, u4, u5, u6)))

    i1 = rdb.insert_photo("D:/photos/ADDED.jpg", "f" * 64, 10, 1.0, 100, 200, 1)
    i2 = rdb.insert_photo("D:/photos/ADDED.jpg", "e" * 64, 10, 1.0, 100, 200, 1)
    i3 = rdb.insert_photo("D:/photos/ADDED2.jpg", "e" * 64, 10, 1.0, 100, 200, 999)
    c.check("restricted INSERT: success; duplicate path rejected; batch missing rejected",
            i1[0] is True and isinstance(i1[1], int)
            and i2 == (False, None, "path_exists")
            and i3 == (False, None, "batch_missing"), repr((i1, i2, i3)))
    w.set_trace_callback(None)
    rdb.ro.set_trace_callback(None)

    stmts = []
    for raw in trace:
        s = " ".join(str(raw).split())
        if not s or s.upper().startswith("PRAGMA "):
            continue
        stmts.append(s)

    # 2) forbidden statements never appear in trace
    hits = [s for s in stmts if FORBIDDEN_SQL_RE.search(s)]
    c.check("trace has NO DELETE/REPLACE/SCHEMA/settings-write statements", not hits,
            hits)
    settings_writes = [s for s in stmts
                       if re.search(r"\b(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+settings\b",
                                    s, re.I)]
    c.check("trace has NO writes to settings", not settings_writes, settings_writes)

    # 3) table whitelist
    bad_tables = sorted({t for s in stmts for t in table_refs(s)
                         if t not in ALLOWED_TABLES})
    c.check("trace touches only allowed tables (photos/batches/settings/sqlite_master)",
            not bad_tables, bad_tables)

    # 4) reads: photos minimal columns only (no SELECT *)
    selects = [s for s in stmts if s.upper().startswith("SELECT ")]
    bad_sel = []
    for s in selects:
        if re.search(r"\bSELECT\s+\*", s, re.I):
            bad_sel.append(s)
        if re.search(r"\bFROM\s+photos\b", s, re.I):
            m = re.search(r"\bSELECT\s+(.*?)\s+FROM\s+photos\b", s, re.I)
            cols = {x.strip().lower() for x in (m.group(1) if m else "").split(",")}
            if not cols or not cols.issubset({x.lower() for x in C.MIN_COLS}):
                bad_sel.append(s)
    c.check("SELECTs use minimal photos columns only (no SELECT * / extra cols)",
            not bad_sel, bad_sel)

    # 5) UPDATE statements: only photos; always WHERE id=... AND <old-value column>=...
    #    （sqlite trace 回调会把绑定值展开成字面量，按形状匹配）
    updates = [s for s in stmts if s.upper().startswith("UPDATE ")]
    upd_pat = re.compile(
        r"^UPDATE photos SET (?:path='[^']*', missing=\d+ WHERE id=\d+ AND path='[^']*'"
        r"|missing=1 WHERE id=\d+ AND path='[^']*'"
        r"|raw_path='[^']*' WHERE id=\d+ AND raw_path='[^']*')$")
    c.check("all UPDATEs are the 3 authorized old-value-condition shapes (6 statements)",
            len(updates) == 6 and all(upd_pat.match(s) for s in updates),
            "updates=%s" % updates)

    # 6) INSERT statements: only photos, expected columns (no id), single-row VALUES
    inserts = [s for s in stmts if s.upper().startswith("INSERT ")]
    ins_pat = re.compile(
        r"^INSERT INTO photos\(path,file_hash,size,mtime,width,height,batch_id\) "
        r"VALUES\(.*\)$")
    c.check("all INSERTs are the single authorized restricted photos INSERT (no id)",
            len(inserts) == 1 and ins_pat.match(inserts[0]) is not None
            and "id" not in [x.strip() for x in
                             inserts[0].split("(", 1)[1].split(")", 1)[0].split(",")],
            "inserts=%s" % inserts)

    # 7) ro connection truly read-only
    o = None
    try:
        rdb.ro.execute("UPDATE photos SET missing=1 WHERE id=1")
        failed = False
        o = "write unexpectedly succeeded"
    except sqlite3.OperationalError as e:
        failed = "readonly" in str(e).lower()
        o = str(e)
    c.check("ro connection rejects writes (readonly)", failed, o)
    rdb.close()

    # 8) 静态扫描：db_reconcile.py 的 SQL 字面量无越权语句（AST 常量，含隐式拼接）
    src_path = Path(C.__file__)
    with io.open(str(src_path), encoding="utf-8") as f:
        src = f.read()
    sql_start = re.compile(
        r"^\s*(?:SELECT\b.*\bFROM\s|INSERT\s+INTO\s|UPDATE\s+\w+\s+SET\s"
        r"|DELETE\s+FROM\s|REPLACE\s+INTO\s|CREATE\s+(?:TABLE|INDEX|VIEW|TRIGGER)\s"
        r"|ALTER\s+TABLE\s|DROP\s+(?:TABLE|INDEX|VIEW)\s)",
        re.I | re.S)
    sql_literals = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = " ".join(node.value.split())
            if sql_start.match(val):
                sql_literals.append(val)
    static_hits = [s for s in sql_literals if FORBIDDEN_SQL_RE.search(s)]
    c.check("source SQL literals have NO forbidden DDL/DELETE/REPLACE (static scan)",
            not static_hits, static_hits)
    c.check("source SQL literals only reference allowed tables (static scan)",
            all(t in ALLOWED_TABLES for s in sql_literals for t in table_refs(s)),
            sorted({t for s in sql_literals for t in table_refs(s)}))
    writes_src = [s for s in sql_literals
                  if re.match(r"^\s*(?:INSERT|UPDATE|DELETE|REPLACE)\s", s, re.I)]
    allowed_insert = ("INSERT INTO photos(path,file_hash,size,mtime,width,height,batch_id) "
                      "VALUES(?,?,?,?,?,?,?)")
    expected_src = {
        "UPDATE photos SET path=?, missing=? WHERE id=? AND path=?",
        "UPDATE photos SET missing=1 WHERE id=? AND path=?",
        "UPDATE photos SET raw_path=? WHERE id=? AND raw_path=?",
        allowed_insert,
    }
    c.check("source SQL write literals == exactly the 4 authorized statements",
            set(writes_src) == expected_src and len(writes_src) == 4,
            sorted(set(writes_src)))

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
