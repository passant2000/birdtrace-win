# -*- coding: utf-8 -*-
"""分享视频阶段3(UI 对话框 + 批量分享入口)验证。

自包含(不碰真实照片库/仓库文件):
  · Pillow 现画测试图, 在系统临时目录建临时 Library;
  · 断言:
    ① 纯函数: 默认文件名 BirdTrace_YYYYMMDD_HHMMSS.mp4 / 重名 _2/_3 /
       阶段映射 / OSError 文案 / 独占创建不覆盖;
    ② 素材检查与跳过统计(含视频 / RAW / 无鸟种照片; 全部不可用文案);
    ②b 实际 Pillow 解码验证: 不存在路径 / 损坏图片跳过, 混合有效+损坏仍成功
       生成, 全部不可解码禁用生成, 后台解码期间 GUI 响应(QTimer 探针),
       取消/关闭检查的正确线程生命周期;
    ③ BatchShareDialog 入口: 明确选中模式有「生成分享视频」, 日期范围模式
       没有该按钮; 点击传入所选 photo_ids 打开 ShareVideoDialog;
    ④ ShareVideoDialog 启动编码, progress/finished 信号流转, 实测生成 MP4;
    ⑤ 成片预览: QMediaPlayer 加载实际生成文件、播放/暂停/重新播放、
       预览失败错误提示;
    ⑥ 保存: 默认文件名/去重不覆盖/记住上次导出目录/保存失败提示;
    ⑦ 取消(取消按钮)后无 .part.mp4 残留、无成品文件、临时目录清理;
    ⑧ 编码中关窗: 延后关闭、临时文件清理;
    ⑨ 编码器不可用 / 编码器 error 信号错误提示; 全部不可用提示文案。
  · 结束删除临时目录; 全过打印 ALL PASS。

用法:
  QT_QPA_PLATFORM=offscreen <venv>/Scripts/python.exe -X utf8 -B \
      tools/verify_share_video_dialog.py
"""
from __future__ import annotations

import errno
import hashlib
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJ = Path(__file__).resolve().parent.parent
if str(PROJ) not in sys.path:
    sys.path.insert(0, str(PROJ))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from PySide6.QtCore import (QEventLoop, QObject, Qt, QTimer,  # noqa: E402
                            QUrl, Signal)
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtMultimedia import QMediaPlayer  # noqa: E402
from PySide6.QtWidgets import (QApplication, QFileDialog, QLabel,  # noqa: E402
                               QMessageBox, QPushButton)

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def pump(app, ms: float) -> None:
    end = time.perf_counter() + ms / 1000.0
    while time.perf_counter() < end:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.002)


def pump_until(app, pred, timeout_s: float, step_ms: int = 10) -> bool:
    t0 = time.perf_counter()
    while True:
        try:
            if pred():
                return True
        except Exception:
            pass
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, step_ms)
        time.sleep(0.002)
        if time.perf_counter() - t0 > timeout_s:
            return False


def wait_check(app, dlg, timeout_s: float = 15.0) -> bool:
    """等待后台素材检查结束并确认 worker/QThread 已完成销毁。"""
    if not pump_until(app, lambda: not dlg._checking, timeout_s):
        return False
    life = dlg._check_lifecycle or {}
    if life:
        pump_until(
            app,
            lambda: (life.get("worker_destroyed_ident") is not None
                     and life.get("thread_destroyed_ident") is not None),
            3.0)
    return not dlg._checking


def check_check_lifecycle(dlg, label: str) -> None:
    """断言素材检查 worker/QThread 在正确线程销毁(无跨线程销毁)。"""
    life = dict(dlg._check_lifecycle or {})
    main_ident = threading.get_ident()
    worker_ident = life.get("worker_ident")
    check(worker_ident is not None and worker_ident != main_ident,
          f"{label}: 检查 worker_ident={worker_ident} != main={main_ident}")
    check(life.get("worker_destroyed_ident") == worker_ident,
          f"{label}: 检查 worker 在 worker 线程销毁 "
          f"({life.get('worker_destroyed_ident')} == {worker_ident})")
    check(life.get("thread_destroyed_ident") == main_ident,
          f"{label}: 检查 QThread 在主线程销毁 "
          f"({life.get('thread_destroyed_ident')} == {main_ident})")


def add_lib_photo(lib, path, hash_str: str, w: int = 640, h: int = 480) -> int:
    """向临时库加一行照片(允许路径不存在; 用于解码验证跳过断言)。"""
    p = Path(path)
    size = p.stat().st_size if p.exists() else 0
    mtime = p.stat().st_mtime if p.exists() else 0.0
    pid = lib.add_photo(str(p), hash_str, size, mtime, w, h, 1)
    lib.add_exif(pid, {"dt_original": "2026-05-11 08:00:00"})
    return pid


class _MsgCapture:
    """替换 QMessageBox 静态框: 捕获标题/正文, 不阻塞。"""

    def __init__(self):
        self.warnings: list[tuple[str, str]] = []
        self.infos: list[tuple[str, str]] = []

    def install(self):
        QMessageBox.warning = staticmethod(
            lambda *a, **k: self.warnings.append(
                (str(a[1]) if len(a) > 1 else "",
                 str(a[2]) if len(a) > 2 else "")))
        QMessageBox.information = staticmethod(
            lambda *a, **k: self.infos.append(
                (str(a[1]) if len(a) > 1 else "",
                 str(a[2]) if len(a) > 2 else "")))

    def clear(self):
        self.warnings.clear()
        self.infos.clear()


def make_test_images(src: Path) -> dict:
    from PIL import Image, ImageDraw
    src.mkdir(parents=True, exist_ok=True)

    def draw(name: str, bg: tuple[int, int, int]) -> Path:
        im = Image.new("RGB", (640, 480), bg)
        d = ImageDraw.Draw(im)
        d.rectangle([170, 110, 470, 370], fill=(245, 240, 215))
        d.ellipse([280, 180, 360, 260], fill=(30, 30, 30))
        d.polygon([(430, 240), (540, 280), (430, 320)], fill=(200, 80, 20))
        p = src / name
        im.save(p, quality=90)
        return p

    good = draw("good.jpg", (40, 120, 200))
    no_bird = draw("nobird.jpg", (180, 90, 40))
    vid = src / "clip.mp4"
    vid.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 256)
    raw = src / "raw.cr3"
    raw.write_bytes(b"II*\x00" + b"\x00" * 128)
    # 损坏图片: 非图片字节(扩展名 .jpg, 数据库层不过滤, Pillow 无法解码)
    corrupt = src / "corrupt.jpg"
    corrupt.write_bytes(b"this is not a decodable image\x00\x01\x02" * 16)
    return {"good": good, "nobird": no_bird, "video": vid, "raw": raw,
            "corrupt": corrupt}


def make_library(root: Path, imgs: dict):
    from app.db import Library
    lib = Library(root / "lib")
    lib.conn.execute(
        "INSERT OR REPLACE INTO species(code,cn,en,sci) VALUES(?,?,?,?)",
        ("SP_A", "测试鸟A", "Test bird A", "Testus avis"))
    lib.conn.commit()

    def add(key: str, name: str, h: str, is_video: bool = False,
            species: bool = False) -> int:
        p = imgs[key]
        pid = lib.add_photo(str(p), h, p.stat().st_size, p.stat().st_mtime,
                            640, 480, 1)
        if species:
            lib.add_exif(pid, {"dt_original": "2026-05-10 08:00:00"})
            lib.add_records(pid, [{
                "species_code": "SP_A", "confidence": 0.95,
                "source": "detect"}])
        elif not is_video:
            lib.add_exif(pid, {"dt_original": "2026-05-09 08:00:00"})
        if is_video:
            lib.conn.execute("UPDATE photos SET is_video=1 WHERE id=?", (pid,))
            lib.conn.commit()
        return pid

    ids = {
        "good": add("good", "good.jpg", "hash_good", species=True),
        "nobird": add("nobird", "nobird.jpg", "hash_nobird"),
        "video": add("video", "clip.mp4", "hash_video", is_video=True),
        "raw": add("raw", "raw.cr3", "hash_raw"),
    }
    # good 照片挂鸟点 + 批次地区(V3 字幕第三行 + 省份)
    cur = lib.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) VALUES(?,?,?,?)",
        ("import", "", "CN-SH", 1))
    batch_id = cur.lastrowid
    cur = lib.conn.execute(
        "INSERT INTO spots(name,short_name,city) VALUES(?,?,?)",
        ("南汇魔术林湿地", "南汇魔术林", "上海"))
    spot_id = cur.lastrowid
    lib.conn.execute(
        "UPDATE photos SET batch_id=?, spot_id=? WHERE id=?",
        (batch_id, spot_id, ids["good"]))
    lib.conn.commit()
    return lib, ids


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def part_files_under(root: Path) -> list[Path]:
    return sorted(root.rglob("*.part.mp4"))


def widget_inside(child, ancestor) -> bool:
    """子控件当前可见且其矩形完全位于 ancestor 内。"""
    try:
        if child is None or not child.isVisibleTo(ancestor):
            return False
        if child.width() <= 0 or child.height() <= 0:
            return False
        tl = child.mapTo(ancestor, child.rect().topLeft())
        br = child.mapTo(ancestor, child.rect().bottomRight())
        ar = ancestor.rect()
        return ar.contains(tl) and ar.contains(br)
    except Exception:
        return False


def geometry_within_screen(widget, avail) -> bool:
    """窗口几何完全位于屏幕可用区域内(不超屏)。"""
    try:
        g = widget.geometry()
        return (g.left() >= avail.left() and g.top() >= avail.top()
                and g.right() <= avail.right()
                and g.bottom() <= avail.bottom())
    except Exception:
        return False


def qimage_to_pil(img):
    from PIL import Image
    c = img.convertToFormat(QImage.Format.Format_RGB888)
    w, h = c.width(), c.height()
    raw = bytes(c.constBits())
    return Image.frombytes("RGB", (w, h), raw[:w * h * 3])


def pil_diff_count(a, b) -> int:
    from PIL import ImageChops
    d = ImageChops.difference(a, b).convert("L")
    return sum(d.histogram()[1:])


def run(app, tmp: Path, msg: _MsgCapture) -> None:
    from app import i18n
    from app.core import prefs
    from app.db import Library  # noqa: F401 (Library used in make_library)
    from app.i18n import t
    import app.ui.share_video_dialog as svd
    from app.ui.share_video_dialog import (ShareVideoDialog,
                                           copy_video_no_replace,
                                           default_video_filename,
                                           ensure_mp4_path,
                                           friendly_os_error,
                                           stage_key_for_progress,
                                           stage_text, unique_video_path)
    from app.ui.batch_share_dialog import BatchShareDialog

    i18n.set_lang("zh")
    imgs = make_test_images(tmp / "src")
    lib, ids = make_library(tmp, imgs)
    # 把对话框临时目录也收进本次测试临时根, 便于断言无 .part.mp4 / 无残留
    old_tempdir = tempfile.tempdir
    dialog_tmp = tmp / "dialog_tmp"
    dialog_tmp.mkdir()
    tempfile.tempdir = str(dialog_tmp)
    print(f"临时测试库: {tmp}")

    try:
        # ==================================================================
        print("\n[1] 纯函数: 默认文件名 / _2/_3 / 阶段 / OSError / 不覆盖复制")
        # ==================================================================
        when = datetime(2026, 12, 19, 8, 7, 6)
        check(default_video_filename(when)
              == "BirdTrace_20261219_080706.mp4",
              f"默认文件名={default_video_filename(when)}")
        now_name = default_video_filename()
        check(bool(re.fullmatch(r"BirdTrace_\d{8}_\d{6}\.mp4", now_name)),
              f"当前时间默认名格式正确 ({now_name})")
        check(ensure_mp4_path("foo") == Path("foo.mp4")
              and ensure_mp4_path("foo.MP4") == Path("foo.MP4"),
              "ensure_mp4_path: 无扩展名补 .mp4, 保留大写 .MP4")
        nd = tmp / "names"
        nd.mkdir(exist_ok=True)
        base = nd / "BirdTrace_20261219_080706.mp4"
        check(unique_video_path(base) == base, "无冲突→原文件名")
        base.write_bytes(b"a")
        p2 = unique_video_path(base)
        check(p2 == nd / "BirdTrace_20261219_080706_2.mp4",
              f"重名 1 次→_2 ({p2.name})")
        p2.write_bytes(b"b")
        p3 = unique_video_path(base)
        check(p3 == nd / "BirdTrace_20261219_080706_3.mp4",
              f"重名 2 次→_3 ({p3.name})")
        p3.write_bytes(b"c")
        check(unique_video_path(base).name
              == "BirdTrace_20261219_080706_4.mp4", "重名 3 次→_4")

        check(stage_key_for_progress(0, 100) == svd.STAGE_DECODE
              and stage_key_for_progress(10, 100) == svd.STAGE_DECODE
              and stage_key_for_progress(50, 100) == svd.STAGE_RENDER
              and stage_key_for_progress(85, 100) == svd.STAGE_ENCODE
              and stage_key_for_progress(99, 100) == svd.STAGE_ENCODE
              and stage_key_for_progress(100, 100) == svd.STAGE_DONE
              and stage_key_for_progress(0, 0) == svd.STAGE_ENCODE,
              "progress→阶段映射: 解码/渲染/编码/完成")
        labels = [stage_text(k) for k in (
            svd.STAGE_CHECK, svd.STAGE_DECODE, svd.STAGE_RENDER,
            svd.STAGE_ENCODE, svd.STAGE_DONE)]
        check(labels == ["素材检查", "解码", "渲染", "编码", "完成"],
              f"五阶段中文文案齐全 ({labels})")

        e_space = friendly_os_error(
            OSError(errno.ENOSPC, "No space left on device"),
            t("无法保存视频", "Could not save video"))
        e_perm = friendly_os_error(
            OSError(errno.EACCES, "Permission denied"),
            t("无法保存视频", "Could not save video"))
        check("磁盘空间不足" in e_space, f"ENOSPC→磁盘空间不足 ({e_space})")
        check("输出目录不可写" in e_perm, f"EACCES→输出目录不可写 ({e_perm})")

        src_file = nd / "src.bin"
        src_file.write_bytes(b"video-bytes")
        dst_file = nd / "dst.mp4"
        copy_video_no_replace(src_file, dst_file)
        check(dst_file.read_bytes() == b"video-bytes", "独占复制成功")
        try:
            copy_video_no_replace(src_file, dst_file)
            raised = False
        except FileExistsError:
            raised = True
        check(raised and dst_file.read_bytes() == b"video-bytes",
              "目标已存在→FileExistsError 且不覆盖")

        # ==================================================================
        print("\n[2] 素材检查与跳过统计")
        # ==================================================================
        all_ids = [ids["good"], ids["nobird"], ids["video"], ids["raw"]]
        mats = lib.share_video_materials(all_ids)
        mat_ids = [m["photo_id"] for m in mats]
        check(len(mats) == 2 and set(mat_ids) == {ids["good"], ids["nobird"]},
              f"phase1 素材=2(有效+无鸟种), 视频/RAW 排除 (实际{mat_ids})")
        check(len(all_ids) - len(mats) == 2, "跳过数=len(ids)-len(materials)=2")

        dlg_skip = ShareVideoDialog(lib, None, all_ids)
        check(wait_check(app, dlg_skip), "跳过用例: 后台解码检查完成")
        skip_text = ("已跳过 2 张素材（视频 / RAW / 无法读取），"
                     "其余照片已用于生成")
        check(dlg_skip._skipped == 2
              and len(dlg_skip._materials) == 2,
              "对话框素材检查: 2 可用 / 2 跳过")
        check(dlg_skip.material_label.text() == skip_text,
              f"跳过提示文案精确 («{dlg_skip.material_label.text()}»)")
        check(dlg_skip.generate_btn.isEnabled(), "有可用素材→生成按钮启用")
        check(dlg_skip.stage_label.text() == "素材检查",
              "初始阶段文字=素材检查")
        check_check_lifecycle(dlg_skip, "跳过用例")
        dlg_skip.close()
        dlg_skip.deleteLater()

        dlg_all = ShareVideoDialog(lib, None, [ids["good"], ids["nobird"]])
        check(wait_check(app, dlg_all), "全可用用例: 后台解码检查完成")
        check(dlg_all._skipped == 0 and dlg_all.generate_btn.isEnabled()
              and "已跳过" not in dlg_all.material_label.text(),
              f"全部可用: 不显示跳过提示 («{dlg_all.material_label.text()}»)")
        check(dlg_all.stage_label.text() == "素材检查通过：2 张可用",
              "B3/V11: 全部通过时阶段标签显示通过文案 («"
              f"{dlg_all.stage_label.text()}»)")
        dlg_all.close()
        dlg_all.deleteLater()

        dlg_none = ShareVideoDialog(lib, None, [ids["video"], ids["raw"]])
        check(wait_check(app, dlg_none), "全不可用用例: 检查完成")
        check(dlg_none._materials == [] and dlg_none._skipped == 2
              and dlg_none._db_skipped == 2
              and dlg_none._decode_skipped == 0,
              "全部不可用: 素材为空(跳过=数据库过滤 2)")
        check(dlg_none.material_label.text() == "没有可用于分享视频的照片",
              f"全部不可用提示精确 («{dlg_none.material_label.text()}»)")
        check(not dlg_none.generate_btn.isEnabled(),
              "全部不可用→禁用生成按钮")
        msg.clear()
        dlg_none._start_generation()
        check(dlg_none._encoder is None and not dlg_none._encoding
              and dlg_none._temp_dir is None,
              "全部不可用时不启动编码/不建临时目录")
        check(msg.warnings and "没有可用于分享视频的照片"
              in msg.warnings[-1][1],
              "全部不可用直接调生成也有明确错误提示")
        dlg_none.close()
        dlg_none.deleteLater()

        # ==================================================================
        print("\n[2a] 导出前预览: 关键帧 + 平台叠加层/安全区提示(初始参考)")
        # ==================================================================
        msg.clear()
        dlg_pub = ShareVideoDialog(lib, None, [ids["good"]])
        dlg_pub.show()
        app.processEvents()
        check(dlg_pub._checking is True
              and not dlg_pub.publish_card.isVisibleTo(dlg_pub),
              "导出前预览: 素材检查期间不显示预览卡片")
        check(wait_check(app, dlg_pub), "导出前预览: 后台解码检查完成")
        avail = app.primaryScreen().availableGeometry()
        check(dlg_pub.preview_stack.isVisible()
              and dlg_pub.preview_stack.currentWidget() is dlg_pub.publish_card
              and not dlg_pub.preview_card.isVisibleTo(dlg_pub),
              "QStackedWidget 二选一: 当前=导出前预览页, 成片预览页隐藏")
        check(dlg_pub._caption_layout_plan is not None
              and dlg_pub._safe_zone_template is not None
              and dlg_pub._caption_layout_plan.entries[0].block_rect is not None
              and dlg_pub._caption_layout_plan.template_verified is False,
              "素材检查后生成共享字幕布局计划(模板仍标未验证)")
        _plan_e0 = dlg_pub._caption_layout_plan.entries[0]
        check(_plan_e0.spot == "中国·上海·南汇魔术林"
              and abs(_plan_e0.block_h - 162.0) < 1e-6
              and _plan_e0.block_rect is not None
              and abs(_plan_e0.block_top - 1425.36) < 1e-4
              and abs(_plan_e0.block_rect[3] - 1587.36) < 1e-4
              and _plan_e0.block_rect[3] <= 1600.0
              and not _plan_e0.manual_adjust and not _plan_e0.moved,
              f"导出前预览字幕三行版式(鸟点行)固定左下: "
              f"spot={_plan_e0.spot!r}, block_h={_plan_e0.block_h}, "
              f"top={_plan_e0.block_top:.2f}, block={_plan_e0.block_rect}")
        check(dlg_pub.publish_card.isVisibleTo(dlg_pub)
              and dlg_pub.overlay_cb.isChecked()
              and not dlg_pub.safe_zone_cb.isChecked(),
              "导出前预览卡片显示, 默认开平台叠加层/关安全区边界")
        note_text = dlg_pub.publish_note_label.text()
        check("初始参考" in dlg_pub.overlay_cb.text()
              and "初始参考" in note_text
              and "未经平台验证" in note_text
              and "非官方规范" in note_text,
              f"UI 明确标注初始参考/未经平台验证/非官方规范 "
              f"(«{dlg_pub.overlay_cb.text()}» / «{note_text[:40]}…»)")
        got_pix = pump_until(
            app,
            lambda: (dlg_pub._publish_preview_thread is None
                     and dlg_pub.publish_image_label.pixmap() is not None
                     and not dlg_pub.publish_image_label.pixmap().isNull()),
            12.0)
        pm = dlg_pub.publish_image_label.pixmap()
        pump(app, 80)
        check(got_pix and not dlg_pub._publish_preview_error
              and pm is not None and pm.width() > 0 and pm.height() > 0
              and abs(pm.width() / pm.height() - 9.0 / 16.0) < 0.03
              and pm.height() <= dlg_pub.publish_image_label.height()
              and pm.width() <= dlg_pub.publish_image_label.width(),
              f"导出前预览异步渲染关键帧缩略图(9:16 自适应 "
              f"{pm.width() if pm else 0}x{pm.height() if pm else 0}, "
              f"显示区 {dlg_pub.publish_display.width()}x"
              f"{dlg_pub.publish_display.height()})")
        check(geometry_within_screen(dlg_pub, avail)
              and dlg_pub.width() <= avail.width()
              and dlg_pub.height() <= avail.height(),
              f"对话框几何不超屏 (dlg={dlg_pub.geometry().getRect()}, "
              f"屏幕可用={avail.getRect()})")
        check(widget_inside(dlg_pub.publish_card, dlg_pub)
              and widget_inside(dlg_pub.publish_display, dlg_pub)
              and widget_inside(dlg_pub.close_btn, dlg_pub)
              and widget_inside(dlg_pub.generate_btn, dlg_pub)
              and dlg_pub.publish_image_label.height() > 100,
              f"底部操作行常驻视口内且预览可见(预览区 "
              f"{dlg_pub.publish_image_label.width()}x"
              f"{dlg_pub.publish_image_label.height()})")
        check(dlg_pub.publish_image_label.maximumHeight() > 480
              and dlg_pub.publish_image_label.minimumHeight() < 480
              and dlg_pub.video_widget.maximumHeight() > 480
              and dlg_pub.video_widget.minimumHeight() < 480,
              "去掉 min=max=480 硬约束(预览/视频控件按可用高度伸缩)")
        # 预览与成片共用同一份字幕布局结果(共享 layout_plan)
        from app.core import share_video as svcore
        material0 = dict(dlg_pub._materials[0])
        plan_dbg = dlg_pub._caption_layout_plan
        exp_preview = svcore.build_publish_preview(
            [material0], template=dlg_pub._safe_zone_template,
            overlay=True, show_safe_zone=False, layout_plan=plan_dbg)
        raw_preview_img = dlg_pub._publish_preview_image
        same_prev = (raw_preview_img is not None
                     and not raw_preview_img.isNull()
                     and pil_diff_count(qimage_to_pil(raw_preview_img),
                                        qimage_to_pil(exp_preview)) == 0)
        comp_shared = svcore.FrameComposer(
            [material0], top_species=[], layout_plan=plan_dbg,
            safe_zone_template=dlg_pub._safe_zone_template)
        frame_shared = comp_shared.render_photo(0, 0.0)
        comp_shared.close()
        exp_export = svcore.build_publish_preview(
            [material0], template=dlg_pub._safe_zone_template,
            overlay=False, show_safe_zone=False, layout_plan=plan_dbg)
        same_layout = (pil_diff_count(qimage_to_pil(frame_shared),
                                      qimage_to_pil(exp_export)) == 0)
        check(same_prev and same_layout
              and plan_dbg.entries[0].block_rect is not None,
              f"预览与成片共用同一份字幕布局结果(预览帧一致={same_prev}, "
              f"成片帧一致={same_layout}, block="
              f"{plan_dbg.entries[0].block_rect})")
        check(dlg_pub.generate_btn.isEnabled()
              and not dlg_pub.error_label.isVisibleTo(dlg_pub),
              "导出前预览成功不改变生成按钮/主错误提示")
        req_before = dlg_pub._publish_preview_req
        dlg_pub.safe_zone_cb.setChecked(True)
        app.processEvents()
        check(dlg_pub._publish_preview_req > req_before,
              "切换安全区边界触发预览重渲染")
        re_ok = pump_until(
            app,
            lambda: (dlg_pub._publish_preview_thread is None
                     and dlg_pub.publish_image_label.pixmap() is not None
                     and not dlg_pub.publish_image_label.pixmap().isNull()
                     and not dlg_pub._publish_preview_error),
            12.0)
        check(re_ok, "切换安全区边界后预览重新渲染完成且无错误")
        dlg_pub.overlay_cb.setChecked(False)
        app.processEvents()
        re_ok2 = pump_until(
            app,
            lambda: (dlg_pub._publish_preview_thread is None
                     and not dlg_pub._publish_preview_error),
            12.0)
        check(re_ok2 and dlg_pub.generate_btn.isEnabled(),
              "关闭平台叠加层后预览仍可渲染, 生成按钮不受影响")
        dlg_pub.close()
        dlg_pub.deleteLater()
        pump(app, 100)

        # 预览渲染异常: 只做局部提示, 不得阻塞生成/保存或弹模态框
        orig_renderer = svd.publish_preview_render
        try:
            def _boom_preview(*_a, **_kw):
                raise RuntimeError("preview boom")

            svd.publish_preview_render = _boom_preview
            msg.clear()
            dlg_pf = ShareVideoDialog(lib, None, [ids["good"]])
            dlg_pf.show()
            app.processEvents()
            check(wait_check(app, dlg_pf), "预览失败用例: 后台解码检查完成")
            failed_seen = pump_until(
                app,
                lambda: (dlg_pf.publish_error_label.isVisibleTo(dlg_pf)
                         and "预览生成失败"
                         in dlg_pf.publish_error_label.text()
                         and dlg_pf._publish_preview_thread is None),
                12.0)
            check(failed_seen
                  and "不影响生成/保存"
                  in dlg_pf.publish_error_label.text()
                  and "RuntimeError"
                  in dlg_pf.publish_error_label.text(),
                  f"预览渲染异常→局部错误提示 («"
                  f"{dlg_pf.publish_error_label.text()}»)")
            check(dlg_pf.generate_btn.isEnabled()
                  and not dlg_pf._encoding and not dlg_pf._terminal
                  and not dlg_pf.error_label.isVisibleTo(dlg_pf)
                  and not msg.warnings
                  and dlg_pf._video_path is None,
                  "预览失败不阻塞生成/保存: 生成按钮可用, 无模态框, "
                  "主错误标签未占用")
            dlg_pf.close()
            dlg_pf.deleteLater()
            pump(app, 100)
        finally:
            svd.publish_preview_render = orig_renderer

        # 字幕固定左下, 不再有主体避让/人工调整提示: 即使计划带
        # manual_adjust=True 也不显示人工调整警告
        orig_builder = svd.build_caption_layout_plan
        try:
            import dataclasses as _dc
            from app.core import share_video as svcore

            def _force_manual(materials, *, template=None, **kw):
                plan = orig_builder(materials, template=template, **kw)
                entries = tuple(_dc.replace(e, manual_adjust=True)
                                for e in plan.entries)
                return svcore.CaptionLayoutPlan(
                    plan.canvas_width, plan.canvas_height,
                    plan.template_key, plan.template_verified, entries)

            svd.build_caption_layout_plan = _force_manual
            dlg_m = ShareVideoDialog(lib, None, [ids["good"]])
            dlg_m.show()
            app.processEvents()
            check(wait_check(app, dlg_m), "人工调整提示用例: 素材检查完成")
            pump(app, 150)
            check(not dlg_m.layout_warning_label.isVisibleTo(dlg_m)
                  and "人工调整" not in dlg_m.publish_note_label.text()
                  and dlg_m.generate_btn.isEnabled()
                  and dlg_m._previewing is False,
                  f"字幕固定左下→即使计划带 manual_adjust 也不提示人工调整 "
                  f"(«{dlg_m.publish_note_label.text()}»)")
            dlg_m.close()
            dlg_m.deleteLater()
            pump(app, 100)
        finally:
            svd.build_caption_layout_plan = orig_builder

        # ==================================================================
        print("\n[2b] 实际 Pillow 解码验证: 不存在/损坏/混合/全损坏/GUI 响应")
        # ==================================================================
        skip_text_1 = ("已跳过 1 张素材（视频 / RAW / 无法读取），"
                       "其余照片已用于生成")
        skip_text_3 = ("已跳过 3 张素材（视频 / RAW / 无法读取），"
                       "其余照片已用于生成")
        corrupt_id = add_lib_photo(lib, imgs["corrupt"], "hash_corrupt")
        missing_path = tmp / "src" / "missing.jpg"
        if missing_path.exists():
            missing_path.unlink()
        missing_id = add_lib_photo(lib, missing_path, "hash_missing")

        # 不存在路径: 数据库层返回候选, 实际文件检查失败 → 跳过
        dlg_miss = ShareVideoDialog(lib, None, [ids["good"], missing_id])
        dlg_miss.show()
        app.processEvents()
        check(dlg_miss._checking is True,
              "对话框构造后解码检查在后台线程进行(_checking=True)")
        check(wait_check(app, dlg_miss), "不存在路径用例: 后台检查完成")
        check([m["photo_id"] for m in dlg_miss._materials] == [ids["good"]]
              and dlg_miss._skipped == 1
              and dlg_miss._decode_skipped == 1
              and dlg_miss._db_skipped == 0,
              f"不存在路径跳过: 有效=1 跳过=1 (有效="
              f"{[m['photo_id'] for m in dlg_miss._materials]}, "
              f"skip={dlg_miss._skipped}, "
              f"decode_skip={dlg_miss._decode_skipped})")
        check(dlg_miss.material_label.text() == skip_text_1
              and dlg_miss.generate_btn.isEnabled(),
              f"不存在路径: 跳过提示准确且可生成 («"
              f"{dlg_miss.material_label.text()}»)")
        check_check_lifecycle(dlg_miss, "不存在路径")
        dlg_miss.close()
        dlg_miss.deleteLater()

        # 损坏图片: 非图片字节 → Pillow 完整解码失败 → 跳过
        dlg_cor = ShareVideoDialog(lib, None, [ids["good"], corrupt_id])
        dlg_cor.show()
        app.processEvents()
        check(wait_check(app, dlg_cor), "损坏图片用例: 后台检查完成")
        check([m["photo_id"] for m in dlg_cor._materials] == [ids["good"]]
              and dlg_cor._skipped == 1
              and dlg_cor._decode_skipped == 1
              and dlg_cor._db_skipped == 0,
              f"Pillow 无法解码的损坏图片跳过: 有效=1 跳过=1 "
              f"(skip={dlg_cor._skipped}, "
              f"decode_skip={dlg_cor._decode_skipped})")
        check(dlg_cor.material_label.text() == skip_text_1
              and dlg_cor.generate_btn.isEnabled(),
              f"损坏图片: 跳过提示准确且可生成 («"
              f"{dlg_cor.material_label.text()}»)")
        check_check_lifecycle(dlg_cor, "损坏图片")
        dlg_cor.close()
        dlg_cor.deleteLater()

        # 混合有效 + 损坏 + 不存在 + 视频: 有效照片仍成功生成
        msg.clear()
        dlg_mix = ShareVideoDialog(
            lib, None, [ids["good"], corrupt_id, missing_id, ids["video"]])
        dlg_mix.show()
        app.processEvents()
        check(wait_check(app, dlg_mix), "混合用例: 后台检查完成")
        check([m["photo_id"] for m in dlg_mix._materials] == [ids["good"]]
              and dlg_mix._skipped == 3
              and dlg_mix._db_skipped == 1
              and dlg_mix._decode_skipped == 2,
              f"混合跳过数准确 = 数据库过滤1 + 解码失败2 = 3 "
              f"(有效={[m['photo_id'] for m in dlg_mix._materials]}, "
              f"skip={dlg_mix._skipped}, db={dlg_mix._db_skipped}, "
              f"decode={dlg_mix._decode_skipped})")
        check(dlg_mix.material_label.text() == skip_text_3
              and dlg_mix.generate_btn.isEnabled(),
              f"混合用例跳过提示 («{dlg_mix.material_label.text()}»)")
        check_check_lifecycle(dlg_mix, "混合用例")
        dlg_mix.generate_btn.click()
        app.processEvents()
        check(dlg_mix._encoding and dlg_mix._encoder is not None,
              "混合用例: 点击生成启动后台编码(只消费有效照片)")
        mix_done = pump_until(
            app,
            lambda: (dlg_mix.preview_card.isVisibleTo(dlg_mix)
                     or dlg_mix.error_label.isVisibleTo(dlg_mix)),
            40.0)
        check(mix_done and not dlg_mix._encoding
              and dlg_mix.preview_card.isVisibleTo(dlg_mix)
              and not msg.warnings,
              f"混合有效+损坏时有效照片仍成功生成 "
              f"(warnings={[w[1][:40] for w in msg.warnings]})")
        vp_mix = dlg_mix._video_path
        raw_mix = vp_mix.read_bytes() if vp_mix and vp_mix.is_file() else b""
        check(vp_mix is not None and vp_mix.is_file()
              and len(raw_mix) > 5000
              and b"ftyp" in raw_mix[:64] and b"avc1" in raw_mix,
              f"混合用例: 成片为有效 H.264 MP4 ({vp_mix}, "
              f"{len(raw_mix)} bytes)")
        check(dlg_mix.progress.maximum() == 219
              and dlg_mix.progress.value() == 219,
              f"混合用例: 仅 1 张有效照片 → 219 帧 (实际 "
              f"{dlg_mix.progress.value()}/{dlg_mix.progress.maximum()})")
        dlg_mix._shutdown_playback()
        pump(app, 250)
        mix_temp = dlg_mix._temp_dir
        dlg_mix.close()
        pump_until(app, lambda: mix_temp is None
                   or not mix_temp.exists(), 2.0)
        check(mix_temp is not None and not mix_temp.exists(),
              "混合用例: 关窗后临时目录已清理(无残留)")
        dlg_mix.deleteLater()
        pump(app, 100)

        # 全部不可解码: 有效素材为 0 → 禁用生成
        dlg_bad = ShareVideoDialog(lib, None, [corrupt_id, missing_id])
        dlg_bad.show()
        app.processEvents()
        check(wait_check(app, dlg_bad), "全不可解码用例: 后台检查完成")
        check(dlg_bad._materials == [] and dlg_bad._skipped == 2
              and dlg_bad._decode_skipped == 2
              and dlg_bad._db_skipped == 0,
              f"全部不可解码: 有效素材为空, 跳过=2(均为解码失败) "
              f"(skip={dlg_bad._skipped}, "
              f"decode={dlg_bad._decode_skipped})")
        check(dlg_bad.material_label.text()
              == "没有可用于分享视频的照片",
              f"全部不可解码提示 («{dlg_bad.material_label.text()}»)")
        check(not dlg_bad.generate_btn.isEnabled(),
              "全部不可解码→禁用生成按钮")
        check_check_lifecycle(dlg_bad, "全部不可解码")
        msg.clear()
        dlg_bad._start_generation()
        check(dlg_bad._encoder is None and not dlg_bad._encoding
              and dlg_bad._temp_dir is None,
              "全部不可解码: 直接调生成不启动编码/不建临时目录")
        check(msg.warnings and "没有可用于分享视频的照片"
              in msg.warnings[-1][1],
              "全部不可解码: 直接调生成有明确错误提示")
        dlg_bad.close()
        dlg_bad.deleteLater()

        # 解码检查不阻塞 GUI: 大量较大真实 JPEG + 16ms QTimer 探针
        large_ids = []
        large_dir = tmp / "src_large"
        large_dir.mkdir(exist_ok=True)
        from PIL import Image as _PILImage, ImageDraw as _PILDraw
        for k in range(24):
            lp = large_dir / f"large_{k}.jpg"
            im_big = _PILImage.new("RGB", (3000, 2000))
            d_big = _PILDraw.Draw(im_big)
            for y in range(0, 2000, 20):
                c = ((k * 31 + y) % 256, (y * 3) % 256,
                     (k * 17 + y * 2) % 256)
                d_big.rectangle([0, y, 2999, y + 19], fill=c)
            d_big.ellipse([700 + k * 10, 400, 1700 + k * 10, 1400],
                          fill=(200, 40, 60))
            im_big.save(lp, quality=82)
            large_ids.append(add_lib_photo(
                lib, lp, f"hash_large_{k}", 3000, 2000))
        ticks = []
        probe = QTimer()
        probe.setTimerType(Qt.TimerType.PreciseTimer)
        probe.setInterval(16)
        probe.timeout.connect(lambda: ticks.append(time.perf_counter()))
        probe.start()
        t_probe0 = time.perf_counter()
        dlg_probe = ShareVideoDialog(lib, None, large_ids)
        dlg_probe.show()
        checking_seen = dlg_probe._checking
        while dlg_probe._checking and time.perf_counter() - t_probe0 < 30.0:
            app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
            time.sleep(0.002)
        t_probe1 = time.perf_counter()
        probe.stop()
        probe.deleteLater()
        check(checking_seen and not dlg_probe._checking
              and wait_check(app, dlg_probe, 5.0),
              "GUI 响应探针: 后台解码检查完成")
        check(len(dlg_probe._materials) == len(large_ids)
              and dlg_probe.generate_btn.isEnabled(),
              f"GUI 响应用例: {len(large_ids)} 张大图全部有效")
        check(t_probe1 - t_probe0 >= 0.20,
              f"GUI 响应用例: 解码检查耗时 {t_probe1 - t_probe0:.2f}s "
              f"(≥0.20s, 足够观察主线程响应)")
        check(len(ticks) >= 10,
              f"GUI 响应用例: 检查期间 16ms QTimer 探针 tick={len(ticks)} "
              f"(主线程事件循环持续响应, 未被解码阻塞)")
        gaps_ms = [(ticks[i + 1] - ticks[i]) * 1000.0
                   for i in range(len(ticks) - 1)]
        check(not gaps_ms or max(gaps_ms) < 150.0,
              f"GUI 响应用例: 探针最大间隔 "
              f"{max(gaps_ms) if gaps_ms else 0.0:.1f}ms < 150ms")
        check(dlg_probe.progress.maximum() == len(large_ids)
              and dlg_probe.progress.value() == len(large_ids),
              f"GUI 响应用例: 逐张验证进度推进到 "
              f"{dlg_probe.progress.value()}/{dlg_probe.progress.maximum()}")
        check_check_lifecycle(dlg_probe, "GUI 响应")
        dlg_probe.close()
        pump(app, 150)
        dlg_probe.deleteLater()

        # 取消素材检查(取消按钮)
        dlg_cancel_check = ShareVideoDialog(lib, None, large_ids)
        dlg_cancel_check.show()
        app.processEvents()
        check(dlg_cancel_check._checking
              and dlg_cancel_check.cancel_btn.isVisibleTo(dlg_cancel_check),
              "素材检查中: 可取消且进度条可见")
        dlg_cancel_check.cancel_btn.click()
        check(wait_check(app, dlg_cancel_check),
              "取消素材检查: 后台线程收尾退出")
        check(dlg_cancel_check._materials == []
              and not dlg_cancel_check.generate_btn.isEnabled()
              and dlg_cancel_check.material_label.text() == "已取消素材检查",
              f"取消素材检查: 清空素材/禁用生成 («"
              f"{dlg_cancel_check.material_label.text()}»)")
        check(dlg_cancel_check.stage_label.text() == "已取消",
              f"取消素材检查: 阶段=已取消 («"
              f"{dlg_cancel_check.stage_label.text()}»)")
        check_check_lifecycle(dlg_cancel_check, "取消素材检查")
        dlg_cancel_check.close()
        dlg_cancel_check.deleteLater()

        # 检查中关闭窗口: 延后关闭, 等后台检查收尾
        dlg_close_check = ShareVideoDialog(lib, None, large_ids)
        dlg_close_check.show()
        app.processEvents()
        check(dlg_close_check._checking, "关闭窗口用例: 检查进行中")
        dlg_close_check.close()
        app.processEvents()
        check(dlg_close_check.isVisible(),
              "检查中关闭: 不立即销毁, 等后台检查收尾")
        closed_check = pump_until(
            app, lambda: not dlg_close_check.isVisible(), 10.0)
        check(closed_check and wait_check(app, dlg_close_check, 3.0),
              "检查中关闭: 收尾后对话框自动关闭")
        check_check_lifecycle(dlg_close_check, "检查中关闭")
        dlg_close_check.deleteLater()
        pump(app, 100)

        # ==================================================================
        print("\n[3] 入口按钮(BatchShareDialog)")
        # ==================================================================
        b_date = BatchShareDialog(lib, None)
        b_date.show()
        app.processEvents()
        has_video_attr = hasattr(b_date, "video_btn")
        visible_video = [b for b in b_date.findChildren(QPushButton)
                         if b.text() == "生成分享视频"]
        check(not has_video_attr and visible_video == [],
              "日期范围模式: 不创建/不显示「生成分享视频」按钮")
        b_date.close()
        b_date.deleteLater()

        sel_ids = [ids["good"], ids["nobird"]]
        b_sel = BatchShareDialog(lib, None, photo_ids=sel_ids)
        b_sel.show()
        app.processEvents()
        check(hasattr(b_sel, "video_btn")
              and b_sel.video_btn.isVisibleTo(b_sel)
              and b_sel.video_btn.text() == "生成分享视频",
              f"明确选中模式: 存在「生成分享视频」按钮 "
              f"({'显示' if hasattr(b_sel, 'video_btn') and b_sel.video_btn.isVisibleTo(b_sel) else '隐藏'})")
        check(b_sel.video_btn.isEnabled(), "入口按钮默认可用")

        calls = {}

        class _StubVideoDialog:
            def __init__(self, lib_, win_, pids):
                calls["args"] = (lib_, win_, list(pids))

            def exec(self):
                calls["exec"] = calls.get("exec", 0) + 1
                return 0

        orig_svd_cls = svd.ShareVideoDialog
        svd.ShareVideoDialog = _StubVideoDialog
        try:
            b_sel.video_btn.click()
            app.processEvents()
        finally:
            svd.ShareVideoDialog = orig_svd_cls
        check(calls.get("args") is not None
              and calls["args"][0] is lib
              and calls["args"][1] is b_sel
              and calls["args"][2] == sel_ids
              and calls.get("exec") == 1,
              f"点击入口: 传入 BatchShareDialog/photo_ids 并打开对话框 "
              f"(calls={calls})")
        b_sel.close()
        b_sel.deleteLater()

        # ==================================================================
        print("\n[4] 生成 → progress/finished → 预览 → 播放控制")
        # ==================================================================
        msg.clear()
        dlg = ShareVideoDialog(lib, None, [ids["good"]])
        dlg.show()
        app.processEvents()
        check(wait_check(app, dlg), "生成用例: 后台解码检查完成")
        check(dlg.material_label.text() == "已选择 1 张照片，将用于生成分享视频。",
              f"单张素材提示 («{dlg.material_label.text()}»)")
        dlg.generate_btn.click()
        enc = dlg._encoder
        plan_before = dlg._caption_layout_plan
        check(enc is not None and dlg._encoding
              and enc.is_running,
              "点击「生成」启动 ShareVideoEncoder 后台编码")
        check(plan_before is not None
              and dlg._safe_zone_template is not None
              and getattr(enc, "last_layout_plan", None) is plan_before,
              "编码器消费与预览同一份字幕布局计划(同一对象)")
        check(dlg._temp_dir is not None and dlg._temp_out is not None
              and str(dlg._temp_out).endswith(".mp4"),
              f"创建临时输出路径 ({dlg._temp_out})")
        check(dlg.cancel_btn.isVisibleTo(dlg)
              and dlg.progress.isVisibleTo(dlg)
              and not dlg.generate_btn.isEnabled(),
              "生成中: 显示进度条/取消, 禁用生成")
        check(dlg.stage_label.text() == "解码",
              f"启动后阶段文字=解码 («{dlg.stage_label.text()}»)")

        got = {"progress": [], "finished": [], "error": [], "cancelled": []}
        if enc is not None:
            enc.progress.connect(lambda s, n_: got["progress"].append((s, n_)))
            enc.finished.connect(lambda p: got["finished"].append(p))
            enc.error.connect(lambda m: got["error"].append(m))
            enc.cancelled.connect(lambda: got["cancelled"].append(True))

        done = pump_until(
            app,
            lambda: (dlg.preview_card.isVisibleTo(dlg)
                     or dlg.error_label.isVisibleTo(dlg)),
            60.0)
        check(done and not got["error"] and not got["cancelled"],
              f"编码完成无错误 (finished={got['finished'][:1]}, "
              f"error={got['error'][:1]})")
        prog = got["progress"]
        check(len(prog) >= 2 and prog[-1] == (219, 219),
              f"progress 信号 sent/total 流转, 末次={prog[-1] if prog else None}")
        check(all(prog[i][0] <= prog[i + 1][0]
                  for i in range(len(prog) - 1)),
              "progress 单调不降")
        check(not got["finished"] or got["finished"][0] == str(dlg._video_path),
              "finished 信号携带最终输出路径")
        check(dlg.stage_label.text() == "完成",
              f"完成后阶段文字=完成 («{dlg.stage_label.text()}»)")
        check(dlg.progress.value() == dlg.progress.maximum() == 219
              and dlg.progress.isVisibleTo(dlg),
              f"进度条满格 219/219 (实际 {dlg.progress.value()}/"
              f"{dlg.progress.maximum()})")
        check(not dlg.cancel_btn.isVisibleTo(dlg)
              and not dlg.generate_btn.isVisibleTo(dlg),
              "完成后取消/生成按钮隐藏")

        vp = dlg._video_path
        temp_dir = dlg._temp_dir
        check(vp is not None and vp.is_file() and vp.stat().st_size > 5000,
              f"实际生成 MP4 存在且非空 ({vp})")
        raw = vp.read_bytes() if vp and vp.is_file() else b""
        check(b"ftyp" in raw[:64] and b"moov" in raw and b"mdat" in raw
              and b"avc1" in raw and b"avcC" in raw,
              "成片为有效 H.264 MP4 (ftyp/moov/mdat/avc1/avcC)")
        check(dlg.preview_card.isVisibleTo(dlg)
              and dlg.play_btn.isVisibleTo(dlg)
              and dlg.replay_btn.isVisibleTo(dlg)
              and dlg.save_btn.isVisibleTo(dlg),
              "完成进入成片预览, 播放/暂停/重新播放/保存可见")
        check(dlg.preview_stack.currentWidget() is dlg.preview_card
              and not dlg.publish_card.isVisibleTo(dlg),
              "生成后切换到成片预览页, 导出前预览卡隐藏(替换非追加)")
        check(enc is not None
              and enc.lifecycle.get("layout_plan_shared") is True
              and enc.last_layout_plan is plan_before,
              f"后台编码 worker 使用共享布局计划 "
              f"(shared={enc.lifecycle.get('layout_plan_shared') if enc else None})")
        pump(app, 80)
        avail_gen = app.primaryScreen().availableGeometry()
        check(geometry_within_screen(dlg, avail_gen)
              and dlg.width() <= avail_gen.width()
              and dlg.height() <= avail_gen.height(),
              f"生成后对话框仍不超屏 (dlg={dlg.geometry().getRect()}, "
              f"屏幕={avail_gen.getRect()})")
        check(widget_inside(dlg.preview_card, dlg)
              and widget_inside(dlg.preview_display, dlg)
              and widget_inside(dlg.video_widget, dlg)
              and widget_inside(dlg.play_btn, dlg)
              and widget_inside(dlg.replay_btn, dlg)
              and widget_inside(dlg.save_btn, dlg)
              and widget_inside(dlg.close_btn, dlg)
              and dlg.video_widget.width() > 0
              and dlg.video_widget.height() > 0
              and abs(dlg.video_widget.width()
                      / dlg.video_widget.height() - 9.0 / 16.0) < 0.03,
              f"成片预览等比自适应且底部按钮在视口内 "
              f"(video={dlg.video_widget.width()}x{dlg.video_widget.height()}, "
              f"显示区={dlg.preview_display.width()}x"
              f"{dlg.preview_display.height()})")
        check(dlg.player is not None
              and dlg.player.source().toLocalFile()
              and Path(dlg.player.source().toLocalFile()).resolve()
              == vp.resolve(),
              f"QMediaPlayer 加载实际生成文件 ({dlg.player.source().toLocalFile() if dlg.player else None})")

        dur_ok = pump_until(app, lambda: dlg.player.duration() > 0, 8.0)
        check(dur_ok and abs(dlg.player.duration() - 7300) <= 250,
              f"预览回读时长≈7.3s (实际 {dlg.player.duration() if dlg.player else 0}ms)")
        if not dur_ok:
            dlg.play_btn.click()
            dur_ok = pump_until(app, lambda: dlg.player.duration() > 0, 8.0)
        # 播放/暂停
        if dlg.player.playbackState() != \
                QMediaPlayer.PlaybackState.PlayingState:
            dlg.play_btn.click()
        playing = pump_until(
            app, lambda: dlg.player.playbackState()
            == QMediaPlayer.PlaybackState.PlayingState, 6.0)
        check(playing and "暂停" in dlg.play_btn.text(),
              f"预览可播放, 按钮变「暂停」 («{dlg.play_btn.text()}»)")
        if playing:
            dlg.play_btn.click()
            paused = pump_until(
                app, lambda: dlg.player.playbackState()
                == QMediaPlayer.PlaybackState.PausedState, 6.0)
            check(paused and "播放" in dlg.play_btn.text(),
                  f"点「暂停」→Paused, 按钮回「播放」 («{dlg.play_btn.text()}»)")
            dlg.play_btn.click()
            pump_until(app, lambda: dlg.player.playbackState()
                       == QMediaPlayer.PlaybackState.PlayingState, 4.0)
        # 重新播放
        pump(app, 250)
        dlg.replay_btn.click()
        pump(app, 200)
        replaying = pump_until(
            app, lambda: dlg.player.playbackState()
            == QMediaPlayer.PlaybackState.PlayingState, 5.0)
        pos_after = int(dlg.player.position()) if dlg.player else 0
        check(replaying and pos_after < 3000,
              f"「重新播放」回到开头播放 (position={pos_after}ms)")

        # 预览失败提示: 不静默, 且成片仍可保存
        msg.clear()
        dlg._on_player_error(None, "H.264 decode failed")
        check(dlg.error_label.isVisibleTo(dlg)
              and "预览播放失败" in dlg.error_label.text()
              and "成片仍可保存" in dlg.error_label.text(),
              f"预览播放失败给出清晰提示 («{dlg.error_label.text()}»)")
        check(any("预览播放失败" in w[1] for w in msg.warnings),
              "预览播放失败弹警告框")

        # 真实无效视频源: 走 QMediaPlayer errorOccurred/InvalidMedia 信号路径
        bad_src = tmp / "bad_preview.mp4"
        bad_src.write_bytes(b"this is not a valid mp4 file")
        msg.clear()
        dlg._enter_preview(bad_src)
        bad_ok = pump_until(
            app,
            lambda: (dlg.error_label.isVisibleTo(dlg)
                     and "预览播放失败" in dlg.error_label.text()
                     and "H.264 decode failed" not in dlg.error_label.text()),
            6.0)
        check(bad_ok and any("预览播放失败" in w[1] for w in msg.warnings),
              f"无效视频源→播放器错误信号给清晰提示 "
              f"(«{dlg.error_label.text()}»)")

        # ==================================================================
        print("\n[5] 保存: 默认名/去重不覆盖/目录记忆/失败提示")
        # ==================================================================
        save_dir = tmp / "saved"
        save_dir.mkdir()
        prefs.set_last_dir(lib, "share_video_save", save_dir)
        dlg._generated_at = when
        check(dlg._suggest_save_path() == save_dir / default_video_filename(when),
              f"建议保存路径=上次目录+默认名 ({dlg._suggest_save_path().name})")
        target = save_dir / default_video_filename(when)
        target_2 = save_dir / "BirdTrace_20261219_080706_2.mp4"
        target.write_bytes(b"existing-1")
        target_2.write_bytes(b"existing-2")
        check(dlg._suggest_save_path()
              == save_dir / "BirdTrace_20261219_080706_3.mp4",
              "建议保存路径自动跳到 _3")

        orig_save = QFileDialog.getSaveFileName
        save_call = {}

        def fake_save(parent, caption, directory, file_filter,
                      selectedFilter="", options=None):
            save_call["dir"] = str(directory)
            save_call["caption"] = caption
            save_call["filter"] = file_filter
            save_call["options"] = options
            return str(target), file_filter

        QFileDialog.getSaveFileName = staticmethod(fake_save)
        msg.clear()
        try:
            dlg.save_btn.click()
            app.processEvents()
        finally:
            QFileDialog.getSaveFileName = orig_save
        saved_3 = save_dir / "BirdTrace_20261219_080706_3.mp4"
        check(save_call.get("dir") == str(save_dir
                                          / "BirdTrace_20261219_080706_3.mp4"),
              f"保存对话框起始=默认目录+不冲突文件名 ({save_call.get('dir')})")
        opts = save_call.get("options")
        check(opts is not None and bool(
            opts & QFileDialog.Option.DontConfirmOverwrite),
              f"保存对话框带 DontConfirmOverwrite ({opts})")
        check(target.read_bytes() == b"existing-1"
              and target_2.read_bytes() == b"existing-2",
              "已有文件绝不被覆盖")
        check(saved_3.is_file() and sha256(saved_3) == sha256(vp),
              f"重名自动落 _3.mp4 且内容与成片一致 ({saved_3.name})")
        check(prefs.last_dir(lib, "share_video_save", Path.home())
              == save_dir, "保存成功记住上次导出目录 share_video_save")
        check(any(str(saved_3) in i[1] for i in msg.infos),
              "保存成功有明确提示")
        check(dlg.status_label.isVisibleTo(dlg)
              and str(saved_3) in dlg.status_label.text(),
              "界面显示已保存路径")

        # 保存失败(磁盘空间不足): 不静默, 无半成品
        orig_copy = svd.copy_video_no_replace

        def fake_copy(src_, dst_):
            raise OSError(errno.ENOSPC, "No space left on device")

        svd.copy_video_no_replace = fake_copy

        def fake_save_fail(parent, caption, directory, file_filter,
                           selectedFilter="", options=None):
            return str(save_dir / "fail.mp4"), file_filter

        QFileDialog.getSaveFileName = staticmethod(fake_save_fail)
        msg.clear()
        try:
            dlg.save_btn.click()
            app.processEvents()
        finally:
            QFileDialog.getSaveFileName = orig_save
            svd.copy_video_no_replace = orig_copy
        check(any("磁盘空间不足" in w[1] for w in msg.warnings),
              f"保存 ENOSPC→清晰提示 ({msg.warnings[-1][1] if msg.warnings else ''})")
        check(not (save_dir / "fail.mp4").exists()
              and not (save_dir / "fail_2.mp4").exists(),
              "保存失败不留下半成品/伪装成品文件")

        # 关窗清理临时文件, 已保存成品不受影响
        check(temp_dir is not None and temp_dir.exists(),
              "预览/保存期间临时目录尚在")
        dlg.close()
        pump(app, 350)
        check(not temp_dir.exists(),
              f"关窗后临时目录已删除 (残留={temp_dir.exists()})")
        check(part_files_under(tmp) == [], "无 .part.mp4 残留")
        check(saved_3.is_file(), "关窗后已保存成品保留")
        dlg.deleteLater()

        # ==================================================================
        print("\n[6] 取消: 无 .part.mp4 / 无成品 / 按钮恢复")
        # ==================================================================
        msg.clear()
        dlg_c = ShareVideoDialog(lib, None, [ids["good"], ids["nobird"]])
        dlg_c.show()
        app.processEvents()
        check(wait_check(app, dlg_c), "取消用例: 后台解码检查完成")
        dlg_c.generate_btn.click()
        enc_c = dlg_c._encoder
        temp_c = dlg_c._temp_dir
        out_c = dlg_c._temp_out
        check(enc_c is not None and temp_c is not None and out_c is not None,
              "取消用例: 启动编码/建临时目录")
        seen_c = {"progress": [], "clicked": False}

        def on_cancel_progress(s, n_):
            seen_c["progress"].append((s, n_))
            if not seen_c["clicked"] and s >= 8:
                seen_c["clicked"] = True
                dlg_c.cancel_btn.click()

        if enc_c is not None:
            enc_c.progress.connect(on_cancel_progress)
        stopped = pump_until(
            app,
            lambda: (not dlg_c._encoding and dlg_c._encoder is None),
            20.0)
        check(stopped and seen_c["clicked"],
              f"取消: 进度中点击取消并收尾 (progress={len(seen_c['progress'])}, "
              f"clicked={seen_c['clicked']})")
        check(dlg_c.stage_label.text() == "已取消"
              and dlg_c.status_label.isVisibleTo(dlg_c)
              and "临时文件已清理" in dlg_c.status_label.text(),
              f"取消后阶段/状态文字 («{dlg_c.stage_label.text()}» / "
              f"«{dlg_c.status_label.text()}»)")
        check(dlg_c.generate_btn.isVisibleTo(dlg_c)
              and dlg_c.generate_btn.isEnabled()
              and not dlg_c.cancel_btn.isVisibleTo(dlg_c)
              and not dlg_c.progress.isVisibleTo(dlg_c),
              "取消后: 生成按钮恢复, 取消/进度隐藏")
        check(not dlg_c.preview_card.isVisibleTo(dlg_c)
              and dlg_c._video_path is None,
              "取消后不进入预览、无成品路径")
        check(not temp_c.exists() and not out_c.exists(),
              f"取消后临时目录/输出文件不存在 (dir={temp_c.exists()}, "
              f"out={out_c.exists()})")
        check(part_files_under(tmp) == [], "取消后无 .part.mp4 残留")
        check(not list(dialog_tmp.glob("birdtrace_share_video_*")),
              "取消后无临时目录/成品文件残留")
        dlg_c.close()
        dlg_c.deleteLater()

        # ==================================================================
        print("\n[7] 编码中关窗: 延后关闭 + 清理")
        # ==================================================================
        msg.clear()
        dlg_x = ShareVideoDialog(lib, None, [ids["good"]])
        dlg_x.show()
        app.processEvents()
        check(wait_check(app, dlg_x), "关窗用例: 后台解码检查完成")
        dlg_x.generate_btn.click()
        temp_x = dlg_x._temp_dir
        progress_x = pump_until(app, lambda: dlg_x.progress.value() >= 5, 10.0)
        check(progress_x and dlg_x._encoding,
              f"关窗用例: 编码进行中 (value={dlg_x.progress.value()})")
        dlg_x.close()
        app.processEvents()
        check(dlg_x.isVisible(), "编码中点关闭: 不立即销毁, 等编码器收尾")
        closed = pump_until(app, lambda: not dlg_x.isVisible(), 20.0)
        check(closed, "编码中收尾后对话框自动关闭")
        check(temp_x is not None and not temp_x.exists(),
              "编码中关窗: 临时目录已清理")
        check(part_files_under(tmp) == [], "编码中关窗: 无 .part.mp4 残留")
        check(dlg_x._video_path is None, "编码中关窗: 不产生成品路径")
        dlg_x.deleteLater()

        # ==================================================================
        print("\n[8] 异常: 编码器不可用 / 编码器 error 信号")
        # ==================================================================
        orig_enc_cls = svd.ShareVideoEncoder
        svd.ShareVideoEncoder = None
        msg.clear()
        dlg_u = ShareVideoDialog(lib, None, [ids["good"]])
        dlg_u.show()
        app.processEvents()
        check(wait_check(app, dlg_u), "编码器不可用用例: 后台解码检查完成")
        dlg_u.generate_btn.click()
        app.processEvents()
        check(dlg_u.error_label.isVisibleTo(dlg_u)
              and "视频编码器不可用" in dlg_u.error_label.text(),
              f"编码器不可用→明确提示 («{dlg_u.error_label.text()}»)")
        check(msg.warnings and "视频编码器不可用" in msg.warnings[-1][1],
              "编码器不可用弹警告框")
        check(dlg_u.generate_btn.isVisibleTo(dlg_u)
              and dlg_u.generate_btn.isEnabled()
              and dlg_u._temp_dir is None,
              "编码器不可用: 恢复生成按钮, 无临时目录残留")
        dlg_u.close()
        dlg_u.deleteLater()
        svd.ShareVideoEncoder = orig_enc_cls

        fake_enc_holder = {}

        class _FakeEncoder(QObject):
            progress = Signal(int, int)
            finished = Signal(str)
            cancelled = Signal()
            error = Signal(str)

            def __init__(self):
                super().__init__()
                self.is_running = True
                self.last_result = {}
                self.cancel_called = False

            def start(self, materials, output_path, **kw):
                fake_enc_holder["start_kwargs"] = dict(kw)
                self.error.emit("编码器错误: FormatError H.264 encoder failed")
                self.is_running = False
                return False

            def cancel(self):
                self.cancel_called = True

        svd.ShareVideoEncoder = _FakeEncoder
        cp_before = dict(lib.copyright_defaults_get() or {})
        lib.copyright_defaults_set(
            creator="对话框作者", copyright_notice="© 2026 对话框作者",
            copyright_owner="对话框工作室", credit_line="摄影：对话框作者")
        try:
            msg.clear()
            dlg_e = ShareVideoDialog(lib, None, [ids["good"]])
            dlg_e.show()
            app.processEvents()
            check(wait_check(app, dlg_e), "error 信号用例: 后台解码检查完成")
            dlg_e.generate_btn.click()
            app.processEvents()
            check(dlg_e.error_label.isVisibleTo(dlg_e)
                  and "视频编码失败" in dlg_e.error_label.text()
                  and "H.264" in dlg_e.error_label.text(),
                  f"编码器 error 信号→编码失败提示 («{dlg_e.error_label.text()}»)")
            check(len(msg.warnings) == 1
                  and "视频编码失败" in msg.warnings[0][1],
                  f"error 信号只弹一次警告 (count={len(msg.warnings)})")
            _kw = fake_enc_holder.get("start_kwargs") or {}
            check(_kw.get("creator") == "对话框作者"
                  and _kw.get("copyright_text") == "© 2026 对话框作者",
                  f"对话框从版权单源取 creator/copyright_text 传给 enc.start "
                  f"(creator={_kw.get('creator')!r}, "
                  f"copyright_text={_kw.get('copyright_text')!r})")
            check(dlg_e._temp_dir is None
                  and not dlg_e._encoding
                  and dlg_e.generate_btn.isEnabled(),
                  "error 后清理临时目录/恢复生成按钮")
            dlg_e.close()
            dlg_e.deleteLater()
        finally:
            svd.ShareVideoEncoder = orig_enc_cls
            lib.copyright_defaults_set(**{
                k: cp_before.get(k, "") for k in lib.CP_FIELDS})

        # ==================================================================
        print("\n[9] i18n: 英文模式无中文残留")
        # ==================================================================
        from verify_i18n import collect_texts, zh_residue
        i18n.set_lang("en")
        try:
            dlg_en = ShareVideoDialog(lib, None, all_ids)
            dlg_en.show()
            app.processEvents()
            check(wait_check(app, dlg_en), "英文用例: 后台解码检查完成")
            texts = collect_texts(dlg_en)
            bad = zh_residue(texts)
            check(not bad,
                  f"ShareVideoDialog 英文文案无中文残留 (残留={bad[:4]})")
            check("initial reference" in dlg_en.overlay_cb.text().lower()
                  and "not platform-verified"
                  in dlg_en.publish_note_label.text().lower(),
                  f"导出前预览英文文案(叠加层/未验证说明) («"
                  f"{dlg_en.overlay_cb.text()}»)")
            check("Skipped 2 items" in dlg_en.material_label.text()
                  and "Checking materials" == dlg_en.stage_label.text(),
                  f"英文素材/阶段文案 («{dlg_en.material_label.text()}» / "
                  f"«{dlg_en.stage_label.text()}»)")
            dlg_en.close()
            dlg_en.deleteLater()

            b_en = BatchShareDialog(lib, None, photo_ids=sel_ids)
            b_en.show()
            app.processEvents()
            check(hasattr(b_en, "video_btn")
                  and b_en.video_btn.text() == "Generate share video",
                  f"批量分享入口英文按钮 («"
                  f"{b_en.video_btn.text() if hasattr(b_en, 'video_btn') else '无'}»)")
            b_en.close()
            b_en.deleteLater()
        finally:
            i18n.set_lang("zh")

        pump(app, 200)
        check(not list(dialog_tmp.glob("birdtrace_share_video_*")),
              "全程结束后无临时输出目录残留")
        check(part_files_under(tmp) == [], "全程结束后无 .part.mp4 残留")

        print("\n验证临时库与素材清理...")
    finally:
        tempfile.tempdir = old_tempdir
        try:
            lib.close()
        except Exception:
            pass
        pump(app, 250)
        shutil.rmtree(tmp, ignore_errors=True)
    check(not tmp.exists(), "临时测试库目录已删除")


def main() -> int:
    app = QApplication(sys.argv)
    from app import theme
    theme.apply_theme(app, "light")
    msg = _MsgCapture()
    msg.install()
    tmp = Path(tempfile.mkdtemp(prefix="birdtrace_verify_share_video_dialog_"))
    try:
        run(app, tmp, msg)
    except Exception:
        traceback.print_exc()
        check(False, "验证脚本运行未抛异常")
        shutil.rmtree(tmp, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
