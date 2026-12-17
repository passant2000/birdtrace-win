# -*- coding: utf-8 -*-
"""B1 专项验证：ExportDialog 刷新 Sidecar 失败时区分提示且不清 dirty。

真实 Qt 平台（不设 QT_QPA_PLATFORM=offscreen），本地临时库/临时照片目录。
- 场景1：真实 flush_sidecars_detailed 导出失败（sidecar.export_folder 返回
  None，模拟目录不可写/盘错误）→ 完成提示必须区分「文件导出成功」与
  「Sidecar 同步失败（已保留待重试）」，不显示无条件成功/不自动打开目录，
  dirty 保留待重试。
- 场景2：flush_sidecars_detailed 抛异常 → 同样显示 Sidecar 同步失败区分提示，
  dirty 保留，不自动打开目录。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FAILED = {"v": False}


def check(msg, cond, detail=""):
    line = ("PASS " if cond else "FAIL ") + msg
    if detail and not cond:
        line += " -- " + str(detail)
    print(line, flush=True)
    if not cond:
        FAILED["v"] = True


def make_lib(base: Path, tag: str):
    from app.db import Library
    root = base / f"ui_{tag}_lib"
    lib = Library(root)
    lib.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en,sci) "
        "VALUES('sp1','TestBird','TestBird','Testus')")
    lib.conn.commit()
    return lib, root


def make_file(lib, folder: Path, name: str, payload: bytes):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    p.write_bytes(payload)
    import app.media as media
    pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 16, 16, 0)
    lib.conn.commit()
    return pid, p


def settle(app):
    from PySide6.QtCore import QThreadPool
    QThreadPool.globalInstance().waitForDone(2000)
    for _ in range(6):
        app.processEvents()
        time.sleep(0.01)


def patch_messages():
    from PySide6.QtWidgets import QMessageBox
    orig = (QMessageBox.question, QMessageBox.information, QMessageBox.warning)
    cap = {"question": 0, "info": [], "warn": []}
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    QMessageBox.information = staticmethod(
        lambda *a, **k: cap["info"].append(a))
    QMessageBox.warning = staticmethod(
        lambda *a, **k: cap["warn"].append(a))
    return cap, orig


def restore_messages(orig):
    from PySide6.QtWidgets import QMessageBox
    QMessageBox.question, QMessageBox.information, QMessageBox.warning = orig


def dirty_list(lib):
    raw = lib.get_setting("sidecar_dirty_json", "")
    if not raw:
        return []
    try:
        v = json.loads(raw)
        return v if isinstance(v, list) else []
    except Exception:
        return ["<unparseable>"]


def norm_folder(p) -> str:
    return os.path.normcase(os.path.normpath(str(p)))


def run_dialog_case(app, base: Path, tag: str, inject_kind: str):
    import app.ui.export_dialog as ed
    from app.core import sidecar
    from app.ui.export_dialog import ExportDialog
    lib, root = make_lib(base, tag)
    folder = base / f"ui_{tag}_src"
    pid, p = make_file(lib, folder, "old.jpg", b"UI-B1-RENAME")
    dst = folder / "new.jpg"
    ops = [{"src": str(p), "dst": str(dst), "pair": False, "photo_id": pid}]
    dlg = ExportDialog(lib, None)
    dlg._on_mode(1)
    dlg._plan_now = lambda: {"ops": ops, "skipped_offline": [], "errors": []}
    dlg.show()
    app.processEvents()
    cap, orig_msgs = patch_messages()
    opened = []
    orig_startfile = getattr(ed.os, "startfile", None)
    try:
        if hasattr(ed.os, "startfile"):
            ed.os.startfile = lambda path: opened.append(path)
    except Exception:
        pass
    orig_export = sidecar.export_folder
    orig_flush = lib.flush_sidecars_detailed
    try:
        if inject_kind == "export_none":
            sidecar.export_folder = lambda lib_, d: None
        else:
            def boom(*a, **k):
                raise RuntimeError("injected flush exception")
            lib.flush_sidecars_detailed = boom
        dlg._run()
        app.processEvents()
    finally:
        sidecar.export_folder = orig_export
        lib.flush_sidecars_detailed = orig_flush
    res = dlg._last_export_result or {}
    warn_txt = ""
    warn_title = ""
    if cap["warn"]:
        args = cap["warn"][0]
        warn_title = str(args[1]) if len(args) > 1 else ""
        warn_txt = str(args[2]) if len(args) > 2 else ""
    dirty = dirty_list(lib)
    row = lib.conn.execute(
        "SELECT path FROM photos WHERE id=?", (pid,)).fetchone()
    check(f"{tag}: 文件导出成功（文件/DB 已完成）",
          dst.is_file() and row and row["path"] == str(dst)
          and (res.get("summary") or {}).get("ok") is True,
          f"row={row['path'] if row else None} res={res.get('summary')}")
    check(f"{tag}: UI 显示 Sidecar 同步失败区分提示，不显示无条件成功/不自动打开",
          len(cap["warn"]) == 1 and not cap["info"] and not opened
          and "文件导出成功" in warn_txt
          and "Sidecar 同步失败" in warn_txt
          and "已保留待重试" in warn_txt
          and "Sidecar 同步失败" in warn_title
          and not warn_txt.startswith("完成："),
          f"title={warn_title!r} warn={warn_txt[:400]!r} "
          f"info={len(cap['info'])} opened={opened}")
    check(f"{tag}: 结果标记 sidecar_failed=True 且 dirty 未清理",
          res.get("sidecar_failed") is True and res.get("sidecar_ok") is False
          and any(norm_folder(d) == norm_folder(folder) for d in dirty)
          and bool((res.get("sidecar_sync") or {}).get("remaining")
                   or (res.get("sidecar_sync") or {}).get("errors")),
          f"res_keys={ {k: res.get(k) for k in ('sidecar_failed','sidecar_ok')} } "
          f"dirty={dirty} sidecar={res.get('sidecar_sync')}")
    restore_messages(orig_msgs)
    if hasattr(ed.os, "startfile") and orig_startfile is not None:
        ed.os.startfile = orig_startfile
    dlg.close()
    dlg.deleteLater()
    settle(app)
    lib.close()


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication.instance() or QApplication(sys.argv)
    base = Path(tempfile.mkdtemp(prefix="bt_sidecar_export_ui_")).resolve()
    try:
        run_dialog_case(app, base, "b1_export_fail", "export_none")
        run_dialog_case(app, base, "b1_flush_exc", "flush_exc")
    finally:
        settle(app)
        shutil.rmtree(base, ignore_errors=True)
    print("\nSIDECAR_EXPORT_UI RESULT:", "FAILED" if FAILED["v"] else "PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
