# -*- coding: utf-8 -*-
"""BT-FS-003 验证：同名重链接 Hash 相同更新路径；Hash 不同必须明确确认才更新
path+hash；拒绝/无回调保留原记录/旧 Hash/不覆盖不删除。"""
import hashlib, os, shutil, sys, tempfile
from pathlib import Path
PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
from app.db import Library

FAILED = []
def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILED.append(msg)

def sha(b):
    import tempfile
    from app.media import file_hash
    p = Path(tempfile.mkdtemp()) / "h.bin"
    p.write_bytes(b)
    return file_hash(p)

def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="bt_b3_fs3_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    src = base / "src"; src.mkdir(parents=True)
    moved = base / "moved"; moved.mkdir(parents=True)
    lib = Library(base / "lib")

    def add(p, content):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
        return lib.add_photo(str(p), sha(content), len(content),
                            p.stat().st_mtime, 10, 10, 0)

    # 1) hash same -> relink updates path
    p1 = src / "a.jpg"; pid1 = add(p1, b"aaa")
    p1.rename(moved / "a.jpg")
    n = lib.relink_photos(moved)
    r = lib.conn.execute("SELECT path, file_hash FROM photos WHERE id=?", (pid1,)).fetchone()
    check(n == 1 and Path(r["path"]) == moved / "a.jpg" and r["file_hash"] == sha(b"aaa"),
          "Hash 相同允许重链并更新路径")
    # reset missing: remove moved file and create mismatch candidate
    (moved / "a.jpg").unlink()

    # 2) same name, different content, no callback -> keep original record/hash
    p2 = src / "b.jpg"; pid2 = add(p2, b"oldbbb"); p2.unlink()
    (moved / "b.jpg").write_bytes(b"newbbb")
    n0 = lib.relink_photos(moved)
    r2 = lib.conn.execute("SELECT path, file_hash FROM photos WHERE id=?", (pid2,)).fetchone()
    check(n0 == 0 and r2["path"] == str(p2) and r2["file_hash"] == sha(b"oldbbb"),
          "Hash 不同且无确认：保留原记录/旧 Hash")

    # 3) callback refuses -> same
    seen = []
    def refuse(old, new, oh, nh):
        seen.append((old, new, oh, nh))
        return False
    n1 = lib.relink_photos(moved, confirm_mismatch=refuse)
    check(n1 == 0 and len(seen) == 1 and seen[0][2] == sha(b"oldbbb")
          and seen[0][3] == sha(b"newbbb"),
          "Hash 不同明确提示（回调收到新旧 path/hash），拒绝后不更新")

    # 4) user confirms -> update path AND hash
    def accept(old, new, oh, nh):
        return True
    n2 = lib.relink_photos(moved, confirm_mismatch=accept)
    r3 = lib.conn.execute("SELECT path, file_hash, missing FROM photos WHERE id=?", (pid2,)).fetchone()
    check(n2 == 1 and Path(r3["path"]) == moved / "b.jpg"
          and r3["file_hash"] == sha(b"newbbb") and r3["missing"] == 0,
          "用户明确确认后更新路径和 Hash")

    # 5) no overwrite/delete of candidate or original record when refused
    p4 = src / "c.jpg"; pid4 = add(p4, b"oldccc"); p4.unlink()
    (moved / "c.jpg").write_bytes(b"otherccc")
    lib.relink_photos(moved, confirm_mismatch=refuse)
    check((moved / "c.jpg").exists() and lib.conn.execute(
        "SELECT file_hash FROM photos WHERE id=?", (pid4,)).fetchone()["file_hash"] == sha(b"oldccc"),
        "拒绝时文件未被覆盖/删除，旧 Hash 未改")
    lib.conn.close()
    print("FS_003 SUMMARY: %d failed" % len(FAILED))
    print("FS_003 RESULT:", "PASS" if not FAILED else "FAIL")
    sys.exit(0 if not FAILED else 1)

if __name__ == "__main__":
    main()
