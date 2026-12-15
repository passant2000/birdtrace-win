# -*- coding: utf-8 -*-
"""发布目录 → portable zip(纯标准库, 公开发布用)。

约定(沿用 data/_zip_release.py, 去掉写死的版本号):
· zip 内只存文件(不收空目录), 一律挂在 <prefix>/ 顶层目录下;
· DEFLATE + ZIP64(支持 4GB 以上大文件), 压缩级别 --level(默认 6);
· 先写 <out>.part, testzip() 自校验通过后才改名为目标;
· 最后打印字节数与 sha256, 便于与发布说明里的校验值核对;
· 目标已存在时拒绝覆盖, 除非 --force。

用法:
  python tools/zip_release.py --src releases/BirdTrace-x.y.z \
      --out releases/public/BirdTrace-x.y.z-portable-win64.zip \
      [--prefix BirdTrace-x.y.z] [--level 6] [--force]
--prefix 缺省 = zip 文件名去掉 -portable-win64.zip 后缀(再兜底去掉 .zip)。
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import time
import zipfile
from pathlib import Path

SUFFIX_PORTABLE = "-portable-win64.zip"


def default_prefix(out: Path) -> str:
    """zip 文件名 → zip 内顶层目录名: 去掉 -portable-win64.zip 后缀。"""
    name = out.name
    if name.endswith(SUFFIX_PORTABLE):
        return name[:-len(SUFFIX_PORTABLE)]
    return name[:-4] if name.endswith(".zip") else name


def sha256_of(p: Path) -> str:
    """流式 sha256(发布包 700MB+, 不整读进内存)。"""
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="发布目录压成 portable zip(只存文件, 挂 <prefix>/ 下, DEFLATE+ZIP64)")
    ap.add_argument("--src", required=True, help="发布目录(发布包根)")
    ap.add_argument("--out", required=True, help="目标 zip 路径")
    ap.add_argument("--prefix", default=None,
                    help="zip 内顶层目录名(缺省=zip 文件名去掉 -portable-win64.zip)")
    ap.add_argument("--level", type=int, default=6,
                    help="DEFLATE 压缩级别 0-9(默认 6)")
    ap.add_argument("--force", action="store_true",
                    help="目标已存在时允许覆盖(默认拒绝)")
    args = ap.parse_args(argv)

    src = Path(args.src)
    out = Path(args.out)
    if not src.is_dir():
        print(f"发布目录不存在: {src}")
        return 2
    if out.exists() and not args.force:
        print(f"目标已存在, 不覆盖(如需覆盖加 --force): {out}")
        return 2
    files = sorted(p for p in src.rglob("*") if p.is_file())
    if not files:
        print(f"发布目录里没有文件: {src}")
        return 2
    prefix = args.prefix if args.prefix else default_prefix(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".part")

    t0 = time.time()
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED,
                         compresslevel=args.level, allowZip64=True) as z:
        z.writestr(zipfile.ZipInfo(prefix + "/"), b"")
        for p in files:
            z.write(p, prefix + "/" + p.relative_to(src).as_posix())
    with zipfile.ZipFile(tmp) as z:
        bad = z.testzip()
        n_entries = len(z.namelist())
    if bad is not None:
        print(f"testzip 校验失败(坏条目: {bad}), 保留临时文件 {tmp}")
        return 1
    tmp.replace(out)
    print(f"zip: {out.name} | entries: {n_entries} | bytes: {out.stat().st_size} "
          f"| sha256: {sha256_of(out)} | sec: {round(time.time() - t0, 1)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
