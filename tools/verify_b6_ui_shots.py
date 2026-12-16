# -*- coding: utf-8 -*-
"""BT-DB-005 / BT-CONFIG-001 / BT-SEC-001 真窗口截图（100%/150% × 浅/深）。

生成：
  settings_library_{theme}_{scale}.png  —— 设置页照片库卡片（完整性/诊断/需人工处理）
  diagnostics_{theme}_{scale}.png       —— 数据库诊断与恢复报告明细对话框
  settings_creds_{theme}_{scale}.png    —— 设置页凭据说明（地图+云同步卡片）
用法：python tools/verify_b6_ui_shots.py [--out-dir docs/impl_41/B6/raw/shots]
仅使用独立临时库，不碰真实图库；不联网。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))


def one(theme: str, scale: str, out_dir: Path) -> int:
    os.environ["QT_SCALE_FACTOR"] = "1.5" if scale == "150" else "1.0"
    os.environ.pop("QT_QPA_PLATFORM", None)   # 真窗口平台
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts,
                             True)
    from app import theme as app_theme
    from app.db import Library
    from app.ui import settings_page as sp
    app = QApplication.instance() or QApplication(sys.argv)
    app_theme.apply_theme(app, "dark" if theme == "dark" else "light")

    td = Path(tempfile.mkdtemp(prefix="bt_b6_shots_"))
    lib = None
    try:
        lib = Library(td / "lib")
        root = lib.root
        # 构造示例恢复报告 / 外键异常 / 需人工处理项，便于截图展示明细
        rep_dir = root / "recovery_reports"
        rep_dir.mkdir(parents=True, exist_ok=True)
        (rep_dir / "rid-demo.json").write_text(json.dumps({
            "recovery_id": "rid-demo", "result": "needs_user",
            "finished_at": "2026-12-16T10:01:00Z",
            "backup": {"path": str(root / "backups" / "catalog-demo.db"),
                       "sha256": "ab" * 32},
            "quick_check": "ok",
            "fk_baseline": {"total": 2,
                            "by_table_parent": {"records|species": 2}},
            "fk_after": {"total": 2,
                         "by_table_parent": {"records|species": 2}},
            "added": [], "missing": [],
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        (root / "_needs_attention.json").write_text(json.dumps([
            {"kind": "needs_user", "message": "reconcile 待人工确认（演示）",
             "path": "D:/demo/photo.jpg"},
        ], ensure_ascii=False), encoding="utf-8")
        (root / "_needs_attention_schema.json").write_text(json.dumps([
            {"table": "photo_tags", "reason": "结构异常，需人工处理（演示）",
             "time": "2026-12-16T10:00:00"},
        ], ensure_ascii=False), encoding="utf-8")
        # 添加一个孤立外键记录以展示外键异常列表
        con = lib.conn
        con.executescript("PRAGMA foreign_keys=OFF;")
        con.execute("INSERT INTO batches(mode,dest,region_id,count) "
                    "VALUES('copy',?, 'GLOBAL',1)", (str(td),))
        bid = con.execute("SELECT id FROM batches LIMIT 1").fetchone()["id"]
        con.execute("INSERT INTO photos(path,file_hash,size,mtime,width,height,"
                    "batch_id) VALUES(?,?,?,?,?,?,?)",
                    (str(td / "demo.jpg"), "demo-hash", 1, 1.0, 10, 10, bid))
        con.commit()
        con.executescript("PRAGMA foreign_keys=ON;")

        page = sp.SettingsPage(lib, None)
        page.resize(1180, 900)
        page.show()
        app.processEvents()
        # 运行一次完整性检查，展示分级结果（通过）
        res = sp.run_full_integrity_check(root)
        page.apply_integrity_result(res)
        app.processEvents()
        from PySide6.QtWidgets import QScrollArea
        scroll = page.findChild(QScrollArea)
        if scroll is not None:
            scroll.ensureWidgetVisible(page.integrity_btn, 0, 120)
        app.processEvents()
        out_dir.mkdir(parents=True, exist_ok=True)
        pm = page.grab()
        pm.save(str(out_dir / f"settings_library_{theme}_{scale}.png"))
        # 凭据说明（滚动到地图/同步卡片说明行）
        if scroll is not None:
            scroll.ensureWidgetVisible(page.credential_hint_map, 0, 200)
        app.processEvents()
        page.grab().save(str(out_dir /
                             f"settings_creds_{theme}_{scale}.png"))
        dlg = sp.DbDiagnosticsDialog(lib, page)
        dlg.resize(920, 660)
        dlg.show()
        app.processEvents()
        dlg.grab().save(str(out_dir / f"diagnostics_{theme}_{scale}.png"))
        dlg.close()
        page.close()
        page.deleteLater()
        dlg.deleteLater()
        app.processEvents()
        return 0
    finally:
        if lib is not None:
            try:
                lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                lib.conn.close()
            except Exception:
                pass
        shutil.rmtree(td, ignore_errors=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=str(
        PROJ / "docs" / "impl_41" / "B6" / "raw" / "shots"))
    ap.add_argument("--one", action="store_true")
    ap.add_argument("--theme", default="light")
    ap.add_argument("--scale", default="100")
    ap.add_argument("--no-spawn", action="store_true",
                    help="兼容占位（实际 --one 由父进程使用）")
    args = ap.parse_args(argv)
    out_dir = Path(args.out_dir)
    if args.one:
        return one(args.theme, args.scale, out_dir)
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    for theme in ("light", "dark"):
        for scale in ("100", "150"):
            e = dict(env, BT_SHOT_THEME=theme)
            proc = subprocess.run(
                [sys.executable, "-X", "utf8", str(Path(__file__)),
                 "--one", "--theme", theme, "--scale", scale,
                 "--out-dir", str(out_dir)],
                cwd=str(PROJ), env=e, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=120)
            print(f"[{theme}/{scale}] rc={proc.returncode}")
            if proc.returncode != 0:
                print(proc.stdout[-1000:])
                print(proc.stderr[-1000:])
                return 1
    files = sorted(p.name for p in out_dir.glob("*.png")
                   if any(k in p.name for k in ("settings_", "diagnostics_")))
    print("screenshots:", files)
    return 0 if len([f for f in files if f.startswith(
        ("settings_library_", "diagnostics_", "settings_creds_"))]) >= 12 else 1


if __name__ == "__main__":
    sys.exit(main())
