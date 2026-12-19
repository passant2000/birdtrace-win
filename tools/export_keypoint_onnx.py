# -*- coding: utf-8 -*-
"""CUB-200 关键点模型转换: cub200_keypoint_resnet50_slim.pth -> ONNX (+ 外部权重 .data)。

模型来源与许可（重要，详见 NOTICE.md「CUB-200 关键点模型」）:
  源权重  Hugging Face jamesphotography/SuperPicky-models
          cub200_keypoint_resnet50_slim.pth
          sha256=25bee11a4846e9065185bf22512e0ce4f81a62da79aece8f1683209f375904a6
  架构    移植自 SuperPicky core/keypoint_detector.py 的 PartLocalizer
          (ResNet-50 backbone + MLP head; eval 时 BN/Dropout 折叠)
  模型输出 coords [batch,3,2] (sigmoid 归一化 左眼/右眼/喙),
           vis    [batch,3]   (sigmoid 可见度)
  输入     RGB, resize 416×416(BILINEAR), ImageNet mean/std (调用方 app/ai/keypoints.py)

转换依赖（不随应用运行时分发, 在独立工具环境安装）:
  python -m pip install torch torchvision onnx onnxruntime numpy

用法:
  python tools/export_keypoint_onnx.py --download        # 从 HF 下载源权重后转换
  python tools/export_keypoint_onnx.py --pth <path>      # 使用已下载 .pth
  python tools/export_keypoint_onnx.py                   # 默认 assets/models/*.pth
产物（必须成对放在同一目录）:
  assets/models/cub200_keypoint.onnx
  assets/models/cub200_keypoint.onnx.data
参考构建（保存导出时间/PyTorch 版本可能不同, 结构/数值等价验证通过即可）:
  cub200_keypoint.onnx      267739 bytes  sha256=ff30ec10fe7d99ddfb91f3f09948dbe89d79ee9cf0167daf634b7e59995a4454
  cub200_keypoint.onnx.data 98654976 bytes sha256=985060179ab0b7eeea6b3d350a9cee8b591c1c32c8996a6b0103ec249e66ba36
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
DEFAULT_PTH = PROJ / "assets" / "models" / "cub200_keypoint_resnet50_slim.pth"
DEFAULT_OUT_DIR = PROJ / "assets" / "models"
HF_REPO = "jamesphotography/SuperPicky-models"
HF_FILE = "cub200_keypoint_resnet50_slim.pth"
SOURCE_SHA256 = "25bee11a4846e9065185bf22512e0ce4f81a62da79aece8f1683209f375904a6"
REF_HEAD_SHA = "ff30ec10fe7d99ddfb91f3f09948dbe89d79ee9cf0167daf634b7e59995a4454"
REF_DATA_SHA = "985060179ab0b7eeea6b3d350a9cee8b591c1c32c8996a6b0103ec249e66ba36"
INPUT_NAME = "input"
INPUT_SIZE = 416
OPSET = 18

try:
    import torch
    import torch.nn as nn
    import torchvision.models as tv_models
    _TORCH_IMPORT_ERROR = None
except Exception as _exc:  # noqa: BLE001
    torch = nn = tv_models = None
    _TORCH_IMPORT_ERROR = _exc


class PartLocalizer(nn.Module if nn is not None else object):
    """与 SuperPicky core/keypoint_detector.py 同构的关键点定位网络。"""

    def __init__(self, num_parts: int = 3, hidden_dim: int = 512,
                 dropout: float = 0.2):
        super().__init__()
        self.num_parts = num_parts
        self.backbone = tv_models.resnet50(weights=None)
        in_features = self.backbone.fc.in_features
        self.backbone.fc = nn.Identity()
        self.head = nn.Sequential(
            nn.Linear(in_features, hidden_dim),
            nn.BatchNorm1d(hidden_dim),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_dim, hidden_dim // 2),
            nn.BatchNorm1d(hidden_dim // 2),
            nn.ReLU(),
            nn.Dropout(dropout),
        )
        self.coord_head = nn.Linear(hidden_dim // 2, num_parts * 2)
        self.vis_head = nn.Linear(hidden_dim // 2, num_parts)

    def forward(self, x):
        features = self.head(self.backbone(x))
        coords = torch.sigmoid(self.coord_head(features)).view(
            -1, self.num_parts, 2)
        vis = torch.sigmoid(self.vis_head(features))
        return coords, vis


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def need_torch() -> None:
    missing = []
    for name, mod in (("torch", torch), ("torchvision", tv_models)):
        if mod is None:
            missing.append(name)
    if _TORCH_IMPORT_ERROR is not None or missing:
        raise SystemExit(
            "缺少转换依赖: " + (str(_TORCH_IMPORT_ERROR) if _TORCH_IMPORT_ERROR
                              else ", ".join(missing))
            + "\n请安装: python -m pip install torch torchvision onnx "
              "onnxruntime numpy")


def download_source(dst: Path) -> None:
    endpoint = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
    url = f"{endpoint}/{HF_REPO}/resolve/main/{HF_FILE}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    print(f"下载源权重: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "BirdTrace-model-prep"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp, \
                open(tmp, "wb") as f:
            shutil.copyfileobj(resp, f, 1 << 20)
    except Exception as exc:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        raise SystemExit(
            f"下载失败: {exc}\n可在国内网络设置 HF_ENDPOINT=https://hf-mirror.com "
            f"后重试，或手动下载 HF {HF_REPO}/{HF_FILE} 并用 --pth 指定。")
    tmp.replace(dst)
    print(f"已保存: {dst}")


def export_onnx(tmp_onnx: Path, out_onnx: Path) -> None:
    import importlib.util
    _need = [m for m in ("onnx", "onnxruntime", "numpy")
             if importlib.util.find_spec(m) is None]
    if _need:
        raise SystemExit("缺少转换依赖: " + ", ".join(_need)
                         + "\n请安装: python -m pip install torch torchvision "
                           "onnx onnxruntime numpy")
    import onnx
    model = PartLocalizer()
    state = torch.load(str(PTH), map_location="cpu", weights_only=True)
    if isinstance(state, dict) and "model_state_dict" in state:
        state = state["model_state_dict"]
    model.load_state_dict(state)
    model.eval()
    print(f"已加载源权重: {PTH} ({PTH.stat().st_size:,} bytes)")

    # 与参考导出同契约: opset 18, 动态 batch, 416x416
    gen = torch.Generator().manual_seed(0)
    dummy = torch.rand(1, 3, INPUT_SIZE, INPUT_SIZE, generator=gen)
    kwargs = dict(
        input_names=[INPUT_NAME], output_names=["coords", "vis"],
        opset_version=OPSET, do_constant_folding=True,
        dynamic_axes={INPUT_NAME: {0: "batch"}, "coords": {0: "batch"},
                      "vis": {0: "batch"}})
    import inspect
    try:
        torch.onnx.export(model, (dummy,), str(tmp_onnx), **kwargs)
    except Exception as exc:  # noqa: BLE001
        if "dynamo" in inspect.signature(torch.onnx.export).parameters:
            print(f"默认导出失败，改用 dynamo=False 重试: {type(exc).__name__}: {exc}")
            tmp_onnx.unlink(missing_ok=True)
            torch.onnx.export(model, (dummy,), str(tmp_onnx),
                              dynamo=False, **kwargs)
        else:
            raise

    m = onnx.load(str(tmp_onnx))
    onnx.checker.check_model(m, full_check=False)
    out_data = out_onnx.with_name(out_onnx.name + ".data")
    out_onnx.parent.mkdir(parents=True, exist_ok=True)
    for p in (out_onnx, out_data):
        p.unlink(missing_ok=True)
    # 参考产物用 size_threshold=1024 把大权重外置到同名 .data, 小偏置内联
    onnx.save_model(
        m, str(out_onnx), save_as_external_data=True,
        all_tensors_to_one_file=True, location=out_data.name,
        size_threshold=1024, convert_attribute=False)
    if not out_data.is_file():
        raise SystemExit("导出后未生成外部权重文件: " + str(out_data))

    # 运行时加载 + 与 PyTorch 参考输出数值等价验证
    import numpy as np
    import onnxruntime as ort
    sess = ort.InferenceSession(str(out_onnx),
                                providers=["CPUExecutionProvider"])
    for got in ("input",):
        if got not in [i.name for i in sess.get_inputs()]:
            raise SystemExit(f"导出模型缺少输入 {got}")
    rng = np.random.default_rng(0)
    x_np = rng.random((1, 3, INPUT_SIZE, INPUT_SIZE), dtype=np.float32)
    with torch.no_grad():
        ref_coords, ref_vis = model(torch.from_numpy(x_np))
    got = sess.run(["coords", "vis"], {INPUT_NAME: x_np})
    got_coords, got_vis = got[0], got[1]
    if list(got_coords.shape) != [1, 3, 2] or list(got_vis.shape) != [1, 3]:
        raise SystemExit(f"输出形状不符: {got_coords.shape}, {got_vis.shape}")
    if not (np.isfinite(got_coords).all() and np.isfinite(got_vis).all()):
        raise SystemExit("ONNX 输出含非有限值")
    dc = float(np.abs(ref_coords.numpy() - got_coords).max())
    dv = float(np.abs(ref_vis.numpy() - got_vis).max())
    print(f"等价验证: coords max|Δ|={dc:.2e} vis max|Δ|={dv:.2e}")
    if dc > 1e-4 or dv > 1e-4:
        raise SystemExit("PyTorch 与 ONNX 输出偏差超过 1e-4，导出失败")

    head_sha = sha256_file(out_onnx)
    data_sha = sha256_file(out_data)
    print(f"输出: {out_onnx} ({out_onnx.stat().st_size:,} bytes) "
          f"sha256={head_sha}")
    print(f"输出: {out_data} ({out_data.stat().st_size:,} bytes) "
          f"sha256={data_sha}")
    if head_sha == REF_HEAD_SHA and data_sha == REF_DATA_SHA:
        print("与参考构建字节一致（参考哈希命中）。")
    else:
        print("注意: 与参考构建字节哈希不同（工具链版本/序列化差异可能），"
              "结构与数值等价验证已通过。")


def main(argv=None) -> int:
    global PTH
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pth", type=Path, default=DEFAULT_PTH,
                    help="cub200_keypoint_resnet50_slim.pth 路径")
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR,
                    help="输出目录（默认 assets/models）")
    ap.add_argument("--download", action="store_true",
                    help="源权重缺失时从 Hugging Face 下载")
    args = ap.parse_args(argv)
    PTH = args.pth
    PTH = PTH.resolve() if not PTH.is_absolute() else PTH
    if not PTH.is_file():
        if args.download:
            download_source(PTH)
        else:
            raise SystemExit(
                f"源权重不存在: {PTH}\n"
                f"请从 https://huggingface.co/{HF_REPO} 下载 {HF_FILE} "
                f"(sha256={SOURCE_SHA256}) 放到该路径，或加 --download。")
    actual = sha256_file(PTH).lower()
    if actual != SOURCE_SHA256:
        raise SystemExit(
            f"源权重 SHA-256 不符: {actual}\n期望: {SOURCE_SHA256}")
    need_torch()
    out_onnx = args.out_dir / "cub200_keypoint.onnx"
    with tempfile.TemporaryDirectory(prefix="bt_kp_export_") as td:
        tmp_onnx = Path(td) / "cub200_keypoint.onnx"
        export_onnx(tmp_onnx, out_onnx)
    print("DONE. 转换完成；请运行 python tools/verify_model_assets.py 复核。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
