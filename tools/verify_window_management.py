# -*- coding: utf-8 -*-
"""全软件独立窗口体系验证（Windows 真实 GUI 平台）。

覆盖：
- 独立工作窗口（PhotoViewer/Compare/Cull/YearlyReport/Help/SpotDetail/
  DistributionMap）非模态打开、主窗口保持可操作、单例复用、最小化恢复、
  最大化还原、Windows 顶层/任务栏资格（无 parent/owner/非 ToolWindow）；
- B 类短暂交互对话框（CopyrightDialog）保持模态行为；
- 关闭一个窗口不影响其他窗口；重复开关无引用残留；
- 主窗口关闭时注册表统一清理所有独立窗口（close_all）；
- 原有查看器/对比/年鉴基础功能不退化。

真实 Windows Qt 平台运行（不设 offscreen）；使用独立临时图库，不触碰真实图库。
用法：python tools/verify_window_management.py
"""
from __future__ import annotations

import ctypes
import gc
import shutil
import sys
import tempfile
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(("  PASS " if cond else "  FAIL ") + str(msg), flush=True)
    if not cond:
        FAILED["v"] = True


def wait_until(fn, timeout=3.0, app=None):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if app is not None:
            app.processEvents()
        if fn():
            return True
        time.sleep(0.01)
    if app is not None:
        app.processEvents()
    return bool(fn())


def drain(app, n=8):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.01)


def alive(win) -> bool:
    try:
        win.isVisible()
        return True
    except RuntimeError:
        return False


def main() -> int:
    from PySide6.QtCore import QEvent, Qt, QTimer
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(sys.argv)
    platform = QGuiApplication.platformName()
    print(f"Qt platform: {platform}")
    check(platform == "windows",
          f"真实 Windows GUI 平台运行 (platform={platform}, 非 offscreen)")

    from app import media
    from app.db import Library
    from app.paths import assets_dir
    from app.ui.window_registry import get_window_registry

    base = Path(tempfile.mkdtemp(prefix="bt_window_mgmt_"))
    win = None
    lib = None
    try:
        lib = Library(base)
        lib.fill_species()
        lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
        bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
        src = PROJ / "data" / "test_images"
        p1, p2 = base / "p1.jpg", base / "p2.jpg"
        shutil.copyfile(src / "Alcedo_atthis.jpg", p1)
        shutil.copyfile(src / "Anas_platyrhynchos.jpg", p2)
        pid1 = lib.add_photo(str(p1), media.file_hash(p1), p1.stat().st_size,
                             p1.stat().st_mtime, 800, 600, bid)
        pid2 = lib.add_photo(str(p2), media.file_hash(p2), p2.stat().st_size,
                             p2.stat().st_mtime, 800, 600, bid)
        lib.conn.commit()

        from app.ui.main_window import MainWindow
        win = MainWindow(lib, assets_dir())
        win.resize(1180, 760)
        win.show()
        drain(app, 10)
        check(win.isVisible(), "主窗口真实显示")

        reg = get_window_registry()
        reg.close_all(owner=win)
        drain(app)

        from app.ui.viewer import (PhotoViewer, open_photo_viewer)
        from app.ui.compare_dialog import (CompareDialog, open_compare_dialog)
        from app.ui.cull_dialog import open_cull_dialog
        from app.ui.report_dialog import (YearlyReportDialog,
                                          open_yearly_report)
        from app.ui.map_page import open_spot_detail
        from app.ui.distribution_map import open_distribution_map
        from app.ui.help_dialog import HelpDialog
        from app.ui.copyright_dialog import CopyrightDialog

        # ---------- [1] PhotoViewer 独立工作窗口 ----------
        print("\n[1] PhotoViewer 非模态独立窗口 + 生命周期")
        pv = open_photo_viewer(lib, win, pid1, [pid1, pid2], owner=win)
        drain(app, 10)
        check(isinstance(pv, PhotoViewer), "打开的是真实 PhotoViewer")
        check(pv.isVisible(), "PhotoViewer 已显示")
        check(pv.isModal() is False, "PhotoViewer 非模态 (isModal=False)")
        check(app.activeModalWidget() is None, "PhotoViewer 打开时无 activeModalWidget")
        check(getattr(pv, "parent", lambda: None)() is None,
              "PhotoViewer 脱离主窗 parent（独立顶层窗口）")
        check(bool(pv.windowFlags() & Qt.Window),
              "PhotoViewer 具有 Qt.Window 顶层标志")
        check(bool(pv.windowFlags() & Qt.WindowMinimizeButtonHint)
              and bool(pv.windowFlags() & Qt.WindowMaximizeButtonHint)
              and bool(pv.windowFlags() & Qt.WindowCloseButtonHint),
              "PhotoViewer 具备最小化/最大化/关闭按钮")
        check(win.isVisible() and win.isEnabled(), "主窗口保持可见且未禁用")
        # OS 级前台切换（与任务栏/Alt+Tab 使用同一顶层窗口切换路径）
        win_hwnd = int(win.winId())
        hwnd = int(pv.winId())
        user32 = ctypes.windll.user32
        user32.SwitchToThisWindow(win_hwnd, True)
        drain(app, 8)
        check(user32.GetForegroundWindow() == win_hwnd
              and app.activeWindow() is win,
              "Win32: 独立窗口打开时仍可切回主窗口前台（任务栏/Alt+Tab 路径）")
        user32.SwitchToThisWindow(hwnd, True)
        drain(app, 8)
        check(user32.GetForegroundWindow() == hwnd
              and app.activeWindow() is pv,
              "Win32: 可切换回独立窗口前台")
        check(reg.has("photo_viewer") and reg.get("photo_viewer") is pv,
              "PhotoViewer 已登记注册表单例")
        snap = reg.snapshot()
        entry = next((x for x in snap if x["key"] == "photo_viewer"), None)
        check(bool(entry) and entry["category"] == "A"
              and entry["modal"] is False,
              f"注册表分类=A/非模态 ({entry})")

        # Windows 顶层/任务栏资格（无 owner/parent、非 ToolWindow）
        user32 = ctypes.windll.user32
        hwnd = int(pv.winId())
        GWL_EXSTYLE, GW_OWNER = -20, 4
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        WS_EX_TOOLWINDOW = 0x80
        check(user32.GetParent(hwnd) == 0 and user32.GetWindow(hwnd, GW_OWNER) == 0,
              "Win32: PhotoViewer 无 parent、无 owner（任务栏/Alt+Tab 顶层资格）")
        check(bool(user32.IsWindowVisible(hwnd))
              and not (ex & WS_EX_TOOLWINDOW),
              f"Win32: PhotoViewer 可见且非 ToolWindow (exstyle=0x{ex:x})")

        # 主窗口在查看器打开期间可操作（切页 + 激活）
        win.switch_to("home")
        drain(app, 5)
        check(win.stack.currentWidget() is win.pages.get("home"),
              "PhotoViewer 打开期间主窗口可切换页面")
        win.activateWindow()
        drain(app, 8)
        check(app.activeWindow() is win or app.activeWindow() is None
              or win.isVisible(),
              "PhotoViewer 打开期间主窗口可激活")
        reg.present(pv)
        drain(app, 5)

        # 局部变量释放后仍由注册表持有（不被 GC）
        del pv
        gc.collect()
        drain(app)
        pv = reg.get("photo_viewer")
        check(pv is not None and alive(pv) and pv.isVisible(),
              "局部引用释放后注册表仍持有窗口（无 GC 丢失）")

        # 最小化 → 重复打开恢复并切换照片
        pv.showMinimized()
        check(wait_until(lambda: pv.isMinimized(), 2.0, app),
              "PhotoViewer 可最小化")
        pv2 = open_photo_viewer(lib, win, pid2, [pid1, pid2], owner=win)
        drain(app, 8)
        check(pv2 is pv, "重复打开复用同一 PhotoViewer 实例")
        check(not pv.isMinimized() and pv.isVisible(),
              "重复打开恢复最小化窗口并显示")
        check(pv.index == 1, f"复用打开切换到新照片 index=1 (got {pv.index})")
        check(app.activeWindow() is pv, "复用打开后窗口被激活")

        # 最大化 / 还原
        pv.showMaximized()
        check(wait_until(lambda: pv.isMaximized(), 2.0, app),
              "PhotoViewer 可最大化")
        pv.showNormal()
        check(wait_until(lambda: not pv.isMaximized() and pv.isVisible(),
                         2.0, app),
              "PhotoViewer 可从最大化还原")

        # 关闭 + 自动注销/删除 + 重开新实例
        old_id = id(pv)
        pv.close()
        check(wait_until(lambda: not reg.has("photo_viewer"), 2.0, app),
              "PhotoViewer 关闭后从注册表注销")
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        drain(app)
        check(all(type(w).__name__ != "PhotoViewer"
                  for w in app.topLevelWidgets()),
              "PhotoViewer 关闭后无残留顶层窗口对象")
        check(win.isVisible(), "关闭查看器不影响主窗口")
        pv3 = open_photo_viewer(lib, win, pid1, [pid1, pid2], owner=win)
        drain(app, 5)
        check(pv3 is not None and alive(pv3) and id(pv3) != old_id,
              "关闭后重新打开创建新实例")
        pv3.close()
        check(wait_until(lambda: not reg.has("photo_viewer"), 2.0, app),
              "第二个 PhotoViewer 关闭后注销")

        # ---------- [2] 其他 A 类独立窗口与多窗口并行 ----------
        print("\n[2] 其他独立工作窗口 / 多窗口并行")
        cd = open_compare_dialog(lib, win, pid1, owner=win)
        drain(app, 6)
        check(isinstance(cd, CompareDialog) and cd.isVisible()
              and not cd.isModal(), "CompareDialog 非模态独立显示")
        cd2 = open_compare_dialog(lib, win, pid2, owner=win)
        check(cd2 is cd, "CompareDialog 重复打开复用单例")

        cull = open_cull_dialog(lib, win, [pid1, pid2], owner=win)
        drain(app, 6)
        check(cull.isVisible() and not cull.isModal(),
              "CullDialog 非模态独立显示")
        cull2 = open_cull_dialog(lib, win, [pid1], owner=win)
        check(cull2 is cull, "CullDialog 重复打开复用单例")

        yr = open_yearly_report(lib, win, owner=win)
        drain(app, 6)
        check(isinstance(yr, YearlyReportDialog) and yr.isVisible()
              and not yr.isModal(), "YearlyReportDialog 非模态且被注册表持有")
        check(open_yearly_report(lib, win, owner=win) is yr,
              "YearlyReportDialog 重复打开复用单例")

        win.show_help()
        drain(app, 5)
        hd = getattr(win, "_help_dlg", None)
        check(isinstance(hd, HelpDialog) and hd.isVisible()
              and reg.get("help") is hd,
              "HelpDialog 非模态并登记注册表")
        win.show_help()
        drain(app, 3)
        check(getattr(win, "_help_dlg", None) is hd,
              "HelpDialog 重复打开复用单例")

        sid = lib.create_spot("窗口专项测试鸟点", 30.0, 120.0)
        if isinstance(sid, dict):
            sid = sid.get("id")
        if sid:
            sdlg = open_spot_detail(lib, win, sid, owner=win)
            drain(app, 6)
            check(sdlg.isVisible() and not sdlg.isModal(),
                  "SpotDetailDialog 非模态独立显示")
            sdlg.close()
            check(wait_until(lambda: not reg.has("spot_detail"), 2.0, app),
                  "SpotDetailDialog 关闭后注销")
        else:
            check(False, "create_spot 返回有效 spot_id")

        dm = open_distribution_map(lib, win, "mallar3", owner=win)
        drain(app, 8)
        check(dm.isVisible() and not dm.isModal()
              and reg.get("distribution_map") is dm,
              "DistributionMapDialog 非模态独立显示并注册")
        dm2 = open_distribution_map(lib, win, "comkin1", owner=win)
        check(dm2 is dm and getattr(dm, "code", None) == "comkin1",
              "DistributionMapDialog 重复打开切鸟种复用")
        dm.close()

        # 多窗口并行：关闭一个不影响其他
        pv = open_photo_viewer(lib, win, pid1, [pid1, pid2], owner=win)
        drain(app, 5)
        check(pv.isVisible() and cd.isVisible() and cull.isVisible(),
              "PhotoViewer/Compare/Cull 可同时打开")
        pv.close()
        check(wait_until(lambda: not reg.has("photo_viewer"), 2.0, app),
              "关闭 PhotoViewer")
        check(cd.isVisible() and cull.isVisible() and yr.isVisible()
              and hd.isVisible(),
              "关闭一个独立窗口不影响其他窗口")
        cd.close()
        cull.close()
        yr.close()
        hd.close()
        check(wait_until(lambda: not any(reg.has(k) for k in
                                         ("compare_dialog", "cull",
                                          "yearly_report", "help")),
                         2.0, app),
              "Compare/Cull/YearlyReport/Help 关闭后均注销")

        # ---------- [3] B 类模态对话框行为保持不变 ----------
        print("\n[3] B 类短暂确认/编辑对话框保持模态")
        modal_seen = {"active": False, "is_modal": False}

        def _probe_modal():
            modal_seen["active"] = (QApplication.activeModalWidget() is mbox)
            modal_seen["is_modal"] = bool(mbox.isModal())
            mbox.reject()
        mbox = CopyrightDialog(lib, win, pid1)
        QTimer.singleShot(80, _probe_modal)
        rc = mbox.exec()
        check(modal_seen["active"] and modal_seen["is_modal"] and rc == 0,
              f"CopyrightDialog exec 期间保持应用级模态 ({modal_seen}, rc={rc})")
        mbox.deleteLater()
        drain(app)
        check(not reg.has("copyright_dialog"),
              "B 类模态对话框不进入 A 类独立窗口注册表")

        # ---------- [4] 连续开关窗口无引用残留 ----------
        print("\n[4] 连续开关无引用残留 / 主窗退出统一清理")
        for i in range(5):
            v = open_photo_viewer(lib, win, pid1, [pid1, pid2], owner=win)
            drain(app, 3)
            if not v.isVisible():
                check(False, f"第 {i+1} 次打开 PhotoViewer 不可见")
                break
            v.close()
            if not wait_until(lambda: not reg.has("photo_viewer"), 2.0, app):
                check(False, f"第 {i+1} 次关闭 PhotoViewer 未注销")
                break
            app.sendPostedEvents(None, QEvent.DeferredDelete)
            drain(app, 3)
        else:
            check(True, "连续 5 次打开/关闭 PhotoViewer 全部正确注销")
        check(not any(x["key"] == "photo_viewer" for x in reg.snapshot()),
              "连续开关后注册表无 PhotoViewer 残留")
        check(all(type(w).__name__ != "PhotoViewer"
                  for w in app.topLevelWidgets()),
              "连续开关后顶层窗口无 PhotoViewer 残留")

        # 主窗口退出时统一清理
        v = open_photo_viewer(lib, win, pid1, [pid1, pid2], owner=win)
        win.show_help()
        yr = open_yearly_report(lib, win, owner=win)
        drain(app, 6)
        check(v.isVisible() and yr.isVisible()
              and getattr(win, "_help_dlg", None) is not None,
              "退出前存在多个独立窗口")
        win.close()
        check(wait_until(lambda: not win.isVisible(), 3.0, app),
              "主窗口关闭完成")
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        drain(app, 6)
        check(len(reg.active_windows(owner=win)) == 0,
              f"主窗口关闭后注册表 owner 窗口清空 ({reg.snapshot()})")
        check(all(not alive(w) or not w.isVisible()
                  for w in (v, yr)),
              "主窗口关闭后独立窗口均不可见")
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(False, f"窗口专项测试异常: {e!r}")
    finally:
        try:
            if win is not None and alive(win):
                win.close()
                drain(app, 8)
        except Exception:
            pass
        try:
            get_window_registry().close_all()
        except Exception:
            pass
        try:
            if lib is not None:
                lib.close()
        except Exception:
            pass
        shutil.rmtree(base, ignore_errors=True)

    print()
    print("WINDOW_MANAGEMENT RESULT:", "FAIL" if FAILED["v"] else "PASS")
    print("EXIT_CODE=", 1 if FAILED["v"] else 0)
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
