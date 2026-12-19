# -*- coding: utf-8 -*-
"""post-audit cross-check UI/窗口/线程专项测试（真实 Qt 平台，不跑模型）:
B1 关闭中禁止重建、B2 rebuilding 状态/拒绝新任务/取消恢复，
B3 导入页部分扫描提示，C1 自动预选原子提交，C2 查重批量原子/撤销，
C3/C4 批量分享卡不覆盖/保存失败，C6 单张 XMP 写回失败可见。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
FAILED = {"v": False}


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + str(msg), flush=True)
    if not cond:
        FAILED["v"] = True


def make_jpg(path: Path, color=(120, 160, 90)):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (320, 240), color).save(path, "JPEG", quality=90)
    return path


def add_species(lib, *codes):
    for c in codes:
        lib.conn.execute(
            "INSERT OR IGNORE INTO species(code,cn,en) VALUES(?,?,?)",
            (c, c, c))
    lib.conn.commit()


def settle(app):
    from PySide6.QtCore import QThreadPool
    QThreadPool.globalInstance().waitForDone(3000)
    for _ in range(8):
        app.processEvents()
        time.sleep(0.01)


def test_b1_b2(app, base: Path):
    print("\n[B1/B2] 关闭中禁止重建 / rebuilding 状态禁止新任务 / 取消恢复")
    from PySide6.QtCore import QObject, QThread, QTimer, Signal
    from PySide6.QtWidgets import QLabel, QWidget
    from app.controller import AppController
    from app.ui.settings_page import SettingsPage
    from app.ui import main_window as mw_mod

    class FakeConn:
        def execute(self, *a, **k):
            class R:
                def fetchone(self):
                    return None
            return R()

        def commit(self):
            pass

    class FakeLib:
        def __init__(self, root):
            self.root = root
            self.store = {}
            self.conn = FakeConn()

        def get_setting(self, k, default=""):
            return self.store.get(k, default)

        def set_setting(self, k, v):
            self.store[k] = v

        def sidecar_dirty_count(self):
            return 0

    class Host(QObject):
        library_changed = Signal()

        def __init__(self):
            super().__init__()
            self.lib = FakeLib(base / "b_lib")
            self.pages = {}
            self.status_chip = QLabel("")
            self._ctl = None

    class FakeWorker(QThread):
        def __init__(self, never=False):
            super().__init__()
            self._never = never
            self._stop = False
            self._force = False
            self.stop_calls = 0

        def stop(self):
            self.stop_calls += 1
            self._stop = True

        def run(self):
            while not self._force:
                if not self._never and self._stop:
                    break
                time.sleep(0.005)

        def force_end(self):
            self._force = True

    # ---- B1: 正式关闭已开始 → stop_for_rebuild 返回 shutdown_in_progress，
    #          _rebuild_window 立即返回且绝不构造 MainWindow ----
    h = Host()
    ctl = AppController(h)
    h._ctl = ctl
    ctl._shutting_down = True
    old = QWidget()
    old.lib = h.lib
    old.assets = PROJ / "assets"
    old._ctl = ctl
    old.status_chip = QLabel("")
    old.pages = {}
    old.hidden = False
    old.hide = lambda: setattr(old, "hidden", True)
    built = []
    asked = []
    orig_mw = mw_mod.MainWindow

    class NeverNew:
        def __init__(self, *a, **k):
            built.append(1)

    mw_mod.MainWindow = NeverNew
    try:
        class DS:
            def __init__(self):
                self.win = old
                self._last_rebuild_result = {}
                self._closed = False

            def _ask_rebuild_timeout(self, res):
                asked.append(res)
                return "retry"

        ds = DS()
        ok = SettingsPage._rebuild_window(ds)
        check(ok is False and not built and not asked and not old.hidden,
              "B1: stop_for_rebuild 返回 shutdown_in_progress 时立即终止，不构造新 MainWindow")
        res_b1 = ctl.stop_for_rebuild(timeout_per=0.1, timeout_total=0.2)
        check(res_b1.get("ok") is False
              and res_b1.get("reason") == "shutdown_in_progress",
              f"B1: shutdown_in_progress 状态明确返回 ({res_b1})")
    finally:
        mw_mod.MainWindow = orig_mw
        old.deleteLater()

    # ---- B2: 重建等待期间通过 Qt 事件循环触发新任务→被拒绝；timers 停止；
    #          取消后恢复旧窗口自动任务状态 ----
    h2 = Host()
    ctl2 = AppController(h2)
    h2._ctl = ctl2
    w_never = FakeWorker(never=True)
    ctl2.worker = w_never
    w_never.start()
    time.sleep(0.02)
    probe = {"ran": False, "blocked": None, "sc": None, "vid": None,
             "rec": None, "scan": None, "vid_wake": None, "import_page": None}
    timers_before = (ctl2._sc_timer.isActive(), ctl2._vid_timer.isActive())
    check(timers_before == (True, True), "B2: 初始自动 timer 处于运行状态")

    def on_loop():
        probe["ran"] = True
        probe["blocked"] = ctl2.tasks_blocked()
        probe["sc"] = ctl2._sc_timer.isActive()
        probe["vid"] = ctl2._vid_timer.isActive()
        # 新识别任务
        ctl2.start_recognition()
        probe["rec"] = ctl2.worker is w_never   # 未创建新 worker
        # 自动目录扫描入口
        roots_before = ctl2._roots_thread
        ctl2._auto_scan_roots()
        probe["scan"] = ctl2._roots_thread is roots_before
        # 视频队列唤醒
        ctl2.wake_video_queue()
        probe["vid_wake"] = ctl2._vid_timer.isActive()
        # 导入页新任务入口检查
        from app.ui.import_page import ImportPage
        fake_page = SimpleNamespace(win=h2)
        probe["import_page"] = ImportPage._shutdown_blocks_tasks(fake_page)

    QTimer.singleShot(60, on_loop)
    res = ctl2.stop_for_rebuild(timeout_per=0.15, timeout_total=0.35)
    check(res.get("ok") is False and res.get("timed_out") is True,
          f"B2: 等待超时（旧窗口/线程保留） ({res.get('reason')})")
    check(probe["ran"] and probe["blocked"] is True
          and probe["sc"] is False and probe["vid"] is False,
          f"B2: 重建等待期间处于 rebuilding 独立状态且 timer 已停 ({probe})")
    check(probe["rec"] is True and probe["scan"] is True
          and probe["vid_wake"] is False and probe["import_page"] is True,
          f"B2: 事件循环中触发的新后台任务全部被拒绝 ({probe})")
    check(ctl2.is_rebuilding() is True and ctl2.is_shutting_down() is False,
          "B2: 重建状态独立于正式退出状态（未永久设 _shutting_down）")
    # 用户取消重建 → 恢复旧窗口正常工作状态
    ctl2.cancel_rebuild()
    check(ctl2.is_rebuilding() is False and ctl2.tasks_blocked() is False
          and ctl2._sc_timer.isActive() and ctl2._vid_timer.isActive(),
          "B2: 取消重建后解除 rebuilding 并恢复自动 timer")
    ctl2._vid_timer.stop()
    ctl2.wake_video_queue()
    check(ctl2._vid_timer.isActive(), "B2: 取消后新任务入口恢复可用")
    # 真实 _rebuild_window 超时后取消：旧窗保留、状态解除
    h3 = Host()
    ctl3 = AppController(h3)
    h3._ctl = ctl3
    w3 = FakeWorker(never=True)
    ctl3.worker = w3
    w3.start()
    time.sleep(0.02)
    old3 = QWidget()
    old3.lib = h3.lib
    old3.assets = PROJ / "assets"
    old3._ctl = ctl3
    old3.status_chip = QLabel("")
    old3.pages = {}
    old3.hidden = False
    old3.hide = lambda: setattr(old3, "hidden", True)
    built3 = []
    mw_mod.MainWindow = type("NeverNew3", (), {
        "__init__": lambda self, *a, **k: built3.append(1)})
    try:
        class DS3:
            def __init__(self):
                self.win = old3
                self._last_rebuild_result = {}

            def _ask_rebuild_timeout(self, res):
                return "cancel"

        ok3 = SettingsPage._rebuild_window(DS3())
        check(ok3 is False and not built3 and not old3.hidden
              and ctl3.is_rebuilding() is False
              and ctl3._sc_timer.isActive(),
              "B2: 真实 _rebuild_window 取消后旧窗口保留且恢复工作状态")
    finally:
        mw_mod.MainWindow = orig_mw
        w_never.force_end()
        w_never.wait(3000)
        w3.force_end()
        w3.wait(3000)
        old3.deleteLater()
        settle(app)


def test_b3_import_label(app, base: Path):
    print("\n[B3-UI] 导入页显示部分扫描警告")
    import app.ui.import_page as ipage
    from app.core.importer import ScanResult
    from app.ui.import_page import ImportPage

    class DLib:
        def set_setting(self, *a, **k):
            pass

        def get_setting(self, *a, **k):
            return ""

    class DLbl:
        def __init__(self):
            self.text = ""
            self.tip = ""

        def setText(self, s):
            self.text = s

        def setToolTip(self, s):
            self.tip = s

    class DCheck:
        def isChecked(self):
            return True

    class DBtn:
        def setEnabled(self, v):
            pass

    class DSet:
        def __init__(self):
            self.lib = DLib()
            self.recursive = DCheck()
            self.src_label = DLbl()
            self.status = DLbl()
            self.go_btn = DBtn()
            self._start_preview = lambda: None

    fake = DSet()
    p = base / "b3ui" / "src"
    p.mkdir(parents=True)
    make_jpg(p / "a.jpg")
    res = ScanResult()
    res.append(p / "a.jpg")
    res.errors.append({"path": str(p / "blocked"),
                       "stage": "walk", "error": "PermissionError: denied"})
    orig_scan = ipage.scan_sources
    ipage.scan_sources = lambda paths, rec: res
    try:
        ImportPage._set_sources(fake, [p], folder=True)
    finally:
        ipage.scan_sources = orig_scan
    check("扫描不完整" in fake.src_label.text
          and "blocked" in fake.src_label.tip
          and "扫描不完整" in fake.status.text,
          f"B3: 导入页明确提示部分扫描不完整 ({fake.src_label.text})")


def test_c1_auto_cull(base: Path):
    print("\n[C1] 自动预选 keep/pending/reject 原子提交 + 撤销栈一致")
    # 2026-12-19 随自动预选重做更新: _apply 的新契约是 _plan
    # (keep/reject/pending/unrecognized) + dup_chk + unrec_combo,
    # 不再有 keep_spin/reject_spin/_cands();
    # 识别不到鸟选「待定」时 pending 与 keep/reject 进同一事务。
    from app.db import Library
    from app.core.mark_undo import MarkUndo
    from app.ui.auto_cull_dialog import AutoCullDialog
    import app.media as media
    lib = Library(base / "c1_lib")
    add_species(lib, "TSP")
    bid = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
    pids = []
    for i in range(3):
        p = make_jpg(base / "c1_src" / f"{i}.jpg", color=(i * 40, 80, 120))
        pids.append(lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                                  p.stat().st_mtime, 320, 240, bid))
    lib.conn.commit()

    class DLbl:
        def __init__(self):
            self.text = ""

        def setText(self, s):
            self.text = s

        def setVisible(self, v):
            pass

    class DChk:
        def __init__(self, on):
            self._on = bool(on)

        def isChecked(self):
            return self._on

    class DCombo:
        def __init__(self, data):
            self._data = data

        def currentData(self):
            return self._data

    class DStub:
        def __init__(self):
            self.lib = lib
            self._plan = {
                "keep": {pids[0]: "exact_earliest"},
                "reject": {pids[2]: "exact_dup"},
                "pending": {},              # 预留, 由界面按用户选择填
                "unrecognized": [pids[1]],  # 识别不到鸟那张
            }
            self.dup_chk = DChk(True)       # 「建议不要」复选框默认勾选
            self.unrec_combo = DCombo("none")
            self.note_lab = DLbl()
            self.plan = None
            self.accepted = False

        def accept(self):
            self.accepted = True

    # 注入 reject 更新失败 → keep/pending(识别不到鸟·待定)/reject 三组
    # 同一事务必须整体回滚, 且不留撤销步
    try:
        st = DStub()
        st.unrec_combo = DCombo("pending")
        lib.conn.execute(
            "CREATE TRIGGER fail_autocull BEFORE UPDATE OF pick ON photos "
            "WHEN OLD.id=%d AND NEW.pick='reject' "
            "BEGIN SELECT RAISE(ABORT, 'injected autocull'); END" % pids[2])
        lib.conn.commit()
        AutoCullDialog._apply(st)
        picks = [r["pick"] or "" for r in lib.conn.execute(
            "SELECT pick FROM photos WHERE id IN (?,?,?) ORDER BY id", pids)]
        mu = MarkUndo.get(lib)
        check(picks == ["", "", ""] and st.accepted is False
              and mu.can_undo() is False and "失败" in st.note_lab.text
              and st.plan is None,
              f"C1: 单组失败整批回滚(pending 同事务)且不留撤销步 "
              f"({picks}, {st.note_lab.text})")
    finally:
        lib.conn.execute("DROP TRIGGER IF EXISTS fail_autocull")
        lib.conn.commit()
    # 正常路径: keep/pending(识别不到鸟·待定)/reject 三组同事务提交
    st2 = DStub()
    st2.unrec_combo = DCombo("pending")
    AutoCullDialog._apply(st2)
    picks2 = {r["id"]: r["pick"] for r in lib.conn.execute(
        "SELECT id, pick FROM photos WHERE id IN (?,?,?)", pids)}
    check(st2.accepted is True and picks2 == dict(zip(pids, [
        "keep", "pending", "reject"])),
        f"C1: 正常路径三组同事务提交 ({picks2})")
    check(st2.plan is not None and st2.plan.get("applied") == {
        "keep": 1, "pending": 1, "reject": 1},
        f"C1: plan 记录实际写入 ({st2.plan and st2.plan.get('applied')})")
    mu = MarkUndo.get(lib)
    check(mu.can_undo() is True and mu.last_kind() == "pick",
          "C1: 成功后仅入栈一步撤销")
    ent = mu.undo()
    picks3 = {r["id"]: r["pick"] or "" for r in lib.conn.execute(
        "SELECT id, pick FROM photos WHERE id IN (?,?,?)", pids)}
    check(ent and ent.get("ok") and ent.get("n") == 3
          and all(v == "" for v in picks3.values()),
          f"C1: 一步撤销还原整批 ({picks3})")
    lib.close()


def test_c2_dup(app, base: Path):
    print("\n[C2] 查重批量采用建议/撤销本次全部 原子语义与失败提示")
    from app.db import Library
    from app.core.mark_undo import MarkUndo
    from app.ui.dup_dialog import DupDialog
    from PySide6.QtWidgets import QMessageBox
    import app.media as media
    lib = Library(base / "c2_lib")
    add_species(lib, "TSP")
    bid = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
    pids = []
    for i in range(4):
        p = make_jpg(base / "c2_src" / f"{i}.jpg", color=(i * 50, 60, 90))
        pids.append(lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                                  p.stat().st_mtime, 320, 240, bid))
    lib.conn.commit()

    def pick_of(pid):
        return lib.conn.execute(
            "SELECT pick FROM photos WHERE id=?", (pid,)).fetchone()["pick"] or ""

    class DStub:
        def __init__(self, groups):
            self.lib = lib
            self._groups = groups
            self._marks = {pid: "" for pid in pids}
            self._orig = {pid: "" for pid in pids}
            self._orig_note = {}
            self._user_keep = {}
            self._ever_dirty = False
            self._rows = []
            self.statuses = []

        def _is_decided(self, g):
            return all(self._marks.get(p, "") in ("keep", "pending", "reject")
                       for p in g["ids"])

        def _eff_keep(self, g):
            return g["keep"]

        def _pick_now(self, pid):
            return self._marks.get(pid, "")

        def _after_change(self, **_kw):
            pass

        def set_status(self, text, *_a, **_k):
            self.statuses.append(str(text))

        def _changed_ids(self):
            return {p for p, v in self._marks.items()
                    if v != self._orig.get(p, "")}

    groups = [
        {"kind": "exact", "key": "g1", "ids": [pids[0], pids[1]],
         "keep": pids[0]},
        {"kind": "exact", "key": "g2", "ids": [pids[2], pids[3]],
         "keep": pids[2]},
    ]
    orig_q = QMessageBox.question
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    try:
        # 1) 全部采用建议：第二组更新失败 → 全批回滚、无撤销步、明确失败
        lib.conn.execute(
            "CREATE TRIGGER fail_dup_all BEFORE UPDATE OF pick ON photos "
            "WHEN OLD.id=%d AND NEW.pick='reject' "
            "BEGIN SELECT RAISE(ABORT, 'injected dup'); END" % pids[3])
        lib.conn.commit()
        st = DStub(groups)
        DupDialog._adopt_all(st)
        mu = MarkUndo.get(lib)
        check(all(pick_of(p) == "" for p in pids)
              and all(v == "" for v in st._marks.values())
              and mu.can_undo() is False
              and any("失败" in s for s in st.statuses),
              f"C2: 全部采用建议失败整批回滚且撤销栈一致 ({st.statuses})")
        lib.conn.execute("DROP TRIGGER fail_dup_all")
        lib.conn.commit()
        # 2) 成功全部采用 → 全 reject + 一步撤销
        st2 = DStub(groups)
        DupDialog._adopt_all(st2)
        check(pick_of(pids[0]) == "" and pick_of(pids[1]) == "reject"
              and pick_of(pids[2]) == "" and pick_of(pids[3]) == "reject"
              and st2._marks[pids[1]] == "reject"
              and st2._marks[pids[3]] == "reject"
              and mu.can_undo() is True,
              "C2: 全部采用建议成功且整批只入栈一步")
        # 3) 撤销本次全部：写回失败 → 整批保持，撤销步丢弃
        st2._orig = {pid: "" for pid in pids}
        st2._orig_note = {}
        # 模拟本次有改动：marks=reject orig=""
        lib.conn.execute(
            "CREATE TRIGGER fail_dup_undo BEFORE UPDATE OF pick ON photos "
            "WHEN OLD.id=%d BEGIN SELECT RAISE(ABORT, 'injected undo'); END"
            % pids[3])
        lib.conn.commit()
        before_undo_can = mu.can_undo()
        DupDialog._undo_all(st2)
        check(pick_of(pids[0]) == "" and pick_of(pids[1]) == "reject"
              and pick_of(pids[2]) == "" and pick_of(pids[3]) == "reject"
              and any("失败" in s for s in st2.statuses)
              and mu.can_undo() == before_undo_can,
              "C2: 撤销本次全部失败保持整批未变且不增加虚假撤销步")
        lib.conn.execute("DROP TRIGGER fail_dup_undo")
        lib.conn.commit()
        st2.statuses.clear()
        DupDialog._undo_all(st2)
        check(all(pick_of(p) == "" for p in pids)
              and all(st2._marks[p] == "" for p in pids)
              and any("已撤销" in s for s in st2.statuses),
              "C2: 撤销本次全部成功还原会话起点值")
        # 4) 单组采用建议原子：pids[2] 已被置 keep，pids[3] 更新失败 → 均不变
        lib.set_pick([pids[2]], "keep")
        lib.conn.execute(
            "CREATE TRIGGER fail_dup_grp BEFORE UPDATE OF pick ON photos "
            "WHEN OLD.id=%d AND NEW.pick='reject' "
            "BEGIN SELECT RAISE(ABORT, 'injected group'); END" % pids[3])
        lib.conn.commit()
        st3 = DStub(groups)
        st3._marks = {pid: pick_of(pid) for pid in pids}
        st3._orig = dict(st3._marks)
        st3._cur_group = lambda: groups[1]
        DupDialog._adopt_group(st3)
        check(pick_of(pids[2]) == "keep" and pick_of(pids[3]) == "",
              "C2: 单组采用建议失败时不部分标记")
        lib.conn.execute("DROP TRIGGER fail_dup_grp")
        lib.conn.commit()
    finally:
        QMessageBox.question = orig_q
        settle(app)
    lib.close()


def test_c3_c4_batch_share(app, base: Path):
    print("\n[C3/C4] 批量分享卡不覆盖已有文件 / save=False 失败准确报告")
    from PySide6.QtCore import QEventLoop
    import app.ui.batch_share_dialog as bs
    from app.ui.batch_share_dialog import _CardsWorker

    src = base / "c34_src"
    p1 = make_jpg(src / "a.jpg")
    p2 = make_jpg(src / "b.jpg", color=(200, 100, 50))
    out_dir = base / "c34_out"
    out_dir.mkdir(parents=True)
    style = {"theme": 0, "res": 0, "lay": 0, "lifer": False,
             "exif": False, "spot": False, "rounded": 0, "name": ""}
    cands = [
        {"cn": "普通翠鸟", "en_name": "Common Kingfisher", "path": str(p1),
         "taken_at": "2026-01-02 10:00:00", "width": 320, "height": 240},
        {"cn": "普通翠鸟", "en_name": "Common Kingfisher", "path": str(p2),
         "taken_at": "2026-01-02 10:01:00", "width": 320, "height": 240},
    ]

    class L:
        def close_thread_conn(self):
            pass

    class Dlg:
        def __init__(self):
            self.lib = L()

        def _card_info(self, row, st):
            return {}

    class FakePM:
        calls = {"n": 0}
        fail_on = set()

        def __init__(self):
            pass

        def save(self, path, fmt=None):
            FakePM.calls["n"] += 1
            if FakePM.calls["n"] in FakePM.fail_on:
                return False
            Path(path).write_bytes(b"PNGDATA")
            return True

    orig_render = bs.render_card
    bs.render_card = lambda *a, **k: FakePM()
    try:
        # 预置同名文件（用户之前生成的卡） → 不得覆盖
        base_name = "2026-01-02_普通翠鸟"
        existing = out_dir / f"{base_name}.png"
        existing.write_bytes(b"USER_EXISTING_CARD")
        FakePM.calls["n"] = 0
        FakePM.fail_on = set()
        w = _CardsWorker(Dlg(), cands, out_dir, style)
        res = []
        loop = QEventLoop()
        w.done.connect(lambda *a: (res.append(a), loop.quit()))
        w.start()
        loop.exec()
        w.wait(5000)
        app.processEvents()
        exported, offline, cancelled, err = res[-1] if res else ([], [], False, "no-done")
        names = sorted(p.name for p in out_dir.glob("*.png"))
        check(existing.read_bytes() == b"USER_EXISTING_CARD"
              and len(exported) == 2 and err == ""
              and str(existing) not in [str(x) for x in exported]
              and any(n.startswith(base_name + "_2") for n in names),
              f"C3: 目标目录已有同名文件不被覆盖，自动改用新名 ({names})")
        check(not list(out_dir.glob("*.part.png")),
              "C3: 临时文件全部清理")

        # save=False：失败张不计入成功、清理临时文件、已成功保留并准确报告部分成功
        out2 = base / "c34_out2"
        out2.mkdir()
        FakePM.calls["n"] = 0
        FakePM.fail_on = {2}
        w2 = _CardsWorker(Dlg(), cands, out2, style)
        res2 = []
        loop2 = QEventLoop()
        w2.done.connect(lambda *a: (res2.append(a), loop2.quit()))
        w2.start()
        loop2.exec()
        w2.wait(5000)
        app.processEvents()
        exported2, offline2, cancelled2, err2 = res2[-1]
        files2 = sorted(p.name for p in out2.iterdir())
        check(len(exported2) == 1 and err2 != ""
              and len(files2) == 1
              and not list(out2.glob("*.part.png"))
              and not list(out2.glob(".*.part.png")),
              f"C4: QPixmap.save 返回 False 视为失败并清理临时文件，保留已成功张 ({files2}, err={err2})")
    finally:
        bs.render_card = orig_render
        settle(app)


def test_c6_rating_failure_ui(app, base: Path):
    print("\n[C6] 单张 XMP 写回失败持久状态 + 查看器/对比弹窗可见")
    from app.db import Library
    from app.core import rating_sync
    from app.ui.viewer import PhotoViewer
    from app.ui.compare_dialog import CompareDialog
    import app.media as media
    lib = Library(base / "c6_lib")
    add_species(lib, "TSP")
    bid = int(lib.conn.execute(
        "INSERT INTO batches(region_id,mode) VALUES('GLOBAL','copy')").lastrowid)
    p = make_jpg(base / "c6_src" / "bird.jpg")
    pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 320, 240, bid)
    lib.add_records(pid, [{"species_code": "TSP", "confidence": 0.9}])
    lib.conn.commit()
    lib.set_setting("rating_writeback", "1")
    orig_write = rating_sync.write_rating_detailed

    def failing_write(path, rating):
        return {"ok": False, "reason": "disk_full", "detail": "injected disk full",
                "changed": False}

    rating_sync.write_rating_detailed = failing_write
    try:
        res = rating_sync.set_rating(lib, [pid], 5)
    finally:
        rating_sync.write_rating_detailed = orig_write
    db_rating = lib.conn.execute(
        "SELECT rating FROM photos WHERE id=?", (pid,)).fetchone()["rating"]
    fail = rating_sync.writeback_failure(lib, pid)
    check(res.get("ok") is False and res.get("failed")
          and db_rating == 5,
          f"C6: 写回失败不撤销库内星级（DB=5），结果明确失败 ({res.get('failed')})")
    check(fail and fail.get("reason") == "disk_full"
          and "disk_full" in (lib.get_setting("xmp_writeback_failures", "")),
          f"C6: 失败原因持久化到库设置/状态 ({fail})")
    # Viewer 可见
    v = PhotoViewer(lib, None, pid, [pid])
    v.show()
    app.processEvents()
    txt = v.wb_lab.text()
    check(v.wb_lab.isVisibleTo(v) and "disk_full" in txt and "5" in txt,
          f"C6: 查看器显示文件写回失败状态 ({txt})")
    v.close()
    v.deleteLater()
    # Compare 可见
    dlg = CompareDialog(lib, None, pid)
    dlg.show()
    app.processEvents()
    hint = dlg.hint_lab.text()
    check("disk_full" in hint, f"C6: 对比弹窗显示文件写回失败状态 ({hint})")
    dlg.close()
    dlg.deleteLater()
    # 成功写回后清除失败状态
    def ok_write(path, rating):
        return {"ok": True, "reason": "unchanged", "detail": "", "changed": False}

    rating_sync.write_rating_detailed = ok_write
    try:
        res2 = rating_sync.set_rating(lib, [pid], 5)
    finally:
        rating_sync.write_rating_detailed = orig_write
    check(res2.get("ok") is True
          and rating_sync.writeback_failure(lib, pid) is None,
          "C6: 后续写回成功后清除失败状态")
    settle(app)
    lib.close()


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication.instance() or QApplication(sys.argv)
    base = Path(tempfile.mkdtemp(prefix="bt_crosscheck_ui_"))
    try:
        test_b1_b2(app, base)
        test_b3_import_label(app, base)
        test_c1_auto_cull(base)
        test_c2_dup(app, base)
        test_c3_c4_batch_share(app, base)
        test_c6_rating_failure_ui(app, base)
    finally:
        settle(app)
        shutil.rmtree(base, ignore_errors=True)
    print("\nCROSSCHECK_UI RESULT:", "FAILED" if FAILED["v"] else "PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
