# -*- coding: utf-8 -*-
"""zip_release 压包工具自检(纯标准库, 无 Qt, 不写仓库内任何文件):

临时目录里造 3 个小文件 + 一层子目录 → 调 tools/zip_release.py 压缩 → 校验:
[1] 正常压缩: 顶层目录名 = --prefix 缺省推导(去掉 -portable-win64.zip);
[2] 条目集合 = 顶层目录 + 4 个文件路径(子目录里的文件带相对路径, 无空目录条目),
    testzip() 通过, 抽查条目内容与源文件逐字节一致;
[3] sha256 稳定: 同内容压两次 → 工具打印的校验值一致且与本地计算一致;
[4] --prefix 显式指定 → 顶层目录名用指定值;
[5] 目标已存在且无 --force → 非零退出且原文件不动; --force → 覆盖成功。
用法: python tools/verify_zip_release.py
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def run_zip(args: list[str]):
    """跑 tools/zip_release.py(子进程, UTF-8 输出)。"""
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(PROJ / "tools" / "zip_release.py")] + args,
        capture_output=True, text=True, encoding="utf-8", errors="replace")


def sha256_of(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    print("[1] 正常压缩与 --prefix 缺省推导")
    with tempfile.TemporaryDirectory(prefix="bt_verify_zip_") as td:
        root = Path(td)
        src = root / "BirdTrace-9.9.9-test0"
        (src / "sub").mkdir(parents=True)
        (src / "使用说明.txt").write_bytes("鸟迹 BirdTrace · 使用说明\n".encode("utf-8"))
        (src / "birdtrace.exe").write_bytes(b"MZ" + bytes(100))
        (src / "data_manifest.json").write_bytes(b'{"files": []}')
        (src / "sub" / "labels.json").write_bytes('{"0": "mallar3"}'.encode("utf-8"))
        out = root / "BirdTrace-9.9.9-test0-portable-win64.zip"

        r = run_zip(["--src", str(src), "--out", str(out)])
        check(r.returncode == 0, f"zip_release 退出码 0(实际 {r.returncode}){'' if r.returncode == 0 else ': ' + (r.stderr or r.stdout).strip()}")
        check(out.is_file(), "目标 zip 已生成")
        prefix = "BirdTrace-9.9.9-test0"
        expect = {prefix + "/", prefix + "/使用说明.txt", prefix + "/birdtrace.exe",
                  prefix + "/data_manifest.json", prefix + "/sub/labels.json"}
        with zipfile.ZipFile(out) as z:
            names = set(z.namelist())
            top = sorted(n for n in names if "/" not in n.rstrip("/"))
            bad = z.testzip()
            got_txt = z.read(prefix + "/使用说明.txt")
            got_lab = z.read(prefix + "/sub/labels.json")
        check(names == expect, f"条目集合 = 顶层目录 + 4 个文件(实际 {len(names)} 条)")
        check(top == [prefix + "/"], f"顶层目录名 = 缺省推导 {prefix}/")
        check(bad is None, "testzip() 通过")
        check(got_txt == (src / "使用说明.txt").read_bytes()
              and got_lab == (src / "sub" / "labels.json").read_bytes(),
              "条目内容与源文件逐字节一致(含子目录与中文名)")

        print("[2] sha256 稳定(同内容压两次)")
        h1 = sha256_of(out)
        m = [ln for ln in r.stdout.splitlines() if "sha256" in ln]
        printed = m[-1].split("sha256: ", 1)[1].split(" ", 1)[0] if m else ""
        out2 = root / "again" / "BirdTrace-9.9.9-test0-portable-win64.zip"
        r2 = run_zip(["--src", str(src), "--out", str(out2)])
        check(r2.returncode == 0 and out2.is_file(), "第二次压缩成功(输出到另一路径)")
        check(bool(printed) and printed == h1,
              f"工具打印的 sha256 与本地计算一致({printed[:12]}…)")
        check(sha256_of(out2) == h1, "两次压缩的 zip sha256 一致(确定性输出)")

        print("[3] --prefix 显式指定")
        out3 = root / "custom.zip"
        r3 = run_zip(["--src", str(src), "--out", str(out3), "--prefix", "MyPkg-1.0"])
        with zipfile.ZipFile(out3) as z:
            names3 = set(z.namelist())
        check(r3.returncode == 0 and names3 == {n.replace(prefix, "MyPkg-1.0", 1) for n in expect},
              "顶层目录名 = 指定的 MyPkg-1.0, 条目结构不变")

        print("[4] 目标已存在: 拒绝覆盖 / --force 覆盖")
        r4 = run_zip(["--src", str(src), "--out", str(out)])
        check(r4.returncode != 0, f"目标已存在且无 --force → 非零退出(实际 {r4.returncode})")
        check(sha256_of(out) == h1, "拒绝覆盖时原 zip 未被改动")
        r5 = run_zip(["--src", str(src), "--out", str(out), "--force"])
        check(r5.returncode == 0 and sha256_of(out) == h1, "--force 覆盖成功且内容一致")

        print("[5] 异常输入")
        r6 = run_zip(["--src", str(root / "no_such_dir"), "--out", str(root / "x.zip")])
        check(r6.returncode != 0, "源目录不存在 → 非零退出")
        check(not (root / "x.zip").exists(), "源目录不存在时不产生目标文件")

    print()
    print("FAILED" if FAILED["v"] else "ALL PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
