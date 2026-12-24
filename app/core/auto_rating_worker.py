# -*- coding: utf-8 -*-
"""自动评星后台任务(照搬 SuperPicky V2 行为, D8 新增字段):
· 指标采集: 用现有识别框 box_json 裁剪鸟区 → CUB-200 关键点(眼/喙 + 可见度)
  → 头部锐度(SuperPicky keypoint_detector + iso_sharpness, 含低可见度 ×0.8)
  + 鸟裁剪区 TOPIQ(复用现有美学模型, 写 crop_aesthetic, 不覆盖整图 aesthetic);
· 识别状态前置: 没有 species_code ≠ 确认无鸟; 区分明确无鸟(rec_fail>=3 且
  无记录, 终态 -1)/尚未识别(rec_fail=0)/识别失败(0<rec_fail<3)/结果不完整
  (有记录但无 rank=1 鸟种/无框等未知), 后三者不写 -1、保持可重试;
· 三态: detection_failed(模型缺失/输入为空/推理异常/超时) → 不评分、可重试,
  绝不折算成 0 可见度或 angle_poor; low_visibility(双眼<0.3) → 头部锐度
  ×0.8 兜底; visible(≥0.3) → 正常;
· 指标完整性: crop_aesthetic 缺失/非法不得伪装成正常评分(不得按 0 算百分位);
  auto_rating 保持 NULL、auto_reason=incomplete_metrics, 指标补齐后可重算;
· 批内定星: `assign_ratings` 纯函数; 正式评分须指标完整; 批次内只要有指标
  不完整的候选(或停止未处理完), 池内评分暂不冻结(auto_reason=batch_incomplete),
  重试时按完整候选集合统一计算, 配额不因重试子集变化; 终局硬门槛(无鸟/
  角度/锐度/美学淘汰)可独立写入; 低置信(物种未确认)不早退——照常计算并落库
  技术指标, 结果标记为未评估(auto_rating=NULL, auto_reason=low_confidence),
  不进入排序池/不占配额/不阻塞批次; 人工确认物种后按指标重评;
  已有 auto_rating 的旧照片不重算(快照不可变);
· 结果完整回传: status=complete/partial/incomplete/model_unavailable/failed/
  empty 与 missing_model/missing_aesthetic/model_error/aesthetic_error 等字段,
  供导入小结区分完整成功/部分成功/未完成/模型不可用/失败。
"""
from __future__ import annotations

import json
import math
import queue
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ..db import Library
from .auto_rating import (
    MIN_CONFIDENCE, PhotoMetricsV2, STATE_DETECTION_FAILED,
    STATE_VISIBLE, REASON_LOW_CONFIDENCE, REASON_NO_BIRD,
    REASON_DETECTION_FAILED,
    REASON_INCOMPLETE_METRICS, REASON_BATCH_INCOMPLETE,
    REASON_NOT_RECOGNIZED, REASON_RECOGNITION_FAILED,
    REASON_RESULT_INCOMPLETE, assign_ratings, classify_keypoint_state,
    classify_recognition_state, gate_photo, metrics_complete,
)
from .sharpness import PAD_RATIO, head_sharpness_full, iso_sharpness_factor

KEYPOINT_MODEL_FILE = "cub200_keypoint.onnx"
AESTHETIC_MODEL_FILE = "AestheticTOPIQ_fp16.onnx"
KEYPOINT_TIMEOUT_S = 30.0     # 关键点单张推理超时 → detection_failed
MAX_WORKERS = 4               # 解码 + CPU 推理并行度(onnxruntime 释放 GIL)
PROGRESS_EVERY = 5
STOP_POLL_S = 0.02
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
    if not all(math.isfinite(v) for v in (x1, y1, x2, y2)):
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


# ---------------------------------------------------------------- 有界推理池
class _DetectTask:
    __slots__ = ("fn", "cancel", "done", "result", "error")

    def __init__(self, fn):
        self.fn = fn
        self.cancel = threading.Event()
        self.done = threading.Event()
        self.result = None
        self.error = None


class _BoundedDaemonPool:
    """固定线程数的守护线程池: 超时任务不累积新线程、不阻塞进程退出。

    提交前先占一个槽位(并发上限=max_workers); 超时/停止只置 cancel 并
    返回, 运行中的 C 扩展推理无法强杀, 但它继续占槽, 后续提交不会无限
    新建线程; 排队未开始的任务会在轮到时直接跳过并释放槽位。
    """

    def __init__(self, max_workers: int):
        self.max_workers = max(1, int(max_workers))
        self._q: queue.Queue = queue.Queue()
        self._slots = threading.Semaphore(self.max_workers)
        self._lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        self._started = False

    def _ensure_threads(self):
        with self._lock:
            if self._started:
                return
            self._started = True
            for i in range(self.max_workers):
                th = threading.Thread(
                    target=self._worker, daemon=True,
                    name=f"bt-keypoint-{i}")
                th.start()
                self._threads.append(th)

    def _worker(self):
        while True:
            task = self._q.get()
            try:
                if task is None:
                    return
                if task.cancel.is_set():
                    task.done.set()
                    continue
                try:
                    task.result = task.fn()
                except BaseException as exc:   # noqa: BLE001
                    task.error = exc
                finally:
                    task.done.set()
            finally:
                self._q.task_done()
                if task is not None:
                    self._slots.release()

    def run(self, fn, timeout_s=None, stop_cb=None):
        """返回 (status, value): ok/error/timeout/cancelled。"""
        self._ensure_threads()
        deadline = None
        if timeout_s is not None:
            try:
                ts = float(timeout_s)
            except (TypeError, ValueError):
                ts = 0.0
            if ts > 0:
                deadline = time.monotonic() + ts

        def _stopped():
            if stop_cb is None:
                return False
            try:
                return bool(stop_cb())
            except Exception:
                return False

        while not self._slots.acquire(timeout=STOP_POLL_S):
            if _stopped():
                return "cancelled", None
            if deadline is not None and time.monotonic() >= deadline:
                return "timeout", None
        if _stopped():
            self._slots.release()
            return "cancelled", None
        task = _DetectTask(fn)
        self._q.put(task)
        while True:
            if task.done.wait(STOP_POLL_S):
                if task.error is not None:
                    return "error", task.error
                return "ok", task.result
            if _stopped():
                task.cancel.set()
                return "cancelled", None
            if deadline is not None and time.monotonic() >= deadline:
                task.cancel.set()
                return "timeout", None


_KEYPOINT_POOL = None
_KEYPOINT_POOL_LOCK = threading.Lock()


def _get_keypoint_pool() -> _BoundedDaemonPool:
    global _KEYPOINT_POOL
    if _KEYPOINT_POOL is None:
        with _KEYPOINT_POOL_LOCK:
            if _KEYPOINT_POOL is None:
                _KEYPOINT_POOL = _BoundedDaemonPool(MAX_WORKERS)
    return _KEYPOINT_POOL


def _validate_keypoint_dict(kp):
    """校验关键点输出结构/类型/数值范围; 异常返回 None(=推理失败)。"""
    if not isinstance(kp, dict):
        return None
    tol = 1e-4
    out: dict = {}
    try:
        for name in ("left_eye", "right_eye", "beak"):
            pt = kp[name]
            if not isinstance(pt, (list, tuple)) or len(pt) != 2:
                return None
            x, y = float(pt[0]), float(pt[1])
            if not (math.isfinite(x) and math.isfinite(y)):
                return None
            if not (-tol <= x <= 1.0 + tol) or not (-tol <= y <= 1.0 + tol):
                return None
            out[name] = (min(1.0, max(0.0, x)), min(1.0, max(0.0, y)))
        for name in ("left_eye_vis", "right_eye_vis", "beak_vis"):
            v = kp[name]
            if isinstance(v, bool):
                return None
            v = float(v)
            if not math.isfinite(v) or not (-tol <= v <= 1.0 + tol):
                return None
            out[name] = min(1.0, max(0.0, v))
    except (KeyError, TypeError, ValueError):
        return None
    return out


def detect_keypoints(detector, crop_rgb, timeout_s: float = KEYPOINT_TIMEOUT_S,
                     stop_cb=None):
    """关键点推理三态(仅返回并分类, 不把失败折算成可见度 0)。

    返回 (state, kp_dict|None):
    · detection_failed: detector 缺失/模型未加载/输入为空/推理异常/超时/
      输出结构或数值非法;
    · visible / low_visibility: 按 classify_keypoint_state 分类。
    推理在有界守护线程池中执行, 超时不新建/累积线程; stop_cb 可中断等待。
    """
    if stop_cb is not None:
        try:
            if stop_cb():
                return STATE_DETECTION_FAILED, None
        except Exception:
            pass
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
        status, val = _get_keypoint_pool().run(
            lambda: detector.detect_full(crop_rgb),
            timeout_s=timeout_s, stop_cb=stop_cb)
    except Exception:
        return STATE_DETECTION_FAILED, None
    if status != "ok":
        return STATE_DETECTION_FAILED, None
    kp = _validate_keypoint_dict(val)
    if kp is None:
        return STATE_DETECTION_FAILED, None
    return (classify_keypoint_state(
        kp["left_eye_vis"], kp["right_eye_vis"], kp["beak_vis"]), kp)


def _failed_row(pid: int, filename: str, species, conf: float,
                crop_aesthetic=None, *, reason=None, state=None,
                needs_metrics: bool = True, cancelled: bool = False,
                species_confirmed: bool = False) -> dict:
    reason = reason or REASON_DETECTION_FAILED
    return {
        "photo_id": pid,
        "metrics": PhotoMetricsV2(
            key=pid, filename=filename, detected=True, confidence=conf,
            species=species, detection_ok=False, topiq=crop_aesthetic,
            keypoint_state=STATE_DETECTION_FAILED,
            species_confirmed=species_confirmed),
        "eye_vis": None, "beak_vis": None, "head_sharpness": None,
        "crop_aesthetic": crop_aesthetic,
        "state": state or STATE_DETECTION_FAILED,
        "reason": reason,
        "needs_metrics": bool(needs_metrics),
        "incomplete": True,
        "cancelled": bool(cancelled),
    }


def _score_crop(scorer, crop):
    """鸟裁剪区 TOPIQ: None/异常/非数值/NaN/Inf/超 1~10 值域 → None。"""
    if scorer is None:
        return None
    try:
        val = scorer.score_rgb(crop)
    except Exception:
        return None
    if val is None or isinstance(val, bool):
        return None
    try:
        x = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x) or not (1.0 <= x <= 10.0):
        return None
    return x


def _row_needs_image(row: dict) -> bool:
    """是否需要（或应尽量）跑图像分析采集技术指标。

    低置信不再跳过图像分析: 技术指标不依赖物种确认, 能算的先算并落库
    (auto_rating 仍按低置信/已确认物种决定是否进入评分池)。confidence
    缺失按低置信处理; 非数值/NaN/Inf 由 compute_row_metrics 判指标不完整,
    不跑图像。"""
    if not row.get("species_code"):
        return False
    conf_raw = row.get("confidence")
    if conf_raw is None:
        return True
    try:
        conf = float(conf_raw)
    except (TypeError, ValueError):
        # compute_row_metrics 对非数值置信度按 0.0(低置信)继续采集指标
        return True
    return math.isfinite(conf)


def _reuse_row_metrics(row: dict):
    """已有四项齐全有效指标时直接复用(不读图不跑模型), 返回与
    compute_row_metrics 同结构的输出; 不满足复用条件返回 None(走正常推理)。

    复用条件: 有 rank=1 生效鸟种、置信度有效、四项指标齐全有效。
    低置信照片的指标同样复用(仍由 gate_photo 判为未评估, 除非物种已确认);
    复用与重算走同一套 gate_photo/assign_ratings 判定, 不加新评分逻辑。
    """
    species = row.get("species_code")
    if not species:
        return None
    conf_raw = row.get("confidence")
    try:
        conf = float(conf_raw) if conf_raw is not None else 0.0
    except (TypeError, ValueError):
        return None
    if not math.isfinite(conf):
        return None
    if not metrics_complete(row.get("eye_vis"), row.get("beak_vis"),
                            row.get("head_sharpness"),
                            row.get("crop_aesthetic")):
        return None
    ev = float(row["eye_vis"])
    bv = float(row["beak_vis"])
    hs = float(row["head_sharpness"])
    ca = float(row["crop_aesthetic"])
    pid = int(row["id"])
    path = str(row.get("path") or "")
    filename = Path(path.replace("\\", "/")).name if path else ""
    state = classify_keypoint_state(ev, ev, bv)
    metrics = PhotoMetricsV2(
        key=pid, filename=filename, detected=True, confidence=conf,
        norm_sharpness=hs, topiq=ca, best_eye=ev, beak_vis=bv,
        burst_id=(row.get("group_id") or None), species=species,
        detection_ok=True, keypoint_state=state,
        species_confirmed=bool(row.get("confirmed_code")))
    return {
        "photo_id": pid, "metrics": metrics,
        "eye_vis": ev, "beak_vis": bv, "head_sharpness": hs,
        "crop_aesthetic": ca, "state": state, "reason": "",
        "needs_metrics": True, "incomplete": False, "cancelled": False,
        "reused_metrics": True,
    }


def _persist_metrics_checkpoint(lib: Library, o: dict):
    """照片级断点: 单张完成即落指标(不写 auto_rating/auto_reason)。

    四项全空(未算出任何指标)时不写, 避免覆盖此前已有部分指标; 异常静默
    (最终结果仍会在批收尾统一写)。绝不碰 rating/pick。
    """
    vals = (o.get("eye_vis"), o.get("beak_vis"), o.get("head_sharpness"),
            o.get("crop_aesthetic"))
    if all(v is None for v in vals):
        return
    try:
        lib.set_auto_rating_metrics(
            int(o["photo_id"]),
            eye_vis=o.get("eye_vis"), beak_vis=o.get("beak_vis"),
            head_sharpness=o.get("head_sharpness"),
            crop_aesthetic=o.get("crop_aesthetic"))
    except Exception:
        pass


def compute_row_metrics(row: dict, detector, scorer,
                        timeout_s: float = KEYPOINT_TIMEOUT_S,
                        stop_cb=None) -> dict:
    """单张照片采集 V2 指标。

    row: pending_auto_rating() 的行字段; detector/scorer 需提供
    available()/detect_full(crop) 与 score_rgb(crop) 接口(可为 None)。
    返回 {photo_id, metrics: PhotoMetricsV2, eye_vis, beak_vis,
          head_sharpness, crop_aesthetic, state, reason,
          needs_metrics, incomplete, cancelled}。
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
    conf_invalid = not math.isfinite(conf)
    if conf_invalid:
        conf = 0.0

    # ---- 识别状态前置: 没有 species_code 不等于确认无鸟 ----
    if not species:
        rec_state = classify_recognition_state(
            species, row.get("rec_fail"), row.get("n_records"))
        if rec_state == "no_bird":
            metrics = PhotoMetricsV2(
                key=pid, filename=filename, detected=False, confidence=0.0,
                species=None, detection_ok=True, keypoint_state=STATE_VISIBLE)
            return {
                "photo_id": pid, "metrics": metrics,
                "eye_vis": None, "beak_vis": None, "head_sharpness": None,
                "crop_aesthetic": None, "state": STATE_VISIBLE,
                "reason": REASON_NO_BIRD, "needs_metrics": False,
                "incomplete": False, "cancelled": False,
            }
        reason = {
            "not_recognized": REASON_NOT_RECOGNIZED,
            "recognition_failed": REASON_RECOGNITION_FAILED,
            "result_incomplete": REASON_RESULT_INCOMPLETE,
        }.get(rec_state, REASON_RESULT_INCOMPLETE)
        metrics = PhotoMetricsV2(
            key=pid, filename=filename, detected=True, confidence=conf,
            species=None, detection_ok=False,
            keypoint_state=STATE_DETECTION_FAILED)
        return {
            "photo_id": pid, "metrics": metrics,
            "eye_vis": None, "beak_vis": None, "head_sharpness": None,
            "crop_aesthetic": None, "state": rec_state,
            "reason": reason, "needs_metrics": False,
            "incomplete": True, "cancelled": False,
        }

    # H: 置信度缺失/非数值是“指标不完整未知”, 不伪装成正常评分
    if conf_raw is not None and conf_invalid:
        metrics = PhotoMetricsV2(
            key=pid, filename=filename, detected=True, confidence=0.0,
            species=species, detection_ok=False,
            keypoint_state=STATE_DETECTION_FAILED)
        return {
            "photo_id": pid, "metrics": metrics,
            "eye_vis": None, "beak_vis": None, "head_sharpness": None,
            "crop_aesthetic": None, "state": "incomplete_metrics",
            "reason": REASON_INCOMPLETE_METRICS, "needs_metrics": False,
            "incomplete": True, "cancelled": False,
        }

    # 低置信不再早退: 技术指标不依赖物种确认, 照常跑图像分析并落库;
    # 结果由 gate_photo/批收尾标为未评估(NULL/low_confidence), 不进入评分池。
    species_confirmed = bool(row.get("confirmed_code"))

    def _cos():
        if stop_cb is None:
            return False
        try:
            return bool(stop_cb())
        except Exception:
            return False

    def _fail(reason=None, crop_aesthetic=None, cancelled=False):
        return _failed_row(pid, filename, species, conf, crop_aesthetic,
                           reason=reason, cancelled=cancelled,
                           species_confirmed=species_confirmed)

    box = parse_box(row.get("box_json"))
    if box is None:
        return _fail()
    try:
        from ..exif import load_rgb
        img = load_rgb(path)
    except Exception:
        return _fail()
    try:
        crop = bird_crop(img, box)
    except Exception:
        return _fail()

    if _cos():
        return _fail(reason=REASON_BATCH_INCOMPLETE, cancelled=True)

    state, kp = detect_keypoints(detector, crop, timeout_s=timeout_s,
                                 stop_cb=stop_cb)
    if _cos():
        return _fail(reason=REASON_BATCH_INCOMPLETE, cancelled=True)

    # 鸟裁剪区 TOPIQ 独立于关键点三态(模型在就尽量算; 失败保持 NULL)
    crop_aest = _score_crop(scorer, crop)

    if state == STATE_DETECTION_FAILED or kp is None:
        return _fail(crop_aesthetic=crop_aest)

    lv = float(kp["left_eye_vis"])
    rv = float(kp["right_eye_vis"])
    bv = float(kp["beak_vis"])
    best_eye = max(lv, rv)
    try:
        raw_hs = head_sharpness_full(
            crop, kp["left_eye"], kp["right_eye"], kp["beak"],
            lv, rv, bv, box_size=int(max(box[2] - box[0], box[3] - box[1])))
    except Exception:
        raw_hs = None
    if raw_hs is None:
        return _fail(crop_aesthetic=crop_aest,
                     reason=REASON_INCOMPLETE_METRICS)
    try:
        raw_hs = float(raw_hs)
    except (TypeError, ValueError):
        raw_hs = float("nan")
    if not math.isfinite(raw_hs) or raw_hs < 0:
        return _fail(crop_aesthetic=crop_aest,
                     reason=REASON_INCOMPLETE_METRICS)
    try:
        iso_factor = iso_sharpness_factor(row.get("iso"))
    except Exception:
        iso_factor = 1.0
    try:
        iso_factor = float(iso_factor)
    except (TypeError, ValueError):
        iso_factor = 1.0
    if not math.isfinite(iso_factor) or iso_factor <= 0:
        iso_factor = 1.0
    head_sharpness = raw_hs * iso_factor
    burst_id = row.get("group_id") or None
    metrics = PhotoMetricsV2(
        key=pid, filename=filename, detected=True, confidence=conf,
        norm_sharpness=head_sharpness, topiq=crop_aest, best_eye=best_eye,
        beak_vis=bv, burst_id=burst_id, species=species,
        detection_ok=True, keypoint_state=state,
        species_confirmed=species_confirmed)
    if crop_aest is None:
        # 指标不完整: 保留已算出的部分指标, 但不写正式评分; 指标补齐可重算
        return {
            "photo_id": pid, "metrics": metrics,
            "eye_vis": best_eye, "beak_vis": bv,
            "head_sharpness": head_sharpness,
            "crop_aesthetic": None, "state": state,
            "reason": REASON_INCOMPLETE_METRICS,
            "needs_metrics": True, "incomplete": True,
            "cancelled": False,
        }
    return {
        "photo_id": pid, "metrics": metrics,
        "eye_vis": best_eye, "beak_vis": bv,
        "head_sharpness": head_sharpness,
        "crop_aesthetic": crop_aest, "state": state,
        "reason": "", "needs_metrics": True,
        "incomplete": False, "cancelled": False,
    }


def _model_asset_info(model_path: Path):
    from ..ai.keypoints import missing_model_assets
    missing = missing_model_assets(model_path)
    if missing:
        return {"missing": True, "error": "", "missing_files": missing}
    return {"missing": False, "error": "", "missing_files": []}


def _make_detector(assets_dir: Path):
    """返回 (detector, info); info 区分模型缺失与加载失败。"""
    model = Path(assets_dir) / "models" / KEYPOINT_MODEL_FILE
    info = _model_asset_info(model)
    if info["missing"]:
        return None, info
    try:
        from ..ai.keypoints import KeyPointDetector
        det = KeyPointDetector(model, use_gpu=False)
        if not det.available():
            info = {"missing": True, "error": "",
                    "missing_files": det.missing_assets()}
            return None, info
        det._load()   # 验证真正能加载(区分“缺失”与“加载失败”)
        return det, info
    except Exception as exc:
        return None, {"missing": False,
                      "error": f"{type(exc).__name__}: {exc}",
                      "missing_files": []}


def _make_scorer(assets_dir: Path):
    """返回 (scorer, info); info 区分模型缺失与加载失败。"""
    model = Path(assets_dir) / "models" / AESTHETIC_MODEL_FILE
    info = _model_asset_info(model)
    if info["missing"]:
        return None, info
    try:
        from ..ai.aesthetic import AestheticScorer
        return AestheticScorer(model), info
    except Exception as exc:
        return None, {"missing": False,
                      "error": f"{type(exc).__name__}: {exc}",
                      "missing_files": []}


def _base_result(batch_id: int) -> dict:
    return {
        "batch_id": int(batch_id), "done": 0, "ok": 0, "failed": 0,
        "unevaluated": 0,
        "detection_failed": 0, "incomplete_metrics": 0,
        "not_recognized": 0, "recognition_failed": 0,
        "result_incomplete": 0, "deferred": 0,
        "missing_model": False, "missing_aesthetic": False,
        "model_error": "", "aesthetic_error": "",
        "missing_model_files": [], "missing_aesthetic_files": [],
        "image_required": 0, "total": 0, "stopped": False,
        "frozen": False, "status": "empty", "error": "",
    }


def empty_batch_result(batch_id: int) -> dict:
    return _base_result(batch_id)


def _error_batch_result(batch_id: int, exc) -> dict:
    res = _base_result(batch_id)
    res["error"] = str(exc)
    res["status"] = "failed"
    return res


def _write_result(lib: Library, o: dict, rating, reason: str,
                  commit: bool = True):
    lib.set_auto_rating_result(
        int(o["photo_id"]),
        eye_vis=o.get("eye_vis"), beak_vis=o.get("beak_vis"),
        head_sharpness=o.get("head_sharpness"),
        crop_aesthetic=o.get("crop_aesthetic"),
        auto_rating=(int(rating) if rating is not None else None),
        auto_reason=reason, commit=commit)


def run_auto_rating_batch(lib: Library, batch_id: int, assets_dir,
                          *, detector=_UNSET, scorer=_UNSET,
                          timeout_s: float = KEYPOINT_TIMEOUT_S,
                          progress_cb=None, stop_cb=None,
                          reuse_metrics: bool = False,
                          checkpoint_metrics: bool = False) -> dict:
    """对导入批执行一次自动评星(同步, 供 worker/测试调用)。

    只处理批内 auto_rating IS NULL 的照片(新导入批, 或未评分/指标不完整
    照片重试); 指标不完整或批次未处理完时不冻结池内最终评分, 重试时按
    完整候选集合统一计算; 已有 auto_rating 的旧照片不动(快照不可变)。

    reuse_metrics=True(历史补算用): 四项指标齐全有效的照片直接复用已存
      指标、不读图不跑模型, 其余照常推理; 复用结果走同一套门槛/配额。
    checkpoint_metrics=True(历史补算用): 每张算完即把指标落库(不写建议星),
      批收尾的正式结果同一事务提交(失败整体回滚), 实现照片级断点续跑。
    """
    rows = lib.pending_auto_rating(int(batch_id))
    total = len(rows)
    out = _base_result(batch_id)
    out["total"] = total
    if not rows:
        return out

    def _stopped():
        if stop_cb is None:
            return False
        try:
            return bool(stop_cb())
        except Exception:
            return False

    # ---- 模型资产准备: 区分缺失 / 加载失败 ----
    if detector is _UNSET:
        detector, det_info = _make_detector(Path(assets_dir))
    elif detector is None:
        det_info = {"missing": True, "error": "", "missing_files": []}
    else:
        det_info = {"missing": False, "error": "", "missing_files": []}
        _load = getattr(detector, "_load", None)
        if callable(_load):
            try:
                _load()
            except Exception as exc:
                detector = None
                det_info = {"missing": False,
                            "error": f"{type(exc).__name__}: {exc}",
                            "missing_files": []}
    out["missing_model"] = bool(det_info["missing"])
    out["model_error"] = det_info["error"]
    out["missing_model_files"] = list(det_info.get("missing_files") or [])

    if scorer is _UNSET:
        scorer, sc_info = _make_scorer(Path(assets_dir))
    elif scorer is None:
        sc_info = {"missing": True, "error": "", "missing_files": []}
    else:
        sc_info = {"missing": False, "error": "", "missing_files": []}
    out["missing_aesthetic"] = bool(sc_info["missing"])
    out["aesthetic_error"] = sc_info["error"]
    out["missing_aesthetic_files"] = list(sc_info.get("missing_files") or [])

    def _needs_model(r):
        if not _row_needs_image(r):
            return False
        if reuse_metrics and metrics_complete(
                r.get("eye_vis"), r.get("beak_vis"),
                r.get("head_sharpness"), r.get("crop_aesthetic")):
            return False       # 已有有效指标复用: 不读图不依赖模型
        return True

    out["image_required"] = sum(1 for r in rows if _needs_model(r))
    out["reused_metrics"] = 0
    out["processed_ids"] = []

    # 连拍组: 本批新照片 group_id 可能尚未由 BurstWorker 写入, 在批内用
    # 现成 core.burst.group_bursts 算一份本地分组(只读时间/鸟种/dHash,
    # 不写 group_id), 让 V2 的「连拍组 3★ 最多 2 张」导入后立即生效。
    if any(not r.get("group_id") for r in rows) and not _stopped():
        try:
            from .burst import group_bursts
            batch_rows = [{"id": int(r["id"]),
                           "taken_at": r.get("taken_at"),
                           "code": r.get("species_code")}
                          for r in rows if r.get("species_code")]

            def _phash(pid):
                # 停止时不再做逐张 phash 计算, 保证停止响应
                return None if _stopped() else lib.phash_of(pid)

            local_bursts = group_bursts(batch_rows, _phash)
            for r in rows:
                if _stopped():
                    break
                if not r.get("group_id"):
                    gid = local_bursts.get(int(r["id"]))
                    if gid:
                        r["group_id"] = gid
        except Exception:
            pass

    def one(row):
        if reuse_metrics:
            try:
                reused = _reuse_row_metrics(row)
            except Exception:
                reused = None
            if reused is not None:
                return reused
        try:
            return compute_row_metrics(row, detector, scorer,
                                       timeout_s=timeout_s, stop_cb=stop_cb)
        except Exception:
            # 单张异常也按检测失败记录, 不拖垮整批
            pid = int(row.get("id") or 0)
            path = str(row.get("path") or "")
            return _failed_row(
                pid, Path(path.replace("\\", "/")).name if path else "",
                row.get("species_code"),
                float(row.get("confidence") or 0.0),
                needs_metrics=_row_needs_image(row))

    # ---- 有界并发执行 + 快速停止(不按大块等待) ----
    outputs: list[dict] = []
    stopped = False
    executor = ThreadPoolExecutor(
        max_workers=max(1, min(MAX_WORKERS, total)))
    futs = {}
    row_iter = iter(rows)
    exhausted = False

    def submit_next():
        nonlocal exhausted
        if exhausted:
            return False
        try:
            row = next(row_iter)
        except StopIteration:
            exhausted = True
            return False
        futs[executor.submit(one, row)] = row
        return True

    try:
        while len(futs) < MAX_WORKERS and not exhausted and not _stopped():
            if not submit_next():
                break
        while futs:
            if _stopped():
                stopped = True
                for f in list(futs):
                    f.cancel()
                break
            done, _ = wait(list(futs), timeout=STOP_POLL_S,
                           return_when=FIRST_COMPLETED)
            if not done:
                continue
            for f in done:
                row = futs.pop(f)
                if f.cancelled():
                    continue
                try:
                    o_new = f.result()
                except Exception:
                    pid = int(row.get("id") or 0)
                    path = str(row.get("path") or "")
                    o_new = _failed_row(
                        pid, Path(path.replace("\\", "/")).name if path else "",
                        row.get("species_code"),
                        float(row.get("confidence") or 0.0),
                        needs_metrics=_row_needs_image(row))
                outputs.append(o_new)
                if checkpoint_metrics:
                    _persist_metrics_checkpoint(lib, o_new)
                if progress_cb is not None and \
                        len(outputs) % PROGRESS_EVERY == 0:
                    try:
                        progress_cb(min(len(outputs), total), total)
                    except Exception:
                        pass
            while (len(futs) < MAX_WORKERS and not exhausted
                   and not _stopped()):
                if not submit_next():
                    break
        if _stopped():
            stopped = True
    finally:
        if stopped:
            executor.shutdown(wait=False, cancel_futures=True)
        else:
            executor.shutdown(wait=True)
    out["stopped"] = stopped
    out["processed_ids"] = [int(o["photo_id"]) for o in outputs]
    out["reused_metrics"] = sum(1 for o in outputs
                                if o.get("reused_metrics"))

    # ---- 逐行分类: pending(未完成) / unevaluated(低置信未评估) /
    #      terminal(独立硬门槛终局) / pool(待定星) ----
    classified: list[tuple[dict, str, object]] = []
    for o in outputs:
        metrics = o.get("metrics")
        reason = str(o.get("reason") or "")
        if o.get("cancelled"):
            classified.append((o, "pending", REASON_BATCH_INCOMPLETE))
            continue
        # 低置信(物种未确认) = 未评估终局: 不进入排序池/不占配额/不阻塞批次;
        # 技术指标照常落库(_write_result 写 o 的指标), 原因保留 low_confidence.
        if (metrics is not None and metrics.detected
                and metrics.species
                and not metrics.species_confirmed
                and o.get("state") != "incomplete_metrics"):
            try:
                _conf = float(metrics.confidence)
            except (TypeError, ValueError):
                _conf = float("nan")
            if math.isfinite(_conf) and _conf < MIN_CONFIDENCE:
                classified.append((o, "unevaluated", None))
                continue
        if o.get("incomplete") or reason in (
                REASON_NOT_RECOGNIZED, REASON_RECOGNITION_FAILED,
                REASON_RESULT_INCOMPLETE, REASON_INCOMPLETE_METRICS,
                REASON_DETECTION_FAILED):
            if not reason:
                reason = REASON_DETECTION_FAILED
            classified.append((o, "pending", reason))
            continue
        if metrics is None:
            classified.append((o, "pending", REASON_DETECTION_FAILED))
            continue
        if reason == REASON_NO_BIRD or not metrics.detected:
            gated = gate_photo(metrics)
            if gated is not None and gated.rating is not None:
                classified.append((o, "terminal", gated))
            else:
                classified.append((o, "pending",
                                   gated.reason_key if gated else
                                   REASON_INCOMPLETE_METRICS))
            continue
        if not o.get("needs_metrics"):
            gated = gate_photo(metrics)
            if gated is not None and gated.rating is not None:
                classified.append((o, "terminal", gated))
            else:
                classified.append((o, "pending",
                                   gated.reason_key if gated else
                                   REASON_INCOMPLETE_METRICS))
            continue
        gated = gate_photo(metrics)
        if gated is None:
            classified.append((o, "pool", None))
        elif gated.rating is not None:
            classified.append((o, "terminal", gated))
        else:
            classified.append((o, "pending",
                               gated.reason_key or REASON_INCOMPLETE_METRICS))

    # 有任一候选/行未完成(含停止后尚未处理的行) → 池内最终评分暂不冻结
    incomplete_n = sum(1 for _, kind, _ in classified if kind == "pending")
    unprocessed = total - len(outputs)
    has_blocker = bool(stopped or incomplete_n > 0 or unprocessed > 0)

    assignment = {}
    if not has_blocker:
        pool_metrics = [o["metrics"] for o, kind, _ in classified
                        if kind == "pool" and o.get("metrics") is not None]
        if pool_metrics:
            assignment = assign_ratings(pool_metrics)

    done = 0
    try:
        for o, kind, payload in classified:
            pid = int(o["photo_id"])
            commit_now = not checkpoint_metrics
            if kind == "pending":
                _write_result(lib, o, None, str(payload), commit=commit_now)
                out["failed"] += 1
                if payload == REASON_DETECTION_FAILED:
                    out["detection_failed"] += 1
                elif payload == REASON_INCOMPLETE_METRICS:
                    out["incomplete_metrics"] += 1
                elif payload == REASON_NOT_RECOGNIZED:
                    out["not_recognized"] += 1
                elif payload == REASON_RECOGNITION_FAILED:
                    out["recognition_failed"] += 1
                elif payload == REASON_RESULT_INCOMPLETE:
                    out["result_incomplete"] += 1
                # batch_incomplete 等其它 pending 计入 failed 不细分
            elif kind == "unevaluated":
                # 低置信未评估: auto_rating 保持 NULL, 技术指标照常落库
                _write_result(lib, o, None, REASON_LOW_CONFIDENCE,
                              commit=commit_now)
                out["ok"] += 1
                out["unevaluated"] += 1
            elif kind == "terminal":
                res = payload
                _write_result(lib, o, int(res.rating), res.reason_key,
                              commit=commit_now)
                out["ok"] += 1
            else:   # pool
                if has_blocker:
                    _write_result(lib, o, None, REASON_BATCH_INCOMPLETE,
                                  commit=commit_now)
                    out["deferred"] += 1
                else:
                    res = assignment.get(pid)
                    if res is not None and res.rating is not None:
                        _write_result(lib, o, int(res.rating),
                                      res.reason_key, commit=commit_now)
                        out["ok"] += 1
                    else:
                        _write_result(lib, o, None,
                                      REASON_INCOMPLETE_METRICS,
                                      commit=commit_now)
                        out["failed"] += 1
                        out["incomplete_metrics"] += 1
            done += 1
            out["done"] = done
            if progress_cb is not None:
                try:
                    progress_cb(done, total)
                except Exception:
                    pass
        if checkpoint_metrics and done:
            # 批收尾结果同一事务落盘: 进程中途被杀/异常不留下半批最终评分,
            # 下次重启凭已落库指标整体复用后重算完整候选集合(配额不漂移)。
            lib.conn.commit()
    except Exception:
        if checkpoint_metrics:
            try:
                lib.conn.rollback()
            except Exception:
                pass
        raise

    # 停止时尚未处理的照片: 未写任何结果, 留在待评队列(可重试)
    ok = out["ok"]
    model_issue = (out["image_required"] > 0 and (
        out["missing_model"] or out["missing_aesthetic"]
        or bool(out["model_error"]) or bool(out["aesthetic_error"])))
    remaining = total - ok
    if total == 0:
        status = "empty"
    elif out["stopped"]:
        status = "partial" if ok > 0 else "incomplete"
    elif model_issue and ok == 0:
        status = "model_unavailable"
    elif remaining == 0 and not model_issue:
        status = "complete"
    elif remaining == 0 and model_issue:
        status = "partial"
    elif ok > 0:
        status = "partial"
    else:
        status = "incomplete"
    out["status"] = status
    out["frozen"] = (status == "complete")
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
            res = _error_batch_result(self.batch_id, exc)
        finally:
            try:
                self.lib.close_thread_conn()
            except Exception:
                pass
        try:
            self.finished_all.emit(res or empty_batch_result(self.batch_id))
        except RuntimeError:
            pass


# ---------------------------------------------------------------- 确认物种后补齐指标/重评
def ensure_photo_metrics(lib: Library, photo_ids, assets_dir,
                         *, detector=_UNSET, scorer=_UNSET,
                         timeout_s: float = KEYPOINT_TIMEOUT_S) -> dict:
    """为指定照片补齐缺失的自动评星技术指标(只写四项指标列)。

    复用已落库的齐全有效指标(不读图不跑模型); 仅对缺失/失效指标的照片
    跑图像分析, 结果合并写回指标列(不改 auto_rating/auto_reason/rating/
    pick/group_id)。box 缺失/原图不可读的照片跳过(不加载模型)。
    返回 {requested, reused, computed, updated, skipped, ids}。
    """
    ids: list[int] = []
    for raw in photo_ids or []:
        try:
            pid = int(raw)
        except (TypeError, ValueError):
            continue
        if pid not in ids:
            ids.append(pid)
    out = {"requested": len(ids), "reused": 0, "computed": 0,
           "updated": 0, "skipped": 0, "ids": []}
    if not ids:
        return out
    try:
        rows = lib.auto_rating_rows_by_ids(ids)
    except Exception:
        rows = []
    by_id = {int(r["id"]): r for r in rows}
    work: list[dict] = []
    for pid in ids:
        r = by_id.get(pid)
        if r is None or int(r.get("is_video") or 0) \
                or not r.get("species_code"):
            out["skipped"] += 1
            continue
        if metrics_complete(r.get("eye_vis"), r.get("beak_vis"),
                            r.get("head_sharpness"),
                            r.get("crop_aesthetic")):
            out["reused"] += 1
            continue
        conf_raw = r.get("confidence")
        if conf_raw is not None:
            try:
                if not math.isfinite(float(conf_raw)):
                    out["skipped"] += 1
                    continue
            except (TypeError, ValueError):
                out["skipped"] += 1
                continue
        if parse_box(r.get("box_json")) is None:
            out["skipped"] += 1
            continue
        try:
            if not Path(str(r.get("path") or "")).is_file():
                out["skipped"] += 1
                continue
        except Exception:
            out["skipped"] += 1
            continue
        work.append(r)
    if not work:
        return out

    if detector is _UNSET:
        detector, _det_info = _make_detector(Path(assets_dir))
    if scorer is _UNSET:
        scorer, _sc_info = _make_scorer(Path(assets_dir))
    for r in work:
        try:
            o = compute_row_metrics(r, detector, scorer, timeout_s=timeout_s)
        except Exception:
            out["skipped"] += 1
            continue
        vals = {
            "eye_vis": o.get("eye_vis"),
            "beak_vis": o.get("beak_vis"),
            "head_sharpness": o.get("head_sharpness"),
            "crop_aesthetic": o.get("crop_aesthetic"),
        }
        if all(v is None for v in vals.values()):
            out["skipped"] += 1
            continue
        # 保留此前已有、本次未算出的部分指标(不把已有值覆盖回 NULL)
        for key in vals:
            if vals[key] is None:
                vals[key] = r.get(key)
        try:
            lib.set_auto_rating_metrics(
                int(o["photo_id"]), eye_vis=vals["eye_vis"],
                beak_vis=vals["beak_vis"],
                head_sharpness=vals["head_sharpness"],
                crop_aesthetic=vals["crop_aesthetic"])
        except Exception:
            out["skipped"] += 1
            continue
        out["computed"] += 1
        out["updated"] += 1
        out["ids"].append(int(o["photo_id"]))
    return out


def rerate_after_confirmation(lib: Library, photo_id: int, assets_dir=None,
                              *, detector=_UNSET, scorer=_UNSET,
                              timeout_s: float = KEYPOINT_TIMEOUT_S) -> dict:
    """物种确认后: 补齐确认照片缺失指标(仅缺失时跑图像分析), 再按
    「相关物种池 + 连拍组」完整闭包重算建议星(只写 auto_rating/auto_reason,
    不碰人工 rating/pick)。返回 {"metrics": ..., "rerate": ...}。"""
    if assets_dir is None:
        from ..paths import assets_dir as _default_assets
        assets_dir = _default_assets()
    metrics_res = ensure_photo_metrics(
        lib, [int(photo_id)], assets_dir, detector=detector, scorer=scorer,
        timeout_s=timeout_s)
    rerate_res = lib.rerate_auto_rating([int(photo_id)])
    return {"metrics": metrics_res, "rerate": rerate_res}


# ---------------------------------------------------------------- 历史建议星补算
def _empty_backfill_result() -> dict:
    return {
        "status": "empty", "stopped": False, "resumed": False,
        "total": 0, "target_total": 0,
        "batches_total": 0, "batches_done": 0,
        "batch_missing": 0, "remaining": 0,
        "stats": {
            "processed": 0, "metrics_ok": 0, "metrics_missing": 0,
            "rating_changed": 0, "manual_preserved": 0,
        },
        "extra": {
            "metrics_computed": 0, "metrics_reused": 0,
            "terminal_no_metrics": 0,
        },
        "missing_model": False, "missing_aesthetic": False,
        "model_error": "", "aesthetic_error": "",
        "missing_model_files": [], "missing_aesthetic_files": [],
        "batch_errors": [], "batch_results": [], "error": "",
    }


def _post_auto_rating_states(lib: Library, photo_ids) -> dict[int, dict]:
    """读回补算后照片状态(统计以 DB 可验证结果为准, 不依赖内存/进度记录)。"""
    ids = sorted({int(x) for x in photo_ids})
    out: dict[int, dict] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        q = ",".join("?" * len(chunk))
        rows = lib.conn.execute(
            "SELECT id, auto_rating, auto_reason, rating, pick, "
            "       eye_vis, beak_vis, head_sharpness, crop_aesthetic "
            f"FROM photos WHERE id IN ({q})", chunk).fetchall()
        for r in rows:
            out[int(r["id"])] = dict(r)
    return out


def run_auto_rating_backfill(lib: Library, assets_dir, *,
                             detector=_UNSET, scorer=_UNSET,
                             timeout_s: float = KEYPOINT_TIMEOUT_S,
                             progress_cb=None, stop_cb=None,
                             state_cb=None) -> dict:
    """历史照片建议星补算(同步, 供 worker/测试调用; 复用 run_auto_rating_batch)。

    口径:
    · 枚举 auto_rating IS NULL 且非视频的照片, 按**原有导入批次**分片;
      不跨批合并物种池、不创建新批次; batch_id 为空或 batches 表无记录
      的照片单独计入 batch_missing, 不擅自归批;
    · 每个原批调 run_auto_rating_batch(reuse_metrics=True,
      checkpoint_metrics=True): 四项指标齐全者直接复用不重推理; 每张算完
      即落指标, 批收尾结果原子提交 → 照片级断点续跑;
    · 恢复依据=DB 中照片状态+指标有效(候选始终从 DB 重新枚举); settings
      进度记录仅辅助展示/恢复, 不参与判定指标是否有效;
    · 只写 auto_rating/auto_reason + 四项指标, 绝不写 rating/pick;
    · 五类统计只统计本次调用实际处理的照片, 不混入历史累计:
        processed       本次处理数(实际进入处理流程的照片数)
        metrics_ok      指标补算成功数(处理后四项指标齐全有效; 明确无鸟等
                        无需图像指标即完成终局的也计为完成; 低置信照算指标)
        metrics_missing 缺失/失效指标数(因缺图/模型失败/识别未完成等未完成)
        rating_changed  自动星级变化数(最终建议星与原建议星不同)
        manual_preserved 人工评分保留数(已有 rating 且未被覆盖)
      processed = metrics_ok + metrics_missing(extra 中另列细分口径)。
    """
    def _stopped():
        if stop_cb is None:
            return False
        try:
            return bool(stop_cb())
        except Exception:
            return False

    def _emit_progress(done: int, tot: int):
        if progress_cb is None:
            return
        try:
            progress_cb(max(0, min(int(done), int(tot))), int(tot))
        except Exception:
            pass

    def _now() -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%S")

    # ---- 从 DB 重新枚举候选(断点恢复第一依据, 不信任旧进度记录) ----
    try:
        prev_state = lib.get_auto_rating_backfill_state() or {}
    except Exception:
        prev_state = {}
    rows = lib.pending_auto_rating_all()
    groups: dict[int, list[int]] = {}
    batch_missing = 0
    for r in rows:
        bid = r.get("batch_id")
        if bid is None or not r.get("batch_exists"):
            batch_missing += 1
            continue
        groups.setdefault(int(bid), []).append(int(r["id"]))
    batch_ids = sorted(groups)
    total = sum(len(v) for v in groups.values())

    result = _empty_backfill_result()
    result["target_total"] = len(rows)
    result["batch_missing"] = batch_missing
    result["total"] = total
    result["batches_total"] = len(batch_ids)
    prev_status = str(prev_state.get("status") or "")
    result["resumed"] = bool(
        prev_status in ("running", "cancelled", "partial", "failed",
                        "model_unavailable")
        and int(prev_state.get("total") or 0) > 0)
    stats = result["stats"]
    extra = result["extra"]
    started_at = _now()
    last_state: dict = {}

    def _save_state(status: str, done: int, batches_done: int,
                    current_bid=None, error: str = ""):
        nonlocal last_state
        state = {
            "status": status,
            "started_at": started_at,
            "updated_at": _now(),
            "total": total,
            "target_total": len(rows),
            "done": int(done),
            "batches_total": len(batch_ids),
            "batches_done": int(batches_done),
            "current_batch_id": current_bid,
            "batch_missing": batch_missing,
            "resumed": bool(result["resumed"]),
            "stats": dict(stats),
            "extra": dict(extra),
            "error": error,
        }
        last_state = state
        try:
            lib.set_auto_rating_backfill_state(state)
        except Exception:
            pass
        if state_cb is not None:
            try:
                state_cb(dict(state))
            except Exception:
                pass
        return state

    if total == 0:
        result["status"] = "empty"
        _save_state("empty", 0, 0)
        result["remaining"] = (
            lib.auto_rating_backfill_pending_count()
            if hasattr(lib, "auto_rating_backfill_pending_count") else 0)
        return result

    # ---- 模型资产一次性准备(全部可复用指标时不加载模型) ----
    need_model = False
    for r in rows:
        if not r.get("batch_exists") or r.get("batch_id") is None:
            continue
        if _row_needs_image(r) and not metrics_complete(
                r.get("eye_vis"), r.get("beak_vis"),
                r.get("head_sharpness"), r.get("crop_aesthetic")):
            need_model = True
            break
    if detector is _UNSET:
        if need_model:
            detector, det_info = _make_detector(Path(assets_dir))
        else:
            detector = None
            det_info = {"missing": False, "error": "", "missing_files": []}
    elif detector is None:
        det_info = {"missing": True, "error": "", "missing_files": []}
    else:
        det_info = {"missing": False, "error": "", "missing_files": []}
    if scorer is _UNSET:
        if need_model:
            scorer, sc_info = _make_scorer(Path(assets_dir))
        else:
            scorer = None
            sc_info = {"missing": False, "error": "", "missing_files": []}
    elif scorer is None:
        sc_info = {"missing": True, "error": "", "missing_files": []}
    else:
        sc_info = {"missing": False, "error": "", "missing_files": []}
    result["missing_model"] = bool(need_model and det_info["missing"])
    result["model_error"] = det_info["error"] if need_model else ""
    result["missing_model_files"] = (list(det_info.get("missing_files") or [])
                                     if need_model else [])
    result["missing_aesthetic"] = bool(need_model and sc_info["missing"])
    result["aesthetic_error"] = sc_info["error"] if need_model else ""
    result["missing_aesthetic_files"] = (
        list(sc_info.get("missing_files") or []) if need_model else [])

    processed_done = 0
    batches_done = 0
    stopped = False
    any_error = False
    _emit_progress(0, total)
    _save_state("running", 0, 0, current_bid=batch_ids[0])

    for bid in batch_ids:
        if _stopped():
            stopped = True
            break
        try:
            pre_rows = lib.pending_auto_rating(bid)
        except Exception as exc:
            any_error = True
            result["error"] = str(exc)
            result["batch_errors"].append({"batch_id": bid, "error": str(exc)})
            break
        if not pre_rows:
            batches_done += 1
            continue
        pre_map = {int(r["id"]): dict(r) for r in pre_rows}
        batch_total = len(pre_rows)
        base_done = processed_done
        _save_state("running", processed_done, batches_done,
                    current_bid=bid)

        def _batch_progress(d, t, _base=base_done, _bt=batch_total):
            _emit_progress(_base + min(int(d), _bt), total)

        try:
            res = run_auto_rating_batch(
                lib, bid, assets_dir,
                detector=detector, scorer=scorer, timeout_s=timeout_s,
                progress_cb=_batch_progress, stop_cb=stop_cb,
                reuse_metrics=True, checkpoint_metrics=True)
        except Exception as exc:
            any_error = True
            result["error"] = str(exc)
            result["batch_errors"].append({"batch_id": bid, "error": str(exc)})
            break
        result["batch_results"].append(res)
        processed_ids = [int(x) for x in (res.get("processed_ids") or [])]
        post_map = _post_auto_rating_states(lib, processed_ids)
        for pid in processed_ids:
            pre = pre_map.get(pid) or {}
            post = post_map.get(pid)
            if post is None:
                continue
            stats["processed"] += 1
            pre_ok = metrics_complete(
                pre.get("eye_vis"), pre.get("beak_vis"),
                pre.get("head_sharpness"), pre.get("crop_aesthetic"))
            post_ok = metrics_complete(
                post.get("eye_vis"), post.get("beak_vis"),
                post.get("head_sharpness"), post.get("crop_aesthetic"))
            if post_ok:
                stats["metrics_ok"] += 1
                if pre_ok:
                    extra["metrics_reused"] += 1
                else:
                    extra["metrics_computed"] += 1
            elif post.get("auto_rating") is not None:
                # 明确无鸟等终局结果无需图像指标即完成 → 计为成功
                stats["metrics_ok"] += 1
                extra["terminal_no_metrics"] += 1
            else:
                stats["metrics_missing"] += 1
            old_ar = pre.get("auto_rating")
            new_ar = post.get("auto_rating")
            if new_ar != old_ar:
                stats["rating_changed"] += 1
            old_rating = int(pre.get("rating") or 0)
            new_rating = int(post.get("rating") or 0)
            if old_rating != 0 and new_rating == old_rating:
                stats["manual_preserved"] += 1
        processed_done += len(processed_ids)
        batches_done += 1
        _emit_progress(processed_done, total)
        _save_state("running", processed_done, batches_done)
        if res.get("stopped") or _stopped():
            stopped = True
            break

    model_issue = bool(need_model and (
        result["missing_model"] or result["missing_aesthetic"]
        or bool(result["model_error"]) or bool(result["aesthetic_error"])))
    if stopped:
        status = "cancelled"
    elif any_error and stats["processed"] == 0:
        status = "failed"
    elif (model_issue and stats["metrics_ok"] == 0
          and stats["processed"] > 0
          and extra["terminal_no_metrics"] == 0):
        status = "model_unavailable"
    elif (stats["processed"] < total or stats["metrics_missing"] > 0
          or any_error):
        status = "partial"
    else:
        status = "complete"
    result["status"] = status
    result["stopped"] = bool(stopped)
    result["processed"] = stats["processed"]
    result["batches_done"] = batches_done
    try:
        result["remaining"] = lib.auto_rating_backfill_pending_count()
    except Exception:
        result["remaining"] = 0
    _emit_progress(processed_done, total)
    _save_state(status, processed_done, batches_done, error=result["error"])
    return result


class AutoRatingBackfillWorker(QThread):
    """历史建议星补算后台线程(直接复用 run_auto_rating_backfill)。"""
    progress = Signal(int, int)        # done, total
    finished_all = Signal(dict)        # run_auto_rating_backfill 的汇总

    def __init__(self, lib: Library, assets_dir,
                 timeout_s: float = KEYPOINT_TIMEOUT_S, parent=None):
        super().__init__(parent)
        self.lib = lib
        self.assets = Path(assets_dir)
        self.timeout_s = float(timeout_s)
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        res = None
        try:
            res = run_auto_rating_backfill(
                self.lib, self.assets,
                timeout_s=self.timeout_s,
                progress_cb=lambda d, t: self.progress.emit(d, t),
                stop_cb=lambda: self._stop)
        except Exception as exc:
            res = _empty_backfill_result()
            res["status"] = "failed"
            res["error"] = str(exc)
        finally:
            try:
                self.lib.close_thread_conn()
            except Exception:
                pass
        try:
            self.finished_all.emit(res or _empty_backfill_result())
        except RuntimeError:
            pass
