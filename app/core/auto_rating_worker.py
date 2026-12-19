# -*- coding: utf-8 -*-
"""自动评星后台任务(照搬 SuperPicky V2 行为, D8 新增字段):
· 指标采集: 用现有识别框 box_json 裁剪鸟区 → CUB-200 关键点(眼/喙 + 可见度)
  → 头部锐度(SuperPicky keypoint_detector + iso_sharpness, 含低可见度 ×0.8)
  + 鸟裁剪区 TOPIQ(复用现有美学模型, 写 crop_aesthetic, 不覆盖整图 aesthetic);
· 三态: detection_failed(模型缺失/输入为空/推理异常/超时) → 不评分、可重试,
  绝不折算成 0 可见度或 angle_poor; low_visibility(双眼<0.3) → 头部锐度
  ×0.8 兜底; visible(≥0.3) → 正常;
· 批内定星: `assign_ratings` 纯函数; 结果写 photos.auto_rating/auto_reason/
  eye_vis/beak_vis/head_sharpness/crop_aesthetic; 不碰 rating/aesthetic/sharpness;
· 快照不可变: 只处理 auto_rating IS NULL 的行(新导入批或未评分重试), 已有
  auto_rating 的旧照片不重算。
"""
from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ..db import Library
from .auto_rating import (
    MIN_CONFIDENCE, PhotoMetricsV2, STATE_DETECTION_FAILED,
    STATE_VISIBLE, assign_ratings, classify_keypoint_state,
    REASON_DETECTION_FAILED,
)
from .sharpness import PAD_RATIO, head_sharpness_full, iso_sharpness_factor

KEYPOINT_MODEL_FILE = "cub200_keypoint.onnx"
AESTHETIC_MODEL_FILE = "AestheticTOPIQ_fp16.onnx"
KEYPOINT_TIMEOUT_S = 30.0     # 关键点单张推理超时 → detection_failed
MAX_WORKERS = 4               # 解码 + CPU 推理并行度(onnxruntime 释放 GIL)
PROGRESS_EVERY = 5
_UNSET = object()


def parse_box(box_json):
    """识别框 JSON → [x1,y1,x2,y2] 浮点列表; 无效返回 None。"""
    if not box_json:
        return None
    try:
        obj = json.loads(box_json) if isinstance(box_json, str) else box_json
    except (TypeError, ValueError):
        return None
    if isinstance(obj, dict):
        try:
            obj = [obj["x1"], obj["y1"], obj["x2"], obj["y2"]]
        except (KeyError, TypeError):
            return None
    if not isinstance(obj, (list, tuple)) or len(obj) < 4:
        return None
    try:
        x1, y1, x2, y2 = (float(obj[0]), float(obj[1]),
                          float(obj[2]), float(obj[3]))
    except (TypeError, ValueError):
        return None
    if x2 <= x1 or y2 <= y1:
        return None
    return [x1, y1, x2, y2]


def bird_crop(img, box, pad_ratio: float = PAD_RATIO):
    """按识别框外扩 15% 裁剪鸟区(与 core/sharpness.photo_sharpness 同参),
    越界夹到图内; 裁剪过小/无效抛 ValueError。"""
    if img is None:
        raise ValueError("empty image")
    h, w = img.shape[:2]
    if h <= 0 or w <= 0:
        raise ValueError("empty image")
    x1, y1, x2, y2 = (float(box[0]), float(box[1]),
                      float(box[2]), float(box[3]))
    bw, bh = x2 - x1, y2 - y1
    if bw <= 0 or bh <= 0:
        raise ValueError("invalid box")
    pad = int(max(bw, bh) * pad_ratio)
    cx1 = max(0, int(x1) - pad)
    cy1 = max(0, int(y1) - pad)
    cx2 = min(w, int(x2) + pad)
    cy2 = min(h, int(y2) + pad)
    if cx2 - cx1 < 8 or cy2 - cy1 < 8:
        raise ValueError("crop too small")
    return img[cy1:cy2, cx1:cx2]


def detect_keypoints(detector, crop_rgb, timeout_s: float = KEYPOINT_TIMEOUT_S):
    """关键点推理三态(仅返回并分类, 不把失败折算成可见度 0)。

    返回 (state, kp_dict|None):
    · detection_failed: detector 缺失/模型未加载/输入为空/推理异常/超时;
    · visible / low_visibility: 按 classify_keypoint_state 分类。
    """
    if crop_rgb is None or getattr(crop_rgb, "size", 0) == 0:
        return STATE_DETECTION_FAILED, None
    if detector is None:
        return STATE_DETECTION_FAILED, None
    try:
        avail = getattr(detector, "available", None)
        if callable(avail) and not avail():
            return STATE_DETECTION_FAILED, None
    except Exception:
        return STATE_DETECTION_FAILED, None
    try:
        if timeout_s and float(timeout_s) > 0:
            box = {}

            def _work():
                try:
                    box["kp"] = detector.detect_full(crop_rgb)
                except BaseException as exc:   # noqa: BLE001 - 任何异常都标记失败
                    box["err"] = exc

            th = threading.Thread(target=_work, daemon=True,
                                  name="bt-keypoint-detect")
            th.start()
            th.join(float(timeout_s))
            if th.is_alive() or "err" in box or "kp" not in box:
                return STATE_DETECTION_FAILED, None
            kp = box["kp"]
        else:
            kp = detector.detect_full(crop_rgb)
    except Exception:
        return STATE_DETECTION_FAILED, None
    if not isinstance(kp, dict):
        return STATE_DETECTION_FAILED, None
    try:
        lv = float(kp["left_eye_vis"])
        rv = float(kp["right_eye_vis"])
        bv = float(kp["beak_vis"])
        # 坐标存在性校验(缺字段/类型错 = 推理结果异常)
        _ = kp["left_eye"], kp["right_eye"], kp["beak"]
    except (KeyError, TypeError, ValueError):
        return STATE_DETECTION_FAILED, None
    return classify_keypoint_state(lv, rv, bv), kp


def _failed_row(pid: int, filename: str, species, conf: float,
                crop_aesthetic=None) -> dict:
    return {
        "photo_id": pid,
        "metrics": PhotoMetricsV2(
            key=pid, filename=filename, detected=True, confidence=conf,
            species=species, detection_ok=False,
            keypoint_state=STATE_DETECTION_FAILED),
        "eye_vis": None, "beak_vis": None, "head_sharpness": None,
        "crop_aesthetic": crop_aesthetic,
        "state": STATE_DETECTION_FAILED,
    }


def compute_row_metrics(row: dict, detector, scorer,
                        timeout_s: float = KEYPOINT_TIMEOUT_S) -> dict:
    """单张照片采集 V2 指标。

    row: pending_auto_rating() 的行字段; detector/scorer 需提供
    available()/detect_full(crop) 与 score_rgb(crop) 接口(可为 None)。
    返回 {photo_id, metrics: PhotoMetricsV2, eye_vis, beak_vis,
          head_sharpness, crop_aesthetic, state}。
    """
    pid = int(row["id"])
    path = str(row.get("path") or "")
    filename = Path(path.replace("\\", "/")).name if path else ""
    species = row.get("species_code")
    conf_raw = row.get("confidence")
    try:
        conf = float(conf_raw) if conf_raw is not None else 0.0
    except (TypeError, ValueError):
        conf = 0.0

    # 硬门槛不需要图像分析: 无鸟 / 低置信度直接给出终局指标
    if not species:
        return {
            "photo_id": pid,
            "metrics": PhotoMetricsV2(
                key=pid, filename=filename, detected=False, confidence=0.0,
                species=None),
            "eye_vis": None, "beak_vis": None, "head_sharpness": None,
            "crop_aesthetic": None, "state": STATE_VISIBLE,
        }
    if conf_raw is None or conf < MIN_CONFIDENCE:
        return {
            "photo_id": pid,
            "metrics": PhotoMetricsV2(
                key=pid, filename=filename, detected=True, confidence=conf,
                species=species, detection_ok=True,
                keypoint_state=STATE_VISIBLE),
            "eye_vis": None, "beak_vis": None, "head_sharpness": None,
            "crop_aesthetic": None, "state": STATE_VISIBLE,
        }

    box = parse_box(row.get("box_json"))
    if box is None:
        return _failed_row(pid, filename, species, conf)
    try:
        from ..exif import load_rgb
        img = load_rgb(path)
    except Exception:
        return _failed_row(pid, filename, species, conf)
    try:
        crop = bird_crop(img, box)
    except Exception:
        return _failed_row(pid, filename, species, conf)

    state, kp = detect_keypoints(detector, crop, timeout_s=timeout_s)

    # 鸟裁剪区 TOPIQ 独立于关键点三态(模型在就尽量算; 失败保持 NULL)
    crop_aest = None
    if scorer is not None:
        try:
            crop_aest = scorer.score_rgb(crop)
        except Exception:
            crop_aest = None
    if crop_aest is not None:
        try:
            crop_aest = min(10.0, max(1.0, float(crop_aest)))
        except (TypeError, ValueError):
            crop_aest = None

    if state == STATE_DETECTION_FAILED or kp is None:
        return _failed_row(pid, filename, species, conf,
                           crop_aesthetic=crop_aest)

    lv = float(kp["left_eye_vis"])
    rv = float(kp["right_eye_vis"])
    bv = float(kp["beak_vis"])
    best_eye = max(lv, rv)
    raw_hs = head_sharpness_full(
        crop, kp["left_eye"], kp["right_eye"], kp["beak"],
        lv, rv, bv, box_size=int(max(box[2] - box[0], box[3] - box[1])))
    if raw_hs is None:
        raw_hs = 0.0
    try:
        iso_factor = iso_sharpness_factor(row.get("iso"))
    except Exception:
        iso_factor = 1.0
    head_sharpness = float(raw_hs) * float(iso_factor)
    burst_id = row.get("group_id") or None
    metrics = PhotoMetricsV2(
        key=pid, filename=filename, detected=True, confidence=conf,
        norm_sharpness=head_sharpness, topiq=crop_aest, best_eye=best_eye,
        beak_vis=bv, burst_id=burst_id, species=species,
        detection_ok=True, keypoint_state=state)
    return {
        "photo_id": pid, "metrics": metrics,
        "eye_vis": best_eye, "beak_vis": bv,
        "head_sharpness": head_sharpness,
        "crop_aesthetic": crop_aest, "state": state,
    }


def _make_detector(assets_dir: Path):
    model = Path(assets_dir) / "models" / KEYPOINT_MODEL_FILE
    if not model.exists():
        return None, True
    try:
        from ..ai.keypoints import KeyPointDetector
        det = KeyPointDetector(model, use_gpu=False)
        if not det.available():
            return None, True
        return det, False
    except Exception:
        return None, True


def _make_scorer(assets_dir: Path):
    model = Path(assets_dir) / "models" / AESTHETIC_MODEL_FILE
    if not model.exists():
        return None, True
    try:
        from ..ai.aesthetic import AestheticScorer
        return AestheticScorer(model), False
    except Exception:
        return None, True


def run_auto_rating_batch(lib: Library, batch_id: int, assets_dir,
                          *, detector=_UNSET, scorer=_UNSET,
                          timeout_s: float = KEYPOINT_TIMEOUT_S,
                          progress_cb=None, stop_cb=None) -> dict:
    """对导入批执行一次自动评星(同步, 供 worker/测试调用)。

    只处理批内 auto_rating IS NULL 的照片(新导入批, 或 detection_failed
    未评分照片重试); 已有 auto_rating 的旧照片不动(快照不可变)。
    """
    rows = lib.pending_auto_rating(int(batch_id))
    total = len(rows)
    out = {"batch_id": int(batch_id), "done": 0, "ok": 0, "failed": 0,
           "detection_failed": 0, "missing_model": False,
           "missing_aesthetic": False, "total": total}
    if not rows:
        return out

    if detector is _UNSET:
        detector, out["missing_model"] = _make_detector(Path(assets_dir))
    elif detector is None:
        out["missing_model"] = True
    if scorer is _UNSET:
        scorer, out["missing_aesthetic"] = _make_scorer(Path(assets_dir))
    elif scorer is None:
        out["missing_aesthetic"] = True
    # 预热关键点 session(与 SharpnessWorker 同法: 避免线程池首波并发
    # 同时 _load 各建一个 session); 加载失败按模型缺失处理。
    if detector is not None:
        _load = getattr(detector, "_load", None)
        if callable(_load):
            try:
                _load()
            except Exception:
                detector = None
                out["missing_model"] = True

    # 连拍组: 本批新照片 group_id 可能尚未由 BurstWorker 写入, 在批内用
    # 现成 core.burst.group_bursts 算一份本地分组(只读时间/鸟种/dHash,
    # 不写 group_id), 让 V2 的「连拍组 3★ 最多 2 张」导入后立即生效。
    if any(not r.get("group_id") for r in rows):
        try:
            from .burst import group_bursts
            batch_rows = [{"id": int(r["id"]),
                           "taken_at": r.get("taken_at"),
                           "code": r.get("species_code")}
                          for r in rows if r.get("species_code")]
            local_bursts = group_bursts(batch_rows, lambda pid: lib.phash_of(pid))
            for r in rows:
                if not r.get("group_id"):
                    gid = local_bursts.get(int(r["id"]))
                    if gid:
                        r["group_id"] = gid
        except Exception:
            pass

    def one(row):
        try:
            return compute_row_metrics(row, detector, scorer,
                                       timeout_s=timeout_s)
        except Exception:
            # 单张异常也按检测失败记录, 不拖垮整批
            pid = int(row.get("id") or 0)
            path = str(row.get("path") or "")
            return _failed_row(
                pid, Path(path.replace("\\", "/")).name if path else "",
                row.get("species_code"),
                float(row.get("confidence") or 0.0))

    outputs: list[dict] = []
    pos = 0
    chunk_size = MAX_WORKERS * 16
    while pos < total and not (stop_cb is not None and stop_cb()):
        chunk = rows[pos:pos + chunk_size]
        pos += len(chunk)
        with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(chunk))) as pool:
            for item in pool.map(one, chunk):
                outputs.append(item)
                if progress_cb is not None and len(outputs) % PROGRESS_EVERY == 0:
                    progress_cb(len(outputs), total)

    # 整批统一分配(快照内配额/小样本/并列/连拍封顶由纯函数决定)
    metrics_list = [o["metrics"] for o in outputs]
    results = assign_ratings(metrics_list) if metrics_list else {}

    for o in outputs:
        pid = int(o["photo_id"])
        res = results.get(pid)
        if res is None:
            res_rating = None
            reason = REASON_DETECTION_FAILED
        else:
            res_rating = res.rating
            reason = res.reason_key
        if res_rating is None:
            # detection_failed: 未评分、可重试; 不写 0 可见度
            lib.set_auto_rating_result(
                pid, eye_vis=o.get("eye_vis"), beak_vis=o.get("beak_vis"),
                head_sharpness=o.get("head_sharpness"),
                crop_aesthetic=o.get("crop_aesthetic"),
                auto_rating=None,
                auto_reason=reason or REASON_DETECTION_FAILED)
            out["failed"] += 1
            out["detection_failed"] += 1
        else:
            lib.set_auto_rating_result(
                pid, eye_vis=o.get("eye_vis"), beak_vis=o.get("beak_vis"),
                head_sharpness=o.get("head_sharpness"),
                crop_aesthetic=o.get("crop_aesthetic"),
                auto_rating=int(res_rating), auto_reason=reason)
            out["ok"] += 1
        out["done"] += 1
        if progress_cb is not None:
            progress_cb(out["done"], total)
    return out


class AutoRatingWorker(QThread):
    """自动评星后台线程(照 AestheticWorker/SharpnessWorker 模式)。"""
    progress = Signal(int, int)        # done, total
    finished_all = Signal(dict)        # run_auto_rating_batch 的汇总

    def __init__(self, lib: Library, batch_id: int, assets_dir,
                 timeout_s: float = KEYPOINT_TIMEOUT_S, parent=None):
        super().__init__(parent)
        self.lib = lib
        self.batch_id = int(batch_id)
        self.assets = Path(assets_dir)
        self.timeout_s = float(timeout_s)
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        res = None
        try:
            res = run_auto_rating_batch(
                self.lib, self.batch_id, self.assets,
                timeout_s=self.timeout_s,
                progress_cb=lambda d, n: self.progress.emit(d, n),
                stop_cb=lambda: self._stop)
        except Exception as exc:
            res = {"batch_id": self.batch_id, "done": 0, "ok": 0,
                   "failed": 0, "detection_failed": 0, "total": 0,
                   "missing_model": False, "missing_aesthetic": False,
                   "error": str(exc)}
        finally:
            try:
                self.lib.close_thread_conn()
            except Exception:
                pass
        try:
            self.finished_all.emit(res or {"batch_id": self.batch_id})
        except RuntimeError:
            pass
