# -*- coding: utf-8 -*-
"""第五轮 R1/R2 整改专项验证（无 Qt/无模型，全部隔离临时目录）。

R1:
- 201+ 文件跨批次循环重命名（单计划/journal，完整两阶段协调）
- 目标被另一批源文件占用（无覆盖）
- 第一阶段部分失败 / 第二阶段部分失败（保留现场/日志，不覆盖）
- 第一阶段/第二阶段进程中断后 B1 启动恢复；重复恢复幂等
- RAW/JPG 成对文件及无 photo_id 条目兼容
R2:
- apply_rename_to_db_detailed 成功/DB 缺行/hash 不匹配/旧路径不匹配/
  事务回滚/日志保存/终态/删除失败/上下文缺失
- 文件、DB、journal 三方一致；旧 apply_rename_to_db 整数返回兼容
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from _db_recovery_testkit import Checker, StubUI, S, R, mkroot  # noqa: E402
from app.core import exporter, ops_journal as J  # noqa: E402
from app.db import Library  # noqa: E402
from app.media import file_hash  # noqa: E402


class FakeLib:
    """startup_gate 只需 settings 读写（与现有 export business 测试一致）。"""

    def __init__(self, root):
        self.root = Path(root)
        self._db = sqlite3.connect(str(self.root / "catalog.db"))
        self._db.row_factory = sqlite3.Row

    def get_setting(self, key, default=""):
        r = self._db.execute(
            "SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

    def set_setting(self, key, value):
        cur = self._db.execute(
            "UPDATE settings SET value=? WHERE key=?", (value, key))
        if cur.rowcount == 0:
            self._db.execute(
                "INSERT INTO settings(key,value) VALUES(?,?)", (key, value))
        self._db.commit()

    def close(self):
        self._db.close()


def run_gate(root):
    ui = StubUI()
    gate = R.startup_gate(
        root, ui=ui, library_factory=lambda r: FakeLib(r))
    return gate, ui


def journal_logs(root):
    d = Path(root) / "ops_journal"
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir()
                  if p.is_file() and p.name.endswith(".json"))


def load_journal(root, name):
    p = Path(root) / "ops_journal" / name
    return json.loads(p.read_text(encoding="utf-8"))


def tmp_files(folder):
    return [p for p in Path(folder).iterdir() if "__bt" in p.name]


def add_photo(lib, path: Path, width=16, height=16):
    pid = lib.add_photo(str(path), file_hash(path), path.stat().st_size,
                        path.stat().st_mtime, width, height, 0)
    lib.conn.commit()
    return pid


def make_cycle(lib, src: Path, n: int, raw_pair: bool = False):
    """n 个 jpg + 可选 RAW 成对 entry，构成跨批次环 f0→f1→…→f(n-1)→f0。"""
    src.mkdir(parents=True, exist_ok=True)
    ops = []
    pids = []
    main_bytes = {}
    main_ident = {}
    for i in range(n):
        p = src / f"f{i:03d}.jpg"
        payload = b"MAIN:%03d:" % i + bytes([(i * 7 + 13) % 256]) * (64 + i)
        p.write_bytes(payload)
        pid = add_photo(lib, p)
        pids.append(pid)
        main_bytes[i] = payload
        main_ident[i] = S.current_identity(p)
        ops.append({"src": str(p), "dst": str(src / f"f{(i + 1) % n:03d}.jpg"),
                    "pair": False, "photo_id": pid})
    raw = None
    if raw_pair:
        rp = src / "f000.ARW"
        rpayload = b"RAW-PAIR-000:" + b"R" * 80
        rp.write_bytes(rpayload)
        raw = {"src": str(rp), "dst": str(src / "f001.ARW"),
               "pair": True, "photo_id": None,
               "bytes": rpayload, "ident": S.current_identity(rp)}
        # 放在第 201 个之后，确保跨批次计划也包含无 photo_id 成对条目
        ops.append(raw)
    return {"ops": ops, "pids": pids, "bytes": main_bytes,
            "idents": main_ident, "raw": raw, "n": n}


def verify_cycle_result(c, tag, lib, src, cyc, det, res):
    n = cyc["n"]
    c.check(f"{tag}: 全计划文件阶段 done={len(cyc['ops'])} 且无失败",
            len(res.get("done", [])) == len(cyc["ops"])
            and not res.get("failed"), str(res.get("failed")[:2]))
    c.check(f"{tag}: 期望/实际 DB 更新数相等且 detailed ok",
            det.get("ok") is True
            and det.get("expected_db_updates") == n
            and det.get("db_updated") == n
            and det.get("failed") == []
            and det.get("journal_groups_completed") == 1,
            "det=%s" % {k: det.get(k) for k in
                        ("ok", "expected_db_updates", "db_updated",
                         "journal_groups_completed", "failed")})
    ok_files = True
    ok_db = True
    ok_ident = True
    for i in range(n):
        dst = src / f"f{(i + 1) % n:03d}.jpg"
        if not dst.is_file() or dst.read_bytes() != cyc["bytes"][i]:
            ok_files = False
        if not S.identity_equal(S.current_identity(dst), cyc["idents"][i]):
            ok_ident = False
        row = lib.conn.execute(
            "SELECT path FROM photos WHERE id=?", (cyc["pids"][i],)).fetchone()
        if not row or row["path"] != str(dst):
            ok_db = False
    c.check(f"{tag}: 文件内容/身份保持（逐字节+identity）", ok_files and ok_ident)
    c.check(f"{tag}: DB photos.path 全部指向新路径", ok_db)
    if cyc["raw"]:
        raw = cyc["raw"]
        rp = Path(raw["dst"])
        c.check(f"{tag}: RAW/JPG 成对条目落定且配对 stem 一致",
                rp.is_file() and rp.read_bytes() == raw["bytes"]
                and not Path(raw["src"]).exists()
                and S.identity_equal(S.current_identity(rp), raw["ident"])
                and rp.stem == (src / "f001.jpg").stem)
    c.check(f"{tag}: 无临时文件/日志残留，journal 终态清理",
            not tmp_files(src) and not journal_logs(lib.root),
            "tmp=%s logs=%s" % ([p.name for p in tmp_files(src)],
                                 journal_logs(lib.root)))


def test_cross_batch_cycle_205(c):
    root = mkroot(os.path.join(BASE, "r1_cycle"), "lib")
    lib = Library(root)
    src = root.parent / "src"
    cyc = make_cycle(lib, src, 205, raw_pair=True)
    created = []
    orig_create = J.create_operation

    def spy_create(*a, **kw):
        op = orig_create(*a, **kw)
        created.append(op)
        return op
    J.create_operation = spy_create
    try:
        res = exporter.execute_plan(cyc["ops"], action="rename", lib=lib)
    finally:
        J.create_operation = orig_create
    mid_logs = journal_logs(root)
    c.check("R1-cycle: 完整计划只创建 1 份 rename_batch journal（不再按 200 拆批）",
            len(created) == 1 and len(created[0]["entries"]) == len(cyc["ops"])
            and len(mid_logs) == 1,
            "created=%d entries=%d logs=%s" % (
                len(created), len(created[0]["entries"]) if created else 0,
                mid_logs))
    if mid_logs:
        mid = load_journal(root, mid_logs[0])
        c.check("R1-cycle: 文件阶段后所有 entry 均为 dst_renamed 并带 final_identity",
                all(e.get("state") == "dst_renamed"
                    and "final_identity" in e and "src_identity" in e
                    for e in mid["entries"]))
    det = exporter.apply_rename_to_db_detailed(lib, res["done"])
    verify_cycle_result(c, "R1-cycle205", lib, src, cyc, det, res)
    lib.close()


def test_target_occupied_by_later_batch_source(c):
    root = mkroot(os.path.join(BASE, "r1_target"), "lib")
    lib = Library(root)
    src = root.parent / "src"
    cyc = make_cycle(lib, src, 202)
    res = exporter.execute_plan(cyc["ops"], action="rename", lib=lib)
    det = exporter.apply_rename_to_db_detailed(lib, res["done"])
    verify_cycle_result(c, "R1-target-later-source", lib, src, cyc, det, res)
    lib.close()


def test_phase1_partial_failure(c):
    root = mkroot(os.path.join(BASE, "r1_p1fail"), "lib")
    lib = Library(root)
    src = root.parent / "src"
    cyc = make_cycle(lib, src, 8)
    orig_rec = J.record_file_identity

    def fail_idx(root_, op, idx, path, field, **kw):
        if field == "tmp_identity" and idx == 3:
            raise J.JournalError("injected phase1 failure")
        return orig_rec(root_, op, idx, path, field, **kw)
    J.record_file_identity = fail_idx
    try:
        res = exporter.execute_plan(cyc["ops"], action="rename", lib=lib)
    finally:
        J.record_file_identity = orig_rec
    p1_fail = [f for f in res["failed"] if f.get("phase") == "phase1"]
    c.check("R1-phase1-fail: 失败项明确为 phase1 且标记待恢复",
            len(p1_fail) == 1 and p1_fail[0]["needs_recovery"] is True
            and "injected phase1" in p1_fail[0]["error"],
            str(res["failed"][:2]))
    logs = journal_logs(root)
    c.check("R1-phase1-fail: 未完成 journal 保留", len(logs) == 1)
    # 失败条目已移到 tmp：保留现场且内容/身份不变
    tmp3 = src / f"f003.__bt{os.getpid()}_3.jpg"
    c.check("R1-phase1-fail: 已移入 tmp 的失败条目保留原字节/身份",
            tmp3.is_file() and tmp3.read_bytes() == cyc["bytes"][3]
            and S.identity_equal(S.current_identity(tmp3), cyc["idents"][3]))
    det = exporter.apply_rename_to_db_detailed(lib, res["done"])
    c.check("R1-phase1-fail: DB 未报告完整成功且日志保留",
            det.get("ok") is False and det.get("failed")
            and len(journal_logs(root)) == 1)
    # 清除故障后 B1 恢复应完成整个计划（两阶段协调 + DB 整批更新）
    lib.close()
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-round5")
    gate, ui = run_gate(root)
    con = sqlite3.connect(str(root / "catalog.db"))
    for i in range(8):
        row = con.execute("SELECT path FROM photos WHERE id=?",
                          (cyc["pids"][i],)).fetchone()
        if not row or row[0] != str(src / f"f{(i + 1) % 8:03d}.jpg"):
            c.check("R1-phase1-fail: B1 恢复完成后 DB path 正确",
                    False, f"i={i} row={row}")
            break
    else:
        c.check("R1-phase1-fail: B1 恢复完成后 DB path 正确", True)
    con.close()
    ok_files = True
    for i in range(8):
        dst = src / f"f{(i + 1) % 8:03d}.jpg"
        if not dst.is_file() or dst.read_bytes() != cyc["bytes"][i]:
            ok_files = False
    c.check("R1-phase1-fail: B1 恢复完整落定且内容一致、日志清理",
            gate.status == "ready" and ok_files
            and not tmp_files(src) and not journal_logs(root),
            "%s/%s tmp=%s logs=%s" % (
                gate.status, gate.reason, [p.name for p in tmp_files(src)],
                journal_logs(root)))
    if gate.library:
        gate.library.close()
    lib2 = Library(root)
    r2 = __import__("app.core.db_reconcile", fromlist=["reconcile_ops_journal"]).reconcile_ops_journal(root)
    c.check("R1-phase1-fail: 重复恢复幂等", r2.get("converged") is True
            and r2.get("processed", 0) == 0)
    lib2.close()


def test_phase1_before_move_failure(c):
    root = mkroot(os.path.join(BASE, "r1_p1pre"), "lib")
    lib = Library(root)
    src = root.parent / "src"
    cyc = make_cycle(lib, src, 6)
    orig_rename = os.rename

    def fail_rename(a, b):
        if str(a).endswith("f002.jpg") and "__bt" in str(b):
            raise OSError("injected phase1 pre-move rename failure")
        return orig_rename(a, b)
    os.rename = fail_rename
    try:
        res = exporter.execute_plan(cyc["ops"], action="rename", lib=lib)
    finally:
        os.rename = orig_rename
    p1 = [f for f in res["failed"] if f.get("phase") == "phase1"]
    p2 = [f for f in res["failed"] if f.get("phase") == "phase2"]
    c.check("R1-phase1-pre-fail: 阶段一移动前失败明确报告",
            bool(p1) and "injected phase1 pre-move" in p1[0]["error"],
            str(p1))
    c.check("R1-phase1-pre-fail: 阶段二目标仍被失败源占用时无覆盖失败",
            bool(p2) and "destination exists" in p2[0]["error"].lower(),
            str(p2))
    src2 = src / "f002.jpg"
    c.check("R1-phase1-pre-fail: 失败源保留原字节/身份、不覆盖、日志保留",
            src2.is_file() and src2.read_bytes() == cyc["bytes"][2]
            and S.identity_equal(S.current_identity(src2), cyc["idents"][2])
            and len(journal_logs(root)) == 1)
    lib.close()
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-round5")
    gate, ui = run_gate(root)
    c.check("R1-phase1-pre-fail: 故障移除后 B1 恢复完成两阶段+DB",
            gate.status == "ready" and not journal_logs(root)
            and not tmp_files(src),
            f"{gate.status}/{gate.reason}")
    if gate.library:
        gate.library.close()
    lib2 = Library(root)
    ok = all((src / f"f{(i + 1) % 6:03d}.jpg").read_bytes() == cyc["bytes"][i]
             for i in range(6))
    c.check("R1-phase1-pre-fail: 恢复后循环换名全部内容正确", ok)
    lib2.close()


def test_phase2_partial_failure(c):
    root = mkroot(os.path.join(BASE, "r1_p2fail"), "lib")
    lib = Library(root)
    src = root.parent / "src"
    cyc = make_cycle(lib, src, 8, raw_pair=True)
    orig_move = J.rename_file_verified

    def fail_phase2(root_, op, idx, src_path, dst_path, **kw):
        if "f005.__bt" in str(src_path):
            raise J.JournalError("injected phase2 failure")
        return orig_move(root_, op, idx, src_path, dst_path, **kw)
    J.rename_file_verified = fail_phase2
    try:
        res = exporter.execute_plan(cyc["ops"], action="rename", lib=lib)
    finally:
        J.rename_file_verified = orig_move
    p2_fail = [f for f in res["failed"] if f.get("phase") == "phase2"]
    c.check("R1-phase2-fail: 失败项明确为 phase2 且保留 tmp",
            len(p2_fail) == 1 and "injected phase2" in p2_fail[0]["error"]
            and len(journal_logs(root)) == 1,
            str(res["failed"][:2]))
    tmp5 = src / f"f005.__bt{os.getpid()}_5.jpg"
    c.check("R1-phase2-fail: 未落定条目 tmp 内容/身份保留",
            tmp5.is_file() and tmp5.read_bytes() == cyc["bytes"][5]
            and S.identity_equal(S.current_identity(tmp5), cyc["idents"][5]))
    det = exporter.apply_rename_to_db_detailed(lib, res["done"])
    c.check("R1-phase2-fail: DB 结算不报告完整成功且日志保留",
            det.get("ok") is False and len(journal_logs(root)) == 1)
    lib.close()
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-round5")
    gate, ui = run_gate(root)
    c.check("R1-phase2-fail: B1 恢复补齐 tmp→dst + DB 并清理日志",
            gate.status == "ready" and not journal_logs(root)
            and not tmp_files(src),
            "%s/%s tmp=%s logs=%s" % (
                gate.status, gate.reason, [p.name for p in tmp_files(src)],
                journal_logs(root)))
    if gate.library:
        gate.library.close()
    lib2 = Library(root)
    ok = True
    for i in range(8):
        dst = src / f"f{(i + 1) % 8:03d}.jpg"
        row = lib2.conn.execute(
            "SELECT path FROM photos WHERE id=?", (cyc["pids"][i],)).fetchone()
        if not dst.is_file() or dst.read_bytes() != cyc["bytes"][i] \
                or row["path"] != str(dst):
            ok = False
    rp = Path(cyc["raw"]["dst"])
    if not rp.is_file() or rp.read_bytes() != cyc["raw"]["bytes"]:
        ok = False
    c.check("R1-phase2-fail: B1 恢复后文件/RAW 配对/DB 三方一致", ok)
    r2 = __import__("app.core.db_reconcile", fromlist=["reconcile_ops_journal"]).reconcile_ops_journal(root)
    c.check("R1-phase2-fail: 重复恢复幂等", r2.get("converged") is True
            and r2.get("processed", 0) == 0)
    lib2.close()


def _run_crash_child(mode, root, ops, target):
    plan_path = Path(root).parent / ("crash_ops_%s.json" % mode)
    clean_ops = [{"src": o["src"], "dst": o["dst"], "pair": bool(o.get("pair")),
                  "photo_id": o.get("photo_id")} for o in ops]
    plan_path.write_text(json.dumps(clean_ops, ensure_ascii=False),
                         encoding="utf-8")
    code = r'''
import json, os, sys
sys.path.insert(0, r"%s")
from app.db import Library
from app.core import exporter, ops_journal as J
mode, root, plan_path, target = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
lib = Library(root)
ops = json.loads(open(plan_path, encoding="utf-8").read())
if mode == "phase1":
    orig = J.record_file_identity
    n = {"v": 0}
    def patched(root_, op, idx, path, field, **kw):
        r = orig(root_, op, idx, path, field, **kw)
        if field == "tmp_identity":
            n["v"] += 1
            if n["v"] >= target:
                os._exit(77)
        return r
    J.record_file_identity = patched
else:
    orig = J.rename_file_verified
    n = {"v": 0}
    def patched(root_, op, idx, src_path, dst_path, **kw):
        r = orig(root_, op, idx, src_path, dst_path, **kw)
        n["v"] += 1
        if n["v"] >= target:
            os._exit(77)
        return r
    J.rename_file_verified = patched
res = exporter.execute_plan(ops, action="rename", lib=lib)
os._exit(78)
''' % str(ROOT)
    p = subprocess.run([sys.executable, "-c", code, mode, str(root),
                        str(plan_path), str(target)],
                       capture_output=True, text=True, timeout=60)
    return p.returncode, p.stderr


def test_process_interrupt_and_b1_recovery(c):
    for mode, target in (("phase1", 3), ("phase2", 2)):
        root = mkroot(os.path.join(BASE, "r1_crash_" + mode), "lib")
        lib = Library(root)
        src = root.parent / "src"
        cyc = make_cycle(lib, src, 12, raw_pair=True)
        lib.close()
        rc, err = _run_crash_child(mode, root, cyc["ops"], target)
        c.check(f"R1-crash-{mode}: 子进程真实中断 (rc=77)",
                rc == 77, "rc=%s err=%s" % (rc, err[-300:]))
        logs = journal_logs(root)
        c.check(f"R1-crash-{mode}: 中断后保留 journal 与现场",
                len(logs) == 1, str(logs))
        if logs:
            jo = load_journal(root, logs[0])
            states = [e.get("state") for e in jo["entries"]]
            c.check(f"R1-crash-{mode}: journal 含未完成阶段状态",
                    any(st not in J.TERMINAL_ENTRY_STATES for st in states))
        P = S.lib_paths(root)
        P["forced"].write_bytes(b"forced-round5")
        gate, ui = run_gate(root)
        c.check(f"R1-crash-{mode}: B1 启动恢复完成全计划并删除日志",
                gate.status == "ready" and not journal_logs(root)
                and not tmp_files(src),
                "%s/%s tmp=%s logs=%s" % (
                    gate.status, gate.reason,
                    [p.name for p in tmp_files(src)], journal_logs(root)))
        if gate.library:
            gate.library.close()
        lib2 = Library(root)
        ok = True
        for i in range(12):
            dst = src / f"f{(i + 1) % 12:03d}.jpg"
            row = lib2.conn.execute(
                "SELECT path FROM photos WHERE id=?", (cyc["pids"][i],)).fetchone()
            if not dst.is_file() or dst.read_bytes() != cyc["bytes"][i] \
                    or row["path"] != str(dst) \
                    or not S.identity_equal(S.current_identity(dst),
                                            cyc["idents"][i]):
                ok = False
        rp = Path(cyc["raw"]["dst"])
        if not rp.is_file() or rp.read_bytes() != cyc["raw"]["bytes"] \
                or not S.identity_equal(S.current_identity(rp),
                                        cyc["raw"]["ident"]):
            ok = False
        c.check(f"R1-crash-{mode}: 文件内容/身份、DB、RAW 配对三方一致", ok)
        r2 = __import__("app.core.db_reconcile", fromlist=["reconcile_ops_journal"]).reconcile_ops_journal(root)
        c.check(f"R1-crash-{mode}: 重复恢复幂等", r2.get("converged") is True
                and r2.get("processed", 0) == 0)
        lib2.close()


# ======================= R2 =======================
def make_simple_plan(lib, src: Path, n=2, raw_pair=False):
    src.mkdir(parents=True, exist_ok=True)
    ops = []
    pids = []
    for i in range(n):
        p = src / f"old{i}.jpg"
        p.write_bytes(b"R2-MAIN-%d" % i + bytes([i * 11 + 3]) * 40)
        pid = add_photo(lib, p)
        pids.append(pid)
        ops.append({"src": str(p), "dst": str(src / f"new{i}.jpg"),
                    "pair": False, "photo_id": pid})
    raw = None
    if raw_pair:
        rp = src / "old0.ARW"
        rp.write_bytes(b"R2-RAW-PAIR")
        raw = {"src": str(rp), "dst": str(src / "new0.ARW"),
               "pair": True, "photo_id": None}
        ops.append(raw)
    return {"ops": ops, "pids": pids, "raw": raw}


def test_db_missing_row_hash_oldpath(c):
    # 1) DB 缺行
    root = mkroot(os.path.join(BASE, "r2_missing"), "lib")
    lib = Library(root)
    src = root.parent / "src"
    pl = make_simple_plan(lib, src, 2, raw_pair=True)
    res = exporter.execute_plan(pl["ops"], action="rename", lib=lib)
    lib.conn.execute("DELETE FROM photos WHERE id=?", (pl["pids"][1],))
    lib.conn.commit()
    det = exporter.apply_rename_to_db_detailed(lib, res["done"])
    c.check("R2-missing-row: detailed 明确失败且不完整成功",
            det["ok"] is False and det["db_updated"] != det["expected_db_updates"]
            and any(f.get("stage") == "db" and "missing" in f["error"].lower()
                    for f in det["failed"]),
            str(det["failed"]))
    logs_missing = journal_logs(root)
    entries_missing = (load_journal(root, logs_missing[0])["entries"]
                       if logs_missing else [])
    photo_ent = next((e for e in entries_missing
                      if e.get("photo_id") == pl["pids"][1]), None)
    c.check("R2-missing-row: 未完成 journal 保留且失败照片 entry 未标 done",
            len(logs_missing) == 1 and photo_ent is not None
            and photo_ent.get("state") != "done")
    lib.close()

    # 2) hash 不匹配
    root = mkroot(os.path.join(BASE, "r2_hash"), "lib")
    lib = Library(root)
    src = root.parent / "src"
    pl = make_simple_plan(lib, src, 1)
    res = exporter.execute_plan(pl["ops"], action="rename", lib=lib)
    lib.conn.execute("UPDATE photos SET file_hash=? WHERE id=?",
                     ("f" * 64, pl["pids"][0]))
    lib.conn.commit()
    det = exporter.apply_rename_to_db_detailed(lib, res["done"])
    row = lib.conn.execute(
        "SELECT path FROM photos WHERE id=?", (pl["pids"][0],)).fetchone()
    c.check("R2-hash-mismatch: 明确 DB 失败、DB path 不变、journal 保留",
            det["ok"] is False and det["db_updated"] == 0
            and row["path"] == str(src / "old0.jpg")
            and any("hash mismatch" in f["error"] for f in det["failed"])
            and len(journal_logs(root)) == 1,
            str(det["failed"]))
    lib.close()

    # 3) 旧路径不匹配
    root = mkroot(os.path.join(BASE, "r2_oldpath"), "lib")
    lib = Library(root)
    src = root.parent / "src"
    pl = make_simple_plan(lib, src, 2)
    res = exporter.execute_plan(pl["ops"], action="rename", lib=lib)
    lib.conn.execute("UPDATE photos SET path=? WHERE id=?",
                     ("X:/external/other.jpg", pl["pids"][1]))
    lib.conn.commit()
    det = exporter.apply_rename_to_db_detailed(lib, res["done"])
    paths = {r["id"]: r["path"] for r in lib.conn.execute(
        "SELECT id,path FROM photos")}
    c.check("R2-oldpath-mismatch: 事务回滚 db_updated=0、旧 path 不被覆盖、日志保留",
            det["ok"] is False and det["db_updated"] == 0
            and paths[pl["pids"][0]] == str(src / "old0.jpg")
            and paths[pl["pids"][1]] == "X:/external/other.jpg"
            and len(journal_logs(root)) == 1,
            str(det["failed"]))
    lib.close()


def test_db_transaction_rollback(c):
    root = mkroot(os.path.join(BASE, "r2_rollback"), "lib")
    lib = Library(root)
    src = root.parent / "src"
    pl = make_simple_plan(lib, src, 2)
    res = exporter.execute_plan(pl["ops"], action="rename", lib=lib)
    pid2 = pl["pids"][1]
    lib.conn.execute(
        "CREATE TRIGGER fail_final BEFORE UPDATE OF path ON photos "
        "WHEN NEW.id=%d AND NEW.path NOT LIKE '%%__bt_db_%%' "
        "BEGIN SELECT RAISE(ABORT, 'injected final update'); END" % pid2)
    lib.conn.commit()
    det = exporter.apply_rename_to_db_detailed(lib, res["done"])
    lib.conn.execute("DROP TRIGGER fail_final")
    lib.conn.commit()
    paths = {r["id"]: r["path"] for r in lib.conn.execute(
        "SELECT id,path FROM photos")}
    c.check("R2-tx-rollback: 第二条最终更新失败→全批 rollback、db_updated=0",
            det["ok"] is False and det["db_updated"] == 0
            and paths[pl["pids"][0]] == str(src / "old0.jpg")
            and paths[pl["pids"][1]] == str(src / "old1.jpg")
            and len(journal_logs(root)) == 1,
            str(det["failed"]))
    # 故障消除后 B1 恢复可幂等完成（文件已在 dst）
    lib.close()
    P = S.lib_paths(root)
    P["forced"].write_bytes(b"forced-round5")
    gate, ui = run_gate(root)
    c.check("R2-tx-rollback: B1 恢复更新 DB 并清理日志",
            gate.status == "ready" and not journal_logs(root),
            "%s/%s" % (gate.status, gate.reason))
    if gate.library:
        gate.library.close()
    lib2 = Library(root)
    paths2 = {r["id"]: r["path"] for r in lib2.conn.execute(
        "SELECT id,path FROM photos")}
    c.check("R2-tx-rollback: B1 恢复后 DB path 指向新名",
            paths2[pl["pids"][0]] == str(src / "new0.jpg")
            and paths2[pl["pids"][1]] == str(src / "new1.jpg"))
    r2 = __import__("app.core.db_reconcile", fromlist=["reconcile_ops_journal"]).reconcile_ops_journal(root)
    c.check("R2-tx-rollback: 重复恢复幂等", r2.get("converged") is True
            and r2.get("processed", 0) == 0)
    lib2.close()


def test_journal_failures_and_recovery(c):
    for fail_where in ("save", "finish", "delete"):
        root = mkroot(os.path.join(BASE, "r2_j_" + fail_where), "lib")
        lib = Library(root)
        src = root.parent / "src"
        pl = make_simple_plan(lib, src, 1, raw_pair=True)
        res = exporter.execute_plan(pl["ops"], action="rename", lib=lib)
        orig = getattr(J, {"save": "save_operation",
                           "finish": "finish_operation",
                           "delete": "delete_completed_journal"}[fail_where])

        def fail(*a, _orig=orig, **kw):
            raise J.JournalError("injected journal %s failure" % fail_where)
        setattr(J, {"save": "save_operation",
                    "finish": "finish_operation",
                    "delete": "delete_completed_journal"}[fail_where], fail)
        try:
            det = exporter.apply_rename_to_db_detailed(lib, res["done"])
        finally:
            setattr(J, {"save": "save_operation",
                        "finish": "finish_operation",
                        "delete": "delete_completed_journal"}[fail_where], orig)
        row = lib.conn.execute(
            "SELECT path FROM photos WHERE id=?", (pl["pids"][0],)).fetchone()
        c.check(f"R2-journal-{fail_where}: DB 已提交但 detailed 不报告完整成功",
                det["ok"] is False and det["db_updated"] == 1
                and row["path"] == str(src / "new0.jpg")
                and any(f.get("stage") == "journal" for f in det["failed"])
                and len(journal_logs(root)) == 1,
                str(det["failed"]))
        lib.close()
        P = S.lib_paths(root)
        P["forced"].write_bytes(b"forced-round5")
        gate, ui = run_gate(root)
        c.check(f"R2-journal-{fail_where}: B1 恢复幂等完成并清理日志",
                gate.status == "ready" and not journal_logs(root),
                "%s/%s logs=%s" % (gate.status, gate.reason, journal_logs(root)))
        if gate.library:
            gate.library.close()
        lib2 = Library(root)
        r2 = __import__("app.core.db_reconcile", fromlist=["reconcile_ops_journal"]).reconcile_ops_journal(root)
        c.check(f"R2-journal-{fail_where}: 重复恢复 processed=0",
                r2.get("converged") is True and r2.get("processed", 0) == 0)
        lib2.close()


def test_journal_context_missing_and_legacy_int_api(c):
    root = mkroot(os.path.join(BASE, "r2_ctx"), "lib")
    lib = Library(root)
    src = root.parent / "src"
    pl = make_simple_plan(lib, src, 1)
    res = exporter.execute_plan(pl["ops"], action="rename", lib=lib)
    real_op = dict(res["done"][0])
    real_ctx = dict(real_op["_journal"])
    old_path = str(src / "old0.jpg")

    def row_path():
        return lib.conn.execute(
            "SELECT path FROM photos WHERE id=?",
            (pl["pids"][0],)).fetchone()["path"]

    def check_ctx_fail(label, bad_op, expect_err=""):
        det = exporter.apply_rename_to_db_detailed(lib, [bad_op])
        ctx_failed = [f for f in det.get("failed", [])
                      if f.get("stage") == "context"]
        c.check(f"R2-context-{label}: fail closed、不更新 DB、不报告成功",
                det["ok"] is False and det["db_updated"] == 0
                and det.get("done") == [] and row_path() == old_path
                and bool(ctx_failed)
                and (not expect_err
                     or expect_err in ctx_failed[0].get("error", "")),
                str(det.get("failed")))
        c.check(f"R2-context-{label}: 原 journal 保留",
                len(journal_logs(root)) == 1)

    # 真正删除 _journal 字段（不是用不存在的 op_id 代替）
    op_no_ctx = dict(real_op)
    op_no_ctx.pop("_journal", None)
    c.check("R2-context-deleted: _journal 字段已真正删除",
            "_journal" not in op_no_ctx)
    check_ctx_fail("deleted", op_no_ctx, "journal context missing")

    for drop, err in (("root", "missing/invalid root"),
                      ("op_id", "missing/invalid op_id"),
                      ("idx", "missing/invalid idx")):
        ctx = dict(real_ctx)
        ctx.pop(drop, None)
        bad = dict(real_op)
        bad["_journal"] = ctx
        check_ctx_fail(f"missing-{drop}", bad, err)

    bad = dict(real_op)
    bad["_journal"] = dict(real_ctx, op_id="no-such-journal")
    check_ctx_fail("no-journal", bad, "journal")

    bad = dict(real_op)
    bad["_journal"] = dict(real_ctx, idx=99)
    check_ctx_fail("no-entry", bad, "entry missing")

    # 真实 journal 仍可恢复；旧整数 API 兼容返回 db_updated
    det2 = exporter.apply_rename_to_db_detailed(lib, res["done"])
    c.check("R2-context: 原 journal 正常结算后整数包装兼容",
            det2["ok"] is True and det2["db_updated"] == 1
            and det2["journal_groups_completed"] == 1
            and row_path() == str(src / "new0.jpg"))
    # 旧 API：无 lib/root 的 legacy execute_plan + 整数 apply
    root2 = mkroot(os.path.join(BASE, "r2_legacy"), "lib")
    lib2 = Library(root2)
    src2 = root2.parent / "src"
    pl2 = make_simple_plan(lib2, src2, 2)
    res2 = exporter.execute_plan(pl2["ops"], action="rename")
    n = exporter.apply_rename_to_db(lib2, res2["done"])
    c.check("R2-legacy-int-api: 无 journal 路径整数返回兼容",
            isinstance(n, int) and n == 2
            and lib2.conn.execute(
                "SELECT path FROM photos WHERE id=?",
                (pl2["pids"][0],)).fetchone()["path"] == str(src2 / "new0.jpg"))
    # 旧兼容路径也可走 detailed（auto 无 journal -> legacy 行为）
    root3 = mkroot(os.path.join(BASE, "r2_legacy_detailed"), "lib")
    lib3 = Library(root3)
    src3 = root3.parent / "src"
    pl3 = make_simple_plan(lib3, src3, 1)
    res3 = exporter.execute_plan(pl3["ops"], action="rename")
    det3 = exporter.apply_rename_to_db_detailed(lib3, res3["done"])
    c.check("R2-legacy-detailed: 无 journal 旧兼容路径 auto 正常",
            det3["ok"] is True and det3["db_updated"] == 1
            and det3["journal_groups_completed"] == 0
            and lib3.conn.execute(
                "SELECT path FROM photos WHERE id=?",
                (pl3["pids"][0],)).fetchone()["path"] == str(src3 / "new0.jpg"))
    lib.close()
    lib2.close()
    lib3.close()


def main():
    global BASE
    BASE = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(
        prefix="bt_r5_fix_")
    BASE = str(Path(BASE).resolve())
    if Path(BASE).exists():
        # 仅清理明确的测试专用子目录
        shutil.rmtree(BASE, ignore_errors=True)
    Path(BASE).mkdir(parents=True, exist_ok=True)
    c = Checker("R5_FIX")
    test_cross_batch_cycle_205(c)
    test_target_occupied_by_later_batch_source(c)
    test_phase1_partial_failure(c)
    test_phase1_before_move_failure(c)
    test_phase2_partial_failure(c)
    test_process_interrupt_and_b1_recovery(c)
    test_db_missing_row_hash_oldpath(c)
    test_db_transaction_rollback(c)
    test_journal_failures_and_recovery(c)
    test_journal_context_missing_and_legacy_int_api(c)
    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
