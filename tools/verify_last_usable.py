# -*- coding: utf-8 -*-
"""「最后一张可用照片」防误标/误删保护验证(2026-12-19 整改):
· 口径: 可用照片 = pick != 'reject'(keep/pending/未标记 均可用; reject
  不可用); 鸟种取 v_records.rank=1 的 eff_code; 按不同 photo_id 去重
  (不数 records 行); 一张照片关联多鸟种分别判断;
· reject(打标) 判断「可用照片归零」; delete(删除) 判断「该鸟种照片
  总数归零」(删后仍有 reject 照片不触发; 全部照片都删才触发);
· 主动打标入口(只 reject 触发; pending/keep 不触发):
  PhotoViewer._pick / _note_commit、CullDialog._set_pick、
  CompareDialog._pick、Timeline SelectBar._mark_apply / _apply_mark_ids、
  DupDialog._mark_drop: 唯一可用照片标 reject 弹提醒、取消不落标;
  pending 正常落标不弹; 非唯一不弹; 撤销不触发;
· 三个删除入口: PhotoViewer._remove_photo、SelectBar._batch_remove_ids、
  DupDialog._remove_dropped: 唯一照片删除弹提醒、取消不删; 非唯一不弹;
· 事务内复核: 确认后状态变化出现未确认风险 → 中止不写;
· 撤销(含 MarkUndo 无 restore_mark_snapshot 的 set_pick 回退路径)不触发。

自包含: 临时库放 data/_accept/_last_usable_check, 结束整个删除。不跑模型。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_last_usable.py
"""
from __future__ import annotations

import shutil
import sys
import time
from contextlib import contextmanager
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_accept" / "_last_usable_check"
FAILED = {"v": False, "n": 0}


def check(cond, msg):
    FAILED["n"] += 1
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def _pick_of(lib, pid):
    r = lib.conn.execute("SELECT pick FROM photos WHERE id=?",
                         (pid,)).fetchone()
    return (r["pick"] or "") if r else "<gone>"


def exists(lib, pid):
    return lib.conn.execute("SELECT COUNT(*) c FROM photos WHERE id=?",
                            (pid,)).fetchone()["c"] == 1


@contextmanager
def mock_question(return_value=None, recorder=None, raise_on_call=False,
                  dynamic=None):
    from PySide6.QtWidgets import QMessageBox
    orig = QMessageBox.question

    def fake(parent, title, body, *a, **k):
        if recorder is not None:
            recorder.append((str(title), str(body)))
        if dynamic is not None:
            return dynamic(parent, title, body)
        if raise_on_call:
            raise AssertionError(f"unexpected QMessageBox.question: {body}")
        return return_value

    QMessageBox.question = staticmethod(fake)
    try:
        yield recorder
    finally:
        QMessageBox.question = orig


def wait_scan(app, dlg):
    t0 = time.time()
    while time.time() - t0 < 10:
        app.processEvents()
        s = dlg.summary.text()
        if s and ("正在扫描" not in s) and ("Scanning" not in s):
            return True
        time.sleep(0.01)
    return False


def build_fixture():
    from PIL import Image, ImageDraw
    import app.media as media
    from app.db import Library

    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    LIB_DIR.mkdir(parents=True)
    lib = Library(LIB_DIR)
    for code, cn, en in (
            ("UA", "鸟A", "Bird A"), ("UB", "鸟B", "Bird B"),
            ("UC", "鸟C", "Bird C"), ("UD", "鸟D", "Bird D"),
            ("UE", "鸟E", "Bird E"), ("UF", "鸟F", "Bird F"),
            ("UH", "鸟H", "Bird H"), ("UR", "鸟R", "Bird R")):
        lib.conn.execute(
            "INSERT OR IGNORE INTO species(code,cn,en) VALUES(?,?,?)",
            (code, cn, en))
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]

    def make_img(name, color, shift=0):
        p = LIB_DIR / name
        im = Image.new("RGB", (320, 240), color)
        d = ImageDraw.Draw(im)
        d.ellipse([40 + shift, 50, 180 + shift, 190], fill=(240, 210, 120))
        d.rectangle([0, 200, 320, 240], fill=(70, 100, 80))
        im.save(p, "JPEG", quality=92)
        return p

    def add(name, path, first_code, extra_rank1=(), group="", pick=""):
        pid = lib.add_photo(str(path), media.file_hash(path),
                            path.stat().st_size, path.stat().st_mtime,
                            320, 240, bid)
        lib.add_records(pid, [{"species_code": first_code,
                               "confidence": 0.9}])
        for ec in extra_rank1:
            lib.conn.execute(
                "INSERT INTO records(photo_id,species_code,rank,confidence,"
                "source) VALUES(?,?,?,?,?)", (pid, ec, 1, 0.9, "manual"))
        if group:
            lib.conn.execute(
                "UPDATE photos SET group_id=?, group_lock=1 WHERE id=?",
                (group, pid))
        if pick:
            lib.set_pick([pid], pick)
        lib.conn.commit()
        return pid

    pa = make_img("a_src.jpg", (180, 90, 70))
    pa2 = LIB_DIR / "a2.jpg"
    shutil.copyfile(pa, pa2)
    pd = make_img("d_src.jpg", (70, 90, 180))
    pd2 = LIB_DIR / "d2.jpg"
    shutil.copyfile(pd, pd2)
    pb = make_img("b.jpg", (90, 170, 100), 20)
    pc = make_img("c.jpg", (170, 120, 60), 40)
    pm = make_img("m.jpg", (100, 70, 170), 60)
    ph = make_img("h.jpg", (60, 150, 160), 80)
    pr = make_img("r.jpg", (150, 60, 130), 100)

    pids = {}
    pids["a1"] = add("a1", pa, "UA", group="ga")
    pids["a2"] = add("a2", pa2, "UA", group="ga")
    pids["b1"] = add("b1", pb, "UB", extra_rank1=("UB",), group="gb")
    pids["c1"] = add("c1", pc, "UC", group="gc")
    pids["m1"] = add("m1", pm, "UD", extra_rank1=("UE",), group="gm")
    pids["d1"] = add("d1", pd, "UF", group="gd")
    pids["d2"] = add("d2", pd2, "UF", group="gd", pick="reject")
    pids["h1"] = add("h1", ph, "UH", group="gh")
    pids["r1"] = add("r1", pr, "UR", group="gr")
    return lib, pids


def run(app, win):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMessageBox, QWidget
    from app import i18n
    from app.core.mark_undo import MarkUndo
    from app.ui.compare_dialog import CompareDialog
    from app.ui.cull_dialog import CullDialog
    from app.ui.dup_dialog import DupDialog
    from app.ui.viewer import PhotoViewer

    i18n.set_lang("zh")
    lib, P = build_fixture()
    a1, a2, b1, c1 = P["a1"], P["a2"], P["b1"], P["c1"]
    m1, d1, d2, h1, r1 = P["m1"], P["d1"], P["d2"], P["h1"], P["r1"]

    def pick_of(pid):
        return _pick_of(lib, pid)

    def codes(ids, target="reject"):
        return {r["code"] for r in lib.last_usable_risks(ids, target)}

    # ---------- [0] 数据层口径 ----------
    print("[0] 数据层: 可用照片口径/去重/多鸟种/删除")
    check(codes([b1]) == {"UB"},
          "唯一可用照片(同一照片 2 条 rank=1 记录按 photo_id 去重) → UB")
    check(codes([m1]) == {"UD", "UE"},
          "一照多鸟(rank=1 两个 eff_code) → 两种都报")
    check(codes([a1]) == set(), "同鸟种还有另一张可用照片 → 不报")
    lib.set_pick([a2], "pending")
    check(codes([a1]) == set(), "待定算可用照片 → 不报")
    lib.set_pick([a2], "keep")
    check(codes([a1]) == set(), "保留算可用照片 → 不报")
    lib.set_pick([a2], "")
    check(codes([a1], "delete") == set(), "删除 a1 后 a2 仍可用 → 不报")
    check(codes([b1], "delete") == {"UB"}, "删除唯一可用照片 → 报 UB")
    check(codes([d1]) == {"UF"}, "d2 已 reject(不可用), d1 成最后一张 → 报")
    check(codes([d1], "delete") == set(),
          "delete 但有 reject 照片仍在库: 删除 d1 后 UF 仍有 d2(reject) "
          "→ 不报(delete 口径=照片总数归零, 非可用归零)")
    # 该种所有照片都已 reject: 删其中一张不触发保护; 全部删光才触发
    lib.set_pick([d1], "reject")
    check(codes([d1]) == set(),
          "UF 已无可用照片(全 reject): 再 reject d1 不报"
          "(reject 口径=可用照片从 >0 归零)")
    check(codes([d1], "delete") == set(),
          "UF 全 reject 且删一张后仍有 d2(reject) → delete 不报")
    check(codes([d1, d2], "delete") == {"UF"},
          "UF 全部照片 d1+d2 都删 → 删后一张照片都不剩 → 报 UF")
    lib.set_pick([d1], "")
    lib.set_pick([c1], "reject")
    check(codes([c1], "delete") == {"UC"},
          "删除已 reject 的唯一照片(删后该种一张照片都不剩) → 报")
    lib.set_pick([c1], "")

    # ---------- [1] PhotoViewer 主动打标 ----------
    print("[1] 查看器: 唯一照片 reject 弹提醒取消不落标; pending 不弹; 非唯一不弹")
    pv = PhotoViewer(lib, win, b1, [b1])
    pv.show()
    app.processEvents()
    rec = []
    with mock_question(QMessageBox.No, rec):
        pv._pick("reject")
    check(pick_of(b1) == "" and len(rec) == 1
          and "最后一张可用照片" in rec[0][1] and "鸟B" in rec[0][1],
          f"取消 → 不落标且弹出提醒 ({rec[:1]})")
    with mock_question(raise_on_call=True):
        pv._pick("pending")
    check(pick_of(b1) == "pending" and pv.photo.get("pick") == "pending",
          "pending 正常落标且不弹提醒")
    lib.set_pick([b1], "")
    pv._load()
    app.processEvents()
    # _note_commit 路径也走保护(此时 b1 已 reject → 不重复弹)
    lib.set_pick([b1], "reject")
    pv._load()
    app.processEvents()
    pv._note_pid = b1
    pv.pick_note_edit.setText("备注")
    with mock_question(raise_on_call=True):
        pv._note_commit()
    r = lib.conn.execute(
        "SELECT pick, pick_note FROM photos WHERE id=?", (b1,)).fetchone()
    check(r["pick"] == "reject" and r["pick_note"] == "备注",
          "查看器 _note_commit 已 reject 照片不重复弹提醒")
    lib.set_pick([b1], "", note="")
    pv.close()
    app.processEvents()
    pv2 = PhotoViewer(lib, win, a1, [a1])
    pv2.show()
    app.processEvents()
    with mock_question(raise_on_call=True):
        pv2._pick("reject")
    check(pick_of(a1) == "reject", "非唯一可用照片 reject 不弹提醒")
    lib.set_pick([a1], "")
    pv2.close()
    app.processEvents()

    # ---------- [2] CullDialog 主动打标 + 撤销不触发 ----------
    print("[2] 过片窗口: 唯一 reject 取消不落标; pending 不弹; 撤销不触发")
    cull = CullDialog(lib, win, [b1])
    cull.show()
    cull.chk_auto.setChecked(False)   # 不自动前进, 方便连续验证状态
    app.processEvents()
    rec = []
    with mock_question(QMessageBox.No, rec):
        cull._set_pick("reject")
    check(pick_of(b1) == "" and len(rec) == 1
          and "最后一张可用照片" in rec[0][1] and "鸟B" in rec[0][1],
          "取消 → 不落标且弹提醒")
    with mock_question(raise_on_call=True):
        cull._set_pick("pending")
    check(pick_of(b1) == "pending", "pending 正常落标不弹")
    rec = []
    with mock_question(QMessageBox.Yes, rec):
        cull._set_pick("reject")
    check(pick_of(b1) == "reject" and len(rec) == 1,
          "确认 → 唯一照片可标 reject")
    with mock_question(raise_on_call=True):
        ent = MarkUndo.get(lib).undo()
    check(ent and ent.get("ok") and pick_of(b1) == "pending",
          f"撤销不触发保护并还原为 pending (got {pick_of(b1)})")
    lib.set_pick([b1], "")
    cull.reopen([a1])
    app.processEvents()
    with mock_question(raise_on_call=True):
        cull._set_pick("reject")
    check(pick_of(a1) == "reject", "非唯一照片 reject 不弹提醒")
    lib.set_pick([a1], "")
    cull.close()
    app.processEvents()

    # ---------- [3] CompareDialog 主动打标 ----------
    print("[3] 组内对比: 唯一 reject 取消不落标; pending 不弹; 非唯一不弹")
    cmp_dlg = CompareDialog(lib, win, b1)
    cmp_dlg.show()
    app.processEvents()
    rec = []
    with mock_question(QMessageBox.No, rec):
        cmp_dlg._pick("reject")
    check(pick_of(b1) == "" and len(rec) == 1
          and "最后一张可用照片" in rec[0][1],
          "取消 → 不落标且弹提醒")
    with mock_question(raise_on_call=True):
        cmp_dlg._pick("pending")
    check(pick_of(b1) == "pending", "pending 正常落标不弹")
    lib.set_pick([b1], "")
    cmp_dlg.close()
    app.processEvents()
    cmp2 = CompareDialog(lib, win, a1)
    cmp2.show()
    app.processEvents()
    with mock_question(raise_on_call=True):
        cmp2._pick("reject")
    check(pick_of(a1) == "reject", "非唯一照片 reject 不弹提醒")
    lib.set_pick([a1], "")
    cmp2.close()
    app.processEvents()

    # ---------- [4] 时间线多选主动打标/删除 ----------
    print("[4] 时间线多选: 打标保护 + 两个打标入口 + 批量删除入口")
    from app.ui.timeline import TimelinePage
    from PySide6.QtCore import Signal

    class _Win(QWidget):
        worker = None
        pages = {}
        library_changed = Signal()

    wint = _Win()
    page = TimelinePage(lib, wint)
    page.resize(1200, 800)
    page.show()
    app.processEvents()
    page.refresh(force=True)
    app.processEvents()
    page._toggle_select()
    page._selected = {b1}
    page._sync_sel_ui()
    rec = []
    with mock_question(QMessageBox.No, rec):
        page._mark_apply("reject")
    check(pick_of(b1) == "" and len(rec) == 1
          and "最后一张可用照片" in rec[0][1],
          "_mark_apply 取消 → 不落标且弹提醒")
    with mock_question(raise_on_call=True):
        page._mark_apply("pending")
    check(pick_of(b1) == "pending", "_mark_apply pending 正常落标不弹")
    lib.set_pick([b1], "")
    page._selected = {a1}
    page._sync_sel_ui()
    with mock_question(raise_on_call=True):
        page._mark_apply("reject")
    check(pick_of(a1) == "reject", "_mark_apply 非唯一不弹")
    lib.set_pick([a1], "")
    # 右键内核 _apply_mark_ids
    rec = []
    with mock_question(QMessageBox.No, rec):
        page._apply_mark_ids([b1], "reject")
    check(pick_of(b1) == "" and len(rec) == 1
          and "最后一张可用照片" in rec[0][1],
          "_apply_mark_ids 取消 → 不落标且弹提醒")
    with mock_question(raise_on_call=True):
        page._apply_mark_ids([b1], "pending")
    check(pick_of(b1) == "pending", "_apply_mark_ids pending 不弹")
    lib.set_pick([b1], "")
    with mock_question(raise_on_call=True):
        page._apply_mark_ids([a1], "reject")
    check(pick_of(a1) == "reject", "_apply_mark_ids 非唯一不弹")
    lib.set_pick([a1], "")
    # 删除入口: 唯一照片取消不删; 非唯一不弹提醒
    rec = []
    with mock_question(QMessageBox.No, rec):
        page._batch_remove_ids([c1])
    check(exists(lib, c1) and len(rec) == 1
          and "最后一张可用照片" in rec[0][1] and "鸟C" in rec[0][1],
          "时间线删除唯一照片: 弹出提醒，取消不删")
    rec = []
    with mock_question(QMessageBox.No, rec):
        page._batch_remove_ids([a1])
    check(exists(lib, a1) and len(rec) == 1
          and "最后一张可用照片" not in rec[0][1]
          and "从鸟迹移除" in rec[0][1],
          "时间线删除非唯一照片: 不弹最后一张提醒(走普通确认)")
    page.close()
    wint.close()
    app.processEvents()

    # ---------- [5] 查看器删除入口 ----------
    print("[5] 查看器删除: 唯一照片取消不删; 非唯一不弹; 确认可删")
    pv3 = PhotoViewer(lib, win, h1, [h1])
    pv3.show()
    app.processEvents()
    rec = []
    with mock_question(QMessageBox.No, rec):
        pv3._remove_photo()
    check(exists(lib, h1) and len(rec) == 1
          and "最后一张可用照片" in rec[0][1] and "鸟H" in rec[0][1],
          "查看器删除唯一照片: 弹出提醒，取消不删")
    pv3.close()
    app.processEvents()
    pv4 = PhotoViewer(lib, win, a1, [a1])
    pv4.show()
    app.processEvents()
    rec = []
    with mock_question(QMessageBox.No, rec):
        pv4._remove_photo()
    check(exists(lib, a1) and len(rec) == 1
          and "最后一张可用照片" not in rec[0][1]
          and "从鸟迹移除" in rec[0][1],
          "查看器删除非唯一照片: 不弹最后一张提醒")
    pv4.close()
    app.processEvents()
    pv5 = PhotoViewer(lib, win, h1, [h1])
    pv5.show()
    app.processEvents()
    rec = []
    with mock_question(QMessageBox.Yes, rec):
        pv5._remove_photo()
    check(not exists(lib, h1) and len(rec) == 1
          and "最后一张可用照片" in rec[0][1],
          "查看器删除唯一照片: 确认后删除")
    app.processEvents()

    # ---------- [6] DupDialog 主动打标/删除/撤销 ----------
    print("[6] 查重取舍: 唯一 reject 取消不落标; 撤销不触发; 移除记录取消不删")
    dlg = DupDialog(lib, win)
    dlg.show()
    check(wait_scan(app, dlg), "查重窗口扫描完成")
    app.processEvents()
    # 非唯一组 a1/a2: _mark_drop 不弹提醒
    g_a = next(g for g in dlg._visible if a1 in g["ids"])
    dlg._select(dlg._visible.index(g_a))
    app.processEvents()
    with mock_question(raise_on_call=True):
        okd = dlg._mark_drop(a1)
    check(okd and pick_of(a1) == "reject",
          "_mark_drop 非唯一照片不弹提醒")
    dlg._restore_pid(a1)
    app.processEvents()
    check(pick_of(a1) == "", "恢复标记还原")
    # 唯一可用组 d1/d2 (d2 预置 reject → d1 是 UF 最后一张可用)
    dlg.seg_stage.buttons[1].click()
    app.processEvents()
    g_d = next(g for g in dlg._visible if d1 in g["ids"])
    dlg._select(dlg._visible.index(g_d))
    app.processEvents()
    rec = []
    with mock_question(QMessageBox.No, rec):
        okd = dlg._mark_drop(d1)
    check(okd is False and pick_of(d1) == "" and len(rec) == 1
          and "最后一张可用照片" in rec[0][1] and "鸟F" in rec[0][1],
          "_mark_drop 唯一照片取消 → 不落标且弹提醒")
    rec = []
    with mock_question(QMessageBox.Yes, rec):
        okd = dlg._mark_drop(d1)
    check(okd is True and pick_of(d1) == "reject" and len(rec) == 1,
          "_mark_drop 唯一照片确认 → 落标 reject")
    check(dlg._session_drop_ids() == [d1],
          "本次会话标不要包含 d1")
    with mock_question(raise_on_call=True):
        dlg._undo()
    app.processEvents()
    check(pick_of(d1) == "" and dlg._marks.get(d1) == "",
          "查重撤销不触发保护并还原")
    rec = []
    with mock_question(QMessageBox.Yes, rec):
        dlg._mark_drop(d1)
    check(pick_of(d1) == "reject", "再次标 reject 准备删除测试")
    rec = []
    with mock_question(QMessageBox.No, rec):
        dlg._remove_dropped()
    check(exists(lib, d1) and len(rec) == 1
          and "最后一张可用照片" not in rec[0][1]
          and "移除这些记录" in rec[0][1],
          f"_remove_dropped 删已 reject 的 d1 但同种仍有 reject 照片 d2: "
          f"不弹最后一张提醒(走普通确认) rec={rec[:1]}")
    dlg.close()
    app.processEvents()

    # ---------- [7] MarkUndo 回退路径(set_pick)不触发 ----------
    print("[7] 撤销回退路径不触发保护")
    lib.set_pick([r1], "reject")

    class _NoSnap:
        def __init__(self, real):
            self._real = real
            self.root = real.root
            self.conn = real.conn
            self._closed = False

        def __getattr__(self, name):
            if name == "restore_mark_snapshot":
                raise AttributeError(name)
            return getattr(self._real, name)

    proxy = _NoSnap(lib)
    mu = MarkUndo(proxy)
    mu.push_pick([r1], "keep")
    lib.set_pick([r1], "keep")
    with mock_question(raise_on_call=True):
        ent = mu.undo()
    check(ent and ent.get("ok") and pick_of(r1) == "reject",
          "MarkUndo 无快照回退路径 set_pick 还原为 reject 不弹提醒")

    # ---------- [8] 事务内复核: 确认后状态变化 → 中止不写 ----------
    print("[8] 事务内复核: 确认后状态变化出现未确认风险 → 中止不写")
    lib.set_pick([a1], "")
    lib.set_pick([a2], "reject")     # 预查: UA 只剩 a1 可用 → 提醒鸟A
    lib.conn.execute("DELETE FROM records WHERE photo_id=? AND "
                     "species_code='UZ'", (a1,))
    lib.conn.commit()

    def mutate_add_species(parent, title, body):
        # 用户确认期间: a1 多识别出一条鸟种 UZ(仅 a1 有) → 出现未确认风险
        lib.conn.execute(
            "INSERT OR IGNORE INTO species(code,cn,en) VALUES('UZ','鸟Z','Bird Z')")
        lib.conn.execute(
            "INSERT INTO records(photo_id,species_code,rank,confidence,source)"
            " VALUES(?,?,?,?,?)", (a1, "UZ", 1, 0.9, "manual"))
        lib.conn.commit()
        return QMessageBox.Yes

    import app.ui.notify_popup as np_mod
    orig_show = np_mod.NotifyPopup.show
    notes = []
    np_mod.NotifyPopup.show = staticmethod(
        lambda parent, text, *a, **k: notes.append(str(text)))
    rec = []
    try:
        with mock_question(dynamic=mutate_add_species, recorder=rec):
            pvt = PhotoViewer(lib, win, a1, [a1])
            pvt.show()
            app.processEvents()
            pvt._pick("reject")
            pvt.close()
            app.processEvents()
    finally:
        np_mod.NotifyPopup.show = orig_show
    check(pick_of(a1) == "" and len(rec) == 1 and "鸟A" in rec[0][1]
          and bool(notes) and "中止" in notes[0],
          f"标 reject: 确认后状态变化出现未确认风险(UZ) → 中止不落标 "
          f"(picked={pick_of(a1)!r}, notes={notes[:1]})")
    lib.conn.execute("DELETE FROM records WHERE photo_id=? AND "
                     "species_code='UZ'", (a1,))
    lib.conn.commit()
    lib.set_pick([a2], "reject")
    res2 = lib.remove_photos_checked([a1, a2], confirmed_risks=set())
    check(res2.get("ok") is False and bool(res2.get("blocked"))
          and exists(lib, a1) and exists(lib, a2),
          f"删除事务内复核中止: 删后 UA 一张照片都不剩且未确认 → 不删 "
          f"(res={res2})")
    lib.set_pick([a2], "")

    lib.close()


def settle_before_exit():
    import gc
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication
    QThreadPool.globalInstance().waitForDone(5000)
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


def main():
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtWidgets import QApplication, QWidget

    class WinStub(QWidget):
        library_changed = Signal()

    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")
    win = WinStub()
    win.show()
    app.processEvents()
    try:
        run(app, win)
    finally:
        settle_before_exit()
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    print(f"\n共 {FAILED['n']} 条断言")
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
