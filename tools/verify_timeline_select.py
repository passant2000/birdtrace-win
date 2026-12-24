# -*- coding: utf-8 -*-
"""时间线：树删除后刷新 / 按日期选择(含_by_date对话框) / Shift范围选择 /
重新链接(_relink) 验证。一律用 data/ 下合成夹具库(硬约束: 任何脚本不得
指向用户真实图库)。"""
import sys
import shutil
from pathlib import Path

sys.path.insert(0, ".")
from PySide6.QtWidgets import QApplication, QLabel
from PySide6.QtCore import Qt, QEventLoop, QTimer

app = QApplication([])
from app import theme, i18n
theme.apply_theme(app, "light")
i18n.set_lang("zh")
from app.db import Library
from app.ui.timeline import TimelinePage

D = Path("data/_timeline_feature_check")
if D.exists():
    shutil.rmtree(D)
D.mkdir(parents=True)

def _seed_synthetic(lib_d: Path, n: int = 30):
    """源库为空时的合成库兜底(2026-11-05: 用户正式测试库清空后脚本
    无法运行——外部依赖脆弱, 补自洽路径)。"""
    from PIL import Image
    lib2 = Library(lib_d)
    lib2.fill_species()
    codes = [r["code"] for r in lib2.conn.execute(
        "SELECT code FROM species LIMIT 3").fetchall()]
    lib2.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib2.conn.execute("SELECT id FROM batches").fetchone()["id"]
    import app.media as media
    for i in range(n):
        p = lib_d / "src" / f"t{i}.jpg"
        p.parent.mkdir(exist_ok=True)
        im = Image.new("RGB", (320, 240), (80 + i * 3 % 120, 110, 150))
        im.save(p, "JPEG")
        pid = lib2.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                             p.stat().st_mtime, 320, 240, bid)
        lib2.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-10-{20 + i % 5:02d} 10:00:00"))
        lib2.add_records(pid, [{"species_code": codes[i % 3],
                                "confidence": 0.8}])
    lib2.conn.commit()
    lib2.close()


# 一律合成夹具库: 用户真库会被清空/变化, 且大库多次全量重建在offscreen下
# 会偶发Qt access violation(2026-11-05); 硬约束亦要求不指向真实图库
_seed_synthetic(D)
lib = Library(D)

page = TimelinePage(lib, None)
page.resize(1400, 900)
page.show()


def settle(ms=300):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


CHECKS = []


def check(cond, msg):
    """新增分区用 check 记录(不中断); 末尾汇总 ALL PASS/FAILED+退出码。"""
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    CHECKS.append((msg, bool(cond)))


page.refresh(force=True)
settle(800)
# 连拍折叠(0.8-③)后浏览视图是折叠集; 日期/范围选择都在多选模式(展开集)下
# 执行——统计时点必须在 toggle_select 之后(2026-11-04正式库出现连拍后暴露)
page._toggle_select()
settle(600)
order = list(page._order_ids)
dates = dict(page._iso_dates)
print("照片数(展开):", len(order), "| 日期种类:", len(set(dates.values())))
assert len(order) > 20
tree_before = page.tree_nav.topLevelItemCount()
print("树顶层(年)数:", tree_before)

# ---- 1) 按日期选择 ----
day = sorted(set(dates.values()))[3]
expect = sum(1 for d in dates.values() if d == day)
page._select_date_range(day, day, append=False)
print(f"日期选择 {day}: 选中{len(page._selected)} 预期{expect}")
assert len(page._selected) == expect and expect > 0
# 追加模式
day2 = sorted(set(dates.values()))[4]
exp2 = sum(1 for d in dates.values() if d == day2)
page._select_date_range(day2, day2, append=True)
print(f"追加 {day2}: 选中{len(page._selected)} 预期{expect+exp2}")
assert len(page._selected) == expect + exp2

# ---- 2) Shift 范围选择 ----
page._toggle_select()          # 退出
page._toggle_select()          # 重新进入(清空)
assert not page._selected
page._select_range(order[0], order[4])
print("Shift范围 0..4: 选中", len(page._selected))
assert page._selected == set(order[:5])

# ---- 3) 部分删除后树刷新 ----
page._toggle_select()          # 退出选择
victim = order[0]
month_key = dates[victim][:7]
before_month = None
for i in range(page.tree_nav.topLevelItemCount()):
    y = page.tree_nav.topLevelItem(i)
    for j in range(y.childCount()):
        if y.child(j).data(0, Qt.UserRole) == month_key:
            before_month = y.child(j).text(0)
lib.remove_photo(victim)
page.refresh()
settle(500)
after_month = None
for i in range(page.tree_nav.topLevelItemCount()):
    y = page.tree_nav.topLevelItem(i)
    for j in range(y.childCount()):
        if y.child(j).data(0, Qt.UserRole) == month_key:
            after_month = y.child(j).text(0)
print(f"部分删除 月节点: '{before_month}' -> '{after_month}'")
assert before_month != after_month, "月节点张数未刷新"

# ---- 3b) 按树级别分组(0.8.0-test3反馈: 点日期后内容区空白) ----
# 根因: 日节点key="YYYY-MM|DD"只取日号"DD"存_group_day, 而day模式渲染
# 按 iso=="YYYY-MM-DD"过滤+ym==focus[:7]跳月——日号永远匹配不上→全空白
def _find_tree_item(key):
    from PySide6.QtWidgets import QTreeWidgetItemIterator
    it = QTreeWidgetItemIterator(page.tree_nav)
    while it.value() is not None:
        if it.value().data(0, Qt.UserRole) == key:
            return it.value()
        it += 1
    return None


_day_iso = sorted(set(dates.values()))[-1]          # 有照片的最后一天
_ym, _dd = _day_iso[:7], _day_iso[8:10]
_ditem = _find_tree_item(f"{_ym}|{_dd}")
assert _ditem is not None, f"树里找不到日节点 {_ym}|{_dd}"
_exp_day = sum(1 for d in dates.values() if d == _day_iso)
page._on_tree_click(_ditem, 0)
settle(500)
assert getattr(page, "_group_level", "") == "day", "点击日期后应切day分组"
assert getattr(page, "_group_day", None) == _day_iso, \
    f"_group_day应存完整ISO (got {getattr(page, '_group_day', None)})"
_n_day = len(page._order_ids)
_all_that_day = all(page._iso_dates.get(i) == _day_iso for i in page._order_ids)
print(f"点日期 {_day_iso}: 渲染 {_n_day} 项 (该日共 {_exp_day} 张, "
      f"连拍折叠后可少于总数)")
# test3空白bug的判定: 有内容 且 全部属于该日 (连拍折叠开启时
# 封面数≤照片数是正常行为)
assert 0 < _n_day <= _exp_day and _all_that_day, \
    f"按日分组应显示该日照片 (got {_n_day}/{_exp_day}, 全属该日={_all_that_day})"
_day_heads = [lb.text() for lb in page.content.findChildren(QLabel)
              if f"{int(_dd)}日" in lb.text() and "张" in lb.text()]
assert _day_heads, "day分组应渲染日小标题"
# 点月节点→回月分组
_mitem = _find_tree_item(_ym)
page._on_tree_click(_mitem, 0)
settle(500)
assert getattr(page, "_group_level", "") == "month", "点月后应回month分组"
assert len(page._order_ids) >= _n_day, "月分组照片数应不少于单日"
print(f"点月 {_ym}: 恢复 {len(page._order_ids)} 项 (按月分组)")

# ---- 4) 按日期选择对话框(_select_by_date, 修复后真实路径) ----
# 修复点: 此前 _select_by_date 用 QFormLayout/QDialogButtonBox 但模块头
# QtWidgets 导入里没有这两个名字 → 点「按日期…」槽内 NameError 被 Qt 吞
# 掉, 按钮没反应。这里在多选模式下真正调用它; dlg.exec() 是模态嵌套
# 事件循环, 用 QTimer.singleShot 回调里取 QApplication.activeModalWidget()
# 驱动(设日期/按需勾「追加」/确认或取消)。
page._toggle_select()          # 进入多选模式(date_btn 所在模式)
settle(400)
from PySide6.QtWidgets import QDialog, QCheckBox, QFileDialog, QMessageBox
from PySide6.QtCore import QDate
from app.theme.widgets import ThemedDateEdit

dates_now = {pid: d for pid, d in page._iso_dates.items() if d}
all_days = sorted(set(dates_now.values()))
day_lo, day_mid, day_hi = all_days[0], all_days[len(all_days) // 2], all_days[-1]
dlg_seen = []

def _drive(fn):
    """对话框弹出后在其模态事件循环里执行 fn(activeModalWidget)。"""
    def _run():
        w = QApplication.activeModalWidget()
        dlg_seen.append(w)
        fn(w)
    QTimer.singleShot(300, _run)

# 4a) 打开+上下限来自库内照片+确认范围→选中(不追加=替换)
def _case_range(w):
    eds = w.findChildren(ThemedDateEdit)
    check(len(eds) == 2 and isinstance(w, QDialog),
          f"对话框能打开且含两个日期框 (dates={len(eds)})")
    check(eds[0].minimumDate().toString("yyyy-MM-dd") == day_lo
          and eds[0].maximumDate().toString("yyyy-MM-dd") == day_hi,
          f"日期上下限取自库内照片拍摄日期 ({day_lo}..{day_hi})")
    eds[0].setDate(QDate.fromString(day_mid, "yyyy-MM-dd"))
    eds[1].setDate(QDate.fromString(day_hi, "yyyy-MM-dd"))
    w.accept()

_drive(_case_range)
page._select_by_date()
expect = sum(1 for d in dates_now.values() if day_mid <= d <= day_hi)
check(len(page._selected) == expect and expect > 0,
      f"确认后 [{day_mid},{day_hi}] 范围照片被选中 "
      f"(选中 {len(page._selected)}, 预期 {expect})")

# 4b) 勾「追加到当前选择」= 在原选择上增加
page._select_date_range(day_lo, day_lo, append=False)
base = set(page._selected)

def _case_append(w):
    for ed in w.findChildren(ThemedDateEdit):
        ed.setDate(QDate.fromString(all_days[1], "yyyy-MM-dd"))
    w.findChildren(QCheckBox)[0].setChecked(True)
    w.accept()

_drive(_case_append)
page._select_by_date()
exp = base | {pid for pid, d in dates_now.items() if d == all_days[1]}
check(page._selected == exp,
      f"勾「追加」在原选择上增加 ({len(base)} 张 + {all_days[1]} 日 "
      f"→ {len(page._selected)} 张)")

# 4c) 取消(reject)→选择不变
before = set(page._selected)
_drive(lambda w: w.reject())
page._select_by_date()
check(page._selected == before, "取消对话框时选择不变")

# ---- 5) 重新链接(_relink, 修复后真实路径) ----
# 修复点: 此前 _relink 用 Path(d) 但模块没导入 pathlib.Path → 选完文件夹
# 后槽内 NameError 被吞, 没反应。monkeypatch QFileDialog(返回夹具新文件夹)
# 与 QMessageBox(记录调用, 避免模态卡死), 真正调用 _relink。
D_RES = D.resolve()
moved_dir = D_RES / "moved"
moved_dir.mkdir(exist_ok=True)
pid0 = lib.conn.execute(
    "SELECT id FROM photos WHERE path LIKE '%t0.jpg'").fetchone()["id"]
path0 = lib.conn.execute(
    "SELECT path FROM photos WHERE id=?", (pid0,)).fetchone()["path"]
shutil.move(str(Path(path0)), str(moved_dir / "t0.jpg"))
check(not Path(path0).exists(), "搬走照片后原记录路径失效(缺失)")
saved_fd, saved_mb = QFileDialog.getExistingDirectory, QMessageBox.information
boxes = []
QMessageBox.information = staticmethod(
    lambda *a, **k: boxes.append((a[1], a[2])))

# 5a) 选到照片搬去的新文件夹 → 恢复可访问 + 「已重新关联 N 张」
QFileDialog.getExistingDirectory = staticmethod(
    lambda *a, **k: str(moved_dir))
page._relink()
settle(400)
row0 = lib.conn.execute(
    "SELECT path FROM photos WHERE id=?", (pid0,)).fetchone()
check(Path(row0["path"]).is_file() and
      Path(row0["path"]).resolve() == (moved_dir / "t0.jpg").resolve(),
      f"照片恢复可访问 (新路径 {row0['path']})")
check(any("重新链接完成" in b[0] and "已重新关联 1 张" in b[1] for b in boxes),
      f"给出「已重新关联 1 张」提示 "
      f"({[b[1].splitlines()[0] for b in boxes]})")

# 5b) 新文件夹里没有匹配 → 对应提示, 路径不变
empty_dir = D_RES / "unmatched"
empty_dir.mkdir(exist_ok=True)
from PIL import Image
Image.new("RGB", (24, 18), (200, 210, 220)).save(
    empty_dir / "other.jpg", "JPEG")
pid1 = lib.conn.execute(
    "SELECT id FROM photos WHERE path LIKE '%t1.jpg'").fetchone()["id"]
path1 = lib.conn.execute(
    "SELECT path FROM photos WHERE id=?", (pid1,)).fetchone()["path"]
# 挪到搜索目录之外(内容也不同名不同hash), 造"无匹配"
shutil.move(str(Path(path1)), str(D_RES / "parked_t1.jpg"))
boxes.clear()
QFileDialog.getExistingDirectory = staticmethod(
    lambda *a, **k: str(empty_dir))
page._relink()
settle(400)
check(any("没有找到匹配" in b[0] for b in boxes),
      "「新文件夹里没有匹配」分支给出对应提示")
check(lib.conn.execute("SELECT path FROM photos WHERE id=?",
                       (pid1,)).fetchone()["path"] == path1,
      "无匹配时照片路径保持不变")

# 5c) 用户取消选目录(返回空串) → 什么都不做
boxes.clear()
QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: "")
page._relink()
settle(200)
check(not boxes and lib.conn.execute(
        "SELECT path FROM photos WHERE id=?",
        (pid1,)).fetchone()["path"] == path1,
      "用户取消选目录(返回空串)时不做任何事")
QFileDialog.getExistingDirectory = saved_fd
QMessageBox.information = saved_mb

# ---- 5d) 模块五: 选择工具四态状态机 ----
# 四态: 普通浏览 / 正在选择 / 已完成选择(模式关+选区保留) /
# 已取消选择(模式关+选区空)。选择模式与选区有效性独立管理。
print("\n[5d] 选择状态机四态(模块五)")
page._cancel_select()
settle(250)
check(page._sel_state() == "cancelled" and not page._selected
      and not page._select_mode,
      "取消选择: 清空选区/关闭模式/进入已取消态")
check(not page.sel_bar.isVisible()
      and not page.auto_rerate_btn.isEnabled()
      and not page.rm_btn.isEnabled()
      and page.sel_count.text() == "已选 0 张",
      "已取消选择: 工具条隐藏/批量按钮禁用/计数为 0")

# 空选点批量操作 → 轻提示, 不静默 return
from app.ui.notify_popup import NotifyPopup
_orig_np_show = NotifyPopup.show
_hints = []
NotifyPopup.show = staticmethod(lambda parent, text, **kw: _hints.append(text))
try:
    page._batch_rerate_auto_rating()
finally:
    NotifyPopup.show = staticmethod(_orig_np_show)
check(len(_hints) == 1 and "请先选择照片" in _hints[0],
      f"空选点「重新自动评星」给轻提示 (得{_hints})")
check(not page._selected and page._sel_state() == "cancelled",
      "空选提示不改变选区/状态")

# 进入选择: 新空选区, 工具条可见, 选择控件可用
page.select_btn.click()
settle(300)
check(page._select_mode and page._sel_state() == "selecting"
      and not page._selected,
      "进入选择: 模式开 + 开始新空选区")
check(page.sel_bar.isVisible() and page.all_btn.isEnabled()
      and page.date_btn.isEnabled() and not page.auto_rerate_btn.isEnabled(),
      "选择中空选: 工具条可见/选择控件可用/批量按钮禁用")

# 选 N 张(优先未入连拍组的已物化格子, 折叠后仍可见)
page._update_visible_blocks()
settle(200)
_order = list(page._order_ids)
_grouped = {r["id"] for r in lib.conn.execute(
    "SELECT id FROM photos WHERE group_id IS NOT NULL")}
_materialized = [pid for pid in _order if pid in page._grid_items]
_pool = [pid for pid in _materialized if pid not in _grouped] or _materialized
_pick = _pool[:3]
if len(_pick) < 3:
    _pick = list(_order[:3])
for pid in _pick:
    it = page._grid_items.get(pid)
    if it is not None:
        page._on_item_click(pid, it, None)
    else:
        page._selected.add(pid)
page._sync_sel_ui()
N = len(_pick)
check(N == 3 and page._selected == set(_pick)
      and page._sel_state() == "selecting",
      f"选择中选中 N={N} 张")
check(all(page._grid_items[p].selected for p in _pick
          if p in page._grid_items),
      "选择中网格高亮与选区一致")
check(page.auto_rerate_btn.isEnabled() and page.all_btn.isEnabled(),
      "选择中且有选区: 批量按钮/选择控件可用")

# 完成选择: 模式关但选区保留, 高亮/计数/批量按钮仍准确
page.done_btn.click()
settle(350)
check(page._sel_state() == "completed" and not page._select_mode
      and page._selected == set(_pick),
      f"完成选择: 模式关闭 + 选区保留 N={len(page._selected)}")
check(page.sel_count.text() == f"已选 {N} 张 · 选区已保留",
      f"完成后计数仍准确并标明选区已保留 ({page.sel_count.text()})")
check(all((pid in page._selected) == it.selected
          for pid, it in page._grid_items.items()),
      "完成后已物化网格高亮与选区一致")
check(page.sel_bar.isVisible() and page.auto_rerate_btn.isEnabled()
      and page.rm_btn.isEnabled() and page.spot_btn.isEnabled()
      and not page.all_btn.isEnabled() and not page.date_btn.isEnabled()
      and not page.done_btn.isEnabled(),
      "完成后: 批量按钮仍可用(不依赖_select_mode), 改选区控件禁用")

def _answer_rerate_dialog(yes: bool):
    """自动回答「重新自动评星」确认框: yes→继续重算, no→取消。
    兼容 QMessageBox.question 与自定义 QMessageBox（去补算…/继续重算/取消）。"""
    saved = (QMessageBox.question, QMessageBox.exec, QMessageBox.clickedButton)

    def _fake_exec(box, *a, **k):
        btn = None
        for b in box.buttons():
            txt = b.text() or ""
            if yes and ("继续" in txt or "Re-score" in txt):
                btn = b
                break
            if (not yes) and box.buttonRole(b) == QMessageBox.RejectRole:
                btn = b
                break
        box._vt_clicked = btn
        return 0

    def _fake_clicked(box):
        return getattr(box, "_vt_clicked", None)

    QMessageBox.question = staticmethod(
        lambda *a, **k: QMessageBox.Yes if yes else QMessageBox.No)
    QMessageBox.exec = _fake_exec
    QMessageBox.clickedButton = _fake_clicked
    return saved


def _restore_rerate_dialog(saved):
    (QMessageBox.question, QMessageBox.exec,
     QMessageBox.clickedButton) = saved


# 用户取消批量操作 → 保留选区（缺指标 → 自定义确认框只有 去补算…/取消）
_ans = _answer_rerate_dialog(False)
try:
    page._batch_rerate_auto_rating()
finally:
    _restore_rerate_dialog(_ans)
settle(200)
check(page._selected == set(_pick) and page._sel_state() == "completed"
      and page.auto_rerate_btn.isEnabled(),
      "取消批量操作: 保留选区/仍为已完成态/批量按钮仍可用")

# 批量操作失败 → 保留选区允许重试（先给指标: 让预览有「继续重算」可点）
for pid in _pick:
    lib.conn.execute(
        "UPDATE photos SET head_sharpness=500, crop_aesthetic=6.0, "
        "eye_vis=0.9, beak_vis=0.9 WHERE id=?", (pid,))
lib.conn.commit()
_orig_rerate = lib.rerate_auto_rating
lib.rerate_auto_rating = lambda ids: (_ for _ in ()).throw(
    RuntimeError("synthetic failure"))
_fail_hints = []
NotifyPopup.show = staticmethod(
    lambda parent, text, **kw: _fail_hints.append(text))
_ans = _answer_rerate_dialog(True)
try:
    page._batch_rerate_auto_rating()
finally:
    _restore_rerate_dialog(_ans)
    lib.rerate_auto_rating = _orig_rerate
    NotifyPopup.show = staticmethod(_orig_np_show)
settle(200)
check(page._selected == set(_pick) and page._sel_state() == "completed"
      and any("失败" in h for h in _fail_hints),
      f"批量操作失败: 保留选区可重试 ({_fail_hints[-1:]})")

# 批量操作成功 → 清空选区 + 恢复普通浏览
for pid in _pick:
    lib.conn.execute(
        "UPDATE photos SET head_sharpness=500, crop_aesthetic=6.0, "
        "eye_vis=0.9, beak_vis=0.9 WHERE id=?", (pid,))
lib.conn.commit()
_ans = _answer_rerate_dialog(True)
try:
    page._batch_rerate_auto_rating()
finally:
    _restore_rerate_dialog(_ans)
settle(350)
check(not page._selected and not page._select_mode
      and page._sel_state() == "browse",
      "批量操作成功: 选区清空 + 退出选择模式 → 普通浏览")
check(page.sel_count.text() == "已选 0 张"
      and not page.sel_bar.isVisible()
      and not page.auto_rerate_btn.isEnabled()
      and not page.rm_btn.isEnabled(),
      "批量操作成功后: 计数归零/工具条隐藏/批量按钮禁用")
check(all(not it.selected for it in page._grid_items.values()),
      "批量操作成功后: 网格无残留高亮")

# 再次进入: 新空选区; 完成后再次进入也清掉旧集合
page.select_btn.click()
settle(250)
check(page._select_mode and not page._selected
      and page._sel_state() == "selecting",
      "再次进入选择: 新空选区")
for pid in _pick[:2]:
    it = page._grid_items.get(pid)
    if it is not None:
        page._on_item_click(pid, it, None)
    else:
        page._selected.add(pid)
page._sync_sel_ui()
page.done_btn.click()
settle(300)
check(page._sel_state() == "completed"
      and page._selected == set(_pick[:2]),
      "新选区完成后再次保留")
page.select_btn.click()
settle(250)
check(page._select_mode and not page._selected
      and page._sel_state() == "selecting",
      "已完成选择后再次进入: 旧集合清空, 开始新空选区")
for pid in _pick[:1]:
    it = page._grid_items.get(pid)
    if it is not None:
        page._on_item_click(pid, it, None)
    else:
        page._selected.add(pid)
page._sync_sel_ui()
# 独立「取消选择」动作: 清空选区并回到普通浏览
page.cancel_sel_btn.click()
settle(300)
check(page._sel_state() == "cancelled" and not page._select_mode
      and not page._selected,
      "取消选择(独立动作): 清空选区并退出选择")
check(page.sel_count.text() == "已选 0 张"
      and not page.sel_bar.isVisible()
      and all(not it.selected for it in page._grid_items.values()),
      "取消选择后: 计数/高亮/工具条立即清空")

# ---- 6) 全选删除后树必须清空(原bug) ----
for pid in [r["id"] for r in lib.conn.execute("SELECT id FROM photos")]:
    lib.remove_photo(pid)
settle(300)   # offscreen陷阱: 让上一轮refresh的deleteLater回收, 否则
              # tree.clear()碰到半删C++对象会access violation(坑记录同款)
page.refresh()
settle(500)
print("全删后: 照片", len(page._order_ids), "树顶层", page.tree_nav.topLevelItemCount(),
      "标题", page.title.title_label.text())
assert page.tree_nav.topLevelItemCount() == 0, "全删后树仍残留(原bug)"
assert "0 张" in page.title.title_label.text()

# ---- 7) 连拍折叠随选择状态展开/折叠(模块五) ----
print("\n[7] 连拍折叠随选择状态展开/折叠(模块五)")
from app.db import Library as _LibB
import app.media as _media_b
from app.theme.widgets import PhotoGridItem as _PGI
_D_BURST = Path("data/_timeline_select_burst_check")
if _D_BURST.exists():
    shutil.rmtree(_D_BURST)
_D_BURST.mkdir(parents=True)
lib_b = _LibB(_D_BURST)
lib_b.fill_species()
_b_codes = [r["code"] for r in lib_b.conn.execute(
    "SELECT code FROM species LIMIT 2").fetchall()]
_A_B = _b_codes[0]


def _mk_burst_img(path, shift):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (40, 60, 90))
    dr = ImageDraw.Draw(im)
    for x in range(0, 320, 40):
        dr.rectangle([x, 0, x + 19, 239], fill=(200, 200, 200))
    dr.ellipse([100 + shift, 80, 200 + shift, 160], fill=(240, 180, 60))
    im.save(path, "JPEG")


def _add_burst(name, shift, ts, aest):
    p = _D_BURST / f"{name}.jpg"
    _mk_burst_img(p, shift)
    pid = lib_b.add_photo(str(p), _media_b.file_hash(p), p.stat().st_size,
                          p.stat().st_mtime, 320, 240, 0)
    lib_b.conn.execute("INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                       (pid, ts))
    lib_b.add_records(pid, [{"species_code": _A_B, "confidence": 0.9}])
    lib_b.set_aesthetic(pid, aest)
    lib_b.conn.commit()
    return pid


_bf1 = _add_burst("bf1", 0, "2026-05-01 08:00:00", 6.0)
_bf2 = _add_burst("bf2", 3, "2026-05-01 08:00:00", 6.5)
_bf3 = _add_burst("bf3", 6, "2026-05-01 08:00:01", 8.8)    # 封面
_bs1 = _add_burst("bs1", 0, "2026-05-01 08:00:20", 7.7)    # 超时单张
_res_b = lib_b.regroup_bursts()
check(_res_b.get("groups") == 1 and _res_b.get("photos") == 3,
      f"连拍夹具成组: 1组3张+1单张 ({_res_b})")
page_b = TimelinePage(lib_b, None)
page_b.resize(1300, 800)
page_b.show()
page_b.refresh(force=True)
settle(500)


def _n_burst_items():
    return len(page_b.content.findChildren(_PGI))


check(page_b.burst_btn.isChecked() and page_b._collapse_on()
      and _n_burst_items() == 2 and len(page_b._order_ids) == 2,
      f"默认折叠: 封面+超时单张=2项 (实际{_n_burst_items()}/"
      f"{len(page_b._order_ids)})")
_cover_pid = next((pid for pid, it in page_b._grid_items.items()
                   if getattr(it, "stack", 0) == 3), None)
check(_cover_pid == _bf3,
      f"折叠封面=组内美学最高 bf3 (得{_cover_pid})")
page_b.select_btn.click()
settle(450)
check(page_b._select_mode and not page_b._collapse_on()
      and _n_burst_items() == 4 and len(page_b._order_ids) == 4,
      f"进入选择: 连拍自动展开为4项 (实际{_n_burst_items()}/"
      f"{len(page_b._order_ids)})")
_cov = page_b._grid_items.get(_cover_pid)
if _cov is not None:
    page_b._on_item_click(_cover_pid, _cov, None)
else:
    page_b._selected.add(_cover_pid)
page_b._sync_sel_ui()
page_b.done_btn.click()
settle(500)
check(page_b._sel_state() == "completed"
      and page_b._selected == {_cover_pid},
      "完成后选区保留(封面照片)")
check(page_b._collapse_on() and _n_burst_items() == 2
      and len(page_b._order_ids) == 2,
      f"完成后恢复连拍折叠=2项 (实际{_n_burst_items()}/"
      f"{len(page_b._order_ids)})")
_cov2 = page_b._grid_items.get(_cover_pid)
check(_cov2 is not None and _cov2.selected
      and page_b.sel_count.text() == "已选 1 张 · 选区已保留",
      "折叠视图封面高亮+计数与保留选区一致")
page_b.cancel_sel_btn.click()
settle(450)
check(page_b._sel_state() == "cancelled" and not page_b._selected
      and page_b._collapse_on() and _n_burst_items() == 2,
      "取消选择后: 选区清空且连拍保持折叠")
page_b.close()
lib_b.close()

# ---- 8) P1-8 批量采纳所选建议星: 只作用 1–3★且 rating=0; 不覆盖人工星; 可撤销 ----
print("\n[8] P1-8 批量采纳建议星（混合选区/人工星保护/作用张数/撤销）")
from app.ui.notify_popup import NotifyPopup as _NP
_D_ADOPT = Path("data/_timeline_adopt_check")
if _D_ADOPT.exists():
    shutil.rmtree(_D_ADOPT)
_seed_synthetic(_D_ADOPT, 12)
lib_ap = Library(_D_ADOPT)
_ap_ids = [r["id"] for r in lib_ap.conn.execute(
    "SELECT id FROM photos ORDER BY id").fetchall()]
# 混合集: 已人工评星(2★/5★) + 未评星可采纳(1/2/3★建议) +
# 不可采纳建议(0/-1/NULL) + 不同 pick/pick_note
_manual2, _manual5, _adopt1, _adopt2, _adopt3, _zero, _nobird, _none = \
    _ap_ids[:8]
_AP_STATES = {
    _manual2: (2, "keep", "keep-note", 3, "top_quota"),
    _manual5: (5, "", "", 1, "low_sharpness"),
    _adopt1: (0, "pending", "note-A", 1, "top_quota"),
    _adopt2: (0, "reject", "", 3, "low_sharpness"),
    _adopt3: (0, "", "", 2, "eye_capped"),
    _zero: (0, "", "", 0, "low_aesthetics"),
    _nobird: (0, "", "", -1, "no_bird"),
    _none: (0, "", "", None, "low_confidence"),
}
for _pid, (_r, _pk, _nt, _ar, _reason) in _AP_STATES.items():
    lib_ap.conn.execute(
        "UPDATE photos SET rating=?, pick=?, pick_note=?, auto_rating=?, "
        "auto_reason=? WHERE id=?",
        (_r, _pk, _nt, _ar, _reason, _pid))
lib_ap.conn.commit()


def _ap_rows():
    return {int(r["id"]): (int(r["rating"] or 0), r["pick"] or "",
                           r["pick_note"] or "", r["auto_rating"],
                           r["auto_reason"] or "")
            for r in lib_ap.conn.execute(
                "SELECT id, rating, pick, pick_note, auto_rating, auto_reason "
                "FROM photos ORDER BY id").fetchall()}


_ap_before = _ap_rows()
_ap_selected = set(_AP_STATES)
_adoptable_expected = [_adopt1, _adopt2, _adopt3]   # 仅这 3 张符合条件

page_ap = TimelinePage(lib_ap, None)
page_ap.resize(1300, 800)
page_ap.show()
page_ap.refresh(force=True)
settle(600)
page_ap.select_btn.click()
settle(300)
page_ap._selected = set(_ap_selected)
page_ap._sync_sel_ui()
settle(200)
_act = getattr(page_ap, "adopt_sel_act", None)
check(_act is not None and _act in page_ap.more_btn.menu().actions(),
      "P1-8 批量采纳入口在「更多」菜单中")
check(_act.text() == "采纳所选建议星（3）" and _act.isEnabled(),
      f"P1-8 显示将作用张数 N=3 (得 {_act.text()!r}, enabled={_act.isEnabled()})")
check("3" in _act.toolTip(),
      f"P1-8 tooltip 标明可采纳张数 (得 {_act.toolTip()!r})")

# 只选不可采纳/已有人工星的混合集 → 显示 0 且禁用
page_ap._selected = {_manual2, _manual5, _zero, _nobird, _none}
page_ap._sync_sel_ui()
settle(150)
check(_act.text() == "采纳所选建议星（0）" and not _act.isEnabled(),
      f"P1-8 无可采纳项: 显示 0 且禁用 (得 {_act.text()!r}, "
      f"enabled={_act.isEnabled()})")

# 选回混合集并触发批量采纳；拦截通知条(取到撤销回调)
page_ap._selected = set(_ap_selected)
page_ap._sync_sel_ui()
settle(150)
_ap_pops = []
_orig_np_ap = _NP.show
_NP.show = staticmethod(
    lambda parent, text, action_text=None, action_fn=None, **kw:
    _ap_pops.append((text, action_text, action_fn)))
try:
    _act.trigger()
    settle(400)
finally:
    _NP.show = staticmethod(_orig_np_ap)
_ap_after = _ap_rows()
check(not page_ap._selected and not page_ap._select_mode
      and page_ap._sel_state() == "browse",
      "P1-8 采纳成功: 选区清空并回到普通浏览")
check(bool(_ap_pops) and "已采纳 3 张建议星" in _ap_pops[-1][0]
      and _ap_pops[-1][1] == "撤销" and callable(_ap_pops[-1][2]),
      f"P1-8 完成提示含张数与撤销 (得 {_ap_pops[-1] if _ap_pops else None})")
# 可采纳的 rating 被写; 自动建议/原因不变
check(all(_ap_after[p][0] == _AP_STATES[p][3]
          for p in _adoptable_expected),
      f"P1-8 可采纳 3 张 rating 写入建议星 "
      f"(得 {[(p, _ap_after[p][0]) for p in _adoptable_expected]})")
# 已有人工星不覆盖
check(_ap_after[_manual2][0] == 2 and _ap_after[_manual5][0] == 5,
      f"P1-8 已有人工星不变 (manual2={_ap_after[_manual2][0]}, "
      f"manual5={_ap_after[_manual5][0]})")
# 不可采纳建议(0/-1/NULL)不写
check(_ap_after[_zero][0] == 0 and _ap_after[_nobird][0] == 0
      and _ap_after[_none][0] == 0,
      f"P1-8 不可采纳建议不写 rating "
      f"(0/-1/NULL={_ap_after[_zero][0]}/{_ap_after[_nobird][0]}/"
      f"{_ap_after[_none][0]})")
# 所有 pick/pick_note/auto_rating/auto_reason 不变；其他照片全字段不变
check(all(_ap_after[p][1] == _ap_before[p][1]
          and _ap_after[p][2] == _ap_before[p][2]
          for p in _ap_before),
      "P1-8 批量采纳不改变任何 pick/pick_note")
check(all(_ap_after[p][3] == _ap_before[p][3]
          and _ap_after[p][4] == _ap_before[p][4] for p in _ap_before),
      "P1-8 批量采纳不改变 auto_rating/auto_reason")
_other_ids = [p for p in _ap_before
              if p not in _adoptable_expected]
check(all(_ap_after[p] == _ap_before[p] for p in _other_ids),
      f"P1-8 其余 {len(_other_ids)} 张照片逐字段不变")
# MarkUndo 整批一步：撤销后 3 张 rating 回到 0，人工星/其他字段仍不变
_mu_ap = page_ap._mark_undo()
check(_mu_ap is not None and len(_mu_ap._steps) == 1
      and sorted(_mu_ap._steps[-1]["ids"]) == sorted(_adoptable_expected),
      f"P1-8 整批采纳只入 MarkUndo 一步 "
      f"(steps={len(_mu_ap._steps) if _mu_ap else None}, "
      f"ids={_mu_ap._steps[-1]['ids'] if _mu_ap and _mu_ap._steps else None})")
if _ap_pops and callable(_ap_pops[-1][2]):
    _ap_pops[-1][2]()          # 通知条「撤销」= _undo_last_mark
    settle(350)
_ap_undo = _ap_rows()
check(all(_ap_undo[p][0] == 0 for p in _adoptable_expected)
      and _ap_undo[_manual2][0] == 2 and _ap_undo[_manual5][0] == 5
      and all(_ap_undo[p][1:] == _ap_before[p][1:] for p in _ap_before),
      f"P1-8 撤销后仅采纳的 3 张 rating 回 0，人工星/pick/建议星不变 "
      f"(adopt={[(p, _ap_undo[p][0]) for p in _adoptable_expected]}, "
      f"manual={_ap_undo[_manual2][0]}/{_ap_undo[_manual5][0]})")
page_ap.close()
settle(200)
lib_ap.close()
shutil.rmtree(_D_ADOPT, ignore_errors=True)

# 汇总: 1~3b/6 走 assert(到这里即已通过); 新增分区(4/5d/7/8)看 CHECKS
fails = [m for m, ok in CHECKS if not ok]
print("ALL PASS" if not fails else "FAILED: " + " | ".join(fails))
sys.exit(1 if fails else 0)
