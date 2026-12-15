# -*- coding: utf-8 -*-
"""从 AviList v2026 官方表格提取「eBird 物种代码 → IUCN sis_taxon_id」对应表。

AviList (CC BY 4.0) 的 `BIRDLIFE DATAZONE URL` 列指向 BirdLife 物种资料页,
URL 末尾的编号即 IUCN Red List 官方数据的 `sis_taxon_id`, 因此可以完全不靠
学名匹配把 eBird 鸟种代码连到 IUCN 评估行。本脚本只做这一件事:

  .venv/Scripts/python.exe -I tools/build_avilist_crosswalk.py <xlsx> <out.json>

- <xlsx> 是 AviList 官方发布表格 (不可信下载, 只读; 必须用 -I 运行并把路径
  作为参数传入, 不要在文件所在目录里启动解释器)。脚本先校验其 sha256,
  不符即退出 (退出码 1), 绝不执行文件内任何内容。
- 只收 `RANK=species` 且 Cornell 物种代码与 DataZone URL 都齐全的行
  (v2026 约 10,297 条; 含合并前广义种的对应, 比 eBird 目录覆盖面广)。
- 输出 CRLF 的 tools/avilist_iucn_crosswalk.json:
    {"_about": {...说明...}, "_source": {...来源与署名...},
     "species": {"<ebird code>": <int sis_taxon_id>, ...}}
  等级数据不在此表 —— 取等级请走 tools/build_iucn_status.py + 官方数据。

表里 `IUCN RED LIST CATEGORY` 列已停更 (BirdLife v10), 明确不使用。
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

# 官方发布文件指纹 (data/avilist/AviList-v2026-extended-version.xlsx)
XLSX_SHA256 = "df031d392b766673ce8a9eb37b8e57a91baabf9576b6b2bcfd6cf9aa4902797d"

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}

SOURCE_FILE = "AviList-v2026-20Oct2026-extended-version.xlsx"  # secrets:ok 长文件名正好 40 个字符, 撞上 Cloudflare 令牌的形状; 它是 AviList 官方表格的原始文件名, 不是密钥
SOURCE_URL = "https://www.avilist.org/checklist/v2026/"

ABOUT = {
    "zh": "eBird 鸟种代码 → IUCN 评估条目编号 (sis_taxon_id) 的对应表, "
          "提取自 AviList v2026 官方表格的 species 行: Cornell 物种代码列 → "
          "BirdLife DataZone 资料页 URL 末尾编号。只作对应关系用; 保护等级"
          "数据仍取 IUCN Red List 官方发布 (见 assets/data/iucn_meta.json), "
          "不要用本表取等级, 也不要手工编辑。",
    "en": "Mapping from eBird species codes to IUCN assessment IDs "
          "(sis_taxon_id), extracted from species-rank rows of the official "
          "AviList v2026 spreadsheet: the Cornell species-code column -> the "
          "number at the end of the BirdLife DataZone factsheet URL. For "
          "linking only; conservation categories still come from the "
          "official IUCN Red List data (see assets/data/iucn_meta.json). "
          "Do not take categories from this file; do not hand-edit.",
}

SOURCE = {
    "name": "AviList: The Global Avian Checklist",
    "version": "v2026",
    "url": SOURCE_URL,
    "file": SOURCE_FILE,
    "note": "# secrets:ok: 'file' 是 AviList v2026 官方表格的原始文件名(40 个字符), 不是密钥",
    "sha256": XLSX_SHA256,
    "license": "CC BY 4.0",
    "citation": "AviList Core Team. 2026. AviList: The Global Avian "
                "Checklist, v2026. https://doi.org/10.2173/avilist.v2026",
    "derived": "提取 species 行的 Cornell 物种代码 → BirdLife DataZone "
               "资料页编号 (=IUCN sis_taxon_id); 有改动 (仅为子集)。"
               "Derived subset: Cornell species code -> BirdLife DataZone "
               "factsheet number (= IUCN sis_taxon_id) from species rows.",
}

NEEDED_COLS = ("RANK", "SCIENTIFIC NAME", "SPECIES CODE CORNELL LAB",
               "BIRDLIFE DATAZONE URL")
URL_ID_RE = re.compile(r"/(\d+)\s*$")


# ------------------------------------------------------------ xlsx 解析


def col_of(ref: str) -> int:
    """'BC12' -> 列号 (0 起)。"""
    letters = re.match(r"[A-Z]+", ref).group(0)
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def shared_strings(z: zipfile.ZipFile) -> list[str]:
    """xl/sharedStrings.xml 全部共享串 (iterparse 逐条取, 控内存)。"""
    out: list[str] = []
    if "xl/sharedStrings.xml" not in z.namelist():
        return out
    with z.open("xl/sharedStrings.xml") as f:
        for _, el in ET.iterparse(f):
            if el.tag == "{%s}si" % NS["m"]:
                out.append("".join(t.text or ""
                                   for t in el.iter("{%s}t" % NS["m"])))
                el.clear()
    return out


def rows(z: zipfile.ZipFile, path: str, ss: list[str]):
    """逐 </row> 产出单元格列表; 无 r 属性的单元格按文件顺序追加。"""
    with z.open(path) as f:
        for _, el in ET.iterparse(f):
            if el.tag != "{%s}row" % NS["m"]:
                continue
            row: list[str] = []
            for c in el.findall("m:c", NS):
                ref = c.get("r") or ""
                t = c.get("t")
                v = c.find("m:v", NS)
                if t == "s" and v is not None:
                    val = ss[int(v.text)]
                elif t == "inlineStr":
                    val = "".join(x.text or ""
                                  for x in c.iter("{%s}t" % NS["m"]))
                else:
                    val = v.text if v is not None else ""
                idx = col_of(ref) if ref else len(row)
                while len(row) < idx:
                    row.append("")
                row.append(val)
            yield row
            el.clear()


def main_sheet_path(z: zipfile.ZipFile) -> str:
    """找 AviList 主表 (名字含 'AviList' 的第一张)。"""
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = {r.get("Id"): r.get("Target")
            for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    for s in wb.find("m:sheets", NS):
        name = s.get("name") or ""
        if "AviList" in name:
            target = rels.get(s.get("{%s}id" % NS["r"])) or ""
            if not target.lstrip("/").startswith("xl/"):
                target = "xl/" + target.lstrip("/")
            return target.lstrip("/")
    raise SystemExit("ERROR: no sheet named *AviList* in the workbook")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------ main


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("usage: python -I tools/build_avilist_crosswalk.py "
              "<AviList.xlsx> <out.json>")
        return 2
    xlsx_path, out_path = Path(args[0]), Path(args[1])
    if not xlsx_path.is_file():
        print(f"ERROR: file not found: {xlsx_path}")
        return 1

    digest = sha256_of(xlsx_path)
    if digest != XLSX_SHA256:
        print(f"ERROR: sha256 mismatch for {xlsx_path.name}: "
              f"got {digest}, expected {XLSX_SHA256}")
        return 1
    print(f"sha256 OK: {digest}")

    z = zipfile.ZipFile(xlsx_path)
    bad = z.testzip()
    if bad is not None:
        print(f"ERROR: corrupt zip member: {bad}")
        return 1
    sheet = main_sheet_path(z)
    ss = shared_strings(z)
    print(f"sheet: {sheet!r}, shared strings: {len(ss)}")

    it = rows(z, sheet, ss)
    header = next(it, None)
    if header is None:
        print("ERROR: empty sheet")
        return 1
    idx = {h.strip().upper(): i for i, h in enumerate(header)}
    missing = [c for c in NEEDED_COLS if c not in idx]
    if missing:
        print(f"ERROR: header lacks columns: {missing}")
        return 1

    def cell(row: list[str], name: str) -> str:
        i = idx[name]
        return (row[i] if i < len(row) else "").strip()

    species: dict[str, int] = {}
    stats = {"rows": 0, "species": 0, "kept": 0, "no_code": 0, "no_url": 0,
             "bad_url": 0}
    for row in it:
        stats["rows"] += 1
        if not any(x.strip() for x in row):
            continue
        if cell(row, "RANK").lower() != "species":
            continue
        stats["species"] += 1
        code = cell(row, "SPECIES CODE CORNELL LAB")
        url = cell(row, "BIRDLIFE DATAZONE URL")
        if not code:
            stats["no_code"] += 1
            continue
        if not url:
            stats["no_url"] += 1
            continue
        m = URL_ID_RE.search(url)
        if not m:
            stats["bad_url"] += 1
            continue
        sid = int(m.group(1))
        prev = species.get(code)
        if prev is not None and prev != sid:
            print(f"ERROR: duplicate Cornell code {code!r} with two ids: "
                  f"{prev} and {sid}")
            return 1
        species[code] = sid
        stats["kept"] += 1
    print(f"rows read: {stats['rows']}, species rows: {stats['species']}, "
          f"kept: {stats['kept']} (no code: {stats['no_code']}, "
          f"no url: {stats['no_url']}, bad url: {stats['bad_url']})")
    if not species:
        print("ERROR: nothing extracted")
        return 1

    # 序列化: 头部两块各占一行; species 一行一条, 控制文件体积 (<250 KB)
    lines = ["{",
             ' "_about": ' + json.dumps(ABOUT, ensure_ascii=False) + ",",
             ' "_source": ' + json.dumps(SOURCE, ensure_ascii=False) + ",",
             ' "species": {']
    items = sorted(species.items())
    for i, (code, sid) in enumerate(items):
        tail = "" if i + 1 == len(items) else ","
        lines.append(f'"{code}": {sid}{tail}')
    lines.append(" }")
    lines.append("}")
    text = "\n".join(lines) + "\n"
    out_path.write_bytes(text.encode("utf-8").replace(b"\n", b"\r\n"))
    size = out_path.stat().st_size
    print(f"wrote {out_path} ({len(species)} entries, {size} bytes)")
    if size > 250 * 1024:
        print(f"ERROR: output larger than 250 KB: {size}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
