# -*- coding: utf-8 -*-
"""P0-1/P0-2 确认框真实窗口验证（UI 设计方向规格 10.1 / 附录 C）。

真实 Windows 平台窗口（不设 QT_QPA_PLATFORM），临时图库固定为
data/_confirm_check（绝不触碰真实图库），结束删除该目录。不跑识别模型、
不联网、不部署。

逐项用真实 QMessageBox 构造确认框并断言：
  [1] 鸟种页批量改鸟种（Esc / 点否）——默认 No，取消后库与文件不变
  [2] 时间线批量改鸟种（Esc）——默认 No，取消后库不变
  [3] 批量标注鸟种（点否）——默认 No，取消后不写记录
  [4] 整组改鸟种（点否）——默认 No，取消后整组鸟种不变
  [5] 同步到云端（点否）——默认 No，取消后不启动 SyncTask、不建站/部署
  [6] 写回 XMP（Esc）——默认 No，取消后不调用写回、照片文件逐字节不变
  [7] 识别视频帧（Esc）——默认 No，取消后不抽帧/不建管线、不写记录
  [8] 星级写回照片·有选区分支（点否）——默认 No，取消后不写回、文件不变
  [9] 重新自动评星·缺指标自建框（Esc）——默认按钮为「取消」，取消后不重算

用法: .venv/Scripts/python.exe -X utf8 tools/verify_confirm_dialogs.py
退出码: 0=ALL PASS; 1=有失败
"""
from __future__ import annotations

import gc
import hashlib
import shutil
import sys
from contextlib import contextmanager
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_confirm_check"
FAILED = {"v": False, "n": 0}
NO_STD = None


def check(cond, msg):
    FAILED["n"] += 1
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True
    return bool(cond)


def make_img(path: Path, color):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (160, 120), color)
    d = ImageDraw.Draw(im)
    d.ellipse([20, 20, 140, 100], fill=(240, 215, 130))
    im.save(path, "JPEG", quality=90)
    return path


def file_state(paths):
    out = {}
    for p in paths:
        p = Path(p)
        data = p.read_bytes()
        out[str(p)] = (len(data), hashlib.sha256(data).hexdigest(),
                       p.stat().st_mtime_ns)
    return out


def db_state(lib, pids):
    q = ",".join("?" * len(pids))
    recs = [tuple(r) for r in lib.conn.execute(
        f"SELECT id, photo_id, species_code, confirmed_code, reviewed "
        f"FROM records WHERE photo_id IN ({q}) ORDER BY id",
        pids).fetchall()]
    photos = [tuple(r) for r in lib.conn.execute(
        f"SELECT id, path, file_hash, size, mtime, rating, auto_rating, "
        f"pick, group_id, group_lock, is_video FROM photos "
        f"WHERE id IN ({q}) ORDER BY id", pids).fetchall()]
    return {"records": recs, "photos": photos}


def tree_state(root: Path):
    """临时库文件树快照（忽略 SQLite 主文件及其瞬时 sidecar）。"""
    skip_suffix = (".db", ".db-wal", ".db-shm", ".db-journal",
                   ".sqlite", ".sqlite-wal", ".sqlite-shm")
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.name.endswith(skip_suffix):
            data = p.read_bytes()
            out[p.relative_to(root).as_posix()] = (
                len(data), hashlib.sha256(data).hexdigest())
        elif p.is_dir():
            out[p.relative_to(root).as_posix() + "/"] = None
    return out


class QuestionProbe:
    """把 QMessageBox.question 换成一个真实 QMessageBox 弹窗：

    · 用调用方传入的 buttons / defaultButton 构造真实对话框；
    · 记录默认按钮的 standardButton；
    · 按 mode 发送 Esc 或点击「否」，返回真实 exec() 结果。
    """

    def __init__(self, mode="esc"):
        assert mode in ("esc", "no")
        self.mode = mode
        self.records = []
        self._orig = None

    def __enter__(self):
        from PySide6.QtWidgets import QMessageBox
        self._orig = QMessageBox.question
        QMessageBox.question = staticmethod(self._fake)
        return self

    def __exit__(self, *exc):
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.question = self._orig
        self._orig = None
        return False

    def _fake(self, parent, title, text,
              buttons=None, defaultButton=None, *args, **kwargs):
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QMessageBox
        if buttons is None:
            buttons = QMessageBox.Yes | QMessageBox.No
        box = QMessageBox(parent)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle(str(title))
        box.setText(str(text))
        box.setStandardButtons(buttons)
        if defaultButton is not None \
                and defaultButton != QMessageBox.NoButton:
            box.setDefaultButton(defaultButton)
        rec = {
            "title": str(title), "text": str(text), "mode": self.mode,
            "default_std": None, "default_text": "", "result": None,
        }
        self.records.append(rec)

        def drive():
            db = box.defaultButton()
            if db is not None:
                std = box.standardButton(db)
                rec["default_std"] = int(
                    std.value if hasattr(std, "value") else std)
                rec["default_text"] = db.text().replace("&", "")
            if self.mode == "no":
                b = box.button(QMessageBox.No)
                if b is not None:
                    b.click()
                else:
                    QTest.keyClick(box, Qt.Key_Escape)
            else:
                QTest.keyClick(box, Qt.Key_Escape)

        QTimer.singleShot(0, drive)
        res = box.exec()
        rec["result"] = int(res.value if hasattr(res, "value") else res)
        return res


def expect_no_dialog(records, title_part, label, mode):
    """断言弹出且仅弹出一个确认框：标题含 title_part、默认 No、返回 No。"""
    from PySide6.QtWidgets import QMessageBox
    if not check(len(records) == 1,
                 f"{label}({mode})：弹出 1 个确认框 (got {len(records)})"):
        return None
    r = records[0]
    check(title_part in r["title"],
          f"{label}({mode})：标题含「{title_part}」 ({r['title']!r})")
    check(r["default_std"] == int(QMessageBox.No.value),
          f"{label}({mode})：默认按钮 = No "
          f"(std={r['default_std']}, text={r['default_text']!r})")
    check(r["result"] == int(QMessageBox.No.value),
          f"{label}({mode})：Esc/点否返回 No (result={r['result']})")
    return r


@contextmanager
def stub_picker(code):
    """桩掉选鸟器（真实选鸟器是模态阻塞），只返回目标鸟种。"""
    import app.ui.species_pick as pick_mod
    orig = pick_mod.SpeciesPickDialog

    class _Stub:
        def __init__(self, *a, **k):
            self.selected_code = code

        def exec(self):
            return True

    pick_mod.SpeciesPickDialog = _Stub
    try:
        yield
    finally:
        pick_mod.SpeciesPickDialog = orig


def run_custom_modal(fn, attempts=80):
    """执行会弹自建模态框的操作，记录默认按钮并按 Esc 取消。"""
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMessageBox
    info = {"seen": False, "tries": 0}

    def drive():
        w = QApplication.activeModalWidget()
        if not isinstance(w, QMessageBox):
            info["tries"] += 1
            if info["tries"] < attempts:
                QTimer.singleShot(25, drive)
            else:
                info["error"] = "no modal"
            return
        info["seen"] = True
        info["title"] = w.windowTitle()
        db = w.defaultButton()
        info["default_text"] = db.text() if db is not None else ""
        info["default_is_reject"] = False
        if db is not None:
            role = w.buttonRole(db)
            info["default_role"] = str(role)
            info["default_is_reject"] = (role == QMessageBox.RejectRole)
        info["buttons"] = [b.text() for b in w.buttons()]
        cancel_btn = None
        for b in w.buttons():
            if w.buttonRole(b) == QMessageBox.RejectRole:
                cancel_btn = b
                break
        info["cancel_text"] = cancel_btn.text() if cancel_btn else ""
        # 默认按钮为取消时，Esc 走的是安全分支（等同点取消）
        QTest.keyClick(w, Qt.Key_Escape)
        info["cancel_btn"] = cancel_btn

    QTimer.singleShot(25, drive)
    fn()
    return info


def build_fixture():
    """临时图库 + 合成 JPEG/视频占位（不跑模型、不写真实图库）。"""
    import app.media as media
    from app.db import Library
    from PySide6.QtWidgets import QApplication

    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    (LIB_DIR / "src").mkdir(parents=True)
    lib = Library(LIB_DIR)
    lib.fill_species()
    codes = [r["code"] for r in lib.conn.execute(
        "SELECT code FROM species WHERE IFNULL(cn,'')<>'' "
        "AND IFNULL(en,'')<>'' ORDER BY code LIMIT 5").fetchall()]
    assert len(codes) >= 2, "species catalog empty"
    c1, c2 = codes[0], codes[1]
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]

    paths = {}

    def add(name, color, *, code=None, rating=0, group=None,
            is_video=False):
        p = LIB_DIR / "src" / name
        if is_video:
            p.write_bytes(b"fake-mp4-for-confirm-test")
        else:
            make_img(p, color)
        pid = lib.add_photo(str(p), media.file_hash(p),
                            p.stat().st_size, p.stat().st_mtime,
                            160, 120, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, "2026-06-01 08:00:00"))
        if code:
            lib.add_records(pid, [{"species_code": code,
                                   "confidence": 0.9}])
        if rating:
            lib.conn.execute("UPDATE photos SET rating=? WHERE id=?",
                             (rating, pid))
        if group:
            lib.conn.execute(
                "UPDATE photos SET group_id=?, group_lock=1 WHERE id=?",
                (group, pid))
        if is_video:
            lib.conn.execute(
                "UPDATE photos SET is_video=1, duration=1.0, rec_fail=0 "
                "WHERE id=?", (pid,))
        paths[name] = p
        return pid

    fx = {
        "bs": [add("bs1.jpg", (180, 90, 70), code=c1),
               add("bs2.jpg", (170, 95, 75), code=c1)],
        "tl": add("tl1.jpg", (90, 150, 110), code=c1),
        "ann": add("ann1.jpg", (110, 110, 190)),
        "grp": [add("g1.jpg", (200, 120, 80), code=c1, group="grp1"),
                add("g2.jpg", (195, 125, 85), code=c1, group="grp1")],
        "xmp": add("xmp1.jpg", (80, 160, 190), code=c1, rating=3),
        "rb": add("rb1.jpg", (140, 100, 180), code=c1, rating=4),
        "vid": add("vid1.mp4", None, is_video=True),
        "rr": add("rr1.jpg", (120, 160, 90), code=c1),
    }
    lib.conn.commit()
    return lib, fx, paths, c1, c2


def main() -> int:
    from PySide6.QtCore import QEventLoop, QTimer, Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    from app import i18n, theme
    i18n.set_lang("zh")
    theme.apply_theme(app, "light")

    def pump(ms=120):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()
        app.processEvents()

    lib = None
    win = None
    try:
        lib, fx, paths, c1, c2 = build_fixture()
        print(f"临时图库: {LIB_DIR} | 鸟种 {c1} -> {c2}")

        from app.ui.main_window import MainWindow
        win = MainWindow(lib, PROJ / "assets")
        win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        win.show()
        pump(600)
        win.switch_to("timeline")
        pump(600)
        tl = win.pages["timeline"]
        sp = win.pages["species"]

        # ---------------- [1] 鸟种页批量改鸟种 ----------------
        print("\n[1] 鸟种页批量改鸟种（Esc / 点否）")
        ids = fx["bs"]
        sp._sel = set(ids)
        sp._sel_mode = True
        sp.current_code = c1
        db0 = db_state(lib, ids)
        files0 = file_state([paths[f"bs{i}.jpg"] for i in (1, 2)])
        with stub_picker(c2):
            for mode in ("esc", "no"):
                with QuestionProbe(mode) as probe:
                    sp._batch_change_species()
                expect_no_dialog(probe.records, "批量改鸟种",
                                 "鸟种页批量改鸟种", mode)
                check(db_state(lib, ids) == db0,
                      f"鸟种页批量改鸟种({mode})：取消后数据库不变")
                check(file_state([paths[f"bs{i}.jpg"] for i in (1, 2)])
                      == files0,
                      f"鸟种页批量改鸟种({mode})：取消后照片文件不变")
                check(sp._sel == set(ids),
                      f"鸟种页批量改鸟种({mode})：取消后选区保留")
        sp._sel.clear()
        sp._sel_mode = False

        # ---------------- [2] 时间线批量改鸟种 ----------------
        print("\n[2] 时间线批量改鸟种（Esc）")
        ids = [fx["tl"]]
        tl._selected = set(ids)
        tl._select_mode = True
        db0 = db_state(lib, ids)
        files0 = file_state([paths["tl1.jpg"]])
        with stub_picker(c2), QuestionProbe("esc") as probe:
            tl._batch_change_species()
        expect_no_dialog(probe.records, "批量改鸟种", "时间线批量改鸟种", "esc")
        check(db_state(lib, ids) == db0, "时间线批量改鸟种(esc)：取消后数据库不变")
        check(file_state([paths["tl1.jpg"]]) == files0,
              "时间线批量改鸟种(esc)：取消后照片文件不变")
        check(tl._selected == set(ids), "时间线批量改鸟种(esc)：取消后选区保留")
        tl._selected.clear()
        tl._select_mode = False

        # ---------------- [3] 批量标注鸟种 ----------------
        print("\n[3] 批量标注鸟种（点否）")
        ids = [fx["ann"]]
        sp._sel = set(ids)
        sp._sel_mode = True
        db0 = db_state(lib, ids)
        with stub_picker(c2), QuestionProbe("no") as probe:
            sp._batch_annotate()
        expect_no_dialog(probe.records, "批量标注鸟种", "批量标注鸟种", "no")
        check(db_state(lib, ids) == db0, "批量标注鸟种(no)：取消后不写记录")
        sp._sel.clear()
        sp._sel_mode = False

        # ---------------- [4] 整组改鸟种 ----------------
        print("\n[4] 整组改鸟种（点否）")
        from app.ui.burst_actions import change_group_species
        ids = fx["grp"]
        db0 = db_state(lib, ids)
        files0 = file_state([paths["g1.jpg"], paths["g2.jpg"]])
        with QuestionProbe("no") as probe:
            change_group_species(lib, win, win, ids[0], code=c2)
        expect_no_dialog(probe.records, "整组改鸟种", "整组改鸟种", "no")
        check(db_state(lib, ids) == db0, "整组改鸟种(no)：取消后整组鸟种不变")
        check(file_state([paths["g1.jpg"], paths["g2.jpg"]]) == files0,
              "整组改鸟种(no)：取消后照片文件不变")

        # ---------------- [5] 同步到云端 ----------------
        print("\n[5] 同步到云端（点否；不触发建站/部署）")
        from app.core import site_sync
        import app.ui.sync_task as sync_mod
        site_sync.save_account(lib, "confirm-check-account")
        site_sync.save_token(lib, "confirm-check-token")
        lib.set_setting("cf_pages_project", "confirm-check-never-deploy")
        cfg = site_sync.read_config(lib)
        check(bool(cfg["account"] and cfg["token"]),
              "同步配置就绪（临时测试值）")
        from app.core import static_site as static_site_mod
        start_calls, net_calls = [], []
        raw_start = sync_mod.SyncTask.__dict__["start"]
        orig_build = static_site_mod.build_site
        orig_deploy = site_sync.deploy_folder

        def _fake_start(cls, *a, **k):
            start_calls.append(a)
            return None

        def _blocked(name):
            def _f(*a, **k):
                net_calls.append(name)
                raise AssertionError(f"must not call {name}")
            return _f

        sync_mod.SyncTask.start = classmethod(_fake_start)
        static_site_mod.build_site = _blocked("build_site")
        site_sync.deploy_folder = _blocked("deploy_folder")
        tree0 = tree_state(LIB_DIR)
        try:
            with QuestionProbe("no") as probe:
                tl._sync_site_cloud()
        finally:
            sync_mod.SyncTask.start = raw_start
            static_site_mod.build_site = orig_build
            site_sync.deploy_folder = orig_deploy
        expect_no_dialog(probe.records, "同步到云端", "同步到云端", "no")
        check(not start_calls, f"同步到云端(no)：未调用 SyncTask.start "
                               f"(calls={len(start_calls)})")
        check(not net_calls, f"同步到云端(no)：未调用建站/部署 "
                             f"(calls={net_calls})")
        check(sync_mod.current_task() is None,
              "同步到云端(no)：无同步任务被创建")
        check(tree_state(LIB_DIR) == tree0,
              "同步到云端(no)：临时图库文件树不变")

        # ---------------- [6] 写回 XMP ----------------
        print("\n[6] 写回 XMP（Esc；不改写照片文件）")
        import app.core.xmp_write as xmp_mod
        ids = [fx["xmp"]]
        tl._selected = set(ids)
        tl._select_mode = True
        old_xmp = lib.get_setting("xmp_writeback", "0")
        lib.set_setting("xmp_writeback", "1")
        db0 = db_state(lib, ids)
        files0 = file_state([paths["xmp1.jpg"]])
        backup0 = (LIB_DIR / "xmp_backup").exists()
        xmp_calls = []
        orig_xmp = xmp_mod.maybe_write_for_photo_detail

        def _spy_xmp(lib_, pid):
            xmp_calls.append(pid)
            return {"ok": False, "reason": "spy_blocked", "detail": ""}

        xmp_mod.maybe_write_for_photo_detail = _spy_xmp
        try:
            with QuestionProbe("esc") as probe:
                tl._batch_write_xmp()
            expect_no_dialog(probe.records, "写回 XMP", "写回 XMP", "esc")
            check(not xmp_calls,
                  f"写回 XMP(esc)：未执行写回 (calls={xmp_calls})")
            check(db_state(lib, ids) == db0, "写回 XMP(esc)：取消后数据库不变")
            check(file_state([paths["xmp1.jpg"]]) == files0,
                  "写回 XMP(esc)：取消后照片文件逐字节不变")
            check((LIB_DIR / "xmp_backup").exists() == backup0,
                  "写回 XMP(esc)：未产生 xmp_backup")
        finally:
            xmp_mod.maybe_write_for_photo_detail = orig_xmp
            lib.set_setting("xmp_writeback", old_xmp)
        tl._selected.clear()
        tl._select_mode = False

        # ---------------- [7] 识别视频帧 ----------------
        print("\n[7] 识别视频帧（Esc；不抽帧/不建管线）")
        import app.core.video as video_mod
        ids = [fx["vid"]]
        tl._selected = set(ids)
        tl._select_mode = True
        if hasattr(tl, "_vpipe"):
            delattr(tl, "_vpipe")
        db0 = db_state(lib, ids)
        files0 = file_state([paths["vid1.mp4"]])
        vid_calls = []
        orig_ef = video_mod.extract_frames

        def _spy_extract(*a, **k):
            vid_calls.append(a)
            raise AssertionError("extract_frames must not run after cancel")

        video_mod.extract_frames = _spy_extract
        try:
            with QuestionProbe("esc") as probe:
                tl._batch_identify_videos()
        finally:
            video_mod.extract_frames = orig_ef
        expect_no_dialog(probe.records, "识别视频帧", "识别视频帧", "esc")
        check(not vid_calls,
              f"识别视频帧(esc)：未抽帧 (calls={len(vid_calls)})")
        check(not hasattr(tl, "_vpipe"),
              "识别视频帧(esc)：未创建识别管线")
        check(db_state(lib, ids) == db0,
              "识别视频帧(esc)：取消后不写识别记录")
        check(file_state([paths["vid1.mp4"]]) == files0,
              "识别视频帧(esc)：取消后视频文件不变")
        tl._selected.clear()
        tl._select_mode = False

        # ---------------- [8] 星级写回照片·有选区分支 ----------------
        print("\n[8] 星级写回照片·有选区分支（点否；不写回文件）")
        from app.core import rating_sync
        ids = [fx["rb"]]
        tl._selected = set(ids)
        tl._select_mode = True
        old_rb = lib.get_setting("rating_writeback", "0")
        lib.set_setting("rating_writeback", "1")
        db0 = db_state(lib, ids)
        files0 = file_state([paths["rb1.jpg"]])
        wb_calls = []
        orig_wb = rating_sync.write_back_batch

        def _spy_wb(lib_, targets, **k):
            wb_calls.append(list(targets))
            return {"ok": 0, "failed": 0, "skipped": len(targets)}

        rating_sync.write_back_batch = _spy_wb
        try:
            with QuestionProbe("no") as probe:
                tl._batch_writeback_ratings()
            expect_no_dialog(probe.records, "把星级写回照片",
                             "星级写回照片(有选区)", "no")
            check(not wb_calls,
                  f"星级写回照片(no)：未执行写回 (calls={wb_calls})")
            check(db_state(lib, ids) == db0,
                  "星级写回照片(no)：取消后数据库不变")
            check(file_state([paths["rb1.jpg"]]) == files0,
                  "星级写回照片(no)：取消后照片文件逐字节不变")
        finally:
            rating_sync.write_back_batch = orig_wb
            lib.set_setting("rating_writeback", old_rb)
        tl._selected.clear()
        tl._select_mode = False

        # ---------------- [9] 重新自动评星·缺指标自建框 ----------------
        print("\n[9] 重新自动评星·缺指标自建框（默认取消；Esc）")
        ids = [fx["rr"]]
        tl._selected = set(ids)
        tl._select_mode = True
        db0 = db_state(lib, ids)
        cur_page0 = win.stack.currentWidget()
        info = run_custom_modal(tl._batch_rerate_auto_rating)
        check(info.get("seen"), f"自建框已弹出 (info={ {k:v for k,v in info.items() if k != 'cancel_btn'} })")
        check("重新自动评星" in info.get("title", ""),
              f"自建框标题含「重新自动评星」 ({info.get('title')!r})")
        check(info.get("default_is_reject") is True,
              f"自建框默认按钮角色 = RejectRole "
              f"(role={info.get('default_role')})")
        check(("取消" in info.get("default_text", "")
               or "Cancel" in info.get("default_text", "")),
              f"自建框默认按钮 = 「取消」 ({info.get('default_text')!r})")
        check(db_state(lib, ids) == db0,
              "重新自动评星(自建框 Esc)：取消后不重算、数据库不变")
        check(win.stack.currentWidget() is cur_page0,
              "重新自动评星(自建框 Esc)：取消后不切去补算页")
        tl._selected.clear()
        tl._select_mode = False

        print(f"\n共 {FAILED['n']} 项断言，"
              f"{'ALL PASS' if not FAILED['v'] else 'FAILED'}")
        return 0 if not FAILED["v"] else 1
    finally:
        try:
            if win is not None:
                win.close()
                pump(100)
                from PySide6.QtCore import QThreadPool
                QThreadPool.globalInstance().waitForDone(3000)
                pump(100)
        except Exception:
            pass
        try:
            if lib is not None:
                lib.close()
        except Exception:
            pass
        gc.collect()
        shutil.rmtree(LIB_DIR, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
