# -*- coding: utf-8 -*-
"""B1 恢复测试共享工具（verify_db_recovery_*.py 用）。"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import db_safety as S      # noqa: E402
from app.core import db_recovery as R    # noqa: E402

PASS = "PASS"
FAIL = "FAIL"


class Checker:
    def __init__(self, prefix):
        self.prefix = prefix
        self.npass = 0
        self.nfail = 0
        self.failed = []

    def check(self, name, cond, detail=""):
        ok = bool(cond)
        if ok:
            self.npass += 1
        else:
            self.nfail += 1
            self.failed.append(name)
        print("[%s] %s%s" % (PASS if ok else FAIL, name,
                             (" -- " + str(detail)) if detail != "" else ""))
        return ok

    def finish(self):
        print("-" * 72)
        print("%s SUMMARY: %d passed, %d failed" % (self.prefix, self.npass, self.nfail))
        for n in self.failed:
            print("  FAILED:", n)
        print("%s RESULT: %s" % (self.prefix, PASS if self.nfail == 0 else FAIL))
        return 0 if self.nfail == 0 else 1


class StubUI(R.StartupUI):
    def __init__(self, on_block=None, on_choose=None):
        self.on_block = on_block
        self.on_choose = on_choose
        self.blocked = []
        self.choices = []
        self.notices = []

    def notify(self, message):
        self.notices.append(str(message))

    def blocked_action(self, ctx):
        self.blocked.append(dict(ctx))
        if self.on_block is not None:
            try:
                r = self.on_block(ctx)
                if r:
                    return r
            except Exception:
                pass
        return "exit"

    def choose_backup(self, ctx):
        self.choices.append(dict(ctx))
        if self.on_choose is not None:
            try:
                return self.on_choose(ctx)
            except Exception:
                return None
        return None


def mkroot(base, name):
    root = Path(base) / (name + "_root")
    if root.parent.exists():
        shutil.rmtree(str(root.parent), ignore_errors=True)
    root.mkdir(parents=True)
    return root


def make_valid_db(path, rows=5, orphans_photo=0, orphans_species=0, journal_mode="WAL"):
    """合成一个结构合法的小图库（可用于 quick_check / foreign_key_check）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    for p in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm")):
        if p.exists():
            try:
                os.remove(str(p))
            except OSError:
                pass
    c = sqlite3.connect(str(path))
    c.execute("PRAGMA journal_mode=%s" % journal_mode)
    c.executescript(
        "CREATE TABLE photos(id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT UNIQUE,"
        " file_hash TEXT, size INTEGER, mtime REAL, width INTEGER, height INTEGER,"
        " batch_id INTEGER, raw_path TEXT, missing INTEGER DEFAULT 0);"
        "CREATE TABLE species(code TEXT PRIMARY KEY, cn TEXT);"
        "CREATE TABLE records(id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " photo_id INTEGER REFERENCES photos(id) ON DELETE CASCADE,"
        " species_code TEXT REFERENCES species(code));"
        "CREATE TABLE batches(id INTEGER PRIMARY KEY AUTOINCREMENT, mode TEXT);"
        "CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);")
    c.execute("INSERT INTO species VALUES('sp1','鸟1')")
    c.execute("INSERT INTO batches(mode) VALUES('copy')")
    c.execute("INSERT INTO settings VALUES('k','v')")
    for i in range(rows):
        c.execute(
            "INSERT INTO photos(path,file_hash,size,mtime,width,height,batch_id) "
            "VALUES(?,?,?,?,?,?,?)",
            ("D:/photos/IMG_%d.CR3" % i, "%064x" % (i + 1), 1000 + i,
             1700000000.0 + i, 6000, 4000, 1))
        c.execute("INSERT INTO records(photo_id,species_code) VALUES(?,?)",
                  (i + 1, "sp1"))
    c.commit()
    if orphans_photo or orphans_species:
        c.execute("PRAGMA foreign_keys=OFF")
        for k in range(orphans_photo):
            c.execute("INSERT INTO records(photo_id,species_code) VALUES(?,?)",
                      (990000 + k, "sp1"))
        for k in range(orphans_species):
            c.execute("INSERT INTO records(photo_id,species_code) VALUES(?,?)",
                      (1, "NOSUCH_%d" % k))
        c.commit()
    c.close()
    return path


def make_original_group(root, db_bytes=None):
    """在 <库> 根放原 D/W/S（字节）+ 记录其 file_record。"""
    root = Path(root)
    p = S.lib_paths(root)
    p["db"].write_bytes(db_bytes if db_bytes is not None
                        else (b"ORIGINAL-CORRUPT-DB::" + bytes(range(256)) * 4))
    p["wal"].write_bytes(b"ORIGINAL-WAL::" + b"W" * 512)
    p["shm"].write_bytes(b"ORIGINAL-SHM::" + b"S" * 256)
    return {part: S.file_record(p[part]) for part in ("db", "wal", "shm")}


def make_backup(root, name="catalog-20261216-010101.db", rows=5,
                orphans_photo=0, orphans_species=0):
    bp = Path(root) / "backups" / name
    bp.parent.mkdir(parents=True, exist_ok=True)
    make_valid_db(bp, rows=rows, orphans_photo=orphans_photo,
                  orphans_species=orphans_species)
    return bp, S.file_record(bp)


def make_baseline(root, rid, backup_path, backup_rec):
    rows = S.fk_rows(backup_path)
    S.write_baseline_file(root, rid, backup_path, backup_rec, rows)
    summ = S.fk_summary(rows)
    return {
        "total": summ["total"], "by_table_parent": summ["by_table_parent"],
        "list_sha256": summ["list_sha256"],
        "file": "recovery_reports/%s-baseline.json" % rid,
    }


def base_marker(root, rid, orig, brec, stage, fk_baseline=None, **kw):
    root = Path(root)
    arch = S.archive_paths(root, rid)
    M = {
        "recovery_id": rid,
        "started_at": R._now_iso(),
        "original": orig,
        "backup": dict(brec),
        "stage": stage,
        "results": {},
        "tmp_path": str(S.restoring_tmp_path(root, rid)),
        "tmp_identity": None,
        "archive_paths": {k: str(v) for k, v in arch.items()},
        "updated_at": R._now_iso(),
        "seq": 1,
        "fk_baseline": fk_baseline,
    }
    M.update(kw)
    return M


def place_archives(root, rid, parts=("db", "wal", "shm")):
    root = Path(root)
    p = S.lib_paths(root)
    a = S.archive_paths(root, rid)
    for part in parts:
        os.rename(str(p[part]), str(a[part]))


def restore_orig_name(root, rid, part):
    root = Path(root)
    p = S.lib_paths(root)
    a = S.archive_paths(root, rid)
    os.rename(str(a[part]), str(p[part]))


def copy_backup_to_d(root, backup_path):
    p = S.lib_paths(root)
    shutil.copyfile(str(backup_path), str(p["db"]))
    return p["db"]


def run_recover(root, ui=None, lock_wait=2.0):
    return R.recover_on_startup(root, ui=ui if ui is not None else StubUI(),
                                lock_wait=lock_wait)


def sha_of(path):
    return S.sha256_file(path)


def new_rid(tag="t"):
    return "%s-%s" % (tag, uuid.uuid4().hex[:12])
