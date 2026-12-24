# -*- coding: utf-8 -*-
"""标记变现·数据层验证(收口与长远 2026-12-13 WP-M M1/M2/M3):

[1] 同鸟种两张, AI美学高的被打1★ → 封面(鸟种库/鸟点/作品集)、十八图、
    批量分享卡、年鉴代表照(year_species/year_timeline)、网站best
    都选未评星那张;
[2] 档位链: 5★>4★>3★>未评星且保留>未评星>2★>1★(美学分反向摆,
    证明档位是第一关键字);
[3] 拒绝片不被任何一处选为代表/封面/十八图/网站best/hero/生涯美学
    冠军/连拍封面(库里有非拒绝备选时); 鸟种墙/未识别墙仍显示拒绝片
    (排最后), 鸟种详情页 选片=拒绝 仍能列出;
[4] 隔离即拒绝: 隔离后 pick='reject'(原标记/备注存 prev_pick/
    prev_note), 恢复还原——覆盖「原来未标」「待定+备注」「原来已拒绝」;
[5] collection_sync_from_pick 的增删与返回值;
[6] site_data()['featured'] 的成员/排序/上限24/元素同构;
[7] UI: 作品集页智能视图三卡+「由保留更新」按钮+跳转参数,
    隔离区对话框说明文字;
[8] (M4) 待定/1★/2★片不进任何站点数据也无图片文件, 未评星未标记照常
    上站; 每张上站照片都有1920大图且灯箱取1920; build_site 的文件总数/
    每张平均文件数正确; 将超部署上限95%时 site_sync 预检先拦下。
[9] (2026-12-14) 5★无美学分不再被 aesthetic IS NOT NULL 整张排除:
    十八图/分享卡/网站best与照片墙/hero/生涯冠军/「★最美」角标 都归它;
    1★/2★+保留 仍按星级档; 鸟种库/时间线/年鉴页 数据签名对 评星与选片
    变化立即失效; 组内对比 5★帧压无星高美学帧; 每日一鸟代表照=星级最高
    的非拒绝片。

自包含: 临时库与合成照片放 data/_marks_value/, 结束整个删除。
照 verify_culling_fix.py 写法: 真实窗口平台跑(不设 QT_QPA_PLATFORM),
不跑模型。用法: python tools/verify_marks_value.py
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_marks_value"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    site_out = LIB_DIR.parent / "_marks_value_site"
    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    if site_out.exists():
        shutil.rmtree(site_out)
    LIB_DIR.mkdir(parents=True)
    try:
        run(app)
    finally:
        settle_before_exit()
        shutil.rmtree(LIB_DIR, ignore_errors=True)
        shutil.rmtree(LIB_DIR.parent / "_marks_value_site", ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


def settle_before_exit():
    """收尾(照 verify_culling_fix.settle_before_exit): 防退出阶段偶发
    段错误——等线程池排空→关顶层窗口→processEvents。"""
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
    """i不同的合成图(像素不同→hash不同), 有主体块供缩略图渲染。
    系数取互素质数: 像素周期 lcm(160,60,90)=1440 张内绝不重样
    (verify_static_site 用 940~1000px 真图, 这里 40+ 张小图)。"""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240),
                   (70 + (i * 53) % 160, 90 + (i * 29) % 60, 150))
    d = ImageDraw.Draw(im)
    d.ellipse([30 + (i * 31) % 90, 40, 180 + (i * 31) % 90, 200],
              fill=(230, 200, 120))
    im.save(path, "JPEG")


def run(app):
    import app.media as media
    from app.db import Library, mark_tier, mark_tier_sql

    lib = Library(LIB_DIR)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    kcode = lib.conn.execute(
        "SELECT code FROM species LIMIT 1").fetchone()["code"]

    added = [0]

    def add(aest=None, day=10, conf=0.9) -> int:
        """同鸟种合成照片一张: EXIF日期2026-05-{day}, 可选美学分。"""
        i = added[0]
        added[0] += 1
        p = LIB_DIR / f"p{i}.jpg"
        make_img(p, i)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-05-{day:02d} 08:00:00"))
        lib.add_records(pid, [{"species_code": kcode, "confidence": conf}])
        if aest is not None:
            lib.set_aesthetic(pid, aest)
        return pid

    def fh(pid) -> str:
        return lib.conn.execute(
            "SELECT file_hash h FROM photos WHERE id=?",
            (pid,)).fetchone()["h"]

    def add_unid(aest=None, day=20) -> int:
        """进「未识别」桶的照片: 无识别记录 + rec_fail=3。"""
        i = added[0]
        added[0] += 1
        p = LIB_DIR / f"p{i}.jpg"
        make_img(p, i)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-05-{day:02d} 08:00:00"))
        lib.conn.execute("UPDATE photos SET rec_fail=3 WHERE id=?", (pid,))
        if aest is not None:
            lib.set_aesthetic(pid, aest)
        return pid

    def one(sql, *a):
        return lib.conn.execute(sql, a).fetchone()

    def sp_cover() -> int | None:
        """鸟种库封面(species_overview 的 cover_photo_id)。"""
        return next(x for x in lib.species_overview()
                    if x["code"] == kcode)["cover_photo_id"]

    # 生涯页美学冠军用(构造一次, 之后 _life_best 重跑查询)
    from PySide6.QtWidgets import QLabel, QWidget
    import app.ui.life_page as LP

    class _Win(QWidget):
        worker = None
        pages = {}

    life = None
    _orig_cached, _orig_ensure = LP.cached_thumbnail, LP.ensure_thumbnail

    def champ_hash() -> str | None:
        """拦截缩略图调用, 捕捉生涯美学冠军照片的 file_hash。"""
        nonlocal life
        seen = {}

        def _rec_cached(root, f_hash, size, *a, **k):
            seen["champ"] = f_hash
            return None

        def _rec_ensure(root, path, f_hash, size, *a, **k):
            seen["champ"] = f_hash
            return None

        LP.cached_thumbnail, LP.ensure_thumbnail = _rec_cached, _rec_ensure
        try:
            if life is None:
                life = LP.LifePage(lib, _Win())
            life._life_best()
        finally:
            LP.cached_thumbnail, LP.ensure_thumbnail = \
                _orig_cached, _orig_ensure
        return seen.get("champ")

    # ---------- [1] 1★ 负分项: 档位压过 AI 美学 ----------
    print("[1] 高美学被打1★ → 各处「选最美」选未评星那张")
    hi = add(0.95, day=10)
    lo = add(0.60, day=11)
    sid = lib.create_spot("档位测试鸟点", 40.1, 116.1)

    def to_spot(*pids):
        """照片挂到测试鸟点(鸟点封面 spots_overview.cover_photo_id 用)。"""
        lib.conn.executemany("UPDATE photos SET spot_id=? WHERE id=?",
                             [(sid, p) for p in pids])
        lib.conn.commit()

    def spot_cover() -> int | None:
        """鸟点封面(spots_overview 的 cover_photo_id)。"""
        return next(x for x in lib.spots_overview()
                    if x["id"] == sid)["cover_photo_id"]

    to_spot(hi, lo)
    col1 = lib.collection_create("封面测试")
    lib.collection_set_photos(col1, [hi, lo])
    lib.set_rating([hi], 1)
    check(sp_cover() == lo, "鸟种库封面=未评星那张(1★的AI美学再高也靠后)")
    check(spot_cover() == lo, "鸟点封面=未评星那张(1★的AI美学再高也靠后)")
    check(lib.collection_cover(col1) == lo, "作品集封面=未评星那张")
    best18 = [b["photo_id"] for b in lib.best_of_year("2026")]
    check(best18 and best18[0] == lo, "年度十八图第一位=未评星那张")
    cards = lib.best_share_cards("2026-01-01", "2026-12-31")
    check(cards and cards[0]["photo_id"] == lo, "批量分享卡候选第一=未评星那张")
    ys = next(x for x in lib.year_species("2026") if x["code"] == kcode)
    check(ys["hash"] == fh(lo), "年鉴鸟种档案代表照=未评星那张")
    yt = lib.year_timeline("2026")
    yit = [it for m in yt for it in m["items"] if it["code"] == kcode]
    check(yit and yit[0]["hash"] == fh(lo), "年鉴时间线代表照=未评星那张")
    sd = lib.site_data()
    sp = next(x for x in sd["species"] if x["code"] == kcode)
    check(sp["best"] == fh(lo), "网站每种鸟 best=未评星那张")
    check(champ_hash() == fh(lo), "生涯美学冠军=未评星那张(1★垫底)")
    wall = [p["photo_id"] for p in lib.photos_of_species(kcode)]
    check(wall and wall[0] == lo, "鸟种详情照片墙第一位=未评星那张")
    lib.set_rating([hi], 0)     # 还原, [2]重设

    # ---------- [2] 档位链全序 ----------
    print("[2] 档位链 5★>4★>3★>未评星且保留>未评星>2★>1★")
    check((mark_tier(5, ""), mark_tier(4, ""), mark_tier(3, ""),
           mark_tier(0, "keep"), mark_tier(None, ""), mark_tier(2, ""),
           mark_tier(1, ""), mark_tier(5, "reject"))
          == (7, 6, 5, 4, 3, 2, 1, 0), "mark_tier 档位数值")
    check("'keep'" in mark_tier_sql("p") and "rating" in mark_tier_sql("p"),
          "mark_tier_sql 返回含 pick/rating 的SQL表达式")
    # 2026-12-14修复: 1★/2★+保留 仍按星级档(1/2), 只有未评星(≤0)+保留=4
    from app.core.burst import _mark_tier as burst_tier
    check((mark_tier(1, "keep"), mark_tier(2, "keep"),
           mark_tier(0, "keep"), mark_tier(-1, "keep"),
           mark_tier(None, "keep")) == (1, 2, 4, 4, 4),
          "mark_tier: 1★/2★+保留=星级档, 未评星(≤0)+保留=4")
    check((burst_tier({"rating": 1, "pick": "keep"}),
           burst_tier({"rating": 2, "pick": "keep"}),
           burst_tier({"rating": 0, "pick": "keep"}),
           burst_tier({"aesthetic": 1.0})) == (1, 2, 4, 3),
          "burst._mark_tier: 同一套档位数值(1★+保留=1, 未评星+保留=4)")
    lib.set_rating([lo], 1)
    lib.set_pick([lo], "keep", "")
    sql_tier = one(f"SELECT {mark_tier_sql('p')} t FROM photos p WHERE id=?",
                   lo)["t"]
    check(sql_tier == 1, "mark_tier_sql: 1★+保留=档位1(SQL与Python同值)")
    lib.set_rating([lo], 0)
    lib.set_pick([lo], "", "")
    p5 = add(1.00, day=12)
    p4 = add(1.10, day=12)
    p3 = add(1.20, day=12)
    pk = add(1.30, day=12)
    lib.set_pick([pk], "keep", "构图最好")
    pu = add(1.40, day=12)               # 未评星: 美学比保留那张还高
    p1 = add(9.90, day=12)
    lib.set_rating([p5], 5)
    lib.set_rating([p4], 4)
    lib.set_rating([p3], 3)
    lib.set_rating([p1], 1)
    got = lib.best_share_cards("2026-01-01", "2026-12-31", per_species=20)
    pos = {r["photo_id"]: i for i, r in enumerate(got)}
    check(pos[p5] < pos[p4] < pos[p3] < pos[pk] < pos[pu] < pos[p1],
          f"分享卡候选全序按档位(美学反向摆仍成立) {pos}")
    check(champ_hash() == fh(p5), "生涯美学冠军=5★(美学1.0胜过未评星1.4)")
    to_spot(p5, p4, p3, pk, pu, p1)      # 鸟点封面走同一条档位链
    check(spot_cover() == p5,
          "鸟点封面=5★(美学9.9的1★/1.4的未评星都压不过档位第一关键字)")

    # ---------- [3] 拒绝片不进任何「选最美」(有非拒绝备选时) ----------
    print("[3] 拒绝片不被选为代表/封面/十八图/网站best/hero/冠军"
          "(库里存在非拒绝的照片时)")
    rj = add(9.80, day=13)               # 全库最高美学
    lib.set_pick([rj], "reject", "糊了")
    to_spot(rj)                          # 拒绝片也挂在这个鸟点里
    check(sp_cover() != rj, "鸟种库封面不选拒绝片(有非拒绝备选)")
    check(spot_cover() == p5 and spot_cover() != rj,
          "鸟点封面不选拒绝片(拒绝片美学全库最高, WHERE 排除后仍是5★)")
    col2 = lib.collection_create("拒绝封面测试")
    lib.collection_set_photos(col2, [rj, lo])
    check(lib.collection_cover(col2) == lo, "作品集封面不选拒绝片(有非拒绝备选)")
    check(rj not in [b["photo_id"] for b in lib.best_of_year("2026")],
          "十八图不含拒绝片(有非拒绝备选)")
    check(rj not in [c["photo_id"] for c in
                     lib.best_share_cards("2026-01-01", "2026-12-31")],
          "批量分享卡不含拒绝片(有非拒绝备选)")
    ys = next(x for x in lib.year_species("2026") if x["code"] == kcode)
    check(ys["hash"] != fh(rj), "年鉴鸟种档案代表照≠拒绝片(有非拒绝备选)")
    yt = lib.year_timeline("2026")
    yit = [it for m in yt for it in m["items"] if it["code"] == kcode]
    check(yit and yit[0]["hash"] != fh(rj), "年鉴时间线代表照≠拒绝片(有非拒绝备选)")
    sd = lib.site_data()
    sp = next(x for x in sd["species"] if x["code"] == kcode)
    check(sp["best"] != fh(rj), "网站 best≠拒绝片(有非拒绝备选)")
    hero = (sd["meta"].get("hero") or {})
    check(hero.get("h") == fh(p5), "网站首页大图=档位最高的5★(拒绝片不上)")
    check(all(p["h"] != fh(rj) for p in sd.get("featured") or []),
          "网站 featured 不含拒绝片")
    # 照片墙是浏览视图: 拒绝片仍显示, 按标记档位排到最后(选片=拒绝还要能看)
    wall = [p["photo_id"] for p in lib.photos_of_species(kcode)]
    check(rj in wall and wall[-1] == rj,
          "鸟种详情照片墙仍显示拒绝片, 且按档位排到最后")
    check(champ_hash() != fh(rj), "生涯美学冠军≠拒绝片(有非拒绝备选)")
    # 未识别照片墙同理: 拒绝的未识别片仍显示且排在未标的后面
    u_ok = add_unid(2.0, day=20)
    u_rj = add_unid(8.0, day=20)
    lib.set_pick([u_rj], "reject")
    uids = [p["photo_id"] for p in lib.unidentified_photos()]
    check(u_ok in uids and u_rj in uids,
          "未识别照片墙: 拒绝的未识别片仍显示")
    check(uids[-1] == u_rj, "未识别照片墙: 拒绝片按档位排最后(未标在前)")
    # 鸟种详情页 选片=拒绝: 墙不排除拒绝片 → 筛选能列出它
    from app.ui.species_page import SpeciesPage
    spage = SpeciesPage(lib, _Win())
    spage.resize(1200, 800)
    spage._open_detail(kcode)            # 详情页建好后筛选下拉才存在
    spage.sp_pick_filter.blockSignals(True)
    spage.sp_pick_filter.setCurrentIndex(3)      # 「选片: 拒绝」
    spage.sp_pick_filter.blockSignals(False)
    rej_view = spage._apply_sp_filters(lib.photos_of_species(kcode))
    check(rj in [p["photo_id"] for p in rej_view],
          f"鸟种详情页 选片=拒绝 能列出拒绝片 (得 {len(rej_view)} 张)")
    from app.core.burst import collapse_bursts
    bc = collapse_bursts([
        {"id": 1, "group_id": "g1", "aesthetic": 9.0, "pick": "reject",
         "taken_at": "2026-05-13 08:00:00"},
        {"id": 2, "group_id": "g1", "aesthetic": 5.0, "pick": "",
         "taken_at": "2026-05-13 08:00:01"}])
    check(bool(bc) and bc[0]["id"] == 2,
          "连拍封面: 组内拒绝片垫底, 未标帧当封面")

    # ---------- [4] 隔离即拒绝 + 恢复还原 ----------
    print("[4] 隔离后 pick='reject', 恢复还原原标记")
    q1 = add(0.40, day=14)               # 原来未标
    q2 = add(0.41, day=14)               # 原来待定+备注
    lib.set_pick([q2], "pending", "再看看")
    res = lib.quarantine_move([q1, q2])
    check(len(res["moved"]) == 2, "两张隔离移动成功")
    r1 = one("SELECT * FROM quarantine WHERE photo_id=?", q1)
    r2 = one("SELECT * FROM quarantine WHERE photo_id=?", q2)
    check(one("SELECT pick FROM photos WHERE id=?", q1)["pick"] == "reject"
          and one("SELECT pick FROM photos WHERE id=?", q2)["pick"] == "reject",
          "隔离后照片标为「拒绝」")
    check(r1["prev_pick"] == "" and r1["prev_note"] == "",
          "未标照片: prev_pick/prev_note 记空串")
    check(r2["prev_pick"] == "pending" and r2["prev_note"] == "再看看",
          "待定+备注: prev_pick/prev_note 记原值")
    check(one("SELECT pick_note FROM photos WHERE id=?",
              q2)["pick_note"] == "再看看",
          "隔离只改三态; 备注原样留在 pick_note(恢复时会按 prev_note 重写)")
    lib.quarantine_restore([r1["id"], r2["id"]])
    got1 = one("SELECT pick, pick_note FROM photos WHERE id=?", q1)
    got2 = one("SELECT pick, pick_note FROM photos WHERE id=?", q2)
    check(got1["pick"] == "" and got1["pick_note"] == "",
          "恢复: 原来未标 → 回到未标")
    check(got2["pick"] == "pending" and got2["pick_note"] == "再看看",
          "恢复: 待定+备注 → 原样还原")
    q3 = add(0.42, day=14)               # 隔离前已是拒绝片
    lib.set_pick([q3], "reject", "糊了")
    lib.quarantine_move([q3])
    r3 = one("SELECT * FROM quarantine WHERE photo_id=?", q3)
    check(r3["prev_pick"] is None, "已是拒绝片: 不重复记 prev_pick")
    lib.quarantine_restore([r3["id"]])
    got3 = one("SELECT pick, pick_note FROM photos WHERE id=?", q3)
    check(got3["pick"] == "reject" and got3["pick_note"] == "糊了",
          "恢复: 原来已拒绝 → 标记不动")
    check(lib.quarantine_list() == [], "全部恢复后隔离区空")

    # ---------- [5] collection_sync_from_pick ----------
    # 此时库里的保留照片 = pk([2]保留) + s1 + s2
    print("[5] 作品集与「保留」同步: 增删与返回值")
    s1, s2, s3, s4 = (add(0.30, day=15), add(0.31, day=15),
                      add(0.32, day=15), add(0.33, day=15))
    lib.set_pick([s1, s2], "keep")
    lib.set_pick([s3], "pending")
    cid = lib.collection_create("同步测试")
    lib.collection_set_photos(cid, [s4])          # 预置一个会移出的成员
    res = lib.collection_sync_from_pick(cid, "keep")
    check(res == {"added": 3, "removed": 1, "total": 3}, f"首次同步返回值 {res}")
    check(set(lib.collection_photos_of(cid)) == {pk, s1, s2},
          "成员=当前保留照片")
    lib.set_pick([s1], "")
    lib.set_pick([s3], "keep")
    res = lib.collection_sync_from_pick(cid, "keep")
    check(res == {"added": 1, "removed": 1, "total": 3}, f"二次同步返回值 {res}")
    check(set(lib.collection_photos_of(cid)) == {pk, s2, s3}, "成员差量更新")
    res = lib.collection_sync_from_pick(cid, "pending")   # 待定只剩 q2
    check(res == {"added": 1, "removed": 3, "total": 1},
          f"按待定同步返回值 {res}")
    check(lib.collection_photos_of(cid) == [q2], "成员=当前待定照片")
    lib.set_pick([s2, s3], "keep")     # 还原两个保留, 供[6][7]计数

    # ---------- [6] site_data()['featured'] ----------
    print("[6] 网站精选作品: 成员/排序/上限")
    fw = lib.site_data().get("featured") or []
    check({p["h"] for p in fw} == {fh(x) for x in (p5, p4, pk, s2, s3)},
          "featured 成员=保留∪4★+(未评星/1★/3★/拒绝不在)")
    order = [p["h"] for p in fw]
    check(order[:2] == [fh(p5), fh(p4)], "排序: 档位 DESC(5★>4★)在前")
    k1 = add(2.50, day=17)
    k2 = add(6.00, day=17)               # 同为保留: AI美学高的在前
    lib.set_pick([k1, k2], "keep")
    fw2 = lib.site_data().get("featured") or []
    order2 = [p["h"] for p in fw2]
    check(order2.index(fh(k2)) < order2.index(fh(k1)),
          "同档(保留)内 AI美学×识别把握 高在前")
    check(all(set(p) == {"h", "d", "r", "k", "w", "ht", "ex"} for p in fw2),
          "元素字段与 species.photos 同一套写法")
    check(next(p for p in fw2 if p["h"] == fh(k2))["k"] == 1
          and next(p for p in fw2 if p["h"] == fh(p4))["r"] == 4,
          "r/k 字段带上星级与保留")
    extras = [add(0.20 + i * 0.01, day=16) for i in range(24)]
    lib.set_pick(extras, "keep")
    lib.conn.execute("UPDATE photos SET is_video=1 WHERE id=?", (extras[0],))
    fw3 = lib.site_data().get("featured") or []
    hs3 = {p["h"] for p in fw3}
    eligible = {fh(x) for x in (p5, p4, pk, k1, k2, s2, s3, *extras[1:])}
    check(len(fw3) == 24, f"最多24张 (得 {len(fw3)})")
    check(hs3 <= eligible and fh(extras[0]) not in hs3,
          "上限内仍全部来自保留∪4★+(视频即使保留也不进)")
    check(fw3[0]["h"] == fh(p5) and fw3[1]["h"] == fh(p4),
          "截断后档位最高的仍在最前")

    # ---------- [7] UI: 作品集页智能视图/同步按钮 + 隔离对话框文字 ----------
    print("[7] 作品集页智能视图与「由保留更新」+ 隔离对话框说明")
    import app.ui.collections_page as CP
    from PySide6.QtWidgets import QFrame

    class _RecWin(QWidget):
        worker = None
        pages = {}

        def __init__(self):
            super().__init__()
            self.filtered = []
            self.switched = []

        def show_timeline_filtered(self, **kw):
            self.filtered.append(kw)

        def switch_to(self, key):
            self.switched.append(key)

    class _OldWin(QWidget):
        worker = None
        pages = {}

        def __init__(self):
            super().__init__()
            self.switched = []

        def switch_to(self, key):
            self.switched.append(key)

    win = _RecWin()
    page = CP.CollectionsPage(lib, win)
    page.resize(1200, 800)
    page.show()
    app.processEvents()
    check(hasattr(page, "sync_btn") and page.sync_btn.isVisible(),
          "头部有「由「保留」更新作品集…」按钮")
    row = page.content_lay.itemAt(0).widget()
    cards = [c for c in row.findChildren(QFrame) if c.objectName() == "Card"]
    check(len(cards) == 3, f"智能视图三张卡 (得 {len(cards)})")
    names = []
    nums = []
    for c in cards:
        labs = c.findChildren(QLabel)          # 建卡顺序: 数字在上名称在下
        nums.append(labs[0].text() if labs else "")
        names.append(labs[1].text() if len(labs) > 1 else "")
    check(names == ["保留", "★4+ 精选（收藏）", "待定"],
          f"P2-15: 卡片顺序 保留/★4+ 精选（收藏）/待定 (得 {names})")
    n_keep = one("SELECT COUNT(*) c FROM photos WHERE pick='keep'")["c"]
    n_star = one("SELECT COUNT(*) c FROM photos WHERE "
                 "IFNULL(rating,0)>=4")["c"]
    n_pend = one("SELECT COUNT(*) c FROM photos WHERE pick='pending'")["c"]
    # keep = pk,k1,k2,s2,s3 + 24张extras(extras[0]是视频但pick仍是keep)
    check((n_keep, n_star, n_pend) == (29, 2, 1),
          f"计数前提: keep29/★4+2/待定1 (得 {n_keep}/{n_star}/{n_pend})")
    check(nums == [str(n_keep), str(n_star), str(n_pend)],
          f"卡上数字=实时查询 (得 {nums})")
    page._open_smart_view({"pick": "keep"})
    check(win.filtered == [{"pick": "keep"}],
          "保留卡 → show_timeline_filtered(pick=keep)")
    page._open_smart_view({"rating_min": 4})
    check(win.filtered[-1] == {"rating_min": 4}, "★4+卡 → rating_min=4")
    old = _OldWin()
    page_old = CP.CollectionsPage(lib, old)
    page_old._open_smart_view({"pick": "keep"})
    check(old.switched == ["timeline"] and not getattr(old, "filtered", []),
          "主窗口没有 show_timeline_filtered → 退化为 switch_to(timeline)")
    # 由「保留」更新: 弹窗内容断言(QMessageBox 打桩防模态阻塞)
    rec: list[str] = []
    _orig_info = CP.QMessageBox.information
    CP.QMessageBox.information = lambda *a, **k: rec.append(a[2])
    try:
        page._sync_from_keep()
    finally:
        CP.QMessageBox.information = _orig_info
    keep_row = one("SELECT id FROM collections WHERE name IN "
                   "('保留作品','Kept photos')")
    check(keep_row is not None, "没有「保留作品」集 → 自动创建")
    check(bool(rec) and rec[0] == f"新增 {n_keep} 张、移出 0 张、"
          f"共 {n_keep} 张",
          f"完成弹窗报 增/移出/共 (得 {rec[:1]})")
    res = lib.collection_sync_from_pick(keep_row["id"], "keep")
    check(res == {"added": 0, "removed": 0, "total": n_keep},
          f"再点一次: 幂等(无增无减) {res}")
    from app.ui.quarantine_dialog import QuarantineDialog
    dlg = QuarantineDialog(lib, _RecWin(), selected=[])
    hints = " ".join(x.text() for x in dlg.findChildren(QLabel))
    check("同时标为「拒绝」" in hints and "还原原来的标记" in hints,
          "隔离区对话框说明含「隔离即拒绝/恢复还原」一句")

    # ---------- [8] M4 网站只同步精华 + 全量1920 + 文件数预检 ----------
    print("[8] 站点口径: 待定/1★/2★不上站; 全站1920; 文件数与预检")
    import json
    from app.core.static_site import build_site
    p2x = add(4.50, day=18)
    lib.set_rating([p2x], 2)              # 低星2★: 不上站
    dest = LIB_DIR.parent / "_marks_value_site"
    ret = build_site(lib, dest)
    g = json.loads((dest / "gallery.json").read_text(encoding="utf-8"))
    site_hs = set(g["photos_by_h"])
    for pid, why in ((q2, "待定"), (p1, "1★"), (p2x, "2★"), (rj, "拒绝")):
        check(fh(pid) not in site_hs, f"{why}片不在任何站点数据")
        check(not list((dest / "images").glob(f"{fh(pid)}.*")),
              f"{why}片没有生成任何图片文件")
    for pid in (lo, pu, hi, p3, p4, p5, pk):
        check(fh(pid) in site_hs, f"未评星未标记/3★以上照常上站 ({pid})")
    check(all((dest / "images" / f"{h}.1920.webp").is_file()
              for h in site_hs), "每张上站照片都有 1920 大图文件")
    appjs = (dest / "app.js").read_text(encoding="utf-8")
    check("return img(h, 1920)" in appjs, "灯箱一律取 1920(bigSrc)")
    n256 = len(list((dest / "images").glob("*.256.webp")))
    n1920 = len(list((dest / "images").glob("*.1920.webp")))
    check(n256 == len(site_hs) and n1920 == n256,
          f"1920 档覆盖全部上站照片 ({n1920}=={n256})")
    check(ret["excluded_pending"] == 1 and ret["excluded_low_star"] == 2
          and ret["excluded_reject"] == 3,      # rj + q3 + u_rj(未识别拒绝片)
          f"三类剔除计数 pend/low/rej ({ret['excluded_pending']}/"
          f"{ret['excluded_low_star']}/{ret['excluded_reject']})")
    real_files = sum(1 for x in dest.rglob("*") if x.is_file())
    check(ret["files"] == real_files
          and ret["files_per_photo"] == round(real_files / ret["photos"], 2),
          f"文件总数与每张照片平均文件数 ({ret['files']}/"
          f"{ret['files_per_photo']})")
    # 部署上限预检(WP-M M4): 把 MAX_FILES 收到当前文件数 → 95% 预检先拦下
    from app.core import site_sync as ss
    old_max = ss.MAX_FILES
    ss.MAX_FILES = real_files
    try:
        try:
            ss.build_manifest(dest)
            check(False, "将超上限95%时预检应拦下")
        except ss.SyncError as e:
            msg = str(e)
            check("95%" in msg and "尚未上传" in msg,
                  f"预检停下并说明哪类文件多/建议 (得 {msg[:40]}…)")
    finally:
        ss.MAX_FILES = old_max
    mf, mfiles = ss.build_manifest(dest)
    check(len(mf) == real_files and len(mfiles) == real_files,
          f"正常上限内预检通过、清单齐 ({len(mf)})")

    # ---------- [9] 5★无美学分不再被 aesthetic IS NOT NULL 整张排除 ----------
    print("[9] 5★无美学分: 十八图/分享卡/网站best与墙/hero/冠军/★最美/"
          "数据签名/对比/每日一鸟")
    n5 = add(None, day=19)               # 5★ 但 aesthetic IS NULL
    lib.set_rating([n5], 5)
    lib.set_rating([p5], 4)              # 让 n5 成为全库唯一 5★
    hi_ae = add(8.88, day=19)            # 无星高美学: 档位低于5★只能排后
    best18 = [b["photo_id"] for b in lib.best_of_year("2026")]
    check(best18[:1] == [n5],
          f"十八图第一位=5★无美学分那张 (头两张={best18[:2]})")
    cards = lib.best_share_cards("2026-01-01", "2026-12-31", per_species=20)
    check(bool(cards) and cards[0]["photo_id"] == n5,
          "分享卡候选第一=5★无美学分那张(不再被 aesthetic IS NOT NULL 排除)")
    sd = lib.site_data()
    sp = next(x for x in sd["species"] if x["code"] == kcode)
    check(sp["best"] == fh(n5), "网站每种鸟 best=5★无美学分那张")
    check(bool(sp["photos"]) and sp["photos"][0]["h"] == fh(n5),
          "网站鸟种照片墙第一=5★无美学分那张(按档位排, 不再按入库序)")
    hero = (sd["meta"].get("hero") or {})
    check(hero.get("h") == fh(n5), "网站首页大图=5★无美学分那张")
    check(champ_hash() == fh(n5),
          "生涯美学冠军=5★无美学分那张(无美学分也能当冠军, 提示不崩)")
    # 鸟种详情页「★最美」角标: 落在排序首位(=5★无美学分)那张
    from app.theme.widgets import PhotoGridItem
    spage2 = SpeciesPage(lib, _Win())
    spage2.resize(1200, 800)
    spage2._open_detail(kcode)
    corners = [w.corner for w in spage2.findChildren(PhotoGridItem)]
    check(bool(corners) and corners[0] == "★最美"
          and corners.count("★最美") == 1,
          f"「★最美」角标=排序首位那张5★无美学分 (corners[:2]={corners[:2]})")
    # 数据签名: 改评星/选片必须立即失效(鸟种库详情+列表)
    sig0 = spage2._data_sig()
    lib.set_rating([hi_ae], 5)
    sig1 = spage2._data_sig()
    check(sig0 != sig1, "鸟种库数据签名: 改评星立即失效")
    lib.set_pick([hi_ae], "keep", "")
    sig2 = spage2._data_sig()
    check(sig1 != sig2, "鸟种库数据签名: 改选片立即失效")
    lib.set_rating([hi_ae], 0)
    lib.set_pick([hi_ae], "", "")
    # 时间线数据签名同口径(星级角标/折叠连拍封面跟手刷新)
    from PySide6.QtWidgets import QWidget as _QW
    twin = _QW()
    twin.pages = {}
    twin.assets = None
    from app.ui.timeline import TimelinePage
    tl = TimelinePage(lib, twin)
    t0 = tl._data_sig()
    lib.set_rating([hi_ae], 5)
    t1 = tl._data_sig()
    check(t0 != t1, "时间线数据签名: 改评星立即失效")
    lib.set_pick([hi_ae], "reject", "")
    t2 = tl._data_sig()
    check(t1 != t2, "时间线数据签名: 改选片立即失效")
    lib.set_rating([hi_ae], 0)
    lib.set_pick([hi_ae], "", "")
    # 年鉴页签名: 十八图内照片改星 → 签名变化(星级角标跟手, 不吞刷新)
    from app.ui.year_review_page import YearReviewPage
    pg = YearReviewPage(lib, twin)
    pg.refresh()
    sig_a = pg._sig
    check(sig_a is not None, "年鉴页已生成数据签名")
    lib.set_rating([n5], 4)
    pg.refresh()
    check(pg._sig != sig_a,
          "年鉴页签名: 十八图照片改星立即失效(刷新不再被旧签名吞掉)")
    lib.set_rating([n5], 5)
    # 组内对比: 5★帧排无星高美学帧之前(美学×把握只作同档排序)
    from app.ui.compare_dialog import CompareDialog
    c5 = add(1.00, day=21)
    cu = add(6.00, day=21)
    lib.set_rating([c5], 5)
    lib.conn.execute("UPDATE photos SET group_id='gcmp' WHERE id IN (?,?)",
                     (c5, cu))
    lib.conn.commit()
    cd = CompareDialog(lib, _Win(), c5)
    check(len(cd.frames) == 2 and cd.ranked[0]["id"] == c5,
          "组内对比: 5★帧排无星高美学帧之前")
    cd.close()
    lib.set_rating([c5], 0)              # 还原, 供下面每日一鸟场景唯一5★老片
    # 每日一鸟代表照: 档位最高且非拒绝(原来=最早一张)
    import app.core.culture as culture_mod
    import app.ui.home_page as HP
    d5 = add(0.10, day=2)                # 5★ 低美学 老片
    drj = add(9.99, day=3)               # 无星高美学 但拒绝
    lib.set_rating([d5], 5)
    lib.set_pick([drj], "reject", "糊了")

    class _StubCulture:
        def daily_pool(self):
            return [kcode]

        def stories_for(self, _c):
            return []

    orig_gc = culture_mod.get_culture
    culture_mod.get_culture = lambda: _StubCulture()
    orig_ensure_hp = HP.ensure_thumbnail
    seen_hp: dict = {}

    def _rec_ensure_hp(root, path, fh_, size, *a, **k):
        seen_hp["h"] = fh_
        return None

    HP.ensure_thumbnail = _rec_ensure_hp
    try:
        HP.daily_bird_card(lib, _Win())
    finally:
        HP.ensure_thumbnail = orig_ensure_hp
        culture_mod.get_culture = orig_gc
    check(seen_hp.get("h") == fh(d5),
          "每日一鸟代表照=星级最高的非拒绝片(5★低美学压过无星高美学/拒绝)")

    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.conn.close()


if __name__ == "__main__":
    main()
