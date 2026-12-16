# -*- coding: utf-8 -*-
"""BT-IMP-003 验证：_merge_pairs 只处理本批及同目录候选，不误合并历史记录；
新 JPG 可与库内已有 RAW 配对，新 RAW 可与库内已有 JPG 配对。"""
import os, shutil, sys, tempfile
from pathlib import Path
PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
from app.db import Library
from app.core.importer import _merge_pairs

FAILED = []
def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILED.append(msg)

def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="bt_b3_imp3_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    d = base / "photos"; d.mkdir(parents=True)
    lib = Library(base / "lib")

    def new_batch():
        cur = lib.conn.execute(
            "INSERT INTO batches(mode,dest,region_id,count) VALUES('ref',?,?,0)",
            (str(d), "CN"))
        lib.conn.commit()
        return cur.lastrowid

    def add(name, batch, content):
        p = d / name
        p.write_bytes(content)
        h = __import__("hashlib").sha256(content).hexdigest()
        return lib.add_photo(str(p), h, len(content), p.stat().st_mtime, 10, 10, batch)

    b1 = new_batch()
    old_j = add("old.jpg", b1, b"oldjpg")
    old_r = add("old.dng", b1, b"oldraw")
    b2 = new_batch()
    add("new.jpg", b2, b"newjpg")
    n0 = _merge_pairs(lib, b2)
    check(n0 == 0, "无关新批次不合并历史 JPG+RAW (got %s)" % n0)
    check(lib.conn.execute("SELECT raw_path FROM photos WHERE id=?", (old_j,)).fetchone()["raw_path"] is None,
          "历史 JPG raw_path 未变")
    check(lib.conn.execute("SELECT COUNT(*) FROM photos WHERE id=?", (old_r,)).fetchone()[0] == 1,
          "历史 RAW 独立行保留")

    # 新 JPG + 库内已有 RAW
    b3 = new_batch()
    new_j = add("pair1.jpg", b3, b"pairjpg")
    old_raw = add("pair1.dng", b1, b"pairraw")
    n1 = _merge_pairs(lib, b3)
    row = lib.conn.execute("SELECT raw_path FROM photos WHERE id=?", (new_j,)).fetchone()
    check(n1 == 1 and row["raw_path"] == str(d / "pair1.dng"),
          "新 JPG 与库内已有 RAW 配对成功")
    check(lib.conn.execute("SELECT COUNT(*) FROM photos WHERE id=?", (old_raw,)).fetchone()[0] == 0,
          "配对的 RAW 独立行删除")

    # 新 RAW + 库内已有 JPG
    old_j2 = add("pair2.jpg", b1, b"pairjpg2")
    b4 = new_batch()
    new_r2 = add("pair2.dng", b4, b"pairraw2")
    n2 = _merge_pairs(lib, b4)
    row2 = lib.conn.execute("SELECT raw_path FROM photos WHERE id=?", (old_j2,)).fetchone()
    check(n2 == 1 and row2["raw_path"] == str(d / "pair2.dng"),
          "新 RAW 与库内已有 JPG 配对成功")
    check(lib.conn.execute("SELECT COUNT(*) FROM photos WHERE id=?", (new_r2,)).fetchone()[0] == 0,
          "配对的新 RAW 独立行删除")

    # 幂等重跑
    check(_merge_pairs(lib, b3) == 0 and _merge_pairs(lib, b4) == 0,
          "重复运行不重复配对")
    lib.conn.close()
    print("IMP_003 SUMMARY: %d failed" % len(FAILED))
    print("IMP_003 RESULT:", "PASS" if not FAILED else "FAIL")
    sys.exit(0 if not FAILED else 1)

if __name__ == "__main__":
    main()
