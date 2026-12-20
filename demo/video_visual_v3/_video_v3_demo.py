# -*- coding: utf-8 -*-
"""视频视觉 V3 demo（只出效果图/短视频预览，不改正式实现）。

拟定 V3 版式（基于上一版左下文字块，只做两处改动）：
  1) 文字块整体上移到平台左下遮挡区上方（仍左下对齐，橄榄竖条+柔和底部渐变）；
  2) 文字块新增第三行「鸟点」（与分享卡同源：城市/省 · 鸟点简称）。
其余（全屏摄影氛围、模糊延展背景、主体尺度、构图）完全沿用上一版，不做改动。

用法:
  python -X utf8 data/_video_v3_demo.py [--owl 草鸮原图路径]
输出: D:/tmp2/_rc1_fix_evidence/video_visual_v3/
"""
import os
import sys
import subprocess
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(r"D:/tmp2/_rc1_fix")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import (QImage, QPainter, QColor, QLinearGradient, QBrush,
                           QFontMetrics)
from PySide6.QtCore import Qt, QRectF

from app.core import share_video as SV
from app.core.sharecard import THEMES, _font

OUT = Path(r"D:/tmp2/_rc1_fix_evidence/video_visual_v3")
OUT.mkdir(parents=True, exist_ok=True)

SAMPLE = Path(r"D:/tmp2/_rc1_fix_evidence/eval_aes/imgs")

W, H = SV.WIDTH, SV.HEIGHT

# ---- 拟定版式常量（demo 提议；与正式实现无关）----
CAP_MARGIN_X = 84.0
CAP_ACCENT_W = 6.0
CAP_TEXT_X = CAP_MARGIN_X + CAP_ACCENT_W + 22.0
SPECIES_H = 66.0
SMALL_H = 44.0
GAP = 4.0
BLOCK_H = SPECIES_H + GAP + SMALL_H + GAP + SMALL_H   # 162 (鸟种/日期/鸟点 三行)
OCC_TOP = 1600.0      # 实际截图测得: 平台左下遮挡区上沿 ≈1600(1080x1920 画布)
LIFT_GAP = 12.0       # 文字块底距遮挡区上沿的留白
BLOCK_TOP = OCC_TOP - LIFT_GAP - BLOCK_H              # 1426


def _compose_base(path):
    return SV._prepare_base_image_layers_with_size(path)


def _paint_caption(p: QPainter, block_top: float, species: str, day: str,
                   spot: str, theme_name: str = "light"):
    """上一版风格的三行左下文字块（上移到遮挡区上方）。"""
    theme = THEMES[theme_name]
    cream = SV._on_photo_text_color(theme_name, theme)
    date_color = SV._tone_color(cream, 0.18)
    spot_color = SV._tone_color(cream, 0.26)
    accent = QColor(theme["pinyin"])
    max_w = float(W) - CAP_TEXT_X - CAP_MARGIN_X

    # 底部柔和渐变（与上一版同款：从文字块上方 280px 起雾，底部渐暗）
    grad_top = max(0.0, block_top - 280.0)
    grad_span = max(1.0, float(H) - grad_top)
    t_top = SV._clamp01((block_top - grad_top) / grad_span)
    t_bot = min(0.999, max(t_top + 0.01,
                           (block_top + BLOCK_H - grad_top) / grad_span))
    grad = QLinearGradient(0.0, grad_top, 0.0, float(H))
    grad.setColorAt(0.0, QColor(14, 14, 11, 0))
    grad.setColorAt(t_top, QColor(14, 14, 11, 94))
    grad.setColorAt(t_bot, QColor(14, 14, 11, 150))
    grad.setColorAt(1.0, QColor(14, 14, 11, 176))
    p.fillRect(QRectF(0.0, grad_top, float(W), float(H) - grad_top),
               QBrush(grad))

    # 橄榄竖条（从鸟种行顶到末行底）
    bar_top = block_top + 8.0
    bar_bottom = block_top + BLOCK_H - 8.0
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(accent)
    p.drawRoundedRect(QRectF(CAP_MARGIN_X, bar_top, CAP_ACCENT_W,
                             max(4.0, bar_bottom - bar_top)),
                      CAP_ACCENT_W / 2.0, CAP_ACCENT_W / 2.0)

    y = block_top
    # 鸟种
    sp_rect = QRectF(CAP_TEXT_X, y, max_w, SPECIES_H)
    y += SPECIES_H + GAP
    # 日期
    dt_rect = QRectF(CAP_TEXT_X, y, max_w, SMALL_H)
    y += SMALL_H + GAP
    # 鸟点
    st_rect = QRectF(CAP_TEXT_X, y, max_w, SMALL_H)

    def _draw(rect, text, size, weight, color, sha, off):
        if not text:
            return
        p.setFont(_font(size, weight))
        fm = p.fontMetrics()
        disp = text
        if fm.horizontalAdvance(disp) > max_w:
            disp = fm.elidedText(disp, Qt.TextElideMode.ElideRight, int(max_w))
        SV._draw_text_shadowed(
            p, rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            disp, color, shadow_alpha=sha, offset=off)

    _draw(sp_rect, species, 48, 600, cream, 55, (1.5, 2.0))
    _draw(dt_rect, day, 30, 400, date_color, 45, (1.0, 1.5))
    _draw(st_rect, spot, 30, 400, spot_color, 45, (1.0, 1.5))


def render_proposed(path, species, day, spot, theme_name="light"):
    base, rect, iw, ih = _compose_base(path)
    out = QImage(W, H, QImage.Format.Format_RGB888)
    out.fill(QColor(THEMES[theme_name]["bg"]))
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    SV._draw_photo_zoom(p, base, 1.0)
    _paint_caption(p, BLOCK_TOP, species, day, spot, theme_name)
    p.end()
    return out


def render_current(material):
    """当前 rc.4 实现的效果（对照用）。"""
    comp = SV.FrameComposer([material], top_species=None)
    try:
        img = comp.render_photo(0, 0.0)
        layout = comp.caption_layout(0)
        return img, layout
    finally:
        comp.close()


def write_clip(path, species, day, spot, out_mp4, seconds=2.5, fps=30):
    """把提议版式渲成短视频预览（中心 1.0→1.02 缓慢推近）。"""
    import imageio_ffmpeg
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    n = int(seconds * fps)
    base, rect, iw, ih = _compose_base(path)
    theme_name = "light"
    cmd = [ff, "-y", "-loglevel", "error", "-f", "rawvideo",
           "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps),
           "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "20", "-pix_fmt", "yuv420p", str(out_mp4)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(n):
        progress = i / max(1, n - 1)
        scale = SV.zoom_scale(progress)
        img = QImage(W, H, QImage.Format.Format_RGB888)
        img.fill(QColor(THEMES[theme_name]["bg"]))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        SV._draw_photo_zoom(p, base, scale)
        _paint_caption(p, BLOCK_TOP, species, day, spot, theme_name)
        p.end()
        img = img.convertToFormat(QImage.Format.Format_RGB888)
        bpl = img.bytesPerLine()
        raw = bytes(img.constBits())
        if bpl != W * 3:
            raw = b"".join(raw[r * bpl:r * bpl + W * 3]
                           for r in range(H))
        proc.stdin.write(raw)
    proc.stdin.close()
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg rc={rc}")


def _make_square(src, dst):
    from PIL import Image
    im = Image.open(src).convert("RGB")
    w, h = im.size
    s = min(w, h)
    x = (w - s) // 2
    y = (h - s) // 2
    im.crop((x, y, x + s, y + s)).save(dst, quality=95)
    return dst


def main():
    argv = sys.argv[1:]
    owl = None
    if "--owl" in argv:
        owl = Path(argv[argv.index("--owl") + 1])

    app = QApplication([])  # noqa: F841 （QPainter 字体需要）

    cases = []
    if owl is not None and owl.is_file():
        cases.append(("00_owl", str(owl), "草鸮", "2026-12-12",
                      "上海 · 南汇魔术林"))
    # 本轮没有草鸮原图时的替补：用户作品站样片
    cases.append((
        "01_landscape", str(SAMPLE / "d70e3370bb6cb39e6c7e0ce5d96b49a629ab5fe1.1920.webp"),
        "斑文鸟", "2026-11-07", "浙江 · 西溪湿地"))
    cases.append((
        "02_portrait", str(SAMPLE / "0eccfeda7fa20a21cd3e3317b29a24bf141fc583.1920.webp"),
        "普通翠鸟", "2026-12-10", "北京 · 圆明园"))
    sq = OUT / "_square_src.jpg"
    _make_square(str(SAMPLE / "be141f35375f83cb147bb8d872d6f959be014e90.1920.webp"), str(sq))
    cases.append(("03_square", str(sq), "黄腰太阳鸟", "2026-10-17", "上海 · 南汇魔术林"))

    tpl = SV.get_safe_zone_template()
    for name, path, species, day, spot in cases:
        img = render_proposed(path, species, day, spot)
        img.save(str(OUT / f"{name}_v3_proposed.png"))
        # 与当前 rc.4 对照
        mat = {"path": path, "species_displayable": True, "cn": species,
               "taken_at": day, "box_json": "", "eye_json": ""}
        cur, layout = render_current(mat)
        cur.save(str(OUT / f"{name}_current_rc4.png"))
        print(f"[{name}] current rc.4 caption top={layout.block_top:.1f} "
              f"moved={layout.moved} manual={layout.manual_adjust}")
        # 叠加平台遮挡层预览（证明文字在遮挡区上方）
        ov = SV.draw_platform_overlay(img, tpl)
        ov = SV.draw_safe_zone_guide(ov, tpl)
        ov.save(str(OUT / f"{name}_v3_proposed_overlay.png"))
        # 短视频预览
        write_clip(path, species, day, spot, str(OUT / f"{name}_v3_proposed.mp4"))
        print(f"[{name}] done -> {name}_v3_proposed.png / .mp4")


if __name__ == "__main__":
    main()
