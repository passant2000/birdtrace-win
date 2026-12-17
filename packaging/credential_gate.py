# -*- coding: utf-8 -*-
"""P1-15 / A10: 公开包构建自动凭据门禁（失败关闭，不依赖构建者记得手动跑扫描）。

检查：
1. 产物中不得出现凭据模块/密钥文件（credentials_local.py /
   credentials_map_local.py / _pkg_keys.py 及其 .pyc）；
2. 用构建机本机凭据值（credentials_local / credentials_map_local /
   data/_pkg_keys.py / BT_PKG_KEYS / BT_MAPTILER_KEY）扫描产物全部文件，
   出现任意值即失败；
3. 真实构建由 make_release 额外调用 tools/assert_pkg_100.py --public，
   校验 PYZ 内不含凭据模块且 Key 值零出现。

A10 失败关闭：
- 本机凭据来源存在但读取/AST 解析/加载失败 → 不是“没有凭据”，直接失败；
- 产物目录/文件无法完整遍历或读取 → 扫描范围不能证明完整，直接失败；
- 错误信息绝不打印实际密钥内容。
"""
from __future__ import annotations

import ast
import importlib.util
import os
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
FORBIDDEN_NAMES = {
    "credentials_local.py", "credentials_local.pyc",
    "credentials_map_local.py", "credentials_map_local.pyc",
    "_pkg_keys.py", "_pkg_keys.pyc",
}


class CredentialGateError(RuntimeError):
    """公开包凭据扫描失败（构建必须失败）。"""


def _safe_exc(exc: BaseException) -> str:
    """异常信息脱敏：只给异常类型，避免把源码/密钥片段打进日志。"""
    if isinstance(exc, CredentialGateError):
        return str(exc)
    return type(exc).__name__


def _strings_from_py(path: Path) -> list[str]:
    """用 AST 提取 .py 中的字符串常量（不执行文件）。

    读取/AST 解析失败抛 CredentialGateError，不得返回空列表伪装成功。
    """
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=str(p))
    except Exception as exc:
        raise CredentialGateError(
            "cannot read/parse credential source %s (%s)"
            % (p.name, _safe_exc(exc))) from None
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            s = node.value.strip()
            if len(s) >= 6:
                out.append(s)
    return out


def local_sensitive_values(proj: Path = PROJ) -> list[bytes]:
    """收集构建机本机凭据值（仅内存使用，绝不打印/写入日志）。

    来源存在但无法读取/解析/加载时抛 CredentialGateError（失败关闭）。
    来源确实不存在（未配置）返回空列表。
    """
    proj = Path(proj)
    vals: list[str] = []
    for rel in ("app/core/credentials_local.py",
                "app/core/credentials_map_local.py",
                "data/_pkg_keys.py"):
        p = proj / rel
        try:
            exists = p.exists()
        except OSError as exc:
            raise CredentialGateError(
                "credential source check failed for %s (%s)"
                % (rel, _safe_exc(exc))) from None
        if not exists:
            continue
        try:
            is_file = p.is_file()
        except OSError as exc:
            raise CredentialGateError(
                "credential source stat failed for %s (%s)"
                % (rel, _safe_exc(exc))) from None
        if not is_file:
            raise CredentialGateError(
                "credential source is not a regular file: %s" % rel)
        vals.extend(_strings_from_py(p))
    # 复用 tools/_pkg_secrets.py 的读取约定（环境变量/本地文件）
    secrets_mod = proj / "tools" / "_pkg_secrets.py"
    try:
        mod_exists = secrets_mod.exists()
    except OSError as exc:
        raise CredentialGateError(
            "pkg secrets reader check failed (%s)" % _safe_exc(exc)) from None
    if mod_exists:
        try:
            if not secrets_mod.is_file():
                raise CredentialGateError(
                    "pkg secrets reader is not a regular file")
            spec = importlib.util.spec_from_file_location(
                "_bt_pkg_secrets_gate", str(secrets_mod))
            if spec is None or spec.loader is None:
                raise CredentialGateError("pkg secrets reader cannot be loaded")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            plain = mod.plain_keys()
            mt = mod.mt_key()
            for b in plain:
                if b:
                    vals.append(b.decode("utf-8", "ignore"))
            if mt:
                vals.append(mt.decode("utf-8", "ignore"))
        except CredentialGateError:
            raise
        except Exception as exc:
            raise CredentialGateError(
                "pkg secrets reader failed (%s)" % _safe_exc(exc)) from None
    # 过滤明显非凭据的通用字符串（如模块名），只保留较长且不像路径的值
    clean = []
    for s in vals:
        t = s.strip()
        if len(t) < 8:
            continue
        if t.startswith(("http://", "https://")) and "token" not in t.lower():
            continue
        # 常见字段名/文件名不当作密钥值
        if t in ("CF_ACCOUNT", "CF_TOKEN", "AMAP_WEB_KEY", "AMAP_JS_KEY",
                 "AMAP_JS_SECRET"):
            continue
        clean.append(t)
    return sorted({x.encode("utf-8") for x in clean})


def _list_dist_files(dist_dir: Path) -> tuple[list[Path], list[str]]:
    """遍历产物全部文件；任何目录/条目错误都使扫描不完整（fail closed）。"""
    files: list[Path] = []
    problems: list[str] = []
    dist_dir = Path(dist_dir)

    def _onerror(exc):
        fn = getattr(exc, "filename", "") or _safe_exc(exc)
        problems.append("cannot scan dist directory: %s" % fn)

    try:
        walker = os.walk(str(dist_dir), topdown=True, onerror=_onerror,
                         followlinks=False)
        for root, dirs, names in walker:
            for nm in names:
                p = Path(root) / nm
                try:
                    if p.is_symlink():
                        problems.append(
                            "unexpected symlink in public dist: %s"
                            % p.relative_to(dist_dir))
                        continue
                    if not p.is_file():
                        problems.append(
                            "dist entry is not a regular file: %s"
                            % p.relative_to(dist_dir))
                        continue
                except OSError as exc:
                    problems.append("cannot stat dist file: %s (%s)" % (
                        p.relative_to(dist_dir), _safe_exc(exc)))
                    continue
                files.append(p)
    except Exception as exc:
        problems.append("dist traversal failed: %s" % _safe_exc(exc))
    return files, problems


def _scan_values(files: list[Path], values: list[bytes],
                 dist_dir: Path,
                 max_bytes_per_file: int | None = None) -> list[str]:
    problems = []
    if not values:
        return problems
    dist_dir = Path(dist_dir)
    for p in files:
        try:
            data = p.read_bytes()
        except OSError as exc:
            problems.append("cannot read dist file %s (%s)"
                            % (p.relative_to(dist_dir), _safe_exc(exc)))
            continue
        except Exception as exc:
            problems.append("cannot read dist file %s (%s)"
                            % (p.relative_to(dist_dir), _safe_exc(exc)))
            continue
        if max_bytes_per_file is not None and len(data) > max_bytes_per_file:
            data = data[:max_bytes_per_file]
        for v in values:
            if v and v in data:
                problems.append("sensitive value present in %s" % p.relative_to(dist_dir))
                break
    return problems


def verify_public_dist(dist_dir: Path, *, proj: Path = PROJ,
                       values: list[bytes] | None = None,
                       run_assert_pkg: bool = False) -> dict:
    """扫描公开包产物；返回 {ok, problems, checked_values}。失败关闭。"""
    dist_dir = Path(dist_dir)
    problems: list[str] = []
    if not dist_dir.is_dir():
        problems.append("dist directory missing: %s" % dist_dir)
        return {"ok": False, "problems": problems, "checked_values": 0}
    files, werrs = _list_dist_files(dist_dir)
    problems.extend(werrs)
    for p in files:
        name = p.name.lower()
        if name in FORBIDDEN_NAMES or (
                name.startswith("credentials_") and name.endswith((".py", ".pyc"))):
            problems.append("forbidden credential file: %s" % p.relative_to(dist_dir))
    if values is None:
        try:
            values = local_sensitive_values(proj)
        except Exception as exc:
            problems.append("local credential sources could not be verified: %s"
                            % _safe_exc(exc))
            values = []
    if not isinstance(values, (list, tuple)):
        problems.append("sensitive value list invalid")
        values = []
    problems.extend(_scan_values(list(files), list(values), dist_dir))
    if run_assert_pkg:
        import subprocess
        import sys
        try:
            r = subprocess.run(
                [sys.executable, "-X", "utf8",
                 str(Path(proj) / "tools" / "assert_pkg_100.py"), "--public"],
                cwd=str(proj), capture_output=True, text=True, timeout=300)
            if r.returncode != 0:
                tail = (r.stdout or "")[-800:] + (r.stderr or "")[-400:]
                problems.append("assert_pkg_100 --public failed: " + tail.replace("\n", " | "))
        except Exception as exc:
            problems.append("assert_pkg_100 --public could not run: %s"
                            % _safe_exc(exc))
    return {"ok": not problems, "problems": problems,
            "checked_values": len(values)}


def enforce_public_credential_gate(dist_dir: Path, *, proj: Path = PROJ,
                                   values: list[bytes] | None = None,
                                   run_assert_pkg: bool = True) -> dict:
    """公开构建最终门禁：失败抛 CredentialGateError，构建必须中止。"""
    res = verify_public_dist(dist_dir, proj=proj, values=values,
                             run_assert_pkg=run_assert_pkg)
    if not res["ok"]:
        raise CredentialGateError(
            "public build credential scan failed:\n  - "
            + "\n  - ".join(res["problems"]))
    return res
