# -*- coding: utf-8 -*-
"""P1-9(阶段3) 验证: 时间线「查重取舍」继承当前范围。

· 从时间树点某月 → 查重窗口范围=该月(不是全库);
· 复用已开查重窗口 → set_date_range 更新范围并重扫;
· 有生效筛选(鸟种胶囊)/某月+鸟种筛选 → 范围=当前可见集的最早~最晚日期,
  且窗口内标明「当前范围」。

夹具: 临时库 data/_dup_scope_test, 结束删除。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_dup_scope.py
"""
from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_dup_scope_test"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def make_img(path: Path, color: tuple, seed: int):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), color)
    d = ImageDraw.Draw(im)
    d.ellipse([20 + seed * 10, 40, 160 + seed * 10, 200],
              fill=(240, 220, 160))
    im.save(path, "JPEG")


def build_fixture(lib, media):
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    codes = [r["code"] for r in
             lib.conn.execute("SELECT code FROM species ORDER BY code LIMIT 3")]
    code_a, code_b, code_c = codes

    pids = {}

    def add(key, dt, code, src_img=None):
        p = LIB_DIR / f"{key}.jpg"
        if src_img is not None:
            shutil.copy(src_img, p)
        else:
            seed = len(pids)
            make_img(p, (60 + seed * 19 % 120, 90 + seed * 11 % 100, 130),
                     seed)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)", (pid, dt))
        lib.add_records(pid, [{"species_code": code, "confidence": 0.9}])
        pids[key] = pid
        return pid

    add("feb_c", "2026-02-01 09:00:00", code_c)
    add("mar_b", "2026-03-05 09:00:00", code_b)
    may_src = LIB_DIR / "_may_dup.jpg"
    make_img(may_src, (180, 100, 70), 30)
    add("may_dup1", "2026-05-02 09:00:00", code_a, may_src)
    add("may_dup2", "2026-05-02 09:00:01", code_a, may_src)
    may_src.unlink()
    add("may_a1", "2026-05-10 09:00:00", code_a)
    add("may_b1", "2026-05-20 09:00:00", code_b)
    add("jul_a1", "2026-07-15 09:00:00", code_a)
    jul_src = LIB_DIR / "_jul_dup.jpg"
    make_img(jul_src, (80, 170, 110), 40)
    add("jul_dup1", "2026-07-20 09:00:00", code_b, jul_src)
    add("jul_dup2", "2026-07-20 09:00:01", code_b, jul_src)
    jul_src.unlink()
    add("aug_c", "2026-08-01 09:00:00", code_c)
    lib.conn.commit()
    return bid, pids, code_a, code_b, code_c


def wait_scan(dlg, timeout=20.0):
    t0 = time.time()
    from PySide6.QtTest import QTest
    while dlg._scanning and time.time() - t0 < timeout:
        QTest.qWait(20)
    QTest.qWait(30)
    return not dlg._scanning


def close_dialog(dlg, reg):
    from PySide6.QtTest import QTest
    if dlg is not None:
        dlg.close()
    QTest.qWait(80)
    for _ in range(5):
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()


def main():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (QApplication, QTreeWidgetItemIterator,
                                   QWidget)
    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    from app import theme, i18n
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    LIB_DIR.mkdir(parents=True)

    from app.db import Library
    import app.media as media
    from app.ui.timeline import TimelinePage
    from app.ui.window_registry import get_window_registry

    lib = Library(LIB_DIR)
    bid, pids, code_a, code_b, code_c = build_fixture(lib, media)

    class Win(QWidget):
        library_changed = Signal()
        pages = {}

        def switch_to(self, key):
            pass

    win = Win()
    page = TimelinePage(lib, win)
    page.resize(1200, 800)
    page.show()
    app.processEvents()
    page.refresh(force=True)
    app.processEvents()

    reg = get_window_registry()
    reg.close_all()

    def tree_item(key):
        it = QTreeWidgetItemIterator(page.tree_nav)
        while it.value() is not None:
            if it.value().data(0, Qt.UserRole) == key:
                return it.value()
            it += 1
        return None

    print("[1] 从某月节点点「查重取舍」: 范围=该月(不是全库)")
    item_may = tree_item("2026-05")
    check(item_may is not None, "时间树有 2026-05 月节点")
    if item_may is not None:
        page._on_tree_click(item_may, 0)
        for _ in range(5):
            app.processEvents()
    check(page._chips_key == "2026-05", f"树节点已选中 (得 {page._chips_key})")
    # 先确认库级范围是全库(2月~8月), 用于对照
    probe_bounds = None
    page._open_dups()
    for _ in range(5):
        app.processEvents()
    dlg = reg.get("dupcull")
    check(dlg is not None, "查重窗口已打开")
    if dlg is not None:
        check(wait_scan(dlg), "查重扫描完成")
        lo, hi = dlg._library_date_bounds()
        probe_bounds = (lo.toString("yyyy-MM-dd"), hi.toString("yyyy-MM-dd"))
        check(probe_bounds == ("2026-02-01", "2026-08-01"),
              f"库级日期边界 (得 {probe_bounds})")
        check(dlg._date_range() == ("2026-05-01", "2026-05-31"),
              f"窗口日期范围=2026-05 (得 {dlg._date_range()})")
        sc = (dlg._res or {}).get("scope") or {}
        check(sc.get("enabled") is True
              and sc.get("date_from") == "2026-05-01"
              and sc.get("date_to") == "2026-05-31",
              f"扫描 scope=2026-05 (得 {sc.get('date_from')}~{sc.get('date_to')})")
        check(sc.get("op_count") == 4,
              f"操作范围=5月4张 (得 {sc.get('op_count')})")
        ex_ids = {int(p) for g in ((dlg._res or {}).get("exact") or [])
                  for p in g}
        may_pair = {pids["may_dup1"], pids["may_dup2"]}
        jul_pair = {pids["jul_dup1"], pids["jul_dup2"]}
        check(ex_ids == may_pair,
              f"完全相同组只含5月对, 不含7月对 (得 {ex_ids})")
        check(not (ex_ids & jul_pair), "7月重复组未进入扫描结果")
        lab = dlg.range_src_lab
        check(lab.isVisible() and "当前范围" in lab.text()
              and "2026-05-01" in lab.text(),
              f"窗口标明当前范围: {lab.text()!r}")
        check("2026-05-01" in dlg.scope_lab.text(),
              f"操作范围说明含日期: {dlg.scope_lab.text()[:60]!r}")

        print("[2] 复用已开窗口: 换到某月 → set_date_range 更新并重扫")
        item_jul = tree_item("2026-07")
        check(item_jul is not None, "时间树有 2026-07 月节点")
        if item_jul is not None:
            page._on_tree_click(item_jul, 0)
            for _ in range(5):
                app.processEvents()
        page._open_dups()
        for _ in range(5):
            app.processEvents()
        dlg2 = reg.get("dupcull")
        check(dlg2 is dlg, "复用同一窗口实例")
        check(wait_scan(dlg), "复用窗口重扫完成")
        check(dlg._date_range() == ("2026-07-01", "2026-07-31"),
              f"复用窗口范围更新为 2026-07 (得 {dlg._date_range()})")
        sc2 = (dlg._res or {}).get("scope") or {}
        check(sc2.get("date_from") == "2026-07-01"
              and sc2.get("date_to") == "2026-07-31",
              f"重扫 scope=2026-07 (得 {sc2.get('date_from')}~{sc2.get('date_to')})")
        ex2 = {int(p) for g in ((dlg._res or {}).get("exact") or [])
               for p in g}
        check(ex2 == jul_pair,
              f"重扫后完全相同组只含7月对 (得 {ex2})")
        lab2 = dlg.range_src_lab
        check(lab2.isVisible() and "2026-07-01" in lab2.text(),
              f"当前范围标签随新范围更新: {lab2.text()!r}")
        close_dialog(dlg, reg)

    print("[3] 鸟种筛选(无树节点): 范围=当前可见集最早~最晚日期, 非全库")
    page._chips_key = None
    page.refresh(force=True)
    for _ in range(5):
        app.processEvents()
    page._pick_species(code_a)
    for _ in range(5):
        app.processEvents()
    vis_dates = sorted(
        page._iso_dates[p] for p in page._visible_ids
        if p in page._iso_dates and page._iso_dates[p])
    check(vis_dates == ["2026-05-02", "2026-05-02", "2026-05-10",
                        "2026-07-15"],
          f"鸟种筛选可见集日期 (得 {vis_dates})")
    want_vis = (vis_dates[0], vis_dates[-1])
    page._open_dups()
    for _ in range(5):
        app.processEvents()
    dlg = reg.get("dupcull")
    check(dlg is not None, "鸟种筛选后查重窗口已打开")
    if dlg is not None:
        check(wait_scan(dlg), "鸟种筛选查重扫描完成")
        check(dlg._date_range() == want_vis,
              f"窗口范围=可见集日期 {want_vis} (得 {dlg._date_range()})")
        sc3 = (dlg._res or {}).get("scope") or {}
        check(sc3.get("date_from") == want_vis[0]
              and sc3.get("date_to") == want_vis[1],
              f"扫描 scope=可见集日期 (得 {sc3.get('date_from')}~{sc3.get('date_to')})")
        check(dlg._date_range() != probe_bounds,
              f"不是全库 {probe_bounds} (得 {dlg._date_range()})")
        lab3 = dlg.range_src_lab
        check(lab3.isVisible() and "当前范围" in lab3.text()
              and want_vis[0] in lab3.text(),
              f"窗口标明当前范围: {lab3.text()!r}")
        close_dialog(dlg, reg)

    print("[4] 月节点 + 鸟种筛选: 取交集(当月内该鸟种最早~最晚)")
    item_may = tree_item("2026-05")
    if item_may is not None:
        page._on_tree_click(item_may, 0)
        for _ in range(5):
            app.processEvents()
    # 上一段已选中 code_a(鸟种筛选仍生效); 若某路径清掉了则重新选上
    if page._tl_sp != code_a:
        page._pick_species(code_a)
    for _ in range(5):
        app.processEvents()
    check(page._tl_sp == code_a and page._chips_key == "2026-05",
          f"范围=2026-05 + 鸟种A (得 {page._chips_key}, {page._tl_sp})")
    page._open_dups()
    for _ in range(5):
        app.processEvents()
    dlg = reg.get("dupcull")
    check(dlg is not None, "月+鸟种筛选后查重窗口已打开")
    if dlg is not None:
        check(wait_scan(dlg), "月+鸟种查重扫描完成")
        check(dlg._date_range() == ("2026-05-02", "2026-05-10"),
              f"窗口范围=2026-05-02~2026-05-10 (得 {dlg._date_range()})")
        sc4 = (dlg._res or {}).get("scope") or {}
        check(sc4.get("date_from") == "2026-05-02"
              and sc4.get("date_to") == "2026-05-10",
              f"扫描 scope=交集 (得 {sc4.get('date_from')}~{sc4.get('date_to')})")
        check(sc4.get("op_count") == 3,
              f"操作范围=5月内该鸟种3张 (得 {sc4.get('op_count')})")
        close_dialog(dlg, reg)

    reg.close_all()
    page.close()
    win.close()
    app.processEvents()
    try:
        lib.conn.close()
    except Exception:
        pass
    shutil.rmtree(LIB_DIR, ignore_errors=True)
    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
