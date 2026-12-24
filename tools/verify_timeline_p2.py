# -*- coding: utf-8 -*-
"""阶段4 时间线/网格/批量类 P2 验证(2026-12-25):
P2-3 时间树「全部照片」根节点 / 鸟种墙作用域回全库;
P2-4 PhotoGridItem tooltip / hover / StrongFocus / 方向键 / Enter / 占位图标;
P2-5 鸟种详情/鸟点详情「在时间线查看」+ set_filters(species/spot);
P2-11 多选工具条第1行快捷键 Hint(宽窗显示/860窄窗让位);
P2-13 加入作品集弹层=完整可搜索/可滚动列表(无前12限制);
P2-14 排序下拉(只改视图顺序不改数据);
P2-16 工具菜单「自动预选…」(以选区/当前可见为范围);
P2-17 写回星级/XMP 取消/未完成文案区分 成功/跳过/未处理。

自包含: 临时库 data/_tl_p2_test, 结束删除。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_timeline_p2.py
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

from PySide6.QtCore import Qt, QEvent
from PySide6.QtGui import QKeyEvent, QColor
from PySide6.QtWidgets import QApplication, QWidget

app = QApplication([])
from app import theme, i18n
theme.apply_theme(app, "light")
i18n.set_lang("zh")

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def settle(n=4):
    for _ in range(n):
        app.processEvents()


D = PROJ / "data" / "_tl_p2_test"
if D.exists():
    shutil.rmtree(D)
D.mkdir(parents=True)

from PIL import Image
import app.media as media
from app.db import Library
from app.theme.widgets import PhotoGridItem
from app.ui.timeline import TimelinePage

lib = Library(D)
lib.fill_species()
lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
codes = [r["code"] for r in lib.conn.execute(
    "SELECT code FROM species ORDER BY code LIMIT 3").fetchall()]
A, B, C = codes
spot_name = "P2验证鸟点"
sid = lib.create_spot(spot_name, 40.0, 116.3, "测试")

# 16 张: 4月1~5日(id1-5), 5月1~10日(id6-15), 最后导入一张4月20日(id16)
plan = []
ratings = [0, 5, 2, 4, 1, 3, 0, 5, 1, 4, 2, 0, 5, 3, 1, 0]
picks = ["", "keep", "pending", "reject", "keep",
         "pending", "", "keep", "reject", "keep", "",
         "pending", "reject", "keep", "", ""]
for d in range(1, 6):
    plan.append((f"2026-04-{d:02d} 08:00:00", [A, B, C, A, B][d - 1]))
for d in range(1, 11):
    plan.append((f"2026-05-{d:02d} 08:00:00",
                 [A, B, A, C, B, A, C, A, B, C][d - 1]))
plan.append(("2026-04-20 08:00:00", A))
assert len(plan) == 16

ids = []
code_of = {}
for i, (dt, code) in enumerate(plan):
    p = D / f"bird_{i:02d}.jpg"
    Image.new("RGB", (320, 240), (80 + i * 7, 110, 145)).save(p, "JPEG")
    pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 320, 240, bid)
    lib.conn.execute(
        "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)", (pid, dt))
    lib.add_records(pid, [{"species_code": code, "confidence": 0.9}])
    lib.conn.execute("UPDATE photos SET rating=?, pick=? WHERE id=?",
                     (ratings[i], picks[i], pid))
    ids.append(pid)
    code_of[pid] = code
lib.set_photos_spot(ids[:6], sid)      # 鸟点覆盖 4月5张 + 5月1日1张
lib.conn.commit()
assert len(ids) == 16 and len(set(ids)) == 16

page = TimelinePage(lib, None)
page.resize(1400, 900)
page.show()
settle()
page.refresh(force=True)
settle(6)


def tree_item(key):
    from PySide6.QtWidgets import QTreeWidgetItemIterator
    it = QTreeWidgetItemIterator(page.tree_nav)
    while it.value() is not None:
        if it.value().data(0, Qt.UserRole) == key:
            return it.value()
        it += 1
    return None


# ================= P2-3 鸟种墙全库重置根节点 =================
print("\n[P2-3] 时间树「全部照片」根节点 / 鸟种墙作用域回全库")
root = tree_item("__all__")
check(root is not None and "全部照片" in root.text(0)
      and "16" in root.text(0),
      f"树根节点=全部照片 · 16 张 ({root.text(0) if root else None})")
check(page._chips_key is None and page._chips_all is False
      and not page.chips_card.isVisible(),
      "启动: 未点树 → 胶囊墙隐藏")
may_month = tree_item("2026-05")
check(may_month is not None, "树里有 2026-05 月节点")
page._on_tree_click(may_month, 0)
settle()
check(page._chips_key == "2026-05" and page._chips_all is False
      and len(page._scope_rows()) == 10,
      f"点5月: 胶囊范围=5月10张 (实际{len(page._scope_rows())})")
check(page.chips_card.isVisible() and page._chips_tip.isVisible(),
      "点月→胶囊墙可见")
day_item = tree_item("2026-05|01")
check(day_item is not None, "树里有 2026-05|01 日节点")
page._on_tree_click(day_item, 0)
settle()
check(page._group_level == "day" and page._group_day == "2026-05-01",
      f"点日→day分组 ({page._group_level}/{page._group_day})")
root = tree_item("__all__")
page._on_tree_click(root, 0)
settle()
check(page._chips_key is None and page._chips_all is True
      and page._group_level == "month" and page._group_day is None,
      f"点根节点: _chips_key复位全库/month分组 "
      f"(key={page._chips_key}, all={page._chips_all}, "
      f"level={page._group_level})")
check(page._visible_ids == set(ids),
      f"根节点→全部16张可见 (实际{len(page._visible_ids)})")
check(page.chips_card.isVisible() and page._chips_total == 3
      and not page._chips_active_row.isVisible(),
      f"根节点→胶囊墙按全库统计 3 种 (实际{page._chips_total})")

# 月范围里筛鸟种 → 点根节点回全库仍只筛该种(范围=全库)
page._on_tree_click(tree_item("2026-05"), 0)
settle()
page._pick_species(A)
settle()
check(page._visible_ids
      == {pid for pid in ids if code_of[pid] == A
          and plan[ids.index(pid)][0].startswith("2026-05")},
      "5月范围筛鸟种A=当月3张")
page._on_tree_click(tree_item("__all__"), 0)
settle()
expect_a = {pid for pid in ids if code_of[pid] == A}
check(page._tl_sp == A and page._chips_key is None
      and page._chips_all is True and page._visible_ids == expect_a,
      f"点根节点→鸟种A范围恢复全库 {len(expect_a)} 张 "
      f"(实际{len(page._visible_ids)})")
check(page._chips_active_row.isVisible()
      and f"×{len(expect_a)}" in page._chips_active.text(),
      f"正在只看×N=全库张数 ({page._chips_active.text()})")
page._clear_all_filters()
settle()

# ================= P2-4 网格 tooltip/hover/焦点/占位 =================
print("\n[P2-4] PhotoGridItem tooltip / hover / 焦点 / 键盘 / 占位图标")
page._scroll_to_photo(ids[5])          # 5月1日(有鸟点)
page._update_visible_blocks()
settle()
it = page._grid_items.get(ids[5])
check(it is not None and it.toolTip() != "", "5月1日格子已物化且有 tooltip")
if it is not None:
    tip = it.toolTip()
    check("bird_05.jpg" in tip and "2026-05-01 08:00" in tip
          and "鸟种：" in tip and spot_name in tip,
          f"tooltip 含文件名/拍摄时间/鸟种/鸟点 ({tip!r})")
    check(it.focusPolicy() == Qt.FocusPolicy.StrongFocus,
          "格子 focusPolicy=StrongFocus")
    # hover 高亮: enter/leave 切换 _hover(发送 Qt 事件走完整路径)
    QApplication.sendEvent(it, QEvent(QEvent.Type.Enter))
    check(it._hover is True, "鼠标进入→hover 状态")
    QApplication.sendEvent(it, QEvent(QEvent.Type.Leave))
    check(it._hover is False, "鼠标离开→hover 清除")
    # 方向键: emit move_requested → 网格按显示顺序移动到相邻格
    order = list(page._order_ids)
    nav_pid = order[0]
    page._scroll_to_photo(nav_pid)
    page._update_visible_blocks()
    settle()
    nav_it = page._grid_items.get(nav_pid)
    check(nav_it is not None, "网格首格已物化(键盘导航用)")
    if nav_it is not None:
        idx = order.index(nav_pid)
        target = order[idx + 1]
        seen = []
        orig_focus = page._focus_grid_item
        page._focus_grid_item = lambda pid: seen.append(pid) or True
        try:
            nav_it.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress,
                                           Qt.Key.Key_Right, Qt.NoModifier))
        finally:
            page._focus_grid_item = orig_focus
        check(seen == [target],
              f"方向键右→移动到相邻格 ({seen} vs {target})")
        seen2 = []
        page._focus_grid_item = lambda pid: seen2.append(pid) or True
        try:
            nav_it.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress,
                                           Qt.Key.Key_Down, Qt.NoModifier))
        finally:
            page._focus_grid_item = orig_focus
        check(seen2 == [order[idx + page._cur_cols]],
              f"方向键下→移动一列 ({seen2} vs {order[idx + page._cur_cols]})")
    # Enter: 选择模式下翻转选中(浏览模式下同一路径开查看器)
    page._toggle_select()
    settle()
    page._scroll_to_photo(ids[5])
    page._update_visible_blocks()
    settle()
    it2 = page._grid_items.get(ids[5])
    check(page._select_mode and it2 is not None, "进入选择并重新物化格子")
    if it2 is not None:
        page._selected.clear()
        page._sync_sel_ui()
        it2.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress,
                                    Qt.Key.Key_Return, Qt.NoModifier))
        check(ids[5] in page._selected, "Enter→与左键同路径(选择模式翻转选中)")
    page._cancel_select()
    settle()

# 占位图标: pixmap=None 时抓图, 中心区域应出现非背景色的占位图形
ph_item = PhotoGridItem(None, label="", tile=120)
ph_item.resize(120, 140)
img = ph_item.grab().toImage()
bg = QColor(theme.BG)
diff = 0
for y in range(40, 80):
    for x in range(30, 90):
        c = img.pixelColor(x, y)
        if (abs(c.red() - bg.red()) + abs(c.green() - bg.green())
                + abs(c.blue() - bg.blue())) > 20:
            diff += 1
check(diff > 30, f"缩略图未生成→画占位图标(非空白) (差异像素{diff})")

# ================= P2-5 鸟种/鸟点详情「在时间线查看」 =================
print("\n[P2-5] 分类详情返回时间线上下文")
page.set_filters(species=A)
settle()
expect_a = {pid for pid in ids if code_of[pid] == A}
check(page._tl_sp == A and page._chips_key is None
      and page._chips_all is True and page._visible_ids == expect_a,
      f"set_filters(species=A) 只看A且范围复位全库 ({len(page._visible_ids)})")
day_item = tree_item("2026-05|01")
if day_item is not None:
    page._on_tree_click(day_item, 0)
    settle()
page._clear_all_filters()
settle()
# 从日聚焦状态叫 spot 也复位树范围
page._on_tree_click(tree_item("2026-05|01"), 0)
settle()
page.set_filters(spot=spot_name)
settle()
spot_ids = set(ids[:6])
check(page.spot_filter.currentData() == spot_name
      and page._group_level == "month" and page._group_day is None
      and page._visible_ids == spot_ids,
      f"set_filters(spot) 复位日聚焦并显示全库该鸟点 {len(spot_ids)} 张 "
      f"(实际{len(page._visible_ids)})")
page._clear_all_filters()
settle()

# 鸟种详情页按钮
class _Win(QWidget):
    pages = {}

    def __init__(self):
        super().__init__()
        self.calls = []

    def show_timeline_filtered(self, **kw):
        self.calls.append(kw)

win_s = _Win()
from app.ui.species_page import SpeciesPage
sp_page = SpeciesPage(lib, win_s)
sp_page.resize(1000, 700)
sp_page.show()
sp_page._open_detail(A)
settle()
check(hasattr(sp_page, "tl_btn") and sp_page.tl_btn.text() == "在时间线查看",
      "鸟种详情有「在时间线查看」按钮")
sp_page.tl_btn.click()
settle()
check(win_s.calls and win_s.calls[-1] == {"species": A},
      f"鸟种详情按钮→show_timeline_filtered(species=A) ({win_s.calls})")
sp_page.on_page_hidden() if hasattr(sp_page, "on_page_hidden") else None
sp_page.hide()
sp_page.deleteLater()
settle()

# 鸟点详情窗口按钮
from app.ui.map_page import SpotDetailDialog
win_m = _Win()
dlg = SpotDetailDialog(lib, win_m, sid)
dlg.show()
settle()
from PySide6.QtWidgets import QPushButton
btn_tl = next((b for b in dlg.findChildren(QPushButton)
               if b.text() == "在时间线查看"), None)
check(btn_tl is not None, "鸟点详情有「在时间线查看」按钮")
if btn_tl is not None:
    btn_tl.click()
    settle()
check(win_m.calls and win_m.calls[-1] == {"spot": spot_name},
      f"鸟点详情按钮→show_timeline_filtered(spot=鸟点) ({win_m.calls})")
dlg.deleteLater()
settle()

# ================= P2-11 快捷键提示(宽窗显示/860让位) =================
print("\n[P2-11] 多选工具条第1行快捷键提示")
page.resize(1400, 900)
settle()
page._toggle_select()
settle()
page._sync_sel_ui()
settle()
check(getattr(page, "sel_hint", None) is not None
      and page.sel_hint.text() == "1~5 打星 · K/P/X/U 选片"
      and page.sel_hint.isVisible(),
      "宽窗: 第1行显示快捷键 Hint")
page.resize(760, 900)
settle(8)
check(page.sel_hint.isHidden(),
      "窄窗(≈860主窗口等效内容宽): Hint 让位(不把退出组挤到第2行)")
page.resize(1400, 900)
settle(8)
check(page.sel_hint.isVisible(), "恢复宽窗: Hint 重新显示")
page._cancel_select()
settle()

# ================= P2-13 作品集弹层完整可搜索 =================
print("\n[P2-13] 加入作品集弹层: 全部列表 + 搜索 + 滚动")
cols_ids = []
for i in range(20):
    cols_ids.append(lib.collection_create(f"测试作品集{i:02d}"))
cols = lib.collections_list()
from app.ui.timeline.select_bar import _CollectionPickPopup
popup = _CollectionPickPopup(None, cols, 3)
check(popup.listw.count() == 20,
      f"列表列出全部20个作品集(无前12限制) (实际{popup.listw.count()})")
check(popup.listw.height() <= 260,
      f"列表高度封顶260可滚动 (高{popup.listw.height()})")
popup.search.setText("测试作品集19")
settle()
vis = [popup.listw.item(i) for i in range(popup.listw.count())
       if not popup.listw.item(i).isHidden()]
check(len(vis) == 1 and vis[0].text().startswith("测试作品集19"),
      f"搜索框过滤作品集 (可见{len(vis)})")
popup._choose_current()
check(popup.chosen_id == cols_ids[-1] and popup.wants_new is False,
      f"选中搜索结果→返回作品集id ({popup.chosen_id})")
popup2 = _CollectionPickPopup(None, cols, 3)
popup2._choose_new()
check(popup2.wants_new is True and popup2.chosen_id is None,
      "「新建作品集…」保持原入口")
called = []
orig_exec = _CollectionPickPopup.exec
_CollectionPickPopup.exec = lambda self: called.append(len(self._cols)) or 0
try:
    page._selected = set(ids[:2])
    page._sync_sel_ui()
    page._add_to_collection_ids(list(ids[:2]), page.col_btn)
finally:
    _CollectionPickPopup.exec = orig_exec
    page._selected.clear()
    page._sync_sel_ui()
check(called and called[-1] == 20,
      f"「加入作品集」入口打开完整列表弹层(20个) ({called})")

# ================= P2-14 时间线排序 =================
print("\n[P2-14] 排序下拉(只改视图顺序不改数据)")
photo_cols = ("id,rating,pick,auto_rating,auto_reason,group_id,spot_id")
snap_before = [tuple(r) for r in lib.conn.execute(
    f"SELECT {photo_cols} FROM photos ORDER BY id").fetchall()]
check(page.sort_combo.count() == 5
      and page.sort_combo.currentData() == "time_desc",
      f"排序下拉5档默认拍摄时间倒序 (count={page.sort_combo.count()})")
default_order = [p["id"] for v in lib.timeline().values() for p in v]
check(page._visible_order == default_order,
      "默认排序=lib.timeline原顺序")


def apply_sort(mode):
    idx = page.sort_combo.findData(mode)
    page.sort_combo.setCurrentIndex(idx)
    settle(6)
    return list(page._visible_order)


def plan_info(pid):
    i = ids.index(pid)
    return plan[i][0], ratings[i], picks[i]


order_asc = apply_sort("time_asc")
expect_asc = [pid for pid, _dt, _r, _k in
              sorted(zip(ids, [p[0] for p in plan], ratings, picks),
                     key=lambda x: (x[1], x[0]))]
check(order_asc == expect_asc,
      f"拍摄时间正序=旧→新 ({order_asc[:3]}…{order_asc[-2:]})")

order_rating = apply_sort("rating_desc")
# 独立期望: 月块默认顺序, 月内评分降序 + 同分拍摄时间降序
months_map = {}
for pid in ids:
    months_map.setdefault(plan_info(pid)[0][:7], []).append(pid)
month_keys = sorted(months_map, reverse=True)
expect_rating = []
for ym in month_keys:
    rows = sorted(months_map[ym],
                  key=lambda p: (-ratings[ids.index(p)],
                                 tuple(-ord(c) for c in plan_info(p)[0]),
                                 -p))
    expect_rating.extend(rows)
check(order_rating == expect_rating,
      "星级排序: 月内高→低, 同分拍摄时间新→旧")

order_keep = apply_sort("keep")
prio_map = {"keep": 0, "pending": 1, "reject": 2, "": 3}
expect_keep = []
for ym in month_keys:
    rows = sorted(months_map[ym],
                  key=lambda p: (prio_map[picks[ids.index(p)]],
                                 tuple(-ord(c) for c in plan_info(p)[0]),
                                 -p))
    expect_keep.extend(rows)
check(order_keep == expect_keep,
      "保留状态排序: 保留→待定→拒绝→未标(同档时间新→旧)")

order_import = apply_sort("import_desc")
max_id = {ym: max(months_map[ym]) for ym in month_keys}
expect_import = []
for ym in sorted(months_map, key=lambda k: -max_id[k]):
    expect_import.extend(sorted(months_map[ym], reverse=True))
check(order_import == expect_import,
      f"导入顺序: 最近导入月在前, 月内id降序 ({order_import[:3]}…)")

apply_sort("time_desc")
snap_after = [tuple(r) for r in lib.conn.execute(
    f"SELECT {photo_cols} FROM photos ORDER BY id").fetchall()]
check(snap_before == snap_after, "排序只改视图顺序, photos表逐行不变")

# ================= P2-16 工具菜单自动预选入口 =================
print("\n[P2-16] 工具菜单「自动预选…」范围=选区/可见")
btn = page._build_tools_button()
acts = btn.menu().actions()
a_auto = next((a for a in acts if a.text() == "自动预选…"), None)
check(a_auto is not None and bool(a_auto.toolTip()),
      "工具菜单有「自动预选…」且带提示")
import app.ui.auto_cull_dialog as acd_mod
orig_acd = acd_mod.AutoCullDialog
seen_auto = []


class _AutoStub:
    def __init__(self, lib_, win_, ids_, parent=None):
        seen_auto.append(list(ids_))
        self.plan = None

    def exec(self):
        return 0


acd_mod.AutoCullDialog = _AutoStub
try:
    page._selected = {ids[0], ids[2]}
    page._sync_sel_ui()
    page._open_auto_cull()
    vis_order = page._visible_order
    expect_sel = [p for p in vis_order if p in {ids[0], ids[2]}]
    expect_sel += sorted({ids[0], ids[2]} - set(expect_sel))
    check(seen_auto and seen_auto[-1] == expect_sel,
          f"有选区→自动预选范围=选区(显示顺序) ({seen_auto[-1:]})")
    page._selected.clear()
    page._sync_sel_ui()
    page._open_auto_cull()
    check(len(seen_auto) == 2 and seen_auto[-1] == list(page._visible_order),
          f"无选区→范围=当前可见照片 ({len(seen_auto[-1])}张)")
finally:
    acd_mod.AutoCullDialog = orig_acd
    page._selected.clear()
    page._sync_sel_ui()

# ================= P2-17 写回取消/未完成文案 =================
print("\n[P2-17] 写回取消/未完成清单")
from app.ui.timeline import select_bar as sb_mod
from app.core import rating_sync
from app.core import xmp_write
check(sb_mod._writeback_counts_text(2, 1, 3)
      == "成功 2 / 跳过 1 / 未处理 3",
      f"文案: 成功/跳过/未处理 ({sb_mod._writeback_counts_text(2, 1, 3)})")
check(sb_mod._writeback_counts_text(2, 1, 3, 4)
      == "成功 2 / 跳过 1 / 未处理 3 / 失败 4",
      "有失败时末尾补失败数")

# 星级写回: 模拟取消(3 张目标只写了 1 张) → 标题未完成 + 未处理2
cap = []
orig_info = sb_mod.QMessageBox.information
orig_ask = sb_mod.ask_yes_no
orig_wb = rating_sync.write_back_batch
from PySide6.QtWidgets import QProgressDialog
orig_was = QProgressDialog.wasCanceled
lib.set_setting("rating_writeback", "1")
for pid in ids[:3]:
    lib.set_rating([pid], 3)
lib.conn.commit()
page._selected = set(ids[:3])
page._sync_sel_ui()
sb_mod.QMessageBox.information = staticmethod(
    lambda parent, title, text, *a, **k: cap.append((title, text)) or 0)
sb_mod.ask_yes_no = lambda *a, **k: True
rating_sync.write_back_batch = lambda lib_, targets, **k: {
    "ok": 1, "failed": 0, "skipped": 0}
QProgressDialog.wasCanceled = lambda self: True
try:
    page._batch_writeback_ratings()
finally:
    sb_mod.QMessageBox.information = orig_info
    sb_mod.ask_yes_no = orig_ask
    rating_sync.write_back_batch = orig_wb
    QProgressDialog.wasCanceled = orig_was
check(bool(cap) and cap[-1][0] == "星级写回未完成"
      and cap[-1][1] == "成功 1 / 跳过 0 / 未处理 2",
      f"星级写回取消→标题未完成+未处理2 ({cap[-1:]})")

# XMP 写回: 第2张前取消(3张只处理1张) → 标题未完成 + 未处理2
cap.clear()
lib.set_setting("xmp_writeback", "1")
orig_xmp = xmp_write.maybe_write_for_photo_detail
xmp_calls = []


def _fake_xmp(lib_, pid):
    xmp_calls.append(pid)
    return {"ok": True, "reason": "", "detail": ""}


xmp_write.maybe_write_for_photo_detail = _fake_xmp
cnt = {"n": 0}


def _cancel_after_one(self):
    cnt["n"] += 1
    return cnt["n"] > 1


sb_mod.QMessageBox.information = staticmethod(
    lambda parent, title, text, *a, **k: cap.append((title, text)) or 0)
sb_mod.ask_yes_no = lambda *a, **k: True
QProgressDialog.wasCanceled = _cancel_after_one
try:
    page._batch_write_xmp()
finally:
    sb_mod.QMessageBox.information = orig_info
    sb_mod.ask_yes_no = orig_ask
    xmp_write.maybe_write_for_photo_detail = orig_xmp
    QProgressDialog.wasCanceled = orig_was
check(bool(cap) and cap[-1][0] == "XMP 写回未完成"
      and cap[-1][1].startswith("成功 1 / 跳过 0 / 未处理 2"),
      f"XMP取消→标题未完成+未处理2 ({cap[-1:]})")

# ================= 收尾 =================
page.on_page_hidden() if hasattr(page, "on_page_hidden") else None
page._thumb_shutdown()
page.hide()
settle()
lib.close()
try:
    shutil.rmtree(D)
    print("\n夹具库已删除:", D)
except OSError as e:
    print("\n夹具库删除失败(需手工清理):", D, e)
    FAILED["v"] = True
print()
print("FAILED" if FAILED["v"] else "ALL PASS")
sys.exit(1 if FAILED["v"] else 0)
