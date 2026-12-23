# -*- coding: utf-8 -*-
"""一键生成分享视频对话框(阶段3, 2026-12-19)。

消费阶段1 `lib.share_video_materials(photo_ids)` 与阶段2
`ShareVideoEncoder.start(...)`(仅传解码验证通过的有效素材):
  · 打开即查素材(后台线程逐张 Pillow 解码验证, 不阻塞 GUI):
    跳过数 = len(photo_ids) - 有效素材数 = 数据库过滤(视频 / RAW) +
    解码验证失败(文件不存在 / 无法读取 / 无法解码); 跳过>0 明示
    「视频 / RAW / 无法读取」; 全部不可用则禁用生成。
    每张解码后立即释放, 单张失败只跳过该张。
  · 点「生成」→ 建临时目录与临时输出路径 → 后台编码(主线程不阻塞);
    编码只消费解码验证通过的有效素材列表(跳过的不再进入成片)。
  · 生成中: progress(sent,total) 进度条 + 阶段文字(素材检查/解码/渲染/编码/
    完成) + 取消(encoder.cancel())。
  · 完成后进入成片预览: QMediaPlayer + QVideoWidget 播放实际生成的 MP4,
    提供播放/暂停、重新播放、保存。
  · 保存: QFileDialog(不弹覆盖确认, 由本模块重名自动 _2/_3 且独占创建,
    绝不覆盖已有文件); 默认名 BirdTrace_YYYYMMDD_HHMMSS.mp4(生成时间);
    目录记忆走 prefs.last_dir/set_last_dir("share_video_save")。
  · 取消/失败/关窗: 等编码器收尾(关窗采用延后关闭, 不阻塞事件循环),
    删除本次临时目录(含可能的 .part.mp4), 不产生伪装成品的文件。
"""
from __future__ import annotations

import errno
import os
import shutil
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (QObject, QPoint, QRect, QSize, Qt, QThread,
                            QTimer, QUrl, Signal, Slot)
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QHBoxLayout,
                               QLabel, QMessageBox, QProgressBar, QPushButton,
                               QSizePolicy, QStackedWidget, QVBoxLayout,
                               QWidget)

from .. import theme
from ..core import prefs
from ..i18n import t, tn
from ..theme.widgets import make_card

def _load_media_classes():
    try:
        from PySide6.QtMultimedia import QMediaPlayer
        from PySide6.QtMultimediaWidgets import QVideoWidget
        return QMediaPlayer, QVideoWidget, ""
    except Exception as exc:        # 预览组件不可用不应拦保存/生成
        return None, None, str(exc)


def _load_encoder_class():
    try:
        from ..core.share_video import ShareVideoEncoder
        return ShareVideoEncoder, ""
    except Exception as exc:        # 编码器不可用: 点生成时给明确提示
        return None, str(exc)


def _load_decoder():
    try:
        from ..core.share_video import load_photo_rgb
        return load_photo_rgb, ""
    except Exception as exc:        # 解码器不可用: 素材检查失败并明示
        return None, str(exc)


def _load_publish_preview():
    try:
        from ..core.share_video import (build_caption_layout_plan,
                                        build_publish_preview,
                                        get_safe_zone_template)
        return (build_publish_preview, get_safe_zone_template,
                build_caption_layout_plan, "")
    except Exception as exc:        # 预览不可用不应阻塞生成/保存
        return None, None, None, str(exc)


def _load_outro_credit():
    try:
        from ..core.share_video import outro_credit_from_cp
        return outro_credit_from_cp, ""
    except Exception as exc:        # 署名不可用不应阻塞生成/保存
        return None, str(exc)


QMediaPlayer, QVideoWidget, _MEDIA_IMPORT_ERROR = _load_media_classes()
ShareVideoEncoder, _ENCODER_IMPORT_ERROR = _load_encoder_class()
load_photo_rgb, _DECODER_IMPORT_ERROR = _load_decoder()
(publish_preview_render, get_safe_zone_template, build_caption_layout_plan,
 _PUBLISH_PREVIEW_IMPORT_ERROR) = _load_publish_preview()
outro_credit_from_cp, _OUTRO_CREDIT_IMPORT_ERROR = _load_outro_credit()


class _AspectFitBox(QWidget):
    """把 9:16 预览子控件等比缩放居中到可用区域（无固定 480 硬约束）。

    只负责给子控件分配等比最大矩形并发出 resized 信号；高度由所在的
    QStackedWidget 随屏幕可用高度自适应。
    """

    resized = Signal(int, int)

    def __init__(self, child: QWidget, aspect_w: int = 9, aspect_h: int = 16,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._child = child
        self._aspect = float(aspect_w) / float(aspect_h) if aspect_h else 1.0
        child.setParent(self)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(120)
        self._last_size = (0, 0)

    def sizeHint(self) -> QSize:
        return self._child.sizeHint().expandedTo(QSize(180, 320))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_geometry()

    def _apply_geometry(self):
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        cw = w
        ch = int(round(cw / self._aspect))
        if ch > h:
            ch = h
            cw = int(round(ch * self._aspect))
        cw = max(1, min(w, cw))
        ch = max(1, min(h, ch))
        x = (w - cw) // 2
        y = (h - ch) // 2
        self._child.setGeometry(x, y, cw, ch)
        if (cw, ch) != self._last_size:
            self._last_size = (cw, ch)
            self.resized.emit(cw, ch)

# 阶段键(界面文字统一由 stage_text 走 t())
STAGE_CHECK = "check"
STAGE_DECODE = "decode"
STAGE_RENDER = "render"
STAGE_ENCODE = "encode"
STAGE_DONE = "done"

SAVE_DIR_KEY = "share_video_save"


def stage_text(key: str) -> str:
    """阶段键 → 当前语言文案。"""
    if key == STAGE_CHECK:
        return t("素材检查", "Checking materials")
    if key == STAGE_DECODE:
        return t("解码", "Decoding")
    if key == STAGE_RENDER:
        return t("渲染", "Rendering")
    if key == STAGE_ENCODE:
        return t("编码", "Encoding")
    if key == STAGE_DONE:
        return t("完成", "Done")
    return t("准备中", "Preparing")


def stage_key_for_progress(sent: int, total: int) -> str:
    """progress(sent,total) → 阶段键。

    阶段2只上报已送帧数/总帧数(没有独立阶段信号), 这里按进度近似映射:
    起始 10% = 解码, 10%~85% = 渲染, 85%~完成前 = 编码, 送满 = 完成。
    纯函数, 便于验证脚本直接断言。"""
    try:
        total_i = int(total)
        sent_i = int(sent)
    except (TypeError, ValueError):
        return STAGE_DECODE
    if total_i <= 0:
        return STAGE_ENCODE
    if sent_i >= total_i:
        return STAGE_DONE
    ratio = max(0.0, sent_i / float(total_i))
    if ratio <= 0.10:
        return STAGE_DECODE
    if ratio < 0.85:
        return STAGE_RENDER
    return STAGE_ENCODE


def default_video_filename(when: datetime | None = None) -> str:
    """默认保存文件名: BirdTrace_YYYYMMDD_HHMMSS.mp4(生成时间)。"""
    dt = when if when is not None else datetime.now()
    return f"BirdTrace_{dt.strftime('%Y%m%d_%H%M%S')}.mp4"


def unique_video_path(path: str | Path) -> Path:
    """不覆盖已有文件: 冲突时在扩展名前依次追加 _2 / _3 …。"""
    p = Path(path)
    if not os.path.lexists(str(p)):
        return p
    stem, suffix = p.stem, p.suffix
    n = 2
    while os.path.lexists(str(p.parent / f"{stem}_{n}{suffix}")):
        n += 1
    return p.parent / f"{stem}_{n}{suffix}"


def ensure_mp4_path(path: str | Path) -> Path:
    """保存路径强制 .mp4 扩展名(无扩展名/其它扩展名补 .mp4)。"""
    p = Path(path)
    if p.suffix.lower() != ".mp4":
        p = Path(str(p) + ".mp4")
    return p


def friendly_os_error(exc: BaseException, action: str) -> str:
    """OSError → 用户可读提示(action 已由调用方 t() 翻译)。"""
    code = getattr(exc, "errno", None)
    winerr = getattr(exc, "winerror", None)
    if code == errno.ENOSPC or winerr in (39, 112):
        return t(f"磁盘空间不足：{exc}", f"Not enough disk space: {exc}")
    if code in (errno.EACCES, errno.EPERM, errno.EROFS) or winerr in (5, 19):
        return t(f"输出目录不可写：{exc}",
                 f"Output folder is not writable: {exc}")
    return t(f"{action}：{exc}", f"{action}: {exc}")


def copy_video_no_replace(src: str | Path, dst: str | Path) -> None:
    """独占创建目标后复制; 目标已存在抛 FileExistsError, 失败清理半成品。"""
    src_p, dst_p = Path(src), Path(dst)
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL
             | getattr(os, "O_BINARY", 0))
    fd = os.open(str(dst_p), flags)
    try:
        fo = os.fdopen(fd, "wb")
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise
    try:
        with fo, open(src_p, "rb") as fi:
            shutil.copyfileobj(fi, fo, 1 << 20)
            fo.flush()
            os.fsync(fo.fileno())
    except Exception:
        try:
            if os.path.lexists(str(dst_p)):
                os.unlink(str(dst_p))
        except OSError:
            pass
        raise


class _MaterialCheckWorker(QObject):
    """后台逐张 Pillow 解码验证素材(在 QThread 内运行, 不阻塞 GUI)。

    · 只验证候选照片能否被 load_photo_rgb 完整解码(Pillow Image.open →
      exif_transpose → convert("RGB"));
    · 文件不存在 / 无法读取 / 无法解码 → 跳过该张(计入 skipped_decode);
    · 每张解码后立即释放原图, 不把所有原图留在内存;
    · 通过 progress/done 信号回传进度与结果(有效素材 + 跳过数 + 错误)。
    """

    progress = Signal(int, int)   # checked, total
    done = Signal(object)         # result dict

    def __init__(self, candidates: list[dict],
                 cancel_event: threading.Event):
        super().__init__()
        self._candidates = [dict(m or {}) for m in (candidates or [])]
        self._cancel_event = cancel_event
        self.thread_ref: QThread | None = None
        self.result: dict = {}
        self.lifecycle: dict = {
            "worker_ident": None,
            "worker_destroyed_ident": None,
            "thread_destroyed_ident": None,
            "decoded_count": 0,
            "failed_count": 0,
        }
        self.destroyed.connect(
            lambda *_, _life=self.lifecycle:
            _life.__setitem__("worker_destroyed_ident",
                              threading.get_ident()))

    @staticmethod
    def _decode_ok(material: dict) -> bool:
        """实际完整解码验证一张照片; 成功后立即释放 PIL Image。"""
        path = str((material or {}).get("path") or "")
        if not path or not os.path.isfile(path):
            return False
        decoder = load_photo_rgb
        if decoder is None:
            return False
        try:
            im = decoder(path)
        except Exception:
            return False
        if im is None:
            return False
        try:
            size = im.size
            if not size or size[0] <= 0 or size[1] <= 0:
                return False
        except Exception:
            return False
        finally:
            # 逐张解码后立即释放, 不把所有原图长期留在内存
            try:
                im.close()
            except Exception:
                pass
            del im
        return True

    @Slot()
    def run(self) -> None:
        self.lifecycle["worker_ident"] = threading.get_ident()
        valid: list[dict] = []
        skipped_decode = 0
        cancelled = False
        error = ""
        total = len(self._candidates)
        try:
            if load_photo_rgb is None:
                error = t(f"图片解码器不可用：{_DECODER_IMPORT_ERROR}",
                          f"Image decoder unavailable: "
                          f"{_DECODER_IMPORT_ERROR}")
            else:
                for idx, material in enumerate(self._candidates):
                    if self._cancel_event.is_set():
                        cancelled = True
                        break
                    if self._decode_ok(material):
                        valid.append(material)
                    else:
                        skipped_decode += 1
                    self.progress.emit(idx + 1, total)
                if self._cancel_event.is_set():
                    cancelled = True
        except Exception as e:      # 兜底: 单张失败已在 _decode_ok 内消化
            error = f"{type(e).__name__}: {e}"
        finally:
            self.lifecycle["decoded_count"] = len(valid)
            self.lifecycle["failed_count"] = skipped_decode
            if cancelled:
                payload = {"materials": [], "skipped_decode": 0,
                           "cancelled": True, "error": ""}
            else:
                payload = {"materials": valid,
                           "skipped_decode": skipped_decode,
                           "cancelled": False, "error": error}
            self.result = payload
            self.done.emit(payload)
            thread = self.thread_ref
            if thread is not None:
                try:
                    thread.quit()
                except Exception:
                    pass


class _PreviewRenderWorker(QObject):
    """后台渲染导出前关键帧预览（成片同一合成器 + 可选平台叠加层）。

    只读渲染一张关键帧；任何异常/缺失只回传错误信息，绝不阻塞生成/保存。
    """

    done = Signal(object)   # result dict

    def __init__(self, material: dict, renderer, template,
                 overlay: bool, show_safe_zone: bool,
                 cancel_event: threading.Event, request_id: int,
                 layout_plan=None):
        super().__init__()
        self._material = dict(material or {})
        self._renderer = renderer
        self._template = template
        self._overlay = bool(overlay)
        self._show_safe_zone = bool(show_safe_zone)
        self._cancel_event = cancel_event
        self._request_id = int(request_id)
        self._layout_plan = layout_plan
        self.thread_ref: QThread | None = None
        self.result: dict = {}

    @Slot()
    def run(self) -> None:
        result = {"ok": False, "image": None, "error": "",
                  "request_id": self._request_id, "cancelled": False}
        try:
            if self._cancel_event.is_set():
                result["cancelled"] = True
            elif self._renderer is None:
                raise RuntimeError(t("预览渲染器不可用",
                                     "Preview renderer unavailable"))
            elif self._template is None:
                raise RuntimeError(t("安全区模板不可用",
                                     "Safe-zone template unavailable"))
            else:
                img = self._renderer(
                    [dict(self._material)], template=self._template,
                    overlay=self._overlay,
                    show_safe_zone=self._show_safe_zone,
                    layout_plan=self._layout_plan)
                if self._cancel_event.is_set():
                    result["cancelled"] = True
                elif img is None or img.isNull():
                    raise RuntimeError(t("预览图像为空",
                                         "Preview image is empty"))
                else:
                    result["ok"] = True
                    result["image"] = img
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
        self.result = result
        try:
            self.done.emit(result)
        except Exception:
            pass
        thread = self.thread_ref
        if thread is not None:
            try:
                thread.quit()
            except Exception:
                pass


class ShareVideoDialog(QDialog):
    """照片 → 分享视频(素材检查 → 导出前预览 → 生成 → 成片预览 → 保存)。"""

    def __init__(self, lib, win, photo_ids: list[int] | None = None):
        super().__init__(win)
        self.lib = lib
        self.win = win
        self._photo_ids = list(photo_ids or [])
        self._materials: list[dict] = []
        self._skipped = 0
        self._db_skipped = 0
        self._decode_skipped = 0
        self._materials_error = ""

        self._checking = False
        self._check_cancelling = False
        self._check_thread: QThread | None = None
        self._check_worker: _MaterialCheckWorker | None = None
        self._check_cancel_event: threading.Event | None = None
        self._check_lifecycle: dict = {}

        self._encoder = None
        self._encoding = False
        self._cancelling = False
        self._terminal = False
        self._close_after = False

        self._temp_dir: Path | None = None
        self._temp_out: Path | None = None
        self._video_path: Path | None = None
        self._generated_at: datetime | None = None
        self._previewing = False
        self._preview_error_text = ""
        self.last_error = ""

        # 导出前关键帧预览(后台渲染；失败只提示，不阻塞生成/保存)
        self._publish_preview_thread: QThread | None = None
        self._publish_preview_worker: _PreviewRenderWorker | None = None
        self._publish_preview_cancel: threading.Event | None = None
        self._publish_preview_req = 0
        self._publish_preview_error = ""
        self._publish_preview_image = None

        # 共享字幕布局计划(预览与成片消费同一实例) + 安全区模板
        self._caption_layout_plan = None
        self._safe_zone_template = None
        self._layout_plan_error = ""

        self.setWindowTitle(t("生成分享视频", "Generate share video"))
        self.setModal(True)
        self.setMinimumWidth(560)
        self._build_ui()
        self._fit_dialog_to_screen()
        self._check_materials()

    # ---------- UI ----------
    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        mat_card, mc = make_card(t("素材", "Materials"))
        self.material_label = QLabel()
        self.material_label.setObjectName("Hint")
        self.material_label.setWordWrap(True)
        mc.addWidget(self.material_label)
        lay.addWidget(mat_card)

        # 导出前预览(素材检查通过后显示；叠加层/安全区仅为初始参考)
        self.publish_card, pub = make_card(
            t("导出前预览", "Pre-export preview"))
        self.publish_image_label = QLabel(t("正在生成预览…",
                                            "Generating preview…"))
        self.publish_image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.publish_image_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.publish_image_label.setStyleSheet(
            "background:#000;color:#bbb;border-radius:8px;")
        self.publish_display = _AspectFitBox(self.publish_image_label)
        self.publish_display.resized.connect(self._on_publish_display_resized)
        pub.addWidget(self.publish_display, 1)
        pub_opts = QHBoxLayout()
        self.overlay_cb = QCheckBox(t(
            "平台叠加层（初始参考）", "Platform overlay (initial reference)"))
        self.overlay_cb.setChecked(True)
        self.overlay_cb.toggled.connect(self._on_preview_options_changed)
        pub_opts.addWidget(self.overlay_cb)
        self.safe_zone_cb = QCheckBox(t("安全区边界", "Safe-zone guide"))
        self.safe_zone_cb.setChecked(False)
        self.safe_zone_cb.toggled.connect(self._on_preview_options_changed)
        pub_opts.addWidget(self.safe_zone_cb)
        pub_opts.addStretch(1)
        pub.addLayout(pub_opts)
        self.publish_note_label = QLabel(t(
            "叠加层与安全区为初始参考、未经平台验证（非官方规范）；"
            "照片字幕固定显示在左下角平台遮挡区上方，不因鸟类主体移动，"
            "绝不移动或裁切鸟的原始画面。",
            "Overlay and safe zones are an initial reference, "
            "not platform-verified (not an official spec); photo captions "
            "stay fixed at the bottom left above the platform overlay, "
            "never moving or cropping the bird itself."))
        self.publish_note_label.setObjectName("Hint")
        self.publish_note_label.setWordWrap(True)
        pub.addWidget(self.publish_note_label)
        self.publish_error_label = QLabel()
        self.publish_error_label.setObjectName("Hint")
        self.publish_error_label.setWordWrap(True)
        self.publish_error_label.setStyleSheet(
            f"color:{theme.RED};background:transparent;")
        self.publish_error_label.setVisible(False)
        pub.addWidget(self.publish_error_label)

        # 成片预览(生成完成前隐藏)
        self.preview_card, pc = make_card(t("成片预览", "Preview"))
        if QVideoWidget is not None:
            self.video_widget = QVideoWidget(self)
            self.video_widget.setMinimumSize(0, 0)
            self.video_widget.setMaximumSize(QSize(16777215, 16777215))
            self.video_widget.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
            self.video_widget.setAspectRatioMode(
                Qt.AspectRatioMode.KeepAspectRatio)
            self.video_widget.setStyleSheet(
                "background:#000;border-radius:8px;")
        else:
            self.video_widget = QLabel(
                t("预览组件不可用", "Preview component unavailable"))
            self.video_widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.video_widget.setMinimumSize(0, 0)
            self.video_widget.setMaximumSize(QSize(16777215, 16777215))
            self.video_widget.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
            self.video_widget.setStyleSheet(
                "background:#000;color:#fff;border-radius:8px;")
        self.preview_display = _AspectFitBox(self.video_widget)
        pc.addWidget(self.preview_display, 1)
        ctrl = QHBoxLayout()
        self.play_btn = QPushButton(t("▶ 播放", "▶ Play"))
        self.play_btn.setCursor(Qt.PointingHandCursor)
        self.play_btn.clicked.connect(self._toggle_playback)
        ctrl.addWidget(self.play_btn)
        self.replay_btn = QPushButton(t("重新播放", "Replay"))
        self.replay_btn.setCursor(Qt.PointingHandCursor)
        self.replay_btn.clicked.connect(self._replay_video)
        ctrl.addWidget(self.replay_btn)
        ctrl.addStretch(1)
        self.save_btn = QPushButton(t("保存视频…", "Save video…"))
        self.save_btn.setObjectName("Primary")
        self.save_btn.setCursor(Qt.PointingHandCursor)
        self.save_btn.clicked.connect(self._save_video)
        ctrl.addWidget(self.save_btn)
        pc.addLayout(ctrl)

        # 导出前预览 / 成片预览 二选一(QStackedWidget 切换, 不再上下堆叠)
        self.preview_stack = QStackedWidget(self)
        self.preview_stack.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.preview_stack.setMinimumHeight(120)
        self.preview_stack.addWidget(self.publish_card)
        self.preview_stack.addWidget(self.preview_card)
        self.publish_card.setVisible(False)
        self.preview_card.setVisible(False)
        self.preview_stack.setVisible(False)
        lay.addWidget(self.preview_stack, 1)

        # 无合法字幕位置时提示人工调整(不移动/裁切鸟画面)
        self.layout_warning_label = QLabel()
        self.layout_warning_label.setObjectName("Hint")
        self.layout_warning_label.setWordWrap(True)
        self.layout_warning_label.setStyleSheet(
            f"color:{theme.RED};background:transparent;")
        self.layout_warning_label.setVisible(False)
        lay.addWidget(self.layout_warning_label)

        if QMediaPlayer is not None:
            self.player = QMediaPlayer(self)
            self.player.setVideoOutput(self.video_widget)
            self.player.playbackStateChanged.connect(self._on_playback_state)
            self.player.mediaStatusChanged.connect(self._on_media_status)
            self.player.errorOccurred.connect(self._on_player_error)
        else:
            self.player = None

        # 阶段 + 进度 + 取消
        self.stage_label = QLabel(stage_text(STAGE_CHECK))
        self.stage_label.setObjectName("Hint")
        prog_row = QHBoxLayout()
        prog_row.addWidget(self.stage_label)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setFormat("%v / %m")
        self.progress.setVisible(False)
        prog_row.addWidget(self.progress, 1)
        self.cancel_btn = QPushButton(t("取消", "Cancel"))
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.clicked.connect(self._request_cancel)
        self.cancel_btn.setVisible(False)
        prog_row.addWidget(self.cancel_btn)
        lay.addLayout(prog_row)

        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(
            f"color:{theme.RED};background:transparent;")
        self.error_label.setVisible(False)
        lay.addWidget(self.error_label)

        self.status_label = QLabel()
        self.status_label.setObjectName("Hint")
        self.status_label.setWordWrap(True)
        self.status_label.setVisible(False)
        lay.addWidget(self.status_label)

        row = QHBoxLayout()
        self.close_btn = QPushButton(t("关闭", "Close"))
        self.close_btn.setCursor(Qt.PointingHandCursor)
        self.close_btn.clicked.connect(self.reject)
        row.addWidget(self.close_btn)
        row.addStretch(1)
        self.generate_btn = QPushButton(t("生成", "Generate"))
        self.generate_btn.setObjectName("Primary")
        self.generate_btn.setCursor(Qt.PointingHandCursor)
        self.generate_btn.clicked.connect(self._start_generation)
        row.addWidget(self.generate_btn)
        lay.addLayout(row)

    # ---------- 布局自适应 / 预览页切换 ----------
    def _available_screen_rect(self) -> QRect:
        scr = None
        try:
            scr = self.screen()
        except Exception:
            scr = None
        if scr is None:
            try:
                scr = QGuiApplication.primaryScreen()
            except Exception:
                scr = None
        if scr is not None:
            try:
                return scr.availableGeometry()
            except Exception:
                pass
        return QRect(0, 0, 1280, 800)

    def _fit_dialog_to_screen(self):
        """去掉固定 480 约束：预览区高度随屏幕可用高度自适应，底部操作行常驻。

        对话框总高/总宽夹紧在屏幕可用区域内并居中；预览页(9:16)由
        _AspectFitBox 在剩余空间内等比缩放，不滚出、不超屏。
        """
        avail = self._available_screen_rect()
        margin = 20
        frame_extra = 0
        try:
            if self.isVisible():
                frame_extra = max(
                    0, self.frameGeometry().height() - self.geometry().height())
        except Exception:
            frame_extra = 0
        if frame_extra <= 0:
            frame_extra = 38        # 桌面窗口标题栏/边框预留
        max_w = max(320, avail.width() - 2 * margin)
        max_h = max(320, avail.height() - 2 * margin - frame_extra)
        self.setMaximumWidth(max_w)
        self.setMaximumHeight(max_h)
        min_w = min(560, max_w)
        if self.minimumWidth() != min_w:
            self.setMinimumWidth(min_w)
        target_w = min(max(min_w, 560), max_w)
        if self.preview_stack.isVisible():
            # 先量出非预览区高度(标题/选项/说明/状态/底部操作行)，
            # 剩余屏幕高度给预览区；上限 760 避免大屏上过度放大。
            self.preview_stack.setMaximumHeight(16777215)
            self.layout().activate()
            stack_hint = max(0, self.preview_stack.sizeHint().height())
            total_hint = max(0, self.layout().sizeHint().height())
            chrome = max(0, total_hint - stack_hint)
            stack_cap = max(120, min(760, max_h - chrome - 8))
            self.preview_stack.setMaximumHeight(stack_cap)
            target_h = min(max_h, max(360, chrome + stack_cap))
        else:
            self.preview_stack.setMaximumHeight(240)
            target_h = min(max_h, max(360, self.sizeHint().height()))
        self.resize(target_w, target_h)
        self.layout().activate()
        geo = self.geometry()
        cx, cy = avail.center().x(), avail.center().y()
        parent = self.parentWidget()
        if parent is not None and parent.isWindow() and parent.isVisible():
            try:
                pc = parent.frameGeometry().center()
                cx, cy = pc.x(), pc.y()
            except Exception:
                pass
        geo.moveCenter(QPoint(int(cx), int(cy)))
        if geo.left() < avail.left():
            geo.moveLeft(avail.left())
        if geo.top() < avail.top():
            geo.moveTop(avail.top())
        if geo.right() > avail.right():
            geo.moveRight(avail.right())
        if geo.bottom() > avail.bottom():
            geo.moveBottom(avail.bottom())
        self.move(geo.topLeft())

    def showEvent(self, event):
        super().showEvent(event)
        self._fit_dialog_to_screen()
        QTimer.singleShot(0, self._fit_dialog_to_screen)

    def _show_publish_page(self):
        self.preview_stack.setVisible(True)
        self.preview_stack.setCurrentWidget(self.publish_card)
        self.publish_card.setVisible(True)
        self.preview_card.setVisible(False)

    def _show_preview_page(self):
        self.preview_stack.setVisible(True)
        self.preview_stack.setCurrentWidget(self.preview_card)
        self.preview_card.setVisible(True)
        self.publish_card.setVisible(False)

    def _on_publish_display_resized(self, width: int, height: int):
        self._rescale_publish_preview(width, height)

    def _rescale_publish_preview(self, width: int | None = None,
                                 height: int | None = None):
        img = self._publish_preview_image
        if img is None:
            return
        try:
            if img.isNull():
                return
            w = int(width if width is not None
                    else self.publish_image_label.width())
            h = int(height if height is not None
                    else self.publish_image_label.height())
            if w <= 0 or h <= 0:
                return
            scaled = img.scaled(
                w, h, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
            pix = QPixmap.fromImage(scaled)
            if not pix.isNull():
                self.publish_image_label.setPixmap(pix)
        except Exception:
            pass

    def _rebuild_caption_layout_plan(self) -> bool:
        """素材确定后一次性计算共享字幕布局计划(预览与成片共用同一实例)。"""
        self._caption_layout_plan = None
        self._safe_zone_template = None
        self._layout_plan_error = ""
        if not self._materials:
            self._update_layout_warning()
            return False
        if build_caption_layout_plan is None or get_safe_zone_template is None:
            self._layout_plan_error = (
                _PUBLISH_PREVIEW_IMPORT_ERROR
                or t("预览组件不可用", "Preview component unavailable"))
            self._update_layout_warning()
            return False
        try:
            tpl = get_safe_zone_template()
            plan = build_caption_layout_plan(self._materials, template=tpl)
        except Exception as e:
            self._layout_plan_error = f"{type(e).__name__}: {e}"
            self._update_layout_warning()
            return False
        self._safe_zone_template = tpl
        self._caption_layout_plan = plan
        self._update_layout_warning()
        return True

    def _update_layout_warning(self):
        """字幕固定左下角(无主体避让/人工调整), 该提示始终不显示。"""
        self.layout_warning_label.setText("")
        self.layout_warning_label.setVisible(False)

    # ---------- 素材检查 ----------
    def _check_materials(self):
        """打开即查素材(后台逐张解码验证, 不阻塞 GUI)。

        跳过数 = len(photo_ids) - 有效素材数 = 数据库过滤(视频 / RAW) +
        实际解码验证失败(文件不存在 / 无法读取 / 无法解码)。
        """
        self._materials = []
        self._skipped = 0
        self._db_skipped = 0
        self._decode_skipped = 0
        self._materials_error = ""
        self._checking = True
        self._check_cancelling = False
        self._check_thread = None
        self._check_worker = None
        self._check_cancel_event = None
        self._check_lifecycle = {}
        self.generate_btn.setEnabled(False)
        self.error_label.setText("")
        self.error_label.setVisible(False)
        self.status_label.setText("")
        self.status_label.setVisible(False)
        self._set_stage(STAGE_CHECK)
        self.material_label.setText(t("正在检查素材…",
                                      "Checking materials…"))
        self._show_check_activity(0, 0)
        try:
            mats = self.lib.share_video_materials(self._photo_ids)
        except Exception as e:
            self._checking = False
            self._hide_check_activity()
            self._materials_error = str(e)
            self._apply_materials_result()
            return
        candidates = [dict(m or {}) for m in (mats or [])]
        self._db_skipped = max(0, len(self._photo_ids) - len(candidates))
        if not candidates:
            self._checking = False
            self._skipped = self._db_skipped
            self._hide_check_activity()
            self._apply_materials_result()
            return
        self._show_check_activity(0, len(candidates))
        try:
            cancel_event = threading.Event()
            thread = QThread()
            thread.setObjectName("BirdTraceMaterialCheck")
            worker = _MaterialCheckWorker(candidates, cancel_event)
            worker.thread_ref = thread
            self._check_lifecycle = worker.lifecycle
            thread.destroyed.connect(
                lambda *_, _life=worker.lifecycle:
                _life.__setitem__("thread_destroyed_ident",
                                  threading.get_ident()))
            worker.moveToThread(thread)
            thread.started.connect(worker.run,
                                   Qt.ConnectionType.QueuedConnection)
            thread.finished.connect(worker.deleteLater)
            worker.progress.connect(self._on_check_progress,
                                    Qt.ConnectionType.QueuedConnection)
            worker.done.connect(self._on_check_done,
                                Qt.ConnectionType.QueuedConnection)
            self._check_thread = thread
            self._check_worker = worker
            self._check_cancel_event = cancel_event
            thread.start()
        except Exception as e:
            self._checking = False
            self._check_thread = None
            self._check_worker = None
            self._check_cancel_event = None
            self._hide_check_activity()
            self._materials_error = str(e)
            self._apply_materials_result()

    def _show_check_activity(self, done: int, total: int):
        self.progress.setRange(0, max(0, int(total)))
        self.progress.setValue(max(0, min(int(done), max(0, int(total)))))
        self.progress.setVisible(True)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setVisible(True)

    def _hide_check_activity(self):
        self.progress.setVisible(False)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setVisible(False)

    def _cancel_check(self):
        if not self._checking or self._check_cancelling:
            return
        self._check_cancelling = True
        ev = self._check_cancel_event
        if ev is not None:
            ev.set()
        self.cancel_btn.setEnabled(False)
        self._set_stage_text(t("正在取消…", "Cancelling…"))

    def _on_check_progress(self, done: int, total: int):
        if not self._checking or self._check_cancelling:
            return
        try:
            total_i = int(total)
            done_i = int(done)
        except (TypeError, ValueError):
            return
        if total_i <= 0:
            return
        done_i = max(0, min(done_i, total_i))
        self.progress.setRange(0, total_i)
        self.progress.setValue(done_i)

    def _release_check_worker(self):
        """等素材检查线程退出并在正确线程销毁 worker/thread。"""
        thread = self._check_thread
        worker = self._check_worker
        self._check_thread = None
        self._check_cancel_event = None
        stopped = True
        if thread is not None:
            try:
                if thread.isRunning():
                    thread.quit()
                stopped = bool(thread.wait(5000))
            except Exception:
                stopped = False
        if not stopped:
            # 极端兜底(正常解码不会走到): 线程仍在运行时不释放 worker 引用,
            # 避免在主线程销毁仍在 worker 线程使用的对象; 线程结束再销毁。
            self._check_worker = worker
            if thread is not None:
                try:
                    thread.finished.connect(thread.deleteLater)
                except Exception:
                    pass
            return
        # worker 的 C++ 对象已由 thread.finished -> deleteLater 在 worker 线程
        # 销毁; 这里只释放 Python 包装引用, QThread 在主线程 deleteLater。
        self._check_worker = None
        del worker
        if thread is not None:
            try:
                thread.deleteLater()
            except Exception:
                pass

    def _on_check_done(self, result):
        result = dict(result or {}) if isinstance(result, dict) else {}
        was_cancelling = self._check_cancelling
        self._release_check_worker()
        if not self._checking:
            return
        self._checking = False
        self._check_cancelling = False
        self._hide_check_activity()
        cancelled = bool(result.get("cancelled")) or was_cancelling
        if cancelled:
            self._materials = []
            self._skipped = 0
            self._decode_skipped = 0
            self._materials_error = ""
            if self._close_after:
                self._close_after = False
                QDialog.done(self, QDialog.Rejected)
                return
            self.material_label.setText(t("已取消素材检查",
                                          "Material check cancelled"))
            self.generate_btn.setEnabled(False)
            self._set_stage_text(self._stage_cancelled_text())
            self.status_label.setText(t(
                "已取消素材检查，未验证任何照片。",
                "Material check cancelled; no photos were verified."))
            self.status_label.setVisible(True)
            return
        valid = [dict(m or {}) for m in (result.get("materials") or [])]
        self._materials = valid
        try:
            self._decode_skipped = int(result.get("skipped_decode") or 0)
        except (TypeError, ValueError):
            self._decode_skipped = 0
        self._skipped = max(0, len(self._photo_ids) - len(valid))
        self._materials_error = str(result.get("error") or "")
        if self._materials_error:
            self._materials = []
        self._set_stage(STAGE_CHECK)
        self._apply_materials_result()
        if self._close_after:
            self._close_after = False
            QDialog.done(self, QDialog.Rejected)

    def _apply_materials_result(self):
        if self._materials_error:
            e = self._materials_error
            self.material_label.setText(
                t(f"素材检查失败：{e}", f"Material check failed: {e}"))
            self.generate_btn.setEnabled(False)
            self._clear_publish_preview()
            return
        if not self._materials:
            self.material_label.setText(t(
                "没有可用于分享视频的照片",
                "No photos available for the share video"))
            self.generate_btn.setEnabled(False)
            self._clear_publish_preview()
            return
        if self._skipped > 0:
            self.material_label.setText(tn(
                f"已跳过 {self._skipped} 张素材（视频 / RAW / 无法读取），"
                "其余照片已用于生成",
                f"Skipped {self._skipped} item (video / RAW / unreadable); "
                "the rest will be used for the video",
                f"Skipped {self._skipped} items (video / RAW / unreadable); "
                "the rest will be used for the video",
                self._skipped))
        else:
            n = len(self._materials)
            self.material_label.setText(tn(
                f"已选择 {n} 张照片，将用于生成分享视频。",
                f"{n} photo selected for the share video.",
                f"{n} photos selected for the share video.", n))
            # B3/V11(规格 5.12): 实机确认检查全部通过后底部阶段标签残留
            # 「素材检查」空节(stage_label, progress 已隐藏); 通过且跳过 0 张
            # 时改为「素材检查通过：N 张可用」; 有跳过/失败时保持现有文案
            self._set_stage_text(t(
                f"素材检查通过：{n} 张可用",
                f"Material check passed: {n} available"))
        self.generate_btn.setEnabled(True)
        self._show_publish_page()
        self._rebuild_caption_layout_plan()
        self._fit_dialog_to_screen()
        if not self._close_after:
            self._start_publish_preview()

    # ---------- 导出前预览 ----------
    def _on_preview_options_changed(self, *_args):
        """叠加层/安全区开关变化 → 重新异步渲染预览（不阻塞 GUI）。"""
        if self._checking or not self._materials:
            return
        if self.publish_card.isHidden():
            return
        self._start_publish_preview()

    def _clear_publish_preview(self):
        self._stop_publish_preview()
        self.publish_card.setVisible(False)
        self.preview_card.setVisible(False)
        self.preview_stack.setVisible(False)
        self.publish_image_label.clear()
        self._publish_preview_image = None
        self._caption_layout_plan = None
        self._layout_plan_error = ""
        self._publish_preview_error = ""
        self.publish_error_label.setText("")
        self.publish_error_label.setVisible(False)
        self._update_layout_warning()

    def _show_publish_preview_error(self, message: str):
        """导出前预览失败: 只在本区域提示，不影响生成/保存按钮与流程。"""
        self._publish_preview_error = message
        pm = self.publish_image_label.pixmap()
        if pm is None or pm.isNull():
            self.publish_image_label.setText(t(
                "预览不可用（不影响生成/保存）",
                "Preview unavailable (generation/saving is not affected)"))
        self.publish_error_label.setText(message)
        self.publish_error_label.setVisible(True)

    def _release_publish_preview_worker(self, wait_ms: int = 5000):
        thread = self._publish_preview_thread
        worker = self._publish_preview_worker
        self._publish_preview_thread = None
        self._publish_preview_worker = None
        self._publish_preview_cancel = None
        stopped = True
        if thread is not None:
            try:
                if thread.isRunning():
                    thread.quit()
                stopped = bool(thread.wait(int(wait_ms)))
            except Exception:
                stopped = False
        if not stopped:
            # 极端兜底: 线程仍在渲染时不销毁仍在使用的 worker 引用
            self._publish_preview_worker = worker
            if thread is not None:
                try:
                    thread.finished.connect(thread.deleteLater)
                except Exception:
                    pass
            return
        self._publish_preview_worker = None
        del worker
        if thread is not None:
            try:
                thread.deleteLater()
            except Exception:
                pass

    def _stop_publish_preview(self, wait_ms: int = 5000):
        """取消/作废正在进行的导出前预览渲染（结果序号失效）。"""
        self._publish_preview_req += 1
        ev = self._publish_preview_cancel
        if ev is not None:
            try:
                ev.set()
            except Exception:
                pass
        self._release_publish_preview_worker(wait_ms)

    def _start_publish_preview(self):
        if self._checking or not self._materials:
            return
        self._stop_publish_preview()
        self._publish_preview_req += 1
        req_id = self._publish_preview_req
        self._publish_preview_error = ""
        self.publish_error_label.setText("")
        self.publish_error_label.setVisible(False)
        renderer = publish_preview_render
        tpl_getter = get_safe_zone_template
        if renderer is None or tpl_getter is None:
            detail = (_PUBLISH_PREVIEW_IMPORT_ERROR
                      or t("预览组件不可用", "Preview component unavailable"))
            self._show_publish_preview_error(t(
                f"预览生成失败：{detail}（不影响生成/保存）",
                f"Preview failed: {detail} "
                "(generation/saving is not affected)"))
            return
        if self._caption_layout_plan is None or \
                self._safe_zone_template is None:
            if not self._rebuild_caption_layout_plan():
                detail = self._layout_plan_error or _PUBLISH_PREVIEW_IMPORT_ERROR
                self._show_publish_preview_error(t(
                    f"预览生成失败：{detail}（不影响生成/保存）",
                    f"Preview failed: {detail} "
                    "(generation/saving is not affected)"))
                return
        template = self._safe_zone_template
        material = dict(self._materials[0])
        self._publish_preview_image = None
        self.publish_image_label.setText(t("正在生成预览…",
                                            "Generating preview…"))
        try:
            cancel_event = threading.Event()
            thread = QThread()
            thread.setObjectName("BirdTracePublishPreview")
            worker = _PreviewRenderWorker(
                material, renderer, template,
                bool(self.overlay_cb.isChecked()),
                bool(self.safe_zone_cb.isChecked()),
                cancel_event, req_id,
                layout_plan=self._caption_layout_plan)
            worker.thread_ref = thread
            worker.moveToThread(thread)
            thread.started.connect(worker.run,
                                   Qt.ConnectionType.QueuedConnection)
            thread.finished.connect(worker.deleteLater)
            worker.done.connect(self._on_publish_preview_done,
                                Qt.ConnectionType.QueuedConnection)
            self._publish_preview_thread = thread
            self._publish_preview_worker = worker
            self._publish_preview_cancel = cancel_event
            thread.start()
        except Exception as e:
            self._release_publish_preview_worker(3000)
            self._show_publish_preview_error(t(
                f"预览生成失败：{e}（不影响生成/保存）",
                f"Preview failed: {e} "
                "(generation/saving is not affected)"))

    def _on_publish_preview_done(self, result):
        result = dict(result or {}) if isinstance(result, dict) else {}
        if result.get("request_id") != self._publish_preview_req:
            return
        self._release_publish_preview_worker(3000)
        if not self._materials:
            return
        if result.get("cancelled"):
            return
        if not result.get("ok"):
            detail = str(result.get("error")
                         or t("未知错误", "Unknown error"))
            self._show_publish_preview_error(t(
                f"预览生成失败：{detail}（不影响生成/保存）",
                f"Preview failed: {detail} "
                "(generation/saving is not affected)"))
            return
        img = result.get("image")
        try:
            if img is None or img.isNull():
                raise RuntimeError(t("预览图像为空",
                                     "Preview image is empty"))
            self._publish_preview_image = img
            # 等比缩放到当前预览显示区(由屏幕可用高度自适应决定), 不再写死 270x480
            self.publish_display._apply_geometry()
            self._rescale_publish_preview()
            QTimer.singleShot(0, self._rescale_publish_preview)
            self._publish_preview_error = ""
            self.publish_error_label.setText("")
            self.publish_error_label.setVisible(False)
        except Exception as e:
            self._show_publish_preview_error(t(
                f"预览生成失败：{e}（不影响生成/保存）",
                f"Preview failed: {e} "
                "(generation/saving is not affected)"))

    # ---------- 阶段/状态辅助 ----------
    def _set_stage(self, key: str):
        self._stage_key = key
        self.stage_label.setText(stage_text(key))

    def _set_stage_text(self, text: str):
        self.stage_label.setText(text)

    def _format_encoder_error(self, raw: str) -> str:
        """编码器错误 → 用户可读提示(磁盘/权限/H.264 等清晰分类)。"""
        raw = (raw or "").strip() or t("编码失败", "Encoding failed")
        low = raw.lower()
        if ("空间" in raw or "no space" in low or "disk full" in low  # i18n:ok 错误匹配
                or "enospc" in low):
            return t(f"磁盘空间不足：{raw}", f"Not enough disk space: {raw}")
        if ("拒绝" in raw or "只读" in raw or "权限" in raw  # i18n:ok 错误匹配
                or "permission" in low or "denied" in low
                or "read-only" in low or "access denied" in low):
            return t(f"输出目录不可写：{raw}",
                     f"Output folder is not writable: {raw}")
        return t(f"视频编码失败：{raw}", f"Video encoding failed: {raw}")

    # ---------- 生成 ----------
    def _start_generation(self):
        if self._checking or self._encoding or self._previewing:
            return
        if not self._materials:
            self._terminal = True
            self._fail(t("没有可用于分享视频的照片",
                         "No photos available for the share video"))
            return
        if ShareVideoEncoder is None:
            detail = _ENCODER_IMPORT_ERROR
            msg = (t(f"视频编码器不可用：{detail}",
                     f"Video encoder unavailable: {detail}")
                   if detail else
                   t("视频编码器不可用", "Video encoder unavailable"))
            self._terminal = True
            self._fail(msg)
            return

        self._reset_for_generation()
        self._terminal = False
        try:
            temp_dir = Path(tempfile.mkdtemp(
                prefix="birdtrace_share_video_"))
        except OSError as e:
            self._fail(friendly_os_error(
                e, t("无法创建临时输出目录",
                     "Cannot create temporary output folder")))
            return
        self._temp_dir = temp_dir
        self._temp_out = temp_dir / "video.mp4"
        self._encoding = True
        self._cancelling = False

        self.error_label.setText("")
        self.error_label.setVisible(False)
        self.last_error = ""
        self.status_label.setText("")
        self.status_label.setVisible(False)
        self.preview_card.setVisible(False)
        self.generate_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setVisible(True)
        self.progress.setRange(0, 0)
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self._set_stage(STAGE_DECODE)

        try:
            enc = ShareVideoEncoder()
        except Exception as e:
            self._fail(t(f"视频编码器不可用：{e}",
                         f"Video encoder unavailable: {e}"))
            return
        self._encoder = enc
        try:
            enc.progress.connect(self._on_progress)
            enc.finished.connect(self._on_finished)
            enc.cancelled.connect(self._on_cancelled)
            enc.error.connect(self._on_error)
        except Exception as e:
            self._fail(t(f"视频编码器不可用：{e}",
                         f"Video encoder unavailable: {e}"))
            return

        if self._caption_layout_plan is None:
            self._rebuild_caption_layout_plan()
        creator, copyright_text = "", ""
        if outro_credit_from_cp is not None and self.lib is not None:
            try:
                cp = self.lib.copyright_defaults_get() or {}
                credit = outro_credit_from_cp(cp)
                creator = str(credit.get("creator") or "")
                copyright_text = str(credit.get("copyright_text") or "")
            except Exception:
                creator, copyright_text = "", ""
        try:
            started = bool(enc.start(
                [dict(m) for m in self._materials],
                str(self._temp_out), lib=self.lib,
                layout_plan=self._caption_layout_plan,
                safe_zone_template=self._safe_zone_template,
                creator=creator, copyright_text=copyright_text))
        except Exception as e:
            self._on_error(str(e))
            started = False
        if not started and not self._terminal:
            self._on_error(t("编码器启动失败", "Video encoder failed to start"))

    def _reset_for_generation(self):
        """新一轮生成前清掉上次预览/临时文件/错误提示。"""
        self._shutdown_playback()
        self._cleanup_temp()
        self._video_path = None
        self._generated_at = None
        self._previewing = False
        self._preview_error_text = ""
        self._cancelling = False
        self._close_after = False
        if self._materials:
            self._show_publish_page()
        else:
            self.publish_card.setVisible(False)
            self.preview_card.setVisible(False)
            self.preview_stack.setVisible(False)
        self.error_label.setText("")
        self.error_label.setVisible(False)
        self.status_label.setText("")
        self.status_label.setVisible(False)
        self.cancel_btn.setEnabled(True)
        self.generate_btn.setEnabled(True)

    def _release_encoder(self, enc=None):
        enc = enc if enc is not None else self._encoder
        self._encoder = None
        if enc is None:
            return
        for sig, slot in (
                (getattr(enc, "progress", None), self._on_progress),
                (getattr(enc, "finished", None), self._on_finished),
                (getattr(enc, "cancelled", None), self._on_cancelled),
                (getattr(enc, "error", None), self._on_error)):
            if sig is None:
                continue
            try:
                sig.disconnect(slot)
            except Exception:
                pass
        try:
            enc.deleteLater()
        except Exception:
            pass

    def _request_cancel(self):
        if self._checking:
            self._cancel_check()
            return
        if not self._encoding or self._cancelling:
            return
        enc = self._encoder
        if enc is None:
            return
        self._cancelling = True
        self.cancel_btn.setEnabled(False)
        self._set_stage_text(t("正在取消…", "Cancelling…"))
        try:
            enc.cancel()
        except Exception as e:
            self._on_error(str(e))

    @staticmethod
    def _stage_cancelled_text() -> str:
        return t("已取消", "Cancelled")

    # ---------- 编码器信号 ----------
    def _on_progress(self, sent: int, total: int):
        if not self._encoding or self._terminal:
            return
        try:
            total_i = int(total)
        except (TypeError, ValueError):
            return
        if total_i <= 0:
            self.progress.setRange(0, 0)
            return
        try:
            sent_i = int(sent)
        except (TypeError, ValueError):
            sent_i = 0
        sent_i = max(0, min(sent_i, total_i))
        self.progress.setRange(0, total_i)
        self.progress.setValue(sent_i)
        if not self._cancelling:
            self._set_stage(stage_key_for_progress(sent_i, total_i))

    def _on_finished(self, output_path: str):
        if self._terminal:
            return
        self._terminal = True
        self._encoding = False
        self._cancelling = False
        enc = self._encoder
        last_total = 0
        try:
            last_total = int((getattr(enc, "last_result", {}) or {}
                              ).get("total") or 0)
        except (TypeError, ValueError):
            last_total = 0
        self._release_encoder(enc)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setVisible(False)
        self.generate_btn.setEnabled(False)

        if self._close_after:
            self._cleanup_temp()
            self._close_after = False
            QDialog.done(self, QDialog.Rejected)
            return

        path = Path(str(output_path or ""))
        if (not str(output_path or "") or not path.is_file()
                or path.stat().st_size <= 0):
            self._fail(t("生成的视频文件不存在或为空",
                         "The generated video file is missing or empty"))
            return
        self._video_path = path
        self._generated_at = datetime.now()
        total = last_total or max(1, self.progress.maximum())
        self.progress.setRange(0, total)
        self.progress.setValue(total)
        self._set_stage(STAGE_DONE)
        self.error_label.setText("")
        self.error_label.setVisible(False)
        self.generate_btn.setVisible(False)
        self._enter_preview(path)

    def _on_cancelled(self):
        if self._terminal:
            return
        self._terminal = True
        self._encoding = False
        self._cancelling = False
        self._release_encoder()
        self._cleanup_temp()
        self._video_path = None
        self._generated_at = None
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setVisible(False)
        self.progress.setVisible(False)
        if self._close_after:
            self._close_after = False
            QDialog.done(self, QDialog.Rejected)
            return
        self.generate_btn.setVisible(True)
        self.generate_btn.setEnabled(bool(self._materials))
        self.error_label.setText("")
        self.error_label.setVisible(False)
        self._set_stage_text(self._stage_cancelled_text())
        self.status_label.setText(t(
            "已取消生成，临时文件已清理。",
            "Generation cancelled; temporary files were removed."))
        self.status_label.setVisible(True)

    def _on_error(self, message: str):
        if self._terminal:
            return
        self._terminal = True
        self._encoding = False
        self._cancelling = False
        self._fail(self._format_encoder_error(str(message or "")))

    def _fail(self, message: str):
        """统一失败收尾: 清理临时文件/释放编码器/恢复生成并明确提示。"""
        self._encoding = False
        self._cancelling = False
        self._terminal = True
        self._release_encoder()
        self._cleanup_temp()
        self._video_path = None
        self._generated_at = None
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setVisible(False)
        self.progress.setVisible(False)
        self.generate_btn.setVisible(True)
        self.generate_btn.setEnabled(bool(self._materials))
        self._set_stage_text(t("失败", "Failed"))
        self.last_error = message
        self.error_label.setText(message)
        self.error_label.setVisible(True)
        self.status_label.setVisible(False)
        if self._close_after:
            self._close_after = False
            QDialog.done(self, QDialog.Rejected)
            return
        QMessageBox.warning(self, t("生成失败", "Generation failed"), message)

    # ---------- 预览播放 ----------
    def _enter_preview(self, path: Path):
        self._preview_error_text = ""
        # 生成完成: 切换到成片预览页(替换而非追加导出前预览卡)
        self._show_preview_page()
        self._fit_dialog_to_screen()
        QTimer.singleShot(0, self._fit_dialog_to_screen)
        if self.player is None:
            self._previewing = True
            self._show_preview_error(
                t(f"预览播放失败：{_MEDIA_IMPORT_ERROR or '预览组件不可用'}"
                  "（成片仍可保存）",
                  f"Preview playback failed: "
                  f"{_MEDIA_IMPORT_ERROR or 'preview component unavailable'} "
                  "(the video can still be saved)"))
            return
        try:
            self._previewing = False
            self.player.stop()
            self.player.setSource(QUrl())
            self._previewing = True
            self.player.setSource(QUrl.fromLocalFile(str(path)))
            self.player.play()
        except Exception as e:
            self._previewing = True
            self._show_preview_error(t(
                f"预览播放失败：{e}（成片仍可保存）",
                f"Preview playback failed: {e} "
                "(the video can still be saved)"))

    def _shutdown_playback(self):
        self._previewing = False
        if self.player is None:
            return
        try:
            self.player.stop()
        except Exception:
            pass
        try:
            self.player.setSource(QUrl())
        except Exception:
            pass

    def _on_playback_state(self, state):
        if self.player is None or QMediaPlayer is None:
            return
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_btn.setText(t("⏸ 暂停", "⏸ Pause") if playing
                              else t("▶ 播放", "▶ Play"))

    def _on_media_status(self, status):
        if (not self._previewing or self.player is None
                or QMediaPlayer is None):
            return
        if status == QMediaPlayer.MediaStatus.InvalidMedia:
            self._on_player_error(None, t("无法识别视频格式",
                                          "Unsupported video format"))

    def _on_player_error(self, error, error_string=""):
        if not self._previewing:
            return
        detail = (str(error_string or "")).strip()
        if not detail and error is not None:
            detail = str(error).split(".")[-1]
        if not detail:
            detail = t("无法解码视频", "Unable to decode the video")
        self._show_preview_error(t(
            f"预览播放失败：{detail}（成片仍可保存）",
            f"Preview playback failed: {detail} "
            "(the video can still be saved)"))

    def _show_preview_error(self, message: str):
        if message == self._preview_error_text:
            return
        self._preview_error_text = message
        self.last_error = message
        self.error_label.setText(message)
        self.error_label.setVisible(True)
        QMessageBox.warning(self, t("预览播放失败", "Preview playback failed"),
                            message)

    def _toggle_playback(self):
        if self.player is None or self._video_path is None:
            return
        if QMediaPlayer is None:
            return
        try:
            if self.player.playbackState() == \
                    QMediaPlayer.PlaybackState.PlayingState:
                self.player.pause()
                return
            dur = int(self.player.duration())
            pos = int(self.player.position())
            at_end = self.player.mediaStatus() == \
                QMediaPlayer.MediaStatus.EndOfMedia
            if dur > 0 and (pos >= dur or at_end):
                self.player.setPosition(0)
            self.player.play()
        except Exception as e:
            self._show_preview_error(t(
                f"预览播放失败：{e}（成片仍可保存）",
                f"Preview playback failed: {e} "
                "(the video can still be saved)"))

    def _replay_video(self):
        if self.player is None or self._video_path is None:
            return
        try:
            self.player.setPosition(0)
            self.player.play()
        except Exception as e:
            self._show_preview_error(t(
                f"预览播放失败：{e}（成片仍可保存）",
                f"Preview playback failed: {e} "
                "(the video can still be saved)"))

    # ---------- 保存 ----------
    def _suggest_save_path(self) -> Path:
        start = Path(prefs.last_dir(
            self.lib, SAVE_DIR_KEY, Path.home() / "Videos"))
        when = self._generated_at or datetime.now()
        return unique_video_path(start / default_video_filename(when))

    def _save_video(self):
        src = self._video_path
        if src is None or not src.is_file():
            self._show_save_error(t("生成的视频文件不存在，无法保存",
                                    "The generated video is missing and "
                                    "cannot be saved"))
            return
        suggested = self._suggest_save_path()
        try:
            path, _ = QFileDialog.getSaveFileName(
                self, t("保存分享视频", "Save share video"), str(suggested),
                t("MP4 视频 (*.mp4)", "MP4 video (*.mp4)"),
                options=QFileDialog.Option.DontConfirmOverwrite)
        except Exception as e:
            self._show_save_error(friendly_os_error(
                e, t("无法保存视频", "Could not save video")))
            return
        if not path:
            return
        base = ensure_mp4_path(path)
        saved: Path | None = None
        last_exc: Exception | None = None
        for _ in range(1000):
            candidate = unique_video_path(base)
            try:
                copy_video_no_replace(src, candidate)
                saved = candidate
                break
            except FileExistsError as e:
                last_exc = e           # 竞态出现同名: 重新挑下一个编号
                continue
            except OSError as e:
                last_exc = e
                break
        if saved is None:
            if isinstance(last_exc, FileExistsError):
                msg = t("无法找到可用的文件名，请重试",
                        "Could not find an available file name; "
                        "please try again")
            elif isinstance(last_exc, OSError):
                msg = friendly_os_error(
                    last_exc, t("无法保存视频", "Could not save video"))
            else:
                msg = t("无法保存视频", "Could not save video")
            self._show_save_error(msg)
            return
        prefs.set_last_dir(self.lib, SAVE_DIR_KEY, saved)
        self.error_label.setText("")
        self.error_label.setVisible(False)
        self.status_label.setText(t(f"已保存到：{saved}", f"Saved to: {saved}"))
        self.status_label.setVisible(True)
        QMessageBox.information(
            self, t("保存分享视频", "Save share video"),
            t(f"视频已保存到：\n{saved}", f"Video saved to:\n{saved}"))

    def _show_save_error(self, message: str):
        self.last_error = message
        self.error_label.setText(message)
        self.error_label.setVisible(True)
        QMessageBox.warning(self, t("保存失败", "Save failed"), message)

    # ---------- 临时目录清理/关闭 ----------
    def _cleanup_temp(self):
        self._shutdown_playback()
        d = self._temp_dir
        self._temp_dir = None
        self._temp_out = None
        if d is None:
            return
        for attempt in range(6):
            try:
                if not d.exists():
                    return
                shutil.rmtree(d)
                return
            except FileNotFoundError:
                return
            except OSError:
                if attempt >= 5:
                    return
                time.sleep(0.05)

    def _teardown(self):
        self._stop_publish_preview()
        if self._checking:
            self._cancel_check()
            self._release_check_worker()
            self._checking = False
        self._shutdown_playback()
        self._release_encoder()
        self._cleanup_temp()

    def done(self, r):
        """素材检查/编码中点关闭: 先取消, 等后台任务收尾后再真正关闭。"""
        if self._checking:
            self._close_after = True
            self._cancel_check()
            return
        running = self._encoding or (
            self._encoder is not None
            and getattr(self._encoder, "is_running", False))
        if running:
            if self._encoder is None:
                # 极端兜底: 标记在编码但编码器对象已不在→立即清理后关闭
                self._encoding = False
                self._terminal = True
                self._teardown()
                QDialog.done(self, r)
                return
            self._close_after = True
            if not self._cancelling:
                self._request_cancel()
            return
        self._teardown()
        QDialog.done(self, r)
