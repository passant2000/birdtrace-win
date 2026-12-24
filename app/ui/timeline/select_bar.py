# -*- coding: utf-8 -*-
"""时间线多选(c8): 多选工具条+快捷键+打星三态/隔离区/重识别/移除/挂点/
加入作品集/按日期选择等批量操作(1.0冲刺①+⑨)。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox,
                               QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout,
                               QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox,
                               QPushButton,
                               QVBoxLayout, QWidget)

from ...i18n import t, sname
from ..confirm import ask_yes_no
from ... import theme
from ...core import prefs, rating_sync
from ...media import ensure_thumbnail
from ...theme.widgets import (PhotoGridItem, grid_tile_of, ThemedDateEdit,
                              FlowLayout, make_menu, mark_menu_button)


class _CollectionPickPopup(QDialog):
    """P2-13: 「加入作品集」弹出选择器——带搜索 + 可滚动完整列表。

    旧实现是菜单里只列前 12 个作品集(cols[:12]), 超过 12 个的只能手打
    名字新建。这里复用 tag_pick_dialog 的完整列表思路: 列出全部作品集,
    搜索框按名称过滤, QListWidget 自带滚动; 选中即返回 id, 「新建作品集…」
    仍走原 _apply_collection(None, ids)。
    """

    def __init__(self, parent, cols: list[dict], n_photos: int):
        super().__init__(parent, Qt.Popup)
        self.setObjectName("CollectionPickPopup")
        self.chosen_id = None
        self.wants_new = False
        self._cols = list(cols)
        self.setFixedWidth(320)
        self.setStyleSheet(
            f"QDialog#CollectionPickPopup{{background:{theme.CARD};"
            f"border:1px solid {theme.CARD_BORDER};border-radius:12px;}}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        title = QLabel(t(
            f"加入 {n_photos} 张到作品集",
            f"Add {n_photos} photo(s) to a collection"))
        title.setStyleSheet(
            f"font-size:13px;font-weight:700;color:{theme.LABEL};"
            "background:transparent;")
        lay.addWidget(title)
        self.search = QLineEdit()
        self.search.setPlaceholderText(t("搜索作品集…", "Search collections…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        self.search.returnPressed.connect(self._choose_current)
        lay.addWidget(self.search)
        self.listw = QListWidget()
        self.listw.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.listw.setMinimumHeight(min(64, max(48, len(self._cols) * 32)))
        self.listw.setFixedHeight(min(260, max(48, len(self._cols) * 34 + 6)))
        for c in self._cols:
            it = QListWidgetItem(f"{c['name']} ({c['n']})")
            it.setData(Qt.UserRole, c["id"])
            self.listw.addItem(it)
        self.listw.itemClicked.connect(self._choose)
        self.listw.itemActivated.connect(self._choose)
        lay.addWidget(self.listw)
        self.empty_lab = QLabel()
        self.empty_lab.setObjectName("Hint")
        self.empty_lab.setWordWrap(True)
        lay.addWidget(self.empty_lab)
        self.new_btn = QPushButton(t("新建作品集…", "New collection…"))
        self.new_btn.setCursor(Qt.PointingHandCursor)
        self.new_btn.clicked.connect(self._choose_new)
        lay.addWidget(self.new_btn)
        self._apply_filter("")
        if self._cols:
            self.search.setFocus()
        else:
            self.new_btn.setFocus()

    def _apply_filter(self, text: str):
        q = (text or "").strip().lower()
        shown = 0
        for i in range(self.listw.count()):
            it = self.listw.item(i)
            ok = (not q) or (q in (it.text() or "").lower())
            it.setHidden(not ok)
            if ok:
                shown += 1
        if shown:
            for i in range(self.listw.count()):
                if not self.listw.item(i).isHidden():
                    self.listw.setCurrentRow(i)
                    break
        if q and not shown:
            self.empty_lab.setText(t("没有匹配的作品集",
                                     "No matching collections"))
        else:
            self.empty_lab.setText(t("还没有作品集，点下方新建。",
                                     "No collections yet — create one below."))
        self.empty_lab.setVisible(bool(self._cols) and shown == 0
                                  or not self._cols)

    def _choose_current(self):
        it = self.listw.currentItem()
        if it is not None and not it.isHidden():
            self._choose(it)

    def _choose(self, item: QListWidgetItem):
        self.chosen_id = item.data(Qt.UserRole)
        self.accept()

    def _choose_new(self):
        self.wants_new = True
        self.accept()


def _writeback_counts_text(ok: int, skipped: int, unprocessed: int,
                           failed: int = 0) -> str:
    """P2-17: 写回完成/未完成统一计数文案: 成功 X / 跳过 Y / 未处理 Z
    (有失败时在末尾补「失败 F」; 取消后未轮到的照片计入未处理)。"""
    parts = [
        t(f"成功 {ok}", f"Succeeded {ok}"),
        t(f"跳过 {skipped}", f"Skipped {skipped}"),
        t(f"未处理 {unprocessed}", f"Unprocessed {unprocessed}"),
    ]
    if failed:
        parts.append(t(f"失败 {failed}", f"Failed {failed}"))
    return " / ".join(parts)


class SelectBarMixin:
    """SelectBarMixin(c8自timeline_page纯搬家)。WP-TL(2026-12-13):
    工具条按使用频率重排(TL6), 右键菜单(TL4), 批量改鸟种, 星级写回(TL7),
    标记/星级接入撤销通知弹窗(TL2), 过片入口(TL3)。"""

    def _setup_shortcuts(self):
        """选片快捷键(1.0冲刺①+⑨): 1~5打星/0清星,
        K保留/P待定/X拒绝/U清除, Ctrl+Z撤销上一步(TL2)——只在多选模式
        且有选中时生效(handler自查 _select_mode/_selected/isVisible,
        时间线页无文本输入框, 单键不与任何输入冲突)。"""
        from PySide6.QtGui import QKeySequence, QShortcut
        acts = {"k": lambda: self._mark_apply("keep"),
                "p": lambda: self._mark_apply("pending"),
                "x": lambda: self._mark_apply("reject"),
                "u": lambda: self._mark_apply(""),
                "0": lambda: self._rate_apply(0)}
        acts.update({str(i): (lambda _n=i: self._rate_apply(_n))
                     for i in range(1, 6)})
        for k, fn in acts.items():
            sc = QShortcut(QKeySequence(k), self)
            sc.activated.connect(fn)
        sc = QShortcut(QKeySequence("Ctrl+Z"), self)
        sc.activated.connect(self._undo_shortcut)

    def _undo_shortcut(self):
        """Ctrl+Z(TL2): 仅多选模式动作(弹窗上的「撤销」按钮不受此限)。"""
        if not self._select_mode or not self.isVisible():
            return
        self._undo_last_mark()

    def _sel_date_range(self):
        """当前树点击节点→(d1,d2); 未点/杂项节点→None(回落今天)。"""
        key = self._chips_key
        if not key:
            return None
        if "|" in key:                 # 日
            d = "-".join(key.split("|", 1))
            return (d, d)
        if len(key) == 7 and key[4] == "-":   # 月
            import calendar
            y, m = key.split("-")
            return (f"{key}-01",
                    f"{key}-{calendar.monthrange(int(y), int(m))[1]:02d}")
        if len(key) == 4 and key.isdigit():   # 年
            return (f"{key}-01-01", f"{key}-12-31")
        return None

    def _add_to_collection(self):
        self._add_to_collection_ids(self._require_selection_ids(), self.col_btn)

    def _add_to_collection_ids(self, ids, anchor):
        """按ids弹出「加入作品集」选择器(TL4拆出的内核; 原槽读选区后调它,
        右键菜单也走这里)。anchor=弹出锚定控件。
        P2-13: 由旧菜单只列前 12 个改为可搜索/可滚动的完整列表。"""
        ids = self._existing_ids(ids)
        if not ids:
            return
        cols = self.lib.collections_list()
        anchor_w = anchor if isinstance(anchor, QWidget) else self
        popup = _CollectionPickPopup(anchor_w, cols, len(ids))
        try:
            pos = anchor_w.mapToGlobal(anchor_w.rect().bottomLeft())
        except RuntimeError:
            from PySide6.QtGui import QCursor
            pos = QCursor.pos()
        scr = QApplication.screenAt(pos)
        if scr is not None:
            ag = scr.availableGeometry()
            if pos.y() + popup.height() > ag.bottom():
                pos.setY(max(ag.top(),
                             anchor_w.mapToGlobal(anchor_w.rect().topLeft()).y()
                             - popup.height()))
            if pos.x() + popup.width() > ag.right():
                pos.setX(max(ag.left(), ag.right() - popup.width()))
        popup.move(pos)
        popup.exec()
        if popup.wants_new:
            self._apply_collection(None, ids)
        elif popup.chosen_id is not None:
            self._apply_collection(popup.chosen_id, ids)

    def _apply_collection(self, col_id, ids):
        ids = self._existing_ids(ids)
        if not ids:
            return
        from PySide6.QtWidgets import QInputDialog
        if col_id is None:
            name, ok = QInputDialog.getText(
                self, t("新建作品集", "New collection"),
                t("作品集名称：", "Collection name:"))
            if not ok or not name.strip():
                return
            col_id = self.lib.collection_create(name)
        name = next((c["name"] for c in self.lib.collections_list()
                     if c["id"] == col_id), "?")
        mem = self.lib.collection_photos_of(col_id)
        self.lib.collection_set_photos(col_id, mem + ids)
        n_added = len([i for i in ids if i not in mem])
        QMessageBox.information(
            self, t("加入作品集", "Add to collection"),
            t(f"已把 {n_added} 张加入「{name}」。",
              f"Added {n_added} photo(s) to {name}."))

    # ---------- 多选模式(模块五: 四态状态机) ----------
    # 四态: 普通浏览(browse) / 正在选择(selecting) / 已完成选择(completed) /
    # 已取消选择(cancelled)。选择模式(_select_mode)与选区是否有效(_selected)
    # 是两个独立状态: 完成后模式关闭但选区保留, 批量操作仍可用。

    def _sel_state(self) -> str:
        """当前选择状态(四态之一)。"""
        if self._select_mode:
            return "selecting"
        if self._selected:
            return "completed"
        return "cancelled" if getattr(self, "_sel_cancelled", False) else "browse"

    def _has_valid_selection(self) -> bool:
        """有效选区 = 选区非空。明确不以 _select_mode 为条件: 完成选择后
        _select_mode=False 但选区仍有效, 批量操作必须仍可用。"""
        return len(self._selected) > 0

    def _hint_need_selection(self):
        """空选点击批量操作: 给轻提示, 不再静默 return。"""
        try:
            from ..notify_popup import NotifyPopup
            NotifyPopup.show(self.win, t("请先选择照片", "Select photos first"),
                             ms=2500)
        except Exception:
            try:
                QApplication.beep()
            except Exception:
                pass

    def _toast_done(self, text: str, ms: int = 3000):
        """R6/K10: 结构类批量操作成功后的不抢焦点提示条(3 秒)。"""
        try:
            from ..notify_popup import NotifyPopup
            NotifyPopup.show(self.win, text, ms=ms)
        except Exception:
            pass

    def _require_selection_ids(self) -> list[int]:
        """批量操作入口取有效选区; 空选时给轻提示。"""
        ids = self._valid_selected_ids()
        if not ids:
            self._hint_need_selection()
        return ids

    def _sync_selection_view(self, rebuild: bool = True):
        """状态切换强制同步: 遍历已物化 _grid_items 更新高亮 + _sync_sel_ui()
        + 强制重建(连拍折叠/筛选视图随模式切换变化, 不能靠数据签名门跳过)。"""
        for pid, it in list(getattr(self, "_grid_items", {}).items()):
            try:
                it.set_selected(pid in self._selected)
            except RuntimeError:
                pass       # 僵尸控件(重建间隙)忽略
        self._sync_sel_ui()
        if rebuild:
            self.refresh(force=True)

    def _enter_select(self):
        """进入选择模式: 开始一个全新的空选区(不继承上次完成/取消的集合)。"""
        self._select_mode = True
        self._selected.clear()
        self._anchor_id = None
        self._sel_cancelled = False
        self.select_btn.setText(t("选择中…", "Selecting…"))
        self._sync_selection_view(rebuild=True)

    def _complete_select(self):
        """完成选择: 结束选择操作, 但保留已选集合供批量操作消费。"""
        self._select_mode = False
        self._anchor_id = None
        self._sel_cancelled = False
        self.select_btn.setText(t("选择", "Select"))
        self._sync_selection_view(rebuild=True)

    def _cancel_select(self):
        """取消选择: 清空选区, 回到普通浏览(已取消选择态)。"""
        self._select_mode = False
        self._selected.clear()
        self._anchor_id = None
        self._sel_cancelled = True
        self.select_btn.setText(t("选择", "Select"))
        self._sync_selection_view(rebuild=True)

    def _toggle_select(self):
        """头部「选择」按钮: 未选择→进入(新空选区); 正在选择→完成(保留选区)。
        取消选择是独立动作(_cancel_select), 不再与「完成」共用。"""
        if self._select_mode:
            self._complete_select()
        else:
            self._enter_select()

    def _finish_batch_selection(self, success: bool):
        """批量操作结束后的选区规则(模块五):
        成功 → 清空选区、退出选择模式、恢复普通浏览;
        取消/失败 → 由调用方直接 return, 保留选区允许检查/重试。"""
        if not success:
            return
        self._select_mode = False
        self._selected.clear()
        self._anchor_id = None
        self._sel_cancelled = False
        self.select_btn.setText(t("选择", "Select"))
        self._sync_selection_view(rebuild=True)

    def _all_selected(self) -> bool:
        """「全选/全不选」按钮的判定: 筛选生效=当前选中已覆盖全部可见
        照片(可见范围之外的残留旧选择不算数, 2026-12-13修); 无筛选=
        选中数达到整个图库(旧行为)。"""
        if self._view_narrowed:
            return self._selected >= self._visible_ids
        return len(self._selected) >= self.lib.photo_count()

    # ---------- BT-SELECT-001: 选择集有效性/隐藏项提示 ----------

    def _existing_ids(self, ids) -> list[int]:
        """过滤出仍在 photos 表中的 ID（保持输入顺序，重复 ID 去重）。"""
        want: list[int] = []
        seen: set[int] = set()
        for raw in ids or []:
            try:
                pid = int(raw)
            except (TypeError, ValueError):
                continue
            if pid not in seen:
                seen.add(pid)
                want.append(pid)
        if not want:
            return []
        have: set[int] = set()
        for i in range(0, len(want), 500):
            chunk = want[i:i + 500]
            q = ",".join("?" * len(chunk))
            have |= {r["id"] for r in self.lib.conn.execute(
                f"SELECT id FROM photos WHERE id IN ({q})", chunk)}
        return [pid for pid in want if pid in have]

    def _prune_selected(self) -> int:
        """按当前有效照片 ID 清理失效选择（其他页移除照片后残留）。返回清除数。"""
        if not self._selected:
            return 0
        valid = set(self._existing_ids(sorted(self._selected)))
        stale = set(self._selected) - valid
        if not stale:
            return 0
        self._selected &= valid
        if self._anchor_id in stale:
            self._anchor_id = None
        for pid in stale:
            it = self._grid_items.get(pid)
            if it is not None:
                try:
                    it.set_selected(False)
                except RuntimeError:
                    pass
        return len(stale)

    def _valid_selected_ids(self) -> list[int]:
        """批量操作前再过滤一次失效 ID，并同步选区计数/UI。"""
        if self._prune_selected():
            self._sync_sel_ui()
        return sorted(self._selected)

    def _hidden_selected_count(self) -> int:
        """有效但被当前筛选隐藏的已选照片数（拍板 5.7：保留并提示）。"""
        visible = getattr(self, "_visible_ids", None)
        if visible is None:
            return 0
        return len(self._selected - set(visible))

    def _batch_scope_note(self) -> str:
        h = self._hidden_selected_count()
        if not h:
            return ""
        return t(f"\n\n注意：选区中有 {h} 张为当前筛选下的隐藏项，也会一并处理。",
                 f"\n\nNote: {h} selected photo(s) are hidden by the current "
                 "filter and will be processed too.")

    def _select_all(self):
        if self._view_narrowed:
            # 筛选生效: 只选当前筛选出的照片——此前任何筛选下「全选」
            # 都是整个图库, 接着按X会把全库标成拒绝(2026-12-13修)。
            # 选中已覆盖全部可见片才算"已全选"翻成清空; 否则把残留的
            # 旧选择整个替换成可见集
            ids = sorted(self._visible_ids)
            if self._selected >= set(ids):
                self._selected.clear()
            else:
                self._selected = set(ids)
        else:
            ids = [r["id"] for r in self.lib.conn.execute(
                "SELECT id FROM photos ORDER BY id")]
            if len(self._selected) >= len(ids):
                self._selected.clear()
            else:
                self._selected = set(ids)
        self._anchor_id = None
        # 数据签名没变, refresh会跳过重建——选中态必须就地更新到网格项
        # (曾靠refresh重绘, 签名跳过后全选点了没反应)
        for pid, it in self._grid_items.items():
            try:
                it.set_selected(pid in self._selected)
            except RuntimeError:
                pass   # 僵尸控件(重建间隙)忽略
        self._sync_sel_ui()

    def _adoptable_selected_ids(self) -> list[int]:
        """当前选区里可采纳建议星的 id（auto_rating 1–3 且 rating=0）。

        口径复用 db.ADOPTABLE_AUTO_RATING_SQL（与 lib.adoptable_auto_rating_ids
        同义，这里按 500 分块以避开 SQLite 参数上限）；不缓存结果：显示
        张数与执行批量采纳都以库内当前值为准。"""
        ids = sorted(self._selected)
        if not ids:
            return []
        from ...db import ADOPTABLE_AUTO_RATING_SQL
        out: list[int] = []
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            q = ",".join("?" * len(chunk))
            out.extend(int(r["id"]) for r in self.lib.conn.execute(
                f"SELECT id FROM photos WHERE id IN ({q}) AND "
                f"{ADOPTABLE_AUTO_RATING_SQL} ORDER BY id", chunk))
        return out

    def _sync_sel_ui(self):
        n = len(self._selected)
        hidden = self._hidden_selected_count()
        has_sel = self._has_valid_selection()
        selecting = bool(self._select_mode)
        # 工具条: 选择中或已完成选择(选区保留)都可见; 取消/普通浏览隐藏
        self.sel_bar.setVisible(bool(selecting or has_sel))
        self._sync_sel_hint()
        # R6/C-26: 选择中「已选 N 张」; 已完成选择(选区保留)「已选 N 张 · 选区已保留」
        if selecting or not has_sel:
            self.sel_count.setText(t(f"已选 {n} 张", f"{n} selected"))
        else:
            self.sel_count.setText(t(
                f"已选 {n} 张 · 选区已保留", f"{n} selected · kept"))
        lbl = getattr(self, "sel_hidden_lbl", None)
        if lbl is not None:
            if hidden:
                lbl.setText(t(f"隐藏项 {hidden} 张", f"{hidden} hidden"))
                lbl.setVisible(True)
            else:
                lbl.setText("")
                lbl.setVisible(False)
        # R6/C-27: 头部「选择」按钮文字与 tooltip 随三态(选择中/已完成/普通)
        sb = getattr(self, "select_btn", None)
        if sb is not None:
            if selecting:
                sb.setText(t("选择中…", "Selecting…"))
                sb.setToolTip(t(
                    "点这里结束选择并保留选区",
                    "Click to finish selecting and keep the selection"))
            elif has_sel:
                sb.setText(t("选择", "Select"))
                sb.setToolTip(t(
                    "重新开始选择会清空当前保留的选区",
                    "Starting again clears the kept selection"))
            else:
                sb.setText(t("选择", "Select"))
                sb.setToolTip("")
        # 批量操作按钮: 「有效选区 AND 选中数量 > 0」, 不依赖 _select_mode
        for attr in ("spot_btn", "selshare_btn", "auto_rerate_btn", "rm_btn",
                     "species_btn", "cull_sel_btn", "mark_btn", "col_btn",
                     "quar_btn"):
            btn = getattr(self, attr, None)
            if btn is not None:
                btn.setEnabled(has_sel)
        # P1-8: 「更多▾」里的「采纳所选建议星（N）」——N=选区里真正符合
        # 采纳条件的张数（建议 1–3★ 且尚未评星；绝不覆盖已有人工星）。
        act = getattr(self, "adopt_sel_act", None)
        if act is not None:
            adopt_n = len(self._adoptable_selected_ids()) if has_sel else 0
            act.setText(t(f"采纳所选建议星（{adopt_n}）",
                          f"Adopt suggested stars ({adopt_n})"))
            act.setEnabled(bool(has_sel and adopt_n > 0))
            if has_sel and adopt_n == 0:
                tip = t(
                    "所选照片里没有可采纳的建议星（只采纳建议 1–3★ 且尚无"
                    "人工星的照片，不会覆盖已有人工星）",
                    "No adoptable suggested stars in the selection (only "
                    "1–3★ suggestions on photos with no manual rating are "
                    "adopted; manual ratings are never overwritten)")
            elif has_sel:
                tip = t(
                    f"把所选里 {adopt_n} 张可采纳的建议星写入人工星级"
                    "（只作用建议 1–3★ 且尚未评星的照片，绝不覆盖已有人工"
                    "星；完成后可撤销）",
                    f"Adopt suggested stars for the {adopt_n} eligible "
                    "selected photo(s) (only 1–3★ suggestions on unrated "
                    "photos; manual ratings are never overwritten; undoable)")
            else:
                tip = t(
                    "把所选里可采纳的建议星写入人工星级（只作用建议 1–3★ "
                    "且尚未评星的照片，绝不覆盖已有人工星）",
                    "Adopt suggested stars for the selection (only 1–3★ "
                    "suggestions on unrated photos; manual ratings are never "
                    "overwritten)")
            act.setToolTip(tip)
        # 会改变选区的控件只在「正在选择」态可用——已完成选择后不得误改集合
        if hasattr(self, "all_btn"):
            self.all_btn.setEnabled(selecting)
            self.all_btn.setText(
                t("全不选", "Deselect all") if self._all_selected()
                else t("全选", "Select all"))
        if hasattr(self, "date_btn"):
            self.date_btn.setEnabled(selecting)
        if hasattr(self, "done_btn"):
            self.done_btn.setEnabled(selecting)
            # R6/C-25: 结束选择 tooltip 带当前张数
            self.done_btn.setToolTip(t(
                f"结束选择并保留这 {n} 张，接着用下面的按钮批量操作；"
                "「取消选择」才会清空",
                f"Finish selecting and keep these {n} photos for the batch "
                "actions below; “Cancel selection” clears them"))
        if hasattr(self, "cancel_sel_btn"):
            self.cancel_sel_btn.setEnabled(bool(selecting or has_sel))

    def _sync_sel_hint(self):
        """P2-11: 第 1 行快捷键提示在窄窗口下让位(约 860 宽时第 1 行已
        刚好排满, 再加提示会把退出按钮组挤到第二行)。宽窗口显示。"""
        hint = getattr(self, "sel_hint", None)
        if hint is None:
            return
        inner_w = self.width() - 56 - 32   # 页面左右28 + 卡左右16
        hint.setVisible(bool(self.sel_bar.isVisible()) and inner_w >= 730)

    def _on_item_click(self, pid: int, item=None, group_ids=None, ev=None):
        # TL4(2026-12-13): 连拍封面右键=组级菜单在最前, 分隔线后追加同一套
        # 单项菜单(作用于封面那张); 其余缩略图直接弹单项菜单
        if ev is not None and getattr(ev, "button", None) is not None                 and ev.button() == Qt.RightButton:
            from ..burst_actions import make_group_menu
            try:
                shown = make_group_menu(self.lib, self.win, pid, self,
                                        ev.globalPos(),
                                        single_fill=self._fill_single_ctx_menu)
            except RuntimeError:
                pass    # 僵尸控件(重建间隙): 与旧行为一致直接吞掉
            else:
                if not shown:
                    self._show_context_menu(pid, ev.globalPos())
            return
        if self._select_mode:
                # Shift+click: 以上次点击为锚点, 按显示顺序选中头尾之间全部
            # (2026-11-03用户要求); 锚点无效时退化为普通点击。
            if (QApplication.keyboardModifiers() & Qt.ShiftModifier) \
                    and self._anchor_id in self._order_ids \
                    and pid in self._order_ids:
                self._select_range(self._anchor_id, pid)
                return
            # 就地翻转选中态, 不重建网格(重建会让快速连点落在已删除控件上)
            if pid in self._selected:
                self._selected.discard(pid)
            else:
                self._selected.add(pid)
            self._anchor_id = pid
            if item is not None:
                item.set_selected(pid in self._selected)
            self._sync_sel_ui()
        else:
            if group_ids:
                # 连拍封面: 在组内左右翻看(0.8-③"展开看全组")
                self._open(pid, list(group_ids))
                return
            # P0-1: 翻页列表=当前可见顺序(与过片入口 TL3 同口径), 保留
            # 当前筛选/日期/鸟种/排序上下文; pid 不在可见集(兜底)只开单张
            order = list(getattr(self, "_visible_order", []) or [])
            ids = order if pid in order else [pid]
            self._open(pid, ids)

    def _select_range(self, anchor: int, target: int):
        """选中显示顺序上 anchor..target 之间(含两端)的全部照片。"""
        if anchor not in self._order_ids or target not in self._order_ids:
            return
        i1 = self._order_ids.index(anchor)
        i2 = self._order_ids.index(target)
        lo, hi = (i1, i2) if i1 <= i2 else (i2, i1)
        for _pid in self._order_ids[lo:hi + 1]:
            self._selected.add(_pid)
            it = self._grid_items.get(_pid)
            if it is not None:
                try:
                    it.set_selected(True)
                except RuntimeError:
                    pass       # 僵尸控件(重建间隙)忽略
        self._sync_sel_ui()

    @staticmethod

    def _iso_date(taken_at) -> str:
        """拍摄时间 → "YYYY-MM-DD"(兼容EXIF冒号与ISO格式); 无效返回""。"""
        s = (taken_at or "")[:10]
        if len(s) >= 10 and s[4] in ":-":
            return s.replace(":", "-")
        return ""

    def _select_by_date(self):
        """按拍摄日期范围选择(可追加)。日期上下限取自当前库内照片。"""
        from PySide6.QtCore import QDate

        dates = sorted(d for d in self._iso_dates.values() if d)
        if not dates:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(t("按日期选择", "Select by date"))
        form = QFormLayout(dlg)
        lo = QDate.fromString(dates[0], "yyyy-MM-dd")
        hi = QDate.fromString(dates[-1], "yyyy-MM-dd")
        # ThemedDateEdit: 弹层年份/月份下拉一点直达+主题配色
        # (QDateEdit原生日历导航栏深色主题下配色不跟随, 用户2026-11-05)
        ed_from = ThemedDateEdit(hi)
        ed_to = ThemedDateEdit(hi)
        for ed in (ed_from, ed_to):
            ed.setDateRange(lo, hi)
        form.addRow(t("从", "From"), ed_from)
        form.addRow(t("到", "To"), ed_to)
        chk = QCheckBox(t("追加到当前选择", "Add to current selection"))
        form.addRow(chk)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QDialog.Accepted:
            return
        d1 = ed_from.date().toString("yyyy-MM-dd")
        d2 = ed_to.date().toString("yyyy-MM-dd")
        if d1 > d2:
            d1, d2 = d2, d1
        self._select_date_range(d1, d2, append=chk.isChecked())

    # ---------- 选择集重评(模块二 P1-6) ----------

    def _batch_rerate_auto_rating(self):
        """选择集重评入口(多选工具条): 先展示完整关联闭包的影响范围
        (受影响照片数/物种池数/连拍组数), 确认后全池重算建议星。

        闭包含义/计算在 lib.auto_rating_closure(物种池+连拍组传递闭包);
        重算只写 auto_rating/auto_reason, 人工 rating/pick 保持原值。"""
        ids = self._require_selection_ids()
        if not ids:
            return
        try:
            closure = self.lib.auto_rating_closure(ids)
        except Exception as exc:
            QMessageBox.warning(
                self, t("重新自动评星", "Re-rate suggested stars"),
                t(f"计算影响范围失败：{exc}", f"Failed to compute scope: {exc}"))
            return
        n_photos = len(closure.get("photo_ids") or [])
        n_species = len(closure.get("species") or [])
        n_groups = len(closure.get("groups") or [])
        if not n_photos:
            return

        def _skip_reasons_text(sr) -> str:
            sr = sr if isinstance(sr, dict) else {}
            parts = []
            if int(sr.get("video") or 0):
                n = int(sr["video"])
                parts.append(t(f"视频 {n} 张", f"{n} video(s)"))
            if int(sr.get("no_species") or 0):
                n = int(sr["no_species"])
                parts.append(t(f"未确认物种 {n} 张",
                               f"{n} unidentified species"))
            if int(sr.get("missing_metrics") or 0):
                n = int(sr["missing_metrics"])
                parts.append(t(f"缺少自动评星指标 {n} 张",
                               f"{n} missing auto-rating metrics"))
            sep = t("、", ", ")
            return sep.join(parts)

        # 确认框先只读预演(不写库): 闭包总数/参与重算/预计改写/跳过(原因)
        preview = None
        try:
            preview = self.lib.rerate_auto_rating(ids, dry_run=True)
        except Exception:
            preview = None
        msg = t(
            f"重新自动评星将影响 {n_photos} 张照片，"
            f"涉及 {n_species} 个物种池、{n_groups} 个连拍组。\n\n",
            f"Re-rating suggested stars will affect {n_photos} photo(s), "
            f"covering {n_species} species pool(s) and {n_groups} burst "
            "group(s).\n\n")
        if isinstance(preview, dict):
            p_total = int(preview.get("closure_total", n_photos) or 0)
            p_done = int(preview.get("processed", 0) or 0)
            p_upd = int(preview.get("updated", 0) or 0)
            p_skip = int(preview.get("skipped", 0) or 0)
            sr = preview.get("skipped_reasons") or {}
            if p_skip:
                reasons = _skip_reasons_text(sr)
                skip_part = t(f"跳过 {p_skip} 张（{reasons}）",
                              f"skip {p_skip} ({reasons})")
            else:
                skip_part = t("跳过 0 张（无）",
                              "skip 0 (none)")
            msg += t(
                f"闭包总数 {p_total} 张：参与重算 {p_done} 张，"
                f"预计改写 {p_upd} 张，{skip_part}。\n\n",
                f"Closure total: {p_total}; to re-score: {p_done}; "
                f"expected updates: {p_upd}; {skip_part}.\n\n")
            n_miss = int(sr.get("missing_metrics") or 0)
            if n_miss:
                msg += t(
                    f"其中 {n_miss} 张缺少自动评星指标，无法重算，需补算。\n\n",
                    f"{n_miss} of them lack auto-rating metrics and cannot be "
                    "re-scored; backfill is required.\n\n")
        else:
            msg += t(
                "重算时会跳过视频、未确认物种和缺少自动评星指标的照片"
                "（缺少指标的照片需补算）。\n\n",
                "Video, unidentified-species and photos lacking auto-rating "
                "metrics are skipped (those missing metrics need backfill)."
                "\n\n")
        msg += t(
            "将对上述物种池和连拍组内的全部照片，按已存储的指标统一重算"
            "建议星（auto_rating）；只更新建议星，不会改动人工星级和"
            "保留/拒绝标记。\n\n继续吗？",
            "All photos in those pools and groups are re-scored from their "
            "stored metrics; only suggested stars (auto_rating) change — "
            "manual ratings and keep/reject flags stay untouched."
            "\n\nContinue?")
        # 缺指标(需补算)时提供「去补算…」入口; 参与重算为 0 张时不再给
        # 无效的「继续」按钮(点了也白点), 只留 去补算 / 取消。
        n_miss_q = 0
        p_done_q = -1      # -1=预演失败未知(沿用原 继续/取消 问答)
        if isinstance(preview, dict):
            p_done_q = int(preview.get("processed", 0) or 0)
            n_miss_q = int((preview.get("skipped_reasons") or {}).get(
                "missing_metrics") or 0)
        if n_miss_q > 0:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Question)
            box.setWindowTitle(t("重新自动评星", "Re-rate suggested stars"))
            box.setText(msg)
            btn_backfill = box.addButton(
                t("去补算…", "Backfill…"), QMessageBox.AcceptRole)
            btn_go = None
            if p_done_q != 0:
                btn_go = box.addButton(
                    t("继续重算", "Re-score now"), QMessageBox.AcceptRole)
            btn_cancel = box.addButton(t("取消", "Cancel"),
                                       QMessageBox.RejectRole)
            box.setDefaultButton(btn_cancel)
            box.exec()
            clicked = box.clickedButton()
            if clicked is btn_backfill:
                self._go_auto_rating_backfill()
                return
            if btn_go is None or clicked is not btn_go:
                return
        elif QMessageBox.question(
                self, t("重新自动评星", "Re-rate suggested stars"), msg,
                QMessageBox.Yes | QMessageBox.No,
                defaultButton=QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            res = self.lib.rerate_auto_rating(ids)
        except Exception as exc:
            try:
                from ..notify_popup import NotifyPopup
                NotifyPopup.show(self.win, t(
                    f"重新自动评星失败：{exc}（未修改任何记录）",
                    f"Re-rating failed: {exc} (nothing changed)"), ms=4000)
            except Exception:
                pass
            return
        # 批量操作成功 → 清空选区、恢复普通浏览(不残留旧集合);
        # 建议星不在 _data_sig 签名里, 强制重建保证角标/筛选立刻更新
        self._finish_batch_selection(True)
        if self.win is not None and hasattr(self.win, "library_changed"):
            try:
                self.win.library_changed.emit()
            except Exception:
                pass
        total_c = int(res.get("closure_total", len(res.get("photo_ids") or []))
                      or 0)
        processed = int(res.get("processed", 0) or 0)
        updated = int(res.get("updated", 0) or 0)
        skipped = int(res.get("skipped", 0) or 0)
        sr = res.get("skipped_reasons") or {}
        if skipped:
            reasons = _skip_reasons_text(sr)
            skip_part = t(f"跳过 {skipped} 张（{reasons}）",
                          f"skipped {skipped} ({reasons})")
        else:
            skip_part = t("跳过 0 张（无）", "skipped 0 (none)")
        if updated == 0:
            txt = t(
                f"重新自动评星完成：闭包总数 {total_c} 张，"
                f"重算 {processed} 张，建议星结果无变化；{skip_part}。",
                f"Re-rating finished: closure total {total_c}; "
                f"re-scored {processed} photo(s); suggested stars unchanged; "
                f"{skip_part}.")
        else:
            txt = t(
                f"重新自动评星完成：闭包总数 {total_c} 张，"
                f"参与重算 {processed} 张，改写 {updated} 张；{skip_part}。",
                f"Re-rating finished: closure total {total_c}; "
                f"re-scored {processed}, updated {updated}; {skip_part}.")
        n_miss = int(sr.get("missing_metrics") or 0)
        if n_miss:
            txt += "\n" + t(
                f"{n_miss} 张缺少自动评星指标，无法重算，需补算。",
                f"{n_miss} photo(s) lack auto-rating metrics and cannot be "
                "re-scored; backfill is required.")
        # R6/C-28: 结构类操作清空选区, 完成提示末尾写明
        txt += t("（选区已清除）", " (selection cleared)")
        try:
            from ..notify_popup import NotifyPopup
            NotifyPopup.show(self.win, txt, ms=5500)
        except Exception:
            pass

    def _batch_adopt_selected(self):
        """P1-8 批量采纳所选建议星（「更多▾」入口）。

        只采纳符合条件（auto_rating 1–3 且 rating=0）的照片，绝不覆盖已有
        人工星；调用 lib.adopt_auto_rating(photo_ids=...)（写库时再次校验
        采纳条件）。整批只入 MarkUndo 一步，可通过通知条「撤销」/Ctrl+Z
        一次还原；成功后清空选区并强制刷新网格角标/筛选。"""
        ids = self._require_selection_ids()
        if not ids:
            return
        adopt_ids = self._adoptable_selected_ids()
        if not adopt_ids:
            self._sync_sel_ui()
            self._adopt_none_toast()
            return
        # 撤销步：改库前入栈快照（旧 rating/pick/note）；采纳后按快照逐张
        # 还原。撤销标签按最多数的建议星取值（混合时仅影响标签文案）。
        from collections import Counter
        stars: list[int] = []
        for i in range(0, len(adopt_ids), 500):
            chunk = adopt_ids[i:i + 500]
            q = ",".join("?" * len(chunk))
            stars.extend(int(r["auto_rating"]) for r in self.lib.conn.execute(
                f"SELECT auto_rating FROM photos WHERE id IN ({q})", chunk))
        rep_star = Counter(stars).most_common(1)[0][0] if stars else 1
        mu = self._mark_undo()
        if mu is not None:
            mu.push_rating(adopt_ids, rep_star)
        try:
            n = self.lib.adopt_auto_rating(photo_ids=adopt_ids)
        except Exception as exc:
            if mu is not None:
                mu.discard_last(kind="rating", ids=adopt_ids)
            try:
                from ..notify_popup import NotifyPopup
                NotifyPopup.show(self.win, t(
                    f"采纳建议星失败：{exc}（未修改任何记录）",
                    f"Adopting suggested stars failed: {exc} "
                    "(nothing changed)"), ms=4000)
            except Exception:
                pass
            return
        if not n:
            if mu is not None:
                mu.discard_last(kind="rating", ids=adopt_ids)
            self._sync_sel_ui()
            self._adopt_none_toast()
            return
        # 成功：清空选区 + 强制重建（建议星/角标不在 _data_sig 里）
        self._finish_batch_selection(True)
        if self.win is not None and hasattr(self.win, "library_changed"):
            try:
                self.win.library_changed.emit()
            except Exception:
                pass
        skipped = max(0, len(ids) - n)
        txt = t(f"已采纳 {n} 张建议星",
                f"Adopted suggested stars for {n} photo(s)")
        if skipped:
            txt += t(f"（跳过 {skipped} 张：已有人工星或无可用建议）",
                     f" ({skipped} skipped: already rated or no suggestion)")
        txt += t("（选区已清除）", " (selection cleared)")
        try:
            from ..notify_popup import NotifyPopup
            if mu is not None:
                NotifyPopup.show(self.win, txt,
                                 action_text=t("撤销", "Undo"),
                                 action_fn=self._undo_last_mark)
            else:
                NotifyPopup.show(self.win, txt, ms=4500)
        except Exception:
            pass

    def _adopt_none_toast(self):
        """P1-8: 选区里没有可采纳建议星时的轻提示。"""
        try:
            from ..notify_popup import NotifyPopup
            NotifyPopup.show(self.win, t(
                "所选照片没有可采纳的建议星（只采纳建议 1–3★ 且尚未评星"
                "的照片，不会覆盖已有人工星）",
                "No adoptable suggested stars in the selection (only 1–3★ "
                "suggestions on unrated photos; manual ratings are never "
                "overwritten)"), ms=3500)
        except Exception:
            pass

    def _go_auto_rating_backfill(self):
        """「去补算…」: 切到设置页并弹出历史建议星补算确认框(选区保留)."""
        win = self.win
        if win is None:
            return
        fn_sw = getattr(win, "switch_to", None)
        if callable(fn_sw):
            try:
                fn_sw("settings")
            except Exception:
                pass
        pages = getattr(win, "pages", None)
        sp = pages.get("settings") if hasattr(pages, "get") else None
        fn = getattr(sp, "prompt_auto_rating_backfill", None)
        if callable(fn):
            try:
                fn()
            except Exception:
                pass

    def _select_date_range(self, d1: str, d2: str, append: bool = False):
        """选中拍摄日期在 [d1,d2] 的照片(字符串ISO日期可直接比较)。"""
        ids = [pid for pid, d in self._iso_dates.items()
               if d and d1 <= d <= d2]
        if not append:
            self._selected.clear()
            for it in self._grid_items.values():
                try:
                    it.set_selected(False)
                except RuntimeError:
                    pass
        for pid in ids:
            self._selected.add(pid)
            it = self._grid_items.get(pid)
            if it is not None:
                try:
                    it.set_selected(True)
                except RuntimeError:
                    pass
        self._anchor_id = None
        self._sync_sel_ui()
        if not ids:
            QApplication.beep()

    def _batch_share_sel(self):
        self._batch_share_ids(self._require_selection_ids())

    def _batch_share_ids(self, ids):
        """按ids逐张出分享卡(TL3/TL4拆出的内核; 原槽读选区后调它)。"""
        ids = self._existing_ids(ids)
        if not ids:
            return
        from ..batch_share_dialog import BatchShareDialog
        dlg = BatchShareDialog(self.lib, self.win, photo_ids=ids)
        dlg.exec()

    # ---------- 标记/隔离(1.0冲刺①+⑨culling) ----------
    # 快捷键只在多选模式且有选中时生效(单张打星走查看器); 就地更新
    # 网格角标避免整页重建(多选模式网格必全展开, _grid_items全覆盖)

    # ---------- 标记/星级应用(TL2撤销接入) + 撤销 ----------

    def _mark_undo(self):
        """MarkUndo单例(TL2): 一个图库一个实例(按图库缓存, 挂在模块里)。
        改库之前 push_*; 模块尚未就绪时返回None(静默跳过, 不打断打标)。"""
        try:
            from ...core.mark_undo import MarkUndo
        except ImportError:
            return None
        return MarkUndo.get(self.lib)

    def _mark_apply(self, pick: str):
        # 完成后 _select_mode=False 但选区仍有效: 批量菜单/快捷键照常可用
        if not self._selected or not self.isVisible():
            return
        ids = self._valid_selected_ids()
        if not ids:
            return
        hidden = self._hidden_selected_count()
        confirmed = set()
        if pick == "reject":
            from ..last_usable import confirm_last_usable, show_blocked
            ok, confirmed = confirm_last_usable(self, self.lib, ids)
            if not ok:
                return
        mu = self._mark_undo()
        if mu is not None:
            mu.push_pick(ids, pick)     # 改库之前入栈(TL2)
        try:
            if pick == "reject":
                res = self.lib.set_pick_checked(
                    ids, pick, confirmed_risks=confirmed)
                if not res.get("ok"):
                    if mu is not None:
                        mu.discard_last(kind="pick", ids=ids)
                    show_blocked(self, res.get("blocked") or [])
                    return
            else:
                self.lib.set_pick(ids, pick)
        except Exception as exc:
            if mu is not None:
                mu.discard_last(kind="pick", ids=ids)
            try:
                from ..notify_popup import NotifyPopup
                NotifyPopup.show(self.win, t(
                    f"标记失败：{exc}（未修改任何记录）",
                    f"Mark failed: {exc} (nothing changed)"), ms=4000)
            except Exception:
                pass
            return
        self._after_mark(pick=pick)
        if mu is not None:
            self._notify_marked(n=len(ids), pick=pick, mu=mu, hidden=hidden)

    def _rate_apply(self, n: int):
        # 同 _mark_apply: 以有效选区为准, 不要求处于选择模式(完成后可用)
        if not self._selected or not self.isVisible():
            return
        ids = self._valid_selected_ids()
        if not ids:
            return
        hidden = self._hidden_selected_count()
        mu = self._mark_undo()
        if mu is not None:
            mu.push_rating(ids, n)      # 改库之前入栈(TL2)
        # TL7: 打星统一走 rating_sync(设置里开了写回时顺带写进照片文件)
        try:
            rating_sync.set_rating(self.lib, ids, n)
        except Exception as exc:
            if mu is not None:
                mu.discard_last(kind="rating", ids=ids)
            try:
                from ..notify_popup import NotifyPopup
                NotifyPopup.show(self.win, t(
                    f"打星失败：{exc}（未修改任何记录）",
                    f"Rating failed: {exc} (nothing changed)"), ms=4000)
            except Exception:
                pass
            return
        self._after_mark(stars=n)
        if mu is not None:
            self._notify_marked(n=len(ids), stars=n, mu=mu, hidden=hidden)

    def _undo_last_mark(self):
        """Ctrl+Z/弹窗「撤销」(TL2): 还原上一步→刷新+发信号→弹「已撤销」。
        can_undo() 为假时不动作。"""
        mu = self._mark_undo()
        if mu is None or not mu.can_undo():
            return
        ent = mu.undo()
        if not ent or ent.get("ok") is False:
            if ent:
                try:
                    from ..notify_popup import NotifyPopup
                    NotifyPopup.show(self.win, t("撤销失败：%s", "Undo failed: %s")
                                     % (ent.get("error") or ""), ms=4000)
                except Exception:
                    pass
            return
        # 星级/标记不在数据签名里, refresh()会被签名门跳过→force重建
        self.refresh(force=True)
        if hasattr(self.win, "library_changed"):
            self.win.library_changed.emit()
        try:
            from ..notify_popup import NotifyPopup
            NotifyPopup.show(self.win, t("已撤销", "Undone"), ms=3000)
        except ImportError:
            pass

    def _notify_marked(self, n: int, pick=None, stars=None, mu=None,
                       hidden: int = 0):
        """TL2: 打标/打星后弹不抢焦点的通知(带「撤销」)。侧栏状态栏里
        原有的提示文字照常保留——弹窗是额外提醒, 不是替代(用户2026-12-13
        确认「弹窗，同时提示也留在侧栏」)。hidden>0 时附带隐藏项提示。"""
        try:
            from ..notify_popup import NotifyPopup
        except ImportError:
            return
        if pick is not None:
            txt = {"keep": t(f"已把 {n} 张标为保留", f"Marked {n} as keep"),
                   "pending": t(f"已把 {n} 张标为待定",
                                f"Marked {n} as pending"),
                   "reject": t(f"已把 {n} 张标为拒绝",
                               f"Marked {n} as reject"),
                   "": t(f"已清除 {n} 张的标记",
                         f"Cleared pick for {n} photo(s)")}.get(
                pick, t(f"已改 {n} 张标记", f"Updated {n} photo(s)"))
        else:
            txt = (t(f"已给 {n} 张打 {stars} 星", f"Rated {n} photo(s) "
                     f"{stars} stars") if stars
                   else t(f"已清除 {n} 张的星级",
                          f"Cleared rating for {n} photo(s)"))
        if hidden:
            txt += t(f"（其中隐藏项 {hidden} 张）",
                     f" ({hidden} hidden)")
        NotifyPopup.show(self.win, txt, action_text=t("撤销", "Undo"),
                         action_fn=self._undo_last_mark)

    def _after_mark(self, pick: str | None = None, stars: int | None = None,
                    ids=None):
        """就地刷新项角标(ids缺省=选区); 筛选激活时(标记可能让项移出
        筛选)整页刷。TL4: 右键单张(不在选区)也走这里。"""
        if (self.rating_filter.currentIndex() or
                self.pick_filter.currentIndex()):
            self.refresh(force=True)
            return
        for pid in (self._selected if ids is None else ids):
            it = self._grid_items.get(pid)
            if it is None:
                continue
            try:
                if stars is not None:
                    it.stars = stars
                if pick is not None:
                    it.pick = pick
                it.update()
            except RuntimeError:
                pass

    def _open_quarantine(self):
        ids = self._require_selection_ids()
        if not ids:
            return
        from ..quarantine_dialog import QuarantineDialog
        dlg = QuarantineDialog(self.lib, self.win, selected=ids)
        dlg.exec()
        if dlg.moved:
            moved_n = int(getattr(dlg, "moved_n", 0) or len(ids))
            self._finish_batch_selection(True)
            self._toast_done(t(
                f"已移入隔离区 {moved_n} 张，可随时恢复（选区已清除）",
                f"Moved {moved_n} photos to quarantine; restorable anytime "
                "(selection cleared)"))

    def _batch_identify_videos(self):
        """⑬抽帧识别(独立入口): 首/中/尾帧喂现有管线, 最高置信入库;
        不碰识别worker(冻结红线)。QMediaPlayer 仅 GUI 线程可用。"""
        import datetime
        import numpy as np
        from pathlib import Path as _P
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QProgressDialog
        from ...core.video import extract_frames
        from ...paths import assets_dir

        vids = []
        for pid in self._require_selection_ids():
            r = self.lib.conn.execute(
                "SELECT p.path, p.duration, p.rec_fail FROM photos p "
                "WHERE p.id=? AND IFNULL(p.is_video,0)=1",
                (pid,)).fetchone()
            if r and r["rec_fail"] < 3:
                vids.append((pid, r["path"], r["duration"]))
        if not vids:
            QMessageBox.information(
                self.win, t("没有所选视频", "No videos selected"),
                t("「识别视频帧」只对视频有效——请先勾选时间线里的视频。",
                  "This works on videos only — select videos on the "
                  "timeline first."))
            return
        if not ask_yes_no(
                self, t("识别视频帧", "Identify video frames"),
                t(f"对选中的 {len(vids)} 个视频抽帧识别？\n\n"
                  "会抽取视频帧运行识别模型，并把识别结果写入识别记录；"
                  "该操作耗时较长。继续吗？",
                  f"Identify frames from the {len(vids)} selected "
                  "video(s)?\n\nFrames are extracted and run through the "
                  "recognition model, and the results are written to the "
                  "identification records; this can take a while. "
                  "Continue?")):
            return
        if not hasattr(self, "_vpipe"):
            a = assets_dir()
            from ...ai.pipeline import RecognitionPipeline
            self._vpipe = RecognitionPipeline(
                detector_path=str(a / "models/BirdTraceBirdDetector_FP32.onnx"),
                classifier_path=str(
                    a / "models/BirdTraceRecognitionModel.onnx"),
                labels_path=str(a / "data/labels.json"),
                geo_prior_path=str(a / "data/geo_prior.sqlite"))

        def _qimg_rgb(img):
            img = img.convertToFormat(QImage.Format_RGB888)
            w, h = img.width(), img.height()
            if not w or not h:
                return None
            arr = np.frombuffer(img.constBits(), dtype=np.uint8)
            arr = arr.reshape(h, img.bytesPerLine() // 3, 3)[:, :w, :]
            return arr.copy()

        prog = QProgressDialog(t("正在抽帧识别…", "Identifying frames…"),
                               t("取消", "Cancel"), 0, len(vids), self.win)
        prog.setWindowModality(Qt.WindowModal)
        ok = fail = 0
        canceled = False
        region = self.lib.get_setting("default_region", "GLOBAL")
        month = datetime.date.today().month
        for i, (pid, vpath, dur) in enumerate(vids):
            if prog.wasCanceled():
                canceled = True
                break
            prog.setValue(i)
            if not _P(vpath).is_file():
                fail += 1
                continue
            best = None
            for qimg in extract_frames(vpath, dur):
                arr = _qimg_rgb(qimg)
                if arr is None:
                    continue
                try:
                    recs = self._vpipe.recognize(arr, region, month)
                except Exception:
                    recs = []
                if recs:
                    cand = recs[0]
                    if best is None or cand.get("confidence", 0) > \
                            best.get("confidence", 0):
                        best = cand
            if best:
                self.lib.add_records(pid, [best])
                ok += 1
            else:
                self.lib.bump_rec_fail(pid)
                fail += 1
        prog.close()
        self.win.library_changed.emit()
        # 批量操作成功(未被取消且无失败) → 清空选区恢复浏览; 取消/失败保留
        cleared = (not canceled and ok > 0 and fail == 0)
        if cleared:
            self._finish_batch_selection(True)
        vmsg = t(f"识别成功 {ok} · 未识别出鸟 {fail}",
                 f"Identified {ok} · no bird found {fail}")
        if cleared:
            vmsg += t("（选区已清除）", " (selection cleared)")
        # B17: 只告知结果的完成提示改 5 秒不抢焦点提示条; 有失败仍用模态框
        if fail > 0:
            QMessageBox.information(
                self.win, t("视频识别完成", "Video identification done"), vmsg)
        else:
            try:
                from ..notify_popup import NotifyPopup
                NotifyPopup.show(self.win, vmsg, ms=5000)
            except Exception:
                QMessageBox.information(
                    self.win, t("视频识别完成", "Video identification done"),
                    vmsg)

    def _batch_write_xmp(self):
        from ...core.xmp_write import maybe_write_for_photo_detail
        from PySide6.QtWidgets import QMessageBox, QProgressDialog
        if self.lib.get_setting("xmp_writeback", "0") != "1":
            QMessageBox.information(
                self.win, t("XMP 写回未开启", "XMP write-back is off"),
                t("先到 设置 → 版权信息 → 「XMP 鸟种写回」开启（默认关，"
                  "建议先拿副本验证）。",
                  "Enable it first: Settings → Copyright → XMP species "
                  "write-back (off by default; verify on copies first)."))
            return
        ids = self._require_selection_ids()
        if not ids:
            return
        if not ask_yes_no(
                self, t("写回 XMP", "Write back XMP"),
                t(f"把所选 {len(ids)} 张照片的鸟种关键词、拍摄日期与版权信息"
                  "写回照片文件的 XMP 数据段？\n\n仅处理 JPEG；原图像素不动，"
                  "但会直接改写照片文件，且不可撤销。",
                  f"Write species keywords, shooting date and copyright "
                  f"into the XMP segment of the {len(ids)} selected photo "
                  "file(s)?\n\nJPEG only; pixels are untouched, but the "
                  "photo files are rewritten directly and this cannot be "
                  "undone.")):
            return
        prog = QProgressDialog(t("正在写回 XMP…", "Writing XMP…"),
                               t("取消", "Cancel"), 0, len(ids), self.win)
        prog.setWindowModality(Qt.WindowModal)
        ok = skip = fail = 0
        canceled = False
        reasons: dict[str, int] = {}
        for i, pid in enumerate(ids):
            if prog.wasCanceled():
                canceled = True
                break
            res = maybe_write_for_photo_detail(self.lib, pid)
            if res.get("ok"):
                ok += 1
            elif res.get("reason") in ("disabled", "not_jpeg", "no_species"):
                skip += 1
                reasons[res.get("reason")] = reasons.get(res.get("reason"), 0) + 1
            else:
                fail += 1
                rs = res.get("reason") or "error"
                reasons[rs] = reasons.get(rs, 0) + 1
            prog.setValue(i + 1)
        prog.close()
        unprocessed = max(0, len(ids) - (ok + skip + fail))
        if unprocessed:
            canceled = True
        # 批量操作成功(未被取消且无失败) → 清空选区恢复浏览; 取消/失败保留
        cleared = (not canceled and ok > 0 and fail == 0)
        if cleared:
            self._finish_batch_selection(True)
        reason_names = {
            "disabled": t("未开启", "disabled"),
            "not_jpeg": t("非JPEG", "non-JPEG"),
            "no_species": t("无生效鸟种", "no species"),
        }
        detail = ""
        if reasons:
            detail = "\n" + t("跳过/失败原因：", "Skipped/failed reasons: ") + \
                " · ".join(f"{reason_names.get(k, k)} {v}"
                           for k, v in sorted(reasons.items()))
        # P2-17: 明确区分 成功/跳过/未处理(取消后剩余); 有失败也列出
        xmsg = _writeback_counts_text(ok, skip, unprocessed, fail) + detail
        if cleared:
            xmsg += t("（选区已清除）", " (selection cleared)")
        x_title = (t("XMP 写回未完成", "XMP write-back incomplete")
                   if canceled else t("XMP 写回完成", "XMP write-back done"))
        # B17: 成功/仅跳过走 5 秒提示条; 有失败/取消/未处理完(需看清单)用模态框
        if fail > 0 or canceled:
            QMessageBox.information(self.win, x_title, xmsg)
        else:
            try:
                from ..notify_popup import NotifyPopup
                NotifyPopup.show(self.win, xmsg, ms=5000)
            except Exception:
                QMessageBox.information(self.win, x_title, xmsg)

    def _batch_set_spot(self):
        self._batch_set_spot_ids(self._require_selection_ids())

    def _batch_set_spot_ids(self, ids):
        """按ids批量挂鸟点(TL4拆出的内核; 原槽读选区后调它)。"""
        ids = self._existing_ids(ids)
        if not ids:
            return
        from ..spot_dialog import BatchSpotDialog
        dlg = BatchSpotDialog(self.lib, self.win, ids)
        dlg.exec()
        if dlg.applied:
            # 挂载/取消不改数据签名, refresh会跳过——但查看器/鸟点页的
            # 信息靠库重查, 发信号让各页跟上即可; 时间线网格不显示鸟点
            self.win.library_changed.emit()

    # ---------- 鸟种胶囊(0.8.6: 范围=树点击节点, 点击筛选) ----------

    def _scope_rows(self) -> list:
        """当前树点击范围内的照片行(年/月/日); 未点过返回[]。
        P2-3: 点过根节点「全部照片」(_chips_key=None 且 _chips_all=True)
        时返回全库行, 胶囊墙作用域恢复全库。"""
        key = self._chips_key
        if key is None:
            if getattr(self, "_chips_all", False):
                return [p for v in self._raw.values() for p in v]
            return []
        if not key:
            return []
        if "|" in key:                 # 日 "YYYY-MM|DD"
            day = "-".join(key.split("|", 1))
            return [p for v in self._raw.values() for p in v
                    if self._iso_date(p.get("taken_at")) == day]
        return [p for ym, v in self._raw.items() if ym.startswith(key)
                for p in v]

    def _batch_remove(self):
        self._batch_remove_ids(self._require_selection_ids())

    def _batch_remove_ids(self, ids):
        """按ids移出鸟迹(TL4拆出的内核; 带确认)。移除后清空选区——
        多选场景下选区成员已不存在; 单张右键场景选区本来就为空。"""
        ids = self._existing_ids(ids)
        if not ids:
            return
        from ..last_usable import confirm_last_usable, show_blocked
        ok, confirmed = confirm_last_usable(
            self, self.lib, ids, target="delete")
        if not ok:
            return
        if not confirmed:
            r = QMessageBox.question(
                self, t("从鸟迹移除", "Remove from BirdTrace"),
                t(f"从鸟迹移除选中的 {len(ids)} 张照片？\n\n"
                  "原始照片文件不会被移动或删除，只是鸟迹不再记录它们"
                  "（识别记录、鸟点挂载一并移除）。",
                  f"Remove the {len(ids)} selected photos from BirdTrace?\n\n"
                  "The original photo files will not be moved or deleted; "
                  "BirdTrace simply stops tracking them (recognition records "
                  "and hotspot links are removed too).")
                + self._batch_scope_note(),
                QMessageBox.Yes | QMessageBox.No, defaultButton=QMessageBox.No)
            if r != QMessageBox.Yes:
                return
        res = self.lib.remove_photos_checked(
            list(ids), confirmed_risks=confirmed)
        if not res.get("ok"):
            if res.get("blocked"):
                show_blocked(self, res.get("blocked"))
            else:
                try:
                    from ..notify_popup import NotifyPopup
                    NotifyPopup.show(self.win, t(
                        f"移除失败：{res.get('error') or 'db_error'}"
                        "（未修改任何记录）",
                        f"Remove failed: {res.get('error') or 'db_error'} "
                        "(nothing changed)"), ms=4000)
                except Exception:
                    pass
            return
        self.win.library_changed.emit()
        self._finish_batch_selection(True)
        removed_n = len(res.get("removed") or ids)
        self._toast_done(t(
            f"已从鸟迹移除 {removed_n} 张，原文件未动（选区已清除）",
            f"Removed {removed_n} photos from BirdTrace; original files "
            "untouched (selection cleared)"))

    def _batch_rerecognize(self):
        ids = self._require_selection_ids()
        if not ids:
            return
        # 先检测原文件存在性: 全部丢失时不空跑, 直接给补救指引
        q = ",".join("?" * len(ids))
        rows = self.lib.conn.execute(
            f"SELECT id, path FROM photos WHERE id IN ({q})", ids).fetchall()
        from ...core.offline import classify_paths, drive_label
        cls = classify_paths((r["id"], r["path"]) for r in rows)
        if cls["offline"] and not cls["ok"] and not cls["missing"]:
            # 全部在离线卷上: 不是丢失, 插回硬盘即可(0.8-②)
            drives = "、".join(drive_label(d) for d in cls["offline"])
            QMessageBox.information(
                self, t("原图离线", "Originals offline"),
                t(f"选中的 {len(ids)} 张原图都在未接入的硬盘上（{drives}）。\n"
                  "插回硬盘后再「重新识别」即可，记录与标注不受影响。",
                  f"All {len(ids)} selected originals are on a disconnected "
                  f"drive ({drives}).\nReconnect it and re-identify; records "
                  "and labels are unaffected."))
            return
        missing = [r["path"] for r in rows if r["id"] in cls["missing"]
                   or any(r["id"] in v for v in cls["offline"].values())]
        if missing and len(missing) == len(ids):
            QMessageBox.question(
                self, t("原文件不在这台电脑上",
                        "Original files not on this computer"),
                t(f"选中的 {len(ids)} 张照片的原文件都找不到——引用模式记录的路径"
                  "属于另一台电脑，或文件已被移动/删除。\n\n"
                  f"例如：{missing[0]}\n\n"
                  "处理办法（任选）：\n"
                  "· 把原照片放回上述路径，再点「重新识别」\n"
                  "· 用「从鸟迹移除」清掉这些空记录（清空后编号会归零）\n"
                  "· 重新用「复制/移动到新位置」方式导入一次",
                  f"The original files for all {len(ids)} selected photos are "
                  "missing — the paths recorded in reference mode belong to "
                  "another computer, or the files were moved or deleted.\n\n"
                  f"For example: {missing[0]}\n\n"
                  "Options (pick one):\n"
                  "· Put the original photos back at the path above, then "
                  "click \"Re-identify\"\n"
                  "· Use \"Remove from BirdTrace\" to clear these empty records "
                  "(once cleared, numbering restarts from zero)\n"
                  "· Re-import them once with the \"Copy/move to a new "
                  "location\" option"))
            return
        if missing:
            r = QMessageBox.question(
                self, t("部分原文件缺失", "Some original files missing"),
                t(f"选中的 {len(ids)} 张里有 {len(missing)} 张原文件找不到，"
                  "这些会识别失败，其余正常识别。继续吗？",
                  f"{len(missing)} of the {len(ids)} selected photos have "
                  "missing original files; those will fail to identify, and "
                  "the rest will be identified normally. Continue?"),
                QMessageBox.Yes | QMessageBox.No,
                defaultButton=QMessageBox.No)
            if r != QMessageBox.Yes:
                return
        r = QMessageBox.question(
            self, t("批量重新识别", "Batch re-identify"),
            t(f"对选中的 {len(ids)} 张照片重新识别？\n\n"
              "下一步可选识别范围：增量模式只跑未识别/待复核/识别把握低的，"
              "人工确认过的完全不动；全量模式会覆盖包括人工确认在内的"
              "全部识别结果，按照片导入时的地区重新识别。",
              f"Re-identify the {len(ids)} selected photos?\n\n"
              "Scope is chosen next: incremental runs only unidentified/"
              "pending/low-confidence photos and never touches manually "
              "confirmed ones; full re-run overwrites all results including "
              "manual confirmations, using each photo's import region."),
            QMessageBox.Yes | QMessageBox.No, defaultButton=QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        # 地区/鸟点可选调整(2026-11-04用户: 导入时可能选错地区和鸟点)
        from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout,
                                       QHBoxLayout, QPushButton)
        dlg = QDialog(self)
        dlg.setWindowTitle(t("识别地区与鸟点", "Region & spot"))
        form = QFormLayout(dlg)
        # 识别范围(1.0冲刺②): 默认增量=不动人工确认(安全默认);
        # 全量=旧行为(覆盖人工确认, 确认框已警告)。
        # TL8(2026-12-13): 上次选择的范围跨次记忆(prefs.reidentify键);
        # 识别地区与鸟点按规格不记。
        scope_combo = QComboBox()
        scope_combo.addItem(t("增量：只跑未识别/待复核/低把握",
                              "Incremental: unidentified/pending/low conf only"),
                            "pending")
        scope_combo.addItem(t("全量：覆盖全部（含人工确认）",
                              "Full: overwrite all (incl. manual)"), "all")
        saved_scope = prefs.recall(self.lib, "reidentify").get("scope")
        if saved_scope in ("pending", "all"):
            scope_combo.setCurrentIndex(scope_combo.findData(saved_scope))
        form.addRow(t("识别范围", "Scope"), scope_combo)
        regions_mod = __import__("app.core.regions", fromlist=["regions"])
        reg_combo = QComboBox()
        q2 = ",".join("?" * len(ids))
        # 参数必须传: 此前execute()漏了ids→ProgrammingError槽静默崩溃,
        # 用户看到"确认后没有任何反应"(0.8.0-test2复查)
        batch_regions = [r["region_id"] for r in self.lib.conn.execute(
            f"SELECT DISTINCT b.region_id AS region_id FROM batches b "
            f"JOIN photos p ON p.batch_id=b.id WHERE p.id IN ({q2})", ids)
            if r["region_id"]]
        cur = batch_regions[0] if len(set(batch_regions)) == 1 else None
        reg_combo.addItem(t("保持不变", "Keep unchanged"), None)
        tree = regions_mod.build_tree()["countries"]
        for cnode in tree:
            # data必须是地区id: 此前国家级传None与「保持不变」同值,
            # 选国家后if new_region不成立→地区静默不变(0.8.0-test2复查)
            reg_combo.addItem(cnode["name"], cnode["id"])
            for snode in cnode.get("subs") or []:
                reg_combo.addItem("    " + snode["name"], snode["id"])
        if cur:
            idx = reg_combo.findData(cur)
            if idx >= 0:
                reg_combo.setCurrentIndex(idx)
        spot_combo = QComboBox()
        spot_combo.addItem(t("保持不变", "Keep unchanged"), "keep")
        spot_combo.addItem(t("不挂鸟点", "No spot"), None)
        for sp in self.lib.spots_overview():
            spot_combo.addItem(sp["name"], sp["id"])
        form.addRow(t("识别地区", "Region"), reg_combo)
        form.addRow(t("鸟点", "Spot"), spot_combo)
        bb = QHBoxLayout()
        bb.addStretch(1)
        ok = QPushButton(t("开始识别", "Start"))
        ok.setObjectName("Primary")
        ok.clicked.connect(dlg.accept)
        cancel = QPushButton(t("取消", "Cancel"))
        cancel.clicked.connect(dlg.reject)
        bb.addWidget(cancel)
        bb.addWidget(ok)
        form.addRow(bb)
        if not dlg.exec():
            return
        new_region = reg_combo.currentData()
        spot_choice = spot_combo.currentData()
        if new_region:
            self.lib.conn.execute(
                f"UPDATE batches SET region_id=? WHERE id IN ("
                f"SELECT DISTINCT batch_id FROM photos WHERE id IN ({q}))",
                [new_region] + ids)
            self.lib.conn.commit()
        if spot_choice != "keep":
            self.lib.set_photos_spot(ids, spot_choice)
        scope = scope_combo.currentData() or "pending"
        prefs.remember(self.lib, "reidentify", {"scope": scope})   # TL8记忆
        reset_ids = self.lib.reset_recognition(ids, scope=scope)
        if scope == "pending" and len(reset_ids) < len(ids):
            QMessageBox.information(
                self, t("增量重识别", "Incremental re-identify"),
                t(f"{len(ids)} 张中 {len(reset_ids)} 张进入识别队列——"
                  "其余有人工确认痕迹，已跳过（识别永不覆盖人工结果）。",
                  f"{len(reset_ids)} of {len(ids)} queued — the rest have "
                  "manual confirmations and were skipped."))
        self.win.library_changed.emit()
        self._finish_batch_selection(True)
        self._toast_done(t(
            f"已把 {len(reset_ids)} 张送入识别（选区已清除）",
            f"Queued {len(reset_ids)} photos for identification "
            "(selection cleared)"))
        if reset_ids:
            self.win.start_recognition()

    # ---------- 列表 ----------

    def _relink(self):
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        d = QFileDialog.getExistingDirectory(
            self, t("选择照片现在所在的文件夹（含子文件夹会一并搜索）",
                    "Choose the folder where the photos are now "
                    "(subfolders are searched too)"))
        if not d:
            return
        def _confirm_mismatch(old_path, new_path, old_hash, new_hash):
            q = QMessageBox.question(
                self, t("文件内容不一致", "File content differs"),
                t(f"同名文件内容与库中记录不一致：\n原记录：{old_path}\n"
                  f"新文件：{new_path}\n原哈希：{old_hash[:12]}…\n"
                  f"新哈希：{new_hash[:12]}…\n\n"
                  "只有确认这是同一张照片才更新路径和哈希；拒绝则保留原记录。",
                  f"The same-name file differs from the library record:\n"
                  f"Old: {old_path}\nNew: {new_path}\n"
                  f"Old hash: {old_hash[:12]}...\nNew hash: {new_hash[:12]}...\n\n"
                  "Only confirm if this is the same photo; No keeps the "
                  "original record unchanged."),
                QMessageBox.Yes | QMessageBox.No,
                defaultButton=QMessageBox.No)
            return q == QMessageBox.Yes
        n = self.lib.relink_photos(Path(d), confirm_mismatch=_confirm_mismatch)
        if n:
            QMessageBox.information(self, t("重新链接完成", "Relinking complete"),
                                    t(f"已重新关联 {n} 张照片。\n"
                                      "现在可以正常查看和「重新识别」了。",
                                      f"Re-linked {n} photos.\n"
                                      "You can now view and \"Re-identify\" "
                                      "them normally."))
        else:
            QMessageBox.information(
                self, t("没有找到匹配", "No matches found"),
                t("在新文件夹里没有找到与丢失照片同名的文件。\n"
                  "请确认选择了照片现在所在的文件夹。",
                  "No files matching the missing photos by name were found "
                  "in the new folder.\nPlease make sure you selected the "
                  "folder where the photos are now."))
        self.refresh()

    def _build_sel_bar(self):
        """多选工具条(R6 两行结构, 规格 5.6):
        第 1 行(选区本身, FlowLayout): 已选N张 · 隐藏项 · 全选/全不选 ·
        按日期… · 重新自动评星… ······ 取消选择 · 结束选择(靠最右);
        第 2 行(对选区逐张生效的动作, FlowLayout, 防孤行): 标记▾(主按钮) ·
        改鸟种… · 分享卡… · 设置鸟点… · 加入作品集… · 过片… · 更多▾
        (重新识别…/写回XMP/把星级写回照片…/识别视频帧…) · 隔离区… │
        从鸟迹移除…(红, 固定最后)。
        控件对象名与属性名全部不变; 第 1 行用占满剩余宽度的透明占位把退出
        按钮推到最右, 放不下时两个退出按钮整体折到下一行。"""
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QHBoxLayout
        self.sel_bar = QFrame()
        self.sel_bar.setObjectName("Card")
        sb = QVBoxLayout(self.sel_bar)
        sb.setContentsMargins(16, 12, 16, 12)
        sb.setSpacing(8)

        # ---------------- 第 1 行: 选区本身 ----------------
        self.sel_row1_lay = FlowLayout(spacing=8, compact_hint=True)
        self.sel_count = QLabel(t("已选 0 张", "0 selected"))
        self.sel_count.setStyleSheet(
            f"font-size:14px;font-weight:700;color:{theme.BLUE};background:transparent;")
        self.sel_row1_lay.addWidget(self.sel_count)
        self.sel_hidden_lbl = QLabel("")
        self.sel_hidden_lbl.setStyleSheet(
            f"font-size:13px;color:{theme.ORANGE};background:transparent;")
        self.sel_hidden_lbl.setVisible(False)
        self.sel_row1_lay.addWidget(self.sel_hidden_lbl)
        self.all_btn = QPushButton(t("全选", "Select all"))
        self.all_btn.setCursor(Qt.PointingHandCursor)
        self.all_btn.clicked.connect(self._select_all)
        self.sel_row1_lay.addWidget(self.all_btn)
        self.date_btn = QPushButton(t("按日期…", "By date…"))
        self.date_btn.setCursor(Qt.PointingHandCursor)
        self.date_btn.setToolTip(t("按拍摄日期范围选择照片（可追加到当前选择）",
                                   "Select photos by shooting-date range "
                                   "(optionally adding to the current selection)"))
        self.date_btn.clicked.connect(self._select_by_date)
        self.sel_row1_lay.addWidget(self.date_btn)
        # 选择集重评(模块二 P1-6): 选照片后按物种池+连拍组传递闭包全池重算
        # 建议星(只写 auto_rating/auto_reason, 不碰人工 rating/pick)
        self.auto_rerate_btn = QPushButton(
            t("重新自动评星…", "Re-rate suggestions…"))
        self.auto_rerate_btn.setCursor(Qt.PointingHandCursor)
        self.auto_rerate_btn.setToolTip(t(
            "按选中照片的物种池和连拍组传递闭包，对相关全部照片统一重算"
            "建议星（会先显示影响范围；不改人工星级/保留拒绝标记）",
            "Re-score suggested stars for every photo in the affected "
            "species pools and burst groups (shows the scope first; "
            "manual ratings and keep/reject flags are never changed)"))
        self.auto_rerate_btn.clicked.connect(self._batch_rerate_auto_rating)
        self.sel_row1_lay.addWidget(self.auto_rerate_btn)
        # P2-11: 多选快捷键轻量提示(只提示, 不改变快捷键行为)
        self.sel_hint = QLabel(t("1~5 打星 · K/P/X/U 选片",
                                 "1~5 rate · K/P/X/U pick"))
        self.sel_hint.setObjectName("Hint")
        self.sel_hint.setToolTip(t(
            "1~5 给所选照片打星、0 清星；K 保留 / P 待定 / X 拒绝 / U 清除标记",
            "1~5 rate the selected photos, 0 clears; K keep / P pending / "
            "X reject / U clear mark"))
        self.sel_row1_lay.addWidget(self.sel_hint)
        # 占满本行剩余宽度的透明占位: 把退出按钮推到最右; 放不下时宽 0,
        # 退出按钮组整体折到下一行
        self.sel_fill = self.sel_row1_lay.add_fill_remainder("SelBarFill")
        # 模块五: 「结束选择」= 结束选择但保留选区(供批量操作消费);
        # 「取消选择」= 清空选区, 恢复普通浏览。二者是独立动作。
        self.sel_exit_group = QWidget()
        exit_lay = QHBoxLayout(self.sel_exit_group)
        exit_lay.setContentsMargins(0, 0, 0, 0)
        exit_lay.setSpacing(8)
        self.cancel_sel_btn = QPushButton(t("取消选择", "Cancel selection"))
        self.cancel_sel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_sel_btn.setToolTip(t(
            "清空已选照片并退出选择（不保留选区）",
            "Clear the selection and leave selection mode"))
        self.cancel_sel_btn.clicked.connect(self._cancel_select)
        exit_lay.addWidget(self.cancel_sel_btn)
        self.done_btn = QPushButton(t("结束选择", "Finish selecting"))
        self.done_btn.setCursor(Qt.PointingHandCursor)
        self.done_btn.setToolTip(t(
            "结束选择并保留已选照片（可继续用工具条批量操作；点「取消选择」清空）",
            "Finish selecting but keep the selected photos for batch "
            "actions; use \"Cancel selection\" to clear them"))
        self.done_btn.clicked.connect(self._complete_select)
        exit_lay.addWidget(self.done_btn)
        self.sel_row1_lay.addWidget(self.sel_exit_group)
        sb.addLayout(self.sel_row1_lay)

        # ---------------- 第 2 行: 批量动作 ----------------
        self.sel_row2_lay = FlowLayout(spacing=8, compact_hint=True,
                                       avoid_orphan_last=True)
        # 标记(TL6主按钮): 菜单内容沿用现状(快捷键 K/P/X/U/0-5 不变)
        self.mark_btn = QPushButton(t("标记", "Mark"))
        self.mark_btn.setObjectName("Primary")
        self.mark_btn.setCursor(Qt.PointingHandCursor)
        m = make_menu(self.mark_btn)
        m.addAction(t("保留 (K)", "Keep (K)"),
                    lambda: self._mark_apply("keep"))
        m.addAction(t("待定 (P)", "Pending (P)"),
                    lambda: self._mark_apply("pending"))
        m.addAction(t("拒绝 (X)", "Reject (X)"),
                    lambda: self._mark_apply("reject"))
        m.addAction(t("清除标记 (U)", "Clear pick (U)"),
                    lambda: self._mark_apply(""))
        m.addSeparator()
        for n in range(1, 6):
            m.addAction("★" * n, lambda _n=n: self._rate_apply(_n))
        m.addAction(t("清除星级 (0)", "Clear rating (0)"),
                    lambda: self._rate_apply(0))
        self.mark_btn.setMenu(m)
        mark_menu_button(self.mark_btn)      # 右侧留箭头位+主题色自绘箭头
        self.sel_row2_lay.addWidget(self.mark_btn)
        # 改鸟种(TL4/TL6): 弹选鸟器, 确认文案照鸟种页「改鸟种…」
        self.species_btn = QPushButton(t("改鸟种…", "Change species…"))
        self.species_btn.setCursor(Qt.PointingHandCursor)
        self.species_btn.setToolTip(t(
            "把所选照片的鸟种改为另一鸟种（写入人工确认，AI原值不动）",
            "Re-assign the selected photos to another species (a manual "
            "confirmation is written; the AI's raw value is kept)"))
        self.species_btn.clicked.connect(self._batch_change_species)
        self.sel_row2_lay.addWidget(self.species_btn)
        self.selshare_btn = QPushButton(t("分享卡…", "Share cards…"))
        self.selshare_btn.setCursor(Qt.PointingHandCursor)
        self.selshare_btn.setToolTip(t(
            "按所选照片逐张导出分享卡", "Export one share card per selected photo"))
        self.selshare_btn.clicked.connect(self._batch_share_sel)
        self.sel_row2_lay.addWidget(self.selshare_btn)
        self.spot_btn = QPushButton(t("设置鸟点…", "Set spot…"))
        self.spot_btn.setCursor(Qt.PointingHandCursor)
        self.spot_btn.setToolTip(t(
            "给选中的照片批量挂载同一个鸟点（可搜索/新建/取消挂载）",
            "Mount the selected photos to one spot "
            "(search / create / unmount)"))
        self.spot_btn.clicked.connect(self._batch_set_spot)
        self.sel_row2_lay.addWidget(self.spot_btn)
        # 加入作品集(1.0冲刺⑮): 选中集追加, 也可现场新建
        self.col_btn = QPushButton(t("加入作品集…", "Add to collection…"))
        self.col_btn.setCursor(Qt.PointingHandCursor)
        self.col_btn.setToolTip(t(
            "把选中的照片加入一个作品集（猛禽专题/某次旅行…自建），"
            "可现场新建；一个作品可属于多个作品集",
            "Add selected photos to a collection (create on the fly); "
            "one photo can belong to many"))
        self.col_btn.clicked.connect(self._add_to_collection)
        self.sel_row2_lay.addWidget(self.col_btn)
        # 过片(TL3): 以选区(显示顺序)开过片对话框
        self.cull_sel_btn = QPushButton(t("过片…", "Cull…"))
        self.cull_sel_btn.setCursor(Qt.PointingHandCursor)
        self.cull_sel_btn.setToolTip(t(
            "过片模式：逐张看选中的照片，打标记后自动跳下一张",
            "Cull mode for the selection: view one by one; marking "
            "auto-advances to the next"))
        self.cull_sel_btn.clicked.connect(self._open_cull_sel)
        self.sel_row2_lay.addWidget(self.cull_sel_btn)
        # 更多▾(TL6): 中频批量动作收纳(「重新识别」自主按钮降为普通项)
        self.more_btn = QPushButton(t("更多", "More"))
        self.more_btn.setCursor(Qt.PointingHandCursor)
        mm = make_menu(self.more_btn)
        # P1-8: 批量采纳建议星（只作用建议 1–3★ 且 rating=0；不覆盖人工星）
        self.adopt_sel_act = mm.addAction(t("采纳所选建议星（0）",
                                            "Adopt suggested stars (0)"))
        self.adopt_sel_act.setToolTip(t(
            "把所选里可采纳的建议星写入人工星级（只作用建议 1–3★ 且尚未"
            "评星的照片，绝不覆盖已有人工星；完成后可撤销）",
            "Adopt suggested stars for the selection (only 1–3★ "
            "suggestions on unrated photos; manual ratings are never "
            "overwritten; undoable)"))
        self.adopt_sel_act.triggered.connect(self._batch_adopt_selected)
        a_rere = mm.addAction(t("重新识别…", "Re-identify…"))
        a_rere.setToolTip(t("对所选照片重新识别（增量默认不动人工确认）",
                            "Re-identify the selected photos"))
        a_rere.triggered.connect(self._batch_rerecognize)
        a_xmp = mm.addAction(t("写回XMP", "Write XMP"))
        a_xmp.setToolTip(t(
            "把所选照片当前生效的鸟种关键词/日期/版权写进 JPEG 的 XMP 段"
            "（需先在设置里开启 XMP 写回；只处理 JPEG，失败逐条报告）",
            "Write the effective species keywords/date/copyright into the "
            "JPEG XMP segment (enable in Settings first; JPEG only, "
            "per-file failures reported)"))
        a_xmp.triggered.connect(self._batch_write_xmp)
        a_wb = mm.addAction(t("把星级写回照片…", "Write ratings back to photos…"))
        a_wb.setToolTip(t(
            "把库里的人工星级写进照片文件（JPEG 的 XMP Rating，"
            "支持 XMP 的第三方软件/资源管理器可见；需先在设置里开启）",
            "Write the manual star ratings into the photo files (JPEG XMP "
            "Rating, visible in XMP-aware third-party software/Explorer; "
            "enable in Settings first)"))
        a_wb.triggered.connect(self._batch_writeback_ratings)
        # ⑬抽帧识别: 所选视频抽首/中/尾帧喂现有引擎, 不碰识别worker(冻结)
        a_vrec = mm.addAction(t("识别视频帧…", "Identify video frames…"))
        a_vrec.setToolTip(t(
            "对所选视频抽首/中/尾三帧送识别，取识别把握最高的结果入库"
            "（识别把握低的自动进待复核；视频不参与自动识别池）",
            "Extract first/middle/last frames of the selected videos for "
            "identification; the best result is recorded (low confidence "
            "goes to pending review)"))
        a_vrec.triggered.connect(self._batch_identify_videos)
        self.more_btn.setMenu(mm)
        mark_menu_button(self.more_btn)      # 右侧留箭头位+主题色自绘箭头
        self.sel_row2_lay.addWidget(self.more_btn)
        self.quar_btn = QPushButton(t("隔离区…", "Quarantine…"))
        self.quar_btn.setCursor(Qt.PointingHandCursor)
        self.quar_btn.setToolTip(t(
            "把选中的照片移入库目录下的隔离区（可预览清单后确认，随时恢复，"
            "绝不覆盖同名文件，不提供永久删除）",
            "Move selected photos into the library quarantine folder "
            "(preview first, restore anytime; never overwrites existing "
            "files, no permanent delete)"))
        self.quar_btn.clicked.connect(self._open_quarantine)
        self.sel_row2_lay.addWidget(self.quar_btn)
        self.rm_btn = QPushButton(t("从鸟迹移除…", "Remove from BirdTrace…"))
        # 危险动作=红字描边; 禁用态走主题的灰(旧版写死浅粉, 深色下发白)
        self.rm_btn.setStyleSheet(
            f"QPushButton{{color:{theme.RED};background:transparent;"
            f"border:1px solid {theme.RED};border-radius:10px;}}"
            f"QPushButton:disabled{{color:{theme.DISABLED_TEXT};"
            f"border-color:{theme.SEP};}}")
        self.rm_btn.setCursor(Qt.PointingHandCursor)
        self.rm_btn.clicked.connect(self._batch_remove)
        # 「从鸟迹移除…」固定在最后, 前面加一条 1px 竖线(SEP 色);
        # 竖线+按钮包成一个整组, FlowLayout 防孤行会把「隔离区…」一起带下来
        self.rm_group = QWidget()
        rm_lay = QHBoxLayout(self.rm_group)
        rm_lay.setContentsMargins(0, 0, 0, 0)
        rm_lay.setSpacing(8)
        sep_wrap = QWidget()
        sep_wrap.setFixedWidth(1)
        sep_lay = QVBoxLayout(sep_wrap)
        sep_lay.setContentsMargins(0, 0, 0, 0)
        sep_lay.setSpacing(0)
        sep_lay.addStretch(1)
        sep_line = QFrame()
        sep_line.setFixedSize(1, 18)
        sep_line.setStyleSheet(f"background:{theme.SEP};border:none;")
        sep_lay.addWidget(sep_line, 0, Qt.AlignHCenter)
        sep_lay.addStretch(1)
        rm_lay.addWidget(sep_wrap)
        rm_lay.addWidget(self.rm_btn)
        self.sel_row2_lay.addWidget(self.rm_group)
        sb.addLayout(self.sel_row2_lay)

        self.sel_bar.setVisible(False)
        return self.sel_bar

    # ---------- 过片入口(TL3, WP-TL批次) ----------

    def _open_cull_visible(self):
        """头部「过片」(TL3): 以当前筛选后所有可见照片(显示顺序)开过片
        对话框; 没有可见照片时按钮置灰(refresh里同步), 这里再兜底一次。"""
        ids = list(getattr(self, "_visible_order", []) or [])
        if not ids:
            return
        self._open_cull(ids)

    def _open_cull_sel(self):
        """多选工具条「过片…」(TL3): 以选区(显示顺序)开过片对话框。
        BT-SELECT-001: 先过滤失效 ID；跨筛选隐藏的已选照片按拍板 5.7
        保留并一并进入（排在可见选区之后）。"""
        valid = set(self._require_selection_ids())
        if not valid:
            return
        order = list(getattr(self, "_visible_order", [])
                     or self._order_ids or [])
        ids = [p for p in order if p in valid] if order else []
        ids += sorted(valid - set(ids))
        self._open_cull(ids)

    def _open_cull(self, ids):
        """开过片对话框(WP-TL批次提供); 小结按钮交给时间线现成能力
        (share/collection=按ids的内核, export=导出向导); 返回后刷新+发信号
        (星级/标记不在数据签名里, refresh用force防签名门吞掉)。"""
        from ..cull_dialog import open_cull_dialog

        def _after(_r=0):
            try:
                self.refresh(force=True)
                if hasattr(self.win, "library_changed"):
                    self.win.library_changed.emit()
            except RuntimeError:
                pass
        open_cull_dialog(
            self.lib, self.win, ids, owner=self.win, on_closed=_after,
            handlers={
                "share": self._batch_share_ids,
                "collection": lambda pids: self._add_to_collection_ids(
                    list(pids), self.win),
                "export": lambda _pids: self._export_wizard(),
            })

    # ---------- 批量改鸟种(TL4/TL6) ----------

    def _batch_change_species(self):
        """改鸟种(多选工具条): 弹选鸟器, 确认文案照鸟种页「改鸟种…」
        (含「候选里本就包含目标鸟种的有几张」), 调 lib.set_species_batch
        写人工确认(AI原值不动)。时间线不限来源鸟种(与鸟种页不同)。"""
        ids = self._require_selection_ids()
        if not ids:
            return
        from ..species_pick import SpeciesPickDialog
        dlg = SpeciesPickDialog(
            self.lib, t(f"改鸟种 · 已选 {len(ids)} 张",
                        f"Change species · {len(ids)} selected"), self)
        dlg.exec()
        code = dlg.selected_code
        if not code:
            return
        sp = self.lib.species_info(code)
        name = (sp["cn"] if sp else code)
        # 候选命中提示(照鸟种页写法): 所选里多少张的候选本就包含目标种
        n_hit = self._top5_hit(ids, code)
        msg = t(
            f"把所选 {len(ids)} 张照片的鸟种改为「{name}」？\n\n"
            "将写入人工确认标记（覆盖这些照片现有的人工确认状态）；"
            "AI识别原值保留，统计与鸟种库随即更新。\n\n"
            "一图多鸟的照片请到查看器里逐张处理。",
            f"Change the species of the {len(ids)} selected photos to "
            f"\"{sp['en'] if sp else code}\"?\n\nA manual confirmation is "
            "written (overriding any existing one); the AI's raw value is "
            "kept, and stats & the species library update at once.\n\n"
            "Photos showing several birds: handle them one by one in "
            "the viewer.")
        if n_hit:
            msg += "\n\n" + t(
                f"所选中有 {n_hit} 张的候选列表里本就包含目标鸟种（低风险改判）。",
                f"{n_hit} of them already had the target species among "
                "their candidates (low-risk correction).")
        msg += self._batch_scope_note()
        if QMessageBox.question(
                self, t("批量改鸟种", "Batch change species"),
                msg, QMessageBox.Yes | QMessageBox.No,
                defaultButton=QMessageBox.No) != QMessageBox.Yes:
            return
        self.lib.set_species_batch(ids, code)
        self.win.library_changed.emit()
        self._finish_batch_selection(True)
        disp = sname(sp["cn"], sp["en"]) if sp else code
        self._toast_done(t(
            f"已把 {len(ids)} 张改为「{disp}」（选区已清除）",
            f"Changed {len(ids)} photos to “{disp}” (selection cleared)"))

    def _top5_hit(self, ids: list[int], code: str) -> int:
        """所选照片里候选(top5)包含目标鸟种的张数(照鸟种页_top5_hit写法)。"""
        import json
        q = ",".join("?" * len(ids))
        hits: set[int] = set()
        for r in self.lib.conn.execute(
                f"SELECT photo_id, top5_json FROM records "
                f"WHERE photo_id IN ({q})", ids).fetchall():
            try:
                top5 = json.loads(r["top5_json"] or "[]")
            except Exception:
                top5 = []
            if any(c.get("code") == code for c in top5):
                hits.add(r["photo_id"])
        return len(hits)

    # ---------- 星级写回照片(TL7, WP-R) ----------

    def _batch_writeback_ratings(self):
        """把星级写回照片…(TL7): 对选区里库内有星级的照片跑
        rating_sync.write_back_batch(进度框+可取消), 结束报成功/失败/跳过;
        没有选区=先确认再对全库有星级的照片写回; 开关(rating_writeback)
        没开时提示并给「去设置」。"""
        from PySide6.QtWidgets import QProgressDialog
        from ...core import rating_sync
        if self.lib.get_setting("rating_writeback", "0") != "1":
            box = QMessageBox(self)
            box.setWindowTitle(t("星级写回未开启", "Rating write-back is off"))
            box.setText(t(
                "把星级写进照片文件（JPEG 的 XMP Rating，支持 XMP 的第三方"
                "软件 / 资源管理器可见）的开关还没打开——先到设置里开启。",
                "The switch for writing star ratings into photo files "
                "(JPEG XMP Rating, visible in XMP-aware third-party "
                "software / Explorer) is off — enable it in Settings first."))
            go = box.addButton(t("去设置", "Go to settings"),
                               QMessageBox.AcceptRole)
            box.addButton(t("取消", "Cancel"), QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is go and hasattr(self.win, "switch_to"):
                self.win.switch_to("settings")
            return
        valid_sel = self._valid_selected_ids()
        if valid_sel:
            q = ",".join("?" * len(valid_sel))
            targets = [r["id"] for r in self.lib.conn.execute(
                f"SELECT id FROM photos WHERE id IN ({q}) "
                f"AND IFNULL(rating,0)>0 ORDER BY id",
                valid_sel).fetchall()]
            if not targets:
                QMessageBox.information(
                    self, t("把星级写回照片", "Write ratings back to files"),
                    t("所选照片里没有已评星级的。",
                      "None of the selected photos has a star rating."))
                return
            if not ask_yes_no(
                    self, t("把星级写回照片", "Write ratings back to files"),
                    t(f"把所选 {len(targets)} 张照片的星级写进照片文件？\n\n"
                      "仅 JPEG 的 XMP Rating 会被写入，原图像素不动，但会"
                      "直接改写照片文件，且不可撤销。",
                      f"Write the star ratings of the {len(targets)} selected "
                      "photos into their files?\n\nOnly the JPEG XMP Rating "
                      "is written; pixels are untouched, but the photo files "
                      "are rewritten directly and this cannot be undone.")):
                return
        else:
            n = self.lib.conn.execute(
                "SELECT COUNT(*) FROM photos WHERE IFNULL(rating,0)>0"
            ).fetchone()[0]
            if not n:
                QMessageBox.information(
                    self, t("把星级写回照片", "Write ratings back to files"),
                    t("库里还没有已评星级的照片。",
                      "No rated photos in the library yet."))
                return
            if QMessageBox.question(
                    self, t("把星级写回照片", "Write ratings back to files"),
                    t(f"当前没有选中照片——对全库 {n} 张已评星级的照片写回？",
                      f"No photos selected — write ratings back for all {n} "
                      "rated photos in the library?"),
                    QMessageBox.Yes | QMessageBox.No,
                    defaultButton=QMessageBox.No) != QMessageBox.Yes:
                return
            targets = [r["id"] for r in self.lib.conn.execute(
                "SELECT id FROM photos WHERE IFNULL(rating,0)>0 ORDER BY id")]
        prog = QProgressDialog(t("正在把星级写回照片文件…",
                                 "Writing ratings back to files…"),
                               t("取消", "Cancel"), 0, len(targets), self.win)
        prog.setWindowModality(Qt.WindowModal)
        res = rating_sync.write_back_batch(
            self.lib, targets,
            progress_cb=lambda done, _total: prog.setValue(done),
            cancelled_cb=prog.wasCanceled)
        canceled = bool(prog.wasCanceled())
        prog.close()
        ok = int(res.get("ok") or 0)
        failed = int(res.get("failed") or 0)
        skipped = int(res.get("skipped") or 0)
        unprocessed = max(0, len(targets) - (ok + failed + skipped))
        incomplete = canceled or unprocessed > 0
        # P2-17: 取消/有未处理照片时标题不再报「完成」; 正文区分
        # 成功 / 跳过 / 未处理(有失败补失败数)
        QMessageBox.information(
            self.win,
            t("星级写回未完成", "Rating write-back incomplete")
            if incomplete else t("星级写回完成", "Rating write-back done"),
            _writeback_counts_text(ok, skipped, unprocessed, failed))

    # ---------- 右键菜单(TL4) ----------

    def _ctx_ids(self, pid: int) -> list[int]:
        """右键标记/星级/鸟点/作品集/移除的作用对象(TL4): 多选模式下该张
        在选区内=整个选区, 否则=该张自己。"""
        if self._select_mode and pid in self._selected:
            return self._valid_selected_ids()
        return [pid]

    def _show_context_menu(self, pid: int, global_pos):
        """缩略图右键菜单(TL4): 打开/生成分享卡/标记/星级/鸟点/作品集/
        资源管理器/移除(红, 需确认)。"""
        from PySide6.QtWidgets import QMenu
        m = make_menu(self)
        self._fill_single_ctx_menu(m, pid)
        m.exec(global_pos)

    def _fill_single_ctx_menu(self, m, pid: int):
        """单项右键菜单内容(TL4): 连拍封面场景追加在组级菜单之后
        (作用于封面那张), 单张场景自成菜单。标记/星级经 _apply_*_ids
        接入TL2撤销弹窗(仅多选模式弹)。"""
        from PySide6.QtWidgets import QLabel, QWidgetAction
        ids = self._ctx_ids(pid)
        one = [pid]
        m.addAction(t("打开", "Open"), lambda: self._ctx_open(pid))
        m.addAction(t("生成分享卡…", "Share card…"),
                    lambda: self._batch_share_ids(one))
        mm = m.addMenu(t("标记", "Mark"))
        for label, val in ((t("保留", "Keep"), "keep"),
                           (t("待定", "Pending"), "pending"),
                           (t("拒绝", "Reject"), "reject"),
                           (t("清除", "Clear"), "")):
            mm.addAction(label, lambda _v=val: self._apply_mark_ids(ids, _v))
        mr = m.addMenu(t("星级", "Rating"))
        for n in range(1, 6):
            mr.addAction("★" * n, lambda _n=n: self._apply_rate_ids(ids, _n))
        mr.addAction(t("清星", "Clear rating"),
                     lambda: self._apply_rate_ids(ids, 0))
        m.addAction(t("设置鸟点…", "Set spot…"),
                    lambda: self._batch_set_spot_ids(ids))
        m.addAction(t("加入作品集…", "Add to collection…"),
                    lambda: self._add_to_collection_ids(ids, self))
        m.addAction(t("在资源管理器中显示", "Show in Explorer"),
                    lambda: self._show_in_explorer(pid))
        m.addSeparator()
        # 危险动作=红字(QAction无样式, 用QWidgetAction托红QLabel, 照全局
        # QSS对QMenu item的行高留白; QLabel不吃鼠标按下→点击落到菜单上照常触发)
        lab = QLabel(t("从鸟迹移除…", "Remove from BirdTrace…"))
        lab.setStyleSheet(
            f"color:{theme.RED};background:transparent;padding:5px 22px 5px 12px;")
        wa = QWidgetAction(m)
        wa.setDefaultWidget(lab)
        wa.triggered.connect(lambda: self._batch_remove_ids(ids))
        m.addAction(wa)

    def _ctx_open(self, pid: int):
        """右键「打开」=左键同路径: 连拍封面在组内翻看, 其余按当前可见
        顺序进查看器(P0-1, 保留筛选上下文)。"""
        from ..burst_actions import group_photo_ids
        if self._collapse_on():
            gids = group_photo_ids(self.lib, pid)
            if len(gids) > 1:
                self._open(pid, gids)
                return
        # P0-1: 与左键同口径取当前可见顺序; pid 不在可见集(兜底)只开单张
        order = list(getattr(self, "_visible_order", []) or [])
        ids = order if pid in order else [pid]
        self._open(pid, ids)

    def _show_in_explorer(self, pid: int):
        """在资源管理器中显示(照查看器_path_clicked的做法: 选中该文件)。"""
        import subprocess
        r = self.lib.conn.execute(
            "SELECT path FROM photos WHERE id=?", (pid,)).fetchone()
        p = r["path"] if r else ""
        if p and Path(p).exists():
            subprocess.Popen(["explorer", "/select,", p])

    def _apply_mark_ids(self, ids, pick: str):
        """按ids打标记(TL4右键内核): 多选模式接入TL2撤销弹窗; 非多选单张
        直接改不弹通知(规格: 撤销只覆盖时间线多选与过片两处)。"""
        if not ids:
            return
        idl = list(ids)
        confirmed = set()
        if pick == "reject":
            from ..last_usable import confirm_last_usable, show_blocked
            ok, confirmed = confirm_last_usable(self, self.lib, idl)
            if not ok:
                return
        mu = self._mark_undo() if self._select_mode else None
        if mu is not None:
            mu.push_pick(idl, pick)   # 改库之前入栈(TL2)
        try:
            if pick == "reject":
                res = self.lib.set_pick_checked(
                    idl, pick, confirmed_risks=confirmed)
                if not res.get("ok"):
                    if mu is not None:
                        mu.discard_last(kind="pick", ids=idl)
                    show_blocked(self, res.get("blocked") or [])
                    return
            else:
                self.lib.set_pick(idl, pick)
        except Exception as exc:
            if mu is not None:
                mu.discard_last(kind="pick", ids=idl)
            try:
                from ..notify_popup import NotifyPopup
                NotifyPopup.show(self.win, t(
                    f"标记失败：{exc}（未修改任何记录）",
                    f"Mark failed: {exc} (nothing changed)"), ms=4000)
            except Exception:
                pass
            return
        self._after_mark(pick=pick, ids=ids)
        if mu is not None:
            self._notify_marked(n=len(ids), pick=pick, mu=mu)

    def _apply_rate_ids(self, ids, n: int):
        """按ids打星级(TL4右键内核): 撤销接入同 _apply_mark_ids;
        星级走 rating_sync.set_rating(TL7统一入口)。"""
        if not ids:
            return
        mu = self._mark_undo() if self._select_mode else None
        if mu is not None:
            mu.push_rating(list(ids), n)    # 改库之前入栈(TL2)
        try:
            rating_sync.set_rating(self.lib, list(ids), n)
        except Exception as exc:
            if mu is not None:
                mu.discard_last(kind="rating", ids=list(ids))
            try:
                from ..notify_popup import NotifyPopup
                NotifyPopup.show(self.win, t(
                    f"打星失败：{exc}（未修改任何记录）",
                    f"Rating failed: {exc} (nothing changed)"), ms=4000)
            except Exception:
                pass
            return
        self._after_mark(stars=n, ids=ids)
        if mu is not None:
            self._notify_marked(n=len(ids), stars=n, mu=mu)
