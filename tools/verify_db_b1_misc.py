# -*- coding: utf-8 -*-
"""B1 其余项验证：DB-004（每连接外键 + 启动只报告）、DB-002（备份名含秒不覆盖）、
DB-003（手动备份失败返回 None）、DB-008（photo_tags/collection_photos 分别检查）。"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import sys
import threading
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.db import Library                       # noqa: E402
from app.core import db_safety as S              # noqa: E402
from app.core import db_recovery as R            # noqa: E402


def _ck(name, cond, detail=""):
    global N_PASS, N_FAIL
    if cond:
        N_PASS += 1
    else:
        N_FAIL += 1
    print("[%s] %s%s" % ("PASS" if cond else "FAIL", name,
                         (" -- " + str(detail)) if detail else ""))


N_PASS = 0
N_FAIL = 0


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_b1_misc")
    os.makedirs(base, exist_ok=True)

    # ================= DB-004: per-connection foreign_keys=ON =================
    root = Path(base) / "db004_root"
    shutil.rmtree(root, ignore_errors=True)
    lib = Library(root)
    lib.conn.execute("INSERT INTO species(code,cn) VALUES('sp1','x')")
    lib.conn.commit()
    fk_main = lib.conn.execute("PRAGMA foreign_keys").fetchone()[0]
    out = {}

    def worker():
        out["fk"] = lib.conn.execute("PRAGMA foreign_keys").fetchone()[0]
        out["thread_id"] = threading.get_ident()
    t = threading.Thread(target=worker)
    t.start()
    t.join()
    _ck("DB-004 main connection foreign_keys=ON", fk_main == 1, "fk=%s" % fk_main)
    _ck("DB-004 worker-thread connection foreign_keys=ON", out.get("fk") == 1,
        "fk=%s thread=%s" % (out.get("fk"), out.get("thread_id")))
    # 外键真实生效（连接级）：插入孤立 records 必须失败
    try:
        lib.conn.execute("INSERT INTO records(photo_id, species_code) VALUES(?,?)",
                         (999999, "sp1"))
        lib.conn.commit()
        fk_enforced = False
    except sqlite3.IntegrityError:
        lib.conn.rollback()
        fk_enforced = True
    _ck("DB-004 FK enforced on connection (inserting orphan record fails)",
        fk_enforced)
    # 启动 foreign_key_check 只报告（不删）：先造孤立记录（用 FK OFF 连接）
    raw = sqlite3.connect(str(root / "catalog.db"))
    raw.execute("PRAGMA foreign_keys=OFF")
    raw.execute("INSERT INTO records(photo_id, species_code) VALUES(?,?)", (888888, "sp1"))
    raw.commit()
    raw.close()
    notices = []
    rows = R._fk_startup_report(lib, notices)
    cnt_after = lib.conn.execute(
        "SELECT count(*) FROM records WHERE photo_id=888888").fetchone()[0]
    _ck("DB-004 startup foreign_key_check reports orphans, does not delete",
        rows is not None and len(rows) == 1 and bool(notices) and cnt_after == 1,
        "rows=%s notices=%s left=%s" % (len(rows or []), notices[:1], cnt_after))
    lib.close()

    # ================= DB-002: backup names include seconds & never overwrite =================
    root = Path(base) / "db002_root"
    shutil.rmtree(root, ignore_errors=True)
    lib = Library(root)
    lib.conn.execute("INSERT INTO photos(path,file_hash,size) VALUES(?,?,?)",
                     ("D:/p/a.jpg", "h1", 1))
    lib.conn.commit()
    p1 = lib.maybe_backup(force=True)
    p2 = lib.maybe_backup(force=True)
    _ck("DB-002 second-granularity backup names & two backups in same minute do not overwrite",
        p1 is not None and p2 is not None and p1 != p2 and p1.exists() and p2.exists()
        and re.match(r"^catalog-\d{8}-\d{6}(-\d+)?\.db$", p1.name)
        and re.match(r"^catalog-\d{8}-\d{6}(-\d+)?\.db$", p2.name),
        "p1=%s p2=%s" % (p1 and p1.name, p2 and p2.name))
    _ck("DB-002 backups pass quick_check",
        p1 is not None and R._quick_check(p1) == "ok"
        and p2 is not None and R._quick_check(p2) == "ok")

    # ================= DB-003: manual backup failure -> None (UI shows warning) =================
    orig_mk = S.make_startup_safety_backup

    def boom(*a, **k):
        raise S.BackupError("mock manual backup failure")
    S.make_startup_safety_backup = boom
    try:
        pf = lib.maybe_backup(force=True)
    finally:
        S.make_startup_safety_backup = orig_mk
    _ck("DB-003 manual backup failure returns None (no silent success)",
        pf is None)
    lib.close()

    # ================= DB-008: photo_tags / collection_photos 分别检查 =================
    root = Path(base) / "db008_root"
    shutil.rmtree(root, ignore_errors=True)
    lib = Library(root)          # 标准库（含 tags/photo_tags/collections/collection_photos）
    lib.conn.execute("INSERT INTO tags(name) VALUES('t1')")
    lib.conn.execute("INSERT INTO collections(name) VALUES('c1')")
    lib.conn.commit()
    lib.close()

    def tables_cols(db, t):
        con = sqlite3.connect(str(db))
        try:
            r = con.execute('PRAGMA table_info("%s")' % t).fetchall()
            return [x[1] for x in r]
        finally:
            con.close()

    def raw_exec(sql):
        con = sqlite3.connect(str(root / "catalog.db"))
        con.executescript(sql)
        con.commit()
        con.close()

    # 场景 1: 只有 tags 存在、photo_tags 缺失（升级中途退出）→ 自动补建
    raw_exec("DROP TABLE photo_tags;")
    lib = Library(root)
    _ck("DB-008 only tags exists -> photo_tags auto-created",
        set(["photo_id", "tag_id"]) <= set(tables_cols(root / "catalog.db", "photo_tags")))
    _ck("DB-008 tags row preserved", lib.conn.execute(
        "SELECT count(*) FROM tags WHERE name='t1'").fetchone()[0] == 1)
    lib.close()

    # 场景 2: 只有 photo_tags 存在、tags 缺失 → 自动补建 tags
    raw_exec("DROP TABLE photo_tags; DROP TABLE tags;")
    lib = Library(root)
    _ck("DB-008 only photo_tags exists (tags missing) -> tags auto-created",
        "name" in tables_cols(root / "catalog.db", "tags")
        and "photo_id" in tables_cols(root / "catalog.db", "photo_tags"))
    lib.close()

    # 场景 3: 异常结构（photo_tags 缺 tag_id 关键列）→ 改名留证 + 重建
    raw_exec("DROP TABLE photo_tags; CREATE TABLE photo_tags(photo_id INTEGER);")
    lib = Library(root)
    cols = tables_cols(root / "catalog.db", "photo_tags")
    legacy = [r[0] for r in lib.conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'photo_tags__legacy_%'").fetchall()]
    _ck("DB-008 abnormal photo_tags (missing key col) -> legacy renamed + rebuilt",
        set(["photo_id", "tag_id"]) <= set(cols) and len(legacy) == 1,
        "cols=%s legacy=%s" % (cols, legacy))
    lib.close()

    # 场景 4: collections 存在、collection_photos 缺失 → 补建
    raw_exec("DROP TABLE collection_photos;")
    lib = Library(root)
    _ck("DB-008 only collections exists -> collection_photos auto-created",
        set(["collection_id", "photo_id"]) <= set(
            tables_cols(root / "catalog.db", "collection_photos")))
    lib.close()

    # 场景 5: collections 缺失、collection_photos 存在 → 补建 collections；旧表缺 sort_order/added_at 补列
    raw_exec("DROP TABLE collections;")
    lib = Library(root)
    cc = tables_cols(root / "catalog.db", "collection_photos")
    _ck("DB-008 collections missing -> auto-created; collection_photos columns complete",
        "name" in tables_cols(root / "catalog.db", "collections")
        and set(["collection_id", "photo_id", "sort_order", "added_at"]) <= set(cc),
        "cc=%s" % cc)
    lib.close()

    # 场景 6: 幂等（再次打开无变化；行数一致）
    root2 = Path(base) / "db008_idem"
    shutil.rmtree(root2, ignore_errors=True)
    lib = Library(root2)
    lib.conn.execute("INSERT INTO photos(path,file_hash,size) VALUES('p','h',1)")
    lib.conn.execute("INSERT INTO tags(name) VALUES('a')")
    lib.conn.execute("INSERT INTO collections(name) VALUES('b')")
    lib.conn.commit()
    n1 = {t: lib.conn.execute('SELECT count(*) FROM "%s"' % t).fetchone()[0]
          for t in ("photos", "tags", "collections", "photo_tags", "collection_photos")}
    lib.close()
    lib = Library(root2)   # 再开一次（迁移幂等）
    n2 = {t: lib.conn.execute('SELECT count(*) FROM "%s"' % t).fetchone()[0]
          for t in ("photos", "tags", "collections", "photo_tags", "collection_photos")}
    lib.close()
    _ck("DB-008 idempotent re-open, row counts unchanged", n1 == n2, "%s" % n2)

    print("-" * 72)
    print("MISC SUMMARY: %d passed, %d failed" % (N_PASS, N_FAIL))
    print("MISC RESULT: %s" % ("PASS" if N_FAIL == 0 else "FAIL"))
    return 0 if N_FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
