# -*- coding: utf-8 -*-
"""待复核页: 低置信度/整图兜底记录, 人工确认或纠正鸟种。"""
from __future__ import annotations

import html
import json

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from ..i18n import t, sname
from ..media import ensure_thumbnail
from .. import theme


class ReviewPage(QWidget):
    def __init__(self, lib, win):
        super().__init__()
        self.lib = lib
        self.win = win
        self._build_ui()

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)

        head = QHBoxLayout()
        from ..theme.widgets import PageHeader
        self.title = PageHeader(t("待复核", "Pending review"))
        head.addWidget(self.title, 1)
        tip = QLabel(t("识别没把握的照片在这里确认或纠正, 结果计入成就统计",
                       "Confirm or correct photos the recognizer is unsure "
                       "about here; results count toward achievement stats"))
        tip.setObjectName("Hint")
        self.title.add_action(tip)
        lay.addLayout(head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.content = QWidget()
        self.content_lay = QVBoxLayout(self.content)
        self.content_lay.setContentsMargins(0, 0, 16, 24)
        self.content_lay.setSpacing(8)
        self.scroll.setWidget(self.content)
        lay.addWidget(self.scroll, 1)

    def refresh(self):
        while self.content_lay.count():
            it = self.content_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        queue = self.lib.review_queue()
        self.title.set_title(t(f"待复核 · {len(queue)} 张", f"Pending review · {len(queue)}"))
        if not queue:
            from ..theme import icons
            done = QLabel()
            if icons.available():
                # 系统单色图标(原为 emoji 🎉)
                done.setText(icons.markup("check", "🎉", theme.GREEN, 18)
                             + " " + t("全部处理完毕", "All caught up"))
                done.setTextFormat(Qt.TextFormat.RichText)
            else:
                done.setText(t("全部处理完毕 🎉", "All caught up 🎉"))
            done.setAlignment(Qt.AlignCenter)
            done.setStyleSheet("color:#34C759;font-size:15px;padding:60px;"
                               "background:transparent;")
            self.content_lay.addWidget(done)
            return
        for item in queue:
            self.content_lay.addWidget(self._row(item))
        self.content_lay.addStretch(1)

    def _row(self, item: dict) -> QWidget:
        from ..theme.widgets import FlowLayout, RoundedThumb
        # 容器用 QFrame#Card(id选择器)。旧版是裸 QWidget{...} 类型选择器——
        # 会级联到全部子控件: 鸟名/日期各被套一圈带边框的圆角框, 鸟名还呈
        # 灰色像禁用的输入框(与test3修过的地图侧栏QFrame泄漏同类)
        card = QFrame()
        card.setObjectName("Card")
        h = QHBoxLayout(card)
        h.setContentsMargins(12, 10, 12, 10)
        h.setSpacing(14)

        cover = RoundedThumb(72, cover=False, radius=10)   # 整图可见+圆角
        row = self.lib.conn.execute(
            "SELECT file_hash FROM photos WHERE id=?", (item["photo_id"],)).fetchone()
        if row:
            tp = ensure_thumbnail(self.lib.root, item["path"], row["file_hash"], 160)
            if tp:
                cover.set_pixmap(QPixmap(str(tp)))
        h.addWidget(cover, 0, Qt.AlignmentFlag.AlignVCenter)

        info = QVBoxLayout()
        name = QLabel(sname(item["cn"], item["en"]))
        # 鸟名=这行最重要的信息, 用主文字色(旧版没设色, 渲染成了灰色)
        name.setStyleSheet(f"font-size:15px;font-weight:700;color:{theme.LABEL};"
                           "background:transparent;")
        info.addWidget(name)
        conf = float(item["confidence"] or 0)
        conf_txt = html.escape(t(f"置信度 {conf * 100:.0f}%",
                                 f"Confidence {conf * 100:.0f}%"))
        bits = (f"<span style='color:{theme.LABEL_3}'>"
                f"{html.escape((item['taken_at'] or '')[:16])}</span>"
                f"&nbsp;&nbsp;<span style='color:{theme.ORANGE};font-weight:600'>"
                f"{conf_txt}</span>")
        if item["source"] == "whole":
            bits += (f"&nbsp;&nbsp;<span style='color:{theme.LABEL_3}'>"
                     + html.escape(t("整图推断", "Whole-image inference"))
                     + "</span>")
        sub = QLabel(bits)
        sub.setTextFormat(Qt.TextFormat.RichText)
        sub.setStyleSheet("font-size:12px;background:transparent;")
        info.addWidget(sub)
        info.addStretch(1)
        h.addLayout(info, 1)

        combo = QComboBox()
        combo.setMinimumWidth(230)
        # 选项: 识别top5 + 最近确认过的物种快捷项
        combo.addItem(f"{sname(item['cn'], item['en'])}{t('（保持）', ' (keep)')}",
                      item["code"])
        rec = self.lib.conn.execute(
            "SELECT top5_json FROM records WHERE id=?",
            (item["record_id"],)).fetchone()
        seen = {item["code"]}
        try:
            top5 = json.loads(rec["top5_json"] or "[]") if rec else []
        except (TypeError, json.JSONDecodeError):
            top5 = []
        for cand in top5:
            if cand["code"] not in seen:
                s = self.lib.species_info(cand["code"])
                if s:
                    combo.addItem(f"{sname(s['cn'], s['en'])}  {cand['prob']*100:.0f}%",
                                  cand["code"])
                    seen.add(cand["code"])
        recent = self.lib.conn.execute(
            "SELECT eff_code AS code, s.cn, s.en FROM v_records v JOIN species s ON s.code=v.eff_code "
            "WHERE v.confirmed_code IS NOT NULL GROUP BY eff_code ORDER BY MAX(v.taken_at) "
            "DESC LIMIT 20").fetchall()
        for r in recent:
            if r["code"] not in seen:
                combo.addItem(f"{sname(r['cn'], r['en'])}{t('（最近）', ' (recent)')}",
                              r["code"])
                seen.add(r["code"])
        # 右侧动作=可换行布局(窄窗口下旧版把「不是鸟/查看」挤出了视野)
        right = FlowLayout(spacing=8, compact_hint=True)
        right.addWidget(combo)

        ok = QPushButton(t("确认", "Confirm"))
        ok.setObjectName("Primary")        # 这行的主操作
        ok.setCursor(Qt.PointingHandCursor)
        ok.clicked.connect(lambda _=False, it=item, cb=combo: self._confirm(it, cb))
        right.addWidget(ok)

        notbird = QPushButton(t("不是鸟", "Not a bird"))
        # 会把照片移出鸟种统计(有确认框): 红字描边, 与普通按钮区分
        notbird.setStyleSheet(
            f"QPushButton{{color:{theme.RED};background:transparent;"
            f"border:1px solid {theme.RED};border-radius:10px;}}")
        notbird.setCursor(Qt.PointingHandCursor)
        notbird.setToolTip(t("这张里没有鸟（如蛇/其他动物误检）——移到「未识别」",
                             "No bird in this photo (e.g. a snake or other "
                             "animal) — move it to \"Unidentified\""))
        notbird.clicked.connect(lambda _=False, it=item: self._not_bird(it))
        right.addWidget(notbird)

        view = QPushButton(t("查看", "View"))
        view.setCursor(Qt.PointingHandCursor)
        view.clicked.connect(lambda _=False, it=item: self._view(it))
        right.addWidget(view)
        # 下拉项是后面填的, 自然宽比初建时宽: 让可换行布局重算宽度,
        # 否则它按旧的窄宽度提前折行(1280宽下「查看」都会掉到第二行)
        right.invalidate()
        h.addLayout(right)
        return card

    def _confirm(self, item: dict, combo: QComboBox):
        code = combo.currentData()
        if code:
            self.lib.set_confirmed(item["record_id"], code)
            self.refresh()
            self.win.library_changed.emit()

    def _not_bird(self, item: dict):
        from PySide6.QtWidgets import QMessageBox
        n_recs = self.lib.conn.execute(
            "SELECT COUNT(*) FROM records WHERE photo_id=?",
            (item["photo_id"],)).fetchone()[0]
        if n_recs > 1:
            # 多鸟照片的次要鸟: 只删这条低置信记录(2026-11-04, 待复核扩到
            # 全rank后——mark_not_bird会连主鸟一起清掉)
            r = QMessageBox.question(
                self, t("删除这条记录", "Delete this record"),
                t("这张照片还有其他识别记录。只删除这一条低置信记录吗？\n"
                  "（「不是鸟」整张移到未识别只适用于单鸟照片）",
                  "This photo has other records. Delete only this "
                  "low-confidence one?\n(\"Not a bird\" (whole photo) only "
                  "applies to single-bird photos)"))
            if r == QMessageBox.StandardButton.Yes:
                self.lib.remove_record(item["record_id"])
                self.refresh()
                self.win.library_changed.emit()
            return
        r = QMessageBox.question(
            self, t("移到「未识别」", "Move to Unidentified"),
            t("确认这张照片里没有鸟？\n它会从「待复核」移到「未识别」，"
              "以后仍可重新识别或手工标注。",
              "No bird in this photo?\nIt will move from \"Pending review\" "
              "to \"Unidentified\"; you can still re-identify or annotate "
              "it later."))
        if r == QMessageBox.StandardButton.Yes:
            self.lib.mark_not_bird(item["photo_id"])
            self.refresh()
            self.win.library_changed.emit()

    def _view(self, item: dict):
        from .viewer import PhotoViewer
        dlg = PhotoViewer(self.lib, self.win, item["photo_id"], [item["photo_id"]])
        dlg.exec()
        self.refresh()
