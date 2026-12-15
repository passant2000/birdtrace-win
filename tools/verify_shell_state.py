# -*- coding: utf-8 -*-
"""外壳状态记忆验证(WP-Q, 2026-12-13):
① 窗口几何/最大化记忆(win_geometry/win_max)与恢复;
② 启动页记忆 last_page(恢复/非法值回退首页);
③ 时间线六维筛选记忆 tl_filters(300ms防抖存/页面隐藏立即存/重启恢复);
④ set_filters 各取值(rating_min / rating="none" / pick=keep|pending|reject|none);
⑤ 待定角标(时间线导航项 ● N)与悬停提示;
⑥ 首页待办卡各行出现与跳转(待复核/待定/还没过片/常用目录新照片);
⑦ 三步上手卡的完成判定/不再显示/全完成隐藏;
⑧ 帮助对话框: 导航项与F1打开、中英文各取对应内容文件、缺文件兜底;
⑨ 拖拽转发到导入页(带 accept_dropped_paths 的假页面记录调用);
⑩ 地图视角记忆键(每引擎独立 map_view_<engine>, 纯逻辑部分, 不起WebEngine)。

自包含: 临时库与合成照片放 data/_shell_state/, 结束整个删除。
真实窗口平台跑(不设QT_QPA_PLATFORM), 过程中会短暂弹出窗口; 不跑模型。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_shell_state.py
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_shell_state"
FAILED = {"v": False}

# 本WP归属文件(静态检查只对这些文件的命中判失败; 其他文件的命中由对应WP处理)
WP_FILES = ("app/ui/main_window.py", "app/ui/home_page.py",
            "app/ui/about_page.py", "app/ui/help_dialog.py",
            "app/ui/map_page.py", "app/ui/amap_view.py",
            "app/ui/timeline/filters.py", "app/ui/timeline/__init__.py")


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def wait_ms(app, ms):
    from PySide6.QtCore import QEventLoop, QTimer
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()
    app.processEvents()


def settle_before_exit():
    """收尾(照 verify_batch_share._settle_before_exit): 防退出阶段
    偶发 0xC0000409/段错误——等线程池排空→关顶层窗口→processEvents。"""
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


def make_img(path: Path, i: int):
    """i不同的合成图(像素不同→hash不同), 有主体块供缩略图渲染。"""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (70 + (i * 40) % 160, 110, 150))
    d = ImageDraw.Draw(im)
    d.ellipse([30 + (i * 25) % 90, 40, 180 + (i * 25) % 90, 200],
              fill=(230, 200, 120))
    im.save(path, "JPEG")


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
        run(app, i18n)
    except Exception as e:      # 脚本自身异常也算失败, 打印便于定位
        import traceback
        traceback.print_exc()
        check(False, f"脚本异常: {e}")
    finally:
        settle_before_exit()
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


def run(app, i18n):
    import app.media as media
    from app.db import Library

    lib = Library(LIB_DIR)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    kcode = lib.conn.execute(
        "SELECT code FROM species LIMIT 1").fetchone()["code"]
    lib.create_spot("测试点", 40.0, 116.0, "验证用")

    added = [0]

    def add(day, hour, conf=0.9) -> int:
        """合成照片一张: EXIF日期2026-03-{day} {hour}:00, 置信度conf。"""
        i = added[0]
        added[0] += 1
        p = LIB_DIR / f"p{i}.jpg"
        make_img(p, i)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-03-{day:02d} {hour:02d}:00:00"))
        lib.add_records(pid, [{"species_code": kcode, "confidence": conf}])
        lib.set_aesthetic(pid, 5.0 + i * 0.3)   # 全部预置: 8s美学回填无事可做
        return pid

    n1 = add(1, 8); n2 = add(2, 9); n3 = add(3, 10)      # 未评星未标
    p1 = add(4, 8)                                       # 待定
    k1 = add(5, 8)                                       # 保留
    r1 = add(6, 8)                                       # 拒绝
    rv1 = add(7, 8, conf=0.3)                            # 低置信→待复核
    lib.set_pick([p1], "pending")
    lib.set_pick([k1], "keep")
    lib.set_pick([r1], "reject")
    lib.conn.commit()

    from PySide6.QtCore import QEvent, QPointF, QMimeData, QUrl, Qt
    from PySide6.QtGui import QDragEnterEvent, QDropEvent, QKeySequence, QShortcut
    from PySide6.QtWidgets import QLabel, QPushButton, QWidget
    from app.ui.main_window import MainWindow
    from app.controller import AppController
    from app import paths as app_paths

    # 掐掉启动定时器的两个后台回调(美学回填8s/常用目录扫描10s, 后者是
    # WP-T在做): 快速测试里没必要跑, 也避免它们落在数据库关闭之后。
    # 必须在构造任何窗口之前打补丁——定时器在构造时捕获绑定方法。
    MainWindow.start_aesthetic_backfill = lambda self: None
    if hasattr(AppController, "_auto_scan_roots"):
        AppController._auto_scan_roots = lambda self, *a, **k: None

    class _FakeImport(QWidget):
        """带 accept_dropped_paths 的假导入页(验证拖拽转发; WP-T的真实现并行开发)。
        import_thread=None: controller的定时器会摸导入页这个属性。"""
        import_thread = None

        def __init__(self):
            super().__init__()
            self.received = None

        def accept_dropped_paths(self, paths):
            self.received = list(paths)

        def refresh(self):
            pass

    def nav_text(win, key):
        return win._nav_buttons[key].text()

    def click_row_button(page, label_text):
        """待办/三步卡里 label_text 所在行的按钮, 找不到返回None。"""
        for lb in page.content.findChildren(QLabel):
            if lb.text() == label_text:
                host = lb.parentWidget()
                btns = host.findChildren(QPushButton)
                if btns:
                    return btns[-1]
        return None

    # ---------- [1] 几何/最大化/last_page 记忆 ----------
    print("[1] 几何与启动页记忆")
    win1 = MainWindow(lib, PROJ / "assets")
    win1.resize(1080, 720)
    win1.show()
    app.processEvents()
    check(lib.get_setting("last_page", "") == "home",
          f"新库启动页=首页且已写入last_page (得{lib.get_setting('last_page', '')!r})")
    win1.switch_to("timeline")
    check(lib.get_setting("last_page", "") == "timeline", "切页写入last_page")
    win1.switch_to("stats")   # 旧键映射→life
    check(lib.get_setting("last_page", "") == "life", "旧键stats映射为life再记")
    win1.close()
    app.processEvents()
    check(bool(lib.get_setting("win_geometry", "")), "关闭时几何已存")
    check(lib.get_setting("win_max", "") == "0", "非最大化存 win_max=0")

    win2 = MainWindow(lib, PROJ / "assets")
    check(win2.stack.currentWidget() is win2.pages["life"],
          "重启恢复到上次的顶层页(stats→life)")
    win2.show()
    app.processEvents()
    check(abs(win2.width() - 1080) <= 40 and abs(win2.height() - 720) <= 40,
          f"几何恢复≈1080x720 (得{win2.width()}x{win2.height()})")
    lib.set_setting("last_page", "not_a_page")
    win2.close()
    app.processEvents()
    win3 = MainWindow(lib, PROJ / "assets")
    check(win3.stack.currentWidget() is win3.pages["home"],
          "非法last_page回退首页")
    win3.show()
    wait_ms(app, 200)
    win3.showMaximized()
    wait_ms(app, 200)
    win3.close()
    app.processEvents()
    check(lib.get_setting("win_max", "") == "1", "最大化关闭存 win_max=1")
    win4 = MainWindow(lib, PROJ / "assets")
    win4.show()
    wait_ms(app, 200)
    check(win4.isMaximized(), "重启恢复最大化")

    # ---------- [2] 六维筛选记忆(防抖存/隐藏立即存/重启恢复) ----------
    print("[2] 时间线筛选记忆(tl_filters)")
    win4.switch_to("timeline")
    app.processEvents()
    page = win4.pages["timeline"]
    want = {"rating": 3, "pick": "keep", "tag": None, "collection": None,
            "spot": "测试点", "conf": "ge50"}
    page.rating_filter.setCurrentIndex(3)     # ★3+
    page.pick_filter.setCurrentIndex(1)       # 保留
    page.conf_filter.setCurrentIndex(2)       # ≥50%
    idx = page.spot_filter.findData("测试点")
    check(idx >= 0, "鸟点下拉含测试点")
    if idx >= 0:
        page.spot_filter.setCurrentIndex(idx)
    check(page.filters_state() == want,
          f"filters_state读出六维数据值 (得{page.filters_state()})")
    wait_ms(app, 450)   # >300ms 防抖
    got = lib.get_setting("tl_filters", "")
    check(json.loads(got) == want, f"防抖落库 tl_filters (得{got})")
    # 页面隐藏立即存: 不等防抖
    page.pick_filter.setCurrentIndex(2)       # 待定
    win4.switch_to("home")                    # on_page_hidden 立即落库
    check(json.loads(lib.get_setting("tl_filters", "{}")).get("pick")
          == "pending", "离开页面时立即落库(不等300ms)")
    win4.close()
    app.processEvents()
    win5 = MainWindow(lib, PROJ / "assets")
    win5.show()
    app.processEvents()
    page = win5.pages["timeline"]
    want2 = dict(want, pick="pending")
    check(page.filters_state() == want2,
          f"重启后六维筛选恢复 (得{page.filters_state()})")

    # ---------- [3] set_filters 各取值 + show_timeline_filtered ----------
    print("[3] set_filters / show_timeline_filtered")
    win5.show_timeline_filtered(rating_min=4)
    app.processEvents()
    check(win5.stack.currentWidget() is win5.pages["timeline"],
          "show_timeline_filtered切到时间线")
    check(page.rating_filter.currentIndex() == 4, "rating_min=4 → ★4+")
    page.set_filters(rating="none")
    check(page.rating_filter.currentIndex() == 6, "rating='none' → 未评星")
    page.set_filters(pick="pending")
    check(page.pick_filter.currentIndex() == 2, "pick='pending' → 待定")
    page.set_filters(pick="keep")
    check(page.pick_filter.currentIndex() == 1, "pick='keep' → 保留")
    page.set_filters(pick="reject")
    check(page.pick_filter.currentIndex() == 3, "pick='reject' → 拒绝")
    page.set_filters(pick="none")
    check(page.pick_filter.currentIndex() == 4, "pick='none' → 未标")
    # [2]恢复下来的鸟点/置信筛选还挂着(测试点0张/≥50%会滤掉rv1)→归「全部」再看口径
    page.spot_filter.setCurrentIndex(0)
    page.conf_filter.setCurrentIndex(0)
    app.processEvents()
    check(len(page._visible_ids) == 4,
          f"未评星×未标口径=4张 (得{len(page._visible_ids)})")
    page.set_filters(spot="测试点")
    sidx = page.spot_filter.currentIndex()
    check(sidx >= 0 and page.spot_filter.itemData(sidx) == "测试点",
          "spot=名字 → 鸟点下拉选中")
    page.set_filters()                          # 全None=什么都不动
    check(page.rating_filter.currentIndex() == 6
          and page.pick_filter.currentIndex() == 4, "传None的项保持不变")
    page.apply_filters_state({})                # 空dict=全部归「全部」
    page.refresh(force=True)
    app.processEvents()
    check(page.filters_state() == {"rating": None, "pick": None, "tag": None,
                                   "collection": None, "spot": None,
                                   "conf": None},
          f"apply_filters_state({{}})全部归位 (得{page.filters_state()})")
    check(not page._view_narrowed, "重置后口径不再收窄")

    # ---------- [4] 待定角标 ----------
    print("[4] 时间线导航待定角标")
    p2 = add(8, 8)
    lib.set_pick([p2], "pending")
    lib.conn.commit()
    win5.library_changed.emit()
    app.processEvents()
    txt = nav_text(win5, "timeline")
    check("● 2" in txt, f"待定2张角标 (得{txt!r})")
    check("2" in (win5._nav_buttons["timeline"].toolTip() or ""),
          "悬停提示含张数")
    lib.set_pick([p2], "")
    lib.set_pick([p1], "")    # 两张全清→角标应消失
    lib.conn.commit()
    win5.library_changed.emit()
    app.processEvents()
    check("●" not in nav_text(win5, "timeline"), "无待定时角标消失")
    lib.set_pick([p1], "pending")   # 恢复一张待定, 供[5]待办卡用
    lib.conn.commit()
    win5.library_changed.emit()
    app.processEvents()

    # ---------- [5] 待办卡各行出现与跳转 ----------
    print("[5] 首页待办卡")
    win5.switch_to("home")
    home = win5.pages["home"]
    home.refresh()
    app.processEvents()
    labels = " ".join(w.text() for w in home.content.findChildren(QLabel))
    check("待办" in labels and "待复核" in labels and "待定" in labels
          and "还没过片" in labels, "待复核/待定/还没过片行都显示")
    check("常用目录有新照片" not in labels, "没调用set_new_in_roots时该行不显示")
    home.set_new_in_roots(7)
    app.processEvents()
    labels = " ".join(w.text() for w in home.content.findChildren(QLabel))
    check("常用目录有新照片" in labels, "set_new_in_roots后该行出现")
    b = click_row_button(home, "常用目录有新照片")
    if b is not None:
        b.click()
        app.processEvents()
        check(win5.stack.currentWidget() is win5.pages["import"],
              "常用目录新照片行跳导入页")
    win5.switch_to("home")
    home.refresh()
    app.processEvents()
    b = click_row_button(home, "待复核")
    if b is not None:
        b.click()
        app.processEvents()
        check(win5.stack.currentWidget() is win5.pages["review"],
              "待复核行跳待复核页")
    win5.switch_to("home")
    home.refresh()
    app.processEvents()
    b = click_row_button(home, "待定")
    if b is not None:
        b.click()
        app.processEvents()
        check(win5.stack.currentWidget() is win5.pages["timeline"]
              and win5.pages["timeline"].pick_filter.currentIndex() == 2,
              "待定行跳时间线且筛选=待定")
    win5.switch_to("home")
    home.refresh()
    app.processEvents()
    b = click_row_button(home, "还没过片")
    if b is not None:
        b.click()
        app.processEvents()
        tl = win5.pages["timeline"]
        check(win5.stack.currentWidget() is tl
              and tl.rating_filter.currentIndex() == 6
              and tl.pick_filter.currentIndex() == 4,
              "还没过片行→时间线(未评星×未标)")

    # ---------- [6] 三步上手卡 ----------
    print("[6] 三步上手卡")
    win5.switch_to("home")
    home = win5.pages["home"]
    home.refresh()
    app.processEvents()
    labels = " ".join(w.text() for w in home.content.findChildren(QLabel))
    check("三步上手" in labels, "三步没全完成时显示")
    n_ok = sum(1 for w in home.content.findChildren(QLabel) if w.text() == "✓")
    check(n_ok == 1, f"第①步(有照片)已打勾 (得{n_ok}个勾)")
    btn_all = " ".join(w.text() for w in home.content.findChildren(QPushButton))
    check("去导入" in btn_all and "去待复核" in btn_all
          and "去时间线" in btn_all, "三步各一个按钮")
    dsm = [w for w in home.content.findChildren(QPushButton)
           if "不再显示" in w.text()]
    check(bool(dsm), "卡上有「不再显示」")
    if dsm:
        dsm[0].click()
        app.processEvents()
        check(lib.get_setting("seen_steps", "") == "1", "不再显示写 seen_steps=1")
        home.refresh()
        app.processEvents()
        labels = " ".join(w.text() for w in home.content.findChildren(QLabel))
        check("三步上手" not in labels, "点击后卡消失")
    lib.set_setting("seen_steps", "0")
    home.refresh()
    app.processEvents()
    labels = " ".join(w.text() for w in home.content.findChildren(QLabel))
    check("三步上手" in labels, "清掉seen_steps后卡恢复显示")
    lib.conn.execute("UPDATE records SET reviewed=1 WHERE photo_id=?", (rv1,))
    lib.conn.commit()
    lib.set_setting("share_card_exported", "1")
    home.refresh()
    app.processEvents()
    labels = " ".join(w.text() for w in home.content.findChildren(QLabel))
    check("三步上手" not in labels, "三步全完成后不再显示")

    # ---------- [7] 帮助对话框 ----------
    print("[7] 帮助(导航项/F1/中英文内容)")
    from app.ui.help_dialog import HelpDialog
    win5.show_help()
    app.processEvents()
    dlg = getattr(win5, "_help_dlg", None)
    check(isinstance(dlg, HelpDialog) and dlg.isVisible(), "show_help打开对话框")
    if dlg is not None:
        titles = [dlg.chapter_list.item(i).text()
                  for i in range(dlg.chapter_list.count())]
        joined = " / ".join(titles)
        check("导入照片" in joined and "识别与待复核" in joined
              and "选片：" in joined and len(titles) >= 10,
              f"中文指南章节齐(10+节, 含导入/识别/选片) (得{titles})")
        check("快捷键" in titles, "末尾固定追加快捷键节")
        dlg.text.setPlainText("")
        dlg.chapter_list.setCurrentRow(1)
        app.processEvents()
        check(bool(dlg.text.toPlainText()), "点章节切换正文")
        # WP-KEYS: show_chapter_containing(标题含关键字的第一章; 找到返回
        # True, 找不到返回 False 且当前章不动)。说明书「申请」章由说明书
        # 侧稍后加入——加入前只打印待办, 不判失败。
        row_prev = dlg.chapter_list.currentRow()
        check(dlg.show_chapter_containing("根本不存在的章节关键字xyz") is False
              and dlg.chapter_list.currentRow() == row_prev,
              "show_chapter_containing无匹配返回False且当前章不变")
        check(dlg.show_chapter_containing("申请")
              and "申请" in dlg.chapter_list.currentItem().text()
              and "高德" in dlg.text.toPlainText()
              and "Cloudflare" in dlg.text.toPlainText(),
              "show_chapter_containing('申请')选中该章, 正文含高德与Cloudflare")
        # WP-KEYS: 设置页链接的定位关键字随界面语言——给 show_help 套一个
        # 记录参数的替身窗口, emit linkActivated 验证收到的关键字(点击时
        # 经 t() 求值, 同一实例换语言后再点应得 "Apply")
        from app.ui.settings_page import SettingsPage
        clicks = []

        class _RecWin:
            def show_help(self, chapter=""):
                clicks.append(chapter)

        rec_sp = SettingsPage(lib, _RecWin())
        rec_link = [w for w in rec_sp.findChildren(QLabel)
                    if "href='apply-guide'" in w.text()][0]
        rec_link.linkActivated.emit("apply-guide")
        check(clicks == ["申请"], f"中文界面链接用「申请」定位 (得{clicks})")
        dlg.close()
        win5._nav_buttons["help"].click()
        app.processEvents()
        check(getattr(win5, "_help_dlg", None) is dlg and dlg.isVisible(),
              "导航「帮助」复用同一个已开的对话框")
        dlg.close()
        f1 = [sc for sc in win5.findChildren(QShortcut)
              if sc.key() == QKeySequence.HelpContents]
        check(bool(f1), "主窗口绑定F1(HelpContents)快捷键")
        if f1:
            f1[0].activated.emit()
            app.processEvents()
            check(dlg.isVisible(), "触发F1打开帮助")
            dlg.close()
        i18n.set_lang("en")
        dlg_en = HelpDialog(lib, win5)
        titles_en = [dlg_en.chapter_list.item(i).text()
                     for i in range(dlg_en.chapter_list.count())]
        check("Import" in titles_en and "导入" not in titles_en,
              f"英文界面取 help_guide_en.txt (得{titles_en})")
        # WP-KEYS: 英文界面按 "Apply" 定位(英文章节标题以 Apply 开头)。
        check(dlg_en.show_chapter_containing("Apply")
              and "Apply" in dlg_en.chapter_list.currentItem().text()
              and "Amap" in dlg_en.text.toPlainText()
              and "Cloudflare" in dlg_en.text.toPlainText(),
              "英文界面 show_chapter_containing('Apply')选中该章, "
              "正文含Amap与Cloudflare")
        dlg_en.close()
        # 同一设置页实例换英文后再点链接: 关键字应随语言变为 "Apply"
        rec_link.linkActivated.emit("apply-guide")
        check(clicks == ["申请", "Apply"],
              f"英文界面链接改用 Apply 定位 (得{clicks})")
        i18n.set_lang("zh")
        empty_assets = LIB_DIR / "no_assets"
        (empty_assets / "data").mkdir(parents=True, exist_ok=True)
        orig_assets = app_paths.assets_dir
        app_paths.assets_dir = lambda: empty_assets
        try:
            dlg_none = HelpDialog(lib, win5)
            check("尚未随包提供" in dlg_none.text.toPlainText(),
                  "内容文件都不存在时显示兜底文案")
            dlg_none.close()
        finally:
            app_paths.assets_dir = orig_assets

    # ---------- [8] 拖拽转发 ----------
    print("[8] 拖拽转发到导入页")
    fake = _FakeImport()
    win5.stack.addWidget(fake)
    win5.pages["import"] = fake
    img_path = LIB_DIR / "p1.jpg"
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(img_path)),
                  QUrl.fromLocalFile(str(LIB_DIR))])
    enter = QDragEnterEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime,
                            Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier)
    win5.dragEnterEvent(enter)
    check(enter.isAccepted(), "图片+文件夹拖入被接受")
    drop = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime,
                      Qt.MouseButton.LeftButton,
                      Qt.KeyboardModifier.NoModifier)
    win5.dropEvent(drop)
    posix = [img_path.as_posix(), LIB_DIR.as_posix()]
    check(fake.received == posix,
          f"accept_dropped_paths收到 / 分隔路径 (得{fake.received})")
    check(win5.stack.currentWidget() is fake, "放下后切到导入页")
    mime2 = QMimeData()
    mime2.setUrls([QUrl.fromLocalFile(str(LIB_DIR / "not_media.txt"))])
    enter2 = QDragEnterEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime2,
                             Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier)
    win5.dragEnterEvent(enter2)
    check(not enter2.isAccepted(), "普通文件拖入不接受")
    # 导入页没有 accept_dropped_paths 时(WP-T就绪前)弹提示不崩
    plain = QWidget()
    plain.import_thread = None   # controller定时器会摸导入页这个属性
    win5.stack.addWidget(plain)
    win5.pages["import"] = plain
    from PySide6.QtWidgets import QMessageBox
    box_calls = []
    orig_box = QMessageBox.information
    QMessageBox.information = lambda *a, **k: (
        box_calls.append(a), QMessageBox.StandardButton.Ok)[1]
    try:
        drop2 = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime,
                           Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier)
        win5.dropEvent(drop2)
        check(bool(box_calls), "无接口时弹「请到导入页选择文件夹」提示")
        check(win5.stack.currentWidget() is plain, "兜底路径同样切到导入页")
    finally:
        QMessageBox.information = orig_box

    # ---------- [9] 地图视角记忆(纯逻辑, 不起WebEngine) ----------
    print("[9] 地图视角记忆键(map_view_<引擎>)")
    from app.core.gcj02 import gcj02_to_wgs84
    from app.ui.amap_view import AmapView
    v = AmapView.__new__(AmapView)   # 不进__init__: 只测键与存取逻辑
    v.lib = lib
    v._engine = "maplibre_free"
    check(v._load_saved_view() is None, "没存过返回None")
    lib.set_setting("map_view_maplibre_free",
                    json.dumps({"lat": 40.0, "lon": 116.0, "z": 12.5}))
    check(v._load_saved_view() == (40.0, 116.0, 12.5), "存值读回(lat,lon,z)")
    v._engine = "amap"
    check(v._load_saved_view() is None, "每引擎独立键")
    lib.set_setting("map_view_amap",
                    json.dumps({"lat": 31.2, "lon": 121.4, "z": 15}))
    check(v._load_saved_view() == (31.2, 121.4, 15.0), "第二引擎独立读回")
    lib.set_setting("map_view_amap", "{bad json")
    check(v._load_saved_view() is None, "坏数据返回None")
    v._write_view_setting(40.0086, 116.3386, 14.0)   # GCJ入→WGS84出落库
    w_lat, w_lon = gcj02_to_wgs84(40.0086, 116.3386)
    d = json.loads(lib.get_setting("map_view_amap"))
    check(abs(d["lat"] - w_lat) < 1e-4 and abs(d["lon"] - w_lon) < 1e-4
          and abs(d["z"] - 14.0) < 1e-6,
          f"write_view_setting按WGS84落库 (得{d})")
    v.clear_saved_view()
    check(not lib.get_setting("map_view_amap", ""), "clear_saved_view清键")
    v._engine = "maplibre_free"
    v.clear_saved_view()
    check(not lib.get_setting("map_view_maplibre_free", ""),
          "「回到全部鸟点」清本引擎键")

    # ---------- [10] 静态检查 ----------
    print("[10] 静态检查(全量输出照打印; 只对本WP归属文件的命中判失败,"
          "其他文件的命中由对应WP处理)")
    import subprocess
    for script in ("tools/check_i18n_static.py", "tools/check_undef_names.py",
                   "tools/check_dead_code.py"):
        r = subprocess.run([sys.executable, "-X", "utf8", str(PROJ / script)],
                           capture_output=True, cwd=str(PROJ))
        out = ((r.stdout or b"").decode("utf-8", "replace")
               + (r.stderr or b"").decode("utf-8", "replace")).strip()
        print(out if out else f"({script}: 无输出)")
        mine = [ln for ln in out.splitlines()
                if any(f in ln for f in WP_FILES)]
        check(not mine, f"{script} 本WP归属文件无命中")

    # 先关窗口(closeEvent还要写设置), 数据库最后收摊
    win5.close()
    app.processEvents()
    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.conn.close()


if __name__ == "__main__":
    main()
