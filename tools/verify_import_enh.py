# -*- coding: utf-8 -*-
"""导入增强四项验证(WP-T T1~T4, 2026-12-13):
T1 导入可取消: should_stop 第10张后停→入库10张且cancelled;
   ImportThread.request_stop; 页面「取消导入」按钮→「已取消：已导入 n 张后
   停止」, 挂点询问照常;
T2 拖拽到导入页: 文件列表/文件夹 accept_dropped_paths→来源与预览生效,
   dragEnterEvent 接受图片/文件夹、忽略无关文件;
T3 常用目录自动扫描: 后台 scan_increment 发现新照片→导航「导入 ● N」
   角标+首页数字+导入页内嵌提示, 「去导入」填来源开始预览, 导入后清除;
T4 导入小结: stats.new_ids; recognition_finished→ImportSummaryDialog
   数字(导入/鸟种/待复核/没识别出鸟)与生涯新种判定——先导入 A、B 两种
   (连同 D 与一张无鸟), 再导入 C 与一张更早日期的 D: C 是新种, D 让 D 的
   首见提前但不算新种; 每批只弹一次; 全重复跳过不弹。
[7] 过片打星(2026-12-14): 小结「过片打星…」按钮(主按钮规则/范围兜底)+
   「导入识别完成后直接进入过片」勾选立即落库且与导入页双向同步;
   设置=1识别收尾直接进过片(优先时间线, 无时间线就地兜底+发
   library_changed), =0恢复弹小结。

自包含: 临时库与合成照片放 data/_import_enh/, 结束整个删除。
照 verify_culling_fix.py 写法: 真实窗口平台(不设 QT_QPA_PLATFORM)、
合成图(带EXIF拍摄时间)、不跑模型; check() 打印 ✓/✗, 失败退出码非0。
用法: .venv/Scripts/python.exe tools/verify_import_enh.py
"""
from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_import_enh"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def make_img(path: Path, seed: int, dt: str | None = None):
    """seed不同的合成图(像素互不相同防hash撞车); dt="2026-03-10 08:00:00"
    时写入EXIF拍摄时间(Exif子IFD的DateTimeOriginal)。"""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (60 + seed * 7 % 100, 100, 140))
    d = ImageDraw.Draw(im)
    d.ellipse([60 + seed % 90, 50, 260, 190], fill=(230, 200 - seed % 50, 120))
    kw = {}
    if dt:
        ex = Image.Exif()
        ymd, hms = dt.split(" ")
        ex.get_ifd(0x8769)[36867] = ymd.replace("-", ":") + " " + hms
        kw["exif"] = ex
    im.save(path, "JPEG", **kw)


def wait_until(app, cond, timeout_ms=30000) -> bool:
    """processEvents循环等条件(后台线程回传/信号派发都需要事件循环)。"""
    from PySide6.QtCore import QElapsedTimer
    timer = QElapsedTimer()
    timer.start()
    while timer.elapsed() < timeout_ms:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


class WinStub(QWidget):
    """轻量主窗口替身: controller/导入页用到的一小部分外壳。"""
    library_changed = Signal()

    def __init__(self):
        super().__init__()
        from app.i18n import t
        self.lib = None
        self.pages = {}
        self._nav_buttons = {"import": QPushButton(t("导入", "Import"))}
        self.status_chip = QLabel("")
        self._ctl = None
        self.recog_calls = 0
        self.switched = None

    def start_recognition(self):
        self.recog_calls += 1   # 识别管线冻结: 测试里不真跑识别

    def switch_to(self, key):
        self.switched = key


class HomeStub(QWidget):
    """首页替身: WP-Q会给真首页加 set_new_in_roots, 这里只记录调用。"""

    def __init__(self):
        super().__init__()
        self.new_in_roots = None

    def set_new_in_roots(self, n):
        self.new_in_roots = n


class SpotBatchStub:
    """BatchSpotDialog替身: 只记录被构造(挂点询问照常发生), 不弹模态。"""
    instances = []

    def __init__(self, lib, win, photo_ids, note, parent=None):
        self.applied = False
        self.photo_ids = photo_ids
        self.note = note
        SpotBatchStub.instances.append(self)

    def exec(self):
        pass


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    LIB_DIR.mkdir(parents=True)
    try:
        run(app)
    finally:
        settle_before_exit()
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


def settle_before_exit():
    """收尾(照 verify_culling_fix.settle_before_exit): 等线程排空→关顶层
    窗口→processEvents, 防退出阶段偶发崩溃。"""
    import gc
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication
    QThreadPool.globalInstance().waitForDone(5000)
    gc.collect()
    app = QApplication.instance()
    if app is not None:
        t0 = time.time()
        while time.time() - t0 < 0.3:
            app.processEvents()
            time.sleep(0.02)
        for w in list(app.topLevelWidgets()):
            w.close()
            w.deleteLater()
        app.processEvents()
        gc.collect()


def run(app):
    from PySide6.QtCore import QPointF, QMimeData, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent

    from app.controller import AppController
    from app.core.importer import import_files, scan_sources
    from app.core.scan import scan_roots_set
    from app.db import Library

    lib = Library(LIB_DIR)
    lib.fill_species()
    codes = [r["code"] for r in lib.conn.execute(
        "SELECT code FROM species ORDER BY code LIMIT 4").fetchall()]
    A, B, C, D = codes

    win = WinStub()
    win.lib = lib
    ctl = AppController(win)
    win._ctl = ctl

    import app.ui.import_summary as isum_mod
    import app.ui.spot_dialog as spot_mod
    from app.ui.import_page import ImportPage, ImportThread

    # 挂点询问/导入小结的弹窗替换成记录型替身(不弹模态, 不阻塞)
    spot_mod.BatchSpotDialog = SpotBatchStub
    shown = []

    def _fake_exec(self):
        shown.append(self)
        self.accept()

    isum_mod.ImportSummaryDialog.exec = _fake_exec

    page = ImportPage(lib, PROJ / "assets", win)
    win.pages["import"] = page
    home = HomeStub()
    win.pages["home"] = home

    def photo_count():
        return lib.conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0]

    def wait_preview_done():
        return wait_until(app, lambda: page.preview_thread is None
                          or not page.preview_thread.isRunning())

    def wait_import_done():
        ok = wait_until(app, lambda: page.import_thread is not None
                        and not page.import_thread.isRunning())
        app.processEvents()
        return ok

    # ---------- [1] T1: should_stop 第10张后停 → 入库10张且cancelled ----------
    print("[1] T1 should_stop: 第10张后停→入库10张且cancelled")
    t1 = LIB_DIR / "t1src"
    t1.mkdir()
    for i in range(30):
        make_img(t1 / f"img{i:02d}.jpg", i,
                 dt=f"2026-06-{(i % 28) + 1:02d} 10:00:00")
    files30 = scan_sources([t1])
    check(len(files30) == 30, f"30张合成图就绪 (got {len(files30)})")
    n = {"c": 0}

    def stop_after_10():
        n["c"] += 1   # 每张处理前查一次; 第11次起返回True
        return n["c"] > 10

    stats = import_files(lib, files30, "ref", should_stop=stop_after_10)
    check(stats["added"] == 10, f"入库10张 (got {stats['added']})")
    check(stats.get("cancelled") is True, "stats 带 cancelled=True")
    check(len(stats.get("new_ids") or []) == 10,
          f"stats.new_ids=10张 (got {len(stats.get('new_ids') or [])})")
    check(photo_count() == 10, "已入库的照片保留(库内10张)")
    check(lib.conn.execute("SELECT count FROM batches WHERE id=?",
                           (stats["batch_id"],)).fetchone()[0] == 10,
          "批次计数=实际入库数")
    stats2 = import_files(lib, files30[10:11], "ref")
    check(stats2["added"] == 1 and not stats2.get("cancelled"),
          "正常导入(未停)不带 cancelled")
    ids2 = sorted(r["id"] for r in lib.conn.execute(
        "SELECT id FROM photos WHERE batch_id=?", (stats2["batch_id"],)))
    check(sorted(stats2.get("new_ids") or []) == ids2,
          "new_ids=本批新入库照片id")

    # ---------- [2] T1: ImportThread.request_stop ----------
    print("[2] T1 ImportThread.request_stop: 启动前停→0张且cancelled")
    got2 = []
    th2 = ImportThread(lib, files30, "ref", None, "GLOBAL")
    th2.done.connect(got2.append)
    th2.request_stop()
    th2.start()
    th2.wait(30000)
    app.processEvents()
    check(bool(got2), "done信号已回传")
    if got2:
        s = got2[0]
        check(s["added"] == 0 and s.get("cancelled") is True,
              f"置位即停: added=0且cancelled (got added={s['added']}, "
              f"cancelled={s.get('cancelled')})")
        check(photo_count() == 11, "已入库的保留(仍11张)")

    # ---------- [3] T1: 页面「取消导入」按钮 ----------
    print("[3] T1 取消导入按钮: 已取消状态+挂点询问照常")
    page.accept_dropped_paths([str(t1)])
    wait_preview_done()
    page._launch_import(files30, "ref", None, "GLOBAL")
    got3 = []
    page.import_thread.done.connect(got3.append)
    check(page.cancel_btn.isVisibleTo(page), "导入期间显示「取消导入」按钮")
    ok = wait_until(app, lambda: photo_count() >= 21, 30000)
    check(ok, "导入进行中(已过10张, 处在可取消窗口)")
    page.cancel_btn.click()
    check(bool(page.import_thread._stop), "点击后 request_stop 已置位")
    page.import_thread.wait(30000)
    app.processEvents()
    check(bool(got3), "done信号已回传")
    if got3:
        s = got3[0]
        check(s.get("cancelled") is True,
              f"stats.cancelled=True (got {s.get('cancelled')})")
        check(s["added"] >= 10, f"取消前已入库≥10张 (added={s['added']})")
        check(photo_count() == 11 + s["added"], "已入库的照片保留")
        check(page.status.text() == f"已取消：已导入 {s['added']} 张后停止",
              f"状态=「已取消：已导入 n 张后停止」 (got {page.status.text()!r})")
    check(not page.cancel_btn.isVisibleTo(page), "导入结束后取消按钮隐藏")
    check(len(SpotBatchStub.instances) >= 1,
          "取消后的挂点询问照常发生(未被跳过)")
    page._pending_summary = None   # 与[6]隔离(这批的识别由[6]统一验)

    # ---------- [4] T2: 拖拽文件/文件夹到导入页 ----------
    print("[4] T2 拖拽: 文件列表/文件夹→来源与预览生效")
    t2f = LIB_DIR / "t2files"
    t2f.mkdir()
    imgs3 = []
    for i in range(3):
        p = t2f / f"d{i}.jpg"
        make_img(p, 100 + i, dt="2026-05-01 09:00:00")
        imgs3.append(p)
    page.accept_dropped_paths([str(p) for p in imgs3])
    check(len(page.files) == 3, f"全是文件→文件设源流程 (got {len(page.files)})")
    check("3 个文件" in page.src_label.text(),
          f"来源文案=文件流程 ({page.src_label.text()})")
    check(page.go_btn.isEnabled(), "开始导入按钮已放开")
    check(wait_preview_done(), "预览线程完成")
    t2d = LIB_DIR / "t2folder"
    t2d.mkdir()
    for i in range(2):
        make_img(t2d / f"f{i}.jpg", 200 + i, dt="2026-05-02 09:00:00")
    page.accept_dropped_paths([str(t2d)])
    check(wait_preview_done(), "预览线程完成")
    check(len(page.files) == 2,
          f"文件夹→文件夹流程扫到2张 (got {len(page.files)})")
    check("t2folder" in page.src_label.text()
          and "含子文件夹" in page.src_label.text(),
          f"来源文案=文件夹流程 ({page.src_label.text()})")
    # 混合: 含文件夹→取第一个文件夹(与「选择文件夹…」同流程)
    page.accept_dropped_paths([str(t2d), str(imgs3[0])])
    check(wait_preview_done(), "预览线程完成")
    check(len(page.files) == 2, "混合拖入: 取第一个文件夹")
    # dragEnterEvent / dropEvent
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in imgs3[:2]])
    ev = QDragEnterEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime,
                         Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier)
    page.dragEnterEvent(ev)
    check(ev.isAccepted(), "拖入受支持图片→接受")
    ev2 = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime,
                     Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier)
    page.dropEvent(ev2)
    check(wait_preview_done(), "预览线程完成")
    check(len(page.files) == 2, "dropEvent→accept_dropped_paths 生效")
    txt = LIB_DIR / "note.txt"
    txt.write_text("x", encoding="utf-8")
    mime2 = QMimeData()
    mime2.setUrls([QUrl.fromLocalFile(str(txt))])
    ev3 = QDragEnterEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime2,
                          Qt.MouseButton.LeftButton,
                          Qt.KeyboardModifier.NoModifier)
    page.dragEnterEvent(ev3)
    check(not ev3.isAccepted(), "无关文件→忽略")

    # ---------- [5] T3: 常用目录自动扫描 ----------
    print("[5] T3 常用目录自动扫描: 角标/首页数字/内嵌提示/导入后清除")
    roots = LIB_DIR / "roots"
    roots.mkdir()
    for i in range(3):
        make_img(roots / f"r{i}.jpg", 300 + i, dt="2026-04-02 08:30:00")
    scan_roots_set(lib, [str(roots)])
    ctl._auto_scan_roots()
    check(wait_until(app, lambda: ctl._roots_thread is None, 30000),
          "后台扫描线程已收尾")
    badge = win._nav_buttons["import"]
    check(badge.text() == "导入  ● 3",
          f"导航角标「导入  ● 3」 (got {badge.text()!r})")
    check(home.new_in_roots == 3, f"首页数字=3 (got {home.new_in_roots})")
    check(page.roots_notice.isVisibleTo(page), "导入页顶部内嵌提示出现")
    check("常用目录发现 3 张新照片" in page.roots_notice_lab.text(),
          f"提示文案 (got {page.roots_notice_lab.text()!r})")
    page.roots_notice_btn.click()
    check(wait_preview_done(), "预览线程完成")
    check(len(page.files) == 3 and "roots" in page.src_label.text(),
          f"「去导入」填入目录并开始预览 ({page.src_label.text()})")
    check(not page.roots_notice.isVisibleTo(page), "点「去导入」后提示收起")
    # 用户导入过后清掉提示(角标/首页数字一并复原)
    page._import_done({"batch_id": -2, "added": 3, "skipped_dup": 0,
                       "failed": 0, "spots_created": 0})
    check(badge.text() == "导入", f"角标复原 (got {badge.text()!r})")
    check(home.new_in_roots == 0, "首页数字清零")
    check(not page.roots_notice.isVisibleTo(page), "用户导入过后提示清除")

    # ---------- [6] T4: new_ids + 导入小结(数字与生涯新种规则) ----------
    print("[6] T4 导入小结: new_ids/数字/生涯新种(A、B、C、D场景)")
    before = len(shown)
    ctl.recognition_finished.emit()
    app.processEvents()
    check(len(shown) == before, "没有待小结批次时不弹")
    # 挂到真实鸟点: [6]专注小结, 挂点询问已在[3]验证
    sid = lib.create_spot("测试点")
    page.refresh()
    page.spot_combo.setCurrentIndex(page.spot_combo.findData(sid))

    def import_batch(folder: Path, seed0: int, plan: list) -> dict:
        """造图→页面链路真实导入→直接写识别记录(识别管线冻结, 与识别
        引擎落库同型: 主鸟记录rank=1)→返回done stats(含new_ids)。
        plan元素=(文件名, 鸟种code或None, 拍摄时间, 置信度)。"""
        folder.mkdir(parents=True, exist_ok=True)
        seed = seed0
        for name, _code, dt, _conf in plan:
            make_img(folder / name, seed, dt=dt)
            seed += 1
        page._launch_import(scan_sources([folder]), "ref", None, "GLOBAL")
        got = []
        page.import_thread.done.connect(got.append)
        check(wait_import_done(), f"{folder.name} 导入线程完成")
        s = got[0]
        for r in lib.conn.execute(
                "SELECT id, path FROM photos WHERE batch_id=?",
                (s["batch_id"],)):
            name = Path(r["path"]).name
            code, conf = next((c, cf) for nm, c, _d, cf in plan
                              if nm == name)
            if code is not None:
                lib.add_records(r["id"], [{"species_code": code,
                                           "confidence": conf}])
        lib.conn.commit()
        return s

    def emit_and_take_summary():
        k = len(shown)
        ctl.recognition_finished.emit()
        app.processEvents()
        return shown[k] if len(shown) > k else None

    # 批次1: A×2 + B(低把握=待复核) + D + 一张无鸟
    s1 = import_batch(LIB_DIR / "b1", 400, [
        ("a1.jpg", A, "2026-03-10 08:00:00", 0.9),
        ("a2.jpg", A, "2026-03-15 08:00:00", 0.9),
        ("b1.jpg", B, "2026-04-20 08:00:00", 0.4),
        ("d1.jpg", D, "2026-06-05 08:00:00", 0.9),
        ("nn.jpg", None, "2026-06-06 08:00:00", None)])
    check(s1["added"] == 5, f"批次1入库5张 (got {s1['added']})")
    ids1 = sorted(r["id"] for r in lib.conn.execute(
        "SELECT id FROM photos WHERE batch_id=?", (s1["batch_id"],)))
    check(sorted(s1.get("new_ids") or []) == ids1,
          "stats.new_ids=本批新入库的5个id")
    check(len(page._pending_summary or []) == 5, "导入页登记待小结批次")
    dlg1 = emit_and_take_summary()
    check(dlg1 is not None, "recognition_finished→弹出导入小结")
    if dlg1 is not None:
        check(dlg1.batch_id == s1["batch_id"],
              f"小结对应批次 (got {dlg1.batch_id})")
        check(dlg1.n_photos == 5, f"导入张数=5 (got {dlg1.n_photos})")
        check(dlg1.n_species == 3, f"识别出鸟种=3(A/B/D) (got {dlg1.n_species})")
        check(dlg1.n_pending == 1, f"待复核=1 (got {dlg1.n_pending})")
        check(dlg1.n_nobird == 1, f"没识别出鸟=1 (got {dlg1.n_nobird})")
        lc = {it["code"] for it in dlg1.lifers}
        check(lc == {A, B, D}, f"批次1生涯新种=A/B/D (got {lc})")
        check(dlg1.cheer is not None, "生涯新种非空→庆祝文案")
        check(dlg1.b_review is not None, "有待复核→「去待复核」按钮出现")
        win.switched = None
        dlg1.b_review.click()
        app.processEvents()
        check(win.switched == "review", "「去待复核」切到待复核页")
    k = len(shown)
    ctl.recognition_finished.emit()
    app.processEvents()
    check(len(shown) == k, "小结每批只弹一次(再次信号不重复)")

    # 批次2: C(新种) + 一张更早日期的 D(首见提前但不算新种)
    s2 = import_batch(LIB_DIR / "b2", 410, [
        ("c1.jpg", C, "2026-05-01 08:00:00", 0.9),
        ("d2.jpg", D, "2026-01-02 08:00:00", 0.9)])
    check(s2["added"] == 2, f"批次2入库2张 (got {s2['added']})")
    dlg2 = emit_and_take_summary()
    check(dlg2 is not None, "批次2小结弹出")
    if dlg2 is not None:
        check(dlg2.n_photos == 2, f"导入张数=2 (got {dlg2.n_photos})")
        check(dlg2.n_species == 2, f"鸟种数=2(C/D) (got {dlg2.n_species})")
        check(dlg2.n_pending == 0, f"待复核=0 (got {dlg2.n_pending})")
        check(dlg2.n_nobird == 0, f"没识别出鸟=0 (got {dlg2.n_nobird})")
        lc2 = [it["code"] for it in dlg2.lifers]
        check(lc2 == [C], f"批次2生涯新种只有C (got {lc2})")
        c_it = dlg2.lifers[0] if dlg2.lifers else {}
        check(c_it.get("first_seen", "").startswith("2026-05-01"),
              f"C首见日期=2026-05-01 (got {c_it.get('first_seen')})")
        mind = lib.conn.execute(
            "SELECT MIN(vr.taken_at) m FROM v_records vr "
            "JOIN photos p ON p.id=vr.photo_id WHERE vr.eff_code=?",
            (D,)).fetchone()["m"]
        check(mind and mind.startswith("2026-01-02"),
              f"D首见已被提前到2026-01-02 (got {mind})")
        check(dlg2.b_review is None, "无待复核→无「去待复核」按钮")
        check(dlg2.cheer is not None, "C为新种→庆祝文案")

    # 全部重复跳过 → 不登记不弹
    k = len(shown)
    page._launch_import(scan_sources([LIB_DIR / "b1"]), "ref", None, "GLOBAL")
    got = []
    page.import_thread.done.connect(got.append)
    check(wait_import_done(), "重复导入线程完成")
    s3 = got[0]
    check(s3["added"] == 0 and s3["skipped_dup"] == 5,
          f"重复导入全跳过 (added={s3['added']}, dup={s3['skipped_dup']})")
    check(not page._pending_summary, "全重复跳过→不登记待小结")
    ctl.recognition_finished.emit()
    app.processEvents()
    check(len(shown) == k, "全重复跳过→不弹小结")

    # 批次3: A 再次出现(库外已有) → 生涯新种为空文案
    s4 = import_batch(LIB_DIR / "b3", 420, [
        ("a3.jpg", A, "2026-02-01 08:00:00", 0.9)])
    check(s4["added"] == 1, f"批次3入库1张 (got {s4['added']})")
    dlg3 = emit_and_take_summary()
    check(dlg3 is not None, "批次3小结弹出")
    if dlg3 is not None:
        check(dlg3.lifers == [], "批次3生涯新种为空(A此前已见)")
        check(dlg3.cheer is None, "无庆祝文案")
        check(dlg3.n_species == 1 and dlg3.n_photos == 1,
              f"数字=1张/1种 (got {dlg3.n_photos}/{dlg3.n_species})")

    # ---------- [7] 过片打星: 小结按钮/勾选记忆/直接过片路由 ----------
    print("[7] 过片打星: b_cull/chk_auto_cull/auto_cull_after_import路由")
    import app.ui.cull_dialog as cull_mod

    class CullStub:
        """CullDialog替身: 记录构造参数, 不弹模态不真建UI。"""
        instances = []

        def __init__(self, lib_, win_, photo_ids, parent=None, handlers=None):
            self.lib, self.win = lib_, win_
            self.photo_ids = list(photo_ids or [])
            CullStub.instances.append(self)

        def exec(self):
            pass

    orig_cull = cull_mod.CullDialog
    cull_mod.CullDialog = CullStub
    tl_calls = []

    class TlStub:
        """时间线替身: 主窗口有 timeline 时小结/导入页优先走它的
        _open_cull(真实实现会接线分享/收藏/导出并刷新发信号)。"""

        def _open_cull(self, ids):
            tl_calls.append(list(ids))

    win.timeline = TlStub()
    lib.set_setting("auto_cull_after_import", "0")
    ids4 = sorted(r["id"] for r in lib.conn.execute(
        "SELECT id FROM photos WHERE batch_id=?", (s4["batch_id"],)))

    # 有待复核的小结: 「过片打星…」出现且非主按钮(主按钮仍是「去待复核」),
    # 勾选「直接进入过片」立即写库
    dlgp = isum_mod.ImportSummaryDialog(lib, s1["batch_id"], ids1, win=win)
    check(dlgp.b_cull is not None, "小结出现「过片打星…」按钮")
    check(dlgp.b_review is not None
          and dlgp.b_review.objectName() == "Primary"
          and dlgp.b_cull.objectName() != "Primary",
          "有待复核→「去待复核」保持主按钮, b_cull普通样式")
    check(dlgp._cull_ids() == ids1,
          f"_cull_ids=本批new_ids ({len(ids1)}张)")
    check(not dlgp.chk_auto_cull.isChecked(), "勾选初值=设置0→未勾")
    dlgp.chk_auto_cull.setChecked(True)
    check(lib.get_setting("auto_cull_after_import", "0") == "1",
          "勾上→设置auto_cull_after_import=1立即落库")
    dlgp.b_cull.click()
    app.processEvents()
    check(bool(tl_calls) and tl_calls[-1] == ids1,
          "点「过片打星…」→小结关闭并走timeline._open_cull(ids)")

    # 无待复核的小结: 「过片打星…」是主按钮; new_ids没给时按批次兜底
    dlgn = isum_mod.ImportSummaryDialog(lib, s4["batch_id"], ids4, win=win)
    check(dlgn.n_pending == 0 and dlgn.b_review is None
          and dlgn.b_cull is not None
          and dlgn.b_cull.objectName() == "Primary",
          "无待复核→「过片打星…」成为主按钮")
    dlgn2 = isum_mod.ImportSummaryDialog(lib, s4["batch_id"], None, win=win)
    check(dlgn2._cull_ids() == ids4, "new_ids没给→按batch_id兜底查整批")

    # 导入页: 勾选与设置双向同步(refresh/showEvent)
    check(hasattr(page, "chk_auto_cull"), "导入页有「直接进入过片」勾选")
    page.refresh()
    check(page.chk_auto_cull.isChecked()
          and lib.get_setting("auto_cull_after_import") == "1",
          "refresh后导入页勾选态与设置同步(勾上)")
    lib.set_setting("auto_cull_after_import", "0")
    page.hide()
    page.show()
    app.processEvents()
    check(not page.chk_auto_cull.isChecked(),
          "showEvent后勾选态同步(取消)——小结里改过回页面也对上")

    # 设置=1: 识别收尾→直接进过片(时间线路径), 不弹小结, 不就地构造
    on_changed = {"n": 0}

    def _count_changed():
        on_changed["n"] += 1

    win.library_changed.connect(_count_changed)
    page._pending_summary = list(ids4)
    page._pending_summary_batch = s4["batch_id"]
    lib.set_setting("auto_cull_after_import", "1")
    page.refresh()
    k = len(shown)
    n_stub0 = len(CullStub.instances)
    ctl.recognition_finished.emit()
    app.processEvents()
    check(len(shown) == k, "设置=1→不弹导入小结")
    check(bool(tl_calls) and tl_calls[-1] == ids4,
          "设置=1→识别收尾直接进过片(时间线路径)")
    check(len(CullStub.instances) == n_stub0,
          "有时间线→优先走时间线(不就地构造CullDialog)")

    # 主窗口没有timeline: 兜底就地构造CullDialog, 结束后发library_changed
    del win.timeline
    page._pending_summary = list(ids4)
    page._pending_summary_batch = s4["batch_id"]
    k = len(shown)
    n0 = on_changed["n"]
    ctl.recognition_finished.emit()
    app.processEvents()
    check(len(shown) == k, "兜底路径同样不弹小结")
    check(len(CullStub.instances) == n_stub0 + 1
          and CullStub.instances[-1].photo_ids == ids4,
          "无timeline→就地构造CullDialog(本批ids)")
    check(on_changed["n"] == n0 + 1, "兜底结束后发library_changed")

    # 设置=0: 恢复照常弹小结
    lib.set_setting("auto_cull_after_import", "0")
    page.refresh()
    page._pending_summary = list(ids4)
    page._pending_summary_batch = s4["batch_id"]
    k = len(shown)
    ctl.recognition_finished.emit()
    app.processEvents()
    check(len(shown) == k + 1, "设置=0→恢复照常弹导入小结")

    win.library_changed.disconnect(_count_changed)
    cull_mod.CullDialog = orig_cull

    # 中/英 × 有无待复核: 渲染后逐按钮断言文字不被截断(布局分配宽度
    # ≥按钮sizeHint, 且 ≥显示字宽+边距), 「&&」转义后 EN 显示字面 &
    from app.i18n import set_lang as _set_lang

    def _buttons_fit(dlg, tag):
        dlg.layout().activate()
        for b in dlg.findChildren(QPushButton):
            # Qt助记符规则: &&→显示字面&, 裸&被吞——先还原真实显示文本
            shown = b.text().replace("&&", "\x00").replace("&", "") \
                .replace("\x00", "&")
            need = b.fontMetrics().horizontalAdvance(shown)
            check(b.width() >= b.sizeHint().width() - 1
                  and b.width() >= need + 18,
                  f"[{tag}] 按钮文字不截断 ({shown}: {b.width()}≥"
                  f"max({b.sizeHint().width()}, {need}+18))")

    _set_lang("en")
    d_en0 = isum_mod.ImportSummaryDialog(lib, s4["batch_id"], ids4, win=win)
    check(d_en0.b_cull.text() == "Cull && rate…",
          f"EN「过片打星…」用&&转义 (got {d_en0.b_cull.text()!r})")
    check("&" not in d_en0.chk_auto_cull.text().replace("&&", ""),
          f"EN勾选文本无未转义裸& ({d_en0.chk_auto_cull.text()!r})")
    check(d_en0.width() >= 520, f"EN宽度≥起步520 (w={d_en0.width()})")
    _buttons_fit(d_en0, "EN/无待复核")
    d_en1 = isum_mod.ImportSummaryDialog(lib, s1["batch_id"], ids1, win=win)
    check(d_en1.width() >= d_en0.width(),
          f"EN四按钮行不被固定宽度压紧 (w={d_en1.width()}≥{d_en0.width()})")
    _buttons_fit(d_en1, "EN/有待复核")
    _set_lang("zh")
    d_zh1 = isum_mod.ImportSummaryDialog(lib, s1["batch_id"], ids1, win=win)
    _buttons_fit(d_zh1, "ZH/有待复核")

    # ---------- [8] 静态检查 ----------
    print("[8] 静态检查")
    import subprocess
    for script in ("tools/check_i18n_static.py", "tools/check_undef_names.py",
                   "tools/check_dead_code.py"):
        r = subprocess.run([sys.executable, "-X", "utf8", str(PROJ / script)],
                           capture_output=True, cwd=str(PROJ))
        out = ((r.stdout or b"").decode("utf-8", "replace")
               + (r.stderr or b"").decode("utf-8", "replace")).strip()
        print(out if out else f"({script}: 无输出)")
        check(r.returncode == 0, f"{script} 退出码={r.returncode}")

    # ---------- 收尾 ----------
    if page.preview_thread is not None and page.preview_thread.isRunning():
        page.preview_thread.stop()
        page.preview_thread.wait(5000)
    if page.import_thread is not None and page.import_thread.isRunning():
        page.import_thread.wait(30000)
    if ctl._roots_thread is not None and ctl._roots_thread.isRunning():
        ctl._roots_thread.wait(10000)
    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.conn.close()


if __name__ == "__main__":
    main()
