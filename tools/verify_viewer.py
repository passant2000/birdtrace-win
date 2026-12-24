# -*- coding: utf-8 -*-
"""查看器回归: 图片自适应视口 + 最小化/最大化按钮 + 手动缩放不被抢。

用法: .venv/Scripts/python.exe tools/verify_viewer.py
输出: 断言结果 + data/ui_shots/viewer_fit_*.png 供目检。
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

from PySide6.QtCore import (QEventLoop, QObject, QPoint, Qt, QTimer, Signal)
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

SHOTS = PROJ / "data" / "ui_shots"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def fill_ratio(view):
    """图片在视口内的映射矩形相对视口的覆盖率(KeepAspectRatio下短边=1)。"""
    br = view._item.sceneBoundingRect()
    poly = view.mapFromScene(br)
    r = poly.boundingRect()
    vw, vh = view.viewport().width(), view.viewport().height()
    return (r.width() / vw, r.height() / vh, r.x(), r.y())


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    from app import theme
    theme.apply_theme(app, "light")
    from app.db import Library
    from app.ui.viewer import PhotoViewer

    lib = Library(PROJ / "data" / "demo_lib")
    ids = [r["id"] for r in lib.conn.execute(
        "SELECT id FROM photos ORDER BY id").fetchall()]
    assert ids, "demo_lib无照片"
    dlg = PhotoViewer(lib, None, ids[0], ids)
    dlg.show()

    def wait(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    wait(600)

    print("[1] 窗口按钮")
    check(bool(dlg.windowFlags() & Qt.WindowMinMaxButtonsHint),
          "windowFlags含WindowMinMaxButtonsHint(标题栏有最小化/最大化)")
    check(bool(dlg.windowFlags() & Qt.WindowCloseButtonHint), "保留关闭按钮")

    print("[2] 首次打开即自适应(修复四周空白)")
    rw, rh, rx, ry = fill_ratio(dlg.view)
    check(max(rw, rh) > 0.95,
          f"打开时图片贴合视口 短边覆盖率max={max(rw, rh):.2f}(>0.95)")
    check(rw <= 1.05 and rh <= 1.05, f"不越界 w={rw:.2f} h={rh:.2f}")
    dlg.grab().save(str(SHOTS / "viewer_fit_1200.png"), "PNG")

    print("[3] 拉伸/缩小窗口跟随适配")
    dlg.resize(900, 700)
    wait(400)
    rw2, rh2, _, _ = fill_ratio(dlg.view)
    check(max(rw2, rh2) > 0.95, f"缩小到900x700仍贴合 max={max(rw2, rh2):.2f}")
    dlg.resize(1500, 950)
    wait(400)
    rw3, rh3, _, _ = fill_ratio(dlg.view)
    check(max(rw3, rh3) > 0.95, f"放大到1500x950仍贴合 max={max(rw3, rh3):.2f}")
    dlg.grab().save(str(SHOTS / "viewer_fit_1500.png"), "PNG")

    print("[4] 手动缩放后窗口变化不再抢视角, 双击恢复自适应")
    dlg.view._zoom_by(2.0)
    t_before = dlg.view.transform().m11()
    dlg.resize(1100, 800)
    wait(400)
    check(abs(dlg.view.transform().m11() - t_before) < 1e-6,
          "手动缩放2x后resize视角不变")
    dlg.view._user_zoomed = False
    dlg.view.fit()
    wait(200)
    rw4, rh4, _, _ = fill_ratio(dlg.view)
    check(max(rw4, rh4) > 0.95, "双击后恢复自适应")

    print("[5] top5候选下拉框(点名字改鸟功能已移除, 2026-11-05用户)")
    import json as _json
    from PySide6.QtWidgets import QComboBox, QLabel
    top5_db = _json.loads(lib.conn.execute(
        "SELECT top5_json FROM records WHERE photo_id=? AND rank=1",
        (ids[0],)).fetchone()[0])
    combos = dlg.findChildren(QComboBox)
    items = [combos[0].itemText(i) for i in range(combos[0].count())] \
        if combos else []
    check(len(items) == len(top5_db) and len(items) >= 2,
          f"下拉框=识别top5 ({items})")
    check(any("✓" in it for it in items), "当前鸟种带✓标记")
    # 鸟种名=纯展示标签: 点名字弹候选改鸟功能已按用户要求移除(2026-11-05)——
    # 无手型光标/无tooltip/无mousePressEvent
    rec0 = lib.photo_detail(ids[0])[1][0]
    check(rec0.get("top5_json"), "photo_detail经视图带回top5_json")
    s0 = lib.species_info(rec0["species_code"])
    sname0 = s0["cn"] if s0 else rec0["species_code"]
    titles = [lb for lb in dlg.findChildren(QLabel)
              if lb.text().startswith(sname0)]
    check(bool(titles), "鸟种名标签存在")
    if titles:
        t0 = titles[0]
        check(t0.cursor().shape() != Qt.PointingHandCursor
              and t0.toolTip() == "",
              "鸟种名不可点(无手型光标/无tooltip)")
    # 下拉候选仍是改鸟种通道(demo_lib共享fixture: 测完还原)
    if len(top5_db) >= 2:
        from PySide6.QtCore import QObject, Signal

        class _W(QObject):
            library_changed = Signal()
        dlg.win = _W()          # _confirm会发win.library_changed
        c2 = top5_db[1]["code"]
        dlg._confirm(rec0["record_id"], c2)
        eff = lib.conn.execute(
            "SELECT COALESCE(confirmed_code, species_code) FROM records "
            "WHERE id=?", (rec0["record_id"],)).fetchone()[0]
        check(eff == c2, f"下拉候选改鸟种仍可用 ({eff}=={c2})")
        lib.conn.execute(
            "UPDATE records SET confirmed_code=NULL, reviewed=0 WHERE id=?",
            (rec0["record_id"],))
        lib.conn.commit()

    print("[6] v_records老库视图迁移(缺top5_json自动重建)")
    import shutil
    MIG = PROJ / "data/viewer_mig_check"
    if MIG.exists():
        shutil.rmtree(MIG)
    lib2 = Library(MIG)
    lib2.conn.execute("DROP VIEW v_records")   # 降级成旧定义
    lib2.conn.execute(
        "CREATE VIEW v_records AS SELECT r.id AS record_id, r.photo_id, "
        "r.species_code, r.rank, r.confidence, r.source, r.reviewed "
        "FROM records r JOIN photos p ON p.id = r.photo_id")
    lib2.conn.commit()
    lib2.close()
    lib3 = Library(MIG)                        # 重开→_migrate应重建
    vcols = {r["name"] for r in lib3.conn.execute(
        "PRAGMA table_info(v_records)")}
    check("top5_json" in vcols and "eff_code" in vcols,
          f"老库视图自动重建含top5_json ({sorted(vcols)[:4]}…)")
    lib3.close()

    print("[7] 信息表AI美学行数值弱化(16.5补丁②, 2026-12-13)")
    import re
    row = re.search(r"<tr><td width='48'[^>]*>[^<]*AI 美学.*?</tr>",
                    dlg.info.text(), re.S)
    check(bool(row), "信息表存在 AI 美学行")
    if row:
        # dim=True: 数值单元格带弱化色; " / 10</td>" 确保数字在
        # 火花图标的橙色 span 之外(图标保留 theme.ORANGE)。
        # V07/K3(2026-12-23): 弱化色 LABEL_3(2.21:1 不可读)→LABEL_2
        check(f"<td style='color:{theme.LABEL_2}'>" in row.group(0)
              and " / 10</td>" in row.group(0),
              "美学分数值带弱化色 style 且在图标span之外(图标保持橙色)")

    from app.i18n import t as _t
    n = len(ids)

    print("[8] P1-2 鼠标翻页入口(大图两侧 ‹ › + 第 i / N)")
    check(dlg.prev_btn is not None and dlg.next_btn is not None,
          "大图两侧存在「‹ ›」翻页按钮")
    check(not dlg.info_scroll.isAncestorOf(dlg.prev_btn)
          and not dlg.info_scroll.isAncestorOf(dlg.next_btn),
          "翻页按钮位于大图两侧(不在右栏滚动区)")
    dlg.open_photo(ids[0], ids)
    wait(300)
    check(dlg.page_lab.text() == _t(f"第 1 / {n}", f"1 / {n}"),
          f"页码显示 第 1 / {n} (实际 {dlg.page_lab.text()!r})")
    check(f"1 / {n}" in dlg.navi.text(), "navi 提示与页码数字一致")
    check(not dlg.prev_btn.isEnabled(), "首张时「‹」禁用")
    check(dlg.next_btn.isEnabled(), "首张时「›」可用")
    dlg.next_btn.click()
    wait(300)
    check(dlg.index == 1
          and dlg.page_lab.text() == _t(f"第 2 / {n}", f"2 / {n}"),
          f"点击「›」翻到下一张 (index={dlg.index}, "
          f"page={dlg.page_lab.text()!r})")
    check(dlg.prev_btn.isEnabled(), "非首张时「‹」可用")
    dlg.prev_btn.click()
    wait(300)
    check(dlg.index == 0, f"点击「‹」翻回上一张 (index={dlg.index})")
    dlg.open_photo(ids[-1], ids)
    wait(300)
    check(dlg.page_lab.text() == _t(f"第 {n} / {n}", f"{n} / {n}")
          and not dlg.next_btn.isEnabled() and dlg.prev_btn.isEnabled(),
          f"末张显示 第 {n} / {n} 且「›」禁用")
    dlg.prev_btn.click()
    wait(300)
    check(dlg.index == n - 2, f"末张点击「‹」可翻回 (index={dlg.index})")

    print("[9] P1-3 判断区置顶固定 + 信息区滚动 + 底部动作固定")
    judge_widgets = [("星级条", dlg._star_bar_w),
                     ("建议星", dlg.auto_star_lab),
                     ("采纳建议", dlg.adopt_btn),
                     ("保留(K)", dlg.pick_btns["keep"]),
                     ("待定(P)", dlg.pick_btns["pending"]),
                     ("拒绝(X)", dlg.pick_btns["reject"]),
                     ("清除(U)", dlg.pick_btns[""]),
                     ("备注输入框", dlg.pick_note_edit)]
    check(all(dlg.judgment_box.isAncestorOf(w) for _, w in judge_widgets)
          and all(not dlg.info_scroll.isAncestorOf(w)
                  for _, w in judge_widgets),
          "星级/建议星/采纳/保留/备注全部在判断区且不在滚动区")
    info_ok = (dlg.info_scroll.isAncestorOf(dlg.info)
               and dlg.info_scroll.isAncestorOf(dlg.tags_lab)
               and dlg.info_scroll.isAncestorOf(dlg.cp_lab)
               and dlg.info_scroll.isAncestorOf(dlg.group_bar))
    if dlg.records_box.count():
        info_ok = info_ok and dlg.info_scroll.isAncestorOf(
            dlg.records_box.itemAt(0).widget())
    check(info_ok, "识别结果/元数据/标签/版权/连拍操作留在滚动区")

    def _y_top(w):
        return w.mapTo(dlg, QPoint(0, 0)).y()

    def _y_bottom(w):
        return w.mapTo(dlg, QPoint(0, w.height())).y()

    dlg.resize(1024, 600)
    wait(500)
    scroll_top = _y_top(dlg.info_scroll)
    check(_y_bottom(dlg.judgment_box) <= scroll_top + 1,
          f"判断区位于滚动区上方 "
          f"(judge_bottom={_y_bottom(dlg.judgment_box)}, "
          f"scroll_top={scroll_top})")
    check(dlg.star_btns[0].isVisible() and dlg.pick_btns["keep"].isVisible()
          and dlg.pick_note_edit.isVisible(),
          "1024×600 下星级/保留/备注首屏可见")
    check(dlg.pick_note_edit.visibleRegion().boundingRect().height() > 0,
          "备注输入框未被裁出可见区")
    check(dlg.share_btn.isVisible()
          and _y_bottom(dlg.actions_box) <= dlg.height(),
          f"底部动作区完整可见 "
          f"(actions_bottom={_y_bottom(dlg.actions_box)}, "
          f"h={dlg.height()})")
    dlg.close()
    wait(200)

    print("[10] P1-4 打开期间不逐次刷新主窗口 + 关闭时一次刷新")
    snap10 = {pid: tuple(lib.conn.execute(
        "SELECT rating, pick, pick_note FROM photos WHERE id=?",
        (pid,)).fetchone()) for pid in ids[:3]}

    try:
        for pid in ids[:3]:
            lib.conn.execute(
                "UPDATE photos SET rating=0, pick='', pick_note='' "
                "WHERE id=?", (pid,))
        lib.conn.commit()

        class _Win(QObject):
            library_changed = Signal()

        win_c = _Win()
        hits = []
        win_c.library_changed.connect(lambda: hits.append(1))
        dv = PhotoViewer(lib, None, ids[0], ids[:3])
        dv.win = win_c
        dv.show()
        wait(300)
        dv._rate(4)
        dv._pick("keep")
        dv._pick("pending")
        row0 = lib.conn.execute(
            "SELECT rating, pick FROM photos WHERE id=?", (ids[0],)).fetchone()
        check(row0["rating"] == 4 and row0["pick"] == "pending",
              f"打星/保留已写库 (rating={row0['rating']}, "
              f"pick={row0['pick']!r})")
        check(len(hits) == 0,
              f"查看器打开期间不逐次刷新主窗口 (library_changed={len(hits)})")
        dv.close()
        wait(200)
        check(len(hits) == 1,
              f"关闭查看器时一次刷新主窗口 (library_changed={len(hits)})")

        hits2 = []
        win_c2 = _Win()
        win_c2.library_changed.connect(lambda: hits2.append(1))
        dv2 = PhotoViewer(lib, None, ids[1], ids[:3])
        dv2.win = win_c2
        dv2.show()
        wait(250)
        dv2._rate(2)
        check(len(hits2) == 0, "新会话打星同样延迟刷新")
        dv2.reject()
        wait(200)
        check(len(hits2) == 1,
              f"reject/Esc 关闭路径也恰好刷新一次 (library_changed={len(hits2)})")
    finally:
        for pid, (rt, pk, nt) in snap10.items():
            lib.conn.execute(
                "UPDATE photos SET rating=?, pick=?, pick_note=? WHERE id=?",
                (rt, pk, nt, pid))
        lib.conn.commit()

    print("[11] P1-5 备注不串图 / 输入框聚焦快捷键让位 / 清除保留留备注")
    snap11 = {pid: tuple(lib.conn.execute(
        "SELECT rating, pick, pick_note FROM photos WHERE id=?",
        (pid,)).fetchone()) for pid in ids[:3]}
    try:
        for pid in ids[:3]:
            lib.conn.execute(
                "UPDATE photos SET rating=0, pick='', pick_note='' "
                "WHERE id=?", (pid,))
        lib.conn.commit()

        hits3 = []
        win_n = _Win()
        win_n.library_changed.connect(lambda: hits3.append(1))
        dn = PhotoViewer(lib, None, ids[0], ids[:3])
        dn.win = win_n
        dn.resize(1024, 600)
        dn.show()
        wait(300)

        dn.pick_note_edit.setFocus()
        wait(80)
        dn.pick_note_edit.clear()
        QTest.keyClicks(dn.pick_note_edit, "12345kpxu0")
        wait(150)
        row = lib.conn.execute(
            "SELECT rating, pick FROM photos WHERE id=?",
            (ids[0],)).fetchone()
        check(dn.pick_note_edit.text() == "12345kpxu0"
              and row["rating"] == 0 and row["pick"] == ""
              and dn.index == 0,
              f"备注输入框聚焦时单键 1~5/K/P/X/U/0 让位 "
              f"(text={dn.pick_note_edit.text()!r}, rating={row['rating']}, "
              f"pick={row['pick']!r})")

        dn.pick_note_edit.clear()
        QTest.keyClicks(dn.pick_note_edit, "noteA")
        wait(80)
        dn.next_btn.click()             # 未回车就切图(触发提交+重置)
        wait(350)
        r0 = lib.conn.execute(
            "SELECT pick_note FROM photos WHERE id=?", (ids[0],)).fetchone()
        r1 = lib.conn.execute(
            "SELECT pick, pick_note FROM photos WHERE id=?",
            (ids[1],)).fetchone()
        check(dn.index == 1 and r0["pick_note"] == "noteA",
              f"未回车就切图: 备注先提交到原照片 (note={r0['pick_note']!r})")
        check(dn.pick_note_edit.text() == "" and r1["pick_note"] == "",
              f"切图后输入框重置为下一张备注(空), 旧备注不串图 "
              f"(edit={dn.pick_note_edit.text()!r}, note={r1['pick_note']!r})")
        check(len(hits3) == 0, "切图提交备注同样延迟到关闭刷新")

        dn._pick("keep")
        r1 = lib.conn.execute(
            "SELECT pick, pick_note FROM photos WHERE id=?",
            (ids[1],)).fetchone()
        check(r1["pick"] == "keep" and r1["pick_note"] == "",
              f"下一张按 K 不带上上一张备注 "
              f"(pick={r1['pick']!r}, note={r1['pick_note']!r})")

        dn.pick_note_edit.clear()
        QTest.keyClicks(dn.pick_note_edit, "keepNote")
        wait(80)
        dn._pick("")
        r1 = lib.conn.execute(
            "SELECT pick, pick_note FROM photos WHERE id=?",
            (ids[1],)).fetchone()
        check(r1["pick"] == "" and r1["pick_note"] == "keepNote",
              f"清除保留(U)保留备注不清空 "
              f"(pick={r1['pick']!r}, note={r1['pick_note']!r})")

        dn.pick_note_edit.clear()
        QTest.keyClicks(dn.pick_note_edit, "second")
        wait(80)
        dn.open_photo(ids[2], ids[:3])
        wait(300)
        r1 = lib.conn.execute(
            "SELECT pick_note FROM photos WHERE id=?", (ids[1],)).fetchone()
        check(r1["pick_note"] == "second"
              and dn.index == 2 and dn.pick_note_edit.text() == "",
              f"open_photo 切图前提交备注并重置输入框 "
              f"(note={r1['pick_note']!r}, edit={dn.pick_note_edit.text()!r})")

        dn.pick_note_edit.clear()
        QTest.keyClicks(dn.pick_note_edit, "enterNote")
        QTest.keyClick(dn.pick_note_edit, Qt.Key_Return)
        wait(180)
        r2 = lib.conn.execute(
            "SELECT pick_note FROM photos WHERE id=?", (ids[2],)).fetchone()
        check(r2["pick_note"] == "enterNote",
              f"回车保存备注仍生效 (note={r2['pick_note']!r})")
        check(len(hits3) == 0, "会话内所有改动均未提前刷新主窗口")
        dn.close()
        wait(200)
        check(len(hits3) == 1,
              f"关闭时统一刷新主窗口 (library_changed={len(hits3)})")
    finally:
        for pid, (rt, pk, nt) in snap11.items():
            lib.conn.execute(
                "UPDATE photos SET rating=?, pick=?, pick_note=? WHERE id=?",
                (rt, pk, nt, pid))
        lib.conn.commit()

    # ---------- [12] P1-10 查看器状态: 会话内缩放/对焦点保留 + 窗口几何记忆 ----------
    print("[12] P1-10 查看器: 会话内翻图保留缩放/对焦点; 窗口几何 prefs 记忆")
    from app.core import prefs as _prefs
    _old_viewer_pref = lib.get_setting("dlg:viewer", "")
    try:
        dz = PhotoViewer(lib, None, ids[0], ids[:3])
        dz.show()
        wait(400)
        dz.setWindowState(Qt.WindowState.WindowNoState)
        dz.resize(1000, 660)
        wait(300)

        # 手动缩放后翻到下一张: transform 与视口中心对焦点保持不变
        dz.view._zoom_by(2.0)
        wait(100)
        t_before = dz.view.transform().m11()
        rect_b = dz.view._scene.sceneRect()
        c_b = dz.view.mapToScene(dz.view.viewport().rect().center())
        rel_b = ((c_b.x() - rect_b.x()) / rect_b.width(),
                 (c_b.y() - rect_b.y()) / rect_b.height())
        check(dz.view._user_zoomed and not dz.view._need_fit,
              f"P1-10 前置: 手动缩放生效 (user_zoomed={dz.view._user_zoomed}, "
              f"m11={t_before:.4f})")
        dz.next_btn.click()
        wait(400)
        t_after = dz.view.transform().m11()
        rect_a = dz.view._scene.sceneRect()
        c_a = dz.view.mapToScene(dz.view.viewport().rect().center())
        rel_a = ((c_a.x() - rect_a.x()) / rect_a.width(),
                 (c_a.y() - rect_a.y()) / rect_a.height())
        check(dz.index == 1 and dz.view._user_zoomed
              and not dz.view._need_fit
              and abs(t_after - t_before) < 1e-6,
              f"P1-10 会话内翻图保留手动缩放 "
              f"(m11 {t_before:.4f}->{t_after:.4f}, "
              f"user_zoomed={dz.view._user_zoomed}, "
              f"need_fit={dz.view._need_fit})")
        check(abs(rel_a[0] - rel_b[0]) < 0.10
              and abs(rel_a[1] - rel_b[1]) < 0.10,
              f"P1-10 翻图保留对焦点 "
              f"(相对中心 {rel_b[0]:.2f},{rel_b[1]:.2f} -> "
              f"{rel_a[0]:.2f},{rel_a[1]:.2f})")

        # 恢复自动适配态后翻图仍跟随视口适配
        dz.view._user_zoomed = False
        dz.view.fit()
        wait(180)
        dz.next_btn.click()
        wait(350)
        rw, rh, _, _ = fill_ratio(dz.view)
        check(not dz.view._user_zoomed and max(rw, rh) > 0.95,
              f"P1-10 自动适配态翻图仍重新适配视口 "
              f"(user_zoomed={dz.view._user_zoomed}, max_fill="
              f"{max(rw, rh):.2f})")

        # 新开(open_photo)复位缩放为自适应
        dz.view._zoom_by(2.0)
        wait(100)
        check(dz.view._user_zoomed, "P1-10 前置: open_photo 前已手动缩放")
        dz.open_photo(ids[0], ids[:3])
        wait(400)
        rw2, rh2, _, _ = fill_ratio(dz.view)
        check(not dz.view._user_zoomed and max(rw2, rh2) > 0.95,
              f"P1-10 新开(open_photo)复位为自适应 "
              f"(user_zoomed={dz.view._user_zoomed}, "
              f"max_fill={max(rw2, rh2):.2f})")

        # 窗口几何(尺寸)记忆: 设 1000x660 关闭 → prefs 有 w/h → 重开恢复
        dz.setWindowState(Qt.WindowState.WindowNoState)
        dz.resize(1000, 660)
        wait(300)
        dz.close()
        wait(300)
        m = _prefs.recall(lib, "viewer")
        check(int(m.get("w", 0)) == 1000 and int(m.get("h", 0)) == 660
              and m.get("max") is False,
              f"P1-10 关闭时窗口几何已写入 prefs (got {m})")
        dz2 = PhotoViewer(lib, None, ids[0], ids[:3])
        dz2.show()
        wait(450)
        check(abs(dz2.width() - 1000) <= 4
              and abs(dz2.height() - 660) <= 4,
              f"P1-10 重开恢复窗口尺寸≈1000x660 "
              f"(got {dz2.width()}x{dz2.height()})")
        rw3, rh3, _, _ = fill_ratio(dz2.view)
        check(not dz2.view._user_zoomed and max(rw3, rh3) > 0.95,
              f"P1-10 重开不强制恢复上次缩放, 仍按视口自适应 "
              f"(user_zoomed={dz2.view._user_zoomed}, "
              f"max_fill={max(rw3, rh3):.2f})")
        dz2.close()
        wait(250)
    finally:
        if _old_viewer_pref:
            lib.set_setting("dlg:viewer", _old_viewer_pref)
        else:
            lib.conn.execute("DELETE FROM settings WHERE key='dlg:viewer'")
            lib.conn.commit()

    # ---------- [13] P2-8/P2-9/P2-11 查看器可发现性/建议星语义/撤销 ----------
    print("[13] P2-8/P2-9/P2-11 查看器提示行/缩放按钮/建议星中文/撤销")
    from app.ui.viewer import (PhotoViewer as _PV, auto_suggestion_text,
                               auto_suggestion_tooltip)
    from app.core.mark_undo import MarkUndo
    from PySide6.QtWidgets import QPushButton as _QPB

    snap13 = {pid: tuple(lib.conn.execute(
        "SELECT rating, pick, pick_note FROM photos WHERE id=?",
        (pid,)).fetchone()) for pid in ids[:3]}
    try:
        MarkUndo.get(lib).clear()
        dv = _PV(lib, None, ids[0], ids[:3])
        dv.show()
        wait(450)
        hint = dv.navi.text()
        check(all(x in hint for x in ("1~5 打星", "0 清星", "K 保留",
                                      "P 待定", "X 拒绝", "U 清除",
                                      "Ctrl+Z 撤销", "← → 切换")),
              f"P2-8/P2-11 常驻提示行含选片快捷键 ({hint!r})")
        btns = dv.findChildren(_QPB)
        bad_focus = [b.text() for b in btns
                     if b.autoDefault() or b.focusPolicy()
                     != Qt.FocusPolicy.NoFocus]
        check(not bad_focus,
              f"P2-8 按钮统一 autoDefault(False)+NoFocus (got {bad_focus})")
        check(dv.fit_btn.text() == _t("适应窗口", "Fit window")
              and dv.zoom_100_btn.text() == "100%"
              and dv.zoom_pct_lab.text().endswith("%"),
              f"P2-8 适应窗口/100%/缩放百分比存在 "
              f"({dv.fit_btn.text()!r}, {dv.zoom_100_btn.text()!r}, "
              f"{dv.zoom_pct_lab.text()!r})")
        dv.zoom_100_btn.click()
        wait(250)
        check(abs(dv.view.current_zoom() - 1.0) < 1e-6
              and dv.zoom_pct_lab.text() == "100%"
              and dv.view._user_zoomed,
              f"P2-8 100% 按钮=原始像素 1:1 "
              f"(m11={dv.view.current_zoom():.4f}, "
              f"pct={dv.zoom_pct_lab.text()!r})")
        dv.fit_btn.click()
        wait(300)
        rw, rh, _, _ = fill_ratio(dv.view)
        check(not dv.view._user_zoomed and max(rw, rh) > 0.95
              and dv.zoom_pct_lab.text().endswith("%"),
              f"P2-8 适应窗口恢复自动适配 "
              f"(user_zoomed={dv.view._user_zoomed}, fill={max(rw, rh):.2f}, "
              f"pct={dv.zoom_pct_lab.text()!r})")

        # P2-9: auto_reason 机器键 → 中文短句(展示层, 不改库)
        fragment_map = {
            "low_sharpness": "清晰度不足",
            "top_quota": "高星名额",
            "eye_capped": "眼部",
            "burst_capped": "连拍",
            "low_aesthetics": "美学",
            "angle_poor": "角度",
            "no_bird": "未检测到鸟",
            "low_confidence": "待确认物种",
            "incomplete_metrics": "指标不完整",
            "batch_incomplete": "批次",
            "not_recognized": "尚未识别",
            "recognition_failed": "识别失败",
            "result_incomplete": "不完整",
            "detection_failed": "检测失败",
        }
        bad_reason = []
        for key, frag in fragment_map.items():
            txt = auto_suggestion_text(None, key)
            if frag not in txt or key in txt or "未评分" not in txt:
                bad_reason.append((key, txt))
        check(not bad_reason,
              f"P2-9 auto_rating=NULL 各未评分原因均中文显示 "
              f"(got {bad_reason})")
        old_photo = dict(dv.photo)
        dv.photo.update({"auto_rating": 0, "auto_reason": "low_sharpness",
                         "rating": 0})
        dv._sync_auto_ui()
        check("不推荐" in dv.auto_star_lab.text()
              and "仅参考" in dv.auto_star_lab.text()
              and "淘汰" not in dv.auto_star_lab.text(),
              f"P2-10 auto_rating=0 显示「不推荐（仅参考）」 "
              f"(got {dv.auto_star_lab.text()!r})")
        dv.photo.update({"auto_rating": None,
                         "auto_reason": "incomplete_metrics"})
        dv._sync_auto_ui()
        tip = dv.auto_star_lab.toolTip()
        check("指标不完整" in dv.auto_star_lab.text()
              and "未评分" in dv.auto_star_lab.text()
              and "仅参考" in tip
              and "不会自动改星级/保留决定" in tip
              and "incomplete_metrics" not in tip
              and "incomplete_metrics" not in dv.auto_star_lab.text(),
              f"P2-9 未评分原因中文+仅参考说明, tooltip 不露机器键 "
              f"(text={dv.auto_star_lab.text()!r}, tip={tip!r})")
        check("仅参考" in auto_suggestion_tooltip("low_sharpness"),
              "P2-9 tooltip 固定含仅参考说明")
        dv.photo.clear()
        dv.photo.update(old_photo)
        dv._sync_auto_ui()

        # P2-8: Ctrl+Z 撤销(打星 / 选片)
        dv.open_photo(ids[0], ids[:3])
        wait(300)
        MarkUndo.get(lib).clear()
        dv._rate(4)
        wait(120)
        r_after = lib.conn.execute(
            "SELECT rating FROM photos WHERE id=?", (ids[0],)).fetchone()["rating"]
        check(r_after == 4, f"P2-8 前置: 打星已写库 (rating={r_after})")
        dv.view.setFocus()
        wait(80)
        QTest.keyClick(dv, Qt.Key_Z, Qt.KeyboardModifier.ControlModifier)
        wait(350)
        r_undo = lib.conn.execute(
            "SELECT rating FROM photos WHERE id=?", (ids[0],)).fetchone()["rating"]
        check(r_undo == snap13[ids[0]][0]
              and dv.photo["rating"] == snap13[ids[0]][0]
              and "已撤销" in dv.status_lab.text()
              and "（1 张）" in dv.status_lab.text(),
              f"P2-8 Ctrl+Z 撤销打星 (db={r_undo}, "
              f"photo={dv.photo['rating']}, status={dv.status_lab.text()!r})")
        dv._pick("keep")
        wait(120)
        p_after = lib.conn.execute(
            "SELECT pick FROM photos WHERE id=?", (ids[0],)).fetchone()["pick"]
        check(p_after == "keep", f"P2-8 前置: 选片已写库 (pick={p_after!r})")
        dv.view.setFocus()
        wait(80)
        QTest.keyClick(dv, Qt.Key_Z, Qt.KeyboardModifier.ControlModifier)
        wait(350)
        p_undo = lib.conn.execute(
            "SELECT pick FROM photos WHERE id=?", (ids[0],)).fetchone()["pick"]
        check((p_undo or "") == (snap13[ids[0]][1] or "")
              and dv.photo.get("pick") == (snap13[ids[0]][1] or "")
              and "已撤销" in dv.status_lab.text(),
              f"P2-8 Ctrl+Z 撤销选片 (db={p_undo!r}, "
              f"photo={dv.photo.get('pick')!r}, "
              f"status={dv.status_lab.text()!r})")
        dv.close()
        wait(250)
    finally:
        MarkUndo.get(lib).clear()
        for pid, (rt, pk, nt) in snap13.items():
            lib.conn.execute(
                "UPDATE photos SET rating=?, pick=?, pick_note=? WHERE id=?",
                (rt, pk, nt, pid))
        lib.conn.commit()

    print()
    print("FAILED" if FAILED["v"] else "ALL PASS")
    app.quit()
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
