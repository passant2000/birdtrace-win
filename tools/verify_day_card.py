# -*- coding: utf-8 -*-
"""今日收获卡验证(WP-CARD, 收口与长远§9, 2026-12-13):
① 口径: 当天拍摄(taken_at日期)且非拒绝的照片里, 主鸟记录(rank=1)涉及的
   鸟种; 拒绝片不计种也不计张, 待定/低星照常计入, 无主鸟记录(未识别)
   的照片不计入 M;
② 每格代表照 = 该鸟种当天按「标记档位 DESC, AI 美学 DESC」选出;
③ 当天跨两个鸟点: 鸟点下拉有「全部」, 按点过滤数字正确;
④ 超过 24 种: 前 24 格 + 最后一格「+k 种」;
⑤ 地点行 = 省级+鸟点简称; 关显示鸟点只到省级(卡面文字取不到, 用
   build_day_card 同源的结构数据 day_card_data + day_place_line 断言,
   渲染与结构数据出自同一查询——见 sharecard.build_day_card 开头);
⑥ 两种版式在标准(2000)/高清(3000)下的卡面像素尺寸与比例;
⑦ 导出 PNG 能读回;
⑧ read_rating 与现有单张分享卡(render_card)不受影响;
⑨ 小结对话框有「生成今日收获卡」按钮且日期=这批最晚拍摄日;
⑩ 格内长名逐级缩号(day_name_font): 6/8字名整名装进格宽不截省略号,
   11+字名(库内cn即英文名的真实行)地板字号下省略而不是溢出;
⑪ 对话框「拍摄者」输入框: 默认库级署名、输入传给渲染、重开恢复。

自包含: 临时库与合成照片放 data/_day_card_test/, 结束整个删除。
真实窗口平台跑(不设 QT_QPA_PLATFORM), 合成图, 不跑模型。
用法: python tools/verify_day_card.py
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_day_card_test"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts,
                              True)
    app = QApplication(sys.argv)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    LIB_DIR.mkdir(parents=True)
    try:
        run(app)
    finally:
        settle_before_exit()
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


def settle_before_exit():
    """收尾(照 verify_culling_fix): 防退出阶段偶发崩溃。"""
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


def run(app):
    import app.media as media
    from app.db import Library

    lib = Library(LIB_DIR)
    lib.fill_species()
    codes = [r["code"] for r in lib.conn.execute(
        "SELECT code FROM species LIMIT 60")]
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('CN-BJ')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    spot1 = lib.create_spot("奥林匹克森林公园", 40.002, 116.39,
                            short_name="奥森")
    spot2 = lib.create_spot("南海子公园", 39.78, 116.48, short_name="南海子")

    added = [0]

    def add(code: str, day: str, tm: str, aest=None, spot=None) -> int:
        """合成照片一张: EXIF 日期时间, 可选美学分与鸟点; 主鸟记录=code。"""
        i = added[0]
        added[0] += 1
        p = LIB_DIR / f"p{i}.jpg"
        make_img(p, i)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"{day} {tm}"))
        lib.conn.commit()
        lib.add_records(pid, [{"species_code": code, "confidence": 0.9}])
        if aest is not None:
            lib.set_aesthetic(pid, aest)
        if spot is not None:
            lib.set_photo_spot(pid, spot)
        return pid

    # ---------- [1] 合成一天的库 ----------
    print("[1] 口径: 鸟种数/张数/拒绝片/待定低星/未识别")
    d0 = "2026-05-20"
    s1_p0 = add(codes[0], d0, "08:00:00", aest=0.90, spot=spot1)
    s1_p1 = add(codes[0], d0, "08:01:00", aest=0.80, spot=spot1)
    s1_rej = add(codes[0], d0, "08:02:00", aest=0.95, spot=spot1)  # 拒绝片
    b_p3 = add(codes[1], d0, "09:00:00", aest=0.70, spot=spot1)    # 连拍两张
    b_p4 = add(codes[1], d0, "09:00:01", aest=0.85, spot=spot1)
    s3_p5 = add(codes[2], d0, "10:00:00", aest=0.60, spot=spot2)   # 另一鸟点
    u_p6 = add(codes[3], d0, "10:30:00", spot=spot1)
    lib.conn.execute("DELETE FROM records WHERE photo_id=?", (u_p6,))
    lib.conn.commit()                       # 未识别(无主鸟记录): 不计种不计张
    s4_p7 = add(codes[4], d0, "11:00:00", aest=0.50, spot=spot1)
    lib.set_rating([s4_p7], 1)              # 低星照常计入
    lib.conn.execute("UPDATE records SET confidence=0.4 WHERE photo_id=?",
                     (s4_p7,))              # 顺带=待复核(小结按钮排法要用)
    lib.conn.commit()
    s5_rej = add(codes[5], d0, "12:00:00", aest=0.99, spot=spot1)
    lib.set_pick([s1_rej, s5_rej], "reject", "糊了")
    lib.set_pick([b_p3], "pending")         # 待定片照常计入

    from app.core.sharecard import (build_day_card, day_card_data,
                                    day_grid_cells, day_place_line)
    data = day_card_data(lib, d0)
    check(data["n_species"] == 4,
          f"全天鸟种数=4 (S1/S2/S3/S4; 拒绝的S5不计) (得{data['n_species']})")
    check(data["n_photos"] == 6,
          f"全天张数=6 (8张有主鸟记录-2拒绝; 连拍算2张) (得{data['n_photos']})")
    check(data["species"][0]["photo_id"] == s1_p0,
          "S1 代表照=美学0.90那张(美学0.95的拒绝片不中选)")
    s2 = next(s for s in data["species"] if s["eff_code"] == codes[1])
    check(s2["photo_id"] == b_p4, "S2 代表照=连拍里美学0.85那张")
    check([s["eff_code"] for s in data["species"]] ==
          [codes[0], codes[1], codes[2], codes[4]],
          "种间次序=代表照「档位,美学」名次, 美学NULL排后")
    check(u_p6 not in [s["photo_id"] for s in data["species"]],
          "无主鸟记录的照片不进鸟种格")

    # ---------- [2] 鸟点过滤与地点行 ----------
    print("[2] 鸟点过滤 / 地点行")
    d1 = day_card_data(lib, d0, spot1)
    d2 = day_card_data(lib, d0, spot2)
    check(d1["n_species"] == 3 and d1["n_photos"] == 5,
          f"奥森: 3种5张 (得{d1['n_species']}种{d1['n_photos']}张)")
    check(d2["n_species"] == 1 and d2["n_photos"] == 1,
          f"南海子: 1种1张 (得{d2['n_species']}种{d2['n_photos']}张)")
    check(d1["spot_short"] == "奥森", "选中鸟点给简称")
    # 多鸟点(全部): 不点名, 地点行只到省级
    check(data["spot_short"] is None, "「全部」且当天多鸟点 → 不点名")
    place_on = day_place_line(data["province"], data["spot_short"] or "",
                              True, data["has_spot"])
    place_off = day_place_line(data["province"], data["spot_short"] or "",
                               False, data["has_spot"])
    check(place_on and "北京" in place_on and "奥森" not in place_on,
          f"多鸟点地点行只到省级 (得{place_on!r})")
    check(place_off == place_on,
          "关显示鸟点后与「全部」一致(省级, 不含鸟点名)")
    p1_on = day_place_line(d1["province"], d1["spot_short"] or "",
                           True, d1["has_spot"])
    p1_off = day_place_line(d1["province"], d1["spot_short"] or "",
                            False, d1["has_spot"])
    check(p1_on and p1_on.endswith("·奥森") and "北京" in p1_on,
          f"选中鸟点: 地点行=省级·简称 (得{p1_on!r})")
    check(p1_off and "奥森" not in p1_off,
          f"关显示鸟点后地点行不含鸟点名 (得{p1_off!r})")
    # 当天没有鸟点信息 → 不显示地点行(放更早的一天, 不打乱「最新在前」)
    add(codes[6], "2026-05-19", "09:00:00")            # 不挂鸟点
    dn = day_card_data(lib, "2026-05-19")
    check(not dn["has_spot"]
          and day_place_line(dn["province"], dn["spot_short"] or "",
                             True, dn["has_spot"]) is None,
          "当天无鸟点信息 → 地点行=None(不显示)")

    # ---------- [3] 超过 24 种 → 前 24 格 + 「+k 种」 ----------
    print("[3] 超过24种")
    db_day = "2026-05-21"
    db_ids = [add(codes[7 + i], db_day, "10:00:00",
                  aest=0.5 + i / 100, spot=spot1) for i in range(30)]
    db_data = day_card_data(lib, db_day)
    check(db_data["n_species"] == 30, f"第二天30种 (得{db_data['n_species']})")
    cells, k = day_grid_cells(db_data["species"])
    check(len(cells) == 24 and k == 6,
          f"前24格 + 「+6 种」 (得{len(cells)}格,k={k})")

    # ---------- [3b] 长名缩号: 15种(5列)日, 真实名录长名 ----------
    print("[3b] 长名逐级缩号(5列, 真实名录)")
    def _cn_code(n=None, min_len=None):
        """从真实名录取显示名长度符合的鸟种(库内cn缺中文名的行即英文名)。"""
        if min_len:
            r = lib.conn.execute(
                "SELECT code, cn FROM species WHERE cn IS NOT NULL "
                "AND LENGTH(cn)>=? ORDER BY LENGTH(cn) DESC, code LIMIT 1",
                (min_len,)).fetchone()
        else:
            r = lib.conn.execute(
                "SELECT code, cn FROM species WHERE cn IS NOT NULL "
                "AND LENGTH(cn)=? ORDER BY code LIMIT 1", (n,)).fetchone()
        return (r["code"], r["cn"]) if r else (None, None)

    c6, n6 = _cn_code(n=6)
    c8, n8 = _cn_code(n=8)
    c11, n11 = _cn_code(min_len=11)
    check(bool(c6 and c8 and c11),
          f"名录里有6/8/11+字显示名: {n6}/{n8}/{n11}")
    dx = "2026-05-18"
    fill = [c for c in codes[37:] if c not in (c6, c8, c11)][:12]
    for j, c in enumerate([c6, c8, c11] + fill):
        add(c, dx, "09:00:00", aest=0.5, spot=spot1)
    dxd = day_card_data(lib, dx)
    check(dxd["n_species"] == 15,
          f"长名日15种→5列网格 (得{dxd['n_species']})")
    CW5 = (1600 - 2 * 112 - 24 * 4) / 5          # 5列格宽(设计px)=256
    BASE5 = int(min(48, max(30, CW5 * 0.17)))    # 基准字号(与渲染同式)=43
    FLOOR5 = max(26, int(BASE5 * 0.6))
    from PySide6.QtGui import QFontMetrics
    from app.core.sharecard import _font, day_name_font
    check(CW5 == 256 and BASE5 == 43 and FLOOR5 == 26,
          f"5列格宽/基准字号/地板={CW5:.0f}/{BASE5}/{FLOOR5} (公式与渲染一致)")
    for cn, want_elide, tag in ((n6, False, "6字名"),
                                (n8, False, "8字名"),
                                (n11, True, "11+字名")):
        fs, el = day_name_font(cn, CW5, BASE5)
        adv = QFontMetrics(_font(fs, 700)).horizontalAdvance(cn)
        check(FLOOR5 <= fs <= BASE5 and el is want_elide,
              f"{tag} {cn}: 选字号{fs}(地板{FLOOR5}) 省略={el}(期望{want_elide})")
        if not want_elide:
            check(adv <= CW5,
                  f"{tag} 整名装进格宽: advance={adv} ≤ {CW5:.0f}")
    img_dx = build_day_card(lib, dx, spot1, layout="3:5", theme="light",
                            show_spot=True, photographer="", out_size=2000)
    check(not img_dx.isNull() and img_dx.width() == 2000,
          "15种长名日整卡渲染成功")

    # ---------- [4] 两种版式的尺寸比例 + 渲染 + PNG 读回 ----------
    print("[4] 尺寸/渲染/PNG")
    from app.core.sharecard import build_day_card, render_card, XHS_LAYOUTS
    # 实际尺寸=round(DESIGN_W*k)×round(版式总高*k), k=out_size/1600
    expect = {("3:5", 2000): (2000, 3334), ("3:5", 3000): (3000, 5001),
              ("3:4", 2000): (2000, 2666), ("3:4", 3000): (3000, 3999)}
    for (lay, size), wh in expect.items():
        img = build_day_card(lib, d0, None, layout=lay, theme="light",
                             show_spot=True, photographer="zhaopaul",
                             out_size=size)
        got = (img.width(), img.height())
        check(got == wh, f"{lay}@{size} 卡面尺寸={wh} (得{got})")
        ratio = 5 / 3 if lay == "3:5" else 4 / 3
        check(abs(got[1] / got[0] - ratio) < 0.01,
              f"{lay} 整卡比例≈{ratio:.3f}")
        check(not img.isNull(), f"{lay}@{size} 渲染非空")
    img = build_day_card(lib, db_day, spot1, layout="3:5", theme="dark",
                         show_spot=True, photographer="", out_size=2000)
    check(not img.isNull() and img.width() == 2000,
          "30种(带+k格)深色主题渲染成功")
    empty = build_day_card(lib, "2026-05-23", None, layout="3:5",
                           theme="light", show_spot=True, photographer="",
                           out_size=2000)
    check(not empty.isNull() and empty.width() == 2000,
          "空当天(无照片)渲染不崩")
    out = LIB_DIR / "day_card.png"
    img.save(str(out), "PNG")
    from PySide6.QtGui import QPixmap
    back = QPixmap(str(out))
    check(not back.isNull() and (back.width(), back.height())
          == (img.width(), img.height()), "导出的 PNG 能读回且尺寸一致")

    # ---------- [5] read_rating 与现有分享卡不受影响 ----------
    print("[5] read_rating / 现有分享卡")
    from app.exif import read_rating
    plain = LIB_DIR / "plain.jpg"
    make_img(plain, 999)
    check(read_rating(str(plain)) == 0, "read_rating: 无星级合成图→0")
    try:
        from app.core.xmp_write import write_rating
        check(write_rating(str(plain), 4) and
              read_rating(str(plain)) == 4,
              "read_rating: XMP 4星写入后读回4")
    except ImportError:
        print("    (xmp_write.write_rating 尚未提供, 跳过写入读回)")
    pm = render_card(str(plain), {"cn": "x", "date": d0}, "light",
                     width=2000, layout="3:5")
    check((pm.width(), pm.height()) == (2000, 3334)
          and pm.height() == round(XHS_LAYOUTS["3:5"][0] * 1.25),
          "现有单张分享卡 render_card 尺寸不变")

    # ---------- [6] 收获卡对话框 ----------
    print("[6] 对话框(日期/鸟点下拉)")
    from PySide6.QtWidgets import QWidget
    from app.ui.day_card_dialog import DayCardDialog, day_dates

    class _Win(QWidget):
        worker = None
        pages = {}

    win = _Win()
    check(day_dates(lib)[:2] == [db_day, d0],
          "day_dates 最新在前且只含有主鸟记录非拒绝的天")
    dlg = DayCardDialog(lib, win, date=d0)
    check(dlg.date_combo.currentData() == d0, "参数日期成为默认选中")
    check(dlg.spot_combo.count() == 3 and dlg.spot_combo.currentData() is None,
          "当天两鸟点 → 下拉=[全部,奥森,南海子], 默认全部")
    check(not dlg._img.isNull() and dlg._img.width() == 2000,
          "对话框预览渲染成功(默认竖3:5)")
    dlg2 = DayCardDialog(lib, win)
    check(dlg2.date_combo.currentData() == db_day, "不给日期默认库里最新一天")
    check(dlg2.spot_combo.count() == 1, "单鸟点天无「全部」项")
    dlg.close()
    dlg.deleteLater()
    dlg2.close()
    dlg2.deleteLater()
    app.processEvents()

    # ---------- [7] 导入小结的新按钮 ----------
    print("[7] 导入小结按钮与日期")
    from PySide6.QtWidgets import QPushButton
    from app.ui.import_summary import ImportSummaryDialog
    # 注意: 用 db_day 自己的照片 id——后面 [3b] 又加了一天, added[0]
    # 已经不是 db_day 那批的最后一张(旧写法在这里取错日期)
    sd = ImportSummaryDialog(lib, bid, new_ids=[s3_p5, db_ids[0]])
    names = [b.text() for b in sd.findChildren(QPushButton)]
    check(any("生成今日收获卡" in b for b in names),
          f"小结按钮在: {names}")
    check(sd.day_card_date == db_day,
          f"日期=这批最晚拍摄日 {db_day} (得{sd.day_card_date})")
    sd.resize(430, 420)
    sd.show()
    app.processEvents()
    check(hasattr(sd, "b_review") and sd.b_review is not None
          and sd.b_daycard.x() < sd.b_review.x(),
          "按钮排在「去待复核」「完成」之前")
    sd.close()
    sd.deleteLater()
    sd2 = ImportSummaryDialog(lib, bid)      # 不带 new_ids → 按批次兜底
    check(sd2.day_card_date == db_day,
          f"不带new_ids退回整批最晚日 (得{sd2.day_card_date})")
    sd2.close()
    sd2.deleteLater()
    app.processEvents()

    # ---------- [8] 拍摄者输入框 ----------
    print("[8] 拍摄者输入框")
    from PySide6.QtWidgets import QLineEdit
    import app.ui.day_card_dialog as dcd
    # 先清掉前面章节 close 时写入的记忆, 再给库级默认署名
    lib.conn.execute("DELETE FROM settings WHERE key='dlg:day_card'")
    lib.set_setting("copyright_defaults", '{"creator": "库默认签名"}')
    lib.conn.commit()
    dlg3 = DayCardDialog(lib, win)
    # 必须先显示: QDialog 只在可见时 close() 才走 reject→done(),
    # done() 才写 prefs(真实使用里对话框总是可见的)
    dlg3.show()
    app.processEvents()
    ne = getattr(dlg3, "name_edit", None)
    check(isinstance(ne, QLineEdit) and ne.text() == "库默认签名",
          f"拍摄者输入框存在且默认=库级默认署名 (得{ne.text() if ne else None!r})")
    calls = {}
    real_build = dcd.build_day_card

    def _spy(lib_, date, spot_id, **kw):
        calls.clear()
        calls.update(kw)
        calls["date"] = date
        return real_build(lib_, date, spot_id, **kw)

    dcd.build_day_card = _spy
    try:
        ne.setText("手填签名")
        app.processEvents()
    finally:
        dcd.build_day_card = real_build
    check(calls.get("photographer") == "手填签名",
          f"输入的拍摄者传给渲染 (得{calls.get('photographer')!r})")
    dlg3.close()
    dlg3.deleteLater()
    app.processEvents()
    dlg4 = DayCardDialog(lib, win)
    check(dlg4.name_edit.text() == "手填签名",
          "重开对话框恢复上次输入的拍摄者")
    dlg4.close()
    dlg4.deleteLater()
    # 清记忆与默认署名, 不影响脚本重跑
    lib.conn.execute("DELETE FROM settings WHERE key='dlg:day_card'")
    lib.set_setting("copyright_defaults", "{}")
    lib.conn.commit()
    app.processEvents()

    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.conn.close()


if __name__ == "__main__":
    main()
