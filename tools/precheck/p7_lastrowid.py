# -*- coding: utf-8 -*-
"""V12 A 类前置测试 P-7：`lastrowid` 恒等 / AUTOINCREMENT 不复用 / 显式 id 推进序列。
仅使用独立临时目录中的合成 SQLite 库，不打开任何真实图库。
"""
import os, shutil, sqlite3, sys, tempfile
from pathlib import Path

def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="bt_p7_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)
    db = base / "p7.db"
    c = sqlite3.connect(str(db))
    c.execute("CREATE TABLE photos(id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT UNIQUE)")
    c.commit()
    fails = []
    def check(cond, msg):
        print(("PASS " if cond else "FAIL ") + msg)
        if not cond:
            fails.append(msg)
    cur = c.execute("INSERT INTO photos(path) VALUES(?)", (str(base / "a.jpg"),))
    rid = cur.lastrowid
    c.commit()
    real = c.execute("SELECT id FROM photos WHERE path=?", (str(base / "a.jpg"),)).fetchone()[0]
    check(rid == real and rid == 1, "单条 execute INSERT 后 lastrowid == 实际 id (%r/%r)" % (rid, real))
    c.execute("DELETE FROM photos WHERE id=?", (rid,))
    c.commit()
    cur = c.execute("INSERT INTO photos(path) VALUES(?)", (str(base / "b.jpg"),))
    rid2 = cur.lastrowid
    c.commit()
    check(rid2 > rid and rid2 != rid, "AUTOINCREMENT 不复用已删 id (old=%r new=%r)" % (rid, rid2))
    c.execute("INSERT INTO photos(id,path) VALUES(?,?)", (100, str(base / "c.jpg")))
    c.commit()
    seq = c.execute("SELECT seq FROM sqlite_sequence WHERE name='photos'").fetchone()[0]
    check(seq >= 100, "显式 id 推进 sqlite_sequence (seq=%r)" % (seq,))
    cur = c.execute("INSERT INTO photos(path) VALUES(?)", (str(base / "d.jpg"),))
    rid3 = cur.lastrowid
    c.commit()
    check(rid3 > 100, "显式 id 后自动 id > 显式值 (got %r)" % (rid3,))
    c.close()
    print("P7 SUMMARY: %d failed" % len(fails))
    print("P7 RESULT:", "PASS" if not fails else "FAIL")
    print("EXIT_CODE=%d" % (0 if not fails else 1))
    sys.exit(0 if not fails else 1)

if __name__ == "__main__":
    main()
