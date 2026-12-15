# -*- coding: utf-8 -*-
"""年度回顾「四整屏Tab」专项验证(2026-12-14 改版, 与 verify_year_review.py
互补): 数据层新契约(首录地区/省份鸟种数/逐月小结/最忙一天)、地图小省
药丸、四Tab无滚动条且子控件不越界(4种窗口尺寸)、新种分页(滚轮/方向键/
页码/总数/首录行「05-31 · 安徽」)、数据层耗时。

夹具库建在 data/_accept/_yr_lib(真实 Windows 平台跑, 跑完删)——「丰富
夹具」: 30 个省级地区(含全部 8 个「小省」北京/天津/上海/重庆/香港/澳门/
宁夏/海南) + 8 个带坐标鸟点 + 131 个今年新种(≥120 → 1280×820 必分页,
亦 ≥60) + 12 个回归种 + 星标种(首录照在安徽、5★代表照在北京) + 横图
竖图混合 + 7月18日=最忙一天(6张)。另带「稀疏夹具」构造器(全年3张照
片/2种/1个省, 截图脚本用)。
输出: 断言 + 末尾 ALL PASS。约 2~3 分钟。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_year_review_tabs.py
"""
from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}
LIB_DIR = PROJ / "data/_accept/_yr_lib"
YEAR = "2025"
N_NEW = 131        # 今年新种数(≥120)
N_RET = 12         # 回归种数(去年见过)
SIZES = [(1280, 820), (1366, 768), (1600, 900), (1920, 1080)]
TIMES: dict[str, float] = {}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


# 丰富夹具的扩展省份(批次tag, region_id——与 distribution_map.ADCODE_TO_
# REGION 一致, 地图才认): 21 个非小省 + 重庆/香港/澳门/宁夏/海南 5 个小省
EXTRA_PROVS = [
    ("he", "CN-HE"), ("sx", "CN-SX"), ("ln", "CN-LN"), ("jl", "CN-JL"),
    ("hl", "CN-HL"), ("js", "CN-JS"), ("zj", "CN-ZJ"), ("fj", "CN-FJ"),
    ("jx", "CN-JX"), ("sd", "CN-SD"), ("ha", "CN-HA"), ("hb", "CN-HB"),
    ("hn", "CN-HN"), ("gd", "CN-GD"), ("gx", "CN-GX"), ("sc", "CN-SC"),
    ("gz", "CN-GZ"), ("yn", "CN-YN"), ("sn", "CN-SN"), ("gs", "CN-GS"),
    ("qh", "CN-QH"), ("cq", "CN-CQ"), ("hk", "CN-HK"), ("mo", "CN-MO"),
    ("nx", "CN-NX"), ("hi", "CN-HI"),
]
# 再加 5 个带坐标鸟点(挂重庆/海南/宁夏/江苏/广东的照片), 共 8 个
EXTRA_SPOTS = {
    "hongya": ("洪崖洞", 29.56, 106.55),      # cq
    "dongzhai": ("东寨港", 19.95, 110.55),    # hi
    "shahu": ("沙湖", 38.80, 106.30),         # nx
    "yancheng": ("盐城", 33.40, 120.20),      # js
    "nansha": ("南沙", 22.80, 113.60),        # gd
}
_SPOT_RID = {"cq": "hongya", "hi": "dongzhai", "nx": "shahu",
             "js": "yancheng", "gd": "nansha"}


def _make_jpg(path: Path, base, accent, portrait: bool = False):
    """PIL 造一张真实 JPEG(底色+椭圆色块), 内容互不相同保证哈希唯一。
    portrait=True 出 600×800 竖图(丰富夹具要求横竖混合)。"""
    from PIL import Image, ImageDraw
    w, h = (600, 800) if portrait else (800, 600)
    img = Image.new("RGB", (w, h), base)
    d = ImageDraw.Draw(img)
    d.ellipse([int(w * 0.28), int(h * 0.25), int(w * 0.72), int(h * 0.75)],
              fill=accent)
    d.rectangle([0, int(h * 0.87), w, h], fill=(accent[2], base[1], base[0]))
    img.save(path, "JPEG", quality=86)


def build_plan(codes: list[str]) -> tuple[str, list[dict]]:
    """确定性拍片计划。返回(星标种code, 每张照片的参数dict列表)。

    · 星标种: 首录照=2025-05-31 安徽(挂「鹞落坪」鸟点), 5★代表照=10-12 北京
    · 新种 bulk: 131 种、每张4种共33张, 日期互不相同(每月1~3日轮转)
    · 回归种: 2024 年 12 张 + 2025 年 6 张(每月15日)
    · 天津: 回归种里的前2种在天津再拍2张(第4个省级地区=另一个「小省」,
      地图特写里 北京/天津/上海 三颗药丸同框)
    · 最忙一天: 2025-07-18 六张(含4★/5★各一张, 全是已见过的种)"""
    star = codes[0]
    new_codes = codes[1:1 + N_NEW]
    ret_codes = codes[1 + N_NEW:1 + N_NEW + N_RET]
    plan: list[dict] = [
        dict(batch="ah", dt="2025-05-31 07:30:00", codes=[star],
             rating=0, aest=5.0, spot="ylp"),
        dict(batch="bj", dt="2025-10-12 09:00:00", codes=[star],
             rating=5, aest=9.9, spot="yyp"),
        dict(batch="tj", dt="2025-03-20 07:40:00", codes=[ret_codes[0]],
             rating=0, aest=6.1, spot=None),
        dict(batch="tj", dt="2025-08-22 07:50:00", codes=[ret_codes[1]],
             rating=0, aest=6.3, spot=None),
    ]
    idx = 0
    for i in range(0, N_NEW, 4):
        m = idx % 12 + 1
        day = 1 + idx // 12
        plan.append(dict(batch=("sh", "bj", "ah")[idx % 3],
                         dt=f"{YEAR}-{m:02d}-{day:02d} 08:{idx % 60:02d}:00",
                         codes=new_codes[i:i + 4], rating=0,
                         aest=6.0 + (idx % 5) * 0.4, spot=None))
        idx += 1
    for j, c in enumerate(ret_codes):
        plan.append(dict(batch="sh", dt=f"2024-08-{j + 1:02d} 07:00:00",
                         codes=[c], rating=0, aest=5.5, spot=None))
    for j in range(N_RET // 2):
        plan.append(dict(batch=("bj", "sh", "ah")[j % 3],
                         dt=f"{YEAR}-{j + 1:02d}-15 09:00:00",
                         codes=ret_codes[j * 2:j * 2 + 2], rating=0,
                         aest=6.5 + j * 0.2, spot=None))
    for j in range(6):
        plan.append(dict(batch=("sh", "bj", "sh", "bj", "sh", "ah")[j],
                         dt=f"{YEAR}-07-18 1{j}:00:00",
                         codes=[new_codes[j]],
                         rating=(4 if j == 0 else (5 if j == 3 else 0)),
                         aest=(9.2 if j == 3 else 7.0 + j * 0.2),
                         spot=("yyp" if j in (1, 3) else
                               ("bh" if j != 5 else None))))
    # 扩展省份(验收F6): 每省2张×各2个「已见过」的种(不新增 lifer, 不改
    # 星标种的首录/代表照), 日期 4~12月 20-25日 互不相同(不撼动最忙一天);
    # 美学分压在 bulk 之下(4.2~4.6) → 各月 best 3 张的排序不受影响
    pool = ret_codes + new_codes[8:48]
    for i, (tag, _rid) in enumerate(EXTRA_PROVS):
        for m in range(2):
            gi = i * 2 + m
            c1 = pool[(gi * 2) % len(pool)]
            c2 = pool[(gi * 2 + 1) % len(pool)]
            plan.append(dict(
                batch=tag,
                dt=f"{YEAR}-{4 + gi % 9:02d}-{20 + gi // 9:02d} "
                   f"0{6 + gi % 3}:{(gi * 7) % 60:02d}:00",
                codes=[c1, c2], rating=0, aest=4.2 + (gi % 3) * 0.2,
                spot=_SPOT_RID.get(tag)))
    return star, plan


def build_fixture() -> dict:
    """建临时夹具库(先删旧的), 返回句柄dict(lib/star/plan/星标首录pid)。"""
    import app.media as media
    from app.db import Library
    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    LIB_DIR.mkdir(parents=True)
    lib = Library(LIB_DIR)
    lib.fill_species()
    codes = [r["code"] for r in lib.conn.execute(
        "SELECT code FROM species ORDER BY code LIMIT ?",
        (1 + N_NEW + N_RET,)).fetchall()]
    check(len(codes) == 1 + N_NEW + N_RET, f"夹具鸟种 {len(codes)} 个")
    star, plan = build_plan(codes)
    batches = {}
    for tag, rid in (("ah", "CN-AH"), ("bj", "CN-BJ"), ("sh", "CN-SH"),
                     ("tj", "CN-TJ")) + tuple(EXTRA_PROVS):
        cur = lib.conn.execute(
            "INSERT INTO batches(mode,dest,region_id,count) "
            "VALUES('copy',?,?,0)", (str(LIB_DIR / f"src_{tag}"), rid))
        batches[tag] = cur.lastrowid
    spots = {"ylp": lib.create_spot("鹞落坪", 30.68, 116.15),
             "yyp": lib.create_spot("野鸭湖", 40.55, 115.85),
             "bh": lib.create_spot("上海滨江", 31.23, 121.47)}
    for key, (nm, lat, lon) in EXTRA_SPOTS.items():
        spots[key] = lib.create_spot(nm, lat, lon)
    star_first_pid = None
    spot_photos: dict[str, list[int]] = {}
    for i, p in enumerate(plan):
        portrait = i % 3 == 1          # 横竖混合(F6丰富夹具要求)
        img = LIB_DIR / f"img{i:03d}.jpg"
        _make_jpg(img, (50 + (i * 13) % 60, 70 + (i * 7) % 50,
                        90 + (i * 11) % 60),
                  (240, 200 + (i * 5) % 40, 80 + (i * 9) % 60),
                  portrait=portrait)
        pid = lib.add_photo(str(img), media.file_hash(img),
                            img.stat().st_size, img.stat().st_mtime,
                            600 if portrait else 800,
                            800 if portrait else 600, batches[p["batch"]])
        lib.add_exif(pid, {"dt_original": p["dt"]})
        lib.add_records(pid, [{"species_code": c, "confidence": 0.9}
                              for c in p["codes"]])
        lib.set_aesthetic(pid, p["aest"])
        if p["rating"]:
            lib.conn.execute("UPDATE photos SET rating=? WHERE id=?",
                             (p["rating"], pid))
            lib.conn.commit()
        if p["spot"]:
            spot_photos.setdefault(p["spot"], []).append(pid)
        if i == 0:
            star_first_pid = pid
    for key, ids in spot_photos.items():
        lib.set_photos_spot(ids, spots[key])
    lib.conn.commit()
    return {"lib": lib, "star": star, "plan": plan, "codes": codes,
            "star_first_pid": star_first_pid}


def build_sparse_fixture():
    """稀疏夹具(截图脚本用; data/_accept/_yr_sparse, 调用方负责删):
    全年只有 3 张照片 / 2 个鸟种(都是今年新种) / 1 个省级地区(安徽)。"""
    import app.media as media
    from app.db import Library
    sparse = PROJ / "data/_accept/_yr_sparse"
    if sparse.exists():
        shutil.rmtree(sparse)
    sparse.mkdir(parents=True)
    lib = Library(sparse)
    lib.fill_species()
    codes = [r["code"] for r in lib.conn.execute(
        "SELECT code FROM species ORDER BY code LIMIT 2").fetchall()]
    bid = lib.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) "
        "VALUES('copy',?,'CN-AH',0)", (str(sparse / "src"),)).lastrowid
    lib.conn.commit()
    for i, (code, dt, rating, aest) in enumerate([
            (codes[0], "2025-04-03 07:40:00", 0, 6.0),
            (codes[0], "2025-06-18 08:10:00", 4, 7.5),
            (codes[1], "2025-09-05 07:20:00", 0, 6.8)]):
        img = sparse / f"sp{i:02d}.jpg"
        _make_jpg(img, (60 + i * 20, 80, 100), (240, 190, 90),
                  portrait=(i == 1))
        pid = lib.add_photo(str(img), media.file_hash(img),
                            img.stat().st_size, img.stat().st_mtime,
                            600 if i == 1 else 800,
                            800 if i == 1 else 600, bid)
        lib.add_exif(pid, {"dt_original": dt})
        lib.add_records(pid, [{"species_code": code, "confidence": 0.9}])
        lib.set_aesthetic(pid, aest)
        if rating:
            lib.conn.execute("UPDATE photos SET rating=? WHERE id=?",
                             (rating, pid))
            lib.conn.commit()
    lib.conn.commit()
    return lib


def _expected(plan: list[dict]):
    """从拍片计划手算期望(不经被测代码): 逐月照片/鸟种/新增、最忙一天。"""
    mon_photos: list[set] = [set() for _ in range(12)]
    mon_species: list[set] = [set() for _ in range(12)]
    first_seen: dict[str, str] = {}
    day_count: dict[str, int] = {}
    for i, p in enumerate(plan):
        d = p["dt"][:10]
        if p["dt"][:4] == YEAR:
            mon_photos[int(d[5:7]) - 1].add(i)
            mon_species[int(d[5:7]) - 1].update(p["codes"])
            day_count[d] = day_count.get(d, 0) + 1
        for c in p["codes"]:
            if c not in first_seen or p["dt"] < first_seen[c]:
                first_seen[c] = p["dt"]
    new: list[list] = [[] for _ in range(12)]
    for c, dt in first_seen.items():
        if dt[:4] == YEAR:
            new[int(dt[5:7]) - 1].append(c)
    busiest = sorted(day_count.items(), key=lambda kv: (-kv[1], kv[0]))[0]
    return mon_photos, mon_species, new, busiest


def _pump(app, n=6):
    for _ in range(n):
        app.processEvents()


class _WinStub:
    """MainWindow 桩: 年度回顾页只用到 open_species/switch_to/pages。"""

    def __init__(self):
        self.pages = {}
        self.opened: list[str] = []

    def open_species(self, code: str):
        self.opened.append(code)

    def switch_to(self, _key: str):
        pass


def _make_host(lib, w: int, h: int):
    """宿主顶层窗口 + 页面作**子控件**按目标逻辑尺寸摆(子控件 setGeometry
    精确生效, 顶层窗口会被 Windows 按屏幕/最小尺寸改写——本机实测
    1366×768 被抬成 903 高; grab() 按控件自身几何整幅渲染, 不受窗口
    裁剪影响, 4 档尺寸都能真实验证)。"""
    from PySide6.QtWidgets import QWidget
    from app.ui.year_review_page import YearReviewPage
    host = QWidget()
    host.setWindowTitle("yearreview-tabs-verify")
    stub = _WinStub()
    page = YearReviewPage(lib, stub)
    page.setParent(host)
    _resize_host(host, page, w, h)
    host.show()
    page.show()
    return host, page, stub


def _resize_host(host, page, w: int, h: int):
    """宿主贴屏幕可用区, 页面子控件固定为目标逻辑尺寸。"""
    from PySide6.QtCore import QSize
    scr = host.screen().availableGeometry()
    host.setFixedSize(QSize(min(scr.width(), w + 80),
                            min(scr.height(), h + 80)))
    page.setFixedSize(QSize(w, h))
    page.setGeometry(20, 20, w, h)


def main():
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
    from PySide6.QtCore import QPoint, QPointF, QRect, Qt
    from PySide6.QtGui import (QColor, QKeyEvent, QMouseEvent, QWheelEvent)
    from PySide6.QtWidgets import QApplication, QScrollBar, QWidget
    app = QApplication(sys.argv)
    app.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    fx = build_fixture()
    lib, star, plan = fx["lib"], fx["star"], fx["plan"]
    mon_photos, mon_species, new_codes_m, busiest = _expected(plan)

    # ---------- [1] 数据层契约 ----------
    print("[1] 数据层契约(首录地区/省份鸟种数/逐月小结/最忙一天)")
    sp = lib.year_species(YEAR)
    check(len(sp) == N_NEW + N_RET + 1,
          f"该年鸟种数 {len(sp)} == 星标种1+新种{N_NEW}+回归{N_RET}")
    star_row = next((s for s in sp if s["code"] == star), None)
    check(star_row is not None and bool(star_row.get("first_record")),
          "星标种在册且标记为今年新种")
    check(star_row.get("first_region_short") == "安徽",
          f"首录短地区=安徽 ({star_row.get('first_region_short')})")
    check(star_row.get("first_region") == "中国·安徽"
          and star_row.get("region") == "中国·北京",
          f"首录地区≠代表照地区 ({star_row.get('first_region')} / "
          f"{star_row.get('region')})")
    check(star_row.get("first_taken_at") == "2025-05-31 07:30:00"
          and star_row.get("first_photo_id") == fx["star_first_pid"],
          f"首录时间/photo_id 取最早一张 ({star_row.get('first_taken_at')}, "
          f"{star_row.get('first_photo_id')})")
    check(star_row.get("first_site") == "鹞落坪",
          f"首录鸟点=鹞落坪 ({star_row.get('first_site')})")
    t0 = time.perf_counter()
    ms = lib.year_month_stats(YEAR)
    bd = lib.busiest_day(YEAR)
    TIMES["cold"] = time.perf_counter() - t0
    check(len(ms) == 12 and ms[0]["ym"] == "2025-01" and ms[11]["ym"] == "2025-12",
          "year_month_stats 恒 12 条, ym 1~12月")
    ok_counts = all(ms[i]["photos"] == len(mon_photos[i])
                    and ms[i]["species"] == len(mon_species[i])
                    for i in range(12))
    check(ok_counts, "逐月 photos/species 与手算一致")
    ok_new = all(sorted(ms[i]["new"]) == sorted(new_codes_m[i])
                 for i in range(12))
    check(ok_new, "逐月新增 code 列表与手算一致")
    check(sum(len(m["new"]) for m in ms) == N_NEW + 1,
          f"全年新增合计 {sum(len(m['new']) for m in ms)} == {N_NEW + 1}"
          "(含星标种)")
    need_keys = {"photo_id", "hash", "path", "code", "cn", "en", "rating",
                 "aesthetic"}
    ok_best = all(len(m["best"]) <= 3
                  and all(need_keys <= set(b) for b in m["best"])
                  for m in ms)
    check(ok_best, "每月 best ≤ 3 且字段齐全")
    july = ms[6]
    check(len(july["best"]) >= 2 and july["best"][0]["rating"] == 5
          and july["best"][1]["rating"] == 4,
          "7月 best 前2 = 5★→4★(选最美档位序)")
    check(bd == {"date": busiest[0], "n": busiest[1]},
          f"busiest_day={bd} == 手算最忙一天 {busiest}")

    geo = lib.year_geo(YEAR)
    rid_of = {"ah": "CN-AH", "bj": "CN-BJ", "sh": "CN-SH", "tj": "CN-TJ"}
    rid_of.update(dict(EXTRA_PROVS))
    want_prov = {}
    want_photos = {}
    for p in plan:
        if p["dt"][:4] != YEAR:
            continue
        rid = rid_of[p["batch"]]
        want_prov.setdefault(rid, set()).update(p["codes"])
        want_photos[rid] = want_photos.get(rid, 0) + 1
    got_prov = {r["rid"]: r for r in geo["provinces"]}
    check(len(got_prov) == len(want_prov) >= 22,
          f"有数据的省级地区 {len(got_prov)} 个 (≥22, F6)")
    check(all(got_prov[rid]["species"] == len(want_prov[rid])
              and got_prov[rid]["n"] == want_photos[rid]
              for rid in want_prov),
          f"year_geo 省行 species/n 与手算一致 ({len(want_prov)} 省全对)")
    want_spot = {}
    spot_name = {"ylp": "鹞落坪", "yyp": "野鸭湖", "bh": "上海滨江"}
    spot_name.update({k: v[0] for k, v in EXTRA_SPOTS.items()})
    for p in plan:
        if p["dt"][:4] != YEAR or not p["spot"]:
            continue
        want_spot.setdefault(spot_name[p["spot"]], set()).update(p["codes"])
    got_spot = {r["name"]: r for r in geo["spots"]}
    check(all(got_spot[nm]["species"] == len(cs)
              for nm, cs in want_spot.items()) and len(got_spot) == 8,
          f"year_geo 鸟点行 species 一致 ({len(got_spot)} 个点, F6 要 ≥8)")
    t0 = time.perf_counter()
    lib.year_month_stats(YEAR)
    lib.busiest_day(YEAR)
    TIMES["warm"] = time.perf_counter() - t0

    # ---------- [2] 地图标签布局(F4-F6) ----------
    print("[2] 地图标签(字体/省内标签不溢出/药丸8向防重叠/不越界/不压标签)")
    from app.ui.china_map_widget import TINY, ChinaMapWidget
    counts = {r["rid"]: int(r["species"]) for r in geo["provinces"]}
    spots_dots = [(r["lon"], r["lat"], r["name"], int(r["n"]))
                  for r in geo["spots"]]
    data_tiny = {name for rid, name in
                 (("CN-BJ", "北京市"), ("CN-TJ", "天津市"), ("CN-SH", "上海市"),
                  ("CN-CQ", "重庆市"), ("CN-HK", "香港特别行政区"),
                  ("CN-MO", "澳门特别行政区"), ("CN-NX", "宁夏回族自治区"),
                  ("CN-HI", "海南省")) if counts.get(rid, 0) > 0}
    check(len(data_tiny) == 8 and data_tiny <= set(TINY),
          f"8 个小省全部有数据且在 TINY 名单内 (n={len(data_tiny)})")

    def _map_case(tag, w, h, zoom, max_labels):
        m = ChinaMapWidget(counts, min_height=min(h, 430),
                           photo_counts={"CN-BJ": 1240, "CN-SH": 860},
                           spots=spots_dots, max_labels=max_labels)
        m.resize(w, h)
        m.show()
        _pump(app, 4)
        m._zoom = float(zoom)
        m._clamp_view()
        _pump(app, 4)
        pills = m.tiny_label_rects()
        inner = m.inner_label_rects()
        allr = m.label_rects()
        wr = m.rect()
        check(set(pills) <= data_tiny,
              f"{tag}: 画出的药丸 ⊆ 有数据小省 ({len(pills)}/{len(data_tiny)})")
        check(all(wr.contains(v.toRect()) for v in allr.values()),
              f"{tag}: 全部标签/药丸都在控件矩形内 ({len(allr)} 个)")
        ks = sorted(allr)
        check(all(not allr[a].intersects(allr[b])
                  for i, a in enumerate(ks) for b in ks[i + 1:]),
              f"{tag}: 标签/药丸两两互不重叠")
        ks = sorted(pills)
        check(all(not pills[a].intersects(pills[b])
                  for i, a in enumerate(ks) for b in ks[i + 1:]),
              f"{tag}: 药丸互不重叠 ({len(pills)} 颗)")
        check(all(not pill.intersects(r) for pill in pills.values()
                  for r in inner.values()),
              f"{tag}: 药丸不压省内标签 ({len(inner)} 个省内标签)")
        if max_labels is not None:
            check(len(allr) <= max_labels,
                  f"{tag}: max_labels={max_labels} 生效 (实际 {len(allr)})")
        m.hide()
        return pills

    _map_case("大图900×640·zoom1", 900, 640, 1, None)
    _map_case("大图900×640·zoom3", 900, 640, 3, None)
    _map_case("小图420×300·zoom1", 420, 300, 1, 8)
    _map_case("小图420×300·zoom3", 420, 300, 3, 8)
    # 首选方向仍在: 北京(左上)/天津(右)/上海(右) 大图 zoom1 应各就各位
    pills_big = _map_case("大图复核", 900, 640, 1, None)
    need = {"北京市", "上海市", "天津市"} & data_tiny
    check(need <= set(pills_big),
          f"北京/天津/上海药丸齐 ({sorted(set(pills_big) & need)})")

    # ---------- [3] 四Tab存在(ZH/EN)且无滚动条、子控件不越界 ----------
    print("[3] 四Tab(ZH/EN)/无滚动条/子控件几何越界检查 ×4 种窗口尺寸")
    host, page, stub = _make_host(lib, *SIZES[0])
    _pump(app)
    page.refresh()
    _pump(app)
    zh_labels = [b.text() for b in page._seg.buttons]
    check(zh_labels == ["总览", "今年新种", "年度足迹", "年度十八图"],
          f"中文Tab签 {zh_labels}")

    def _no_scroll_and_inside(tabw, tag):
        bars = tabw.findChildren(QScrollBar) + page.findChildren(QScrollBar)
        vis = [b for b in bars if b.isVisibleTo(tabw) or b.isVisible()]
        check(not vis, f"{tag}: 无可见滚动条 ({len(bars)} 个候选)")
        bad = []
        rr = tabw.rect()
        for ch in tabw.findChildren(QWidget):
            if not ch.isVisibleTo(tabw) or ch is tabw:
                continue
            top = ch.mapTo(tabw, QPoint(0, 0))
            if not rr.contains(QRect(top, ch.size())):
                bad.append(f"{ch.metaObject().className()}@{top.x()},"
                           f"{top.y()}+{ch.width()}x{ch.height()}")
        extra = ""
        if tag.endswith("今年新种") and page._new_grid is not None:
            g = page._new_grid
            extra = (f" [tab={tabw.width()}x{tabw.height()} "
                     f"grid={g.width()}x{g.height()} "
                     f"cols×rows={g._cols}×{g._rows}]")
        check(not bad, f"{tag}: 子控件全部在Tab矩形内" +
              (f" 越界={bad[:4]}{extra}" if bad else ""))

    for w, h in SIZES:
        _resize_host(host, page, w, h)
        _pump(app, 8)
        check((page.width(), page.height()) == (w, h),
              f"页面真实尺寸 {page.width()}×{page.height()} == {w}×{h}")
        for i, tag in enumerate(("总览", "今年新种", "年度足迹", "年度十八图")):
            page.set_tab(i)
            _pump(app, 8)
            _no_scroll_and_inside(page._tabs[i], f"{w}×{h}·{tag}")
    grid = page._new_grid
    n_new_all = N_NEW + 1      # 新种合计(含星标种)

    # ---------- [4] 今年新种分页(1280×820) ----------
    print("[4] 今年新种分页")
    _resize_host(host, page, *SIZES[0])
    page.set_tab(1)
    _pump(app, 8)
    check(grid is not None and grid.count() == n_new_all,
          f"新种卡片 {grid.count() if grid else 0} == {n_new_all}")
    cols, rows, _cell = grid._metrics()
    check((grid._cols, grid._rows) == (cols, rows),
          f"布局列×行 = {grid._cols}×{grid._rows} == 即时计算 {cols}×{rows}")
    check(grid.page_size() == cols * rows,
          f"页大小 {grid.page_size()} == 列×行 {cols * rows}")
    # F9: 1280×820 应加密到 8列×3行 = 24张/页(卡宽 ≥132px, 不再上下空一条)
    check((grid._cols, grid._rows, grid.page_size()) == (8, 3, 24),
          f"1280×820 加密档 = 8列×3行×24张/页 "
          f"(实际 {grid._cols}×{grid._rows}×{grid.page_size()})")
    pages = grid.page_count()
    last_n = n_new_all - (pages - 1) * grid.page_size()
    check(pages > 1 and 0 < last_n < grid.page_size(),
          f"页数 {pages} > 1, 末页 {last_n} 张为不满页")
    check(grid.page() == 0, "初始在第 1 页")
    # F2: 第 1 页 = 上一页禁用、下一页可用
    check(page._new_prev is not None and not page._new_prev.isEnabled()
          and page._new_next.isEnabled(),
          "第 1 页按钮态: ‹ 禁用 / › 可用")
    # F1: 卡片末行文字距下边框 ≥2px(DPR 换算) —— 像素级核对
    vis_card = next(c for c in grid._cards if c.isVisible())
    pm_card = vis_card.grab()
    img_c = pm_card.toImage()
    h_c, w_c = img_c.height(), img_c.width()
    dpr = pm_card.devicePixelRatio()
    text_row = None
    for y in range(h_c - 1, int(h_c * 0.55), -1):
        for x in range(int(w_c * 0.08), int(w_c * 0.92)):
            c = QColor(img_c.pixel(x, y))
            if (c.red() + c.green() + c.blue()) / 3.0 < 180:
                text_row = y
                break
        if text_row is not None:
            break
    check(text_row is not None
          and (h_c - 1) - text_row >= 2 * dpr,
          f"卡片末行文字距下边框 {(h_c - 1) - text_row}px ≥ 2px×DPR{dpr:.1f}"
          f" ({h_c}×{w_c}px)")
    # 滚轮: 下=下一页
    wev = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0),
                      QPoint(0, -120), Qt.MouseButton.NoButton,
                      Qt.KeyboardModifier.NoModifier,
                      Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(grid, wev)
    _pump(app, 4)
    check(grid.page() == 1, "滚轮下翻 → 第 2 页")
    # F2: 第 2 页 = 两个翻页按钮都可用
    check(page._new_prev.isEnabled() and page._new_next.isEnabled(),
          "第 2 页按钮态: ‹ › 都可用")
    QApplication.sendEvent(grid, QWheelEvent(
        QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, 120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False))
    _pump(app, 4)
    check(grid.page() == 0, "滚轮上翻 → 回第 1 页")
    QApplication.sendEvent(grid, QKeyEvent(
        QKeyEvent.Type.KeyPress, Qt.Key.Key_Right,
        Qt.KeyboardModifier.NoModifier))
    _pump(app, 4)
    check(grid.page() == 1, "右方向键 → 第 2 页")
    QApplication.sendEvent(grid, QKeyEvent(
        QKeyEvent.Type.KeyPress, Qt.Key.Key_Left,
        Qt.KeyboardModifier.NoModifier))
    _pump(app, 4)
    check(grid.page() == 0, "左方向键 → 回第 1 页")
    check(page._new_page_lbl.text() == t_page(1, pages),
          f"页码标签「{page._new_page_lbl.text()}」")
    check(page._new_total_lbl.text() == f"共 {n_new_all} 种",
          f"总数标签「{page._new_total_lbl.text()}」== 新种数")
    star_card = next((c for c in page._new_rows if c.code == star), None)
    check(star_card is not None and star_card._mmdd == "05-31"
          and star_card._short == "安徽",
          "星标种卡片首录行=「05-31 · 安徽」")
    tip = star_card.toolTip() if star_card else ""
    check("2025-05-31" in tip and "中国·安徽" in tip and "鹞落坪" in tip,
          f"卡片悬浮=完整日期·地区·鸟点 ({tip[:40]}…)")
    ev = QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(6, 6),
                     QPointF(6, 6), Qt.MouseButton.LeftButton,
                     Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(star_card, ev)
    _pump(app, 4)
    check(star in stub.opened, "点击卡片 → open_species(星标种)")

    # ---------- Tab中英双语 ----------
    i18n.set_lang("en")
    host_en, page_en, _stub2 = _make_host(lib, *SIZES[0])
    _pump(app)
    page_en.refresh()
    _pump(app)
    en_labels = [b.text() for b in page_en._seg.buttons]
    check(en_labels == ["Overview", "New this year", "Year map", "Best 18"],
          f"英文Tab签 {en_labels}")
    page_en.set_tab(1)
    _pump(app)
    check(page_en._new_total_lbl.text() ==
          f"{n_new_all} species in total",
          f"英文总数标签「{page_en._new_total_lbl.text()}」")
    host_en.hide()
    host.hide()
    i18n.set_lang("zh")
    _pump(app)

    # ---------- [5] 数据层耗时(夹具, 打印) ----------
    print("[5] 数据层耗时(夹具库)")
    print(f"  year_month_stats + busiest_day 冷(含缩略图/phash 首算): "
          f"{TIMES['cold'] * 1000:.0f} ms")
    print(f"  year_month_stats + busiest_day 热(缓存就位): "
          f"{TIMES['warm'] * 1000:.0f} ms")
    check(TIMES["warm"] < 3.0, f"热路径 < 3s ({TIMES['warm']:.2f}s)")

    _settle_before_exit()
    host.close()
    host_en.close()
    _pump(app, 4)
    lib.close()
    shutil.rmtree(LIB_DIR, ignore_errors=True)
    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


def t_page(p: int, n: int) -> str:
    """页码标签期望文案(与页面 t() 同款)。"""
    from app.i18n import t
    return t(f"第 {p} / {n} 页", f"Page {p} / {n}")


def _settle_before_exit():
    """退出前收尾(照 verify_year_review 同名函数): 等线程池排空 → 关顶层
    窗口 → gc, 避免 QThread/顶层窗口残留导致退出码非 0。"""
    import gc
    import time as _t
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication
    QThreadPool.globalInstance().waitForDone(5000)
    gc.collect()
    a = QApplication.instance()
    if a is not None:
        t0 = _t.time()
        while _t.time() - t0 < 0.4:
            a.processEvents()
            _t.sleep(0.02)
        for w in list(a.topLevelWidgets()):
            w.close()
            w.deleteLater()
        a.processEvents()
        gc.collect()


if __name__ == "__main__":
    sys.exit(main())
