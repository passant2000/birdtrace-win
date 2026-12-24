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
      两个凭据模块加入 excludes——公开包不含任何凭据, 随包包含 IUCN 保护
      等级码与版本元数据(assets/data/iucn_status.json、iucn_meta.json)。
      P1-15: 公开构建结束时自动执行最终凭据门禁（打包目录/文件/Key 值扫描
      + tools/assert_pkg_100.py --public），任何失败都会使构建失败。
产物（两种模式目录隔离，互不覆盖）:
  个人包: packaging/dist/birdtrace/
  公开包: packaging/dist-public/birdtrace/
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
DIST = PROJ / "packaging" / "dist" / "birdtrace"   # 个人包默认产物目录
# CC BY-NC-SA 4.0 官方 legalcode.txt 的 SHA-256(整文件完整性校验)
CC_BY_NC_SA_4_0_SHA256 = (
    "e66c269d4819aaab34b49ef5220c4ddab6756f21bb5180761a4eb8561f2b7bbd")


def resolve_build_layout(argv=None) -> dict:
    """解析构建参数与输出目录；未知参数立即失败，避免误打个人/公开包。"""
    args = list(sys.argv[1:] if argv is None else argv)
    unknown = [a for a in args if a != "--public"]
    if unknown:
        raise SystemExit("unknown build argument(s): %s" % " ".join(unknown))
    public = "--public" in args
    dist_root = PROJ / "packaging" / ("dist-public" if public else "dist")
    dist = dist_root / "birdtrace"
    workpath = PROJ / "packaging" / ("build-public" if public else "build")
    return {"public": public, "dist_root": dist_root,
            "dist": dist, "workpath": workpath}


def build_env(public: bool) -> dict:
    env = os.environ.copy()
    if public:
        env["BT_PUBLIC_BUILD"] = "1"
    else:
        env.pop("BT_PUBLIC_BUILD", None)
    return env

COPY_FILES = [
    "assets/data/geo_prior.sqlite",
    "assets/data/labels.json",
    "assets/data/species_catalog.json",
    "assets/data/regions.json",
    "assets/data/sp_regions.json",
    "assets/data/country_zh.json",
    "assets/data/iucn_status.json",
    "assets/data/iucn_meta.json",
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

# ---- 随包第三方许可文本(LGPL 合规, WP-OSS-1 追加, 2026-12-14) ----
# requirements.txt 清单文件(模块级常量, verify 脚本可替换做干跑)
REQS_FILE = PROJ / "requirements.txt"
# 依赖 dist-info 里许可文件的文件名匹配(常见布局: dist-info 根目录的
# LICENSE*/COPYING*/NOTICE*, 或 licenses/ 子目录(含嵌套, 如 numpy/pip);
# Qt 系列用 LicenseRef- 前缀命名)
LICENSE_FILE_PATTERNS = ("license*", "licence*", "copying*", "notice*",
                         "licenseref*")
# PyInstaller 不在运行时 requirements 里, 但作为构建工具其许可文本一并随包
EXTRA_DEPS = ("PyInstaller",)


def _norm(name: str) -> str:
    """PEP503 归一化: onnxruntime_directml / onnxruntime-directml 同名。"""
    return re.sub(r"[-_.]+", "-", name).lower()


def dependency_names() -> list[str]:
    """requirements.txt 的依赖名(去注释/版本限定/环境标记) + EXTRA_DEPS。

    requirements 里已列的名字不因 EXTRA_DEPS 重复; 返回顺序即收集顺序。"""
    names: list[str] = []
    if REQS_FILE.exists():
        for raw in REQS_FILE.read_text(encoding="utf-8").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue   # 空行 / --index-url 等选项行
            name = re.split(r"[<>=!~;\[\s]", line, 1)[0].strip()
            if name:
                names.append(name)
    for extra in EXTRA_DEPS:
        if not any(_norm(x) == _norm(extra) for x in names):
            names.append(extra)
    return names


def collect_dependency_licenses(site_packages, out_dir) -> list[str]:
    """把 site_packages 下各依赖 dist-info 里的许可文件收集到 out_dir。

    对 requirements.txt(+PyInstaller)逐个依赖: 用 importlib.metadata 在
    site_packages 里找发行版, 把 dist-info 根目录与 licenses/ 子目录(含
    子目录)中文件名匹配 LICENSE_FILE_PATTERNS 的文件, 拷到
    out_dir/<发行版名小写>-<版本>/ 并保持相对结构。

    - requirements 列了但 site_packages 里找不到发行版 → 打印提示跳过,
      绝不让构建失败;
    - 找到发行版但一个许可文件都没有 → 打印「未找到许可文件」并继续;
    - out_dir 已有旧文件时直接覆盖(重复调用幂等)。
    返回成功收集到许可文件的发行版名(小写)列表。
    本函数可导入调用(导入 make_release 不触发构建),
    tools/verify_release_licenses.py 靠它做无构建验证。"""
    import fnmatch
    import importlib.metadata as md

    site_packages = Path(site_packages)
    out_dir = Path(out_dir)
    dists: dict[str, object] = {}
    if site_packages.is_dir():
        for d in md.distributions(path=[str(site_packages)]):
            try:
                name = d.name
            except Exception:
                continue   # METADATA 缺 Name 的残缺发行版, 跳过
            if name:
                dists.setdefault(_norm(name), d)
    collected: list[str] = []
    for req in dependency_names():
        d = dists.get(_norm(req))
        if d is None:
            print(f"licenses: {req} 不在 site_packages(未安装), 跳过")
            continue
        distinfo = getattr(d, "_path", None)
        if distinfo is None or not Path(distinfo).is_dir():
            print(f"licenses: {req} 非 wheel 安装(无 dist-info), 跳过")
            continue
        distinfo = Path(distinfo)
        ver = d.version
        rel_hits: set[Path] = set()
        # dist-info 根目录这一层 + licenses/ 子树(含子目录)
        for p in distinfo.iterdir():
            if p.is_file() and any(fnmatch.fnmatch(p.name.lower(), pat)
                                   for pat in LICENSE_FILE_PATTERNS):
                rel_hits.add(p.relative_to(distinfo))
        for p in (distinfo / "licenses").rglob("*") \
                if (distinfo / "licenses").is_dir() else []:
            if p.is_file() and any(fnmatch.fnmatch(p.name.lower(), pat)
                                   for pat in LICENSE_FILE_PATTERNS):
                rel_hits.add(p.relative_to(distinfo))
        # dist-info 里没有许可文件时，回退查已安装包目录根部的
        # LICENSE*/COPYING*/NOTICE*（如 onnxruntime-directml 的 wheel 把
        # MIT LICENSE 放在 onnxruntime/LICENSE，不在 dist-info）。
        extra_srcs: list[tuple[Path, Path]] = []
        if not rel_hits:
            try:
                tl = d.read_text("top_level.txt") or ""
            except Exception:
                tl = ""
            tops = [x.strip() for x in tl.splitlines() if x.strip()]
            cand_names = list(dict.fromkeys(
                tops + [req, _norm(req).replace("-", "_"), _norm(req)]))
            for cn in cand_names:
                sub = site_packages / cn
                if not sub.is_dir():
                    continue
                for p in sorted(sub.iterdir()):
                    if p.is_file() and any(
                            fnmatch.fnmatch(p.name.lower(), pat)
                            for pat in LICENSE_FILE_PATTERNS):
                        extra_srcs.append((p, Path(p.name)))
                if extra_srcs:
                    break
        if not rel_hits and not extra_srcs:
            print(f"licenses: {req} {ver}: 未找到许可文件, 继续")
            continue
        dep_dir = out_dir / f"{d.name.lower()}-{ver}"
        for rel in sorted(rel_hits):
            dst = dep_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(distinfo / rel, dst)
        for src, rel in extra_srcs:
            dst = dep_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        n_lic = len(rel_hits) + len(extra_srcs)
        print(f"licenses: {d.name.lower()}-{ver}: {n_lic} 个许可文件")
        collected.append(d.name.lower())
    return collected


def verify_model_attributions(dist_dir) -> None:
    """TOPIQ 美学模型署名与许可门禁(CC BY-NC-SA 4.0 合规)。

    发布包随包分发由 IQA-PyTorch 权重转换的 AestheticTOPIQ_fp16.onnx 时,
    必须同时满足:
      (a) licenses/CC-BY-NC-SA-4.0.txt 存在且 SHA-256 与官方 legalcode.txt
          一致(CC_BY_NC_SA_4_0_SHA256, 防截断/替换);
      (b) 包根 NOTICE.md 同时包含 "TOPIQ" 与 "CC BY-NC-SA"(署名/许可声明)。
    任一不满足 → raise RuntimeError 终止构建; 包内无该模型时跳过。
    本函数可导入调用(导入 make_release 不触发构建),
    tools/verify_release_licenses.py 靠它做门禁自测。"""
    dist = Path(dist_dir)
    model = dist / "assets" / "models" / "AestheticTOPIQ_fp16.onnx"
    if not model.exists():
        print("model attribution: 包内无 AestheticTOPIQ_fp16.onnx, 跳过")
        return
    problems: list[str] = []
    lic = dist / "licenses" / "CC-BY-NC-SA-4.0.txt"
    if not lic.is_file():
        problems.append("缺少 licenses/CC-BY-NC-SA-4.0.txt")
    elif hashlib.sha256(lic.read_bytes()).hexdigest() != CC_BY_NC_SA_4_0_SHA256:
        problems.append(
            "licenses/CC-BY-NC-SA-4.0.txt SHA-256 不匹配(可能被截断或替换)")
    notice = dist / "NOTICE.md"
    if not notice.is_file():
        problems.append("缺少包根 NOTICE.md")
    else:
        text = notice.read_text(encoding="utf-8", errors="replace")
        for kw in ("TOPIQ", "CC BY-NC-SA"):
            if kw not in text:
                problems.append(f"NOTICE.md 缺少「{kw}」声明")
    if problems:
        raise RuntimeError(
            "TOPIQ 模型署名门禁失败（AestheticTOPIQ_fp16.onnx 随包分发）: "
            + "; ".join(problems))
    print("model attribution OK: TOPIQ 许可全文与 NOTICE 署名齐全")


def enforce_build_license_policy(dist_dir, public: bool, *,
                                 exceptions_path=None,
                                 requirements_file=None,
                                 site_packages=None) -> dict:
    """LIC-002 公开构建严格模式（可单独测试，不跑 PyInstaller）。

    返回 verify_dist_license_components 结果；public=True 且缺项/例外清单
    非法时写 licenses/_components.json 后 raise SystemExit；public=False
    (个人/开发构建) 只打印告警并返回。"""
    import sys as _sys
    try:
        from runtime_manifest import (verify_dist_license_components,
                                      write_component_manifest)
    except Exception:
        _sys.path.insert(0, str(PROJ / "packaging"))
        from runtime_manifest import (verify_dist_license_components,
                                      write_component_manifest)
    exc_path = Path(exceptions_path) if exceptions_path else (
        PROJ / "packaging" / "license_exceptions.json")
    req_path = Path(requirements_file) if requirements_file else REQS_FILE
    result = verify_dist_license_components(
        dist_dir, exceptions_path=exc_path, requirements_file=req_path)
    try:
        write_component_manifest(dist_dir, result)
    except Exception as exc:  # noqa: BLE001
        print(f"licenses: 写组件清单失败: {exc}")
    if not result.get("ok"):
        print("LICENSE VERIFY FAILED:")
        for e in result.get("errors") or []:
            print("  - exception-list error:", e)
        for m in result.get("missing") or []:
            print(f"  - missing license/exception: {m.get('component')} "
                  f"({m.get('reason', m.get('kind', ''))})")
        if public:
            raise SystemExit(
                "公开构建失败：以上组件缺少许可文本且不在内部例外清单中")
        print("警告：个人(开发)构建许可校验未通过，继续构建（仅限自用）")
    else:
        print(f"licenses strict check OK: "
              f"{len(result.get('components') or [])} components, "
              f"{len(result.get('exceptions') or [])} exceptions")
    return result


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
        # P1-1: 运行时加载 qt_zh_CN.qm 本地化 Qt 标准按钮; 该 .qm 是依赖
        # 清单, 必须同时保留其列出的 qtbase/qtmultimedia 中文目录, 否则
        # QTranslator.load 失败, 中文界面按钮仍回退英文。
        keep_qm = {"qt_zh_CN.qm", "qtbase_zh_CN.qm", "qtmultimedia_zh_CN.qm",
                   "qt_en.qm", "qt_zh.qm"}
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
    layout = resolve_build_layout()
    public = layout["public"]
    DIST = layout["dist"]
    py_env = build_env(public)
    # WP-G3: 打包前生成内置数据清单(先跑 sp_regions 结构检查, 不通过即失败),
    # 随包分发成版本对照基线(检查更新/恢复内置都用它)
    subprocess.check_call([
        sys.executable, "-X", "utf8",
        str(PROJ / "tools" / "build_datapack.py"), "--write-builtin",
    ], cwd=PROJ)
    subprocess.check_call([
        sys.executable, "-m", "PyInstaller", "--noconfirm",
        "--distpath", str(layout["dist_root"]),
        "--workpath", str(layout["workpath"]),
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
    # 包根许可证文件(WP-OSS-1, AGPL 分发合规): 仓库根 LICENSE -> 包根
    # LICENSE.txt、NOTICE.md -> 包根 NOTICE.md(存在才拷)
    for src_name, dst_name in (("LICENSE", "LICENSE.txt"),
                               ("NOTICE.md", "NOTICE.md")):
        src = PROJ / src_name
        if src.exists():
            shutil.copy2(src, DIST / dst_name)
            print("copy", src_name, "->", dst_name)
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
    # 随包第三方许可文本(WP-OSS-1 追加, 2026-12-14; 个人包/公开包都做):
    # packaging/licenses 的 Qt 自发布文本 + requirements.txt 依赖(含构建
    # 工具 PyInstaller)的 dist-info 许可文件 → <dist>/licenses/。
    # 必须在 prune_dist 之前(prune 只清 _internal/PySide6, 不碰包根,
    # 此处顺序仅为"先齐料后瘦身"的常规流程)
    lic_dir = DIST / "licenses"
    lic_dir.mkdir(parents=True, exist_ok=True)
    for f in sorted((PROJ / "packaging" / "licenses").glob("*.txt")):
        shutil.copy2(f, lic_dir / f.name)
        print("copy", f"packaging/licenses/{f.name}", "->", f"licenses/{f.name}")
    import sysconfig
    site_packages = sysconfig.get_paths()["purelib"]
    collect_dependency_licenses(site_packages, lic_dir)
    (lic_dir / "README.txt").write_text(
        "这个目录收录随包分发的第三方组件的许可文本。\r\n"
        "\r\n"
        "其中 LGPL-3.0.txt 与 GPL-3.0.txt 是 Qt 官方随其开源版本发布的\r\n"
        "许可文本（LGPL/GPL 要求随二进制附带你收到的这份许可全文）；\r\n"
        "其余组件的许可文本按 <组件名-版本>/ 子目录存放，保持其原始\r\n"
        "相对结构。\r\n"
        "\r\n"
        "完整清单与各数据来源的条款说明见包根 NOTICE.md；本软件以\r\n"
        "AGPL-3.0 许可发布，全文见包根 LICENSE.txt。\r\n",
        encoding="utf-8")
    n_dirs = sum(1 for p in lic_dir.iterdir() if p.is_dir())
    n_files = sum(1 for p in lic_dir.rglob("*") if p.is_file())
    print(f"licenses/: {n_dirs} 个依赖目录, {n_files} 个许可文件")
    # TOPIQ 美学模型署名门禁(CC BY-NC-SA 4.0 §3(a)): 随包分发该模型时,
    # 包内必须有许可全文与 NOTICE 署名声明; 缺任一 → 终止构建
    verify_model_attributions(DIST)
    # LIC-002（公开构建严格模式）：对最终 dist 实际组件清单核对许可文本/
    # 内部例外清单；缺项 → 公开构建失败并列出缺少项；个人(开发)构建仅告警。
    enforce_build_license_policy(
        DIST, public,
        exceptions_path=PROJ / "packaging" / "license_exceptions.json",
        requirements_file=PROJ / "requirements.txt")
    freed = prune_dist(DIST)
    print(f"prune freed {freed // 1048576}MB")
    if public:
        # P1-15: 公开包自动最终凭据门禁（模块/文件/Key 值 + assert_pkg_100 --public）
        try:
            from credential_gate import (CredentialGateError,
                                         enforce_public_credential_gate)
        except Exception:
            sys.path.insert(0, str(PROJ / "packaging"))
            from credential_gate import (CredentialGateError,
                                         enforce_public_credential_gate)
        try:
            gate = enforce_public_credential_gate(
                DIST, proj=PROJ, run_assert_pkg=True)
        except CredentialGateError as exc:
            print(str(exc))
            raise SystemExit(2) from exc
        print("公开包凭据门禁通过：扫描 %d 个本机凭据值，"
              "assert_pkg_100 --public 通过" % gate["checked_values"])
    print("RELEASE READY:", DIST)
    print("=" * 62)
    if public:
        _im_path = PROJ / "assets" / "data" / "iucn_meta.json"
        _iver = ""
        if _im_path.is_file():
            try:
                import json as _json
                _iver = str(_json.loads(_im_path.read_text(encoding="utf-8"))
                            .get("red_list_version") or "").strip()
            except Exception:
                _iver = ""
        _iver_txt = f"（Version {_iver}）" if _iver else ""
        print(f"公开包：不含任何凭据，含 IUCN 保护等级码{_iver_txt}；"
              "发布前必须跑 tools/assert_pkg_100.py --public")
    else:
        print("个人包：已内置本机凭据，只能自用，不得公开")
    print("=" * 62)


if __name__ == "__main__":
    main()
