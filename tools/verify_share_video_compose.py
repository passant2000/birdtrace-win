# -*- coding: utf-8 -*-
"""分享视频阶段2(核心合成 + 编码)验证。

自包含(不碰真实图库/仓库文件):
  · 用 Pillow 在系统临时目录现画测试图(横/竖/方/带 EXIF Orientation=6);
  · 断言:
    ① 时间轴(各数量档位时长/片头片尾/转场/总帧数四舍五入/单张无转场);
    ② 单帧尺寸 1080x1920、EXIF 方向正确(竖拍不横躺);
    ③ 模糊背景与前景合成(背景与前景同源对齐/非纯色/高斯模糊、前景原色保留、
       接缝图 contain 上下边界无水平硬分界);
    ④ 缩放随时间变化(中心锚点、约2%、缓入缓出);
    ⑤ 转场 alpha 混合(0.35s、单调淡入淡出、无黑帧、与 blend 一致);
    ⑥ 视觉层(V3.2): 片头=第一张照片封面+柔和遮罩+无阴影平面标题(138px)/
       鸟种(44px)/日期(30px)三级降调; 片尾=摄影作品署名卡(最后一张照片
       柔焦暗化背景+左侧标题/创作者/版权+右下官方 logo 品牌区, 3.0s);
       照片页=轻量左下文字(鸟种48px/日期30px/鸟点30px)+固定左下(下方
       遮挡区上沿-12-块高, 不因主体移动)+底部柔和渐变(block_top-280
       到画面底), 非局部底纹带; 与照片字幕规则(可靠鸟种名 + 有效拍摄日期,
       如「白鹭 · 2026-05-10」);
    ⑦ 编码出 H.264 MP4(独立 QThread、worker 内创建/销毁媒体对象、
       回读时长≈期望、可删除、无音轨);
    ⑧ 取消后临时文件清理(无最终文件/无 .part.mp4、线程退出);
    ⑨ Watchdog 超时走 _begin_stop(recorder 进入 StoppedState、无 .part.mp4、
       stop_reason=watchdog_timeout) + QTimer/worker/媒体对象销毁线程亲和性;
    ⑩ 停止超时兜底(STOP_TIMEOUT_MS)仍有效(Fake Recorder 不达 StoppedState,
       标记为模拟; 真实 QMediaRecorder 拒绝停止的系统级行为未验证);
    ⑪ 停止超时资源处置: Fake 媒体 + 真实 QThread deleteLater, 断言媒体销毁
       线程=worker、清理失败记录 cleanup_complete=False/tmp_leftover;
       正常完成/取消/watchdog/stop_timeout 四条路径资源生命周期分别断言;
    ⑫ 编码输出目标文件已存在时拒绝覆盖(原文件不变/无 .part.mp4 残留);
       目标在 lexists 检查后出现时 os.rename 抛 FileExistsError 仍不覆盖。

用法:
  QT_QPA_PLATFORM=offscreen <venv>/Scripts/python.exe -X utf8 -B \
      tools/verify_share_video_compose.py
"""
from __future__ import annotations

import gc
import math
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJ = Path(__file__).resolve().parent.parent
if str(PROJ) not in sys.path:
    sys.path.insert(0, str(PROJ))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from PySide6.QtCore import QEventLoop, QObject, QTimer, QUrl, Signal  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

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


def qimage_to_pil(img: QImage):
    from PIL import Image
    c = img.convertToFormat(QImage.Format.Format_RGB888)
    w, h = c.width(), c.height()
    raw = bytes(c.constBits())
    return Image.frombytes("RGB", (w, h), raw[:w * h * 3])


def pil_diff(a, b):
    """返回 (changed_pixels, mean_abs_diff[0..255])。"""
    from PIL import ImageChops, ImageStat
    d = ImageChops.difference(a, b).convert("L")
    hist = d.histogram()
    changed = sum(hist[1:])
    mean = ImageStat.Stat(d).mean[0]
    return changed, mean


def count_near(pil, rgb, tol: int = 8) -> int:
    """统计三通道均落在 rgb±tol 内的像素数(纯 Pillow LUT 实现)。"""
    from PIL import ImageChops
    masks = []
    for i, ch in enumerate(pil.split()):
        t = int(rgb[i])
        masks.append(ch.point(
            lambda v, t=t, tol=tol: 255 if abs(v - t) <= tol else 0))
    m = ImageChops.multiply(ImageChops.multiply(masks[0], masks[1]), masks[2])
    return int(m.histogram()[255])


def near(rgb, target, tol: int = 8) -> bool:
    return all(abs(int(a) - int(b)) <= tol for a, b in zip(rgb, target))


def tone_rgb(rgb, amount: float):
    """与渲染层 _tone_color 同公式的独立期望色(浅色向深墨色压暗)。"""
    ink = (22, 22, 18)
    t = min(1.0, max(0.0, float(amount)))
    return tuple(int(round(int(rgb[i]) * (1.0 - t) + ink[i] * t))
                 for i in range(3))


def color_mask(pil, rgb, tol: int = 8):
    """返回单通道 0/255 掩码: 三通道均落在 rgb±tol 内的像素为 255。"""
    from PIL import ImageChops
    masks = []
    for i, ch in enumerate(pil.split()):
        t = int(rgb[i])
        masks.append(ch.point(
            lambda v, t=t, tol=tol: 255 if abs(v - t) <= tol else 0))
    return ImageChops.multiply(ImageChops.multiply(masks[0], masks[1]),
                               masks[2])


def text_bands(pil, box, rgb, tol: int = 6, min_pixels: int = 4):
    """box 内按颜色容差找水平文字带 -> [(y0, y1, height), ...] (整图坐标)。"""
    crop = pil.crop(box)
    m = color_mask(crop, rgb, tol)
    w, h = m.size
    data = m.tobytes()
    bands = []
    cur = None
    for y in range(h):
        n = data[y * w:(y + 1) * w].count(255)
        if n >= min_pixels:
            if cur is None:
                cur = [y, y]
            else:
                cur[1] = y
        elif cur is not None:
            bands.append((box[1] + cur[0], box[1] + cur[1],
                          cur[1] - cur[0] + 1))
            cur = None
    if cur is not None:
        bands.append((box[1] + cur[0], box[1] + cur[1],
                      cur[1] - cur[0] + 1))
    return bands


def text_bands_multi(pil, box, rgbs, tol: int = 6, min_pixels: int = 4):
    """box 内按多组颜色容差(并集)找水平文字带 -> [(y0, y1, height), ...]。"""
    from PIL import ImageChops
    crop = pil.crop(box)
    mask = None
    for rgb in rgbs:
        m = color_mask(crop, rgb, tol)
        mask = m if mask is None else ImageChops.lighter(mask, m)
    w, h = mask.size
    data = mask.tobytes()
    bands = []
    cur = None
    for y in range(h):
        n = data[y * w:(y + 1) * w].count(255)
        if n >= min_pixels:
            if cur is None:
                cur = [y, y]
            else:
                cur[1] = y
        elif cur is not None:
            bands.append((box[1] + cur[0], box[1] + cur[1],
                          cur[1] - cur[0] + 1))
            cur = None
    if cur is not None:
        bands.append((box[1] + cur[0], box[1] + cur[1],
                      cur[1] - cur[0] + 1))
    return bands


def mk_material(path, taken_at="", cn="", displayable=False, eff_code="",
                photo_id=0, province="", spot_name="", spot_short=""):
    return {
        "photo_id": int(photo_id), "path": str(path),
        "taken_at": str(taken_at), "eff_code": str(eff_code),
        "cn": str(cn), "en": "", "sci": "",
        "species_displayable": bool(displayable),
        "province": str(province),
        "spot_name": str(spot_name), "spot_short": str(spot_short),
    }


# --------------------------------------------------------------------------
# 测试图（Pillow 现画）
# --------------------------------------------------------------------------
def make_test_images(root: Path) -> dict:
    from PIL import Image, ImageDraw
    out = {}

    # 横图 1200x800: 渐变 + 色块(中心洋红块供前景原色断言)
    im = Image.new("RGB", (1200, 800))
    px = im.load()
    for y in range(800):
        t = y / 799.0
        c = (int(30 + 190 * t), int(80 + 100 * t), int(160 - 100 * t))
        for x in range(1200):
            px[x, y] = c
    d = ImageDraw.Draw(im)
    d.rectangle([200, 150, 1000, 650], fill=(40, 170, 70))
    d.rectangle([500, 300, 700, 500], fill=(200, 30, 200))
    d.rectangle([950, 50, 1150, 250], fill=(240, 220, 40))
    out["landscape"] = root / "landscape.png"
    im.save(out["landscape"])

    # 接缝回归图 1200x800: 上下橙 / 中间蓝。旧 V2 cover 背景在 contain
    # 上下边缘处显示的是照片中部的蓝色, 与橙色的前景直接拼接 → 明显横线;
    # V3 镜像延展+羽化后边界应连续(用于 [3] 接缝断言)。
    im = Image.new("RGB", (1200, 800), (25, 60, 110))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 1199, 199], fill=(230, 100, 40))
    d.rectangle([0, 600, 1199, 799], fill=(230, 100, 40))
    out["seam"] = root / "seam_edges.png"
    im.save(out["seam"])

    # 竖图 800x1200
    im = Image.new("RGB", (800, 1200))
    px = im.load()
    for y in range(1200):
        t = y / 1199.0
        c = (int(20 + 40 * t), int(60 + 100 * t), int(100 + 60 * t))
        for x in range(800):
            px[x, y] = c
    d = ImageDraw.Draw(im)
    d.rectangle([300, 400, 500, 800], fill=(230, 120, 30))
    d.ellipse([220, 140, 580, 500], fill=(230, 230, 210))
    out["portrait"] = root / "portrait.png"
    im.save(out["portrait"])

    # 方图 900x900: 四象限纯色 + 顶部渐变带(背景模糊多色/混色断言)
    # + 中心洋红块(前景原色保留断言)
    im = Image.new("RGB", (900, 900))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 449, 449], fill=(200, 40, 50))        # TL
    d.rectangle([450, 0, 899, 449], fill=(40, 160, 210))     # TR
    d.rectangle([0, 450, 449, 899], fill=(50, 180, 80))      # BL
    d.rectangle([450, 450, 899, 899], fill=(230, 190, 40))   # BR
    d.rectangle([400, 400, 499, 499], fill=(210, 30, 160))   # 中心块
    # 顶部 200 行: 左/右各一条竖向(沿 y)渐变, 让放大模糊背景有多色层次;
    # 不影响前景采样点(225/675 与中心 450)。
    for y in range(200):
        t = y / 199.0
        lc = (int(200 + 30 * t), int(40 + 110 * t), int(50 - 30 * t))
        rc = (int(40 + 60 * t), int(160 - 100 * t), int(210 - 10 * t))
        d.line([(0, y), (449, y)], fill=lc)
        d.line([(450, y), (899, y)], fill=rc)
    out["square"] = root / "square.png"
    im.save(out["square"])

    # 带 EXIF Orientation=6 的竖拍照: 原始像素 1200x800 横躺(上红下蓝),
    # 转正后应为 800x1200 (左蓝右红)。
    raw = Image.new("RGB", (1200, 800))
    d = ImageDraw.Draw(raw)
    d.rectangle([0, 0, 1200, 399], fill=(220, 40, 40))       # 原始上半=红
    d.rectangle([0, 400, 1200, 800], fill=(30, 60, 220))     # 原始下半=蓝
    exif = Image.Exif()
    exif[0x0112] = 6
    out["exif6"] = root / "exif6_orientation6.jpg"
    raw.save(out["exif6"], "JPEG", quality=96, subsampling=0, exif=exif)

    # 纯色图(转场 alpha 混合数值断言)
    out["red"] = root / "solid_red.png"
    Image.new("RGB", (600, 600), (220, 30, 30)).save(out["red"])
    out["blue"] = root / "solid_blue.png"
    Image.new("RGB", (600, 600), (30, 60, 220)).save(out["blue"])

    # 高频条纹 + 中心洋红块(缩放随时间变化/中心锚点断言)
    im = Image.new("RGB", (900, 900))
    d = ImageDraw.Draw(im)
    for x in range(0, 900, 30):
        d.rectangle([x, 0, x + 14, 899], fill=(240, 230, 60))
        d.rectangle([x + 15, 0, x + 29, 899], fill=(30, 50, 120))
    d.rectangle([300, 300, 599, 599], fill=(210, 30, 160))
    out["pattern"] = root / "pattern.png"
    im.save(out["pattern"])

    # 假 logo(测试 logo.png 存在时的分支)
    out["logo"] = root / "fake_logo.png"
    Image.new("RGB", (360, 120), (138, 148, 85)).save(out["logo"])
    return out


def readback_duration(app, path: Path) -> dict:
    """主线程 QMediaPlayer 回读 mp4 时长/轨道/错误。"""
    from PySide6.QtMultimedia import QMediaPlayer
    got = {"duration_ms": 0, "error": None, "status": [],
           "audio_tracks": None, "video_tracks": None}
    p = QMediaPlayer()
    p.durationChanged.connect(lambda d: got.__setitem__("duration_ms", int(d)))
    p.errorOccurred.connect(
        lambda e, s: got.__setitem__(
            "error", f"{str(e).split('.')[-1]}: {s}"))
    p.mediaStatusChanged.connect(
        lambda st: got["status"].append(str(st).split(".")[-1]))
    p.setSource(QUrl.fromLocalFile(str(path)))
    pump_until(app, lambda: got["duration_ms"] > 0 or bool(got["error"]), 8.0)
    pump(app, 400)
    try:
        got["audio_tracks"] = len(p.audioTracks())
        got["video_tracks"] = len(p.videoTracks())
    except Exception as e:
        got["track_error"] = f"{type(e).__name__}: {e}"
    p.setSource(QUrl())
    pump(app, 300)
    del p
    gc.collect()
    pump(app, 100)
    return got


def wait_lifecycle(app, enc, timeout_s: float = 3.0) -> dict:
    """等待并收集编码器生命周期诊断(线程对象销毁需主线程事件循环 GC)。"""
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout_s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        gc.collect()
        life = getattr(enc, "lifecycle", None) or {}
        if life.get("thread_destroyed_ident") is not None \
                and life.get("worker_destroyed_ident") is not None:
            break
        time.sleep(0.005)
    return dict(getattr(enc, "lifecycle", None) or {})


def check_lifecycle_affinity(life: dict, res: dict, main_ident: int,
                             label: str) -> None:
    """断言 QTimer/worker/媒体对象在 worker 线程销毁, QThread 在主线程销毁。"""
    worker_ident = res.get("worker_ident")
    check(worker_ident is not None and worker_ident != main_ident,
          f"{label}: worker_ident={worker_ident} != main_ident={main_ident}")
    timers = life.get("timers") or {}
    media = life.get("media") or {}
    expect_timers = {"_first_ready_timer", "_send_timer", "_stop_timer",
                     "_watchdog", "_cleanup_timer"}
    expect_media = {"session", "recorder", "videoFrameInput"}
    check(set(timers) == expect_timers,
          f"{label}: 5 个 QTimer 均已登记 ({sorted(timers)})")
    timer_bad = {k: v for k, v in timers.items()
                 if not (v or {}).get("affinity_ok")
                 or (v or {}).get("destroyed_ident") != worker_ident}
    check(not timer_bad,
          f"{label}: QTimer thread() 亲和=worker({worker_ident}), "
          f"销毁线程=worker, bad={timer_bad}")
    check(set(media) == expect_media,
          f"{label}: 3 个媒体对象均已登记 ({sorted(media)})")
    media_bad = {k: v for k, v in media.items()
                 if not (v or {}).get("affinity_ok")
                 or (v or {}).get("destroyed_ident") != worker_ident}
    check(not media_bad,
          f"{label}: 媒体对象 thread() 亲和=worker({worker_ident}), "
          f"销毁线程=worker, bad={media_bad}")
    check(life.get("worker_destroyed_ident") == worker_ident,
          f"{label}: worker QObject 在 worker 线程销毁 "
          f"({life.get('worker_destroyed_ident')} == {worker_ident})")
    check(life.get("thread_destroyed_ident") == main_ident,
          f"{label}: QThread 对象在主线程销毁 "
          f"({life.get('thread_destroyed_ident')} == {main_ident})")
    destroy_events = res.get("destroy_events") or []
    check(len(destroy_events) >= 3
          and all(ident == worker_ident for _, ident in destroy_events),
          f"{label}: 媒体对象无跨线程销毁 "
          f"(destroy_events={destroy_events})")


def check_media_destroyed_signal(life: dict, res: dict, label: str) -> None:
    """显式断言媒体对象 destroyed 信号记录的线程 == worker 线程。

    destroyed_ident 来自 destroyed 信号的 threading.get_ident(), 不是只查
    thread() 返回值。
    """
    media = life.get("media") or {}
    worker_ident = res.get("worker_ident")
    got = {k: (media.get(k) or {}).get("destroyed_ident")
           for k in ("session", "recorder", "videoFrameInput")}
    check(all(v is not None and v == worker_ident
              for v in got.values()),
          f"{label}: destroyed 信号记录媒体实际销毁线程 == "
          f"worker({worker_ident}): {got}")


# --------------------------------------------------------------------------
# 验证主流程
# --------------------------------------------------------------------------
def run(app, tmp: Path) -> None:
    from app.core import share_video as sv
    from PIL import Image, ImageChops, ImageStat

    imgs = make_test_images(tmp)
    print(f"测试临时目录: {tmp}")

    # ======================================================================
    print("\n[1] 时间轴(档位/片头片尾/转场/总帧数)")
    # ======================================================================
    check(sv.photo_duration_for_count(1) == 2.8
          and sv.photo_duration_for_count(5) == 2.8,
          "照片数 1-5 → 单张 2.8s")
    check(sv.photo_duration_for_count(6) == 2.2
          and sv.photo_duration_for_count(12) == 2.2,
          "照片数 6-12 → 单张 2.2s")
    check(sv.photo_duration_for_count(13) == 1.8
          and sv.photo_duration_for_count(20) == 1.8,
          "照片数 13+ → 单张 1.8s")
    check(abs(sv.INTRO_SECONDS - 1.5) < 1e-12
          and abs(sv.OUTRO_SECONDS - 3.0) < 1e-12
          and abs(sv.TRANSITION_SECONDS - 0.35) < 1e-12,
          "片头 1.5s / 片尾 3.0s / 转场 0.35s 常量")

    for n, dur, expected_frames in [
            (1, 2.8, 219), (5, 2.8, 513), (6, 2.2, 479),
            (12, 2.2, 812), (13, 1.8, 711), (20, 1.8, 1016)]:
        tl = sv.build_timeline(n)
        check(tl.photo_duration == dur and tl.total_frames == expected_frames
              and tl.intro_frames == 45 and tl.outro_frames == 90,
              f"{n} 张: 单张 {dur}s, 总帧数 {tl.total_frames}="
              f"{expected_frames} (总时长 {tl.total_seconds:.2f}s), "
              f"片头 {tl.intro_frames} 帧 / 片尾 {tl.outro_frames} 帧")

    tl1 = sv.build_timeline(1)
    check(abs(tl1.total_seconds - 7.3) < 1e-9 and tl1.total_frames == 219,
          "1 张总时长 7.3s → 219 帧(无转场重叠)")
    kinds1 = [sv.plan_frame(tl1, f).kind for f in range(tl1.total_frames)]
    check(kinds1.count("intro") == 45 and kinds1.count("photo") == 84
          and kinds1.count("outro") == 90
          and kinds1.count("transition") == 0,
          "1 张: 片头45 + 照片84 + 片尾90, 无照片间转场")
    check(sv.plan_frame(tl1, 0).kind == "intro"
          and sv.plan_frame(tl1, 44).kind == "intro"
          and sv.plan_frame(tl1, 45).kind == "photo"
          and sv.plan_frame(tl1, 128).kind == "photo"
          and sv.plan_frame(tl1, 129).kind == "outro"
          and sv.plan_frame(tl1, 218).kind == "outro",
          "1 张帧边界: 片头 0-44 / 照片 45-128 / 片尾 129-218")
    check(abs(sv.plan_frame(tl1, 45).progress - 0.0) < 1e-9
          and abs(sv.plan_frame(tl1, 87).progress - 0.5) < 1e-6
          and sv.plan_frame(tl1, 128).progress > 0.98,
          "照片进度从 0 推进到 ~1")

    tl2 = sv.build_timeline(2)
    check(abs(tl2.total_seconds - 9.75) < 1e-9 and tl2.total_frames == 293,
          "2 张: 1.5+2*2.8-0.35+3.0=9.75s, 9.75*30=292.5 → 四舍五入 293 帧")
    sp = tl2.photo_spans
    check(abs((sp[0].end - sp[1].start) - 0.35) < 1e-9
          and abs(sp[1].start - 3.95) < 1e-9,
          "相邻照片转场重叠 0.35s (照片2 从 3.95s 开始交叉淡化)")
    plans2 = [sv.plan_frame(tl2, f) for f in range(tl2.total_frames)]
    trans2 = [(f, p) for f, p in enumerate(plans2) if p.kind == "transition"]
    alphas = [p.alpha for _, p in trans2]
    check(10 <= len(trans2) <= 11
          and abs(len(trans2) / sv.FPS - 0.35) <= 1.0 / sv.FPS,
          f"转场帧数 {len(trans2)} ≈ 0.35s*30fps={0.35 * sv.FPS:.1f}")
    check(alphas and all(0.0 < a < 1.0 for a in alphas)
          and all(alphas[i] < alphas[i + 1] for i in range(len(alphas) - 1)),
          f"转场 alpha 单调 0→1 (首 {alphas[0]:.3f}, 末 {alphas[-1]:.3f})")
    check(plans2[trans2[0][0] - 1].kind == "photo"
          and plans2[trans2[-1][0] + 1].kind == "photo"
          and plans2[trans2[-1][0] + 1].photo_index == 1,
          "转场前后均为照片帧, 转场后进入照片2")
    check(sum(1 for p in plans2 if p.kind == "intro") == 45
          and sum(1 for p in plans2 if p.kind == "outro") == 90
          and sum(1 for p in plans2 if p.kind == "photo")
          + len(trans2) == 293 - 45 - 90,
          "2 张帧分类计数自洽")

    # ======================================================================
    print("\n[2] 单帧尺寸 + EXIF 方向正确(竖拍不横躺)")
    # ======================================================================
    with Image.open(imgs["exif6"]) as im:
        check(im.size == (1200, 800) and im.getexif().get(0x0112) == 6,
              "测试图: 原始像素 1200x800 横躺 + EXIF Orientation=6")
    pil_exif = sv.load_photo_rgb(imgs["exif6"])
    check(pil_exif.size == (800, 1200),
          f"load_photo_rgb 转正后尺寸 {pil_exif.size} == (800, 1200)")
    check(near(pil_exif.getpixel((100, 600)), (30, 60, 220), 12)
          and near(pil_exif.getpixel((700, 600)), (220, 40, 40), 12),
          "转正后左半=原图下半(蓝), 右半=原图上半(红)")

    mat_exif = [mk_material(imgs["exif6"], taken_at="2026-05-01 08:00:00",
                            cn="测试鸟", displayable=True, eff_code="SP1",
                            photo_id=1)]
    comp = sv.FrameComposer(mat_exif, top_species=[
        {"code": "SP1", "cn": "测试鸟", "count": 1}])
    frame = comp.render_photo(0, 0.0)
    check(frame.width() == 1080 and frame.height() == 1920,
          f"合成照片帧尺寸 {frame.width()}x{frame.height()} == 1080x1920")
    pil = qimage_to_pil(frame)
    # 采样行避开 V3.2 底部渐变影响区(渐变从 block_top-280 开始)
    for y, tag in ((900, "中上"), (1100, "中下")):
        left = pil.getpixel((200, y))
        right = pil.getpixel((880, y))
        check(near(left, (30, 60, 220), 12) and near(right, (220, 40, 40), 12),
              f"EXIF 竖拍正向({tag}): 左蓝 {left} / 右红 {right} (未横躺)")
    comp.close()

    # ======================================================================
    print("\n[3] 模糊背景 + 前景合成")
    # ======================================================================
    comp = sv.FrameComposer([mk_material(imgs["square"], displayable=False)],
                            top_species=[])
    pil = qimage_to_pil(comp.render_photo(0, 0.0))
    fg_checks = [
        ((270, 690), (200, 40, 50), "左上"),
        ((810, 690), (40, 160, 210), "右上"),
        ((270, 1230), (50, 180, 80), "左下"),
        ((810, 1230), (230, 190, 40), "右下"),
        ((540, 960), (210, 30, 160), "中心"),
    ]
    for (x, y), rgb, label in fg_checks:
        got = pil.getpixel((x, y))
        check(near(got, rgb, 4),
              f"前景保留{label}原色 {rgb} 实测 {got} (不裁/不改色/不加滤镜)")
    bg_samples = [pil.getpixel((x, y)) for y in (80, 160, 240, 320)
                  for x in range(40, 1080, 80)]
    check(len(set(bg_samples)) >= 20,
          f"背景非纯色(顶部采样 {len(bg_samples)} 点, 不同颜色 "
          f"{len(set(bg_samples))})")
    mid = pil.getpixel((540, 200))
    check(60 < mid[0] < 180 and 60 < mid[1] < 150 and 70 < mid[2] < 190,
          f"背景经高斯模糊(左右色块边界混合色 {mid})")
    lp = pil.getpixel((100, 200))
    rp = pil.getpixel((980, 200))
    # y=200 out ↔ 源 y=93.75: 左渐变≈(214,92,36), 右渐变≈(68,113,205)
    check(near(lp, (214, 92, 36), 40) and near(rp, (68, 113, 205), 40),
          f"背景左右近似原色且被放大铺满 (左 {lp} / 右 {rp})")
    comp.close()

    comp = sv.FrameComposer([mk_material(imgs["landscape"], displayable=False)],
                            top_species=[])
    pil = qimage_to_pil(comp.render_photo(0, 0.0))
    c = pil.getpixel((540, 960))
    check(near(c, (200, 30, 200), 4),
          f"横图前景完整显示保留中心色块 {c}")
    top_samples = {pil.getpixel((x, y))
                   for y in range(40, 600, 60)
                   for x in (40, 500, 1040)}
    check(len(top_samples) >= 8,
          f"横图上下留白区域=放大模糊背景({len(top_samples)} 种采样色)")
    comp.close()

    # V3 根因回归: 背景与前景同源对齐 + 边缘羽化, 不再有水平硬分界
    comp = sv.FrameComposer([mk_material(imgs["seam"], displayable=False)],
                            top_species=[])
    pil = qimage_to_pil(comp.render_photo(0, 0.0))
    comp.close()
    check(near(pil.getpixel((540, 700)), (230, 100, 40), 6)
          and near(pil.getpixel((540, 960)), (25, 60, 110), 6)
          and near(pil.getpixel((540, 1200)), (230, 100, 40), 6),
          "接缝测试图前景原色: 上/下橙, 中蓝")
    top_bg = pil.getpixel((540, 540))
    bottom_bg = pil.getpixel((540, 1380))
    check(near(top_bg, (230, 100, 40), 8)
          and near(bottom_bg, (230, 100, 40), 8),
          f"模糊背景与前景同源对齐(上留白 {top_bg} / 下留白 {bottom_bg} "
          f"= 照片上/下橙, 非旧 V2 cover 中部的蓝)")

    def _row_jump(im, y):
        a = ImageStat.Stat(im.crop((0, y - 1, 1080, y))).mean
        b = ImageStat.Stat(im.crop((0, y, 1080, y + 1))).mean
        return sum(abs(x - z) for x, z in zip(a, b)) / 3.0

    top_jump = max(_row_jump(pil, y) for y in range(596, 605))
    bottom_jump = max(_row_jump(pil, y) for y in range(1316, 1325))
    check(top_jump < 6.0 and bottom_jump < 6.0,
          f"contain 上下边界无水平硬分界(跨 seam 行均值跳变: "
          f"上 {top_jump:.3f} / 下 {bottom_jump:.3f} < 6, "
          f"旧 V2 同图跳变 >100)")

    # ======================================================================
    print("\n[4] 缩放动态(中心锚点/约2%/缓入缓出)")
    # ======================================================================
    check(abs(sv.ease_in_out(0.0)) < 1e-12
          and abs(sv.ease_in_out(0.5) - 0.5) < 1e-12
          and abs(sv.ease_in_out(1.0) - 1.0) < 1e-12,
          "ease-in-out 端点/中点: 0→0, 0.5→0.5, 1→1")
    check(sv.ease_in_out(0.25) < 0.25 and sv.ease_in_out(0.75) > 0.75
          and abs(sv.ease_in_out(0.25) + sv.ease_in_out(0.75) - 1.0) < 1e-12,
          f"缓入缓出: ease(0.25)={sv.ease_in_out(0.25):.4f}<0.25, "
          f"ease(0.75)={sv.ease_in_out(0.75):.4f}>0.75, 对称")
    check(abs(sv.zoom_scale(0.0) - 1.0) < 1e-12
          and abs(sv.zoom_scale(1.0) - 1.02) < 1e-12
          and sv.zoom_scale(0.25) < sv.zoom_scale(0.5) < sv.zoom_scale(1.0),
          f"中心缩放倍率 1.0→1.02 (+2%): "
          f"{sv.zoom_scale(0.25):.4f} < {sv.zoom_scale(0.5):.4f} < "
          f"{sv.zoom_scale(1.0):.4f}")

    comp = sv.FrameComposer([mk_material(imgs["pattern"], displayable=False)],
                            top_species=[])
    frames_p = {p: qimage_to_pil(comp.render_photo(0, p))
                for p in (0.0, 0.25, 0.5, 0.75, 1.0)}
    center_vals = [frames_p[p].getpixel((540, 960)) for p in frames_p]
    check(all(near(c, (210, 30, 160), 4) for c in center_vals),
          f"中心锚点: 各进度中心像素保持原色 {center_vals}")
    ch_025, mean_025 = pil_diff(frames_p[0.0], frames_p[0.25])
    ch_050, mean_050 = pil_diff(frames_p[0.0], frames_p[0.5])
    ch_100, mean_100 = pil_diff(frames_p[0.0], frames_p[1.0])
    check(ch_025 > 10000 and ch_050 > ch_025 and ch_100 > ch_050,
          f"缩放随时间变化: 改变像素数 p0.25={ch_025}, p0.5={ch_050}, "
          f"p1.0={ch_100} 递增")
    check(mean_025 < mean_050 < mean_100,
          f"缩放幅度递增: mean_diff {mean_025:.3f} < {mean_050:.3f} < "
          f"{mean_100:.3f}")
    # 时间轴驱动的 render_frame 同样随时间变化
    tl = comp.timeline
    f45 = qimage_to_pil(comp.render_frame(45))
    f87 = qimage_to_pil(comp.render_frame(87))
    f128 = qimage_to_pil(comp.render_frame(128))
    ch1, mean1 = pil_diff(f45, f87)
    ch2, mean2 = pil_diff(f45, f128)
    check(mean1 > 0.05 and mean2 > mean1,
          f"render_frame 随时间缩放: 45→87 mean={mean1:.3f}, "
          f"45→128 mean={mean2:.3f}")
    comp.close()

    # ======================================================================
    print("\n[5] 转场混合(交叉淡化 0.35s / 无黑帧)")
    # ======================================================================
    mats_rb = [mk_material(imgs["red"], displayable=False),
               mk_material(imgs["blue"], displayable=False)]
    comp = sv.FrameComposer(mats_rb, top_species=[])
    tl = comp.timeline
    trans = [(f, sv.plan_frame(tl, f)) for f in range(tl.total_frames)
             if sv.plan_frame(tl, f).kind == "transition"]
    check(10 <= len(trans) <= 11, f"转场帧数 {len(trans)} ≈ 0.35s")
    f_mid, p_mid = min(trans, key=lambda x: abs(x[1].alpha - 0.5))
    f_before = trans[0][0] - 1
    f_after = trans[-1][0] + 1
    before = qimage_to_pil(comp.render_frame(f_before))
    mid_img = qimage_to_pil(comp.render_frame(f_mid))
    after = qimage_to_pil(comp.render_frame(f_after))
    check(near(before.getpixel((540, 960)), (220, 30, 30), 2),
          f"转场前帧={f_before} 纯前图红 {before.getpixel((540, 960))}")
    check(near(after.getpixel((540, 960)), (30, 60, 220), 2),
          f"转场后帧={f_after} 纯后图蓝 {after.getpixel((540, 960))}")
    a = p_mid.alpha
    exp = tuple((1.0 - a) * c1 + a * c2
                for c1, c2 in zip((220, 30, 30), (30, 60, 220)))
    got = mid_img.getpixel((540, 960))
    check(all(abs(g - e) <= 3 for g, e in zip(got, exp)),
          f"转场帧={f_mid} alpha={a:.3f}: 实测 {got} ≈ 期望 "
          f"({exp[0]:.1f}, {exp[1]:.1f}, {exp[2]:.1f}) = 前*(1-a)+后*a")
    # 单调淡出/淡入 + 无黑帧
    reds, blues, bright = [], [], []
    for f, _p in trans:
        rgb = qimage_to_pil(comp.render_frame(f)).getpixel((540, 960))
        reds.append(rgb[0])
        blues.append(rgb[2])
        bright.append(sum(rgb))
    check(all(reds[i] >= reds[i + 1] for i in range(len(reds) - 1))
          and all(blues[i] <= blues[i + 1] for i in range(len(blues) - 1)),
          f"前图淡出/后图淡入: R {reds[0]}→{reds[-1]}, B {blues[0]}→{blues[-1]}")
    check(min(bright) > 100,
          f"转场全程无黑帧(最暗像素亮度和 {min(bright)})")
    manual = qimage_to_pil(sv.blend_images(
        comp.render_photo(p_mid.prev_index, p_mid.prev_progress),
        comp.render_photo(p_mid.photo_index, p_mid.progress), p_mid.alpha))
    changed, mean = pil_diff(manual, mid_img)
    check(changed == 0,
          f"render_frame 与 blend_images(prev,next,alpha) 逐像素一致 "
          f"(差异像素 {changed})")
    comp.close()

    # ======================================================================
    print("\n[6] 片头片尾文字帧 + 照片字幕规则(鸟种名+日期)")
    # ======================================================================
    mats = [
        mk_material(imgs["landscape"], "2026-05-10 08:30:00", "白鹭", True,
                    "SP1", 1),
        mk_material(imgs["portrait"], "2025-12-01 09:00:00", "苍鹭", True,
                    "SP2", 2),
        mk_material(imgs["square"], "2026-01-15 10:00:00", "夜鹭", True,
                    "SP3", 3),
        mk_material(imgs["pattern"], "", "未知鸟", False, "", 4),
    ]
    top = [
        {"code": "SP1", "cn": "白鹭", "en": "", "sci": "", "count": 2},
        {"code": "SP2", "cn": "苍鹭", "en": "", "sci": "", "count": 1},
        {"code": "SP3", "cn": "夜鹭", "en": "", "sci": "", "count": 1},
        {"code": "SP4", "cn": "第四种", "en": "", "sci": "", "count": 1},
    ]
    check(sv.date_range_text(mats) == "2025-12-01 – 2026-05-10",
          f"日期范围取 taken_at 最小/最大: {sv.date_range_text(mats)}")
    check(sv.date_range_text([mk_material(imgs["landscape"],
                                          "2026-05-10 08:00:00")])
          == "2026-05-10"
          and sv.date_range_text([mk_material(imgs["landscape"], "")]) == "",
          "单日期显示单日; 无合法日期不显示")
    ic = sv.intro_content(mats, top, None)
    check(ic["title"] == "鸟影集" and ic["species"] == ["白鹭", "苍鹭", "夜鹭"]
          and ic["date_range"] == "2025-12-01 – 2026-05-10",
          f"片头内容: 默认标题「鸟影集」+ 前3鸟种 {ic['species']} + 日期范围")
    check(sv.caption_text(mats[0]) == "白鹭 · 2026-05-10"
          and sv.caption_text(mats[1]) == "苍鹭 · 2025-12-01",
          f"照片字幕同时含可靠鸟种名+有效日期: "
          f"{sv.caption_text(mats[0])!r}")
    check(sv.caption_text(mk_material(
              imgs["landscape"], "", "白鹭", True, "SP1", 5)) == "白鹭",
          "无有效日期时照片字幕仅显示鸟种名")
    check(sv.caption_text(mk_material(
              imgs["landscape"], "2026-05-10 08:30:00", "白鹭", False,
              "", 6)) == "2026-05-10",
          "无可靠鸟种(species_displayable=False)但有日期时仅显示日期")
    check(sv.caption_text(mats[3]) == ""
          and sv.caption_text(mk_material(
              imgs["landscape"], "", "未知鸟", False, "", 7)) == "",
          "无可靠鸟种且无有效日期时返回空串(不画字幕)")
    check(sv.caption_text(mk_material(
              imgs["landscape"], "2026-13-40 08:30:00", "白鹭", True,
              "SP1", 8)) == "白鹭",
          "无效 taken_at 日期不显示(仅鸟种名, 与 _valid_date 同口径)")
    check(sv.caption_spot_text({
              "province": "中国·上海", "spot_short": "南汇魔术林",
              "spot_name": "南汇魔术林湿地"}) == "中国·上海·南汇魔术林"
          and sv.caption_spot_text({
              "province": "中国·上海", "spot_name": "南汇魔术林湿地"})
          == "中国·上海·南汇魔术林湿地"
          and sv.caption_spot_text({"province": "中国·上海"}) == "中国·上海"
          and sv.caption_spot_text({"spot_short": "南汇魔术林"})
          == "南汇魔术林"
          and sv.caption_spot_text({}) == "",
          "鸟点行 = 省份·(简称优先/回落名称), 缺谁只给谁, 全缺返回空串")
    check(sv._caption_metrics("白鹭 · 2026-05-10", "中国·上海·南汇")[3]
          == 162.0
          and sv._caption_metrics("白鹭 · 2026-05-10")[3] == 114.0
          and sv._caption_metrics("", "中国·上海·南汇")[3] == 44.0,
          "三行块高: 鸟种+日期+鸟点 66+4+44+4+44=162; 两行 114; 仅鸟点 44")

    def _photo_rgb(theme_name):
        from PySide6.QtGui import QColor
        tc = sv.THEMES[theme_name]
        c = QColor(tc["title"] if theme_name == "dark" else tc["pill_fg"])
        return (c.red(), c.green(), c.blue())

    cream = _photo_rgb("light")
    cream_dark = _photo_rgb("dark")
    olive_light = (138, 148, 85)
    olive_dark = (168, 179, 110)
    # V3 文字色阶: 片头 鸟种 12% / 日期 26% 压暗; 照片页日期 18% / 鸟点 26%
    intro_sp_rgb = tone_rgb(cream, 0.12)
    intro_dt_rgb = tone_rgb(cream, 0.26)
    caption_dt_rgb = tone_rgb(cream, 0.18)
    caption_spot_rgb = tone_rgb(cream, 0.26)

    # ---- 片头 = 封面作品(照片底图 + 柔和遮罩 + 平面标题/鸟种/日期) ----
    intro_calls = []
    orig_prepare = sv._prepare_base_image

    def _spy_prepare(path, *args, **kwargs):
        intro_calls.append(str(path))
        return orig_prepare(path, *args, **kwargs)

    sv._prepare_base_image = _spy_prepare
    try:
        comp = sv.FrameComposer(mats, top, theme="light")
        intro = comp.render_intro()
    finally:
        sv._prepare_base_image = orig_prepare
    pil_i = qimage_to_pil(intro)
    check(intro.width() == 1080 and intro.height() == 1920,
          "片头帧尺寸 1080x1920")
    check(intro_calls == [str(mats[0]["path"])],
          f"片头复用第一张照片 _prepare_base_image: calls={intro_calls}")
    check(not near(pil_i.getpixel((5, 5)), (240, 239, 228), 20),
          f"片头不再是纯米白标题页(角落 {pil_i.getpixel((5, 5))})")
    cpx = pil_i.getpixel((540, 960))
    check(cpx[0] > 100 and cpx[2] > 100 and cpx[1] < 70,
          f"片头封面保留第一张照片画面(中心洋红块经遮罩后 {cpx})")
    intro_top = {pil_i.getpixel((x, y))
                 for y in range(10, 420, 30) for x in range(10, 1080, 30)}
    check(len(intro_top) >= 8,
          f"片头封面背景非纯色(顶部采样 {len(intro_top)} 种颜色)")
    olive = count_near(pil_i, olive_light, 4)
    check(olive > 350,
          f"片头使用橄榄品牌色 #8A9455 (像素 {olive})")
    cream_n = count_near(pil_i, cream, 6)
    check(cream_n > 5000,
          f"片头遮罩上浅色文字可读(米白文字像素 {cream_n} > 5000)")
    intro_bands = text_bands_multi(
        pil_i, (0, 1180, 1080, 1680),
        [cream, intro_sp_rgb, intro_dt_rgb], 6, 6)
    check(len(intro_bands) == 3,
          f"片头三层平面文字: 标题/鸟种/日期范围 (bands={intro_bands})")
    if len(intro_bands) == 3:
        check(intro_bands[0][2] > intro_bands[1][2] > intro_bands[2][2],
              f"片头层级 标题({intro_bands[0][2]}px) > "
              f"鸟种({intro_bands[1][2]}px) > "
              f"日期({intro_bands[2][2]}px)")
        check(sum(cream) > sum(intro_sp_rgb) > sum(intro_dt_rgb),
              f"片头文字色阶 标题{cream} > 鸟种{intro_sp_rgb} > "
              f"日期{intro_dt_rgb} (平面降调, 无厚重阴影)")
    comp_plain = sv.FrameComposer(
        [mk_material(imgs["landscape"], "", "", False)], [],
        title="鸟影集")
    pil_plain = qimage_to_pil(comp_plain.render_intro())
    plain_bands = text_bands(pil_plain, (0, 1150, 1080, 1700), cream, 6, 6)
    check(len(plain_bands) == 1,
          f"片头无鸟种/无日期时仅剩余标题层 (bands={plain_bands})")
    ch, mean = pil_diff(pil_i, pil_plain)
    check(ch > 3000 and mean > 0.2,
          f"片头鸟种+日期来自素材内容(与空白素材差异像素 {ch}, "
          f"mean {mean:.3f})")
    comp_plain.close()
    tl = comp.timeline
    check(sv.plan_frame(tl, 0).kind == "intro"
          and sv.plan_frame(tl, tl.total_frames - 1).kind == "outro",
          "首帧=片头, 末帧=片尾")
    comp_alt = sv.FrameComposer(mats, top[:1], title="另一标题")
    pil_alt = qimage_to_pil(comp_alt.render_intro())
    ch, mean = pil_diff(pil_i, pil_alt)
    check(ch > 2000 and mean > 0.05,
          f"片头随标题/鸟种内容变化(差异像素 {ch}, mean {mean:.3f})")
    comp_alt.close()
    comp_dark = sv.FrameComposer(mats, top, theme="dark")
    pil_d = qimage_to_pil(comp_dark.render_intro())
    check(count_near(pil_d, olive_dark, 4) > 500,
          "深色主题橄榄品牌色 #A8B36E 出现")
    check(count_near(pil_d, cream_dark, 6) > 5000,
          "深色主题片头浅色文字可读(#F0EFE4)")
    ch, mean = pil_diff(pil_i, pil_d)
    check(ch > 10000 and mean > 0.05,
          f"浅/深主题片头配色不同(差异像素 {ch}, mean {mean:.3f})")
    comp_dark.close()

    # ---- 片尾 = 摄影作品署名卡: 柔焦暗化背景 + 左侧署名 + 右下品牌区 ----
    outro_calls = []
    outro_soft = []

    def _spy_prepare_o(path, *args, **kwargs):
        outro_calls.append(str(path))
        outro_soft.append(bool(kwargs.get("soft", False)))
        return orig_prepare(path, *args, **kwargs)

    comp_fb = sv.FrameComposer(mats[:1], top, logo_path="")
    sv._prepare_base_image = _spy_prepare_o
    try:
        outro = comp_fb.render_outro()
    finally:
        sv._prepare_base_image = orig_prepare
    pil_o = qimage_to_pil(outro)
    check(outro.width() == 1080 and outro.height() == 1920,
          "片尾帧尺寸 1080x1920")
    check(outro_calls == [str(mats[0]["path"])],
          f"片尾复用最后一张照片 _prepare_base_image: calls={outro_calls}")
    check(outro_soft == [True],
          f"片尾背景走柔焦分支 _prepare_base_image(soft=True): {outro_soft}")
    check(not near(pil_o.getpixel((5, 5)), (240, 239, 228), 20),
          f"片尾不再是纯米白底(角落 {pil_o.getpixel((5, 5))})")
    outro_top = {pil_o.getpixel((x, y))
                 for y in range(10, 480, 30) for x in range(10, 1080, 30)}
    check(len(outro_top) >= 8,
          f"片尾照片背景非纯色(顶部采样 {len(outro_top)} 种颜色)")
    last_calls = []

    def _spy_prepare_l(path, *args, **kwargs):
        last_calls.append(str(path))
        return orig_prepare(path, *args, **kwargs)

    comp_last = sv.FrameComposer([mats[0], mats[2]], top, logo_path="")
    sv._prepare_base_image = _spy_prepare_l
    try:
        pil_last = qimage_to_pil(comp_last.render_outro())
    finally:
        sv._prepare_base_image = orig_prepare
    check(last_calls == [str(mats[2]["path"])],
          f"多张照片时片尾背景取最后一张: calls={last_calls}")
    ch_last, mean_last = pil_diff(pil_o.crop((0, 0, 1080, 500)),
                                  pil_last.crop((0, 0, 1080, 500)))
    check(ch_last > 200000 and mean_last > 5.0,
          f"片尾背景随最后一张照片变化(顶部差异像素 {ch_last}, "
          f"mean {mean_last:.2f})")
    comp_last.close()
    base_o = qimage_to_pil(orig_prepare(imgs["landscape"]))
    stat_o = ImageStat.Stat(pil_o.crop((0, 0, 1080, 500)))
    stat_b = ImageStat.Stat(base_o.crop((0, 0, 1080, 500)))
    check(sum(stat_o.mean) > 60 and sum(stat_o.mean) < sum(stat_b.mean) * 0.65,
          f"片尾最后一张照片经柔焦+暗化压暗但仍可见 "
          f"(mean {sum(stat_o.mean) / 3:.1f} vs 底图 "
          f"{sum(stat_b.mean) / 3:.1f})")

    # ---- 片尾内容纯函数: 仅 title/creator/copyright_text/brand; 版权单源取名 ----
    oc = sv.outro_content("晨光观鸟记", "张三", "© 2026 张三")
    check(set(oc) == {"title", "creator", "copyright_text", "brand"}
          and oc["title"] == "晨光观鸟记" and oc["creator"] == "张三"
          and oc["copyright_text"] == "© 2026 张三"
          and oc["brand"] == "BirdTrace",
          f"outro_content 仅四字段(无宣传文案/二维码/元数据): {oc}")
    oc_empty = sv.outro_content(None, "", "")
    check(oc_empty == {"title": sv.DEFAULT_TITLE, "creator": "",
                       "copyright_text": "", "brand": "BirdTrace"},
          f"outro_content 空字段不硬编码创作者信息: {oc_empty}")
    check(sv.outro_credit_from_cp({
              "creator": " 张三 ", "copyright_notice": "© 2026 张三",
              "copyright_owner": "张三工作室", "credit_line": "摄影：张三",
              "rights_usage_terms": "仅个人观鸟记录"})
          == {"creator": "张三", "copyright_text": "© 2026 张三"}
          and sv.outro_credit_from_cp({
              "creator": "李四", "copyright_owner": "李四工作室",
              "credit_line": "摄影：李四"})
          == {"creator": "李四", "copyright_text": "李四工作室"}
          and sv.outro_credit_from_cp({
              "creator": "王五", "credit_line": "摄影：王五"})
          == {"creator": "王五", "copyright_text": "摄影：王五"}
          and sv.outro_credit_from_cp({})
          == {"creator": "", "copyright_text": ""},
          "版权说明优先级 copyright_notice→copyright_owner→credit_line; "
          "无字段返回空(不硬编码)")

    # ---- 片尾署名卡渲染: 标题随 title 变化; 创作者/版权显示与空字段收紧 ----
    outro_title_a = "晨光观鸟记"
    outro_title_b = "暮色观鸟记"
    outro_creator = "张三"
    outro_cp = "© 2026 张三"
    outro_mat = [mk_material(imgs["blue"], "", "", False, "", 41)]
    comp_oa = sv.FrameComposer(
        outro_mat, top, title=outro_title_a, creator=outro_creator,
        copyright_text=outro_cp, logo_path=imgs["logo"])
    comp_ob = sv.FrameComposer(
        outro_mat, top, title=outro_title_b, creator=outro_creator,
        copyright_text=outro_cp, logo_path=imgs["logo"])
    comp_o_creator_only = sv.FrameComposer(
        outro_mat, top, title=outro_title_a, creator=outro_creator,
        copyright_text="", logo_path=imgs["logo"])
    comp_o_cp_only = sv.FrameComposer(
        outro_mat, top, title=outro_title_a, creator="",
        copyright_text=outro_cp, logo_path=imgs["logo"])
    comp_o_title_only = sv.FrameComposer(
        outro_mat, top, title=outro_title_a, creator="",
        copyright_text="", logo_path=imgs["logo"])
    pil_oa = qimage_to_pil(comp_oa.render_outro())
    pil_ob = qimage_to_pil(comp_ob.render_outro())
    pil_oc = qimage_to_pil(comp_o_creator_only.render_outro())
    pil_op = qimage_to_pil(comp_o_cp_only.render_outro())
    pil_ot = qimage_to_pil(comp_o_title_only.render_outro())

    outro_info_box = (0, 1080, 1080, 1450)
    outro_secondary = tone_rgb(cream, 0.26)
    bands_full = text_bands_multi(
        pil_oa, outro_info_box, [cream, outro_secondary], 6, 4)
    bands_creator_only = text_bands_multi(
        pil_oc, outro_info_box, [cream, outro_secondary], 6, 4)
    bands_cp_only = text_bands_multi(
        pil_op, outro_info_box, [cream, outro_secondary], 6, 4)
    bands_title_only = text_bands_multi(
        pil_ot, outro_info_box, [cream, outro_secondary], 6, 4)
    check(len(bands_full) == 3
          and bands_full[0][2] > bands_full[1][2] > bands_full[2][2]
          and bands_full[0][0] < bands_full[1][0] < bands_full[2][0],
          f"片尾署名卡三层文字: 标题({bands_full[0][2] if bands_full else 0}px)"
          f" > 创作者({bands_full[1][2] if len(bands_full) > 1 else 0}px)"
          f" > 版权({bands_full[2][2] if len(bands_full) > 2 else 0}px) "
          f"(bands={bands_full})")
    check(len(bands_creator_only) == 2 and len(bands_cp_only) == 2
          and len(bands_title_only) == 1,
          f"片尾空字段不显示且布局收紧: 仅创作者/仅版权/都空 行数="
          f"{len(bands_creator_only)}/{len(bands_cp_only)}/"
          f"{len(bands_title_only)}")
    ch_ab, _m = pil_diff(pil_oa.crop(outro_info_box),
                         pil_ob.crop(outro_info_box))
    ch_creator, _m = pil_diff(pil_oa.crop(outro_info_box),
                              pil_oc.crop(outro_info_box))
    ch_cp, _m = pil_diff(pil_oa.crop(outro_info_box),
                         pil_op.crop(outro_info_box))
    check(ch_ab > 1000 and ch_creator > 500 and ch_cp > 300,
          f"片尾标题随 title 变化、创作者/版权来自字段(信息区差异像素 "
          f"标题={ch_ab}/创作者={ch_creator}/版权={ch_cp})")
    if len(bands_cp_only) == 2 and len(bands_full) == 3:
        check(bands_cp_only[1][0] < bands_full[2][0] - 40,
              f"无 creator 时版权说明紧跟标题下方(仅版权 y={bands_cp_only[1][0]}"
              f" < 完整版权 y={bands_full[2][0]})")

    # ---- 右下品牌区: 官方 logo(主路径) + BirdTrace, 贴近右下 ----
    comp_official = sv.FrameComposer(
        outro_mat, top, title=outro_title_a, creator=outro_creator,
        copyright_text=outro_cp)
    comp_explicit = sv.FrameComposer(
        outro_mat, top, title=outro_title_a, creator=outro_creator,
        copyright_text=outro_cp,
        logo_path=sv.assets_dir() / "brand" / "logo.png")
    comp_fallback = sv.FrameComposer(
        outro_mat, top, title=outro_title_a, creator=outro_creator,
        copyright_text=outro_cp, logo_path="")
    pil_off = qimage_to_pil(comp_official.render_outro())
    pil_expl = qimage_to_pil(comp_explicit.render_outro())
    pil_fb = qimage_to_pil(comp_fallback.render_outro())
    ch_same, _m = pil_diff(pil_off, pil_expl)
    diff_off = ImageChops.difference(pil_off, pil_fb).convert("L")
    bbox_off = diff_off.point(lambda v: 255 if v > 8 else 0).getbbox()
    check(not comp_official._load_logo_image().isNull() and ch_same == 0,
          "片尾品牌区主路径使用官方 logo 资产 assets/brand/logo.png")
    check(bbox_off is not None and bbox_off[0] >= 600
          and bbox_off[1] >= 1650 and bbox_off[2] <= 1080
          and bbox_off[3] <= 1920,
          f"官方 logo 位于右下区域(与矢量兜底差异仅限右下 bbox={bbox_off})")

    # 假 logo(纯橄榄 360x120) 像素/位置断言: 高≈48, 右下角(右边距≈80/下≈96)
    brand_region = (600, 1600, 1080, 1920)
    logo_mask = color_mask(pil_oa.crop(brand_region), olive_light, 4)
    lb = logo_mask.getbbox()
    brand_mask = color_mask(pil_oa.crop(brand_region), cream, 6)
    bb = brand_mask.getbbox()
    logo_box = (600 + lb[0], 1600 + lb[1], 600 + lb[2],
                1600 + lb[3]) if lb else None
    brand_box = (600 + bb[0], 1600 + bb[1], 600 + bb[2],
                 1600 + bb[3]) if bb else None
    check(logo_box is not None
          and 40 <= logo_box[3] - logo_box[1] <= 56
          and 130 <= logo_box[2] - logo_box[0] <= 158
          and logo_box[0] >= 600 and logo_box[2] < 900
          and abs(logo_box[3] - 1824) <= 6,
          f"片尾 logo 高约 48px 且位于右下(bbox={logo_box})")
    check(brand_box is not None
          and brand_box[3] - brand_box[1] <= 40
          and 950 <= brand_box[2] <= 1010
          and 1770 <= brand_box[3] <= 1840
          and (brand_box[2] - brand_box[0]) >= 100,
          f"片尾 BirdTrace 品牌字(~32px)横向排列贴近右下(bbox={brand_box})")
    check(brand_box is not None and bands_full
          and (brand_box[3] - brand_box[1]) < bands_full[0][2],
          "片尾品牌区尺寸克制, 小于标题字号")
    for c in (comp_oa, comp_ob, comp_o_creator_only, comp_o_cp_only,
              comp_o_title_only, comp_official, comp_explicit,
              comp_fallback):
        c.close()
    comp_fb.close()

    # ---- 照片页轻量信息: 构图感知 + 安全区/主体避让 + 两级文字 ----
    import json as _json
    tpl = sv.get_safe_zone_template()

    def _cap_box(layout, pad_x=30, pad_y=16):
        x1, y1, x2, y2 = layout.block_rect
        return (max(0, int(x1) - pad_x), max(0, int(y1) - pad_y),
                min(1080, int(x2) + 4), min(1920, int(y2) + pad_y))

    comp_yes = sv.FrameComposer(
        [mk_material(imgs["square"], cn="白鹭", displayable=True)],
        top_species=[])
    comp_no = sv.FrameComposer(
        [mk_material(imgs["square"], cn="白鹭", displayable=False)],
        top_species=[])
    comp_bd = sv.FrameComposer(
        [mk_material(imgs["square"], "2026-05-10 08:30:00", "白鹭", True)],
        top_species=[])
    comp_dt = sv.FrameComposer(
        [mk_material(imgs["square"], "2026-05-10 08:30:00", "", False)],
        top_species=[])
    comp_spot = sv.FrameComposer(
        [mk_material(imgs["square"], "2026-05-10 08:30:00", "白鹭", True,
                     province="中国·上海", spot_short="南汇魔术林")],
        top_species=[])
    pil_yes = qimage_to_pil(comp_yes.render_photo(0, 0.0))
    pil_no = qimage_to_pil(comp_no.render_photo(0, 0.0))
    pil_bd = qimage_to_pil(comp_bd.render_photo(0, 0.0))
    pil_dt = qimage_to_pil(comp_dt.render_photo(0, 0.0))
    pil_spot = qimage_to_pil(comp_spot.render_photo(0, 0.0))
    lay_yes = comp_yes.caption_layout(0)
    lay_no = comp_no.caption_layout(0)
    lay_bd = comp_bd.caption_layout(0)
    lay_dt = comp_dt.caption_layout(0)
    lay_spot = comp_spot.caption_layout(0)
    olive_yes = count_near(pil_yes, olive_light, 3)
    olive_no = count_near(pil_no, olive_light, 3)
    olive_bd = count_near(pil_bd, olive_light, 3)
    olive_dt = count_near(pil_dt, olive_light, 3)
    check(150 < olive_yes < 2000,
          f"仅鸟种: 轻量橄榄细饰条(像素 {olive_yes}, 非 104px 大胶囊)")
    check(olive_no == 0 and not lay_no.has_caption,
          f"无可靠鸟种且无日期不显示任何字幕/渐变(橄榄像素 {olive_no})")
    check(350 < olive_bd < 4000 and 100 < olive_dt < 2000,
          f"鸟种+日期 / 仅日期均绘制轻量信息, 无大圆角胶囊 "
          f"(橄榄像素 {olive_bd}/{olive_dt})")
    box_yes, box_bd, box_dt = (_cap_box(lay_yes), _cap_box(lay_bd),
                               _cap_box(lay_dt))
    cream_yes = count_near(pil_yes.crop(box_yes), cream, 6)
    cream_bd = count_near(pil_bd.crop(box_bd), cream, 6)
    date_dt = count_near(pil_dt.crop(box_dt), caption_dt_rgb, 6)
    check(cream_yes > 1000 and cream_bd > 1800 and date_dt > 400,
          f"字幕块内文字可读(主文字米白像素 仅鸟种={cream_yes}/"
          f"两者={cream_bd}; 次级日期色像素={date_dt})")
    check(count_near(pil_no.crop(box_bd), cream, 6) == 0,
          "无字幕时字幕区域无文字")
    bands_yes = text_bands_multi(pil_yes, box_yes, [cream], 6, 4)
    bands_bd = text_bands_multi(
        pil_bd, box_bd, [cream, caption_dt_rgb], 6, 4)
    bands_dt = text_bands_multi(
        pil_dt, box_dt, [caption_dt_rgb], 6, 4)
    check(len(bands_yes) == 1 and len(bands_bd) == 2
          and len(bands_dt) == 1,
          f"轻量两级排版: 仅鸟种/两者/仅日期 行数 "
          f"{len(bands_yes)}/{len(bands_bd)}/{len(bands_dt)}")
    if len(bands_bd) == 2 and len(bands_yes) == 1 and len(bands_dt) == 1:
        check(bands_bd[0][2] > bands_bd[1][2]
              and bands_yes[0][2] > bands_dt[0][2],
              f"照片文字层级 鸟种({bands_bd[0][2]}px高) > "
              f"日期({bands_bd[1][2]}px高)")
        check(bands_bd[0][0] < bands_bd[1][0],
              "鸟种名在日期上方(主次有序)")
    # V3 三行字幕: 鸟种/日期/鸟点都实际画出(各自颜色带), 块高 162 且底≤1600
    box_spot = _cap_box(lay_spot)
    spot_bands = text_bands_multi(
        pil_spot, box_spot, [cream, caption_dt_rgb, caption_spot_rgb], 6, 4)
    _sx1 = int(sv.CAPTION_TEXT_X) - 2
    _sx2 = 1080 - int(sv.CAPTION_MARGIN_X)
    _stop = lay_spot.block_top
    _sp_row = (max(0, _sx1), int(_stop), _sx2, int(_stop + 66))
    _dt_row = (max(0, _sx1), int(_stop + 70), _sx2, int(_stop + 114))
    _st_row = (max(0, _sx1), int(_stop + 118), _sx2, int(_stop + 162))
    _sp_px = count_near(pil_spot.crop(_sp_row), cream, 6)
    _dt_px = count_near(pil_spot.crop(_dt_row), caption_dt_rgb, 6)
    _st_px = count_near(pil_spot.crop(_st_row), caption_spot_rgb, 6)
    check(lay_spot.spot == "中国·上海·南汇魔术林"
          and abs(lay_spot.block_h - 162.0) < 1e-6
          and len(spot_bands) == 3
          and _sp_px > 400 and _dt_px > 150 and _st_px > 150,
          f"三行文字(鸟种/日期/鸟点)都画出: 块高={lay_spot.block_h}, "
          f"行带={spot_bands}, 行内文字像素 鸟种={_sp_px}/日期={_dt_px}/"
          f"鸟点={_st_px}")
    caption_zones_v3 = sv.caption_forbidden_rects(tpl, 1080, 1920)
    check(lay_spot.block_rect is not None
          and lay_spot.block_rect[3] <= 1600.0
          and abs(lay_spot.block_top - 1425.36) < 1e-4
          and all(not sv._rect_intersects(lay_spot.block_rect, z)
                  for z in caption_zones_v3),
          f"三行字幕块固定左下: top={lay_spot.block_top:.2f}≈1425.36, "
          f"底 {lay_spot.block_rect[3]:.2f}<=1600 "
          f"(下方遮挡区上沿 1599.36 上方, block={lay_spot.block_rect})")
    check(abs(lay_bd.block_top - 1473.36) < 1e-4
          and abs(lay_yes.block_top - 1521.36) < 1e-4
          and abs(lay_dt.block_top - 1543.36) < 1e-4
          and all(abs(e.block_rect[3] - 1587.36) < 1e-4
                  for e in (lay_yes, lay_bd, lay_dt, lay_spot))
          and not any(e.manual_adjust or e.moved or e.moved_up
                      for e in (lay_yes, lay_bd, lay_dt, lay_spot)),
          f"字幕固定左下(遮挡上沿1599.36-12-块高): 两行top="
          f"{lay_bd.block_top:.2f}≈1473.36 / 仅鸟种top="
          f"{lay_yes.block_top:.2f}≈1521.36 / 仅日期top="
          f"{lay_dt.block_top:.2f}≈1543.36 / 全部底≈1587.36; "
          f"无自动上移/manual_adjust")
    # 一律使用底部柔和渐变(与 demo 同款): 从 block_top-280 到画面底,
    # 其上方必须与无字幕帧逐像素一致(不再有围绕文字块的局部底纹带)
    grad_top_yes = max(0.0, lay_yes.block_top - 280.0)
    top_cut = max(0, int(math.floor(grad_top_yes)) - 1)
    far_ok = True
    if top_cut > 0:
        d_top = ImageChops.difference(
            pil_yes.crop((0, 0, 1080, top_cut)),
            pil_no.crop((0, 0, 1080, top_cut))).convert("L")
        far_ok = far_ok and sum(d_top.histogram()[1:]) == 0
    check(far_ok,
          f"底部柔和渐变从 block_top-280={grad_top_yes:.2f} 起: 其上方"
          f"<{top_cut} 像素逐像素不变(无局部底纹带)")
    py_bot = pil_yes.getpixel((900, 1900))
    pn_bot = pil_no.getpixel((900, 1900))
    check(sum(py_bot) < sum(pn_bot) * 0.8,
          f"底部柔和渐变延伸到画面底(底部 {py_bot} 暗于无字幕 {pn_bot})")
    py = pil_yes.getpixel((900, int(lay_yes.block_top
                                    + lay_yes.block_h / 2.0)))
    pn = pil_no.getpixel((900, int(lay_yes.block_top
                                   + lay_yes.block_h / 2.0)))
    check(sum(py) < sum(pn) * 0.92,
          f"底部柔和渐变保证字幕块可读(有字幕 {py} 暗于无字幕 {pn})")
    d_cap = ImageChops.difference(pil_yes.crop(box_yes),
                                  pil_no.crop(box_yes)).convert("L")
    changed_cap = sum(d_cap.histogram()[1:])
    check(changed_cap > 3000,
          f"字幕块区域产生文字+底部渐变差异(差异像素 {changed_cap})")
    d_date = ImageChops.difference(pil_bd.crop(box_bd),
                                   pil_yes.crop(box_bd)).convert("L")
    changed_date = sum(d_date.histogram()[1:])
    check(changed_date > 3000,
          f"照片加入日期后字幕区域产生差异(差异像素 {changed_date})")

    # 默认安全区模板下横/竖图字幕都固定左下同一位置(不再构图感知/避让主体)
    comp_lp = sv.FrameComposer(
        [mk_material(imgs["landscape"], "2026-05-10 08:30:00", "白鹭",
                     True)], top_species=[])
    comp_pt = sv.FrameComposer(
        [mk_material(imgs["portrait"], "2026-05-10 08:30:00", "白鹭",
                     True)], top_species=[])
    pil_lp = qimage_to_pil(comp_lp.render_photo(0, 0.0))
    pil_pt = qimage_to_pil(comp_pt.render_photo(0, 0.0))
    lay_lp = comp_lp.caption_layout(0)
    lay_pt = comp_pt.caption_layout(0)
    zones = sv.caption_forbidden_rects(tpl, 1080, 1920)
    lp_bands = text_bands_multi(
        pil_lp, _cap_box(lay_lp), [cream, caption_dt_rgb], 6, 4)
    pt_bands = text_bands_multi(
        pil_pt, _cap_box(lay_pt), [cream, caption_dt_rgb], 6, 4)
    check(len(lp_bands) == 2 and len(pt_bands) == 2
          and all(not sv._rect_intersects(lay_lp.block_rect, z) for z in zones)
          and all(not sv._rect_intersects(lay_pt.block_rect, z) for z in zones)
          and abs(lay_lp.block_top - 1473.36) < 1e-4
          and abs(lay_pt.block_top - 1473.36) < 1e-4
          and abs(lay_lp.block_rect[3] - 1587.36) < 1e-4
          and abs(lay_pt.block_rect[3] - 1587.36) < 1e-4
          and not lay_lp.moved and not lay_pt.moved
          and not lay_lp.manual_adjust and not lay_pt.manual_adjust,
          f"默认模板下横/竖图字幕都固定左下同一位置(不因构图移动): "
          f"横 {lay_lp.block_rect}, 竖 {lay_pt.block_rect}")
    tb_tpl = sv.make_safe_zone_template(
        "layout_probe_tb",
        {"top": [0.0, 0.0, 1.0, 0.085], "bottom": [0.0, 0.93, 1.0, 1.0]})
    comp_lp2 = sv.FrameComposer(
        [mk_material(imgs["landscape"], "2026-05-10 08:30:00", "白鹭",
                     True)], top_species=[], safe_zone_template=tb_tpl)
    comp_pt2 = sv.FrameComposer(
        [mk_material(imgs["portrait"], "2026-05-10 08:30:00", "白鹭",
                     True)], top_species=[], safe_zone_template=tb_tpl)
    comp_lp2.render_photo(0, 0.0)
    comp_pt2.render_photo(0, 0.0)
    lay_lp2 = comp_lp2.caption_layout(0)
    lay_pt2 = comp_pt2.caption_layout(0)
    exp_tb_top = 1920.0 * 0.93 - 12.0 - 114.0
    check((not lay_lp2.moved) and (not lay_pt2.moved)
          and (not lay_lp2.manual_adjust) and (not lay_pt2.manual_adjust)
          and abs(lay_lp2.block_top - exp_tb_top) < 1e-4
          and abs(lay_pt2.block_top - exp_tb_top) < 1e-4
          and abs(lay_lp2.block_rect[3] - (exp_tb_top + 114.0)) < 1e-4
          and abs(lay_pt2.block_top - lay_lp2.block_top) < 1e-6,
          f"安全区模板决定固定左下位置(横/竖一致, 不因构图变化): "
          f"top={lay_lp2.block_top:.2f}≈{exp_tb_top:.2f}, "
          f"bottom={lay_lp2.block_rect[3]:.2f} "
          f"<= {1920.0 * 0.93:.2f}")
    comp_lp2.close()
    comp_pt2.close()
    comp_lp.close()
    comp_pt.close()
    for c in (comp_yes, comp_no, comp_bd, comp_dt, comp_spot):
        c.close()
    comp.close()

    # ======================================================================
    print("\n[6b] 平台安全区配置 + 主体保护 + 导出前发布预览")
    # ======================================================================
    import json as _json

    # ---- 安全区配置机制: 内置初始参考模板(未验证) + 可自定义/JSON 载入 ----
    tpl = sv.get_safe_zone_template()
    check(tpl.key == sv.DEFAULT_SAFE_ZONE_KEY and tpl.verified is False
          and tpl.note == sv.SAFE_ZONE_NOTE
          and "初始参考" in tpl.note and "未经平台验证" in tpl.note,
          f"内置安全区模板=初始参考且未声称已验证 "
          f"(key={tpl.key}, verified={tpl.verified}, note={tpl.note})")
    region_keys = [r.key for r in tpl.regions]
    check(region_keys == ["top", "bottom", "bottom_left", "right"]
          and all(0.0 <= r.x1 < r.x2 <= 1.0
                  and 0.0 <= r.y1 < r.y2 <= 1.0 for r in tpl.regions),
          f"安全区四区域(顶部/底部/左下/右侧)坐标合法: {region_keys}")
    bl_rect = tpl.region("bottom_left").rect(1080, 1920)
    bt_rect = tpl.region("bottom").rect(1080, 1920)
    check(tpl.region("bottom_left").normalized()
          == (0.035, 0.833, 0.74, 0.925)
          and tpl.region("bottom").normalized() == (0.0, 0.917, 1.0, 1.0)
          and abs(bl_rect[1] - 1599.36) < 1e-6
          and abs(bl_rect[3] - 1776.0) < 1e-6
          and abs(bt_rect[1] - 1760.64) < 1e-6,
          f"内置模板坐标按实际截图修正: bottom_left y {bl_rect[1]:.2f}"
          f"→{bl_rect[3]:.0f}, bottom y {bt_rect[1]:.2f}→1920")
    caption_zones_v3 = sv.caption_forbidden_rects(tpl, 1080, 1920)
    check(caption_zones_v3 == [bl_rect, bt_rect]
          and len(tpl.forbidden_rects(1080, 1920)) == 4,
          f"字幕禁止矩形只取下方两块(bottom_left+bottom); "
          f"预览叠加层仍用全部四区 (caption={caption_zones_v3})")
    custom = sv.make_safe_zone_template(
        "custom_test",
        {"top": [0.0, 0.0, 1.0, 0.1], "right": [0.8, 0.4, 1.0, 0.8]},
        name="自定义", verified=False)
    check(custom.region("top").rect(1080, 1920) == (0.0, 0.0, 1080.0, 192.0)
          and custom.region("bottom") is None
          and custom.verified is False,
          "安全区配置机制: 可自定义顶部/右侧区域并换算为像素矩形")
    bad_rejected = True
    for bad_regions in ({"middle": [0, 0, 1, 1]},
                        {"top": [0.5, 0, 0.4, 1]}, {}):
        try:
            sv.make_safe_zone_template("bad", bad_regions)
            bad_rejected = False
        except ValueError:
            pass
    check(bad_rejected, "非法安全区配置被拒绝(未知区域/倒置坐标/空配置)")
    cfg = tmp / "safe_zones_test.json"
    cfg.write_text(_json.dumps({"templates": [{
        "key": "cfg_test", "name": "cfg", "verified": False,
        "regions": {"top": [0, 0, 1, 0.08], "bottom": [0, 0.92, 1, 1]}}]}),
        encoding="utf-8")
    loaded = sv.load_safe_zone_templates_file(cfg)
    check("cfg_test" in loaded
          and sv.get_safe_zone_template("cfg_test").region("bottom").rect(
              1080, 1920) == (0.0, 1766.4, 1080.0, 1920.0)
          and sv.get_safe_zone_template("cfg_test").verified is False,
          "安全区 JSON 配置文件可载入/注册(仍标未验证)")

    # ---- 安全区坐标换算: 归一化比例按实际画布宽高换算(不写死 1080x1920) ----
    forb_1080 = tpl.forbidden_rects(1080, 1920)
    forb_720 = sv.safe_zone_forbidden_rects(tpl, 720, 1280)
    forb_1920 = tpl.forbidden_rects(1920, 1080)
    exp_720 = [r.rect(720, 1280) for r in tpl.regions]
    exp_1920 = [r.rect(1920, 1080) for r in tpl.regions]
    check(len(forb_1080) == 4
          and forb_1080 == [r.rect(1080, 1920) for r in tpl.regions]
          and forb_720 == exp_720 and forb_1920 == exp_1920
          and forb_720[0][3] != forb_1080[0][3]
          and forb_1920[0][2] == 1920.0
          and forb_1920[2][0] != forb_1080[2][0],
          f"安全区坐标按实际画布换算: 720x1280 顶部={forb_720[0]}, "
          f"1920x1080 左下={forb_1920[2]}")

    # ---- 主体保护: 只读复用已有 box_json/eye_json + 与安全区联合避让 ----
    portrait_rect = sv._contain_geometry(800, 1200)
    base_mat = mk_material(imgs["portrait"], "2026-05-10 08:30:00", "白鹭",
                           True, "SP1", 20)
    check(sv.subject_protected_rects(base_mat, portrait_rect, 800, 1200) == [],
          "无 box_json/eye_json → 无主体保护数据")
    lower_box = dict(base_mat, box_json=_json.dumps([120, 936, 680, 1176]))
    prot = sv.subject_protected_rects(lower_box, portrait_rect, 800, 1200)
    check(len(prot) == 1 and prot[0][0] < 900.0
          and prot[0][3] > 1700.0 and prot[0][1] > 1300.0,
          f"box_json 像素框映射到画布主体保护矩形: {prot}")
    giant_box = dict(base_mat, box_json=_json.dumps([0, 0, 800, 1200]))
    check(sv.subject_protected_rects(giant_box, portrait_rect, 800, 1200)
          == [], "近似整图检测框不当作可靠主体定位")

    # 无主体数据: 默认模板下字幕固定左下, 底边=遮挡上沿-12, 不避让主体
    c_base = sv.FrameComposer([base_mat], top_species=[])
    pil_base = qimage_to_pil(c_base.render_photo(0, 0.0))
    lay_base = c_base.caption_layout(0)
    c_base.close()
    zones = sv.caption_forbidden_rects(tpl, 1080, 1920)
    base_bands = text_bands_multi(
        pil_base, _cap_box(lay_base), [cream, caption_dt_rgb], 6, 4)
    check((not lay_base.manual_adjust) and (not lay_base.moved)
          and lay_base.block_rect is not None
          and abs(lay_base.block_top - 1473.36) < 1e-4
          and abs(lay_base.block_rect[3] - 1587.36) < 1e-4
          and lay_base.forbidden_rects == tuple(zones)
          and all(not sv._rect_intersects(lay_base.block_rect, z)
                  for z in zones)
          and len(base_bands) == 2,
          f"字幕固定左下(遮挡上沿-12-块高)且底≤1600(block="
          f"{lay_base.block_rect}, top={lay_base.block_top:.2f}, "
          f"moved={lay_base.moved}, manual={lay_base.manual_adjust})")

    # 主体框仅记录、不参与字幕定位/不改变画面(顶部主体框)
    top_box = dict(base_mat, box_json=_json.dumps([120, 60, 680, 420]))
    c_nohint = sv.FrameComposer([base_mat], top_species=[],
                                safe_zone_template=tb_tpl)
    c_topbox = sv.FrameComposer([top_box], top_species=[],
                                safe_zone_template=tb_tpl)
    pil_nohint = qimage_to_pil(c_nohint.render_photo(0, 0.0))
    pil_topbox = qimage_to_pil(c_topbox.render_photo(0, 0.0))
    lay_nohint = c_nohint.caption_layout(0)
    lay_topbox = c_topbox.caption_layout(0)
    c_nohint.close()
    c_topbox.close()
    ch_top, _m = pil_diff(pil_nohint, pil_topbox)
    check(ch_top == 0
          and abs(lay_topbox.block_top - lay_nohint.block_top) < 1e-6
          and len(lay_topbox.subject_rects) == 1,
          f"顶部主体框仅记录不参与定位: 布局/画面与原布局一致"
          f"(差异像素 {ch_top}, top={lay_topbox.block_top:.2f})")

    # 下方主体框: 字幕仍固定左下(可压鸟框, 由用户决定构图), 鸟画面不被移动/裁切
    c_no = sv.FrameComposer([base_mat], top_species=[])
    c_box = sv.FrameComposer([lower_box], top_species=[])
    no_cap_mat = dict(lower_box, cn="", species_displayable=False,
                      taken_at="")
    c_nocap = sv.FrameComposer([no_cap_mat], top_species=[])
    pil_no2 = qimage_to_pil(c_no.render_photo(0, 0.0))
    pil_box = qimage_to_pil(c_box.render_photo(0, 0.0))
    pil_nocap = qimage_to_pil(c_nocap.render_photo(0, 0.0))
    lay_box = c_box.caption_layout(0)
    for c in (c_no, c_box, c_nocap):
        c.close()
    prot_rect = prot[0]
    check((not lay_box.manual_adjust) and (not lay_box.moved)
          and len(lay_box.subject_rects) == 1
          and all(abs(a - b) < 1e-6
                  for a, b in zip(lay_box.subject_rects[0], prot_rect))
          and abs(lay_box.block_top - 1473.36) < 1e-4
          and abs(lay_box.block_top - lay_base.block_top) < 1e-6
          and abs(lay_box.block_rect[3] - 1587.36) < 1e-4
          and lay_box.subject_overlap_area > 0,
          f"下方鸟框仅记录不参与定位: 字幕仍固定左下(block="
          f"{lay_box.block_rect}, 主体框={prot_rect}, 重叠面积="
          f"{lay_box.subject_overlap_area:.0f})")
    ch_box_effect, _m = pil_diff(pil_box, pil_no2)
    check(ch_box_effect == 0,
          f"主体框不改变成片画面(无框/有框同素材逐像素一致, 差异像素 "
          f"{ch_box_effect})")
    # 鸟主体画面未被移动/裁切: 渐变起点上方整幅照片与无字幕帧逐像素一致
    grad_top_box = max(0.0, lay_box.block_top - 280.0)
    top_cut2 = max(0, int(math.floor(grad_top_box)) - 1)
    photo_unchanged = True
    if top_cut2 > 0:
        dd = ImageChops.difference(
            pil_box.crop((0, 0, 1080, top_cut2)),
            pil_nocap.crop((0, 0, 1080, top_cut2))).convert("L")
        photo_unchanged = photo_unchanged and sum(dd.histogram()[1:]) == 0
    check(photo_unchanged,
          f"鸟主体画面未被移动/裁切(底部渐变起点 {grad_top_box:.2f} 上方"
          f"<{top_cut2} 整幅照片与无字幕帧差异 0)")

    # 隔离安全区验证主体不再影响字幕位置: 仅顶/底模板 + 下方主体框
    exp_tb_top = 1920.0 * 0.93 - 12.0 - 114.0
    c_box_tb = sv.FrameComposer([lower_box], top_species=[],
                                safe_zone_template=tb_tpl)
    c_box_tb.render_photo(0, 0.0)
    lay_box_tb = c_box_tb.caption_layout(0)
    c_box_tb.close()
    c_nohint_tb = sv.FrameComposer([base_mat], top_species=[],
                                   safe_zone_template=tb_tpl)
    c_nohint_tb.render_photo(0, 0.0)
    lay_nohint_tb = c_nohint_tb.caption_layout(0)
    c_nohint_tb.close()
    check((not lay_box_tb.manual_adjust) and (not lay_box_tb.moved)
          and abs(lay_box_tb.block_top - exp_tb_top) < 1e-4
          and abs(lay_box_tb.block_top - lay_nohint_tb.block_top) < 1e-6
          and abs(lay_box_tb.block_rect[3] - (exp_tb_top + 114.0)) < 1e-4,
          f"主体框不再改变字幕位置(隔离安全区): 无主体/有主体 top 均="
          f"{lay_box_tb.block_top:.2f}≈{exp_tb_top:.2f} "
          f"(block={lay_box_tb.block_rect})")

    # 眼点数据仅记录不参与定位: 字幕坐标与无眼点一致
    eye_mat = dict(base_mat, eye_json=_json.dumps([0.5, 0.85]))
    eye_prot = sv.subject_protected_rects(eye_mat, portrait_rect, 800, 1200)
    c_eye = sv.FrameComposer([eye_mat], top_species=[])
    c_eye.render_photo(0, 0.0)
    lay_eye = c_eye.caption_layout(0)
    c_eye.close()
    check(len(eye_prot) == 1 and eye_prot[0][1] < 1527.0 < eye_prot[0][3]
          and (not lay_eye.manual_adjust) and (not lay_eye.moved)
          and abs(lay_eye.block_top - lay_base.block_top) < 1e-6
          and abs(lay_eye.block_rect[3] - 1587.36) < 1e-4
          and len(lay_eye.subject_rects) == 1
          and all(abs(a - b) < 1e-6
                  for a, b in zip(lay_eye.subject_rects[0], eye_prot[0])),
          f"眼点保护数据仅记录不参与定位: 字幕固定左下不变(block="
          f"{lay_eye.block_rect}, 眼点框={eye_prot[0]})")

    # 主体框覆盖中上部也不触发人工调整: 字幕恒固定左下
    cover_box = dict(base_mat, box_json=_json.dumps([0, 0, 800, 960]))
    plan_fixed = sv.build_caption_layout_plan([cover_box])
    lay_fixed = plan_fixed.entry(0)
    check(not plan_fixed.needs_manual_adjust
          and plan_fixed.manual_adjust_indices == []
          and lay_fixed is not None and not lay_fixed.manual_adjust
          and not lay_fixed.moved
          and abs(lay_fixed.block_top - 1473.36) < 1e-4
          and abs(lay_fixed.block_rect[3] - 1587.36) < 1e-4
          and lay_fixed.subject_overlap_area > 0,
          f"主体框覆盖中上部也不触发人工调整: 字幕恒固定左下(top="
          f"{lay_fixed.block_top:.2f}, bottom={lay_fixed.block_rect[3]:.2f}, "
          f"manual={lay_fixed.manual_adjust})")

    # ---- 导出前预览: 同合成器 + 共享布局计划 + 平台叠加层/安全区参考 ----
    c_ref = sv.FrameComposer([base_mat], top_species=[])
    ref_img = c_ref.render_photo(0, 0.0)
    ref_layout = c_ref.caption_layout(0)
    c_ref.close()
    pub_plain_q = sv.build_publish_preview(
        [base_mat], overlay=False, show_safe_zone=False)
    pub_plain = qimage_to_pil(pub_plain_q)
    pil_ref = qimage_to_pil(ref_img)
    ch_ref, _m = pil_diff(pub_plain, pil_ref)
    check(pub_plain_q.width() == 1080 and pub_plain_q.height() == 1920
          and ch_ref == 0,
          f"导出前预览与成片同一合成器(无叠加层时逐像素一致, 差异 {ch_ref})")

    # 共享布局计划: 预览与成片消费同一 CaptionLayoutPlan, 帧逐像素一致
    plan_shared = sv.build_caption_layout_plan([base_mat])
    c_shared = sv.FrameComposer([base_mat], top_species=[],
                                layout_plan=plan_shared)
    shared_frame = qimage_to_pil(c_shared.render_photo(0, 0.0))
    c_shared.close()
    pub_shared = qimage_to_pil(sv.build_publish_preview(
        [base_mat], overlay=False, layout_plan=plan_shared))
    ch_shared, _m = pil_diff(shared_frame, pub_shared)
    check(plan_shared.template_verified is False
          and plan_shared.entries[0].block_rect == ref_layout.block_rect
          and ch_shared == 0,
          f"预览与成片共用同一份字幕布局结果(计划块="
          f"{plan_shared.entries[0].block_rect}, 帧差异 {ch_shared}, "
          f"模板 verified={plan_shared.template_verified} 仍标未验证)")
    # EXIF Orientation=6 照片: 计划读取头尺寸口径须与解码转正后一致
    plan_exif = sv.build_caption_layout_plan([mat_exif[0]])
    c_exif = sv.FrameComposer([mat_exif[0]], top_species=[])
    c_exif.render_photo(0, 0.0)
    lay_exif = c_exif.caption_layout(0)
    c_exif.close()
    check(plan_exif.entries[0].block_rect == lay_exif.block_rect
          and plan_exif.entries[0].subject_rects == lay_exif.subject_rects,
          f"布局计划与解码几何一致(含 EXIF 转正): 计划块="
          f"{plan_exif.entries[0].block_rect}, 解码块={lay_exif.block_rect}")

    pub_overlay = qimage_to_pil(sv.build_publish_preview(
        [base_mat], overlay=True, show_safe_zone=False))
    pub_zone = qimage_to_pil(sv.build_publish_preview(
        [base_mat], overlay=True, show_safe_zone=True))
    ch_ov, _m = pil_diff(pub_plain, pub_overlay)
    ch_zn, _m = pil_diff(pub_overlay, pub_zone)
    check(ch_ov > 20000 and ch_zn > 5000,
          f"平台叠加层/安全区提示改变预览像素(叠加层差异 {ch_ov}, "
          f"安全区提示差异 {ch_zn})")
    region_check = []
    for key in ("top", "right", "bottom_left", "bottom"):
        x1, y1, x2, y2 = tpl.region(key).rect(1080, 1920)
        box = (int(x1), int(y1), int(x2), int(y2))
        n = pil_diff(pub_plain.crop(box), pub_overlay.crop(box))[0]
        region_check.append((key, n > 0))
    check(all(ok for _k, ok in region_check),
          f"叠加层覆盖顶/底/左下/右侧四区域: {region_check}")
    # 安全区参考层只画轮廓+小角标, 不填充遮挡预览内容: 区域内部逐像素不变
    inner_boxes = {
        "top": (120, 40, 1040, 157),
        "bottom": (120, 1825, 1040, 1914),
        "bottom_left": (237, 1650, 779, 1756),
        "right": (1035, 894, 1070, 1573),
    }
    inner_changed = []
    for key, ibox in inner_boxes.items():
        n = pil_diff(pub_overlay.crop(ibox), pub_zone.crop(ibox))[0]
        inner_changed.append((key, n))
    check(all(n == 0 for _k, n in inner_changed),
          f"安全区参考层不填充/不遮挡预览内容(区域内部差异 {inner_changed})")
    custom_tpl = sv.make_safe_zone_template(
        "preview_top_only", {"top": [0.0, 0.0, 1.0, 0.1]})
    pub_custom = qimage_to_pil(sv.build_publish_preview(
        [base_mat], template=custom_tpl, overlay=True))
    pub_custom_plain = qimage_to_pil(sv.build_publish_preview(
        [base_mat], template=custom_tpl, overlay=False))
    rx1, ry1, rx2, ry2 = tpl.region("right").rect(1080, 1920)
    rbox = (int(rx1), int(ry1), int(rx2), int(ry2))
    ch_right = pil_diff(pub_custom_plain.crop(rbox),
                        pub_custom.crop(rbox))[0]
    check(ch_right == 0,
          "自定义安全区模板驱动叠加层位置(无右侧区域→不画右侧控件)")

    # ======================================================================
    print("\n[7] 真实 Qt 媒体对象正常完成编码 H.264 MP4(StoppedState / "
          "销毁线程 / 临时文件清理 / 回读时长 / 可删除 / 无音轨)")
    # ======================================================================
    enc_dir = tmp / "encode"
    enc_dir.mkdir(parents=True, exist_ok=True)
    out_path = enc_dir / "share.mp4"
    enc_mat = [mk_material(imgs["landscape"], "2026-05-10 08:30:00", "白鹭",
                           True, "SP1", 1)]
    enc_top = [{"code": "SP1", "cn": "白鹭", "en": "", "sci": "", "count": 1}]
    enc = sv.ShareVideoEncoder()
    ev = {"progress": [], "finished": [], "error": [], "cancelled": []}
    enc.progress.connect(lambda s, t: ev["progress"].append((s, t)))
    enc.finished.connect(lambda p: ev["finished"].append(p))
    enc.error.connect(lambda m: ev["error"].append(m))
    enc.cancelled.connect(lambda: ev["cancelled"].append(True))
    t0 = time.perf_counter()
    started = enc.start(enc_mat, out_path, top_species=enc_top)
    check(started, "ShareVideoEncoder.start 返回 True")
    done = pump_until(
        app, lambda: ev["finished"] or ev["error"] or ev["cancelled"], 30.0)
    elapsed = time.perf_counter() - t0
    check(done and ev["finished"] and not ev["error"] and not ev["cancelled"],
          f"编码完成无错误(耗时 {elapsed:.2f}s, finished={truncate(ev)})")
    check(ev["finished"] and ev["finished"][0] == str(out_path),
          f"finished 信号携带最终路径 {ev['finished'][:1]}")
    res = dict(enc.last_result or {})
    main_ident = threading.get_ident()
    check(res.get("state_stopped") is True
          and "StoppedState" in (res.get("state_history") or [])
          and res.get("stop_confirmed") is True
          and res.get("stop_timed_out") is False,
          f"正常完成: 已确认 StoppedState (state_stopped="
          f"{res.get('state_stopped')}, stop_confirmed="
          f"{res.get('stop_confirmed')}, stop_timed_out="
          f"{res.get('stop_timed_out')}, "
          f"state_history={res.get('state_history')})")
    check(res.get("cleanup_complete") is True
          and res.get("tmp_leftover") == ""
          and res.get("media_cleanup") == "detached",
          f"正常完成: 临时文件清理完成且走统一 detach 清理 "
          f"(cleanup_complete={res.get('cleanup_complete')}, "
          f"tmp_leftover={res.get('tmp_leftover')!r}, "
          f"media_cleanup={res.get('media_cleanup')!r})")
    check(res.get("worker_ident") is not None
          and res.get("worker_ident") != main_ident
          and res.get("thread_is_worker") is True
          and res.get("created_in_worker") is True
          and res.get("destroyed_in_worker") is True,
          f"独立 QThread: worker_ident={res.get('worker_ident')} != "
          f"main_ident={main_ident}; 媒体对象创建/使用/销毁均在 worker 线程")
    check(res.get("sent") == res.get("total") == 219,
          f"送帧数 {res.get('sent')}/{res.get('total')} == 219")
    prog = ev["progress"]
    check(len(prog) >= 150 and prog[-1] == (219, 219),
          f"进度回调 {len(prog)} 次, 末次 {prog[-1] if prog else None}")
    check(all(prog[i][0] < prog[i + 1][0] for i in range(len(prog) - 1)),
          "进度单调递增")
    check(not enc.is_running and enc.wait(100),
          "编码完成后线程已退出")
    life_ok = wait_lifecycle(app, enc)
    check_lifecycle_affinity(life_ok, res, main_ident, "正常完成")
    check_media_destroyed_signal(life_ok, res, "正常完成")

    raw = out_path.read_bytes() if out_path.exists() else b""
    check(len(raw) > 5000 and b"ftyp" in raw[:64],
          f"输出 MP4 有效(大小 {len(raw)} bytes, 含 ftyp)")
    check(b"moov" in raw and b"mdat" in raw,
          "MP4 含 moov/mdat box")
    check(b"avc1" in raw and b"avcC" in raw,
          "视频编码为 H.264 (avc1 采样描述 + avcC 配置)")
    check(b"soun" not in raw and b"mp4a" not in raw,
          "无音轨(无 soun handler / mp4a 采样描述)")
    part_path = enc_dir / "share.mp4.part.mp4"
    check(out_path.is_file() and not part_path.exists(),
          f"正常完成后临时 .part.mp4 已清理且成品存在 "
          f"(out={out_path.is_file()}, part={part_path.exists()})")

    # 先拷贝再立即删原文件(证明可删除), 回读拷贝后删拷贝
    copy_path = enc_dir / "readback_copy.mp4"
    shutil.copyfile(out_path, copy_path)
    try:
        out_path.unlink()
        del_original = True
    except Exception as e:
        del_original = False
        print("  删除原文件失败:", e)
    check(del_original, "编码输出 MP4 可立即删除")
    rb = readback_duration(app, copy_path)
    expected_ms = 219 / sv.FPS * 1000.0
    check(rb["error"] is None,
          f"QMediaPlayer 回读无错误: {rb['error']}")
    check(rb["duration_ms"] > 0
          and abs(rb["duration_ms"] - expected_ms) <= 150,
          f"回读时长 {rb['duration_ms']}ms ≈ 期望 {expected_ms:.0f}ms "
          f"(219 帧/30fps, 容差 ±150ms)")
    check(rb["audio_tracks"] in (0, None),
          f"QMediaPlayer 音轨数={rb['audio_tracks']} (0/不可用)")
    check(rb["video_tracks"] is None or rb["video_tracks"] >= 1,
          f"QMediaPlayer 视频轨数={rb['video_tracks']} >= 1")
    try:
        copy_path.unlink()
        del_copy = True
    except Exception as e:
        del_copy = False
        print("  删除回读拷贝失败:", e)
    check(del_copy, "回读拷贝可删除(无文件锁残留)")
    leftovers = list(enc_dir.iterdir())
    check(leftovers == [],
          f"成功编码后无临时文件残留(目录剩余 {[p.name for p in leftovers]})")

    # ======================================================================
    print("\n[8] 取消 + 临时文件清理")
    # ======================================================================
    canc_dir = tmp / "cancel"
    canc_dir.mkdir(parents=True, exist_ok=True)
    canc_out = canc_dir / "cancelled.mp4"
    canc_mats = [
        mk_material(imgs["square"], displayable=False, photo_id=1),
        mk_material(imgs["landscape"], displayable=False, photo_id=2),
    ]

    class _FakeLib:
        """最小假库: 验证 start_from_library 直接消费阶段1接口 + 版权单源。"""

        def __init__(self, mats):
            self.mats = mats
            self.calls = []
            self.cp = {"creator": " 测试作者 ",
                       "copyright_notice": "© 2026 测试作者",
                       "copyright_owner": "测试工作室"}

        def share_video_materials(self, photo_ids):
            self.calls.append(("materials", list(photo_ids)))
            ids = set(photo_ids)
            return [m for m in self.mats if m["photo_id"] in ids]

        def share_video_top_species(self, materials, limit=3):
            self.calls.append(("top", int(limit), len(materials)))
            return []

        def copyright_defaults_get(self):
            self.calls.append(("copyright",))
            return dict(self.cp)

    fake_lib = _FakeLib(canc_mats)
    # start_from_library 内部从版权单源取名并透传给 start(...)
    start_probe = {}
    orig_start_method = sv.ShareVideoEncoder.start

    def _spy_start(self, materials, output_path, **kw):
        start_probe.update(kw)
        return False

    sv.ShareVideoEncoder.start = _spy_start
    try:
        enc_probe = sv.ShareVideoEncoder()
        probe_started = enc_probe.start_from_library(fake_lib, [1, 2], canc_out)
    finally:
        sv.ShareVideoEncoder.start = orig_start_method
    check(probe_started is False
          and ("copyright",) in fake_lib.calls
          and start_probe.get("creator") == "测试作者"
          and start_probe.get("copyright_text") == "© 2026 测试作者",
          f"start_from_library 从版权单源取 creator/copyright_text 并透传 "
          f"(creator={start_probe.get('creator')!r}, "
          f"copyright_text={start_probe.get('copyright_text')!r})")
    fake_lib.calls.clear()

    enc2 = sv.ShareVideoEncoder()
    ev2 = {"progress": [], "finished": [], "error": [], "cancelled": [],
           "cancel_called": False, "cancel_at": None, "cancel_t": None}
    enc2.progress.connect(lambda s, t, _e=enc2, _v=ev2: _on_cancel_progress(
        _e, _v, s, t))
    enc2.finished.connect(lambda p: ev2["finished"].append(p))
    enc2.error.connect(lambda m: ev2["error"].append(m))
    enc2.cancelled.connect(lambda: ev2["cancelled"].append(True))
    started2 = enc2.start_from_library(fake_lib, [1, 2], canc_out)
    check(started2, "取消用例 start_from_library 返回 True (2 张照片, 期望 293 帧)")
    check(("materials", [1, 2]) in fake_lib.calls
          and ("top", 3, 2) in fake_lib.calls
          and ("copyright",) in fake_lib.calls,
          f"start_from_library 消费阶段1接口+版权单源: materials + "
          f"share_video_top_species(limit=3) + copyright_defaults_get, "
          f"calls={fake_lib.calls}")
    got2 = pump_until(
        app, lambda: ev2["cancelled"] or ev2["error"] or ev2["finished"],
        12.0)
    check(ev2["cancel_called"] and ev2["cancel_at"] is not None,
          f"第 {ev2['cancel_at']} 帧后触发 cancel()")
    stop_after = (time.perf_counter() - ev2["cancel_t"]
                  if ev2["cancel_t"] is not None else None)
    check(got2 and ev2["cancelled"] and not ev2["error"]
          and not ev2["finished"],
          f"收到 cancelled 信号(非 error/finished), cancel 后 "
          f"{stop_after if stop_after is None else round(stop_after, 2)}s 收尾")
    last_sent = ev2["progress"][-1][0] if ev2["progress"] else 0
    check(0 < last_sent < 293,
          f"取消时已送 {last_sent} 帧 < 总帧数 293")
    check(stop_after is not None and stop_after < 3.0,
          f"取消停止耗时 {stop_after:.2f}s < 3s(未触发 7s 超时兜底)")
    res2 = dict(enc2.last_result or {})
    check(res2.get("cancelled") is True and res2.get("ok") is False
          and res2.get("sent") == last_sent
          and res2.get("sent") < res2.get("total"),
          f"last_result: cancelled, sent={res2.get('sent')}/"
          f"{res2.get('total')}")
    check(res2.get("worker_ident") not in (None, threading.get_ident())
          and res2.get("created_in_worker") is True
          and res2.get("destroyed_in_worker") is True,
          "取消路径媒体对象仍在 worker 线程创建/销毁")
    check(res2.get("state_stopped") is True
          and res2.get("stop_confirmed") is True
          and res2.get("stop_timed_out") is False
          and res2.get("cleanup_complete") is True
          and res2.get("tmp_leftover") == ""
          and res2.get("media_cleanup") == "detached",
          f"取消路径: 已确认 StoppedState, cleanup_complete=True, "
          f"tmp_leftover='', media_cleanup='detached' "
          f"(state_stopped={res2.get('state_stopped')}, "
          f"cleanup_complete={res2.get('cleanup_complete')}, "
          f"tmp_leftover={res2.get('tmp_leftover')!r}, "
          f"media_cleanup={res2.get('media_cleanup')!r})")
    check(not canc_out.exists(), "取消后不生成最终输出文件")
    left2 = list(canc_dir.iterdir())
    check(left2 == [],
          f"取消后临时 .part.mp4 已清理(目录剩余 {[p.name for p in left2]})")
    check(not enc2.is_running and enc2.wait(100),
          "取消后编码线程已退出")
    life_cancel = wait_lifecycle(app, enc2)
    check_lifecycle_affinity(life_cancel, res2, main_ident, "用户取消")
    check_media_destroyed_signal(life_cancel, res2, "用户取消")

    # ======================================================================
    print("\n[9] Watchdog 超时走 _begin_stop(停止流程) + 生命周期亲和性")
    # ======================================================================
    wd_dir = tmp / "watchdog"
    wd_dir.mkdir(parents=True, exist_ok=True)
    wd_out = wd_dir / "watchdog.mp4"
    orig_wd_ms = sv.WATCHDOG_TIMEOUT_MS
    orig_begin_stop = sv._EncodeWorker._begin_stop
    begin_calls = []

    def spy_begin_stop(self, reason, ok=True, cancelled=False):
        begin_calls.append((str(reason), bool(ok), bool(cancelled)))
        return orig_begin_stop(self, reason, ok=ok, cancelled=cancelled)

    sv._EncodeWorker._begin_stop = spy_begin_stop
    sv.WATCHDOG_TIMEOUT_MS = 1
    enc_wd = sv.ShareVideoEncoder()
    ev_wd = {"progress": [], "finished": [], "error": [], "cancelled": []}
    enc_wd.progress.connect(lambda s, t: ev_wd["progress"].append((s, t)))
    enc_wd.finished.connect(lambda p: ev_wd["finished"].append(p))
    enc_wd.error.connect(lambda m: ev_wd["error"].append(m))
    enc_wd.cancelled.connect(lambda: ev_wd["cancelled"].append(True))
    try:
        started_wd = enc_wd.start(enc_mat, wd_out, top_species=enc_top)
        check(started_wd,
              "Watchdog 用例: start 返回 True (WATCHDOG_TIMEOUT_MS=1)")
        got_wd = pump_until(
            app,
            lambda: (ev_wd["finished"] or ev_wd["error"]
                     or ev_wd["cancelled"]),
            15.0)
    finally:
        sv.WATCHDOG_TIMEOUT_MS = orig_wd_ms
        sv._EncodeWorker._begin_stop = orig_begin_stop
    check(got_wd and ev_wd["error"] and not ev_wd["finished"]
          and not ev_wd["cancelled"],
          f"Watchdog 超时→error 信号(非 finished/cancelled): "
          f"{truncate(ev_wd)}")
    check(any("编码进度超时" in str(m) for m in ev_wd["error"]),
          f"Watchdog 错误文案明确 ({ev_wd['error'][:1]})")
    res_wd = dict(enc_wd.last_result or {})
    check(res_wd.get("reason") == "watchdog_timeout"
          and res_wd.get("ok") is False
          and res_wd.get("cancelled") is False,
          f"stop_reason==watchdog_timeout, ok=False, cancelled=False "
          f"(reason={res_wd.get('reason')!r})")
    check(("watchdog_timeout", False, False) in begin_calls,
          f"Watchdog 走 _begin_stop('watchdog_timeout', ok=False) "
          f"(calls={begin_calls})")
    check(res_wd.get("state_stopped") is True
          and "StoppedState" in (res_wd.get("state_history") or []),
          f"recorder 进入 StoppedState "
          f"(state_history={res_wd.get('state_history')})")
    check(res_wd.get("stop_confirmed") is True
          and res_wd.get("stop_timed_out") is False
          and res_wd.get("cleanup_complete") is True
          and res_wd.get("tmp_leftover") == ""
          and res_wd.get("media_cleanup") == "detached",
          f"Watchdog 路径: 已确认 StoppedState, cleanup_complete=True, "
          f"tmp_leftover='', media_cleanup='detached' "
          f"(stop_confirmed={res_wd.get('stop_confirmed')}, "
          f"cleanup_complete={res_wd.get('cleanup_complete')}, "
          f"tmp_leftover={res_wd.get('tmp_leftover')!r}, "
          f"media_cleanup={res_wd.get('media_cleanup')!r})")
    check(0 <= int(res_wd.get("sent") or 0)
          < int(res_wd.get("total") or 0),
          f"超时停止时已送 {res_wd.get('sent')}/"
          f"{res_wd.get('total')} 帧(<总帧数)")
    wd_left = sorted(p.name for p in wd_dir.iterdir())
    check(not wd_out.exists()
          and list(wd_dir.glob("*.part.mp4")) == []
          and wd_left == [],
          f"Watchdog 超时后无 .part.mp4/成品残留 (剩余={wd_left})")
    check(not enc_wd.is_running and enc_wd.wait(100),
          "Watchdog 超时后编码线程已退出")
    life_wd = wait_lifecycle(app, enc_wd)
    check_lifecycle_affinity(life_wd, res_wd, main_ident, "Watchdog 超时")
    check_media_destroyed_signal(life_wd, res_wd, "Watchdog 超时")

    # ======================================================================
    print("\n[10] 停止超时兜底(STOP_TIMEOUT_MS)仍有效 "
          "[模拟: Fake Recorder/Session, 不进入 StoppedState]")
    # ======================================================================
    sim = {"vfi_calls": [], "recorder_calls": [], "delete_later": [],
           "destroyed": []}

    class _StuckRecorder(QObject):
        recorderStateChanged = Signal(object)
        errorOccurred = Signal(object, str)

        def __init__(self):
            super().__init__()
            self.stop_calls = 0
            self.state = "RecordingState"
            self.destroyed.connect(
                lambda *_: sim["destroyed"].append(
                    ("recorder", threading.get_ident())))

        def recorderState(self):
            return self.state

        def stop(self):
            self.stop_calls += 1   # 不进入 StoppedState, 等待 stop_timer

        def deleteLater(self):
            sim["delete_later"].append("recorder")
            return super().deleteLater()

    class _FakeSession(QObject):
        def __init__(self):
            super().__init__()
            self.vfi_calls = []
            self.destroyed.connect(
                lambda *_: sim["destroyed"].append(
                    ("session", threading.get_ident())))

        def setVideoFrameInput(self, v):
            self.vfi_calls.append(v)
            sim["vfi_calls"].append(v)

        def setRecorder(self, r):
            sim["recorder_calls"].append(r)

        def deleteLater(self):
            sim["delete_later"].append("session")
            return super().deleteLater()

    st_dir = tmp / "stop_timeout"
    st_dir.mkdir(parents=True, exist_ok=True)
    st_out = st_dir / "stuck.mp4"
    st_part = st_dir / "stuck.mp4.part.mp4"
    st_part.write_bytes(b"partial-bytes")
    orig_stop_ms = sv.STOP_TIMEOUT_MS
    sv.STOP_TIMEOUT_MS = 120
    try:
        w = sv._EncodeWorker([], [], str(st_out), "t", "light",
                             threading.Event())
        w._create_timers()
    finally:
        sv.STOP_TIMEOUT_MS = orig_stop_ms
    fake_rec = _StuckRecorder()
    fake_sess = _FakeSession()
    w.rec = fake_rec
    w.session = fake_sess
    w._t0 = time.perf_counter()
    got_done = {"n": 0}
    w.done.connect(lambda: got_done.__setitem__("n", got_done["n"] + 1))
    w._message = "编码进度超时"  # i18n:ok
    w._errors.append(w._message)
    w._begin_stop("watchdog_timeout", ok=False)
    check(w._stopping and not w._finished
          and fake_rec.stop_calls == 1
          and fake_sess.vfi_calls == [None],
          f"_begin_stop 先 setVideoFrameInput(None)+rec.stop(), 未立即结束 "
          f"(stop_calls={fake_rec.stop_calls}, vfi={fake_sess.vfi_calls}, "
          f"finished={w._finished})")
    check(fake_rec.state == "RecordingState" and not w._finished,
          "recorder 未进入 StoppedState 时不会把活动对象当已停止清理")
    fallback = pump_until(app, lambda: got_done["n"] > 0, 3.0)
    check(fallback and w._finished and w._stop_reason == "stop_timeout",
          f"停止超时兜底触发: reason={w._stop_reason!r} "
          f"message={w._message!r}")
    st_snap = {k: w.result.get(k)
               for k in ("reason", "ok", "state_stopped",
                         "stop_confirmed", "stop_timed_out",
                         "media_cleanup", "cleanup_complete",
                         "tmp_leftover", "message")}
    check(st_snap.get("reason") == "stop_timeout"
          and st_snap.get("ok") is False
          and st_snap.get("state_stopped") is False,
          f"兜底结果: reason=stop_timeout, ok=False, "
          f"state_stopped=False ({st_snap})")
    check(st_snap.get("stop_confirmed") is False
          and st_snap.get("stop_timed_out") is True
          and st_snap.get("media_cleanup") == "deleteLater",
          f"停止超时状态显式区分: stop_confirmed=False, "
          f"stop_timed_out=True, media_cleanup='deleteLater' ({st_snap})")
    check(st_snap.get("cleanup_complete") is True
          and st_snap.get("tmp_leftover") == "",
          f"停止超时临时文件清理结果: cleanup_complete=True, "
          f"tmp_leftover='' ({st_snap})")
    check(sim["recorder_calls"] == [] and sim["vfi_calls"] == [None],
          f"超时清理未把活动 Recorder 当已停止对象 detach: "
          f"setRecorder calls={sim['recorder_calls']}, "
          f"setVideoFrameInput calls={sim['vfi_calls']}")
    check(sorted(sim["delete_later"]) == ["recorder", "session"],
          f"超时清理通过 deleteLater 销毁 Fake 媒体对象: "
          f"{sim['delete_later']}")
    check(len(sim["destroyed"]) == 2
          and all(ident == main_ident for _, ident in sim["destroyed"]),
          f"Fake 媒体对象经 deleteLater 实际销毁(直接调用场景在线程 "
          f"{main_ident} 事件循环): {sim['destroyed']}")
    st_left = sorted(p.name for p in st_dir.iterdir())
    check(not st_out.exists() and not st_part.exists() and st_left == [],
          f"停止超时兜底清理 .part.mp4/不产生成品 (剩余={st_left})")
    w.deleteLater()
    pump(app, 50)
    print("  [未验证] 真实 QMediaRecorder 在 stop 后拒绝进入 StoppedState 的"
          "系统级行为当前环境未复现; 本节为 Fake 模拟, 不代表真实验证。")

    # ======================================================================
    print("\n[10b] 停止超时资源处置: Fake 媒体 + 真实 QThread deleteLater "
          "+ 活动 Recorder 占用临时文件")
    print("      [模拟] Recorder/Session/VideoFrameInput 为 Fake QObject; "
          "真实 QThread 与 deleteLater 生命周期")
    # ======================================================================
    st2_dir = tmp / "stop_timeout_thread"
    st2_dir.mkdir(parents=True, exist_ok=True)
    st2_out = st2_dir / "stuck_thread.mp4"
    st2_part = st2_out.with_name(st2_out.name + sv.PART_SUFFIX)
    sim2 = {
        "set_vfi_calls": [],
        "set_recorder_calls": [],
        "delete_later": [],
        "destroyed": [],
        "stop_calls": 0,
        "record_calls": 0,
        "lock_fh": None,
    }

    class _FakeTimerVfi(QObject):
        readyToSendVideoFrame = Signal()

        def deleteLater(self):
            sim2["delete_later"].append("videoFrameInput")
            return super().deleteLater()

        def sendVideoFrame(self, frame):
            return False

    class _FakeTimerSession(QObject):
        def deleteLater(self):
            sim2["delete_later"].append("session")
            return super().deleteLater()

        def setVideoFrameInput(self, v):
            sim2["set_vfi_calls"].append(
                "None" if v is None else "videoFrameInput")

        def setRecorder(self, r):
            sim2["set_recorder_calls"].append(
                "None" if r is None else "recorder")

    class _FakeTimerRecorder(QObject):
        recorderStateChanged = Signal(object)
        errorOccurred = Signal(object, str)

        def __init__(self, tmp_path, holder):
            super().__init__()
            self._tmp_path = tmp_path
            self._holder = holder

        def recorderState(self):
            return "RecordingState"

        def record(self):
            sim2["record_calls"] += 1
            # 进入停止流程(模拟 watchdog/外部停止), 但不发出 StoppedState
            self._holder["worker"]._begin_stop(
                "watchdog_timeout", ok=False)

        def stop(self):
            sim2["stop_calls"] += 1
            # 模拟活动 Recorder 仍占用 .part.mp4: 写入并保持句柄打开
            self._tmp_path.parent.mkdir(parents=True, exist_ok=True)
            self._tmp_path.write_bytes(b"active-recorder-still-writing")
            if sim2["lock_fh"] is None:
                sim2["lock_fh"] = open(self._tmp_path, "r+b")

        def deleteLater(self):
            sim2["delete_later"].append("recorder")
            return super().deleteLater()

    holder = {}
    orig_create_media = sv._EncodeWorker._create_media

    def fake_create_media(worker):
        holder["worker"] = worker
        sess = _FakeTimerSession()
        rec = _FakeTimerRecorder(worker._tmp_path, holder)
        vfi = _FakeTimerVfi()
        sess.setRecorder(rec)
        sess.setVideoFrameInput(vfi)
        for label, obj in (("session", sess),
                           ("recorder", rec),
                           ("videoFrameInput", vfi)):
            obj.destroyed.connect(
                lambda *_, _l=label: sim2["destroyed"].append(
                    (_l, threading.get_ident())))
        return sess, rec, vfi

    orig_stop_ms2 = sv.STOP_TIMEOUT_MS
    sv.STOP_TIMEOUT_MS = 120
    sv._EncodeWorker._create_media = fake_create_media
    enc_st = sv.ShareVideoEncoder()
    ev_st = {"finished": [], "error": [], "cancelled": []}
    enc_st.finished.connect(lambda p: ev_st["finished"].append(p))
    enc_st.error.connect(lambda m: ev_st["error"].append(m))
    enc_st.cancelled.connect(lambda: ev_st["cancelled"].append(True))
    try:
        started_st = enc_st.start(enc_mat, st2_out, top_species=enc_top)
        check(started_st,
              "停止超时(线程)用例: start 返回 True (Fake 媒体)")
        got_st = pump_until(
            app,
            lambda: (ev_st["finished"] or ev_st["error"]
                     or ev_st["cancelled"]),
            10.0)
        res_st = dict(enc_st.last_result or {})
        check(got_st and ev_st["error"] and not ev_st["finished"]
              and not ev_st["cancelled"],
              f"停止超时(线程) → error 信号 (非 finished/cancelled): "
              f"{truncate(ev_st)}")
        check("停止编码超时" in str((res_st.get("message") or ""))
              and "临时文件清理失败" in str((res_st.get("message") or "")),
              f"停止超时(线程)错误信息含超时与临时文件残留: "
              f"{res_st.get('message')!r}")
        check(res_st.get("reason") == "stop_timeout"
              and res_st.get("ok") is False
              and res_st.get("cancelled") is False
              and res_st.get("state_stopped") is False
              and res_st.get("stop_confirmed") is False
              and res_st.get("stop_timed_out") is True,
              f"停止超时(线程)状态: reason=stop_timeout, ok=False, "
              f"state_stopped=False, stop_confirmed=False, "
              f"stop_timed_out=True (state_history="
              f"{res_st.get('state_history')})")
        check(res_st.get("media_cleanup") == "deleteLater"
              and res_st.get("destroyed_in_worker") is True,
              f"停止超时(线程)媒体处置: media_cleanup=deleteLater, "
              f"destroyed_in_worker=True "
              f"({res_st.get('media_cleanup')!r}, "
              f"{res_st.get('destroyed_in_worker')})")
        check(res_st.get("cleanup_complete") is False
              and res_st.get("tmp_leftover") == str(st2_part),
              f"临时文件被活动 Recorder 占用→明确报告未清理: "
              f"cleanup_complete={res_st.get('cleanup_complete')}, "
              f"tmp_leftover={res_st.get('tmp_leftover')!r}")
        check(any("临时文件清理失败" in str(e)
                  for e in (res_st.get("errors") or [])),
              f"临时文件删除失败已记录在 errors: "
              f"{[e for e in (res_st.get('errors') or []) if '临时文件清理失败' in str(e)][:1]}")
        check(sim2["stop_calls"] == 1 and sim2["record_calls"] == 1,
              f"Fake recorder stop/record 调用次数: "
              f"stop={sim2['stop_calls']}, record={sim2['record_calls']}")
        check(sim2["set_vfi_calls"] == ["videoFrameInput", "None"],
              f"仅 _begin_stop detach 一次 videoFrameInput(超时清理未重复): "
              f"{sim2['set_vfi_calls']}")
        check(sim2["set_recorder_calls"] == ["recorder"],
              f"超时清理未调用 session.setRecorder(None): "
              f"{sim2['set_recorder_calls']}")
        check(sorted(sim2["delete_later"])
              == ["recorder", "session", "videoFrameInput"],
              f"超时清理对 3 个媒体对象调用 deleteLater: "
              f"{sim2['delete_later']}")
        worker_ident_st = res_st.get("worker_ident")
        check(len(sim2["destroyed"]) == 3
              and {l for l, _ in sim2["destroyed"]}
              == {"session", "recorder", "videoFrameInput"}
              and all(ident == worker_ident_st and ident != main_ident
                      for _, ident in sim2["destroyed"]),
              f"destroyed 信号记录媒体实际销毁线程==worker("
              f"{worker_ident_st})!=main({main_ident}): "
              f"{sim2['destroyed']}")
        st2_left = sorted(p.name for p in st2_dir.iterdir())
        check(st2_part.exists() and not st2_out.exists()
              and st2_left == [st2_part.name],
              f"残留 .part.mp4 仍在原路径且未生成成品 (剩余={st2_left})")
        check(not enc_st.is_running and enc_st.wait(100),
              "停止超时(线程)用例: 编码线程已退出")
        holder.clear()   # 释放 holder 对 worker 的引用, 让 QThread 包装对象被销毁
        life_st = wait_lifecycle(app, enc_st)
        check_lifecycle_affinity(life_st, res_st, main_ident,
                                 "停止超时(Fake媒体/真实QThread)")
        check_media_destroyed_signal(life_st, res_st,
                                     "停止超时(Fake媒体/真实QThread)")
    finally:
        sv.STOP_TIMEOUT_MS = orig_stop_ms2
        sv._EncodeWorker._create_media = orig_create_media
        fh = sim2.get("lock_fh")
        if fh is not None:
            try:
                fh.close()
            except Exception:
                pass
            sim2["lock_fh"] = None
        try:
            if st2_part.exists():
                st2_part.unlink()
        except Exception:
            pass
        holder.clear()
    check(not st2_part.exists() and not st2_out.exists()
          and list(st2_dir.iterdir()) == [],
          f"释放占用后残留临时文件可清理 (剩余="
          f"{sorted(p.name for p in st2_dir.iterdir())})")

    # ======================================================================
    print("\n[11] 编码输出路径不覆盖保护(目标文件已存在)")
    # ======================================================================
    ow_dir = tmp / "no_overwrite"
    ow_dir.mkdir(parents=True, exist_ok=True)
    ow_out = ow_dir / "existing.mp4"
    ow_original = b"ORIGINAL-EXISTING-FILE-KEEP-ME-INTACT"
    ow_out.write_bytes(ow_original)
    ow_part = ow_out.with_name(ow_out.name + sv.PART_SUFFIX)
    enc_ow = sv.ShareVideoEncoder()
    ev_ow = {"progress": [], "finished": [], "error": [], "cancelled": []}
    enc_ow.progress.connect(lambda s_, t_: ev_ow["progress"].append((s_, t_)))
    enc_ow.finished.connect(lambda p: ev_ow["finished"].append(p))
    enc_ow.error.connect(lambda m: ev_ow["error"].append(m))
    enc_ow.cancelled.connect(lambda: ev_ow["cancelled"].append(True))
    started_ow = enc_ow.start(enc_mat, ow_out, top_species=enc_top)
    check(started_ow, "不覆盖用例: start 返回 True")
    got_ow = pump_until(
        app,
        lambda: (ev_ow["finished"] or ev_ow["error"]
                 or ev_ow["cancelled"]),
        30.0)
    res_ow = dict(enc_ow.last_result or {})
    check(got_ow and ev_ow["error"] and not ev_ow["finished"]
          and not ev_ow["cancelled"],
          f"目标已存在→error 信号(非 finished/cancelled): "
          f"{truncate(ev_ow)}")
    check(res_ow.get("ok") is False and res_ow.get("reason") == "completed",
          f"编码器返回失败 (ok={res_ow.get('ok')}, "
          f"reason={res_ow.get('reason')!r})")
    check(any("已存在" in str(m) and "拒绝覆盖" in str(m)
              for m in ev_ow["error"]),
          f"错误信息明确拒绝覆盖: {ev_ow['error'][:1]}")
    check(ow_out.read_bytes() == ow_original,
          f"原存在文件内容未被覆盖/破坏(大小 {len(ow_original)} bytes)")
    ow_left = sorted(p.name for p in ow_dir.iterdir())
    check(not ow_part.exists() and ow_left == [ow_out.name],
          f"无临时文件残留/无伪装成品 (剩余={ow_left})")
    check(res_ow.get("cleanup_complete") is True
          and res_ow.get("tmp_leftover") == "",
          f"不覆盖用例 cleanup_complete=True, tmp_leftover='' "
          f"({res_ow.get('cleanup_complete')}, "
          f"{res_ow.get('tmp_leftover')!r})")
    check(not enc_ow.is_running and enc_ow.wait(100),
          "不覆盖用例: 编码线程已退出")
    life_ow = wait_lifecycle(app, enc_ow)
    check(res_ow.get("destroyed_in_worker") is True,
          "不覆盖用例: 媒体对象仍在 worker 线程销毁")
    check_media_destroyed_signal(life_ow, res_ow, "目标已存在拒绝覆盖")

    # ======================================================================
    print("\n[12] 目标在检查后出现(竞态): lexists 假阴性 → "
          "os.rename 抛 FileExistsError 且不覆盖")
    # ======================================================================
    race_dir = tmp / "check_then_appear"
    race_dir.mkdir(parents=True, exist_ok=True)
    race_out = race_dir / "appearing.mp4"
    race_part = race_out.with_name(race_out.name + sv.PART_SUFFIX)
    race_original = b"CREATED-BY-OTHER-TASK-AFTER-LEXISTS-CHECK"
    race_state = {"out": str(race_out), "fabricated": False,
                  "rename_calls": []}
    orig_lexists = os.path.lexists
    orig_rename = os.rename

    def race_lexists(path):
        p_ = str(path)
        if p_ == race_state["out"] and not race_state["fabricated"]:
            race_state["fabricated"] = True
            # 模拟 lexists(out) 返回 False(检查时不存在)后, 其他任务在
            # os.rename 之前创建了目标文件
            race_out.write_bytes(race_original)
            return False
        return orig_lexists(path)

    def race_rename(src, dst):
        try:
            return orig_rename(src, dst)
        except Exception as e:
            race_state["rename_calls"].append(
                (str(src), str(dst), type(e).__name__,
                 getattr(e, "winerror", None), getattr(e, "errno", None)))
            raise

    os.path.lexists = race_lexists
    os.rename = race_rename
    enc_race = sv.ShareVideoEncoder()
    ev_race = {"progress": [], "finished": [], "error": [], "cancelled": []}
    enc_race.progress.connect(
        lambda s_, t_: ev_race["progress"].append((s_, t_)))
    enc_race.finished.connect(lambda p: ev_race["finished"].append(p))
    enc_race.error.connect(lambda m: ev_race["error"].append(m))
    enc_race.cancelled.connect(lambda: ev_race["cancelled"].append(True))
    try:
        started_race = enc_race.start(
            enc_mat, race_out, top_species=enc_top)
        check(started_race, "竞态用例: start 返回 True")
        got_race = pump_until(
            app,
            lambda: (ev_race["finished"] or ev_race["error"]
                     or ev_race["cancelled"]),
            30.0)
    finally:
        os.path.lexists = orig_lexists
        os.rename = orig_rename
    res_race = dict(enc_race.last_result or {})
    check(race_state["fabricated"] is True,
          "竞态用例: lexists(out) 检查时返回 False 并立即创建 out(模拟竞态)")
    check(got_race and ev_race["error"] and not ev_race["finished"]
          and not ev_race["cancelled"],
          f"检查后出现→error 信号(非 finished/cancelled): "
          f"{truncate(ev_race)}")
    check(res_race.get("ok") is False,
          f"检查后出现: 编码器返回失败 (ok={res_race.get('ok')})")
    check(any("已存在" in str(m) and "拒绝覆盖" in str(m)
              for m in ev_race["error"]),
          f"检查后出现: 错误信息明确拒绝覆盖: {ev_race['error'][:1]}")
    check(race_out.read_bytes() == race_original,
          f"检查后出现: 竞态创建的原文件字节未被覆盖/破坏"
          f"(大小 {len(race_original)} bytes)")
    race_left = sorted(p.name for p in race_dir.iterdir())
    check(not race_part.exists() and race_left == [race_out.name],
          f"检查后出现: 无 .part.mp4 残留/无伪装成品 (剩余={race_left})")
    rename_to_out = [c for c in race_state["rename_calls"]
                     if c[1] == str(race_out)]
    check(len(rename_to_out) == 1
          and rename_to_out[0][0] == str(race_part)
          and rename_to_out[0][2] == "FileExistsError"
          and rename_to_out[0][3] == 183,
          f"检查后出现: os.rename(tmp, out) 真实抛 FileExistsError "
          f"[WinError 183] 且未覆盖: {rename_to_out}")
    check(bool(rename_to_out)
          and Path(rename_to_out[0][0]).parent
          == Path(rename_to_out[0][1]).parent == race_dir,
          f"检查后出现: tmp 与 out 同目录 (tmp={race_part.name}, "
          f"out={race_out.name})")
    check(res_race.get("cleanup_complete") is True
          and res_race.get("tmp_leftover") == "",
          f"检查后出现: cleanup_complete=True, tmp_leftover='' "
          f"({res_race.get('cleanup_complete')}, "
          f"{res_race.get('tmp_leftover')!r})")
    check(not enc_race.is_running and enc_race.wait(100),
          "竞态用例: 编码线程已退出")
    life_race = wait_lifecycle(app, enc_race)
    check(res_race.get("destroyed_in_worker") is True,
          "竞态用例: 媒体对象仍在 worker 线程销毁")
    check_media_destroyed_signal(life_race, res_race,
                                 "目标检查后出现拒绝覆盖")


def _on_cancel_progress(enc, ev, sent: int, total: int) -> None:
    ev["progress"].append((sent, total))
    if not ev["cancel_called"] and sent >= 15:
        ev["cancel_called"] = True
        ev["cancel_at"] = sent
        ev["cancel_t"] = time.perf_counter()
        enc.cancel()


def truncate(ev) -> str:
    return (f"finished={bool(ev['finished'])}, error={ev['error'][:1]}, "
            f"cancelled={bool(ev['cancelled'])}")


def settle_before_exit() -> None:
    import time as _time
    try:
        app = QApplication.instance()
        if app is not None:
            t0 = _time.time()
            while _time.time() - t0 < 0.3:
                app.processEvents()
        gc.collect()
    except Exception:
        pass


def ensure_offscreen_fonts() -> None:
    """offscreen 平台在精简 PySide6 环境里 QFontDatabase 可能为空(无系统
    字体库), 导致文字全画成方框。注册系统字体供文字帧断言走真实字形;
    真实 Windows 平台本身有字体, 此步骤不生效。"""
    from PySide6.QtGui import QFontDatabase
    try:
        if len(QFontDatabase.families()) > 0:
            return
    except Exception:
        return
    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf", "segoeui.ttf",
                 "seguisb.ttf"):
        p = fonts_dir / name
        if p.is_file():
            QFontDatabase.addApplicationFont(str(p))


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="bt_share_video_verify_"))
    try:
        app = QApplication.instance() or QApplication(
            ["verify_share_video_compose.py"])
        ensure_offscreen_fonts()
        run(app, tmp)
    finally:
        settle_before_exit()
        shutil.rmtree(tmp, ignore_errors=True)
        check(not tmp.exists(), f"临时测试目录已删除: {tmp}")
    print()
    if FAILED["v"]:
        print("FAILED")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
