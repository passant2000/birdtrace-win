# -*- coding: utf-8 -*-
"""BT-QUEUE-001 验证：视频时长成功但首帧缩略图失败后，可显式重新入队并生成缩略图。"""
import hashlib, os, shutil, sys, tempfile
from pathlib import Path
PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
from PySide6.QtCore import QObject
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

FAILED = []
def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILED.append(msg)

class FakeWin(QObject):
    def __init__(self, lib):
        super().__init__()
        self.lib = lib
        self.pages = {}
        self.status_chip = type("Chip", (), {"setText": lambda self, s: None})()

def main():
    app = QApplication.instance() or QApplication(sys.argv)
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="bt_b3_q1_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)
    from app.db import Library
    import app.media as media
    import app.core.video as vidmod
    from app.controller import AppController
    lib = Library(base / "lib")
    vp = base / "a.mp4"; vp.write_bytes(b"fake-video")
    pid = lib.add_photo(str(vp), hashlib.sha256(b"fake-video").hexdigest(), 10,
                        vp.stat().st_mtime, 0, 0, 0)
    lib.conn.execute("UPDATE photos SET is_video=1 WHERE id=?", (pid,))
    lib.conn.commit()
    ctl = AppController(FakeWin(lib))
    ctl._vid_timer.stop(); ctl._sc_timer.stop()
    ctl._update_status = lambda: None
    ctl._vid_done.clear(); ctl._vid_retry.clear(); ctl._vid_thumb_failed.clear()
    orig_probe, orig_extract = vidmod.probe_duration, vidmod.extract_frame
    calls = {"probe": 0, "extract": 0}
    fail = {"on": True}
    def fake_probe(path, timeout_ms=8000):
        calls["probe"] += 1
        return 12.5
    def fake_extract(path, at_ms=0, timeout_ms=12000):
        calls["extract"] += 1
        if fail["on"]:
            return None
        img = QImage(64, 48, QImage.Format.Format_RGB32)
        img.fill(QColor(20, 120, 200))
        return img
    vidmod.probe_duration, vidmod.extract_frame = fake_probe, fake_extract
    try:
        ctl._video_tick()   # 首次: duration 成功, 首帧失败
        d = lib.conn.execute("SELECT duration FROM photos WHERE id=?", (pid,)).fetchone()["duration"]
        check(d == 12.5, "时长成功写入")
        tp1 = media.thumb_path(lib.root, lib.conn.execute(
            "SELECT file_hash FROM photos WHERE id=?", (pid,)).fetchone()["file_hash"], 256)
        check(not tp1.exists(), "首帧失败未生成缩略图")
        check(pid in ctl._vid_thumb_failed, "首帧失败被记录")
        ctl._video_tick()   # 普通队列不无限重试
        check(calls["extract"] == 1, "普通队列不会无限自动重试首帧失败")
        fail["on"] = False
        n = ctl.queue_video_thumb_retry()
        check(n == 1, "显式重试入口重新入队 1 个视频 (got %s)" % n)
        ctl._video_tick()
        check(tp1.exists() and media.thumb_path(lib.root, lib.conn.execute(
            "SELECT file_hash FROM photos WHERE id=?", (pid,)).fetchone()["file_hash"], 512).exists(),
              "重试后首帧缩略图生成成功")
        check(pid not in ctl._vid_thumb_failed, "成功后从失败集合移除")
    finally:
        vidmod.probe_duration, vidmod.extract_frame = orig_probe, orig_extract
        ctl._vid_timer.stop(); ctl._sc_timer.stop()
        lib.conn.close()
    print("QUEUE_001 SUMMARY: %d failed" % len(FAILED))
    print("QUEUE_001 RESULT:", "PASS" if not FAILED else "FAIL")
    sys.exit(0 if not FAILED else 1)

if __name__ == "__main__":
    main()
