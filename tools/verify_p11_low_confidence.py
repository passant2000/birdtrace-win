# -*- coding: utf-8 -*-
"""P1-1 冻结基线验证: 低置信 → 未评估(NULL) + 指标照算; 确认物种触发重评;
旧数据迁移(备份/逐字段核对/回滚)与人工 rating/pick 保护。

自包含: 临时图库放 data/_p11_check, 结束整个删除。
真实窗口/offscreen 均可跑; 不跑真实模型(用 FakeDetector/FakeScorer 注入)。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_p11_low_confidence.py
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

LIB_DIR = PROJ / "data" / "_p11_check"
FAILED = {"v": False, "n": 0}


def check(cond, msg):
    FAILED["n"] += 1
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


# ---------- 合成场景图(与 verify_auto_rating 同: (0,0) 红通道编码场景号) ----------
def make_scene(path: Path, scenario: int):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (scenario * 10, 120, 120))
    d = ImageDraw.Draw(im)
    if scenario != 7:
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
    def __init__(self, fail=()):
        self.fail = set(fail)

    def available(self):
        return True

    def detect_full(self, crop):
        code = scene_of(crop)
        if code in self.fail:
            raise RuntimeError(f"injected keypoint failure scene={code}")
        return {"left_eye": (0.45, 0.45), "right_eye": (0.55, 0.45),
                "beak": (0.70, 0.50),
                "left_eye_vis": 0.95, "right_eye_vis": 0.10,
                "beak_vis": 0.90}


class FakeScorer:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def score_rgb(self, crop):
        code = scene_of(crop)
        if code in self.values:
            return self.values[code]
        return 6.5


# ---------- 库/夹具 helpers ----------
def new_lib(root: Path):
    from app.db import Library
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    lib = Library(root)
    for code in ("P11A", "P11B", "P11C", "P11D", "P11E"):
        lib.conn.execute(
            "INSERT OR IGNORE INTO species(code,cn,en) VALUES(?,?,?)",
            (code, code, code))
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    lib.conn.commit()
    return lib


def add_batch(lib) -> int:
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    lib.conn.commit()
    return lib.conn.execute(
        "SELECT MAX(id) FROM batches").fetchone()[0]


def add_photo(lib, batch_id, folder: Path, name: str, scene: int,
              code: str, conf: float, *, rating=0, pick="", group_id=None,
              metrics=None, auto_rating=None, auto_reason=None,
              confirmed=None, dt="2026-12-20 10:00:00", iso=800):
    import app.media as media
    p = make_scene(folder / name, scene)
    pid = lib.add_photo(str(p), f"h_{name}", p.stat().st_size,
                        p.stat().st_mtime, 320, 240, batch_id)
    lib.conn.execute(
        "INSERT INTO exif(photo_id,dt_original,iso) VALUES(?,?,?)",
        (pid, dt, iso))
    lib.add_records(pid, [{
        "species_code": code, "confidence": conf, "source": "detect",
        "box": [10, 10, 310, 230]}])
    if confirmed:
        lib.conn.execute(
            "UPDATE records SET confirmed_code=?, reviewed=1 "
            "WHERE photo_id=? AND rank=1", (confirmed, pid))
    vals = (rating, pick, group_id, auto_rating, auto_reason)
    lib.conn.execute(
        "UPDATE photos SET rating=?, pick=?, group_id=?, auto_rating=?, "
        "auto_reason=? WHERE id=?", vals + (pid,))
    if metrics is not None:
        ev, bv, hs, ca = metrics
        lib.conn.execute(
            "UPDATE photos SET eye_vis=?, beak_vis=?, head_sharpness=?, "
            "crop_aesthetic=? WHERE id=?", (ev, bv, hs, ca, pid))
    lib.conn.commit()
    return pid


def row_of(lib, pid: int) -> dict:
    r = lib.conn.execute("SELECT * FROM photos WHERE id=?", (pid,)).fetchone()
    return dict(r)


def auto_of(lib, pid: int):
    r = row_of(lib, pid)
    return r["auto_rating"], r["auto_reason"]


def manual_snapshot(lib) -> dict:
    return {int(r["id"]): (int(r["rating"] or 0), r["pick"] or "")
            for r in lib.conn.execute(
                "SELECT id, rating, pick FROM photos ORDER BY id")}


def metrics_of(row: dict):
    return (row.get("eye_vis"), row.get("beak_vis"),
            row.get("head_sharpness"), row.get("crop_aesthetic"))


def expected_for_closure(lib, pids):
    from app.core.auto_rating import (
        PhotoMetricsV2, STATE_VISIBLE, assign_ratings)
    rows = lib.auto_rating_rows_by_ids(pids)
    ms = []
    for r in rows:
        if int(r.get("is_video") or 0) or not r.get("species_code"):
            continue
        if any(r.get(k) is None for k in (
                "eye_vis", "beak_vis", "head_sharpness", "crop_aesthetic")):
            continue
        path = str(r.get("path") or "").replace("\\", "/")
        ms.append(PhotoMetricsV2(
            key=int(r["id"]), filename=path.rsplit("/", 1)[-1],
            detected=True, confidence=float(r.get("confidence") or 0.0),
            norm_sharpness=float(r["head_sharpness"]),
            topiq=float(r["crop_aesthetic"]),
            best_eye=float(r["eye_vis"]), beak_vis=float(r["beak_vis"]),
            burst_id=(r.get("group_id") or None),
            species=r["species_code"], detection_ok=True,
            keypoint_state=STATE_VISIBLE,
            species_confirmed=bool(r.get("confirmed_code"))))
    res = assign_ratings(ms) if ms else {}
    return {int(k): (int(v.rating) if v.rating is not None else None,
                     v.reason_key) for k, v in res.items()}


def dump_tables(db: Path) -> dict:
    con = sqlite3.connect(str(db))
    try:
        names = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]
        out = {}
        for name in names:
            cur = con.execute(f'SELECT * FROM "{name}" ORDER BY rowid')
            cols = [d[0] for d in cur.description]
            out[name] = (cols, [tuple(r) for r in cur.fetchall()])
        return out
    finally:
        con.close()


def qc_ok(db: Path) -> bool:
    con = sqlite3.connect(str(db))
    try:
        return [tuple(r) for r in con.execute(
            "PRAGMA quick_check").fetchall()] == [("ok",)]
    finally:
        con.close()


# ---------- [1] 低置信 → 未评估 + 指标落库 ----------
def test_low_confidence_batch():
    from app.core.auto_rating_worker import run_auto_rating_batch
    print("[1] 低置信 → auto_rating=NULL(非 0) + 指标照算落库")
    root = LIB_DIR / "lowconf_lib"
    lib = new_lib(root)
    img = root / "imgs"
    img.mkdir(parents=True, exist_ok=True)
    bid = add_batch(lib)
    p_low = add_photo(lib, bid, img, "low.png", 8, "P11A", 0.40,
                      rating=3, pick="keep", dt="2026-12-20 10:00:00")
    p_norm = add_photo(lib, bid, img, "norm.png", 9, "P11A", 0.90,
                       dt="2026-12-20 10:00:01")
    p_other = add_photo(lib, bid, img, "other.png", 10, "P11B", 0.90,
                        rating=1, pick="reject", dt="2026-12-20 10:00:02")
    before_manual = manual_snapshot(lib)
    res = run_auto_rating_batch(
        lib, bid, root, detector=FakeDetector(),
        scorer=FakeScorer(values={8: 7.0, 9: 8.0, 10: 6.0}))
    r_low = row_of(lib, p_low)
    check(r_low["auto_rating"] is None,
          f"低置信 auto_rating 为 NULL 而非 0 (got {r_low['auto_rating']!r})")
    check(r_low["auto_reason"] == "low_confidence",
          f"auto_reason 保留 low_confidence (got {r_low['auto_reason']!r})")
    check(all(v is not None for v in metrics_of(r_low)),
          f"低置信四项技术指标照算落库 (got {metrics_of(r_low)})")
    check(res.get("unevaluated") == 1 and res.get("ok") == 3
          and res.get("status") == "complete" and res.get("frozen") is True,
          f"批次统计: unevaluated=1/ok=3/complete/frozen (got {res})")
    check(r_low["rating"] == 3 and r_low["pick"] == "keep",
          "低置信照片人工 rating=3/pick=keep 未被改写")
    check(manual_snapshot(lib) == before_manual,
          "整批人工 rating/pick 全程未变")
    check(row_of(lib, p_norm)["auto_rating"] in (1, 2, 3)
          and row_of(lib, p_other)["auto_rating"] in (1, 2, 3),
          "同批正常照片照常出建议星")
    check(p_low not in {int(r["id"]) for r in lib.pending_auto_rating(bid)},
          "已未评估(指标齐全、未确认)的低置信照片不再算待补算")
    bid2 = add_batch(lib)
    p_nullreason = add_photo(
        lib, bid2, img, "nullreason.png", 8, "P11A", 0.90,
        metrics=(0.95, 0.90, 500.0, 7.0), auto_rating=None,
        auto_reason=None, dt="2026-12-20 10:05:00")
    check(p_nullreason in {int(r["id"])
                           for r in lib.pending_auto_rating(bid2)},
          "auto_reason=NULL 的待评照片不被低置信过滤误排除(SQL 三值逻辑)")
    lib.close()


# ---------- [2] 确认物种触发重评(完整物种池+连拍组, 复用已存指标) ----------
def _review_confirm(lib, win, photo_id: int):
    from app.ui.review_page import ReviewPage
    page = ReviewPage(lib, win)
    page.refresh()
    row = next((r for r in page._rows
                if r["item"]["photo_id"] == photo_id), None)
    if row is None:
        return False, "未在待复核列表找到照片"
    code = row["combo"].currentData()      # 第 1 项 = 保持原识别物种
    page._confirm(row["item"], row["combo"])
    return True, code


def test_confirm_rerate():
    from PySide6.QtCore import QObject, Signal
    import app.core.auto_rating_worker as arw
    print("[2] 确认物种 → 按物种池+连拍组完整上下文重评(不重跑图像分析)")
    root = LIB_DIR / "confirm_lib"
    lib = new_lib(root)
    img = root / "imgs"
    img.mkdir(parents=True, exist_ok=True)
    bid = add_batch(lib)

    # A 池 7 张: p_x(低置信) 指标最高; 前 3 名同属一个连拍组(含 B 种 p_b)
    p_x = add_photo(lib, bid, img, "x.png", 1, "P11A", 0.40,
                    rating=4, pick="keep", group_id="g1",
                    metrics=(0.95, 0.90, 900.0, 9.0),
                    auto_rating=None, auto_reason="low_confidence")
    pool_metrics = [(0.95, 0.90, 800.0, 8.0),
                    (0.95, 0.90, 700.0, 7.0),
                    (0.95, 0.90, 600.0, 6.0),
                    (0.95, 0.90, 500.0, 5.0),
                    (0.95, 0.90, 400.0, 4.0),
                    (0.95, 0.90, 300.0, 3.5)]
    a_ids = []
    for i, m in enumerate(pool_metrics, 1):
        gid = "g1" if i <= 2 else None       # p_a1/p_a2 与 p_x 同组
        if i == 2:
            rating, pick = 2, "pending"
        else:
            rating, pick = 0, ""
        a_ids.append(add_photo(
            lib, bid, img, f"a{i}.png", 2 + i, "P11A", 0.90,
            rating=rating, pick=pick, group_id=gid, metrics=m,
            auto_rating=1, auto_reason="rest_quota",
            dt=f"2026-12-20 11:{i:02d}:00"))
    p_a1, p_a2 = a_ids[0], a_ids[1]
    p_b = add_photo(lib, bid, img, "b.png", 9, "P11B", 0.90,
                    group_id="g1", metrics=(0.95, 0.90, 200.0, 8.0),
                    auto_rating=1, auto_reason="rest_quota",
                    dt="2026-12-20 11:10:00")
    p_c = add_photo(lib, bid, img, "c.png", 10, "P11C", 0.90,
                    rating=5, pick="reject", metrics=(0.95, 0.90, 500.0, 7.0),
                    auto_rating=3, auto_reason="top_quota",
                    dt="2026-12-20 12:00:00")
    before_manual = manual_snapshot(lib)
    before_c = row_of(lib, p_c)
    before_metrics = {pid: metrics_of(row_of(lib, pid))
                      for pid in [p_x, p_a1, p_a2, p_b, p_c]}
    before_a = {pid: auto_of(lib, pid) for pid in [p_x] + a_ids}
    before_b = auto_of(lib, p_b)

    calls = {"det": 0, "sc": 0}
    orig_det = arw._make_detector
    orig_sc = arw._make_scorer

    def _no_model(*_a, **_k):
        calls["det"] += 1
        raise RuntimeError("should not load model when metrics complete")

    arw._make_detector = _no_model
    arw._make_scorer = _no_model
    try:
        class _Win(QObject):
            library_changed = Signal()

            def __init__(self):
                super().__init__()
                self.assets = PROJ / "assets"
        win = _Win()
        ok, chosen = _review_confirm(lib, win, p_x)
        check(ok and chosen == "P11A",
              f"待复核页确认成功(保持 P11A) (ok={ok}, code={chosen})")
    finally:
        arw._make_detector = orig_det
        arw._make_scorer = orig_sc
    check(calls["det"] == 0 and calls["sc"] == 0,
          f"指标齐全时确认重评不加载模型/不重跑图像分析 (got {calls})")

    closure = lib.auto_rating_closure([p_x])
    cids = set(closure["photo_ids"])
    check({p_x, p_a1, p_a2, p_b} <= cids and p_c not in cids,
          f"闭包含物种池 A + 连拍组(B 成员)，不含无关物种 C (got {sorted(cids)})")
    expected = expected_for_closure(lib, cids)
    mism = {pid: (auto_of(lib, pid), expected[pid])
            for pid in cids if auto_of(lib, pid) != expected[pid]}
    check(not mism, f"闭包内 auto_rating/auto_reason 与基线分配一致 (mism={mism})")
    check(auto_of(lib, p_x) == (3, "top_quota"),
          f"已确认低置信照片按指标重评到 3★/top_quota (got {auto_of(lib, p_x)})")
    check(auto_of(lib, p_a2) == (2, "burst_capped"),
          f"连拍组 3★ 上限按完整闭包生效(p_a2 降 2★/burst_capped) "
          f"(got {auto_of(lib, p_a2)})")
    check(auto_of(lib, p_b) == (2, "floor_capped"),
          f"连拍组跨物种成员按 B 池重评 (got {auto_of(lib, p_b)})")
    check(auto_of(lib, p_b) != before_b
          or auto_of(lib, p_a1) != before_a[p_a1],
          "池内旧建议星已随本次重评刷新(非保留旧值)")
    check(row_of(lib, p_c) == before_c,
          "无关物种照片逐字段未变(auto_rating/指标/人工/保留)")
    check(manual_snapshot(lib) == before_manual,
          "确认重评全程人工 rating/pick 未变")
    check({pid: metrics_of(row_of(lib, pid)) for pid in before_metrics}
          == before_metrics,
          "确认重评不改任何已落库技术指标")
    rec = lib.conn.execute(
        "SELECT confirmed_code, reviewed FROM records "
        "WHERE photo_id=? AND rank=1", (p_x,)).fetchone()
    check(rec["confirmed_code"] == "P11A" and rec["reviewed"] == 1,
          "db 已写 confirmed_code + reviewed")
    lib.close()


# ---------- [2b] 确认时指标缺失 → 补算指标后重评 ----------
def test_confirm_missing_metrics():
    from PySide6.QtCore import QObject, Signal
    import app.core.auto_rating_worker as arw
    print("[2b] 确认时指标缺失 → 仅缺失照片补算指标后重评")
    root = LIB_DIR / "missing_metrics_lib"
    lib = new_lib(root)
    img = root / "imgs"
    img.mkdir(parents=True, exist_ok=True)
    bid = add_batch(lib)
    p_m = add_photo(lib, bid, img, "miss.png", 8, "P11D", 0.40,
                    rating=3, pick="keep", metrics=None,
                    auto_rating=None, auto_reason="low_confidence")
    p_peer = add_photo(lib, bid, img, "peer.png", 9, "P11D", 0.90,
                       metrics=(0.95, 0.90, 250.0, 7.0),
                       auto_rating=2, auto_reason="mid_quota",
                       dt="2026-12-20 10:00:01")
    before_manual = manual_snapshot(lib)
    calls = {"det": 0, "sc": 0}
    orig_det = arw._make_detector
    orig_sc = arw._make_scorer

    def _fake_det(_assets):
        calls["det"] += 1
        return FakeDetector(), {"missing": False, "error": "",
                                "missing_files": []}

    def _fake_sc(_assets):
        calls["sc"] += 1
        return FakeScorer(), {"missing": False, "error": "",
                              "missing_files": []}

    arw._make_detector = _fake_det
    arw._make_scorer = _fake_sc
    try:
        class _Win(QObject):
            library_changed = Signal()

            def __init__(self):
                super().__init__()
                self.assets = PROJ / "assets"
        ok, chosen = _review_confirm(lib, _Win(), p_m)
        check(ok and chosen == "P11D", f"确认成功(保持 P11D) (code={chosen})")
    finally:
        arw._make_detector = orig_det
        arw._make_scorer = orig_sc
    r_m = row_of(lib, p_m)
    check(calls["det"] == 1 and calls["sc"] == 1,
          f"指标缺失时仅该照片补算一次模型 (got {calls})")
    check(all(v is not None for v in metrics_of(r_m)),
          f"缺失指标已补算落库 (got {metrics_of(r_m)})")
    check(auto_of(lib, p_m) == (3, "top_quota"),
          f"补算指标后按基线重评到 3★/top_quota (got {auto_of(lib, p_m)})")
    check(auto_of(lib, p_peer) == (2, "mid_quota"),
          f"同物种池同伴按完整上下文重评 (got {auto_of(lib, p_peer)})")
    check(manual_snapshot(lib) == before_manual,
          "缺失指标补算/重评不改人工 rating/pick")
    lib.close()


# ---------- [3] UI 低置信文案: 待确认物种 · 暂未评分, 非淘汰 ----------
def test_ui_text():
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton
    print("[3] UI 低置信显示「待确认物种 · 暂未评分」而非「淘汰」")
    app = QApplication.instance() or QApplication(sys.argv)
    from app.ui.viewer import PhotoViewer
    from app.ui.cull_dialog import CullDialog

    v = PhotoViewer.__new__(PhotoViewer)
    v.photo = {"auto_rating": None, "auto_reason": "low_confidence",
               "rating": 0}
    v.auto_star_lab = QLabel()
    v.adopt_btn = QPushButton()
    v.adopt_slot = None
    v._sync_auto_ui()
    txt_v = v.auto_star_lab.text()
    check("待确认物种" in txt_v and "暂未评分" in txt_v
          and "仅参考" in txt_v and "淘汰" not in txt_v,
          f"查看器低置信文案 (got {txt_v!r})")
    v.photo = {"auto_rating": 0, "auto_reason": "low_sharpness", "rating": 0}
    v._sync_auto_ui()
    check("不推荐" in v.auto_star_lab.text()
          and "仅参考" in v.auto_star_lab.text()
          and "淘汰" not in v.auto_star_lab.text(),
          f"auto_rating=0 显示「不推荐（仅参考）」不再叫淘汰 "
          f"(got {v.auto_star_lab.text()!r})")
    # P2-9: auto_rating=NULL 的其它未评分原因也有中文说明, tooltip 不露机器键
    v.photo = {"auto_rating": None, "auto_reason": "incomplete_metrics",
               "rating": 0}
    v._sync_auto_ui()
    check("指标不完整" in v.auto_star_lab.text()
          and "incomplete_metrics" not in v.auto_star_lab.text()
          and "指标不完整" in v.auto_star_lab.toolTip()
          and "incomplete_metrics" not in v.auto_star_lab.toolTip(),
          f"NULL 未评分原因中文映射 (text={v.auto_star_lab.text()!r}, "
          f"tip={v.auto_star_lab.toolTip()!r})")

    c = CullDialog.__new__(CullDialog)
    c._cur_photo = {"auto_rating": None, "auto_reason": "low_confidence",
                    "rating": 0}
    c.auto_star_lab = QLabel()
    c.adopt_btn = QPushButton()
    c._sync_counter_layout = lambda: None
    c._sync_auto_ui()
    txt_c = c.auto_star_lab.text()
    check("待确认物种" in txt_c and "暂未评分" in txt_c
          and "仅参考" in txt_c and "淘汰" not in txt_c,
          f"过片窗口低置信文案 (got {txt_c!r})")
    c._cur_photo = {"auto_rating": 0, "auto_reason": "low_sharpness",
                    "rating": 0}
    c._sync_auto_ui()
    check("不推荐" in c.auto_star_lab.text()
          and "仅参考" in c.auto_star_lab.text()
          and "淘汰" not in c.auto_star_lab.text(),
          f"过片 auto_rating=0 文案 (got {c.auto_star_lab.text()!r})")
    app.processEvents()


# ---------- [4] 旧数据迁移 + 回滚 ----------
def test_migration_and_rollback():
    from app.db import Library
    from app.core.auto_rating_worker import run_auto_rating_backfill
    print("[4] 旧数据迁移: 备份 → 0→NULL 逐字段核对 → 补指标/重评 → 回滚")
    root = LIB_DIR / "migrate_lib"
    lib = new_lib(root)
    img = root / "imgs"
    img.mkdir(parents=True, exist_ok=True)
    bid = add_batch(lib)
    p_lc1 = add_photo(lib, bid, img, "lc1.png", 8, "P11A", 0.40,
                      rating=2, pick="keep", metrics=None,
                      auto_rating=0, auto_reason="low_confidence",
                      dt="2026-12-21 10:00:00")
    p_lc2 = add_photo(lib, bid, img, "lc2.png", 9, "P11A", 0.35,
                      rating=0, pick="reject",
                      metrics=(0.95, 0.90, 500.0, 7.0),
                      auto_rating=0, auto_reason="low_confidence",
                      dt="2026-12-21 10:00:01")
    p_conf = add_photo(lib, bid, img, "lcconf.png", 10, "P11B", 0.30,
                       rating=0, pick="pending", metrics=None,
                       auto_rating=0, auto_reason="low_confidence",
                       confirmed="P11C", dt="2026-12-21 10:00:02")
    p_norm = add_photo(lib, bid, img, "norm.png", 11, "P11A", 0.90,
                       rating=4, pick="keep",
                       metrics=(0.95, 0.90, 600.0, 8.0),
                       auto_rating=2, auto_reason="mid_quota",
                       dt="2026-12-21 10:00:03")
    p_zero = add_photo(lib, bid, img, "zero.png", 12, "P11E", 0.90,
                       rating=1, pick="reject",
                       metrics=(0.95, 0.90, 120.0, 6.0),
                       auto_rating=0, auto_reason="low_sharpness",
                       dt="2026-12-21 10:00:04")
    p_video = add_photo(lib, bid, img, "vid.png", 9, "P11A", 0.40,
                        rating=0, pick="", metrics=None,
                        auto_rating=0, auto_reason="low_confidence",
                        dt="2026-12-21 10:00:05")
    lib.conn.execute("UPDATE photos SET is_video=1 WHERE id=?", (p_video,))
    lib.conn.commit()
    lib.close()

    db = root / "catalog.db"
    pre = dump_tables(db)
    pre_photos = {r[0]: r for r in pre["photos"][1]}
    pre_cols = pre["photos"][0]
    changed_ids = {p_lc1, p_lc2, p_conf, p_video}
    before_manual = {pid: (int(pre_photos[pid][pre_cols.index("rating")] or 0),
                           pre_photos[pid][pre_cols.index("pick")] or "")
                     for pid in pre_photos}

    # 重开库 → 自动迁移(备份 + 0→NULL)
    lib = Library(root)
    mig = getattr(lib, "low_confidence_migration", None) or {}
    check(mig.get("changed") == 4,
          f"迁移命中 4 张 auto_rating=0/low_confidence (got {mig})")
    bak = Path(str(mig.get("backup") or ""))
    check(bak.is_file() and qc_ok(bak),
          f"迁移前生成整库备份且 quick_check ok ({bak.name})")
    post = dump_tables(db)
    post_photos = {r[0]: r for r in post["photos"][1]}
    post_cols = post["photos"][0]
    check(set(post_photos) == set(pre_photos)
          and post["photos"][0] == pre_cols,
          "迁移不增删照片、不改表结构")
    allowed_ok = True
    changed_seen = set()
    for pid, pre_row in pre_photos.items():
        post_row = post_photos[pid]
        for i, col in enumerate(pre_cols):
            a, b = pre_row[i], post_row[i]
            if pid in changed_ids and col == "auto_rating":
                if not (a == 0 and b is None):
                    allowed_ok = False
                changed_seen.add(pid)
            elif a != b:
                allowed_ok = False
                print(f"     unexpected diff photo={pid} col={col}: {a!r}->{b!r}")
    check(allowed_ok and changed_seen == changed_ids,
          "逐字段核对: 仅 4 张 low_confidence 的 auto_rating 0→NULL，"
          "其余所有列/行原样")
    check(all(post_photos[pid][post_cols.index("auto_reason")]
              == "low_confidence" for pid in changed_ids),
          "迁移保留 auto_reason='low_confidence'")
    check(post["records"] == pre["records"],
          "迁移不改 records 表")
    # 人工 rating/pick 与不相关照片
    post_manual = {pid: (int(post_photos[pid][post_cols.index("rating")] or 0),
                         post_photos[pid][post_cols.index("pick")] or "")
                   for pid in post_photos}
    check(post_manual == before_manual,
          "迁移后全部照片人工 rating/pick 原值不变")
    for pid in (p_norm, p_zero):
        check(post_photos[pid] == pre_photos[pid],
              f"不相关照片逐字段未变(photo={pid})")

    # 幂等: 重开不产生新备份、不改数据
    lib.close()
    bdir = root / "backups"
    n_bak = len(list(bdir.glob("catalog-pre-migration-*.db")))
    lib2 = Library(root)
    n_bak2 = len(list(bdir.glob("catalog-pre-migration-*.db")))
    same = dump_tables(db)["photos"] == post["photos"]
    check(n_bak2 == n_bak and same,
          f"迁移幂等: 重开不产生新备份/不改数据 (bak {n_bak}->{n_bak2})")
    lib2.close()

    # 后续: 历史补算按需补指标/触发已确认照片重评
    lib = Library(root)
    res = run_auto_rating_backfill(
        lib, root, detector=FakeDetector(),
        scorer=FakeScorer(values={8: 7.0, 9: 8.0, 10: 7.5, 11: 8.0}))
    r_lc1 = row_of(lib, p_lc1)
    r_lc2 = row_of(lib, p_lc2)
    r_conf = row_of(lib, p_conf)
    check(r_lc1["auto_rating"] is None
          and r_lc1["auto_reason"] == "low_confidence"
          and all(v is not None for v in metrics_of(r_lc1)),
          f"未确认低置信: 补算指标但保持 NULL/low_confidence (got {r_lc1})")
    check(r_lc2["auto_rating"] is None
          and r_lc2["auto_reason"] == "low_confidence"
          and metrics_of(r_lc2) == (0.95, 0.90, 500.0, 7.0),
          "指标已齐全的未确认低置信不重算、未被覆盖")
    check(r_conf["auto_rating"] in (1, 2, 3)
          and all(v is not None for v in metrics_of(r_conf)),
          f"已确认物种的低置信: 补指标并按基线出星 (got {r_conf})")
    check(r_conf["rating"] == 0 and r_conf["pick"] == "pending",
          "已确认低置信人工 rating/pick 保留")
    check(manual_snapshot(lib) == before_manual,
          "迁移后补算/重评全程人工 rating/pick 未变")
    check(lib.auto_rating_backfill_pending_count() == 0,
          f"补算后无遗留待补算 (got {lib.auto_rating_backfill_pending_count()})")
    lib.close()

    # 回滚: 备份还原(覆盖库文件, 清理 WAL/SHM) → 逐行一致
    for suf in ("-wal", "-shm"):
        p = Path(str(db) + suf)
        if p.exists():
            p.unlink()
    shutil.copy2(bak, db)
    restored = dump_tables(db)
    check(qc_ok(db), "回滚后数据库 quick_check ok")
    check(restored["photos"] == pre["photos"]
          and restored["records"] == pre["records"],
          "回滚: 备份还原后 photos/records 逐行逐字段一致")
    all_same = all(restored[t] == pre[t] for t in pre)
    check(all_same, "回滚: 全部表数据与迁移前快照一致")
    restored_photos = {r[0]: r for r in restored["photos"][1]}
    ai = pre_cols.index("auto_rating")
    ar = pre_cols.index("auto_reason")
    check(all(restored_photos[pid][ai] == 0
              and restored_photos[pid][ar] == "low_confidence"
              for pid in changed_ids),
          "回滚后 photos 恢复为迁移前 0/low_confidence 状态")


def main():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)
    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    LIB_DIR.mkdir(parents=True, exist_ok=True)
    try:
        test_low_confidence_batch()
        test_confirm_rerate()
        test_confirm_missing_metrics()
        test_ui_text()
        test_migration_and_rollback()
    finally:
        try:
            app.processEvents()
        except Exception:
            pass
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    print()
    if FAILED["v"]:
        print(f"FAILED ({FAILED['n']} checks)")
        sys.exit(1)
    print(f"ALL PASS ({FAILED['n']} checks)")


if __name__ == "__main__":
    main()
