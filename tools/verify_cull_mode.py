# -*- coding: utf-8 -*-
"""过片模式验证(TL3, 2026-12-13): CullDialog 的
· 自动前进(打星/标记后按开关跳下一张)与走过末尾=结束;
· 跳过已处理(自动前进跳过已有星级或已有标记的照片);
· 三种范围(全部/未处理/待定, 切换后回到第一张);
· 计数行(本次会话内的改动: 已处理 m · 保留 a · 待定 b · 拒绝 c);
· Ctrl+Z 撤销(库还原+计数回退+状态行「已撤销」);
· 小结: 「本次：…」统计, 「生成分享卡」收到 本次保留∪★4+ 的照片集合,
  「加入作品集…」收到 本次保留, 「导出…」走独立路径(向导不支持选片
  预设, 只打开); 有 handler 调 handler 且对话框不关闭; 没有对应
  handler 时「加入作品集…」隐藏、分享卡/导出用替身记下打开参数;
· 无改动时 Esc 直接关闭(不出小结); 窗口大小 prefs 记忆(cull_dialog)。

自包含: 临时库与合成照片放 data/_cull_mode/, 结束整个删除。
真实窗口平台跑(过程中会短暂弹窗)。不跑模型。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_cull_mode.py
"""
from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_cull_mode"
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


class ShareStub:
    """BatchShareDialog替身: 记下构造参数与打开, 不弹模态。"""
    instances = []

    def __init__(self, lib, win, photo_ids=None, preset=None):
        self.photo_ids = list(photo_ids or [])
        self.execed = False
        ShareStub.instances.append(self)

    def exec(self):
        self.execed = True


class ExportStub:
    """ExportDialog替身: 记下被打开, 不弹模态。"""
    instances = []

    def __init__(self, lib, win, preset_collection=None):
        ExportStub.instances.append(self)

    def exec(self):
        self.execed = True


def run(app):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel, QWidget

    import app.media as media
    import app.ui.batch_share_dialog as bsd_mod
    import app.ui.export_dialog as exd_mod
    from app.core import prefs
    from app.db import Library
    from app.ui.cull_dialog import CullDialog

    # 弹窗替身(过片小结的「导出…」独立路径只打开向导, 测试里不真弹)
    bsd_mod.BatchShareDialog = ShareStub
    exd_mod.ExportDialog = ExportStub

    lib = Library(LIB_DIR)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    kcode = lib.conn.execute(
        "SELECT code FROM species LIMIT 1").fetchone()["code"]
    added = [0]

    def add() -> int:
        i = added[0]
        added[0] += 1
        p = LIB_DIR / f"p{i}.jpg"
        make_img(p, i)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.add_records(pid, [{"species_code": kcode, "confidence": 0.9}])
        return pid

    def rating_of(pid):
        return lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                                (pid,)).fetchone()[0]

    def pick_of(pid):
        r = lib.conn.execute("SELECT pick FROM photos WHERE id=?",
                             (pid,)).fetchone()
        return r["pick"] or ""

    win = QWidget()
    win.show()
    app.processEvents()

    # ---------- [1] 基本布局与自动前进/不清备注/跳过已处理 ----------
    print("[1] 自动前进/标记/跳过已处理/手动导航")
    ids1 = [add() for _ in range(5)]
    got_share, got_collect, got_export = [], [], []
    dlg = CullDialog(lib, win, ids1, handlers={
        "share": lambda ids: got_share.append(list(ids)),
        "collection": lambda ids: got_collect.append(list(ids)),
        "export": lambda ids: got_export.append(list(ids))})
    dlg.show()
    app.processEvents()
    check(dlg.pos_lab.text() == "第 1 / 5", f"顶部「第 i / n」 (got {dlg.pos_lab.text()!r})")
    check(bool(dlg.sp_lab.text()), f"顶部有鸟种名 ({dlg.sp_lab.text()!r})")
    check("90%" in dlg.conf_lab.text(),
          f"顶部有识别把握 ({dlg.conf_lab.text()!r})")
    check(dlg.chk_auto.isChecked() and dlg.chk_skip.isChecked(),
          "开关默认都开")
    check(dlg.scope_combo.currentData() == 0, "范围默认全部")
    # 打 4 星 → 自动前进
    QTest.keyClick(dlg, Qt.Key_4)
    app.processEvents()
    check(rating_of(ids1[0]) == 4, "按 1~5 打星写库(经 rating_sync)")
    check(dlg.pos_lab.text() == "第 2 / 5",
          f"打星后自动前进 (got {dlg.pos_lab.text()!r})")
    # 关掉自动前进: 打标记留在原地
    dlg.chk_auto.setChecked(False)
    app.processEvents()
    QTest.keyClick(dlg, Qt.Key_K)
    app.processEvents()
    check(pick_of(ids1[1]) == "keep", "K 保留写库")
    check(dlg.pos_lab.text() == "第 2 / 5",
          "关掉「自动前进」后不跳")
    check(dlg.counter_lab.text().startswith("已处理 2"),
          f"计数行跟随会话改动 (got {dlg.counter_lab.text()!r})")
    # 重新打开自动前进; 预先把 ids1[2] 打 5 星(库内旧值), U 清标记 →
    # 自动前进应跳过这张已处理的
    dlg.chk_auto.setChecked(True)
    app.processEvents()
    lib.set_rating([ids1[2]], 5)
    QTest.keyClick(dlg, Qt.Key_U)
    app.processEvents()
    check(pick_of(ids1[1]) == "", "U 清除标记写库")
    check(dlg.pos_lab.text() == "第 4 / 5",
          f"自动前进跳过已有星级或已有标记的照片 (got {dlg.pos_lab.text()!r})")
    # ←/→/空格: 前进后退不改库
    QTest.keyClick(dlg, Qt.Key_Left)
    app.processEvents()
    check(dlg.pos_lab.text() == "第 3 / 5", "← 后退一张")
    QTest.keyClick(dlg, Qt.Key_Right)
    app.processEvents()
    check(dlg.pos_lab.text() == "第 4 / 5", "→ 前进一张")
    QTest.keyClick(dlg, Qt.Key_Space)
    app.processEvents()
    check(dlg.pos_lab.text() == "第 5 / 5", "空格=前进一张不改")

    # ---------- [2] 三种范围, 切换后回到第一张 ----------
    print("[2] 范围: 全部/未处理/待定")
    lib.set_pick([ids1[4]], "pending")
    dlg.scope_combo.setCurrentIndex(2)   # 待定
    app.processEvents()
    check(dlg.pos_lab.text() == "第 1 / 1",
          f"待定范围只含标了待定的照片 (got {dlg.pos_lab.text()!r})")
    dlg.scope_combo.setCurrentIndex(1)   # 未处理
    app.processEvents()
    check(dlg.pos_lab.text() == "第 1 / 2",
          f"未处理范围=未评星且未标记 (got {dlg.pos_lab.text()!r})")
    dlg.scope_combo.setCurrentIndex(0)   # 全部
    app.processEvents()
    check(dlg.pos_lab.text() == "第 1 / 5" and dlg._cur_id() == ids1[0],
          "切回全部且回到第一张")

    # ---------- [3] 结束出小结: 三个按钮收到各自的照片集合 ----------
    print("[3] 小结: 统计与三个按钮的照片集合")
    QTest.keyClick(dlg, Qt.Key_Right)     # → e2 (idx1)
    app.processEvents()
    QTest.keyClick(dlg, Qt.Key_K)         # e2 打保留 → 自动前进跳过已处理的 e3
    app.processEvents()
    check(pick_of(ids1[1]) == "keep", "会话内再打保留")
    check(dlg.counter_lab.text().startswith("已处理 2"),
          f"计数行=两张会话改动过的照片 (got {dlg.counter_lab.text()!r})")
    for _ in range(4):                    # 走过末尾=结束
        QTest.keyClick(dlg, Qt.Key_Right)
        app.processEvents()
    check(dlg.stack.currentIndex() == 1 and dlg._ended,
          "有改动时结束→大图位置换成小结")
    check("保留 1 · 待定 0 · 拒绝 0 · 打星 1" in dlg.sum_lab.text(),
          f"小结统计=本次会话改动 (got {dlg.sum_lab.text()!r})")
    check(dlg.sum_share_btn.isEnabled(), "有保留∪★4+ 时分享卡按钮可用")
    check(dlg.sum_col_btn.isVisibleTo(dlg), "传了 handler: 「加入作品集…」可见")
    dlg.sum_share_btn.click()
    app.processEvents()
    check(got_share == [[ids1[0], ids1[1]]],
          f"分享卡收到 本次保留∪★4+ 的照片 (got {got_share})")
    dlg.sum_col_btn.click()
    app.processEvents()
    check(got_collect == [[ids1[1]]],
          f"加入作品集收到 本次保留的照片 (got {got_collect})")
    dlg.sum_exp_btn.click()
    app.processEvents()
    check(got_export == [[ids1[1]]],
          f"导出 handler 收到 本次保留的照片(与「仅保留」同批) (got {got_export})")
    check(dlg.isVisible(), "调 handler 后过片对话框不关闭")
    dlg.sum_close_btn.click()
    app.processEvents()
    check(not dlg.isVisible(), "小结页「关闭」结束对话框")

    # ---------- [4] Ctrl+Z 撤销 + 无 handler 的小结路径 ----------
    print("[4] Ctrl+Z 撤销; 无 handler 时分享卡/导出走独立路径")
    ids2 = [add() for _ in range(6)]
    dlg2 = CullDialog(lib, win, ids2)     # 无 handlers
    dlg2.show()
    app.processEvents()
    QTest.keyClick(dlg2, Qt.Key_4)        # e1: 4星 → 前进
    app.processEvents()
    QTest.keyClick(dlg2, Qt.Key_P)        # e2: 待定 → 前进
    app.processEvents()
    QTest.keyClick(dlg2, Qt.Key_K)        # e3: 保留 → 前进
    app.processEvents()
    QTest.keyClick(dlg2, Qt.Key_Z, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    check(pick_of(ids2[2]) == "", "Ctrl+Z 撤销刚打的保留")
    check(dlg2.status_lab.text() == "已撤销", "状态行写「已撤销」")
    check(dlg2.counter_lab.text().startswith("已处理 2"),
          f"撤销后计数回退 (got {dlg2.counter_lab.text()!r})")
    check(dlg2.pos_lab.text() == "第 4 / 6", "撤销后停在同一张")
    QTest.keyClick(dlg2, Qt.Key_K)        # e4: 保留 → 前进
    app.processEvents()
    QTest.keyClick(dlg2, Qt.Key_X)        # e5: 拒绝 → 前进
    app.processEvents()
    QTest.keyClick(dlg2, Qt.Key_5)        # e6: 5星 → 走过末尾=结束
    app.processEvents()
    check(dlg2._ended and dlg2.stack.currentIndex() == 1,
          "最后一张打完星自动结束出小结")
    check("保留 1 · 待定 1 · 拒绝 1 · 打星 2" in dlg2.sum_lab.text(),
          f"小结统计含撤销的修正 (got {dlg2.sum_lab.text()!r})")
    check(not dlg2.sum_col_btn.isVisibleTo(dlg2),
          "无 collection handler: 「加入作品集…」隐藏")
    ShareStub.instances.clear()
    ExportStub.instances.clear()
    dlg2.sum_share_btn.click()
    app.processEvents()
    check(len(ShareStub.instances) == 1
          and ShareStub.instances[0].photo_ids == [ids2[0], ids2[3], ids2[5]]
          and ShareStub.instances[0].execed,
          f"无 handler: 分享卡独立路径收到 [e1, e4, e6] (got "
          f"{ShareStub.instances[0].photo_ids if ShareStub.instances else None})")
    check(dlg2.isVisible(), "打开分享卡后过片对话框不关闭")
    dlg2.sum_exp_btn.click()
    app.processEvents()
    check(len(ExportStub.instances) == 1,
          "无 handler: 导出…走独立路径(向导不支持选片预设, 只打开)")
    # 撤销的是会话内最近一步, 库里其余改动都在
    check(rating_of(ids2[0]) == 4 and pick_of(ids2[1]) == "pending"
          and pick_of(ids2[3]) == "keep" and pick_of(ids2[4]) == "reject"
          and rating_of(ids2[5]) == 5 and pick_of(ids2[2]) == "",
          "会话改动逐项落库(撤销只回退了那一步)")
    dlg2.sum_close_btn.click()
    app.processEvents()
    check(not dlg2.isVisible(), "小结页「关闭」结束")

    # ---------- [5] 无改动 Esc 直接关闭; 窗口大小记忆 ----------
    print("[5] 无改动直接关; prefs 记忆窗口大小")
    ids3 = [add()]
    dlg3 = CullDialog(lib, win, ids3)
    dlg3.show()
    app.processEvents()
    QTest.keyClick(dlg3, Qt.Key_Escape)
    app.processEvents()
    check(not dlg3.isVisible() and dlg3.stack.currentIndex() == 0,
          "没有改动时 Esc 直接关闭, 不出小结")
    m = prefs.recall(lib, "cull_dialog")
    check(m.get("w", 0) >= 640 and m.get("h", 0) >= 440,
          f"窗口大小用 prefs 记忆(键 cull_dialog) (got {m})")

    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.conn.close()


if __name__ == "__main__":
    main()
