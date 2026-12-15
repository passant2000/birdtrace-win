# -*- coding: utf-8 -*-
"""tools/build_iucn_status.py 验证(合成数据单元测试 + 真实资产只读检查)。

合成部分(不联网, 不碰真实资产): 二名法规范化; red_list_version 兼容
字符串与 API 原始对象; 引用串; 别名(应用/过期跳过/目标缺失报错/两种同映
一个分类元报错); AviList 对应表(精确一致不改结果/仅 AviList 新增匹配/
连不到官方行回落别名/别名让位); --input 证据核算(篡改 count / 缺证据 →
退出码 2 且不写文件); 科名例外表; --no-aliases/--no-crosswalk 复原;
AviList 与精确匹配冲突 → 退出码 1。
真实部分(只读): 对应表条数与 sha256; iucn_meta 计数(exact/avilist/
alias/unmatched); iucn_status 键数与抽查等级; meta.crosswalk 镜像;
真实构建两遍输出字节一致。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_iucn_status.py
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

from tools import build_iucn_status as bis

OK = {"n": 0}
FAILED = {"v": False}


def check(cond: bool, msg: str) -> None:
    print(f"[{'PASS' if cond else 'FAIL'}] {msg}", flush=True)
    OK["n"] += bool(cond)
    FAILED["v"] |= not cond


CATALOG = [
    {"code": "ztree1", "sci": "Passer montanus", "order": ["Passeriformes", ""],
     "family": ["Passeridae", ""]},
    {"code": "acran1", "sci": "  Grus   japonensis ", "order": ["Gruiformes", ""],
     "family": ["Gruidae", ""]},
    {"code": "bdupl1", "sci": "Anas platyrhynchos", "order": ["Anseriformes", ""],
     "family": ["Anatidae", ""]},
    {"code": "cinvl1", "sci": "Falco peregrinus", "order": ["Falconiformes", ""],
     "family": ["Falconidae", ""]},
    # 目录里叫 Corvus nonexistentus, 官方数据里没有 → 靠别名对到 Corvus nonexistus
    {"code": "dunmt1", "sci": "Corvus nonexistentus",
     "order": ["Passeriformes", ""], "family": ["Corvidae", ""]},
]

# 4 个 distinct sis id; 每行 latest=True/等级合法(--input 核算通过的样本)。
# 同名两条 latest=True (NT 2020 / LC 2025) → 取 year_published 更新的 LC。
ASSESSMENTS = [
    {"taxon_scientific_name": "Passer montanus", "red_list_category_code": "LC",
     "sis_taxon_id": 1, "year_published": "2024", "latest": True,
     "family_name": "Passeridae"},
    {"taxon_scientific_name": "GRUS   JAPONENSIS (Statius Müller, 1776)",
     "red_list_category_code": "VU", "sis_taxon_id": 2,
     "year_published": "2025", "latest": True, "family_name": "Gruidae"},
    {"taxon_scientific_name": "Anas platyrhynchos", "red_list_category_code": "NT",
     "sis_taxon_id": 3, "year_published": "2020", "latest": True,
     "family_name": "Anatidae"},
    {"taxon_scientific_name": "Anas platyrhynchos", "red_list_category_code": "LC",
     "sis_taxon_id": 3, "year_published": "2025", "latest": True,
     "family_name": "Anatidae"},
    {"taxon_scientific_name": "Corvus nonexistus", "red_list_category_code": "LC",
     "sis_taxon_id": 6, "year_published": "2024", "latest": True,
     "family_name": "Corvidae"},
]
PER_YEAR = {"2024": 2, "2025": 2}
# latest=False 的行只该出现在「核算不通过」的样本里
NOT_LATEST_ROW = {
    "taxon_scientific_name": "Anas platyrhynchos",
    "red_list_category_code": "CR", "sis_taxon_id": 3,
    "year_published": "2026", "latest": False, "family_name": "Anatidae",
}

ALIASES = {
    # 与真实 tools/iucn_name_aliases.json 同构: 条目带 evidence 扩展键,
    # 文件级带 _source 块 —— 生成器必须原样忽略这些字段
    "_source": {
        "iucn": "IUCN Red List API v4, Version 2026-2, fetched 2026-12-14",
        "verification": "GBIF Backbone Taxonomy (CC BY 4.0 reference only)",
    },
    "aliases": {
        "dunmt1": {"iucn": "Corvus nonexistus", "rule": "C",
                   "evidence": "gbif-same-taxon"},
        "ztree1": {"iucn": "Passer montanus", "rule": "H",       # 已精确匹配 → stale
                   "evidence": "gbif-same-english-name"},
        "nosuch9": {"iucn": "Passer montanus", "rule": "H",      # 不在目录 → stale
                    "evidence": "earlier eBird English name"},
    }
}

# AviList 对应表 _source(合成); species 默认只放「与精确匹配同行」的条目,
# 用来验证一致性守护不误报且不改变任何结果
CROSSWALK_SRC = {
    "name": "AviList: The Global Avian Checklist",
    "version": "v2026-test",
    "url": "https://example.org/avilist",
    "file": "AviList-test.xlsx",
    "sha256": "0" * 64,
    "license": "CC BY 4.0",
    "citation": "AviList Core Team. 2026. AviList (test fixture)",
    "derived": "test subset",
}
CROSSWALK_AGREE = {"ztree1": 1, "acran1": 2, "bdupl1": 3}


def crosswalk_text(species: dict) -> str:
    return json.dumps({"_about": {"zh": "测试对应表", "en": "test crosswalk"},
                       "_source": CROSSWALK_SRC,
                       "species": species}, ensure_ascii=False)


def payload(version="2026-2", count=4):
    # assessments 深拷贝: 调用方(如 9b)对列表的改动不得污染后续用例
    return {
        "red_list_version": version,
        "fetched_at": "2026-12-14T00:00:00Z",
        "count": count,
        "class_total_count": count,
        "per_year": dict(PER_YEAR),
        "assessments": [dict(r) for r in ASSESSMENTS],
    }


def run_build(tmp: Path, *, ver="2026-2", aliases=True, tamper=None,
              dry=False, crosswalk=None):
    """在临时子目录里跑一次 CLI; 返回 (rc, status文本或None, meta或None)。

    crosswalk: None=写默认「与精确匹配一致」的合成对应表并启用;
    False=--no-crosswalk; dict=自定义 species 映射。
    """
    tmp.mkdir(parents=True, exist_ok=True)
    cat_p = tmp / "species_catalog.json"
    in_p = tmp / "iucn_raw.json"
    al_p = tmp / "alias_test.json"
    cx_p = tmp / "cx_test.json"
    out_s = tmp / "iucn_status.json"
    out_m = tmp / "iucn_meta.json"
    cat_p.write_text(json.dumps(CATALOG, ensure_ascii=False), encoding="utf-8")
    pl = payload(version=ver)
    if tamper:
        pl.update(tamper)
    in_p.write_text(json.dumps(pl, ensure_ascii=False), encoding="utf-8")
    al_p.write_text(json.dumps(ALIASES, ensure_ascii=False), encoding="utf-8")
    argv = ["--input", str(in_p), "--catalog", str(cat_p),
            "--out-status", str(out_s), "--out-meta", str(out_m)]
    if aliases:
        argv += ["--aliases", str(al_p)]
    else:
        argv += ["--no-aliases"]
    if crosswalk is False:
        argv += ["--no-crosswalk"]
    else:
        cx_p.write_text(
            crosswalk_text(CROSSWALK_AGREE if crosswalk is None
                           else crosswalk), encoding="utf-8")
        argv += ["--crosswalk", str(cx_p)]
    if dry:
        argv += ["--dry-run"]
    rc = bis.main(argv)
    status_txt = out_s.read_text(encoding="utf-8") if out_s.exists() else None
    meta = (json.loads(out_m.read_text(encoding="utf-8"))
            if out_m.exists() else None)
    return rc, status_txt, meta


XLSX_SHA256 = "df031d392b766673ce8a9eb37b8e57a91baabf9576b6b2bcfd6cf9aa4902797d"
SPOTS = (("blelor1", "NT"), ("comwea1", "LC"), ("plhfin1", "LC"),
         ("strxen1", "LC"), ("vinlor1", "LC"), ("redlor1", "LC"),
         ("swagoo1", "EN"), ("chiswa1", "LC"), ("magrif3", "LC"),
         ("creibi1", "EN"))


def check_real_assets() -> None:
    """只读检查真实对应表与构建产物(存在才查; 都在开发机/发布构建机上)。"""
    print("[real] tools/avilist_iucn_crosswalk.json + assets/data/iucn_*.json")
    xw_p = PROJ / "tools" / "avilist_iucn_crosswalk.json"
    if not xw_p.is_file():
        check(False, "tools/avilist_iucn_crosswalk.json exists")
        return
    xw = json.loads(xw_p.read_text(encoding="utf-8"))
    species = xw.get("species")
    src = xw.get("_source") or {}
    check(isinstance(species, dict) and len(species) == 10277,
          f"crosswalk has 10277 code->sis entries (got "
          f"{len(species) if isinstance(species, dict) else 'n/a'})")
    check(bool(species) and all(
        isinstance(k, str) and k and isinstance(v, int) and v > 0
        for k, v in species.items()),
        "crosswalk entries are nonempty code -> positive int")
    check(isinstance(xw.get("_about"), dict)
          and bool(src.get("name")) and bool(src.get("version"))
          and src.get("license") == "CC BY 4.0" and bool(src.get("citation")),
          "crosswalk _about/_source blocks present (license CC BY 4.0)")
    check(src.get("sha256") == XLSX_SHA256,
          "crosswalk _source.sha256 == AviList v2026 xlsx fingerprint")
    xlsx = PROJ / "data" / "avilist" / "AviList-v2026-extended-version.xlsx"
    if xlsx.is_file():
        h = hashlib.sha256()
        with xlsx.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        check(h.hexdigest() == XLSX_SHA256,
              "actual AviList xlsx on disk still hashes to the fingerprint")
    else:
        check(False, "AviList xlsx found under data/avilist for hashing")

    meta_p = PROJ / "assets" / "data" / "iucn_meta.json"
    status_p = PROJ / "assets" / "data" / "iucn_status.json"
    if not (meta_p.is_file() and status_p.is_file()):
        check(False, "assets/data/iucn_meta.json + iucn_status.json exist")
        return
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    status = json.loads(status_p.read_text(encoding="utf-8"))
    exact = meta.get("matched_exact")
    avi = meta.get("matched_avilist")
    alias = meta.get("matched_alias")
    un = meta.get("unmatched_catalog")
    check(exact == 10609, f"meta matched_exact == 10609 (got {exact})")
    check(avi == 311, f"meta matched_avilist == 311 (got {avi})")
    check(alias == 9, f"meta matched_alias == 9 GBIF-only (got {alias})")
    check(un == 242, f"meta unmatched_catalog == 242 (got {un})")
    check((exact or 0) + (avi or 0) + (alias or 0) + (un or 0)
          == meta.get("catalog_species") == 11171,
          "exact+avilist+alias+unmatched == catalog_species == 11171")
    check(len(status) == 10929, f"len(iucn_status) == 10929 (got {len(status)})")
    for code, cat in SPOTS:
        check(status.get(code) == cat,
              f"{code} == {cat} (via AviList crosswalk)")
    cx = meta.get("crosswalk") or {}
    check(cx.get("name") == src.get("name")
          and cx.get("version") == src.get("version")
          and cx.get("license") == src.get("license"),
          "meta.crosswalk mirrors the crosswalk _source (name/version/license)")
    check(cx.get("citation") == src.get("citation")
          and cx.get("sha256") == XLSX_SHA256,
          "meta.crosswalk mirrors citation + sha256")
    check(meta.get("red_list_version") == "2026-2"
          and meta.get("verified") is True
          and bool(meta.get("citation")),
          "real meta keeps red_list_version/citation/verified semantics")


def check_reproducible() -> None:
    """真实构建跑两遍, status 与 meta 输出字节一致。"""
    print("[repro] real build twice -> byte-identical outputs")
    src_json = PROJ / "data" / "iucn_official" / "aves_v4_complete.json"
    if not src_json.is_file():
        check(False, "data/iucn_official/aves_v4_complete.json exists")
        return
    with tempfile.TemporaryDirectory(prefix="bt_iucn_repro_") as td:
        outs = []
        for i in (1, 2):
            d = Path(td) / f"run{i}"
            d.mkdir()
            rc = bis.main(["--input", str(src_json),
                           "--out-status", str(d / "iucn_status.json"),
                           "--out-meta", str(d / "iucn_meta.json")])
            outs.append((rc,
                         (d / "iucn_status.json").read_bytes(),
                         (d / "iucn_meta.json").read_bytes()))
        check(outs[0][0] == 0 and outs[1][0] == 0, "both real builds exit 0")
        check(outs[0][1] == outs[1][1],
              "iucn_status.json byte-identical across two runs")
        check(outs[0][2] == outs[1][2],
              "iucn_meta.json byte-identical across two runs")


def main() -> int:
    # 1) normalize_binomial
    check(bis.normalize_binomial("Passer montanus") == "passer montanus",
          "exact binomial normalized")
    check(bis.normalize_binomial("  PASSER   montanus  (Linnaeus, 1758) ") == "passer montanus",
          "case/extra spaces/trailing authority normalized")
    check(bis.normalize_binomial("Passer montanus saturatus") is None,
          "trinomial rejected (exact binomial only)")

    # 2) red_list_version: 字符串与 API 原始对象两种形态
    check(bis._version_str("2026-2") == "2026-2", "version as plain string")
    check(bis._version_str({"red_list_version": "2026-2"}) == "2026-2",
          "version as raw API object (dict)")

    # 3) citation 串
    cit = ("IUCN 2026. IUCN Red List of Threatened Species. "
           "Version 2026-2. <www.iucnredlist.org>")
    check(bis.build_citation("2026-2", "2026-12-14T00:00:00Z") == cit,
          "citation exact (year from version)")
    check(bis.build_citation({"red_list_version": "2026-2"},
                             "2026-12-14T00:00:00Z") == cit,
          "citation exact (dict version)")
    check(bis.build_citation("", "2025-01-02") ==
          "IUCN 2025. IUCN Red List of Threatened Species. <www.iucnredlist.org>",
          "citation falls back to fetched_at year when version empty")

    # 4) 科名例外表
    check(bis.FAMILY_EXTRA.get("Cettiidae") == ["Scotocercidae"],
          "family exception: Cettiidae -> Scotocercidae")
    check(bis.FAMILY_EXTRA.get("Leiothrichidae") == ["Leiotrichidae"],
          "family exception: Leiothrichidae -> Leiotrichidae")
    check(bis.FAMILY_EXTRA.get("Phaenicophilidae") ==
          ["Spindalidae", "Nesospingidae"],
          "family exception: Phaenicophilidae -> Spindalidae+Nesospingidae")

    with tempfile.TemporaryDirectory(prefix="bt_iucn_build_") as td:
        tmp = Path(td)

        # 5) dry-run 不写文件
        rc_dry, s_dry, _m = run_build(tmp / "dry", aliases=True, dry=True)
        check(rc_dry == 0, "dry-run exits 0")
        check(s_dry is None, "dry-run writes no status file")

        # 6) 完整管线: 精确 + 别名 + stale; 键按目录顺序
        rc, status_txt, meta = run_build(tmp / "run", aliases=True)
        check(rc == 0, "CLI exits 0")
        status = json.loads(status_txt) if status_txt else None
        check(status == {"ztree1": "LC", "acran1": "VU", "bdupl1": "LC",
                         "dunmt1": "LC"},
              f"exact+alias categories correct: {status}")
        check(list(status.keys()) == ["ztree1", "acran1", "bdupl1", "dunmt1"],
              "output keys in CATALOG order")
        check(status_txt.startswith('{"ztree1": "LC", "acran1"'),
              "compact format with ', '/': ' separators")
        check(meta["matched_exact"] == 3 and meta["matched_alias"] == 1
              and meta["unmatched_catalog"] == 1,
              f"meta counts (exact=3, alias=1, unmatched=1)")
        check(meta["red_list_version"] == "2026-2"
              and meta["citation"] == cit
              and meta["fetch_method"] == "input"
              and meta["verified"] is True,
              "meta version/citation/fetch_method/verified correct")
        check(meta["aliases_file"] == "alias_test.json",
              f"meta aliases_file recorded: {meta['aliases_file']}")
        check(meta.get("matched_avilist") == 0,
              "AviList crosswalk agrees with exact matches -> no extra match")
        check(meta.get("crosswalk_file") == "cx_test.json"
              and meta.get("crosswalk", {}).get("version") == "v2026-test"
              and meta.get("crosswalk", {}).get("license") == "CC BY 4.0"
              and meta.get("crosswalk", {}).get("sha256") == "0" * 64
              and meta.get("crosswalk", {}).get("citation") == CROSSWALK_SRC["citation"]
              and meta.get("crosswalk", {}).get("name") == CROSSWALK_SRC["name"],
              "meta crosswalk_file + crosswalk block mirror the crosswalk _source")
        check("cinvl1" not in status, "unmatched species absent from status")

        # 6b) evidence 扩展键与文件级 _source 块被加载器忽略
        loaded = bis.load_aliases(tmp / "run" / "alias_test.json")
        check(set(loaded) == {"dunmt1", "ztree1", "nosuch9"}
              and all(set(v) == {"iucn", "rule"} for v in loaded.values()),
              "evidence key and _source block ignored by load_aliases")

        # 7) --no-aliases 复原纯精确匹配
        rc2, status_txt2, meta2 = run_build(tmp / "noalias", aliases=False)
        status2 = json.loads(status_txt2) if status_txt2 else None
        check(rc2 == 0 and status2 == {"ztree1": "LC", "acran1": "VU",
                                       "bdupl1": "LC"},
              f"--no-aliases reproduces exact-only map: {status2}")
        check(meta2["matched_alias"] == 0 and meta2["matched_exact"] == 3,
              "--no-aliases meta counts exact-only")

        # 8) 字典形态 version 全管线
        rc3, _s3, meta3 = run_build(tmp / "dictver",
                                    ver={"red_list_version": "2026-2"})
        meta3 = meta3 or {}
        check(rc3 == 0 and meta3.get("red_list_version") == "2026-2"
              and meta3.get("citation") == cit,
              "dict-form red_list_version handled end to end")

        # 9) 篡改 count → 退出码 2 且不写
        rc4, s4, m4 = run_build(tmp / "tamper", tamper={"count": 99})
        check(rc4 == 2 and s4 is None and m4 is None,
              "tampered count -> exit 2, no files written")

        # 9b) 混入 latest=False 行 → 退出码 2 (直接写样本, 不先跑成功路径)
        d9b = tmp / "notlatest"
        d9b.mkdir()
        (d9b / "species_catalog.json").write_text(
            json.dumps(CATALOG, ensure_ascii=False), encoding="utf-8")
        plb = payload()
        plb["assessments"].append(dict(NOT_LATEST_ROW))
        in_pb = d9b / "iucn_raw.json"
        in_pb.write_text(json.dumps(plb, ensure_ascii=False), encoding="utf-8")
        rc4b = bis.main(["--input", str(in_pb),
                         "--catalog", str(d9b / "species_catalog.json"),
                         "--out-status", str(d9b / "iucn_status.json"),
                         "--out-meta", str(d9b / "iucn_meta.json"),
                         "--no-aliases"])
        check(rc4b == 2 and not (d9b / "iucn_status.json").exists(),
              "row with latest=False -> exit 2, no files written")

        # 10) 缺证据字段(per_year/class_total_count) → 退出码 2
        d10 = tmp / "noevid"
        d10.mkdir()
        (d10 / "species_catalog.json").write_text(
            json.dumps(CATALOG, ensure_ascii=False), encoding="utf-8")
        pl2 = payload()
        pl2.pop("per_year", None)
        pl2.pop("class_total_count", None)
        in_p = d10 / "iucn_raw.json"
        in_p.write_text(json.dumps(pl2, ensure_ascii=False), encoding="utf-8")
        out_s5 = d10 / "iucn_status.json"
        rc5 = bis.main(["--input", str(in_p),
                        "--catalog", str(d10 / "species_catalog.json"),
                        "--out-status", str(out_s5),
                        "--out-meta", str(d10 / "iucn_meta.json"),
                        "--no-aliases"])
        check(rc5 == 2 and not out_s5.exists(),
              "missing evidence fields (per_year/class_total_count) -> exit 2")

        # 11) --allow-unverified 放行且 meta verified=false
        rc6, _s6, _m6 = run_build(tmp / "allow", tamper={"count": 99})
        rc6 = bis.main(["--input", str(tmp / "allow" / "iucn_raw.json"),
                        "--catalog",
                        str(tmp / "allow" / "species_catalog.json"),
                        "--out-status",
                        str(tmp / "allow" / "iucn_status.json"),
                        "--out-meta", str(tmp / "allow" / "iucn_meta.json"),
                        "--aliases", str(tmp / "allow" / "alias_test.json"),
                        "--allow-unverified"])
        m6 = json.loads((tmp / "allow" / "iucn_meta.json").read_text(
            encoding="utf-8"))
        check(rc6 == 0 and m6.get("verified") is False,
              "--allow-unverified writes with meta verified=false")

        # 12) 别名目标缺失 → 退出码 1, 不写文件
        d12 = tmp / "miss"
        d12.mkdir()
        (d12 / "alias_test.json").write_text(
            json.dumps({"aliases": {"dunmt1": {
                "iucn": "Strix nonexistentus", "rule": "C"}}}),
            encoding="utf-8")
        rc7 = bis.main(["--input", str(tmp / "run" / "iucn_raw.json"),
                        "--catalog", str(tmp / "run" / "species_catalog.json"),
                        "--out-status", str(d12 / "iucn_status.json"),
                        "--out-meta", str(d12 / "iucn_meta.json"),
                        "--aliases", str(d12 / "alias_test.json")])
        check(rc7 == 1 and not (d12 / "iucn_status.json").exists(),
              "alias target missing -> exit 1, no files written")

        # 13) 两条别名映到同一分类元 → 退出码 1
        d13 = tmp / "dup"
        d13.mkdir()
        (d13 / "alias_test.json").write_text(
            json.dumps({"aliases": {
                "dunmt1": {"iucn": "Corvus nonexistus", "rule": "C"},
                "cinvl1": {"iucn": "Corvus nonexistus", "rule": "B"},
            }}), encoding="utf-8")
        rc8 = bis.main(["--input", str(tmp / "run" / "iucn_raw.json"),
                        "--catalog", str(tmp / "run" / "species_catalog.json"),
                        "--out-status", str(d13 / "iucn_status.json"),
                        "--out-meta", str(d13 / "iucn_meta.json"),
                        "--aliases", str(d13 / "alias_test.json")])
        check(rc8 == 1 and not (d13 / "iucn_status.json").exists(),
              "two aliases -> same taxon -> exit 1, no files written")

        # 13b) 别名目标已被另一鸟种精确匹配 → 退出码 1(绝不静默应用), 不写文件
        d14 = tmp / "shared"
        d14.mkdir()
        (d14 / "alias_test.json").write_text(
            json.dumps({"aliases": {
                "dunmt1": {"iucn": "Anas platyrhynchos", "rule": "B",
                           "evidence": "gbif-synonym"},
            }}), encoding="utf-8")
        rc9 = bis.main(["--input", str(tmp / "run" / "iucn_raw.json"),
                        "--catalog", str(tmp / "run" / "species_catalog.json"),
                        "--out-status", str(d14 / "iucn_status.json"),
                        "--out-meta", str(d14 / "iucn_meta.json"),
                        "--aliases", str(d14 / "alias_test.json")])
        check(rc9 == 1 and not (d14 / "iucn_status.json").exists(),
              "alias target exact-matched by another species -> exit 1, "
              "no files written")

        # 14) 仅 AviList 的匹配: cinvl1 无精确匹配, 对应表连到 sis 3 → 新增
        d15 = tmp / "avionly"
        rc10, s10, m10 = run_build(d15, crosswalk={"cinvl1": 3})
        st10 = json.loads(s10) if s10 else None
        check(rc10 == 0 and st10 is not None and st10.get("cinvl1") == "LC",
              f"AviList-only match adds cinvl1 with official category: "
              f"{(st10 or {}).get('cinvl1')}")
        check(m10 is not None and m10.get("matched_avilist") == 1
              and m10.get("matched_exact") == 3 and m10.get("matched_alias") == 1
              and m10.get("unmatched_catalog") == 0,
              "AviList-only meta counts (exact=3, avilist=1, alias=1, "
              "unmatched=0)")

        # 15) AviList 与精确匹配冲突(不同 sis_taxon_id) → 退出码 1, 不写文件
        d16 = tmp / "conflict"
        d16.mkdir()
        (d16 / "cx_conflict.json").write_text(
            crosswalk_text({"ztree1": 3}), encoding="utf-8")
        rc11 = bis.main(["--input", str(tmp / "run" / "iucn_raw.json"),
                         "--catalog", str(tmp / "run" / "species_catalog.json"),
                         "--out-status", str(d16 / "iucn_status.json"),
                         "--out-meta", str(d16 / "iucn_meta.json"),
                         "--no-aliases",
                         "--crosswalk", str(d16 / "cx_conflict.json")])
        check(rc11 == 1 and not (d16 / "iucn_status.json").exists(),
              "crosswalk vs exact-match conflict -> exit 1, no files written")

        # 16) 对应表连不到官方行 → 该码继续走别名, 不算 AviList 匹配
        d17 = tmp / "unlinked"
        rc12, s12, m12 = run_build(d17, crosswalk={"dunmt1": 999})
        st12 = json.loads(s12) if s12 else None
        check(rc12 == 0 and st12 is not None and st12.get("dunmt1") == "LC",
              "unlinked crosswalk entry falls through to the alias")
        check(m12 is not None and m12.get("matched_avilist") == 0
              and m12.get("matched_alias") == 1,
              "unlinked crosswalk entry counts as alias match, not AviList")

        # 17) 别名被 AviList 覆盖(指向同一 IUCN 行) → 别名让位, AviList 计数
        d18 = tmp / "supersede"
        rc13, s13, m13 = run_build(d18, crosswalk={"dunmt1": 6})
        st13 = json.loads(s13) if s13 else None
        check(rc13 == 0 and st13 is not None and st13.get("dunmt1") == "LC"
              and m13 is not None and m13.get("matched_avilist") == 1
              and m13.get("matched_alias") == 0,
              "alias covered by AviList (same target): AviList wins")

        # 17b) 别名与 AviList 指向不同 IUCN 行 → AviList 为准(打印提示)
        d19 = tmp / "disagree"
        rc14, s14, m14 = run_build(d19, crosswalk={"dunmt1": 2})
        st14 = json.loads(s14) if s14 else None
        check(rc14 == 0 and st14 is not None and st14.get("dunmt1") == "VU",
              "alias disagreeing with AviList: AviList target (VU) wins")
        check(m14 is not None and m14.get("matched_avilist") == 1
              and m14.get("matched_alias") == 0,
              "disagreeing alias counts as AviList match, not alias")

        # 18) --no-crosswalk 复原「精确 + 仅别名」且 meta 不带 crosswalk 块
        rc15, s15, m15 = run_build(tmp / "nocx", crosswalk=False)
        st15 = json.loads(s15) if s15 else None
        check(rc15 == 0 and st15 == {"ztree1": "LC", "acran1": "VU",
                                     "bdupl1": "LC", "dunmt1": "LC"},
              f"--no-crosswalk reproduces exact+alias map: {st15}")
        check(m15 is not None and m15.get("matched_avilist") == 0
              and "crosswalk" not in m15 and "crosswalk_file" not in m15,
              "--no-crosswalk omits the meta crosswalk block")

    # ---- 真实资产只读检查(对应表/构建产物/可重复性) ----
    check_real_assets()
    check_reproducible()

    print()
    print(f"===== PASS={OK['n']} =====")
    if FAILED["v"]:
        print("FAILED")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
