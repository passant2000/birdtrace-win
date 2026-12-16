# -*- coding: utf-8 -*-
"""BT-PKG-VERIFY-002：干净环境解压 + 冻结包启动端到端验证脚本。

分层：
  - 干净临时目录解压发布 zip / 复制 dist；
  - 按 packaging/runtime_resources.json 校验完整运行时资源（真实/占位模型
    模式严格区分：--placeholder-models 不会宣称真实模型验收通过）；
  - 若含 鸟迹BirdTrace.exe：在干净环境用独立 --library 首次启动，观察
    进程存活 + 建库（catalog.db）+ quick_check，然后优雅关闭/必要时终止，
    再次启动做重开/升级冒烟；
  - 真实模型识别/评分与真机 GUI 验收需在验收机单独执行并另行报告。
用法（真实发布包）：
  python tools/verify_b6_zip_e2e.py --zip releases/BirdTrace-...-win64.zip
  python tools/verify_b6_zip_e2e.py --dist packaging/dist/birdtrace --placeholder-models
  （--dist 传入源码/合成占位包且无 exe 时只做解压+资源清单检查，明确打印
    [SKIP-EXE] 不作为冻结包启动通过。）
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ / "packaging"))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'PASS' if cond else 'FAIL'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def extract_zip_clean(zip_path: Path, dest_parent: Path) -> Path:
    """安全解压到全新临时目录；拒绝路径穿越/绝对路径条目。"""
    zp = Path(zip_path)
    if not zp.is_file():
        raise FileNotFoundError(str(zp))
    out = Path(dest_parent)
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zp) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or (len(name) >= 2 and name[1] == ":"):
                raise ValueError(f"unsafe zip entry: {info.filename}")
            parts = name.split("/")
            if any(p == ".." for p in parts):
                raise ValueError(f"unsafe zip entry: {info.filename}")
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError(f"symlink zip entry: {info.filename}")
            target = (out / name).resolve()
            if not str(target).startswith(str(out.resolve())):
                raise ValueError(f"zip path escape: {info.filename}")
            if name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
    return out


def find_package_root(extracted: Path) -> Path:
    """定位包含 assets/ 的包根（zip 可能带顶层目录）。"""
    if (extracted / "assets").is_dir():
        return extracted
    cands = [p for p in extracted.iterdir() if p.is_dir()
             and (p / "assets").is_dir()]
    if len(cands) == 1:
        return cands[0]
    exes = list(extracted.rglob("*.exe"))
    for e in exes:
        if (e.parent / "assets").is_dir():
            return e.parent
    return extracted


def quick_check_db(db_path: Path) -> tuple[bool, str]:
    try:
        con = sqlite3.connect(f"file:{str(db_path).replace(chr(92), '/')}"
                              "?mode=ro", uri=True, timeout=10)
        try:
            rows = [r[0] for r in con.execute("PRAGMA quick_check").fetchall()]
        finally:
            con.close()
        return rows == ["ok"], str(rows[:3])
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def launch_frozen(exe: Path, pkg_root: Path, lib_dir: Path,
                  timeout: float = 90.0) -> dict:
    """在干净目录启动冻结 exe，等待首启建库并关闭；返回结果 dict。"""
    lib_dir.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTHONPATH", "PYTHONHOME")}
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(
        [str(exe), "--library", str(lib_dir)], cwd=str(pkg_root), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace")
    t0 = time.time()
    db = lib_dir / "catalog.db"
    early_rc = None
    while time.time() - t0 < timeout:
        rc = proc.poll()
        if rc is not None:
            early_rc = rc
            break
        if db.is_file() and db.stat().st_size > 0:
            break
        time.sleep(0.25)
    # 给窗口/启动保护一点时间，再优雅关闭（Windows taskkill 无 /F 发 WM_CLOSE）
    time.sleep(1.0)
    graceful = False
    if proc.poll() is None:
        if sys.platform == "win32":
            try:
                subprocess.run(["taskkill", "/PID", str(proc.pid)],
                               capture_output=True, timeout=15)
                graceful = True
            except Exception:
                graceful = False
        try:
            proc.wait(timeout=12)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
    out = (proc.stdout.read() if proc.stdout else "")
    ok_db = db.is_file()
    qc_ok, qc_detail = quick_check_db(db) if ok_db else (False, "no db")
    return {
        "exe": str(exe),
        "early_exit": early_rc,
        "db_created": ok_db,
        "quick_check_ok": qc_ok,
        "quick_check_detail": qc_detail,
        "graceful_close_attempted": graceful,
        "stdout_tail": out[-1500:],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", default="", help="发布 zip 路径")
    ap.add_argument("--dist", default="", help="已构建 dist 目录")
    ap.add_argument("--placeholder-models", action="store_true",
                    help="占位模型模式（不代表真实模型验收通过）")
    ap.add_argument("--timeout", type=float, default=90.0)
    ap.add_argument("--json-out", default="")
    args = ap.parse_args(argv)
    if not args.zip and not args.dist:
        ap.error("需要 --zip 或 --dist")
    import runtime_manifest as rm
    work = Path(tempfile.mkdtemp(prefix="bt_b6_e2e_"))
    result: dict = {"mode": "placeholder" if args.placeholder_models
                    else "real"}
    try:
        if args.zip:
            extracted = extract_zip_clean(Path(args.zip), work / "extract")
            pkg = find_package_root(extracted)
            result["source"] = str(Path(args.zip).resolve())
        else:
            src = Path(args.dist)
            dst = work / "extract" / src.name
            shutil.copytree(src, dst, dirs_exist_ok=True)
            pkg = find_package_root(dst)
            result["source"] = str(src.resolve())
        result["package_root"] = str(pkg)
        print("[1] 运行时资源清单校验")
        rr = rm.check_runtime_resources(
            pkg, placeholder_models=args.placeholder_models)
        result["resources"] = rr
        check(rr["ok"], f"运行时资源清单完整（模式={rr['model_mode']}）")
        if not args.placeholder_models:
            # 真实模式强制检查所有模型达到真实最小大小
            check(not rr["too_small"], "真实模型大小达标")
        else:
            print("  [INFO] 占位模型模式：仅验证资源与启动链路，不代表真实模型验收")
        print("[2] 冻结包首次启动/建库/关闭/重开")
        exe = pkg / "鸟迹BirdTrace.exe"
        if exe.is_file():
            lib_dir = work / "lib"
            r1 = launch_frozen(exe, pkg, lib_dir, timeout=args.timeout)
            result["first_launch"] = r1
            check(r1["early_exit"] is None,
                  f"首次启动未提前退出(rc={r1['early_exit']})")
            check(r1["db_created"], "首次启动创建 catalog.db")
            check(r1["quick_check_ok"],
                  f"首启数据库 quick_check 通过({r1['quick_check_detail']})")
            r2 = launch_frozen(exe, pkg, lib_dir, timeout=args.timeout)
            result["second_launch"] = r2
            check(r2["early_exit"] is None,
                  f"再次启动(升级/重开)未提前退出(rc={r2['early_exit']})")
            check(r2["db_created"] and r2["quick_check_ok"],
                  "重开后数据库仍可打开且 quick_check 通过")
        else:
            result["frozen_exe"] = False
            print("  [SKIP-EXE] 未找到 鸟迹BirdTrace.exe（源码/合成包），"
                  "冻结包启动端到端未验证")
        result["ok"] = not FAILED["v"]
        if args.json_out:
            Path(args.json_out).write_text(
                json.dumps(result, ensure_ascii=False, indent=1),
                encoding="utf-8")
        print()
        print("FAILED" if FAILED["v"] else "ALL PASS")
        if not exe.is_file():
            print("NOTE: 冻结 exe 启动未验证；真实模型识别/评分未验证")
        return 1 if FAILED["v"] else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
