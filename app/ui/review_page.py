# -*- coding: utf-8 -*-
"""待复核页: 低置信度/整图兜底记录, 人工确认或纠正鸟种。"""
from __future__ import annotations

import html
import json

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox,
                               QApplication, QComboBox, QFileDialog, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
                               QPushButton, QScrollArea, QTextEdit,
                               QVBoxLayout, QWidget)

from ..i18n import t, sname
from ..media import ensure_thumbnail
from .. import theme


class ReviewPage(QWidget):
    def __init__(self, lib, win):
        super().__init__()
        self.lib = lib
        self.win = win
        # 键盘流状态(2026-12-13 WP-S): 行清单随refresh整体重建, 当前行按
        # 记录id记(重建后能重新定位), None=无高亮
        self._rows: list[dict] = []
        self._cur_id: int | None = None
        self._relocate = None   # 确认后重建定位标记, 见_confirm/refresh
        self._build_ui()

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)

        head = QHBoxLayout()
        from ..theme.widgets import PageHeader
        self.title = PageHeader(t("待复核", "Pending review"))
        head.addWidget(self.title, 1)
        tip = QLabel(t("识别没把握的照片在这里确认或纠正，结果计入成就统计 · "
                       "↑↓ 换行 · 1–9 选候选 · 回车确认",
                       "Confirm or correct photos the recognizer is unsure "
                       "about here; results count toward achievement stats · "
                       "↑↓ move row · 1–9 pick candidate · Enter confirm"))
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
        # 键盘流(2026-12-13 WP-S): 应用级事件过滤器监听按键——页面可见才
        # 生效, 焦点在哪都能用(切页后焦点常留在侧栏按钮上), 无需逐控件装
        QCoreApplication.instance().installEventFilter(self)
        # 视口可持有焦点(WP-S验收补, 2026-12-13): ↓/↑/1~9被接管时把焦点
        # 收进页面, 否则焦点还留在侧栏按钮上, 随后的回车会再次触发导航
        # 而不是确认当前行
        self.scroll.viewport().setFocusPolicy(Qt.StrongFocus)

    def refresh(self):
        while self.content_lay.count():
            it = self.content_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        queue = self.lib.review_queue()
        # 标题「张」= 照片数(COUNT(DISTINCT photo_id)), 多鸟照片不重复计数
        n_photos = self.lib.review_pending_counts()["photos"]
        self.title.set_title(t(f"待复核 · {n_photos} 张", f"Pending review · {n_photos}"))
        self._rows = []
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
            # V15/V07-③: 空态绿字压亮底只有 1.99:1 → GREEN_TEXT(≥4.84:1);
            # 图标里的对勾仍是图形, 继续用 GREEN
            done.setStyleSheet(f"color:{theme.GREEN_TEXT};font-size:15px;padding:60px;"
                               "background:transparent;")
            self.content_lay.addWidget(done)
            self._cur_id = None
            self._relocate = None
            return
        for item in queue:
            self.content_lay.addWidget(self._row(item))
        self.content_lay.addStretch(1)
        # 重建后重新定位当前行(2026-12-13 WP-S): 确认流按「原来下一张」的
        # 记录id找(它已消失/确认时本就是最后一张 → 落到新的最后一行);
        # 其余刷新保留仍在列表里的当前行, 否则默认第一行。
        ids = [r["item"]["record_id"] for r in self._rows]
        if self._relocate is not None:
            nxt = self._relocate[0]
            self._relocate = None
            self._cur_id = nxt if nxt in ids else ids[-1]
        elif self._cur_id not in ids:
            self._cur_id = ids[0]
        self._apply_current()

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
        conf_txt = html.escape(t(f"识别把握 {conf * 100:.0f}%",
                                 f"Confidence {conf * 100:.0f}%"))
        # V07/K3: 拍摄时间与「整图推断」是要读的文字→LABEL_2; 识别把握
        # 是 ORANGE 作文字的小字→ORANGE_TEXT(硬规则2)
        bits = (f"<span style='color:{theme.LABEL_2}'>"
                f"{html.escape((item['taken_at'] or '')[:16])}</span>"
                f"&nbsp;&nbsp;<span style='color:{theme.ORANGE_TEXT};font-weight:600'>"
                f"{conf_txt}</span>")
        if item["source"] == "whole":
            bits += (f"&nbsp;&nbsp;<span style='color:{theme.LABEL_2}'>"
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
        # 行登记(2026-12-13 WP-S): 快捷键流按记录id定位当前行与其下拉
        self._rows.append({"card": card, "item": item, "combo": combo})
        return card

    # ---- 键盘流(2026-12-13 WP-S): 不碰鼠标清完待复核 ----
    def eventFilter(self, obj, ev):
        # 应用级过滤器: 只处理落在本窗口内的按键(弹窗/他窗不抢), 页面
        # 不可见时全放行。焦点在输入控件上时按键属于控件本身, 不抢。
        if ev.type() != QEvent.Type.KeyPress or not self.isVisible():
            return super().eventFilter(obj, ev)
        if QApplication.activePopupWidget() is not None:
            return super().eventFilter(obj, ev)   # 下拉列表/菜单打开中
        w = obj if isinstance(obj, QWidget) else None
        if w is None or self.window() is not w.window():
            return super().eventFilter(obj, ev)
        fw = QApplication.focusWidget()
        if fw is not None and self._is_text_input(fw):
            return super().eventFilter(obj, ev)
        k = ev.key()
        if k in (Qt.Key_Down, Qt.Key_Up):
            self._move_current(1 if k == Qt.Key_Down else -1)
            self._focus_into_page()
            return True
        if Qt.Key_1 <= k <= Qt.Key_9:
            self._pick_candidate(k - Qt.Key_1 + 1)
            self._focus_into_page()
            return True
        if k in (Qt.Key_Return, Qt.Key_Enter):
            # 焦点在本页行内按钮(不是鸟/查看)上: 回车留给按钮本身, 过滤器
            # 绝不替它们触发; 焦点在页外按钮(侧栏导航等)上 → 照常确认当前行
            if fw is not None and isinstance(fw, QAbstractButton) \
                    and self.isAncestorOf(fw):
                return super().eventFilter(obj, ev)
            self._confirm_current()
            return True
        if k == Qt.Key_Escape:
            self._clear_current()
            return True
        return super().eventFilter(obj, ev)

    @staticmethod
    def _is_text_input(w) -> bool:
        # 输入控件(可编辑下拉的编辑区是QLineEdit): 数字/方向/回车都是输入
        # 动作。只读下拉也一并让路——它有自己的↑↓与键盘检索。
        return isinstance(w, (QLineEdit, QTextEdit, QPlainTextEdit,
                              QAbstractSpinBox, QComboBox))

    def _focus_into_page(self):
        # 接管导航/候选键后把焦点收进页面(视口): 之后回车不再落到页外
        # 按钮(侧栏导航等)上, 而是确认当前行。不收进下拉——那会让数字键
        # 被下拉的键盘检索抢走。视口不随refresh重建, 确认后焦点不丢。
        self.scroll.viewport().setFocus()

    def _row_by_id(self, rid):
        return next((r for r in self._rows
                     if r["item"]["record_id"] == rid), None)

    def _style_row(self, card: QFrame, on: bool):
        # 当前行选中样式: 专属objectName+局部样式表(蓝描边+悬浮底色,
        # 颜色取theme现有变量, 深浅主题都看得清); 摘掉时还原「Card」并
        # 清掉局部样式, 回落到全局QSS的卡片外观
        if on:
            card.setObjectName("ReviewCurrent")
            card.setStyleSheet(f"QFrame#ReviewCurrent{{"
                               f"background:{theme.HOVER};"
                               f"border:2px solid {theme.BLUE};"
                               f"border-radius:14px;}}")
        else:
            card.setObjectName("Card")
            card.setStyleSheet("")

    def _set_current(self, rid):
        # 切当前行: 旧行摘高亮, 新行上高亮并滚入可视范围; 无变化不动
        if rid == self._cur_id:
            return
        old = self._row_by_id(self._cur_id)
        new = self._row_by_id(rid)
        self._cur_id = rid
        if old is not None:
            self._style_row(old["card"], False)
        if new is not None:
            self._style_row(new["card"], True)
            self.scroll.ensureWidgetVisible(new["card"])

    def _move_current(self, step: int):
        ids = [r["item"]["record_id"] for r in self._rows]
        if not ids:
            return
        if self._cur_id in ids:
            i = min(len(ids) - 1, max(0, ids.index(self._cur_id) + step))
        else:
            # Esc清掉高亮后: ↓回到第一行, ↑到最后一行
            i = 0 if step > 0 else len(ids) - 1
        self._set_current(ids[i])

    def _pick_candidate(self, n: int):
        # 数字键1~9: 选当前行下拉的第n项(第1项=「保持」), 超出项数不动
        r = self._row_by_id(self._cur_id)
        if r is not None and 1 <= n <= r["combo"].count():
            r["combo"].setCurrentIndex(n - 1)

    def _confirm_current(self):
        r = self._row_by_id(self._cur_id)
        if r is not None:
            self._confirm(r["item"], r["combo"])

    def _clear_current(self):
        self._set_current(None)

    def _apply_current(self):
        # 重建后按_cur_id把高亮落到新行上(逐行比对记录id)
        for r in self._rows:
            self._style_row(r["card"], r["item"]["record_id"] == self._cur_id)
        r = self._row_by_id(self._cur_id)
        if r is not None:
            self.scroll.ensureWidgetVisible(r["card"])

    def _drop_row(self, record_id):
        """增量移除一行(2026-12-13 待复核性能): 确认/不是鸟后只摘掉这一张
        卡, 不整页重建——300 行待复核整页重建实测约 1.5s, 逐张复核时每点
        一下都要付这个代价。行不在列表里(数据已变)或摘空时退回整页刷新。
        摘完置 _skip_next_refresh, 让主窗口的 library_changed 刷新跳过本页
        (否则整页重建又把增量收益抵消掉)。"""
        idx = next((i for i, r in enumerate(self._rows)
                    if r["item"]["record_id"] == record_id), None)
        if idx is None:
            self.refresh()
            return
        r = self._rows.pop(idx)
        w = r["card"]
        self.content_lay.removeWidget(w)
        w.setParent(None)
        w.deleteLater()
        if not self._rows:
            self.refresh()              # 空列表: 走「全部处理完毕」
            return
        n_photos = self.lib.review_pending_counts()["photos"]
        self.title.set_title(t(f"待复核 · {n_photos} 张",
                               f"Pending review · {n_photos}"))
        ids = [x["item"]["record_id"] for x in self._rows]
        if self._relocate is not None:
            nxt = self._relocate[0]
            self._relocate = None
            self._cur_id = nxt if nxt in ids else ids[-1]
        elif self._cur_id == record_id or self._cur_id not in ids:
            self._cur_id = ids[min(idx, len(ids) - 1)]
        self._apply_current()
        self._skip_next_refresh = True

    def _rerate_after_confirm(self, photo_id: int):
        """P1-1: 确认物种后按「物种池 + 连拍组」完整闭包重算建议星。

        复用已落库指标(不重跑图像分析), 仅指标缺失时补算; 只写
        auto_rating/auto_reason, 不碰人工 rating/pick。失败不影响确认本身。"""
        try:
            from ..core.auto_rating_worker import rerate_after_confirmation
            from ..paths import assets_dir
            assets = getattr(self.win, "assets", None) or assets_dir()
            return rerate_after_confirmation(self.lib, photo_id, assets)
        except Exception:
            return None

    def _confirm(self, item: dict, combo: QComboBox):
        code = combo.currentData()
        if code:
            # 确认的是当前行时, 记下「原来下一张」的记录id——refresh重建
            # 后按它重新定位当前行(已是最后一张则落到新的最后一行, 2026-
            # 12-13 WP-S)。确认其他行(鼠标)不动当前行。
            if item["record_id"] == self._cur_id:
                ids = [r["item"]["record_id"] for r in self._rows]
                i = ids.index(item["record_id"])
                self._relocate = (ids[i + 1],) if i + 1 < len(ids) else (None,)
            self.lib.set_confirmed(item["record_id"], code)
            # P1-1 冻结基线: 物种确认后触发完整上下文建议星重算
            self._rerate_after_confirm(item["photo_id"])
            self._drop_row(item["record_id"])
            if self.win is not None:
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
                t("这张照片还有其他识别记录。只删除这一条低把握记录吗？\n"
                  "（「不是鸟」整张移到未识别只适用于单鸟照片）",
                  "This photo has other records. Delete only this "
                  "low-confidence one?\n(\"Not a bird\" (whole photo) only "
                  "applies to single-bird photos)"),
                defaultButton=QMessageBox.No)
            if r == QMessageBox.StandardButton.Yes:
                self.lib.remove_record(item["record_id"])
                self._drop_row(item["record_id"])
                self.win.library_changed.emit()
            return
        r = QMessageBox.question(
            self, t("移到「未识别」", "Move to Unidentified"),
            t("确认这张照片里没有鸟？\n它会从「待复核」移到「未识别」，"
              "以后仍可重新识别或手工标注。",
              "No bird in this photo?\nIt will move from \"Pending review\" "
              "to \"Unidentified\"; you can still re-identify or annotate "
              "it later."),
            QMessageBox.Yes | QMessageBox.No,
            defaultButton=QMessageBox.No)
        if r == QMessageBox.StandardButton.Yes:
            self.lib.mark_not_bird(item["photo_id"])
            self._drop_row(item["record_id"])
            self.win.library_changed.emit()

    def _view(self, item: dict):
        from .viewer import open_photo_viewer
        open_photo_viewer(self.lib, self.win, item["photo_id"],
                          [item["photo_id"]], owner=self.win,
                          on_closed=self.refresh)
