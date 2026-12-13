# -*- coding: utf-8 -*-
"""说明书四份副本一致性验证(2026-12-13, WP-KEYS 后补):

纯文本检查, 不导入 Qt、不开窗口、不写任何文件, 只用标准库:
① 使用说明.txt == 文件头 + 使用指南.txt(文件头从文件现状定位: 以
   「鸟迹 BirdTrace · 使用说明」开头, 到「鸟迹 BirdTrace · 使用指南」
   标题行之前为止, 不写死行数; 文件头里不允许出现「## 」章节行);
② help_guide.txt 的每个「## 」章节标题(剥掉序号)都按顺序出现在
   使用指南.txt 里(允许使用指南多章——帮助对话框会自己追加快捷键节,
   尾章序号因此天然不同);
③ 章节序号连续: 「## 一、…」起逐章 +1, 不跳号不重号;
④ 「见第X节」的 X 必须落在该文件实际章节数之内;
⑤ 新章「申请高德 Key 与 Cloudflare 凭据」存在且正文齐全; --library
   换库说明在「安装与启动」或「数据与备份」章; 全文不再出现
   「可换位置」「可以在 设置 → 照片库 里换位置」;
⑥ 英文版章节数与 help_guide.txt 相同, 「Apply for …」章正文齐全,
   含 --library, 不再出现 “change it in Settings → Library”;
⑦ 中文各份不出现「低置信」「置信度」。
用法: python tools/verify_guide.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
FAILED = {"v": False}

CN_DIG = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
          "六": 6, "七": 7, "八": 8, "九": 9}
CN_DIG_REV = {v: k for k, v in CN_DIG.items()}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def cn_to_int(s):
    """中文数字(一~九十九)→int, 解析不了返回 None。"""
    if not s:
        return None
    if s == "十":
        return 10
    if "十" in s:
        hi, _, lo = s.partition("十")
        if (hi and hi not in CN_DIG) or (lo and lo not in CN_DIG):
            return None
        return (CN_DIG.get(hi, 1) if hi else 1) * 10 \
            + (CN_DIG.get(lo, 0) if lo else 0)
    return CN_DIG.get(s) if len(s) == 1 else None


def cn_str(n):
    """1~99 → 中文数字(与说明书「十一/十六」同风格)。"""
    hi, lo = divmod(n, 10)
    if n < 10:
        return CN_DIG_REV[n]
    s = (CN_DIG_REV[hi] if hi > 1 else "") + "十"
    return s + (CN_DIG_REV[lo] if lo else "")


def load(p: Path) -> str:
    raw = p.read_bytes()
    txt = raw.decode("utf-8")
    check(txt.count("\n") == txt.count("\r\n"),
          f"{p.name}: 行尾全为 CRLF(无孤立 LF)")
    return txt


def chapters(txt: str):
    """按行首「## 」切章, 返回 [(标题, 正文)]。"""
    out, cur, body = [], None, []
    for line in txt.split("\r\n"):
        if line.startswith("## "):
            if cur is not None:
                out.append((cur, "\n".join(body)))
            cur, body = line[3:].strip(), []
        elif cur is not None:
            body.append(line)
    if cur is not None:
        out.append((cur, "\n".join(body)))
    return out


def title_num(title: str):
    """「一、标题」→ 1; 解析不了返回 None。"""
    return cn_to_int(title.split("、", 1)[0]) if "、" in title else None


def title_body(title: str) -> str:
    """去掉「一、」序号前缀的标题正文, 用于跨副本比对。

    序号单独在 [3] 校验: help_guide 没有「快捷键一览」章(帮助对话框
    自己追加), 尾章序号与使用指南天然不同, 比对标题时必须剥掉序号。"""
    return title.split("、", 1)[1].strip() if "、" in title else title


def main() -> int:
    guide = load(PROJ / "packaging" / "使用指南.txt")
    usage = load(PROJ / "packaging" / "使用说明.txt")
    helpzh = load(PROJ / "assets" / "data" / "help_guide.txt")
    en = load(PROJ / "assets" / "data" / "help_guide_en.txt")

    # ---- [1] 使用说明 == 文件头 + 使用指南 ----
    print("[1] 使用说明 == 文件头 + 使用指南")
    mark = "鸟迹 BirdTrace · 使用指南"
    i = usage.find(mark)
    ok_head = (usage.startswith("鸟迹 BirdTrace · 使用说明")
               and i > 0 and usage[i - 1] == "\n"
               and usage.count(mark) == 1)
    check(ok_head, "使用说明以「…使用说明」开头, 恰有一个指南标题行且在行首")
    header = usage[:i] if ok_head else None
    check(header is not None and usage == header + guide,
          "使用说明.txt == 文件头 + 使用指南.txt(文件头按现状定位, 不写死行数)")
    check(header is not None
          and not any(ln.startswith("## ") for ln in header.split("\r\n")),
          "文件头在第一个「## 」章节行之前(头里无章节行)")

    # ---- [2] help_guide 章节标题 ⊆ 使用指南(顺序一致, 剥掉序号比对) ----
    print("[2] help_guide 章节标题 ⊆ 使用指南")
    g_chs = chapters(guide)
    h_chs = chapters(helpzh)
    g_bodies = [title_body(t) for t, _ in g_chs]
    h_bodies = [title_body(t) for t, _ in h_chs]
    it = iter(g_bodies)
    missing = [t for t in h_bodies if not any(t == g for g in it)]
    check(not missing,
          f"help_guide 的 {len(h_bodies)} 个章节标题(不含序号)"
          "按顺序都在使用指南里"
          + (f"(缺: {missing})" if missing else ""))

    # ---- [3] 章节序号连续 ----
    print("[3] 章节序号连续")
    for name, chs in (("使用指南", g_chs), ("help_guide", h_chs)):
        nums, bad = [], None
        for t, _ in chs:
            n = title_num(t)
            if n is None:
                bad = t
                break
            nums.append(n)
        cont = (bad is None and bool(nums) and nums[0] == 1
                and all(b - a == 1 for a, b in zip(nums, nums[1:])))
        base = (f"{name}: 章节序号 一..{cn_str(nums[-1])} 连续, 无跳号重号"
                if nums else f"{name}: 未解析到任何章节序号")
        check(cont, base + ("" if cont else f"(坏: {bad or nums})"))

    # ---- [4] 「见第X节」引用有效 ----
    print("[4] 「见第X节」引用")
    bad_refs = []
    for name, chs, txt in (("使用指南", g_chs, guide),
                           ("help_guide", h_chs, helpzh)):
        total = len(chs)
        for r in set(re.findall(r"见第([一二三四五六七八九十]+)节", txt)):
            n = cn_to_int(r)
            if n is None or not (1 <= n <= total):
                bad_refs.append(f"{name}:见第{r}节")
    check(not bad_refs,
          "所有「见第X节」都指向存在的章节"
          + (f"(坏: {sorted(bad_refs)})" if bad_refs else ""))

    # ---- [5] 「申请」章与 --library 换库说明 ----
    print("[5] 「申请」章与 --library 换库说明")
    for name, chs in (("使用指南", g_chs), ("help_guide", h_chs)):
        newc = [(t, b) for t, b in chs if "申请" in t]
        ok5 = (len(newc) == 1
               and all(k in newc[0][1] for k in
                       ("高德", "Cloudflare", "Account ID",
                        "API Token", "检查连接")))
        check(ok5, f"{name}: 标题含「申请」的章唯一且正文齐全"
              "(高德/Cloudflare/Account ID/API Token/检查连接)")
    for name, chs in (("使用指南", g_chs), ("help_guide", h_chs)):
        b1 = [b for t, b in chs if t.startswith("一、")]
        b12 = [b for t, b in chs if "数据与备份" in t]
        ok5b = (bool(b1) and "--library" in b1[0]) \
            or (bool(b12) and "--library" in b12[0])
        check(ok5b, f"{name}: --library 换库说明在「安装与启动」"
              "或「数据与备份」章")
    for name, txt in (("使用说明", usage), ("使用指南", guide),
                      ("help_guide", helpzh)):
        check("可换位置" not in txt
              and "可以在 设置 → 照片库 里换位置" not in txt,
              f"{name}: 不再有「可换位置 / 可以在 设置 → 照片库 里换位置」")

    # ---- [6] 英文版 ----
    print("[6] 英文版")
    en_chs = chapters(en)
    check(len(en_chs) == len(h_chs),
          f"英文章节数({len(en_chs)}) == 中文 help_guide({len(h_chs)})")
    acs = [(t, b) for t, b in en_chs
           if t.startswith("Apply for") and "Amap" in t and "Cloudflare" in t]
    ok6 = (len(acs) == 1
           and all(k in acs[0][1] for k in
                   ("Account ID", "API Token", "Check connection")))
    check(ok6, "英文「Apply for … Amap … Cloudflare」章唯一且正文齐全"
          "(Account ID/API Token/Check connection)")
    check("--library" in en, "英文版含 --library")
    check("change it in Settings → Library" not in en,
          "英文版不再出现 “change it in Settings → Library”")

    # ---- [7] 禁用词 ----
    print("[7] 禁用词")
    for name, txt in (("使用说明", usage), ("使用指南", guide),
                      ("help_guide", helpzh)):
        check("低置信" not in txt and "置信度" not in txt,
              f"{name}: 不出现「低置信」「置信度」")

    print()
    print("FAILED" if FAILED["v"] else "ALL PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
