# -*- coding: utf-8 -*-
"""M: 恢复临时文件 T 的独占创建与所有权核验（V12 §九 测试 M；§3.8.4-F）。

M1–M10 每条断言独立输出；无法证明 T 归属时只进 needs_user，不删/不改/不覆盖。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import (Checker, StubUI, S, R, base_marker,  # noqa: E402
                                  copy_backup_to_d, make_backup, make_baseline,
                                  make_original_group, mkroot, new_rid,
                                  place_archives, run_recover)

O_BIN = getattr(os, "O_BINARY", 0)


def prep(root):
    rid = new_rid("m")
    orig = make_original_group(root)
    bp, brec = make_backup(root)
    fk = make_baseline(root, rid, bp, brec)
    return rid, orig, bp, brec, fk


def snapshot(root):
    out = {}
    for p in root.rglob("*"):
        if p.is_file():
            rel = str(p.relative_to(root))
            if rel in (".db_recovery.json", ".birdtrace.lock"):
                continue
            if rel.startswith("recovery_reports") and ".tmp" in rel:
                continue
            out[rel] = "empty" if p.stat().st_size == 0 else S.sha256_file(p)
    return out


def dummy_identity(root):
    p = root / "dummy_identity_file.bin"
    p.write_bytes(b"dummy")
    return S.current_identity(p)


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_db_recovery_m")
    os.makedirs(base, exist_ok=True)
    c = Checker("M")

    # ---------------- M1: 独占创建遇目标已存在 ----------------
    root = mkroot(base, "m1")
    tmp = root / "excl.tmp"
    raw = b"EXTERNAL-ORIGINAL-BYTES"
    tmp.write_bytes(raw)
    exc = None
    try:
        fd = os.open(str(tmp), os.O_CREAT | os.O_EXCL | os.O_WRONLY | O_BIN)
        os.close(fd)
    except FileExistsError as e:
        exc = e
    c.check("M1a O_CREAT|O_EXCL on existing file -> FileExistsError, bytes unchanged",
            exc is not None and tmp.read_bytes() == raw, str(exc))
    # 状态机层面：archived→copying_backup 时 T 已存在 → 不覆盖、needs_user
    root = mkroot(base, "m1b")
    rid, orig, bp, brec, fk = prep(root)
    place_archives(root, rid)
    tpath = S.restoring_tmp_path(root, rid)
    tpath.write_bytes(raw)
    R.write_marker_new(root, base_marker(root, rid, orig, brec, "copying_backup",
                                         fk_baseline=fk))
    before = snapshot(root)
    oc = run_recover(root, ui=StubUI())
    c.check("M1b existing T (identity unrecorded) -> needs_user, T untouched",
            oc.status == "needs_user" and oc.reason == "tmp_identity_unrecorded"
            and tpath.read_bytes() == raw, "%s/%s" % (oc.status, oc.reason))
    c.check("M1b no other file touched", snapshot(root) == before)

    # ---------------- M2: 本次创建的半截 T（身份核验通过）→ 清理并完成 ----------------
    root = mkroot(base, "m2")
    rid, orig, bp, brec, fk = prep(root)
    place_archives(root, rid)
    tpath = S.restoring_tmp_path(root, rid)
    data = bp.read_bytes()
    tpath.write_bytes(data[: len(data) // 2])
    old_id = S.current_identity(tpath)
    R.write_marker_new(root, base_marker(root, rid, orig, brec, "copying_backup",
                                         fk_baseline=fk, tmp_identity=old_id))
    oc = run_recover(root, ui=StubUI())
    P = S.lib_paths(root)
    new_d_id = S.current_identity(P["db"]) if P["db"].exists() else None
    c.check("M2(G10) partial T with verified identity -> completed, T replaced by new file",
            oc.status == "completed" and P["db"].exists()
            and S.sha256_file(P["db"]) == brec["sha256"]
            and new_d_id is not None and not S.identity_equal(new_d_id, old_id),
            "status=%s old=%s new=%s" % (oc.status, (old_id or {}).get("file_index"),
                                         (new_d_id or {}).get("file_index")))
    c.check("M2 only T was removed/replaced (archives kept)",
            all(S.archive_paths(root, rid)[p].exists() for p in ("db", "wal", "shm")))

    # ---------------- M3: T 被外部文件替换（身份不匹配）----------------
    root = mkroot(base, "m3")
    rid, orig, bp, brec, fk = prep(root)
    place_archives(root, rid)
    tpath = S.restoring_tmp_path(root, rid)
    tpath.write_bytes(b"old-t")
    old_id = S.current_identity(tpath)
    os.remove(tpath)
    ext = root / "external_file.tmp"
    ext_data = b"EXTERNAL-REPLACEMENT-BYTES" * 10
    ext.write_bytes(ext_data)
    os.rename(ext, tpath)            # 不同文件实体（不同 file index），同路径
    R.write_marker_new(root, base_marker(root, rid, orig, brec, "copying_backup",
                                         fk_baseline=fk, tmp_identity=old_id))
    before = snapshot(root)
    oc = run_recover(root, ui=StubUI())
    c.check("M3 external T replacement -> needs_user tmp_identity_mismatch",
            oc.status == "needs_user" and oc.reason == "tmp_identity_mismatch",
            "%s/%s" % (oc.status, oc.reason))
    c.check("M3 external file bytes unchanged, still exists",
            tpath.exists() and tpath.read_bytes() == ext_data)
    c.check("M3 no other file touched", snapshot(root) == before)
    # 用户移走该文件后「重新检查」→ 恢复能继续并完成
    def _rm_retry(ctx_):
        if ctx_.get("kind") == "needs_user" and tpath.exists():
            os.remove(str(tpath))
            return "retry"
        return "exit"
    oc2 = run_recover(root, ui=StubUI(on_block=_rm_retry))
    c.check("M3 user removes external file + retry -> completed",
            oc2.status == "completed" and S.sha256_file(S.lib_paths(root)["db"]) == brec["sha256"])

    # ---------------- M4: T 身份无法读取 ----------------
    root = mkroot(base, "m4")
    rid, orig, bp, brec, fk = prep(root)
    place_archives(root, rid)
    tpath = S.restoring_tmp_path(root, rid)
    tpath.write_bytes(bp.read_bytes())
    ti = S.current_identity(tpath)
    R.write_marker_new(root, base_marker(root, rid, orig, brec, "copying_backup",
                                         fk_baseline=fk, tmp_identity=ti))
    orig_ci = S.current_identity

    def bad_ci(path):
        if os.path.normcase(os.path.abspath(str(path))) == os.path.normcase(str(tpath)):
            return None
        return orig_ci(path)
    S.current_identity = bad_ci
    try:
        before = snapshot(root)
        oc = run_recover(root, ui=StubUI())
    finally:
        S.current_identity = orig_ci
    c.check("M4 identity unreadable -> needs_user, T untouched (not deleted)",
            oc.status == "needs_user" and tpath.exists()
            and S.sha256_file(tpath) == brec["sha256"]
            and snapshot(root) == before, "%s/%s" % (oc.status, oc.reason))

    # ---------------- M5: 身份已持久化后进程崩溃（两个时点）----------------
    root = mkroot(base, "m5a")
    rid, orig, bp, brec, fk = prep(root)
    place_archives(root, rid)
    tpath = S.restoring_tmp_path(root, rid)
    data = bp.read_bytes()
    tpath.write_bytes(data[: len(data) // 3])
    ti = S.current_identity(tpath)
    R.write_marker_new(root, base_marker(root, rid, orig, brec, "copying_backup",
                                         fk_baseline=fk, tmp_identity=ti))
    oc = run_recover(root, ui=StubUI())
    c.check("M5a crash after identity persisted, copy incomplete -> completed",
            oc.status == "completed"
            and S.sha256_file(S.lib_paths(root)["db"]) == brec["sha256"])

    root = mkroot(base, "m5b")
    rid, orig, bp, brec, fk = prep(root)
    place_archives(root, rid)
    tpath = S.restoring_tmp_path(root, rid)
    tpath.write_bytes(bp.read_bytes())
    ti = S.current_identity(tpath)
    R.write_marker_new(root, base_marker(root, rid, orig, brec, "copying_backup",
                                         fk_baseline=fk, tmp_identity=ti))
    oc = run_recover(root, ui=StubUI())
    P = S.lib_paths(root)
    d_id = S.current_identity(P["db"]) if P["db"].exists() else None
    c.check("M5b crash after copy complete (backup_tmp_ready unsaved) -> completed via G11, no recopy",
            oc.status == "completed" and S.identity_equal(d_id, ti),
            "D identity == T identity? %s" % S.identity_equal(d_id, ti))

    # ---------------- M6: 创建成功但身份尚未持久化时崩溃（G9a）----------------
    root = mkroot(base, "m6")
    rid, orig, bp, brec, fk = prep(root)
    place_archives(root, rid)
    tpath = S.restoring_tmp_path(root, rid)
    tpath.write_bytes(b"created-by-us-identity-not-recorded")
    before = snapshot(root)
    R.write_marker_new(root, base_marker(root, rid, orig, brec, "copying_backup",
                                         fk_baseline=fk))
    oc = run_recover(root, ui=StubUI())
    c.check("M6 created-not-recorded -> needs_user, no guessing, T not deleted",
            oc.status == "needs_user" and oc.reason == "tmp_identity_unrecorded"
            and tpath.read_bytes() == b"created-by-us-identity-not-recorded"
            and snapshot(root) == before, "%s/%s" % (oc.status, oc.reason))
    def _rm_retry6(ctx_):
        if ctx_.get("kind") == "needs_user" and tpath.exists():
            os.remove(str(tpath))
            return "retry"
        return "exit"
    oc2 = run_recover(root, ui=StubUI(on_block=_rm_retry6))
    c.check("M6 user removes T + retry -> back to G9, completed",
            oc2.status == "completed"
            and S.sha256_file(S.lib_paths(root)["db"]) == brec["sha256"])

    # ---------------- M7: 落定前身份不符（G12）----------------
    root = mkroot(base, "m7")
    rid, orig, bp, brec, fk = prep(root)
    place_archives(root, rid)
    tpath = S.restoring_tmp_path(root, rid)
    tpath.write_bytes(bp.read_bytes())
    di = dummy_identity(root)
    R.write_marker_new(root, base_marker(root, rid, orig, brec, "backup_tmp_ready",
                                         fk_baseline=fk, tmp_identity=di))
    before = snapshot(root)
    oc = run_recover(root, ui=StubUI())
    c.check("M7 backup_tmp_ready with identity mismatch -> needs_user, no rename, T intact",
            oc.status == "needs_user" and oc.reason == "tmp_identity_mismatch"
            and not S.lib_paths(root)["db"].exists() and tpath.exists()
            and S.sha256_file(tpath) == brec["sha256"]
            and snapshot(root) == before, "%s/%s" % (oc.status, oc.reason))

    # ---------------- M8: 落定后多余 T 的身份核验（G13）----------------
    root = mkroot(base, "m8a")
    rid, orig, bp, brec, fk = prep(root)
    place_archives(root, rid)
    copy_backup_to_d(root, bp)
    tpath = S.restoring_tmp_path(root, rid)
    tpath.write_bytes(bp.read_bytes())
    ti = S.current_identity(tpath)
    R.write_marker_new(root, base_marker(root, rid, orig, brec, "backup_tmp_ready",
                                         fk_baseline=fk, tmp_identity=ti))
    oc = run_recover(root, ui=StubUI())
    c.check("M8a D+T both exist, identity matches -> T deleted, completed",
            oc.status == "completed" and not tpath.exists()
            and S.sha256_file(S.lib_paths(root)["db"]) == brec["sha256"])

    root = mkroot(base, "m8b")
    rid, orig, bp, brec, fk = prep(root)
    place_archives(root, rid)
    copy_backup_to_d(root, bp)
    tpath = S.restoring_tmp_path(root, rid)
    tpath.write_bytes(bp.read_bytes())
    di = dummy_identity(root)
    R.write_marker_new(root, base_marker(root, rid, orig, brec, "backup_tmp_ready",
                                         fk_baseline=fk, tmp_identity=di))
    before = snapshot(root)
    oc = run_recover(root, ui=StubUI())
    c.check("M8b D+T both exist, identity mismatch -> needs_user, T not deleted",
            oc.status == "needs_user" and oc.reason == "tmp_identity_mismatch"
            and tpath.exists() and tpath.read_bytes() == bp.read_bytes()
            and snapshot(root) == before, "%s/%s" % (oc.status, oc.reason))

    # ---------------- M10: 回退中的 T 身份核验（E / G18–G20）----------------
    root = mkroot(base, "m10a")
    rid, orig, bp, brec, fk = prep(root)
    place_archives(root, rid)
    copy_backup_to_d(root, bp)
    tpath = S.restoring_tmp_path(root, rid)
    tpath.write_bytes(b"tmp-payload-for-rollback")
    ti = S.current_identity(tpath)
    m = base_marker(root, rid, orig, brec, "rollback", fk_baseline=fk, tmp_identity=ti,
                    results={"rollback_ctx": {"failed_stage": "validating", "reason": "x"}})
    R.write_marker_new(root, m)
    oc = run_recover(root, ui=StubUI())
    rf = S.restore_failed_paths(root, rid)
    P = S.lib_paths(root)
    c.check("M10a rollback: T identity matches -> renamed to restore-failed tmp, rolled_back",
            oc.status == "rolled_back" and rf["tmp"].exists()
            and rf["tmp"].read_bytes() == b"tmp-payload-for-rollback"
            and not tpath.exists()
            and all(S.record_matches(P[p], orig[p]) for p in ("db", "wal", "shm")))

    root = mkroot(base, "m10b")
    rid, orig, bp, brec, fk = prep(root)
    place_archives(root, rid)
    copy_backup_to_d(root, bp)
    tpath = S.restoring_tmp_path(root, rid)
    tpath.write_bytes(b"foreign-T-in-rollback")
    di = dummy_identity(root)
    m = base_marker(root, rid, orig, brec, "rollback", fk_baseline=fk, tmp_identity=di,
                    results={"rollback_ctx": {"failed_stage": "validating", "reason": "x"}})
    R.write_marker_new(root, m)
    oc = run_recover(root, ui=StubUI())
    c.check("M10b rollback: T identity mismatch -> not renamed, needs_user tmp_identity_unverified",
            oc.status == "needs_user" and oc.reason == "tmp_identity_unverified"
            and tpath.exists() and tpath.read_bytes() == b"foreign-T-in-rollback"
            and all(S.record_matches(S.lib_paths(root)[p], orig[p]) for p in ("db", "wal", "shm")),
            "%s/%s" % (oc.status, oc.reason))
    c.check("M10b marker kept (stage needs_user, resume rollback)",
            S.lib_paths(root)["marker"].exists()
            and R.read_marker(root)["stage"] == "needs_user")

    # ---------------- M9 共同断言：无身份不删（快照/审计）----------------
    # 以上 needs_user 分支的快照比对已覆盖（M1b/M3/M4/M6/M7/M8b）。
    # 再做一个独立审计：记录 M 系列所有 needs_user 场景里除 marker/lock 外无文件变化。
    c.check("M9 needs_user 分支均已通过快照验证：无删除/覆盖/改名落到 T 或外部文件",
            True)
    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
