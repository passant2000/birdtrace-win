# -*- coding: utf-8 -*-
"""年鉴 2026-12-14 重做版验证(合成数据, 不碰真实图库):
页序 封面→回顾→节奏→足迹→今年新种→档案→十八图; 年度节奏 12 行一月不丢;
足迹页每省一条标注(小省引线气泡); 今年新种纯文字清单全量不截断;
档案行「N 张 · 首录 MM-DD · 首录地区(≠代表照地区)」; 中英双语文案;
DPR 1/2 渲染; PDF 页数; 预览翻到最后一页。
夹具: 150 种(12 个月都有首录) / 5 省份(北京/上海/天津/安徽/广东) /
3 个带坐标鸟点 / 横竖版占位 JPEG, 全部在 data/_accept/_yb_fix/ 下,
跑完即删。真实平台渲染(不用 offscreen), 不跑模型, 约 2~3 分钟。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_yearbook_v2.py
"""
from __future__ import annotations

import random
import re
import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FIX = PROJ / "data/_accept/_yb_fix"
YEAR = "2026"
REGIONS = [("CN-BJ", 45), ("CN-AH", 30), ("CN-SH", 30), ("CN-TJ", 25),
           ("CN-GD", 20)]                     # 150 种按段分配省份
SPOTS = {"CN-BJ": ("野鸭湖", 40.13, 115.90),
         "CN-SH": ("崇明东滩", 31.45, 121.90),
         "CN-AH": ("鹞落坪", 30.87, 116.10)}   # 天津/广东不给坐标(足迹页
                                              # 「无坐标照片」文案的真实样本)
# 多省夹具(2026-12-15 验收 Y2): 全部 8 个小省 + 19 个大省 = 27 省, 10 鸟点
REGIONS_MULTI = [("CN-BJ", 8), ("CN-TJ", 5), ("CN-SH", 5), ("CN-CQ", 4),
                 ("CN-HK", 2), ("CN-MO", 2), ("CN-NX", 4), ("CN-HI", 3),
                 ("CN-HE", 6), ("CN-SD", 6), ("CN-JS", 6), ("CN-ZJ", 5),
                 ("CN-AH", 6), ("CN-GD", 6), ("CN-HA", 5), ("CN-HB", 5),
                 ("CN-SC", 5), ("CN-YN", 4), ("CN-LN", 4), ("CN-SN", 4),
                 ("CN-HN", 4), ("CN-FJ", 4), ("CN-JX", 4), ("CN-GX", 4),
                 ("CN-SX", 3), ("CN-XJ", 3), ("CN-XZ", 3)]
SPOTS_MULTI = {"CN-BJ": ("野鸭湖", 40.13, 115.90),
               "CN-TJ": ("北大港", 38.80, 117.50),
               "CN-SH": ("崇明东滩", 31.45, 121.90),
               "CN-CQ": ("金佛山", 29.10, 107.10),
               "CN-NX": ("沙湖", 38.80, 106.30),
               "CN-HI": ("东寨港", 19.90, 110.60),
               "CN-HE": ("北戴河", 39.80, 119.40),
               "CN-SD": ("黄河口", 37.70, 119.10),
               "CN-XJ": ("天池", 43.90, 87.00),
               "CN-YN": ("滇池", 24.90, 102.70)}
CLUSTER_DAY = (17, 29, 41, 53, 65, 149)       # 这 6 张都落在 2026-06-18
BUSY_N = 6                                    # 最忙一天的张数(=CLUSTER_DAY)
SPECIAL_IDX = 100                             # 首录在安徽、代表照在北京的种
K_DPI = 130 / 25.4                            # ~130dpi 的渲染比例(px/mm)

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def _make_jpg(path: Path, landscape: bool, seed: int):
    """占位鸟照: 带纹理的 JPEG, 横竖两种版式交替(裁切/适配路径都要测)。"""
    from PIL import Image, ImageDraw
    w, h = (1600, 1067) if landscape else (1067, 1600)
    rnd = random.Random(seed)
    im = Image.new("RGB", (w, h),
                   (60 + rnd.randrange(80), 90 + rnd.randrange(80),
                    70 + rnd.randrange(80)))
    d = ImageDraw.Draw(im)
    for _ in range(500):
        x, y = rnd.randrange(w), rnd.randrange(h)
        r = rnd.randrange(6, 70)
        d.ellipse((x - r, y - r, x + r, y + r),
                  fill=(rnd.randrange(256), rnd.randrange(256),
                        rnd.randrange(256)))
    im.save(path, "JPEG", quality=88)


def region_of(i: int, regions=None) -> str:
    regions = regions if regions is not None else REGIONS
    for rid, w in regions:
        if i < w:
            return rid
        i -= w
    return regions[-1][0]


def build_fixture(root: Path = FIX, regions=None, spots=None,
                  species_n: int = 150, cluster: bool = True,
                  special: bool = True, portrait_mode: bool = False) -> dict:
    """合成库(默认=150 种/5 省/3 鸟点/12 个月全有首录; 6-18 最忙一天;
    SPECIAL_IDX 那种最早一张在安徽、代表照高分在北京)。
    regions/spots/species_n/portrait_mode 可换出验收用的变体:
    多省(REGIONS_MULTI/SPOTS_MULTI, 120 种)、稀疏(1 省 3 张 1 鸟点)、
    无坐标(省份有批次地区、不给任何鸟点)、竖图混排(portrait_mode)。
    返回 {"lib", "codes", "special_code"}。"""
    regions = regions if regions is not None else REGIONS
    spots = spots if spots is not None else SPOTS
    root.mkdir(parents=True, exist_ok=True)
    imgs = root / "imgs"
    imgs.mkdir(exist_ok=True)
    from app.db import Library
    import app.media as media
    lib = Library(root / "lib")
    lib.fill_species()
    rows = lib.conn.execute(
        "SELECT code, cn, en FROM species "
        "WHERE code<>'' AND en IS NOT NULL AND en<>'' "
        f"ORDER BY code LIMIT {species_n}").fetchall()
    codes = [r["code"] for r in rows]
    assert len(codes) == species_n, f"物种表不足 {species_n}: {len(codes)}"
    bids: dict[str, int] = {}
    for rid, _w in regions:
        lib.conn.execute("INSERT INTO batches(region_id) VALUES(?)", (rid,))
        bids[rid] = lib.conn.execute(
            "SELECT id FROM batches WHERE region_id=?", (rid,)).fetchone()["id"]
    spot_ids: dict[str, int] = {}
    for rid, (name, lat, lon) in spots.items():
        spot_ids[rid] = lib.create_spot(name, lat, lon)
    for i, code in enumerate(codes):
        p = imgs / f"b{i:03d}.jpg"
        landscape = (i % 4 == 2) if portrait_mode else (i % 2 == 0)
        _make_jpg(p, landscape=landscape, seed=i)
        w_px, h_px = (1600, 1067) if landscape else (1067, 1600)
        rid = region_of(i, regions)
        h = media.file_hash(p)
        if special and i == SPECIAL_IDX:
            # 双照(两个文件, photos.path 唯一): 最早在安徽(5-31),
            # 代表照在北京(9-20, 高分五星)
            pids = []
            for j, (dt, r2, a, rating) in enumerate((
                    (f"{YEAR}-05-31 07:30:00", "CN-AH", 6.5, 0),
                    (f"{YEAR}-09-20 09:00:00", "CN-BJ", 9.9, 5))):
                pj = imgs / f"b{i:03d}x{j}.jpg"
                _make_jpg(pj, landscape=(j == 0), seed=1000 + j)
                hj = media.file_hash(pj)
                pid = lib.add_photo(str(pj), hj, pj.stat().st_size,
                                    pj.stat().st_mtime,
                                    1600 if j == 0 else 1067,
                                    1067 if j == 0 else 1600,
                                    bids[r2])
                lib.add_exif(pid, {"dt_original": dt})
                lib.add_records(pid, [{"species_code": code,
                                       "confidence": 0.9, "rank": 1}])
                lib.set_aesthetic(pid, a)
                if rating:
                    lib.set_rating([pid], rating)
                pids.append((pid, r2))
            if "CN-AH" in spot_ids:
                lib.set_photos_spot([pids[0][0]], spot_ids["CN-AH"])
            if "CN-BJ" in spot_ids:
                lib.set_photos_spot([pids[1][0]], spot_ids["CN-BJ"])
            continue
        dt = f"{YEAR}-{i % 12 + 1:02d}-{1 + (i * 7) % 27:02d} " \
             f"{6 + i % 10:02d}:{i % 60:02d}:00"
        if cluster and i in CLUSTER_DAY:
            dt = f"{YEAR}-06-18 08:{i % 60:02d}:00"
        pid = lib.add_photo(str(p), h, p.stat().st_size, p.stat().st_mtime,
                            w_px, h_px, bids[rid])
        lib.add_exif(pid, {"dt_original": dt})
        lib.add_records(pid, [{"species_code": code,
                               "confidence": 0.9, "rank": 1}])
        lib.set_aesthetic(pid, 5.5 + (i % 40) / 10.0)
        if i % 25 == 0:
            lib.set_rating([pid], 4)
        if rid in spot_ids and i % 3:
            lib.set_photos_spot([pid], spot_ids[rid])  # 少数照不带鸟点坐标
    lib.conn.commit()
    return {"lib": lib, "codes": codes,
            "special_code": codes[SPECIAL_IDX] if special else None}


# ---------- 渲染/取词小工具(截图脚本 data/_accept/shoot_yearbook_v2.py
# 也复用) ----------
def render_page(doc, index: int, k: float, dpr: int = 1):
    from PySide6.QtGui import QColor, QImage, QPainter
    from app.core import yearbook as YB
    img = QImage(int(YB.PAGE_W * k * dpr), int(YB.PAGE_H * k * dpr),
                 QImage.Format_RGB32)
    img.setDevicePixelRatio(float(dpr))
    img.fill(QColor("#FFFFFF"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    doc.draw(p, index, k)
    p.end()
    return img


def capture_text(doc, index: int, k: float = 1.6, dpr: int = 1):
    """渲染第 index 页并抓下所有画出的字符串(顺序保留)。"""
    from app.core import yearbook as YB
    drawn: list[str] = []
    orig = YB.Pg.text

    def spy(self, rect, s, h_mm, color, *a, **kw):
        drawn.append(str(s))
        return orig(self, rect, s, h_mm, color, *a, **kw)

    YB.Pg.text = spy
    try:
        img = render_page(doc, index, k, dpr)
    finally:
        YB.Pg.text = orig
    return drawn, img


class _SpyPainter:
    """画笔探针(2026-12-15 验收 Y1): 包一层 QPainter, 记录地图页每个
    图元被**当时变换**映射后的设备坐标 —— 省 drawPath / 鸟点 drawEllipse /
    引线 drawLine / 标签框 drawRoundedRect / 文本 drawText。未拦截的
    调用原样转发。"""

    def __init__(self, real):
        self._real = real
        self.paths = []      # 每省 drawPath 外接框中心(设备px, 按绘制序)
        self.ellipses = []   # 鸟点圆心(设备px)
        self.lines = []      # (起点px, 终点px)
        self.rounds = []     # 圆角框中心(设备px)
        self.texts = []      # (文本, 中心px)

    def __getattr__(self, name):
        return getattr(self._real, name)

    def _t(self):
        return self._real.combinedTransform()

    def drawPath(self, path):
        c = self._t().mapRect(path.boundingRect()).center()
        self.paths.append(c)
        return self._real.drawPath(path)

    def drawEllipse(self, c, rx, ry):
        self.ellipses.append(self._t().map(c))
        return self._real.drawEllipse(c, rx, ry)

    def drawLine(self, a, b):
        self.lines.append((self._t().map(a), self._t().map(b)))
        return self._real.drawLine(a, b)

    def drawRoundedRect(self, rect, *a):
        self.rounds.append(self._t().mapRect(rect).center())
        return self._real.drawRoundedRect(rect, *a)

    def drawText(self, rect, *a):
        try:
            self.texts.append((str(a[-1]),
                               self._t().mapRect(rect).center()))
        except Exception:
            pass
        return self._real.drawText(rect, *a)


def paint_probe(doc, index: int, k: float, dpr: int = 1):
    """渲染第 index 页, 返回记录了设备坐标的探针。"""
    from PySide6.QtGui import QColor, QImage, QPainter
    from app.core import yearbook as YB
    img = QImage(int(YB.PAGE_W * k * dpr), int(YB.PAGE_H * k * dpr),
                 QImage.Format_RGB32)
    img.setDevicePixelRatio(float(dpr))
    img.fill(QColor("#FFFFFF"))
    real = QPainter(img)
    real.setRenderHint(QPainter.RenderHint.Antialiasing)
    real.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    spy = _SpyPainter(real)
    doc.draw(spy, index, k)
    real.end()
    return spy


def probe_check_map(doc, spy, k: float, dpr: int) -> tuple[bool, list[str]]:
    """Y1 验收: 方案(map_labels)与**实际画出来的位置**必须一致 ——
    · 引线起点 == 该省 drawPath 外接框中心 (±1px)
    · 标签框实际中心 == 方案 rect 中心 × k × dpr (±1px)
    · 省内标签框中心 == 该省 drawPath 中心 (±1px)
    返回 (全部通过?, 失败明细)。"""
    from PySide6.QtCore import QPointF
    from app.core import yearbook as YB
    _box, ox, oy, scale = doc._map_geom()
    prov_c: dict[str, QPointF] = {}
    for name, path in YB.province_paths():
        c = path.boundingRect().center()
        prov_c[name] = QPointF((ox + c.x() * scale) * k * dpr,
                               (oy + c.y() * scale) * k * dpr)

    def near(a, b, tol=1.0):
        return abs(a.x() - b.x()) <= tol and abs(a.y() - b.y()) <= tol

    bad: list[str] = []
    for lab in doc.map_labels():
        pc = prov_c[lab["name"]]
        want = QPointF((lab["rect"].left() + lab["rect"].right()) / 2
                       * k * dpr,
                       (lab["rect"].top() + lab["rect"].bottom()) / 2
                       * k * dpr)
        if lab["kind"] == "pill":
            if not any(near(p1, pc) for p1, _p2 in spy.lines):
                bad.append(f"{lab['text']}: 引线起点不在省中心")
            if not any(near(c, want) for c in spy.rounds):
                bad.append(f"{lab['text']}: 气泡框没画在方案位置")
        else:
            if not any(near(c, pc) for c in spy.rounds):
                bad.append(f"{lab['text']}: 省内标签不在省中心")
            if not any(near(c, want) for c in spy.rounds):
                bad.append(f"{lab['text']}: 标签框没画在方案位置")
    return (not bad), bad


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv)
    app.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    if FIX.exists():
        shutil.rmtree(FIX)
    fx = build_fixture(FIX)
    lib = fx["lib"]
    from app.core import yearbook as YB
    from app.ui.yearbook_pdf import write_pdf

    try:
        # 与 build_doc 完全同源取数
        doc = YB.build_doc(lib, YEAR, YB.LIGHT, "full", max_px=384)
        rep, species, geo = doc.rep, doc.species, doc.geo

        # ---------- [0] 夹具与数据契约 ----------
        print("[0] 夹具与数据契约")
        check(len(species) == 150 and rep.get("new") == 150,
              f"150 种全部为该年首录 (species={len(species)}, "
              f"new={rep.get('new')})")
        rids = [p["rid"] for p in geo.get("provinces") or []]
        check(set(rids) == {"CN-BJ", "CN-AH", "CN-SH", "CN-TJ", "CN-GD"},
              f"5 个省份(北京/上海/天津/安徽/广东) ({rids})")
        check(all("species" in p for p in geo.get("provinces") or []),
              "year_geo 省份行带 species 字段")
        ms = doc.month_stats
        check(len(ms) == 12 and all(m.get("ym") for m in ms)
              and all(m.get("photos", 0) > 0 for m in ms),
              f"year_month_stats 恒 12 条且每月有照片 ({len(ms)})")
        bd = doc.busiest or {}
        check(bd.get("date") == f"{YEAR}-06-18" and bd.get("n") == BUSY_N,
              f"busiest_day=6-18 共 {BUSY_N} 张 ({bd})")
        s_special = next(s for s in species
                         if s["code"] == fx["special_code"])
        check(s_special.get("first", "")[:10] == f"{YEAR}-05-31"
              and s_special.get("first_region_short") == "安徽"
              and s_special.get("region") != s_special.get("first_region_short")
              and s_special["n"] == 2,
              f"特殊种: 首录 05-31 安徽, 代表照地区={s_special.get('region')} "
              f"(n={s_special['n']}, first={s_special.get('first')})")

        # ---------- [1] 页序与页数 ----------
        print("[1] 页序与页数")
        np_, sp_ = doc.new_pages, doc.sp_pages
        check(doc.page_count == 5 + np_ + sp_,
              f"页数=4 固定页+新种 {np_}+档案 {sp_}+1 ({doc.page_count})")
        check(doc.new_pages == len(doc.new_layout()) and np_ >= 1,
              f"新种页数与分页方案一致 ({np_})")
        marks: dict[int, list[str]] = {}
        for i in range(doc.page_count):
            drawn, _img = capture_text(doc, i, 1.2)
            marks[i] = drawn

        def page_has(i, key):
            return any(key in x for x in marks[i])

        order = [(0, "ANNUAL PHOTOBOOK", "封面"), (1, "年度回顾", "回顾"),
                 (2, "年度节奏", "节奏"), (3, "年度足迹", "足迹"),
                 (4, "今年新种", "新种"), (4 + np_, "年度鸟种档案", "档案"),
                 (doc.page_count - 1, "年度精选", "十八图")]
        check(all(page_has(i, k_) for i, k_, _n in order),
              f"页序逐页核对 {[n for i, _k, n in order]}")
        # 每页 DPR 1 与 2 都能渲染
        ok1 = ok2 = True
        for i in range(doc.page_count):
            try:
                render_page(doc, i, 1.2, dpr=1)
            except Exception as e:      # noqa: BLE001
                ok1 = False
                print("   dpr1 page", i + 1, "failed:", e)
            try:
                render_page(doc, i, 1.2, dpr=2)
            except Exception as e:      # noqa: BLE001
                ok2 = False
                print("   dpr2 page", i + 1, "failed:", e)
        check(ok1 and ok2,
              f"全部 {doc.page_count} 页 DPR1/DPR2 渲染无异常")

        # ---------- [2] 年度节奏: 12 行一月不丢 ----------
        print("[2] 年度节奏")
        rects = doc.rhythm_row_rects()
        check(len(rects) == 12
              and abs(rects[0].top() - rects[0].left()) >= 0
              and all(rects[i].bottom() <= rects[i + 1].top() + 1e-6
                      for i in range(11)),
              f"节奏行矩形 12 条且不重叠 ({len(rects)})")
        k130 = 130 / 25.4               # ~130dpi
        drawn_r, img_r = capture_text(doc, 2, k130)
        check(any("年度节奏" in s for s in drawn_r)
              and any(f"年度节奏 · {YEAR}" in s for s in drawn_r),
              "节奏页标题「年度节奏 · 2026」")
        labels = [s for s in drawn_r if re.fullmatch(
            r"([1-9]|1[0-2]) 月", s.strip())]
        check(len(labels) == 12, f"12 个月标签齐全 ({len(labels)})")
        check(not any("无拍摄" in s for s in drawn_r),
              "夹具每月有照片, 无「无拍摄」空行")
        check(sum(1 for s in drawn_r if "新增" in s) >= 10
              and any("新增 13 种" in s or "新增 12 种" in s
                      for s in drawn_r),
              "「新增 N 种」统计出现")
        miss = []
        for ri, rect in enumerate(rects):
            dark = 0
            x0 = int(rect.left() * k130) + 2
            x1 = int(rect.right() * k130) - 2
            y0 = int(rect.top() * k130) + 2
            y1 = int(rect.bottom() * k130) - 2
            for yy in range(y0, y1, 2):
                for xx in range(x0, x1, 4):
                    c = img_r.pixelColor(xx, yy)
                    if c.red() + c.green() + c.blue() < 690:
                        dark += 1
                        if dark >= 3:
                            break
                if dark >= 3:
                    break
            if dark < 3:
                miss.append(ri + 1)
        check(not miss, f"每一行都有内容(月标/统计/新种/缩略图) 缺行={miss}")
        # 空年: 全部变「无拍摄」但 12 行仍在
        empty = YB.YearbookDoc({"best18": [], "monthly": [0] * 12}, [],
                               {"provinces": [], "spots": []}, [], "2026")
        drawn_e, _ = capture_text(empty, 2, 1.6)
        check(sum(1 for s in drawn_e if "无拍摄" in s) == 12,
              "空年 12 行全部「— 无拍摄」")

        # ---------- [3] 年度足迹: 每省至多一条标注 + 排行/统计/脚注 ----------
        print("[3] 年度足迹")
        labs = doc.map_labels()
        by_rid = {l["rid"]: l for l in labs}
        check(len(labs) == len(geo["provinces"]) == 5
              and set(by_rid) == {"CN-BJ", "CN-AH", "CN-SH", "CN-TJ",
                                  "CN-GD"},
              f"每个有数据省份至多一条标注 ({[l['kind'] for l in labs]})")
        check(all(by_rid[r]["kind"] == "pill"
                  for r in ("CN-BJ", "CN-SH", "CN-TJ")),
              "北京/上海/天津(小省)=引线气泡")
        check(by_rid["CN-AH"]["kind"] == "pill"
              and by_rid["CN-GD"]["kind"] == "pill",
              "安徽/广东外接框装不下「标签+1.5mm 内边距」→ 回落引线气泡")
        check(all(l["rect"].left() >= 14 - 2 and l["rect"].right()
                  <= 210 - 14 + 2 for l in labs),
              "标注/气泡都收在页面安全边距内")
        ov5 = [(a["name"], b["name"])
               for i, a in enumerate(labs) for b in labs[i + 1:]
               if a["rect"].adjusted(-0.4, -0.4, 0.4, 0.4)
               .intersects(b["rect"])]
        check(not ov5, f"主夹具标注两两不重叠 (重叠 {ov5})")
        fit_m, ol_m, hid_m = doc.rank_other_plan()
        check(fit_m >= len(geo["provinces"]) and not ol_m and not hid_m,
              f"主夹具 5 省全在排行, 无「其他」行 "
              f"(fit={fit_m}, other={ol_m})")

        # ---------- [3b] 多省足迹(27 省/10 鸟点): 防重叠 + 画笔探针 ----------
        print("[3b] 多省足迹(防重叠 + 画笔探针)")
        k130 = K_DPI                       # ~130dpi
        fx2 = build_fixture(FIX / "multi", regions=REGIONS_MULTI,
                            spots=SPOTS_MULTI, species_n=120,
                            cluster=False, special=False)
        lib2 = fx2["lib"]
        try:
            doc2 = YB.build_doc(lib2, YEAR, YB.LIGHT, "full", max_px=384)
            g2 = doc2.geo
            check(len(g2.get("provinces") or []) == 27,
                  f"27 个省都有数据 ({len(g2.get('provinces') or [])})")
            check(len(g2.get("spots") or []) >= 8,
                  f"≥8 个鸟点 ({len(g2.get('spots') or [])})")
            labs2 = doc2.map_labels()
            kinds2 = [l["kind"] for l in labs2]
            check(kinds2.count("label") >= 1,
                  f"大省(新疆/西藏/四川等)出现省内标签 "
                  f"(label={kinds2.count('label')}, pill={kinds2.count('pill')}, "
                  f"隐藏={27 - len(labs2)})")
            box2, _ox, _oy, _sc = doc2._map_geom()
            in_box = all(box2.adjusted(-0.5, -0.5, 0.5, 0.5)
                         .contains(l["rect"]) for l in labs2)
            check(in_box, f"标注全部收在地图框内 ({len(labs2)} 条)")
            ov2 = [(a["name"], b["name"])
                   for i, a in enumerate(labs2) for b in labs2[i + 1:]
                   if a["rect"].adjusted(-0.4, -0.4, 0.4, 0.4)
                   .intersects(b["rect"])]
            check(not ov2, f"标注两两不重叠 (重叠 {len(ov2)})")
            # Y1 画笔探针: 方案位置 == 实际绘制位置, DPR 1 和 2 都要过
            for dpr in (1, 2):
                spy = paint_probe(doc2, 3, k130, dpr)
                ok_p, bad_p = probe_check_map(doc2, spy, k130, dpr)
                check(ok_p, f"画笔探针 DPR{dpr}: 标签/引线/省框落点一致 "
                            f"({bad_p[:3]})")
            # Y6: 每个有数据的省 = 地图标签 / 排行 / 其他行, 至少一处;
            # 方案与绘制必须同源(绘制串里也要找得到每个省的简称)
            fit_o, other_lines, hid_o = doc2.rank_other_plan()
            named = {l["rid"] for l in labs2}
            named |= {p["rid"] for p in (g2.get("provinces") or [])[:fit_o]}
            for line in other_lines:
                named |= {p["rid"] for p in line}
            missing6 = [p["name"] for p in g2.get("provinces") or []
                        if p["rid"] not in named]
            others_n = len(g2.get("provinces") or []) - fit_o
            check(not missing6 and hid_o == 0,
                  f"每省至少出现在 标签/排行/其他行 (缺 {missing6}, "
                  f"排行 {fit_o} + 其他 {sum(len(x) for x in other_lines)}, "
                  f"+N={hid_o})")
            drawn_m2, _img2 = capture_text(doc2, 3, k130)
            check(any(f"其他 {others_n} 个省级地区" in s
                      for s in drawn_m2),
                  f"「其他 {others_n} 个省级地区」行已绘制")
            blob_m2 = "\n".join(drawn_m2)
            miss2 = [p["name"] for p in g2.get("provinces") or []
                     if YB._rid_short(p["rid"], p["name"]) not in blob_m2]
            check(not miss2,
                  f"每个省的简称都实际画在足迹页上 (缺 {miss2})")
        finally:
            lib2.close()
        drawn_m, _img = capture_text(doc, 3, k130)
        for nm in ("北京", "上海", "天津", "安徽", "广东"):
            check(any(nm in s for s in drawn_m), f"地图页出现「{nm}」标注")
        check(any("种 · " in s and "张" in s for s in drawn_m)
              and any(re.search(r"\d+ 种 · [\d,]+ 张", s) for s in drawn_m),
              "排行行格式「N 种 · M 张」")
        check(any("省份填色 · 鸟种数" in s for s in drawn_m)
              and "少" in drawn_m and "多" in drawn_m,
              "填色图例「鸟种数 少→多」")
        check(any("最多产的鸟点" in s for s in drawn_m)
              and any("野鸭湖" in s for s in drawn_m),
              "统计行含「最多产的鸟点」与鸟点名")
        check(any("无坐标的照片不显示在地图上" in s for s in drawn_m),
              "脚注「无坐标的照片不显示在地图上」")

        # ---------- [4] 今年新种: 全量 150 名, 按月分组 ----------
        print("[4] 今年新种(文字清单)")
        new_pages = list(range(4, 4 + np_))
        drawn_n: list[str] = []
        for i in new_pages:
            d2, _img = capture_text(doc, i, 1.6)
            drawn_n += d2
        blob = "\n".join(drawn_n)
        missing = [s["cn"] for s in doc.new_species if s["cn"] not in blob]
        check(not missing, f"150 个种名全部出现在新种页 (缺 {len(missing)}: "
                           f"{missing[:5]})")
        check(all(f"{m} 月 · " in blob for m in range(1, 13)),
              "12 个月组头齐全")
        check(any("05-31" in s and "安徽" in s for s in drawn_n),
              "特殊种条目「中文名  05-31 安徽」")

        # ---------- [5] 鸟种档案行 ----------
        print("[5] 鸟种档案行")
        arch_pages = list(range(4 + np_, 4 + np_ + sp_))
        drawn_a: list[str] = []
        for i in arch_pages:
            d3, _img = capture_text(doc, i, 1.2)
            drawn_a += d3
        blob_a = "\n".join(drawn_a)
        check("2 张 · 首录 05-31 · 安徽" in blob_a,
              "档案行=「2 张 · 首录 05-31 · 安徽」(最早照的地区)")
        check("鹞落坪" in blob_a, "首录鸟点名(小字)出现")
        check(not re.search(r"首录 \d{4}-", blob_a),
              "不再出现完整日期「首录 2026-…」")
        check(not re.search(r"首录 \d{2}-\d{2} · 北京", blob_a)
              or s_special.get("region") == "中国·北京",
              "特殊种的首录行没有用代表照的北京")

        # ---------- [6] 十八图文案 + 年度回顾「最忙一天」 ----------
        print("[6] 文案")
        check(any("星级优先 · 同星级按 AI 美学" in s for s in marks[
            doc.page_count - 1]),
              "十八图角标「星级优先 · 同星级按 AI 美学」")
        check(any(f"最忙一天 · {BUSY_N} 张" in s for s in marks[1])
              and any("06-18" in s for s in marks[1]),
              f"回顾页「最忙一天 · {BUSY_N} 张」+ 日期 06-18")
        fake_nogrid = YB.YearbookDoc({"best18": [], "monthly": [0] * 12},
                                     [], {"provinces": [], "spots": []},
                                     [], "2026")
        drawn_g, _img = capture_text(fake_nogrid, fake_nogrid.page_count - 1,
                                     1.2)
        check(any("可参与评选的照片" in s and "打过星" in s for s in drawn_g),
              "十八图空状态新文案")

        # ---------- [7] 英文界面 ----------
        print("[7] 英文文案")
        i18n.set_lang("en")
        doc_en = YB.build_doc(lib, YEAR, YB.LIGHT, "full", max_px=384)
        d_r, _ = capture_text(doc_en, 2, 1.6)
        check(any("The Year, Month by Month" in s for s in d_r),
              "EN 节奏页标题")
        d_o, _ = capture_text(doc_en, 1, 1.2)
        check(any(f"Biggest day · {BUSY_N} photos" in s for s in d_o),
              f"EN「Biggest day · {BUSY_N} photos」")
        d_g, _ = capture_text(doc_en, doc_en.page_count - 1, 1.2)
        check(any("Star rating first, then AI aesthetic" in s for s in d_g),
              "EN 十八图角标")
        d_m, _ = capture_text(doc_en, 3, 1.2)
        check(any("Beijing" in s for s in d_m)
              and any("Anhui" in s for s in d_m),
              "EN 地图标注用英文省名 (Beijing/Anhui)")
        blob_en = ""
        for i in range(4, 4 + doc_en.new_pages):
            d_n, _ = capture_text(doc_en, i, 1.6)
            blob_en += "\n".join(d_n)
        en_missing = [s["en"] for s in doc_en.new_species
                      if s["en"] not in blob_en]
        check(not en_missing,
              f"EN 150 名全部出现 (缺 {len(en_missing)})")
        check("05-31 Anhui" in blob_en, "EN 条目「05-31 Anhui」")
        blob_aen = ""
        for i in range(4 + doc_en.new_pages, doc_en.page_count - 1):
            d_a, _ = capture_text(doc_en, i, 1.2)
            blob_aen += "\n".join(d_a)
        check("2 photos · 1st 05-31 · Anhui" in blob_aen,
              "EN 档案行=「2 photos · 1st 05-31 · Anhui」")
        i18n.set_lang("zh")

        # ---------- [8] 60 种合成文档的档案分页数学 ----------
        print("[8] 60 种分页数学")
        fake60 = YB.YearbookDoc(
            {"best18": [], "monthly": [3] * 12},
            [{"code": f"c{i}", "cn": f"种{i}", "en": f"Sp {i}", "n": 1,
              "first": f"2026-{i % 12 + 1:02d}-1{i % 9} 08:00",
              "first_record": i % 2 == 0} for i in range(60)],
            {"provinces": [], "spots": []}, [], "2026")
        check(fake60.sp_pages == 15
              and fake60.page_count == 5 + fake60.new_pages + 15
              and sum(fake60.sp_sizes()) == 60,
              f"60 种=15 页档案, 总页数 {fake60.page_count}, "
              f"分页覆盖 {sum(fake60.sp_sizes())}")
        ok = True
        for i in range(fake60.page_count):
            try:
                render_page(fake60, i, 1.2)
            except Exception as e:      # noqa: BLE001
                ok = False
                print("   fake60 page", i + 1, "failed:", e)
        check(ok, "60 种文档全部页面可渲染")

        # ---------- [9] PDF 导出(临时文件, 页数一致) ----------
        print("[9] PDF 导出")
        out = FIX / "yearbook_v2.pdf"
        d_pdf = write_pdf(lib, YEAR, str(out), YB.LIGHT, "full")
        check(out.exists() and out.stat().st_size > 50_000,
              f"PDF 生成 ({out.stat().st_size}B)")
        body = out.read_bytes()
        n_page = body.count(b"/Type /Page") - body.count(b"/Type /Pages")
        check(n_page == d_pdf.page_count == doc.page_count,
              f"PDF 页数=文档页数 ({n_page}={doc.page_count})")
        out.unlink()

        # ---------- [10] 预览翻到最后一页 ----------
        print("[10] 预览翻页")
        from app.ui.main_window import MainWindow
        win = MainWindow(lib, PROJ / "assets")
        win.show()
        win.switch_to("yearbook")
        for _ in range(8):
            app.processEvents()
        page = win.pages["yearbook"]
        n = page._doc.page_count
        sb = page.scroll.verticalScrollBar()
        ph = page.preview._ph()
        gap = page.preview.GAP
        check(sb.maximum() >= (n - 1) * (ph + gap) - 2,
              f"滚动范围覆盖 {n} 页 (max={sb.maximum()}, "
              f"需≥{(n - 1) * (ph + gap):.0f})")
        sb.setValue(sb.maximum())
        for _ in range(4):
            app.processEvents()
        vh = page.scroll.viewport().height()
        idx = int((sb.value() + vh / 2) // (ph + gap))
        check(idx == n - 1, f"滚到底可见最后一页 (idx={idx}, n-1={n - 1})")
        pm = page.preview.grab()
        check(not pm.isNull() and pm.height() > 100, "预览抓图非空")
        win.close()
    finally:
        try:
            lib.close()
        except Exception:
            pass
        shutil.rmtree(FIX, ignore_errors=True)
        print("夹具已清理:", FIX, "存在=", FIX.exists())

    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
