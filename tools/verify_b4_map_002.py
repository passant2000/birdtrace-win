# -*- coding: utf-8 -*-
"""BT-MAP-002 验证（真实 Qt 平台，临时库）:
  - 有坐标鸟点在 SpotEditDialog 清空经纬度 → DB 写 NULL
  - 仅改名称保留原坐标；改坐标保存新值；旧调用 update_spot(lat=None) 仍=保留
  - 清空/更新坐标后持久 dirty 标记 + flush sidecar 同步 (lat/lon/name)
  - MapPage.refresh（stub AmapView）不再把无坐标鸟点发给地图 marker
  - 删除鸟点：只解除照片挂载，不删照片行/不删磁盘文件；sidecar 同步清空 spot

用法: D:/tmp2/birdtrace-win/.venv/Scripts/python.exe tools/verify_b4_map_002.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILED.append(msg)


def make_img(path: Path):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (64, 48), (80, 120, 160))
    ImageDraw.Draw(im).ellipse([10, 10, 50, 40], fill=(230, 200, 120))
    im.save(path, "JPEG")


def main() -> int:
    os.environ.pop("QT_QPA_PLATFORM", None)
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtWidgets import QApplication, QWidget, QMessageBox
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    platform = app.platformName()
    print("Qt platform:", platform)
    check(platform != "offscreen", f"真平台运行 (platform={platform})")

    from app import theme, i18n
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")
    from app.db import Library
    import app.media as media
    from app.ui import map_page
    from app.ui.map_page import SpotEditDialog, MapPage
    from app.core.sidecar import sidecar_path

    base = Path(tempfile.mkdtemp(prefix="bt_b4_map2_"))
    lib = None
    try:
        folder = base / "photos"
        folder.mkdir()
        img = folder / "spot.jpg"
        make_img(img)
        fh = media.file_hash(img)
        lib = Library(base / "lib")
        lib.fill_species()
        pid = lib.add_photo(str(img), fh, img.stat().st_size,
                            img.stat().st_mtime, 64, 48, 0)
        # 供 sidecar 的旧记录/人工标注字段使用
        lib.conn.execute(
            "INSERT OR IGNORE INTO species(code,cn,en) VALUES('TSP2','测试鸟','Test Bird')")
        lib.conn.commit()
        lib.add_manual_record(pid, "TSP2")
        sid = lib.create_spot("测试鸟点", 30.1234, 121.5678, "原备注",
                              short_name="简称", city="上海市")
        lib.set_photo_spot(pid, sid)
        lib.flush_sidecars()

        def sidecar_spot():
            doc = json.loads(sidecar_path(folder).read_text(encoding="utf-8"))
            return next(iter(doc["photos"].values()))["spot"]

        sp = sidecar_spot()
        check(sp and sp["name"] == "测试鸟点"
              and abs(sp["lat"] - 30.1234) < 1e-6
              and abs(sp["lon"] - 121.5678) < 1e-6,
              f"基线 sidecar 带坐标 ({sp})")

        print("\n[1] SpotEditDialog 清空经纬度 → DB NULL + sidecar 同步")
        dlg = SpotEditDialog(lib, lib.spot_info(sid))
        check(dlg.lat_edit.text().strip() == "30.1234"
              and dlg.lon_edit.text().strip() == "121.5678",
              "编辑对话框加载原坐标")
        dlg.lat_edit.setText("")
        dlg.lon_edit.setText("")
        dlg.name_edit.setText("测试鸟点改名清空")
        dlg._save()
        row = lib.spot_info(sid)
        check(row["lat"] is None and row["lon"] is None,
              f"清空后 DB lat/lon 为 NULL (lat={row['lat']}, lon={row['lon']})")
        check(row["name"] == "测试鸟点改名清空" and row["note"] == "原备注"
              and row["short_name"] == "简称" and row["city"] == "上海市",
              "同次保存其它字段保持兼容")
        dirs = lib._sidecar_dirty_load()
        check(str(folder) in dirs,
              f"清空坐标后照片目录进入持久 dirty ({dirs})")
        lib.flush_sidecars()
        sp = sidecar_spot()
        check(sp["lat"] is None and sp["lon"] is None
              and sp["name"] == "测试鸟点改名清空",
              f"flush 后 sidecar 坐标清空且名称更新 ({sp})")
        check(sp["note"] == "原备注" and sp["city"] == "上海市",
              "sidecar 其它鸟点字段保留")

        print("\n[2] 仅改名称保留坐标 / 更新坐标同步 sidecar")
        lib.update_spot(sid, lat=31.5, lon=120.25)   # 显式给新坐标
        lib.flush_sidecars()
        dlg2 = SpotEditDialog(lib, lib.spot_info(sid))
        dlg2.name_edit.setText("只改名字")
        dlg2._save()                                # 坐标输入框非空 → 保留
        row = lib.spot_info(sid)
        check(row["name"] == "只改名字"
              and abs(row["lat"] - 31.5) < 1e-6
              and abs(row["lon"] - 120.25) < 1e-6,
              f"只改名称保留坐标 ({row['name']}, {row['lat']}, {row['lon']})")
        lib.flush_sidecars()
        sp = sidecar_spot()
        check(sp["name"] == "只改名字"
              and abs(sp["lat"] - 31.5) < 1e-6
              and abs(sp["lon"] - 120.25) < 1e-6,
              f"sidecar 名称更新且坐标保留 ({sp})")
        dlg3 = SpotEditDialog(lib, lib.spot_info(sid))
        dlg3.lat_edit.setText("32.0000")
        dlg3.lon_edit.setText("118.0000")
        dlg3._save()
        row = lib.spot_info(sid)
        check(abs(row["lat"] - 32.0) < 1e-6 and abs(row["lon"] - 118.0) < 1e-6,
              f"对话框更新坐标落库 ({row['lat']}, {row['lon']})")
        lib.flush_sidecars()
        sp = sidecar_spot()
        check(abs(sp["lat"] - 32.0) < 1e-6 and abs(sp["lon"] - 118.0) < 1e-6,
              f"更新坐标后 sidecar 同步 ({sp})")

        print("\n[3] update_spot 显式清空语义与向后兼容")
        # 未提供=None 保留原值
        lib.update_spot(sid, lat=None, lon=None, note="保留坐标改备注")
        row = lib.spot_info(sid)
        check(row["lat"] is not None and row["lon"] is not None
              and row["note"] == "保留坐标改备注",
              "update_spot(lat=None, lon=None) 兼容=保留坐标")
        # 单坐标显式清空
        lib.update_spot(sid, clear_lat=True)
        row = lib.spot_info(sid)
        check(row["lat"] is None and row["lon"] is not None,
              f"clear_lat 只清纬度 ({row['lat']}, {row['lon']})")
        # 只改名称保留剩余经度
        lib.update_spot(sid, name="单坐标")
        row = lib.spot_info(sid)
        check(row["lat"] is None and row["lon"] is not None
              and row["name"] == "单坐标",
              "单坐标清空后仅改名称保持语义")
        lib.update_spot(sid, lat=30.0, lon=120.0)
        lib.update_spot(sid, clear_coords=True)
        row = lib.spot_info(sid)
        check(row["lat"] is None and row["lon"] is None,
              "clear_coords=True 同时清空经纬度")
        # 非空但非法文本：不清空（旧行为保留）
        lib.update_spot(sid, lat=30.5, lon=120.5)
        dlg_bad = SpotEditDialog(lib, lib.spot_info(sid))
        dlg_bad.lat_edit.setText("not-a-number")
        dlg_bad._save()
        row = lib.spot_info(sid)
        check(abs(row["lat"] - 30.5) < 1e-6,
              "非空非法坐标文本按旧行为保留原值（不静默清空）")

        print("\n[4] MapPage.refresh 清空坐标后不再给地图发 marker")
        class FakeAmap(QWidget):
            spot_clicked = Signal(dict)
            center_moved = Signal(float, float, float)
            picked_wgs84 = Signal(float, float)

            def __init__(self, lib_, parent=None):
                super().__init__(parent)
                self.spots = []
                self._center_state = (0.0, 0.0, 0.0)
                self.saved = 0

            def ensure_keys(self):
                pass

            def set_spots(self, pts, fit=False):
                self.spots = list(pts)

            def focus_wgs84(self, lat_, lon_, z=0):
                self._center_state = (lat_, lon_, z)

            def fit_wgs84(self, pts):
                pass

            def save_view_state(self):
                self.saved += 1

            def clear_saved_view(self):
                pass

            def set_pick(self, on):
                pass

        class WinStub(QWidget):
            library_changed = Signal()

        old_amap = map_page.AmapView if hasattr(map_page, "AmapView") else None
        import app.ui.amap_view as av
        old_av = av.AmapView
        av.AmapView = FakeAmap
        try:
            lib.update_spot(sid, lat=30.5, lon=120.5)
            win = WinStub()
            page = MapPage(lib, win)
            ids = [p["id"] for p in page.amap.spots]
            check(sid in ids, f"有坐标时刷新后 marker 含该鸟点 ({ids})")
            lib.update_spot(sid, clear_coords=True)
            page.refresh()
            ids2 = [p["id"] for p in page.amap.spots]
            check(sid not in ids2, f"清空坐标后 refresh 不再发该 marker ({ids2})")
            check(sid in page._spots and page._spots[sid]["lat"] is None,
                  "鸟点仍在列表数据中但无坐标")
            page.on_page_hidden()
            check(page.amap.saved >= 1, "on_page_hidden 仍保存视角")
            page.close()
        finally:
            av.AmapView = old_av
            if old_amap is not None:
                map_page.AmapView = old_amap

        print("\n[5] 删除鸟点不删照片；sidecar 清空 spot")
        lib.update_spot(sid, lat=30.5, lon=120.5)
        lib.flush_sidecars()
        before_count = lib.photo_count()
        dlg_del = SpotEditDialog(lib, lib.spot_info(sid))
        with mock.patch.object(QMessageBox, "question",
                               return_value=QMessageBox.StandardButton.Yes):
            dlg_del._delete()
        check(lib.spot_info(sid) is None, "删除后 spots 行消失")
        prow = lib.conn.execute(
            "SELECT path, spot_id FROM photos WHERE id=?", (pid,)).fetchone()
        check(prow is not None and prow["path"] == str(img)
              and prow["spot_id"] is None,
              f"照片行保留且仅解除挂载 ({dict(prow) if prow else None})")
        check(img.is_file() and lib.photo_count() == before_count,
              "磁盘照片文件与照片数不变（不删照片）")
        lib.flush_sidecars()
        sp = sidecar_spot()
        check(sp is None, f"删除后 sidecar 该照片 spot=None ({sp})")
        # 人工标注仍保留
        rec = lib.conn.execute(
            "SELECT count(*) c FROM records WHERE photo_id=? AND "
            "(confirmed_code IS NOT NULL OR source='manual')", (pid,)).fetchone()
        check(rec["c"] >= 1, "人工标注未被删除/覆盖")

        print("\nMAP_002 SUMMARY: %d failed" % len(FAILED))
        print("MAP_002 RESULT:", "PASS" if not FAILED else "FAIL")
        return 0 if not FAILED else 1
    finally:
        try:
            if lib is not None:
                try:
                    lib.close()
                except Exception:
                    pass
        finally:
            shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
