# -*- coding: utf-8 -*-
"""标签/作品集编辑(1.0冲刺⑭⑮): 单照片的标签勾选+新建(扁平无层级,
用户数据不翻译)与作品集勾选+新建; 整批差量同步。查看器右栏进入。

BT-TAG-002: 新建标签/作品集先在对话框内暂存，只有点击「保存」才统一
落库并关联；点「取消」不写数据库，避免留下空标签/空作品集。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPushButton,
                               QVBoxLayout)

from .. import theme
from ..i18n import t


class TagPickDialog(QDialog):
    def __init__(self, lib, win, photo_id: int):
        super().__init__(win)
        self.lib = lib
        self.photo_id = photo_id
        self.changed = False
        self.setWindowTitle(t("标签与作品集", "Tags & collections"))
        self.resize(420, 520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(8)

        lay.addWidget(QLabel(t("标签（可勾选已有，或输入新名回车）",
                               "Tags (check existing, or type a new name)")))
        self.tag_checks: dict[int, QCheckBox] = {}
        self._tag_names: dict[int, str] = {}
        self._tag_by_name: dict[str, QCheckBox] = {}
        self._pending_tags: dict[str, QCheckBox] = {}
        self._tag_list_lay = QVBoxLayout()
        self._tag_list_lay.setSpacing(lay.spacing())
        lay.addLayout(self._tag_list_lay)
        have = set(self.lib.tags_of(photo_id))
        for tg in self.lib.tags_list():
            cb = QCheckBox(f"{tg['name']} ({tg['n']})")
            cb.setChecked(tg["name"] in have)
            self.tag_checks[tg["id"]] = cb
            self._tag_names[tg["id"]] = tg["name"]
            self._tag_by_name[tg["name"]] = cb
            self._tag_list_lay.addWidget(cb)
        new_row = QHBoxLayout()
        self.new_edit = QLineEdit()
        self.new_edit.setPlaceholderText(t("新标签名，回车添加",
                                           "New tag name, Enter to add"))
        self.new_edit.returnPressed.connect(self._add_tag)
        new_row.addWidget(self.new_edit, 1)
        lay.addLayout(new_row)

        lay.addSpacing(8)
        lay.addWidget(QLabel(t("作品集（勾选=属于该集）",
                               "Collections (check to belong)")))
        self.col_checks: dict[int, QCheckBox] = {}
        self._col_names: dict[int, str] = {}
        self._col_by_name: dict[str, QCheckBox] = {}
        self._pending_cols: dict[str, QCheckBox] = {}
        self._col_list_lay = QVBoxLayout()
        self._col_list_lay.setSpacing(lay.spacing())
        lay.addLayout(self._col_list_lay)
        have_cols = {c["id"] for c in self.lib.collections_of(photo_id)}
        for c in self.lib.collections_list():
            cb = QCheckBox(f"{c['name']} ({c['n']})")
            cb.setChecked(c["id"] in have_cols)
            self.col_checks[c["id"]] = cb
            self._col_names[c["id"]] = c["name"]
            self._col_by_name[c["name"]] = cb
            self._col_list_lay.addWidget(cb)
        new_row2 = QHBoxLayout()
        self.col_edit = QLineEdit()
        self.col_edit.setPlaceholderText(t("新作品集名，回车添加",
                                           "New collection name, Enter"))
        self.col_edit.returnPressed.connect(self._add_collection)
        new_row2.addWidget(self.col_edit, 1)
        lay.addLayout(new_row2)

        lay.addStretch(1)
        btns = QHBoxLayout()
        btns.addStretch(1)
        ok = QPushButton(t("保存", "Save"))
        ok.setObjectName("Primary")
        ok.setCursor(Qt.PointingHandCursor)
        ok.clicked.connect(self._save)
        btns.addWidget(ok)
        cancel = QPushButton(t("取消", "Cancel"))
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        lay.addLayout(btns)

    def _add_tag(self):
        """仅暂存新标签(不落库)；重名勾选已有/已暂存项。"""
        name = self.new_edit.text().strip()
        if not name:
            return
        cb = self._tag_by_name.get(name)
        if cb is None:
            cb = QCheckBox(f"{name} (0)")
            cb.setChecked(True)
            self._pending_tags[name] = cb
            self._tag_by_name[name] = cb
            self._tag_list_lay.addWidget(cb)
        else:
            cb.setChecked(True)
        self.new_edit.clear()

    def _add_collection(self):
        """仅暂存新作品集(不落库)；重名勾选已有/已暂存项。"""
        name = self.col_edit.text().strip()
        if not name:
            return
        cb = self._col_by_name.get(name)
        if cb is None:
            cb = QCheckBox(f"{name} (0)")
            cb.setChecked(True)
            self._pending_cols[name] = cb
            self._col_by_name[name] = cb
            self._col_list_lay.addWidget(cb)
        else:
            cb.setChecked(True)
        self.col_edit.clear()

    def _save(self):
        """保存时统一创建并关联；失败不关闭对话框且清理本次新建空作品集。"""
        try:
            names: list[str] = []
            for tid, cb in self.tag_checks.items():
                if cb.isChecked():
                    names.append(self._tag_names.get(tid)
                                 or cb.text().rsplit(" (", 1)[0])
            for name, cb in self._pending_tags.items():
                if cb.isChecked():
                    names.append(name)
            names = list(dict.fromkeys(names))
            self.lib.photo_tags_set(self.photo_id, names)
            cur = {c["id"] for c in self.lib.collections_of(self.photo_id)}
            want = {cid for cid, cb in self.col_checks.items()
                    if cb.isChecked()}
            new_names = [n for n, cb in self._pending_cols.items()
                         if cb.isChecked()]
            created: list[int] = []
            try:
                for name in new_names:
                    cid = self.lib.collection_create(name)
                    created.append(cid)
                    want.add(cid)
                for cid in sorted(want - cur):
                    mem = self.lib.collection_photos_of(cid)
                    self.lib.collection_set_photos(
                        cid, mem + [self.photo_id])
                for cid in sorted(cur - want):
                    mem = self.lib.collection_photos_of(cid)
                    self.lib.collection_set_photos(
                        cid, [p for p in mem if p != self.photo_id])
            except Exception:
                # 本次新建的作品集整体撤销，避免保存失败留下空项
                for cid in created:
                    try:
                        self.lib.collection_delete(cid)
                    except Exception:
                        pass
                raise
            self.changed = True
            self.accept()
        except Exception as e:
            try:
                self.lib.conn.rollback()
            except Exception:
                pass
            try:
                QMessageBox.warning(
                    self, t("保存失败", "Save failed"),
                    t(f"保存标签/作品集失败：{e}\n\n未保存，请修正后重试。",
                      f"Failed to save tags/collections: {e}\n\nChanges were "
                      "not saved; please fix and retry."))
            except Exception:
                pass
