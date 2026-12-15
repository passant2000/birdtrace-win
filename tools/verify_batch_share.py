# -*- coding: utf-8 -*-
"""0.8-⑥ 批量分享卡验证: best_share_cards 选取口径 + BatchShareDialog 导出。

口径(用户定):
  "最美" = 美学分×置信度最高, 每鸟种一张;
  只取 已确认(confirmed_code非空, 含手工) 或 原始置信≥0.5 的rank=1记录;
  待复核(0.2~0.5未确认)与未评分照片不印进卡。
  [7] 连拍去重(2026-12-14用户: 连拍都给了五星会重复): 同一连拍组/
      同构图(dHash汉距<BURST_SAME_MAX)的姊妹帧每鸟种只出1张, 名额没满
      按原顺序回补; [8] 三个选取器共用的 Library.pick_diverse 纯函数口径。

用法: .venv/Scripts/python.exe tools/verify_batch_share.py (离线, 合成图)
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def make_img(path: Path):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (90, 120, 160))
    d = ImageDraw.Draw(im)
    d.ellipse([80, 60, 240, 200], fill=(230, 200, 120))
    im.save(path, "JPEG")


def add_photo(lib, d: Path, name: str, code: str, conf: float,
              aest: float | None, confirmed: bool = False) -> int:
    p = d / f"{name}.jpg"
    make_img(p)
    import app.media as media
    pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 320, 240, 0)
    lib.add_records(pid, [{"species_code": code, "confidence": conf}])
    if aest is not None:
        lib.set_aesthetic(pid, aest)
    if confirmed:
        rid = lib.conn.execute(
            "SELECT id FROM records WHERE photo_id=?", (pid,)).fetchone()["id"]
        lib.set_confirmed(rid, code)
    return pid


def _settle_before_exit():
    """退出前收尾(2026-12-12): 本脚本 ALL PASS 之后进程退出码偶发为
    127 / 139(段错误) / 3, 故障处理器显示 "Fatal Python error: Aborted" +
    "QThreadStorage: entry 0 destroyed before end of thread"——脚本结束时
    仍有顶层窗口对象未销毁, 解释器拆除阶段残留窗口的析构与 Qt 线程本地
    存储清理竞态。实测有效(10/10 退出码 0): 等全局线程池排空 → gc →
    事件循环空转约 400ms → 对顶层窗口逐个 close()+deleteLater() →
    processEvents → 再 gc, 然后正常结束(不要用 os._exit)。"""
    import gc
    import time
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication
    QThreadPool.globalInstance().waitForDone(5000)
    gc.collect()
    app = QApplication.instance()
    if app is not None:
        t0 = time.time()
        while time.time() - t0 < 0.4:
            app.processEvents()
            time.sleep(0.02)
        for w in list(app.topLevelWidgets()):
            w.close()
            w.deleteLater()
        app.processEvents()
        gc.collect()


def main():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtCore import QDate
    from PySide6.QtWidgets import QApplication, QMessageBox
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    QMessageBox.information = staticmethod(lambda *a, **k: None)  # 不弹框

    LIB_DIR = PROJ / "data/batch_share_check"
    OUT_DIR = PROJ / "data/batch_share_out"
    for d in (LIB_DIR, OUT_DIR):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)

    from app.db import Library
    lib = Library(LIB_DIR)
    lib.fill_species()
    codes = [r["code"] for r in lib.conn.execute(
        "SELECT code FROM species LIMIT 5").fetchall()]
    a, b, c, e, d5 = codes

    print("\n[1] best_share_cards 选取口径")
    # A: 已确认低分(conf0.35<0.5, 靠确认资格入选) vs 未确认高分(0.9资格)
    #    → 都有资格, 取组合分最高的未确认那张
    pa1 = add_photo(lib, LIB_DIR, "A_unconf", a, 0.9, 0.95)
    pa2 = add_photo(lib, LIB_DIR, "A_conf", a, 0.35, 0.80, confirmed=True)
    # B: 未确认但置信0.6(≥0.5) → 入选
    pb = add_photo(lib, LIB_DIR, "B_raw", b, 0.6, 0.70)
    # C: 待复核(0.3未确认) → 不出卡
    pc = add_photo(lib, LIB_DIR, "C_review", c, 0.3, 0.99)
    # D: 置信0.4<0.5但已确认 → 入选(确认资格单独成证)
    pd = add_photo(lib, LIB_DIR, "D_conf", d5, 0.4, 0.85, confirmed=True)
    # E: 无美学分 → 不出卡
    pe = add_photo(lib, LIB_DIR, "E_noaest", e, 0.9, None)

    got = lib.best_share_cards("2000-01-01", "2099-12-31")
    picked = {g["eff_code"]: g["photo_id"] for g in got}
    check(set(picked) == {a, b, d5},
          f"A/B/D入选, C待复核与E无评分被排除 (实际{sorted(picked)})")
    check(picked.get(a) == pa1, "A取组合分最高的那张(资格与选取分离)")
    check(by_code := {g["eff_code"]: g for g in got}, "非空")
    check(by_code[a]["en_name"] is not None and by_code[a]["cn"],
          "行带中英文名")
    check(by_code[a]["path"] and by_code[b]["taken_at"],
          "行带path/taken_at(渲染需要)")

    print("\n[2] BatchShareDialog 构造+计数+导出全流程")
    from app.ui.batch_share_dialog import BatchShareDialog, _safe_name
    from app.i18n import sname
    dlg = BatchShareDialog(lib, None)
    dlg.show()
    app.processEvents()
    dlg.from_date.setDate(dlg.from_date.date().addDays(-7))
    app.processEvents()
    check(str(len(got)) in dlg.count_hint.text(),
          f"计数提示含 {len(got)} («{dlg.count_hint.text()}»)")
    # 鸟种过滤
    dlg.species_combo.setProperty("code", a)
    info_a = lib.species_info(a)
    dlg.species_combo.setText(sname(info_a["cn"], info_a["en"]))
    dlg._update_count()
    check(dlg.count_hint.text().startswith("共 1 "),
          f"按鸟种过滤后计数=1 («{dlg.count_hint.text()}»)")
    dlg.species_combo.setProperty("code", None)
    dlg.species_combo.setText("")
    dlg._update_count()

    # 快捷范围+年份下拉(2026-11-04: 年份转轮难调)
    # 注: SegmentedControl.setCurrent不发changed(真实点击才发), 测试直调处理器
    dlg._apply_quick(3)             # 今年
    d1, d2 = dlg.from_date.date(), dlg.to_date.date()
    check(d1 == d1.addDays(-d1.day() + 1) and d2 == QDate.currentDate(),
          f"快捷'今年'→1月1日~今天 ({d1.toString('yyyy-MM-dd')}~"
          f"{d2.toString('yyyy-MM-dd')})")
    # 日期弹层(2026-11-05用户: 年份/月份都应一点直达; 原日期旁的
    # "年份…"下拉重复且看着没功能→已删)
    check(not hasattr(dlg, "to_year") and not hasattr(dlg, "from_year"),
          "多余年份下拉已移除")
    from app.theme.widgets import ThemedDateEdit, _DatePopup
    from PySide6.QtWidgets import QDateEdit
    check(isinstance(dlg.to_date, ThemedDateEdit)
          and not isinstance(dlg.to_date, QDateEdit)
          and not dlg.to_date.calendarPopup(),
          "日期控件=自绘ThemedDateEdit(非QDateEdit, 无原生弹层)")
    # 回归(2026-11-06用户实测日期框全空白): QSS里一旦出现QDateEdit选择器,
    # Qt会把内部输入框宽度压成1px→日期不可见。改成自绘按钮后断言文字非空。
    app.processEvents()
    check(dlg.from_date.text() == dlg.from_date.date().toString("yyyy-MM-dd")
          and dlg.to_date.text() == dlg.to_date.date().toString("yyyy-MM-dd")
          and dlg.from_date.text() and dlg.from_date.width() > 50,
          f"日期文字可见({dlg.from_date.text()}/{dlg.to_date.text()}, "
          f"宽{dlg.from_date.width()})")
    pop = _DatePopup(dlg.to_date.date(), dlg.to_date)
    check(pop.year_combo.count() > 50
          and pop.year_combo.findData(2019) >= 0,
          f"年份下拉覆盖多年({pop.year_combo.count()}项, 含2019)")
    check(pop.month_combo.count() == 12, "月份下拉12项")
    check(not pop.cal.isNavigationBarVisible(),
          "日网格不带原生导航栏(年份月份由下拉控制)")
    pop.year_combo.setCurrentIndex(pop.year_combo.findData(2019))
    pop.month_combo.setCurrentIndex(d2.month() - 1)
    check(pop.cal.yearShown() == 2019
          and pop.cal.monthShown() == d2.month(),
          f"年份+月份下拉联动日历页 ({pop.cal.yearShown()}-{pop.cal.monthShown()})")
    pop.date_selected.connect(dlg.to_date._on_picked)
    pop._pick(QDate(2019, d2.month(), d2.day()))
    check(dlg.to_date.date().year() == 2019
          and dlg.to_date.date().month() == d2.month()
          and dlg.to_date.date().day() == d2.day(),
          f"选日→只换日期回填 ({dlg.to_date.date().toString('yyyy-MM-dd')})")
    dlg._apply_quick(0)             # 今天
    check(dlg.from_date.date() == dlg.to_date.date() == QDate.currentDate(),
        "快捷'今天'→从=到=今天")
    dlg.dir_edit.setText(str(OUT_DIR))
    dlg.name_edit.setText("测试者")
    dlg._export()
    files = sorted(OUT_DIR.glob("*.png"))
    check(len(files) == 3, f"导出3张PNG (实际{[f.name for f in files]})")
    names = [f.stem for f in files]
    expect = {_safe_name(sname(g["cn"], g["en_name"])) for g in got}
    check({n.split("_", 1)[1] for n in names} == expect,
          f"文件名=日期_鸟种名 ({names})")
    check(all(n[:10].count("-") == 2 for n in names),
          f"文件名带日期前缀 ({names[:1]}…)")
    from PySide6.QtGui import QImage
    for f in files:
        im = QImage(str(f))
        check(not im.isNull() and im.width() == 2000, f"{f.name} 2000宽PNG")
    check(dlg.open_btn.isVisibleTo(dlg), "导出后显示打开文件夹按钮")

    print("\n[3] 文件名安全化")
    check(_safe_name("蓝/喉:蜂虎?") == "蓝_喉_蜂虎", "非法字符清洗")
    check(_safe_name("  ") == "card", "空白回退card")

    print("\n[4] 原图离线跳过并在完成框说明")
    (LIB_DIR / "B_raw.jpg").unlink()   # 模拟移动硬盘拔出
    sub = OUT_DIR / "sub"
    sub.mkdir()
    dlg2 = BatchShareDialog(lib, None)
    dlg2.from_date.setDate(dlg2.from_date.date().addDays(-7))
    dlg2.dir_edit.setText(str(sub))
    dlg2._export()
    got2 = sorted(sub.glob("*.png"))
    info_b = lib.species_info(b)
    b_name = _safe_name(sname(info_b["cn"], info_b["en"]))
    check(len(got2) == 2 and all(b_name not in f.stem for f in got2),
          f"离线B跳过, 导出其余2张 ({[f.name for f in got2]})")

    print("\n[5] 清单模式同种同日多张: 递增后缀绝不覆盖")
    # 0.8.4用户实测: 多选5张批量出卡只剩2个文件——旧兜底只拼一次
    # eff_code, 第3张起同名静默覆盖。回归: 5张同种(日期前缀相同)→5个文件
    pids = [add_photo(lib, LIB_DIR, f"F_burst{i}", a, 0.8, 0.9)
            for i in range(5)]
    out3 = OUT_DIR / "list"
    out3.mkdir()
    dlg3 = BatchShareDialog(lib, None, photo_ids=pids)
    check("5" in dlg3.windowTitle(),
          f"清单模式标题带张数 («{dlg3.windowTitle()}»)")
    check("5" in dlg3.count_hint.text(),
          f"计数提示=逐张出卡 («{dlg3.count_hint.text()}»)")
    dlg3.dir_edit.setText(str(out3))
    dlg3._export()
    got3 = sorted(out3.glob("*.png"))
    stems = [f.stem for f in got3]
    check(len(got3) == 5,
          f"5张各成文件, 零覆盖 (实际{len(got3)}: {stems})")
    check(all(any(s.endswith(f"_{n}") for s in stems) for n in (2, 3, 4, 5))
          and sum(1 for s in stems
                  if not any(s.endswith(f"_{n}") for n in (2, 3, 4, 5))) == 1,
          f"后缀_2~_5齐全且仅一张无后缀 ({stems})")

    print("\n[6] 挑片指引(2026-12用户: 自动最美≠想要, 指引自选片逐张出卡)")
    from app import i18n as _i18n
    zh_hint = ("想自己挑片？在时间线点「选择」进入多选，勾选照片后点工具条上的"
               "「分享卡…」，会按所选照片逐张出卡。")
    en_hint = ("Want to pick the photos yourself? In the timeline, click "
               "Select, tick the photos, then click “Share cards…” in the "
               "toolbar — one card per selected photo.")
    d_zh = BatchShareDialog(lib, None)
    d_zh.show()
    app.processEvents()
    check(d_zh.pick_hint.isVisibleTo(d_zh)
          and d_zh.pick_hint.text() == zh_hint,
          f"[zh] 日期范围模式指引可见且文字正确 («{d_zh.pick_hint.text()}»)")
    d_sel = BatchShareDialog(lib, None, photo_ids=pids)
    d_sel.show()
    app.processEvents()
    check(not d_sel.pick_hint.isVisibleTo(d_sel),
          "清单模式(多选→分享卡…)指引隐藏(用户已在自选片)")
    _i18n.set_lang("en")
    try:
        d_en = BatchShareDialog(lib, None)
        d_en.show()
        app.processEvents()
        check(d_en.pick_hint.isVisibleTo(d_en)
              and d_en.pick_hint.text() == en_hint,
              f"[en] 切英文后指引可见且文字正确 («{d_en.pick_hint.text()}»)")
        check(re.search(r"[\u4e00-\u9fff]", d_en.pick_hint.text()) is None,
              "英文指引无中文残留")
        adv = d_en.pick_hint.fontMetrics().horizontalAdvance(en_hint)
        check(d_en.pick_hint.wordWrap() and adv > d_en.pick_hint.width(),
              f"英文长句单行放不下→自动换行收纳 (advance={adv}px "
              f"> label宽{d_en.pick_hint.width()}px)")
        # 对话框 minWidth=560(现有布局), 提示只许换行不许撑宽:
        check(d_en.width() <= 640,
              f"英文模式对话框宽度未因提示撑宽 (实际{d_en.width()}, ≤640)")
    finally:
        _i18n.set_lang("zh")
        d_zh.close()
        d_sel.close()
        try:
            d_en.close()
        except UnboundLocalError:
            pass

    print("\n[7] 连拍组去重(2026-12-14用户: 连拍都给了五星会重复)")
    # 种e: 同一连拍组3张5★(phash汉距<10) + 组外2张5★(异组, 汉距≥12)。
    # 美学递减控制排序: q1(0.80)>q2(0.75)>q3(0.70)>s1(0.65)>s2(0.60)
    def _mark(pid: int, phash: str, gid: str):
        lib.set_rating([pid], 5)
        lib.conn.execute(
            "UPDATE photos SET phash=?, group_id=? WHERE id=?",
            (phash, gid, pid))
    q1 = add_photo(lib, LIB_DIR, "E_burst1", e, 0.9, 0.80)
    q2 = add_photo(lib, LIB_DIR, "E_burst2", e, 0.9, 0.75)
    q3 = add_photo(lib, LIB_DIR, "E_burst3", e, 0.9, 0.70)
    s1 = add_photo(lib, LIB_DIR, "E_sep1", e, 0.9, 0.65)
    s2 = add_photo(lib, LIB_DIR, "E_sep2", e, 0.9, 0.60)
    _mark(q1, "0000000000000000", "gE7")
    _mark(q2, "000000000000000f", "gE7")     # 与q1汉距4 <10: 同构图
    _mark(q3, "0000000000000033", "gE7")     # 与q1/q2汉距4
    _mark(s1, "ffffffffffff0000", "gS1")     # 与组内汉距≥48 ≥12: 异构图
    _mark(s2, "ffffffff00000000", "gS2")     # 与q1汉距32, 与s1汉距16
    lib.conn.commit()
    from app.core.phash import hamming as _ham
    check(_ham("000000000000000f", "0000000000000000") == 4
          and _ham("ffffffffffff0000", "0000000000000000") == 48
          and _ham("ffffffff00000000", "0000000000000000") == 32,
          "夹具汉距: 组内<10 同构图, 组外≥12 异构图")
    R = ("2000-01-01", "2099-12-31")
    got3 = lib.best_share_cards(*R, code=e, per_species=3)
    ids3e = [g["photo_id"] for g in got3]
    check(ids3e == [q1, s1, s2],
          f"per=3: 连拍组只出排序最前1张+组外两张 ({ids3e})")
    check(sum(1 for p in ids3e if p in (q1, q2, q3)) == 1,
          "同一连拍组最多1张")
    got1e = lib.best_share_cards(*R, code=e, per_species=1)
    check([g["photo_id"] for g in got1e] == [q1],
          "per=1 = 排序最前那张(旧行为不变)")
    got5 = lib.best_share_cards(*R, code=e, per_species=5)
    ids5 = [g["photo_id"] for g in got5]
    check(ids5 == [q1, s1, s2, q2, q3],
          f"per=5: 3张不同先出, 被跳过的姊妹帧按原顺序回补垫尾 ({ids5})")
    check(len(ids5) == 5, "名额没满时回补: 宁可重复也不少出")

    print("\n[8] Library.pick_diverse 纯函数口径(三个选取器共用)")
    def _row(pid: int, code: str) -> dict:
        return {"photo_id": pid, "eff_code": code}
    # dedup=False → 旧行为: 每鸟种取前N
    rows_u = [_row(q1, e), _row(q2, e), _row(s1, e), _row(pa1, a)]
    got_u = lib.pick_diverse(rows_u, 2, dedup=False)
    check([r["photo_id"] for r in got_u] == [q1, q2, pa1],
          "dedup=False: 每鸟种取排序最前2张(旧行为)")
    # dedup=True 但无组无哈希 → 无从判重, 退化为取前N
    rows_p = [_row(pa2, a), _row(pa1, a), _row(pb, b)]
    gp = lib.pick_diverse(rows_p, 2)
    check([r["photo_id"] for r in gp] == [pa2, pa1, pb],
          f"无组无哈希: 无从判重 → 取前N ({[r['photo_id'] for r in gp]})")
    # 有组 → 一组一张; fallback=False 不回补
    rows_g = [_row(q1, e), _row(q2, e), _row(q3, e), _row(s1, e)]
    gg0 = lib.pick_diverse(rows_g, 3, fallback=False)
    check([r["photo_id"] for r in gg0] == [q1, s1],
          "同组只留排序最前1张(fallback=False 不回补)")
    gg1 = lib.pick_diverse(rows_g, 3)
    check([r["photo_id"] for r in gg1] == [q1, s1, q2],
          "fallback=True: 名额没满按原顺序回补, 垫在该鸟种末尾")
    # 纯哈希判重(无组): 汉距<10 跳过
    lib.conn.execute(
        "UPDATE photos SET phash='0000000000000000' WHERE id IN (?,?)",
        (pa1, pa2))
    lib.conn.commit()
    gh0 = lib.pick_diverse([_row(pa2, a), _row(pa1, a)], 2, fallback=False)
    check([r["photo_id"] for r in gh0] == [pa2],
          "无组但汉距0(<10): 同构图第2张跳过")
    gh1 = lib.pick_diverse([_row(pa2, a), _row(pa1, a)], 2)
    check([r["photo_id"] for r in gh1] == [pa2, pa1],
          "哈希跳过+fallback: 回补垫尾, 不少出")
    # 库中 phash=NULL 的同内容照片: 懒算 phash_of 后照样判重(2026-12-14
    # 复审: 预取缓存误存 NULL 会把懒算兜底短路——回归: F_burst0/1 是
    # 同内容拷贝(make_img同图→同file_hash), 库中 phash 均为 NULL)
    f0, f1 = pids[0], pids[1]
    fh01 = lib.conn.execute(
        "SELECT COUNT(DISTINCT file_hash) n, "
        "SUM(phash IS NOT NULL) ph FROM photos WHERE id IN (?,?)",
        (f0, f1)).fetchone()
    check(fh01["n"] == 1 and fh01["ph"] == 0,
          f"前置: F_burst0/1 同内容(file_hash唯一)且库中phash均为NULL "
          f"(n={fh01['n']}, ph={fh01['ph']})")
    lib.set_aesthetic(f0, 0.91)     # 排序确定性(此后无别的选美断言)
    lib.set_aesthetic(f1, 0.90)
    gl0 = lib.pick_diverse([_row(f0, a), _row(f1, a)], 2, fallback=False)
    check([r["photo_id"] for r in gl0] == [f0],
          f"phash=NULL: 懒算 phash_of 后同内容(汉距0)第2张跳过 "
          f"({[r['photo_id'] for r in gl0]})")
    ph01 = {r["id"]: r["phash"] for r in lib.conn.execute(
        "SELECT id, phash FROM photos WHERE id IN (?,?)", (f0, f1))}
    check(bool(ph01[f0]) and ph01[f0] == ph01[f1],
          "懒算结果经 phash_of 落库缓存, 两张同值")
    gl1 = lib.pick_diverse([_row(f0, a), _row(f1, a)], 2)
    check([r["photo_id"] for r in gl1] == [f0, f1],
          "懒算判重+fallback=True: 回补垫尾, 不少出")

    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")
    _settle_before_exit()   # 2026-12-12: 收尾顶层窗口, 防退出阶段偶发崩溃


if __name__ == "__main__":
    main()
