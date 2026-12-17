# -*- coding: utf-8 -*-
"""WP-P 设置记忆·预设·可取消·工具菜单分组 验证(2026-12-13):

① prefs 设施: remember/recall 合并、last_dir 回退(目录没了→fallback)、
   set_last_dir 文件取父目录、card_presets 内置/存取/同名覆盖/删除;
② 各对话框: 打开→改选项→关→再打开断言恢复; 文件/目录选择框用可替换
   桩断言起始目录随上次变化(首次=原写死默认);
   随上下文的范围(日期范围)不记;
③ 预设: 单卡/批量的下拉内置项、套用(只动样式不动文字)、存为预设
   (QInputDialog 桩)、同名覆盖、删除(内置不可删);
④ 可取消: 批量卡/导出向导/年鉴 PDF 工作线程停下, 已完成的保留,
   年鉴先写临时文件成功才改名, 取消不留半截;
⑤ 工具菜单三组(导出/发布/整理, QMenu.addSection);
⑥ share_card_exported 在保存/复制成功后写入。

自包含: 临时库与合成照片放 data/_prefs_memory_test/, 结束整个删除。
真实窗口平台跑(勿设 QT_QPA_PLATFORM), 不跑模型。
用法: python tools/verify_prefs_memory.py
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_prefs_memory_test"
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
    """收尾(照 verify_culling_fix): 等线程池排空→关顶层窗口→processEvents。"""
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


def make_img(path: Path, i: int, w: int = 320, h: int = 240):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), (70 + (i * 40) % 160, 110, 150))
    d = ImageDraw.Draw(im)
    d.ellipse([30 + (i * 25) % 90, 40, 150 + (i * 25) % 90, 180],
              fill=(230, 200, 120))
    im.save(path, "JPEG")


class _MsgCapture:
    """QMessageBox 静态框替换: 捕获正文, 不弹窗。"""

    def __init__(self):
        self.text = ""
        self.count = 0

    def install(self):
        from PySide6.QtWidgets import QMessageBox
        cap = self
        QMessageBox.information = staticmethod(
            lambda *a, **k: cap._hit(a[2] if len(a) > 2 else ""))
        QMessageBox.warning = staticmethod(
            lambda *a, **k: cap._hit(a[2] if len(a) > 2 else ""))
        QMessageBox.question = staticmethod(
            lambda *a, **k: QMessageBox.Yes)

    def _hit(self, text):
        self.text = str(text)
        self.count += 1


def stub_file_dialogs(save_rec: dict, dir_rec: dict, save_ret, dir_ret):
    """替换文件/目录选择框(桩, WP-P 验收要求): 记录传入的起始目录,
    返回 save_ret/dir_ret(可带参调用 callable(start)→路径)。返回还原函数。"""
    from PySide6.QtWidgets import QFileDialog
    orig_save = QFileDialog.getSaveFileName
    orig_dir = QFileDialog.getExistingDirectory

    def fake_save(parent, title, start, filt="", *a, **k):
        save_rec["start"] = start
        p = save_ret(start) if callable(save_ret) else save_ret
        return (p, filt)

    def fake_dir(parent, title, start, *a, **k):
        dir_rec["start"] = start
        return dir_ret(start) if callable(dir_ret) else dir_ret

    QFileDialog.getSaveFileName = staticmethod(fake_save)
    QFileDialog.getExistingDirectory = staticmethod(fake_dir)
    return lambda: (setattr(QFileDialog, "getSaveFileName", orig_save),
                    setattr(QFileDialog, "getExistingDirectory", orig_dir))


def run(app):
    import json
    import os
    from PySide6.QtCore import QDate, QEventLoop, Signal
    from PySide6.QtWidgets import QDialog, QInputDialog, QWidget

    from app.core import prefs
    from app.db import Library

    msg = _MsgCapture()
    msg.install()

    lib = Library(LIB_DIR)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    codes = [r["code"] for r in lib.conn.execute(
        "SELECT code FROM species LIMIT 4").fetchall()]
    ca, cb, cc = codes[0], codes[1], codes[2]
    home = Path.home()

    _n = [0]

    def add(code, day, month=5, year=2026, conf=0.9, aest=0.9,
            confirmed=False) -> int:
        _n[0] += 1
        p = LIB_DIR / f"p{_n[0]}.jpg"
        make_img(p, _n[0])
        pid = lib.add_photo(str(p), f"hash{_n[0]}", p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"{year}-{month:02d}-{day:02d} 08:{_n[0] % 60:02d}:00"))
        lib.add_records(pid, [{"species_code": code, "confidence": conf}])
        if aest is not None:
            lib.set_aesthetic(pid, aest)
        if confirmed:
            rid = lib.conn.execute(
                "SELECT id FROM records WHERE photo_id=?",
                (pid,)).fetchone()["id"]
            lib.set_confirmed(rid, code)
        return pid

    # 照片: a×2 + b + c(2026-05), d(2025, 年鉴/报告的第二个年份)
    pids_a = [add(ca, 10), add(ca, 11)]
    pid_b = add(cb, 12)
    pid_c = add(cc, 13)
    pid_d = add(cc, 20, year=2025)

    # 文件/目录选择框桩: 全程生效(记录起始目录, 返回受控路径)
    save_rec: dict = {}
    dir_rec: dict = {}
    save_path = {"v": ""}
    dir_ret_v = {"v": ""}
    restore_stubs = stub_file_dialogs(save_rec, dir_rec,
                                      lambda start: save_path["v"],
                                      lambda start: dir_ret_v["v"])

    # ---------- [1] prefs 设施 ----------
    print("[1] prefs 设施")
    prefs.remember(lib, "unit", {"a": 1})
    prefs.remember(lib, "unit", {"b": "二"})
    check(prefs.recall(lib, "unit") == {"a": 1, "b": "二"},
          "remember 与已存值合并整存")
    check(prefs.recall(lib, "never") == {}, "recall 没有返回 {}")
    check(prefs.last_dir(lib, "unit_dir", home) == home,
          "last_dir 没存过→fallback")
    lib.set_setting("lastdir:unit_dir", str(LIB_DIR / "nope"))
    check(prefs.last_dir(lib, "unit_dir", home) == home,
          "上次目录已删(盘没插)→fallback")
    prefs.set_last_dir(lib, "unit_dir", LIB_DIR)
    check(prefs.last_dir(lib, "unit_dir", home) == LIB_DIR,
          "set_last_dir 目录→原样记住")
    prefs.set_last_dir(lib, "unit_dir", LIB_DIR / "p1.jpg")
    check(prefs.last_dir(lib, "unit_dir", home) == LIB_DIR,
          "set_last_dir 文件→取其所在目录")
    names = [p["name"] for p in prefs.card_presets_get(lib)]
    check(names == ["小红书竖卡", "微信群横卡"], f"预设没存过→内置两套 ({names})")
    check(all(p.get("builtin") for p in prefs.card_presets_get(lib)),
          "内置项带 builtin 标")

    # ---------- [2] 分享卡: 选项记忆/上次目录/预设/导出标记 ----------
    print("[2] 分享卡 ShareDialog")
    os.environ["BIRDTRACE_CARD_WIDTH"] = "800"   # 测试钩子: 提速(几何不参与断言)
    from app.ui.share_dialog import ShareDialog

    dlg = ShareDialog(lib, None, pids_a[0])
    dlg.show()
    app.processEvents()
    check(dlg.preset_combo.count() == 3
          and dlg.preset_combo.itemText(1) == "小红书竖卡"
          and dlg.preset_combo.itemText(2) == "微信群横卡",
          "预设下拉=默认+内置两项")
    check(dlg.theme_seg.currentIndex() == 0
          and dlg.res_seg.currentIndex() == 0
          and dlg.lay_seg.currentIndex() == 0
          and dlg.lifer_toggle.isChecked()
          and dlg.exif_toggle.isChecked(),
          "新库打开=出厂默认选项")
    # 套用内置预设(只动样式)
    for i in range(dlg.preset_combo.count()):
        d = dlg.preset_combo.itemData(i)
        if d and d.get("name") == "微信群横卡":
            dlg.preset_combo.setCurrentIndex(i)
    app.processEvents()
    check(dlg.lay_seg.currentIndex() == 2
          and dlg.theme_seg.currentIndex() == 0
          and dlg.lifer_toggle.isChecked()
          and dlg.exif_toggle.isChecked(),
          "套用「微信群横卡」→横3:4+浅色+Life#+拍摄参数")
    check(dlg.preset_del_btn.isEnabled() is False,
          "内置预设不可删(删除按钮置灰)")
    # 手动改样式→离开预设(下拉回默认)
    dlg.theme_seg.changed.emit(1)
    app.processEvents()
    check(dlg.preset_combo.currentIndex() == 0, "手动改主题→下拉回「默认」")
    # 改选项(用户动作模拟)
    dlg.theme_seg.setCurrent(1)
    dlg.res_seg.setCurrent(1)
    dlg.lay_seg.setCurrent(1)
    dlg.lifer_toggle.setChecked(False)
    dlg.exif_toggle.setChecked(False)
    dlg.round_toggle.setChecked(False)
    dlg.round_toggle.setChecked(True)
    dlg.name_edit.setText("测试者")
    check(lib.get_setting("card_rounded") == "1",
          "圆角开关照旧写 card_rounded(既有行为不回归)")
    # 保存为图片: 起始目录=回退默认(图片), 成功后记目录+标记
    save_path["v"] = str(LIB_DIR / "card.png")
    dlg._save()
    app.processEvents()
    check(Path(save_rec["start"]).parent == home / "Pictures",
          f"保存框首次起始=原默认图片目录 ({save_rec['start']})")
    check(lib.get_setting("share_card_exported") == "1",
          "P5: 保存成功后写 share_card_exported=1")
    check(prefs.last_dir(lib, "share_card_save", home) == LIB_DIR,
          "保存后记 share_card_save=所在目录")
    got = prefs.recall(lib, "share_dialog")
    check(got.get("theme") == 1 and got.get("res") == 1
          and got.get("lay") == 1 and got.get("lifer") is False
          and got.get("exif") is False and got.get("name") == "测试者",
          f"关窗记住样式选项+改过的拍摄者 ({got})")
    # 再打开: 选项恢复; 保存框起始=上次目录
    dlg2 = ShareDialog(lib, None, pids_a[1])
    dlg2.show()
    app.processEvents()
    check(dlg2.theme_seg.currentIndex() == 1
          and dlg2.res_seg.currentIndex() == 1
          and dlg2.lay_seg.currentIndex() == 1
          and not dlg2.lifer_toggle.isChecked()
          and not dlg2.exif_toggle.isChecked(),
          "再打开: 主题/分辨率/版式/Life#/拍摄参数 恢复")
    check(dlg2.name_edit.text() == "测试者", "再打开: 拍摄者=上次改过的文字")
    save_path["v"] = ""
    dlg2._save()
    check(Path(save_rec["start"]).parent == LIB_DIR,
          f"保存框起始=上次保存目录 ({save_rec['start']})")
    # 预设: 存为预设(QInputDialog 桩)→同名覆盖→删除
    QInputDialog.getText = staticmethod(
        lambda *a, **k: ("我的卡A", True))
    dlg2.theme_seg.setCurrent(0)
    dlg2._save_preset()
    app.processEvents()
    plist = prefs.card_presets_get(lib)
    check([p["name"] for p in plist] == ["小红书竖卡", "微信群横卡", "我的卡A"],
          f"存为预设追加用户项 ({[p['name'] for p in plist]})")
    mine = plist[-1]
    check(mine.get("builtin") is False and mine.get("theme") == 0
          and mine.get("res") == 1 and mine.get("lifer") is False,
          "用户预设存的是当前样式快照")
    # 同名覆盖
    dlg2.res_seg.setCurrent(2)
    dlg2._save_preset()
    plist = prefs.card_presets_get(lib)
    check(len(plist) == 3 and plist[-1]["name"] == "我的卡A"
          and plist[-1]["res"] == 2,
          "同名再存=覆盖(数量不变, 值更新)")
    # 套用用户预设: 只动样式, 不动文字
    dlg2.name_edit.setText("测试者")
    for i in range(dlg2.preset_combo.count()):
        d = dlg2.preset_combo.itemData(i)
        if d and d.get("name") == "小红书竖卡":
            dlg2.preset_combo.setCurrentIndex(i)
    app.processEvents()
    check(dlg2.lay_seg.currentIndex() == 1
          and dlg2.res_seg.currentIndex() == 0
          and dlg2.lifer_toggle.isChecked()
          and dlg2.name_edit.text() == "测试者",
          "套用内置预设: 样式变, 拍摄者文字不动")
    # 删除用户预设 / 内置不可删
    for i in range(dlg2.preset_combo.count()):
        d = dlg2.preset_combo.itemData(i)
        if d and d.get("name") == "我的卡A":
            dlg2.preset_combo.setCurrentIndex(i)
    check(dlg2.preset_del_btn.isEnabled(), "选中用户预设→删除按钮点亮")
    dlg2._delete_preset()
    app.processEvents()
    check([p["name"] for p in prefs.card_presets_get(lib)]
          == ["小红书竖卡", "微信群横卡"], "删除用户预设→回到内置两项")
    check(dlg2.preset_combo.count() == 3
          and dlg2.preset_del_btn.isEnabled() is False,
          "删除后下拉回默认且按钮置灰")
    dlg2._delete_preset()   # 当前=默认: 无动作
    check([p["name"] for p in prefs.card_presets_get(lib)]
          == ["小红书竖卡", "微信群横卡"], "对「默认」点删除=无动作")
    QInputDialog.getText = staticmethod(
        lambda *a, **k: ("小红书竖卡", True))
    dlg2.theme_seg.setCurrent(1)
    dlg2._save_preset()
    plist = prefs.card_presets_get(lib)
    check(len(plist) == 2 and plist[0]["name"] == "小红书竖卡"
          and plist[0].get("builtin") is False and plist[0]["theme"] == 1,
          "与内置同名再存=转为用户项(可删, 不产生重名)")
    QInputDialog.getText = staticmethod(lambda *a, **k: ("", False))
    dlg2._copy()
    app.processEvents()
    check(lib.get_setting("share_card_exported") == "1",
          "P5: 复制到剪贴板同样写 share_card_exported")
    dlg2.done(QDialog.Rejected)
    dlg.done(QDialog.Rejected)
    app.processEvents()
    from PySide6.QtWidgets import QInputDialog as _QI
    try:
        del _QI.getText
    except AttributeError:
        pass

    # ---------- [3] 批量分享卡: 选项+目录记忆/日期不记/取消 ----------
    print("[3] 批量分享卡 BatchShareDialog")
    import app.ui.batch_share_dialog as bsd

    d1 = bsd.BatchShareDialog(lib, None)
    d1.show()
    app.processEvents()
    check(Path(d1.dir_edit.text()) == home / "Pictures" / "BirdTrace分享卡",
          f"导出目录首次=原写死默认 ({d1.dir_edit.text()})")
    dir_ret_v["v"] = str(LIB_DIR / "out_batch")
    (LIB_DIR / "out_batch").mkdir()
    d1._browse_dir()
    check(d1.dir_edit.text() == str(LIB_DIR / "out_batch")
          and prefs.last_dir(lib, "batch_card_dir", home)
          == LIB_DIR / "out_batch",
          "浏览选目录→写回编辑框+记 lastdir")
    d1.per_combo.setCurrentIndex(2)
    d1.theme_seg.setCurrent(1)
    d1.res_seg.setCurrent(2)        # 原图档: 小图渲染快
    d1.lay_seg.setCurrent(2)
    d1.lifer_toggle.setChecked(False)
    d1.exif_toggle.setChecked(False)
    d1.spot_toggle.setChecked(False)
    d1.name_edit.setText("批量者")
    d1.from_date.setDate(QDate.currentDate().addDays(-7))   # 日期范围不记
    d1.done(QDialog.Accepted)
    d2 = bsd.BatchShareDialog(lib, None)
    d2.show()
    app.processEvents()
    check(d2.per_combo.currentIndex() == 2
          and d2.theme_seg.currentIndex() == 1
          and d2.res_seg.currentIndex() == 2
          and d2.lay_seg.currentIndex() == 2
          and not d2.lifer_toggle.isChecked()
          and not d2.exif_toggle.isChecked()
          and not d2.spot_toggle.isChecked()
          and d2.name_edit.text() == "批量者"
          and d2.dir_edit.text() == str(LIB_DIR / "out_batch"),
          "再打开: 张数/主题/分辨率/版式/Life#/参数/鸟点/拍摄者/目录 恢复")
    check(d2.from_date.date() == QDate.currentDate()
          and d2.to_date.date() == QDate.currentDate(),
          "日期范围(随上下文)不记, 保持默认今天")
    check(d2.preset_combo.count() == 3, "批量样式卡同样有预设下拉(默认+内置)")
    # 完整导出(不取消): 4 张
    d2.from_date.setDate(QDate(2026, 5, 1))
    d2.to_date.setDate(QDate(2026, 5, 31))
    msg.text = ""
    d2._export()
    app.processEvents()
    files = sorted((LIB_DIR / "out_batch").glob("*.png"))
    check(len(files) == 4 and "已导出 4" in msg.text,
          f"完整导出4张且完成框说明 (files={len(files)}, «{msg.text[:40]}»)")
    check(d2.open_btn.isVisibleTo(d2) and not d2.cancel_btn.isVisibleTo(d2),
          "导出后打开文件夹按钮出现, 取消按钮隐藏")
    d2.done(QDialog.Accepted)
    # 取消: 第一张出完即停, 已出的保留
    real_render = bsd.render_card
    state = {"n": 0}

    def cancel_after_first(*a, **k):
        pm = real_render(*a, **k)
        state["n"] += 1
        w = d2._worker
        if w is not None:
            w.cancel()   # 工作线程内直接置位(GIL 下布尔写)
        return pm

    bsd.render_card = cancel_after_first
    out_cancel = LIB_DIR / "out_cancel"
    d2.dir_edit.setText(str(out_cancel))
    msg.text = ""
    try:
        d2._export()
    finally:
        bsd.render_card = real_render
    app.processEvents()
    got_files = sorted(out_cancel.glob("*.png"))
    check("已取消：完成 1 / 共 4" in msg.text,
          f"取消结果写「已取消：完成 n / 共 m» («{msg.text.splitlines()[0] if msg.text else ''}»)")
    check(len(got_files) == 1,
          f"已出的卡保留在目标目录 (实际{len(got_files)}张)")
    check(d2.go_btn.isEnabled() and not d2.cancel_btn.isVisibleTo(d2),
          "取消后按钮恢复(开始可用, 取消隐藏)")
    d2.done(QDialog.Rejected)
    d1.deleteLater()
    d2.deleteLater()
    app.processEvents()

    # 出错路径(P3 收尾兜底): 第2张渲染抛异常 → 界面照常收尾, 已出的保留
    import time as _time
    from PySide6.QtCore import QObject

    class _ClosePing(QObject):
        """工作线程→主线程的"现在点关闭"信号(线程安全: 自动排队连接)。"""
        fire = Signal()

    ping = _ClosePing()
    real_render2 = bsd.render_card
    err_state = {"n": 0}

    def raise_on_second(*a, **k):
        err_state["n"] += 1
        if err_state["n"] == 2:
            raise RuntimeError("测试渲染失败")
        return real_render2(*a, **k)

    bsd.render_card = raise_on_second
    out_err = LIB_DIR / "out_err"
    out_err.mkdir(exist_ok=True)
    d5 = bsd.BatchShareDialog(lib, None)
    d5.from_date.setDate(QDate(2026, 5, 1))
    d5.to_date.setDate(QDate(2026, 5, 31))
    d5.dir_edit.setText(str(out_err))
    msg.text = ""
    try:
        d5._export()
    finally:
        bsd.render_card = real_render2
    app.processEvents()
    check("出卡时出错" in msg.text and "已完成 1 张，保留在" in msg.text,
          f"渲染失败: 「导出失败」框说明错误+已完成的保留 "
          f"(«{msg.text.splitlines()[0] if msg.text else ''}»)")
    check(len(list(out_err.glob("*.png"))) == 1,
          "失败这张不计入且半截文件清理, 已出的1张保留")
    check(d5.go_btn.isEnabled() and not d5.cancel_btn.isVisibleTo(d5)
          and not d5.progress.isVisibleTo(d5),
          "出错后按钮恢复(开始可用, 取消/进度隐藏)")
    d5.done(QDialog.Rejected)
    d5.deleteLater()
    app.processEvents()

    # 出错 + 导出中点关闭: 收尾后对话框照常关闭(_close_after 兜底)
    err_state2 = {"n": 0}

    def render_raise_close_mid(*a, **k):
        err_state2["n"] += 1
        if err_state2["n"] == 1:
            return real_render2(*a, **k)
        ping.fire.emit()            # 请主线程现在点「关闭」(cancel 检查已过)
        _time.sleep(0.5)            # 留出事件处理时间, 随后本张抛错
        raise RuntimeError("测试渲染失败")

    bsd.render_card = render_raise_close_mid
    out_err2 = LIB_DIR / "out_err2"
    out_err2.mkdir(exist_ok=True)
    d6 = bsd.BatchShareDialog(lib, None)
    d6.from_date.setDate(QDate(2026, 5, 1))
    d6.to_date.setDate(QDate(2026, 5, 31))
    d6.dir_edit.setText(str(out_err2))
    msg.text = ""

    def close_d6():
        if d6._worker is not None and d6._worker.isRunning():
            d6.done(QDialog.Rejected)       # 导出中点「关闭」

    ping.fire.connect(close_d6)
    try:
        d6._export()
    finally:
        bsd.render_card = real_render2
        try:
            ping.fire.disconnect(close_d6)
        except RuntimeError:
            pass
    app.processEvents()
    check(not d6.isVisible(), "导出中点关闭: 出错收尾后对话框照常关闭")
    check("出卡时出错" in msg.text and "已完成 1 张，保留在" in msg.text,
          "关闭+出错: 「导出失败」消息照常弹出且已出的保留")
    check(len(list(out_err2.glob("*.png"))) == 1, "关闭+出错: 已出的1张保留")
    d6.deleteLater()
    app.processEvents()

    # ---------- [4] 导出向导: 选项/目录记忆 + 批间取消 ----------
    print("[4] 导出向导 ExportDialog")
    import app.core.exporter as exporter_mod
    from app.ui.export_dialog import ExportDialog

    d = ExportDialog(lib, None)
    d.show()
    app.processEvents()
    check(Path(d.dir_edit.text()) == home / "Pictures" / "鸟迹导出",
          f"导出目录首次=原写死默认 ({d.dir_edit.text()})")
    dir_ret_v["v"] = str(LIB_DIR / "out_exp")
    (LIB_DIR / "out_exp").mkdir()
    d._browse_dir()
    check(prefs.last_dir(lib, "export_dir", home) == LIB_DIR / "out_exp",
          "浏览选目录→记 export_dir")
    d.mode_seg.setCurrent(1)        # 原地重命名
    d.hier_seg.setCurrent(2)
    tpl_idx = [1, 3, 4, 5]          # 原文件名/日期/鸟名/序号
    for c, ix in zip(d.tpl_combos, tpl_idx):
        c.setCurrentIndex(ix)
    d.rated_toggle.setChecked(True)
    d.pick_combo.setCurrentIndex(2)
    d.done(QDialog.Accepted)
    d2 = ExportDialog(lib, None)
    d2.show()
    app.processEvents()
    check(d2.mode_seg.currentIndex() == 1
          and not d2.copy_box.isVisibleTo(d2),
          "再打开: 方式=原地重命名且复制区隐藏")
    check(d2.hier_seg.currentIndex() == 2
          and [c.currentIndex() for c in d2.tpl_combos] == tpl_idx
          and d2.rated_toggle.isChecked()
          and d2.pick_combo.currentIndex() == 2
          and d2.dir_edit.text() == str(LIB_DIR / "out_exp"),
          "再打开: 层级/文件名模板四段/仅评分/选片筛选/目录 恢复")
    check(d2.from_date.date() == QDate(2000, 1, 1),
          "日期范围(随上下文)不记")
    prefs.remember(lib, "export", {"mode": 0})   # 后续测试用复制模式
    d2.deleteLater()
    app.processEvents()

    # 小批量成功导出: 记目录+完成框
    d3 = ExportDialog(lib, None)
    d3.show()
    app.processEvents()
    # 「仅评分」/「选片=仅保留」已按上次记忆(d2改过), 对未标星照片会筛空,
    # 这里还原成通用口径再跑导出
    d3.rated_toggle.setChecked(False)
    d3.pick_combo.setCurrentIndex(0)
    d3._apply_quick(4)              # 全部
    d3.dir_edit.setText(str(LIB_DIR / "out_ok"))
    (LIB_DIR / "out_ok").mkdir()
    msg.text = ""
    d3._run()
    app.processEvents()
    ok_files = list((LIB_DIR / "out_ok").rglob("*.*"))
    n_small = len([x for x in ok_files])
    check(n_small >= 5 and "完成：复制" in msg.text,
          f"复制导出落盘{n_small}个且完成框说明 («{msg.text[:30]}»)")
    check(prefs.last_dir(lib, "export_dir", home) == LIB_DIR / "out_ok",
          "成功导出后记 export_dir")
    d3.deleteLater()
    app.processEvents()

    # 批间取消: 需要>200 个文件 → 造 210 张小图
    print("    (造 210 张小图测批间取消…)")
    many = []
    for i in range(210):
        p = LIB_DIR / f"m{i}.jpg"
        make_img(p, i, w=80, h=60)
        pid = lib.add_photo(str(p), f"mh{i}", p.stat().st_size,
                            p.stat().st_mtime, 80, 60, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-06-{(i % 28) + 1:02d} 10:00:00"))
        lib.add_records(pid, [{"species_code": ca, "confidence": 0.9}])
        many.append(pid)
    lib.conn.commit()
    d4 = ExportDialog(lib, None)
    d4.show()
    app.processEvents()
    d4.rated_toggle.setChecked(False)
    d4.pick_combo.setCurrentIndex(0)
    d4._apply_quick(4)
    d4.dir_edit.setText(str(LIB_DIR / "out_cancel2"))
    (LIB_DIR / "out_cancel2").mkdir(exist_ok=True)
    real_exec = exporter_mod.execute_plan
    calls = {"n": 0}

    def exec_then_cancel(chunk, action="copy", lib=None, **kwargs):
        r = real_exec(chunk, action=action)
        calls["n"] += 1
        if calls["n"] == 1 and d4._worker is not None:
            d4._worker.cancel()
        return r

    exporter_mod.execute_plan = exec_then_cancel
    msg.text = ""
    try:
        d4._run()
    finally:
        exporter_mod.execute_plan = real_exec
    app.processEvents()
    n_done = len(list((LIB_DIR / "out_cancel2").rglob("*.*")))
    check("已取消：完成 200 / 共" in msg.text,
          f"取消结果写完成数 («{msg.text.splitlines()[0] if msg.text else ''}»)")
    check(n_done == 200, f"第一批200个已复制文件保留 (实际{n_done})")
    d4.deleteLater()
    app.processEvents()

    # 出错路径(P3 收尾兜底): 第2批执行抛异常 → 界面照常收尾, 第一批保留
    real_exec2 = exporter_mod.execute_plan
    exec_state = {"n": 0}

    def exec_raise_on_second(chunk, action="copy", lib=None, **kwargs):
        exec_state["n"] += 1
        if exec_state["n"] == 2:
            raise RuntimeError("测试写入失败")
        return real_exec2(chunk, action=action)

    exporter_mod.execute_plan = exec_raise_on_second
    out_err3 = LIB_DIR / "out_err3"
    out_err3.mkdir(exist_ok=True)
    d7 = ExportDialog(lib, None)
    d7.show()
    app.processEvents()
    d7.rated_toggle.setChecked(False)
    d7.pick_combo.setCurrentIndex(0)
    d7._apply_quick(4)
    d7.dir_edit.setText(str(out_err3))
    msg.text = ""
    try:
        d7._run()
    finally:
        exporter_mod.execute_plan = real_exec2
    app.processEvents()
    n_err3 = len(list(out_err3.rglob("*.*")))
    check("导出时出错" in msg.text and "已完成 200 个文件，保留在" in msg.text,
          f"执行失败: 「导出失败」框说明错误+已完成的保留 "
          f"(«{msg.text.splitlines()[0] if msg.text else ''}»)")
    check(n_err3 == 200, f"失败批不计入, 已复制的200个保留 (实际{n_err3})")
    check(d7.go_btn.isEnabled() and not d7.cancel_btn.isVisibleTo(d7)
          and not d7.progress.isVisibleTo(d7),
          "出错后按钮恢复(开始可用, 取消/进度隐藏)")
    d7.done(QDialog.Rejected)
    d7.deleteLater()
    app.processEvents()

    # 出错 + 导出中点关闭: 收尾后对话框照常关闭(_close_after 兜底)
    def exec_raise_close_mid(chunk, action="copy", lib=None, **kwargs):
        exec_state["n"] += 1
        if exec_state["n"] == 1:
            return real_exec2(chunk, action=action)   # 第1批正常
        ping.fire.emit()     # 请主线程现在点「关闭」(本批 cancel 检查已过)
        _time.sleep(0.5)     # 留出事件处理时间, 随后本批抛错
        raise RuntimeError("测试写入失败")

    exporter_mod.execute_plan = exec_raise_close_mid
    out_err4 = LIB_DIR / "out_err4"
    out_err4.mkdir(exist_ok=True)
    d8 = ExportDialog(lib, None)
    d8.show()
    app.processEvents()
    d8.rated_toggle.setChecked(False)
    d8.pick_combo.setCurrentIndex(0)
    d8._apply_quick(4)
    d8.dir_edit.setText(str(out_err4))
    msg.text = ""

    def close_d8():
        if d8._worker is not None and d8._worker.isRunning():
            d8.done(QDialog.Rejected)       # 导出中点「关闭」

    ping.fire.connect(close_d8)
    try:
        d8._run()
    finally:
        exporter_mod.execute_plan = real_exec2
        try:
            ping.fire.disconnect(close_d8)
        except RuntimeError:
            pass
    app.processEvents()
    check(not d8.isVisible(), "导出中点关闭: 出错收尾后对话框照常关闭")
    check("导出时出错" in msg.text, "关闭+出错: 「导出失败」消息照常弹出")
    d8.deleteLater()
    app.processEvents()

    # ---------- [5] 年鉴 PDF: 选项记忆 + 临时文件/取消 ----------
    print("[5] 年鉴 PDF")
    import app.ui.yearbook_pdf as ybp
    from app.core import yearbook as YB

    class FakeOpts(QDialog):
        def __init__(self, lib_, parent=None):
            super().__init__(parent)

        def theme_key(self):
            return "dark"

        def cover_key(self):
            return "split"

        def exec(self):
            return QDialog.Accepted

    orig_opts = ybp._Options
    ybp._Options = FakeOpts
    save_path["v"] = ""
    target_pdf = LIB_DIR / "yearbook.pdf"
    save_path["v"] = str(target_pdf)
    msg.text = ""
    try:
        ybp.export_yearbook_pdf(lib, None, "2026")
    finally:
        ybp._Options = orig_opts
    app.processEvents()
    check(target_pdf.exists() and target_pdf.stat().st_size > 1000,
          "导出成功: 目标 PDF 存在(临时文件已改名)")
    check(not list(LIB_DIR.glob("*.part*")), "无 .part 临时文件残留")
    check(prefs.recall(lib, "yearbook_pdf") == {"theme": "dark",
                                                "cover": "split"},
          f"主题/封面记住 ({prefs.recall(lib, 'yearbook_pdf')})")
    check(prefs.last_dir(lib, "yearbook_pdf", home) == LIB_DIR,
          "导出成功后记 yearbook_pdf 目录")
    opts2 = ybp._Options(lib, None)
    check(opts2.theme.currentData() == "dark"
          and opts2.cover.currentData() == "split",
          "再打开选项框: 深色+分栏恢复")
    opts2.deleteLater()
    # 取消: 工作线程先取消→不写目标, 不留半截
    tmp = str(LIB_DIR / "yb.pdf.part999")
    tgt = str(LIB_DIR / "yb_never.pdf")
    from PySide6.QtCore import QTimer
    w = ybp._PdfWorker(lib, "2026", tmp, tgt, YB.LIGHT, "full")
    w.cancel()
    res = {}

    def on_done(ok, cancelled, pages, err):
        res.update(ok=ok, cancelled=cancelled)
        loop.quit()

    loop = QEventLoop()
    w.done.connect(on_done)
    w.finished.connect(loop.quit)
    w.start()
    loop.exec()
    check(res.get("cancelled") is True and res.get("ok") is False,
          "取消的年鉴导出: 工作线程报已取消")
    check(not Path(tgt).exists() and not Path(tmp).exists(),
          "取消不留半截 PDF(目标与临时文件都不存在)")

    # ---------- [6] 年鉴页: 年份/缩放档记忆 ----------
    print("[6] 年鉴页 YearbookPage")
    from app.ui.yearbook_page import YearbookPage

    page = YearbookPage(lib, None)
    page.refresh()
    check(page.year_combo.count() == 2, f"年份下拉两年 ({page.year_combo.count()})")
    page.zoom_combo.setCurrentIndex(3)          # 125%
    i25 = page.year_combo.findData("2025")
    page.year_combo.setCurrentIndex(i25)        # 触发 refresh+记忆
    app.processEvents()
    check(page._year == "2025", "切到2025年")
    page.deleteLater()
    page2 = YearbookPage(lib, None)
    page2.refresh()
    check(page2.year_combo.currentData() == "2025",
          f"再打开年鉴页: 年份=上次 ({page2.year_combo.currentData()})")
    check(page2.zoom_combo.currentIndex() == 3,
          f"再打开年鉴页: 缩放档=上次 ({page2.zoom_combo.currentIndex()})")
    page2.deleteLater()
    app.processEvents()

    # ---------- [7] 报告长图: 年份记忆 + 上次目录 ----------
    print("[7] 报告长图 YearlyReportDialog")
    from app.ui.report_dialog import YearlyReportDialog

    rd = YearlyReportDialog(lib, None)
    rd.year_combo.setCurrentIndex(rd.year_combo.findData("2025"))
    check(prefs.recall(lib, "report_poster").get("year") == "2025",
          "改选年份即记(下次打开回到它)")
    rd.deleteLater()
    rd2 = YearlyReportDialog(lib, None)
    check(rd2.year_combo.currentData() == "2025", "再打开: 年份=2025")
    save_path["v"] = str(LIB_DIR / "poster.png")
    rd2._export_image()
    check(Path(save_rec["start"]).parent == home,
          f"长图保存框首次起始=主目录回退 ({save_rec['start']})")
    check(prefs.last_dir(lib, "report_poster", home) == LIB_DIR
          and (LIB_DIR / "poster.png").exists(),
          "长图保存后记 report_poster 目录")
    save_path["v"] = ""
    rd2._export_image()
    check(Path(save_rec["start"]).parent == LIB_DIR, "长图保存框起始=上次目录")
    rd2.close()
    rd2.deleteLater()
    app.processEvents()

    # ---------- [8] 记录中心: CSV/归集 目录记忆 ----------
    print("[8] 记录中心 BirdReportDialog")
    from app.ui.birdreport_dialog import BirdReportDialog

    br = BirdReportDialog(lib, None)
    br.d1.setDate(QDate(2025, 1, 1))
    br.d2.setDate(QDate(2026, 12, 31))
    br._build()
    check(br.table.rowCount() > 0, "生成记录表有行")
    save_path["v"] = str(LIB_DIR / "rep.csv")
    br._export_csv()
    check(Path(save_rec["start"]).parent == home / "Documents",
          f"CSV 保存框首次起始=文档目录 ({save_rec['start']})")
    check((LIB_DIR / "rep.csv").exists()
          and prefs.last_dir(lib, "birdreport_csv", home) == LIB_DIR,
          "CSV 导出后记 birdreport_csv 目录")
    save_path["v"] = ""
    br._export_csv()
    check(Path(save_rec["start"]).parent == LIB_DIR, "CSV 保存框起始=上次目录")
    dir_ret_v["v"] = str(LIB_DIR / "best")
    (LIB_DIR / "best").mkdir()
    br._collect_photos()
    check(Path(dir_rec["start"]) == home / "Pictures",
          f"归集框首次起始=图片目录 ({dir_rec['start']})")
    check(prefs.last_dir(lib, "birdreport_best", home) == LIB_DIR / "best",
          "归集后记 birdreport_best 目录")
    check(len(list((LIB_DIR / "best").glob("*.jpg"))) >= 1,
          "最美照已复制")
    dir_ret_v["v"] = ""
    br._collect_photos()
    check(Path(dir_rec["start"]) == LIB_DIR / "best",
          "归集框起始=上次目录")
    br.close()
    br.deleteLater()
    app.processEvents()

    # ---------- [9] 画册 PDF: 上次目录 ----------
    print("[9] 画册 collection_pdf")
    from app.ui.collection_pdf import export_collection_pdf

    cid = lib.collection_create("测试集")
    lib.collection_set_photos(cid, pids_a + [pid_b, pid_c])
    save_path["v"] = str(LIB_DIR / "album.pdf")
    export_collection_pdf(lib, None, cid)
    check(Path(save_rec["start"]).parent == home,
          f"画册保存框首次起始=主目录回退 ({save_rec['start']})")
    check((LIB_DIR / "album.pdf").exists()
          and prefs.last_dir(lib, "collection_pdf", home) == LIB_DIR,
          "画册导出后记 collection_pdf 目录")
    save_path["v"] = ""
    export_collection_pdf(lib, None, cid)
    check(Path(save_rec["start"]).parent == LIB_DIR, "画册保存框起始=上次目录")

    # ---------- [10] 挂载鸟点: 间隔记忆(仅用户手选才记) ----------
    print("[10] 挂载鸟点 BatchSpotDialog 间隔")
    import app.ui.spot_dialog as sd

    sp_ids = []
    for i, dt in enumerate(("2026-07-01 10:00:00", "2026-07-01 10:05:00",
                            "2026-07-02 09:00:00")):
        p = LIB_DIR / f"sp{i}.jpg"
        make_img(p, 100 + i, w=80, h=60)
        pid = lib.add_photo(str(p), f"sph{i}", p.stat().st_size,
                            p.stat().st_mtime, 80, 60, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, dt))
        sp_ids.append(pid)
    lib.conn.commit()
    dlg = sd.BatchSpotDialog(lib, None, sp_ids)
    check(hasattr(dlg, "gap_combo")
          and dlg.gap_combo.currentIndex() == 2,
          "没记过: 间隔默认60分钟")
    dlg.gap_combo.setCurrentIndex(4)        # 按天(程序切换)
    dlg.gap_combo.activated.emit(4)         # 用户手选才落库
    dlg.reject()
    dlg.deleteLater()
    app.processEvents()
    dlg2 = sd.BatchSpotDialog(lib, None, sp_ids)
    check(dlg2.gap_combo.currentIndex() == 4, "再打开: 间隔=上次的「按天」")
    dlg2.gap_combo.setCurrentIndex(0)       # 程序切换不落库
    dlg2.reject()
    dlg2.deleteLater()
    app.processEvents()
    dlg3 = sd.BatchSpotDialog(lib, None, sp_ids)
    check(dlg3.gap_combo.currentIndex() == 4,
          "程序切换间隔不落库(仍是上次手选的按天)")
    dlg3.reject()
    dlg3.deleteLater()
    app.processEvents()

    # ---------- [11] 工具菜单三组 + 静态站目录记忆 ----------
    print("[11] 工具菜单分组 / 静态站目录")
    from app.ui.timeline.actions import ActionsMixin

    class _Host(QWidget, ActionsMixin):
        worker = None

        def __init__(self, lib_):
            QWidget.__init__(self)
            self.lib = lib_
            self.win = None

    host = _Host(lib)
    btn = host._build_tools_button()
    m = btn.menu()
    acts = m.actions()
    items = [(a.isSeparator(), a.text()) for a in acts]
    seq = [txt for sep, txt in items if not sep]
    # WP-P 六项的相对顺序(其他 WP 可能往各组里加新项, 用"子序列"断言)
    mine = ["导出…", "记录中心…", "静态站…", "同步到云端…", "查重取舍…",
            "从照片文件读取星级…"]
    pos = [seq.index(x) if x in seq else -1 for x in mine]
    check(all(p >= 0 for p in pos)
          and pos == sorted(pos) and len(set(pos)) == len(pos),
          f"六项都在且相对顺序=导出/发布/整理 ({[seq[i] for i in sorted(pos)]})")
    secs = [txt for sep, txt in items if sep]
    check(secs == ["导出", "发布", "整理"], f"QMenu.addSection 组名 ({secs})")
    # 组名在各自组项之前
    sep_pos = [i for i, (sep, _t) in enumerate(items) if sep]
    check(len(sep_pos) == 3
          and sep_pos[0] < items.index((False, "导出…"))
          and sep_pos[1] < items.index((False, "同步到云端…"))
          and sep_pos[2] < items.index((False, "查重取舍…")),
          "组名位置: 导出组在前/发布组在前/整理组在前")
    check(all(a.toolTip() for a in m.actions() if not a.isSeparator()),
          "各项提示文字保持非空(槽与提示不变)")
    import app.core.static_site as ss_mod

    orig_build = ss_mod.build_site
    ss_mod.build_site = lambda lib_, dest: {"species": 1, "thumb": 1,
                                            "dest": str(dest)}
    try:
        (LIB_DIR / "site").mkdir(exist_ok=True)
        dir_ret_v["v"] = str(LIB_DIR / "site")
        host._open_site()
        check(Path(dir_rec["start"]) == home / "Pictures",
              f"站点输出框首次起始=图片目录 ({dir_rec['start']})")
        check(prefs.last_dir(lib, "static_site", home) == LIB_DIR / "site",
              "选完记 static_site 目录")
        dir_ret_v["v"] = ""
        host._open_site()
        check(Path(dir_rec["start"]) == LIB_DIR / "site",
              "站点输出框起始=上次目录")
    finally:
        ss_mod.build_site = orig_build

    # ---------- [11b] 导入页: 导入方式/鸟点选择记忆(WP-P推给WP-T补做) ----------
    print("[11b] 导入页: 导入方式/鸟点选择记忆")
    import time
    from app.ui.import_page import ImportPage

    # 没记过: 默认段位+默认鸟点项(与改造前一致); 且构造页面本身不写记忆
    # (防"一打开页面就把默认值写进记忆")
    pg = ImportPage(lib, PROJ / "assets", None)
    check(pg.mode_seg.currentIndex() == 0,
          "没记过: 导入方式=默认「引用原位置」")
    check(pg.spot_combo.currentData() == pg.AUTO,
          "没记过: 鸟点=默认「自动按GPS」")
    check(prefs.recall(lib, "import_page") == {},
          "构造导入页不写记忆(默认值不落库)")
    # 用户动作模拟: 点「复制到新位置」段(buttons.click=真实点击链路, 触发
    # changed 落库; setCurrent 不发 changed 不能用), 下拉手选鸟点后补发
    # activated(只在用户手选时发, 照 spot_dialog 间隔同款桩)
    sid_imp = lib.create_spot("导入记忆点")
    pg.refresh()
    si = pg.spot_combo.findData(sid_imp)
    check(si >= 0, "新鸟点出现在下拉里")
    pg.mode_seg.buttons[1].click()
    pg.spot_combo.setCurrentIndex(si)
    pg.spot_combo.activated.emit(si)
    got = prefs.recall(lib, "import_page")
    check(got.get("mode") == "copy" and got.get("spot") == sid_imp,
          f"手选即记: 方式键=copy + 鸟点id ({got})")
    pg.deleteLater()
    app.processEvents()
    # 重新构造: 段位与鸟点都恢复
    pg2 = ImportPage(lib, PROJ / "assets", None)
    check(pg2.mode_seg.currentIndex() == 1
          and pg2.spot_combo.currentData() == sid_imp,
          "再构造: 方式=「复制」、鸟点=上次手选的鸟点")
    # 程序赋值(setCurrentIndex 不发 activated)不落库
    pg2.spot_combo.setCurrentIndex(pg2.spot_combo.findData(pg2.NONE))
    pg2.deleteLater()
    app.processEvents()
    pg3 = ImportPage(lib, PROJ / "assets", None)
    check(pg3.spot_combo.currentData() == sid_imp,
          "程序赋值不落库(仍是上次手选的鸟点)")
    pg3.deleteLater()
    app.processEvents()
    # 记忆里的鸟点从库里删掉 → 回落默认项「自动按GPS」, 不抛异常;
    # 方式记忆不受影响; 拖拽/设源这类程序流程不把记忆改坏
    lib.delete_spot(sid_imp)
    pg4 = ImportPage(lib, PROJ / "assets", None)
    check(pg4.spot_combo.currentData() == pg4.AUTO,
          "记忆的鸟点已删→回落「自动按GPS」且不抛异常")
    check(pg4.mode_seg.currentIndex() == 1, "方式记忆不受鸟点删除影响")
    drop_img = LIB_DIR / "drop_imp.jpg"
    make_img(drop_img, 900)
    pg4.accept_dropped_paths([str(drop_img)])
    t0 = time.time()
    while pg4.preview_thread is not None \
            and pg4.preview_thread.isRunning() and time.time() - t0 < 30:
        app.processEvents()
        time.sleep(0.02)
    got = prefs.recall(lib, "import_page")
    check(got.get("mode") == "copy" and got.get("spot") == sid_imp,
          f"拖拽设源不碰记忆 (mode={got.get('mode')}, "
          f"spot={got.get('spot')})")
    pg4.deleteLater()
    app.processEvents()

    # ---------- [12] 静态检查 ----------
    print("[12] 静态检查")
    import subprocess
    for script in ("tools/check_i18n_static.py", "tools/check_undef_names.py",
                   "tools/check_dead_code.py"):
        r = subprocess.run([sys.executable, "-X", "utf8", str(PROJ / script)],
                           capture_output=True, cwd=str(PROJ))
        out = ((r.stdout or b"").decode("utf-8", "replace")
               + (r.stderr or b"").decode("utf-8", "replace")).strip()
        print(out if out else f"({script}: 无输出)")
        check(r.returncode == 0, f"{script} 退出码={r.returncode}")

    restore_stubs()
    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.conn.close()


if __name__ == "__main__":
    main()
