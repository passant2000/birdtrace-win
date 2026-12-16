# -*- coding: utf-8 -*-
"""BT-PKG-001 + BT-PKG-VERIFY-001 验证。

  [1] main.py 缺模型检查：必需模型/检测模型缺失识别、可选模型降级不阻断、
      缺模型返回退出码 2 并调用可见对话框（PySide6 可用时验证 QMessageBox
      标题/正文中英双语/缺失清单/修复方法）；源码不再裸 sys.exit 文本
  [2] packaging/birdtrace.spec 语法/公开版凭据排除/console=False 兼容
  [3] 完整运行时资源清单（packaging/runtime_resources.json）：
      - 占位模型模式 vs 真实模型模式区分（占位标记/最小真实大小）
      - 缺文件/多文件/缺许可文本/许可目录不足/缺关键 glob 均失败
      - make_release.COPY_FILES 全部纳入清单；assert_pkg_100 已接入
全部临时目录运行，不跑打包、不碰真实 dist/模型。
"""
from __future__ import annotations

import importlib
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


def build_fake_dist(root: Path, man: dict, *, marker=True, min_override=None,
                    skip: set | None = None, extra: list | None = None,
                    small_models=True):
    skip = skip or set()
    all_files = []
    for g in ("data", "help", "maps", "brand", "templates", "docs",
              "root_files"):
        all_files.extend(man.get(g) or [])
    for ent in man.get("models") or []:
        all_files.append(ent["path"])
    for rel in all_files:
        if rel in skip:
            continue
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if rel in {e["path"] for e in man.get("models") or []}:
            if marker:
                p.write_bytes(b"placeholder-model")
            else:
                size = 1 if small_models else int(
                    next(e["min_real_bytes"] for e in man["models"]
                         if e["path"] == rel))
                p.write_bytes(b"R" * size)
        else:
            p.write_text("x", encoding="utf-8")
    if marker:
        mp = root / "assets" / "models" / "_placeholder_models.json"
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text('{"placeholder": true}', encoding="utf-8")
    lic = man.get("licenses") or {}
    for rel in lic.get("required_files") or []:
        if rel in skip:
            continue
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("lic", encoding="utf-8")
    for i in range(int(lic.get("min_dependency_dirs") or 0)):
        d = root / "licenses" / f"dep{i}-1.0"
        d.mkdir(parents=True, exist_ok=True)
        (d / "LICENSE").write_text("lic", encoding="utf-8")
    (root / "licenses" / "rawpy-0.27.1").mkdir(parents=True, exist_ok=True)
    (root / "licenses" / "rawpy-0.27.1" / "LICENSE.LibRaw").write_text(
        "lgpl", encoding="utf-8")
    (root / "licenses" / "numpy-2.5.4" / "licenses").mkdir(
        parents=True, exist_ok=True)
    (root / "licenses" / "numpy-2.5.4" / "licenses" / "LICENSE.txt").write_text(
        "bsd", encoding="utf-8")
    for rel in extra or []:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("extra", encoding="utf-8")
    return root


def main() -> int:
    td = Path(tempfile.mkdtemp(prefix="bt_b6_pkg_"))
    try:
        # ---------- [1] main.py 缺模型处理 ----------
        print("[1] main.py 缺模型可读对话框/退出码/降级策略")
        import app.main as m

        assets = td / "assets"
        (assets / "models").mkdir(parents=True)
        rec = assets / "models" / "BirdTraceRecognitionModel.onnx"
        det = assets / "models" / "BirdTraceBirdDetector_YOLO11lSeg.onnx"
        rec.write_bytes(b"fake-rec")
        det.write_bytes(b"fake-det")
        check(m.missing_model_assets(assets) == [], "齐全时无缺失必需模型")
        opt = m.missing_optional_models(assets)
        check(set(opt) == {"models/AestheticTOPIQ_fp16.onnx",
                           "models/cub200_keypoint.onnx"},
              f"可选模型缺失仅列入降级提示({opt})")
        check(m.handle_missing_models(assets, show_fn=lambda *a: None) == 0,
              "齐全时 handle_missing_models 返回 0 不弹框")
        rec.unlink()
        miss = m.missing_model_assets(assets)
        check("models/BirdTraceRecognitionModel.onnx" in miss,
              f"缺主模型被识别({miss})")
        shown = []

        def fake_show(missing, a):
            shown.append((missing, a))
        rc = m.handle_missing_models(assets, show_fn=fake_show)
        check(rc == 2 and shown and shown[0][0] == miss
              and Path(shown[0][1]) == assets,
              f"缺模型 → 调用可见对话框并返回退出码 2(rc={rc})")
        # 只缺检测模型（主模型在）也阻断
        rec.write_bytes(b"fake-rec")
        det.unlink()
        miss2 = m.missing_model_assets(assets)
        check(len(miss2) == 1 and "BirdTraceBirdDetector" in miss2[0],
              f"检测模型全缺被识别({miss2})")
        (assets / "models" / "BirdTraceBirdDetector_FP32.onnx").write_bytes(
            b"fallback")
        check(m.missing_model_assets(assets) == [],
              "保留 FP32 检测回退模型 → 视为可用（旧包兼容）")
        title, body = m.missing_model_dialog_text(
            ["models/BirdTraceRecognitionModel.onnx"], assets)
        check("缺少模型资产" in title and "Missing model assets" in title,
              "对话框标题中英")
        check("models/BirdTraceRecognitionModel.onnx" in body
              and "修复方法" in body and "Fix:" in body
              and "assets/" in body and "extract_assets.py" in body
              and str(assets) in body,
              "对话框正文含缺失资产清单/如何修复/资产目录（中英）")
        # Qt 真实对话框构造 + 中英正文（PySide6 可用时；拦截 exec 不阻塞）
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox
            app = QApplication.instance() or QApplication(sys.argv[:1])
            caught = {}

            def _fake_exec(self):
                caught["title"] = self.windowTitle()
                caught["text"] = self.text()
                caught["info"] = self.informativeText()
                caught["icon"] = self.icon()
                return int(QMessageBox.StandardButton.Ok)
            orig_exec = QMessageBox.exec
            QMessageBox.exec = _fake_exec
            try:
                m.show_missing_model_dialog(
                    ["models/BirdTraceRecognitionModel.onnx"], assets)
            finally:
                QMessageBox.exec = orig_exec
            check("缺少模型资产" in caught.get("title", "")
                  and "Missing model assets" in caught.get("title", "")
                  and "BirdTraceRecognitionModel.onnx"
                  in caught.get("info", "")
                  and "Fix:" in caught.get("info", ""),
                  "Qt QMessageBox 可读错误对话框（标题/正文）")
        except Exception as exc:  # noqa: BLE001
            print(f"  [SKIP] PySide6 对话框未验证: {exc}")
        # 源码顺序：不再裸 sys.exit(文本)，模型检查在 QApplication 之前
        src = (PROJ / "app" / "main.py").read_text(encoding="utf-8")
        check('sys.exit(t("缺少模型资产' not in src
              and "handle_missing_models(assets)" in src
              and src.index("handle_missing_models(assets)")
              < src.index("app = QApplication(sys.argv)"),
              "main.py 不再静默文本退出；模型检查仍在主 QApplication 之前")

        # ---------- [2] birdtrace.spec 兼容 ----------
        print("[2] packaging/birdtrace.spec 兼容")
        spec_txt = (PROJ / "packaging" / "birdtrace.spec").read_text(
            encoding="utf-8")
        try:
            compile(spec_txt, "birdtrace.spec", "exec")
            check(True, "birdtrace.spec Python 语法可编译")
        except SyntaxError as exc:
            check(False, f"birdtrace.spec 语法错误: {exc}")
        check("console=False" in spec_txt, "spec 保持 GUI 模式 console=False")
        check("BT_PUBLIC_BUILD" in spec_txt
              and "credentials_local" in spec_txt
              and "credentials_map_local" in spec_txt,
              "spec 公开版凭据排除逻辑保留")

        # ---------- [3] 运行时资源清单 ----------
        print("[3] 完整运行时资源清单 + 占位/真实模型区分")
        import runtime_manifest as rm
        import make_release as mr
        man = rm.load_runtime_manifest()
        # 所有 COPY_FILES 纳入清单
        all_manifest_paths = set()
        for g in ("data", "help", "maps", "brand", "templates", "docs",
                  "root_files"):
            all_manifest_paths |= set(man.get(g) or [])
        all_manifest_paths |= {e["path"] for e in man.get("models") or []}
        missing_copy = [rel for rel in mr.COPY_FILES
                        if rel not in all_manifest_paths]
        check(not missing_copy,
              f"make_release.COPY_FILES 全部纳入运行时资源清单({missing_copy})")
        check({e["path"] for e in man["models"]} == {
            "assets/models/BirdTraceBirdDetector_YOLO11lSeg.onnx",
            "assets/models/BirdTraceBirdDetector_FP32.onnx",
            "assets/models/BirdTraceRecognitionModel.onnx",
            "assets/models/AestheticTOPIQ_fp16.onnx",
            "assets/models/cub200_keypoint.onnx",
            "assets/models/cub200_keypoint.onnx.data",
        }, "运行时清单覆盖全部 6 个模型文件")
        check(all(int(e.get("min_real_bytes") or 0) > 0
                  for e in man["models"]),
              "模型清单带真实模型最小大小阈值")
        # 占位模型模式：完整假 dist 通过
        fake = build_fake_dist(td / "dist_placeholder", man, marker=True)
        rr = rm.check_runtime_resources(fake, placeholder_models=True)
        check(rr["ok"] and rr["model_mode"] == "placeholder",
              f"占位模型模式假 dist 通过({rr['missing']} {rr['too_small']} "
              f"{rr['unexpected']} {rr['license_issues']})")
        # 真实模型模式：占位文件 + 标记 → 失败（区分占位/真实）
        rr_real = rm.check_runtime_resources(fake, placeholder_models=False)
        check(not rr_real["ok"] and rr_real["model_mode"] == "real"
              and len(rr_real["too_small"]) >= 1
              and any(x["kind"] == "placeholder_marker_present"
                      for x in rr_real["unexpected"]),
              "真实模式拒绝占位模型文件/占位标记")
        # 真实模式（小阈值副本）通过
        man_small = json.loads(json.dumps(man))
        for e in man_small["models"]:
            e["min_real_bytes"] = 1
        man_small_path = td / "runtime_small.json"
        man_small_path.write_text(json.dumps(man_small), encoding="utf-8")
        fake_real = build_fake_dist(td / "dist_real", man_small, marker=False)
        rr_ok = rm.check_runtime_resources(fake_real, placeholder_models=False,
                                           manifest_path=man_small_path)
        check(rr_ok["ok"] and rr_ok["model_mode"] == "real",
              f"真实模型模式（尺寸达标、无占位标记）通过")
        # 缺文件
        fake_miss = build_fake_dist(td / "dist_miss", man, marker=True,
                                    skip={"assets/templates/site/index.html",
                                          "assets/data/labels.json"})
        rr_m = rm.check_runtime_resources(fake_miss, placeholder_models=True)
        check(not rr_m["ok"] and any(
            x["path"] == "assets/templates/site/index.html"
            for x in rr_m["missing"])
              and any(x["path"] == "assets/data/labels.json"
                      for x in rr_m["missing"]),
              "缺运行时资源 → 明确缺项失败")
        # 多文件
        fake_extra = build_fake_dist(td / "dist_extra", man, marker=True,
                                     extra=["assets/models/unlisted.onnx"])
        rr_e = rm.check_runtime_resources(fake_extra,
                                          placeholder_models=True)
        check(not rr_e["ok"] and any(
            x["path"] == "assets/models/unlisted.onnx"
            for x in rr_e["unexpected"]),
              "清单外遗留资源 → 多文件失败")
        # 缺许可文件/许可目录不足/缺关键 glob
        fake_lic = build_fake_dist(td / "dist_lic", man, marker=True)
        (fake_lic / "licenses" / "rawpy-0.27.1" / "LICENSE.LibRaw").unlink()
        rr_l = rm.check_runtime_resources(fake_lic, placeholder_models=True)
        check(not rr_l["ok"] and any(
            x["kind"] == "missing_license_glob"
            for x in rr_l["license_issues"]),
              "缺 rawpy LICENSE.LibRaw → 许可规则失败")
        check("check_runtime_resources" in (
            PROJ / "tools" / "assert_pkg_100.py").read_text(encoding="utf-8")
              and "--placeholder-models" in (
            PROJ / "tools" / "assert_pkg_100.py").read_text(encoding="utf-8"),
              "assert_pkg_100 已接入完整运行时资源清单断言与占位模式开关")
        print()
        print("NOTE: 未执行真实冻结包构建/真实模型验收（依赖 lead 打包环境）")
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print()
    print("FAILED" if FAILED["v"] else "ALL PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
