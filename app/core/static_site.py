# -*- coding: utf-8 -*-
"""静态图库站生成(静态站v2, 规格docs/执行规格-静态站v2-2026-12-02):
多页纯静态站 + 灯箱 + 年度/作品集/关于页 + 站内中英切换。

约束(设计规范 §4.1/§4.10): 纯 HTML/CSS/JS 零框架; 可拖到任意静态空间;
手机优先; 深浅跟随系统 + 手动切换; 懒加载 + 固定比例占位防 CLS;
图片档位(256全量/640代表/1280精选/1920仅Hero, Step3), 原图绝不出库。
隐私: 站点数据只到省市; 地区点位**只落在省会/省域中心**, 不含鸟点坐标
与名称; 本地路径/EXIF artist/pick_note 绝不进数据。
"""
from __future__ import annotations

import html
import json
from pathlib import Path

from ..i18n import t
from ..paths import assets_dir

# 模板目录: 打包态 assets 在 exe 旁(paths.assets_dir), 开发态=项目 assets
_TMPL = assets_dir() / "templates" / "site"

# 站点文案表(规格§七; check_i18n_static 只认 t() 调用内的中文,
# 字典字面量行尾统一 # i18n:ok)
LABELS: dict[str, tuple[str, str]] = {
    "photos": ("作品", "Photos"),                                   # i18n:ok
    "unit": ("张", "photos"),                                       # i18n:ok
    "species": ("鸟种", "Species"),                                 # i18n:ok
    "spots": ("鸟点", "Sites"),                                     # i18n:ok
    "years": ("年份", "Years"),                                     # i18n:ok
    "provinces": ("省市", "Provinces"),                             # i18n:ok
    "featured": ("精选鸟种", "Featured species"),                    # i18n:ok
    "recent": ("最近记录", "Recent"),                                # i18n:ok
    "all": ("全部", "All"),                                         # i18n:ok
    "gallery": ("鸟种图鉴", "Species"),                              # i18n:ok
    "timeline": ("时间轴", "Timeline"),                              # i18n:ok
    "regions": ("地区", "Regions"),                                  # i18n:ok
    "year": ("年度回顾", "Year in review"),                          # i18n:ok
    "collection": ("作品集", "Collections"),                         # i18n:ok
    "about": ("关于", "About"),                                      # i18n:ok
    "theme": ("切换深浅主题", "Toggle theme"),                        # i18n:ok
    "lang": ("切换语言", "Switch language"),                          # i18n:ok
    "search": ("搜索鸟种 / 拼音 / 英文名",
               "Search species / pinyin / English"),                 # i18n:ok
    "firstLast": ("首见 / 最近", "First / Last"),                    # i18n:ok
    "region": ("地区", "Region"),                                    # i18n:ok
    "sciName": ("学名", "Scientific name"),                          # i18n:ok
    "taxonomy": ("科 · 目", "Family · Order"),                       # i18n:ok
    "rarity": ("稀有度", "Rarity"),                                  # i18n:ok
    "count": ("拍摄次数", "Photos"),                                 # i18n:ok
    "works": ("作品", "Works"),                                      # i18n:ok
    "months": ("拍摄月份", "Photos by month"),                        # i18n:ok
    "groups": ("标签 · 作品集", "Tags · Collections"),                # i18n:ok
    "sort": ("排序", "Sort"),                                        # i18n:ok
    "sortBest": ("最美", "Best"),                                    # i18n:ok
    "sortMost": ("最多", "Most"),                                    # i18n:ok
    "sortNew": ("最新首见", "Recently added"),                        # i18n:ok
    "catRaptor": ("猛禽", "Raptors"),                                # i18n:ok
    "catWater": ("水鸟", "Waterbirds"),                              # i18n:ok
    "catOther": ("其他", "Others"),                                  # i18n:ok
    "more": ("显示更多", "Show more"),                                # i18n:ok
    "prevSp": ("上一鸟种", "Previous"),                               # i18n:ok
    "nextSp": ("下一鸟种", "Next"),                                   # i18n:ok
    "byDay": ("按日查看", "By day"),                                  # i18n:ok
    "newLifer": ("新", "New"),                                       # i18n:ok
    "photosYear": ("照片", "Photos"),                                # i18n:ok
    "newSpecies": ("新种", "New species"),                            # i18n:ok
    "shootDays": ("拍摄天数", "Shooting days"),                       # i18n:ok
    "best18": ("年度十八图", "Best 18"),                              # i18n:ok
    "newList": ("今年新种", "New this year"),                         # i18n:ok
    "gear": ("器材", "Gear"),                                        # i18n:ok
    "body": ("机身", "Bodies"),                                      # i18n:ok
    "lens": ("镜头", "Lenses"),                                      # i18n:ok
    "hours": ("拍摄时段", "Time of day"),                             # i18n:ok
    "copyright": ("版权", "Copyright"),                               # i18n:ok
    "owner": ("版权方", "Owner"),                                    # i18n:ok
    "credit": ("署名", "Credit"),                                    # i18n:ok
    "usage": ("使用条款", "Usage terms"),                             # i18n:ok
    "notFound": ("页面不存在", "Page not found"),                     # i18n:ok
    "backHome": ("回首页", "Back to home"),                           # i18n:ok
    "emptySpecies": ("还没有已识别的鸟种。",
                     "No identified species yet."),                   # i18n:ok
    "emptySearch": ("没有匹配的鸟种。", "No matching species."),      # i18n:ok
    "emptyMonths": ("还没有照片。", "No photos yet."),                # i18n:ok
    "emptyYear": ("这一年还没有记录。", "No records this year."),     # i18n:ok
    "emptyCollection": ("作品集不存在。", "Collection not found."),   # i18n:ok
    "emptyRegions": ("还没有带地区的照片。",
                     "No photos with a region yet."),                 # i18n:ok
    "privacy": ("仅显示省市 · 不公开精确地点",
                "Province only · exact locations hidden"),            # i18n:ok
    "privacyNote": (
        "地区鸟点只列到省级中心，不包含鸟点名称与精确坐标；"
        "原图不出库，站点只含缩略图与展示图。",
        "Sites are shown at province level only, without names or "
        "coordinates; originals stay local."),                        # i18n:ok
    "tagline": ("用镜头，记录鸟语花香", "Birds, through the lens"),   # i18n:ok
    "taglineDefault": ("用镜头，记录鸟语花香",
                       "Birds, through the lens"),                    # i18n:ok
    "generatedBy": ("由 BirdTrace 生成", "Generated by BirdTrace"),  # i18n:ok
    "description": ("用镜头记录的鸟类摄影作品集",
                    "A personal bird photography gallery"),           # i18n:ok
    "view": ("查看", "View"),                                        # i18n:ok
    "mapTitle": ("地区分布", "Regional distribution"),                # i18n:ok
}

# IUCN 文案(自 app/ui/species_page.py:25-31 原样复制; 不 import 该模块
# ——会拖进 PySide6 Widgets)
IUCN_CN = {"LC": "无危", "NT": "近危", "VU": "易危", "EN": "濒危", "CR": "极危",  # i18n:ok
           "EW": "野外灭绝", "EX": "灭绝", "DD": "数据缺乏", "NE": "未评估"}  # i18n:ok
IUCN_EN = {"LC": "Least Concern", "NT": "Near Threatened", "VU": "Vulnerable",
           "EN": "Endangered", "CR": "Critically Endangered",
           "EW": "Extinct in the Wild", "EX": "Extinct", "DD": "Data Deficient",
           "NE": "Not Evaluated"}


def _e(s) -> str:
    """Python端渲染的HTML转义(鸟种名/地区名/creator等用户数据)。"""
    return html.escape("" if s is None else str(s), quote=True)

_MON_EN = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP",
           "OCT", "NOV", "DEC"]


def _zh() -> bool:
    from .. import i18n
    return i18n.lang() != "en"


def _region_names_both(data: dict | None) -> dict:
    """站点地区名双语(规格§三.5): 临时切 i18n 语言各取一次。
    返回 {"zh": {名: zh名}, "en": {名: en名}} —— 键含构建期两种语言名,
    JS 端 L["regions_"+lang][导出名] || 导出名 即可显示目标语言。"""
    from . import regions as _regions
    from .. import i18n
    rids: set[str] = set()
    for r in (data or {}).get("regions") or []:
        if r.get("region"):
            rids.add(r["region"])
    for y in (data or {}).get("years") or []:
        for p in y.get("provinces") or []:
            if p.get("region"):
                rids.add(p["region"])
    out = {"zh": {}, "en": {}}
    old = i18n.lang()
    try:
        for rid in rids:
            i18n.set_lang("zh")
            zh = _regions.region_display(rid)
            i18n.set_lang("en")
            en = _regions.region_display(rid)
            for k in (zh, en):
                out["zh"][k] = zh
                out["en"][k] = en
    finally:
        i18n.set_lang(old)
    return out


def _labels(data: dict | None = None) -> dict:
    """模板占位与前端标签(集中一处, 保证真模板里没有硬编码文案)。
    静态站v2: 从 LABELS 字典拼当前语言单语(双语结构 Step4 才切,
    现有前端仍读扁平 L.xxx)。"""
    zh = _zh()
    d = {k: (v[0] if zh else v[1]) for k, v in LABELS.items()}
    both = _region_names_both(data)
    d["regions_zh"] = both["zh"]
    d["regions_en"] = both["en"]
    return d


# ---------------- 地图 SVG ----------------
def _simplify(pts, tol=2.0):
    """按距离抽稀(显示用; 只减点数不改形状层级)。"""
    if len(pts) <= 3:
        return pts
    out = [pts[0]]
    for p in pts[1:]:
        dx, dy = p[0] - out[-1][0], p[1] - out[-1][1]
        if dx * dx + dy * dy >= tol * tol:
            out.append(p)
    if out[-1] != pts[-1]:
        out.append(pts[-1])
    return out


def _map_svg(regions: list[dict]) -> str:
    from .yearbook import (map_box, province_centers, province_rings,
                           region_province_name)
    rid_name = region_province_name()
    centers = province_centers()
    hi = {rid_name.get(r.get("region")) for r in regions} - {None}
    parts = []
    for name, rings in province_rings():
        d = []
        for ring in rings:
            pts = _simplify(ring, 2.0)
            if len(pts) < 3:
                continue
            d.append("M" + " ".join(f"{x:.0f},{y:.0f}" for x, y in pts) + "Z")
        if not d:
            continue
        cls = ' class="hi"' if name in hi else ""
        parts.append(f'<path{cls} d="{"".join(d)}">'
                     f"<title>{_e(name)}</title></path>")
    dots = []
    for r in regions:
        c = centers.get(rid_name.get(r.get("region")))
        if not c:
            continue
        dots.append(f'<circle class="dot" cx="{c[0]:.0f}" cy="{c[1]:.0f}" '
                    f'r="7"><title>{_e(r.get("name", ""))}: {r.get("n", 0)}'
                    f"</title></circle>")
    w, h = map_box()
    return (f'<svg viewBox="0 0 {w:.0f} {h:.0f}" role="img" '
            f'aria-label="{t("地区分布", "Regional distribution")}">'
            + "".join(parts) + "".join(dots) + "</svg>")


def _region_rows(regions: list[dict]) -> str:
    if not regions:
        return ('<div class="empty">'
                + t("还没有带地区的照片。", "No photos with a region yet.")
                + "</div>")
    out = []
    for r in regions:
        nm = r.get("name") or r.get("region") or ""
        out.append(
            f'<a class="rrow" href="gallery.html?r={_e(nm)}">'
            f'<span><b>{r["n"]}</b>　{_e(nm)}</span>'
            f'<span class="sub">{t("查看", "View")} →</span></a>')
    return "".join(out)


# ---------------- 时间轴 ----------------
def _timeline_html(months: list[dict]) -> str:
    if not months:
        return ('<div class="empty">'
                + t("还没有照片记录。", "No photos yet.") + "</div>")
    out = []
    for m in reversed(months):
        ym = m["ym"]
        mm = ym[5:7]
        lab = (f"{int(mm)}" + t("月", "")).strip()
        en = _MON_EN[int(mm) - 1] if mm.isdigit() and 1 <= int(mm) <= 12 \
            else ""
        entries = []
        for p in (m.get("photos") or [])[:3]:
            href = (f'species.html?code={p["code"]}'
                    if p.get("code") else "gallery.html")
            entries.append(
                f'<a class="entry" href="{_e(href)}"><div class="ph">'
                f'<img loading="lazy" decoding="async" '
                f'src="images/{p["h"]}.256.webp" alt="{_e(p.get("cn", ""))}" '
                f'onerror="imgErr(this)"></div>'
                f'<div><b>{_e(p.get("cn", ""))}</b>'
                f'<span>{ym}</span></div></a>')
        out.append(
            f'<div class="mgroup"><div class="mlab">{mm}'
            f'<span>{en} {ym[:4]}</span>'
            f'<em>{m["n"]} {t("张", "photos")}</em></div>'
            f'<div class="entries">{"".join(entries)}</div></div>')
    return "".join(out)


# ---------------- 主页 ----------------
def _hero_img(meta: dict) -> str:
    hero = meta.get("hero")
    if hero and hero.get("h"):
        return (f'<img class="bg" src="images/{hero["h"]}.1280.webp" '
                f'alt="" fetchpriority="high" decoding="async">')
    # 无照片: 不虚构图片, 用主题渐变兜底
    return ('<div class="bg" style="background:linear-gradient(140deg,'
            '#20302c 0%,#31473f 55%,#4b6357 100%)"></div>')


def _hero_credit(meta: dict) -> str:
    hero = meta.get("hero")
    if not hero:
        return ""
    bits = [_e(x) for x in (hero.get("cn"), hero.get("date")) if x]
    return " · ".join(bits)


def _fill(tmpl: str, mapping: dict) -> str:
    out = tmpl
    for k, v in mapping.items():
        out = out.replace(k, str(v))
    return out


def _prune_missing(data: dict, have: set) -> tuple[dict, int]:
    """原图离线/视频照片从站点数据整体剔除(修破图: 数据引用了 images/ 下
    不存在的文件 → 请求落到宿主 SPA 回退页返回 HTML 而非图片)。
    have=实际落盘 256 档的 hash 集合(256 是全站引用的那一档)。
    纯函数, 单独可测; 返回(data, 被剔除引用数)。"""
    pruned = 0

    def _keep(items):
        nonlocal pruned
        out = [x for x in items if x.get("h") in have]
        pruned += len(items) - len(out)
        return out

    # 鸟种: 照片过滤→count→best顺延→空种整条删除→months重算
    species = []
    for sp in data.get("species") or []:
        photos = _keep(sp.get("photos") or [])
        if not photos:
            pruned += 1          # 该鸟种照片全部离线: 整种不上站
            continue
        sp["photos"] = photos
        sp["count"] = len(photos)
        if sp.get("best") not in have:
            sp["best"] = photos[0]["h"]
            # best 顺延后同步灯箱索引: 新 best 也有 1280 档
            pbh = data.get("photos_by_h")
            if isinstance(pbh, dict) and sp["best"] in pbh:
                pbh[sp["best"]]["big"] = 1
        ds = [p["d"] for p in photos if p.get("d")]
        if len(ds) == len(photos):
            arr = [0] * 12
            for d in ds:
                try:
                    arr[int(d[5:7]) - 1] += 1
                except (ValueError, IndexError):
                    pass
            sp["months"] = arr
        species.append(sp)
    data["species"] = species
    data.setdefault("meta", {})["species"] = len(species)

    # h→鸟种信息(补月墙用) 与 全量照片按月聚合(重算 months[].n/ns 用;
    # photos 带 d 字段时生效——旧结构无 d 时保持原值)
    h_info: dict[str, dict] = {}
    by_ym: dict[str, list] = {}
    for sp in species:
        for p in sp["photos"]:
            h_info[p["h"]] = {"h": p["h"], "cn": sp.get("cn", ""),
                              "en": sp.get("en", ""),
                              "code": sp.get("code", ""),
                              "d": p.get("d", "")}
            if p.get("d"):
                by_ym.setdefault(p["d"][:7], []).append(p)
    recalced = by_ym and sum(len(v) for v in by_ym.values()) == sum(
        len(sp["photos"]) for sp in species)

    months = []
    for m in data.get("months") or []:
        ym = m["ym"]
        wall = _keep(m.get("photos") or [])
        if recalced:
            live = by_ym.get(ym)
            if not live:
                pruned += 1      # 该月照片全部离线: 整月不上站
                continue
            if not wall:         # 月墙全离线但该月有照片: 从全量补墙
                wall = [dict(h_info[p["h"]]) for p in live[:12]]
            months.append({"ym": ym, "n": len(live),
                           "ns": len({h_info[p["h"]]["code"]
                                      for p in live
                                      if h_info[p["h"]]["code"]}),
                           "photos": wall})
        else:
            months.append({**m, "photos": wall})
    data["months"] = months
    if recalced:
        data["meta"]["photos"] = sum(len(v) for v in by_ym.values())

    # 其余照片引用过滤(v2 新键 .get 防御, 不存在即跳过)
    for key in ("days", "regions", "tags", "collections"):
        for item in data.get(key) or []:
            if isinstance(item.get("photos"), list):
                item["photos"] = _keep(item["photos"])
    data["tags"] = [x for x in (data.get("tags") or []) if x.get("photos")]
    data["collections"] = [x for x in (data.get("collections") or [])
                           if x.get("photos")]
    for y in data.get("years") or []:
        if isinstance(y.get("best18"), list):
            y["best18"] = _keep(y["best18"])
    pbh = data.get("photos_by_h")
    if isinstance(pbh, dict):
        data["photos_by_h"] = {h: v for h, v in pbh.items() if h in have}
    if data["meta"].get("hero") and data["meta"]["hero"].get("h") not in have:
        data["meta"]["hero"] = None      # 前端走渐变兜底
    return data, pruned


def build_site(lib, dest: Path) -> dict:
    """生成多页静态站。返回统计(verify 用)。"""
    from ..media import ensure_thumbnail
    data = lib.site_data()
    dest = Path(dest)
    img_dir = dest / "images"
    img_dir.mkdir(parents=True, exist_ok=True)

    # 需要上站的图片 = 鸟种照片 ∪ 月代表图 ∪ Hero
    need: set[str] = set()
    for sp in data["species"]:
        for ph in sp["photos"]:
            need.add(ph["h"])
    for m in data["months"]:
        for ph in (m.get("photos") or []):
            need.add(ph["h"])
    if data["meta"].get("hero"):
        need.add(data["meta"]["hero"]["h"])
    paths: dict[str, str | None] = {}
    for r in lib.conn.execute("SELECT path, file_hash FROM photos"):
        paths.setdefault(r["file_hash"], r["path"])
    n_thumb = n_web = 0
    have: set[str] = set()       # 256 档实际落盘的 hash(全站引用档)
    for h in sorted(need):
        src = paths.get(h)
        if not src or not Path(src).is_file():
            continue                      # 原图离线: 跳过, 不虚构
        tp = ensure_thumbnail(lib.root, src, h, 256)
        if tp:
            (img_dir / f"{h}.256.webp").write_bytes(Path(tp).read_bytes())
            n_thumb += 1
            have.add(h)
        tw = ensure_thumbnail(lib.root, src, h, 1280)
        if tw:
            (img_dir / f"{h}.1280.webp").write_bytes(Path(tw).read_bytes())
            n_web += 1

    # 修破图: 未落盘的照片从数据整体剔除, 引用与 images/ 落盘一致
    data, n_pruned = _prune_missing(data, have)

    L = _labels(data)
    m = data["meta"]
    foot = t(f"© {_e(m['creator'])} · 由 BirdTrace 生成",
             f"© {_e(m['creator'])} · Generated by BirdTrace") \
        if m.get("creator") else t(
            "由 BirdTrace 生成 · 只含缩略与展示图, 原图绝不出库",
            "Generated by BirdTrace · thumbnails only, originals stay local")

    common = {
        "__LANG__": "zh" if _zh() else "en",
        "__THEME__": L["theme"],
        "__FOOT__": foot,
        "__NAV_SPECIES__": L["gallery"],
        "__NAV_TIME__": L["timeline"],
        "__NAV_REGION__": L["regions"],
    }

    # gallery.js: 数据 + 标签(经典 script, file:// 也能用)
    (dest / "gallery.js").write_text(
        "window.G=" + json.dumps(data, ensure_ascii=False) + ";\n"
        "window.L=" + json.dumps(L, ensure_ascii=False) + ";\n",
        encoding="utf-8")
    # 原 gallery.json 保留(外部消费/调试)
    (dest / "gallery.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")
    for name in ("style.css", "app.js"):
        src = _TMPL / name
        if src.is_file():
            (dest / name).write_bytes(src.read_bytes())

    n_species = len(data["species"])
    pages = {}

    def page(name: str, extra: dict) -> str:
        src = _TMPL / name
        if not src.is_file():
            raise FileNotFoundError(t(f"缺少站点模板: {src}",
                                      f"Site template missing: {src}"))
        tmpl = src.read_text(encoding="utf-8")
        html = _fill(tmpl, {**common, **extra})
        (dest / name).write_text(html, encoding="utf-8")
        pages[name] = len(html)
        return html

    page("index.html", {
        "__TITLE__": t("BirdTrace 图库", "BirdTrace Gallery"),
        "__DESC__": L["description"],
        "__TAGLINE__": L["tagline"],
        "__HERO_IMG__": _hero_img(m),
        "__HERO_CREDIT__": _hero_credit(m),
        "__N_PHOTOS__": m["photos"],
        "__N_SPECIES__": m["species"],
        "__N_SPOTS__": m.get("spots", 0),
        "__N_YEARS__": m.get("years", 0),
        "__L_PHOTOS__": L["photos"],
        "__L_SPECIES__": L["species"],
        "__L_SPOTS__": L["spots"],
        "__L_YEARS__": L["years"],
        "__L_FEATURED__": L["featured"],
        "__L_ALL__": L["all"],
        "__L_RECENT__": L["recent"],
        "__L_TIMELINE__": L["timeline"],
    })
    page("gallery.html", {
        "__L_GALLERY__": L["gallery"],
        "__L_SEARCH__": L["search"],
        "__COUNT__": f"{n_species} {L['species']}",
    })
    page("species.html", {"__L_GALLERY__": L["gallery"]})
    page("timeline.html", {
        "__L_TIMELINE__": L["timeline"],
        "__TIMELINE__": _timeline_html(data["months"]),
        "__COUNT__": t(
            f"{m['photos']} 张 · {len(data['months'])} 个月",
            f"{m['photos']} photos · {len(data['months'])} months"),
    })
    page("regions.html", {
        "__L_REGIONS__": L["regions"],
        "__PRIVACY__": L["privacy"],
        "__L_PRIVACY_NOTE__": L["privacyNote"],
        "__MAP_SVG__": _map_svg(data["regions"]),
        "__REGION_ROWS__": _region_rows(data["regions"]),
    })

    return {"species": n_species, "photos": m["photos"],
            "thumb": n_thumb, "web": n_web, "dest": str(dest),
            "pages": len(pages), "months": len(data["months"]),
            "pruned": n_pruned,
            "excluded_species": m.get("excluded_species", 0)}
