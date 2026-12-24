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

    print("[2] 新功能导览卡(P2-1 一次性折叠提示 + P2-2 条目直达)")
    check("新功能导览" in t_all, "导览卡显示(seen_tour未置位)")
    check("打星与选片" in t_all or "保留" in t_all, "导览条目渲染")
    from app.ui.home_page import TOUR_ITEMS, daily_bird_card
    toggles = [w for w in page.content.findChildren(QPushButton)
               if w.text().startswith("展开导览")]
    check(bool(toggles), "P2-1: 导览默认折叠成一次性提示(有「展开导览」)")
    if toggles:
        toggles[0].click()
        for _ in range(3):
            app.processEvents()
        vis = [b for b in page.content.findChildren(QPushButton)
               if b.objectName() == "Chip" and b.isVisible()]
        check(len(vis) == len(TOUR_ITEMS)
              and any(b.text().endswith("记录中心导出") for b in vis),
              f"P2-1: 展开后导览胶囊可见 ({len(vis)})")
    # P2-2: 以前 key=timeline 的四个条目改为直达动作, 不再只切页
    acts = {(n[0] if isinstance(n, (tuple, list)) else n): a
            for _i, _e, n, _d, a in TOUR_ITEMS}
    check(acts.get("记录中心导出") == "birdreport"
          and acts.get("静态站") == "site"
          and acts.get("增量重识别") == "select"
          and acts.get("组合筛选") == "filters",
          f"P2-2: 导览关键条目改为直达动作 ({acts})")
    rec = []
    o_tool, o_sel, o_fil = (page._timeline_tool, page._timeline_select,
                            page._timeline_filters)
    page._timeline_tool = lambda m: rec.append(m)
    page._timeline_select = lambda: rec.append("select")
    page._timeline_filters = lambda: rec.append("filters")
    try:
        for want_text, want_act in (("记录中心导出", "_open_birdreport"),
                                    ("静态站", "_open_site"),
                                    ("增量重识别", "select"),
                                    ("组合筛选", "filters")):
            btn = next((b for b in page.content.findChildren(QPushButton)
                        if b.objectName() == "Chip" and b.isVisible()
                        and b.text().endswith(want_text)), None)
            if btn is not None:
                btn.click()
                app.processEvents()
            check(bool(rec) and rec[-1] == want_act,
                  f"P2-2: 点「{want_text}」走直达动作 {want_act} (rec={rec})")
    finally:
        page._timeline_tool = o_tool
        page._timeline_select = o_sel
        page._timeline_filters = o_fil
    # 真实处理器: 记录中心/静态站直达时间线对应方法; 增量为进入选择模式
    tl = win.pages["timeline"]
    hit = []
    orig_br, orig_site = tl._open_birdreport, tl._open_site
    tl._open_birdreport = lambda: hit.append("birdreport")
    tl._open_site = lambda: hit.append("site")
    try:
        page._tour_click("birdreport")
        for _ in range(3):
            app.processEvents()
        check(hit == ["birdreport"] and win.stack.currentWidget() is tl,
              f"P2-2: 记录中心导出→时间线+_open_birdreport ({hit})")
        page._tour_click("site")
        for _ in range(3):
            app.processEvents()
        check(hit == ["birdreport", "site"],
              f"P2-2: 静态站→_open_site ({hit})")
        page._tour_click("filters")
        for _ in range(3):
            app.processEvents()
        check(win.stack.currentWidget() is tl and tl.rating_filter is not None,
              "P2-2: 组合筛选→切时间线并定位筛选条")
        win.switch_to("home")
        for _ in range(3):
            app.processEvents()
        page._tour_click("select")
        for _ in range(3):
            app.processEvents()
        check(win.stack.currentWidget() is tl
              and getattr(tl, "_select_mode", False),
              "P2-2: 增量重识别→进入时间线选择模式")
        win.switch_to("home")
        for _ in range(5):
            app.processEvents()
    finally:
        tl._open_birdreport = orig_br
        tl._open_site = orig_site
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

    print("[6] P2-1 首页聚焦时间线 + 档案统计移入观鸟生涯")
    from PySide6.QtWidgets import QFrame
    next_cards = [w for w in page.content.findChildren(QFrame)
                  if w.property("homeSection") == "next"]
    check(len(next_cards) == 1, f"首页有「下一步」卡 ({len(next_cards)})")
    if next_cards:
        nb = next_cards[0].findChildren(QPushButton)
        prim = [b for b in nb if b.objectName() == "Primary"]
        check(len(prim) == 1 and "打开时间线" in prim[0].text(),
              f"有照片时主按钮=打开时间线 ({[b.text() for b in nb]})")
        check(all(b.text() in ("打开时间线", "导入照片") for b in nb),
              f"下一步卡只留当前主操作 ({[b.text() for b in nb]})")
        if prim:
            prim[0].click()
            for _ in range(3):
                app.processEvents()
            check(win.stack.currentWidget() is win.pages["timeline"],
                  "点「打开时间线」→切到时间线")
            win.switch_to("home")
            for _ in range(5):
                app.processEvents()
    labels = " ".join(w.text() for w in page.content.findChildren(QLabel))
    btn_all = " ".join(w.text() for w in page.content.findChildren(QPushButton))
    check("快速开始" not in labels, "P2-1: 已删「快速开始」卡片墙")
    vis_chips = [b for b in page.content.findChildren(QPushButton)
                 if b.objectName() == "Chip" and b.isVisible()]
    check(not vis_chips, f"P2-1: 首页无重复快捷胶囊 ({len(vis_chips)})")
    check("我的档案" not in labels and "生涯鸟种" not in btn_all
          and "生涯鸟种" not in labels,
          "P2-1: 档案统计已移出首页")
    order = []
    for i in range(page.content_lay.count()):
        w = page.content_lay.itemAt(i).widget()
        if w is not None and w.property("homeSection"):
            order.append(w.property("homeSection"))
    check("next" in order and "recent" in order and "daily" in order,
          f"首页卡片顺序 ({order})")
    if "recent" in order and "daily" in order:
        check(order.index("recent") < order.index("daily"),
              f"P2-1: 最近导入优先于每日一鸟 ({order})")
    if "todo" in order and "daily" in order:
        check(order.index("todo") < order.index("daily"),
              f"P2-1: 待办优先于每日一鸟 ({order})")

    # 档案统计移入观鸟生涯总览; 徽章组「照片收藏」改名「照片里程碑」(P2-15)
    win.switch_to("life")
    for _ in range(5):
        app.processEvents()
    lp = win.pages["life"]
    lp._tab_changed(0)
    for _ in range(3):
        app.processEvents()
    life_labels = " ".join(w.text() for w in
                           lp.tabs[0].findChildren(QLabel))
    check("生涯鸟种" in life_labels and "照片总数" in life_labels
          and "鸟点数" in life_labels,
          "P2-1: 生涯统计在观鸟生涯总览")
    lp._tab_changed(3)
    for _ in range(3):
        app.processEvents()
    badge_labels = " ".join(w.text() for w in lp.tabs[3].findChildren(QLabel))
    check("照片里程碑" in badge_labels and "照片收藏" not in badge_labels,
          "P2-15: 徽章组改名「照片里程碑」(不再叫照片收藏)")
    win.switch_to("home")
    for _ in range(3):
        app.processEvents()

    print("[7] P2-7 启动只恢复内容页")
    win.close()
    for _ in range(5):
        app.processEvents()
    for bad_page in ("settings", "about", "import", "tempid"):
        lib.set_setting("last_page", bad_page)
        w = MainWindow(lib, PROJ / "assets")
        w.show()
        for _ in range(5):
            app.processEvents()
        check(w.stack.currentWidget() is w.pages["home"],
              f"last_page={bad_page} 回落到首页")
        w.close()
        for _ in range(5):
            app.processEvents()
    lib.set_setting("last_page", "collections")
    w = MainWindow(lib, PROJ / "assets")
    w.show()
    for _ in range(5):
        app.processEvents()
    check(w.stack.currentWidget() is w.pages["collections"],
          "last_page=collections(内容页) 正常恢复")
    w.close()
    for _ in range(5):
        app.processEvents()

    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
