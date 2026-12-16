# -*- coding: utf-8 -*-
"""BT-LIC-001 / BT-LIC-002 验证（不跑真实完整打包，不碰真实 dist）。

  [1] 内部例外清单：格式、note、仅 2 项已拍板资源、精确匹配无通配符
  [2] make_release 公开构建严格策略（fake dist/临时清单路径）：
      缺许可且不在例外 → public=True 失败（SystemExit 且列出缺项）；
      public=False 开发模式容错告警继续；
      组件版本记录写入 licenses/_components.json；
      在例外清单内的已知资源（china_provinces）放行
  [3] NOTICE 披露保持（高德/DataV/凭据残余风险）
  [4] make_release.main 接线检查（调用严格策略的源码位置）
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
sys.path.insert(0, str(PROJ / "packaging"))

FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'PASS' if cond else 'FAIL'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def make_fake_dist(root: Path, licenses=("alpha-1.2.3", "beta-2.0",
                                         "pyinstaller-6.0")):
    lic = root / "licenses"
    for dname in licenses:
        d = lic / dname
        d.mkdir(parents=True, exist_ok=True)
        (d / "LICENSE").write_text("license text", encoding="utf-8")
    (root / "assets" / "map").mkdir(parents=True, exist_ok=True)
    (root / "assets" / "map" / "china_provinces.json").write_text(
        "{}", encoding="utf-8")
    return root


def main() -> int:
    import runtime_manifest as rm
    import make_release as mr

    td = Path(tempfile.mkdtemp(prefix="bt_b6_lic_"))
    try:
        # ---------- [1] 内部例外清单 ----------
        print("[1] 内部例外清单（LIC-001）")
        doc, errs = rm.load_license_exceptions()
        check(not errs, f"清单格式合法({errs})")
        check(doc.get("note") == "internal accepted-risk record; "
              "NOT a license grant", "note 声明内部接受风险非许可授予")
        resources = sorted(e.get("resource") for e in doc["exceptions"])
        check(resources == ["amap:keyless-tiles",
                            "assets/map/china_provinces.json"],
              f"仅 2 项已拍板资源({resources})")
        for e in doc["exceptions"]:
            check(all(e.get(k) for k in ("reason", "decided_by", "decided_at",
                                         "scope")),
                  f"条目字段齐: {e['resource']}")
        check(not any(any(ch in r for ch in "*?[]") for r in resources),
              "精确匹配、无通配符")
        bad = {"note": rm.EXCEPTION_NOTE,
               "exceptions": [{"resource": "assets/*", "reason": "x",
                               "decided_by": "x", "decided_at": "x",
                               "scope": "x"}]}
        check(bool(rm.validate_license_exceptions(bad)), "通配符被拒绝")

        # ---------- [2] 公开构建严格模式 ----------
        print("[2] 公开构建严格策略（fake dist，不跑 PyInstaller）")
        reqs = td / "reqs.txt"
        reqs.write_text("alpha>=1\nbeta\nPyInstaller\n", encoding="utf-8")
        exc = td / "exceptions.json"
        exc_doc = {"note": rm.EXCEPTION_NOTE, "exceptions": [
            {"resource": "amap:keyless-tiles", "reason": "r",
             "decided_by": "d", "decided_at": "2026-12-16", "scope": "s"},
            {"resource": "assets/map/china_provinces.json", "reason": "r",
             "decided_by": "d", "decided_at": "2026-12-16", "scope": "s"}]}
        exc.write_text(json.dumps(exc_doc), encoding="utf-8")
        dist = make_fake_dist(td / "dist_ok")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            res = mr.enforce_build_license_policy(
                dist, True, exceptions_path=exc, requirements_file=reqs)
        check(res["ok"], f"许可齐全 → 公开构建通过({res['missing']})")
        comp = json.loads((dist / "licenses" / "_components.json")
                          .read_text(encoding="utf-8"))
        check(comp["ok"] and {c["name"] for c in comp["components"]}
              == {"alpha", "beta", "PyInstaller"}
              and sorted(c["version"] for c in comp["components"])
              == ["1.2.3", "2.0", "6.0"],
              "组件版本写入 licenses/_components.json")
        check(set(comp["exceptions"]) == {
            "amap:keyless-tiles", "assets/map/china_provinces.json"},
            "已知例外记录在组件清单")

        # 缺许可 → 公开构建失败并列缺项
        dist2 = make_fake_dist(td / "dist_missing", licenses=(
            "alpha-1.2.3", "pyinstaller-6.0"))
        buf2 = io.StringIO()
        raised = None
        try:
            with contextlib.redirect_stdout(buf2):
                mr.enforce_build_license_policy(
                    dist2, True, exceptions_path=exc, requirements_file=reqs)
        except SystemExit as e:
            raised = e
        out2 = buf2.getvalue()
        check(raised is not None and "公开构建失败" in str(raised),
              "缺许可 → public 构建 SystemExit(公开构建失败)")
        check("beta" in out2 and "missing license/exception" in out2,
              f"失败输出列出缺项 beta({out2.strip().splitlines()[:4]})")
        comp2 = json.loads((dist2 / "licenses" / "_components.json")
                           .read_text(encoding="utf-8"))
        check(comp2["ok"] is False and any(
            m.get("component") == "beta" for m in comp2["missing"]),
            "失败后组件清单记录缺项")
        # 开发模式容错
        buf3 = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf3):
                r_dev = mr.enforce_build_license_policy(
                    dist2, False, exceptions_path=exc,
                    requirements_file=reqs)
            check(r_dev["ok"] is False and "个人(开发)构建许可校验未通过"
                  in buf3.getvalue(),
                  "开发/个人构建缺许可仅告警不失败")
        except SystemExit:
            check(False, "开发/个人构建不应失败")
        # 缺 china_provinces 例外 → 失败（新资源必须许可或新拍板）
        exc_no_data = td / "exc_no_data.json"
        exc_no_data.write_text(json.dumps({
            "note": rm.EXCEPTION_NOTE,
            "exceptions": [exc_doc["exceptions"][0]]}), encoding="utf-8")
        buf4 = io.StringIO()
        raised4 = None
        try:
            with contextlib.redirect_stdout(buf4):
                mr.enforce_build_license_policy(
                    dist, True, exceptions_path=exc_no_data,
                    requirements_file=reqs)
        except SystemExit as e:
            raised4 = e
        check(raised4 is not None
              and "china_provinces.json" in buf4.getvalue(),
              " china_provinces 不在例外清单 → 公开构建失败")

        # ---------- [3] NOTICE 披露保持 ----------
        print("[3] NOTICE 披露保持")
        notice = (PROJ / "NOTICE.md").read_text(encoding="utf-8")
        for kw in ("高德开放平台", "DataV", "china_provinces.json",
                   "免 Key", "简单混淆", "不是加密", "公开构建",
                   "internal accepted-risk record; NOT a license grant"):
            check(kw in notice, f"NOTICE 披露含「{kw}」")
        check("风险已消除" not in notice or "不宣称" in notice,
              "NOTICE 未声称授权风险已消除")

        # ---------- [4] make_release 接线 ----------
        print("[4] make_release 严格模式接线")
        src = (PROJ / "packaging" / "make_release.py").read_text(
            encoding="utf-8")
        check("enforce_build_license_policy" in src
              and "公开构建失败" in src,
              "make_release.main 调用公开构建严格许可策略")
        check("extract_sources" not in src and "未找到许可文件, 继续" in src,
              "个人模式/开发模式收集容错保留")
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print()
    print("FAILED" if FAILED["v"] else "ALL PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
