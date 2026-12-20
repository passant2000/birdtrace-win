# -*- coding: utf-8 -*-
"""B5 业务入口/界面验证（真窗口平台，不设 QT_QPA_PLATFORM=offscreen）：
BT-REV-001(UI明细/撤销)、BT-SP-001、BT-VIEW-001、BT-CMP-001、BT-CMP-002、
BT-TL-001、BT-SELECT-001、BT-PRIV-002、BT-TAG-002、BT-BURST-001、
BT-MED-001、BT-LIFE-STAT-001。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_b5_ui_core.py [base_dir]
"""
from __future__ import annotations

import datetime
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED: list[str] = []
CHECKS: list[tuple[str, bool]] = []


def check(cond, msg):
    ok = bool(cond)
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    CHECKS.append((msg, ok))
    if not ok:
        FAILED.append(msg)


def make_img(path: Path, size=(640, 480), color=(80, 130, 180), stripes=True):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", size, color)
    if stripes:
        dr = ImageDraw.Draw(im)
        dr.rectangle((20, 20, size[0] - 20, size[1] - 20),
                     outline=(230, 80, 40), width=12)
        dr.ellipse((size[0] // 3, size[1] // 3, size[0] * 2 // 3,
                    size[1] * 2 // 3), fill=(240, 200, 60))
    im.save(path, "JPEG", quality=90)
    return path


class WinMixin:
    pass


def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(
        tempfile.mkdtemp(prefix="bt_b5_ui_core_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True)
    from PySide6.QtCore import Qt, QEventLoop, QTimer, Signal
    from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QComboBox,
                                   QCheckBox)
    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    from app import theme, i18n
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")
    from app.db import Library
    import app.media as media

    class Win(QWidget):
        library_changed = Signal()

        def __init__(self):
            super().__init__()
            self.worker = None
            self.pages = {}
            self.assets = None

        def switch_to(self, _name):
            pass

    def wait(ms=200):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def seed_species(lib, codes):
        for c in codes:
            lib.conn.execute(
                "INSERT OR IGNORE INTO species(code,cn,en) VALUES(?,?,?)",
                (c, f"鸟{c}", f"Bird {c}"))
        lib.conn.commit()

    def add_photo(lib, d: Path, name, size=(640, 480), color=(80, 130, 180),
                  *, make_file=True, fhash=None, group_id=None):
        p = d / name
        if make_file:
            make_img(p, size, color)
        fh = fhash or media.file_hash(p) if p.exists() else (fhash or (name * 10)[:40])
        pid = lib.add_photo(str(p), fh,
                            p.stat().st_size if p.exists() else 123,
                            p.stat().st_mtime if p.exists() else 0,
                            size[0], size[1], 0)
        if group_id:
            lib.conn.execute(
                "UPDATE photos SET group_id=?, group_lock=1 WHERE id=?",
                (group_id, pid))
        lib.conn.commit()
        return pid, p

    # =================================================================
    print("[BT-REV-001] 批量人工标注 UI 成功/失败明细 + 单步撤销", flush=True)
    # =================================================================
    import app.ui.species_page as sp
    import app.ui.species_pick as spick
    lib = Library(base / "rev_ui")
    seed_species(lib, ["RA", "RB"])
    win = Win()
    win.resize(1100, 760)
    win.show()
    wait(150)
    d = base / "rev_ui_src"
    d.mkdir()
    unids = []
    for i in range(3):
        pid, _ = add_photo(lib, d, f"u{i}.jpg", color=(90 + i * 20, 120, 160))
        lib.conn.execute("UPDATE photos SET rec_fail=3 WHERE id=?", (pid,))
        unids.append(pid)
    lib.conn.commit()

    class FakeMB:
        Yes, No = 1, 2
        calls = []

        @classmethod
        def question(cls, *a, **k):
            cls.calls.append(("question", a[1] if len(a) > 1 else "",
                              a[2] if len(a) > 2 else ""))
            return cls.Yes

        @classmethod
        def information(cls, *a, **k):
            cls.calls.append(("info", a[1] if len(a) > 1 else "",
                              a[2] if len(a) > 2 else ""))
            return None

        @classmethod
        def warning(cls, *a, **k):
            cls.calls.append(("warning", a[1] if len(a) > 1 else "",
                              a[2] if len(a) > 2 else ""))
            return None

    class FakePick:
        target = "RA"

        def __init__(self, *a, **k):
            self.selected_code = None

        def exec(self):
            self.selected_code = FakePick.target
            return 1

    real_mb, real_pick = sp.QMessageBox, spick.SpeciesPickDialog
    sp.QMessageBox, spick.SpeciesPickDialog = FakeMB, FakePick
    try:
        page = sp.SpeciesPage(lib, win)
        page.resize(1000, 720)
        page.show()
        page._open_detail(Library.UNIDENTIFIED_CODE)
        wait(250)
        page._sel_mode = True
        page._sel = set(unids)
        page._synced_sel_panel = True
        FakeMB.calls.clear()
        page._batch_annotate()
        wait(200)
        rows = lib.conn.execute(
            "SELECT photo_id, confirmed_code, source FROM records "
            "WHERE photo_id IN (1,2,3)").fetchall()
        check(len(rows) == 3 and all(r["confirmed_code"] == "RA"
                                     and r["source"] == "manual" for r in rows),
              "UI 批量标注 3 张成功落库")
        infos = [c for c in FakeMB.calls if c[0] == "info"]
        check(any("3" in str(c[2]) for c in infos),
              f"UI 成功明细显示数量 ({[c[2][:30] for c in infos]})")
        check(hasattr(page, "_last_batch_annotate")
              and len(page._last_batch_annotate.get("record_ids") or []) == 3,
              "记录单步撤销状态")
        # 单步撤销
        ok_undo = page._undo_last_annotate()
        wait(150)
        cnt = lib.conn.execute(
            "SELECT COUNT(*) FROM records WHERE photo_id IN (1,2,3)").fetchone()[0]
        check(ok_undo and cnt == 0, "单步撤销整批标注")
        check(lib.conn.execute(
            "SELECT COUNT(*) FROM photos WHERE id IN (1,2,3) "
            "AND rec_fail=3").fetchone()[0] == 3,
            "撤销后照片回到未识别")
        check(page._undo_last_annotate() is False, "单步撤销不可重复/仅一步")
        # 失败明细：一张已标注 + 一张未标注 → 整批失败，UI 显示明细
        FakePick.target = "RB"
        pid_existing = unids[0]
        lib.add_manual_record(pid_existing, "RA")   # 已有记录的照片
        FakeMB.calls.clear()
        page._sel_mode = True
        page._sel = {pid_existing, unids[1]}
        page._batch_annotate()
        wait(150)
        warns = [c for c in FakeMB.calls if c[0] == "warning"]
        check(bool(warns), "UI 失败路径弹出 warning")
        if warns:
            txt = str(warns[-1][2])
            check("已有识别记录" in txt or "已回滚" in txt,
                  f"失败明细包含失败原因/回滚说明 ({txt[:60]})")
        left_new = lib.conn.execute(
            "SELECT COUNT(*) FROM records WHERE photo_id=?", (unids[1],)).fetchone()[0]
        left_exist = lib.conn.execute(
            "SELECT COUNT(*) FROM records WHERE photo_id=?", (pid_existing,)
        ).fetchone()[0]
        check(left_new == 0 and left_exist == 1,
              "失败后无部分写入(未标注照片保持0记录，已有照片仍1条)")
        # 失败明细含数据库异常（两张均无记录，触发器让第二张插入失败）
        FakeMB.calls.clear()
        pid_a, pid_b = unids[1], unids[2]
        lib.conn.execute(
            "CREATE TRIGGER rev_ui_fail BEFORE INSERT ON records "
            "WHEN NEW.photo_id=%d BEGIN SELECT RAISE(ABORT,'ui_sim'); END" % pid_b)
        lib.conn.commit()
        page._sel_mode = True
        page._sel = {pid_a, pid_b}
        page._batch_annotate()
        lib.conn.execute("DROP TRIGGER rev_ui_fail")
        lib.conn.commit()
        wait(150)
        warns = [c for c in FakeMB.calls if c[0] == "warning"]
        check(bool(warns) and "ui_sim" in str(warns[-1][2]),
              "UI 失败明细显示数据库错误原因")
        check(lib.conn.execute(
            "SELECT COUNT(*) FROM records WHERE photo_id IN (?,?)",
            (pid_a, pid_b)).fetchone()[0] == 0,
            "数据库异常整批回滚")
        page.close()
    finally:
        sp.QMessageBox, spick.SpeciesPickDialog = real_mb, real_pick

    # =================================================================
    print("[BT-SP-001] 鸟种页签名纳入生效种并刷新", flush=True)
    # =================================================================
    lib = Library(base / "sp001")
    seed_species(lib, ["SA", "SB"])
    d = base / "sp001_src"
    d.mkdir()
    p1, _ = add_photo(lib, d, "p1.jpg", color=(120, 90, 60))
    p2, _ = add_photo(lib, d, "p2.jpg", color=(60, 160, 90))
    lib.add_records(p1, [{"species_code": "SA", "confidence": 0.9}])
    lib.add_records(p2, [{"species_code": "SB", "confidence": 0.9}])
    lib.conn.commit()
    win2 = Win()
    win2.resize(1000, 700)
    win2.show()
    page = sp.SpeciesPage(lib, win2)
    page.resize(1000, 700)
    page.show()
    page.refresh()
    wait(250)
    sig0 = page._data_sig()
    check(page.title.title_label.text().startswith("鸟种库 · 2 种"),
          f"初始列表 2 种 ({page.title.title_label.text()})")
    calls = []
    orig_show = page._show_list
    page._show_list = lambda: (calls.append(1), orig_show())[1]
    page.refresh()
    check(not calls, "签名未变化时 refresh 跳过重建")
    # 人工确认 p1 改判为 SB：records/species_code/记录数不变，仅 confirmed 变化
    lib.set_species_batch([p1], "SB")
    sig1 = page._data_sig()
    check(sig1 != sig0, "人工确认/改判后鸟种页数据签名变化")
    page.refresh()
    wait(200)
    check(bool(calls), "签名变化后 refresh 重建列表")
    check(page._list_sig == sig1, "重建后签名同步为最新")
    check(page.title.title_label.text().startswith("鸟种库 · 1 种"),
          f"改判后鸟种列表刷新为 1 种 ({page.title.title_label.text()})")
    ov = {o["code"]: o for o in lib.species_overview()}
    check("SB" in ov and ov["SB"]["n"] == 2 and "SA" not in ov,
          f"生效鸟种统计正确 ({ {k: v['n'] for k, v in ov.items()} })")
    # 确认清除（set_confirmed 置 None）也变化
    rid = lib.conn.execute(
        "SELECT id FROM records WHERE photo_id=?", (p1,)).fetchone()[0]
    lib.set_confirmed(rid, None)
    sig2 = page._data_sig()
    check(sig2 != sig1, "清除人工确认后签名同样变化")
    lib.set_confirmed(rid, "SB")
    check(page._data_sig() != sig2, "再次确认签名变化")
    page.close()
    win2.close()

    # =================================================================
    print("[BT-VIEW-001] 查看器下拉框当前生效种不在 top5", flush=True)
    # =================================================================
    from app.ui.viewer import PhotoViewer
    lib = Library(base / "view001")
    seed_species(lib, ["VA", "VB", "VC", "VD", "VE", "VF"])
    d = base / "view001_src"
    d.mkdir()
    p_img, _ = add_photo(lib, d, "v1.jpg", color=(100, 150, 200))
    top5 = [{"code": c, "prob": 0.9 - i * 0.1}
            for i, c in enumerate(["VA", "VB", "VC", "VD", "VE"])]
    lib.add_records(p_img, [{"species_code": "VA", "confidence": 0.9,
                             "top5": top5}])
    lib.conn.commit()
    rid = lib.conn.execute(
        "SELECT id FROM records WHERE photo_id=?", (p_img,)).fetchone()[0]
    # 人工确认到不在 top5 的 VF
    lib.set_confirmed(rid, "VF")
    win3 = Win()
    win3.resize(1200, 800)
    win3.show()
    dlg = PhotoViewer(lib, win3, p_img, [p_img])
    dlg.resize(1100, 760)
    dlg.show()
    wait(350)
    combos = [c for c in dlg.findChildren(QComboBox) if c.count() > 0]
    check(bool(combos), "查看器找到候选下拉框")
    cb = combos[0]
    check(cb.currentData() == "VF",
          f"当前生效种=VF 时下拉框选中 VF (实际 {cb.currentData()})")
    items = [cb.itemText(i) for i in range(cb.count())]
    check(any("✓" in t and "鸟VF" in t for t in items),
          f"下拉框追加当前确认种并带✓ ({items})")
    check(cb.count() == 6, f"top5+追加当前种共6项 ({cb.count()})")
    check(lib.conn.execute(
        "SELECT confirmed_code FROM records WHERE id=?", (rid,)).fetchone()[0]
        == "VF", "打开查看器不改动数据库确认值")
    # 选回 top5 内候选 VB（用户主动操作）→ 确认更新且选中正确
    idx_vb = cb.findData("VB")
    cb.setCurrentIndex(idx_vb)
    wait(150)
    check(lib.conn.execute(
        "SELECT confirmed_code FROM records WHERE id=?", (rid,)).fetchone()[0]
        == "VB", "用户主动选择候选 VB 才写库")
    combos = [c for c in dlg.findChildren(QComboBox) if c.count() > 0]
    cb2 = combos[0]
    check(cb2.currentData() == "VB" and cb2.count() == 5,
          f"在 top5 内时正常选中且不重复追加 ({cb2.currentData()}/{cb2.count()})")
    dlg.close()
    # top5 为空且人工确认：回退用 eff_code 而非 original species_code
    p_empty, _ = add_photo(lib, d, "v2.jpg", color=(60, 100, 140))
    lib.add_records(p_empty, [{"species_code": "VA", "confidence": 0.8,
                               "top5": []}])
    lib.conn.commit()
    rid2 = lib.conn.execute(
        "SELECT id FROM records WHERE photo_id=?", (p_empty,)).fetchone()[0]
    lib.set_confirmed(rid2, "VF")
    dlg2 = PhotoViewer(lib, win3, p_empty, [p_empty])
    dlg2.resize(1000, 700)
    dlg2.show()
    wait(300)
    combos2 = [c for c in dlg2.findChildren(QComboBox) if c.count() > 0]
    check(bool(combos2) and combos2[0].currentData() == "VF"
          and "鸟VF" in combos2[0].currentText(),
          f"top5 为空时兜底显示确认种 VF ({combos2[0].currentText() if combos2 else None})")
    dlg2.close()
    win3.close()

    # =================================================================
    print("[BT-CMP-001/CMP-002] 对比模式重排 + 离线/缺失/损坏占位", flush=True)
    # =================================================================
    from app.ui.compare_dialog import CompareDialog
    lib = Library(base / "cmp")
    seed_species(lib, ["CA", "CB"])
    d = base / "cmp_src"
    d.mkdir()
    # 选一个不存在的盘符模拟离线
    offline_root = ""
    for letter in "QRSTUVWXYZ":
        if not os.path.exists(f"{letter}:\\"):
            offline_root = f"{letter}:\\"
            break
    if not offline_root:
        offline_root = "Z:\\"
    pA, _ = add_photo(lib, d, "cmp_a.jpg", color=(120, 60, 60), group_id="gcmp")
    pB, _ = add_photo(lib, d, "cmp_b.jpg", color=(60, 120, 60), group_id="gcmp")
    pC, _ = add_photo(lib, d, "cmp_c.jpg", color=(60, 60, 120), group_id="gcmp")
    pD, _ = add_photo(lib, d, "cmp_d.jpg", color=(120, 120, 60), group_id="gcmp")
    pE, _ = add_photo(lib, d, "cmp_e.jpg", color=(90, 90, 90), group_id="gcmp")
    for pid, aes in ((pA, 8.0), (pB, 5.0), (pC, 3.0), (pD, 7.0), (pE, 6.0)):
        lib.set_aesthetic(pid, aes)
        lib.add_records(pid, [{"species_code": "CA", "confidence": 0.8,
                               "box": [100, 100, 500, 400]}])
    lib.conn.commit()
    # pC: 离线（不存在盘符）；pD 删除为缺失；pE 损坏
    lib.conn.execute("UPDATE photos SET path=? WHERE id=?",
                     (offline_root + "offline_c.jpg", pC))
    (d / "cmp_d.jpg").unlink()
    (d / "cmp_e.jpg").write_bytes(b"not an image at all \x00\x01")
    lib.conn.commit()
    cd = CompareDialog(lib, win, pA)
    cd.resize(1100, 800)
    cd.show()
    wait(300)
    check(len(cd.frames) == 5 and cd.rec_state == "ok",
          f"对比载入 5 帧且安全模式正常排序 ({len(cd.frames)}/{cd.rec_state})")
    # 初始按 score = aesthetic * conf 排序
    check(cd.ranked[0]["id"] == pA and cd.ranked[-1]["id"] == pC,
          f"初始推荐按 AI 分排序 ({[f['id'] for f in cd.ranked]})")
    # CMP-001: A 格切到 pC（低分）打 5 星 → 重新排序到第一
    cd.a_idx = cd.frames.index(next(f for f in cd.frames if f["id"] == pC))
    cur_before = cd._b_cur()["id"]
    cd._rate(5)
    wait(100)
    check(cd.ranked[0]["id"] == pC,
          f"打星后重算推荐排序(5★帧升第一) ({[f['id'] for f in cd.ranked]})")
    check(cd._b_cur() is not None and cd._b_cur()["id"] == cur_before,
          f"B 格尽量保持原推荐照片 ({cur_before})")
    check(cd.frames[cd.a_idx]["id"] == pC, "用户当前 A 格浏览不重置")
    # 改选片为拒绝 → 推荐候选排除(仍留在 frames, A 格可查看/比较)
    cd._pick("reject")
    wait(100)
    check(pC not in [f["id"] for f in cd.ranked]
          and any(f["id"] == pC for f in cd.frames),
          f"选片拒绝后推荐候选排除(拒绝片不进推荐, 仍可A格查看) ({[f['id'] for f in cd.ranked]})")
    # 保留 keep（无星）→ 档位4 排到 5★? no; pB default 3; keep tier4 排在默认无星前
    cd._pick("keep")
    wait(100)
    check(cd.ranked[0]["id"] == pC and cd.ranked[-1]["id"] == pB or
          cd.ranked.index(next(f for f in cd.ranked if f["id"] == pC))
          < cd.ranked.index(next(f for f in cd.ranked if f["id"] == pB)),
          f"保留标记参与重排 ({[f['id'] for f in cd.ranked]})")
    # 宽松模式受限 top3 时打星后 top3 更新
    cd.mode_combo.setCurrentIndex(2)
    wait(80)
    check(len(cd.ranked) == 3 and cd.rec_state == "loose", "宽松模式荐3张")
    # 对当前 A(pC) 清星/清选片后仍可反复切换
    cd._rate(0)
    cd._pick("")
    wait(80)
    check(len(cd.ranked) == 3 and cd.rec_state == "loose",
          "重复操作后推荐状态稳定")
    # CMP-002: 分别把 A 格切到离线/缺失/损坏帧，检查占位文案与不崩溃
    for pid_bad, key in ((pC, "原图离线"), (pD, "原始照片文件不存在"),
                         (pE, "无法解码")):
        idx = cd.frames.index(next(f for f in cd.frames if f["id"] == pid_bad))
        cd.a_idx = idx
        cd._render()
        wait(120)
        ov = getattr(cd.views[0], "_overlay", None)
        txt = ov.text() if ov is not None else ""
        check(ov is not None and ov.isVisible() and key in txt,
              f"CMP-002 {key} 占位显示 ({txt[:35]!r})")
        check(cd.views[0]._item.pixmap().isNull(),
              f"CMP-002 {key} 不残留旧图")
    # 切回正常帧：占位隐藏、图片恢复
    cd.a_idx = cd.frames.index(next(f for f in cd.frames if f["id"] == pA))
    cd._render()
    wait(120)
    ov = getattr(cd.views[0], "_overlay", None)
    check(cd.views[0]._item.pixmap() is not None
          and not cd.views[0]._item.pixmap().isNull(),
          "CMP-002 切回正常帧恢复显示")
    check(ov is None or not ov.isVisible(), "CMP-002 切回正常帧隐藏占位")
    # 离线/损坏帧仍可打分/选片（不崩溃）
    cd.a_idx = cd.frames.index(next(f for f in cd.frames if f["id"] == pE))
    cd._rate(2)
    wait(80)
    check(lib.conn.execute("SELECT rating FROM photos WHERE id=?",
                           (pE,)).fetchone()[0] == 2,
          "CMP-002 损坏帧仍可打星不崩溃")
    cd.close()

    # =================================================================
    print("[BT-MED-001] 查看器解码失败提示/切换", flush=True)
    # =================================================================
    lib = Library(base / "med001")
    seed_species(lib, ["MA"])
    d = base / "med001_src"
    d.mkdir()
    okp, _ = add_photo(lib, d, "ok.jpg", color=(80, 160, 100))
    badp, _ = add_photo(lib, d, "bad.jpg", color=(80, 80, 160))
    (d / "bad.jpg").write_bytes(b"corrupt image bytes \x00\x00")
    missp, _ = add_photo(lib, d, "miss.jpg", make_file=False, fhash="ab" * 20)
    offp, _ = add_photo(lib, d, "off.jpg", make_file=False, fhash="cd" * 20)
    lib.conn.execute("UPDATE photos SET path=? WHERE id=?",
                     (offline_root + "offline_med.jpg", offp))
    lib.add_records(okp, [{"species_code": "MA", "confidence": 0.9}])
    lib.conn.commit()
    ids = [okp, badp, missp, offp]
    pv = PhotoViewer(lib, win, okp, ids)
    pv.resize(1100, 760)
    pv.show()
    wait(300)
    check(not pv.view._item.pixmap().isNull()
          and (getattr(pv.view, "_overlay", None) is None
               or not pv.view._overlay.isVisible()),
          "MED-001 正常图正常显示无占位")
    # 切到损坏
    pv.index = 1
    pv._load()
    wait(200)
    ov = getattr(pv.view, "_overlay", None)
    txt = ov.text() if ov is not None else ""
    check(pv.view._item.pixmap().isNull() and ov is not None
          and ov.isVisible() and "原图文件存在但无法解码" in txt
          and str(d / "bad.jpg") in txt,
          f"MED-001 文件存在但损坏 → 清空旧图并显示解码失败说明 ({txt[:30]!r})")
    # 缺失
    pv.index = 2
    pv._load()
    wait(150)
    txt = pv.view._overlay.text() if getattr(pv.view, "_overlay", None) else ""
    check("原始照片文件不存在" in txt and "无法解码" not in txt,
          f"MED-001 文件不存在显示丢失说明而非解码失败 ({txt[:25]!r})")
    # 离线
    pv.index = 3
    pv._load()
    wait(150)
    txt = pv.view._overlay.text() if getattr(pv.view, "_overlay", None) else ""
    check("原图离线" in txt, f"MED-001 离线显示离线说明 ({txt[:25]!r})")
    # 切回正常：占位隐藏、显示图片、导航可用
    pv.index = 0
    pv._load()
    wait(180)
    ov = getattr(pv.view, "_overlay", None)
    check(not pv.view._item.pixmap().isNull()
          and (ov is None or not ov.isVisible()),
          "MED-001 坏图切回正常图清除占位恢复显示")
    check(pv.navi.text().startswith("1 / 4"), "MED-001 导航计数保持可用")
    # 数据库记录/标注不受影响
    check(lib.conn.execute("SELECT COUNT(*) FROM records").fetchone()[0] == 1
          and lib.conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0] == 4,
          "MED-001 预览失败不影响库内记录/人工标注")
    pv.close()

    # =================================================================
    print("[BT-TL-001/SELECT-001] 时间线签名 + 失效选择清理/隐藏提示", flush=True)
    # =================================================================
    from app.ui.timeline import TimelinePage
    lib = Library(base / "tl")
    seed_species(lib, ["TA", "TB"])
    d = base / "tl_src"
    d.mkdir()
    tl_pids = []
    for i in range(8):
        pid, _ = add_photo(lib, d, f"t{i}.jpg",
                           color=(70 + i * 15, 110, 150 - i * 8))
        lib.conn.execute("INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                         (pid, f"2026-05-{10 + i:02d} 09:00:0{i % 9}"))
        lib.add_records(pid, [{"species_code": "TA" if i % 2 else "TB",
                               "confidence": 0.85}])
        tl_pids.append(pid)
    lib.conn.commit()
    win4 = Win()
    win4.resize(1300, 850)
    win4.show()
    tl = TimelinePage(lib, win4)
    tl.resize(1250, 800)
    tl.show()
    tl.refresh(force=True)
    wait(350)
    sig0 = tl._data_sig()
    # 标签关系变化
    lib.photo_tags_set(tl_pids[0], ["旅拍"])
    sig1 = tl._data_sig()
    check(sig1 != sig0, "TL-001 新增标签关联后时间线签名变化")
    tl.refresh()
    wait(200)
    check(tl.tag_filter.count() >= 2,
          f"TL-001 标签关联变化后时间线刷新标签筛选 ({tl.tag_filter.count()})")
    sig_after_tag = tl._data_sig()
    # 无变化时签名一致
    check(tl._data_sig() == sig_after_tag, "TL-001 无变化签名稳定")
    # 标签关联移除
    lib.photo_tags_set(tl_pids[0], [])
    sig2 = tl._data_sig()
    check(sig2 != sig_after_tag, "TL-001 移除标签关联后签名变化")
    # 作品集关联变化
    cid = lib.collection_create("精选")
    lib.collection_set_photos(cid, [tl_pids[0], tl_pids[1]])
    sig3 = tl._data_sig()
    check(sig3 != sig2, "TL-001 新增作品集关联后签名变化")
    tl.refresh()
    wait(150)
    check(tl.col_filter.count() >= 2,
          f"TL-001 作品集关联变化后刷新作品集筛选 ({tl.col_filter.count()})")
    sig4 = tl._data_sig()
    lib.collection_set_photos(cid, [tl_pids[0]])
    check(tl._data_sig() != sig4, "TL-001 移除作品集成员后签名变化")
    # TL-001 数据量耗时基线（合成 200 条关系）
    t0 = time.perf_counter()
    for _ in range(20):
        tl._data_sig()
    dt_sig = (time.perf_counter() - t0) / 20
    check(dt_sig < 0.2,
          f"TL-001 签名查询耗时基线 {dt_sig*1000:.2f}ms < 200ms")

    # SELECT-001: 进入多选，选中 3 张，其他页面移除其中一张后刷新
    tl._toggle_select()
    wait(300)
    tl._selected = {tl_pids[0], tl_pids[1], tl_pids[2]}
    tl._sync_sel_ui()
    check(tl.sel_count.text() == "已选 3 张",
          f"初始选中计数 3 ({tl.sel_count.text()})")
    lib.remove_photo(tl_pids[1])
    tl.refresh(force=True)
    wait(250)
    check(tl._selected == {tl_pids[0], tl_pids[2]},
          f"SELECT-001 刷新后清理失效 ID ({tl._selected})")
    check(tl.sel_count.text() == "已选 2 张",
          f"SELECT-001 选中计数排除失效 ID ({tl.sel_count.text()})")
    check(not tl.sel_hidden_lbl.isVisible() or not tl.sel_hidden_lbl.text(),
          "无隐藏项时不显示隐藏提示")
    # 批量操作不包含失效 ID：捕获分享卡对话框 IDs
    import app.ui.batch_share_dialog as bsd
    seen_share = []

    class FakeBatchShare:
        def __init__(self, lib_, win_, photo_ids=None, **kw):
            seen_share.append(list(photo_ids or []))

        def exec(self):
            return 0

    orig_bs = bsd.BatchShareDialog
    bsd.BatchShareDialog = FakeBatchShare
    try:
        tl._batch_share_sel()
        wait(100)
    finally:
        bsd.BatchShareDialog = orig_bs
    check(seen_share and seen_share[-1] == sorted([tl_pids[0], tl_pids[2]]),
          f"SELECT-001 批量操作前再过滤失效 ID ({seen_share})")
    # 全部选中照片被其他页移除 → 选区清空、按钮禁用
    tl._selected = {tl_pids[3]}
    lib.remove_photo(tl_pids[3])
    tl.refresh(force=True)
    wait(200)
    check(not tl._selected and tl.sel_count.text() == "已选 0 张"
          and not tl.rm_btn.isEnabled(),
          f"SELECT-001 全被移除后选区为空且按钮禁用 ({tl.sel_count.text()})")
    # 跨筛选隐藏选择按拍板 5.7 保留并提示「隐藏项 N 张」
    lib.set_pick([tl_pids[0], tl_pids[4]], "keep")
    lib.set_pick([tl_pids[5]], "reject")
    lib.conn.commit()
    tl._selected = {tl_pids[0], tl_pids[5]}     # 一张可见 keep，一张将被筛选隐藏
    tl._sync_sel_ui()
    # pick_filter 索引 1 = 保留 keep → 只剩 tl_pids[0] 可见
    tl.pick_filter.setCurrentIndex(1)
    tl.refresh(force=True)
    wait(300)
    check(tl_pids[0] in tl._selected and tl_pids[5] in tl._selected,
          f"拍板5.7 隐藏的已选照片保留 ({tl._selected})")
    check(tl.sel_count.text() == "已选 2 张",
          f"隐藏保留时计数仍为全部已选 ({tl.sel_count.text()})")
    check(tl.sel_hidden_lbl.isVisible()
          and "隐藏项 1 张" in tl.sel_hidden_lbl.text(),
          f"拍板5.7 提示隐藏项数量 ({tl.sel_hidden_lbl.text()!r})")
    check("隐藏项" in tl._batch_scope_note(),
          "批量操作提示含隐藏项说明")
    # 隐藏选择仍进入批量操作（过片/分享等）
    cull_seen = []
    orig_open_cull = tl._open_cull
    tl._open_cull = lambda ids: cull_seen.append(list(ids))
    try:
        tl._open_cull_sel()
    finally:
        tl._open_cull = orig_open_cull
    check(cull_seen and set(cull_seen[-1]) == {tl_pids[0], tl_pids[5]},
          f"隐藏选择参与批量过片且按显示顺序 ({cull_seen})")
    # 清除筛选后隐藏提示消失
    tl.pick_filter.setCurrentIndex(0)
    tl.refresh(force=True)
    wait(250)
    check(not tl.sel_hidden_lbl.isVisible(),
          "清除筛选后隐藏提示消失")
    tl.close()
    win4.close()

    # =================================================================
    print("[BT-PRIV-002] 分享卡默认地点不含精确鸟点 + 手动开启", flush=True)
    # =================================================================
    from app.ui.share_dialog import ShareDialog, default_photographer
    lib = Library(base / "priv")
    seed_species(lib, ["PA"])
    d = base / "priv_src"
    d.mkdir()
    p_city, _ = add_photo(lib, d, "city.jpg", size=(640, 480),
                          color=(130, 100, 80))
    p_nocity, _ = add_photo(lib, d, "nocity.jpg", size=(640, 480),
                            color=(90, 130, 100))
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('CN-31')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    lib.conn.execute("UPDATE photos SET batch_id=? WHERE id=?", (bid, p_city))
    lib.conn.execute("UPDATE photos SET batch_id=? WHERE id=?", (bid, p_nocity))
    sid_city = lib.create_spot("奥森南园", 40.0035, 116.395, short_name="奥森",
                               city="上海市")
    sid_region = lib.create_spot("崇明东滩", 31.5, 121.9, short_name="东滩",
                                 city="")
    lib.set_photos_spot([p_city], sid_city)
    lib.set_photos_spot([p_nocity], sid_region)
    lib.add_records(p_city, [{"species_code": "PA", "confidence": 0.9}])
    lib.conn.commit()
    sd = ShareDialog(lib, win, p_city)
    sd.show()
    wait(250)
    base_place = sd._default_place()
    check(base_place == "上海市",
          f"PRIV-002 默认地点仅城市级不含鸟点 ({base_place!r})")
    check("奥森" not in sd.place_edit.text()
          and sd.place_edit.text() == "上海市",
          f"PRIV-002 地点输入框默认不含精确鸟点 ({sd.place_edit.text()!r})")
    check(sd.place_spot_toggle.isEnabled()
          and not sd.place_spot_toggle.isChecked(),
          "精确鸟点开关存在且默认关闭")
    sd.place_spot_toggle.setChecked(True)
    wait(80)
    check(sd.place_edit.text() == "上海市·奥森",
          f"手动开启后追加精确鸟点 ({sd.place_edit.text()!r})")
    sd.place_spot_toggle.setChecked(False)
    wait(80)
    check(sd.place_edit.text() == "上海市",
          f"关闭后恢复城市级 ({sd.place_edit.text()!r})")
    # 用户手改后开关不覆盖用户输入
    sd.place_edit.setText("自定义地点")
    sd.place_spot_toggle.setChecked(True)
    wait(60)
    check(sd.place_edit.text() == "自定义地点·奥森",
          f"手改地点后开启仅追加鸟点 ({sd.place_edit.text()!r})")
    sd.place_spot_toggle.setChecked(False)
    wait(60)
    check(sd.place_edit.text() == "自定义地点",
          f"关闭仅移除鸟点保留用户输入 ({sd.place_edit.text()!r})")
    # SHARE-001 署名逻辑仍保留
    lib.conn.execute(
        "INSERT OR REPLACE INTO exif(photo_id, artist) VALUES(?,?)",
        (p_city, "EXIF Artist"))
    lib.conn.commit()
    check(default_photographer(lib, p_city) == "EXIF Artist",
          "PRIV-002 改动不破坏 SHARE-001 署名回落")
    sd.close()
    # 无 city / 无 region（GLOBAL）但有鸟点：默认不暴露鸟点
    sd2 = ShareDialog(lib, win, p_nocity)
    sd2.show()
    wait(200)
    check("东滩" not in sd2.place_edit.text(),
          f"无城市默认仍不含鸟点 ({sd2.place_edit.text()!r})")
    check(sd2.place_spot_toggle.isEnabled(), "有鸟点时开关可用")
    sd2.close()
    # 无鸟点边界：开关禁用
    p_nospot, _ = add_photo(lib, d, "nospot.jpg", color=(70, 70, 140))
    lib.conn.execute("UPDATE photos SET batch_id=? WHERE id=?",
                     (bid, p_nospot))
    lib.conn.commit()
    sd3 = ShareDialog(lib, win, p_nospot)
    sd3.show()
    wait(200)
    check(not sd3.place_spot_toggle.isEnabled(),
          "无鸟点会议时精确鸟点开关禁用")
    check(sd3.place_edit.text() and "南园" not in sd3.place_edit.text()
          and "森" not in sd3.place_edit.text(),
          f"无鸟点默认=地区级且无鸟点 ({sd3.place_edit.text()!r})")
    sd3.close()

    # =================================================================
    print("[BT-TAG-002] 标签/作品集对话框暂存/取消/保存/失败", flush=True)
    # =================================================================
    from app.ui.tag_pick_dialog import TagPickDialog
    import app.ui.tag_pick_dialog as tpd
    lib = Library(base / "tag")
    seed_species(lib, ["GA"])
    d = base / "tag_src"
    d.mkdir()
    p_tag, _ = add_photo(lib, d, "tag.jpg", color=(100, 120, 140))
    tid0 = lib.tag_create("已有标签")
    lib.photo_tags_set(p_tag, ["已有标签"])
    cid0 = lib.collection_create("已有集")
    lib.collection_set_photos(cid0, [p_tag])
    lib.conn.commit()
    n_tags0 = len(lib.tags_list())
    n_cols0 = len(lib.collections_list())
    dlg = TagPickDialog(lib, win, p_tag)
    dlg.new_edit.setText("新标签甲")
    dlg._add_tag()
    dlg.col_edit.setText("新作品集甲")
    dlg._add_collection()
    check(len(lib.tags_list()) == n_tags0 and len(lib.collections_list()) == n_cols0,
          "TAG-002 新建标签/作品集仅暂存，未提前落库")
    check("新标签甲" in dlg._pending_tags and "新作品集甲" in dlg._pending_cols,
          "对话框内保存暂存项")
    dlg.reject()  # 取消
    check(len(lib.tags_list()) == n_tags0 and len(lib.collections_list()) == n_cols0,
          "TAG-002 取消后数据库无空标签/空作品集")
    check(lib.tags_of(p_tag) == ["已有标签"]
          and [c["id"] for c in lib.collections_of(p_tag)] == [cid0],
          "取消不改已有选择关系")
    # 重复名勾选已有项，不新增
    dlg2 = TagPickDialog(lib, win, p_tag)
    dlg2.new_edit.setText("已有标签")
    dlg2._add_tag()
    check("已有标签" not in dlg2._pending_tags
          and dlg2.tag_checks[tid0].isChecked(),
          "重名标签勾选已有项而非新建")
    dlg2.col_edit.setText("已有集")
    dlg2._add_collection()
    check("已有集" not in dlg2._pending_cols
          and dlg2.col_checks[cid0].isChecked(),
          "重名作品集勾选已有项而非新建")
    # 保存：一次性创建并正确关联（新标签+新作品集 + 取消勾选已有标签/集）
    dlg2.new_edit.setText("新标签乙")
    dlg2._add_tag()
    dlg2.col_edit.setText("新作品集乙")
    dlg2._add_collection()
    dlg2.col_checks[cid0].setChecked(False)
    dlg2._save()
    wait(150)
    tags = {t["name"]: t["id"] for t in lib.tags_list()}
    cols = {c["name"]: c["id"] for c in lib.collections_list()}
    check("新标签乙" in tags and "新作品集乙" in cols and dlg2.changed,
          "TAG-002 保存后一次性创建新标签/作品集")
    check(set(lib.tags_of(p_tag)) == {"已有标签", "新标签乙"},
          f"保存后标签关联正确 ({lib.tags_of(p_tag)})")
    check(cols.get("新作品集乙") in
          {c["id"] for c in lib.collections_of(p_tag)}
          and cid0 not in {c["id"] for c in lib.collections_of(p_tag)},
          "保存后作品集关联正确(新增+移出)")
    # 新建后取消勾选再保存 → 不创建空项
    dlg3 = TagPickDialog(lib, win, p_tag)
    dlg3.new_edit.setText("不应创建标签")
    dlg3._add_tag()
    dlg3._pending_tags["不应创建标签"].setChecked(False)
    dlg3.col_edit.setText("不应创建作品集")
    dlg3._add_collection()
    dlg3._pending_cols["不应创建作品集"].setChecked(False)
    n_tags_before = len(lib.tags_list())
    n_cols_before = len(lib.collections_list())
    dlg3._save()
    wait(100)
    check(len(lib.tags_list()) == n_tags_before
          and len(lib.collections_list()) == n_cols_before,
          "取消勾选的新建项保存时不创建空项")
    # 保存失败：新建作品集创建失败 → 不留下空作品集，对话框不 accept
    dlg4 = TagPickDialog(lib, win, p_tag)
    dlg4.col_edit.setText("会失败的集")
    dlg4._add_collection()
    orig_cc = lib.collection_create

    def boom_cc(name):
        raise RuntimeError("simulated create failure")

    class FakeMB4:
        calls = []

        @classmethod
        def warning(cls, *a, **k):
            cls.calls.append((a, k))
            return None

    lib.collection_create = boom_cc
    old_mb = tpd.QMessageBox
    tpd.QMessageBox = FakeMB4
    try:
        dlg4._save()
    finally:
        lib.collection_create = orig_cc
        tpd.QMessageBox = old_mb
    check("会失败的集" not in {c["name"] for c in lib.collections_list()},
          "TAG-002 保存失败不留下空作品集")
    check(bool(FakeMB4.calls) and not dlg4.changed,
          "TAG-002 保存失败提示且不标记成功/不关闭")

    # =================================================================
    print("[BT-BURST-001] 手动合组时间链过滤", flush=True)
    # =================================================================
    import app.ui.burst_actions as ba
    lib = Library(base / "burst")
    seed_species(lib, ["BA", "BB"])
    d = base / "burst_src"
    d.mkdir()

    def add_burst_photo(name, ts, code, gid, lock=0):
        pid, p = add_photo(lib, d, name, size=(320, 240),
                           color=(100, 100 + len(name) * 7, 150))
        if ts:
            lib.conn.execute(
                "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                (pid, ts))
        lib.conn.execute(
            "UPDATE photos SET group_id=?, group_lock=? WHERE id=?",
            (gid, lock, pid))
        if code:
            lib.add_records(pid, [{"species_code": code,
                                   "confidence": 0.9}])
        lib.conn.commit()
        return pid

    # 当前组 gcur: 10:00:00, 10:00:01
    b1 = add_burst_photo("b1.jpg", "2026-05-21 10:00:00", "BA", "gcur")
    b2 = add_burst_photo("b2.jpg", "2026-05-21 10:00:01", "BA", "gcur")
    # 相邻同种未锁: 10:00:03（距 b2 2s）
    b3 = add_burst_photo("b3.jpg", "2026-05-21 10:00:03", "BA", "g1")
    # 链式: 10:00:04.5 距 b3 1.5s
    b4 = add_burst_photo("b4.jpg", "2026-05-21 10:00:04", "BA", "g2")
    # 远时间同种同日: 10:30:00
    b5 = add_burst_photo("b5.jpg", "2026-05-21 10:30:00", "BA", "g3")
    # 不同种相邻: BB
    b6 = add_burst_photo("b6.jpg", "2026-05-21 10:00:02", "BB", "g4")
    # 相邻同种但锁定
    b7 = add_burst_photo("b7.jpg", "2026-05-21 10:00:02", "BA", "g5", lock=1)
    # 无 EXIF 时间同种
    b8 = add_burst_photo("b8.jpg", None, "BA", "g6")
    # 跨日期（23:59:59 当前组 vs 次日 00:00:00）
    n1 = add_burst_photo("n1.jpg", "2026-05-21 23:59:59", "BA", "gmid")
    n2 = add_burst_photo("n2.jpg", "2026-05-22 00:00:00", "BA", "gnext")

    class FakeMBB:
        Yes, No = 1, 2
        info = []
        questions = []

        @classmethod
        def information(cls, *a, **k):
            cls.info.append((a[1] if len(a) > 1 else "",
                             a[2] if len(a) > 2 else ""))
            return None

        @classmethod
        def question(cls, *a, **k):
            cls.questions.append((a[1] if len(a) > 1 else "",
                                  a[2] if len(a) > 2 else ""))
            return cls.Yes

    old_mb = ba.QMessageBox
    ba.QMessageBox = FakeMBB
    try:
        FakeMBB.info.clear()
        FakeMBB.questions.clear()
        before_g = {r["id"]: (r["group_id"], r["group_lock"])
                    for r in lib.conn.execute(
                        "SELECT id, group_id, group_lock FROM photos")}
        ba._merge_adjacent(lib, win, win, b1)
        after = {r["id"]: (r["group_id"], r["group_lock"])
                 for r in lib.conn.execute(
                     "SELECT id, group_id, group_lock FROM photos")}
        merged = {i for i in after if after[i][0] == f"g{min(b1, b2, b3, b4)}"}
        check({b1, b2, b3, b4} <= merged,
              f"相邻/≤2s链同种帧被并入 ({sorted(merged)})")
        check(b5 not in merged and after[b5][0] == "g3",
              "远时间同种帧不并入")
        check(b6 not in merged and after[b6][0] == "g4",
              "不同鸟种帧不并入")
        check(b7 not in merged and after[b7] == ("g5", 1),
              "锁定帧不并入且人工锁语义不变")
        check(b8 not in merged and after[b8][0] == "g6",
              "无 EXIF 拍摄时间帧不并入")
        check(all(after[i][1] == 1 for i in (b1, b2, b3, b4)),
              "并入后整组锁定")
        check(len(FakeMBB.questions) == 1
              and "2 张" in str(FakeMBB.questions[-1][1])
              or "2" in str(FakeMBB.questions[-1][1]),
              f"确认框只报告 2 张相邻候选 ({FakeMBB.questions[-1][1][:60] if FakeMBB.questions else ''})")
        # 跨日期：n2 不被并入 gmid，且提示时间过滤
        FakeMBB.info.clear()
        ba._merge_adjacent(lib, win, win, n1)
        after2 = {r["id"]: (r["group_id"], r["group_lock"])
                  for r in lib.conn.execute(
                      "SELECT id, group_id, group_lock FROM photos")}
        check(n2 not in {i for i in after2 if after2[i][0] == "gmid"},
              "跨日期相邻同种帧不并入")
        check(bool(FakeMBB.info) and
              ("相邻时间" in str(FakeMBB.info[-1][1])
               or "未合并" in str(FakeMBB.info[-1][1])),
              f"跨日期无候选时给出时间范围提示 ({FakeMBB.info[-1][1][:50] if FakeMBB.info else ''})")
    finally:
        ba.QMessageBox = old_mb

    # =================================================================
    print("[BT-LIFE-STAT-001] 生涯之最按照片去重", flush=True)
    # =================================================================
    from app.ui.life_page import LifePage
    lib = Library(base / "life")
    seed_species(lib, ["LA", "LB", "LC"])
    d = base / "life_src"
    d.mkdir()
    lp1, _ = add_photo(lib, d, "l1.jpg", color=(120, 80, 80))
    lp2, _ = add_photo(lib, d, "l2.jpg", color=(80, 120, 80))
    lp3, _ = add_photo(lib, d, "l3.jpg", color=(80, 80, 120))
    lp4, _ = add_photo(lib, d, "l4.jpg", color=(120, 120, 80))
    lp5, _ = add_photo(lib, d, "l5.jpg", color=(100, 100, 140))
    lp6, _ = add_photo(lib, d, "l6.jpg", color=(140, 100, 100))
    # LA: lp1 同照片两条同种记录(rank1+2)，lp2 1条，lp3 拒绝片 1条
    lib.add_records(lp1, [{"species_code": "LA", "confidence": 0.9},
                          {"species_code": "LA", "confidence": 0.8}])
    lib.add_records(lp2, [{"species_code": "LA", "confidence": 0.9}])
    lib.add_records(lp3, [{"species_code": "LA", "confidence": 0.9}])
    lib.set_pick([lp3], "reject")
    # LB: lp4、lp5
    lib.add_records(lp4, [{"species_code": "LB", "confidence": 0.9}])
    lib.add_records(lp5, [{"species_code": "LB", "confidence": 0.9}])
    # LC: lp6 两条同种记录也只计 1
    lib.add_records(lp6, [{"species_code": "LC", "confidence": 0.9},
                          {"species_code": "LC", "confidence": 0.8}])
    lib.conn.commit()
    stat = lib.conn.execute(
        "SELECT eff_code, COUNT(DISTINCT photo_id) c FROM v_records "
        "GROUP BY eff_code ORDER BY c DESC").fetchall()
    counts = {r["eff_code"]: r["c"] for r in stat}
    check(counts == {"LA": 3, "LB": 2, "LC": 1},
          f"合成库 DISTINCT photo 计数正确 ({counts})")

    class LifeStub:
        pass

    stub = LifeStub()
    stub.lib = lib
    stub.win = win
    stub._today = lambda: datetime.date.today()
    card = LifePage._life_best(stub)
    texts = [lb.text() for lb in card.findChildren(QLabel)] if card else []
    joined = "\n".join(texts)
    check("拍摄最多" in joined, "生涯之最卡渲染")
    check("鸟LA×3" in joined and "鸟LA×4" not in joined,
          f"LIFE-STAT-001 同照片同种多记录只计1、拒绝片不扣除 ({joined[:160]})")
    check("鸟LB×2" in joined and "鸟LC×1" in joined,
          "多照片累加与其他物种计数正确")
    # 确认旧口径 COUNT(*) 会不同（证明断言能区分修复）
    old_counts = {r["eff_code"]: r["c"] for r in lib.conn.execute(
        "SELECT eff_code, COUNT(*) c FROM v_records GROUP BY eff_code")}
    check(old_counts["LA"] == 4 and counts["LA"] == 3,
          f"旧 COUNT(*)={old_counts['LA']} vs 新 DISTINCT={counts['LA']}")

    # 收尾
    win.close()
    for w in [w for w in app.topLevelWidgets()]:
        try:
            w.close()
        except Exception:
            pass
    wait(100)
    print()
    print("B5_UI_CORE SUMMARY: %d failed / %d checks" % (
        len(FAILED), len(CHECKS)))
    print("B5_UI_CORE RESULT:", "PASS" if not FAILED else "FAIL")
    if FAILED:
        for f in FAILED:
            print("  - " + f)
    sys.exit(0 if not FAILED else 1)


if __name__ == "__main__":
    main()
