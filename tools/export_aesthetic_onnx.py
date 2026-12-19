# -*- coding: utf-8 -*-
"""TOPIQ美学模型导出 ONNX fp16 + 等价验证（一次性工具，不随应用运行时分发）。

源权重:
  Hugging Face chaofengc/IQA-PyTorch-Weights
  cfanet_iaa_ava_res50-3cd62bb3.pth
  sha256=3cd62bb33f9933ed7c6e3d5e79129e81c898eba78b7a2af516a0b0b974616975
  （该文件名含 hash，pyiqa 缓存命中依赖此文件名；--download 自动下载）

转换依赖（在独立工具环境安装，不加入 requirements.txt）:
  python -m pip install torch pyiqa onnx onnxconverter_common onnxruntime numpy pillow

用法:
  python tools/export_aesthetic_onnx.py --download
  python tools/export_aesthetic_onnx.py --pth <cfanet_...pth>
产物:
  assets/models/AestheticTOPIQ_fp16.onnx
    参考 sha256=305b6c8be5efb22916bfb31e7e315c19edd9cd21affeb30d8945a3d23866adb1
  data/model_experiments/aesthetic_topiq_fp32.onnx (中间产物, 不入库)
许可: 权重 CC BY-NC-SA 4.0（非商业, 署名, 相同方式共享），详见 NOTICE.md。
模型事实(读pyiqa源码确认):
  · pyiqa名=topiq_iaa_res50(CFANet, res50骨干, AVA 10档);
  · score_linear末尾Softmax → forward默认输出MOS(概率·1..10), 1~10分;
  · ImageNet归一化在net内部(preprocess), 输入只需0~1、384×384;
  · res50分支无内部resize, 尺寸由外部保证。
等价标准: 同输入下 fp32 |Δ|<0.02 / fp16 |Δ|<0.05, 全图排序一致;
另对照pyiqa完整管线(含其自身变换, 宽容0.15仅供参考)。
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
DEFAULT_PTH = (PROJ / "data/model_experiments"
               / "cfanet_iaa_ava_res50-3cd62bb3.pth")
OUT_FP32 = PROJ / "data/model_experiments/aesthetic_topiq_fp32.onnx"
OUT_FP16 = PROJ / "assets/models/AestheticTOPIQ_fp16.onnx"
SOURCE_URL = ("https://huggingface.co/chaofengc/IQA-PyTorch-Weights"
              "/resolve/main/cfanet_iaa_ava_res50-3cd62bb3.pth")
SOURCE_SHA256 = "3cd62bb33f9933ed7c6e3d5e79129e81c898eba78b7a2af516a0b0b974616975"
CACHE_NAME = "cfanet_iaa_ava_res50-3cd62bb3.pth"
REF_FP16_SHA256 = "305b6c8be5efb22916bfb31e7e315c19edd9cd21affeb30d8945a3d23866adb1"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_source(dst: Path) -> None:
    endpoint = os.environ.get("HF_ENDPOINT", "").rstrip("/")
    url = SOURCE_URL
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
            "或手动下载后用 --pth 指定。")
    got = sha256_file(tmp).lower()
    if got != SOURCE_SHA256:
        tmp.unlink(missing_ok=True)
        raise SystemExit(f"下载文件 SHA-256 不符: {got}\n期望 {SOURCE_SHA256}")
    tmp.replace(dst)
    print(f"已保存: {dst}")


def need_deps() -> None:
    import importlib.util
    missing = [m for m in ("torch", "pyiqa", "onnx", "onnxconverter_common",
                           "onnxruntime", "numpy", "PIL")
               if importlib.util.find_spec(m) is None]
    if missing:
        raise SystemExit(
            "缺少转换依赖: " + ", ".join(missing)
            + "\n请安装: python -m pip install torch pyiqa onnx "
              "onnxconverter_common onnxruntime numpy pillow")


def place_weight_in_cache(pth: Path):
    """把pth放到pyiqa的缓存目录(hub/pyiqa/, 文件名含校验hash直接命中,
    避免pyiqa从github release重新下载——本环境不可达)。"""
    import torch.hub as hub
    d = Path(hub.get_dir()) / "pyiqa"
    d.mkdir(parents=True, exist_ok=True)
    dst = d / CACHE_NAME
    if not dst.exists() or sha256_file(dst) != sha256_file(pth):
        shutil.copy2(pth, dst)
    return dst


def pyiqa_create():
    import pyiqa
    return pyiqa.create_metric("topiq_iaa_res50", device="cpu")


def make_synthetic_images(dst: Path) -> None:
    """data/test_images 不存在时生成确定性合成图做数值等价验证。"""
    import numpy as np
    from PIL import Image
    rng = np.random.default_rng(0)
    h = w = 384
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    base = np.stack([xx / w * 255, yy / h * 255,
                     0.5 * (xx + yy) / (w + h) * 255], axis=-1)
    Image.fromarray(base.astype(np.uint8)).save(dst / "synthetic_gradient.jpg",
                                                quality=95)
    noise = rng.integers(0, 256, (h, w, 3), dtype=np.uint8)
    Image.fromarray(noise).save(dst / "synthetic_noise.jpg", quality=95)
    checker = (((xx // 24).astype(np.int32) + (yy // 24).astype(np.int32)) % 2)
    img = np.where(checker[..., None] > 0, 220, 35).astype(np.uint8)
    Image.fromarray(np.repeat(img, 3, axis=2)).save(
        dst / "synthetic_checker.jpg", quality=95)
    smooth = rng.random((h // 32, w // 32, 3)).astype(np.float32)
    smooth = np.asarray(Image.fromarray((smooth * 255).astype(np.uint8))
                        .resize((w, h), Image.BICUBIC))
    Image.fromarray(smooth).save(dst / "synthetic_smooth.jpg", quality=95)


def main(argv=None) -> int:
    global OUT_FP32, OUT_FP16
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pth", type=Path, default=DEFAULT_PTH)
    ap.add_argument("--out-fp16", type=Path, default=OUT_FP16)
    ap.add_argument("--out-fp32", type=Path, default=OUT_FP32)
    ap.add_argument("--download", action="store_true",
                    help="源权重缺失时从 Hugging Face 下载")
    args = ap.parse_args(argv)
    pth = args.pth if args.pth.is_absolute() else args.pth.resolve()
    OUT_FP16 = args.out_fp16 if args.out_fp16.is_absolute() else args.out_fp16.resolve()
    OUT_FP32 = args.out_fp32 if args.out_fp32.is_absolute() else args.out_fp32.resolve()
    if not pth.is_file():
        if args.download:
            download_source(pth)
        else:
            raise SystemExit(
                f"源权重不存在: {pth}\n可从 {SOURCE_URL} 下载 "
                f"(sha256={SOURCE_SHA256})，或加 --download / --pth。")
    actual = sha256_file(pth).lower()
    if actual != SOURCE_SHA256:
        raise SystemExit(f"源权重 SHA-256 不符: {actual}\n期望: {SOURCE_SHA256}")
    need_deps()
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")   # timm骨干经镜像

    import numpy as np
    import torch

    place_weight_in_cache(pth)
    metric = pyiqa_create()
    net = metric.net.eval()

    dummy = torch.rand(1, 3, 384, 384)
    with torch.no_grad():
        ref = net(dummy)
    print("forward输出(MOS):", float(ref.flatten()[0]), "shape", tuple(ref.shape))

    OUT_FP32.parent.mkdir(parents=True, exist_ok=True)
    OUT_FP16.parent.mkdir(parents=True, exist_ok=True)
    torch.onnx.export(
        net, dummy, str(OUT_FP32),
        input_names=["input"], output_names=["mos"],
        opset_version=17, do_constant_folding=True,
        dynamic_axes={"input": {0: "batch"}, "mos": {0: "batch"}})
    # torch 2.14会把大权重存成外部.data文件: 内联回单文件便于校验
    import onnx
    m32 = onnx.load(str(OUT_FP32), load_external_data=True)
    onnx.save_model(m32, str(OUT_FP32))
    print("fp32导出:", OUT_FP32.stat().st_size // 1048576, "MB")

    from onnxconverter_common import float16
    m16 = float16.convert_float_to_float16(
        onnx.load(str(OUT_FP32), load_external_data=True),
        keep_io_types=True)   # 输入输出保持fp32, 应用侧无需喂fp16
    onnx.save(m16, str(OUT_FP16))
    print("fp16导出:", OUT_FP16.stat().st_size // 1048576, "MB")

    # ---------- 等价验证 ----------
    import onnxruntime as ort
    from PIL import Image, ImageFilter

    s32 = ort.InferenceSession(str(OUT_FP32), providers=["CPUExecutionProvider"])
    s16 = ort.InferenceSession(str(OUT_FP16), providers=["CPUExecutionProvider"])
    in16 = [i.name for i in s16.get_inputs()]
    out16 = [o.name for o in s16.get_outputs()]
    shapes16 = [list(o.shape) for o in s16.get_outputs()]
    print("fp16契约: input", in16, "-> output", out16, shapes16)
    if in16 != ["input"] or out16 != ["mos"]:
        raise SystemExit(f"fp16 ONNX 契约不符: {in16} -> {out16}")

    with tempfile.TemporaryDirectory(prefix="bt_topiq_eq_") as td_eq:
        eq_dir = Path(td_eq)
        imgs = sorted((PROJ / "data/test_images").glob("*.jpg"))
        real_images = bool(imgs)
        if not imgs:
            print("data/test_images 无 jpg，使用合成测试图做等价验证")
            make_synthetic_images(eq_dir)
            imgs = sorted(eq_dir.glob("*.jpg"))
        blur = eq_dir / "_blur_probe.jpg"
        Image.open(imgs[0]).convert("RGB").filter(
            ImageFilter.GaussianBlur(8)).save(blur, quality=90)
        cases = list(imgs) + [blur]

        def tensor_of(path):
            im = Image.open(path).convert("RGB").resize((384, 384), Image.LANCZOS)
            return np.asarray(im, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0

        def run_onnx(sess, x):
            return float(sess.run(None, {"input": x})[0].flatten()[0])

        rows = []
        for f in cases:
            x = tensor_of(f)
            with torch.no_grad():
                t = float(net(torch.from_numpy(x)).flatten()[0])
            full = float(metric(Image.open(f).convert("RGB")))   # pyiqa完整管线
            r32, r16 = run_onnx(s32, x), run_onnx(s16, x)
            rows.append({"img": f.name, "net": t, "fp32": r32, "fp16": r16,
                         "pyiqa_full": full})
            print(f"  {f.name[:26]:28s} net={t:.4f} fp32={r32:.4f} "
                  f"Δ={abs(t-r32):.4f} fp16={r16:.4f} Δ={abs(t-r16):.4f} "
                  f"管线={full:.4f}")

        order_ref = sorted(range(len(rows)), key=lambda i: -rows[i]["net"])
        order16 = sorted(range(len(rows)), key=lambda i: -rows[i]["fp16"])
        ok32 = all(abs(r["net"] - r["fp32"]) < 0.02 for r in rows)
        ok16 = all(abs(r["net"] - r["fp16"]) < 0.05 for r in rows)
        print("fp32同输入Δ<0.02:", ok32)
        print("fp16同输入Δ<0.05:", ok16)
        print("fp16排序一致:", order16 == order_ref)
        if real_images:
            print("模糊图最低分:", order16[-1] == len(rows) - 1)
            blur_ok = order16[-1] == len(rows) - 1
        else:
            print("模糊图最低分: [跳过] 合成图只验证数值等价")
            blur_ok = True
        if not (ok32 and ok16 and order16 == order_ref and blur_ok):
            print("EQUIVALENCE FAILED")
            return 1
        report = OUT_FP32.parent / "aesthetic_export_report.json"
        report.write_text(json.dumps(rows, ensure_ascii=False, indent=1),
                          encoding="utf-8")

    fp16_sha = sha256_file(OUT_FP16)
    print(f"输出: {OUT_FP16} ({OUT_FP16.stat().st_size:,} bytes) "
          f"sha256={fp16_sha}")
    if fp16_sha == REF_FP16_SHA256:
        print("参考哈希命中。")
    else:
        print("注意: 与参考产物字节哈希不同（toolchain/序列化差异可能），"
              "等价验证已通过。")
    print("EQUIVALENCE OK ->", OUT_FP16.name)
    print("DONE. 请运行 python tools/verify_model_assets.py 复核。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
