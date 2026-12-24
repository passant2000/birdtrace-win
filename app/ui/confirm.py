# -*- coding: utf-8 -*-
"""统一确认助手（UI 设计方向整改 10.1 P0-1/P0-2）。

A/B 类破坏性/高风险操作的确认框默认按钮统一为安全选项（否/取消），
避免误按 Enter 触发危险操作。C/D 类普通提示与非破坏性确认保持原样。
"""
from __future__ import annotations

from PySide6.QtWidgets import QMessageBox


def ask_yes_no(parent, title: str, text: str, *, default_no: bool = True) -> bool:
    """弹 Yes/No 确认框，返回用户是否选 Yes。

    默认 default_no=True：默认按钮为 No（Enter 触发的是安全分支）；
    Esc 关闭同样视为否定。
    """
    buttons = QMessageBox.Yes | QMessageBox.No
    default = QMessageBox.No if default_no else QMessageBox.Yes
    return QMessageBox.question(
        parent, title, text, buttons, defaultButton=default) == QMessageBox.Yes


def confirm_irreversible(parent, title: str, text: str) -> bool:
    """不可逆操作确认（A 类），等价于默认 No 的 ask_yes_no。"""
    return ask_yes_no(parent, title, text, default_no=True)
