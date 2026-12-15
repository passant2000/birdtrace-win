# -*- coding: utf-8 -*-
"""未定义名字静态检查: 用标准库 ast 找"Load 了但整个模块都没绑定的名字"候选。

为什么需要: Qt 槽函数里的 NameError 不会冒泡, 界面表现为"按钮点了没反应",
运行期极难定位; 本检查不启动界面、逐文件 AST 扫描, 比运行时更早抓漏。
历史实例: actions._open_site、import_page._scan_run(漏 QMessageBox)、
controller._video_tick(漏 Qt)、timeline/select_bar.py 的 _select_by_date
/_relink(漏 QFormLayout/QDialogButtonBox/Path)。

原理(从宽, 只报"整个模块都没有"的名字, 非精确作用域分析):
· 绑定来源: 赋值/导入/def/class/for/with/except/海象/推导式目标/形参;
  函数局部 = 形参 + 函数体内所有绑定(嵌套 def/class 只登记名字不深入)
· 类体与推导式各算一个作用域; 内置名 + 模块级名字 + 各层作用域里
  都找不到的 Load 名 → 报告
· 含 `from x import *` 的文件整份跳过: 星号导入把哪些名字带进模块无法
  静态判定, 逐条报会是海量误报
· 只报候选, 需人工复核——动态 getattr/exec/运行期注入等会造成误报

用法: .venv/Scripts/python.exe -X utf8 tools/check_undef_names.py [目录或文件 ...]
      默认扫 app/; 递归跳过 __pycache__/.git/build/dist/releases
输出: 每条候选 "相对路径:行号: 未定义的名字 `X`";
      末尾汇总 UNDEF_CANDIDATES=<n> FILES=<m> SKIPPED_STAR_IMPORT=<k>
      (FILES 含语法错误与因 import * 整份跳过的文件)
退出码: 0=干净; 1=有候选; 2=有语法错误, 扫描不完整(打印 [SYNTAX])
基线: 2026-12-12 app/ 全树 0 条; 出现新候选先人工确认是真漏导入再修
"""
from __future__ import annotations

import ast
import builtins
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
SKIP_DIRS = {"__pycache__", ".git", "build", "dist", "releases"}
BUILTINS = set(dir(builtins)) | {"__file__", "__name__", "__doc__",
                                 "__package__", "__spec__", "__path__"}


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


class _Bindings(ast.NodeVisitor):
    """收集一个作用域内绑定的名字: 赋值/导入/def/for/with/except/海象/
    嵌套 def·class 的名字。不进入嵌套函数/类的作用域(只登记它们的名字)。"""

    def __init__(self):
        self.names: set[str] = set()
        self.globals: set[str] = set()
        self.nonlocals: set[str] = set()

    def _target(self, t):
        if isinstance(t, ast.Name):
            self.names.add(t.id)
        elif isinstance(t, (ast.Tuple, ast.List)):
            for e in t.elts:
                self._target(e)
        elif isinstance(t, ast.Starred):
            self._target(t.value)

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.names.add(node.id)

    def visit_arg(self, node):
        self.names.add(node.arg)

    def visit_FunctionDef(self, node):
        self.names.add(node.name)

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_Lambda(self, node):
        pass                       # lambda 是表达式, 无名字

    def visit_Import(self, node):
        for a in node.names:
            self.names.add(a.asname or a.name.split(".")[0])

    def visit_ImportFrom(self, node):
        for a in node.names:
            if a.name != "*":
                self.names.add(a.asname or a.name)

    def visit_Global(self, node):
        self.globals.update(node.names)

    def visit_Nonlocal(self, node):
        self.nonlocals.update(node.names)

    def visit_ExceptHandler(self, node):
        if node.name:
            self.names.add(node.name)
        self.generic_visit(node)    # 处理器体内的赋值/导入也是本作用域绑定


def _bindings_of(node) -> _Bindings:
    b = _Bindings()
    scope = [node] if not isinstance(node, ast.Lambda) else [node.body]
    for n in scope:
        b.visit(n)
    return b


def _func_locals(fn) -> set[str]:
    """函数局部名: 形参 + 函数体内所有绑定(含嵌套作用域里绑定的名字,
    从宽处理——目的是找"整个模块都没有的名字", 不是精确作用域分析)。"""
    b = _Bindings()
    args = fn.args
    for a in (args.posonlyargs + args.args + args.kwonlyargs):
        b.names.add(a.arg)
    if args.vararg:
        b.names.add(args.vararg.arg)
    if args.kwarg:
        b.names.add(args.kwarg.arg)
    for n in ast.iter_child_nodes(fn):
        b.visit(n)
    return b.names


class _Check(ast.NodeVisitor):
    def __init__(self, path: Path, mod_names: set[str]):
        self.path = path
        self.mod = mod_names
        self.hits: list[tuple[int, str]] = []

    def _seen(self, name, scopes) -> bool:
        return name in BUILTINS or name in self.mod or any(
            name in s for s in scopes)

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load) and not self._seen(
                node.id, self.scopes):
            self.hits.append((node.lineno, node.id))

    def _run_func(self, fn, scopes):
        loc = _func_locals(fn)
        self.scopes = scopes + [loc]
        # 默认值/装饰器在外层作用域求值
        for d in getattr(fn, "decorator_list", []):
            self.visit(d)
        defaults = getattr(fn.args, "defaults", []) + \
            getattr(fn.args, "kw_defaults", [])
        for d in defaults:
            if d is not None:
                self.visit(d)
        body = [fn.body] if isinstance(fn, ast.Lambda) else fn.body
        for st in body:
            self.visit(st)
        self.scopes = scopes

    def visit_FunctionDef(self, node):
        self._run_func(node, self.scopes)

    def visit_AsyncFunctionDef(self, node):
        self._run_func(node, self.scopes)

    def visit_Lambda(self, node):
        self._run_func(node, self.scopes)

    def visit_ClassDef(self, node):
        for d in node.decorator_list + node.bases + [
                k.value for k in node.keywords]:
            self.visit(d)
        # 类体是一个作用域: 类级 def/赋值在类体内可见(方法不看类作用域)
        cb = _Bindings()
        for st in node.body:
            cb.visit(st)
        self.scopes = self.scopes + [cb.names]
        for st in node.body:
            self.visit(st)
        self.scopes = self.scopes[:-1]

    def visit_ListComp(self, node):
        self._comp(node)

    visit_SetComp = visit_ListComp
    visit_DictComp = visit_ListComp
    visit_GeneratorExp = visit_ListComp

    def _comp(self, node):
        names = set()
        for g in node.generators:
            for n in ast.walk(g.target):
                if isinstance(n, ast.Name):
                    names.add(n.id)
        self.scopes = self.scopes + [names]
        for g in node.generators:
            self.visit(g.iter)
            for c in g.ifs:
                self.visit(c)
        if isinstance(node, ast.DictComp):
            self.visit(node.key)
            self.visit(node.value)
        else:
            self.visit(node.elt)
        self.scopes = self.scopes[:-1]


def check_file(path: Path) -> tuple[list[tuple[int, str]], bool]:
    """返回 (候选[(行号, 名字)], 是否因 `import *` 整份跳过); 语法错误上抛。"""
    src = path.read_text(encoding="utf-8", errors="replace")
    tree = ast.parse(src)
    top = _Bindings()
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                          ast.ClassDef)):
            top.names.add(n.name)     # 模块级的 def/class 也是模块级名字
            continue
        if isinstance(n, ast.If):
            # `if TYPE_CHECKING:` 等条件块里的导入也算模块级名字(从宽)
            for m in ast.walk(n):
                if isinstance(m, (ast.Import, ast.ImportFrom, ast.Assign,
                                  ast.AnnAssign)):
                    top.visit(m)
            continue
        if isinstance(n, ast.Try):
            for m in ast.walk(n):
                if isinstance(m, (ast.Import, ast.ImportFrom)):
                    top.visit(m)
            continue
        top.visit(n)
    for n in tree.body:
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                if a.name == "*":
                    return [], True          # 星号导入: 无法判定, 整份跳过
    c = _Check(path, top.names)
    c.scopes = []
    for n in tree.body:
        c.visit(n)
    return [(ln, name) for ln, name in c.hits], False


def main() -> int:
    targets = [Path(a).resolve() for a in sys.argv[1:]] or [PROJ / "app"]
    files = collect(targets)
    total = n_star = n_syntax = 0
    for f in files:
        try:
            hits, star = check_file(f)
        except SyntaxError as e:
            print(f"[SYNTAX] {rel(f)}: {e}")
            n_syntax += 1
            continue
        if star:
            n_star += 1
        for ln, name in sorted(hits):
            print(f"{rel(f)}:{ln}: 未定义的名字 `{name}`")
        total += len(hits)
    print(f"UNDEF_CANDIDATES={total} FILES={len(files)} "
          f"SKIPPED_STAR_IMPORT={n_star}")
    if n_syntax:
        return 2
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
