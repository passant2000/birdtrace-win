# -*- coding: utf-8 -*-
"""鸟点挂载对话框。

搜索是"二合一": 上半是匹配的已有鸟点(精确位置), 下半是地名POI(粗略位置,
高德Key由用户在设置页自填; 默认地图引擎不需要Key)。选中POI直接按其位置建鸟点
(同名复用), 想精修再到地图上选点。
- SpotPickDialog: 单张照片挂载
- BatchSpotDialog: 整批挂载(导入完成后/时间线多选均可), 含整批取消挂载;
  2026-12起按拍摄时间分段(跨天/间隔超阈值另起一段), 可逐段挂不同鸟点
回车/双击=应用当前项; 单击只选中(不会误跳地图)。
"""
from __future__ import annotations

import statistics

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox,
                               QDialog, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QStyle,
                               QStyledItemDelegate, QStyleOptionViewItem,
                               QVBoxLayout, QWidget)

from ..core.spots import format_coord, segment_by_time
from ..core import prefs
from .. import theme
from ..i18n import t, sname
from .map_page import PoiSearcher, MapPickDialog, poi_location_wgs84

SEP = "__sep__"  # 旧标记常量(未用)


def _poi_coords(poi: dict) -> tuple[float, float] | None:
    """POI数据 → (lat, lon) WGS84。兼容两种形状: 原始poi dict(location字符串,
    高德GCJ需纠偏)与SpotSearchList信号载荷(坐标已解析在lat/lon,
    原始dict嵌在"poi"键下)。历史bug: 只认location键, 信号载荷静默丢坐标。"""
    raw = poi.get("poi") if isinstance(poi.get("poi"), dict) else None
    w = poi_location_wgs84(raw if raw is not None else poi)
    if w is None and poi.get("lat") is not None and poi.get("lon") is not None:
        try:
            w = (float(poi["lat"]), float(poi["lon"]))
        except (TypeError, ValueError):
            w = None
    return w


def find_or_create_spot_by_poi(lib, poi: dict) -> tuple[int, str, bool]:
    """按POI建鸟点(粗略位置); 同名鸟点已存在则复用——旧点无坐标而本次
    有坐标时自动补上(修复历史无坐标点)。返回(id, 名称, 是否新建)。"""
    name = (poi.get("name") or "").strip() or t("未命名鸟点", "Unnamed spot")
    row = lib.conn.execute("SELECT id, name, lat FROM spots WHERE name=?",
                           (name,)).fetchone()
    w = _poi_coords(poi)
    if row:
        if w and row["lat"] is None:
            lib.update_spot(row["id"], lat=w[0], lon=w[1])
        return row["id"], row["name"], False
    if w:
        sid = lib.create_spot(name, w[0], w[1])
    else:
        sid = lib.create_spot(name)
    return sid, name, True


CHUNK = 500   # IN占位符分批上限(id可能上千, 不一次拼超长IN)


def fetch_photo_state(lib, photo_ids) -> dict[int, tuple]:
    """分批查 (taken_at, gps_lat, gps_lon, spot_id), taken_at=COALESCE
    (e.dt_original, p.added_at)。每批≤CHUNK个占位符, 结果按photo_id合并。"""
    out: dict[int, tuple] = {}
    ids = list(photo_ids)
    for i in range(0, len(ids), CHUNK):
        chunk = ids[i:i + CHUNK]
        ph = ",".join("?" * len(chunk))
        for r in lib.conn.execute(
                f"SELECT p.id, COALESCE(e.dt_original, p.added_at) AS taken_at, "
                f"e.gps_lat, e.gps_lon, p.spot_id "
                f"FROM photos p LEFT JOIN exif e ON e.photo_id=p.id "
                f"WHERE p.id IN ({ph})", chunk).fetchall():
            out[r["id"]] = (r["taken_at"], r["gps_lat"], r["gps_lon"],
                            r["spot_id"])
    return out


def _uniform_spot_name(lib, photo_ids, state) -> str | None:
    """这批照片若已全挂在同一个鸟点→返回鸟点名, 否则None(分段行状态用)。"""
    sids = {state.get(pid, (None, None, None, None))[3] for pid in photo_ids}
    if len(sids) != 1:
        return None
    sid = next(iter(sids))
    if sid is None:
        return None
    info = lib.spot_info(sid)
    return info["name"] if info else None


class SpotSearchList(QWidget):
    """鸟点+地名POI 二合一搜索列表。

    spot_chosen(id, name) — 选中已有鸟点
    poi_chosen({name,lat,lon,poi}) — 选中地名(WGS84)
    """
    spot_chosen = Signal(int, str)
    poi_chosen = Signal(dict)

    def __init__(self, lib, placeholder=None, parent=None):
        super().__init__(parent)
        self.lib = lib
        self._spots: list[dict] = []
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)

        self.search = QLineEdit()
        # 占位文案在调用时翻译(不能作为默认参数值, 那会在导入期冻结语言)
        self.search.setPlaceholderText(
            placeholder or t("搜索鸟点或地名…", "Search spots or places…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _t: self._reload())
        self.search.returnPressed.connect(self.trigger_current)
        v.addWidget(self.search)

        self.listw = QListWidget()
        self.listw.itemActivated.connect(self._trigger_item)   # 回车/双击
        v.addWidget(self.listw, 1)

        self.status = QLabel("")
        theme.set_inline_style(self.status, f"color:{theme.LABEL_3};font-size:{theme.fpx(12)}px;"
                                  "background:transparent;")
        v.addWidget(self.status)

        self._searcher = PoiSearcher(lib, self)
        self._searcher.results.connect(self._on_pois)
        self._searcher.failed.connect(self._on_search_failed)
        self._pois: list[dict] = []
        self.reload()

    def reload(self):
        """鸟点列表变化后调用; 重新过滤。"""
        self._spots = self.lib.spots_overview()
        self._reload()

    def trigger_current(self):
        """应用当前项(回车/应用按钮共用)。

        防误挂(2026-12审视): 有当前选中项→用它; 没有但搜索框有输入且列表
        有可应用项→用第一个可选项(保留"输入名字+回车"快捷方式); 否则
        什么都不做并在状态行给提示——绝不回退到第一项静默挂错。
        """
        it = self.listw.currentItem()
        if it is not None and it.data(Qt.UserRole):
            self._trigger_item(it)
            return
        first = self._first_actionable() \
            if self.search.text().strip() else None
        if first is not None:
            self._trigger_item(first)
            return
        self.status.setText(
            t("请先在列表中点选一个鸟点", "Select a spot in the list first")
            if self._spots
            else t("还没有鸟点：输入地名搜索，或在下方地图选点新建",
                   "No spots yet: type a place name to search, or pick a "
                   "location on the map to create one"))

    def _first_actionable(self):
        """列表里第一个可应用项(已有鸟点或POI); 只有提示行时返回None。"""
        for i in range(self.listw.count()):
            it = self.listw.item(i)
            if it.data(Qt.UserRole):
                return it
        return None

    def actionable_current(self) -> bool:
        """当前项是否可应用(已有鸟点或POI); 应用按钮置灰同步用。"""
        it = self.listw.currentItem()
        return bool(it is not None and it.data(Qt.UserRole))

    def highlight_spot(self, spot_id: int) -> bool:
        """把指定鸟点设为当前项并滚动到可见处(GPS推荐用)。"""
        for i in range(self.listw.count()):
            it = self.listw.item(i)
            d = it.data(Qt.UserRole)
            if d and d.get("kind") == "spot" and d.get("id") == spot_id:
                self.listw.setCurrentRow(i)
                self.listw.scrollToItem(it)
                return True
        return False

    # ---- 内部 ----
    def _reload(self):
        q = self.search.text().strip().lower()
        self._pois = []
        self.listw.clear()
        n = 0
        for sp in self._spots:
            if q and q not in sp["name"].lower():
                continue
            # 列表行只放鸟点名/张数/种数; 坐标是备查信息, 进悬停提示
            # (2026-11-30审视: 原来每行末尾都挂一串经纬度, 前面还有 emoji 📍)
            coord = format_coord(sp["lat"], sp["lon"])
            it = QListWidgetItem(
                t(f"{sp['name']}    {sp['n_photos']} 张 · {sp['n_species']} 种",
                  f"{sp['name']}    {sp['n_photos']} photos · "
                  f"{sp['n_species']} species"))
            if coord:
                it.setToolTip(t(f"坐标 {coord}", f"Coordinates {coord}"))
            it.setData(Qt.UserRole, {"kind": "spot", "id": sp["id"],
                                     "name": sp["name"]})
            self.listw.addItem(it)
            n += 1
        if not q:
            if not self._spots:
                tip = QListWidgetItem(t(
                    "还没有鸟点：输入地名搜索，或在下方地图选点新建",
                    "No spots yet: type a place name to search, or pick a "
                    "location on the map to create one"))
                tip.setFlags(Qt.NoItemFlags)
                self.listw.addItem(tip)
            self.status.setText("")
            return
        if n == 0:
            tip = QListWidgetItem(t(
                "没有匹配的鸟点，正在搜地名…",
                "No matching spots; searching places…"))
            tip.setFlags(Qt.NoItemFlags)
            self.listw.addItem(tip)
        self._searcher.search(self.search.text().strip())

    def _drop_poi_items(self):
        while self.listw.count():
            it = self.listw.item(self.listw.count() - 1)
            d = it.data(Qt.UserRole)
            if d is None or d.get("kind") in ("poi", "sep"):
                self.listw.takeItem(self.listw.count() - 1)
            else:
                break

    def _on_pois(self, pois: list):
        self._drop_poi_items()
        self._pois = pois
        # 移除"正在搜"占位
        for i in range(self.listw.count()):
            if self.listw.item(i).data(Qt.UserRole) is None:
                self.listw.takeItem(i)
                break
        if pois:
            sep = QListWidgetItem(t(
                "── 搜到的地点（粗略位置，选中即建鸟点）──",
                "── Places (approximate; selecting creates a spot) ──"))
            sep.setFlags(Qt.NoItemFlags)
            sep.setData(Qt.UserRole, {"kind": "sep"})
            self.listw.addItem(sep)
            for p in pois:
                addr = p.get("addr") or ((p.get("pname") or "")
                                         + (p.get("cityname") or "")
                                         + (p.get("adname") or ""))
                label = f"{p.get('name')}  ·  {addr}" if addr \
                    else f"{p.get('name')}"
                it = QListWidgetItem(label)
                w = poi_location_wgs84(p)
                it.setData(Qt.UserRole, {
                    "kind": "poi", "name": p.get("name", ""),
                    "lat": w[0] if w else None, "lon": w[1] if w else None,
                    "poi": p})
                self.listw.addItem(it)
            self.status.setText(t(f"{len(pois)} 个地点 · 回车应用当前项",
                                  f"{len(pois)} places · Enter to apply current"))
        else:
            self.status.setText(t("没有匹配的地点", "No matching places"))

    def _on_search_failed(self, msg: str):
        self.status.setText(msg)

    def _trigger_item(self, it):
        if it is None:
            return
        d = it.data(Qt.UserRole)
        if not d:
            return
        if d["kind"] == "spot":
            self.spot_chosen.emit(d["id"], d["name"])
        elif d["kind"] == "poi":
            self.poi_chosen.emit(d)


def _create_spot_via_map(lib, parent) -> int | None:
    """地图选点 → 零输入建点: 名字优先用选点前搜到的POI名(点了公园的
    角落=叫公园名), 完全没搜过才退回坐标名; 同名点已存在则复用。
    返回鸟点id或None。"""
    dlg = MapPickDialog(lib, None, None, parent)
    if not (dlg.exec() and dlg.picked_wgs84):
        return None
    lat, lon = dlg.picked_wgs84
    name = dlg.picked_name or t(f"鸟点 {lat:.4f}, {lon:.4f}",
                                f"Spot {lat:.4f}, {lon:.4f}")
    row = lib.conn.execute("SELECT id, lat FROM spots WHERE name=?",
                           (name,)).fetchone()
    if row:
        if row["lat"] is None:   # 复用同名旧点: 顺带补上缺失的坐标
            lib.update_spot(row["id"], lat=lat, lon=lon)
        return row["id"]
    return lib.create_spot(name, lat, lon)


class SpotPickDialog(QDialog):
    """为一张照片选择鸟点。photo = lib.photo_detail 的照片dict。"""

    def __init__(self, lib, photo: dict, parent=None):
        super().__init__(parent)
        self.lib = lib
        self.photo = photo
        self.changed = False
        self.setWindowTitle(t("挂到鸟点", "Attach to spot"))
        self.setMinimumSize(480, 560)
        v = QVBoxLayout(self)
        v.setSpacing(10)

        cur = self.photo.get("spot_name")
        cur_txt = cur or t("未挂载", "Not attached")
        self.cur_label = QLabel(t(f"当前鸟点：{cur_txt}",
                                  f"Current spot: {cur_txt}"))
        theme.set_inline_style(self.cur_label, f"font-size:{theme.fpx(13)}px;color:{theme.LABEL_2};"
                                     "background:transparent;")
        v.addWidget(self.cur_label)

        self.slist = SpotSearchList(
            lib, t("搜索鸟点或地名（回车应用）…",
                   "Search spots or places (Enter to apply)…"))
        self.slist.spot_chosen.connect(self._attach_spot)
        self.slist.poi_chosen.connect(self._use_poi)
        v.addWidget(self.slist, 1)

        btns = QHBoxLayout()
        self.attach_btn = QPushButton(t("挂到当前选中项", "Attach to selected"))
        self.attach_btn.setObjectName("Primary")
        self.attach_btn.setCursor(Qt.PointingHandCursor)
        self.attach_btn.clicked.connect(self.slist.trigger_current)
        # 防误挂: 只有当前项是可应用项(已有鸟点或POI)时才可用——刚打开/
        # 列表只有提示行时置灰, 点不出"静默挂到第一项"
        self.attach_btn.setEnabled(False)
        self.slist.listw.currentItemChanged.connect(self._sync_attach_btn)
        btns.addWidget(self.attach_btn)
        self.detach_btn = QPushButton(t("解除挂载", "Detach"))
        self.detach_btn.setCursor(Qt.PointingHandCursor)
        self.detach_btn.clicked.connect(self._detach)
        btns.addWidget(self.detach_btn)
        btns.addStretch(1)
        v.addLayout(btns)

        new_row = QHBoxLayout()
        self.new_btn = QPushButton(t("从这张照片的GPS新建",
                                     "Create from this photo's GPS"))
        self.new_btn.setCursor(Qt.PointingHandCursor)
        self.new_btn.setEnabled(self.photo.get("gps_lat") is not None
                                and self.photo.get("gps_lon") is not None)
        if not self.new_btn.isEnabled():
            self.new_btn.setToolTip(t("这张照片没有GPS信息",
                                      "This photo has no GPS data"))
        self.new_btn.clicked.connect(self._create_from_gps)
        new_row.addWidget(self.new_btn)
        self.map_btn = QPushButton(t("在地图上选点新建…", "Pick on map to create…"))
        self.map_btn.setCursor(Qt.PointingHandCursor)
        self.map_btn.clicked.connect(self._create_via_map)
        new_row.addWidget(self.map_btn)
        new_row.addStretch(1)
        v.addLayout(new_row)

        tip = QLabel(t("POI是粗略位置（如整个公园），选中即建鸟点；"
                       "要精确到公园角落请用「在地图上选点新建」。",
                       "POIs are approximate locations (e.g. a whole park); "
                       "selecting one creates a spot there. For a precise "
                       "location, use \"Pick on map to create…\"."))
        tip.setWordWrap(True)
        theme.set_inline_style(tip, f"color:{theme.LABEL_3};font-size:{theme.fpx(12)}px;background:transparent;")
        v.addWidget(tip)

        for b in (self.attach_btn, self.detach_btn, self.new_btn, self.map_btn):
            b.setAutoDefault(False)
            b.setDefault(False)

    def _sync_attach_btn(self, *_):
        self.attach_btn.setEnabled(self.slist.actionable_current())

    def _attach_spot(self, sid: int, _name: str):
        if sid == self.photo.get("spot_id"):
            self.accept()
            return
        self.lib.set_photo_spot(self.photo["id"], sid)
        self.changed = True
        self.accept()

    def _use_poi(self, d: dict):
        sid, _name, _created = find_or_create_spot_by_poi(self.lib, d)
        self._attach_spot(sid, _name)

    def _detach(self):
        if self.photo.get("spot_id"):
            self.lib.set_photo_spot(self.photo["id"], None)
            self.changed = True
        self.accept()

    def _create_from_gps(self):
        lat, lon = self.photo.get("gps_lat"), self.photo.get("gps_lon")
        if lat is None or lon is None:
            return
        name, ok = QInputDialog.getText(self, t("新建鸟点", "New spot"),
                                        t(f"鸟点名称（GPS {lat:.4f}, {lon:.4f}）：",
                                          f"Spot name (GPS {lat:.4f}, {lon:.4f}): "))
        if not (ok and name.strip()):
            return
        sid = self.lib.create_spot(name.strip(), lat, lon)
        self._attach_spot(sid, name.strip())

    def _create_via_map(self):
        sid = _create_spot_via_map(self.lib, self)
        if sid is None:
            return
        info = self.lib.spot_info(sid)
        self._attach_spot(sid, info["name"] if info else "")


_SEG_BASE_ROLE = Qt.ItemDataRole.UserRole + 1
_SEG_SUFFIX_ROLE = Qt.ItemDataRole.UserRole + 2
_SEG_COLOR_ROLE = Qt.ItemDataRole.UserRole + 3


class _SegmentDelegate(QStyledItemDelegate):
    """分段列表自绘代理: 一次画出主文与状态后缀, 避免 setItemWidget 叠加重影。"""

    def sizeHint(self, option, index) -> QSize:
        sz = super().sizeHint(option, index)
        return QSize(sz.width(), max(sz.height(), 32))

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        style = opt.widget.style() if opt.widget else QApplication.style()
        text_rect = style.subElementRect(
            QStyle.SubElement.SE_ItemViewItemText, opt, opt.widget)
        opt.text = ""
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt,
                          painter, opt.widget)
        if not text_rect.isValid() or text_rect.width() <= 0:
            text_rect = opt.rect
        text_rect = text_rect.adjusted(8, 0, -8, 0)
        if text_rect.width() <= 0:
            return

        base = index.data(_SEG_BASE_ROLE)
        suffix = index.data(_SEG_SUFFIX_ROLE)
        color_hex = index.data(_SEG_COLOR_ROLE)
        if base is None:
            base = index.data(Qt.ItemDataRole.DisplayRole) or ""
            suffix = ""
            color_hex = theme.LABEL

        painter.save()
        painter.setFont(opt.font)
        fm = QFontMetrics(opt.font)
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        # QListWidget::item:selected 用浅/深蓝半透明底 + LABEL 字色(见 theme.py)
        base_col = QColor(theme.LABEL)
        if selected:
            suf_col = (QColor(theme.LABEL) if color_hex == theme.LABEL
                       else QColor(theme.LABEL_2))
        else:
            suf_col = QColor(color_hex or theme.LABEL_3)

        avail = text_rect.width()
        flags = (Qt.AlignmentFlag.AlignLeft
                 | Qt.AlignmentFlag.AlignVCenter
                 | Qt.TextFlag.TextSingleLine)
        base_w = fm.horizontalAdvance(base)
        if not suffix:
            elided = fm.elidedText(base, Qt.TextElideMode.ElideRight, avail)
            painter.setPen(base_col)
            painter.drawText(text_rect, flags, elided)
        elif base_w >= avail:
            elided = fm.elidedText(base + suffix,
                                   Qt.TextElideMode.ElideRight, avail)
            painter.setPen(base_col)
            painter.drawText(text_rect, flags, elided)
        else:
            painter.setPen(base_col)
            painter.drawText(text_rect, flags, base)
            suf_rect = text_rect.adjusted(base_w, 0, 0, 0)
            elided_suf = fm.elidedText(suffix, Qt.TextElideMode.ElideRight,
                                       avail - base_w)
            painter.setPen(suf_col)
            painter.drawText(suf_rect, flags, elided_suf)
        painter.restore()


class BatchSpotDialog(QDialog):
    """为一批照片设置鸟点(导入完成后/时间线多选)。

    2026-12分段挂载: 以30分钟间隔能分出≥2段(跨天/间隔大)就提供"分段区"——
    间隔下拉可换, 段列表可多选, 每次应用立即写库且不关对话框;
    「全部 N 张挂到同一鸟点」仍是整批一次挂好并关闭。只有1段时界面与
    行为同旧版(整批挂同一个点, 应用即关)。

    用法: dlg = BatchSpotDialog(lib, win, photo_ids, note); dlg.exec()
    之后读 dlg.applied(bool) / dlg.spot_name(只挂过一个点时=名字) /
    dlg.applied_spots(按首次应用顺序的去重鸟点名)。
    """

    def __init__(self, lib, win, photo_ids: list[int], note: str = "",
                 parent=None):
        super().__init__(parent or win)
        self.lib = lib
        self.win = win
        self.photo_ids = list(photo_ids)
        self.applied = False
        self.spot_name: str | None = None
        self.applied_spots: list[str] = []
        # photo_id → (taken_at, gps_lat, gps_lon, spot_id), 分批取数(≤500/批)
        self._state = fetch_photo_state(lib, self.photo_ids)
        self._items = [(pid, self._state.get(pid, (None,) * 4)[0])
                       for pid in self.photo_ids]
        # 显示分段区的判定口径: 30分钟能分出≥2段就提供(默认间隔60分钟,
        # 当前间隔下可能只有1段——那时界面同旧版)
        self._multi = len(segment_by_time(self._items, 30)) >= 2
        # 单段模式也备一份(单段的GPS推荐用); 多段模式由_reload_segments重建
        self._segments = segment_by_time(self._items,
                                         60 if self._multi else 30)
        n = len(self.photo_ids)
        self.setWindowTitle(t("批量设置鸟点", "Batch-set spot"))
        self.setMinimumSize(500, 600)
        v = QVBoxLayout(self)
        v.setSpacing(10)

        head = QLabel(t(f"为这 {n} 张照片设置鸟点",
                        f"Set spots for these {n} photos")
                      if self._multi else
                      t(f"为这 {n} 张照片设置同一个鸟点？",
                        f"Set the same spot for these {n} photos?"))
        theme.set_inline_style(head, f"font-size:{theme.fpx(16)}px;font-weight:700;color:{theme.LABEL};"
                           "background:transparent;")
        v.addWidget(head)
        if note:
            tip = QLabel(note)
            tip.setWordWrap(True)
            theme.set_inline_style(tip, f"color:{theme.LABEL_3};font-size:{theme.fpx(12)}px;"
                              "background:transparent;")
            v.addWidget(tip)

        # GPS推荐(只有选中的段里有GPS照片时才出现, 见 _update_gps_hint)
        self.gps_hint = QLabel("")
        self.gps_hint.setWordWrap(True)
        theme.set_inline_style(self.gps_hint,
            f"color:{theme.LABEL_2};font-size:{theme.fpx(13)}px;background:transparent;")
        self.gps_hint.setVisible(False)
        v.addWidget(self.gps_hint)

        if self._multi:
            v.addWidget(self._build_segment_area())

        self.slist = SpotSearchList(
            lib, t("搜索鸟点或地名（回车应用到选中的段）…",
                   "Search spots or places (Enter applies to the selected "
                   "segments)…") if self._multi else
            t("搜索鸟点或地名（回车应用整批）…",
              "Search spots or places (Enter to apply to batch)…"))
        self.slist.spot_chosen.connect(self._finish_spot)
        self.slist.poi_chosen.connect(self._use_poi)
        v.addWidget(self.slist, 1)

        row = QHBoxLayout()
        b_map = QPushButton(t("在地图上选点新建…", "Pick on map to create…"))
        b_map.setCursor(Qt.PointingHandCursor)
        b_map.clicked.connect(self._create_via_map)
        row.addWidget(b_map)
        b_new = QPushButton(t("仅名称新建…", "Create by name only…"))
        b_new.setCursor(Qt.PointingHandCursor)
        b_new.clicked.connect(self._create_by_name)
        row.addWidget(b_new)
        row.addStretch(1)
        b_un = QPushButton(t("取消挂载", "Unmount all"))
        b_un.setCursor(Qt.PointingHandCursor)
        b_un.setStyleSheet(
            f"QPushButton{{color:{theme.RED};background:transparent;"
            f"border:1px solid {theme.RED};border-radius:10px;}}"
            f"QPushButton:disabled{{color:{theme.LABEL_3};"
            f"border-color:{theme.SEP};}}")
        b_un.clicked.connect(self._unmount_all)
        row.addWidget(b_un)
        v.addLayout(row)

        btns = QHBoxLayout()
        done = QPushButton(t("完成", "Done") if self._multi
                           else t("跳过", "Skip"))
        done.setCursor(Qt.PointingHandCursor)
        done.clicked.connect(self.reject)
        btns.addWidget(done)
        btns.addStretch(1)
        if self._multi:
            self.all_btn = QPushButton(t(f"全部 {n} 张挂到同一鸟点",
                                         f"Mount all {n} to one spot"))
            self.all_btn.setCursor(Qt.PointingHandCursor)
            self.all_btn.clicked.connect(self._apply_all_current)
            self.all_btn.setEnabled(False)   # 防误挂: 列表无当前项时置灰
            btns.addWidget(self.all_btn)
        self.apply_btn = QPushButton(t(f"应用到 {n} 张", f"Apply to {n}")
                                     if not self._multi else
                                     t("挂到选中的段", "Mount selected segments"))
        self.apply_btn.setObjectName("Primary")
        self.apply_btn.setCursor(Qt.PointingHandCursor)
        self.apply_btn.clicked.connect(self.slist.trigger_current)
        self.apply_btn.setEnabled(False)     # 防误挂: 列表无当前项时置灰
        btns.addWidget(self.apply_btn)
        v.addLayout(btns)

        for b in (b_map, b_new, done, self.apply_btn):
            b.setAutoDefault(False)
            b.setDefault(False)

        tip_txt = t("搜到的地名(POI)是粗略位置，选中即建鸟点并挂整批；"
                    "要精确位置请「在地图上选点新建」。",
                    "Searched places (POIs) are approximate; selecting one "
                    "creates a spot and attaches the whole batch. For a "
                    "precise location, use \"Pick on map to create…\".") \
            if not self._multi else \
            t("搜到的地名(POI)是粗略位置，选中即建鸟点并挂到选中的段；"
              "要精确位置请「在地图上选点新建」。",
              "Searched places (POIs) are approximate; selecting one creates "
              "a spot and mounts it to the selected segments. For a precise "
              "location, use \"Pick on map to create…\".")
        if self._multi:
            tip_txt += "\n" + t(
                "跨天、或间隔超过所选时间的照片会分成新的一段——逐段挂不同鸟点，"
                "已挂好的照片不受影响。",
                "Photos on different days, or separated by more than the "
                "chosen interval, start a new segment — mount each segment to "
                "its own spot; already mounted photos stay put.")
        tip = QLabel(tip_txt)
        tip.setWordWrap(True)
        theme.set_inline_style(tip, f"color:{theme.LABEL_3};font-size:{theme.fpx(12)}px;background:transparent;")
        v.addWidget(tip)

        # 应用按钮可用性跟随搜索列表当前项(防误挂: 只有可应用项才点亮)
        self.slist.listw.currentItemChanged.connect(self._sync_buttons)
        if self._multi:
            self.seg_list.setCurrentRow(0)   # 默认选中第一段(触发同步+GPS提示)
        else:
            self._update_gps_hint()

    # ---------- 分段区 ----------
    def _build_segment_area(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        desc = QLabel(t(
            "已按拍摄时间分段：跨天、或间隔超过所选时间会另起一段。选中段后挂载：",
            "Split by capture time: a new segment starts on a date change or "
            "a gap longer than the chosen interval. Select segments to mount:"))
        desc.setWordWrap(True)
        theme.set_inline_style(desc, f"color:{theme.LABEL_3};font-size:{theme.fpx(12)}px;"
                           "background:transparent;")
        v.addWidget(desc)
        row = QHBoxLayout()
        row.addWidget(QLabel(t("间隔：", "Interval:")))
        self.gap_combo = QComboBox()
        for txt, minutes in ((t("15 分钟", "15 min"), 15),
                             (t("30 分钟", "30 min"), 30),
                             (t("60 分钟", "60 min"), 60),
                             (t("2 小时", "2 hours"), 120),
                             (t("按天", "By day"), 0)):
            self.gap_combo.addItem(txt, minutes)
        # WP-P: 记住上次选的间隔(用户手选才记——activated 只在用户操作时发,
        # 程序切换不落库); 没记过=默认60分钟
        gi = prefs.clamp_idx(prefs.recall(self.lib, "spot_mount").get("gap"),
                             2, 5)
        self.gap_combo.setCurrentIndex(gi)
        self.gap_combo.currentIndexChanged.connect(self._on_gap_changed)
        self.gap_combo.activated.connect(
            lambda _i: prefs.remember(self.lib, "spot_mount",
                                      {"gap": self.gap_combo.currentIndex()}))
        row.addWidget(self.gap_combo)
        row.addStretch(1)
        v.addLayout(row)
        self.seg_list = QListWidget()
        self.seg_list.setItemDelegate(_SegmentDelegate(self.seg_list))
        self.seg_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self.seg_list.itemSelectionChanged.connect(self._on_seg_selection)
        v.addWidget(self.seg_list)
        self._reload_segments()
        self._fit_segment_height()
        return w

    def _fit_segment_height(self):
        """约4行高, 多了滚动。"""
        h = self.seg_list.sizeHintForRow(0)
        if not h or h <= 0:
            h = 32
        rows = min(4, max(1, self.seg_list.count()))
        self.seg_list.setFixedHeight(rows * h + 2 * self.seg_list.frameWidth()
                                     + 2 * self.seg_list.spacing())

    def _reload_segments(self):
        """按当前间隔重新分段并重填行(状态取自_state——已挂的不丢)。"""
        gap = self.gap_combo.currentData()
        self._segments = segment_by_time(self._items, gap)
        self.seg_list.blockSignals(True)
        self.seg_list.clear()
        for s in self._segments:
            base = self._seg_base_text(s)
            kind, name = self._seg_state(s)
            if kind == "spot":
                suffix = f" → {name}"
                color = theme.LABEL
            elif kind == "mixed":
                suffix = t(" · 多个鸟点", " · Multiple spots")
                color = theme.LABEL_3
            else:
                suffix = t(" · 未设置", " · Not set")
                color = theme.LABEL_3
            it = QListWidgetItem(base + suffix)
            it.setData(_SEG_BASE_ROLE, base)
            it.setData(_SEG_SUFFIX_ROLE, suffix)
            it.setData(_SEG_COLOR_ROLE, color)
            self.seg_list.addItem(it)
        self.seg_list.blockSignals(False)

    def _on_gap_changed(self, *_):
        self._reload_segments()
        self._fit_segment_height()
        self.seg_list.clearSelection()
        self.seg_list.setCurrentRow(-1)
        self._sync_buttons()
        self._update_gps_hint()

    def _on_seg_selection(self, *_):
        self._sync_buttons()
        self._update_gps_hint()

    def _seg_base_text(self, s: dict) -> str:
        d = s["date"] or t("未知时间", "Unknown time")
        n = len(s["ids"])
        span = f" · {s['t0']}–{s['t1']}" if s["t0"] else ""
        return t(f"{d} · {n} 张{span}", f"{d} · {n} photos{span}")

    def _seg_state(self, s: dict) -> tuple[str, str | None]:
        """段的挂载三态(2026-12-12: 二值"挂了/未设置"会把"挂了多个点/挂了
        一部分"的段误显示成未设置)。
        ("spot", 名字)=全挂在同一个鸟点; ("unset", None)=全都没挂;
        ("mixed", None)=有的挂有的没挂/挂在多个不同鸟点。"""
        sids = {self._state.get(p, (None,) * 4)[3] for p in s["ids"]}
        if len(sids) == 1:
            sid = next(iter(sids))
            if sid is None:
                return "unset", None
            info = self.lib.spot_info(sid)
            if not info or not info["name"]:
                return "unset", None
            return "spot", info["name"]
        return "mixed", None

    def _selected_seg_rows(self) -> list[int]:
        return sorted(i for i in range(self.seg_list.count())
                      if self.seg_list.item(i).isSelected())

    def _select_next_unset(self):
        """应用后自动跳到下一段"还没整段挂在同一个鸟点"的段
        (未设置/多个鸟点都算待处理, 2026-12-12三态口径)。"""
        self.seg_list.clearSelection()
        self.seg_list.setCurrentRow(-1)
        for i, s in enumerate(self._segments):
            if self._seg_state(s)[0] != "spot":
                it = self.seg_list.item(i)
                it.setSelected(True)
                self.seg_list.setCurrentRow(i)
                self.seg_list.scrollToItem(it)
                return

    # ---------- GPS推荐 ----------
    def _update_gps_hint(self):
        """选中段的GPS照片(≤50张)若多数指向300米内同一鸟点, 显示提示并
        在列表里高亮该点; 没有GPS照片时不显示任何内容。"""
        rows = self._selected_seg_rows() if self._multi else (
            [0] if self._segments else [])
        ids: list[int] = []
        for i in rows:
            ids += self._segments[i]["ids"]
        gps = [(st[1], st[2]) for st in
               (self._state.get(p) for p in ids)
               if st and st[1] is not None and st[2] is not None][:50]
        if not gps:
            self.gps_hint.setVisible(False)
            return
        votes: dict[int, list[float]] = {}
        for lat, lon in gps:
            sp, d = self.lib.nearest_spot(lat, lon)
            if sp:
                votes.setdefault(sp["id"], []).append(d)
        if votes:
            sid, dists = max(votes.items(), key=lambda kv: len(kv[1]))
            if len(dists) * 2 >= len(gps):     # ≥半数指向同一点
                med = statistics.median(dists)
                if med < 1000:
                    dist_txt = t(f"约 {med:.0f} 米", f"about {med:.0f} m")
                else:
                    dist_txt = t(f"约 {med / 1000:.1f} 公里",
                                 f"about {med / 1000:.1f} km")
                info = self.lib.spot_info(sid)
                name = info["name"] if info else ""
                self.gps_hint.setText(t(
                    f"这段照片的拍摄位置在「{name}」附近（{dist_txt}）",
                    f"These photos were taken near \"{name}\" ({dist_txt})"))
                self.gps_hint.setVisible(True)
                if not self.slist.highlight_spot(sid):
                    self.slist.search.setText("")   # 被搜索词滤掉了→清掉再试
                    self.slist.highlight_spot(sid)
                return
        self.gps_hint.setVisible(False)

    # ---------- 按钮可用性(防误挂) ----------
    def _sync_buttons(self, *_):
        usable = self.slist.actionable_current()
        if self._multi:
            self.all_btn.setEnabled(usable)
            rows = self._selected_seg_rows()
            # 应用到段=既要列表有当前项, 也要选中了段(二者缺一不可)
            self.apply_btn.setEnabled(usable and bool(rows))
            if not rows:
                self.apply_btn.setText(t("挂到选中的段",
                                         "Mount selected segments"))
            else:
                n = sum(len(self._segments[i]["ids"]) for i in rows)
                if len(rows) == 1:
                    s = self._segments[rows[0]]
                    d = s["date"] or t("未知时间", "Unknown time")
                    self.apply_btn.setText(
                        t(f"挂到 {d}（{n} 张）", f"Mount {d} ({n} photos)"))
                else:
                    self.apply_btn.setText(
                        t(f"挂到选中的 {len(rows)} 段（{n} 张）",
                          f"Mount {len(rows)} segments ({n} photos)"))
        else:
            self.apply_btn.setEnabled(usable)

    # ---------- 应用 ----------
    def _apply_segments(self, spot_id: int, name: str):
        """多段模式: 挂到选中的段。立即写库(一次一个事务), 不关对话框。"""
        rows = self._selected_seg_rows()
        if not rows:
            return
        ids: list[int] = []
        for i in rows:
            ids += self._segments[i]["ids"]
        self.lib.set_photos_spot(ids, spot_id)
        self.applied = True
        if name and name not in self.applied_spots:
            self.applied_spots.append(name)
        self.spot_name = self.applied_spots[0] \
            if len(self.applied_spots) == 1 else None
        for pid in ids:
            taken, lat, lon, _old = self._state.get(pid, (None,) * 4)
            self._state[pid] = (taken, lat, lon, spot_id)
        self._reload_segments()
        self._select_next_unset()

    def _finish_spot(self, sid: int, name: str):
        if self._multi:
            self._apply_segments(sid, name)
        else:
            self._finish(sid, name)

    def _apply_all_current(self):
        """「全部 N 张挂到同一鸟点」: 整批挂当前选中点并关闭。"""
        it = self.slist.listw.currentItem()
        d = it.data(Qt.UserRole) if it else None
        if not d:
            return
        if d["kind"] == "poi":
            sid, name, _created = find_or_create_spot_by_poi(self.lib, d)
            self._finish(sid, name)
        else:
            self._finish(d["id"], d["name"])

    def _finish(self, spot_id: int, name: str):
        self.lib.set_photos_spot(self.photo_ids, spot_id)
        self.applied = True
        self.spot_name = name
        if name and name not in self.applied_spots:
            self.applied_spots.append(name)
        self.accept()

    def _unmount_all(self):
        """整批解除挂载(照片不删, 只清spot_id), 供时间线多选等场景调用。"""
        r = QMessageBox.question(
            self, t("取消挂载", "Unmount all"),
            t(f"把这 {len(self.photo_ids)} 张照片从各自鸟点上解除挂载？\n\n"
              "照片与识别记录不受影响，之后可重新挂载。",
              f"Unmount these {len(self.photo_ids)} photos from their "
              "spots?\n\nPhotos and recognition records are unaffected; "
              "you can mount them again later."),
            QMessageBox.Yes | QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        self.lib.set_photos_spot(self.photo_ids, None)
        self.applied = True
        self.spot_name = None
        self.applied_spots = []
        self.accept()

    def _use_poi(self, d: dict):
        sid, name, _created = find_or_create_spot_by_poi(self.lib, d)
        self._finish_spot(sid, name)

    def _create_via_map(self):
        sid = _create_spot_via_map(self.lib, self)
        if sid is None:
            return
        info = self.lib.spot_info(sid)
        self._finish_spot(sid, info["name"] if info else "")

    def _create_by_name(self):
        name, ok = QInputDialog.getText(self, t("新建鸟点", "New spot"),
                                        t("鸟点名称（暂无坐标，可稍后在鸟点地图补选）：",
                                          "Spot name (no coordinates yet; you can "
                                          "add them later on the spot map): "))
        if not (ok and name.strip()):
            return
        sid = self.lib.create_spot(name.strip())
        self._finish_spot(sid, name.strip())
