# -*- coding: utf-8 -*-
"""BT-TAX-001 验证：fill_species 使用 upsert，不删除被 records 引用的 species 行。
用法: .venv/Scripts/python.exe tools/verify_b2_tax_001.py [workdir]
"""
import os, shutil, sys, tempfile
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
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="bt_b2_tax_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)
    lib = Library(base / "lib")
    lib.fill_species()
    code = lib.conn.execute("SELECT code FROM species ORDER BY code LIMIT 1").fetchone()["code"]
    img = base / "a.jpg"
    img.write_bytes(b"fakejpg")
    pid = lib.add_photo(str(img), "a" * 64, img.stat().st_size,
                        img.stat().st_mtime, 10, 10, 0)
    lib.conn.execute(
        "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
        "VALUES(?,?,1,0.9,'detect')", (pid, code))
    lib.conn.commit()
    n_before = lib.conn.execute("SELECT COUNT(*) FROM species").fetchone()[0]
    rec_before = lib.conn.execute(
        "SELECT COUNT(*) FROM records WHERE species_code=?", (code,)).fetchone()[0]
    err = None
    try:
        lib.fill_species()          # 旧 INSERT OR REPLACE 会触发 FK 失败
    except Exception as e:
        err = e
    check(err is None, "第二次 fill_species 不触发外键错误 (%r)" % (err,))
    n_after = lib.conn.execute("SELECT COUNT(*) FROM species").fetchone()[0]
    rec_after = lib.conn.execute(
        "SELECT COUNT(*) FROM records WHERE species_code=?", (code,)).fetchone()[0]
    check(n_before == n_after, "species 行数不变 (%d -> %d)" % (n_before, n_after))
    check(rec_before == rec_after == 1, "被引用 records 保留")
    fk = lib.conn.execute("PRAGMA foreign_key_check").fetchall()
    check(len(fk) == 0, "foreign_key_check 无异常")
    lib.conn.close()
    print("TAX_001 SUMMARY: %d failed" % len(FAILED))
    print("TAX_001 RESULT:", "PASS" if not FAILED else "FAIL")
    sys.exit(0 if not FAILED else 1)

if __name__ == "__main__":
    main()
