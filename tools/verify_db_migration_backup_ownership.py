# -*- coding: utf-8 -*-
"""第三轮 P1 验证：DB-008 _backup_before_migration 临时文件所有权。

覆盖：
- 外来 .part 碰撞（含模拟崩溃残留）→ 绝不覆盖/删除/打开，改用另一唯一名成功
- 异常退出（备份过程抛错）→ 只清理自有 .part，不按路径盲删
- 身份变化（.part 被替换后失败）→ 身份不一致不删除外来文件
- 目标文件并发出现（落定瞬间出现同名正式备份）→ 不覆盖，换唯一名重试
- 正式备份名已存在 → 不覆盖已有文件
- quick_check 不通过 → 失败且只清理自有 .part，不落定正式备份
"""
from __future__ import annotations

import os
import sqlite3
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker, mkroot  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from app.db import Library  # noqa: E402


class _FakeUUID:
    hex = "a" * 32


def case_lib(base, name):
    root = mkroot(os.path.join(base, name), "r")
    lib = Library(root)
    bdir = root / "backups"
    if bdir.is_dir():
        for f in bdir.iterdir():
            if f.is_file():
                f.unlink()
    return root, root / "catalog.db", lib, bdir


def base_name(stamp="20261216-120000"):
    return "catalog-pre-migration-%s-%d.db" % (stamp, os.getpid())


def parts_in(bdir):
    return sorted(p.name for p in Path(bdir).iterdir()
                  if p.is_file() and p.name.endswith(".part"))


def qc_ok(db):
    con = sqlite3.connect(str(db))
    try:
        return [tuple(r) for r in con.execute("PRAGMA quick_check").fetchall()] == [("ok",)]
    finally:
        con.close()


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_db008_backup_owner")
    os.makedirs(base, exist_ok=True)
    c = Checker("BACKUP_OWNERSHIP")
    orig_strftime = time.strftime
    orig_uuid4 = uuid.uuid4
    orig_rename = os.rename
    orig_connect = sqlite3.connect
    orig_connect_attr = sqlite3.connect

    def patch_time_uuid():
        time.strftime = lambda fmt, t=None: "20261216-120000"
        uuid.uuid4 = lambda: _FakeUUID()

    def restore_time_uuid():
        time.strftime = orig_strftime
        uuid.uuid4 = orig_uuid4

    # ---------- 1. 外来 .part 碰撞（固定 uuid 制造同名 .part 文件）----------
    root, db, lib, bdir = case_lib(base, "s1_foreign_part_collision")
    bdir.mkdir(parents=True, exist_ok=True)
    b = base_name()
    foreign = bdir / (b + ".aaaaaaaaaa.part")
    foreign.write_bytes(b"FOREIGN-PART-RESIDUE")
    try:
        patch_time_uuid()
        final = lib._backup_before_migration()
    finally:
        restore_time_uuid()
    try:
        c.check("S1 foreign .part collision: foreign file NOT deleted/overwritten",
                foreign.exists() and foreign.read_bytes() == b"FOREIGN-PART-RESIDUE")
        c.check("S1 backup succeeds under non-colliding unique .part and lands "
                "without overwrite; quick_check ok",
                Path(final).exists() and Path(final).name == b
                and qc_ok(final), str(final))
        c.check("S1 no own .part residue left; only foreign .part remains",
                parts_in(bdir) == [foreign.name], parts_in(bdir))
    finally:
        lib.close()

    # ---------- 2. 目标正式名已存在：不得覆盖 ----------
    root, db, lib, bdir = case_lib(base, "s2_final_exists")
    bdir.mkdir(parents=True, exist_ok=True)
    b = base_name()
    existing = bdir / b
    existing.write_bytes(b"EXISTING-FINAL-BACKUP-CONTENT")
    try:
        patch_time_uuid()
        final = lib._backup_before_migration()
    finally:
        restore_time_uuid()
    try:
        c.check("S2 existing final backup NOT overwritten",
                existing.read_bytes() == b"EXISTING-FINAL-BACKUP-CONTENT")
        c.check("S2 new backup lands under next unique name; quick_check ok",
                Path(final).exists() and Path(final).name == b[:-3] + "-2.db"
                and qc_ok(final), str(final))
        c.check("S2 no own .part residue left", parts_in(bdir) == [], parts_in(bdir))
    finally:
        lib.close()

    # ---------- 3. 目标文件并发出现（落定瞬间 racer 创建同名）----------
    root, db, lib, bdir = case_lib(base, "s3_race_land")
    bdir.mkdir(parents=True, exist_ok=True)
    b = base_name()
    state = {"n": 0}

    def raced_rename(a, bpath):
        state["n"] += 1
        if state["n"] == 1:
            with open(bpath, "wb") as f:
                f.write(b"RACER-CONCURRENT-TARGET")
            raise FileExistsError(17, "File exists", str(bpath))
        return orig_rename(a, bpath)

    try:
        patch_time_uuid()
        os.rename = raced_rename
        final = lib._backup_before_migration()
    finally:
        os.rename = orig_rename
        restore_time_uuid()
    racer = bdir / b
    try:
        c.check("S3 concurrent target file preserved (not overwritten)",
                racer.exists() and racer.read_bytes() == b"RACER-CONCURRENT-TARGET")
        c.check("S3 backup retried under next unique name; quick_check ok",
                Path(final).exists() and Path(final).name == b[:-3] + "-2.db"
                and state["n"] >= 2 and qc_ok(final), "%s calls=%d" % (final, state["n"]))
        c.check("S3 no own .part residue left", parts_in(bdir) == [], parts_in(bdir))
    finally:
        lib.close()

    # ---------- 4. 异常退出（备份过程失败）→ 只清理自有 .part ----------
    root, db, lib, bdir = case_lib(base, "s4_failure_cleanup")
    bdir.mkdir(parents=True, exist_ok=True)
    b = base_name()

    def fail_connect(*a, **kw):
        if a and ".part" in str(a[0]):
            raise OSError(5, "simulated crash during backup")
        return orig_connect(*a, **kw)

    raised = None
    try:
        patch_time_uuid()
        sqlite3.connect = fail_connect
        try:
            lib._backup_before_migration()
        except OSError as e:
            raised = e
    finally:
        sqlite3.connect = orig_connect
        restore_time_uuid()
    try:
        c.check("S4 failure raises; own .part cleaned; no final backup created",
                raised is not None and parts_in(bdir) == []
                and not (bdir / b).exists(),
                "%s parts=%s" % (raised, parts_in(bdir)))
    finally:
        lib.close()

    # ---------- 5. 身份变化（.part 被替换后失败）→ 不删外来文件 ----------
    root, db, lib, bdir = case_lib(base, "s5_identity_change")
    bdir.mkdir(parents=True, exist_ok=True)
    b = base_name()
    state = {"n": 0}

    def swap_connect(*a, **kw):
        if a and ".part" in str(a[0]):
            state["n"] += 1
            if state["n"] == 2:
                p = str(a[0])
                os.remove(p)
                with open(p, "wb") as f:
                    f.write(b"SWAPPED-FOREIGN-PART")
                raise OSError(5, "identity changed (simulated)")
        return orig_connect(*a, **kw)

    raised = None
    try:
        patch_time_uuid()
        sqlite3.connect = swap_connect
        try:
            lib._backup_before_migration()
        except OSError as e:
            raised = e
    finally:
        sqlite3.connect = orig_connect
        restore_time_uuid()
    try:
        swapped = bdir / (b + ".aaaaaaaaaa.part")
        c.check("S5 identity mismatch: foreign swapped file NOT deleted (no path-blind delete)",
                raised is not None and swapped.exists()
                and swapped.read_bytes() == b"SWAPPED-FOREIGN-PART",
                "%s exists=%s" % (raised, swapped.exists()))
        c.check("S5 no final backup landed",
                not (bdir / b).exists() and not (bdir / (b[:-3] + "-2.db")).exists())
    finally:
        lib.close()

    # ---------- 6. quick_check 失败 → 失败清理自有 part，不落定 ----------
    root, db, lib, bdir = case_lib(base, "s6_quick_check_fail")
    bdir.mkdir(parents=True, exist_ok=True)
    b = base_name()
    state = {"n": 0}

    class _FakeCur:
        def fetchall(self):
            return [("corrupt",)]

    class _FakeConn:
        def execute(self, sql):
            return _FakeCur()

        def close(self):
            pass

    def bad_quickcheck_connect(*a, **kw):
        if a and ".part" in str(a[0]):
            state["n"] += 1
            if state["n"] == 2:
                return _FakeConn()
        return orig_connect(*a, **kw)

    raised = None
    try:
        patch_time_uuid()
        sqlite3.connect = bad_quickcheck_connect
        try:
            lib._backup_before_migration()
        except RuntimeError as e:
            raised = e
    finally:
        sqlite3.connect = orig_connect
        restore_time_uuid()
    try:
        c.check("S6 quick_check failure raises; own .part cleaned; no final backup",
                raised is not None and "quick_check" in str(raised)
                and parts_in(bdir) == [] and not (bdir / b).exists(),
                "%s parts=%s" % (raised, parts_in(bdir)))
    finally:
        lib.close()

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
