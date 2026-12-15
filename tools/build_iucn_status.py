# -*- coding: utf-8 -*-
"""从 IUCN Red List API (v4) 或离线抓取 JSON 生成鸟种保护等级表与元数据。

用法:
  # 离线 JSON 输入 (由 --api --save-raw 或抓取步骤保存, 结构见下):
  .venv/Scripts/python.exe -X utf8 tools/build_iucn_status.py --input path/to/aves.json

  # 在线调用 IUCN Red List API v4 (需环境变量 IUCN_API_TOKEN 或 --token-file):
  #   按科分片抓取(类别页对相邻页有随机重叠, 不可用; 分科抓取并按
  #   total-count 逐科校齐), 抓完做 total/per-year 双重交叉校验。
  .venv/Scripts/python.exe -X utf8 tools/build_iucn_status.py --api [--save-raw path]

  # 仅打印统计报告, 不写入文件:
  .venv/Scripts/python.exe -X utf8 tools/build_iucn_status.py --input path --dry-run

输入/离线 JSON 结构 (与 data/iucn_official/aves_v4_complete.json 相同):
  {"red_list_version": "2026-2" 或 {"red_list_version": "2026-2"},
   "fetched_at": "...", "count": N,
   "assessments": [ {taxon_scientific_name, red_list_category_code,
                     sis_taxon_id, year_published, latest, family_name}, ... ],
   "class_total_count": N, "per_year": {年份: 数}, "verified": true}

--input 会重新核算证据(count/class_total_count/per_year/latest/二名法/
合法等级/学名不重复), 任一不符或缺证据 → 退出码 2 不写文件,
--allow-unverified 才放行(meta 记 verified=false)。

学名对应(两种模式共用, 优先级从高到低):
  1. 规范化学名精确匹配(不变);
  2. AviList 对应表 tools/avilist_iucn_crosswalk.json(--no-crosswalk 跳过,
     --crosswalk 换文件): eBird 代码 → BirdLife DataZone 资料页编号
     (=IUCN sis_taxon_id) → 官方行; 连不到官方行就继续往下。对应表只
     提供对应关系, 等级数据仍全部取自官方 IUCN 数据。
  3. tools/iucn_name_aliases.json 里尚未被 AviList 覆盖的条目
     (--no-aliases 跳过, --aliases 换文件), 原有证据核对规则不变。
  4. 都不行 = 不匹配, 不写键。
一致性守护: 某物种既有精确匹配、AviList 又连到官方行, 而两边不是同一
sis_taxon_id → 报出 code 与两个学名并退出码 1(分类变动须人工判断);
GBIF 别名与 AviList 指向不同 IUCN 行 → 以 AviList 为准并打印提示。
--propose-aliases 给未匹配鸟种打印候选学名(同科同种加词 / 同属近似
拼写), 仅供人工复核, 不写任何文件。

输出:
  assets/data/iucn_status.json : {"<ebird_code>": "<CATEGORY>", ...}
                                 (按 species_catalog.json 顺序, 单行紧凑)
  assets/data/iucn_meta.json   : 来源、版本、引用与匹配统计
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
API_BASE = "https://api.iucnredlist.org/api/v4"
VALID_CATEGORIES = ("EX", "EW", "CR", "EN", "VU", "NT", "LC", "DD")
VALID_CATEGORY_SET = frozenset(VALID_CATEGORIES)
DEFAULT_DELAY_SEC = 0.25          # 年份探测/版本接口的礼貌间隔
PAGE_STAGGER_SEC = 0.1            # 分科翻页提交间隔
MAX_RETRIES = 4
API_THREADS = 8
MAX_FAMILY_ROUNDS = 6             # 同一科最多重走 6 轮, 仍不齐即失败
YEAR_PROBE_FROM = 2000
USER_AGENT = "BirdTrace-Win/iucn-builder"

# IUCN 侧把部分科存在其它拼写/拆分名下: 目录科名 → 额外要抓的科名
FAMILY_EXTRA = {
    "Cettiidae": ["Scotocercidae"],
    "Leiothrichidae": ["Leiotrichidae"],
    "Phaenicophilidae": ["Spindalidae", "Nesospingidae"],
}

DEFAULT_ALIASES = Path(__file__).resolve().parent / "iucn_name_aliases.json"
DEFAULT_CROSSWALK = Path(__file__).resolve().parent / "avilist_iucn_crosswalk.json"

_TRAILING_PAREN_RE = re.compile(r"\s*\([^)]*\)\s*$")


class AliasError(Exception):
    """别名表问题(目标不存在/两种同映一个分类元); 消息给人看。"""


class CrosswalkError(Exception):
    """AviList 对应表问题(结构损坏/与精确匹配冲突); 消息给人看。"""


class FetchError(Exception):
    """抓取或交叉校验失败; 退出码 2, 不写任何文件。"""


def normalize_binomial(name) -> str | None:
    """规范化二名法学名: NFKC -> 去末尾括号命名人 -> 小写 -> 折叠空白。

    仅保留严格二名法 (恰好 2 个词); 亚种/属级/空值返回 None。
    """
    if not name or not isinstance(name, str):
        return None
    s = unicodedata.normalize("NFKC", name).strip()
    while True:
        cleaned = _TRAILING_PAREN_RE.sub("", s).strip()
        if cleaned == s:
            break
        s = cleaned
    parts = s.lower().split()
    if len(parts) != 2:
        return None
    return f"{parts[0]} {parts[1]}"


def _parse_year(val) -> int:
    if val is None:
        return 0
    m = re.match(r"(\d{4})", str(val).strip())
    return int(m.group(1)) if m else 0


def _version_str(value) -> str:
    """red_list_version 兼容两种形态: 纯字符串或 API 原始对象。"""
    if isinstance(value, dict):
        value = value.get("red_list_version")
    if value is None:
        return ""
    return str(value).strip()


def build_citation(version, fetched_at: str = "") -> str:
    """按 IUCN 官方通用格式构造引用字符串。

    年份取版本号前 4 位(2026-2 → 2026), 退回 fetched_at 年份, 再退当年。
    """
    ver = _version_str(version)
    year = ""
    if len(ver) >= 4 and ver[:4].isdigit():
        year = ver[:4]
    elif fetched_at and len(fetched_at) >= 4 and fetched_at[:4].isdigit():
        year = fetched_at[:4]
    else:
        year = str(datetime.now(timezone.utc).year)
    if ver:
        return (f"IUCN {year}. IUCN Red List of Threatened Species. "
                f"Version {ver}. <www.iucnredlist.org>")
    return f"IUCN {year}. IUCN Red List of Threatened Species. <www.iucnredlist.org>"


# ---------------------------------------------------------------- API 抓取


def _api_get_json(url: str, token: str, timeout: float = 30.0):
    """GET IUCN API v4 JSON, 对 429/5xx 带退避重试; 不打印 token。"""
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    last_err: Exception | None = None
    for attempt in range(MAX_RETRIES):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                return json.loads(raw), resp_headers
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code in (429, 500, 502, 503, 504) and attempt + 1 < MAX_RETRIES:
                retry_after = e.headers.get("Retry-After") if e.headers else None
                wait = (float(retry_after)
                        if (retry_after and str(retry_after).isdigit())
                        else (1.5 * (2 ** attempt)))
                time.sleep(min(wait, 30.0))
                continue
            raise FetchError(f"IUCN API HTTP {e.code} for {url}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last_err = e
            if attempt + 1 < MAX_RETRIES:
                time.sleep(1.5 * (2 ** attempt))
                continue
            raise FetchError(
                f"IUCN API request failed for {url}: {type(last_err).__name__}"
            ) from None
    raise FetchError(
        f"IUCN API request failed after retries: {type(last_err).__name__}")


def _header_int(hdrs: dict, key: str) -> int | None:
    v = hdrs.get(key)
    if v is None:
        return None
    v = str(v).strip()
    return int(v) if v.isdigit() else None


def _rows_of(data: dict, family: str | None = None) -> list[dict]:
    rows = data.get("assessments")
    if not isinstance(rows, list):
        rows = data.get("result") if isinstance(data.get("result"), list) else []
    out = []
    for r in rows:
        if isinstance(r, dict):
            r = dict(r)
            if family is not None:
                r["family_name"] = family
            out.append(r)
    return out


def catalog_families(catalog: list[dict]) -> list[str]:
    """目录里出现过的科名(family[0]) + FAMILY_EXTRA 的别名科, 排序去重。"""
    fams: set[str] = set()
    for sp in catalog:
        f = sp.get("family")
        if isinstance(f, list) and f and f[0]:
            fams.add(str(f[0]).strip())
        elif isinstance(f, str) and f.strip():
            fams.add(f.strip())
    for extras in FAMILY_EXTRA.values():
        fams.update(extras)
    return sorted(fams)


def _fetch_one_family(family: str, token: str) -> tuple[int | None, dict]:
    """抓一个科: 首页拿 total-count/total-pages, 之后逐轮重走全部页,
    直到去重后 sis_taxon_id 数 >= total-count (最多 MAX_FAMILY_ROUNDS 轮)。"""
    base = f"{API_BASE}/taxa/family/{family}?latest=true&scope_code=1"
    seen: dict = {}
    total: int | None = None
    total_pages = 1
    for round_no in range(1, MAX_FAMILY_ROUNDS + 1):
        pages = list(range(1, total_pages + 1))
        with ThreadPoolExecutor(max_workers=API_THREADS) as ex:
            futs = {}
            for p in pages:
                futs[ex.submit(_api_get_json, f"{base}&page={p}", token)] = p
                time.sleep(PAGE_STAGGER_SEC)      # 提交间隔, 礼貌抓取
            for fut in as_completed(futs):
                p = futs[fut]
                data, hdrs = fut.result()
                if p == 1:
                    total = _header_int(hdrs, "total-count")
                    tp = _header_int(hdrs, "total-pages")
                    if tp:
                        total_pages = max(1, tp)
                for r in _rows_of(data, family):
                    sid = r.get("sis_taxon_id")
                    if sid is not None and sid not in seen:
                        seen[sid] = r
        if total is not None and len(seen) >= total:
            return total, seen
    raise FetchError(
        f"family {family}: {len(seen)}/{total} distinct after "
        f"{MAX_FAMILY_ROUNDS} rounds; page walk unstable, aborting")


def fetch_from_api(token: str, catalog: list[dict]) -> dict:
    """按科分片抓取 AVES 全部最新全球评估, 并做交叉校验(失败抛 FetchError)。"""
    ver_data, _ = _api_get_json(f"{API_BASE}/information/red_list_version", token)
    red_list_version_raw = ver_data.get("red_list_version", ver_data.get("version"))

    # ---- 类级 total(第 1 页响应头) ----
    class_url = f"{API_BASE}/taxa/class/AVES?latest=true&scope_code=1&page=1"
    _, class_hdrs = _api_get_json(class_url, token)
    class_total = _header_int(class_hdrs, "total-count")

    # ---- 逐年 total: 2000..今年 每年探一次 ----
    this_year = datetime.now(timezone.utc).year
    per_year: dict[str, int] = {}
    for y in range(YEAR_PROBE_FROM, this_year + 1):
        u = (f"{API_BASE}/taxa/class/AVES?latest=true&scope_code=1"
             f"&year_published={y}&page=1")
        _, hdrs = _api_get_json(u, token)
        n = _header_int(hdrs, "total-count") or 0
        if n > 0:
            per_year[str(y)] = n
        time.sleep(DEFAULT_DELAY_SEC)

    # ---- 分科抓取(8 线程; total-count=0 的科只报告不判失败) ----
    families = catalog_families(catalog)
    rows: dict = {}                 # sis_taxon_id -> row
    family_totals: dict[str, int | None] = {}
    zero_families: list[str] = []
    for i, fam in enumerate(families, 1):
        total, seen = _fetch_one_family(fam, token)
        family_totals[fam] = total
        if total == 0:
            zero_families.append(fam)
        for sid, r in seen.items():
            rows.setdefault(sid, r)
        if i % 20 == 0 or i == len(families):
            print(f"families: {i}/{len(families)} "
                  f"(distinct taxa so far: {len(rows)})", flush=True)
    if zero_families:
        print(f"NOTE: families answering total-count=0 (may be merged "
              f"elsewhere): {', '.join(zero_families)}")

    # ---- 交叉校验: distinct == Σ科 == 类级 total; 逐年 == API 逐年 ----
    problems: list[str] = []
    distinct = len(rows)
    fam_sum = sum(t for t in family_totals.values() if t)
    if class_total is None:
        problems.append("class endpoint did not return a total-count header")
    else:
        if distinct != class_total:
            problems.append(
                f"distinct taxa {distinct} != class total-count {class_total}")
        if fam_sum != class_total:
            problems.append(
                f"sum of family totals {fam_sum} != class total-count "
                f"{class_total}")
    year_counts = Counter(str(_parse_year(r.get("year_published")))
                          for r in rows.values() if r.get("year_published"))
    for y, n in per_year.items():
        if year_counts.get(y, 0) != n:
            problems.append(
                f"year {y}: distinct {year_counts.get(y, 0)} != API total {n}")
    if problems:
        raise FetchError("verification failed:\n  - " + "\n  - ".join(problems))

    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "red_list_version": red_list_version_raw,
        "fetched_at": fetched_at,
        "count": distinct,
        "assessments": sorted(rows.values(),
                              key=lambda r: str(r.get("taxon_scientific_name"))),
        "partition": {f: (t or 0) for f, t in family_totals.items()},
        "verified": True,
        "per_year": per_year,
        "class_total_count": class_total,
    }


# ---------------------------------------------------------------- --input 核算


def verify_input_payload(payload: dict) -> tuple[bool, list[str]]:
    """核算 --input 证据: 齐全且全部通过 → (True, []); 否则 (False, 问题列表)。"""
    problems: list[str] = []
    rows = payload.get("assessments")
    if not isinstance(rows, list) or not rows:
        return False, ["assessments missing or empty"]
    count = payload.get("count")
    if not isinstance(count, int):
        problems.append("evidence field 'count' missing or not an int")
    if "class_total_count" not in payload:
        problems.append("evidence field 'class_total_count' missing")
    if "per_year" not in payload or not isinstance(payload.get("per_year"), dict):
        problems.append("evidence field 'per_year' missing or not an object")

    ids = set()
    names: dict[str, int] = {}
    year_counts: Counter = Counter()
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            problems.append(f"row {i} is not an object")
            continue
        sid = r.get("sis_taxon_id")
        if sid is None:
            problems.append(f"row {i} has no sis_taxon_id")
            continue
        ids.add(sid)
        if r.get("latest") is not True:
            problems.append(f"row {i} (sis {sid}) latest is not True")
        sci = r.get("taxon_scientific_name")
        norm = normalize_binomial(sci)
        if norm is None:
            problems.append(f"row {i} (sis {sid}) name not a binomial: {sci!r}")
        else:
            prev = names.get(norm)
            if prev is not None and prev != sid:
                problems.append(
                    f"name {norm!r} used by two taxa ({prev} and {sid})")
            names.setdefault(norm, sid)
        cat = str(r.get("red_list_category_code") or "").strip().upper()
        if cat not in VALID_CATEGORY_SET:
            problems.append(f"row {i} (sis {sid}) invalid category {cat!r}")
        y = _parse_year(r.get("year_published"))
        if y:
            year_counts[str(y)] += 1

    if isinstance(count, int) and len(ids) != count:
        problems.append(f"distinct sis_taxon_id {len(ids)} != count {count}")
    ctc = payload.get("class_total_count")
    if isinstance(ctc, int) and len(ids) != ctc:
        problems.append(
            f"distinct sis_taxon_id {len(ids)} != class_total_count {ctc}")
    py = payload.get("per_year")
    if isinstance(py, dict):
        for y, n in py.items():
            got = year_counts.get(str(y), 0)
            if got != n:
                problems.append(
                    f"year {y}: distinct {got} != per_year {n}")
    seen_problems, uniq = set(), []
    for p in problems:
        if p not in seen_problems:
            seen_problems.add(p)
            uniq.append(p)
    return (not uniq), uniq


# ---------------------------------------------------------------- 匹配与输出


def official_name_index(payload: dict) -> dict[str, dict]:
    """官方数据全部二名法学名 → 行(用于别名目标存在性检查)。

    同名多行时保留 year_published 最新的行(与 by_sci 的取行规则一致)。
    """
    out: dict[str, dict] = {}
    for r in payload.get("assessments") or []:
        if not isinstance(r, dict):
            continue
        norm = normalize_binomial(r.get("taxon_scientific_name"))
        if not norm:
            continue
        prev = out.get(norm)
        if prev is None or _parse_year(r.get("year_published")) > \
                _parse_year(prev.get("year_published")):
            out[norm] = r
    return out


def _family_of(sp: dict) -> str:
    f = sp.get("family")
    if isinstance(f, list) and f:
        return str(f[0] or "")
    if isinstance(f, str):
        return f
    return str(sp.get("family_cn") or sp.get("family") or "")


def _order_of(sp: dict) -> str:
    o = sp.get("order")
    if isinstance(o, list) and o:
        return str(o[0] or "")
    if isinstance(o, str):
        return o
    return str(sp.get("order_cn") or sp.get("order") or "")


def load_aliases(path: Path) -> dict[str, dict]:
    """读对照表: code -> {"iucn": 官方学名, "rule": 规则字母}。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    aliases = data.get("aliases")
    if not isinstance(aliases, dict):
        raise AliasError(f"aliases file {path} has no 'aliases' object")
    out: dict[str, dict] = {}
    for code, v in aliases.items():
        if not isinstance(v, dict) or not v.get("iucn") or not v.get("rule"):
            raise AliasError(f"alias entry for {code!r} malformed in {path}")
        out[str(code)] = {"iucn": str(v["iucn"]), "rule": str(v["rule"])}
    return out


def load_crosswalk(path: Path) -> dict:
    """读 AviList 对应表: {"_source": {...}, "species": {code: sis_taxon_id}}。

    只取对应关系, 不含等级; 结构不符 → CrosswalkError。
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise CrosswalkError(f"cannot read {path}: {e}") from None
    except json.JSONDecodeError as e:
        raise CrosswalkError(f"{path} is not valid JSON: {e}") from None
    source = data.get("_source")
    species = data.get("species")
    if not isinstance(source, dict) or not isinstance(species, dict):
        raise CrosswalkError(
            f"{path} must contain '_source' and 'species' objects")
    sis: dict[str, int] = {}
    for code, sid in species.items():
        try:
            sis[str(code)] = int(sid)
        except (TypeError, ValueError):
            raise CrosswalkError(
                f"{path}: entry {code!r} -> {sid!r} is not an int "
                f"sis_taxon_id") from None
    return {"source": source, "sis": sis}


def apply_aliases(
    aliases: dict[str, dict],
    catalog_codes: set[str],
    exact_by_code: dict[str, str],          # code -> normalized official name
    name_index: dict[str, dict],            # normalized name -> official row
    avilist_conn: dict[str, dict] | None = None,
) -> tuple[dict[str, dict], list[str], list[str]]:
    """应用别名表。返回 (code -> {"name","row","rule"}, stale, superseded)。

    - 目标学名不在官方数据 / 两种别名映到同一分类元 → AliasError;
    - 目录里两个鸟种规范化后同名(都精确匹配同一名) → AliasError;
    - 别名目标已被另一鸟种精确匹配(= 两种目录鸟种映到同一 IUCN 分类元)
      → AliasError(列出别名码、目标学名与精确占用者), 绝不静默应用;
    - 别名条目对应的码已在目录且已精确匹配 / 码不在目录 → stale 跳过;
    - 码已被 AviList 对应表连到官方行 → 别名让位(AviList 为准):
      指向同一 IUCN 行记 superseded(冗余), 指向不同行记 superseded 并
      打印提示 —— 一并记入 superseded 返回, 供报告层打印。
    """
    claimed_exact: dict[str, str] = {}      # normalized name -> ebird code
    for code, name in exact_by_code.items():
        prev = claimed_exact.get(name)
        if prev is not None:
            raise AliasError(
                f"two catalog species map to the same IUCN taxon "
                f"{name!r}: {prev} and {code}")
        claimed_exact[name] = code

    alias_map: dict[str, dict] = {}
    stale: list[str] = []
    superseded: list[str] = []
    missing: list[str] = []
    claimed_by_alias: dict[str, str] = {}   # normalized name -> ebird code
    for code, a in aliases.items():
        if code not in catalog_codes:
            stale.append(f"{code} (code not in catalog)")
            continue
        if code in exact_by_code:
            stale.append(f"{code} (already matched exactly as "
                         f"{exact_by_code[code]!r})")
            continue
        av = avilist_conn.get(code) if avilist_conn else None
        if av is not None:
            target = normalize_binomial(a["iucn"])
            arow = name_index.get(target) if target else None
            asis = arow.get("sis_taxon_id") if arow else None
            try:
                asis = int(asis) if asis is not None else None
            except (TypeError, ValueError):
                asis = None
            if asis is not None and asis != av["sis"]:
                superseded.append(
                    f"{code}: alias {a['iucn']!r} (sis {asis}) disagrees "
                    f"with AviList -> sis {av['sis']} "
                    f"({av['sci']}); keeping AviList")
            else:
                superseded.append(
                    f"{code}: alias {a['iucn']!r} redundant; already "
                    f"covered by AviList (sis {av['sis']})")
            continue
        target = normalize_binomial(a["iucn"])
        row = name_index.get(target) if target else None
        if row is None:
            missing.append(f"{code} -> {a['iucn']!r}")
            continue
        owner = claimed_by_alias.get(target)
        if owner is not None:
            raise AliasError(
                f"two catalog species map to the same IUCN taxon "
                f"{target!r} via aliases: {owner} and {code}")
        exact_owner = claimed_exact.get(target)
        if exact_owner is not None:
            raise AliasError(
                f"alias {code} -> {target!r} collides with the exact "
                f"match of another catalog species {exact_owner} "
                f"(two catalog species would map to the same IUCN taxon)")
        claimed_by_alias[target] = code
        alias_map[code] = {"name": target, "row": row, "rule": a["rule"]}
    if missing:
        raise AliasError(
            "alias targets missing from the official data:\n  - "
            + "\n  - ".join(missing))
    return alias_map, stale, superseded


def build_outputs(
    payload: dict,
    catalog: list[dict],
    aliases: dict[str, dict] | None,
    aliases_file: str,
    fetch_method: str,
    verified: bool,
    crosswalk: dict | None = None,
    crosswalk_file: str = "",
) -> tuple[dict[str, str], dict, dict]:
    """生成 status 表(目录顺序)、meta 与报告信息。

    AliasError / CrosswalkError 向上抛。
    """
    rows = payload.get("assessments") or []
    red_list_version = _version_str(payload.get("red_list_version"))
    fetched_at = str(payload.get("fetched_at") or "").strip()

    by_sci: dict[str, tuple[int, str]] = {}     # norm name -> (year, category)
    for r in rows:
        if not isinstance(r, dict) or r.get("latest") is not True:
            continue
        cat = str(r.get("red_list_category_code") or "").strip().upper()
        if cat not in VALID_CATEGORY_SET:
            continue
        norm = normalize_binomial(r.get("taxon_scientific_name"))
        if not norm:
            continue
        yr = _parse_year(r.get("year_published"))
        prev = by_sci.get(norm)
        if prev is None or yr > prev[0]:
            by_sci[norm] = (yr, cat)

    exact_by_code: dict[str, str] = {}
    for sp in catalog:
        code = str(sp.get("code") or "").strip()
        if not code:
            continue
        norm = normalize_binomial(sp.get("sci"))
        if norm and norm in by_sci:
            exact_by_code[code] = norm

    name_index = official_name_index(payload)

    # 官方行按 sis_taxon_id 索引(AviList 对应表连的是这个 id):
    # sis -> (year, category, norm name); 同 id 多行取年份更新的行
    by_sis: dict[int, tuple[int, str, str]] = {}
    for r in rows:
        if not isinstance(r, dict) or r.get("latest") is not True:
            continue
        cat = str(r.get("red_list_category_code") or "").strip().upper()
        if cat not in VALID_CATEGORY_SET:
            continue
        try:
            sid = int(r.get("sis_taxon_id"))
        except (TypeError, ValueError):
            continue
        norm = normalize_binomial(r.get("taxon_scientific_name"))
        if not norm:
            continue
        yr = _parse_year(r.get("year_published"))
        prev = by_sis.get(sid)
        if prev is None or yr > prev[0]:
            by_sis[sid] = (yr, cat, norm)

    # ---- 优先级 2: AviList 对应表 code -> sis -> 官方行 ----
    avilist_conn: dict[str, dict] = {}   # 连到官方行的: code -> {"sis","sci"}
    if crosswalk is not None:
        sis_map = crosswalk["sis"]
        conflicts: list[str] = []
        for sp in catalog:
            code = str(sp.get("code") or "").strip()
            if not code or code not in sis_map:
                continue
            sid = sis_map[code]
            hit = by_sis.get(sid)
            if hit is None:             # 连不到官方行 → 继续往下
                continue
            avilist_conn[code] = {"sis": sid, "sci": hit[2]}
            nm = exact_by_code.get(code)
            if nm is not None:
                nrow = name_index.get(nm)
                esis = nrow.get("sis_taxon_id") if nrow else None
                try:
                    esis = int(esis) if esis is not None else None
                except (TypeError, ValueError):
                    esis = None
                if esis is not None and esis != sid:
                    conflicts.append(
                        f"{code} ({sp.get('sci')}): exact match -> "
                        f"{nrow.get('taxon_scientific_name')!r} (sis "
                        f"{esis}) but AviList -> {hit[2]!r} (sis {sid})")
        if conflicts:
            raise CrosswalkError(
                "AviList crosswalk disagrees with exact name matches "
                "(taxonomy changed? needs human review):\n  - "
                + "\n  - ".join(conflicts))
    # 只有「精确匹配之外」的 AviList 连接才参与匹配
    avilist_by_code = {c: av for c, av in avilist_conn.items()
                       if c not in exact_by_code}

    alias_map: dict[str, dict] = {}
    stale: list[str] = []
    superseded: list[str] = []
    if aliases is not None:
        alias_map, stale, superseded = apply_aliases(
            aliases, {str(sp.get("code") or "").strip() for sp in catalog},
            exact_by_code, name_index, avilist_conn)

    # 未匹配 = 目录里既无精确匹配、AviList 也没连上、别名也没覆盖的鸟种
    matched_codes = set(exact_by_code) | set(avilist_by_code) | set(alias_map)
    unmatched = [sp for sp in catalog
                 if str(sp.get("code") or "").strip() not in matched_codes]

    category_by_code: dict[str, str] = {}
    for code, norm in exact_by_code.items():
        category_by_code[code] = by_sci[norm][1]
    for code, av in avilist_by_code.items():
        category_by_code[code] = by_sis[av["sis"]][1]
    for code, a in alias_map.items():
        target = a["name"]
        if target in by_sci:            # 用年份优先解析出的等级
            category_by_code[code] = by_sci[target][1]
        else:                           # 兜底: 目标行自带等级
            row = a["row"]
            category_by_code[code] = str(
                row.get("red_list_category_code") or "").strip().upper()

    # status 表按目录顺序输出
    status_map: dict[str, str] = {}
    for sp in catalog:
        code = str(sp.get("code") or "").strip()
        if code and code in category_by_code:
            status_map[code] = category_by_code[code]

    meta = {
        "source": "IUCN Red List",
        "api": API_BASE,
        "red_list_version": red_list_version,
        "citation": build_citation(payload.get("red_list_version"), fetched_at),
        "fetched_at": fetched_at,
        "assessment_count": len(rows),
        "catalog_species": len(catalog),
        "matched_exact": len(exact_by_code),
        "matched_avilist": len(avilist_by_code),
        "matched_alias": len(alias_map),
        "unmatched_catalog": len(unmatched),
        "aliases_file": aliases_file,
        "fetch_method": fetch_method,
        "verified": bool(verified),
    }
    if crosswalk is not None:
        src = crosswalk["source"]
        meta["crosswalk_file"] = crosswalk_file
        meta["crosswalk"] = {
            "name": str(src.get("name") or ""),
            "version": str(src.get("version") or ""),
            "license": str(src.get("license") or ""),
            "citation": str(src.get("citation") or ""),
            "sha256": str(src.get("sha256") or ""),
        }
    info = {"exact": exact_by_code, "avilist": avilist_by_code,
            "alias": alias_map, "stale": stale, "superseded": superseded,
            "unmatched": unmatched, "status": status_map}
    return status_map, meta, info


# ---------------------------------------------------------------- 报告


def print_report(meta: dict, info: dict, old_status_path: Path | None) -> None:
    status_map = info["status"]
    print(f"IUCN Version    : {meta.get('red_list_version') or '(unknown)'}")
    print(f"Citation        : {meta.get('citation')}")
    print(f"Assessments     : {meta.get('assessment_count')}")
    print(f"Catalog species : {meta.get('catalog_species')}")
    print(f"Matched exact   : {meta.get('matched_exact')}")
    print(f"Matched AviList : {meta.get('matched_avilist')} "
          f"(crosswalk code -> sis_taxon_id; categories still official)")
    rules = Counter(a["rule"] for a in info["alias"].values())
    rule_txt = ", ".join(f"{r}={rules[r]}" for r in sorted(rules)) or "-"
    print(f"Matched alias   : {meta.get('matched_alias')} "
          f"(GBIF-only; by rule: {rule_txt})")
    print(f"Stale aliases   : {len(info['stale'])}")
    for s in info["stale"]:
        print(f"  stale: {s}")
    sup = info.get("superseded") or []
    print(f"Alias->AviList  : {len(sup)} aliases superseded by the crosswalk")
    for s in sup[:10]:
        print(f"  superseded: {s}")
    if len(sup) > 10:
        print(f"  ... ({len(sup) - 10} more)")
    print(f"Unmatched       : {meta.get('unmatched_catalog')}")

    counts = Counter(status_map.values())
    cat_summary = ", ".join(f"{c}={counts.get(c, 0)}"
                            for c in VALID_CATEGORIES if counts.get(c, 0))
    print(f"Per category    : {cat_summary}")

    unmatched = info["unmatched"]
    if unmatched:
        show_n = min(40, len(unmatched))
        print(f"\nFirst {show_n} unmatched catalog species:")
        for sp in unmatched[:40]:
            print(f"  {sp.get('code', '')}\t{sp.get('sci', '')}\t"
                  f"{_order_of(sp)} / {_family_of(sp)}")

    if old_status_path and old_status_path.is_file():
        try:
            old_map = json.loads(
                old_status_path.read_text(encoding="utf-8"))
        except Exception:
            old_map = {}
        if isinstance(old_map, dict):
            all_codes = sorted(set(old_map) | set(status_map))
            diffs = [(c, old_map.get(c, ""), status_map.get(c, ""))
                     for c in all_codes if old_map.get(c, "") != status_map.get(c, "")]
            print(f"\nDifferences vs existing file: {len(diffs)}")
            for c, old_v, new_v in diffs[:40]:
                print(f"  {c}: {old_v or '-'} -> {new_v or '-'}")
            if len(diffs) > 40:
                print(f"  ... ({len(diffs) - 40} more)")


# ---------------------------------------------------------------- 候选提议


def propose_alias_candidates(unmatched: list[dict], payload: dict,
                             claimed_names: set[str]) -> None:
    """给未匹配鸟种打印候选学名(不写任何文件, 供人工复核)。"""
    if not unmatched:
        print("No unmatched species; nothing to propose.")
        return
    rows = [r for r in (payload.get("assessments") or [])
            if isinstance(r, dict)]
    official = []
    for r in rows:
        norm = normalize_binomial(r.get("taxon_scientific_name"))
        if norm:
            official.append((norm, r))
    print(f"Proposing candidates for {len(unmatched)} unmatched species "
          f"(human review only, nothing written):")
    for sp in unmatched:
        norm = normalize_binomial(sp.get("sci")) or ""
        genus, epithet = (norm.split() + ["", ""])[:2]
        fam = _family_of(sp)
        cands = []
        for onorm, row in official:
            if onorm in claimed_names:
                continue
            parts = onorm.split()
            if len(parts) != 2:
                continue
            ogenus, oepithet = parts
            same_fam = str(row.get("family_name") or "") == fam
            if (same_fam and oepithet == epithet) or \
               (ogenus == genus and oepithet and
                difflib.SequenceMatcher(None, epithet, oepithet).ratio() >= 0.8):
                cands.append((onorm, row.get("family_name"),
                              row.get("red_list_category_code")))
        head = f"{sp.get('code')}\t{sp.get('sci')}\t{fam}"
        if cands:
            txt = "; ".join(f"{c[0]} [{c[1]}, {c[2]}]" for c in cands[:4])
            print(f"  {head}\t-> {txt}")
        else:
            print(f"  {head}\t-> (no candidate)")


# ---------------------------------------------------------------- main


def _resolve_token(token_file: str | None) -> str:
    if token_file:
        p = Path(token_file)
        if not p.is_file():
            print(f"ERROR: token file not found: {p}")
            raise SystemExit(1)
        tok = p.read_text(encoding="utf-8").strip()
    else:
        tok = os.environ.get("IUCN_API_TOKEN", "").strip()
    if not tok:
        print("ERROR: IUCN API token not provided "
              "(set IUCN_API_TOKEN or pass --token-file).")
        raise SystemExit(1)
    return tok


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Build IUCN Red List category lookup for BirdTrace.")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--input", help="Offline JSON with fetched IUCN assessments")
    src.add_argument("--api", action="store_true",
                     help="Fetch from IUCN Red List API v4 (family partition)")
    ap.add_argument("--token-file",
                    help="File containing IUCN API token (used with --api)")
    ap.add_argument("--save-raw",
                    help="Save raw payload JSON to this path (--api mode)")
    ap.add_argument("--aliases", default=str(DEFAULT_ALIASES),
                    help="Name-crosswalk JSON (default: tools/iucn_name_aliases.json)")
    ap.add_argument("--no-aliases", action="store_true",
                    help="Skip the name crosswalk (exact matches only)")
    ap.add_argument("--crosswalk", default=str(DEFAULT_CROSSWALK),
                    help="AviList code->sis_taxon_id JSON "
                         "(default: tools/avilist_iucn_crosswalk.json)")
    ap.add_argument("--no-crosswalk", action="store_true",
                    help="Skip the AviList crosswalk")
    ap.add_argument("--propose-aliases", action="store_true",
                    help="Print alias candidates for unmatched species; "
                         "writes nothing")
    ap.add_argument("--allow-unverified", action="store_true",
                    help="Write even if input evidence fails verification "
                         "(meta records verified=false)")
    ap.add_argument("--catalog",
                    default=str(PROJ / "assets" / "data" / "species_catalog.json"))
    ap.add_argument("--out-status",
                    default=str(PROJ / "assets" / "data" / "iucn_status.json"))
    ap.add_argument("--out-meta",
                    default=str(PROJ / "assets" / "data" / "iucn_meta.json"))
    ap.add_argument("--dry-run", action="store_true",
                    help="Print report without writing output files")
    args = ap.parse_args(argv)

    catalog = json.loads(Path(args.catalog).read_text(encoding="utf-8"))

    if args.input:
        payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
        fetch_method = "input"
        verified, problems = verify_input_payload(payload)
        if not verified:
            print("INPUT VERIFICATION FAILED:")
            for p in problems:
                print(f"  - {p}")
            if not args.allow_unverified:
                print("Refusing to write (use --allow-unverified to override, "
                      "meta will record verified=false).")
                return 2
            print("!!! --allow-unverified given: writing UNVERIFIED data "
                  "(meta verified=false) !!!")
    else:
        token = _resolve_token(args.token_file)
        try:
            payload = fetch_from_api(token, catalog)
        except FetchError as e:
            print(f"FETCH/VERIFICATION FAILED: {e}")
            print("Refusing to write.")
            return 2
        fetch_method = "api-family-partition"
        verified = bool(payload.get("verified"))
        if args.save_raw:
            raw_path = Path(args.save_raw)
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            raw_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8")
            print(f"raw payload saved: {raw_path}")

    aliases = None
    aliases_file = ""
    if not args.no_aliases:
        aliases_path = Path(args.aliases)
        try:
            aliases = load_aliases(aliases_path)
        except (OSError, json.JSONDecodeError, AliasError) as e:
            print(f"ERROR: cannot load aliases file {aliases_path}: {e}")
            return 1
        try:
            aliases_file = aliases_path.resolve().relative_to(
                PROJ.resolve()).as_posix()
        except ValueError:
            aliases_file = aliases_path.name

    crosswalk = None
    crosswalk_file = ""
    if not args.no_crosswalk:
        cx_path = Path(args.crosswalk)
        try:
            crosswalk = load_crosswalk(cx_path)
        except CrosswalkError as e:
            print(f"ERROR: cannot load AviList crosswalk {cx_path}: {e}")
            return 1
        try:
            crosswalk_file = cx_path.resolve().relative_to(
                PROJ.resolve()).as_posix()
        except ValueError:
            crosswalk_file = cx_path.name

    out_status = Path(args.out_status)
    out_meta = Path(args.out_meta)
    try:
        status_map, meta, info = build_outputs(
            payload, catalog, aliases, aliases_file, fetch_method, verified,
            crosswalk, crosswalk_file)
    except (AliasError, CrosswalkError) as e:
        print(f"ERROR: {e}")
        return 1

    if args.propose_aliases:
        claimed = set(info["exact"].values()) | \
                  {av["sci"] for av in info["avilist"].values()} | \
                  {a["name"] for a in info["alias"].values()}
        propose_alias_candidates(info["unmatched"], payload, claimed)

    print_report(meta, info, old_status_path=out_status)

    if args.dry_run:
        print("\n[dry-run] No files written.")
        return 0

    out_status.parent.mkdir(parents=True, exist_ok=True)
    # 与旧文件完全同款: 单行紧凑 ", "/": " 分隔, UTF-8, LF, 键按目录顺序,
    # 无行尾空格、无结尾换行
    out_status.write_text(
        json.dumps(status_map, ensure_ascii=False, separators=(", ", ": ")),
        encoding="utf-8")
    out_meta.parent.mkdir(parents=True, exist_ok=True)
    out_meta.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    if not meta.get("verified"):
        print("!!! Written data is UNVERIFIED (meta verified=false) !!!")
    print(f"\nWrote {out_status} ({len(status_map)} species) and {out_meta}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
