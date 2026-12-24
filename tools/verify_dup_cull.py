# -*- coding: utf-8 -*-
"""查重取舍功能级验证(WP-DUPCULL, 2026-12-15):
· 夹具库(自建自删, data/_accept/_dup_cull_check): 同内容文件×2(exact) +
  s 族 4 张(shift 0/0/18/26: 精确 2 张一组, 标准并成 4, 宽松不变) +
  m 族 10 张(9 张连拍 + m48 只在宽松档并入) + L 对(只有宽松档成组) +
  无关照片; 距离全部按生产口径(96px 缩略图 dHash)标定。
· 断言: 摘要与组数/排序(S6 未取舍在前) · 相似度三档重扫(精确 2 组/
  标准 2 组(成员变多)/宽松 3 组(+L 对), 符合夹具设计) · 数字键切换
  「拒绝」并恢复原值(S5: 上会话的 reject 恢复成 '') · D/K/V ·
  完全相同组 D+回车后只剩最早导入那张未拒 · 回车=未标记全写 keep 并跳
  下一个未取舍组 · PgDn 只切组不写库 · 择优对比(→/X/←/K/空格/回车,
  冠军戴皇冠, 已标拒绝的跳过) · 同步缩放(两边 m11 相等, 误差 1e-6;
  关掉不同步) · ≥9 张组每页 8 张+翻页条+数字键作用于当前页+滚轮翻页
  (S2/S4) · 撤销本次全部 · 跨会话(S8): 关掉重开, 组落「已处理」,
  已处理视图取消一张仍已处理、全清后回到未取舍, 新相似照片并入后组头
  「新加入」提示(S7) · 移入隔离区/移除记录只删会话里标了拒绝的且原文件
  仍在磁盘 · 关闭有改动时 library_changed 发出(S1) · 英文界面无中文残留。
  2026-12-19 整改(P1/P2/P3): [9b] 单击只选中/双击只查看(R4) · 底部
  「标为拒绝」按钮(R5) · 每个标记一步的撤销栈 · [9c] 两张组可对比(R3) ·
  [9d] 对比中换组即退出且状态清空(R1) · 换组后 X/回车/D 只作用当前组
  (R2) · 换组后 X/回车/D/V/C 整串无异常(残留态回归保护)。
  2026-12-20 GPT终审整改(5.1/5.2): [5]/[8]/[9d]/[10] 状态变化后列表重建、
  已处理组移出未取舍列表、下一未取舍组按最新状态查找(含列表头部回绕) ·
  [12] 新增照片按重扫前后成员 PID 差集判定 · [12b] 初次部分标记用
  中性文案(不误报「本组有新加入的照片」)。

自包含: 临时库与照片放 data/_accept/_dup_cull_check/, 结束整个删除。
真实窗口平台跑(过程中会短暂弹窗)。不跑模型。
用法: cd /d/tmp2/birdtrace-win && .venv/Scripts/python.exe -X utf8 tools/verify_dup_cull.py
"""
from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_accept" / "_dup_cull_check"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def settle_before_exit():
    """收尾: 等线程排空→关顶层窗口→processEvents。"""
    import gc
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
            try:
                w.close()
                w.deleteLater()
            except RuntimeError:
                pass
        app.processEvents()
        gc.collect()


# ---------- 夹具(距离按生产口径=96px 缩略图 dHash 标定) ----------
def scene_s(shift: int):
    """s 族底图: 椭圆横移。标定: 0↔18=7, 18↔26=7, 0↔26=12, 0q75↔26=10。"""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (400, 300), (200, 210, 220))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 200, 400, 300], fill=(90, 130, 80))
    d.ellipse([150 + shift, 80, 250 + shift, 180], fill=(230, 190, 90))
    d.ellipse([180 + shift, 100, 220 + shift, 140], fill=(40, 40, 40))
    return im


def scene_m(k: int):
    """m 族(山景): 0~16 两两≤5(一组); 48 距族 9(只并入宽松档)。"""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (400, 300), (235, 228, 210))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 210, 400, 300], fill=(120, 100, 70))
    d.polygon([(40, 210), (150 + k, 90), (260, 210)], fill=(150, 120, 100))
    d.ellipse([290 + k // 2, 40, 350 + k // 2, 100], fill=(240, 200, 120))
    return im


def scene_l(v: int):
    """L 对: 1.0↔1.6=9(只有宽松档成组); 与其他场景距离≥18。"""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (400, 300), (25 + int(v * 6), 40, 70))
    d = ImageDraw.Draw(im)
    d.rectangle([60 + int(v * 30), 140, 180 + int(v * 30), 260],
                fill=(200, 170, 60))
    d.ellipse([250, 50, 330, 130], fill=(230, 230, 230))
    return im


def scene_u():
    """无关照片(与所有族距离≥18, 任何阈值都不入组)。"""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (400, 300), (30, 30, 40))
    d = ImageDraw.Draw(im)
    for i in range(0, 400, 40):
        d.rectangle([i, 100, i + 20, 280], fill=(180, 60, 60))
    d.ellipse([60, 40, 140, 120], fill=(90, 160, 220))
    return im


def build_fixture(root: Path):
    import app.media as media
    from app.db import Library

    src = root / "_src"
    src.mkdir(parents=True)
    scene_s(0).save(src / "s1.jpg", quality=92)
    scene_s(0).save(src / "s2.jpg", quality=75)
    scene_s(18).save(src / "s3.jpg", quality=92)
    scene_s(26).save(src / "s4.jpg", quality=92)
    for k in range(0, 18, 2):
        scene_m(k).save(src / f"m{k}.jpg", quality=90)
    scene_m(48).save(src / "m48.jpg", quality=90)
    scene_l(1).save(src / "la.jpg", quality=90)
    scene_l(1.6).save(src / "lb.jpg", quality=90)
    scene_u().save(src / "u.jpg", quality=95)
    shutil.copy(src / "u.jpg", src / "u2.jpg")        # 同内容 → exact 对
    # R8: 同一文件放进两个不同文件夹(同内容 → exact 对; 跨 2026-05 个月,
    # 不与 s 族比较), 文件在 plan 循环后入库
    for sub in ("sub1", "sub2"):
        (src / sub).mkdir(parents=True, exist_ok=True)
        scene_s(50).save(src / sub / "same.jpg", quality=95)

    lib = Library(root)
    lib.fill_species()
    lib.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) VALUES('copy',NULL,'CN',0)")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    kcode = lib.conn.execute(
        "SELECT code FROM species LIMIT 1").fetchone()["code"]

    plan = ([("s1", "2026-07-10 09:00:00"), ("s2", "2026-07-10 09:01:00"),
             ("s3", "2026-07-10 09:02:00"), ("s4", "2026-07-10 09:03:00")]
            + [(f"m{k}", f"2026-07-09 08:{k:02d}:00") for k in range(0, 18, 2)]
            + [("m48", "2026-07-09 08:24:00"),
               ("la", "2026-07-08 07:00:00"), ("lb", "2026-07-08 07:01:00"),
               ("u", "2026-07-11 10:00:00"), ("u2", "2026-07-11 10:01:00")])
    pids = {}
    for name, ts in plan:
        p = src / f"{name}.jpg"
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 400, 300, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)", (pid, ts))
        lib.add_records(pid, [{"species_code": kcode, "confidence": 0.9}])
        pids[name] = pid
    for sub in ("sub1", "sub2"):
        pq = src / sub / "same.jpg"
        pid = lib.add_photo(str(pq), media.file_hash(pq), pq.stat().st_size,
                            pq.stat().st_mtime, 400, 300, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, "2026-05-10 08:00:00"))
        lib.add_records(pid, [{"species_code": kcode, "confidence": 0.9}])
        pids["ex_" + sub] = pid
    lib.conn.execute("UPDATE photos SET aesthetic=8.1 WHERE id=?",
                     (pids["s2"],))
    lib.set_rating([pids["s1"]], 3)
    lib.conn.commit()
    return lib, pids, src


# ---------- 等待助手 ----------
def wait_scan(app, dlg):
    """singleShot(0) 的扫描在下一次事件循环里同步完成; 轮询到摘要变化。"""
    t0 = time.time()
    while time.time() - t0 < 10:
        app.processEvents()
        s = dlg.summary.text()
        if s and ("正在扫描" not in s) and ("Scanning" not in s):
            return True
        time.sleep(0.01)
    return False


def wait_cmp_loaded(app, dlg):
    """等待择优对比两边的原图后台解码完成。"""
    from PySide6.QtCore import QThreadPool
    t0 = time.time()
    while time.time() - t0 < 10:
        QThreadPool.globalInstance().waitForDone(30)
        app.processEvents()
        vl = dlg.gv.view_l._item.pixmap()
        vr = dlg.gv.view_r._item.pixmap()
        if vl is not None and vr is not None \
                and not vl.isNull() and not vr.isNull():
            return True
        time.sleep(0.02)
    return False


def wait_tiles(app, dlg):
    """等当前页照片块的缩略图任务排空并全部贴图。"""
    from PySide6.QtCore import QThreadPool
    t0 = time.time()
    while time.time() - t0 < 15:
        QThreadPool.globalInstance().waitForDone(30)
        app.processEvents()
        if dlg._tiles and all(tl._pm is not None for tl in dlg._tiles):
            return True
        time.sleep(0.02)
    return False


def tiles_ok(d):
    return bool(d._tiles) and all(tl._pm is not None for tl in d._tiles)


def group_with(dlg, pid):
    for g in dlg._groups:
        if pid in g["ids"]:
            return g
    return None


def select_group(dlg, g):
    dlg._select(dlg._visible.index(g))


def pick_of(lib, pid):
    r = lib.conn.execute("SELECT pick FROM photos WHERE id=?", (pid,)).fetchone()
    return (r["pick"] or "") if r else "<gone>"


def main():
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtWidgets import QApplication, QWidget

    app = QApplication(sys.argv)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    LIB_DIR.mkdir(parents=True)

    # 侧栏直接打开的替身(S1): 不依赖时间线页面, 只带信号与 assets
    class WinStub(QWidget):
        library_changed = Signal()

    win = WinStub()
    win.assets = None
    emitted = {"n": 0}
    win.library_changed.connect(lambda: emitted.__setitem__(
        "n", emitted["n"] + 1))

    try:
        run(app, win, emitted)
    finally:
        settle_before_exit()
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


def run(app, win, emitted):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton
    import app.ui.quarantine_dialog as qd_mod
    import app.ui.viewer as viewer_mod
    from app import i18n
    from app.db import Library
    from PySide6.QtCore import QThreadPool
    from app.core.dup_cull import load_photo_rows
    from app.ui.dup_dialog import DupDialog

    lib, pids, src = build_fixture(LIB_DIR)
    S1, S2, S3, S4 = pids["s1"], pids["s2"], pids["s3"], pids["s4"]
    S_SET = {S1, S2, S3, S4}
    MS = [pids[f"m{k}"] for k in range(0, 18, 2)]
    M48, LA, LB = pids["m48"], pids["la"], pids["lb"]
    U, U2 = pids["u"], pids["u2"]

    # ---------- [0] 数据层: find_duplicates 三档 + load_photo_rows ----------
    print("[0] 数据层: find_duplicates 三档 + load_photo_rows")
    EX1, EX2 = pids["ex_sub1"], pids["ex_sub2"]
    EX_SET = {EX1, EX2}
    res = lib.find_duplicates(similar_threshold=8)
    ex_sets = [set(g) for g in res["exact"]]
    check(len(res["exact"]) == 2 and {U, U2} in ex_sets and EX_SET in ex_sets,
          "标准阈值: exact=同内容对 2 组(含跨文件夹对)")
    sim8 = [set(g) for g in res["similar"]]
    check(S_SET in sim8 and set(MS) in sim8 and len(sim8) == 2
          and all(M48 not in g for g in sim8),
          f"标准阈值: similar={len(sim8)} 组(s 族 4 张 + m 族 9 张; m48 未并入)")
    check(res["scanned"] == 20, f"scanned=20 (得 {res['scanned']})")
    res6 = lib.find_duplicates(similar_threshold=6)
    sim6 = [set(g) for g in res6["similar"]]
    check({S1, S2} in sim6 and set(MS) in sim6 and S_SET not in sim6
          and len(sim6) == 2,
          "精确阈值(6): s3/s4 拆出, similar=2 组(s1+s2 与 m 族 9 张)")
    res12 = lib.find_duplicates(similar_threshold=12)
    sim12 = [set(g) for g in res12["similar"]]
    check(len(sim12) == 3 and set(MS) | {M48} in sim12 and {LA, LB} in sim12
          and S_SET in sim12,
          "宽松阈值(12): m48 并入 m 族, L 对成新组, similar=3 组")

    rows = load_photo_rows(lib, [S1, U])
    check(set(rows) == {S1, U} and rows[S1]["taken_at"] == "2026-07-10 09:00:00"
          and rows[S1]["rating"] == 3 and rows[S1]["pick"] == ""
          and rows[S1]["main_code"] and (rows[S1]["sp_cn"] or rows[S1]["sp_en"])
          and rows[U]["width"] == 400,
          "load_photo_rows: 字段口径(时间/星级/主鸟/宽高)")

    # ---------- [0b] 未取舍口径: 组内任意一张有 pick = 已处理 ----------
    print("[0b] 未取舍口径(任意一张有标记=已处理; 全无标记=未处理)")

    class _PDec:
        def __init__(self, picks):
            self._marks = picks

        def _pick_now(self, pid):
            return self._marks.get(pid, "")

    def _decided_of(picks):
        return DupDialog._is_decided(_PDec(picks), {"ids": list(picks)})

    check(_decided_of({1: "keep", 2: ""}) is True,
          "口径: 一张保留 + 一张未标 → 已处理")
    check(_decided_of({1: "", 2: "reject"}) is True,
          "口径: 一张拒绝 + 一张未标 → 已处理")
    check(_decided_of({1: "keep", 2: "reject", 3: ""}) is True,
          "口径: 混合(保留/拒绝/未标) → 已处理")
    check(_decided_of({1: "reject", 2: "reject"}) is True,
          "口径: 全拒绝 → 已处理")
    check(_decided_of({1: "", 2: ""}) is False,
          "口径: 全未标记 → 未处理")
    check(_decided_of({1: "pending", 2: ""}) is True,
          "口径: 一张待定 + 一张未标 → 已处理")

    # ---------- [1] 对话框: 扫描/摘要/列表/建议 ----------
    print("[1] 扫描/摘要/列表/建议保留")
    dlg = DupDialog(lib, win)
    dlg.show()
    check(wait_scan(app, dlg), "先显示窗口再扫(摘要从「正在扫描…」刷新)")
    check("扫描 20 张" in dlg.summary.text()
          and "完全相同 2 组" in dlg.summary.text()
          and "画面相似 2 组" in dlg.summary.text(),
          f"摘要行 ({dlg.summary.text()})")
    check(len(dlg._visible) == 4, f"未取舍视图 4 组 (得 {len(dlg._visible)})")
    vis_ids = [set(g["ids"]) for g in dlg._visible]
    check({frozenset(v) for v in vis_ids}
          == {frozenset({U, U2}), frozenset(EX_SET), frozenset(S_SET),
              frozenset(MS)}
          and vis_ids[2] == S_SET and vis_ids[3] == set(MS),
          "排序: 完全相同在前, 画面相似按时间倒序(s 族, m 族)")
    g_exact = next(g for g in dlg._visible if set(g["ids"]) == {U, U2})
    g_s, g_m = dlg._visible[2], dlg._visible[3]
    check(len(dlg._tiles) == 2 and dlg._cur_group() is g_exact,
          "默认选中第一组(完全相同), 页上 2 块")
    check(dlg._eff_keep(g_exact) == min(U, U2),
          "完全相同组建议保留=最早导入(added_at 并列取小 id)")
    check(dlg._tiles[0].sugg_keep and dlg._tiles[1].sugg_drop
          and not dlg._tiles[1].is_drop,
          "另一块带「建议拒绝」虚线提示(不代劳)")
    # R7(批次4): 组标题下方常驻图例 + 三类徽章/框 tooltip
    legend = dlg.gv.legend_lab
    check(legend.isVisibleTo(dlg) and "图例：" in legend.text()
          and "红色虚线框" in legend.text() and "蓝框" in legend.text(),
          f"R7: 组标题下有常驻图例 ({legend.text()[:28]}…)")
    check("建议保留：系统建议保留这一张" in dlg._tiles[0].toolTip()
          and "按 空格 或 回车 采纳" in dlg._tiles[1].toolTip(),
          "R7: 建议保留/建议拒绝 tooltip 写明下一步")
    check("蓝框 = 键盘焦点" in dlg._tiles[0].toolTip(),
          "R7: 焦点块 tooltip 沿用帮助里的蓝框说法")
    check("未取舍 4 组 · 已处理 0 组" in dlg.stat_lab.text(),
          f"页脚统计 ({dlg.stat_lab.text()})")
    check(dlg._rows[0]._decided is False and "未标记" in dlg._rows[0]._status,
          "列表行第二行小字=未标记")
    check(dlg.gv.hint_lab.text() == "",
          "组头提示行: 普通小组无提示(大组/新照片并入时才出现)")

    # R8: 同一文件放进两个文件夹的完全相同组 → 同哈希两块都要拿到图
    g_ex8 = next(g for g in dlg._groups if set(g["ids"]) == EX_SET)
    select_group(dlg, g_ex8)
    app.processEvents()
    check(wait_tiles(app, dlg) and tiles_ok(dlg),
          "R8: 同内容的完全相同组(跨文件夹), 两块缩略图都到齐")
    check(dlg._tiles[0]._pm is not None and dlg._tiles[1]._pm is not None,
          "R8: tile._pm 两块均非空")
    select_group(dlg, g_exact)
    app.processEvents()

    # ---------- [2] 相似度三档重扫(S2 夹具设计: 2 组→2 组(变大)→3 组) ----------
    print("[2] 相似度三档")
    dlg._thr.buttons[0].click()
    app.processEvents()
    wait_scan(app, dlg)
    gs6 = [set(g["ids"]) for g in dlg._groups if g["kind"] == "similar"]
    check(len(gs6) == 2 and {S1, S2} in gs6 and set(MS) in gs6,
          "精确(6): similar 2 组(s 族只剩 s1+s2)")
    dlg._thr.buttons[2].click()
    app.processEvents()
    wait_scan(app, dlg)
    gs12 = [set(g["ids"]) for g in dlg._groups if g["kind"] == "similar"]
    check(len(gs12) == 3 and set(MS) | {M48} in gs12 and {LA, LB} in gs12,
          "宽松(12): m48 并入, L 对成组, similar 3 组")
    dlg._thr.buttons[1].click()
    app.processEvents()
    wait_scan(app, dlg)
    check(len([g for g in dlg._groups if g["kind"] == "similar"]) == 2,
          "回到标准(8): similar 2 组")
    check(dlg.adopt_btn.isVisibleTo(dlg) and dlg.adopt_all_btn.isVisibleTo(dlg),
          "R3: 有完全相同组 → 采用建议两按钮出现")
    select_group(dlg, g_s)
    app.processEvents()
    check(dlg.adopt_btn.isVisibleTo(dlg) and not dlg.adopt_btn.isEnabled(),
          "R3: 相似组时「采用建议(本组)」不可点(不再弹提示框)")

    # ---------- [3] 数字键切换「拒绝」/再按恢复原值 ----------
    print("[3] 数字键切换与恢复")
    select_group(dlg, g_s)
    app.processEvents()
    check(len(dlg._tiles) == 4, f"s 组 4 张一页 4 块 (得 {len(dlg._tiles)})")
    tile2 = dlg._tiles[1]
    check(tile2.pid == S2, "第 2 块 = s2")
    QTest.keyClick(dlg, Qt.Key_2)
    app.processEvents()
    check(pick_of(lib, S2) == "reject", "数字键 2 → 库里 pick=reject")
    check(dlg._tiles[1].is_drop and "本次标记拒绝 1 张" in dlg.stat_lab.text(),
          "块变暗红框, 页脚「本次标记拒绝 1 张」")
    QTest.keyClick(dlg, Qt.Key_2)
    app.processEvents()
    check(pick_of(lib, S2) == "", "再按一次 → 恢复会话前的原值('')")

    # ---------- [4] D / K / V ----------
    print("[4] D 只留建议 / K 全部恢复 / V 查看器")
    QTest.keyClick(dlg, Qt.Key_D)
    app.processEvents()
    check(pick_of(lib, S2) == "reject" and pick_of(lib, S3) == "reject"
          and pick_of(lib, S4) == "reject" and pick_of(lib, S1) == "",
          "D: 除建议保留(打了星的 s1)外全部标「拒绝」")
    QTest.keyClick(dlg, Qt.Key_K)
    app.processEvents()
    check(all(pick_of(lib, p) == "" for p in (S2, S3, S4)),
          "K: 本组恢复(取消全部「拒绝」)")
    check(dlg._tiles[1].meta.get("aesthetic") == 8.1,
          "s2 的信息条带 AI 美学分(8.1)")

    class VStub:
        last = None

        def __init__(self, lib_, win_, pid, ids):
            VStub.last = (pid, list(ids))

        def exec(self):
            pass

    viewer_mod.PhotoViewer = VStub
    QTest.keyClick(dlg, Qt.Key_Left)   # 焦点回到第 1 张
    app.processEvents()
    QTest.keyClick(dlg, Qt.Key_V)
    app.processEvents()
    check(VStub.last is not None and VStub.last[0] == S1
          and set(VStub.last[1]) == S_SET,
          "V: 查看器收到焦点照片与整组 id 列表")
    # R5: 建议保留那张被标「拒绝」→ 不再戴冠; D 改选排序次一位
    QTest.keyClick(dlg, Qt.Key_1)
    app.processEvents()
    check(dlg._tiles[0].is_drop and not dlg._tiles[0].sugg_keep,
          "R5: 建议保留那张被标「拒绝」后不再戴冠")
    QTest.keyClick(dlg, Qt.Key_D)
    app.processEvents()
    check(dlg._eff_keep(g_s) == S2 and pick_of(lib, S3) == "reject"
          and pick_of(lib, S4) == "reject",
          "R5: D 改选排序次一位(s2)只留它, 其余标「拒绝」")
    QTest.keyClick(dlg, Qt.Key_K)
    app.processEvents()
    dlg._user_keep.clear()      # 冠军建议复位, 不影响后续小节
    app.processEvents()
    check(all(pick_of(lib, p) == "" for p in (S1, S2, S3, S4)),
          "R5 后 K 全部恢复")

    # ---------- [5] 完全相同组: D + 回车 → 只剩最早导入那张未拒(S5 回车) ----------
    print("[5] 完全相同组 D+回车(回车把未标记写成 keep 并跳下一组)")
    select_group(dlg, g_exact)
    app.processEvents()
    QTest.keyClick(dlg, Qt.Key_D)
    app.processEvents()
    check(pick_of(lib, U2) == "reject" and pick_of(lib, U) == "",
          "采用建议: 最早导入那张不动, 其余标「拒绝」")
    QTest.keyClick(dlg, Qt.Key_Return)
    app.processEvents()
    check(pick_of(lib, U) == "keep" and pick_of(lib, U2) == "reject",
          "回车: 未标记的照片写成 keep; 只剩最早导入那张未拒(它是 keep)")
    check(dlg._cur_group() is not None
          and set(dlg._cur_group()["ids"]) != {U, U2},
          "回车后跳到下一个未取舍组")
    check({U, U2} not in [set(g["ids"]) for g in dlg._visible]
          and len(dlg._rows) == len(dlg._visible)
          and all(not r._decided for r in dlg._rows)
          and 0 <= dlg._cur < len(dlg._rows)
          and dlg._rows[dlg._cur]._active,
          "5.1: 回车提交后列表重建, 已处理组移出未取舍, 选中项同步")
    check("未取舍 3 组 · 已处理 1 组" in dlg.stat_lab.text(),
          "页脚统计随取舍更新")
    # 跨文件夹 exact 对也按建议落库(恢复确定性: 后续 PgDn 从 s → m)
    g_ex5 = next(g for g in dlg._visible if set(g["ids"]) == EX_SET)
    select_group(dlg, g_ex5)
    app.processEvents()
    QTest.keyClick(dlg, Qt.Key_D)
    app.processEvents()
    QTest.keyClick(dlg, Qt.Key_Return)
    app.processEvents()
    check(pick_of(lib, EX1) == "keep" and pick_of(lib, EX2) == "reject",
          "跨目录 exact 对按建议落库(各标各的)")

    # ---------- [6] PgDn 只切组不写库; 重扫耐久; 已取舍视图(S6) ----------
    print("[6] PgDn 不写库 / 重扫耐久 / 已取舍视图与排序")
    before = (pick_of(lib, S1), pick_of(lib, S2))
    QTest.keyClick(dlg, Qt.Key_PageDown)
    app.processEvents()
    check(dlg._cur_group() is not None
          and set(dlg._cur_group()["ids"]) == set(MS)
          and before == ("", ""),
          "PgDn 只切组(m 族), 不写任何标记")
    dlg._scan()
    app.processEvents()
    wait_scan(app, dlg)
    vis6 = [set(g["ids"]) for g in dlg._visible]
    check(vis6 == [S_SET, set(MS)],
          "重扫后未取舍视图=2 组(s/m), 已取舍的 exact 组不出现")
    check("未取舍 2 组 · 已处理 2 组" in dlg.stat_lab.text(),
          "重扫后统计不变(已处理按库判定, 耐重扫)")
    dlg.seg_stage.buttons[1].click()
    app.processEvents()
    row_uu = next(r for r in dlg._rows if U in r.g["ids"])
    check(len(dlg._rows) == 2 and row_uu._decided
          and "保留 1 · 拒绝 1" in row_uu._status,
          "已取舍视图: exact 组行变淡打勾, 状态=保留 1 · 拒绝 1")
    dlg.seg_stage.buttons[0].click()
    app.processEvents()
    check(all(not r._decided for r in dlg._rows),
          "未取舍视图: 全部行未打勾(排序口径: 未取舍恒在已取舍之前)")

    # ---------- [7] ≥9 张组: 每页 8 张/翻页/数字键作用于当前页/滚轮 ----------
    print("[7] 大组翻页(S2/S4)")
    g_m = group_with(dlg, MS[0])   # [6] 重扫后组对象已重建, 重新定位
    select_group(dlg, g_m)
    app.processEvents()
    check(len(dlg._tiles) == 8 and "第 1 / 2 页" in dlg.gv.page_lab.text(),
          f"9 张组每页 8 张, 翻页条 ({dlg.gv.page_lab.text()})")
    check("两两择优" in dlg.gv.hint_lab.text(),
          f"大组组头提示「这组有 9 张，按 C 两两择优」 "
          f"({dlg.gv.hint_lab.text()})")
    check(all(dlg._tiles[i].idx == i for i in range(8)),
          "页内圆标序号 1..8")
    QTest.keyClick(dlg, Qt.Key_8)
    app.processEvents()
    check(pick_of(lib, MS[7]) == "reject", "数字键 8 作用于当前页第 8 张(m14)")
    QTest.keyClick(dlg, Qt.Key_K)      # 恢复, 留给后面的对比测试一个干净队列
    app.processEvents()
    check(pick_of(lib, MS[7]) == "", "K 恢复 m14")
    dlg.gv.next_btn.click()
    app.processEvents()
    check(len(dlg._tiles) == 1 and "第 2 / 2 页" in dlg.gv.page_lab.text(),
          "翻页条 › → 第 2 页只剩 1 块(m16)")
    QTest.keyClick(dlg, Qt.Key_1)
    app.processEvents()
    check(pick_of(lib, MS[8]) == "reject", "数字键 1 作用于第 2 页第 1 张(m16)")
    check("第2页" in dlg.gv.page_sum.text().replace(" ", ""),
          f"翻页条汇总其他页的取舍 ({dlg.gv.page_sum.text()})")
    ev = QWheelEvent(QPointF(10, 10), QPointF(10, 10),
                     QPoint(0, 0), QPoint(0, 120), Qt.NoButton, Qt.NoModifier,
                     Qt.ScrollUpdate, False)
    app.sendEvent(dlg.gv.host, ev)
    app.processEvents()
    check("第 1 / 2 页" in dlg.gv.page_lab.text()
          and len(dlg._tiles) == 8,
          "照片区滚轮向上 = 翻到上一页(向下=下一页)")
    check(dlg._page == 0, "滚轮翻页落在第 1 页")

    # ---------- [8] 择优对比(S3/S4): →/X/←/K/空格/回车 + 同步缩放 ----------
    print("[8] 择优对比 + 同步缩放")
    QTest.keyClick(dlg, Qt.Key_C)
    app.processEvents()
    check(dlg._cmp_on and dlg.gv.stack.currentIndex() == 1,
          "C 进入择优对比(大组主力路径)")
    check(dlg._cmp_best == MS[0] and dlg._cmp_challenger() == MS[1],
          "进入时: 最优=建议保留(m0), 挑战者=时间序下一张未标拒绝的(m2)")
    check("对比进度 0 / 7" in dlg.gv.cmp_prog.text()
          and "当前最优：第 1 张" in dlg.gv.cmp_prog.text(),
          f"进度行, 已标拒绝的(m16)被跳过 ({dlg.gv.cmp_prog.text()})")
    check(wait_cmp_loaded(app, dlg), "两边原图后台解码完成")
    QTest.keyClick(dlg, Qt.Key_Right)
    app.processEvents()
    check(dlg._cmp_best == MS[1] and "对比进度 1 / 7" in dlg.gv.cmp_prog.text(),
          "→: 挑战者更好, 成为当前最优(进度 1/7)")
    QTest.keyClick(dlg, Qt.Key_X)
    app.processEvents()
    check(pick_of(lib, MS[2]) == "reject" and dlg._cmp_challenger() == MS[3],
          "X: 挑战者标「拒绝」并看下一张")
    QTest.keyClick(dlg, Qt.Key_Left)
    app.processEvents()
    check(dlg._cmp_best == MS[1] and dlg._cmp_challenger() == MS[2]
          and pick_of(lib, MS[2]) == "",
          "←: 回退一步, 恢复最优与挑战者, X 的「拒绝」也撤销")
    # 同步缩放: 左边滚轮放大 2 倍 → 右边同样缩放、停在同一相对位置
    dlg.gv.view_l._zoom_by(2.0)
    # 缩放后滚动条出现→视口 resize→另一边回同步是一串排队的异步事件:
    # 只调一次 processEvents 在机器忙时可能还没轮到(右视口尚未缩, 相对位置
    # 差 1 个场景像素就会误报, 2026-12-15 回归偶发), 这里给事件循环约
    # 0.25s 稳定后再断言——断言本身不放宽。
    for _ in range(12):
        app.processEvents()
        time.sleep(0.02)
    m11_l = dlg.gv.view_l.transform().m11()
    m11_r = dlg.gv.view_r.transform().m11()
    check(abs(m11_l - m11_r) <= 1e-6,
          f"同步缩放: 两边缩放系数相等 (L={m11_l:.6f} R={m11_r:.6f})")

    def frac(view):
        vis = view.mapToScene(view.viewport().rect()).boundingRect()
        return (vis.center().x() / view.scene().width(),
                vis.center().y() / view.scene().height())

    fl_, fr_ = frac(dlg.gv.view_l), frac(dlg.gv.view_r)
    check(abs(fl_[0] - fr_[0]) < 1e-6 and abs(fl_[1] - fr_[1]) < 1e-6,
          f"同步缩放: 相对位置一致 (L={fl_[0]:.4f},{fl_[1]:.4f} "
          f"R={fr_[0]:.4f},{fr_[1]:.4f})")
    check(m11_l > 1.5, f"确实放大到 200%+ (m11={m11_l:.2f})")
    dlg.gv.sync_chk.setChecked(False)
    app.processEvents()
    dlg.gv.view_l._zoom_by(1.25)
    app.processEvents()
    check(abs(dlg.gv.view_l.transform().m11()
              - dlg.gv.view_r.transform().m11()) > 1e-3,
          "关掉「同步缩放」后另一边不再跟随")
    dlg.gv.sync_chk.setChecked(True)
    app.processEvents()
    QTest.keyClick(dlg, Qt.Key_K)      # = →: m4 更好成为最优
    app.processEvents()
    check(dlg._cmp_best == MS[2] and dlg._cmp_challenger() == MS[3],
          "K: 挑战者更好(与 → 等效), 原最优回到待看序列")
    QTest.keyClick(dlg, Qt.Key_Space)
    app.processEvents()
    check(dlg._cmp_challenger() == MS[4] and pick_of(lib, MS[3]) == "",
          "空格: 不标, 看下一张")
    QTest.keyClick(dlg, Qt.Key_Return)
    app.processEvents()
    check(dlg._cmp_on is False and dlg.gv.stack.currentIndex() == 0,
          "回车: 结束对比回到网格")
    check(dlg._eff_keep(g_m) == MS[2],
          "冠军 m4 成为本组建议保留(戴皇冠)")
    check(all(pick_of(lib, p) == "keep" for p in MS[:8])
          and pick_of(lib, MS[8]) == "reject" and pick_of(lib, M48) == "",
          "回车=本组未标记全写 keep(冠军也在内), 已标拒绝的(m16)保持 reject")
    m_ids = set(MS)
    check(m_ids not in [set(g["ids"]) for g in dlg._visible],
          "5.1: 对比回车提交后 m 组移出未取舍列表")
    check(dlg._cur_group() is not None
          and set(dlg._cur_group()["ids"]) == S_SET,
          "5.1: 提交最后一组后从列表头部定位到未取舍组(s 组)")
    # 已处理视图里确认冠军皇冠落在 m 组块上
    dlg.seg_stage.buttons[1].click()
    app.processEvents()
    g_m_proc = next(g for g in dlg._visible if set(g["ids"]) == m_ids)
    select_group(dlg, g_m_proc)
    app.processEvents()
    idx_crown = [i for i, tl in enumerate(dlg._tiles)
                 if tl.sugg_keep and not tl.is_drop]
    check(len(idx_crown) == 1 and dlg._tiles[idx_crown[0]].pid == MS[2],
          "皇冠在冠军块上")
    dlg.seg_stage.buttons[0].click()
    app.processEvents()
    check("按 D 只留最优" in dlg.status_lab.text(),
          "结束提示: 按 D 只留最优, 其余标「拒绝」")

    # ---------- [9] 撤销本次全部 ----------
    print("[9] 撤销本次全部")
    check(dlg.undo_all_btn.isVisibleTo(dlg), "有改动时出现「撤销本次全部」")
    dlg.undo_all_btn.click()
    app.processEvents()
    check(all(pick_of(lib, p) == "" for p in [U, U2] + MS + [M48]),
          "撤销本次全部: 所有 pick 回到原值")
    check("未取舍 4 组 · 已处理 0 组" in dlg.stat_lab.text()
          and not dlg.undo_all_btn.isVisibleTo(dlg),
          "统计复位, 按钮隐藏")

    # ---------- [9b] R4/R5: 单击只选中 · 双击只查看 · drop_btn · 撤销栈 ----------
    print("[9b] R4/R5: 单击选中/双击查看/按钮标拒绝/撤销栈")
    from app.core.mark_undo import MarkUndo
    select_group(dlg, group_with(dlg, S1))   # s 组([9] 撤销后全部未标记)
    app.processEvents()
    wait_tiles(app, dlg)
    check(all(pick_of(lib, p) == "" for p in S_SET),
          "前置: s 组全部未标记([9] 撤销本次全部之后)")
    mu = MarkUndo.get(lib)
    snap0 = tuple(mu._steps)     # 撤销栈快照(deque 上限 20, 会话过半已满员)
    n0 = len(snap0)
    check(dlg.drop_btn.isEnabled() and dlg.drop_btn.text() == "标为拒绝",
          f"R5: drop_btn 可用且初始为「标为拒绝」 ({dlg.drop_btn.text()})")
    check("点击/←→ 选中" in dlg.keys_lab.text()
          and "点击或数字键" not in dlg.keys_lab.text(),
          f"R6: 提示行改为「点击/←→ 选中」新口径 ({dlg.keys_lab.text()[:26]}…)")
    _kl = dlg.keys_lab.text().splitlines()
    check(len(_kl) == 2 and "C 择优对比" in _kl[1],
          f"B13: 快捷键提示拆成两行(常用/进阶) (行数={len(_kl)})")
    tile3 = dlg._tiles[2]
    check(tile3.pid == S3 and "点击=选中" in tile3.toolTip()
          and "点击=切换" not in tile3.toolTip(),
          "R6: 块 tooltip=「点击=选中 · 双击=查看器打开 · 空格=切换拒绝」")
    QTest.mouseClick(tile3, Qt.LeftButton, Qt.NoModifier,
                     tile3.rect().center())
    app.processEvents()
    check(pick_of(lib, S3) == "" and dlg._focus == 2 and tile3.is_focus
          and tuple(mu._steps) == snap0,
          "R4: 单击只选中(pick 不变, 焦点框到该块, 不入撤销栈)")
    QTest.keyClick(dlg, Qt.Key_Space)
    app.processEvents()
    check(pick_of(lib, S3) == "reject"
          and len(mu._steps) == min(20, n0 + 1)
          and mu._steps[-1]["ids"] == [S3]
          and mu._steps[-1]["new_pick"] == "reject",
          "空格: 焦点块标「拒绝」, 撤销栈恰好 +1 步(reject)")
    check(dlg.drop_btn.text() == "撤回拒绝",
          f"R5: 焦点已 reject → 按钮文字「撤回拒绝」 ({dlg.drop_btn.text()})")
    QTest.keyClick(dlg, Qt.Key_Space)
    app.processEvents()
    check(pick_of(lib, S3) == "" and len(mu._steps) == min(20, n0 + 2)
          and mu._steps[-1]["ids"] == [S3] and mu._steps[-1]["new_pick"] == "",
          "再按空格: 恢复原值, 撤销栈恰好再 +1 步(恢复)")
    QTest.mouseClick(tile3, Qt.LeftButton, Qt.NoModifier,
                     tile3.rect().center())
    QTest.mouseDClick(tile3, Qt.LeftButton, Qt.NoModifier,
                      tile3.rect().center())
    app.processEvents()
    check(pick_of(lib, S3) == "" and VStub.last is not None
          and VStub.last[0] == S3 and set(VStub.last[1]) == S_SET,
          "R4: 双击只开查看器(pid 正确), 不写任何标记")
    tile1 = dlg._tiles[0]
    QTest.mouseClick(tile1, Qt.LeftButton, Qt.NoModifier,
                     tile1.rect().center())
    app.processEvents()
    dlg.drop_btn.click()
    app.processEvents()
    check(pick_of(lib, S1) == "reject" and len(mu._steps) == min(20, n0 + 3)
          and mu._steps[-1]["ids"] == [S1]
          and mu._steps[-1]["new_pick"] == "reject",
          "R5: 点按钮 → 焦点照片(s1)标「拒绝」, +1 步")
    dlg.drop_btn.click()
    app.processEvents()
    check(pick_of(lib, S1) == "" and dlg.drop_btn.text() == "标为拒绝"
          and len(mu._steps) == min(20, n0 + 4),
          "R5: 再点按钮 → 恢复; 文字切回「标为拒绝」; +1 步")
    for _ in range(4):
        QTest.keyClick(dlg, Qt.Key_Z, Qt.ControlModifier)
        app.processEvents()
    dropped_b = max(0, len(snap0) + 4 - 20)   # 栈满员时入栈会从最旧端挤掉
    check(list(mu._steps) == list(snap0)[dropped_b:]
          and all(pick_of(lib, p) == "" for p in (S1, S2, S3, S4)),
          "Ctrl+Z ×4: 四次标记逐步撤销干净(栈回到快照未受影响部分)")

    # ---------- [9c] R3: 两张的组也能择优对比 ----------
    print("[9c] R3: 两张组对比流程")
    dlg._refilter()
    app.processEvents()
    g_uu = group_with(dlg, U)
    select_group(dlg, g_uu)
    app.processEvents()
    check(len(dlg._visible) == 4 and len(dlg._tiles) == 2
          and dlg.cmp_btn.isEnabled(),
          "R3: 两张组 cmp_btn 可用(门槛从 ≥3 降到 ≥2)")
    QTest.keyClick(dlg, Qt.Key_C)
    app.processEvents()
    check(dlg._cmp_on and dlg._cmp_best == U and dlg._cmp_challenger() == U2,
          "两张组: C 进入对比(最优=建议保留=最早导入, 挑战者=另一张)")
    check(wait_cmp_loaded(app, dlg), "两张组: 两边原图都解码完成")
    ov_r = getattr(dlg.gv.view_r, "_overlay", None)
    QTest.keyClick(dlg, Qt.Key_Right)
    app.processEvents()
    check(dlg._cmp_best == U2
          and "没有更多挑战者" in (ov_r.text() if ov_r else ""),
          "→: 冠军换成另一张(U2); 两张都见过 → 右侧「没有更多挑战者」")
    QTest.keyClick(dlg, Qt.Key_Left)
    app.processEvents()
    check(dlg._cmp_best == U and dlg._cmp_challenger() == U2,
          "←: 回退一步, 冠军/挑战者都恢复(两张组回退可用)")
    QTest.keyClick(dlg, Qt.Key_X)
    app.processEvents()
    check(pick_of(lib, U2) == "reject" and dlg._cmp_queue == []
          and ov_r.isVisible() and "没有更多挑战者" in ov_r.text(),
          "X: 挑战者标「拒绝」后右侧显示「没有更多挑战者」占位")
    # 2026-12-19 验收修正: 队列看完后 X/→/K/空格 是静默无操作(旧行为),
    # 留在对比里等回车收尾, 不再被踢回网格。
    n_seen = dlg._cmp_seen
    errs_c = []
    old_hook_c = sys.excepthook

    def _hook_c(tp, val, tb):
        errs_c.append(f"{tp.__name__}: {val}")

    sys.excepthook = _hook_c
    try:
        QTest.keyClick(dlg, Qt.Key_X)
        app.processEvents()
        QTest.keyClick(dlg, Qt.Key_Right)
        app.processEvents()
        QTest.keyClick(dlg, Qt.Key_K)
        app.processEvents()
        QTest.keyClick(dlg, Qt.Key_Space)
        app.processEvents()
    finally:
        sys.excepthook = old_hook_c
    check(dlg._cmp_on and dlg.gv.stack.currentIndex() == 1,
          "看完后按 X/→/K/空格: 仍留在对比模式(旧行为, 不踢回网格)")
    check(pick_of(lib, U) == "" and pick_of(lib, U2) == "reject"
          and dlg._cmp_seen == n_seen and not errs_c,
          f"看完后按 X/→/K/空格: 不写任何标记、进度不变、无异常 "
          f"(异常={errs_c[:2]})")
    QTest.keyClick(dlg, Qt.Key_Return)
    app.processEvents()
    check(dlg._cmp_on is False and dlg._eff_keep(g_uu) == U
          and pick_of(lib, U) == "keep" and pick_of(lib, U2) == "reject",
          "回车收尾: 剩下的冠军 U 成建议保留并写 keep, 组已取舍")
    QTest.keyClick(dlg, Qt.Key_Z, Qt.ControlModifier)
    app.processEvents()
    QTest.keyClick(dlg, Qt.Key_Z, Qt.ControlModifier)
    app.processEvents()
    dlg._user_keep.clear()
    app.processEvents()
    check(pick_of(lib, U) == "" and pick_of(lib, U2) == "",
          "收尾后 Ctrl+Z ×2 恢复两张组全部未标记(不影响后续小节)")

    # ---------- [9d] R1/R2: 对比中换组即退出 + 残留态整串操作无异常 ----------
    print("[9d] R1/R2: 换组退出对比 / 操作只作用当前组 / 无异常")
    from PySide6.QtCore import qInstallMessageHandler, QtMsgType
    select_group(dlg, group_with(dlg, S1))
    app.processEvents()
    wait_tiles(app, dlg)
    QTest.keyClick(dlg, Qt.Key_C)
    app.processEvents()
    check(dlg._cmp_on and dlg._cmp_best == S1 and dlg._cmp_challenger() == S2,
          "s 组进入对比(4 张, 最优=s1)")
    check(not dlg.drop_btn.isEnabled(),
          "R5: 对比模式下 drop_btn 禁用")
    QTest.keyClick(dlg, Qt.Key_PageDown)
    app.processEvents()
    m_ids = set(MS)
    check(dlg._cmp_on is False and dlg.gv.stack.currentIndex() == 0
          and dlg._cmp_queue == [] and dlg._cmp_best is None
          and dlg._cmp_idx == 0 and dlg._cmp_seen == 0,
          "① PgDn 换组: 对比退出且状态清空(queue/best/idx/seen)")
    check(dlg.gv.view_l._item.pixmap().isNull()
          and dlg.gv.view_r._item.pixmap().isNull()
          and dlg.gv.cmp_prog.text() == "" and dlg.gv.info_l.text() == ""
          and dlg.gv.info_r.text() == "",
          "① 对比视图画面与标签已清空(不残留上一组照片)")
    QTest.keyClick(dlg, Qt.Key_V)
    app.processEvents()
    check(VStub.last is not None and VStub.last[0] == MS[0]
          and set(VStub.last[1]) == m_ids,
          "① 换组后 V 不再被吞: 查看器打开当前组第 1 张")
    QTest.keyClick(dlg, Qt.Key_C)
    app.processEvents()
    check(dlg._cmp_on and dlg._cmp_best == MS[0]
          and dlg._cmp_challenger() == MS[1],
          "① 换组后按 C 一次即进入对比(m 组)")
    QTest.keyClick(dlg, Qt.Key_PageUp)
    app.processEvents()
    check(dlg._cmp_on is False and dlg._cmp_best is None
          and dlg._cmp_queue == [],
          "PgUp 换组同样退出对比并清空状态")
    QTest.keyClick(dlg, Qt.Key_PageDown)      # 回到 m 组(此刻无残留)
    app.processEvents()
    snap_d = tuple(mu._steps)
    # ⑦ 整串 X/回车/D/V/C: 旧代码残留态会 KeyError(_cmp_load 的
    # g["rows"][pid])或把上一组照片误标「拒绝」。m 是 visible 最后一组,
    # 回车提交后列表重建并回绕到头部未取舍组(U 对); 后续 D/V/C 作用于
    # 新的当前组, 上一组(s, 对比发生地)必须完全不变。
    errs = []
    qt_fatal = []
    old_hook = sys.excepthook

    def _hook(tp, val, tb):
        errs.append(f"{tp.__name__}: {val}")

    def _qt_msg(mode, _ctx, msg):
        if mode in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            qt_fatal.append(str(msg))

    sys.excepthook = _hook
    prev_h = qInstallMessageHandler(_qt_msg)
    try:
        QTest.keyClick(dlg, Qt.Key_X)
        app.processEvents()
        check(all(pick_of(lib, p) == "" for p in S_SET | m_ids),
              "② 换组后按 X: 对比发生过的上一组没有写入任何 reject")
        QTest.keyClick(dlg, Qt.Key_Return)
        app.processEvents()
        check(dlg._cur_group() is not None
              and set(dlg._cur_group()["ids"]) == {U, U2}
              and m_ids not in [set(g["ids"]) for g in dlg._visible],
              "5.1: 提交最后一组(m)后列表重建, 回绕选中头部未取舍组(U 对)")
        QTest.keyClick(dlg, Qt.Key_D)
        app.processEvents()
        QTest.keyClick(dlg, Qt.Key_V)
        app.processEvents()
        QTest.keyClick(dlg, Qt.Key_C)
        app.processEvents()
    finally:
        sys.excepthook = old_hook
        qInstallMessageHandler(prev_h)
    check(not errs and not qt_fatal,
          f"⑦ 换组后 X/回车/D/V/C 整串无异常 "
          f"(异常={errs[:2]} Qt严重消息={qt_fatal[:2]})")
    check(all(pick_of(lib, p) == "keep" for p in MS)
          and pick_of(lib, U) == "" and pick_of(lib, U2) == "reject"
          and all(pick_of(lib, p) == "" for p in S_SET),
          "② 回车提交 m 后回绕当前组=U 对; D 作用于 U 对(U2 reject), "
          "上一组(s)完全不变")
    check(VStub.last is not None and VStub.last[0] == U
          and set(VStub.last[1]) == {U, U2},
          "② V/C 作用于回绕后的当前组(U 对)")
    for _ in range(2):      # 回车提交 m(1 步) + D 标 U2(1 步)
        QTest.keyClick(dlg, Qt.Key_Z, Qt.ControlModifier)
        app.processEvents()
    dropped_d = max(0, len(snap_d) + 2 - 20)
    check(list(mu._steps) == list(snap_d)[dropped_d:]
          and all(pick_of(lib, p) == "" for p in S_SET | m_ids | {U, U2}),
          "⑦ 清理: Ctrl+Z ×2 把整串操作(回车 1 步 + D 1 步)逐步撤销干净")

    # ---------- [10] 跨会话(S8): 标记+回车 → 关掉重开 ----------
    print("[10] 跨会话: 已取舍判定来自库里标记")
    select_group(dlg, group_with(dlg, S1))   # [6]/[9] 重扫后重新定位 s 组
    app.processEvents()
    QTest.keyClick(dlg, Qt.Key_D)
    app.processEvents()
    QTest.keyClick(dlg, Qt.Key_Return)     # 跳到 m 族
    app.processEvents()
    QTest.keyClick(dlg, Qt.Key_Return)     # m 族全部未标记 → 全写 keep
    app.processEvents()
    check(pick_of(lib, S1) == "keep" and pick_of(lib, S2) == "reject"
          and pick_of(lib, S3) == "reject" and pick_of(lib, S4) == "reject"
          and all(pick_of(lib, p) == "keep" for p in MS)
          and pick_of(lib, M48) == "",
          "s 组按建议落库(s1 keep, 其余 reject); m 族回车=全写 keep"
          "(m48 在标准档不在组里, 未动)")
    check(dlg._cur_group() is not None
          and set(dlg._cur_group()["ids"]) == {U, U2}
          and len(dlg._rows) == len(dlg._visible)
          and not any(set(g["ids"]) in (S_SET, set(MS))
                      for g in dlg._visible),
          "5.1: 回车提交最后一组后列表重建, 从头部定位到未取舍组(U 对)")
    dlg.close()
    app.processEvents()
    check(emitted["n"] == 1, f"关闭对话框(有改动)→ library_changed 发出 1 次 "
          f"(得 {emitted['n']})")
    dlg2 = DupDialog(lib, win)
    dlg2.show()
    check(wait_scan(app, dlg2), "新实例重扫完成")
    vis2 = [set(g["ids"]) for g in dlg2._visible]
    check({frozenset(v) for v in vis2}
          == {frozenset({U, U2}), frozenset(EX_SET)}
          and vis2[0] == {U, U2},
          f"默认(未取舍)视图只剩两组 exact (得 {vis2})")
    check("未取舍 2 组 · 已处理 2 组" in dlg2.stat_lab.text(),
          "统计: 未取舍 2 · 已处理 2")
    dlg2.seg_stage.buttons[1].click()
    app.processEvents()
    vis3 = [set(g["ids"]) for g in dlg2._visible]
    check(vis3 == [S_SET, set(MS)],
          "已取舍视图列出 s/m 两组(原顺序), 可二次取舍")
    check(dlg2._rows[0]._status.count("保留 1") == 1
          and dlg2._rows[0]._status.count("拒绝 3") == 1,
          f"已处理行状态=保留 a · 拒绝 b ({dlg2._rows[0]._status})")

    # ---------- [11] 已处理二次取舍: 取消一张仍已处理; 全清后回到未取舍 ----------
    print("[11] 已处理二次取舍 → 任意一张有标记仍已处理; 全清后回到未取舍")
    dlg2._select(0)
    app.processEvents()
    QTest.keyClick(dlg2, Qt.Key_2)     # s2 取消「拒绝」→ 恢复成 ''
    app.processEvents()
    check(pick_of(lib, S2) == "" and pick_of(lib, S1) == "keep",
          "S5: 上次会话留下的 reject, 恢复成 ''(另一张的 keep 不动)")
    g_s2 = group_with(dlg2, S1)
    check(dlg2._is_decided(g_s2) is True,
          "S1 仍有 keep → 组仍属已处理(任意一张有标记口径)")
    # 全部清空(模拟逐张取消) → 全无标记才回到未取舍
    lib.set_pick([S1, S2, S3, S4], "")
    for _p in S_SET:
        dlg2._marks[_p] = ""
    dlg2.seg_stage.buttons[0].click()   # 回到默认的未取舍视图
    app.processEvents()
    dlg2._scan()
    app.processEvents()
    wait_scan(app, dlg2)
    vis4 = [set(g["ids"]) for g in dlg2._visible]
    check(S_SET in vis4 and set(MS) not in vis4,
          "全部清空后 s 族回到未取舍(全无标记), m 族仍是已处理")

    # ---------- [12] 新相似照片并入(S7): 组头提示「新加入」 ----------
    print("[12] 新照片并入: 组头提示(有旧标记 → 组仍已处理)")
    # 先放回两张旧标记(一 keep 一 reject): 并入未标的新照片后组仍已处理
    lib.set_pick([S1], "keep")
    lib.set_pick([S3], "reject")
    dlg2._marks[S1] = "keep"
    dlg2._marks[S3] = "reject"
    from PIL import Image as _Img
    _Img.open(src / "s1.jpg").save(src / "an1.jpg", quality=70)
    import app.media as media
    bid = lib.conn.execute("SELECT id FROM batches LIMIT 1").fetchone()["id"]
    an1 = lib.add_photo(str(src / "an1.jpg"), media.file_hash(src / "an1.jpg"),
                        (src / "an1.jpg").stat().st_size,
                        (src / "an1.jpg").stat().st_mtime, 400, 300, bid)
    lib.conn.execute("INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                     (an1, "2026-07-10 09:05:00"))
    lib.add_records(an1, [{"species_code": lib.conn.execute(
        "SELECT code FROM species LIMIT 1").fetchone()["code"],
        "confidence": 0.9}])
    lib.conn.commit()
    dlg2._scan()
    app.processEvents()
    wait_scan(app, dlg2)
    g_new = group_with(dlg2, an1)
    check(g_new is not None and {S1, S2, S3, S4} <= set(g_new["ids"]),
          "新照片并入同一相似组")
    check(pick_of(lib, S1) == "keep" and pick_of(lib, S3) == "reject",
          "旧标记保持不动")
    check(dlg2._is_decided(g_new) is True,
          "并入未标记新照片后, 旧标记仍在 → 组仍属已处理")
    check(set(g_new.get("new_ids") or ()) == {an1},
          f"5.2: 重扫前后成员 PID 差集恰为新并入照片 "
          f"({sorted(g_new.get('new_ids') or ())})")
    dlg2.seg_stage.buttons[1].click()   # 已处理视图里查看该组
    app.processEvents()
    select_group(dlg2, g_new)
    app.processEvents()
    check("本组有新加入" in dlg2.gv.hint_lab.text(),
          f"组头提示「本组有新加入的照片」 ({dlg2.gv.hint_lab.text()})")

    # ---------- [12b] 初次部分标记: 无重扫基线, 不能误报「新加入」 ----------
    print("[12b] 初次部分标记: 中性文案(不误报新加入)")
    dlg_p = DupDialog(lib, win)
    # 不 show(避免抢 dlg2 的活动窗口焦点/抽屉尺寸干扰); 只验证组头提示语义
    dlg_p._auto_collapsed = True
    dlg_p._set_left_visible(True)
    check(wait_scan(app, dlg_p), "5.2: 初次部分标记实例扫描完成")
    dlg_p.seg_stage.buttons[1].click()      # 已处理视图里查看该组
    app.processEvents()
    g_part = group_with(dlg_p, an1)
    select_group(dlg_p, g_part)
    app.processEvents()
    h_part = dlg_p.gv.hint_lab.text()
    check(set(g_part.get("new_ids") or ()) == set()
          and "新加入" not in h_part and "New photos" not in h_part
          and "部分" in h_part and "已标记" in h_part,
          f"5.2: 初次就部分标记 → 不报新增, 用中性文案 ({h_part})")
    dlg_p.close()
    app.processEvents()

    # ---------- [13] 隔离区入口 + 移除记录(只删会话标拒绝的, 原文件仍在) ----------
    print("[13] 隔离区/移除记录")

    class QuarStub:
        last = None

        def __init__(self, lib_, win_, selected=None):
            QuarStub.last = list(selected or [])

        def exec(self):
            pass

    qd_mod.QuarantineDialog = QuarStub
    # R2 口径: s 族的 reject 是上次会话标的 → 不算「本次」;改用 m 族里
    # 本会话改写的 keep 照片来验证会话范围
    dlg2.seg_stage.buttons[1].click()       # 已取舍视图
    app.processEvents()
    g_m2 = next(g for g in dlg2._visible if MS[0] in g["ids"])
    dlg2._select(dlg2._visible.index(g_m2))
    app.processEvents()
    wait_tiles(app, dlg2)
    QTest.keyClick(dlg2, Qt.Key_1)
    QTest.keyClick(dlg2, Qt.Key_2)
    app.processEvents()
    drops = [MS[0], MS[1]]
    check(dlg2._session_drop_ids() == drops,
          f"本次会话标的 = 刚标「拒绝」的 2 张 ({dlg2._session_drop_ids()})")
    dlg2._quarantine()
    app.processEvents()
    check(QuarStub.last == drops,
          f"「把本次拒绝的移入隔离区」selected 恰好是本次 2 张 (got {QuarStub.last})")
    orig_q = QMessageBox.question
    QMessageBox.question = lambda *a, **k: QMessageBox.Yes
    try:
        paths = [lib.conn.execute("SELECT path FROM photos WHERE id=?",
                                  (p,)).fetchone()["path"] for p in drops]
        dlg2._remove_dropped()
        app.processEvents()
    finally:
        QMessageBox.question = orig_q
    check(all(lib.conn.execute("SELECT COUNT(*) FROM photos WHERE id=?",
                               (p,)).fetchone()[0] == 0 for p in drops),
          "移除: 2 条记录已从库中删除")
    check(all(Path(p).is_file() for p in paths),
          "原始文件仍在磁盘上(一个都没动)")
    check(dlg2._session_drop_ids() == [],
          "会话里被移除的 pid 已清出「拒绝」清单")
    check(emitted["n"] == 2,
          f"移除流程即时发出 library_changed (得 {emitted['n']})")
    check(MS[2] not in drops and pick_of(lib, MS[2]) == "keep",
          "范围只含标「拒绝」的记录(其余 keep 不受影响)")

    # ---------- [14] 再关闭: 有改动 → library_changed(S1) ----------
    print("[14] 关闭时发 library_changed")
    n0 = emitted["n"]
    dlg2.close()
    app.processEvents()
    check(emitted["n"] == n0 + 1,
          f"关闭(有改动)再次发出 (得 {emitted['n']} == {n0}+1)")

    # ---------- [15] 英文界面无中文残留 ----------
    print("[15] 英文界面")
    i18n.set_lang("en")
    dlg3 = DupDialog(lib, win)
    dlg3.show()
    check(wait_scan(app, dlg3), "EN: 扫描完成")
    import re
    ZH = re.compile(r"[\u4e00-\u9fff]")
    texts = [dlg3.windowTitle(), dlg3.summary.text(), dlg3.hint._full,
             dlg3.stat_lab.text(), dlg3.keys_lab.text(),
             dlg3.gv.hint_lab.text(), dlg3.gv.range_lab.text(),
             dlg3.gv.page_lab.text(), dlg3.gv.page_sum.text(),
             dlg3.group_lab.text(), dlg3.status_lab.text()]
    texts += [b.text() for b in dlg3.seg_scope.buttons]
    texts += [b.text() for b in dlg3.seg_stage.buttons]
    texts += [b.text() for b in dlg3._thr.buttons]
    texts += [w.text() for w in dlg3.findChildren(QLabel)]
    texts += [w.text() for w in dlg3.findChildren(QPushButton)]
    texts += [r._title for r in dlg3._rows] + [r._status for r in dlg3._rows]
    bad = [x for x in texts if x and ZH.search(str(x))]
    check(not bad, f"EN 界面无中文残留 (得 {bad[:4]})")
    dlg3.close()
    app.processEvents()
    i18n.set_lang("zh")

    # ---------- [16] R2: 隔离/移除只限本次会话标的 ----------
    print("[16] R2 会话范围")
    LIBR = PROJ / "data" / "_accept" / "_dup_cull_r2"
    if LIBR.exists():
        shutil.rmtree(LIBR)
    LIBR.mkdir()
    libr = Library(LIBR)
    libr.fill_species()
    libr.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) "
        "VALUES('copy',NULL,'CN',0)")
    bidr = libr.conn.execute("SELECT id FROM batches").fetchone()["id"]
    srd = LIBR / "_src"
    srd.mkdir()
    from PIL import Image as _I3, ImageDraw as _D3

    def scene_rx():
        im = _I3.new("RGB", (400, 300), (250, 245, 230))
        d3 = _D3.Draw(im)
        d3.ellipse([40, 40, 360, 260], outline=(180, 60, 60), width=26)
        d3.rectangle([150, 120, 250, 220], fill=(60, 120, 180))
        return im

    rxs = []
    for j, nm in enumerate(("rx.jpg", "rx2.jpg", "rx3.jpg")):
        pq = srd / nm
        scene_rx().save(pq, quality=95)
        pid = libr.add_photo(str(pq), media.file_hash(pq), pq.stat().st_size,
                             pq.stat().st_mtime, 400, 300, bidr)
        libr.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-06-15 10:0{j}:00"))
        rxs.append(pid)

    def scene_ry():
        im = _I3.new("RGB", (400, 300), (240, 250, 245))
        d3 = _D3.Draw(im)
        d3.ellipse([120, 90, 280, 210], fill=(80, 160, 130))
        d3.rectangle([30, 240, 370, 300], fill=(150, 120, 90))
        return im

    # ry 对: 另一个组的同内容对, 其中 1 张预置 reject(上次会话标的)
    # → R9 的「另有 M 张」按全部组统计, 跨组也数得到
    rys = []
    for j, nm in enumerate(("ry.jpg", "ry2.jpg")):
        pq = srd / nm
        scene_ry().save(pq, quality=95)
        pid = libr.add_photo(str(pq), media.file_hash(pq), pq.stat().st_size,
                             pq.stat().st_mtime, 400, 300, bidr)
        libr.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-05-15 10:0{j}:00"))
        rys.append(pid)
    libr.set_pick([rys[1]], "reject")     # 模拟上次会话标的(R2/R9)
    libr.conn.commit()
    dlg_r = DupDialog(libr, win)
    dlg_r.show()
    check(wait_scan(app, dlg_r), "R2: 扫描完成")
    g_rx = next(g for g in dlg_r._groups if rxs[0] in g["ids"])
    g_ry = next(g for g in dlg_r._groups if rys[0] in g["ids"])
    check(set(g_rx["ids"]) == set(rxs) and g_rx["kind"] == "exact"
          and pick_of(libr, rys[1]) == "reject"
          and g_ry is not g_rx,
          "R2: rx 三份=exact 组; ry 对在另一个组(ry2 上次已 reject)")
    dlg_r._select(dlg_r._visible.index(g_rx))
    app.processEvents()
    wait_tiles(app, dlg_r)
    QTest.keyClick(dlg_r, Qt.Key_1)
    QTest.keyClick(dlg_r, Qt.Key_2)
    app.processEvents()
    check(dlg_r._session_drop_ids() == [rxs[0], rxs[1]]
          and pick_of(libr, rxs[2]) == "",
          "R2: 本次会话标的 = rx/rx2 两张(rx3 未标; ry2 的 reject 在另一组)")

    class QuarStub2:
        last = None

        def __init__(self, lib_, win_, selected=None):
            QuarStub2.last = list(selected or [])

        def exec(self):
            pass

    captured = {"body": ""}
    orig_q2 = QMessageBox.question

    def fake_q(parent, title, body, *a, **k):
        captured["body"] = body
        return QMessageBox.No          # 只验证文案, 不真删

    QMessageBox.question = fake_q
    try:
        dlg_r._remove_dropped()        # 当前组=rx(含上次 reject 的 rx3)
    finally:
        QMessageBox.question = orig_q2
    check("本次标记 2 张" in captured["body"]
          and "这些组里另有 1 张" in captured["body"],
          "R9: 移除确认文案含「本次标记 2 张」「这些组里另有 1 张」 "
          "(跨组统计; " + captured["body"][:42] + "…)")
    qd_mod.QuarantineDialog = QuarStub2
    dlg_r._quarantine()
    app.processEvents()
    check(QuarStub2.last == [rxs[0], rxs[1]],
          f"R2: 隔离对话框 selected 恰好是本次标的 2 张 (got {QuarStub2.last})")
    dlg_r.close()
    app.processEvents()
    QThreadPool.globalInstance().waitForDone(3000)
    libr.conn.close()
    shutil.rmtree(LIBR, ignore_errors=True)

    # ---------- [17] R1 规模夹具: 450 组(相似对, 无 exact) ----------
    print("[17] R1 规模夹具: 450 组")
    from PIL import Image as _I2, ImageDraw as _D2
    LIBS = PROJ / "data" / "_accept" / "_dup_cull_scale"
    if LIBS.exists():
        shutil.rmtree(LIBS)
    LIBS.mkdir()
    t_b0 = time.perf_counter()
    libs = Library(LIBS)
    libs.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) "
        "VALUES('copy',NULL,'CN',0)")
    bids = libs.conn.execute("SELECT id FROM batches").fetchone()["id"]
    sds = LIBS / "_src"
    sds.mkdir()
    for i in range(450):
        # 结构逐把大改(圆的位置/地面高度/竖条位置都散开), dHash 跨把 >8,
        # 同一把的 a/b 只差 JPEG 质量 → 两两成对(组内距离≈0-2)
        im = _I2.new("RGB", (320, 240), ((i * 97) % 256,
                                         (i * 53) % 256,
                                         (i * 29) % 256))
        d2 = _D2.Draw(im)
        ex = 20 + (i * 61) % 200
        ey = 30 + (i * 37) % 100
        d2.ellipse([ex, ey, ex + 90, ey + 90], fill=((i * 71) % 256, 200, 120))
        d2.rectangle([0, 160 + (i * 29) % 60, 320, 240],
                     fill=((i * 43) % 256, 100, 80))
        bx = (i * 47) % 280
        d2.rectangle([bx, 0, bx + 30, 160], fill=(250, 240, 220))
        im.save(sds / ("b%d_a.jpg" % i), quality=92)
        im.save(sds / ("b%d_b.jpg" % i), quality=75)
    for i in range(450):
        for suf in ("a", "b"):
            p = sds / ("b%d_%s.jpg" % (i, suf))
            pid = libs.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                                 p.stat().st_mtime, 320, 240, bids)
            # 每对独占一个月份: similar 层只在同月内比较 → 每对保证
            # 独立成组(不受跨把距离影响), 450 对=450 组
            y = 2026 - i // 12
            m = 6 - (i % 12)
            if m <= 0:
                m += 12
                y -= 1
            libs.conn.execute(
                "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                (pid, "%04d-%02d-15 06:00:00" % (y, m)))
    libs.conn.commit()
    t_b1 = time.perf_counter()
    res_s = libs.find_duplicates()
    check(len(res_s["exact"]) == 0 and len(res_s["similar"]) >= 400
          and all(len(g) == 2 for g in res_s["similar"]),
          "规模夹具: ≥400 个两两相似对、0 个 exact (得 exact=%d similar=%d)"
          % (len(res_s["exact"]), len(res_s["similar"])))
    dlg_s = DupDialog(libs, win)
    t_o0 = time.perf_counter()
    dlg_s.show()
    check(wait_scan(app, dlg_s), "R1: 规模库扫描完成")
    app.processEvents()
    t_o1 = time.perf_counter()
    a_row, b_row = dlg_s._visible_row_range()
    vis_rows = b_row - a_row + 1
    check(dlg_s._row_jobs <= vis_rows * 3 + 6,
          "R1①: 列表小图只请求可视行 (任务 %d ≤ 可视 %d 行×3+6; 总行数 %d)"
          % (dlg_s._row_jobs, vis_rows, len(dlg_s._rows)))
    check(len(dlg_s._rows) >= 400,
          "规模夹具: 列表 ≥400 行 (得 %d)" % len(dlg_s._rows))
    check(not dlg_s.adopt_btn.isVisibleTo(dlg_s)
          and not dlg_s.adopt_all_btn.isVisibleTo(dlg_s),
          "R3: 0 个完全相同组 → 采用建议两按钮整个隐藏")
    QThreadPool.globalInstance().waitForDone(20000)
    app.processEvents()

    dlg_s._select(0)
    check(wait_tiles(app, dlg_s) and tiles_ok(dlg_s),
          "R1②: 第 1 组照片块全部有图")
    jobs_before = dlg_s._tile_jobs
    for gi in list(range(20, 450, 11))[:39]:
        dlg_s._select(gi)
        if not wait_tiles(app, dlg_s):
            break
    check(len(dlg_s._tile_cache) <= 32 and len(dlg_s._req_tile) <= 32,
          "R1③④: 逛 39 组后 大图缓存 %d / 待发 %d ≤ 32(淘汰同步清待发)"
          % (len(dlg_s._tile_cache), len(dlg_s._req_tile)))
    dlg_s._select(0)
    back_ok = wait_tiles(app, dlg_s) and tiles_ok(dlg_s)
    check(back_ok and dlg_s._tile_jobs > jobs_before,
          "R1②④: 回看第 1 组块全部有图(淘汰后重载, 块任务 %d→%d)"
          % (jobs_before, dlg_s._tile_jobs))
    dlg_s._select(300)
    check(wait_tiles(app, dlg_s) and tiles_ok(dlg_s),
          "R1②: 第 301 组照片块全部有图")
    check(len(dlg_s._row_thumbs) <= 3000 and len(dlg_s._req_row) <= 3000,
          "R1: 行小图缓存/待发 ≤3000 (%d/%d)"
          % (len(dlg_s._row_thumbs), len(dlg_s._req_row)))
    print("    [规模实测] 建库 %.1fs · 打开+扫描 %.1fs · 行小图任务 %d "
          "(峰值缓存 %d) · 块大图任务 %d (峰值缓存 %d) · 块档位 %dpx"
          % (t_b1 - t_b0, t_o1 - t_o0, dlg_s._row_jobs,
             dlg_s._row_cache_peak, dlg_s._tile_jobs,
             dlg_s._tile_cache_peak, dlg_s._tile_size))
    dlg_s.close()
    app.processEvents()
    QThreadPool.globalInstance().waitForDone(5000)
    libs.conn.close()
    shutil.rmtree(LIBS, ignore_errors=True)


if __name__ == "__main__":
    main()
