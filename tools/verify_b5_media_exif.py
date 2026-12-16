# -*- coding: utf-8 -*-
"""B5 纯逻辑验证：BT-CULL-002 / BT-MAP-003 / BT-META-001 / BT-MED-002。

覆盖：
  CULL-002: 物理旋转图 vs 仅带 EXIF Orientation 图评分一致；无 Orientation 不变。
  MAP-003 : 经纬度/度分秒范围/Ref/NaN/Inf/缺失边界；read_exif 合法值保持、非法忽略。
  META-001: XMP Rating 显式 0/-1/乱码 不回退 EXIF；缺失才回落；合法 1~5 不变。
  MED-002 : 缩略图缓存损坏自愈（目标损坏/更大缓存损坏/回退原图/原图损坏/不删原图/
            原子替换无 tmp 残留/明确状态）。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_b5_media_exif.py [base_dir]
"""
from __future__ import annotations

import hashlib
import io
import math
import shutil
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED: list[str] = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        FAILED.append(msg)


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_cull_002(base: Path):
    print("[BT-CULL-002] 美学评分 EXIF 方向", flush=True)
    from PIL import Image
    model = PROJ / "assets/models/AestheticTOPIQ_fp16.onnx"
    if not model.exists():
        check(False, "模型不存在: %s" % model)
        return
    from app.ai.aesthetic import AestheticScorer
    sc = AestheticScorer(model)
    d = base / "cull"
    d.mkdir()
    src = Image.open(PROJ / "data/test_images/Anas_platyrhynchos.jpg").convert("RGB")
    upright = src.crop((0, 0, 640, 480))
    p_base = d / "upright.jpg"
    upright.save(p_base, "JPEG", quality=95)
    # Orientation=6 表示存储时逆时针转 90°，显示时需顺时针转回；物理旋转图同布局
    stored_rot = upright.transpose(Image.Transpose.ROTATE_90)
    ex = Image.Exif()
    ex[274] = 6
    p_ori = d / "rotated_with_orientation6.jpg"
    stored_rot.save(p_ori, "JPEG", quality=95, exif=ex)
    p_plain_rot = d / "physically_rotated_no_orientation.jpg"
    stored_rot.save(p_plain_rot, "JPEG", quality=95)
    # 确认测试样本确实需要方向修正（否则用例无意义）
    from PIL import ImageOps
    with Image.open(p_ori) as im:
        fixed = ImageOps.exif_transpose(im).convert("RGB")
        check(fixed.size == upright.size and fixed.size[0] > fixed.size[1],
              "样本 Orientation=6 经 exif_transpose 恢复横向尺寸")
    check(not exif_is_noop(p_ori), "样本确实带 Orientation=6")
    s_base = sc.score_file(p_base)
    s_ori = sc.score_file(p_ori)
    s_plain = sc.score_file(p_plain_rot)
    check(s_base is not None and 1.0 <= s_base <= 10.0,
          f"无 Orientation 图评分正常 ({s_base})")
    check(s_ori is not None and 1.0 <= s_ori <= 10.0,
          f"带 Orientation 图评分正常 ({s_ori})")
    check(s_ori is not None and s_base is not None
          and abs(s_ori - s_base) <= 0.05,
          f"带 Orientation 图评分与正向图一致/接近 "
          f"({s_ori:.4f} vs {s_base:.4f}, Δ={abs((s_ori or 0)-(s_base or 0)):.4f})")
    # 物理旋转(未转正)的原始像素评分与正向不同 → 旧实现无 exif_transpose
    # 会按错误方向打分；修正后带 Orientation 的图回到正向评分。
    check(s_plain is not None and abs(s_plain - s_base) > 0.2,
          f"样本旋转后原始像素评分确有差异(旧实现失真证据) "
          f"({s_plain:.4f} vs 正向 {s_base:.4f})")
    # 无 Orientation 结果不变：同文件重复评分稳定 + 1~10
    check(abs((sc.score_file(p_base) or 0) - (s_base or 0)) < 1e-6,
          "无 Orientation 结果可重复且未被方向逻辑改变")
    # 解码失败/缺失仍返回 None
    bad = d / "bad.jpg"
    bad.write_bytes(b"not an image")
    check(sc.score_file(bad) is None, "损坏图评分返回 None")
    check(sc.score_file(d / "missing.jpg") is None, "缺失图评分返回 None")


def exif_is_noop(path: Path) -> bool:
    from PIL import Image
    with Image.open(path) as im:
        return im.getexif().get(274) in (None, 1)


def test_map_003(base: Path):
    print("[BT-MAP-003] GPS 范围与 Ref 校验", flush=True)
    from PIL import Image
    from app.exif import _gps_to_degrees, read_exif

    def gps(lat_tuple=None, lat_ref=None, lon_tuple=None, lon_ref=None):
        d = {}
        if lat_ref is not None:
            d[1] = lat_ref
        if lat_tuple is not None:
            d[2] = lat_tuple
        if lon_ref is not None:
            d[3] = lon_ref
        if lon_tuple is not None:
            d[4] = lon_tuple
        return _gps_to_degrees(d, 2, 4, 1, 3)

    lat, lon = gps((39, 54, 25.2), "N", (116, 24, 27), "E")
    check(abs(lat - 39.90699999) < 1e-4 and abs(lon - 116.4075) < 1e-4,
          f"合法 N/E 度分秒解析不变 ({lat:.6f},{lon:.6f})")
    lat, lon = gps((39, 54, 25.2), "S", (116, 24, 27), "W")
    check(abs(lat + 39.90699999) < 1e-4 and abs(lon + 116.4075) < 1e-4,
          f"合法 S/W 取负 ({lat:.6f},{lon:.6f})")
    check(gps((39, 54, 25.2), b"S", (116, 24, 27), b"W")[0] is not None,
          "bytes 方向 N/S/E/W 兼容")
    check(gps((39, 54, 25.2), "s", (116, 24, 27), "w")[0] is not None,
          "小写方向兼容")
    check(gps((39, 54, 25.2), None, (116, 24, 27), None) ==
          gps((39, 54, 25.2), "N", (116, 24, 27), "E"),
          "方向缺失默认正向(兼容旧数据)")
    lat, lon = gps((90, 0, 0), "N", (180, 0, 0), "E")
    check(lat == 90.0 and lon == 180.0, "边界 90°/180° 合法")
    check(gps((90, 0, 0.01), "N", (120, 0, 0), "E") == (None, None),
          "纬度 >90° 拒绝")
    check(gps((39, 0, 0), "N", (180, 0, 0.01), "E") == (None, None),
          "经度 >180° 拒绝")
    check(gps((39, 60, 0), "N", (116, 0, 0), "E") == (None, None),
          "分=60 拒绝")
    check(gps((39, 0, 60), "N", (116, 0, 0), "E") == (None, None),
          "秒=60 拒绝")
    check(gps((39, -1, 0), "N", (116, 0, 0), "E") == (None, None),
          "负分拒绝")
    check(gps((39, 0, 0), "N", (116, 0, 0), "E") is not None,
          "0° 合法")
    check(gps((39, 0, 0), "E", (116, 0, 0), "E") == (None, None),
          "纬度错误 Ref=E 拒绝")
    check(gps((39, 0, 0), "N", (116, 0, 0), "N") == (None, None),
          "经度错误 Ref=N 拒绝")
    check(gps((39, 0, 0), "X", (116, 0, 0), "E") == (None, None),
          "未知 Ref=X 拒绝")
    check(gps((float("nan"), 0, 0), "N", (116, 0, 0), "E") == (None, None),
          "NaN 纬度拒绝")
    check(gps((float("inf"), 0, 0), "N", (116, 0, 0), "E") == (None, None),
          "Inf 纬度拒绝")
    check(gps((39, 0, float("nan")), "N", (116, 0, 0), "E") == (None, None),
          "NaN 秒拒绝")
    check(gps((39, (1, 0), 0), "N", (116, 0, 0), "E") == (None, None),
          "分母为 0 拒绝")
    check(gps((39, 0, 0), "N", None, None)[1] is None,
          "仅纬度存在时经度为 None")
    check(gps(None, None, None, None) == (None, None),
          "GPS 全缺失返回 (None, None)")
    check(gps((39.904167,), "N", (116, 0, 0), "E") == (None, None),
          "非三元组 DMS 拒绝")

    # 真实 JPEG EXIF GPS 链路：合法保持；越界/错误 Ref 被忽略且其他字段仍读出
    d = base / "gps"
    d.mkdir()

    def make(name, gps_vals, ref_lat="N", ref_lon="E"):
        p = d / name
        im = Image.new("RGB", (64, 48), (90, 120, 80))
        ex = Image.Exif()
        ex[271] = "TestCam"
        ex.get_ifd(0x8769)[36867] = "2026:05:20 08:30:00"
        g = ex.get_ifd(0x8825)
        g[1] = ref_lat
        g[2] = gps_vals[0]
        g[3] = ref_lon
        g[4] = gps_vals[1]
        im.save(p, "JPEG", quality=85, exif=ex)
        return read_exif(str(p))

    ex_ok = make("ok.jpg", ((39.0, 54.0, 15.0), (116.0, 24.0, 27.0)))
    check(abs((ex_ok.get("gps_lat") or 0) - 39.904167) < 1e-4
          and abs((ex_ok.get("gps_lon") or 0) - 116.4075) < 1e-4,
          "read_exif 合法 GPS 解析保持")
    check(ex_ok.get("make") == "TestCam"
          and ex_ok.get("dt_original") == "2026-05-20 08:30:00",
          "GPS 正常时其他 EXIF 字段不受影响")
    ex_bad = make("out_of_range.jpg", ((95.0, 0.0, 0.0), (116.0, 0.0, 0.0)))
    check(ex_bad.get("gps_lat") is None and ex_bad.get("gps_lon") is None,
          "read_exif 越界纬度为 None(不写错误坐标)")
    check(ex_bad.get("make") == "TestCam"
          and ex_bad.get("dt_original") == "2026-05-20 08:30:00",
          "GPS 越界不放弃其他 EXIF 字段")
    ex_badref = make("bad_ref.jpg",
                     ((39.0, 0.0, 0.0), (116.0, 0.0, 0.0)), ref_lat="X")
    check(ex_badref.get("gps_lat") is None and ex_badref.get("gps_lon") is None,
          "read_exif 非法 Ref 忽略 GPS")
    ex_bound = make("boundary.jpg", ((90.0, 0.0, 0.0), (180.0, 0.0, 0.0)))
    check(ex_bound.get("gps_lat") == 90.0 and ex_bound.get("gps_lon") == 180.0,
          "read_exif 边界 90/180 正常解析")


def test_meta_001(base: Path):
    print("[BT-META-001] XMP 显式值不回退 EXIF 星级", flush=True)
    from PIL import Image, ImageOps  # noqa: F401
    # 复用 verify_file_rating 的样本构造器，避免重复维护
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "vfr", PROJ / "tools/verify_file_rating.py")
    vfr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vfr)
    from app.exif import read_rating, read_exif
    d = base / "meta"
    d.mkdir()
    NS = 'xmlns:xmp="http://ns.adobe.com/xap/1.0/"'

    def mk(name, xmp, exif_rating):
        p = d / name
        vfr.make_jpg(p, xmp=vfr.packet(
            f'<rdf:Description rdf:about="" {NS}>{xmp}</rdf:Description>'),
            exif_rating=exif_rating, xmp_last=True, with_exif_block=True)
        return p

    p0 = mk("xmp0_exif5.jpg", "<xmp:Rating>0</xmp:Rating>", 5)
    check(read_rating(str(p0)) == 0, "XMP Rating=0 且 EXIF=5 → 0")
    check(read_exif(str(p0)).get("rating") == 0,
          "read_exif rating 同样为 0")
    pm1 = mk("xmpminus1_exif5.jpg", "<xmp:Rating>-1</xmp:Rating>", 5)
    check(read_rating(str(pm1)) == 0, "XMP Rating=-1(拒绝旗标) 且 EXIF=5 → 0")
    p5 = mk("xmp5_exif0.jpg", "<xmp:Rating>5</xmp:Rating>", 0)
    check(read_rating(str(p5)) == 5, "XMP Rating=5 且 EXIF=0 → 5")
    pmiss = d / "xmp_missing_exif5.jpg"
    vfr.make_jpg(pmiss, exif_rating=5, with_exif_block=True)
    check(read_rating(str(pmiss)) == 5, "XMP Rating 缺失 且 EXIF=5 → 5")
    pgarb = mk("xmp_garbage_exif5.jpg", "<xmp:Rating>abc</xmp:Rating>", 5)
    check(read_rating(str(pgarb)) == 0,
          "XMP Rating 乱码 且 EXIF=5 → 0(字段存在不回退)")
    pct = mk("pct80_exif5.jpg", "<xmp:RatingPercent>80</xmp:RatingPercent>", 5)
    check(read_rating(str(pct)) == 5,
          "XMP Rating 缺失 + Percent=80 且 EXIF=5 → 5(EXIF 优先保持)")
    pctonly = mk("pct80_only.jpg", "<xmp:RatingPercent>80</xmp:RatingPercent>",
                 None)
    check(read_rating(str(pctonly)) == 4, "仅 RatingPercent=80 → 4")
    p1 = mk("xmp1_exif5.jpg", "<xmp:Rating>1</xmp:Rating>", 5)
    check(read_rating(str(p1)) == 1, "合法 1~5 不变 (XMP=1 压 EXIF=5)")
    pnone = d / "none.jpg"
    vfr.make_jpg(pnone)
    check(read_rating(str(pnone)) == 0, "无元数据 → 0")


def _decodable(p: Path) -> bool:
    from PIL import Image
    try:
        with Image.open(p) as im:
            im.load()
            return im.width > 0 and im.height > 0
    except Exception:
        return False


def test_med_002(base: Path):
    print("[BT-MED-002] 缩略图缓存校验与自愈", flush=True)
    from PIL import Image
    import app.media as media
    root = base / "media_lib"
    root.mkdir(parents=True)
    src = base / "media_src.png"
    im = Image.new("RGB", (800, 600), (35, 140, 200))
    for x in range(0, 800, 80):
        for y in range(0, 600, 80):
            im.putpixel((x, y), (250, 30, 30))
    im.save(src)
    src_hash = sha256(src)
    fh = "ab" * 20

    tp512, st = media.ensure_thumbnail_status(root, src, fh, 512)
    check(tp512 is not None and st in ("rebuilt_from_source", "ok")
          and _decodable(tp512), f"首次生成 512 可解码 ({st})")
    check(media.cached_thumbnail(root, fh, 512) == tp512,
          "cached_thumbnail 返回有效缓存")
    tp256, st2 = media.ensure_thumbnail_status(root, src, fh, 256)
    check(tp256 is not None and st2 == "rebuilt_from_cache"
          and _decodable(tp256), f"256 从 512 缓存降采样 ({st2})")
    # 损坏目标 256 缓存 → 自愈重建（从有效 512 或原图）
    corrupt = b"this is not a webp file\x00\x01" * 20
    tp256.write_bytes(corrupt)
    check(media.cached_thumbnail(root, fh, 256) is None,
          "cached_thumbnail 不返回损坏缓存")
    tp256_b, st3 = media.ensure_thumbnail_status(root, src, fh, 256)
    check(tp256_b is not None and _decodable(tp256_b)
          and st3 == "repaired_corrupt_cache",
          f"损坏目标缓存被检测并重建 ({st3})")
    with Image.open(tp256_b) as got:
        check(got.size[0] <= 256 and got.size[1] <= 256,
              f"重建缓存尺寸受控 ({got.size})")
    # 损坏更大 512 缓存 + 缺失 128 目标（先清掉其他有效缓存，确保只有
    # 坏 512 可用）→ 跳过坏缓存并清理，回退原图重建
    tp512.write_bytes(corrupt)
    tp128 = media.thumb_file(root, fh, 128)
    for p in list((root / "thumbnails" / fh[:2]).glob(f"{fh}_*.webp")):
        if p != tp512:
            p.unlink()
    tp128_b, st4 = media.ensure_thumbnail_status(root, src, fh, 128)
    check(tp128_b is not None and _decodable(tp128_b)
          and st4 in ("rebuilt_from_source", "repaired_corrupt_cache"),
          f"更大缓存损坏时回退原图重建 ({st4})")
    check(not tp512.exists() or _decodable(tp512),
          "损坏的更大缓存已清理或不复可用")
    # 目标与所有更大缓存均损坏 → 回退原图重建目标
    tp256.write_bytes(corrupt)
    tp512.write_bytes(corrupt)
    tp128.write_bytes(corrupt)
    tp128_c, st5 = media.ensure_thumbnail_status(root, src, fh, 128)
    check(tp128_c is not None and _decodable(tp128_c),
          f"全部缓存损坏仍能从原图自愈 ({st5})")
    check(sha256(src) == src_hash, "自愈过程不修改/不删除原图")
    # 原子替换：无残留 tmp 文件
    tdir = root / "thumbnails" / fh[:2]
    leftovers = list(tdir.glob("*.tmp"))
    check(not leftovers, f"原子替换无 tmp 残留 ({leftovers})")
    # 损坏原图：返回明确状态且不删除原图
    bad_src = base / "media_bad_src.jpg"
    bad_src.write_bytes(b"broken source image")
    bad_hash = sha256(bad_src)
    fh2 = "cd" * 20
    r_bad, st_bad = media.ensure_thumbnail_status(root, bad_src, fh2, 256)
    check(r_bad is None and st_bad == "source_unreadable",
          f"损坏原图返回明确状态 source_unreadable ({st_bad})")
    check(bad_src.exists() and sha256(bad_src) == bad_hash,
          "损坏原图不被删除/修改")
    miss_src = base / "media_missing_src.jpg"
    r_miss, st_miss = media.ensure_thumbnail_status(root, miss_src, "ef" * 20,
                                                    256)
    check(r_miss is None and st_miss == "source_missing",
          f"缺失原图返回明确状态 source_missing ({st_miss})")
    # 写失败：明确 failed 状态、不留半截目标/tmp
    orig_save = media._save_thumb

    def boom(im_, tp_):
        raise OSError("disk full (simulated)")

    media._save_thumb = boom
    try:
        r_fail, st_fail = media.ensure_thumbnail_status(root, src, "12" * 20,
                                                        256)
    finally:
        media._save_thumb = orig_save
    check(r_fail is None and st_fail in ("failed", "source_unreadable"),
          f"写入失败返回明确失败状态 ({st_fail})")
    tdir12 = root / "thumbnails" / ("12")
    check(not list(tdir12.glob("*.tmp")) if tdir12.exists() else True,
          "写入失败无 tmp 残留")
    # 视频不生成缩略图
    r_vid, st_vid = media.ensure_thumbnail_status(root, "x/y.mp4", "34" * 20,
                                                  256)
    check(r_vid is None and st_vid == "video", f"视频不生成缩略图 ({st_vid})")


def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(
        tempfile.mkdtemp(prefix="bt_b5_media_exif_"))
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True)
    test_cull_002(base)
    test_map_003(base)
    test_meta_001(base)
    test_med_002(base)
    print("B5_MEDIA_EXIF SUMMARY: %d failed" % len(FAILED))
    print("B5_MEDIA_EXIF RESULT:", "PASS" if not FAILED else "FAIL")
    if FAILED:
        for f in FAILED:
            print("  - " + f)
    sys.exit(0 if not FAILED else 1)


if __name__ == "__main__":
    main()
