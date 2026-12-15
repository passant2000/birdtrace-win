# -*- coding: utf-8 -*-
"""1.0鸟种墙折叠+范围化鸟种筛选 功能级验证(用户报告: 年/月级下鸟种墙
把日期树挤出视野; 且胶囊筛选原为整库范围, 与胶囊×N口径对不上)。
夹具库 data/_accept/_tl_wall_lib(脚本自建自删; 硬约束: 一律合成库,
不得指向用户真实图库): 2026年6个月66个鸟种, X种在1/2/3月分别3/2/4张,
同日各张错开≥1分钟——连拍折叠(2秒内同种)永不触发。真窗口平台跑
(折叠高度/50%页高这类布局断言 offscreen 不可信)。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_timeline_wall.py
"""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, ".")
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt

app = QApplication([])
from app import theme, i18n
theme.apply_theme(app, "light")
i18n.set_lang("zh")
from app.db import Library
from app.ui.timeline import TimelinePage

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def settle(n=4):
    for _ in range(n):
        app.processEvents()


D = Path("data/_accept/_tl_wall_lib")
if D.exists():
    shutil.rmtree(D)
D.mkdir(parents=True)

from PIL import Image
import app.media as media

lib = Library(D)
lib.fill_species()
codes = [r["code"] for r in lib.conn.execute(
    "SELECT code FROM species ORDER BY code LIMIT 66").fetchall()]
assert len(codes) == 66, f"夹具鸟种不足66 (得{len(codes)})"
X = codes[0]
x_cn = lib.species_info(X)["cn"]
x_en = lib.species_info(X)["en"]

# 拍摄计划: (ISO时间, 鸟种code)。X各月张数: 1月3 / 2月2 / 3月4;
# 各月张数: 1月43 / 2月14 / 3月13 / 4~6月各1, 共73张66种(≥6个月)
plan = []


def add(dt, code):
    plan.append((dt, code))


add("2026-01-05 08:00:00", X)                  # 1/5: X+codes[1..30] 31种31张
for i, c in enumerate(codes[1:31]):
    add(f"2026-01-05 08:{i + 1:02d}:00", c)
add("2026-01-06 09:00:00", X)                  # 1/6: X+codes[31..40] 11张
for i, c in enumerate(codes[31:41]):
    add(f"2026-01-06 09:{i + 1:02d}:00", c)
add("2026-01-07 10:00:00", X)                  # 1/7: X(1月第3张)
add("2026-02-10 08:00:00", X)                  # 2/10: X+codes[41..50] 11张
for i, c in enumerate(codes[41:51]):
    add(f"2026-02-10 08:{i + 1:02d}:00", c)
add("2026-02-11 09:00:00", X)                  # 2/11: X(2月第2张)+2杂种
add("2026-02-11 09:30:00", codes[62])
add("2026-02-11 09:31:00", codes[63])
add("2026-03-15 08:00:00", X)                  # 3/15: X+codes[51..58] 9张
for i, c in enumerate(codes[51:59]):
    add(f"2026-03-15 08:{i + 1:02d}:00", c)
add("2026-03-16 09:00:00", X)                  # 3/16: X×3+2杂种(3月X共4)
add("2026-03-16 09:10:00", X)
add("2026-03-16 09:20:00", X)
add("2026-03-16 09:30:00", codes[64])
add("2026-03-16 09:31:00", codes[65])
add("2026-04-20 08:00:00", codes[59])          # 4~6月各1张杂种
add("2026-05-21 08:00:00", codes[60])
add("2026-06-22 08:00:00", codes[61])

lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
code_of = {}
for i, (dt, code) in enumerate(plan):
    p = D / f"t{i}.jpg"
    Image.new("RGB", (320, 240), (90, 120, 150)).save(p, "JPEG")
    pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 320, 240, bid)
    lib.conn.execute(
        "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)", (pid, dt))
    lib.add_records(pid, [{"species_code": code, "confidence": 0.9}])
    code_of[pid] = code
lib.conn.commit()

page = TimelinePage(lib, None)
page.resize(1280, 820)
page.show()
settle()
page.refresh(force=True)
settle()


def find_item(key):
    from PySide6.QtWidgets import QTreeWidgetItemIterator
    it = QTreeWidgetItemIterator(page.tree_nav)
    while it.value() is not None:
        if it.value().data(0, Qt.UserRole) == key:
            return it.value()
        it += 1
    return None


def chip_texts():
    return [page.chips_lay.itemAt(i).widget().text()
            for i in range(page.chips_lay.count())
            if page.chips_lay.itemAt(i).widget() is not None]


def chip_widget(prefix):
    for i in range(page.chips_lay.count()):
        w = page.chips_lay.itemAt(i).widget()
        if w is not None and w.text().startswith(prefix):
            return w
    return None


def three_row_bound():
    """折叠卡高度上界(前3行占高 + 卡margins20 + 行距6×2 + 页脚实际高+余量)
    与(试排行数, 前3行胶囊数)。折叠态下 chips_lay 恰好是前3行的子集。"""
    rows, fit_n, h3 = page._chips_flow_fit(page._chips_flow_width())
    return rows, fit_n, h3 + 20 + 12 + page.chips_foot.height() + 8


print("\n[0] 启动: 未点树→胶囊墙隐藏, 默认折叠态")
check(not page.chips_card.isVisible(), "未点树→胶囊墙隐藏")
check(page._chips_open is False and page._chips_capped is False,
      "启动=折叠且非可折叠形态")

print("\n[1] 年节点: 折叠=恰3整行+切换钮, 主体(树+照片区)≥55%页高")
yitem = find_item("2026")
check(yitem is not None, "树里有2026年节点")
page._on_tree_click(yitem, 0)
settle()
check(page._group_level == "month" and page._chips_capped,
      "年节点→month级可折叠形态")
check(page._chips_open is False, "点树→回折叠(默认)")
rows1, fit_n1, bound1 = three_row_bound()
check(rows1 == 3, f"折叠试排=3整行 (rows={rows1})")
check(page.chips_lay.count() == fit_n1,
      f"只保留前3行放得下的胶囊 ({page.chips_lay.count()}/{fit_n1})")
check(0 < page.chips_card.height() <= bound1,
      f"卡高≤3行+页脚 ({page.chips_card.height()} ≤ {bound1})")
check(page._chips_toggle.isVisible()
      and page._chips_toggle.text() == "展开全部 66 种 ▾",
      f"切换钮=展开全部N种 ({page._chips_toggle.text()})")
check(not page.chips_scroll.isVisible(), "折叠态无滚动区")
body_h = page.tree_nav.height() + page.scroll.height()
check(page.tree_nav.isVisible() and page.scroll.isVisible()
      and body_h >= 0.55 * page.height(),
      f"树+照片区可见且合计≥55%页高 ({body_h}/{page.height()})")
check(page.scroll.height() >= 0.5 * page.height(),
      f"照片区≥50%页高 ({page.scroll.height()}/{page.height()})")

print("\n[2] 展开: 滚动区上限=45%页高且全部胶囊可达; 收起还原3整行")
page._chips_toggle.click()
settle()
check(page._chips_open and page.chips_scroll.isVisible(), "展开→滚动区可见")
cap_max = page.chips_scroll.maximumHeight()
check(cap_max <= int(0.45 * page.height()) + 1,
      f"滚动区上限≤45%页高 ({cap_max} ≤ {int(0.45 * page.height())})")
check(page._chips_toggle.text() == "收起 ▴",
      f"展开态钮文案 ({page._chips_toggle.text()})")
check(page.chips_lay.count() == 66 + 1,
      f"全部67枚胶囊都在布局里 ({page.chips_lay.count()})")
nat = page.chips_lay.heightForWidth(
    max(200, page.chips_scroll.viewport().width()))
check(page.chips_inner.height() >= nat - 2,
      f"滚动内容=整墙自然高 ({page.chips_inner.height()} ≥ {nat - 2})")
check(page.chips_scroll.height() <= page.chips_scroll.maximumHeight() + 2,
      f"滚动区实高≤上限 ({page.chips_scroll.height()}"
      f" ≤ {page.chips_scroll.maximumHeight()})")
check(page.tree_nav.height() + page.scroll.height()
      >= 0.50 * page.height(),
      f"展开态主体仍≥50%页高 ({page.tree_nav.height() + page.scroll.height()}"
      f"/{page.height()})")
page._chips_toggle.click()
settle()
check(not page._chips_open and not page.chips_scroll.isVisible(),
      "收起→滚动区隐藏")
rows2, fit_n2, bound2 = three_row_bound()
check(rows2 == 3 and page.chips_lay.count() == fit_n2,
      "收起→回到3整行")
check(page.chips_card.height() <= bound2,
      f"收起→卡高回到3行 ({page.chips_card.height()} ≤ {bound2})")

print("\n[3] 月节点同样折叠; 日节点=整墙平铺无切换钮无滚动区")
m1 = find_item("2026-01")
check(m1 is not None, "树里有1月节点")
page._on_tree_click(m1, 0)
settle()
check(page._chips_capped and not page._chips_open,
      "点月节点→回折叠形态")
# 1月范围41种(胶囊计数跟范围, 非整年66)——仍超3行, 切换钮文案=范围内总数
check(page._chips_toggle.text() == "展开全部 41 种 ▾",
      f"月级切换钮=范围内鸟种数 ({page._chips_toggle.text()})")
d5 = find_item("2026-01|05")
check(d5 is not None, "树里有1月5日节点")
page._on_tree_click(d5, 0)
settle()
check(page._group_level == "day", "日节点→day级")
check(page._chips_capped is False, "日级→不可折叠形态")
check(not page._chips_toggle.isVisible() and not page.chips_scroll.isVisible(),
      "日级→无切换钮无滚动区")
texts_day = chip_texts()
check(len(texts_day) == 31 + 1,
      f"日级整墙平铺: 当日31种+全部 ({len(texts_day)})")

print("\n[4] 月范围内点鸟种X: 只看当月该种, ×N=夹具张数, 再点/显示全部恢复")
page._on_tree_click(m1, 0)
settle()
check(page._group_level == "month", "点回1月→month级")
texts_m = chip_texts()
check(any(x.startswith("全部 43") for x in texts_m),
      f"1月「全部 43」 ({[x for x in texts_m if x.startswith('全部')]})")
check(chip_widget(f"{x_cn} ×3") is not None, f"X胶囊「{x_cn} ×3」存在")
page._pick_species(X)
settle()
check(page._tl_sp == X and len(page._order_ids) == 3,
      f"月范围筛X→当月3张 (实际{len(page._order_ids)})")
isos = sorted({page._iso_dates.get(i, "") for i in page._order_ids})
check(all(s.startswith("2026-01") for s in isos), f"所见全在1月内: {isos}")
check(all(code_of[i] == X for i in page._order_ids), "所见照片全是X种")
check(chip_widget(f"{x_cn} ×3") is not None
      and chip_widget(f"{x_cn} ×3").isChecked(), "筛选后X胶囊checked且×N=3")
check(page._chips_active_row.isVisible()
      and page._chips_active.text() == f"正在只看：{x_cn} ×3",
      f"正在只看行 ({page._chips_active.text()})")
check(page._chips_active_clear.isVisible()
      and page._chips_active_clear.text() == "显示全部", "[显示全部]可见")
page._chips_active_clear.click()
settle()
check(page._tl_sp is None and len(page._order_ids) == 74,
      f"[显示全部]→恢复74张 (实际{len(page._order_ids)})")
check(not page._chips_active_row.isVisible(), "清除→正在只看行隐藏")
page._pick_species(X)
settle()
check(page._tl_sp == X and len(page._order_ids) == 3, "点X→3张")
page._pick_species(X)
settle()
check(page._tl_sp is None and len(page._order_ids) == 74,
      "再点一次胶囊→恢复全部")

print("\n[5] 展开态下点另一节点→回折叠; 鸟种筛选跟新范围(少行范围无钮)")
page._chips_toggle.click()
settle()
check(page._chips_open, "1月下先展开")
page._on_tree_click(yitem, 0)      # 点年节点: 范围仍超3行→必须回折叠
settle()
check(not page._chips_open and page._chips_capped,
      "展开态下点另一节点→回折叠")
check(page._chips_toggle.text() == "展开全部 66 种 ▾", "折叠文案=整年66种")
m2 = find_item("2026-02")
check(m2 is not None, "树里有2月节点")
page._on_tree_click(m2, 0)
settle()
# 2月只有13种(<3行): 设计如此——不足3行的范围无切换钮、整墙平铺
check(page._chips_capped is False and not page._chips_toggle.isVisible(),
      "2月范围≤3行→无切换钮(平铺)")
check(chip_widget(f"{x_cn} ×2") is not None, f"2月X胶囊「{x_cn} ×2」")
page._pick_species(X)
settle()
isos = sorted({page._iso_dates.get(i, "") for i in page._order_ids})
check(page._tl_sp == X and len(page._order_ids) == 2
      and all(s.startswith("2026-02") for s in isos),
      f"筛选跟新范围: 2月X×2 (实际{len(page._order_ids)}, {isos})")
check(page._chips_active.text() == f"正在只看：{x_cn} ×2",
      f"正在只看×N跟新范围 ({page._chips_active.text()})")
page._pick_species(X)
settle()
check(page._tl_sp is None, "清掉筛选")

print("\n[6] 英文文案(同款标签中英双语)")
page._on_tree_click(yitem, 0)      # 回年范围(可折叠形态)再换语言
settle()
i18n.set_lang("en")
page._rebuild_chips()
settle()
check(page._chips_toggle.text() == "Show all 66 species ▾",
      f"en折叠钮 ({page._chips_toggle.text()})")
check(page._chips_tip.text() == ("Click a species to filter within the "
                                 "current range; click again for all"),
      f"en提示 ({page._chips_tip.text()})")
page._pick_species(X)              # 年范围X共9张(1月3+2月2+3月4)
settle()
check(page._chips_active.text() == f"Showing only: {x_en} ×9",
      f"en正在只看 ({page._chips_active.text()})")
check(page._chips_active_clear.text() == "Show all",
      f"en显示全部 ({page._chips_active_clear.text()})")
page._chips_toggle.click()
settle()
check(page._chips_toggle.text() == "Collapse ▴",
      f"en展开钮 ({page._chips_toggle.text()})")
page._chips_toggle.click()
settle()
check(page._chips_toggle.text() == "Show all 66 species ▾", "en收起还原")
page._pick_species(X)
settle()
i18n.set_lang("zh")
page._rebuild_chips()
settle()
check(page._chips_toggle.text() == "展开全部 66 种 ▾", "切回中文文案")

page.hide()
settle()
lib.close()
try:
    shutil.rmtree(D)
    print("夹具库已删除:", D)
except OSError as e:
    print("夹具库删除失败(需手工清理):", D, e)
    FAILED["v"] = True
print()
print("FAILED" if FAILED["v"] else "ALL PASS")
sys.exit(1 if FAILED["v"] else 0)
