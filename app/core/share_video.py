# -*- coding: utf-8 -*-
"""分享视频核心合成 + 编码模块（阶段 2，2026-12-19）。

输入 = 数据层阶段1 `lib.share_video_materials(photo_ids)` 返回的素材列表
（每项含 photo_id/path/taken_at/eff_code/cn/en/sci/species_displayable），
以及（可选）`lib.share_video_top_species(materials, limit=3)` 的主要鸟种。
输出 = 1080x1920 / 9:16 / 30fps / H.264 MP4（无音轨）。

画面（严格按冻结规格）：
  · 读图必须走 Pillow: Image.open → ImageOps.exif_transpose → convert("RGB")；
  · 每张照片前景按比例完整显示（不裁主体/不改色/不加滤镜），剩余区域用
    同一照片按 contain 对齐镜像延展 + 高斯模糊做背景填充，边缘羽化衔接；
  · 中心锚点约 2% 缓慢缩放，缓入缓出（smoothstep ease-in-out）；
  · 相邻照片交叉淡化 0.35s（前淡出后淡入 alpha 混合），无黑帧；
  · 照片 1-5 张单张 2.8s、6-12 张 2.2s、13+ 张 1.8s；片头 1.5s（标题 +
    最多 3 个主要鸟种 + 有有效 taken_at 时显示日期范围）；片尾 1.8s
    （assets/brand/logo.png，缺失用 sharecard._draw_bird_logo 矢量鸟兜底）；
  · 照片字幕：有可靠鸟种(species_displayable=True)时显示 cn，有有效
    taken_at 拍摄日期(YYYY-MM-DD)时显示日期，两者都有时以「 · 」连接
    (如「普通翠鸟 · 2026-05-01」)；两者都无则不画字幕；地点第一版完全不显示。

编码（严格复用探针实测通过的线程架构）：
  · 独立 QThread + 工作 QObject：QMediaCaptureSession / QMediaRecorder /
    QVideoFrameInput 全部在 worker 线程内创建、使用、销毁；主线程只调用
    start/cancel、接收 progress/finished/error/cancelled 信号；
  · 开录后等第一个 readyToSendVideoFrame；按 30fps 节拍送帧；sendVideoFrame
    返回 False 时背压重试（超时判失败）；结束先 setVideoFrameInput(None)
    再 rec.stop()；worker 内 0ms 延迟清理（不在 stop 回调里同步销毁）；
  · 先写同目录 `<output>.part.mp4`，成功后 os.rename 原子不覆盖落定；取消/失败
    删除临时文件；取消/就绪/停止/看门狗均有超时兜底；
  · 帧按需生成一帧送一帧释放，模糊背景按当前照片缓存（最多 2 张，用完即弃）。

用法（主线程，需已有 QGuiApplication/QApplication）：
    enc = ShareVideoEncoder(parent)
    enc.progress.connect(...)     # (sent, total)
    enc.finished.connect(...)     # 最终输出路径
    enc.cancelled.connect(...)    # 用户取消，临时文件已删除
    enc.error.connect(...)        # 错误信息
    enc.start_from_library(lib, photo_ids, output_path)   # 直接消费阶段1接口
    # 或已自行查好素材：
    enc.start(materials, output_path, top_species=top)
    enc.cancel()                  # 线程安全请求取消
"""
from __future__ import annotations

import gc
import math
import os
import re
import threading
import time
import traceback
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date as _date
from pathlib import Path

from PySide6.QtCore import (QObject, QRectF, QSize, Qt, QThread, QTimer,
                            QUrl, Signal, Slot)
from PySide6.QtGui import (QBrush, QColor, QFontMetrics, QImage,
                           QLinearGradient, QPainter, QPen)
from PySide6.QtMultimedia import (QMediaCaptureSession, QMediaFormat,
                                  QMediaRecorder, QVideoFrame,
                                  QVideoFrameInput)

from ..paths import assets_dir
from .sharecard import THEMES, _draw_bird_logo, _font

# --------------------------------------------------------------------------
# 规格常量
# --------------------------------------------------------------------------
WIDTH = 1080
HEIGHT = 1920
FPS = 30

INTRO_SECONDS = 1.5
OUTRO_SECONDS = 1.8
TRANSITION_SECONDS = 0.35
ZOOM_FACTOR = 0.02             # 约 2% 缓慢缩放
BG_BLUR_RADIUS = 60.0          # 照片页背景高斯模糊半径(1080x1920 物理 px)
OUTRO_BG_BLUR_RADIUS = 92.0    # 片尾整幅背景再柔化(避免清晰主体/边缘干扰)
BG_FEATHER_PX = 96             # 前景照片上下(或左右)边缘羽化过渡宽度
DEFAULT_TITLE = "鸟影集"  # i18n:ok

PHOTO_SECONDS_SHORT = 2.8      # 1-5 张
PHOTO_SECONDS_MEDIUM = 2.2     # 6-12 张
PHOTO_SECONDS_LONG = 1.8       # 13+ 张

PART_SUFFIX = ".part.mp4"      # 临时文件后缀(保留 .mp4 供 muxer 识别)

FIRST_READY_TIMEOUT_MS = 8000  # 开录后等第一个 readyToSendVideoFrame 超时
STOP_TIMEOUT_MS = 7000         # stop() 后等 StoppedState 超时(取消兜底)
BACKPRESSURE_TIMEOUT_S = 5.0   # sendVideoFrame 连续返回 False 的背压超时
WATCHDOG_TIMEOUT_MS = 20000    # 送帧看门狗(每成功一帧重置)
RETRY_DELAY_MS = 10            # 背压重试间隔

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _clamp01(v: float) -> float:
    return 0.0 if v < 0.0 else (1.0 if v > 1.0 else float(v))


def _round_half_up(x: float) -> int:
    """四舍五入(避免 Python round 的银行家舍入; 1e-9 抵消二进制浮点误差)。"""
    return int(math.floor(x + 0.5 + 1e-9))


def _state_name(v) -> str:
    return str(v).split(".")[-1]


def _unlink_with_error(path: Path, attempts: int = 3) -> tuple[bool, str]:
    """删除文件(尽最大努力, 文件句柄刚释放时短暂重试)。

    返回 (是否已不存在, 最后一次失败原因)。失败不静默, 供调用方记录。
    """
    total = max(1, attempts)
    last_err = ""
    for i in range(total):
        try:
            if not os.path.lexists(str(path)):
                return True, ""
            path.unlink()
            return True, ""
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
            gc.collect()
            if i + 1 < total:
                time.sleep(0.02)
    try:
        if not os.path.lexists(str(path)):
            return True, ""
    except Exception as e:
        last_err = f"{type(e).__name__}: {e}"
    return False, last_err or "文件仍存在"  # i18n:ok


def _safe_unlink(path: Path, attempts: int = 3) -> bool:
    """删除文件(兼容包装); 失败返回 False, 详情见 _unlink_with_error。"""
    ok, _ = _unlink_with_error(path, attempts=attempts)
    return ok


# --------------------------------------------------------------------------
# 时间轴
# --------------------------------------------------------------------------
def photo_duration_for_count(n_photos: int) -> float:
    """单张照片时长: 1-5 张 2.8s; 6-12 张 2.2s; 13+ 张 1.8s。"""
    n = int(n_photos)
    if n <= 0:
        raise ValueError("分享视频至少需要 1 张照片")  # i18n:ok
    if n <= 5:
        return PHOTO_SECONDS_SHORT
    if n <= 12:
        return PHOTO_SECONDS_MEDIUM
    return PHOTO_SECONDS_LONG


@dataclass(frozen=True)
class PhotoSpan:
    """一张照片的可见时间窗(秒): [start, end]; 相邻照片在转场区重叠。"""
    index: int
    start: float
    end: float


@dataclass(frozen=True)
class Timeline:
    n_photos: int
    photo_duration: float
    transition: float
    intro_duration: float
    outro_duration: float
    total_seconds: float
    total_frames: int
    intro_frames: int
    outro_frames: int
    photo_spans: tuple[PhotoSpan, ...]

    @property
    def photos_start(self) -> float:
        return self.intro_duration

    @property
    def photos_end(self) -> float:
        return self.photo_spans[-1].end if self.photo_spans else self.intro_duration

    @property
    def outro_start(self) -> float:
        return self.photos_end

    @property
    def first_photo_frame(self) -> int:
        return self.intro_frames

    @property
    def first_outro_frame(self) -> int:
        return self.total_frames - self.outro_frames

    def frame_time(self, frame_index: int) -> float:
        return frame_index / FPS


@dataclass(frozen=True)
class FramePlan:
    """某一帧的画面计划。

    kind:
      "intro"      片头静帧
      "photo"      单张照片(photo_index, progress 0..1 原始进度)
      "transition" 交叉淡化: prev_index/prev_progress 淡出,
                   photo_index/progress 淡入, alpha=0..1 为后一张占比
      "outro"      片尾静帧
    """
    kind: str
    time: float = 0.0
    photo_index: int = -1
    progress: float = 0.0
    prev_index: int = -1
    prev_progress: float = 0.0
    alpha: float = 0.0


def build_timeline(n_photos: int) -> Timeline:
    """按冻结规格计算时间轴(秒 + 总帧数四舍五入)。

    总时长 = 片头 1.5 + 照片总时长 - 转场重叠 (n-1)*0.35 + 片尾 1.8。
    单张照片无照片间转场(不扣重叠)。
    """
    n = int(n_photos)
    if n <= 0:
        raise ValueError("分享视频至少需要 1 张照片")  # i18n:ok
    dur = photo_duration_for_count(n)
    trans = TRANSITION_SECONDS
    overlap = trans if n > 1 else 0.0
    step = dur - overlap
    spans = []
    for i in range(n):
        s = INTRO_SECONDS + i * step
        spans.append(PhotoSpan(index=i, start=s, end=s + dur))
    photos_end = spans[-1].end
    total_seconds = photos_end + OUTRO_SECONDS
    total_frames = _round_half_up(total_seconds * FPS)
    intro_frames = min(total_frames,
                       int(math.ceil(INTRO_SECONDS * FPS - 1e-9)))
    first_outro = min(total_frames,
                      int(math.ceil(photos_end * FPS - 1e-9)))
    outro_frames = total_frames - first_outro
    return Timeline(n_photos=n, photo_duration=dur, transition=trans,
                    intro_duration=INTRO_SECONDS,
                    outro_duration=OUTRO_SECONDS,
                    total_seconds=total_seconds,
                    total_frames=total_frames,
                    intro_frames=intro_frames,
                    outro_frames=outro_frames,
                    photo_spans=tuple(spans))


def plan_frame(timeline: Timeline, frame_index: int) -> FramePlan:
    """把帧序号映射为画面计划(帧时间戳 t = frame_index / FPS)。"""
    idx = int(frame_index)
    if idx < 0 or idx >= timeline.total_frames:
        raise IndexError(f"帧序号超界: {idx} (总帧数 {timeline.total_frames})")  # i18n:ok
    t = idx / FPS
    eps = 1e-9
    if t < timeline.intro_duration - eps:
        return FramePlan(kind="intro", time=t)
    if t >= timeline.outro_start - eps:
        return FramePlan(kind="outro", time=t)

    spans = timeline.photo_spans
    i = 0
    for k in range(1, len(spans)):
        if spans[k].start <= t + eps:
            i = k
        else:
            break
    span = spans[i]
    if i > 0 and timeline.transition > 0.0:
        dt = t - span.start
        if dt < timeline.transition - eps:
            # 转场区间起点(含 dt==0 的整帧边界)也必须返回 transition:
            # alpha=0 时画面等同上一张; 若退化回 photo 帧, render_frame 的
            # _evict_except 会提前释放上一张底图, 下一帧转场又重复 prepare。
            alpha = _clamp01(dt / timeline.transition)
            prev = spans[i - 1]
            prev_p = _clamp01((t - prev.start) / timeline.photo_duration)
            next_p = _clamp01((t - span.start) / timeline.photo_duration)
            return FramePlan(kind="transition", time=t,
                             photo_index=i, progress=next_p,
                             prev_index=i - 1, prev_progress=prev_p,
                             alpha=alpha)
    p = _clamp01((t - span.start) / timeline.photo_duration)
    return FramePlan(kind="photo", time=t, photo_index=i, progress=p)


def ease_in_out(p: float) -> float:
    """缓入缓出(smoothstep: 两端速度 0, 中点 0.5, 对称)。"""
    x = _clamp01(p)
    return x * x * (3.0 - 2.0 * x)


def zoom_scale(progress: float) -> float:
    """中心缩放倍率: 1.0 → 1.02, 按缓入缓出曲线推进。"""
    return 1.0 + ZOOM_FACTOR * ease_in_out(progress)


# --------------------------------------------------------------------------
# 文字内容（片头/片尾/鸟种）
# --------------------------------------------------------------------------
def _valid_date(s) -> str | None:
    txt = str(s or "").strip()
    if len(txt) < 10:
        return None
    d = txt[:10]
    if not _DATE_RE.match(d):
        return None
    try:
        _date.fromisoformat(d)
    except ValueError:
        return None
    return d


def date_range_text(materials: list[dict]) -> str:
    """素材拍摄日期范围(取 taken_at 的最小/最大日期, YYYY-MM-DD)。

    无任何合法 taken_at 时返回 ""(片头不显示日期行); 最小=最大时显示单日。
    """
    dates = []
    for m in materials or []:
        d = _valid_date(m.get("taken_at"))
        if d is not None:
            dates.append(d)
    if not dates:
        return ""
    lo, hi = min(dates), max(dates)
    return lo if lo == hi else f"{lo} – {hi}"


def top_species_names(top_species: list[dict] | None,
                      limit: int = 3) -> list[str]:
    """从主要鸟种列表取最多 limit 个中文名(跳过空名, 去重保序)。"""
    out: list[str] = []
    for item in list(top_species or [])[:max(0, int(limit))]:
        cn = str((item or {}).get("cn") or "").strip()
        if cn and cn not in out:
            out.append(cn)
    return out


def caption_text(material: dict) -> str:
    """照片字幕: 可靠鸟种名 + 有效拍摄日期(如「普通翠鸟 · 2026-05-01」)。

    · 可靠鸟种: species_displayable=True 且 cn 非空;
    · 有效日期: taken_at 前 10 位为合法 YYYY-MM-DD(与 date_range_text 的
      _valid_date 同口径);
    · 两者都有时以「 · 」连接; 仅其一时只显示该项; 都没有返回 ""(不画字幕)。
    """
    if not material:
        return ""
    species = ""
    if material.get("species_displayable"):
        species = str(material.get("cn") or "").strip()
    day = _valid_date(material.get("taken_at")) or ""
    return " · ".join(x for x in (species, day) if x)


def intro_content(materials: list[dict], top_species: list[dict] | None = None,
                  title: str | None = None) -> dict:
    """片头展示内容(纯数据, 便于验证与复用): 标题/最多3鸟种/日期范围。"""
    return {
        "title": str(title or DEFAULT_TITLE),
        "species": top_species_names(top_species, 3),
        "date_range": date_range_text(materials),
    }


# --------------------------------------------------------------------------
# 读图 + 合成
# --------------------------------------------------------------------------
def load_photo_rgb(path: str | Path):
    """严格按规格读图: Image.open → exif_transpose → convert("RGB")。

    返回 PIL Image(RGB, 已转正); 失败抛出原始异常。
    """
    from PIL import Image, ImageOps
    with Image.open(str(path)) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        return im


def _pil_to_qimage(im) -> QImage:
    """PIL RGB Image → 独立 QImage(RGB888, 深拷贝)。"""
    from PIL import Image
    if im.mode != "RGB":
        im = im.convert("RGB")
    w, h = im.size
    raw = im.tobytes()
    return QImage(raw, w, h, w * 3, QImage.Format.Format_RGB888).copy()


def _contain_geometry(iw: int, ih: int) -> tuple[int, int, int, int]:
    """contain 完整显示矩形的 (x, y, fw, fh): 至少一轴贴满画布。"""
    if iw <= 0 or ih <= 0:
        raise ValueError(f"无效图片尺寸: {iw}x{ih}")  # i18n:ok
    scale_w = WIDTH / float(iw)
    scale_h = HEIGHT / float(ih)
    if scale_w <= scale_h:
        fw = WIDTH
        fh = min(HEIGHT, max(1, int(round(ih * scale_w))))
    else:
        fh = HEIGHT
        fw = min(WIDTH, max(1, int(round(iw * scale_h))))
    return (WIDTH - fw) // 2, (HEIGHT - fh) // 2, fw, fh


def _alpha_ramp(length: int, horizontal: bool):
    """smoothstep 透明度坡道 (0→255, L 模式): 水平=宽 x 1, 垂直=1 x 高。"""
    from PIL import Image
    n = max(1, int(length))
    vals = bytearray(n)
    for i in range(n):
        t = (i + 0.5) / float(n)
        vals[i] = int(round(255.0 * (t * t * (3.0 - 2.0 * t))))
    raw = bytes(vals)
    return Image.frombytes("L", (n, 1) if horizontal else (1, n), raw)


def _mirror_extend_vertical(fg, top: int, bottom: int):
    """用同一张前景上下镜像延展画布(边界像素连续, 供背景模糊)。"""
    from PIL import Image
    fw, fh = fg.size
    out = Image.new("RGB", (fw, top + fh + bottom))
    out.paste(fg, (0, top))
    y = top
    flip = True
    while y > 0:
        h = min(y, fh)
        if flip:
            strip = fg.crop((0, 0, fw, h)).transpose(
                Image.Transpose.FLIP_TOP_BOTTOM)
        else:
            strip = fg.crop((0, fh - h, fw, fh))
        y -= h
        out.paste(strip, (0, y))
        flip = not flip
    y = top + fh
    flip = True
    while y < out.height:
        h = min(out.height - y, fh)
        if flip:
            strip = fg.crop((0, fh - h, fw, fh)).transpose(
                Image.Transpose.FLIP_TOP_BOTTOM)
        else:
            strip = fg.crop((0, 0, fw, h))
        out.paste(strip, (0, y))
        y += h
        flip = not flip
    return out


def _mirror_extend_horizontal(fg, left: int, right: int):
    """用同一张前景左右镜像延展画布(超窄竖图两侧留白用)。"""
    from PIL import Image
    fw, fh = fg.size
    out = Image.new("RGB", (left + fw + right, fh))
    out.paste(fg, (left, 0))
    x = left
    flip = True
    while x > 0:
        w = min(x, fw)
        if flip:
            strip = fg.crop((0, 0, w, fh)).transpose(
                Image.Transpose.FLIP_LEFT_RIGHT)
        else:
            strip = fg.crop((fw - w, 0, fw, fh))
        x -= w
        out.paste(strip, (x, 0))
        flip = not flip
    x = left + fw
    flip = True
    while x < out.width:
        w = min(out.width - x, fw)
        if flip:
            strip = fg.crop((fw - w, 0, fw, fh)).transpose(
                Image.Transpose.FLIP_LEFT_RIGHT)
        else:
            strip = fg.crop((0, 0, w, fh))
        out.paste(strip, (x, 0))
        x += w
        flip = not flip
    return out


def _foreground_feather_mask(fw: int, fh: int, x: int, y: int):
    """前景贴图边缘羽化遮罩: 仅在有留白的方向做 smoothstep 过渡。

    内部保持 255(原色/细节零改动), 贴边收为 0 融入同图镜像模糊背景,
    消除 contain 矩形硬边; 不对照片做裁切或调色。
    """
    from PIL import Image
    mask = Image.new("L", (fw, fh), 255)
    top = max(0, y)
    bottom = max(0, HEIGHT - (y + fh))
    left = max(0, x)
    right = max(0, WIDTH - (x + fw))
    if not (top or bottom or left or right):
        return mask
    if top or bottom:
        t = min(BG_FEATHER_PX, max(1, fh // 2))
        if top:
            ramp = _alpha_ramp(t, horizontal=False).resize(
                (fw, t), Image.Resampling.NEAREST)
            mask.paste(ramp, (0, 0))
        if bottom:
            ramp = _alpha_ramp(t, horizontal=False).transpose(
                Image.Transpose.FLIP_TOP_BOTTOM).resize(
                (fw, t), Image.Resampling.NEAREST)
            mask.paste(ramp, (0, fh - t))
    if left or right:
        w = min(BG_FEATHER_PX, max(1, fw // 2))
        if left:
            ramp = _alpha_ramp(w, horizontal=True).resize(
                (w, fh), Image.Resampling.NEAREST)
            mask.paste(ramp, (0, 0))
        if right:
            ramp = _alpha_ramp(w, horizontal=True).transpose(
                Image.Transpose.FLIP_LEFT_RIGHT).resize(
                (w, fh), Image.Resampling.NEAREST)
            mask.paste(ramp, (fw - w, 0))
    return mask


def _prepare_base_image_layers(
        path: str | Path, *, soft: bool = False
) -> tuple[QImage, tuple[int, int, int, int]]:
    """生成照片底图 + contain 矩形 (x, y, fw, fh)。

    修复 V2 水平分界根因:
    · V2 背景按 cover 放大并中心裁切, 与 contain 前景不是同一缩放/同一
      源坐标区域; 在 contain 上下边缘处, 模糊背景显示的是照片中部,
      前景却从照片顶部开始, 颜色/亮度天然错位, 再叠硬边 paste → 分界。
    · V3 背景改为同一 contain 前景的镜像延展 + 高斯模糊, 边界像素连续;
      前景仅在贴边 96px 做 smoothstep 羽化过渡, 内部 255 保持原色。
    · soft=True 返回整幅镜像延展背景的强化模糊版(片尾用, 无清晰矩形)。
    """
    from PIL import Image, ImageFilter
    im = load_photo_rgb(path)
    iw, ih = im.size
    if iw <= 0 or ih <= 0:
        raise ValueError(f"无效图片尺寸: {path} ({iw}x{ih})")  # i18n:ok

    x, y, fw, fh = _contain_geometry(iw, ih)
    fg = im.resize((fw, fh), Image.LANCZOS)
    canvas = fg
    if fh < HEIGHT:
        canvas = _mirror_extend_vertical(canvas, y, HEIGHT - y - fh)
    if canvas.width < WIDTH:
        canvas = _mirror_extend_horizontal(canvas, x, WIDTH - x - fw)
    radius = OUTRO_BG_BLUR_RADIUS if soft else BG_BLUR_RADIUS
    bg = canvas.filter(ImageFilter.GaussianBlur(radius))
    if not soft:
        bg.paste(fg, (x, y), _foreground_feather_mask(fw, fh, x, y))
    return _pil_to_qimage(bg), (x, y, fw, fh)


def _prepare_base_image(path: str | Path, *, soft: bool = False) -> QImage:
    """生成一张照片的静态底图(1080x1920)。

    照片页/片头: contain 完整前景 + 镜像延展模糊背景(边缘羽化衔接);
    片尾(soft=True): 整幅镜像延展背景强化模糊(更柔和低调)。
    """
    return _prepare_base_image_layers(path, soft=soft)[0]


def _draw_photo_zoom(p: QPainter, base: QImage, scale: float) -> None:
    """把底图以画面中心为锚点缩放绘制到 p 的 1080x1920 画布。"""
    if scale <= 1.0 + 1e-12:
        p.drawImage(0, 0, base)
        return
    sw = WIDTH / scale
    sh = HEIGHT / scale
    sx = (WIDTH - sw) / 2.0
    sy = (HEIGHT - sh) / 2.0
    p.drawImage(QRectF(0, 0, WIDTH, HEIGHT), base, QRectF(sx, sy, sw, sh))


def _blend_images(prev_img: QImage, next_img: QImage, alpha: float) -> QImage:
    """交叉淡化: out = prev*(1-alpha) + next*alpha (两帧均不透明)。"""
    a = _clamp01(alpha)
    if a <= 0.0:
        return prev_img
    if a >= 1.0:
        return next_img
    out = QImage(WIDTH, HEIGHT, QImage.Format.Format_RGB888)
    out.fill(QColor(0, 0, 0))
    p = QPainter(out)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
    p.drawImage(0, 0, prev_img)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    p.setOpacity(a)
    p.drawImage(0, 0, next_img)
    p.end()
    return out


# --------------------------------------------------------------------------
# 照片/遮罩上的轻量文字排版（片头/照片页/片尾统一视觉语言）
# --------------------------------------------------------------------------
def _on_photo_text_color(theme_name: str, theme: dict) -> QColor:
    """半透明深色遮罩上的主文字色: 复用主题浅色(pill_fg/title)。"""
    return QColor(theme["title"] if theme_name == "dark"
                  else theme["pill_fg"])


def _split_caption(text: str) -> tuple[str, str]:
    """把 caption_text() 的输出拆成 (鸟种名, 日期) 供分级排版。

    仅解析不改变数据口径: 日期必须匹配 _valid_date/YYYY-MM-DD,
    其余整串作为鸟种名; 两者都没有返回 ("", "")。
    """
    txt = str(text or "").strip()
    if not txt:
        return "", ""
    if " · " in txt:
        left, right = txt.rsplit(" · ", 1)
        if _DATE_RE.match(right) and _valid_date(right) is not None:
            return left, right
        return txt, ""
    if _DATE_RE.match(txt) and _valid_date(txt) is not None:
        return "", txt
    return txt, ""


def _fit_font_size(text: str, base: int, min_size: int, weight: int,
                   max_width: float) -> int:
    """单行文字自适应字号: 从 base 向下 2px 试到 min_size（不放大）。"""
    size = int(base)
    floor = max(1, min(int(min_size), size))
    while size > floor:
        if QFontMetrics(_font(size, weight)).horizontalAdvance(text) \
                <= max_width:
            break
        size -= 2
    return size


def _tone_color(base: QColor, amount: float) -> QColor:
    """把浅色主文字向深墨色压低 amount (0..1), 返回不透明次级文字色。"""
    t = _clamp01(amount)
    ink = (22, 22, 18)
    return QColor(
        int(round(base.red() * (1.0 - t) + ink[0] * t)),
        int(round(base.green() * (1.0 - t) + ink[1] * t)),
        int(round(base.blue() * (1.0 - t) + ink[2] * t)),
    )


def _draw_text_flat(p: QPainter, rect: QRectF, flags, text: str,
                    color: QColor) -> None:
    """无阴影平面文字(片头主视觉/片尾品牌字): 干净、不厚重。"""
    p.setPen(color)
    p.drawText(rect, flags, text)


def _draw_text_shadowed(p: QPainter, rect: QRectF, flags, text: str,
                        color: QColor, shadow_alpha: int = 120,
                        offset: tuple[float, float] = (2.0, 3.0)) -> None:
    """轻量文字阴影 + 本体(仅照片页小字用, 提升亮/暗背景可读性)。"""
    p.setPen(QColor(0, 0, 0, int(shadow_alpha)))
    p.drawText(rect.translated(offset[0], offset[1]), flags, text)
    p.setPen(color)
    p.drawText(rect, flags, text)


class FrameComposer:
    """按帧合成分享视频画面(纯合成, 不涉及编码/线程)。

    · materials: lib.share_video_materials 的行(dict)列表;
    · top_species: lib.share_video_top_species 的行(dict)列表(可为 None/[]);
    · theme: "light"(默认, 米白底) / "dark"(深底), 品牌色沿用 sharecard.THEMES;
    · logo_path: 仅测试/覆盖用; None 时用 assets/brand/logo.png, 缺失走矢量鸟。
    """

    def __init__(self, materials: list[dict],
                 top_species: list[dict] | None = None,
                 title: str | None = DEFAULT_TITLE,
                 theme: str = "light",
                 logo_path: str | Path | None = None):
        mats = [dict(m or {}) for m in (materials or [])]
        if not mats:
            raise ValueError("分享视频至少需要 1 张照片素材")  # i18n:ok
        self.materials: list[dict] = mats
        self.top_species: list[dict] = [dict(s or {}) for s in (top_species or [])]
        self.title = str(title or DEFAULT_TITLE)
        self.theme_name = theme if theme in THEMES else "light"
        self.theme = THEMES[self.theme_name]
        self.logo_path = logo_path
        self.timeline = build_timeline(len(self.materials))

        self._cache: "OrderedDict[int, QImage]" = OrderedDict()
        self._rects: dict[int, tuple[int, int, int, int]] = {}
        self._intro_img: QImage | None = None
        self._outro_img: QImage | None = None
        self._logo: QImage | None = None
        self._logo_loaded = False

    # ---- 生命周期/缓存 ----
    def close(self) -> None:
        """释放全部缓存(模糊底图/片头片尾帧/logo)。"""
        self._cache.clear()
        self._rects.clear()
        self._intro_img = None
        self._outro_img = None
        self._logo = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def _evict_except(self, keep: set[int]) -> None:
        for k in list(self._cache.keys()):
            if k not in keep:
                del self._cache[k]
                self._rects.pop(k, None)

    def _base_for(self, photo_index: int) -> QImage:
        idx = int(photo_index)
        if idx < 0 or idx >= len(self.materials):
            raise IndexError(f"照片序号超界: {idx}")  # i18n:ok
        if idx in self._cache:
            self._cache.move_to_end(idx)
            return self._cache[idx]
        m = self.materials[idx]
        path = str(m.get("path") or "")
        if not path or not Path(path).is_file():
            raise FileNotFoundError(f"照片文件不存在: {path or '(空路径)'}")  # i18n:ok
        base, rect = _prepare_base_image_layers(path)
        self._cache[idx] = base
        self._rects[idx] = rect
        while len(self._cache) > 2:      # 最多缓存 2 张(当前/转场邻接)
            old_key, _ = self._cache.popitem(last=False)
            self._rects.pop(old_key, None)
        return base

    # ---- 单帧元素 ----
    def _draw_caption(self, p: QPainter, text: str,
                      photo_rect: tuple[int, int, int, int] | None = None
                      ) -> None:
        """照片页轻量信息排版: 构图感知的软渐变 + 左下两级轻文字。

        · 鸟种 48px(600)、日期 30px(400) 低对比次级色, 橄榄细竖条呼应品牌;
        · 位置不再固定贴底: 信息块在照片下留白带内垂直居中; 满幅/超窄图
          留白不足时回落到底部安全区(统一规则, 随构图微调);
        · 深色渐变锚定在信息块周围并平滑收边, 仅作用于下部, 保留原色;
        · 数据仍来自 caption_text(): species 与 date 都为空时不画。
        """
        species, day = _split_caption(text)
        if not species and not day:
            return

        cream = _on_photo_text_color(self.theme_name, self.theme)
        date_color = _tone_color(cream, 0.18)
        accent = QColor(self.theme["pinyin"])
        margin_x = 84.0
        accent_w = 6.0
        text_x = margin_x + accent_w + 22.0
        max_w = float(WIDTH) - text_x - margin_x
        sp_h = 66.0
        date_h = 44.0
        gap = 4.0
        block_h = 0.0
        if species:
            block_h += sp_h
        if day:
            block_h += date_h
        if species and day:
            block_h += gap

        # 统一构图规则: 照片下方留白足够时, 信息块居中于留白带;
        # 否则(满幅/近满幅图)回落到底部安全区。
        fg_bottom = float(HEIGHT)
        if photo_rect is not None:
            fg_bottom = float(photo_rect[1] + photo_rect[3])
        band_h = float(HEIGHT) - fg_bottom
        if band_h >= block_h + 48.0:
            block_top = fg_bottom + (band_h - block_h) / 2.0
        else:
            block_top = float(HEIGHT) - 86.0 - block_h
        block_top = max(0.0, block_top)

        # 深色渐变锚定在信息块附近: 0 → 文字顶部柔和起雾 → 底部收暗;
        # 不再用整条固定高度的字幕条遮罩。
        grad_top = max(0.0, block_top - 280.0)
        grad_span = max(1.0, float(HEIGHT) - grad_top)
        t_top = _clamp01((block_top - grad_top) / grad_span)
        t_bot = min(0.999, max(t_top + 0.01,
                               (block_top + block_h - grad_top) / grad_span))
        grad = QLinearGradient(0.0, grad_top, 0.0, float(HEIGHT))
        grad.setColorAt(0.0, QColor(14, 14, 11, 0))
        grad.setColorAt(t_top, QColor(14, 14, 11, 94))
        grad.setColorAt(t_bot, QColor(14, 14, 11, 150))
        grad.setColorAt(1.0, QColor(14, 14, 11, 176))
        p.fillRect(QRectF(0.0, grad_top, float(WIDTH), float(HEIGHT) - grad_top),
                   QBrush(grad))

        y_cursor = block_top
        species_rect: QRectF | None = None
        date_rect: QRectF | None = None
        if species:
            species_rect = QRectF(text_x, y_cursor, max_w, sp_h)
            y_cursor += sp_h + (gap if day else 0.0)
        if day:
            date_rect = QRectF(text_x, y_cursor, max_w, date_h)

        # 橄榄竖向饰条(与片头饰条/片尾收尾线同一品牌语言, 更细更轻)
        if species_rect is not None and date_rect is not None:
            bar_top = species_rect.top() + 8.0
            bar_bottom = date_rect.bottom() - 8.0
        elif species_rect is not None:
            bar_top = species_rect.top() + 10.0
            bar_bottom = species_rect.bottom() - 10.0
        else:
            bar_top = date_rect.top() + 6.0
            bar_bottom = date_rect.bottom() - 6.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawRoundedRect(QRectF(margin_x, bar_top, accent_w,
                                 max(4.0, bar_bottom - bar_top)),
                          accent_w / 2.0, accent_w / 2.0)

        if species_rect is not None:
            p.setFont(_font(48, 600))
            fm = p.fontMetrics()
            disp = species
            if fm.horizontalAdvance(disp) > max_w:
                disp = fm.elidedText(
                    disp, Qt.TextElideMode.ElideRight, int(max_w))
            _draw_text_shadowed(
                p, species_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                disp, cream, shadow_alpha=55, offset=(1.5, 2.0))
        if date_rect is not None:
            p.setFont(_font(30, 400))
            fm = p.fontMetrics()
            disp = day
            if fm.horizontalAdvance(disp) > max_w:
                disp = fm.elidedText(
                    disp, Qt.TextElideMode.ElideRight, int(max_w))
            _draw_text_shadowed(
                p, date_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                disp, date_color, shadow_alpha=45, offset=(1.0, 1.5))

    def render_photo(self, photo_index: int, progress: float) -> QImage:
        """渲染一张照片在给定原始进度(0..1)下的整帧(1080x1920)。

        缩放以画面中心为锚点(1.0→1.02, ease-in-out); 字幕画在缩放之后
        (不随缩放变形/裁切), 内容为可靠鸟种名 + 有效拍摄日期, 都没有时不画。
        """
        idx = int(photo_index)
        if idx < 0 or idx >= len(self.materials):
            raise IndexError(f"照片序号超界: {idx}")  # i18n:ok
        base = self._base_for(idx)
        scale = zoom_scale(progress)
        out = QImage(WIDTH, HEIGHT, QImage.Format.Format_RGB888)
        out.fill(QColor(self.theme["bg"]))
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        _draw_photo_zoom(p, base, scale)
        cap = caption_text(self.materials[idx])
        if cap:
            self._draw_caption(p, cap, self._rects.get(idx))
        p.end()
        return out

    # ---- 片头 ----
    def _render_intro_new(self) -> QImage:
        """作品集封面式片头: 第一张照片底图 + 柔和遮罩 + 平面分级文字。

        阅读顺序 标题 > 鸟种(最多3个) > 日期范围; 标题用干净无阴影的
        平面字(138px/700), 鸟种 44px/500、日期 30px/400 并以逐级降调色
        拉开层级; 不使用厚重投影/海报式大字。
        """
        tc = self.theme
        content = intro_content(self.materials, self.top_species, self.title)
        title = content["title"]
        species = content["species"]
        date_txt = content["date_range"]

        # 封面 = 第一张照片(完整显示 + 模糊背景, 不裁切/不改原色)
        first_path = str(self.materials[0].get("path") or "")
        if not first_path or not Path(first_path).is_file():
            raise FileNotFoundError(
                f"照片文件不存在: {first_path or '(空路径)'}")  # i18n:ok
        base = _prepare_base_image(first_path)
        img = QImage(WIDTH, HEIGHT, QImage.Format.Format_RGB888)
        img.fill(QColor(tc["bg"]))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.drawImage(0, 0, base)

        # 柔和深色遮罩: 全幅轻压 + 底部平滑渐强(为平面字提供足够底色)
        p.fillRect(QRectF(0, 0, WIDTH, HEIGHT), QColor(16, 16, 13, 66))
        grad_top = HEIGHT * 0.42
        grad = QLinearGradient(0.0, grad_top, 0.0, float(HEIGHT))
        grad.setColorAt(0.0, QColor(16, 16, 13, 0))
        grad.setColorAt(0.42, QColor(16, 16, 13, 70))
        grad.setColorAt(0.66, QColor(16, 16, 13, 110))
        grad.setColorAt(1.0, QColor(16, 16, 13, 205))
        p.fillRect(QRectF(0, grad_top, WIDTH, HEIGHT - grad_top),
                   QBrush(grad))

        cream = _on_photo_text_color(self.theme_name, tc)
        species_color = _tone_color(cream, 0.12)
        date_color = _tone_color(cream, 0.26)
        accent = QColor(tc["pinyin"])
        margin_x = 84.0
        max_w = float(WIDTH) - margin_x * 2.0

        # 橄榄短饰条(统一品牌语言, 比 V2 更细)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawRoundedRect(QRectF(margin_x, 1228.0, 84.0, 7.0), 3.5, 3.5)

        # 主标题(平面无阴影; 保持醒目的大字号但收掉厚重立体感)
        title_size = _fit_font_size(title, 138, 96, 700, max_w)
        p.setFont(_font(title_size, 700))
        fm = p.fontMetrics()
        title_disp = title
        if fm.horizontalAdvance(title_disp) > max_w:
            title_disp = fm.elidedText(
                title_disp, Qt.TextElideMode.ElideRight, int(max_w))
        _draw_text_flat(
            p, QRectF(margin_x, 1258.0, max_w, 178.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title_disp, cream)

        # 次级: 最多 3 个主要鸟种(一行, " · " 分隔; 字号/字重/色阶均低于标题)
        y = 1452.0
        species_line = " · ".join(species[:3]) if species else ""
        if species_line:
            sp_size = _fit_font_size(species_line, 44, 30, 500, max_w)
            p.setFont(_font(sp_size, 500))
            fm = p.fontMetrics()
            sp_disp = species_line
            if fm.horizontalAdvance(sp_disp) > max_w:
                sp_disp = fm.elidedText(
                    sp_disp, Qt.TextElideMode.ElideRight, int(max_w))
            _draw_text_flat(
                p, QRectF(margin_x, y, max_w, 64.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                sp_disp, species_color)
            y += 70.0

        # 三级: 拍摄日期范围(有合法日期才显示; 更小更轻更退后)
        if date_txt:
            p.setFont(_font(30, 400))
            fm = p.fontMetrics()
            date_disp = date_txt
            if fm.horizontalAdvance(date_disp) > max_w:
                date_disp = fm.elidedText(
                    date_disp, Qt.TextElideMode.ElideRight, int(max_w))
            _draw_text_flat(
                p, QRectF(margin_x, y, max_w, 46.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                date_disp, date_color)

        p.end()
        return img

    def render_intro(self) -> QImage:
        if self._intro_img is None:
            self._intro_img = self._render_intro_new()
        return self._intro_img

    # ---- 片尾 ----
    def _load_logo_image(self) -> QImage:
        if self._logo_loaded:
            return self._logo if self._logo is not None else QImage()
        self._logo_loaded = True
        path = None
        if self.logo_path is not None:
            path = Path(self.logo_path) if str(self.logo_path) else None
        else:
            path = assets_dir() / "brand" / "logo.png"
        if path is not None and path.is_file():
            im = QImage(str(path))
            self._logo = im if not im.isNull() else None
        return self._logo if self._logo is not None else QImage()

    def _render_outro_new(self) -> QImage:
        """片尾: 最后一张照片的柔焦暗化背景 + 整体上移的品牌组合。

        · 背景用 soft=True 的整幅强化模糊 + 更深暗化, 消除清晰矩形与
          鸟类主体细节干扰;
        · logo(原尺寸 260px, 不放大) + BirdTrace + 收尾线作为一组垂直
          排布, 整体放在上三分之一(组内间距收紧, 平面无阴影), 避开
          背景照片中央鸟类主体。
        """
        tc = self.theme
        last_path = str(self.materials[-1].get("path") or "")
        if not last_path or not Path(last_path).is_file():
            raise FileNotFoundError(
                f"照片文件不存在: {last_path or '(空路径)'}")  # i18n:ok
        base = _prepare_base_image(last_path, soft=True)
        img = QImage(WIDTH, HEIGHT, QImage.Format.Format_RGB888)
        img.fill(QColor(tc["bg"]))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.drawImage(0, 0, base)

        # 暗化遮罩: 比 V2 更沉静, 压低背景细节; 保留照片色调/层次
        p.fillRect(QRectF(0, 0, WIDTH, HEIGHT), QColor(18, 18, 14, 160))
        grad = QLinearGradient(0.0, 0.0, 0.0, float(HEIGHT))
        grad.setColorAt(0.0, QColor(18, 18, 14, 28))
        grad.setColorAt(0.5, QColor(18, 18, 14, 42))
        grad.setColorAt(1.0, QColor(18, 18, 14, 70))
        p.fillRect(QRectF(0, 0, WIDTH, HEIGHT), QBrush(grad))

        cx = WIDTH / 2.0
        cream = _on_photo_text_color(self.theme_name, tc)
        accent = QColor(tc["pinyin"])

        # 品牌整体组合: logo(原尺寸) → 品牌名 → 收尾线, 位于上三分之一
        lockup_top = 410.0
        logo_h = 260.0
        gap_logo_name = 28.0
        brand_h = 142.0
        brand_top = lockup_top + logo_h + gap_logo_name
        line_y = brand_top + brand_h + 26.0

        logo = self._load_logo_image()
        if not logo.isNull():
            target_h = int(logo_h)
            target_w = max(1, int(round(
                logo.width() * target_h / max(1, logo.height()))))
            scaled = logo.scaled(target_w, target_h,
                                 Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
            lx = int((WIDTH - scaled.width()) / 2)
            p.drawImage(lx, int(lockup_top), scaled)
        else:
            # 复用 sharecard 矢量鸟兜底(蓝背橙腹/橄榄枝), 与 PNG 同槽位
            s = logo_h
            bottom_y = lockup_top + 0.92 * s
            right_x = cx + 0.53 * s
            _draw_bird_logo(p, right_x, bottom_y, s)

        # BirdTrace 品牌名: 平面字, 与 logo 视觉成组(不放大/不加口号)
        p.setFont(_font(108, 700))
        _draw_text_flat(
            p, QRectF(0, brand_top, WIDTH, brand_h),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            "BirdTrace", cream)

        # 橄榄短横线(品牌色收尾, 与组合整体对齐)
        p.setPen(QPen(accent, 6,
                      Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(int(cx - 66), int(line_y), int(cx + 66), int(line_y))
        p.end()
        return img

    def render_outro(self) -> QImage:
        if self._outro_img is None:
            self._outro_img = self._render_outro_new()
        return self._outro_img

    # ---- 整帧 ----
    def render_frame(self, frame_index: int) -> QImage:
        """按帧序号合成整帧(解析时间轴/转场; 自动释放不再使用的底图)。"""
        plan = plan_frame(self.timeline, frame_index)
        if plan.kind == "intro":
            self._evict_except(set())
            return self.render_intro()
        if plan.kind == "outro":
            self._evict_except(set())
            return self.render_outro()
        if plan.kind == "photo":
            img = self.render_photo(plan.photo_index, plan.progress)
            self._evict_except({plan.photo_index})
            return img
        # transition
        prev_img = self.render_photo(plan.prev_index, plan.prev_progress)
        next_img = self.render_photo(plan.photo_index, plan.progress)
        out = _blend_images(prev_img, next_img, plan.alpha)
        # 转场期间保留两张; 转场结束后由后续帧释放
        self._evict_except({plan.prev_index, plan.photo_index})
        return out


def blend_images(prev_img: QImage, next_img: QImage, alpha: float) -> QImage:
    """公开的 alpha 混合助手(供测试/复用): prev*(1-alpha)+next*alpha。"""
    return _blend_images(prev_img, next_img, alpha)


# --------------------------------------------------------------------------
# 编码 worker（全部在 worker 线程内创建/使用/销毁媒体对象）
# --------------------------------------------------------------------------
class _EncodeWorker(QObject):
    progress = Signal(int, int)   # sent, total
    done = Signal()               # 结果在 self.result; 主线程 join 后读取

    def __init__(self, materials: list[dict], top_species: list[dict],
                 output_path: str, title: str, theme: str,
                 cancel_event: threading.Event):
        super().__init__()
        self._materials = materials
        self._top_species = top_species
        self._output_path = Path(output_path)
        self._tmp_path = self._output_path.with_name(
            self._output_path.name + PART_SUFFIX)
        self._title = title
        self._theme = theme
        self._cancel_event = cancel_event

        self.thread_ref: QThread | None = None
        self.main_ident: int | None = None
        self.result: dict = {}

        self._composer: FrameComposer | None = None
        self.session = None
        self.rec = None
        self.vfi = None
        self._created_in_worker = False
        self._destroy_log: list[tuple[str, int]] = []
        # 生命周期诊断(验证脚本断言销毁线程亲和性):
        #   timers/media: name -> {"affinity_ok": bool, "destroyed_ident": int|None}
        #   worker_destroyed_ident / thread_destroyed_ident: 实际销毁线程 ident
        self.lifecycle: dict = {
            "timers": {},
            "media": {},
            "worker_destroyed_ident": None,
            "thread_destroyed_ident": None,
        }
        self.destroyed.connect(
            lambda *_, _life=self.lifecycle:
            _life.__setitem__("worker_destroyed_ident",
                              threading.get_ident()))

        self._first_ready_timer: QTimer | None = None
        self._send_timer: QTimer | None = None
        self._stop_timer: QTimer | None = None
        self._watchdog: QTimer | None = None
        self._cleanup_timer: QTimer | None = None

        self._finished = False
        self._stopping = False
        self._in_stop_call = False
        self._state_stopped = False
        self._stop_timed_out = False
        self._media_cleanup_mode = ""
        self._cancel_requested = False
        self._cancelled = False
        self._stop_reason = ""
        self._stop_ok = True
        self._final_ok = False
        self._message = ""
        self._errors: list[str] = []
        self._state_history: list[str] = []

        self._worker_ident: int | None = None
        self._total = 0
        self._sent = 0
        self._next_index = 0
        self._ready_count = 0
        self._started_sending = False
        self._backpressure_retries = 0
        self._pending_frame: QVideoFrame | None = None
        self._pending_index = -1
        self._backpressure_since = 0.0
        self._t0 = 0.0
        self._pace_t0 = 0.0
        self._stop_t0 = 0.0

    # ---- 定时器(全部在 worker 线程内创建) ----
    def _track_timer(self, name: str, timer: QTimer) -> None:
        info = {"affinity_ok": False, "destroyed_ident": None}
        self.lifecycle.setdefault("timers", {})[name] = info
        try:
            info["affinity_ok"] = bool(
                self.thread_ref is not None
                and timer.thread() == self.thread_ref)
        except Exception:
            pass
        timer.destroyed.connect(
            lambda *_, _info=info:
            _info.__setitem__("destroyed_ident", threading.get_ident()))

    def _create_timers(self) -> None:
        self._first_ready_timer = QTimer()
        self._first_ready_timer.setSingleShot(True)
        self._first_ready_timer.setInterval(FIRST_READY_TIMEOUT_MS)
        self._first_ready_timer.timeout.connect(self._on_first_ready_timeout)
        self._track_timer("_first_ready_timer", self._first_ready_timer)

        self._send_timer = QTimer()
        self._send_timer.setSingleShot(True)
        self._send_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._send_timer.timeout.connect(self._on_tick)
        self._track_timer("_send_timer", self._send_timer)

        self._stop_timer = QTimer()
        self._stop_timer.setSingleShot(True)
        self._stop_timer.setInterval(STOP_TIMEOUT_MS)
        self._stop_timer.timeout.connect(self._on_stop_timeout)
        self._track_timer("_stop_timer", self._stop_timer)

        self._watchdog = QTimer()
        self._watchdog.setSingleShot(True)
        self._watchdog.setInterval(WATCHDOG_TIMEOUT_MS)
        self._watchdog.timeout.connect(self._on_watchdog)
        self._track_timer("_watchdog", self._watchdog)

        self._cleanup_timer = QTimer()
        self._cleanup_timer.setSingleShot(True)
        self._cleanup_timer.setInterval(0)
        self._cleanup_timer.timeout.connect(self._deferred_cleanup)
        self._track_timer("_cleanup_timer", self._cleanup_timer)

    def _stop_timer_obj(self, attr: str) -> None:
        t = getattr(self, attr, None)
        if t is not None:
            try:
                t.stop()
            except Exception:
                pass

    # ---- 启动(worker 线程内执行) ----
    @Slot()
    def start(self) -> None:
        self._worker_ident = threading.get_ident()
        try:
            self._create_timers()
            self._composer = FrameComposer(
                self._materials, self._top_species,
                title=self._title, theme=self._theme)
            self._total = self._composer.timeline.total_frames

            if self._cancel_event.is_set():
                self._cancelled = True
                self._finish(False, "cancelled_before_start", cancelled=True)
                return

            if self._output_path.is_dir():
                raise IsADirectoryError(f"输出路径是目录: {self._output_path}")  # i18n:ok
            self._output_path.parent.mkdir(parents=True, exist_ok=True)
            _safe_unlink(self._tmp_path, attempts=1)

            self.session, self.rec, self.vfi = self._create_media()
            self._created_in_worker = True

            log = self._destroy_log
            media_life = self.lifecycle.setdefault("media", {})
            for label, obj in (("session", self.session),
                               ("recorder", self.rec),
                               ("videoFrameInput", self.vfi)):
                info = {"affinity_ok": False, "destroyed_ident": None}
                media_life[label] = info
                try:
                    info["affinity_ok"] = bool(
                        self.thread_ref is not None
                        and obj.thread() == self.thread_ref)
                except Exception:
                    pass

                def _on_media_destroyed(*_, _label=label, _log=log,
                                        _info=info):
                    ident = threading.get_ident()
                    _log.append((_label, ident))
                    _info["destroyed_ident"] = ident

                obj.destroyed.connect(_on_media_destroyed)

            self.rec.recorderStateChanged.connect(self._on_state)
            self.rec.errorOccurred.connect(self._on_error)
            self.vfi.readyToSendVideoFrame.connect(self._on_ready)

            self._t0 = time.perf_counter()
            self._watchdog.start()
            self._first_ready_timer.start()
            self.rec.record()
        except Exception as e:
            self._message = f"初始化失败: {type(e).__name__}: {e}"  # i18n:ok
            self._errors.append(traceback.format_exc())
            self._finish(False, "start_exception")

    def _create_media(self):
        """在 worker 线程内创建并配置媒体对象(不设音频输入=无音轨)。"""
        session = QMediaCaptureSession()
        rec = QMediaRecorder()
        vfi = QVideoFrameInput()
        session.setRecorder(rec)
        session.setVideoFrameInput(vfi)
        fmt = QMediaFormat()
        fmt.setFileFormat(QMediaFormat.FileFormat.MPEG4)
        fmt.setVideoCodec(QMediaFormat.VideoCodec.H264)
        rec.setMediaFormat(fmt)
        rec.setQuality(QMediaRecorder.Quality.HighQuality)
        rec.setEncodingMode(
            QMediaRecorder.EncodingMode.ConstantQualityEncoding)
        rec.setVideoResolution(QSize(WIDTH, HEIGHT))
        rec.setVideoFrameRate(FPS)
        rec.setOutputLocation(QUrl.fromLocalFile(str(self._tmp_path)))
        return session, rec, vfi

    # ---- 信号回调(worker 线程) ----
    def _on_ready(self) -> None:
        try:
            if self._finished or self._stopping:
                return
            self._ready_count += 1
            if self._cancel_event.is_set():
                self._begin_stop("cancelled", ok=True, cancelled=True)
                return
            if self._started_sending:
                return
            self._started_sending = True
            if self._first_ready_timer is not None:
                self._first_ready_timer.stop()
            self._pace_t0 = time.perf_counter()
            self._watchdog.start()
            if self._send_timer is not None:
                self._send_timer.start(0)
        except Exception:
            self._errors.append(traceback.format_exc())

    def _on_state(self, s) -> None:
        try:
            name = _state_name(s)
            self._state_history.append(name)
            if name != "StoppedState":
                return
            self._state_stopped = True
            if self._finished:
                return
            if self._stopping:
                self._maybe_finish()
            elif self._t0 > 0.0:
                # 录制中意外进入 StoppedState
                if not self._message:
                    self._message = "编码器意外停止"  # i18n:ok
                self._stop_ok = False
                self._stop_reason = "unexpected_stop"
                self._stopping = True
                self._maybe_finish()
        except Exception:
            self._errors.append(traceback.format_exc())

    def _on_error(self, e, msg) -> None:
        try:
            text = f"编码器错误: {_state_name(e)} {msg}".strip()  # i18n:ok
            self._errors.append(text)
            if self._finished:
                return
            if self._stopping:
                self._stop_ok = False
                return
            if not self._message:
                self._message = text
            self._begin_stop("recorder_error", ok=False)
        except Exception:
            self._errors.append(traceback.format_exc())

    # ---- 送帧节拍/背压 ----
    def _on_tick(self) -> None:
        if self._finished or self._stopping:
            return
        try:
            if self._cancel_event.is_set():
                self._begin_stop("cancelled", ok=True, cancelled=True)
                return
            if self._pending_frame is not None:
                self._retry_pending()
                return
            if not self._started_sending:
                return
            if self._next_index >= self._total:
                self._begin_stop("completed", ok=True)
                return
            i = self._next_index
            try:
                img = self._composer.render_frame(i)
            except Exception as e:
                self._message = (f"第 {i} 帧合成失败: "  # i18n:ok
                                 f"{type(e).__name__}: {e}")
                self._errors.append(traceback.format_exc())
                self._begin_stop("compose_error", ok=False)
                return
            if self._cancel_event.is_set():
                del img
                self._begin_stop("cancelled", ok=True, cancelled=True)
                return
            try:
                frame = QVideoFrame(img)
                frame.setStartTime(int(i / FPS * 1_000_000))
                frame.setEndTime(int((i + 1) / FPS * 1_000_000))
            except Exception as e:
                self._message = (f"第 {i} 帧封装失败: "  # i18n:ok
                                 f"{type(e).__name__}: {e}")
                self._errors.append(traceback.format_exc())
                self._begin_stop("frame_error", ok=False)
                return
            del img
            self._send_or_backpressure(frame, i)
        except Exception as e:
            self._message = f"送帧异常: {type(e).__name__}: {e}"  # i18n:ok
            self._errors.append(traceback.format_exc())
            self._begin_stop("send_exception", ok=False)

    def _send_or_backpressure(self, frame: QVideoFrame, index: int) -> None:
        try:
            ok = bool(self.vfi.sendVideoFrame(frame))
        except Exception as e:
            self._message = (f"第 {index} 帧送帧异常: "  # i18n:ok
                             f"{type(e).__name__}: {e}")
            self._errors.append(traceback.format_exc())
            self._begin_stop("send_exception", ok=False)
            return
        if ok:
            self._on_frame_sent(index)
            return
        # 背压: 保留该帧, 等待后重试同一帧
        self._pending_frame = frame
        self._pending_index = index
        self._backpressure_since = time.perf_counter()
        self._backpressure_retries += 1
        if self._send_timer is not None:
            self._send_timer.start(RETRY_DELAY_MS)

    def _retry_pending(self) -> None:
        now = time.perf_counter()
        if now - self._backpressure_since > BACKPRESSURE_TIMEOUT_S:
            self._message = (f"第 {self._pending_index} 帧送帧背压超时"  # i18n:ok
                             f"({BACKPRESSURE_TIMEOUT_S:.0f}s)")
            self._errors.append(self._message)
            self._begin_stop("send_timeout", ok=False)
            return
        if self._cancel_event.is_set():
            self._pending_frame = None
            self._pending_index = -1
            self._begin_stop("cancelled", ok=True, cancelled=True)
            return
        frame = self._pending_frame
        idx = self._pending_index
        try:
            ok = bool(self.vfi.sendVideoFrame(frame))
        except Exception as e:
            self._message = (f"第 {idx} 帧背压重试异常: "  # i18n:ok
                             f"{type(e).__name__}: {e}")
            self._errors.append(traceback.format_exc())
            self._begin_stop("send_exception", ok=False)
            return
        if ok:
            self._pending_frame = None
            self._pending_index = -1
            self._backpressure_since = 0.0
            self._on_frame_sent(idx)
            return
        self._backpressure_retries += 1
        if self._send_timer is not None:
            self._send_timer.start(RETRY_DELAY_MS)

    def _on_frame_sent(self, index: int) -> None:
        self._sent = index + 1
        self._next_index = index + 1
        self._watchdog.start()
        self.progress.emit(self._sent, self._total)
        if self._sent >= self._total:
            self._begin_stop("completed", ok=True)
            return
        # 30fps 节拍: 第 next_index 帧应在 pace_t0 + next_index/FPS 送出
        target = self._pace_t0 + self._next_index / FPS
        delay_ms = (target - time.perf_counter()) * 1000.0
        if self._send_timer is not None:
            self._send_timer.start(max(0, int(round(delay_ms))))

    # ---- 停止/收尾 ----
    def _begin_stop(self, reason: str, ok: bool = True,
                    cancelled: bool = False) -> None:
        if self._stopping or self._finished:
            return
        self._stopping = True
        self._stop_reason = reason
        self._stop_ok = bool(ok)
        if cancelled:
            self._cancelled = True
        self._in_stop_call = True
        self._stop_t0 = time.perf_counter()
        self._stop_timer_obj("_send_timer")
        self._stop_timer_obj("_first_ready_timer")
        self._stop_timer_obj("_watchdog")

        if self.rec is None:
            self._in_stop_call = False
            self._state_stopped = True
            self._maybe_finish()
            return

        try:
            if self.session is not None:
                self.session.setVideoFrameInput(None)
        except Exception as e:
            self._errors.append(f"setVideoFrameInput(None): {e}")
            self._stop_ok = False
        try:
            self.rec.stop()
        except Exception as e:
            self._errors.append(f"stop(): {e}")
            self._stop_ok = False
        self._in_stop_call = False
        if self._stop_timer is not None:
            self._stop_timer.start()
        try:
            if _state_name(self.rec.recorderState()) == "StoppedState":
                self._state_stopped = True
        except Exception:
            pass
        self._maybe_finish()

    def _maybe_finish(self) -> None:
        if self._finished or not self._state_stopped or self._in_stop_call:
            return
        self._finish(self._stop_ok, self._stop_reason,
                     cancelled=self._cancelled)

    def _on_first_ready_timeout(self) -> None:
        if self._finished or self._stopping:
            return
        self._message = "等待编码器就绪超时"  # i18n:ok
        self._errors.append(self._message)
        self._begin_stop("first_ready_timeout", ok=False)

    def _on_stop_timeout(self) -> None:
        if self._finished:
            return
        self._stop_timed_out = True
        self._message = "停止编码超时"  # i18n:ok
        self._errors.append(self._message)
        self._errors.append(
            "停止超时: 未确认 Recorder 进入 StoppedState")  # i18n:ok
        self._stop_ok = False
        self._finish(False, "stop_timeout", cancelled=False)

    def _on_watchdog(self) -> None:
        if self._finished or self._stopping:
            return
        self._message = "编码进度超时"  # i18n:ok
        self._errors.append(self._message)
        self._begin_stop("watchdog_timeout", ok=False)

    def _finish(self, ok: bool, reason: str,
                cancelled: bool = False) -> None:
        if self._finished:
            return
        self._finished = True
        self._stop_reason = reason or self._stop_reason
        if cancelled:
            self._cancelled = True
        self._final_ok = bool(ok) and not self._cancelled
        if not self._final_ok and not self._cancelled and not self._message:
            self._message = ("；".join(self._errors) if self._errors
                             else f"编码失败: {reason}")  # i18n:ok
        for attr in ("_first_ready_timer", "_send_timer", "_stop_timer",
                     "_watchdog"):
            self._stop_timer_obj(attr)
        # 不在 stop 回调里同步销毁媒体对象: 下一轮事件循环再清理
        if self._cleanup_timer is not None:
            self._cleanup_timer.start(0)
        else:
            self._deferred_cleanup()

    @Slot()
    def request_cancel(self) -> None:
        """主线程排队到 worker 线程的取消槽(配合 cancel_event 标志)。"""
        self._cancel_requested = True
        if self._finished or self._stopping:
            return
        if self.rec is None and self._composer is None:
            return  # start 尚未执行, start() 会检查 cancel_event
        self._begin_stop("cancelled", ok=True, cancelled=True)

    def _tmp_clean_state(self) -> tuple[bool, str]:
        """临时文件当前清理状态: (是否无残留, 残留路径或空串)。"""
        tmp = self._tmp_path
        try:
            if os.path.lexists(str(tmp)):
                return False, str(tmp)
        except Exception:
            return False, str(tmp)
        return True, ""

    def _cleanup_tmp_file(self, context: str) -> tuple[bool, str, str]:
        """删除临时文件并记录失败(不静默吞)。

        返回 (清理完成, 残留路径或空串, 失败说明或空串)。
        """
        ok, detail = _unlink_with_error(self._tmp_path)
        if ok:
            return True, "", ""
        leftover = str(self._tmp_path)
        err = f"临时文件清理失败({context}): {leftover}"  # i18n:ok
        if detail:
            err += f" ({detail})"
        self._errors.append(err)
        return False, leftover, err

    def _finalize_output(self) -> tuple[bool, str, bool, str]:
        """落定输出文件; 返回 (ok, message, cleanup_complete, tmp_leftover)。

        · 成功: os.rename 原子不覆盖落定, 临时文件随之消失;
        · 失败/取消: 删除临时文件, 删除失败明确记录在 errors/message;
        · 目标路径已存在时拒绝覆盖(保留原文件, 删除临时文件)。
        """
        tmp = self._tmp_path
        out = self._output_path

        def _fail(base_message: str,
                  context: str) -> tuple[bool, str, bool, str]:
            clean, leftover, cleanup_err = self._cleanup_tmp_file(context)
            message = base_message
            if cleanup_err:
                message = (f"{message}；{cleanup_err}" if message
                           else cleanup_err)
            return False, message, clean, leftover

        if self._cancelled or not self._final_ok:
            if self._cancelled:
                base, context = "", "取消"  # i18n:ok
            else:
                base, context = str(self._message or ""), "编码未成功"  # i18n:ok
            return _fail(base, context)
        if self._sent < self._total:
            self._message = f"编码未完成: 已送 {self._sent}/{self._total} 帧"  # i18n:ok
            return _fail(self._message, "编码未完成")  # i18n:ok
        try:
            exists = tmp.exists()
        except Exception:
            exists = False
        size = 0
        if exists:
            try:
                size = tmp.stat().st_size
            except Exception:
                size = 0
        if not exists or size <= 0:
            self._message = f"编码输出无效: {tmp}"  # i18n:ok
            return _fail(self._message, "输出无效")  # i18n:ok
        try:
            out_exists = os.path.lexists(str(out))
        except Exception:
            out_exists = True
        if out_exists:
            self._message = f"输出文件已存在，拒绝覆盖: {out}"  # i18n:ok
            return _fail(self._message, "目标已存在")  # i18n:ok
        # 真正的不覆盖保证靠 os.rename(Windows MoveFile 语义): 目标在检查后
        # 出现仍会抛 FileExistsError 且不覆盖; 不能用 os.replace(会覆盖)。
        # tmp = out + ".part.mp4", 同目录同卷, rename 不跨盘。
        try:
            os.rename(str(tmp), str(out))
        except FileExistsError:
            self._message = f"输出文件已存在，拒绝覆盖: {out}"  # i18n:ok
            return _fail(self._message, "目标已存在")  # i18n:ok
        except Exception as e:
            if isinstance(e, OSError):
                try:
                    appeared = os.path.lexists(str(out))
                except Exception:
                    appeared = False
                if appeared:
                    self._message = (f"输出文件已存在，拒绝覆盖: "  # i18n:ok
                                     f"{out}")
                    return _fail(self._message, "目标已存在")  # i18n:ok
            self._message = (f"输出文件落定失败: "  # i18n:ok
                             f"{type(e).__name__}: {e}")
            return _fail(self._message, "落定失败")  # i18n:ok
        clean, leftover = self._tmp_clean_state()
        if not clean:
            err = f"输出落定后临时文件仍残留: {leftover}"  # i18n:ok
            self._errors.append(err)
            self._message = err
            return False, err, False, leftover
        return True, "", True, ""

    def _build_result(self, *, ok: bool, message: str,
                      cleanup_complete: bool, tmp_leftover: str,
                      cleanup_ident: int, thread_is_worker: bool,
                      destroyed_in_worker: bool,
                      extra_error: str | None = None) -> dict:
        errors = list(self._errors)
        if extra_error:
            errors.append(extra_error)
        return {
            "ok": bool(ok),
            "cancelled": bool(self._cancelled),
            "path": str(self._output_path) if ok else "",
            "message": "" if ok else message,
            "reason": self._stop_reason,
            "sent": self._sent,
            "total": self._total,
            "worker_ident": self._worker_ident,
            "main_ident": self.main_ident,
            "cleanup_ident": cleanup_ident,
            "thread_is_worker": bool(thread_is_worker),
            "created_in_worker": bool(self._created_in_worker),
            "destroyed_in_worker": bool(destroyed_in_worker),
            "destroy_events": list(self._destroy_log),
            "ready_count": self._ready_count,
            "backpressure_retries": self._backpressure_retries,
            "errors": errors,
            "state_stopped": bool(self._state_stopped),
            "stop_confirmed": bool(self._state_stopped),
            "stop_timed_out": bool(self._stop_timed_out),
            "media_cleanup": str(self._media_cleanup_mode),
            "cleanup_complete": bool(cleanup_complete),
            "tmp_leftover": str(tmp_leftover),
            "state_history": list(self._state_history),
        }

    def _quit_and_emit_done(self) -> None:
        if self.thread_ref is not None:
            try:
                self.thread_ref.quit()
            except Exception:
                pass
        try:
            self.done.emit()
        except Exception:
            pass

    @Slot()
    def _deferred_cleanup(self) -> None:
        cleanup_ident = threading.get_ident()
        deferred = False
        try:
            for attr in ("_first_ready_timer", "_send_timer", "_stop_timer",
                         "_watchdog", "_cleanup_timer"):
                timer = getattr(self, attr, None)
                self._stop_timer_obj(attr)
                # 在 worker 线程内 deleteLater(下一轮事件循环/线程退出时销毁),
                # 不在 timeout 回调里同步丢弃引用; 定时器在正确线程销毁。
                if timer is not None:
                    try:
                        timer.deleteLater()
                    except Exception:
                        pass

            # 停止超时且未确认 StoppedState: 不得把仍在活动的 Recorder 当成
            # 已停止对象做同步 detach/销毁; 保留 Python 引用, 交给 worker 线程
            # deleteLater 异步销毁, 下一轮事件循环确认销毁后再落定结果。
            timeout_unconfirmed = bool(self._stop_timed_out
                                       and not self._state_stopped)
            if timeout_unconfirmed:
                self._media_cleanup_mode = "deleteLater"
                for label, obj in (("videoFrameInput", self.vfi),
                                   ("recorder", self.rec),
                                   ("session", self.session)):
                    if obj is None:
                        continue
                    try:
                        obj.deleteLater()
                    except Exception as e:
                        self._errors.append(f"{label}.deleteLater(): {e}")
                self._pending_frame = None
                if self._composer is not None:
                    try:
                        self._composer.close()
                    except Exception:
                        pass
                    self._composer = None
                # 0ms 单发定时器在本线程事件循环触发: 此时 deleteLater 的
                # DeferredDelete 事件已由 Qt 处理, 再读取销毁诊断并落定结果
                # (不阻塞 GUI, 不无限等待/重试)。
                QTimer.singleShot(0, self._complete_timeout_cleanup)
                deferred = True
                return

            self._media_cleanup_mode = "detached"
            if self.session is not None:
                try:
                    self.session.setVideoFrameInput(None)
                except Exception:
                    pass
                try:
                    self.session.setRecorder(None)
                except Exception:
                    pass
            self.session = None
            self.rec = None
            self.vfi = None
            self._pending_frame = None
            if self._composer is not None:
                try:
                    self._composer.close()
                except Exception:
                    pass
                self._composer = None
            gc.collect()
            gc.collect()
            # 注意: 不在此处丢弃 QTimer 引用(避免在 timeout 回调里销毁 sender);
            # 上面已调度各定时器在 worker 线程内 deleteLater, 引用保留到 worker
            # 对象在 worker 线程销毁时一并释放, 不跨线程销毁。

            ok, message, cleanup_complete, tmp_leftover = \
                self._finalize_output()
            destroyed_in_worker = (
                len(self._destroy_log) >= 3
                and all(ident == cleanup_ident
                        for _, ident in self._destroy_log))
            self.result = self._build_result(
                ok=ok, message=message,
                cleanup_complete=cleanup_complete,
                tmp_leftover=tmp_leftover,
                cleanup_ident=cleanup_ident,
                thread_is_worker=bool(
                    self.thread_ref is not None
                    and self.thread_ref.isCurrentThread()),
                destroyed_in_worker=destroyed_in_worker)
        except Exception:
            try:
                ok, message, cleanup_complete, tmp_leftover = \
                    self._finalize_output()
            except Exception:
                ok, message = False, self._message or "编码清理失败"  # i18n:ok
                cleanup_complete, tmp_leftover = self._tmp_clean_state()
            self.result = self._build_result(
                ok=False,
                message=(self._message or message or "编码清理异常"),  # i18n:ok
                cleanup_complete=cleanup_complete,
                tmp_leftover=tmp_leftover,
                cleanup_ident=cleanup_ident,
                thread_is_worker=False,
                destroyed_in_worker=False,
                extra_error=traceback.format_exc())
        finally:
            if not deferred:
                self._quit_and_emit_done()

    @Slot()
    def _complete_timeout_cleanup(self) -> None:
        """停止超时分支第二阶段: deleteLater 事件已在 worker 线程处理后落定。"""
        cleanup_ident = threading.get_ident()
        try:
            # 媒体 C++ 对象已由 DeferredDelete 在 worker 线程销毁; 这里只释放
            # Python 包装引用, 不跨线程同步销毁。
            self.session = None
            self.rec = None
            self.vfi = None
            self._pending_frame = None
            gc.collect()
            ok, message, cleanup_complete, tmp_leftover = \
                self._finalize_output()
            destroyed_in_worker = (
                len(self._destroy_log) >= 3
                and all(ident == cleanup_ident
                        for _, ident in self._destroy_log))
            self.result = self._build_result(
                ok=ok, message=message,
                cleanup_complete=cleanup_complete,
                tmp_leftover=tmp_leftover,
                cleanup_ident=cleanup_ident,
                thread_is_worker=bool(
                    self.thread_ref is not None
                    and self.thread_ref.isCurrentThread()),
                destroyed_in_worker=destroyed_in_worker)
        except Exception:
            try:
                ok, message, cleanup_complete, tmp_leftover = \
                    self._finalize_output()
            except Exception:
                ok, message = False, self._message or "编码清理失败"  # i18n:ok
                cleanup_complete, tmp_leftover = self._tmp_clean_state()
            self.result = self._build_result(
                ok=False,
                message=(self._message or message or "编码清理异常"),  # i18n:ok
                cleanup_complete=cleanup_complete,
                tmp_leftover=tmp_leftover,
                cleanup_ident=cleanup_ident,
                thread_is_worker=False,
                destroyed_in_worker=False,
                extra_error=traceback.format_exc())
        finally:
            self._quit_and_emit_done()


# --------------------------------------------------------------------------
# 主线程封装：只发启动/取消、收结果/进度/错误
# --------------------------------------------------------------------------
class ShareVideoEncoder(QObject):
    """分享视频编码器(主线程对象)。

    信号:
      progress(int sent, int total)  已成功送出的帧数/总帧数
      finished(str output_path)      成功落定后的最终文件路径
      cancelled()                    用户取消, 临时文件已清理, 无输出文件
      error(str message)             失败与错误信息

    方法:
      start(materials, output_path, top_species=None, title="鸟影集",
            theme="light", lib=None) -> bool
      start_from_library(lib, photo_ids, output_path, ...) -> bool
      cancel() -> None
      wait(timeout_ms=10000) -> bool
      last_result: dict  (完成后可读取线程/帧数/销毁等诊断信息)
    """

    progress = Signal(int, int)
    finished = Signal(str)
    error = Signal(str)
    cancelled = Signal()
    _cancelRequested = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._thread: QThread | None = None
        self._worker: _EncodeWorker | None = None
        self._cancel_event: threading.Event | None = None
        self._running = False
        self.last_result: dict = {}
        self.lifecycle: dict = {}

    @property
    def is_running(self) -> bool:
        return bool(self._running and self._thread is not None
                    and self._thread.isRunning())

    def start(self, materials: list[dict], output_path: str | Path, *,
              top_species: list[dict] | None = None,
              title: str | None = DEFAULT_TITLE,
              theme: str = "light",
              lib=None) -> bool:
        """启动后台编码(非阻塞)。主线程只发启动, 不触碰任何媒体对象。"""
        if self.is_running or self._thread is not None:
            self.error.emit("已有编码任务在运行")  # i18n:ok
            return False
        mats = [dict(m or {}) for m in (materials or [])]
        if not mats:
            self.error.emit("没有可用的照片素材")  # i18n:ok
            return False
        if output_path is None or not str(output_path):
            self.error.emit("输出路径为空")  # i18n:ok
            return False
        if top_species is None and lib is not None:
            try:
                top_species = lib.share_video_top_species(mats, limit=3)
            except Exception as e:
                self.error.emit(f"主要鸟种统计失败: {e}")  # i18n:ok
                return False
        tops = [dict(s or {}) for s in (top_species or [])]
        title_s = str(title or DEFAULT_TITLE)
        theme_s = theme if theme in THEMES else "light"

        self.last_result = {}
        self._cancel_event = threading.Event()
        thread = QThread()
        thread.setObjectName("BirdTraceShareVideoEncode")
        worker = _EncodeWorker(mats, tops, str(output_path), title_s,
                               theme_s, self._cancel_event)
        worker.thread_ref = thread
        worker.main_ident = threading.get_ident()
        self.lifecycle = worker.lifecycle
        thread.destroyed.connect(
            lambda *_, _life=worker.lifecycle:
            _life.__setitem__("thread_destroyed_ident",
                              threading.get_ident()))
        worker.moveToThread(thread)
        thread.started.connect(worker.start)
        thread.finished.connect(worker.deleteLater)
        self._cancelRequested.connect(
            worker.request_cancel, Qt.ConnectionType.QueuedConnection)
        worker.progress.connect(
            self._on_worker_progress, Qt.ConnectionType.QueuedConnection)
        worker.done.connect(
            self._on_worker_done, Qt.ConnectionType.QueuedConnection)

        self._thread = thread
        self._worker = worker
        self._running = True
        thread.start()
        return True

    def start_from_library(self, lib, photo_ids: list[int],
                           output_path: str | Path, *,
                           title: str | None = DEFAULT_TITLE,
                           theme: str = "light") -> bool:
        """直接消费阶段1数据层接口: 查素材 + 统计主要鸟种 + 启动编码。"""
        try:
            materials = lib.share_video_materials(list(photo_ids or []))
        except Exception as e:
            self.error.emit(f"素材查询失败: {e}")  # i18n:ok
            return False
        if not materials:
            self.error.emit("所选照片没有可用于分享视频的素材")  # i18n:ok
            return False
        try:
            top = lib.share_video_top_species(materials, limit=3)
        except Exception as e:
            self.error.emit(f"主要鸟种统计失败: {e}")  # i18n:ok
            return False
        return self.start(materials, output_path, top_species=top,
                          title=title, theme=theme)

    def cancel(self) -> None:
        """请求取消(线程安全): 设置事件 + 队列唤醒 worker。"""
        ev = self._cancel_event
        if ev is not None:
            ev.set()
        thread = self._thread
        if thread is not None and thread.isRunning():
            try:
                self._cancelRequested.emit()
            except Exception:
                pass

    def wait(self, timeout_ms: int = 10000) -> bool:
        """等待后台线程退出(阻塞, 仅在关窗/收尾时用); 不触碰媒体对象。"""
        thread = self._thread
        if thread is None:
            return True
        try:
            return bool(thread.wait(int(timeout_ms)))
        except Exception:
            return False

    @Slot(int, int)
    def _on_worker_progress(self, sent: int, total: int) -> None:
        self.progress.emit(int(sent), int(total))

    @Slot()
    def _on_worker_done(self) -> None:
        thread = self._thread
        worker = self._worker
        result: dict = {}
        if thread is not None:
            try:
                if thread.isRunning():
                    thread.quit()
                thread.wait(3000)
            except Exception:
                pass
        if worker is not None:
            try:
                self._cancelRequested.disconnect(worker.request_cancel)
            except Exception:
                pass
            result = dict(worker.result or {})
        self._thread = None
        self._worker = None
        self._cancel_event = None
        self._running = False
        self.last_result = result
        if result.get("cancelled"):
            self.cancelled.emit()
        elif result.get("ok"):
            self.finished.emit(str(result.get("path") or ""))
        else:
            self.error.emit(str(result.get("message") or "编码失败"))  # i18n:ok
