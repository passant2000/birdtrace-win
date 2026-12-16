# -*- coding: utf-8 -*-
"""BT-FS-002 验证：relink_one/relink_photos 同步 Sidecar 脏标记并失效文件状态缓存；
BT-FS-004 验证：重链接角色白名单（成品/视频/附属 RAW 可重链；孤立纯 RAW 不重链）。"""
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
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="bt_b3_fs24_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    src = base / "src"; src.mkdir(parents=True)
    moved = base / "moved"; moved.mkdir(parents=True)
    lib = Library(base / "lib")

    def add(name, content, **extra):
        p = src / name
        p.write_bytes(content)
        pid = lib.add_photo(str(p), sha(content), len(content),
                            p.stat().st_mtime, 10, 10, 0)
        if extra:
            sets = ",".join("%s=?" % k for k in extra)
            lib.conn.execute(f"UPDATE photos SET {sets} WHERE id=?",
                             list(extra.values()) + [pid])
            lib.conn.commit()
        return pid, p

    # FS-002 relink_one dirty + fs gen
    pid, p = add("a.jpg", b"relinkone")
    target = moved / "a.jpg"; target.write_bytes(b"relinkone")
    p.unlink()
    lib._sc_dirty = set() if hasattr(lib, "_sc_dirty") else None
    # initialize dirty attrs via touch with no-op? directly clear after init
    gen0 = getattr(lib, "_fs_gen", 0)
    n = lib.relink_one(pid, str(target), sha(b"relinkone"))
    check(n == 1, "relink_one hash 校验通过")
    check(getattr(lib, "_fs_gen", 0) > gen0, "relink_one 失效文件状态缓存(代数增长)")
    check(lib.sidecar_dirty_count() >= 1, "relink_one 后 Sidecar 标脏")

    # FS-004: attached RAW relink + video + mpo + pure RAW skip
    # attached raw
    raw_old = src / "b.dng"; raw_old.write_bytes(b"rawb")
    jpg_old = src / "b.jpg"; jpg_old.write_bytes(b"jpgb")
    pid_b = lib.add_photo(str(jpg_old), sha(b"jpgb"), 4, jpg_old.stat().st_mtime, 10, 10, 0)
    lib.conn.execute("UPDATE photos SET raw_path=?, raw_hash=? WHERE id=?",
                     (str(raw_old), sha(b"rawb"), pid_b))
    lib.conn.commit()
    jpg_old.unlink(); raw_old.unlink()
    (moved / "b.jpg").write_bytes(b"jpgb")
    (moved / "b.dng").write_bytes(b"rawb")
    # video
    vid_old = src / "v.mp4"; vid_old.write_bytes(b"vidbytes")
    pid_v = lib.add_photo(str(vid_old), sha(b"vidbytes"), 8, vid_old.stat().st_mtime, 10, 10, 0)
    lib.conn.execute("UPDATE photos SET is_video=1 WHERE id=?", (pid_v,)); lib.conn.commit()
    vid_old.unlink(); (moved / "v.mp4").write_bytes(b"vidbytes")
    # mpo finished image
    mpo_old = src / "m.mpo"; mpo_old.write_bytes(b"mpobytes")
    pid_m = lib.add_photo(str(mpo_old), sha(b"mpobytes"), 8, mpo_old.stat().st_mtime, 10, 10, 0)
    mpo_old.unlink(); (moved / "m.mpo").write_bytes(b"mpobytes")
    # pure RAW historical record: should NOT be relinked
    pr_old = src / "pure.dng"; pr_old.write_bytes(b"pureraw")
    pid_pr = lib.add_photo(str(pr_old), sha(b"pureraw"), 7, pr_old.stat().st_mtime, 10, 10, 0)
    pr_old.unlink(); (moved / "pure.dng").write_bytes(b"pureraw")

    n2 = lib.relink_photos(moved)
    rb = lib.conn.execute("SELECT path, raw_path FROM photos WHERE id=?", (pid_b,)).fetchone()
    check(rb["path"] == str(moved / "b.jpg") and rb["raw_path"] == str(moved / "b.dng"),
          "附属 RAW 随主文件重链并更新 raw_path")
    rv = lib.conn.execute("SELECT path, missing FROM photos WHERE id=?", (pid_v,)).fetchone()
    check(rv["path"] == str(moved / "v.mp4") and rv["missing"] == 0, "视频可重链")
    rm = lib.conn.execute("SELECT path, missing FROM photos WHERE id=?", (pid_m,)).fetchone()
    check(rm["path"] == str(moved / "m.mpo") and rm["missing"] == 0, "MPO 可重链")
    rp = lib.conn.execute("SELECT path FROM photos WHERE id=?", (pid_pr,)).fetchone()
    check(rp["path"] == str(pr_old), "孤立纯 RAW 不在重链范围（保留原记录）")
    lib.conn.close()
    print("FS_002_004 SUMMARY: %d failed" % len(FAILED))
    print("FS_002_004 RESULT:", "PASS" if not FAILED else "FAIL")
    sys.exit(0 if not FAILED else 1)

if __name__ == "__main__":
    main()
