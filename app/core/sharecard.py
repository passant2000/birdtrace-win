# -*- coding: utf-8 -*-
"""分享卡渲染 v3 —— 参照观鸟社区卡片风格。

布局(宽2000, 整卡圆角, 照片满 bleed 占上部; 0.8.1 起 2000 保数毛细节):
  ┌────────────────────────────┐
  │          照片               │
  ├────────────────────────────┤
  │ huáng yāo tài yáng… │  ┌ Life # 1 ┐
  │ 黄 腰 太 阳 鸟       │                │
  │ Crimson Sunbird     │      [稀有]     │ ← 罕见度与英文名同行(Life下方)
  │ ─────────────────── │                │
  │ 2024 · 05 · 12      │      NIKON Z 8  │ ← 右列: 机身(与日期同行)
  │ 上海市               │  RF100-500mm…   │          镜头(与地点同行)
  │ zhaopaul            │  500mm · f/6.3… │          参数(与拍摄者同行)
  │        produced by BirdTrace (logo)  │ ← 底行: 品牌落款+logo
  └────────────────────────────┘
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from PySide6.QtCore import QBuffer, QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QImage, QPainter,
                           QPainterPath, QPen, QPixmap)

from ..db import mark_tier_sql
from ..i18n import t, sname

CARD_W = 2000          # 默认输出宽(物理)
DESIGN_W = 1600         # 设计坐标基准(布局/字体按此绘制, 渲染时等比放大)
PAD = 112
RADIUS = 60

# 文字区总高(v3): 左列日期/地点/拍摄者三行 + 底部品牌行(produced by+logo)
TEXT_ZONE_H = 1000

# 固定版式: (设计总高, 照片区高)。竖版3:5文字区790(2026-11-17改:
# 小红书竖版全屏图文=3:5即9:15, 用户实测+leoon-crop"小红书全屏(3:5)"
# 预设佐证, 旧9:16偏长会被多裁; 照片区短177px, 文字区布局零改动):
# **标题区(拼音/中文名/英文名/胶囊/分隔线, 0~428)不压缩**——0.8.3实测
# drawText会把字形裁到矩形里, 等比压行距=截掉g/q下降部(用户复现);
# 只压meta行(日期/地点/拍摄者/品牌行, 见render里META_TALL手工表)。
# 3:4文字区保持1000(照片区0.71×宽已近最优, 压了反而更裁)
XHS_LAYOUTS = {
    "3:5": (2667, 1877),
    "3:4": (2133, 1133),
}
BLEED_LOSS = 0.30       # 裁切损失超过30%改用模糊bleed垫底(全景图鸟绝不裁)
# 0.8.6 文字区手动高度: 缩放系数夹在此区间(字号随行高同步缩, 再小不可读)
TEXT_SCALE_MIN = 0.75
TEXT_SCALE_MAX = 1.35
# 右列(机身/镜头/参数)单行高与最大宽(超宽省略号截断; 上限给足——
# 左列日期/地点/拍摄者实际字宽远小于此)
EXIF_COL_W = 880

THEMES = {
    "light": {
        "bg": "#F0EFE4", "title": "#2E2E28", "pinyin": "#8A9455",
        "en": "#A5A596", "meta": "#6E6E5E", "line": "#DCDBCC",
        "pill_bg": "#8A9455", "pill_fg": "#F5F4EA",
    },
    "dark": {
        "bg": "#232320", "title": "#F0EFE4", "pinyin": "#A8B36E",
        "en": "#8A8A7C", "meta": "#A3A392", "line": "#3C3C34",
        "pill_bg": "#A8B36E", "pill_fg": "#232320",
    },
}


# 罕见度档位(内部中文码) -> 英文对照; 绘制时按当前语言取
RARITY_EN = {"常见": "Common", "较常见": "Fairly common",  # i18n:ok
             "不常见": "Uncommon", "稀有": "Rare", "罕见": "Very rare",  # i18n:ok
             "数据不足": "Insufficient data"}  # i18n:ok


def _font(size: int, weight: int = 400, italic: bool = False) -> QFont:
    f = QFont()
    f.setFamilies(["MiSans", "HarmonyOS Sans SC", "PingFang SC",
                   "Microsoft YaHei UI", "Segoe UI"])
    f.setPixelSize(size)
    try:
        f.setWeight(QFont.Weight(weight))
    except ValueError:
        f.setWeight(QFont.Weight.Bold)
    f.setItalic(italic)
    return f


def _fit(fm: QFontMetrics, text: str, mode, width: int) -> str:
    """省略号守卫: advance 不超上限直接返回原文, 真超才走 elidedText。

    Windows 显示缩放 ≥125% 时 elidedText 内部按浮点宽度比较,
    取整 advance 恰好等于上限的串(如右列最宽的参数行)会被误判
    "装不下"而截断(用户实测 ISO 400 → "ISO 4…", 2026-11-02 本机
    QT_SCALE_FACTOR=1.25/1.5/1.75 100%复现)。守卫使结果与DPI无关。
    """
    return text if fm.horizontalAdvance(text) <= width \
        else fm.elidedText(text, mode, width)


def _fmt_pct(p: float) -> str:
    """百分位显示: ≥10%取整, <10%留一位小数(0.2%/3.5%), 舍入到0给<0.1。"""
    if p >= 10:
        return str(int(round(p)))
    s = f"{p:.1f}".rstrip("0").rstrip(".")
    return "<0.1" if not s or s == "0" else s


def _card_path(w: float, h: float, r: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), r, r)
    return path


ADJUST_ZOOM_MAX = 3.0      # 手动缩放上限(再大就是放大像素, 会糊)


def resolve_layout(src_w: int, src_h: int, layout: str) -> str | None:
    """版式key解析(0.8.5单源): "auto"按方向(两版式裁切量取小者,
    交点h/w=√(两窗口比乘积), 3:5档≈0.91); "classic"→None(自适应);
    其余原样返回。render_card与ShareDialog交互共用。"""
    if layout == "classic":
        return None
    if layout != "auto":
        return layout
    ratio = src_h / max(1, src_w)

    def _loss(pr, wr):
        return 1 - min(pr, wr) / max(pr, wr)

    l9 = _loss(ratio, XHS_LAYOUTS["3:5"][1] / DESIGN_W)
    l3 = _loss(ratio, XHS_LAYOUTS["3:4"][1] / DESIGN_W)
    return "3:5" if l9 <= l3 else "3:4"


def photo_placement(src_w: int, src_h: int, zw: int, zh: int,
                    focus=None, adjust: dict | None = None) -> dict:
    """固定版式照片定位纯数学(0.8.5手动裁切; 渲染与对话框交互共用单源)。

    返回 {w, h, sx, sy, rx, ry, zoom}:
      w,h   = 缩放后照片尺寸(物理px)
      sx,sy = 裁切偏移(绘制画在-sx/-sy处): cover≥0=窗口内裁切起点;
              letterbox<0=居中留边(窗口内正向偏移)——0.8.6实测修复:
              旧实现返回+(zw-w)/2正值, 绘制在-sx把清晰区整体推出左/上边
              (用户9:16竖图卡: 清晰区贴左缘+右侧全糊底, 拉不到中间)
      rx,ry = 可平移范围(缩放后-窗口; 0=该轴填满不可平移)
    照片任一轴小于窗口 → 调用方需先画模糊bleed垫底再叠照片。

    adjust=None → 自动: 全景级损失(>BLEED_LOSS)按fit整图居中;
      否则cover+焦点对准(眼点→框心, 双向夹紧[0,超出量], 无框居中)。
    adjust={zoom, ox, oy} → 手动: 缩放=基准×zoom(全景基准fit/普通基准
      cover, zoom夹[1, ADJUST_ZOOM_MAX]); ox/oy=平移量占可平移范围
      百分比(与分辨率/版式无关, 换版式构图语义保持); 不足窗口的轴居中。
    """
    ratio = src_h / max(1, src_w)
    wr = zh / max(1, zw)
    loss = (1 - wr / ratio) if ratio >= wr else (1 - ratio / wr)
    bleed_mode = loss > BLEED_LOSS
    fw, fh = zw / max(1, src_w), zh / max(1, src_h)
    base = min(fw, fh) if bleed_mode else max(fw, fh)
    zoom = 1.0
    if adjust:
        try:
            zoom = min(ADJUST_ZOOM_MAX,
                       max(1.0, float(adjust.get("zoom", 1.0) or 1.0)))
        except (TypeError, ValueError):
            zoom = 1.0
    f = base * zoom
    w = max(1, round(src_w * f))
    h = max(1, round(src_h * f))
    rx, ry = max(0, w - zw), max(0, h - zh)
    if adjust:
        def _frac(v):
            try:
                return min(1.0, max(0.0, float(v)))
            except (TypeError, ValueError):
                return 0.5
        sx = rx * _frac(adjust.get("ox", 0.5)) if w > zw else -(zw - w) / 2
        sy = ry * _frac(adjust.get("oy", 0.5)) if h > zh else -(zh - h) / 2
    elif bleed_mode:
        sx, sy = -(zw - w) / 2, -(zh - h) / 2
    else:
        sx, sy = rx / 2, ry / 2
        if focus and focus[0] is not None:
            fxn, fyn = focus
            sx = min(max(fxn * w - zw / 2, 0), rx)
            sy = min(max(fyn * h - zh / 2, 0), ry)
    return {"w": w, "h": h, "sx": sx, "sy": sy, "rx": rx, "ry": ry,
            "zoom": zoom}


def nocrop_line(src_w: int, src_h: int, key: str) -> tuple[float | None, str]:
    """无裁切参考线(设计y)与类型(0.8.6修: 按原图比例, 单一ph_nc判断不准)。

    ph_nc=DESIGN_W×原图高/宽(整图满幅精确位)。零裁切区间有**两条**边界
    (bleed=整图fit可见 / cover=裁切, BLEED_LOSS=0.3造成):
      [0, 0.7·ph_nc) 整图但缩小(竖图糊左右) ∪ {ph_nc} 满幅 ∪
      (ph_nc/0.7, ∞) 整图满宽(横图糊上下)
    返回(ph, kind), ph=None仅all:
      exact    ph_nc 可拖达 → 线画在ph_nc(磁吸目标)
      lo       竖图(ph_nc超上限): 0.7·ph_nc 线上=放大裁/线下=整图缩小
      hi       横图(ph_nc低于下限): ph_nc/0.7 线上=整图满宽/线下=侧裁
      off_tall/off_wide  可拖范围全在cover带 → 最近端(线仍画出+注明)
      all      全程无裁切(竖超high/横全bleed)
    """
    h0, ph0 = XHS_LAYOUTS[key]
    base = h0 - ph0
    pmin = h0 - round(base * TEXT_SCALE_MAX)   # 可拖照片区下界(文字最大)
    pmax = h0 - round(base * TEXT_SCALE_MIN)   # 可拖照片区上界(文字最小)
    ph_nc = DESIGN_W * src_h / max(1, src_w)
    lo, hi = (1 - BLEED_LOSS) * ph_nc, ph_nc / (1 - BLEED_LOSS)
    if pmin <= ph_nc <= pmax:
        return ph_nc, "exact"
    if pmax < lo or pmin > hi:
        return None, "all"
    if pmin <= hi <= pmax:
        return hi, "hi"
    if pmin <= lo <= pmax:
        return lo, "lo"
    return (pmax, "off_tall") if ph_nc > pmax else (pmin, "off_wide")


def auto_text_scale(src_w: int, src_h: int, key: str | None) -> float:
    """自动(未手动拖过)默认文字区缩放(0.8.6用户: 分界线直接放无裁切线)。

    exact→精确整图位; lo(竖图)→线上整图最大; hi(横图)→线上整图(默认
    已在无裁切区则1.0不动——横图整图大小恒为满宽×ph_nc, 挪线只改
    糊边/文字占比); off→最近端; all→1.0。classic(None)→1.0历史行为。
    单卡ShareDialog与批量导出共用; 夹[MIN,MAX]返回。
    """
    if not key:
        return 1.0
    h0, ph0 = XHS_LAYOUTS[key]
    base = h0 - ph0
    ph, kind = nocrop_line(src_w, src_h, key)
    if kind == "exact":
        ts = (h0 - ph) / base
    elif kind == "lo":
        ts = (h0 - (ph - 2)) / base    # 留2设计px稳在bleed侧(线是严格>)
    elif kind == "hi":
        if ph0 > ph:                   # 默认已在无裁切区
            return 1.0
        ts = (h0 - (ph + 2)) / base
    elif kind in ("off_tall", "off_wide"):
        ts = (h0 - ph) / base
    else:
        return 1.0
    return min(TEXT_SCALE_MAX, max(TEXT_SCALE_MIN, ts))


def _draw_bird_logo(p: QPainter, right_x: float, bottom_y: float, s: float):
    """右下角小鸟logo(矢量, 蓝背橙腹, 参考参考图右下角小图标)。"""
    x = right_x - s            # 身体左缘
    y = bottom_y - s * 0.86    # 身体顶
    p.setRenderHint(QPainter.Antialiasing)
    # 树枝
    pen = QPen(QColor("#8A9455"), s * 0.055, Qt.SolidLine, Qt.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(x - s * 0.12, bottom_y - s * 0.04),
               QPointF(x + s * 1.06, bottom_y - s * 0.04))
    # 尾巴(深蓝, 向左下)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#2E5E8F"))
    tail = QPainterPath()
    tail.moveTo(x + s * 0.14, y + s * 0.34)
    tail.lineTo(x - s * 0.16, y + s * 0.62)
    tail.lineTo(x + s * 0.30, y + s * 0.52)
    tail.closeSubpath()
    p.drawPath(tail)
    # 身体(蓝)
    p.setBrush(QColor("#4A90D9"))
    body = QPainterPath()
    body.addEllipse(QRectF(x, y, s * 0.78, s * 0.66))
    p.drawPath(body)
    # 肚子(橙, 前下)
    p.setBrush(QColor("#F5A623"))
    belly = QPainterPath()
    belly.addEllipse(QRectF(x + s * 0.34, y + s * 0.30, s * 0.44, s * 0.38))
    p.drawPath(belly)
    # 头(蓝, 右上)
    p.setBrush(QColor("#4A90D9"))
    head = QPainterPath()
    head.addEllipse(QRectF(x + s * 0.42, y - s * 0.14, s * 0.44, s * 0.44))
    p.drawPath(head)
    # 嘴(橙三角)
    p.setBrush(QColor("#F5A623"))
    beak = QPainterPath()
    beak.moveTo(x + s * 0.83, y + s * 0.03)
    beak.lineTo(x + s * 0.98, y + s * 0.09)
    beak.lineTo(x + s * 0.83, y + s * 0.15)
    beak.closeSubpath()
    p.drawPath(beak)
    # 眼(白+黑)
    p.setBrush(QColor("white"))
    p.drawEllipse(QRectF(x + s * 0.62, y + s * 0.02, s * 0.13, s * 0.13))
    p.setBrush(QColor("#222"))
    p.drawEllipse(QRectF(x + s * 0.665, y + s * 0.065, s * 0.065, s * 0.065))
    # 腿
    pen = QPen(QColor("#8A9455"), s * 0.045, Qt.SolidLine, Qt.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(x + s * 0.42, y + s * 0.64), QPointF(x + s * 0.42, bottom_y - s * 0.04))
    p.drawLine(QPointF(x + s * 0.58, y + s * 0.64), QPointF(x + s * 0.58, bottom_y - s * 0.04))


def _logo_pixmap() -> QPixmap:
    """品牌logo(assets/brand/logo.png); 缺失返回空QPixmap。"""
    from ..paths import assets_dir
    pm = QPixmap(str(assets_dir() / "brand" / "logo.png"))
    return pm if not pm.isNull() else QPixmap()


def render_card(photo_path: str, info: dict, theme_name: str = "light",
                width: int | None = None, layout: str = "classic",
                adjust: dict | None = None, text_scale: float = 1.0,
                guide_y: int | None = None,
                guide_note: str | None = None,
                rounded: bool = True) -> QPixmap:
    """info: {cn, pinyin, en, sci, lifer_no|None, photographer, date, place|None,
    exif|None: {"body","lens","shot"} 拍摄参数(勾选后; 三段有什么显示什么),
    focus|None: (fx,fy) 归一化鸟心(检测框中心, 固定版式下裁剪窗口对准它)}

    layout: "classic"=原自适应(照片比例钳0.70~1.28, 居中裁剪, 历史行为);
    "auto"=按方向(横图→3:4 / 竖图方图→3:5); "3:5"/"3:4"=强制档。
    固定版式下裁剪对准focus; 裁切损失>30%改用模糊bleed垫底(整图可见)。
    adjust(0.8.5手动裁切, 仅固定版式生效): {zoom 1~3, ox/oy 0~1}=
    用户手动缩放平移(photo_placement), None=自动定位。
    text_scale(0.8.6手动文字区): 文字区高度缩放系数, 夹[TEXT_SCALE_MIN,
    MAX]; 字号/行高/胶囊同乘kt(同步缩放=字形矩形关系不变, 免截字形坑)。
    固定版式卡高锁死→照片区反向伸缩; classic卡高随th浮动。
    guide_y/guide_note(0.8.6拖动参考线, 设计坐标y): 仅预览渲染传,
    出片不传=参考线永不入成品——交界拖动时标"无裁切位置"用。
    rounded(0.8.6用户: 圆角做成可选项): False=直角出片。
    非中文标题(英文界面): 整串紧凑绘制(旧=逐字符稀排, 英文名占满行);
    副名行英文界面显示中文名(大标题已是英文, 旧版两行重复, 0.8.6用户
    定: 中国软件副名给中文)。info需补 cn_raw(原始中文名)。

    date: "2024-05-12 08:31:00" 或 "2024-05-12"
    """
    try:
        ts = min(TEXT_SCALE_MAX, max(TEXT_SCALE_MIN, float(text_scale)))
    except (TypeError, ValueError):
        ts = 1.0
    tc = THEMES.get(theme_name, THEMES["light"])
    # width=分辨率档(2026-11-10用户: 标准2000/高清3000), 默认CARD_W。
    # **整卡按比例渲染**: 布局/字体全部用 DESIGN_W(1600) 设计坐标绘制,
    # 画笔 scale(k) 等比放大到物理宽度——否则绝对字号在高宽卡上相对
    # 变小(0.8.1首轮实测: 3000宽卡拼音看着没变大)。照片先按物理分辨率
    # 缩放(保住数毛细节), 再经画笔1:1映射, 不做二次重采样。
    k = (int(width or CARD_W)) / DESIGN_W
    W = DESIGN_W
    exif = info.get("exif") or {}
    body = str(exif.get("body") or "").strip()
    lens = str(exif.get("lens") or "").strip()
    shot = str(exif.get("shot") or "").strip()
    right_col = [s for s in (body, lens, shot) if s]

    src = QPixmap(photo_path)
    if src.isNull():
        src = QPixmap(round(W * k), round(W * 0.9 * k))
        src.fill(QColor("#D8D8DE"))

    ratio = src.height() / max(1, src.width())
    key = "classic"
    if layout == "classic":
        ph = int(W * min(1.28, max(0.70, ratio)))   # 照片区高(设计坐标)
        th = round(TEXT_ZONE_H * ts)                # 0.8.6可调, H随th浮动
        H = ph + th                                 # 全设计坐标
    else:
        if layout == "auto":
            # 两版式裁切量取小者(0.8.4): 旧固定阈值0.9是拍的, 交点解析
            # 单源resolve_layout(0.8.5)——临界比例归3:4更省
            key = resolve_layout(src.width(), src.height(), "auto")
        else:
            key = layout                            # "3:5" / "3:4"
        H, ph = XHS_LAYOUTS[key]
        th = round((H - ph) * ts)
        ph = H - th     # 0.8.6: 卡高锁版式——文字区伸缩=照片区反向
    compact = (key == "3:5")

    card = QPixmap(round(W * k), round(H * k))
    card.fill(Qt.transparent)
    p = QPainter(card)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.scale(k, k)                                   # 设计→物理 等比映射
    # 整卡圆角裁剪(设计坐标; 0.8.6起可关=直角)
    p.setClipPath(_card_path(W, H, RADIUS if rounded else 0))

    # 背景与照片(满宽 bleed)。照片按**物理**分辨率缩放, 目标矩形用
    # 设计坐标(画笔放大后恰好1:1物理像素, 无二次重采样)
    p.fillRect(0, 0, W, H, QColor(tc["bg"]))
    zw, zh = round(W * k), round(ph * k)
    # 照片只许出现在照片区: classic居中裁剪底边恰好落在ph(构造安全),
    # 但框对准会把窗口上移(鸟偏画面上方时), 底边越过ph压到文字区——
    # 0.8.3用户实测(北红尾鸲卡: 拼音/鸟名画在照片上), 统一裁剪兜底
    p.save()
    # IntersectClip: 与整卡圆角路径相交——默认Replace会顶掉圆角裁剪,
    # 照片把上面两角画成方角(0.8.3用户实测)
    p.setClipRect(QRectF(0, 0, W, ph), Qt.IntersectClip)
    if layout == "classic":
        # 原行为: 居中裁剪(不动历史卡)
        scaled = src.scaled(zw, zh, Qt.KeepAspectRatioByExpanding,
                            Qt.SmoothTransformation)
        sx = (scaled.width() - zw) / 2
        sy = (scaled.height() - zh) / 2
        p.drawPixmap(QRectF(-sx / k, -sy / k,
                            scaled.width() / k, scaled.height() / k),
                     scaled,
                     QRectF(0, 0, scaled.width(), scaled.height()))
    else:
        # 固定版式: 定位数学单源photo_placement(自动=框对准/全景bleed;
        # adjust=用户手动缩放平移, 0.8.5)
        pl = photo_placement(src.width(), src.height(), zw, zh,
                             info.get("focus"), adjust)
        scaled = src.scaled(pl["w"], pl["h"], Qt.IgnoreAspectRatio,
                            Qt.SmoothTransformation)
        if pl["w"] < zw or pl["h"] < zh:
            # 垫底(全景bleed/手动未放大到铺满): 缩到指甲盖再放大=廉价
            # 高斯糊, 上面叠照片(letterbox或部分留白)
            small = src.scaled(max(2, zw // 32), max(2, zh // 32),
                               Qt.KeepAspectRatioByExpanding,
                               Qt.FastTransformation)
            blur = small.scaled(zw, zh, Qt.KeepAspectRatioByExpanding,
                                Qt.SmoothTransformation)
            p.drawPixmap(QRectF(0, 0, zw / k, zh / k), blur,
                         QRectF(0, 0, blur.width(), blur.height()))
        p.drawPixmap(QRectF(-pl["sx"] / k, -pl["sy"] / k,
                            pl["w"] / k, pl["h"] / k),
                     scaled,
                     QRectF(0, 0, pl["w"], pl["h"]))
    p.restore()                                     # 解除照片区裁剪

    y = ph  # 文字区起点
    # 0.8.4: 行距矩形不再等比压缩——实测drawText会把字形裁到矩形里
    # (56px斜体在59px矩形里g/q下降部少17px), 压行距=截中英文名下半。
    # 3:5竖版只压meta行(日期/地点/拍摄者/品牌行), 偏移手工表; 其余原高。
    META_TALL = {462: 452, 100: 82, 482: 472, 62: 58,
                 580: 540, 84: 64, 594: 554, 60: 56,
                 676: 606, 690: 620,
                 790: 676}
    def o(base: int) -> int:
        return META_TALL.get(base, base) if compact else base

    # 0.8.6 文字区等比缩放: 字号/行高/胶囊同乘kt(同步缩放=字形与矩形关系
    # 不变, 天然免疫0.8.3截字形坑); x方向与卡宽不缩。base_th=该版式默认文字区高
    base_th = TEXT_ZONE_H if key == "classic" \
        else (XHS_LAYOUTS[key][0] - XHS_LAYOUTS[key][1])
    kt = th / base_th

    def s(v: float) -> float:
        return v * kt

    # ---- 右侧 Life # N 胶囊(与中文名行居中对齐) ----
    lifer = info.get("lifer_no")
    pill_h = s(o(96))
    pill_y = y + s(o(128))
    if lifer is not None:
        pill_text = f"Life # {lifer}"
        p.setFont(_font(int(s(52)), 800))
        tw = p.fontMetrics().horizontalAdvance(pill_text)
        pill_w = tw + int(s(110))
        pill_x = W - PAD - pill_w
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(tc["pill_bg"]))
        p.drawRoundedRect(QRectF(pill_x, pill_y, pill_w, pill_h),
                          pill_h / 2, pill_h / 2)
        p.setPen(QColor(tc["pill_fg"]))
        p.drawText(QRectF(pill_x, pill_y, pill_w, pill_h),
                   Qt.AlignCenter, pill_text)

    # ---- 中文名+拼音: 每字竖排单元(音节精确对准汉字) ----
    cn = info.get("cn", "")
    pys = info.get("pinyin") or []
    if isinstance(pys, str):
        pys = pys.split()
    avail = W - PAD * 2 - (pill_w + 40 if lifer is not None else 0)
    gap = 26
    py_size, cn_size = int(s(54)), int(s(106))   # 0.8.1: 拼音加大; 0.8.6随文字区
    if not pys:
        # 非中文标题(英文界面): 整串紧凑绘制——旧实现逐字符当独立单元排
        # (字母间也吃gap=26+单元内居中), 英文鸟名稀疏占满一整行(0.8.6用户)
        p.setFont(_font(cn_size, 900))
        adv = p.fontMetrics().horizontalAdvance(cn)
        if adv > avail:
            cn_size = max(int(s(56)), int(cn_size * avail / adv))
            p.setFont(_font(cn_size, 900))
        p.setPen(QColor(tc["title"]))
        p.drawText(QRectF(PAD, y + s(o(130)), avail, s(o(170))),
                   Qt.AlignLeft | Qt.AlignVCenter, cn)
    else:
        for _ in range(3):   # 宽度自适应缩放(一般1轮收敛)
            p.setFont(_font(py_size, 600))
            fm_py = p.fontMetrics()
            p.setFont(_font(cn_size, 900))
            fm_cn = p.fontMetrics()
            units = []
            for ch, py in zip(cn, pys or [""] * len(cn)):
                pw = fm_py.horizontalAdvance(py) if py else 0
                cw = fm_cn.horizontalAdvance(ch)
                units.append((ch, py, max(pw, cw), pw, cw))
            total = sum(u[2] for u in units) + gap * max(0, len(units) - 1)
            if total <= avail or not units:
                break
            scale = avail / total
            py_size = max(int(s(30)), int(py_size * scale))
            cn_size = max(int(s(56)), int(cn_size * scale))
        x = float(PAD)
        for ch, py, uw, pw, cw in units:
            if py:
                p.setPen(QColor(tc["pinyin"]))
                p.setFont(_font(py_size, 600))
                # y+58: 离照片更远(旧44太贴, 用户2026-11-10)
                p.drawText(QRectF(x + (uw - pw) / 2, y + s(o(58)), pw + 8,
                                  s(o(66))),
                           Qt.AlignCenter, py)
            p.setPen(QColor(tc["title"]))
            p.setFont(_font(cn_size, 900))
            p.drawText(QRectF(x + (uw - cw) / 2, y + s(o(130)), cw + 8,
                              s(o(170))),
                       Qt.AlignCenter, ch)
            x += uw + gap

    # ---- 英文名(斜体) + 罕见度胶囊(同行右侧, Life#正下方) ----
    rarity = info.get("rarity")
    p.setFont(_font(int(s(56)), 500, italic=True))
    if rarity:
        if rarity in ("稀有", "罕见"):  # i18n:ok
            bg, fg = "#E5484D", "white"
        elif rarity == "不常见":  # i18n:ok
            bg, fg = "#F5A623", "white"
        else:
            bg, fg = tc["line"], tc["meta"]
        rarity_txt = t(rarity, RARITY_EN.get(rarity, rarity))  # i18n:ok
        # 稀有/罕见追加百分位口径("罕见 · 前 3%")——地区相对, 卡上已带地区
        pct = info.get("rarity_pct")
        if pct is not None and rarity in ("稀有", "罕见"):  # i18n:ok
            rarity_txt += t(f" · 前 {_fmt_pct(pct)}%",
                            f" · Top {_fmt_pct(pct)}%")
        # 稀有度分值(0-10, 2026-11-10用户: 懂鸟式9.2)——区域相对,
        # 同源百分位映射, 见 prior_hint.rarity_score
        score = info.get("rarity_score")
        if score is not None and rarity in ("稀有", "罕见"):  # i18n:ok
            rarity_txt += f" · {score:.1f}"
        p.setFont(_font(int(s(38)), 700))
        tw = p.fontMetrics().horizontalAdvance(rarity_txt)
        pw, rph = tw + int(s(56)), s(62)
        px, rpy = W - PAD - pw, y + s(o(329))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(bg))
        p.drawRoundedRect(QRectF(px, rpy, pw, rph), rph / 2, rph / 2)
        p.setPen(QColor(fg))
        p.drawText(QRectF(px, rpy, pw, rph), Qt.AlignCenter, rarity_txt)
    # ---- IUCN 受威胁胶囊(罕见度左侧; 2026-11-10用户: 濒危/易危) ----
    # 只标受威胁等级(NT/VU/EN/CR/EW/EX), 无危不显示
    iucn = info.get("iucn")
    iw = 0
    if iucn:
        IUCN_ZH = {"NT": "近危", "VU": "易危", "EN": "濒危",  # i18n:ok
                   "CR": "极危", "EW": "野外灭绝", "EX": "灭绝"}  # i18n:ok
        IUCN_EN = {"NT": "Near Threatened", "VU": "Vulnerable",
                   "EN": "Endangered", "CR": "Critically Endangered",
                   "EW": "Extinct in the Wild", "EX": "Extinct"}
        IUCN_BG = {"NT": "#C7A519", "VU": "#E07B1F", "EN": "#DE3730",
                   "CR": "#8B1A12", "EW": "#3A3A3C", "EX": "#1C1C1E"}
        iucn_txt = t(f"{IUCN_ZH[iucn]} {iucn}",
                     f"{iucn} · {IUCN_EN[iucn]}")  # i18n:ok
        p.setFont(_font(int(s(38)), 700))
        itw = p.fontMetrics().horizontalAdvance(iucn_txt)
        iw, rph2 = itw + int(s(56)), s(62)
        ix = (W - PAD - pw - 24 - iw) if rarity else (W - PAD - iw)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(IUCN_BG.get(iucn, "#1C1C1E")))
        p.drawRoundedRect(QRectF(ix, y + s(o(329)), iw, rph2),
                          rph2 / 2, rph2 / 2)
        p.setPen(QColor("white"))
        p.drawText(QRectF(ix, y + s(o(329)), iw, rph2), Qt.AlignCenter,
                   iucn_txt)
    p.setPen(QColor(tc["en"]))
    # 副名行=「另一语言」名(0.8.6用户): 中文界面=英文名(旧有); 英文界面
    # 大标题已是英文, 旧版副名重复画英文——改画中文名(无中文名退学名)。
    sub_name = info.get("en") or ""
    if info.get("cn_raw") and info.get("cn") == info.get("en"):
        sub_name = info["cn_raw"] or info.get("sci") or ""
    has_cjk = any("\u4e00" <= c <= "\u9fff" for c in sub_name)  # i18n:ok
    p.setFont(_font(int(s(56)), 500, italic=not has_cjk))
    en_w = (W - PAD * 2) - ((pw + 36) if rarity else 0)            - (iw + 24 if iucn else 0)
    p.drawText(QRectF(PAD, y + s(o(320)), en_w, s(o(80))),
               Qt.AlignLeft | Qt.AlignVCenter, sub_name)

    # ---- 分隔线 ----
    p.setPen(QColor(tc["line"]))
    p.drawLine(PAD, y + s(o(428)), W - PAD, y + s(o(428)))

    # ---- 日期 / 地点 / 拍摄者 (左列) + 机身/镜头/参数 (右列同行对齐) ----
    date_raw = (info.get("date") or "")[:10]
    bits = date_raw.split("-")
    date_txt = " · ".join(bits) if len(bits) == 3 else date_raw
    p.setFont(_font(int(s(40)), 500))
    fm_ex = p.fontMetrics()
    col_w = 0
    for seg in right_col:            # 0.8.6: 循环变量改seg(撞s()缩放助手)
        col_w = max(col_w, fm_ex.horizontalAdvance(seg))
    col_w = min(col_w, EXIF_COL_W)
    left_w = (W - PAD * 2 - col_w - 48) if right_col else (W - PAD * 2)

    p.setPen(QColor(tc["title"]))
    p.setFont(_font(int(s(68)), 800))
    fm68 = p.fontMetrics()
    date_disp = _fit(fm68, date_txt, Qt.ElideRight, left_w) \
        if right_col else date_txt
    p.drawText(QRectF(PAD, y + s(o(462)), left_w, s(o(100))),
               Qt.AlignLeft | Qt.AlignVCenter, date_disp)
    if body:
        p.setPen(QColor(tc["meta"]))
        p.setFont(_font(int(s(40)), 500))
        p.drawText(QRectF(W - PAD - col_w, y + s(o(482)), col_w, s(o(62))),
                   Qt.AlignRight | Qt.AlignVCenter,
                   _fit(fm_ex, body, Qt.ElideMiddle, col_w))

    p.setPen(QColor(tc["meta"]))
    p.setFont(_font(int(s(44)), 500))
    fm_meta = p.fontMetrics()
    place_disp = _fit(fm_meta, info.get("place") or "", Qt.ElideRight,
                      left_w) \
        if right_col else (info.get("place") or "")
    p.drawText(QRectF(PAD, y + s(o(580)), left_w, s(o(84))),
               Qt.AlignLeft | Qt.AlignVCenter, place_disp)
    if lens:
        p.setFont(_font(int(s(40)), 500))
        p.drawText(QRectF(W - PAD - col_w, y + s(o(594)), col_w, s(o(60))),
                   Qt.AlignRight | Qt.AlignVCenter,
                   _fit(fm_ex, lens, Qt.ElideMiddle, col_w))

    p.setFont(_font(int(s(44)), 500))
    photog_disp = _fit(fm_meta, info.get("photographer") or "",
                       Qt.ElideRight, left_w) \
        if right_col else (info.get("photographer") or "")
    p.drawText(QRectF(PAD, y + s(o(676)), left_w, s(o(84))),
               Qt.AlignLeft | Qt.AlignVCenter, photog_disp)
    if shot:
        p.setPen(QColor(tc["meta"]))
        # 参数行兜底: 真超宽先缩字号(40→28), 配合_fit守卫(见_fit docstring,
        # DPI≥125%时elidedText等宽边界陷阱——2026-11-02实测缩字号挡不住
        # 边界情形, 必须由守卫直接画原文)。2026-11-01缩字号, 2026-11-02守卫。
        size = int(s(40))
        p.setFont(_font(size, 500))
        while p.fontMetrics().horizontalAdvance(shot) > col_w \
                and size > int(s(28)):
            size -= 2
            p.setFont(_font(size, 500))
        p.drawText(QRectF(W - PAD - col_w, y + s(o(690)), col_w, s(o(60))),
                   Qt.AlignRight | Qt.AlignVCenter,
                   _fit(p.fontMetrics(), shot, Qt.ElideRight, col_w))

    # ---- 品牌落款行: produced by BirdTrace(与左列对齐) + 右下角logo ----
    logo = _logo_pixmap()
    LOGO_H = int(s(80)) if compact else int(s(110))
    lw = int(logo.width() * LOGO_H / logo.height()) if not logo.isNull() else int(s(108))
    logo_top = y + s(o(790))
    p.setPen(QColor(tc["meta"]))
    p.setFont(_font(int(s(34)), 500, italic=True))
    p.drawText(QRectF(PAD, logo_top + (LOGO_H - int(s(48))) // 2,
                      W - PAD * 2 - lw, int(s(48))),
               Qt.AlignLeft | Qt.AlignVCenter, "produced by BirdTrace")
    if not logo.isNull():
        p.drawPixmap(int(W - PAD - lw + 8), int(logo_top),
                     logo.scaled(lw, LOGO_H, Qt.KeepAspectRatio,
                                 Qt.SmoothTransformation))
    else:
        _draw_bird_logo(p, W - PAD + 8, logo_top + LOGO_H - 10, int(s(108)))

    # ---- 0.8.6 拖动参考线(仅预览渲染传入; 出片不传=永不入成品) ----
    if guide_y is not None and 0 < guide_y < H:
        p.setPen(QPen(QColor("#FF7A00"), 5, Qt.DashLine))
        p.drawLine(0, guide_y, W, guide_y)
        note = guide_note or t("无裁切位置", "No-crop position")
        p.setFont(_font(34, 700))
        tw = p.fontMetrics().horizontalAdvance(note) + 24
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FF7A00"))
        p.drawRoundedRect(QRectF(PAD, guide_y - 46, tw, 40), 20, 20)
        p.setPen(QColor("white"))
        p.drawText(QRectF(PAD, guide_y - 46, tw, 40), Qt.AlignCenter, note)

    p.end()
    return card


def pixmap_to_png_bytes(pm: QPixmap) -> bytes:
    buf = QBuffer()
    buf.open(QBuffer.ReadWrite)
    pm.save(buf, "PNG")
    return bytes(buf.data())


# ==================== 今日收获卡(WP-CARD, 收口与长远§9, 2026-12-13) ====================
# 一次出片结束后, 一张卡告诉鸟友今天拍了什么: 标题+日期地点+当天鸟种
# 网格(每格代表照+中文名)+底部「N 种 · M 张 · 拍摄者」。版式/主题/圆角/
# 字体/品牌角标沿用上面的现有常量; 数据口径见 day_card_data。

DAY_CARD_MAX_CELLS = 24    # 鸟种网格最多24格, 超出补一格「+k 种」(任务书口径)
DAY_CARD_THUMB = 256       # 缩略缓存最低档(原图缺失离线兜底时用)
DAY_GAP = 24.0             # 网格间距(设计px, justified布局)
DAY_LABEL_H = 58.0         # 格内名字行总高(8 间距 + 46 行高, 设计px)


def day_grid_cells(species: list, max_cells: int = DAY_CARD_MAX_CELLS
                   ) -> tuple[list, int]:
    """收获卡网格取格(纯函数, 渲染与验证共用): 前 max_cells 格 +
    超出数 k(最后一格写「+k 种」)。species 已按代表照最美排序。"""
    cells = list(species[:max(1, max_cells)])
    return cells, max(0, len(species) - len(cells))


def day_name_font(name: str, cell_w: float, base_size: int
                  ) -> tuple[int, bool]:
    """收获卡格内鸟种名的字号与是否需省略(纯函数, 渲染与验证共用)。

    从 base_size 起逐级(每级2px)缩号, 直到整名装进 cell_w; 地板=
    base_size 的 60% 且不低于 26 设计px(2026-12-13验收: 6~8字名在
    5列格宽256里不再截省略号, 只有地板仍装不下的 11+ 字名才省略)。
    返回 (字号, 地板字号下仍放不空=True)。度量用与渲染同一套
    _font(size, 700) 的 QFontMetrics, 与画笔实际绘制一致。"""
    if not name:
        return base_size, False
    floor = max(26, int(base_size * 0.6))
    size = base_size
    while size > floor \
            and QFontMetrics(_font(size, 700)).horizontalAdvance(name) > cell_w:
        size -= 2
    size = max(floor, min(base_size, size))
    return size, QFontMetrics(_font(size, 700)).horizontalAdvance(name) > cell_w


def day_place_line(province: str, spot: str, show_spot: bool,
                   has_spot: bool) -> str | None:
    """收获卡地点行文本(纯函数): 省级+鸟点简称; 显示鸟点关时只到省级;
    当天没有鸟点信息时不显示地点行(返回 None)。"""
    if not has_spot:
        return None
    if show_spot and spot:
        return f"{province}·{spot}" if province else spot
    return province


def day_card_data(lib, date: str, spot_id: int | None = None) -> dict:
    """一天收获的结构数据(渲染与对话框/验证共用单源)。

    口径(收口与长远§9澄清): 当天拍摄(taken_at 的日期)且非拒绝的照片里,
    主鸟记录(rank=1)涉及的鸟种; 拒绝片不计种也不计张, 待定片/低星片
    照常计入(给鸟友看的收获卡, 不是网站)。M=上述照片张数。每格代表照
    =该鸟种当天按「标记档位 DESC, AI 美学 DESC」选出(收口与长远0.3),
    平锚按拍摄时间/照片id, 与 photos_of_species 同写法。spot_id=None=
    当天全部鸟点。

    返回: {date, n_species, n_photos, species:[{code,cn,en,photo_id,path,
    hash,width,height,box_json,eye_json}...](最美在前), province,
    spot_short|None, has_spot, region_id}。width/height=原图存库宽高
    (未转EXIF), box_json/eye_json=代表照主鸟记录的检测框(原图像素坐标
    [x1,y1,x2,y2])与眼睛点(整图归一化[fx,fy])——收获卡裁剪锚用。
    """
    sql = (
        "SELECT v.photo_id, v.eff_code, v.path, p.file_hash AS hash, "
        "  COALESCE(s.cn, s.en, v.eff_code) AS cn, s.en AS en_name, "
        "  b.region_id AS region_id, st.id AS spot_id, "
        "  st.short_name AS spot_short, st.name AS spot_name, "
        "  p.width AS width, p.height AS height, "
        "  v.box_json AS box_json, v.eye_json AS eye_json "
        "FROM v_records v JOIN photos p ON p.id=v.photo_id "
        "LEFT JOIN species s ON s.code=v.eff_code "
        "LEFT JOIN batches b ON b.id=p.batch_id "
        "LEFT JOIN spots st ON st.id=p.spot_id "
        "WHERE v.rank=1 AND (p.pick IS NULL OR p.pick<>'reject') "
        "AND substr(v.taken_at,1,10)=? ")
    args: list = [date]
    if spot_id is not None:
        sql += "AND p.spot_id=? "
        args.append(spot_id)
    sql += (f"ORDER BY {mark_tier_sql('p')} DESC, p.aesthetic DESC, "
            "v.taken_at ASC, v.photo_id ASC")
    rows = [dict(r) for r in lib.conn.execute(sql, args).fetchall()]

    # 每种取排序里的第一张=代表照; 种间次序也按各自代表照的名次
    best: dict[str, dict] = {}
    order: list[str] = []
    for r in rows:
        c = r["eff_code"]
        if c not in best:
            best[c] = r
            order.append(c)

    # 省级=范围内照片批次地区的众数; 鸟点简称=选中点(「全部」且全天
    # 只有一个点时也给出, 多点时不点名只到省级)
    from collections import Counter
    from ..core import regions
    rid = next((v for v, _n in Counter(
        r["region_id"] for r in rows if r["region_id"]).most_common(1)), None)
    spots = {r["spot_id"]: r for r in rows if r["spot_id"] is not None}
    if spot_id is not None and spot_id in spots:
        r0 = spots[spot_id]
    elif len(spots) == 1:
        r0 = next(iter(spots.values()))
    else:
        r0 = None
    spot_short = ((r0["spot_short"] or r0["spot_name"] or "").strip()
                  if r0 else "")
    province = regions.region_display(rid) if rid and rid != "GLOBAL" else ""
    return {"date": date, "n_species": len(order), "n_photos": len(rows),
            "species": [best[c] for c in order],
            "province": province, "spot_short": spot_short or None,
            "has_spot": bool(spots), "region_id": rid}


def _day_photo_image(lib, sp: dict, need_px: int,
                     cache: dict | None = None) -> QImage:
    """收获卡格内照片(高清直读原图, 2026-12-14重做): 旧版每格都吃256px
    缩略图, 大卡上放大一倍全是糊图——这里按目标物理尺寸直接解码原图
    (EXIF已转正), 只缩不放; 档位分桶(720/1200/2000)让对话框里改主题/
    署名等小改动直接命中缓存, 不必反复解40MP原图。原图不在(移动盘没插)
    才退磁盘缩略缓存。cache=调用方持有的 {(path,hash,bucket): QImage}。"""
    # 档位分桶(720/1200/2000); 需求超过2000时顶档跟着需求走(上限4000):
    # 当天只有一两种时单格很大, 卡死2000会把大原图放大出糊图
    bucket = (min(4000, int(need_px)) if need_px > 2000
              else 2000 if need_px > 1200
              else (1200 if need_px > 640 else 720))
    key = (sp.get("path") or "", sp.get("hash") or "", bucket)
    if cache is not None and key in cache:
        return cache[key]
    img = QImage()
    path = sp.get("path") or ""
    if path and Path(path).exists():
        try:
            from PIL import Image, ImageOps
            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                if max(im.size) > bucket:
                    im.thumbnail((bucket, bucket), Image.LANCZOS)
                w, h = im.size
                data = im.tobytes()
                img = QImage(data, w, h, w * 3,
                             QImage.Format.Format_RGB888).copy()
        except Exception:
            img = QImage(path)          # Pillow不认的格式交给Qt解码
    if img.isNull():
        from ..media import cached_thumbnail, ensure_thumbnail
        hsh = sp.get("hash") or ""
        tp = None
        if hsh:
            for sz in (1024, 512, DAY_CARD_THUMB):
                tp = cached_thumbnail(lib.root, hsh, sz)
                if tp is not None:
                    break
            if tp is None and path:
                tp = ensure_thumbnail(lib.root, path, hsh, 512)
        if tp is not None:
            img = QImage(str(tp))
    if cache is not None:
        cache[key] = img
    return img


def _day_focus(sp: dict, img_w: int | None = None,
               img_h: int | None = None) -> tuple[float, float]:
    """收获卡格内裁剪锚(归一化[0,1]): 眼点优先(eye_json=整图归一化),
    没有退检测框中心(box_json=原图像素坐标), 都没有=正中。

    img_w/img_h=实际载入的图宽高(EXIF转正后): 若与库存width/height
    方向相反(EXIF旋转与存库宽高颠倒), 归一化坐标整体错位, 任何锚都
    不可信——直接回正中(宁枉勿纵, 头不会被裁出格)。"""
    w = int(sp.get("width") or 0)
    h = int(sp.get("height") or 0)
    if img_w and img_h and w > 0 and h > 0 \
            and (img_w > img_h) != (w > h):
        return (0.5, 0.5)

    def _norm(v) -> tuple[float, float] | None:
        try:
            fx, fy = float(v[0]), float(v[1])
        except (TypeError, ValueError, IndexError):
            return None
        if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
            return None
        return (min(1.0, max(0.0, fx)), min(1.0, max(0.0, fy)))

    eye = sp.get("eye_json")
    if eye:
        try:
            v = json.loads(eye) if isinstance(eye, str) else eye
        except Exception:
            v = None
        pt = _norm(v) if isinstance(v, (list, tuple)) else None
        if pt is not None:
            return pt
    box = sp.get("box_json")
    if box and w > 0 and h > 0:
        try:
            b = json.loads(box) if isinstance(box, str) else box
            fx = (float(b[0]) + float(b[2])) / 2 / w
            fy = (float(b[1]) + float(b[3])) / 2 / h
        except Exception:
            return (0.5, 0.5)
        if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
            return (0.5, 0.5)
        return (fx, fy)
    return (0.5, 0.5)


def _day_row_partition(ar: list[float], R: int, avg: float, avail_w: float,
                       gap: float, limits: list[float] | None
                       ) -> list[tuple[int, int]] | None:
    """DP 分行(硬约束, 2026-12-14 v2): 把 ar 按原顺序精确切成 R 个非空
    连续行, 最小化 Σ(行宽和−均值)², 约束:
    · 非末行(r<R)行宽和 ≥ 0.80×均值——中段/顶部出稀疏行(左右参差、
      上窄下宽)的根源, 直接禁掉; 末行不设限(居中收尾是唯一允许的稀疏行);
    · 每行 ≤6 格, 除非 N>6·R 连这点都做不到(该档整体放宽上限);
    · max_hs 限高: 非末行的行自然高 > 行内最小 max_hs 的 1.15 倍 = 要把小
      原图放大出糊格, 该划分不可行(limits=None 表示不限; 放大 ≤15% 看不出,
      放行); 末行会被压到与上一行同高再居中, 这里不卡, 由调用方按画高复核。
    无可行划分返回 None(该 R 整档跳过)。返回 [(起,止)...] R 段。"""
    n = len(ar)
    pre = [0.0]
    for v in ar:
        pre.append(pre[-1] + v)
    INF = float("inf")
    dp = [[INF] * (n + 1) for _ in range(R + 1)]
    par = [[-1] * (n + 1) for _ in range(R + 1)]
    dp[0][0] = 0.0
    sparse_min = 0.8 * avg
    for j in range(1, R + 1):
        for i in range(j, n - (R - j) + 1):
            best = INF
            bx = -1
            for x in range(j - 1, i):
                if dp[j - 1][x] == INF:
                    continue
                k = i - x
                if k > 6 and n <= 6 * R:
                    continue
                s = pre[i] - pre[x]
                if j < R and s < sparse_min - 1e-6:
                    continue
                # 限高只卡非末行: 末行会被压到与上一行同高再居中, 画高要等
                # 行高齐平后才知道, 由调用方按画高复核(见 _day_pick_candidate)
                if limits is not None and j < R:
                    # 放大≤15%看不出, 放行
                    hnat = (avail_w - gap * (k - 1)) / s
                    if hnat > 1.15 * min(limits[x:i]) + 1e-6:
                        continue
                cost = dp[j - 1][x] + (s - avg) ** 2
                if cost < best:
                    best = cost
                    bx = x
            dp[j][i] = best
            par[j][i] = bx
    if dp[R][n] == INF:
        return None
    bounds: list[tuple[int, int]] = []
    i = n
    for j in range(R, 0, -1):
        x = par[j][i]
        bounds.append((x, i))
        i = x
    bounds.reverse()
    return bounds


def _day_pick_candidate(ar: list[float], avail_w: float, avail_h: float,
                        gap: float, label_h: float,
                        limits: list[float] | None
                        ) -> tuple[int, list, list[float], list, list[float]] \
        | None:
    """行数候选 R=1..min(N,8) 逐档: DP 分行 → 行高齐平(v3) → 放不下才
    全体等比压高(f<0.6 弃) → 择优: 先零压缩(f=1), 其中取照片总面积
    最大; 全压缩则取 f 最大、再比面积。无可行档返回 None。

    行高齐平(2026-12-14 验收③): H=非末行最小自然高(R=1=该行终高);
    自然高与 H 相差 ≤12% 的行(含末行)一律画到同一高度 H, 格宽仍按
    自然高算(Σw+gap=avail_w → 整行铺满)——照片最多纵向裁 ~10.7%,
    3% 的行高差不再产生看得见的窄行; 差 >12% 的行保持自然高(非末行
    照常铺满; 末行=唯一稀疏居中行, 等比不裁)。"""
    n = len(ar)
    s_tot = sum(ar)
    inf = float("inf")
    cands: list[tuple[float, float, int, list, list[float], list,
                      list[float]]] = []
    for R in range(1, min(n, 8) + 1):
        avg = s_tot / R
        bounds = _day_row_partition(ar, R, avg, avail_w, gap, limits)
        if bounds is None:
            continue
        ks = [b - a for a, b in bounds]
        h_nat = [(avail_w - gap * (kk - 1)) / sum(ar[a:b])
                 for (a, b), kk in zip(bounds, ks)]
        if R == 1:
            # 单行: 自然高不超源高1.15倍=整行铺满(放大≤15%看不出); 超了就
            # 压到源高1.15倍、等比居中——不把小原图硬拉成整幅糊图
            lim = min(limits[0:ks[0]]) if limits is not None else inf
            H = min(h_nat[0], avail_h - label_h, 1.15 * lim)
            if H <= 0:
                continue
        else:
            H = min(h_nat[:R - 1])
        hs: list[float] = []              # 各行画高(齐平后)
        nats: list[float] = []            # 各行格宽所依据的自然高(=w/ar)
        flush: list[bool] = []            # 铺满行=True; 唯一稀疏末行=False
        for r, (a, b) in enumerate(bounds):
            nat = h_nat[r]
            if H / 1.12 <= nat <= 1.12 * H:
                hs.append(H)              # 齐平行: 高=H, 宽=自然高×比(铺满)
                nats.append(nat)
                flush.append(True)
            elif r == R - 1:
                hh_r = min(nat, H)        # 唯一稀疏末行: 等比不裁, 居中
                hs.append(hh_r)
                nats.append(hh_r)
                flush.append(False)
            else:
                hs.append(nat)            # 差>12%: 保持自然高, 照常铺满
                nats.append(nat)
                flush.append(True)
        if limits is not None and any(
                hv > 1.15 * min(limits[a:b]) + 1e-6
                for hv, (a, b) in zip(hs, bounds)):
            continue        # 画高(齐平/压高后)仍超源高1.15倍=要放大出糊格
        total = sum(hs) + R * label_h + gap * (R - 1)
        if total <= avail_h:                      # 零压缩优先
            f = 1.0
            hh = hs
        else:                                     # 整体等比压高
            den = avail_h - R * label_h - gap * (R - 1)
            if den <= 0:
                continue
            f = den / sum(hs)
            if f < 0.6:
                continue
            hh = [x * f for x in hs]
        # 宽度: 铺满行恒整行铺满(压缩时宽度不动, 只纵向多裁);
        # 稀疏末行等比(画多高宽就多宽)水平居中
        w_rows = [[(nats[ri] if flush[ri] else hh[ri]) * ar[i]
                   for i in range(a, b)]
                  for ri, (a, b) in enumerate(bounds)]
        area = sum(sum(ws) * hv for ws, hv in zip(w_rows, hh))
        cands.append((f, area, R, bounds, hh, w_rows, nats))
    if not cands:
        return None
    free = [c for c in cands if c[0] >= 1.0]
    if free:
        _, _, R, bounds, hh, w_rows, nats = max(free, key=lambda c: c[1])
    else:
        _, _, R, bounds, hh, w_rows, nats = max(
            cands, key=lambda c: (c[0], c[1]))
    return R, bounds, hh, w_rows, nats


def day_justified_layout(ratios: list[float], avail_w: float, avail_h: float,
                         gap: float = 24.0, label_h: float = 58.0,
                         max_hs: list[float] | None = None) -> list[dict]:
    """收获卡 justified 自适应网格(纯函数, 渲染与验证共用; 2026-12-14 v3)。

    输入 ratios=每格自然宽高比 w/h(「+k 种」格传 1.0); max_hs=每格照片
    最大可用高(设计px, =min(src_h, src_w/ar)/k, None/inf=不限, 防小原图
    被放大出糊格)。输出每格 {x,y,w,h,row,nat_h}(相对网格框原点;
    nat_h=该格宽度所依据的行自然高=w/ar, 供验证算裁剪率)。
    规则(稀疏行只许末行、同行等高、行行铺满、余量摊进间距):
    · 有效比软夹到 [0.62, 1.65]——竖图出竖格、横图出横格, 零形变;
    · 行数 R=1..min(N,8), DP 最小化 Σ(行宽和−均值)², 硬约束: 非末行
      行宽和 ≥ 0.80×均值(稀疏行只许末行)、每行 ≤6 格(N>6R 除外)、
      行自然高 ≤ 行内最小 max_hs 的 1.15 倍(单行按原图像素封顶居中);
    · 行高齐平: 与最小行高差 ≤12% 的行(含末行)画到同一高度, 宽仍按
      各自自然高算 → 每行都整行铺满, 照片纵向最多裁 ~10.7%;
    · 差 >12% 的行保持自然高(非末行照常铺满; 末行=唯一稀疏行, 等比
      居中不裁);
    · 放不下全体等比压高(f<0.6 弃该档), 铺满行宽度不动只多纵向裁;
    · 择优: 零压缩档里取照片总面积最大; 全压缩取 f 最大再比面积;
    · 富余高度摊进行间距(s=min(60, 余量/2/(R+1)))与上下等距外边距。
    不变量: 每格 0≤x, x+w≤avail_w+0.5, 0≤y, y+h+label_h≤avail_h+0.5。
    """
    n = len(ratios)
    if n == 0:
        return []
    ar = [min(1.65, max(0.62, float(r))) for r in ratios]
    inf = float("inf")
    limits: list[float] | None = None
    if max_hs is not None:
        limits = []
        for i in range(n):
            v = max_hs[i] if i < len(max_hs) else None
            try:
                v = float(v)
            except (TypeError, ValueError):
                v = inf
            limits.append(v if v == v and 0 < v < inf else inf)
    picked = _day_pick_candidate(ar, avail_w, avail_h, gap, label_h, limits)
    if picked is None and limits is not None:
        # max_hs 让所有档都不可行(图源普遍过小): 放开限高保出图
        picked = _day_pick_candidate(ar, avail_w, avail_h, gap, label_h, None)
    if picked is None:
        # 极端小画布兜底(防御): 单行整行铺满, 高夹到能给的
        s_tot = sum(ar)
        h = min((avail_w - gap * (n - 1)) / s_tot,
                max(40.0, avail_h - label_h))
        R, bounds = 1, [(0, n)]
        hh = [max(1.0, h)]
        w_rows = [[hh[0] * v for v in ar]]
        nats = [hh[0]]
    else:
        R, bounds, hh, w_rows, nats = picked

    # 富余高度摊进行距+上下外边距(不再两大块空白)
    total = sum(hh) + R * label_h + gap * (R - 1)
    leftover = max(0.0, avail_h - total)
    s = min(60.0, leftover * 0.5 / (R + 1))
    y = max(0.0, (leftover - s * (R - 1)) / 2.0)
    row_gap = gap + s
    out: list[dict] = []
    for ri, ((a, b), ws) in enumerate(zip(bounds, w_rows)):
        row_w = sum(ws) + gap * (len(ws) - 1)
        # 齐平行/自然行=左右对齐铺满; 唯有稀疏末行按自身宽居中
        x = 0.0 if row_w >= avail_w - 0.5 else max(0.0, (avail_w - row_w) / 2)
        for i in range(a, b):
            out.append({"x": x, "y": y, "w": ws[i - a], "h": hh[ri],
                        "row": ri, "nat_h": nats[ri]})
            x += ws[i - a] + gap
        y += hh[ri] + label_h + row_gap
    return out


def build_day_card(lib, date: str, spot_id: int | None, *, layout: str,
                   theme: str, show_spot: bool, photographer: str,
                   out_size: int, _cache: dict | None = None) -> QImage:
    """渲染今日收获卡(WP-CARD)。像素尺寸与现有分享卡同法: 卡宽=out_size
    (标准2000/高清3000), 整卡按比例渲染——设计坐标DESIGN_W×版式总高
    (3:5=2667 / 3:4=2133)经画笔等比放大, 故 2000 档 3:5 实际
    2000×3334、3:4 为 2000×2666; 3000 档分别为 3000×5001 / 3000×3999。
    圆角沿用库设置card_rounded(与单卡/批量卡同一开关)。

    _cache=可选的高清解码缓存({(path,hash,bucket): QImage}, 对话框跨
    选项改动复用); 2026-12-14重做: 网格改 justified 自适应布局
    (day_justified_layout), 照片按原始方向出格+眼点/框心聚焦裁剪
    (_day_photo_image 高清直读原图, 不再放大256px缩略图)。"""
    key = layout if layout in XHS_LAYOUTS else "3:5"     # 只认两档, 兜底竖版
    tc = THEMES.get(theme, THEMES["light"])
    k = (int(out_size) or CARD_W) / DESIGN_W
    W, H = DESIGN_W, XHS_LAYOUTS[key][0]

    data = day_card_data(lib, date, spot_id)
    place = day_place_line(data["province"], data["spot_short"] or "",
                           show_spot, data["has_spot"])
    rounded = True
    try:
        rounded = lib.get_setting("card_rounded", "1") == "1"
    except Exception:
        pass

    img = QImage(round(W * k), round(H * k),
                 QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.scale(k, k)
    p.setClipPath(_card_path(W, H, RADIUS if rounded else 0))
    p.fillRect(0, 0, W, H, QColor(tc["bg"]))

    # ---- 头部: 标题 / 日期 / 地点(行距收紧, 给照片网格让位) ----
    p.setPen(QColor(tc["title"]))
    p.setFont(_font(96, 900))
    p.drawText(QRectF(PAD, 68, W - PAD * 2, 130),
               Qt.AlignLeft | Qt.AlignVCenter, t("今日收获", "Day's haul"))
    bits = (date or "").split("-")
    date_txt = " · ".join(bits) if len(bits) == 3 else (date or "")
    p.setFont(_font(48, 600))
    p.drawText(QRectF(PAD, 198, W - PAD * 2, 66),
               Qt.AlignLeft | Qt.AlignVCenter, date_txt)
    if place:
        p.setPen(QColor(tc["meta"]))
        p.setFont(_font(44, 500))
        fm = p.fontMetrics()
        p.drawText(QRectF(PAD, 260, W - PAD * 2, 60),
                   Qt.AlignLeft | Qt.AlignVCenter,
                   _fit(fm, place, Qt.ElideRight, W - PAD * 2))

    # ---- 鸟种网格: justified 自适应行(竖图竖格/横图横格, 垂直居中) ----
    cells, overflow = day_grid_cells(data["species"])
    total = len(cells) + (1 if overflow else 0)
    footer_h = 110                                       # 底行logo高
    gy0 = 336 if place else 284                          # 网格可用区
    gy1 = H - PAD - footer_h - 24
    avail_w = W - PAD * 2
    avail_h = gy1 - gy0
    # 每格需要的物理像素(决定解码档位): 鸟种越少单格越大——1~2 种时单格
    # 可占大半张卡; 3~6 种时一行两三张; 7 种以上一行四张起
    need_px = max(720, int(out_size * (1.15 if total <= 2
                                      else 0.6 if total <= 6 else 0.4)))
    ratios: list[float] = []
    ims: list[QImage] = []
    for sp in cells:
        im = _day_photo_image(lib, sp, need_px, _cache)
        ims.append(im)
        if im is not None and not im.isNull():
            ratios.append(im.width() / max(1, im.height()))
        else:
            w0, h0 = int(sp.get("width") or 0), int(sp.get("height") or 0)
            ratios.append(w0 / h0 if w0 > 0 and h0 > 0 else 4 / 3)
    if overflow:
        ratios.append(1.0)
    # max_hs=每格照片最大可用高(设计px): 行自然高超过它=小原图要放大出
    # 糊格, 该行不可行(源像素取载入图=解码缓存实有的清晰度, 原图缺失走
    # 缩略缓存时同样生效); 「+k 种」格无照片不限
    max_hs: list[float] = []
    for i, sp in enumerate(cells):
        im = ims[i]
        if im is not None and not im.isNull():
            src_w, src_h = im.width(), im.height()
        else:
            src_w = int(sp.get("width") or 0)
            src_h = int(sp.get("height") or 0)
        ar_eff = min(1.65, max(0.62, ratios[i]))
        max_hs.append(min(src_h, src_w / ar_eff) / k
                      if src_w > 0 and src_h > 0 else math.inf)
    if overflow:
        max_hs.append(math.inf)
    tiles = day_justified_layout(ratios, avail_w, avail_h,
                                 gap=DAY_GAP, label_h=DAY_LABEL_H,
                                 max_hs=max_hs)
    # 全卡一个名字字号: 窄格不再单独缩号参差不齐(2026-12-14验收)
    name_sizes = []
    for i, tl in enumerate(tiles):
        if overflow and i == total - 1:
            continue
        nm = cells[i]["cn"] or ""
        if nm:
            base_size = int(min(46, max(28, tl["w"] * 0.14)))
            name_sizes.append(day_name_font(nm, tl["w"], base_size)[0])
    name_size = min(name_sizes) if name_sizes else 40
    for i, tl in enumerate(tiles):
        cx = PAD + tl["x"]
        cy = gy0 + tl["y"]
        cw, ch = tl["w"], tl["h"]
        is_more = overflow and i == total - 1
        p.save()
        cell_path = QPainterPath()
        cell_path.addRoundedRect(QRectF(cx, cy, cw, ch),
                                 18 if rounded else 0, 18 if rounded else 0)
        p.setClipPath(cell_path)
        if is_more:
            p.fillRect(QRectF(cx, cy, cw, ch), QColor(tc["line"]))
            p.setPen(QColor(tc["pill_bg"]))
            p.setFont(_font(int(max(36, min(72, cw * 0.24))), 800))
            p.drawText(QRectF(cx, cy, cw, ch), Qt.AlignCenter,
                       t(f"+{overflow} 种", f"+{overflow} more"))
        else:
            im = ims[i]
            tw, th = round(cw * k), round(ch * k)
            if im is None or im.isNull() or tw <= 0 or th <= 0:
                p.fillRect(QRectF(cx, cy, cw, ch), QColor("#D8D8DE"))
            else:
                scaled = im.scaled(tw, th, Qt.KeepAspectRatioByExpanding,
                                   Qt.SmoothTransformation)
                fx, fy = _day_focus(cells[i], im.width(), im.height())
                sx = round((scaled.width() - tw)
                           * min(1.0, max(0.0, fx)))
                sy = round((scaled.height() - th)
                           * min(1.0, max(0.0, fy)))
                # 源矩形=目标物理像素: 1:1 贴图, 不再重采样
                p.drawImage(QRectF(cx, cy, cw, ch), scaled,
                            QRectF(float(sx), float(sy), tw, th))
        p.restore()
        if not is_more:
            nm = cells[i]["cn"] or ""
            p.setPen(QColor(tc["title"]))
            p.setFont(_font(name_size, 700))
            fm = p.fontMetrics()
            p.drawText(QRectF(cx, cy + ch + 8, cw, 46),
                       Qt.AlignCenter,
                       _fit(fm, nm, Qt.ElideRight, cw))

    # ---- 底行: 「N 种 · M 张 · 拍摄者」 + 品牌落款+logo(照现有卡) ----
    by = H - PAD - footer_h + 10
    n, m = data["n_species"], data["n_photos"]
    count_txt = t(f"{n} 种 · {m} 张", f"{n} species · {m} photos")
    photog = (photographer or "").strip()
    if photog:
        count_txt += " · " + photog
    logo = _logo_pixmap()
    lw = int(logo.width() * footer_h / logo.height()) \
        if not logo.isNull() else 108
    p.setPen(QColor(tc["title"]))
    p.setFont(_font(52, 800))
    fm = p.fontMetrics()
    p.drawText(QRectF(PAD, by, W - PAD * 2 - lw - 24, footer_h),
               Qt.AlignLeft | Qt.AlignVCenter,
               _fit(fm, count_txt, Qt.ElideRight, W - PAD * 2 - lw - 24))
    p.setPen(QColor(tc["meta"]))
    p.setFont(_font(34, 500, italic=True))
    brand = "produced by BirdTrace"
    bw = p.fontMetrics().horizontalAdvance(brand)
    p.drawText(QRectF(W - PAD - lw - bw - 16, by + footer_h - 52, bw + 4, 44),
               Qt.AlignRight | Qt.AlignVCenter, brand)
    if not logo.isNull():
        p.drawPixmap(int(W - PAD - lw + 8), int(by) - 6,
                     logo.scaled(lw, footer_h, Qt.KeepAspectRatio,
                                 Qt.SmoothTransformation))
    else:
        _draw_bird_logo(p, W - PAD + 8, by + footer_h - 10, 108)

    p.end()
    return img
