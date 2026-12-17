# -*- coding: utf-8 -*-
"""第五轮验证：import_copy / import_move 真实业务入口接入 ops_journal v2。

通过真实 importer.import_files() 验证：
- ref 模式 / 去重 / EXIF / 星级 / 鸟点 / RAW+JPG 成对 / Sidecar 已有编辑优先
- import_copy 成功（真实日志字段/身份/落定/DB/清理日志）
- import_copy 中断（部分写入失败 → 只清理自有 tmp，不落目标）
- import_move 同卷成功（源验证→rename→目标验证→DB→删日志）
- import_move 跨盘复制完成后崩溃（SystemExit；tmp_ready 日志保留）→ B1 启动恢复
- 源文件被外部替换 → 身份/哈希不符，不复制不删源
- 目标文件被外部占用 → 不覆盖、needs_user、B1 阻止后续自动处理
- 日志写入失败（create / 身份更新）→ 不执行依赖日志的文件操作
- 用户取消（should_stop）→ 已完成保留、未开始不建目标、无残留日志
"""
from __future__ import annotations

import copy as _copy
import json
import os
import sqlite3
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import Checker, StubUI, S, R, mkroot  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from app.core import importer  # noqa: E402
from app.core import db_safety  # noqa: E402
from app.core import ops_journal as J  # noqa: E402
from app.core.importer import import_files  # noqa: E402
from app.db import Library  # noqa: E402
from app.media import file_hash  # noqa: E402


class FakeLib:
    def __init__(self, root):
        self.root = Path(root)
        self._db = sqlite3.connect(str(self.root / "catalog.db"))
        self._db.row_factory = sqlite3.Row

    def get_setting(self, key, default=""):
        r = self._db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

    def set_setting(self, key, value):
        cur = self._db.execute("UPDATE settings SET value=? WHERE key=?", (value, key))
        if cur.rowcount == 0:
            self._db.execute("INSERT INTO settings(key,value) VALUES(?,?)", (key, value))
        self._db.commit()

    def close(self):
        self._db.close()


def case_lib(base, name):
    root = mkroot(os.path.join(base, name), "lib")
    work = root.parent
    return root, work, Library(root)


def make_jpg(path, seed=0, dt=None, rating=None, size=(100, 80)):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", size, (50 + seed * 11 % 150, 90, 140))
    d = ImageDraw.Draw(im)
    d.ellipse([10 + seed % 30, 10, 70 + seed % 25, 60], fill=(230, 190, 110))
    ex = Image.Exif()
    if dt:
        ymd, hms = dt.split(" ")
        ex.get_ifd(0x8769)[36867] = ymd.replace("-", ":") + " " + hms
    if rating is not None:
        ex[0x4746] = rating
    kw = {"exif": ex} if (dt or rating is not None) else {}
    im.save(path, "JPEG", quality=82, **kw)
    return path


def journal_logs(root):
    d = Path(root) / "ops_journal"
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir()
                  if p.is_file() and (p.name.endswith(".json") or p.name.endswith(".tmp")))


def no_files_under(d, pattern="*"):
    d = Path(d)
    return (not d.exists()) or not list(d.rglob(pattern))


def sql_rows(db, sql, args=()):
    con = sqlite3.connect(str(db))
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


def run_gate(root):
    called = []
    ui = StubUI()
    gate = R.startup_gate(
        root, ui=ui, library_factory=lambda r: (called.append(1), FakeLib(r))[1])
    return gate, called, ui


def db_rows(lib, sql, args=()):
    return [dict(r) for r in lib.conn.execute(sql, args).fetchall()]


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_import_business_journal")
    os.makedirs(base, exist_ok=True)
    c = Checker("IMPORT_BUSINESS")

    # ================= I1: ref 模式不受影响 + 去重 =================
    root, work, lib = case_lib(base, "i1_ref")
    src = work / "src"
    f1 = make_jpg(src / "a.jpg", 1, dt="2026-04-01 08:00:00", rating=3)
    f2 = make_jpg(src / "b.jpg", 2, dt="2026-05-01 08:00:00")
    sha_before = {str(f): S.sha256_file(f) for f in (f1, f2)}
    st = import_files(lib, [f1, f2], mode="ref", region_id="CN")
    c.check("I1 ref mode: added=2, failed=0, originals untouched, no ops_journal",
            st["added"] == 2 and st["failed"] == 0 and st["skipped_dup"] == 0
            and not st.get("cancelled")
            and all(S.sha256_file(f) == sha_before[str(f)] for f in (f1, f2))
            and db_rows(lib, "SELECT path,rating FROM photos ORDER BY id")
            == [{"path": str(f1.resolve()), "rating": 3},
                {"path": str(f2.resolve()), "rating": 0}]
            and journal_logs(root) == [] and not (root / "ops_journal").exists())
    # 重复导入：路径/哈希去重
    dup = src / "a_copy.jpg"
    dup.write_bytes(f1.read_bytes())
    st2 = import_files(lib, [f1, f2, dup], mode="ref")
    c.check("I1 dedup: same path/hash skipped, no new photo, no journal",
            st2["added"] == 0 and st2["skipped_dup"] == 3
            and len(db_rows(lib, "SELECT id FROM photos")) == 2
            and journal_logs(root) == [])
    lib.close()

    # ================= I2: import_copy 成功 + 完整身份日志 + 行为回归 =================
    root, work, lib = case_lib(base, "i2_copy_success")
    src = work / "src"
    dest = work / "dest"
    f_a = make_jpg(src / "a.jpg", 1, dt="2026-04-01 08:00:00", rating=2)
    f_b = make_jpg(src / "b.jpg", 2, dt="2026-05-01 08:00:00")
    f_c = make_jpg(src / "c.jpg", 3, dt="2026-05-02 08:00:00", rating=3)
    f_p = make_jpg(src / "p.jpg", 4, dt="2026-05-05 08:00:00")
    f_raw = make_jpg(src / "p.ARW", 5, dt="2026-05-05 08:00:00")
    # Sidecar: a.jpg rating=5（已有编辑优先于 EXIF rating=2）
    h_a = file_hash(f_a)
    sidecar_doc = {"format": "birdtrace-sidecar/1", "photos": {
        h_a: {"file": "a.jpg", "rating": 5}}}
    sc_path = src / ".birdtrace.json"
    sc_path.write_text(json.dumps(sidecar_doc), encoding="utf-8")
    sid = lib.create_spot("测试点", 31.0, 121.5, "")

    created, saved, deleted_final = [], [], []
    orig_create, orig_save, orig_del = (
        J.create_operation, J.save_operation, J.delete_completed_journal)

    def spy_create(*a, **kw):
        op = orig_create(*a, **kw)
        created.append(_copy.deepcopy(op))
        return op

    def spy_save(root_, op, **kw):
        ret = orig_save(root_, op, **kw)
        saved.append(_copy.deepcopy(op))
        return ret

    def spy_del(root_, op_id):
        jp = J.journal_path(root_, op_id)
        if jp.exists():
            deleted_final.append(json.loads(jp.read_text(encoding="utf-8")))
        return orig_del(root_, op_id)

    J.create_operation = spy_create
    J.save_operation = spy_save
    J.delete_completed_journal = spy_del
    try:
        st = import_files(lib, [f_a, f_b, f_c, f_p, f_raw], mode="copy",
                          dest_root=dest, spot_id=sid)
    finally:
        J.create_operation = orig_create
        J.save_operation = orig_save
        J.delete_completed_journal = orig_del
    ta = dest / "2026" / "04" / "a.jpg"
    tb = dest / "2026" / "05" / "b.jpg"
    tc = dest / "2026" / "05" / "c.jpg"
    tp = dest / "2026" / "05" / "p.jpg"
    traw = dest / "2026" / "05" / "p.ARW"
    rows = db_rows(lib, "SELECT id,path,file_hash,rating,spot_id,raw_path,raw_hash "
                        "FROM photos ORDER BY id")
    by_path = {r["path"]: r for r in rows}
    c.check("I2 copy success: stats added=5 (incl. RAW pair) pairs=1 failed=0; sources preserved",
            st["added"] == 5 and st["failed"] == 0 and st["skipped_dup"] == 0
            and st.get("pairs") == 1
            and all(ta.exists() and tb.exists() and tc.exists()
                    and tp.exists() and traw.exists()
                    for _ in [0])
            and f_a.exists() and f_b.exists() and f_c.exists()
            and f_p.exists() and f_raw.exists())
    c.check("I2 layout/mtime/content: targets under YYYY/MM and content preserved",
            S.sha256_file(ta) == S.sha256_file(f_a)
            and S.sha256_file(tb) == S.sha256_file(f_b)
            and S.sha256_file(tc) == S.sha256_file(f_c)
            and S.sha256_file(tp) == S.sha256_file(f_p)
            and S.sha256_file(traw) == S.sha256_file(f_raw)
            and abs(ta.stat().st_mtime - f_a.stat().st_mtime) < 2.0)
    c.check("I2 EXIF/rating/spot: EXIF dt saved; sidecar rating5 > EXIF2; c file rating3; spot set",
            by_path.get(str(ta), {}).get("rating") == 5
            and by_path.get(str(tc), {}).get("rating") == 3
            and by_path.get(str(tb), {}).get("rating") == 0
            and all(r["spot_id"] == sid for r in rows)
            and lib.conn.execute(
                "SELECT dt_original FROM exif WHERE photo_id=?",
                (by_path[str(ta)]["id"],)).fetchone()["dt_original"]
            == "2026-04-01 08:00:00")
    c.check("I2 RAW/JPG pair merged: raw_path on JPG, RAW photo row removed",
            by_path.get(str(tp), {}).get("raw_path") == str(traw)
            and by_path.get(str(tp), {}).get("raw_hash") == file_hash(traw)
            and str(traw) not in by_path and len(rows) == 4)
    c.check("I2 sidecar source file unchanged; DB file_hash is media.file_hash",
            sc_path.read_text(encoding="utf-8") == json.dumps(sidecar_doc)
            and by_path[str(ta)]["file_hash"] == h_a)
    c.check("I2 journal: 5 import_copy planned logs created with expected_hash/db_file_hash; "
            "no identity fabricated at creation",
            len(created) == 5
            and all(op.get("op_type") == "import_copy" for op in created)
            and all(len(op["entries"][0].get("expected_hash", "")) == 64
                    and len(op["entries"][0].get("db_file_hash", "")) == 40
                    and "src_identity" not in op["entries"][0]
                    for op in created))
    phases = {(op.get("state"), op["entries"][0].get("state")) for op in saved
              if op.get("entries")}
    c.check("I2 journal: persisted state order running/verified -> tmp_ready -> dst_ready -> done -> completed",
            {("running", "verified"), ("running", "tmp_ready"),
             ("running", "dst_ready"), ("running", "done"),
             ("completed", "done")}.issubset(phases), str(sorted(phases)))
    c.check("I2 journal: completed entries done with full identities",
            len(deleted_final) == 5
            and all(op["state"] == "completed" for op in deleted_final)
            and all(op["entries"][0]["state"] == "done" for op in deleted_final)
            and all(len(op["entries"][0]["expected_hash"]) == 64
                    and len(op["entries"][0]["db_file_hash"]) == 40
                    and "src_identity" in op["entries"][0]
                    and "tmp_identity" in op["entries"][0]
                    and "final_identity" in op["entries"][0]
                    for op in deleted_final))
    c.check("I2 journal: final_identity equals actual target identity; expected_hash == sha256(target)",
            all(S.identity_equal(op["entries"][0]["final_identity"],
                                 S.current_identity(Path(op["entries"][0]["dst"])))
                and S.sha256_file(Path(op["entries"][0]["dst"]))
                == op["entries"][0]["expected_hash"]
                for op in deleted_final))
    c.check("I2 journal: no leftover logs/tmp in ops_journal or dest",
            journal_logs(root) == []
            and not list(dest.rglob("*.tmp")) and not list(dest.rglob("*.btpart")))
    lib.close()

    # ================= I3: import_copy 中断（部分写入后失败）=================
    root, work, lib = case_lib(base, "i3_copy_interrupt")
    src = work / "src"
    dest = work / "dest"
    f = make_jpg(src / "a.jpg", 7, dt="2026-04-01 08:00:00")
    bytes_before = f.read_bytes()
    orig_copy = importer._copy_file_to_fd

    def partial_fail(src_path, fd):
        os.write(fd, b"PARTIAL-DATA")
        raise OSError(5, "simulated copy interruption")

    importer._copy_file_to_fd = partial_fail
    try:
        st = import_files(lib, [f], mode="copy", dest_root=dest)
    finally:
        importer._copy_file_to_fd = orig_copy
    c.check("I3 copy interruption: failed=1 added=0; source intact; no target; partial tmp cleaned; no journal",
            st["failed"] == 1 and st["added"] == 0
            and f.exists() and f.read_bytes() == bytes_before
            and no_files_under(dest, "a*.jpg")
            and journal_logs(root) == []
            and no_files_under(dest, "*.tmp"))
    c.check("I3 copy interruption: DB no photo row",
            len(db_rows(lib, "SELECT id FROM photos")) == 0)
    lib.close()

    # ================= I4: import_move 同卷成功 =================
    root, work, lib = case_lib(base, "i4_move_samevol")
    src = work / "src"
    dest = work / "dest"
    f = make_jpg(src / "m.jpg", 8, dt="2026-04-02 08:00:00")
    bytes_before = f.read_bytes()
    mh = file_hash(f)
    finals = []
    orig_del = J.delete_completed_journal

    def spy_del(root_, op_id):
        jp = J.journal_path(root_, op_id)
        if jp.exists():
            finals.append(json.loads(jp.read_text(encoding="utf-8")))
        return orig_del(root_, op_id)

    J.delete_completed_journal = spy_del
    try:
        st = import_files(lib, [f], mode="move", dest_root=dest)
    finally:
        J.delete_completed_journal = orig_del
    target = dest / "2026" / "04" / "m.jpg"
    rows = db_rows(lib, "SELECT path,file_hash FROM photos")
    c.check("I4 move same-volume: source removed, target exists same bytes, DB row ok, journal cleaned",
            st["added"] == 1 and st["failed"] == 0
            and not f.exists() and target.exists()
            and target.read_bytes() == bytes_before
            and rows == [{"path": str(target), "file_hash": mh}]
            and journal_logs(root) == [])
    c.check("I4 journal: op_type=import_move, src_identity+final_identity, no tmp_identity for direct rename",
            len(finals) == 1
            and finals[0]["op_type"] == "import_move"
            and finals[0]["state"] == "completed"
            and finals[0]["entries"][0]["state"] == "done"
            and "src_identity" in finals[0]["entries"][0]
            and "final_identity" in finals[0]["entries"][0]
            and "tmp_identity" not in finals[0]["entries"][0]
            and S.identity_equal(finals[0]["entries"][0]["final_identity"],
                                 S.current_identity(target)))
    lib.close()

    # ================= I5: import_move 跨盘复制完成后崩溃 → B1 恢复 =================
    root, work, lib = case_lib(base, "i5_move_crossvol_crash")
    src = work / "src"
    dest = work / "dest"
    f = make_jpg(src / "c.jpg", 9, dt="2026-04-03 08:00:00")
    bytes_before = f.read_bytes()
    fb = file_hash(f)
    orig_samevol = importer._same_volume
    orig_rename = J.rename_file_verified

    def crash_rename(*a, **kw):
        raise SystemExit(99)

    importer._same_volume = lambda a_, b_: False
    J.rename_file_verified = crash_rename
    crashed = None
    try:
        try:
            import_files(lib, [f], mode="move", dest_root=dest)
        except SystemExit as e:
            crashed = e
    finally:
        importer._same_volume = orig_samevol
        J.rename_file_verified = orig_rename
    target = dest / "2026" / "04" / "c.jpg"
    logs = journal_logs(root)
    tmp_files = list(dest.rglob("*.tmp")) if dest.exists() else []
    c.check("I5 cross-vol crash after copy complete: SystemExit; src exists; target absent; tmp_ready log+tmp retained",
            crashed is not None and f.exists() and f.read_bytes() == bytes_before
            and not target.exists() and len(logs) == 1
            and len(tmp_files) == 1)
    log_obj = json.loads((root / "ops_journal" / logs[0]).read_text(encoding="utf-8")) if logs else {}
    c.check("I5 crash journal contract: import_move state tmp_ready, identities+h(db_file_hash) persisted",
            log_obj.get("op_type") == "import_move"
            and log_obj["entries"][0]["state"] == "tmp_ready"
            and "src_identity" in log_obj["entries"][0]
            and "tmp_identity" in log_obj["entries"][0]
            and log_obj["entries"][0].get("db_file_hash") == fb
            and log_obj["entries"][0].get("tmp"))
    # B1 startup recovery (forced marker)
    lib.close()
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-exit-round5")
    gate, called, ui = run_gate(root)
    rows = sql_rows(root / "catalog.db",
                    "SELECT path,file_hash,width,height,batch_id FROM photos "
                    "WHERE path=?", (str(target),))
    c.check("I5 B1 recovery: ready, tmp landed to dst, DB inserted with db_file_hash, src deleted, journal cleared",
            gate.status == "ready" and len(called) == 1
            and target.exists() and target.read_bytes() == bytes_before
            and not f.exists() and not list(dest.rglob("*.tmp"))
            and len(rows) == 1 and rows[0]["file_hash"] == fb
            and rows[0]["width"] == 100 and rows[0]["height"] == 80
            and logs and not (root / "ops_journal" / logs[0]).exists()
            and not P["forced"].exists(),
            "%s/%s rows=%s" % (gate.status, gate.reason, rows))
    if gate.library:
        gate.library.close()
    # 重复恢复幂等
    r2 = __import__("app.core.db_reconcile", fromlist=["reconcile_ops_journal"]).reconcile_ops_journal(root)
    db_before = S.file_record(P["db"])
    gate2, called2, ui2 = run_gate(root)
    c.check("I5 repeated recovery idempotent (processed 0; ready; DB unchanged)",
            r2.get("converged") is True and r2.get("processed", 0) == 0
            and gate2.status == "ready" and S.record_matches(P["db"], db_before))
    if gate2.library:
        gate2.library.close()

    # ================= I6: 源文件被外部替换 =================
    root, work, lib = case_lib(base, "i6_source_replaced")
    src = work / "src"
    dest = work / "dest"
    f = make_jpg(src / "s.jpg", 10, dt="2026-04-04 08:00:00")
    orig_create = J.create_operation

    def replace_then_create(root_, op_type, entries, **kw):
        Path(entries[0]["src"]).write_bytes(b"EXTERNAL-REPLACED-CONTENT")
        return orig_create(root_, op_type, entries, **kw)

    J.create_operation = replace_then_create
    try:
        st = import_files(lib, [f], mode="copy", dest_root=dest)
    finally:
        J.create_operation = orig_create
    c.check("I6 source replaced: failed=1, source external content preserved, no target, no journal",
            st["failed"] == 1 and st["added"] == 0
            and f.exists() and f.read_bytes() == b"EXTERNAL-REPLACED-CONTENT"
            and no_files_under(dest, "s*.jpg") and journal_logs(root) == []
            and no_files_under(dest, "*.tmp"))
    c.check("I6 source replaced: no DB row, no logs/tmp",
            len(db_rows(lib, "SELECT id FROM photos")) == 0)
    lib.close()

    # ================= I7: 目标文件被外部占用 + needs_user 阻止恢复 =================
    root, work, lib = case_lib(base, "i7_target_occupied")
    src = work / "src"
    dest = work / "dest"
    f = make_jpg(src / "t.jpg", 11, dt="2026-04-05 08:00:00")
    target = dest / "2026" / "04" / "t.jpg"
    orig_rename = J.rename_file_verified

    def occupy_dst_then_rename(root_, jop, idx, src_path, dst_path, **kw):
        Path(dst_path).parent.mkdir(parents=True, exist_ok=True)
        Path(dst_path).write_bytes(b"EXTERNAL-OCCUPIED-TARGET")
        return orig_rename(root_, jop, idx, src_path, dst_path, **kw)

    J.rename_file_verified = occupy_dst_then_rename
    try:
        st = import_files(lib, [f], mode="copy", dest_root=dest)
    finally:
        J.rename_file_verified = orig_rename
    logs = journal_logs(root)
    c.check("I7 target occupied: failed=1, external target preserved, source intact, needs_user journal retained",
            st["failed"] == 1 and st["added"] == 0
            and target.exists() and target.read_bytes() == b"EXTERNAL-OCCUPIED-TARGET"
            and f.exists() and len(logs) == 1
            and len(db_rows(lib, "SELECT id FROM photos")) == 0)
    log_obj = json.loads((root / "ops_journal" / logs[0]).read_text(encoding="utf-8")) if logs else {}
    c.check("I7 target occupied: log/entry state needs_user (not done), tmp still owned recorded",
            log_obj.get("state") == "needs_user"
            and log_obj["entries"][0]["state"] == "needs_user"
            and "tmp_identity" in log_obj["entries"][0])
    # B1 startup with forced marker: needs_user blocks automatic recovery
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-exit-round5")
    jbytes = {p.name: p.read_bytes() for p in (root / "ops_journal").iterdir()
              if p.is_file()}
    gate, called, ui = run_gate(root)
    c.check("I7 needs_user blocks B1 recovery (blocked; no T11; files/log/forced preserved)",
            gate.status == "blocked" and gate.reason == "recovery_not_converged"
            and len(called) == 0 and P["forced"].exists()
            and target.read_bytes() == b"EXTERNAL-OCCUPIED-TARGET"
            and all((root / "ops_journal" / n).read_bytes() == b for n, b in jbytes.items()))
    if gate.library:
        gate.library.close()
    lib.close()

    # ================= I8: 日志写入失败（create / 身份更新）=================
    # I8a create failure
    root, work, lib = case_lib(base, "i8a_log_create_fail")
    src = work / "src"
    dest = work / "dest"
    f = make_jpg(src / "l.jpg", 12, dt="2026-04-06 08:00:00")
    orig_new = db_safety.write_new_atomic

    def fail_journal_new(target, data, **kw):
        if "ops_journal" in str(target):
            raise OSError(5, "simulated journal create failure")
        return orig_new(target, data, **kw)

    db_safety.write_new_atomic = fail_journal_new
    try:
        st = import_files(lib, [f], mode="copy", dest_root=dest)
    finally:
        db_safety.write_new_atomic = orig_new
    c.check("I8a journal create failure: no file copy/target, failed=1, source intact",
            st["failed"] == 1 and st["added"] == 0 and f.exists()
            and no_files_under(dest, "l*.jpg") and journal_logs(root) == [])

    # I8b identity update persistence failure (write_replace on ops_journal)
    root, work, lib = case_lib(base, "i8b_log_update_fail")
    src = work / "src"
    dest = work / "dest"
    f = make_jpg(src / "u.jpg", 13, dt="2026-04-07 08:00:00")
    orig_replace = db_safety.write_replace_atomic
    state = {"n": 0}

    def fail_on_third_journal_update(target, data, **kw):
        if "ops_journal" in str(target):
            state["n"] += 1
            if state["n"] >= 3:
                raise OSError(5, "simulated journal identity update failure")
        return orig_replace(target, data, **kw)

    db_safety.write_replace_atomic = fail_on_third_journal_update
    try:
        st = import_files(lib, [f], mode="copy", dest_root=dest)
    finally:
        db_safety.write_replace_atomic = orig_replace
    c.check("I8b journal identity update failure: no target created, tmp cleaned, failed=1",
            st["failed"] == 1 and st["added"] == 0 and f.exists()
            and no_files_under(dest, "u*.jpg")
            and no_files_under(dest, "*.tmp")
            and len(db_rows(lib, "SELECT id FROM photos")) == 0)
    lib.close()

    # ================= I9: 用户取消（should_stop）=================
    root, work, lib = case_lib(base, "i9_cancel")
    src = work / "src"
    dest = work / "dest"
    files = [make_jpg(src / f"k{i}.jpg", 20 + i, dt=f"2026-04-0{i + 1} 08:00:00")
             for i in range(4)]
    calls = {"n": 0}

    def stop_after_2():
        calls["n"] += 1
        return calls["n"] > 2

    st = import_files(lib, files, mode="copy", dest_root=dest,
                      should_stop=stop_after_2)
    targets = [dest / "2026" / "04" / f"k{i}.jpg" for i in range(4)]
    c.check("I9 cancel copy: added=2 cancelled=True failed=0; first2 target exist, rest untouched; no logs",
            st["added"] == 2 and st.get("cancelled") is True and st["failed"] == 0
            and targets[0].exists() and targets[1].exists()
            and not targets[2].exists() and not targets[3].exists()
            and all(f.exists() for f in files)
            and journal_logs(root) == []
            and not list(dest.rglob("*.tmp")))
    c.check("I9 cancel: DB has exactly 2 photos",
            len(db_rows(lib, "SELECT id FROM photos")) == 2)
    lib.close()

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
