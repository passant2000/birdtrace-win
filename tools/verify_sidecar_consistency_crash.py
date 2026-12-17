# -*- coding: utf-8 -*-
"""Sidecar 持久化一致性集中整改（A1/A2/A3/A4）崩溃注入与规模验证。

全部在临时目录运行真实 Library / 真实 catalog.db / 真实 .birdtrace.json /
真实 ops_journal，不触碰任何真实照片库。

覆盖：
- A1：_mark_dirty_tx 抛异常 → 重命名 DB 事务整体回滚、detailed ok=False 且
       failed 含该条（needs_recovery）、journal 保留待恢复（随后可恢复）。
- A2：同目录 rename_batch 崩溃于 DB 应用前 → reconcile 生成移交点 →
       Library 消费后 flush，目录 sidecar 的 file 字段为新名；重复 reconcile 幂等。
- A3：跨目录 relink 崩溃 → reconcile → 新目录 sidecar 有照片条目、旧目录符合
       export_folder 语义；重复恢复幂等；reconcile 后/消费前再崩溃 → 重启完成。
- A4：journal 结清后回填前崩溃 → 重启补回标注；(b) 大批量回填中途崩溃 →
       重启续做且不重复；(c) 幂等/人工编辑保护/强校验失败保留待办；
       (d) add_photo 提交后待办未持久化崩溃 → 恢复端据 journal 补登记；
       (e) >=2000 条规模与批量移除性能。
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker, StubUI, S, R  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from app.db import Library  # noqa: E402
from app.core import exporter, importer, sidecar, sidecar_state  # noqa: E402
from app.core import db_reconcile, ops_journal as J  # noqa: E402
from app import media  # noqa: E402


class SimCrash(BaseException):
    """模拟进程崩溃：不被业务 except Exception 清理。"""


def new_lib(base: Path, name: str):
    root = Path(base) / (name + "_lib")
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
    return path


def write_sidecar(folder: Path, photos: dict, fmt="birdtrace-sidecar/1"):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / ".birdtrace.json"
    p.write_text(json.dumps({"format": fmt, "app": "BirdTrace Test",
                             "photos": photos}, ensure_ascii=False),
                 encoding="utf-8")
    return p


def read_sidecar(folder: Path):
    st = sidecar.read_sidecar_detailed(folder)
    assert st["status"] == "ok", st
    return json.loads((folder / ".birdtrace.json").read_text(encoding="utf-8"))


def journal_files(root: Path):
    d = Path(root) / "ops_journal"
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.glob("*.json"))


def query(root: Path, sql: str, args=()):
    con = sqlite3.connect(str(Path(root) / "catalog.db"))
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


def pending_raw(root: Path):
    rows = query(root, "SELECT value FROM settings "
                       "WHERE key='sidecar_import_pending'")
    return rows[0]["value"] if rows else None


def pending_items(root: Path):
    raw = pending_raw(root)
    if not raw:
        return []
    return json.loads(raw)


def dirty_dirs(lib):
    return list(lib._sidecar_dirty_load())


def norm_folder(p) -> str:
    return os.path.normcase(os.path.normpath(str(p)))


def startup(root: Path):
    ui = StubUI()
    gate = R.startup_gate(
        root, ui=ui, library_factory=lambda r: Library(Path(r)))
    return gate, ui


def close_gate(gate):
    if gate is not None and getattr(gate, "library", None) is not None:
        try:
            gate.library.close()
        except Exception:
            pass


# ============================================================ A1
def test_a1(base: Path, c: Checker):
    print("\n[A1] dirty 登记失败 → 回滚、failed、journal 保留")
    lib, root = new_lib(base, "a1")
    folder = base / "a1_photos"
    old = make_jpg(folder / "old.jpg", 1).resolve()
    pid = lib.add_photo(str(old), media.file_hash(old), old.stat().st_size,
                        old.stat().st_mtime, 40, 30, 0)
    lib.conn.commit()
    dst = old.with_name("new.jpg")
    ops = [{"src": str(old), "dst": str(dst), "pair": False, "photo_id": pid}]
    res = exporter.execute_plan(ops, action="rename", lib=lib)
    c.check("A1 setup: 文件已通过 journal 改名为 dst，DB 仍为旧路径",
            len(res["done"]) == 1 and not res["failed"]
            and dst.is_file() and not old.is_file()
            and len(journal_files(root)) == 1
            and query(root, "SELECT path FROM photos WHERE id=?",
                      (pid,))[0]["path"] == str(old),
            str(res))
    orig_mark = lib._mark_dirty_tx

    def boom(*a, **k):
        raise RuntimeError("injected dirty mark failure")
    lib._mark_dirty_tx = boom
    try:
        det = exporter.apply_rename_to_db_detailed(lib, res["done"])
    finally:
        lib._mark_dirty_tx = orig_mark
    f0 = (det.get("failed") or [{}])[0]
    c.check("A1: detailed ok=False, db_updated=0，failed 含该条 stage=db/needs_recovery=True/注明 sidecar dirty",
            det.get("ok") is False and det.get("db_updated") == 0
            and len(det.get("failed") or []) == 1
            and f0.get("photo_id") == pid and f0.get("stage") == "db"
            and f0.get("needs_recovery") is True
            and "sidecar dirty" in str(f0.get("error") or ""),
            str(det.get("failed")))
    c.check("A1: DB path 回滚仍为旧路径，journal 保留且 entry 未 done",
            query(root, "SELECT path FROM photos WHERE id=?",
                  (pid,))[0]["path"] == str(old)
            and len(journal_files(root)) == 1)
    jf = journal_files(root)[0]
    jd = json.loads((root / "ops_journal" / jf).read_text(encoding="utf-8"))
    c.check("A1: journal entry state 仍为 dst_renamed（待恢复）",
            jd["entries"][0]["state"] == "dst_renamed",
            jd["entries"][0]["state"])
    # 恢复可用：再次 reconcile 应据 journal 更新 DB path 并结清
    lib.close()
    rinfo = db_reconcile.reconcile_ops_journal(root)
    c.check("A1: journal 保留后可恢复（reconcile 更新 DB path 并清日志）",
            rinfo.get("converged") is True
            and query(root, "SELECT path FROM photos WHERE id=?",
                      (pid,))[0]["path"] == str(dst)
            and journal_files(root) == [],
            str(rinfo))


# ============================================================ A2
def test_a2(base: Path, c: Checker):
    print("\n[A2] 同目录 rename_batch 恢复：移交点 → flush 后 sidecar file=新名")
    lib, root = new_lib(base, "a2")
    folder = base / "a2_photos"
    old = make_jpg(folder / "old.jpg", 2).resolve()
    fh = media.file_hash(old)
    pid = lib.add_photo(str(old), fh, old.stat().st_size,
                        old.stat().st_mtime, 40, 30, 0)
    lib.conn.execute("UPDATE photos SET rating=3 WHERE id=?", (pid,))
    lib.conn.commit()
    write_sidecar(folder, {fh: {"file": "old.jpg", "rating": 3,
                                "unknown_keep": "yes"}})
    dst = old.with_name("renamed.jpg")
    res = exporter.execute_plan(
        [{"src": str(old), "dst": str(dst), "pair": False, "photo_id": pid}],
        action="rename", lib=lib)
    c.check("A2 setup: journal 存在（DB 应用前崩溃）",
            len(res["done"]) == 1 and len(journal_files(root)) == 1
            and query(root, "SELECT path FROM photos WHERE id=?",
                      (pid,))[0]["path"] == str(old),
            str(res))
    lib.close()   # 模拟崩溃：不调用 apply_rename_to_db_detailed
    r1 = db_reconcile.reconcile_ops_journal(root)
    hp = db_reconcile.sidecar_handoff_path(root)
    h = db_reconcile._read_sidecar_handoff(root)
    c.check("A2: reconcile 恢复 DB path、清 journal，并在结清前写入移交点 dirs=目录",
            r1.get("converged") is True and r1.get("ok") is True
            and journal_files(root) == []
            and query(root, "SELECT path FROM photos WHERE id=?",
                      (pid,))[0]["path"] == str(dst)
            and hp.is_file() and h.get("ok") is True
            and any(norm_folder(d) == norm_folder(folder)
                    for d in h.get("dirs") or []),
            f"r1={r1} h={h}")
    # 此时 sidecar 仍是旧名（尚未 flush）
    c.check("A2: 尚未登记/导出前 sidecar file 仍为旧名",
            read_sidecar(folder)["photos"][fh]["file"] == "old.jpg")
    r2 = db_reconcile.reconcile_ops_journal(root)
    c.check("A2: 重复 reconcile 幂等（processed=0, converged=True）",
            r2.get("converged") is True and r2.get("processed", 0) == 0,
            str(r2))
    lib2 = Library(root)
    notices = []
    hres = db_reconcile.consume_sidecar_handoff(lib2, notices=notices)
    c.check("A2: 主库消费移交点登记 dirty 并清除移交点",
            hres.get("ok") is True and hres.get("dirs") == 1
            and not hp.exists()
            and any(norm_folder(d) == norm_folder(folder)
                    for d in dirty_dirs(lib2)),
            f"hres={hres} dirty={dirty_dirs(lib2)} notices={notices}")
    rep = lib2.flush_sidecars_detailed()
    doc = read_sidecar(folder)
    c.check("A2: flush 后目录 sidecar file 字段为新名，未知字段/评分保留",
            rep.get("errors") == [] and rep.get("remaining") == []
            and any(norm_folder(d) == norm_folder(folder)
                    for d in rep.get("flushed") or [])
            and doc["photos"][fh]["file"] == "renamed.jpg"
            and doc["photos"][fh].get("unknown_keep") == "yes"
            and doc["photos"][fh].get("rating") == 3,
            f"rep={rep} entry={doc['photos'].get(fh)}")
    # 重复消费/flush 幂等
    hres2 = db_reconcile.consume_sidecar_handoff(lib2, notices=notices)
    rep2 = lib2.flush_sidecars_detailed()
    r3 = db_reconcile.reconcile_ops_journal(root)
    c.check("A2: 重复消费/flush/reconcile 幂等（无新 dirty/无错误）",
            hres2.get("present") is False and rep2.get("flushed") == []
            and rep2.get("remaining") == [] and r3.get("processed", 0) == 0
            and read_sidecar(folder)["photos"][fh]["file"] == "renamed.jpg",
            f"hres2={hres2} rep2={rep2} r3={r3}")
    lib2.close()


# ============================================================ A3
def _relink_setup(base: Path, name: str):
    lib, root = new_lib(base, name)
    old_dir = base / (name + "_old")
    new_dir = base / (name + "_new")
    old_dir.mkdir(parents=True, exist_ok=True)
    new_dir.mkdir(parents=True, exist_ok=True)
    oldp = old_dir / "old.jpg"
    newp = make_jpg(new_dir / "relinked.jpg", 31).resolve()
    fh_db = media.file_hash(newp)
    h_sha = S.sha256_file(newp)
    pid = lib.add_photo(str(oldp.resolve()), fh_db, newp.stat().st_size,
                        newp.stat().st_mtime, 40, 30, 0)
    lib.conn.commit()
    lib.close()
    (root / "ops_journal").mkdir(parents=True, exist_ok=True)
    op = {"op_id": "rl-" + name, "kind": "relink", "state": "verified",
          "entries": [{"idx": 0, "state": "verified", "photo_id": pid,
                       "old_path": str(oldp.resolve()),
                       "new_path": str(newp), "expected_hash": h_sha,
                       "db_file_hash": fh_db}]}
    jf = root / "ops_journal" / ("rl-" + name + ".json")
    jf.write_text(json.dumps(op, ensure_ascii=False), encoding="utf-8")
    return root, pid, old_dir, new_dir, oldp.resolve(), newp, fh_db


def test_a3(base: Path, c: Checker):
    print("\n[A3] 跨目录 relink 恢复：新旧目录移交点 + sidecar 语义 + 再崩溃重启")
    root, pid, old_dir, new_dir, oldp, newp, fh = _relink_setup(base, "a3a")
    old_entry = {"file": "old.jpg", "rating": 2}
    write_sidecar(old_dir, {fh: old_entry})
    r1 = db_reconcile.reconcile_ops_journal(root)
    hp = db_reconcile.sidecar_handoff_path(root)
    h = db_reconcile._read_sidecar_handoff(root)
    dirs_norm = {norm_folder(d) for d in (h.get("dirs") or [])}
    c.check("A3a: relink reconcile 更新 DB path 并登记新旧目录移交点",
            r1.get("converged") is True
            and query(root, "SELECT path FROM photos WHERE id=?",
                      (pid,))[0]["path"] == str(newp)
            and journal_files(root) == []
            and hp.is_file()
            and norm_folder(old_dir) in dirs_norm
            and norm_folder(new_dir) in dirs_norm,
            f"r1={r1} dirs={h.get('dirs')}")
    lib = Library(root)
    notices = []
    hres = db_reconcile.consume_sidecar_handoff(lib, notices=notices)
    rep = lib.flush_sidecars_detailed()
    new_doc = read_sidecar(new_dir)
    old_doc = read_sidecar(old_dir)
    c.check("A3a: flush 后新目录 sidecar 有该照片条目（file=新名）",
            hres.get("ok") is True and hres.get("dirs") == 2
            and rep.get("errors") == [] and rep.get("remaining") == []
            and fh in new_doc["photos"]
            and new_doc["photos"][fh].get("file") == "relinked.jpg",
            f"hres={hres} rep={rep} new={new_doc['photos'].get(fh)}")
    c.check("A3a: 旧目录状态符合既有 export_folder 语义（原有条目保留未被删除）",
            fh in old_doc["photos"]
            and old_doc["photos"][fh] == old_entry,
            f"old={old_doc['photos'].get(fh)} expected={old_entry}")
    c.check("A3a: dirty 已清空",
            dirty_dirs(lib) == [], str(dirty_dirs(lib)))
    r2 = db_reconcile.reconcile_ops_journal(root)
    hres2 = db_reconcile.consume_sidecar_handoff(lib, notices=notices)
    rep2 = lib.flush_sidecars_detailed()
    c.check("A3a: 重复恢复/消费/flush 幂等",
            r2.get("converged") is True and r2.get("processed", 0) == 0
            and hres2.get("present") is False and rep2.get("flushed") == []
            and rep2.get("remaining") == []
            and read_sidecar(new_dir)["photos"][fh]["file"] == "relinked.jpg")
    lib.close()

    # A3b: reconcile 后、主库移交点消费前再次崩溃 → 重启完成
    root2, pid2, old_dir2, new_dir2, oldp2, newp2, fh2 = _relink_setup(
        base, "a3b")
    P = S.lib_paths(root2)
    P["forced"].write_bytes(b"forced-a3b")
    r3 = db_reconcile.reconcile_ops_journal(root2)
    c.check("A3b: 第一次恢复已完成 DB/journal 并留下移交点（模拟消费前崩溃）",
            r3.get("converged") is True
            and query(root2, "SELECT path FROM photos WHERE id=?",
                      (pid2,))[0]["path"] == str(newp2)
            and journal_files(root2) == []
            and db_reconcile.sidecar_handoff_path(root2).is_file()
            and not (new_dir2 / ".birdtrace.json").exists(),
            str(r3))
    gate, ui = startup(root2)
    try:
        c.check("A3b: 重启 startup_gate 消费移交点、登记 dirty 并 flush 完成",
                gate.status == "ready"
                and not db_reconcile.sidecar_handoff_path(root2).exists()
                and not P["forced"].exists()
                and fh2 in read_sidecar(new_dir2)["photos"]
                and read_sidecar(new_dir2)["photos"][fh2]["file"] == "relinked.jpg"
                and dirty_dirs(gate.library) == [],
                f"{gate.status}/{gate.reason} notices={getattr(ui, 'notices', [])}")
    finally:
        close_gate(gate)
    # 再启动一次仍幂等
    gate2, ui2 = startup(root2)
    try:
        c.check("A3b: 再次启动幂等 ready、sidecar 保持",
                gate2.status == "ready"
                and read_sidecar(new_dir2)["photos"][fh2]["file"] == "relinked.jpg"
                and not db_reconcile.sidecar_handoff_path(root2).exists(),
                f"{gate2.status}/{gate2.reason}")
    finally:
        close_gate(gate2)


# ============================================================ A4
def test_a4a(base: Path, c: Checker):
    print("\n[A4-a] journal 结清后、回填前崩溃 → 重启补回标注")
    lib, root = new_lib(base, "a4a")
    src_dir = base / "a4a_src"
    src = make_jpg(src_dir / "a.jpg", 41).resolve()
    fh = media.file_hash(src)
    write_sidecar(src_dir, {fh: {
        "file": "a.jpg", "rating": 4,
        "records": [{"code": "sp1", "rank": 1, "confidence": 0.9,
                     "source": "sidecar"}]}})
    dest = base / "a4a_dest"
    orig_apply = sidecar.apply_for_imports

    def crash_apply(*a, **k):
        raise SimCrash("crash after journals settled before backfill")
    sidecar.apply_for_imports = crash_apply
    crashed = False
    try:
        try:
            importer.import_files(lib, [src], mode="copy", dest_root=dest,
                                  auto_spot=False)
        except SimCrash:
            crashed = True
    finally:
        sidecar.apply_for_imports = orig_apply
    rows = query(root, "SELECT id,path,file_hash FROM photos")
    pend = pending_items(root)
    c.check("A4-a: 崩溃时 photo 已提交、journal 已结清、待办已持久、尚未回填",
            crashed and len(rows) == 1 and journal_files(root) == []
            and len(pend) == 1 and pend[0]["photo_id"] == rows[0]["id"]
            and pend[0]["file_hash"] == rows[0]["file_hash"]
            and norm_folder(pend[0]["source_folder"]) == norm_folder(src_dir)
            and query(root, "SELECT COUNT(*) AS n FROM records "
                            "WHERE photo_id=?",
                      (rows[0]["id"],))[0]["n"] == 0,
            f"rows={rows} pend={pend}")
    lib.close()
    gate, ui = startup(root)
    try:
        pid = rows[0]["id"]
        recs = query(root, "SELECT species_code,source FROM records "
                           "WHERE photo_id=?", (pid,))
        rating = query(root, "SELECT rating FROM photos WHERE id=?",
                       (pid,))[0]["rating"]
        c.check("A4-a: 重启后从待办补回记录/评分，待办清空",
                gate.status == "ready"
                and len(recs) == 1 and recs[0]["species_code"] == "sp1"
                and rating == 4 and pending_items(root) == [],
                f"{gate.status}/{gate.reason} recs={recs} rating={rating} "
                f"pend={pending_items(root)}")
    finally:
        close_gate(gate)


def test_a4b(base: Path, c: Checker):
    print("\n[A4-b] 大批量回填中途崩溃 → 重启续做、已完成条目不重复")
    lib, root = new_lib(base, "a4b")
    folder = base / "a4b_src"
    N = 140
    photos = {}
    entries = []
    raw_paths = []
    for i in range(N):
        p = folder / f"p{i:04d}.dat"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes((f"A4B-{i:04d}-" + "x" * (30 + i % 17)).encode())
        fh = media.file_hash(p)
        raw_paths.append((str(p.resolve()), fh))
        photos[fh] = {"file": p.name, "rating": (i % 5) + 1,
                      "records": [{"code": "sp1", "rank": 1,
                                   "confidence": 0.9,
                                   "source": "sidecar"}]}
        entries.append({"photo_id": 0, "file_hash": fh,
                        "source_folder": str(folder)})
    # 写 photos 行（真实 DB 行，内容不依赖图片解码）
    for path_s, fh in raw_paths:
        cur = lib.conn.execute(
            "INSERT INTO photos(path,file_hash,size,mtime,width,height,batch_id) "
            "VALUES(?,?,?,?,?,?,?)", (path_s, fh, 10, 1.0, 10, 10, 0))
        pid = cur.lastrowid
        for e in entries:
            if e["file_hash"] == fh:
                e["photo_id"] = pid
    lib.conn.commit()
    write_sidecar(folder, photos)
    added = lib._sidecar_import_pending_add(entries, commit=True)
    c.check("A4-b setup: 140 条待办已持久",
            added == N and len(pending_items(root)) == N, added)
    orig_apply_entry = sidecar.apply_entry
    calls = {"n": 0}

    def crash_after_70(*a, **k):
        calls["n"] += 1
        if calls["n"] > 70:
            raise SimCrash("crash mid backfill after 70")
        return orig_apply_entry(*a, **k)
    sidecar.apply_entry = crash_after_70
    crashed = False
    try:
        try:
            sidecar.apply_for_imports(lib)
        except SimCrash:
            crashed = True
    finally:
        sidecar.apply_entry = orig_apply_entry
    pend_mid = pending_items(root)
    n_rows_mid = query(root, "SELECT COUNT(*) AS n FROM records")[0]["n"]
    c.check("A4-b: 崩溃时机正确：前 64 条已批量移除，剩余待办保留（含已提交未移除条目）",
            crashed and n_rows_mid == 70
            and len(pend_mid) == N - 64,
            f"crashed={crashed} records={n_rows_mid} pending={len(pend_mid)} "
            f"calls={calls['n']}")
    lib.close()
    gate, ui = startup(root)
    try:
        recs = query(root, "SELECT photo_id, COUNT(*) AS n FROM records "
                           "GROUP BY photo_id")
        ratings = query(root, "SELECT rating FROM photos")
        c.check("A4-b: 重启续做全部回填完成，不重复插入记录",
                gate.status == "ready" and len(recs) == N
                and all(r["n"] == 1 for r in recs)
                and all(r["rating"] >= 1 for r in ratings)
                and pending_items(root) == [],
                f"{gate.status}/{gate.reason} photos_with_rec={len(recs)} "
                f"max_rec={max([r['n'] for r in recs] or [0])} "
                f"pending={len(pending_items(root))}")
    finally:
        close_gate(gate)


def test_a4c(base: Path, c: Checker):
    print("\n[A4-c] 幂等/人工编辑保护/强校验失败保留待办")
    lib, root = new_lib(base, "a4c")
    folder = base / "a4c_src"
    folder.mkdir(parents=True, exist_ok=True)
    p1 = folder / "one.dat"
    p1.write_bytes(b"ONE-CONTENT-" + b"a" * 40)
    fh1 = media.file_hash(p1)
    p2 = folder / "two.dat"
    p2.write_bytes(b"TWO-CONTENT-" + b"b" * 40)
    fh2 = media.file_hash(p2)
    pid1 = lib.add_photo(str(p1.resolve()), fh1, p1.stat().st_size,
                         p1.stat().st_mtime, 10, 10, 0)
    pid2 = lib.add_photo(str(p2.resolve()), fh2, p2.stat().st_size,
                         p2.stat().st_mtime, 10, 10, 0)
    lib.conn.execute("UPDATE photos SET rating=3 WHERE id=?", (pid1,))
    lib.conn.execute(
        "INSERT INTO records(photo_id,species_code,rank,confidence,source,"
        "confirmed_code,reviewed) VALUES(?, 'sp2', 1, 0.99, 'manual', "
        "'sp2', 1)", (pid1,))
    lib.conn.commit()
    write_sidecar(folder, {
        fh1: {"file": "one.dat", "rating": 2,
              "records": [{"code": "sp1", "rank": 1, "confidence": 0.9,
                           "source": "sidecar"}]},
        fh2: {"file": "two.dat", "rating": 4,
              "records": [{"code": "sp1", "rank": 1, "confidence": 0.9,
                           "source": "sidecar"}]},
    })
    items = [{"photo_id": pid1, "file_hash": fh1,
              "source_folder": str(folder)},
             {"photo_id": pid2, "file_hash": fh2,
              "source_folder": str(folder)}]
    lib._sidecar_import_pending_add(items, commit=True)
    res1 = sidecar.apply_for_imports(lib)
    row1 = query(root, "SELECT rating FROM photos WHERE id=?", (pid1,))[0]
    recs1 = query(root, "SELECT species_code,confirmed_code,source "
                        "FROM records WHERE photo_id=?", (pid1,))
    recs2 = query(root, "SELECT species_code,COUNT(*) AS n FROM records "
                        "WHERE photo_id=? GROUP BY species_code", (pid2,))
    c.check("A4-c: 首次消费成功清待办；人工确认/已有评分不被覆盖",
            res1.get("restored") == 1 and pending_items(root) == []
            and row1["rating"] == 3
            and len(recs1) == 1 and recs1[0]["species_code"] == "sp2"
            and recs1[0]["confirmed_code"] == "sp2"
            and len(recs2) == 1 and recs2[0]["n"] == 1,
            f"res={res1} row1={row1} recs1={recs1} recs2={recs2}")
    # 模拟崩溃在移除待办前：再次写回同待办并重复消费 → 幂等不重复
    lib._sidecar_import_pending_add(items, commit=True)
    res2 = sidecar.apply_for_imports(lib)
    recs2b = query(root, "SELECT species_code,COUNT(*) AS n FROM records "
                         "WHERE photo_id=? GROUP BY species_code", (pid2,))
    c.check("A4-c: 重复消费幂等（不重复插入记录、不覆盖人工编辑）",
            res2.get("failed") == [] and pending_items(root) == []
            and query(root, "SELECT rating FROM photos WHERE id=?",
                      (pid1,))[0]["rating"] == 3
            and len(recs2b) == 1 and recs2b[0]["n"] == 1,
            f"res={res2} recs2b={recs2b}")
    # content_sha256 强校验失败 + 源目录不存在：failed 且保留待办并标记
    bad_strong = "0" * 64
    sid = f"sidecar-mismatch-{base.name}"
    write_sidecar(folder, {
        fh2: {"file": "two.dat", "rating": 5, "content_sha256": bad_strong,
              "records": [{"code": "sp1", "rank": 1, "confidence": 0.9,
                           "source": "sidecar"}]},
    })
    missing_dir = base / "a4c_missing_dir"
    items_fail = [
        {"photo_id": pid2, "file_hash": fh2, "source_folder": str(folder)},
        {"photo_id": pid1, "file_hash": fh1,
         "source_folder": str(missing_dir)},
    ]
    lib._sidecar_import_pending_add(items_fail, commit=True)
    res3 = sidecar.apply_for_imports(lib)
    pend = pending_items(root)
    c.check("A4-c: 强校验失败/源目录缺失进入 failed，待办保留并记 attempts/last_error",
            len(res3.get("failed") or []) >= 2
            and len(pend) == 2
            and all(int(x.get("attempts") or 0) >= 1
                    and str(x.get("last_error") or "") for x in pend)
            and any("content_sha256 mismatch" in str(x.get("last_error") or "")
                    for x in pend),
            f"res={res3} pend={pend}")
    lib.close()


def test_a4d(base: Path, c: Checker):
    print("\n[A4-d] add_photo 后待办未持久化崩溃 → 恢复端据 journal 补登记")
    lib, root = new_lib(base, "a4d")
    src_dir = base / "a4d_src"
    src = make_jpg(src_dir / "d.jpg", 44).resolve()
    fh = media.file_hash(src)
    write_sidecar(src_dir, {fh: {
        "file": "d.jpg", "rating": 5,
        "records": [{"code": "sp1", "rank": 1, "confidence": 0.9,
                     "source": "sidecar"}]}})
    dest = base / "a4d_dest"

    def crash_pending_add(*a, **k):
        raise SimCrash("crash after add_photo before pending persisted")
    lib._sidecar_import_pending_add = crash_pending_add
    crashed = False
    try:
        importer.import_files(lib, [src], mode="copy", dest_root=dest,
                              auto_spot=False)
    except SimCrash:
        crashed = True
    rows = query(root, "SELECT id,path FROM photos")
    c.check("A4-d: 崩溃时 photo 已提交、待办未持久、journal 仍在",
            crashed and len(rows) == 1
            and pending_items(root) == []
            and len(journal_files(root)) == 1
            and query(root, "SELECT COUNT(*) AS n FROM records")[0]["n"] == 0,
            f"rows={rows} pend={pending_items(root)} "
            f"j={journal_files(root)}")
    lib.close()
    gate, ui = startup(root)
    try:
        pid = rows[0]["id"]
        recs = query(root, "SELECT species_code,source FROM records "
                           "WHERE photo_id=?", (pid,))
        c.check("A4-d: 重启恢复：reconcile 据 journal 补登记待办并完成回填",
                gate.status == "ready" and journal_files(root) == []
                and not db_reconcile.sidecar_handoff_path(root).exists()
                and len(recs) == 1 and recs[0]["species_code"] == "sp1"
                and pending_items(root) == []
                and query(root, "SELECT rating FROM photos WHERE id=?",
                          (pid,))[0]["rating"] == 5,
                f"{gate.status}/{gate.reason} recs={recs} "
                f"pend={pending_items(root)} j={journal_files(root)}")
    finally:
        close_gate(gate)


def test_a4e(base: Path, c: Checker):
    print("\n[A4-e] >=2000 条待办规模：耗时/清单大小/批量移除")
    lib, root = new_lib(base, "a4e")
    folder = base / "a4e_src"
    folder.mkdir(parents=True, exist_ok=True)
    N = 2000
    photos = {}
    entries = []
    pid = 0
    lib.conn.execute("BEGIN")
    for i in range(N):
        p = folder / f"f{i:04d}.dat"
        payload = (f"SCALE-{i:05d}-" + "z" * (16 + i % 11)).encode()
        p.write_bytes(payload)
        fh = media.file_hash(p)
        photos[fh] = {"file": p.name, "rating": (i % 5) + 1,
                      "records": [{"code": "sp1", "rank": 1,
                                   "confidence": 0.9,
                                   "source": "sidecar"}]}
        lib.conn.execute(
            "INSERT INTO photos(path,file_hash,size,mtime,width,height,batch_id) "
            "VALUES(?,?,?,?,?,?,?)",
            (str(p.resolve()), fh, len(payload), 1.0, 10, 10, 0))
        pid = lib.conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
        entries.append({"photo_id": pid, "file_hash": fh,
                        "source_folder": str(folder)})
    lib.conn.commit()
    write_sidecar(folder, photos)
    t0 = time.perf_counter()
    added = lib._sidecar_import_pending_add(entries, commit=True)
    t_add = time.perf_counter() - t0
    raw_initial = pending_raw(root) or ""
    size_initial = len(raw_initial.encode("utf-8"))
    c.check("A4-e: 2000 条待办批量入队成功，清单大小可接受",
            added == N and len(pending_items(root)) == N
            and size_initial > 0,
            f"added={added} bytes={size_initial} add_s={t_add:.3f}")
    # 统计移除调用次数，证明按批统一原子移除而不是逐条重写
    orig_remove = lib._sidecar_import_pending_remove
    remove_calls = []

    def counting_remove(items, commit=True):
        remove_calls.append(len(items))
        return orig_remove(items, commit=commit)
    lib._sidecar_import_pending_remove = counting_remove
    t1 = time.perf_counter()
    res = sidecar.apply_for_imports(lib)
    t_apply = time.perf_counter() - t1
    raw_final = pending_raw(root)
    size_final = len((raw_final or "[]").encode("utf-8"))
    recs = query(root, "SELECT COUNT(*) AS n FROM records")[0]["n"]
    print(f"SCALE_METRICS: n={N} initial_bytes={size_initial} "
          f"final_bytes={size_final} bulk_add_s={t_add:.3f} "
          f"apply_s={t_apply:.3f} remove_calls={len(remove_calls)} "
          f"records={recs}")
    c.check("A4-e: 2000 条全部回填、待办清空，按批移除（<=40 次）",
            res.get("restored") == N and recs == N
            and pending_items(root) == []
            and 1 <= len(remove_calls) <= 40
            and sum(remove_calls) == N
            and size_final <= 4,
            f"restored={res.get('restored')} recs={recs} "
            f"calls={len(remove_calls)} removed={sum(remove_calls)} "
            f"final_bytes={size_final} failed={len(res.get('failed') or [])}")
    lib.close()


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    base = Path(tempfile.mkdtemp(prefix="bt_sidecar_consistency_")).resolve()
    c = Checker("SIDECAR_CONSISTENCY")
    try:
        test_a1(base, c)
        test_a2(base, c)
        test_a3(base, c)
        test_a4a(base, c)
        test_a4b(base, c)
        test_a4c(base, c)
        test_a4d(base, c)
        test_a4e(base, c)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
