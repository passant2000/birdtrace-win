# -*- coding: utf-8 -*-
"""打包运行时资源清单与许可严格校验（PKG-VERIFY-001 / LIC-001 / LIC-002）。

纯标准库；可被 tools/assert_pkg_100.py、packaging/make_release.py 与
tools/verify_release_licenses.py 导入。不做任何构建/发布动作，只读校验。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

PACKAGING_DIR = Path(__file__).resolve().parent
PROJ_ROOT = PACKAGING_DIR.parent
RUNTIME_MANIFEST = PACKAGING_DIR / "runtime_resources.json"
LICENSE_EXCEPTIONS = PACKAGING_DIR / "license_exceptions.json"
EXCEPTION_NOTE = "internal accepted-risk record; NOT a license grant"
PLACEHOLDER_MARKER = "assets/models/_placeholder_models.json"
REQUIRED_LICENSE_PATTERNS = ("license*", "licence*", "copying*", "notice*",
                             "licenseref*")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def load_runtime_manifest(path=None) -> dict:
    p = Path(path) if path else RUNTIME_MANIFEST
    return json.loads(p.read_text(encoding="utf-8"))


def validate_license_exceptions(doc) -> list[str]:
    """校验内部例外清单格式；返回错误列表（空=通过）。"""
    errors: list[str] = []
    if not isinstance(doc, dict):
        return ["license exceptions root must be an object"]
    if doc.get("note") != EXCEPTION_NOTE:
        errors.append("note must be %r" % EXCEPTION_NOTE)
    exc = doc.get("exceptions")
    if not isinstance(exc, list):
        errors.append("exceptions must be a list")
        return errors
    seen = set()
    for i, ent in enumerate(exc):
        if not isinstance(ent, dict):
            errors.append("[%d] entry must be an object" % i)
            continue
        for key in ("resource", "reason", "decided_by", "decided_at",
                    "scope"):
            val = ent.get(key)
            if not isinstance(val, str) or not val.strip():
                errors.append("[%d] missing/empty %s" % (i, key))
        res = str(ent.get("resource") or "")
        if any(ch in res for ch in "*?[]"):
            errors.append("[%d] wildcard not allowed in resource: %r"
                          % (i, res))
        if res in seen:
            errors.append("[%d] duplicate resource %r" % (i, res))
        seen.add(res)
    return errors


def load_license_exceptions(path=None) -> tuple[dict, list[str]]:
    p = Path(path) if path else LICENSE_EXCEPTIONS
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        return {}, ["license exceptions unreadable: %s" % exc]
    return doc, validate_license_exceptions(doc)


def exception_resources(path=None) -> set[str]:
    doc, errs = load_license_exceptions(path)
    if errs:
        return set()
    return {str(e.get("resource")) for e in doc.get("exceptions") or []}


def _file_ok(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def check_runtime_resources(dist_dir, *, placeholder_models: bool = False,
                            manifest_path=None) -> dict:
    """校验冻结包 dist 的完整运行时资源清单。

    - 模型：真实模型模式要求文件存在且大小 >= min_real_bytes，且不得存在
      占位标记；占位模型模式要求 _placeholder_models.json 标记存在、模型
      文件存在（可很小），并明确标注 model_mode=placeholder（不代表真实模型
      验收通过）。
    - 数据/地图/模板/帮助/品牌/文档/根许可文件：必须存在；
    - 精确目录（exact_dirs）：实际文件集合必须与清单一致（无缺项/无多余）；
    - licenses：README/LGPL/GPL 与依赖目录数、关键 glob 存在。
    """
    dist = Path(dist_dir)
    try:
        man = load_runtime_manifest(manifest_path)
    except Exception as exc:
        return {"ok": False, "model_mode": "unknown",
                "missing": [{"kind": "manifest_unreadable",
                             "path": str(manifest_path or RUNTIME_MANIFEST),
                             "detail": str(exc)}],
                "too_small": [], "unexpected": [], "license_issues": []}
    missing: list[dict] = []
    too_small: list[dict] = []
    unexpected: list[dict] = []
    license_issues: list[dict] = []

    expected_all: set[str] = set()
    for group in ("data", "help", "maps", "brand", "templates", "docs",
                  "root_files"):
        for rel in man.get(group) or []:
            expected_all.add(rel)
            if not _file_ok(dist / rel):
                missing.append({"kind": "missing", "group": group,
                                "path": rel})
    for ent in man.get("models") or []:
        rel = ent.get("path")
        if not rel:
            continue
        expected_all.add(rel)
        p = dist / rel
        if not _file_ok(p):
            missing.append({"kind": "missing", "group": "models",
                            "path": rel})
            continue
        if not placeholder_models:
            try:
                size = p.stat().st_size
            except OSError:
                size = -1
            min_b = int(ent.get("min_real_bytes") or 1)
            if size < min_b:
                too_small.append({"path": rel, "size": size,
                                  "min_real_bytes": min_b})
    marker = dist / PLACEHOLDER_MARKER
    model_mode = "placeholder" if placeholder_models else "real"
    if placeholder_models:
        if not marker.is_file():
            missing.append({"kind": "missing_placeholder_marker",
                            "path": PLACEHOLDER_MARKER})
    else:
        if marker.exists():
            unexpected.append({"kind": "placeholder_marker_present",
                               "path": PLACEHOLDER_MARKER})
    # 精确目录比对（无缺项、无多余）
    for drel in man.get("exact_dirs") or []:
        actual = set()
        dpath = dist / drel
        if dpath.is_dir():
            for p in dpath.rglob("*"):
                if p.is_file():
                    actual.add(p.relative_to(dist).as_posix())
        want = {x for x in expected_all if x.startswith(drel.rstrip("/") + "/")}
        for x in sorted(want - actual):
            if not any(m.get("path") == x and m.get("group") != "models"
                       for m in missing):
                # models missing already recorded above
                if not (drel == "assets/models" and any(
                        x.startswith("assets/models/") for x in want)
                        and any(m.get("path") == x for m in missing)):
                    missing.append({"kind": "missing", "group": drel,
                                    "path": x})
        for x in sorted(actual - want):
            if placeholder_models and x == PLACEHOLDER_MARKER:
                continue
            unexpected.append({"kind": "unexpected", "group": drel,
                               "path": x})
    # licenses 规则
    lic = man.get("licenses") or {}
    for rel in lic.get("required_files") or []:
        if not _file_ok(dist / rel):
            license_issues.append({"kind": "missing_license_file",
                                   "path": rel})
    ldir = dist / "licenses"
    dep_dirs = [p for p in ldir.iterdir() if p.is_dir()] \
        if ldir.is_dir() else []
    min_dirs = int(lic.get("min_dependency_dirs") or 0)
    if len(dep_dirs) < min_dirs:
        license_issues.append({"kind": "too_few_license_dirs",
                               "actual": len(dep_dirs),
                               "min": min_dirs})
    for d in dep_dirs:
        if not any(p.is_file() for p in d.rglob("*")):
            license_issues.append({"kind": "empty_license_dir",
                                   "path": d.name})
    for pat in lic.get("required_glob_patterns") or []:
        if not list(dist.glob(pat)):
            license_issues.append({"kind": "missing_license_glob",
                                   "pattern": pat})
    ok = not (missing or too_small or unexpected or license_issues)
    return {
        "ok": ok,
        "model_mode": model_mode,
        "missing": missing,
        "too_small": too_small,
        "unexpected": unexpected,
        "license_issues": license_issues,
        "checked_keys": sorted(expected_all),
    }


def _parse_requirements(path: Path) -> list[str]:
    names: list[str] = []
    if not path.is_file():
        return ["PyInstaller"]
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        name = re.split(r"[<>=!~;\[\s]", line, 1)[0].strip()
        if name:
            names.append(name)
    if not any(_norm(x) == _norm("PyInstaller") for x in names):
        names.append("PyInstaller")
    return names


def _license_dir_for(dist_lic: Path, req: str):
    if not dist_lic.is_dir():
        return None
    rn = _norm(req)
    for d in sorted(dist_lic.iterdir()):
        if not d.is_dir():
            continue
        dn = _norm(d.name)
        if dn == rn or dn.startswith(rn + "-"):
            if any(p.is_file() for p in d.rglob("*")):
                return d
    return None


def verify_dist_license_components(dist_dir, *,
                                   exceptions_path=None,
                                   requirements_file=None) -> dict:
    """LIC-002：对最终 dist 的实际组件做严格许可核对。

    - requirements.txt + PyInstaller 列出的每个组件：dist/licenses/ 必须
      有对应 `<name>-<version>/` 目录且含至少一个许可文件，或例外清单中有
      精确 `pip:<归一化名>` 记录；
    - 运行时服务/文件例外（高德免 Key 瓦片、china_provinces.json）：必须
      在例外清单中有精确 resource 记录；
    - 返回 {ok, missing:[{component,reason}], components:[{name,version,...}],
      exceptions:[...], errors:[...]}。缺项/例外清单非法 → ok=False。
    """
    dist = Path(dist_dir)
    exc_path = Path(exceptions_path) if exceptions_path else LICENSE_EXCEPTIONS
    req_path = Path(requirements_file) if requirements_file else (
        PROJ_ROOT / "requirements.txt")
    doc, exc_errors = load_license_exceptions(exc_path)
    exc_set = {str(e.get("resource")) for e in (doc.get("exceptions") or [])} \
        if not exc_errors else set()
    try:
        man = load_runtime_manifest()
    except Exception:
        man = {}
    missing: list[dict] = []
    components: list[dict] = []
    allowed_exceptions: list[str] = []
    dist_lic = dist / "licenses"

    for req in _parse_requirements(req_path):
        rn = _norm(req)
        d = _license_dir_for(dist_lic, req)
        if d is not None:
            if d.name.lower().startswith(rn):
                ver = d.name[len(rn) + 1:] if len(d.name) > len(rn) else ""
            else:
                # 用归一化后的剩余部分近似版本（保留原始目录名供审计）
                ver = d.name.split("-", 1)[1] if "-" in d.name else ""
            components.append({"name": req, "normalized": rn,
                               "version": ver, "license_dir": d.name,
                               "license_files": sum(
                                   1 for p in d.rglob("*") if p.is_file())})
            continue
        if ("pip:" + rn) in exc_set or rn in exc_set:
            allowed_exceptions.append("pip:" + rn)
            components.append({"name": req, "normalized": rn,
                               "version": "", "license_dir": "",
                               "exception": "pip:" + rn})
            continue
        missing.append({"component": req, "normalized": rn,
                        "kind": "license_missing",
                        "reason": "no license files under licenses/ and not "
                                  "listed in license_exceptions.json"})

    for svc in man.get("services") or []:
        res = svc.get("exception_resource") or svc.get("id")
        if svc.get("license_mode") == "exception":
            if res in exc_set:
                allowed_exceptions.append(res)
            elif svc.get("required", True):
                missing.append({"component": res,
                                "kind": "exception_missing",
                                "reason": "runtime service has no license "
                                          "and no accepted-risk exception"})
    for ent in man.get("data_exception_resources") or []:
        res = ent.get("resource")
        present = ent.get("present_path")
        if not res:
            continue
        if present and not (dist / present).is_file():
            # 文件缺失由 runtime resource 检查负责，这里不重复
            continue
        if res in exc_set:
            allowed_exceptions.append(res)
        elif ent.get("required", True):
            missing.append({"component": res,
                            "kind": "exception_missing",
                            "reason": "runtime data file has no license and "
                                      "no accepted-risk exception"})

    return {
        "ok": not missing and not exc_errors,
        "missing": missing,
        "components": components,
        "exceptions": sorted(set(allowed_exceptions)),
        "errors": exc_errors,
        "exceptions_path": str(exc_path),
    }


def write_component_manifest(dist_dir, result: dict) -> Path:
    """把最终 dist 的组件/许可清单写入 licenses/_components.json（记录版本）。"""
    lic_dir = Path(dist_dir) / "licenses"
    lic_dir.mkdir(parents=True, exist_ok=True)
    doc = {
        "generated_at": __import__("time").strftime("%Y-%m-%dT%H:%M:%S"),
        "ok": bool(result.get("ok")),
        "components": result.get("components") or [],
        "exceptions": result.get("exceptions") or [],
        "missing": result.get("missing") or [],
    }
    dst = lic_dir / "_components.json"
    dst.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    return dst
