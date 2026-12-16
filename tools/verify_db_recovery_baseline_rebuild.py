# -*- coding: utf-8 -*-
"""N: 外键基线文件的持久化与重建（V12 §九 测试 N；§3.8.5 规则 2/2a/5/10）。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import (Checker, StubUI, S, R, base_marker,  # noqa: E402
                                  copy_backup_to_d, make_backup, make_baseline,
                                  make_original_group, mkroot, new_rid,
                                  place_archives, run_recover)

HERE = os.path.dirname(os.path.abspath(__file__))
CHILD = os.path.join(HERE, "_db_recovery_child_crash.py")


def prep(root, orphans_photo=2, orphans_species=1):
    rid = new_rid("n")
    orig = make_original_group(root)
    bp, brec = make_backup(root, orphans_photo=orphans_photo,
                           orphans_species=orphans_species)
    fk = make_baseline(root, rid, bp, brec)
    return rid, orig, bp, brec, fk


def build_validating_state(root, **kw):
    rid, orig, bp, brec, fk = prep(root, **kw)
    place_archives(root, rid)
    copy_backup_to_d(root, bp)
    m = base_marker(root, rid, orig, brec, "validating", fk_baseline=fk)
    R.write_marker_new(root, m)
    return rid, orig, bp, brec, fk, m


def _report_files(root):
    rd = Path(root) / "recovery_reports"
    if not rd.is_dir():
        return []
    return sorted(p for p in rd.glob("*.json") if not p.name.endswith("-baseline.json"))


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_db_recovery_n")
    os.makedirs(base, exist_ok=True)
    c = Checker("N")

    # ================= N1 正常生成与验证 =================
    root = mkroot(base, "n1")
    orig = make_original_group(root)            # corrupt original
    bp, brec = make_backup(root, orphans_photo=2, orphans_species=1)
    order = {}
    orig_wm = R.write_marker_new

    def wm_spy(root_, M):
        order["marker_called"] = True
        rid_ = M.get("recovery_id")
        order["baseline_exists_before_marker"] = (
            S.baseline_file_path(root_, rid_).is_file())
        names = os.listdir(str(root_))
        order["no_archives_before_marker"] = not any(
            n.startswith("catalog.corrupt-") or n.startswith("catalog.restoring-")
            for n in names)
        return orig_wm(root_, M)

    R.write_marker_new = wm_spy
    try:
        ui = StubUI(on_choose=lambda ctx: ctx["candidates"][0]["path"])
        r = R._cb_flow(root, ui=ui)
    finally:
        R.write_marker_new = orig_wm
    c.check("N1 C-B flow completed", r == "completed", r)
    c.check("N1 baseline file written BEFORE planned marker (order spy)",
            order.get("marker_called") is True
            and order.get("baseline_exists_before_marker") is True,
            order)
    c.check("N1 no catalog.corrupt-*/catalog.restoring-* at baseline land time",
            order.get("no_archives_before_marker") is True)
    reps = _report_files(root)
    c.check("N1 recovery report exists", len(reps) == 1)
    if reps:
        doc = json.loads(reps[0].read_text(encoding="utf-8"))
        rid = doc.get("recovery_id")
        bfile = S.baseline_file_path(root, rid)
        c.check("N1 baseline file exists", bfile.is_file())
        bdoc = json.loads(bfile.read_text(encoding="utf-8"))
        summ = S.fk_summary(bdoc.get("rows") or [])
        c.check("N1 baseline rows valid & match marker counts (total=%d)" % summ["total"],
                summ["total"] == 3
                and summ["total"] == doc["fk_baseline"]["total"]
                and summ["by_table_parent"] == doc["fk_baseline"]["by_table_parent"])
        c.check("N1 baseline backup sha matches report",
                bdoc["backup"]["sha256"] == doc["backup"]["sha256"] == brec["sha256"])
        c.check("N1 report fk_after == baseline; added/missing empty",
                doc["fk_after"]["total"] == 3
                and doc["fk_after"]["by_table_parent"] == doc["fk_baseline"]["by_table_parent"]
                and doc["added"] == [] and doc["missing"] == [])
        P = S.lib_paths(root)
        c.check("N1 D == backup; quick_check ok; marker deleted",
                S.sha256_file(P["db"]) == brec["sha256"]
                and R._quick_check(P["db"]) == "ok" and not P["marker"].exists())
        c.check("N1 historical orphan rows kept (no DELETE)",
                S.fk_rows(P["db"]) == bdoc["rows"])

    # ================= N2/N3/N4 崩溃注入（子进程 os._exit）=================
    def fresh_cb_root(name):
        rt = mkroot(base, name)
        make_original_group(rt)
        make_backup(rt, orphans_photo=2, orphans_species=1)
        return rt

    for mode, label in (("baseline_tmp_mid", "N2"),
                        ("baseline_before_rename", "N3"),
                        ("after_baseline_before_marker", "N4")):
        root = fresh_cb_root(label)
        P = S.lib_paths(root)
        before = {k: S.file_record(P[k]) for k in ("db", "wal", "shm")}
        r = subprocess.run([sys.executable, CHILD, str(root), mode])
        c.check("%s child crashed (exit=17)" % label, r.returncode == 17,
                "rc=%s" % r.returncode)
        c.check("%s no planned marker written" % label, not P["marker"].exists())
        c.check("%s no DB file operation started (D/W unchanged; SHM existence same)" % label,
                S.record_matches(P["db"], before["db"])
                and S.record_matches(P["wal"], before["wal"])
                and S.existence_matches(P["shm"], before["shm"]))
        c.check("%s no archives/restoring files created" % label,
                not any(n.startswith(("catalog.corrupt-", "catalog.restoring-"))
                        for n in os.listdir(str(root))))
        rd = Path(root) / "recovery_reports"
        baselines = sorted(rd.glob("*-baseline.json")) if rd.is_dir() else []
        if label in ("N2", "N3"):
            c.check("%s no official baseline file (only tmp possible)" % label,
                    len(baselines) == 0,
                    "files=%s" % [p.name for p in (sorted(rd.glob('*')) if rd.is_dir() else [])])
        else:
            c.check("%s orphan baseline file landed (old rid) and not deleted" % label,
                    len(baselines) == 1, "baselines=%s" % [p.name for p in baselines])
            old_sha = S.sha256_file(baselines[0]) if baselines else None
        # 重新走 T5b 能正常完成
        ui = StubUI(on_choose=lambda ctx: ctx["candidates"][0]["path"])
        r2 = R._cb_flow(root, ui=ui)
        c.check("%s re-run T5b completes" % label, r2 == "completed", r2)
        c.check("%s after re-run marker deleted & D valid" % label,
                not P["marker"].exists()
                and S.sha256_file(P["db"]) == S.file_record(
                    sorted((Path(root) / "backups").glob("catalog-*.db"))[0])["sha256"])
        if label == "N4":
            c.check("N4 orphan baseline file still untouched after re-run",
                    baselines[0].exists() and S.sha256_file(baselines[0]) == old_sha)

    # ================= N5 基线文件损坏后从 B 重建 =================
    root = mkroot(base, "n5")
    rid, orig, bp, brec, fk, m = build_validating_state(root)
    bfile = S.baseline_file_path(root, rid)
    bfile.write_text("{corrupted-json", encoding="utf-8")
    replaced = []
    orig_replace = os.replace

    def rec_replace(a, b):
        replaced.append(str(b))
        return orig_replace(a, b)
    os.replace = rec_replace
    try:
        oc = run_recover(root, ui=StubUI())
    finally:
        os.replace = orig_replace
    c.check("N5 corrupted baseline -> rebuilt & completed", oc.status == "completed",
            "%s/%s" % (oc.status, oc.reason))
    ok = False
    try:
        bdoc = json.loads(bfile.read_text(encoding="utf-8"))
        summ = S.fk_summary(bdoc.get("rows") or [])
        ok = (summ["total"] == fk["total"]
              and summ == {"total": fk["total"], "by_table_parent": fk["by_table_parent"],
                           "list_sha256": fk["list_sha256"]})
    except Exception:
        pass
    c.check("N5 rebuilt baseline file valid & equals M.fk_baseline", ok)
    c.check("N5 rebuild used os.replace on baseline path", str(bfile) in replaced,
            "replaced=%s" % [os.path.basename(x) for x in replaced])
    c.check("N5 report exists (rebuilt run finished)", len(_report_files(root)) == 1)

    # ================= N6 基线文件丢失后从 B 重建 =================
    root = mkroot(base, "n6")
    rid, orig, bp, brec, fk, m = build_validating_state(root)
    bfile = S.baseline_file_path(root, rid)
    os.remove(bfile)
    oc = run_recover(root, ui=StubUI())
    c.check("N6 missing baseline -> rebuilt & completed",
            oc.status == "completed" and bfile.is_file()
            and S.fk_summary(json.loads(bfile.read_text(encoding='utf-8'))["rows"]) == {
                "total": fk["total"], "by_table_parent": fk["by_table_parent"],
                "list_sha256": fk["list_sha256"]},
            "%s/%s" % (oc.status, oc.reason))

    # ================= N7 重建结果与 M 中 SHA-256 不一致 =================
    root = mkroot(base, "n7")
    rid, orig, bp, brec, fk, m = build_validating_state(root)
    bfile = S.baseline_file_path(root, rid)
    bfile.write_text("{corrupted-json", encoding="utf-8")
    fk_bad = dict(fk)
    fk_bad["list_sha256"] = "0" * 64
    m["fk_baseline"] = fk_bad
    R.persist_update(root, m, bump=False)
    stages = []
    orig_pu = R.persist_update

    def pu_spy(root_, M, **kw):
        stages.append(kw.get("stage"))
        return orig_pu(root_, M, **kw)
    R.persist_update = pu_spy
    try:
        oc = run_recover(root, ui=StubUI())
    finally:
        R.persist_update = orig_pu
    c.check("N7 rebuilt hash != M.fk_baseline -> needs_user baseline_unverifiable",
            oc.status == "needs_user" and oc.reason == "baseline_unverifiable",
            "%s/%s" % (oc.status, oc.reason))
    c.check("N7 never wrote validated/completed stage",
            "validated" not in stages and "completed" not in stages, "stages=%s" % stages)
    c.check("N7 no report file created", len(_report_files(root)) == 0)
    P = S.lib_paths(root)
    c.check("N7 scene intact (D/backup/archives present; baseline still corrupt)",
            P["db"].exists() and S.sha256_file(P["db"]) == brec["sha256"]
            and S.sha256_file(bp) == brec["sha256"]
            and bfile.read_text(encoding="utf-8") == "{corrupted-json"
            and all(S.archive_paths(root, rid)[p].exists()
                    for p in ("db", "wal", "shm"))
            and not list(root.glob("catalog.restore-failed-*")))
    c.check("N7 marker stage needs_user (resume validating)",
            P["marker"].exists() and R.read_marker(root)["stage"] == "needs_user"
            and R.read_marker(root)["results"]["needs_user"]["resume_stage"] == "validating")

    # ================= N8 备份 B 无法读取 / 无法重建 =================
    for label, action in (
            ("N8a B missing", lambda root_, bp_: os.remove(str(bp_))),
            ("N8b B bytes changed", lambda root_, bp_: open(str(bp_), "ab").write(b"x"))):
        root = mkroot(base, "n8" + label[-1])
        rid, orig, bp, brec, fk, m = build_validating_state(root)
        S.baseline_file_path(root, rid).write_text("{corrupted-json", encoding="utf-8")
        action(root, bp)
        stages = []
        R.persist_update = pu_spy
        try:
            oc = run_recover(root, ui=StubUI())
        finally:
            R.persist_update = orig_pu
        c.check("%s -> needs_user baseline_unverifiable" % label,
                oc.status == "needs_user" and oc.reason == "baseline_unverifiable",
                "%s/%s" % (oc.status, oc.reason))
        c.check("%s never validated/completed; no report; archives kept" % label,
                "validated" not in stages and "completed" not in stages
                and len(_report_files(root)) == 0
                and all(S.archive_paths(root, rid)[p].exists()
                        for p in ("db", "wal", "shm")))

    # ================= N9④ 恢复报告写失败 =================
    root = mkroot(base, "n9")
    rid, orig, bp, brec, fk, m = build_validating_state(root)
    m2 = base_marker(root, rid, orig, brec, "validated", fk_baseline=fk,
                     results={"quick_check": "ok", "fk_after": {
                         "total": fk["total"], "by_table_parent": fk["by_table_parent"]}})
    # 换到 validated 状态（等价 G16）
    R.persist_update(root, m, stage="validated")   # persist stage validated on same marker
    calls = {"n": 0}
    orig_wr = S.write_recovery_report

    def fail_report(*a, **k):
        calls["n"] += 1
        raise OSError(28, "No space left on device")
    S.write_recovery_report = fail_report
    try:
        oc = run_recover(root, ui=StubUI())
    finally:
        S.write_recovery_report = orig_wr
    P = S.lib_paths(root)
    c.check("N9 report write failure -> blocked, not completed (tries=%d)" % calls["n"],
            oc.status == "blocked" and oc.reason == "report_write_failed"
            and 1 <= calls["n"] <= 3, "%s/%s" % (oc.status, oc.reason))
    c.check("N9 report failure: M kept stage validated, D/archives/baseline kept",
            P["marker"].exists() and R.read_marker(root)["stage"] == "validated"
            and P["db"].exists() and S.baseline_file_path(root, rid).exists()
            and all(S.archive_paths(root, rid)[p].exists() for p in ("db", "wal", "shm"))
            and len(_report_files(root)) == 0)
    oc2 = run_recover(root, ui=StubUI())
    c.check("N9 retry after report-write fixed -> completed",
            oc2.status == "completed" and len(_report_files(root)) == 1
            and not P["marker"].exists(), "%s/%s" % (oc2.status, oc2.reason))

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
