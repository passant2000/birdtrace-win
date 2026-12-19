# -*- coding: utf-8 -*-
"""模型资产闭环验证: 完整性 + 运行时加载 + 打包清单一致性。

读取 tools/model_assets.json（模型资产单一清单），逐项检查：
  [1] 文件存在、大小与 SHA-256 在参考/兼容哈希列表内
  [2] onnxruntime CPU 实际加载并按 probe 契约跑一次最小推理（输出形状/有限值）
  [3] packaged=true 的模型文件集合 == packaging/runtime_resources.json 的
      models[].path 集合（打包所需资产一致），且 make_release.py 拷贝清单提到
      每个打包模型文件名
  [4] 若本地存在源权重（如 cub200_keypoint_resnet50_slim.pth），校验其 SHA-256

说明: 模型文件被 .gitignore 忽略、不入库；准备方式见 docs/MODEL_ASSETS.md。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_model_assets.py
      [--allow-missing] 允许必需模型缺失（只报告，不置失败）
      [--no-runtime]   跳过 onnxruntime 推理检查
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
ASSET_MANIFEST = PROJ / "tools" / "model_assets.json"
RUNTIME_MANIFEST = PROJ / "packaging" / "runtime_resources.json"
MAKE_RELEASE = PROJ / "packaging" / "make_release.py"

FAILED = {"v": False}


def check(cond: bool, msg: str, detail: str = "") -> bool:
    if cond:
        print(f"  PASS {msg}")
    else:
        FAILED["v"] = True
        print(f"  FAIL {msg}" + (f" ({detail})" if detail else ""))
    return bool(cond)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_models() -> list[dict]:
    doc = json.loads(ASSET_MANIFEST.read_text(encoding="utf-8"))
    return list(doc.get("models") or [])


def check_files(models: list[dict], allow_missing: bool) -> None:
    print("[1] 文件存在 / 大小 / SHA-256")
    for m in models:
        optional = bool(m.get("optional"))
        for ent in m.get("files") or []:
            rel = ent["path"]
            p = PROJ / rel
            if not p.is_file():
                if optional or allow_missing:
                    print(f"  [SKIP] {rel} 不存在（"
                          f"{'可选资产' if optional else '--allow-missing'}）")
                else:
                    check(False, f"{rel} 存在", "缺少模型资产；见 docs/MODEL_ASSETS.md")
                continue
            size = p.stat().st_size
            check(size == int(ent["size"]), f"{rel} 大小={size:,}",
                  f"期望 {int(ent['size']):,}")
            actual = sha256_file(p).lower()
            accepted = [x.lower() for x in (ent.get("sha256") or [])]
            check(actual in accepted, f"{rel} SHA-256={actual[:16]}…",
                  "哈希不在参考列表: " + ", ".join(x[:16] + "…" for x in accepted))


def check_runtime(models: list[dict], allow_missing: bool) -> None:
    print("[2] 运行时加载 + 最小推理 (onnxruntime CPU)")
    try:
        import numpy as np
        import onnxruntime as ort
    except Exception as exc:  # noqa: BLE001
        check(False, "导入 numpy/onnxruntime", str(exc))
        return
    so = ort.SessionOptions()
    so.log_severity_level = 3
    for m in models:
        primary = (m.get("files") or [None])[0]
        if not primary or not str(primary["path"]).endswith(".onnx"):
            continue
        p = PROJ / primary["path"]
        if not p.is_file():
            if m.get("optional") or allow_missing:
                print(f"  [SKIP] {primary['path']} 不存在，跳过运行时加载")
            else:
                check(False, f"{primary['path']} 运行时加载", "文件不存在")
            continue
        probe = m.get("probe") or {}
        inp = probe.get("input") or {}
        outs = probe.get("outputs") or []
        try:
            sess = ort.InferenceSession(
                str(p), sess_options=so, providers=["CPUExecutionProvider"])
            got_in = sess.get_inputs()
            if not any(i.name == inp.get("name") for i in got_in):
                raise RuntimeError(
                    f"输入名不符: {[i.name for i in got_in]} != {inp.get('name')}")
            # 输入形状与 probe 第一维（batch=1）核对；动态维也接受
            in_obj = next(i for i in got_in if i.name == inp.get("name"))
            want_shape = list(inp.get("shape") or [])
            got_shape = list(in_obj.shape)
            shape_ok = len(got_shape) == len(want_shape) and all(
                g in (w, None, "batch") or isinstance(g, str)
                for g, w in zip(got_shape, want_shape))
            if not shape_ok:
                raise RuntimeError(f"输入形状不符: {got_shape} != {want_shape}")
            rng = np.random.default_rng(0)
            x = rng.random(want_shape, dtype=np.float32)
            vals = sess.run(None, {inp["name"]: x})
            got_outs = {o.name: o for o in sess.get_outputs()}
            if not outs:
                raise RuntimeError("manifest 缺少 probe.outputs")
            for spec in outs:
                oname = spec["name"]
                if oname not in got_outs:
                    raise RuntimeError(f"缺少输出 {oname}，实际 {list(got_outs)}")
                arr = vals[[o.name for o in sess.get_outputs()].index(oname)]
                if list(arr.shape) != list(spec["shape"]):
                    raise RuntimeError(
                        f"输出 {oname} 形状 {list(arr.shape)} != {spec['shape']}")
                if not bool(np.isfinite(arr).all()):
                    raise RuntimeError(f"输出 {oname} 含非有限值")
            print(f"  PASS {primary['path']} 运行时加载: "
                  + ", ".join(f"{s['name']}{s['shape']}" for s in outs))
            del sess
            gc.collect()
        except Exception as exc:  # noqa: BLE001
            check(False, f"{primary['path']} 运行时加载", str(exc)[:200])


def check_packaging(models: list[dict]) -> None:
    print("[3] 打包清单一致性")
    try:
        doc = json.loads(RUNTIME_MANIFEST.read_text(encoding="utf-8"))
        manifest_paths = {e["path"] for e in doc.get("models") or []}
    except Exception as exc:  # noqa: BLE001
        check(False, "读取 packaging/runtime_resources.json", str(exc))
        return
    packaged = {f["path"] for m in models if m.get("packaged")
                for f in m.get("files") or []}
    check(packaged == manifest_paths,
          "model_assets.json packaged 集合 == runtime_resources.json models",
          f"仅 manifest: {sorted(packaged - manifest_paths)}; "
          f"仅 runtime: {sorted(manifest_paths - packaged)}")
    src = MAKE_RELEASE.read_text(encoding="utf-8")
    missing = sorted(Path(x).name for x in manifest_paths if Path(x).name not in src)
    check(not missing, "make_release.py 拷贝清单覆盖全部打包模型",
          f"缺少: {missing}")


def check_source_weights(models: list[dict]) -> None:
    print("[4] 本地源权重（可选，存在才校验）")
    for m in models:
        fname = m.get("source_filename")
        expected = m.get("source_sha256")
        if not fname or not expected:
            continue
        cand = PROJ / "assets" / "models" / fname
        if not cand.is_file():
            print(f"  [SKIP] {fname} 不在 assets/models/（不要求随仓库分发）")
            continue
        actual = sha256_file(cand).lower()
        check(actual == expected.lower(), f"{fname} 源权重 SHA-256={actual[:16]}…",
              f"期望 {expected[:16]}…")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--allow-missing", action="store_true",
                    help="缺失必需模型时只报告不失败")
    ap.add_argument("--no-runtime", action="store_true",
                    help="跳过 onnxruntime 加载/推理检查")
    args = ap.parse_args(argv)
    models = load_models()
    print(f"模型资产清单: {ASSET_MANIFEST.relative_to(PROJ)} "
          f"({len(models)} 个条目)")
    check_files(models, args.allow_missing)
    if not args.no_runtime:
        check_runtime(models, args.allow_missing)
    else:
        print("[2] 运行时加载: 已按 --no-runtime 跳过")
    check_packaging(models)
    check_source_weights(models)
    print()
    print("FAILED" if FAILED["v"] else "ALL PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
