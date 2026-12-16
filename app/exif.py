# -*- coding: utf-8 -*-
"""EXIF提取(Pillow) + HEIC支持。"""
from __future__ import annotations

import math
import re

import pillow_heif
from PIL import Image, ImageOps

pillow_heif.register_heif_opener()

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".mpo", ".bmp", ".tif", ".tiff"}


def _ratio_to_float(v) -> float | None:
    if v is None:
        return None
    try:
        if isinstance(v, tuple):
            num, den = v
            return float(num) / float(den) if den else None
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, str) and "/" in v:
            num, den = v.split("/", 1)
            return float(num) / float(den) if float(den) else None
        return float(v)
    except Exception:
        return None


def _gps_dms_to_deg(v) -> float | None:
    """BT-MAP-003: 度分秒 → 十进制度，严格校验分/秒范围与有限数值。"""
    try:
        if not isinstance(v, (tuple, list)) or len(v) != 3:
            return None
        d = _ratio_to_float(v[0])
        m = _ratio_to_float(v[1])
        s = _ratio_to_float(v[2])
    except Exception:
        return None
    if d is None or m is None or s is None:
        return None
    if not all(math.isfinite(x) for x in (d, m, s)):
        return None
    # DMS: 度非负，分/秒必须落在 [0, 60)
    if d < 0 or m < 0 or s < 0 or m >= 60 or s >= 60:
        return None
    deg = d + m / 60.0 + s / 3600.0
    return deg if math.isfinite(deg) else None


def _gps_ref(gps_ifd: dict, key: int, allowed: set[str]) -> str | None:
    """BT-MAP-003: 读方向 Ref。缺失/空→""（视为正向默认，兼容旧数据）；
    合法→标准化字母；存在但非法→None（整组 GPS 作废）。"""
    raw = gps_ifd.get(key)
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("ascii")
        except Exception:
            return None
    if not isinstance(raw, str):
        return None
    s = raw.strip().upper()
    if not s:
        return ""
    return s if s in allowed else None


def _gps_to_degrees(gps_ifd: dict, key_lat: int, key_lon: int,
                    ref_lat: int, ref_lon: int) -> tuple[float | None, float | None]:
    """BT-MAP-003: GPS 范围/方向/NaN 校验；任何非法 GPS 返回 (None, None)，
    不影响其他 EXIF 字段。合法值解析口径不变。"""
    def one(key, ref_key, allowed, neg_ref):
        if key not in gps_ifd:
            return None, False
        deg = _gps_dms_to_deg(gps_ifd.get(key))
        if deg is None:
            return None, True
        ref = _gps_ref(gps_ifd, ref_key, allowed)
        if ref is None:
            return None, True
        if ref == neg_ref:
            deg = -deg
        if not math.isfinite(deg):
            return None, True
        return deg, False

    lat, lat_bad = one(key_lat, ref_lat, {"N", "S"}, "S")
    lon, lon_bad = one(key_lon, ref_lon, {"E", "W"}, "W")
    if lat_bad or lon_bad:
        return None, None
    if lat is not None and not (-90.0 <= lat <= 90.0):
        return None, None
    if lon is not None and not (-180.0 <= lon <= 180.0):
        return None, None
    return lat, lon


# ---------- 文件自带星级(2026-12-13): 只读不写 ----------
# Windows 资源管理器「详细信息-分级」在文件里的两种落点:
# ① JPEG APP1 段的 XMP xmp:Rating(命名空间 http://ns.adobe.com/xap/1.0/);
# ② EXIF IFD0 的 0x4746 Rating。两处都有时 Windows 按 XMP 显示(实测)。
XMP_NS = "http://ns.adobe.com/xap/1.0/"


def _to_rating(v) -> int:
    """星级值归一: 只认 1~5 整数; 0/-1(Lightroom 拒绝旗标)/空/乱码一律
    视为无星级。"""
    try:
        n = int(str(v).strip())
    except (TypeError, ValueError):
        return 0
    return n if 1 <= n <= 5 else 0


def _percent_to_rating(pct: int) -> int:
    """xmp:RatingPercent(0~99)→星级, 阈值=Windows 资源管理器口径。"""
    for lo, hi, stars in ((1, 12, 1), (13, 37, 2), (38, 62, 3),
                          (63, 87, 4), (88, 99, 5)):
        if lo <= pct <= hi:
            return stars
    return 0


def _xmp_prefixes(xmp: str) -> list[str]:
    """XMP 包里映射到 xap/1.0 命名空间的前缀(标准 xmp: 兜底排最前)。"""
    out = ["xmp"]
    for m in re.finditer(r'xmlns:([\w.-]+)\s*=\s*"([^"]*)"', xmp):
        if m.group(2) == XMP_NS and m.group(1) not in out:
            out.append(m.group(1))
    return out


def _xmp_field(xmp: str | None, name: str) -> str | None:
    """取 XMP 里 xap/1.0 命名空间的简单字段值; 元素形式优先于属性形式
    (同一文件两种都写时内容一致, 先后无实别, 但按规范形式定序)。
    有意用正则不引 XML 依赖, 局限: 前缀按包内 xmlns 声明解析, 默认
    命名空间下的无前缀 <Rating> 不认(实文件极罕见); XMP 段超 JPEG
    64KB 上限被拆分时只读到前段(星级字段都在段头附近, 实际无碍)。"""
    if not xmp:
        return None
    prefixes = _xmp_prefixes(xmp)
    for p in prefixes:      # 元素形式: <xmp:Rating>4</xmp:Rating>
        m = re.search(r"<%s:%s(?:\s[^>]*)?>([^<]*)" % (re.escape(p), name), xmp)
        if m:
            return m.group(1)
    for p in prefixes:      # 属性形式: <rdf:Description xmp:Rating="4" ...>
        m = re.search(r"%s:%s\s*=\s*[\"']([^\"']*)[\"']" % (re.escape(p), name),
                      xmp)
        if m:
            return m.group(1)
    return None


def _rating_from_sources(xmp: str | None, exif_tag) -> int:
    """统一取值优先级: XMP xmp:Rating > EXIF 0x4746 > xmp:RatingPercent
    换算(Windows 口径); 都没有→0。

    BT-META-001: 区分「XMP Rating 字段缺失」与「明确写出的值」。
    XMP Rating 一旦存在（非空）：1~5 返回该星；0/-1(拒绝旗标)及其他
    非 1~5 值均为明确无星（返回 0，不再回落 EXIF 0x4746 / Percent）；
    只有字段缺失（或为空）时才按原优先级回落 EXIF，再回落 Percent。"""
    raw = _xmp_field(xmp, "Rating")
    if raw is not None and str(raw).strip() != "":
        try:
            n = int(str(raw).strip())
        except (TypeError, ValueError):
            return 0       # 字段存在但非数值：明确结果，不回落旧 EXIF
        return n if 1 <= n <= 5 else 0
    r = _to_rating(exif_tag)
    if r:
        return r
    # RatingPercent 只在 XMP Rating 缺失时用(有的软件只写百分比档)
    try:
        return _percent_to_rating(
            int(str(_xmp_field(xmp, "RatingPercent")).strip()))
    except (TypeError, ValueError):
        return 0


def read_rating(path: str) -> int:
    """读照片文件里其他软件写入的星级(0=无; 1~5)。任何异常一律返回 0,
    绝不抛出(坏文件/非图片/路径不存在都算无星级); 只读文件, 绝不写回。
    JPEG 必须支持好(XMP+EXIF 双路); PNG/TIFF/WebP/HEIC 等只要 Pillow
    的 getexif() 能给出 0x4746 就顺带支持, 不单独解析容器(它们内嵌的
    XMP 不读——Pillow 原生拿不到, 不为此引依赖)。"""
    try:
        xmp = None
        try:    # JPEG APP1 XMP(只读头部, 不为读星级整读大文件);
                # 其他格式/无段 read_xmp_head 返回 None
            from .core.xmp_write import read_xmp_head
            xmp = read_xmp_head(path)
        except Exception:
            xmp = None
        exif_tag = None
        try:
            with Image.open(path) as im:
                exif_tag = im.getexif().get(0x4746)
        except Exception:
            exif_tag = None
        return _rating_from_sources(xmp, exif_tag)
    except Exception:
        return 0


def read_exif(path: str) -> dict:
    """返回规范化EXIF字段; 无EXIF返回空字段。"""
    ex: dict = {}
    try:
        with Image.open(path) as im:
            ex["width"], ex["height"] = im.size
            exif = im.getexif()
            # 文件自带星级(2026-12-13): EXIF 0x4746 直接复用已打开的 exif,
            # XMP 只读头部(read_xmp_head, 不为星级整读大文件; 失败只影响
            # 本字段, 不让 read_exif 整体失败); 放在空 exif 早退之前——
            # 纯 XMP 星级、无 EXIF 的文件也要带上。
            try:
                from .core.xmp_write import read_xmp_head
                ex["rating"] = _rating_from_sources(read_xmp_head(path),
                                                    exif.get(0x4746))
            except Exception:
                ex["rating"] = 0
            if not exif:
                return ex
            ex["orientation"] = exif.get(274)
            ex["make"] = (exif.get(271) or "").strip() or None
            ex["model"] = (exif.get(272) or "").strip() or None
            ex["artist"] = (exif.get(315) or "").strip() or None
            exif_ifd = exif.get_ifd(0x8769)
            dt = exif_ifd.get(36867) or exif.get(306)
            if dt:
                # "YYYY:MM:DD HH:MM:SS" -> "YYYY-MM-DD HH:MM:SS"
                s = str(dt).strip()
                parts = s.split(" ", 1)
                if len(parts) == 2 and ":" in parts[0]:
                    ex["dt_original"] = parts[0].replace(":", "-") + " " + parts[1]
                else:
                    ex["dt_original"] = s
            ex["iso"] = exif_ifd.get(34855)
            exposure = _ratio_to_float(exif_ifd.get(33434))
            if exposure:
                ex["exposure"] = (f"1/{round(1/exposure)}" if exposure < 1
                                  else f"{exposure:g}")
            ex["fnum"] = _ratio_to_float(exif_ifd.get(33437))
            ex["focal_len"] = _ratio_to_float(exif_ifd.get(37386))
            lens = exif_ifd.get(42036)
            ex["lens"] = (str(lens).strip() or None) if lens else None
            gps = exif.get_ifd(0x8825)
            if gps:
                ex["gps_lat"], ex["gps_lon"] = _gps_to_degrees(
                    gps, 2, 4, 1, 3)  # GPSLatitude(2)/Ref(1), Longitude(4)/Ref(3)
    except Exception as e:
        ex["error"] = str(e)
    return ex


def month_of(dt_original: str | None, fallback_month: int = 1) -> int:
    if dt_original and len(dt_original) >= 7:
        try:
            return int(dt_original[5:7])
        except ValueError:
            pass
    return fallback_month


def load_rgb(path: str):
    from PIL import ImageOps
    import numpy as np
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        return np.asarray(im)
