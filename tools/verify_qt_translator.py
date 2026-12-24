# -*- coding: utf-8 -*-
"""P1-1 验证: 中文界面 Qt 标准按钮本地化(qt_zh_CN.qm)。

覆盖:
1) 构造 QApplication 并 apply_qt_translator(app, "zh") 后, QMessageBox /
   QDialogButtonBox / QInputDialog 的 Yes/No/OK/Cancel 标准按钮显示中文;
2) 切 en 后恢复英文, 且同一对话框即时刷新(语言切换不用等重建);
3) 翻译目录/ .qm 缺失时不抛异常、静默回退英文;
4) 打包保留清单(qt_zh_CN + qtbase + qtmultimedia)目录可正常加载,
   并确认只留 meta 的 qt_zh_CN.qm 会加载失败(故 make_release 必须保留依赖);
5) 接线检查: main.py 在语言确定后调用; settings_page._save_lang 在
   _rebuild_window 之前调用。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_qt_translator.py
"""
from __future__ import annotations

import re
import shutil
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}
CJK = re.compile(r"[\u4e00-\u9fff]")


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def plain(text: str) -> str:
    return text.replace("&", "").strip()


def button_texts(box) -> list[str]:
    return [b.text() for b in box.buttons()]


def is_english_standard(texts: list[str]) -> bool:
    return bool(texts) and all(
        plain(t) in {"OK", "Cancel", "Yes", "No"} for t in texts)


def is_all_chinese(texts: list[str]) -> bool:
    return bool(texts) and all(CJK.search(t) for t in texts)


def main() -> int:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QApplication, QDialogButtonBox,
                                   QInputDialog, QMessageBox)
    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    from app.qt_i18n import apply_qt_translator

    print("1) zh: 安装 qt_zh_CN.qm, 标准按钮显示中文")
    ok = apply_qt_translator(app, "zh")
    check(ok, "apply_qt_translator(app, 'zh') 返回 True")
    mb = QMessageBox()
    mb.setStandardButtons(QMessageBox.StandardButton.Yes
                          | QMessageBox.StandardButton.No
                          | QMessageBox.StandardButton.Ok
                          | QMessageBox.StandardButton.Cancel)
    mb_zh = button_texts(mb)
    print(f"     QMessageBox: {mb_zh}")
    check(is_all_chinese(mb_zh), "QMessageBox Yes/No/OK/Cancel 均为中文")
    check(not is_english_standard(mb_zh), "QMessageBox 按钮不再出现英文 Yes/No/OK/Cancel")
    check(CJK.search(mb.button(QMessageBox.StandardButton.Yes).text()),
          "Yes 按钮为中文(如 是(&Y))")
    check(CJK.search(mb.button(QMessageBox.StandardButton.No).text()),
          "No 按钮为中文(如 否(&N))")

    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                          | QDialogButtonBox.StandardButton.Cancel
                          | QDialogButtonBox.StandardButton.Yes
                          | QDialogButtonBox.StandardButton.No)
    bb_zh = button_texts(bb)
    print(f"     QDialogButtonBox: {bb_zh}")
    check(is_all_chinese(bb_zh), "QDialogButtonBox 标准按钮均为中文")

    inp = QInputDialog()
    inp_zh = [inp.okButtonText(), inp.cancelButtonText()]
    print(f"     QInputDialog: {inp_zh}")
    check(is_all_chinese(inp_zh), "QInputDialog 确定/取消为中文")

    print("2) en: 移除翻译, 同一窗口即时恢复英文")
    ok_en = apply_qt_translator(app, "en")
    app.processEvents()
    mb_en = button_texts(mb)
    print(f"     QMessageBox(同一窗口): {mb_en}")
    check(ok_en is False, "apply_qt_translator(app, 'en') 返回 False")
    check(is_english_standard(mb_en), "同一 QMessageBox 即时恢复英文 Yes/No/OK/Cancel")
    check(is_english_standard(button_texts(bb)),
          "同一 QDialogButtonBox 即时恢复英文")

    ok_again = apply_qt_translator(app, "zh")
    app.processEvents()
    check(ok_again and is_all_chinese(button_texts(mb)),
          "zh→en→zh 同一 QMessageBox 即时恢复中文")
    apply_qt_translator(app, "en")

    print("3) 缺失 .qm: 不抛异常、静默回退英文")
    missing = Path(tempfile.gettempdir()) / "birdtrace_no_such_qm_dir_9f3c"
    raised = None
    result = None
    try:
        result = apply_qt_translator(app, "zh", translations_path=str(missing))
    except Exception as e:   # noqa: BLE001 - 验收要求任何异常都算失败
        raised = e
    check(raised is None, f"缺失目录不抛异常 ({raised!r})")
    check(result is False, "缺失 .qm 返回 False(未启用中文翻译)")
    mb_missing = QMessageBox()
    mb_missing.setStandardButtons(QMessageBox.StandardButton.Yes
                                  | QMessageBox.StandardButton.No)
    check(is_english_standard(button_texts(mb_missing)),
          "缺失 .qm 时按钮静默回退英文")

    print("4) 打包布局: qt_zh_CN 依赖 qtbase/qtmultimedia 中文目录")
    from PySide6.QtCore import QLibraryInfo
    src_tr = Path(QLibraryInfo.path(
        QLibraryInfo.LibraryPath.TranslationsPath))
    tmp = Path(tempfile.mkdtemp(prefix="bt_qt_tr_"))
    try:
        pruned = tmp / "pruned"
        pruned.mkdir()
        for name in ("qt_zh_CN.qm", "qtbase_zh_CN.qm",
                     "qtmultimedia_zh_CN.qm"):
            shutil.copy2(src_tr / name, pruned / name)
        ok_pruned = apply_qt_translator(app, "zh",
                                        translations_path=str(pruned))
        app.processEvents()
        check(ok_pruned, "保留 qt_zh_CN + qtbase + qtmultimedia 可加载中文")
        check(is_all_chinese(button_texts(mb_missing)),
              "该目录加载后标准按钮为中文")
        apply_qt_translator(app, "en")

        meta_only = tmp / "meta_only"
        meta_only.mkdir()
        shutil.copy2(src_tr / "qt_zh_CN.qm", meta_only / "qt_zh_CN.qm")
        ok_meta = apply_qt_translator(app, "zh",
                                      translations_path=str(meta_only))
        check(ok_meta is False,
              "仅 qt_zh_CN.qm(缺依赖)加载失败 → make_release 必须保留依赖")
    finally:
        apply_qt_translator(app, "en")
        shutil.rmtree(tmp, ignore_errors=True)

    print("5) 接线检查")
    main_src = (PROJ / "app" / "main.py").read_text(encoding="utf-8")
    check(main_src.count("apply_qt_translator(app, ") >= 2,
          "main.py 在语言预读与库读设置后各调用一次(>=2)")
    sp_src = (PROJ / "app" / "ui" / "settings_page.py").read_text(
        encoding="utf-8")
    m = re.search(r"def _save_lang\(.*?(?=\n    def )", sp_src, re.S)
    seg = m.group(0) if m else ""
    check("apply_qt_translator" in seg, "_save_lang 调用 apply_qt_translator")
    check(seg.find("i18n.set_lang") < seg.find("apply_qt_translator")
          < seg.find("_rebuild_window"),
          "_save_lang 顺序: set_lang → apply_qt_translator → _rebuild_window")
    packaging_src = (PROJ / "packaging" / "make_release.py").read_text(
        encoding="utf-8")
    check("qtbase_zh_CN.qm" in packaging_src
          and "qtmultimedia_zh_CN.qm" in packaging_src,
          "make_release.py 保留 qtbase/qtmultimedia 中文翻译")

    print("6) 真实切换入口 SettingsPage._save_lang 即时生效")
    from types import SimpleNamespace
    from app.ui.settings_page import SettingsPage

    class _FakeLib:
        def __init__(self):
            self.vals = {"lang": "en"}

        def get_setting(self, key, default=""):
            return self.vals.get(key, default)

        def set_setting(self, key, value):
            self.vals[key] = value

    fake = SimpleNamespace(lib=_FakeLib())
    seen = {}

    def _rebuild():
        app.processEvents()
        box = QMessageBox()
        box.setStandardButtons(QMessageBox.StandardButton.Yes
                               | QMessageBox.StandardButton.No)
        seen["texts"] = button_texts(box)
        box.deleteLater()

    fake._rebuild_window = _rebuild
    apply_qt_translator(app, "en")
    SettingsPage._save_lang(fake, 0)    # en -> zh
    check(fake.lib.vals["lang"] == "zh" and is_all_chinese(seen.get("texts")),
          "切中文: 重建前标准按钮已是中文")
    SettingsPage._save_lang(fake, 1)    # zh -> en
    check(fake.lib.vals["lang"] == "en"
          and is_english_standard(seen.get("texts")),
          "切英文: 重建前标准按钮已回英文")

    mb.deleteLater()
    bb.deleteLater()
    inp.deleteLater()
    mb_missing.deleteLater()
    app.processEvents()

    print()
    if FAILED["v"]:
        print("FAILED")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
