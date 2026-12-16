# -*- coding: utf-8 -*-
"""G: C-B 恢复逐阶段崩溃注入 (V12 §九 测试 G；§3.8.4-D 20 个注入点 + G9a)。

每个注入点：构造该点的真实磁盘布局（原件/存档/备份/tmp）+ 写对应 M →
以子进程 os._exit 模拟崩溃 → 「再次启动」调用 recover_on_startup 断言行为。
"""
from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import (Checker, StubUI, S, R, base_marker,  # noqa: E402
                                  copy_backup_to_d, make_backup, make_baseline,
                                  make_original_group, mkroot, new_rid,
                                  place_archives, restore_orig_name, run_recover)


def prepare(root):
    rid = new_rid("g")
    orig = make_original_group(root)
    bp, brec = make_backup(root)
    fk = make_baseline(root, rid, bp, brec)
    return rid, orig, bp, brec, fk


def _simulate_crash_subprocess():
    """以子进程 os._exit 表示「该点进程刚崩溃」，随后父进程重新启动。"""
    subprocess.run([sys.executable, "-c", "import os; os._exit(137)"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def setup_point(point, root, ctx):
    rid, orig, bp, brec, fk = ctx
    P = S.lib_paths(root)
    A = S.archive_paths(root, rid)
    tmp = S.restoring_tmp_path(root, rid)
    rf = S.restore_failed_paths(root, rid)

    def mk(stage, **kw):
        return base_marker(root, rid, orig, brec, stage, fk_baseline=fk, **kw)

    if point == "G1":
        m = mk("planned")
    elif point == "G2":
        m = mk("archiving_db")
    elif point == "G3":
        os.rename(P["db"], A["db"])
        m = mk("archiving_db")
    elif point == "G4":
        place_archives(root, rid, ("db",))
        m = mk("archiving_wal")
    elif point == "G5":
        place_archives(root, rid, ("db", "wal"))
        m = mk("archiving_wal")
    elif point == "G6":
        place_archives(root, rid, ("db", "wal"))
        m = mk("archiving_shm")
    elif point == "G7":
        place_archives(root, rid, ("db", "wal", "shm"))
        m = mk("archiving_shm")
    elif point == "G7b":
        place_archives(root, rid, ("db", "wal"))
        os.remove(P["shm"])            # S 不在且 S′ 也不在 → shm_absent 路径
        m = mk("archiving_shm")
    elif point == "G8":
        place_archives(root, rid)
        m = mk("archived")
    elif point == "G9":
        place_archives(root, rid)
        m = mk("copying_backup")
    elif point == "G9a":
        place_archives(root, rid)
        tmp.write_bytes(b"foreign-or-our-unrecorded-tmp-" + b"x" * 100)
        m = mk("copying_backup")
    elif point == "G10":
        place_archives(root, rid)
        data = bp.read_bytes()
        tmp.write_bytes(data[: len(data) // 2])
        ti = S.current_identity(tmp)
        m = mk("copying_backup", tmp_identity=ti)
    elif point == "G11":
        place_archives(root, rid)
        tmp.write_bytes(bp.read_bytes())
        ti = S.current_identity(tmp)
        m = mk("copying_backup", tmp_identity=ti)
    elif point == "G12":
        place_archives(root, rid)
        tmp.write_bytes(bp.read_bytes())
        ti = S.current_identity(tmp)
        m = mk("backup_tmp_ready", tmp_identity=ti)
    elif point == "G13":
        place_archives(root, rid)
        copy_backup_to_d(root, bp)
        m = mk("backup_tmp_ready", tmp_identity=None)
    elif point == "G13b":
        place_archives(root, rid)
        copy_backup_to_d(root, bp)
        tmp.write_bytes(bp.read_bytes())
        ti = S.current_identity(tmp)
        m = mk("backup_tmp_ready", tmp_identity=ti)
    elif point == "G14":
        place_archives(root, rid)
        copy_backup_to_d(root, bp)
        m = mk("new_db_installed")
    elif point == "G15":
        place_archives(root, rid)
        copy_backup_to_d(root, bp)
        m = mk("validating")
    elif point == "G16":
        place_archives(root, rid)
        copy_backup_to_d(root, bp)
        m = mk("validated")
    elif point == "G17":
        place_archives(root, rid)
        copy_backup_to_d(root, bp)
        m = mk("completed")
        S.write_recovery_report(root, m, result="completed")
    elif point == "G18":
        place_archives(root, rid)
        copy_backup_to_d(root, bp)
        m = mk("rollback", results={"rollback_ctx": {
            "failed_stage": "validating", "reason": "quick_check_failed: test"}})
    elif point == "G19":
        place_archives(root, rid)
        copy_backup_to_d(root, bp)
        os.rename(P["db"], rf["db"])          # 新库已改名留证
        restore_orig_name(root, rid, "shm")   # S′→S 已回退
        rf["tmp"].write_bytes(b"rf-tmp")
        m = mk("rollback", results={
            "rollback_ctx": {"failed_stage": "validating", "reason": "x"},
            "rollback_steps": ["db->restore-failed", "shm archive->original"]})
    elif point == "G20":
        place_archives(root, rid)
        restore_orig_name(root, rid, "shm")
        restore_orig_name(root, rid, "wal")
        restore_orig_name(root, rid, "db")
        rf["db"].write_bytes(bp.read_bytes())
        rf["tmp"].write_bytes(b"rf-tmp")
        m = mk("rollback", results={
            "rollback_ctx": {"failed_stage": "validating", "reason": "x"},
            "rollback_steps": ["all restored"]})
    elif point == "NEEDS_USER":
        m = mk("needs_user", results={"needs_user": {
            "reason": "test_reason", "message": "", "files": [],
            "resume_stage": "planned"}})
    elif point == "ROLLBACK_FAILED":
        m = mk("rollback_failed", results={"rollback_failed": {
            "reason": "test_rollback_fail", "files": ["x"]}})
    else:
        raise ValueError(point)
    R.write_marker_new(root, m)
    return m


def verify_completed(c, root, ctx, skip_archive=()):
    rid, orig, bp, brec, fk = ctx
    P = S.lib_paths(root)
    c.check("  D == backup sha", S.sha256_file(P["db"]) == brec["sha256"],
            S.sha256_file(P["db"])[:12])
    c.check("  quick_check ok", R._quick_check(P["db"]) == "ok")
    c.check("  marker deleted", not P["marker"].exists())
    c.check("  report written", S.report_file_path(root, rid).is_file())
    c.check("  baseline kept", (root / fk["file"]).is_file())
    c.check("  backup untouched", S.sha256_file(bp) == brec["sha256"])
    for part in ("db", "wal", "shm"):
        if part in skip_archive:
            continue
        c.check("  archive %s kept (not deleted)" % part,
                S.archive_paths(root, rid)[part].exists())


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_db_recovery")
    os.makedirs(base, exist_ok=True)
    c = Checker("G")
    main_points = ["G1", "G2", "G3", "G4", "G5", "G6", "G7", "G7b", "G8",
                   "G9", "G10", "G11", "G12", "G13", "G13b", "G14", "G15",
                   "G16", "G17"]
    for point in main_points:
        root = mkroot(base, "g_" + point)
        ctx = prepare(root)
        setup_point(point, root, ctx)
        _simulate_crash_subprocess()
        oc = run_recover(root, ui=StubUI())
        ok = c.check("%s outcome completed" % point, oc.status == "completed",
                     "status=%s reason=%s" % (oc.status, oc.reason))
        if ok:
            verify_completed(c, root, ctx,
                             skip_archive=("shm",) if point == "G7b" else ())

    # ---- G9a: 创建成功但身份未写入标记 → needs_user（不猜归属、不删 T）----
    root = mkroot(base, "g_G9a")
    ctx = prepare(root)
    setup_point("G9a", root, ctx)
    tmp = S.restoring_tmp_path(root, ctx[0])
    before = tmp.read_bytes()
    ui = StubUI()
    oc = run_recover(root, ui=ui)
    c.check("G9a outcome needs_user + reason tmp_identity_unrecorded",
            oc.status == "needs_user" and oc.reason == "tmp_identity_unrecorded",
            "%s/%s" % (oc.status, oc.reason))
    c.check("G9a T untouched (bytes unchanged)", tmp.exists() and tmp.read_bytes() == before)
    c.check("G9a marker kept (stage needs_user)",
            S.lib_paths(root)["marker"].exists()
            and R.read_marker(root)["stage"] == "needs_user")
    # G9a retry: 用户移走 T 后「重新检查」→ 回 G9 继续并完成
    def _fix_then_retry(ctx_):
        if ctx_.get("kind") == "needs_user" and tmp.exists():
            os.remove(str(tmp))
            return "retry"
        return "exit"
    ui2 = StubUI(on_block=_fix_then_retry)
    oc2 = run_recover(root, ui=ui2)
    c.check("G9a retry after user removes T -> completed",
            oc2.status == "completed", "%s/%s" % (oc2.status, oc2.reason))
    if oc2.status == "completed":
        verify_completed(c, root, ctx)

    # ---- G18/G19/G20: rollback ----
    for point in ("G18", "G19", "G20"):
        root = mkroot(base, "g_" + point)
        ctx = prepare(root)
        setup_point(point, root, ctx)
        _simulate_crash_subprocess()
        oc = run_recover(root, ui=StubUI())
        c.check("%s outcome rolled_back" % point, oc.status == "rolled_back",
                "status=%s reason=%s" % (oc.status, oc.reason))
        P = S.lib_paths(root)
        for part in ("db", "wal", "shm"):
            c.check("  %s restored to original bytes" % part,
                    S.record_matches(P[part], ctx[1][part]))
        c.check("  marker deleted", not P["marker"].exists())
        c.check("  restore-failed db kept", S.restore_failed_paths(root, ctx[0])["db"].exists())
        c.check("  archives gone",
                not any(S.archive_paths(root, ctx[0])[p].exists()
                        for p in ("db", "wal", "shm")))

    # ---- 非崩溃两行：needs_user / rollback_failed 无自动动作 ----
    for point in ("NEEDS_USER", "ROLLBACK_FAILED"):
        root = mkroot(base, "g_" + point)
        ctx = prepare(root)
        setup_point(point, root, ctx)
        ui = StubUI()
        oc = run_recover(root, ui=ui)
        exp = "needs_user" if point == "NEEDS_USER" else "rollback_failed"
        c.check("%s outcome %s (no auto action)" % (point, exp),
                oc.status == exp, "%s/%s" % (oc.status, oc.reason))
        P = S.lib_paths(root)
        c.check("  originals untouched", all(
            S.record_matches(P[part], ctx[1][part]) for part in ("db", "wal", "shm")))
        c.check("  marker kept", P["marker"].exists())
    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
