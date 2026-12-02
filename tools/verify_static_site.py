# -*- coding: utf-8 -*-
"""静态图库站 v2 验证(规格 docs/执行规格-静态站v2 §十.1)。
Step 2 版: 数据层全量断言(v2 schema/口径/置信门/破图剔除/隐私/空库)。
页面/SEO/档位断言随 Step 3/4 实现就位后补齐(标注 STEP3/STEP4)。
夹具: 3真图鸟种 + 离线原图 + 视频 + reject(高星) + 低置信独种。"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}
TOKEN_RE = re.compile(r"__[A-Z][A-Z0-9_]{2,}__")


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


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
    if D.exists():
        shutil.rmtree(D)
    D.mkdir(parents=True)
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
    # 第4张: 同鸟种, 入库后删原图(模拟离线) → _prune_missing 剔除
    p4 = D / "b3.jpg"
    shutil.copy(PROJ / "data/test_images" / "_synth_3.jpg", p4)
    pid4 = add_photo(p4, codes[0], 0.9, "2026-05-21 09:00:00")
    lib.set_aesthetic(pid4, 1.0)     # 低分: 不抢 hero(它会被离线剔除)
    hashes[pid4] = media.file_hash(p4)
    # 第5张: 视频(is_video=1) → 数据层剔除
    p5 = D / "b4.jpg"
    shutil.copy(PROJ / "data/test_images" / "_synth_4.jpg", p5)
    pid5 = add_photo(p5, codes[1], 0.9, "2026-05-22 09:00:00")
    lib.conn.execute("UPDATE photos SET is_video=1 WHERE id=?", (pid5,))
    hashes[pid5] = media.file_hash(p5)
    # 第6张: reject 且 rating=5 → 剔除且不得有 1280 档
    p6 = D / "b5.jpg"
    shutil.copy(PROJ / "data/test_images" / "_synth_5.jpg", p6)
    pid6 = add_photo(p6, codes[2], 0.9, "2026-05-23 09:00:00",
                     rating=5, pick="reject")
    lib.set_aesthetic(pid6, 9.5)
    hashes[pid6] = media.file_hash(p6)
    # 第7张: 低置信未确认, 独占鸟种 → 整种不上站
    p7 = D / "b6.jpg"
    shutil.copy(PROJ / "data/test_images" / "_synth_6.jpg", p7)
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

    from app.core.static_site import build_site
    dest = D / "site"
    ret = build_site(lib, dest)
    gjs = (dest / "gallery.js").read_text(encoding="utf-8")
    g = json.loads((dest / "gallery.json").read_text(encoding="utf-8"))

    # ---------- [1] 结构(静态站v2: 9页+SEO文件) ----------
    print("[1] 结构")
    expected = ["index.html", "gallery.html", "species.html",
                "timeline.html", "regions.html", "year.html",
                "collection.html", "about.html", "404.html"]
    check(all((dest / n).is_file() for n in expected),
          f"9 页齐 ({ret.get('pages')})")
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
    check(all(s["best"] in {p["h"] for p in s["photos"]} for s in g["species"]),
          "best 在 photos 清单里")
    webs_reject = (dest / "images" / f"{h_reject}.1280.webp").exists()
    check(not webs_reject, "reject 高星照片无 1280 档")
    check(g["meta"]["photos"] == 3, f"meta.photos==3 ({g['meta']['photos']})")

    # ---------- [5] 置信门 ----------
    print("[5] 置信门")
    codes_in = {s["code"] for s in g["species"]}
    check(code_lowconf not in codes_in, "低置信独占鸟种不上站")
    check(g["meta"].get("excluded_species", 0) >= 1,
          f"excluded_species>=1 ({g['meta'].get('excluded_species')})")

    # ---------- [6] 档位(规格§四: 256全量/640代表/1280精选/1920仅Hero) ----------
    print("[6] 档位")
    n256 = len(list((dest / "images").glob("*.256.webp")))
    n640 = len(list((dest / "images").glob("*.640.webp")))
    n1280 = len(list((dest / "images").glob("*.1280.webp")))
    n1920 = len(list((dest / "images").glob("*.1920.webp")))
    # 预期: 256=上站照片数; 640=best∪月墙∪best18∪封面∩have; 1280=photos_by_h
    # big==1(含 prune 顺延同步); 1920 = hero 有则 1
    mids = {s["best"] for s in g["species"]}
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
    exp1920 = 1 if g["meta"].get("hero") else 0
    check(n256 == len(referenced),
          f"256 数==上站照片数 ({n256}=={len(referenced)})")
    check(n640 == exp640, f"640 数==代表/月墙/best18/封面 ({n640}=={exp640})")
    check(n1280 == exp1280, f"1280 数==big 清单 ({n1280}=={exp1280})")
    check(n1920 == exp1920, f"1920 仅 Hero ({n1920}=={exp1920})")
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
    leak = [pat for pat in (":\\\\", "/Users/", "/home/", "tmp2")
            if pat in gjs or pat in rgn]
    check(not leak, f"无本机路径片段 ({leak})")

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
    for n in expected:
        h = (dest / n).read_text(encoding="utf-8")
        for token in ("og:title", "og:image", "twitter:card",
                      'rel="canonical"', 'rel="icon"'):
            if token not in h:
                seo_bad.append((n, token))
    check(not seo_bad, f"9 页 SEO meta 齐 ({seo_bad[:3]})")
    sm = (dest / "sitemap.xml").read_text(encoding="utf-8")
    locs = sm.count("<loc>")
    exp_locs = 6 + len(g["years"]) + len(g["collections"])
    check(locs == exp_locs, f"sitemap 条数 {locs}=={exp_locs}")
    check("Sitemap:" in (dest / "robots.txt").read_text(encoding="utf-8"),
          "robots.txt 含 Sitemap")

    # ---------- [8] 空库 ----------
    print("[8] 空库")
    D2 = PROJ / "data/_site_check_empty"
    if D2.exists():
        shutil.rmtree(D2)
    D2.mkdir(parents=True)
    lib2 = Library(D2)
    lib2.fill_species()
    dest2 = D2 / "site"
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
    lib2.close()

    # ---------- [11] 返回值 ----------
    print("[11] 返回值")
    need_ret = {"species", "photos", "thumb", "web", "dest", "pages",
                "months", "pruned", "excluded_species"}
    check(need_ret <= set(ret), f"返回键齐 (缺 {need_ret - set(ret)})")

    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
