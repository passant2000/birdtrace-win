# -*- coding: utf-8 -*-
"""过片双轴进度验证(R3, 规格UX_UI_REMEDIATION_SPEC_V1 15.3): CullDialog 的
范围四项/进入定位/前进规则(表7-2)/清除不前进/撤销(含小结页)/占位页与
「继续处理 X (N)」/空范围占位/tooltip/数据层不变量/撤销栈/自动预选联动/
文案(无「未处理/已处理/跳过已处理」)/外部修改以库为准(_on_reactivate)/
小结页撤销别处操作。P01–P24 一条不落(15.3 原文)。

夹具: A(0,'') B(3,'') C(0,'keep') D(5,'pending') E(4,'reject), 按 A B C D E
顺序传入; 每个阶段前用 SQL 重置回初始态(初始态本身即 P16/P19 的口径)。
自包含: 临时库(主库 + P19 参照库)放 data/_cull_progress/, 结束整个删除。
真实窗口平台跑(过程中会短暂弹窗)。不跑模型。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_cull_progress.py
"""
from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_cull_progress"
REF_DIR = PROJ / "data" / "_cull_progress_ref"
FAILED = {"v": False}

# 15.3 夹具(星级, 保留状态)
INIT = {"A": (0, ""), "B": (3, ""), "C": (0, "keep"),
        "D": (5, "pending"), "E": (4, "reject")}
# P05 终态(7.11 场景 1 走完): A(4,keep) B(3,reject) C(0,keep) D(5,pending)
# E(4,reject)
S1 = {"A": (4, "keep"), "B": (3, "reject"), "C": (0, "keep"),
      "D": (5, "pending"), "E": (4, "reject")}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def settle_before_exit():
    """收尾(照 verify_cull_mode): 等线程排空→关顶层窗口→processEvents。"""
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
    """i 不同的合成图(像素不同→hash 不同)。"""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (70 + (i * 40) % 160, 110, 150))
    d = ImageDraw.Draw(im)
    d.ellipse([30 + (i * 25) % 90, 40, 180 + (i * 25) % 90, 200],
              fill=(230, 200, 120))
    im.save(path, "JPEG")


def build_lib(d: Path):
    """5 张合成照片, 顺序 A B C D E(两个库同序 → id 一一对应)。"""
    import app.media as media
    from app.db import Library
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
        if d.exists():
            time.sleep(0.5)
            shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    lib = Library(d)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    kcode = lib.conn.execute(
        "SELECT code FROM species LIMIT 1").fetchone()["code"]
    pids = {}
    for i, key in enumerate(("A", "B", "C", "D", "E")):
        p = d / f"ph_{key}.jpg"
        make_img(p, i)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.add_records(pid, [{"species_code": kcode, "confidence": 0.9}])
        r, pk = INIT[key]
        lib.conn.execute("UPDATE photos SET rating=?, pick=? WHERE id=?",
                         (r, pk, pid))
        pids[key] = pid
    lib.conn.commit()
    return lib, pids


def run(app):
    from PySide6.QtCore import QPoint, QEvent, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QLabel, QWidget

    import app.media as media
    from app.core import rating_sync
    from app.core.mark_undo import MarkUndo
    from app.db import Library
    from app import i18n
    from app.ui.cull_dialog import CullDialog

    lib, PID = build_lib(LIB_DIR)
    ref, RP = build_lib(REF_DIR)          # P19 参照库(同序 → id 对应)
    IDS = [PID[k] for k in ("A", "B", "C", "D", "E")]
    win = QWidget()
    win.show()
    app.processEvents()

    schema_version0 = lib.conn.execute("PRAGMA schema_version").fetchone()[0]
    tables0 = [r[0] for r in lib.conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]

    def reset_states(states=None):
        """夹具重置为初始态(或给定状态), 并清撤销栈防跨阶段串味。"""
        for key, (r, p) in (states or INIT).items():
            lib.conn.execute("UPDATE photos SET rating=?, pick=? WHERE id=?",
                             (r, p, PID[key]))
        lib.conn.commit()
        MarkUndo.get(lib).clear()
        # P1-10: 清掉持久化的范围/开关/位置/窗口尺寸，隔离各阶段——
        # 本脚本旧阶段都把每次 open_dlg 当全新实例；P1-10 专项在 [P25]
        # 单独验证「同批重开恢复」。
        lib.conn.execute("DELETE FROM settings WHERE key='dlg:cull_dialog'")
        lib.conn.commit()

    def state_of(key):
        r = lib.conn.execute("SELECT rating, pick FROM photos WHERE id=?",
                             (PID[key],)).fetchone()
        return int(r["rating"] or 0), (r["pick"] or "")

    def open_dlg(ids=None, **kw):
        d = CullDialog(lib, win, IDS if ids is None else ids, **kw)
        d.show()
        t0 = time.time()
        while QApplication.activeWindow() is not d and time.time() - t0 < 5:
            app.processEvents()
            time.sleep(0.02)
        return d

    def close_dlg(d):
        try:
            d.close()
        except RuntimeError:
            pass
        d.deleteLater()
        app.processEvents()

    def placeholder_text(d):
        ov = getattr(d.view, "_overlay", None)
        if ov is not None and ov.isVisible():
            return ov.text()
        # 占位页(栈页 2): 完成页/空态的标题标签
        title = getattr(d, "_ph_title", None)
        if title is not None and d.stack.currentIndex() == 2:
            return title.text()
        return ""

    # ---------- P01–P06: 四项下拉/进度/前进规则/小结与跳过行 ----------
    print("[P01-P06] 下拉四项; 全部范围: 打星不前进、K 前进不漏 B、"
          "X 到末尾出小结; 小结页动作行隐藏")
    reset_states()
    d = open_dlg()
    # P01
    check([d.scope_combo.itemData(i) for i in range(4)] == [0, 1, 2, 3],
          "P01 下拉四项 data=0/1/2/3")
    check([d.scope_combo.itemText(i) for i in range(4)]
          == ["全部 · 5", "未评星 · 2", "未决定 · 2", "待定 · 1"],
          f"P01 文字带实时张数 "
          f"(got {[d.scope_combo.itemText(i) for i in range(4)]})")
    # P02
    check(d._cur_id() == PID["A"],
          f"P02 全部+跳过已完成: 打开后当前=A (got {d._cur_id()})")
    check(d.progress_lab.text() == "评星 3/5 · 保留决定 3/5",
          f"P02 进度=评星 3/5 · 保留决定 3/5 (got {d.progress_lab.text()!r})")
    # P03
    QTest.keyClick(d, Qt.Key_4)
    app.processEvents()
    check(d._cur_id() == PID["A"] and state_of("A")[0] == 4,
          "P03 全部: A 按 4 → 仍在 A, rating=4")
    check(d.progress_lab.text() == "评星 4/5 · 保留决定 3/5",
          f"P03 进度=评星 4/5 · 保留决定 3/5 (got {d.progress_lab.text()!r})")
    # P04
    QTest.keyClick(d, Qt.Key_K)
    app.processEvents()
    check(d._cur_id() == PID["B"],
          f"P04 A 按 K → 当前=B(只有星级的 B 不再被跳过) (got {d._cur_id()})")
    check("保留决定 4/5" in d.progress_lab.text(),
          f"P04 进度含 保留决定 4/5 (got {d.progress_lab.text()!r})")
    # P05 (B 按 X; 桩化保护检查为通过)
    from app.ui import last_usable
    orig_confirm = last_usable.confirm_last_usable
    last_usable.confirm_last_usable = \
        lambda *a, **k: (True, set())
    try:
        QTest.keyClick(d, Qt.Key_X)
        app.processEvents()
    finally:
        last_usable.confirm_last_usable = orig_confirm
    check(d._ended and d.stack.currentIndex() == 1,
          "P05 B 按 X → 走到末尾 → 小结页")
    txt = d.sum_lab.text()
    check("已评星 4 · 已决定 5" in txt and
          "本次：打星 1 · 保留 1 · 待定 0 · 拒绝 1" in txt,
          f"P05 小结含两行统计 (got {txt!r})")
    cont = {getattr(b, "_cont_scope", None): b for b in d.sum_cont_btns}
    check(2 not in cont and 1 in cont and cont[1].text() == "继续处理未评星 (1)",
          f"P05 继续处理按钮: 无未决定、有未评星 (1) (got {list(cont)})")
    # P06
    check(d.act_row_w.isVisible() is False,
          "P06 小结页动作行容器不可见")
    check("Ctrl+Z 撤销上一步" in d.hint_lab.text(),
          f"P06 提示行换成 Ctrl+Z 撤销上一步 (got {d.hint_lab.text()!r})")
    close_dlg(d)
    # P05 终态留到 P16(b) 用: 记下并复位
    check(state_of("A") == (4, "keep") and state_of("B") == (3, "reject"),
          "P05 终态落库: A(4,keep) B(3,reject)")

    # ---------- P07–P09: 未评星范围(打星前进; K 不前进) ----------
    print("[P07-P09] 未评星: 队列=[A,C]; A 按 3 前进; C 按 K 留在原处、按 5 到小结")
    reset_states()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(1)
    app.processEvents()
    # P07
    check(d._scope_ids == [PID["A"], PID["C"]],
          f"P07 未评星队列=[A,C] (got {d._scope_ids})")
    check(d.progress_lab.text() == "已评星 0/2",
          f"P07 进度=已评星 0/2 (got {d.progress_lab.text()!r})")
    # P08
    QTest.keyClick(d, Qt.Key_3)
    app.processEvents()
    check(d._cur_id() == PID["C"] and d.progress_lab.text() == "已评星 1/2",
          f"P08 A 按 3 → 前进到 C, 进度 1/2 (got {d._cur_id()}, "
          f"{d.progress_lab.text()!r})")
    # P09
    QTest.keyClick(d, Qt.Key_K)
    app.processEvents()
    check(d._cur_id() == PID["C"],
          "P09 C 按 K(原已是 keep)→ 留在 C(星级轴未完成不前进)")
    QTest.keyClick(d, Qt.Key_5)
    app.processEvents()
    check(d._ended, "P09 C 按 5 → 前进到末尾 → 小结页")
    close_dlg(d)

    # ---------- P10–P12: 未决定范围与「继续处理待定」 ----------
    print("[P10-P12] 未决定: A K → B, B P → 小结(标题含未决定); "
          "继续处理待定 → [B,D] 计数延续; 待定里 P/4 不前进、K 到小结")
    reset_states()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(2)
    app.processEvents()
    # P10
    check(d._scope_ids == [PID["A"], PID["B"]],
          f"P10 未决定队列=[A,B] (got {d._scope_ids})")
    QTest.keyClick(d, Qt.Key_K)
    app.processEvents()
    check(d._cur_id() == PID["B"], "P10 A 按 K → 当前=B")
    QTest.keyClick(d, Qt.Key_P)
    app.processEvents()
    check(d._ended and "未决定" in d.sum_title_lab.text(),
          f"P10 B 按 P → 小结, 标题含「未决定」 (got "
          f"{d.sum_title_lab.text()!r})")
    # P11
    cont3 = next((b for b in d.sum_cont_btns
                  if getattr(b, "_cont_scope", None) == 3), None)
    counter_before = d.counter_lab.text()
    check(cont3 is not None and cont3.text() == "继续处理待定 (2)",
          f"P11 小结页有「继续处理待定 (2)」(7.11 场景 2) (got "
          f"{None if cont3 is None else cont3.text()})")
    if cont3 is not None:
        cont3.click()
        app.processEvents()
    check(d._scope == 3 and d._scope_ids == [PID["B"], PID["D"]]
          and d._cur_id() == PID["B"],
          f"P11 点继续处理待定 → scope=3, 队列=[B,D], 当前=B "
          f"(got {d._scope}, {d._scope_ids}, {d._cur_id()})")
    check(d.counter_lab.text() == counter_before
          and "保留 1 · 待定 1" in d.counter_lab.text(),
          f"P11 本次计数延续未清零 (got {d.counter_lab.text()!r})")
    # P12 (B → 手动到 D)
    QTest.keyClick(d, Qt.Key_Right)
    app.processEvents()
    check(d._cur_id() == PID["D"], "P12 手动 → 到 D")
    QTest.keyClick(d, Qt.Key_P)
    app.processEvents()
    check(d._cur_id() == PID["D"],
          "P12 待定范围: D 按 P(仍是待定)→ 不前进")
    QTest.keyClick(d, Qt.Key_4)
    app.processEvents()
    check(d._cur_id() == PID["D"],
          "P12 D 按 4(星级不是目标轴)→ 不前进")
    QTest.keyClick(d, Qt.Key_K)
    app.processEvents()
    check(d._ended, "P12 D 按 K → 前进到末尾 → 小结")
    close_dlg(d)

    # ---------- P13: 手动导航永不跳过 ----------
    print("[P13] 全部: 取消跳过已完成 → 逐张走; 勾上后手动仍逐张走")
    reset_states()
    d = open_dlg()
    d.chk_skip.setChecked(False)
    app.processEvents()
    poses = []
    for _ in range(5):
        QTest.keyClick(d, Qt.Key_Right)
        app.processEvents()
        poses.append((d.pos_lab.text(), d.isVisible()))
    check([p[0] for p in poses[:4]]
          == ["第 2 / 5", "第 3 / 5", "第 4 / 5", "第 5 / 5"],
          f"P13 取消跳过: → 逐张走 (got {[p[0] for p in poses[:4]]})")
    check(poses[4][1] is False,
          f"P13 第 5 次 → 走过末尾(无改动直接关闭) (got {poses[4]})")
    check(not d.isVisible(),
          "P13 第 5 次 → 走过末尾: 无改动直接关闭(不出小结)")
    close_dlg(d)
    reset_states()          # 清掉上一步持久化的「跳过已完成=False」
    d = open_dlg()          # 全新实例, 「跳过已完成」默认勾着
    QTest.keyClick(d, Qt.Key_Right)
    app.processEvents()
    p1 = d.pos_lab.text()
    QTest.keyClick(d, Qt.Key_Right)
    app.processEvents()
    p2 = d.pos_lab.text()
    check(p1 == "第 2 / 5" and p2 == "第 3 / 5"
          and d._cur_id() == PID["C"],
          f"P13 勾着跳过已完成: 手动 → 仍逐张走(C 已完成也停) "
          f"(got {p1}, {p2})")
    close_dlg(d)

    # ---------- P14: 清除不前进且进度回退 ----------
    print("[P14] 未决定: A K → B; ← 回 A; U 清除 → 仍在 A, 进度回退 0/2")
    reset_states()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(2)
    app.processEvents()
    QTest.keyClick(d, Qt.Key_K)
    app.processEvents()
    check(d._cur_id() == PID["B"], "P14 A 按 K → 到 B")
    QTest.keyClick(d, Qt.Key_Left)
    app.processEvents()
    check(d._cur_id() == PID["A"], "P14 ← 回到 A(手动不跳过)")
    QTest.keyClick(d, Qt.Key_U)
    app.processEvents()
    check(d._cur_id() == PID["A"]
          and d.progress_lab.text() == "已决定 0/2"
          and state_of("A") == (0, ""),
          f"P14 U 清除: 仍在 A, 进度回退 已决定 0/2 (got {d._cur_id()}, "
          f"{d.progress_lab.text()!r})")
    close_dlg(d)

    # ---------- P15: 撤销(含小结页上两连撤) ----------
    print("[P15] 未决定: A X → B K → 小结; 小结页 Ctrl+Z → B; 再 Ctrl+Z → A")
    reset_states()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(2)
    app.processEvents()
    QTest.keyClick(d, Qt.Key_X)
    app.processEvents()
    QTest.keyClick(d, Qt.Key_K)
    app.processEvents()
    check(d._ended, "P15 A X → B K → 小结页")
    QTest.keyClick(d, Qt.Key_Z, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    check(not d._ended and d._cur_id() == PID["B"]
          and d._scope_ids == [PID["B"]]
          and d.status_lab.text() == "已撤销：保留（1 张）",
          f"P15 小结页 Ctrl+Z → 浏览态当前=B, 队列=[B], "
          f"状态行=已撤销：保留（1 张） (got {d._cur_id()}, {d._scope_ids}, "
          f"{d.status_lab.text()!r})")
    QTest.keyClick(d, Qt.Key_Z, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    check(d._cur_id() == PID["A"] and d._scope_ids == [PID["A"], PID["B"]]
          and d.status_lab.text() == "已撤销：拒绝（1 张）",
          f"P15 再 Ctrl+Z → 当前=A, 队列=[A,B], "
          f"状态行=已撤销：拒绝（1 张） (got {d._cur_id()}, {d._scope_ids}, "
          f"{d.status_lab.text()!r})")
    close_dlg(d)

    # ---------- P16: 进入定位与「都已完成」占位页 ----------
    print("[P16] 重开定位=第一张未完成; P05 终态重开 → 占位页+继续处理按钮")
    reset_states()          # P15 结束时夹具已回到初始态, 这里再显式复位
    d = open_dlg()
    check(d._cur_id() == PID["A"],
          f"P16 夹具初态重开(新实例): 当前=A (got {d._cur_id()})")
    d.chk_skip.setChecked(False)
    app.processEvents()
    check(d._cur_id() == PID["A"] and d.pos_lab.text() == "第 1 / 5",
          f"P16 取消勾选跳过已完成 → 当前=A(第 1 张) (got {d._cur_id()}, "
          f"{d.pos_lab.text()!r})")
    close_dlg(d)
    reset_states(S1)        # P05 的终态
    d = open_dlg()
    check(d._cur_id() is None and d.stack.currentIndex() == 2,
          f"P16 全部完成后重开 → 无当前张, 占位页 (got {d._cur_id()}, "
          f"{d.stack.currentIndex()})")
    # 验收修正: 占位页位置标签留空、动作行隐藏、提示行换成撤销/关闭
    check(d.pos_lab.text() == "" and not d.act_row_w.isVisible()
          and "Ctrl+Z 撤销上一步" in d.hint_lab.text(),
          f"P16 占位页: 位置空/动作行隐藏/提示行=Ctrl+Z·Esc "
          f"(got pos={d.pos_lab.text()!r}, act={d.act_row_w.isVisible()}, "
          f"hint={d.hint_lab.text()!r})")
    done_title = next((lb for lb in d.done_empty.findChildren(QLabel)
                       if lb.text() == "这个范围里的照片都已完成"), None)
    check(done_title is not None,
          "P16 占位文案=这个范围里的照片都已完成")
    cont = {getattr(b, "_cont_scope", None): b.text()
            for b in d.done_cont_btns}
    check(cont.get(1) == "继续处理未评星 (1)"
          and cont.get(3) == "继续处理待定 (1)" and 2 not in cont,
          f"P16 占位页按钮: 未评星 (1) / 待定 (1), 无未决定 (got {cont})")
    b1 = next(b for b in d.done_cont_btns if getattr(b, "_cont_scope") == 1)
    b1.click()
    app.processEvents()
    check(d._scope == 1 and d._cur_id() == PID["C"],
          f"P16 点继续处理未评星 → scope=1, 当前=C (got {d._scope}, "
          f"{d._cur_id()})")
    # 回到有照片的页面: 动作行与浏览提示恢复
    check(d.act_row_w.isVisible()
          and "1~5 打星" in d.hint_lab.text()
          and d.pos_lab.text() == "第 1 / 1",
          f"P16 回到浏览: 动作行/提示行/位置恢复 (got act="
          f"{d.act_row_w.isVisible()}, hint={d.hint_lab.text()!r}, "
          f"pos={d.pos_lab.text()!r})")
    close_dlg(d)

    # ---------- P17: 各范围空队列占位与继续入口(P1-2) ----------
    print("[P17] 空队列占位: 无照片空态/已完成范围完成页+继续入口/"
          "无待定空态+继续入口; 不把「本轴为空」说成整批已完成")
    reset_states()
    d = open_dlg([])
    app.processEvents()
    check(d.stack.currentIndex() == 2 and not d.done_cont_btns
          and placeholder_text(d) == "没有可过片的照片",
          f"P17 全部空: 空态=没有可过片的照片, 无继续按钮 (got stack="
          f"{d.stack.currentIndex()}, text={placeholder_text(d)!r}, "
          f"btns={len(d.done_cont_btns)})")
    # 验收修正: 空范围占位页位置/进度留空、动作行隐藏、提示行换撤销/关闭
    check(d.pos_lab.text() == "" and d.progress_lab.text() == ""
          and not d.act_row_w.isVisible()
          and "Ctrl+Z 撤销上一步" in d.hint_lab.text(),
          f"P17 空范围页: 位置/进度空、动作行隐藏、提示行换 (got "
          f"pos={d.pos_lab.text()!r}, prog={d.progress_lab.text()!r}, "
          f"act={d.act_row_w.isVisible()}, hint={d.hint_lab.text()!r})")
    close_dlg(d)
    # 打开前已全部评星: 首次进入未评星为空 → 目标轴真正完成 → 完成页+继续入口
    reset_states()
    lib.conn.execute("UPDATE photos SET rating=3")
    lib.conn.commit()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(1)
    app.processEvents()
    cont = {getattr(b, "_cont_scope", None): b.text()
            for b in d.done_cont_btns}
    check(d.stack.currentIndex() == 2
          and placeholder_text(d) == "这个范围里的照片都已完成"
          and cont.get(2) == "继续处理未决定 (2)"
          and cont.get(3) == "继续处理待定 (1)",
          f"P17 全部评星后选未评星(首次进入空): 完成页+继续入口 (got "
          f"stack={d.stack.currentIndex()}, text={placeholder_text(d)!r}, "
          f"cont={cont})")
    close_dlg(d)
    # 打开前全部有决定: 首次进入未决定为空 → 完成页+继续入口(未评星)
    reset_states()
    lib.conn.execute("UPDATE photos SET pick='keep'")
    lib.conn.commit()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(2)
    app.processEvents()
    cont = {getattr(b, "_cont_scope", None): b.text()
            for b in d.done_cont_btns}
    check(d.stack.currentIndex() == 2
          and placeholder_text(d) == "这个范围里的照片都已完成"
          and cont.get(1) == "继续处理未评星 (2)" and 3 not in cont,
          f"P17 全部有决定后选未决定(首次进入空): 完成页+继续入口 (got "
          f"stack={d.stack.currentIndex()}, text={placeholder_text(d)!r}, "
          f"cont={cont})")
    close_dlg(d)
    # 无待定但仍有未决定: 首次进入待定为空 → 空态(非都已完成)+继续入口
    reset_states()
    lib.conn.execute("UPDATE photos SET pick='' WHERE id=?", (PID["D"],))
    lib.conn.commit()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(3)
    app.processEvents()
    cont = {getattr(b, "_cont_scope", None): b.text()
            for b in d.done_cont_btns}
    labels = [lb.text() for lb in d.done_empty.findChildren(QLabel)]
    check(d.stack.currentIndex() == 2 and d._scope_ids == []
          and d._cur_id() is None
          and placeholder_text(d) == "当前没有待处理的照片"
          and "这个范围里的照片都已完成" not in labels
          and cont.get(1) == "继续处理未评星 (2)"
          and cont.get(2) == "继续处理未决定 (3)",
          f"P17 无待定+有未决定选待定(首次进入空): 空态+继续入口, 不报都已完成 "
          f"(got stack={d.stack.currentIndex()}, text={placeholder_text(d)!r}, "
          f"cont={cont}, labels={labels})")
    close_dlg(d)

    # ---------- P17b: 待定范围按 U 清除不得误报「都已完成」(P0-3) ----------
    print("[P17b] 待定范围 D 按 U 清除(仍 pick='') → 重建后空态, "
          "不显示都已完成, 有「继续处理未决定 (3)」")
    reset_states()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(3)
    app.processEvents()
    check(d._scope == 3 and d._scope_ids == [PID["D"]]
          and d._cur_id() == PID["D"],
          f"P17b 前置: 待定队列=[D], 当前=D (got {d._scope_ids}, "
          f"{d._cur_id()})")
    QTest.keyClick(d, Qt.Key_U)
    app.processEvents()
    check(state_of("D") == (5, "") and d._cur_id() == PID["D"],
          f"P17b D 按 U: pick='' 且仍在当前张 (got {state_of('D')}, "
          f"{d._cur_id()})")
    # 切走再切回待定 → 重建队列(此时待定队列已空)
    d.scope_combo.setCurrentIndex(2)
    app.processEvents()
    d.scope_combo.setCurrentIndex(3)
    app.processEvents()
    cont = {getattr(b, "_cont_scope", None): b.text()
            for b in d.done_cont_btns}
    labels = [lb.text() for lb in d.done_empty.findChildren(QLabel)]
    check(d._scope == 3 and d._scope_ids == [] and d._cur_id() is None
          and d.stack.currentIndex() == 2,
          f"P17b 重建后: 待定队列空, 进入占位页 (got scope={d._scope}, "
          f"ids={d._scope_ids}, cur={d._cur_id()}, "
          f"stack={d.stack.currentIndex()})")
    check(placeholder_text(d) == "当前没有待处理的照片"
          and "这个范围里的照片都已完成" not in labels,
          f"P17b 不得误报都已完成 (got title={placeholder_text(d)!r}, "
          f"labels={labels})")
    check(cont.get(2) == "继续处理未决定 (3)"
          and "继续处理未决定 (3)" in cont.values(),
          f"P17b 空态出现「继续处理未决定 (3)」 (got {cont})")
    # 重新激活窗口仍留在空态, 不因队列空跑到完成页
    d._on_reactivate()
    app.processEvents()
    check(d.stack.currentIndex() == 2 and d._cur_id() is None
          and placeholder_text(d) == "当前没有待处理的照片",
          f"P17b 重新激活: 仍是空态 (got stack={d.stack.currentIndex()}, "
          f"text={placeholder_text(d)!r})")
    # 空态「继续处理未决定」入口可用: 切到未决定队列=[A,B,D], 当前=A
    b2 = next(b for b in d.done_cont_btns
              if getattr(b, "_cont_scope", None) == 2)
    b2.click()
    app.processEvents()
    check(d._scope == 2 and d._scope_ids == [PID["A"], PID["B"], PID["D"]]
          and d._cur_id() == PID["A"],
          f"P17b 点继续处理未决定 → scope=2, 队列=[A,B,D], 当前=A (got "
          f"{d._scope}, {d._scope_ids}, {d._cur_id()})")
    close_dlg(d)

    # ---------- P18: 开关文案与随范围的 tooltip ----------
    print("[P18] 复选框文案; 切到未评星后 tooltip 变化")
    reset_states()
    d = open_dlg()
    check(d.chk_auto.text() == "完成后自动前进"
          and d.chk_skip.text() == "跳过已完成",
          f"P18 两个复选框文案 (got {d.chk_auto.text()!r}, "
          f"{d.chk_skip.text()!r})")
    d.scope_combo.setCurrentIndex(1)
    app.processEvents()
    check("打了星级或采纳建议星后自动跳下一张" in d.chk_auto.toolTip(),
          f"P18 未评星范围 tooltip (got {d.chk_auto.toolTip()!r})")
    close_dlg(d)

    # ---------- P19: 数据层不变量(对话框写入 == 直接调数据层接口) ----------
    print("[P19] 对话框按键序列 与 直接调 rating_sync/lib.set_pick 的参照库逐行相同; schema 不变")
    reset_states()
    mu = MarkUndo.get(lib)
    mu.clear()
    d = open_dlg()
    QTest.keyClick(d, Qt.Key_4)          # A ★4
    app.processEvents()
    QTest.keyClick(d, Qt.Key_K)          # A 保留 → 前进到 B
    app.processEvents()
    QTest.keyClick(d, Qt.Key_Right)      # 手动 → C
    app.processEvents()
    QTest.keyClick(d, Qt.Key_Right)      # 手动 → D
    app.processEvents()
    QTest.keyClick(d, Qt.Key_2)          # D ★2
    app.processEvents()
    QTest.keyClick(d, Qt.Key_K)          # D 保留 → 小结
    app.processEvents()
    close_dlg(d)
    # 参照库: 同一序列按数据层接口直接执行
    rating_sync.set_rating(ref, [RP["A"]], 4)
    ref.set_pick([RP["A"]], "keep")
    rating_sync.set_rating(ref, [RP["D"]], 2)
    ref.set_pick([RP["D"]], "keep")
    rows_dlg = lib.conn.execute(
        "SELECT id, rating, pick FROM photos ORDER BY id").fetchall()
    rows_ref = ref.conn.execute(
        "SELECT id, rating, pick FROM photos ORDER BY id").fetchall()
    check([(r["id"], r["rating"], r["pick"] or "") for r in rows_dlg]
          == [(r["id"], r["rating"], r["pick"] or "") for r in rows_ref],
          f"P19 两库逐行相同 (dlg={[(r['id'], r['rating'], r['pick']) for r in rows_dlg]} "
          f"ref={[(r['id'], r['rating'], r['pick']) for r in rows_ref]})")
    check(lib.conn.execute("PRAGMA schema_version").fetchone()[0]
          == schema_version0,
          "P19 schema_version 未变")
    check([r[0] for r in lib.conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        == tables0, "P19 表清单未变")

    # ---------- P20: 撤销栈步数与栈类型 ----------
    print("[P20] 栈步数=写入步数-撤销次数; 无 rating/pick 之外的新栈类型")
    reset_states()
    mu = MarkUndo.get(lib)
    mu.clear()
    d = open_dlg()
    QTest.keyClick(d, Qt.Key_4)          # 写入1: rating
    app.processEvents()
    QTest.keyClick(d, Qt.Key_K)          # 写入2: pick → B
    app.processEvents()
    QTest.keyClick(d, Qt.Key_K)          # 写入3: pick(B) → C
    app.processEvents()
    QTest.keyClick(d, Qt.Key_Z, Qt.KeyboardModifier.ControlModifier)  # 撤销1
    app.processEvents()
    close_dlg(d)
    kinds = {s.get("kind") for s in mu._steps}
    check(len(mu._steps) == 2 and kinds <= {"rating", "pick"},
          f"P20 栈步数=3-1=2, 类型⊆{{rating,pick}} (got {len(mu._steps)}, "
          f"{kinds})")

    # ---------- P21: 自动预选联动 ----------
    print("[P21] 未决定范围应用桩化预选 → 队列只剩 pick==''; Ctrl+Z 恢复")
    import app.ui.auto_cull_dialog as acd_mod

    class _AutoCullStub:
        instances = []

        def __init__(self, lib_, win_, ids_, parent=None):
            self.lib = lib_
            self._ids = list(ids_)
            self.plan = {}
            _AutoCullStub.instances.append(self)

        def exec(self):
            mu_ = MarkUndo.get(self.lib)
            mu_.push_pick([PID["A"]], "keep")
            self.lib.set_pick([PID["A"]], "keep")
            self.plan = {"applied": {"keep": 1, "reject": 0, "pending": 0}}
            return QDialog.DialogCode.Accepted

    orig_acd = acd_mod.AutoCullDialog
    acd_mod.AutoCullDialog = _AutoCullStub
    try:
        reset_states()
        d = open_dlg()
        d.scope_combo.setCurrentIndex(2)
        app.processEvents()
        check(d._scope_ids == [PID["A"], PID["B"]],
              "P21 前置: 未决定队列=[A,B]")
        d._auto_preselect()
        app.processEvents()
        check(d._scope_ids == [PID["B"]],
              f"P21 应用后队列只剩仍为 pick=='' 的照片 (got {d._scope_ids})")
        QTest.keyClick(d, Qt.Key_Z, Qt.KeyboardModifier.ControlModifier)
        app.processEvents()
        check(d._scope_ids == [PID["A"], PID["B"]]
              and state_of("A") == (0, ""),
              f"P21 Ctrl+Z 整批还原, 队列恢复 (got {d._scope_ids}, "
              f"{state_of('A')})")
        close_dlg(d)
    finally:
        acd_mod.AutoCullDialog = orig_acd

    # ---------- P22: 计数行口径与禁用旧词 ----------
    print("[P22] 计数行以 本次： 开头; 全流程界面文本不出现 未处理/已处理/跳过已处理")
    reset_states()
    d = open_dlg()
    seen: list[str] = []

    def collect(x):
        collect_texts(seen, x)

    collect(d)
    for s in range(4):
        d.scope_combo.setCurrentIndex(s)
        app.processEvents()
        collect(d)
        seen.append(d._empty_text() if len(d._scope_ids) == 0
                    else placeholder_text(d))
    # 小结页与占位页
    QTest.keyClick(d, Qt.Key_4)
    app.processEvents()
    QTest.keyClick(d, Qt.Key_K)
    app.processEvents()
    collect(d)
    collect(d.sum_title_lab)
    collect(d.sum_lab)
    for b in d.sum_cont_btns:
        seen.append(b.text())
    QTest.keyClick(d, Qt.Key_Z, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    close_dlg(d)
    reset_states(S1)
    d = open_dlg()
    collect(d)
    seen.append(placeholder_text(d))
    for b in d.done_cont_btns:
        seen.append(b.text())
    close_dlg(d)
    reset_states()
    d = open_dlg()
    check(d.counter_lab.text().startswith("本次："),
          f"P22 计数行以 本次： 开头 (got {d.counter_lab.text()!r})")
    close_dlg(d)
    bad = sorted({w for t in seen for w in ("未处理", "已处理", "跳过已处理")
                  if w in t})
    check(not bad, f"P22 全流程文本无 未处理/已处理/跳过已处理 (got {bad})")

    # ---------- P23: 外部修改后仍以库为准(7.11 场景 11) ----------
    print("[P23] ①全部范围清除C后停到C ②未评星外部打星A仍在队列 "
          "③未决定外部清E并入队列 ④ActivationChange 触发 _on_reactivate")
    # ①
    reset_states()
    d = open_dlg()
    QTest.keyClick(d, Qt.Key_Right)          # 手动 → B
    app.processEvents()
    check(d._cur_id() == PID["B"], "P23① 前置: 当前=B")
    lib.set_pick([PID["C"]], "")             # 不经对话框, 直接清掉 C 的保留
    lib.conn.commit()
    d._on_reactivate()
    app.processEvents()
    check("保留决定 2/5" in d.progress_lab.text(),
          f"P23① 进度回退 保留决定 2/5 (got {d.progress_lab.text()!r})")
    from app.ui import last_usable as _lu
    _orig = _lu.confirm_last_usable
    _lu.confirm_last_usable = lambda *a, **k: (True, set())
    try:
        QTest.keyClick(d, Qt.Key_X)          # B 拒绝 → 前进时应停到 C
        app.processEvents()
    finally:
        _lu.confirm_last_usable = _orig
    check(d._cur_id() == PID["C"],
          f"P23① B 按 X → 停在 C(没有被跳过) (got {d._cur_id()})")
    close_dlg(d)
    # ②
    reset_states()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(1)
    app.processEvents()
    rating_sync.set_rating(lib, [PID["A"]], 3)
    lib.conn.commit()
    d._on_reactivate()
    app.processEvents()
    check(PID["A"] in d._scope_ids,
          f"P23② A 仍在队列(成员不因做完而移出) (got {d._scope_ids})")
    check(d.star_btns[2].isChecked(),
          "P23② 星级按钮显示 3 星(与库一致)")
    check(d.progress_lab.text() == "已评星 1/2",
          f"P23② 进度 已评星 1/2 (got {d.progress_lab.text()!r})")
    close_dlg(d)
    # ③
    reset_states()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(2)
    app.processEvents()
    lib.set_pick([PID["E"]], "")             # 清掉不在队列里的 E 的拒绝
    lib.conn.commit()
    d._on_reactivate()
    app.processEvents()
    check(d._scope_ids == [PID["A"], PID["B"], PID["E"]]
          and d._cur_id() == PID["A"]
          and d.pos_lab.text() == "第 1 / 3",
          f"P23③ 队列重建=[A,B,E], 仍停在 A, 第 1 / 3 (got "
          f"{d._scope_ids}, {d._cur_id()}, {d.pos_lab.text()!r})")
    close_dlg(d)
    # ④
    reset_states()
    d = open_dlg()
    calls = []
    d._on_reactivate = lambda: calls.append(1)
    d.changeEvent(QEvent(QEvent.Type.ActivationChange))
    app.processEvents()
    check(bool(calls), "P23④ ActivationChange → 调用 _on_reactivate")
    close_dlg(d)

    # ---------- P23b: 批次 2 验收修正的回归断言(重新激活/占位页/范围切换) ----------
    print("[P23b] ①全部范围重新激活→当前张按钮随库 ②未决定重新激活→缩放保持、"
          "set_image 不调 ③占位页按 → 不关窗 ④小结页换范围生效 ⑤场景 10 第 2 步"
          "两个按钮 ⑥当前张被别处删除→大图为空")
    # ① 全部范围: 停在只有星级的 B, 别处给 B 打保留, 回到对话框按钮选中且与库一致
    reset_states()
    d = open_dlg()
    check(d._cur_id() == PID["A"], "P23b① 前置: 当前=A")
    QTest.keyClick(d, Qt.Key_Right)          # 手动 → B(未评星未标记, 漏片典型)
    app.processEvents()
    check(d._cur_id() == PID["B"], "P23b① 前置: 当前=B")
    lib.set_pick([PID["B"]], "keep")         # 不经对话框改库(时间线同路径)
    lib.conn.commit()
    d._on_reactivate()
    app.processEvents()
    check(d.pick_btns["keep"].isChecked() and state_of("B") == (3, "keep")
          and "保留决定 4/5" in d.progress_lab.text()
          and d.pos_lab.text() == "第 2 / 5",
          f"P23b① 重新激活: B 的保留按钮选中、进度 4/5、位置不变 (got keep_btn="
          f"{d.pick_btns['keep'].isChecked()}, prog={d.progress_lab.text()!r}, "
          f"pos={d.pos_lab.text()!r})")
    close_dlg(d)
    # ② 未决定范围: 放大后切走再切回, 缩放保持、set_image 不被调
    reset_states()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(2)
    app.processEvents()
    check(d._cur_id() == PID["A"], "P23b② 前置: 未决定停 A")
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtCore import QPointF, QPoint
    d.view.wheelEvent(QWheelEvent(
        QPointF(20, 20), QPointF(20, 20), QPoint(0, 0), QPoint(0, 120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False))
    app.processEvents()
    z1, uz1 = d.view._zoom, d.view._user_zoomed
    check(uz1 and z1 > 1.0, f"P23b② 前置: 滚轮放大生效 (zoom={z1:.2f})")
    set_image_calls = []
    orig_set_image = d.view.set_image
    d.view.set_image = lambda *a, **k: (
        set_image_calls.append(a), orig_set_image(*a, **k))[1]
    try:
        d._on_reactivate()
        app.processEvents()
    finally:
        d.view.set_image = orig_set_image
    check(d.view._zoom == z1 and d.view._user_zoomed == uz1
          and d._cur_id() == PID["A"] and not set_image_calls,
          f"P23b② 未决定范围重新激活: 缩放/当前张不变、set_image 未调 "
          f"(got zoom={d.view._zoom:.2f}/{z1:.2f}, cur={d._cur_id()}, "
          f"set_image×{len(set_image_calls)})")
    close_dlg(d)
    # ③ 占位页(全部完成)按 → / 空格 / 回车: 窗口不关、不出小结
    reset_states(S1)
    d = open_dlg()
    check(d.stack.currentIndex() == 2, "P23b③ 前置: 全部完成占位页")
    for key in (Qt.Key_Right, Qt.Key_Space, Qt.Key_Return):
        QTest.keyClick(d, key)
        app.processEvents()
    check(d.isVisible() and d.stack.currentIndex() == 2
          and not d._ended and d._cur_id() is None,
          f"P23b③ 占位页按 →/空格/回车: 窗口不关 (got visible={d.isVisible()}, "
          f"stack={d.stack.currentIndex()}, ended={d._ended})")
    close_dlg(d)
    # ④ 小结页上换范围: 回到浏览态接着看(计数延续); 重选同一范围 → 占位页
    reset_states()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(2)
    app.processEvents()
    QTest.keyClick(d, Qt.Key_K)              # A 保留 → B
    app.processEvents()
    QTest.keyClick(d, Qt.Key_P)              # B 待定 → 小结
    app.processEvents()
    check(d._ended, "P23b④ 前置: 小结页")
    d.scope_combo.setCurrentIndex(3)         # 换到「待定」
    app.processEvents()
    check(not d._ended and d._scope == 3 and d._scope_ids == [PID["B"], PID["D"]]
          and d._cur_id() == PID["B"] and d.stack.currentIndex() == 0
          and d.act_row_w.isVisible()
          and "保留 1 · 待定 1" in d.counter_lab.text(),
          f"P23b④ 小结页换范围=接着看: 浏览态 B/D、计数延续 (got scope="
          f"{d._scope}, ids={d._scope_ids}, ended={d._ended}, "
          f"counter={d.counter_lab.text()!r})")
    QTest.keyClick(d, Qt.Key_K)              # B 保留 → D
    app.processEvents()
    QTest.keyClick(d, Qt.Key_K)              # D 保留 → 小结
    app.processEvents()
    check(d._ended, "P23b④ 前置2: 待定看完出小结")
    d.scope_combo.activated.emit(d.scope_combo.currentIndex())   # 重选同一范围
    app.processEvents()
    check(not d._ended and d.stack.currentIndex() == 2
          and d._cur_id() is None
          and len(d.done_cont_btns) > 0,
          f"P23b④ 小结页重选同一范围 → 该范围完成页 (got ended={d._ended}, "
          f"stack={d.stack.currentIndex()}, buttons={len(d.done_cont_btns)})")
    close_dlg(d)
    # ⑤ 场景 10 第 2 步: 做完的范围切回来, 完成页上仍有「继续处理 X (N)」
    reset_states()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(2)
    app.processEvents()
    QTest.keyClick(d, Qt.Key_K)              # A 保留 → B
    app.processEvents()
    QTest.keyClick(d, Qt.Key_X)              # B 拒绝 → 小结
    app.processEvents()
    check(d._ended, "P23b⑤ 前置: 未决定看完出小结")
    cont1 = next((b for b in d.sum_cont_btns
                  if getattr(b, "_cont_scope", None) == 1), None)
    check(cont1 is not None and cont1.text() == "继续处理未评星 (2)",
          f"P23b⑤ 前置: 小结页有 继续处理未评星 (2) (got "
          f"{None if cont1 is None else cont1.text()})")
    if cont1 is not None:
        cont1.click()
        app.processEvents()
    # 场景 10 第 3 步: 切到未评星, 队列=A、C(只有保留决定的 A 仍属未评星),
    # 停在 A
    check(d._scope == 1 and d._cur_id() == PID["A"]
          and d._scope_ids == [PID["A"], PID["C"]],
          f"P23b⑤ 点继续处理未评星 → scope=1, 队列=[A,C], 停在 A "
          f"(got {d._scope}, {d._cur_id()}, {d._scope_ids})")
    d.scope_combo.setCurrentIndex(2)         # 下拉切回「未决定」
    app.processEvents()
    cont = {getattr(b, "_cont_scope", None): b.text()
            for b in d.done_cont_btns}
    check(d.stack.currentIndex() == 2 and d._cur_id() is None
          and cont.get(1) == "继续处理未评星 (2)"
          and cont.get(3) == "继续处理待定 (1)" and 2 not in cont,
          f"P23b⑤ 切回未决定 → 完成页带两个继续处理按钮 (got stack="
          f"{d.stack.currentIndex()}, cont={cont})")
    close_dlg(d)

    # ---------- P24: 小结页上撤销的是别处的操作 ----------
    print("[P24] 小结页撤销时间线的批量标记: 状态行含（2 张）, D/E 还原, 本次计数不变")
    reset_states()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(2)
    app.processEvents()
    QTest.keyClick(d, Qt.Key_K)              # A 保留 → B
    app.processEvents()
    QTest.keyClick(d, Qt.Key_K)              # B 保留 → 小结
    app.processEvents()
    check(d._ended
          and d.counter_lab.text() == "本次：打星 0 · 保留 2 · 待定 0 · 拒绝 0",
          f"P24 前置: 小结页, 本次计数 (got {d.counter_lab.text()!r})")
    # 不经对话框: 模拟时间线批量标记(D pending→reject, E reject→reject)
    MarkUndo.get(lib).push_pick([PID["D"], PID["E"]], "reject")
    lib.set_pick([PID["D"], PID["E"]], "reject")
    lib.conn.commit()
    QTest.keyClick(d, Qt.Key_Z, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    check(d.status_lab.text().startswith("已撤销：")
          and "（2 张）" in d.status_lab.text(),
          f"P24 状态行=已撤销：…（2 张） (got {d.status_lab.text()!r})")
    check(state_of("D") == (5, "pending") and state_of("E") == (4, "reject"),
          f"P24 D/E 的 pick 还原为写入前的值 (got {state_of('D')}, "
          f"{state_of('E')})")
    check(d.counter_lab.text() == "本次：打星 0 · 保留 2 · 待定 0 · 拒绝 0",
          f"P24 本次计数不变 (got {d.counter_lab.text()!r})")
    QTest.keyClick(d, Qt.Key_Z, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    check(not d._ended and d._cur_id() == PID["B"]
          and d.status_lab.text() == "已撤销：保留（1 张）",
          f"P24 再 Ctrl+Z → 撤销 B 的保留, 当前=B (got {d._cur_id()}, "
          f"{d.status_lab.text()!r})")
    close_dlg(d)

    # ---------- P24b: 计数行布局(批次2验收修正二) ----------
    print("[P24b] 计数行: 宽窗口与按钮同行单行右对齐; 窄窗口挪到独立一行"
          "右对齐单行; 按钮不被挤瘪 (中/英 × 1920/1280/860, en 加 1024)")

    def counter_checks(tag, dlg, own_row):
        fm = dlg.counter_lab.fontMetrics()
        adv = fm.horizontalAdvance(dlg.counter_lab.text())
        check(dlg.counter_lab.height() <= fm.height() + 2
              and dlg.counter_lab.width() >= adv,
              f"{tag}: 计数单行不折 (h={dlg.counter_lab.height()} "
              f"fm_h={fm.height()} w={dlg.counter_lab.width()} adv={adv})")
        squeezed = [f"{b.text()}:{b.width()}<{b.minimumSizeHint().width()}"
                    for b in list(dlg.star_btns) + [dlg.star_clear]
                    + list(dlg.pick_btns.values())
                    if b.isVisibleTo(dlg)
                    and b.width() < b.minimumSizeHint().width()]
        check(not squeezed, f"{tag}: 按钮无挤瘪 (got {squeezed or '无'})")
        if own_row is True:
            star_bottom = dlg.star_bar.mapTo(
                dlg.act_row_w, QPoint(0, dlg.star_bar.height())).y()
            check(dlg.counter_lab.y() >= star_bottom
                  and dlg.counter_lab.x() + dlg.counter_lab.width()
                  <= dlg.act_row_w.width() + 2,
                  f"{tag}: 计数在独立一行且右对齐 (got y={dlg.counter_lab.y()}, "
                  f"star_bottom={star_bottom}, "
                  f"right={dlg.counter_lab.x() + dlg.counter_lab.width()}, "
                  f"row_w={dlg.act_row_w.width()})")
        elif own_row is False:
            star_bottom = dlg.star_bar.mapTo(
                dlg.act_row_w, QPoint(0, dlg.star_bar.height())).y()
            check(dlg.counter_lab.y() < star_bottom,
                  f"{tag}: 计数与按钮同行 (got y={dlg.counter_lab.y()}, "
                  f"star_bottom={star_bottom})")

    def try_sizes(dlg, tag, sizes):
        for width, height, own in sizes:
            dlg.setWindowState(Qt.WindowState.WindowNoState)
            dlg.resize(width, height)
            for _ in range(8):
                app.processEvents()
                time.sleep(0.02)
            counter_checks(f"{tag} {width}x{height}", dlg, own)

    reset_states()
    i18n.set_lang("zh")
    d = open_dlg()
    try_sizes(d, "P24b zh", [(1920, 940, False), (1280, 820, False),
                             (1366, 768, False), (860, 540, True)])
    close_dlg(d)
    i18n.set_lang("en")
    d = open_dlg()
    try_sizes(d, "P24b en", [(1920, 940, False), (1280, 820, False),
                             (1024, 600, None), (860, 540, True)])
    close_dlg(d)
    i18n.set_lang("zh")

    # ---------- P24c: 占位页陈旧(批次2验收修正二 B) ----------
    print("[P24c] 占位页: 别处改回未完成 → 切回离开占位页落到第一张未完成; "
          "仍全部完成 → 留在占位页但继续处理按钮张数刷新")
    # 全部范围: 占位页 → 别处清掉 C 的保留 → 切回落到 C
    reset_states(S1)
    d = open_dlg()
    check(d._cur_id() is None and d.stack.currentIndex() == 2,
          "P24c 前置1: 全部完成占位页")
    lib.set_pick([PID["C"]], "")
    lib.conn.commit()
    d._on_reactivate()
    app.processEvents()
    check(d._cur_id() == PID["C"] and d.stack.currentIndex() == 0
          and not d._ended and d.act_row_w.isVisible()
          and "保留决定 4/5" in d.progress_lab.text()
          and d.pick_btns["keep"].isChecked() is False,
          f"P24c 全部范围: 切回离开占位页落到 C (got cur={d._cur_id()}, "
          f"stack={d.stack.currentIndex()}, ended={d._ended}, "
          f"prog={d.progress_lab.text()!r})")
    QTest.keyClick(d, Qt.Key_Right)          # 按 → 正常前进(不再卡死)
    app.processEvents()
    check(d._cur_id() == PID["D"], "P24c 全部范围: 按 → 到 D")
    close_dlg(d)
    # 全部范围仍全部完成: 留在占位页, 按钮张数按最新数据刷新
    reset_states(S1)
    d = open_dlg()
    check(d.stack.currentIndex() == 2, "P24c 前置2: 占位页")
    rating_sync.set_rating(lib, [PID["C"]], 3)   # C 评星: 未评星剩余 1→0
    lib.conn.commit()
    d._on_reactivate()
    app.processEvents()
    cont = {getattr(b, "_cont_scope", None): b.text()
            for b in d.done_cont_btns}
    check(d._cur_id() is None and d.stack.currentIndex() == 2
          and 1 not in cont and cont.get(3) == "继续处理待定 (1)",
          f"P24c 仍全部完成: 留在占位页, 按钮张数刷新 (got cur={d._cur_id()}, "
          f"stack={d.stack.currentIndex()}, cont={cont})")
    close_dlg(d)
    # 非全部范围: 未决定做完 → 占位页 → 别处清 A → 切回离开占位页
    reset_states()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(2)
    app.processEvents()
    QTest.keyClick(d, Qt.Key_K)
    app.processEvents()
    QTest.keyClick(d, Qt.Key_X)
    app.processEvents()
    d.scope_combo.activated.emit(d.scope_combo.currentIndex())
    app.processEvents()
    check(d.stack.currentIndex() == 2 and d._cur_id() is None,
          "P24c 前置3: 未决定完成页")
    lib.set_pick([PID["A"]], "")
    lib.conn.commit()
    d._on_reactivate()
    app.processEvents()
    check(d._cur_id() == PID["A"] and d.stack.currentIndex() == 0,
          f"P24c 未决定范围: 切回离开占位页落到 A (got cur={d._cur_id()}, "
          f"stack={d.stack.currentIndex()})")
    close_dlg(d)

    # ---------- P25: P1-10 状态持久化（范围/开关/位置按指纹恢复 + 从头开始） ----------
    print("[P25] P1-10 过片状态持久化: 同批重开恢复范围/开关/位置; "
          "从头开始重置; 换批不误用指纹")
    from app.core import prefs as _prefs
    reset_states()
    d = open_dlg()
    # 设「未决定」范围(队列=[A,B]) + 关「跳过已完成」+ 关「自动前进」;
    # 手动 → 到第 2 张 B
    d.scope_combo.setCurrentIndex(2)
    app.processEvents()
    d.chk_skip.setChecked(False)
    d.chk_auto.setChecked(False)
    app.processEvents()
    QTest.keyClick(d, Qt.Key_Right)
    app.processEvents()
    check(d._scope == 2 and d._cur_id() == PID["B"]
          and d.pos_lab.text() == "第 2 / 2",
          f"P25 前置: 未决定范围第 2/2 张=B, 两开关关 (got scope={d._scope}, "
          f"cur={d._cur_id()}, pos={d.pos_lab.text()!r})")
    close_dlg(d)
    _m = _prefs.recall(lib, "cull_dialog")
    _fp_full = _m.get("fp")
    check(bool(_fp_full) and _m.get("scope") == 2
          and _m.get("skip") is False and _m.get("auto") is False
          and _m.get("cur_id") == PID["B"]
          and int(_m.get("w", 0)) >= 640 and int(_m.get("h", 0)) >= 440,
          f"P25 关闭时已存指纹/范围/开关/位置/尺寸 (got {_m})")
    # 同一批照片重开（默认继续上次）：范围/两开关/当前张都恢复
    d = open_dlg()
    check(d._scope == 2 and d.scope_combo.currentData() == 2
          and d._skip_done is False and not d.chk_skip.isChecked()
          and d._auto_adv is False and not d.chk_auto.isChecked(),
          f"P25 同批重开: 范围=未决定, 跳过已完成=关, 自动前进=关 (got "
          f"scope={d._scope}, skip={d.chk_skip.isChecked()}, "
          f"auto={d.chk_auto.isChecked()})")
    check(d._cur_id() == PID["B"] and d.pos_lab.text() == "第 2 / 2",
          f"P25 同批重开: 位置恢复到 B(第 2 / 2) (got cur={d._cur_id()}, "
          f"pos={d.pos_lab.text()!r})")
    check(getattr(d, "restart_btn", None) is not None
          and d.restart_btn.isVisible(),
          "P25 同批重开: 提供「从头开始」入口")
    # 点「从头开始」→ 范围/开关回默认、回到第 1 张、计数清空
    QTest.keyClick(d, Qt.Key_4)       # 先制造一条本次会话计数
    app.processEvents()
    check(d.counter_lab.text().startswith("本次：打星 1"),
          f"P25 从头开始前有会话计数 (got {d.counter_lab.text()!r})")
    d.restart_btn.click()
    app.processEvents()
    check(d._scope == 0 and d.scope_combo.currentData() == 0
          and d._skip_done is True and d.chk_skip.isChecked()
          and d._auto_adv is True and d.chk_auto.isChecked()
          and d._cur_id() == IDS[0] and d.pos_lab.text() == "第 1 / 5",
          f"P25 从头开始: 全部/两开关开/第 1 张 (got scope={d._scope}, "
          f"skip={d.chk_skip.isChecked()}, auto={d.chk_auto.isChecked()}, "
          f"cur={d._cur_id()}, pos={d.pos_lab.text()!r})")
    check(d.counter_lab.text().startswith("本次：打星 0")
          and not d.restart_btn.isVisible(),
          f"P25 从头开始: 计数清零且入口隐藏 (got {d.counter_lab.text()!r})")
    close_dlg(d)

    # 换一批（不同 id 集）重开：指纹不匹配 → 不恢复上次范围/开关，按默认
    reset_states()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(2)
    app.processEvents()
    d.chk_skip.setChecked(False)
    app.processEvents()
    QTest.keyClick(d, Qt.Key_Right)
    app.processEvents()
    close_dlg(d)
    _sub_ids = [PID["A"], PID["B"], PID["C"]]
    d = open_dlg(_sub_ids)
    check(d._scope == 0 and d.chk_skip.isChecked()
          and d.chk_auto.isChecked() and d._cur_id() == PID["A"]
          and not d.restart_btn.isVisible(),
          f"P25 换批不恢复旧指纹: 默认全部/两开关开/首张 (got "
          f"scope={d._scope}, skip={d.chk_skip.isChecked()}, "
          f"auto={d.chk_auto.isChecked()}, cur={d._cur_id()}, "
          f"restart_btn={d.restart_btn.isVisible()})")
    close_dlg(d)
    # 记录指纹确实按 id 集（同批换顺序也匹配）
    reset_states()
    d = open_dlg()
    d.scope_combo.setCurrentIndex(2)
    app.processEvents()
    d.chk_skip.setChecked(False)
    app.processEvents()
    QTest.keyClick(d, Qt.Key_Right)
    app.processEvents()
    close_dlg(d)
    d = open_dlg(list(reversed(IDS)))
    check(d._scope == 2 and not d.chk_skip.isChecked()
          and d._cur_id() == PID["B"],
          f"P25 指纹按 id 集: 同批反序重开仍恢复范围/开关/当前张 B (got "
          f"scope={d._scope}, skip={d.chk_skip.isChecked()}, "
          f"cur={d._cur_id()})")
    close_dlg(d)

    # ---------- P23b⑥: 当前张在别处被删除(放最后: 会真删夹具照片) ----------
    print("[P23b⑥] 当前张在别处被删: 大图清空, 只剩「照片已不在库中」占位")
    reset_states()
    d = open_dlg()
    check(d._cur_id() == PID["A"] and not d.view._item.pixmap().isNull(),
          "P23b⑥ 前置: 当前=A 且大图已加载")
    lib.conn.execute("DELETE FROM records WHERE photo_id=?", (PID["A"],))
    lib.conn.execute("DELETE FROM photos WHERE id=?", (PID["A"],))
    lib.conn.commit()
    d._on_reactivate()
    app.processEvents()
    check(placeholder_text(d) == "照片已不在库中"
          and d.view._item.pixmap().isNull(),
          f"P23b⑥ 当前张被删: 大图清空+占位药丸 (got ph={placeholder_text(d)!r}, "
          f"pixmap_null={d.view._item.pixmap().isNull()})")
    close_dlg(d)

    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.conn.close()
    ref.conn.close()


def collect_texts(out: list, obj):
    """把一个控件(及其子 QLabel/按钮/tooltip)的可读文本收进 out。"""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel, QPushButton, QCheckBox
    texts = []
    try:
        texts.append(obj.toolTip())
    except AttributeError:
        pass
    for w in ([obj] + list(obj.findChildren(QLabel))
              + list(obj.findChildren(QPushButton))
              + list(obj.findChildren(QCheckBox))):
        try:
            txt = w.text() if hasattr(w, "text") else ""
            if txt:
                texts.append(txt)
            if w.toolTip():
                texts.append(w.toolTip())
        except RuntimeError:
            continue
    try:
        cmb = obj.scope_combo
        texts += [cmb.itemText(i) for i in range(cmb.count())]
        texts += [cmb.itemData(i, Qt.ItemDataRole.ToolTipRole) or ""
                  for i in range(cmb.count())]
    except Exception:
        pass
    out.extend(x for x in texts if x)


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts,
                              True)
    app = QApplication(sys.argv)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")
    if LIB_DIR.exists() or REF_DIR.exists():
        shutil.rmtree(LIB_DIR, ignore_errors=True)
        shutil.rmtree(REF_DIR, ignore_errors=True)
    try:
        run(app)
    finally:
        settle_before_exit()
        shutil.rmtree(LIB_DIR, ignore_errors=True)
        shutil.rmtree(REF_DIR, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
