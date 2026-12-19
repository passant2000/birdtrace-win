# -*- coding: utf-8 -*-
"""清晰度评分(过片自动预选, 2026-12-15): 头部锐度 Tenengrad + 尺寸补偿 +
ISO 折算, numpy 移植自 SuperPicky 的 core/keypoint_detector.py
(_calculate_head_sharpness / _calculate_sharpness / _size_compensation)
与 core/iso_sharpness.py(iso_sharpness_factor), 上游为 AGPL-3.0,
本文件同以 AGPL-3.0 发布(见 NOTICE.md「SuperPicky」节)。

与原实现的对应关系:
· iso_sharpness_factor   ← core/iso_sharpness.py 同名函数(逐行等价);
· tenengrad_score        ← _calculate_sharpness(Sobel 3×3 十字核, 反射
  pad 对应 cv2 BORDER_DEFAULT, 灰度用 cv2 RGB2GRAY 同系数 0.299/0.587/
  0.114; log 归一化 MIN_VAL=100 / MAX_VAL=154016 映射到 0–1000);
· size_compensation      ← _size_compensation(K=87.4, REF=300, 只减不加);
· head_sharpness_score   ← _calculate_head_sharpness 正常路径(眼点为心、
  眼喙距×1.2 为半径画圆, 无喙用框长边(或裁剪长边)×0.15, 半径
  clamp [10, min(w,h)//2]); 双眼可见度不足由调用方回退整框锐度;
· photo_sharpness        ← 主鸟框外扩 15% 裁剪 → 有眼点走头部锐度,
  否则整框 Tenengrad, 最后乘 ISO 折算。

纯函数: 只用 numpy/PIL, 不依赖 Qt/cv2; 任何异常不外抛(返回 None/0),
让自动预选对坏图/怪尺寸的图片"少算一张"而不是中断。
"""
from __future__ import annotations

import math

import numpy as np

# ---- SuperPicky core/keypoint_detector.py 的常量(原值移植) ----
VISIBILITY_THRESHOLD = 0.3     # 眼/喙可见度门槛(与 keypoints.py 同值)
RADIUS_MULTIPLIER = 1.2        # 头部圆半径 = 眼喙距 × 1.2
NO_BEAK_RADIUS_RATIO = 0.15    # 无喙时: 半径 = 框(裁剪)长边 × 0.15
MIN_VAL = 100.0                # log 归一化下限(raw ≤ 100 → 0 分)
MAX_VAL = 154016.0             # log 归一化上限(raw ≥ 此值 → 1000 分)
SIZE_COMP_K = 87.4             # 尺寸补偿强度(小 ROI 扣分)
SIZE_COMP_REF = 300            # ROI 长边 ≥ 300 不补偿
PAD_RATIO = 0.15               # photo_sharpness: 鸟框四周外扩比例
LOW_VIS_PENALTY = 0.8          # 双眼均不可见时头部锐度 ×0.8 兜底(不误杀)

# ---- SuperPicky core/iso_sharpness.py 的常量(原值移植) ----
ISO_BASE = 800                 # 基准 ISO(此值及以下不折算)
ISO_PENALTY_FACTOR = 0.05      # ISO 每翻一倍扣 5%
ISO_MIN_FACTOR = 0.5           # 最低系数(最多扣 50%)

_KX = np.array([-1.0, 0.0, 1.0], dtype=np.float32)   # gx: 水平差分
_SMOOTH = np.array([1.0, 2.0, 1.0], dtype=np.float32)  # 垂直/水平平滑


def iso_sharpness_factor(iso) -> float:
    """ISO 锐度折算系数: ≤800 → 1.0, 每翻倍扣 5%, 下限 0.5。
    None/非法值一律 1.0(不折算)。"""
    if iso is None:
        return 1.0
    try:
        v = float(iso)
    except (TypeError, ValueError):
        return 1.0
    if v <= ISO_BASE:
        return 1.0
    return max(ISO_MIN_FACTOR,
               1.0 - ISO_PENALTY_FACTOR * math.log2(v / ISO_BASE))


def circle_mask(h: int, w: int, cx: int, cy: int, r: int) -> np.ndarray:
    """uint8 圆形掩码(圆内 255, 其余 0), 对应 cv2.circle(mask,c,r,255,-1)。"""
    m = np.zeros((int(h), int(w)), dtype=np.uint8)
    if r <= 0 or h <= 0 or w <= 0:
        return m
    yy, xx = np.ogrid[:int(h), :int(w)]
    m[(yy - int(cy)) ** 2 + (xx - int(cx)) ** 2 <= int(r) * int(r)] = 255
    return m


def _sobel3(gray: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Sobel 3×3 → (gx, gy) float32。反射 pad(对应 cv2.Sobel 默认
    BORDER_DEFAULT), 可分离两趟实现, 幅值与 cv2.Sobel 同量级。"""
    p = np.pad(gray.astype(np.float32, copy=False), 1, mode="reflect")
    # gx: 水平差分 [-1,0,1] + 垂直平滑 [1,2,1]
    gx = _KX[0] * p[:, :-2] + _KX[2] * p[:, 2:]
    gx = (_SMOOTH[0] * gx[:-2, :] + _SMOOTH[1] * gx[1:-1, :]
          + _SMOOTH[2] * gx[2:, :])
    # gy: 垂直差分 [-1,0,1] + 水平平滑 [1,2,1]
    gy = -p[:-2, :] + p[2:, :]
    gy = (_SMOOTH[0] * gy[:, :-2] + _SMOOTH[1] * gy[:, 1:-1]
          + _SMOOTH[2] * gy[:, 2:])
    return gx, gy


def _gray(img: np.ndarray) -> np.ndarray:
    """RGB→灰度(cv2 RGB2GRAY 系数); 2D 输入原样(float32)。"""
    if img.ndim == 2:
        return img.astype(np.float32, copy=False)
    r = img[..., 0].astype(np.float32)
    g = img[..., 1].astype(np.float32)
    b = img[..., 2].astype(np.float32)
    return 0.299 * r + 0.587 * g + 0.114 * b


def size_compensation(score: float, roi_side: int) -> float:
    """按 ROI 长边扣除 Tenengrad 的几何虚高(ROI 越小梯度密度越高)。
    只减不加: roi_side ≥ 300 原样返回; 下限 0。"""
    if SIZE_COMP_K <= 0 or roi_side <= 0 or roi_side >= SIZE_COMP_REF:
        return score
    penalty = SIZE_COMP_K * math.log(SIZE_COMP_REF / roi_side)
    return max(0.0, score - penalty)


def tenengrad_score(image_rgb, mask=None) -> float:
    """掩码区域 Tenengrad 锐度(0–1000, 含尺寸补偿)。

    mask: uint8/bool 掩码(None=全图)。先按掩码包围盒裁 ROI(与
    SuperPicky 一致, 反射 pad 相对 ROI 边界), Sobel 后 gx²+gy² 在掩码
    内取均值, log 归一化到 0–1000, 再做尺寸补偿。异常/空图返回 0。"""
    try:
        if image_rgb is None:
            return 0.0
        img = np.asarray(image_rgb)
        if img.size == 0 or img.ndim < 2:
            return 0.0
        if mask is None:
            roi_mask = np.ones(img.shape[:2], dtype=np.uint8)
        else:
            roi_mask = (np.asarray(mask) != 0).astype(np.uint8)
        if roi_mask.shape != img.shape[:2]:
            return 0.0
        ys, xs = np.nonzero(roi_mask)
        if ys.size == 0:
            return 0.0
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        roi_side = max(y1 - y0, x1 - x0)
        gray = _gray(img[y0:y1, x0:x1])
        roi_mask = roi_mask[y0:y1, x0:x1]
        gx, gy = _sobel3(gray)
        gm = gx * gx + gy * gy
        raw = float(gm[roi_mask > 0].mean())
        if raw <= MIN_VAL:
            score = 0.0
        elif raw >= MAX_VAL:
            score = 1000.0
        else:
            score = ((math.log(raw) - math.log(MIN_VAL))
                     / (math.log(MAX_VAL) - math.log(MIN_VAL)) * 1000.0)
        return size_compensation(score, roi_side)
    except Exception:
        return 0.0


def head_sharpness_score(crop_rgb, eye, vis, beak=None,
                         box_size: int = 0) -> float | None:
    """头部锐度(SuperPicky _calculate_head_sharpness 正常路径)。

    crop_rgb: 裁剪(HxWx3 RGB); eye=(ex,ey) 裁剪内归一化坐标;
    vis: 眼可见度; beak=(bx,by)|None(可见度不足时上游已给 None);
    box_size: 传入的鸟框长边(像素), 无喙时定半径用。
    eye 为 None / vis<0.3 → 返回 None(调用方走整框回退); 异常 → None。"""
    try:
        if eye is None or vis is None or vis < VISIBILITY_THRESHOLD:
            return None
        img = np.asarray(crop_rgb)
        if img.ndim < 2 or img.size == 0:
            return None
        h, w = img.shape[:2]
        ex_px, ey_px = int(eye[0] * w), int(eye[1] * h)
        if beak is not None:
            bx_px, by_px = int(beak[0] * w), int(beak[1] * h)
            radius = int(math.hypot(ex_px - bx_px, ey_px - by_px)
                         * RADIUS_MULTIPLIER)
        elif box_size and box_size > 0:
            radius = int(box_size * NO_BEAK_RADIUS_RATIO)
        else:
            radius = int(max(w, h) * NO_BEAK_RADIUS_RATIO)
        radius = max(10, min(radius, min(w, h) // 2))
        return tenengrad_score(img, circle_mask(h, w, ex_px, ey_px, radius))
    except Exception:
        return None


def head_sharpness_full(crop_rgb, left_eye, right_eye, beak,
                        left_eye_vis, right_eye_vis, beak_vis,
                        box_size: int = 0) -> float | None:
    """头部锐度(SuperPicky V4.8 `_calculate_head_sharpness` 完整三条路径)。

    自动评星的三态口径:
    · 双眼都可见(任一 >=0.3): 正常路径; 两眼都可见时选离喙更远的那只眼;
    · 双眼都不可见(<0.3, low_visibility): 用可见度较高的眼作 fallback,
      同一套圆形 Sobel 算法, 结果 ×0.8 惩罚(不归零误杀);
    · 有喙且可见: 半径=眼喙距×1.2; 否则半径=鸟框长边×0.15(最后回退
      裁剪长边×0.15), 半径 clamp [10, min(w,h)//2]。
    返回 0–1000 的头部锐度(未乘 ISO 系数, 由调用方乘 iso_sharpness_factor);
    输入无效/异常返回 None。detection_failed 由调用方在进入本函数前拦截,
    本函数不把失败折算成 0 可见度。
    """
    try:
        if crop_rgb is None:
            return None
        img = np.asarray(crop_rgb)
        if img.ndim < 2 or img.size == 0:
            return None
        h, w = img.shape[:2]
        if h <= 0 or w <= 0:
            return None
        bv = float(beak_vis) if beak_vis is not None else 0.0
        lv = float(left_eye_vis) if left_eye_vis is not None else 0.0
        rv = float(right_eye_vis) if right_eye_vis is not None else 0.0

        def _px(pt):
            return int(float(pt[0]) * w), int(float(pt[1]) * h)

        def _radius(eye_px, beak_pt, use_beak):
            if use_beak and beak_pt is not None:
                bx, by = _px(beak_pt)
                return int(math.hypot(eye_px[0] - bx, eye_px[1] - by)
                           * RADIUS_MULTIPLIER)
            if box_size and box_size > 0:
                return int(box_size * NO_BEAK_RADIUS_RATIO)
            return int(max(w, h) * NO_BEAK_RADIUS_RATIO)

        if lv < VISIBILITY_THRESHOLD and rv < VISIBILITY_THRESHOLD:
            # low_visibility 兜底: 用置信度较高的眼 + 同一套圆掩码, ×0.8
            eye = left_eye if lv >= rv else right_eye
            eye_px = _px(eye)
            radius = _radius(eye_px, beak, bv >= VISIBILITY_THRESHOLD)
            radius = max(10, min(radius, min(w, h) // 2))
            mask = circle_mask(h, w, eye_px[0], eye_px[1], radius)
            return tenengrad_score(img, mask) * LOW_VIS_PENALTY

        if lv >= VISIBILITY_THRESHOLD and rv >= VISIBILITY_THRESHOLD:
            left_dist = math.hypot(left_eye[0] - beak[0], left_eye[1] - beak[1])
            right_dist = math.hypot(right_eye[0] - beak[0],
                                    right_eye[1] - beak[1])
            eye = left_eye if left_dist >= right_dist else right_eye
        elif lv >= VISIBILITY_THRESHOLD:
            eye = left_eye
        else:
            eye = right_eye
        eye_px = _px(eye)
        radius = _radius(eye_px, beak, bv >= VISIBILITY_THRESHOLD)
        radius = max(10, min(radius, min(w, h) // 2))
        mask = circle_mask(h, w, eye_px[0], eye_px[1], radius)
        return tenengrad_score(img, mask)
    except Exception:
        return None


def photo_sharpness(image_rgb, box, iso=None, detector=None) -> float | None:
    """整张照片的清晰度分: 主鸟框外扩 15% 裁剪 → 头部锐度(有眼点)或
    整框 Tenengrad(回退), 最后乘 ISO 折算。任何异常返回 None。

    image_rgb: 原图 RGB 数组(load_rgb 的输出, 坐标与识别框一致);
    box: 主鸟框 [x1,y1,x2,y2] 原图像素坐标;
    detector: app.ai.keypoints.KeyPointDetector(可 None=直接回退)。"""
    try:
        if image_rgb is None or box is None:
            return None
        img = np.asarray(image_rgb)
        if img.ndim < 2 or img.size == 0 or len(box) < 4:
            return None
        ih, iw = img.shape[:2]
        x1, y1, x2, y2 = (float(box[0]), float(box[1]),
                          float(box[2]), float(box[3]))
        bw, bh = x2 - x1, y2 - y1
        if bw <= 0 or bh <= 0:
            return None
        pad = int(max(bw, bh) * PAD_RATIO)
        cx1 = max(0, int(x1) - pad)
        cy1 = max(0, int(y1) - pad)
        cx2 = min(iw, int(x2) + pad)
        cy2 = min(ih, int(y2) + pad)
        if cx2 - cx1 < 8 or cy2 - cy1 < 8:
            return None
        crop = img[cy1:cy2, cx1:cx2]
        score = None
        if detector is not None:
            det = None
            try:
                det = detector.detect(crop)
            except Exception:
                det = None
            if det is not None:
                eye, vis, beak = det
                score = head_sharpness_score(
                    crop, eye, vis, beak,
                    box_size=max(crop.shape[0], crop.shape[1]))
        if score is None:
            score = tenengrad_score(crop, None)   # 整框回退
        return float(score) * iso_sharpness_factor(iso)
    except Exception:
        return None
