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
import time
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
    "home": ("首页", "Home"),                                        # i18n:ok
    "eyFeatured": ("FEATURED SPECIES", "SPECIES"),                   # i18n:ok
    "eyRecent": ("RECENT", "RECENT"),                                # i18n:ok
    "eyGallery": ("SPECIES GALLERY", "SPECIES"),                     # i18n:ok
    "eyTimeline": ("TIMELINE", "TIMELINE"),                          # i18n:ok
    "eyRegions": ("REGIONS", "REGIONS"),                             # i18n:ok
    "eyYear": ("YEAR IN REVIEW", "YEAR IN REVIEW"),                  # i18n:ok
    "eyCollection": ("COLLECTIONS", "COLLECTIONS"),                  # i18n:ok
    "eyAbout": ("ABOUT", "ABOUT"),                                   # i18n:ok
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


def _labels_flat(data: dict | None = None) -> dict:
    """构建期文案(当前App语言单语; 页面占位符/nav/tabbar 用)。"""
    zh = _zh()
    d = {k: (v[0] if zh else v[1]) for k, v in LABELS.items()}
    both = _region_names_both(data)
    d["regions_zh"] = both["zh"]
    d["regions_en"] = both["en"]
    return d


def _labels_both(data: dict | None = None) -> dict:
    """前端双语标签(gallery.js 的 window.L; app.js 按访客语言取
    T=L[lang], 地区名读顶层 regions_zh/regions_en[显示名])。"""
    zh_d = {k: v[0] for k, v in LABELS.items()}
    en_d = {k: v[1] for k, v in LABELS.items()}
    both = _region_names_both(data)
    return {"zh": zh_d, "en": en_d,
            "regions_zh": both["zh"], "regions_en": both["en"]}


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
    """省界 SVG(可点): 有数据的省包 <a href=gallery?r=名>; 点位落省中心。"""
    from urllib.parse import quote
    from .yearbook import (map_box, province_centers, province_rings,
                           region_province_name)
    rid_name = region_province_name()
    centers = province_centers()
    hi_url: dict[str, str] = {}
    for r in regions:
        pn = rid_name.get(r.get("region"))
        nm = r.get("name") or ""
        if pn:
            hi_url[pn] = f"gallery.html?r={quote(nm)}"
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
        path = f'<path d="{"".join(d)}"><title>{_e(name)}</title></path>'
        if name in hi_url:
            path = f'<a href="{_e(hi_url[name])}">' \
                   f'<path class="hi" d="{"".join(d)}">' \
                   f"<title>{_e(name)}</title></path></a>"
        else:
            path = f'<path d="{"".join(d)}"><title>{_e(name)}</title></path>'
        parts.append(path)
    dots = []
    for r in regions:
        c = centers.get(rid_name.get(r.get("region")))
        if not c:
            continue
        nm = _e(r.get("name") or "")
        url = hi_url.get(rid_name.get(r.get("region")), "")
        dot = (f'<circle class="dot" cx="{c[0]:.0f}" cy="{c[1]:.0f}" r="7">'
               f"<title>{nm}: {r.get('n', 0)}</title></circle>")
        if url:
            dot = f'<a href="{_e(url)}">{dot}</a>'
        dots.append(dot)
    w, h = map_box()
    return (f'<svg viewBox="0 0 {w:.0f} {h:.0f}" role="img" '
            f'aria-label="{_e(t("地区分布", "Regional distribution"))}">'
            + "".join(parts) + "".join(dots) + "</svg>")


def _region_rows(data: dict, L: dict) -> str:
    """地区行(构建期): 主链接 + 鸟种数 + 该省前8鸟种代表照墙。"""
    regions = data.get("regions") or []
    if not regions:
        return f'<div class="empty">{_e(L["emptyRegions"])}</div>'
    best_by_code = {s["code"]: s for s in data.get("species") or []}
    out = []
    for r in regions:
        nm = r.get("name") or r.get("region") or ""
        wall = []
        for p in (r.get("photos") or [])[:8]:
            sp = best_by_code.get(p.get("code"))
            if not sp:
                continue
            wall.append(
                f'<a href="species.html?code={_e(sp["code"])}" '
                f'title="{_e(sp["cn"])}"><img loading="lazy" '
                f'decoding="async" src="images/{p["h"]}.256.webp" '
                f'alt="{_e(sp["cn"])}" onerror="imgErr(this)"></a>')
        wall_html = (f'<span class="rwall">{"".join(wall)}</span>'
                     if wall else "")
        ns = r.get("ns")
        ns_txt = (f' · {ns} {L["species"]}' if ns else "")
        out.append(
            f'<div class="rrow">'
            f'<a class="rmain" href="gallery.html?r={_e(nm)}">'
            f'<b>{r["n"]}</b><span class="rn">{_e(nm)}</span>'
            f'<span class="rcount">{_e(ns_txt.lstrip(" · "))}</span>'
            f'<span class="sub">{_e(L["view"])} →</span></a>'
            f'{wall_html}</div>')
    return "".join(out)


# ---------------- 时间轴(构建期: 年→月→日) ----------------
def _timeline_html(data: dict, L: dict) -> str:
    months = data.get("months") or []
    if not months:
        return f'<div class="empty">{_e(L["emptyMonths"])}</div>'
    day_by_ym: dict[str, list[dict]] = {}
    for d in data.get("days") or []:
        day_by_ym.setdefault(d["d"][:7], []).append(d)
    by_year: dict[str, list[dict]] = {}
    for m in months:
        by_year.setdefault(m["ym"][:4], []).append(m)
    out = []
    for y in sorted(by_year, reverse=True):
        out.append(f'<section class="yearblk"><h2 class="yearh">{_e(y)}</h2>')
        for m in sorted(by_year[y], key=lambda x: -int(x["ym"][5:7])):
            ym = m["ym"]
            mm = ym[5:7]
            en = _MON_EN[int(mm) - 1] if mm.isdigit() and 1 <= int(mm) <= 12 \
                else ""
            ns = m.get("ns")
            ns_txt = (f' · {ns} {L["species"]}' if ns else "")
            wall = []
            for p in (m.get("photos") or [])[:12]:
                wall.append(
                    f'<button class="ph" data-h="{_e(p["h"])}">'
                    f'<img loading="lazy" decoding="async" '
                    f'src="images/{p["h"]}.256.webp" alt="{_e(p.get("cn"))}" '
                    f'onerror="imgErr(this)"></button>')
            day_rows = []
            for d in day_by_ym.get(ym) or []:
                sp_txt = "、".join(x["cn"] for x in (d.get("sp") or [])[:6])
                thumbs = "".join(
                    f'<button class="ph" data-h="{_e(p["h"])}">'
                    f'<img loading="lazy" decoding="async" '
                    f'src="images/{p["h"]}.256.webp" alt="{_e(p.get("cn"))}" '
                    f'onerror="imgErr(this)"></button>'
                    for p in (d.get("photos") or [])[:4])
                day_rows.append(
                    f'<div class="day"><b>{_e(d["d"][5:])}</b>'
                    f'<span>{_e(sp_txt)}</span><em>{d["n"]} '
                    f'{_e(L["unit"])}</em>'
                    f'<div class="dthumbs">{thumbs}</div></div>')
            days_html = ""
            if day_rows:
                days_html = (f'<details class="days"><summary>'
                             f'{_e(L["byDay"])}</summary>'
                             f'{"".join(day_rows)}</details>')
            out.append(
                f'<div class="mgroup" id="m-{ym}">'
                f'<a class="mlab" href="#m-{ym}">{int(mm)}{_e(t("月", ""))}'
                f'<span>{en} {ym[:4]}</span>'
                f'<em>{m["n"]} {_e(L["unit"])}{_e(ns_txt)}</em></a>'
                f'<div class="entries"><div class="mwall">{"".join(wall)}'
                f"</div>{days_html}</div></div>")
        out.append("</section>")
    return "".join(out)


# ---------------- 首页(构建期渲染, 爬虫可见) ----------------
def _card_html(sp: dict, unit: str) -> str:
    """鸟种卡(与 app.js card() 输出一致; 代表照带 640 srcset)。"""
    regs = sp.get("regions") or []
    sub = f'{sp["count"]} {_e(unit)}'
    if regs:
        extra = f'+{len(regs) - 1}' if len(regs) > 1 else ""
        sub += f' · {_e(regs[0])}{_e(extra)}'
    b = sp.get("best") or ""
    return (f'<a class="card" href="species.html?code={_e(sp["code"])}">'
            f'<div class="ph"><img loading="lazy" decoding="async" '
            f'src="images/{b}.256.webp" '
            f'srcset="images/{b}.256.webp 256w, images/{b}.640.webp 640w" '
            f'sizes="(max-width:767px) 50vw, (max-width:1023px) 33vw, 240px" '
            f'alt="{_e(sp["cn"])}" onerror="imgErr(this)"></div>'
            f'<div class="cap"><div class="cn">{_e(sp["cn"])}</div>'
            + (f'<div class="en">{_e(sp["en"])}</div>' if sp.get("en")
               else "")
            + f'<div class="n">{sub}</div></div></a>')


def _stats_html(m: dict, L: dict) -> str:
    cells = [("photos", m["photos"]), ("species", m["species"]),
             ("spots", m["spots"])]
    fourth = (("years", m["years"]) if m.get("years", 0) != 1
              else ("provinces", m.get("provinces", 0)))
    cells.append(fourth)
    return "".join(f'<div><b>{v}</b>'
                   f'<label data-i18n="{k}">{_e(L[k])}</label></div>'
                   for k, v in cells)


def _year_brief_html(y0: dict | None, L: dict) -> str:
    if not y0:
        return ""
    nums = [("photosYear", y0["photos"]), ("species", y0["species"]),
            ("newSpecies", y0["new"]), ("shootDays", y0["days"])]
    cells = "".join(f'<div><b>{v}</b>'
                    f'<label data-i18n="{k}">{_e(L[k])}</label></div>'
                    for k, v in nums)
    imgs = "".join(
        f'<button class="ph" data-h="{_e(b["h"])}" title="{_e(b["cn"])}">'
        f'<img loading="lazy" decoding="async" '
        f'src="images/{b["h"]}.256.webp" alt="{_e(b["cn"])}" '
        f'onerror="imgErr(this)"></button>'
        for b in (y0.get("best18") or [])[:18] if b.get("h"))
    return (f'<section class="block"><div class="wrap">'
            f'<div class="head"><div><h2 data-i18n="year">{_e(L["year"])}'
            f' {y0["y"]}</h2><div class="en" data-i18n="eyYear">'
            f'{_e(L["eyYear"])}</div></div>'
            f'<a class="more" href="year.html?y={y0["y"]}">'
            f'{_e(L["year"])} →</a></div>'
            f'<div class="ystats">{cells}</div>'
            f'<div class="ybscroll">{imgs}</div></div></section>')


def _recent_html(months: list, L: dict) -> str:
    out = []
    for m in list(reversed(months))[:3]:
        ym = m["ym"]
        thumbs = "".join(
            f'<div class="ph">{phImg(p["h"], 256, p.get("cn") or ym)}'
            f"</div>" for p in (m.get("photos") or [])[:6])
        ns = m.get("ns")
        ns_txt = (f' · {ns} {L["species"]}' if ns else "")
        out.append(
            f'<a class="rentry" href="timeline.html#m-{ym}">'
            f'<div class="rthumbs">{thumbs}</div>'
            f'<div class="rinfo"><b data-i18n="month_{ym}">{int(ym[5:7])}'
            f'{_e(t("月", ""))}</b>'
            f'<span>{m["n"]} {_e(L["unit"])}{_e(ns_txt)}</span></div></a>')
    return "".join(out)


def _about_html(about: dict, creator: str, site_title: str, L: dict) -> str:
    bio = (about.get("bio") or "").strip()
    bio_html = "".join(f"<p>{_e(x)}</p>"
                       for x in bio.splitlines() if x.strip()) \
        if bio else ""
    head = f'<h3 class="ab-name">{_e(site_title)}</h3>'
    gear = about.get("gear") or {}
    cols = []
    for key, lab_key in (("body", "body"), ("lens", "lens")):
        rows = gear.get(key) or []
        mx = max((r["n"] for r in rows), default=1) or 1
        bars = "".join(
            f'<div class="gbar"><span class="gname">{_e(r["name"])}</span>'
            f'<span class="gtrack"><i style="width:'
            f'{max(4, round(r["n"] / mx * 100))}%"></i></span>'
            f'<span class="gn">{r["n"]}</span></div>' for r in rows[:8])
        cols.append(f'<div class="gcol"><div class="ct" data-i18n="{lab_key}">'
                    f'{_e(L[lab_key])}</div>{bars}</div>')
    gear_html = (f'<div class="ab-sec"><div class="ct" data-i18n="gear">'
                 f'{_e(L["gear"])}</div>'
                 f'<div class="gcols">{"".join(cols)}</div></div>'
                 if any(cols) else "")
    hrs = about.get("hours") or []
    if any(hrs):
        mx = max(hrs) or 1
        bars = "".join(
            f'<i style="height:{max(3, round(v / mx * 78))}px" '
            f'title="{i}h {v}"></i>' for i, v in enumerate(hrs))  # i18n:ok
        ruler = "".join(f"<span>{h}</span>" if h % 3 == 0 else "<span></span>"
                        for h in range(24))
        hours_html = (f'<div class="ab-sec"><div class="ct" '
                      f'data-i18n="hours">{_e(L["hours"])}</div>'
                      f'<div class="hbars">{bars}</div>'
                      f'<div class="hruler">{ruler}</div></div>')
    else:
        hours_html = ""
    cp = about.get("copyright") or {}
    rows = []
    for key, lab in (("creator", "credit"), ("copyright_owner", "owner"),
                     ("copyright_notice", "copyright"),
                     ("credit_line", "credit"), ("rights_usage_terms",
                                                 "usage")):
        v = (cp.get(key) or "").strip()
        if v:
            rows.append(f'<div class="cprow"><span data-i18n="{lab}">'
                        f'{_e(L[lab])}</span><b>{_e(v)}</b></div>')
    cp_html = (f'<div class="ab-sec cp"><div class="ct" '
               f'data-i18n="copyright">{_e(L["copyright"])}</div>'
               f'{"".join(rows)}</div>' if rows else "")
    return (f'{head}{bio_html}{gear_html}{hours_html}{cp_html}')


# ---------------- 页面骨架(_shell) / SEO(_head) ----------------
_TAB_ICONS = {
    "index": ('<svg viewBox="0 0 24 24"><path d="M3 11l9-8 9 8"/>'
              '<path d="M5 10v10h14V10"/></svg>'),
    "gallery": ('<svg viewBox="0 0 24 24"><rect x="3" y="3" width="7" '
                'height="7"/><rect x="14" y="3" width="7" height="7"/>'
                '<rect x="3" y="14" width="7" height="7"/><rect x="14" '
                'y="14" width="7" height="7"/></svg>'),
    "timeline": ('<svg viewBox="0 0 24 24"><path d="M12 3v18"/>'
                 '<circle cx="12" cy="7" r="2"/><circle cx="12" cy="15" '
                 'r="2"/></svg>'),
    "regions": ('<svg viewBox="0 0 24 24"><path d="M12 21s-7-5.5-7-11'
                'a7 7 0 0 1 14 0c0 5.5-7 11-7 11z"/>'
                '<circle cx="12" cy="10" r="2.5"/></svg>'),
}


def _nav_html(on: str, L: dict, lang: str = "zh") -> str:
    items = [("gallery", "gallery.html"), ("timeline", "timeline.html"),
             ("regions", "regions.html"), ("year", "year.html"),
             ("about", "about.html")]
    links = "".join(
        f'<a href="{u}"{" class=\"on\"" if k == on else ""} '
        f'data-i18n="{k}">{_e(L[k])}</a>' for k, u in items)
    lang_btn = "EN" if lang != "en" else "中"  # i18n:ok
    return (f'<header class="nav"><a class="logo" href="index.html">'
            f'<span class="bird">◈</span>BirdTrace</a>'
            f'<nav class="links">{links}</nav><span class="sp"></span>'
            f'<button id="lang" class="icon" title="{_e(L["lang"])}" '
            f'aria-label="{_e(L["lang"])}">{lang_btn}</button>'
            f'<button id="theme" class="icon" title="{_e(L["theme"])}" '
            f'aria-label="{_e(L["theme"])}">☾</button></header>')


def _tabbar_html(on: str, L: dict) -> str:
    items = [("index", "index.html", "home"), ("gallery", "gallery.html",
                                               "gallery"),
             ("timeline", "timeline.html", "timeline"),
             ("regions", "regions.html", "regions")]
    links = "".join(
        f'<a href="{u}"{" class=\"on\"" if k == on else ""}>'
        f'{_TAB_ICONS[k]}<span data-i18n="{lab}">{_e(L[lab])}</span></a>'
        for k, u, lab in items)
    return f'<nav class="tabbar">{links}</nav>'


def _head(title: str, desc: str, path: str, site_url: str,
          og_image: str) -> str:
    url = f"{site_url}/{path}"
    og = f"{site_url}/{og_image}" if og_image else ""
    return (
        f'<meta name="description" content="{_e(desc)}">\n'
        f'<link rel="canonical" href="{_e(url)}">\n'
        f'<meta property="og:title" content="{_e(title)}">\n'
        f'<meta property="og:description" content="{_e(desc)}">\n'
        f'<meta property="og:image" content="{_e(og)}">\n'
        f'<meta property="og:url" content="{_e(url)}">\n'
        f'<meta property="og:type" content="website">\n'
        f'<meta name="twitter:card" content="summary_large_image">\n'
        f'<meta name="theme-color" media="(prefers-color-scheme: light)" '
        f'content="#F7F8FA">\n'
        f'<meta name="theme-color" media="(prefers-color-scheme: dark)" '
        f'content="#111820">\n'
        f'<link rel="icon" href="favicon-32.png" sizes="32x32">\n'
        f'<link rel="apple-touch-icon" href="favicon-180.png">')


def _shell(body: str, on: str, title: str, desc: str, path: str,
           site_url: str, og_image: str, foot: str, lang: str,
           L: dict) -> str:
    tmpl = (_TMPL / "_shell.html").read_text(encoding="utf-8")
    return _fill(tmpl, {
        "__LANG__": lang,
        "__PAGE_TITLE__": _e(title),
        "__HEAD_EXTRA__": _head(title, desc, path, site_url, og_image),
        "__NAV__": _nav_html(on, L, lang),
        "__TABBAR__": _tabbar_html(on, L),
        "__BODY__": body,
        "__FOOT__": foot,
    })


def _fill(tmpl: str, mapping: dict) -> str:
    out = tmpl
    for k, v in mapping.items():
        out = out.replace(k, str(v))
    return out


def _hero_img(meta: dict, xl_ok: bool = False) -> str:
    """Hero 大图(Step3: srcset 1280/1920 + 焦点 object-position)。"""
    hero = meta.get("hero")
    if hero and hero.get("h"):
        srcset = (f'srcset="images/{hero["h"]}.1280.webp 1280w, '
                  f'images/{hero["h"]}.1920.webp 1920w" sizes="100vw"'
                  if xl_ok else "")
        fx, fy = hero.get("fx"), hero.get("fy")
        hx = round(fx * 100) if isinstance(fx, (int, float)) else 62
        hy = round(fy * 100) if isinstance(fy, (int, float)) else 50
        return (f'<img class="bg" src="images/{hero["h"]}.1280.webp" '
                f'{srcset} alt="" fetchpriority="high" decoding="async" '
                f'style="object-position:{hx}% {hy}%">')
    # 无照片: 不虚构图片, 用主题渐变兜底
    return ('<div class="bg" style="background:linear-gradient(140deg,'
            '#20302c 0%,#31473f 55%,#4b6357 100%)"></div>')


def phImg(h, size, alt, cls=""):
    """Python端图片标签(构建期渲染用; 与 app.js phImg 同款)。"""
    return (f'<img {f"class=\"{cls}\" " if cls else ""}'
            f'loading="lazy" decoding="async" '
            f'src="images/{h}.{size}.webp" alt="{_e(alt)}" '
            f'onerror="imgErr(this)">')


def _hero_credit(meta: dict) -> str:
    hero = meta.get("hero")
    if not hero:
        return ""
    bits = [_e(x) for x in (hero.get("cn"), hero.get("date")) if x]
    return " · ".join(bits)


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
    """生成多页静态站(静态站v2)。返回统计(verify 用)。"""
    from urllib.parse import quote
    from ..media import ensure_thumbnail
    data = lib.site_data()
    dest = Path(dest)
    img_dir = dest / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    # 年度页小地图(构建期预渲染 SVG 字符串, JS 切年份注入)
    for y in data.get("years") or []:
        y["map"] = _map_svg(y.get("provinces") or [])

    # ---- 站点设置(Step5 才有设置界面; get_setting 空默认即可用) ----
    site_url = ((lib.get_setting("site_url", "") or "").strip()
                .rstrip("/") or "https://birdtrace.pages.dev")
    hero = data["meta"].get("hero")
    hero_h = (hero or {}).get("h") or ""

    # ---- 引用集合: 256 全量 ----
    need: set[str] = {data["meta"]["hero"]["h"]} if hero else set()
    for sp in data["species"]:
        need |= {p["h"] for p in sp["photos"]}
    for m in data["months"]:
        need |= {p["h"] for p in m.get("photos") or []}
    for d in data.get("days") or []:
        need |= {p["h"] for p in d.get("photos") or []}
    for key in ("tags", "collections", "regions"):
        for it in data.get(key) or []:
            need |= {p["h"] for p in it.get("photos") or []}
    for y in data.get("years") or []:
        need |= {b["h"] for b in y.get("best18") or [] if b.get("h")}

    # ---- 档位(规格§四): 640=best∪月墙∪best18∪封面; 1280=精选; 1920=Hero ----
    bests = {sp["best"] for sp in data["species"]}
    mid: set[str] = set(bests)
    for m in data["months"]:
        mid |= {p["h"] for p in m.get("photos") or []}
    for y in data.get("years") or []:
        mid |= {b["h"] for b in y.get("best18") or [] if b.get("h")}
    for c in data.get("collections") or []:
        if c.get("cover"):
            mid.add(c["cover"])
    big: set[str] = {p["h"] for sp in data["species"] for p in sp["photos"]
                     if p.get("r", 0) >= 4 or p.get("k") == 1}
    big |= set(bests)
    for y in data.get("years") or []:
        big |= {b["h"] for b in y.get("best18") or [] if b.get("h")}
    if hero:
        big.add(hero_h)

    paths: dict[str, str | None] = {}
    for r in lib.conn.execute("SELECT path, file_hash FROM photos"):
        paths.setdefault(r["file_hash"], r["path"])
    n_thumb = n_mid = n_web = n_xl = 0
    have: set[str] = set()       # 256 档实际落盘(全站引用档)
    have640: set[str] = set()
    have1280: set[str] = set()
    for h in sorted(need):
        src = paths.get(h)
        if not src or not Path(src).is_file():
            continue                      # 原图离线: 跳过, 不虚构
        tp = ensure_thumbnail(lib.root, src, h, 256)
        if tp:
            (img_dir / f"{h}.256.webp").write_bytes(Path(tp).read_bytes())
            n_thumb += 1
            have.add(h)
        else:
            continue                      # 无 256 = 无引用(策略§四)
        if h in mid:
            t6 = ensure_thumbnail(lib.root, src, h, 640)
            if t6:
                (img_dir / f"{h}.640.webp").write_bytes(Path(t6).read_bytes())
                n_mid += 1
                have640.add(h)
        if h in big:
            tw = ensure_thumbnail(lib.root, src, h, 1280)
            if tw:
                (img_dir / f"{h}.1280.webp").write_bytes(
                    Path(tw).read_bytes())
                n_web += 1
                have1280.add(h)
    if hero_h and hero_h in have:
        tx = ensure_thumbnail(lib.root, paths[hero_h], hero_h, 1920)
        if tx:
            (img_dir / f"{hero_h}.1920.webp").write_bytes(
                Path(tx).read_bytes())
            n_xl += 1

    # 修破图: 未落盘的照片从数据整体剔除, 引用与 images/ 落盘一致
    data, n_pruned = _prune_missing(data, have)
    # big 标志按实际落盘收敛(灯箱取图依据)
    pbh = data.get("photos_by_h")
    if isinstance(pbh, dict):
        for h, v in pbh.items():
            v["big"] = 1 if h in have1280 else 0
    m = data["meta"]
    n_species = len(data["species"])

    Lf = _labels_flat(data)          # 构建期文案(当前语言)
    L = _labels_both(data)           # window.L 双语(app.js 用)
    lang = "zh" if _zh() else "en"
    site_title = m.get("site_title") or m.get("creator") or "BirdTrace"
    tagline = m.get("tagline") or Lf["taglineDefault"]
    foot_bits = [_e(m["creator"]), _e(site_title),
                 _e(Lf["generatedBy"])]
    foot = " · ".join(x for x in foot_bits if x)
    cp_notice = (data.get("about", {}).get("copyright", {})
                 .get("copyright_notice") or "").strip()
    if cp_notice:
        foot += f"<br><span class='cp-note'>{_e(cp_notice)}</span>"
    og_default = f"images/{hero_h}.1280.webp" if hero_h else ""

    # gallery.js: 数据 + 双语标签(经典 script, file:// 也能用)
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

    pages = {}

    def page(name: str, on: str, body: str, title: str, desc: str,
             og: str | None = None):
        html = _shell(body=body, on=on, title=title, desc=desc, path=name,
                      site_url=site_url,
                      og_image=og or og_default, foot=foot, lang=lang, L=Lf)
        (dest / name).write_text(html, encoding="utf-8")
        pages[name] = len(html)
        return html

    # ---- 首页(构建期渲染精选/统计/年度速览/最近, 爬虫可见) ----
    # 策展排序(拍板#4): curated 优先, 次键=现有顺序(aesthetic×confidence)——
    # site_data 已按最美排序, Python 稳定排序保序
    feat = sorted(data["species"], key=lambda s: -s.get("curated", 0))
    feat_html = "".join(_card_html(s, Lf["unit"]) for s in feat[:12])
    idx_body = (
        '<main>'
        f'<div class="hero" style="--hx:{_hero_pos(m)[0]}%;'
        f'--hy:{_hero_pos(m)[1]}%">{_hero_img(m, n_xl > 0)}'
        '<div class="scrim"></div>'
        f'<div class="txt"><h1>{_e(site_title)}</h1>'
        f'<div class="tag" data-i18n="tagline">{_e(tagline)}</div>'
        f'<div class="stats">{_stats_html(m, Lf)}</div></div>'
        '<div class="scroll">⌄</div>'
        f'<div class="credit">{_hero_credit(m)}</div></div>'
        '<section class="block"><div class="wrap">'
        f'<div class="head"><div><h2 data-i18n="featured">{_e(Lf["featured"])}</h2>'
        f'<div class="en" data-i18n="eyFeatured">{_e(Lf["eyFeatured"])}</div></div>'
        f'<a class="more" href="gallery.html" data-i18n="all">{_e(Lf["all"])} →</a></div>'
        f'<div class="grid" id="featured">{feat_html}</div></div></section>'
        + _year_brief_html((data.get("years") or [None])[0], Lf)
        + '<section class="block"><div class="wrap">'
        f'<div class="head"><div><h2 data-i18n="recent">{_e(Lf["recent"])}</h2>'
        f'<div class="en" data-i18n="eyRecent">{_e(Lf["eyRecent"])}</div></div>'
        f'<a class="more" href="timeline.html" data-i18n="timeline">{_e(Lf["timeline"])} →</a></div>'
        f'<div id="recent" class="recent">{_recent_html(data["months"], Lf)}</div>'
        '</div></section></main>')
    page("index.html", "index", idx_body,
         t(f"{site_title} · BirdTrace", f"{site_title} · BirdTrace"),
         Lf["description"])

    # ---- 图鉴(JS 渲染筛选; 胶囊行构建期出壳) ----
    gal_body = (
        '<main class="wrap"><section class="block">'
        f'<div class="head"><div><h2 data-i18n="gallery">{_e(Lf["gallery"])}</h2>'
        f'<div class="en" data-i18n="eyGallery">{_e(Lf["eyGallery"])}</div></div>'
        f'<div class="count" id="count">{n_species} {_e(Lf["species"])}</div></div>'
        '<div class="chips" id="chips"></div>'
        '<div class="chips" id="ychips"></div>'
        '<div class="chips" id="cchips"></div>'
        '<div class="chips" id="gchips"></div>'
        f'<div class="chips"><input class="search" id="q" type="search" '
        f'placeholder="{_e(Lf["search"])}" aria-label="{_e(Lf["search"])}">'
        f'<select id="sort" class="chip" aria-label="{_e(Lf["sort"])}">'
        f'<option value="best">{_e(Lf["sortBest"])}</option>'
        f'<option value="most">{_e(Lf["sortMost"])}</option>'
        f'<option value="new">{_e(Lf["sortNew"])}</option>'
        f'</select></div><div class="grid" id="grid"></div>'
        '</section></main>')
    page("gallery.html", "gallery", gal_body,
         f"{Lf['gallery']} · BirdTrace", Lf["description"])

    page("species.html", "gallery",
         '<main class="wrap" id="detail"></main>',
         f"{Lf['gallery']} · BirdTrace", Lf["description"])

    # ---- 时间轴(构建期: 年→月→日) ----
    tml_body = (
        '<main class="wrap"><section class="block">'
        f'<div class="head"><div><h2 data-i18n="timeline">{_e(Lf["timeline"])}</h2>'
        f'<div class="en" data-i18n="eyTimeline">{_e(Lf["eyTimeline"])}</div></div>'
        f'<div class="count">{m["photos"]} {_e(Lf["unit"])} · '
        f'{len(data["months"])} {_e(Lf["months"])}</div></div>'
        f'{_timeline_html(data, Lf)}</section></main>')
    page("timeline.html", "timeline", tml_body,
         f"{Lf['timeline']} · BirdTrace", Lf["description"])

    # ---- 地区(构建期) ----
    rgn_body = (
        '<main class="wrap"><section class="block">'
        f'<div class="head"><div><h2 data-i18n="regions">{_e(Lf["regions"])}</h2>'
        f'<div class="en" data-i18n="eyRegions">{_e(Lf["eyRegions"])}</div></div>'
        f'<div class="count" data-i18n="privacy">{_e(Lf["privacy"])}</div></div>'
        f'<div class="region"><div class="mapbox">{_map_svg(data["regions"])}</div>'
        f'<div class="rlist">{_region_rows(data, Lf)}</div></div>'
        f'<div class="note" data-i18n="privacyNote">{_e(Lf["privacyNote"])}</div>'
        '</section></main>')
    page("regions.html", "regions", rgn_body,
         f"{Lf['regions']} · BirdTrace", Lf["privacyNote"])

    # ---- 年度回顾(JS 按 ?y= 切换) ----
    ychips = "".join(f'<a class="chip" href="year.html?y={_e(y["y"])}">'
                     f'{_e(y["y"])}</a>' for y in data.get("years") or [])
    yb_body = (
        '<main class="wrap"><section class="block">'
        f'<div class="head"><div><h2 data-i18n="year">{_e(Lf["year"])}</h2>'
        f'<div class="en" data-i18n="eyYear">{_e(Lf["eyYear"])}</div></div>'
        f'<div class="chips" id="ychips">{ychips}</div></div>'
        f'<div id="ybody"></div></section></main>')
    page("year.html", "regions", yb_body,
         f"{Lf['year']} · BirdTrace", Lf["description"])

    # ---- 作品集(JS 按 ?c= 切换) ----
    col_body = (
        '<main class="wrap"><section class="block">'
        f'<div class="head"><div><h2 data-i18n="collection">{_e(Lf["collection"])}</h2>'
        f'<div class="en" data-i18n="eyCollection">{_e(Lf["eyCollection"])}</div></div>'
        f'</div><div id="cbody"></div></section></main>')
    page("collection.html", "gallery", col_body,
         f"{Lf['collection']} · BirdTrace", Lf["description"])

    # ---- 关于(构建期) ----
    ab_html = _about_html(data.get("about") or {},
                          m.get("creator") or "", site_title, Lf)
    ab_body = (
        '<main class="wrap"><section class="block">'
        f'<div class="head"><div><h2 data-i18n="about">{_e(Lf["about"])}</h2>'
        f'<div class="en" data-i18n="eyAbout">{_e(Lf["eyAbout"])}</div></div>'
        f'</div><div class="about">{ab_html}</div></section></main>')
    page("about.html", "about", ab_body,
         f"{Lf['about']} · BirdTrace", Lf["description"])

    # ---- 404 ----
    nf_body = (
        '<main class="wrap"><div class="empty">'
        f'<div class="nf-code">404</div>'
        f'<p data-i18n="notFound">{_e(Lf["notFound"])}</p>'
        f'<p><a class="more" href="index.html" data-i18n="backHome">'
        f'{_e(Lf["backHome"])}</a></p></div></main>')
    page("404.html", "index", nf_body, f"404 · BirdTrace",
         Lf["notFound"], og=og_default)

    # ---- SEO: favicon / robots / sitemap ----
    logo = assets_dir() / "brand" / "logo.png"
    if logo.is_file():
        try:
            from PIL import Image as _Img
            im = _Img.open(logo).convert("RGBA")
            for size, nm in ((32, "favicon-32.png"), (180, "favicon-180.png")):
                im.resize((size, size), _Img.LANCZOS).save(dest / nm)
        except Exception:
            pass
    (dest / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {site_url}/sitemap.xml\n",
        encoding="utf-8")
    day = time.strftime("%Y-%m-%d")
    locs = ["index.html", "gallery.html", "species.html", "timeline.html",
            "regions.html", "about.html"]
    locs += [f"year.html?y={y['y']}" for y in data.get("years") or []]
    locs += [f"collection.html?c={c['id']}"
             for c in data.get("collections") or []]
    urls = "".join(
        f"<url><loc>{_e(site_url)}/{_e(quote(lo))}</loc>"
        f"<lastmod>{day}</lastmod></url>" for lo in locs)
    (dest / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{urls}</urlset>", encoding="utf-8")
    (dest / "_redirects").write_text("# no SPA fallback\n", encoding="utf-8")

    return {"species": n_species, "photos": m["photos"],
            "thumb": n_thumb, "mid": n_mid, "web": n_web, "xl": n_xl,
            "dest": str(dest), "pages": len(pages),
            "months": len(data["months"]), "pruned": n_pruned,
            "excluded_species": m.get("excluded_species", 0)}


def _hero_pos(m: dict) -> tuple[int, int]:
    hero = m.get("hero") or {}
    fx, fy = hero.get("fx"), hero.get("fy")
    hx = round(fx * 100) if isinstance(fx, (int, float)) else 62
    hy = round(fy * 100) if isinstance(fy, (int, float)) else 50
    return hx, hy
