# -*- coding: utf-8 -*-
"""自动预选对话框验证(2026-12-19 重做后; 真实窗口、真平台, 非 offscreen):
· 夹具库(自建自删): 2 个完全相同组(各 3 张) + 2 个画面相似组(各 3 张,
  美学不同, 哈希按 16 位 hex 直接标定: 组内 ≤8、组间与对其余照片 >8) +
  1 张识别不到鸟 + 2 张单张 + 1 张已有星级(4★) + 1 张已有「不要」标记
  ——后两张不在候选, 应用前后都必须原样;
· 打开 AutoCullDialog 等后台查重线程结束 → 断言各分区数字/文案: 重复
  4 组(完全相同 2 / 画面相似 2)、建议保留 4 张(2/2)、完全相同组其余
  4 张复选框默认勾选、识别不到鸟默认「不处理」、请手动选择行隐藏、
  单张 2 张; 底部「应用：保留 4 张、不要 4 张」;
· 不勾「建议不要」应用 → 只写 keep 不写 reject; 全默认应用 → keep/
  reject 逐张正确, MarkUndo 一步撤销全部还原; 识别不到鸟选「标待定」
  → 应用后 pick=pending; 选「标不要」→ reject; 取消 → 零写入;
· V3 端到端一致性: 同一夹具库上 DupDialog(app/ui/dup_dialog.py) 的
  _groups 与自动预选的 load_duplicate_groups 结果逐组 (kind, ids, keep)
  完全相同, 且 plan 每组建议保留的 pid == DupDialog 里该组的 keep;
· 过片窗口状态行: 应用成功后「自动预选已应用：保留 a · 不要 b（可
  Ctrl+Z 撤销）」(Stub 注入, 数字取 dlg.plan["applied"]);
· 截图: 对话框预览态 浅/深主题 × 100%/150%(子进程 --shot,QT_SCALE_
  FACTOR), 目录默认 data/_accept/shots, 可用环境变量 AUTO_CULL_SHOTS_DIR
  覆盖(存仓库外证据目录时设它)。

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
    # 完全相同组 E1: 同内容三份(字节相同 → 同 file_hash), 最早导入保留
    ex_src = save(blue(0))
    for name, added in (("ex1", "2026-12-01 08:00:00"),
                        ("ex2", "2026-12-02 08:00:00"),
                        ("ex3", "2026-12-03 08:00:00")):
        p = ex_src if name == "ex1" else LIB_DIR / f"ex_copy_{name}.jpg"
        if name != "ex1":
            shutil.copyfile(ex_src, p)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 400, 300, bid)
        lib.conn.execute("UPDATE photos SET added_at=? WHERE id=?",
                         (added, pid))
        lib.add_records(pid, [{"species_code": code, "confidence": 0.9}])
        lib.conn.execute("UPDATE photos SET phash='1111111111111111' "
                         "WHERE id=?", (pid,))
        pids[name] = pid
    # 完全相同组 E2: 另一内容三份
    ex2_src = save(blue(60))
    for name, added in (("ey1", "2026-12-01 09:00:00"),
                        ("ey2", "2026-12-02 09:00:00"),
                        ("ey3", "2026-12-03 09:00:00")):
        p = ex2_src if name == "ey1" else LIB_DIR / f"ey_copy_{name}.jpg"
        if name != "ey1":
            shutil.copyfile(ex2_src, p)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 400, 300, bid)
        lib.conn.execute("UPDATE photos SET added_at=? WHERE id=?",
                         (added, pid))
        lib.add_records(pid, [{"species_code": code, "confidence": 0.9}])
        lib.conn.execute("UPDATE photos SET phash='2222222222222222' "
                         "WHERE id=?", (pid,))
        pids[name] = pid
    # 画面相似组 S1(哈希在 byte7, 组内距离 ≤6; 美学 8.5 者保留)
    for name, sh, ph, aes in (
            ("s1a", 0, "00000000000000ff", 6.0),
            ("s1b", 1, "00000000000000f0", 8.5),
            ("s1c", 2, "000000000000003f", None)):
        pids[name] = add(save(scene(sh)), f"2026-12-05 08:0{sh}:00",
                         phash=ph, aes=aes)
    # 画面相似组 S2(哈希在 byte0, 组内距离 ≤4; 美学 7.0 者保留;
    # fc(6bit) 保证与 S1 各成员的跨组距离 >8)
    for name, sh, ph, aes in (
            ("s2a", 0, "ff00000000000000", 7.0),
            ("s2b", 1, "fc00000000000000", 5.0),
            ("s2c", 2, "3f00000000000000", None)):
        pids[name] = add(save(scene(sh, (120, 40, 90))),
                         f"2026-12-05 09:0{sh}:00", phash=ph, aes=aes)
    # 识别不到鸟(无识别记录) + 两张单张
    pids["unrec"] = add(save(scene(10, (140, 140, 30))),
                        "2026-12-06 08:00:00", phash="5555555555555555",
                        with_code=False)
    pids["solo1"] = add(save(scene(20, (90, 90, 200))),
                        "2026-12-06 08:01:00", phash="aaaaaaaaaaaaaaaa")
    pids["solo2"] = add(save(scene(30, (200, 120, 30))),
                        "2026-12-06 08:02:00", phash="3333333333333333")
    # 已有星级 / 已有「不要」标记(不在候选, 应用前后必须原样)
    pids["rated"] = add(save(scene(40, (60, 160, 160))),
                        "2026-12-06 08:03:00", phash="6666666666666666")
    lib.set_rating([pids["rated"]], 4)
    pids["marked"] = add(save(scene(50, (160, 60, 160))),
                         "2026-12-06 08:04:00", phash="9999999999999999")
    lib.set_pick([pids["marked"]], "reject")
    lib.conn.commit()

    # 距离自检: 组内 ≤8, 其余两两 >8(夹具设计错了立刻炸)
    from app.core.phash import hamming
    s1 = ["00000000000000ff", "00000000000000f0", "000000000000003f"]
    s2 = ["ff00000000000000", "fc00000000000000", "3f00000000000000"]
    others = ["1111111111111111", "2222222222222222", "5555555555555555",
              "aaaaaaaaaaaaaaaa", "3333333333333333", "6666666666666666",
              "9999999999999999"]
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


# ---------- 主验证流 ----------
def run(app, win):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog
    from app import i18n
    from app.core.auto_cull import (REASON_EXACT_DUP, REASON_EXACT_KEEP,
                                    REASON_SIMILAR_KEEP)
    from app.core.dup_rules import load_duplicate_groups
    from app.ui.auto_cull_dialog import AutoCullDialog
    from app.ui.dup_dialog import DupDialog

    i18n.set_lang("zh")
    lib, pids = build_fixture()
    CANDS = [pids[k] for k in ("ex1", "ex2", "ex3", "ey1", "ey2", "ey3",
                               "s1a", "s1b", "s1c", "s2a", "s2b", "s2c",
                               "unrec", "solo1", "solo2")]
    ALL_IDS = list(pids.values())      # 过片入口传整段范围(含已处理的)
    KEEPS = [pids["ex1"], pids["ey1"], pids["s1b"], pids["s2a"]]
    REJECTS = [pids["ex2"], pids["ex3"], pids["ey2"], pids["ey3"]]

    def picks():
        """15 张候选此刻的 pick(已有「不要」标记那张不在候选, 不在此列)。"""
        return {p: pick_of(lib, p)[1] for p in CANDS}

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
    check(len(dup._groups) == 4
          and sum(1 for g in dup._groups if g["kind"] == "exact") == 2,
          "夹具恰好 4 组: 完全相同 2 + 画面相似 2")
    # 打开自动预选(真实后台线程路径), plan 的每组建议保留 == DupDialog 的 keep
    dlg0 = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg0.show()
    check(wait_plan(app, dlg0), "自动预选后台查重线程结束")
    plan0 = dlg0._plan
    dup_by_ids = {tuple(g["ids"]): g for g in dup._groups}
    ok_keep = True
    for g in dlg0._proc_groups:
        dg = dup_by_ids.get(tuple(g["ids"]))
        if dg is None or plan0["keep"].get(dg["keep"]) is None:
            ok_keep = False
    check(ok_keep and len(dlg0._proc_groups) == 4,
          "plan 每组建议保留的 pid == DupDialog 该组的 keep")
    check(plan0["keep"] == {pids["ex1"]: REASON_EXACT_KEEP,
                            pids["ey1"]: REASON_EXACT_KEEP,
                            pids["s1b"]: REASON_SIMILAR_KEEP,
                            pids["s2a"]: REASON_SIMILAR_KEEP},
          f"keep 集合与原因正确 (got {plan0['keep']})")
    check(plan0["reject"] == {p: REASON_EXACT_DUP for p in REJECTS},
          f"exact 组其余 4 张进 reject (got {plan0['reject']})")
    check(plan0["unrecognized"] == [pids["unrec"]]
          and plan0["singles"] == 2 and plan0["manual"] == []
          and plan0["skipped_groups"] == 0,
          "unrecognized=1 · singles=2 · 无 manual · 无跳过组")
    dlg0.done(0)
    dup.close()
    app.processEvents()

    # ---------- [1] 打开对话框: 分区数字与默认值 ----------
    print("[1] 分区预览数字 / 复选框与下拉默认值")
    dlg = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg.show()
    check(wait_plan(app, dlg), "等待后台线程结束(数字就绪)")
    check(dlg.busy_lab.text() == "正在查找重复组…"
          and not dlg.busy_lab.isVisible(), "等待态文案(结束后隐藏)")
    check("还没打星、没标记的 15 张" in dlg.desc_lab.text()
          and "已有星级/标记的 2 张不动" in dlg.desc_lab.text(),
          f"①说明行 15/2 ({dlg.desc_lab.text()})")
    check("重复组 4 组" in dlg.grp_lab.text()
          and "完全相同 2 组" in dlg.grp_lab.text()
          and "画面相似 2 组" in dlg.grp_lab.text()
          and "建议保留 4 张" in dlg.grp_lab.text()
          and "完全相同 2 张" in dlg.grp_lab.text()
          and "画面相似 2 张" in dlg.grp_lab.text(),
          f"③重复组行数字 ({dlg.grp_lab.text()})")
    check(dlg.dup_chk.isVisible() and dlg.dup_chk.isChecked()
          and "完全相同组的其余照片 4 张" in dlg.dup_chk.text()
          and "（可在查重取舍里逐组复核）" in dlg.dup_chk.text(),
          f"③不要复选框默认勾选 ({dlg.dup_chk.text()})")
    check(dlg.sim_lab.isVisible() and "留给你决定" in dlg.sim_lab.text(),
          "③画面相似组其余照片=留给你决定")
    check(dlg.unrec_lab.isVisible()
          and "识别不到鸟的照片 1 张" in dlg.unrec_lab.text()
          and "未能识别不等于没有价值" in dlg.unrec_lab.text(),
          f"③识别不到鸟行 ({dlg.unrec_lab.text()})")
    check(dlg.unrec_combo.currentData() == "none"
          and dlg.unrec_combo.currentText() == "不处理",
          "③识别不到鸟默认「不处理」")
    check(not dlg.manual_lab.isVisible(), "③请手动选择行隐藏(h=0)")
    check(dlg.singles_lab.isVisible() and "单张照片 2 张" in
          dlg.singles_lab.text(), f"③单张行 ({dlg.singles_lab.text()})")
    check(dlg.apply_btn.text() == "应用：保留 4 张、不要 4 张"
          and dlg.apply_btn.isEnabled() and not dlg.empty_lab.isVisible(),
          f"④应用按钮 ({dlg.apply_btn.text()})")
    # 高度贴合内容(2026-12-19 续修): 固定宽 620, 高度自适应, 不大片空白
    check(dlg.width() == 620 and 240 <= dlg.height() <= 500,
          f"③高度贴合内容 ({dlg.width()}x{dlg.height()})")
    if not FAILED["v"]:
        SHOTS_DIR.mkdir(parents=True, exist_ok=True)
        app.processEvents()
        dlg.grab().save(str(SHOTS_DIR / "autoculldlg_dialog_light_1.0.png"))

    # ---------- [2] 不勾「建议不要」→ 只写 keep 不写 reject ----------
    print("[2] 不勾「建议不要」应用 → 只写 keep")
    dlg.dup_chk.setChecked(False)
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
    check(pick_of(lib, pids["unrec"])[1] == ""
          and pick_of(lib, pids["rated"]) == (4, "")
          and pick_of(lib, pids["marked"])[1] == "reject",
          "识别不到鸟/已有星级/已有标记三张原样")
    ent = undo_once(lib)
    check(ent.get("label") == "自动预选" and ent.get("ok"),
          f"一步撤销 label=自动预选 ({ent.get('label')!r})")
    check(all(v == "" for v in picks().values()),
          "撤销后候选全部还原为 ''")

    # ---------- [3] 全默认应用 → keep/reject 正确 + 一步撤销全还原 ----------
    print("[3] 全默认应用 → keep 4 + reject 4, 一步撤销全还原")
    dlg = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg.show()
    check(wait_plan(app, dlg), "再次打开并等扫描结束")
    check(dlg.dup_chk.isChecked(), "新实例复选框仍默认勾选")
    dlg.apply_btn.click()
    app.processEvents()
    ap = (dlg.plan or {}).get("applied") or {}
    check(ap == {"keep": 4, "pending": 0, "reject": 4},
          f"applied={ap}")
    picks_now = picks()
    want = {p: "keep" for p in KEEPS}
    want.update({p: "reject" for p in REJECTS})
    check(all(picks_now[p] == v for p, v in want.items())
          and picks_now[pids["unrec"]] == ""
          and picks_now[pids["solo1"]] == ""
          and picks_now[pids["solo2"]] == "",
          f"keep/reject 逐张正确, 识别不到鸟与单张未动 ({len(want)} 张)")
    check(pick_of(lib, pids["rated"]) == (4, "")
          and pick_of(lib, pids["marked"])[1] == "reject",
          "已有星级/已有标记的两张保持不变")
    ent = undo_once(lib)
    check(ent.get("ok") and ent.get("n") == 8,
          f"一步撤销还原整批 8 张 (n={ent.get('n')})")
    check(all(v == "" for v in picks().values()),
          "撤销后全部还原为应用前的值('')")

    # ---------- [4] 识别不到鸟: 标「待定」/ 标「不要」 ----------
    print("[4] 识别不到鸟选「待定」→ pick=pending")
    dlg = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg.show()
    check(wait_plan(app, dlg), "等扫描结束")
    idx = next(i for i in range(dlg.unrec_combo.count())
               if dlg.unrec_combo.itemData(i) == "pending")
    dlg.unrec_combo.setCurrentIndex(idx)
    check(dlg.apply_btn.text() == "应用：保留 4 张、不要 4 张、待定 1 张",
          f"待定计入应用文案 ({dlg.apply_btn.text()})")
    dlg.apply_btn.click()
    app.processEvents()
    ap = (dlg.plan or {}).get("applied") or {}
    check(ap == {"keep": 4, "pending": 1, "reject": 4}, f"applied={ap}")
    check(picks()[pids["unrec"]] == "pending",
          "应用后识别不到鸟那张 pick=pending")
    check(dlg.plan["pending"] == {pids["unrec"]: "unrecognized"},
          f"plan['pending'] 由界面按选择填写 ({dlg.plan['pending']})")
    ent = undo_once(lib)
    check(ent.get("ok"), "撤销")
    check(all(v == "" for v in picks().values()),
          "还原干净")
    print("[4b] 识别不到鸟选「不要」→ pick=reject")
    dlg = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg.show()
    check(wait_plan(app, dlg), "等扫描结束")
    idx = next(i for i in range(dlg.unrec_combo.count())
               if dlg.unrec_combo.itemData(i) == "reject")
    dlg.unrec_combo.setCurrentIndex(idx)
    check(dlg.apply_btn.text() == "应用：保留 4 张、不要 5 张",
          f"不要计入应用文案 ({dlg.apply_btn.text()})")
    dlg.apply_btn.click()
    app.processEvents()
    check(picks()[pids["unrec"]] == "reject",
          "应用后识别不到鸟那张 pick=reject")
    undo_once(lib)
    check(all(v == "" for v in picks().values()),
          "还原干净")

    # ---------- [5] 取消 → 零写入 ----------
    print("[5] 取消 → 不写任何标记")
    before = picks()
    dlg = AutoCullDialog(lib, win, ALL_IDS, win)
    dlg.show()
    check(wait_plan(app, dlg), "等扫描结束")
    dlg.cancel_btn.click()
    app.processEvents()
    check(not dlg.isVisible() and dlg.plan is None,
          "取消后对话框关闭且 plan 为空")
    check(picks() == before, "库里一张都没动")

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

    applied_holder = {"applied": {"keep": 4, "pending": 0, "reject": 4}}

    class StubDlg:
        def __init__(self, lib_, win_, ids_, parent=None):
            self.plan = {"applied": dict(applied_holder["applied"])}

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
    finally:
        acd_mod.AutoCullDialog = orig_cls
    cull.done(0)
    app.processEvents()

    # 收尾
    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.close()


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
    """子进程截图模式: 建夹具 → 打开对话框等扫描完 → grab 保存 → 清理。"""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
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
    ok = wait_plan(app, dlg)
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

    # 4 组对话框预览态截图: 100%/150% × 浅/深, 子进程跑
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
    check(len(shots) >= 4, "对话框预览态截图 ≥4 张(100%/150% × 浅/深)")

    print(f"\n共 {FAILED['n']} 条断言")
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
