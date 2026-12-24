# -*- coding: utf-8 -*-
"""过片模式验证(TL3, 2026-12-14; R3 双轴改版 2026-12-23): CullDialog 的
· 窗口: 带最小化/最大化按钮, 最小尺寸 760x520; 首次打开(无存档)直接
  最大化; 尺寸与最大化状态用 prefs 记忆(键 cull_dialog, w/h/max),
  还原非最大化存档按记忆尺寸打开且不最大化;
· 打星不跳(全部/未决定/待定范围): 1~5/0 写库后留在当前张; 未评星范围
  打星后前进(目标轴=星级);
· 三态: K/P/X 写库后, 「完成后自动前进」开着且目标轴刚完成才前进;
  「跳过已完成」只影响自动前进(按当前范围口径), 手动导航永不跳过;
  U 清除标记留在当前张; 「清除 (U)」按钮不做选中态;
· 四种范围(全部/未评星/未决定/待定, 进入定位=第一张未完成);
· 计数行(本次：打星 d · 保留 a · 待定 b · 拒绝 c);
· Ctrl+Z 撤销(库还原+计数回退+状态行「已撤销：{标签}（N 张）」);
· 小结(R3 版): 标题/两行统计/跳过行/「继续处理 X (N)」按钮,
  「生成分享卡」收到 本次保留∪★4+ 的照片集合, 「加入作品集…」收到
  本次保留, 「导出…」走独立路径(向导不支持选片预设, 只打开); 有
  handler 调 handler 且对话框不关闭; 没有对应 handler 时「加入作品集…」
  隐藏、分享卡/导出用替身记下打开参数;
· 无改动时 Esc 直接关闭(不出小结)。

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
    """ExportDialog替身: 记下被打开与预设保留集, 不弹模态。"""
    instances = []

    def __init__(self, lib, win, preset_collection=None,
                 preset_photo_ids=None):
        self.preset_photo_ids = (list(preset_photo_ids)
                                 if preset_photo_ids is not None else None)
        ExportStub.instances.append(self)

    def exec(self):
        self.execed = True


def run(app):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QWidget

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

    # ---------- [1] 窗口/打星不跳/三态自动前进/清除不跳/手动导航 ----------
    print("[1] 窗口最大化; 打星不跳; K/P/X 自动前进; U 留在当前张; 切图键")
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
    flags = int(dlg.windowFlags())
    check(bool(flags & int(Qt.WindowMaximizeButtonHint))
          and bool(flags & int(Qt.WindowMinimizeButtonHint)),
          "窗口带最小化/最大化按钮")
    check(dlg.minimumWidth() == 760 and dlg.minimumHeight() == 520,
          f"最小尺寸 760x520 (got {dlg.minimumWidth()}x{dlg.minimumHeight()})")
    check(dlg.isMaximized(), "首次打开(无存档)直接最大化")
    check(not dlg.pick_btns[""].isCheckable(),
          "「清除 (U)」按钮不做选中态(永不蓝色高亮)")
    check(all(dlg.pick_btns[k].isCheckable()
              for k in ("keep", "pending", "reject")),
          "保留/待定/拒绝仍做选中态")
    # 打 4 星 → 写库但留在当前张(不跳)
    QTest.keyClick(dlg, Qt.Key_4)
    app.processEvents()
    check(rating_of(ids1[0]) == 4, "按 1~5 打星写库(经 rating_sync)")
    check(dlg.pos_lab.text() == "第 1 / 5",
          f"打星后留在当前张 (got {dlg.pos_lab.text()!r})")
    check(dlg.star_btns[3].isChecked(), "星级按钮选中态跟随")
    check(dlg.counter_lab.text().startswith("本次：打星 1"),
          f"计数行=本次：打星… (got {dlg.counter_lab.text()!r})")
    # K 保留 → 自动前进(开关默认开)
    QTest.keyClick(dlg, Qt.Key_K)
    app.processEvents()
    check(pick_of(ids1[0]) == "keep", "K 保留写库")
    check(dlg.pos_lab.text() == "第 2 / 5",
          f"打上三态后自动前进 (got {dlg.pos_lab.text()!r})")
    # 关掉自动前进: 打标记留在原地
    dlg.chk_auto.setChecked(False)
    app.processEvents()
    QTest.keyClick(dlg, Qt.Key_K)
    app.processEvents()
    check(pick_of(ids1[1]) == "keep", "K 保留写库")
    check(dlg.pos_lab.text() == "第 2 / 5",
          "关掉「自动前进」后不跳")
    check(dlg.counter_lab.text().startswith("本次：打星 1 · 保留 2"),
          f"计数行跟随会话改动 (got {dlg.counter_lab.text()!r})")
    # 重新打开自动前进; 预先把 ids1[2] 打 5 星(库内旧值, 无保留决定);
    # U 清标记 → 留在当前张(清除不跳); 再按 K 前进时停在只有星级的 e3
    # (R3: 「全部」范围里只有星级、没有保留决定的照片不再被跳过)
    dlg.chk_auto.setChecked(True)
    app.processEvents()
    lib.set_rating([ids1[2]], 5)
    QTest.keyClick(dlg, Qt.Key_U)
    app.processEvents()
    check(pick_of(ids1[1]) == "", "U 清除标记写库")
    check(not dlg.pick_btns["keep"].isChecked(), "清除后保留按钮不亮")
    check(dlg.pos_lab.text() == "第 2 / 5",
          f"清除标记留在当前张 (got {dlg.pos_lab.text()!r})")
    QTest.keyClick(dlg, Qt.Key_K)
    app.processEvents()
    check(pick_of(ids1[1]) == "keep", "K 保留写库")
    check(dlg.pos_lab.text() == "第 3 / 5" and dlg._cur_id() == ids1[2],
          f"前进停在只有星级的 e3(不再被跳过) (got {dlg.pos_lab.text()!r})")
    # ←/→/空格/回车(主键盘+小键盘): 前进后退不改库, 手动永不跳过
    QTest.keyClick(dlg, Qt.Key_Left)
    app.processEvents()
    check(dlg.pos_lab.text() == "第 2 / 5", "← 后退一张")
    QTest.keyClick(dlg, Qt.Key_Right)
    app.processEvents()
    check(dlg.pos_lab.text() == "第 3 / 5", "→ 前进一张(手动不跳过)")
    QTest.keyClick(dlg, Qt.Key_Space)
    app.processEvents()
    check(dlg.pos_lab.text() == "第 4 / 5", "空格=前进一张")
    check(rating_of(ids1[3]) == 0 and pick_of(ids1[3]) == "",
          "空格切图不改库")
    QTest.keyClick(dlg, Qt.Key_Left)
    app.processEvents()
    check(dlg.pos_lab.text() == "第 3 / 5", "← 后退一张")
    QTest.keyClick(dlg, Qt.Key_Return)
    app.processEvents()
    check(dlg.pos_lab.text() == "第 4 / 5", "回车(主键盘)=前进一张")
    check(rating_of(ids1[3]) == 0 and pick_of(ids1[3]) == "",
          "回车切图不改库")
    QTest.keyClick(dlg, Qt.Key_Left)
    app.processEvents()
    check(dlg.pos_lab.text() == "第 3 / 5", "← 后退一张")
    QTest.keyClick(dlg, Qt.Key_Enter)
    app.processEvents()
    check(dlg.pos_lab.text() == "第 4 / 5", "回车(小键盘)=前进一张")
    QTest.keyClick(dlg, Qt.Key_Left)
    app.processEvents()
    check(dlg.pos_lab.text() == "第 3 / 5", "← 后退一张")

    # ---------- [2] 四种范围, 进入定位=第一张未完成(「跳过已完成」勾着) ----------
    print("[2] 范围: 全部/未评星/未决定/待定")
    lib.set_pick([ids1[4]], "pending")
    dlg.scope_combo.setCurrentIndex(3)   # 待定
    app.processEvents()
    check(dlg.pos_lab.text() == "第 1 / 1",
          f"待定范围只含标了待定的照片 (got {dlg.pos_lab.text()!r})")
    dlg.scope_combo.setCurrentIndex(1)   # 未评星
    app.processEvents()
    check(dlg._scope_ids == [ids1[1], ids1[3], ids1[4]]
          and dlg.pos_lab.text() == "第 1 / 3",
          f"未评星范围=还没星级的照片(e2 只有保留决定也算) "
          f"(got {dlg.pos_lab.text()!r}, {dlg._scope_ids})")
    dlg.scope_combo.setCurrentIndex(2)   # 未决定
    app.processEvents()
    check(dlg._scope_ids == [ids1[2], ids1[3]]
          and dlg.pos_lab.text() == "第 1 / 2",
          f"未决定范围=还没有保留决定的照片 (got {dlg.pos_lab.text()!r})")
    dlg.scope_combo.setCurrentIndex(0)   # 全部
    app.processEvents()
    check(dlg.pos_lab.text() == "第 3 / 5" and dlg._cur_id() == ids1[2],
          f"切回全部: 定位到第一张没有保留决定的 (got {dlg.pos_lab.text()!r})")

    # ---------- [3] 结束出小结: 统计/跳过行/继续处理/三个按钮的照片集合 ----------
    print("[3] 小结: 统计与三个按钮的照片集合")
    QTest.keyClick(dlg, Qt.Key_Right)     # → e4 (idx3)
    app.processEvents()
    QTest.keyClick(dlg, Qt.Key_X)         # e4 打拒绝 → 前进跳过已完成的 e5 → 小结
    app.processEvents()
    check(pick_of(ids1[3]) == "reject", "会话内打拒绝")
    check(dlg.counter_lab.text().startswith(
        "本次：打星 1 · 保留 2 · 待定 0 · 拒绝 1"),
        f"计数行=本次口径 (got {dlg.counter_lab.text()!r})")
    check(dlg.stack.currentIndex() == 1 and dlg._ended,
          "有改动时结束→大图位置换成小结")
    check(dlg.sum_title_lab.text() == "过片结束",
          f"范围为全部时小结标题=过片结束 (got {dlg.sum_title_lab.text()!r})")
    check("这批照片 5 张：已评星 2 · 已决定 4" in dlg.sum_lab.text(),
          f"小结第一行=整个打开列表的两条轴 (got {dlg.sum_lab.text()!r})")
    check("本次：打星 1 · 保留 2 · 待定 0 · 拒绝 1" in dlg.sum_lab.text(),
          f"小结第二行=本次会话改动 (got {dlg.sum_lab.text()!r})")
    check("已跳过 1 张已完成的照片" in dlg.sum_lab.text(),
          f"小结含跳过行 (got {dlg.sum_lab.text()!r})")
    cont = {getattr(b, "_cont_scope", None): b.text()
            for b in dlg.sum_cont_btns}
    check(cont.get(1) == "继续处理未评星 (3)"
          and cont.get(2) == "继续处理未决定 (1)"
          and cont.get(3) == "继续处理待定 (1)",
          f"「继续处理 X (N)」=另外三个范围还有剩余的 (got {cont})")
    check(dlg.sum_share_btn.isEnabled(), "有保留∪★4+ 时分享卡按钮可用")
    check(dlg.sum_col_btn.isVisibleTo(dlg), "传了 handler: 「加入作品集…」可见")
    dlg.sum_share_btn.click()
    app.processEvents()
    check(got_share == [[ids1[0], ids1[1]]],
          f"分享卡收到 本次保留∪★4+ 的照片 (got {got_share})")
    dlg.sum_col_btn.click()
    app.processEvents()
    check(got_collect == [[ids1[0], ids1[1]]],
          f"加入作品集收到 本次保留的照片 (got {got_collect})")
    dlg.sum_exp_btn.click()
    app.processEvents()
    check(got_export == [[ids1[0], ids1[1]]],
          f"导出 handler 收到 本次保留的照片(与「仅保留」同批) (got {got_export})")
    check(dlg.isVisible(), "调 handler 后过片对话框不关闭")
    dlg.sum_close_btn.click()
    app.processEvents()
    check(not dlg.isVisible(), "小结页「关闭」结束对话框")

    # ---------- [4] 打星不跳+回车切图; Ctrl+Z 撤销; 无 handler 的小结路径 ----------
    print("[4] 打星不跳/回车切图; Ctrl+Z 撤销; 无 handler 时走独立路径")
    ids2 = [add() for _ in range(6)]
    dlg2 = CullDialog(lib, win, ids2)     # 无 handlers
    dlg2.show()
    app.processEvents()
    # 等窗口真正成为活动窗(机器忙时 close→show 的激活切换有延迟;
    # WindowShortcut 只在活动窗生效, 不等会偶发按键全丢)
    from PySide6.QtWidgets import QApplication as _QA
    t0 = time.time()
    while _QA.activeWindow() is not dlg2 and time.time() - t0 < 5:
        app.processEvents()
        time.sleep(0.02)
    QTest.keyClick(dlg2, Qt.Key_4)        # e1: 4星 → 留在当前张
    app.processEvents()
    check(rating_of(ids2[0]) == 4 and dlg2.pos_lab.text() == "第 1 / 6",
          f"打星写库且留在当前张 (got {dlg2.pos_lab.text()!r})")
    check(dlg2.counter_lab.text().startswith("本次：打星 1"),
          f"计数行=一张会话改动过的照片 (got {dlg2.counter_lab.text()!r})")
    QTest.keyClick(dlg2, Qt.Key_Return)   # e1→e2: 回车前进一张不改
    app.processEvents()
    check(dlg2.pos_lab.text() == "第 2 / 6"
          and dlg2.counter_lab.text().startswith("本次：打星 1"),
          f"回车=前进一张不改库 (got {dlg2.pos_lab.text()!r})")
    QTest.keyClick(dlg2, Qt.Key_P)        # e2: 待定 → 自动前进
    app.processEvents()
    check(dlg2.pos_lab.text() == "第 3 / 6", "待定后自动前进")
    QTest.keyClick(dlg2, Qt.Key_K)        # e3: 保留 → 自动前进
    app.processEvents()
    check(dlg2.pos_lab.text() == "第 4 / 6", "保留后自动前进")
    QTest.keyClick(dlg2, Qt.Key_Z, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    check(pick_of(ids2[2]) == "", "Ctrl+Z 撤销刚打的保留")
    check(dlg2.status_lab.text() == "已撤销：保留（1 张）",
          f"状态行写「已撤销：{{标签}}（N 张）」 (got {dlg2.status_lab.text()!r})")
    check(dlg2.counter_lab.text().startswith("本次：打星 1 · 保留 0 · 待定 1"),
          f"撤销后计数回退 (got {dlg2.counter_lab.text()!r})")
    check(dlg2.pos_lab.text() == "第 4 / 6", "撤销后停在同一张")
    QTest.keyClick(dlg2, Qt.Key_K)        # e4: 保留 → 自动前进
    app.processEvents()
    QTest.keyClick(dlg2, Qt.Key_X)        # e5: 拒绝 → 自动前进
    app.processEvents()
    check(dlg2.pos_lab.text() == "第 6 / 6", "拒绝后自动前进到最后一张")
    QTest.keyClick(dlg2, Qt.Key_5)        # e6: 5星 → 留在当前张(不结束)
    app.processEvents()
    check(rating_of(ids2[5]) == 5 and dlg2.pos_lab.text() == "第 6 / 6"
          and not dlg2._ended,
          f"最后一张打星留在原地, 不自动结束 (got {dlg2.pos_lab.text()!r})")
    QTest.keyClick(dlg2, Qt.Key_Right)    # 走过末尾=结束
    app.processEvents()
    check(dlg2._ended and dlg2.stack.currentIndex() == 1,
          "末张再前进→结束出小结")
    check("本次：打星 2 · 保留 1 · 待定 1 · 拒绝 1" in dlg2.sum_lab.text(),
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
    check(len(ExportStub.instances) == 1
          and ExportStub.instances[0].preset_photo_ids == [ids2[3]],
          f"无 handler: 导出…带本次保留集打开向导 "
          f"(got {ExportStub.instances[0].preset_photo_ids if ExportStub.instances else None})")
    # 撤销的是会话内最近一步, 库里其余改动都在
    check(rating_of(ids2[0]) == 4 and pick_of(ids2[1]) == "pending"
          and pick_of(ids2[3]) == "keep" and pick_of(ids2[4]) == "reject"
          and rating_of(ids2[5]) == 5 and pick_of(ids2[2]) == "",
          "会话改动逐项落库(撤销只回退了那一步)")
    dlg2.sum_close_btn.click()
    app.processEvents()
    check(not dlg2.isVisible(), "小结页「关闭」结束")

    # ---------- [5] 无改动 Esc 直接关闭; 尺寸/最大化 prefs 记忆 ----------
    print("[5] 无改动直接关; prefs 记忆尺寸与最大化; 还原非最大化存档")
    ids3 = [add()]
    dlg3 = CullDialog(lib, win, ids3)
    dlg3.show()
    app.processEvents()
    QTest.keyClick(dlg3, Qt.Key_Escape)
    app.processEvents()
    check(not dlg3.isVisible() and dlg3.stack.currentIndex() == 0,
          "没有改动时 Esc 直接关闭, 不出小结")
    m = prefs.recall(lib, "cull_dialog")
    check(m.get("w", 0) >= 640 and m.get("h", 0) >= 440
          and isinstance(m.get("max"), bool),
          f"窗口尺寸与最大化用 prefs 记忆(键 cull_dialog) (got {m})")
    # 存一份「非最大化 + 指定尺寸」的存档 → 按记忆尺寸打开且不最大化
    prefs.remember(lib, "cull_dialog", {"w": 1000, "h": 640, "max": False})
    dlg4 = CullDialog(lib, win, [ids3[0]])
    dlg4.show()
    app.processEvents()
    check(not dlg4.isMaximized(), "非最大化存档 → 打开不最大化")
    check(dlg4.width() == 1000 and dlg4.height() == 640,
          f"按记忆尺寸打开 (got {dlg4.width()}x{dlg4.height()})")
    dlg4.close()
    app.processEvents()

    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.conn.close()


if __name__ == "__main__":
    main()
