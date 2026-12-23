# -*- coding: utf-8 -*-
"""静态图库站生成(静态站v2):
多页纯静态站 + 灯箱 + 年度/作品集/关于/生涯清单页 + 站内中英切换 +
PWA 离线缓存(manifest/sw/图标, 收口与长远 WP-WEB 16.2)。

约束(设计规范 §4.1/§4.10): 纯 HTML/CSS/JS 零框架; 可拖到任意静态空间;
手机优先; 深浅跟随系统 + 手动切换; 懒加载 + 固定比例占位防 CLS;
图片档位(256全量/640代表/1280精选/1920仅Hero, Step3), 原图绝不出库。
隐私: 站点数据只到省市; 地区点位**只落在省会/省域中心**, 不含鸟点坐标
与名称; 本地路径/EXIF artist/pick_note 绝不进数据。
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from urllib.parse import quote

from ..i18n import t
from ..paths import assets_dir
from .fs_safety import (canonical_path, dir_identity, is_reparse_point,
                        is_root_path, norm_key, path_relation)

# 模板目录: 打包态 assets 在 exe 旁(paths.assets_dir), 开发态=项目 assets
_TMPL = assets_dir() / "templates" / "site"

# 开源项目主页与下载地址(WP-SITE2 16.4): 安装包 700MB+ 放不进 Cloudflare
# Pages 单文件上限(site_sync.MAX_FILE_BYTES=25MiB), 下载一律指 GitHub
# Releases 列表(预发布也出现在列表里; /releases/latest 只认正式版)。
PROJECT_URL = "https://github.com/passant2000/birdtrace-win"
DOWNLOAD_URL = PROJECT_URL + "/releases"
# 网站地址留空/非法时的中性占位（RFC 2606 .example 保留域）：
# 绝不再回退到维护者站点；同步成功后 site_sync 会把接口返回的真实网址
# 写入 site_url，后续构建的 canonical/OG/sitemap/robots 全部同源。
SITE_URL_PLACEHOLDER = "https://your-site.example"


def _normalize_site_url(raw) -> str:
    """规范化用户填写的网站地址：去空白/尾斜杠，仅接受 http(s) 且有主机名；
    留空或非法返回空串（由调用方决定中性占位），不抛异常。"""
    u = str(raw or "").strip().rstrip("/")
    if not re.match(r"^https?://[^\s/]+(?:/[^\s]*)?$", u, re.I):
        return ""
    return u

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
               "Search species / pinyin"),                           # i18n:ok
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
    # WS-17: 年度回顾统计用词与首页/年鉴一致——「照片」→「作品」
    "photosYear": ("作品", "Works"),                                 # i18n:ok
    "newSpecies": ("新种", "New species"),                            # i18n:ok
    "shootDays": ("拍摄天数", "Shooting days"),                       # i18n:ok
    "provincesVisited": ("去过的地区", "Places visited"),              # i18n:ok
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
    # 验收修正: 灯箱对话框的 aria-label 随站点语言
    "lightbox": ("灯箱", "Lightbox"),                                # i18n:ok
    "backHome": ("回首页", "Back to home"),                           # i18n:ok
    "emptySpecies": ("还没有已识别的鸟种。",
                     "No identified species yet."),                   # i18n:ok
    "emptySearch": ("没有匹配的鸟种。", "No matching species."),      # i18n:ok
    # WS-3(W-B3): 无结果空态带查询词与两个清除按钮
    "emptySearchFmt": ("没有符合「{q}」的鸟种。",
                       "No species matching “{q}”."),                 # i18n:ok
    # 验收修正: 仅筛选(无搜索词)无结果的文案, 空引号「」不出现
    "emptyFilters": ("没有符合当前筛选的鸟种。",
                     "No species match the current filters."),        # i18n:ok
    "clearSearch": ("清除搜索", "Clear search"),                     # i18n:ok
    "clearFilters": ("清除全部筛选", "Clear all filters"),            # i18n:ok
    "clearFilter": ("清除筛选", "Clear filters"),                    # i18n:ok
    "fCategory": ("类别", "Category"),                               # i18n:ok
    # WS-14(W-S1/S2): 脚本渲染页的渲染前中性占位与 noscript 说明
    "loading": ("加载中…", "Loading…"),                              # i18n:ok
    "needJs": ("此页内容需要启用 JavaScript 才能显示。",
               "Enable JavaScript to see this page's content."),     # i18n:ok
    # WS-12(W-V10): 地区页没有任何省市信息时的说明
    "noProvinces": ("照片没有省市信息", "No province info in photos"),  # i18n:ok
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
    "genByPre": ("由", "Generated by"),                              # i18n:ok
    "genByPost": ("生成", ""),                                       # i18n:ok
    "download": ("下载鸟迹 BirdTrace", "Get BirdTrace"),              # i18n:ok
    "softwareCard": ("关于本站使用的软件", "About the software"),      # i18n:ok
    "softwareIntro": (
        "本站由鸟迹 BirdTrace 生成——一款本地优先的拍鸟人工作台："
        "照片留在自己的电脑上识别，默认不搬原图；打好的星级和标记跟着照片走；"
        "分享卡、年鉴和这样的照片网站都是一键生成。",
        "This site is built with BirdTrace — a local-first workbench for "
        "bird photographers. Photos are identified on your own computer "
        "and originals stay in place by default; ratings and marks travel "
        "with the files; share cards, yearbooks and sites like this one "
        "are one click away."),                                      # i18n:ok
    "downloadWin": ("下载鸟迹 BirdTrace（Windows）",
                    "Get BirdTrace (Windows)"),                      # i18n:ok
    "projectHome": ("项目主页", "Project home"),                      # i18n:ok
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
    "tierCommon": ("常见", "Common"),                                 # i18n:ok
    "tierFairly": ("较常见", "Fairly common"),                        # i18n:ok
    "tierUncommon": ("不常见", "Uncommon"),                           # i18n:ok
    "tierRare": ("稀有", "Rare"),                                     # i18n:ok
    "tierVagrant": ("罕见", "Very rare"),                             # i18n:ok
    "notice": ("版权声明", "Notice"),                                 # i18n:ok
    "creditLine": ("署名行", "Credit line"),                          # i18n:ok
    "monthUnit": ("个月", "months"),                                  # i18n:ok
    "tagPrefix": ("标签：", "Tag: "),                                 # i18n:ok
    "backGallery": ("返回图鉴", "Back to gallery"),                   # i18n:ok
    "featuredWorks": ("精选作品", "Featured"),                        # i18n:ok
    "eyFeaturedWorks": ("FEATURED WORKS", "FEATURED"),                # i18n:ok
    "life": ("生涯清单", "Life list"),                                # i18n:ok
    "eyLife": ("LIFE LIST", "LIFE LIST"),                             # i18n:ok
    "lifeTotalFmt": ("生涯 {n} 种", "{n} species"),                   # i18n:ok
    "emptyLife": ("还没有生涯记录。", "No life list yet."),           # i18n:ok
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


def _url_part(s) -> str:
    """URL 片段编码（hash/年份/集合 id 等；防属性注入与分隔符破坏）。"""
    return quote("" if s is None else str(s), safe="")


def _js_json(obj) -> str:
    """嵌入外部 JS 文件的 JSON：转义 < > & 与行分隔符，防 </script> 注入。"""
    txt = json.dumps(obj, ensure_ascii=False)
    return (txt.replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("&", "\\u0026")
            .replace(chr(0x2028), "\\u2028")
            .replace(chr(0x2029), "\\u2029"))


def _bi(zh_html: str, en_html: str) -> str:
    """双语并建 span(CSS 按 html[lang] 切换; 不可嵌套 data-l)。"""
    if zh_html == en_html:
        return zh_html
    return f'<span data-l="zh">{zh_html}</span><span data-l="en">{en_html}</span>'


def _bi_attr(attr: str, zh_val: str, en_val: str, lang: str) -> str:
    """双语属性输出(alt/title/aria-label; JS 切语言时同步)。"""
    cur = zh_val if lang == "zh" else en_val
    if zh_val == en_val:
        return f'{attr}="{_e(cur)}"'
    return (f'{attr}="{_e(cur)}" '
            f'data-{attr}-zh="{_e(zh_val)}" data-{attr}-en="{_e(en_val)}"')

_MON_EN = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP",
           "OCT", "NOV", "DEC"]


def _zh() -> bool:
    from .. import i18n
    return i18n.lang() != "en"


def _region_names_both(data: dict | None,
                       extra_rids=None) -> dict:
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
    for rid in extra_rids or ():
        if rid and rid != "GLOBAL":
            rids.add(rid)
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


def _labels_flat(data: dict | None = None, extra_rids=None) -> dict:
    """构建期文案(当前App语言单语; 页面占位符/nav/tabbar 用)。"""
    zh = _zh()
    d = {k: (v[0] if zh else v[1]) for k, v in LABELS.items()}
    both = _region_names_both(data, extra_rids)
    d["regions_zh"] = both["zh"]
    d["regions_en"] = both["en"]
    return d


def _labels_both(data: dict | None = None, extra_rids=None) -> dict:
    """前端双语标签(gallery.js 的 window.L; app.js 按访客语言取
    T=L[lang], 地区名读顶层 regions_zh/regions_en[显示名])。"""
    zh_d = {k: v[0] for k, v in LABELS.items()}
    en_d = {k: v[1] for k, v in LABELS.items()}
    both = _region_names_both(data, extra_rids)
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


def _map_svg(regions: list[dict], L: dict | None = None,
             lang: str = "zh") -> str:
    """省界 SVG(可点): 有数据的省包 <a href=gallery?r=名>; 点位落省中心。"""
    from urllib.parse import quote
    from .china_geo import (map_box, province_centers, province_rings,
                            region_province_name)
    rid_name = region_province_name()
    centers = province_centers()
    rz = (L or {}).get("regions_zh") or {}
    re_ = (L or {}).get("regions_en") or {}
    hi_url: dict[str, str] = {}
    hi_names: dict[str, tuple[str, str]] = {}
    for r in regions:
        pn = rid_name.get(r.get("region"))
        nm = r.get("name") or ""
        if pn:
            hi_url[pn] = f"gallery.html?r={quote(nm)}"
            if L:
                hi_names[pn] = (rz.get(nm, nm), re_.get(nm, nm))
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
        if name in hi_names:
            p_zh, p_en = hi_names[name]
            p_cur = p_zh if lang == "zh" else p_en
            if p_zh != p_en:
                title_el = (f'<title data-title-zh="{_e(p_zh)}" '
                            f'data-title-en="{_e(p_en)}">{_e(p_cur)}</title>')
            else:
                title_el = f"<title>{_e(p_cur)}</title>"
        else:
            title_el = f"<title>{_e(name)}</title>"
        if name in hi_url:
            path = (f'<a href="{_e(hi_url[name])}">'
                    f'<path class="hi" d="{"".join(d)}">'
                    f'{title_el}</path></a>')
        else:
            path = f'<path d="{"".join(d)}">{title_el}</path>'
        parts.append(path)
    dots = []
    for r in regions:
        c = centers.get(rid_name.get(r.get("region")))
        if not c:
            continue
        raw_nm = r.get("name") or ""
        n = r.get("n", 0)
        url = hi_url.get(rid_name.get(r.get("region")), "")
        if L:
            r_zh = rz.get(raw_nm, raw_nm)
            r_en = re_.get(raw_nm, raw_nm)
            cur_r = r_zh if lang == "zh" else r_en
            dot_title = (f'<title data-title-zh="{_e(r_zh)}: {_e(n)}" '
                         f'data-title-en="{_e(r_en)}: {_e(n)}">'
                         f'{_e(cur_r)}: {_e(n)}</title>')
        else:
            dot_title = f"<title>{_e(raw_nm)}: {_e(n)}</title>"
        dot = (f'<circle class="dot" cx="{c[0]:.0f}" cy="{c[1]:.0f}" r="7">'
               f"{dot_title}</circle>")
        if url:
            dot = f'<a href="{_e(url)}">{dot}</a>'
        dots.append(dot)
    w, h = map_box()
    if L:
        aria = _bi_attr("aria-label", L["zh"]["mapTitle"],
                        L["en"]["mapTitle"], lang)
    else:
        aria = f'aria-label="{_e(t("地区分布", "Regional distribution"))}"'
    return (f'<svg viewBox="0 0 {w:.0f} {h:.0f}" role="img" {aria}>'
            + "".join(parts) + "".join(dots) + "</svg>")


def _region_rows(data: dict, L: dict, lang: str = "zh") -> str:
    """地区行(构建期): 主链接 + 鸟种数 + 该省前8鸟种代表照墙。"""
    Lz, Le = L["zh"], L["en"]
    Lf = L[lang]
    rz, re_ = L["regions_zh"], L["regions_en"]
    regions = data.get("regions") or []
    if not regions:
        return (f'<div class="empty" data-i18n="emptyRegions">'
                f'{_e(Lf["emptyRegions"])}</div>')
    best_by_code = {s["code"]: s for s in data.get("species") or []}
    out = []
    for r in regions:
        nm = r.get("name") or r.get("region") or ""
        r_zh = rz.get(nm, nm)
        r_en = re_.get(nm, nm)
        wall = []
        for p in (r.get("photos") or [])[:8]:
            sp = best_by_code.get(p.get("code"))
            if not sp:
                continue
            sp_cn = sp.get("cn") or sp.get("en") or ""
            sp_en = sp.get("en") or sp_cn
            wall.append(
                f'<a href="species.html?code={_e(quote(sp["code"], safe=""))}" '
                f'{_bi_attr("title", sp_cn, sp_en, lang)}><img loading="lazy" '
                f'decoding="async" src="images/{p["h"]}.256.webp" '
                f'{_bi_attr("alt", sp_cn, sp_en, lang)} onerror="imgErr(this)"></a>')
        wall_html = (f'<span class="rwall">{"".join(wall)}</span>'
                     if wall else "")
        ns = r.get("ns")
        ns_zh = f'{ns} {_e(Lz["species"])}' if ns else ""
        ns_en = f'{ns} {_e(Le["species"])}' if ns else ""
        out.append(
            f'<div class="rrow">'
            f'<a class="rmain" href="gallery.html?r={_e(nm)}">'
            f'<b>{r["n"]}</b><span class="rn">{_bi(_e(r_zh), _e(r_en))}</span>'
            f'<span class="rcount">{_bi(ns_zh, ns_en)}</span>'
            f'<span class="sub"><span data-i18n="view">{_e(Lf["view"])}'
            f'</span> →</span></a>'
            f'{wall_html}</div>')
    return "".join(out)


# ---------------- 时间轴(构建期: 年→月→日) ----------------
def _wall_diverse(photos: list) -> list:
    """WS-4(J7/W-V4): 月墙展示顺序——「每种先取一张, 再按现有顺序补
    第二张」。输入是 db.site_data 已排好的候选表(档位→美学降序, 且已按
    连拍组去重): 本函数只做「按鸟种轮转」的重排, 不重算评分/标记/去重,
    也不增删任何照片——同一批 12 张, 只是展示顺序变成每种至少一张在前,
    单种连拍不再霸占墙头。纯函数, 可独立测试。"""
    by_code: dict[str, list] = {}
    codes: list[str] = []
    for p in photos:
        c = p.get("code") or ""
        if c not in by_code:
            by_code[c] = []
            codes.append(c)
        by_code[c].append(p)
    out: list = []
    for i in range(len(photos)):
        for c in codes:
            if len(by_code[c]) > i:
                out.append(by_code[c][i])
    return out


def _timeline_html(data: dict, L: dict, lang: str = "zh") -> str:
    Lz, Le = L["zh"], L["en"]
    Lf = L[lang]
    months = data.get("months") or []
    if not months:
        return (f'<div class="empty" data-i18n="emptyMonths">'
                f'{_e(Lf["emptyMonths"])}</div>')
    sp_en = {s["code"]: (s.get("en") or s.get("cn") or "")
             for s in data.get("species") or []}
    pbh = data.get("photos_by_h") or {}
    day_by_ym: dict[str, list[dict]] = {}
    for d in data.get("days") or []:
        day_by_ym.setdefault(d["d"][:7], []).append(d)
    # 月度全鸟种名单(第6项): 新构建由 db.site_data 直接给 months[].sp;
    # 旧数据(如离线重建的 gallery.json)没有该字段时用 days[].sp 汇总兜底
    month_sp: dict[str, list[dict]] = {}
    for m in months:
        ym = m["ym"]
        if m.get("sp"):
            month_sp[ym] = list(m["sp"])
            continue
        agg: dict[str, dict] = {}
        for d in day_by_ym.get(ym) or []:
            for x in d.get("sp") or []:
                c = x.get("code") or ""
                if not c:
                    continue
                row = agg.setdefault(
                    c, {"code": c, "cn": x.get("cn") or c,
                        "en": sp_en.get(c) or x.get("en") or "", "n": 0})
                row["n"] += 1
                if x.get("cn"):
                    row["cn"] = x["cn"]
        month_sp[ym] = [{"code": r["code"], "cn": r["cn"], "en": r["en"]}
                        for r in sorted(agg.values(),
                                        key=lambda x: (-x["n"], x["code"]))]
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
            ns_zh = f' · {ns} {_e(Lz["species"])}' if ns else ""
            ns_en = f' · {ns} {_e(Le["species"])}' if ns else ""
            msp = month_sp.get(ym) or []
            msp_html = ""
            if msp:
                msp_zh = "、".join(x["cn"] for x in msp)  # i18n:ok
                msp_en = ", ".join(
                    (sp_en.get(x["code"]) or x.get("en") or x["cn"])
                    for x in msp)
                msp_html = (f'<div class="msp">'
                            f'{_bi(_e(msp_zh), _e(msp_en))}</div>')
            wall = []
            # WS-4: 月墙只改展示顺序(每种先一张再补位), 候选集合不变
            for p in _wall_diverse(list(m.get("photos") or []))[:12]:
                p_cn = p.get("cn") or ""
                p_en = ((pbh.get(p["h"]) or {}).get("en")
                        or sp_en.get(p.get("code") or "") or p_cn)
                wall.append(
                    f'<button class="ph" data-h="{_e(p["h"])}">'
                    f'<img loading="lazy" decoding="async" '
                    f'src="images/{p["h"]}.256.webp" '
                    f'{_bi_attr("alt", p_cn, p_en, lang)} '
                    f'onerror="imgErr(this)"></button>')
            day_rows = []
            for d in day_by_ym.get(ym) or []:
                sps = d.get("sp") or []      # 第6项: 当天鸟种全列, 不再截6
                sp_zh = "、".join(x["cn"] for x in sps)  # i18n:ok
                sp_en_txt = ", ".join(
                    (sp_en.get(x.get("code") or "")
                     or x.get("en") or x["cn"]) for x in sps)
                thumbs_list = []
                for p in (d.get("photos") or [])[:4]:
                    p_cn = p.get("cn") or ""
                    p_en = ((pbh.get(p["h"]) or {}).get("en")
                            or sp_en.get(p.get("code") or "") or p_cn)
                    thumbs_list.append(
                        f'<button class="ph" data-h="{_e(p["h"])}">'
                        f'<img loading="lazy" decoding="async" '
                        f'src="images/{p["h"]}.256.webp" '
                        f'{_bi_attr("alt", p_cn, p_en, lang)} '
                        f'onerror="imgErr(this)"></button>')
                thumbs = "".join(thumbs_list)
                d_zh = f'{d["n"]} {_e(Lz["unit"])}'
                d_en = f'{d["n"]} {_e(Le["unit"])}'
                day_rows.append(
                    f'<div class="day"><b>{_e(d["d"][5:])}</b>'
                    f'<span class="dsp">{_bi(_e(sp_zh), _e(sp_en_txt))}</span>'
                    f'<em>{_bi(d_zh, d_en)}</em>'
                    f'<div class="dthumbs" data-list>{thumbs}</div></div>')
            days_html = ""
            if day_rows:
                days_html = (f'<details class="days">'
                             f'<summary data-i18n="byDay">'
                             f'{_e(Lf["byDay"])}</summary>'
                             f'{"".join(day_rows)}</details>')
            if mm.isdigit() and 1 <= int(mm) <= 12 and en:
                mon_head = _bi(_e(f"{int(mm)}月"), _e(en.title()))  # i18n:ok
                mon_sub = _bi(_e(f"{en} {ym[:4]}"), _e(ym[:4]))
            else:
                mon_head = _e(mm)
                mon_sub = _e(ym[:4])
            m_zh = f'{m["n"]} {_e(Lz["unit"])}{ns_zh}'
            m_en = f'{m["n"]} {_e(Le["unit"])}{ns_en}'
            out.append(
                f'<div class="mgroup" id="m-{ym}">'
                f'<a class="mlab" href="#m-{ym}">{mon_head}'
                f'<span class="msub">{mon_sub}</span>'
                f'<em>{_bi(m_zh, m_en)}</em></a>'
                f'<div class="entries">{msp_html}'
                f'<div class="mwall" data-list>'
                f'{"".join(wall)}'
                f"</div>{days_html}</div></div>")
        out.append("</section>")
    return "".join(out)


# ---------------- 生涯清单页(构建期渲染, 收口与长远 WP-WEB 16.2) ----------------
def _life_row(li: dict, sp_by_code: dict, L: dict, lang: str) -> str:
    """生涯清单单行: 序号/缩略图/中英名(或学名)/拍摄地区(省级)/首见日期。
    缩略图优先用站点公开照片里最早一张; 无公开照片的鸟种用图鉴代表照
    (D5 准入, 仅缩略图用途)或同一占位图(.nophoto), 与图鉴卡片一致。
    第7项: 行内地区只出省级(数据来自 lib.lifer_feed() 首见照片批次的
    region_display, 绝不含鸟点名/EXIF GPS/精确坐标/本地路径);
    所有有 code 的行都链接到 species.html(与图鉴一致, 无照片鸟种在
    图鉴里也有卡片与详情页, 不产生空白页)。"""
    code = li.get("code") or ""
    cn = (li.get("cn") or "").strip()
    en = (li.get("en") or "").strip()
    sci = (li.get("sci") or "").strip()
    date = (li.get("first_at") or "")[:10] or "—"
    main_zh = cn or en or sci or code
    main_en = en or sci or cn or code
    sub_zh = en if en != main_zh else (sci if sci != main_zh else "")
    sub_en = cn if cn != main_en else (sci if sci != main_en else "")
    name_html = _bi(_e(main_zh), _e(main_en))
    sub_html = (_bi(_e(sub_zh), _e(sub_en)) if sub_zh or sub_en else "")
    reg = (li.get("region") or "").strip()
    reg_html = ""
    if reg:
        rz = (L.get("regions_zh") or {}).get(reg, reg)
        re_ = (L.get("regions_en") or {}).get(reg, reg)
        reg_html = f'<span class="lreg">{_bi(_e(rz), _e(re_))}</span>'
    sp = sp_by_code.get(code)
    h = ""
    if sp:
        if sp.get("photos"):
            ph = min(sp["photos"], key=lambda p: p.get("d") or "9999-99-99")
            h = ph.get("h") or ""
        elif sp.get("best"):
            h = sp["best"]
    if h:
        ph_html = (f'<span class="lph">'
                   f'{phImg(h, 256, main_zh, alt_attr=_bi_attr("alt", main_zh, main_en, lang))}'
                   f"</span>")
    else:
        ph_html = '<span class="lph nophoto" aria-hidden="true"></span>'
    no = li.get("lifer_no")
    if code:
        return (f'<a class="lfrow" '
                f'href="species.html?code={_e(quote(code, safe=""))}">'
                f'<span class="lno">{no}</span>{ph_html}'
                f'<span class="lmain"><span class="lnm">{name_html}</span>'
                + (f'<span class="lsub">{sub_html}</span>' if sub_html else "")
                + f'</span>{reg_html}<span class="ld">{_e(date)}</span></a>')
    return (f'<div class="lfrow">'
            f'<span class="lno">{no}</span>{ph_html}'
            f'<span class="lmain"><span class="lnm">{name_html}</span>'
            + (f'<span class="lsub">{sub_html}</span>' if sub_html else "")
            + f'</span>{reg_html}<span class="ld">{_e(date)}</span></div>')


def _life_html(lifers: list, data: dict, L: dict, lang: str = "zh") -> tuple:
    """生涯清单整页(构建期, 爬虫可见/离线可缓存): 页头总数在模板占位符,
    正文按首见年份分组(年份小标题 + 该年种数), 年份胶囊锚点跳转。
    数据=lib.lifers()(软件内生涯页同口径: 按首见时间排序、编号连续);
    返回 (正文HTML, 年份胶囊HTML)。"""
    Lz, Le = L["zh"], L["en"]
    sp_by_code = {s["code"]: s for s in data.get("species") or []}
    if not lifers:
        return (f'<div class="empty" data-i18n="emptyLife">'
                f'{_e(L[lang]["emptyLife"])}</div>', "")
    years: dict[str, list] = {}
    for li in lifers:
        fa = li.get("first_at") or ""
        years.setdefault(fa[:4] if fa else "-", []).append(li)
    chips = "".join(
        f'<a class="chip" href="#lf-{_e(y)}">{_e(y)}</a>'
        for y in sorted(years) if y != "-")
    groups = []
    for y in sorted(years):
        cnt = _bi(f'{len(years[y])} {_e(Lz["species"])}',
                  f'{len(years[y])} {_e(Le["species"])}')
        head = (f'<h2 class="yearh">{_e(y)}'
                f'<span class="lfc">{cnt}</span></h2>'
                if y != "-" else "")
        rows = "".join(_life_row(li, sp_by_code, L, lang) for li in years[y])
        anchor = f' id="lf-{_e(y)}"' if y != "-" else ""
        groups.append(f'<section class="lfgroup"{anchor}>{head}'
                      f'<div class="lfrows">{rows}</div></section>')
    return "".join(groups), chips


# ---------------- 首页(构建期渲染, 爬虫可见) ----------------
def _card_html(sp: dict, L: dict, lang: str = "zh") -> str:
    """鸟种卡(与 app.js card() 输出一致; 代表照带 640 srcset)。"""
    Lz, Le = L["zh"], L["en"]
    rz, re_ = L["regions_zh"], L["regions_en"]
    cn = sp.get("cn") or sp.get("en") or ""
    en = sp.get("en") or sp.get("cn") or ""
    regs = sp.get("regions") or []
    extra = f'+{len(regs) - 1}' if len(regs) > 1 else ""
    sub_zh = f'{sp["count"]} {_e(Lz["unit"])}'
    sub_en = f'{sp["count"]} {_e(Le["unit"])}'
    if regs:
        sub_zh += f' · {_e(rz.get(regs[0], regs[0]))}{_e(extra)}'
        sub_en += f' · {_e(re_.get(regs[0], regs[0]))}{_e(extra)}'
    b = sp.get("best") or ""
    sub_name = (f'<div class="en">{_bi(_e(en), _e(cn))}</div>'
                if cn and en and cn != en else "")
    if b:
        # 代表照(无公开照片鸟种)只落 256 档, 不能带 640 srcset(会 404)
        if sp.get("photos"):
            srcset = (f'srcset="images/{_url_part(b)}.256.webp 256w, '
                      f'images/{_url_part(b)}.640.webp 640w" '
                      f'sizes="(max-width:767px) 50vw, '
                      f'(max-width:1023px) 33vw, 240px" ')
        else:
            srcset = ""
        ph_html = (
            f'<div class="ph"><img loading="lazy" decoding="async" '
            f'src="images/{_url_part(b)}.256.webp" {srcset}'
            f'{_bi_attr("alt", cn, en, lang)} onerror="imgErr(this)">'
            f"</div>")
    else:
        # 第5项: 无合格代表照(占位图, 绝不生成 images/.256.webp 无效路径)
        ph_html = '<div class="ph nophoto" aria-hidden="true"></div>'
    return (f'<a class="card" href="species.html?code='
            f'{_e(quote(sp["code"], safe=""))}">'
            + ph_html +
            f'<div class="cap"><div class="cn">{_bi(_e(cn), _e(en))}</div>'
            + sub_name
            + f'<div class="n">{_bi(sub_zh, sub_en)}</div></div></a>')


def _stats_html(m: dict, L: dict) -> str:
    cells = [("photos", m["photos"]), ("species", m["species"]),
             ("spots", m["spots"])]
    fourth = (("years", m["years"]) if m.get("years", 0) != 1
              else ("provinces", m.get("provinces", 0)))
    cells.append(fourth)
    return "".join(f'<div><b>{v}</b>'
                   f'<label data-i18n="{k}">{_e(L[k])}</label></div>'
                   for k, v in cells)


def _year_brief_html(y0: dict | None, L: dict, lang: str = "zh") -> str:
    if not y0:
        return ""
    Lf = L[lang]
    nums = [("photosYear", y0["photos"]), ("species", y0["species"]),
            ("newSpecies", y0["new"]), ("shootDays", y0["days"])]
    cells = "".join(f'<div><b>{v}</b>'
                    f'<label data-i18n="{k}">{_e(Lf[k])}</label></div>'
                    for k, v in nums)
    imgs_list = []
    for b in (y0.get("best18") or [])[:18]:
        if not b.get("h"):
            continue
        b_cn = b.get("cn") or b.get("en") or ""
        b_en = b.get("en") or b_cn
        imgs_list.append(
            f'<button class="ph" type="button" data-h="{_e(b["h"])}" '
            f'{_bi_attr("title", b_cn, b_en, lang)}>'
            f'<img loading="lazy" decoding="async" '
            f'src="images/{b["h"]}.256.webp" '
            f'{_bi_attr("alt", b_cn, b_en, lang)} '
            f'onerror="imgErr(this)"></button>')
    imgs = "".join(imgs_list)
    return (f'<section class="block"><div class="wrap">'
            f'<div class="head"><div><h2><span data-i18n="year">'
            f'{_e(Lf["year"])}</span> <span>{_e(y0["y"])}</span></h2>'
            f'<div class="en" data-i18n="eyYear">'
            f'{_e(Lf["eyYear"])}</div></div>'
            f'<a class="more" href="year.html?y={_e(_url_part(y0["y"]))}">'
            f'<span data-i18n="year">{_e(Lf["year"])}</span> →</a></div>'
            f'<div class="ystats">{cells}</div>'
            f'<div class="ybscroll" data-list>{imgs}</div></div></section>')


def _recent_html(months: list, L: dict, pbh: dict | None = None,
                 lang: str = "zh") -> str:
    Lz, Le = L["zh"], L["en"]
    out = []
    for m in list(reversed(months))[:3]:
        ym = m["ym"]
        mi = int(ym[5:7]) if len(ym) >= 7 and ym[5:7].isdigit() else 0
        if 1 <= mi <= 12:
            mon_html = _bi(_e(f"{mi}月"), _e(f"{_MON_EN[mi - 1].title()} {ym[:4]}"))  # i18n:ok
        else:
            mon_html = _e(ym)
        thumbs_list = []
        for p in (m.get("photos") or [])[:6]:
            zh_alt = p.get("cn") or ym
            en_alt = ((pbh or {}).get(p["h"]) or {}).get("en") or zh_alt
            thumbs_list.append(
                f'<button class="ph" type="button" data-h="{_e(p["h"])}">'
                f'{phImg(p["h"], 256, zh_alt, alt_attr=_bi_attr("alt", zh_alt, en_alt, lang))}</button>')
        thumbs = "".join(thumbs_list)
        ns = m.get("ns")
        ns_zh = f' · {ns} {_e(Lz["species"])}' if ns else ""
        ns_en = f' · {ns} {_e(Le["species"])}' if ns else ""
        sub_zh = f'{m["n"]} {_e(Lz["unit"])}{ns_zh}'
        sub_en = f'{m["n"]} {_e(Le["unit"])}{ns_en}'
        out.append(
            f'<div class="rentry">'
            f'<div class="rthumbs" data-list>{thumbs}</div>'
            f'<a class="rinfo" href="timeline.html#m-{_e(ym)}">'
            f'<b>{mon_html}</b>'
            f'<span>{_bi(sub_zh, sub_en)}</span></a></div>')
    return "".join(out)


def _featured_works_html(featured: list, L: dict, pbh: dict | None = None,
                         lang: str = "zh") -> str:
    """首页「精选作品」区块(收口与长远 WP-M M3「保留就是作品」):
    星级4+/保留照片的缩略图墙(mwall 网格), 点击进现有灯箱(data-h 委托);
    featured 为空时不渲染整个区块。元素与 species.photos 同一套写法
    (h 指纹), 中文名从 photos_by_h 取(双语 alt)。"""
    if not featured:
        return ""
    Lf = L[lang]
    btns = []
    for p in featured[:24]:
        h = p.get("h") or ""
        if not h:
            continue
        info = (pbh or {}).get(h) or {}
        zh_alt = info.get("cn") or h
        en_alt = info.get("en") or zh_alt
        btns.append(
            f'<button class="ph" type="button" data-h="{_e(h)}">'
            f'{phImg(h, 256, zh_alt, alt_attr=_bi_attr("alt", zh_alt, en_alt, lang))}'
            f'</button>')
    imgs = "".join(btns)
    return (f'<section class="block"><div class="wrap">'
            f'<div class="head"><div><h2 data-i18n="featuredWorks">'
            f'{_e(Lf["featuredWorks"])}</h2>'
            f'<div class="en" data-i18n="eyFeaturedWorks">'
            f'{_e(Lf["eyFeaturedWorks"])}</div></div>'
            f'<a class="more" href="gallery.html"><span data-i18n="all">'
            f'{_e(Lf["all"])}</span> →</a></div>'
            f'<div class="mwall" data-list>{imgs}</div></div></section>')


def _about_html(about: dict, creator: str, site_title: str, L: dict) -> str:
    # WS-7(W-V11): 简介留空时给一句默认介绍(可被 data-i18n 切换),
    # 不再只剩站名与「还没有照片」的结论性空态。
    bio = (about.get("bio") or "").strip()
    if bio:
        bio_html = "".join(f"<p>{_e(x)}</p>"
                           for x in bio.splitlines() if x.strip())
    else:
        bio_html = (f'<p data-i18n="description">{_e(L["description"])}</p>')
    head = f'<h3 class="ab-name">{_e(site_title)}</h3>'
    gear = about.get("gear") or {}
    cols = []
    for key, lab_key in (("body", "body"), ("lens", "lens")):
        rows = gear.get(key) or []
        if not rows:
            continue
        mx = max((r["n"] for r in rows), default=1) or 1
        bars = "".join(
            f'<div class="gbar"><span class="gname">{_e(r["name"])}</span>'
            f'<span class="gtrack"><i style="width:'
            f'{max(4, round(r["n"] / mx * 100))}%"></i></span>'
            f'<span class="gn">{r["n"]}</span></div>' for r in rows[:8])
        cols.append(f'<div class="gcol"><h3 class="sect" data-i18n="{lab_key}">'
                    f'{_e(L[lab_key])}</h3>{bars}</div>')
    gear_html = (f'<div class="ab-sec"><h3 class="sect" data-i18n="gear">'
                 f'{_e(L["gear"])}</h3>'
                 f'<div class="gcols">{"".join(cols)}</div></div>'
                 if cols else "")
    hrs = about.get("hours") or []
    if any(hrs):
        mx = max(hrs) or 1
        # WS-8: 非零柱顶标数值(data-v; 手机无悬停)
        bars = "".join(
            f'<i style="height:{max(3, round(v / mx * 78))}px"'
            f'{" data-v=" + json.dumps(v) if v else ""} '
            f'title="{i}h {v}"></i>' for i, v in enumerate(hrs))  # i18n:ok
        ruler = "".join(f"<span>{h}</span>" if h % 3 == 0 else "<span></span>"
                        for h in range(24))
        hours_html = (f'<div class="ab-sec"><h3 class="sect" '
                      f'data-i18n="hours">{_e(L["hours"])}</h3>'
                      f'<div class="hbars">{bars}</div>'
                      f'<div class="hruler">{ruler}</div></div>')
    else:
        hours_html = ""
    cp = about.get("copyright") or {}
    rows = []
    for key, lab in (("creator", "credit"), ("copyright_owner", "owner"),
                     ("copyright_notice", "notice"),
                     ("credit_line", "creditLine"), ("rights_usage_terms",
                                                     "usage")):
        v = (cp.get(key) or "").strip()
        if v:
            rows.append(f'<div class="cprow"><span data-i18n="{lab}">'
                        f'{_e(L[lab])}</span><b>{_e(v)}</b></div>')
    cp_html = (f'<div class="ab-sec cp"><h3 class="sect" '
               f'data-i18n="copyright">{_e(L["copyright"])}</h3>'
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
    "life": ('<svg viewBox="0 0 24 24"><path d="M9 6h11"/>'
             '<path d="M9 12h11"/><path d="M9 18h11"/>'
             '<path d="M4 5.5h2"/><path d="M4 11.5h2"/>'
             '<path d="M4 17.5h2"/></svg>'),
}


# WS-16(W-A2): 主题按钮用内联 SVG 月亮(初值; 运行期由 app.js 在
# 月亮/太阳之间切换 innerHTML), 不再用不同字体形状不稳的「☾」字符
_THEME_MOON_SVG = ('<svg viewBox="0 0 24 24" aria-hidden="true">'
                   '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4'
                   'a8.5 8.5 0 1 0 10.5 10.5z"/></svg>')


def _nav_html(on: str, L: dict, lang: str = "zh") -> str:
    items = [("gallery", "gallery.html"), ("timeline", "timeline.html"),
             ("regions", "regions.html"), ("life", "life.html"),
             ("year", "year.html"), ("about", "about.html")]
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
            f'aria-label="{_e(L["theme"])}">{_THEME_MOON_SVG}</button></header>')


def _tabbar_html(on: str, L: dict) -> str:
    items = [("index", "index.html", "home"), ("gallery", "gallery.html",
                                               "gallery"),
             ("timeline", "timeline.html", "timeline"),
             ("regions", "regions.html", "regions"),
             ("life", "life.html", "life")]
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
        f'<link rel="apple-touch-icon" href="favicon-180.png">\n'
        f'<link rel="manifest" href="manifest.webmanifest">')


def _shell(body: str, on: str, title: str, desc: str, path: str,
           site_url: str, og_image: str, foot: str, lang: str,
           L: dict, page_key: str = "") -> str:
    tmpl = (_TMPL / "_shell.html").read_text(encoding="utf-8")
    return _fill(tmpl, {
        "__LANG__": lang,
        "__PAGE__": _e(page_key),
        "__PAGE_TITLE__": _e(title),
        "__HEAD_EXTRA__": _head(title, desc, path, site_url, og_image),
        "__NAV__": _nav_html(on, L, lang),
        "__TABBAR__": _tabbar_html(on, L),
        "__BODY__": body,
        "__FOOT__": foot,
    })


def _fill(tmpl: str, mapping: dict) -> str:
    if not mapping:
        return tmpl
    pat = re.compile("|".join(re.escape(k) for k in mapping))
    return pat.sub(lambda m: str(mapping[m.group(0)]), tmpl)


def _render_body(name: str, mapping: dict | None = None) -> str:
    raw = (_TMPL / name).read_text(encoding="utf-8")
    tmpl = "".join(line.strip() for line in raw.splitlines())
    return _fill(tmpl, mapping or {})


def _hero_img(meta: dict, xl_ok: bool = False) -> str:
    """Hero 大图(Step3: srcset 1280/1920 + 焦点 object-position)。"""
    hero = meta.get("hero")
    if hero and hero.get("h"):
        _hh = _url_part(hero["h"])
        srcset = (f'srcset="images/{_hh}.1280.webp 1280w, '
                  f'images/{_hh}.1920.webp 1920w" sizes="100vw"'
                  if xl_ok else "")
        fx, fy = hero.get("fx"), hero.get("fy")
        hx = round(fx * 100) if isinstance(fx, (int, float)) else 62
        hy = round(fy * 100) if isinstance(fy, (int, float)) else 50
        return (f'<img class="bg" src="images/{_url_part(hero["h"])}.1280.webp" '
                f'{srcset} alt="" fetchpriority="high" decoding="async" '
                f'style="object-position:{hx}% {hy}%">')
    # 无照片: 不虚构图片, 用主题渐变兜底
    return ('<div class="bg" style="background:linear-gradient(140deg,'
            '#20302c 0%,#31473f 55%,#4b6357 100%)"></div>')


def phImg(h, size, alt, cls="", alt_attr: str = ""):
    """Python端图片标签(构建期渲染用; 与 app.js phImg 同款)。"""
    alt_s = alt_attr if alt_attr else f'alt="{_e(alt)}"'
    return (f'<img {f"class=\"{cls}\" " if cls else ""}'
            f'loading="lazy" decoding="async" '
            f'src="images/{_url_part(h)}.{size}.webp" {alt_s} '
            f'onerror="imgErr(this)">')


def _hero_credit(meta: dict) -> str:
    hero = meta.get("hero")
    if not hero:
        return ""
    bits_zh = [_e(x) for x in (hero.get("cn"), hero.get("date")) if x]
    bits_en = [_e(x) for x in (hero.get("en") or hero.get("cn"),
                               hero.get("date")) if x]
    return _bi(" · ".join(bits_zh), " · ".join(bits_en))


def _rep_candidate_hash(cand, code: str, have: set,
                        check: bool = True) -> str:
    """回退候选校验: 仅接受仍存在且通过 site_public_eligible 的公开候选.

    支持 Library.site_rep_fallback_candidates 的行(dict, 带谓词字段)与
    旧式 file_hash 字符串(纯函数单测兼容). dict 行必须重新过公开谓词,
    确保 pending/低星/reject/其他鸟种记录不会混入回退.
    """
    if isinstance(cand, dict):
        h = cand.get("h") or ""
        if not h or h not in have:
            return ""
        if check:
            from ..db import site_public_eligible
            if not site_public_eligible(
                    cand.get("pick"), cand.get("rating"),
                    cand.get("is_video", 0),
                    confidence=cand.get("confidence"),
                    confirmed_code=cand.get("confirmed_code"),
                    reviewed=cand.get("reviewed"),
                    source=cand.get("source"),
                    species_code=cand.get("species_code"),
                    current_code=code):
                return ""
        return h
    h = str(cand or "")
    return h if h and h in have else ""


def _prune_missing(data: dict, have: set,
                   rep_candidates: dict[str, list] | None = None
                   ) -> tuple[dict, int]:
    """原图离线/视频照片从站点数据整体剔除(修破图: 数据引用了 images/ 下
    不存在的文件 → 请求落到宿主 SPA 回退页返回 HTML 而非图片)。
    have=实际落盘 256 档的 hash 集合(256 是全站引用的那一档)。
    rep_candidates: {鸟种code: [公开候选行(dict)或 hash(按质量降序)]},
    仅含当前公开资格范围内的照片(不含 pending/低星/reject); 代表照离线时
    在其中回退重选, 无候选则留空走占位图(绝不回退到 reject/pending/低星)。
    纯函数, 单独可测; 返回(data, 被剔除引用数)。"""
    pruned = 0

    def _keep(items):
        nonlocal pruned
        out = [x for x in items if x.get("h") in have]
        pruned += len(items) - len(out)
        return out

    # 鸟种: 照片过滤→count→best顺延→months重算。第5项(2026-12-19):
    # 有记录但无公开照片(或公开照片全离线)的鸟种不再整条删除——保留在
    # 图鉴里; 代表照 best 仅在图鉴卡片/生涯清单缩略图使用, 离线/未落盘
    # 则清空 best 由前端走占位图(不出现 images/.256.webp 破路径)。
    species = []
    for sp in data.get("species") or []:
        raw_photos = sp.get("photos") or []
        photos = _keep(raw_photos)
        sp["photos"] = photos
        sp["count"] = len(photos)
        # rc(各地区张数)与 count 同口径重算: 剔除后地区分布会变
        pbh = data.get("photos_by_h")
        rc = {}
        for p in photos:
            rg = (pbh.get(p["h"]) or {}).get("region") \
                if isinstance(pbh, dict) else None
            if rg:
                rc[rg] = rc.get(rg, 0) + 1
        sp["rc"] = rc
        if photos:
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
        else:
            # 无公开照片: 代表照(仅代表照用途)若未落盘则清空; 仅在当前
            # 公开候选范围内回退重选(不扩大到 pending/低星/reject),
            # 无合格候选 → 留空占位图。
            if sp.get("best") and sp["best"] not in have:
                sp["best"] = ""
            if not sp.get("best") and rep_candidates:
                code = sp.get("code") or ""
                cands = rep_candidates.get(code) or []
                sp["best"] = next(
                    (h for h in (_rep_candidate_hash(c, code, have)
                                 for c in cands) if h), "")
            sp["months"] = [0] * 12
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
            sp_counts: dict[str, dict] = {}
            for p in live:
                info = h_info[p["h"]]
                c = info["code"]
                if not c:
                    continue
                row = sp_counts.setdefault(
                    c, {"code": c, "cn": info["cn"],
                        "en": info["en"], "n": 0})
                row["n"] += 1
            sp_list = [{k: v for k, v in row.items() if k != "n"}
                       for row in sorted(sp_counts.values(),
                                         key=lambda x: (-x["n"], x["code"]))]
            months.append({"ym": ym, "n": len(live),
                           "ns": len(sp_list), "sp": sp_list,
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
    data["featured"] = _keep(data.get("featured") or [])   # WP-M 精选作品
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


SITE_MARKER_NAME = ".birdtrace-site.json"
SITE_MARKER_FORMAT = "birdtrace-static-site/1"


class SitePathSafetyError(RuntimeError):
    """输出目录未通过路径安全校验（拒绝任何替换/删除）。"""


def _is_managed_site_dir(p: Path) -> bool:
    """只有带合法 BirdTrace 站点标记的目录才被证明为本程序管理的站点目录。"""
    p = Path(p)
    try:
        if not p.is_dir() or is_reparse_point(p):
            return False
        m = p / SITE_MARKER_NAME
        if not m.is_file() or is_reparse_point(m):
            return False
        if m.stat().st_size > 4096:
            return False
        doc = json.loads(m.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (isinstance(doc, dict)
            and doc.get("format") == SITE_MARKER_FORMAT
            and doc.get("app") == "BirdTrace")


def _site_marker_doc() -> dict:
    return {"format": SITE_MARKER_FORMAT, "app": "BirdTrace",
            "version": 1,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S")}


def _protected_site_roots(lib) -> list[tuple[str, Path]]:
    """图库根目录 + 所有照片所在目录（规范化后）；查询失败一律拒绝。"""
    roots: list[tuple[str, Path]] = []
    root = getattr(lib, "root", None)
    if root is not None:
        roots.append(("library_root", canonical_path(root)))
    try:
        _cur = lib.conn.execute("SELECT path, file_hash FROM photos")
        try:
            rows = _cur.fetchall()
        except AttributeError:
            rows = list(_cur)
    except Exception as exc:
        raise SitePathSafetyError(
            t("无法读取图库照片路径，拒绝生成站点：%s",
              "Cannot read library photo paths; refusing to build site: %s")
            % exc) from exc
    for row in rows:
        try:
            path = row["path"]
        except Exception:
            path = None
        if not path:
            continue
        try:
            d = canonical_path(Path(path).parent)
        except Exception as exc:
            raise SitePathSafetyError(
                t("无法解析照片路径 %s，拒绝生成站点：%s",
                  "Cannot resolve photo path %s; refusing to build site: %s")
                % (path, exc)) from exc
        roots.append(("photo_dir", d))
    seen = set()
    out = []
    for label, r in roots:
        k = norm_key(r)
        if k in seen:
            continue
        seen.add(k)
        out.append((label, r))
    return out


def _assert_disjoint_from_library(lib, path: Path, what: str = "output"):
    for label, r in _protected_site_roots(lib):
        rel = path_relation(path, r)
        if rel != "disjoint":
            if rel == "same":
                reason = t("目标是图库目录或照片目录本身",
                           "target is the library root or a photo directory")
            elif rel == "ancestor":
                reason = t("目标包含图库或照片目录（危险的上级目录）",
                           "target contains the library or a photo directory "
                           "(dangerous parent directory)")
            else:
                reason = t("目标位于图库或照片目录内部",
                           "target is inside the library or a photo directory")
            raise SitePathSafetyError(
                "%s: %s (%s %s)" % (
                    t("拒绝使用不安全的站点输出目录", "Refusing unsafe site output folder"),
                    reason, label, r))


def _validate_site_destination(lib, dest, *, require_managed_if_nonempty: bool = True) -> Path:
    """P0-01：在任何改名/替换/删除前验证输出目录安全性。

    拒绝：图库根/照片目录/其上级/下级、盘符或文件系统根、symlink/junction
    目标本身、无法证明归属的非空目录。返回规范化后的真实路径。
    """
    raw = Path(dest)
    if not str(raw).strip():
        raise SitePathSafetyError(
            t("站点输出目录为空", "Site output folder is empty"))
    if os.path.lexists(str(raw)) and is_reparse_point(raw):
        raise SitePathSafetyError(
            t("站点输出目录不能是符号链接/junction：%s",
              "Site output folder cannot be a symlink/junction: %s") % raw)
    dest_p = canonical_path(raw)
    if is_root_path(dest_p):
        raise SitePathSafetyError(
            t("拒绝使用驱动器根目录或文件系统根目录作为站点输出：%s",
              "Refusing drive root or filesystem root as site output: %s")
            % dest_p)
    if os.path.lexists(str(dest_p)) and is_reparse_point(dest_p):
        raise SitePathSafetyError(
            t("站点输出目录不能是符号链接/junction：%s",
              "Site output folder cannot be a symlink/junction: %s") % dest_p)
    parent = dest_p.parent
    if not parent.is_dir():
        raise SitePathSafetyError(
            t("站点输出目录的上级目录不存在或不可用：%s",
              "Parent of site output folder does not exist or is unavailable: %s")
            % parent)
    _assert_disjoint_from_library(lib, dest_p)
    # 工作目录/旧目录都必须是 dest.parent 的直接子项；检查 parent 自身与库不重叠、
    # 且不是文件系统根（dest.parent 可为库的兄弟目录的父目录，这是允许的）。
    if os.path.lexists(str(dest_p)):
        if is_reparse_point(dest_p) or not dest_p.is_dir():
            raise SitePathSafetyError(
                t("站点输出目标不是普通目录：%s",
                  "Site output target is not a normal directory: %s") % dest_p)
        try:
            nonempty = next(dest_p.iterdir(), None) is not None
        except OSError as exc:
            raise SitePathSafetyError(
                t("无法读取站点输出目录：%s", "Cannot read site output folder: %s")
                % exc) from exc
        if nonempty and require_managed_if_nonempty and not _is_managed_site_dir(dest_p):
            raise SitePathSafetyError(
                t("目标目录非空且没有 BirdTrace 站点标记，拒绝替换/删除：%s",
                  "Target folder is non-empty and lacks a BirdTrace site marker; "
                  "refusing to replace/delete: %s") % dest_p)
    return dest_p


def _stale_swap_dirs(dest: Path) -> list[Path]:
    try:
        return sorted(dest.parent.glob(f".{dest.name}.old-*"),
                      key=lambda p: p.stat().st_mtime_ns)
    except OSError:
        return []


def _cleanup_target_valid(p: Path, expected_ident) -> bool:
    """D1: 清理/移动前重验目录身份+非 reparse+托管站点标记。"""
    try:
        if expected_ident is None or not os.path.lexists(str(p)):
            return False
        if is_reparse_point(p) or not p.is_dir():
            return False
        if dir_identity(p) != expected_ident:
            return False
        return bool(_is_managed_site_dir(p))
    except OSError:
        return False


def _cleanup_stale_managed(dest: Path, stale: Path, expected_ident) -> bool:
    """D1: 带身份复核的旧托管站点清理（防检查与删除之间目标被替换）。

    先复核 stale 身份/标记 → 改名到唯一临时名 → 再次复核身份（改名竞态
    也能发现）→ 最后复核后 rmtree；任一步身份不符则尝试恢复原名并保留，
    绝不删除无法证明归属的目录。返回是否完成清理。
    """
    if not _cleanup_target_valid(stale, expected_ident):
        return False
    tomb = dest.parent / f".{dest.name}.cleanup-{uuid.uuid4().hex[:8]}"
    if os.path.lexists(str(tomb)):
        return False
    try:
        os.rename(stale, tomb)
    except OSError:
        return False
    if not _cleanup_target_valid(tomb, expected_ident):
        # 改名前后目录身份变化：恢复回原名，不删除
        try:
            if not os.path.lexists(str(stale)):
                os.rename(tomb, stale)
        except OSError:
            pass
        return False
    if not _cleanup_target_valid(tomb, expected_ident):
        try:
            if not os.path.lexists(str(stale)):
                os.rename(tomb, stale)
        except OSError:
            pass
        return False
    try:
        shutil.rmtree(tomb)
        return True
    except OSError:
        try:
            if os.path.lexists(str(tomb)) and not os.path.lexists(str(stale)):
                os.rename(tomb, stale)
        except OSError:
            pass
        return False


def _recover_interrupted_swap(dest: Path):
    """恢复上次中断的替换；只恢复/清理带站点标记的 BirdTrace 目录，
    绝不删除任意用户目录。D1: 清理/改名均二次校验目录身份（TOCTOU）。"""
    dest = canonical_path(dest)
    try:
        if not dest.parent.is_dir():
            return
    except OSError:
        return
    parent_ident = dir_identity(dest.parent)
    olds = _stale_swap_dirs(dest)
    managed = []
    for p in olds:
        try:
            if p.is_dir() and not is_reparse_point(p) and _is_managed_site_dir(p):
                ident = dir_identity(p)
                if ident is not None:
                    managed.append((p, ident))
        except OSError:
            pass
    if os.path.lexists(dest):
        if not _is_managed_site_dir(dest):
            return
        for stale, ident in managed:
            if norm_key(stale) == norm_key(dest):
                continue
            _cleanup_stale_managed(dest, stale, ident)
        return
    if managed:
        cand, ident = managed[-1]
        # D1: 恢复改名同样复核父目录/候选身份/目标仍不存在
        try:
            if (dir_identity(dest.parent) != parent_ident
                    or os.path.lexists(str(dest))
                    or not _cleanup_target_valid(cand, ident)):
                return
            os.rename(cand, dest)
            if (not _cleanup_target_valid(dest, ident)
                    or dir_identity(dest.parent) != parent_ident):
                # 竞态被替换：尽力恢复候选路径，不覆盖/不删除
                try:
                    if not os.path.lexists(str(cand)):
                        os.rename(dest, cand)
                except OSError:
                    pass
        except OSError:
            pass


def _swap_site_dir(work: Path, dest: Path, lib=None, *,
                   expected_dest_identity=None,
                   expected_parent_identity=None):
    """把完整构建好的 work 目录整体替换 dest（失败恢复旧 dest）。

    P0-01：work 必须带站点标记；非空 dest 必须是已证明的 BirdTrace 站点目录
    （空目录除外）；改名前后核对父目录/目标/工作目录身份与标记；检查后目标
    被替换时拒绝操作并恢复原状；回滚失败时保留旧目录不删除。
    """
    work = canonical_path(work)
    dest = canonical_path(dest)
    if is_root_path(dest) or is_root_path(work):
        raise SitePathSafetyError(
            t("拒绝在驱动器/文件系统根目录执行站点替换",
              "Refusing site swap at a drive/filesystem root"))
    if is_reparse_point(work) or is_reparse_point(dest):
        raise SitePathSafetyError(
            t("站点替换源/目标不能是符号链接或 junction",
              "Site swap source/target cannot be symlink or junction"))
    if norm_key(work.parent) != norm_key(dest.parent):
        raise SitePathSafetyError(
            t("站点临时构建目录必须与目标目录同父目录",
              "Site temp build folder must share parent with target"))
    if norm_key(work) == norm_key(dest):
        raise SitePathSafetyError(
            t("站点临时构建目录不能与目标目录相同",
              "Site temp build folder cannot equal target"))
    if not work.is_dir() or not _is_managed_site_dir(work):
        raise SitePathSafetyError(
            t("拒绝替换：临时构建目录缺少有效 BirdTrace 站点标记",
              "Refusing swap: temp build folder lacks a valid BirdTrace site marker"))
    if lib is not None:
        _assert_disjoint_from_library(lib, work, "work")
        dest = _validate_site_destination(lib, dest)

    parent_ident = dir_identity(dest.parent)
    if (expected_parent_identity is not None
            and parent_ident != expected_parent_identity):
        raise SitePathSafetyError(
            t("站点输出目录的上级目录在检查后发生变化，已中止",
              "Parent of site output changed after validation; aborted"))

    dest_exists = os.path.lexists(str(dest))
    dest_ident = None
    dest_managed = False
    dest_empty = False
    if dest_exists:
        if is_reparse_point(dest) or not dest.is_dir():
            raise SitePathSafetyError(
                t("站点输出目标不是普通目录：%s",
                  "Site output target is not a normal directory: %s") % dest)
        dest_ident = dir_identity(dest)
        dest_managed = _is_managed_site_dir(dest)
        try:
            dest_empty = next(dest.iterdir(), None) is None
        except OSError as exc:
            raise SitePathSafetyError(
                t("无法读取站点输出目录：%s", "Cannot read site output folder: %s")
                % exc) from exc
        if (not dest_managed and not dest_empty):
            raise SitePathSafetyError(
                t("目标目录非空且没有 BirdTrace 站点标记，拒绝替换/删除：%s",
                  "Target folder is non-empty and lacks a BirdTrace site marker; "
                  "refusing to replace/delete: %s") % dest)
        if expected_dest_identity is not None and dest_ident != expected_dest_identity:
            raise SitePathSafetyError(
                t("站点输出目标在检查后已被替换，已中止",
                  "Site output target changed after validation; aborted"))
    elif expected_dest_identity is not None:
        raise SitePathSafetyError(
            t("站点输出目标在检查后发生变化（原目标消失），已中止",
              "Site output target changed after validation (target disappeared); "
              "aborted"))
    work_ident = dir_identity(work)

    def _recheck_before_rename():
        if dir_identity(dest.parent) != parent_ident:
            raise SitePathSafetyError(
                t("站点输出父目录在检查后发生变化，已中止",
                  "Parent of site output changed after validation; aborted"))
        if dir_identity(work) != work_ident or is_reparse_point(work) \
                or not _is_managed_site_dir(work):
            raise SitePathSafetyError(
                t("站点临时构建目录在检查后发生变化，已中止",
                  "Site temp build folder changed after validation; aborted"))
        if dest_exists:
            if not os.path.lexists(str(dest)):
                raise SitePathSafetyError(
                    t("站点输出目标在检查后消失，已中止",
                      "Site output target disappeared after validation; aborted"))
            if dir_identity(dest) != dest_ident or is_reparse_point(dest):
                raise SitePathSafetyError(
                    t("站点输出目标在检查后已被替换，已中止",
                      "Site output target changed after validation; aborted"))
        elif os.path.lexists(str(dest)):
            raise SitePathSafetyError(
                t("站点输出目标在检查后出现，已中止",
                  "Site output target appeared after validation; aborted"))
        if lib is not None:
            _validate_site_destination(lib, dest)

    _recheck_before_rename()
    old = None
    if dest_exists:
        old = dest.parent / f".{dest.name}.old-{uuid.uuid4().hex[:8]}"
        if os.path.lexists(str(old)):
            raise SitePathSafetyError(
                t("旧站点备份目录名冲突：%s", "Old site backup path collision: %s") % old)
        os.rename(dest, old)
        # 改名后立即核对被移走的确实是刚才验证过的那个目录（防 TOCTOU）
        try:
            moved_ok = (dir_identity(old) == dest_ident
                        and not is_reparse_point(old)
                        and (_is_managed_site_dir(old)
                             or (dest_empty and next(Path(old).iterdir(), None) is None)))
        except OSError:
            moved_ok = False
        if not moved_ok:
            try:
                if not os.path.lexists(str(dest)):
                    os.rename(old, dest)
            except OSError as rexc:
                raise SitePathSafetyError(
                    t("检测到目标在检查后被替换；恢复原路径失败，现场保留在 %s（%s）",
                      "Target changed after validation; restoring original path "
                      "failed; preserved at %s (%s)") % (old, rexc))
            raise SitePathSafetyError(
                t("检测到目标在检查后被替换，已恢复原状并中止",
                  "Target changed after validation; restored and aborted"))
    try:
        # 最后一道检查紧贴 rename
        _recheck_before_rename_work_only = (
            dir_identity(work) == work_ident
            and not is_reparse_point(work)
            and _is_managed_site_dir(work))
        if not _recheck_before_rename_work_only:
            raise SitePathSafetyError(
                t("站点临时构建目录在替换前发生变化，已中止",
                  "Site temp build folder changed before swap; aborted"))
        os.rename(work, dest)
    except BaseException as exc:
        if old is not None:
            try:
                if not os.path.lexists(str(dest)):
                    os.rename(old, dest)
                else:
                    raise OSError("destination already exists during rollback")
            except OSError as rexc:
                raise SitePathSafetyError(
                    t("站点替换失败且回滚失败：旧站点保留在 %s（%s）；错误：%s",
                      "Site swap failed and rollback failed: old site kept at %s "
                      "(%s); error: %s") % (old, rexc, exc)) from exc
        raise
    # 替换后核对新目录是刚构建的 work 且带标记
    try:
        post_ok = (dir_identity(dest) == work_ident
                   and not is_reparse_point(dest)
                   and _is_managed_site_dir(dest))
    except OSError:
        post_ok = False
    if not post_ok:
        raise SitePathSafetyError(
            t("站点替换后校验失败，已中止（旧目录保留于 %s）",
              "Post-swap verification failed (old folder preserved at %s)") % old)
    if old is not None:
        # 只有仍能证明是替换前同一个目录且带站点标记（或原为空目录）才清理
        try:
            old_ok = (dir_identity(old) == dest_ident
                      and not is_reparse_point(old)
                      and (_is_managed_site_dir(old)
                           or (dest_empty and next(Path(old).iterdir(), None) is None)))
        except OSError:
            old_ok = False
        if old_ok:
            if dest_managed:
                try:
                    shutil.rmtree(old)
                except OSError:
                    pass
            else:
                try:
                    os.rmdir(old)
                except OSError:
                    pass


def _validate_site_tree(dest: Path, *, pages: dict, have: set, have640: set,
                        have1280: set, have1920: set,
                        fixed_shell: set,
                        rep_only: set | None = None) -> dict:
    """校验输出目录 == 唯一引用集清单（无缺失/无多余）。"""
    expected_images = (
        {f"images/{h}.256.webp" for h in have}
        | {f"images/{h}.640.webp" for h in have640}
        | {f"images/{h}.1280.webp" for h in have1280}
        | {f"images/{h}.1920.webp" for h in have1920}
    )
    # 代表照(无公开照片鸟种)只出 256 档, 不要求 1920; 其余上站照片
    # 仍必须每张都有 1920(灯箱档)。
    missing_1920 = sorted((have - have1920) - set(rep_only or ()))
    if missing_1920:
        raise RuntimeError(
            "static site photos missing 1920 tier: %s" % missing_1920[:10])
    expected = set(pages) | set(fixed_shell) | expected_images
    actual = set()
    for p in dest.rglob("*"):
        if p.is_file():
            actual.add(p.relative_to(dest).as_posix())
    missing = sorted(expected - actual)
    extra = sorted(actual - expected)
    if missing or extra:
        raise RuntimeError(
            "static site reference set mismatch: missing=%s extra=%s"
            % (missing[:10], extra[:10]))
    # 文本内具体 images/ 引用必须都真实存在
    ref_bad = []
    ref_re = re.compile(r"images/([A-Za-z0-9_.-]+\.webp)")
    for p in dest.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in (
                ".html", ".css", ".js", ".webmanifest"):
            continue
        try:
            txt = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in ref_re.finditer(txt):
            rel = "images/" + m.group(1)
            if rel not in actual:
                ref_bad.append((p.relative_to(dest).as_posix(), rel))
    if ref_bad:
        raise RuntimeError(
            "static site references missing files: %s" % ref_bad[:10])
    # 当前数据引用集合（gallery.json）必须全部落在实际 256 集合内
    try:
        g = json.loads((dest / "gallery.json").read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError("gallery.json unreadable: %s" % exc) from exc
    data_hashes = set()
    for sp in g.get("species") or []:
        data_hashes |= {p.get("h") for p in sp.get("photos") or []}
        if sp.get("best"):
            data_hashes.add(sp.get("best"))
    for key in ("months", "days", "regions", "tags", "collections"):
        for it in g.get(key) or []:
            data_hashes |= {p.get("h") for p in it.get("photos") or []}
    for y in g.get("years") or []:
        data_hashes |= {b.get("h") for b in y.get("best18") or []}
    data_hashes |= set((g.get("photos_by_h") or {}).keys())
    if (g.get("meta") or {}).get("hero"):
        data_hashes.add(g["meta"]["hero"].get("h"))
    data_hashes.discard(None)
    if not data_hashes <= have:
        raise RuntimeError("gallery references non-published photos: %s"
                           % sorted(data_hashes - have)[:10])
    return {"manifest": sorted(expected), "manifest_count": len(expected),
            "image_count": len(expected_images)}


class SiteBuildCancelled(Exception):
    """用户取消站点构建（临时工作目录已清理，目标目录保持原状）。"""


def build_site(lib, dest: Path, progress=None, cancel_check=None, *,
               site_url: str | None = None) -> dict:
    """原子重建静态站：路径安全校验 → 独立临时目录完整构建 →
    引用集==文件集校验 → 整体替换旧目录（BT-PRIV-001 / V12 §3.5）。
    P0-01：旧目录只在构建+校验全通过后才被替换；任一步失败旧站点不变；
    任何危险目标（图库/照片目录/其上下级/根目录/无标记非空目录）一律拒绝。
    progress(done, total, stage)：stage ∈ collect/images/render，
    done/total 为阶段内计数（images 按张数真实报进度；collect/render
    各报一次起止）；cancel_check() 仅在图片主循环边界调用，返回 True
    抛 SiteBuildCancelled（临时目录随即清理、目标目录保持原状）；
    目录替换(_swap_site_dir)内绝不检查取消、绝不中断。
    site_url: 可选覆盖本次构建使用的站点地址（不写库、仅供本次
    canonical/OG/sitemap/robots 使用）；None 时按库里的 site_url 设置。"""
    dest = _validate_site_destination(lib, dest)
    _recover_interrupted_swap(dest)
    dest = _validate_site_destination(lib, dest)
    parent_ident = dir_identity(dest.parent)
    dest_ident = dir_identity(dest) if os.path.lexists(str(dest)) else None
    work = Path(tempfile.mkdtemp(prefix=f".{dest.name}.build-",
                                 dir=str(dest.parent)))
    work = canonical_path(work)
    work_ident = dir_identity(work)
    try:
        # 不传新参数时保持旧的两参调用形状（兼容既有测试对
        # _build_site_into 的替换桩），行为完全不变
        if progress is None and cancel_check is None and site_url is None:
            ret = _build_site_into(lib, work)
        else:
            ret = _build_site_into(lib, work, progress=progress,
                                   cancel_check=cancel_check,
                                   site_url=site_url)
        # 构建期间目标可能被替换/创建；_swap_site_dir 内还会再次完整校验
        _swap_site_dir(work, dest, lib=lib,
                       expected_dest_identity=dest_ident,
                       expected_parent_identity=parent_ident)
    except BaseException:
        # 取消/任何异常: 清掉临时工作目录, 不在目标目录旁留残骸
        try:
            if (os.path.lexists(str(work)) and dir_identity(work) == work_ident
                    and not is_reparse_point(work)):
                shutil.rmtree(work, ignore_errors=True)
        except OSError:
            pass
        raise
    ret["dest"] = str(dest)
    ret["files"] = sum(1 for x in dest.rglob("*") if x.is_file())
    return ret


def _build_site_into(lib, dest: Path, progress=None, cancel_check=None, *,
                     site_url: str | None = None) -> dict:
    """生成多页静态站到指定目录(调用方 build_site 已提供干净临时目录)。
    返回统计(verify 用)。
    progress(done, total, stage): collect=site_data 取数与引用集合计算,
    images=图片输出主循环(按张数真实报进度), render=之后的页面/数据
    文件渲染; cancel_check 仅在图片主循环边界调用, 返回 True 抛
    SiteBuildCancelled。
    site_url: 非 None 时覆盖本次构建的站点地址（不写库）；空/非法按
    库里的 site_url 回退，仍为空则用中性占位。"""
    from urllib.parse import quote
    from ..media import ensure_thumbnail

    def _tick(stage: str, done: int, total: int):
        if progress:
            progress(done, total, stage)

    _tick("collect", 0, 1)
    data = lib.site_data()
    dest = Path(dest)
    img_dir = dest / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    # 年度页小地图(构建期预渲染 SVG 字符串, JS 切年份注入)。
    # 验收修正(WS-12 同规则): 该年份没有任何省市数据(provinces 行均无省
    # 映射, 如国家级 region "CN")时不渲染——全白中国地图像没加载出来;
    # 置空后由 app.js 渲染「照片没有省市信息」说明。有省映射照旧出图。
    try:
        from .china_geo import region_province_name as _yrpn
        _yrid_name = _yrpn()
    except Exception:
        _yrid_name = {}
    for y in data.get("years") or []:
        has_prov = (any(_yrid_name.get(p.get("region"))
                        for p in y.get("provinces") or [])
                    if _yrid_name else bool(y.get("provinces")))
        y["map"] = _map_svg(y.get("provinces") or []) if has_prov else ""

    # ---- 站点设置(Step5 才有设置界面; get_setting 空默认即可用) ----
    # 留空/非法时用中性占位，不再回退到维护者站点；canonical/OG/sitemap/
    # robots 全部从这里这一个 site_url 取值。构建期覆盖(同步首次部署已知
    # 正式网址)优先于库设置，但不写库（确认部署成功后才由 site_sync 回写）。
    override_url = _normalize_site_url(site_url) if site_url is not None else ""
    site_url = (override_url
                or _normalize_site_url(lib.get_setting("site_url", ""))
                or SITE_URL_PLACEHOLDER)
    hero = data["meta"].get("hero")
    hero_h = (hero or {}).get("h") or ""

    # ---- 构建期代表照离线回退(P1-8) ----
    # 先按原图是否仍在磁盘预选可用代表照: best 离线时优先用同鸟种仍在
    # 线的公开照片; 公开照片全离线再查「当前公开候选范围」内的回退候选
    # (site_public_eligible 按照片 × 当前鸟种记录判定, 不含 pending/低星/
    # reject)。预选发生在引用集合/档位计算之前, 保证回退代表照正常出档;
    # 实际落盘仍由 _prune_missing(have) 最终裁决。
    paths: dict[str, str | None] = {}
    for r in lib.conn.execute("SELECT path, file_hash FROM photos"):
        if r["file_hash"]:
            paths.setdefault(r["file_hash"], r["path"])

    _src_cache: dict[str, bool] = {}

    def _src_ok(h: str) -> bool:
        if h not in _src_cache:
            src = paths.get(h)
            _src_cache[h] = bool(src and Path(src).is_file())
        return _src_cache[h]

    fb_codes: list[str] = []
    for sp in data["species"]:
        best = sp.get("best") or ""
        if best and _src_ok(best):
            continue
        survivor = next((p["h"] for p in sp.get("photos") or []
                         if _src_ok(p["h"])), "")
        if survivor:
            sp["best"] = survivor
        elif best:
            fb_codes.append(sp["code"])
    rep_candidates: dict[str, list] = {}
    if fb_codes:
        try:
            rep_candidates = lib.site_rep_fallback_candidates(fb_codes)
        except Exception:
            rep_candidates = {}
        for sp in data["species"]:
            code = sp.get("code") or ""
            if code not in fb_codes:
                continue
            cand = ""
            for c in (rep_candidates.get(code) or []):
                ch = c.get("h") if isinstance(c, dict) else str(c or "")
                if not _src_ok(ch):
                    continue
                ch = _rep_candidate_hash(c, code, {ch})
                if ch:
                    cand = ch
                    break
            sp["best"] = cand

    # ---- 引用集合: 256 全量 ----
    # 第5项(2026-12-19): 无公开照片鸟种的代表照只用于图鉴卡片/生涯
    # 清单缩略图 → 只进 need 出 256 档, 不出 640/1280/1920(不扩大公开面,
    # 也不进灯箱/精选); 其余公开照片仍按原档位出图。
    published: set[str] = set()
    for sp in data["species"]:
        published |= {p["h"] for p in sp["photos"]}
    rep_only: set[str] = {
        sp.get("best") for sp in data["species"]
        if sp.get("best") and sp.get("best") not in published}
    need: set[str] = {data["meta"]["hero"]["h"]} if hero else set()
    need |= rep_only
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

    # ---- 档位(规格§四 + 收口与长远 WP-M M4): 256全量; 640=best∪月墙∪
    # best18∪封面(显示用); 1280=鸟种详情大图(s.best)+hero(首屏/og);
    # 1920=全部上站照片(灯箱一律取 1920)。1280 档不再给 4★/保留/十八图
    # 出——灯箱走 1920 后它只剩 s.best 一处显示用途, 能省则省。 ----
    bests = {sp["best"] for sp in data["species"]
             if sp.get("best") and sp["best"] not in rep_only}
    mid: set[str] = set(bests)
    for m in data["months"]:
        mid |= {p["h"] for p in m.get("photos") or []}
    for y in data.get("years") or []:
        mid |= {b["h"] for b in y.get("best18") or [] if b.get("h")}
    for c in data.get("collections") or []:
        if c.get("cover"):
            mid.add(c["cover"])
    mid -= rep_only
    big: set[str] = set(bests)
    if hero:
        big.add(hero_h)
    big -= rep_only

    _tick("collect", 1, 1)
    need_sorted = sorted(need)
    n_need = len(need_sorted)
    _tick("images", 0, n_need)
    n_thumb = n_mid = n_web = n_xl = 0
    have: set[str] = set()       # 256 档实际落盘(全站引用档)
    have640: set[str] = set()
    have1280: set[str] = set()
    have1920: set[str] = set()   # M4: 每张上站照片都有 1920(灯箱档)
    for i, h in enumerate(need_sorted):
        if cancel_check is not None and cancel_check():
            raise SiteBuildCancelled()    # 仅在循环边界检查取消
        src = paths.get(h)
        if not src or not Path(src).is_file():
            _tick("images", i + 1, n_need)
            continue                      # 原图离线: 跳过, 不虚构
        tp = ensure_thumbnail(lib.root, src, h, 256)
        if tp:
            (img_dir / f"{h}.256.webp").write_bytes(Path(tp).read_bytes())
            n_thumb += 1
            have.add(h)
        else:
            _tick("images", i + 1, n_need)
            continue                      # 无 256 = 无引用(策略§四)
        if h in rep_only:                 # 仅代表照用途: 只出 256 缩略图
            _tick("images", i + 1, n_need)
            continue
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
        # M4: 全量出 1920 大图(hero 已在 need 里, 不再单独出)
        tx = ensure_thumbnail(lib.root, src, h, 1920)
        if tx:
            (img_dir / f"{h}.1920.webp").write_bytes(Path(tx).read_bytes())
            n_xl += 1
            have1920.add(h)
        _tick("images", i + 1, n_need)

    _tick("render", 0, 1)
    # 修破图: 未落盘的照片从数据整体剔除, 引用与 images/ 落盘一致
    data, n_pruned = _prune_missing(data, have,
                                    rep_candidates=rep_candidates)
    # big 标志按实际落盘收敛(1280 档=鸟种详情大图/hero 的显示依据)
    pbh = data.get("photos_by_h")
    if isinstance(pbh, dict):
        for h, v in pbh.items():
            v["big"] = 1 if h in have1280 else 0
    m = data["meta"]
    n_species = len(data["species"])

    # 生涯清单数据(第7项): 与软件内生涯页同源 lifer_feed()(编号/首见
    # 时间 + 首见照片的省级地区; 绝不取 spot_name/GPS/精确坐标)。
    try:
        lifers_all = lib.lifer_feed()
    except Exception:
        try:
            lifers_all = lib.lifers()
        except Exception:
            lifers_all = []
    default_rid = (lib.get_setting("default_region") or "GLOBAL").strip()
    extra_rids = ([default_rid]
                  if default_rid and default_rid != "GLOBAL" else [])
    extra_rids += [li.get("region_id") for li in lifers_all
                   if li.get("region_id")]
    Lf = _labels_flat(data, extra_rids)  # 构建期文案(当前语言)
    L = _labels_both(data, extra_rids)   # window.L 双语(app.js 用)
    lang = "zh" if _zh() else "en"
    creator = (m.get("creator") or "").strip()
    site_title = m.get("site_title") or creator or "BirdTrace"
    custom_tag = (m.get("tagline") or "").strip()
    tagline = custom_tag or Lf["taglineDefault"]
    tag_attr = '' if custom_tag else ' data-i18n="tagline"'
    foot_bits = []
    if creator:
        foot_bits.append(f"© {_e(creator)}")
        if site_title and site_title != creator:
            foot_bits.append(_e(site_title))
    elif site_title:
        foot_bits.append(f"© {_e(site_title)}")
    # WP-SITE2(16.4): 「由 BirdTrace 生成」的 BirdTrace 链到项目主页,
    # 旁边加不抢眼的下载链接; 均新窗口打开。含 <a> 不能用 data-i18n
    # (applyI18nText 会整段重写 textContent), 改用 data-l 双语并建。
    gen_link = (f'<a href="{_e(PROJECT_URL)}" target="_blank" '
                f'rel="noopener">BirdTrace</a>')
    foot_bits.append(
        _bi(f'{_e(L["zh"]["genByPre"])} {gen_link} {_e(L["zh"]["genByPost"])}',
            f'{_e(L["en"]["genByPre"])} {gen_link}'))
    foot_bits.append(
        f'<a class="dl" href="{_e(DOWNLOAD_URL)}" target="_blank" '
        f'rel="noopener">{_bi(_e(L["zh"]["download"]),
                              _e(L["en"]["download"]))}</a>')
    foot = " · ".join(foot_bits)
    cp_notice = (data.get("about", {}).get("copyright", {})
                 .get("copyright_notice") or "").strip()
    if cp_notice:
        foot += f'<br><span class="cp-note">{_e(cp_notice)}</span>'
    hero_after_h = (m.get("hero") or {}).get("h") or ""
    og_default = (f"images/{hero_after_h}.1280.webp"
                  if hero_after_h and hero_after_h in have1280 else "")

    # gallery.js: 数据 + 双语标签(经典 script, file:// 也能用)
    (dest / "gallery.js").write_text(
        "window.G=" + _js_json(data) + ";\n"
        "window.L=" + _js_json(L) + ";\n",
        encoding="utf-8")
    # 原 gallery.json 保留(外部消费/调试)
    (dest / "gallery.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")
    for name in ("style.css", "app.js"):
        src = _TMPL / name
        if src.is_file():
            (dest / name).write_bytes(src.read_bytes())

    pages = {}

    # WS-14(W-S1/S2): 脚本渲染的四个页面(图鉴/详情/年度/作品集)渲染前
    # 只给中性「加载中」占位 + noscript 说明——不再预置「这一年还没有
    # 记录。」之类结论性空态(慢网/爬虫/脚本禁用时不再闪现错误信息)。
    # 脚本被禁用时「加载中」有误导(什么都不会加载了), 用 noscript 样式
    # 把它藏掉, 只留一句说明。
    pending = (
        f'<div class="empty js-only">{_bi(_e(L["zh"]["loading"]), _e(L["en"]["loading"]))}</div>'
        '<noscript><style>.js-only{display:none}</style><div class="empty">'
        f'{_bi(_e(L["zh"]["needJs"]), _e(L["en"]["needJs"]))}</div></noscript>')

    def page(name: str, on: str, body: str, title: str, desc: str,
             og: str | None = None):
        pk = name[:-5] if name.endswith(".html") else name
        html = _shell(body=body, on=on, title=title, desc=desc, path=name,
                      site_url=site_url,
                      og_image=og or og_default, foot=foot, lang=lang, L=Lf,
                      page_key=pk)
        (dest / name).write_text(html, encoding="utf-8")
        pages[name] = len(html)
        return html

    # ---- 首页(构建期渲染精选/统计/年度速览/最近, 爬虫可见) ----
    # 策展排序(拍板#4): curated 优先, 次键=现有顺序(aesthetic×confidence)——
    # site_data 已按最美排序, Python 稳定排序保序
    Lz, Le = L["zh"], L["en"]
    # 第5项: 代表照(无公开照片鸟种)只用于图鉴卡片+生涯清单缩略图, 不进
    # 首页精选鸟种/精华墙——首页只展示有公开照片的鸟种卡片。
    feat = sorted([s for s in data["species"] if s.get("photos")],
                  key=lambda s: -s.get("curated", 0))
    feat_html = "".join(_card_html(s, L, lang) for s in feat[:12])
    hx, hy = _hero_pos(m)
    idx_body = _render_body("index.html", {
        "__HX__": hx,
        "__HY__": hy,
        "__HERO_IMG__": _hero_img(m, n_xl > 0),
        "__SITE_TITLE__": _e(site_title),
        "__TAG_ATTR__": tag_attr,
        "__TAGLINE__": _e(tagline),
        "__STATS__": _stats_html(m, Lf),
        "__HERO_CREDIT__": _hero_credit(m),
        "__L_FEATURED__": _e(Lf["featured"]),
        "__EY_FEATURED__": _e(Lf["eyFeatured"]),
        "__L_ALL__": _e(Lf["all"]),
        "__FEATURED__": feat_html,
        "__FEATURED_WORKS__": _featured_works_html(
            data.get("featured") or [], L, pbh, lang),
        "__YEAR_BRIEF__": _year_brief_html(
            (data.get("years") or [None])[0], L, lang),
        "__L_RECENT__": _e(Lf["recent"]),
        "__EY_RECENT__": _e(Lf["eyRecent"]),
        "__L_TIMELINE__": _e(Lf["timeline"]),
        "__RECENT__": _recent_html(data["months"], L, pbh, lang),
    })
    page("index.html", "index", idx_body,
         t(f"{site_title} · BirdTrace", f"{site_title} · BirdTrace"),
         Lf["description"])

    # ---- 图鉴(JS 渲染筛选; 胶囊行构建期出壳) ----
    gal_body = _render_body("gallery.html", {
        "__PENDING__": pending,
        "__L_GALLERY__": _e(Lf["gallery"]),
        "__EY_GALLERY__": _e(Lf["eyGallery"]),
        "__COUNT__": _bi(f'{n_species} {_e(Lz["species"])}',
                         f'{n_species} {_e(Le["species"])}'),
        "__L_SEARCH__": _e(Lf["search"]),
        "__L_SORT__": _e(Lf["sort"]),
        "__L_SORTBEST__": _e(Lf["sortBest"]),
        "__L_SORTMOST__": _e(Lf["sortMost"]),
        "__L_SORTNEW__": _e(Lf["sortNew"]),
    })
    page("gallery.html", "gallery", gal_body,
         f"{Lf['gallery']} · BirdTrace", Lf["description"])

    page("species.html", "gallery",
         _render_body("species.html", {"__PENDING__": pending}),
         f"{Lf['gallery']} · BirdTrace", Lf["description"])

    # ---- 时间轴(构建期: 年→月→日) ----
    tml_body = _render_body("timeline.html", {
        "__L_TIMELINE__": _e(Lf["timeline"]),
        "__EY_TIMELINE__": _e(Lf["eyTimeline"]),
        "__COUNT__": _bi(
            f'{m["photos"]} {_e(Lz["unit"])} · {len(data["months"])} {_e(Lz["monthUnit"])}',
            f'{m["photos"]} {_e(Le["unit"])} · {len(data["months"])} {_e(Le["monthUnit"])}'),
        "__TIMELINE__": _timeline_html(data, L, lang),
    })
    page("timeline.html", "timeline", tml_body,
         f"{Lf['timeline']} · BirdTrace", Lf["description"])

    # ---- 地区(构建期) ----
    # WS-12(W-V10): 照片没有任何省市信息时不渲染地图(全白中国地图像
    # 未加载), 改为一句说明 + 保留地区列表。
    try:
        from .china_geo import region_province_name as _rpn
        rid_name = _rpn()
        has_prov = any(rid_name.get(r.get("region"))
                       for r in data.get("regions") or [])
    except Exception:
        has_prov = bool(data.get("regions"))
    if has_prov:
        map_block = f'<div class="mapbox">{_map_svg(data["regions"], L, lang)}</div>'
    else:
        map_block = (f'<div class="empty" data-i18n="noProvinces">'
                     f'{_e(Lf["noProvinces"])}</div>')
    rgn_body = _render_body("regions.html", {
        "__L_REGIONS__": _e(Lf["regions"]),
        "__EY_REGIONS__": _e(Lf["eyRegions"]),
        "__PRIVACY__": _e(Lf["privacy"]),
        "__MAP_BLOCK__": map_block,
        "__REGION_ROWS__": _region_rows(data, L, lang),
        "__L_PRIVACY_NOTE__": _e(Lf["privacyNote"]),
    })
    page("regions.html", "regions", rgn_body,
         f"{Lf['regions']} · BirdTrace", Lf["privacyNote"])

    # ---- 年度回顾(JS 按 ?y= 切换) ----
    ychips = "".join(f'<a class="chip" href="year.html?y={_e(_url_part(y["y"]))}">'
                     f'{_e(y["y"])}</a>' for y in data.get("years") or [])
    yb_body = _render_body("year.html", {
        "__PENDING__": pending,
        "__L_YEAR__": _e(Lf["year"]),
        "__EY_YEAR__": _e(Lf["eyYear"]),
        "__YCHIPS__": ychips,
    })
    page("year.html", "year", yb_body,
         f"{Lf['year']} · BirdTrace", Lf["description"])

    # ---- 作品集(JS 按 ?c= 切换) ----
    col_body = _render_body("collection.html", {
        "__PENDING__": pending,
        "__L_COLLECTION__": _e(Lf["collection"]),
        "__EY_COLLECTION__": _e(Lf["eyCollection"]),
    })
    page("collection.html", "", col_body,
         f"{Lf['collection']} · BirdTrace", Lf["description"])

    # ---- 关于(构建期) ----
    ab_html = _about_html(data.get("about") or {},
                          m.get("creator") or "", site_title, Lf)
    ab_body = _render_body("about.html", {
        "__L_ABOUT__": _e(Lf["about"]),
        "__EY_ABOUT__": _e(Lf["eyAbout"]),
        "__ABOUT__": ab_html,
        "__L_SOFTWARE__": _e(Lf["softwareCard"]),
        "__L_SWINTRO__": _e(Lf["softwareIntro"]),
        "__L_DOWNLOADWIN__": _e(Lf["downloadWin"]),
        "__L_PROJECTHOME__": _e(Lf["projectHome"]),
        "__PROJECT_URL__": _e(PROJECT_URL),
        "__DOWNLOAD_URL__": _e(DOWNLOAD_URL),
    })
    page("about.html", "about", ab_body,
         f"{Lf['about']} · BirdTrace", Lf["description"])

    # ---- 生涯清单(构建期渲染; 数据与软件内生涯页同口径 lifer_feed(),
    # 缩略图优先用站点已上站最早照片, 无公开照片用代表照/占位图;
    # 行内地区只到省级; WP-WEB 16.2 + 第7项) ----
    life_list_html, life_chips = _life_html(lifers_all, data, L, lang)
    life_body = _render_body("life.html", {
        "__L_LIFE__": _e(Lf["life"]),
        "__EY_LIFE__": _e(Lf["eyLife"]),
        "__COUNT__": _bi(_e(Lf["lifeTotalFmt"].format(n=len(lifers_all))),
                         _e(Le["lifeTotalFmt"].format(n=len(lifers_all)))),
        "__YCHIPS__": life_chips,
        "__LIFELIST__": life_list_html,
    })
    page("life.html", "life", life_body,
         f"{Lf['life']} · BirdTrace", Lf["description"])

    # ---- 404 ----
    nf_body = _render_body("404.html", {
        "__L_NOTFOUND__": _e(Lf["notFound"]),
        "__L_BACKHOME__": _e(Lf["backHome"]),
    })
    page("404.html", "", nf_body, f"404 · BirdTrace",
         Lf["notFound"], og=og_default)

    # ---- SEO: favicon / robots / sitemap ----
    logo = assets_dir() / "brand" / "logo.png"
    seo_icon_names: list[str] = []
    if logo.is_file():
        try:
            from PIL import Image as _Img
            im = _Img.open(logo).convert("RGBA")
            for size, nm in ((32, "favicon-32.png"), (180, "favicon-180.png")):
                im.resize((size, size), _Img.LANCZOS).save(dest / nm)
                seo_icon_names.append(nm)
        except Exception:
            seo_icon_names = []

    # ---- PWA(收口与长远 WP-WEB 16.2): 192/512 图标 + manifest + sw ----
    # 图标源图 = assets/brand/logo.png(505x520, 仓库无 >=512 正方源图):
    # 贴到 max 边长方形透明画布居中再缩, 只缩不放。源图缺失则跳过,
    # manifest 里相应条目一并省略。
    icons_meta: list[dict] = []
    if logo.is_file():
        try:
            from PIL import Image as _Img2
            im2 = _Img2.open(logo).convert("RGBA")
            side = max(im2.size)
            canvas = _Img2.new("RGBA", (side, side), (0, 0, 0, 0))
            canvas.paste(im2, ((side - im2.width) // 2,
                               (side - im2.height) // 2))
            written = []
            for size, nm in ((192, "icon-192.png"), (512, "icon-512.png")):
                canvas.resize((size, size), _Img2.LANCZOS).save(dest / nm)
                written.append((size, nm))
            icons_meta = [{"src": nm, "sizes": f"{s}x{s}",
                           "type": "image/png"} for s, nm in written]
        except Exception:
            icons_meta = []

    def _json_val(s: str) -> str:
        """JSON 字符串值(去首尾引号), 填进 manifest 模板占位符。"""
        return json.dumps(s, ensure_ascii=False)[1:-1]

    m_title = site_title or "BirdTrace"
    m_tmpl = (_TMPL / "manifest.webmanifest").read_text(encoding="utf-8")
    (dest / "manifest.webmanifest").write_text(_fill(m_tmpl, {
        "__LANG__": lang,
        "__SITE_TITLE__": _json_val(m_title),
        "__SITE_SHORT__": _json_val(m_title[:12]),
        "__SITE_DESC__": _json_val(Lf["description"]),
        "__ICONS__": json.dumps(icons_meta, ensure_ascii=False),
    }), encoding="utf-8")
    # sw 预缓存外壳: 全部页面 HTML + 样式/脚本/数据 + 图标 + manifest
    # (gallery.json 为外部消费/调试副本, 页面不加载, 不预缓存省流量;
    # 访问到仍会按 .json 规则缓存更新)
    sw_ver = f"v{time.time_ns()}"
    shell_files = sorted(pages) + ["style.css", "app.js", "gallery.js",
                                   "manifest.webmanifest",
                                   "favicon-32.png", "favicon-180.png",
                                   "icon-192.png", "icon-512.png"]
    shell_files = [f for f in shell_files if (dest / f).is_file()]
    sw_tmpl = (_TMPL / "sw.js").read_text(encoding="utf-8")
    (dest / "sw.js").write_text(_fill(sw_tmpl, {
        "__SW_VERSION__": sw_ver,
        "__PRECACHE__": json.dumps(shell_files, ensure_ascii=False),
    }), encoding="utf-8")
    (dest / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {site_url}/sitemap.xml\n",
        encoding="utf-8")
    day = time.strftime("%Y-%m-%d")
    locs = ["index.html", "gallery.html", "species.html", "timeline.html",
            "regions.html", "life.html", "about.html"]
    locs += [f"year.html?y={quote(str(y['y']), safe='')}" for y in data.get("years") or []]
    locs += [f"collection.html?c={quote(str(c['id']), safe='')}"
             for c in data.get("collections") or []]
    # locs 的查询值已逐项 URL 编码（year/collection）；这里只做 XML 转义，
    # 避免二次编码或恶意 id 注入。
    urls = "".join(
        f"<url><loc>{_e(site_url)}/{_e(lo)}</loc>"
        f"<lastmod>{day}</lastmod></url>" for lo in locs)
    (dest / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{urls}</urlset>", encoding="utf-8")
    (dest / "_redirects").write_text("# no SPA fallback\n", encoding="utf-8")
    # P0-01: 站点所有权标记；后续只有带此标记的非空目录才允许被整体替换
    (dest / SITE_MARKER_NAME).write_text(
        json.dumps(_site_marker_doc(), ensure_ascii=False), encoding="utf-8")

    # ---- 唯一引用集清单校验（BT-PRIV-001）：输出文件集合必须恰等于
    # 「gallery.json 引用到的图片档位 + 页面/固定外壳 + 实际生成的图标」。
    fixed_shell = {"gallery.js", "gallery.json", "manifest.webmanifest",
                   "sw.js", "robots.txt", "sitemap.xml", "_redirects",
                   SITE_MARKER_NAME}
    for nm in ("style.css", "app.js"):
        if (_TMPL / nm).is_file():
            fixed_shell.add(nm)
    fixed_shell.update(seo_icon_names)
    fixed_shell.update(ic["src"] for ic in icons_meta)
    manifest_info = _validate_site_tree(
        dest, pages=pages, have=have, have640=have640,
        have1280=have1280, have1920=have1920, fixed_shell=fixed_shell,
        rep_only=rep_only)
    _tick("render", 1, 1)

    # ---- 文件数与剔除统计(收口与长远 WP-M M4) ----
    # files=站点目录文件总数, files_per_photo=每张照片平均文件数
    # (site_sync 预检 Cloudflare Pages 2万上限用); excluded_* =按原因
    # 被留在库里的张数(互斥计: 拒绝>待定>低星, 只算非视频且有指纹的)。
    n_files = sum(1 for x in dest.rglob("*") if x.is_file())
    excl = lib.conn.execute(
        "SELECT "
        "  SUM(CASE WHEN IFNULL(p.is_video,0)=0 AND p.file_hash IS NOT NULL "
        "            AND p.pick='reject' THEN 1 ELSE 0 END) AS rej, "
        "  SUM(CASE WHEN IFNULL(p.is_video,0)=0 AND p.file_hash IS NOT NULL "
        "            AND IFNULL(p.pick,'')='pending' THEN 1 ELSE 0 END) AS pend, "
        "  SUM(CASE WHEN IFNULL(p.is_video,0)=0 AND p.file_hash IS NOT NULL "
        "            AND IFNULL(p.pick,'') NOT IN ('reject','pending') "
        "            AND IFNULL(p.rating,0) IN (1,2) THEN 1 ELSE 0 END) AS low "
        "FROM photos p").fetchone()
    return {"species": n_species, "photos": m["photos"],
            "thumb": n_thumb, "mid": n_mid, "web": n_web, "xl": n_xl,
            "dest": str(dest), "pages": len(pages),
            "months": len(data["months"]), "pruned": n_pruned,
            "excluded_species": m.get("excluded_species", 0),
            "files": n_files,
            "files_per_photo": (round(n_files / m["photos"], 2)
                                if m["photos"] else 0.0),
            "excluded_pending": int(excl["pend"] or 0),
            "excluded_low_star": int(excl["low"] or 0),
            "excluded_reject": int(excl["rej"] or 0),
            "manifest_files": manifest_info["manifest"],
            "manifest_count": manifest_info["manifest_count"],
            "image_files": manifest_info["image_count"]}


def _hero_pos(m: dict) -> tuple[int, int]:
    hero = m.get("hero") or {}
    fx, fy = hero.get("fx"), hero.get("fy")
    hx = round(fx * 100) if isinstance(fx, (int, float)) else 62
    hy = round(fy * 100) if isinstance(fy, (int, float)) else 50
    return hx, hy
