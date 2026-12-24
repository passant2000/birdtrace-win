# -*- coding: utf-8 -*-
"""时间线重排验证(WP-TL TL5/TL6/TL7/TL8/TL9/TL10, 2026-12-13):
① 筛选条收一行: 星级/选片/鸟点三下拉+「更多筛选 ▾」直接排首行, 顺序正确;
② 更多筛选弹出面板: 标签/作品集/识别把握三个下拉收进面板(仍是WP-Q记忆的
   那六个控件);
③ 活动筛选胶囊: 每个生效筛选一枚「当前值 ×」, 点×清除该项, 末尾「清除全部」;
④ 多选工具条结构(R6 两行): 第 1 行=计数/隐藏项/全选/按日期/重新自动评星/
   取消选择/结束选择(退出按钮靠右); 第 2 行=标记(主按钮)·改鸟种·分享卡·
   设置鸟点·加入作品集·过片·更多▾(重新识别/写回XMP/把星级写回照片/
   识别视频帧)·隔离区·从鸟迹移除(最后);
⑤ 写回入口三种情况: 开关没开→提示+「去设置」; 有选区→只写选区内有星级的;
   无选区→先确认再对全库;
⑥ 重新识别范围记忆: 上次选择的「识别范围」跨次记忆(prefs.reidentify);
⑦ 今日收获卡入口(TL9): 工具菜单「导出」组末尾, 日期树日节点作日期传入;
⑧ TL10: 同步完成正文补 excluded_pending/reject/low_star(为0不显示);
⑨ 头部「过片」按钮: 无可见照片时置灰(TL3)。

自包含: 临时库与合成照片放 data/_tl_reorg_test/, 结束整个删除。
UI 照 verify_culling_fix.py 的现成写法构建时间线页面(真实窗口平台跑,
过程中会短暂弹出窗口; 对话框一律桩化应答, 不阻塞)。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_timeline_reorg.py
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_tl_reorg_test"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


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


class _FakeBox:
    """QMessageBox替身(按模块属性打桩): 记录弹窗, 程序化应答。"""

    Yes = 1
    No = 0
    Ok = 3
    Information = 4
    Warning = 5
    Question = 6
    AcceptRole = 7
    RejectRole = 8

    boxes = []            # 本次构造/弹出的弹窗
    next_answer = 1       # question返回值

    def __init__(self, *a, **k):
        # 调用形态: QMessageBox(parent) 手工 addButton, 或
        # 静态方法 information/question(parent, 标题, 正文)
        self._buttons = []
        self._clicked = None
        self.title_val = a[1] if len(a) > 1 else ""
        self.text_val = a[2] if len(a) > 2 else ""
        _FakeBox.boxes.append(self)

    def setWindowTitle(self, s):
        self.title_val = s

    def setText(self, s):
        self.text_val = s

    def addButton(self, text, role):
        b = {"text": text, "role": role}
        self._buttons.append(b)
        if not self._clicked:
            self._clicked = b   # 默认点第一个(去设置)
        return b

    def clickedButton(self):
        return self._clicked

    def exec(self):
        return 0

    @staticmethod
    def question(*a, **k):
        _FakeBox(*a)            # 记录正文供断言
        return _FakeBox.next_answer

    @staticmethod
    def information(*a, **k):
        _FakeBox(*a)
        return _FakeBox.Ok

    @staticmethod
    def warning(*a, **k):
        _FakeBox(*a)
        return _FakeBox.Ok


def run(app, holder):
    import app.ui.timeline.select_bar as sb_mod
    import app.ui.timeline.actions as act_mod
    from PySide6.QtCore import Signal
    from PySide6.QtWidgets import QComboBox, QWidget
    from app import i18n
    from app.core import prefs
    import app.media as media
    from app.db import Library

    import app.ui.confirm as confirm_mod
    real_mb = sb_mod.QMessageBox
    sb_mod.QMessageBox = _FakeBox
    real_amb = act_mod.QMessageBox
    act_mod.QMessageBox = _FakeBox
    # P0-1/P0-2: 写回/视频等入口经 confirm.ask_yes_no 弹框，该模块有自己的
    # QMessageBox 引用，需一并桩化，否则弹真实模态框阻塞测试。
    real_cmb = confirm_mod.QMessageBox
    confirm_mod.QMessageBox = _FakeBox

    class _Win(QWidget):
        worker = None
        pages = {}
        library_changed = Signal()
        switched = []

        def switch_to(self, key):
            self.switched.append(key)

        def start_recognition(self):
            pass

    win = _Win()

    lib = Library(LIB_DIR)
    holder["lib"] = lib           # 连接留给main收尾(settle之后再关)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    sid = lib.create_spot("测试鸟点", 40.0, 116.3, "测试")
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
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-05-{20 + i:02d} 08:00:00"))
        lib.add_records(pid, [{"species_code": kcode, "confidence": 0.9}])
        lib.set_photo_spot(pid, sid)
        return pid

    ids = [add() for _ in range(4)]
    from app.ui.timeline import TimelinePage
    page = TimelinePage(lib, win)
    page.resize(1400, 900)
    page.show()
    app.processEvents()
    page.refresh(force=True)
    app.processEvents()

    # ---------- [1] 一行筛选条: 三下拉+更多筛选, 顺序正确 ----------
    print("[1] 一行筛选条")
    fbar_widgets = [page.fbar.itemAt(i).widget()
                    for i in range(page.fbar.count())]
    fbar_widgets = [w for w in fbar_widgets if w is not None]
    head = [w for w in fbar_widgets if w in
            (page.rating_filter, page.pick_filter, page.spot_filter,
             page.more_filter_btn)]
    check(head == [page.rating_filter, page.pick_filter, page.spot_filter,
                   page.more_filter_btn],
          "首行顺序=星级·选片·鸟点·更多筛选")
    check(not any(w in (page.tag_filter, page.col_filter, page.conf_filter)
                  for w in fbar_widgets),
          "标签/作品集/识别把握不在首行(收进面板)")
    check(page.rating_filter.itemText(0) == "星级: 全部"
          and page.conf_filter.itemText(0) == "识别把握: 全部",
          "下拉用词按术语表(星级/识别把握)")
    check(page.more_filter_btn.text() == "更多筛选",
          "「更多筛选」按钮文字")

    # ---------- [2] 更多筛选面板: 三个低频下拉收进弹层 ----------
    print("[2] 更多筛选面板")
    page._show_more_filters()
    app.processEvents()
    panel = getattr(page, "_more_panel", None)
    check(panel is not None and panel.isVisible(), "「更多筛选」弹出面板可见")
    in_panel = set(panel.findChildren(QComboBox))
    check({page.tag_filter, page.col_filter, page.conf_filter} <= in_panel,
          "标签/作品集/识别把握三个下拉在面板里")
    panel.close()
    app.processEvents()

    # ---------- [3] 活动筛选胶囊: 增/删/清除全部 ----------
    print("[3] 活动筛选胶囊")

    def extras():
        """fbar里胶囊段(排除四个常驻控件)。"""
        fixed = {id(page.rating_filter), id(page.pick_filter),
                 id(page.spot_filter), id(page.more_filter_btn),
                 id(page.sort_combo)}
        out = []
        for i in range(page.fbar.count()):
            w = page.fbar.itemAt(i).widget()
            if w is not None and id(w) not in fixed:
                out.append(w)
        return out

    page.rating_filter.setCurrentIndex(4)   # ★4+
    app.processEvents()
    txts = [w.text() for w in extras()]
    check(txts == ["★4+ ×", "清除全部"],
          f"生效筛选出胶囊+清除全部 (得{txts})")
    page.pick_filter.setCurrentIndex(1)     # 保留
    app.processEvents()
    txts = [w.text() for w in extras()]
    check(txts == ["★4+ ×", "保留 ×", "清除全部"],
          f"两枚胶囊并排 (得{txts})")
    extras()[0].click()                     # 点「★4+ ×」
    app.processEvents()
    check(page.rating_filter.currentIndex() == 0,
          "点胶囊×清除该项筛选")
    txts = [w.text() for w in extras()]
    check(txts == ["保留 ×", "清除全部"],
          f"只剩保留胶囊 (得{txts})")
    page._clear_all_filters()
    app.processEvents()
    check(page.pick_filter.currentIndex() == 0
          and not page._active_filters() and not extras(),
          "「清除全部」还原六维, 胶囊消失")
    check(not page._view_narrowed and len(page._visible_ids) == 4,
          "清除后口径恢复全库")

    # ---------- [4] 多选工具条结构(TL6/R6 两行) ----------
    print("[4] 多选工具条结构(R6 两行)")
    from PySide6.QtWidgets import QPushButton
    page._toggle_select()
    app.processEvents()
    sb = page.sel_bar.layout()
    r1 = getattr(page, "sel_row1_lay", None)
    r2 = getattr(page, "sel_row2_lay", None)
    check(r1 is not None and r2 is not None
          and sb.count() == 2 and sb.itemAt(0).layout() is r1
          and sb.itemAt(1).layout() is r2,
          "工具条=两行 FlowLayout(第 1 行在上、第 2 行在下)")

    def _flow_widgets(flow):
        out = []
        for i in range(flow.count()):
            it = flow.itemAt(i)
            w = it.widget() if it is not None else None
            if w is None or w.isHidden():
                continue
            out.append(w)
        return out

    def _flat_buttons(flow):
        out = []

        def walk(w):
            if isinstance(w, QPushButton):
                out.append(w)
                return
            lay = w.layout()
            if lay is None:
                return
            for j in range(lay.count()):
                it = lay.itemAt(j)
                if it is not None and it.widget() is not None:
                    walk(it.widget())

        for w in _flow_widgets(flow):
            if w is page.sel_fill:
                continue
            walk(w)
        return out

    r1_ws = [w for w in _flow_widgets(r1) if w is not page.sel_fill]
    want_r1 = [page.sel_count, page.all_btn, page.date_btn,
               page.auto_rerate_btn, page.sel_hint, page.sel_exit_group]
    check(r1_ws == want_r1,
          f"第 1 行成员=计数·全选·按日期·重新自动评星·快捷键提示·退出组 "
          f"(得{[getattr(w, 'text', lambda: type(w).__name__)() for w in r1_ws]})")
    r1_all = [r1.itemAt(i).widget() for i in range(r1.count())
              if r1.itemAt(i).widget() is not None]
    check(page.sel_hidden_lbl in r1_all,
          "第 1 行包含隐藏项提示(无隐藏项时隐藏)")
    check(page.sel_hint.text() == "1~5 打星 · K/P/X/U 选片",
          f"第 1 行快捷键提示 (得{page.sel_hint.text()!r})")
    r1_btns = [page.all_btn, page.date_btn, page.auto_rerate_btn,
               page.cancel_sel_btn, page.done_btn]
    check(_flat_buttons(r1) == r1_btns,
          f"第 1 行按钮顺序=全选·按日期·重新自动评星·取消选择·结束选择 "
          f"(得{[b.text() for b in _flat_buttons(r1)]})")
    check(page.done_btn.text() == "结束选择" and page.cancel_sel_btn.text()
          == "取消选择", f"退出按钮改名 (得{page.done_btn.text()!r}/"
          f"{page.cancel_sel_btn.text()!r})")
    order = _flat_buttons(r2)
    want = [page.mark_btn, page.species_btn, page.selshare_btn,
            page.spot_btn, page.col_btn, page.cull_sel_btn,
            page.more_btn, page.quar_btn, page.rm_btn]
    check(order == want,
          f"第 2 行动作顺序=标记·改鸟种·分享卡·设置鸟点·加入作品集·过片·"
          f"更多·隔离区·移除 (得{[w.text() for w in order]})")
    check(page.mark_btn.objectName() == "Primary", "「标记」为主按钮样式")
    check(not hasattr(page, "rere_btn"), "「重新识别」不再是独立主按钮")
    mm_txts = [a.text() for a in page.more_btn.menu().actions()]
    check(mm_txts == ["采纳所选建议星（0）", "重新识别…", "写回XMP",
                      "把星级写回照片…", "识别视频帧…"],
          f"「更多▾」五项(含 P1-8 批量采纳建议星) (得{mm_txts})")
    m_txts = [a.text() for a in page.mark_btn.menu().actions()]
    check(m_txts == ["保留 (K)", "待定 (P)", "拒绝 (X)", "清除标记 (U)",
                     "", "★", "★★", "★★★", "★★★★", "★★★★★",
                     "清除星级 (0)"],
          "「标记」菜单内容沿用现状")
    check(page.species_btn.text() == "改鸟种…"
          and page.cull_sel_btn.text() == "过片…",
          "「改鸟种…」「过片…」按钮在位")
    check(page.sel_exit_group is not None
          and r1.itemAt(r1.count() - 1).widget() is page.sel_exit_group,
          "退出按钮组在第 1 行最右")
    page._toggle_select()
    app.processEvents()

    # ---------- [5] 头部「过片」按钮: 无可见照片时置灰(TL3) ----------
    print("[5] 头部过片按钮")
    tl_order = [p["id"] for v in lib.timeline().values() for p in v]
    check(page.cull_btn.isEnabled() and page._visible_order == tl_order
          and sorted(page._visible_order) == sorted(ids),
          "有可见照片: 「过片」可用, 范围=全部可见按显示顺序")
    lib.set_rating(ids, 5)
    page.rating_filter.setCurrentIndex(6)   # 未评星
    app.processEvents()
    check(not page._visible_ids and not page.cull_btn.isEnabled(),
          "筛选后无可见照片 → 「过片」置灰")
    page._clear_all_filters()
    app.processEvents()
    check(page.cull_btn.isEnabled(), "恢复后「过片」可用")

    # ---------- [6] 写回入口三种情况(TL7) ----------
    print("[6] 写回入口")
    lib.set_setting("rating_writeback", "0")
    _FakeBox.boxes = []
    page._batch_writeback_ratings()
    app.processEvents()
    off_box = _FakeBox.boxes[-1] if _FakeBox.boxes else None
    btn_txts = [b["text"] for b in off_box._buttons] if off_box else []
    check(btn_txts == ["去设置", "取消"],
          f"开关没开 → 提示并给「去设置」 (得{btn_txts})")
    check(win.switched and win.switched[-1] == "settings",
          "点「去设置」切到设置页")

    # 有选区: 只写选区内库内有星级的照片
    lib.set_setting("rating_writeback", "1")
    page._toggle_select()
    page._selected = {ids[0], ids[1]}
    lib.set_rating([ids[0]], 3)
    lib.set_rating([ids[1]], 0)     # ids[1]无星级 → 不在写回目标里
    _FakeBox.boxes = []
    page._batch_writeback_ratings()
    app.processEvents()
    _confirm = _FakeBox.boxes[0] if _FakeBox.boxes else None
    check(len(_FakeBox.boxes) == 2 and _confirm is not None
          and _confirm.title_val == "把星级写回照片"
          and "写进照片文件" in _confirm.text_val,
          "选区写回: 先弹确认框再写回 "
          f"(得{[b.title_val for b in _FakeBox.boxes]})")
    done = _FakeBox.boxes[-1] if _FakeBox.boxes else None
    check(done is not None and done.text_val.startswith("成功 1"),
          f"选区写回: 只写有星级的1张 (得「{done.text_val if done else '无'}」)")
    from app.core.xmp_write import read_xmp
    x = read_xmp(lib.conn.execute(
        "SELECT path FROM photos WHERE id=?", (ids[0],)).fetchone()["path"])
    check(x is not None and "Rating" in x
          and "3" in x.replace("'", '"'),
          "星级3写进照片文件XMP")
    # 无选区: 先确认再对全库
    lib.set_rating([ids[1]], 4)     # 还原成4张都有星级
    page._selected.clear()
    page._sync_sel_ui()
    _FakeBox.next_answer = _FakeBox.No
    _FakeBox.boxes = []
    page._batch_writeback_ratings()
    check(len(_FakeBox.boxes) == 1 and "全库 4 张" in _FakeBox.boxes[0].text_val,
          "无选区先确认「对全库 N 张有星级的照片写回?」")
    _FakeBox.next_answer = _FakeBox.Yes
    _FakeBox.boxes = []
    page._batch_writeback_ratings()
    done = _FakeBox.boxes[-1] if _FakeBox.boxes else None
    check(done is not None and done.text_val.startswith("成功 4"),
          f"应答Yes后全库4张都写回 (得「{done.text_val if done else '无'}」)")
    page._toggle_select()
    app.processEvents()

    # ---------- [7] 重新识别范围记忆(TL8) ----------
    print("[7] 重新识别范围记忆")
    from PySide6.QtWidgets import QDialog
    real_exec = QDialog.exec
    seen_scope = []

    def fake_exec(self_dlg):
        for cmb in self_dlg.findChildren(QComboBox):
            if cmb.findData("all") >= 0:
                seen_scope.append(cmb.currentData())   # 记住预选
                cmb.setCurrentIndex(cmb.findData("all"))
                break
        return True

    QDialog.exec = fake_exec
    try:
        page._toggle_select()
        page._selected = {ids[0], ids[1]}
        page._sync_sel_ui()
        page._batch_rerecognize()
        app.processEvents()
        check(prefs.recall(lib, "reidentify").get("scope") == "all",
              "本次选择「全量」→ 跨次记忆(reidentify.scope=all)")
        check(seen_scope and seen_scope[0] == "pending",
              f"记忆前默认预选=增量 (得{seen_scope[:1]})")
        seen_scope.clear()
        page._selected = {ids[2], ids[3]}
        page._sync_sel_ui()
        page._batch_rerecognize()
        check(seen_scope and seen_scope[0] == "all",
              f"再开对话框预选上次范围「全量」 (得{seen_scope[:1]})")
    finally:
        QDialog.exec = real_exec
    page._toggle_select()
    app.processEvents()

    # ---------- [8] 今日收获卡入口(TL9) ----------
    print("[8] 今日收获卡入口")
    import app.ui.day_card_dialog as dcd
    day_calls = []
    real_open = getattr(dcd, "open_day_card_dialog", None)
    dcd.open_day_card_dialog = lambda lib_, win_, date=None, parent=None: \
        day_calls.append(date)
    btn = page._build_tools_button()
    tools_txts = [a.text() for a in btn.menu().actions()]
    check("今日收获卡…" in tools_txts,
          f"工具菜单里有「今日收获卡…」 (得{tools_txts})")
    page._chips_key = "2026-05|21"
    page._open_day_card()
    check(day_calls and day_calls[-1] == "2026-05-21",
          f"日节点 → 日期传入 (得{day_calls[-1:]})")
    page._chips_key = "2026-05"
    page._open_day_card()
    check(day_calls[-1] is None, "月节点 → date=None")
    page._chips_key = None
    page._open_day_card()
    check(day_calls[-1] is None, "没点过树 → date=None")
    if real_open is not None:
        dcd.open_day_card_dialog = real_open

    # ---------- [9] TL10: 完成正文补三个排除数 ----------
    print("[9] TL10 完成正文")
    from app.ui.timeline.actions import site_sync_done_text
    txt = site_sync_done_text(
        {"species": 3, "thumb": 10, "excluded_species": 2,
         "excluded_pending": 2, "excluded_reject": 0,
         "excluded_low_star": 3},
        {"project_url": "u", "url": ""})
    check("另有 2 个识别把握低的鸟种未上站" in txt, "原有识别把握低句保留")
    check("因标记为待定未上站 2 张" in txt, "待定排除数显示")
    check("因星级只有 1~2 星未上站 3 张" in txt, "低星排除数显示")
    check("拒绝未上站" not in txt, "为0的项(拒绝)不显示")
    txt0 = site_sync_done_text(
        {"species": 3, "thumb": 10},
        {"project_url": "u", "url": ""})
    check("未上站" not in txt0, "三个数全为0 → 一句都不显示")
    # 「静态站…」完成提示同一套文案(桩化 build_site 与目录选择)
    import app.core.static_site as ss_mod
    from PySide6.QtWidgets import QFileDialog
    real_bsite = ss_mod.build_site
    real_ged = QFileDialog.getExistingDirectory
    ss_mod.build_site = lambda lib_, dest: {
        "species": 1, "thumb": 4, "dest": str(dest),
        "excluded_pending": 1, "excluded_reject": 0, "excluded_low_star": 2}
    QFileDialog.getExistingDirectory = staticmethod(
        lambda *a, **k: str(LIB_DIR / "site_out"))
    _FakeBox.boxes = []
    try:
        page._open_site()
        app.processEvents()
        sbox = _FakeBox.boxes[-1] if _FakeBox.boxes else None
        s_txt = sbox.text_val if sbox else ""
        check("因标记为待定未上站 1 张" in s_txt
              and "因星级只有 1~2 星未上站 2 张" in s_txt
              and "拒绝未上站" not in s_txt,
              "「静态站…」完成提示同样补三个数(0不显示)")
    finally:
        ss_mod.build_site = real_bsite
        QFileDialog.getExistingDirectory = real_ged

    # ---------- [10] WP-Q接口不变: filters_state/set_filters ----------
    print("[10] WP-Q接口不变")
    page.set_filters(rating_min=3)
    app.processEvents()
    st = page.filters_state()
    check(st.get("rating") == 3 and page.rating_filter.currentIndex() == 3,
          f"set_filters(rating_min=3) 生效 (得{st.get('rating')})")
    page.apply_filters_state({"rating": None, "pick": "keep",
                              "conf": "ge80", "tag": None,
                              "collection": None, "spot": None})
    app.processEvents()
    st = page.filters_state()
    check(st.get("rating") is None and st.get("pick") == "keep"
          and st.get("conf") == "ge80",
          f"apply_filters_state 往返一致 (得{st})")
    page._clear_all_filters()
    app.processEvents()

    # ---------- [11] 静态检查 ----------
    print("[11] 静态检查")
    sb_mod.QMessageBox = real_mb
    act_mod.QMessageBox = real_amb
    confirm_mod.QMessageBox = real_cmb
    import subprocess
    for script in ("tools/check_i18n_static.py", "tools/check_undef_names.py",
                   "tools/check_dead_code.py"):
        r = subprocess.run([sys.executable, "-X", "utf8", str(PROJ / script)],
                           capture_output=True, cwd=str(PROJ))
        out = ((r.stdout or b"").decode("utf-8", "replace")
               + (r.stderr or b"").decode("utf-8", "replace")).strip()
        print(out if out else f"({script}: 无输出)")
        check(r.returncode == 0, f"{script} 退出码={r.returncode}")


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
    holder = {}
    try:
        run(app, holder)
    finally:
        settle_before_exit()   # 先排空事件(防resize防抖在关库后再refresh)
        lib = holder.get("lib")
        if lib is not None:
            try:
                lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                lib.conn.close()
            except Exception:
                pass
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
