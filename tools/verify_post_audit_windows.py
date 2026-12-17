# -*- coding: utf-8 -*-
"""P1-16/17/18/20 窗口/线程生命周期专项测试（真实 Qt 平台，独立临时目录）。"""
from __future__ import annotations

import gc
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import weakref
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
FAILED = {"v": False}


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + str(msg), flush=True)
    if not cond:
        FAILED["v"] = True


class _FakeConn:
    def execute(self, *a, **k):
        class _R:
            def fetchone(self):
                return None
        return _R()

    def commit(self):
        pass


class _FakeLib:
    def __init__(self, root: Path):
        self.root = root
        self.store = {}
        self.conn = _FakeConn()

    def get_setting(self, k, default=""):
        return self.store.get(k, default)

    def set_setting(self, k, v):
        self.store[k] = v

    def sidecar_dirty_count(self):
        return 0


def test_rebuild_state_machine(app, base: Path):
    print("\n[1] P1-16 整窗重建统一后台任务关闭状态机")
    from PySide6.QtCore import QObject, QThread, Signal
    from PySide6.QtWidgets import QLabel, QWidget
    from app.controller import AppController

    class FakeWorker(QThread):
        def __init__(self, delay=0.08, never=False, auto_ms=None):
            super().__init__()
            self._stop_flag = False
            self._force = False
            self.delay = delay
            self.never = never
            self.auto_ms = auto_ms
            self.stop_calls = 0
            self.started_ok = False

        def stop(self):
            self.stop_calls += 1
            self._stop_flag = True

        def request_stop(self):
            self.stop()

        def cancel(self):
            self.stop()

        def run(self):
            self.started_ok = True
            t0 = time.monotonic()
            if self.never and not self._force:
                while not self._force:
                    time.sleep(0.005)
                return
            if self.auto_ms is not None:
                while time.monotonic() - t0 < self.auto_ms / 1000.0:
                    time.sleep(0.005)
                return
            while not self._stop_flag and time.monotonic() - t0 < 30:
                time.sleep(0.005)
            end = time.monotonic() + self.delay
            while time.monotonic() < end:
                time.sleep(0.005)

        def force_end(self):
            self._force = True

    class Host(QObject):
        library_changed = Signal()

        def __init__(self):
            super().__init__()
            self.lib = _FakeLib(base / "lib")
            self.pages = {}
            self.status_chip = QLabel("")

    def make_ctl():
        h = Host()
        return h, AppController(h)

    # 各任务运行中重建：import / recognize / aesthetic / burst / scan
    for kind in ("import", "recognize", "aesthetic", "burst", "scan"):
        h, ctl = make_ctl()
        w = FakeWorker(delay=0.08)
        if kind == "import":
            h.pages["import"] = type("ImpPage", (), {})()
            h.pages["import"].import_thread = w
            h.pages["import"].preview_thread = None
        elif kind == "recognize":
            ctl.worker = w
        elif kind == "aesthetic":
            ctl.aes_worker = w
        elif kind == "burst":
            ctl.burst_worker = w
        elif kind == "scan":
            ctl._roots_thread = w
        w.start()
        time.sleep(0.02)
        t0 = time.monotonic()
        res = ctl.stop_for_rebuild(timeout_per=2.0, timeout_total=3.0)
        dt = time.monotonic() - t0
        check(res.get("ok") is True and not w.isRunning()
              and w.stop_calls >= 1 and dt >= 0.07,
              f"{kind} 运行中重建：等待任务真正结束后成功 (dt={dt:.2f}s)")
        h.deleteLater()

    # 多任务同时运行
    from app.ui import auto_cull_dialog as acd
    h, ctl = make_ctl()
    w_imp = FakeWorker(delay=0.05)
    w_pre = FakeWorker(delay=0.05)
    w_rec = FakeWorker(delay=0.05)
    w_aes = FakeWorker(delay=0.05)
    w_burst = FakeWorker(delay=0.05)
    w_scan = FakeWorker(delay=0.05)
    w_sharp = FakeWorker(delay=0.05)
    w_dp = FakeWorker(delay=0.05)
    w_int = FakeWorker(auto_ms=150)
    imp = type("ImpPage", (), {})()
    imp.import_thread = w_imp
    imp.preview_thread = w_pre
    h.pages["import"] = imp
    settings = type("SetPage", (), {})()
    settings._dp_worker = w_dp
    settings._integrity_worker = w_int
    h.pages["settings"] = settings
    ctl.worker, ctl.aes_worker, ctl.burst_worker = w_rec, w_aes, w_burst
    ctl._roots_thread = w_scan
    acd._LIVE.append(w_sharp)
    for w in (w_imp, w_pre, w_rec, w_aes, w_burst, w_scan, w_sharp, w_dp, w_int):
        w.start()
    time.sleep(0.03)
    try:
        res = ctl.stop_for_rebuild(timeout_per=3.0, timeout_total=4.0)
    finally:
        if w_sharp in acd._LIVE:
            acd._LIVE.remove(w_sharp)
    check(res.get("ok") is True
          and all(not w.isRunning() for w in (w_imp, w_pre, w_rec, w_aes,
                                              w_burst, w_scan, w_sharp, w_dp, w_int)),
          "多任务同时运行：全部真正结束才返回成功")
    h.deleteLater()

    # 超时：保留任务、不伪装成功
    h, ctl = make_ctl()
    w_never = FakeWorker(never=True)
    ctl.worker = w_never
    w_never.start()
    time.sleep(0.02)
    res = ctl.stop_for_rebuild(timeout_per=0.12, timeout_total=1.0)
    check(res.get("ok") is False and res.get("timed_out") is True
          and w_never.isRunning(),
          f"任务超时返回 timed_out 且未销毁仍在运行的线程 ({res.get('names')})")
    res_cancel = ctl.stop_for_rebuild(timeout_per=0.12, timeout_total=1.0,
                                      cancel_cb=lambda: True)
    check(res_cancel.get("cancelled") is True and w_never.isRunning(),
          "用户取消重建返回 cancelled，线程仍保留")
    w_never.force_end()
    check(w_never.wait(3000), "测试清理等待线程退出")
    h.deleteLater()

    # _rebuild_window 真实路径：等待完成后才创建新窗/销毁旧窗
    from app.ui import main_window as mw_mod
    from app.ui.settings_page import SettingsPage
    from PySide6.QtWidgets import QApplication
    h, ctl = make_ctl()
    w = FakeWorker(delay=0.10)
    ctl.aes_worker = w
    old = QWidget()
    old.lib = h.lib
    old.assets = base
    old._ctl = ctl
    old.status_chip = QLabel("")
    old.pages = {}
    old.hidden = False
    old.destroyed_flag = False
    old.hide = lambda: (setattr(old, "hidden", True), QWidget.hide(old))
    old.destroyed.connect(lambda *_: setattr(old, "destroyed_flag", True))
    order = []

    class DummyNew:
        def __init__(self, lib, assets):
            order.append(("new_built", time.monotonic()))
            check(not w.isRunning(), "新窗创建时后台任务已全部结束")
            self.lib, self.assets = lib, assets

        def show(self):
            order.append(("new_show", time.monotonic()))

        def switch_to(self, key):
            order.append(("switch", key))

        def deleteLater(self):
            pass

    orig_mw = mw_mod.MainWindow
    mw_mod.MainWindow = DummyNew
    try:
        w.start()
        time.sleep(0.02)

        class DS:
            def __init__(self):
                self.win = old
                self._last_rebuild_result = {}
                self._dp_worker = None
                self._integrity_worker = None
                self.asked = []

            def _ask_rebuild_timeout(self, res):
                self.asked.append(res)
                return "retry"

        ds = DS()
        t0 = time.monotonic()
        ok = SettingsPage._rebuild_window(ds)
        dt = time.monotonic() - t0
        check(ok is True and dt >= 0.09 and not w.isRunning()
              and old.hidden and any(k == "new_built" for k, _ in order),
              f"真实重建流程：等待任务结束后才隐藏旧窗/构建新窗 (dt={dt:.2f}s)")
    finally:
        mw_mod.MainWindow = orig_mw
    h.deleteLater()

    # _rebuild_window 超时后用户取消：旧窗口保留、不创建新窗
    h, ctl = make_ctl()
    w_never = FakeWorker(never=True)
    ctl.worker = w_never
    old = QWidget()
    old.lib = h.lib
    old.assets = base
    old._ctl = ctl
    old.status_chip = QLabel("")
    old.pages = {}
    old.hidden = False
    old.hide = lambda: setattr(old, "hidden", True)
    built = []
    mw_mod.MainWindow = type("NeverNew", (), {
        "__init__": lambda self, *a, **k: built.append(1)})
    try:
        w_never.start()
        time.sleep(0.02)
        # 加快超时
        ctl.stop_wait_per_worker = 0.10
        ctl.stop_wait_total = 0.30

        class DS2:
            def __init__(self):
                self.win = old
                self._last_rebuild_result = {}
                self._dp_worker = None
                self._integrity_worker = None

            def _ask_rebuild_timeout(self, res):
                return "cancel"

        ds2 = DS2()
        ok = SettingsPage._rebuild_window(ds2)
        check(ok is False and not old.hidden and not built
              and "取消" in old.status_chip.text() or "cancelled" in old.status_chip.text().lower(),
              f"重建超时且用户取消：旧窗口保留、不创建新窗口 (status={old.status_chip.text()})")
    finally:
        mw_mod.MainWindow = orig_mw
        w_never.force_end()
        w_never.wait(3000)
    h.deleteLater()


def test_registry_refs(app, base: Path):
    print("\n[2] P1-17 WindowRegistry 关闭后释放强引用")
    from PySide6.QtCore import QObject
    from PySide6.QtWidgets import QWidget
    from app.ui.window_registry import (WindowRegistry,
                                       reset_window_registry_for_tests)

    class Win(QWidget):
        pass

    class Owner(QObject):
        pass

    reg = WindowRegistry()
    owner = Owner()
    owner_ref = weakref.ref(owner)
    win = Win()
    win_ref = weakref.ref(win)
    reg.open("k", lambda: win, owner=owner, category="A",
             delete_on_close=False)
    check(len(reg._entries) == 1 and len(reg.active_windows()) == 1,
          "打开后注册表持有窗口")
    win.close()
    app.processEvents()
    check(len(reg._entries) == 0 and len(reg._by_key) == 0,
          "关闭（不销毁仅隐藏）后条目与 key 立即清空")
    del win
    del owner
    gc.collect()
    app.processEvents()
    check(win_ref() is None, "关闭后窗口对象可被 GC 回收（无强引用残留）")
    check(owner_ref() is None, "关闭后 owner 对象可被 GC 回收")
    # 多次打开/关闭循环不积累
    for i in range(8):
        o = Owner()
        w = Win()
        reg.open(f"k{i}", lambda _w=w: _w, owner=o, category="A",
                 delete_on_close=False)
        w.show()
        app.processEvents()
        w.close()
        app.processEvents()
        del o, w
        gc.collect()
    check(len(reg._entries) == 0 and len(reg.active_windows()) == 0,
          "多次打开/关闭后注册表无累积")
    # close_all 释放 delete_on_close=False 与 True 窗口/owner
    o = Owner()
    refs = []
    for i in range(3):
        w = Win()
        refs.append(weakref.ref(w))
        reg.open(f"m{i}", lambda _w=w: _w, owner=o, category="A",
                 delete_on_close=(i == 0))
        w.show()
    app.processEvents()
    n = reg.close_all(owner=o)
    app.processEvents()
    check(n == 3 and len(reg._entries) == 0 and len(reg.active_windows()) == 0,
          "close_all 关闭并清空所有条目")
    del w
    gc.collect()
    check(all(r() is None for r in refs), "close_all 后窗口弱引用可回收")
    reset_window_registry_for_tests()


def _mk_lib_photos(base: Path):
    from app.db import Library
    import app.media as media
    lib = Library(base / "lib_win")
    lib.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP','Test','Test')")
    batch = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
    pids = []
    for i in range(3):
        p = base / "photos" / f"p{i}.jpg"
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PROJ / "data/test_images/Alcedo_atthis.jpg", p)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 64, 48, batch)
        lib.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
            "VALUES(?,?,1,0.9,'ai')", (pid, "TSP"))
        lib.conn.commit()
        pids.append(pid)
    return lib, pids


def test_dialog_reuse(app, base: Path):
    print("\n[3] P1-18 Compare/Cull/Spot 单例复用刷新完整上下文与回调")
    from PySide6.QtWidgets import QWidget
    from app.ui.window_registry import (get_window_registry,
                                       reset_window_registry_for_tests)
    from app.ui.compare_dialog import open_compare_dialog
    from app.ui.cull_dialog import open_cull_dialog
    from app.ui.map_page import open_spot_detail
    reset_window_registry_for_tests()
    lib, pids = _mk_lib_photos(base)
    win = QWidget()
    try:
        # Compare
        c_calls = []
        cb1 = lambda r: c_calls.append(("cb1", r))
        cb2 = lambda r: c_calls.append(("cb2", r))
        d1 = open_compare_dialog(lib, win, pids[0], owner=win, on_closed=cb1)
        d2 = open_compare_dialog(lib, win, pids[1], owner=win, on_closed=cb2)
        check(d1 is d2, "Compare 重复打开复用同实例")
        check(getattr(d2, "_on_closed_cb", None) is cb2,
              "Compare 复用后回调更新为新回调（旧回调释放）")
        check(d2.a_idx == max(0, d2.ids.index(pids[1])) if pids[1] in d2.ids else d2.a_idx == 0,
              f"Compare 复用后照片上下文刷新 ({d2.ids}, a_idx={d2.a_idx})")
        d2.close()
        app.processEvents()
        check(not any(x[0] == "cb1" for x in c_calls), "Compare 旧回调未被调用")
        # Cull
        cc = []
        h1 = {"share": lambda ids: cc.append(("h1", ids))}
        h2 = {"collection": lambda ids: cc.append(("h2", ids))}
        cc1 = lambda r: cc.append(("cb1", r))
        cc2 = lambda r: cc.append(("cb2", r))
        k1 = open_cull_dialog(lib, win, pids[:2], owner=win, handlers=h1,
                              on_closed=cc1)
        k2 = open_cull_dialog(lib, win, [pids[2]], owner=win, handlers=h2,
                              on_closed=cc2)
        check(k1 is k2, "Cull 重复打开复用同实例")
        check(k2._ids == [pids[2]] and k2._handlers == h2,
              "Cull 复用后照片列表与 handlers 刷新")
        check(k2.stack.currentIndex() == 0 and k2._ended is False
              and not k2._pick_ops and not k2._rating_ops,
              "Cull 复用后显示状态重置（非小结页/无旧会话改动）")
        check(getattr(k2, "_on_closed_cb", None) is cc2,
              "Cull 复用后回调更新为新回调")
        k2.reject()
        app.processEvents()
        check(not any(x[0] == "cb1" for x in cc), "Cull 旧回调未被调用")
        # SpotDetail
        sp1 = lib.create_spot("SpotA", 31.0, 121.0, "n1")
        sp2 = lib.create_spot("SpotB", 32.0, 122.0, "n2")
        sc = []
        scb1 = lambda d: sc.append(("cb1", d.spot_id))
        scb2 = lambda d: sc.append(("cb2", d.spot_id))
        s1 = open_spot_detail(lib, win, sp1, owner=win, on_finished=scb1)
        s2 = open_spot_detail(lib, win, sp2, owner=win, on_finished=scb2)
        check(s1 is s2, "SpotDetail 重复打开复用同实例")
        check(s2.spot_id == sp2 and not s2.deleted,
              "SpotDetail 复用后 spot_id 刷新")
        texts = " ".join(x.text() for x in s2.head_card.findChildren(type(s2.head_lay.itemAt(0).widget())))
        check("SpotB" in texts, "SpotDetail 复用后显示内容切换为新鸟点")
        check(getattr(s2, "_on_finished_cb", None) is scb2,
              "SpotDetail 复用后回调更新为新回调")
        s2.close()
        app.processEvents()
        check(not any(x[0] == "cb1" for x in sc), "SpotDetail 旧回调未被调用")
    finally:
        win.close()
        reset_window_registry_for_tests()
        lib.close()


def test_yearbook_worker(app, base: Path):
    print("\n[4] P1-20 年鉴导出线程生命周期（取消/异常/窗口关闭）")
    from PySide6.QtCore import QThread
    from app.ui import yearbook_pdf as yp
    from app.ui.yearbook_pdf import _PdfWorker, _ACTIVE_PDF_WORKERS
    orig_write = yp.write_pdf
    td = base / "yb"
    td.mkdir(parents=True)
    lib = type("L", (), {
        "root": td, "close_thread_conn": lambda self: None,
        "store": {}, "get_setting": lambda self, k, default="": self.store.get(k, default),
        "set_setting": lambda self, k, v: self.store.__setitem__(k, v)})()

    # 取消
    def slow_cancel(lib_, year, tmp, pal, cover, progress=None, should_stop=None):
        progress(1, 10)
        for _ in range(100):
            if should_stop and should_stop():
                return None
            time.sleep(0.01)
        return type("Doc", (), {"page_count": 1})()

    yp.write_pdf = slow_cancel
    try:
        tmpf = str(td / "x.pdf.part")
        target = str(td / "x.pdf")
        w = _PdfWorker(lib, "2026", tmpf, target, None, "full")
        done = []
        w.done.connect(lambda *a: done.append(a))
        w.start()
        time.sleep(0.08)
        w.cancel()
        check(w.wait(3000), "取消导出后工作线程真正退出")
        app.processEvents()
        check(done and done[0][0] is False and done[0][1] is True,
              f"取消导出发出取消完成信号 ({done})")
        check(not Path(tmpf).exists() and not Path(target).exists(),
              "取消导出清理临时文件且不生成目标 PDF")
    finally:
        yp.write_pdf = orig_write

    # 异常
    def boom_write(*a, **k):
        raise RuntimeError("injected pdf failure")

    yp.write_pdf = boom_write
    try:
        tmpf = str(td / "e.pdf.part")
        target = str(td / "e.pdf")
        w = _PdfWorker(lib, "2026", tmpf, target, None, "full")
        done = []
        w.done.connect(lambda *a: done.append(a))
        w.start()
        check(w.wait(3000), "导出异常后工作线程真正退出")
        app.processEvents()
        check(done and done[0][0] is False and done[0][2] == 0
              and "injected" in str(done[0][3]),
              f"异常导出发出失败信号并含原因 ({done})")
        check(not Path(tmpf).exists() and not Path(target).exists(),
              "异常导出不残留半截 PDF")
    finally:
        yp.write_pdf = orig_write

    # 正常导出路径（真实 export_yearbook_pdf 接线，stub 渲染）
    def ok_write(lib_, year, tmp, pal, cover, progress=None, should_stop=None):
        Path(tmp).write_bytes(b"%PDF-1.4 stub")
        if progress:
            progress(1, 1)
        return type("Doc", (), {"page_count": 1})()

    yp.write_pdf = ok_write
    orig_opts = yp._Options
    orig_get = yp.QFileDialog.getSaveFileName
    orig_info = yp.QMessageBox.information
    orig_warn = yp.QMessageBox.warning
    msgs = []
    try:
        class FakeOpts:
            def __init__(self, *a, **k):
                pass

            def exec(self):
                return yp.QDialog.Accepted

            def theme_key(self):
                return "light"

            def cover_key(self):
                return "full"

        yp._Options = FakeOpts
        target = str(td / "real.pdf")
        yp.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (target, ""))
        yp.QMessageBox.information = staticmethod(lambda *a, **k: msgs.append(("info", a[-1])))
        yp.QMessageBox.warning = staticmethod(lambda *a, **k: msgs.append(("warn", a[-1])))
        from PySide6.QtWidgets import QWidget as _QW
        win = _QW()
        yp.export_yearbook_pdf(lib, win, "2026")
        win.close()
        check(Path(target).is_file() and Path(target).read_bytes().startswith(b"%PDF"),
              "正常导出生成目标 PDF")
        check(not _ACTIVE_PDF_WORKERS, "导出结束后活动线程集合清空")
    finally:
        yp.write_pdf = orig_write
        yp._Options = orig_opts
        yp.QFileDialog.getSaveFileName = orig_get
        yp.QMessageBox.information = orig_info
        yp.QMessageBox.warning = orig_warn

    # 窗口在导出期间销毁 → 取消导出且不崩溃、线程结束
    from PySide6.QtWidgets import QWidget
    from PySide6.QtCore import QTimer

    def slow_window(lib_, year, tmp, pal, cover, progress=None, should_stop=None):
        for i in range(200):
            if should_stop and should_stop():
                return None
            if progress:
                progress(i + 1, 200)
            time.sleep(0.01)
        return type("Doc", (), {"page_count": 1})()

    yp.write_pdf = slow_window
    try:
        class FakeOpts2(FakeOpts):
            pass
        yp._Options = FakeOpts2
        target = str(td / "closed.pdf")
        yp.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (target, ""))
        yp.QMessageBox.information = staticmethod(lambda *a, **k: msgs.append(("info", "")))
        yp.QMessageBox.warning = staticmethod(lambda *a, **k: msgs.append(("warn", "")))
        win = QWidget()
        # 导出期间销毁窗口（模拟关闭主窗）
        QTimer.singleShot(120, win.deleteLater)
        yp.export_yearbook_pdf(lib, win, "2026")
        app.processEvents()
        check(not Path(target).exists()
              and not Path(target + ".part" + str(os.getpid())).exists(),
              "窗口销毁时取消导出：不生成目标/不残留临时文件")
        check(len(_ACTIVE_PDF_WORKERS) == 0,
              "窗口销毁后导出线程已结束并被清理")
    finally:
        yp.write_pdf = orig_write
        yp._Options = orig_opts
        yp.QFileDialog.getSaveFileName = orig_get
        yp.QMessageBox.information = orig_info
        yp.QMessageBox.warning = orig_warn


def main() -> int:
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv[:1])
    base = Path(tempfile.mkdtemp(prefix="bt_p1_win_"))
    try:
        test_rebuild_state_machine(app, base)
        test_registry_refs(app, base)
        test_dialog_reuse(app, base)
        test_yearbook_worker(app, base)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("\nP1_WINDOWS RESULT:", "FAILED" if FAILED["v"] else "PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
