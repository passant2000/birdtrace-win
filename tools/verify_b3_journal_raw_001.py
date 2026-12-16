# -*- coding: utf-8 -*-
"""B3-A RAW-001 集成验证：成对 RAW/JPG 原地重命名同步 photos.raw_path。

覆盖：
- 真实 import_files(ref) 导入 JPG+DNG 成对文件（_merge_pairs 挂 raw_path/raw_hash）；
- plan_ops 生成照片行 op + photo_id=null/main_photo_id 成对 RAW op；
- execute_plan(rename) 两文件改名 + apply_rename_to_db 同事务同步 path/raw_path
  （raw_hash 不变、旧文件不残留）；
- 崩溃注入（JPG 已改名、RAW 未改名）与（两文件已改名、DB 未更新）后
  reconcile 收敛（恢复端 update_path + update_raw_path 旧值条件）；
- 不删除/不覆盖历史无关 raw_path。
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker, mkroot  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from app.db import Library  # noqa: E402
from app.core import exporter, importer, ops_journal as J  # noqa: E402
from app.core import db_reconcile  # noqa: E402
from app import media  # noqa: E402


class SimCrash(BaseException):
    pass


def make_jpg(path: Path, seed: int = 0):
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (48, 32), (40 + seed * 9 % 160, 100, 130))
    im.save(str(path), "JPEG")


def paired_lib(base, name, seed=100):
    """真实 import_files(ref) 导入 JPG+DNG 成对文件并建记录可导出范围。"""
    root = mkroot(os.path.join(base, name), "raw001")
    lib = Library(root)
    lib.conn.execute(
        "INSERT INTO species(code,cn,en,sci) VALUES('sp1','TestBird','TestBird','Testus')")
    lib.conn.commit()
    folder = root.parent / (name + "_files")
    jpg = folder / "DSC001.jpg"
    dng = folder / "DSC001.dng"
    make_jpg(jpg, seed)
    make_jpg(dng, seed + 1)
    # 用真实 JPEG 字节占位 .dng（导入链按图像内容解码；成对逻辑只按扩展名）
    st = importer.import_files(lib, [jpg, dng], mode="ref")
    rows = lib.conn.execute(
        "SELECT id,path,raw_path,raw_hash FROM photos").fetchall()
    pid = rows[0]["id"]
    lib.conn.execute(
        "INSERT OR REPLACE INTO exif(photo_id,dt_original) VALUES(?,?)",
        (pid, "2026-05-01 08:00:00"))
    lib.add_records(pid, [{"species_code": "sp1", "confidence": 0.9}])
    lib.conn.commit()
    return lib, folder, jpg, dng, pid, dict(rows[0]), st


def db_row(root, pid):
    con = sqlite3.connect(str(Path(root) / "catalog.db"))
    con.row_factory = sqlite3.Row
    try:
        r = con.execute(
            "SELECT id,path,file_hash,raw_path,raw_hash FROM photos WHERE id=?",
            (pid,)).fetchone()
        return dict(r) if r else None
    finally:
        con.close()


def journal_files(root):
    d = Path(root) / "ops_journal"
    return sorted(p.name for p in d.glob("*.json")) if d.is_dir() else []


def read_journal(root, name):
    return json.loads((Path(root) / "ops_journal" / name).read_text(
        encoding="utf-8"))


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_b3_journal_raw_001")
    base = str(Path(base).resolve())
    os.makedirs(base, exist_ok=True)
    c = Checker("B3_JOURNAL_RAW_001")

    # ================= R1: 成对 JPG+RAW 重命名 writer 全流程 ================
    lib, folder, jpg, dng, pid, row0, st = paired_lib(base, "r1_apply")
    root = lib.root
    c.check("R1 import pair: _merge_pairs linked raw_path/raw_hash; one photos row",
            st["pairs"] == 1 and row0["raw_path"] == str(dng.resolve())
            and row0["raw_hash"] == media.file_hash(dng)
            and len(list(lib.conn.execute("SELECT id FROM photos"))) == 1)
    old_raw_hash = row0["raw_hash"]
    rows = exporter.select_range(lib)
    plan = exporter.plan_ops(rows, None, naming="date_name")
    main_ops = [o for o in plan["ops"] if o.get("photo_id") == pid]
    pair_ops = [o for o in plan["ops"] if o.get("photo_id") is None]
    c.check("R1 plan_ops: main photo op + paired RAW op(photo_id=null, main_photo_id=pid)",
            len(plan["ops"]) == 2 and len(main_ops) == 1 and len(pair_ops) == 1
            and pair_ops[0].get("main_photo_id") == pid
            and pair_ops[0].get("pair") is True)
    res = exporter.execute_plan(plan["ops"], action="rename")
    jf = journal_files(root)
    jd = read_journal(root, jf[0]) if jf else {}
    new_jpg = Path(main_ops[0]["dst"])
    new_raw = Path(pair_ops[0]["dst"])
    ent_by_pid = {e.get("photo_id"): e for e in jd.get("entries", [])}
    pair_entry = next((e for e in jd.get("entries", [])
                       if e.get("photo_id") is None), {})
    c.check("R1 execute rename: journal rename_batch has photo entry + paired entry(main_photo_id)",
            len(res["done"]) == 2 and res["failed"] == [] and len(jf) == 1
            and jd.get("state") == "files_done"
            and pid in ent_by_pid
            and pair_entry.get("main_photo_id") == pid
            and "expected_hash" in pair_entry
            and "db_file_hash" not in pair_entry)
    c.check("R1 files renamed, DB still old before apply",
            new_jpg.exists() and new_raw.exists()
            and not jpg.exists() and not dng.exists()
            and db_row(root, pid)["path"] == str(jpg.resolve())
            and db_row(root, pid)["raw_path"] == str(dng.resolve()))
    n = exporter.apply_rename_to_db(lib, res["done"])
    r = db_row(root, pid)
    c.check("R1 apply: path+raw_path synced to new names, raw_hash unchanged, journal removed",
            n == 1 and r["path"] == str(new_jpg) and r["raw_path"] == str(new_raw)
            and r["raw_hash"] == old_raw_hash == media.file_hash(new_raw)
            and r["file_hash"] == media.file_hash(new_jpg)
            and journal_files(root) == [])
    lib.close()

    # ================= R2: 历史无关 raw_path 不被覆盖/删除 =================
    lib, folder, jpg, dng, pid, row0, st = paired_lib(base, "r2_historical_raw")
    root = lib.root
    hist = "D:/history/other_raw.arw"
    lib.conn.execute("UPDATE photos SET raw_path=? WHERE id=?", (hist, pid))
    lib.conn.commit()
    rows = exporter.select_range(lib)
    plan = exporter.plan_ops(rows, None, naming="date_name")
    res = exporter.execute_plan(plan["ops"], action="rename")
    n = exporter.apply_rename_to_db(lib, res["done"])
    r = db_row(root, pid)
    c.check("R2 unrelated historical raw_path preserved (not overwritten/deleted)",
            n == 1 and r["raw_path"] == hist
            and journal_files(root) == []
            and Path(r["path"]).exists())
    lib.close()

    # ================= R3: JPG 已改名、RAW 未改名时崩溃 → reconcile =========
    lib, folder, jpg, dng, pid, row0, st = paired_lib(base, "r3_crash_between_renames", 200)
    root = lib.root
    old_raw_hash = row0["raw_hash"]
    rows = exporter.select_range(lib)
    plan = exporter.plan_ops(rows, None, naming="date_name")
    main_ops = [o for o in plan["ops"] if o.get("photo_id") == pid]
    pair_ops = [o for o in plan["ops"] if o.get("photo_id") is None]
    new_jpg = Path(main_ops[0]["dst"])
    new_raw = Path(pair_ops[0]["dst"])
    orig_rfv = J.rename_file_verified
    calls = {"n": 0}

    def crash_second(*a, **k):
        calls["n"] += 1
        if calls["n"] == 2:
            raise SimCrash("crash before paired RAW rename")
        return orig_rfv(*a, **k)

    J.rename_file_verified = crash_second
    try:
        try:
            exporter.execute_plan(plan["ops"], action="rename")
            crashed = False
        except SimCrash:
            crashed = True
    finally:
        J.rename_file_verified = orig_rfv
    jf = journal_files(root)
    jd = read_journal(root, jf[0]) if jf else {}
    c.check("R3 crash between JPG and RAW rename: JPG new, RAW old, journal dst_renamed/verified, DB old",
            crashed and len(jf) == 1
            and new_jpg.exists() and not jpg.exists()
            and dng.exists() and not new_raw.exists()
            and all(e.get("state") in ("dst_renamed", "verified")
                    for e in jd.get("entries", []))
            and db_row(root, pid)["path"] == str(jpg.resolve())
            and db_row(root, pid)["raw_path"] == str(dng.resolve()))
    lib.close()
    rinfo = db_reconcile.reconcile_ops_journal(root)
    r = db_row(root, pid)
    c.check("R3 recovery: RAW renamed, path+raw_path updated by recovery update_path/update_raw_path",
            rinfo.get("converged") is True
            and new_jpg.exists() and new_raw.exists()
            and not jpg.exists() and not dng.exists()
            and r["path"] == str(new_jpg) and r["raw_path"] == str(new_raw)
            and r["raw_hash"] == old_raw_hash
            and journal_files(root) == [])

    # ================= R4: 两文件均已改名、DB 未更新 → reconcile ============
    lib, folder, jpg, dng, pid, row0, st = paired_lib(base, "r4_crash_before_db", 300)
    root = lib.root
    old_raw_hash = row0["raw_hash"]
    rows = exporter.select_range(lib)
    plan = exporter.plan_ops(rows, None, naming="date_name")
    main_ops = [o for o in plan["ops"] if o.get("photo_id") == pid]
    pair_ops = [o for o in plan["ops"] if o.get("photo_id") is None]
    new_jpg = Path(main_ops[0]["dst"])
    new_raw = Path(pair_ops[0]["dst"])
    res = exporter.execute_plan(plan["ops"], action="rename")
    c.check("R4 both files renamed via journal, DB still old, journal files_done",
            len(res["done"]) == 2 and new_jpg.exists() and new_raw.exists()
            and not jpg.exists() and not dng.exists()
            and db_row(root, pid)["path"] == str(jpg.resolve())
            and db_row(root, pid)["raw_path"] == str(dng.resolve())
            and len(journal_files(root)) == 1)
    lib.close()
    rinfo = db_reconcile.reconcile_ops_journal(root)
    r = db_row(root, pid)
    c.check("R4 recovery: both paths synced by recovery; raw_hash unchanged; journal removed",
            rinfo.get("converged") is True
            and r["path"] == str(new_jpg) and r["raw_path"] == str(new_raw)
            and r["raw_hash"] == old_raw_hash
            and journal_files(root) == [])

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
