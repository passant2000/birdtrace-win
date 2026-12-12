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
# 汇总: 1~3b/6 走 assert(到这里即已通过); 新增分区(4/5)看 CHECKS
fails = [m for m, ok in CHECKS if not ok]
print("ALL PASS" if not fails else "FAILED: " + " | ".join(fails))
sys.exit(1 if fails else 0)
