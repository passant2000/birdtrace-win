# -*- coding: utf-8 -*-
"""K: 历史孤立外键记录恢复（V12 §九 测试 K；§3.8.5）。"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _db_recovery_testkit import (Checker, StubUI, S, R, mkroot,  # noqa: E402
                                  make_valid_db)


class FakeLib:
    def __init__(self, root):
        self.root = Path(root)
        self._settings = {}

    def get_setting(self, key, default=""):
        return self._settings.get(key, default)

    def set_setting(self, key, value):
        self._settings[key] = value


def build_old_library_with_orphans(root, orphans_photo=2, orphans_species=1):
    """旧库 L（带历史孤立外键记录）+ 有效备份 B + 把 L 弄坏（结构损坏证据）。"""
    P = S.lib_paths(root)
    L = P["db"]
    make_valid_db(L, rows=5, orphans_photo=orphans_photo,
                  orphans_species=orphans_species)
    bdir = root / "backups"
    bdir.mkdir(exist_ok=True)
    bp = bdir / "catalog-20261216-020202.db"
    shutil.copyfile(str(L), str(bp))
    # 破坏 L（截断 + 盖写中段）→ 明确结构损坏证据
    data = L.read_bytes()
    cut = max(1024, len(data) // 2)
    L.write_bytes(data[:cut])
    with open(str(L), "r+b") as f:
        f.seek(cut - 64)
        f.write(b"\xde\xad\xbe\xef" * 16)
    return L, bp


def table_digest(db):
    con = sqlite3.connect(str(db))
    try:
        out = {}
        for (t,) in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"):
            rows = con.execute('SELECT * FROM "%s" ORDER BY 1' % t).fetchall()
            out[t] = [tuple(r) for r in rows]
        return out
    finally:
        con.close()


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bt_verify_db_recovery_k")
    os.makedirs(base, exist_ok=True)
    c = Checker("K")

    # ---------------- 主场景：经 startup_gate 走完整启动（T3 失败→流程 C→C-B）----------------
    root = mkroot(base, "k_main")
    L, bp = build_old_library_with_orphans(root)
    brec = S.file_record(bp)
    fk_before_damage = None
    # 记录损坏前的基线（B 即其副本）
    fk_before_damage = S.fk_rows(bp)
    cls, detail = R._classify_db_readonly(L)
    c.check("K0 damaged library classified corrupt", cls == "corrupt",
            "%s / %s" % (cls, detail))
    c.check("K0 backup B has 3 historical FK orphans", len(fk_before_damage) == 3,
            "rows=%d" % len(fk_before_damage))

    sql_log = []
    orig_connect = sqlite3.connect

    def traced_connect(*a, **k):
        con = orig_connect(*a, **k)
        try:
            con.set_trace_callback(lambda sql: sql_log.append(sql))
        except Exception:
            pass
        return con
    sqlite3.connect = traced_connect
    ui_holder = {}

    def choose(ctx_):
        ui_holder["ctx"] = ctx_
        for cand in ctx_["candidates"]:
            if Path(cand["path"]).name == bp.name:
                return cand["path"]
        return None
    try:
        gate = R.startup_gate(root, ui=StubUI(on_choose=choose),
                              library_factory=lambda r: FakeLib(r))
    finally:
        sqlite3.connect = orig_connect

    c.check("K startup ready after C-B recovery", gate.status == "ready",
            "%s/%s" % (gate.status, gate.reason))
    # ① 候选列表：B 可选、标注历史外键异常 3 条
    ctx_ = ui_holder.get("ctx") or {}
    cands = ctx_.get("candidates") or []
    cand = next((x for x in cands if Path(x["path"]).name == bp.name), None)
    c.check("K1 candidate B selectable, fk_count=3 (历史外键异常 N 条)",
            cand is not None and cand["kind"] == "normal" and cand["fk_count"] == 3,
            "cand=%s" % (cand and {"kind": cand["kind"], "fk_count": cand["fk_count"]}))
    P = S.lib_paths(root)
    reps = sorted(p for p in (root / "recovery_reports").glob("*.json")
                  if not p.name.endswith("-baseline.json"))
    c.check("K2 recovery completed (report result=completed, not rollback)",
            len(reps) == 1
            and json.loads(reps[0].read_text(encoding="utf-8")).get("result") == "completed"
            and not list(root.glob("catalog.restore-failed-*")),
            "reports=%d" % len(reps))
    rep = json.loads(reps[0].read_text(encoding="utf-8")) if reps else {}
    rid = rep.get("recovery_id", "")
    c.check("K3 post-recovery quick_check ok", R._quick_check(P["db"]) == "ok")
    fk_after = S.fk_rows(P["db"])
    c.check("K4 fk_after == baseline (set equal), every orphan row kept",
            fk_after == fk_before_damage, "n=%d" % len(fk_after))
    # 具体孤立记录仍在
    con = sqlite3.connect(str(P["db"]))
    n_orph_p = con.execute("SELECT count(*) FROM records WHERE photo_id>=990000").fetchone()[0]
    n_orph_s = con.execute("SELECT count(*) FROM records WHERE species_code LIKE 'NOSUCH_%'").fetchone()[0]
    con.close()
    c.check("K4b orphan records still present (photo orphans=2, species orphans=1)",
            n_orph_p == 2 and n_orph_s == 1, "p=%d s=%d" % (n_orph_p, n_orph_s))
    # ⑤ 无删除/覆盖：与备份 B 逐表内容相等
    c.check("K5 all tables content == backup B (no rows deleted/overwritten)",
            table_digest(P["db"]) == table_digest(bp))
    # ⑥⑦ 报告内容与区分口径
    c.check("K6 report has baseline/after counts & rows detail; 0 new / 0 lost",
            rep.get("fk_baseline", {}).get("total") == 3
            and rep.get("fk_after", {}).get("total") == 3
            and rep.get("added") == [] and rep.get("missing") == []
            and rep.get("fk_baseline", {}).get("by_table_parent")
            == rep.get("fk_after", {}).get("by_table_parent")
            and rep.get("backup", {}).get("sha256") == brec["sha256"])
    c.check("K7 historical (fk_baseline) and new (added) are separate keys",
            "fk_baseline" in rep and "added" in rep and "missing" in rep
            and rep.get("history_orphan_note"))
    # ⑪ SQL 审计：全程无 DELETE/INSERT OR REPLACE 落到用户表
    bad_sql = [q for q in sql_log
               if any(k in q.upper() for k in ("DELETE", "INSERT OR REPLACE", "DROP ", "ALTER "))]
    c.check("K11 SQL audit: no DELETE / INSERT OR REPLACE / DROP / ALTER", not bad_sql,
            "bad=%s" % bad_sql[:3])

    # ---------------- ⑧ 区分能力变体：新库 fk 结果比基线多一行 ----------------
    def variant_root(name):
        rt = mkroot(base, name)
        Lx, bpx = build_old_library_with_orphans(rt)
        return rt, Lx, bpx

    def hook_fk(root_, extra=None, drop=0):
        orig_fk = S.fk_rows

        def fake(db_path):
            rows = orig_fk(db_path)
            try:
                same = os.path.normcase(os.path.abspath(str(db_path))) == os.path.normcase(
                    os.path.abspath(str(root_ / "catalog.db")))
            except Exception:
                same = False
            if same:
                if extra is not None:
                    rows = sorted(rows + [extra])
                if drop:
                    rows = rows[:-drop]
            return rows
        return orig_fk, fake

    root2, L2, bp2 = variant_root("k_added")
    ui2 = StubUI(on_choose=lambda ctx_: (ctx_["candidates"] or [{}])[0].get("path"))
    orig_fk, fake = hook_fk(root2, extra=["records", 999999, "photos", 0])
    S.fk_rows = fake
    try:
        r = R._cb_flow(root2, ui=ui2)
    finally:
        S.fk_rows = orig_fk
    m2 = R.read_marker(root2)
    c.check("K8 added anomaly hook -> needs_user fk_differs_from_baseline, no rollback",
            r == "blocked" and m2 is not None and m2["stage"] == "needs_user"
            and (m2["results"].get("needs_user") or {}).get("reason") == "fk_differs_from_baseline"
            and (m2["results"].get("needs_user") or {}).get("resume_stage") == "validating",
            "r=%s stage=%s" % (r, m2 and m2["stage"]))
    c.check("K8 no records deleted; D/archives intact; no report written",
            table_digest(root2 / "catalog.db") == table_digest(bp2)
            and all(S.archive_paths(root2, m2["recovery_id"])[p].exists()
                    for p in ("db", "wal", "shm"))
            and not list(root2.glob("catalog.restore-failed-*"))
            and len([p for p in (root2 / "recovery_reports").glob("*.json")
                     if not p.name.endswith("-baseline.json")]) == 0)
    c.check("K8 diff details recorded (added 1)",
            len((m2["results"].get("fk_diff") or {}).get("added") or []) == 1)

    # ---------------- ⑨ 反向变体：基线里的行消失 ----------------
    root3, L3, bp3 = variant_root("k_lost")
    ui3 = StubUI(on_choose=lambda ctx_: (ctx_["candidates"] or [{}])[0].get("path"))
    orig_fk, fake = hook_fk(root3, drop=1)
    S.fk_rows = fake
    try:
        r3 = R._cb_flow(root3, ui=ui3)
    finally:
        S.fk_rows = orig_fk
    m3 = R.read_marker(root3)
    c.check("K9 missing-row hook -> needs_user fk_differs_from_baseline",
            r3 == "blocked" and m3 is not None and m3["stage"] == "needs_user"
            and (m3["results"].get("needs_user") or {}).get("reason") == "fk_differs_from_baseline"
            and len((m3["results"].get("fk_diff") or {}).get("missing") or []) == 1,
            "r=%s reason=%s" % (r3, m3 and (m3["results"].get("needs_user") or {}).get("reason")))

    # ---------------- ⑩ 结构损坏的备份不出现在可恢复候选 ----------------
    root4, L4, bp4 = variant_root("k_badbackup")
    bad = root4 / "backups" / "catalog-20261216-030303.db"
    bad.write_bytes(b"this-is-not-a-sqlite-database" * 100)
    cands4 = R.scan_backup_candidates(root4 / "backups")
    names = [Path(x["path"]).name for x in cands4]
    invalid = getattr(R.scan_backup_candidates, "invalid", [])
    c.check("K10 corrupt backup excluded from candidates (invalid listed)",
            bp4.name in names and bad.name not in names
            and any(Path(x["path"]).name == bad.name for x in invalid),
            "cands=%s invalid=%s" % (names, [Path(x["path"]).name for x in invalid]))
    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
