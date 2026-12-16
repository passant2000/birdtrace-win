# -*- coding: utf-8 -*-
"""BT-DB-006 + BT-LIFE-EXIT-001 验证（真实 Qt 平台；临时库/临时目录）:

A. 退出统一停止状态机（AppController + 假 worker，可控时钟/顺序）:
   - 停止顺序阶段: 扫描 → 导入 → 识别 → 其他；通知全部 worker 停止
   - 全部停止后才 flush Sidecar / 关闭 SQLite；flush 后 sidecar 文件落盘
   - 退出期间禁止新任务入队
   - 超时: 不 flush/不关库/不退出；可继续等待/重试等待；超时信息含剩余项与耗时
   - 强制退出标记: 独立原子文件（不经 SQLite）、内容含时间/pid/workers；
     写失败不退出、不 flush/关库、不留 tmp；写成功才 exit(1)（stub/子进程实测）
B. 真实线程停止:
   - ImportThread.request_stop（协作停止 → cancelled，当前照片后停）
   - _RootsScanThread.stop（当前目录/文件后停，不继续下一目录）
   - RecognizeWorker 真实子进程: 正常停止（当前任务结束后子进程退出，记录退出码）
     与强制终止路径（3s/2s 策略可配置、在飞任务保持 pending、不记失败）
C. 真实 MainWindow closeEvent 退出流程:
   - 无 worker 同步完成；有 worker 异步等待 + 状态栏进度
   - 超时对话框按钮/文案；强制退出标记写失败→提示并回到等待，不退出
   - 选择继续等待后 worker 停止→flush→关库→放行关闭
D. 联合验证 (§5.8-6): 子进程模拟强制退出（真实 Library + B3 持久 dirty +
   ops_journal 进行中 import_copy/copy_export/rename_batch），os._exit(1) 后
   下一次启动真实 B1 startup_gate T0–T14 对账收敛:
   - .forced_exit.marker 被识别并在 T14 删除
   - ops_journal 三个操作全部收敛（无误删/无丢文件）
   - T12 flush 持久 dirty → sidecar 写出人工标注与鸟点
   - 人工标注/照片记录保留，源文件不被误删

用法: D:/tmp2/birdtrace-win/.venv/Scripts/python.exe -X utf8 tools/verify_b4_exit.py
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILED.append(msg)


def make_img(path: Path, seed: int = 0):
    from PIL import Image, ImageDraw
    Im = Image
    im = Im.new("RGB", (64, 48), (70 + seed * 17 % 150, 110, 150))
    ImageDraw.Draw(im).ellipse([8, 8, 56, 40], fill=(230, 200, 120))
    im.save(path, "JPEG")


def wait_until(app, pred, timeout=5.0, step=0.01):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        app.processEvents()
        if pred():
            return True
        time.sleep(step)
    app.processEvents()
    return bool(pred())


class StubStartupUI:
    def __init__(self):
        self.blocked = []
        self.notices = []

    def notify(self, message):
        self.notices.append(str(message))

    def progress(self, message):
        pass

    def blocked_action(self, ctx):
        self.blocked.append(dict(ctx))
        return "exit"

    def choose_backup(self, ctx):
        return None


class FakeWorker:
    """可控停止时机的假 worker（duck-typed QThread: isRunning/stop）。"""

    def __init__(self, name, delay=0.0, never_stop=False, stop_on_call=None):
        self.name = name
        self.delay = delay
        self.never_stop = never_stop
        self.stop_on_call = stop_on_call
        self._stop_calls = 0
        self._stop_time = None
        self._finished_override = False
        self.events = []

    def stop(self):
        self._stop_calls += 1
        self.events.append(("stop", time.monotonic(), self._stop_calls))
        if self.never_stop:
            return
        if self.stop_on_call is not None and self._stop_calls < self.stop_on_call:
            return
        if self._stop_time is None:
            self._stop_time = time.monotonic() + float(self.delay)

    def finish_now(self):
        self._stop_time = time.monotonic() - 0.001

    def isRunning(self):
        if self._finished_override:
            return False
        if self._stop_time is not None and time.monotonic() >= self._stop_time:
            return False
        return True


class WinStub:
    """AppController 的轻量宿主（真实 QWidget 以便 QTimer 正常工作）。"""
    pass


def make_lib_with_dirty(base: Path, tag: str):
    from PySide6.QtCore import Signal
    from PySide6.QtWidgets import QLabel, QWidget
    from app.db import Library
    import app.media as media
    from app.core.sidecar import sidecar_path

    root = base / ("lib_" + tag)
    folder = base / ("photos_" + tag)
    folder.mkdir(parents=True, exist_ok=True)
    img = folder / "a.jpg"
    make_img(img, 3)
    lib = Library(root)
    lib.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP1','测试鸟','Test')")
    lib.conn.commit()
    fh = media.file_hash(img)
    pid = lib.add_photo(str(img), fh, img.stat().st_size, img.stat().st_mtime,
                        64, 48, 0)
    lib.add_manual_record(pid, "TSP1")
    lib.set_rating([pid], 4)
    return lib, root, folder, img, pid, sidecar_path(folder)


def attach_fake_workers(ctl, win, workers):
    """把 fake workers 装到 controller 的已知 worker 槽位。"""
    class ImpStub:
        import_thread = None
        preview_thread = None
    imp = ImpStub()
    if "import" in workers:
        imp.import_thread = workers["import"]
    if "preview" in workers:
        imp.preview_thread = workers["preview"]
    win.pages["import"] = imp
    if "scan" in workers:
        ctl._roots_thread = workers["scan"]
    if "recognize" in workers:
        ctl.worker = workers["recognize"]
    if "aesthetic" in workers:
        ctl.aes_worker = workers["aesthetic"]
    if "burst" in workers:
        ctl.burst_worker = workers["burst"]
    return imp


def test_controller_exit(app, base):
    print("\n[A] 统一退出状态机（假 worker，顺序/超时/强制标记）")
    from PySide6.QtCore import Signal
    from PySide6.QtWidgets import QLabel, QWidget
    from app.controller import AppController, write_forced_exit_marker, \
        force_exit_with_marker

    lib, root, folder, img, pid, sc_path = make_lib_with_dirty(base, "ctl")
    win = QWidget()
    win.lib = lib
    win.pages = {}
    win.status_chip = QLabel("")
    win.library_changed = Signal()

    print("  [A1] 正常退出顺序: 通知全部停止 → 全部停止后 flush → close")
    workers = {
        "scan": FakeWorker("scan", delay=0.18),
        "import": FakeWorker("import", delay=0.05),
        "recognize": FakeWorker("recognize", delay=0.05),
        "aesthetic": FakeWorker("aesthetic", delay=0.02),
        "burst": FakeWorker("burst", delay=0.01),
    }
    # burst fake has stop() → allowed
    attach_fake_workers(ctl := AppController(win), win, workers)
    ctl.stop_wait_per_worker = 2.0
    ctl.stop_wait_total = 5.0
    lib_events = []
    orig_flush = lib.flush_sidecars
    orig_close = lib.close
    worker_state_at_flush = {}

    def flush_wrap():
        worker_state_at_flush.update(
            {k: w.isRunning() for k, w in workers.items()})
        lib_events.append(("flush", time.monotonic(), dict(worker_state_at_flush)))
        return orig_flush()

    def close_wrap():
        lib_events.append(("close", time.monotonic()))
        return orig_close()

    lib.flush_sidecars = flush_wrap
    lib.close = close_wrap
    progress = []
    finished = []
    timeouts = []
    ctl.shutdown_progress.connect(
        lambda text, names, elapsed: progress.append((text, list(names), elapsed)))
    ctl.shutdown_finished.connect(lambda: finished.append(time.monotonic()))
    ctl.shutdown_timeout.connect(
        lambda names, elapsed: timeouts.append((list(names), elapsed)))

    check(lib.sidecar_dirty_count() >= 1 and not sc_path.exists(),
          "退出前有持久 dirty 且 sidecar 尚未写出")
    res = ctl.begin_shutdown()
    check(res == "waiting", "有 worker 时 begin_shutdown 返回 waiting")
    # 退出期间禁止新任务
    state_before = (ctl.worker, ctl.aes_worker, ctl.burst_worker)
    ctl.start_recognition()
    ctl.start_aesthetic_backfill()
    ctl.start_burst_regroup()
    check((ctl.worker, ctl.aes_worker, ctl.burst_worker) == state_before,
          "退出中 start_* 不再创建/替换 worker（禁止新任务）")
    check(not ctl._vid_timer.isActive() and not ctl._sc_timer.isActive()
          and ctl.queue_video_thumb_retry() == 0,
          "退出中定时器已停且视频重试队列不再接新项")
    roots_before = ctl._roots_thread
    ctl._auto_scan_roots()
    check(ctl._roots_thread is roots_before, "退出中自动扫描不再启动")
    ctl._flush_sidecars_tick()
    check(not sc_path.exists() and lib.sidecar_dirty_count() >= 1,
          "退出中定时 flush 不越过铁律提前写 sidecar")
    # 通知全部 worker 停止（同轮）
    check(all(len(w.events) == 1 for w in workers.values()),
          f"begin 时已向全部 worker 发出停止请求 ({[(w.name, len(w.events)) for w in workers.values()]})")
    stop_times = [w.events[0][1] for w in workers.values()]
    check(max(stop_times) - min(stop_times) < 0.05,
          "全部停止通知在同一轮发出")
    # 等待期间进度文案
    wait_until(app, lambda: bool(finished), timeout=3.0)
    check(bool(finished), "所有 worker 停止后 shutdown_finished 触发")
    check(not timeouts, "正常路径无超时信号")
    check(lib_events and lib_events[0][0] == "flush", "先 flush_sidecars")
    check(lib_events and lib_events[-1][0] == "close", "flush 后关闭 SQLite 连接")
    check(worker_state_at_flush and not any(worker_state_at_flush.values()),
          f"flush 时所有 worker 已停止 ({worker_state_at_flush})")
    latest_stop = max(w._stop_time for w in workers.values())
    flush_t = next(t for ev, t, _ in lib_events if ev == "flush")
    check(flush_t >= latest_stop - 0.005,
          f"flush 发生在最后 worker 停止之后 (Δ={flush_t - latest_stop:.3f}s)")
    check(sc_path.is_file() and lib.sidecar_dirty_count() == 0,
          "flush 后 sidecar 写出且持久 dirty 清空")
    check(progress and any("正在停止后台任务" in p[0] for p in progress),
          f"等待期间进度文案含「正在停止后台任务」 ({[p[0] for p in progress][:2]})")
    check(ctl.is_shutdown_completed(), "controller 标记 shutdown_completed")
    check("flush_ok" in ctl.last_shutdown_report and ctl.last_shutdown_report["flush_ok"],
          f"退出报告记录 flush 结果 ({ctl.last_shutdown_report})")
    win.deleteLater()

    print("  [A2] 总顺序/单 worker 超时 → 超时对话框 → 继续等待完成")
    lib2, root2, folder2, img2, pid2, sc_path2 = make_lib_with_dirty(base, "ctl2")
    win2 = QWidget()
    win2.lib = lib2
    win2.pages = {}
    win2.status_chip = QLabel("")
    win2.library_changed = Signal()
    workers2 = {
        "scan": FakeWorker("scan", delay=0.45),     # 超过 per_worker=0.15
        "import": FakeWorker("import", delay=0.01),
        "recognize": FakeWorker("recognize", delay=0.01),
    }
    ctl2 = AppController(win2)
    attach_fake_workers(ctl2, win2, workers2)
    ctl2.stop_wait_per_worker = 0.15
    ctl2.stop_wait_total = 1.0
    flush2, close2, timeouts2, finished2 = [], [], [], []
    from app.db import Library as _L
    _orig_flush2 = _L.flush_sidecars.__get__(lib2, type(lib2))
    _orig_close2 = _L.close.__get__(lib2, type(lib2))
    lib2.flush_sidecars = lambda: (flush2.append(time.monotonic()),
                                   _orig_flush2())[1]
    lib2.close = lambda: (close2.append(time.monotonic()), _orig_close2())[1]
    ctl2.shutdown_timeout.connect(
        lambda names, elapsed: timeouts2.append((list(names), elapsed)))
    ctl2.shutdown_finished.connect(lambda: finished2.append(time.monotonic()))
    ctl2.begin_shutdown()
    ok = wait_until(app, lambda: bool(timeouts2), timeout=2.0)
    check(ok, "超时信号触发")
    check(timeouts2 and timeouts2[0][0] == ["常用目录扫描线程"],
          f"超时列表只含仍在运行的扫描线程 ({timeouts2})")
    check(timeouts2 and timeouts2[0][1] >= 0.14,
          f"超时包含已等待秒数 ({timeouts2[0][1] if timeouts2 else None})")
    check(not flush2 and not close2 and lib2.sidecar_dirty_count() >= 1
          and not sc_path2.exists(),
          "超时后不 flush/不关库/不丢 dirty/不写 sidecar")
    check(not ctl2.is_shutdown_completed(), "超时后仍未退出")
    wait_until(app, lambda: not workers2["scan"].isRunning(), timeout=1.0)
    ctl2.continue_waiting()
    check(wait_until(app, lambda: bool(finished2), timeout=2.0),
          "继续等待后 worker 停止 → 完成")
    check(bool(flush2) and bool(close2) and sc_path2.is_file(),
          "继续等待完成后才 flush + close + sidecar 落盘")
    check(ctl2.is_shutdown_completed(), "继续等待后 shutdown_completed")
    win2.deleteLater()

    print("  [A3] 重试等待：再次请求停止并完成")
    lib3, root3, folder3, img3, pid3, sc_path3 = make_lib_with_dirty(base, "ctl3")
    win3 = QWidget()
    win3.lib = lib3
    win3.pages = {}
    win3.status_chip = QLabel("")
    win3.library_changed = Signal()
    w3 = FakeWorker("recognize", delay=0.05, stop_on_call=2)
    ctl3 = AppController(win3)
    attach_fake_workers(ctl3, win3, {"recognize": w3})
    ctl3.stop_wait_per_worker = 0.12
    ctl3.stop_wait_total = 0.5
    t3, f3 = [], []
    ctl3.shutdown_timeout.connect(lambda names, el: t3.append((list(names), el)))
    ctl3.shutdown_finished.connect(lambda: f3.append(1))
    ctl3.begin_shutdown()
    check(wait_until(app, lambda: bool(t3), timeout=2.0), "未停 worker 触发超时")
    check(w3._stop_calls == 1, "首次停止请求已发")
    ctl3.retry_waiting()
    check(w3._stop_calls >= 2, f"重试等待重新发出停止请求 (calls={w3._stop_calls})")
    check(wait_until(app, lambda: bool(f3), timeout=2.0), "重试后 worker 停止完成")
    check(ctl3.is_shutdown_completed(), "重试等待后退出完成")
    win3.deleteLater()

    print("  [A4] 强制退出标记: 独立原子文件/不经 SQLite/失败不退出")
    mroot = base / "marker_root"
    mroot.mkdir(parents=True, exist_ok=True)
    # 不创建 catalog.db，fake sqlite3.connect 不可用也证明不经 SQLite
    orig_connect = sqlite3.connect

    def no_sqlite(*a, **k):
        raise AssertionError("marker path must not touch SQLite")

    sqlite3.connect = no_sqlite
    try:
        ok, err, mpath = write_forced_exit_marker(
            mroot, ["识别线程", "导入线程"], extra={"test": "marker"})
    finally:
        sqlite3.connect = orig_connect
    check(ok and mpath.is_file(), f"无 SQLite 也能写标记 ({err})")
    doc = json.loads(mpath.read_text(encoding="utf-8"))
    check(doc.get("workers") == ["识别线程", "导入线程"]
          and isinstance(doc.get("pid"), int)
          and doc.get("timestamp") and doc.get("library") == str(mroot),
          f"标记内容含时间戳/pid/workers ({doc})")
    check(not list(mroot.glob(".forced_exit.marker.*.tmp")), "标记落定后无 tmp 残留")

    # 强制退出: 标记成功才调用 exit_func(1)
    exits = []
    ok2, err2 = force_exit_with_marker(
        mroot, ["w"], exit_func=lambda code: exits.append(code))
    check(ok2 and exits == [1], "标记成功后调用 exit(1)（stub）")

    # 标记写失败: 用目录占住目标名（真实文件系统错误）→ 不退出/不删不改/无 tmp
    badroot = base / "marker_bad_root"
    badroot.mkdir(parents=True, exist_ok=True)
    bad_target = badroot / ".forced_exit.marker"
    bad_target.mkdir()
    (bad_target / "keep.txt").write_text("keep", encoding="utf-8")
    exits2 = []
    ok3, err3 = force_exit_with_marker(
        badroot, ["w"], exit_func=lambda code: exits2.append(code))
    check(not ok3 and bool(err3) and exits2 == [],
          f"标记写失败不退出 ({err3[:80]})")
    check(bad_target.is_dir() and (bad_target / "keep.txt").read_text(
        encoding="utf-8") == "keep",
          "标记写失败不破坏既有目标")
    check(not list(badroot.glob(".forced_exit.marker.*.tmp")),
          "标记写失败清理本次 tmp")

    # controller.force_exit 写标记失败: 不调 flush/close、不退出
    class FakeLibRoot:
        def __init__(self):
            self.root = badroot
            self.flush_calls = 0
            self.close_calls = 0

        def flush_sidecars(self):
            self.flush_calls += 1
            raise AssertionError("force exit must not flush")

        def close(self):
            self.close_calls += 1
            raise AssertionError("force exit must not close")

    win4 = QWidget()
    win4.lib = FakeLibRoot()
    win4.pages = {}
    win4.status_chip = QLabel("")
    win4.library_changed = Signal()
    ctl4 = AppController(win4)
    ok4, err4 = ctl4.force_exit(["w"])
    check(not ok4 and win4.lib.flush_calls == 0 and win4.lib.close_calls == 0,
          "controller.force_exit 失败时不 flush/不关 SQLite")
    ctl4._vid_timer.stop()
    ctl4._sc_timer.stop()
    win4.deleteLater()
    app.processEvents()

    # 子进程验证真实 os._exit(1)
    child = textwrap.dedent("""
        import sys, os, json
        sys.path.insert(0, sys.argv[1])
        from app.controller import force_exit_with_marker
        ok, err = force_exit_with_marker(sys.argv[2], ["child-worker"], extra={"from": "subproc"})
        if not ok:
            sys.stderr.write(err); sys.exit(2)
        os._exit(99)   # 不应到达；force_exit_with_marker 自身应 os._exit(1)
    """)
    subroot = base / "marker_sub_root"
    subroot.mkdir(parents=True, exist_ok=True)
    cp = base / "marker_child.py"
    cp.write_text(child, encoding="utf-8")
    r = subprocess.run([sys.executable, str(cp), str(PROJ), str(subroot)],
                       capture_output=True, text=True, timeout=30)
    check(r.returncode == 1,
          f"真实子进程 force_exit 退出码=1 (got {r.returncode}, err={r.stderr[-120:]})")
    check((subroot / ".forced_exit.marker").is_file(),
          "子进程强制退出写出标记文件")
    win4.deleteLater()


def test_real_threads(app, base):
    print("\n[B] 真实线程/子进程停止")
    from PySide6.QtCore import QThread
    from app.db import Library
    import app.media as media
    import app.ui.import_page as ip
    import app.core.scan as scan_mod
    from app import controller as ctl_mod
    import app.core.worker as worker_mod
    import app.ai.recognize_sub as rsub

    print("  [B1] _RootsScanThread.stop（当前目录结束后停，不继续下一目录）")
    calls = []
    orig_scan = scan_mod.scan_increment

    def slow_scan(lib, root):
        calls.append(str(root))
        time.sleep(0.12)
        return {"new": [], "moved": [], "changed": [], "ok": True,
                "error": "", "unchanged": 0, "meta_only": 0, "skipped_hash": 0}

    scan_mod.scan_increment = slow_scan
    try:
        class LStub:
            class _C:
                def close(self):
                    pass
            conn = _C()
        th = ctl_mod._RootsScanThread(LStub(), ["r1", "r2", "r3"])
        got = []
        th.done.connect(lambda n, r: got.append((n, r)))
        th.start()
        t0 = time.monotonic()
        while not calls and time.monotonic() - t0 < 2.0:
            app.processEvents()
            time.sleep(0.005)
        check(bool(calls), "扫描线程开始扫描第一个目录")
        th.stop()
        check(th.wait(2000), "扫描线程在超时内停止")
        app.processEvents()
        check(len(calls) <= 2, f"停止后不再扫描剩余目录 (calls={calls})")
        check(bool(got), f"扫描线程 done 信号回传 (got={got})")
    finally:
        scan_mod.scan_increment = orig_scan

    print("  [B2] ImportThread.request_stop（协作停止：当前照片后停）")
    lib, root, folder, img, pid, sc = make_lib_with_dirty(base, "imp")
    orig_imp = ip.import_files

    def slow_import(lib_, files, mode, dest, region_id, spot_id=None,
                    auto_spot=True, should_stop=None, progress_cb=None):
        done = 0
        for i in range(200):
            if should_stop and should_stop():
                return {"added": done, "skipped_dup": 0, "failed": 0,
                        "cancelled": True}
            done += 1
            if progress_cb:
                progress_cb(done, 200, f"f{i}")
            time.sleep(0.01)
        return {"added": done, "skipped_dup": 0, "failed": 0,
                "cancelled": False}

    ip.import_files = slow_import
    try:
        th2 = ip.ImportThread(lib, [], "ref", None, "GLOBAL")
        done2 = []
        th2.done.connect(lambda s: done2.append(dict(s)))
        th2.start()
        t0 = time.monotonic()
        while time.monotonic() - t0 < 1.0:
            app.processEvents()
            time.sleep(0.01)
            if th2.isRunning() and time.monotonic() - t0 > 0.08:
                break
        check(th2.isRunning(), "导入线程运行中")
        th2.request_stop()
        check(th2.wait(2000), "导入线程请求停止后在有限时间内结束")
        app.processEvents()
        check(bool(done2) and done2[0].get("cancelled") is True,
              f"导入线程 done 带 cancelled ({done2[:1]})")
    finally:
        ip.import_files = orig_imp

    print("  [B3] RecognizeWorker 真实子进程（正常停止 + 强制终止策略）")
    check(worker_mod.RecognizeWorker.STOP_GRACE_S == 3.0
          and worker_mod.RecognizeWorker.TERM_WAIT_S == 2.0,
          "RecognizeWorker 子进程策略默认 3s 宽限 / 2s terminate 等待")

    # 构造临时库，一张待识别照片 + 一张已人工标注照片
    rootr = base / "rec_lib"
    folderr = base / "rec_photos"
    folderr.mkdir(parents=True, exist_ok=True)
    img_p = folderr / "pending.jpg"
    make_img(img_p, 11)
    img_h = folderr / "annotated.jpg"
    make_img(img_h, 12)
    libr = Library(rootr)
    libr.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP1','测试鸟','Test')")
    libr.conn.commit()
    pid_p = libr.add_photo(str(img_p), media.file_hash(img_p), img_p.stat().st_size,
                           img_p.stat().st_mtime, 64, 48, 0)
    pid_h = libr.add_photo(str(img_h), media.file_hash(img_h), img_h.stat().st_size,
                           img_h.stat().st_mtime, 64, 48, 0)
    libr.add_manual_record(pid_h, "TSP1")

    orig_build = rsub.build_worker_cmd
    started_file = base / "rec_started.txt"

    # 子进程 A: 读一条任务 → 标记 started → 睡 0.25s → 回结果 → 等 EOF 退出 0
    child_graceful = textwrap.dedent(f"""
        import sys, time, json
        started = {str(started_file)!r}
        done_any = False
        for line in sys.stdin:
            if not done_any:
                open(started, "w").write("1")
                time.sleep(0.25)
                parts = line.rstrip("\\r\\n").split("\\t")
                pid = int(parts[0])
                print(json.dumps({{"ok": True, "pid": pid, "records": [
                    {{"species_code": "TSP1", "confidence": 0.9, "source": "detect"}}]}}),
                      flush=True)
                done_any = True
            else:
                parts = line.rstrip("\\r\\n").split("\\t")
                pid = int(parts[0])
                print(json.dumps({{"ok": True, "pid": pid, "records": []}}), flush=True)
    """)

    def build_cmd(assets, conf, use_gpu=True, engine="sp"):
        return [sys.executable, "-u", "-c", child_graceful], str(PROJ)

    rsub.build_worker_cmd = build_cmd
    try:
        if started_file.exists():
            started_file.unlink()
        w = worker_mod.RecognizeWorker(libr, PROJ / "assets")
        w.STOP_GRACE_S = 0.3
        w.TERM_WAIT_S = 0.2
        got = []
        w.finished_all.connect(lambda s: got.append(dict(s)))
        w.start()
        check(wait_until(app, lambda: started_file.exists(), timeout=8.0),
              "识别子进程已启动并开始处理任务")
        t_stop = time.monotonic()
        w.stop()
        check(w.wait(5000), "识别线程在停止策略内结束（正常停止路径）")
        app.processEvents()
        check(got and got[0].get("stopped") is True,
              f"识别汇总 stopped=True ({got})")
        check(got and got[0].get("child_exit_code") == 0,
              f"子进程正常退出退出码记录为 0 (got={got[0].get('child_exit_code') if got else None})")
        rec = libr.conn.execute(
            "SELECT count(*) c FROM records WHERE photo_id=?", (pid_p,)).fetchone()["c"]
        check(rec >= 1, "当前照片识别结果在停止前完成落库")
        check(libr.conn.execute(
            "SELECT count(*) c FROM records WHERE photo_id=? AND source='manual'",
            (pid_h,)).fetchone()["c"] >= 1, "人工标注未被停止流程影响")
        check(time.monotonic() - t_stop < 3.0, "正常停止在宽限内完成")
    finally:
        rsub.build_worker_cmd = orig_build

    # 子进程 B: 收一条任务后忽略 stdin 睡眠 → 超宽限被 terminate/kill
    rootf = base / "rec_lib_force"
    folderf = base / "rec_photos_force"
    folderf.mkdir(parents=True, exist_ok=True)
    img_f = folderf / "pending.jpg"
    make_img(img_f, 21)
    libf = Library(rootf)
    libf.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP1','测试鸟','Test')")
    libf.conn.commit()
    pid_f = libf.add_photo(str(img_f), media.file_hash(img_f), img_f.stat().st_size,
                           img_f.stat().st_mtime, 64, 48, 0)
    started_f = base / "rec_started_force.txt"
    child_hang = textwrap.dedent(f"""
        import sys, time
        started = {str(started_f)!r}
        line = sys.stdin.readline()
        open(started, "w").write(line)
        time.sleep(60)
    """)
    rsub.build_worker_cmd = lambda *a, **k: (
        [sys.executable, "-u", "-c", child_hang], str(PROJ))
    try:
        w2 = worker_mod.RecognizeWorker(libf, PROJ / "assets")
        w2.STOP_GRACE_S = 0.35
        w2.TERM_WAIT_S = 0.25
        got2 = []
        w2.finished_all.connect(lambda s: got2.append(dict(s)))
        w2.start()
        check(wait_until(app, lambda: started_f.exists(), timeout=8.0),
              "强制终止场景: 识别子进程已收到任务")
        t0 = time.monotonic()
        w2.stop()
        okstop = w2.wait(5000)
        elapsed = time.monotonic() - t0
        app.processEvents()
        check(okstop, "识别线程强制停止后结束")
        check(elapsed >= 0.30, f"未在宽限前强杀，遵循子进程宽限策略 ({elapsed:.2f}s)")
        check(got2 and got2[0].get("stopped") is True
              and got2[0].get("child_exit_code") is not None,
              f"子进程被终止并记录退出码 ({got2})")
        prow = libf.conn.execute(
            "SELECT rec_fail, path FROM photos WHERE id=?", (pid_f,)).fetchone()
        check(prow is not None and (prow["rec_fail"] or 0) == 0
              and prow["path"] == str(img_f) and img_f.is_file(),
              "强制停止不把在飞照片记失败、不删文件（下次继续待识别）")
    finally:
        rsub.build_worker_cmd = orig_build
    libr.close()
    libf.close()
    lib.close()


def test_mainwindow_close(app, base):
    print("\n[C] 真实 MainWindow closeEvent 退出流（真平台）")
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox
    from app.db import Library
    import app.media as media
    from app.core.sidecar import sidecar_path
    from app.ui.main_window import MainWindow

    lib, root, folder, img, pid, sc = make_lib_with_dirty(base, "ui")
    win = MainWindow(lib, PROJ / "assets")
    # 超时对话框构建（不 exec）检查按钮/文案
    box, b_cont, b_retry, b_force = win._build_timeout_box(["识别线程", "导入线程"], 5.2)
    texts = [b_cont.text(), b_retry.text(), b_force.text()]
    check("继续等待" in texts[0] and "重试等待" in texts[1] and "强制退出" in texts[2],
          f"超时对话框提供三按钮 ({texts})")
    check("识别线程" in box.text() and "导入线程" in box.text()
          and "5.2s" in box.text(),
          f"超时对话框列出剩余 worker 与已等待时长 ({box.text()[:80]})")
    box.deleteLater()

    # 真实模态超时对话框：用 QTimer 在模态事件循环里点按钮，验证返回动作
    clicked_btn = []
    def _click_modal_button(label):
        from PySide6.QtWidgets import QApplication, QPushButton
        w = QApplication.activeModalWidget()
        if w is not None:
            for b in w.findChildren(QPushButton):
                if b.text() == label:
                    clicked_btn.append(label)
                    b.click()
                    return
    QTimer.singleShot(120, lambda: _click_modal_button("重试等待"))
    action = win._ask_timeout_action(["识别线程"], 1.5)
    check(action == "retry" and clicked_btn == ["重试等待"],
          f"真实超时对话框按钮点击返回 retry ({action}, {clicked_btn})")

    # 挂一个永不停止的假识别线程，让关闭走超时 → 强制标记失败 → 继续等待
    fw = FakeWorker("识别线程", never_stop=True)
    win._ctl.stop_wait_per_worker = 0.12
    win._ctl.stop_wait_total = 0.3
    calls = {"ask": 0, "confirm": 0, "marker_fail": [], "flush": [], "close": []}
    orig_flush = lib.flush_sidecars
    orig_close = lib.close
    lib.flush_sidecars = lambda: (calls["flush"].append(time.monotonic()),
                                  orig_flush())[1]
    lib.close = lambda: (calls["close"].append(time.monotonic()), orig_close())[1]
    win._ctl.worker = fw
    win._ask_timeout_action = lambda remaining, elapsed: (
        calls.update(ask=calls["ask"] + 1) or
        ("force" if calls["ask"] == 1 else "continue"))
    win._confirm_force_exit = lambda remaining: (calls.update(confirm=calls["confirm"] + 1) or True)
    win._show_marker_write_failed = lambda err: calls["marker_fail"].append(str(err))

    # 用目录占住 marker 名，模拟标记写失败（真实文件系统错误）
    bad_marker = root / ".forced_exit.marker"
    bad_marker.mkdir()
    win.close()
    check(win._closing_started, "closeEvent 首次被拦截并启动异步退出")
    check(not win._allow_close, "worker 未停时不放行关闭")
    ok_progress = wait_until(
        app, lambda: "正在停止后台任务" in win.status_chip.text()
        or bool(calls["marker_fail"]), timeout=1.0)
    check(ok_progress, f"状态栏显示停止进度或进入超时提示 ({win.status_chip.text()!r})")
    # 触发第一次超时：force → 标记失败 → 提示 → 回到等待对话框（第二次选择 continue）
    # 第二次选择 continue 前让 fake worker 停止
    def stop_after_force_fail():
        if calls["marker_fail"] and not fw._stop_time is not None:
            pass
    # 轮询等待 marker_fail 被调用后让 worker 结束，再由 continue 完成
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and not calls["marker_fail"]:
        app.processEvents()
        time.sleep(0.01)
    check(calls["ask"] >= 1 and calls["confirm"] == 1,
          f"强制退出前有二次确认 ({calls})")
    check(bool(calls["marker_fail"]),
          f"标记写失败提示用户 ({calls['marker_fail'][:1]})")
    check(calls["flush"] == [] and calls["close"] == []
          and not win._allow_close and fw.isRunning(),
          "标记写失败不退出/不 flush/不关库，worker 仍受控")
    check(bad_marker.is_dir(), "标记失败不破坏目录占位")
    fw._finished_override = True      # worker 随后真实结束（模拟继续等待中结束）
    wait_until(app, lambda: win._allow_close, timeout=3.0)
    check(win._allow_close, "继续等待后 worker 停止 → 完成并放行关闭")
    check(bool(calls["flush"]) and bool(calls["close"])
          and calls["flush"][0] <= calls["close"][0],
          "放行关闭前完成 flush 再关库")
    check(sc.is_file() and lib.sidecar_dirty_count() == 0,
          "关闭流程写出 sidecar 并清 dirty")
    check(calls["ask"] >= 2, f"标记失败后回到等待对话框 ({calls['ask']})")
    # 清理占位目录 / 窗口
    try:
        bad_marker.rmdir()
    except OSError:
        pass
    win.deleteLater()
    app.processEvents()

    print("  [C2] 无 worker 时同步完成关闭（兼容现有 close() 调用）")
    win2 = MainWindow(lib, PROJ / "assets")
    win2._ctl.stop_wait_per_worker = 0.1
    win2._ctl.stop_wait_total = 0.3
    win2.close()
    check(win2._allow_close, "无后台 worker 时 close 同步完成并放行")
    check(win2._ctl.is_shutdown_completed(), "无 worker 时 shutdown_completed")
    # 主连接被关闭后经 Library.conn 懒重连仍可查询（非进程退出场景兼容）
    n = lib.conn.execute("SELECT COUNT(*) c FROM photos").fetchone()["c"]
    check(n >= 1, f"关闭后 Library.conn 可懒重连查询 ({n})")
    win2.deleteLater()
    app.processEvents()


JOINT_CHILD = r'''
import json, os, shutil, sys
from pathlib import Path
PROJ = Path(sys.argv[1])
root = Path(sys.argv[2])
folder = Path(sys.argv[3])
base = Path(sys.argv[4])
sys.path.insert(0, str(PROJ))
from app.db import Library
from app.core import db_safety as S
from app.core import ops_journal as J
import app.media as media
from app.controller import force_exit_with_marker

lib = Library(root)
lib.conn.execute("INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP1','Test','Test')")
lib.conn.commit()
bcur = lib.conn.execute("INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')")
batch = int(bcur.lastrowid)
lib.conn.commit()

# 人工标注照片 A + 鸟点 + 持久 dirty（未 flush）
img_a = folder / "a.jpg"
pid_a = lib.add_photo(str(img_a), media.file_hash(img_a), img_a.stat().st_size,
                      img_a.stat().st_mtime, 64, 48, batch)
lib.add_manual_record(pid_a, "TSP1")
lib.set_rating([pid_a], 4)
sid = lib.create_spot("联合测试点", 30.1, 121.1, "备注", short_name="联", city="上海市")
lib.set_photo_spot(pid_a, sid)
lib.update_spot(sid, name="退出时改点名")
# 追加一条人工确认记录（重命名/对账后必须仍在）
lib.conn.execute(
    "UPDATE records SET confirmed_code='TSP1' WHERE photo_id=? AND source='manual'",
    (pid_a,))
lib.conn.commit()
lib._mark_dirty_tx(spot_id=sid, commit=True)

# ops_journal 1: import_copy dst_ready（src 保留、dst 已复制、DB 未登记）
src_imp = base / "imports" / "imp_src.jpg"
dst_imp = folder / "imp_dst.jpg"
shutil.copyfile(src_imp, dst_imp)
h_imp = S.sha256_file(dst_imp)
op_imp = J.create_operation(root, "import_copy", [{
    "idx": 0, "src": str(src_imp), "dst": str(dst_imp),
    "expected_hash": h_imp, "size": dst_imp.stat().st_size,
    "mtime": dst_imp.stat().st_mtime, "width": 64, "height": 48,
    "batch_id": batch, "state": "dst_ready",
    "final_identity": S.current_identity(dst_imp),
}], state="running")

# ops_journal 2: copy_export part_ready（part 已写完整、尚未 rename 到 final）
exp_part = base / "export" / "card.jpg.part"
exp_final = base / "export" / "card.jpg"
h_exp = S.sha256_file(exp_part)
op_exp = J.create_operation(root, "copy_export", [{
    "idx": 0, "part": str(exp_part), "dst": str(exp_final),
    "expected_hash": h_exp, "state": "part_ready",
    "part_identity": S.current_identity(exp_part),
}], state="running")

# ops_journal 3: rename_batch verified（src 尚未改名，DB path 仍为 src）
src_ren = folder / "ren_old.jpg"
dst_ren = folder / "ren_new.jpg"
h_ren = S.sha256_file(src_ren)
pid_ren = lib.add_photo(str(src_ren), h_ren, src_ren.stat().st_size,
                        src_ren.stat().st_mtime, 64, 48, batch)
lib.conn.commit()
op_ren = J.create_operation(root, "rename_batch", [{
    "idx": 0, "photo_id": pid_ren, "src": str(src_ren), "dst": str(dst_ren),
    "expected_hash": h_ren, "state": "verified",
    "src_identity": S.current_identity(src_ren),
}], state="running")

report = {
    "pid_a": pid_a, "pid_ren": pid_ren, "sid": sid, "batch": batch,
    "h_imp": h_imp, "h_exp": h_exp, "h_ren": h_ren,
    "dirty": lib._sidecar_dirty_load(),
    "sidecar_exists_before_exit": (folder / ".birdtrace.json").exists(),
}
(base / "child_report.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

# 真实强制退出: 写独立原子标记后 os._exit(1)，不 flush/不关库
ok, err = force_exit_with_marker(
    root, ["识别线程", "导入线程", "常用目录扫描线程"],
    extra={"from": "joint-child"})
if not ok:
    sys.stderr.write("marker failed: " + err)
    sys.exit(2)
'''


def test_joint_forced_exit_recovery(app, base):
    print("\n[D] 联合验证: 强制退出 → 下次启动 B1 startup_gate + B3 dirty/ops_journal")
    from app.core import db_safety as S
    from app.core import db_recovery as R
    from app.db import Library
    from app.core.sidecar import sidecar_path

    root = base / "joint_root"
    folder = root / "photos"
    folder.mkdir(parents=True, exist_ok=True)
    base_imports = base / "imports"
    base_export = base / "export"
    base_imports.mkdir(parents=True, exist_ok=True)
    base_export.mkdir(parents=True, exist_ok=True)
    # 原始文件（由父进程准备，子进程复制/操作）
    make_img(folder / "a.jpg", 31)
    make_img(folder / "ren_old.jpg", 32)
    make_img(base_imports / "imp_src.jpg", 33)
    make_img(base_export / "card.jpg.part", 34)

    child_py = base / "joint_child.py"
    child_py.write_text(JOINT_CHILD, encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-X", "utf8", str(child_py), str(PROJ), str(root),
         str(folder), str(base)],
        cwd=str(PROJ), capture_output=True, text=True, timeout=90)
    check(r.returncode == 1,
          f"子进程强制退出 os._exit(1) (got {r.returncode}, stderr={r.stderr[-200:]})")
    report = json.loads((base / "child_report.json").read_text(encoding="utf-8"))
    P = S.lib_paths(root)
    check(P["forced"].is_file(), "强制退出后 .forced_exit.marker 存在")
    check(not list(root.glob(".forced_exit.marker.*.tmp")), "无标记 tmp 残留")
    marker_doc = json.loads(P["forced"].read_text(encoding="utf-8"))
    check(marker_doc.get("workers") == ["识别线程", "导入线程", "常用目录扫描线程"]
          and marker_doc.get("from") == "joint-child",
          f"强制退出标记内容完整 ({marker_doc})")
    check(not (folder / ".birdtrace.json").exists()
          and report["sidecar_exists_before_exit"] is False,
          "强制退出前未 flush sidecar")
    check(str(folder) in report["dirty"] and len(report["dirty"]) >= 1,
          f"强制退出前持久 dirty 已落库 ({report['dirty']})")
    journals_before = sorted(p.name for p in (root / "ops_journal").glob("*.json"))
    check(len(journals_before) == 3,
          f"强制退出时 3 个进行中 ops_journal 保留 ({journals_before})")
    check((folder / "a.jpg").is_file() and (base_imports / "imp_src.jpg").is_file()
          and (folder / "imp_dst.jpg").is_file()
          and (base_export / "card.jpg.part").is_file()
          and (folder / "ren_old.jpg").is_file(),
          "强制退出后各类源/临时文件仍在")

    ui = StubStartupUI()
    gate = R.startup_gate(root, ui=ui, library_factory=lambda rr: Library(rr))
    check(gate.status == "ready" and gate.library is not None,
          f"下次启动 startup_gate ready ({gate.status}/{gate.reason}, blocked={ui.blocked[:1]})")
    check(not P["forced"].exists(), "T14 恢复完成后删除 .forced_exit.marker")
    check(not P["marker"].exists(), "无残留恢复标记")
    lib = gate.library
    # ops_journal 收敛: 全部日志删除、无 needs_attention、文件操作正确且无文件丢失
    journals_after = sorted(p.name for p in (root / "ops_journal").glob("*.json"))
    check(journals_after == [], f"ops_journal 全部对账收敛删除 ({journals_after})")
    check(not (root / "_needs_attention.json").exists(),
          "无 needs_attention 人工项")
    check((base_imports / "imp_src.jpg").is_file()
          and (folder / "imp_dst.jpg").is_file(),
          "import_copy: src 未被误删、dst 保留")
    imp_row = lib.conn.execute(
        "SELECT id, file_hash FROM photos WHERE path=?",
        (str(folder / "imp_dst.jpg"),)).fetchone()
    check(imp_row is not None and imp_row["file_hash"] == report["h_imp"],
          f"import_copy: 受限 INSERT 补登记照片 (row={dict(imp_row) if imp_row else None})")
    check((base_export / "card.jpg").is_file()
          and not (base_export / "card.jpg.part").exists(),
          "copy_export: part 落定 final、part 清理")
    check((folder / "ren_new.jpg").is_file()
          and not (folder / "ren_old.jpg").exists(),
          "rename_batch: 文件从 src 改名为 dst（未复制/丢失）")
    ren_row = lib.conn.execute(
        "SELECT path, file_hash FROM photos WHERE id=?",
        (report["pid_ren"],)).fetchone()
    check(ren_row is not None and ren_row["path"] == str(folder / "ren_new.jpg")
          and ren_row["file_hash"] == report["h_ren"],
          f"rename_batch: DB path 同步到 dst ({dict(ren_row) if ren_row else None})")
    # 人工标注保留
    a_row = lib.conn.execute(
        "SELECT id, path, file_hash, rating FROM photos WHERE id=?",
        (report["pid_a"],)).fetchone()
    check(a_row is not None and a_row["path"] == str(folder / "a.jpg")
          and a_row["rating"] == 4 and (folder / "a.jpg").is_file(),
          f"照片 A 记录/评分/文件保留 ({dict(a_row) if a_row else None})")
    rec = lib.conn.execute(
        "SELECT source, confirmed_code FROM records WHERE photo_id=? AND "
        "source='manual'", (report["pid_a"],)).fetchone()
    check(rec is not None and rec["confirmed_code"] == "TSP1",
          f"人工确认记录保留 ({dict(rec) if rec else None})")
    # T8/T12 dirty flush → sidecar 写出带标注与鸟点
    check(sidecar_path(folder).is_file(),
          "T12 持久 dirty flush 写出 sidecar")
    doc = json.loads(sidecar_path(folder).read_text(encoding="utf-8"))
    entry = doc["photos"].get(a_row["file_hash"]) if a_row else None
    check(entry is not None
          and entry.get("rating") == 4
          and entry.get("spot") is not None
          and entry["spot"].get("name") == "退出时改点名"
          and abs(entry["spot"].get("lat") - 30.1) < 1e-6
          and any(r.get("source") == "manual" and r.get("confirmed") == "TSP1"
                  for r in (entry.get("records") or [])),
          f"sidecar 含人工标注/评分/鸟点 ({entry.get('spot') if entry else None})")
    check(lib.sidecar_dirty_count() == 0,
          f"T12 成功后持久 dirty 清空 (left={lib.sidecar_dirty_count()})")
    # 原图库其他照片文件不受影响
    for p in ("a.jpg", "imp_dst.jpg", "ren_new.jpg"):
        check((folder / p).is_file(), f"图库文件保留: {p}")
    lib.close()


def main() -> int:
    os.environ.pop("QT_QPA_PLATFORM", None)
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    platform = app.platformName()
    print("Qt platform:", platform)
    check(platform != "offscreen", f"真平台运行 (platform={platform})")

    base = Path(tempfile.mkdtemp(prefix="bt_b4_exit_"))
    try:
        test_controller_exit(app, base)
        test_real_threads(app, base)
        test_mainwindow_close(app, base)
        test_joint_forced_exit_recovery(app, base)
        print("\nEXIT SUMMARY: %d failed" % len(FAILED))
        print("EXIT RESULT:", "PASS" if not FAILED else "FAIL")
        for f in FAILED:
            print("  FAILED:", f)
        return 0 if not FAILED else 1
    finally:
        try:
            app.processEvents()
        except Exception:
            pass
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
