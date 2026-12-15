# -*- coding: utf-8 -*-
"""构建地区物种名录资产(assets/data/sp_regions.json)。

识别时按拍摄地区在该地区的物种名录里挑答案, 资产结构:
  {"regions": {eBird地区码: [我们的code, ...]},
   "id_map": {我们的region_id: eBird地区码}}

构建规则(2026-12二阶段, 以eBird现行清单为准, 剔除归错条目):
  对每个地区r, 有 data/_ebird_cache/spplist/<r>.json 缓存时:
    EB(r)  = eBird清单映射到模型标签的集合(见 to_our_label / spplist_to_labels)
    LEAK(r)= old[r]里不在EB(r)、但EB(r)里有它同源近缘种(kins)的条目
             ——即"能证明是归错的"; 命中豁免表的保留
    new[r] = (old[r] ∪ EB(r)) − LEAK(r)
  --fetch/--refresh 覆盖资产 regions 的全部地区键(不止 id_map 引用的),
  正常抓取后各地区都应有缓存; 确实没有缓存的地区原样不动(G1)。
  接线(2026-12三阶段): regions.json 里 isSelectable 的可选拍摄地区(除GLOBAL)
  全部接入 id_map——不在 id_map 的按别名表 ALIAS.get(id, id) 追加(内蒙古→
  CN-15、港澳台→HK/MO/TW、美国海外领地→两位码、AX→FI, 其余地域码即 eBird
  码; 个别地区 eBird 沿用旧 ISO 3166-2 码, 见 ALIAS 注释); 接线目标还没有
  名单的地区键, 新名单 = EB(r), 无缓存
  或名单为空直接报错(空名单=识别静默不过滤, 正是接入前的病根)。
  写盘前过守卫(G1~G7, 见 assert_guards/assert_wiring)。
  eBird今清单可能比SP旧版还少(省级清单滞后), 所以只删"能证明归错"的,
  其余保留并进报告"无法判定而保留"段。

eBird码→模型标签五级映射(to_our_label): 码直中→学名归一→英文名归一→
拆分回溯(该种曾是IOC某旧种的亚种→旧种标签)→不映射; 非species条目
(issf/form等)按reportAs归并到物种码; 合并跟随: 模型旧码在分类表里是
非species且带reportAs时, reportAs的种出现在清单里就算有。

依赖(第八节, 缺一不构建, 退出2): 分类表缓存taxonomy.json(缺则不带Key
兜底抓一次公开接口)、IOC参考库bird_reference.sqlite(bird_ioc表)、
SP人工对照表scripts_dev/ebird_overrides.json。

联网(--fetch/--refresh): Key 环境变量 EBIRD_API_KEY 优先, 否则
data/_site_sync/ebird_api_token; Key 只进请求头不打印。429→退出3,
403→Key无效退出2, 其他错误重试(2/4/8/16秒)后跳过。

产物格式(第九节, 为了进git后diff可读): 一个地区一行, 地区码升序,
列表sorted紧凑形式, id_map沿用磁盘资产原顺序, UTF-8/LF/末尾换行,
输出确定性。

用法:
  python tools/export_sp_regions.py             # 离线构建(需三依赖齐备)
  python tools/export_sp_regions.py --fetch     # 先联网抓缺失的eBird数据再构建
  python tools/export_sp_regions.py --from-sp   # 额外并入SP参考库重导名录(仅缓存地区)
  python tools/export_sp_regions.py --check     # 只内存构建, 与磁盘一致→0/否则1
  python tools/export_sp_regions.py --out PATH  # 输出到指定文件
  python tools/export_sp_regions.py --refresh   # 忽略缓存重新抓取(耗配额)
退出码: 0成功; 3=--fetch 因429中途中断(构建照常); 2=Key缺失/依赖缺失; 1=其他。
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
# SuperPicky 参考库目录: --sp-src 参数优先, 其次环境变量 SP_SRC; 都未提供时
# 打印中文提示并以非零码退出(见 _resolve_sp_src)。本脚本只读外部参考库。
SP: Path | None = None
ASSET = PROJ / "assets/data/sp_regions.json"
LABELS = PROJ / "assets/data/labels.json"
CATALOG = PROJ / "assets/data/species_catalog.json"   # 报告中文名(可选)
REGIONS = PROJ / "assets/data/regions.json"           # 可选拍摄地区(isSelectable)
CACHE_DIR = PROJ / "data/_ebird_cache"
TOKEN_FILE = PROJ / "data/_site_sync/ebird_api_token"
REPORT_FILE = PROJ / "data/_sp_regions_report.txt"
IOC_DB: Path | None = None    # bird_ioc 表(_resolve_sp_src 解析后有效)
OVERRIDES: Path | None = None   # SP人工对照表(_resolve_sp_src 解析后有效)

EBIRD_TAX_URL = "https://api.ebird.org/v2/ref/taxonomy/ebird?fmt=json"
EBIRD_SPPLIST_URL = "https://api.ebird.org/v2/product/spplist/{region}"
# spplist 抓取批次2的热门国家级地区(其后并入它们的省州级)
HOT_COUNTRIES = ["HK", "TW", "MO", "JP", "KR", "US", "AU", "GB", "SG",
                 "TH", "VN", "MY", "ID", "PH", "IN", "NZ", "CA", "DE",
                 "FR", "CH", "IT", "ES", "NL", "NO", "SE", "FI", "DK",
                 "PT", "TR", "AE", "ZA", "KE", "TZ", "CR", "PA", "EC",
                 "PE", "BR", "AR", "CL", "MX", "LK", "NP", "BT", "MM",
                 "KH", "LA"]
# 接线别名表(2026-12): regions.json 的可选拍摄地域 id ↔ eBird 地区码。
# 来历: (a) 0.7.0 旧导出按「国家码+英文名」对 id, 内蒙古在 regions.json 作
# "Nei Mongol Zizhiqu" 对不上 SP 库的 "Nei Mongol" 被静默丢弃; 港澳台在
# regions.json 是 CN 下面的 admin1, eBird 是独立码 HK/MO/TW; (b) 美国海外
# 领地 eBird 用两位码, 查 US-PR 这类码是空表; (c) 奥兰群岛 AX 无独立清单,
# 用芬兰 FI; (d) 印度个别邦与墨西哥城 eBird 沿用旧 ISO 3166-2 码(恰蒂斯加尔
# IN-CT、奥里萨 IN-OR、北阿坎德 IN-UL、达德拉-纳加尔哈维利 IN-DN、墨西哥城
# MX-DIF)。其余未接线的可选地区(日/印/墨/巴/加省州、US-DC)我们的地域码
# 就是 eBird 码, 不需要别名。
ALIAS = {
    "CN-NM": "CN-15",
    "CN-HK": "HK",
    "CN-MO": "MO",
    "CN-TW": "TW",
    "US-PR": "PR",
    "US-GU": "GU",
    "US-VI": "VI",
    "US-AS": "AS",
    "US-MP": "MP",
    "US-UM": "UM",
    "AX": "FI",
    # 印度/墨西哥城: eBird 沿用旧 ISO 码。达德拉-纳加尔哈维利和达曼-第乌
    # (IN-DH)是 2020 年合并后的软件地区, eBird 只有合并前达德拉-纳加尔哈维利
    # (IN-DN)的清单——是合并后地区的子集, 达曼-第乌的海岸鸟种会落到国家层。
    "IN-CG": "IN-CT",
    "IN-OD": "IN-OR",
    "IN-UK": "IN-UL",
    "MX-CMX": "MX-DIF",
    "IN-DH": "IN-DN",
}
TIMEOUT = 60              # 单请求超时(秒)
ATTEMPTS = 5              # 总尝试次数(首次+4次重试)
BACKOFF = (2, 4, 8, 16)   # 重试间隔(秒)
LEAK_MAX = 2000           # G3: 归错删除总数上限, 超出视为对应表出错

# 归错判定的例外(人工核对, 2026-12-12)。两个近缘种在同一地区都有分布时,
# "该地区有近缘种"不能证明这一条是归错的; eBird 的省级清单在物种拆分后常常滞后,
# 下面这些若删除, 模型在该地区就认不出。
LEAK_EXEMPT = {
    # 北星鸦: 与星鸦在川西北/滇西北/藏东南/陕南/甘肃/青海/宁夏同域分布,
    # eBird 这些省的清单目前只有星鸦
    "eurnut3": {"CN-51", "CN-53", "CN-54", "CN-61", "CN-62", "CN-63", "CN-64"},
    # 褐翅鸦雀: 四川与云南鸦雀(Suthora ricketti)同域
    "bnwpar2": {"CN-51"},
    # 红嘴钩嘴鹛(Black-crowned Scimitar-Babbler): 滇西北有分布
    "cobscb1": {"CN-53"},
}
# 整码豁免: 任何地区都不因"近缘种归错"删除
LEAK_EXEMPT_ALWAYS = {
    # 西伯利亚银鸥: 内陆大水体有冬候记录, 省级清单不全
    "veggul1",
}


class RateLimited(Exception):
    """eBird API 限流(HTTP 429)。"""


class ApiForbidden(Exception):
    """Key 无效或未授权(HTTP 403)。"""


def norm_name(name: str | None) -> str:
    """英文名归一化(与SP class_mapping.norm_name同法): 只留小写字母。"""
    return re.sub(r"[^a-z]", "", (name or "").lower())


def load_label_index(labels):
    """模型标签索引: (码集合, 学名归一→首码, 英文名归一→首码,
    学名归一→[全部码], 英文名归一→[全部码])。首码=出现顺序第一个
    (沿用setdefault语义); 组用于唯一性判定(拆分回溯④)与同学名近缘(kins iii)。"""
    codes: set[str] = set()
    sci_g: dict[str, list[str]] = {}
    en_g: dict[str, list[str]] = {}
    for l in labels:
        code = l.get("code")
        if not code:
            continue
        codes.add(code)
        sci = norm_name(l.get("sci"))
        if sci:
            sci_g.setdefault(sci, []).append(code)
        en = norm_name(l.get("en"))
        if en:
            en_g.setdefault(en, []).append(code)
    return (codes, {k: v[0] for k, v in sci_g.items()},
            {k: v[0] for k, v in en_g.items()}, sci_g, en_g)


def build_taxonomy_index(taxonomy: list) -> dict:
    """分类表→ speciesCode → (学名归一, 英文名归一, reportAs, category,
    学名原文)。学名原文供拆分回溯取「属+种加词」。"""
    idx: dict[str, tuple] = {}
    for t in taxonomy:
        code = t.get("speciesCode")
        if code:
            idx[code] = (norm_name(t.get("sciName")),
                         norm_name(t.get("comName")),
                         t.get("reportAs") or "",
                         t.get("category") or "",
                         t.get("sciName") or "")
    return idx


def to_our_label_ex(code: str, tax_idx: dict, lidx, split_map, memo=None):
    """to_our_label 的带追踪版, 另返回命中级别('直接'/'改名'/'拆分回溯')。"""
    if memo is not None and code in memo:
        return memo[code], None
    lab = None
    level = None
    codes, by_sci, by_en, sci_g, en_g = lidx
    if code in codes:
        lab, level = code, "直接"                        # ①码直中(含x杂交码)
    else:
        sci, en, _ra, _cat, raw = tax_idx.get(code, ("", "", "", "", ""))
        if sci and sci in by_sci:
            lab, level = by_sci[sci], "改名"             # ②学名归一
        elif en and en in by_en:
            lab, level = by_en[en], "改名"               # ③英文名归一
        elif raw:                                        # ④拆分回溯
            words = raw.split()
            if len(words) >= 2:
                parent = split_map.get((norm_name(words[0]),
                                        norm_name(words[1])))
                if parent:
                    g = sci_g.get(parent[0])
                    if g and len(g) == 1:
                        lab, level = g[0], "拆分回溯"    # 旧种按学名唯一
                    else:
                        g = en_g.get(parent[1])
                        if g and len(g) == 1:
                            lab, level = g[0], "拆分回溯"  # 其次按英文名唯一
    if memo is not None:
        memo[code] = lab
    return lab, level


def to_our_label(code: str, tax_idx: dict, lidx, split_map, memo=None):
    """eBird物种码→模型标签五级: ①码直中 ②学名归一 ③英文名归一
    ④拆分回溯(eBird新种曾是IOC某旧种的亚种→旧种标签, 按学名唯一、
    其次英文名唯一; 只认同属) ⑤不映射(模型不认识)。"""
    return to_our_label_ex(code, tax_idx, lidx, split_map, memo)[0]


def classify_code(e: str, tax_idx: dict, lidx, split_map, memo, stats):
    """单个清单码→标签(第四节): 直取标签; 非species按reportAs跳一层
    (没有reportAs丢弃); 对应统计按去重码计(经reportAs的按其物种码归类)。"""
    if e in memo:
        return memo[e]
    lab = None
    if e in lidx[0]:
        lab, level = e, "直接"
        stats["直接"] += 1
    else:
        _sci, _en, ra, cat, _raw = tax_idx.get(e, ("", "", "", "", ""))
        code = e
        if cat and cat != "species":
            if not ra:
                stats["模型不认识"] += 1
                memo[e] = None
                return None
            code = ra
        lab, level = to_our_label_ex(code, tax_idx, lidx, split_map)
        if lab is None:
            stats["模型不认识"] += 1
        else:
            stats[level] += 1
    memo[e] = lab
    return lab


def spplist_to_labels(entries, tax_idx, lidx, split_map, merge_follow,
                      memo, stats):
    """spplist(r) → EB(r) (第四节)。条目是 str(现网形态, 纯码可乱序)
    直取; dict 形态取 speciesCode。合并跟随: 模型旧码的 reportAs 种
    出现在清单里 → 该标签算有。"""
    raw: set[str] = set()
    for e in entries:
        if isinstance(e, str):
            if e:
                raw.add(e)
        else:
            c = e.get("speciesCode")
            if c:
                raw.add(c)
    out: set[str] = set()
    for lab, ra in merge_follow.items():
        if ra in raw:
            out.add(lab)
            if lab not in stats["merge_seen"]:
                stats["merge_seen"].add(lab)
                stats["合并跟随"] += 1
    for e in raw:
        lab = classify_code(e, tax_idx, lidx, split_map, memo, stats)
        if lab:
            out.add(lab)
    return out


def load_ioc(db_path: Path):
    """IOC参考库 bird_ioc 表 → [(属归一, 种加词归一, 英文名归一,
    [亚种加词归一...])]。亚种行(subspecies非空)挂在同 (属,种) 下。"""
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT genus, species_scientific, subspecies, "
                            "species_english FROM bird_ioc").fetchall()
    finally:
        conn.close()
    sp: dict[tuple, list] = {}
    for genus, sci, sub, en in rows:
        g, s = norm_name(genus), norm_name(sci)
        if not g or not s:
            continue
        d = sp.setdefault((g, s), ["", []])
        if sub:
            d[1].append(norm_name(sub))
        if en and not d[0]:
            d[0] = norm_name(en)
    return [(g, s, d[0], d[1]) for (g, s), d in sp.items()]


def build_split_map(ioc):
    """拆分回溯索引: (属, 亚种加词) → (旧种双名归一, 旧种英文名归一)。
    仅当该「属+亚种加词」唯一属于一个IOC物种时收录(歧义不收, 防误回溯)。"""
    cand: dict[tuple, set] = {}
    meta: dict[tuple, str] = {}
    for genus, sci, en, subsp in ioc:
        meta.setdefault((genus, sci), "")
        if en and not meta[(genus, sci)]:
            meta[(genus, sci)] = en
        for s in subsp:
            cand.setdefault((genus, s), set()).add((genus, sci))
    out: dict[tuple, tuple] = {}
    for key, parents in cand.items():
        if len(parents) == 1:
            g, s = next(iter(parents))
            out[key] = (g + s, meta.get((g, s), ""))
    return out


def load_sp_old_labels(db_path: Path, lidx):
    """SP旧类id → 模型标签(BirdCountInfo三级回退, 同sp_redo_lists:
    ebird_code在labels→学名归一→英文名归一)。id统一转字符串。"""
    codes, by_sci, by_en = lidx[0], lidx[1], lidx[2]
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT model_class_id, ebird_code, english_name, "
                            "scientific_name FROM BirdCountInfo "
                            "WHERE model_class_id IS NOT NULL").fetchall()
    finally:
        conn.close()
    out: dict[str, str | None] = {}
    for cid, code, en, sci in rows:
        lab = None
        if code and code in codes:
            lab = code
        else:
            s = norm_name(sci)
            if s and s in by_sci:
                lab = by_sci[s]
            else:
                n = norm_name(en)
                if n and n in by_en:
                    lab = by_en[n]
        out[str(cid)] = lab
    return out


def build_kins(ioc, lidx, tax_idx, overrides_map, old_labels):
    """同源近缘关系 kins(L) (第五节, 无向, 不含自身):
    (i) IOC三名: 物种双名+各亚种「属+亚种加词」按学名归一所对应的
        标签两两互为同源近缘;
    (ii) SP人工对照: 旧类id经三级回退的标签 与 对照表里指向它的
         eBird码对应的标签 两两互为同源近缘;
    (iii) 学名归一相同的标签两两互为同源近缘。"""
    codes, by_sci, by_en, _sci_g, _en_g = lidx
    adj: dict[str, set] = {}

    def link(a, b):
        if a and b and a != b:
            adj.setdefault(a, set()).add(b)
            adj.setdefault(b, set()).add(a)

    # (i) IOC 三名
    for genus, sci, _en, subsp in ioc:
        grp = []
        hit = by_sci.get(genus + sci)
        if hit:
            grp.append(hit)
        for s in subsp:
            hit = by_sci.get(genus + s)
            if hit:
                grp.append(hit)
        for i in range(len(grp)):
            for j in range(i + 1, len(grp)):
                link(grp[i], grp[j])
    # (ii) SP 人工对照表: 反转 eBird码→旧类id 得 旧类id→eBird码列表
    old_codes: dict[str, list[str]] = {}
    for c, ids in overrides_map.items():
        for oid in ids:
            old_codes.setdefault(str(oid), []).append(str(c))
    for oid, ecs in old_codes.items():
        grp = []
        fl = old_labels.get(oid)
        if fl:
            grp.append(fl)
        for c in ecs:
            if c in codes:
                lab = c
            else:
                sci, en, _ra, _cat, _raw = tax_idx.get(c, ("", "", "", "", ""))
                if sci and sci in by_sci:
                    lab = by_sci[sci]
                elif en and en in by_en:
                    lab = by_en[en]
                else:
                    lab = None
            if lab:
                grp.append(lab)
        for i in range(len(grp)):
            for j in range(i + 1, len(grp)):
                link(grp[i], grp[j])
    # (iii) 同学名分组
    for g in lidx[3].values():
        for i in range(len(g)):
            for j in range(i + 1, len(g)):
                link(g[i], g[j])
    return adj


def exempt_pair_set():
    """LEAK_EXEMPT 展开 (地区, 码) 对。"""
    return {(r, lab) for lab, rs in LEAK_EXEMPT.items() for r in rs}


def leak_of(region: str, old_list, eb, kins):
    """LEAK(r) (第三节): 旧有但不在EB, 且EB里有它的同源近缘种, 且不在
    豁免表/整码豁免——即"能证明是归错"的条目。"""
    pairs = exempt_pair_set()
    out: set[str] = set()
    for lab in old_list:
        if lab in eb:
            continue
        if (region, lab) in pairs or lab in LEAK_EXEMPT_ALWAYS:
            continue
        if any(x in eb for x in kins.get(lab, ())):
            out.add(lab)
    return out


def load_selectable_ids() -> list[str]:
    """可选拍摄地区 id(assets/data/regions.json 里 isSelectable 且非
    GLOBAL), 保持文件顺序。"""
    regs = json.loads(REGIONS.read_text(encoding="utf-8"))["regions"]
    return [r["id"] for r in regs
            if r.get("isSelectable") and r.get("id") != "GLOBAL"]


def wire_id_map(id_map: dict, selectable_ids) -> tuple[dict, list[str]]:
    """接线: 可选拍摄地区不在 id_map 的, id_map[id] = 别名表.get(id, id),
    追加在现有条目之后按我们的 id 升序; 现有条目的值与顺序一律不动。
    返回 (新id_map, 新接线的我们的id列表)。"""
    added = sorted(i for i in selectable_ids if i not in id_map)
    out = dict(id_map)
    for i in added:
        out[i] = ALIAS.get(i, i)
    return out, added


def load_cache_list(path: Path) -> list | None:
    """读缓存 JSON list; 不存在/损坏/非list → None(该来源无数据)。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, list) else None


def load_asset(path: Path) -> dict:
    """读磁盘现有名录资产(构建以它为底); 缺失/损坏按空资产。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"regions": {}, "id_map": {}}
    return {"regions": data.get("regions") or {},
            "id_map": data.get("id_map") or {}}


def atomic_write_text(path: Path, text: str) -> None:
    """同目录临时文件 + os.replace 原子写(避免半截文件被读到)。
    Windows 上杀毒/索引器会让 replace 偶发 PermissionError(winerror
    5=拒绝访问 / 32=共享冲突, XMP 写回踩过), 此处最多尝试 3 次
    (间隔 0.1/0.3 秒); 其他异常原样抛, 失败路径不残留 .tmp。"""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    try:
        for attempt in range(3):
            try:
                os.replace(tmp, path)
                return
            except PermissionError as e:
                if getattr(e, "winerror", None) not in (5, 32) or attempt == 2:
                    raise
                time.sleep((0.1, 0.3)[attempt])
    finally:
        if tmp.exists():     # 失败路径不残留 .tmp(成功时已被 replace 挪走)
            try:
                tmp.unlink()
            except OSError:
                pass


def format_asset(out: dict) -> str:
    """第九节产物格式: 一个地区一行, 地区码升序, 列表sorted紧凑形式,
    id_map沿用原顺序, UTF-8/LF/末尾换行; 同输入逐字节相同(确定性)。"""
    regs = out["regions"]
    idm = out["id_map"]
    lines = ["{", '"regions": {']
    for i, (r, lst) in enumerate(sorted(regs.items())):
        comma = "," if i < len(regs) - 1 else ""
        lines.append(f'"{r}": {json.dumps(sorted(lst), ensure_ascii=False)}'
                     f"{comma}")
    lines.append("},")
    lines.append('"id_map": {')
    for i, (k, v) in enumerate(idm.items()):
        comma = "," if i < len(idm) - 1 else ""
        lines.append(f'"{k}": "{v}"{comma}')
    lines.append("}")
    lines.append("}")
    return "\n".join(lines) + "\n"


def load_build_deps():
    """构建三依赖(第八节): 分类表缓存(缺则不带Key兜底抓一次公开接口,
    仍失败→None)、IOC参考库、SP人工对照表。任一缺失打印明确提示并
    返回 None(调用方退出2), 不静默降级——缺了拆分关系会误删。"""
    _resolve_sp_src(None)
    tax = load_cache_list(CACHE_DIR / "taxonomy.json")
    if tax is None:
        try:
            data = fetch_json(EBIRD_TAX_URL)     # 公开接口, 请求不带Key
        except Exception as e:
            print(f"分类表缓存缺失且兜底抓取失败({type(e).__name__}): "
                  "先跑 --fetch 或恢复 data/_ebird_cache/taxonomy.json")
            return None
        if not isinstance(data, list):
            print("分类表兜底抓取响应不是 JSON list, 放弃构建")
            return None
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        atomic_write_text(CACHE_DIR / "taxonomy.json",
                          json.dumps(data, ensure_ascii=False))
        tax = data
        print(f"分类表缓存缺失, 已兜底抓取: {len(tax)} 条")
    if not IOC_DB.exists():
        print(f"IOC 参考库缺失: {IOC_DB}")
        return None
    if not OVERRIDES.exists():
        print(f"SP 对照表缺失: {OVERRIDES}")
        return None
    try:
        overrides = json.loads(OVERRIDES.read_text(encoding="utf-8"))["map"]
    except (ValueError, KeyError) as e:
        print(f"SP 对照表格式错误({type(e).__name__}): {OVERRIDES}")
        return None
    return {"tax": tax, "ioc": load_ioc(IOC_DB), "overrides": overrides,
            "ioc_db": IOC_DB}


def build_offline(asset: dict, labels, deps, *, sp_lists=None,
                  selectable_ids=None):
    """离线构建(第三节): 有eBird缓存的地区 new[r]=(old∪EB)−LEAK,
    无缓存地区原样不动(G1); id_map 接线追加(三阶段), 现有条目不动;
    接线目标还没有名单的地区键, 新名单 = EB(r)。
    返回 (新资产, info); info 含 eb/leak/缓存地区集/对应统计/kins,
    供守卫与报告; 不联网不写文件(verify 幂等检查直接调用)。
    deps: {"tax": [...], "ioc": [...], "overrides": {码: [旧类id]},
           "ioc_db": Path 或 None, "old_labels": {id: 标签}(可替身)}"""
    old_r: dict = asset["regions"]
    selectable = (list(selectable_ids) if selectable_ids is not None
                  else load_selectable_ids())
    id_map, wired_ids = wire_id_map(asset["id_map"], selectable)
    lidx = load_label_index(labels)
    tax_idx = build_taxonomy_index(deps["tax"])
    split_map = build_split_map(deps["ioc"])
    # 合并跟随: 模型标签的码在分类表里是非species且带reportAs
    merge_follow = {}
    for lab in lidx[0]:
        t = tax_idx.get(lab)
        if t and t[3] != "species" and t[2]:
            merge_follow[lab] = t[2]
    old_labels = deps.get("old_labels")
    if old_labels is None:
        old_labels = load_sp_old_labels(deps["ioc_db"], lidx)
    kins = build_kins(deps["ioc"], lidx, tax_idx, deps["overrides"],
                      old_labels)
    memo: dict = {}
    stats = {"直接": 0, "改名": 0, "拆分回溯": 0, "模型不认识": 0,
             "合并跟随": 0, "merge_seen": set()}
    eb_map: dict[str, set] = {}
    leak_map: dict[str, set] = {}
    cached: set[str] = set()
    new_r: dict[str, list] = {}
    for r, old in old_r.items():
        entries = load_cache_list(CACHE_DIR / "spplist" / f"{r}.json")
        if entries is None:
            new_r[r] = sorted(old)     # G1: 无eBird缓存的地区原样不动
            continue
        cached.add(r)
        eb = spplist_to_labels(entries, tax_idx, lidx, split_map,
                               merge_follow, memo, stats)
        lk = leak_of(r, old, eb, kins)
        eb_map[r] = eb
        leak_map[r] = lk
        base = set(old) | set(sp_lists.get(r, ()) if sp_lists else ())
        new_r[r] = sorted((base | eb) - lk)
    # 接线目标里还没有名单的地区键: 新名单 = EB(r)(没有旧条目, 不涉及
    # 归错删除); 无缓存或映射后为空直接报错——空名单=识别静默不过滤
    wired_targets: list[str] = []
    for rid in wired_ids:
        rc = id_map[rid]
        if rc in new_r:
            continue
        entries = load_cache_list(CACHE_DIR / "spplist" / f"{rc}.json")
        if entries is None:
            raise ValueError(f"接线地区 {rid}→{rc} 没有 eBird 缓存, "
                             "拒绝生成空名单")
        eb = spplist_to_labels(entries, tax_idx, lidx, split_map,
                               merge_follow, memo, stats)
        if not eb:
            raise ValueError(f"接线地区 {rid}→{rc} 的名单为空, 拒绝生成空名单")
        new_r[rc] = sorted(eb)
        eb_map[rc] = eb
        leak_map[rc] = set()
        cached.add(rc)
        wired_targets.append(rc)
    out = {"regions": new_r, "id_map": id_map}
    info = {"eb": eb_map, "leak": leak_map, "cached": cached,
            "stats": stats, "kins": kins,
            "wired_ids": wired_ids, "wired_targets": wired_targets}
    return out, info


def assert_guards(old_r, new_r, eb_map, leak_map, cached):
    """写盘前守卫(第七节): 违反即抛 ValueError, 不写盘。
    G1 无缓存地区原样不动; G2 删除皆符合LEAK定义; G3 归错删除总数
    ≤2000; G4 有缓存地区规模≥0.9倍; G5 EB必须全部保留。"""
    for r, old in old_r.items():
        if r not in cached and sorted(new_r[r]) != sorted(old):
            raise ValueError(f"G1 无eBird缓存地区被改动: {r}")
    for r, old in old_r.items():
        deleted = set(old) - set(new_r[r])
        bad = deleted - leak_map.get(r, set())
        if bad:
            raise ValueError(f"G2 不符合LEAK定义的删除: {r} {sorted(bad)[:5]}")
    n_del = sum(len(v) for v in leak_map.values())
    if n_del > LEAK_MAX:
        raise ValueError(f"G3 归错删除总数 {n_del} > {LEAK_MAX}, "
                         "对应表可能出错")
    for r in cached:
        n_old = len(old_r.get(r, ()))
        if len(new_r[r]) * 10 < n_old * 9:
            raise ValueError(f"G4 地区 {r} 规模骤减: "
                             f"{n_old}->{len(new_r[r])} (<0.9倍)")
        miss = eb_map[r] - set(new_r[r])
        if miss:
            raise ValueError(f"G5 EB未全部保留: {r} 缺 {sorted(miss)[:5]}")


def assert_wiring(old_id_map, new_id_map, wired_ids, selectable,
                  old_r, new_r, wired_targets) -> None:
    """接线守卫: G6=现有 id_map 条目不变(值与顺序)、只允许追加接线条目;
    regions 只允许追加接线目标键; G7=每个可选拍摄地区(除GLOBAL)都在
    id_map 里。违反即抛 ValueError 不写盘。"""
    if list(new_id_map.items())[:len(old_id_map)] != list(old_id_map.items()):
        raise ValueError("G6 现有 id_map 条目被改动(值或顺序)")
    grown = set(new_id_map) - set(old_id_map)
    if grown != set(wired_ids):
        raise ValueError(f"G6 id_map 新增条目与接线集合不一致: "
                         f"{sorted(grown ^ set(wired_ids))[:6]}")
    miss = [i for i in selectable if i != "GLOBAL" and i not in new_id_map]
    if miss:
        raise ValueError(f"G7 可选拍摄地区未接线: {sorted(miss)[:6]}")
    grown_r = set(new_r) - set(old_r)
    if grown_r != set(wired_targets):
        raise ValueError(f"regions 新增键与接线目标不一致: "
                         f"{sorted(grown_r ^ set(wired_targets))[:6]}")


def assert_keys_kept(old_r, new_r, allowed_new=frozenset()) -> None:
    """写前自检: 地区键只增不减——旧键必须全在, 新键必须是接线目标。"""
    missing = set(old_r) - set(new_r)
    if missing:
        raise ValueError(f"地区键丢失: {sorted(missing)[:5]}")
    extra = set(new_r) - set(old_r) - set(allowed_new)
    if extra:
        raise ValueError(f"非接线目标的新地区键: {sorted(extra)[:5]}")


def fetch_order(values) -> list[str]:
    """spplist 抓取顺序: ①CN与全部CN-* ②热门国家级+它们的省州(按码排序)
    ③其余按地区码字母序。地区码 = 资产 regions 的全部键(含未入 id_map 的地区)。"""
    vals = set(values)
    b1 = sorted(v for v in vals if v == "CN" or v.startswith("CN-"))
    hot = set(HOT_COUNTRIES)
    b2c = [c for c in HOT_COUNTRIES if c in vals]
    b2p = sorted(v for v in vals
                 if "-" in v and v.split("-", 1)[0] in hot
                 and v not in b1 and v not in b2c)
    rest = vals - set(b1) - set(b2c) - set(b2p)
    return b1 + b2c + b2p + sorted(rest)


def load_api_key(env=None, token_file: Path = TOKEN_FILE) -> str | None:
    """eBird Key: 环境变量 EBIRD_API_KEY 优先, 否则读 token 文件(去空白);
    都没有返回 None。Key 只放进请求头, 任何路径都不打印。"""
    env = os.environ if env is None else env
    v = env.get("EBIRD_API_KEY")
    if v and v.strip():
        return v.strip()
    try:
        v = token_file.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return v or None


def fetch_json(url: str, key: str | None = None, *, opener=None,
               timeout: int = TIMEOUT):
    """GET 并解析 JSON(超时60秒, 最多5次尝试, 间隔2/4/8/16秒)。
    429→RateLimited; 403→ApiForbidden; 其他网络错误/5xx/响应中断
    (IncompleteRead等HTTPException) 重试后抛最后一次。
    opener 可注入假对象(verify用), 默认按环境变量(HTTPS_PROXY)走系统代理。"""
    op = opener or urllib.request.build_opener()
    req = urllib.request.Request(url)
    if key:
        req.add_header("X-eBirdApiToken", key)
    last: Exception | None = None
    for attempt in range(ATTEMPTS):
        if attempt:
            time.sleep(BACKOFF[attempt - 1])
        try:
            with op.open(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise RateLimited(url) from e
            if e.code == 403:
                raise ApiForbidden(url) from e
            last = e                 # 5xx 等按可重试处理
        except (urllib.error.URLError, http.client.HTTPException,
                TimeoutError, OSError, ValueError) as e:
            last = e                 # 超时/连接失败/响应中断/JSON坏
    assert last is not None
    raise last


def ensure_taxonomy(cache_dir: Path, fetcher, log=print, refresh=False):
    """确保分类表进缓存(taxonomy.json, 请求不带Key); 返回分类表list,
    缺缓存/抓取失败返回 None(构建会因依赖缺失退出, 见 load_build_deps)。"""
    path = cache_dir / "taxonomy.json"
    if not refresh:
        cached = load_cache_list(path)
        if cached is not None:
            return cached
    try:
        data = fetcher(EBIRD_TAX_URL)
    except Exception as e:      # 软失败: IncompleteRead等HTTPException也不致命
        log(f"分类表抓取失败({type(e).__name__}), 本次不含分类表数据")
        return None
    if not isinstance(data, list):
        log("分类表响应不是 JSON list, 不落盘")
        return None
    atomic_write_text(path, json.dumps(data, ensure_ascii=False))
    log(f"分类表已缓存: {len(data)} 条")
    return data


def fetch_splists(cache_dir: Path, todo, fetcher, log=print, refresh=False):
    """逐地区抓缺失的 spplist 进缓存(带Key)。返回 (是否因429中断, 跳过列表)。
    429: 打印进度并中断; 403: 抛 ApiForbidden 由调用方处理; 其他失败
    重试后仍不行则跳过该地区记录之, 继续后面的。"""
    skipped: list[tuple[str, str]] = []
    for rc in todo:
        path = cache_dir / "spplist" / f"{rc}.json"
        if not refresh and path.exists():
            continue
        try:
            data = fetcher(EBIRD_SPPLIST_URL.format(region=rc))
        except RateLimited:
            have = sum(1 for x in todo
                       if (cache_dir / "spplist" / f"{x}.json").exists())
            log(f"已缓存 {have}/{len(todo)} 个地区，触发限流，"
                "稍后重跑 --fetch 续传")
            return True, skipped
        except ApiForbidden:
            raise
        except (OSError, ValueError, http.client.HTTPException) as e:
            skipped.append((rc, type(e).__name__))
            log(f"  {rc}: 抓取失败({type(e).__name__}), 跳过")
            continue
        if not isinstance(data, list):
            skipped.append((rc, "非list响应"))
            log(f"  {rc}: 响应不是 JSON list, 跳过")
            continue
        atomic_write_text(path, json.dumps(data, ensure_ascii=False))
        log(f"  {rc}: 已缓存 {len(data)} 条")
    return False, skipped


def sp_redo_lists() -> dict[str, list[str]]:
    """--from-sp: 从 SuperPicky 参考库重出名录(原一次性导出逻辑的主体)。
    区域id映射不在此重算——id_map 一律沿用磁盘资产, 这里只出名录。
    返回 {eBird区域码: [我们的code,...]}; 参考库缺失抛 OSError。"""
    _resolve_sp_src(None)
    db = SP / "birdid/data/ebird_regions.db"
    ref_db = SP / "birdid/data/bird_reference.sqlite"
    if not db.exists() or not ref_db.exists():
        raise OSError(f"SuperPicky 参考库缺失: {db} 或 {ref_db}")
    conn = sqlite3.connect(str(db))
    ref = sqlite3.connect(str(ref_db))
    ref.row_factory = sqlite3.Row

    lidx = load_label_index(
        json.loads(LABELS.read_text(encoding="utf-8")))

    # 鸟种库类别 → 我们的模型code。三级回退(与SP class_mapping.build_class_map
    # 同思路, 方向相反): eBird代码 → 学名 → 归一化英文名。
    # 背景(2026-11-03): SP鸟种库沿用旧分类(whimbr=中杓鹬), 我们的模型用拆分后
    # 的whimbr5/whimbr3; 只按代码匹配会把中杓鹬等15种从上海名录里丢掉,
    # 导致硬过滤永远排除正确答案(画框也认不出)。
    codes, by_sci, by_en = lidx[0], lidx[1], lidx[2]
    cid2code: dict[int, str] = {}
    stats = {"code": 0, "sci": 0, "en": 0, "miss": 0}
    misses: list[tuple] = []
    for r in ref.execute(
            "SELECT model_class_id, ebird_code, english_name, scientific_name "
            "FROM BirdCountInfo WHERE model_class_id IS NOT NULL"):
        cid = r["model_class_id"]
        code = r["ebird_code"]
        if code and code in codes:
            cid2code[cid] = code
            stats["code"] += 1
            continue
        sci = norm_name(r["scientific_name"])
        if sci and sci in by_sci:
            cid2code[cid] = by_sci[sci]
            stats["sci"] += 1
            continue
        en = norm_name(r["english_name"])
        if en and en in by_en:
            cid2code[cid] = by_en[en]
            stats["en"] += 1
            continue
        stats["miss"] += 1
        if len(misses) < 15:
            misses.append((code, r["english_name"], r["scientific_name"]))
    print(f"SP重导类别映射: 代码 {stats['code']} / 学名 {stats['sci']} / "
          f"英文名 {stats['en']} / 无法映射 {stats['miss']}")
    if misses:
        print("  无法映射样例:", misses)

    regions: dict[str, set[str]] = {}
    miss = hit = 0
    for reg, cid in conn.execute("SELECT region, class_id FROM region_species"):
        code = cid2code.get(cid)
        if code is None:
            miss += 1
            continue
        regions.setdefault(reg, set()).add(code)
        hit += 1
    print(f"SP重导: region_species行 命中我们物种 {hit}, 丢弃 {miss}")
    print(f"SP重导: eBird区域数 {len(regions)} (省州级 "
          f"{sum(1 for r in regions if '-' in r)})")
    conn.close()
    ref.close()
    return {r: sorted(v) for r, v in sorted(regions.items())}


def load_cn_names() -> dict:
    """报告用中文名(读 species_catalog.json, 可选依赖; 读不到回退英文名)。"""
    try:
        cat = json.loads(CATALOG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {c.get("code"): c.get("cn") or "" for c in cat if c.get("code")}


def make_report(out, old, labels, info, cn_names) -> str:
    """构建报告(第十节): 对应表统计/总览/归错删除清单/无法判定而保留/
    逐地区原->新/孤儿。"""
    old_r: dict = old["regions"]
    new_r: dict = out["regions"]
    eb_map, leak_map, cached = info["eb"], info["leak"], info["cached"]
    kins, stats = info["kins"], info["stats"]
    pairs = exempt_pair_set()
    lab = {l["code"]: l for l in labels}

    def name_of(code):
        return cn_names.get(code) or lab.get(code, {}).get("en", "")

    lines = ["==== sp_regions 构建报告(eBird现行清单为准, 剔除归错条目) ===="]
    lines.append(f"地区总数: {len(new_r)} (id_map {len(out['id_map'])} 条), "
                 f"有eBird缓存 {len(cached)} 个")
    lines.append(f"对应表: 直接 {stats['直接']} / 改名 {stats['改名']} / "
                 f"拆分回溯 {stats['拆分回溯']} / 合并跟随 {stats['合并跟随']}, "
                 f"模型不认识的eBird现行种 {stats['模型不认识']}")
    add_pairs = sum(len(eb_map[r] - set(old_r.get(r, ()))) for r in cached)
    add_species = {L for r in cached
                   for L in eb_map[r] - set(old_r.get(r, ()))}
    del_pairs = sum(len(v) for v in leak_map.values())
    del_species = {L for v in leak_map.values() for L in v}
    lines.append(f"相对磁盘旧资产: eBird新增 {add_pairs} 条 / "
                 f"{len(add_species)} 种; 归错删除 {del_pairs} 条 / "
                 f"{len(del_species)} 种")
    wired = info.get("wired_ids") or []
    if wired:
        lines.append("")
        lines.append(f"接线(可选拍摄地区 → eBird码 → 名单条数): {len(wired)} 个:")
        for rid in wired:
            rc = out["id_map"][rid]
            lines.append(f"  {rid} → {rc} ({len(new_r[rc])})")

    # 归错删除清单: 每种一行(地区数/中文名或英文名/学名/同源近缘种)+地区
    del_by: dict[str, set] = {}
    kin_hit: dict[str, set] = {}
    for r, lk in leak_map.items():
        for lab_ in lk:
            del_by.setdefault(lab_, set()).add(r)
            for x in kins.get(lab_, ()):
                if x in eb_map[r]:
                    kin_hit.setdefault(lab_, set()).add(x)
    lines.append("")
    lines.append(f"归错删除 {len(del_species)} 种 / {del_pairs} 条:")
    for lab_ in sorted(del_by):
        rs = del_by[lab_]
        kin = ", ".join(sorted(kin_hit.get(lab_, ())))
        lines.append(f"  {lab_} {name_of(lab_)} {lab.get(lab_, {}).get('sci', '')}"
                     f" | {len(rs)}个地区 | 同源近缘: {kin or '(无)'}")
        shown = sorted(rs)[:30]
        tail = f" 等{len(rs)}个地区" if len(rs) > 30 else ""
        lines.append(f"    地区: {', '.join(shown)}{tail}")

    # 旧有但eBird现清单没有、无法判定归错而保留
    kept_by: dict[str, set] = {}
    kept_pairs = kept_exempt = 0
    for r in cached:
        kept = set(new_r[r]) - eb_map[r]
        kept_pairs += len(kept)
        for lab_ in kept:
            kept_by.setdefault(lab_, set()).add(r)
            if (r, lab_) in pairs or lab_ in LEAK_EXEMPT_ALWAYS:
                kept_exempt += 1
    lines.append("")
    lines.append(f"旧名录有、eBird现清单没有、无法判定归错而保留: "
                 f"{kept_pairs} 条 / {len(kept_by)} 种 (含豁免 {kept_exempt} 条):")
    for lab_, rs in sorted(kept_by.items(),
                           key=lambda t: (-len(t[1]), t[0]))[:40]:
        lines.append(f"  {lab_} {name_of(lab_)} "
                     f"{lab.get(lab_, {}).get('sci', '')} {len(rs)}个地区")

    # 逐地区 原 -> 新: 中国全部列出, 其他只列有变化的(最多60行)
    lines.append("")
    lines.append("逐地区 原 -> 新:")

    def row(r):
        o, n = len(old_r.get(r, ())), len(new_r[r])
        a = len(eb_map[r] - set(old_r.get(r, ()))) if r in eb_map else 0
        d = len(leak_map.get(r, ()))
        return f"  {r:<9}{o} -> {n} (+{a} -{d})"

    cn = sorted(r for r in new_r if r == "CN" or r.startswith("CN-"))
    for r in cn:
        lines.append(row(r))
    others = [(r, len(set(new_r[r]) ^ set(old_r.get(r, ()))))
              for r in new_r if r not in set(cn) and new_r[r] != old_r.get(r)]
    others.sort(key=lambda t: (-t[1], t[0]))
    if others:
        lines.append(f"其他地区有变化 {len(others)} 个:")
        for r, _d in others[:60]:
            lines.append(row(r))
        rest = others[60:]
        if rest:
            lines.append(f"  其余 {len(rest)} 个地区有变化(略)")

    # 孤儿: 不在任何地区名录里的模型类别
    old_all: set[str] = set()
    for v in old_r.values():
        old_all.update(v)
    new_all: set[str] = set()
    for v in new_r.values():
        new_all.update(v)
    before = sorted(set(lab) - old_all)
    after = sorted(set(lab) - new_all)
    lines.append("")
    lines.append(f"孤儿(不在任何地区名录的模型类别): {len(before)} -> {len(after)}")
    lines.append(f"剩余 {len(after)} 个:")
    for c in after:
        lines.append(f"  {c} {name_of(c)} {lab.get(c, {}).get('sci', '')}")
    return "\n".join(lines)


def _resolve_sp_src(cli_val: str | None) -> Path:
    """解析 SuperPicky 参考库目录: --sp-src 参数优先, 其次环境变量 SP_SRC;
    都未提供时打印中文提示并以非零码退出。可重复调用(已解析则直接返回)。"""
    global SP, IOC_DB, OVERRIDES
    if SP is not None:
        return SP
    src = cli_val or os.environ.get("SP_SRC")
    if not src:
        print("未提供 SuperPicky 参考库目录: 请加参数 --sp-src <目录>, "
              "或设置环境变量 SP_SRC(目录下应有 birdid/data 参考库)。")
        sys.exit(2)
    SP = Path(src)
    IOC_DB = SP / "birdid/data/bird_reference.sqlite"     # bird_ioc 表
    OVERRIDES = SP / "scripts_dev/ebird_overrides.json"   # SP人工对照表
    return SP


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="sp_regions 名录构建(eBird现行清单为准, 剔除归错条目)")
    ap.add_argument("--fetch", action="store_true",
                    help="联网抓取缺失的 eBird 数据进缓存(需Key)后再构建")
    ap.add_argument("--from-sp", action="store_true",
                    help="额外并入从 SuperPicky 参考库重新导出的名录(仅缓存地区)")
    ap.add_argument("--sp-src", default=None,
                    help="SuperPicky 参考库目录(优先; 也可用环境变量 SP_SRC)")
    ap.add_argument("--check", action="store_true",
                    help="只在内存构建并与磁盘资产比对, 不写任何文件")
    ap.add_argument("--out", default=str(ASSET),
                    help="输出文件(默认 assets/data/sp_regions.json)")
    ap.add_argument("--refresh", action="store_true",
                    help="忽略缓存重新抓取(消耗API配额, 慎用)")
    args = ap.parse_args(argv)
    _resolve_sp_src(args.sp_src)
    asset_path = Path(args.out)

    asset = load_asset(asset_path)
    if not asset["regions"] and not args.from_sp:
        print("名录资产缺失或损坏: 请加 --from-sp 从 SuperPicky 参考库生成，"
              "或恢复 assets/data/sp_regions.json")
        return 2
    labels = json.loads(LABELS.read_text(encoding="utf-8"))
    selectable = load_selectable_ids()

    rate_limited = False
    if args.fetch or args.refresh:
        key = load_api_key()
        if not key:
            print("未找到 eBird API Key: 设环境变量 EBIRD_API_KEY, "
                  f"或把 token 放入 {TOKEN_FILE}")
            return 2
        (CACHE_DIR / "spplist").mkdir(parents=True, exist_ok=True)

        def tax_fetcher(url):
            return fetch_json(url)   # 分类表是公开接口, 请求不带Key

        def fetcher(url, _key=key):
            return fetch_json(url, key=_key)

        ensure_taxonomy(CACHE_DIR, tax_fetcher, refresh=args.refresh)
        # 待抓 = 资产 regions 全部键 ∪ 接线目标的 eBird 码
        targets = {ALIAS.get(i, i) for i in selectable
                   if i not in asset["id_map"]}
        todo = fetch_order(set(asset["regions"].keys()) | targets)
        try:
            rate_limited, _skipped = fetch_splists(
                CACHE_DIR, todo, fetcher, refresh=args.refresh)
        except ApiForbidden:
            print("Key 无效或未授权")
            return 2

    deps = load_build_deps()
    if deps is None:
        return 2
    sp_lists = sp_redo_lists() if args.from_sp else None

    out, info = build_offline(asset, labels, deps, sp_lists=sp_lists,
                              selectable_ids=selectable)
    assert_guards(asset["regions"], out["regions"], info["eb"],
                  info["leak"], info["cached"])
    assert_wiring(asset["id_map"], out["id_map"], info["wired_ids"],
                  selectable, asset["regions"], out["regions"],
                  info["wired_targets"])
    assert_keys_kept(asset["regions"], out["regions"],
                     set(info["wired_targets"]))

    if args.check:
        same = out == asset
        print("内存构建与磁盘资产一致" if same else "内存构建与磁盘资产不一致!")
        return 0 if same else 1

    if out == asset:
        print("与现有资产一致, 无变化, 不写文件")
    else:
        atomic_write_text(asset_path, format_asset(out))
        print("saved:", asset_path, asset_path.stat().st_size, "bytes")
    report = make_report(out, asset, labels, info, load_cn_names())
    print(report)
    atomic_write_text(REPORT_FILE, report + "\n")
    print("报告:", REPORT_FILE)
    return 3 if rate_limited else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, sqlite3.Error) as e:
        print(f"错误: {e}")
        sys.exit(1)
