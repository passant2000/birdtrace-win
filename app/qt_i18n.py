# -*- coding: utf-8 -*-
"""Qt 标准控件本地化: 按界面语言安装/移除 Qt 内置中文翻译。

界面自有文案由 i18n.t() 提供; 本模块只负责 QMessageBox /
QDialogButtonBox / QInputDialog 等 Qt 标准按钮的翻译:
· 中文模式加载 Qt 自带 qt_zh_CN.qm(其依赖目录 qtbase_zh_CN.qm /
  qtmultimedia_zh_CN.qm 需与之一同存在, 打包保留清单见
  packaging/make_release.py);
· 英文模式移除翻译, 回到 Qt 默认英文;
· 加载失败(缺 .qm/路径不可用)静默回退英文, 不抛异常、不影响启动;
· translator 必须由模块级全局引用持有, 否则被 GC 后翻译立即失效。
"""
from __future__ import annotations

_TRANSLATOR = None
_TRANSLATOR_PATH: str | None = None


def _default_translations_path() -> str:
    """Qt 自带翻译目录; 任何异常都按"不可用"返回空串。"""
    try:
        from PySide6.QtCore import QLibraryInfo
        return str(QLibraryInfo.path(
            QLibraryInfo.LibraryPath.TranslationsPath) or "")
    except Exception:
        return ""


def _remove_translator() -> None:
    global _TRANSLATOR, _TRANSLATOR_PATH
    if _TRANSLATOR is None:
        return
    try:
        from PySide6.QtCore import QCoreApplication
        inst = QCoreApplication.instance()
        if inst is not None:
            inst.removeTranslator(_TRANSLATOR)
    except Exception:
        pass
    _TRANSLATOR = None
    _TRANSLATOR_PATH = None


def apply_qt_translator(app, lang: str,
                        translations_path: str | None = None) -> bool:
    """按 lang 安装/移除 Qt 标准控件中文翻译, 返回当前是否启用中文翻译。

    app: QApplication/QCoreApplication(传 None 时取当前实例)
    lang: "zh" 安装 qt_zh_CN; 其余(含 "en")移除, 回到 Qt 默认英文。
    translations_path: 仅用于测试覆盖翻译目录; None 表示 Qt 自带目录。
    """
    global _TRANSLATOR, _TRANSLATOR_PATH
    if lang != "zh":
        _remove_translator()
        return False
    if translations_path is None:
        translations_path = _default_translations_path()
    if _TRANSLATOR is not None and _TRANSLATOR_PATH == translations_path:
        return True
    _remove_translator()
    if not translations_path:
        return False
    try:
        from PySide6.QtCore import QCoreApplication, QTranslator
        target = app if app is not None else QCoreApplication.instance()
        if target is None:
            return False
        tr = QTranslator()
        if not tr.load("qt_zh_CN", translations_path):
            return False
        if not target.installTranslator(tr):
            return False
        _TRANSLATOR = tr
        _TRANSLATOR_PATH = translations_path
        return True
    except Exception:
        _remove_translator()
        return False
