# -*- coding: utf-8 -*-
"""「同步到云端」非模态改造验证(2026-12-19, RC1 反馈整改):
把模态进度框改为非模态独立进度小窗(app/ui/sync_ui.py)+任务纳管
(app/ui/sync_task.py), 本脚本真实窗口平台逐条验证:
① 触发同步后无任何模态框; 主窗口侧栏导航项在同步期间可点击且真的切页;
② 进度小窗可见、非模态, 进度条在建站阶段随时间变化(非恒定)、全程单调
   不减、最终到 100;
③ 点「后台运行」→ 小窗隐藏、侧栏出现状态条(文字含「同步」);
   点状态条 → 小窗重新显示;
④ 建站阶段点「取消」→ 假 build_site 收到 cancel_check()==True 并抛
   SiteBuildCancelled → 「已取消」通知 → 无模态框 → 状态条消失 →
   可以再次发起同步且成功;
⑤ 成功路径 → 「已同步到云端」+「打开网页」动作的通知; 点动作按钮 →
   (被替换的)QDesktopServices.openUrl 收到的 URL == 假 deploy_folder
   返回的 project_url;
⑥ 失败路径(假 deploy_folder 抛 SyncError("模拟失败")) → 通知含该文字,
   无模态框, 状态条消失;
⑦ 同步进行中再次触发 → 仍只有一个任务线程/一个进度小窗/同一任务对象;
⑧ 同步进行中关闭主窗口 → 退出编排请求取消 → 任务线程在超时内结束、
   无未捕获异常(sys.excepthook/threading.excepthook/Qt 消息处理器)、
   无残留线程、窗口最终关闭;
⑨ 上传阶段取消(假 deploy_folder 的 cancel_check 返回 True 时抛
   SyncCancelled) → 「已取消」通知。
2026-12-19 验收补(截图文件名带 _v2):
⑤b 成功详细汇总窗(非模态 SyncResultWindow): 首行「已同步到云端」+
   正式网址/本次部署/因待定·拒绝·低星未上站张数/低置信提示/离线提示,
   文本区内部滚动不裁切, 浅/深 × 两缩放截图 ui_result_*_v2;
②b 部署等待期取消(假 deploy 抛带说明的 SyncCancelled("已停止等待:…"))
   → 通知文字就是该说明; ④/⑨ 无消息取消 → 通知文字精确=「同步已取消」;
③b 显示状态条后当前选中导航项保持完整可见(main_window 加固)。
⑩ 进度小窗/结果窗都挂主窗口为属主(Qt.Window 旗标, 不拦
   quitOnLastWindowClosed): ⑧ 收尾与新用例——结果窗开着时关闭主
   窗口, 结果窗随放行关闭收掉, 不残留可见的无主顶层窗。
截图: 浅色/深色主题 × 100%/150% 缩放(QT_SCALE_FACTOR 由外部设定,
本脚本分 x100/x150 两种标签各跑一次) → 进度小窗/侧栏状态条/结束通知 PNG。

隔离: 全部走假 read_config / 假 build_site / 假 deploy_folder(monkeypatch
在触发同步之前完成), 绝不联网、绝不触发真实上传; 临时库与夹具图放系统
临时目录, 结束删除。界面语言中文, 不设 QT_QPA_PLATFORM(真窗口)。
本脚本不用嵌套事件循环: 等待一律 pump(processEvents)+QTest/QTimer。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_sync_bg.py
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

EVID = Path(r"D:\tmp2\_rc1_fix_evidence") / "c_sync"
SCALE_TAG = {"1": "x100", "1.0": "x100", "1.5": "x150"}.get(
    os.environ.get("QT_SCALE_FACTOR", "1").strip(), "x" + os.environ.get(
        "QT_SCALE_FACTOR", "1").strip().replace(".", ""))
N_PHOTOS = 40            # 夹具照片数(每张内容唯一)
BUILD_STEP = 0.06        # 假建站每张图的间隔(秒) → 建站阶段约 2.7s
UPLOAD_BUCKETS = 12      # 假上传的桶数(每桶 0.25s → 约 3s)

REC = {"prog": [], "open_urls": [], "deploy_calls": 0, "build_calls": 0,
       "build_cancel_seen": False, "upload_ticks": 0, "build_site_urls": [],
       "deploy_forces": []}
MODE = {"kind": "ok"}   # ok / fail
BOXES: list[str] = []      # 被拦下的 QMessageBox 调用(不应出现)
UNCAUGHT: list[str] = []   # sys/threading excepthook 收集
QT_MSGS: list[tuple[int, str]] = []

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def wait_until(cond, timeout, desc):
    """pump 等待(不嵌套事件循环)。"""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if cond():
                return True
        except RuntimeError:
            pass
        app.processEvents()
        time.sleep(0.02)
    return False


def pump(app, sec):
    t0 = time.time()
    while time.time() - t0 < sec:
        app.processEvents()
        time.sleep(0.01)


def sync_threads():
    return [th for th in threading.enumerate()
            if th.name == "birdtrace-cloud-sync" and th.is_alive()]


def popup_texts():
    from PySide6.QtWidgets import QLabel
    from app.ui.notify_popup import NotifyPopup
    out = []
    for p in list(NotifyPopup._alive):
        try:
            if not p.isVisible():
                continue
            lab = p.findChild(QLabel)
            out.append(lab.text() if lab is not None else "")
        except RuntimeError:
            pass
    return out


def clear_popups():
    from app.ui.notify_popup import NotifyPopup
    for p in list(NotifyPopup._alive):
        try:
            p.close_now()
        except RuntimeError:
            pass


def visible_result_windows():
    from PySide6.QtWidgets import QApplication
    from app.ui.sync_ui import SyncResultWindow
    return [w for w in QApplication.topLevelWidgets()
            if isinstance(w, SyncResultWindow) and w.isVisible()]


def close_result_windows():
    from PySide6.QtWidgets import QApplication
    from app.ui.sync_ui import SyncResultWindow
    for w in list(QApplication.topLevelWidgets()):
        if isinstance(w, SyncResultWindow):
            try:
                w.close()
            except RuntimeError:
                pass


def assert_checked_nav_visible(win, desc):
    """3b 加固断言: 状态条出现后, 当前选中导航项必须完整可见。"""
    from PySide6.QtCore import QPoint
    cur_btn = next((b for b in win._nav_buttons.values()
                    if b.isChecked()), None)
    if cur_btn is None:
        check(False, f"{desc}: 找不到选中导航项")
        return
    vp = win.nav_scroll.viewport()
    top = cur_btn.mapTo(vp, QPoint(0, 0)).y()
    check(0 <= top and top + cur_btn.height() <= vp.height(),
          f"{desc}: 选中导航项完整可见"
          f"(top={top}, h={cur_btn.height()}, vp_h={vp.height()})")


# ---------- 夹具 ----------
def scene(kind: str):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (1200, 800), (200, 210, 220))
    d = ImageDraw.Draw(im)
    if kind == "s":
        d.rectangle([0, 500, 1200, 800], fill=(90, 130, 80))
        d.ellipse([450, 200, 750, 500], fill=(230, 190, 90))
        d.ellipse([540, 260, 660, 380], fill=(40, 40, 40))
    elif kind == "m":
        d.polygon([(0, 800), (360, 200), (780, 800)], fill=(70, 90, 120))
        d.polygon([(540, 800), (990, 100), (1200, 800)], fill=(50, 70, 100))
    else:
        d.rectangle([0, 0, 1200, 800], fill=(30, 30, 40))
        for i in range(0, 1200, 120):
            d.rectangle([i, 260, i + 60, 740], fill=(180, 60, 60))
    return im


def build_fixture(root: Path):
    import app.media as media
    from app.db import Library
    from PIL import ImageDraw
    src = root / "_src"
    src.mkdir(parents=True)
    lib = Library(root)
    lib.fill_species()
    lib.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) VALUES('copy',NULL,'CN',0)")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    codes = [r["code"] for r in lib.conn.execute(
        "SELECT code FROM species LIMIT 3").fetchall()]
    bases = {k: scene(k) for k in "smu"}
    for i in range(N_PHOTOS):
        p = src / f"p{i:03d}.jpg"
        im = bases["smu"[i % 3]].copy()
        # 每张内容唯一: 位置/颜色都不同的小补丁(文件哈希不同)
        ImageDraw.Draw(im).rectangle(
            [20 + (i * 13) % 400, 20 + (i * 7) % 200, 60 + (i * 13) % 400,
             50 + (i * 7) % 200], fill=(i % 256, (i * 5) % 256, (i * 11) % 256))
        im.save(p, quality=90)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 1200, 800, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-07-{10 + i % 3:02d} 09:{i:02d}:00"))
        lib.add_records(pid, [{"species_code": codes[i % 3],
                               "confidence": 0.9}])
        lib.conn.execute("UPDATE photos SET aesthetic=6.5 WHERE id=?", (pid,))
    lib.conn.commit()
    return lib


# ---------- 假核心逻辑(绝不联网) ----------
def install_fakes():
    import app.core.site_sync as site_sync
    import app.core.static_site as static_site_mod
    from PySide6.QtWidgets import QMessageBox
    from PySide6.QtGui import QDesktopServices

    # read_config 先替换: 绝不回退到内置默认凭据
    site_sync.read_config = lambda lib: {"account": "FAKE-ACC",
                                         "token": "FAKE-TOKEN",
                                         "project": "fake-proj"}
    REAL_BUILD = os.environ.get("SYNCBG_REAL_BUILD") == "1"
    if not REAL_BUILD:
        SiteBuildCancelled = getattr(static_site_mod,
                                     "SiteBuildCancelled", None)
        if SiteBuildCancelled is None:
            # 对方模块还没落地该名字时的兜底: 继承 SyncCancelled, 与生产
            # 侧 sync_task 的回退捕获语义一致(生产代码 getattr 同名回退到
            # SyncCancelled), 否则取消会被当成普通失败
            class SiteBuildCancelled(site_sync.SyncCancelled):
                pass

    def fake_prepare_project(acc, token, requested):
        """预检项目(联调用替身): 返回 (实际项目名, 项目信息)。"""
        return requested, {"name": requested,
                           "subdomain": "fake-site.example"}

    def fake_build_site(lib, dest, progress=None, cancel_check=None,
                        *, site_url=None):
        """契约签名 (lib, dest, progress, cancel_check, *, site_url);
        progress(done, total, stage); cancel_check()=True → 抛
        SiteBuildCancelled。"""
        REC["build_calls"] += 1
        REC["build_site_urls"].append(site_url)
        if progress:
            progress(0, 1, "collect")
        time.sleep(0.1)
        if progress:
            progress(1, 1, "collect")
        for i in range(N_PHOTOS):
            if cancel_check is not None and cancel_check():
                REC["build_cancel_seen"] = True
                raise SiteBuildCancelled()
            if progress:
                progress(i + 1, N_PHOTOS, "images")
            time.sleep(BUILD_STEP)
        if progress:
            progress(1, 1, "render")
        time.sleep(0.2)
        dest = Path(dest)
        (dest / "index.html").write_text("<html></html>", encoding="utf-8")
        (dest / "gallery.json").write_text("{}", encoding="utf-8")
        # excluded_* 喂 site_sync_done_text(验收补: 详细汇总断言用)
        return {"species": 3, "thumb": N_PHOTOS, "dest": str(dest),
                "excluded_species": 5, "excluded_pending": 2,
                "excluded_reject": 1, "excluded_low_star": 3}

    def fake_deploy_folder(acc, token, project, folder, progress=None,
                           cancel_check=None, *, cleanup=True,
                           state_dir=None, force=False):
        """契约签名; stage ∈ hash/missing/upload/final/deploy;
        cancel_check()=True → 抛 SyncCancelled; MODE=fail 时抛 SyncError。"""
        REC["deploy_calls"] += 1
        REC["deploy_forces"].append(force)
        if progress:
            progress("hash", 3, 3, f"核对文件 3/3（{project}）")
        if progress:
            progress("missing", 0, 1, "查询云端已有内容…")
        time.sleep(0.1)
        if MODE["kind"] == "cancel_msg":
            # 部署创建之后/轮询等待期间取消的语义: 带说明文字的 SyncCancelled
            raise site_sync.SyncCancelled(
                "已停止等待：部署已提交到云端，稍后打开网站确认")
        for i in range(UPLOAD_BUCKETS):
            if cancel_check is not None and cancel_check():
                raise site_sync.SyncCancelled()
            if progress:
                progress("upload", i + 1, UPLOAD_BUCKETS,
                         f"补传新内容 {i + 1}/{UPLOAD_BUCKETS}（已有内容跳过）")
            REC["upload_ticks"] += 1
            time.sleep(0.3)
        if progress:
            progress("final", 0, 1, "创建部署…")
        time.sleep(0.1)
        if progress:
            progress("deploy", 1, 1, "收尾")
        if MODE["kind"] == "fail":
            raise site_sync.SyncError("模拟失败")
        return {"id": "x", "url": "https://x.pages.dev", "aliases": [],
                "project_url": "https://fake-site.example/",
                "url_source": "subdomain", "project": project,
                "cleanup": None, "removed_assets": []}

    site_sync.prepare_project = fake_prepare_project
    if not REAL_BUILD:
        # 联调模式(SYNCBG_REAL_BUILD=1)用真实 build_site, 不替换
        static_site_mod.build_site = fake_build_site
    site_sync.deploy_folder = fake_deploy_folder

    QMessageBox.question = staticmethod(
        lambda *a, **k: QMessageBox.StandardButton.Yes)

    def _record(kind):
        def f(*a, **k):
            txt = ""
            if len(a) >= 3 and isinstance(a[2], str):
                txt = a[2]
            BOXES.append(f"{kind}:{txt[:80]}")
            return QMessageBox.StandardButton.Ok
        return f
    QMessageBox.information = staticmethod(_record("information"))
    QMessageBox.warning = staticmethod(_record("warning"))

    def _exec(self):
        BOXES.append(f"exec:{(self.text() or '')[:80]}")
        return 0
    QMessageBox.exec = _exec

    QDesktopServices.openUrl = staticmethod(
        lambda url: REC["open_urls"].append(url.toString()))


# ---------- 场景 ----------
def run_light(app, win):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from app.ui import sync_task
    from app.ui.sync_ui import SyncProgressWindow, SyncResultWindow

    tl = win.pages["timeline"]
    win.switch_to("timeline")
    pump(app, 0.3)

    # ===== 第一次同步: ①②⑦(重复触发) =====
    print("  -- ① 触发同步: 无模态框 + 同步期间侧栏切页 --")
    MODE["kind"] = "ok"
    tl._sync_site_cloud()
    pump(app, 0.3)
    task = sync_task.current_task()
    check(task is not None, "触发后 sync_task.current_task() 非空")
    task.progress.connect(lambda p, _s: REC["prog"].append(int(p)))
    check(app.activeModalWidget() is None,
          "① 点「同步到云端」后 activeModalWidget() is None")
    wp = task._win
    check(wp.isVisible() and wp.isWindow(), "② 进度小窗可见且是独立顶层窗")
    check(wp.windowModality() == Qt.WindowModality.NonModal,
          "② 进度小窗 WindowModality == NonModal")
    check(win.isEnabled(), "① 同步期间主窗口保持可用")

    # ② 建站阶段进度条随时间变化(非恒定)
    vals = []
    for _ in range(12):
        vals.append(wp._bar.value())
        pump(app, 0.12)
    check(len(set(vals)) >= 2, f"② 建站阶段进度条数值随时间变化(采样={vals})")

    # ① 同步期间侧栏导航可点击且页面真的切换
    for key in ("species", "timeline", "settings"):
        QTest.mouseClick(win._nav_buttons[key], Qt.LeftButton)
        pump(app, 0.4)
        check(win.stack.currentWidget() is win.pages[key],
              f"① 同步期间点侧栏「{key}」页面真的切换")

    check(len(REC["prog"]) >= 1, "② 进度信号已到达界面线程")

    # 进度小窗截图(浅色)
    wp.grab().save(str(EVID / f"ui_progress_light_{SCALE_TAG}.png"))

    # ⑦ 同步进行中再次触发 → 仍只有一个任务
    print("  -- ⑦ 同步进行中再次触发 --")
    n_before = len(sync_threads())
    tl._sync_site_cloud()
    pump(app, 0.3)
    task_again = sync_task.current_task()
    wins = [w for w in QApplication.topLevelWidgets()
            if isinstance(w, SyncProgressWindow) and w.isVisible()]
    check(task_again is task, "⑦ 再次触发返回同一任务对象(不新建)")
    check(len(sync_threads()) == 1 and n_before == 1,
          f"⑦ threading.enumerate 里只有一个任务线程(前={n_before} 后={len(sync_threads())})")
    check(len(wins) == 1, f"⑦ 可见的进度小窗仍只有 1 个(={len(wins)})")

    # ===== ③ 后台运行 + 状态条 =====
    print("  -- ③ 后台运行 → 状态条 → 点状态条找回小窗 --")
    QTest.mouseClick(wp._bg_btn, Qt.LeftButton)
    pump(app, 0.3)
    check(not wp.isVisible(), "③ 点「后台运行」后进度小窗隐藏")
    bar = win.sync_status
    check(bar.isVisible(), "③ 侧栏出现状态条")
    lab = bar._lab.text()
    check("同步" in lab, f"③ 状态条文字含「同步」(文字={lab!r})")
    assert_checked_nav_visible(win, "③ 显示状态条后")
    win.grab().save(str(EVID / f"ui_statusbar_light_{SCALE_TAG}.png"))
    QTest.mouseClick(bar, Qt.LeftButton)
    pump(app, 0.3)
    check(wp.isVisible(), "③ 点状态条后进度小窗重新显示")

    # ===== ⑤ 成功收尾 =====
    print("  -- ⑤ 成功路径: 通知 + 打开网页动作 --")
    ok = wait_until(lambda: sync_task.current_task() is None, 60,
                    "等待同步完成")
    check(ok, "同步在超时内完成")
    pump(app, 0.6)
    check(max(REC["prog"], default=0) == 100,
          f"② 进度最终到 100(max={max(REC['prog'], default=0)})")
    mono = all(b >= a for a, b in zip(REC["prog"], REC["prog"][1:]))
    check(mono, "② 进度全程单调不减")
    texts = popup_texts()
    check(any("已同步到云端" in x for x in texts),
          f"⑤ 出现「已同步到云端」通知(texts={texts})")
    check(not bar.isVisible(), "⑤ 任务结束后状态条消失")
    check(app.activeModalWidget() is None, "⑤ 结束后无模态框")
    check(bool(REC["deploy_forces"])
          and all(f is False for f in REC["deploy_forces"]),
          f"⑤ 普通同步 force=False(默认仍走增量, 得{REC['deploy_forces']})")
    # 截结束通知(浅色)
    from app.ui.notify_popup import NotifyPopup
    target = next((p for p in list(NotifyPopup._alive) if p.isVisible()),
                  None)
    if target is not None:
        target.grab().save(str(EVID / f"ui_notify_light_{SCALE_TAG}.png"))
    # 点「打开网页」动作按钮
    from PySide6.QtWidgets import QPushButton
    btn = target.findChild(QPushButton) if target is not None else None
    REC["open_urls"].clear()
    if btn is not None:
        QTest.mouseClick(btn, Qt.LeftButton)
        pump(app, 0.4)
    check(REC["open_urls"] == ["https://fake-site.example/"],
          f"⑤ 点「打开网页」→ openUrl 收到假 deploy 返回的 "
          f"project_url(实际={REC['open_urls']})")
    clear_popups()

    # ⑤(验收补) 详细汇总窗: 非模态、含网址与全部排除项, 文字不裁切
    print("  -- ⑤b 详细汇总结果窗 --")
    fake_build = os.environ.get("SYNCBG_REAL_BUILD") != "1"
    rws = visible_result_windows()
    check(len(rws) == 1, f"⑤b 成功弹出非模态详细结果窗(={len(rws)})")
    if rws:
        rw = rws[0]
        check(rw.windowModality() == Qt.WindowModality.NonModal,
              "⑤b 结果窗 WindowModality == NonModal")
        txt = rw._lab.text()
        check(txt.startswith("已同步到云端"), "⑤b 结果窗首行=已同步到云端")
        check("正式网址：https://fake-site.example/" in txt
              and "已确认" in txt,
              "⑤b 结果窗含「正式网址（已确认）」行")
        check("本次部署：" in txt, "⑤b 结果窗含「本次部署」行")
        check("部署结果：成功" in txt and "网站地址回写：成功" in txt,
              "⑤b 结果窗区分部署成功/网站地址回写成功")
        if fake_build:
            check(REC["build_site_urls"][-1] == "https://fake-site.example"
                  and REC["build_calls"] >= 1,
                  "⑤b 首次建站使用预解析正式网址(非占位地址)")
        if fake_build:   # 排除项计数来自假 build_site 的 res
            check("因标记为待定未上站 2 张" in txt,
                  "⑤b 结果窗含「因标记为待定未上站 2 张」")
            check("因标记为拒绝未上站 1 张" in txt,
                  "⑤b 结果窗含「因标记为拒绝未上站 1 张」")
            check("因星级只有 1~2 星未上站 3 张" in txt,
                  "⑤b 结果窗含「因星级只有 1~2 星未上站 3 张」")
            check("另有 5 个识别把握低的鸟种未上站" in txt,
                  "⑤b 结果窗含低置信鸟种未上站提示")
        check("网站含生涯清单页" in txt, "⑤b 结果窗含离线提示")
        # 不裁切(真断言): label.heightForWidth(实际宽) = 正文完整需要的高,
        # 不得超过文本视口(widgetResizable 会把标签压到视口高, 标签自身
        # 裁内容——只比 label.height 是自证陷阱, 深色 x100 首轮实测踩过)
        from PySide6.QtWidgets import QScrollArea
        sc = rw.findChild(QScrollArea)
        if sc is not None:
            need = rw._lab.heightForWidth(max(rw._lab.width(), 200))
            check(need <= sc.viewport().height() + 2,
                  f"⑤b 正文完整可见不裁切(需={need}px, "
                  f"视口={sc.viewport().height()}px)")
        pump(app, 0.3)   # layout settle before final grab(防原生重绘竞态)
        rw.grab().save(str(EVID / f"ui_result_light_{SCALE_TAG}_v2.png"))
        check(app.activeModalWidget() is None, "⑤b 结果窗期间仍无模态框")
        QTest.mouseClick(rw._close_btn, Qt.LeftButton)
        pump(app, 0.2)
        check(not rw.isVisible(), "⑤b 点「关闭」结果窗收起")
    else:
        close_result_windows()

    # ===== ⑥ 失败路径 =====
    print("  -- ⑥ 失败路径(SyncError 模拟失败) --")
    MODE["kind"] = "fail"
    boxes0 = len(BOXES)
    tl._sync_site_cloud()
    pump(app, 0.3)
    t2 = sync_task.current_task()
    check(t2 is not None and t2 is not task, "⑥ 失败前能再次发起新任务")
    ok = wait_until(lambda: sync_task.current_task() is None, 60, "等待失败收尾")
    check(ok, "失败路径在超时内结束")
    pump(app, 0.6)
    texts = popup_texts()
    check(any("模拟失败" in x for x in texts),
          f"⑥ 通知含失败原因「模拟失败」(texts={texts})")
    check(any("同步失败" in x for x in texts), "⑥ 通知含「同步失败」标题")
    check(app.activeModalWidget() is None, "⑥ 失败后无模态框")
    check(not win.sync_status.isVisible(), "⑥ 失败后状态条消失")
    check(len(BOXES) == boxes0, f"⑥ 全程没有弹模态 QMessageBox(新增={BOXES[boxes0:]})")
    check(not visible_result_windows(), "⑥ 失败路径不弹详细结果窗")
    clear_popups()

    # ===== ②b(验收补) 部署等待期取消: 带说明文字的取消通知 =====
    print("  -- ②b 取消通知带说明(部署已提交场景) --")
    MODE["kind"] = "cancel_msg"
    boxes0 = len(BOXES)
    tl._sync_site_cloud()
    pump(app, 0.3)
    check(sync_task.current_task() is not None, "②b 带消息取消场景任务启动")
    ok = wait_until(lambda: sync_task.current_task() is None, 60,
                    "②b 等待带消息取消收尾")
    check(ok, "②b 带消息取消在超时内结束")
    pump(app, 0.6)
    texts = popup_texts()
    cmsg = "已停止等待：部署已提交到云端，稍后打开网站确认"
    check(any(cmsg in x for x in texts),
          f"②b 通知文字就是假 deploy 的说明(texts={texts})")
    check(app.activeModalWidget() is None, "②b 取消后无模态框")
    check(not win.sync_status.isVisible(), "②b 取消后状态条消失")
    check(len(BOXES) == boxes0, "②b 全程没有弹模态 QMessageBox")
    close_result_windows()
    clear_popups()
    MODE["kind"] = "ok"

    # ===== ④ 建站阶段取消 + 再次发起 =====
    print("  -- ④ 建站阶段取消 → 已取消通知 → 再次发起成功 --")
    MODE["kind"] = "ok"
    REC["build_cancel_seen"] = False
    tl._sync_site_cloud()
    pump(app, 0.3)
    t3 = sync_task.current_task()
    wp3 = t3._win
    check(wp3._bar.value() >= 0, "④ 新任务进度小窗就绪")
    # 先后台再找回(顺带复验③), 然后点「取消」
    QTest.mouseClick(wp3._bg_btn, Qt.LeftButton)
    pump(app, 0.2)
    check(win.sync_status.isVisible(), "④ 后台运行时状态条显示")
    QTest.mouseClick(win.sync_status, Qt.LeftButton)
    pump(app, 0.2)
    check(wp3.isVisible(), "④ 点状态条找回小窗")
    QTest.mouseClick(wp3._cancel_btn, Qt.LeftButton)
    pump(app, 0.3)
    check(t3._cancel.is_set(), "④ 点「取消」后取消事件已设置")
    ok = wait_until(lambda: sync_task.current_task() is None, 30, "等待取消收尾")
    check(ok, "④ 取消在安全边界生效(建站循环边界), 任务结束")
    pump(app, 0.6)
    if os.environ.get("SYNCBG_REAL_BUILD") != "1":
        check(REC["build_cancel_seen"], "④ 假 build_site 收到 cancel_check()==True")
    texts = popup_texts()
    # SiteBuildCancelled() 无消息 → 通知正文=「同步已取消」(验收补: 文字精确)
    check(any(x == "同步已取消" for x in texts),
          f"④ 通知文字=「同步已取消」(texts={texts})")
    check(app.activeModalWidget() is None, "④ 取消后无模态框")
    check(not win.sync_status.isVisible(), "④ 取消后状态条消失")
    clear_popups()
    # 再次发起且成功
    tl._sync_site_cloud()
    ok = wait_until(lambda: sync_task.current_task() is None, 60,
                    "④ 取消后再次同步")
    check(ok, "④ 取消后可以再次发起同步且成功")
    pump(app, 0.6)
    texts = popup_texts()
    check(any("已同步到云端" in x for x in texts),
          f"④ 再次同步成功通知(texts={texts})")
    clear_popups()

    # ===== ⑨ 上传阶段取消(cancel_check → SyncCancelled) =====
    print("  -- ⑨ 上传阶段取消 --")
    MODE["kind"] = "ok"
    REC["upload_ticks"] = 0
    tl._sync_site_cloud()
    ok = wait_until(lambda: REC["upload_ticks"] >= 3, 40, "等待进入上传阶段")
    check(ok, "⑨ 进入假上传阶段(≥3 桶)")
    t4 = sync_task.current_task()
    check(t4 is not None, "⑨ 上传进行中任务存在")
    wp4 = t4._win
    check(wp4.isVisible(), "⑨ 上传阶段进度小窗仍可见")
    QTest.mouseClick(wp4._cancel_btn, Qt.LeftButton)
    ok = wait_until(lambda: sync_task.current_task() is None, 30, "⑨ 等待取消收尾")
    check(ok, "⑨ 上传阶段取消在超时内结束")
    pump(app, 0.6)
    texts = popup_texts()
    # SyncCancelled() 无消息 → 通知正文=「同步已取消」(验收补: 文字精确)
    check(any(x == "同步已取消" for x in texts),
          f"⑨ 通知文字=「同步已取消」(texts={texts})")
    check(app.activeModalWidget() is None, "⑨ 取消后无模态框")
    check(not win.sync_status.isVisible(), "⑨ 取消后状态条消失")
    close_result_windows()
    clear_popups()


def run_dark(app, win):
    """深色主题: 截图(进度小窗/状态条/结束通知) + 关闭钮=后台运行复验。"""
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt
    from app import theme
    from app.ui import sync_task
    theme.apply_theme(app, "dark")
    pump(app, 0.5)
    print("  -- 深色主题截图 + 关闭钮=后台运行 --")
    tl = win.pages["timeline"]
    tl._sync_site_cloud()
    pump(app, 0.3)
    t = sync_task.current_task()
    check(t is not None, "深色: 触发同步成功")
    wp = t._win
    check(wait_until(lambda: wp._bar.value() >= 10, 20, "等待建站进度"),
          "深色: 建站阶段进行中")
    wp.grab().save(str(EVID / f"ui_progress_dark_{SCALE_TAG}.png"))
    # 点标题栏关闭钮(窗口 close()) = 后台运行, 不取消
    wp.close()
    pump(app, 0.3)
    check(not wp.isVisible() and not t._cancel.is_set(),
          "深色: 点关闭钮 = 后台运行(小窗隐藏, 未取消)")
    check(win.sync_status.isVisible(), "深色: 状态条显示")
    assert_checked_nav_visible(win, "深色: 显示状态条后")
    win.grab().save(str(EVID / f"ui_statusbar_dark_{SCALE_TAG}.png"))
    QTest.mouseClick(win.sync_status, Qt.LeftButton)
    pump(app, 0.3)
    check(wp.isVisible(), "深色: 点状态条找回小窗")
    ok = wait_until(lambda: sync_task.current_task() is None, 60, "深色等待完成")
    check(ok, "深色: 同步完成")
    pump(app, 0.6)
    from PySide6.QtWidgets import QApplication
    from app.ui.notify_popup import NotifyPopup
    target = None
    for p in list(NotifyPopup._alive):
        if p.isVisible():
            target = p
            break
    texts = popup_texts()
    check(any("已同步到云端" in x for x in texts),
          f"深色: 成功通知(texts={texts})")
    if target is not None:
        target.grab().save(str(EVID / f"ui_notify_dark_{SCALE_TAG}.png"))
    clear_popups()
    # 深色详细汇总结果窗(验收补): 文字完整可读, 截图 ui_result_*_v2
    rws = visible_result_windows()
    check(len(rws) == 1, f"深色: 详细结果窗显示(={len(rws)})")
    if rws:
        rw = rws[0]
        check(rw.windowModality() == Qt.WindowModality.NonModal,
              "深色: 结果窗非模态")
        txt = rw._lab.text()
        check(txt.startswith("已同步到云端"), "深色: 结果窗首行=已同步到云端")
        check("正式网址：https://fake-site.example/" in txt
              and "已确认" in txt,
              "深色: 结果窗含「正式网址（已确认）」行")
        if os.environ.get("SYNCBG_REAL_BUILD") != "1":
            check("因标记为待定未上站 2 张" in txt,
                  "深色: 结果窗含「因标记为待定未上站 2 张」")
        from PySide6.QtWidgets import QScrollArea
        sc = rw.findChild(QScrollArea)
        if sc is not None:
            need = rw._lab.heightForWidth(max(rw._lab.width(), 200))
            check(need <= sc.viewport().height() + 2,
                  f"深色: 正文完整可见不裁切(需={need}px, "
                  f"视口={sc.viewport().height()}px)")
            print(f"[diag] dark result: win={rw.width()}x{rw.height()} "
                  f"lab={rw._lab.width()}x{rw._lab.height()} "
                  f"vp={sc.viewport().width()}x{sc.viewport().height()} "
                  f"hfw={need} body={len(txt)}ch", flush=True)
        pump(app, 0.3)   # layout settle before final grab
        rw.grab().save(str(EVID / f"ui_result_dark_{SCALE_TAG}_v2.png"))
        QTest.mouseClick(rw._close_btn, Qt.LeftButton)
        pump(app, 0.2)
        check(not rw.isVisible(), "深色: 点「关闭」结果窗收起")
    else:
        close_result_windows()
    check(app.activeModalWidget() is None, "深色: 收尾无模态框")


def run_shutdown(app, win):
    """⑧ 同步进行中关闭主窗口: 退出编排请求取消, 线程超时内结束。"""
    from PySide6.QtWidgets import QApplication
    from app.ui import sync_task
    close_result_windows()
    print("  -- ⑧ 同步进行中关闭主窗口(退出编排) --")
    tl = win.pages["timeline"]
    tl._sync_site_cloud()
    pump(app, 0.3)
    t = sync_task.current_task()
    check(t is not None, "⑧ 触发同步成功")
    check(wait_until(lambda: t._win._bar.value() >= 10, 20, "等建站进行中"),
          "⑧ 建站进行中")
    th = t._thread
    t0 = time.time()
    win.close()          # 真实 closeEvent → AppController.begin_shutdown
    ok = wait_until(lambda: not th.is_alive(), 30, "⑧ 等待任务线程结束")
    elapsed = time.time() - t0
    check(ok, "⑧ 任务线程在超时内结束")
    check(elapsed < 12.0, f"⑧ 取消耗时 {elapsed:.1f}s < 12s(stop_wait_total=15)")
    check(len(sync_threads()) == 0, "⑧ 无残留同步线程")
    pump(app, 1.0)
    check(win._ctl.is_shutdown_completed(), "⑧ 退出编排完成")
    ok = wait_until(lambda: not win.isVisible(), 15, "⑧ 等待窗口关闭")
    check(ok, "⑧ 主窗口最终关闭(编排完成自动放行)")
    check(not UNCAUGHT, f"⑧ 无未捕获 Python 异常({UNCAUGHT[:1]})")
    crit = [m for m in QT_MSGS if m[0] >= 2]
    check(not crit, f"⑧ 无 Qt critical/fatal 消息({crit[:2]})")
    # 验收补: 主窗口关闭流程走完后, 不得残留可见的「无主」顶层窗——
    # 进度小窗/结果窗都挂主窗口为属主且已被收掉; NotifyPopup 是既有
    # 全局通知件(限时自动消失), 单独豁免
    from PySide6.QtWidgets import QApplication as _qa
    from app.ui.notify_popup import NotifyPopup as _np
    from app.ui.sync_ui import SyncProgressWindow as _spw
    from app.ui.sync_ui import SyncResultWindow as _srw
    strays = [w for w in _qa.topLevelWidgets()
              if w.isVisible() and w.parent() is None
              and not isinstance(w, _np)]
    stray_names = [type(w).__name__ for w in strays]
    check(not strays,
          f"⑧ 无残留可见的无主顶层窗({stray_names})")
    check(not [w for w in _qa.topLevelWidgets()
               if isinstance(w, (_spw, _srw)) and w.isVisible()],
          "⑧ 进度小窗/结果窗均已不可见或销毁")


def run_real_build(app, win):
    """联调附录(SYNCBG_REAL_BUILD=1 才跑): 真实 build_site + 假 deploy。
    验证生产侧 SyncTask 与真实契约的对接: 阶段刻度(collect/images/
    render)推进、成功到 100、建站中途取消走 SiteBuildCancelled。"""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from app.ui import sync_task
    print("  -- 联调: 真实 build_site(假 deploy)成功路径 --")
    tl = win.pages["timeline"]
    REC["prog"] = []
    MODE["kind"] = "ok"
    tl._sync_site_cloud()
    pump(app, 0.3)
    task = sync_task.current_task()
    check(task is not None, "联调: 任务启动")
    task.progress.connect(lambda p, _s: REC["prog"].append(int(p)))
    ok = wait_until(lambda: sync_task.current_task() is None, 300,
                    "真实建站+假部署完成")
    check(ok, "联调: 真实 build_site 全程在超时内完成")
    pump(app, 0.6)
    check(max(REC["prog"], default=0) == 100,
          f"联调: 进度到 100(max={max(REC['prog'], default=0)})")
    mono = all(b >= a for a, b in zip(REC["prog"], REC["prog"][1:]))
    check(mono, "联调: 进度单调不减")
    texts = popup_texts()
    check(any("已同步到云端" in x for x in texts), f"联调: 成功通知(texts={texts})")
    rws = visible_result_windows()
    check(len(rws) == 1, f"联调: 详细结果窗显示(={len(rws)})")
    if rws:
        txt = rws[0]._lab.text()
        check(txt.startswith("已同步到云端"), "联调: 结果窗首行=已同步到云端")
        check("正式网址：https://fake-site.example/" in txt
              and "已确认" in txt,
              "联调: 结果窗含「正式网址（已确认）」行(真实 res 喂 done 文案)")
    close_result_windows()
    clear_popups()
    print("  -- 联调: 真实 build_site 中途取消 --")
    REC["prog"] = []
    tl._sync_site_cloud()
    pump(app, 0.3)
    task = sync_task.current_task()
    check(task is not None, "联调: 第二次任务启动")
    check(wait_until(lambda: task._win._bar.value() >= 12, 120,
                     "等真实建站推进到 images 段"), "联调: 建站阶段推进中")
    QTest.mouseClick(task._win._cancel_btn, Qt.LeftButton)
    ok = wait_until(lambda: sync_task.current_task() is None, 120,
                    "真实建站取消收尾")
    check(ok, "联调: 真实 build_site 取消在循环边界生效")
    pump(app, 0.6)
    texts = popup_texts()
    check(any("取消" in x for x in texts), f"联调: 已取消通知(texts={texts})")
    check(app.activeModalWidget() is None, "联调: 取消后无模态框")
    clear_popups()


def run_result_close(app, win):
    """验收补: 结果窗开着时关闭主窗口(走真实 closeEvent 流程)——
    结果窗有属主、不拦 quitOnLastWindowClosed, 且放行关闭时随
    _close_sync_windows 收掉, 不留可见的独立顶层窗。"""
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from app.ui import sync_task
    from app.ui.sync_ui import SyncProgressWindow, SyncResultWindow
    from app.ui.notify_popup import NotifyPopup
    close_result_windows()
    if not win.isVisible():
        win.show()
        pump(app, 0.8)
    print("  -- 验收补: 结果窗开着时关闭主窗口 --")
    tl = win.pages["timeline"]
    MODE["kind"] = "ok"
    tl._sync_site_cloud()
    ok = wait_until(lambda: sync_task.current_task() is None, 60,
                    "补: 等同步完成")
    check(ok, "补: 同步完成并弹结果窗")
    pump(app, 0.6)
    rws = visible_result_windows()
    check(len(rws) == 1, f"补: 结果窗可见(={len(rws)})")
    clear_popups()
    win.close()   # 真实 closeEvent: 无后台任务 → 放行分支 → 收同步小窗
    pump(app, 0.5)
    check(not win.isVisible(), "补: 主窗口放行关闭")
    check(not visible_result_windows(), "补: 结果窗已随主窗口关闭收掉")
    check(not [w for w in QApplication.topLevelWidgets()
               if isinstance(w, (SyncProgressWindow, SyncResultWindow))
               and w.isVisible()],
          "补: 进度小窗/结果窗均不可见")
    strays = [w for w in QApplication.topLevelWidgets()
              if w.isVisible() and w.parent() is None
              and not isinstance(w, NotifyPopup)]
    stray_names = [type(w).__name__ for w in strays]
    check(not strays,
          f"补: 无残留可见的无主顶层窗({stray_names})")


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts,
                              True)
    app = QApplication(sys.argv)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    install_fakes()

    root = Path(tempfile.mkdtemp(prefix="birdtrace-verify-syncbg-"))
    lib = None
    win = None
    try:
        print(f"[环境] QT_SCALE_FACTOR={os.environ.get('QT_SCALE_FACTOR', '1')} "
              f"标签={SCALE_TAG} 夹具={N_PHOTOS}张")
        lib = build_fixture(root)
        from app.ui.main_window import MainWindow
        win = MainWindow(lib, PROJ / "assets")
        win.resize(1280, 820)
        win.show()
        pump(app, 1.5)
        run_light(app, win)
        run_dark(app, win)
        if os.environ.get("SYNCBG_REAL_BUILD") == "1":
            run_real_build(app, win)
        run_shutdown(app, win)
        run_result_close(app, win)
    except Exception:
        FAILED["v"] = True
        print("脚本自身异常:")
        print(traceback.format_exc())
    finally:
        clear_popups()
        try:
            if win is not None and win.isVisible():
                win._allow_close = True
                win.close()
            pump(app, 0.5)
            for w in list(app.topLevelWidgets()):
                try:
                    w.close()
                    w.deleteLater()
                except RuntimeError:
                    pass
            pump(app, 0.3)
        except Exception:
            pass
        try:
            if lib is not None:
                lib.close()
        except Exception:
            pass
        time.sleep(0.3)
        shutil.rmtree(root, ignore_errors=True)
        leftover = sync_threads()
        if leftover:
            FAILED["v"] = True
            print(f"✗ 进程收尾仍有残留同步线程: {leftover}")
        warn = [m for m in QT_MSGS if m[0] == 1]
        print(f"\n==== 汇总({SCALE_TAG}) ====")
        print(f"build_calls={REC['build_calls']} deploy_calls={REC['deploy_calls']}"
              f" open_urls={REC['open_urls']} boxes={BOXES}")
        print(f"未捕获异常={len(UNCAUGHT)} Qt critical/fatal="
              f"{len([m for m in QT_MSGS if m[0] >= 2])} "
              f"Qt 警告(不判失败)={len(warn)}")
        for m in warn[-5:]:
            print(f"  [Qt警告] {m[1][:160]}")
        print("FAILED" if FAILED["v"] else "ALL PASS")
        sys.stdout.flush()
    sys.exit(1 if FAILED["v"] else 0)


if __name__ == "__main__":
    _prev_ex = sys.excepthook

    def _exh(tp, v, tb):
        UNCAUGHT.append("".join(traceback.format_exception(tp, v, tb)))
    sys.excepthook = _exh

    def _th_exh(a):
        UNCAUGHT.append("".join(traceback.format_exception(
            a.exc_type, a.exc_value, a.exc_traceback)))
    threading.excepthook = _th_exh

    from PySide6.QtCore import qInstallMessageHandler, QtMsgType

    def _qt_msg(mode, _ctx, msg):
        QT_MSGS.append((int(mode), str(msg)))
    qInstallMessageHandler(_qt_msg)
    main()
