# -*- coding: utf-8 -*-
"""徽章证据弹窗(实测反馈9): 点徽章看它背后的照片/鸟种/鸟点清单,
点击条目直达(照片→查看器, 鸟种→详情页, 鸟点→地图)。"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel,
                               QScrollArea, QVBoxLayout, QWidget)

from .. import theme
from ..i18n import t
from ..media import cached_thumbnail, ensure_thumbnail


class BadgeEvidenceDialog(QDialog):
    def __init__(self, lib, win, badge_name: str, items: list[dict]):
        super().__init__(win)
        self.lib = lib
        self.win = win
        self.items = items
        # 标题/条目里的 emoji(2026-11-30审视) → 纯文字或系统单色图标
        self.setWindowTitle(t(f"{badge_name} · 达成证据",
                              f"{badge_name} · Evidence"))
        self.resize(560, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(8)
        n = len(items)
        hint = QLabel(t(
            f"共 {n} 项 · 点击任意一项直达",
            f"{n} item(s) · click any to jump"))
        hint.setObjectName("Hint")
        lay.addWidget(hint)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        v = QVBoxLayout(content)
        v.setContentsMargins(0, 0, 8, 8)
        v.setSpacing(4)
        for i, it in enumerate(items[:120], 1):
            row = QFrame()
            row.setObjectName("Card")
            h = QHBoxLayout(row)
            h.setContentsMargins(10, 6, 10, 6)
            h.setSpacing(10)
            if it["kind"] == "photo":
                from ..theme.widgets import RoundedThumb
                pic = RoundedThumb(QSize(44, 34), cover=True, radius=6)
                r = lib.conn.execute(
                    "SELECT path, file_hash FROM photos WHERE id=?",
                    (it["id"],)).fetchone()
                if r and r["path"]:
                    tp = cached_thumbnail(lib.root, r["file_hash"], 88) \
                        or ensure_thumbnail(lib.root, r["path"],
                                            r["file_hash"], 88)
                    if tp:
                        pic.set_pixmap(QPixmap(str(tp)))
                h.addWidget(pic, 0, Qt.AlignmentFlag.AlignVCenter)
                lab = QLabel(t(f"第 {i} 张 · {it['label']}",
                               f"#{i} · {it['label']}"))
            else:
                # 鸟种/鸟点条目的图标瓦片(原为 emoji 小鸟/图钉)
                from ..theme import icons
                pic = icons.IconTile("star_fill" if it["kind"] == "species"
                                     else "location",
                                     "🐦" if it["kind"] == "species" else "📍",
                                     34, theme.BLUE, theme.SEG_BG)
                h.addWidget(pic, 0, Qt.AlignmentFlag.AlignVCenter)
                lab = QLabel(str(it["label"]))
            theme.set_inline_style(lab, f"font-size:{theme.fpx(13)}px;color:{theme.LABEL};"
                              "background:transparent;")
            lab.setWordWrap(True)
            h.addWidget(lab, 1)
            go = QLabel(t("查看 ›", "View ›"))
            theme.set_inline_style(go, f"color:{theme.BLUE};font-size:{theme.fpx(12)}px;"
                             "background:transparent;")
            h.addWidget(go)
            row.setCursor(Qt.PointingHandCursor)
            kind, iid = it["kind"], it["id"]
            row.mousePressEvent = lambda e, k=kind, p_id=iid: \
                self._goto(k, p_id)
            v.addWidget(row)
        v.addStretch(1)
        scroll.setWidget(content)
        lay.addWidget(scroll, 1)

    def _goto(self, kind: str, item_id):
        self.accept()
        if kind == "photo":
            from .viewer import open_photo_viewer
            open_photo_viewer(self.lib, self.win, item_id, [item_id],
                              owner=self.win)
        elif kind == "species":
            self.win.open_species(item_id)
        elif kind == "spot":
            self.win.switch_to("map")
