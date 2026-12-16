# -*- coding: utf-8 -*-
"""自动预选验证(2026-12-15): 过片自动预选功能的自测脚本, 覆盖
· sharpness 纯函数: ISO 折算数值; Tenengrad 对合成图(常数图≈0、清晰
  条纹 > 高斯糊化); 头部圆 mask; 真实样片(demo_src)出 0–1000 分;
  detector=None 整框回退;
· plan_auto_cull 纯逻辑: 门档(美学/清晰度/低把握/缺分/无鸟/识别失败);
  配额取整边界(n=10→3/4/3; n=3; 和>100% 按比例缩); 同姿态簇(近重复
  只留最优、姿态远/时间远/异种不聚); 两次计算结果一致(确定性);
· MarkUndo: push_pick(label=「自动预选」) 整批一步, undo 还原旧值且
  label 正确(旧调用不带 label 行为不变);
· 真实窗口 UI(真平台, 非 offscreen; 夹具库 data/_accept/auto_cull_lib,
  结束删除): CullDialog 打开→「自动预选…」→对话框出现→「计算清晰度」
  等 worker 完成(事件循环等, 带超时)→改比例预览变化→「应用」→库里
  pick 与 plan 一致、过片窗口状态刷新→Ctrl+Z 全部还原;
· 截图 data/_accept/shots/autocull_*.png: 1280×820 窗口, 100%/150%
  DPI × 浅/深主题 4 张对话框预览态(150% 用 QT_SCALE_FACTOR 子进程)。

自包含: 临时库放 data/_accept/auto_cull_lib, 结束整个删除。
真实窗口平台跑(过程中会短暂弹窗)。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_auto_cull.py
      [--shot <light|dark> <1.0|1.5>]   (只建夹具+截一张图, 供主进程调)
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_accept" / "auto_cull_lib"
SHOTS_DIR = PROJ / "data" / "_accept" / "shots"
DEMO_SRC = PROJ / "data" / "demo_src"
FAILED = {"v": False}

DEMO = ["Alcedo_atthis.jpg", "Anas_platyrhynchos.jpg", "Ardea_cinerea.jpg",
        "Cyanistes_caeruleus.jpg", "Passer_montanus.jpg", "Upupa_epops.jpg"]
WORKER_TIMEOUT_S = 300     # 模型推理留足余量(10 张, CPU, 4 线程)


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def wait_until(fn, timeout_s: float, app) -> bool:
    """事件循环等待(不用 QTest.qWait 长等待, 不饿死子线程)。"""
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        app.processEvents()
        if fn():
            return True
        time.sleep(0.02)
    app.processEvents()
    return bool(fn())


# ---------- 夹具库(功能测试与截图子进程共用) ----------
def build_lib():
    """8 张合成夹具: 6 张有鸟(含一对同姿态近重复)、1 张无鸟、1 张识别
    失败; 已处理的打 4 星+保留一张(断言自动预选不碰它)。"""
    from PIL import Image
    from app.db import Library
    import app.media as media

    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR, ignore_errors=True)
        if LIB_DIR.exists():          # Windows: 句柄稍后释放, 等一下再试
            time.sleep(0.5)
            shutil.rmtree(LIB_DIR, ignore_errors=True)
        if LIB_DIR.exists():
            raise RuntimeError(f"夹具库删不掉: {LIB_DIR}")
    LIB_DIR.mkdir(parents=True)
    lib = Library(LIB_DIR)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    codes = [r["code"] for r in lib.conn.execute(
        "SELECT code FROM species ORDER BY code LIMIT 3")]
    H_NEAR = "a5a5a5a5a5a5a5a5"        # 一对近重复共用的哈希
    H_FAR = "5a5a5a5a5a5a5a5a"         # 与 H_NEAR 汉距很远的哈希

    seq = [0]

    def add(i, code=None, conf=0.9, box=None, iso=None, dt=None,
            phash=None, aes=None):
        src = DEMO_SRC / DEMO[i % len(DEMO)]
        seq[0] += 1
        p = LIB_DIR / f"p{seq[0]}.jpg"   # 文件名自增(源图可复用)
        if not p.exists():
            shutil.copyfile(src, p)
        with Image.open(p) as im:
            w, h = im.size
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, w, h, bid)
        if code:
            b = box or [int(w * 0.2), int(h * 0.2), int(w * 0.8),
                        int(h * 0.8)]
            lib.add_records(pid, [{"species_code": code,
                                   "confidence": conf, "box": b}])
        if iso is not None or dt is not None:
            lib.conn.execute(
                "INSERT OR REPLACE INTO exif(photo_id, dt_original, iso) "
                "VALUES(?,?,?)", (pid, dt, iso))
        if phash:
            lib.conn.execute("UPDATE photos SET phash=? WHERE id=?",
                             (phash, pid))
        if aes is not None:
            lib.set_aesthetic(pid, aes)
        return pid

    # 6 张有鸟: 同鸟种、美学/时间各不同; p0/p1 同姿态(哈希同)相隔 30s
    p0 = add(0, codes[0], 0.9, iso=400,
             dt="2026-12-01 08:00:00", phash=H_NEAR, aes=6.0)
    p1 = add(1, codes[0], 0.85, iso=800,
             dt="2026-12-01 08:00:30", phash=H_NEAR, aes=5.0)
    p2 = add(2, codes[0], 0.8, iso=1600,
             dt="2026-12-01 09:00:00", phash=H_FAR, aes=7.0)
    p3 = add(3, codes[1], 0.75, iso=3200,
             dt="2026-12-02 10:00:00", phash=H_FAR, aes=4.0)
    p4 = add(4, codes[1], 0.4, iso=400,
             dt="2026-12-02 11:00:00", phash=H_FAR, aes=5.0)  # 低把握
    p5 = add(5, codes[2], 0.9, iso=800,
             dt="2026-12-03 12:00:00", phash=H_FAR)           # 缺美学分
    # 1 张无鸟(无记录) + 1 张识别失败
    p6 = add(6)
    lib.conn.execute("UPDATE photos SET rec_fail=1 WHERE id=?", (p6,))
    p7 = add(7)
    # 1 张已处理(4星+保留): 自动预选绝不动它
    p8 = add(0, codes[0], 0.9, iso=400, dt="2026-12-04 08:00:00",
             phash=H_FAR, aes=8.0)
    lib.set_rating([p8], 4)
    lib.set_pick([p8], "keep")
    lib.conn.commit()
    return lib, [p0, p1, p2, p3, p4, p5, p6, p7, p8]


def pick_of(lib, pid):
    r = lib.conn.execute("SELECT pick, sharpness FROM photos WHERE id=?",
                         (pid,)).fetchone()
    return r["pick"] or "", r["sharpness"]


# ---------- [A] sharpness 纯函数 ----------
def test_sharpness():
    from PIL import Image, ImageFilter
    import numpy as np
    from app.core.sharpness import (circle_mask, head_sharpness_score,
                                    iso_sharpness_factor, photo_sharpness,
                                    tenengrad_score)

    print("[A] sharpness: ISO 折算 / Tenengrad 合成图 / 头部圆 / 真实样片")
    check(abs(iso_sharpness_factor(800) - 1.0) < 1e-9, "ISO 800 → 1.0")
    check(abs(iso_sharpness_factor(1600) - 0.95) < 1e-9, "ISO 1600 → 0.95")
    check(abs(iso_sharpness_factor(3200) - 0.90) < 1e-9, "ISO 3200 → 0.90")
    check(abs(iso_sharpness_factor(800 * 2 ** 40) - 0.5) < 1e-9,
          "ISO 极大 → 0.5 下限")
    check(iso_sharpness_factor(None) == 1.0 and
          iso_sharpness_factor(100) == 1.0, "ISO None/低值 → 1.0")

    const = np.full((160, 200, 3), 120, dtype=np.uint8)
    s_const = tenengrad_score(const)
    check(s_const <= 0.0, f"常数图分数≈0 (got {s_const})")

    x = np.arange(256, dtype=np.uint8)
    stripes = np.stack([np.where((x // 4) % 2 == 0, 30, 220)] * 256,
                       axis=0).astype(np.uint8)
    img_sharp = np.stack([stripes] * 3, axis=-1)
    pil_blur = Image.fromarray(img_sharp).filter(
        ImageFilter.GaussianBlur(3))
    img_blur = np.asarray(pil_blur)
    s_sharp = tenengrad_score(img_sharp)
    s_blur = tenengrad_score(img_blur)
    check(s_sharp > s_blur,
          f"清晰竖条纹 > 高斯糊化 (got {s_sharp:.1f} vs {s_blur:.1f})")
    check(0.0 <= s_sharp <= 1000.0, f"分数域 0–1000 (got {s_sharp:.1f})")

    # 头部圆 mask: 圆心清晰环、周围平滑 → 圆内分数应高于糊化整框
    g = np.full((200, 200), 100, dtype=np.uint8)
    yy, xx = np.mgrid[0:200, 0:200]
    ring = ((xx - 100) ** 2 + (yy - 100) ** 2) % 12 < 3
    crop = np.stack([np.where(ring, 240, 100)] * 3, axis=-1).astype(np.uint8)
    hs = head_sharpness_score(crop, (0.5, 0.5), 0.95, (0.6, 0.5),
                              box_size=120)
    check(hs is not None and hs > 0, f"头部圆 mask 出分 (got {hs})")
    check(head_sharpness_score(crop, None, 0.95, None, 120) is None,
          "eye=None → None(调用方回退)")
    check(head_sharpness_score(crop, (0.5, 0.5), 0.2, None, 120) is None,
          "vis<0.3 → None(调用方回退)")

    # 真实样片: detector=None 整框回退也出 0–1000 的分
    from app.exif import load_rgb
    real = DEMO_SRC / DEMO[0]
    im = load_rgb(str(real))
    box = [int(im.shape[1] * 0.2), int(im.shape[0] * 0.2),
           int(im.shape[1] * 0.8), int(im.shape[0] * 0.8)]
    s_fallback = photo_sharpness(im, box, iso=400, detector=None)
    check(s_fallback is not None and 0.0 <= s_fallback <= 1000.0,
          f"真实样片整框回退出分 0–1000 (got {s_fallback})")
    s_iso = photo_sharpness(im, box, iso=6400, detector=None)
    check(s_iso is not None and abs(
        s_iso - s_fallback * iso_sharpness_factor(6400)) < 1e-6,
        "ISO 折算乘在最终分上")
    # 真实关键点模型路径(有模型则顺带验证完整路径; 分数仍在 0–1000)
    from app.ai.keypoints import KEYPOINT_MODEL, KeyPointDetector
    from app.paths import assets_dir
    det = KeyPointDetector(assets_dir() / "models" / KEYPOINT_MODEL,
                           use_gpu=False)
    s_det = photo_sharpness(im, box, iso=400, detector=det)
    check(s_det is not None and 0.0 <= s_det <= 1000.0,
          f"真实样片带检测器出分 (got {s_det})")
    check(photo_sharpness(im, [900, 900, 50, 50]) is None,
          "退化框(负宽高)→ None")
    print(f"  · 实际分值: 整框回退={s_fallback:.1f} 带检测器={s_det} "
          f"ISO6400={s_iso:.1f}")


# ---------- [B] plan_auto_cull 纯逻辑 ----------
def _cand(i, **kw):
    c = {"id": i, "species_code": "SP", "taken_at": None, "phash": None,
         "aesthetic": 6.0, "sharpness": 300.0, "confidence": 0.9,
         "has_bird": True, "rec_fail": False}
    c.update(kw)
    return c


def test_plan():
    from app.core.auto_cull import plan_auto_cull

    print("[B] plan_auto_cull: 门档 / 配额 / 同姿态簇 / 确定性")
    # 门档
    p = plan_auto_cull([
        _cand(1, has_bird=False, rec_fail=1),
        _cand(2, has_bird=False, rec_fail=0),
        _cand(3, confidence=0.4),
        _cand(4, aesthetic=None),
        _cand(5, sharpness=None),
        _cand(6, aesthetic=3.0),
        _cand(7, sharpness=90.0),
        _cand(8, has_bird=False, rec_fail=3),
        _cand(9, has_bird=False, rec_fail=2),
    ])
    want = {1: ("pending", "fail"), 2: ("pending", "unrecognized"),
            3: ("pending", "low_conf"), 4: ("pending", "no_aesthetic"),
            5: ("pending", "no_sharp"), 6: ("reject", "gate_aes"),
            7: ("reject", "gate_sharp"),
            8: ("reject", "nobird"), 9: ("pending", "fail")}
    for pid, (tier, reason) in want.items():
        check(p["tiers"][pid] == tier and p["reasons"][pid] == reason,
              f"门档 id={pid} → {tier}/{reason}")

    # 配额: n=10, 30/30 → 3/4/3
    cands = [_cand(i, aesthetic=5.0 + i * 0.1, sharpness=200.0 + i * 10)
             for i in range(10)]
    p = plan_auto_cull(cands)
    st = p["stats"]
    check((st["keep"], st["pending"], st["reject"]) == (3, 4, 3),
          f"n=10 keep30/reject30 → 3/4/3 (got {st})")
    # keep 的应是 Q 最高的前 3(aesthetic/sharpness 都随 i 递增)
    keeps = {pid for pid, t in p["tiers"].items() if t == "keep"}
    check(keeps == {9, 8, 7}, f"keep=排名前 3 (got {sorted(keeps)})")
    # n=3 取整: 0.9 → 1/1/1
    p = plan_auto_cull([_cand(1), _cand(2), _cand(3)])
    check(p["stats"] == {"keep": 1, "pending": 1, "reject": 1},
          f"n=3 → 各 1 (got {p['stats']})")
    # 和 >100%: 按比例缩, keep+reject ≤ n, 至少各 0
    p = plan_auto_cull(cands, keep_ratio=70, reject_ratio=70)
    st = p["stats"]
    check(st["keep"] + st["reject"] <= 10,
          f"和>100% 缩到 ≤n (got {st})")
    check(st["keep"] == 5 and st["reject"] == 5,
          f"70/70 → 5/0/5 (got {st})")
    p = plan_auto_cull(cands, keep_ratio=100, reject_ratio=0)
    check(p["stats"]["keep"] == 10, "keep 100% 全保留")
    p = plan_auto_cull(cands, keep_ratio=0, reject_ratio=0)
    check(p["stats"]["pending"] == 10, "全 0 比例 → 全待定")
    check(plan_auto_cull([]) == {"tiers": {}, "reasons": {},
                                 "stats": {"keep": 0, "pending": 0,
                                           "reject": 0}},
          "空输入 → 空结构")

    # 同姿态簇: 同种/Δt≤120s/汉距≤6 → 只留最优, 其余 same_pose reject
    near = "a5a5a5a5a5a5a5a5"
    far = "5a5a5a5a5a5a5a5a"
    p = plan_auto_cull([
        _cand(1, taken_at="2026-12-01 08:00:00", phash=near,
              aesthetic=6.0, sharpness=400.0),
        _cand(2, taken_at="2026-12-01 08:01:00", phash=near,
              aesthetic=5.0, sharpness=390.0),
        _cand(3, taken_at="2026-12-01 08:02:00", phash=near,
              aesthetic=4.0, sharpness=380.0),
    ])
    check(p["tiers"][1] == "keep", "簇内最优保留原 tier")
    check(p["reasons"][2] == "same_pose" and p["reasons"][3] == "same_pose",
          "簇内其余 same_pose 不要")
    # 换姿态(哈希远) → 各自按配额分档, 不整簇拒绝
    # (n=2, keep 50% → 配额 1 保留 + 1 待定; 关键是无 same_pose)
    p = plan_auto_cull([
        _cand(1, taken_at="2026-12-01 08:00:00", phash=near),
        _cand(2, taken_at="2026-12-01 08:00:30", phash=far),
    ], keep_ratio=50, reject_ratio=0)
    check(p["reasons"][1] == "tier_keep" and p["reasons"][2] == "tier_pending"
          and p["stats"]["reject"] == 0,
          "姿态远 → 不聚簇, 按配额 1 保留 1 待定")
    # 跨 >120s 不聚
    p = plan_auto_cull([
        _cand(1, taken_at="2026-12-01 08:00:00", phash=near),
        _cand(2, taken_at="2026-12-01 08:03:00", phash=near),
    ], keep_ratio=50, reject_ratio=0)
    check(p["reasons"][1] == "tier_keep" and p["reasons"][2] == "tier_pending"
          and p["stats"]["reject"] == 0,
          "Δt>120s → 不聚簇, 按配额 1 保留 1 待定")
    # 不同鸟种不聚
    p = plan_auto_cull([
        _cand(1, taken_at="2026-12-01 08:00:00", phash=near),
        _cand(2, taken_at="2026-12-01 08:00:10", phash=near,
              species_code="OTHER"),
    ], keep_ratio=50, reject_ratio=0)
    check(p["reasons"][1] == "tier_keep" and p["reasons"][2] == "tier_pending"
          and p["stats"]["reject"] == 0,
          "不同鸟种 → 不聚簇, 按配额 1 保留 1 待定")
    # 簇代表保留它原 tier(即使代表本来是 pending)
    p = plan_auto_cull([
        _cand(1, taken_at="2026-12-01 08:00:00", phash=near,
              aesthetic=4.0, sharpness=120.0),
        _cand(2, taken_at="2026-12-01 08:00:10", phash=near,
              aesthetic=4.2, sharpness=118.0),
        _cand(3, taken_at="2026-12-01 08:00:20", phash=near,
              aesthetic=4.1, sharpness=119.0),
    ], keep_ratio=0, reject_ratio=0)
    check(p["tiers"][1] == "pending" and p["reasons"][1] == "tier_pending",
          "簇代表(排序最优)保留原 tier=待定")
    check(p["reasons"][2] == "same_pose" and p["reasons"][3] == "same_pose",
          "簇内其余 same_pose")

    # 确定性: 打乱输入两次结果一致
    import random
    base = [_cand(i, aesthetic=3.6 + (i * 7 % 10) * 0.3,
                  sharpness=110.0 + (i * 13 % 10) * 25.0,
                  taken_at=f"2026-12-01 0{i % 8}:00:00", phash=near)
            for i in range(12)]
    r1 = plan_auto_cull(base[:])
    rng = random.Random(7)
    shuffled = base[:]
    rng.shuffle(shuffled)
    r2 = plan_auto_cull(shuffled)
    r3 = plan_auto_cull(shuffled)
    check(r1 == r2 == r3, "两次计算(输入乱序)结果一致")


# ---------- [C] MarkUndo label ----------
def test_mark_undo():
    from PySide6.QtWidgets import QApplication
    from app.core.mark_undo import MarkUndo
    from app.i18n import t
    from app.db import Library
    import app.media as media

    print("[C] MarkUndo: 整批 label=自动预选; 旧调用行为不变")
    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR, ignore_errors=True)
        if LIB_DIR.exists():          # Windows: 句柄稍后释放, 等一下再试
            time.sleep(0.5)
            shutil.rmtree(LIB_DIR, ignore_errors=True)
        if LIB_DIR.exists():
            raise RuntimeError(f"夹具库删不掉: {LIB_DIR}")
    LIB_DIR.mkdir(parents=True)
    lib = Library(LIB_DIR)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    code = lib.conn.execute(
        "SELECT code FROM species LIMIT 1").fetchone()["code"]
    from PIL import Image
    p = LIB_DIR / "m0.jpg"
    Image.new("RGB", (80, 60), (10, 120, 60)).save(p, "JPEG")
    pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 80, 60, bid)
    lib.add_records(pid, [{"species_code": code, "confidence": 0.9}])
    p2 = LIB_DIR / "m1.jpg"
    Image.new("RGB", (80, 60), (60, 20, 120)).save(p2, "JPEG")
    pid2 = lib.add_photo(str(p2), media.file_hash(p2), p2.stat().st_size,
                         p2.stat().st_mtime, 80, 60, bid)

    mu = MarkUndo.get(lib)
    # 整批自动预选: 一步入栈, label 覆盖
    lib.set_pick([pid], "pending")
    mu.push_pick([pid, pid2], "", label=t("自动预选", "Auto preselect"))
    lib.set_pick([pid], "keep")
    lib.set_pick([pid2], "reject")
    ent = mu.undo()
    check(ent["label"] == "自动预选",
          f"undo label=自动预选 (got {ent['label']!r})")
    check(ent["n"] == 2 and set(ent["ids"]) == {pid, pid2},
          "整批一步还原(2 张)")
    check((lib.conn.execute("SELECT pick FROM photos WHERE id=?",
                            (pid,)).fetchone()["pick"] or "") == "pending",
          "撤销还原旧值 p0=pending")
    check((lib.conn.execute("SELECT pick FROM photos WHERE id=?",
                            (pid2,)).fetchone()["pick"] or "") == "",
          "撤销还原旧值 p1=''")
    # 旧调用(不带 label): label 仍按 new_pick 推
    mu.push_pick([pid], "keep")
    lib.set_pick([pid], "keep")
    ent = mu.undo()
    check(ent["label"] == t("保留", "Keep"),
          f"不带 label 时仍按 new_pick 推 (got {ent['label']!r})")
    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.close()


# ---------- [D] 真实窗口 UI ----------
def _expected_plan(lib, ids, keep, reject):
    """测试侧独立重算期望 plan(与对话框同一份数据口径)。"""
    from app.core.auto_cull import plan_auto_cull
    cands = []
    for r in lib.cull_candidates(ids):
        if int(r["rating"] or 0) != 0 or (r["pick"] or ""):
            continue
        if int(r["is_video"] or 0) or int(r["missing"] or 0):
            continue
        cands.append({
            "id": int(r["id"]), "species_code": r["species_code"] or "",
            "taken_at": r["taken_at"], "phash": r["phash"],
            "aesthetic": r["aesthetic"], "sharpness": r["sharpness"],
            "confidence": r["confidence"],
            "has_bird": bool(r["species_code"]),
            "rec_fail": int(r["rec_fail"] or 0)})
    return plan_auto_cull(cands, keep, reject)


def run_ui(app, do_shot=False, shot_theme="light", shot_scale="1.0"):
    """真实窗口功能流; do_shot=True 时只建夹具+截一张图(子进程模式)。
    「自动预选…」打开的是模态 exec → 用 QTimer 驱动器在模态事件循环里
    按阶段操作与断言(不用 QTest.qWait 长等待)。"""
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog, QWidget

    from app import i18n, theme
    from app.core.auto_cull import plan_auto_cull
    from app.i18n import t
    from app.ui.auto_cull_dialog import AutoCullDialog
    from app.ui.cull_dialog import CullDialog

    i18n.set_lang("zh")
    theme.apply_theme(app, shot_theme)

    lib, ids = build_lib()
    win = QWidget()
    win.show()
    app.processEvents()

    cull = CullDialog(lib, win, ids)
    cull.show()
    app.processEvents()
    # 1280×820 常规窗口(不最大化), 便于截图与目检
    cull.setWindowState(Qt.WindowState.WindowNoState)
    cull.resize(1280, 820)
    cull.move(0, 0)
    app.processEvents()

    if do_shot:
        SHOTS_DIR.mkdir(parents=True, exist_ok=True)
        cull.grab().save(str(SHOTS_DIR /
                             f"autocull_cull_{shot_theme}_{shot_scale}.png"))
    check(bool(hasattr(cull, "btn_auto")) and cull.btn_auto.isVisible(),
          "过片窗口有「自动预选…」按钮")

    if do_shot:
        # 子进程截图: 模态打开 → 居中 → 抓对话框预览态 → 关闭
        def on_open_shot():
            dlg = cull.findChild(AutoCullDialog)
            if dlg is None:
                return
            dlg.resize(560, 460)
            geo = cull.geometry()
            dlg.move(geo.x() + (geo.width() - dlg.width()) // 2,
                     geo.y() + (geo.height() - dlg.height()) // 2)
            app.processEvents()
            dlg.grab().save(str(SHOTS_DIR /
                                f"autocull_dialog_{shot_theme}_"
                                f"{shot_scale}.png"))
            dlg.done(0)
        QTimer.singleShot(300, on_open_shot)
        QTest.mouseClick(cull.btn_auto, Qt.MouseButton.LeftButton)
        app.processEvents()
        dlg = cull.findChild(AutoCullDialog)
        check(dlg is None or not dlg.isVisible(),
              "截图子进程: 对话框已抓图并关闭")
        cull.done(0)
        win.close()
        app.processEvents()
        lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        lib.close()
        return True

    # ---- 功能流: 阶段驱动器(0=打开断言→算清晰度; 1=等算完→比例/应用;
    #      2=收尾停止) ----
    state = {"phase": 0, "t0": 0.0, "before": "", "plan": None,
             "keep": 0, "reject": 0, "cands": []}

    def phase0(dlg):
        state["t0"] = time.time()
        check(dlg.isVisible(), "「自动预选…」打开对话框(模态)")
        check(len(dlg._rows) == 8,
              f"候选=8 张(已处理的 1 张不进) (got {len(dlg._rows)})")
        check("预计" in dlg.preview_lab.text(),
              f"预览行有「预计」 (got {dlg.preview_lab.text()!r})")
        check("待算 6 张" in dlg.sharp_lab.text(),
              f"清晰度行=待算 6 张(无框的 2 张不算) "
              f"(got {dlg.sharp_lab.text()!r})")
        check(not dlg.apply_btn.isEnabled(), "缺清晰度时「应用」禁用")
        check(dlg.compute_btn.isEnabled(), "待算>0 时「计算清晰度」可点")
        base = plan_auto_cull(dlg._cands(), 30, 30)["stats"]
        check(f"保留 {base['keep']}" in dlg.preview_lab.text(),
              f"预览与 30/30 计划一致 (got {dlg.preview_lab.text()!r})")
        dlg.compute_btn.click()

    def phase1(dlg):
        if not (dlg._worker is None and not dlg.progress.isVisible()):
            if time.time() - state["t0"] > WORKER_TIMEOUT_S:
                check(False, "worker 超时未完成")
                dlg.done(0)
                state["phase"] = 2
            return
        dt = time.time() - state["t0"]
        check(dt > 0.0 and dt < WORKER_TIMEOUT_S,
              f"worker 完成(用时 {dt:.1f}s, 含模型推理)")
        check("待算 0 张" in dlg.sharp_lab.text(),
              f"算完清晰度行=待算 0 (got {dlg.sharp_lab.text()!r})")
        check(dlg.apply_btn.isEnabled(), "算完「应用」可用")
        sharp_vals = [r["sharpness"] for r in dlg._rows.values()]
        n_ok = sum(1 for v in sharp_vals if v is not None)
        check(n_ok == 6,
              f"6 张有框的都落了 sharpness (got {n_ok} · {sharp_vals})")
        check(all(v is not None and 0 <= v <= 1000 for v in sharp_vals
                  if v is not None),
              f"分数域 0–1000 (样本 {[round(v, 1) for v in sharp_vals[:3]]})")
        # 截图: 算完清晰度、应用可用的预览态(浅色 100%)
        SHOTS_DIR.mkdir(parents=True, exist_ok=True)
        dlg.grab().save(str(SHOTS_DIR /
                            "autocull_dialog_computed_light_1.0.png"))
        # 改比例 → 预览数字变化(100%/0%: pool 全保留)
        state["before"] = dlg.preview_lab.text()
        dlg.reject_spin.setValue(0)
        dlg.keep_spin.setValue(100)
        st100 = plan_auto_cull(dlg._cands(), 100, 0)["stats"]
        want = t(f"预计：保留 {st100['keep']} · 待定 {st100['pending']} · "
                 f"不要 {st100['reject']}",
                 f"Estimate: keep {st100['keep']} · pending "
                 f"{st100['pending']} · reject {st100['reject']}")
        check(dlg.preview_lab.text() == want,
              f"100%/0% 预览与计划一致 (got {dlg.preview_lab.text()!r})")
        check(dlg.preview_lab.text() != state["before"],
              f"改比例后预览变化 ({state['before']!r} → "
              f"{dlg.preview_lab.text()!r})")
        # 和>100% → 红字警告 + 禁用「应用」
        dlg.keep_spin.setValue(70)
        dlg.reject_spin.setValue(60)
        check(dlg.warn_lab.isVisible() and not dlg.apply_btn.isEnabled(),
              "和>100% → 红字警告+「应用」禁用")
        dlg.reject_spin.setValue(30)
        check(not dlg.warn_lab.isVisible() and dlg.apply_btn.isEnabled(),
              "调回合法 → 警告消失+「应用」可用")
        # 应用: 先独立重算期望, 再点按钮
        state["keep"] = dlg.keep_spin.value()
        state["reject"] = dlg.reject_spin.value()
        state["plan"] = _expected_plan(lib, ids, state["keep"],
                                       state["reject"])
        state["cands"] = [int(r["id"]) for r in lib.cull_candidates(ids)
                          if int(r["rating"] or 0) == 0
                          and not (r["pick"] or "")
                          and not int(r["is_video"] or 0)
                          and not int(r["missing"] or 0)]
        dlg.apply_btn.click()
        state["phase"] = 2

    def on_timer():
        dlg = cull.findChild(AutoCullDialog)
        if dlg is None:
            return
        if state["phase"] == 0:
            phase0(dlg)
            state["phase"] = 1
        elif state["phase"] == 1:
            phase1(dlg)

    timer = QTimer()
    timer.setInterval(40)
    timer.timeout.connect(on_timer)
    timer.start()
    QTest.mouseClick(cull.btn_auto, Qt.MouseButton.LeftButton)
    timer.stop()
    app.processEvents()
    dlg = cull.findChild(AutoCullDialog)
    check(dlg is None or not dlg.isVisible(),
          "「应用」后对话框已 accept 关闭")
    check(state["phase"] == 2, "驱动器跑完(应用已点)")
    from PySide6.QtWidgets import QDialog as _QDialog
    check(dlg is not None
          and dlg.result() == int(_QDialog.DialogCode.Accepted),
          "对话框以 Accepted 结束")

    plan = state["plan"]
    check(dlg is not None and dlg.plan is not None
          and dlg.plan["stats"] == plan["stats"],
          f"dlg.plan 与期望一致 (got {dlg.plan and dlg.plan['stats']})")
    all_ok = True
    for pid in state["cands"]:
        got = lib.conn.execute("SELECT pick FROM photos WHERE id=?",
                               (pid,)).fetchone()["pick"] or ""
        if got != plan["tiers"].get(pid, ""):
            all_ok = False
    check(all_ok, f"库里 pick 与 plan 逐张一致 ({len(state['cands'])} 张)")
    r8 = lib.conn.execute("SELECT rating, pick FROM photos WHERE id=?",
                          (ids[8],)).fetchone()
    check(int(r8["rating"] or 0) == 4 and (r8["pick"] or "") == "keep",
          "已处理的 4 星+保留照片没被动")
    check(lib.conn.execute(
        "SELECT COUNT(*) c FROM photos WHERE rating NOT IN (0,4)"
    ).fetchone()["c"] == 0, "自动预选没改任何星级")

    # 过片窗口刷新: 状态行提示 + 范围重建
    check(cull.status_lab.text() == "自动预选已应用",
          f"状态行=自动预选已应用 (got {cull.status_lab.text()!r})")
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    cull.grab().save(str(SHOTS_DIR / "autocull_cull_light_1.0.png"))
    check(cull.pos_lab.text().startswith("第 1 /"),
          f"范围已重建回到第一张 (got {cull.pos_lab.text()!r})")

    # Ctrl+Z: 整批一步还原
    QTest.keyClick(cull, Qt.Key_Z, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    leftovers = [pid for pid in state["cands"]
                 if lib.conn.execute("SELECT pick FROM photos WHERE id=?",
                                     (pid,)).fetchone()["pick"]]
    check(not leftovers, f"Ctrl+Z 全部还原 (残留 {leftovers})")
    check(cull.status_lab.text() == "已撤销",
          f"状态行=已撤销 (got {cull.status_lab.text()!r})")

    # 计算中关对话框安全(worker stop+wait, 不 kill)
    lib.conn.execute("UPDATE photos SET sharpness=NULL WHERE id<>?",
                     (ids[8],))
    lib.conn.commit()
    dlg2 = AutoCullDialog(lib, win, list(ids), cull)
    dlg2.show()
    app.processEvents()
    dlg2.compute_btn.click()
    wait_until(lambda: dlg2._worker is not None, 5, app)
    dlg2.done(0)     # 计算中直接关
    app.processEvents()
    check(True, "计算中关对话框不崩(stop+wait)")

    cull.done(0)
    win.close()
    app.processEvents()
    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.close()
    return True


def settle_before_exit():
    """收尾(照 verify_cull_mode): 等线程排空→关顶层窗口→processEvents。"""
    import gc
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication
    QThreadPool.globalInstance().waitForDone(10000)
    gc.collect()
    app = QApplication.instance()
    if app is not None:
        t0 = time.time()
        while time.time() - t0 < 0.3:
            app.processEvents()
            time.sleep(0.02)
        for w in list(app.topLevelWidgets()):
            try:
                w.close()
                w.deleteLater()
            except RuntimeError:
                pass
        app.processEvents()
        gc.collect()


def cleanup():
    shutil.rmtree(LIB_DIR, ignore_errors=True)


def main():
    if "--shot" in sys.argv:
        i = sys.argv.index("--shot")
        theme_name = sys.argv[i + 1] if len(sys.argv) > i + 1 else "light"
        scale = sys.argv[i + 2] if len(sys.argv) > i + 2 else "1.0"
        os.environ["QT_SCALE_FACTOR"] = scale
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        QApplication.setAttribute(
            Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
        app = QApplication(sys.argv)
        try:
            ok = run_ui(app, do_shot=True, shot_theme=theme_name,
                        shot_scale=scale)
        finally:
            settle_before_exit()
            cleanup()
        sys.exit(0 if ok else 1)

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    try:
        test_sharpness()
        test_plan()
        test_mark_undo()
        run_ui(app, do_shot=False)   # 功能流(+浅色100%的过片窗口截图)
    finally:
        settle_before_exit()
        cleanup()

    # 4 组对话框预览态截图: 100%/150% × 浅/深, 子进程跑
    # (QT_SCALE_FACTOR 必须在 QApplication 创建前生效)
    for theme_name, scale in (("light", "1.0"), ("dark", "1.0"),
                              ("light", "1.5"), ("dark", "1.5")):
        env = dict(os.environ, PYTHONIOENCODING="utf-8",
                   QT_SCALE_FACTOR=scale)
        r = subprocess.run([sys.executable, "-X", "utf8",
                            str(Path(__file__)), "--shot", theme_name,
                            scale], env=env, cwd=str(PROJ),
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=300)
        ok = r.returncode == 0
        check(ok, f"截图子进程 {theme_name}/{scale} (rc={r.returncode} "
                  f"{r.stdout.strip()[-200:] if not ok else ''})")

    shots = sorted(SHOTS_DIR.glob("autocull_*.png")) if SHOTS_DIR.exists() else []
    print(f"  · 截图 {len(shots)} 张: "
          + ", ".join(p.name for p in shots))
    check(len([p for p in shots if "autocull_dialog" in p.name]) >= 4,
          "对话框预览态截图 ≥4 张(100%/150% × 浅/深)")

    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
