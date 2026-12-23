# -*- coding: utf-8 -*-
"""静态图库站 v2 验证。
Step 2 版: 数据层全量断言(v2 schema/口径/置信门/破图剔除/隐私/空库)。
页面/SEO/档位断言随 Step 3/4 实现就位后补齐(标注 STEP3/STEP4)。
夹具: 3真图鸟种 + 离线原图 + 视频 + reject(高星) + 低置信独种。
[17](2026-12-13, WP-WEB 16.2): 生涯清单页 life.html + PWA(manifest/
sw.js/图标/注册脚本)断言; 10 页口径。
[18](2026-12-13, WP-SITE2 16.4): 页脚项目主页/下载链接(noopener) +
关于页软件介绍卡; 页脚 generatedBy 改为 data-l 双语内嵌 <a>(不再
data-i18n, 旧整串断言同步改写)。
[19](2026-12-14, 用户: 连拍都给了五星会重复): 连拍组去重墙——鸟种墙
姊妹帧垫尾不丢片(count/灯箱可达性不变), 月墙/日墙候选表按组去重再
截断, 12张同组5★不再霸一整面墙。"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}
TOKEN_RE = re.compile(r"__[A-Z0-9_]+__")


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def _flat(s: str) -> str:
    """压缩空白后比较(样式表断言用, 规则跨行排版不影响匹配)。"""
    return s.replace(" ", "").replace("\n", "")


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt
    app = QApplication(sys.argv)
    app.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    from app import theme, i18n
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    D = PROJ / "data/_site_check"
    SITE_OUT = PROJ / "data/_site_check_out"   # P0-01: 站点输出须与图库目录不相交
    for _d in (D, SITE_OUT):
        if _d.exists():
            shutil.rmtree(_d)
    D.mkdir(parents=True)
    SITE_OUT.mkdir(parents=True)
    from app.db import Library
    import app.media as media
    lib = Library(D)
    lib.fill_species()
    # 版权默认(真实库必有署名): about 版权块/页脚/站名回落都用它
    lib.copyright_defaults_set(creator="测试摄影师",
                               copyright_notice="未经许可不得转载。")
    lib.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) "
        "VALUES('copy',?,'CN-AH',7)", (str(D / "src"),))
    bid = lib.conn.execute("SELECT id FROM batches LIMIT 1").fetchone()["id"]

    def _pick_code(kw):
        return lib.conn.execute(
            "SELECT code FROM species WHERE en LIKE ? LIMIT 1",
            (kw,)).fetchone()["code"]

    codes = [_pick_code(k) for k in
             ("%kingfisher%", "%mallard%", "%gray heron%")]
    code_lowconf = _pick_code("%sparrow%")     # 第4鸟种: 只有一张低置信
    IMGS = ["Alcedo_atthis.jpg", "Anas_platyrhynchos.jpg",
            "Ardea_cinerea.jpg"]

    def add_photo(src: Path, code: str, conf: float, dt: str,
                  rating: int = 0, pick: str = "") -> tuple[int, str]:
        from PIL import Image
        w, h = Image.open(src).size
        pid = lib.add_photo(str(src), media.file_hash(src),
                            src.stat().st_size, src.stat().st_mtime, w, h, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)", (pid, dt))
        lib.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,"
            "source) VALUES(?,?,1,?,'detect')", (pid, code, conf))
        lib.conn.execute("UPDATE photos SET rating=?, pick=? WHERE id=?",
                         (rating, pick, pid))
        return pid

    pids, hashes = [], {}
    for i, img in enumerate(IMGS):                       # 3 张正常上站
        p = D / f"b{i}.jpg"
        shutil.copy(PROJ / "data/test_images" / img, p)
        pid = add_photo(p, codes[i], 0.9, f"2026-05-20 0{i + 8}:00:00")
        lib.set_aesthetic(pid, 7.0 + i)
        pids.append(pid)
        hashes[pid] = media.file_hash(p)
    # 写入品牌+含品牌前缀型号 EXIF, 验证机身名不重复品牌
    lib.conn.execute(
        "UPDATE exif SET make=?, model=? WHERE photo_id=?",
        ("Canon", "Canon EOS R7", pids[0]))
    # 第4张: 同鸟种, 入库后删原图(模拟离线) → _prune_missing 剔除
    # 合成图运行时自造(不落 data/test_images, 免污染 smoke_test 目录遍历)
    p4 = D / "b3.jpg"
    from PIL import Image as _PImage
    _PImage.new("RGB", (940, 640), (200, 150, 60)).save(p4, quality=88)
    pid4 = add_photo(p4, codes[0], 0.9, "2026-05-21 09:00:00")
    lib.set_aesthetic(pid4, 1.0)     # 低分: 不抢 hero(它会被离线剔除)
    hashes[pid4] = media.file_hash(p4)
    # 第5张: 视频(is_video=1) → 数据层剔除
    p5 = D / "b4.jpg"
    _PImage.new("RGB", (980, 660), (150, 90, 170)).save(p5, quality=88)
    pid5 = add_photo(p5, codes[1], 0.9, "2026-05-22 09:00:00")
    lib.conn.execute("UPDATE photos SET is_video=1 WHERE id=?", (pid5,))
    hashes[pid5] = media.file_hash(p5)
    # 第6张: reject 且 rating=5 → 剔除且不得有 1280 档
    p6 = D / "b5.jpg"
    _PImage.new("RGB", (960, 650), (60, 150, 140)).save(p6, quality=88)
    pid6 = add_photo(p6, codes[2], 0.9, "2026-05-23 09:00:00",
                     rating=5, pick="reject")
    lib.set_aesthetic(pid6, 9.5)
    hashes[pid6] = media.file_hash(p6)
    # 第7张: 低置信未确认, 独占鸟种 → 整种不上站
    p7 = D / "b6.jpg"
    _PImage.new("RGB", (1000, 670), (170, 60, 110)).save(p7, quality=88)
    pid7 = add_photo(p7, code_lowconf, 0.3, "2026-05-24 09:00:00")
    lib.set_aesthetic(pid7, 8.0)
    hashes[pid7] = media.file_hash(p7)

    sp = lib.create_spot("测试私密点", 31.23, 121.47)
    lib.set_photos_spot(pids + [pid4, pid5, pid6, pid7], sp)
    lib.conn.commit()
    p4.unlink()                                          # 现在才删(模拟离线)

    # 标签 + 作品集(含空标签: 不应进数据)
    tid = lib.tag_create("飞行")
    lib.tag_create("空标签")
    for pid in pids[:2]:
        lib.conn.execute(
            "INSERT INTO photo_tags(tag_id,photo_id) VALUES(?,?)", (tid, pid))
    cid = lib.collection_create("精选")
    lib.collection_set_photos(cid, lib.collection_photos_of(cid) + pids)
    lib.conn.commit()

    import app.core.static_site as static_site
    from app.core.static_site import build_site
    dest = SITE_OUT / "site"
    rendered_tmpls: set[str] = set()
    _orig_render_body = static_site._render_body

    def _track_render_body(name: str, mapping: dict | None = None) -> str:
        rendered_tmpls.add(name)
        return _orig_render_body(name, mapping)

    static_site._render_body = _track_render_body
    try:
        ret = build_site(lib, dest)
    finally:
        static_site._render_body = _orig_render_body
    gjs = (dest / "gallery.js").read_text(encoding="utf-8")
    g = json.loads((dest / "gallery.json").read_text(encoding="utf-8"))

    # ---------- [1] 结构(静态站v2: 9页+SEO文件) ----------
    print("[1] 结构")
    expected = ["index.html", "gallery.html", "species.html",
                "timeline.html", "regions.html", "life.html",
                "year.html", "collection.html", "about.html", "404.html"]
    check(all((dest / n).is_file() for n in expected),
          f"10 页齐(新增 life.html, WP-WEB) ({ret.get('pages')})")
    check(all((dest / n).is_file() for n in
              ("style.css", "app.js", "gallery.js", "gallery.json",
               "robots.txt", "sitemap.xml", "favicon-32.png",
               "favicon-180.png", "_redirects")),
          "样式/脚本/数据/SEO 文件齐")
    leftover = []
    for n in expected:
        hits = TOKEN_RE.findall((dest / n).read_text(encoding="utf-8"))
        if hits:
            leftover.extend((n, h) for h in hits)
    check(not leftover, f"模板占位符零残留 ({leftover[:3]})")
    check("window.G=" in gjs and "window.L=" in gjs, "gallery.js 注入数据+标签")

    # ---------- [2] 标签(双语: zh/en 键一致 + app.js 的 T.* 全存在) ----------
    print("[2] 标签")
    from app.core.static_site import LABELS
    L = json.loads(gjs.split("window.L=", 1)[1].rstrip(";\n"))
    check(set(L) == {"zh", "en", "regions_zh", "regions_en"},
          f"window.L 双语结构 ({sorted(L)})")
    zh_k, en_k = set(L["zh"]), set(L["en"])
    check(zh_k == en_k == set(LABELS),
          f"zh/en 键与 LABELS 一致 (差 {list(zh_k ^ set(LABELS))[:4]})")
    appjs = (dest / "app.js").read_text(encoding="utf-8")
    used = set(re.findall(r"T\.([a-zA-Z_0-9]+)", appjs))
    missing = sorted(k for k in used if k not in zh_k)
    check(not missing, f"app.js 引用的 T.* 键全部存在 (缺 {missing})")
    check(L["zh"].get("gallery") and L["en"].get("timeline"),
          "导航/页面标签已本地化")
    check(L["regions_zh"].get("中国·安徽") == "中国·安徽"
          and L["regions_en"].get("中国·安徽"),
          f"地区名双语可查 ({L['regions_en'].get('中国·安徽')})")
    new_label_keys = ("tierCommon", "tierFairly", "tierUncommon", "tierRare",
                      "tierVagrant", "notice", "creditLine",
                      "monthUnit", "tagPrefix", "backGallery",
                      "life", "eyLife", "lifeTotalFmt", "emptyLife")
    check(all(L["zh"].get(k) and L["en"].get(k) for k in new_label_keys),
          f"LABELS {len(new_label_keys)} 个新键在 zh/en 两套均存在")

    # ---------- [3] 破图零残留 ----------
    print("[3] 破图零残留")
    h_dead, h_video, h_reject, h_lowconf = (hashes[pid4], hashes[pid5],
                                            hashes[pid6], hashes[pid7])
    bad = {h_dead, h_video, h_reject, h_lowconf}

    def _all_photo_hashes(data):
        out = set()
        for s in data.get("species") or []:
            out |= {p["h"] for p in s.get("photos") or []}
        for key in ("months", "days", "regions", "tags", "collections"):
            for it in data.get(key) or []:
                out |= {p["h"] for p in it.get("photos") or []}
        for y in data.get("years") or []:
            out |= {b["h"] for b in y.get("best18") or []}
        return out

    referenced = _all_photo_hashes(g)
    check(not (referenced & bad),
          f"离线/视频/reject/低置信 hash 不被引用 ({referenced & bad})")
    img_files = {p.name.split(".")[0] for p in (dest / "images").glob("*.256.webp")}
    check(referenced <= img_files,
          f"被引用 hash 全有 256 文件 (缺 {sorted(referenced - img_files)})")
    check(ret.get("pruned", 0) >= 2, f"pruned 计数 ({ret.get('pruned')})")
    check(h_dead not in g.get("photos_by_h", {}) 
          and h_video not in g.get("photos_by_h", {}),
          "photos_by_h 不含被剔除照片")

    # ---------- [4] 口径 ----------
    print("[4] 口径")
    ok_inv = all(sum(s["months"]) == s["count"] == len(s["photos"])
                 for s in g["species"])
    check(ok_inv, "每鸟种 sum(months)==count==len(photos)")
    check(sum(m["n"] for m in g["months"]) == g["meta"]["photos"],
          f"sum(months[].n)==meta.photos ({sum(m['n'] for m in g['months'])}"
          f"=={g['meta']['photos']})")
    check(sum(r["n"] for r in g["regions"]) >= g["meta"]["photos"],
          "sum(regions[].n)>=meta.photos")
    check(all((not s["best"])
              or s["best"] in {p["h"] for p in s["photos"]}
              for s in g["species"]),
          "有公开照片时 best 在 photos 清单里; 无照片种 best 为空(占位)")
    webs_reject = (dest / "images" / f"{h_reject}.1280.webp").exists()
    check(not webs_reject, "reject 高星照片无 1280 档")
    check(g["meta"]["photos"] == 3, f"meta.photos==3 ({g['meta']['photos']})")

    # ---------- [5] 置信门 ----------
    print("[5] 置信门")
    codes_in = {s["code"] for s in g["species"]}
    sp_low = next((s for s in g["species"] if s["code"] == code_lowconf), None)
    check(sp_low is not None and sp_low["count"] == 0
          and sp_low["best"] == "" and sp_low["photos"] == [],
          "有记录但无公开照片的鸟种进图鉴: count=0/best空/占位 (第5项)")
    check(len(g["species"]) == len(lib.lifers()) == 4,
          f"图鉴鸟种数=有记录鸟种数 ({len(g['species'])}/{len(lib.lifers())})")
    check(all(s["code"] in codes_in for s in g["species"]),
          "低置信独占鸟种以占位卡片呈现, 不发布其照片")
    check(g["meta"].get("excluded_species", 0) >= 1,
          f"excluded_species>=1 ({g['meta'].get('excluded_species')})")

    # ---------- [6] 档位(规格§四 + WP-M M4: 256全量/640代表/1280鸟种详情
    # 大图(s.best)+hero/1920=每张上站照片) ----------
    print("[6] 档位")
    n256 = len(list((dest / "images").glob("*.256.webp")))
    n640 = len(list((dest / "images").glob("*.640.webp")))
    n1280 = len(list((dest / "images").glob("*.1280.webp")))
    n1920 = len(list((dest / "images").glob("*.1920.webp")))
    # 预期: 256=上站照片数; 640=best∪月墙∪best18∪封面∩have; 1280=photos_by_h
    # big==1(含 prune 顺延同步, M4 后=鸟种best+hero); 1920=每张上站照片
    mids = {s["best"] for s in g["species"]
            if s.get("best") and s.get("photos")}
    for mm in g["months"]:
        mids |= {p["h"] for p in mm["photos"]}
    for y in g["years"]:
        mids |= {b["h"] for b in y["best18"]}
    for c in g["collections"]:
        if c.get("cover"):
            mids.add(c["cover"])
    have = {p.name.split(".")[0] for p in (dest / "images").glob("*.256.webp")}
    exp640 = len(mids & have)
    bigs = {h for h, v in g["photos_by_h"].items() if v["big"] == 1}
    exp1280 = len(bigs & have)
    exp1920 = len(have)
    check(n256 == len(referenced),
          f"256 数==上站照片数 ({n256}=={len(referenced)})")
    check(n640 == exp640, f"640 数==代表/月墙/best18/封面 ({n640}=={exp640})")
    check(n1280 == exp1280, f"1280 数==big 清单 ({n1280}=={exp1280})")
    check(n1920 == exp1920,
          f"1920 数==每张上站照片(WP-M M4) ({n1920}=={exp1920})")
    bigs_1920 = {h for h in referenced
                 if (dest / "images" / f"{h}.1920.webp").is_file()}
    check(bigs_1920 == referenced,
          f"每张上站照片都有 1920 大图文件 (缺 {sorted(referenced - bigs_1920)[:3]})")
    check(ret["thumb"] == n256 and ret["mid"] == n640
          and ret["web"] == n1280 and ret["xl"] == n1920,
          f"返回统计 thumb/mid/web/xl ({ret['thumb']}/{ret['mid']}/"
          f"{ret['web']}/{ret['xl']})")

    # ---------- [7] 隐私 ----------
    print("[7] 隐私")
    rgn = (dest / "regions.html").read_text(encoding="utf-8")
    check("测试私密点" not in rgn and "测试私密点" not in gjs,
          "鸟点名不进站点")
    bad_keys = ['"spot"', '"lat"', '"lon"', '"path"', '"gps"', '"artist"',
                '"pick_note"']
    hit_keys = [k for k in bad_keys if k in gjs]
    check(not hit_keys, f"隐私键名不出现 ({hit_keys})")
    all_site_text = {
        p.name: p.read_text(encoding="utf-8")
        for p in sorted(dest.iterdir())
        if p.is_file() and p.suffix in (".html", ".css", ".js")
    }
    leak = [(fn, pat) for fn, txt in all_site_text.items()
            for pat in (":\\", "/Users/", "/home/",
                      PROJ.parent.name, Path.home().name, "file://")   # 上级目录名与当前用户名动态取, 不写死
            if pat in txt]
    check(not leak, f"全站 html/css/js 无本机路径片段 ({leak[:4]})")

    # ---------- [7b] v2 schema ----------
    print("[7b] v2 schema")
    s0 = g["species"][0]
    need_sp = {"code", "cn", "en", "sci", "family", "order", "iucn", "py",
               "ini", "cat", "count", "first", "last", "regions",
               "rarity_tier", "rarity_score", "rarity_region", "months",
               "best", "curated", "photos"}
    check(need_sp <= set(s0), f"species 字段齐 (缺 {need_sp - set(s0)})")
    check(set(s0["photos"][0]) == {"h", "d", "r", "k", "w", "ht", "ex"},
          f"photos 元素键 {set(s0['photos'][0])}")
    check(isinstance(s0["regions"], list) and s0["regions"],
          f"species.regions 数组 ({s0['regions']})")
    check(s0["curated"] == 0 and all(isinstance(s["curated"], int)
                                     for s in g["species"]), "curated 整数")
    check(s0["rarity_tier"] is None and s0["rarity_score"] is None,
          "GLOBAL 默认地区无稀有度")
    check(set(g) >= {"meta", "species", "months", "days", "years", "regions",
                     "tags", "collections", "about", "photos_by_h"},
          f"顶层键齐 (缺 { {'meta','species','months','days','years','regions','tags','collections','about','photos_by_h'} - set(g)})")
    m0 = g["months"][0]
    check({"ym", "n", "ns", "photos"} <= set(m0) and m0["ns"] == 3,
          f"months[].ns ({m0.get('ns')})")
    check(len(m0["photos"]) == 3 and all(p.get("d") for p in m0["photos"]),
          "月墙带日期")
    d0 = g["days"][0]
    check({"d", "n", "sp", "photos"} <= set(d0) and d0["n"] == 3,
          f"days[0] ({d0['d']} n={d0['n']} sp={len(d0['sp'])})")
    y0 = g["years"][0]
    check(y0["y"] == "2026" and len(g["years"]) == 1, "years[2026]")
    check(y0["photos"] >= g["meta"]["photos"],
          f"年度口径含全部记录 ({y0['photos']}>={g['meta']['photos']})")
    check(isinstance(y0["best18"], list) and isinstance(y0["lifers"], list)
          and isinstance(y0["provinces"], list), "years 三块齐")
    check("spots" not in json.dumps(y0), "years 无 spots 键")
    r0 = g["regions"][0]
    check({"region", "name", "n", "ns", "photos"} <= set(r0)
          and r0["ns"] >= 1 and r0["photos"], "regions 增强(ns+墙)")
    t0 = g["tags"][0]
    check(t0["name"] == "飞行" and t0["n"] == 2
          and t0["photos"][0].get("code"), "tags n+code")
    check(len(g["tags"]) == 1, "空标签剔除")
    c0 = g["collections"][0]
    check({"id", "name", "n", "species", "first", "last", "cover", "photos"}
          <= set(c0), f"collections 增强 ({set(c0)})")
    check(c0["n"] == 3 and c0["species"] == 3, "collections 统计")
    ab = g["about"]
    check({"bio", "gear", "hours", "copyright"} <= set(ab)
          and len(ab["hours"]) == 24, "about 结构")
    check(set(ab["copyright"]) == {"creator", "copyright_owner",
                                   "copyright_notice", "credit_line",
                                   "rights_usage_terms"}, "版权五字段")
    pbh = g["photos_by_h"]
    check(len(pbh) == 3 and all(
        {"cn", "en", "code", "d", "region", "r", "ex", "big"} <= set(v)
        for v in pbh.values()), f"photos_by_h ({len(pbh)} 项)")
    best_hs = {s["best"] for s in g["species"]}
    check(all(v["big"] == 1 for h, v in pbh.items() if h in best_hs),
          "代表照 big=1")
    hero = g["meta"]["hero"]
    check(hero and {"w", "h_px", "fx", "fy"} <= set(hero),
          f"hero 焦点字段 ({hero})")
    check(g["meta"]["provinces"] == 1, "meta.provinces")
    check(g["meta"]["site_title"] == g["meta"]["creator"],
          f"site_title 回落署名 ('{g['meta']['site_title']}')")

    # ---------- [9] 构建期渲染(爬虫可见) ----------
    print("[9] 构建期渲染")
    idx = (dest / "index.html").read_text(encoding="utf-8")
    check('<b>3</b>' in idx.replace(" ", ""), "首页统计来自真实数据(3 作品)")
    check('class="card"' in idx, "首页精选为构建期渲染(卡片在 HTML 里)")
    check("data-i18n=" in idx, "首页含 i18n 切换锚")
    tml = (dest / "timeline.html").read_text(encoding="utf-8")
    check(tml.count('class="yearh"') >= 1, "时间轴: 年份大标题")
    check(tml.count('class="mgroup"') >= 1, "时间轴: 月份分组")
    check("<details" in tml, "时间轴: 日级 details 展开")
    check('class="mwall"' in tml and "2026-05" in tml, "时间轴: 月墙+日期")
    m_msp = re.search(r'<div class="msp">(.*?)</div>', tml, re.S)
    check(m_msp is not None
          and all(html.unescape(s["cn"]) in html.unescape(m_msp.group(1))
                  for s in g["species"] if s["photos"]),
          "时间轴: 月份级列出当月全部鸟种名(去重全名)")
    m_dsp = re.search(r'<span class="dsp">(.*?)</span>', tml, re.S)
    check(m_dsp is not None
          and all(html.unescape(s["cn"]) in html.unescape(m_dsp.group(1))
                  for s in g["species"] if s["photos"]),
          "时间轴: 日级列出当天全部鸟种名")
    imgs_tml = re.findall(r'<img\b[^>]*>', tml)
    check(imgs_tml and all('loading="lazy"' in x for x in imgs_tml),
          f"时间轴: 缩略图全部 lazy 按需加载 ({len(imgs_tml)} 张)")
    rgn = (dest / "regions.html").read_text(encoding="utf-8")
    check(rgn.count("<path") >= 30, f"地区: 省界路径 ({rgn.count('<path')})")
    check('class="dot"' in rgn, "地区: 点位(省域中心)")
    check('class="rwall"' in rgn, "地区: 鸟种封面墙")
    check('href="gallery.html?r=' in rgn, "地区: 可点击链接")
    ab = (dest / "about.html").read_text(encoding="utf-8")
    check('class="ab-sec cp"' in ab, "关于: 版权块")
    yb = (dest / "year.html").read_text(encoding="utf-8")
    check('id="ybody"' in yb and 'id="ychips"' in yb, "年度页壳")
    co = (dest / "collection.html").read_text(encoding="utf-8")
    check('id="cbody"' in co, "作品集页壳")

    # ---------- [10] SEO ----------
    print("[10] SEO")
    seo_bad = []
    og_bad = []
    for n in expected:
        h = (dest / n).read_text(encoding="utf-8")
        for token in ("og:title", "og:image", "twitter:card",
                      'rel="canonical"', 'rel="icon"'):
            if token not in h:
                seo_bad.append((n, token))
        m_og = re.search(r'<meta property="og:image" content="([^"]*)"', h)
        og_val = m_og.group(1) if m_og else ""
        m_rel = re.search(r"(images/[^\"'\s]+)", og_val)
        if not m_rel or not (dest / m_rel.group(1)).is_file():
            og_bad.append((n, og_val))
    check(not seo_bad, f"9 页 SEO meta 齐 ({seo_bad[:3]})")
    check(not og_bad, f"每页 og:image 指向文件真实存在 ({og_bad[:3]})")
    sm = (dest / "sitemap.xml").read_text(encoding="utf-8")
    locs = sm.count("<loc>")
    # 6 基础页 + life.html(WP-WEB 生涯清单) + 年份页 + 作品集页
    exp_locs = 7 + len(g["years"]) + len(g["collections"])
    check(locs == exp_locs, f"sitemap 条数 {locs}=={exp_locs}")
    check("Sitemap:" in (dest / "robots.txt").read_text(encoding="utf-8"),
          "robots.txt 含 Sitemap")

    # ---------- [10b] 导航高亮 / data-i18n / 最近记录 / 时间轴 / 页脚 / 空壳 / 机身 ----------
    print("[10b] 静态站 v2 专项检查")

    def _on_links(page_html: str):
        m_nav = re.search(r'<header class="nav">(.*?)</header>', page_html, re.S)
        m_tab = re.search(r'<nav class="tabbar">(.*?)</nav>', page_html, re.S)
        nav_on = re.findall(r'<a\b[^>]*class="on"[^>]*>.*?</a>',
                            m_nav.group(1) if m_nav else "", re.S)
        tab_on = re.findall(r'<a\b[^>]*class="on"[^>]*>.*?</a>',
                            m_tab.group(1) if m_tab else "", re.S)
        return nav_on, tab_on

    y_nav_on, y_tab_on = _on_links(yb)
    check(len(y_nav_on) == 1 and 'href="year.html"' in y_nav_on[0]
          and len(y_tab_on) == 0,
          f"year.html 仅顶导年度回顾高亮、底栏无高亮 (nav={len(y_nav_on)} tab={len(y_tab_on)})")
    c_nav_on, c_tab_on = _on_links(co)
    nf = (dest / "404.html").read_text(encoding="utf-8")
    n_nav_on, n_tab_on = _on_links(nf)
    check(not c_nav_on and not c_tab_on and not n_nav_on and not n_tab_on,
          "collection.html 与 404.html 顶导/底栏均无高亮")

    def _check_i18n_eq(site_dir: Path, L_map: dict, lang_key: str):
        tag_re = re.compile(
            r'<([a-zA-Z0-9]+)\b[^>]*\bdata-i18n="([^"]+)"[^>]*>([^<]*)</\1>')
        mismatches = []
        month_keys = []
        nested_bad = []
        for fn in expected:
            txt = (site_dir / fn).read_text(encoding="utf-8")
            all_k = re.findall(r'\bdata-i18n="([^"]+)"', txt)
            for k in all_k:
                if k.startswith("month_"):
                    month_keys.append((fn, k))
            leaves = tag_re.findall(txt)
            if len(leaves) != len(all_k):
                nested_bad.append((fn, len(leaves), len(all_k)))
            for _tag, k, inner in leaves:
                exp_txt = L_map[lang_key].get(k)
                got_txt = html.unescape(inner)
                if exp_txt is None or got_txt != exp_txt:
                    mismatches.append((fn, k, got_txt, exp_txt))
        return mismatches, month_keys, nested_bad

    mm_zh, mk_zh, nb_zh = _check_i18n_eq(dest, L, "zh")
    check(not mm_zh and not nb_zh,
          f"中文构建全部 data-i18n 文本与 L.zh 逐字相等 ({mm_zh[:3]} {nb_zh[:3]})")
    check(not mk_zh, f"不存在 data-i18n='month_*' ({mk_zh[:3]})")

    check('<a class="rentry"' not in idx, "最近记录不再使用 <a class='rentry'>")
    rthumbs = re.findall(r'<div class="rthumbs"([^>]*)>(.*?)</div>', idx, re.S)
    exp_recent = min(len(g["months"]), 3)
    btn_re = re.compile(
        r'<button class="ph"[^>]*\bdata-h="[^"]+"[^>]*><img[^>]*></button>')
    rthumbs_ok = (len(rthumbs) == exp_recent and exp_recent >= 1
                  and all("data-list" in attrs
                          and btn_re.findall(body)
                          and btn_re.sub("", body).strip() == ""
                          for attrs, body in rthumbs))
    check(rthumbs_ok,
          f"最近记录 .rthumbs 全带 data-list 且子元素全为 button.ph[data-h] (n={len(rthumbs)})")
    rinfo_bs = re.findall(r'<a class="rinfo"[^>]*><b>(.*?)</b>', idx, re.S)
    check(len(rinfo_bs) == exp_recent
          and all('data-l="zh"' in b and 'data-l="en"' in b for b in rinfo_bs),
          f"最近记录 .rinfo b 含成对 data-l=zh/en ({len(rinfo_bs)}=={exp_recent})")

    mwalls = re.findall(r'<div\b[^>]*class="mwall"[^>]*>', tml)
    dthumbs = re.findall(r'<div\b[^>]*class="dthumbs"[^>]*>', tml)
    check(bool(mwalls) and all("data-list" in x for x in mwalls)
          and bool(dthumbs) and all("data-list" in x for x in dthumbs),
          f"时间轴 .mwall({len(mwalls)}) 与 .dthumbs({len(dthumbs)}) 全带 data-list")

    m_foot = re.search(r"<footer>(.*?)</footer>", idx, re.S)
    foot_html = m_foot.group(1) if m_foot else ""
    # WP-SITE2: generatedBy 改为「由 <a>BirdTrace</a> 生成」(data-l 双语,
    # 不再用 data-i18n——applyI18nText 的 textContent 会抹掉内嵌 <a>)
    gen_a = (f'<a href="{static_site.PROJECT_URL}" target="_blank" '
             f'rel="noopener">BirdTrace</a>')
    dl_a = (f'<a class="dl" href="{static_site.DOWNLOAD_URL}" '
            f'target="_blank" rel="noopener">')
    check(foot_html.count("测试摄影师") == 1 and "©" in foot_html
          and gen_a in foot_html and dl_a in foot_html
          and 'data-l="zh">由 ' in foot_html
          and "生成</span>" in foot_html
          and 'data-l="en">Generated by ' in foot_html,
          "页脚 creator 不重复、含 ©、BirdTrace 链接与下载链接(noopener)")

    # WS-14(W-S1/S2): 渲染前占位改为中性「加载中」+ noscript, 不再预置
    # 结论性空态文案(「这一年还没有记录。」/「作品集不存在。」);
    # 脚本禁用时「加载中」被 noscript 样式隐藏, 只留一句说明
    check(re.search(
        r'<div id="ybody"><div class="empty js-only">.*?加载中….*?</div>'
        r'<noscript><style>\.js-only\{display:none\}</style><div class="empty">',
        yb, re.S) is not None,
        "year.html #ybody 渲染前是中性加载占位 + noscript 说明")
    check("emptyYear" not in yb and "emptyCollection" not in co,
          "渲染前不再预置结论性空态(emptyYear/emptyCollection 只由 JS 渲染)")
    check(re.search(
        r'<div id="cbody"><div class="empty js-only">.*?加载中….*?</div>'
        r'<noscript><style>\.js-only\{display:none\}</style><div class="empty">',
        co, re.S) is not None,
        "collection.html #cbody 渲染前是中性加载占位 + noscript 说明")
    gal_txt = (dest / "gallery.html").read_text(encoding="utf-8")
    sp_txt = (dest / "species.html").read_text(encoding="utf-8")
    check('<div class="grid" id="grid"><div class="empty js-only">' in gal_txt
          and "noscript" in gal_txt,
          "gallery.html #grid 渲染前是中性加载占位 + noscript 说明")
    check('id="detail"><div class="empty js-only">' in sp_txt
          and "noscript" in sp_txt,
          "species.html #detail 渲染前是中性加载占位 + noscript 说明")
    check("emptySearchFmt" in appjs and "clearSearch" in appjs
          and "clearFilters" in appjs and "clearfilter" in appjs,
          "app.js 无结果空态带查询词与清除搜索/清除全部筛选/清除筛选逻辑")
    # 验收修正1: 仅筛选(无搜索词)无结果用 emptyFilters, 空引号「」不出现
    check(L["zh"].get("emptyFilters") == "没有符合当前筛选的鸟种。"
          and L["en"].get("emptyFilters")
          == "No species match the current filters.",
          "LABELS emptyFilters(仅筛选无结果) zh/en 成对")
    check("T.emptyFilters" in appjs and "else if (F.q)" in appjs
          and "T.emptySearchFmt" in appjs,
          "app.js 无结果文案按 F.q 分流: 有搜索词带引号, 仅筛选用 emptyFilters")
    # 验收修正3: 灯箱 aria-label 随站点语言 + 英文搜索占位缩短(390px 不截断)
    check('T.lightbox || "Lightbox"' in appjs,
          "灯箱 aria-label 用 T.lightbox(随站点语言)")
    check(LABELS["search"] == ("搜索鸟种 / 拼音 / 英文名",
                              "Search species / pinyin"),
          "英文搜索占位缩短为 Search species / pinyin(390px 放得下)")
    # 验收修正2: 年度页年份小地图条件渲染(无省映射年份不出白地图)
    check("data-i18n=\"noProvinces\"" in appjs and "ymapbox" in appjs
          and "(y.map" in appjs,
          "app.js 年度页: y.map 为空渲染 noProvinces 说明, 有省映射出地图")

    h0 = hashes[pids[0]]
    body0 = (g["photos_by_h"].get(h0, {}).get("ex") or {}).get("body")
    check(body0 == "Canon EOS R7", f"photos_by_h ex.body 去品牌重复 ({body0!r})")
    gear_bodies = [x["name"] for x in (g["about"].get("gear", {}).get("body") or [])]

    def _has_dup_brand(nm: str) -> bool:
        toks = nm.lower().split()
        return len(toks) >= 2 and toks[0] == toks[1]

    check("Canon EOS R7" in gear_bodies
          and all(not _has_dup_brand(x) for x in gear_bodies),
          f"about.gear.body 无品牌重复 ({gear_bodies})")

    # ---------- [10c] 稀有度地区双语 + 英文构建冒烟 ----------
    print("[10c] 稀有度地区双语 + 英文构建冒烟")
    lib.set_setting("default_region", "CN-BJ")
    dest_bj = SITE_OUT / "site_bj"
    build_site(lib, dest_bj)
    g_bj = json.loads((dest_bj / "gallery.json").read_text(encoding="utf-8"))
    gjs_bj = (dest_bj / "gallery.js").read_text(encoding="utf-8")
    L_bj = json.loads(gjs_bj.split("window.L=", 1)[1].rstrip(";\n"))
    rr_list = [s["rarity_region"] for s in g_bj["species"] if s.get("rarity_region")]
    check(bool(rr_list) and all(
        rr in L_bj["regions_zh"] and rr in L_bj["regions_en"] for rr in rr_list),
          f"非空 rarity_region 全部覆盖 regions_zh/regions_en ({set(rr_list)})")
    lib.set_setting("default_region", "GLOBAL")

    dest_en = SITE_OUT / "site_en"
    try:
        i18n.set_lang("en")
        build_site(lib, dest_en)
        gjs_en = (dest_en / "gallery.js").read_text(encoding="utf-8")
        L_en = json.loads(gjs_en.split("window.L=", 1)[1].rstrip(";\n"))
        mm_en, mk_en, nb_en = _check_i18n_eq(dest_en, L_en, "en")
        check(not mm_en and not mk_en and not nb_en,
              f"英文构建全部 data-i18n 文本与 L.en 逐字相等 ({mm_en[:3]} {nb_en[:3]})")
        idx_en = (dest_en / "index.html").read_text(encoding="utf-8")
        m_foot_en = re.search(r"<footer>(.*?)</footer>", idx_en, re.S)
        foot_en = m_foot_en.group(1) if m_foot_en else ""
        check("©" in foot_en and "Generated by" in foot_en
              and f'href="{static_site.PROJECT_URL}"' in foot_en
              and f'href="{static_site.DOWNLOAD_URL}"' in foot_en,
              "英文构建页脚含 © 与英文署名")
    finally:
        i18n.set_lang("zh")

    # ---------- [8] 空库 ----------
    print("[8] 空库")
    D2 = PROJ / "data/_site_check_empty"
    if D2.exists():
        shutil.rmtree(D2)
    D2.mkdir(parents=True)
    lib2 = Library(D2)
    lib2.fill_species()
    dest2 = SITE_OUT / "site_empty"
    ret2 = build_site(lib2, dest2)
    idx2 = (dest2 / "index.html").read_text(encoding="utf-8")
    check('<img class="bg"' not in idx2, "空库 Hero 用渐变(不虚构图片)")
    check("linear-gradient" in idx2, "空库渐变兜底存在")
    g2 = json.loads((dest2 / "gallery.json").read_text(encoding="utf-8"))
    check(g2["meta"]["photos"] == 0 and g2["meta"]["species"] == 0,
          "空库统计 0/0")
    check(g2["months"] == [] and g2["days"] == [] and g2["years"] == []
          and g2["photos_by_h"] == {}, "空库数组全空")
    check(ret2["species"] == 0 and ret2["photos"] == 0, "空库返回统计")
    empty_missing = [
        fn for fn in ("timeline.html", "regions.html", "year.html")
        if 'class="empty"' not in (dest2 / fn).read_text(encoding="utf-8")
    ]
    check(not empty_missing,
          f"空库 时间轴/地区/年度三页均有空状态 ({empty_missing})")
    # WS-7(W-V11): 关于页简介留空时给一句默认介绍, 不再只剩站名+空态
    ab2 = (dest2 / "about.html").read_text(encoding="utf-8")
    check('data-i18n="description"' in ab2
          and 'class="empty"' not in ab2,
          "空库关于页: 简介留空 → 默认介绍(不再预置结论性空态)")
    check((dest2 / "sitemap.xml").is_file()
          and "<urlset" in (dest2 / "sitemap.xml").read_text(encoding="utf-8"),
          "空库 sitemap.xml 仍生成")
    lib2.close()

    # ---------- [11] 返回值 ----------
    print("[11] 返回值")
    need_ret = {"species", "photos", "thumb", "mid", "web", "xl", "dest",
                "pages", "months", "pruned", "excluded_species"}
    check(need_ret <= set(ret), f"返回键齐 (缺 {need_ret - set(ret)})")

    # ---------- [12] 模板驱动 ----------
    print("[12] 模板驱动")
    check(rendered_tmpls == set(expected),
          f"_render_body 覆盖全部 9 个模板 ({len(rendered_tmpls)}/{len(expected)}, "
          f"差 {sorted(rendered_tmpls ^ set(expected))})")
    fill_got = static_site._fill(
        "<h1>__A__</h1><p>__B__</p>", {"__A__": "__B__", "__B__": "OK"})
    check(fill_got == "<h1>__B__</h1><p>OK</p>",
          f"_fill 单次替换防二次替换注入 ({fill_got!r})")

    # ---------- [13] 中英并建 + CSS 切换 ----------
    print("[13] 中英并建 + CSS 切换")
    css_txt = (dest / "style.css").read_text(encoding="utf-8")
    check('html[lang="en"] [data-l="zh"]' in css_txt
          and 'html[lang="zh"] [data-l="en"]' in css_txt
          and 'html[lang="en"] .en[data-i18n]' in css_txt,
          "style.css 含 data-l 与 .en[data-i18n] 切换规则")
    check(".mgroup .mlab span{" not in css_txt
          and ".rinfo span{" not in css_txt
          and ".mgroup .mlab > .msub{" in css_txt
          and ".rinfo > span{" in css_txt,
          "style.css 避免 .mlab/.rinfo 后代 span 与 data-l 串味")
    shell_ok = all(
        "bt-lang" in (dest / fn).read_text(encoding="utf-8")
        and f'<body data-page="{fn[:-5]}">' in (dest / fn).read_text(encoding="utf-8")
        for fn in expected
    )
    check(shell_ok, "全部 9 页含 bt-lang 首绘脚本和 <body data-page=...>")

    def _check_bi_pages(site_dir: Path, label: str):
        nested = []
        pair_bad = []
        for fn in ("index.html", "timeline.html", "regions.html"):
            txt = (site_dir / fn).read_text(encoding="utf-8")
            n_zh = txt.count('data-l="zh"')
            n_en = txt.count('data-l="en"')
            if n_zh == 0 or n_zh != n_en:
                pair_bad.append((fn, n_zh, n_en))
            # 不可嵌套 data-l
            for m_sp in re.finditer(r'<span data-l="(?:zh|en)">(.*?)</span>', txt, re.S):
                if 'data-l="' in m_sp.group(1):
                    nested.append((fn, m_sp.group(1)[:40]))
        check(not pair_bad and not nested,
              f"{label} index/timeline/regions data-l 成对且无嵌套 ({pair_bad} {nested[:2]})")

    _check_bi_pages(dest, "中文构建")
    en_leaks = []
    bad_zh_tokens = ("张", "鸟种", "个月", "中国·")
    for fn in ("index.html", "timeline.html", "regions.html"):
        txt = (dest / fn).read_text(encoding="utf-8")
        for m_en in re.finditer(r'<span data-l="en">(.*?)</span>', txt, re.S):
            seg = m_en.group(1)
            for tok in bad_zh_tokens:
                if tok in seg:
                    en_leaks.append((fn, tok, seg[:40]))
    check(not en_leaks, f"data-l=en 内部无中文残留 ({en_leaks[:3]})")
    check('"标签："' not in appjs and '"返回图鉴"' not in appjs,
          "app.js 无硬编码中文标签文案")
    idx_en_txt = (dest_en / "index.html").read_text(encoding="utf-8")
    check('<html lang="en">' in idx_en_txt, "英文构建 <html lang='en'>")
    _check_bi_pages(dest_en, "英文构建")

    # ---------- [14] 地区张数 ----------
    print("[14] 地区张数")
    ok_rc = all(
        isinstance(s.get("rc"), dict)
        and set(s["rc"]) == set(s["regions"])
        and sum(s["rc"].values()) == s["count"]
        for s in g["species"])
    check(ok_rc, "每鸟种 rc: dict 且键集合==regions 且 sum(rc)==count")
    sp_dead = next((s for s in g["species"] if s["code"] == codes[0]), None)
    check(sp_dead is not None and sp_dead["count"] == 1
          and list(sp_dead["rc"].values()) == [1],
          f"离线剔除后 rc 同步重算 (count={sp_dead['count'] if sp_dead else '-'} "
          f"rc={sp_dead['rc'] if sp_dead else '-'})")
    g_en = json.loads((dest_en / "gallery.json").read_text(encoding="utf-8"))
    en_rk = set(L_en["regions_en"])
    ok_rk = all(set(s.get("rc") or {}) <= en_rk | set(s["regions"])
                for s in g_en["species"])
    check(ok_rk, "英文构建 rc 键均可在 regions_en/species.regions 查到")
    check("s.rc[F.r]" in appjs and '"&r="' in appjs,
          "app.js 卡片按筛选地区取 rc 并在链接带 &r=")

    # ---------- [15] 精选作品区块(WP-M M3「保留就是作品」) ----------
    print("[15] 精选作品区块")
    check(g.get("featured") == [],
          "无保留/4★ 时 site_data featured 为空 (得 "
          f"{len(g.get('featured') or [])})")
    check('data-i18n="featuredWorks"' not in idx,
          "无保留/4★ 时首页不渲染精选作品区块")
    lib.set_pick([pids[1]], "keep")
    lib.set_rating([pids[2]], 4)
    dest_fw = SITE_OUT / "site_fw"
    build_site(lib, dest_fw)
    g_fw = json.loads((dest_fw / "gallery.json").read_text(encoding="utf-8"))
    fw = g_fw.get("featured") or []
    h_keep, h_star = hashes[pids[1]], hashes[pids[2]]
    check({p["h"] for p in fw} == {h_keep, h_star},
          f"keep 与 4★ 照片进 featured (得 {len(fw)})")
    check([p["h"] for p in fw] == [h_star, h_keep],
          "档位排序: 4★ 在「未评星且保留」前")
    check(all(set(p) == {"h", "d", "r", "k", "w", "ht", "ex"} for p in fw),
          "featured 元素键与 species.photos 同构")
    check(next(p for p in fw if p["h"] == h_star)["r"] == 4
          and next(p for p in fw if p["h"] == h_keep)["k"] == 1,
          "r/k 字段带上星级与保留")
    idx_fw = (dest_fw / "index.html").read_text(encoding="utf-8")
    check('data-i18n="featuredWorks"' in idx_fw and "精选作品" in idx_fw,
          "首页渲染「精选作品」区块(统计区之后)")
    check(0 < idx_fw.find('data-i18n="featuredWorks"')
          < idx_fw.find('<h2 data-i18n="featured">'),
          "区块位置: hero(含统计)之后、精选鸟种区块之前")
    m_fwsec = re.search(
        r'<section class="block"><div class="wrap"><div class="head">'
        r'<div><h2 data-i18n="featuredWorks">.*?data-list>(.*?)</div>',
        idx_fw, re.S)
    check(m_fwsec is not None
          and sorted(re.findall(r'data-h="([^"]+)"', m_fwsec.group(1)))
          == sorted([h_star, h_keep]),
          "区块缩略图带 data-h 指纹(点击进现有灯箱)")
    check((dest_fw / "images" / f"{h_star}.1280.webp").is_file(),
          "鸟种best(恰为4★)有 1280 档(详情页大图显示用)")
    check((dest_fw / "images" / f"{h_keep}.1920.webp").is_file()
          and (dest_fw / "images" / f"{h_star}.1920.webp").is_file(),
          "featured 照片都有 1920 大图(灯箱取图, WP-M M4)")
    # 清场: 撤销标记, 不影响后面可能重跑的构建
    lib.set_pick([pids[1]], "")
    lib.set_rating([pids[2]], 0)

    # ---------- [16] 站点只同步精华 + 预检(WP-M M4) ----------
    print("[16] 站点只同步精华(WP-M M4)")
    check(ret.get("excluded_reject", 0) == 1,
          f"excluded_reject 统计 ({ret.get('excluded_reject')})")
    check(ret.get("excluded_pending") == 0
          and ret.get("excluded_low_star") == 0,
          "无待定/低星时剔除计数 0")
    n_files_real = sum(1 for x in dest.rglob("*") if x.is_file())
    check(isinstance(ret.get("files"), int) and ret["files"] == n_files_real,
          f"文件总数=实际遍历 ({ret.get('files')}=={n_files_real})")
    check(abs(ret.get("files_per_photo", 0)
              - round(n_files_real / g["meta"]["photos"], 2)) < 0.01,
          f"每张照片平均文件数 ({ret.get('files_per_photo')})")
    # WS-15(W-S3): 灯箱按视口宽×像素比选 1280/1920——1280 档仅在
    # photos_by_h.big=1(鸟种详情大图/hero)时存在, 其余一律 1920 全量档
    check("devicePixelRatio" in appjs and "img(h, 1280)" in appjs
          and "img(h, 1920)" in appjs and "m.big" in appjs,
          "app.js 灯箱按视口选 1280/1920 档(bigSrc), 无档照片回落 1920")
    h_p0 = hashes[pids[0]]
    lib.set_pick([pids[0]], "pending")
    dest_m4 = SITE_OUT / "site_m4"
    ret_m4 = build_site(lib, dest_m4)
    g_m4 = json.loads((dest_m4 / "gallery.json").read_text(encoding="utf-8"))
    check(h_p0 not in set(g_m4["photos_by_h"]), "待定片不出现在站点数据")
    check(not list((dest_m4 / "images").glob(f"{h_p0}.*")),
          "待定片没有任何图片文件")
    check(g_m4["meta"]["photos"] == 2,
          f"待定剔除后统计 ({g_m4['meta']['photos']})")
    check(ret_m4["excluded_pending"] == 1,
          f"excluded_pending==1 ({ret_m4['excluded_pending']})")
    lib.set_pick([pids[0]], "")
    lib.set_rating([pids[0]], 2)
    ret_m4b = build_site(lib, dest_m4)
    g_m4b = json.loads((dest_m4 / "gallery.json").read_text(encoding="utf-8"))
    check(ret_m4b["excluded_pending"] == 0
          and ret_m4b["excluded_low_star"] == 1,
          f"1★/2★ 计入 excluded_low_star ({ret_m4b['excluded_low_star']})")
    check(h_p0 not in set(g_m4b["photos_by_h"])
          and not list((dest_m4 / "images").glob(f"{h_p0}.*")),
          "2★片不上站且无图片文件")
    lib.set_rating([pids[0]], 3)
    ret_m4c = build_site(lib, dest_m4)
    g_m4c = json.loads((dest_m4 / "gallery.json").read_text(encoding="utf-8"))
    check(h_p0 in set(g_m4c["photos_by_h"])
          and g_m4c["meta"]["photos"] == 3, "3★ 照常上站(只有低星1/2剔除)")
    check(all((dest_m4 / "images" / f"{h}.1920.webp").is_file()
              for h in g_m4c["photos_by_h"]),
          "上站照片全有 1920 大图文件")
    lib.set_rating([pids[0]], 0)          # 清场
    # 部署上限预检: 把 MAX_FILES 收到当前文件数, 将超上限95% → 先拦下
    from app.core import site_sync as ss
    n_fw = sum(1 for x in dest_fw.rglob("*") if x.is_file())
    old_max = ss.MAX_FILES
    ss.MAX_FILES = n_fw
    try:
        try:
            ss.build_manifest(dest_fw)
            check(False, "将超上限95%时预检应拦下")
        except ss.SyncError as e:
            check("95%" in str(e) and "尚未上传" in str(e),
                  f"预检提示含占比与『尚未上传』 (得 {str(e)[:48]}…)")
    finally:
        ss.MAX_FILES = old_max
    mf, mf_files = ss.build_manifest(dest_fw)
    check(len(mf) == n_fw and len(mf_files) == n_fw,
          f"正常上限内预检通过且清单齐 ({len(mf)})")

    # ---------- [17] WP-WEB: 生涯清单页 + PWA 离线缓存(16.2) ----------
    print("[17] WP-WEB 生涯清单 + PWA 离线缓存")
    life_txt = (dest / "life.html").read_text(encoding="utf-8")
    lifers_all = lib.lifers()
    check(len(lifers_all) == 4, f"夹具 lifers() 4 种 ({len(lifers_all)})")
    check(">生涯 4 种<" in life_txt and ">4 species<" in life_txt,
          "页头总数=「生涯 4 种 / 4 species」")
    nos = re.findall(r'class="lno">(\d+)<', life_txt)
    check(nos == [str(li["lifer_no"]) for li in lifers_all],
          f"行序号与 lifers() 的 lifer_no 逐行一致 ({nos})")
    dates = re.findall(r'class="ld">([^<]+)<', life_txt)
    check(dates == sorted((li["first_at"] or "")[:10] for li in lifers_all),
          f"行首见日期按 lifers() 升序 ({dates})")
    check(all((li.get("cn") or "") in life_txt for li in lifers_all),
          "每行都有中文名")
    n_lf_a = life_txt.count('<a class="lfrow"')
    n_lf_d = life_txt.count('<div class="lfrow"')
    check(n_lf_a == len(lifers_all) and n_lf_d == 0,
          f"有记录鸟种全部有链接(含无公开照片占位种), 与图鉴一致 "
          f"({n_lf_a}+{n_lf_d})")
    check(life_txt.count('class="lreg"') == len(lifers_all)
          and "中国·安徽" in life_txt,
          f"生涯清单行内地区只到省级 ({life_txt.count('class="lreg"')} 行)")
    check('class="lph nophoto"' in life_txt,
          "无公开照片且无代表照的鸟种缩略图走占位图")
    check('href="species.html?code=' in life_txt,
          "行链接沿用图鉴页 URL 形式")
    # 缩略图: 只引用站点已上站照片中最早一张(256 档), 懒加载
    site_first = {}
    for s in g["species"]:
        if not s["photos"]:
            continue
        ph = min(s["photos"], key=lambda p: p.get("d") or "9999-99-99")
        site_first[s["code"]] = ph["h"]
    for c in codes[:3]:
        check(f'images/{site_first[c]}.256.webp' in life_txt,
              f"{c} 缩略图=站内最早上站照片(256 档)")
    bad_life = [hashes[pid4], hashes[pid5], hashes[pid6], hashes[pid7]]
    check(all(f'images/{h}.' not in life_txt for h in bad_life),
          "离线/视频/拒绝/低置信照片不进生涯清单")
    check('loading="lazy"' in life_txt, "缩略图懒加载")
    check(life_txt.count('class="lfgroup"') == 1
          and 'id="lf-2026"' in life_txt and 'href="#lf-2026"' in life_txt,
          "按首见年份分组 + 年份胶囊锚点跳转")
    check("测试私密点" not in life_txt and "31.23" not in life_txt
          and "121.47" not in life_txt,
          "生涯清单隐私红线: 无鸟点名与坐标, 只有日期")
    # 导航/底栏入口在所有页面; life.html 高亮正确
    miss_nav, miss_tab = [], []
    for fn in expected:
        t_ = (dest / fn).read_text(encoding="utf-8")
        m_n = re.search(r'<header class="nav">(.*?)</header>', t_, re.S)
        m_b = re.search(r'<nav class="tabbar">(.*?)</nav>', t_, re.S)
        if not (m_n and 'data-i18n="life"' in m_n.group(1)
                and 'href="life.html"' in m_n.group(1)):
            miss_nav.append(fn)
        if not (m_b and 'data-i18n="life"' in m_b.group(1)
                and 'href="life.html"' in m_b.group(1)):
            miss_tab.append(fn)
    check(not miss_nav, f"顶导 life 入口存在于所有页面 ({miss_nav})")
    check(not miss_tab, f"底栏 life 入口存在于所有页面 ({miss_tab})")
    li_nav_on, li_tab_on = _on_links(life_txt)
    check(len(li_nav_on) == 1 and 'href="life.html"' in li_nav_on[0]
          and len(li_tab_on) == 1 and 'data-i18n="life"' in li_tab_on[0],
          f"life.html 顶导/底栏 life 高亮 ({len(li_nav_on)}/{len(li_tab_on)})")
    # PWA: manifest 合法且字段齐 / 图标 192+512 / sw.js 三处理
    mf_raw = (dest / "manifest.webmanifest").read_text(encoding="utf-8")
    mf = json.loads(mf_raw)      # 非法 JSON 直接抛错, 让失败可见
    check(mf.get("name") == "测试摄影师" and mf.get("short_name")
          and mf.get("display") == "standalone" and mf.get("start_url")
          and mf.get("theme_color") and mf.get("background_color"),
          f"manifest 字段齐 ({mf.get('name')} / {mf.get('display')})")
    icon_sizes = {ic.get("sizes") for ic in mf.get("icons") or []}
    check({"192x192", "512x512"} <= icon_sizes,
          f"manifest 图标声明 192/512 ({icon_sizes})")
    from PIL import Image as _ImgChk
    for ic in mf.get("icons") or []:
        check((dest / ic["src"]).is_file(), f"图标文件存在 ({ic['src']})")
    for nm, want in (("icon-192.png", 192), ("icon-512.png", 512)):
        with _ImgChk.open(dest / nm) as imc:
            check(imc.size == (want, want), f"{nm} 实际尺寸 {imc.size}")
    sw_txt = (dest / "sw.js").read_text(encoding="utf-8")
    check('addEventListener("install"' in sw_txt
          and 'addEventListener("activate"' in sw_txt
          and 'addEventListener("fetch"' in sw_txt
          and "skipWaiting" in sw_txt and "clients.claim" in sw_txt,
          "sw.js 含 install/activate/fetch + skipWaiting/clients.claim")
    check("PAGE_TIMEOUT_MS = 30000" in sw_txt and "IMG_MAX = 400" in sw_txt,
          "sw.js 页面超时 30 秒 / 图片缓存上限 400")
    check('type === "opaqueredirect"' in sw_txt
          and "function precache(" in sw_txt and "cachePage(" in sw_txt
          and "addAll(" not in sw_txt,
          "sw.js 含 opaqueredirect 透传/precache( 按无后缀预缓存/"
          "cachePage( 只回未重定向响应, 不再 addAll(")
    m_ver = re.search(r'var VER = "([^"]+)"', sw_txt)
    check(bool(m_ver and m_ver.group(1))
          and '"bt-shell-" + VER' in sw_txt and '"bt-img-" + VER' in sw_txt,
          f"缓存名带构建版本号 ({m_ver.group(1) if m_ver else '-'})")
    m_shell = re.search(r"var SHELL = (\[.*?\]);", sw_txt, re.S)
    shell = json.loads(m_shell.group(1)) if m_shell else []
    check({"index.html", "life.html", "style.css", "app.js", "gallery.js",
           "manifest.webmanifest"} <= set(shell),
          f"预缓存外壳含页面/样式/脚本/数据/manifest ({len(shell)} 项)")
    check(not TOKEN_RE.findall(sw_txt) and not TOKEN_RE.findall(mf_raw),
          "sw.js 与 manifest 占位符零残留")
    miss_mf, miss_sw = [], []
    for fn in expected:
        t_ = (dest / fn).read_text(encoding="utf-8")
        if 'rel="manifest"' not in t_:
            miss_mf.append(fn)
        if "serviceWorker.register" not in t_ \
                or 'location.protocol==="http:"' not in t_:
            miss_sw.append(fn)
    check(not miss_mf, f"全部页面引用 manifest ({miss_mf})")
    check(not miss_sw, f"全部页面含 http(s) 限定注册脚本 ({miss_sw})")
    # 空库: 生涯清单空状态 + 总数 0(dest2 在 [8] 已建)
    life2 = (dest2 / "life.html").read_text(encoding="utf-8")
    check('class="empty"' in life2 and 'data-i18n="emptyLife"' in life2
          and ">生涯 0 种<" in life2,
          "空库生涯清单有空状态且总数 0")
    check("life.html" in (dest / "sitemap.xml").read_text(encoding="utf-8"),
          "sitemap 含 life.html")

    # ---------- [18] WP-SITE2: 页脚项目/下载链接 + 关于页软件介绍卡(16.4) ----------
    print("[18] WP-SITE2 软件介绍与下载地址")
    purl, durl = static_site.PROJECT_URL, static_site.DOWNLOAD_URL
    check(purl.startswith("https://github.com/")
          and durl == purl + "/releases",
          f"常量 PROJECT_URL/DOWNLOAD_URL ({purl} -> {durl})")
    foot_noop_bad = []
    gen_a18 = f'<a href="{purl}" target="_blank" rel="noopener">BirdTrace</a>'
    dl_a18 = f'<a class="dl" href="{durl}" target="_blank" rel="noopener">'
    for fn in expected:
        t_ = (dest / fn).read_text(encoding="utf-8")
        m_f18 = re.search(r"<footer>(.*?)</footer>", t_, re.S)
        f18 = m_f18.group(1) if m_f18 else ""
        # noopener=3: generatedBy 是 data-l 双语并建(zh/en 各内嵌一份
        # gen 链接, 运行期 CSS 只显示其一) + 下载链接
        if gen_a18 not in f18 or dl_a18 not in f18 \
                or f18.count('rel="noopener"') != 3:
            foot_noop_bad.append(fn)
    check(not foot_noop_bad,
          f"全部页面页脚有项目主页+下载链接(noopener 新窗口) "
          f"({foot_noop_bad})")
    check(foot_html.count('rel="noopener"') == 3,
          "首页页脚 noopener=3(zh/en 生成链接+下载链接)")
    ab_txt = (dest / "about.html").read_text(encoding="utf-8")
    check('class="swcard"' in ab_txt and 'data-i18n="softwareCard"'
          in ab_txt, "关于页末尾有软件介绍卡")
    check(f'<p data-i18n="softwareIntro">{LABELS["softwareIntro"][0]}</p>'
          in ab_txt, "介绍文案(中文原文逐字, data-i18n 可切换)")
    check(f'<a class="swbtn" href="{durl}" target="_blank" '
          f'rel="noopener" data-i18n="downloadWin">'
          f'{LABELS["downloadWin"][0]}</a>' in ab_txt,
          "下载按钮(Windows)指向 GitHub Releases 最新版")
    check(f'<a class="swlink" href="{purl}" target="_blank" '
          f'rel="noopener" data-i18n="projectHome">'
          f'{LABELS["projectHome"][0]}</a>' in ab_txt,
          "次级链接=项目主页")
    check(not TOKEN_RE.findall(ab_txt), "about.html 占位符零残留")

    # ---------- [19] 连拍去重墙(2026-12-14用户: 连拍都给了五星会重复) ----------
    # 独立库: 种A=同组3张5★+组外1张4★; 种B=同一连拍组12张5★同月。
    # 口径: 鸟种墙 photos 是唯一全量清单(灯箱/作品数/离线剔除后count重算
    # 都靠它) → 不丢片, 姊妹帧垫尾, count 保持总张数; 月墙/日墙是截断墙
    # → 候选表按组去重再截12/4, n 仍为全量张数。
    print("[19] 连拍去重: 鸟种墙垫尾不丢片 / 月墙一组一张")
    D3 = PROJ / "data/_site_check_burst"
    if D3.exists():
        shutil.rmtree(D3)
    D3.mkdir(parents=True)
    lib3 = Library(D3)
    lib3.fill_species()
    lib3.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) "
        "VALUES('copy',?,'CN-AH',16)", (str(D3 / "src"),))
    bid3 = lib3.conn.execute("SELECT id FROM batches LIMIT 1").fetchone()["id"]
    ka = lib3.conn.execute(
        "SELECT code FROM species WHERE en LIKE '%kingfisher%' LIMIT 1"
    ).fetchone()["code"]
    kb = lib3.conn.execute(
        "SELECT code FROM species WHERE en LIKE '%mallard%' LIMIT 1"
    ).fetchone()["code"]
    from PIL import Image as _ImgB

    def add_burst(name: str, code: str, dt: str, aest: float,
                  rating: int, gid: str, rgb: tuple) -> int:
        p = D3 / f"{name}.jpg"
        im = _ImgB.new("RGB", (900 + len(name) * 4, 600 + len(name) * 3),
                       rgb)
        im.save(p, quality=90)
        pid = lib3.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                             p.stat().st_mtime, im.size[0], im.size[1], bid3)
        lib3.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, dt))
        lib3.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,"
            "source) VALUES(?,?,1,0.9,'detect')", (pid, code))
        lib3.conn.execute(
            "UPDATE photos SET rating=?, group_id=? WHERE id=?",
            (rating, gid, pid))
        lib3.set_aesthetic(pid, aest)
        return pid

    b1 = add_burst("A_b1", ka, "2026-03-15 08:00:01", 8.0, 5, "gA",
                   (10, 60, 30))
    b2 = add_burst("A_b2", ka, "2026-03-15 08:00:02", 7.9, 5, "gA",
                   (60, 110, 80))
    b3 = add_burst("A_b3", ka, "2026-03-15 08:00:03", 7.8, 5, "gA",
                   (110, 160, 130))
    sep = add_burst("A_sep", ka, "2026-03-15 09:00:00", 5.0, 4, "gB",
                    (160, 60, 90))
    kb_pids = [add_burst(f"K_{i:02d}", kb, f"2026-06-01 09:{i // 60:02d}:"
                         f"{i % 60:02d}", 6.0 - i * 0.1, 5, "gK",
                         (20 * i, 90, 200 - i * 10)) for i in range(12)]
    lib3.conn.commit()
    h_of = {r["h"]: r["pid"] for r in lib3.conn.execute(
        "SELECT file_hash h, id pid FROM photos")}
    hh = {pid: h for h, pid in h_of.items()}      # pid -> file_hash
    gid_of = {r["h"]: (r["gid"] or "") for r in lib3.conn.execute(
        "SELECT file_hash h, group_id gid FROM photos")}
    h_b1, h_b2, h_b3, h_sep = hh[b1], hh[b2], hh[b3], hh[sep]
    h_k1 = hh[kb_pids[0]]
    sd3 = lib3.site_data()
    sp_a = next(s for s in sd3["species"] if s["code"] == ka)
    heads = [p["h"] for p in sp_a["photos"]]
    check(sp_a["count"] == 4,
          f"鸟种张数不变: count=4(总张数, 非去重数) ({sp_a['count']})")
    check(len(heads) == 4 and len(set(heads)) == 4,
          "鸟种墙仍4张全可达(唯一全量清单, 不丢片)")
    check(heads == [h_b1, h_sep, h_b2, h_b3],
          f"墙序: 组内最前5★+组外4★在前, 2张姊妹帧垫尾 ({heads})")
    check(sp_a["best"] == h_b1 and heads[0] == sp_a["best"],
          "封面best=排序最前的连拍帧(5★), 墙头一致")
    check(sum(sp_a["months"]) == sp_a["count"] == len(sp_a["photos"]),
          "去重后不变式保持: sum(months)==count==len(photos)")
    front = heads[:2]
    check(gid_of[front[0]] != gid_of[front[1]]
          or "" in (gid_of[front[0]], gid_of[front[1]]),
          "垫尾之前的墙头无相邻同组条目")
    sp_b = next(s for s in sd3["species"] if s["code"] == kb)
    heads_b = [p["h"] for p in sp_b["photos"]]
    check(sp_b["count"] == 12 and len(heads_b) == 12,
          f"12张同组连拍: 鸟种墙12张全在 ({sp_b['count']}/{len(heads_b)})")
    check(heads_b[0] == h_k1 and sp_b["best"] == h_k1,
          "12张同组: 墙头与封面=组内排序最前一张")
    m_a = next(m for m in sd3["months"] if m["ym"] == "2026-03")
    check(m_a["n"] == 4 and len(m_a["photos"]) == 2
          and [p["h"] for p in m_a["photos"]] == [h_b1, h_sep],
          f"3月墙: n=4(统计不变), 墙=组内最前+组外 ({m_a['n']}/"
          f"{len(m_a['photos'])})")
    m_b = next(m for m in sd3["months"] if m["ym"] == "2026-06")
    check(m_b["n"] == 12 and len(m_b["photos"]) == 1
          and m_b["photos"][0]["h"] == h_k1,
          f"6月墙: 12张同组5★不霸墙——n=12, 墙只出组内最前1张 "
          f"({m_b['n']}/{len(m_b['photos'])})")
    d_a = next(d for d in sd3["days"] if d["d"] == "2026-03-15")
    check(d_a["n"] == 4 and len(d_a["photos"]) == 2,
          f"日墙同口径: n=4, 墙2张 ({d_a['n']}/{len(d_a['photos'])})")
    dest3 = SITE_OUT / "site_burst"
    build_site(lib3, dest3)
    tml3 = (dest3 / "timeline.html").read_text(encoding="utf-8")
    mwalls3 = re.findall(r'<div class="mwall" data-list>(.*?)</div>',
                         tml3, re.S)
    # 月序=年降序+月降序: mwalls3[0]=2026-06(12张同组), [1]=2026-03(3+1)
    check(len(mwalls3) == 2
          and re.findall(r'data-h="([^"]+)"', mwalls3[0]) == [h_k1],
          "构建期时间轴: 6月墙只渲染组内最前1张(不再12张近重复缩略图)")
    check(re.findall(r'data-h="([^"]+)"', mwalls3[1]) == [h_b1, h_sep],
          "构建期时间轴: 3月墙=组内最前5★+组外4★两张")
    life3 = (dest3 / "life.html").read_text(encoding="utf-8")
    check(f'images/{h_b1}.256.webp' in life3,
          "生涯清单缩略图引用不受墙序影响")
    lib3.close()

    # ---------- [20] 网站地址: 留空中性占位 / 绝对网址同源 ----------
    print("[20] 网站地址来源与留空策略")
    lib.set_setting("site_url", "")
    dest_def = SITE_OUT / "site_url_default"
    build_site(lib, dest_def)
    def_txts = {p.name: p.read_text(encoding="utf-8") for p in dest_def.iterdir()
                if p.is_file() and p.suffix in (".html", ".xml", ".txt")}
    check(all("birdtrace.pages.dev" not in txt for txt in def_txts.values()),
          "site_url 留空: 全站 HTML/sitemap/robots 不出现维护者地址")
    ph_url = static_site.SITE_URL_PLACEHOLDER
    idx_def = (dest_def / "index.html").read_text(encoding="utf-8")
    sm_def = (dest_def / "sitemap.xml").read_text(encoding="utf-8")
    rb_def = (dest_def / "robots.txt").read_text(encoding="utf-8")
    check(f'<link rel="canonical" href="{ph_url}/index.html">' in idx_def
          and f'<meta property="og:url" content="{ph_url}/index.html">'
          in idx_def
          and f'<meta property="og:image" content="{ph_url}/' in idx_def
          and f"Sitemap: {ph_url}/sitemap.xml" in rb_def
          and f"<loc>{ph_url}/index.html</loc>" in sm_def,
          "site_url 留空: canonical/OG/sitemap/robots 统一用中性占位")

    lib.set_setting("site_url", " https://my.example.com/ ")
    dest_set = SITE_OUT / "site_url_set"
    build_site(lib, dest_set)
    lib.set_setting("site_url", "")
    idx_set = (dest_set / "index.html").read_text(encoding="utf-8")
    sm_set = (dest_set / "sitemap.xml").read_text(encoding="utf-8")
    rb_set = (dest_set / "robots.txt").read_text(encoding="utf-8")
    check('<link rel="canonical" href="https://my.example.com/index.html">'
          in idx_set
          and '<meta property="og:url" '
              'content="https://my.example.com/index.html">' in idx_set
          and '<meta property="og:image" '
              'content="https://my.example.com/' in idx_set
          and "https://my.example.com//" not in idx_set
          and "<loc>https://my.example.com/index.html</loc>" in sm_set
          and "https://my.example.com//" not in sm_set
          and "Sitemap: https://my.example.com/sitemap.xml" in rb_set
          and "birdtrace.pages.dev" not in idx_set + sm_set + rb_set,
          "site_url 设置后: canonical/OG/sitemap/robots 同源、去尾斜杠、"
          "无维护者地址")

    lib.set_setting("site_url", "javascript:alert(1)")
    dest_bad = SITE_OUT / "site_url_bad"
    build_site(lib, dest_bad)
    lib.set_setting("site_url", "")
    idx_bad = (dest_bad / "index.html").read_text(encoding="utf-8")
    check("javascript:" not in idx_bad
          and "birdtrace.pages.dev" not in idx_bad
          and ph_url in idx_bad,
          "非法 site_url 协议: 回落中性占位(非维护者地址)")

    # ---------- [21] 第4项 精选作品多样性 ----------
    print("[21] 精选作品多样性: pick_diverse 连拍/同种限量/dHash 相似去重/补位")
    from collections import Counter
    from app import db as _dbmod
    check(_dbmod.SITE_FEATURED_PER_SPECIES == 2,
          "精选作品同鸟种限量参数存在(默认2, 可传参覆盖)")
    D4 = PROJ / "data/_site_check_featured"
    if D4.exists():
        shutil.rmtree(D4)
    D4.mkdir(parents=True)
    lib4 = Library(D4)
    lib4.fill_species()
    lib4.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) "
        "VALUES('copy',?, 'CN-AH', 99)", (str(D4 / "src"),))
    bid4 = lib4.conn.execute("SELECT id FROM batches LIMIT 1").fetchone()["id"]
    sp4 = lib4.conn.execute(
        "SELECT code FROM species ORDER BY code LIMIT 12").fetchall()
    codes4 = [r["code"] for r in sp4]
    from PIL import Image as _ImgF

    def _d4_pattern(pattern: str, base: int = 30, hi: int = 200):
        """9x8 随机二值图案放大成图: 每张 dHash 稳定且彼此远离(供
        pick_diverse 的 dHash 相似去重验证); base/hi 可微调亮度得到
        「构图相同但像素值略不同」的相似图(不同 file_hash)。"""
        import hashlib
        seed = hashlib.md5(pattern.encode()).digest()
        raw = (seed * 9)[:72]
        im9 = _ImgF.new("L", (9, 8))
        im9.putdata([hi if b & 1 else base for b in raw])
        return im9.resize((120, 90), _ImgF.Resampling.NEAREST).convert("RGB")

    def add_d4(name: str, code: str, dt: str, aest: float,
               gid: str = "", pattern: str | None = None,
               base: int = 30, hi: int = 200) -> int:
        pth = D4 / f"{name}.jpg"
        im = _d4_pattern(pattern or name, base, hi)
        im.save(pth, quality=80)
        pid = lib4.add_photo(str(pth), media.file_hash(pth),
                             pth.stat().st_size, pth.stat().st_mtime,
                             im.size[0], im.size[1], bid4)
        lib4.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)", (pid, dt))
        lib4.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,"
            "source) VALUES(?,?,1,0.95,'detect')", (pid, code))
        lib4.conn.execute(
            "UPDATE photos SET rating=5, pick='', group_id=? WHERE id=?",
            (gid, pid))
        lib4.set_aesthetic(pid, aest)
        return pid

    a_pids = [add_d4(f"a{i}", codes4[0], f"2026-03-01 08:00:0{i}",
                     9.5 - i * 0.1,
                     "gA" if i < 2 else ("gB" if i == 2 else ""))
             for i in range(4)]
    for si in range(1, 12):
        for j in range(3):
            add_d4(f"s{si}_{j}", codes4[si],
                   f"2026-04-{si + 1:02d} 08:00:0{j}",
                   8.0 - si * 0.02 - j * 0.01)
    lib4.conn.commit()
    rows4 = lib4.conn.execute(
        "SELECT p.id pid, p.file_hash h, v.eff_code code, p.group_id gid "
        "FROM photos p JOIN v_records v ON v.photo_id=p.id AND v.rank=1"
    ).fetchall()
    by_pid4 = {r["pid"]: dict(r) for r in rows4}
    by_h4 = {r["h"]: dict(r) for r in rows4}
    ha = [by_pid4[x]["h"] for x in a_pids]
    sd4 = lib4.site_data()
    f4 = sd4["featured"]
    fh4 = [x["h"] for x in f4]
    cnt4 = Counter(by_h4[h]["code"] for h in fh4)
    check(len(fh4) == 24,
          f"候选充足时仍取满24格 ({len(fh4)})")
    check(len(cnt4) == 12 and max(cnt4.values()) <= 2,
          f"同鸟种限量: 12种每种最多2张、24格覆盖12种 (max={max(cnt4.values())})")
    gsel = [by_h4[h]["gid"] for h in fh4 if by_h4[h]["gid"]]
    check(len(gsel) == len(set(gsel)),
          "连拍去重: 同 group_id 至多入选1张")
    check(ha[0] in fh4 and ha[1] not in fh4 and ha[2] in fh4
          and ha[3] not in fh4,
          "组内只留质量序最前帧; 同种超2张的后续照片被限流")
    check(all(by_h4[h]["gid"] != "gA" or h == ha[0] for h in fh4),
          "gA 连拍组仅封面帧入选")
    sd4_c1 = lib4.site_data(featured_per_species=1)
    fh4_c1 = [x["h"] for x in sd4_c1["featured"]]
    check(len(fh4_c1) == 24 and ha[1] in fh4_c1,
          "限量参数可调(per=1): 候选不足按原质量序补位回24格")
    sd4_c3 = lib4.site_data(featured_per_species=3)
    fh4_c3 = [x["h"] for x in sd4_c3["featured"]]
    cnt4_c3 = Counter(by_h4[h]["code"] for h in fh4_c3)
    check(len(fh4_c3) == 24 and cnt4_c3[codes4[0]] == 3
          and ha[3] in fh4_c3,
          "限量参数可调(per=3): 同种可入选3张 (不写死)")
    sd4_lim = lib4.site_data(featured_limit=5, featured_per_species=2)
    check(len(sd4_lim["featured"]) == 5,
          "featured_limit 可调且生效 (5)")
    # dHash 相似去重(RC2 第4项): x0/x1 构图相同(近同图)但属不同连拍组,
    # 旧简化版(仅 _burst_order)会两张都选; pick_diverse 按 dHash 汉距
    # 跳过 x1, 同种第2张让位给构图不同的 x2。
    x0 = add_d4("x0", codes4[0], "2026-05-01 08:00:00", 9.9, "gx0")
    x1 = add_d4("x1", codes4[0], "2026-05-01 08:00:01", 9.8, "gx1",
                pattern="x0", base=35, hi=205)
    x2 = add_d4("x2", codes4[0], "2026-05-01 08:00:02", 9.7, "gx2")
    lib4.conn.commit()
    from app.core.phash import BURST_SAME_MAX, hamming
    ph0, ph1, ph2 = (lib4.phash_of(x0), lib4.phash_of(x1),
                     lib4.phash_of(x2))
    d01, d02 = hamming(ph0, ph1), hamming(ph0, ph2)
    check(d01 is not None and d01 < BURST_SAME_MAX
          and d02 is not None and d02 >= BURST_SAME_MAX,
          f"dHash 夹具: x0/x1 构图相似(汉距 {d01}), "
          f"x0/x2 构图不同(汉距 {d02})")
    gid_x = {r["id"]: r["group_id"] for r in lib4.conn.execute(
        "SELECT id, group_id FROM photos WHERE id IN (?,?,?)",
        (x0, x1, x2)).fetchall()}
    check(gid_x[x0] != gid_x[x1],
          f"dHash 夹具: x0/x1 分属不同连拍组 "
          f"({gid_x[x0]} != {gid_x[x1]})")
    hx = {r["pid"]: r["h"] for r in lib4.conn.execute(
        "SELECT id pid, file_hash h FROM photos WHERE id IN (?,?,?)",
        (x0, x1, x2)).fetchall()}
    sd4_dh = lib4.site_data()
    fh4_dh = [x["h"] for x in sd4_dh["featured"]]
    check(hx[x0] in fh4_dh and hx[x2] in fh4_dh and hx[x1] not in fh4_dh,
          "dHash 相似去重: 跨连拍组但构图相似的 x1 被跳过, "
          "同种第2张由构图不同的 x2 入选")
    all_by_h4 = {r["h"]: dict(r) for r in lib4.conn.execute(
        "SELECT p.id pid, p.file_hash h, v.eff_code code, p.group_id gid "
        "FROM photos p JOIN v_records v ON v.photo_id=p.id AND v.rank=1")}
    cnt_dh = Counter(all_by_h4[h]["code"] for h in fh4_dh)
    check(len(fh4_dh) == 24 and len(cnt_dh) == 12
          and max(cnt_dh.values()) <= 2,
          f"dHash 去重后仍取满24格、同鸟种不超过 featured_per_species=2 "
          f"(species={len(cnt_dh)}, max={max(cnt_dh.values())})")
    lib4.close()

    # ---------- [22] 第5项 代表照准入 + 占位图 + 链接 ----------
    print("[22] 图鉴代表照(D5) + 占位图 + 无照片种链接")
    check(not _dbmod.site_rep_admissible("reject", 5)
          and not _dbmod.site_rep_admissible("reject", 1)
          and _dbmod.site_rep_admissible("keep", 1)
          and _dbmod.site_rep_admissible("pending", 0)
          and _dbmod.site_rep_admissible("", 2)
          and _dbmod.site_rep_admissible("", 0),
          "D5 准入: reject 最高优先级(绝不绕过); keep/pending/1-2★ 仅代表照可用")
    D5 = PROJ / "data/_site_check_rep"
    if D5.exists():
        shutil.rmtree(D5)
    D5.mkdir(parents=True)
    lib5 = Library(D5)
    lib5.fill_species()
    lib5.copyright_defaults_set(creator="代表照测试",
                                copyright_notice="未经许可不得转载。")
    lib5.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) "
        "VALUES('copy',?, 'CN-BJ', 6)", (str(D5 / "src"),))
    bid5 = lib5.conn.execute("SELECT id FROM batches LIMIT 1").fetchone()["id"]
    sp5 = lib5.conn.execute(
        "SELECT code, cn FROM species ORDER BY code LIMIT 5").fetchall()
    codes5 = [r["code"] for r in sp5]
    from PIL import Image as _ImgR

    def add_d5(name: str, code: str, rating: int, pick: str) -> int:
        import hashlib
        pth = D5 / f"{name}.jpg"
        seed = hashlib.md5(name.encode()).digest()
        im = _ImgR.new("RGB", (130 + seed[0] % 17, 100 + seed[1] % 13),
                       (seed[2], seed[3], seed[4]))
        im.save(pth, quality=80)
        pid = lib5.add_photo(str(pth), media.file_hash(pth),
                             pth.stat().st_size, pth.stat().st_mtime,
                             im.size[0], im.size[1], bid5)
        lib5.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-07-0{rating + 1} 09:00:00"))
        lib5.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,"
            "source) VALUES(?,?,1,0.9,'detect')", (pid, code))
        lib5.conn.execute(
            "UPDATE photos SET rating=?, pick=? WHERE id=?",
            (rating, pick, pid))
        lib5.set_aesthetic(pid, 7.0)
        return pid

    p_pub = add_d5("pub", codes5[0], 5, "")
    p_pend = add_d5("pend", codes5[1], 0, "pending")
    p_low = add_d5("low", codes5[2], 1, "")
    p_rej = add_d5("rej", codes5[3], 5, "reject")
    p_klow = add_d5("klow", codes5[4], 1, "keep")
    lib5.conn.commit()
    spot5 = lib5.create_spot("秘密鸟点", 39.9, 116.4)
    lib5.set_photos_spot([p_pub, p_pend, p_low, p_rej, p_klow], spot5)
    lib5.conn.commit()
    h5 = {r["pid"]: r["h"] for r in lib5.conn.execute(
        "SELECT id pid, file_hash h FROM photos")}
    h_pub, h_pend, h_low = h5[p_pub], h5[p_pend], h5[p_low]
    h_rej, h_klow = h5[p_rej], h5[p_klow]
    dest5 = SITE_OUT / "site_rep"
    ret5 = build_site(lib5, dest5)
    g5 = json.loads((dest5 / "gallery.json").read_text(encoding="utf-8"))
    sp5_by = {x["code"]: x for x in g5["species"]}
    check(len(g5["species"]) == 5 and g5["meta"]["species"] == 5,
          "5 个有记录鸟种全部进图鉴")
    check(sp5_by[codes5[0]]["count"] == 1
          and sp5_by[codes5[0]]["best"] == h_pub,
          "有公开照片种: 代表照=公开最佳")
    check(sp5_by[codes5[1]]["count"] == 0
          and sp5_by[codes5[1]]["best"] == h_pend,
          "pending 仅作代表照: 公开count=0, best=代表照")
    check(sp5_by[codes5[2]]["count"] == 0
          and sp5_by[codes5[2]]["best"] == h_low
          and sp5_by[codes5[4]]["best"] == h_klow,
          "1★ 未标记/keep 仅作代表照")
    check(sp5_by[codes5[3]]["best"] == "",
          "reject 任何情况不得作代表照 → best 为空(占位)")
    feat5 = {x["h"] for x in g5["featured"]}
    check(feat5 == {h_pub},
          f"代表照不进首页精选(featured 只有公开4★+像) ({len(feat5)})")
    check(all(h not in g5["photos_by_h"]
              for h in (h_pend, h_low, h_rej, h_klow)),
          "代表照/拒绝片不写 photos_by_h(不公开元数据)")
    img5 = dest5 / "images"
    check(all((img5 / f"{h}.256.webp").is_file()
              for h in (h_pend, h_low, h_klow)),
          "代表照只出 256 缩略图")
    check(all(not list(img5.glob(f"{h}.640.webp"))
              and not list(img5.glob(f"{h}.1280.webp"))
              and not list(img5.glob(f"{h}.1920.webp"))
              for h in (h_pend, h_low, h_klow)),
          "代表照不出 640/1280/1920(仅图鉴卡片+生涯清单缩略图用途)")
    check(not list(img5.glob(f"{h_rej}.*")),
          "reject 不出任何图片档")
    idx5 = (dest5 / "index.html").read_text(encoding="utf-8")
    check(all(h not in idx5 for h in (h_pend, h_low, h_rej, h_klow))
          and "nophoto" not in idx5,
          "首页不出现无公开照片种/代表照(只进图鉴卡片+生涯清单)")
    life5 = (dest5 / "life.html").read_text(encoding="utf-8")
    check(life5.count('<a class="lfrow"') == 5
          and life5.count('<div class="lfrow"') == 0,
          "生涯清单 5 种全部有链接(含无公开照片种, 不产生空白页)")
    check(life5.count('class="lreg"') == 5
          and "中国·北京" in life5 and "秘密鸟点" not in life5
          and "39.9" not in life5 and "116.4" not in life5,
          "生涯清单地区只到省级(中国·北京), 无鸟点名/GPS/坐标")
    check(life5.count('class="lph nophoto"') == 1,
          "生涯清单: 无合格代表照种用占位图, 有代表照种用其缩略图")
    check(f'images/{h_pend}.256.webp' in life5
          and f'images/{h_low}.256.webp' in life5
          and f'images/{h_klow}.256.webp' in life5,
          "生涯清单缩略图使用代表照(D5)")
    appjs5 = (dest5 / "app.js").read_text(encoding="utf-8")
    check("ph nophoto" in appjs5 and "big nophoto" in appjs5,
          "app.js 图鉴卡片/详情页 best 为空走占位图(非 images/.256.webp)")
    all_txt5 = "".join(p.read_text(encoding="utf-8", errors="ignore")
                       for p in dest5.rglob("*")
                       if p.is_file() and p.suffix in (".html", ".js", ".css"))
    check("images/.256.webp" not in all_txt5
          and "images/.640.webp" not in all_txt5
          and "images/.1280.webp" not in all_txt5,
          "全站不生成无效空 hash 图片路径")
    check(ret5.get("species") == 5, f"返回 species=5 ({ret5.get('species')})")
    lib5.close()

    # ---------- [23] 第6项 时间轴月全鸟种 + 日全列 + lazy + 收起月墙 ----------
    print("[23] 时间轴: 月全鸟种/日全列/懒加载/展开收起月墙")
    D6 = PROJ / "data/_site_check_timeline"
    if D6.exists():
        shutil.rmtree(D6)
    D6.mkdir(parents=True)
    lib6 = Library(D6)
    lib6.fill_species()
    lib6.copyright_defaults_set(creator="时间轴测试")
    lib6.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) "
        "VALUES('copy',?, 'CN-SH', 9)", (str(D6 / "src"),))
    bid6 = lib6.conn.execute("SELECT id FROM batches LIMIT 1").fetchone()["id"]
    sp6 = lib6.conn.execute(
        "SELECT code, cn FROM species ORDER BY code LIMIT 9").fetchall()
    from PIL import Image as _ImgT
    for i, r in enumerate(sp6):
        pth = D6 / f"t{i}.jpg"
        im = _ImgT.new("RGB", (140, 100), (20 * i, 100, 160 - 10 * i))
        im.save(pth, quality=80)
        pid = lib6.add_photo(str(pth), media.file_hash(pth),
                             pth.stat().st_size, pth.stat().st_mtime,
                             im.size[0], im.size[1], bid6)
        lib6.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-11-25 09:00:{i:02d}"))
        lib6.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,"
            "source) VALUES(?,?,1,0.9,'detect')", (pid, r["code"]))
        lib6.set_aesthetic(pid, 6.0 + i * 0.1)
    lib6.conn.commit()
    dest6 = SITE_OUT / "site_timeline"
    build_site(lib6, dest6)
    g6 = json.loads((dest6 / "gallery.json").read_text(encoding="utf-8"))
    m6 = g6["months"][0]
    check(m6["ym"] == "2026-11" and m6["ns"] == 9
          and len(m6.get("sp") or []) == 9
          and len({x["code"] for x in m6["sp"]}) == 9,
          "months[].sp: 当月9种去重全名单")
    tml6 = (dest6 / "timeline.html").read_text(encoding="utf-8")
    m_msp6 = re.search(r'<div class="msp">(.*?)</div>', tml6, re.S)
    m_dsp6 = re.search(r'<span class="dsp">(.*?)</span>', tml6, re.S)
    cn6 = [html.unescape(r["cn"]) for r in sp6]
    check(m_msp6 is not None
          and all(x in html.unescape(m_msp6.group(1)) for x in cn6),
          "时间轴月份级直接列出当月全部9种鸟名(去重)")
    check(m_dsp6 is not None
          and all(x in html.unescape(m_dsp6.group(1)) for x in cn6),
          "时间轴展开日期当天鸟种名全列(不再截前6种)")
    imgs6 = re.findall(r'<img\b[^>]*>', tml6)
    check(imgs6 and all('loading="lazy"' in x for x in imgs6),
          f"时间轴缩略图全部 loading=lazy ({len(imgs6)})")
    css6 = (dest6 / "style.css").read_text(encoding="utf-8")
    app6 = (dest6 / "app.js").read_text(encoding="utf-8")
    check(".mgroup.days-open .mwall" in css6
          and "days-open" in app6 and "details.days" in app6,
          "展开按日详情时收起月份照片墙(days-open 同步)")
    check("overflow-wrap:anywhere" in css6 and ".day > .dsp" in css6
          and "grid-template-columns:110px minmax(0,1fr)" in css6,
          "时间轴长鸟种名单自然换行不横向溢出")
    lib6.close()

    # ---------- [24] 第7/8项 生涯清单地区 + 年度回顾地区数/多列网格 ----------
    print("[24] 生涯清单地区 + 年度回顾地区数与多列网格")
    lf_feed = lib.lifer_feed()
    check(all(li.get("region_id") for li in lf_feed),
          "lifer_feed 提供 region_id(省级取数来源)")
    check("provincesVisited" in L["zh"]
          and L["zh"]["provincesVisited"] == "去过的地区"
          and bool(L["en"].get("provincesVisited")),
          "年度回顾「去过的地区」标签 zh/en 齐")
    check("provincesVisited" in appjs and "y.provinces" in appjs
          and "yprov" in appjs,
          "年度回顾顶部统计渲染去过的地区数(口径=provinces 省级)")
    # WS-9(W-V7): 今年新种栏最小宽 210 → 260px, 英文名不在单词中间断行
    check("lfgrid" in appjs and ".ylifers .lfgrid" in css_txt
          and "repeat(auto-fill" in css_txt and "minmax(260px,1fr)" in css_txt,
          "今年新种改为多列网格且栏最小宽 260px(用足宽度)")
    check(_flat(".ylifers .lf a{min-width:0;overflow-wrap:break-word;"
                "word-break:normal") in _flat(css_txt),
          "今年新种英文名不在单词中间断行(只在放不下整词时断)")
    check("overflow-wrap:anywhere" in css_txt
          and "word-break:break-word" in css_txt
          and ".ylifers .lf .lfd" in css_txt,
          "年度回顾中英混排/长名换行不溢出、日期不挤")
    check(all(isinstance(y.get("provinces"), list) for y in g["years"])
          and len(g["years"][0]["provinces"]) == 1,
          "年度 provinces 数据已有(省级)供顶部统计使用")

    # ---------- [25] WS-4: 月墙「每种先一张, 再按现有顺序补位」 ----------
    # 自建夹具(思路沿用 [19] 连拍夹具): 同一个月里 3 个鸟种, 种A=同组
    # 连拍3张(5★) + 种B=2张(5★, 不同组) + 种C=1张(5★)。db 候选表(档位→
    # 美学序 + 组去重)应为 [A1,B1,B2,C1]; 月墙展示顺序应为
    # [A1,B1,C1,B2](每种先一张, 再补种B第二张)。评分/标记/组去重不变。
    print("[25] WS-4 月墙多样性: 每种至少一张在前")
    D7 = PROJ / "data/_site_check_wall"
    if D7.exists():
        shutil.rmtree(D7)
    D7.mkdir(parents=True)
    lib7 = Library(D7)
    lib7.fill_species()
    lib7.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) "
        "VALUES('copy',?,'CN-AH',7)", (str(D7 / "src"),))
    bid7 = lib7.conn.execute("SELECT id FROM batches LIMIT 1").fetchone()["id"]
    ka7 = lib7.conn.execute(
        "SELECT code FROM species WHERE en LIKE '%kingfisher%' LIMIT 1"
    ).fetchone()["code"]
    kb7 = lib7.conn.execute(
        "SELECT code FROM species WHERE en LIKE '%mallard%' LIMIT 1"
    ).fetchone()["code"]
    kc7 = lib7.conn.execute(
        "SELECT code FROM species WHERE en LIKE '%gray heron%' LIMIT 1"
    ).fetchone()["code"]
    from PIL import Image as _ImgW

    def add_wall(name: str, code: str, gid: str, aest: float) -> int:
        p = D7 / f"{name}.jpg"
        # 每张颜色不同(名字末字符作种子), 否则内容相同 → 同一 file_hash
        im = _ImgW.new("RGB", (700, 500),
                       ((ord(name[-1]) * 37) % 256, 120,
                        (ord(name[1]) * 53) % 256))
        im.save(p, quality=85)
        pid = lib7.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                             p.stat().st_mtime, 700, 500, bid7)
        lib7.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, "2026-09-10 08:00:00"))
        lib7.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,"
            "source) VALUES(?,?,1,0.9,'detect')", (pid, code))
        lib7.conn.execute(
            "UPDATE photos SET rating=5, group_id=? WHERE id=?", (gid, pid))
        lib7.set_aesthetic(pid, aest)
        return pid

    a1 = add_wall("wA1", ka7, "gA", 9.0)      # 种A 连拍组 gA: 3帧
    a2 = add_wall("wA2", ka7, "gA", 8.9)
    a3 = add_wall("wA3", ka7, "gA", 8.8)
    b1 = add_wall("wB1", kb7, "gB1", 7.5)     # 种B: 2张不同组
    b2 = add_wall("wB2", kb7, "gB2", 7.4)
    c1 = add_wall("wC1", kc7, "", 7.0)        # 种C: 1张(无组)
    lib7.conn.commit()
    h7 = {r["pid"]: r["h"] for r in lib7.conn.execute(
        "SELECT id pid, file_hash h FROM photos")}
    dest7 = SITE_OUT / "site_wall"
    build_site(lib7, dest7)
    g7 = json.loads((dest7 / "gallery.json").read_text(encoding="utf-8"))
    m7 = next(m for m in g7["months"] if m["ym"] == "2026-09")
    wall7 = [p["h"] for p in m7["photos"]]
    cand7 = {h7[a1], h7[b1], h7[b2], h7[c1]}   # db 组去重后的候选集
    check(set(wall7) == cand7 and len(wall7) == 4,
          f"月墙候选集合不变(WS-4 只改展示顺序, 数据层未增删照片) ({len(wall7)})")
    check(wall7 == [h7[a1], h7[b1], h7[b2], h7[c1]],
          "gallery.json 月墙仍为 db 质量序[A1,B1,B2,C1](评分/去重未触碰)")

    def _front_covers_species(seq: list, code_of: dict) -> bool:
        """「每种至少一张在前」: 前 k 项(k=墙内鸟种数)覆盖全部鸟种。"""
        codes = []
        for h in seq:
            c = code_of.get(h) or ""
            if c and c not in codes:
                codes.append(c)
        if not codes:
            return True
        front = {code_of.get(h, "") for h in seq[:len(codes)]}
        return set(codes) <= front

    # 鸟种墙(全量清单)不受 WS-4 影响: 种A 墙仍是 [A1, A2, A3](组头+
    # 垫尾), 评分/去重未被触碰
    sp_a7 = next(s for s in g7["species"] if s["code"] == ka7)
    check([p["h"] for p in sp_a7["photos"]] == [h7[a1], h7[a2], h7[a3]],
          "种A鸟种墙仍 3 张全量(组头+垫尾), WS-4 未触碰鸟种墙")
    check(sum(sp_a7["months"]) == sp_a7["count"] == 3,
          "种A count/月柱不变(评分/标记/统计未被触碰)")
    # 渲染层: timeline.html 月墙=重排后的展示顺序(每种先一张再补第二张)
    tml7 = (dest7 / "timeline.html").read_text(encoding="utf-8")
    mwalls7 = re.findall(r'<div class="mwall" data-list>(.*?)</div>', tml7, re.S)
    shown7 = re.findall(r'data-h="([^"]+)"', mwalls7[0]) if mwalls7 else []
    check(len(mwalls7) == 1
          and shown7 == [h7[a1], h7[b1], h7[c1], h7[b2]],
          f"构建期时间轴月墙展示顺序=[A1,B1,C1,B2] (得 {shown7})")
    code_of7 = {p["h"]: s["code"] for s in g7["species"]
                for p in s.get("photos") or []}
    check(_front_covers_species(shown7, code_of7),
          "月墙性质: 前 k 项覆盖当月全部 k 个鸟种(每种至少一张在前)")
    lib7.close()

    # ---------- [26] WS-6/WS-1/WS-5/WS-7/WS-10/WS-16 静态检查 ----------
    print("[26] WS 静态检查: 对比度令牌/作品集网格/封面/区块标题/触控")
    # WS-6(W-V1/A3): --ink3 只留给装饰性眉题与坐标刻度——信息性文字类
    # 的选择器一律不再引用 --ink3(静态检查; 深浅色共用同一份规则)
    ink3_lines = [ln.strip() for ln in css_txt.splitlines()
                  if "--ink3" in ln]
    info_markers = (".card .en", ".note", "footer", ".ct", ".rinfo",
                    ".mlab em", ".lfd", ".rcount", ".lfc", ".lno", ".lsub",
                    ".cprow", ".ystats", ".y4 ", ".day em", ".flab",
                    "swcard")
    bad_ink3 = [ln for ln in ink3_lines
                if any(mk.replace(" ", "") in ln.replace(" ", "")
                       for mk in info_markers)]
    check(ink3_lines and not bad_ink3,
          f"--ink3 仅用于装饰性眉题/刻度/占位符; 信息性文字类不再引用 "
          f"({bad_ink3[:2]})")
    check("#7A8590" in css_txt,
          "浅色 --ink3 调为 #7A8590(白底 3.7:1); 深色值不变")
    # WS-6 附加(实测 4.42/4.15 < 4.5 后新增): 强调色文字变体 --accent-ink
    # (浅 #4C7163 在页面底/胶囊底 ≥4.8; 深色同 --accent)——边框/填充/
    # 图表仍用 --accent(装饰, ≥3:1)
    check("#4C7163" in css_txt and "color:var(--accent-ink)" in css_txt
          and css_txt.count("color:var(--accent-ink)") >= 5
          and "--accent-ink:#83B5A2" in css_txt,
          "强调色文字用 --accent-ink(浅 #4C7163 ≥4.5:1, 深=#accent)")
    # WS-1: 作品集网格独立类 + 手机两列 + 项宽=轨道宽
    check("grid cgrid" in appjs
          and _flat(".cgrid > .ph{min-width:0") in _flat(css_txt)
          and _flat("img{width:100%;height:auto}") in _flat(css_txt)
          and _flat("repeat(2,minmax(0,1fr))") in _flat(css_txt),
          "作品集网格 cgrid: 等宽轨道/项 min-width:0/图片原比例/手机两列")
    # WS-5: 封面 16:9 + 焦点偏上
    check(_flat("aspect-ratio:16/9") in _flat(css_txt)
          and _flat("object-position:50% 35%") in _flat(css_txt),
          "作品集封面 16:9, object-position 50% 35%(鸟在画面中上部)")
    # WS-7: 区块标题 sect(衬线 20px, 手机 18px)
    check(_flat(".sect{font-family:var(--serif);font-size:20px") in _flat(css_txt)
          and _flat(".sect{font-size:18px}") in _flat(css_txt),
          "区块标题 .sect 衬线 20px(手机 18px)")
    check('<h3 class="sect" data-i18n="best18">' in appjs
          and '<h3 class="sect" data-i18n="newList">' in appjs
          and '<h3 class="sect">' in appjs,
          "年度回顾两节与鸟种详情「作品」用区块标题样式(app.js)")
    # WS-10: 月份统计不拆行
    check(".mgroup .mlab em" in css_txt and "white-space:nowrap" in css_txt,
          "月份统计「36 张 · 3 鸟种」不拆行(整体换行)")
    # WS-16: 胶囊/按日查看 ≥36px; 主题按钮与滚动提示为内联 SVG
    check(_flat(".days summary{cursor:pointer;color:var(--accent-ink);"
                "font-size:var(--f-s);margin-top:var(--s3);"
                "min-height:var(--tap)") in _flat(css_txt),
          "「按日查看」触控目标 ≥36px(胶囊已是 var(--tap))")
    check("ICON_MOON" in appjs and "ICON_SUN" in appjs
          and "innerHTML = dark ? ICON_SUN : ICON_MOON" in appjs,
          "主题按钮运行期内联 SVG 月亮/太阳切换(不再用 ☾/☀ 字符)")
    check("aria-modal" in appjs and "e.key === \"Tab\"" in appjs,
          "灯箱 role=dialog + aria-modal + Tab 焦点陷阱")
    check('<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>'
          in idx, "首页滚动提示为内联 SVG(不再用 ⌄ 字符)")
    check("M20 14.5A8.5 8.5 0 0 1 9.5 4" in idx,
          "主题按钮初值为内联 SVG 月亮(构建期)")

    # ---------- [27] WS-12: 地区页无省市信息(不渲染全白地图) ----------
    print("[27] WS-12 地区页无省市信息: 说明替代地图, 保留地区列表")
    D8 = PROJ / "data/_site_check_noprov"
    if D8.exists():
        shutil.rmtree(D8)
    D8.mkdir(parents=True)
    lib8 = Library(D8)
    lib8.fill_species()
    lib8.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) "
        "VALUES('copy',?,'CN',1)", (str(D8 / "src"),))   # 国家级, 无省映射
    bid8 = lib8.conn.execute("SELECT id FROM batches LIMIT 1").fetchone()["id"]
    p8src = PROJ / "data/test_images/Alcedo_atthis.jpg"
    pid8 = lib8.add_photo(str(p8src), media.file_hash(p8src),
                          p8src.stat().st_size, p8src.stat().st_mtime, 900,
                          600, bid8)
    k8 = lib8.conn.execute(
        "SELECT code FROM species WHERE en LIKE '%kingfisher%' LIMIT 1"
    ).fetchone()["code"]
    lib8.conn.execute(
        "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
        (pid8, "2026-08-01 08:00:00"))
    lib8.conn.execute(
        "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
        "VALUES(?,?,1,0.9,'detect')", (pid8, k8))
    lib8.conn.commit()
    dest8 = SITE_OUT / "site_noprov"
    build_site(lib8, dest8)
    rgn8 = (dest8 / "regions.html").read_text(encoding="utf-8")
    check("noProvinces" in rgn8 and 'class="mapbox"' not in rgn8,
          "无省市信息: 不渲染地图, 显示「照片没有省市信息」说明")
    check('class="rrow"' in rgn8, "地区列表保留(国家级地区行照常输出)")
    check("data-i18n=\"noProvinces\">照片没有省市信息" in rgn8,
          "说明文案与 data-i18n 键齐(可切语言)")
    check('class="mapbox"' in rgn and rgn.count("<path") >= 30,
          "有省市信息的主夹具地区页仍渲染地图(不受影响)")
    # 验收修正2: 年度页年份小地图同规则——无省映射年份 map 数据为空
    # (app.js 渲染 noProvinces 说明), 有省映射年份照旧预渲染 SVG
    g8 = json.loads((dest8 / "gallery.json").read_text(encoding="utf-8"))
    check(g8["years"] and not (g8["years"][0].get("map") or ""),
          "无省市年份: years[].map 为空(不预渲染全白中国地图)")
    check(bool(g["years"][0].get("map")) and "<path" in g["years"][0]["map"],
          "有省市年份(主夹具): years[].map 仍预渲染省界 SVG")
    lib8.close()

    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
