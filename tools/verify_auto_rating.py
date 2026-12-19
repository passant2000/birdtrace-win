# -*- coding: utf-8 -*-
"""自动评星(SuperPicky V2, D8 新增字段)验证脚本。

覆盖:
  [1] 纯逻辑: 硬门槛(无鸟/低置信/角度/锐度/美学)与排序池隔离、Q 公式
      (0.65×pct(head_sharpness)+0.35×pct(crop_aesthetic), bisect_left/n,
      飞鸟/对焦/曝光首版不加)、按鸟种配额(ceil 30%/30%)、小样本 n=1/n=2、
      3★ 锐度兜底≥300、眼<0.5 封顶 2★、连拍组 3★ 最多 2 张、并列分数
      稳定排序 + 小写文件名(去扩展名)优先;
  [2] 关键点三态: detection_failed(模型缺失/空输入/推理异常/超时)不折算
      成 0 可见度、不误打成 angle_poor、未评分可重试; low_visibility 头部
      锐度 ×0.8 兜底; visible 正常;
  [3] 假库端到端: 合成图片 + 注入假关键点/美学模型, 导入批跑
      run_auto_rating_batch 写 eye_vis/beak_vis/head_sharpness/
      crop_aesthetic/auto_rating/auto_reason; 不覆盖既有 rating/aesthetic/
      sharpness; 新批不重算旧批(快照冻结); detection_failed 重试后补评;
  [4] 一键采纳: auto_rating 1–3 → 写 rating; -1/0 不写; 不覆盖人工星;
      导入小结提示「已自动评定星级，请自行确认修改」与一键采纳按钮;
  [5] 迁移: 旧库缺 D8 字段 → 迁移前整库备份(可回滚) + 增量加列 + 保数据;
      重开幂等; 新库字段存在。

自包含: 临时库放 data/_accept/auto_rating_lib, 结束删除。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_auto_rating.py
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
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
    """按场景号返回关键点可见度/抛错/超时; 接口与真实 KeyPointDetector 一致。"""

    def __init__(self, fail=(), slow=(), sleep_s=0.35):
        self.fail = set(fail)
        self.slow = set(slow)
        self.sleep_s = sleep_s

    def available(self):
        return True

    def detect_full(self, crop):
        code = scene_of(crop)
        if code in self.fail:
            raise RuntimeError(f"injected keypoint failure scene={code}")
        if code in self.slow:
            time.sleep(self.sleep_s)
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
        return float(self.values.get(code, 6.5))


# ---------- [1] 纯逻辑 ----------
def test_pure_logic():
    from app.core.auto_rating import (
        PhotoMetricsV2, assign_ratings, gate_photo, compute_q, _percentile_fn,
        REASON_NO_BIRD, REASON_LOW_CONFIDENCE, REASON_ANGLE_POOR,
        REASON_LOW_SHARPNESS, REASON_LOW_AESTHETICS, REASON_DETECTION_FAILED,
        REASON_TOP_QUOTA, REASON_FLOOR_CAPPED, REASON_MID_QUOTA,
        REASON_REST_QUOTA, REASON_EYE_CAPPED, REASON_BURST_CAPPED,
        STATE_DETECTION_FAILED,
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
    check(gate_photo(M("lc", confidence=0.49)).rating == 0
          and gate_photo(M("lc", confidence=0.49)).reason_key ==
          REASON_LOW_CONFIDENCE, "低置信 0.49→0 (low_confidence)")
    check(gate_photo(M("lc2", confidence=0.50)) is None,
          "置信 0.50 边界通过")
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
    check(gate_photo(M("la3", topiq=None)) is None,
          "crop_aesthetic=None 不拦截(与 SuperPicky 一致)")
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
    check(res["f"].rating is None
          and res["f"].reason_key == REASON_DETECTION_FAILED,
          "detection_failed 结果为 NULL/未评分")
    check(res["v0"].reason_args.get("pool_size") == 3,
          f"排序池大小=3 (got {res['v0'].reason_args.get('pool_size')})")
    gated = [M("g1", confidence=0.1), M("g2", norm_sharpness=10),
             M("g3", topiq=1.0)]
    res2 = assign_ratings(valid3 + gated)
    check(sorted(res2[f"v{i}"].rating for i in range(3)) == [1, 2, 3]
          and res2["g1"].rating == 0 and res2["g2"].rating == 0
          and res2["g3"].rating == 0,
          "硬门槛淘汰者不入池(有效3张仍1/2/3星, 淘汰者终局0)")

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
                  group_id=None):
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
            (pid, code, 1, conf if conf is not None else 0.9, "detect",
             '[10,10,310,230]'))
    lib.conn.execute(
        "UPDATE photos SET rating=?, aesthetic=?, sharpness=?, group_id=? "
        "WHERE id=?",
        (rating, aesthetic, sharpness, group_id, pid))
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
    p_fail = add_photo_row(lib, bid1, img_dir, "g_fail.png", 5, "SPF")
    p_lowconf = add_photo_row(lib, bid1, img_dir, "h_lowconf.png", 1, "SPG",
                              conf=0.4)
    p_nobird = add_photo_row(lib, bid1, img_dir, "i_nobird.png", 1, None)
    p_single_hi = add_photo_row(lib, bid1, img_dir, "j_hi.png", 9, "SPH")

    det = FakeDetector(fail={5})
    sc = FakeScorer(low_aes={6}, values={8: 7.0, 9: 8.0})
    sum1 = run_auto_rating_batch(lib, bid1, root, detector=det, scorer=sc)
    check(sum1["total"] == 10 and sum1["done"] == 10 and sum1["ok"] == 9
          and sum1["detection_failed"] == 1,
          f"批次统计 done/total/ok/failed (got {sum1})")

    r_no = photo_auto(lib, p_nobird)
    check(r_no["auto_rating"] == -1 and r_no["auto_reason"] == "no_bird",
          f"无鸟→-1/no_bird (got {r_no['auto_rating']}/{r_no['auto_reason']})")
    r_lc = photo_auto(lib, p_lowconf)
    check(r_lc["auto_rating"] == 0 and r_lc["auto_reason"] == "low_confidence",
          "低置信→0/low_confidence")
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
    r_fail = photo_auto(lib, p_fail)
    check(r_fail["auto_rating"] is None
          and r_fail["auto_reason"] == "detection_failed"
          and r_fail["eye_vis"] is None and r_fail["beak_vis"] is None
          and r_fail["head_sharpness"] is None,
          f"detection_failed→auto_rating NULL/未评分, 可见度 NULL (got {r_fail})")
    check(r_fail["auto_rating"] != 1 and r_fail["auto_reason"] != "angle_poor",
          "detection_failed 不误打成 angle_poor")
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
    # 所有已评分照片都写了指标列
    check(r_top["eye_vis"] is not None and r_top["beak_vis"] is not None
          and r_top["head_sharpness"] is not None
          and r_top["crop_aesthetic"] is not None,
          "建议星照片写全 eye_vis/beak_vis/head_sharpness/crop_aesthetic")
    check(r_top["head_sharpness"] == r_top["head_sharpness"]  # not None
          and r_man["eye_vis"] is not None,
          "head_sharpness 为数值")

    # 快照不可变: 新批加入后旧批 auto_rating/auto_reason 不重算
    before = {pid: (photo_auto(lib, pid)["auto_rating"],
                    photo_auto(lib, pid)["auto_reason"])
              for pid in (p_manual, p_top, p_angle, p_lowvis, p_lowaes,
                          p_lowsharp, p_fail, p_lowconf, p_nobird,
                          p_single_hi)}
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
    check(sum2["ok"] == 2, "新批 done/ok=2")

    # detection_failed 可重试: 新批 retry
    bid3 = new_batch(lib)
    p_retry = add_photo_row(lib, bid3, img_dir, "m_retry.png", 5, "SPF")
    run_auto_rating_batch(lib, bid3, root, detector=FakeDetector(fail={5}),
                          scorer=sc)
    r1 = photo_auto(lib, p_retry)
    check(r1["auto_rating"] is None
          and r1["auto_reason"] == "detection_failed",
          "detection_failed 首次未评分")
    check(len(lib.pending_auto_rating(bid3)) == 1,
          "detection_failed 留在待评队列(可重试)")
    sum3 = run_auto_rating_batch(lib, bid3, root, detector=FakeDetector(),
                                 scorer=sc)
    r2 = photo_auto(lib, p_retry)
    check(sum3["ok"] == 1 and r2["auto_rating"] == 3
          and r2["auto_reason"] == "top_quota"
          and r2["head_sharpness"] is not None,
          f"重试成功补评 3★/top_quota (got {r2})")
    check(lib.pending_auto_rating(bid3) == [],
          "重试成功后不再留在待评队列")

    # 模型缺失: 显式 detector=None → detection_failed, 不是 angle_poor
    bid4 = new_batch(lib)
    p_nomodel = add_photo_row(lib, bid4, img_dir, "n_nomodel.png", 1, "SPA")
    sum4 = run_auto_rating_batch(lib, bid4, root, detector=None,
                                 scorer=FakeScorer())
    r4 = photo_auto(lib, p_nomodel)
    check(sum4.get("missing_model") is True
          and r4["auto_rating"] is None
          and r4["auto_reason"] == "detection_failed"
          and r4["eye_vis"] is None and r4["beak_vis"] is None
          and r4["head_sharpness"] is None,
          f"模型缺失→detection_failed 未评分, 不误打 angle_poor (got {r4})")
    check(r4["crop_aesthetic"] is not None,
          "模型缺失时鸟裁剪区美学仍按可用模型计算(不覆盖 aesthetic)")

    # 推理超时 → detection_failed
    bid5 = new_batch(lib)
    p_slow = add_photo_row(lib, bid5, img_dir, "o_slow.png", 1, "SPA")
    run_auto_rating_batch(lib, bid5, root,
                          detector=FakeDetector(slow={1}, sleep_s=0.3),
                          scorer=FakeScorer(), timeout_s=0.05)
    r5 = photo_auto(lib, p_slow)
    check(r5["auto_rating"] is None
          and r5["auto_reason"] == "detection_failed",
          "推理超时→detection_failed(不是 angle_poor)")

    # 连拍组端到端: 同批 3 张同种同时间 2 秒内 + 同画面 → group_bursts 本地
    # 计算由 group_id 传入(这里直接写 group_id 模拟 BurstWorker 结果)
    bid6 = new_batch(lib)
    burst_ids = [add_photo_row(lib, bid6, img_dir, f"p_burst{i}.png",
                               8, "SPA", dt=f"2026-12-02 10:00:0{i}",
                               group_id="g_burst")
                 for i in range(3)]
    # 再加 7 张同种不同时间/画面使 n=10, 3★ 配额=3; 连拍组 3 张进 3★ 配额后
    # 只留 2 张 3★, 第 3 张降 2★
    for i in range(7):
        add_photo_row(lib, bid6, img_dir, f"p_other{i}.png", 10, "SPA",
                      dt=f"2026-12-02 11:00:0{i}",
                      group_id=None)
    run_auto_rating_batch(lib, bid6, root, detector=FakeDetector(),
                          scorer=FakeScorer(values={8: 9.0, 10: 5.0}))
    bb = sorted(photo_auto(lib, p)["auto_rating"] for p in burst_ids)
    br = [photo_auto(lib, p)["auto_reason"] for p in burst_ids]
    check(bb == [2, 3, 3] and br.count("burst_capped") == 1,
          f"连拍组 3★ 封顶: 3 张里只 2 张 3★, 另 1 张 2★/burst_capped "
          f"(got {bb}, {br})")

    # ---- 一键采纳 ----
    print("[5] 一键采纳 / 导入小结提示")
    # 用批次1验证: auto_rating 1–3 且 rating==0 才写; -1/0 不写; 人工星不覆盖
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
          and photo_auto(lib, p_lowconf)["rating"] == 0
          and photo_auto(lib, p_fail)["rating"] == 0,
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

    # UI: ImportSummaryDialog 提示 + 一键采纳按钮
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
        # 模型资产已就位(照搬 SuperPicky 的 .pth + 现有运行时 ONNX)
        check((PROJ / "assets/models/cub200_keypoint_resnet50_slim.pth").exists(),
              "assets/models/cub200_keypoint_resnet50_slim.pth 已复制")
        check((PROJ / "assets/models/cub200_keypoint.onnx").exists(),
              "assets/models/cub200_keypoint.onnx 运行时模型存在")
        test_pure_logic()
        test_keypoint_states()
        test_e2e()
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
