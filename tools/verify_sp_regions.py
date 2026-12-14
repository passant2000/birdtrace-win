# -*- coding: utf-8 -*-
"""sp_regions 名录资产与导出脚本验证: 资产结构/码合法有序/id_map一致/
真实数据锚点(新增保留+归错删除+规模)/全地区不变量(EB⊆列表,无应删残留)/
离线构建幂等/导出脚本纯函数单测(五级映射/两种清单形态/kins三来源/
构建增删/豁免/G3G4守卫/新格式确定性/限流与中断流/原子写重试/Key不外泄/
资产缺失保护)。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_sp_regions.py
      [--sp-src <SuperPicky参考库目录>](也可用环境变量 SP_SRC)
纯标准库: 不联网、不用Qt、不改任何真实文件; 临时数据只放
data/_export_test/(跑完整目录删除); data/_ebird_cache 缺失时依赖检查
会走兜底逻辑, 本脚本只用假数据单测, 不触发联网。
--sp-src / SP_SRC 都未提供时: 依赖 SuperPicky 参考库的 [5]/[6f] 打印
[SKIP] 行并跳过, 其余部分照常, 末行 ALL PASS 并注明跳过数。
"""
from __future__ import annotations

import argparse
import http.client
import io
import json
import os
import shutil
import sys
import time
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
sys.path.insert(0, str(PROJ / "tools"))

import export_sp_regions as ex

TEST = PROJ / "data/_export_test"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def w_json(path: Path, obj):
    """往临时目录写假数据文件(绝不碰真实资产/真实缓存)。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def part1_asset_structure():
    print("\n[1] 资产结构: 顶层键/id_map条数/抽查映射")
    data = json.loads(
        (PROJ / "assets/data/sp_regions.json").read_text(encoding="utf-8"))
    check(set(data) == {"regions", "id_map"},
          f"顶层键恰为 regions+id_map ({sorted(data)})")
    check(len(data["id_map"]) == 503,
          f"id_map 503 条 (336原有+167接线) ({len(data['id_map'])})")
    check(len(data["regions"]) == 498,
          f"regions 498 个键 (343原有+155接线新键) ({len(data['regions'])})")
    regs_all = json.loads(
        (PROJ / "assets/data/regions.json").read_text(encoding="utf-8"))["regions"]
    sel = {r["id"] for r in regs_all
           if r.get("isSelectable") and r.get("id") != "GLOBAL"}
    check(set(data["id_map"]) == sel,
          f"id_map 键集合 == 可选地区集合 ({len(sel)})")
    for k, v in (("CN-SH", "CN-31"), ("CN-BJ", "CN-11"), ("CN", "CN"),
                 ("US", "US"), ("AU", "AU")):
        check(data["id_map"].get(k) == v, f"id_map {k} -> {v}")
    return data


def part2_codes_valid(data, label_codes):
    print("\n[2] 列表码全部在labels里; 每个列表有序且无重复")
    bad_code: list[str] = []
    bad_order: list[str] = []
    for r, lst in data["regions"].items():
        for c in lst:
            if c not in label_codes:
                bad_code.append(f"{r}:{c}")
        if lst != sorted(lst) or len(lst) != len(set(lst)):
            bad_order.append(r)
    check(not bad_code, f"码全部是labels物种码 (坏例{len(bad_code)}: "
                        f"{bad_code[:3]})")
    check(not bad_order, f"全部已排序且无重复 (坏例{bad_order[:5]})")


def part3_id_map(data):
    print("\n[3] id_map 的每个值都是 regions 的键")
    miss = sorted(set(data["id_map"].values()) - set(data["regions"]))
    check(not miss, f"id_map值全部有名录 (缺失{len(miss)}: {miss[:5]})")


def part4_anchors(data):
    print("\n[4] 真实数据锚点: 保留项/归错删除项/规模")
    regs = data["regions"]
    ok = [c for c in ("casgul4", "norgos1", "eurnut4", "strher1", "comhom2",
                      "refblu2", "sibpip1") if c in regs.get("CN-11", [])]
    check(len(ok) == 7, f"北京CN-11保留 casgul4/norgos1/eurnut4/strher1/"
                        f"comhom2/refblu2/sibpip1 (缺{[c for c in ('casgul4', 'norgos1', 'eurnut4', 'strher1', 'comhom2', 'refblu2', 'sibpip1') if c not in ok]})")
    check("casgul4" in regs.get("CN-31", []) and "casgul4" in regs.get("CN", []),
          "casgul4 在 CN-31 与 CN")
    check("whcfor1" in regs.get("CN-33", []),
          "whcfor1 在 CN-33 (白冠燕尾经拆分回溯保留)")
    check("houswi1" in regs.get("CN-31", []),
          "houswi1 在 CN-31 (小白腰雨燕经合并跟随保留)")
    check("vivnil2" in regs.get("CN-51", []), "vivnil2 在 CN-51")
    check("eurjay1" in regs.get("CN-65", []), "eurjay1 在 CN-65")
    check("eurnut3" in regs.get("CN-23", []) and "eurnut3" in regs.get("CN-63", []),
          "eurnut3 在 CN-23 与 CN-63 (豁免保留)")
    check("veggul1" in regs.get("CN-62", []),
          "veggul1 在 CN-62 (整码豁免保留)")
    cn31 = regs.get("CN-31", [])
    check("whimbr5" in cn31 and len(cn31) >= 535,
          f"whimbr5 在 CN-31 且 len(CN-31)>=535 (实际{len(cn31)})")
    check("amepip" not in regs.get("CN", []) and
          "amepip" not in regs.get("CN-11", []),
          "amepip(美洲黄腹鹨) 已从 CN 与 CN-11 删除")
    cn15 = regs.get("CN-15", [])
    check(len(cn15) == 436, f"CN-15 == 436 (7地区补齐后按eBird规则处理, 实际{len(cn15)})")
    cn15_ok = [c for c in ("casgul4", "blephe1", "sibpip1", "norgos1",
                           "comhom2", "tstlar1", "eurnut3") if c not in cn15]
    check(not cn15_ok, f"CN-15 保留 casgul4/blephe1/sibpip1/norgos1/"
                       f"comhom2/tstlar1/eurnut3 (缺{cn15_ok})")
    cn15_gone = [c for c in ("amepip", "strher2") if c in cn15]
    check(not cn15_gone, f"CN-15 删除 amepip/strher2 (残留{cn15_gone})")
    gone11 = [c for c in ("strher2", "eurnut3", "himblu1", "comhom1", "eurgol")
              if c in regs.get("CN-11", [])]
    check(not gone11, f"strher2/eurnut3/himblu1/comhom1/eurgol 已从 CN-11 删除"
                      f" (残留{gone11})")
    check("vivnil3" not in regs.get("CN-51", []),
          "vivnil3(台湾棕腹蓝仙鹟) 已从 CN-51 删除")
    check("crbwoo6" not in regs.get("CN-53", []),
          "crbwoo6(红枕啄木鸟) 已从 CN-53 删除")
    check(len(regs.get("CN-11", [])) == 533, f"CN-11 == 533 (实际{len(regs.get('CN-11', []))})")
    check(len(regs.get("CN-31", [])) == 551, f"CN-31 == 551 (实际{len(regs.get('CN-31', []))})")
    check(len(regs.get("CN", [])) == 1430, f"CN == 1430 (实际{len(regs.get('CN', []))})")


def part5_build_and_invariants():
    print("\n[5] 离线构建幂等 + [4b] 全地区不变量(EB⊆列表/无应删残留)")
    asset = ex.load_asset(ex.ASSET)
    labels = json.loads(ex.LABELS.read_text(encoding="utf-8"))
    deps = ex.load_build_deps()
    check(deps is not None, "构建三依赖齐备(分类表缓存/IOC参考库/SP对照表)")
    if deps is None:
        return
    out, info = ex.build_offline(asset, labels, deps)
    check(out == asset, "构建结果与磁盘资产完全一致(幂等)")
    check(len(info["eb"]) == len(info["cached"]) == 498,
          f"全部地区都有缓存并按eBird规则处理 == 498 ({len(info['cached'])})")
    pairs = ex.exempt_pair_set()
    bad_eb = []
    bad_leak = []
    for r, eb in info["eb"].items():
        lst = set(asset["regions"][r])
        if not eb <= lst:
            bad_eb.append(r)
        residue = info["leak"].get(r, set()) & lst
        if residue:
            bad_leak.append(f"{r}:{sorted(residue)[:2]}")
    check(not bad_eb, f"[4b] 每个有缓存地区 EB(r) ⊆ 名录 (坏例{bad_eb[:3]})")
    check(not bad_leak,
          "[4b] 无「应判归错」条目残留(豁免表已排除) "
          f"(坏例{bad_leak[:3]})")
    unc = [r for r in asset["regions"] if r not in info["cached"]]
    check(not unc and set(asset["regions"]) == set(info["cached"]),
          f"343个地区键全部有缓存, 无「原样不动」地区 (缺缓存: {unc[:7]})")


def part5b_wiring():
    print("\n[5b] 接线: SpRegionFilter.tiers 全可选≥1层且首层非空 + 接线锚点")
    from app.ai.sp_engine import SpRegionFilter
    regs_all = json.loads(
        (PROJ / "assets/data/regions.json").read_text(encoding="utf-8"))["regions"]
    sel = sorted(r["id"] for r in regs_all
                 if r.get("isSelectable") and r.get("id") != "GLOBAL")
    f = SpRegionFilter(PROJ / "assets/data/sp_regions.json")
    check(set(f.id_map) == set(sel),
          f"id_map 键集合 == 可选地区集合 ({len(sel)})")
    bad = []
    for i in sel:
        tiers = f.tiers(i)
        if not tiers or not tiers[0]:
            bad.append(i)
    check(not bad, f"每个可选拍摄地区 tiers≥1层且首层非空 (坏例{bad[:5]})")
    check(f.id_map.get("CN-NM") == "CN-15", "接线 CN-NM→CN-15")
    t15 = f.tiers("CN-NM")
    check(len(t15) == 2 and len(t15[0]) == 436 and len(t15[1]) == 1430,
          f"CN-NM tiers = [CN-15:436, CN:1430] (实际{[len(x) for x in t15]})")
    for a, b in (("CN-HK", "HK"), ("CN-MO", "MO"), ("CN-TW", "TW"),
                 ("US-PR", "PR"), ("AX", "FI")):
        check(f.id_map.get(a) == b, f"接线 {a}→{b}")
    tjp = f.tiers("JP-01")
    check(len(tjp) == 2 and bool(tjp[0]),
          f"JP-01 tiers 两层且第一层非空 ({[len(x) for x in tjp]})")


def part6a_to_our_label():
    print("\n[6a] 五级映射: ①码直中 ②学名 ③英文名 ④拆分回溯(学名/英文名) ⑤不映射")
    labels = [
        {"code": "aaa1", "sci": "Alpha alpha", "en": "Alpha_Bird"},
        {"code": "new1", "sci": "Beta beta", "en": "Beta_Bird"},
        {"code": "enb1", "sci": "Delta delta", "en": "Gamma Bird"},
        {"code": "par1", "sci": "Genus parent", "en": "Parent Bird"},
        {"code": "par1b", "sci": "Genus parent", "en": "Parent Bird Two"},
    ]
    lidx = ex.load_label_index(labels)
    tax = [
        {"speciesCode": "old1", "category": "species",
         "sciName": "Beta beta", "comName": "Whatever"},
        {"speciesCode": "old2", "category": "species",
         "sciName": "Nothing nothing", "comName": "Gamma Bird"},
        {"speciesCode": "old3", "category": "species",
         "sciName": "Genus sub", "comName": "Sub Bird"},
        {"speciesCode": "old4", "category": "species",
         "sciName": "Genus other", "comName": "Other Bird"},
    ]
    tax_idx = ex.build_taxonomy_index(tax)
    # ④: (genus, sub) 曾是 Genus parent 的亚种; par1b 与 par1 学名同组(非唯一)
    split = {("genus", "sub"): ("genusparent", "parentbird"),
             ("genus", "other"): ("genusparent", "parentbird")}
    check(ex.to_our_label("aaa1", tax_idx, lidx, split) == "aaa1", "①码直中")
    check(ex.to_our_label("old1", tax_idx, lidx, split) == "new1", "②学名归一")
    check(ex.to_our_label("old2", tax_idx, lidx, split) == "enb1", "③英文名归一")
    check(ex.to_our_label("old3", tax_idx, lidx, split) == "par1",
          "④拆分回溯: 亚种加词对上IOC旧种, 学名唯一→旧种标签")
    check(ex.to_our_label("old4", tax_idx, lidx, split) == "par1",
          "④拆分回溯: 学名组不唯一时退英文名唯一")
    check(ex.to_our_label("zzz9", tax_idx, lidx,
                          {("genus", "zz"): ("genusnone", "none")}) is None,
          "⑤全不中返回None")


def part6b_entries():
    print("\n[6b] 清单条目: 杂交码直取/form-issf按reportAs归并/无reportAs丢弃")
    labels = [{"code": c, "sci": c, "en": c} for c in ("sp1", "x00123")]
    lidx = ex.load_label_index(labels)
    tax = ex.build_taxonomy_index([
        {"speciesCode": "sp1", "category": "species",
         "sciName": "S s", "comName": "S"},
        {"speciesCode": "issf1", "category": "issf",
         "sciName": "S s", "comName": "S", "reportAs": "sp1"},
        {"speciesCode": "frm1", "category": "form",
         "sciName": "F f", "comName": "F"},
    ])
    got = ex.spplist_to_labels(
        ["sp1", "x00123", "issf1", "frm1", "foreign1", ""],
        tax, lidx, {}, {}, {}, {"直接": 0, "改名": 0, "拆分回溯": 0,
                                "模型不认识": 0, "合并跟随": 0,
                                "merge_seen": set()})
    check(got == {"sp1", "x00123"},
          f"杂交码(模型标签)直取, issf归并到reportAs, 无reportAs的form与"
          f"非模型码丢弃 ({sorted(got)})")


def part6c_kins():
    print("\n[6c] kins 三来源: (i)IOC三名 (ii)SP人工对照 (iii)同学名分组")
    labels = [
        {"code": "k1", "sci": "G sp", "en": "One"},
        {"code": "k2", "sci": "G sub", "en": "Two"},
        {"code": "k3", "sci": "G old", "en": "Three"},
        {"code": "k4", "sci": "G parent", "en": "Four"},
        {"code": "k5", "sci": "Same same", "en": "Five"},
        {"code": "k6", "sci": "Same same", "en": "Six"},
    ]
    lidx = ex.load_label_index(labels)
    tax_idx = ex.build_taxonomy_index([
        {"speciesCode": "ovc", "category": "species",
         "sciName": "G parent", "comName": "Ov"}])
    # IOC 元组与真实 load_ioc 一致, 用纯字母名(归一化会剥掉数字等非字母)
    ioc = [("g", "sp", "one", ["sub"])]
    kins = ex.build_kins(ioc, lidx, tax_idx, {"ovc": [7]}, {"7": "k3"})
    check("k2" in kins.get("k1", set()) and "k1" in kins.get("k2", set()),
          "(i) IOC: 物种双名与亚种双名对应的标签互为同源 (k1<->k2)")
    check("k4" in kins.get("k3", set()) and "k3" in kins.get("k4", set()),
          "(ii) SP对照: 旧类三级回退标签 与 指向它的eBird码标签 互为同源 "
          "(k3<->k4)")
    check("k6" in kins.get("k5", set()), "(iii) 学名归一相同的标签互为同源 "
                                         "(k5<->k6)")
    check("k1" not in kins.get("k1", set()), "同源不含自身")


def part6d_build():
    print("\n[6d] 构建: 新增/归错删除/豁免生效/无缓存不动/输出格式确定性")
    labels = [
        {"code": "k1", "sci": "K one", "en": "K One"},
        {"code": "new1", "sci": "N new", "en": "N New"},
        {"code": "gone", "sci": "Same same", "en": "Gone"},
        {"code": "kinof", "sci": "Same same", "en": "Kinof"},
        {"code": "gone2", "sci": "Exempt x", "en": "Gone Two"},
        {"code": "kinof2", "sci": "Exempt x", "en": "Kinof Two"},
    ]
    tax_raw = [
        {"speciesCode": "new1", "category": "species",
         "sciName": "N new", "comName": "N New"}]
    fake_deps = {"tax": tax_raw, "ioc": [], "overrides": {},
                 "ioc_db": None, "old_labels": {}}
    asset = {"regions": {"AA": ["k1", "gone"], "BB": ["k1", "gone2"],
                         "CC": ["keep"]},
             "id_map": {"X": "AA"}}
    cache = TEST / "cache_build"
    w_json(cache / "spplist" / "AA.json", ["new1", "kinof"])
    w_json(cache / "spplist" / "BB.json", ["kinof2"])
    # CC 故意不写缓存: G1 无缓存地区原样不动
    # 假数据单测: 临时替换模块级 CACHE_DIR 与整码豁免表, 测完还原;
    # selectable_ids 注入假的可选拍摄地区集合(接线: JP-01 是新键)
    w_json(cache / "spplist" / "JP-01.json", ["new1"])
    real_cd = ex.CACHE_DIR
    real_always = ex.LEAK_EXEMPT_ALWAYS
    ex.CACHE_DIR = cache
    ex.LEAK_EXEMPT_ALWAYS = {"gone2"}
    try:
        out, info = ex.build_offline(asset, labels, fake_deps,
                                     selectable_ids=["X", "JP-01"])
        check(out["id_map"].get("JP-01") == "JP-01",
              "接线: 可选地区JP-01不在id_map → id_map[JP-01]=JP-01")
        check(out["regions"]["JP-01"] == ["new1"],
              f"接线新键 JP-01 名单 = EB ({out['regions']['JP-01']})")
        ex.assert_wiring({"X": "AA"}, out["id_map"], ["JP-01"],
                         ["X", "JP-01"], asset["regions"], out["regions"],
                         ["JP-01"])
        check(True, "G6/G7: 接线守卫通过(现条目不动/新键=接线目标/可选全覆盖)")
    finally:
        ex.CACHE_DIR = real_cd
        ex.LEAK_EXEMPT_ALWAYS = real_always
    check(out["regions"]["AA"] == ["k1", "kinof", "new1"],
          f"AA = 原有 ∪ eBird新增 − 归错删除 ({out['regions']['AA']})")
    check("gone" not in out["regions"]["AA"],
          "gone 不在EB但有同源近缘kinof∈EB → 判归错删除")
    check(out["regions"]["BB"] == ["gone2", "k1", "kinof2"],
          f"BB 同源但 gone2 命中整码豁免 → 保留 ({out['regions']['BB']})")
    check(out["regions"]["CC"] == ["keep"],
          f"G1: 无缓存地区CC原样不动 ({out['regions']['CC']})")
    check((info["leak"]["AA"] == {"gone"} and info["leak"]["BB"] == set()),
          "LEAK 记录正确且豁免不进 LEAK")
    # 地区键集合不变 + 无缓存不动
    ex.assert_keys_kept(asset["regions"], out["regions"],
                        set(info["wired_targets"]))
    check(True, "地区键集合不变(自检不抛)")
    # 守卫: G3 归错删除总数超限
    old_r = {"A": [f"c{i}" for i in range(2001)]}
    new_r = {"A": []}
    lk = {"A": set(old_r["A"])}
    try:
        ex.assert_guards(old_r, new_r, {"A": set()}, lk, {"A"})
        check(False, "G3 删除总数>2000 → 抛ValueError")
    except ValueError:
        check(True, "G3 删除总数>2000 → 抛ValueError")
    # 守卫: G4 规模跌破0.9
    old_r = {"A": [f"c{i}" for i in range(100)]}
    new_r = {"A": [f"c{i}" for i in range(80)]}
    lk = {"A": set(old_r["A"]) - set(new_r["A"])}
    try:
        ex.assert_guards(old_r, new_r, {"A": set(new_r["A"])}, lk, {"A"})
        check(False, "G4 规模<0.9倍 → 抛ValueError")
    except ValueError:
        check(True, "G4 规模<0.9倍 → 抛ValueError")
    # 接线目标没有缓存 → 构建报错(拒绝生成空名单)
    try:
        ex.build_offline({"regions": {"AA": ["k1"]}, "id_map": {}}, labels,
                         fake_deps, selectable_ids=["AA", "NOW1"])
        check(False, "接线目标无缓存 → 抛ValueError(拒绝空名单)")
    except ValueError:
        check(True, "接线目标无缓存 → 抛ValueError(拒绝空名单)")
    # 输出格式: 可被json.loads且重新序列化逐字节一致; LF; 末尾换行
    text = ex.format_asset(out)
    again = json.loads(text)
    check(ex.format_asset(again) == text, "新格式: json.loads后重新序列化逐字节一致")
    check(text.startswith('{\n"regions": {\n"AA": [')
          and text.endswith("}\n") and "\r" not in text,
          "新格式: 一个地区一行/地区码升序/LF/末尾一个换行")
    check(text.index('"AA"') < text.index('"BB"'), "地区码升序")


class _Resp:
    def __init__(self, payload: bytes):
        self._p = payload

    def read(self):
        return self._p

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _FakeOpener:
    def __init__(self, fn):
        self._fn = fn

    def open(self, req, timeout=None):
        return self._fn(req, timeout)


def part6e_net_io():
    print("\n[6e] 网络与IO层: 429/403/中断流/原子写重试/Key不外泄")
    url = "https://example.invalid/v2/product/spplist/XX"

    def op_429(req, timeout=None):
        raise urllib.error.HTTPError(url, 429, "Too Many Requests", None, None)

    def op_403(req, timeout=None):
        raise urllib.error.HTTPError(url, 403, "Forbidden", None, None)

    try:
        ex.fetch_json(url, key="k", opener=_FakeOpener(op_429))
        check(False, "HTTP 429 → RateLimited 异常")
    except ex.RateLimited:
        check(True, "HTTP 429 → RateLimited 异常")
    try:
        ex.fetch_json(url, key="k", opener=_FakeOpener(op_403))
        check(False, "HTTP 403 → ApiForbidden 异常")
    except ex.ApiForbidden:
        check(True, "HTTP 403 → ApiForbidden 异常")

    # os.replace 瞬时占用(winerror 5/32): 前两次失败第三次成功, 不残留 .tmp
    tgt = TEST / "atomic" / "out.json"
    tgt.parent.mkdir(parents=True, exist_ok=True)
    real_replace = os.replace
    calls = {"n": 0}
    sleeps: list[float] = []

    def flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] <= 2:
            e = PermissionError(13, "另一个进程正在使用该文件")
            e.winerror = 5   # 真实OS异常自带winerror, 合成异常需显式补
            raise e
        return real_replace(src, dst)

    real_sleep = time.sleep
    time.sleep = lambda s: sleeps.append(s)
    os.replace = flaky_replace
    try:
        ex.atomic_write_text(tgt, "hello")
        check(calls["n"] == 3 and tgt.read_text(encoding="utf-8") == "hello"
              and sleeps == [0.1, 0.3]
              and not tgt.with_name("out.json.tmp").exists(),
              f"replace前两次占用→第3次成功/间隔0.1与0.3/无.tmp残留 "
              f"(尝试{calls['n']}次, 间隔{sleeps})")
    finally:
        os.replace = real_replace
        time.sleep = real_sleep

    busy = {"n": 0}

    def always_busy(src, dst):
        busy["n"] += 1
        e = PermissionError(13, "共享冲突")
        e.winerror = 32
        raise e

    os.replace = always_busy
    try:
        try:
            ex.atomic_write_text(tgt, "x")
            check(False, "占用重试耗尽→抛最后一次PermissionError")
        except PermissionError:
            check(busy["n"] == 3 and not tgt.with_name("out.json.tmp").exists(),
                  f"占用重试耗尽→抛最后一次PermissionError且不残留.tmp "
                  f"(尝试{busy['n']}次)")
        busy13 = {"n": 0}

        def other_busy(src, dst):
            busy13["n"] += 1
            e = PermissionError(13, "拒绝访问")
            e.winerror = 13   # 不在(5,32): 不重试, 原样抛
            raise e

        os.replace = other_busy
        try:
            ex.atomic_write_text(tgt, "x")
            check(False, "winerror不在(5,32)→不重试原样抛")
        except PermissionError:
            check(busy13["n"] == 1, "winerror不在(5,32)→不重试原样抛")
    finally:
        os.replace = real_replace

    # 响应中断(IncompleteRead, 属HTTPException): fetch_json重试后原样抛;
    # fetch_splists接住记跳过; ensure_taxonomy软失败——都不崩溃
    def op_trunc(req, timeout=None):
        raise http.client.IncompleteRead(b"")

    sleeps2: list[float] = []
    time.sleep = lambda s: sleeps2.append(s)
    try:
        try:
            ex.fetch_json(url, opener=_FakeOpener(op_trunc))
            check(False, "IncompleteRead→重试耗尽原样抛出")
        except http.client.IncompleteRead:
            check(True, f"IncompleteRead→重试耗尽原样抛出 (重试间隔{sleeps2})")
        cache = TEST / "cache_net"
        buf3 = io.StringIO()
        with redirect_stdout(buf3):
            limited, skipped = ex.fetch_splists(
                cache, ["CN-77"],
                lambda u: ex.fetch_json(u, opener=_FakeOpener(op_trunc)))
        check(not limited and skipped == [("CN-77", "IncompleteRead")],
              f"中断流→fetch_splists跳过记录而不崩溃 (skipped={skipped})")
        cache_tax = TEST / "cache_tax"
        buf4 = io.StringIO()
        with redirect_stdout(buf4):
            got = ex.ensure_taxonomy(
                cache_tax,
                lambda u: ex.fetch_json(u, opener=_FakeOpener(op_trunc)))
        check(got is None and "IncompleteRead" in buf4.getvalue()
              and not (cache_tax / "taxonomy.json").exists(),
              "分类表中断→软失败打印异常类型名返回None不落盘")
    finally:
        time.sleep = real_sleep

    # 成功路径: 假opener回JSON list → 原子落盘; Key只进请求头不进URL/输出
    seen: dict = {}

    def op_ok(req, timeout=None):
        seen["url"] = req.full_url
        seen["key"] = "SECRET_KEY_XYZ" in (req.headers or {}).values()
        return _Resp(b'[{"speciesCode": "ok1", "category": "species"}]')

    data = ex.fetch_json(url, key="SECRET_KEY_XYZ", opener=_FakeOpener(op_ok))
    check(data == [{"speciesCode": "ok1", "category": "species"}],
          "假opener成功取回并解析JSON")
    check(seen["key"] and "SECRET_KEY_XYZ" not in seen["url"],
          "Key只进请求头, 不进URL")

    def fetcher_ok(u):
        return ex.fetch_json(u, key="SECRET_KEY_XYZ", opener=_FakeOpener(op_ok))

    (TEST / "cache_net" / "spplist").mkdir(parents=True, exist_ok=True)
    buf2 = io.StringIO()
    with redirect_stdout(buf2):
        limited, skipped = ex.fetch_splists(TEST / "cache_net", ["CN-13"],
                                            fetcher_ok)
    check(not limited and not skipped
          and (TEST / "cache_net" / "spplist" / "CN-13.json").exists()
          and "SECRET_KEY_XYZ" not in buf2.getvalue(),
          "成功抓取落盘且全部打印输出里无Key")

    # Key 读取优先级: 环境变量 > 文件; 都没有→None
    tf = TEST / "token_file"
    tf.write_text("  file_key \n", encoding="utf-8")
    check(ex.load_api_key(env={"EBIRD_API_KEY": " env_key "},
                          token_file=tf) == "env_key",
          "环境变量优先于文件, 且都去首尾空白")
    check(ex.load_api_key(env={}, token_file=tf) == "file_key",
          "无环境变量时读token文件")
    check(ex.load_api_key(env={}, token_file=TEST / "no_such") is None,
          "两者皆无→None(不报错)")


def part6f_wiring():
    print("\n[6f] main装配: 分类表请求不带Key / 资产缺失保护")
    hdr: dict = {}

    def op_hdr(req, timeout=None):
        hdr[len(hdr)] = dict(req.headers)
        return _Resp(b'[{"speciesCode": "t1", "category": "species"}]')

    ex.fetch_json(ex.EBIRD_TAX_URL, opener=_FakeOpener(op_hdr))
    check(not any("ebirdapitoken" in k.lower() for k in hdr[0]),
          "分类表请求(不带Key调用)请求头无 X-eBirdApiToken")
    ex.fetch_json(ex.EBIRD_TAX_URL, key="SECRET_KEY_XYZ",
                  opener=_FakeOpener(op_hdr))
    check(any("ebirdapitoken" in k.lower() for k in hdr[1]),
          "对照: 带Key调用请求头含 X-eBirdApiToken")

    missing = TEST / "missing_asset" / "sp_regions.json"
    rc = ex.main(["--out", str(missing)])
    check(rc == 2 and not missing.exists(),
          f"资产缺失且无--from-sp→main返回2且不写文件 (rc={rc})")


def main(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(description="sp_regions 名录资产与导出脚本验证")
    ap.add_argument("--sp-src", default=None,
                    help="SuperPicky 参考库目录(也可用环境变量 SP_SRC); "
                         "未提供时跳过依赖参考库的 [5]/[6f]")
    args = ap.parse_args(argv)
    sp_src = args.sp_src or os.environ.get("SP_SRC")
    if sp_src:
        ex._resolve_sp_src(sp_src)   # 提供了才解析; 路径坏由 [5] 判 FAIL
    sp_ready = ex.SP is not None
    skipped: list[str] = []

    shutil.rmtree(TEST, ignore_errors=True)
    TEST.mkdir(parents=True, exist_ok=True)
    labels = json.loads(ex.LABELS.read_text(encoding="utf-8"))
    label_codes = {l["code"] for l in labels}
    asset = part1_asset_structure()
    part2_codes_valid(asset, label_codes)
    part3_id_map(asset)
    part4_anchors(asset)
    if sp_ready:
        part5_build_and_invariants()
    else:
        skipped.append("[5] 离线构建幂等+全地区不变量")
        print("\n[5] 离线构建幂等 + [4b] 全地区不变量(EB⊆列表/无应删残留)")
        print("  [SKIP] 未提供 --sp-src / SP_SRC(依赖 SuperPicky 参考库), 跳过本部分")
    part5b_wiring()
    part6a_to_our_label()
    part6b_entries()
    part6c_kins()
    part6d_build()   # 假deps单测, 不依赖参考库, 无 SP 时照常跑
    part6e_net_io()
    if sp_ready:
        part6f_wiring()
    else:
        skipped.append("[6f] main装配与资产缺失保护")
        print("\n[6f] main装配: 分类表请求不带Key / 资产缺失保护")
        print("  [SKIP] 未提供 --sp-src / SP_SRC(ex.main 需先解析参考库), 跳过本部分")

    # ---- 清理临时目录 ----
    shutil.rmtree(TEST, ignore_errors=True)

    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS" if not skipped else
          f"ALL PASS (跳过 {len(skipped)} 部分: {'; '.join(skipped)})")


if __name__ == "__main__":
    main()
