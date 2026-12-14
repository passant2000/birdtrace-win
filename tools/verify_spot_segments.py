# -*- coding: utf-8 -*-
"""挂载鸟点·分段挂载验证: 纯函数分段 / 分批取数 / BatchSpotDialog多段与
单段模式 / 防误挂 / GPS推荐 / 导入页两处 / 时间线鸟点筛选 / EN文案 / 截图。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_spot_segments.py
真实平台运行(截图需要真字体, 不设offscreen); 全部用 data/ 下临时库。
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
sys.path.insert(0, str(PROJ / "tools"))

from app.i18n import t
from PySide6.QtCore import Qt

LIB = PROJ / "data/spot_seg_check"
LIB_FETCH = PROJ / "data/spot_seg_fetch_check"
LIB_TL = PROJ / "data/spot_seg_tl_check"

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


# ---------------------------------------------------------------- 纯Qt外:
# 先测纯函数(不依赖Qt, 但为了一次进程跑完全部用例, QApplication在main建)
def part1_segment_by_time():
    from app.core.spots import segment_by_time

    print("\n[1] 纯函数 segment_by_time")
    # 跨天(即便间隔只有20分钟, 日期变化也拆)
    segs = segment_by_time([(1, "2026-12-08 23:50:00"),
                            (2, "2026-12-09 00:10:00")], 60)
    check(len(segs) == 2 and segs[0]["date"] == "2026-12-08"
          and segs[1]["date"] == "2026-12-09",
          f"跨天拆两段 ({[(s['date'], s['ids']) for s in segs]})")
    # 同一天间隔≥阈值拆 / <阈值不拆; 恰好等于阈值也拆(≥)
    segs = segment_by_time([(1, "2026-12-08 07:30:00"),
                            (2, "2026-12-08 08:30:00")], 60)
    check(len(segs) == 2 and segs[0]["t1"] == "07:30"
          and segs[1]["t0"] == "08:30",
          f"同日60分间隔拆两段 ({[(s['t0'], s['t1']) for s in segs]})")
    segs = segment_by_time([(1, "2026-12-08 07:30:00"),
                            (2, "2026-12-08 08:00:00")], 60)
    check(len(segs) == 1 and segs[0]["ids"] == [1, 2]
          and segs[0]["t0"] == "07:30" and segs[0]["t1"] == "08:00",
          "同日30分间隔(<60)不拆")
    segs = segment_by_time([(1, "2026-12-08 07:30:00"),
                            (2, "2026-12-08 08:30:00")], 60)
    check(len(segs) == 2, "间隔恰好=阈值(60分)拆段(≥)")
    # gap_min=0/None 只按天
    segs = segment_by_time([(1, "2026-12-08 07:00:00"),
                            (2, "2026-12-08 23:00:00")], 0)
    check(len(segs) == 1, "gap_min=0 同天大间隔不拆(只按天)")
    segs = segment_by_time([(1, "2026-12-08 23:00:00"),
                            (2, "2026-12-09 07:00:00")], 0)
    check(len(segs) == 2, "gap_min=0 跨天仍拆")
    segs = segment_by_time([(1, "2026-12-08 01:00:00"),
                            (2, "2026-12-08 22:00:00")], None)
    check(len(segs) == 1, "gap_min=None 同天不拆")
    # None时间: 排最前按id, 自成一段(date/t0/t1为空)
    segs = segment_by_time([(2, None), (1, None),
                            (3, "2026-12-08 08:00:00")], 60)
    check(len(segs) == 2 and segs[0]["ids"] == [1, 2]
          and segs[0]["date"] == "" and segs[0]["t0"] == ""
          and segs[1]["ids"] == [3] and segs[1]["date"] == "2026-12-08",
          f"None时间排最前按id自成一段 ({segs})")
    # 多张同刻照片: 同段, 段内按id
    segs = segment_by_time([(5, "2026-12-08 09:00:00"),
                            (2, "2026-12-08 09:00:00"),
                            (9, "2026-12-08 09:00:00")], 15)
    check(len(segs) == 1 and segs[0]["ids"] == [2, 5, 9]
          and segs[0]["t0"] == "09:00" and segs[0]["t1"] == "09:00",
          "多张同刻照片同段且按id")
    # 乱序输入: 升序+同刻按id; 09:00→09:30(30分≥25)拆, 09:30→10:00(30分)也拆
    segs = segment_by_time([(4, "2026-12-08 10:00:00"),
                            (1, "2026-12-08 09:00:00"),
                            (3, "2026-12-08 10:00:00"),
                            (2, "2026-12-08 09:30:00")], 25)
    check([s["ids"] for s in segs] == [[1], [2], [3, 4]],
          f"乱序输入按时间升序/同刻按id ({[s['ids'] for s in segs]})")
    # 空输入
    check(segment_by_time([], 30) == [], "空输入返回空列表")


def part2_batched_fetch():
    from app.ui.spot_dialog import fetch_photo_state

    print("\n[2] 分批取数 fetch_photo_state (>500张)")
    global lib_fetch
    d = LIB_FETCH
    if d.exists():
        shutil.rmtree(d)
    from app.db import Library
    lib_fetch = Library(d)
    lib_fetch.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib_fetch.conn.execute("SELECT id FROM batches").fetchone()["id"]
    ids = []
    for i in range(520):
        pid = lib_fetch.add_photo(str(d / f"f{i}.jpg"), f"h{i}", 1, 1.0,
                                  10, 10, bid)
        dt = f"2026-12-{(i % 5) + 1:02d} {(i % 24):02d}:{i % 60:02d}:00"
        lib_fetch.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)", (pid, dt))
        ids.append(pid)
    lib_fetch.conn.commit()
    state = fetch_photo_state(lib_fetch, ids)
    check(len(state) == 520, f"520张全部取回 ({len(state)})")
    expect = dict(zip(ids, [f"2026-12-{(i % 5) + 1:02d} {(i % 24):02d}:"
                            f"{i % 60:02d}:00" for i in range(520)]))
    bad = [pid for pid in ids if state[pid][0] != expect[pid]]
    check(not bad, f"分批结果与逐张预期一致 (坏例{len(bad)}个)")
    sid = lib_fetch.create_spot("取数点", 10.0, 20.0)
    lib_fetch.set_photos_spot(ids[:7], sid)
    state2 = fetch_photo_state(lib_fetch, ids[:520])
    check(all(state2[p][3] == sid for p in ids[:7])
          and all(state2[p][3] is None for p in ids[7:]),
          "spot_id一并带出且分批合并正确")


def _make_lib(d: Path):
    if d.exists():
        shutil.rmtree(d)
    from app.db import Library
    lib = Library(d)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    return lib, bid


_n = [0]


def add_p(lib, bid, dt=None, gps=None):
    _n[0] += 1
    pid = lib.add_photo(str(LIB / f"p{_n[0]}.jpg"), f"hash{_n[0]}", 1, 1.0,
                        100, 100, bid)
    if dt:
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original, gps_lat, gps_lon) "
            "VALUES(?,?,?,?)", (pid, dt, gps[0] if gps else None,
                                gps[1] if gps else None))
    return pid


def spot_count(lib, sid):
    return lib.conn.execute("SELECT COUNT(*) FROM photos WHERE spot_id=?",
                            (sid,)).fetchone()[0]


def part3_multi_dialog(lib, bid, ids_m1, sp_nh, sp_wan, sp_po):
    from PySide6.QtWidgets import QLabel, QPushButton
    import app.ui.spot_dialog as sd

    print("\n[3] 多段模式: 分段区/逐段挂载/自动跳段/间隔切换/全部挂")
    dlg = sd.BatchSpotDialog(lib, None, ids_m1)
    dlg.resize(560, 700)
    dlg.show()
    APP.processEvents()

    check(hasattr(dlg, "seg_list") and dlg.seg_list.isVisible(),
          "分段区可见(多段模式)")
    check(dlg.gap_combo.currentText() == t("60 分钟", "60 min")
          and dlg.gap_combo.currentData() == 60, "间隔下拉默认60分钟")
    check(dlg.seg_list.count() == 3,
          f"默认间隔(60分)分3段 ({dlg.seg_list.count()})")
    check(all(dlg.seg_list.itemWidget(dlg.seg_list.item(i)) is None
              for i in range(dlg.seg_list.count())),
          "分段列表不使用 itemWidget 叠加绘制(防文字重影)")
    heads = [lb for lb in dlg.findChildren(QLabel)
             if lb.text() == t("为这 6 张照片设置鸟点",
                               f"Set spots for these 6 photos")]
    check(bool(heads), "标题=『为这 6 张照片设置鸟点』(多段版)")
    check(dlg.apply_btn.text() == t("挂到 2026-12-08（3 张）",
                                    "Mount 2026-12-08 (3 photos)"),
          f"默认选中第1段, 按钮显示该段 ({dlg.apply_btn.text()})")
    check(not any(b.text() == t("跳过", "Skip")
                  for b in dlg.findChildren(QPushButton)),
          "多段模式左下按钮不是『跳过』")
    check(any(b.text() == t("完成", "Done")
              for b in dlg.findChildren(QPushButton)),
          "多段模式左下按钮=『完成』")
    check(dlg.all_btn.text() == t("全部 6 张挂到同一鸟点",
                                  "Mount all 6 to one spot"),
          f"整批按钮文案 ({dlg.all_btn.text()})")

    # GPS推荐: 第1段3张有GPS, 300米内=南汇东滩
    check(dlg.gps_hint.isVisible() and "南汇东滩" in dlg.gps_hint.text()
          and "米" in dlg.gps_hint.text(),
          f"GPS提示显示南汇东滩·米 ({dlg.gps_hint.text()})")
    cur = dlg.slist.listw.currentItem()
    check(cur is not None and cur.data(Qt.UserRole).get("id") == sp_nh,
          "GPS推荐把南汇东滩设为列表当前项(高亮)")

    # 选第1段(默认已选)+点选鸟点「湾里」+点「挂到…」
    wan_item = _spot_item(dlg.slist, sp_wan)
    dlg.slist.listw.setCurrentItem(wan_item)
    check(dlg.apply_btn.isEnabled() and dlg.all_btn.isEnabled(),
          "列表有当前项后两个应用按钮点亮")
    dlg.apply_btn.click()
    APP.processEvents()
    a_ids, b_ids, c_ids = ids_m1[:3], ids_m1[3:4], ids_m1[4:]
    check(spot_count(lib, sp_wan) == 3
          and all(lib.conn.execute("SELECT spot_id FROM photos WHERE id=?",
                                   (p,)).fetchone()[0] == sp_wan
                  for p in a_ids),
          "只有第1段的3张挂上湾里")
    check(all(lib.conn.execute("SELECT spot_id FROM photos WHERE id=?",
                               (p,)).fetchone()[0] is None
              for p in b_ids + c_ids), "第2、3段未动")
    check(dlg.isVisible(), "应用后对话框未关闭")
    check(dlg.applied and dlg.spot_name == "湾里"
          and dlg.applied_spots == ["湾里"], "applied/spot_name/applied_spots")
    check(dlg.seg_list.item(0).text().endswith(t(" → 湾里", " → 湾里")),
          f"第1段行文字已更新 ({dlg.seg_list.item(0).text()})")
    check(dlg.seg_list.currentRow() == 1, "自动跳到下一段未设置的段(第2段)")

    # 多选第2、3段一起挂
    dlg.seg_list.item(2).setSelected(True)
    APP.processEvents()
    check(dlg.apply_btn.text() == t("挂到选中的 2 段（3 张）",
                                    "Mount 2 segments (3 photos)"),
          f"多选按钮文案 ({dlg.apply_btn.text()})")
    dlg.slist.listw.setCurrentItem(_spot_item(dlg.slist, sp_po))
    dlg.apply_btn.click()
    APP.processEvents()
    check(all(lib.conn.execute("SELECT spot_id FROM photos WHERE id=?",
                               (p,)).fetchone()[0] == sp_po
              for p in b_ids + c_ids), "第2、3段一起挂上坡上")
    check(dlg.applied_spots == ["湾里", "坡上"] and dlg.spot_name is None,
          "applied_spots按顺序去重; 挂过两个点后spot_name=None")
    check(dlg.seg_list.currentRow() == -1, "全部段已挂: 无下一段可跳")

    # 切换间隔: 重新分段, 已挂的不丢(按天=前两段混挂→显示"多个鸟点"; 第2段仍→坡上)
    mounted_before = lib.conn.execute(
        "SELECT COUNT(*) FROM photos WHERE spot_id IS NOT NULL").fetchone()[0]
    h_3seg = dlg.seg_list.height()
    dlg.gap_combo.setCurrentIndex(4)   # 按天
    APP.processEvents()
    h_2seg = dlg.seg_list.height()
    check(dlg.seg_list.count() == 2
          and "2026-12-08 · 4 张" in dlg.seg_list.item(0).text()
          and dlg.seg_list.item(0).text().endswith(t(" · 多个鸟点",
                                                     " · Multiple spots"))
          and dlg.seg_list.item(1).text().endswith(" → 坡上"),
          f"切到按天分2段且混挂段如实显示 ({[dlg.seg_list.item(i).text() for i in range(2)]})")
    check(h_2seg < h_3seg,
          f"切换间隔后分段列表高度同步收缩 (3段={h_3seg}px → 2段={h_2seg}px)")
    check(all(dlg.seg_list.itemWidget(dlg.seg_list.item(i)) is None
              for i in range(dlg.seg_list.count())),
          "切间隔重填后仍无 itemWidget 叠加")
    dlg.gap_combo.setCurrentIndex(0)   # 15分钟
    APP.processEvents()
    check(dlg.seg_list.count() == 3
          and dlg.seg_list.item(0).text().endswith(" → 湾里")
          and dlg.seg_list.item(1).text().endswith(" → 坡上")
          and dlg.seg_list.item(2).text().endswith(" → 坡上")
          and lib.conn.execute(
              "SELECT COUNT(*) FROM photos WHERE spot_id IS NOT NULL")
          .fetchone()[0] == mounted_before,
          "切到15分钟重新分3段且已挂照片不丢")
    check(dlg.seg_list.height() == h_3seg,
          f"切回3段后分段列表高度恢复 ({dlg.seg_list.height()}px == {h_3seg}px)")
    check(not dlg.apply_btn.isEnabled(), "切换间隔后无段选中: 应用按钮置灰")
    dlg.reject()
    dlg.deleteLater()
    APP.processEvents()


def part3b_mixed_state(lib, bid, sp_wan, sp_po):
    import app.ui.spot_dialog as sd

    print("\n[3b] 分段行三态(已挂同一点/未设置/多个鸟点) + 自动跳段口径")
    # 三段: 段1全未挂, 段2整段挂湾里, 段3混挂(坡上+未挂)
    x1 = add_p(lib, bid, "2026-12-13 08:00:00")
    x2 = add_p(lib, bid, "2026-12-13 09:00:00")
    x3 = add_p(lib, bid, "2026-12-14 09:00:00")
    x4 = add_p(lib, bid, "2026-12-14 09:05:00")
    lib.set_photos_spot([x2], sp_wan)
    lib.set_photos_spot([x3], sp_po)
    lib.conn.commit()
    dlg = sd.BatchSpotDialog(lib, None, [x1, x2, x3, x4])
    dlg.resize(560, 700)
    dlg.show()
    APP.processEvents()
    check(dlg.seg_list.count() == 3, f"60分间隔分3段 ({dlg.seg_list.count()})")
    check(dlg.seg_list.item(0).text().endswith(t(" · 未设置", " · Not set")),
          f"段1全未挂→『未设置』 ({dlg.seg_list.item(0).text()})")
    check(dlg.seg_list.item(1).text().endswith(" → 湾里"),
          f"段2整段挂同一点→『→ 湾里』 ({dlg.seg_list.item(1).text()})")
    check(dlg.seg_list.item(2).text().endswith(t(" · 多个鸟点",
                                                 " · Multiple spots")),
          f"段3一部分挂/异点→『多个鸟点』 ({dlg.seg_list.item(2).text()})")
    # 挂掉段1 → 自动跳到段3(跳过已整段挂好的段2): "非'全挂同一点'"即待处理
    dlg.slist.listw.setCurrentItem(_spot_item(dlg.slist, sp_po))
    check(dlg.apply_btn.isEnabled(), "列表有当前项+段选中: 按钮点亮")
    dlg.apply_btn.click()
    APP.processEvents()
    check(dlg.seg_list.item(0).text().endswith(" → 坡上"), "段1已挂坡上")
    check(dlg.seg_list.currentRow() == 2,
          f"自动跳段: 跳过整段已挂的段2, 停在『多个鸟点』的段3 (row={dlg.seg_list.currentRow()})")
    check(all(lib.conn.execute("SELECT spot_id FROM photos WHERE id=?",
                               (p,)).fetchone()[0] == sp_po for p in [x1]),
          "只有段1的照片写上了坡上")
    dlg.reject()
    dlg.deleteLater()
    APP.processEvents()


def _spot_item(slist, sid):
    for i in range(slist.listw.count()):
        d = slist.listw.item(i).data(Qt.UserRole)
        if d and d.get("kind") == "spot" and d.get("id") == sid:
            return slist.listw.item(i)
    return None


def part4_no_gps_multi(lib, bid, ids_m2, sp_wan, sp_po):
    import app.ui.spot_dialog as sd
    from PySide6.QtWidgets import QDialog

    print("\n[4] 无GPS多段: 防误挂/输入名字+回车/整批挂并关闭")
    before = {s["id"]: spot_count(lib, s["id"]) for s in lib.spots_overview()}
    dlg = sd.BatchSpotDialog(lib, None, ids_m2)
    dlg.resize(560, 700)
    dlg.show()
    APP.processEvents()
    check(dlg.seg_list.count() == 1, f"默认60分间隔下是1段 ({dlg.seg_list.count()})")
    h_1seg = dlg.seg_list.height()
    dlg.gap_combo.setCurrentIndex(1)   # 切到30分钟 → 2段
    APP.processEvents()
    check(dlg.seg_list.count() == 2, f"30分间隔分2段 ({dlg.seg_list.count()})")
    check(dlg.seg_list.height() > h_1seg,
          f"1段切2段后分段列表高度同步增高 ({h_1seg}px → {dlg.seg_list.height()}px)")
    check(all(dlg.seg_list.itemWidget(dlg.seg_list.item(i)) is None
              for i in range(dlg.seg_list.count())),
          "无GPS多段切换后仍无 itemWidget 叠加")
    check(not dlg.gps_hint.isVisible(), "无GPS: 无任何GPS提示")
    check(not dlg.apply_btn.isEnabled() and not dlg.all_btn.isEnabled(),
          "刚打开: 两个应用按钮置灰(列表无当前项)")
    dlg.slist.trigger_current()      # 无选中+搜索框为空
    after = {s["id"]: spot_count(lib, s["id"]) for s in lib.spots_overview()}
    check(before == after, "无选中+空搜索按回车: 不写库")
    check(dlg.slist.status.text() == t("请先在列表中点选一个鸟点",
                                       "Select a spot in the list first"),
          f"状态行给出提示 ({dlg.slist.status.text()})")
    # 输入名字+回车 → 第一个匹配项应用到选中段
    dlg.seg_list.item(0).setSelected(True)
    APP.processEvents()
    dlg.slist.search.setText("湾里")
    APP.processEvents()
    dlg.slist.trigger_current()
    APP.processEvents()
    check(all(lib.conn.execute("SELECT spot_id FROM photos WHERE id=?",
                               (p,)).fetchone()[0] == sp_wan
              for p in ids_m2[:2]),
          "输入名字+回车=应用第一个匹配项到选中段(前2张)")
    check(lib.conn.execute("SELECT spot_id FROM photos WHERE id=?",
                           (ids_m2[2],)).fetchone()[0] is None, "第2段未动")
    check(dlg.isVisible() and dlg.applied, "回车应用后对话框未关, applied=True")
    # 「全部 N 张挂到同一鸟点」→ 整批挂并关闭
    dlg.seg_list.item(1).setSelected(True)
    dlg.slist.search.setText("")     # 清掉过滤, 否则坡上不在列表里
    APP.processEvents()
    dlg.slist.listw.setCurrentItem(_spot_item(dlg.slist, sp_po))
    dlg.all_btn.click()
    APP.processEvents()
    check(all(lib.conn.execute("SELECT spot_id FROM photos WHERE id=?",
                               (p,)).fetchone()[0] == sp_po
              for p in ids_m2), "整批3张全挂坡上")
    check(dlg.result() == int(QDialog.DialogCode.Accepted)
          and not dlg.isVisible(), "整批按钮挂上并关闭对话框")
    check(dlg.applied_spots == ["湾里", "坡上"], "dlg.applied_spots记录两点")
    dlg.deleteLater()
    APP.processEvents()


def part5_single_mode(lib, bid, ids_s1, sp_wan):
    import app.ui.spot_dialog as sd
    from PySide6.QtWidgets import QDialog, QLabel, QPushButton

    print("\n[5] 单段模式: 界面同旧版/应用整批并关闭")
    dlg = sd.BatchSpotDialog(lib, None, ids_s1)
    dlg.show()
    APP.processEvents()
    check(not hasattr(dlg, "seg_list") and not hasattr(dlg, "gap_combo")
          and not hasattr(dlg, "all_btn"), "单段模式无分段区/间隔/整批按钮")
    check(not dlg.gps_hint.isVisible(), "单段无GPS: 无提示")
    heads = [lb for lb in dlg.findChildren(QLabel)
             if lb.text() == t("为这 3 张照片设置同一个鸟点？",
                               "Set the same spot for these 3 photos?")]
    check(bool(heads), "标题同旧版『…同一个鸟点？』")
    check(dlg.apply_btn.text() == t("应用到 3 张", "Apply to 3"),
          f"应用按钮同旧版 ({dlg.apply_btn.text()})")
    check(any(b.text() == t("跳过", "Skip")
              for b in dlg.findChildren(QPushButton)),
          "左下按钮=『跳过』(单段)")
    check(not dlg.apply_btn.isEnabled(), "刚打开应用按钮置灰")
    dlg.slist.trigger_current()
    check(all(lib.conn.execute("SELECT spot_id FROM photos WHERE id=?",
                               (p,)).fetchone()[0] is None for p in ids_s1),
          "无选中+空搜索: 不写库")
    check(dlg.slist.status.text() == t("请先在列表中点选一个鸟点",
                                       "Select a spot in the list first"),
          "单段同样给出提示")
    dlg.slist.listw.setCurrentItem(_spot_item(dlg.slist, sp_wan))
    check(dlg.apply_btn.isEnabled(), "列表有当前项后按钮点亮")
    dlg.apply_btn.click()
    APP.processEvents()
    check(all(lib.conn.execute("SELECT spot_id FROM photos WHERE id=?",
                               (p,)).fetchone()[0] == sp_wan
              for p in ids_s1), "应用后整批挂上")
    check(dlg.result() == int(QDialog.DialogCode.Accepted)
          and not dlg.isVisible(), "单段应用后关闭")
    dlg.deleteLater()
    APP.processEvents()


def part6_gps_single(lib, bid, ids_s2, sp_nh):
    import app.ui.spot_dialog as sd

    print("\n[6] 单段模式GPS推荐")
    dlg = sd.BatchSpotDialog(lib, None, ids_s2)
    dlg.show()
    APP.processEvents()
    check(dlg.gps_hint.isVisible() and "南汇东滩" in dlg.gps_hint.text()
          and "米" in dlg.gps_hint.text(),
          f"单段GPS提示 ({dlg.gps_hint.text()})")
    cur = dlg.slist.listw.currentItem()
    check(cur is not None and cur.data(Qt.UserRole).get("id") == sp_nh,
          "单段同样高亮最近鸟点")
    dlg.reject()
    dlg.deleteLater()
    APP.processEvents()


def part7_spot_pick_dialog(lib, bid, sp_wan):
    import app.ui.spot_dialog as sd

    print("\n[7] 单张对话框(SpotPickDialog)防误挂")
    pid = add_p(lib, bid)
    photo, _recs = lib.photo_detail(pid)
    dlg = sd.SpotPickDialog(lib, photo)
    dlg.show()
    APP.processEvents()
    check(not dlg.attach_btn.isEnabled(), "刚打开挂载按钮置灰")
    before = spot_count(lib, sp_wan)
    dlg.slist.trigger_current()
    APP.processEvents()
    check(spot_count(lib, sp_wan) == before and not dlg.changed
          and dlg.isVisible(),
          "无选中+空搜索回车: 不写库不关框")
    check(dlg.slist.status.text() == t("请先在列表中点选一个鸟点",
                                       "Select a spot in the list first"),
          f"状态行提示 ({dlg.slist.status.text()})")
    dlg.slist.search.setText("湾里")
    APP.processEvents()
    dlg.slist.trigger_current()
    APP.processEvents()
    check(dlg.changed and lib.conn.execute(
        "SELECT spot_id FROM photos WHERE id=?", (pid,)).fetchone()[0]
        == sp_wan, "输入名字+回车: 挂上第一个匹配项")
    check(dlg.result() == int(dlg.DialogCode.Accepted), "挂上后关闭")
    dlg.deleteLater()
    APP.processEvents()


def part8_import_page(lib, bid, ids_m1):
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtWidgets import QInputDialog

    print("\n[8] 导入页: 新建鸟点取消回记忆选择 + _import_done三种文案")
    import app.ui.import_page as ip
    import app.ui.spot_dialog as sd

    class _Win(QObject):
        library_changed = Signal()

        def start_recognition(self):
            pass

    win = _Win()
    page = ip.ImportPage(lib, PROJ / "assets", win)
    _orig_get = QInputDialog.getText
    QInputDialog.getText = staticmethod(lambda *a, **k: ("", False))
    try:
        none_idx = page.spot_combo.findData(ip.ImportPage.NONE)
        page.spot_combo.setCurrentIndex(none_idx)
        page.spot_combo.setCurrentIndex(page.spot_combo.findData(ip.ImportPage.NEW))
        APP.processEvents()
    finally:
        QInputDialog.getText = _orig_get
    check(page.spot_combo.currentData() == ip.ImportPage.NONE
          and page.spot_combo.currentIndex() == none_idx,
          f"取消『新建鸟点』后回到「不挂鸟点」 ({page.spot_combo.currentText()})")

    # 成功分支也要更新记忆: 记忆A → 新建成X → 再选新建并取消 → 仍停在X
    QInputDialog.getText = staticmethod(lambda *a, **k: ("测试新点X", True))
    try:
        page.spot_combo.setCurrentIndex(
            page.spot_combo.findData(ip.ImportPage.AUTO))   # 记忆=AUTO
        page.spot_combo.setCurrentIndex(
            page.spot_combo.findData(ip.ImportPage.NEW))
        APP.processEvents()
        x_data = page.spot_combo.currentData()
    finally:
        QInputDialog.getText = _orig_get
    check(isinstance(x_data, int),
          f"『测试新点X』建成功并选中 (data={x_data})")
    QInputDialog.getText = staticmethod(lambda *a, **k: ("", False))
    try:
        page.spot_combo.setCurrentIndex(
            page.spot_combo.findData(ip.ImportPage.NEW))
        APP.processEvents()
    finally:
        QInputDialog.getText = _orig_get
    check(page.spot_combo.currentData() == x_data
          and "测试新点X" in page.spot_combo.currentText(),
          f"再选新建并取消: 仍停在刚建的X ({page.spot_combo.currentText()})")
    lib.conn.execute("DELETE FROM spots WHERE name=?", ("测试新点X",))
    lib.conn.commit()

    # _import_done 三种状态文案(桩掉模态对话框, 直接触发槽)
    page._last_spot_choice = ip.ImportPage.NONE
    stats = {"added": 2, "skipped_dup": 0, "failed": 0, "batch_id": bid}
    real_bsd = sd.BatchSpotDialog

    class _StubDlg:
        applied = False
        spot_name = None
        applied_spots: list = []

        def __init__(self, *a, **k):
            pass

        def exec(self):
            return 0

    try:
        sd.BatchSpotDialog = _StubDlg
        _StubDlg.applied, _StubDlg.spot_name = True, "湾里"
        _StubDlg.applied_spots = ["湾里"]
        page._import_done(dict(stats))
        t1 = page.status.text()
        check("已挂到「湾里」" in t1, f"1个鸟点文案 ({t1})")
        _StubDlg.spot_name = None
        _StubDlg.applied_spots = ["湾里", "坡上"]
        page._import_done(dict(stats))
        t2 = page.status.text()
        check("已分段挂到 2 个鸟点" in t2, f"多鸟点文案 ({t2})")
        _StubDlg.applied, _StubDlg.spot_name, _StubDlg.applied_spots = \
            True, None, []
        page._import_done(dict(stats))
        t3 = page.status.text()
        check("已取消挂载" in t3 and "None" not in t3, f"解除挂载文案 ({t3})")
    finally:
        sd.BatchSpotDialog = real_bsd


def part9_timeline_filter():
    print("\n[9] 时间线鸟点筛选(n_photos键/itemData名字)")
    global lib_tl
    from app.ui.timeline import TimelinePage
    import app.media as media
    from PIL import Image

    lib_tl, bid = _make_lib(LIB_TL)
    sid = lib_tl.create_spot("东滩 (北)", 30.9, 121.95)
    pids = []
    for i, dt in enumerate(("2026-12-08 06:00:00", "2026-12-08 06:10:00",
                            "2026-12-08 07:00:00", "2026-12-08 07:20:00")):
        p = LIB_TL / f"t{i}.jpg"
        Image.new("RGB", (320, 240), (90, 120, 150)).save(p, "JPEG")
        pid = lib_tl.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                               p.stat().st_mtime, 320, 240, bid)
        lib_tl.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)", (pid, dt))
        pids.append(pid)
    lib_tl.set_photos_spot(pids[:2], sid)
    lib_tl.conn.commit()

    page = TimelinePage(lib_tl, None)
    page.resize(1200, 800)
    page.show()
    APP.processEvents()
    page.refresh(force=True)
    APP.processEvents()
    idx = page.spot_filter.findData("东滩 (北)")
    check(idx > 0, "下拉项itemData存的是鸟点准确名字")
    check(page.spot_filter.itemText(idx) == "东滩 (北) (2)",
          f"下拉显示张数 (got '{page.spot_filter.itemText(idx)}')")
    page.spot_filter.setCurrentIndex(idx)
    APP.processEvents()
    check(set(page._order_ids) == set(pids[:2]),
          f"筛选后恰好是挂在该点的2张 ({sorted(page._order_ids)})")
    page.spot_filter.setCurrentIndex(0)
    APP.processEvents()
    check(set(page._order_ids) == set(pids), "选回全部: 4张都在")
    page.close()
    page.deleteLater()
    APP.processEvents()


def _activate(dlg, ms=2500) -> bool:
    """show+raise+activateWindow后轮询, activeWindow真指到本窗口才算成功。"""
    import time
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    waited = 0
    while waited < ms:
        APP.processEvents()
        if APP.activeWindow() is dlg and dlg.isActiveWindow():
            return True
        time.sleep(0.02)
        waited += 20
    return bool(APP.activeWindow() is dlg and dlg.isActiveWindow())


def _lum(c):
    return 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()


def _check_row_readable(tag, parent, lw, item, mode):
    """真点选一行后grab整窗, 断言选中行文字与底色亮度对比(主题修复回归)。
    grab整窗而非viewport: 列表QSS背景透明, viewport离屏抓取会把未绘制区域
    留成黑块, 不是用户真实观感。"""
    from PySide6.QtCore import QRect
    from PySide6.QtTest import QTest
    rect = lw.visualItemRect(item)
    QTest.mouseClick(lw.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, rect.center())
    APP.processEvents()
    check(lw.currentItem() is item, f"[{tag}] 真实鼠标点击选中了该行")
    img = parent.grab().toImage()
    top = lw.viewport().mapTo(parent, rect.topLeft())
    sx = img.width() / max(1, parent.width())    # 设备像素比适配
    sy = img.height() / max(1, parent.height())
    r = QRect(int(top.x() * sx), int(top.y() * sy),
              max(1, int(rect.width() * sx)),
              max(1, int(rect.height() * sy)))
    lums = sorted(_lum(img.pixelColor(x, y))
                  for y in range(max(0, r.top()), min(img.height(), r.bottom()))
                  for x in range(max(0, r.left()), min(img.width(), r.right())))
    lo, hi, med = lums[0], lums[-1], lums[len(lums) // 2]
    if mode == "light":
        check(lo < 90 and med > 180,
              f"[{tag}] 浅色: 选中行文字深(lo={lo:.0f}<90) 底色浅(med={med:.0f}>180)")
    else:
        check(hi > 170 and med < 90,
              f"[{tag}] 深色: 选中行文字亮(hi={hi:.0f}>170) 底色深(med={med:.0f}<90)")


def part10_en_and_shots(lib, bid):
    import re
    from verify_i18n import collect_texts, zh_residue
    import app.ui.spot_dialog as sd
    from app import theme
    from app.i18n import set_lang

    print("\n[10] 主题化截图 + 选中行可读性(真激活窗口) + EN文案")
    shots = PROJ / "data/ui_shots"
    shots.mkdir(exist_ok=True)
    # QSS规则断言: QListWidget::item:selected 必须显式给文字色(主题修复)
    for cdict, mode in ((theme.LIGHT, "light"), (theme.DARK, "dark")):
        m = re.search(r"QListWidget::item:selected\s*\{[^}]*\}",
                      theme._build_qss(cdict, mode))
        check(bool(m) and "color:" in (m.group(0) if m else ""),
              f"[{mode}] QSS选中规则含color: "
              f"({m.group(0).strip() if m else '规则未找到'})")

    # 多段夹具: 前段已挂湾里, 后段未挂
    m1 = add_p(lib, bid, "2026-12-12 08:00:00")
    m2 = add_p(lib, bid, "2026-12-12 08:03:00")
    m3 = add_p(lib, bid, "2026-12-12 13:00:00")
    lib.set_photos_spot([m1, m2], _sid_by_name(lib, "湾里"))
    lib.conn.commit()
    data = [s["name"] for s in lib.spots_overview()]
    zh_re = re.compile(r"[\u4e00-\u9fff]")

    for mode, lang, fname in (("light", "zh", "spot_segments_zh.png"),
                              ("light", "en", "spot_segments_en.png"),
                              ("dark", "zh", "spot_segments_zh_dark.png"),
                              ("dark", "en", "spot_segments_en_dark.png")):
        theme.apply_theme(APP, mode)
        set_lang(lang)
        dlg = sd.BatchSpotDialog(lib, None, [m1, m2, m3])
        dlg.resize(640, 720)   # EN按钮文字较长, 加宽避免截断
        if not _activate(dlg):
            print(f"  ⚠ [{mode}/{lang}] 窗口未能成为activeWindow, "
                  "截图按未激活状态如实出")
        check(dlg.seg_list.count() == 2
              and dlg.seg_list.item(0).text().endswith(" → 湾里")
              and dlg.seg_list.item(1).text().endswith(
                  t(" · 未设置", " · Not set")),
              f"[{mode}/{lang}] 多段夹具: 第1段已挂湾里, 第2段未设置")
        if lang == "en":
            texts = collect_texts(dlg)
            bad = [s for s in zh_residue(texts, data) if zh_re.search(s)]
            check(not bad, f"EN模式对话框无中文残留 ({bad[:3]})")
        lw = dlg.slist.listw
        item = next((lw.item(i) for i in range(lw.count())
                     if (lw.item(i).data(Qt.UserRole) or {}).get("kind")
                     == "spot"), None)
        check(item is not None, f"[{mode}/{lang}] 列表有可点选的鸟点行")
        if item is not None:
            _check_row_readable(f"{mode}/{lang}", dlg, lw, item, mode)
        pm = dlg.grab()
        pm.save(str(shots / fname))
        check(not pm.isNull(), f"[{mode}/{lang}] 截图已存 data/ui_shots/{fname}")
        dlg.reject()
        dlg.deleteLater()
        APP.processEvents()
    set_lang("zh")
    theme.apply_theme(APP, "light")


def part11_other_lists(lib):
    """主题修复对其它QListWidget的观感(选鸟种/地图搜索结果), 出图供人工复核。"""
    from PySide6.QtCore import QRect
    from PySide6.QtTest import QTest
    from app import theme

    print("\n[11] 同一规则受益的其它列表(species_pick/地图搜索结果)截图")

    def _click_row(lw, row):
        it = lw.item(min(row, lw.count() - 1))
        if it is None:
            return None
        rect = lw.visualItemRect(it)
        QTest.mouseClick(lw.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, rect.center())
        APP.processEvents()
        return it

    from app.ui.species_pick import SpeciesPickDialog
    dlg = SpeciesPickDialog(lib)
    dlg.resize(560, 640)
    if not _activate(dlg):
        print("  ⚠ species_pick 窗口未能激活, 截图按未激活状态如实出")
    APP.processEvents()
    it = _click_row(dlg.listw, 1)
    ok = dlg.grab()
    ok.save(str(PROJ / "data/ui_shots/sel_readable_species_pick.png"))
    check(dlg.listw.currentItem() is it and not ok.isNull(),
          "species_pick: 点选一行并出图 data/ui_shots/sel_readable_species_pick.png")
    dlg.close()
    dlg.deleteLater()
    APP.processEvents()

    # 地图页WebEngine用桩(同verify_i18n), 只看搜索结果列表
    from PySide6.QtWidgets import QWidget
    import app.ui.amap_view as amv

    class _StubAmap(QWidget):
        from PySide6.QtCore import Signal as _S
        spot_clicked = _S(dict)
        center_moved = _S(float, float, float)
        picked_wgs84 = _S(float, float)
        _center_state = (35.0, 105.0, 4.0)

        def __init__(self, lib_, parent=None):
            super().__init__(parent)

        def ensure_keys(self):
            return False

        def set_spots(self, *a, **k):
            pass

        def focus_wgs84(self, *a, **k):
            pass

        def fit_wgs84(self, *a, **k):
            pass

        def set_pick(self, on):
            pass

    real_amap = amv.AmapView
    amv.AmapView = _StubAmap
    try:
        from app.ui.map_page import MapPage
        page = MapPage(lib, None)
        page.resize(1100, 700)
        if not _activate(page):
            print("  ⚠ map页窗口未能激活, 截图按未激活状态如实出")
        page._on_search_results([
            {"name": "南汇东滩湿地公园", "location": "121.933000,30.876000",
             "wgs": True},
            {"name": "滴水湖", "location": "121.930000,30.870000",
             "wgs": True},
            {"name": "奥林匹克森林公园", "location": "116.390000,40.002000",
             "wgs": True}])
        APP.processEvents()
        it = _click_row(page.result_list, 0)
        pm = page.grab()
        pm.save(str(PROJ / "data/ui_shots/sel_readable_map_results.png"))
        check(page.result_list.currentItem() is it and not pm.isNull(),
              "地图搜索结果: 点选一行并出图 data/ui_shots/sel_readable_map_results.png")
        page.close()
        page.deleteLater()
        APP.processEvents()
    finally:
        amv.AmapView = real_amap


def _sid_by_name(lib, name):
    return lib.conn.execute("SELECT id FROM spots WHERE name=?",
                            (name,)).fetchone()["id"]


def main():
    global APP, lib

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts,
                              True)
    APP = QApplication(sys.argv)
    from app import theme
    theme.apply_theme(APP, "light")
    from app import i18n
    from app.i18n import t
    i18n.set_lang("zh")

    part1_segment_by_time()
    part2_batched_fetch()

    print("\n---- 对话框/页面夹具库 ----")
    lib, bid = _make_lib(LIB)
    gps_a = (30.8705, 121.9305)
    gps_b = (30.8712, 121.9310)
    gps_c = (30.8700, 121.9300)
    gps_d = (30.8720, 121.9320)
    ids_m1 = [
        add_p(lib, bid, "2026-12-08 07:30:00", gps_a),
        add_p(lib, bid, "2026-12-08 07:31:00", gps_b),
        add_p(lib, bid, "2026-12-08 07:45:00", gps_c),
        add_p(lib, bid, "2026-12-08 12:00:00"),
        add_p(lib, bid, "2026-12-09 09:00:00"),
        add_p(lib, bid, "2026-12-09 09:10:00"),
    ]
    ids_m2 = [add_p(lib, bid, "2026-12-10 10:00:00"),
              add_p(lib, bid, "2026-12-10 10:05:00"),
              add_p(lib, bid, "2026-12-10 10:40:00")]
    ids_s1 = [add_p(lib, bid, "2026-12-10 08:00:00"),
              add_p(lib, bid, "2026-12-10 08:05:00"),
              add_p(lib, bid, "2026-12-10 08:10:00")]
    ids_s2 = [add_p(lib, bid, "2026-12-11 09:00:00", gps_a),
              add_p(lib, bid, "2026-12-11 09:05:00", gps_d)]
    lib.conn.commit()
    sp_nh = lib.create_spot("南汇东滩", 30.87, 121.93)
    sp_wan = lib.create_spot("湾里")
    sp_po = lib.create_spot("坡上")

    part3_multi_dialog(lib, bid, ids_m1, sp_nh, sp_wan, sp_po)
    part3b_mixed_state(lib, bid, sp_wan, sp_po)
    part4_no_gps_multi(lib, bid, ids_m2, sp_wan, sp_po)
    part5_single_mode(lib, bid, ids_s1, sp_wan)
    part6_gps_single(lib, bid, ids_s2, sp_nh)
    part7_spot_pick_dialog(lib, bid, sp_wan)
    part8_import_page(lib, bid, ids_m1)
    part9_timeline_filter()
    part10_en_and_shots(lib, bid)
    part11_other_lists(lib)

    # ---- 清理临时库 ----
    try:
        lib.close()
        lib_tl.close()
        lib_fetch.close()
    except Exception:
        pass
    for d in (LIB, LIB_TL, LIB_FETCH):
        shutil.rmtree(d, ignore_errors=True)

    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
