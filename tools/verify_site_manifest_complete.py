# -*- coding: utf-8 -*-
"""verify_site_manifest_complete: 静态站同步清单完整性断言。

背景（真机反馈）：点「同步到云端（强制全量重传）…」后线上仍有图片 404。
force 只跳过云端 check-missing，实际上传哪些文件仍由
site_sync.referenced_site_files 产出的唯一引用集决定；清单本身漏了
HTML/JS 实际引用的档位时，强制重传也补不上。

本脚本用最小图库（公开照片 + 无公开照片鸟种的 D5 代表照 + 作品集封面）
真实 build_site，然后断言：
  [1] 无公开照片鸟种的代表照 best 只生成 256 档；life.html 等 HTML
      确实引用它，且它已进入 referenced_site_files（本次回归点）。
  [2] 扫描站点所有 HTML（含 CSS/JS/webmanifest）里的 images/*.webp
      字面引用集合 ⊆ referenced_site_files 清单；每个引用真实存在。
  [3] 清单内每个文件真实存在且 ≤ MAX_FILE_BYTES(25MiB)；build_manifest
      的键/哈希与清单一致；清单文件数 == build_site 自洽检查文件数。
  [4] 超限文件被 build_manifest 显式 SyncError 报错（点名该文件），
      不是静默跳过。
  [5] 清单引用的 256 / 公开照片 1920 缺失时显式报错（不静默漏传）。

全部使用系统临时目录并在结束时自动清理；不联网、不触碰用户图库。
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

FAILS: list[str] = []
IMG_REF_RE = re.compile(r"images/([A-Za-z0-9_.-]+\.webp)")
TEXT_SUFFIXES = (".html", ".css", ".js", ".webmanifest")


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        print(f"  ok  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name} {detail}")


def add_photo(lib, root: Path, bid: int, name: str, code: str,
              dt: str = "", rating: int = 0, pick: str = "",
              aesthetic: float = 6.0, size: tuple[int, int] = (160, 110)):
    """插入一张真实小图 + 记录（与 verify_static_site 夹具同口径）。"""
    from PIL import Image
    import app.media as media

    p = root / f"{name}.jpg"
    seed = hashlib.md5(name.encode("utf-8")).digest()
    w, h = size
    Image.new("RGB", (w, h), (seed[0], seed[1], seed[2])).save(p, quality=82)
    pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, w, h, bid)
    if dt:
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)", (pid, dt))
    lib.conn.execute(
        "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
        "VALUES(?,?,1,0.9,'detect')", (pid, code))
    lib.conn.execute("UPDATE photos SET rating=?, pick=? WHERE id=?",
                     (rating, pick, pid))
    lib.set_aesthetic(pid, aesthetic)
    return pid


def main() -> int:
    from app.db import Library
    from app.core import site_sync as ss
    from app.core.static_site import build_site

    with tempfile.TemporaryDirectory(prefix="bt-site-manifest-") as td:
        tmp = Path(td)
        lib_root = tmp / "lib"
        lib_root.mkdir()
        lib = Library(lib_root)
        lib.fill_species()
        lib.conn.execute(
            "INSERT INTO batches(mode,dest,region_id,count) "
            "VALUES('copy',?,'CN-AJ',7)", (str(lib_root / "src"),))
        bid = lib.conn.execute("SELECT id FROM batches LIMIT 1").fetchone()["id"]
        codes = [r["code"] for r in lib.conn.execute(
            "SELECT code FROM species ORDER BY code LIMIT 5").fetchall()]
        check("夹具: 至少 5 个鸟种", len(codes) == 5, str(codes))

        # 公开上站照片：p_pub 为最佳/hero/精选/月墙；p_pub3 无日期且只进
        # 鸟种照片墙(+作品集封面)；codes[1] 有日期照片与无日期照片各一。
        p_pub = add_photo(lib, lib_root, bid, "pub", codes[0],
                          "2026-07-05 08:00:00", 5, "", 8.0, (180, 120))
        p_pub3 = add_photo(lib, lib_root, bid, "pub3", codes[0],
                           "", 0, "", 4.0, (160, 110))
        p_pub2 = add_photo(lib, lib_root, bid, "pub2", codes[1],
                           "2026-08-10 09:00:00", 0, "", 6.0, (170, 115))
        p_nodate = add_photo(lib, lib_root, bid, "nodate", codes[1],
                             "", 0, "", 3.0, (150, 100))
        # 无公开照片鸟种：pending / 低星未标记 / 低星 keep → D5 代表照只出 256
        p_pend = add_photo(lib, lib_root, bid, "pend", codes[2],
                           "2026-07-06 10:00:00", 0, "pending", 5.0,
                           (140, 105))
        p_low = add_photo(lib, lib_root, bid, "low", codes[3],
                          "2026-07-07 11:00:00", 1, "", 5.0, (145, 108))
        p_klow = add_photo(lib, lib_root, bid, "klow", codes[4],
                           "2026-07-08 12:00:00", 1, "keep", 5.0, (155, 112))
        # 作品集：唯一成员 p_pub3（无日期/非 best），封面引用 640 档走
        # JS collection 页动态请求，验证清单按「实际存在档位」收录。
        cid = lib.collection_create("精选")
        lib.collection_set_photos(cid, [p_pub3])
        lib.conn.commit()

        dest = tmp / "site"
        ret = build_site(lib, dest)
        check("build_site 成功生成站点（自洽检查通过）",
              (dest / "gallery.json").is_file()
              and (dest / "life.html").is_file(),
              str(ret.get("dest")))

        g = json.loads((dest / "gallery.json").read_text(encoding="utf-8"))
        sp_by = {sp["code"]: sp for sp in g["species"]}
        rep_expected = {sp_by[c].get("best") for c in codes[2:]}
        check("夹具: 3 个无公开照片鸟种均有代表照",
              len(rep_expected) == 3 and "" not in rep_expected
              and None not in rep_expected, str(rep_expected))
        check("代表照不写 photos_by_h（仅缩略图用途）",
              all(h not in (g.get("photos_by_h") or {})
                  for h in rep_expected), str(rep_expected))
        img_dir = dest / "images"
        check("[1] 代表照只落 256 档",
              all((img_dir / f"{h}.256.webp").is_file() for h in rep_expected)
              and all(not (img_dir / f"{h}.{t}.webp").is_file()
                      for h in rep_expected for t in ("640", "1280", "1920")),
              str(sorted(rep_expected)))

        life_html = (dest / "life.html").read_text(encoding="utf-8")
        check("[1] life.html 实际引用代表照 256 缩略图",
              all(f"images/{h}.256.webp" in life_html
                  for h in rep_expected),
              str(sorted(rep_expected)))

        refs = ss.referenced_site_files(dest)
        check("referenced_site_files 返回非 None", refs is not None)
        refs = refs or set()
        check("[1] 代表照 256 已进入上传清单（回归修复点）",
              all(f"images/{h}.256.webp" in refs for h in rep_expected),
              f"missing={sorted(f'images/{h}.256.webp' for h in rep_expected if f'images/{h}.256.webp' not in refs)}")

        # [2] HTML/文本引用 vs 清单
        text_refs: dict[str, set[str]] = {}
        for p in sorted(dest.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in TEXT_SUFFIXES:
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
            for m in IMG_REF_RE.finditer(txt):
                rel = "images/" + m.group(1)
                text_refs.setdefault(rel, set()).add(
                    p.relative_to(dest).as_posix())
        html_refs = {r for r, files in text_refs.items()
                     if any(f.endswith(".html") for f in files)}
        missing_from_manifest = sorted(set(text_refs) - refs)
        check("[2] 所有文本 images/*.webp 引用 ⊆ 上传清单",
              not missing_from_manifest,
              str([(r, sorted(text_refs[r])) for r in missing_from_manifest[:8]]))
        check("[2] HTML 至少引用到图片（夹具非空）", bool(html_refs))
        check("[2] 引用文件全部真实落盘",
              all((dest / r).is_file() for r in text_refs),
              str([r for r in sorted(text_refs) if not (dest / r).is_file()][:8]))

        # [3] 清单内文件存在、大小、build_manifest 一致性
        bad_exist = [r for r in sorted(refs) if not (dest / r).is_file()]
        check("[3] 清单内每个文件都存在", not bad_exist, str(bad_exist[:8]))
        sizes = {r: (dest / r).stat().st_size for r in refs
                 if (dest / r).is_file()}
        over = [(r, n) for r, n in sizes.items() if n > ss.MAX_FILE_BYTES]
        check("[3] 清单内每个文件 ≤ MAX_FILE_BYTES(25MiB)",
              not over, str(over[:8]))
        check("[3] 清单内每个文件非空", all(n > 0 for n in sizes.values()),
              str([r for r, n in sizes.items() if n <= 0][:8]))

        manifest, files = ss.build_manifest(dest)
        check("[3] build_manifest 文件集 == referenced_site_files",
              {f["rel"] for f in files} == refs
              and set(manifest) == {"/" + r for r in refs},
              f"files={len(files)} refs={len(refs)} keys={len(manifest)}")
        hash_bad = [f["rel"] for f in files
                    if manifest.get("/" + f["rel"]) != ss.file_hash(dest / f["rel"])]
        check("[3] manifest 哈希 == blake3(base64+ext) 口径",
              not hash_bad, str(hash_bad[:8]))
        check("[3] 清单文件数 == build_site 自洽检查文件数",
              ret.get("manifest_count") == len(refs)
              and ret.get("files") == len(refs),
              f'manifest_count={ret.get("manifest_count")} '
              f'files={ret.get("files")} refs={len(refs)}')

        # [4] 超限文件必须显式报错，不能静默跳过
        big_dir = tmp / "site_big"
        shutil.copytree(dest, big_dir)
        victim = sorted(r for r in refs if r.startswith("images/"))[0]
        with open(big_dir / victim, "wb") as f:
            f.truncate(ss.MAX_FILE_BYTES + 1)
        try:
            ss.build_manifest(big_dir)
            check("[4] 超 25MiB 文件显式报错（非静默跳过）", False,
                  "build_manifest 未抛错")
        except ss.SyncError as e:
            msg = str(e)
            check("[4] 超 25MiB 文件显式报错（非静默跳过）",
                  victim in msg and "25" in msg, msg)
        check("[4] 超限站点清单仍可枚举（未提前静默截断）",
              victim in (ss.referenced_site_files(big_dir) or set()))

        # [5] 缺失档位显式报错：代表照 256 / 公开照片 1920
        miss_rep = tmp / "site_miss_rep"
        shutil.copytree(dest, miss_rep)
        h_rep = sorted(rep_expected)[0]
        (miss_rep / "images" / f"{h_rep}.256.webp").unlink()
        try:
            ss.referenced_site_files(miss_rep)
            check("[5] 代表照 256 缺失显式报错", False, "未抛错")
        except ss.SyncError as e:
            check("[5] 代表照 256 缺失显式报错",
                  f"images/{h_rep}.256.webp" in str(e), str(e))

        miss_xl = tmp / "site_miss_xl"
        shutil.copytree(dest, miss_xl)
        h_pub = sp_by[codes[0]]["best"]
        (miss_xl / "images" / f"{h_pub}.1920.webp").unlink()
        try:
            ss.referenced_site_files(miss_xl)
            check("[5] 公开照片 1920 缺失显式报错", False, "未抛错")
        except ss.SyncError as e:
            check("[5] 公开照片 1920 缺失显式报错",
                  f"images/{h_pub}.1920.webp" in str(e), str(e))

        lib.close()

    print()
    if FAILS:
        print(f"FAIL {len(FAILS)}: {FAILS}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
