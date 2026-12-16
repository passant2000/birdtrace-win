# -*- coding: utf-8 -*-
"""BT-PKG-VERIFY-002 占位模型冒烟（CI 友好，不依赖真实模型/Qt/真机图库）。

本脚本只证明「占位模型 + 合成最小资产」的干净解压与后端链路不崩，**不代表
真实模型识别/评分或冻结 exe GUI 验收通过**；真实模型与冻结包验收由
verify_b6_zip_e2e.py 在验收机执行并另行报告。

覆盖：
  解压干净 zip → 运行时资源清单（占位模式通过/真实模式拒绝）→
  首启建库 → 导入合成 JPEG → 缩略图 → 占位识别（stub，不加载 ONNX）→
  备份 → 关闭 → 重开/升级冒烟（Library 迁移幂等 + 数据仍在）
用法：python tools/verify_b6_placeholder_smoke.py [--child-phase ...]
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
import zipfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
sys.path.insert(0, str(PROJ / "tools"))
sys.path.insert(0, str(PROJ / "packaging"))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'PASS' if cond else 'FAIL'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def _copy_templates(dst_root: Path):
    src = PROJ / "assets" / "templates" / "site"
    dst = dst_root / "assets" / "templates" / "site"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst, dirs_exist_ok=True)


def build_placeholder_bundle(root: Path):
    """构造符合 runtime_resources.json 的占位包目录（含小占位模型）。"""
    import runtime_manifest as rm
    from PIL import Image
    man = rm.load_runtime_manifest()
    # app 源码副本（干净解压环境用）
    shutil.copytree(PROJ / "app", root / "app",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    _copy_templates(root)
    for ent in man.get("models") or []:
        p = root / ent["path"]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"PLACEHOLDER-NOT-REAL-ONNX" + p.name.encode("utf-8"))
    marker = {
        "placeholder": True,
        "note": "synthetic placeholder model files for CI smoke; NOT real "
                "model weights and NOT a real-model acceptance result",
        "files": [e["path"] for e in man.get("models") or []],
    }
    (root / "assets" / "models" / "_placeholder_models.json").write_text(
        json.dumps(marker, ensure_ascii=False, indent=1), encoding="utf-8")
    for rel in man.get("data") or []:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if rel.endswith("labels.json"):
            p.write_text(json.dumps([{"code": "phs001"}]), encoding="utf-8")
        elif rel.endswith("species_catalog.json"):
            p.write_text(json.dumps([{
                "code": "phs001", "cn": "占位鸟", "en": "Placeholder Bird",
                "sci": "Placeholderus avis", "order": [None, ""],
                "family": [None, ""], "genus": [None, ""],
            }], ensure_ascii=False), encoding="utf-8")
        elif rel.endswith("data_manifest.json"):
            p.write_text(json.dumps({
                "format": "birdtrace-data", "data_version": "placeholder",
                "built_at": "2026-12-16T00:00:00", "notes": "placeholder",
                "files": [],
            }, ensure_ascii=False), encoding="utf-8")
        elif rel.endswith(("help_guide.txt", "help_guide_en.txt")):
            src = PROJ / rel
            if src.is_file():
                shutil.copy2(src, p)
            else:
                p.write_text("placeholder help\n", encoding="utf-8")
        else:
            p.write_bytes(b"placeholder-data")
    for rel in man.get("maps") or []:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("// placeholder map resource\n", encoding="utf-8")
    for rel in man.get("brand") or []:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (64, 64), (20, 80, 60, 255)).save(p)
    for rel in man.get("docs") or []:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        src = PROJ / "packaging" / Path(rel).name
        if src.is_file():
            shutil.copy2(src, p)
        else:
            p.write_text("placeholder doc\n", encoding="utf-8")
    for rel in man.get("root_files") or []:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        src = PROJ / ("LICENSE" if rel == "LICENSE.txt" else rel)
        if src.is_file():
            shutil.copy2(src, p)
        else:
            p.write_text("placeholder root file\n", encoding="utf-8")
    lic = man.get("licenses") or {}
    for rel in lic.get("required_files") or []:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("placeholder license\n", encoding="utf-8")
    for i in range(int(lic.get("min_dependency_dirs") or 0)):
        d = root / "licenses" / f"placeholder{i}-1.0"
        d.mkdir(parents=True, exist_ok=True)
        (d / "LICENSE").write_text("placeholder license\n", encoding="utf-8")
    (root / "licenses" / "rawpy-0.27.1").mkdir(parents=True, exist_ok=True)
    (root / "licenses" / "rawpy-0.27.1" / "LICENSE.LibRaw").write_text(
        "placeholder license\n", encoding="utf-8")
    (root / "licenses" / "numpy-2.5.4" / "licenses").mkdir(
        parents=True, exist_ok=True)
    (root / "licenses" / "numpy-2.5.4" / "licenses" / "LICENSE.txt").write_text(
        "placeholder license\n", encoding="utf-8")
    return root


def zip_bundle(bundle_dir: Path, zip_path: Path, top_name: str):
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(bundle_dir.rglob("*")):
            if p.is_file():
                rel = p.relative_to(bundle_dir).as_posix()
                z.write(p, f"{top_name}/{rel}")
    return zip_path


def child_phase(args) -> int:
    """在干净解压目录内执行后端全链路（占位识别为显式 stub）。"""
    import app.db as app_db
    from app.db import Library
    import app.media as media
    from PIL import Image

    bundle = Path(args.child_phase).resolve()
    lib_dir = Path(args.lib_dir).resolve()
    work = Path(args.work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    app_db.ASSETS = bundle / "assets"
    checks: dict[str, bool] = {}
    info: dict = {"note": "placeholder recognition is a stub; no ONNX inference"}
    lib = Library(lib_dir)
    checks["first_start_db"] = (lib_dir / "catalog.db").is_file()
    img = work / "synthetic.jpg"
    Image.new("RGB", (120, 80), (40, 100, 160)).save(img, "JPEG", quality=85)
    lib.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) VALUES('copy',?,"
        "'GLOBAL',1)", (str(work),))
    bid = lib.conn.execute("SELECT id FROM batches LIMIT 1").fetchone()["id"]
    h = media.file_hash(img)
    with Image.open(img) as im:
        w, hgt = im.size
    pid = lib.add_photo(str(img), h, img.stat().st_size, img.stat().st_mtime,
                        w, hgt, bid)
    lib.conn.commit()
    checks["import_photo"] = pid > 0 and lib.photo_count() == 1
    tp = media.ensure_thumbnail(lib.root, img, h, 256)
    ok_thumb = bool(tp and Path(tp).is_file())
    if ok_thumb:
        with Image.open(tp) as th:
            th.load()
    checks["thumbnail"] = ok_thumb
    # 占位识别 stub（不加载 ONNX；只验证 DB/记录链路，不冒充真实模型）
    lib.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en,sci) VALUES(?,?,?,?)",
        ("phs001", "占位鸟", "Placeholder Bird", "Placeholderus avis"))
    lib.add_records(pid, [{"species_code": "phs001", "confidence": 0.99,
                           "source": "placeholder_stub"}])
    rec = lib.conn.execute(
        "SELECT species_code, source FROM records WHERE photo_id=?",
        (pid,)).fetchone()
    checks["placeholder_recognition_stub"] = bool(
        rec and rec["species_code"] == "phs001"
        and rec["source"] == "placeholder_stub")
    bak = lib.maybe_backup(force=True)
    ok_bak = bool(bak and Path(bak).is_file())
    if ok_bak:
        con = sqlite3.connect(str(bak))
        try:
            qc = [r[0] for r in con.execute("PRAGMA quick_check").fetchall()]
        finally:
            con.close()
        ok_bak = qc == ["ok"]
    checks["backup"] = ok_bak
    try:
        lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except Exception:
        pass
    lib.conn.close()
    checks["close"] = True
    # 重开/升级冒烟：Library 迁移幂等 + 数据/缩略图/备份仍在
    lib2 = Library(lib_dir)
    checks["upgrade_reopen"] = (
        lib2.photo_count() == 1
        and lib2.conn.execute(
            "SELECT COUNT(*) FROM records WHERE source='placeholder_stub'"
        ).fetchone()[0] == 1
        and ok_thumb and Path(tp).is_file()
        and ok_bak and Path(bak).is_file())
    lib2.set_setting("simulated_upgrade", "2")
    lib2.conn.commit()
    lib2.conn.close()
    checks["upgrade_setting"] = True
    info["checks"] = checks
    info["ok"] = all(checks.values())
    Path(args.out_json).write_text(
        json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False))
    return 0 if info["ok"] else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--child-phase", default="")
    ap.add_argument("--lib-dir", default="")
    ap.add_argument("--work-dir", default="")
    ap.add_argument("--out-json", default="")
    args = ap.parse_args(argv)
    if args.child_phase:
        return child_phase(args)

    from verify_b6_zip_e2e import extract_zip_clean, find_package_root
    import runtime_manifest as rm
    td = Path(tempfile.mkdtemp(prefix="bt_b6_placeholder_"))
    try:
        print("[1] 构造占位模型合成包并打成 zip")
        bundle_src = build_placeholder_bundle(td / "bundle_src")
        # 把本脚本拷进包内 tools/，子进程从干净解压目录运行
        (bundle_src / "tools").mkdir()
        shutil.copy2(Path(__file__), bundle_src / "tools" /
                     "verify_b6_placeholder_smoke.py")
        zp = zip_bundle(bundle_src, td / "BirdTrace-placeholder.zip",
                        "BirdTrace-placeholder")
        print("[2] 干净临时目录解压")
        extracted = extract_zip_clean(zp, td / "clean_env")
        pkg = find_package_root(extracted)
        check((pkg / "app" / "main.py").is_file(), "干净解压包含 app 源码")
        # zip 路径穿越拒收（安全）
        bad_zip = td / "bad.zip"
        with zipfile.ZipFile(bad_zip, "w") as z:
            z.writestr("../escape.txt", b"evil")
        try:
            extract_zip_clean(bad_zip, td / "bad_out")
            check(False, "路径穿越 zip 应被拒绝")
        except ValueError:
            check(True, "路径穿越 zip 条目被拒绝")
        print("[3] 完整运行时资源清单：占位模式通过 / 真实模式拒绝")
        rr_p = rm.check_runtime_resources(pkg, placeholder_models=True)
        check(rr_p["ok"] and rr_p["model_mode"] == "placeholder",
              f"占位资源清单通过({rr_p['missing']} {rr_p['license_issues']})")
        rr_r = rm.check_runtime_resources(pkg, placeholder_models=False)
        check(not rr_r["ok"] and rr_r["model_mode"] == "real"
              and any(x["kind"] == "placeholder_marker_present"
                      for x in rr_r["unexpected"]),
              "真实模型模式拒绝占位标记/小文件")
        print("[4] 干净解压目录内运行后端全链路（占位识别=stub）")
        lib_dir = td / "lib"
        work_dir = td / "work"
        out_json = td / "child.json"
        script_in_pkg = pkg / "tools" / "verify_b6_placeholder_smoke.py"
        env = {k: v for k, v in os.environ.items()
               if k not in ("PYTHONPATH", "PYTHONHOME")}
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", str(script_in_pkg),
             "--child-phase", str(pkg), "--lib-dir", str(lib_dir),
             "--work-dir", str(work_dir), "--out-json", str(out_json)],
            cwd=str(pkg), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=180)
        check(proc.returncode == 0,
              f"子进程全链路退出码 0(rc={proc.returncode})")
        if proc.returncode != 0:
            print(proc.stdout[-2000:])
            print(proc.stderr[-2000:])
        if out_json.is_file():
            info = json.loads(out_json.read_text(encoding="utf-8"))
            for k, v in (info.get("checks") or {}).items():
                check(bool(v), f"链路步骤：{k}")
            check(info.get("ok") is True, "占位冒烟全链路 ok")
        else:
            check(False, "子进程未生成结果 JSON")
        print("[5] verify_b6_zip_e2e CLI（无 exe 合成包：资源校验 + 明确 SKIP-EXE）")
        e2e = subprocess.run(
            [sys.executable, "-X", "utf8",
             str(PROJ / "tools" / "verify_b6_zip_e2e.py"),
             "--dist", str(pkg), "--placeholder-models"],
            cwd=str(PROJ), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=120)
        check(e2e.returncode == 0
              and "运行时资源清单完整" in e2e.stdout
              and "[SKIP-EXE]" in e2e.stdout,
              f"e2e 脚本接受占位合成 dist 并明确标注 exe 未验证"
              f"(rc={e2e.returncode})")
        print()
        print("NOTE: 本冒烟仅覆盖占位模型/合成数据/后端链路；真实模型识别与"
              "评分、冻结 exe GUI 启动、真实 Windows 便携包验收未在此验证。")
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print()
    print("FAILED" if FAILED["v"] else "ALL PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
