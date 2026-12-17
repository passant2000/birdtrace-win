# -*- coding: utf-8 -*-
"""独立窗口统一注册/生命周期管理（窗口专项整改）。

职责：
- A 类独立工作窗口：注册、强引用持有、单例复用、恢复最小化/置顶激活；
- 关闭时注销（WA_DeleteOnClose + destroyed + Close 事件过滤器兜底）；
- 主窗口退出 / 整窗重建时统一 close_all(owner=...)，避免孤儿窗口或已关闭 DB 后
  的窗口继续访问数据库；
- 为测试/诊断提供 snapshot()/active_windows()/has() 等只读查询。

说明：B 类短暂确认对话框继续使用 exec() 应用级/窗口级模态，不纳入本注册表。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QApplication, QDialog, QWidget


@dataclass
class _Entry:
    win: object
    key: str | None
    owner: object | None
    category: str
    closed: bool = False
    on_close: object | None = None
    meta: dict = field(default_factory=dict)


class WindowRegistry(QObject):
    def __init__(self):
        super().__init__()
        self._entries: dict[int, _Entry] = {}
        self._by_key: dict[str, int] = {}

    # ---------- 查询 ----------
    def _eid(self, win) -> int:
        return id(win)

    def _entry(self, win):
        e = self._entries.get(self._eid(win))
        if e is None or e.closed:
            return None
        try:
            # 访问 Qt 属性可捕获底层 C++ 对象已删除的包装器
            win.isVisible()
        except RuntimeError:
            self._forget_id(self._eid(win))
            return None
        return e

    def has(self, key: str) -> bool:
        eid = self._by_key.get(key)
        if eid is None:
            return False
        e = self._entries.get(eid)
        if e is None or e.closed:
            self._by_key.pop(key, None)
            return False
        return self._entry(e.win) is not None

    def get(self, key: str):
        eid = self._by_key.get(key)
        if eid is None:
            return None
        e = self._entries.get(eid)
        return e.win if e is not None and not e.closed else None

    def active_windows(self, owner=None) -> list:
        out = []
        for e in list(self._entries.values()):
            if e.closed:
                continue
            if owner is not None and e.owner is not owner:
                continue
            if self._entry(e.win) is not None:
                out.append(e.win)
        return out

    def snapshot(self) -> list[dict]:
        out = []
        for e in list(self._entries.values()):
            if e.closed:
                continue
            try:
                vis = bool(e.win.isVisible())
                minimized = bool(e.win.isMinimized())
                modal = bool(e.win.isModal()) if hasattr(e.win, "isModal") else False
            except RuntimeError:
                continue
            out.append({
                "key": e.key, "class": type(e.win).__name__,
                "category": e.category, "visible": vis,
                "minimized": minimized, "modal": modal,
                "owner": type(e.owner).__name__ if e.owner is not None else None,
            })
        return out

    # ---------- 注册 / 打开 ----------
    def register(self, win, *, key: str | None = None, owner=None,
                 category: str = "A", delete_on_close: bool = True,
                 on_close=None, meta: dict | None = None):
        """低层注册（调用方已构造/显示窗口时使用）。"""
        if win is None:
            return None
        old = self._entry(win)
        if old is not None:
            if key:
                old.key = key
                self._by_key[key] = self._eid(win)
            return win
        eid = self._eid(win)
        self._entries[eid] = _Entry(win=win, key=key, owner=owner,
                                    category=category, on_close=on_close,
                                    meta=dict(meta or {}))
        if key:
            self._by_key[key] = eid
        if isinstance(win, QWidget):
            if delete_on_close:
                win.setAttribute(Qt.WA_DeleteOnClose, True)
            try:
                win.installEventFilter(self)
            except Exception:
                pass
            try:
                win.destroyed.connect(
                    lambda _obj=None, _eid=eid: self._forget_id(_eid))
            except Exception:
                pass
        return win

    def open(self, key: str | None, factory, *, owner=None,
             category: str = "A", on_reuse=None, delete_on_close: bool = True,
             on_close=None, modal: bool = False):
        """打开独立窗口；key 已存在且存活时复用并置顶，不重复构造。"""
        if key and self.has(key):
            win = self.get(key)
            if on_reuse is not None:
                try:
                    on_reuse(win)
                except Exception:
                    # 复用回调失败不应吞掉已有窗口，仍将其交回调用方
                    pass
            self.present(win)
            return win
        win = factory()
        if win is None:
            return None
        if isinstance(win, QWidget):
            # A 类独立工作窗口：非模态、独立最小化/最大化/关闭、任务栏可见
            if category == "A":
                # 独立工作窗口脱离主窗 parent：确保 Windows 任务栏独立按钮、
                # 可独立最小化/恢复/最大化；生命周期由本注册表强引用托管。
                try:
                    win.setParent(None)
                except Exception:
                    pass
                flags = (Qt.Window | Qt.WindowTitleHint |
                         Qt.WindowMinimizeButtonHint |
                         Qt.WindowMaximizeButtonHint |
                         Qt.WindowCloseButtonHint)
                win.setWindowFlags(flags)
                if isinstance(win, QDialog):
                    win.setModal(False)
                win.setWindowModality(Qt.NonModal)
            elif not modal and isinstance(win, QDialog):
                win.setModal(False)
                win.setWindowModality(Qt.NonModal)
        self.register(win, key=key, owner=owner, category=category,
                      delete_on_close=delete_on_close, on_close=on_close)
        if isinstance(win, QWidget):
            win.show()
            self.present(win)
        return win

    def open_or_register(self, win, *, key: str | None = None, owner=None,
                         category: str = "A", on_close=None,
                         delete_on_close: bool = True):
        """注册已经构造的窗口（兼容旧属性的单例路径），并显示/置顶。"""
        self.register(win, key=key, owner=owner, category=category,
                      on_close=on_close, delete_on_close=delete_on_close)
        if isinstance(win, QWidget):
            try:
                win.setParent(None)
            except Exception:
                pass
            if isinstance(win, QDialog):
                win.setModal(False)
            win.setWindowModality(Qt.NonModal)
            if not win.isVisible():
                win.show()
            self.present(win)
        return win

    def present(self, win):
        """恢复最小化/显示/置顶并激活（Windows 任务栏切换同效）。"""
        if not isinstance(win, QWidget) or win is None:
            return
        try:
            if win.isMinimized():
                win.showNormal()
            elif not win.isVisible():
                win.show()
            win.raise_()
            win.activateWindow()
        except RuntimeError:
            pass

    # ---------- 关闭 / 注销 ----------
    def _forget_id(self, eid: int):
        """彻底释放条目对窗口/owner/回调的强引用（P1-17）。"""
        e = self._entries.pop(eid, None)
        if e is not None:
            if e.key and self._by_key.get(e.key) == eid:
                self._by_key.pop(e.key, None)
            e.closed = True
            e.win = None
            e.owner = None
            e.on_close = None

    def unregister(self, win):
        eid = self._eid(win)
        e = self._entries.get(eid)
        if e is not None and e.on_close is not None and not e.closed:
            try:
                e.on_close(win)
            except Exception:
                pass
        self._forget_id(eid)

    def close_all(self, owner=None, category=None) -> int:
        """关闭注册表内（可按 owner/category 过滤）的所有未关闭窗口。"""
        todo = []
        for e in list(self._entries.values()):
            if e.closed:
                continue
            if owner is not None and e.owner is not owner:
                continue
            if category is not None and e.category != category:
                continue
            todo.append(e)
        n = 0
        for e in reversed(todo):
            win = e.win
            eid = self._eid(win)
            e.closed = True
            if e.key and self._by_key.get(e.key) == eid:
                self._by_key.pop(e.key, None)
            try:
                if e.on_close is not None:
                    e.on_close(win)
            except Exception:
                pass
            try:
                win.close()
                n += 1
            except Exception:
                pass
            # 关闭后立即从注册表移除并清空强引用（包括不销毁仅隐藏的窗口，
            # 如 HelpDialog delete_on_close=False）；不依赖 destroyed 信号。
            self._forget_id(eid)
        app = QApplication.instance()
        if app is not None:
            try:
                app.processEvents()
            except Exception:
                pass
        return n

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Close:
            eid = id(obj)
            e = self._entries.get(eid)
            if e is not None and not e.closed:
                e.closed = True
                if e.key and self._by_key.get(e.key) == eid:
                    self._by_key.pop(e.key, None)
                if e.on_close is not None:
                    try:
                        e.on_close(obj)
                    except Exception:
                        pass
                # P1-17: 立即注销并释放强引用（隐藏不销毁的窗口也不留旧对象）
                self._forget_id(eid)
        return super().eventFilter(obj, event)


_REGISTRY: WindowRegistry | None = None


def get_window_registry() -> WindowRegistry:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = WindowRegistry()
    return _REGISTRY


def reset_window_registry_for_tests():
    """测试辅助：关闭并丢弃全局注册表。"""
    global _REGISTRY
    if _REGISTRY is not None:
        try:
            _REGISTRY.close_all()
        except Exception:
            pass
    _REGISTRY = None
