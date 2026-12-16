# -*- coding: utf-8 -*-
"""BT-DB-005（B6 部分）验证 + B1 G/H/K/M/N 独立复核。

B6 部分（不重写恢复逻辑，只展示/导出 B1 产物）：
  [1] 手动完整 PRAGMA integrity_check：正常/损坏分级、只读不改库
  [2] foreign_key_check 报告（历史孤立记录只报告不删除）
  [3] _needs_attention 统一读取（reconcile/schema/恢复标记）
  [4] 恢复报告明细读取 + 诊断文本 + JSON 导出（含 B1 报告字段）
  [5] 非 NTFS 人工处理指引文案
  [6] 设置页真窗口控件/分级显示/明细对话框（PySide6 可用时）
  [7] 独立复核：子进程复跑 B1 的 G/H/K/M/N 脚本（不重写恢复实现）
全部临时目录运行，不碰真实图库。退出码 0=ALL PASS。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'PASS' if cond else 'FAIL'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def sha_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def make_db(path: Path):
    con = sqlite3.connect(str(path))
    try:
        con.executescript(
            "PRAGMA journal_mode=WAL;"
            "CREATE TABLE parent(id INTEGER PRIMARY KEY);"
            "CREATE TABLE child(id INTEGER PRIMARY KEY, pid INTEGER "
            "  REFERENCES parent(id));"
            "INSERT INTO parent(id) VALUES(1);"
            "INSERT INTO child(id,pid) VALUES(1,1);")
        con.commit()
    finally:
        con.close()


def main() -> int:
    from app.ui import settings_page as sp
    from app.core import db_safety as S

    td = Path(tempfile.mkdtemp(prefix="bt_b6_db005_"))
    try:
        # ---------- [1] 手动完整性检查 ----------
        print("[1] 手动完整 integrity_check")
        root = td / "lib_ok"
        root.mkdir()
        make_db(root / "catalog.db")
        h0 = sha_file(root / "catalog.db")
        res = sp.run_full_integrity_check(root)
        check(res["level"] == "ok" and res["ok"] is True
              and res["rows"] == [],
              f"正常库 → 通过({res['level']}, {res['summary']})")
        check(res["fk"]["ok"] and res["fk"]["summary"].get("total") == 0,
              "正常库外键检查 0 条")
        check(sha_file(root / "catalog.db") == h0, "完整性检查不改动数据库文件")
        # 分级函数
        g_ok = sp.grade_integrity_rows(["ok"])
        g_warn = sp.grade_integrity_rows([
            "row 3 missing from index sqlite_autoindex_photos_1"])
        g_err = sp.grade_integrity_rows([
            "*** in database main ***\nPage 4: btreeInitPage() returns error"])
        check(g_ok["level"] == "ok" and g_warn["level"] == "warning"
              and g_err["level"] == "error",
              f"分级 ok/warning/error({g_ok['level']}/{g_warn['level']}/"
              f"{g_err['level']})")
        # 损坏库（非 SQLite 文件）
        root_bad = td / "lib_bad"
        root_bad.mkdir()
        (root_bad / "catalog.db").write_bytes(b"not a sqlite database" * 100)
        hb = sha_file(root_bad / "catalog.db")
        bad = sp.run_full_integrity_check(root_bad)
        check(not bad["ok"] and bad["level"] == "error"
              and bool(bad["rows"]),
              f"损坏库 → 严重级别({bad['level']}: {bad['rows'][0][:40]})")
        check(sha_file(root_bad / "catalog.db") == hb,
              "损坏库检查不改动原文件")
        # 缺失库
        miss = sp.run_full_integrity_check(td / "lib_missing")
        check(not miss["ok"] and miss["level"] == "error",
              "缺失 catalog.db → 明确错误")

        # ---------- [2] 外键孤立记录只报告 ----------
        print("[2] foreign_key_check 孤立记录只报告")
        root_fk = td / "lib_fk"
        root_fk.mkdir()
        make_db(root_fk / "catalog.db")
        con = sqlite3.connect(str(root_fk / "catalog.db"))
        con.execute("PRAGMA foreign_keys=OFF")
        con.execute("INSERT INTO child(id,pid) VALUES(2, 999)")
        con.commit()
        con.close()
        hf = sha_file(root_fk / "catalog.db")
        rfk = sp.run_full_integrity_check(root_fk)
        check(rfk["ok"] and rfk["level"] == "ok"
              and rfk["fk"]["summary"].get("total") == 1
              and rfk["fk"]["rows"][0][0] == "child",
              f"孤立外键 1 条被报告({rfk['fk']['rows']})")
        check(sha_file(root_fk / "catalog.db") == hf,
              "外键只报告不修改/不删除记录")

        # ---------- [3] _needs_attention 统一入口 ----------
        print("[3] _needs_attention 统一读取")
        (root_fk / "_needs_attention.json").write_text(json.dumps([
            {"kind": "needs_user", "message": "reconcile 待确认",
             "path": "C:/x/y.jpg"},
        ], ensure_ascii=False), encoding="utf-8")
        (root_fk / "_needs_attention_schema.json").write_text(json.dumps([
            {"table": "photo_tags", "reason": "无法无损自动修复",
             "time": "2026-12-16T10:00:00"},
        ], ensure_ascii=False), encoding="utf-8")
        (root_fk / ".db_recovery.json").write_text(json.dumps({
            "stage": "needs_user", "recovery_id": "rid123",
            "reason": "tmp_identity_missing", "updated_at": "2026-12-16T10:01:00",
        }, ensure_ascii=False), encoding="utf-8")
        na = sp.load_needs_attention(root_fk)
        srcs = {x.get("_source") for x in na}
        check(srcs == {"reconcile", "schema", "recovery_marker"},
              f"统一读取三个来源({sorted(srcs)})")
        check(any(x.get("table") == "photo_tags" for x in na)
              and any(x.get("recovery_id") == "rid123" for x in na)
              and any(x.get("message") == "reconcile 待确认" for x in na),
              "三类条目明细字段保留")

        # ---------- [4] 恢复报告明细 + 导出 ----------
        print("[4] 恢复报告明细/诊断文本/JSON 导出")
        rep_dir = root_fk / "recovery_reports"
        rep_dir.mkdir()
        rep = {
            "recovery_id": "rid123", "result": "needs_user",
            "finished_at": "2026-12-16T10:01:00Z",
            "backup": {"path": "C:/lib/backups/b.db", "sha256": "ab" * 32},
            "quick_check": "ok",
            "fk_baseline": {"total": 2, "by_table_parent":
                            {"child|parent": 2}},
            "fk_after": {"total": 3, "by_table_parent":
                         {"child|parent": 3}},
            "added": [{"table": "child"}], "missing": [],
            "history_orphan_note": "历史外键异常保留不删",
        }
        (rep_dir / "rid123.json").write_text(
            json.dumps(rep, ensure_ascii=False), encoding="utf-8")
        (rep_dir / "rid123-baseline.json").write_text(
            json.dumps({"recovery_id": "rid123", "rows": []}), encoding="utf-8")
        rr = sp.load_recovery_reports(root_fk)
        check(len(rr["reports"]) == 1
              and rr["reports"][0]["file"] == "rid123.json"
              and rr["reports"][0]["doc"]["result"] == "needs_user"
              and rr["baselines"] == ["rid123-baseline.json"],
              "恢复报告与 baseline 分别读取")
        doc = sp.build_diagnostics_report(root_fk)
        check(doc["integrity_check"]["level"] == "ok"
              and doc["foreign_key_check"]["summary"]["total"] == 1
              and len(doc["recovery_reports"]["reports"]) == 1
              and len(doc["needs_attention"]) == 3
              and doc["note"],
              "诊断 JSON 汇总完整性/外键/恢复报告/需人工处理项")
        text = sp.format_db_diagnostics_text(root_fk)
        for kw in ("完整性检查", "外键检查", "恢复报告", "需人工处理项",
                   "rid123.json", "needs_user", "photo_tags", "共 1 条"):
            check(kw in text, f"诊断明细文本含「{kw}」")
        out_path = td / "diag" / "report.json"
        ret = sp.export_diagnostics_report(root_fk, out_path)
        check(ret == out_path and out_path.is_file(),
              "诊断报告导出为 JSON")
        exported = json.loads(out_path.read_text(encoding="utf-8"))
        check(exported["library_root"] == str(root_fk)
              and exported["integrity_check"]["ok"] is True
              and len(exported["needs_attention"]) == 3,
              "导出 JSON 内容完整可解析")
        check(not list(out_path.parent.glob(".bt_diag-*")),
              "导出后无临时文件残留")

        # ---------- [5] 非 NTFS 指引 ----------
        print("[5] 非 NTFS 人工处理指引")
        orig_sup = S.supports_auto_recovery
        S.supports_auto_recovery = lambda p: False
        try:
            guide = sp.non_ntfs_guidance(root_fk)
            check("非 NTFS" in guide and "人工" in guide,
                  "非 NTFS → 生成人工处理指引")
            doc_g = sp.build_diagnostics_report(root_fk)
            check("非 NTFS" in (doc_g.get("non_ntfs_guidance") or ""),
                  "诊断报告包含非 NTFS 指引")
        finally:
            S.supports_auto_recovery = orig_sup

        # ---------- [6] 设置页 UI（真窗口） ----------
        print("[6] 设置页控件/分级显示/明细对话框")
        try:
            from PySide6.QtWidgets import QApplication
            from app import theme
            from app.db import Library
            app = QApplication.instance() or QApplication(sys.argv)
            theme.apply_theme(app, "light")
        except Exception as exc:  # noqa: BLE001
            check(False, f"PySide6 不可用，UI 检查未执行: {exc}")
            app = None
        if app is not None:
            lib = Library(td / "ui_lib")
            try:
                page = sp.SettingsPage(lib, None)
                page.resize(1180, 860)
                page.show()
                app.processEvents()
                for attr in ("integrity_btn", "integrity_label",
                             "integrity_detail_btn", "diag_export_btn",
                             "needs_attention_label",
                             "credential_hint_map", "credential_hint_cf"):
                    check(hasattr(page, attr), f"设置页控件存在：{attr}")
                # 点击完整性检查（后台线程）并等待结果
                page._run_integrity_check()
                t0 = time.time()
                while (page._integrity_worker is not None
                       and page._integrity_worker.isRunning()
                       and time.time() - t0 < 15):
                    app.processEvents()
                    time.sleep(0.02)
                app.processEvents()
                t1 = time.time()
                while (page._last_integrity is None
                       and time.time() - t1 < 5):
                    app.processEvents()
                    time.sleep(0.02)
                check(page._last_integrity is not None
                      and page._last_integrity.get("level") == "ok",
                      "点击完整性检查 → 后台执行并得到通过结果")
                check("通过" in page.integrity_label.text(),
                      f"分级结果显示通过({page.integrity_label.text()})")
                page.apply_integrity_result(
                    {"level": "warning", "summary": "索引不一致",
                     "fk": {"ok": True, "summary": {"total": 0}}})
                check("警告" in page.integrity_label.text(), "警告分级显示")
                page.apply_integrity_result(
                    {"level": "error", "summary": "页面损坏",
                     "fk": {"ok": True, "summary": {"total": 2}}})
                check("严重" in page.integrity_label.text()
                      and "外键孤立记录 2 条" in page.integrity_label.text(),
                      "严重分级与前缀外键计数显示")
                # 需人工处理项入口：写文件后刷新
                (lib.root / "_needs_attention.json").write_text(json.dumps([
                    {"kind": "needs_user", "message": "ui test item"}],
                    ensure_ascii=False), encoding="utf-8")
                items = page._refresh_needs_attention()
                check(len(items) >= 1 and "需人工处理项：1" in
                      page.needs_attention_label.text(),
                      f"需人工处理项入口显示({page.needs_attention_label.text()})")
                # 明细对话框（不 exec，避免阻塞）
                dlg = sp.DbDiagnosticsDialog(lib, page)
                dlg_text = dlg.text.toPlainText()
                check("完整性检查" in dlg_text and "外键检查" in dlg_text
                      and "恢复报告" in dlg_text and "需人工处理项" in dlg_text,
                      "明细对话框展示完整性/外键/恢复报告/需人工处理")
                check(hasattr(dlg, "export_btn"), "明细对话框有导出按钮")
                # 配置/凭据说明行文案
                mh = page.credential_hint_map.text()
                ch = page.credential_hint_cf.text()
                check("明文" in mh and "不是加密" in mh
                      and "公开版" in mh and "个人包" in mh,
                      "地图卡片凭据说明行披露本地明文/公开版差异")
                check("不是加密" in ch and "公开版" in ch
                      and "CDN" in ch and "删除部署不等于" in ch,
                      "同步卡片说明行披露混淆非加密/残余缓存")
                dlg.close()
                dlg.deleteLater()
                page.close()
                page.deleteLater()
                app.processEvents()
            finally:
                lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                lib.conn.close()

        # ---------- [7] 独立复核 B1 G/H/K/M/N ----------
        print("[7] 独立复核：复跑 B1 G/H/K/M/N 关键验收（不重写恢复逻辑）")
        b1_scripts = [
            ("G", "verify_db_recovery_crash.py"),
            ("H", "verify_db_recovery_partial_archive.py"),
            ("K", "verify_db_recovery_fk_history.py"),
            ("M", "verify_db_recovery_tmp_ownership.py"),
            ("N", "verify_db_recovery_baseline_rebuild.py"),
        ]
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        for tag, name in b1_scripts:
            base = td / f"b1_{tag}"
            if "--no-b1" in sys.argv:
                print(f"  [SKIP] {tag} {name} (--no-b1)")
                continue
            proc = subprocess.run(
                [sys.executable, "-X", "utf8", str(PROJ / "tools" / name),
                 str(base)],
                cwd=str(PROJ), env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=600)
            lines = [ln for ln in proc.stdout.splitlines()
                     if ("SUMMARY" in ln or "RESULT" in ln)]
            check(proc.returncode == 0,
                  f"B1 {tag} {name} 复核通过(rc={proc.returncode}) "
                  f"{lines[-2:] if lines else ''}")
            if proc.returncode != 0:
                print(proc.stdout[-2000:])
                print(proc.stderr[-1000:])
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print()
    print("FAILED" if FAILED["v"] else "ALL PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
