# -*- coding: utf-8 -*-
"""从 birdtrace.apk 一次性提取 APK 内含的模型/数据资产。

注意: birdtrace.apk 只含识别模型、FP32 检测模型与数据；YOLO11lSeg 检测、
TOPIQ 美学、CUB-200 关键点等模型不在 APK 内，需按 docs/MODEL_ASSETS.md 用
tools/export_yolo_models.py / export_aesthetic_onnx.py / export_keypoint_onnx.py
准备（完整清单与哈希见 tools/model_assets.json 与 docs/MODEL_ASSETS.md）。

APK 内产物:
  assets/models/BirdTraceRecognitionModel.onnx   识别模型 FastViT-MA36
      (直接拷贝并校验 APK manifest SHA-256；随后做 DML 兼容修正:
       Reshape allowzero=1→0，等价表达，与 tools/dml_fix_model.py A 同法)
  assets/models/BirdTraceBirdDetector_FP32.onnx  检测模型 YOLO11n (直接拷贝, 校验SHA256)
  assets/data/labels.json           10480类 {i, en, code, sci}
  assets/data/species_catalog.json  11171种图鉴 {code, cn, en, sci, order_cn, family_cn, ...}
  assets/data/geo_prior.sqlite      地理先验库 (直接拷贝)
  assets/data/regions.json          区域表 (直接拷贝)
  assets/data/model_manifest.properties (留档)

用法: python tools/extract_assets.py [apk路径] [输出目录]
转换依赖: onnx (仅识别模型 allowzero 等价修正需要; pip install onnx)
"""
import hashlib
import json
import struct
import sys
import zipfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
APK = Path(sys.argv[1]) if len(sys.argv) > 1 else PROJ.parent / "birdtrace.apk"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else PROJ / "assets"
MODEL_MANIFEST = Path(__file__).with_name("model_assets.json")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_model_manifest() -> dict:
    doc = json.loads(MODEL_MANIFEST.read_text(encoding="utf-8"))
    return {m["id"]: m for m in doc["models"]}


def apply_dml_allowzero_fix(dst: Path) -> int:
    """与 tools/dml_fix_model.py A 相同的等价修正: Reshape allowzero=1→0。"""
    if str(Path(__file__).resolve().parent) not in sys.path:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import onnx
        from dml_fix_model import do_allowzero
    except ImportError as exc:
        sys.exit("缺少转换依赖 onnx，无法做识别模型 DML 兼容修正: "
                 f"{exc}\n请先执行: .venv/Scripts/python.exe -m pip install onnx")
    model = onnx.load(str(dst))
    n = do_allowzero(model)
    onnx.checker.check_model(model, full_check=False)
    onnx.save(model, str(dst))
    return n


# ---------- class_mapping_v1.bin (BTRCLS01) ----------
def parse_class_mapping(raw: bytes):
    if raw[:8] != b"BTRCLS01":
        raise ValueError("bad magic for class mapping")
    # 头部: magic8 + u32BE version + u32BE class_count + u32BE catalog_count
    #     + 日期串 + 两个sha256 —— 具体长度以实际解析为准, 先按固定探查
    ver, n_class, n_cat = struct.unpack_from(">III", raw, 8)
    print(f"  class_mapping: version={ver} classes={n_class} catalog={n_cat}")
    # 日期串: u32BE长度 + 内容; 之后两个 sha256hex(64字符) 各带 u32BE长度前缀
    off = 20
    ls = struct.unpack_from(">I", raw, off)[0]
    off += 4
    date_str = raw[off:off + ls].decode("utf-8")
    off += ls
    print(f"  build date: {date_str}")
    for _ in range(2):
        ls = struct.unpack_from(">I", raw, off)[0]
        off += 4
        print(f"  sha: {raw[off:off+ls].decode('ascii')[:16]}...")
        off += ls
    items = []
    for i in range(n_class):
        idx = struct.unpack_from(">I", raw, off)[0]
        assert idx == i, f"index mismatch at {i}: {idx}"
        off += 4
        fields = []
        for _ in range(3):
            ls = struct.unpack_from(">I", raw, off)[0]
            off += 4
            fields.append(raw[off:off + ls].decode("utf-8"))
            off += ls
        items.append({"i": i, "en": fields[0], "code": fields[1], "sci": fields[2]})
    if off != len(raw):
        raise ValueError(f"trailing bytes: consumed {off}/{len(raw)}")
    return items


# ---------- catalog_v2.bin (BTRCAT02) ----------
def parse_catalog(raw: bytes):
    if raw[:8] != b"BTRCAT02":
        raise ValueError("bad magic for catalog")
    ver, count, slen = struct.unpack_from(">III", raw, 8)
    off = 20
    content_ver = raw[off:off + slen].decode("utf-8")
    off += slen
    print(f"  catalog: version={ver} records={count} content={content_ver}")
    recs = []
    for i in range(count):
        sort_key = struct.unpack_from(">d", raw, off)[0]      # BE double 分类序
        flag = struct.unpack_from(">I", raw, off + 8)[0]      # u32 BE 标志
        country_count = raw[off + 12]                          # u8 国家数
        countries_len = struct.unpack_from(">I", raw, off + 13)[0]  # u32 BE 国家串长度
        off += 17
        fields = []
        for _ in range(21):
            ls = struct.unpack_from(">I", raw, off)[0]
            off += 4
            fields.append(raw[off:off + ls].decode("utf-8"))
            off += ls
        countries = [c for c in fields[6].split("|") if c]
        assert len(countries) == country_count, f"country count mismatch at rec {i}"
        recs.append({
            "tax_order": sort_key,
            "flag": flag,
            "code": fields[1],
            "sci": fields[2],
            "cn": fields[3],
            "en": fields[4],
            "habitat": fields[5],
            "countries": countries,
            "kingdom": [fields[8], fields[9]],
            "phylum": [fields[10], fields[11]],
            "class": [fields[12], fields[13]],
            "order": [fields[14], fields[15]],
            "family": [fields[16], fields[17]],
            "genus": [fields[18], fields[19]],
        })
    if off != len(raw):
        raise ValueError(f"trailing bytes: consumed {off}/{len(raw)}")
    return recs


def main():
    if not APK.exists():
        sys.exit(f"APK not found: {APK}")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "models").mkdir(exist_ok=True)
    (OUT / "data").mkdir(exist_ok=True)

    z = zipfile.ZipFile(APK)

    def read(name: str) -> bytes:
        return z.read(name)

    def dump(name: str, dest: Path):
        dest.write_bytes(read(name))
        print(f"  {name} -> {dest.name} ({dest.stat().st_size:,} bytes)")

    models_meta = load_model_manifest()

    # 1. 模型: APK 直接拷贝 + 校验 + 识别模型 DML 兼容修正
    print("[1/7] models (APK 内含: 识别 + FP32 检测)")
    rec_meta = models_meta["recognition"]
    rec_src = "assets/recognition/BirdTraceRecognitionModel.onnx"
    rec_data = read(rec_src)
    rec_apk_sha = sha256(rec_data).lower()
    expected_apk_rec = rec_meta["source_sha256"].lower()
    print(f"  verify {rec_src}: {rec_apk_sha[:16]}... "
          f"[{'OK' if rec_apk_sha == expected_apk_rec else 'MISMATCH!'}]")
    if rec_apk_sha != expected_apk_rec:
        sys.exit("APK 内识别模型 SHA-256 与 tools/model_assets.json 不符，"
                 "请确认 APK 版本（期望 model_version=BirdTraceFastViTMA36_E11_FP32）")
    rec_dst = OUT / "models" / "BirdTraceRecognitionModel.onnx"
    rec_dst.write_bytes(rec_data)
    print(f"  {rec_src} -> {rec_dst.name} ({rec_dst.stat().st_size:,} bytes)")
    n_fix = apply_dml_allowzero_fix(rec_dst)
    fixed_sha = sha256_file(rec_dst).lower()
    canonical_rec_sha = rec_meta["files"][0]["sha256"][0].lower()
    print(f"  allowzero fix: {n_fix} 处; output sha256={fixed_sha[:16]}... "
          f"[{'OK' if fixed_sha == canonical_rec_sha else 'MISMATCH!'}]")
    if fixed_sha != canonical_rec_sha:
        sys.exit(f"识别模型修正后 SHA-256 不符: {fixed_sha} "
                 f"(期望 {canonical_rec_sha})")

    fp32_meta = models_meta["detector_fp32"]
    fp32_src = "assets/detection/BirdTraceBirdDetector_FP32.onnx"
    fp32_data = read(fp32_src)
    fp32_sha = sha256(fp32_data).lower()
    expected_fp32 = fp32_meta["files"][0]["sha256"][0].lower()
    print(f"  verify {fp32_src}: {fp32_sha[:16]}... "
          f"[{'OK' if fp32_sha == expected_fp32 else 'MISMATCH!'}]")
    if fp32_sha != expected_fp32:
        sys.exit(f"APK 内 FP32 检测模型 SHA-256 不符: {fp32_sha}")
    fp32_dst = OUT / "models" / "BirdTraceBirdDetector_FP32.onnx"
    fp32_dst.write_bytes(fp32_data)
    print(f"  {fp32_src} -> {fp32_dst.name} ({fp32_dst.stat().st_size:,} bytes)")

    # 2. manifest 留档 (含SHA256与预处理说明)
    print("[2/7] manifests")
    manifest_text = read("assets/recognition/model_manifest.properties").decode("utf-8")
    (OUT / "data" / "model_manifest.properties").write_text(manifest_text, encoding="utf-8")
    print(manifest_text)
    for line in manifest_text.splitlines():
        if line.strip().lower().startswith("model_sha256="):
            v = line.split("=", 1)[1].strip().lower()
            status = "OK" if v == rec_apk_sha else "MISMATCH!"
            print(f"  verify model_manifest model_sha256={v[:16]}... [{status}]")
            if v != rec_apk_sha:
                sys.exit("APK 内 model_manifest.properties 的 model_sha256 "
                         "与实际模型文件不一致")

    # 3. 标签
    print("[3/7] class mapping -> labels.json")
    labels = parse_class_mapping(read("assets/recognition/class_mapping_v1.bin"))
    (OUT / "data" / "labels.json").write_text(
        json.dumps(labels, ensure_ascii=False, indent=None), encoding="utf-8")
    print(f"  {len(labels)} classes; first={labels[0]}; last={labels[-1]}")

    # 4. 图鉴
    print("[4/7] catalog -> species_catalog.json")
    catalog = parse_catalog(read("assets/birddex/catalog_v2.bin"))
    (OUT / "data" / "species_catalog.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=None), encoding="utf-8")
    print(f"  {len(catalog)} species; e.g. {catalog[0]['code']} {catalog[0]['cn']} {catalog[0]['en']}")

    # 5. 地理先验 + 区域表 + IUCN保护等级 + 图鉴详情 + 文化库
    print("[5/7] geo prior + regions + iucn")
    dump("assets/geoprior/birdtrace_geo_prior_v1/BirdGeoPrior.sqlite",
         OUT / "data" / "geo_prior.sqlite")
    dump("assets/geoprior/birdtrace_geo_prior_v1/RecognitionRegions.json",
         OUT / "data" / "regions.json")
    iucn_raw = json.loads(read("assets/conservation/species_conservation_iucn_v1.json"))
    iucn_map = {e["speciesCode"]: e.get("iucnStatus", "")
                for e in iucn_raw.get("entries", [])}
    (OUT / "data" / "iucn_status.json").write_text(
        json.dumps(iucn_map, ensure_ascii=False), encoding="utf-8")
    print(f"  iucn_status.json: {len(iucn_map)} entries")

    # 6. 图鉴详情 (BTRDET02 + BTRIDX02, 解析器在 app/core/birddex.py)
    print("[6/7] birddex details")
    dump("assets/birddex/details_v2.btd", OUT / "data" / "details_v2.btd")
    dump("assets/birddex/details_index_v2.bin", OUT / "data" / "details_index_v2.bin")

    # 7. 文化知识库 (sqlite, 查询层在 app/core/culture.py)
    print("[7/7] bird culture")
    dump("assets/culture/BirdCulture.sqlite", OUT / "data" / "bird_culture.sqlite")

    print("\nAPK 内资产已提取完成。")
    print("以下打包必需模型不在 APK 内，请按 docs/MODEL_ASSETS.md 继续准备：")
    print("  assets/models/BirdTraceBirdDetector_YOLO11lSeg.onnx  <- "
          "python tools/export_yolo_models.py --model yolo11l-seg --download")
    print("  assets/models/AestheticTOPIQ_fp16.onnx              <- "
          "python tools/export_aesthetic_onnx.py --download")
    print("  assets/models/cub200_keypoint.onnx (+ .data)        <- "
          "python tools/export_keypoint_onnx.py --download")
    print("完成后运行: python tools/verify_model_assets.py")
    print("DONE.")


if __name__ == "__main__":
    main()
