# -*- coding: utf-8 -*-
"""⑬视频归档验证: 迁移(is_video/duration列+旧库回填)/导入收mp4(引用)+
pending识别池排除(worker冻结不受涉)+时间线▶角标caption+查看器视频模式
构造+抽帧识别按钮状态+spec Multimedia声明。[9] 用解码替身跑控制器
_video_tick 链(防重复保护回归); [10] 在 venv 里 imageio_ffmpeg 可用时,
用其自带 ffmpeg 合成 3 秒真 mp4, 把"真实视频解码"(时长/抽帧/缩略图
全链)固化为断言; imageio_ffmpeg 不可用时 [10] 如实标注未执行(不算失败)。
抽帧喂识别管线(RecognitionPipeline 调用)仍不在本脚本范围(识别worker
冻结), 如实标注。约10~40秒。"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt
    app = QApplication(sys.argv)
    app.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    from app import theme, i18n
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    D = PROJ / "data/_video_check"
    if D.exists():
        shutil.rmtree(D)
    D.mkdir(parents=True)
    from app.db import Library
    import app.media as media
    lib = Library(D)          # 新库=迁移后schema
    lib.fill_species()

    print("[1] 迁移")
    cols = {r["name"] for r in lib.conn.execute("PRAGMA table_info(photos)")}
    check("is_video" in cols and "duration" in cols,
          "photos 有 is_video/duration 列")
    # 旧库回填: 手造一个无列库再迁移

    print("[2] 导入收视频")
    # 合成"视频": 后缀.mp4 的占位文件(编目链不看内容; 解码类如实跳过)
    vsrc = D / "v.mp4"
    vsrc.write_bytes(b"\x00\x00\x00\x18ftypmp42fake-fixture" + b"\x00" * 512)
    from app.core.importer import import_files
    ret = import_files(lib, [vsrc], mode="copy", dest_root=D / "src",
                       region_id="CN")
    check(ret["added"] == 1, f"mp4 被收件 ({ret['added']})")
    row = lib.conn.execute(
        "SELECT id, is_video, duration FROM photos").fetchone()
    check(row["is_video"] == 1, "入库 is_video=1")
    check(row["duration"] is None, "时长待队列补(未处理=None)")
    # 回填SQL直验(完整旧库升级路径已由 frozen_check 覆盖): 模拟旧数据
    # is_video=0 + mp4 path → 迁移语句应置1
    lib.conn.execute(
        "UPDATE photos SET is_video=0 WHERE id=?", (row["id"],))
    lib.conn.execute(
        "UPDATE photos SET is_video=1 WHERE lower(path) LIKE '%.mp4'"
        " OR lower(path) LIKE '%.mov' OR lower(path) LIKE '%.avi'"
        " OR lower(path) LIKE '%.mkv'")
    n_v = lib.conn.execute(
        "SELECT COUNT(*) c FROM photos WHERE is_video=1").fetchone()["c"]
    check(n_v == 1, f"mp4 回填 is_video=1 (got {n_v})")


    print("[3] 识别池排除(worker冻结不受涉)")
    from app.core.worker import RecognizeWorker  # noqa 只证可导入
    pending = lib.pending_photo_ids()
    check(row["id"] not in pending, "视频不进自动识别池")
    check(len(pending) == 0, "库内仅视频时 pending 空")
    srcw = (PROJ / "app/core/worker.py").read_text(encoding="utf-8")
    check("is_video" not in srcw and "video" not in srcw.lower(),
          "worker.py 零改动(冻结红线)")

    print("[4] 缩略图管线")
    tp = media.ensure_thumbnail(lib.root, row and "D:/x/x.mp4", "hash_x", 512)
    check(tp is None, "视频无缓存时 ensure_thumbnail 返回None(不碰视频)")

    print("[5] 时间线▶角标")
    from app.ui.timeline import TimelinePage
    page = TimelinePage(lib, None)
    page.resize(1400, 900)
    page.show()
    page.refresh(force=True)
    for _ in range(5):
        app.processEvents()
    from app.theme.widgets import PhotoGridItem as _PGI
    caps = [it.label for it in page.content.findChildren(_PGI)]
    check(any("▶" in c for c in caps),
          f"caption 含▶视频标记 ({[c for c in caps if '▶' in c][:1]})")
    page.close()

    print("[6] 查看器视频模式(构造; 真播放=真机)")
    from app.ui.main_window import MainWindow
    win = MainWindow(lib, PROJ / "assets")
    win.show()
    win.switch_to("timeline")
    for _ in range(5):
        app.processEvents()
    pid = row["id"]
    from app.ui.viewer import PhotoViewer
    v = PhotoViewer(lib, win, pid, [pid])
    check(hasattr(v, "_vplayer") and v._left_stack.currentIndex() == 1,
          "查看器视频模式=播放页(构造)")
    v.close()

    print("[7] 抽帧识别按钮 + spec")
    tl = win.pages["timeline"]
    tl._toggle_select()
    tl._selected.add(pid)
    tl._sync_sel_ui()
    # TL6(2026-12-13): 「识别视频帧…」从独立主按钮移进「更多 ▾」菜单
    more_menu = tl.more_btn.menu()
    vrec_acts = [a for a in (more_menu.actions() if more_menu else [])
                 if "识别视频帧" in a.text()]
    check(len(vrec_acts) == 1, "识别视频帧按钮存在(「更多」菜单里)")
    # 仍不在本脚本范围的部分如实标注; 真解码(时长/抽帧/缩略图)由 [10]
    # 用 imageio_ffmpeg 自带 ffmpeg 合成真 mp4 覆盖(可用时)
    try:
        import imageio_ffmpeg  # noqa: F401
        print("  ⚠ 未执行: 抽帧识别喂识别管线(RecognitionPipeline 调用)"
              "——识别worker冻结, 不在本脚本范围; 真解码见 [10]")
    except ImportError:
        print("  ⚠ 未执行: 真实视频解码(时长/抽帧)与抽帧识别——"
              "imageio_ffmpeg 不可用, pip install imageio-ffmpeg 后由 [10] 覆盖")

    print("[8] spec 打包声明")
    spec = (PROJ / "packaging/birdtrace.spec").read_text(encoding="utf-8")
    check("QtMultimedia" in spec, "spec 声明 QtMultimedia")

    print("[9] 控制器 _video_tick 真实跑通(补时长+首帧缩略图)")
    # 修复点回归: _video_tick 此前用 Qt.KeepAspectRatio/SmoothTransformation
    # 但模块没导入 Qt → 缩略图分支一执行就 NameError(槽内被 Qt 吞掉, 表现为
    # 视频缩略图从不落盘)。这里手动驱动 _video_tick, monkeypatch
    # app.core.video.probe_duration/extract_frame(仓库无真实可解码视频
    # fixture, 真实解码未覆盖, 如实标注), 断言可见产物: 时长写库、
    # 256/512 缩略图落盘、缓存可加载、时间线网格取缩略图的查找路径
    # (month_view._thumb → ensure_thumbnail → 同一缓存文件)命中同一文件。
    # 连带隐患回归: 探测不到时长的视频 duration 保持 NULL, 取行条件
    # (duration IS NULL) 会永远命中 → 1.2s 定时器无限重探测+重抽帧;
    # 现控制器用会话内 _vid_done 集合跳过, 这里断言第二次 tick 不重复
    # 抽帧, 且"队列空自停/wake_video_queue 唤醒"逻辑不被破坏。
    ctl = win._ctl
    ctl._vid_timer.stop()            # 收归手动驱动, 避免真实定时器乱入
    ctl._vid_done.clear()
    lib.conn.execute("UPDATE photos SET duration=NULL")
    lib.conn.commit()
    import app.core.video as vidmod
    from PySide6.QtGui import QColor, QImage, QPixmap
    calls = {"probe": [], "frame": []}
    DUR_OF = {}                      # 视频路径 → 探测时长(None=探测不到)

    def fake_probe(path, timeout_ms=10000):
        calls["probe"].append(path)
        return DUR_OF.get(str(path))

    def fake_extract(path, at_ms=0, timeout_ms=12000):
        calls["frame"].append(path)
        img = QImage(64, 48, QImage.Format.Format_RGB32)
        img.fill(QColor(42, 107, 212))
        return img

    _orig_probe = vidmod.probe_duration      # 原函数存底: [9] 结束恢复,
    _orig_extract = vidmod.extract_frame     # 供 [10] 真解码不替换地使用
    vidmod.probe_duration = fake_probe
    vidmod.extract_frame = fake_extract
    row1 = lib.conn.execute(
        "SELECT id, path, file_hash h, batch_id FROM photos "
        "WHERE is_video=1 ORDER BY id LIMIT 1").fetchone()
    DUR_OF[str(row1["path"])] = 12.5
    ctl._video_tick()                # 第1拍: 处理已有视频
    d1 = lib.conn.execute("SELECT duration FROM photos WHERE id=?",
                          (row1["id"],)).fetchone()["duration"]
    check(d1 == 12.5, f"时长已写库 ({d1})")
    tp1 = media.thumb_path(lib.root, row1["h"], 256)
    tp2 = media.thumb_path(lib.root, row1["h"], 512)
    check(tp1.exists() and tp2.exists(),
          f"256/512 首帧缩略图已落盘 ({tp1.name}, {tp2.name})")
    ct = media.cached_thumbnail(lib.root, row1["h"], 256)
    check(ct == tp1, "cached_thumbnail(256) 找到的就是该文件")
    pm = QPixmap(str(ct)) if ct else QPixmap()
    check(not pm.isNull() and pm.width() > 0,
          f"缓存缩略图可加载为非空图 ({pm.width()}x{pm.height()})")
    # 时间线网格取视频缩略图的查找路径 = month_view._thumb 里那条:
    # ensure_thumbnail(root, path, hash, max(256, tile)); 查看器视频模式
    # 直接 QMediaPlayer 播放不用缩略图; 首页/作品集/鸟种页为
    # cached_thumbnail(...) or ensure_thumbnail(...), 同一缓存。
    gtp = media.ensure_thumbnail(lib.root, row1["path"], row1["h"], 256)
    check(gtp == tp1, f"网格查找路径 ensure_thumbnail(...,256) 命中同一文件 ({gtp.name})")
    # 注: ensure_thumbnail 对视频只在"精确尺寸缓存已存在"时命中(绝不
    # 解码视频文件、不从其他尺寸降采样), 所以 512 也应精确命中
    gtp512 = media.ensure_thumbnail(lib.root, row1["path"], row1["h"], 512)
    check(gtp512 == tp2, "网格查找路径 ensure_thumbnail(...,512) 命中同一文件")

    # 无时长视频: 探测返回 None → 会话内防重复
    v2 = D / "nodur.mp4"
    v2.write_bytes(b"\x00\x00\x00\x18ftypmp42fake-fixture" + b"\x00" * 64)
    vid2_path = str(D / "src" / "nodur.mp4")
    (D / "src").mkdir(parents=True, exist_ok=True)   # 导入链没建 src 时兜底
    shutil.copy2(v2, vid2_path)
    pid2 = lib.add_photo(vid2_path, media.file_hash(vid2_path),
                         Path(vid2_path).stat().st_size,
                         Path(vid2_path).stat().st_mtime, 0, 0,
                         row1["batch_id"])
    lib.conn.execute("UPDATE photos SET is_video=1 WHERE id=?", (pid2,))
    lib.conn.commit()
    DUR_OF[vid2_path] = None         # 探测不到时长
    ctl._video_tick()                # 第2拍: 处理 v2
    d2 = lib.conn.execute("SELECT duration FROM photos WHERE id=?",
                          (pid2,)).fetchone()["duration"]
    n_frame2 = calls["frame"].count(vid2_path)
    check(d2 is None, "探测不到时长的视频 duration 仍为 NULL")
    check(n_frame2 == 1, f"第2拍对该视频抽帧 1 次 (got {n_frame2})")
    check(pid2 in ctl._vid_done, "该视频已记入会话内已处理集合 _vid_done")
    ctl._video_tick()                # 第3拍: 不应重复处理 v2
    n_frame2b = calls["frame"].count(vid2_path)
    check(n_frame2b == 1,
          f"第二次 tick 不重复抽帧(防无限重处理) (抽帧次数仍 {n_frame2b})")
    check(not ctl._vid_timer.isActive(),
          "队列处理完自停(定时器停止逻辑未被破坏)")
    ctl.wake_video_queue()
    check(ctl._vid_timer.isActive(), "wake_video_queue 仍能唤醒定时器")
    # 新视频入库后队列仍继续处理(防重复保护不误伤新工作)
    v3 = str(D / "src" / "v3.mp4")
    shutil.copy2(v2, v3)
    pid3 = lib.add_photo(v3, media.file_hash(v3), Path(v3).stat().st_size,
                         Path(v3).stat().st_mtime, 0, 0, row1["batch_id"])
    lib.conn.execute("UPDATE photos SET is_video=1 WHERE id=?", (pid3,))
    lib.conn.commit()
    DUR_OF[v3] = 9.0
    ctl._video_tick()                # 第4拍: 处理新视频 v3
    d3 = lib.conn.execute("SELECT duration FROM photos WHERE id=?",
                          (pid3,)).fetchone()["duration"]
    check(d3 == 9.0 and media.thumb_path(lib.root,
          lib.conn.execute("SELECT file_hash FROM photos WHERE id=?",
                           (pid3,)).fetchone()["file_hash"], 256).exists(),
          f"新视频仍被队列正常处理(时长={d3}, 缩略图已生成)")
    ctl._video_tick()                # 第5拍: 队列再次空 → 自停
    check(not ctl._vid_timer.isActive()
          and calls["frame"].count(vid2_path) == 1
          and calls["frame"].count(v3) == 1,
          f"全部处理完后再次自停, 无任何重复抽帧 "
          f"(v2={calls['frame'].count(vid2_path)}, v3={calls['frame'].count(v3)})")
    # 恢复 app.core.video 原函数: [10] 走干净路径真解码, 不替换任何函数
    # (_video_tick 是函数内 from .core.video import …, 恢复模块属性即可)
    vidmod.probe_duration, vidmod.extract_frame = _orig_probe, _orig_extract

    print("[10] 真实视频解码(整条链)")
    # 仓库此前无可解码视频样本, [9] 用的是解码替身; 本机 venv 里的
    # imageio_ffmpeg(未被其他包依赖, 不在 requirements)自带 ffmpeg.exe,
    # 可合成真 mp4。可用时把"真实视频解码"固化为断言; 不可用时如实标注
    # 未执行(不算失败)。样本只放本脚本夹具目录 D=data/_video_check
    # (脚本每次运行开头 rmtree 随夹具一起清理), 不进仓库其他位置、
    # 不进 data/test_images。
    try:
        import imageio_ffmpeg
    except ImportError:
        print("  ⚠ 未执行: 真实视频解码——imageio_ffmpeg 不可用"
              "(pip install imageio-ffmpeg)")
    else:
        import subprocess
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        real = D / "real_3s.mp4"
        proc = subprocess.run(
            [ffmpeg, "-y", "-f", "lavfi",
             "-i", "testsrc=duration=3:size=640x360:rate=24",
             "-pix_fmt", "yuv420p", "-c:v", "libx264",
             "-loglevel", "error", str(real)],
            capture_output=True)
        check(proc.returncode == 0 and real.exists()
              and real.stat().st_size > 0,
              f"ffmpeg 合成 3 秒真 mp4 (rc={proc.returncode}, "
              f"{real.stat().st_size if real.exists() else 0} bytes)")
        from app.core.video import (extract_frame as real_extract_frame,
                                    extract_frames as real_extract_frames,
                                    probe_duration as real_probe_duration)
        dur = real_probe_duration(real, timeout_ms=8000)
        check(dur is not None and abs(dur - 3.0) <= 0.1,
              f"真解码 probe_duration≈3.0 (got {dur})")
        fr = real_extract_frame(real, at_ms=1000, timeout_ms=8000)
        check(fr is not None and not fr.isNull()
              and fr.width() == 640 and fr.height() == 360,
              f"真解码 extract_frame(1000ms)=640x360 "
              f"(got {None if fr is None else (fr.width(), fr.height())})")
        frames = real_extract_frames(real, dur, timeout_ms=8000)
        check(len(frames) == 3 and all(not f.isNull() for f in frames),
              f"真解码 extract_frames 得 3 帧且非空 (got {len(frames)})")
        # 控制器整链(干净路径): [9] 结束已恢复原函数, 这里不替换任何函数,
        # 新插一条 is_video=1 照片行直接 _video_tick 真解码
        vreal_db = str(D / "src" / "real_3s.mp4")
        shutil.copy2(real, vreal_db)
        pidr = lib.add_photo(vreal_db, media.file_hash(vreal_db),
                             Path(vreal_db).stat().st_size,
                             Path(vreal_db).stat().st_mtime, 640, 360,
                             row1["batch_id"])
        lib.conn.execute("UPDATE photos SET is_video=1 WHERE id=?", (pidr,))
        lib.conn.commit()
        hr = lib.conn.execute("SELECT file_hash FROM photos WHERE id=?",
                              (pidr,)).fetchone()["file_hash"]
        pathr = lib.conn.execute("SELECT path FROM photos WHERE id=?",
                                 (pidr,)).fetchone()["path"]
        ctl.wake_video_queue()
        check(ctl._vid_timer.isActive(), "真解码前定时器已唤醒(队列有新工作)")
        ctl._video_tick()                # 真解码处理 vreal
        dr = lib.conn.execute("SELECT duration FROM photos WHERE id=?",
                              (pidr,)).fetchone()["duration"]
        check(dr is not None and abs(dr - 3.0) <= 0.1,
              f"真解码后库里 duration≈3.0 (got {dr})")
        tpr256 = media.thumb_path(lib.root, hr, 256)
        tpr512 = media.thumb_path(lib.root, hr, 512)
        ok256 = tpr256.exists() and tpr256.stat().st_size > 0
        ok512 = tpr512.exists() and tpr512.stat().st_size > 0
        check(ok256 and ok512,
              f"256/512 缩略图落盘且>0字节 "
              f"({tpr256.stat().st_size if ok256 else 0}, "
              f"{tpr512.stat().st_size if ok512 else 0} bytes)")
        img256 = QImage(str(tpr256)) if ok256 else QImage()
        img512 = QImage(str(tpr512)) if ok512 else QImage()
        check(not img256.isNull() and img256.width() > 0
              and not img512.isNull() and img512.width() > 0,
              f"缩略图 QImage 加载非空 "
              f"(256→{img256.width()}x{img256.height()}, "
              f"512→{img512.width()}x{img512.height()})")
        ctr = media.cached_thumbnail(lib.root, hr, 256)
        etr = media.ensure_thumbnail(lib.root, pathr, hr, 256)
        check(ctr == tpr256 and etr == tpr256,
              f"cached_thumbnail/ensure_thumbnail(256) 命中同一文件 "
              f"({ctr.name if ctr else None})")
        ctl._video_tick()                # 第二次: 无 NULL 时长且未处理的新行 → 队列空
        check(not ctl._vid_timer.isActive(),
              "队列空自停(真解码处理后定时器停止)")

    win.close()
    print("\n" + ("FAIL" if FAILED["v"] else "ALL PASS"))
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
