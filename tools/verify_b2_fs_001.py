# -*- coding: utf-8 -*-
"""BT-FS-001 验证：旧库 quarantine.photo_id NOT NULL 小迁移 + 恢复后移除照片无外键错误。"""
import os, shutil, sqlite3, sys, tempfile
from pathlib import Path
PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
from app.db import Library

FAILED = []
def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILED.append(msg)

def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="bt_b2_fs1_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)
    root = base / "lib"
    lib = Library(root)
    src = base / "orig" / "a.jpg"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(b"picture-data")
    pid = lib.add_photo(str(src), "ab" * 32, src.stat().st_size,
                        src.stat().st_mtime, 20, 20, 0)
    quar = base / "quarantine" / "q1" / "a.jpg"
    quar.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(quar))
    lib.conn.execute(
        "INSERT INTO quarantine(photo_id,op_no,quar_path,orig_path,file_hash) "
        "VALUES(?,?,?,?,?)", (pid, "Q1", str(quar), str(src), "ab" * 32))
    lib.conn.commit()
    lib.conn.close()
    # 构造旧版 NOT NULL 表（模拟 test13 旧库）
    c = sqlite3.connect(str(root / "catalog.db"))
    c.execute("PRAGMA foreign_keys=OFF")
    c.execute("ALTER TABLE quarantine RENAME TO quarantine_old")
    c.execute(
        "CREATE TABLE quarantine("
        "id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "photo_id INTEGER NOT NULL REFERENCES photos(id),"
        "op_no TEXT NOT NULL, quar_path TEXT NOT NULL, orig_path TEXT NOT NULL,"
        "file_hash TEXT NOT NULL,"
        "moved_at TEXT DEFAULT (datetime('now','localtime')),"
        "restored_at TEXT, prev_pick TEXT, prev_note TEXT)")
    c.execute(
        "INSERT INTO quarantine(id,photo_id,op_no,quar_path,orig_path,file_hash,"
        "moved_at,restored_at,prev_pick,prev_note) "
        "SELECT id,photo_id,op_no,quar_path,orig_path,file_hash,moved_at,"
        "restored_at,prev_pick,prev_note FROM quarantine_old")
    c.execute("DROP TABLE quarantine_old")
    c.commit(); c.close()

    # 重新打开：触发小迁移
    lib2 = Library(root)
    info = {r["name"]: r for r in lib2.conn.execute("PRAGMA table_info(quarantine)")}
    check(int(info["photo_id"]["notnull"] or 0) == 0, "迁移后 quarantine.photo_id 可空")
    rows = lib2.conn.execute("SELECT COUNT(*) FROM quarantine").fetchone()[0]
    check(rows == 1, "迁移后隔离历史行数保留 (got %d)" % rows)
    bdir = root / "backups"
    baks = list(bdir.glob("catalog-pre-migration-*.db")) if bdir.is_dir() else []
    check(bool(baks), "迁移前备份存在")
    if baks:
        bc = sqlite3.connect(str(baks[0]))
        check(bc.execute("PRAGMA quick_check").fetchone()[0] == "ok", "备份 quick_check ok")
        bc.close()
    qid = lib2.conn.execute("SELECT id FROM quarantine LIMIT 1").fetchone()["id"]
    res = lib2.quarantine_restore([qid])
    check(res["restored"] == [qid] and not res["failed"], "隔离恢复成功")
    err = None
    try:
        lib2.remove_photo(pid)
    except Exception as e:
        err = e
    check(err is None, "恢复后 remove_photo 不报外键错误 (%r)" % (err,))
    check(lib2.conn.execute("SELECT COUNT(*) FROM photos WHERE id=?", (pid,)).fetchone()[0] == 0,
          "照片行已移除")
    q = lib2.conn.execute("SELECT photo_id FROM quarantine WHERE id=?", (qid,)).fetchone()
    check(q is not None and q["photo_id"] is None, "隔离历史保留且 photo_id=NULL")
    lib2.conn.close()
    print("FS_001 SUMMARY: %d failed" % len(FAILED))
    print("FS_001 RESULT:", "PASS" if not FAILED else "FAIL")
    sys.exit(0 if not FAILED else 1)

if __name__ == "__main__":
    main()
