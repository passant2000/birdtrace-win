# -*- coding: utf-8 -*-
"""YOLO11 检测模型导出: Ultralytics .pt -> BirdTrace ONNX 契约。

Apple-to-apple 对齐 tools/model_assets.json / docs/MODEL_ASSETS.md：

  --model yolo11l-seg  (打包必需, 运行时默认检测+分割)
      源: Hugging Face Ultralytics/YOLO11 的 yolo11l-seg.pt
          sha256=cabe90049795dfc9a370b7934d6dec7f6b9e44a20e573b0ff81b7e205512c872
      导出: imgsz=1024, opset=18, dynamic=False, simplify=False, half=False, batch=1
      输出: assets/models/BirdTraceBirdDetector_YOLO11lSeg.onnx
            outputs: output0 [1,116,21504] (4框+80类+32掩码系数),
                     output1 [1,32,256,256] (掩码 proto)
      参考哈希: 758f961efff4c9e51e025fc3218e7158347f8ee14dfefec94eb449f96ac26cab
      （同 SuperPicky 的 models/yolo11l-seg.onnx; 重新导出可能因 metadata 时间戳不同）

  --model yolo11m      (可选旧包回退; 不随发布包)
      源: Hugging Face Ultralytics/YOLO11 的 yolo11m.pt
          sha256=d5ffc1a674953a08e11a8d21e022781b1b23a19b730afc309290bd9fb5305b95
      导出: imgsz=640, 之后用 ONNX Slice/Concat 切出 4 框 + COCO class 14(bird)
      输出: assets/models/BirdTraceBirdDetector_YOLO11m.onnx
            output: sliced_out [1,5,8400] (与 BirdTraceBirdDetector_FP32 解码契约一致)

转换依赖（不随应用运行时分发）:
  python -m pip install torch ultralytics onnx onnxruntime numpy

用法:
  python tools/export_yolo_models.py --model yolo11l-seg --download
  python tools/export_yolo_models.py --model yolo11l-seg --pt <yolo11l-seg.pt>
  python tools/export_yolo_models.py --model yolo11m --download
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
MODEL_MANIFEST = Path(__file__).with_name("model_assets.json")
DEFAULT_PT_DIR = PROJ / "data" / "model_experiments"

SPECS = {
    "yolo11l-seg": {
        "asset_id": "detector_yolo11lseg",
        "imgsz": 1024,
        "raw_output_name": "output0",
    },
    "yolo11m": {
        "asset_id": "detector_yolo11m",
        "imgsz": 640,
        "raw_output_name": "output0",
    },
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def asset_meta(model_key: str) -> dict:
    spec = SPECS[model_key]
    doc = json.loads(MODEL_MANIFEST.read_text(encoding="utf-8"))
    for m in doc["models"]:
        if m["id"] == spec["asset_id"]:
            return m
    raise SystemExit(f"model_assets.json 缺少条目 {spec['asset_id']}")


def download(url: str, dst: Path, want_sha: str) -> None:
    endpoint = os.environ.get("HF_ENDPOINT", "").rstrip("/")
    if endpoint and url.startswith("https://huggingface.co"):
        url = endpoint + url[len("https://huggingface.co"):]
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    print(f"下载源权重: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "BirdTrace-model-prep"})
    try:
        with urllib.request.urlopen(req, timeout=180) as resp, open(tmp, "wb") as f:
            shutil.copyfileobj(resp, f, 1 << 20)
    except Exception as exc:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        raise SystemExit(
            f"下载失败: {exc}\n可设置 HF_ENDPOINT=https://hf-mirror.com 重试，"
            "或手动下载后用 --pt 指定。")
    got = sha256_file(tmp).lower()
    if got != want_sha.lower():
        tmp.unlink(missing_ok=True)
        raise SystemExit(f"下载文件 SHA-256 不符: {got}\n期望 {want_sha}")
    tmp.replace(dst)
    print(f"已保存: {dst}")


def need_deps() -> None:
    import importlib.util
    missing = [m for m in ("torch", "ultralytics", "onnx", "onnxruntime", "numpy")
               if importlib.util.find_spec(m) is None]
    if missing:
        raise SystemExit(
            "缺少转换依赖: " + ", ".join(missing)
            + "\n请安装: python -m pip install torch ultralytics onnx "
              "onnxruntime numpy")


def export_pt(pt: Path, imgsz: int, workdir: Path) -> Path:
    from ultralytics import YOLO
    work_pt = workdir / pt.name
    shutil.copy2(pt, work_pt)
    model = YOLO(str(work_pt))
    exported = model.export(format="onnx", imgsz=imgsz, opset=18,
                            dynamic=False, simplify=False, half=False, batch=1)
    out = Path(exported)
    if not out.is_absolute():
        out = workdir / out
    if not out.is_file():
        raise SystemExit(f"ultralytics 未生成 ONNX: {out}")
    return out


def slice_bird_channels(src: Path, dst: Path) -> None:
    """yolo11m: [1,84,8400] -> [1,5,8400] (4框 + COCO class 14 bird)。"""
    import onnx
    from onnx import TensorProto, helper
    model = onnx.load(str(src))
    g = model.graph
    src_out = g.output[0].name
    inits = []

    def add_slice(name: str, start: int, end: int):
        node = helper.make_node(
            "Slice", [src_out, f"{name}_s", f"{name}_e", f"{name}_a"],
            [f"{name}_out"], name=name)
        inits.extend([
            helper.make_tensor(f"{name}_s", TensorProto.INT64, [1], [start]),
            helper.make_tensor(f"{name}_e", TensorProto.INT64, [1], [end]),
            helper.make_tensor(f"{name}_a", TensorProto.INT64, [1], [1]),
        ])
        return node, f"{name}_out"

    box_node, box_out = add_slice("sl_box", 0, 4)
    bird_node, bird_out = add_slice("sl_bird", 4 + 14, 4 + 14 + 1)
    g.node.extend([
        box_node, bird_node,
        helper.make_node("Concat", [box_out, bird_out], ["sliced_out"],
                         axis=1, name="sl_cat"),
    ])
    while g.output:
        g.output.pop()
    g.output.append(helper.make_tensor_value_info(
        "sliced_out", TensorProto.FLOAT, [1, 5, 8400]))
    g.initializer.extend(inits)
    onnx.checker.check_model(model)
    onnx.save(model, str(dst))


def runtime_check(out_path: Path, meta: dict) -> None:
    import numpy as np
    import onnxruntime as ort
    probe = meta.get("probe") or {}
    inp = probe.get("input") or {}
    outs = probe.get("outputs") or []
    shape = list(inp.get("shape") or [1, 3, 640, 640])
    rng = np.random.default_rng(0)
    x = rng.random(shape, dtype=np.float32)
    sess = ort.InferenceSession(str(out_path),
                                providers=["CPUExecutionProvider"])
    vals = sess.run(None, {inp["name"]: x})
    names = [o.name for o in sess.get_outputs()]
    for spec in outs:
        if spec["name"] not in names:
            raise SystemExit(f"输出缺少 {spec['name']}: {names}")
        arr = vals[names.index(spec["name"])]
        if list(arr.shape) != list(spec["shape"]):
            raise SystemExit(
                f"输出 {spec['name']} 形状 {list(arr.shape)} != {spec['shape']}")
        if not bool(np.isfinite(arr).all()):
            raise SystemExit(f"输出 {spec['name']} 含非有限值")
    print("运行时加载 OK: " + ", ".join(f"{o.name}{tuple(o.shape)}"
                                       for o in sess.get_outputs()))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", choices=sorted(SPECS), required=True)
    ap.add_argument("--pt", type=Path, default=None,
                    help="源 .pt 路径；默认 data/model_experiments/<源文件名>")
    ap.add_argument("--download", action="store_true",
                    help="源 .pt 缺失时从 Hugging Face 下载")
    args = ap.parse_args(argv)
    spec = SPECS[args.model]
    meta = asset_meta(args.model)
    src_name = meta["source_filename"]
    pt = (args.pt or (DEFAULT_PT_DIR / src_name)).resolve()
    if not pt.is_file():
        if args.download:
            download(meta["source_url"], pt, meta["source_sha256"])
        else:
            raise SystemExit(
                f"源权重不存在: {pt}\n可从 {meta['source_url']} 下载 "
                f"(sha256={meta['source_sha256']})，或加 --download / --pt。")
    actual = sha256_file(pt).lower()
    if actual != meta["source_sha256"].lower():
        raise SystemExit(
            f"源权重 SHA-256 不符: {actual}\n期望: {meta['source_sha256']}")
    need_deps()
    out_path = PROJ / meta["files"][0]["path"]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bt_yolo_export_") as td:
        raw = export_pt(pt, spec["imgsz"], Path(td))
        if args.model == "yolo11l-seg":
            import onnx
            onnx.checker.check_model(onnx.load(str(raw)))
            shutil.copy2(raw, out_path)
        else:
            slice_bird_channels(raw, out_path)
    import onnx
    onnx.checker.check_model(onnx.load(str(out_path)))
    runtime_check(out_path, meta)
    got = sha256_file(out_path).lower()
    print(f"输出: {out_path} ({out_path.stat().st_size:,} bytes) sha256={got}")
    if got == meta["files"][0]["sha256"][0].lower():
        print("参考哈希命中。")
    else:
        print("注意: 与参考产物字节哈希不同（metadata 导出时间/toolchain 差异），"
              "结构/运行时契约已通过。")
    print("DONE. 请运行 python tools/verify_model_assets.py 复核。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
