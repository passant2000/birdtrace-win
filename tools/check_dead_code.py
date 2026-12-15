# -*- coding: utf-8 -*-
"""死代码静态检查: 用标准库 ast 找"永远执行不到的语句"——同一语句块里,
位于 return/raise/continue/break/sys.exit()/os._exit() 之后的语句。

危害实例(本仓库真实踩过两次):
· tools/assert_pkg_100.py 曾把整段"1.0 新锚点"断言写在 sys.exit() 之后,
  109/109 从未真正检查过;
· tools/verify_share_exif.py 的 29 条断言落在 _classic 的 return 之后,
  0.8.5 起只跑 3 条——验证脚本看似全绿, 实际什么也没验。

原理: 逐语句块(module/function/class/if/try/except 的 body/orelse/
finalbody/handlers)扫描, 终结语句之后的兄弟语句整块报为死代码, 每块只报
第一处; 附带统计死代码行数与 check/ok/assert_/expect 断言调用数, 便于
评估漏检规模。只报候选, 需人工确认后删除或挪到终结语句之前。

用法: .venv/Scripts/python.exe -X utf8 tools/check_dead_code.py [目录或文件 ...]
      默认扫 app/ 和 tools/; 递归跳过 __pycache__/.git/build/dist/releases
输出: 每条 `相对路径:行号: <谁> 里 <终结语句> 之后还有 N 条语句(M 行, 断言调用 K 个)`;
      末尾汇总 DEAD_BLOCKS=<n> FILES=<m>
退出码: 0=干净; 1=有死代码; 2=有语法错误, 扫描不完整(打印 [SYNTAX])
基线: 2026-12-12 app/ + tools/ 0 处; 出现新条目说明有人把代码写在了终点之后
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
SKIP_DIRS = {"__pycache__", ".git", "build", "dist", "releases"}
TERMINATORS = ("Return", "Raise", "Continue", "Break")


def rel(path: Path) -> str:
    """相对仓库根的 posix 路径; 仓库外的文件回退为绝对路径。"""
    try:
        return path.relative_to(PROJ).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def collect(targets: list[Path]) -> list[Path]:
    """目录递归收集 .py(跳过 SKIP_DIRS), 文件原样收入; 去重保序。"""
    files: list[Path] = []
    seen: set[Path] = set()
    for t in targets:
        found = sorted(t.rglob("*.py")) if t.is_dir() else [t]
        for f in found:
            if t.is_dir() and set(f.parts) & SKIP_DIRS:
                continue
            if f not in seen:
                seen.add(f)
                files.append(f)
    return files


def _is_exit(st: ast.stmt) -> str | None:
    if type(st).__name__ in TERMINATORS:
        return type(st).__name__.lower()
    if isinstance(st, ast.Expr) and isinstance(st.value, ast.Call):
        f = st.value.func
        if isinstance(f, ast.Attribute) and f.attr in ("exit", "_exit") \
                and isinstance(f.value, ast.Name) and f.value.id in ("sys", "os"):
            return f"{f.value.id}.{f.attr}()"
    return None


def _calls(node) -> int:
    return sum(1 for n in ast.walk(node) if isinstance(n, ast.Call)
               and isinstance(n.func, ast.Name)
               and n.func.id in ("check", "ok", "assert_", "expect"))


def check_file(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    out: list[str] = []

    def walk_body(body, owner: str):
        for i, st in enumerate(body):
            if i > 0:
                term = _is_exit(body[i - 1])
                if term:
                    dead = body[i:]
                    n_lines = sum(d.end_lineno - d.lineno + 1 for d in dead)
                    n_calls = sum(_calls(d) for d in dead)
                    out.append("%s:%d: %s 里 %s 之后还有 %d 条语句(%d 行, 断言调用 %d 个)"
                               % (rel(path), dead[0].lineno, owner, term,
                                  len(dead), n_lines, n_calls))
                    break
            for field in ("body", "orelse", "finalbody"):
                sub = getattr(st, field, None)
                if isinstance(sub, list):
                    name = getattr(st, "name", None) or type(st).__name__.lower()
                    walk_body(sub, f"{name}:{st.lineno}" if isinstance(
                        st, (ast.FunctionDef, ast.ClassDef)) else f"{owner} 的 {type(st).__name__}@{st.lineno}")
            for h in getattr(st, "handlers", []):
                walk_body(h.body, f"{owner} 的 except@{h.lineno}")

    walk_body(tree.body, "<module>")
    return out


def main() -> int:
    targets = [Path(a).resolve() for a in sys.argv[1:]] or [
        PROJ / "app", PROJ / "tools"]
    files = collect(targets)
    total = n_syntax = 0
    for f in files:
        try:
            hits = check_file(f)
        except SyntaxError as e:
            print(f"[SYNTAX] {rel(f)}: {e}")
            n_syntax += 1
            continue
        for h in hits:
            print(h)
        total += len(hits)
    print(f"DEAD_BLOCKS={total} FILES={len(files)}")
    if n_syntax:
        return 2
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
