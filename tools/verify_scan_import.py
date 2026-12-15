# -*- coding: utf-8 -*-
"""常用目录增量扫描→确认→完整导入链路验证。

用户反馈(2026-12): 扫描增量发现新照片后点「导入」只是直接调 import_files
——没带拍摄地区、不启动识别、不走导入进度、不弹挂鸟点对话框, 照片登记进库
了却一直没识别, 看起来就像没导入。
验证: 扫描导入与手动导入走同一条 _launch_import 链路(带地区/鸟点/进度/
识别启动/挂点询问), 且"只出候选、点Yes才导入"的原则不破。

用法: .venv/Scripts/python.exe tools/verify_scan_import.py
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Signal

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def make_img(path: Path, seed: int = 0):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (60 + seed * 7 % 100, 100, 140))
    d = ImageDraw.Draw(im)
    d.ellipse([60 + seed, 50, 260, 190], fill=(230, 200 - seed % 50, 120))
    d.text((10, 10), f"seed{seed}", fill=(255, 255, 255))
    im.save(path, "JPEG")


class WinStub(QObject):
    """轻量主窗口替身: 页面只用到 library_changed 信号与 start_recognition。"""
    library_changed = Signal()

    def __init__(self):
        super().__init__()
        self.recog_calls = 0
        self.lib_changed = 0

    def start_recognition(self):
        self.recog_calls += 1


class FakeImportThread(QObject):
    """ImportThread替身: 记录构造参数; start()不跑线程, done由测试手动emit。"""
    progress = Signal(int, int, str)
    done = Signal(dict)
    instances: list = []

    def __init__(self, lib, files, mode, dest, region_id,
                 spot_id=None, auto_spot=True, parent=None):
        super().__init__(parent)
        self.lib = lib
        self.files = files
        self.mode = mode
        self.dest = dest
        self.region_id = region_id
        self.spot_id = spot_id
        self.auto_spot = auto_spot
        FakeImportThread.instances.append(self)

    def isRunning(self):
        return False

    def start(self):
        pass


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    from app import theme, i18n
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    LIB = PROJ / "data/_scan_import_check"
    if LIB.exists():
        shutil.rmtree(LIB)
    (LIB / "src").mkdir(parents=True)
    from app.db import Library
    lib = Library(LIB)
    # 扫描导入不依赖鸟种表(fill_species可省), 但地区决定识别先验, 必须落库
    lib.set_setting("default_region", "CN-SH")

    import app.ui.import_page as ipage
    from app.ui.import_page import ImportPage
    # 假线程: 只记录构造参数, 不写真库(phot入库与否不在本脚本验证范围)
    ipage.ImportThread = FakeImportThread

    win = WinStub()
    page = ImportPage(lib, None, win)
    lib_changed = []
    win.library_changed.connect(lambda: lib_changed.append(1))

    src = LIB / "src"
    imgs = []
    for i in range(2):
        p = src / f"img{i}.jpg"
        make_img(p, i)
        imgs.append(p)
    from app.core.scan import scan_roots_set
    scan_roots_set(lib, [str(src)])

    calls: list = []          # (title, text) 记录每次question弹窗
    _answer = {"v": QMessageBox.StandardButton.Yes}
    _real_q = QMessageBox.question

    def fake_question(parent, title, text, *a, **k):
        calls.append((title, text))
        return _answer["v"]

    QMessageBox.question = staticmethod(fake_question)

    # ---- [1] 扫描→点Yes→按页面当前设置走 _launch_import ----
    print("\n[1] 扫描增量→点Yes→与手动导入同链路(带地区/鸟点)")
    page._scan_run()
    app.processEvents()
    ths = FakeImportThread.instances
    check(len(ths) == 1, f"创建了1个导入线程 (got {len(ths)})")
    if ths:
        th = ths[0]
        check(sorted(str(p) for p in th.files) == sorted(str(p) for p in imgs),
              f"files恰为2个新文件 (got {[str(p) for p in th.files]})")
        check(th.mode == "ref", f"mode=ref (got {th.mode})")
        check(th.dest is None, f"dest=None (got {th.dest})")
        check(th.region_id == "CN-SH", f"region=CN-SH不再是None (got {th.region_id})")
        sd = page.spot_combo.currentData()
        check(th.spot_id == (sd if isinstance(sd, int) else None),
              f"spot_id与下拉一致 (got {th.spot_id})")
        check(th.auto_spot == (sd == page.AUTO),
              f"auto_spot与下拉一致 (got {th.auto_spot})")
        check(page.status.text().startswith("导入中"),
              f"状态栏报导入中 ({page.status.text()})")
        check(page.scan_status.text().endswith("已开始导入"),
              f"扫描状态带「已开始导入」 ({page.scan_status.text()})")

    # ---- [2] 假线程done信号已连接 _import_done ----
    print("\n[2] done信号→_import_done(隐藏进度/拉识别/发库变化)")
    if ths:
        ths[0].done.emit({"added": 2, "skipped_dup": 0, "failed": 0,
                          "batch_id": -1})
        check("导入完成" in page.status.text(),
              f"状态栏报完成 ({page.status.text()})")
        check(not page.progress.isVisible(), "进度条已隐藏")
        check(win.recog_calls >= 1, f"start_recognition已拉起 (x{win.recog_calls})")
        check(len(lib_changed) >= 1, "library_changed已发射")

    # ---- [3] 确认弹窗文案带设置(地区名+立即开始识别) ----
    print("\n[3] 弹窗文案=按这套设置导入")
    check(len(calls) == 1 and calls[0][0] == "新增文件",
          f"标题=新增文件 (got {[c[0] for c in calls]})")
    if calls:
        txt = calls[0][1]
        check("中国·上海" in txt, f"含地区显示名 ({txt.splitlines()[1:2]})")
        check("立即开始识别" in txt, "含「导入后立即开始识别」")
        check("引用原位置" in txt, "含「引用原位置（文件不动）」")
        check("按GPS自动归点" in txt, f"含鸟点文案 ({txt.splitlines()[2:3]})")

    # ---- [4] 点No→不创建导入线程 ----
    print("\n[4] 点No→只出候选不导入")
    _answer["v"] = QMessageBox.StandardButton.No
    calls.clear()
    page._scan_run()
    app.processEvents()
    check(len(FakeImportThread.instances) == 1,
          f"No后不新建导入线程 (got {len(FakeImportThread.instances)})")
    check(page.scan_status.text().endswith("未导入"),
          f"扫描状态带「未导入」 ({page.scan_status.text()})")
    _answer["v"] = QMessageBox.StandardButton.Yes

    # ---- [5] 手动导入入口回归: 仍先弹地区确认, Yes后走 _launch_import ----
    print("\n[5] 手动导入回归(确认拍摄地区→_launch_import, mode取分段控件)")
    page._set_sources(imgs)
    check(page.go_btn.isEnabled(), "选完来源后按钮可用")
    calls.clear()
    page.go_btn.click()          # ref模式(分段控件默认第0段)
    check(calls and calls[0][0] == "确认拍摄地区",
          f"先弹「确认拍摄地区」 (got {[c[0] for c in calls]})")
    check(len(FakeImportThread.instances) == 2,
          f"Yes后创建导入线程 (got {len(FakeImportThread.instances)})")
    if len(FakeImportThread.instances) == 2:
        th = FakeImportThread.instances[-1]
        check(sorted(str(p) for p in th.files) == sorted(str(p) for p in imgs),
              "files=所选来源")
        check(th.mode == "ref", f"mode取自分段控件=ref (got {th.mode})")
        check(th.dest is None and th.region_id == "CN-SH",
              f"dest/region与页面一致 ({th.dest}, {th.region_id})")
    # copy模式回归: dest从输入框取并转Path
    # (上一条ref导入未emit done, go_btn仍被_launch_import禁用, 测试侧放开)
    dest_dir = LIB / "copy_dest"
    dest_dir.mkdir()
    page.mode_seg.setCurrent(1)
    page.dest_edit.setText(str(dest_dir))
    page.go_btn.setEnabled(True)
    calls.clear()
    page.go_btn.click()
    if len(FakeImportThread.instances) == 3:
        th = FakeImportThread.instances[-1]
        check(th.mode == "copy", f"copy模式mode=copy (got {th.mode})")
        check(th.dest == Path(dest_dir), f"dest转Path (got {th.dest})")
    else:
        check(False, f"copy模式未创建线程 (got {len(FakeImportThread.instances)})")
    page.mode_seg.setCurrent(0)

    QMessageBox.question = _real_q
    if page.preview_thread is not None and page.preview_thread.isRunning():
        page.preview_thread.stop()
        page.preview_thread.wait(5000)

    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
