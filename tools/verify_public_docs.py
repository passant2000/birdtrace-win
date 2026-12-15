# -*- coding: utf-8 -*-
"""对外文档定稿验证(2026-12-14, WP-OSS-2):

纯文本检查, 不导入 Qt、不开窗口、不写任何文件, 只用标准库。
对象是 6 份对外文档: README.md / README_EN.md / NOTICE.md /
docs/PRIVACY.md / CONTRIBUTING.md / SECURITY.md:
① 六份文件都存在, 且行尾保持 LF(不含 CR);
② Markdown 链接与图片里的相对路径(links/images, 去掉 #锚点)指向的
   文件在仓库里都存在(http/https/mailto/纯锚点跳过);
③ 不含公开树禁用字样: 通用字样(本机路径前缀/内部流程字样/「待确认 /
   拟以 / 待补充 / TODO」)写在本脚本里; 本机专用的字样(用户名、代理端口、
   内部仓库名等)**不写进本脚本**——写进来等于把它们公开——只从构建机
   本地、不入库的 data/_accept/_privacy_terms.txt 读(一行一个, 空行与 #
   开头的行忽略); 这个文件不在时只查通用字样;
④ README_EN.md 的二级标题数量与 README.md 一致(截图一节两边都还没
   加, 属正常);
⑤ NOTICE.md 含关键字样: AGPL-3.0、eBird、IUCN、data-latest、
   「示例库」;
⑥ docs/PRIVACY.md 含数据包更新主机名(release-assets.githubusercontent.com
   或 data-latest)与 birdtrace.pages.dev、github.com。
用法: python tools/verify_public_docs.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
FAILED = {"v": False}

DOCS = (
    "README.md",
    "README_EN.md",
    "NOTICE.md",
    "docs/PRIVACY.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
)

# 通用禁用字样: 与具体机器、账号无关, 可以公开
FORBIDDEN = (
    "C:/Users", "C:\\Users",        # 本机路径前缀
    "D:/tmp", "D:\\tmp",           # 本机路径前缀
    "测试包", "个人包上传",          # 内部流程字样
    "待确认", "拟以", "待补充", "TODO",
)

# 本机专用禁用字样(用户名/代理端口/内部仓库名等): 只存在构建机本地, 不入库
EXTRA_TERMS = PROJ / "data" / "_accept" / "_privacy_terms.txt"


def load_extra_terms() -> list[str] | None:
    """读本机专用字样表; 文件不在返回 None。命中时只报行号, 不回显字样。"""
    if not EXTRA_TERMS.is_file():
        return None
    terms = []
    for line in EXTRA_TERMS.read_text(encoding="utf-8").splitlines():
        w = line.strip()
        if w and not w.startswith("#"):
            terms.append(w)
    return terms

_LINK_RE = re.compile(r"\[[^\]]*\]\(\s*<?([^)<>\s]+)>?\s*\)")


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def read(rel: str) -> str | None:
    p = PROJ / rel
    if not p.is_file():
        return None
    return p.read_text(encoding="utf-8")


def main() -> int:
    texts: dict[str, str] = {}

    # ---- [1] 六份文件都在, 行尾 LF ----
    print("[1] 文件存在与行尾")
    for rel in DOCS:
        txt = read(rel)
        ok = txt is not None
        check(ok, f"{rel} 存在")
        if not ok:
            continue
        texts[rel] = txt
        check("\r" not in txt, f"{rel} 行尾为 LF(不含 CR)")

    # ---- [2] 相对链接指向的文件都存在 ----
    print("[2] 相对链接与图片路径")
    for rel, txt in texts.items():
        base = (PROJ / rel).parent
        bad: list[str] = []
        for m in _LINK_RE.finditer(txt):
            target = m.group(1).strip()
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            target = target.split("#", 1)[0]
            if not target:
                continue          # 纯锚点
            if not (base / target).is_file():
                bad.append(target)
        check(not bad, f"{rel}: 相对链接全部存在"
              + (f" —— 缺: {sorted(set(bad))}" if bad else ""))

    # ---- [3] 禁用字样 ----
    print("[3] 禁用字样")
    extra = load_extra_terms()
    if extra is None:
        print(f"  [SKIP] 本机专用字样表不存在({EXTRA_TERMS.relative_to(PROJ)})"
              "——只查通用字样")
    else:
        print(f"  本机专用字样表: {len(extra)} 项")
    for rel, txt in texts.items():
        hits = [w for w in FORBIDDEN if w in txt]
        # 本机专用字样命中只报它在字样表里的行号, 不回显字样本身
        rows = [i for i, w in enumerate(extra or [], 1) if w in txt]
        check(not hits and not rows, f"{rel}: 无禁用字样"
              + (f" —— 命中: {hits}" if hits else "")
              + (f" —— 本机字样表第 {rows} 行命中" if rows else ""))

    # ---- [4] 中英 README 二级标题数量一致 ----
    print("[4] 中英 README 结构")
    zh = texts.get("README.md", "")
    en = texts.get("README_EN.md", "")
    zh_h2 = len(re.findall(r"(?m)^## ", zh))
    en_h2 = len(re.findall(r"(?m)^## ", en))
    check(zh_h2 > 0 and zh_h2 == en_h2,
          f"README_EN.md 二级标题数量与 README.md 一致"
          f"(中 {zh_h2} / 英 {en_h2})")

    # ---- [5] NOTICE.md 关键字样 ----
    print("[5] NOTICE.md 关键字样")
    notice = texts.get("NOTICE.md", "")
    for kw in ("AGPL-3.0", "eBird", "IUCN", "data-latest", "示例库"):
        check(kw in notice, f"NOTICE.md 含「{kw}」")

    # ---- [6] PRIVACY.md 主机名 ----
    print("[6] PRIVACY.md 主机名")
    privacy = texts.get("docs/PRIVACY.md", "")
    for host in ("birdtrace.pages.dev", "github.com"):
        check(host in privacy, f"PRIVACY.md 含「{host}」")
    check("release-assets.githubusercontent.com" in privacy
          or "data-latest" in privacy,
          "PRIVACY.md 含数据包更新主机"
          "(release-assets.githubusercontent.com 或 data-latest)")

    print()
    print("FAILED" if FAILED["v"] else "ALL PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
