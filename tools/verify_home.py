# -*- coding: utf-8 -*-
"""UI重设计c7 首页功能级验证:
默认启动页=首页 / 每日一鸟横幅(同日确定性, 自时间线搬入) / 最近导入卡 /
快速入口+档案速览 / 新功能导览卡(关闭写seen_tour=1不再显示) /
时间线不再含每日一鸟横幅。真窗口平台跑; 不跑模型, 约10~20秒。"""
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
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QLabel
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    from app import theme, i18n
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    D = PROJ / "data/_home_check"
    if D.exists():
        shutil.rmtree(D)
    D.mkdir(parents=True)
    from app.db import Library
    import app.media as media
    lib = Library(D)
    lib.fill_species()
    # P1-7: 最近导入卡只显示前 8 张缩略图, 但批次共 10 张——点开/「查看全部」
    # 必须带整批 10 张(旧实现循环里逐张 append 导致只能看部分照片)。
    N_BATCH = 10
    lib.conn.execute(
        "INSERT INTO batches(mode, dest, region_id, count) "
        "VALUES('copy',?,'CN',?)", (str(D / "src"), N_BATCH))
    row = lib.conn.execute("SELECT id FROM batches LIMIT 1").fetchone()
    IMGS = ["Alcedo_atthis.jpg", "Anas_platyrhynchos.jpg", "Ardea_cinerea.jpg",
            "Cyanistes_caeruleus.jpg", "Passer_montanus.jpg", "Upupa_epops.jpg"]
    batch_pids = []
    for i in range(N_BATCH):
        img = IMGS[i % len(IMGS)]
        p = D / f"b{i}.jpg"
        shutil.copy(PROJ / "data/test_images" / img, p)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 0, 0, row["id"])
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-05-20 {8 + i:02d}:00:00"))
        batch_pids.append(pid)
    lib.conn.commit()
    expect_ids = sorted(batch_pids, reverse=True)     # 显示顺序=id 降序

    from app.ui.main_window import MainWindow
    win = MainWindow(lib, PROJ / "assets")
    win.show()
    for _ in range(5):
        app.processEvents()

    print("[1] 默认启动页")
    check(win.stack.currentWidget() is win.pages["home"],
          "默认启动页=首页(c7)")
    page = win.pages["home"]
    for _ in range(5):
        app.processEvents()

    from PySide6.QtWidgets import QPushButton
    texts = lambda ps: " ".join(w.text() for w in ps if hasattr(w, "text"))
    labels = page.content.findChildren(QLabel)
    t_all = " ".join(w.text() for w in labels)
    btn_all = " ".join(w.text() for w in page.content.findChildren(QPushButton))

    print("[2] 新功能导览卡")
    check("新功能导览" in t_all, "导览卡显示(seen_tour未置位)")
    check("打星与选片" in t_all or "保留" in t_all, "导览条目渲染")
    # 关闭 → seen_tour=1 → 刷新后不再显示
    # (按「知道了」前缀精确匹配导览卡的按钮; 首页三步上手卡也有一个
    # 「不再显示」, 子串匹配会点错那张卡——WP-Q三步上手)
    got = [w for w in page.content.findChildren(QPushButton)
           if w.text().startswith("知道了")]
    check(bool(got), "导览卡有「知道了」按钮")
    if got:
        got[0].click()
        for _ in range(3):
            app.processEvents()
        check(lib.get_setting("seen_tour", "") == "1", "关闭写 seen_tour=1")
        page.refresh()
        for _ in range(5):
            app.processEvents()
        labels = page.content.findChildren(QLabel)
        t_all = " ".join(w.text() for w in labels)
        check("新功能导览" not in t_all, "关闭后导览卡不再显示")

    print("[3] 每日一鸟横幅(自时间线搬入)")
    check("每日一鸟" in t_all or "文化故事" in t_all,
          "首页含每日一鸟横幅(文化资产可用时)")
    from app.ui.home_page import daily_bird_card
    c1 = daily_bird_card(lib, win)
    c2 = daily_bird_card(lib, win)
    check((c1 is None) == (c2 is None), "每日一鸟构造稳定")
    if c1 is not None:
        l1 = " ".join(w.text() for w in c1.findChildren(QLabel))
        l2 = " ".join(w.text() for w in c2.findChildren(QLabel))
        check(l1 == l2, "同日确定性(两次构造同文案)")

    print("[4] 时间线不再含横幅")
    win.switch_to("timeline")
    for _ in range(5):
        app.processEvents()
    tl_labels = " ".join(w.text() for w in
                         win.pages["timeline"].content.findChildren(QLabel))
    check("每日一鸟" not in tl_labels, "时间线已无每日一鸟横幅(迁至首页)")

    print("[5] 最近导入卡")
    win.switch_to("home")
    for _ in range(5):
        app.processEvents()
    labels = page.content.findChildren(QLabel)
    t_all = " ".join(w.text() for w in labels)
    check("最近导入" in t_all, "最近导入卡渲染")
    check(f"{N_BATCH} 张" in t_all, f"批量计数显示 ({t_all[:100]})")

    print("[5b] P1-7 最近导入查看器: 整批上下文 + 完整翻页")
    from PySide6.QtTest import QTest
    from app.theme.widgets import RoundedThumb
    from app.ui.window_registry import get_window_registry
    reg = get_window_registry()

    def recent_thumbs():
        # 只有前 8 张缩略图(96x72; 每日一鸟卡是 84x84, 按尺寸区分)
        return [w for w in page.content.findChildren(RoundedThumb)
                if w.width() == 96 and w.height() == 72]

    def wait_refresh():
        # 查看器关闭触发首页 refresh 重建卡片(旧缩略图控件随 deleteLater 销毁)
        for _ in range(8):
            app.processEvents()
        QTest.qWait(30)
        app.processEvents()

    thumbs = recent_thumbs()
    check(len(thumbs) == 8, f"最近导入卡只显示前 8 张缩略图 (得 {len(thumbs)})")
    if len(thumbs) == 8:
        # 点第一张(最新): 旧实现 ids=[newest] → 1/1; 修后=整批 10 张
        QTest.mouseClick(thumbs[0], Qt.LeftButton)
        for _ in range(3):
            app.processEvents()
        v = reg.get("photo_viewer")
        check(v is not None, "点首页缩略图打开查看器")
        if v is not None:
            check(list(v.ids) == expect_ids,
                  f"首张点开列表=整批 {N_BATCH} 张 (得 {len(v.ids)})")
            check(v.index == 0 and v.page_lab.text() == f"第 1 / {N_BATCH}",
                  f"首张页码=第 1 / {N_BATCH} (得 {v.page_lab.text()})")
            for _ in range(N_BATCH - 1):
                v._next()
            app.processEvents()
            check(v.index == N_BATCH - 1
                  and v.page_lab.text() == f"第 {N_BATCH} / {N_BATCH}",
                  f"能向后翻完整批到第 {N_BATCH} 张 (得 {v.page_lab.text()})")
            for _ in range(N_BATCH - 1):
                v._prev()
            app.processEvents()
            check(v.index == 0 and v.page_lab.text() == f"第 1 / {N_BATCH}",
                  f"能向前翻回第 1 张 (得 {v.page_lab.text()})")
            v.close()
            wait_refresh()
        # 点第 5 张缩略图: 旧实现只能看前 4 张(ids 半截), 修后整批且定位正确
        thumbs = recent_thumbs()
        if len(thumbs) == 8:
            QTest.mouseClick(thumbs[4], Qt.LeftButton)
            for _ in range(3):
                app.processEvents()
            v = reg.get("photo_viewer")
            check(v is not None, "点第 5 张缩略图打开查看器")
            if v is not None:
                check(list(v.ids) == expect_ids and v.index == 4
                      and v.page_lab.text() == f"第 5 / {N_BATCH}",
                      f"第 5 张点开定位第 5 / {N_BATCH} 且列表=整批 "
                      f"(得 idx={v.index}, {v.page_lab.text()}, N={len(v.ids)})")
                v.close()
                wait_refresh()
        # 「查看全部 ›」: 也用整批 ID 打开查看器(不是空/错批次)
        seeall = [b for b in page.content.findChildren(QPushButton)
                  if b.text().startswith("查看全部")]
        check(bool(seeall), "「查看全部 ›」按钮存在")
        if seeall:
            seeall[0].click()
            for _ in range(3):
                app.processEvents()
            v = reg.get("photo_viewer")
            check(v is not None, "「查看全部」打开查看器")
            if v is not None:
                check(list(v.ids) == expect_ids and v.index == 0
                      and v.page_lab.text() == f"第 1 / {N_BATCH}",
                      f"「查看全部」带整批 {N_BATCH} 张 (得 N={len(v.ids)}, "
                      f"idx={v.index}, {v.page_lab.text()})")
                v.close()
                wait_refresh()

    print("[6] 快速入口+档案速览")
    btn_all = " ".join(w.text() for w in page.content.findChildren(QPushButton))
    check("导入照片" in btn_all and "时间线" in btn_all, f"快速入口按钮 ({btn_all[:80]})")
    check("生涯鸟种" in btn_all, "档案速览(生涯鸟种)")

    win.close()
    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
