# -*- coding: utf-8 -*-
"""P0-1 / P0-2 复现证据脚本（真实操作链版，用 Qt 信号/鼠标/键盘事件，不用内部状态赋值）。

P0-2: 时间树「按日分组」后全选/批量作用全库。
P0-1: 时间线点缩略图开查看器，翻页列表按 ORDER BY id 走全库、丢筛选。
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
os.environ.setdefault("QT_SCALE_FACTOR", "1.0")

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QTreeWidgetItemIterator

QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)


def build_lib():
    from app.db import Library
    from app.core.importer import import_files
    src = PROJ / "data" / "ux_audit_src"
    if src.exists():
        shutil.rmtree(src)
    src.mkdir()
    names = ["Alcedo_atthis", "Anas_platyrhynchos", "Ardea_cinerea",
             "Cyanistes_caeruleus", "Passer_montanus", "Upupa_epops"]
    for n in names:
        base = Image.open(PROJ / "data" / "test_images" / f"{n}.jpg").copy()
        px = base.load()
        for i in range(4):
            px[0, 0] = ((i * 37) % 256, (i * 91) % 256, (i * 151) % 256)
            base.save(src / f"{n}_{i}.jpg", quality=92)
    libdir = PROJ / "data" / "ux_audit_lib"
    if libdir.exists():
        shutil.rmtree(libdir)
    lib = Library(libdir)
    lib.fill_species()
    import_files(lib, sorted(src.glob("*.jpg")), mode="ref", dest_root=None,
                 region_id="CN")
    ids = [r["id"] for r in lib.conn.execute(
        "SELECT id FROM photos ORDER BY id")]
    # 前 12 张 = 2026-12-01，后 12 张 = 2026-12-15（两个不同的「日」）
    for i, pid in enumerate(ids):
        d = "2026-12-01 10:00:00" if i < 12 else "2026-12-15 10:00:00"
        lib.conn.execute(
            "UPDATE exif SET dt_original=? WHERE photo_id=?", (d, pid))
    # 每 3 张打 4★（用于 P0-1 的筛选复现）
    for i, pid in enumerate(ids):
        if i % 3 == 0:
            lib.set_rating([pid], 4)
    lib.conn.commit()
    return lib


def photo_rating(lib, pid):
    return lib.conn.execute(
        "SELECT rating FROM photos WHERE id=?", (pid,)).fetchone()[0]


def main():
    from app import theme
    theme.apply_theme(QApplication.instance(), "light")
    lib = build_lib()
    from app.ui.main_window import MainWindow
    win = MainWindow(lib, PROJ / "assets")
    win.resize(1280, 840)
    win.show()
    QApplication.processEvents()
    win.switch_to("timeline")
    QApplication.processEvents(); QApplication.processEvents()
    page = win.pages["timeline"]
    from PySide6.QtTest import QTest
    ev = PROJ / "data" / "ui_shots" / "p0_evidence"
    ev.mkdir(parents=True, exist_ok=True)

    total = lib.photo_count()
    print(f"【P0-2 复现】库照片总数 total = {total}")

    # 1) 真实点击左侧时间树的「1日 · …」日节点（走 itemClicked→_on_tree_click）
    day_item = None
    it = QTreeWidgetItemIterator(page.tree_nav)
    while it.value():
        if it.value().text(0).startswith("1日"):
            day_item = it.value()
            break
        it += 1
    assert day_item is not None, "找不到「1日」节点"
    page.tree_nav.itemClicked.emit(day_item, 0)
    QApplication.processEvents(); QApplication.processEvents()
    print(f"  点击「{day_item.text(0)}」后 _group_day = {page._group_day}")
    day1 = lib.conn.execute(
        "SELECT COUNT(*) FROM photos p LEFT JOIN exif e ON e.photo_id=p.id "
        "WHERE substr(COALESCE(e.dt_original,p.added_at),1,10)='2026-12-01'"
    ).fetchone()[0]
    # 当前渲染的 data 里实际照片数（日聚焦后应只含当天）
    n_rendered = sum(len(v) for v in (page._data or {}).values()) \
        if hasattr(page, "_data") else -1
    print(f"  日聚焦后屏幕上应显示 {day1} 张（渲染集 {n_rendered} 张）")

    # 2) 真实点击「选择」进入选择模式，再点「全选」
    select_btn = getattr(page, "select_btn", None)
    if select_btn is not None and select_btn.isVisible():
        QTest.mouseClick(select_btn, Qt.MouseButton.LeftButton)
        QApplication.processEvents()
    QTest.mouseClick(page.all_btn, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    sel = len(page._selected)
    print(f"  真实点击「全选」后 selected = {sel} 张（应等于当天 {day1}，实际 {sel}）")
    print(f"  => P0-2 复现结果：{'复现（全选作用全库）' if sel == total else '未复现'}")
    win.grab().save(str(ev / "p0_2_day_focus_select_all.png"))
    print("  截图已存 p0_2_day_focus_select_all.png")

    # 退出选择模式（清空选区、回普通浏览），否则点缩略图是「选择」而非「打开」
    cancel_btn = getattr(page, "cancel_sel_btn", None)
    if cancel_btn is not None and cancel_btn.isVisible():
        QTest.mouseClick(cancel_btn, Qt.MouseButton.LeftButton)
    else:
        page._cancel_select()
    QApplication.processEvents(); QApplication.processEvents()

    # ---- P0-1 ----
    page.set_filters(rating_min=4)
    QApplication.processEvents(); QApplication.processEvents()
    vis = page._visible_order
    print(f"【P0-1 复现】星级≥4★ 筛选后可见 vis = {len(vis)} 张")
    win.grab().save(str(ev / "p0_1_rating_filter.png"))
    print("  截图已存 p0_1_rating_filter.png（筛选后网格）")

    # 真实点击第一张可见缩略图打开查看器（走 mousePressEvent→_on_item_click→_open）
    # 网格虚拟化：不一定按 _visible_order[0] 建了 item，故在 _grid_items 里找任一属于筛选集的项
    vis_set = set(vis)
    first_item = None
    for pid, it in page._grid_items.items():
        if pid in vis_set and it.isVisible():
            first_item = it
            first_pid = pid
            break
    if first_item is None:
        print(f"  未找到可见缩略图（grid_items={len(page._grid_items)} 项），"
              f"跳过 P0-1 查看器验证")
        win.close(); win.deleteLater(); return
    QTest.mouseClick(first_item, Qt.MouseButton.LeftButton)
    QApplication.processEvents(); QApplication.processEvents()

    from app.ui.viewer import PhotoViewer
    viewers = [w for w in QApplication.topLevelWidgets()
               if isinstance(w, PhotoViewer) and w.isVisible()]
    if not viewers:
        print("  未找到打开的查看器")
        win.close(); win.deleteLater(); return
    v = viewers[0]
    nav = list(v.ids)
    before_pid = v.ids[v.index]
    print(f"  查看器翻页列表长度 = {len(nav)} 张（应等于可见 {len(vis)}，实际 {len(nav)}）")
    print(f"  当前第 1 张 photo_id={before_pid}，星级={photo_rating(lib, before_pid)}")

    # 真实按 → 翻下一张
    QTest.keyClick(v, Qt.Key.Key_Right)
    QApplication.processEvents(); QApplication.processEvents()
    after_pid = v.ids[v.index]
    print(f"  按 → 后 photo_id={after_pid}，星级={photo_rating(lib, after_pid)}")
    in_filter = after_pid in vis
    print(f"  => P0-1 复现结果："
          f"{'复现（翻到筛选外照片）' if not in_filter else '未复现'} "
          f"（下一张星级 {photo_rating(lib, after_pid)} 不在 ≥4★ 筛选内）")

    win.close(); win.deleteLater()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    main()
    app.quit()
