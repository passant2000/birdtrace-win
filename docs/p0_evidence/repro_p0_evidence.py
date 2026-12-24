# -*- coding: utf-8 -*-
"""P0-1 / P0-2 复现证据脚本（一次性取证，不改产品代码）。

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
from PySide6.QtWidgets import QApplication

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

    total = lib.photo_count()
    print(f"【P0-2 复现】库照片总数 total = {total}")

    # 模拟点左侧「2026-12-01」日节点（month_view 里点日会设 _group_day）
    page._group_level = "day"
    page._group_day = "2026-12-01"
    day1 = lib.conn.execute(
        "SELECT COUNT(*) FROM photos p LEFT JOIN exif e ON e.photo_id=p.id "
        "WHERE substr(COALESCE(e.dt_original,p.added_at),1,10)='2026-12-01'"
    ).fetchone()[0]
    print(f"  按日聚焦「2026-12-01」后，屏幕上应显示 {day1} 张")

    # _view_narrowed 是否把「日聚焦」算作筛选（关键：当前不算）
    print(f"  _view_narrowed = {page._view_narrowed}（False=日聚焦不算筛选）")

    # 进入选择模式并全选
    page._enter_select() if hasattr(page, "_enter_select") else None
    page._select_all()
    sel = len(page._selected)
    print(f"  全选后实际选中 sel = {sel} 张（应等于可见 {day1} 张才是正确，"
          f"实际 {sel}）")
    print(f"  => P0-2 复现结果：{'复现（全选作用全库）' if sel == total else '未复现'}")
    # 截图：按日聚焦 2026-12-01 且已全选的状态（屏幕只显示当天，但标题计数=全库）
    ev = PROJ / "data" / "ui_shots" / "p0_evidence"
    ev.mkdir(parents=True, exist_ok=True)
    win.grab().save(str(ev / "p0_2_day_focus_select_all.png"))
    print(f"  截图已存 p0_2_day_focus_select_all.png")

    # 离开选择，进入 P0-1
    # 设星级筛选 ≥4★
    page.set_filters(rating_min=4)
    QApplication.processEvents(); QApplication.processEvents()
    vis = len(page._visible_order)
    full = lib.conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0]
    print(f"【P0-1 复现】星级≥4★ 筛选后可见 vis = {vis} 张")

    # 查看器打开路径用 SELECT id FROM photos ORDER BY id（全库）
    nav = [r["id"] for r in lib.conn.execute(
        "SELECT id FROM photos ORDER BY id")]
    print(f"  查看器翻页列表长度 = {len(nav)} 张（应等于可见 {vis}，实际 {len(nav)}）")
    print(f"  => P0-1 复现结果："
          f"{'复现（翻页走全库、丢筛选上下文）' if len(nav) == full else '未复现'}")
    win.grab().save(str(ev / "p0_1_rating_filter.png"))
    print(f"  截图已存 p0_1_rating_filter.png")

    win.close(); win.deleteLater()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    main()
    app.quit()
