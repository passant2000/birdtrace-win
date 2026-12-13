# -*- coding: utf-8 -*-
"""通知弹窗与撤销验证(TL1+TL2, 2026-12-13):
① NotifyPopup: 出现(贴主窗口内右下角)/到时自动消失/动作按钮/叠加上限
   3 条/点别处关闭/不抢焦点(弹窗出现后键盘事件仍送到原来的控件);
② MarkUndo: 撤销还原星级与标记(含备注)、get 按图库缓存、过 20 步丢弃
   最旧的、星级还原按开关写回文件(rating_writeback);
③ TL1 调用点: 识别收尾弹了通知且侧栏状态栏文字仍在、有待复核时按钮
   切到待复核页、导入小结会弹的那轮(_pending_summary 非空)不叠通知。

自包含: 临时库与合成照片放 data/_notify_undo/, 结束整个删除。
真实窗口平台跑(过程中会短暂弹窗)。不跑模型。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_notify_undo.py
"""
from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_notify_undo"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def wait_until(app, cond, timeout=6.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    app.processEvents()
    return cond()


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
    """收尾(照 verify_culling_fix): 等线程排空→关顶层窗口→processEvents。"""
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
            try:
                w.close()
                w.deleteLater()
            except RuntimeError:
                pass
        app.processEvents()
        gc.collect()


def make_img(path: Path, i: int):
    """i不同的合成图(像素不同→hash不同)。"""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (70 + (i * 40) % 160, 110, 150))
    d = ImageDraw.Draw(im)
    d.ellipse([30 + (i * 25) % 90, 40, 180 + (i * 25) % 90, 200],
              fill=(230, 200, 120))
    im.save(path, "JPEG")


def close_all_popups():
    from app.ui.notify_popup import NotifyPopup
    for p in list(NotifyPopup._alive):
        p.close_now()


def run(app):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    import app.media as media
    from app.db import Library

    lib = Library(LIB_DIR)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    kcode = lib.conn.execute(
        "SELECT code FROM species LIMIT 1").fetchone()["code"]
    added = [0]

    def add(conf=0.9) -> int:
        """合成照片一张(带识别记录, 把握可选)。"""
        i = added[0]
        added[0] += 1
        p = LIB_DIR / f"p{i}.jpg"
        make_img(p, i)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.add_records(pid, [{"species_code": kcode, "confidence": conf}])
        return pid

    # ---------- [1] NotifyPopup: 出现/定位/不抢焦点 ----------
    print("[1] 弹窗出现/定位/不抢焦点")
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QKeySequence, QShortcut
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton, QWidget
    from app.ui.notify_popup import NotifyPopup

    win = QWidget()
    win.setWindowTitle("主窗口")
    win.resize(1000, 700)
    win.move(120, 90)
    child = QWidget(win)
    child.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    child.resize(50, 50)
    fired = []
    QShortcut(QKeySequence("A"), child, lambda: fired.append(1))
    win.show()
    child.setFocus()
    app.processEvents()

    NotifyPopup.show(win, "识别完成 6/6\n待复核 2 张", ms=60000)
    app.processEvents()
    check(len(NotifyPopup._alive) == 1, "弹窗出现")
    pop = NotifyPopup._alive[-1]
    check(win.geometry().contains(pop.geometry()),
          f"贴在主窗口内右下角 (弹窗={pop.geometry().getRect()}, "
          f"主窗={win.geometry().getRect()})")
    check(QApplication.activeWindow() is win,
          "主窗口仍是活动窗口(弹窗不抢焦点)")
    check(QApplication.focusWidget() is child, "焦点没被动走")
    QTest.keyClick(child, Qt.Key_A)
    app.processEvents()
    check(bool(fired), "弹窗出现后键盘事件仍送到原控件(快捷键照常)")
    # 点别处关闭
    QTest.mouseClick(win, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, QPoint(30, 30))
    app.processEvents()
    check(len(NotifyPopup._alive) == 0, "点别处关闭")

    # ---------- [2] 自动消失 / 动作按钮 / 叠加上限 ----------
    print("[2] 自动消失/动作按钮/叠加上限")
    clicks = []
    NotifyPopup.show(win, "会自动消失", ms=250)
    app.processEvents()
    ok = wait_until(app, lambda: len(NotifyPopup._alive) == 0, timeout=4.0)
    check(ok, "无按钮: ms 毫秒后自动消失")
    NotifyPopup.show(win, "有动作按钮", ms=60000, action_text="去待复核",
                     action_fn=lambda: clicks.append(1))
    app.processEvents()
    pop = NotifyPopup._alive[-1]
    btns = pop.findChildren(QPushButton)
    check(len(btns) == 1, "带动作按钮的弹窗有按钮")
    QTest.mouseClick(btns[0], Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, btns[0].rect().center())
    app.processEvents()
    check(clicks == [1], "点按钮执行了 action_fn")
    ok = wait_until(app, lambda: len(NotifyPopup._alive) == 0, timeout=2.0)
    check(ok, "点按钮后弹窗关闭")
    for i in range(4):
        NotifyPopup.show(win, f"第{i + 1}条", ms=60000)
        app.processEvents()
    check(len(NotifyPopup._alive) == 3, "同时最多叠 3 条")
    close_all_popups()
    app.processEvents()

    # ---------- [3] MarkUndo: 星级/标记还原(含备注) ----------
    print("[3] 撤销还原星级与标记(含备注)")
    from app.core import rating_sync
    from app.core.mark_undo import MarkUndo

    a = add()
    b = add()
    mu = MarkUndo.get(lib)
    check(mu is MarkUndo.get(lib), "get(lib) 按图库缓存同一实例")
    # 星级: 先打 4, 撤销回 0
    mu.push_rating([a], 4)
    lib.set_rating([a], 4)
    check(lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                           (a,)).fetchone()[0] == 4, "改库之前入栈, 星级 4 已写")
    ent = mu.undo()
    check(ent and ent["kind"] == "rating" and ent["n"] == 1
          and ent["label"] == "4 星",
          f"undo 返回 kind/n/label (got {ent})")
    check(lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                           (a,)).fetchone()[0] == 0, "星级撤销回 0")
    # 标记含备注: 原值 keep+备注 → reject → 撤销还原
    lib.set_pick([b], "keep", "构图最佳")
    mu.push_pick([b], "reject")
    lib.set_pick([b], "reject", "糊了")
    ent = mu.undo()
    check(ent and ent["kind"] == "pick" and ent["label"] == "拒绝",
          f"undo 返回标记类 (got {ent})")
    r = lib.conn.execute("SELECT pick, pick_note FROM photos WHERE id=?",
                         (b,)).fetchone()
    check((r["pick"] or "", r["pick_note"] or "") == ("keep", "构图最佳"),
          "标记+备注一起还原")
    # 清除标记 → 撤销还原
    mu.push_pick([b], "")
    lib.set_pick([b], "")
    mu.undo()
    r = lib.conn.execute("SELECT pick, pick_note FROM photos WHERE id=?",
                         (b,)).fetchone()
    check((r["pick"] or "", r["pick_note"] or "") == ("keep", "构图最佳"),
          "清除标记后撤销, 回到 keep+备注")
    # 混合旧值: 一批里各张旧标记不同, 逐张还原
    c = add()
    d = add()
    lib.set_pick([c], "pending", "再看看")
    mu.push_pick([c, d], "keep")
    lib.set_pick([c, d], "keep")
    mu.undo()
    rc = lib.conn.execute("SELECT pick, pick_note FROM photos WHERE id=?",
                          (c,)).fetchone()
    rd = lib.conn.execute("SELECT pick, pick_note FROM photos WHERE id=?",
                          (d,)).fetchone()
    check((rc["pick"] or "", rc["pick_note"] or "") == ("pending", "再看看")
          and (rd["pick"] or "") == "",
          "一批内旧值不同的逐张还原")
    # 旧星级不同的一批
    lib.set_rating([c], 2)
    lib.set_rating([d], 5)
    mu.push_rating([c, d], 1)
    lib.set_rating([c, d], 1)
    mu.undo()
    rc = lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                          (c,)).fetchone()[0]
    rd = lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                          (d,)).fetchone()[0]
    check((rc, rd) == (2, 5), "旧星级不同的一批逐张还原")
    mu.clear()
    check(not mu.can_undo() and mu.undo() is None, "clear 后空栈 undo=None")

    # 另一个图库对象 → 另一个实例
    lib2 = Library(LIB_DIR / "lib2")
    check(MarkUndo.get(lib2) is not MarkUndo.get(lib),
          "不同图库的实例互相独立")
    lib2.conn.close()

    # ---------- [4] 过 20 步丢弃最旧的 ----------
    print("[4] 过 20 步丢弃最旧的")
    ids = [add() for _ in range(25)]
    for pid in ids:
        mu.push_rating([pid], 3)
        lib.set_rating([pid], 3)
    n_undo = 0
    while mu.can_undo():
        mu.undo()
        n_undo += 1
    check(n_undo == 20, f"最多撤销 20 步 (got {n_undo})")
    got = {r["id"]: r["rating"] for r in lib.conn.execute(
        "SELECT id, rating FROM photos WHERE id IN "
        f"({','.join('?' * 25)})", ids)}
    check(all(got[pid] == 3 for pid in ids[:5]),
          "最旧的 5 步被丢弃(未还原, 仍是 3 星)")
    check(all(got[pid] == 0 for pid in ids[5:]),
          "后 20 步全部还原(回 0)")

    # ---------- [5] 星级还原按开关写回文件 ----------
    print("[5] 星级还原按开关写回文件")
    from app.exif import read_rating
    wb = LIB_DIR / "wb.jpg"
    make_img(wb, 999)
    pid = lib.add_photo(str(wb), media.file_hash(wb), wb.stat().st_size,
                        wb.stat().st_mtime, 320, 240, bid)
    lib.set_setting("rating_writeback", "0")   # 开关关: 文件不动
    mu.push_rating([pid], 5)
    rating_sync.set_rating(lib, [pid], 5)
    check(read_rating(str(wb)) == 0, "开关关: 打星不写文件")
    mu.undo()
    check(lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                           (pid,)).fetchone()[0] == 0, "开关关: 撤销只还原库")
    check(read_rating(str(wb)) == 0, "开关关: 撤销不动文件")
    lib.set_setting("rating_writeback", "1")   # 开关开: 写回
    mu.push_rating([pid], 4)
    rating_sync.set_rating(lib, [pid], 4)
    check(read_rating(str(wb)) == 4, "开关开: 打星写进了文件的 XMP")
    ent = mu.undo()
    check(ent and ent["kind"] == "rating", "撤销返回星级步")
    check(lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                           (pid,)).fetchone()[0] == 0, "开关开: 撤销还原库")
    check(read_rating(str(wb)) == 0, "开关开: 撤销把文件里的星级移除")
    lib.set_setting("rating_writeback", "0")   # 还原开关, 免得影响别的节

    # ---------- [6] TL1: 识别收尾的通知 ----------
    print("[6] TL1 识别收尾: 弹通知/侧栏文字仍在/按钮/小结轮不叠")
    from PySide6.QtCore import Signal
    from app.controller import AppController

    low1 = add(conf=0.4)
    low2 = add(conf=0.4)
    high = [add(conf=0.9) for _ in range(4)]

    class WinStub(QWidget):
        library_changed = Signal()

        def __init__(self):
            super().__init__()
            from PySide6.QtWidgets import QLabel
            self.lib = lib
            self.pages = {}
            self.status_chip = QLabel("")
            self.switched = None

        def switch_to(self, key):
            self.switched = key

    class ImpStub:
        import_thread = None
        _pending_summary = None

    win2 = WinStub()
    win2.resize(900, 600)
    win2.show()
    imp = ImpStub()
    win2.pages["import"] = imp
    ctl = AppController(win2)
    ctl.start_aesthetic_backfill = lambda: None   # 测试里不拉起后台回填

    n_all = 6
    summary = {"ok": n_all, "total": n_all, "missing_files": 0}
    ctl._recognition_done(summary)
    app.processEvents()
    chip = win2.status_chip.text()
    check("识别完成" in chip and "待复核 2 张" in chip,
          f"侧栏状态栏文字照常保留 (got {chip!r})")
    check(len(NotifyPopup._alive) == 1, "识别收尾弹了一条通知")
    pop = NotifyPopup._alive[-1]
    check(pop.findChildren(QPushButton) and
          pop.findChildren(QPushButton)[0].text() == "去待复核",
          "有待复核照片时按钮「去待复核」")
    pop.findChildren(QPushButton)[0].click()
    app.processEvents()
    check(win2.switched == "review", "点按钮切到待复核页")
    check(not NotifyPopup._alive, "动作后弹窗关闭")

    # 导入小结会弹的那轮(_pending_summary 非空)不叠通知
    imp._pending_summary = [low1, low2]
    ctl._recognition_done(summary)
    app.processEvents()
    check(len(NotifyPopup._alive) == 0, "导入小结会弹的那轮不叠通知")
    imp._pending_summary = None

    # 全部高置信度: 无按钮
    lib.conn.execute("UPDATE records SET confidence=0.9")
    lib.conn.commit()
    ctl._recognition_done(summary)
    app.processEvents()
    check(len(NotifyPopup._alive) == 1, "重新识别(无小结轮)照样弹通知")
    pop = NotifyPopup._alive[-1]
    check(not pop.findChildren(QPushButton), "无待复核时没有动作按钮")
    check(_popup_text(pop) == win2.status_chip.text(),
          "通知文字与侧栏状态栏同一份")
    close_all_popups()
    app.processEvents()
    ctl.stop_bg_workers()
    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.conn.close()


def _popup_text(pop):
    """取弹窗的文字标签(唯一一个 QLabel)。"""
    from PySide6.QtWidgets import QLabel
    labs = pop.findChildren(QLabel)
    return labs[0].text() if labs else ""


if __name__ == "__main__":
    main()
