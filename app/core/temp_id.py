# -*- coding: utf-8 -*-
"""临时识别共享逻辑: RAW解码 / 内嵌JPEG提取 / 请求行与响应解析(纯函数)。

临时识别有两处入口——旧的单张对话框(app/ui/temp_id_dialog.py)与主窗口
批量识别页(app/ui/temp_id_page.py)。两者走同一条识别链路(常驻子进程
--recognize-worker, 协议见 app/ai/recognize_sub), 这里把与界面无关的
纯函数抽到一处, 两个入口都从这里导入, 保证协议/解码行为不漂移。

红线: 识别管线本体(app/ai/*)只读, 本模块只做调用侧拼装; 结果只在
内存里展示, 绝不写 photos/records——落盘仅限 %TEMP%/birdtrace_tmpid/
下的解码中间文件(与旧对话框同一做法)。
"""
from __future__ import annotations

from pathlib import Path

# 相机RAW格式(rawpy/LibRaw解码): 索尼/佳能/尼康/富士/奥巴/松下/宾得/三星/DNG
RAW_EXTS = (".arw", ".cr2", ".cr3", ".nef", ".raf", ".orf", ".rw2",
            ".dng", ".pef", ".srw")
# 普通图片格式(与旧对话框一致的口径)
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")
# 临时识别接受的全部后缀(拖放/选图/粘贴路径共用)
ACCEPT_EXTS = IMAGE_EXTS + RAW_EXTS


def tmp_dir() -> Path:
    """临时识别工作目录(%TEMP%/birdtrace_tmpid): 剪贴板图与RAW解码的
    中间JPG都放这里, 不进照片库。"""
    import tempfile
    d = Path(tempfile.gettempdir()) / "birdtrace_tmpid"
    d.mkdir(exist_ok=True)
    return d


def collect_images(paths, max_depth: int = 1) -> list[Path]:
    """拖入/选择的路径→可识别图片清单: 文件按后缀过滤; 文件夹取其中
    图片(可递归 max_depth 层, 默认1层)。保持传入顺序, 文件夹内按名排序。"""
    out: list[Path] = []

    def scan_dir(d: Path, depth: int):
        try:
            children = sorted(d.iterdir())
        except OSError:
            return
        for c in children:
            if c.is_file() and c.suffix.lower() in ACCEPT_EXTS:
                out.append(c)
            elif c.is_dir() and depth < max_depth:
                scan_dir(c, depth + 1)

    for p in paths:
        pp = Path(p)
        if pp.is_dir():
            scan_dir(pp, 0)
        elif pp.is_file() and pp.suffix.lower() in ACCEPT_EXTS:
            out.append(pp)
    return out


def region_param(region: str) -> str:
    """请求行用的地区参数: GLOBAL/空 → 空串(协议约定)。"""
    return "" if not region or region == "GLOBAL" else region


def request_line(pid: int, path, region: str) -> bytes:
    """拼一行子进程请求: pid\\t路径\\t地区\\t月(留空)\\n。"""
    return f"{pid}\t{path}\t{region}\t\n".encode("utf-8")


def parse_response(text: str) -> dict | None:
    """解析子进程stdout一行: JSON→dict; EP告警等杂线/坏JSON→None。
    过期pid的过滤由调用方做(各自有自己的当前pid)。"""
    line = text.strip()
    if not line.startswith("{"):
        return None
    try:
        import json
        return json.loads(line)
    except ValueError:
        return None


def extract_embedded_jpeg(path: Path, tmp_dir: Path) -> Path | None:
    """TIFF系RAW抠出相机内嵌的最大JPEG(FastStone同款思路)。

    NEF/ARW/CR2/RAF/ORF/RW2等都是TIFF容器, 内嵌相机自己渲染的JPEG预览
    (NEF含全尺寸约5MB)—— LibRaw追不上的新压缩档(尼康HE等)照样有预览可
    用。CR3(ISO-BMFF容器)不适用, 但LibRaw本就支持CR3, 走不到这里。
    成功返回临时JPG路径; 非TIFF/无内嵌JPEG/解析异常返回None。"""
    import struct
    try:
        data = path.read_bytes()
        if data[:2] not in (b"II", b"MM"):
            return None
        bo = "<" if data[:2] == b"II" else ">"

        def parse_ifd(off):
            n = struct.unpack_from(bo + "H", data, off)[0]
            ent = {}
            for i in range(n):
                e = off + 2 + i * 12
                tag, typ, cnt = struct.unpack_from(bo + "HHI", data, e)
                nb = cnt * {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1,
                            9: 4, 10: 8, 13: 4}.get(typ, 1)
                if nb <= 4:
                    raw = data[e + 8:e + 8 + nb]
                else:
                    o = struct.unpack_from(bo + "I", data, e + 8)[0]
                    raw = data[o:o + nb]
                if typ in (3, 8):
                    vals = list(struct.unpack_from(bo + str(cnt) + "H",
                                                   raw))
                elif typ in (4, 9, 13):
                    vals = list(struct.unpack_from(bo + str(cnt) + "I",
                                                   raw))
                else:
                    vals = raw
                ent[tag] = (typ, cnt, vals)
            nxt = struct.unpack_from(bo + "I", data, off + 2 + n * 12)[0]
            return ent, nxt

        def embedded_blob(ent):
            jif = ent.get(513, (0, 0, [0]))[2]
            jifl = ent.get(514, (0, 0, [0]))[2]
            if jif and jifl:
                blob = data[jif[0]:jif[0] + jifl[0]]
                if blob[:2] == b"\xff\xd8":
                    return blob
            so = ent.get(273, (0, 0, []))[2]
            sbc = ent.get(279, (0, 0, []))[2]
            if so and sbc and len(so) == len(sbc):
                blob = b"".join(data[a:a + b] for a, b in zip(so, sbc))
                if blob[:2] == b"\xff\xd8":
                    return blob
            return None

        best = None
        seen = set()
        pending = [struct.unpack_from(bo + "I", data, 4)[0]]
        while pending:
            off = pending.pop(0)
            if not off or off in seen:
                continue
            seen.add(off)
            ent, nxt = parse_ifd(off)
            blob = embedded_blob(ent)
            if blob and (best is None or len(blob) > len(best)):
                best = blob
            pending.append(nxt)
            pending.extend(ent.get(0x14A, (0, 0, []))[2])   # SubIFDs
        if not best:
            return None
        tmp_dir.mkdir(exist_ok=True)
        out = tmp_dir / (path.stem + "_emb.jpg")
        out.write_bytes(best)
        return out
    except Exception:
        return None


def decode_raw(path: Path, tmp_dir: Path) -> tuple[Path | None, str | None]:
    """相机RAW → 临时JPG(rawpy/LibRaw解码, camera白平衡, 半尺寸省内存)。

    返回 (输出路径, 错误码): 成功=(路径, None);
    LibRaw不支持的压缩档(如尼康「高效RAW HE/HE*」)先抠内嵌JPEG兜底,
    抠不出=(None, "unsupported"); 其他解码异常=(None, 错误消息[:120])。
    错误文案(双语)由界面层用 t() 拼装, 这里只回传事实。"""
    import rawpy
    try:
        with rawpy.imread(str(path)) as rw:
            rgb = rw.postprocess(use_camera_wb=True, half_size=True)
    except rawpy.LibRawFileUnsupportedError:
        # 压缩档位上游LibRaw不支持(如尼康Z8/Z9「高效RAW HE/HE*」):
        # 元数据能读、像素解不开。兜底=FastStone同款思路, 抠相机内嵌的
        # 全尺寸JPEG走识别(相机自己渲染的, 识别足够); 抠不出才报人话。
        emb = extract_embedded_jpeg(path, tmp_dir)
        if emb is not None:
            return emb, None
        return None, "unsupported"
    except Exception as e:
        return None, str(e)[:120]
    from PIL import Image
    tmp_dir.mkdir(exist_ok=True)
    out = tmp_dir / (path.stem + "_raw.jpg")
    Image.fromarray(rgb).save(str(out), "JPEG", quality=92)
    return out, None


def box_request_line(pid: int, path, region: str, box) -> bytes:
    """拼一行框选识别请求: pid\\t路径\\t地区\\t(月留空)\\tx1,y1,x2,y2\\n。

    与 request_line 同一条子进程协议, 但带上可选第5列=原图像素坐标的
    检测框(见 app/ai/recognize_sub)——worker 只识别这个框, 回0或1条记录。
    供临时识别页「框选识别」使用(box 为 image_box 的换算结果)。"""
    x0, y0, x1, y1 = (int(v) for v in box)
    return f"{pid}\t{path}\t{region}\t\t{x0},{y0},{x1},{y1}\n".encode("utf-8")


def image_box(rect, k: float, width: int, height: int) -> tuple[int, int, int, int]:
    """预览坐标矩形→原图像素坐标(k=预览宽/原图宽; k<=0按1处理)。

    临时识别页画框松手回调拿到的是预览(QPixmap)坐标, 这里除以k还原到
    原图坐标系, 四舍五入取整, clamp进图内, 并保证宽高≥1(x1>x0且y1>y0)
    ——识别子进程不接受退化/越界框。rect 接受 QRectF(x/y/width/height)
    或 (x0, y0, x1, y1) 四元组。"""
    if callable(getattr(rect, "width", None)):
        x0 = float(rect.x())
        y0 = float(rect.y())
        x1 = x0 + float(rect.width())
        y1 = y0 + float(rect.height())
    else:
        x0, y0, x1, y1 = (float(v) for v in rect)
    kk = float(k) if k and float(k) > 0 else 1.0
    w = max(1, int(width))
    h = max(1, int(height))
    x0 = max(0, min(w - 1, int(round(x0 / kk))))
    y0 = max(0, min(h - 1, int(round(y0 / kk))))
    x1 = max(0, min(w, int(round(x1 / kk))))
    y1 = max(0, min(h, int(round(y1 / kk))))
    if x1 <= x0:
        x1 = min(w, x0 + 1)
        x0 = x1 - 1
    if y1 <= y0:
        y1 = min(h, y0 + 1)
        y0 = y1 - 1
    return x0, y0, x1, y1


def load_preview(path, max_side: int):
    """识别预览加载(PIL, 纯函数不依赖Qt): JPEG先draft降采样加速解码,
    EXIF方向转正(与识别侧 app/ai/pipeline.load_rgb 的 exif_transpose 同一
    口径——检测框坐标在转正后的坐标系, 预览必须同向框才画得对),
    长边缩到 max_side。

    draft目标尺寸按长宽比折算(存储方向下算): s=长边/max_side,
    目标=(ceil(w/s), ceil(h/s))——PIL的draft按 min(w//tw, h//th) 取降采样
    倍数, 直接给(max_side, max_side)时短边整除出1, 横幅大图一次都不降
    (如6000×4000配(2200,2200)), 等于全尺寸解码。

    文件句柄用with关闭; 返回的图是convert出来的新对象(不挂fp),
    Windows上文件立刻可改名/删除。

    返回 (RGB PIL图 | None, 转正后原图宽ow, 原图高oh)。ow/oh由文件头
    尺寸加EXIF方向推出(draft降采样不改变该值; 方向5~8宽高互换, 与
    exif_transpose同一规则)。打不开/解码失败返回 (None, 0, 0)。"""
    try:
        import math
        from PIL import Image, ImageOps
        with Image.open(str(path)) as src:
            try:
                orientation = src.getexif().get(0x0112) or 1
            except Exception:
                orientation = 1
            w, h = src.size                 # 文件头尺寸(未解码/未转正)
            if orientation in (5, 6, 7, 8):
                ow, oh = h, w
            else:
                ow, oh = w, h
            if max_side and max(w, h) > max_side:
                s = max(w, h) / max_side
                src.draft("RGB", (math.ceil(w / s), math.ceil(h / s)))
            im = ImageOps.exif_transpose(src.convert("RGB"))
        if max_side and max(im.size) > max_side:
            resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
            im.thumbnail((max_side, max_side), resample)
        return im, int(ow), int(oh)
    except Exception:
        return None, 0, 0
