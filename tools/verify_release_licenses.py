# -*- coding: utf-8 -*-
"""随包第三方许可文本收集验证(2026-12-14, 纯标准库, 无 Qt, 无构建):

  [1] 导入 make_release 不触发构建(main 仅 __main__ 执行), 收集函数可导入
  [2] 真实 venv site_packages: requirements.txt 依赖 + PyInstaller 被收集,
      numpy / rawpy / PyInstaller 三个必须都在, 依赖子目录 >= 8
  [3] 目录结构: licenses/<发行版名小写>-<版本>/ 保持 dist-info 相对结构
      (rawpy 子目录含 LICENSE.LibRaw; numpy 子目录 licenses/LICENSE.txt);
      每个发行版目录至少 1 个许可文件
  [4] 容错: 不存在的 site_packages 路径 → 返回 [] 不抛异常;
      requirements 里的未知依赖名 → 打印提示跳过, 不抛异常
  [5] 幂等: 同一 out_dir 重复调用, 结果一致、目录数不变

全程只在临时目录写文件, 不碰真实 dist 与照片库。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_release_licenses.py
"""
from __future__ import annotations

import shutil
import sys
import sysconfig
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
sys.path.insert(0, str(PROJ / "packaging"))

OK = {"n": 0}
FAILED = {"v": False}


def check(cond, msg):
    print(f"[{'PASS' if cond else 'FAIL'}] {msg}", flush=True)
    OK["n"] += bool(cond)
    FAILED["v"] |= not cond


def count_dirs(out: Path) -> int:
    return sum(1 for p in out.iterdir() if p.is_dir()) if out.is_dir() else 0


def main() -> int:
    # ---- [1] 导入不触发构建 ----
    print("[1] 导入 make_release")
    import make_release as mr
    check(callable(mr.collect_dependency_licenses),
          "collect_dependency_licenses 可导入(导入过程无构建副作用)")

    site = Path(sysconfig.get_paths()["purelib"])
    with tempfile.TemporaryDirectory(prefix="bt_lic_") as td:
        out = Path(td) / "licenses"

        # ---- [2] 真实 site_packages: 依赖被收集 ----
        print("[2] 真实 site_packages 收集")
        got = mr.collect_dependency_licenses(site, out)
        lower = [n.lower() for n in got]
        for must in ("numpy", "rawpy", "pyinstaller"):
            check(must in lower, f"{must} 被收集到")
        check(len(got) >= 8, f"依赖子目录 >= 8(实际收集 {len(got)} 个)")
        check("onnxruntime-directml" in [n.lower() for n in
              mr.dependency_names()],
              "requirements 里的 onnxruntime-directml 在依赖清单中"
              "(本机无许可文件时只打印跳过, 不失败)")

        # ---- [3] 目录结构与相对结构 ----
        print("[3] 目录结构")
        bad_names = [p.name for p in out.iterdir() if p.is_dir()
                     and "-" not in p.name]
        check(not bad_names, f"子目录名均为 <名小写>-<版本>({bad_names[:3]})")
        empty = [p.name for p in out.iterdir() if p.is_dir()
                 and not any(p.rglob("*"))]
        check(not empty, f"每个发行版目录非空({empty[:3]})")
        libraw = list(out.glob("rawpy-*/**/LICENSE.LibRaw"))
        check(bool(libraw), f"rawpy 子目录含 LICENSE.LibRaw({libraw[:1]})")
        np_lic = list(out.glob("numpy-*/licenses/LICENSE.txt"))
        check(bool(np_lic), f"numpy 保持 dist-info 相对结构({np_lic[:1]})")

        # ---- [4] 容错 ----
        print("[4] 容错")
        empty_out = Path(td) / "out_empty"
        empty_out.mkdir()
        try:
            got2 = mr.collect_dependency_licenses(Path(td) / "no_such_sp",
                                                  empty_out)
            check(got2 == [], "不存在的 site_packages → 返回 [] 不抛异常")
        except Exception as e:
            check(False, f"不存在的 site_packages 抛了异常: {e!r}")
        saved_reqs = mr.REQS_FILE
        try:
            fake_reqs = Path(td) / "requirements.txt"
            fake_reqs.write_text(
                "numpy>=1.0\nrawpy\nPyInstaller\nnot-a-real-package-xyz\n",
                encoding="utf-8")
            mr.REQS_FILE = fake_reqs
            out2 = Path(td) / "out_fake"
            out2.mkdir()
            try:
                got3 = mr.collect_dependency_licenses(site, out2)
                l3 = [n.lower() for n in got3]
                check({"numpy", "rawpy", "pyinstaller"} <= set(l3)
                      and "not-a-real-package-xyz" not in l3,
                      "未知依赖名被跳过, 其余照常收集")
            except Exception as e:
                check(False, f"未知依赖名导致异常: {e!r}")
        finally:
            mr.REQS_FILE = saved_reqs

        # ---- [5] 幂等 ----
        print("[5] 幂等")
        n_dirs_before = count_dirs(out)
        got_again = mr.collect_dependency_licenses(site, out)
        check([n.lower() for n in got_again] == lower,
              "重复调用返回列表一致")
        check(count_dirs(out) == n_dirs_before,
              f"重复调用目录数不变({n_dirs_before})")

    if FAILED["v"]:
        print("FAILED")
        return 1
    print(f"===== PASS={OK['n']} =====")
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
