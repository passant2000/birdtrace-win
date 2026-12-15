# -*- coding: utf-8 -*-
"""足迹Tab改版(2026-12-11)布局验证: 两栏上下铺满+地图不留白+滚轮分工。
造临时库(2省级地区各有照片 + 8个带照鸟点, 列表要能滚), 生涯页足迹Tab在
三个常见窗口尺寸下断言: 整页无滚动条 / 地图控件≈自然比例(无大留白) /
两栏同顶同底 / 大窗口地图>430随窗口变大 / 地图滚轮=缩放而列表滚轮=列表滚
/ 点省份筛选仍有效。
offscreen 跑, 不跑模型, 约10秒。夹具目录 data/_footprint_check, 只读
test_images, 绝不碰真实库。"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QPoint, QPointF, QEvent, Qt
    from PySide6.QtGui import QMouseEvent, QWheelEvent
    from PySide6.QtWidgets import QApplication, QFrame
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts,
                              True)
    app = QApplication(sys.argv)
    from app import theme, i18n
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    D = PROJ / "data/_footprint_check"
    if D.exists():
        shutil.rmtree(D)
    D.mkdir(parents=True)
    from app.db import Library
    import app.media as media
    lib = Library(D)
    lib.fill_species()

    # ---------- 测试数据: 北京/上海两省各5张带EXIF照片, 8个带照鸟点 ----------
    lib.conn.execute("INSERT INTO batches(mode, dest, region_id, count) "
                     "VALUES('copy',?, 'CN-BJ', 5)", (str(D / "src_bj"),))
    lib.conn.execute("INSERT INTO batches(mode, dest, region_id, count) "
                     "VALUES('copy',?, 'CN-SH', 5)", (str(D / "src_sh"),))
    batches = lib.conn.execute(
        "SELECT id FROM batches ORDER BY id").fetchall()
    codes = [r["code"] for r in
             lib.conn.execute("SELECT code FROM species LIMIT 10").fetchall()]
    assert len(codes) == 10, "species 表应有足够种码"
    IMGS = ["Alcedo_atthis.jpg", "Anas_platyrhynchos.jpg",
            "Ardea_cinerea.jpg", "Cyanistes_caeruleus.jpg",
            "Passer_montanus.jpg", "Upupa_epops.jpg"]
    pids = []
    for i in range(10):
        p = D / f"b{i}.jpg"
        shutil.copy(PROJ / "data/test_images" / IMGS[i % len(IMGS)], p)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 0, 0,
                            batches[0 if i < 5 else 1]["id"])
        lib.conn.execute("INSERT INTO exif(photo_id, dt_original) "
                         "VALUES(?,?)",
                         (pid, f"2026-{i % 12 + 1:02d}-15 08:00"))
        lib.conn.execute("INSERT INTO records(photo_id, species_code, rank,"
                         " confidence, source) VALUES(?,?,1,0.9,'detect')",
                         (pid, codes[i]))
        pids.append(pid)
    sids = [lib.create_spot(f"鸟点{i + 1}", 30.0 + i, 110.0 + i,
                            city="北京市" if i < 4 else "上海市")
            for i in range(8)]
    for i, sid in enumerate(sids):      # 前4点=北京照片, 后4点=上海照片
        lib.set_photos_spot([pids[i if i < 4 else i + 1]], sid)
    lib.conn.commit()

    # ---------- 页面: 直达足迹Tab ----------
    from app.ui.china_map_widget import _CW, _CH
    from app.ui.life_page import LifePage
    page = LifePage(lib, None)
    page.show()
    page.seg.setCurrent(2)
    page._tab_changed(2)
    for _ in range(8):
        app.processEvents()

    def cards() -> int:
        return len([w for w in page._fp_host.findChildren(QFrame)
                    if w.objectName() == "Card"])

    # [1][2][3] 三个常见窗口尺寸: 无滚动条 / 地图无留白 / 两栏同顶同底
    print("[1][2][3] 三尺寸布局")
    for tag, (w, h) in enumerate(((1090, 560), (1260, 620), (1500, 860)), 1):
        page.resize(w, h)
        for _ in range(12):
            app.processEvents()
        page._fp_relayout()
        for _ in range(12):
            app.processEvents()
        sc = page.tabs[2]
        vmax = sc.verticalScrollBar().maximum()
        hmax = sc.horizontalScrollBar().maximum()
        m = page._fp_map
        mw, mh = m.width(), m.height()
        s = min(mw / _CW, mh / _CH) * 0.96
        lh, rh = page._fp_lhost.geometry(), page._fp_rhost.geometry()
        print(f"  [{tag}] page={w}x{h} "
              f"vp={sc.viewport().width()}x{sc.viewport().height()} "
              f"host={page._fp_cols.width()}x{page._fp_cols.height()} "
              f"map={mw}x{mh} vmax={vmax} hmax={hmax}", flush=True)
        check(vmax == 0 and hmax == 0,
              f"[{tag}.1] 整页无滚动条 (v={vmax} h={hmax})")
        check(_CW * s >= 0.93 * mw and _CH * s >= 0.93 * mh,
              f"[{tag}.2] 地图≈自然比例无留白 "
              f"(宽{_CW * s:.0f}/{mw} 高{_CH * s:.0f}/{mh})")
        check(abs(lh.top() - rh.top()) <= 1
              and abs(lh.bottom() - rh.bottom()) <= 1,
              f"[{tag}.3] 两栏同顶同底 "
              f"(左{lh.top()}-{lh.bottom()} 右{rh.top()}-{rh.bottom()})")

    # [4] 大窗口下地图随窗口变大
    check(page._fp_map.height() > 430,
          f"[4] (1500,860) 地图高 {page._fp_map.height()} > 430")

    # [5] 滚轮分工: 地图上滚=缩放(页面不滚), 列表上滚=只滚列表
    print("[5] 滚轮分工")
    m = page._fp_map
    c = QPointF(m.width() / 2, m.height() / 2)
    ev = QWheelEvent(c, c, QPoint(0, 0), QPoint(0, 120), Qt.NoButton,
                     Qt.NoModifier, Qt.ScrollUpdate, False)
    m.wheelEvent(ev)
    check(m._zoom > 1.0, f"[5.1] 地图滚轮→缩放 (zoom={m._zoom:.2f})")
    check(page.tabs[2].verticalScrollBar().maximum() == 0,
          "[5.2] 地图滚轮后页面仍无纵向滚动条")
    dbl = QMouseEvent(QEvent.MouseButtonDblClick, c, c, Qt.LeftButton,
                      Qt.LeftButton, Qt.NoModifier)
    m.mouseDoubleClickEvent(dbl)
    check(m._zoom == 1.0, f"[5.3] 双击复位 (zoom={m._zoom})")
    vp = page._fp_scroll.viewport()
    sb = page._fp_scroll.verticalScrollBar()
    sb.setValue(0)
    cvp = QPointF(vp.width() / 2, vp.height() / 2)
    for _ in range(5):
        ev2 = QWheelEvent(cvp, cvp, QPoint(0, 0), QPoint(0, -120),
                          Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
        QApplication.sendEvent(vp, ev2)
        for _ in range(3):
            app.processEvents()
    check(sb.value() > 0, f"[5.4] 列表滚轮→列表滚动 (value={sb.value()})")
    check(m._zoom == 1.0, f"[5.5] 列表滚轮不动地图 (zoom={m._zoom})")
    check(page.tabs[2].verticalScrollBar().maximum() == 0,
          "[5.6] 列表滚轮后页面仍无纵向滚动条")

    # [6] 省份点击筛选(改版后仍有效)
    print("[6] 省份筛选")
    n_all, t_all = cards(), page._fp_title.text()
    page._fp_on_province("上海市")
    for _ in range(5):
        app.processEvents()
    n_sh, t_sh = cards(), page._fp_title.text()
    check(n_sh < n_all and "上海" in t_sh,
          f"[6.1] 只看上海 ({t_all} {n_all}卡 → {t_sh} {n_sh}卡)")
    page._fp_clear_filter()
    for _ in range(5):
        app.processEvents()
    check(cards() == n_all and page._fp_map._sel is None,
          f"[6.2] 显示全部恢复 ({page._fp_title.text()} {cards()}卡)")

    # [7] 缩放序列: 大→小→中→矮→中。窗口每一步都要跟手重排(变小不卡死),
    # 回到同尺寸时地图高度完全复原; 矮窗口(1150x440)允许出滚动条
    print("[7] 缩放序列")
    SEQ = [(1500, 860), (1090, 560), (1260, 620), (1150, 440), (1260, 620)]
    heights: list[int] = []
    mh_1260_first = None
    for i, (w, h) in enumerate(SEQ):
        page.resize(w, h)
        for _ in range(12):
            app.processEvents()
        page._fp_relayout()
        for _ in range(12):
            app.processEvents()
        sc = page.tabs[2]
        vmax = sc.verticalScrollBar().maximum()
        hmax = sc.horizontalScrollBar().maximum()
        mh = page._fp_map.height()
        heights.append(mh)
        if (w, h) == (1260, 620) and mh_1260_first is None:
            mh_1260_first = mh
        print(f"  [{i + 1}] ({w},{h}) map_h={mh} vmax={vmax} hmax={hmax}",
              flush=True)
        if (w, h) == (1150, 440):
            print("  (1150,440) 窗口太矮, 允许滚动", flush=True)
        else:
            check(vmax == 0 and hmax == 0,
                  f"[7.{i + 1}a] ({w},{h}) 整页无滚动条 (v={vmax} h={hmax})")
    check(heights[0] > heights[1] and heights[1] < heights[2]
          and heights[2] > heights[3] and heights[3] < heights[4],
          f"[7b] 地图高度随窗口升降 (860→560→620→440→620 = {heights})")
    check(heights[4] == mh_1260_first,
          f"[7c] 回到1260x620完全复原 ({heights[4]} == {mh_1260_first})")
    check(heights[1] >= 329 + 30,
          f"[7d] 1090x560 地图比改版前(329)至少大30px (实际 {heights[1]}, "
          f"+{heights[1] - 329})")

    page.close()
    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
