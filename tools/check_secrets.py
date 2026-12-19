# -*- coding: utf-8 -*-
"""明文密钥静态扫描(WP-G4, 2026-12-13): 只输出 文件:行号:模式名, 绝不输出值。

背景: 高德 Key 曾以明文进过仓库(后轮换, 见 SECURITY.md 的密钥处理规定)。
本检查在提交前与 CI 里跑, 保证"仓库里不出现任何明文密钥"这条红线不回退。

扫描范围(与 git 对齐, gitignored 目录天然不在内):
· 默认 = git 追踪文件 + 未追踪但未被忽略的文件(--tracked-only 只扫前者)
· 显式给出路径时只扫这些路径(仍套用大小/二进制过滤), 用于抽查单个文件

识别的密钥形状:
· 高德/eBird 风格 32 位字母数字 Key
· 高德 securityJsCode 安全密钥(前端注入形态)
· Cloudflare API 令牌(40 位大小写数字混合 / cfut_ 前缀)
· GitHub 令牌(ghp_ / gho_ / github_pat_ 前缀)
· key/secret/token/password 等变量被赋 16 位以上无空格字面量
· Authorization: Bearer <长令牌>
· amap_view 凭据回写痕迹(2026-12-13): def _dec 解码函数、
  DEFAULT_(WEB|JS)_(KEY|SECRET) = _dec(...) 混淆常量赋值

结构守卫(2026-12-13, 地图凭据迁移; 2026-12-20 增加 .gitignore 校验):
app/core/credentials_local.py 与 app/core/credentials_map_local.py 是本机
密钥文件, 一旦出现在 git 追踪清单即报(只报文件名); 同时要求二者仍被
.gitignore 精确忽略(git check-ignore), 防止规则被误删后本地凭据进 git。
它们只许存在于构建机/打包机。

豁免: 占位符值(含 your/example/__XX__ 等)、超过 2MB 的文件、二进制文件
(含 NUL 或 utf-8/gbk 都解不开); 行尾带 `# secrets:ok` 的行整行豁免——
与 `# i18n:ok` 同一套自文档化豁免, 只许用于测试夹具里的假密钥字面量等
确证无害的行, 历史命中不算基线——出现即报, 退出码 1。

用法: .venv/Scripts/python.exe -X utf8 tools/check_secrets.py [--tracked-only] [路径 ...]
      不带路径 = 全仓(追踪 + 未追踪未忽略); 带路径 = 只扫给出的文件/目录
输出: 相对路径:行号: 模式名; 末行汇总 SECRET_HITS=<n> FILES=<m>
退出码: 0=干净; 1=有命中
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
MAX_BYTES = 2 * 1024 * 1024   # 超过 2MB 一律跳过(数据文件/大二进制)

# 模式名 → (正则, 值所在捕获组, 该组是否有值可过滤)。值过滤只用于剔除
# 占位符误报, 命中信息本身只输出 模式名, 不输出任何捕获内容。
PATTERNS: list[tuple[str, re.Pattern, int]] = [
    ("AMap/eBird 32位密钥",
     re.compile(r"\b[0-9a-zA-Z]{32}\b"), 0),
    ("AMap securityJsCode 安全密钥",
     re.compile(r"securityJsCode\??\s*[:=]\s*[\"']([0-9a-zA-Z+/=]{16,})[\"']"), 1),
    ("Cloudflare API 令牌(40位混合)",
     re.compile(r"\b(?=[A-Za-z0-9_-]{40}\b)"
                r"(?=[A-Za-z0-9_-]*[A-Z])(?=[A-Za-z0-9_-]*[a-z])"
                r"(?=[A-Za-z0-9_-]*[0-9])[A-Za-z0-9_-]{40}\b"), 0),
    ("Cloudflare cfut_ 前缀令牌",
     re.compile(r"\bcfut_[A-Za-z0-9_-]{10,}"), 0),
    ("GitHub 令牌(ghp_/gho_)",
     re.compile(r"\b(?:ghp|gho)_[A-Za-z0-9]{30,}\b"), 0),
    ("GitHub 细粒度令牌(github_pat_)",
     re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), 0),
    ("通用 key/secret/token 赋值",
     re.compile(r"(?i)\b(api_?key|access_?key|secret_?key|app_?secret|"
                r"access_?token|refresh_?token|password|passwd|secret|"
                r"token|key)[\"']?\s*[:=]\s*[\"']([A-Za-z0-9_\-+/=.]{16,})[\"']"), 2),
    ("Bearer 长令牌",
     re.compile(r"(?i)\bbearer\s+([A-Za-z0-9_\-+/=.]{16,})"), 1),
    ("amap_view _dec 解码函数回写",
     re.compile(r"\bdef\s+_dec\s*\("), 0),
    ("amap_view 混淆Key常量赋值回写",
     re.compile(r"\bDEFAULT_(?:WEB|JS)_(?:KEY|SECRET)\s*=\s*_dec\s*\("), 0),
]

# 占位符形态: 文档/模板里的示例值不算命中。只作用于"值"的判断,
# 不会把真实密钥漏掉——真实密钥不含这些词形。
PLACEHOLDER = re.compile(
    r"(?i)(__|\.{3,}|your|example|placeholder|replace|changeme|"
    r"dummy|fake|sample|xxxx|replaceme|insert_|<[^>]*>)")

# 行级豁免标记(仿 # i18n:ok): 行尾(或行内)带此标记的行不扫描。
EXEMPT_MARK = "# secrets:ok"


LOCAL_CRED_FILES = ("app/core/credentials_local.py",
                    "app/core/credentials_map_local.py")


def git_files(args: list[str]) -> list[Path]:
    """跑只读的 git ls-files, 返回相对 PROJ 的路径列表; git 不可用则退化为空。"""
    try:
        p = subprocess.run(["git", "ls-files", "-z", *args], cwd=PROJ,
                           capture_output=True, timeout=30, check=True)
    except Exception:
        return []
    out = []
    for chunk in p.stdout.split(b"\0"):
        if chunk:
            out.append(PROJ / chunk.decode("utf-8", "surrogateescape"))
    return out


def git_ignored(relpath: str) -> bool | None:
    """本机凭据路径是否被 .gitignore 忽略; git 不可用返回 None。"""
    try:
        p = subprocess.run(["git", "check-ignore", "-q", "--", relpath],
                           cwd=PROJ, timeout=10)
    except Exception:
        return None
    if p.returncode == 0:
        return True
    if p.returncode == 1:
        return False
    return None


def decode_text(raw: bytes) -> str | None:
    """文件内容 → 文本; 含 NUL 或 utf-8/gbk 都解不开则视为二进制, 返回 None。"""
    if b"\x00" in raw[:8192]:
        return None
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


def scan_file(path: Path) -> list[tuple[int, str]]:
    """单文件扫描 → [(行号, 模式名)]。读失败/超限/二进制 → 空列表。"""
    try:
        if path.stat().st_size > MAX_BYTES:
            return []
        raw = path.read_bytes()
    except OSError:
        return []
    text = decode_text(raw)
    if text is None:
        return []
    hits: list[tuple[int, str]] = []
    for no, line in enumerate(text.splitlines(), start=1):
        if EXEMPT_MARK in line:
            continue
        for name, pat, val_idx in PATTERNS:
            for m in pat.finditer(line):
                if val_idx and m.lastindex and m.lastindex >= val_idx:
                    val = m.group(val_idx)
                    if not val or PLACEHOLDER.search(val):
                        continue
                # SQL 条件中 WHERE/AND 后的 settings 表 key 列比较（或无表前缀
                # 的裸 key），只豁免字段名恰为 key 且表前缀只能是 settings；
                # credentials.key / 其它表.key 以及 secret/token/password/
                # api_key/access_key 等实际凭据字段不得豁免。
                if (name == "通用 key/secret/token 赋值"
                        and m.group(1).lower() == "key"):
                    _prefix = line[:m.start()]
                    if re.search(
                            r"\b(?:WHERE|AND)\s+(?:settings\.)?$",
                            _prefix, re.I):
                        continue
                hits.append((no, name))
                break   # 同一行同一模式只报一次
    return hits


def rel(path: Path) -> str:
    try:
        return path.relative_to(PROJ).as_posix()
    except ValueError:
        return path.as_posix()


def main(argv: list[str]) -> int:
    tracked_only = "--tracked-only" in argv
    args = [a for a in argv if not a.startswith("--")]
    if args:
        # 显式路径: 目录则展开为其中的文件(仍套用大小/二进制过滤)
        cand: list[Path] = []
        for a in args:
            p = Path(a)
            if not p.is_absolute():
                p = (PROJ / a).resolve()
            if p.is_dir():
                cand.extend(q for q in sorted(p.rglob("*")) if q.is_file())
            else:
                cand.append(p)
    else:
        cand = git_files([])
        if not tracked_only:
            seen = set(cand)
            cand += [q for q in git_files(["--others", "--exclude-standard"])
                     if q not in seen]

    total = 0
    scanned = 0
    for p in cand:
        hits = scan_file(p)
        if hits:
            for no, name in hits:
                print(f"{rel(p)}:{no}: {name}")
            total += len(hits)
        scanned += 1
    # 结构守卫: 本机凭据文件被 git 追踪 = 红线命中(与内容扫描合并计数,
    # 只报文件名, 不涉及内容)。
    tracked_creds = set()
    for p in git_files(["--", *LOCAL_CRED_FILES]):
        tracked_creds.add(rel(p))
        print(f"{rel(p)}: 1: 本机凭据文件被git追踪")
        total += 1
    # 规则守卫: 两个本机凭据路径必须仍被 .gitignore 精确忽略(路径不存在时
    # git check-ignore 也能判断规则); git 不可用时跳过。
    for relpath in LOCAL_CRED_FILES:
        if relpath in tracked_creds:
            continue
        ignored = git_ignored(relpath)
        if ignored is False:
            print(f"{relpath}: 1: 本机凭据文件未被.gitignore忽略")
            total += 1
    print(f"SECRET_HITS={total} FILES={scanned}")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
