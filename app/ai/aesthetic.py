# -*- coding: utf-8 -*-
"""TOPIQ美学评分器(cfanet_iaa_ava_res50 → ONNX fp16): 整图1~10分。

模型出自IQA-PyTorch(AVA美学数据集训练, 权重仅个人非商业使用),
导出脚本 tools/export_aesthetic_onnx.py(临时Python3.12工具链,
不在应用依赖里)。输入384×384(RGB直接拉伸, 0~1, ImageNet归一化已
包含在图内), 输出即MOS美学分(概率·1..10, 已含Softmax, 无需解码)。
CPU单张约0.1~0.2s, 只在后台线程调用。
"""
from __future__ import annotations

from pathlib import Path

MODEL_FILENAME = "AestheticTOPIQ_fp16.onnx"
INPUT_SIZE = 384

_SCORE_WORKER = None   # 进程内单例(线程本地由调用方管理)


class AestheticScorer:
    """onnxruntime CPU会话; 实例可在创建它的线程内复用。"""

    def __init__(self, model_path: str | Path):
        import numpy as np
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.inter_op_num_threads = 1
        so.intra_op_num_threads = max(2, (self._cpu_count() or 4) // 2)
        self._np = np
        self.sess = ort.InferenceSession(
            str(model_path), so, providers=["CPUExecutionProvider"])
        self.input_name = self.sess.get_inputs()[0].name

    @staticmethod
    def _cpu_count() -> int | None:
        import os
        return os.cpu_count()

    def score_file(self, path: str | Path) -> float | None:
        """整图评分, 1~10分; 解码失败/文件缺失返回None。"""
        from PIL import Image, ImageOps
        try:
            with Image.open(path) as im:
                # BT-CULL-002: 评分前先应用 EXIF Orientation，与缩略图/
                # 识别 load_rgb 的方向口径一致（仅评分入口，不改查看器）。
                im = ImageOps.exif_transpose(im).convert("RGB").resize(
                    (INPUT_SIZE, INPUT_SIZE), Image.LANCZOS)
                x = self._np.asarray(im, dtype=self._np.float32) / 255.0
        except Exception:
            return None
        return self.score_chw(x.transpose(2, 0, 1)[None])

    def score_rgb(self, rgb) -> float | None:
        """鸟裁剪区评分(自动评星 crop_aesthetic): RGB ndarray → 1~10 MOS。

        与 score_file 同一预处理口径(384×384 LANCZOS, 0~1), 但输入改为
        调用方裁好的鸟区图像; 不触碰/不覆盖整图 aesthetic 语义。
        空图/解码异常/推理异常返回 None。"""
        try:
            from PIL import Image
            if rgb is None or getattr(rgb, "size", 0) == 0:
                return None
            im = Image.fromarray(rgb).resize(
                (INPUT_SIZE, INPUT_SIZE), Image.LANCZOS)
            x = self._np.asarray(im, dtype=self._np.float32) / 255.0
        except Exception:
            return None
        return self.score_chw(x.transpose(2, 0, 1)[None])

    def score_chw(self, batch: "ndarray") -> float | None:
        """输入NCHW float32(0~1, 未归一化), 图内含归一化, 输出即MOS。

        非法输出（NaN/Inf/非数值/超出 1~10 值域/异常结构）按推理失败返回
        None，绝不 clamp 成看似正常的评分。"""
        try:
            out = self.sess.run(None, {self.input_name: batch})
            if not isinstance(out, (list, tuple)) or not out:
                return None
            flat = self._np.asarray(out[0]).reshape(-1)
            if flat.size < 1:
                return None
            mos = float(flat[0])
        except Exception:
            return None
        if not self._np.isfinite(mos) or not (1.0 <= mos <= 10.0):
            return None
        return mos
