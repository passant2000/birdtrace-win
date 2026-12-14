# -*- coding: utf-8 -*-
"""数据包构建工具(WP-G3): 生成内置清单 / 打远端更新包。

用法:
  # ① 生成内置清单(打包前由 packaging/make_release.py 自动执行, 随包分发):
  .venv/Scripts/python.exe -X utf8 tools/build_datapack.py --write-builtin
  #    [--version 2026-12-13(默认今天)] [--notes ""] [--out <目录>]
  #    默认写到 assets/data/data_manifest.json; --out 供测试指到临时目录

  # ② 打远端更新包(手动, 产物传到更新服务):
  #    tools/build_datapack.py --pack <版本标签> --notes "说明" --url <下载地址>
  #    只打白名单里相对内置清单(--src 目录下的 data_manifest.json)有变化的
  #    文件, 没有基线就全打; 输出 data/_datapack_out/birdtrace-data-<版本>.zip
  #    与 datapack-manifest.json(比内置清单多 url/sha256/size 三个字段,
  #    sha256/size 是 zip 本身的, 供 download_pack 校验)。

两种模式出包前都先跑 tools/verify_sp_regions.py 的结构检查(part1~part4:
资产结构/码合法有序/id_map一致/真实数据锚点, 纯离线不联网), 不通过就
不出包(退出码 2)。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import zipfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
sys.path.insert(0, str(PROJ / "tools"))

from app.core import data_pack   # noqa: E402  (白名单/格式常量单一来源)

ASSETS_DATA = PROJ / "assets" / "data"
OUT_DIR = PROJ / "data" / "_datapack_out"


def structure_check() -> bool:
    """sp_regions 结构检查(verify_sp_regions 的 part1~part4, 离线快速)。"""
    import verify_sp_regions as vsp
    labels = json.loads(
        (ASSETS_DATA / "labels.json").read_text(encoding="utf-8"))
    asset = vsp.part1_asset_structure()
    vsp.part2_codes_valid(asset, {l["code"] for l in labels})
    vsp.part3_id_map(asset)
    vsp.part4_anchors(asset)
    ok = not vsp.FAILED["v"]
    if not ok:
        print("sp_regions 结构检查未通过, 不出包")
    return ok


def build_files_list(src: Path) -> list[dict]:
    """扫描白名单文件(在 --src 目录里的), 逐个算 sha256/size。"""
    files = []
    for name in data_pack.WHITELIST:
        p = src / name
        if not p.exists():
            print(f"  白名单文件不在 {src.name}/, 跳过: {name}")
            continue
        raw = p.read_bytes()
        files.append({"path": name, "sha256": hashlib.sha256(raw).hexdigest(),
                      "size": len(raw)})
    return files


def write_builtin(version: str, notes: str, src: Path, out_dir: Path) -> Path:
    """生成内置清单 G3-1: format/data_version/built_at/notes/files。"""
    manifest = {
        "format": data_pack.PACK_FORMAT,
        "data_version": version,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "notes": notes,
        "files": build_files_list(src),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / data_pack.BUILTIN_MANIFEST
    dst.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")
    print(f"内置清单已生成: {dst} ({len(manifest['files'])} 个文件, "
          f"版本 {version})")
    return dst


def pack(version: str, notes: str, url: str, src: Path,
         out_dir: Path) -> tuple[Path, Path]:
    """打远端更新包: 只打相对基线(--src 的内置清单)有变化的文件。"""
    baseline = {f.get("path"): f for f in
                (data_pack.builtin_manifest(src).get("files") or [])}
    files = []
    for f in build_files_list(src):
        old = baseline.get(f["path"])
        if old and old.get("sha256") == f["sha256"]:
            continue                        # 与基线一致: 不打
        files.append(f)
    if not files:
        print("白名单文件与内置清单完全一致, 打一个空包(仅清单)")
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_name = f"birdtrace-data-{version}.zip"
    zpath = out_dir / zip_name
    if url.endswith("/"):
        # 目录式地址(含默认 DEFAULT_DATA_URL): 自动拼上 zip 文件名,
        # 清单里的 url 才是可直接下载的完整地址
        url = url.rstrip("/") + "/" + zip_name
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(src / f["path"], f["path"])   # 顶层平铺条目, 同名替换
    raw = zpath.read_bytes()
    manifest = {
        "format": data_pack.PACK_FORMAT,
        "data_version": version,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "notes": notes,
        "url": url,
        "sha256": hashlib.sha256(raw).hexdigest(),   # zip 本身(下载校验用)
        "size": len(raw),
        "files": files,
    }
    mpath = out_dir / data_pack.REMOTE_MANIFEST
    mpath.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")
    print(f"数据包已生成: {zpath} ({len(files)} 个文件, {len(raw)} 字节)")
    print(f"远端清单已生成: {mpath}")
    return zpath, mpath


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="数据包构建: --write-builtin 生成内置清单 / "
                    "--pack 打远端更新包")
    ap.add_argument("--write-builtin", action="store_true",
                    help="生成内置清单 data_manifest.json")
    ap.add_argument("--pack", metavar="版本标签",
                    help="打远端更新包, 如 2026-12-20-r2")
    ap.add_argument("--notes", default="", help="本版数据说明(检查更新弹窗展示)")
    ap.add_argument("--url", default=data_pack.DEFAULT_DATA_URL,
                    help="数据包下载地址(写进远端清单)")
    ap.add_argument("--version", default="",
                    help="内置清单版本(默认今天, YYYY-MM-DD)")
    ap.add_argument("--src", default="",
                    help="数据文件来源目录(默认 assets/data; 供测试指临时目录)")
    ap.add_argument("--out", default="",
                    help="输出目录(内置清单默认 assets/data, 更新包默认 "
                         "data/_datapack_out; 供测试指临时目录)")
    args = ap.parse_args(argv)
    if not args.write_builtin and not args.pack:
        ap.error("需要 --write-builtin 或 --pack <版本标签>")
    src = Path(args.src) if args.src else ASSETS_DATA
    if not structure_check():
        return 2
    if args.write_builtin:
        out = Path(args.out) if args.out else ASSETS_DATA
        write_builtin(args.version or time.strftime("%Y-%m-%d"),
                      args.notes, src, out)
    if args.pack:
        out = Path(args.out) if args.out else OUT_DIR
        pack(args.pack, args.notes, args.url, src, out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
