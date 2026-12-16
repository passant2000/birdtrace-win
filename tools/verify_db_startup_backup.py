# -*- coding: utf-8 -*-
"""P1 整改验证：启动保护备份只读源 / 不覆盖已有目标 / 不删未知 .part（V12 B1 第二轮）。"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker, S, make_valid_db, mkroot  # noqa: E402


def make_wal_leftover(base, name):
    """子进程用 WAL + wal_autocheckpoint=0 写入后 os._exit，留下 -wal/-shm（合成库）。"""
    root = mkroot(os.path.join(base, name), "r")
    db = root / "catalog.db"
    make_valid_db(db, rows=2)
    child = (
        "import os, sqlite3, sys\n"
        "db = sys.argv[1]\n"
        "con = sqlite3.connect(db)\n"
        "con.execute('PRAGMA journal_mode=WAL')\n"
        "con.execute('PRAGMA wal_autocheckpoint=0')\n"
        "con.execute('CREATE TABLE IF NOT EXISTS wal_probe(x)')\n"
        "con.execute('INSERT INTO wal_probe(x) VALUES(42)')\n"
        "con.commit()\n"
        "os._exit(0)\n"
    )
    subprocess.run([sys.executable, "-c", child, str(db)], check=True)
    return root, db


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_startup_backup")
    os.makedirs(base, exist_ok=True)
    c = Checker("STARTUP_BACKUP")

    # ---------------- A. 只读源（WAL 未 checkpoint，mode=ro URI + Backup API）----------------
    root, db = make_wal_leftover(base, "a_ro_wal")
    wal = Path(str(db) + "-wal")
    shm = Path(str(db) + "-shm")
    c.check("A: WAL & SHM exist before backup (child crashed without checkpoint)",
            wal.exists() and shm.exists())
    db_before = S.file_record(db)
    wal_before = S.file_record(wal)
    shm_exist_before = shm.exists()
    captured = []
    orig_connect = sqlite3.connect

    def spy_connect(*a, **k):
        captured.append((a, dict(k)))
        return orig_connect(*a, **k)
    sqlite3.connect = spy_connect
    try:
        p = S.make_startup_safety_backup(db, root / "backups", kind="protect")
    finally:
        sqlite3.connect = orig_connect
    src_calls = [(a, k) for a, k in captured
                 if a and "catalog.db" in str(a[0])]
    c.check("A: source opened read-only SQLite URI mode=ro (uri=True), once",
            len(src_calls) == 1 and "mode=ro" in str(src_calls[0][0][0])
            and src_calls[0][1].get("uri") is True,
            "calls=%r" % [(str(x[0][0]), x[1]) for x in captured])
    c.check("A: DB identity/size/sha unchanged by backup",
            S.record_matches(db, db_before))
    c.check("A: WAL identity/size/sha unchanged by backup",
            S.record_matches(wal, wal_before))
    c.check("A: SHM existence unchanged by backup",
            shm.exists() == shm_exist_before)
    c.check("A: backup lands as protect file", p.exists()
            and p.name.startswith("catalog-protect-"))
    try:
        S._validate_backup_file(p)
        qc_ok = True
    except Exception as e:
        qc_ok = False
        qc_err = str(e)
    c.check("A: backup quick_check ok (via _validate_backup_file)", qc_ok,
            "" if qc_ok else qc_err)
    con = sqlite3.connect(str(p))
    try:
        qc = con.execute("PRAGMA quick_check").fetchall()
        n_probe = con.execute("SELECT count(*) FROM wal_probe").fetchone()[0]
        n_photos = con.execute("SELECT count(*) FROM photos").fetchone()[0]
    finally:
        con.close()
    c.check("A: backup contains committed WAL rows (wal_probe=1, photos=2)",
            qc == [("ok",)] and n_probe == 1 and n_photos == 2,
            "qc=%r probe=%r photos=%r" % (qc, n_probe, n_photos))

    # ---------------- B. 目标已存在不得覆盖（固定时间戳）----------------
    root = mkroot(os.path.join(base, "b_no_overwrite"), "r")
    db = root / "catalog.db"
    make_valid_db(db, rows=1)
    bdir = root / "backups"
    bdir.mkdir(parents=True)
    keep1 = bdir / "catalog-20261216-120000.db"
    keep2 = bdir / "catalog-20261216-120000-2.db"
    keep1.write_bytes(b"KEEP-EXISTING-1")
    keep2.write_bytes(b"KEEP-EXISTING-2")
    orig_strftime = S.time.strftime
    S.time.strftime = lambda fmt, t=None: "20261216-120000"
    try:
        p = S.make_startup_safety_backup(db, bdir, kind="normal")
    finally:
        S.time.strftime = orig_strftime
    c.check("B: existing target files NOT overwritten (bytes unchanged)",
            keep1.read_bytes() == b"KEEP-EXISTING-1"
            and keep2.read_bytes() == b"KEEP-EXISTING-2")
    c.check("B: new backup landed under next unique name (-3.db)",
            p.name == "catalog-20261216-120000-3.db", p.name)
    try:
        S._validate_backup_file(p)
        ok_b = True
    except Exception as e:
        ok_b = False
        err_b = str(e)
    c.check("B: new backup quick_check ok", ok_b, "" if ok_b else err_b)

    # ---------------- C. 归属不明的 .part 不得删除 ----------------
    root = mkroot(os.path.join(base, "c_unknown_part"), "r")
    db = root / "catalog.db"
    make_valid_db(db, rows=1)
    bdir = root / "backups"
    bdir.mkdir(parents=True)
    pid = os.getpid()
    unk1 = bdir / ("catalog-protect-20261216-120000-%d.db.deadbeef00.part" % pid)
    unk2 = bdir / ("catalog-protect-20261216-120000-%d.db.part" % pid)
    unk1.write_bytes(b"UNKNOWN-PART-TOKEN")
    unk2.write_bytes(b"UNKNOWN-PART-LEGACY")
    S.time.strftime = lambda fmt, t=None: "20261216-120000"
    try:
        p = S.make_startup_safety_backup(db, bdir, kind="protect")
    finally:
        S.time.strftime = orig_strftime
    c.check("C: unknown .part files NOT deleted / modified",
            unk1.exists() and unk1.read_bytes() == b"UNKNOWN-PART-TOKEN"
            and unk2.exists() and unk2.read_bytes() == b"UNKNOWN-PART-LEGACY")
    parts_left = sorted(x.name for x in bdir.glob("*.part"))
    c.check("C: no own .part residue left after success; only unknown parts remain",
            parts_left == sorted([unk1.name, unk2.name]), parts_left)
    try:
        S._validate_backup_file(p)
        ok_c = True
    except Exception as e:
        ok_c = False
        err_c = str(e)
    c.check("C: backup quick_check ok", ok_c, "" if ok_c else err_c)

    # ---------------- D. 并发目标占用（落定时目标突然出现）→ 换唯一名重试，不覆盖 ----------------
    root = mkroot(os.path.join(base, "d_race_land"), "r")
    db = root / "catalog.db"
    make_valid_db(db, rows=1)
    bdir = root / "backups"
    bdir.mkdir(parents=True)
    orig_rename = os.rename
    state = {"n": 0, "racer": None}

    def raced_rename(a, b):
        state["n"] += 1
        if state["n"] == 1:
            state["racer"] = str(b)
            with open(b, "wb") as f:
                f.write(b"RACER-FILE")
            raise FileExistsError(17, "File exists", str(b))
        return orig_rename(a, b)
    os.rename = raced_rename
    try:
        p = S.make_startup_safety_backup(db, bdir, kind="protect")
    finally:
        os.rename = orig_rename
    racer = Path(state["racer"]) if state["racer"] else None
    c.check("D: concurrent target file preserved (not overwritten)",
            racer is not None and racer.exists()
            and racer.read_bytes() == b"RACER-FILE")
    c.check("D: retried landing under next unique name & quick_check ok",
            racer is not None and p != racer and p.exists()
            and p.name.endswith("-2.db") and state["n"] >= 2,
            "%s (rename calls=%d)" % (p.name, state["n"]))
    try:
        S._validate_backup_file(p)
        ok_d = True
    except Exception as e:
        ok_d = False
        err_d = str(e)
    c.check("D: retried backup quick_check ok", ok_d, "" if ok_d else err_d)
    parts_left_d = [x.name for x in bdir.glob("*.part")]
    c.check("D: no own .part residue left after retry", parts_left_d == [],
            parts_left_d)

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
