# -*- coding: utf-8 -*-
"""P1 整改验证：原子写入临时文件所有权（V12 B1 第二轮）。

覆盖：临时文件冲突 / 替换 / 重试 / 进程崩溃残留 / 身份不符不删 / 不按路径盲删。
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker, S, mkroot  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


def tmps_under(d):
    return sorted(p.name for p in Path(d).iterdir() if p.name.endswith(".tmp"))


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_atomic_write")
    os.makedirs(base, exist_ok=True)
    c = Checker("ATOMIC_WRITE")

    # ---------------- A. write_new_atomic: 给定 tmp 已存在（冲突，不删不覆盖）----------------
    root = mkroot(os.path.join(base, "a_conflict_new"), "r")
    target = root / "target.txt"
    foreign = root / "given.tmp"
    foreign.write_bytes(b"FOREIGN-CONTENT")
    raised = None
    try:
        S.write_new_atomic(target, b"NEW", tmp_path=foreign)
    except S.TempFileConflict as e:
        raised = e
    c.check("A: write_new_atomic given tmp exists -> TempFileConflict", raised is not None)
    c.check("A: foreign tmp NOT deleted/overwritten; target NOT created",
            foreign.read_bytes() == b"FOREIGN-CONTENT" and not target.exists())

    # ---------------- B. write_replace_atomic: 给定 tmp 已存在（目标存在也不动）----------------
    root = mkroot(os.path.join(base, "b_conflict_replace"), "r")
    target = root / "target.txt"
    target.write_bytes(b"OLD")
    foreign = root / "given.tmp"
    foreign.write_bytes(b"FOREIGN-CONTENT")
    raised = None
    try:
        S.write_replace_atomic(target, b"NEW", tmp_path=foreign)
    except S.TempFileConflict as e:
        raised = e
    c.check("B: write_replace_atomic given tmp exists -> TempFileConflict", raised is not None)
    c.check("B: target OLD preserved & foreign tmp preserved",
            target.read_bytes() == b"OLD"
            and foreign.read_bytes() == b"FOREIGN-CONTENT")

    # ---------------- C. write_new_atomic 成功 & 目标已存在不覆盖 ----------------
    root = mkroot(os.path.join(base, "c_new_success"), "r")
    target = root / "a.txt"
    S.write_new_atomic(target, b"FIRST")
    c.check("C: write_new_atomic lands data; no tmp residue",
            target.read_bytes() == b"FIRST" and tmps_under(root) == [],
            tmps_under(root))
    raised = None
    try:
        S.write_new_atomic(target, b"SECOND")
    except FileExistsError as e:
        raised = e
    c.check("C: second write_new_atomic -> FileExistsError; target unchanged; own tmp cleaned",
            raised is not None and target.read_bytes() == b"FIRST"
            and tmps_under(root) == [], "%s %s" % (raised, tmps_under(root)))

    # ---------------- D. write_replace_atomic 替换 ----------------
    root = mkroot(os.path.join(base, "d_replace"), "r")
    target = root / "a.txt"
    target.write_bytes(b"OLD")
    S.write_replace_atomic(target, b"NEW")
    c.check("D: write_replace_atomic replaces content; no tmp residue",
            target.read_bytes() == b"NEW" and tmps_under(root) == [],
            tmps_under(root))

    # ---------------- E. 写入失败清理自有 tmp + 重试成功 ----------------
    root = mkroot(os.path.join(base, "e_fail_retry"), "r")
    target = root / "a.txt"
    orig_w = S._write_all_fsync

    def half_write_then_fail(fd, data):
        os.write(fd, b"HALF")
        raise OSError(5, "simulated write failure")
    S._write_all_fsync = half_write_then_fail
    raised = None
    try:
        S.write_new_atomic(target, b"FULL-DATA")
    except OSError as e:
        raised = e
    finally:
        S._write_all_fsync = orig_w
    c.check("E: write failure raises; own tmp cleaned; target absent",
            raised is not None and not target.exists() and tmps_under(root) == [],
            "%s %s" % (raised, tmps_under(root)))
    S.write_new_atomic(target, b"FULL-DATA")
    c.check("E: retry succeeds after failure",
            target.read_bytes() == b"FULL-DATA" and tmps_under(root) == [])

    # ---------------- F. 默认唯一 tmp 冲突（模拟默认路径已被占用）----------------
    root = mkroot(os.path.join(base, "f_default_tmp_conflict"), "r")
    target = root / "a.txt"
    fixed = Path(str(target) + ".fixed.tmp")
    fixed.write_bytes(b"FOREIGN-DEFAULT")
    orig_def = S._tmp_default
    S._tmp_default = lambda t: fixed
    raised = None
    try:
        S.write_new_atomic(target, b"DATA")
    except S.TempFileConflict as e:
        raised = e
    finally:
        S._tmp_default = orig_def
    c.check("F: default tmp path exists -> TempFileConflict; foreign preserved; target absent",
            raised is not None and fixed.read_bytes() == b"FOREIGN-DEFAULT"
            and not target.exists())

    # ---------------- G. 身份不符不删（所有权校验）----------------
    root = mkroot(os.path.join(base, "g_ownership"), "r")
    p = root / "owned.tmp"
    fd, ident = S._exclusive_create_tmp(p)
    os.write(fd, b"MINE")
    os.close(fd)
    time.sleep(0.05)
    os.remove(str(p))
    p.write_bytes(b"DIFFERENT-OWNER-NEW-FILE")
    same = S.identity_matches(p, ident)
    S._discard_own_tmp(p, ident)
    c.check("G: replaced file identity differs; _discard_own_tmp does NOT delete it",
            (not same) and p.exists() and p.read_bytes() == b"DIFFERENT-OWNER-NEW-FILE",
            "same=%s exists=%s" % (same, p.exists()))
    q = root / "owned2.tmp"
    fd2, ident2 = S._exclusive_create_tmp(q)
    os.write(fd2, b"MINE")
    os.close(fd2)
    S._discard_own_tmp(q, ident2)
    c.check("G: own tmp with matching identity IS discarded", not q.exists())

    # ---------------- H. 进程崩溃残留：不得被后续调用清理 ----------------
    root = mkroot(os.path.join(base, "h_crash_residue"), "r")
    residue = root / "crashed.tmp"
    code = (
        "import os, sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "from pathlib import Path\n"
        "from app.core import db_safety as S\n"
        "p = Path(sys.argv[2])\n"
        "fd, ident = S._exclusive_create_tmp(p)\n"
        "os.write(fd, b'PARTIAL-CRASH-DATA')\n"
        "os.fsync(fd)\n"
        "os._exit(9)\n"
    )
    r = subprocess.run([sys.executable, "-c", code, str(REPO), str(residue)])
    c.check("H: child crashed (exit=9), residue tmp left with partial data",
            r.returncode == 9 and residue.exists()
            and residue.read_bytes() == b"PARTIAL-CRASH-DATA",
            "rc=%s" % r.returncode)
    target = root / "a.txt"
    S.write_new_atomic(target, b"DATA-1")
    S.write_replace_atomic(target, b"DATA-2")
    c.check("H: later write_new/write_replace do NOT delete crash residue",
            target.read_bytes() == b"DATA-2" and residue.exists()
            and residue.read_bytes() == b"PARTIAL-CRASH-DATA")
    raised = None
    other = root / "b.txt"
    try:
        S.write_new_atomic(other, b"DATA-3", tmp_path=residue)
    except S.TempFileConflict as e:
        raised = e
    c.check("H: reusing crash residue tmp path -> TempFileConflict; residue untouched",
            raised is not None and not other.exists() and residue.exists()
            and residue.read_bytes() == b"PARTIAL-CRASH-DATA")

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
