# -*- coding: utf-8 -*-
"""I: 恢复标记写入失败及持久化边界（V12 §九 测试 I；§3.8.4-A / §3.8.6）。

(1)-(5) planned 标记落定前失败（权限 / 磁盘满 / 写错 / fsync 错 / 原子落定错）
  → 不写 planned、不开始任何 DB 文件操作、无半截正式名；
(6) 恢复开始后状态更新失败 → 立即停止、现场不动；下次启动按时机 B 补记走完；
(7) 进程崩溃模型下的原子替换实测（调用 tools/precheck/p3_atomic_replace_crash.py 全量复跑；
    只证明 F1，不外推 F2/F3）。
"""
from __future__ import annotations

import errno
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import (Checker, StubUI, S, R, base_marker,  # noqa: E402
                                  copy_backup_to_d, make_backup, make_baseline,
                                  make_original_group, mkroot, new_rid,
                                  place_archives, run_recover)

HERE = os.path.dirname(os.path.abspath(__file__))
PRECHECK_P3 = os.path.join(HERE, "precheck", "p3_atomic_replace_crash.py")


def fresh_cb_root(base, name):
    root = mkroot(base, name)
    make_original_group(root)
    bp, brec = make_backup(root)
    return root, bp, brec


def choose_ui():
    return StubUI(on_choose=lambda ctx: (ctx.get("candidates") or [{}])[0].get("path"))


def snapshot_db(root):
    P = S.lib_paths(root)
    return {k: S.file_record(P[k]) for k in ("db", "wal", "shm")}


def check_cb_clean(c, root, label, before_db, bp, brec, ui):
    P = S.lib_paths(root)
    c.check("%s: flow blocked at C-B (stay C-B), explicit error surfaced" % label,
            ui.blocked and ui.blocked[-1].get("kind") == "cb_baseline_write_failed"
            and bool(ui.blocked[-1].get("message")),
            str(ui.blocked[-1] if ui.blocked else None)[:120])
    c.check("%s: no planned marker; no official baseline file" % label,
            not P["marker"].exists()
            and not list((root / "recovery_reports").glob("*-baseline.json"))
            if (root / "recovery_reports").is_dir() else (not P["marker"].exists()))
    c.check("%s: no DB file operation started (D/W unchanged; SHM existence same)" % label,
            S.record_matches(P["db"], before_db["db"])
            and S.record_matches(P["wal"], before_db["wal"])
            and S.existence_matches(P["shm"], before_db["shm"]))
    c.check("%s: no catalog.corrupt-* / catalog.restoring-* created" % label,
            not any(n.startswith(("catalog.corrupt-", "catalog.restoring-"))
                    for n in os.listdir(str(root))))
    c.check("%s: backup untouched" % label, S.sha256_file(bp) == brec["sha256"])
    # ⑤ 下次启动 T0 读不到标记 → 回到普通流程，不残留错误状态
    oc = R.recover_on_startup(root, ui=StubUI())
    c.check("%s: next start T0 sees no marker -> normal flow" % label,
            oc.status == "no_marker", oc.status)


def main():
    skip_p3 = "--skip-p3" in sys.argv
    base = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_db_recovery_i")
    os.makedirs(base, exist_ok=True)
    c = Checker("I")

    # ============ Phase A: planned 标记落定前的五种失败 ============
    # (1) 权限拒绝（库目录 recovery_reports 只读，真实 ACL）
    root, bp, brec = fresh_cb_root(base, "i_perm")
    rd = root / "recovery_reports"
    rd.mkdir()
    r = subprocess.run(["icacls", str(rd), "/deny", "*S-1-1-0:(WD,AD)"],
                       capture_output=True)
    before = snapshot_db(root)
    ui = choose_ui()
    try:
        res = R._cb_flow(root, ui=ui)
    finally:
        subprocess.run(["icacls", str(rd), "/remove:d", "*S-1-1-0"],
                       capture_output=True)
    c.check("I(1) read-only dir: _cb_flow blocked", res == "blocked", res)
    check_cb_clean(c, root, "I(1) permission", before, bp, brec, ui)

    # (2) 磁盘满 ENOSPC（mock 写入抛 ENOSPC）
    root, bp, brec = fresh_cb_root(base, "i_enospc")
    before = snapshot_db(root)
    orig_w = S._fsync_write

    def enospc_write(path, data):
        raise OSError(errno.ENOSPC, "No space left on device")
    S._fsync_write = enospc_write
    ui = choose_ui()
    try:
        res = R._cb_flow(root, ui=ui)
    finally:
        S._fsync_write = orig_w
    c.check("I(2) disk full ENOSPC: _cb_flow blocked", res == "blocked", res)
    check_cb_clean(c, root, "I(2) ENOSPC", before, bp, brec, ui)

    # (3) 临时文件写入失败（mock 写了一半抛 EIO → 需清理本次基线 tmp）
    root, bp, brec = fresh_cb_root(base, "i_write")
    before = snapshot_db(root)
    orig_w = S._fsync_write

    def partial_write(path, data):
        with open(str(path), "wb") as f:
            f.write(data[: max(1, len(data) // 2)])
            f.flush()
        raise OSError(errno.EIO, "Input/output error")
    S._fsync_write = partial_write
    ui = choose_ui()
    try:
        res = R._cb_flow(root, ui=ui)
    finally:
        S._fsync_write = orig_w
    c.check("I(3) write error mid-tmp: _cb_flow blocked", res == "blocked", res)
    check_cb_clean(c, root, "I(3) write", before, bp, brec, ui)
    if (root / "recovery_reports").is_dir():
        tmps = list((root / "recovery_reports").glob("*.tmp"))
        c.check("I(3) failed baseline tmp cleaned up", len(tmps) == 0,
                "tmps=%s" % [p.name for p in tmps])

    # (4) fsync 抛错
    root, bp, brec = fresh_cb_root(base, "i_fsync")
    before = snapshot_db(root)
    orig_fsync = os.fsync

    def bad_fsync(fd):
        raise OSError(errno.EIO, "Input/output error")
    os.fsync = bad_fsync
    ui = choose_ui()
    try:
        res = R._cb_flow(root, ui=ui)
    finally:
        os.fsync = orig_fsync
    c.check("I(4) fsync error: _cb_flow blocked", res == "blocked", res)
    check_cb_clean(c, root, "I(4) fsync", before, bp, brec, ui)

    # (5) 原子落定（os.rename）失败
    root, bp, brec = fresh_cb_root(base, "i_rename")
    before = snapshot_db(root)
    orig_rename = os.rename

    def bad_rename(a, b):
        raise OSError(errno.EIO, "rename failed (mock)")
    os.rename = bad_rename
    ui = choose_ui()
    try:
        res = R._cb_flow(root, ui=ui)
    finally:
        os.rename = orig_rename
    c.check("I(5) atomic rename error: _cb_flow blocked", res == "blocked", res)
    check_cb_clean(c, root, "I(5) rename", before, bp, brec, ui)

    # ============ Phase B (6): 恢复开始后状态更新失败 ============
    # B-1: archived 状态，第一次 os.replace（持久化 copying_backup）失败 → 立即停止
    root = mkroot(base, "i_state_a")
    rid = new_rid("i")
    orig = make_original_group(root)
    bp, brec = make_backup(root)
    fk = make_baseline(root, rid, bp, brec)
    place_archives(root, rid)
    R.write_marker_new(root, base_marker(root, rid, orig, brec, "archived",
                                         fk_baseline=fk))
    m_before = R.read_marker(root)
    orig_replace = os.replace
    calls = {"n": 0}

    def replace_fail_once(a, b):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError(errno.ENOSPC, "No space left on device")
        return orig_replace(a, b)
    os.replace = replace_fail_once
    try:
        oc = run_recover(root, ui=StubUI())
    finally:
        os.replace = orig_replace
    P = S.lib_paths(root)
    c.check("I(6a) state update failure -> immediately stopped (blocked/marker_write_failed)",
            oc.status == "blocked" and oc.reason == "marker_write_failed",
            "%s/%s" % (oc.status, oc.reason))
    c.check("I(6a) no advance & no rollback: marker stage still archived; no T; archives intact",
            R.read_marker(root)["stage"] == "archived"
            and not S.restoring_tmp_path(root, rid).exists()
            and all(S.archive_paths(root, rid)[p].exists() for p in ("db", "wal", "shm"))
            and not list(root.glob("catalog.restore-failed-*")))
    oc2 = run_recover(root, ui=StubUI())
    c.check("I(6a) next start continues (timing-B facts) -> completed",
            oc2.status == "completed"
            and S.sha256_file(P["db"]) == brec["sha256"]
            and not P["marker"].exists(), "%s/%s" % (oc2.status, oc2.reason))

    # B-2: 时机 B：T→D 落定已执行、new_db_installed 未持久化时 os.replace 失败
    root = mkroot(base, "i_state_b")
    rid = new_rid("i")
    orig = make_original_group(root)
    bp, brec = make_backup(root)
    fk = make_baseline(root, rid, bp, brec)
    place_archives(root, rid)
    tpath = S.restoring_tmp_path(root, rid)
    tpath.write_bytes(bp.read_bytes())
    ti = S.current_identity(tpath)
    R.write_marker_new(root, base_marker(root, rid, orig, brec, "backup_tmp_ready",
                                         fk_baseline=fk, tmp_identity=ti))
    calls2 = {"n": 0}

    def replace_fail2(a, b):
        calls2["n"] += 1
        if calls2["n"] == 1:
            raise OSError(errno.ENOSPC, "No space left on device")
        return orig_replace(a, b)
    os.replace = replace_fail2
    try:
        oc = run_recover(root, ui=StubUI())
    finally:
        os.replace = orig_replace
    P = S.lib_paths(root)
    c.check("I(6b) failure after landing (before persisting new_db_installed) -> blocked",
            oc.status == "blocked" and oc.reason == "marker_write_failed",
            "%s/%s" % (oc.status, oc.reason))
    c.check("I(6b) disk facts: D landed == backup; marker still backup_tmp_ready; T gone",
            S.sha256_file(P["db"]) == brec["sha256"] and not tpath.exists()
            and R.read_marker(root)["stage"] == "backup_tmp_ready")
    oc2 = run_recover(root, ui=StubUI())
    c.check("I(6b) next start (G13 timing-B) -> completed, no re-copy",
            oc2.status == "completed"
            and S.sha256_file(P["db"]) == brec["sha256"]
            and not P["marker"].exists(), "%s/%s" % (oc2.status, oc2.reason))

    # ============ Phase C (7): 进程崩溃模型下的原子替换实测（复跑 P-3 全量）============
    if skip_p3:
        print("[SKIP] I(7) P-3 rerun skipped by --skip-p3 (debug only)")
    elif os.path.isfile(PRECHECK_P3):
        wd = os.path.join(base, "p3_rerun")
        r = subprocess.run([sys.executable, PRECHECK_P3, "--workdir", wd,
                            "--iterations", "100"],
                           capture_output=True, text=True)
        tail = (r.stdout or "").strip().splitlines()[-3:]
        c.check("I(7) F1 atomic-replace crash injection re-run (P-3 script, 100/pt) -> PASS",
                r.returncode == 0 and any("P-3 RESULT: PASS" in ln for ln in tail),
                "rc=%s %s" % (r.returncode, tail))
        c.check("I(7) scope note: F1 only, NOT F2 OS crash / F3 power loss",
                "F2 OS crash and F3 power loss are NOT tested" in (r.stdout or ""))
    else:
        c.check("I(7) precheck/p3 script present", False, PRECHECK_P3)

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
