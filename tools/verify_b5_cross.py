# -*- coding: utf-8 -*-
"""B5 跨模块联合验证（真窗口平台）：
  SP-002 × LIFE-STAT-001（同统计查询域：首见排序确定性 + 生涯之最照片去重）
  SP-001 × TL-001（同签名失效类：人工确认/标签关系分别驱动两页刷新）
  MED-001 × MED-002 × CMP-002（同媒体容错域：缓存自愈/原图损坏/查看器/对比占位）

用法: .venv/Scripts/python.exe -X utf8 tools/verify_b5_cross.py [base_dir]
"""
from __future__ import annotations

import datetime
import os
import shutil
import sys
import tempfile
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


def make_img(path: Path, size=(640, 480), color=(80, 130, 180)):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", size, color)
    dr = ImageDraw.Draw(im)
    dr.rectangle((20, 20, size[0] - 20, size[1] - 20),
                 outline=(230, 80, 40), width=10)
    dr.ellipse((size[0] // 3, size[1] // 3, size[0] * 2 // 3,
                size[1] * 2 // 3), fill=(240, 200, 60))
    im.save(path, "JPEG", quality=92)
    return path


def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(
        tempfile.mkdtemp(prefix="bt_b5_cross_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True)
    from PySide6.QtCore import Qt, QEventLoop, QTimer, Signal
    from PySide6.QtWidgets import QApplication, QWidget, QLabel, QComboBox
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

        def switch_to(self, _n):
            pass

    def wait(ms=200):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def seed(lib, codes):
        for c in codes:
            lib.conn.execute(
                "INSERT OR IGNORE INTO species(code,cn,en) VALUES(?,?,?)",
                (c, f"鸟{c}", f"Bird {c}"))
        lib.conn.commit()

    def addp(lib, d, name, color=(80, 130, 180), size=(640, 480)):
        p = d / name
        make_img(p, size, color)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, size[0], size[1], 0)
        lib.conn.commit()
        return pid, p

    win = Win()
    win.resize(1100, 760)
    win.show()
    wait(120)

    # =================================================================
    print("[联合1] SP-002 × LIFE-STAT-001 统计查询域", flush=True)
    # =================================================================
    from app.ui.life_page import LifePage
    lib = Library(base / "joint_stats")
    seed(lib, ["JA", "JB", "JC"])
    d = base / "joint_stats_src"
    d.mkdir()
    p1, _ = addp(lib, d, "j1.jpg", (100, 80, 80))
    p2, _ = addp(lib, d, "j2.jpg", (80, 100, 80))
    p3, _ = addp(lib, d, "j3.jpg", (80, 80, 100))
    p4, _ = addp(lib, d, "j4.jpg", (120, 100, 70))
    ts = "2026-06-01 08:00:00"
    for pid in (p1, p2, p3, p4):
        lib.conn.execute("INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                         (pid, ts))
    lib.conn.commit()
    # 三个物种首见时间相同；JA 照片同种多条记录（旧 COUNT(*) 会多计）
    lib.add_records(p1, [{"species_code": "JA", "confidence": 0.9},
                         {"species_code": "JA", "confidence": 0.8}])
    lib.add_records(p2, [{"species_code": "JA", "confidence": 0.9}])
    lib.add_records(p3, [{"species_code": "JB", "confidence": 0.9}])
    lib.add_records(p4, [{"species_code": "JC", "confidence": 0.9},
                         {"species_code": "JC", "confidence": 0.8}])
    lib.conn.commit()
    l1 = [(x["code"], x["lifer_no"], x["photo_id"]) for x in lib.lifers()]
    l2 = [(x["code"], x["lifer_no"], x["photo_id"]) for x in lib.lifers()]
    check(l1 == l2 and [x[0] for x in l1] == ["JA", "JB", "JC"],
          f"SP-002 同首见时间编号稳定且按 code 排序 ({l1})")
    ov = {o["code"]: o for o in lib.species_overview()}
    check([o["code"] for o in lib.species_overview()] == ["JA", "JB", "JC"]
          and ov["JA"]["n"] == 2 and ov["JC"]["n"] == 1,
          "SP-002 species_overview 顺序与照片数一致")

    class LifeStub:
        pass
    stub = LifeStub()
    stub.lib = lib
    stub.win = win
    stub._today = lambda: datetime.date.today()
    card = LifePage._life_best(stub)
    txt = "\n".join(lb.text() for lb in card.findChildren(QLabel) if card)
    check("鸟JA×2" in txt and "鸟JA×3" not in txt,
          f"LIFE-STAT-001 统计按 DISTINCT photo 且首见同时间不漂移 ({txt[:80]})")
    # 同时间首见种在生涯之最使用同一有效鸟种口径
    check("鸟JB×1" in txt and "鸟JC×1" in txt,
          "同首见时间其他物种计数正确")
    lib.conn.close()

    # =================================================================
    print("[联合2] SP-001 × TL-001 签名失效类", flush=True)
    # =================================================================
    import app.ui.species_page as sp
    from app.ui.timeline import TimelinePage
    lib = Library(base / "joint_sig")
    seed(lib, ["KA", "KB"])
    d = base / "joint_sig_src"
    d.mkdir()
    s1, _ = addp(lib, d, "s1.jpg", (90, 110, 130))
    s2, _ = addp(lib, d, "s2.jpg", (130, 110, 90))
    lib.conn.execute("INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                     (s1, "2026-07-01 09:00:00"))
    lib.conn.execute("INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                     (s2, "2026-07-02 09:00:00"))
    lib.add_records(s1, [{"species_code": "KA", "confidence": 0.9}])
    lib.add_records(s2, [{"species_code": "KA", "confidence": 0.9}])
    lib.conn.commit()
    win2 = Win()
    win2.resize(1200, 820)
    win2.show()
    spage = sp.SpeciesPage(lib, win2)
    spage.resize(1100, 760)
    spage.show()
    tl = TimelinePage(lib, win2)
    tl.resize(1150, 760)
    tl.show()
    tl.refresh(force=True)
    spage.refresh()
    wait(300)
    ss0, ts0 = spage._data_sig(), tl._data_sig()
    # 人工确认/改判 s1 为 KB：只改 confirmed_code
    lib.set_species_batch([s1], "KB")
    ss1, ts1 = spage._data_sig(), tl._data_sig()
    check(ss1 != ss0, "SP-001 改判后鸟种页签名失效")
    check(ts1 != ts0, "TL-001 同次改判后时间线签名同样失效")
    spage.refresh()
    tl.refresh()
    wait(250)
    check(spage.title.title_label.text().startswith("鸟种库 · 2 种")
          and {o["code"]: o["n"] for o in lib.species_overview()}
          == {"KA": 1, "KB": 1},
          f"改判后鸟种页列表刷新 ({spage.title.title_label.text()})")
    tl_data = lib.timeline()
    main_codes = {p["id"]: p["main_code"] for v in tl_data.values() for p in v}
    check(main_codes.get(s1) == "KB", "改判后时间线数据使用生效种 KB")
    # 时间线标签关系变化：只影响时间线签名并刷新筛选；鸟种页签名不受无关标签影响
    ss_before, ts_before = spage._data_sig(), tl._data_sig()
    lib.photo_tags_set(s2, ["暮色"])
    ss_after, ts_after = spage._data_sig(), tl._data_sig()
    check(ts_after != ts_before, "TL-001 标签关系变化仅使时间线签名失效")
    check(ss_after == ss_before, "SP-001 标签变化不误触发鸟种页重建(签名稳定)")
    tl.refresh()
    wait(200)
    check(tl.tag_filter.count() >= 2, "时间线标签筛选刷新")
    # 作品集关系
    cid = lib.collection_create("专题")
    ts_b2 = tl._data_sig()
    lib.collection_set_photos(cid, [s1, s2])
    check(tl._data_sig() != ts_b2, "TL-001 作品集关系变化使时间线签名失效")
    spage.close()
    tl.close()
    win2.close()

    # =================================================================
    print("[联合3] MED-001 × MED-002 × CMP-002 媒体容错域", flush=True)
    # =================================================================
    from app.ui.viewer import PhotoViewer
    from app.ui.compare_dialog import CompareDialog
    lib = Library(base / "joint_media")
    seed(lib, ["MA"])
    d = base / "joint_media_src"
    d.mkdir()
    off_root = ""
    for letter in "QRSTUVWXYZ":
        if not os.path.exists(f"{letter}:\\"):
            off_root = f"{letter}:\\"
            break
    off_root = off_root or "Z:\\"
    p_ok, ok_path = addp(lib, d, "ok.jpg", (70, 150, 90))
    p_bad, bad_path = addp(lib, d, "bad.jpg", (150, 70, 90))
    p_off, off_path = addp(lib, d, "off.jpg", (90, 90, 150))
    p_miss, miss_path = addp(lib, d, "miss.jpg", (120, 100, 80))
    for pid in (p_ok, p_bad, p_off, p_miss):
        lib.conn.execute(
            "UPDATE photos SET group_id='gjoint', group_lock=1 WHERE id=?",
            (pid,))
        lib.add_records(pid, [{"species_code": "MA", "confidence": 0.9}])
    lib.set_aesthetic(p_ok, 8.0)
    lib.set_aesthetic(p_bad, 6.0)
    lib.set_aesthetic(p_off, 5.0)
    lib.set_aesthetic(p_miss, 4.0)
    lib.conn.commit()
    # 1) 正常原图 → 缩略图生成后损坏缓存 → 自愈；原图不变
    h_ok = lib.conn.execute("SELECT file_hash FROM photos WHERE id=?",
                            (p_ok,)).fetchone()[0]
    tp_ok, st_ok = media.ensure_thumbnail_status(lib.root, ok_path, h_ok, 256)
    check(tp_ok is not None and media._is_decodable(tp_ok), "联合: 正常缩略图生成")
    tp_ok.write_bytes(b"broken thumb cache")
    check(media.cached_thumbnail(lib.root, h_ok, 256) is None,
          "MED-002 缓存损坏不被 cached_thumbnail 返回")
    tp_ok2, st_ok2 = media.ensure_thumbnail_status(lib.root, ok_path, h_ok, 256)
    check(tp_ok2 is not None and media._is_decodable(tp_ok2)
          and st_ok2 == "repaired_corrupt_cache",
          "MED-002 缓存损坏自愈成功")
    # 2) 损坏原图 + 损坏缓存：缩略图明确失败、不删原图；查看器/对比同为解码失败占位
    bad_path.write_bytes(b"corrupt original jpeg \x00\x01")
    bad_hash_before = media.file_hash(bad_path)
    h_bad = lib.conn.execute("SELECT file_hash FROM photos WHERE id=?",
                             (p_bad,)).fetchone()[0]
    media.thumb_path(lib.root, h_bad, 256).write_bytes(b"broken thumb")
    r_bad, st_bad = media.ensure_thumbnail_status(lib.root, bad_path, h_bad, 256)
    check(r_bad is None and st_bad == "source_unreadable",
          f"MED-002 受损原图明确状态 ({st_bad})")
    check(bad_path.exists() and media.file_hash(bad_path) == bad_hash_before,
          "MED-002 失败不删除/不修改原图")
    pv = PhotoViewer(lib, win, p_bad, [p_bad, p_off, p_miss, p_ok])
    pv.resize(1000, 720)
    pv.show()
    wait(250)
    ov_txt = (pv.view._overlay.text()
              if getattr(pv.view, "_overlay", None) else "")
    check("原图文件存在但无法解码" in ov_txt and pv.view._item.pixmap().isNull(),
          "MED-001 受损原图查看器显示解码失败占位")
    pv.close()
    miss_path.unlink()
    lib.conn.execute("UPDATE photos SET path=? WHERE id=?",
                     (off_root + "joint_off.jpg", p_off))
    lib.conn.commit()
    cd = CompareDialog(lib, win, p_ok)
    cd.resize(1100, 760)
    cd.show()
    wait(250)
    check(len(cd.frames) == 4, "联合: 对比载入 4 帧")
    # A 格切到损坏原图 → 与 MED-001 同口径占位
    cd.a_idx = cd.frames.index(next(f for f in cd.frames if f["id"] == p_bad))
    cd._render()
    wait(120)
    ov_c = getattr(cd.views[0], "_overlay", None)
    check(ov_c is not None and ov_c.isVisible()
          and "原图文件存在但无法解码" in ov_c.text()
          and cd.views[0]._item.pixmap().isNull(),
          "CMP-002 与 MED-001 解码失败占位口径一致")
    # 3) 缺失/离线：对比与查看器占位，同时媒体对缺失原图不崩溃
    cd.a_idx = cd.frames.index(next(f for f in cd.frames if f["id"] == p_miss))
    cd._render()
    wait(100)
    t_m = cd.views[0]._overlay.text() if getattr(cd.views[0], "_overlay", None) else ""
    check("原始照片文件不存在" in t_m, "CMP-002 缺失占位")
    cd.a_idx = cd.frames.index(next(f for f in cd.frames if f["id"] == p_off))
    cd._render()
    wait(100)
    t_o = cd.views[0]._overlay.text() if getattr(cd.views[0], "_overlay", None) else ""
    check("原图离线" in t_o, "CMP-002 离线占位")
    # 4) 正常图在修复后的缩略图/查看器/对比全部恢复
    cd.a_idx = cd.frames.index(next(f for f in cd.frames if f["id"] == p_ok))
    cd._render()
    wait(120)
    check(cd.views[0]._item.pixmap() is not None
          and not cd.views[0]._item.pixmap().isNull()
          and (getattr(cd.views[0], "_overlay", None) is None
               or not cd.views[0]._overlay.isVisible()),
          "联合: 正常照片自愈缩略图/对比显示恢复")
    check(media.ensure_thumbnail(lib.root, ok_path, h_ok, 256) is not None,
          "联合: 正常原图缩略图缓存可用")
    cd.close()
    lib.conn.close()
    win.close()
    for w in list(app.topLevelWidgets()):
        try:
            w.close()
        except Exception:
            pass
    wait(100)
    print()
    print("B5_CROSS SUMMARY: %d failed / %d checks" % (len(FAILED), len(CHECKS)))
    print("B5_CROSS RESULT:", "PASS" if not FAILED else "FAIL")
    if FAILED:
        for f in FAILED:
            print("  - " + f)
    sys.exit(0 if not FAILED else 1)


if __name__ == "__main__":
    main()
