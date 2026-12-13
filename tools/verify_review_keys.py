# -*- coding: utf-8 -*-
"""待复核页快捷键验证(2026-12-13 WP-S):
↓/↑ 换行、1~9 选当前行下拉第n项(第1项=保持)、回车=「确认」按钮同动作
(行消失后当前行落到「原来下一张」, 已是最后一张落到新的最后一行)、
Esc清高亮; 行内按钮(查看)上的回车仍归按钮; 焦点在页外导航按钮(模拟
侧栏)上时导航键接管并把焦点收进页面、回车确认当前行而页外按钮不被
触发; 焦点在下拉框编辑区(临时可编辑)时数字键不生效。

自包含: 临时库与合成照片放 data/_review_keys/, 结束整个删除。
UI 部分照 verify_culling_fix.py / verify_feedback2.py 的现成写法构造
ReviewPage(真实窗口平台跑, 过程中会短暂弹出窗口)。
用法: python tools/verify_review_keys.py   (离线, 合成图, 不跑模型)
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_review_keys"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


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
        for d in (LIB_DIR,):
            shutil.rmtree(d, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


def settle_before_exit():
    """收尾(照 verify_culling_fix._settle_before_exit): 防退出阶段
    偶发 0xC0000409/段错误——等线程池排空→关顶层窗口→processEvents。"""
    import gc
    import time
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


def make_img(path: Path, i: int):
    """i不同的合成图(像素不同→hash不同), 有主体块供缩略图渲染。"""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (70 + (i * 40) % 160, 110, 150))
    d = ImageDraw.Draw(im)
    d.ellipse([30 + (i * 25) % 90, 40, 180 + (i * 25) % 90, 200],
              fill=(230, 200, 120))
    im.save(path, "JPEG")


def run(app):
    from PySide6.QtCore import QEvent, QObject, Qt, Signal
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (QApplication, QPushButton, QVBoxLayout,
                                   QWidget)
    import app.media as media
    from app.db import Library
    from app.i18n import t
    from app.ui.review_page import ReviewPage

    lib = Library(LIB_DIR)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    codes = [r["code"] for r in lib.conn.execute(
        "SELECT code FROM species WHERE in_classifier=1 LIMIT 6").fetchall()]
    K, B, C, D = codes[:4]      # K=识别原鸟种, B/C/D=top5候选

    added = [0]

    def add(conf, day) -> int:
        """待复核记录一条: 置信度<0.5进队列, top5给足3个候选。"""
        i = added[0]
        added[0] += 1
        p = LIB_DIR / f"p{i}.jpg"
        make_img(p, i)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-06-{day:02d} 08:00:00"))
        lib.add_records(pid, [{"species_code": K, "confidence": conf,
                               "top5": [{"code": K, "prob": conf},
                                        {"code": B, "prob": 0.02},
                                        {"code": C, "prob": 0.01},
                                        {"code": D, "prob": 0.01}]}])
        return pid

    # 队列按confidence升序: p0=0.10, p1=0.20, p2=0.30, p3=0.40
    for conf, day in ((0.10, 1), (0.20, 2), (0.30, 3), (0.40, 4)):
        add(conf, day)

    class _Win(QWidget):
        library_changed = Signal()

    win = _Win()
    # 复现真实布局: 同一窗口里页外放一个导航按钮占位——真实应用里侧栏
    # 按钮与待复核页同窗, 点侧栏打开页面后焦点常留在按钮上
    holder = QWidget()
    hv = QVBoxLayout(holder)
    side_btn = QPushButton("待复核(导航占位)")
    # autoDefault让占位按钮对回车有反应(普通按钮会忽略回车)——这样旧实现
    # 「回车让位给页外按钮」的缺陷可被本脚本抓住(真实场景=导航被重新触发)
    side_btn.setAutoDefault(True)
    hv.addWidget(side_btn)
    page = ReviewPage(lib, win)
    hv.addWidget(page, 1)
    holder.resize(1280, 800)
    holder.show()
    holder.activateWindow()
    app.processEvents()
    page.refresh()
    app.processEvents()

    def row_ids():
        return [r["item"]["record_id"] for r in page._rows]

    def hl_cards():
        return [r["card"].objectName() for r in page._rows
                if r["card"].objectName() == "ReviewCurrent"]

    # ---------- [1] 当前行: 默认第一行 + ↓/↑换行 + Esc清高亮 ----------
    print("[1] 当前行与↑↓/Esc")
    rows = list(page._rows)
    check(len(rows) == 4, f"待复核4行 (得{len(rows)})")
    check(page._cur_id == rows[0]["item"]["record_id"], "默认当前行=第一行")
    check(rows[0]["card"].objectName() == "ReviewCurrent"
          and len(hl_cards()) == 1, "第一行带选中样式(专属objectName)")
    check(bool(rows[0]["card"].styleSheet()), "选中行有局部样式表")
    QTest.keyClick(page, Qt.Key_Down)
    check(page._cur_id == rows[1]["item"]["record_id"], "↓ → 第二行")
    check(rows[1]["card"].objectName() == "ReviewCurrent"
          and rows[0]["card"].objectName() == "Card", "高亮随行移动")
    QTest.keyClick(page, Qt.Key_Down)
    check(page._cur_id == rows[2]["item"]["record_id"], "↓ → 第三行")
    QTest.keyClick(page, Qt.Key_Up)
    check(page._cur_id == rows[1]["item"]["record_id"], "↑ → 回第二行")
    QTest.keyClick(page, Qt.Key_Up)
    QTest.keyClick(page, Qt.Key_Up)
    check(page._cur_id == rows[0]["item"]["record_id"], "第一行再↑不越界")
    QTest.keyClick(page, Qt.Key_Escape)
    check(page._cur_id is None and not hl_cards(), "Esc清除当前行高亮")
    QTest.keyClick(page, Qt.Key_Down)
    check(page._cur_id == rows[0]["item"]["record_id"], "清掉后↓重新落到第一行")
    QTest.keyClick(page, Qt.Key_Escape)
    check(page._cur_id is None, "Esc再清")
    QTest.keyClick(page, Qt.Key_Up)
    check(page._cur_id == rows[3]["item"]["record_id"], "清掉后↑落到最后一行")

    # ---------- [2] 数字键选当前行下拉候选 ----------
    print("[2] 数字键选候选")
    QTest.keyClick(page, Qt.Key_Escape)
    QTest.keyClick(page, Qt.Key_Down)
    check(page._cur_id == rows[0]["item"]["record_id"], "回到第一行(供数字键测试)")
    combo = page._rows[0]["combo"]
    check(combo.currentIndex() == 0 and combo.count() == 4,
          f"下拉初始=第1项(保持), 共4项 (得{combo.count()}项)")
    QTest.keyClick(page, Qt.Key_2)
    check(combo.currentIndex() == 1 and combo.currentData() == B,
          "按2 → 选中第2项(top5候选)")
    QTest.keyClick(page, Qt.Key_3)
    check(combo.currentIndex() == 2 and combo.currentData() == C,
          "按3 → 选中第3项")
    QTest.keyClick(page, Qt.Key_9)
    check(combo.currentIndex() == 2, "按9超出项数(4项)不动")
    QTest.keyClick(page, Qt.Key_1)
    check(combo.currentIndex() == 0, "按1 → 回第1项(保持)")

    # ---------- [3] 回车确认=确认按钮同动作, 当前行落到「原来下一张」 ----------
    print("[3] 回车确认与重新定位")
    QTest.keyClick(page, Qt.Key_2)          # 第一行选中候选B
    rid0 = row_ids()[0]
    nxt = row_ids()[1]
    QTest.keyClick(page, Qt.Key_Return)
    check(len(page._rows) == 3, f"回车确认后行数4→3 (得{len(page._rows)})")
    rec = lib.conn.execute(
        "SELECT confirmed_code, reviewed FROM records WHERE id=?",
        (rid0,)).fetchone()
    check(rec["confirmed_code"] == B and rec["reviewed"] == 1,
          "与「确认」按钮同动作: 候选B写入+标记已复核")
    check(page._cur_id == nxt and row_ids()[0] == nxt,
          "当前行重新定位到「原来下一张」的记录id")
    check(page._rows[0]["card"].objectName() == "ReviewCurrent"
          and len(hl_cards()) == 1, "重建后高亮落在新当前行")

    # ---------- [4] 最后一张回车 → 落到新的最后一行 ----------
    print("[4] 最后一张确认落到新的最后一行")
    QTest.keyClick(page, Qt.Key_Down)
    QTest.keyClick(page, Qt.Key_Down)       # → 第三行(最后一张)
    ids_before = row_ids()
    check(page._cur_id == ids_before[-1], "已定位到最后一行")
    QTest.keyClick(page, Qt.Key_Enter)      # 保持(第1项)直接回车
    check(len(page._rows) == 2, f"行数3→2 (得{len(page._rows)})")
    rec = lib.conn.execute(
        "SELECT confirmed_code FROM records WHERE id=?",
        (ids_before[-1],)).fetchone()
    check(rec["confirmed_code"] == K, "保持项=原识别鸟种写入")
    check(page._cur_id == ids_before[1], "已是最后一张 → 落到新的最后一行")

    # ---------- [5] 焦点在本页行内按钮(查看): 回车仍投递给按钮本身 ----------
    print("[5] 行内按钮上的回车仍归按钮(过滤器让路)")
    rows = list(page._rows)                 # 剩原p1/原p2两行, 当前行=原p2
    view_btn = next(b for b in rows[0]["card"].findChildren(QPushButton)
                    if b.text() == t("查看", "View"))
    got = [0]

    class _KeySpy(QObject):
        """记录目标按钮实际收到的回车键(验证过滤器让路, 不动业务)。"""

        def eventFilter(self, obj, ev):
            if ev.type() == QEvent.Type.KeyPress \
                    and ev.key() in (Qt.Key_Return, Qt.Key_Enter):
                got[0] += 1
            return False

    spy = _KeySpy()
    view_btn.installEventFilter(spy)
    view_btn.setFocus()
    app.processEvents()
    check(QApplication.focusWidget() is view_btn, "焦点在该行「查看」按钮上")
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Return)
    app.processEvents()
    check(got[0] == 1, f"回车键投递到了行内按钮 (按键数={got[0]})")
    check(len(page._rows) == 2, "行数不变(行内按钮不被过滤器代按)")
    rec = lib.conn.execute(
        "SELECT confirmed_code, reviewed FROM records WHERE id=?",
        (rows[0]["item"]["record_id"],)).fetchone()
    check(rec["confirmed_code"] is None and rec["reviewed"] == 0,
          "过滤器没有替行内按钮做确认")
    view_btn.removeEventFilter(spy)

    # ---------- [6] 焦点在页外导航按钮: 接管导航键, 回车=确认当前行 ----------
    print("[6] 页外导航按钮持焦点: 焦点收进页面, 回车确认当前行")
    add(0.05, 5)                            # 补两条待复核保证行数充足
    add(0.06, 6)
    page.refresh()
    app.processEvents()
    ids6 = row_ids()                        # [p4, p5, 原p1, 原p2]
    QTest.keyClick(page, Qt.Key_Escape)
    QTest.keyClick(page, Qt.Key_Down)       # 清掉后↓回第一行
    check(page._cur_id == ids6[0], "回到第一行")
    side_clicks = [0]
    side_btn.clicked.connect(
        lambda *_: side_clicks.__setitem__(0, side_clicks[0] + 1))
    side_btn.setFocus()
    app.processEvents()
    check(QApplication.focusWidget() is side_btn,
          "复现真实场景: 焦点在页外导航按钮上")
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Down)
    check(page._cur_id == ids6[1], "↓: 当前行移到第二行")
    fw = QApplication.focusWidget()
    check(fw is not side_btn and page.isAncestorOf(fw),
          "接管导航键后焦点已移进页面(不再留在页外按钮)")
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_2)
    check(page._rows[1]["combo"].currentIndex() == 1
          and page._rows[1]["combo"].currentData() == B,
          "数字2选中当前行第2项候选")
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Return)
    app.processEvents()
    check(len(page._rows) == 3, f"回车确认当前行 4→3 (得{len(page._rows)})")
    rec = lib.conn.execute(
        "SELECT confirmed_code, reviewed FROM records WHERE id=?",
        (ids6[1],)).fetchone()
    check(rec["confirmed_code"] == B and rec["reviewed"] == 1,
          "确认写入所选候选B(与确认按钮同动作)")
    check(page._cur_id == ids6[2], "当前行落到「原来下一张」")
    check(side_clicks[0] == 0, "页外导航按钮全程未被回车触发")
    QTest.mouseClick(side_btn, Qt.MouseButton.LeftButton)   # 对照: 真点会计数
    app.processEvents()
    check(side_clicks[0] == 1, "对照: 鼠标真点该按钮会计数(spy有效)")

    # ---------- [7] 焦点在下拉框编辑区: 数字键不生效 ----------
    print("[7] 焦点在下拉框编辑区时不抢数字键")
    cur = next(r for r in page._rows
               if r["item"]["record_id"] == page._cur_id)
    combo = cur["combo"]                    # 当前行(第2行)的下拉
    check(page._cur_id == row_ids()[1], "当前行=第2行")
    before_idx = combo.currentIndex()
    n_before = len(page._rows)
    combo.setEditable(True)                 # 临时开编辑区(模拟输入场景)
    ed = combo.lineEdit()
    ed.clear()                              # 开编辑区会预填当前项文本
    ed.setFocus()
    app.processEvents()
    QTest.keyClick(ed, Qt.Key_2)
    QTest.keyClick(ed, Qt.Key_3)
    check(ed.text() == "23", f"数字进了编辑区 (得「{ed.text()}」)")
    check(combo.currentIndex() == before_idx, "下拉选项未被数字键改动")
    check(len(page._rows) == n_before, "也没有触发确认(行数不变)")
    rec = lib.conn.execute(
        "SELECT confirmed_code, reviewed FROM records WHERE id=?",
        (page._cur_id,)).fetchone()
    check(rec["confirmed_code"] is None and rec["reviewed"] == 0,
          "当前行记录未被误确认")
    combo.setEditable(False)

    # 静态检查(check_i18n_static/check_undef_names/check_dead_code)不在
    # 本脚本内跑——并行开工期间整树有其他WP的未完文件, 会被误伤;
    # 由主代理验收时统一跑。

    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.conn.close()


if __name__ == "__main__":
    main()
