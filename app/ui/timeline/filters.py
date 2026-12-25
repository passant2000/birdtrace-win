# -*- coding: utf-8 -*-
"""时间线筛选(c8): 六维下拉(星级/选片/标签/作品集/鸟点/识别把握)+鸟种胶囊+
组合过滤逻辑(自refresh切出)。筛选值的跨重启记忆(WP-Q1, tl_filters键)
集中在本mixin末尾的几个方法里——WP-TL 重排筛选条时保留那几个方法即可。
TL5(2026-12-13): 筛选条收一行, 低频三筛收进「更多筛选」弹出面板,
生效筛选以胶囊形式排在其后(点×清除, 末尾清除全部)。"""
from __future__ import annotations

import json
import sqlite3

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from ...i18n import t, sname
from ... import theme
from ...media import ensure_thumbnail
from ...theme.widgets import PhotoGridItem, grid_tile_of, ThemedDateEdit


class FiltersMixin:
    """FiltersMixin(c8自timeline_page纯搬家, 方法体零改动)。"""

    # 筛选记忆(WP-Q1)的语义档位值(tl_filters JSON里存这些, 不存显示文本):
    # 下拉序号→语义值: rating 1~5=★N+, 6="none"(未评星);
    # pick 1~4=keep/pending/reject/none(未标); conf 1~4=low/ge50/ge80/none(无识别)
    _FILTER_PICK = ("keep", "pending", "reject", "none")
    _FILTER_CONF = ("low", "ge50", "ge80", "none")

    @staticmethod
    def _rating_index(v) -> int:
        """语义值→评分下拉序号; 不认得的返回-1。"""
        if v == "none":
            return 6
        try:
            iv = int(v)
        except (TypeError, ValueError):
            return -1
        return iv if 1 <= iv <= 5 else -1

    def _pick_index(self, v) -> int:
        try:
            return self._FILTER_PICK.index(v) + 1
        except ValueError:
            return -1

    def _conf_index(self, v) -> int:
        try:
            return self._FILTER_CONF.index(v) + 1
        except ValueError:
            return -1

    def _refresh_tag_filter(self):
        """标签下拉重填(保留当前选中; refresh 前调用)。"""
        cur = self.tag_filter.currentData()
        self.tag_filter.blockSignals(True)
        self.tag_filter.clear()
        self.tag_filter.addItem(t("标签: 全部", "Tags: all"), None)
        for tg in self.lib.tags_list():
            self.tag_filter.addItem(f"{tg['name']} ({tg['n']})", tg["id"])
        idx = self.tag_filter.findData(cur)
        self.tag_filter.setCurrentIndex(idx if idx >= 0 else 0)
        self.tag_filter.blockSignals(False)

    def _refresh_col_filter(self):
        """作品集下拉重填(UI重设计c3; 保留当前选中; refresh 前调用)。"""
        cur = self.col_filter.currentData()
        self.col_filter.blockSignals(True)
        self.col_filter.clear()
        self.col_filter.addItem(t("作品集: 全部", "Collections: all"), None)
        for c in self.lib.collections_list():
            self.col_filter.addItem(f"{c['name']} ({c['n']})", c["id"])
        idx = self.col_filter.findData(cur)
        self.col_filter.setCurrentIndex(idx if idx >= 0 else 0)
        self.col_filter.blockSignals(False)

    def apply_collection_filter(self, cid: int):
        """作品集页联动: 选中指定作品集并刷新(公开接口)。"""
        idx = self.col_filter.findData(cid)
        if idx < 0:
            self.refresh(force=True)   # 重填一次让新集出现在下拉里
            idx = self.col_filter.findData(cid)
        if idx >= 0:
            self.col_filter.setCurrentIndex(idx)
        self.refresh(force=True)

    def _refresh_spot_filter(self):
        """鸟点下拉重填(保留当前选中; refresh 前调用)。
        2026-12修: spots_overview的键是n_photos(原写成'n', 张数永远显示不出);
        鸟点准确名字存itemData——筛选时用它比对, 不再从显示文本反解
        (鸟点名含" ("时split反解会匹配失灵)。"""
        cur = self.spot_filter.currentData()
        self.spot_filter.blockSignals(True)
        self.spot_filter.clear()
        self.spot_filter.addItem(t("鸟点: 全部", "Spot: all"), None)
        for sp in self.lib.spots_overview():
            self.spot_filter.addItem(f"{sp['name']} ({sp['n_photos']})",
                                     sp["name"])
        idx = self.spot_filter.findData(cur)
        self.spot_filter.setCurrentIndex(idx if idx >= 0 else 0)
        self.spot_filter.blockSignals(False)

    def _rebuild_chips(self):
        """重建胶囊行(1.0鸟种墙折叠): 范围内鸟种(数量降序)+全部; 无范围
        且未筛选=隐藏。年/月级(_group_level!="day")且超过3行→折叠为前
        3行整枚胶囊(与布局同算法试排, 恰3整行绝不裁半行)+页脚「展开全部
        N 种 ▾」; 展开时胶囊搬进QScrollArea(上限=页高45%, 树+照片流至少
        留~55%), 页脚变「收起 ▴」且常驻滚动区外。日级=整墙平铺不设上限
        (原行为); ≤3行时无切换钮、无滚动区。提示语在页脚(_build_ui建)。"""
        rows = self._scope_rows()
        if not rows and not self._tl_sp:
            self.chips_card.setVisible(False)
            self._chips_capped = False
            return
        while self.chips_lay.count():
            it = self.chips_lay.takeAt(0)
            if it.widget():
                it.widget().hide()       # 先摘出视区: 上一轮show过的胶囊等
                it.widget().deleteLater()   # deleteLater落地前不许再画

        from PySide6.QtWidgets import QPushButton
        def _chip(text, code):
            # 胶囊=可勾选的 QPushButton#Chip(2026-11-30审视: 选中态原来各页
            # 各写各的 QLabel 内联样式, 现统一走全局QSS的 :checked)
            sel = (self._tl_sp == code)
            c = QPushButton(text)
            c.setObjectName("Chip")
            c.setCheckable(True)
            c.setChecked(sel)
            c.setCursor(Qt.PointingHandCursor)
            c.mousePressEvent = lambda e, cd=code: self._pick_species(cd)
            self.chips_lay.addWidget(c)
            # 立即show(同month_view._add_content的做法): 未show的控件在
            # 布局里是"空项", QWidgetItem.sizeHint()报0——下面的折叠试排
            # (_chips_flow_fit)会全测成1行, 折叠判定失灵
            c.show()

        names: dict[str, str] = {}
        for v in self._raw.values():
            for p in v:
                mc = p.get("main_code")
                if mc and mc not in names:
                    names[mc] = sname(p.get("sp_cn") or "", p.get("sp_en") or "")
        agg: dict[str, int] = {}
        for p in rows:
            mc = p.get("main_code")
            if mc:
                agg[mc] = agg.get(mc, 0) + 1
        _chip(t(f"全部 {len(rows)}", f"All {len(rows)}"), None)
        ordered = sorted(agg.items(), key=lambda kv: (-kv[1], kv[0]))
        for code, n in ordered:
            _chip(f"{names.get(code, code)} ×{n}", code)
        self._chips_total = len(ordered)
        self._chips_tip.setText(t(
            "点鸟种只看该种（当前范围内）；再点一次恢复全部",
            "Click a species to filter within the current range; "
            "click again for all"))
        # 折叠形态判定: 日级永远整墙平铺; 年/月级按平铺宽度(卡片宽-左右
        # margins)试排超过3行才可折叠——行数/前3行能放几枚都由
        # _chips_flow_fit 与布局同算法得出, 宽度变化走 _refit_chips 重排
        total_rows, fit_n, _h3 = self._chips_flow_fit(self._chips_flow_width())
        capped = (getattr(self, "_group_level", "month") != "day"
                  and total_rows > 3)
        self._chips_capped = capped
        if capped and not self._chips_open:
            # 折叠: 只保留前3行放得下的整枚胶囊(数量降序=先见高产的), 其余删除
            while self.chips_lay.count() > fit_n:
                it = self.chips_lay.takeAt(self.chips_lay.count() - 1)
                if it.widget():
                    it.widget().hide()   # 同上: 防deleteLater落地前叠在左上角
                    it.widget().deleteLater()
            self._chips_toggle.setText(t(
                f"展开全部 {self._chips_total} 种 ▾",
                f"Show all {self._chips_total} species ▾"))
        elif capped:
            self._chips_toggle.setText(t("收起 ▴", "Collapse ▴"))
        self._shape_chips_card(capped)
        # 生效鸟种筛选行(1.0): 折叠时被选中的胶囊可能不在前3行, 这里常驻
        # 一行「正在只看：X ×N [显示全部]」, ×N与胶囊同口径
        self._update_chips_active(agg, names)
        self.chips_card.setVisible(True)
        if capped and self._chips_open:
            # 首帧滚动区viewport宽还没定: 布局稳一拍后按真实宽度校正上限
            QTimer.singleShot(0, self._refit_chips)

    def _chips_flow_width(self) -> int:
        """胶囊墙平铺时的可用宽度=chips_inner实际能拿到的宽: 卡宽-卡
        QSS边框(1px×2, 经contentsRect取)-卡v布局margins 16×2。卡片隐藏
        时几何还是默认构造值(实测640), 不可信——按页宽-页面margins
        28×2推算(卡横跨内容行, 两者相等)。试排宽度与实际排布同口径,
        折叠前3行才不会因几px之差把胶囊挤到第4行。"""
        if self.chips_card.isVisible():
            w = self.chips_card.contentsRect().width()
        else:
            w = max(300, self.width() - 56) - 2   # -2: 卡QSS边框 1px×2
        return max(200, w - 32)                   # -32: 卡v margins 16×2

    def _chips_flow_fit(self, width: int) -> tuple:
        """按FlowLayout._do_layout同一算法在width下试排当前胶囊,
        返回(总行数, 前3行放得下的胶囊数, 前3行占高px)。折叠「只露3整
        行」的上限由这里得出——与实际排布同口径, 保证绝不出现半行裁切。"""
        m = self.chips_lay.contentsMargins()
        sp = self.chips_lay.spacing()
        x, y = m.left(), m.top()
        line_h = 0
        rows = 0
        fit_n = 0                  # 前3行(行号0~2)放下的胶囊数
        h3 = 0
        for i in range(self.chips_lay.count()):
            hint = self.chips_lay.itemAt(i).sizeHint()
            nx = x + hint.width() + sp
            if nx - sp > width - m.right() and line_h > 0:
                rows += 1          # 第rows行(1基)排完折行
                if rows == 3:
                    h3 = y + line_h + m.bottom()
                    fit_n = i      # item i起进入第4行: 前3行=i枚
                x = m.left()
                y = y + line_h + sp
                line_h = 0
                nx = x + hint.width() + sp
            x = nx
            line_h = max(line_h, hint.height())
        rows += 1                  # 末行
        if rows <= 3:              # 总共不超3行: 全放得下
            h3 = y + line_h + m.bottom()
            fit_n = self.chips_lay.count()
        return rows, fit_n, h3

    def _shape_chips_card(self, capped: bool):
        """鸟种墙形态(1.0): chips_inner在card_v(平铺)与chips_scroll(年/
        月级展开)之间搬运, 全程同一实例(setWidget/takeWidget只换父不销毁);
        「正在只看」行与页脚(提示+切换钮)在滚动区外常驻——展开态也能随时
        收起/清筛选。展开时滚动区钉在min(整墙自然高, 页高45%): 内容少
        则恰好贴合不露滚动条, 多则滚动, 时间树+照片流始终留主体。"""
        card_v = self.chips_card.layout()
        want_scroll = capped and self._chips_open
        in_scroll = (self.chips_inner.parentWidget()
                     is self.chips_scroll.viewport())
        if want_scroll and not in_scroll:
            idx = card_v.indexOf(self.chips_inner)
            if idx >= 0:
                card_v.takeAt(idx)         # 只摘布局项, 控件不销毁
            self.chips_scroll.setWidget(self.chips_inner)
            self.chips_inner.show()
        elif not want_scroll and in_scroll:
            self.chips_scroll.takeWidget()   # 所有权归还(不deleteLater)
            card_v.insertWidget(card_v.indexOf(self.chips_scroll),
                                self.chips_inner)
            self.chips_inner.show()
        self.chips_scroll.setVisible(want_scroll)
        self._chips_toggle.setVisible(capped)   # 日级/≤3行: 无切换钮
        if want_scroll:
            w = max(200, self.chips_scroll.viewport().width()
                    or self._chips_flow_width())
            nat = self.chips_lay.heightForWidth(w)
            cap = max(160, int(self.height() * 0.45))
            # 固定高=min(整墙自然高, 页高45%): 内容少则恰好贴合不留空洞,
            # 多则钉在45%上限滚动——sizeHint不可靠(QScrollArea按内容放大),
            # 必须显式钉住, 否则胶囊下方会留一大块空白
            self.chips_scroll.setFixedHeight(min(nat + 2, cap))

    def _toggle_chips_wall(self):
        """鸟种墙展开/收起(1.0): 年/月级且胶囊超3行时页脚切换钮;
        换树节点回折叠见 month_view._on_tree_click。"""
        self._chips_open = not self._chips_open
        self._rebuild_chips()

    def _refit_chips(self):
        """窗口尺寸变化→鸟种墙重排(1.0, 挂_resize_debounce防抖): 折叠态
        按新宽度重算前3行放得下的胶囊(高度仍恰为3行); 展开态把滚动区
        钉回min(整墙自然高, 页高45%)。"""
        if not self.chips_card.isVisible() or not self._chips_capped:
            return
        if self._chips_open:
            cap = max(160, int(self.height() * 0.45))
            w = max(200, self.chips_scroll.viewport().width()
                    or self._chips_flow_width())
            self.chips_scroll.setFixedHeight(
                min(self.chips_lay.heightForWidth(w) + 2, cap))
        else:
            self._rebuild_chips()      # 重建即按新宽度重排前3行

    def _update_chips_active(self, agg: dict, names: dict):
        """「正在只看」行(1.0): 鸟种筛选生效时显示 X ×N + [显示全部]。
        筛选条的活性胶囊只管六维下拉(filters._rebuild_filter_chips),
        鸟种筛选不在其中——折叠/滚走都仍可见、可一键清除。"""
        if not self._tl_sp:
            self._chips_active_row.setVisible(False)
            return
        name = names.get(self._tl_sp, self._tl_sp)
        self._chips_active.setText(t(
            f"正在只看：{name} ×{agg.get(self._tl_sp, 0)}",
            f"Showing only: {name} ×{agg.get(self._tl_sp, 0)}"))
        self._chips_active_clear.setText(t("显示全部", "Show all"))
        self._chips_active_row.setVisible(True)

    def _clear_species_filter(self):
        """「正在只看」行的[显示全部]: 清掉鸟种筛选(_pick_species传当前
        code即toggle回None, 与再点一次胶囊同语义)。"""
        if self._tl_sp:
            self._pick_species(self._tl_sp)

    def _pick_species(self, code):
        """胶囊点击: 筛选/取消该鸟种。1.0鸟种墙改: 只在当前范围(树点击
        的年/月/日)内生效(refresh按_chips_key收窄), ×N与所见照片同口径;
        再点一次恢复全部; 换树节点筛选跟着换范围。"""
        self._tl_sp = None if self._tl_sp == code else code
        self.refresh(force=True)

    def _caption(self, ph: dict) -> str:
        """缩略图说明=鸟种+鸟点(0.8.6用户, 鸟点详情是时间+鸟种的对偶)。"""
        parts = []
        if ph.get("main_code"):
            sp = sname(ph.get("sp_cn") or "", ph.get("sp_en") or "")
            if sp:
                parts.append(sp)
        spot = ph.get("spot_short") or ph.get("spot_name") or ""
        if spot:
            parts.append(spot)
        return " · ".join(parts)

    def _apply_view_filters(self, raw: dict) -> dict:
        """评分/选片/标签/作品集/鸟点/置信 六维叠加过滤
        (c8自refresh切出; 只动视图, 全部选'全部'即还原)。"""
        # 评分/选片筛选(1.0冲刺①+⑨): 只动视图, 与鸟种胶囊叠加
        ri = self.rating_filter.currentIndex() if hasattr(self, "rating_filter") else 0
        pi = self.pick_filter.currentIndex() if hasattr(self, "pick_filter") else 0
        if ri:
            if ri == 6:        # 未评星
                raw = {ym: [p for p in v if not (p.get("rating") or 0)]
                       for ym, v in raw.items()}
            else:              # ★ri+
                raw = {ym: [p for p in v if (p.get("rating") or 0) >= ri]
                       for ym, v in raw.items()}
            raw = {ym: v for ym, v in raw.items() if v}
        if pi:
            want = ("", "keep", "pending", "reject", "")[pi]
            if pi == 4:        # 未标
                raw = {ym: [p for p in v if not (p.get("pick") or "")]
                       for ym, v in raw.items()}
            else:
                raw = {ym: [p for p in v if (p.get("pick") or "") == want]
                       for ym, v in raw.items()}
            raw = {ym: v for ym, v in raw.items() if v}
        # 标签筛选(1.0冲刺⑭): 批量map避免逐张查询
        ti = self.tag_filter.currentIndex() if hasattr(self, "tag_filter") else 0
        if ti:
            tag_id = self.tag_filter.itemData(ti)
            tagged = {r["photo_id"] for r in self.lib.conn.execute(
                "SELECT photo_id FROM photo_tags WHERE tag_id=?", (tag_id,))}
            raw = {ym: [p for p in v if p["id"] in tagged]
                   for ym, v in raw.items()}
            raw = {ym: v for ym, v in raw.items() if v}
        # 作品集筛选(UI重设计c3): 同标签套路, 批量map避免逐张查询
        ci_col = (self.col_filter.currentIndex()
                  if hasattr(self, "col_filter") else 0)
        if ci_col:
            cid = self.col_filter.itemData(ci_col)
            in_col = {r["photo_id"] for r in self.lib.conn.execute(
                "SELECT photo_id FROM collection_photos WHERE collection_id=?",
                (cid,))}
            raw = {ym: [p for p in v if p["id"] in in_col]
                   for ym, v in raw.items()}
            raw = {ym: v for ym, v in raw.items() if v}
        # 鸟点筛选(1.0冲刺⑤)
        si = self.spot_filter.currentIndex() if hasattr(self, "spot_filter") else 0
        if si:
            spot_name = self.spot_filter.itemData(si)   # 准确名字在itemData
            raw = {ym: [p for p in v
                        if (p.get("spot_name") or "") == spot_name]
                   for ym, v in raw.items()}
            raw = {ym: v for ym, v in raw.items() if v}
        # 识别把握筛选: 第1档「待复核」统一走 review_pending_sql 语义
        # (全 rank: 多鸟照片任意一条记录待复核即筛出; 已确认/已复核的
        # 低置信记录与 source='whole' 均由同一谓词判定, 不再只看主记录)
        ci = self.conf_filter.currentIndex() if hasattr(self, "conf_filter") else 0
        if ci:
            if ci == 1:
                pending_ids = self.lib.review_pending_photo_ids()
                raw = {ym: [p for p in v if p["id"] in pending_ids]
                       for ym, v in raw.items()}
            elif ci == 2:
                raw = {ym: [p for p in v if (p.get("main_conf") or 0) >= 0.5]
                       for ym, v in raw.items()}
            elif ci == 3:
                raw = {ym: [p for p in v if (p.get("main_conf") or 0) >= 0.8]
                       for ym, v in raw.items()}
            else:            # 无识别
                raw = {ym: [p for p in v if p.get("main_conf") is None]
                       for ym, v in raw.items()}
            raw = {ym: v for ym, v in raw.items() if v}
        # 建议星筛选(模块二 D2): 「有建议星未采纳」复用唯一权威谓词
        # adoptable_auto_rating_ids()(auto_rating 1–3 且 rating=0, 按 photo)
        suggest_i = (self.suggest_filter.currentIndex()
                     if hasattr(self, "suggest_filter") else 0)
        if suggest_i:
            adopt_ids = set(self.lib.adoptable_auto_rating_ids())
            raw = {ym: [p for p in v if p["id"] in adopt_ids]
                   for ym, v in raw.items()}
            raw = {ym: v for ym, v in raw.items() if v}
        return raw

    # ---------- P2-14: 时间线排序(只改视图顺序, 不改数据) ----------
    _SORT_MODES = ("time_desc", "time_asc", "rating_desc",
                   "import_desc", "keep")

    def _sort_mode(self) -> str:
        cmb = getattr(self, "sort_combo", None)
        try:
            mode = cmb.currentData() if cmb is not None else None
        except RuntimeError:
            mode = None
        return mode if mode in self._SORT_MODES else "time_desc"

    @staticmethod
    def _sort_ts(ph: dict) -> str:
        """排序用拍摄时间(EXIF冒号→ISO前缀, 字典序=时间序)。"""
        s = str(ph.get("taken_at") or "")
        if len(s) >= 10 and s[4] in ":-":
            return s[:10].replace(":", "-") + s[10:]
        return s

    def _apply_sort(self, raw: dict) -> dict:
        """P2-14: 按排序下拉调整视图顺序(只返回新 dict, 不碰库/不改筛选)。

        月块仍按拍摄月分组: 拍摄时间正序把月块翻成旧→新并按时间升序;
        导入顺序按月内最近导入 id 排月块、月内按 id 降序; 星级/保留状态
        保留月块顺序, 月内按星级降序/保留→待定→拒绝→未标(同档仍按
        拍摄时间新→旧)。默认拍摄时间倒序原样返回——保持旧版顺序, 不因
        同秒/缺时间照片被重排。"""
        mode = self._sort_mode()
        if mode == "time_desc" or not raw:
            return raw
        known = [k for k in raw if len(k) >= 7 and k[4] == "-"]
        kset = set(known)
        unknown = [k for k in raw if k not in kset]
        if mode == "time_asc":
            keys = sorted(known) + unknown
        elif mode == "import_desc":
            keys = sorted(
                known,
                key=lambda k: max((int(p.get("id") or 0) for p in raw[k]),
                                  default=0),
                reverse=True) + unknown
        else:
            keys = list(raw.keys())
        out: dict = {}
        for ym in keys:
            rows = list(raw.get(ym) or [])
            if not rows:
                continue
            if mode == "time_asc":
                rows.sort(key=lambda p: (
                    self._sort_ts(p) == "", self._sort_ts(p),
                    int(p.get("id") or 0)))
            elif mode == "import_desc":
                rows.sort(key=lambda p: int(p.get("id") or 0), reverse=True)
            else:
                # 先铺底: 拍摄时间新→旧(稳定排序), 再按主排序键稳定排
                rows.sort(key=lambda p: (
                    self._sort_ts(p), int(p.get("id") or 0)), reverse=True)
                if mode == "rating_desc":
                    rows.sort(key=lambda p: int(p.get("rating") or 0),
                              reverse=True)
                elif mode == "keep":
                    prio = {"keep": 0, "pending": 1, "reject": 2, "": 3}
                    rows.sort(key=lambda p: prio.get(p.get("pick") or "", 3))
            out[ym] = rows
        return out

    def _build_fbar(self):
        """筛选条(c8自_build_ui切出; TL5 2026-12-13收成一行):
        高频三筛(星级/选片/鸟点)直接排首行, 低频三筛(标签/作品集/识别把握)
        收进「更多筛选 ▾」弹出面板; 之后是活动筛选胶囊(每个生效筛选一枚,
        点×清除, 末尾「清除全部」)。六个下拉仍是WP-Q记忆的那六个控件——
        只是位置重排, filters_state / apply_filters_state / set_filters 不变。
        FlowLayout宽时一行, 窄窗口自动折行(照现有做法)。"""
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QComboBox, QToolButton
        from ...theme.widgets import FlowLayout
        fbar = FlowLayout(spacing=10, compact_hint=True)
        self.fbar = fbar
        self.rating_filter = QComboBox()
        self.rating_filter.addItems([
            t("星级: 全部", "Rating: all"), t("★1+", "★1+"), t("★2+", "★2+"),
            t("★3+", "★3+"), t("★4+", "★4+"), t("★5", "★5"),
            t("未评星", "Unrated")])
        self.rating_filter.setCursor(Qt.PointingHandCursor)
        self.rating_filter.currentIndexChanged.connect(
            lambda _: self.refresh(force=True))
        fbar.addWidget(self.rating_filter)
        self.pick_filter = QComboBox()
        self.pick_filter.addItems([
            t("选片: 全部", "Pick: all"), t("保留", "Keep"), t("待定", "Pending"),
            t("拒绝", "Reject"), t("未标", "Unmarked")])
        self.pick_filter.setCursor(Qt.PointingHandCursor)
        self.pick_filter.currentIndexChanged.connect(
            lambda _: self.refresh(force=True))
        fbar.addWidget(self.pick_filter)
        # 鸟点/识别把握(1.0冲刺⑤组合筛选: 多维下拉叠加, 全部只动视图)
        # TL5: 鸟点高频留首行; 标签/作品集/识别把握三个控件只在「更多筛选」
        # 弹出面板里显示(控件本身不挪进任何布局, 由面板show时addRow挂入,
        # 引用全程有效——WP-Q筛选记忆与verify脚本都按属性直接访问)
        self.spot_filter = QComboBox()
        self.spot_filter.addItem(t("鸟点: 全部", "Spot: all"), None)
        self.spot_filter.setCursor(Qt.PointingHandCursor)
        self.spot_filter.currentIndexChanged.connect(
            lambda _: self.refresh(force=True))
        fbar.addWidget(self.spot_filter)
        # P2-14: 排序下拉(只改视图顺序, 不改数据; 默认=拍摄时间倒序与旧版
        # 一致; 放在筛选条里但不算"生效筛选"胶囊, 也不入 tl_filters 记忆).
        self.sort_combo = QComboBox()
        for label_zh, label_en, mode in (
                ("排序: 拍摄时间 新→旧", "Sort: time, newest first",
                 "time_desc"),
                ("排序: 拍摄时间 旧→新", "Sort: time, oldest first",
                 "time_asc"),
                ("排序: 星级 高→低", "Sort: rating, high to low",
                 "rating_desc"),
                ("排序: 导入顺序（新→旧）", "Sort: import order (newest first)",
                 "import_desc"),
                ("排序: 保留状态", "Sort: keep state", "keep")):
            self.sort_combo.addItem(t(label_zh, label_en), mode)
        self.sort_combo.setCursor(Qt.PointingHandCursor)
        self.sort_combo.setToolTip(t(
            "只改变时间线里的显示顺序，不修改照片数据",
            "Changes only the display order on the timeline; photo data is "
            "not modified"))
        self.sort_combo.currentIndexChanged.connect(
            lambda _: self.refresh(force=True))
        fbar.addWidget(self.sort_combo)
        self.tag_filter = QComboBox()
        self.tag_filter.addItem(t("标签: 全部", "Tags: all"), None)
        self.tag_filter.setCursor(Qt.PointingHandCursor)
        self.tag_filter.currentIndexChanged.connect(
            lambda _: self.refresh(force=True))
        # 作品集筛选(UI重设计c3, 补⑮"只能加不能看"缺口):
        # 与其余筛选叠加; 作品集页「在时间线查看」经 apply_collection_filter 联动
        self.col_filter = QComboBox()
        self.col_filter.addItem(t("作品集: 全部", "Collections: all"), None)
        self.col_filter.setCursor(Qt.PointingHandCursor)
        self.col_filter.currentIndexChanged.connect(
            lambda _: self.refresh(force=True))
        self.conf_filter = QComboBox()
        self.conf_filter.addItems([
            t("识别把握: 全部", "Confidence: all"),
            t("待复核(<50%)", "Pending (<50%)"),
            t("≥50%", "≥50%"), t("≥80%", "≥80%"),
            t("无识别", "Unidentified")])
        self.conf_filter.setCursor(Qt.PointingHandCursor)
        self.conf_filter.currentIndexChanged.connect(
            lambda _: self.refresh(force=True))
        # 建议星筛选(模块二): 只收「有建议星未采纳」一档, 与采纳条件同谓词
        # (auto_rating 1–3 且 rating=0, 按 photo 去重); 收在「更多筛选」面板
        self.suggest_filter = QComboBox()
        self.suggest_filter.addItem(t("建议星: 全部", "Suggestions: all"), None)
        self.suggest_filter.addItem(
            t("有建议星未采纳", "Unadopted suggestions"), "adoptable")
        self.suggest_filter.setCursor(Qt.PointingHandCursor)
        self.suggest_filter.currentIndexChanged.connect(
            lambda _: self.refresh(force=True))
        # 「更多筛选 ▾」(TL5): 点击弹出面板收纳上面三个低频下拉
        self.more_filter_btn = QToolButton()
        self.more_filter_btn.setObjectName("ToolsBtn")   # 全局QSS带▾箭头
        self.more_filter_btn.setText(t("更多筛选", "More filters"))
        self.more_filter_btn.setCursor(Qt.PointingHandCursor)
        self.more_filter_btn.setToolTip(t(
            "标签 / 作品集 / 识别把握 / 建议星 筛选",
            "Filter by tags / collections / confidence / suggestions"))
        self.more_filter_btn.clicked.connect(self._show_more_filters)
        fbar.addWidget(self.more_filter_btn)
        self._fbar_extras: list = []   # 活动胶囊+清除全部(refresh里重建)
        # 筛选记忆(WP-Q1): 任一下拉变化 → 300ms防抖存 tl_filters
        # (读写集中在 _schedule_filter_save / _save_filters_state 等方法)
        for cmb in (self.rating_filter, self.pick_filter, self.tag_filter,
                    self.col_filter, self.spot_filter, self.conf_filter,
                    self.suggest_filter):
            cmb.currentIndexChanged.connect(
                lambda _i: self._schedule_filter_save())
        return fbar

    # ---------- 「更多筛选」弹出面板 + 活动筛选胶囊(TL5 2026-12-13) ----------

    def _show_more_filters(self):
        """「更多筛选 ▾」点击: 在按钮正下方弹出面板(标签/作品集/识别把握)。
        照 ThemedDateEdit 的 _DatePopup 做法(QDialog+Qt.Popup, 点外面自动关);
        面板随页面懒建常驻(只show/hide), 保证三个下拉的控件引用全程有效。"""
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QDialog, QFormLayout
        panel = getattr(self, "_more_panel", None)
        if panel is None:
            panel = QDialog(self, Qt.Popup)
            panel.setObjectName("Card")
            form = QFormLayout(panel)
            form.setContentsMargins(14, 12, 14, 12)
            form.setSpacing(8)
            for label, cmb in ((t("标签", "Tags"), self.tag_filter),
                               (t("作品集", "Collections"), self.col_filter),
                               (t("识别把握", "Confidence"), self.conf_filter),
                               (t("建议星", "Suggested stars"),
                                self.suggest_filter)):
                cmb.setMinimumWidth(200)
                form.addRow(label, cmb)
            self._more_panel = panel
        panel.adjustSize()
        pos = self.more_filter_btn.mapToGlobal(QPoint(0, self.more_filter_btn.height()))
        panel.move(max(8, pos.x()), pos.y() + 4)
        panel.show()

    def _active_filters(self) -> list:
        """当前生效的筛选(下拉序号>0), [(下拉, 显示文本)]按行序。"""
        acts = []
        for cmb in (self.rating_filter, self.pick_filter, self.spot_filter,
                    self.tag_filter, self.col_filter, self.conf_filter,
                    self.suggest_filter):
            if cmb.currentIndex() > 0:
                acts.append((cmb, cmb.currentText()))
        return acts

    def _rebuild_filter_chips(self):
        """活动筛选胶囊(TL5): 每个生效筛选一枚「当前值 ×」, 点×清除该项;
        末尾「清除全部」。在 refresh 里调用(下拉变化必走refresh(force=True)
        →胶囊随筛选取值重建; 鸟种胶囊行是另一套, 不在这管)。"""
        for w in getattr(self, "_fbar_extras", []):
            try:
                self.fbar.removeWidget(w)
                w.deleteLater()
            except RuntimeError:
                pass   # 上一轮refresh拆过的僵尸胶囊
        extras = self._fbar_extras = []
        acts = self._active_filters()
        for cmb, label in acts:
            chip = QPushButton(f"{label} ×")
            chip.setObjectName("Chip")
            chip.setCursor(Qt.PointingHandCursor)
            chip.setToolTip(t("点 × 清除该筛选", "Click × to clear this filter"))
            chip.clicked.connect(lambda _=False, _c=cmb: self._clear_one_filter(_c))
            self.fbar.addWidget(chip)
            extras.append(chip)
        if acts:
            cb = QPushButton(t("清除全部", "Clear all"))
            cb.setObjectName("Chip")
            cb.setCursor(Qt.PointingHandCursor)
            cb.clicked.connect(self._clear_all_filters)
            self.fbar.addWidget(cb)
            extras.append(cb)
        self.fbar.invalidate()

    def _clear_one_filter(self, cmb):
        """胶囊×: 还原该项为「全部」(信号不挡→refresh(force)+存筛选自触发)。"""
        if cmb.currentIndex() != 0:
            cmb.setCurrentIndex(0)

    def _clear_all_filters(self):
        """「清除全部」(TL5): 全部筛选一起还原为「全部」后刷新一次。
        R5(2026-12): 「清除全部」必须真的清全部——鸟种胶囊筛选也一并清掉。
        (批次1验收修正: 有鸟种筛选时先把 _tl_sp 置 None 再统一刷新一次,
         不再经 _clear_species_filter→_pick_species 二次 refresh;
         _chips_active_row 的显隐由 refresh 内的 _update_chips_active 收拾。)"""
        combos = (self.rating_filter, self.pick_filter, self.tag_filter,
                  self.col_filter, self.spot_filter, self.conf_filter,
                  self.suggest_filter)
        for c in combos:
            c.blockSignals(True)
            c.setCurrentIndex(0)
            c.blockSignals(False)
        if self._tl_sp:
            self._tl_sp = None
        self.refresh(force=True)
        self._save_filters_state()

    # ---------- 筛选记忆(WP-Q1): 六维下拉值跨重启恢复(tl_filters键) ----------
    # 存的是下拉的"数据值"(「全部」存None; 评分/选片/置信无业务userData,
    # 按语义档位存——见类头注释)。读写集中在下面几个方法, 便于WP-TL重排。

    def filters_state(self) -> dict:
        """六维筛选当前值(tl_filters存储格式): None=「全部」。
        rating: 1~5=★N+ / "none"=未评星; pick: keep/pending/reject/none(未标);
        conf: low/ge50/ge80/none(无识别); tag/collection=id; spot=鸟点名。"""
        ri = (self.rating_filter.currentIndex()
              if hasattr(self, "rating_filter") else 0)
        pi = (self.pick_filter.currentIndex()
              if hasattr(self, "pick_filter") else 0)
        fi = (self.conf_filter.currentIndex()
              if hasattr(self, "conf_filter") else 0)
        out = {
            "rating": None if ri == 0 else ("none" if ri == 6 else ri),
            "pick": None if pi == 0 else self._FILTER_PICK[pi - 1],
            "tag": self.tag_filter.currentData(),
            "collection": self.col_filter.currentData(),
            "spot": self.spot_filter.currentData(),
            "conf": None if fi == 0 else self._FILTER_CONF[fi - 1],
        }
        # 兼容既有六维 tl_filters 存储: 建议星筛选未启用时不写键
        # (旧测试/旧库读到的仍是原六键); 启用时写 "adoptable"
        si = (self.suggest_filter.currentIndex()
              if hasattr(self, "suggest_filter") else 0)
        if si:
            out["suggest"] = "adoptable"
        return out

    def apply_filters_state(self, d: dict) -> None:
        """恢复六维筛选(WP-Q1): 键缺/值不认得=「全部」。
        只改下拉本身(全程挡信号不刷新), 调用方随后自行 refresh。"""
        combos = [getattr(self, n, None) for n in
                  ("rating_filter", "pick_filter", "tag_filter", "col_filter",
                   "spot_filter", "conf_filter", "suggest_filter")]
        for c in combos:
            if c is not None:
                c.blockSignals(True)
        try:
            for cmb, key, fn in (
                    (self.rating_filter, "rating", self._rating_index),
                    (self.pick_filter, "pick", self._pick_index),
                    (self.conf_filter, "conf", self._conf_index)):
                if cmb is None:
                    continue
                idx = fn(d.get(key))
                cmb.setCurrentIndex(idx if idx >= 0 else 0)
            # 标签/作品集/鸟点按itemData选中(id/名字); 值已不在列表里=「全部」
            for cmb, key in ((self.tag_filter, "tag"),
                             (self.col_filter, "collection"),
                             (self.spot_filter, "spot")):
                if cmb is None:
                    continue
                val = d.get(key)
                idx = cmb.findData(val) if val is not None else 0
                cmb.setCurrentIndex(idx if idx >= 0 else 0)
            # 建议星筛选: 仅 "adoptable" 启用, 缺键/其它值=「全部」
            s_cmb = getattr(self, "suggest_filter", None)
            if s_cmb is not None:
                s_cmb.setCurrentIndex(
                    1 if d.get("suggest") == "adoptable" else 0)
        finally:
            for c in combos:
                if c is not None:
                    c.blockSignals(False)

    def set_filters(self, rating=None, rating_min=None, pick=None, tag=None,
                    collection=None, spot=None, conf=None, suggest=None,
                    species=None, reset=False):
        """程序化设置筛选(WP-Q2 show_timeline_filtered 等调用): 传None=该项不动。
        rating: 1~5=★N+ / "none"=未评星; rating_min: int(★N+);
        pick: "keep"/"pending"/"reject"/"none"(未标);
        conf: "low"/"ge50"/"ge80"/"none"(无识别);
        tag/collection: id; spot: 鸟点名;
        species: 鸟种 code(P2-5 鸟种/鸟点详情「在时间线查看」; 同时把时间树
        范围复位到全库, 让该鸟种/鸟点的照片全部可见);
        suggest: True="有建议星未采纳", False=清除该项;
        reset: True=先把全部筛选维度(六/七维下拉、鸟种胶囊、时间树范围与日
        聚焦)还原为「全部」, 再套用本次传入项(智能视图卡等跳转用, 避免旧
        残留筛选把目标结果交成空集)。
        设置后刷新一次并存 tl_filters。"""
        if reset:
            # 与 _clear_all_filters 同口径清空六维+建议星+鸟种胶囊+树范围/
            # 日聚焦; 仅改控件/页面状态(挡信号), 刷新与落库由本方法末尾统一做
            combos = (self.rating_filter, self.pick_filter, self.tag_filter,
                      self.col_filter, self.spot_filter, self.conf_filter,
                      getattr(self, "suggest_filter", None))
            for c in combos:
                if c is not None:
                    c.blockSignals(True)
            try:
                for c in combos:
                    if c is not None:
                        c.setCurrentIndex(0)
            finally:
                for c in combos:
                    if c is not None:
                        c.blockSignals(False)
            self._tl_sp = None
            self._chips_key = None
            self._chips_all = False
            self._chips_open = False
            self._group_level = "month"
            self._group_day = None
        plan = []
        if rating is not None:
            plan.append((self.rating_filter, self._rating_index(rating)))
        if rating_min is not None:
            plan.append((self.rating_filter, self._rating_index(rating_min)))
        if pick is not None:
            plan.append((self.pick_filter, self._pick_index(pick)))
        if conf is not None:
            plan.append((self.conf_filter, self._conf_index(conf)))
        if suggest is not None:
            plan.append((self.suggest_filter, 1 if suggest else 0))
        # P2-5: 鸟种筛选走鸟种胶囊(_tl_sp); 从详情页带上下文回来时把树
        # 范围/日聚焦复位到全库(P2-3 的全库范围), 胶囊墙显示全库统计。
        if species is not None:
            self._tl_sp = species or None
            self._chips_key = None
            self._group_level = "month"
            self._group_day = None
            self._chips_all = bool(self._tl_sp)
        elif spot is not None:
            # 从鸟点详情回来: 同样复位日期树范围, 否则上次日聚焦会吃掉
            # 该鸟点在其他日期的照片
            self._chips_key = None
            self._group_level = "month"
            self._group_day = None
            self._chips_all = bool(getattr(self, "_tl_sp", None))

        def _set_data(combo, val, refresh_fn):
            """按itemData选中; 值还没进下拉(新作品集等)就重填一次再找。"""
            if combo is None or val is None:
                return
            idx = combo.findData(val)
            if idx < 0 and refresh_fn is not None:
                refresh_fn()
                idx = combo.findData(val)
            if idx >= 0:
                combo.setCurrentIndex(idx)

        combos = (self.rating_filter, self.pick_filter, self.tag_filter,
                  self.col_filter, self.spot_filter, self.conf_filter,
                  getattr(self, "suggest_filter", None))
        for c in combos:
            if c is not None:
                c.blockSignals(True)
        try:
            for cmb, idx in plan:
                if idx >= 0:
                    cmb.setCurrentIndex(idx)
            _set_data(self.tag_filter, tag, self._refresh_tag_filter)
            _set_data(self.col_filter, collection, self._refresh_col_filter)
            _set_data(self.spot_filter, spot, self._refresh_spot_filter)
        finally:
            for c in combos:
                if c is not None:
                    c.blockSignals(False)
        self.refresh(force=True)
        self._save_filters_state()

    def _schedule_filter_save(self):
        """任一下拉变化 → 300ms防抖落库(页面隐藏时由 on_page_hidden 立即存)。"""
        if getattr(self, "_filter_save_timer", None) is None:
            self._filter_save_timer = QTimer(self)
            self._filter_save_timer.setSingleShot(True)
            self._filter_save_timer.setInterval(300)
            self._filter_save_timer.timeout.connect(self._save_filters_state)
        self._filter_save_timer.start()

    def _save_filters_state(self):
        """六维筛选数据值存 tl_filters(JSON)。
        存筛选绝不能把异常抛进Qt事件处理: 库连接已关(测试脚本关库后才拆
        页面, hide钩子仍会被调到)→sqlite3.Error; 下拉控件已拆→RuntimeError;
        一律静默跳过本次保存。"""
        try:
            self.lib.set_setting(
                "tl_filters",
                json.dumps(self.filters_state(), ensure_ascii=False))
        except (TypeError, ValueError, sqlite3.Error, RuntimeError):
            pass

    def on_page_hidden(self):
        """离开时间线(主窗口切页)时立即落库一次, 不等防抖(顺手停掉防抖)。"""
        timer = getattr(self, "_filter_save_timer", None)
        if timer is not None:
            timer.stop()
        self._save_filters_state()

    def _restore_tl_filters(self):
        """页面构造完成后恢复上次筛选(WP-Q1): 先填好标签/作品集/鸟点三个
        动态下拉(findData才找得到), 再套存的值; 首次refresh自然带上。"""
        raw = self.lib.get_setting("tl_filters", "")
        if not raw:
            return
        try:
            d = json.loads(raw)
        except ValueError:
            return
        if not isinstance(d, dict):
            return
        self._refresh_tag_filter()
        self._refresh_col_filter()
        self._refresh_spot_filter()
        self.apply_filters_state(d)
