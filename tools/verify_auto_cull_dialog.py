# -*- coding: utf-8 -*-
"""自动预选对话框验证(2026-12-19 重做 + 第 9/11 项整改; 真实窗口、真平台):
· 夹具库(自建自删): 3 个完全相同组(各 3 张: E1 含 2★ 已评星成员 ex3;
  E2 保护场景用; E3 含人工 keep ek1 / 人工 pending ek2) + 2 个画面相似组
  (各 3 张: S1 含人工 pending s1c; S2 含 4★ 已评星 s2a) + 2 张识别不到鸟
  (unrec1/unrec2) + 2 张单张(solo1/solo2) + 1 张已有「不要」标记(marked)
  ——共 20 张, 候选 19 张(含已评星 2、人工标记 3), 已 reject 1 张不在候选;
· 第 11 项: 已评星/人工标记照片参与预选; 应用后原星级(ex3=2★/s2a=4★)与
  人工 pick(s1c pending/ek1 keep/ek2 pending/marked reject) 原样, 已 reject
  不重新进入候选; 自动建议只写 pick、不删照片、不改 rating; 计划/应用计数
  正确; 一步撤销整批还原;
· 第 9 项主界面: 逐组缩略图卡片(完全相同/画面相似/识别不到鸟三场景);
  等待缩略图加载后可检查 QPixmap 非空; 绿框/角标「建议保留」vs 红框/
  角标「建议不要」; 点击缩略图复用 open_photo_viewer 看大图(组内导航);
  应用前每张下拉框人工改为保留/不要/待定/不处理(人工取舍最高优先),
  人工修改后角标/边框/应用按钮计数即时更新; 三场景分别验证并应用;
· V3 端到端一致性: 同一夹具库上 DupDialog(app/ui/dup_dialog.py) 的
  _groups 与自动预选的 load_duplicate_groups 结果逐组 (kind, ids, keep)
  完全相同, 且 plan 每组建议保留的 pid == DupDialog 里该组的 keep;
· 过片窗口状态行 / 第 14 项集合效应保护(保留既有断言): 批量只跳过会令
  鸟种可用照片归零的 reject + 汇总提示; pending 不触发保护;
· 截图: 主界面预览态 浅/深主题 × 100%/150%(子进程 --shot, QT_SCALE_
  FACTOR) + 重复组/画面相似组/未识别组三场景(浅色 100%), 目录默认
  data/_accept/shots, 可用环境变量 AUTO_CULL_SHOTS_DIR 覆盖。

自包含: 临时库放 data/_accept/auto_cull_dlg_lib, 结束整个删除。不跑模型。
用法: cd 到仓库根 && .venv/Scripts/python.exe -X utf8
      tools/verify_auto_cull_dialog.py [--shot <light|dark> <1.0|1.5>]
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

LIB_DIR = PROJ / "data" / "_accept" / "auto_cull_dlg_lib"
SHOTS_DIR = Path(os.environ.get("AUTO_CULL_SHOTS_DIR")
                 or (PROJ / "data" / "_accept" / "shots"))
FAILED = {"v": False, "n": 0}


def check(cond, msg):
    FAILED["n"] += 1
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def pick_of(lib, pid):
    r = lib.conn.execute("SELECT rating, pick FROM photos WHERE id=?",
                         (pid,)).fetchone()
    return int(r["rating"] or 0), (r["pick"] or "")


def rating_of(lib, pid):
    return pick_of(lib, pid)[0]


def pick_val(lib, pid):
    return pick_of(lib, pid)[1]


# ---------- 夹具(距离按生产口径: 16 位 hex dHash 直接标定) ----------
def build_fixture():
    from PIL import Image, ImageDraw
    import app.media as media
    from app.db import Library

    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR, ignore_errors=True)
        if LIB_DIR.exists():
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

    def scene(shift=0, hue=(30, 120, 60)):
        im = Image.new("RGB", (400, 300), hue)
        d = ImageDraw.Draw(im)
        d.rectangle([120 + shift, 100, 280 + shift, 220], fill=(220, 90, 60))
        return im

    def blue(shift=0):
        im = Image.new("RGB", (400, 300), (40, 90, 180))
        d = ImageDraw.Draw(im)
        d.ellipse([150 + shift, 90, 260 + shift, 200], fill=(240, 200, 60))
        return im

    seq = [0]

    def save(img):
        seq[0] += 1
        p = LIB_DIR / f"ph_{seq[0]:02d}.jpg"
        img.save(p, "JPEG", quality=92)
        return p

    def add(path, dt, phash=None, aes=None, with_code=True):
        pid = lib.add_photo(str(path), media.file_hash(path),
                            path.stat().st_size, path.stat().st_mtime,
                            400, 300, bid)
        lib.conn.execute(
            "INSERT OR REPLACE INTO exif(photo_id, dt_original) "
            "VALUES(?,?)", (pid, dt))
        if with_code:
            lib.add_records(pid, [{"species_code": code,
                                   "confidence": 0.9}])
        if phash:
            lib.conn.execute("UPDATE photos SET phash=? WHERE id=?",
                             (phash, pid))
        if aes is not None:
            lib.set_aesthetic(pid, aes)
        return pid

    pids = {}

    def exact_group(prefix, base_img, added_prefix, phash):
        src = save(base_img)
        for name, added in (("1", f"{added_prefix} 08:00:00"),
                            ("2", f"{added_prefix} 08:01:00"),
                            ("3", f"{added_prefix} 08:02:00")):
            p = src if name == "1" else LIB_DIR / f"{prefix}_copy_{name}.jpg"
            if name != "1":
                shutil.copyfile(src, p)
            pid = lib.add_photo(str(p), media.file_hash(p),
                                p.stat().st_size, p.stat().st_mtime,
                                400, 300, bid)
            lib.conn.execute("UPDATE photos SET added_at=? WHERE id=?",
                             (added, pid))
            lib.add_records(pid, [{"species_code": code,
                                   "confidence": 0.9}])
            lib.conn.execute("UPDATE photos SET phash=? WHERE id=?",
                             (phash, pid))
            pids[f"{prefix}{name}"] = pid

    # 完全相同组 E1(含已评星成员 ex3=2★)
    exact_group("ex", blue(0), "2026-12-01", "1111111111111111")
    # 完全相同组 E2(第 14 项保护场景用)
    exact_group("ey", blue(60), "2026-12-02", "2222222222222222")
    # 完全相同组 E3(含人工 keep ek1 / 人工 pending ek2)
    exact_group("ek", blue(120), "2026-12-07", "7777777777777777")
    # 画面相似组 S1(哈希在 byte7, 组内距离 ≤6; 美学 8.5 者保留;
    # s1c 人工 pending)
    for name, sh, ph, aes in (
            ("s1a", 0, "00000000000000ff", 6.0),
            ("s1b", 1, "00000000000000f0", 8.5),
            ("s1c", 2, "000000000000003f", None)):
        pids[name] = add(save(scene(sh)), f"2026-12-05 08:0{sh}:00",
                         phash=ph, aes=aes)
    # 画面相似组 S2(哈希在 byte0, 组内距离 ≤4; s2a 4★ 已评星保留)
    for name, sh, ph, aes in (
            ("s2a", 0, "ff00000000000000", 7.0),
            ("s2b", 1, "fc00000000000000", 5.0),
            ("s2c", 2, "3f00000000000000", None)):
        pids[name] = add(save(scene(sh, (120, 40, 90))),
                         f"2026-12-05 09:0{sh}:00", phash=ph, aes=aes)
    # 识别不到鸟 2 张 + 单张 2 张
    pids["unrec1"] = add(save(scene(10, (140, 140, 30))),
                         "2026-12-06 08:00:00", phash="5555555555555555",
                         with_code=False)
    pids["unrec2"] = add(save(scene(12, (150, 130, 40))),
                         "2026-12-06 08:01:00", phash="4444444444444444",
                         with_code=False)
    pids["solo1"] = add(save(scene(20, (90, 90, 200))),
                        "2026-12-06 08:02:00", phash="aaaaaaaaaaaaaaaa")
    pids["solo2"] = add(save(scene(30, (200, 120, 30))),
                        "2026-12-06 08:03:00", phash="3333333333333333")
    # 已有「不要」标记(不是候选, 应用前后必须原样)
    pids["marked"] = add(save(scene(50, (160, 60, 160))),
                         "2026-12-06 08:04:00", phash="9999999999999999")
    # 第 11 项预置人工星级/标记
    lib.set_rating([pids["ex3"]], 2)
    lib.set_rating([pids["s2a"]], 4)
    lib.set_pick([pids["s1c"]], "pending")
    lib.set_pick([pids["ek1"]], "keep")
    lib.set_pick([pids["ek2"]], "pending")
    lib.set_pick([pids["marked"]], "reject")
    lib.conn.commit()

    # 距离自检: 组内 ≤8, 其余两两 >8(夹具设计错了立刻炸)
    from app.core.phash import hamming
    s1 = ["00000000000000ff", "00000000000000f0", "000000000000003f"]
    s2 = ["ff00000000000000", "fc00000000000000", "3f00000000000000"]
    others = ["1111111111111111", "2222222222222222", "7777777777777777",
              "5555555555555555", "4444444444444444", "aaaaaaaaaaaaaaaa",
              "3333333333333333", "9999999999999999"]
    fam = s1 + s2
    for i in range(len(fam)):
        for j in range(i + 1, len(fam)):
            d = hamming(fam[i], fam[j])
            same_fam = (i < 3) == (j < 3)
            if same_fam and d > 8:
                raise RuntimeError(f"夹具: 组内距离 {d} > 8 ({fam[i]}/{fam[j]})")
            if not same_fam and d <= 8:
                raise RuntimeError(f"夹具: 组间距离 {d} ≤ 8 "
                                   f"({fam[i]}/{fam[j]})")
    for h in others:
        for g in fam:
            d = hamming(h, g)
            if d <= 8:
                raise RuntimeError(f"夹具: 其余照片与组距离 {d} ≤ 8 ({h}/{g})")
    for i in range(len(others)):
        for j in range(i + 1, len(others)):
            if hamming(others[i], others[j]) <= 8:
                raise RuntimeError(f"夹具: 其余照片互相成组 "
                                   f"({others[i]}/{others[j]})")
    return lib, pids


# ---------- 等待助手(只用 QTest.qWait, 不嵌套事件循环) ----------
def wait_plan(app, dlg, timeout_s=60):
    from PySide6.QtTest import QTest
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        if dlg._plan is not None and not dlg.busy_lab.isVisible():
            app.processEvents()
            return True
        QTest.qWait(20)
    app.processEvents()
    return dlg._plan is not None and not dlg.busy_lab.isVisible()


def wait_thumbs(app, dlg, timeout_s=30):
    """等缩略图后台任务完成。用 processEvents+sleep 而不是 QTest.qWait:
    QTest.qWait 期间 QThreadPool 里的 Python 任务会被饿住(实测 150% 截图
    时缩略图迟迟不完成), processEvents+sleep 能让线程池正常跑完。"""
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        app.processEvents()
        if not dlg._thumb_pending:
            return True
        time.sleep(0.01)
    app.processEvents()
    return not dlg._thumb_pending


def wait_dup_scan(app, dlg, timeout_s=60):
    from PySide6.QtTest import QTest
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        s = dlg.summary.text()
        if s and ("正在扫描" not in s) and ("Scanning" not in s):
            app.processEvents()
            return True
        QTest.qWait(20)
    return False


def undo_once(lib):
    from app.core.mark_undo import MarkUndo
    ent = MarkUndo.get(lib).undo()
    return ent or {}


def find_card(dlg, kind, ids):
    ids = {int(i) for i in ids}
    for card in dlg._group_cards:
        if card.kind == kind and ids.issubset(set(card.ids)):
            return card
    if kind == "unrecognized" and dlg._unrec_card is not None \
            and ids.issubset(set(dlg._unrec_card.ids)):
        return dlg._unrec_card
    return None


def set_decision(app, dlg, pid, value):
    from PySide6.QtTest import QTest
    tl = dlg._tiles[int(pid)]
    combo = tl.decision_combo
    if combo is None:
        raise AssertionError(f"tile {pid} is locked, no combo")
    idx = 0 if value is None else combo.findData(value)
    if idx < 0:
        raise AssertionError(f"no combo item {value!r} for {pid}")
    combo.setCurrentIndex(idx)
    QTest.qWait(10)
    app.processEvents()


def photo_count(lib):
    return int(lib.conn.execute(
        "SELECT COUNT(*) c FROM photos").fetchone()["c"])


# ---------- 主验证流 ----------
def run(app, win):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog
    from app import i18n, theme
    from app.core.auto_cull import (REASON_EXACT_DUP, REASON_EXACT_KEEP,
                                    REASON_MANUAL, REASON_SIMILAR_KEEP)
    from app.core.dup_rules import load_duplicate_groups
    from app.ui.auto_cull_dialog import AutoCullDialog
    from app.ui.dup_dialog import DupDialog

    i18n.set_lang("zh")
    lib, pids = build_fixture()
    GROUP_NAMES = ("ex1", "ex2", "ex3", "ey1", "ey2", "ey3", "ek1", "ek2",
                   "ek3", "s1a", "s1b", "s1c", "s2a", "s2b", "s2c",
                   "unrec1", "unrec2")
    CANDS = [pids[k] for k in GROUP_NAMES + ("solo1", "solo2")]
    ALL_IDS = list(pids.values())
    E1 = [pids["ex1"], pids["ex2"], pids["ex3"]]
    E2 = [pids["ey1"], pids["ey2"], pids["ey3"]]
    E3 = [pids["ek1"], pids["ek2"], pids["ek3"]]
    S1 = [pids["s1a"], pids["s1b"], pids["s1c"]]
    S2 = [pids["s2a"], pids["s2b"], pids["s2c"]]
    KEEPS = [pids["ex1"], pids["ey1"], pids["s1b"], pids["s2a"]]
    REJECTS = [pids["ex2"], pids["ex3"], pids["ey2"], pids["ey3"],
               pids["ek3"]]
    MANUAL_KEEP = pids["ek1"]
    MANUAL_PENDING = [pids["s1c"], pids["ek2"]]
    UNREC = [pids["unrec1"], pids["unrec2"]]

    def picks_all():
        return {p: pick_val(lib, p) for p in CANDS}

    # ---------- [V3] 与查重取舍窗口端到端一致 ----------
    print("[V3] DupDialog._groups 与自动预选的分组/建议完全一致")
    dup = DupDialog(lib, win)
    dup.show()
    check(wait_dup_scan(app, dup), "查重取舍窗口扫描完成")
    auto_groups = load_duplicate_groups(
        lib, lib.find_duplicates(similar_threshold=8))
    key = lambda g: (g["kind"], tuple(g["ids"]), g["keep"])
    check([key(g) for g in dup._groups] == [key(g) for g in auto_groups],
          f"每组 (kind, ids, keep) 完全相同 ({len(dup._groups)} 组)")
    check(len(dup._groups) == 5
          and sum(1 for g in dup._groups if g["kind"] == "exact") == 3
          and sum(1 for g in dup._groups if g["kind"] == "similar") == 2,
          "夹具恰好 5 组: 完全相同 3 + 画面相似 2")
    dlg0 = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg0.show()
    check(wait_plan(app, dlg0), "自动预选后台查重线程结束")
    plan0 = dlg0._plan
    dup_by_ids = {tuple(g["ids"]): g for g in dup._groups}
    ok_keep = all(
        tuple(g["ids"]) in dup_by_ids
        and dup_by_ids[tuple(g["ids"])]["keep"] == g["keep"]
        for g in dlg0._proc_groups)
    check(ok_keep and len(dlg0._proc_groups) == 5,
          "plan 每组分组/建议保留 pid == DupDialog 该组 keep")
    check(plan0["keep"] == {pids["ex1"]: REASON_EXACT_KEEP,
                            pids["ey1"]: REASON_EXACT_KEEP,
                            pids["s1b"]: REASON_SIMILAR_KEEP,
                            pids["s2a"]: REASON_SIMILAR_KEEP},
          f"keep 集合与原因正确 (got {plan0['keep']})")
    check(plan0["reject"] == {p: REASON_EXACT_DUP for p in REJECTS},
          f"exact 组其余可写候选进 reject (got {plan0['reject']})")
    check(plan0["unrecognized"] == UNREC
          and plan0["singles"] == 2 and plan0["manual"] == []
          and plan0["skipped_groups"] == 0,
          "unrecognized=2 · singles=2 · 无 manual · 无跳过组")
    dlg0.done(0)
    dup.close()
    app.processEvents()

    # ---------- [1] 打开对话框: 主界面缩略图/分区数字/默认值 ----------
    print("[1] 主界面: 三场景缩略图卡片 / 建议角标 / 分区数字与默认值")
    dlg = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg.show()
    check(wait_plan(app, dlg), "等待后台线程结束(数字就绪)")
    check(wait_thumbs(app, dlg), "等待缩略图后台加载结束")
    check(dlg.busy_lab.text() == "正在查找重复组…"
          and not dlg.busy_lab.isVisible(), "等待态文案(结束后隐藏)")
    check("本次过片范围 20 张" in dlg.desc_lab.text()
          and "可参与自动预选 19 张" in dlg.desc_lab.text()
          and "已评星 2 张" in dlg.desc_lab.text()
          and "人工已标记 3 张" in dlg.desc_lab.text()
          and "1 张不动" in dlg.desc_lab.text(),
          f"①说明行 20/19/2/3/1 ({dlg.desc_lab.text()})")
    check("重复组 5 组" in dlg.grp_lab.text()
          and "完全相同 3 组" in dlg.grp_lab.text()
          and "画面相似 2 组" in dlg.grp_lab.text()
          and "建议保留 4 张" in dlg.grp_lab.text()
          and "完全相同 2 张" in dlg.grp_lab.text()
          and "画面相似 2 张" in dlg.grp_lab.text(),
          f"③重复组行数字 ({dlg.grp_lab.text()})")
    check(dlg.dup_chk.isVisible() and dlg.dup_chk.isChecked()
          and "完全相同组的其余照片 5 张" in dlg.dup_chk.text()
          and "可在下方逐张修改" in dlg.dup_chk.text(),
          f"③不要复选框默认勾选 ({dlg.dup_chk.text()})")
    check(dlg.sim_lab.isVisible() and "留给你决定" in dlg.sim_lab.text()
          and "逐张修改" in dlg.sim_lab.text(),
          "③画面相似组其余照片=留给你决定(可逐张修改)")
    check(dlg.unrec_lab.isVisible()
          and "识别不到鸟的照片 2 张" in dlg.unrec_lab.text()
          and "未能识别不等于没有价值" in dlg.unrec_lab.text(),
          f"③识别不到鸟行 ({dlg.unrec_lab.text()})")
    check(dlg.unrec_combo.currentData() == "none"
          and dlg.unrec_combo.currentText() == "不处理",
          "③识别不到鸟默认「不处理」")
    check(not dlg.manual_lab.isVisible(), "③请手动选择行隐藏(h=0)")
    check(dlg.singles_lab.isVisible() and "单张照片 2 张" in
          dlg.singles_lab.text(), f"③单张行 ({dlg.singles_lab.text()})")
    check(dlg.apply_btn.text() == "应用：保留 4 张、不要 5 张"
          and dlg.apply_btn.isEnabled() and not dlg.empty_lab.isVisible(),
          f"④应用按钮 ({dlg.apply_btn.text()})")
    check(dlg.width() >= 900 and 520 <= dlg.height() <= 720,
          f"窗口尺寸适配缩略图 ({dlg.width()}x{dlg.height()})")
    check(dlg.windowModality() == Qt.WindowModality.WindowModal,
          "对话框为窗口级模态(不阻塞打开的查看器窗口)")
    # 主界面逐组卡片 + 缩略图已加载
    check(dlg.scroll.isVisible() and len(dlg._group_cards) == 5
          and dlg._unrec_card is not None, "主界面显示 5 个重复组卡片 + 未识别组卡片")
    check(len(dlg._tiles) == 17, f"展示 17 张缩略图 (got {len(dlg._tiles)})")
    loaded_ok = all(t.thumb_view.loaded
                    and not (t.thumb_view.img.pixmap() is None
                             or (hasattr(t.thumb_view.img.pixmap(), "isNull")
                                 and t.thumb_view.img.pixmap().isNull()))
                    for t in dlg._tiles.values())
    check(loaded_ok, "全部展示缩略图加载成功(QPixmap 非空)")
    # 建议角标/色框: 完全相同组
    c_ex = find_card(dlg, "exact", E1)
    check(c_ex is not None and "建议保留 1 张" in c_ex.header
          and "建议不要 2 张" in c_ex.header,
          f"重复组卡片标题含建议计数 ({c_ex and c_ex.header})")
    t_ex1, t_ex2, t_ex3 = (dlg._tiles[p] for p in E1)
    check(t_ex1.state["badge"] == "建议保留"
          and t_ex1.state["color"] == theme.GREEN
          and t_ex1.state["suggestion"] == "keep"
          and t_ex1.state["decision"] == "keep",
          f"重复组建议保留: 绿框/角标 ({t_ex1.state['badge']})")
    check(t_ex2.state["badge"] == "建议不要"
          and t_ex2.state["color"] == theme.RED
          and t_ex2.state["suggestion"] == "reject"
          and t_ex2.state["decision"] == "reject",
          f"重复组建议不要: 红框/角标 ({t_ex2.state['badge']})")
    check(t_ex3.state["badge"] == "建议不要"
          and t_ex3.state["color"] == theme.RED
          and "★★" in t_ex3.info_lab.text(),
          f"已评星成员参与重复组建议且显示星级 ({t_ex3.info_lab.text()})")
    # 人工 keep/pending 锁定
    t_ek1, t_ek2, t_ek3 = (dlg._tiles[p] for p in E3)
    check(t_ek1.state["locked"] and not t_ek1.writable
          and t_ek1.decision_combo is None
          and "人工" in t_ek1.state["badge"]
          and "人工已保留" in t_ek1.lock_lab.text(),
          f"人工保留锁定不可改 ({t_ek1.state['badge']}/"
          f"{t_ek1.lock_lab.text()})")
    check(t_ek2.state["locked"] and "人工已待定" in t_ek2.lock_lab.text(),
          "人工待定锁定不可改")
    check(t_ek3.state["suggestion"] == "reject"
          and t_ek3.state["decision"] == "reject",
          "E3 其余可写候选建议不要")
    # 建议角标/色框: 画面相似组
    c_s1 = find_card(dlg, "similar", S1)
    check(c_s1 is not None and "建议保留 1 张" in c_s1.header,
          f"画面相似组卡片标题 ({c_s1 and c_s1.header})")
    t_s1a, t_s1b, t_s1c = (dlg._tiles[p] for p in S1)
    check(t_s1b.state["badge"] == "建议保留"
          and t_s1b.state["color"] == theme.GREEN
          and t_s1b.state["decision"] == "keep",
          "画面相似组保留建议=绿框/角标")
    check(t_s1a.state["badge"] == "不处理"
          and t_s1a.state["decision"] == "none"
          and t_s1a.writable and t_s1a.decision_combo is not None,
          "画面相似组其余照片默认不处理且可人工修改")
    check(t_s1c.state["locked"] and "人工已待定" in t_s1c.lock_lab.text(),
          "画面相似组人工待定成员锁定不覆盖")
    t_s2a = dlg._tiles[pids["s2a"]]
    check(t_s2a.state["badge"] == "建议保留"
          and "★★★★" in t_s2a.info_lab.text(),
          "已评星 4★ 画面相似成员参与预选并显示星级")
    # 识别不到鸟组
    check(dlg._unrec_card is not None
          and dlg._unrec_card.kind == "unrecognized"
          and "识别不到鸟" in dlg._unrec_card.header
          and set(dlg._unrec_card.ids) == set(UNREC),
          f"未识别组卡片 ({dlg._unrec_card and dlg._unrec_card.header})")
    t_u1, t_u2 = (dlg._tiles[p] for p in UNREC)
    check(t_u1.state["suggestion"] == "unrecognized"
          and t_u1.state["badge"] == "未识别 · 不处理"
          and t_u1.writable and t_u1.decision_combo is not None,
          "未识别组默认不处理且可人工修改")
    check(t_u2.state["decision"] == "none",
          "未识别组第二张默认不处理")
    # 第 11 项: 已评星/人工标记参与但值原样
    check(rating_of(lib, pids["ex3"]) == 2
          and rating_of(lib, pids["s2a"]) == 4
          and pick_val(lib, pids["s1c"]) == "pending"
          and pick_val(lib, pids["ek1"]) == "keep"
          and pick_val(lib, pids["ek2"]) == "pending"
          and pick_val(lib, pids["marked"]) == "reject"
          and pids["marked"] not in dlg._rows,
          "已 reject 不在候选; 已评星/人工标记参与且原值未动")
    # 点击缩略图复用查看器
    import app.ui.viewer as viewer_mod
    calls = []
    orig_viewer = viewer_mod.open_photo_viewer

    def fake_viewer(lib_, win_, pid_, ids_, **kw):
        calls.append((lib_, win_, int(pid_), [int(x) for x in ids_]))

    viewer_mod.open_photo_viewer = fake_viewer
    try:
        QTest.mouseClick(t_ex1.thumb_view, Qt.MouseButton.LeftButton)
        app.processEvents()
        QTest.mouseClick(t_u1.thumb_view, Qt.MouseButton.LeftButton)
        app.processEvents()
    finally:
        viewer_mod.open_photo_viewer = orig_viewer
    check(len(calls) == 2 and calls[0][2] == pids["ex1"]
          and set(calls[0][3]) == set(E1)
          and calls[1][2] == pids["unrec1"]
          and set(calls[1][3]) == set(UNREC),
          f"点击缩略图调用 open_photo_viewer(组内导航) ({calls})")
    if not FAILED["v"]:
        SHOTS_DIR.mkdir(parents=True, exist_ok=True)
        app.processEvents()
        dlg.grab().save(str(SHOTS_DIR /
                            "autoculldlg_dialog_light_1.0.png"))
    dlg.done(0)
    app.processEvents()

    # ---------- [1b] R2(C-03) 说明句括号构成(批次1验收修正) ----------
    print("[1b] C-03 说明句: 括号只写非零项; 都为 0 或未启用范围时不加括号")
    dlgC = AutoCullDialog(lib, win, ALL_IDS, win)
    dlgC.show()
    check(wait_plan(app, dlgC), "C-03 场景: 等待扫描结束")
    # ① 未启用日期范围: 不加括号(句子= v1.0.0 原句)
    dlgC._load_rows()
    app.processEvents()
    txt = dlgC.desc_lab.text()
    check("张不动。" in txt and "（其中拍摄日期" not in txt
          and "（其中无拍摄时间" not in txt,
          f"①未启用范围: 不加括号 ({txt})")
    # ② 只有 b(范围覆盖全部拍摄日期; 9 张 exact 组照片无 EXIF 拍摄时间)
    dlgC.set_date_range("2026-12-01", "2026-12-07", rescan=False)
    dlgC._load_rows()
    app.processEvents()
    txt = dlgC.desc_lab.text()
    check("（其中无拍摄时间 9 张）" in txt
          and "（其中拍摄日期在范围外" not in txt,
          f"②只有 b: 无拍摄时间 9 张 ({txt})")
    dlgC.done(0)
    app.processEvents()
    # ③ 只有 a / ④ 都为 0: 11 张都有 EXIF 拍摄时间的子集
    dated_ids = [pids[k] for k in ("s1a", "s1b", "s1c", "s2a", "s2b",
                                   "s2c", "unrec1", "unrec2", "solo1",
                                   "solo2", "marked")]
    dlgD = AutoCullDialog(lib, win, dated_ids, win)
    dlgD.show()
    check(wait_plan(app, dlgD), "C-03 场景: 子集扫描结束")
    dlgD.set_date_range("2026-12-06", "2026-12-06", rescan=False)
    dlgD._load_rows()
    app.processEvents()
    txt = dlgD.desc_lab.text()
    check("（其中拍摄日期在范围外 6 张）" in txt
          and "（其中无拍摄时间" not in txt,
          f"③只有 a: 范围外 6 张 ({txt})")
    # ④ 范围覆盖全部日期 → a=b=0 → 不加括号, 与 v1.0.0 原句相同
    dlgD.set_date_range("2026-12-01", "2026-12-07", rescan=False)
    dlgD._load_rows()
    app.processEvents()
    txt = dlgD.desc_lab.text()
    check("张不动。" in txt and "（其中拍摄日期" not in txt
          and "（其中无拍摄时间" not in txt,
          f"④a=b=0: 不加括号 ({txt})")
    dlgD.done(0)
    app.processEvents()

    # ---------- [9a] 重复组场景: 人工修改 + 应用 ----------
    print("[9a] 重复组场景: 人工改保留/不要/不处理(人工取舍最高优先) + 应用")
    dlg = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg.show()
    check(wait_plan(app, dlg) and wait_thumbs(app, dlg),
          "重复组场景: 等待扫描与缩略图")
    set_decision(app, dlg, pids["ex1"], "reject")   # 建议保留 → 人工不要
    set_decision(app, dlg, pids["ex2"], "keep")     # 建议不要 → 人工保留
    set_decision(app, dlg, pids["ex3"], "none")     # 建议不要 → 人工不处理
    t_ex1, t_ex2, t_ex3 = (dlg._tiles[p] for p in E1)
    check(t_ex1.state["override"] == "reject"
          and t_ex1.state["badge"] == "人工不要"
          and t_ex1.state["color"] == theme.RED
          and t_ex2.state["override"] == "keep"
          and t_ex2.state["badge"] == "人工保留"
          and t_ex2.state["color"] == theme.GREEN
          and t_ex3.state["override"] == "none"
          and t_ex3.state["badge"] == "人工不处理",
          "人工修改即时更新角标/色框(人工优先)")
    check(dlg._bottom_counts() == (4, 4, 0)
          and dlg.apply_btn.text() == "应用：保留 4 张、不要 4 张",
          f"人工修改后按钮计数更新 ({dlg._bottom_counts()}/"
          f"{dlg.apply_btn.text()})")
    dlg.apply_btn.click()
    app.processEvents()
    ap = (dlg.plan or {}).get("applied") or {}
    check(ap == {"keep": 4, "pending": 0, "reject": 4},
          f"applied={ap}")
    check(pick_val(lib, pids["ex1"]) == "reject"
          and pick_val(lib, pids["ex2"]) == "keep"
          and pick_val(lib, pids["ex3"]) == "",
          "重复组人工修改落库: ex1 reject, ex2 keep, ex3 不处理")
    check(pick_val(lib, pids["ey1"]) == "keep"
          and pick_val(lib, pids["ey2"]) == "reject"
          and pick_val(lib, pids["ey3"]) == "reject"
          and pick_val(lib, pids["ek3"]) == "reject"
          and pick_val(lib, pids["s1b"]) == "keep"
          and pick_val(lib, pids["s2a"]) == "keep",
          "其余组默认建议照常落库")
    check((dlg.plan or {}).get("keep", {}).get(pids["ex2"]) == REASON_MANUAL
          and (dlg.plan or {}).get("reject", {}).get(pids["ex1"])
          == REASON_MANUAL,
          "plan 记录人工原因 manual")
    check(rating_of(lib, pids["ex3"]) == 2
          and rating_of(lib, pids["s2a"]) == 4
          and pick_val(lib, pids["ek1"]) == "keep"
          and pick_val(lib, pids["ek2"]) == "pending"
          and pick_val(lib, pids["s1c"]) == "pending"
          and pick_val(lib, pids["marked"]) == "reject"
          and photo_count(lib) == 20,
          "原星级/人工 pick/已 reject 原样, 无删除(自动建议不可逆操作为零)")
    ent = undo_once(lib)
    check(ent.get("ok") and ent.get("n") == 8,
          f"一步撤销整批 8 张 (n={ent.get('n')})")
    after_undo = picks_all()
    check(all(after_undo[p] == "" for p in
              (pids["ex1"], pids["ex2"], pids["ex3"], pids["ey1"],
               pids["ey2"], pids["ey3"], pids["ek3"], pids["s1b"],
               pids["s2a"]))
          and after_undo[pids["ek1"]] == "keep"
          and after_undo[pids["ek2"]] == "pending"
          and after_undo[pids["s1c"]] == "pending"
          and pick_val(lib, pids["marked"]) == "reject",
          "撤销后应用批次还原, 预置人工标记保持原样")

    # ---------- [9b] 画面相似组场景: 人工修改 + 应用 ----------
    print("[9b] 画面相似组场景: 人工改保留/不要/待定 + 应用")
    dlg = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg.show()
    check(wait_plan(app, dlg) and wait_thumbs(app, dlg),
          "画面相似组场景: 等待扫描与缩略图")
    set_decision(app, dlg, pids["s1a"], "reject")   # 其余照片 → 人工不要
    set_decision(app, dlg, pids["s1b"], "none")     # 建议保留 → 人工不处理
    set_decision(app, dlg, pids["s2a"], "pending")  # 建议保留 → 人工待定
    set_decision(app, dlg, pids["s2b"], "keep")     # 其余照片 → 人工保留
    t_s1a, t_s1b = dlg._tiles[pids["s1a"]], dlg._tiles[pids["s1b"]]
    t_s2a, t_s2b = dlg._tiles[pids["s2a"]], dlg._tiles[pids["s2b"]]
    check(t_s1a.state["badge"] == "人工不要"
          and t_s1a.state["color"] == theme.RED
          and t_s1b.state["badge"] == "人工不处理"
          and t_s2a.state["badge"] == "人工待定"
          and t_s2a.state["color"] == theme.ORANGE
          and t_s2b.state["badge"] == "人工保留"
          and t_s2b.state["color"] == theme.GREEN,
          "相似组人工修改角标/色框正确")
    check(dlg._bottom_counts() == (3, 6, 1)
          and dlg.apply_btn.text() == "应用：保留 3 张、不要 6 张、待定 1 张",
          f"相似组人工修改后按钮计数 ({dlg._bottom_counts()}/"
          f"{dlg.apply_btn.text()})")
    dlg.apply_btn.click()
    app.processEvents()
    ap = (dlg.plan or {}).get("applied") or {}
    check(ap == {"keep": 3, "pending": 1, "reject": 6}, f"applied={ap}")
    check(pick_val(lib, pids["s1a"]) == "reject"
          and pick_val(lib, pids["s1b"]) == ""
          and pick_val(lib, pids["s2a"]) == "pending"
          and pick_val(lib, pids["s2b"]) == "keep"
          and pick_val(lib, pids["s1c"]) == "pending"
          and pick_val(lib, pids["s2c"]) == "",
          "画面相似组人工取舍落库, 其余非建议照片不写")
    check(rating_of(lib, pids["s2a"]) == 4
          and rating_of(lib, pids["ex3"]) == 2
          and pick_val(lib, pids["ek1"]) == "keep"
          and pick_val(lib, pids["ek2"]) == "pending"
          and pick_val(lib, pids["marked"]) == "reject"
          and photo_count(lib) == 20,
          "原星级/人工标记原样, 无删除")
    check((dlg.plan or {}).get("pending", {}).get(pids["s2a"])
          == REASON_MANUAL
          and (dlg.plan or {}).get("keep", {}).get(pids["s2b"])
          == REASON_MANUAL,
          "相似组人工选择记录 manual 原因")
    ent = undo_once(lib)
    check(ent.get("ok") and ent.get("n") == 10,
          f"相似组一步撤销 10 张 (n={ent.get('n')})")
    ok = all(pick_val(lib, p) == "" for p in
             (pids["s1a"], pids["s1b"], pids["s2a"], pids["s2b"],
              pids["ex1"], pids["ey1"], pids["ex2"], pids["ex3"],
              pids["ey2"], pids["ey3"], pids["ek3"]))
    check(ok and pick_val(lib, pids["s1c"]) == "pending"
          and pick_val(lib, pids["ek1"]) == "keep"
          and pick_val(lib, pids["ek2"]) == "pending",
          "撤销后恢复, 人工标记保持")

    # ---------- [9c] 未识别组场景: 逐张人工选择 + 应用 ----------
    print("[9c] 未识别组场景: 逐张人工选择待定/不要(覆盖默认/批量) + 应用")
    dlg = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg.show()
    check(wait_plan(app, dlg) and wait_thumbs(app, dlg),
          "未识别组场景: 等待扫描与缩略图")
    set_decision(app, dlg, pids["unrec1"], "pending")
    set_decision(app, dlg, pids["unrec2"], "reject")
    t_u1, t_u2 = dlg._tiles[pids["unrec1"]], dlg._tiles[pids["unrec2"]]
    check(t_u1.state["badge"] == "人工待定"
          and t_u1.state["color"] == theme.ORANGE
          and t_u2.state["badge"] == "人工不要"
          and t_u2.state["color"] == theme.RED,
          "未识别组逐张人工选择角标/色框正确")
    check(dlg._bottom_counts() == (4, 6, 1),
          f"未识别组人工修改后计数 ({dlg._bottom_counts()})")
    dlg.apply_btn.click()
    app.processEvents()
    ap = (dlg.plan or {}).get("applied") or {}
    check(ap == {"keep": 4, "pending": 1, "reject": 6}, f"applied={ap}")
    check(pick_val(lib, pids["unrec1"]) == "pending"
          and pick_val(lib, pids["unrec2"]) == "reject",
          "未识别组逐张人工选择落库")
    check((dlg.plan or {}).get("pending", {}).get(pids["unrec1"])
          == REASON_MANUAL
          and (dlg.plan or {}).get("reject", {}).get(pids["unrec2"])
          == REASON_MANUAL,
          "未识别组人工选择记录 manual 原因")
    ent = undo_once(lib)
    check(ent.get("ok") and ent.get("n") == 11,
          f"未识别组一步撤销 11 张 (n={ent.get('n')})")
    check(pick_val(lib, pids["unrec1"]) == ""
          and pick_val(lib, pids["unrec2"]) == "",
          "未识别组撤销还原")

    # 批量下拉 + 单张人工覆盖优先级
    dlg = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg.show()
    check(wait_plan(app, dlg) and wait_thumbs(app, dlg),
          "未识别组批量选择: 等待扫描与缩略图")
    idx = next(i for i in range(dlg.unrec_combo.count())
               if dlg.unrec_combo.itemData(i) == "pending")
    dlg.unrec_combo.setCurrentIndex(idx)
    app.processEvents()
    t_u1, t_u2 = dlg._tiles[pids["unrec1"]], dlg._tiles[pids["unrec2"]]
    check(t_u1.state["decision"] == "pending"
          and t_u2.state["decision"] == "pending"
          and "待定" in t_u1.state["badge"],
          "批量选待定即时反映到未识别缩略图角标")
    set_decision(app, dlg, pids["unrec1"], "reject")   # 单张覆盖批量
    check(dlg._bottom_counts() == (4, 6, 1)
          and dlg.apply_btn.text() == "应用：保留 4 张、不要 6 张、待定 1 张",
          f"单张人工选择优先于批量下拉 ({dlg._bottom_counts()}/"
          f"{dlg.apply_btn.text()})")
    dlg.apply_btn.click()
    app.processEvents()
    ap = (dlg.plan or {}).get("applied") or {}
    check(ap == {"keep": 4, "pending": 1, "reject": 6},
          f"批量+单张覆盖 applied={ap}")
    check(pick_val(lib, pids["unrec1"]) == "reject"
          and pick_val(lib, pids["unrec2"]) == "pending",
          "单张人工不要覆盖批量, 另一张按批量待定")
    check((dlg.plan or {}).get("pending", {}).get(pids["unrec2"])
          == "unrecognized"
          and (dlg.plan or {}).get("reject", {}).get(pids["unrec1"])
          == REASON_MANUAL,
          "未覆盖的按批量原因 unrecognized, 覆盖的记录 manual")
    undo_once(lib)
    check(pick_val(lib, pids["unrec1"]) == ""
          and pick_val(lib, pids["unrec2"]) == "",
          "批量+覆盖撤销还原")

    # ---------- [2] 不勾「建议不要」→ 只写 keep 不写 reject ----------
    print("[2] 不勾「建议不要」应用 → 只写 keep")
    dlg = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg.show()
    check(wait_plan(app, dlg) and wait_thumbs(app, dlg),
          "再次打开并等扫描/缩略图")
    dlg.dup_chk.setChecked(False)
    app.processEvents()
    check(dlg.apply_btn.text() == "应用：保留 4 张",
          f"取消勾选后应用文案 ({dlg.apply_btn.text()})")
    dlg.apply_btn.click()
    app.processEvents()
    check(not dlg.isVisible() and dlg.result() == int(
        QDialog.DialogCode.Accepted), "应用后对话框 Accepted 关闭")
    ap = (dlg.plan or {}).get("applied") or {}
    check(ap == {"keep": 4, "pending": 0, "reject": 0},
          f"dlg.plan['applied']={ap}")
    ok = all(pick_of(lib, p)[1] == "keep" for p in KEEPS)
    ok = ok and all(pick_of(lib, p)[1] == "" for p in REJECTS)
    check(ok, "库里只写 keep 4 张, reject 一张没写")
    check(pick_val(lib, pids["unrec1"]) == ""
          and pick_val(lib, pids["unrec2"]) == ""
          and rating_of(lib, pids["ex3"]) == 2
          and rating_of(lib, pids["s2a"]) == 4
          and pick_val(lib, pids["s1c"]) == "pending"
          and pick_val(lib, pids["ek1"]) == "keep"
          and pick_val(lib, pids["ek2"]) == "pending"
          and pick_val(lib, pids["marked"]) == "reject",
          "未识别/已评星/人工标记/已 reject 照片原样")
    ent = undo_once(lib)
    check(ent.get("label") == "自动预选" and ent.get("ok"),
          f"一步撤销 label=自动预选 ({ent.get('label')!r})")
    check(all(v == "" for p, v in picks_all().items()
              if p not in (pids["s1c"], pids["ek1"], pids["ek2"])),
          "撤销后候选还原为 ''(人工预置标记保持不变)")

    # ---------- [3] 全默认应用 → keep/reject 正确 + 一步撤销全还原 ----------
    print("[3] 全默认应用 → keep 4 + reject 5, 一步撤销全还原")
    dlg = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg.show()
    check(wait_plan(app, dlg) and wait_thumbs(app, dlg),
          "再次打开并等扫描结束")
    check(dlg.dup_chk.isChecked(), "新实例复选框仍默认勾选")
    dlg.apply_btn.click()
    app.processEvents()
    ap = (dlg.plan or {}).get("applied") or {}
    check(ap == {"keep": 4, "pending": 0, "reject": 5},
          f"applied={ap}")
    picks_now = picks_all()
    want = {p: "keep" for p in KEEPS}
    want.update({p: "reject" for p in REJECTS})
    check(all(picks_now[p] == v for p, v in want.items())
          and picks_now[pids["unrec1"]] == ""
          and picks_now[pids["unrec2"]] == ""
          and picks_now[pids["solo1"]] == ""
          and picks_now[pids["solo2"]] == ""
          and picks_now[pids["s1c"]] == "pending"
          and picks_now[pids["ek1"]] == "keep"
          and picks_now[pids["ek2"]] == "pending",
          "keep/reject 逐张正确, 未识别/单张/人工标记未动")
    check(pick_of(lib, pids["marked"]) == (0, "reject")
          and rating_of(lib, pids["ex3"]) == 2
          and rating_of(lib, pids["s2a"]) == 4
          and photo_count(lib) == 20,
          "已评星/已 reject 原样, 未删除任何照片")
    ent = undo_once(lib)
    check(ent.get("ok") and ent.get("n") == 9,
          f"一步撤销还原整批 9 张 (n={ent.get('n')})")
    check(all(picks_all()[p] == "" for p in KEEPS + REJECTS),
          "撤销后应用批次还原为 ''")
    check(pick_val(lib, pids["s1c"]) == "pending"
          and pick_val(lib, pids["ek1"]) == "keep"
          and pick_val(lib, pids["ek2"]) == "pending",
          "撤销后人工预置标记保持")

    # ---------- [4] 识别不到鸟: 批量标「待定」/ 标「不要」 ----------
    print("[4] 识别不到鸟选「待定」→ pick=pending")
    dlg = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg.show()
    check(wait_plan(app, dlg) and wait_thumbs(app, dlg), "等扫描结束")
    idx = next(i for i in range(dlg.unrec_combo.count())
               if dlg.unrec_combo.itemData(i) == "pending")
    dlg.unrec_combo.setCurrentIndex(idx)
    app.processEvents()
    check(dlg.apply_btn.text() ==
          "应用：保留 4 张、不要 5 张、待定 2 张",
          f"待定计入应用文案 ({dlg.apply_btn.text()})")
    dlg.apply_btn.click()
    app.processEvents()
    ap = (dlg.plan or {}).get("applied") or {}
    check(ap == {"keep": 4, "pending": 2, "reject": 5}, f"applied={ap}")
    check(pick_val(lib, pids["unrec1"]) == "pending"
          and pick_val(lib, pids["unrec2"]) == "pending",
          "应用后识别不到鸟两张 pick=pending")
    check(dlg.plan["pending"] == {pids["unrec1"]: "unrecognized",
                                  pids["unrec2"]: "unrecognized"},
          f"plan['pending'] 由界面按选择填写 ({dlg.plan['pending']})")
    ent = undo_once(lib)
    check(ent.get("ok"), "撤销")
    check(all(picks_all()[p] == "" for p in KEEPS + REJECTS + UNREC),
          "还原干净")
    print("[4b] 识别不到鸟选「不要」→ pick=reject")
    dlg = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg.show()
    check(wait_plan(app, dlg) and wait_thumbs(app, dlg), "等扫描结束")
    idx = next(i for i in range(dlg.unrec_combo.count())
               if dlg.unrec_combo.itemData(i) == "reject")
    dlg.unrec_combo.setCurrentIndex(idx)
    app.processEvents()
    check(dlg.apply_btn.text() == "应用：保留 4 张、不要 7 张",
          f"不要计入应用文案 ({dlg.apply_btn.text()})")
    dlg.apply_btn.click()
    app.processEvents()
    check(pick_val(lib, pids["unrec1"]) == "reject"
          and pick_val(lib, pids["unrec2"]) == "reject",
          "应用后识别不到鸟两张 pick=reject")
    undo_once(lib)
    check(all(picks_all()[p] == "" for p in KEEPS + REJECTS + UNREC),
          "还原干净")

    # ---------- [5] 取消 → 零写入 ----------
    print("[5] 取消 → 不写任何标记")
    before = picks_all()
    dlg = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg.show()
    check(wait_plan(app, dlg) and wait_thumbs(app, dlg), "等扫描结束")
    dlg.cancel_btn.click()
    app.processEvents()
    check(not dlg.isVisible() and dlg.plan is None,
          "取消后对话框关闭且 plan 为空")
    check(picks_all() == before, "库里一张都没动")

    # ---------- 三场景对话框截图(浅色 100%, 主进程直接抓) ----------
    # 放在第 14 项保护场景(会额外写 PZ 记录)之前, 保证未识别组两张都展示
    check(grab_scenario_shots(app, win, lib, pids, ("light", "1.0")),
          "三场景截图缩略图全部加载成功")

    # ---------- [6] 过片窗口状态行 ----------
    print("[6] 过片窗口状态行文字(数字取 dlg.plan)")
    from app.ui import auto_cull_dialog as acd_mod
    from app.ui.cull_dialog import CullDialog

    cull = CullDialog(lib, win, ALL_IDS)
    cull.show()
    cull.setWindowState(Qt.WindowState.WindowNoState)
    cull.resize(1280, 820)
    app.processEvents()
    check(hasattr(cull, "btn_auto") and cull.btn_auto.isVisible(),
          "过片窗口有「自动预选…」按钮")

    applied_holder = {"applied": {"keep": 4, "pending": 0, "reject": 4},
                      "protected_note": ""}

    class StubDlg:
        def __init__(self, lib_, win_, ids_, parent=None):
            self.plan = {"applied": dict(applied_holder["applied"])}
            note = applied_holder.get("protected_note") or ""
            if note:
                self.plan["protected_note"] = note
                self.plan["protected_skipped"] = 1

        def exec(self):
            return QDialog.DialogCode.Accepted

    orig_cls = acd_mod.AutoCullDialog
    try:
        acd_mod.AutoCullDialog = StubDlg   # _auto_preselect 在调用时导入
        applied_holder["applied"] = {"keep": 4, "pending": 0, "reject": 4}
        cull._auto_preselect()
        app.processEvents()
        check(cull.status_lab.text() ==
              "自动预选已应用：保留 4 · 不要 4（可 Ctrl+Z 撤销）",
              f"状态行=保留/不要 ({cull.status_lab.text()!r})")
        applied_holder["applied"] = {"keep": 4, "pending": 1, "reject": 4}
        cull._auto_preselect()
        app.processEvents()
        check(cull.status_lab.text() ==
              "自动预选已应用：保留 4 · 待定 1 · 不要 4（可 Ctrl+Z 撤销）",
              f"状态行含待定 ({cull.status_lab.text()!r})")
        applied_holder["applied"] = {"keep": 4, "pending": 0, "reject": 3}
        applied_holder["protected_note"] = "1 张被保护照片已跳过，需手动确认"
        cull._auto_preselect()
        app.processEvents()
        check(cull.status_lab.text() ==
              "自动预选已应用：保留 4 · 不要 3（可 Ctrl+Z 撤销）"
              " · 1 张被保护照片已跳过，需手动确认",
              f"状态行含保护跳过汇总 ({cull.status_lab.text()!r})")
    finally:
        acd_mod.AutoCullDialog = orig_cls
    cull.done(0)
    app.processEvents()

    # ---------- [7] 可用照片归零保护: 批量只跳过会归零的 reject ----------
    print("[7] 批量归零保护: 跳过会令鸟种无可用照片的 reject + 汇总提示")
    # 额外 species 记录(rank=1): PR/PV 只在 ex2 上; PY 在 ey2/ey3 上
    # —— 完全相同组 E1 建议保留 ex1、reject ex2/ex3: reject ex2 会让
    # PR/PV 归零 → 应跳过 ex2; E2 建议保留 ey1、reject ey2/ey3: PY 两张
    # 同批 reject → 整体判断跳过其一(ey2), 放行 ey3。
    for code, cn, en in (("PR", "保护鸟P", "Protect P"),
                         ("PV", "保护鸟V", "Protect V"),
                         ("PY", "保护鸟Y", "Protect Y")):
        lib.conn.execute(
            "INSERT OR IGNORE INTO species(code,cn,en) VALUES(?,?,?)",
            (code, cn, en))
    for pid, code in ((pids["ex2"], "PR"), (pids["ex2"], "PV"),
                      (pids["ey2"], "PY"), (pids["ey3"], "PY")):
        lib.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,"
            "source) VALUES(?,?,?,?,?)", (pid, code, 1, 0.9, "manual"))
    lib.conn.commit()
    dlg_p = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg_p.show()
    check(wait_plan(app, dlg_p) and wait_thumbs(app, dlg_p),
          "保护场景: 等扫描结束")
    check(set(dlg_p._plan["reject"]) ==
          {pids["ex2"], pids["ex3"], pids["ey2"], pids["ey3"],
           pids["ek3"]},
          f"应用前计划 reject=5 张 ({sorted(dlg_p._plan['reject'])})")
    dlg_p.apply_btn.click()
    app.processEvents()
    plan_p = dlg_p.plan or {}
    skipped_p = plan_p.get("protected_ids") or []
    check(plan_p.get("protected_skipped") == 2 and len(skipped_p) == 2,
          f"保护跳过 2 张 (got {plan_p.get('protected_skipped')}/"
          f"{skipped_p})")
    check(pids["ex2"] in skipped_p and (pids["ey2"] in skipped_p
                                        or pids["ey3"] in skipped_p),
          f"跳过 ex2(PR/PV 唯一可用) 与 ey 其一(PY 同批归零) "
          f"(got {skipped_p})")
    check(set(r["code"] for r in plan_p.get("protected_risks") or [])
          == {"PR", "PV", "PY"},
          f"保护风险鸟种=PR/PV/PY "
          f"(got {[r['code'] for r in plan_p.get('protected_risks') or []]})")
    check(plan_p.get("applied") == {"keep": 4, "pending": 0, "reject": 3},
          f"实际应用 keep 4 / reject 3 (got {plan_p.get('applied')})")
    check(plan_p.get("protected_note") == "2 张被保护照片已跳过，需手动确认",
          f"汇总提示文案 ({plan_p.get('protected_note')!r})")
    check(pick_val(lib, pids["ex2"]) == ""
          and pick_val(lib, pids["ex3"]) == "reject"
          and pick_val(lib, pids["ek3"]) == "reject"
          and pick_val(lib, pids["ex1"]) == "keep"
          and pick_val(lib, pids["ey1"]) == "keep",
          "落库: ex2 未标(保护), ex3/ek3 reject, keep 正常")
    check(pick_val(lib, pids["ey2"]) == ""
          and pick_val(lib, pids["ey3"]) == "reject"
          or pick_val(lib, pids["ey2"]) == "reject"
          and pick_val(lib, pids["ey3"]) == "",
          "PY 两张同批 reject 只跳过其一(另一张仍 reject)")
    for code in ("PR", "PV", "PY"):
        r = lib.conn.execute(
            "SELECT COUNT(DISTINCT v.photo_id) c FROM v_records v "
            "JOIN photos p ON p.id=v.photo_id "
            "WHERE v.rank=1 AND v.eff_code=? "
            "AND IFNULL(p.pick,'') <> 'reject'", (code,)).fetchone()["c"]
        check(r >= 1, f"{code} 仍至少 1 张可用照片 (got {r})")
    check(rating_of(lib, pids["ex3"]) == 2
          and rating_of(lib, pids["s2a"]) == 4
          and pick_val(lib, pids["ek1"]) == "keep"
          and pick_val(lib, pids["ek2"]) == "pending"
          and pick_val(lib, pids["s1c"]) == "pending"
          and pick_val(lib, pids["marked"]) == "reject",
          "保护场景: 原星级/人工 pick 仍原样")
    ent = undo_once(lib)
    check(ent.get("ok") and ent.get("n") == 7,
          f"撤销整批(keep4+reject3) 还原 7 张 (n={ent.get('n')})")
    check(all(pick_of(lib, pids[k])[1] == ""
              for k in ("ex1", "ex2", "ex3", "ey1", "ey2", "ey3", "ek3")),
          "撤销后保护场景恢复未标记")

    # pending 不减少可用照片数 → 不因本规则跳过(即使是某鸟种唯一照片)
    lib.conn.execute(
        "INSERT OR IGNORE INTO species(code,cn,en) VALUES('PZ','保护鸟Z',"
        "'Protect Z')")
    lib.conn.execute(
        "INSERT INTO records(photo_id,species_code,rank,confidence,source) "
        "VALUES(?,?,?,?,?)", (pids["unrec1"], "PZ", 1, 0.9, "manual"))
    lib.conn.commit()

    class _Lab:
        def __init__(self):
            self.text = ""
            self.vis = False

        def setText(self, s):
            self.text = s

        def setVisible(self, v):
            self.vis = bool(v)

    class _DStub:
        def __init__(self, plan):
            self.lib = lib
            self._plan = plan
            self.dup_chk = type("C", (), {"isChecked": lambda s: True})()
            self.unrec_combo = type("U", (), {"currentData": lambda s: "none"})()
            self.note_lab = _Lab()
            self.plan = None
            self.accepted = False

        def accept(self):
            self.accepted = True

    st = _DStub({"keep": {}, "reject": {},
                 "pending": {pids["unrec1"]: "unrecognized"},
                 "manual": [], "unrecognized": [], "singles": 0})
    AutoCullDialog._apply(st)
    check(st.accepted and pick_val(lib, pids["unrec1"]) == "pending"
          and st.plan.get("applied") == {"keep": 0, "pending": 1,
                                          "reject": 0}
          and st.plan.get("protected_skipped") == 0,
          f"pending 不触发保护、正常落标 (picked="
          f"{pick_val(lib, pids['unrec1'])}, "
          f"applied={st.plan and st.plan.get('applied')})")
    undo_once(lib)

    # 收尾
    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.close()


def grab_scenario_shots(app, win, lib, pids, theme_scale):
    """分别用重复组/画面相似组/未识别组范围的 id 打开对话框并截图。"""
    from PySide6.QtTest import QTest
    from app.ui.auto_cull_dialog import AutoCullDialog
    theme_name, scale = theme_scale
    shots = {
        "exact": [pids["ex1"], pids["ex2"], pids["ex3"]],
        "similar": [pids["s1a"], pids["s1b"], pids["s1c"]],
        "unrecognized": [pids["unrec1"], pids["unrec2"]],
    }
    all_ok = True
    for scenario, ids in shots.items():
        dlg = AutoCullDialog(lib, win, ids, win)
        dlg.show()
        wait_plan(app, dlg)
        wait_thumbs(app, dlg)
        loaded = all(t.thumb_view.loaded for t in dlg._tiles.values())
        all_ok = all_ok and loaded and bool(dlg._tiles)
        if not loaded:
            print(f"  ! 场景截图 {scenario} 缩略图未全部加载", flush=True)
        dlg.move(60, 60)
        app.processEvents()
        SHOTS_DIR.mkdir(parents=True, exist_ok=True)
        dlg.grab().save(str(SHOTS_DIR / (
            f"autoculldlg_{scenario}_{theme_name}_{scale}.png")))
        dlg.done(0)
        app.processEvents()
    return all_ok


def settle_before_exit():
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


def run_shot(app, theme_name, scale):
    """子进程截图模式: 建夹具 → 打开对话框等扫描/缩略图 → grab 保存 → 清理。"""
    from PySide6.QtWidgets import QApplication, QWidget
    from app import i18n, theme
    from app.ui.auto_cull_dialog import AutoCullDialog

    i18n.set_lang("zh")
    theme.apply_theme(app, theme_name)
    lib, pids = build_fixture()
    win = QWidget()
    win.show()
    app.processEvents()
    dlg = AutoCullDialog(lib, win, list(pids.values()), win)
    dlg.show()
    ok = (wait_plan(app, dlg) and wait_thumbs(app, dlg)
          and all(t.thumb_view.loaded for t in dlg._tiles.values()))
    dlg.move(60, 60)
    app.processEvents()
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    dlg.grab().save(str(SHOTS_DIR /
                        f"autoculldlg_dialog_{theme_name}_{scale}.png"))
    dlg.done(0)
    win.close()
    app.processEvents()
    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.close()
    return ok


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
            ok = run_shot(app, theme_name, scale)
        finally:
            settle_before_exit()
            cleanup()
        sys.exit(0 if ok else 1)

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QWidget
    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")
    win = QWidget()
    win.show()
    try:
        run(app, win)
    finally:
        settle_before_exit()
        cleanup()

    # 全场景对话框预览态截图: 100%/150% × 浅/深, 子进程跑
    # (QT_SCALE_FACTOR 必须在 QApplication 创建前生效; 浅色 100% 主进程已截)
    for theme_name, scale in (("dark", "1.0"), ("light", "1.5"),
                              ("dark", "1.5")):
        env = dict(os.environ, PYTHONIOENCODING="utf-8",
                   QT_SCALE_FACTOR=scale)
        r = subprocess.run([sys.executable, "-X", "utf8",
                            str(Path(__file__)), "--shot", theme_name,
                            scale], env=env, cwd=str(PROJ),
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=300)
        check(r.returncode == 0,
              f"截图子进程 {theme_name}/{scale} (rc={r.returncode} "
              f"{(r.stdout or '')[-200:] if r.returncode else ''}"
              f"{(r.stderr or '')[-300:] if r.returncode else ''})")
    shots = sorted(SHOTS_DIR.glob("autoculldlg_*.png")) \
        if SHOTS_DIR.exists() else []
    print(f"  · 截图 {len(shots)} 张: " + ", ".join(p.name for p in shots))
    want = ["autoculldlg_dialog_light_1.0.png",
            "autoculldlg_dialog_dark_1.0.png",
            "autoculldlg_dialog_light_1.5.png",
            "autoculldlg_dialog_dark_1.5.png",
            "autoculldlg_exact_light_1.0.png",
            "autoculldlg_similar_light_1.0.png",
            "autoculldlg_unrecognized_light_1.0.png"]
    missing = [n for n in want if not (SHOTS_DIR / n).exists()]
    check(not missing and len(shots) >= 7,
          f"对话框/三场景截图齐备(7 张) missing={missing}")

    print(f"\n共 {FAILED['n']} 条断言")
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
