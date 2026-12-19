# -*- coding: utf-8 -*-
"""鸟类眼点关键点检测(SuperPicky作者cub200模型, ONNX移植)。

模型: cub200_keypoint_resnet50_slim.pth → cub200_keypoint.onnx(+.data外部权重)
输入: RGB裁剪图, resize 416×416(BILINEAR), ImageNet归一化
输出: coords[1,3,2] sigmoid归一化(左眼/右眼/喙), vis[1,3]可见性
与SuperPicky core/keypoint_detector.py语义一致(VISIBILITY_THRESHOLD=0.3);
识别路径仅用"最佳眼睛"坐标做贴茎场景的眼锚定取景(见sp_engine)。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

VISIBILITY_THRESHOLD = 0.3
KEYPOINT_INPUT = 416
KEYPOINT_MODEL = "cub200_keypoint.onnx"
_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(3, 1, 1)
_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(3, 1, 1)


class KeyPointDetector:
    """懒加载单例风格的检测器; 缺模型文件时available()=False, 调用方降级。

    固定CPU推理: 2026-10-31冻结实测该模型在DML上session.run抛
    UnicodeDecodeError(错误消息解码崩溃), 6033类不触发锚定一切正常、
    5837类触发即整次识别失败——识别链路上的模型绝不允许带病运行;
    416输入的ResNet50在CPU上~百毫秒, 只对贴茎候选跑一次, 可接受。
    """

    def __init__(self, model_path: str | Path, use_gpu: bool = True):
        self.model_path = str(model_path)
        self.session = None

    def available(self) -> bool:
        return Path(self.model_path).exists()

    def _load(self):
        if self.session is not None:
            return
        import onnxruntime as ort

        self.session = ort.InferenceSession(
            self.model_path, providers=["CPUExecutionProvider"])

    def detect(self, crop_rgb: np.ndarray) -> tuple | None:
        """crop_rgb: 框内裁剪(HxWx3 RGB)。返回(eye=(x,y)归一化, vis, beak|None)
        眼不可见(双vis<0.3)或任何异常返回None(调用方回退bbox裁剪)。"""
        if not self.available() or crop_rgb is None or crop_rgb.size == 0:
            return None
        try:
            self._load()
            pil = Image.fromarray(crop_rgb).resize(
                (KEYPOINT_INPUT, KEYPOINT_INPUT), Image.BILINEAR)
            x = np.asarray(pil, dtype=np.float32).transpose(2, 0, 1) / 255.0
            x = (x - _MEAN) / _STD
            coords, vis = self.session.run(None, {"input": x[None]})
            coords, vis = coords[0], vis[0]          # (3,2) (3,)
            lv, rv, bv = (float(v) for v in vis)
            if lv < VISIBILITY_THRESHOLD and rv < VISIBILITY_THRESHOLD:
                return None
            eye = coords[0] if lv >= rv else coords[1]
            beak = coords[2] if bv >= VISIBILITY_THRESHOLD else None
            return (float(eye[0]), float(eye[1])), max(lv, rv), \
                ((float(beak[0]), float(beak[1])) if beak is not None else None)
        except Exception:
            return None      # 推理任何异常=无眼点, 走纯SP裁剪

    def detect_full(self, crop_rgb: np.ndarray) -> dict:
        """完整关键点推理(自动评星用, 三态判定需要原始三路可见度)。

        与 detect() 同一模型/预处理, 但**不吞异常、不把低可见度折算成未检测**:
        模型缺失/输入为空/推理异常直接抛出, 由调用方标记 detection_failed
        (未评分、可重试), 绝不静默变成 0 可见度或 angle_poor。
        返回 {left_eye, right_eye, beak, left_eye_vis, right_eye_vis, beak_vis}。
        红线: 识别管线仍只走 detect(), 本方法仅供自动评星/清晰度路径。
        """
        if crop_rgb is None or getattr(crop_rgb, "size", 0) == 0:
            raise ValueError("empty keypoint input")
        if not self.available():
            raise FileNotFoundError(self.model_path)
        self._load()
        pil = Image.fromarray(crop_rgb).resize(
            (KEYPOINT_INPUT, KEYPOINT_INPUT), Image.BILINEAR)
        x = np.asarray(pil, dtype=np.float32).transpose(2, 0, 1) / 255.0
        x = (x - _MEAN) / _STD
        coords, vis = self.session.run(None, {"input": x[None]})
        coords, vis = coords[0], vis[0]          # (3,2) (3,)
        return {
            "left_eye": (float(coords[0][0]), float(coords[0][1])),
            "right_eye": (float(coords[1][0]), float(coords[1][1])),
            "beak": (float(coords[2][0]), float(coords[2][1])),
            "left_eye_vis": float(vis[0]),
            "right_eye_vis": float(vis[1]),
            "beak_vis": float(vis[2]),
        }


# ---- 分享卡框对准保头(0.8.4): 导出路径惰性眼点, 与识别管线零耦合 ----
_DET = None


def eye_for_photo(path: str, box: list[float]) -> list[float] | None:
    """整图归一化眼睛点[ex,ey], 供分享卡框对准裁剪(0.8.4用户: 头不能裁)。

    在导出/渲染路径惰性计算(单例CPU推理, 模型缺失/眼不可见/任何异常
    一律None, 调用方回落框心)。box=原图像素坐标[x1,y1,x2,y2]。
    """
    global _DET
    try:
        if _DET is None:
            from ..paths import assets_dir
            _DET = KeyPointDetector(assets_dir() / "models" / KEYPOINT_MODEL,
                                    use_gpu=False)
        if not _DET.available():
            return None
        img = np.asarray(Image.open(path).convert("RGB"))
        ih, iw = img.shape[:2]
        x1 = max(0, int(box[0])); y1 = max(0, int(box[1]))
        x2 = min(iw, int(box[2])); y2 = min(ih, int(box[3]))
        if x2 - x1 < 8 or y2 - y1 < 8:
            return None
        det = _DET.detect(img[y1:y2, x1:x2])
        if det is None:
            return None
        (ex, ey), _vis, _beak = det
        bw, bh = x2 - x1, y2 - y1
        return [(x1 + ex * bw) / iw, (y1 + ey * bh) / ih]
    except Exception:
        return None
