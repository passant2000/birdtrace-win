# -*- coding: utf-8 -*-
"""构建随包示例库(WP-SAMPLE, 2026-12-13)。

把一个照片文件夹 + 标注元数据(json)打成一个小而自包含的鸟迹库:
· 用应用自己的 Library/导入链建库——schema、缩略图、鸟种拼音与正式库
  完全一致(等价于在临时目录上跑了一遍 --library <临时目录>);
· 鸟种标注不跑AI识别(合成图/样片识别不出), 走「标注鸟种…」同款公开
  API add_manual_record 写 rank=1 的人工确认记录;
· 照片按导入链 copy 模式复制进 <库>/photos/<年>/<月>/, 示例库必须
  自包含, 离开源文件夹也能打开;
· 先在输出目录旁的暂存区建好, 结束时整个挪到 --out。

用法:
  .venv/Scripts/python.exe -X utf8 tools/make_sample_library.py \
      --src <照片文件夹> --meta <json> --out <输出目录>

meta JSON 格式(数组, 每张照片一项; file 相对 --src):
  [
    {"file": "DSC_1234.jpg",
     "species": "mallar3",          # 鸟种代码(鸟种名录code), 可省=不标种
     "rating": 4,                   # 星级0~5, 可省=不评星
     "pick": "keep",                # keep保留/pending待定/reject拒绝, 可省
     "spot": {"name": "野鸭湖",      # 鸟点(同名共用一个点), 可省
              "lat": 40.53, "lon": 115.81, "city": "北京"}},
    ...
  ]
meta 给出的星级/标记/鸟点一律以 meta 为准(导入链读到的文件自带星级
会被 meta 的星级覆盖; EXIF GPS 不自动建点)。

产出目录约定: packaging/dist/sample_library(打包脚本 make_release.py
检测到它存在就整个拷进包里成「示例库/」, 主窗口「打开示例库」据此启用)。

红线: 绝不读写用户真实图库(文档/BirdTraceWin)——--src/--out 解析后
落在真实图库内即拒绝执行。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

PICKS = ("", "keep", "pending", "reject")


def _norm(p: Path) -> str:
    """Windows大小写不敏感的路径规范化比较用。"""
    return os.path.normcase(str(Path(p).resolve()))


def _inside(p: Path, root: Path) -> bool:
    np, nr = _norm(p), _norm(root)
    return np == nr or np.startswith(nr + os.sep)


def main() -> int:
    ap = argparse.ArgumentParser(
        description="构建随包示例库(WP-SAMPLE)")  # i18n:ok
    ap.add_argument("--src", required=True, help="照片文件夹")  # i18n:ok
    ap.add_argument("--meta", required=True, help="标注JSON文件")  # i18n:ok
    ap.add_argument("--out", required=True, help="输出目录(示例库建成这里)")  # i18n:ok
    args = ap.parse_args()

    from app.core.importer import import_files
    from app.db import Library, SPECIES_DATA_VERSION, default_library_dir
    from app.media import ensure_thumbnail, file_hash

    src = Path(args.src).resolve()
    out = Path(args.out).resolve()

    # 红线(总则0.1-④): 真实图库一根汗毛都不碰
    real = Path(default_library_dir()).resolve()
    if _inside(out, real) or _inside(src, real):
        print(f"拒绝执行: {real} 是用户真实图库, --src/--out 不能落在里面")
        return 2
    if not src.is_dir():
        print(f"照片文件夹不存在: {src}")
        return 2
    meta_path = Path(args.meta).resolve()
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"meta 读不出来: {meta_path} ({e})")
        return 2
    if not isinstance(meta, list) or not meta:
        print("meta 应为非空 JSON 数组(格式见本脚本 docstring)")
        return 2

    # 逐条校验(meta是给人维护的, 错了当场说清)
    entries = []
    for it in meta:
        name = str(it.get("file", ""))
        f = src / name
        if not f.is_file():
            print(f"meta 里的照片在源文件夹找不到: {name!r}")
            return 2
        try:
            rating = int(it.get("rating") or 0)
        except (TypeError, ValueError):
            print(f"星级应为0~5的整数: {name!r} rating={it.get('rating')!r}")
            return 2
        if not 0 <= rating <= 5:
            print(f"星级应为0~5: {name!r} rating={rating}")
            return 2
        pick = str(it.get("pick") or "")
        if pick not in PICKS:
            print(f"pick 应为 keep/pending/reject 或省略: {name!r}")
            return 2
        entries.append({"file": f, "name": name, "species": str(it.get("species") or ""),
                        "rating": rating, "pick": pick, "spot": it.get("spot") or {}})

    if out.exists():
        print(f"输出目录已存在, 请先删掉或换个名字: {out}")
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)

    # 暂存区建库(与--out同盘, 最后整体rename过去); 暂存目录即库根
    staging = Path(tempfile.mkdtemp(prefix="birdtrace_sample_",
                                    dir=out.parent))
    n_species = 0
    try:
        lib = Library(staging)
        lib.fill_species()   # 图鉴+拼音(与正式库同一条启动链)
        lib.set_setting("species_data_version", SPECIES_DATA_VERSION)

        # 鸟种代码先验一遍, 名录里没有的当场报错(records外键也要求在表)
        missing = sorted({e["species"] for e in entries if e["species"]
                          and lib.species_info(e["species"]) is None})
        if missing:
            print(f"这些鸟种代码不在鸟种名录里: {', '.join(missing)}")
            return 2

        # 导入(copy模式): 走正式导入链(hash/EXIF/尺寸/512px缩略图);
        # auto_spot关掉——鸟点以meta为准, 别让EXIF GPS另起炉灶
        files = [e["file"] for e in entries]
        stats = import_files(lib, files, mode="copy",
                             dest_root=staging / "photos", auto_spot=False)
        if stats["added"] != len(entries) or stats["failed"]:
            print(f"导入结果异常: {stats['added']}/{len(entries)} 成功, "
                  f"{stats['failed']} 失败, {stats['skipped_dup']} 重复")
            return 2

        # 按内容hash把meta条目对回photo_id(copy模式库内存放路径不等于
        # 源路径); 同内容文件按文件名再收窄
        by_hash: dict[str, list] = {}
        for r in lib.conn.execute("SELECT id, path, file_hash FROM photos"):
            by_hash.setdefault(r["file_hash"], []).append(r)
        spot_ids: dict[str, int] = {}
        for e in entries:
            cands = by_hash.get(file_hash(e["file"]), [])
            if len(cands) > 1:
                cands = [r for r in cands
                         if Path(r["path"]).name == Path(e["name"]).name]
            if len(cands) != 1:
                print(f"对不上库内照片: {e['name']}")
                return 2
            pid = cands[0]["id"]
            if e["species"]:       # 「标注鸟种…」同款: rank=1人工确认记录
                lib.add_manual_record(pid, e["species"])
            if e["rating"]:
                lib.set_rating([pid], e["rating"])
            if e["pick"]:
                lib.set_pick([pid], e["pick"])
            name = str(e["spot"].get("name") or "").strip()
            if name:
                if name not in spot_ids:
                    spot_ids[name] = lib.create_spot(
                        name, e["spot"].get("lat"), e["spot"].get("lon"),
                        city=str(e["spot"].get("city") or ""))
                lib.set_photo_spot(pid, spot_ids[name])

        # 缩略图导入链已生成512px; 再兜底过一遍(幂等, 只补缺)
        for r in lib.conn.execute("SELECT id, path, file_hash FROM photos"):
            ensure_thumbnail(staging, r["path"], r["file_hash"], 512)
        n_species = lib.conn.execute(
            "SELECT COUNT(DISTINCT COALESCE(confirmed_code, species_code)) "
            "FROM records").fetchone()[0]

        # 收摊: checkpoint+关连接让 catalog.db 自包含, 然后整体挪到 --out
        lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        lib.conn.close()
        shutil.move(str(staging), str(out))
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    # 挪窝后库内存的还是暂存区绝对路径: 用应用自己的「重新链接」机制
    # (换电脑后找回照片同款, 按hash匹配)把照片路径改指最终位置;
    # 批次目标目录是纯记录字段, 顺手校正
    lib2 = Library(out)
    n_relink = lib2.relink_photos(out / "photos")
    lib2.conn.execute("UPDATE batches SET dest=? WHERE dest=?",
                      (str(out / "photos"), str(staging / "photos")))
    lib2.conn.commit()
    lib2.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib2.conn.close()
    print(f"示例库就绪: {out}  照片{stats['added']}张 / 鸟种{n_species}种 / "
          f"鸟点{len(spot_ids)}个 (重新链接{n_relink}条路径)")
    print("打包时 make_release.py 会把它整个拷进包里成「示例库/」")
    return 0


if __name__ == "__main__":
    sys.exit(main())
