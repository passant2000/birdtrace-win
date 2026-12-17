# -*- coding: utf-8 -*-
"""第五轮 R1/R2 UI/Worker 专项验证（真实 Qt 平台，本地执行，非 offscreen）。

覆盖：
- _ExportWorker rename 以完整计划单次调用 execute_plan（不按 200 拆批）
- 四参数 done 信号兼容 + summary 结构化结果
- 重命名开始前可取消；文件操作阶段开始后取消被忽略
- 真实 ExportDialog 进度条/取消按钮状态（文件阶段取消按钮禁用）
- DB 缺行 / journal 保存失败时 worker/UI 结果与磁盘、DB、journal 一致：
  不显示普通全部成功、不自动打开文件夹、显示分类待恢复与原因
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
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
    sys.path.insert(0, str(ROOT))
    from app.db import Library
    root = base / f"ui_{tag}_lib"
    lib = Library(root)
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


def journal_logs(root):
    d = Path(root) / "ops_journal"
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir()
                  if p.is_file() and p.name.endswith(".json"))


def settle(app):
    from PySide6.QtCore import QThreadPool
    QThreadPool.globalInstance().waitForDone(2000)
    for _ in range(6):
        app.processEvents()
        time.sleep(0.01)


def test_worker_full_plan_and_cancel(app, base: Path):
    print("\n[UI-1] Worker 完整计划单次执行 / 4参 done 兼容 / 取消语义")
    from app.core import exporter, ops_journal as J
    from app.ui.export_dialog import _ExportWorker

    lib, root = make_lib(base, "worker")
    src = base / "ui_worker_src"
    n = 201
    ops = []
    pids = []
    bytes_map = {}
    for i in range(n):
        pid, p = make_file(lib, src, f"f{i:03d}.jpg",
                           b"UI-CYCLE-%03d" % i + b"X" * (30 + i % 17))
        pids.append(pid)
        bytes_map[i] = p.read_bytes()
        ops.append({"src": str(p), "dst": str(src / f"f{(i + 1) % n:03d}.jpg"),
                    "pair": False, "photo_id": pid})

    calls = []
    orig_exec = exporter.execute_plan

    def spy_exec(ops_, action="copy", lib=None, root=None, should_stop=None):
        calls.append({"n": len(ops_), "action": action})
        return orig_exec(ops_, action=action, lib=lib, root=root,
                         should_stop=should_stop)
    exporter.execute_plan = spy_exec
    got_done = []
    got_summary = []
    try:
        w = _ExportWorker(lib, ops, "rename")
        w.done.connect(lambda d, f, c, e: got_done.append((d, f, c, e)))
        w.summary.connect(lambda s: got_summary.append(dict(s)))
        w.run()
    finally:
        exporter.execute_plan = orig_exec
    check("UI-1: worker rename 对完整计划只调用一次 execute_plan（201 ops 不拆批）",
          len(calls) == 1 and calls[0]["n"] == n
          and calls[0]["action"] == "rename", str(calls))
    check("UI-1: 四参数 done 信号兼容且完整成功",
          len(got_done) == 1 and len(got_done[0][0]) == n
          and got_done[0][1] == [] and got_done[0][2] is False
          and got_done[0][3] == "")
    s = got_summary[-1] if got_summary else {}
    check("UI-1: summary 结构化计数正确",
          s.get("ok") is True and s.get("file_done") == n
          and s.get("expected_db_updates") == n and s.get("db_updated") == n
          and s.get("full_success") == n and s.get("failed") == 0,
          str(s))
    ok = True
    for i in range(n):
        dst = src / f"f{(i + 1) % n:03d}.jpg"
        row = lib.conn.execute(
            "SELECT path FROM photos WHERE id=?", (pids[i],)).fetchone()
        if not dst.is_file() or dst.read_bytes() != bytes_map[i] \
                or row["path"] != str(dst):
            ok = False
    check("UI-1: 磁盘内容/DB path 全部一致且无日志残留",
          ok and not journal_logs(root))

    # 开始前取消：文件不动、无日志
    src2 = base / "ui_precancel_src"
    pid2, p2 = make_file(lib, src2, "a.jpg", b"PRECANCEL")
    op2 = [{"src": str(p2), "dst": str(src2 / "b.jpg"),
            "pair": False, "photo_id": pid2}]
    got2 = []
    w2 = _ExportWorker(lib, op2, "rename")
    w2._cancel = True
    w2.done.connect(lambda d, f, c, e: got2.append((d, f, c, e)))
    w2.run()
    check("UI-1: 重命名开始前取消→cancelled=True、文件未动、无日志",
          len(got2) == 1 and got2[0][2] is True
          and got2[0][0] == [] and p2.is_file() and not (src2 / "b.jpg").exists()
          and not journal_logs(root))

    # 文件操作阶段开始后取消请求被忽略
    src3 = base / "ui_ignored_cancel_src"
    pid3, p3 = make_file(lib, src3, "a.jpg", b"IGNORED-CANCEL")
    op3 = [{"src": str(p3), "dst": str(src3 / "b.jpg"),
            "pair": False, "photo_id": pid3}]
    w3 = _ExportWorker(lib, op3, "rename")
    got3 = []
    started = []

    def cancel_inside(ops_, action="copy", lib=None, root=None, should_stop=None):
        w3.cancel()     # 文件阶段已开始，应被忽略
        started.append(w3._file_phase_started)
        return orig_exec(ops_, action=action, lib=lib, root=root,
                         should_stop=should_stop)
    exporter.execute_plan = cancel_inside
    try:
        w3.done.connect(lambda d, f, c, e: got3.append((d, f, c, e)))
        w3.run()
    finally:
        exporter.execute_plan = orig_exec
    row3 = lib.conn.execute(
        "SELECT path FROM photos WHERE id=?", (pid3,)).fetchone()
    check("UI-1: 文件阶段开始后取消被忽略，计划完成",
          len(got3) == 1 and got3[0][2] is False and len(got3[0][0]) == 1
          and (src3 / "b.jpg").is_file()
          and row3["path"] == str(src3 / "b.jpg"),
          f"{got3} path={row3['path']}")
    lib.close()


def _patch_dialog_messages(pkg):
    from PySide6.QtWidgets import QMessageBox
    orig_q = QMessageBox.question
    orig_i = QMessageBox.information
    orig_w = QMessageBox.warning
    cap = {"question": 0, "info": [], "warn": []}
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    QMessageBox.information = staticmethod(
        lambda *a, **k: cap["info"].append(a))
    QMessageBox.warning = staticmethod(
        lambda *a, **k: cap["warn"].append(a))
    return cap, (orig_q, orig_i, orig_w)


def _restore_dialog_messages(orig):
    from PySide6.QtWidgets import QMessageBox
    QMessageBox.question, QMessageBox.information, QMessageBox.warning = orig


def test_dialog_progress_cancel_and_failures(app, base: Path):
    print("\n[UI-2] 真实 ExportDialog 进度/取消按钮状态与失败分类展示")
    import app.ui.export_dialog as ed
    from app.core import exporter, ops_journal as J
    from PySide6.QtCore import QTimer

    # ---- A: 真实对话框执行中：进度可见，文件阶段取消按钮禁用；取消无效 ----
    lib, root = make_lib(base, "dialog_ok")
    src = base / "ui_dialog_ok_src"
    pid, p = make_file(lib, src, "a.jpg", b"DIALOG-OK")
    ops = [{"src": str(p), "dst": str(src / "b.jpg"),
            "pair": False, "photo_id": pid}]
    dlg = ed.ExportDialog(lib, None)
    dlg._on_mode(1)
    dlg._plan_now = lambda: {"ops": ops, "skipped_offline": [], "errors": []}
    dlg.show()
    app.processEvents()
    cap, orig_msgs = _patch_dialog_messages(ed)
    orig_startfile = getattr(ed.os, "startfile", None)
    opened = []
    try:
        if hasattr(ed.os, "startfile"):
            ed.os.startfile = lambda path: opened.append(path)
    except Exception:
        pass
    orig_exec = exporter.execute_plan
    started = threading.Event()
    release = threading.Event()
    observed = {}

    def blocking_exec(ops_, action="copy", lib=None, root=None, should_stop=None):
        started.set()
        release.wait(8)
        return orig_exec(ops_, action=action, lib=lib, root=root,
                         should_stop=should_stop)
    exporter.execute_plan = blocking_exec
    try:
        def poll():
            if started.is_set() and not observed.get("seen"):
                observed["seen"] = True
                observed["progress_visible"] = dlg.progress.isVisible()
                observed["progress_max"] = dlg.progress.maximum()
                observed["cancel_visible"] = dlg.cancel_btn.isVisible()
                observed["cancel_enabled"] = dlg.cancel_btn.isEnabled()
                observed["cancel_text"] = dlg.cancel_btn.text()
                dlg._cancel_export()      # 文件阶段开始后应无效
                release.set()
            elif not observed.get("seen"):
                QTimer.singleShot(10, poll)
        QTimer.singleShot(10, poll)
        dlg._run()
    finally:
        exporter.execute_plan = orig_exec
        release.set()
    app.processEvents()
    check("UI-2A: 文件操作中进度条可见/范围正确、取消按钮禁用",
          observed.get("seen") and observed.get("progress_visible") is True
          and observed.get("progress_max") == 1
          and observed.get("cancel_visible") is True
          and observed.get("cancel_enabled") is False
          and "重命名执行中" in observed.get("cancel_text", ""),
          str(observed))
    res = dlg._last_export_result or {}
    row = lib.conn.execute(
        "SELECT path FROM photos WHERE id=?", (pid,)).fetchone()
    check("UI-2A: 完成后进度收起、取消按钮恢复可用状态且无取消",
          dlg.progress.isVisible() is False
          and dlg.cancel_btn.isEnabled() is True
          and dlg.cancel_btn.isVisible() is False
          and res.get("cancelled") is False
          and (res.get("summary") or {}).get("ok") is True
          and not cap["warn"] and len(cap["info"]) == 1
          and (src / "b.jpg").is_file()
          and row["path"] == str(src / "b.jpg")
          and not journal_logs(root),
          f"res={res.get('summary')} warn={cap['warn']} info={len(cap['info'])}")
    check("UI-2A: 全部成功时才自动打开文件夹", len(opened) == 1,
          str(opened))
    if hasattr(ed.os, "startfile") and orig_startfile is not None:
        ed.os.startfile = orig_startfile
    _restore_dialog_messages(orig_msgs)
    dlg.close()
    dlg.deleteLater()
    settle(app)
    lib.close()

    # ---- B: DB 缺行 → UI 不显示普通成功、不打开文件夹、DB 待恢复可见 ----
    lib, root = make_lib(base, "dialog_db")
    src = base / "ui_dialog_db_src"
    pid1, p1 = make_file(lib, src, "a.jpg", b"DB-A")
    pid2, p2 = make_file(lib, src, "b.jpg", b"DB-B")
    ops = [{"src": str(p1), "dst": str(src / "a_new.jpg"),
            "pair": False, "photo_id": pid1},
           {"src": str(p2), "dst": str(src / "b_new.jpg"),
            "pair": False, "photo_id": pid2}]
    dlg = ed.ExportDialog(lib, None)
    dlg._on_mode(1)
    dlg._plan_now = lambda: {"ops": ops, "skipped_offline": [], "errors": []}
    dlg.show()
    app.processEvents()
    cap, orig_msgs = _patch_dialog_messages(ed)
    opened = []
    if hasattr(ed.os, "startfile"):
        ed.os.startfile = lambda path: opened.append(path)
    orig_det = exporter.apply_rename_to_db_detailed

    def det_with_missing(lib_, done_, **kw):
        # 模拟 DB 缺行：在文件已改名、apply 之前删除第二行
        lib_.conn.execute("DELETE FROM photos WHERE id=?", (pid2,))
        lib_.conn.commit()
        return orig_det(lib_, done_, **kw)
    exporter.apply_rename_to_db_detailed = det_with_missing
    try:
        dlg._run()
    finally:
        exporter.apply_rename_to_db_detailed = orig_det
    app.processEvents()
    res = dlg._last_export_result or {}
    s = res.get("summary") or {}
    warn_txt = " ".join(str(a) for a in (cap["warn"][0] if cap["warn"] else ()))
    row1 = lib.conn.execute(
        "SELECT path FROM photos WHERE id=?", (pid1,)).fetchone()
    logs = journal_logs(root)
    check("UI-2B: DB 缺行时 UI 警告、非全部成功提示、不打开文件夹",
          len(cap["warn"]) == 1 and not cap["info"] and not opened
          and "重命名未完成" in warn_txt
          and "DB 待恢复 1" in warn_txt
          and "photo row missing" in warn_txt,
          f"warn={warn_txt[:300]}")
    check("UI-2B: summary/磁盘/DB/journal 四方一致（部分成功 1、DB 待恢复 1）",
          s.get("ok") is False and s.get("file_done") == 2
          and s.get("expected_db_updates") == 2
          and s.get("db_updated") == 1 and s.get("db_failed") == 1
          and s.get("full_success") == 1 and s.get("pending_recovery") == 1
          and (src / "a_new.jpg").is_file() and (src / "b_new.jpg").is_file()
          and row1["path"] == str(src / "a_new.jpg")
          and len(logs) == 1,
          f"s={s} logs={logs}")
    _restore_dialog_messages(orig_msgs)
    dlg.close()
    dlg.deleteLater()
    settle(app)
    lib.close()

    # ---- C: DB 提交后 journal 保存失败 → UI 显示日志待恢复、不打开文件夹 ----
    lib, root = make_lib(base, "dialog_j")
    src = base / "ui_dialog_j_src"
    pid1, p1 = make_file(lib, src, "a.jpg", b"J-A")
    ops = [{"src": str(p1), "dst": str(src / "a_new.jpg"),
            "pair": False, "photo_id": pid1}]
    dlg = ed.ExportDialog(lib, None)
    dlg._on_mode(1)
    dlg._plan_now = lambda: {"ops": ops, "skipped_offline": [], "errors": []}
    dlg.show()
    app.processEvents()
    cap, orig_msgs = _patch_dialog_messages(ed)
    opened = []
    if hasattr(ed.os, "startfile"):
        ed.os.startfile = lambda path: opened.append(path)
    orig_det = exporter.apply_rename_to_db_detailed
    orig_save = J.save_operation

    def det_with_j_fail(lib_, done_, **kw):
        def fail(*a, **k):
            raise J.JournalError("injected UI journal save failure")
        J.save_operation = fail
        try:
            return orig_det(lib_, done_, **kw)
        finally:
            J.save_operation = orig_save
    exporter.apply_rename_to_db_detailed = det_with_j_fail
    try:
        dlg._run()
    finally:
        exporter.apply_rename_to_db_detailed = orig_det
    app.processEvents()
    res = dlg._last_export_result or {}
    s = res.get("summary") or {}
    warn_txt = " ".join(str(a) for a in (cap["warn"][0] if cap["warn"] else ()))
    row = lib.conn.execute(
        "SELECT path FROM photos WHERE id=?", (pid1,)).fetchone()
    logs = journal_logs(root)
    check("UI-2C: DB 已提交但 journal 保存失败→UI 显示日志待恢复且不打开文件夹",
          len(cap["warn"]) == 1 and not cap["info"] and not opened
          and "日志待恢复 1" in warn_txt
          and "journal save failed" in warn_txt
          and s.get("ok") is False and s.get("db_updated") == 1
          and s.get("journal_failed") == 1 and s.get("full_success") == 0
          and row["path"] == str(src / "a_new.jpg")
          and (src / "a_new.jpg").is_file() and len(logs) == 1,
          f"warn={warn_txt[:300]} s={s} logs={logs}")
    _restore_dialog_messages(orig_msgs)
    dlg.close()
    dlg.deleteLater()
    settle(app)
    lib.close()

    # ---- D: 文件操作失败（目标已存在）→ UI 显示文件失败数量/原因、不打开文件夹 ----
    lib, root = make_lib(base, "dialog_file_fail")
    src = base / "ui_dialog_file_fail_src"
    pid1, p1 = make_file(lib, src, "a.jpg", b"F-A")
    pid2, p2 = make_file(lib, src, "b.jpg", b"F-B")
    dst_b = src / "b_new.jpg"
    dst_b.write_bytes(b"EXTERNAL-TARGET")
    ops = [{"src": str(p1), "dst": str(src / "a_new.jpg"),
            "pair": False, "photo_id": pid1},
           {"src": str(p2), "dst": str(dst_b),
            "pair": False, "photo_id": pid2}]
    dlg = ed.ExportDialog(lib, None)
    dlg._on_mode(1)
    dlg._plan_now = lambda: {"ops": ops, "skipped_offline": [], "errors": []}
    dlg.show()
    app.processEvents()
    cap, orig_msgs = _patch_dialog_messages(ed)
    opened = []
    if hasattr(ed.os, "startfile"):
        ed.os.startfile = lambda path: opened.append(path)
    dlg._run()
    app.processEvents()
    res = dlg._last_export_result or {}
    s = res.get("summary") or {}
    warn_txt = " ".join(str(a) for a in (cap["warn"][0] if cap["warn"] else ()))
    row1 = lib.conn.execute(
        "SELECT path FROM photos WHERE id=?", (pid1,)).fetchone()
    row2 = lib.conn.execute(
        "SELECT path FROM photos WHERE id=?", (pid2,)).fetchone()
    logs = journal_logs(root)
    ent_states = []
    if len(logs) == 1:
        jop = J.load_operation(root, logs[0][:-5])
        ent_states = [e.get("state") for e in jop.get("entries", [])]
    tmp_files = sorted(src.glob("b.__bt*_1.jpg"))
    check("UI-2D: 文件操作失败时 UI 显示文件失败数量与原因、不打开文件夹",
          len(cap["warn"]) == 1 and not cap["info"] and not opened
          and "重命名未完成" in warn_txt
          and "文件操作失败 1 个" in warn_txt
          and "destination exists" in warn_txt,
          f"warn={warn_txt[:300]}")
    check("UI-2D: 文件失败场景 summary/磁盘/DB/journal 四方一致",
          s.get("ok") is False and s.get("file_done") == 1
          and s.get("file_failed") == 1
          and s.get("expected_db_updates") == 1 and s.get("db_updated") == 1
          and s.get("full_success") == 1 and s.get("failed") == 1
          and s.get("db_failed") == 0 and s.get("journal_failed") == 0
          and s.get("pending_recovery") == 1
          and (src / "a_new.jpg").is_file()
          and not p2.is_file() and len(tmp_files) == 1
          and tmp_files[0].read_bytes() == b"F-B"
          and dst_b.read_bytes() == b"EXTERNAL-TARGET"
          and row1["path"] == str(src / "a_new.jpg")
          and row2["path"] == str(p2)
          and len(logs) == 1 and ent_states == ["done", "tmp_renamed"],
          f"s={s} logs={logs} states={ent_states} tmp={tmp_files}")
    _restore_dialog_messages(orig_msgs)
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
    base = Path(tempfile.mkdtemp(prefix="bt_r5_ui_"))
    try:
        test_worker_full_plan_and_cancel(app, base)
        test_dialog_progress_cancel_and_failures(app, base)
    finally:
        settle(app)
        shutil.rmtree(base, ignore_errors=True)
    print("\nR5_UI RESULT:", "FAILED" if FAILED["v"] else "PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
