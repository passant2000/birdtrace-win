# -*- coding: utf-8 -*-
"""随包第三方许可文本收集验证(2026-12-14, 纯标准库, 无 Qt, 无构建):

  [1] 导入 make_release 不触发构建(main 仅 __main__ 执行), 收集函数可导入
  [2] 真实 venv site_packages: requirements.txt 依赖 + PyInstaller 被收集,
      numpy / rawpy / PyInstaller 三个必须都在, 依赖子目录 >= 8
  [3] 目录结构: licenses/<发行版名小写>-<版本>/ 保持 dist-info 相对结构
      (rawpy 子目录含 LICENSE.LibRaw; numpy 子目录 licenses/LICENSE.txt);
      每个发行版目录至少 1 个许可文件
  [4] 容错: 不存在的 site_packages 路径 → 返回 [] 不抛异常;
      requirements 里的未知依赖名 → 打印提示跳过, 不抛异常
  [5] 幂等: 同一 out_dir 重复调用, 结果一致、目录数不变

全程只在临时目录写文件, 不碰真实 dist 与照片库。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_release_licenses.py
"""
from __future__ import annotations

import hashlib
import shutil
import sys
import sysconfig
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
sys.path.insert(0, str(PROJ / "packaging"))

OK = {"n": 0}
FAILED = {"v": False}


def check(cond, msg):
    print(f"[{'PASS' if cond else 'FAIL'}] {msg}", flush=True)
    OK["n"] += bool(cond)
    FAILED["v"] |= not cond


def count_dirs(out: Path) -> int:
    return sum(1 for p in out.iterdir() if p.is_dir()) if out.is_dir() else 0


def main() -> int:
    # ---- [1] 导入不触发构建 ----
    print("[1] 导入 make_release")
    import make_release as mr
    check(callable(mr.collect_dependency_licenses),
          "collect_dependency_licenses 可导入(导入过程无构建副作用)")

    site = Path(sysconfig.get_paths()["purelib"])
    with tempfile.TemporaryDirectory(prefix="bt_lic_") as td:
        out = Path(td) / "licenses"

        # ---- [2] 真实 site_packages: 依赖被收集 ----
        print("[2] 真实 site_packages 收集")
        got = mr.collect_dependency_licenses(site, out)
        lower = [n.lower() for n in got]
        for must in ("numpy", "rawpy", "pyinstaller"):
            check(must in lower, f"{must} 被收集到")
        check(len(got) >= 8, f"依赖子目录 >= 8(实际收集 {len(got)} 个)")
        check("onnxruntime-directml" in [n.lower() for n in
              mr.dependency_names()],
              "requirements 里的 onnxruntime-directml 在依赖清单中"
              "(本机无许可文件时只打印跳过, 不失败)")

        # ---- [3] 目录结构与相对结构 ----
        print("[3] 目录结构")
        bad_names = [p.name for p in out.iterdir() if p.is_dir()
                     and "-" not in p.name]
        check(not bad_names, f"子目录名均为 <名小写>-<版本>({bad_names[:3]})")
        empty = [p.name for p in out.iterdir() if p.is_dir()
                 and not any(p.rglob("*"))]
        check(not empty, f"每个发行版目录非空({empty[:3]})")
        libraw = list(out.glob("rawpy-*/**/LICENSE.LibRaw"))
        check(bool(libraw), f"rawpy 子目录含 LICENSE.LibRaw({libraw[:1]})")
        np_lic = list(out.glob("numpy-*/licenses/LICENSE.txt"))
        check(bool(np_lic), f"numpy 保持 dist-info 相对结构({np_lic[:1]})")

        # ---- [4] 容错 ----
        print("[4] 容错")
        empty_out = Path(td) / "out_empty"
        empty_out.mkdir()
        try:
            got2 = mr.collect_dependency_licenses(Path(td) / "no_such_sp",
                                                  empty_out)
            check(got2 == [], "不存在的 site_packages → 返回 [] 不抛异常")
        except Exception as e:
            check(False, f"不存在的 site_packages 抛了异常: {e!r}")
        saved_reqs = mr.REQS_FILE
        try:
            fake_reqs = Path(td) / "requirements.txt"
            fake_reqs.write_text(
                "numpy>=1.0\nrawpy\nPyInstaller\nnot-a-real-package-xyz\n",
                encoding="utf-8")
            mr.REQS_FILE = fake_reqs
            out2 = Path(td) / "out_fake"
            out2.mkdir()
            try:
                got3 = mr.collect_dependency_licenses(site, out2)
                l3 = [n.lower() for n in got3]
                check({"numpy", "rawpy", "pyinstaller"} <= set(l3)
                      and "not-a-real-package-xyz" not in l3,
                      "未知依赖名被跳过, 其余照常收集")
            except Exception as e:
                check(False, f"未知依赖名导致异常: {e!r}")
        finally:
            mr.REQS_FILE = saved_reqs

        # ---- [5] 幂等 ----
        print("[5] 幂等")
        n_dirs_before = count_dirs(out)
        got_again = mr.collect_dependency_licenses(site, out)
        check([n.lower() for n in got_again] == lower,
              "重复调用返回列表一致")
        check(count_dirs(out) == n_dirs_before,
              f"重复调用目录数不变({n_dirs_before})")

        # ---- [6] LIC-001 内部例外清单 ----
        print("[6] 内部例外清单机制(LIC-001)")
        sys.path.insert(0, str(PROJ / "packaging"))
        import runtime_manifest as rm
        exc_doc, exc_errs = rm.load_license_exceptions()
        check(not exc_errs, f"packaging/license_exceptions.json 合法({exc_errs})")
        check(exc_doc.get("note") == rm.EXCEPTION_NOTE,
              "note 明确为 internal accepted-risk record; NOT a license grant")
        _resources = {e.get("resource") for e in exc_doc.get("exceptions") or []}
        check(_resources == {"amap:keyless-tiles",
                             "assets/map/china_provinces.json"},
              f"仅收录 2 项已拍板资源({sorted(_resources)})")
        check(not any(any(ch in str(e.get("resource") or "") for ch in "*?[]")
                      for e in exc_doc.get("exceptions") or []),
              "例外资源精确匹配，无通配符")
        # 例外不自动扩展：野生 * 通配符/缺字段应被 validator 拒绝
        bad_doc = {"note": rm.EXCEPTION_NOTE, "exceptions": [
            {"resource": "assets/*", "reason": "x", "decided_by": "x",
             "decided_at": "x", "scope": "x"}]}
        check(bool(rm.validate_license_exceptions(bad_doc)),
              "通配符例外被拒绝")

        # ---- [7] LIC-002 严格组件核对（临时 fake dist / 清单路径） ----
        print("[7] 严格许可组件核对(LIC-002 fake dist)")
        fake = Path(td) / "fake_dist"
        fake_lic = fake / "licenses"
        for dname, fname in (("alpha-1.2.3", "LICENSE"),
                             ("beta-2.0", "LICENSE.txt"),
                             ("pyinstaller-6.0", "COPYING.txt")):
            (fake_lic / dname).mkdir(parents=True, exist_ok=True)
            (fake_lic / dname / fname).write_text("license text",
                                                  encoding="utf-8")
        (fake / "assets" / "map").mkdir(parents=True, exist_ok=True)
        (fake / "assets" / "map" / "china_provinces.json").write_text(
            "{}", encoding="utf-8")
        fake_reqs = Path(td) / "fake_requirements.txt"
        fake_reqs.write_text("alpha>=1\nbeta\nPyInstaller\n",
                             encoding="utf-8")
        fake_exc = Path(td) / "fake_exceptions.json"
        import json as _json
        okay_exc = {"note": rm.EXCEPTION_NOTE, "exceptions": [
            {"resource": "amap:keyless-tiles", "reason": "r",
             "decided_by": "d", "decided_at": "2026-12-16", "scope": "s"},
            {"resource": "assets/map/china_provinces.json", "reason": "r",
             "decided_by": "d", "decided_at": "2026-12-16", "scope": "s"}]}
        fake_exc.write_text(_json.dumps(okay_exc), encoding="utf-8")
        r_ok = rm.verify_dist_license_components(
            fake, exceptions_path=fake_exc, requirements_file=fake_reqs)
        check(r_ok["ok"], f"fake dist 许可齐全 → ok({r_ok['missing']})")
        check(len(r_ok["components"]) == 3
              and {c["name"] for c in r_ok["components"]}
              == {"alpha", "beta", "PyInstaller"},
              f"组件清单/版本记录({[c.get('version') for c in r_ok['components']]})")
        check(set(r_ok["exceptions"]) == {
            "amap:keyless-tiles", "assets/map/china_provinces.json"},
            f"例外项被记录({r_ok['exceptions']})")
        # 缺一个依赖许可 → 失败并列出缺项
        shutil.rmtree(fake_lic / "beta-2.0")
        r_bad = rm.verify_dist_license_components(
            fake, exceptions_path=fake_exc, requirements_file=fake_reqs)
        check(not r_bad["ok"] and any(
            m.get("component") == "beta" for m in r_bad["missing"]),
            f"缺 beta 许可 → 失败并列出缺项({r_bad['missing']})")
        # 数据文件不在例外清单 → 失败
        (fake_lic / "beta-2.0").mkdir()
        (fake_lic / "beta-2.0" / "LICENSE").write_text("x", encoding="utf-8")
        no_data_exc = {"note": rm.EXCEPTION_NOTE, "exceptions": [
            okay_exc["exceptions"][0]]}
        fake_exc2 = Path(td) / "fake_exceptions2.json"
        fake_exc2.write_text(_json.dumps(no_data_exc), encoding="utf-8")
        r_bad2 = rm.verify_dist_license_components(
            fake, exceptions_path=fake_exc2, requirements_file=fake_reqs)
        check(not r_bad2["ok"] and any(
            m.get("component") == "assets/map/china_provinces.json"
            for m in r_bad2["missing"]),
            f"china_provinces 无例外 → 失败并列缺项({r_bad2['missing']})")
        # 例外清单允许精确 pip 组件（机制；生产清单不含此类条目）
        exc3 = {"note": rm.EXCEPTION_NOTE, "exceptions": [
            *okay_exc["exceptions"],
            {"resource": "pip:gamma", "reason": "r", "decided_by": "d",
             "decided_at": "2026-12-16", "scope": "s"}]}
        fake_exc3 = Path(td) / "fake_exceptions3.json"
        fake_exc3.write_text(_json.dumps(exc3), encoding="utf-8")
        fake_reqs3 = Path(td) / "fake_requirements3.txt"
        fake_reqs3.write_text("alpha\nbeta\nPyInstaller\ngamma\n",
                              encoding="utf-8")
        r_exc = rm.verify_dist_license_components(
            fake, exceptions_path=fake_exc3, requirements_file=fake_reqs3)
        check(r_exc["ok"] and "pip:gamma" in r_exc["exceptions"],
              f"精确例外条目允许且记录({r_exc.get('exceptions')})")

        # ---- [8] 真实依赖收集 + 严格核对（临时 dist 结构） ----
        print("[8] 真实依赖严格核对")
        (Path(td) / "assets" / "map").mkdir(parents=True, exist_ok=True)
        (Path(td) / "assets" / "map" / "china_provinces.json").write_text(
            "{}", encoding="utf-8")
        r_real = rm.verify_dist_license_components(
            Path(td), exceptions_path=rm.LICENSE_EXCEPTIONS,
            requirements_file=mr.REQS_FILE)
        check(r_real["ok"],
              f"真实收集的 licenses/ + 例外清单通过严格核对"
              f"({r_real['missing'][:4]} errs={r_real['errors'][:2]})")

        # ---- [9] TOPIQ 模型署名门禁 ----
        # 注: 脚本原有小节已编号到 [8], 新增节顺延为 [9]。
        print("[9] TOPIQ 模型署名门禁(CC BY-NC-SA 4.0)")
        lic_cc = PROJ / "packaging" / "licenses" / "CC-BY-NC-SA-4.0.txt"
        lic_sha = (hashlib.sha256(lic_cc.read_bytes()).hexdigest()
                   if lic_cc.is_file() else "")
        check(lic_cc.is_file()
              and lic_sha == getattr(mr, "CC_BY_NC_SA_4_0_SHA256", None),
              f"packaging/licenses/CC-BY-NC-SA-4.0.txt 存在且 SHA-256 "
              f"与 make_release 常量一致({lic_sha[:12]}…)")
        notice_txt = (PROJ / "NOTICE.md").read_text(encoding="utf-8")
        check("TOPIQ" in notice_txt and "CC BY-NC-SA" in notice_txt,
              "仓库 NOTICE.md 含 TOPIQ 与 CC BY-NC-SA 声明")
        about_src = (PROJ / "app" / "ui" / "about_page.py").read_text(
            encoding="utf-8")
        check("TOPIQ" in about_src, "about_page.py 含 TOPIQ 署名")
        gate = getattr(mr, "verify_model_attributions", None)
        check(callable(gate),
              "make_release.verify_model_attributions 可导入且 callable")
        if callable(gate):
            # a) onnx 占位文件在包内但无声明 → RuntimeError
            d_a = Path(td) / "topiq_a"
            (d_a / "assets" / "models").mkdir(parents=True)
            (d_a / "assets" / "models" /
             "AestheticTOPIQ_fp16.onnx").write_bytes(b"onnx")
            try:
                gate(d_a)
                err_a = ""
            except RuntimeError as e:
                err_a = str(e)
            check(bool(err_a) and "CC-BY-NC-SA-4.0.txt" in err_a
                  and "NOTICE.md" in err_a,
                  f"门禁自测 a: 有 onnx 无声明 → RuntimeError"
                  f"({err_a[:60] or '未抛'})")
            # b) onnx + 真实许可全文 + 合格声明 → 不抛
            d_b = Path(td) / "topiq_b"
            (d_b / "assets" / "models").mkdir(parents=True)
            (d_b / "assets" / "models" /
             "AestheticTOPIQ_fp16.onnx").write_bytes(b"onnx")
            (d_b / "licenses").mkdir()
            if lic_cc.is_file():
                shutil.copy2(lic_cc, d_b / "licenses" / "CC-BY-NC-SA-4.0.txt")
            (d_b / "NOTICE.md").write_text(
                "### TOPIQ\n- 许可：CC BY-NC-SA 4.0\n", encoding="utf-8")
            err_b = ""
            try:
                gate(d_b)
            except Exception as e:  # noqa: BLE001
                err_b = repr(e)
            check(not err_b, "门禁自测 b: 有 onnx + 真实许可全文 + 合格声明 → 不抛"
                  + (f"({err_b})" if err_b else ""))
            # d) 内容错误但 >1000 字节的假许可文件 → 必须失败(SHA 把关)
            d_d = Path(td) / "topiq_d"
            (d_d / "assets" / "models").mkdir(parents=True)
            (d_d / "assets" / "models" /
             "AestheticTOPIQ_fp16.onnx").write_bytes(b"onnx")
            (d_d / "licenses").mkdir()
            (d_d / "licenses" / "CC-BY-NC-SA-4.0.txt").write_bytes(
                b"not the official license text\n" * 100)
            (d_d / "NOTICE.md").write_text(
                "### TOPIQ\n- 许可：CC BY-NC-SA 4.0\n", encoding="utf-8")
            err_d = ""
            try:
                gate(d_d)
            except RuntimeError as e:
                err_d = str(e)
            check(bool(err_d) and "SHA-256" in err_d,
                  "门禁自测 d: 假许可文件(>1000 字节但 SHA 不符) → 失败"
                  + (f"({err_d[:60]})" if err_d else "(未抛)"))
            # c) 无 onnx → 跳过不抛
            d_c = Path(td) / "topiq_c"
            (d_c / "assets" / "models").mkdir(parents=True)
            err_c = ""
            try:
                gate(d_c)
            except Exception as e:  # noqa: BLE001
                err_c = repr(e)
            check(not err_c, "门禁自测 c: 无 onnx → 跳过不抛"
                  + (f"({err_c})" if err_c else ""))

    if FAILED["v"]:
        print("FAILED")
        return 1
    print(f"===== PASS={OK['n']} =====")
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
