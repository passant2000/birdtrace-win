# -*- coding: utf-8 -*-
"""发布脚本: PyInstaller构建 + 复制外置模型资产到 dist。

用法:
  个人包: .venv/Scripts/python.exe packaging/make_release.py
      默认模式, 行为与过去一致——构建机本机凭据(credentials_local.py /
      credentials_map_local.py, 均已gitignore)会照常打进PYZ, 只能自用,
      不得公开。本路径显式从PyInstaller子进程env里去掉 BT_PUBLIC_BUILD,
      外部环境恰好带该变量也不会误打成公开包。
  公开包: .venv/Scripts/python.exe packaging/make_release.py --public
      给PyInstaller子进程env设 BT_PUBLIC_BUILD=1, birdtrace.spec 据此把
      两个凭据模块加入 excludes——公开包不含任何凭据; 发布前必须跑
      tools/assert_pkg_100.py --public。
产物: packaging/dist/birdtrace/ (含 鸟迹BirdTrace.exe 与 assets/)。
两种包输出目录相同, 不能同时存在: 换打另一种前先删掉 packaging/dist。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
DIST = PROJ / "packaging" / "dist" / "birdtrace"

COPY_FILES = [
    "assets/data/geo_prior.sqlite",
    "assets/data/labels.json",
    "assets/data/species_catalog.json",
    "assets/data/regions.json",
    "assets/data/sp_regions.json",
    "assets/data/country_zh.json",
    "assets/data/iucn_status.json",
    "assets/data/cn_name_overrides.json",
    "assets/data/model_manifest.properties",
    "assets/data/details_v2.btd",
    "assets/data/details_index_v2.bin",
    "assets/data/bird_culture.sqlite",
    "assets/data/help_guide.txt",
    "assets/data/help_guide_en.txt",
    "assets/data/data_manifest.json",
    "assets/brand/logo.png",
    "assets/map/maplibre-gl.js",
    "assets/map/maplibre-gl.css",
    "assets/map/china_provinces.json",
]


def prune_dist(d: Path) -> int:
    """删除打包产物中的死重(不碰模型与运行必需库), 返回释放的字节数。

    - WebEngine开发者工具资源(devtools pak / debug snapshot)——地图不需要
    - Qt翻译文件只留 zh_CN / en / webengine_locales 同理
    - (libx265不能删: pillow-heif的Windows二进制硬链接了它, 删则HEIC模块整体加载失败)
    """
    import fnmatch
    freed = 0

    def kill(path: Path):
        nonlocal freed
        if not path.exists():
            return
        if path.is_dir():
            size = sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
            shutil.rmtree(path, ignore_errors=True)
        else:
            size = path.stat().st_size
            try:
                path.unlink()
            except OSError:
                return
        freed += size
        print(f"prune {path.relative_to(d)} ({size // 1048576}MB)")

    pyside = d / "_internal" / "PySide6"
    # 1) devtools与debug资源
    for pat in ("qtwebengine_devtools_resources*.pak", "*.debug.pak",
                "v8_context_snapshot.debug.bin"):
        for f in pyside.glob(f"resources/{pat}"):
            kill(f)
    # 2) 翻译只留中英
    tr = pyside / "translations"
    if tr.is_dir():
        keep_qm = {"qt_zh_CN.qm", "qt_en.qm", "qt_zh.qm"}
        for f in tr.glob("*.qm"):
            if f.name not in keep_qm:
                kill(f)
        for sub in tr.iterdir():
            if sub.is_dir():   # qtwebengine_locales等
                keep_locales = {"zh-CN.pak", "en-US.pak", "zh-TW.pak"}
                for f in sub.glob("*.pak"):
                    if f.name not in keep_locales:
                        kill(f)
    return freed


def main():
    # 公开版开关(WP-PUB, 2026-12-13): --public → PyInstaller子进程env设
    # BT_PUBLIC_BUILD=1, spec 据此排除两个本机凭据模块; 不带参数=个人包,
    # 显式去掉该变量, 外部环境恰好有也不影响个人包构建。
    public = "--public" in sys.argv[1:]
    py_env = os.environ.copy()
    if public:
        py_env["BT_PUBLIC_BUILD"] = "1"
    else:
        py_env.pop("BT_PUBLIC_BUILD", None)
    # WP-G3: 打包前生成内置数据清单(先跑 sp_regions 结构检查, 不通过即失败),
    # 随包分发成版本对照基线(检查更新/恢复内置都用它)
    subprocess.check_call([
        sys.executable, "-X", "utf8",
        str(PROJ / "tools" / "build_datapack.py"), "--write-builtin",
    ], cwd=PROJ)
    subprocess.check_call([
        sys.executable, "-m", "PyInstaller", "--noconfirm",
        "--distpath", str(PROJ / "packaging" / "dist"),
        "--workpath", str(PROJ / "packaging" / "build"),
        str(PROJ / "packaging" / "birdtrace.spec"),
    ], cwd=PROJ, env=py_env)

    (DIST / "assets" / "models").mkdir(parents=True, exist_ok=True)
    (DIST / "assets" / "data").mkdir(parents=True, exist_ok=True)
    # 白名单只拷运行时实际加载的模型: glob会把assets/models/里
    # 混入的实验模型(DML排查的_dml/_sim变体, 各~214MB)全量带上, 体积翻倍
    # 正式版0.6.0: 检测带l-seg分割(运行时)+nano(诊断/回退); m(80MB)为
    # test7-9时代回退件, 源码与旧测试包里有, 正式包不再携带
    for m in ("BirdTraceBirdDetector_YOLO11lSeg.onnx",
              "BirdTraceBirdDetector_FP32.onnx",
              "BirdTraceRecognitionModel.onnx",
              "AestheticTOPIQ_fp16.onnx",
              # 眼点模型(SuperPicky同款, 贴茎构图眼锚定取景用; .data是其
              # 外置权重, PyInstaller导出ONNX时>2GB限制外置, 两个文件必须一起)
              "cub200_keypoint.onnx",
              "cub200_keypoint.onnx.data"):
        shutil.copy2(PROJ / "assets" / "models" / m,
                     DIST / "assets" / "models" / m)
        print("copy", m)
    for rel in COPY_FILES:
        dst = DIST / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(PROJ / rel, dst)
        print("copy", rel)
    # 说明文档(WP-Doc, 2026-12-13): 使用说明.txt(=使用指南) 与 更新记录.txt
    # 放在包根与 exe 同级; 此前是打包后手工拷, 现在随构建自动带上
    for doc in ("使用说明.txt", "更新记录.txt"):
        src = PROJ / "packaging" / doc
        if src.exists():
            shutil.copy2(src, DIST / doc)
            print("copy", f"packaging/{doc}", "->", doc)
    # 静态站模板目录(多页: index/gallery/species/timeline/regions + css/js)
    tpl_src = PROJ / "assets" / "templates" / "site"
    tpl_dst = DIST / "assets" / "templates" / "site"
    if tpl_src.is_dir():
        shutil.copytree(tpl_src, tpl_dst, dirs_exist_ok=True)
        print("copy", tpl_src.relative_to(PROJ))
    # 随包示例库(WP-SAMPLE): packaging/dist/sample_library/ 由
    # tools/make_sample_library.py 预先建好; 存在就整个拷进包成「示例库/」
    # (与exe同目录), 主窗口「打开示例库」菜单项据此启用
    sample_src = PROJ / "packaging" / "dist" / "sample_library"
    if sample_src.is_dir():
        shutil.copytree(sample_src, DIST / "示例库", dirs_exist_ok=True)
        print("copy", sample_src.relative_to(PROJ), "->", "示例库/")
    freed = prune_dist(DIST)
    print(f"prune freed {freed // 1048576}MB")
    print("RELEASE READY:", DIST)
    print("=" * 62)
    if public:
        print("公开包：不含任何凭据；发布前必须跑 tools/assert_pkg_100.py --public")
    else:
        print("个人包：已内置本机凭据，只能自用，不得公开")
    print("=" * 62)


if __name__ == "__main__":
    main()
