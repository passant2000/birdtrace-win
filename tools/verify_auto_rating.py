# -*- coding: utf-8 -*-
"""自动评星(SuperPicky V2, D8 新增字段)验证脚本。

覆盖:
  [1] 纯逻辑: 硬门槛(无鸟/低置信/角度/锐度/美学)与排序池隔离、Q 公式
      (0.65×pct(head_sharpness)+0.35×pct(crop_aesthetic), bisect_left/n,
      飞鸟/对焦/曝光首版不加)、按鸟种配额(ceil 30%/30%)、小样本 n=1/n=2、
      3★ 锐度兜底≥300、眼<0.5 封顶 2★、连拍组 3★ 最多 2 张、并列分数
      稳定排序 + 小写文件名(去扩展名)优先; crop_aesthetic 缺失/非法不得
      伪装成正常评分或按 0 算百分位(B/H);
  [2] 关键点三态: detection_failed(模型缺失/空输入/推理异常/超时/非法输出)
      不折算成 0 可见度、不误打成 angle_poor、未评分可重试; low_visibility
      头部锐度 ×0.8 兜底; visible 正常;
  [3] 假库端到端: 合成图片 + 注入假关键点/美学模型覆盖确定性规则、硬门槛、
      指标完整性(B)、部分成功不冻结池内评分/重试不改配额(C)、识别状态
      (I)、快照冻结、detection_failed 重试; 不覆盖 rating/aesthetic/sharpness;
  [4] 一键采纳/导入小结: auto_rating 1–3 → 写 rating; -1/0 不写; 不覆盖
      人工星; 批次结果完整传递(controller→导入页→小结)区分完整成功/部分
      成功/未完成/模型不可用/失败(A); 并发导入按 batch_id 生命周期(L);
  [5] 迁移: 旧库缺 D8 字段 → 迁移前整库备份(可回滚) + 增量加列 + 保数据;
      重开幂等; 新库字段存在;
  [6] 线程/停止(D/E): 有界守护线程池、超时不累积线程、停止快速响应;
  [7] 真实模型验收(F/G/H/M): 运行时资产(ONNX + .onnx.data + TOPIQ)检查、
      真实加载/推理、模型缺失与加载失败区分、并发首次加载单 Session、
      输出异常校验; 不以 FakeDetector/FakeScorer 冒充真实验收。

自包含: 临时库放 data/_accept/auto_rating_lib, 结束删除。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_auto_rating.py
"""
from __future__ import annotations

import math
import os
import shutil
import sqlite3
import sys
import threading
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

LIB_DIR = PROJ / "data" / "_accept" / "auto_rating_lib"
FAILED = {"v": False, "n": 0}


def check(cond, msg):
    FAILED["n"] += 1
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def approx(a, b, tol=1e-6):
    return a is not None and b is not None and abs(a - b) <= tol


# ---------- 合成场景图: (0,0) 像素红通道编码场景号, 中心棋盘格提供锐度 ----------
SCENE_MARKER = "marker"


def make_scene(path: Path, scenario: int):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (scenario * 10, 120, 120))
    d = ImageDraw.Draw(im)
    if scenario != 7:          # 7 = 平坦图(head_sharpness 低)
        for y in range(40, 200, 8):
            for x in range(60, 260, 8):
                color = (250, 250, 250) if ((x // 8 + y // 8) % 2 == 0) \
                    else (5, 5, 5)
                d.rectangle([x, y, x + 7, y + 7], fill=color)
    im.save(path, "PNG")
    return path


def scene_of(crop) -> int:
    try:
        return int(round(float(crop[0, 0, 0]) / 10.0))
    except Exception:
        return -1


class FakeDetector:
    """按场景号返回关键点可见度/抛错/超时/非法输出; 接口与真实 KeyPointDetector 一致。"""

    def __init__(self, fail=(), slow=(), sleep_s=0.35, outputs=None):
        self.fail = set(fail)
        self.slow = set(slow)
        self.sleep_s = sleep_s
        self.outputs = dict(outputs or {})   # 注入异常结构/数值(H 测试)

    def available(self):
        return True

    def detect_full(self, crop):
        code = scene_of(crop)
        if code in self.fail:
            raise RuntimeError(f"injected keypoint failure scene={code}")
        if code in self.slow:
            time.sleep(self.sleep_s)
        if code in self.outputs:
            return self.outputs[code]
        # 场景 3: 双眼都 <0.3 但喙可见 → low_visibility(头部锐度 ×0.8)
        if code == 3:
            return {"left_eye": (0.45, 0.45), "right_eye": (0.55, 0.45),
                    "beak": (0.70, 0.50),
                    "left_eye_vis": 0.20, "right_eye_vis": 0.15,
                    "beak_vis": 0.90}
        # 场景 4: 眼<0.3 且 喙<0.3 → angle_poor
        if code == 4:
            return {"left_eye": (0.45, 0.45), "right_eye": (0.55, 0.45),
                    "beak": (0.70, 0.50),
                    "left_eye_vis": 0.10, "right_eye_vis": 0.10,
                    "beak_vis": 0.10}
        # 场景 2: 眼可见但 <0.5 → 封顶 2★
        if code == 2:
            return {"left_eye": (0.45, 0.45), "right_eye": (0.55, 0.45),
                    "beak": (0.70, 0.50),
                    "left_eye_vis": 0.49, "right_eye_vis": 0.10,
                    "beak_vis": 0.90}
        return {"left_eye": (0.45, 0.45), "right_eye": (0.55, 0.45),
                "beak": (0.70, 0.50),
                "left_eye_vis": 0.95, "right_eye_vis": 0.10,
                "beak_vis": 0.90}


class FakeScorer:
    def __init__(self, low_aes=(), values=None):
        self.low_aes = set(low_aes)
        self.values = dict(values or {})

    def score_rgb(self, crop):
        code = scene_of(crop)
        if code in self.low_aes:
            return 3.0
        if code in self.values:
            return self.values[code]       # 可返回 None/NaN/超界(H 测试)
        return 6.5


# ---------- [1] 纯逻辑 ----------
def test_pure_logic():
    from app.core.auto_rating import (
        PhotoMetricsV2, assign_ratings, gate_photo, compute_q, _percentile_fn,
        REASON_NO_BIRD, REASON_LOW_CONFIDENCE, REASON_ANGLE_POOR,
        REASON_LOW_SHARPNESS, REASON_LOW_AESTHETICS, REASON_DETECTION_FAILED,
        REASON_TOP_QUOTA, REASON_FLOOR_CAPPED, REASON_MID_QUOTA,
        REASON_REST_QUOTA, REASON_EYE_CAPPED, REASON_BURST_CAPPED,
        REASON_INCOMPLETE_METRICS, STATE_DETECTION_FAILED,
    )

    def M(key, **kw):
        base = dict(key=key, filename=f"{key}.jpg", detected=True,
                    confidence=0.9, norm_sharpness=500.0, topiq=6.0,
                    best_eye=0.9, beak_vis=0.9, species="SP",
                    detection_ok=True)
        base.update(kw)
        return PhotoMetricsV2(**base)

    print("[1] 纯逻辑: 硬门槛与排序池")
    check(gate_photo(M("nb", detected=False)).rating == -1
          and gate_photo(M("nb", detected=False)).reason_key == REASON_NO_BIRD,
          "无鸟→-1 (no_bird)")
    check(gate_photo(M("lc", confidence=0.49)).rating is None
          and gate_photo(M("lc", confidence=0.49)).reason_key ==
          REASON_LOW_CONFIDENCE,
          "低置信 0.49→NULL 未评估 (low_confidence, 不是 0 淘汰)")
    check(gate_photo(M("lc2", confidence=0.50)) is None,
          "置信 0.50 边界通过")
    check(gate_photo(M("lcc", confidence=0.30,
                       species_confirmed=True)) is None,
          "已确认物种的低置信通过置信门(按指标评分)")
    r = gate_photo(M("ap", best_eye=0.29, beak_vis=0.29, norm_sharpness=10,
                     topiq=1.0))
    check(r.rating == 1 and r.reason_key == REASON_ANGLE_POOR,
          "眼<0.3 且喙<0.3→1 (angle_poor), 先于锐度/美学门")
    check(gate_photo(M("lv", best_eye=0.29, beak_vis=0.30,
                       norm_sharpness=900)) is None,
          "眼<0.3 但喙≥0.3 → 通过角度门(低可见度兜底进池)")
    r = gate_photo(M("ls", norm_sharpness=99.9))
    check(r.rating == 0 and r.reason_key == REASON_LOW_SHARPNESS,
          "head_sharpness<100→0 (low_sharpness)")
    check(gate_photo(M("ls2", norm_sharpness=100.0)) is None,
          "head_sharpness=100 边界通过")
    r = gate_photo(M("la", topiq=3.49))
    check(r.rating == 0 and r.reason_key == REASON_LOW_AESTHETICS,
          "crop_aesthetic<3.5→0 (low_aesthetics)")
    check(gate_photo(M("la2", topiq=3.5)) is None,
          "crop_aesthetic=3.5 边界通过")
    r = gate_photo(M("la3", topiq=None))
    check(r.rating is None and r.reason_key == REASON_INCOMPLETE_METRICS,
          "crop_aesthetic=None→未评分(incomplete_metrics), 不伪装成正常评分")
    r = gate_photo(M("la4", topiq=float("nan")))
    check(r.rating is None and r.reason_key == REASON_INCOMPLETE_METRICS,
          "crop_aesthetic=NaN→未评分(incomplete_metrics)")
    r = gate_photo(M("la5", topiq=99.0))
    check(r.rating is None and r.reason_key == REASON_INCOMPLETE_METRICS,
          "crop_aesthetic 超值域→未评分(incomplete_metrics)")
    r = gate_photo(M("nan_sharp", norm_sharpness=float("nan")))
    check(r.rating is None and r.reason_key == REASON_INCOMPLETE_METRICS,
          "norm_sharpness=NaN→未评分(incomplete_metrics)")
    r = gate_photo(M("nan_conf", confidence=float("nan")))
    check(r.rating is None and r.reason_key == REASON_INCOMPLETE_METRICS,
          "confidence=NaN→未评分(incomplete_metrics)")
    r = gate_photo(M("df", best_eye=0.0, beak_vis=0.0,
                     norm_sharpness=0.0, detection_ok=False,
                     keypoint_state=STATE_DETECTION_FAILED))
    check(r.rating is None and r.reason_key == REASON_DETECTION_FAILED,
          "detection_failed→未评分(NULL), 不误打成 angle_poor")
    # 硬门槛淘汰者不入池不占配额分母: 3 张有效 + 1 张 detection_failed
    valid3 = [M(f"v{i}", norm_sharpness=300 + i * 10, filename=f"v{i}.jpg")
              for i in range(3)]
    failed = M("f", detection_ok=False, keypoint_state=STATE_DETECTION_FAILED)
    res = assign_ratings(valid3 + [failed])
    stars = sorted(res[p.key].rating for p in valid3)
    check(stars == [1, 2, 3],
          f"detection_failed 不占配额分母(3张有效→1/2/3星) got {stars}")
    # 缺失指标不进入排序池、不占配额、不按 0 算百分位
    incom = M("inc", topiq=None, norm_sharpness=999.0)
    res_inc = assign_ratings(valid3 + [incom])
    check(res_inc["inc"].rating is None
          and res_inc["inc"].reason_key == REASON_INCOMPLETE_METRICS
          and sorted(res_inc[f"v{i}"].rating for i in range(3)) == [1, 2, 3]
          and res_inc["v0"].reason_args.get("pool_size") == 3,
          "指标缺失照片不进排序池/不占配额/不伪造评分")
    check(res["f"].rating is None
          and res["f"].reason_key == REASON_DETECTION_FAILED,
          "detection_failed 结果为 NULL/未评分")
    check(res["v0"].reason_args.get("pool_size") == 3,
          f"排序池大小=3 (got {res['v0'].reason_args.get('pool_size')})")
    gated = [M("g1", confidence=0.1), M("g2", norm_sharpness=10),
             M("g3", topiq=1.0)]
    res2 = assign_ratings(valid3 + gated)
    check(sorted(res2[f"v{i}"].rating for i in range(3)) == [1, 2, 3]
          and res2["g1"].rating is None
          and res2["g1"].reason_key == REASON_LOW_CONFIDENCE
          and res2["g2"].rating == 0 and res2["g3"].rating == 0,
          "硬门槛淘汰者不入池(有效3张仍1/2/3星, 低置信未评估NULL, 淘汰者0)")

    print("[2] Q 公式/百分位/并列/配额/小样本/兜底/封顶/连拍")
    pool3 = [M(f"q{i}", norm_sharpness=v, topiq=4.0 + i,
               filename=f"q{i}.jpg")
             for i, v in enumerate((100.0, 200.0, 300.0))]
    resq = assign_ratings(pool3)
    # pct: bisect_left([100,200,300], v)/3 → 0, 1/3, 2/3; Q=0.65*pct+0.35*pct
    check(approx(resq["q0"].q_score, 0.0)
          and approx(resq["q1"].q_score, 1.0 / 3.0)
          and approx(resq["q2"].q_score, 2.0 / 3.0),
          f"Q=0.65*pct_sharp+0.35*pct_topiq 精确值 "
          f"({resq['q0'].q_score}, {resq['q1'].q_score}, {resq['q2'].q_score})")

    # 按鸟种分组: A×10 → 3个3★/3个2★/4个1★; B×1(锐度≥300,眼≥0.5)→3★
    species_a = [M(f"a{i:02d}", species="A", norm_sharpness=300 + i * 10,
                   topiq=5 + i * 0.1, filename=f"a{i:02d}.jpg")
                 for i in range(10)]
    species_b = [M("b0", species="B", norm_sharpness=350, topiq=5.0,
                   filename="b0.jpg")]
    resa = assign_ratings(species_a + species_b)
    counts = {s: sum(1 for i in range(10)
                     if resa[f"a{i:02d}"].rating == s) for s in (1, 2, 3)}
    check(counts == {1: 4, 2: 3, 3: 3},
          f"种内配额 n=10: 3★=ceil(3)=3, 2★=3, 其余1★ (got {counts})")
    check(resa["a09"].reason_key == REASON_TOP_QUOTA
          and resa["a06"].reason_key == REASON_MID_QUOTA
          and resa["a03"].reason_key == REASON_REST_QUOTA,
          "配额原因 top_quota/mid_quota/rest_quota")
    check(resa["b0"].rating == 3 and resa["b0"].reason_key == REASON_TOP_QUOTA,
          "按鸟种分组: 小样本鸟种 B×1 保底 3★")
    # ceil: n=4 → 3★=2, 2★=2, 1★=0
    species_c = [M(f"c{i}", species="C", norm_sharpness=400 + i,
                   filename=f"c{i}.jpg") for i in range(4)]
    resc = assign_ratings(species_c)
    cc = {s: sum(1 for i in range(4) if resc[f"c{i}"].rating == s)
          for s in (1, 2, 3)}
    check(cc == {1: 0, 2: 2, 3: 2}, f"ceil 配额 n=4→2/2/0 (got {cc})")

    print("[2b] 小样本 n=1 / n=2")
    r = assign_ratings([M("s1", norm_sharpness=300.0, best_eye=0.5)])
    check(r["s1"].rating == 3,
          "n=1: 锐度≥300 且眼≥0.5 → 3★")
    r = assign_ratings([M("s1b", norm_sharpness=299.9, best_eye=0.9)])
    check(r["s1b"].rating == 2 and r["s1b"].reason_key == REASON_FLOOR_CAPPED,
          "n=1: 锐度<300 → 2★ (floor_capped)")
    r = assign_ratings([M("s1c", norm_sharpness=600.0, best_eye=0.49)])
    check(r["s1c"].rating == 2 and r["s1c"].reason_key == REASON_EYE_CAPPED,
          "n=1: 眼<0.5 → 2★ (eye_capped)")
    n2 = [M("n2a", norm_sharpness=600, topiq=8, filename="a.jpg"),
          M("n2b", norm_sharpness=500, topiq=6, filename="b.jpg")]
    r = assign_ratings(n2)
    check(sorted(r[k].rating for k in ("n2a", "n2b")) == [2, 3]
          and r["n2a"].rating == 3 and r["n2b"].rating == 2,
          "n=2: 最多 1 张 3★, 另一张 2★ (无 1★)")
    n2b = [M("n2c", norm_sharpness=299, filename="a.jpg"),
           M("n2d", norm_sharpness=250, filename="b.jpg")]
    r = assign_ratings(n2b)
    check(r["n2c"].rating == 2 and r["n2d"].rating == 2,
          "n=2: 锐度<300 时两张都 2★ (无 1★)")
    n2c = [M("n2e", norm_sharpness=600, best_eye=0.49, filename="a.jpg"),
           M("n2f", norm_sharpness=550, best_eye=0.9, filename="b.jpg")]
    r = assign_ratings(n2c)
    check(r["n2e"].rating == 2 and r["n2f"].rating == 2,
          "n=2: 最高分眼<0.5 封顶 2★ → 另一张也只 2★ (无 3★)")

    print("[2c] 3★ 锐度兜底 / 眼封顶 / 连拍组封顶 / 并列文件名")
    flat10 = [M(f"f{i:02d}", norm_sharpness=200 + i, topiq=5 + i * 0.1,
                filename=f"f{i:02d}.jpg") for i in range(10)]
    r = assign_ratings(flat10)
    check(all(r[f"f{i:02d}"].rating != 3 for i in range(10)),
          "全部锐度<300 → 0 张 3★")
    check(r["f09"].rating == 2 and r["f09"].reason_key == REASON_FLOOR_CAPPED,
          "进 3★ 配额但锐度<300 → 2★ (floor_capped)")
    eye10 = [M(f"e{i:02d}", norm_sharpness=400 + i, best_eye=0.49,
               filename=f"e{i:02d}.jpg") for i in range(10)]
    r = assign_ratings(eye10)
    check(all(r[f"e{i:02d}"].rating != 3 for i in range(10))
          and r["e09"].reason_key == REASON_EYE_CAPPED,
          "眼<0.5 封顶 2★(eye_capped)")
    burst10 = [M(f"bu{i:02d}", norm_sharpness=400 + i, topiq=8,
                 burst_id="g1" if i >= 7 else None,
                 filename=f"bu{i:02d}.jpg") for i in range(10)]
    r = assign_ratings(burst10)
    check(r["bu09"].rating == 3 and r["bu08"].rating == 3
          and r["bu07"].rating == 2
          and r["bu07"].reason_key == REASON_BURST_CAPPED,
          "连拍组同组 3★ 最多 2 张(第3张降2★ burst_capped)")
    tie = [M("tie_b", norm_sharpness=500, topiq=6, filename="B.JPG"),
           M("tie_a", norm_sharpness=500, topiq=6, filename="a.jpg")]
    r = assign_ratings(tie)
    check(r["tie_a"].rating == 3 and r["tie_b"].rating == 2,
          "并列分数: 小写文件名(去扩展名) a 优先于 B")


# ---------- [3] 关键点三态/头部锐度 ----------
def test_keypoint_states():
    from app.core.auto_rating import (
        classify_keypoint_state, STATE_VISIBLE, STATE_LOW_VISIBILITY,
        STATE_DETECTION_FAILED)
    from app.core.sharpness import head_sharpness_full
    from app.core.auto_rating_worker import detect_keypoints, compute_row_metrics
    import numpy as np

    print("[3] 关键点三态 / 头部锐度 ×0.8 兜底")
    check(classify_keypoint_state(0.8, 0.1, 0.9) == STATE_VISIBLE,
          "单眼≥0.3 → visible")
    check(classify_keypoint_state(0.29, 0.29, 0.9) == STATE_LOW_VISIBILITY,
          "双眼<0.3(喙可见) → low_visibility")
    check(classify_keypoint_state(0.1, 0.2, 0.1) == STATE_LOW_VISIBILITY,
          "双眼<0.3(喙也<0.3) → 仍是 low_visibility 状态(硬门槛另判 angle_poor)")

    # 带纹理的合成图用于 ×0.8 校验
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (120, 140, 160))
    d = ImageDraw.Draw(im)
    for y in range(40, 200, 8):
        for x in range(60, 260, 8):
            d.rectangle([x, y, x + 7, y + 7],
                        fill=(250, 250, 250) if ((x // 8 + y // 8) % 2 == 0)
                        else (5, 5, 5))
    sharp = np.asarray(im)
    normal = head_sharpness_full(
        sharp, (0.45, 0.45), (0.55, 0.45), (0.70, 0.50),
        0.9, 0.1, 0.9, box_size=280)
    low = head_sharpness_full(
        sharp, (0.45, 0.45), (0.55, 0.45), (0.70, 0.50),
        0.2, 0.1, 0.9, box_size=280)
    check(normal is not None and low is not None and normal > 300,
          f"正常可见度头部锐度>300 (got {normal})")
    check(approx(low, normal * 0.8, tol=1e-4),
          f"low_visibility 头部锐度 = 正常 ×0.8 ({low} vs {normal * 0.8})")

    # detection_failed 各路径
    check(detect_keypoints(None, sharp)[0] == STATE_DETECTION_FAILED,
          "模型缺失(None) → detection_failed")

    class Missing:
        def available(self):
            return False

        def detect_full(self, crop):
            raise FileNotFoundError("no model")

    check(detect_keypoints(Missing(), sharp)[0] == STATE_DETECTION_FAILED,
          "模型文件不存在 → detection_failed")
    marked = sharp.copy()
    marked[0, 0] = (10, 120, 120)      # 场景号 1: FakeDetector 可按场景注入
    check(detect_keypoints(FakeDetector(fail={1}), marked)[0]
          == STATE_DETECTION_FAILED,
          "推理抛异常 → detection_failed")
    check(detect_keypoints(FakeDetector(), np.zeros((0, 0, 3), dtype=np.uint8))[0]
          == STATE_DETECTION_FAILED,
          "输入为空 → detection_failed")
    check(detect_keypoints(FakeDetector(slow={1}, sleep_s=0.3), marked,
                           timeout_s=0.05)[0] == STATE_DETECTION_FAILED,
          "推理超时 → detection_failed")
    # H: 模型输出异常(NaN/Inf/超界/结构非法) → detection_failed, 不产生正常指标
    good_kp = {"left_eye": (0.45, 0.45), "right_eye": (0.55, 0.45),
               "beak": (0.70, 0.50),
               "left_eye_vis": 0.95, "right_eye_vis": 0.10,
               "beak_vis": 0.90}
    bad_cases = [
        ("NaN 可见度", dict(good_kp, left_eye_vis=float("nan"))),
        ("Inf 坐标", dict(good_kp, left_eye=(float("inf"), 0.4))),
        ("坐标越界>1", dict(good_kp, left_eye=(1.5, 0.4))),
        ("坐标越界<0", dict(good_kp, beak=(-0.2, 0.5))),
        ("可见度越界", dict(good_kp, beak_vis=1.4)),
        ("缺字段", {"left_eye": (0.4, 0.4), "right_eye": (0.5, 0.4),
                  "beak": (0.6, 0.4), "left_eye_vis": 0.9}),
        ("坐标结构非法", dict(good_kp, left_eye=(0.4,))),
        ("返回非 dict", ["bad"]),
    ]
    for label, bad_out in bad_cases:
        marked_b = marked.copy()
        # scene 1：使用 outputs 注入异常输出
        st_b, kp_b = detect_keypoints(
            FakeDetector(outputs={1: bad_out}), marked_b)
        check(st_b == STATE_DETECTION_FAILED and kp_b is None,
              f"关键点输出异常({label}) → detection_failed")
    st_bad, _ = detect_keypoints(
        FakeDetector(outputs={1: good_kp}), marked)
    check(st_bad == STATE_VISIBLE, "合法关键点输出边界通过")

    # low_visibility 指标层(head_sharpness ×0.8), 不误判 angle_poor
    img_dir = LIB_DIR / "kp"
    img_dir.mkdir(parents=True, exist_ok=True)
    p3 = make_scene(img_dir / "scene3.png", 3)
    row = {"id": 330, "path": str(p3), "species_code": "SP",
           "confidence": 0.9, "box_json": "[10,10,310,230]",
           "iso": 800, "group_id": None}
    out = compute_row_metrics(row, FakeDetector(), FakeScorer())
    check(out["state"] == STATE_LOW_VISIBILITY,
          f"low_visibility 状态 (got {out['state']})")
    check(out["eye_vis"] is not None and out["eye_vis"] < 0.3
          and out["beak_vis"] is not None and out["beak_vis"] >= 0.3,
          "low_visibility 眼<0.3 喙≥0.3 原始可见度保留")
    check(out["head_sharpness"] is not None and out["head_sharpness"] > 300,
          f"low_visibility 头部锐度 ×0.8 后仍>300 (got {out['head_sharpness']})")
    p4 = make_scene(img_dir / "scene4.png", 4)
    row4 = dict(row, path=str(p4))
    out4 = compute_row_metrics(row4, FakeDetector(), FakeScorer())
    check(out4["eye_vis"] is not None and out4["eye_vis"] < 0.3
          and out4["beak_vis"] is not None and out4["beak_vis"] < 0.3,
          "angle_poor 场景原始可见度(非 detection_failed)")
    from app.core.auto_rating import PhotoMetricsV2, assign_ratings
    res4 = assign_ratings([out4["metrics"]])
    check(res4[330].rating == 1 and res4[330].reason_key == "angle_poor",
          "眼喙均<0.3 且正常推理 → 1 angle_poor")
    res_lv = assign_ratings([out["metrics"]])
    check(res_lv[330].rating == 2 and res_lv[330].reason_key == "eye_capped",
          f"low_visibility 进池且眼<0.5 封顶 2★ (got {res_lv[330]})")

    # detection_failed 指标层: 显式不写 0 可见度
    out_fail = compute_row_metrics(
        row, FakeDetector(fail={3}), FakeScorer())
    check(out_fail["metrics"].detection_ok is False
          and out_fail["eye_vis"] is None and out_fail["beak_vis"] is None
          and out_fail["head_sharpness"] is None,
          "detection_failed 不折算成 0 可见度/0 锐度")
    res_fail = assign_ratings([out_fail["metrics"]])
    check(res_fail[330].rating is None
          and res_fail[330].reason_key == "detection_failed",
          "detection_failed 未评分(NULL), 不是 angle_poor")


# ---------- 假库 helpers ----------
def new_lib(root: Path):
    from app.db import Library
    lib = Library(root)
    for code in ("SPA", "SPB", "SPC", "SPD", "SPE", "SPF", "SPG", "SPH"):
        lib.conn.execute(
            "INSERT OR IGNORE INTO species(code,cn,en) VALUES(?,?,?)",
            (code, code, code))
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    lib.conn.commit()
    return lib


def new_batch(lib) -> int:
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    lib.conn.commit()
    return lib.conn.execute("SELECT MAX(id) FROM batches").fetchone()[0]


def add_photo_row(lib, batch_id, folder: Path, name: str, scene: int,
                  code: str | None, conf: float | None = None,
                  *, rating=0, aesthetic=None, sharpness=None,
                  iso=800, dt="2026-12-01 10:00:00",
                  group_id=None, rec_fail=None, no_bird=False,
                  record_rank=1):
    """造一张合成照片行。

    K 修正: 无 species_code 时必须显式区分识别状态, 不再默认成“无鸟”:
      · no_bird=True        → 明确无鸟终态(无记录 + rec_fail=3, auto_rating=-1);
      · rec_fail=1/2        → 识别失败(无记录, 可重试, auto_rating 保持 NULL);
      · rec_fail=0/未传      → 尚未识别(无记录, 可重试, auto_rating 保持 NULL);
      · record_rank=2       → 有记录但无 rank=1 生效鸟种(结果不完整未知, NULL)。
    """
    p = make_scene(folder / name, scene)
    pid = lib.add_photo(str(p), f"h_{name}", p.stat().st_size,
                        p.stat().st_mtime, 320, 240, batch_id)
    lib.conn.execute(
        "INSERT INTO exif(photo_id,dt_original,iso) VALUES(?,?,?)",
        (pid, dt, iso))
    if code is not None:
        lib.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,"
            "source,box_json) VALUES(?,?,?,?,?,?)",
            (pid, code, int(record_rank),
             conf if conf is not None else 0.9, "detect",
             '[10,10,310,230]'))
    if no_bird:
        rec_fail = 3
    elif rec_fail is None:
        rec_fail = 0
    lib.conn.execute(
        "UPDATE photos SET rating=?, aesthetic=?, sharpness=?, group_id=?, "
        "rec_fail=? WHERE id=?",
        (rating, aesthetic, sharpness, group_id, int(rec_fail), pid))
    lib.conn.commit()
    return pid


def photo_auto(lib, pid):
    r = lib.conn.execute(
        "SELECT eye_vis, beak_vis, head_sharpness, crop_aesthetic, "
        "auto_rating, auto_reason, rating, aesthetic, sharpness "
        "FROM photos WHERE id=?", (pid,)).fetchone()
    return dict(r)


# ---------- [4] 假库端到端 ----------
def test_e2e():
    from app.core.auto_rating_worker import run_auto_rating_batch
    print("[4] 假库端到端: 指标写入/硬门槛/三态/不覆盖既有列/快照冻结")
    root = LIB_DIR / "e2e_lib"
    lib = new_lib(root)
    img_dir = root / "imgs"
    img_dir.mkdir(parents=True, exist_ok=True)
    bid1 = new_batch(lib)

    # 同种 SPA 两张(n=2): manual 有 rating/aesthetic/sharpness, 另一张高分
    p_manual = add_photo_row(lib, bid1, img_dir, "a_manual.png", 1, "SPA",
                             rating=2, aesthetic=7.7, sharpness=321.25,
                             dt="2026-12-01 10:00:00")
    p_top = add_photo_row(lib, bid1, img_dir, "b_top.png", 8, "SPA",
                          dt="2026-12-01 10:00:01")
    # 各硬门槛/三态场景(不同鸟种避免相互影响配额)
    p_angle = add_photo_row(lib, bid1, img_dir, "c_angle.png", 4, "SPB")
    p_lowvis = add_photo_row(lib, bid1, img_dir, "d_lowvis.png", 3, "SPC")
    p_lowaes = add_photo_row(lib, bid1, img_dir, "e_lowaes.png", 6, "SPD")
    p_lowsharp = add_photo_row(lib, bid1, img_dir, "f_lowsharp.png", 7, "SPE")
    p_lowconf = add_photo_row(lib, bid1, img_dir, "h_lowconf.png", 1, "SPF",
                              conf=0.4)
    # K: 明确无鸟 = 无记录 + rec_fail=3(不是默认 0 的“尚未识别”)
    p_nobird = add_photo_row(lib, bid1, img_dir, "i_nobird.png", 1, None,
                             no_bird=True)
    p_single_hi = add_photo_row(lib, bid1, img_dir, "j_hi.png", 9, "SPH")

    det = FakeDetector()
    sc = FakeScorer(low_aes={6}, values={8: 7.0, 9: 8.0})
    sum1 = run_auto_rating_batch(lib, bid1, root, detector=det, scorer=sc)
    check(sum1["total"] == 9 and sum1["done"] == 9 and sum1["ok"] == 9
          and sum1["failed"] == 0 and sum1["detection_failed"] == 0
          and sum1["deferred"] == 0
          and sum1["status"] == "complete" and sum1["frozen"] is True,
          f"完整批次统计/状态 (got {sum1})")

    r_no = photo_auto(lib, p_nobird)
    check(r_no["auto_rating"] == -1 and r_no["auto_reason"] == "no_bird",
          f"明确无鸟(rec_fail=3)→-1/no_bird "
          f"(got {r_no['auto_rating']}/{r_no['auto_reason']})")
    r_lc = photo_auto(lib, p_lowconf)
    check(r_lc["auto_rating"] is None
          and r_lc["auto_reason"] == "low_confidence"
          and r_lc["eye_vis"] is not None and r_lc["beak_vis"] is not None
          and r_lc["head_sharpness"] is not None
          and r_lc["crop_aesthetic"] is not None,
          f"低置信→未评估(NULL)/low_confidence 且技术指标照算落库 (got {r_lc})")
    r_ang = photo_auto(lib, p_angle)
    check(r_ang["auto_rating"] == 1 and r_ang["auto_reason"] == "angle_poor"
          and r_ang["eye_vis"] is not None
          and r_ang["eye_vis"] < 0.3 and r_ang["beak_vis"] < 0.3,
          f"眼喙<0.3→1/angle_poor 且保留原始可见度 (got {r_ang})")
    r_ls = photo_auto(lib, p_lowsharp)
    check(r_ls["auto_rating"] == 0 and r_ls["auto_reason"] == "low_sharpness"
          and r_ls["head_sharpness"] is not None
          and r_ls["head_sharpness"] < 100,
          f"头部锐度<100→0/low_sharpness (got {r_ls})")
    r_la = photo_auto(lib, p_lowaes)
    check(r_la["auto_rating"] == 0 and r_la["auto_reason"] == "low_aesthetics"
          and approx(r_la["crop_aesthetic"], 3.0),
          f"crop_aesthetic<3.5→0/low_aesthetics (got {r_la})")
    r_lv = photo_auto(lib, p_lowvis)
    check(r_lv["auto_rating"] == 2 and r_lv["auto_reason"] != "angle_poor"
          and r_lv["eye_vis"] is not None and r_lv["eye_vis"] < 0.3
          and r_lv["beak_vis"] is not None and r_lv["beak_vis"] >= 0.3
          and r_lv["head_sharpness"] is not None
          and r_lv["head_sharpness"] > 300
          and r_lv["crop_aesthetic"] is not None,
          f"low_visibility 非 angle_poor、×0.8 兜底、眼<0.5 封顶2★ (got {r_lv})")
    r_top = photo_auto(lib, p_top)
    r_man = photo_auto(lib, p_manual)
    check({r_top["auto_rating"], r_man["auto_rating"]} == {2, 3}
          and r_top["auto_rating"] == 3,
          f"n=2 同种: 高分3★/另一张2★ (got {r_top['auto_rating']},"
          f" {r_man['auto_rating']})")
    check(r_man["rating"] == 2 and r_man["aesthetic"] == 7.7
          and r_man["sharpness"] == 321.25,
          "建议星不覆盖人工 rating / 既有 aesthetic / sharpness")
    check(r_top["rating"] == 0, "非人工星照片 rating 保持 0(建议只写 auto_rating)")
    check(photo_auto(lib, p_single_hi)["auto_rating"] == 3
          and photo_auto(lib, p_single_hi)["auto_reason"] == "top_quota",
          "n=1: 锐度≥300 且眼≥0.5 → 3★/top_quota")
    check(r_top["eye_vis"] is not None and r_top["beak_vis"] is not None
          and r_top["head_sharpness"] is not None
          and r_top["crop_aesthetic"] is not None,
          "建议星照片写全 eye_vis/beak_vis/head_sharpness/crop_aesthetic")
    check(r_top["head_sharpness"] == r_top["head_sharpness"]
          and r_man["eye_vis"] is not None,
          "head_sharpness 为数值")

    # 快照不可变: 新批加入后旧批 auto_rating/auto_reason 不重算
    before = {pid: (photo_auto(lib, pid)["auto_rating"],
                    photo_auto(lib, pid)["auto_reason"])
              for pid in (p_manual, p_top, p_angle, p_lowvis, p_lowaes,
                          p_lowsharp, p_lowconf, p_nobird, p_single_hi)}
    bid2 = new_batch(lib)
    q2a = add_photo_row(lib, bid2, img_dir, "k2a.png", 9, "SPA")
    q2b = add_photo_row(lib, bid2, img_dir, "k2b.png", 10, "SPA")
    sum2 = run_auto_rating_batch(lib, bid2, root, detector=det,
                                 scorer=FakeScorer(values={9: 8.0, 10: 6.0}))
    after = {pid: (photo_auto(lib, pid)["auto_rating"],
                   photo_auto(lib, pid)["auto_reason"]) for pid in before}
    check(after == before, "新批加入不重算旧批(快照冻结)")
    r2 = sorted(photo_auto(lib, p)["auto_rating"] for p in (q2a, q2b))
    check(r2 == [2, 3], f"新批 n=2 正常评星 (got {r2})")
    check(sum2["ok"] == 2 and sum2["status"] == "complete", "新批 done/ok=2")

    # detection_failed 可重试: 新批 retry
    bid3 = new_batch(lib)
    p_retry = add_photo_row(lib, bid3, img_dir, "m_retry.png", 5, "SPF")
    sum3_fail = run_auto_rating_batch(
        lib, bid3, root, detector=FakeDetector(fail={5}), scorer=sc)
    r1 = photo_auto(lib, p_retry)
    check(sum3_fail["ok"] == 0 and sum3_fail["detection_failed"] == 1
          and sum3_fail["status"] == "incomplete"
          and sum3_fail["frozen"] is False
          and r1["auto_rating"] is None
          and r1["auto_reason"] == "detection_failed",
          f"detection_failed 首次未评分/批次未冻结 (got {sum3_fail})")
    check(len(lib.pending_auto_rating(bid3)) == 1,
          "detection_failed 留在待评队列(可重试)")
    sum3 = run_auto_rating_batch(lib, bid3, root, detector=FakeDetector(),
                                 scorer=sc)
    r2 = photo_auto(lib, p_retry)
    check(sum3["ok"] == 1 and sum3["status"] == "complete"
          and r2["auto_rating"] == 3
          and r2["auto_reason"] == "top_quota"
          and r2["head_sharpness"] is not None,
          f"重试成功补评 3★/top_quota (got {r2})")
    check(lib.pending_auto_rating(bid3) == [],
          "重试成功后不再留在待评队列")

    # 模型缺失: 显式 detector=None → missing_model/detection_failed, 非 angle_poor
    bid4 = new_batch(lib)
    p_nomodel = add_photo_row(lib, bid4, img_dir, "n_nomodel.png", 1, "SPA")
    sum4 = run_auto_rating_batch(lib, bid4, root, detector=None,
                                 scorer=FakeScorer())
    r4 = photo_auto(lib, p_nomodel)
    check(sum4.get("missing_model") is True
          and sum4.get("status") == "model_unavailable"
          and sum4["detection_failed"] == 1
          and r4["auto_rating"] is None
          and r4["auto_reason"] == "detection_failed"
          and r4["eye_vis"] is None and r4["beak_vis"] is None
          and r4["head_sharpness"] is None,
          f"模型缺失→model_unavailable/detection_failed, 不误打 angle_poor "
          f"(got {sum4.get('status')}, {r4})")
    check(r4["crop_aesthetic"] is not None,
          "模型缺失时鸟裁剪区美学仍按可用模型计算(不覆盖 aesthetic)")

    # 推理超时 → detection_failed
    bid5 = new_batch(lib)
    p_slow = add_photo_row(lib, bid5, img_dir, "o_slow.png", 1, "SPA")
    sum5 = run_auto_rating_batch(lib, bid5, root,
                                 detector=FakeDetector(slow={1}, sleep_s=0.3),
                                 scorer=FakeScorer(), timeout_s=0.05)
    r5 = photo_auto(lib, p_slow)
    check(r5["auto_rating"] is None
          and r5["auto_reason"] == "detection_failed"
          and sum5["detection_failed"] == 1
          and sum5["status"] == "incomplete",
          "推理超时→detection_failed(不是 angle_poor)")

    # 连拍组端到端: 同批 3 张同种同时间 2 秒内 + 同画面 → group_bursts 本地
    # 计算由 group_id 传入(这里直接写 group_id 模拟 BurstWorker 结果)
    bid6 = new_batch(lib)
    burst_ids = [add_photo_row(lib, bid6, img_dir, f"p_burst{i}.png",
                               8, "SPA", dt=f"2026-12-02 10:00:0{i}",
                               group_id="g_burst")
                 for i in range(3)]
    for i in range(7):
        add_photo_row(lib, bid6, img_dir, f"p_other{i}.png", 10, "SPA",
                      dt=f"2026-12-02 11:00:0{i}",
                      group_id=None)
    sum6 = run_auto_rating_batch(lib, bid6, root, detector=FakeDetector(),
                                 scorer=FakeScorer(values={8: 9.0, 10: 5.0}))
    bb = sorted(photo_auto(lib, p)["auto_rating"] for p in burst_ids)
    br = [photo_auto(lib, p)["auto_reason"] for p in burst_ids]
    check(bb == [2, 3, 3] and br.count("burst_capped") == 1
          and sum6["status"] == "complete",
          f"连拍组 3★ 封顶: 3 张里只 2 张 3★, 另 1 张 2★/burst_capped "
          f"(got {bb}, {br})")

    # ---- 一键采纳 ----
    print("[5] 一键采纳 / 导入小结提示")
    before_rows = {r["id"]: dict(r) for r in lib.conn.execute(
        "SELECT id, rating, auto_rating FROM photos WHERE batch_id=?",
        (bid1,)).fetchall()}
    expect = {pid: (int(row["auto_rating"])
                    if (row["auto_rating"] is not None
                        and 1 <= int(row["auto_rating"]) <= 3
                        and int(row["rating"] or 0) == 0)
                    else int(row["rating"] or 0))
              for pid, row in before_rows.items()}
    n_adopt = lib.adopt_auto_rating(batch_id=bid1)
    after_rows = {r["id"]: dict(r) for r in lib.conn.execute(
        "SELECT id, rating, auto_rating FROM photos WHERE batch_id=?",
        (bid1,)).fetchall()}
    check(all(int(after_rows[pid]["rating"]) == expect[pid]
              for pid in before_rows),
          "采纳: auto_rating 1–3 写 rating, -1/0 不写, 人工星不覆盖")
    n_expect = sum(1 for pid in before_rows
                   if int(after_rows[pid]["rating"])
                   != int(before_rows[pid]["rating"] or 0))
    check(n_adopt == n_expect and n_adopt > 0,
          f"采纳计数={n_adopt} (预期变化 {n_expect} 张)")
    check(photo_auto(lib, p_manual)["rating"] == 2,
          "人工已评星照片(2★)采纳后仍为 2★")
    check(photo_auto(lib, p_angle)["rating"] == 1,
          "auto_rating=1 被采纳写 rating=1")
    check(photo_auto(lib, p_lowaes)["rating"] == 0
          and photo_auto(lib, p_lowsharp)["rating"] == 0
          and photo_auto(lib, p_nobird)["rating"] == 0
          and photo_auto(lib, p_lowconf)["rating"] == 0,
          "auto_rating 0/-1/NULL 不写 rating")
    check(all(after_rows[pid]["auto_rating"]
              == before_rows[pid]["auto_rating"] for pid in before_rows),
          "采纳不改 auto_rating 原值")
    # 单张采纳接口
    bid7 = new_batch(lib)
    p7 = add_photo_row(lib, bid7, img_dir, "q7.png", 1, "SPA")
    lib.conn.execute("UPDATE photos SET auto_rating=2 WHERE id=?", (p7,))
    lib.conn.commit()
    check(lib.adopt_auto_rating([p7]) == 1
          and photo_auto(lib, p7)["rating"] == 2,
          "单张 photo_ids 采纳接口可用")

    # UI: ImportSummaryDialog 提示 + 一键采纳按钮(旧调用无 rating_result)
    try:
        from PySide6.QtWidgets import QApplication, QPushButton
        app = QApplication.instance() or QApplication(sys.argv)
        from app import theme, i18n
        theme.apply_theme(app, "light")
        i18n.set_lang("zh")
        from app.ui.import_summary import ImportSummaryDialog
        bid8 = new_batch(lib)
        p8 = add_photo_row(lib, bid8, img_dir, "r8.png", 1, "SPA")
        lib.conn.execute(
            "UPDATE photos SET auto_rating=2, auto_reason='mid_quota' "
            "WHERE id=?", (p8,))
        lib.conn.commit()
        dlg = ImportSummaryDialog(lib, bid8, new_ids=[p8])
        check("已自动评定星级，请自行确认修改" in dlg.auto_hint.text(),
              "导入小结提示「已自动评定星级，请自行确认修改」")
        check(dlg.b_adopt.isEnabled(),
              "导入小结「一键采纳建议星级」按钮可用")
        names = [b.text() for b in dlg.findChildren(QPushButton)]
        check(any("一键采纳" in x for x in names),
              f"一键采纳按钮存在: {names}")
        dlg.b_adopt.click()
        app.processEvents()
        check(photo_auto(lib, p8)["rating"] == 2,
              "小结一键采纳写入 rating=2")
        check(not dlg.b_adopt.isEnabled() and dlg.adoptable_n == 0,
              "采纳后按钮禁用(无可采纳)")
        dlg.close()
        dlg.deleteLater()
        app.processEvents()
    except Exception as exc:
        check(False, f"导入小结 UI 验证异常: {exc}")

    lib.close()


# ---------- B/C/I/J 指标完整性、重试配额、识别状态、重置 ----------
def test_metric_completeness_retry():
    from app.core.auto_rating_worker import (
        run_auto_rating_batch, compute_row_metrics)
    print("[4b] B/C: 指标缺失不写正式评分 / 部分成功不冻结 / 重试不改配额")
    root = LIB_DIR / "metric_lib"
    lib = new_lib(root)
    img_dir = root / "imgs"
    img_dir.mkdir(parents=True, exist_ok=True)

    # B: 单张 TOPIQ 缺失(仿真美学推理失败/缺模型) → 保留部分指标, NULL 评分
    bid = new_batch(lib)
    p1 = add_photo_row(lib, bid, img_dir, "m1.png", 9, "SPA", rating=2)
    sum_b1 = run_auto_rating_batch(
        lib, bid, root, detector=FakeDetector(),
        scorer=FakeScorer(values={9: None}))
    r1 = photo_auto(lib, p1)
    check(sum_b1["status"] == "incomplete"
          and sum_b1["incomplete_metrics"] == 1 and sum_b1["ok"] == 0
          and r1["auto_rating"] is None
          and r1["auto_reason"] == "incomplete_metrics"
          and r1["crop_aesthetic"] is None
          and r1["eye_vis"] is not None
          and r1["head_sharpness"] is not None
          and r1["rating"] == 2,
          f"TOPIQ 缺失→不写正式评分, 保留部分指标且不覆盖人工 rating (got {r1})")
    check(len(lib.pending_auto_rating(bid)) == 1,
          "指标不完整照片留在待评队列(可重算)")
    sum_b2 = run_auto_rating_batch(
        lib, bid, root, detector=FakeDetector(),
        scorer=FakeScorer(values={9: 8.0}))
    r1b = photo_auto(lib, p1)
    check(sum_b2["status"] == "complete" and sum_b2["ok"] == 1
          and r1b["auto_rating"] == 3 and r1b["auto_reason"] == "top_quota"
          and approx(r1b["crop_aesthetic"], 8.0)
          and r1b["rating"] == 2,
          f"指标补齐后重算正式评分, 人工 rating 仍为 2 (got {r1b})")

    # B/H: TOPIQ 非法输出(NaN/Inf/越界/非数值) 按推理失败处理
    p_bad = make_scene(img_dir / "bad_topiq.png", 9)
    row_bad = {"id": 990, "path": str(p_bad), "species_code": "SPA",
               "confidence": 0.9, "box_json": "[10,10,310,230]",
               "iso": 800, "group_id": None}
    for label, bad_val in (("None", None), ("NaN", float("nan")),
                           ("Inf", float("inf")), ("<1", 0.5),
                           (">10", 10.5), ("非数值", "bad")):
        out = compute_row_metrics(
            row_bad, FakeDetector(), FakeScorer(values={9: bad_val}))
        check(out["incomplete"] is True
              and out["reason"] == "incomplete_metrics"
              and out["crop_aesthetic"] is None,
              f"TOPIQ 非法输出({label})→指标不完整, 不生成正常评分")

    # B: 同批一张指标缺失 + 一张完整 → 完整个体暂不冻结批次评分
    bid2 = new_batch(lib)
    pa = add_photo_row(lib, bid2, img_dir, "mix_a.png", 8, "SPB")
    pb = add_photo_row(lib, bid2, img_dir, "mix_b.png", 9, "SPB")
    sum_mix = run_auto_rating_batch(
        lib, bid2, root, detector=FakeDetector(),
        scorer=FakeScorer(values={8: 7.0, 9: None}))
    ra, rb = photo_auto(lib, pa), photo_auto(lib, pb)
    check(sum_mix["status"] == "incomplete"
          and sum_mix["incomplete_metrics"] == 1
          and sum_mix["deferred"] == 1 and sum_mix["ok"] == 0
          and ra["auto_rating"] is None and rb["auto_rating"] is None
          and ra["auto_reason"] == "batch_incomplete"
          and rb["auto_reason"] == "incomplete_metrics"
          and ra["crop_aesthetic"] is not None,
          f"部分指标不完整→池内评分冻结为 NULL/batch_incomplete (got {sum_mix})")
    sum_mix2 = run_auto_rating_batch(
        lib, bid2, root, detector=FakeDetector(),
        scorer=FakeScorer(values={8: 7.0, 9: 8.0}))
    ra2, rb2 = photo_auto(lib, pa), photo_auto(lib, pb)
    check(sum_mix2["status"] == "complete" and sum_mix2["ok"] == 2
          and {ra2["auto_rating"], rb2["auto_rating"]} == {2, 3},
          f"补齐后统一重算 n=2 → 2★/3★ (got {ra2}, {rb2})")

    # C: 10 张同种首批 2 张失败 → 不冻结; 重试按完整 10 张算配额
    bid3 = new_batch(lib)
    # 不同拍摄时间避免被本地连拍分组(同种同画面 3★ 上限 2 张干扰配额断言)
    good_ids = [add_photo_row(lib, bid3, img_dir, f"quota_good{i}.png",
                              8, "SPA", dt=f"2026-12-03 10:{i:02d}:00")
                for i in range(8)]
    fail_ids = [add_photo_row(lib, bid3, img_dir, f"quota_fail{i}.png",
                              5, "SPA", dt=f"2026-12-03 11:{i:02d}:00")
                for i in range(2)]
    sum_c1 = run_auto_rating_batch(
        lib, bid3, root, detector=FakeDetector(fail={5}),
        scorer=FakeScorer(values={5: 8.0, 8: 7.0}))
    all_rows = photo_auto(lib, good_ids[0])
    deferred_n = sum(1 for pid in good_ids
                     if photo_auto(lib, pid)["auto_reason"] ==
                     "batch_incomplete")
    fail_n = sum(1 for pid in fail_ids
                 if photo_auto(lib, pid)["auto_reason"] == "detection_failed")
    check(sum_c1["status"] == "incomplete"
          and sum_c1["ok"] == 0 and sum_c1["deferred"] == 8
          and sum_c1["detection_failed"] == 2
          and deferred_n == 8 and fail_n == 2
          and all_rows["auto_rating"] is None
          and len(lib.pending_auto_rating(bid3)) == 10,
          f"首批 8 成功 2 失败: 指标不完整暂不冻结, 10 张全部待重试 "
          f"(got status={sum_c1['status']} deferred={sum_c1['deferred']} "
          f"failed={sum_c1['detection_failed']})")
    sum_c2 = run_auto_rating_batch(
        lib, bid3, root, detector=FakeDetector(),
        scorer=FakeScorer(values={5: 8.0, 8: 7.0}))
    counts = {s: 0 for s in (1, 2, 3)}
    for pid in good_ids + fail_ids:
        ar = photo_auto(lib, pid)["auto_rating"]
        if ar in counts:
            counts[ar] += 1
    check(sum_c2["status"] == "complete" and sum_c2["ok"] == 10
          and counts == {1: 4, 2: 3, 3: 3},
          f"重试按完整候选集合 n=10 统一计算配额 3/3/4 (got {counts}, "
          f"status={sum_c2['status']})")
    frozen_before = {pid: photo_auto(lib, pid)["auto_rating"]
                     for pid in good_ids + fail_ids}
    sum_c3 = run_auto_rating_batch(
        lib, bid3, root, detector=FakeDetector(),
        scorer=FakeScorer(values={5: 8.0, 8: 7.0}))
    frozen_after = {pid: photo_auto(lib, pid)["auto_rating"]
                    for pid in good_ids + fail_ids}
    check(sum_c3["total"] == 0 and sum_c3["status"] == "empty"
          and frozen_before == frozen_after,
          "已定星批次再次调用不重算(快照冻结)")

    lib.close()


def test_recognition_states_and_reset():
    from app.core.auto_rating_worker import run_auto_rating_batch
    from app.core.auto_rating import (
        classify_recognition_state, REASON_NOT_RECOGNIZED,
        REASON_RECOGNITION_FAILED, REASON_RESULT_INCOMPLETE)
    print("[4c] I/J: 识别状态区分(明确无鸟/未识别/识别失败/结果不完整) + 重置清旧评分")
    # I/K: 纯分类
    check(classify_recognition_state("SPA", 0, 0) == "identified",
          "有 species_code → identified")
    check(classify_recognition_state(None, 3, 0) == "no_bird",
          "无记录+rec_fail=3 → no_bird(明确无鸟终态)")
    check(classify_recognition_state(None, 0, 0) == "not_recognized",
          "无记录+rec_fail=0 → not_recognized(尚未识别)")
    check(classify_recognition_state(None, 2, 0) == "recognition_failed",
          "无记录+0<rec_fail<3 → recognition_failed(识别失败)")
    check(classify_recognition_state(None, 0, 1) == "result_incomplete",
          "有记录但无 rank=1 鸟种 → result_incomplete(结果不完整未知)")

    root = LIB_DIR / "state_lib"
    lib = new_lib(root)
    img_dir = root / "imgs"
    img_dir.mkdir(parents=True, exist_ok=True)
    bid = new_batch(lib)
    p_no = add_photo_row(lib, bid, img_dir, "s_no.png", 1, None, no_bird=True)
    p_not = add_photo_row(lib, bid, img_dir, "s_not.png", 8, None,
                          rec_fail=0)
    p_rfail = add_photo_row(lib, bid, img_dir, "s_rfail.png", 8, None,
                            rec_fail=2)
    p_inc = add_photo_row(lib, bid, img_dir, "s_inc.png", 8, "SPA",
                          record_rank=2)
    p_ok = add_photo_row(lib, bid, img_dir, "s_ok.png", 8, "SPB")
    scr = FakeScorer(values={8: 7.0})
    sum_i = run_auto_rating_batch(lib, bid, root, detector=FakeDetector(),
                                  scorer=scr)
    r_no = photo_auto(lib, p_no)
    r_not = photo_auto(lib, p_not)
    r_rf = photo_auto(lib, p_rfail)
    r_inc = photo_auto(lib, p_inc)
    r_ok = photo_auto(lib, p_ok)
    check(r_no["auto_rating"] == -1 and r_no["auto_reason"] == "no_bird",
          f"明确无鸟终态才写 -1 (got {r_no['auto_rating']}/{r_no['auto_reason']})")
    check(r_not["auto_rating"] is None
          and r_not["auto_reason"] == REASON_NOT_RECOGNIZED,
          f"尚未识别不写 -1, 保持 NULL/not_recognized (got {r_not})")
    check(r_rf["auto_rating"] is None
          and r_rf["auto_reason"] == REASON_RECOGNITION_FAILED,
          f"识别失败不写 -1, 保持 NULL/recognition_failed (got {r_rf})")
    check(r_inc["auto_rating"] is None
          and r_inc["auto_reason"] == REASON_RESULT_INCOMPLETE,
          f"结果不完整未知不写 -1, 保持 NULL/result_incomplete (got {r_inc})")
    check(r_ok["auto_rating"] is None
          and r_ok["auto_reason"] == "batch_incomplete"
          and sum_i["status"] == "partial" and sum_i["ok"] == 1
          and sum_i["failed"] == 3 and sum_i["deferred"] == 1,
          f"批次含未识别/失败/不完整 → 池内暂不冻结, 仅明确无鸟终局写入 "
          f"(got {sum_i})")
    pending_ids = {r["id"] for r in lib.pending_auto_rating(bid)}
    check(pending_ids == {p_not, p_rfail, p_inc, p_ok},
          f"未识别/失败/不完整/待补齐都留在待评队列 (got {pending_ids})")

    # 修复识别结果(补 records)后重试: 完整候选集合重算
    for pid in (p_not, p_rfail, p_inc):
        lib.add_records(pid, [{"species_code": "SPB", "confidence": 0.9,
                               "source": "detect", "box": [10, 10, 310, 230]}])
    sum_i2 = run_auto_rating_batch(lib, bid, root, detector=FakeDetector(),
                                   scorer=scr)
    r_ok2 = photo_auto(lib, p_ok)
    check(sum_i2["status"] == "complete" and sum_i2["ok"] == 4
          and sum_i2["total"] == 4
          and r_ok2["auto_rating"] in (2, 3)
          and photo_auto(lib, p_no)["auto_rating"] == -1,
          f"修复识别后重试补齐 4 张并保留无鸟 -1 (got {sum_i2})")

    # J: reset_recognition 清旧评星/指标, 旧评分不阻止重评, 人工 rating 保护
    lib.conn.execute(
        "UPDATE photos SET auto_rating=3, auto_reason='top_quota', "
        "eye_vis=0.9, beak_vis=0.9, head_sharpness=500, crop_aesthetic=8.0, "
        "rating=5 WHERE id=?", (p_ok,))
    lib.conn.commit()
    lib.reset_recognition([p_ok], scope="all")
    r_reset = photo_auto(lib, p_ok)
    nrec = lib.conn.execute(
        "SELECT COUNT(*) FROM records WHERE photo_id=?", (p_ok,)).fetchone()[0]
    check(r_reset["auto_rating"] is None and r_reset["auto_reason"] is None
          and r_reset["eye_vis"] is None and r_reset["beak_vis"] is None
          and r_reset["head_sharpness"] is None
          and r_reset["crop_aesthetic"] is None
          and r_reset["rating"] == 5 and nrec == 0,
          f"重置识别清空旧评分/指标, 人工 rating=5 保留 (got {r_reset}, "
          f"nrec={nrec})")
    check(p_ok in {r["id"] for r in lib.pending_auto_rating(bid)},
          "重置后旧评分不阻止进入待评队列(可重评)")
    lib.add_records(p_ok, [{"species_code": "SPB", "confidence": 0.9,
                            "source": "detect", "box": [10, 10, 310, 230]}])
    sum_j = run_auto_rating_batch(lib, bid, root, detector=FakeDetector(),
                                  scorer=scr)
    r_re = photo_auto(lib, p_ok)
    check(sum_j["ok"] == 1 and r_re["auto_rating"] in (2, 3)
          and r_re["rating"] == 5,
          f"重置后可重评且人工 rating 仍为 5 (got {r_re})")
    lib.close()


# ---------- D/E 线程管理与停止响应 ----------
def test_threading_stop():
    import app.core.auto_rating_worker as arw
    from concurrent.futures import ThreadPoolExecutor
    print("[4d] D/E: 有界守护线程池 / 超时不累积 / 停止快速响应")
    # 重置池以保证测试隔离
    arw._KEYPOINT_POOL = None
    active = {"n": 0, "max": 0}
    lock = threading.Lock()

    class CountingDetector:
        def __init__(self, sleep_s=0.05):
            self.sleep_s = sleep_s

        def available(self):
            return True

        def detect_full(self, crop):
            with lock:
                active["n"] += 1
                active["max"] = max(active["max"], active["n"])
            try:
                time.sleep(self.sleep_s)
                return {"left_eye": (0.45, 0.45),
                        "right_eye": (0.55, 0.45),
                        "beak": (0.70, 0.50),
                        "left_eye_vis": 0.95, "right_eye_vis": 0.10,
                        "beak_vis": 0.90}
            finally:
                with lock:
                    active["n"] -= 1

    import numpy as np
    arr = np.zeros((32, 32, 3), dtype=np.uint8)
    det = CountingDetector(sleep_s=0.05)
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(arw.detect_keypoints, det, arr, 2.0)
                for _ in range(8)]
        outs = [f.result() for f in futs]
    check(all(st != "detection_failed" for st, _ in outs)
          and active["max"] <= arw.MAX_WORKERS,
          f"关键点并发有界: max_active={active['max']} <= "
          f"{arw.MAX_WORKERS}")
    kp_pool = arw._get_keypoint_pool()
    n_threads = len(kp_pool._threads)
    check(n_threads <= arw.MAX_WORKERS
          and all(t.daemon for t in kp_pool._threads),
          f"固定守护线程池线程数={n_threads} (daemon, 不阻塞退出)")

    # 超时任务不累积线程(连续 timeout 不新建线程)
    slow = CountingDetector(sleep_s=0.25)
    for _ in range(12):
        st, _ = arw.detect_keypoints(slow, arr, timeout_s=0.02)
        if st != "detection_failed":
            check(False, "慢推理超时应返回 detection_failed")
            break
    check(len(arw._get_keypoint_pool()._threads) == n_threads,
          "连续超时后不新建/累积关键点线程")

    # 停止响应: 12 张慢推理(每张 2s)在 0.2s 时置停止, 应快速返回
    arw._KEYPOINT_POOL = None
    root = LIB_DIR / "stop_lib"
    lib = new_lib(root)
    img_dir = root / "imgs"
    img_dir.mkdir(parents=True, exist_ok=True)
    bid = new_batch(lib)
    ids = [add_photo_row(lib, bid, img_dir, f"stop{i}.png", 8, "SPA")
           for i in range(12)]
    stop = {"v": False}
    started = threading.Event()

    class _SlowDetector(FakeDetector):
        def detect_full(self, crop):
            started.set()
            return super().detect_full(crop)

    slow_det = _SlowDetector(slow={8}, sleep_s=2.0)
    res_holder = {}

    def run_batch():
        res_holder["res"] = arw.run_auto_rating_batch(
            lib, bid, root, detector=slow_det, scorer=FakeScorer(values={8: 7}),
            timeout_s=30.0, stop_cb=lambda: stop["v"])

    th = threading.Thread(target=run_batch, daemon=True)
    th.start()
    started.wait(timeout=5.0)   # 确认已进入长推理再请求停止
    t0 = time.perf_counter()
    stop["v"] = True
    th.join(timeout=3.0)
    stop_elapsed = time.perf_counter() - t0
    res_stop = res_holder.get("res") or {}
    check(not th.is_alive() and stop_elapsed < 1.0,
          f"停止响应 {stop_elapsed:.3f}s < 1.0s (即使单张推理 2s 阻塞)")
    check(res_stop.get("stopped") is True
          and res_stop.get("status") in ("incomplete", "partial")
          and res_stop.get("frozen") is False,
          f"停止批次结果 status/stopped/frozen 正确 (got "
          f"{res_stop.get('status')}/{res_stop.get('stopped')}/"
          f"{res_stop.get('frozen')})")
    check(all(photo_auto(lib, pid)["auto_rating"] is None for pid in ids)
          and len(lib.pending_auto_rating(bid)) == 12,
          "停止后未冻结评分, 全部照片仍待评可重试")
    arw._KEYPOINT_POOL = None   # 丢弃测试用慢任务池(旧线程为 daemon)
    lib.close()


# ---------- F/G/H/M 真实模型验收 ----------
def test_real_models():
    import numpy as np
    from PIL import Image
    from app.ai.keypoints import (
        KeyPointDetector, KEYPOINT_MODEL, missing_model_assets,
        model_asset_files)
    from app.ai.aesthetic import AestheticScorer, MODEL_FILENAME
    import app.core.auto_rating_worker as arw
    print("[4e] F/G/H/M 真实模型: 运行时资产/真实加载推理/缺失与加载失败区分/并发首载")
    kp_model = PROJ / "assets" / "models" / KEYPOINT_MODEL
    kp_data = kp_model.with_name(kp_model.name + ".data")
    topiq_model = PROJ / "assets" / "models" / MODEL_FILENAME
    check(kp_model.is_file() and kp_model.stat().st_size > 0
          and kp_data.is_file() and kp_data.stat().st_size > 0,
          "关键点运行时资产 ONNX + 外部 .onnx.data 均存在且非空")
    check(topiq_model.is_file() and topiq_model.stat().st_size > 0,
          "TOPIQ 美学运行时模型存在且非空")
    req_files = [Path(x).name for x in model_asset_files(kp_model)]
    check(not any(n.lower().endswith(".pth") for n in req_files),
          f".pth 不在运行时依赖(实际依赖={req_files})")
    check(missing_model_assets(kp_model) == []
          and missing_model_assets(topiq_model) == [],
          "真实模型资产完整性检查通过")

    real_img_path = PROJ / "data" / "test_images" / "Anas_platyrhynchos.jpg"
    check(real_img_path.is_file(), f"真实测试图存在 ({real_img_path.name})")
    img = np.asarray(Image.open(real_img_path).convert("RGB"))

    # 真实加载 + 真实推理
    det_def, det_info = arw._make_detector(PROJ / "assets")
    sc_def, sc_info = arw._make_scorer(PROJ / "assets")
    check(det_def is not None and det_def.available()
          and det_info.get("missing") is False
          and not det_info.get("error"),
          f"默认资产目录可创建并真实加载关键点模型 (got {det_info})")
    check(sc_def is not None and sc_info.get("missing") is False
          and not sc_info.get("error"),
          f"默认资产目录可创建并真实加载 TOPIQ 模型 (got {sc_info})")
    det = KeyPointDetector(kp_model, use_gpu=False)
    check(det.available() is True,
          "KeyPointDetector.available() 检查 ONNX + .data")
    det._load()
    check(det.session is not None, "真实关键点 InferenceSession 加载成功")
    kp = det.detect_full(img)
    ok_kp = (isinstance(kp, dict)
             and all(math.isfinite(kp[k][0]) and math.isfinite(kp[k][1])
                     and 0.0 <= kp[k][0] <= 1.0
                     and 0.0 <= kp[k][1] <= 1.0
                     for k in ("left_eye", "right_eye", "beak"))
             and all(math.isfinite(kp[k]) and 0.0 <= kp[k] <= 1.0
                     for k in ("left_eye_vis", "right_eye_vis", "beak_vis")))
    check(ok_kp, f"真实关键点输出结构与值域合法 (got {kp})")
    det_one = det.detect(img)
    check(det_one is None or (isinstance(det_one, tuple)
                              and len(det_one) == 3),
          "真实 detect() 输出类型合法")
    scorer = AestheticScorer(topiq_model)
    s_rgb = scorer.score_rgb(img)
    s_file = scorer.score_file(str(real_img_path))
    check(s_rgb is not None and 1.0 <= s_rgb <= 10.0
          and s_file is not None and 1.0 <= s_file <= 10.0,
          f"真实 TOPIQ 推理评分合法 ({s_rgb}, {s_file})")

    # 真实模型端到端 compute_row_metrics + batch(不使用 Fake)
    root = LIB_DIR / "real_lib"
    lib = new_lib(root)
    bid = new_batch(lib)
    pid = lib.add_photo(str(real_img_path), "real_photo_hash",
                        real_img_path.stat().st_size,
                        real_img_path.stat().st_mtime, 1024, 628, bid)
    lib.conn.execute(
        "INSERT INTO exif(photo_id,dt_original,iso) VALUES(?,?,?)",
        (pid, "2026-12-01 10:00:00", 800))
    lib.conn.execute(
        "INSERT INTO records(photo_id,species_code,rank,confidence,source,"
        "box_json) VALUES(?,?,?,?,?,?)",
        (pid, "SPA", 1, 0.9, "detect", "[60,60,960,620]"))
    lib.conn.commit()
    row = lib.pending_auto_rating(bid)[0]
    out_real = arw.compute_row_metrics(row, det, scorer)
    check(out_real["incomplete"] is False
          and out_real["crop_aesthetic"] is not None
          and 1.0 <= out_real["crop_aesthetic"] <= 10.0
          and out_real["eye_vis"] is not None
          and 0.0 <= out_real["eye_vis"] <= 1.0
          and out_real["head_sharpness"] is not None
          and math.isfinite(out_real["head_sharpness"]),
          f"真实关键点+TOPIQ 采集指标完整 (got crop="
          f"{out_real['crop_aesthetic']}, eye={out_real['eye_vis']}, "
          f"sharp={out_real['head_sharpness']})")
    sum_real = arw.run_auto_rating_batch(
        lib, bid, PROJ / "assets", detector=det, scorer=scorer)
    rr = photo_auto(lib, pid)
    check(sum_real["status"] == "complete" and sum_real["ok"] == 1
          and rr["auto_rating"] in (1, 2, 3)
          and rr["crop_aesthetic"] is not None
          and rr["eye_vis"] is not None
          and rr["head_sharpness"] is not None,
          f"真实模型批次端到端产出正式评分 (got status="
          f"{sum_real['status']}, rating={rr['auto_rating']})")

    # F/M: 缺失 .data → 模型缺失; 加载失败(损坏模型) → 区分 model_error
    tmp_assets = LIB_DIR / "tmp_assets_missing"
    (tmp_assets / "models").mkdir(parents=True, exist_ok=True)
    shutil.copy2(kp_model, tmp_assets / "models" / KEYPOINT_MODEL)
    det_missing = KeyPointDetector(tmp_assets / "models" / KEYPOINT_MODEL)
    check(det_missing.available() is False
          and any(x.endswith(".onnx.data")
                  for x in det_missing.missing_assets()),
          "只有 .onnx 缺 .data 时 available()=False 且报告缺失 .data")
    check(arw.detect_keypoints(det_missing, img[:200, :200])[0]
          == "detection_failed",
          "缺失 .data 的检测器按 detection_failed 处理")
    # 缺失模型资产跑批次: missing_model/missing_aesthetic, 不显示成功
    lib2 = new_lib(LIB_DIR / "missing_lib")
    bid_m = new_batch(lib2)
    (LIB_DIR / "missing_lib" / "imgs").mkdir(parents=True, exist_ok=True)
    p_m = add_photo_row(lib2, bid_m, LIB_DIR / "missing_lib" / "imgs",
                        "miss.png", 8, "SPA")
    sum_m = arw.run_auto_rating_batch(lib2, bid_m, tmp_assets)
    check(sum_m["missing_model"] is True
          and sum_m["missing_aesthetic"] is True
          and sum_m["model_error"] == ""
          and sum_m["status"] == "model_unavailable"
          and photo_auto(lib2, p_m)["auto_rating"] is None,
          f"资产缺失→missing_model/missing_aesthetic, 不写正式评分 "
          f"(got {sum_m})")
    # 损坏资产(文件在但不可加载) → model_error 且 missing_model=False
    tmp_bad = LIB_DIR / "tmp_assets_bad"
    bad_models = tmp_bad / "models"
    bad_models.mkdir(parents=True, exist_ok=True)
    shutil.copy2(kp_model, bad_models / KEYPOINT_MODEL)
    (bad_models / (KEYPOINT_MODEL + ".data")).write_bytes(b"corrupt-data")
    shutil.copy2(topiq_model, bad_models / MODEL_FILENAME)  # 缩小? 保持真实
    det_bad, info_bad = arw._make_detector(tmp_bad)
    check(det_bad is None and info_bad["missing"] is False
          and bool(info_bad["error"]),
          f"损坏资产→加载失败(model_error)而非模型缺失 (got {info_bad})")
    lib3 = new_lib(LIB_DIR / "bad_lib")
    bid_b = new_batch(lib3)
    (LIB_DIR / "bad_lib" / "imgs").mkdir(parents=True, exist_ok=True)
    p_b = add_photo_row(lib3, bid_b, LIB_DIR / "bad_lib" / "imgs",
                        "bad.png", 8, "SPA")
    sum_bad = arw.run_auto_rating_batch(
        lib3, bid_b, tmp_bad, scorer=FakeScorer(values={8: 7}))
    check(sum_bad["missing_model"] is False
          and bool(sum_bad["model_error"])
          and sum_bad["status"] == "model_unavailable"
          and photo_auto(lib3, p_b)["auto_rating"] is None
          and photo_auto(lib3, p_b)["auto_reason"] == "detection_failed",
          f"加载失败批次区分 model_error 且不写正式评分 (got {sum_bad})")

    # H: TOPIQ score_chw 非法输出(NaN/Inf/越界/空结构) → None
    import numpy as _np
    class _BadSess:
        def __init__(self, out):
            self.out = out

        def run(self, *_a, **_k):
            return self.out

    sc_bad = AestheticScorer.__new__(AestheticScorer)
    sc_bad._np = _np
    sc_bad.input_name = "x"
    bad_outs = [
        ([_np.array([float("nan")])], "NaN"),
        ([_np.array([float("inf")])], "Inf"),
        ([_np.array([10.5])], ">10"),
        ([_np.array([0.5])], "<1"),
        ([], "空输出"),
        ([_np.array([])], "空数组"),
    ]
    for out, label in bad_outs:
        sc_bad.sess = _BadSess(out)
        val = sc_bad.score_chw(_np.zeros((1, 3, 2, 2), dtype=_np.float32))
        check(val is None, f"AestheticScorer 非法输出({label})→None(推理失败)")
    sc_bad.sess = _BadSess([_np.array([5.5])])
    check(sc_bad.score_chw(_np.zeros((1, 3, 2, 2), dtype=_np.float32)) == 5.5,
          "AestheticScorer 合法输出正常返回")

    # G: 并发首次加载只建一个 Session
    import onnxruntime as ort
    orig_sess = ort.InferenceSession
    calls = {"n": 0}
    cl = threading.Lock()

    def _counting_session(*a, **k):
        with cl:
            calls["n"] += 1
        time.sleep(0.08)   # 放大竞态窗口: 无锁实现会重复建 Session
        return orig_sess(*a, **k)

    ort.InferenceSession = _counting_session
    try:
        det_conc = KeyPointDetector(kp_model, use_gpu=False)
        crop = np.ascontiguousarray(img[80:420, 180:620])
        barrier = threading.Barrier(8)
        results = []
        errors = []

        def _th():
            try:
                barrier.wait(timeout=5)
                st, kp2 = arw.detect_keypoints(det_conc, crop, timeout_s=15)
                results.append((st, kp2))
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=_th) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)
        check(calls["n"] == 1 and not errors
              and len(results) == 8
              and all(st != "detection_failed" and kp2 is not None
                      for st, kp2 in results),
              f"8 线程并发首次加载只建 1 个 Session (calls={calls['n']}, "
              f"errors={len(errors)}, results={len(results)})")
    finally:
        ort.InferenceSession = orig_sess
    lib.close()
    lib2.close()
    lib3.close()
    arw._KEYPOINT_POOL = None


# ---------- A/L 导入小结状态与并发批次生命周期 ----------
def test_import_lifecycle_and_summary():
    print("[4f] A/L: 批次结果传递/小结状态区分/并发导入批次生命周期")
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtWidgets import QApplication, QLabel, QWidget
    app = QApplication.instance() or QApplication(sys.argv)
    from app import theme, i18n
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")
    from app.ui.import_summary import ImportSummaryDialog
    import app.ui.import_summary as isum_mod
    from app.ui.import_page import ImportPage
    from app.controller import AppController

    root = LIB_DIR / "ui_lib"
    lib = new_lib(root)
    img_dir = root / "imgs"
    img_dir.mkdir(parents=True, exist_ok=True)

    # ---- A: ImportSummaryDialog 按完整结果区分状态 ----
    bid_c = new_batch(lib)
    p_c = add_photo_row(lib, bid_c, img_dir, "sum_complete.png", 8, "SPA")
    lib.conn.execute("UPDATE photos SET auto_rating=2 WHERE id=?", (p_c,))
    lib.conn.commit()
    dlg_c = ImportSummaryDialog(
        lib, bid_c, new_ids=[p_c],
        rating_result={"batch_id": bid_c, "status": "complete",
                       "total": 1, "ok": 1, "failed": 0,
                       "detection_failed": 0})
    check(dlg_c.auto_status == "complete"
          and "已自动评定星级，请自行确认修改" in dlg_c.auto_hint.text(),
          f"完整成功→已自动评定星级 (got {dlg_c.auto_status})")

    bid_p = new_batch(lib)
    p_p1 = add_photo_row(lib, bid_p, img_dir, "sum_part1.png", 8, "SPA")
    p_p2 = add_photo_row(lib, bid_p, img_dir, "sum_part2.png", 8, "SPA")
    lib.conn.execute("UPDATE photos SET auto_rating=2 WHERE id=?", (p_p1,))
    lib.conn.commit()
    dlg_p = ImportSummaryDialog(
        lib, bid_p, new_ids=[p_p1, p_p2],
        rating_result={"batch_id": bid_p, "status": "partial",
                       "total": 2, "ok": 1, "failed": 1,
                       "detection_failed": 1})
    check(dlg_p.auto_status == "partial"
          and "部分" in dlg_p.auto_hint.text()
          and "已自动评定星级，请自行确认修改" not in dlg_p.auto_hint.text(),
          f"部分成功不显示全部成功 (got {dlg_p.auto_status}: "
          f"{dlg_p.auto_hint.text()[:40]})")

    bid_i = new_batch(lib)
    p_i = add_photo_row(lib, bid_i, img_dir, "sum_inc.png", 8, "SPA")
    dlg_i = ImportSummaryDialog(
        lib, bid_i, new_ids=[p_i],
        rating_result={"batch_id": bid_i, "status": "incomplete",
                       "total": 1, "ok": 0, "failed": 1,
                       "detection_failed": 1})
    check(dlg_i.auto_status == "incomplete"
          and "已自动评定星级，请自行确认修改" not in dlg_i.auto_hint.text(),
          f"未完成不显示全部成功 (got {dlg_i.auto_status})")

    bid_m = new_batch(lib)
    p_m = add_photo_row(lib, bid_m, img_dir, "sum_model.png", 8, "SPA")
    dlg_m = ImportSummaryDialog(
        lib, bid_m, new_ids=[p_m],
        rating_result={"batch_id": bid_m, "status": "model_unavailable",
                       "total": 1, "ok": 0, "failed": 1,
                       "detection_failed": 1, "missing_model": True,
                       "missing_aesthetic": True})
    check(dlg_m.auto_status == "model_unavailable"
          and "模型不可用" in dlg_m.auto_hint.text()
          and "已自动评定星级，请自行确认修改" not in dlg_m.auto_hint.text(),
          f"模型不可用状态单独提示 (got {dlg_m.auto_status}: "
          f"{dlg_m.auto_hint.text()[:40]})")

    bid_f = new_batch(lib)
    p_f = add_photo_row(lib, bid_f, img_dir, "sum_fail.png", 8, "SPA")
    dlg_f = ImportSummaryDialog(
        lib, bid_f, new_ids=[p_f],
        rating_result={"batch_id": bid_f, "status": "failed",
                       "error": "boom", "total": 1, "ok": 0})
    check(dlg_f.auto_status == "failed"
          and "失败" in dlg_f.auto_hint.text()
          and "已自动评定星级，请自行确认修改" not in dlg_f.auto_hint.text(),
          f"失败状态单独提示 (got {dlg_f.auto_status})")
    for d in (dlg_c, dlg_p, dlg_i, dlg_m, dlg_f):
        d.close()
        d.deleteLater()
    app.processEvents()

    # ---- L: 并发导入按 batch_id 管理; 结果乱序到达也不串批 ----
    ctl = QObject()
    # dynamic signals via small PySide class
    class _Ctl(QObject):
        recognition_finished = Signal()
        auto_rating_finished = Signal(int, object)

        def __init__(self):
            super().__init__()
            self.pending = set()

        def is_auto_rating_pending_for(self, bid):
            return int(bid) in self.pending

        def is_auto_rating_running_for(self, bid):
            return False

    class _Win(QWidget):
        library_changed = Signal()

        def __init__(self, lib_):
            super().__init__()
            self.lib = lib_
            self.pages = {}
            self._ctl = None
            self.status_chip = QLabel("")
            self.assets = PROJ / "assets"

        def start_recognition(self):
            pass

    ctl = _Ctl()
    win = _Win(lib)
    win._ctl = ctl
    page = ImportPage(lib, PROJ / "assets", win)
    win.pages["import"] = page

    shown = []
    orig_exec = isum_mod.ImportSummaryDialog.exec

    def fake_exec(self):
        shown.append(self)
        self.accept()

    isum_mod.ImportSummaryDialog.exec = fake_exec
    try:
        bidA, bidB = new_batch(lib), new_batch(lib)
        idsA = [add_photo_row(lib, bidA, img_dir, f"concA{i}.png", 8, "SPA")
                for i in range(2)]
        idsB = [add_photo_row(lib, bidB, img_dir, f"concB{i}.png", 8, "SPB")
                for i in range(3)]
        statsA = {"batch_id": bidA, "added": 2, "skipped_dup": 0,
                  "failed": 0, "new_ids": list(idsA),
                  "failures": [{"path": "A_fail", "stage": "s",
                                "reason": "rA"}]}
        statsB = {"batch_id": bidB, "added": 3, "skipped_dup": 0,
                  "failed": 0, "new_ids": list(idsB),
                  "failures": [{"path": "B_fail", "stage": "s",
                                "reason": "rB"}]}
        # 并发导入: 两个批次连续完成, 不能覆盖旧批小结
        page._import_done(dict(statsA))
        page._import_done(dict(statsB))
        check(set(page._pending_batches) == {bidA, bidB}
              and len(page._pending_summary) == 3
              and page._pending_summary_batch == bidB,
              f"并发导入保留两批状态 (got {list(page._pending_batches)})")
        check(set(page.pending_auto_rating_batches()) == {bidA, bidB},
              "两个批次都进入自动评星待处理列表")
        page.mark_auto_rating_started(bidA)
        check(page.pending_auto_rating_batches() == [bidB],
              "标记已启动后不再重复启动同一批")

        ctl.pending = {bidA, bidB}
        ctl.recognition_finished.emit()
        app.processEvents()
        check(not shown, "自动评星未完成时不提前弹小结")
        resB = {"batch_id": bidB, "status": "incomplete",
                "total": 3, "ok": 0, "failed": 1, "detection_failed": 1}
        resA = {"batch_id": bidA, "status": "complete",
                "total": 2, "ok": 2, "failed": 0, "detection_failed": 0}
        # 乱序: B 先写回, 只弹 B; A 仍在等
        ctl.auto_rating_finished.emit(bidB, resB)
        app.processEvents()
        check(len(shown) == 1 and shown[0].batch_id == bidB
              and sorted(shown[0].new_ids) == sorted(idsB)
              and shown[0].rating_result == resB
              and shown[0].auto_status == "incomplete",
              "乱序结果先弹对应批次 B 且携带 B 的结果")
        ctl.pending = {bidA}
        ctl.auto_rating_finished.emit(bidA, resA)
        app.processEvents()
        app.processEvents()
        check(len(shown) == 2
              and shown[1].batch_id == bidA
              and sorted(shown[1].new_ids) == sorted(idsA)
              and shown[1].rating_result == resA
              and shown[1].auto_status == "complete"
              and shown[1].stats.get("failures", [{}])[0].get("path") == "A_fail",
              "A 结果写回后弹 A(不串批/不覆盖), 各批 stats 独立")
        check(not page._pending_batches and page._pending_summary is None,
              "两批小结弹完后生命周期清理")

        # controller _auto_rating_done 完整传递批次结果(不是只传 batch_id)
        real_ctl = AppController(win)
        got = []

        def _on_ar(bid_, res_):
            got.append((bid_, res_))

        real_ctl.auto_rating_finished.connect(_on_ar)
        full_res = {"batch_id": 77, "status": "partial", "total": 2,
                    "ok": 1, "failed": 1, "detection_failed": 1,
                    "missing_model": False, "missing_aesthetic": False,
                    "frozen": False}
        real_ctl._auto_rating_done(dict(full_res))
        app.processEvents()
        check(len(got) == 1 and got[0][0] == 77
              and isinstance(got[0][1], dict)
              and got[0][1].get("status") == "partial"
              and got[0][1].get("failed") == 1
              and got[0][1].get("detection_failed") == 1,
              f"controller 完整传递批次结果 (got {got})")
    finally:
        isum_mod.ImportSummaryDialog.exec = orig_exec
        page.deleteLater()
        app.processEvents()
    lib.close()


# ---------- [4g] 历史建议星补算(模块一) ----------
def test_backfill():
    from app.core.auto_rating_worker import run_auto_rating_backfill
    from app.core.auto_rating import metrics_complete
    print("[4g] 历史建议星补算: 按原批分片/五类统计/指标复用/照片级断点续跑/人工保护")
    root = LIB_DIR / "backfill_lib"
    lib = new_lib(root)
    img = root / "imgs"
    img.mkdir(parents=True, exist_ok=True)

    # ---- (1) 老库: auto_rating/四项指标全 NULL; 五类统计 + 人工保护 + 原批缺失 ----
    b1 = new_batch(lib)
    ok_ids = [add_photo_row(lib, b1, img, f"bf_ok{i}.png", 8 + i, "SPA",
                            rating=(2 if i == 0 else 0),
                            dt=f"2026-12-05 10:{i*10:02d}:00")
              for i in range(4)]
    lib.conn.execute("UPDATE photos SET pick='keep' WHERE id=?", (ok_ids[0],))
    b2 = new_batch(lib)
    fail_id = add_photo_row(lib, b2, img, "bf_fail.png", 5, "SPB", rating=3)
    lib.conn.execute("UPDATE photos SET pick='reject' WHERE id=?", (fail_id,))
    b3 = new_batch(lib)
    nobird_id = add_photo_row(lib, b3, img, "bf_nobird.png", 1, None,
                              no_bird=True)
    b4 = new_batch(lib)
    low_id = add_photo_row(lib, b4, img, "bf_low.png", 8, "SPC", conf=0.4)
    orphan_id = add_photo_row(lib, 0, img, "bf_orphan.png", 9, "SPD")
    lib.conn.commit()
    summary = lib.auto_rating_backfill_summary()
    check(summary["total"] == 8 and summary["restorable"] == 7
          and summary["batch_missing"] == 1 and summary["batches"] == 4
          and summary["manual_rated"] == 2,
          f"补算摘要总/可补/原批缺失/批数/人工评分 (got {summary})")
    res = run_auto_rating_backfill(
        lib, root, detector=FakeDetector(fail={5}),
        scorer=FakeScorer(values={5: 6.0}))
    check(res["status"] == "partial" and res["total"] == 7
          and res["batch_missing"] == 1,
          f"补算按原批处理 7 张、孤立批单独统计 1 张 (got {res['status']}, "
          f"{res['total']}/{res['batch_missing']})")
    check(res["stats"] == {"processed": 7, "metrics_ok": 6,
                           "metrics_missing": 1, "rating_changed": 5,
                           "manual_preserved": 2},
          f"五类统计精确 (got {res['stats']})")
    check(res["extra"]["metrics_computed"] == 5
          and res["extra"]["metrics_reused"] == 0
          and res["extra"]["terminal_no_metrics"] == 1,
          f"统计细分 computed/reused/terminal (got {res['extra']})")
    check(all(photo_auto(lib, pid)["auto_rating"] in (1, 2, 3)
              for pid in ok_ids),
          "正常批 4 张均补出建议星 1–3★")
    r_man = photo_auto(lib, ok_ids[0])
    check(r_man["rating"] == 2
          and lib.conn.execute("SELECT pick FROM photos WHERE id=?",
                               (ok_ids[0],)).fetchone()[0] == "keep",
          "人工评分 2★/keep 未被覆盖")
    r_fail = photo_auto(lib, fail_id)
    pick_fail = lib.conn.execute("SELECT pick FROM photos WHERE id=?",
                                 (fail_id,)).fetchone()[0]
    check(r_fail["auto_rating"] is None
          and r_fail["auto_reason"] == "detection_failed"
          and r_fail["rating"] == 3 and pick_fail == "reject",
          "推理失败保持 NULL/detection_failed; 人工 3★/reject 保留")
    check(photo_auto(lib, nobird_id)["auto_rating"] == -1,
          "明确无鸟终局写 -1")
    r_low_id = photo_auto(lib, low_id)
    check(r_low_id["auto_rating"] is None
          and r_low_id["auto_reason"] == "low_confidence"
          and r_low_id["eye_vis"] is not None
          and r_low_id["beak_vis"] is not None
          and r_low_id["head_sharpness"] is not None
          and r_low_id["crop_aesthetic"] is not None,
          f"低置信终局未评估 NULL/low_confidence 且补算技术指标 "
          f"(got {r_low_id})")
    r_orph = photo_auto(lib, orphan_id)
    o_bid = lib.conn.execute("SELECT batch_id FROM photos WHERE id=?",
                             (orphan_id,)).fetchone()[0]
    check(r_orph["auto_rating"] is None and r_orph["eye_vis"] is None
          and o_bid == 0,
          "原批缺失照片不归批/不补算/不擅改 batch_id")

    # 首页待办联动: 补算后出现「待采纳建议」
    try:
        from PySide6.QtWidgets import (QApplication, QLabel, QVBoxLayout,
                                       QWidget)
        app = QApplication.instance() or QApplication(sys.argv)
        from app.ui.home_page import HomePage
        holder = QWidget()
        home = HomePage.__new__(HomePage)
        home.lib = lib
        home.win = type("W", (), {"switch_to": lambda self, k: None})()
        home._new_in_roots = None
        home.content_lay = QVBoxLayout(holder)
        home._todo_card()
        labels = " ".join(w.text() for w in holder.findChildren(QLabel))
        check("待采纳建议" in labels
              and lib.adoptable_auto_rating_count() >= 1
              and "待补算建议星" in labels,   # 推理失败 1 张仍待补算
              f"补算后首页待办出现待采纳建议/剩余待补算 (labels={labels[:120]})")
        holder.deleteLater()
    except Exception as exc:
        check(False, f"首页待办联动验证异常: {exc}")

    # ---- (2) 已有有效指标复用 + 已算指标未写建议星继续后半段 ----
    root2 = LIB_DIR / "backfill_reuse_lib"
    lib2 = new_lib(root2)
    img2 = root2 / "imgs"
    img2.mkdir(parents=True, exist_ok=True)
    bid = new_batch(lib2)
    ids = [add_photo_row(lib2, bid, img2, f"ru{i}.png", 8 + (i % 3), "SPA",
                         dt=f"2026-12-06 10:{i*7:02d}:00")
           for i in range(8)]
    for i, pid in enumerate(ids[:4]):
        lib2.conn.execute(
            "UPDATE photos SET eye_vis=0.9, beak_vis=0.9, head_sharpness=?, "
            "crop_aesthetic=?, auto_rating=NULL, "
            "auto_reason='batch_incomplete' WHERE id=?",
            (520.0 + i * 5, 7.0 + i * 0.1, pid))
    # 部分指标(缺 crop_aesthetic)不算有效, 必须重新推理
    lib2.conn.execute(
        "UPDATE photos SET eye_vis=0.5, beak_vis=0.5, head_sharpness=300, "
        "crop_aesthetic=NULL WHERE id=?", (ids[4],))
    lib2.conn.execute("UPDATE photos SET rating=4, pick='keep' WHERE id=?",
                      (ids[0],))
    lib2.conn.commit()
    check(metrics_complete(0.5, 0.5, 300.0, None) is False,
          "部分指标(缺 crop_aesthetic)不算有效")

    calls = {"n": 0}

    class _CountDet(FakeDetector):
        def detect_full(self, crop):
            calls["n"] += 1
            return super().detect_full(crop)

    res2 = run_auto_rating_backfill(lib2, root2, detector=_CountDet(),
                                    scorer=FakeScorer())
    check(calls["n"] == 4,
          f"4 张已有有效指标不重推理, 仅其余 4 张调模型 (calls={calls['n']})")
    check(res2["status"] == "complete"
          and res2["stats"] == {"processed": 8, "metrics_ok": 8,
                                "metrics_missing": 0, "rating_changed": 8,
                                "manual_preserved": 1}
          and res2["extra"]["metrics_reused"] == 4
          and res2["extra"]["metrics_computed"] == 4,
          f"复用批五类统计 (got {res2['stats']}, {res2['extra']})")
    check(photo_auto(lib2, ids[0])["rating"] == 4,
          "复用补算后人工 4★ 未被覆盖")
    lib2.close()

    # ---- (3) 取消/中断 → 重启续跑: 照片级断点, 进度记录不是唯一依据 ----
    root3 = LIB_DIR / "backfill_resume_lib"
    lib3 = new_lib(root3)
    img3 = root3 / "imgs"
    img3.mkdir(parents=True, exist_ok=True)
    bid3 = new_batch(lib3)
    ids3 = [add_photo_row(lib3, bid3, img3, f"rs{i}.png", 8 + (i % 3), "SPA",
                          dt=f"2026-12-07 10:{i*7:02d}:00")
            for i in range(12)]
    lib3.conn.execute("UPDATE photos SET rating=5, pick='keep' WHERE id=?",
                      (ids3[0],))
    lib3.conn.commit()
    stop_evt = threading.Event()
    calls2 = {"n": 0}

    class _CountDet2(FakeDetector):
        def detect_full(self, crop):
            calls2["n"] += 1
            return super().detect_full(crop)

    def _prog(done, total):
        if done >= 5:
            stop_evt.set()

    res3 = run_auto_rating_backfill(
        lib3, root3, detector=_CountDet2(), scorer=FakeScorer(),
        progress_cb=_prog, stop_cb=lambda: stop_evt.is_set())
    pending1 = lib3.pending_auto_rating(bid3)
    complete1 = [r for r in pending1
                 if metrics_complete(r["eye_vis"], r["beak_vis"],
                                     r["head_sharpness"],
                                     r["crop_aesthetic"])]
    check(res3["status"] == "cancelled" and res3["stopped"]
          and 0 < res3["stats"]["processed"] < 12
          and len(complete1) > 0,
          f"取消: 未完成但已处理照片指标落库 (status={res3['status']}, "
          f"processed={res3['stats']['processed']}, complete={len(complete1)})")
    # 篡改进度记录: 恢复必须凭 DB 照片状态+指标有效, 不能信进度记录
    lib3.set_auto_rating_backfill_state(
        {"status": "running", "total": 999, "done": 999})
    stop_evt.clear()
    calls2["n"] = 0
    need = [r for r in pending1
            if not metrics_complete(r["eye_vis"], r["beak_vis"],
                                    r["head_sharpness"],
                                    r["crop_aesthetic"])]
    res4 = run_auto_rating_backfill(lib3, root3, detector=_CountDet2(),
                                    scorer=FakeScorer())
    check(res4["resumed"] is True and res4["status"] == "complete",
          f"重启续跑完成 (status={res4['status']}, resumed={res4['resumed']})")
    check(calls2["n"] == len(need),
          f"续跑仅对缺指标照片推理: {calls2['n']} == {len(need)}")
    check(res4["stats"]["processed"] == len(pending1)
          and res4["extra"]["metrics_reused"] == len(complete1)
          and res4["extra"]["metrics_computed"] == len(need),
          f"续跑复用已算指标且补完其余 (processed={res4['stats']['processed']}, "
          f"reused={res4['extra']['metrics_reused']}, "
          f"computed={res4['extra']['metrics_computed']})")
    check(lib3.pending_auto_rating(bid3) == []
          and lib3.adoptable_auto_rating_count() > 0,
          "续跑后全部出星且可采纳数>0")
    check(photo_auto(lib3, ids3[0])["rating"] == 5
          and lib3.conn.execute("SELECT pick FROM photos WHERE id=?",
                                (ids3[0],)).fetchone()[0] == "keep",
          "续跑后人工 5★/keep 保留")
    state = lib3.get_auto_rating_backfill_state()
    check(state.get("status") == "complete"
          and state.get("total") == len(pending1),
          f"进度记录由本次 DB 状态更新 (got {state.get('status')}/"
          f"{state.get('total')})")
    lib3.close()
    lib.close()


# ---------- [6] 迁移 ----------
def qc_ok(db: Path) -> bool:
    con = sqlite3.connect(str(db))
    try:
        return [tuple(r) for r in con.execute("PRAGMA quick_check").fetchall()] == [("ok",)]
    finally:
        con.close()


def test_migration():
    from app.db import Library, AUTO_RATING_COLUMNS
    print("[6] 增量迁移: 迁移前备份/可回滚/保数据/幂等")
    root = LIB_DIR / "mig_lib"
    lib = Library(root)
    lib.close()
    bdir = root / "backups"
    if bdir.is_dir():
        for f in bdir.iterdir():
            if f.is_file():
                f.unlink()
    db = root / "catalog.db"
    con = sqlite3.connect(str(db))
    for col, _typ in AUTO_RATING_COLUMNS:
        con.execute(f"ALTER TABLE photos DROP COLUMN {col}")
    con.execute(
        "INSERT INTO photos(path,file_hash,size,mtime,width,height,batch_id,"
        "rating,aesthetic,sharpness) VALUES('D:/old/old.jpg','oh',1,1,"
        "100,100,1,4,8.2,456.7)")
    con.commit()
    pre_cols = [r[1] for r in con.execute("PRAGMA table_info(photos)")]
    con.close()
    check(all(c not in pre_cols for c, _ in AUTO_RATING_COLUMNS),
          "夹具旧库缺 D8 六个字段")

    lib2 = Library(root)
    baks = sorted(bdir.glob("catalog-pre-migration-*.db"))
    check(len(baks) == 1, f"迁移前生成整库备份 (got {[b.name for b in baks]})")
    bak = baks[0] if baks else None
    check(bak is not None and qc_ok(bak), "备份 quick_check ok")
    cols = {r["name"] for r in lib2.conn.execute("PRAGMA table_info(photos)")}
    check(all(c in cols for c, _ in AUTO_RATING_COLUMNS),
          "迁移后新字段齐全")
    types = {r["name"]: (r["type"] or "").upper()
             for r in lib2.conn.execute("PRAGMA table_info(photos)")}
    check(types.get("eye_vis") == "REAL"
          and types.get("beak_vis") == "REAL"
          and types.get("head_sharpness") == "REAL"
          and types.get("crop_aesthetic") == "REAL"
          and types.get("auto_rating") == "INTEGER"
          and types.get("auto_reason") == "TEXT",
          f"字段类型符合 D8: {[(c, types.get(c)) for c, _ in AUTO_RATING_COLUMNS]}")
    row = lib2.conn.execute(
        "SELECT path, rating, aesthetic, sharpness, auto_rating, auto_reason "
        "FROM photos").fetchone()
    check(row["path"] == "D:/old/old.jpg" and row["rating"] == 4
          and row["aesthetic"] == 8.2 and row["sharpness"] == 456.7
          and row["auto_rating"] is None and row["auto_reason"] is None,
          f"老库数据与既有语义列完好, 新列 NULL (got {dict(row)})")
    if bak is not None:
        c = sqlite3.connect(str(bak))
        bcols = [r[1] for r in c.execute("PRAGMA table_info(photos)")]
        brow = c.execute(
            "SELECT path, rating, aesthetic, sharpness FROM photos").fetchone()
        c.close()
        check(all(c_ not in bcols for c_, _ in AUTO_RATING_COLUMNS)
              and brow == ("D:/old/old.jpg", 4, 8.2, 456.7),
              "备份是迁移前状态(无新列、旧数据原样) → 可回滚")
        rollback_db = LIB_DIR / "rollback_catalog.db"
        shutil.copy2(bak, rollback_db)
        c = sqlite3.connect(str(rollback_db))
        rb_cols = [r[1] for r in c.execute("PRAGMA table_info(photos)")]
        rb_row = c.execute(
            "SELECT path, rating FROM photos").fetchone()
        c.close()
        check("auto_rating" not in rb_cols
              and rb_row == ("D:/old/old.jpg", 4),
              "备份文件可直接还原为旧库(回滚验证)")
    lib2.close()
    n_before = len(list(bdir.glob("catalog-pre-migration-*.db")))
    lib3 = Library(root)
    n_after = len(list(bdir.glob("catalog-pre-migration-*.db")))
    check(n_after == n_before, "重开幂等(不产生新备份)")
    lib3.close()


def main():
    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    LIB_DIR.mkdir(parents=True, exist_ok=True)
    try:
        # M: 以实际运行时依赖为准(ONNX + 外部 .onnx.data + TOPIQ), .pth 非必需
        from app.ai.keypoints import (
            KEYPOINT_MODEL, missing_model_assets)
        kp_model = PROJ / "assets" / "models" / KEYPOINT_MODEL
        kp_data = kp_model.with_name(kp_model.name + ".data")
        topiq_model = PROJ / "assets/models/AestheticTOPIQ_fp16.onnx"
        check(kp_model.is_file() and kp_data.is_file()
              and kp_data.stat().st_size > 0,
              "关键点运行时模型 .onnx + .onnx.data 已就位")
        check(topiq_model.is_file() and topiq_model.stat().st_size > 0,
              "TOPIQ 美学模型已就位")
        check(missing_model_assets(kp_model) == []
              and missing_model_assets(topiq_model) == [],
              "运行时模型资产完整性检查通过(.pth 不参与)")
        test_pure_logic()
        test_keypoint_states()
        test_metric_completeness_retry()
        test_recognition_states_and_reset()
        test_threading_stop()
        test_real_models()
        test_e2e()
        test_import_lifecycle_and_summary()
        test_backfill()
        test_migration()
    finally:
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    print()
    if FAILED["v"]:
        print(f"FAILED ({FAILED['n']} checks)")
        sys.exit(1)
    print(f"ALL PASS ({FAILED['n']} checks)")


if __name__ == "__main__":
    main()
