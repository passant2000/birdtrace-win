# -*- coding: utf-8 -*-
"""B5 界面真窗口截图（改前/改后 × 100%/150% × 浅/深主题 × 横竖图）。

真窗口平台运行（不设 QT_QPA_PLATFORM=offscreen）；每个 (label, theme, scale)
是一个独立子进程（QT_SCALE_FACTOR 必须在 QApplication 前生效）。改前截图
来自 f28c759 基线 app 副本（--app-root），改后来自当前工作树。

用法:
  .venv/Scripts/python.exe -X utf8 tools/verify_b5_ui_shots.py \
      [--out docs/impl_41/B5/shots] [--before-root D:/tmp2/_b5_before_src]
  .venv/Scripts/python.exe -X utf8 tools/verify_b5_ui_shots.py --worker \
      --app-root <root> --label after --theme light --scale 1.0 --out <dir> --work <dir>
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent


def worker(args):
    scale = str(args.scale)
    os.environ["QT_SCALE_FACTOR"] = scale
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    app_root = Path(args.app_root).resolve()
    sys.path.insert(0, str(app_root))
    # 确认导入的是指定 app 副本
    import app as app_pkg
    print(f"WORKER label={args.label} theme={args.theme} scale={scale} "
          f"app={app_pkg.__file__}", flush=True)

    from PIL import Image, ImageDraw
    from PySide6.QtCore import Qt, QEventLoop, QTimer, Signal
    from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QMessageBox,
                                   QComboBox)
    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    from app import theme, i18n
    theme.apply_theme(app, args.theme)
    i18n.set_lang("zh")
    from app.db import Library
    import app.media as media

    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work = Path(args.work).resolve()
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    label, theme_name, scale_tag = args.label, args.theme, scale
    captured: list[str] = []
    failed: list[str] = []

    def wait(ms=250):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def make_img(path: Path, size=(640, 480), color=(80, 130, 180)):
        im = Image.new("RGB", size, color)
        dr = ImageDraw.Draw(im)
        dr.rectangle((20, 20, size[0] - 20, size[1] - 20),
                     outline=(230, 80, 40), width=12)
        dr.ellipse((size[0] // 3, size[1] // 3, size[0] * 2 // 3,
                    size[1] * 2 // 3), fill=(240, 200, 60))
        im.save(path, "JPEG", quality=92)
        return path

    def seed(lib, codes):
        for c in codes:
            lib.conn.execute(
                "INSERT OR IGNORE INTO species(code,cn,en) VALUES(?,?,?)",
                (c, f"鸟{c}", f"Bird {c}"))
        lib.conn.commit()

    def new_lib(name):
        root = work / name
        src = work / f"{name}_src"
        src.mkdir(parents=True, exist_ok=True)
        lib = Library(root)
        return lib, src

    def add_photo(lib, src, name, size=(640, 480), color=(80, 130, 180),
                  make_file=True, fhash=None):
        p = src / name
        if make_file:
            make_img(p, size, color)
        fh = fhash or (media.file_hash(p) if p.exists() else (name * 10)[:40])
        pid = lib.add_photo(str(p), fh,
                            p.stat().st_size if p.exists() else 1234,
                            p.stat().st_mtime if p.exists() else 0,
                            size[0], size[1], 0)
        lib.conn.commit()
        return pid, p

    def grab(widget, scene, suffix=""):
        name = f"{label}_{scene}{suffix}_{theme_name}_{scale_tag}.png"
        path = out / name
        pm = widget.grab()
        pm.save(str(path))
        captured.append(name)
        print(f"CAPTURED {name} ({pm.width()}x{pm.height()})", flush=True)

    def close_all(*widgets):
        for w in widgets:
            try:
                if w is not None:
                    w.close()
                    w.deleteLater()
            except Exception:
                pass
        wait(80)

    class Host(QWidget):
        library_changed = Signal()

        def __init__(self, size=(1200, 800)):
            super().__init__()
            self.resize(*size)
            self.worker = None
            self.pages = {}
            self.assets = None

        def switch_to(self, _n):
            pass

    def run_modal_shots(prefix, fn, answer_yes=False):
        """运行会弹模态框的 fn；每次模态出现时抓图并关闭(可连续抓多张)。"""
        got = []
        timer = QTimer()
        timer.setInterval(80)

        def tick():
            w = QApplication.activeModalWidget()
            if w is None or not w.isVisible():
                return
            idx = len(got) + 1
            name = f"{label}_{prefix}_{idx}_{theme_name}_{scale_tag}.png"
            pm = w.grab()
            pm.save(str(out / name))
            captured.append(name)
            got.append(name)
            print(f"CAPTURED {name} ({pm.width()}x{pm.height()})", flush=True)
            if isinstance(w, QMessageBox):
                want = QMessageBox.Yes if answer_yes else QMessageBox.No
                btn = w.button(want) or w.button(QMessageBox.Ok)
                if btn is not None:
                    btn.click()
                    return
            w.close()

        timer.timeout.connect(tick)
        timer.start()
        try:
            fn()
            # 处理可能的延迟模态
            t0 = time.time()
            while time.time() - t0 < 0.25:
                app.processEvents()
                time.sleep(0.02)
        finally:
            timer.stop()
        return got

    # ---------------- scenes ----------------
    def scene_species_sp001():
        from app.ui.species_page import SpeciesPage
        lib, src = new_lib("sp001")
        seed(lib, ["SA", "SB"])
        p1, _ = add_photo(lib, src, "p1.jpg", (640, 480), (120, 90, 60))
        p2, _ = add_photo(lib, src, "p2.jpg", (640, 480), (60, 160, 90))
        lib.add_records(p1, [{"species_code": "SA", "confidence": 0.9}])
        lib.add_records(p2, [{"species_code": "SB", "confidence": 0.9}])
        lib.conn.commit()
        host = Host((1000, 720))
        host.show()
        page = SpeciesPage(lib, host)
        page.resize(1000, 720)
        page.show()
        page.refresh()
        wait(350)
        lib.set_species_batch([p1], "SB")     # 人工确认改判，只改 confirmed_code
        page.refresh()                        # 非 force：靠签名判断是否重建
        wait(350)
        grab(page, "species_sp001")
        page.close(); host.close()

    def scene_viewer_view001():
        from app.ui.viewer import PhotoViewer
        lib, src = new_lib("view001")
        seed(lib, ["VA", "VB", "VC", "VD", "VE", "VF"])
        p, _ = add_photo(lib, src, "portrait_view.jpg", (480, 700),
                         (90, 140, 190))
        top5 = [{"code": c, "prob": 0.9 - i * 0.1}
                for i, c in enumerate(["VA", "VB", "VC", "VD", "VE"])]
        lib.add_records(p, [{"species_code": "VA", "confidence": 0.9,
                             "top5": top5}])
        lib.conn.commit()
        rid = lib.conn.execute(
            "SELECT id FROM records WHERE photo_id=?", (p,)).fetchone()[0]
        lib.set_confirmed(rid, "VF")          # 不在 top5
        host = Host((1180, 800))
        host.show()
        dlg = PhotoViewer(lib, host, p, [p])
        dlg.resize(1180, 800)
        dlg.show()
        wait(500)
        grab(dlg, "viewer_view001")
        dlg.close(); host.close()

    def scene_viewer_med001():
        from app.ui.viewer import PhotoViewer
        lib, src = new_lib("med001")
        seed(lib, ["MA"])
        p, path = add_photo(lib, src, "corrupt_land.jpg", (700, 460),
                            (120, 90, 90))
        path.write_bytes(b"this is not a decodable jpeg \x00\x01\x02")
        lib.add_records(p, [{"species_code": "MA", "confidence": 0.9}])
        lib.conn.commit()
        host = Host((1000, 720))
        host.show()
        dlg = PhotoViewer(lib, host, p, [p])
        dlg.resize(1100, 760)
        dlg.show()
        wait(400)
        grab(dlg, "viewer_med001")
        dlg.close(); host.close()

    def scene_compare_cmp001():
        from app.ui.compare_dialog import CompareDialog
        lib, src = new_lib("cmp001")
        seed(lib, ["CA"])
        pids = []
        for nm, aes, col in (("a.jpg", 8.0, (120, 70, 70)),
                             ("b.jpg", 5.0, (70, 120, 70)),
                             ("c.jpg", 3.0, (80, 80, 140)),
                             ("d.jpg", 7.0, (120, 110, 60))):
            p, _ = add_photo(lib, src, nm, (640, 440), col)
            lib.conn.execute("UPDATE photos SET group_id='gcmp' WHERE id=?",
                             (p,))
            lib.set_aesthetic(p, aes)
            lib.add_records(p, [{"species_code": "CA", "confidence": 0.8,
                                 "box": [120, 100, 520, 380]}])
            pids.append(p)
        lib.conn.commit()
        host = Host()
        host.show()
        cd = CompareDialog(lib, host, pids[0])
        cd.resize(1120, 780)
        cd.show()
        wait(300)
        cd.mode_combo.setCurrentIndex(2)    # 宽松模式
        wait(150)
        # A 格切到当前推荐第2张(D)，再把它标拒绝 → 重排后 B 格应变化
        cur_b_id = cd._b_cur()["id"]
        cd.a_idx = cd.frames.index(next(f for f in cd.frames
                                        if f["id"] == cur_b_id))
        cd._pick("reject")
        wait(250)
        grab(cd, "compare_cmp001")
        cd.close(); host.close()

    def _compare_cmp002(portrait: bool, scene: str):
        from app.ui.compare_dialog import CompareDialog
        lib, src = new_lib(scene)
        seed(lib, ["CB"])
        size_n = (480, 680) if portrait else (680, 460)
        pn, _ = add_photo(lib, src, "normal.jpg", size_n, (70, 140, 100))
        pc, pc_path = add_photo(lib, src, "corrupt.jpg", (640, 440),
                                (140, 70, 70))
        pc_path.write_bytes(b"broken image bytes \x00\x01")
        po, _ = add_photo(lib, src, "other.jpg", (640, 440), (80, 90, 150))
        for p, aes in ((pn, 10.0), (pc, 9.0), (po, 5.0)):
            lib.conn.execute("UPDATE photos SET group_id='gcmp2' WHERE id=?",
                             (p,))
            lib.set_aesthetic(p, aes)
            lib.add_records(p, [{"species_code": "CB", "confidence": 0.8,
                                 "box": [100, 80, 500, 360]}])
        lib.conn.commit()
        host = Host()
        host.show()
        cd = CompareDialog(lib, host, pn)
        cd.resize(1120, 780)
        cd.show()
        wait(350)
        grab(cd, scene)
        cd.close(); host.close()

    def scene_compare_cmp002_land():
        _compare_cmp002(False, "compare_cmp002_land")

    def scene_compare_cmp002_port():
        _compare_cmp002(True, "compare_cmp002_port")

    def scene_timeline_tl001():
        from app.ui.timeline import TimelinePage
        lib, src = new_lib("tl001")
        seed(lib, ["TA"])
        pids = []
        for i in range(5):
            p, _ = add_photo(lib, src, f"t{i}.jpg", (600, 420),
                             (70 + i * 18, 110, 150 - i * 10))
            lib.conn.execute(
                "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                (p, f"2026-05-{10 + i:02d} 09:00:0{i}"))
            lib.add_records(p, [{"species_code": "TA", "confidence": 0.85}])
            pids.append(p)
        lib.conn.commit()
        lib.photo_tags_set(pids[0], ["旅拍"])
        lib.photo_tags_set(pids[1], ["旅拍"])
        host = Host((1280, 840))
        host.show()
        tl = TimelinePage(lib, host)
        tl.resize(1260, 820)
        tl.show()
        tl.refresh(force=True)
        wait(450)
        # 选中「旅拍」标签筛选（2 张）
        tag_id = next(t["id"] for t in lib.tags_list() if t["name"] == "旅拍")
        idx = tl.tag_filter.findData(tag_id)
        if idx >= 0:
            tl.tag_filter.setCurrentIndex(idx)
            tl.refresh(force=True)
            wait(350)
        # 另一页给第 3 张照片加同一标签；仅非 force refresh，依赖 TL-001 签名
        lib.photo_tags_set(pids[2], ["旅拍"])
        tl.refresh()
        wait(400)
        grab(tl, "timeline_tl001")
        tl.close(); host.close()

    def scene_timeline_select001():
        from app.ui.timeline import TimelinePage
        lib, src = new_lib("select001")
        seed(lib, ["TA"])
        pids = []
        for i in range(8):
            p, _ = add_photo(lib, src, f"s{i}.jpg", (560, 400),
                             (70 + i * 15, 105, 145 - i * 8))
            lib.conn.execute(
                "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                (p, f"2026-06-{10 + i:02d} 09:00:0{i}"))
            lib.add_records(p, [{"species_code": "TA", "confidence": 0.85}])
            pids.append(p)
        lib.conn.commit()
        lib.set_pick([pids[1]], "keep")
        lib.set_pick([pids[5]], "reject")
        lib.flush_sidecars()
        host = Host((1280, 840))
        host.show()
        tl = TimelinePage(lib, host)
        tl.resize(1260, 820)
        tl.show()
        tl.refresh(force=True)
        wait(400)
        tl._toggle_select()
        wait(350)
        tl._selected = {pids[0], pids[1], pids[5]}
        tl._sync_sel_ui()
        lib.remove_photo(pids[0])       # 其他页面移除选中照片
        tl.refresh(force=True)          # 清理失效 ID
        wait(350)
        tl.pick_filter.setCurrentIndex(1)   # 保留筛选: p5 隐藏
        tl.refresh(force=True)
        wait(400)
        grab(tl, "timeline_select001")
        tl.close(); host.close()

    def _share_priv(portrait: bool, scene: str):
        from app.ui.share_dialog import ShareDialog
        lib, src = new_lib(scene)
        seed(lib, ["PA"])
        size = (560, 760) if portrait else (760, 560)
        p, _ = add_photo(lib, src, "share.jpg", size, (110, 130, 150))
        lib.conn.execute("INSERT INTO batches(region_id) VALUES('CN-31')")
        bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
        lib.conn.execute("UPDATE photos SET batch_id=? WHERE id=?", (bid, p))
        sid = lib.create_spot("奥森南园", 40.0035, 116.395,
                              short_name="奥森", city="上海市")
        lib.set_photos_spot([p], sid)
        lib.add_records(p, [{"species_code": "PA", "confidence": 0.9}])
        lib.conn.commit()
        host = Host()
        host.show()
        dlg = ShareDialog(lib, host, p)
        dlg.show()
        wait(450)
        grab(dlg, scene)
        if hasattr(dlg, "place_spot_toggle"):
            dlg.place_spot_toggle.setChecked(True)
            wait(200)
            grab(dlg, scene, "_spot_on")
        dlg.close(); host.close()

    def scene_share_priv_land():
        _share_priv(False, "share_priv_land")

    def scene_share_priv_port():
        _share_priv(True, "share_priv_port")

    def scene_tag_dialog():
        from app.ui.tag_pick_dialog import TagPickDialog
        lib, src = new_lib("tag")
        seed(lib, ["GA"])
        p, _ = add_photo(lib, src, "tag.jpg", (640, 440), (100, 120, 140))
        lib.tag_create("已有标签")
        lib.photo_tags_set(p, ["已有标签"])
        lib.collection_create("已有合集")
        lib.conn.commit()
        host = Host()
        host.show()
        d1 = TagPickDialog(lib, host, p)
        d1.new_edit.setText("蓝喉蜂虎")
        d1._add_tag()
        d1.col_edit.setText("华东专题")
        d1._add_collection()
        d1.reject()                         # 取消
        wait(100)
        d2 = TagPickDialog(lib, host, p)    # 重新打开看是否留下空项
        d2.resize(420, 520)
        d2.show()
        wait(300)
        grab(d2, "tag_dialog")
        d2.close(); host.close()

    def scene_life_stats():
        from app.ui.life_page import LifePage
        lib, src = new_lib("life")
        seed(lib, ["LA", "LB", "LC"])
        lp = []
        for i, col in enumerate(((120, 80, 80), (80, 120, 80),
                                 (80, 80, 120), (120, 120, 80),
                                 (100, 100, 140))):
            p, _ = add_photo(lib, src, f"l{i}.jpg", (640, 440), col)
            lp.append(p)
        ts = "2026-04-01 08:00:00"
        for p in lp:
            lib.conn.execute("INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                             (p, ts))
        lib.add_records(lp[0], [{"species_code": "LA", "confidence": 0.9},
                                {"species_code": "LA", "confidence": 0.8}])
        lib.add_records(lp[1], [{"species_code": "LA", "confidence": 0.9}])
        lib.add_records(lp[2], [{"species_code": "LA", "confidence": 0.9}])
        lib.set_pick([lp[2]], "reject")     # 拒绝片不从统计扣除
        lib.add_records(lp[3], [{"species_code": "LB", "confidence": 0.9}])
        lib.add_records(lp[4], [{"species_code": "LC", "confidence": 0.9},
                                {"species_code": "LC", "confidence": 0.8}])
        lib.conn.commit()
        host = Host((1120, 820))
        host.show()
        page = LifePage(lib, host)
        page.resize(1100, 800)
        page.show()
        page.refresh()
        wait(600)
        try:
            lab = next((lb for lb in page.findChildren(QLabel)
                        if "生涯之最" in lb.text()), None)
            if lab is not None and page.tabs:
                page.tabs[0].ensureWidgetVisible(lab, 0, 40)
                wait(200)
        except Exception:
            pass
        grab(page, "life_stats")
        page.close(); host.close()

    def scene_media_thumb_heal():
        from app.ui.species_page import SpeciesPage
        lib, src = new_lib("thumb")
        seed(lib, ["MA"])
        p1, _ = add_photo(lib, src, "land.jpg", (680, 450), (80, 140, 100))
        p2, _ = add_photo(lib, src, "port.jpg", (450, 680), (130, 90, 120))
        for p in (p1, p2):
            lib.add_records(p, [{"species_code": "MA", "confidence": 0.9}])
        lib.conn.commit()
        # 预置损坏的 256 缩略图缓存：基线直接返回坏缓存→空图；修复后自愈
        for p in (p1, p2):
            fh = lib.conn.execute("SELECT file_hash FROM photos WHERE id=?",
                                  (p,)).fetchone()[0]
            tp = media.thumb_path(lib.root, fh, 256)
            tp.write_bytes(b"corrupted thumbnail cache \x00\x01")
        host = Host((1050, 760))
        host.show()
        page = SpeciesPage(lib, host)
        page.resize(1050, 760)
        page.show()
        page._open_detail("MA")
        wait(900)
        grab(page, "media_thumb_heal")
        page.close(); host.close()

    def scene_burst_confirm():
        import app.ui.burst_actions as ba
        lib, src = new_lib("burst")
        seed(lib, ["BA", "BB"])
        host = Host()
        host.show()

        def add(name, ts, code, gid):
            p, _ = add_photo(lib, src, name, (320, 240),
                             (100, 100 + len(name) * 5, 150))
            if ts:
                lib.conn.execute(
                    "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                    (p, ts))
            lib.conn.execute(
                "UPDATE photos SET group_id=?, group_lock=0 WHERE id=?",
                (gid, p))
            if code:
                lib.add_records(p, [{"species_code": code,
                                     "confidence": 0.9}])
            lib.conn.commit()
            return p

        b1 = add("b1.jpg", "2026-05-21 10:00:00", "BA", "gcur")
        add("b2.jpg", "2026-05-21 10:00:01", "BA", "gcur")
        add("b3.jpg", "2026-05-21 10:00:03", "BA", "g1")
        add("b4.jpg", "2026-05-21 10:00:04", "BA", "g2")
        add("b5.jpg", "2026-05-21 10:30:00", "BA", "g3")
        add("b6.jpg", "2026-05-21 10:00:02", "BB", "g4")
        add("b7.jpg", None, "BA", "g5")
        run_modal_shots("burst_confirm",
                        lambda: ba._merge_adjacent(lib, host, host, b1),
                        answer_yes=False)
        host.close()

    def scene_rev_batch_modal():
        import app.ui.species_page as sp
        import app.ui.species_pick as spick
        lib, src = new_lib("rev")
        seed(lib, ["RA", "RB"])
        p1, _ = add_photo(lib, src, "r1.jpg", (640, 440), (100, 120, 100))
        p2, _ = add_photo(lib, src, "r2.jpg", (640, 440), (120, 100, 120))
        lib.add_manual_record(p1, "RA")     # 已有记录
        lib.conn.execute("UPDATE photos SET rec_fail=3 WHERE id=?", (p2,))
        lib.conn.commit()
        host = Host()
        host.show()
        page = sp.SpeciesPage(lib, host)
        page.resize(1000, 720)
        page.show()
        page._open_detail(Library.UNIDENTIFIED_CODE)
        wait(300)
        page._sel_mode = True
        page._sel = {p1, p2}

        class FakePick:
            def __init__(self, *a, **k):
                self.selected_code = None

            def exec(self):
                self.selected_code = "RB"
                return 1

        old_pick = spick.SpeciesPickDialog
        spick.SpeciesPickDialog = FakePick
        try:
            run_modal_shots(
                "rev_batch_modal",
                lambda: page._batch_annotate(), answer_yes=True)
        finally:
            spick.SpeciesPickDialog = old_pick
        page.close(); host.close()

    scenes = [
        scene_species_sp001,
        scene_viewer_view001,
        scene_viewer_med001,
        scene_compare_cmp001,
        scene_compare_cmp002_land,
        scene_compare_cmp002_port,
        scene_timeline_tl001,
        scene_timeline_select001,
        scene_share_priv_land,
        scene_share_priv_port,
        scene_tag_dialog,
        scene_life_stats,
        scene_media_thumb_heal,
        scene_burst_confirm,
        scene_rev_batch_modal,
    ]
    for fn in scenes:
        try:
            fn()
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            print(f"SCENE_FAIL {fn.__name__}: {e}\n{tb}", flush=True)
            failed.append(fn.__name__)
        wait(120)
    # 收尾：关顶层窗口，防止退出阶段残留
    try:
        for w in list(app.topLevelWidgets()):
            w.close()
            w.deleteLater()
        wait(120)
    except Exception:
        pass
    print(f"WORKER_SUMMARY label={label} theme={theme_name} scale={scale} "
          f"captured={len(captured)} failed={len(failed)}", flush=True)
    return 1 if failed else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", action="store_true")
    ap.add_argument("--app-root", default=str(PROJ))
    ap.add_argument("--label", default="after")
    ap.add_argument("--theme", default="light")
    ap.add_argument("--scale", default="1.0")
    ap.add_argument("--out", default=str(PROJ / "docs/impl_41/B5/shots"))
    ap.add_argument("--work", default=str(PROJ.parent / "_b5_verify_run/shots_work"))
    ap.add_argument("--before-root", default="D:/tmp2/_b5_before_src")
    args = ap.parse_args()
    if args.worker:
        sys.exit(worker(args))
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work_root = Path(args.work).resolve()
    before_app = Path(args.before_root) / "app"
    jobs = [("after", Path(args.app_root))]
    if before_app.is_dir():
        jobs.append(("before", Path(args.before_root)))
    else:
        print(f"SKIP before: baseline app not found at {before_app}")
    rc_all = 0
    for label, root in jobs:
        for theme_name in ("light", "dark"):
            for scale in ("1.0", "1.5"):
                tag = f"{label}_{theme_name}_{scale}"
                cmd = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()),
                       "--worker", "--app-root", str(root),
                       "--label", label, "--theme", theme_name,
                       "--scale", scale, "--out", str(out),
                       "--work", str(work_root / tag)]
                env = dict(os.environ, QT_SCALE_FACTOR=scale,
                           PYTHONIOENCODING="utf-8")
                print(f"RUN {tag}: {' '.join(cmd)}", flush=True)
                t0 = time.time()
                r = subprocess.run(cmd, env=env, cwd=str(PROJ),
                                   capture_output=True, text=True,
                                   encoding="utf-8", errors="replace",
                                   timeout=420)
                print(r.stdout, flush=True)
                if r.stderr.strip():
                    print("STDERR:", r.stderr.strip()[-1500:], flush=True)
                print(f"WORKER_RC {tag} = {r.returncode} "
                      f"({time.time() - t0:.1f}s)", flush=True)
                if r.returncode != 0:
                    rc_all = 1
    files = sorted(p.name for p in out.glob("*.png"))
    print(f"SHOTS_TOTAL {len(files)}")
    sys.exit(rc_all)


if __name__ == "__main__":
    main()
