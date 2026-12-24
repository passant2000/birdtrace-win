# -*- coding: utf-8 -*-
"""自动评星 V2 核心(批内相对排序 + 配额制, 纯函数, 无 Qt/IO 依赖)。

照搬 SuperPicky v4.6.4-rc12 `core/rating_quota.py` 的 V2 行为(AGPL-3.0,
见 NOTICE.md「SuperPicky」节), 并按 BirdTrace 门禁三设计结论做首版裁剪:
- 批次 = 一次导入批; 批内定星后冻结写入 photos.auto_rating, 新照片加入
  不重算旧照片(快照不可变);
- Q = 0.65×pct(head_sharpness) + 0.35×pct(crop_aesthetic),
  pct(v) = bisect_left(批内排序池, v) / 池大小; 飞鸟/对焦/曝光加减分首版后置不加;
- 硬门槛先于排序池(淘汰者不入池、不占配额分母):
  无鸟→-1; 置信度<0.50 且物种未确认→NULL(未评估, 待确认物种, 不是 0 淘汰;
  已人工确认物种则不再因置信度判未评估); 眼<0.3 且 喙<0.3→1(angle_poor);
  head_sharpness<100→0; crop_aesthetic<3.5→0;
  crop_aesthetic 缺失(TopIQ 未算/失败/非法)不得伪装成正常评分或按 0 算
  百分位: 返回 rating=None/reason=incomplete_metrics(未评分、可重试),
  绝不进入排序池; 正式评分要求指标完整;
- 配额按鸟种分组(排序仍用全局 Q): 3★=ceil(n×30%), 2★=ceil(n×30%),
  其余 1★; 3★ 需 head_sharpness≥300; 眼<0.5 封顶 2★; 连拍组 3★ 最多 2 张;
  小样本 n=1: 锐度≥300 且眼≥0.5→3★ 否则 2★; n=2: 最多 1 张 3★、另一张 2★(无 1★);
- 并列: 稳定排序 + 小写文件名(去扩展名)靠前者优先;
- 关键点三态: detection_failed(模型缺失/空输入/推理异常/超时) → 不进入
  排序池、auto_rating 留 NULL(未评分、可重试), 绝不折算成 0 可见度或
  angle_poor; low_visibility(双眼可见度<0.3)由指标层做头部锐度×0.8 兜底;
  visible(≥0.3)正常。

本模块只产出评级与原因, 不写库、不碰 rating(人工星)/aesthetic/sharpness。
"""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional

# ---- 与 SuperPicky core/rating_quota.py 一致的常量 ----
MIN_CONFIDENCE = 0.50          # 置信度硬门槛
MIN_SHARPNESS = 100.0          # 归一化头部锐度硬门槛
MIN_TOPIQ = 3.5                # 鸟裁剪区 TOPIQ 硬门槛
KEYPOINT_VIS_MIN = 0.3         # 关键点可见判定阈值

W_SHARP = 0.65                 # Q 中头部锐度百分位权重
W_TOPIQ = 0.35                 # Q 中美学百分位权重
# 飞鸟/对焦/曝光加减分首版后置: 常量保留为 0, 明确不参与 Q。
BONUS_FLYING = 0.0
BONUS_FOCUS_BEST = 0.0
PENALTY_FOCUS_WORST = 0.0
PENALTY_EXPOSURE = 0.0

EYE_CAP_THRESHOLD = 0.5        # 眼睛可见度低于此值 → 星级封顶 2★
QUOTA3_SHARP_FLOOR = 300.0     # 3★ 绝对兜底: 头部锐度下限
DEFAULT_QUOTA3 = 30.0          # 3★ 配额 %
DEFAULT_QUOTA2 = 30.0          # 2★ 配额 %
DEFAULT_BURST_CAP3 = 2         # 连拍组内 3★ 上限

# ---- 关键点三态 ----
STATE_VISIBLE = "visible"
STATE_LOW_VISIBILITY = "low_visibility"
STATE_DETECTION_FAILED = "detection_failed"
LOW_VIS_PENALTY = 0.8          # low_visibility 头部锐度 ×0.8 兜底

# ---- auto_reason 取值(写入 photos.auto_reason) ----
REASON_NO_BIRD = "no_bird"
REASON_LOW_CONFIDENCE = "low_confidence"
REASON_ANGLE_POOR = "angle_poor"
REASON_LOW_SHARPNESS = "low_sharpness"
REASON_LOW_AESTHETICS = "low_aesthetics"
REASON_DETECTION_FAILED = "detection_failed"
REASON_TOP_QUOTA = "top_quota"
REASON_FLOOR_CAPPED = "floor_capped"
REASON_MID_QUOTA = "mid_quota"
REASON_REST_QUOTA = "rest_quota"
REASON_EYE_CAPPED = "eye_capped"
REASON_BURST_CAPPED = "burst_capped"
# 指标/识别未完成状态(auto_rating 保持 NULL, 可重试; 不与正式评分混淆)
REASON_INCOMPLETE_METRICS = "incomplete_metrics"
REASON_BATCH_INCOMPLETE = "batch_incomplete"
REASON_NOT_RECOGNIZED = "not_recognized"
REASON_RECOGNITION_FAILED = "recognition_failed"
REASON_RESULT_INCOMPLETE = "result_incomplete"


def is_adoptable_suggestion(auto_rating, rating) -> bool:
    """「可采纳建议星」的唯一权威判断(与 db.ADOPTABLE_AUTO_RATING_SQL 同义):
    建议星 1–3★ 且尚无人工星(rating 0/NULL)。-1/0/NULL 不可采纳; 已有人工星
    不覆盖。列表展示与采纳点击时都复用这一判定。"""
    if isinstance(auto_rating, bool):
        return False
    try:
        ar = int(auto_rating)
    except (TypeError, ValueError):
        return False
    if auto_rating is not None:
        try:
            if float(auto_rating) != ar:
                return False
        except (TypeError, ValueError):
            return False
    try:
        rt = int(rating or 0)
    except (TypeError, ValueError):
        rt = 0
    return 1 <= ar <= 3 and rt == 0


def _num(v) -> Optional[float]:
    """转 float; None/非数值/NaN/Inf 返回 None。"""
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def metrics_complete(eye_vis, beak_vis, head_sharpness, crop_aesthetic) -> bool:
    """四项自动评星指标是否齐全且有效(补算复用判定与 rerate 口径一致):

    · eye_vis/beak_vis 必须为 0–1 的有限数值;
    · head_sharpness 必须为 ≥0 的有限数值(含 ISO 折扣的头部锐度);
    · crop_aesthetic 必须为 1–10 的有限数值(TOPIQ 合法值域);
    None/布尔/非数值/NaN/Inf/越界均视为缺失或失效。
    """
    ev = _num(eye_vis)
    bv = _num(beak_vis)
    hs = _num(head_sharpness)
    ca = _num(crop_aesthetic)
    if ev is None or bv is None or hs is None or ca is None:
        return False
    return (0.0 <= ev <= 1.0 and 0.0 <= bv <= 1.0 and hs >= 0.0
            and 1.0 <= ca <= 10.0)


def classify_recognition_state(species, rec_fail=0, n_records=None) -> str:
    """识别状态判定(自动评星前置, 不把“没 species_code”一律当无鸟)。

    返回:
      identified          有生效鸟种(可进入评星);
      no_bird             明确无鸟终态(无记录且 rec_fail>=3, 应用既有语义);
      recognition_failed  识别失败(无记录, 0<rec_fail<3)—可重试;
      not_recognized      尚未识别(无记录, rec_fail<=0)—可重试;
      result_incomplete   有记录但无 rank=1 生效鸟种—结果不完整未知, 可重试。
    """
    if species:
        return "identified"
    try:
        rf = int(rec_fail or 0)
    except (TypeError, ValueError):
        rf = 0
    try:
        nr = int(n_records or 0)
    except (TypeError, ValueError):
        nr = 0
    if nr > 0:
        return "result_incomplete"
    if rf >= 3:
        return "no_bird"
    if rf > 0:
        return "recognition_failed"
    return "not_recognized"


def classify_keypoint_state(left_eye_vis, right_eye_vis, beak_vis=None) -> str:
    """关键点三态(仅对已成功推理的关键点分类)。

    · visible: 至少一只眼可见度 ≥0.3;
    · low_visibility: 双眼可见度都 <0.3(头部锐度层按 ×0.8 兜底;
      若喙也 <0.3, 硬门槛随后判 angle_poor=1);
    · detection_failed 不在这里产生——它来自模型缺失/空输入/推理异常/超时,
      由调用方在拿到可见度之前单独标记, 绝不折算成 0 可见度。
    """
    lv = float(left_eye_vis or 0.0)
    rv = float(right_eye_vis or 0.0)
    if max(lv, rv) >= KEYPOINT_VIS_MIN:
        return STATE_VISIBLE
    return STATE_LOW_VISIBILITY


@dataclass
class PhotoMetricsV2:
    """单张照片进入 V2 定星的全部指标。"""
    key: object                      # 唯一键(通常 photo_id)
    filename: str = ""               # 文件名(并列时按小写去扩展名比较)
    detected: bool = True            # 是否识别出鸟(有 rank=1 记录)
    confidence: float = 0.0          # 主鸟识别置信度
    norm_sharpness: float = 0.0      # ISO 折算后的头部锐度 0–1000
    topiq: Optional[float] = None    # 鸟裁剪区 TOPIQ(1–10), None=未算
    best_eye: float = 0.0            # 双眼最高可见度 0–1
    beak_vis: float = 0.0            # 喙可见度 0–1
    burst_id: Optional[object] = None  # 连拍组(photos.group_id), None=无
    species: Optional[str] = None    # 鸟种(生效记录 eff_code), None=未识别
    detection_ok: bool = True        # False=detection_failed(未评分, 可重试)
    keypoint_state: str = STATE_VISIBLE
    species_confirmed: bool = False  # 人工已确认物种(confirmed_code 非空):
    #                                  已确认后不再因置信度<门槛判未评估
    # 以下三项为后续版本预留(与 SuperPicky PhotoMetricsV2 字段对齐);
    # 首版后置: compute_q 不读取它们(不加分/不扣分)。
    is_flying: bool = False
    focus_status: str = ""
    has_exposure_issue: bool = False

    # 语义别名(与 DB 列名对齐, 便于调用方阅读)
    @property
    def head_sharpness(self) -> float:
        return self.norm_sharpness

    @property
    def crop_aesthetic(self) -> Optional[float]:
        return self.topiq


@dataclass
class RatingV2Result:
    """V2 定星结果: rating=-1/0/1/2/3, None=未评估/未评分
    (detection_failed/low_confidence/incomplete_metrics)。"""
    rating: Optional[int]
    q_score: Optional[float] = None
    reason_key: str = ""
    reason_args: dict = field(default_factory=dict)


def _percentile_fn(values: List[float]):
    """返回 v→批内百分位(0–1) 的查询函数; pct=bisect_left/n。"""
    s = sorted(values)
    n = len(s)

    def pct(v: float) -> float:
        return bisect.bisect_left(s, v) / n if n else 0.0

    return pct


def compute_q(photo: PhotoMetricsV2, pct_sharp, pct_topiq) -> float:
    """Q = 0.65×pct(head_sharpness) + 0.35×pct(crop_aesthetic)。

    首版后置: 飞鸟/对焦/曝光加减分不参与(均为 0)。
    指标缺失不参与排序: gate_photo 已把 crop_aesthetic=None/非法拦下,
    这里再兜底拒绝, 绝不把缺失按 0 折算成百分位。
    """
    sharp = _num(photo.norm_sharpness)
    topiq = _num(photo.topiq)
    if sharp is None or topiq is None:
        raise ValueError("metrics incomplete: norm_sharpness/crop_aesthetic missing")
    return W_SHARP * pct_sharp(sharp) + W_TOPIQ * pct_topiq(topiq)


def gate_photo(photo: PhotoMetricsV2,
               min_confidence: float = MIN_CONFIDENCE) -> Optional[RatingV2Result]:
    """硬门槛(先于排序池)。None=过全部门槛进入排序; 否则返回终局结果。"""
    if not photo.detection_ok or photo.keypoint_state == STATE_DETECTION_FAILED:
        # 检测失败: 未评分、可重试; 绝不折算成 0 可见度 → angle_poor
        return RatingV2Result(None, reason_key=REASON_DETECTION_FAILED)
    if not photo.detected:
        return RatingV2Result(-1, reason_key=REASON_NO_BIRD)
    conf = _num(photo.confidence)
    if conf is None:
        return RatingV2Result(None, reason_key=REASON_INCOMPLETE_METRICS)
    # 冻结基线: 低置信(物种未确认) = 未评估(auto_rating=NULL), 不是 0 淘汰;
    # 人工确认物种后不再因置信度被拦下, 按技术指标正常参与分配。
    if conf < min_confidence and not photo.species_confirmed:
        return RatingV2Result(
            None, reason_key=REASON_LOW_CONFIDENCE,
            reason_args={"confidence": conf,
                         "threshold": min_confidence})
    best_eye = _num(photo.best_eye)
    beak_vis = _num(photo.beak_vis)
    if best_eye is None or beak_vis is None:
        return RatingV2Result(None, reason_key=REASON_INCOMPLETE_METRICS)
    if best_eye < KEYPOINT_VIS_MIN and beak_vis < KEYPOINT_VIS_MIN:
        return RatingV2Result(1, reason_key=REASON_ANGLE_POOR)
    sharp = _num(photo.norm_sharpness)
    if sharp is None:
        return RatingV2Result(None, reason_key=REASON_INCOMPLETE_METRICS)
    if sharp < MIN_SHARPNESS:
        return RatingV2Result(
            0, reason_key=REASON_LOW_SHARPNESS,
            reason_args={"val": sharp, "threshold": MIN_SHARPNESS})
    # 正式评分须指标完整: crop_aesthetic 缺失/非数值/超值域 → 部分结果
    # (rating=None, 不进排序池、不占配额、可重试), 绝不按 0 参与百分位。
    topiq = _num(photo.topiq)
    if topiq is None or not (1.0 <= topiq <= 10.0):
        return RatingV2Result(None, reason_key=REASON_INCOMPLETE_METRICS)
    if topiq < MIN_TOPIQ:
        return RatingV2Result(
            0, reason_key=REASON_LOW_AESTHETICS,
            reason_args={"val": topiq, "threshold": MIN_TOPIQ})
    return None


def _tie_stem(photo: PhotoMetricsV2) -> str:
    """小写文件名(去扩展名), 并列分数时靠前者优先。"""
    name = str(photo.filename or "").strip()
    if not name:
        return ""
    # 只去最后一个扩展名; Windows/POSIX 路径分隔都兼容
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    stem = base.rsplit(".", 1)[0] if "." in base else base
    return stem.lower()


def assign_ratings(
    photos: List[PhotoMetricsV2],
    quota3: float = DEFAULT_QUOTA3,
    quota2: float = DEFAULT_QUOTA2,
    burst_cap3: int = DEFAULT_BURST_CAP3,
    min_confidence: float = MIN_CONFIDENCE,
) -> Dict[object, RatingV2Result]:
    """对一批照片统一定星(V2 主入口)。

    无法评分的 detection_failed 返回 rating=None、reason=detection_failed,
    不进入排序池也不占配额分母; 其余硬门槛淘汰者同理不入池。
    """
    results: Dict[object, RatingV2Result] = {}
    pool: List[PhotoMetricsV2] = []

    for p in photos:
        gated = gate_photo(p, min_confidence=min_confidence)
        if gated is not None:
            results[p.key] = gated
        elif not p.detection_ok or p.keypoint_state == STATE_DETECTION_FAILED:
            results[p.key] = RatingV2Result(
                None, reason_key=REASON_DETECTION_FAILED)
        else:
            pool.append(p)

    if not pool:
        return results

    # gate_photo 保证进入 pool 的每张 crop_aesthetic/norm_sharpness 完整有效
    pct_sharp = _percentile_fn([float(p.norm_sharpness) for p in pool])
    pct_topiq = _percentile_fn([float(p.topiq) for p in pool])

    # 并列: 稳定排序(等键保留输入序) + 小写文件名(去扩展名)靠前者优先
    scored = sorted(
        ((compute_q(p, pct_sharp, pct_topiq), p) for p in pool),
        key=lambda x: (-x[0], _tie_stem(x[1])))

    # 按鸟种分组执行配额: 排序用全局 Q, 配额在种内切
    # (species=None 全部归单组, 退化为全局配额)
    groups: Dict[Optional[str], List[tuple]] = {}
    for q, p in scored:
        groups.setdefault(p.species, []).append((q, p))

    for members in groups.values():
        gn = len(members)
        # 小样本自然满足: n=1 → c3=1,c2=1(3★ 受锐度兜底/眼睛封顶约束, 否则 2★);
        # n=2 → c3=1,c2=1(最多 1 张 3★, 另一张 2★, 无 1★)
        c3 = math.ceil(gn * quota3 / 100.0)
        c2 = math.ceil(gn * quota2 / 100.0)
        for gidx, (q, p) in enumerate(members):
            if gidx < c3 and p.norm_sharpness >= QUOTA3_SHARP_FLOOR:
                star = 3
                reason_key = REASON_TOP_QUOTA
            elif gidx < c3:
                # 进 3★ 配额但头部锐度未到绝对兜底 → 2★
                star = 2
                reason_key = REASON_FLOOR_CAPPED
            elif gidx < c3 + c2:
                star = 2
                reason_key = REASON_MID_QUOTA
            else:
                star = 1
                reason_key = REASON_REST_QUOTA
            # 眼睛可见度封顶: 眼<0.5 不高于 2★
            if p.best_eye < EYE_CAP_THRESHOLD and star > 2:
                star = 2
                reason_key = REASON_EYE_CAPPED
            results[p.key] = RatingV2Result(
                star, q_score=q, reason_key=reason_key,
                reason_args={
                    "percent": math.ceil((gidx + 1) * 100 / gn),
                    "rank": gidx + 1,
                    "group_size": gn,
                    "pct_sharp": pct_sharp(p.norm_sharpness),
                    "pct_topiq": (pct_topiq(p.topiq)
                                  if p.topiq is not None else None),
                    "quota3": quota3,
                    "quota2": quota2,
                    "sharp_floor3": QUOTA3_SHARP_FLOOR,
                    "pool_size": len(pool),
                })

    # 连拍组内 3★ 封顶: 每组只留 Q 最高的前 burst_cap3 张(按全局 Q 序), 其余降 2★
    if burst_cap3 and burst_cap3 > 0:
        burst_threes: Dict[object, List[object]] = {}
        for q, p in scored:
            res = results.get(p.key)
            if (p.burst_id is not None and res is not None
                    and res.rating == 3):
                burst_threes.setdefault(p.burst_id, []).append(p.key)
        for keys in burst_threes.values():
            for key in keys[burst_cap3:]:
                res = results[key]
                res.rating = 2
                res.reason_key = REASON_BURST_CAPPED
                res.reason_args["burst_cap"] = burst_cap3

    return results
