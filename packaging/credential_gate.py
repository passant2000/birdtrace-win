# -*- coding: utf-8 -*-
"""P1-15: 公开包构建自动凭据门禁（不依赖构建者记得手动跑扫描）。

检查：
1. 产物中不得出现凭据模块/密钥文件（credentials_local.py /
   credentials_map_local.py / _pkg_keys.py 及其 .pyc）；
2. 用构建机本机凭据值（credentials_local / credentials_map_local /
   data/_pkg_keys.py / BT_PKG_KEYS / BT_MAPTILER_KEY）扫描产物全部文件，
   出现任意值即失败；
3. 真实构建由 make_release 额外调用 tools/assert_pkg_100.py --public，
   校验 PYZ 内不含凭据模块且 Key 值零出现。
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


def _strings_from_py(path: Path) -> list[str]:
    """用 AST 提取 .py 中的字符串常量（不执行文件）。"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            s = node.value.strip()
            if len(s) >= 6:
                out.append(s)
    return out


def local_sensitive_values(proj: Path = PROJ) -> list[bytes]:
    """收集构建机本机凭据值（仅内存使用，绝不打印/写入日志）。"""
    vals: list[str] = []
    for rel in ("app/core/credentials_local.py",
                "app/core/credentials_map_local.py",
                "data/_pkg_keys.py"):
        p = Path(proj) / rel
        if p.is_file():
            vals.extend(_strings_from_py(p))
    # 复用 tools/_pkg_secrets.py 的读取约定（环境变量/本地文件）
    secrets_mod = Path(proj) / "tools" / "_pkg_secrets.py"
    if secrets_mod.is_file():
        try:
            spec = importlib.util.spec_from_file_location(
                "_bt_pkg_secrets_gate", str(secrets_mod))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            for b in mod.plain_keys():
                if b:
                    vals.append(b.decode("utf-8", "ignore"))
            mk = mod.mt_key()
            if mk:
                vals.append(mk.decode("utf-8", "ignore"))
        except Exception:
            pass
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


def _scan_values(dist_dir: Path, values: list[bytes],
                 max_bytes_per_file: int | None = None) -> list[str]:
    problems = []
    if not values:
        return problems
    dist_dir = Path(dist_dir)
    for p in dist_dir.rglob("*"):
        if not p.is_file():
            continue
        try:
            data = p.read_bytes()
        except OSError:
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
    """扫描公开包产物；返回 {ok, problems, checked_values}。"""
    dist_dir = Path(dist_dir)
    problems: list[str] = []
    if not dist_dir.is_dir():
        problems.append("dist directory missing: %s" % dist_dir)
        return {"ok": False, "problems": problems, "checked_values": 0}
    for p in dist_dir.rglob("*"):
        name = p.name.lower()
        if name in FORBIDDEN_NAMES or (
                name.startswith("credentials_") and name.endswith((".py", ".pyc"))):
            problems.append("forbidden credential file: %s" % p.relative_to(dist_dir))
    if values is None:
        values = local_sensitive_values(proj)
    problems.extend(_scan_values(dist_dir, values))
    if run_assert_pkg:
        import subprocess
        import sys
        r = subprocess.run(
            [sys.executable, "-X", "utf8",
             str(Path(proj) / "tools" / "assert_pkg_100.py"), "--public"],
            cwd=str(proj), capture_output=True, text=True)
        if r.returncode != 0:
            tail = (r.stdout or "")[-800:] + (r.stderr or "")[-400:]
            problems.append("assert_pkg_100 --public failed: " + tail.replace("\n", " | "))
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
