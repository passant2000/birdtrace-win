# -*- coding: utf-8 -*-
"""时间线月视图(c8): 月块渲染+时间树(整树重建加固)+自适应重排+缩略图。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import (QObject, QPoint, QSize, QRunnable, Qt,
                            QTimer, Signal)
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QApplication, QFrame,
                               QHBoxLayout, QLabel,
                               QPushButton, QScrollArea,
                               QSizePolicy, QSpacerItem, QTreeWidget,
                               QTreeWidgetItem,
                               QTreeWidgetItemIterator,
                               QVBoxLayout, QWidget)

from ...i18n import t, sname, tn
from ... import theme
from ...core.offline import classify_paths
from ...media import ensure_thumbnail, thumb_file
from ...theme.widgets import PhotoGridItem, grid_tile_of, ThemedDateEdit


class _ThumbSignals(QObject):
    ready = Signal(int, str, int, bool)   # photo_id, file_hash, 尺寸, 是否真做了


class _ThumbJob(QRunnable):
    """后台生成一张缺失的缩略图(不阻塞UI, 不碰数据库)。

    与鸟种页 _ThumbJob 同一套路(线程池+信号回传)。wanted=屏上还等着这张
    缩略图的 photo_id 集合(GUI线程维护): 快速滚过的行不做, 直接回。
    """

    def __init__(self, lib_root, pid: int, path: str, fhash: str,
                 size: int, sig: _ThumbSignals, wanted: set, stop: dict):
        super().__init__()
        self._root = lib_root
        self._pid = pid
        self._path = path
        self._fhash = fhash
        self._size = size
        self._sig = sig
        self._wanted = wanted
        self._stop = stop

    def run(self):
        tried = False
        try:
            if not self._stop.get("stop") and self._pid in self._wanted:
                tried = True
                ensure_thumbnail(self._root, self._path, self._fhash,
                                 self._size)
        except Exception:
            pass
        if self._stop.get("stop"):
            return                # 应用正在退出: 不再回传
        try:
            self._sig.ready.emit(self._pid, self._fhash, self._size, tried)
        except RuntimeError:
            pass                  # 页面已销毁


class _ScanSignals(QObject):
    done = Signal(int, object)   # 载荷 = (快照代数, classify_paths 结果 dict)


class _FileScanJob(QRunnable):
    """后台做一次全库原图可用性判定(WP-V2 2026-12-13: 时间线刷新不再
    等扫描)。作业里只做纯文件系统判定(classify_paths 逐卷 stat)——绝不
    碰数据库和任何控件, 回写 photos.missing 由界面线程在回传后做。
    stop=页面退出标记(要求停就返回 None 且不再回传, 被打断的扫描不回写)。
    gen=快照代数(WP-V2代际守卫): 快照期间库状态被推进过(relink/同步
    扫描)回传会对不上号, 由界面线程整份丢弃——旧结果不得覆盖新库状态。
    """

    def __init__(self, rows: list, gen: int, sig: _ScanSignals, stop: dict):
        super().__init__()
        self._rows = rows
        self._gen = gen
        self._sig = sig
        self._stop = stop

    def run(self):
        cls = None
        try:
            cls = classify_paths(self._rows,
                                 stop=lambda: self._stop.get("stop"))
        except Exception:
            cls = None            # 出错按没扫到处理, 不回传不抛线程外
        if cls is None or self._stop.get("stop"):
            return
        try:
            self._sig.done.emit(self._gen, cls)
        except RuntimeError:
            pass                  # 页面已销毁


class _VirtualGrid(QWidget):
    """一个月份(或日期)块的虚拟网格(2026-12-13 大图库首刷优化)。

    旧实现把整块所有格子一次建成控件——2 万张库首刷 63 秒、内存涨 5GB。
    现在块只用「上占位 + 行容器 + 下拉伸」撑出总高(滚动条范围与旧实现
    一致), 只把视口附近的行真正建成控件; 滚动时区间里已有的行原样
    保留, 只增删进出区间的行(增量, 不整块重建)。格子的选中/角标/说明
    由 owner._make_grid_item 统一生成, 交互与旧实现一致。
    """

    BUFFER = 800          # 视口上下各多物化这么多像素(约 5 行)

    def __init__(self, owner, photos: list, cols: int, make_item):
        super().__init__()
        self._owner = owner
        self._photos = photos
        self._cols = max(1, int(cols))
        self._make_item = make_item
        # 行高(含行距): 与 PhotoGridItem 的 标签带高=max(18,round(tile/6)) 同式
        self.row_h = owner._tile + max(18, round(owner._tile / 6)) + 10
        self._rows = (len(photos) + self._cols - 1) // self._cols
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self._top_sp = QSpacerItem(1, 0, QSizePolicy.Policy.Minimum,
                                   QSizePolicy.Policy.Fixed)
        v.addItem(self._top_sp)
        self.host = QWidget()
        self.hlay = QVBoxLayout(self.host)
        self.hlay.setContentsMargins(0, 0, 0, 0)
        self.hlay.setSpacing(10)
        v.addWidget(self.host)
        v.addStretch(1)
        self.setFixedHeight(max(0, self._rows * self.row_h - 10))
        self._first = self._last = -1         # 已物化的行区间(闭区间), -1=无
        self._row_w: dict[int, tuple] = {}    # 行号→(行控件, [(pid, 格子)…])

    # ---- 物化区间 ----
    def set_range(self, first: int, last: int):
        """把已物化的行区间调成 first..last(增量: 区间内已有的行保留)。"""
        first = max(0, first)
        last = min(self._rows - 1, last)
        if first > last:
            self.release()
            return
        if (first, last) == (self._first, self._last):
            return
        for r in sorted(self._row_w):         # 回收离开区间的行
            if r < first or r > last:
                self._drop_row(r)
        have = sorted(self._row_w)
        lo = have[0] if have else first       # 没有存量=全是新增, 自上而下建
        hi = have[-1] if have else first - 1
        for r in range(lo - 1, first - 1, -1):    # 上方新增: 自下而上插到顶
            self._insert_row(0, r)
        for r in range(hi + 1, last + 1):         # 下方新增: 接到末尾
            self._insert_row(-1, r)
        self._first, self._last = first, last
        self._apply_heights()

    def release(self):
        """回收本块全部已物化的行(块总高不变)。"""
        if self._first < 0:
            return
        for r in sorted(self._row_w):
            self._drop_row(r)
        self._first = self._last = -1
        self._apply_heights()

    def _insert_row(self, idx: int, r: int):
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        base = r * self._cols
        pairs = []
        for i in range(base, min(base + self._cols, len(self._photos))):
            ph = self._photos[i]
            it = self._make_item(ph)
            self._owner._grid_items[ph["id"]] = it
            pairs.append((ph["id"], it))
            h.addWidget(it)
        h.addStretch(1)
        if idx < 0:
            self.hlay.addWidget(row)
        else:
            self.hlay.insertWidget(idx, row)
        self._row_w[r] = (row, pairs)

    def _drop_row(self, r: int):
        row, pairs = self._row_w.pop(r)
        self.hlay.removeWidget(row)
        row.setParent(None)
        row.deleteLater()
        items = self._owner._grid_items
        # 只摘自己登记的那一个(防旧块摘走新块的同id格子)
        for pid, it in pairs:
            if items.get(pid) is it:
                items.pop(pid, None)
            self._owner._thumb_waiting.discard(pid)

    def _apply_heights(self):
        """上占位/行容器高度: 三者之和恒等于块总高, 滚动条范围不抖。"""
        n = len(self._row_w)
        self._top_sp.changeSize(1, self._first * self.row_h if n else 0,
                                QSizePolicy.Policy.Minimum,
                                QSizePolicy.Policy.Fixed)
        self.host.setFixedHeight(n * self.row_h - 10 if n else 0)
        self.layout().invalidate()


class MonthViewMixin:
    """MonthViewMixin(c8自timeline_page纯搬家, 方法体零改动)。"""

    def _make_grid_item(self, ph: dict, lifer_ids: set, year_ids: set):
        """建一个网格格子(2026-12-13 从 _render_month_block 抽出, 供虚拟
        网格按需调用): 选中态/角标/说明与旧实现逐行一致。"""
        if ph["id"] in lifer_ids:
            corner = t("首见", "First sighting")
        elif ph["id"] in year_ids:
            corner = t("年鸟", "Year bird")
        else:
            corner = None
        thumb = self._thumb(ph)
        if ph["id"] in self._offline_ids:
            corner = t("原图离线", "Offline")       # 卷未接入, 插回即恢复
        elif ph["id"] in self._missing_ids:
            corner = t("文件丢失", "File missing")   # 不在原位置
        # 0.8.6用户: 缩略图下显示鸟种+鸟点(与鸟点详情的时间+鸟种对偶)
        # 1.0冲刺①+⑨: 人工星级(左上★)+选片三态(左下色点/拒绝红框)
        # ⑬视频: label 前缀 ▶+时长
        cap = self._caption(ph)
        if ph.get("is_video"):
            cap = t("▶ 视频", "▶ Video") + (
                f" {int(ph['duration'] // 60)}:{int(ph['duration'] % 60):02d}"
                if ph.get("duration") else "") + (f" · {cap}" if cap else "")
        item = PhotoGridItem(thumb, label=cap,
                             corner=corner,
                             stack=ph.get("group_n", 0), tile=self._tile,
                             stars=ph.get("rating", 0),
                             pick=ph.get("pick", ""),
                             auto_rating=ph.get("auto_rating"),
                             tooltip=self._grid_tooltip(ph))
        item.setCursor(Qt.PointingHandCursor)
        item.set_selected(ph["id"] in self._selected)
        def _click(_e, _pid=ph["id"], _it=item,
                   _gids=ph.get("group_ids")):
            # 防御: 网格重建后残留的僵尸控件点击直接忽略
            try:
                _it.setFocus(Qt.FocusReason.MouseFocusReason)
                self._on_item_click(_pid, _it, _gids, _e)
            except RuntimeError:
                pass
        item.mousePressEvent = _click
        # P2-4: 方向键移动相邻格, Enter 打开(与点击同一路径: 浏览开查看器/
        # 选择模式翻转选中)
        item.activated.connect(
            lambda _pid=ph["id"], _it=item, _gids=ph.get("group_ids"):
            self._activate_grid_item(_pid, _it, _gids))
        item.move_requested.connect(
            lambda dx, dy, _pid=ph["id"]:
            self._nav_grid_item(_pid, dx, dy))
        return item

    # ---------- P2-4: 网格 tooltip / 键盘导航 ----------

    def _grid_tooltip(self, ph: dict) -> str:
        """缩略图悬停提示: 文件名 / 拍摄时间 / 完整鸟种 / 鸟点。"""
        lines = []
        fn = Path(str(ph.get("path") or "")).name
        if fn:
            lines.append(fn)
        at = str(ph.get("taken_at") or "").strip()
        if at:
            if len(at) >= 10 and at[4] in ":-":
                at = at[:10].replace(":", "-") + at[10:]
            at = at[:16]
            lines.append(t("拍摄时间：{v}", "Taken at: {v}").format(v=at))
        sp = sname(ph.get("sp_cn") or "", ph.get("sp_en") or "")
        if sp:
            lines.append(t("鸟种：{v}", "Species: {v}").format(v=sp))
        spot = ph.get("spot_name") or ph.get("spot_short") or ""
        if spot:
            lines.append(t("鸟点：{v}", "Spot: {v}").format(v=spot))
        return "\n".join(lines)

    def _activate_grid_item(self, pid: int, item=None, group_ids=None):
        """Enter 打开: 与左键点击同一条路径。"""
        try:
            self._on_item_click(pid, item, group_ids, None)
        except RuntimeError:
            pass

    def _focus_grid_item(self, pid: int) -> bool:
        it = getattr(self, "_grid_items", {}).get(pid)
        if it is None:
            return False
        try:
            it.setFocus(Qt.FocusReason.TabFocusReason)
            self.scroll.ensureWidgetVisible(it, 40, 40)
        except RuntimeError:
            return False
        return True

    def _scroll_to_photo(self, pid: int):
        """虚拟网格里目标格还没物化时: 按块+行号把滚动条移到它附近。"""
        cols = getattr(self, "_cur_cols", 0) or self._wanted_cols()
        for blk in getattr(self, "_blocks", []) or []:
            photos = getattr(blk, "_photos", []) or []
            for i, ph in enumerate(photos):
                if ph.get("id") != pid:
                    continue
                try:
                    y = blk.mapTo(self.content, QPoint(0, 0)).y() \
                        + (i // cols) * getattr(blk, "row_h", 0)
                except RuntimeError:
                    return
                bar = self.scroll.verticalScrollBar()
                vp = self.scroll.viewport().height() or 600
                val = int(y - vp / 3)
                bar.setValue(max(0, min(val, bar.maximum())))
                return

    def _nav_grid_item(self, pid: int, dx: int, dy: int):
        """方向键: 按当前显示顺序移动到相邻格(←→±1, ↑↓±列数)。"""
        order = getattr(self, "_order_ids", []) or []
        if pid not in order:
            return
        cols = getattr(self, "_cur_cols", 0) or self._wanted_cols()
        try:
            i = order.index(pid)
        except ValueError:
            return
        j = i + int(dx) + int(dy) * max(1, int(cols))
        if j == i or j < 0 or j >= len(order):
            return
        target = order[j]
        if self._focus_grid_item(target):
            return
        # 目标行还没物化(虚拟网格只建视口±缓冲): 先滚过去再物化/聚焦
        self._scroll_to_photo(target)
        try:
            self._update_visible_blocks()
        except RuntimeError:
            return
        self._focus_grid_item(target)

    def _render_month_block(self, ym: str, photos: list, counts: dict,
                            lifer_ids: set, year_ids: set,
                            day_label: str | None = None,
                            head_txt: str | None = None):
        """渲染一个月的标题+虚拟网格; day_label给定→插日小标题(按日分组)。

        2026-12-13 大图库首刷优化: 格子改由 _VirtualGrid 按视口按需物化,
        本函数只登记顺序表与日锚点(不再逐个建控件)。"""
        year, month = (ym.split("-") + [""])[:2]
        n_ym = counts.get(ym, len(photos))
        if head_txt is None:
            head_txt = (tn(f"{year}年{int(month)}月 · {n_ym} 张",
                           f"{year}-{int(month):02d} · {n_ym} photo",
                           f"{year}-{int(month):02d} · {n_ym} photos", n_ym)
                        if month else ym)
        head = QLabel(head_txt)
        head.setStyleSheet(f"font-size:17px;font-weight:700;color:{theme.LABEL_2};"
                           "background:transparent;padding:8px 2px 2px 2px;")
        self._add_content(head)
        self._ym_head[ym] = head   # 时间树跳转锚点
        if day_label:
            n_d = len(photos)
            dl = QLabel(tn(f"{int(day_label[8:10])}日 · {n_d} 张",
                           f"Day {int(day_label[8:10])} · {n_d} photo",
                           f"Day {int(day_label[8:10])} · {n_d} photos", n_d))
            dl.setStyleSheet(f"font-size:14px;font-weight:600;color:{theme.LABEL_2};"
                             "background:transparent;padding:2px 2px 0 2px;")
            self._add_content(dl)

        cols = self._wanted_cols()
        make = lambda p: self._make_grid_item(p, lifer_ids, year_ids)  # noqa: E731
        block = _VirtualGrid(self, photos, cols, make)
        self._add_content(block)
        self._blocks.append(block)
        # 顺序表/日期表/日锚点: 不依赖控件(格子可能还没物化)。
        # 日锚点存(块, 行号), 跳转时按 块Y+行号×行高 计算位置。
        for i, ph in enumerate(photos):
            self._order_ids.append(ph["id"])
            iso = self._iso_date(ph.get("taken_at"))
            if iso:
                self._iso_dates[ph["id"]] = iso
            day = self._day_key(ph.get("taken_at"))
            if day:
                dk = f"{ym}|{day}"
                if dk not in self._day_item:   # 当日首个格子所在行=跳转锚点
                    self._day_item[dk] = (block, i // cols)

    def _add_content(self, w):
        """加进内容区并立即显示。布局默认把新控件的显示排到下一拍事件循环,
        而隐藏的控件在布局里不占高度、也不摆位置——虚拟网格要在 refresh 里
        同步算准各块的位置(2026-12-13 大图库首刷优化), 等不得。"""
        self.content_lay.addWidget(w)
        w.show()
        return w

    def _wanted_cols(self) -> int:
        """当前布局下时间线应有的列数(用视口实际宽度——初次打开时
        self.width()还是构造默认值, 曾导致初始固定4列)。

        每列实占 = 格子(THUMB+12) + 列间距10, 首列左缘为0、末列后还有
        content右边距16: 放满条件 150·cols ≤ w−6。曾按140/列预算
        (w-80)//140——视口宽于~1100px时稳定溢出数px~数十px出横向
        滚动条(用户实测最大化也放不下所有列, 2026-11-02)。下限2列:
        加树后窄窗口视口仅400+px, 4列下限本身就会溢出。"""
        w = self.scroll.viewport().width() or self.width()
        return max(2, (w - 8) // (self._tile + 10))

    # ---------- 时间树(年→月→日导航) ----------
    @staticmethod

    def _day_key(taken_at) -> str:
        """taken_at("YYYY:MM:DD…"EXIF或"YYYY-MM-DD…"ISO)→"DD"日号。"""
        s = (taken_at or "")[:10]
        if len(s) >= 10 and s[4] in ":-":
            return s[8:10]
        return ""

    def _make_tree(self) -> QTreeWidget:
        """构造时间树控件(样式+点击连接)。
        UI重设计c7加固: _build_tree改为整树重建——原tree_nav.clear()在
        offscreen/高负载下偶发access violation(2026-11-19实测复现, 同
        PLAN.md"deleteLater半删对象"陷阱类; 真实GUI无害但测试不稳),
        deleteLater旧树整体替换可绕开C++ clear()的崩溃路径。"""
        w = QTreeWidget()
        w.setHeaderHidden(True)
        w.setFixedWidth(196)
        w.setIndentation(16)
        # 只给容器上样式(与其它卡片同款边框/圆角); 行的悬停/选中/展开箭头
        # 走全局QSS的 QTreeView 规则——旧版这里写死了浅色系的 rgba 悬停/选中,
        # 边框也用SEP, 深色主题下比别的卡片边框亮一截
        w.setStyleSheet(
            f"QTreeWidget{{background:{theme.CARD};"
            f"border:1px solid {theme.CARD_BORDER};"
            "border-radius:14px;padding:6px 2px;}")
        w.itemClicked.connect(self._on_tree_click)
        return w

    def _build_tree(self, data: dict) -> None:
        """重建左侧时间树(整树重建替换)。锚点: 月=月份标题QLabel,
        日=当日首个网格项; 点击itemClicked跳转, 滚动反向高亮
        (_sync_tree_current)。"""
        keep = self.tree_nav.currentItem()
        try:
            keep_key = keep.data(0, Qt.UserRole) if keep else None
        except RuntimeError:      # 上一次refresh的旧item已删(离屏压力下偶发)
            keep_key = None
        # 整树替换: 新树插入旧树位置, 旧树摘除+deleteLater(不再用clear())
        old = self.tree_nav
        self.tree_nav = self._make_tree()
        idx = self._body_lay.indexOf(old)
        self._body_lay.insertWidget(idx, self.tree_nav)
        self._body_lay.removeWidget(old)
        old.hide()
        old.deleteLater()
        # 新树立即显示(布局默认把显示排到下一拍): 树隐藏期间不占宽度,
        # 视口会先宽出 208px→列数变多→_on_relayout 整页重建, 树显示后
        # 再重建回来——每次刷新白做两遍(2026-12-13 虚拟网格回归时发现,
        # 此前一直存在)
        self.tree_nav.show()
        import datetime
        today = datetime.date.today()
        # P2-3: 时间树最上方「全部照片」根节点(重置点) —— 点过某月/年后
        # 仍能一键回到全库范围, 鸟种胶囊墙作用域随之恢复全库。空库不建
        # 节点(verify_timeline_select 约定全删后树顶层数=0)。
        if data:
            n_all = sum(len(v) for v in data.values())
            all_item = QTreeWidgetItem([tn(
                f"全部照片 · {n_all} 张",
                f"All photos · {n_all} photo",
                f"All photos · {n_all} photos", n_all)])
            all_item.setData(0, Qt.UserRole, "__all__")
            f = all_item.font(0)
            f.setBold(True)
            all_item.setFont(0, f)
            self.tree_nav.addTopLevelItem(all_item)
        cur_year = None
        for ym, photos in data.items():
            parts = ym.split("-")
            if len(parts) != 2:                    # "未知时间"等杂项
                y_item = QTreeWidgetItem([f"{ym} · {len(photos)}"])
                y_item.setData(0, Qt.UserRole, ym)
                self.tree_nav.addTopLevelItem(y_item)
                continue
            year, month = parts[0], parts[1]
            if year != cur_year:
                cur_year = year
                n_year = sum(len(v) for k, v in data.items()
                             if k.startswith(year + "-"))
                y_item = QTreeWidgetItem([t(f"{year}年 · {n_year} 张",
                                            f"{year} · {n_year}")])
                y_item.setData(0, Qt.UserRole, year)
                f = y_item.font(0)
                f.setBold(True)
                y_item.setFont(0, f)
                self.tree_nav.addTopLevelItem(y_item)
                if year == str(today.year):
                    self.tree_nav.expandItem(y_item)
            m_item = QTreeWidgetItem([t(f"{int(month)}月 · {len(photos)} 张",
                                        f"{int(month):02d} · {len(photos)}")])
            m_item.setData(0, Qt.UserRole, ym)
            y_item.addChild(m_item)
            if ym == today.strftime("%Y-%m"):
                self.tree_nav.expandItem(y_item)
            # 日级(懒展开才生成): 按日计数
            days: dict[str, int] = {}
            for ph in photos:
                d = self._day_key(ph.get("taken_at"))
                if d:
                    days[d] = days.get(d, 0) + 1
            for d in sorted(days):
                d_item = QTreeWidgetItem([t(f"{int(d)}日 · {days[d]} 张",
                                            f"{int(d):02d} · {days[d]}")])
                d_item.setData(0, Qt.UserRole, f"{ym}|{d}")
                m_item.addChild(d_item)
        if keep_key is not None:     # 含根节点"__all__"(空串/0不作真值)
            for it in self._tree_all_items():
                if it.data(0, Qt.UserRole) == keep_key:
                    self.tree_nav.setCurrentItem(it)
                    break

    def _tree_all_items(self):
        it = QTreeWidgetItemIterator(self.tree_nav)
        while it.value() is not None:
            yield it.value()
            it += 1

    def _on_tree_click(self, item: QTreeWidgetItem, _col: int) -> None:
        """点击树节点→滚动到对应月份标题/当日首图。

        点具体日期=内容区改按**日**分组(各日小标题, 2026-11-04用户);
        点年/月=按月分组(默认)。级别变化时重建内容区。
        P2-3: 点根节点「全部照片」= 复位到全库范围(_chips_key=None 且
        _chips_all=True), 鸟种胶囊墙作用域恢复全库。"""
        raw_key = item.data(0, Qt.UserRole)
        is_all = (raw_key == "__all__")
        key = None if is_all else raw_key
        prev_key = getattr(self, "_chips_key", None)
        prev_all = bool(getattr(self, "_chips_all", False))
        self._chips_key = key      # 鸟种胶囊范围跟树点击(0.8.6)
        self._chips_all = is_all   # 根节点: 胶囊墙范围=全库(非"未点树")
        # 鸟种墙(1.0): 范围变了→鸟种墙回折叠态, 且重刷一次——胶囊计数按
        # 新范围重算, 生效中的鸟种筛选跟着换范围(×N与所见照片同口径)
        rescope = (key != prev_key) or (is_all != prev_all)
        if rescope:
            self._chips_open = False
        target = None
        level_chg = False
        if is_all:
            # 根节点: 退出日聚焦, 回到按月分组显示全部照片
            if getattr(self, "_group_level", "month") != "month" \
                    or getattr(self, "_group_day", None) is not None:
                self._group_level = "month"
                self._group_day = None
                level_chg = True
        elif key and "|" in key:
            # key="YYYY-MM|DD"——_group_day必须存完整ISO日期"YYYY-MM-DD":
            # refresh的day模式按 iso==focus 与 ym==focus[:7] 过滤,
            # 此前只存日号"26"→全月被continue跳过→内容区空白(test3实测)
            day = "-".join(key.split("|", 1))
            if getattr(self, "_group_level", "month") != "day" \
                    or getattr(self, "_group_day", None) != day:
                # 级别切换: 按日分组并重建(重建后走下方滚动定位)
                self._group_level = "day"
                self._group_day = day
                level_chg = True
        elif key:
            if getattr(self, "_group_level", "month") != "month":
                self._group_level = "month"
                self._group_day = None
                level_chg = True
        if level_chg or rescope:
            self.refresh(force=True)
        if is_all:
            # 根节点跳回顶部(全库起点)
            self.scroll.verticalScrollBar().setValue(0)
            return
        if level_chg:
            self._retarget_tree_item(key)
        offset = 0
        if key and "|" in key:
            ent = self._day_item.get(key)
            target = ent[0] if ent else None
            if ent is not None:
                # 虚拟化后日锚点=(块, 行号): 位置=块Y+行号×行高
                offset = ent[1] * getattr(ent[0], "row_h", 0)
        elif key:
            target = self._ym_head.get(key)
            if target is None:        # 年节点/杂项: 跳其第一个月
                for k, w in self._ym_head.items():
                    if k.startswith(str(key)) or k == key:
                        target = w
                        break
        if target is None:
            return
        try:
            y = target.mapTo(self.content, QPoint(0, 0)).y() + offset
        except RuntimeError:
            return                    # 刷新竞态: 控件已删, 忽略本次点击
        self.scroll.verticalScrollBar().setValue(max(0, y - 12))

    def _retarget_tree_item(self, key: str) -> None:
        """refresh重建树后, 按key在新树里找回对应节点并选中(旧item已被
        deleteLater——直接setSelected会崩, 0.8按日分组时实测)。"""
        def walk(it):
            for i in range(it.childCount()):
                ch = it.child(i)
                if ch.data(0, Qt.UserRole) == key:
                    return ch
                got = walk(ch)
                if got is not None:
                    return got
            return None
        for top in range(self.tree_nav.topLevelItemCount()):
            node = walk(self.tree_nav.topLevelItem(top))
            if node is not None:
                self.tree_nav.setCurrentItem(node)
                return

    def _sync_tree_current(self) -> None:
        """滚动位置→高亮树中当前区块(视口顶部所在月/日)。"""
        top = self.scroll.verticalScrollBar().value() + 40
        cur_key = None
        for ym, head in self._ym_head.items():
            try:
                if head.mapTo(self.content, QPoint(0, 0)).y() <= top:
                    cur_key = ym
                else:
                    break
            except RuntimeError:
                return
        if cur_key is None:
            return
        # 日级精化(虚拟化后锚点=(块, 行号), 用块Y+行号×行高比较)
        for dk, ent in self._day_item.items():
            if not dk.startswith(cur_key + "|"):
                continue
            blk, row = ent
            try:
                if blk.mapTo(self.content, QPoint(0, 0)).y() \
                        + row * getattr(blk, "row_h", 0) <= top:
                    cur_key = dk
            except RuntimeError:
                return
        for it in self._tree_all_items():
            if it.data(0, Qt.UserRole) == cur_key:
                self.tree_nav.blockSignals(True)
                self.tree_nav.setCurrentItem(it)
                self.tree_nav.blockSignals(False)
                return

    def _sync_narrow_actions(self):
        """B15/15.4: 窄窗口(最小窗口 860)把「连拍折叠」「批量分享卡…」
        收进「工具」菜单, 页头保持 ≤2 行(≤120px); 宽窗口恢复头部按钮。"""
        narrow = 0 < self.width() < 690
        for name in ("burst_btn", "share_btn"):
            b = getattr(self, name, None)
            if b is not None:
                try:
                    b.setVisible(not narrow)
                except RuntimeError:
                    pass
        # P2-11: 选片工具条快捷键提示也随窗宽显隐(窄窗让位不挤行)
        fn = getattr(self, "_sync_sel_hint", None)
        if callable(fn):
            try:
                fn()
            except RuntimeError:
                pass

    def showEvent(self, e):
        super().showEvent(e)
        self._sync_narrow_actions()
        # 页面显示/切换到前台时布局才就绪: 校正列数(初次打开曾固定4列,
        # 须缩放窗口才触发——不依赖resize时序的兜底)
        QTimer.singleShot(0, self._on_relayout)
        # 隐藏期间重建过的, 视口高度当时不可知: 显示后按真实视口补/收行
        QTimer.singleShot(0, self._update_visible_blocks)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync_narrow_actions()
        # 列数随窗口宽度自适应(曾固定为构建时算的列数, 放大不扩展):
        # 列数变化才防抖重建; force绕过数据签名门(纯resize没有数据变化)
        if not self.isVisible():
            return
        if self._wanted_cols() != self._cur_cols:
            if not self._resize_debounce.isActive():
                self._resize_debounce.start()
        else:
            # 列数没变(只改了高度): 按新视口补/收可见行(虚拟网格)
            self._vis_timer.start()
    def _on_relayout(self):
        if self._wanted_cols() != self._cur_cols:
            self.refresh(force=True)

    def _restore_scroll_after_rebuild(self):
        """重建后恢复刷新前位置: singleShot(0)常规路径 + rangeChanged兜底
        (布局未就绪时早恢复会被旧range/0钳住)。"""
        if self._keep_scroll <= 0:
            return
        bar = self.scroll.verticalScrollBar()

        def _try(_mn: int = 0, _mx: int = 0):
            if bar.maximum() <= 0 or not self._keep_scroll:
                return
            pos, self._keep_scroll = self._keep_scroll, 0
            bar.setValue(min(pos, bar.maximum()))
            try:
                bar.rangeChanged.disconnect(_try)
            except RuntimeError:
                pass

        bar.rangeChanged.connect(_try)
        QTimer.singleShot(0, _try)

    def _thumb(self, ph: dict) -> QPixmap | None:
        pid = ph["id"]
        size = max(256, self._tile)
        ent = self._thumb_cache.get(pid)
        if ent is not None and ent[0] == size:
            # 命中即提到最新(LRU): 大图库滚一遍不再把所有缩略图永久留在内存
            self._thumb_cache.move_to_end(pid)
            return ent[1]
        if pid in self._thumb_failed:
            return None            # 生成不了(视频未抽帧/原图缺失): 刷新前不再试
        from ...db import Library  # noqa
        row = self.lib.conn.execute(
            "SELECT file_hash FROM photos WHERE id=?", (pid,)).fetchone()
        if not row:
            return None
        fhash = row["file_hash"]
        # 直接读缓存文件(不先查存在: 省一次磁盘访问)。读不出=文件不在或
        # 已损坏→交后台线程处理, 格子先占位——滚到没生成过缩略图的区域时
        # 不再逐张同步解码卡住界面
        pm = QPixmap(str(thumb_file(self.lib.root, fhash, size)))
        if pm.isNull():
            self._thumb_async(pid, ph["path"], fhash, size)
            return None
        self._thumb_cache[pid] = (size, pm)
        self._thumb_trim()
        return pm

    def _thumb_trim(self):
        cap = getattr(self, "_thumb_cap", 1500)
        while len(self._thumb_cache) > cap:
            self._thumb_cache.popitem(last=False)

    def _thumb_async(self, pid: int, path: str, fhash: str, size: int):
        """缩略图还没生成: 排到线程池(同一张同一尺寸至多排一次)。"""
        if self._thumb_stop.get("stop"):
            return                # 退出收尾后: 不再排新作业
        pend = self._thumb_pending
        key = (pid, size)
        if key in pend or len(pend) >= 2000:
            return
        pend[key] = path
        self._thumb_waiting.add(pid)
        self._thumb_pool.start(
            _ThumbJob(self.lib.root, pid, path, fhash, size, self._thumb_sig,
                      self._thumb_waiting, self._thumb_stop))

    def _thumb_ready(self, pid: int, fhash: str, size: int, tried: bool):
        """后台缩略图生成完: 回填还在屏上的格子(已滚走的只留下文件,
        下次物化直接读缓存)。

        只认当前档位的尺寸: 切过档位后排队的旧尺寸作业, 回传的图不进
        缓存也不填格子(否则放大档位后那批格子一直偏糊)。"""
        path = self._thumb_pending.pop((pid, size), None)
        self._thumb_waiting.discard(pid)
        if path is None:
            return                # 重复回传
        cur_size = max(256, self._tile)
        it = self._grid_items.get(pid)
        pm = QPixmap(str(thumb_file(self.lib.root, fhash, size)))
        if pm.isNull():          # 没生成出来, 或文件损坏读不出
            if tried:
                self._thumb_failed.add(pid)     # 真生成不了: 刷新前不再排队
            elif it is not None and size == cur_size:
                self._thumb_async(pid, path, fhash, size)   # 滚走时被跳过, 又回来了
            return
        if size != cur_size:
            return                # 旧档位的图: 文件留着, 不进当前缓存
        self._thumb_cache[pid] = (size, pm)
        self._thumb_trim()
        if it is None:
            return                # 已滚走: 文件已生成, 下次物化直接命中
        try:
            if it.pixmap is None:
                it.set_pixmap(pm)
        except RuntimeError:
            pass                  # 格子已随回收/重建销毁

    # ---------- 虚拟网格: 按视口物化/回收行(2026-12-13) ----------
    def _on_scroll(self, v: int):
        """滚动→物化/回收行。视口仍在上次物化的范围(含缓冲)内: 节流
        40ms 合并(滚轮/触控板的连续事件); 跳出去了(时间树跳转/拖滚动条/
        快速滚动): 立即物化, 不留白。"""
        vp = self.scroll.viewport().height()
        ok_t, ok_b = getattr(self, "_vis_ok", (None, None))
        pad = _VirtualGrid.BUFFER
        if ok_t is None or v < ok_t - pad or v + vp > ok_b + pad:
            self._vis_timer.stop()
            self._update_visible_blocks()
        else:
            self._vis_timer.start()

    def _update_visible_blocks(self):
        """按滚动位置物化/回收各块的可见行(视口 ±BUFFER 像素)。

        块自己撑满总高(上下占位), 所以滚动条范围与旧实现一致;
        这里只决定哪些行真正建成控件。"""
        blocks = getattr(self, "_blocks", None)
        if not blocks:
            return
        self.content_lay.activate()   # 块刚重建/几何待算: 先算准各块位置
        bar = self.scroll.verticalScrollBar()
        vp = self.scroll.viewport().height() or 800
        top = bar.value()
        bot = top + vp
        pad = _VirtualGrid.BUFFER
        for blk in blocks:
            try:
                y = blk.mapTo(self.content, QPoint(0, 0)).y()
                if y > bot + pad or y + blk.height() < top - pad:
                    blk.release()    # 整块离屏: 全部回收
                    continue
                if blk._rows <= 0:
                    continue
                first = max(0, (top - pad - y) // blk.row_h)
                last = min(blk._rows - 1, (bot + pad - y) // blk.row_h)
                blk.set_range(first, last)
            except RuntimeError:
                continue             # 刷新竞态: 控件已删
        self._vis_ok = (top, bot)
