# -*- coding: utf-8 -*-
"""智能视图「跳时间线」筛选复位验证:
用户反馈: 作品集页「★4+ 精选（收藏）」卡显示 600 多张, 点开后时间线空白。
根因: 时间线 set_filters 只覆盖传入维度(传 None=该项不动), 智能视图跳转沿用
残留的选片/鸟种胶囊/日聚焦等筛选, 与目标筛选取交集→部分或空结果。
本脚本用最小构造库走真窗口「作品集页 → 点智能视图卡 → 时间线」路径, 断言:
  1) 残留 pick=keep + 鸟种胶囊 A 时, 点「★4+ 精选（收藏）」可见集=全库
     rating>=4 完整集合, pick/鸟种/日聚焦已清空, 持久化为新的单一筛选;
  2) 「保留」「待定」卡同样单一筛选、其余全清;
  3) 残留日聚焦、启动恢复的持久化 tl_filters 都被清掉;
  4) set_filters 默认(不传 reset)的既有语义不变。
不跑模型; 仅写独立临时库 data/_smart_view_reset_check, 不碰用户库。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def main():
    from PIL import Image
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QFrame, QLabel
    from PySide6.QtTest import QTest
    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)

    from app import theme, i18n
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")
    from app.db import Library
    import app.media as media

    def settle(n=4):
        for _ in range(n):
            app.processEvents()

    D = PROJ / "data/_smart_view_reset_check"
    if D.exists():
        shutil.rmtree(D)
    D.mkdir(parents=True)
    lib = Library(D)
    lib.fill_species()
    codes = [r["code"] for r in lib.conn.execute(
        "SELECT code FROM species LIMIT 2").fetchall()]
    A, B = codes

    # ---------- 夹具: 8 张, 跨3天/2月 ----------
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    plan = [
        ("2026-05-10 08:00:00", A, 5, "keep"),      # 0
        ("2026-05-10 09:00:00", A, 4, ""),          # 1
        ("2026-05-10 10:00:00", B, 4, "pending"),   # 2
        ("2026-05-10 11:00:00", A, 0, "keep"),      # 3
        ("2026-06-01 08:00:00", B, 4, "pending"),   # 4
        ("2026-06-01 09:00:00", B, 3, "keep"),      # 5
        ("2026-06-01 10:00:00", A, 0, ""),          # 6
        ("2026-06-02 08:00:00", B, 0, ""),          # 7
    ]
    pids = []
    for i, (dt, code, rating, pick) in enumerate(plan):
        p = D / f"p{i}.jpg"
        Image.new("RGB", (320, 240), (90, 120, 150 + i)).save(p, "JPEG")
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)", (pid, dt))
        lib.add_records(pid, [{"species_code": code, "confidence": 0.9}])
        lib.conn.execute(
            "UPDATE photos SET rating=?, pick=? WHERE id=?",
            (rating, pick, pid))
        pids.append(pid)
    lib.conn.commit()
    snap_photos = [tuple(r) for r in lib.conn.execute(
        "SELECT id, rating, pick FROM photos ORDER BY id").fetchall()]

    star_ids = {pids[i] for i in (0, 1, 2, 4)}
    keep_ids = {pids[i] for i in (0, 3, 5)}
    pend_ids = {pids[i] for i in (2, 4)}
    a_ids = {pids[i] for i in (0, 1, 3, 6)}
    keep_a_ids = keep_ids & a_ids
    print(f"夹具: 全库{len(pids)}张; ★4+={sorted(star_ids)}; "
          f"保留={sorted(keep_ids)}; 待定={sorted(pend_ids)}; "
          f"A种={sorted(a_ids)}")

    from app.ui.main_window import MainWindow
    win = MainWindow(lib, PROJ / "assets")
    win.resize(1280, 840)
    win.show()
    settle()

    def card_info(page, name):
        """按卡内名称标签定位智能视图卡 → (card, 数字文本)。"""
        for card in page.content.findChildren(QFrame):
            if card.objectName() != "Card":
                continue
            labels = card.findChildren(QLabel)
            texts = [w.text() for w in labels]
            if name in texts:
                nums = [w.text() for w in labels
                        if "font-size:20px" in (w.styleSheet() or "")]
                return card, (nums[0] if nums else None)
        return None, None

    def click_smart(name):
        cp = win.pages["collections"]
        card, _num = card_info(cp, name)
        check(card is not None, f"作品集页找到智能视图卡「{name}」")
        if card is None:
            return False
        QTest.mouseClick(card, Qt.MouseButton.LeftButton)
        settle(6)
        return True

    def jump_prepare():
        win.switch_to("collections")
        settle()

    def tl():
        return win.pages["timeline"]

    def tree_item(page, key):
        from PySide6.QtWidgets import QTreeWidgetItemIterator
        it = QTreeWidgetItemIterator(page.tree_nav)
        while it.value() is not None:
            if it.value().data(0, Qt.UserRole) == key:
                return it.value()
            it += 1
        return None

    def persisted():
        raw = lib.get_setting("tl_filters", "")
        return json.loads(raw) if raw else {}

    print("\n[1] 智能视图卡计数=全库实时查询, 且 lib.timeline() rating 同口径")
    raw_tl = lib.timeline()
    raw_star = {p["id"] for v in raw_tl.values() for p in v
                if (p.get("rating") or 0) >= 4}
    check(raw_star == star_ids,
          f"lib.timeline() rating字段=与卡计数同列的 rating (得{len(raw_star)}张)")
    win.switch_to("collections")
    settle()
    cp = win.pages["collections"]
    star_name = "★4+ 精选（收藏）"
    keep_name = "保留"
    pend_name = "待定"
    _c, n_star = card_info(cp, star_name)
    _c, n_keep = card_info(cp, keep_name)
    _c, n_pend = card_info(cp, pend_name)
    check(n_star == str(len(star_ids)) == "4", f"★4+卡显示4张 (得{n_star})")
    check(n_keep == str(len(keep_ids)) == "3", f"保留卡显示3张 (得{n_keep})")
    check(n_pend == str(len(pend_ids)) == "2", f"待定卡显示2张 (得{n_pend})")

    print("\n[2] 核心复现: 残留 选片=保留 + 鸟种胶囊A → 点 ★4+ 卡")
    win.switch_to("timeline")
    settle()
    page = tl()
    page.pick_filter.setCurrentIndex(1)   # 保留
    settle()
    page._pick_species(A)                 # 鸟种胶囊A
    settle()
    check(page.pick_filter.currentIndex() == 1 and page._tl_sp == A,
          f"残留筛选已生效 (pick={page.pick_filter.currentText()}, "
          f"鸟种={page._tl_sp})")
    check(page._visible_ids == keep_a_ids and page._visible_ids != star_ids,
          f"残留交集≠★4+全集 (可见{len(page._visible_ids)}张, "
          f"目标{len(star_ids)}张)")
    jump_prepare()
    click_smart(star_name)
    check(win.stack.currentWidget() is page, "已切到时间线")
    check(page.rating_filter.currentIndex() == 4, "星级下拉=★4+")
    check(page.pick_filter.currentIndex() == 0, "残留选片=保留已清(回全部)")
    check(page._tl_sp is None, "残留鸟种胶囊已清")
    check(page._chips_key is None and page._chips_all is False,
          "鸟种胶囊范围已复位全库")
    check(page._group_day is None and page._group_level == "month",
          "日聚焦已退出(按月分组)")
    check(page._visible_ids == star_ids,
          f"时间线可见集=全库rating>=4完整集合 ({len(page._visible_ids)}张)")
    check(len(page._visible_order) == len(star_ids)
          and set(page._visible_order) == star_ids,
          "显示顺序集合=★4+完整集合")
    check(f"{len(star_ids)} 张照片" in page.title.title_label.text(),
          f"标题计数=4张 ({page.title.title_label.text()})")
    check(persisted() == {"rating": 4, "pick": None, "tag": None,
                          "collection": None, "spot": None, "conf": None},
          f"持久化为新的单一筛选 ({persisted()})")

    print("\n[3] 三张卡统一: 单一筛选、其余全清")
    # 保留卡: 残留 = 星级★4+ + 选片待定 + 鸟种B
    win.switch_to("timeline")
    settle()
    page.rating_filter.setCurrentIndex(4)
    page.pick_filter.setCurrentIndex(2)
    settle()
    page._pick_species(B)
    settle()
    check(page.rating_filter.currentIndex() == 4
          and page.pick_filter.currentIndex() == 2 and page._tl_sp == B,
          "保留卡测试前: 残留 星级★4+ + 选片待定 + 鸟种B")
    jump_prepare()
    click_smart(keep_name)
    check(page.pick_filter.currentIndex() == 1
          and page.rating_filter.currentIndex() == 0
          and page._tl_sp is None and page._chips_key is None
          and page._group_day is None,
          "点「保留」卡: 只剩 选片=保留, 星级/鸟种/日聚焦全清")
    check(page._visible_ids == keep_ids,
          f"保留卡可见集=全库保留完整集合 ({len(page._visible_ids)}张)")
    check(persisted() == {"rating": None, "pick": "keep", "tag": None,
                          "collection": None, "spot": None, "conf": None},
          f"保留卡持久化为单一筛选 ({persisted()})")

    # 待定卡: 残留 = 选片保留 + 星级★4+ + 鸟种A
    win.switch_to("timeline")
    settle()
    page.pick_filter.setCurrentIndex(1)
    page.rating_filter.setCurrentIndex(4)
    settle()
    page._pick_species(A)
    settle()
    jump_prepare()
    click_smart(pend_name)
    check(page.pick_filter.currentIndex() == 2
          and page.rating_filter.currentIndex() == 0
          and page._tl_sp is None and page._chips_key is None
          and page._group_day is None,
          "点「待定」卡: 只剩 选片=待定, 其余全清")
    check(page._visible_ids == pend_ids,
          f"待定卡可见集=全库待定完整集合 ({len(page._visible_ids)}张)")
    check(persisted() == {"rating": None, "pick": "pending", "tag": None,
                          "collection": None, "spot": None, "conf": None},
          f"待定卡持久化为单一筛选 ({persisted()})")

    print("\n[4] 残留日聚焦 → 点 ★4+ 卡")
    win.switch_to("timeline")
    settle()
    page._clear_all_filters()
    settle()
    day = tree_item(page, "2026-06|02")
    check(day is not None, "时间树有 2026-06|02 日节点")
    if day is not None:
        page._on_tree_click(day, 0)
        settle()
    check(page._group_day == "2026-06-02" and page._group_level == "day",
          f"已进入日聚焦 ({page._group_day}/{page._group_level})")
    check(page._visible_ids == {pids[7]},
          f"日聚焦当天仅1张 ({len(page._visible_ids)}张)")
    # 证明真机「0 张」机制: 日聚焦残留 + 只设 rating_min=4(不 reset) →
    # 交集为空; 空结果时鸟种胶囊仍按树点击范围显示(对应截图「全部 52」)
    page.set_filters(rating_min=4)
    settle()
    check(page.rating_filter.currentIndex() == 4
          and page._group_day == "2026-06-02"
          and page._visible_ids == set(),
          "日聚焦残留 + ★4+ → 交集为空(复现真机 0 张)")
    chip_txt = [page.chips_lay.itemAt(i).widget().text()
                for i in range(page.chips_lay.count())
                if page.chips_lay.itemAt(i).widget() is not None]
    check(any(x.startswith("全部 1") for x in chip_txt),
          f"空结果时鸟种胶囊仍按树范围统计 (对照真机「全部 52」) "
          f"({chip_txt[:2]})")
    check(page.title.title_label.text().startswith("时间线 · 0 张照片"),
          f"标题=0张 ({page.title.title_label.text()})")
    jump_prepare()
    click_smart(star_name)
    check(page._group_day is None and page._group_level == "month",
          "日聚焦已清")
    check(page._visible_ids == star_ids,
          f"日聚焦残留不再吃掉★4+ ({len(page._visible_ids)}张)")

    print("\n[5] 启动恢复的持久化残留 tl_filters → 点 ★4+ 卡")
    lib.set_setting("tl_filters", json.dumps({
        "rating": 3, "pick": "keep", "tag": None, "collection": None,
        "spot": None, "conf": "ge80"}))
    page._restore_tl_filters()
    page.refresh(force=True)
    settle()
    check(page.rating_filter.currentIndex() == 3
          and page.pick_filter.currentIndex() == 1
          and page.conf_filter.currentIndex() == 3,
          f"已恢复持久化残留 (rating={page.rating_filter.currentIndex()}, "
          f"pick={page.pick_filter.currentIndex()}, "
          f"conf={page.conf_filter.currentIndex()})")
    jump_prepare()
    click_smart(star_name)
    check(page.rating_filter.currentIndex() == 4
          and page.pick_filter.currentIndex() == 0
          and page.conf_filter.currentIndex() == 0,
          "持久化残留(星级3+/保留/≥80%)已被清空")
    check(page._visible_ids == star_ids,
          f"可见集=★4+完整集合 ({len(page._visible_ids)}张)")
    check(persisted() == {"rating": 4, "pick": None, "tag": None,
                          "collection": None, "spot": None, "conf": None},
          f"持久化更新为新的单一筛选 ({persisted()})")

    print("\n[6] set_filters 默认「传None不动」语义保持")
    win.switch_to("timeline")
    settle()
    page.set_filters(rating_min=4)
    settle()
    check(page.rating_filter.currentIndex() == 4,
          "set_filters(rating_min=4) 生效")
    page.set_filters(pick="keep")
    settle()
    check(page.rating_filter.currentIndex() == 4
          and page.pick_filter.currentIndex() == 1,
          "不传 reset: rating_min 未被清 (传None不动)")
    page.set_filters(reset=True, pick="pending")
    settle()
    check(page.rating_filter.currentIndex() == 0
          and page.pick_filter.currentIndex() == 2
          and page._visible_ids == pend_ids,
          "显式 reset=True: 只留 pick=pending")

    print("\n[7] 跳转不写照片数据")
    snap_after = [tuple(r) for r in lib.conn.execute(
        "SELECT id, rating, pick FROM photos ORDER BY id").fetchall()]
    check(snap_after == snap_photos, "photos.rating/pick 未变")
    n_col = lib.conn.execute(
        "SELECT COUNT(*) c FROM collections").fetchone()["c"]
    check(n_col == 0, f"未创建/改动作品集 ({n_col})")
    check(lib.conn.execute(
        "SELECT COUNT(*) c FROM records").fetchone()["c"] == len(pids),
        "records 计数未变")

    win.close()
    settle()
    lib.close()
    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
