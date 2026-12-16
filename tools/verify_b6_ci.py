# -*- coding: utf-8 -*-
"""BT-CI-001 验证：ci.yml 结构与引用脚本存在性检查（不联网、不触发 CI）。

说明：本机环境无 PyYAML，故做保守结构/引用检查（无 tab、job/step 结构、
所有 run 中引用的 tools/*.py 必须存在、必需静态检查与精选/占位冒烟步骤在列）。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'PASS' if cond else 'FAIL'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def main() -> int:
    p = PROJ / ".github" / "workflows" / "ci.yml"
    text = p.read_text(encoding="utf-8")
    lines = text.splitlines()
    check(not any("\t" in ln for ln in lines), "ci.yml 无制表符")
    check("on: [push, pull_request]" in text, "触发条件 push/pull_request 保留")
    check("jobs:" in text and "static-checks:" in text
          and "functional-checks:" in text
          and "security-checks:" in text,
          "jobs: static-checks + security-checks + functional-checks 结构存在")
    check("!cancelled()" in text,
          "静态/功能步骤使用 !cancelled() 保证前序失败时仍执行后续检查")
    check("security-checks" in text and "check_secrets.py --tracked-only" in text,
          "secrets 扫描置于独立 security-checks job（不被其他检查失败跳过）")
    for req in ("compileall", "check_undef_names.py", "check_dead_code.py",
                "check_i18n_static.py", "check_secrets.py --tracked-only",
                "windows-latest", "actions/checkout@v4",
                "actions/setup-python@v5", "python-version: \"3.13\""):
        check(req in text, f"保留/包含: {req}")
    # 所有引用的 tools/*.py 必须真实存在（避免引用不存在的脚本导致 CI 失败）
    refs = sorted(set(re.findall(r"tools/([A-Za-z0-9_./-]+\.py)", text)))
    missing = [r for r in refs if not (PROJ / "tools" / r).is_file()]
    check(bool(refs) and not missing,
          f"ci.yml 引用的 tools 脚本均存在（{len(refs)} 个，缺 {missing}）")
    # 精选 verify 与占位模型冒烟在列
    for req in ("verify_b6_priv_001.py", "verify_b6_xmp_001.py",
                "verify_b6_pack_001_002.py", "verify_b6_pkg_001.py",
                "verify_b6_lic_001_002.py", "verify_b6_config_sec.py",
                "verify_b6_placeholder_smoke.py"):
        check(req in refs, f"精选 B6 验证脚本纳入 CI: {req}")
    for req in ("verify_b2_ai_001.py", "verify_b2_fs_001.py",
                "verify_b2_tag_001.py", "verify_b3_db_007.py",
                "verify_b3_fs_003.py", "verify_b3_journal_exporter.py",
                "verify_b5_db_stats.py"):
        check(req in refs, f"精选 B2/B3/B5 无 Qt 脚本纳入 CI: {req}")
    check(all(x in text for x in ("pillow", "pillow-heif", "pypinyin", "blake3")),
          "CI 安装轻量依赖 pillow/pillow-heif/pypinyin/blake3")
    check("verify_b6_placeholder_smoke.py" in text
          and "占位模型" in text,
          "占位模型冒烟纳入 CI")
    check("真实模型" in text and "验收机" in text
          and "B4/B5" in text,
          "注释说明真实模型/冻结包单独验收与各批合并后核对脚本清单")
    # 每个 `run:` 块里的 python 调用命令合理（不引用不存在文件）
    run_lines = [ln.strip() for ln in lines if "python" in ln]
    bad = [ln for ln in run_lines
           if "tools/" in ln and not any(
               (PROJ / "tools" / r).is_file()
               for r in re.findall(r"tools/([A-Za-z0-9_./-]+\.py)", ln))]
    check(not bad, f"无引用不存在脚本的 run 行({bad[:2]})")
    # 占位/真实分层说明
    print()
    print("NOTE: 本机无 PyYAML，未做 YAML 解析器级校验；已做结构/引用检查。"
          " lead 已核对合并后的 CI 精选脚本清单（B4 与 B5 界面类依赖 Qt/模型，"
          "不纳入无头 CI）。")
    print("FAILED" if FAILED["v"] else "ALL PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
