# -*- coding: utf-8 -*-
"""A4 返修专项：ref 模式「照片登记 + Sidecar 回填待办」同事务原子性。

真实 SQLite 磁盘库 + 新 Library 实例验证：
a) ref 导入正常 → 照片行与待办同时持久化，随后回填并清待办；
b) 待办写入抛异常（注入异常 / 待办状态 unknown）→ 无照片行残留，导入记 failed；
c) 照片 INSERT 后、待办写入前 SimCrash(BaseException) → 事务回滚，新 Library
   重开：无孤立照片、无待办；
d) 待办已持久化后崩溃 → 新 Library 实例消费待办补回标注；
e) 重复回填不重复插记录、不覆盖已有编辑（ref 模式）。
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from app.db import Library  # noqa: E402
from app.core import importer, sidecar  # noqa: E402
from app import media  # noqa: E402


class SimCrash(BaseException):
    """模拟进程崩溃：不被 Exception 捕获/清理。"""


def new_lib(base: Path, name: str):
    root = (base / (name + "_lib")).resolve()
    lib = Library(root)
    lib.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en,sci) "
        "VALUES('sp1','TestBird','TestBird','Testus')")
    lib.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en,sci) "
        "VALUES('sp2','TestBird2','TestBird2','Testus2')")
    lib.conn.commit()
    return lib, root


def make_jpg(path: Path, seed: int = 0):
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (40 + seed % 5, 30),
                   (20 + seed * 7 % 200, 80, 140))
    im.save(str(path), "JPEG")
    return path.resolve()


def write_sidecar(folder: Path, photos: dict):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ".birdtrace.json").write_text(
        json.dumps({"format": "birdtrace-sidecar/1",
                    "app": "BirdTrace Test", "photos": photos},
                   ensure_ascii=False),
        encoding="utf-8")


def db_query(root: Path, sql: str, args=()):
    con = sqlite3.connect(str(Path(root) / "catalog.db"))
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


def pending_disk(root: Path):
    rows = db_query(root, "SELECT value FROM settings "
                          "WHERE key='sidecar_import_pending'")
    raw = rows[0]["value"] if rows else None
    if not raw:
        return []
    return json.loads(raw)


def norm_folder(p) -> str:
    return os.path.normcase(os.path.normpath(str(p)))


def records_of(root: Path, pid: int):
    return db_query(root, "SELECT species_code,confirmed_code,source "
                          "FROM records WHERE photo_id=?", (pid,))


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    base = Path(tempfile.mkdtemp(prefix="bt_ref_import_txn_")).resolve()
    c = Checker("REF_IMPORT_TXN")
    try:
        # ================= a) 正常 ref 导入：照片行与待办同时持久化 =================
        print("\n[a] ref 导入正常：照片行与待办同时持久化")
        lib, root = new_lib(base, "a")
        src_dir = base / "a_src"
        src = make_jpg(src_dir / "a.jpg", 1)
        fh = media.file_hash(src)
        write_sidecar(src_dir, {fh: {
            "file": "a.jpg", "rating": 4,
            "records": [{"code": "sp1", "rank": 1, "confidence": 0.9,
                         "source": "sidecar"}]}})
        captured = {}
        orig_apply = sidecar.apply_for_imports

        def spy_apply(lib_, *args, **kwargs):
            captured["rows"] = db_query(
                root, "SELECT id,path,file_hash FROM photos")
            captured["pending"] = pending_disk(root)
            return orig_apply(lib_, *args, **kwargs)
        sidecar.apply_for_imports = spy_apply
        try:
            stats = importer.import_files(lib, [src], mode="ref",
                                          auto_spot=False)
        finally:
            sidecar.apply_for_imports = orig_apply
        c.check("a: 回填前（独立连接可见）照片行与待办均已提交持久化",
                len(captured.get("rows") or []) == 1
                and len(captured.get("pending") or []) == 1
                and captured["pending"][0]["photo_id"] == captured["rows"][0]["id"]
                and captured["pending"][0]["file_hash"] == fh
                and norm_folder(captured["pending"][0]["source_folder"])
                == norm_folder(src_dir),
                f"captured={captured}")
        rows = db_query(root, "SELECT id,path FROM photos")
        pid = rows[0]["id"] if rows else None
        c.check("a: 导入成功、标注回填、待办清空",
                stats.get("added") == 1 and stats.get("failed") == 0
                and (stats.get("sidecar") or {}).get("restored") == 1
                and rows and rows[0]["path"] == str(src)
                and records_of(root, pid) and
                records_of(root, pid)[0]["species_code"] == "sp1"
                and db_query(root, "SELECT rating FROM photos WHERE id=?",
                             (pid,))[0]["rating"] == 4
                and pending_disk(root) == [],
                f"stats={stats} rows={rows} pend={pending_disk(root)}")
        lib.close()

        # ================= b1) 待办写入异常 → 无照片行残留，failed =================
        print("\n[b1] 待办写入异常：无照片行残留、导入记 failed")
        lib, root = new_lib(base, "b1")
        src_dir = base / "b1_src"
        src = make_jpg(src_dir / "b1.jpg", 2)
        fh = media.file_hash(src)
        write_sidecar(src_dir, {fh: {"file": "b1.jpg", "rating": 5}})

        def fail_add(*a, **k):
            raise RuntimeError("injected pending write failure")
        lib._sidecar_import_pending_add = fail_add
        stats = importer.import_files(lib, [src], mode="ref", auto_spot=False)
        fails = stats.get("failures") or []
        c.check("b1: 导入 failed（stage=db，reason 含注入异常），无照片/待办残留",
                stats.get("added") == 0 and stats.get("failed") == 1
                and len(fails) == 1 and fails[0].get("stage") == "db"
                and "injected pending write failure" in str(
                    fails[0].get("reason") or "")
                and not any(w.get("stage") == "sidecar_pending"
                            for w in stats.get("warnings") or [])
                and db_query(root, "SELECT COUNT(*) AS n FROM photos")[0]["n"] == 0
                and pending_disk(root) == [],
                f"stats={stats}")
        lib.close()

        # ================= b2) 待办状态 unknown → 无照片行残留，failed =================
        print("\n[b2] 待办状态 unknown：无照片行残留、导入记 failed")
        lib, root = new_lib(base, "b2")
        src_dir = base / "b2_src"
        src = make_jpg(src_dir / "b2.jpg", 3)
        fh = media.file_hash(src)
        write_sidecar(src_dir, {fh: {"file": "b2.jpg", "rating": 5}})
        lib.set_setting("sidecar_import_pending", "{CORRUPT-PENDING")
        stats = importer.import_files(lib, [src], mode="ref", auto_spot=False)
        fails = stats.get("failures") or []
        c.check("b2: pending unknown 使导入 failed，照片不落库且原值保留",
                stats.get("added") == 0 and stats.get("failed") == 1
                and len(fails) == 1 and fails[0].get("stage") == "db"
                and "pending" in str(fails[0].get("reason") or "").lower()
                and db_query(root, "SELECT COUNT(*) AS n FROM photos")[0]["n"] == 0
                and lib.get_setting("sidecar_import_pending", "")
                == "{CORRUPT-PENDING",
                f"stats={stats} raw={lib.get_setting('sidecar_import_pending','')!r}")
        lib.close()

        # ================= c) INSERT 后待办前崩溃 → 回滚，新 Library 无孤立行 =================
        print("\n[c] 照片 INSERT 后、待办写入前 SimCrash → 回滚无孤立照片/待办")
        lib, root = new_lib(base, "c")
        src_dir = base / "c_src"
        src = make_jpg(src_dir / "c.jpg", 4)
        fh = media.file_hash(src)
        write_sidecar(src_dir, {fh: {"file": "c.jpg", "rating": 3,
                                     "records": [
                                         {"code": "sp1", "rank": 1,
                                          "confidence": 0.9,
                                          "source": "sidecar"}]}})
        seen = {"photos_in_tx": None}

        def crash_pending_add(*a, **k):
            seen["photos_in_tx"] = lib.conn.execute(
                "SELECT COUNT(*) FROM photos").fetchone()[0]
            raise SimCrash("crash after photo INSERT before pending write")
        lib._sidecar_import_pending_add = crash_pending_add
        crashed = False
        try:
            importer.import_files(lib, [src], mode="ref", auto_spot=False)
        except SimCrash:
            crashed = True
        c.check("c: 崩溃点位于 INSERT 后（同事务内可见 1 行）",
                crashed and seen["photos_in_tx"] == 1, str(seen))
        lib.close()
        lib2 = Library(root)
        c.check("c: 新 Library 重开：无孤立照片、无记录、无待办",
                lib2.photo_count() == 0
                and db_query(root, "SELECT COUNT(*) AS n FROM photos")[0]["n"] == 0
                and db_query(root, "SELECT COUNT(*) AS n FROM records")[0]["n"] == 0
                and pending_disk(root) == []
                and src.is_file(),
                f"count={lib2.photo_count()} pend={pending_disk(root)}")
        lib2.close()

        # ================= d) 待办已持久化后崩溃 → 新 Library 消费补回标注 =================
        print("\n[d] 待办已持久化后崩溃 → 新 Library 实例消费补回标注")
        lib, root = new_lib(base, "d")
        src_dir = base / "d_src"
        src = make_jpg(src_dir / "d.jpg", 5)
        fh = media.file_hash(src)
        write_sidecar(src_dir, {fh: {
            "file": "d.jpg", "rating": 4,
            "records": [{"code": "sp1", "rank": 1, "confidence": 0.9,
                         "source": "sidecar"}]}})

        def crash_apply(*a, **k):
            raise SimCrash("crash after ref import commit before backfill")
        orig_apply = sidecar.apply_for_imports
        sidecar.apply_for_imports = crash_apply
        crashed = False
        try:
            importer.import_files(lib, [src], mode="ref", auto_spot=False)
        except SimCrash:
            crashed = True
        finally:
            sidecar.apply_for_imports = orig_apply
        c.check("d: 崩溃时照片行与待办均已持久化、尚未回填",
                crashed
                and db_query(root, "SELECT COUNT(*) AS n FROM photos")[0]["n"] == 1
                and len(pending_disk(root)) == 1
                and db_query(root, "SELECT COUNT(*) AS n FROM records")[0]["n"] == 0,
                f"pend={pending_disk(root)}")
        lib.close()
        lib2 = Library(root)
        res2 = sidecar.apply_for_imports(lib2)
        pid2 = db_query(root, "SELECT id FROM photos")[0]["id"]
        recs2 = records_of(root, pid2)
        c.check("d: 新 Library 消费待办补回标注并清待办",
                res2.get("restored") == 1 and len(recs2) == 1
                and recs2[0]["species_code"] == "sp1"
                and db_query(root, "SELECT rating FROM photos WHERE id=?",
                             (pid2,))[0]["rating"] == 4
                and pending_disk(root) == [],
                f"res={res2} recs={recs2} pend={pending_disk(root)}")
        lib2.close()

        # ================= e) 重复回填不重复插记录 / 不覆盖已有编辑 =================
        print("\n[e] ref 模式重复回填幂等、不覆盖已有编辑")
        lib, root = new_lib(base, "e")
        src_dir = base / "e_src"
        src1 = make_jpg(src_dir / "e1.jpg", 6)
        src2 = make_jpg(src_dir / "e2.jpg", 7)
        fh1, fh2 = media.file_hash(src1), media.file_hash(src2)
        write_sidecar(src_dir, {
            fh1: {"file": "e1.jpg", "rating": 2,
                  "records": [{"code": "sp1", "rank": 1, "confidence": 0.9,
                               "source": "sidecar"}]},
            fh2: {"file": "e2.jpg", "rating": 2,
                  "records": [{"code": "sp1", "rank": 1, "confidence": 0.9,
                               "source": "sidecar"}]},
        })
        orig_apply = sidecar.apply_for_imports

        def spy_user_edit(lib_, *args, **kwargs):
            # 在 Sidecar 回填前写入用户已有编辑：手动确认 sp2 + rating=3
            r = lib_.conn.execute(
                "SELECT id FROM photos WHERE file_hash=?", (fh1,)).fetchone()
            if r:
                pid1_ = r["id"]
                lib_.conn.execute(
                    "UPDATE photos SET rating=3 WHERE id=?", (pid1_,))
                lib_.conn.execute(
                    "INSERT INTO records(photo_id,species_code,rank,confidence,"
                    "source,confirmed_code,reviewed) "
                    "VALUES(?, 'sp2', 1, 0.99, 'manual', 'sp2', 1)",
                    (pid1_,))
                lib_.conn.commit()
            return orig_apply(lib_, *args, **kwargs)
        sidecar.apply_for_imports = spy_user_edit
        try:
            stats = importer.import_files(lib, [src1, src2], mode="ref",
                                          auto_spot=False)
        finally:
            sidecar.apply_for_imports = orig_apply
        rows = db_query(root, "SELECT id,file_hash FROM photos")
        by_fh = {r["file_hash"]: r["id"] for r in rows}
        pid1, pid2 = by_fh.get(fh1), by_fh.get(fh2)
        recs1 = records_of(root, pid1) if pid1 else []
        recs2 = records_of(root, pid2) if pid2 else []
        c.check("e: 首次 ref 回填尊重已有编辑（人工记录/评分不被覆盖）",
                stats.get("added") == 2 and stats.get("failed") == 0
                and len(recs1) == 1 and recs1[0]["species_code"] == "sp2"
                and recs1[0]["confirmed_code"] == "sp2"
                and recs1[0]["source"] == "manual"
                and db_query(root, "SELECT rating FROM photos WHERE id=?",
                             (pid1,))[0]["rating"] == 3
                and len(recs2) == 1 and recs2[0]["species_code"] == "sp1"
                and db_query(root, "SELECT rating FROM photos WHERE id=?",
                             (pid2,))[0]["rating"] == 2
                and pending_disk(root) == [],
                f"stats={stats} recs1={recs1} recs2={recs2}")
        # 模拟崩溃在移除待办前：重新写入相同待办并重复回填
        lib._sidecar_import_pending_add([
            {"photo_id": pid1, "file_hash": fh1, "source_folder": str(src_dir)},
            {"photo_id": pid2, "file_hash": fh2, "source_folder": str(src_dir)},
        ], commit=True)
        res3 = sidecar.apply_for_imports(lib)
        recs1b = records_of(root, pid1)
        recs2b = records_of(root, pid2)
        c.check("e: 重复回填幂等（不重复插记录、不覆盖人工编辑），待办清空",
                res3.get("failed") == []
                and len(recs1b) == 1 and recs1b[0]["species_code"] == "sp2"
                and recs1b[0]["confirmed_code"] == "sp2"
                and db_query(root, "SELECT rating FROM photos WHERE id=?",
                             (pid1,))[0]["rating"] == 3
                and len(recs2b) == 1 and recs2b[0]["species_code"] == "sp1"
                and db_query(root, "SELECT rating FROM photos WHERE id=?",
                             (pid2,))[0]["rating"] == 2
                and pending_disk(root) == [],
                f"res={res3} recs1={recs1b} recs2={recs2b} "
                f"pend={pending_disk(root)}")
        lib.close()
    finally:
        shutil.rmtree(base, ignore_errors=True)
    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
