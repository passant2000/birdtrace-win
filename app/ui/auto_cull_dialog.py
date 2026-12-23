# -*- coding: utf-8 -*-
"""自动预选对话框(2026-12-19 重做 + 第 9/11 项整改): 过片窗口里对本次
范围里可参与的照片按查重组给预选建议——与查重取舍窗口共用分组与「建议
保留」规则(core/dup_rules.py, 阈值 8), 只动重复照片, 不再做百分比配额
(见 core/auto_cull.py)。

· 候选(第 11 项): 非视频、原图在本机、且未被人工标「不要」的照片都参与
  自动预选(含已评星与人工 keep/pending 标记); 原人工星级不改、人工 pick
  不覆盖(只写 pick=='' 的候选)、已 reject 不重新进入候选; 自动建议只写
  pick, 绝不触发删除/发布等不可逆操作;
· 打开即后台线程跑 find_duplicates + load_duplicate_groups(与查重取舍
  窗口同一口径同一建议), 期间显示「正在查找重复组…」、「应用」禁用;
  线程里用完连接 finally 调 lib.close_thread_conn(); 关对话框先断开
  回调再 wait(带超时), 不留会碰已销毁控件的回调; 候选 <2 张直接给空
  结果不跑线程;
· 主界面(第 9 项): 直接逐组展示缩略图(完全相同组/画面相似组/识别不到
  鸟组), 色框+角标标「建议保留」(绿) vs「建议不要」(红), 未建议/未识别
  灰色/橙色; 点击缩略图复用照片查看器看大图; 每张下方下拉框可在应用前
  人工改为保留/不要/待定/不处理(人工取舍最高优先, 作废该张自动建议并
  在应用时优先写入); 人工已标记/已 reject 的照片锁定不可改;
· 分区预览(数字准确, 数量为 0 的行隐藏): 重复组 X 组 / 完全相同组的
  其余照片(默认勾选才写「不要」, 可在缩略图下逐张修改) / 画面相似组
  其余照片不处理 / 识别不到鸟(三选一默认不处理, 可逐张修改, 未能识别
  不等于没有价值) / 请手动选择 / 不在组里的单张;
· 「应用」: 保留 + 勾选的「不要」+ 识别不到鸟的用户选择 + 人工修改, 一次
  写入(set_pick_groups_atomic + MarkUndo.push_pick 整批一步撤销, Ctrl+Z
  一次全部还原); 写之前逐张复核此刻仍是可写候选(rating 任意但 pick=='',
  非视频/在本机), 不满足的跳过; 失败整体回滚并丢弃撤销步; 批量 reject
  前按集合效应做「鸟种可用照片归零」保护(第 14 项):
  protect_last_usable_rejects 只跳过会令某鸟种可用照片归零的 reject,
  完成后汇总提示;
· 后台线程引用记在模块级 _LIVE(app/controller.py 退出清单会逐个 stop)。
"""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import (QDate, QObject, QRunnable, Qt, QThread, QThreadPool,
                            Signal)
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
                               QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QTextEdit,
                               QVBoxLayout, QWidget)

from .. import theme
from ..core.auto_cull import (REASON_EXACT_KEEP, REASON_MANUAL,
                              REASON_SIMILAR_KEEP, REASON_UNREC,
                              WHY_KEEP_OUT_OF_SCOPE, WHY_KEEP_REJECTED,
                              WHY_KEEP_UNRECOGNIZED, WHY_NO_SCORES,
                              find_candidate_groups, is_candidate,
                              plan_auto_cull)
from ..core.dup_cull import load_photo_rows
from ..core.dup_rules import (group_scope_ids, has_shot_time,
                              in_shot_date_range, load_duplicate_groups)
from ..core.mark_undo import MarkUndo
from ..db import DuplicateScanCancelled
from ..i18n import t, tn
from ..media import ensure_thumbnail
from ..theme.widgets import ThemedDateEdit

SIMILAR_THRESHOLD = 8      # 与查重取舍窗口默认档一致
THUMB_SIZE = 256           # 缩略图缓存档位(卡片显示约 168x118, 150% 下足够)

# 运行中的后台扫描线程引用(防 GC; app/controller.py 退出清单会 import
# 本列表逐个 stop; 线程结束后由 finished 回调移除)
_LIVE: list = []


def _live_discard(w) -> None:
    """线程结束时把它移出 _LIVE(挂在 finished 信号上, 与界面无关)。"""
    try:
        _LIVE.remove(w)
    except ValueError:
        pass


def _effective_plan_sets(plan: dict, dup_checked: bool, unrec_mode: str,
                         overrides: dict | None) -> tuple[dict, dict, dict]:
    """按界面当前状态计算最终要写入的 keep/reject/pending 集合:
    自动建议 + 「建议不要」勾选 + 识别不到鸟默认选择 + 人工逐张修改
    (人工修改最高优先: 先移除该张自动建议, 再按其选择写入)。"""
    keep = dict(plan.get("keep") or {})
    rej = dict(plan.get("reject") or {}) if dup_checked else {}
    pend = dict(plan.get("pending") or {})
    unrec = [int(p) for p in (plan.get("unrecognized") or [])]
    if unrec_mode == "reject":
        for pid in unrec:
            rej[pid] = REASON_UNREC
    elif unrec_mode == "pending":
        for pid in unrec:
            pend[pid] = REASON_UNREC
    for raw_pid, val in (overrides or {}).items():
        pid = int(raw_pid)
        keep.pop(pid, None)
        rej.pop(pid, None)
        pend.pop(pid, None)
        if val == "keep":
            keep[pid] = REASON_MANUAL
        elif val == "reject":
            rej[pid] = REASON_MANUAL
        elif val == "pending":
            pend[pid] = REASON_MANUAL
    return keep, rej, pend


class _DupScanWorker(QThread):
    """后台查重组扫描: find_duplicates + load_duplicate_groups 一次跑完
    (与查重取舍窗口同一口径), 结果(纯 dict)经 got 信号回界面线程;
    退出前 finally 关闭本线程的 thread-local 数据库连接。
    date_from/date_to: 可选日期范围(与查重窗口同一范围语义, 默认全库);
    stop() 协作取消(find_duplicates 检查取消标志并抛
    DuplicateScanCancelled); progress 透传扫描进度。"""

    got = Signal(object)       # {"groups": [...], "res": {...}, "error": ""}
    progress = Signal(int, int, str)

    def __init__(self, lib, date_from=None, date_to=None, parent=None):
        super().__init__(parent)
        self.lib = lib
        self.date_from = (date_from or "").strip() or None
        self.date_to = (date_to or "").strip() or None
        self._cancel = threading.Event()

    def stop(self):
        """app 退出/关对话框/改范围时请求取消(可中途停)。"""
        self._cancel.set()

    def run(self):
        out = {"groups": [], "res": None, "error": "", "cancelled": False,
               "date_from": self.date_from or "",
               "date_to": self.date_to or ""}

        def _prog(done, total, stage=""):
            try:
                self.progress.emit(int(done), int(total), str(stage))
            except RuntimeError:
                pass

        try:
            res = self.lib.find_duplicates(
                similar_threshold=SIMILAR_THRESHOLD,
                date_from=self.date_from, date_to=self.date_to,
                progress=_prog, cancel=self._cancel)
            if self._cancel.is_set():
                out["cancelled"] = True
            else:
                out["res"] = res
                out["groups"] = load_duplicate_groups(self.lib, res)
        except DuplicateScanCancelled:
            out["cancelled"] = True
        except Exception as exc:
            out = {"groups": [], "res": None, "error": str(exc),
                   "cancelled": False}
        finally:
            self.lib.close_thread_conn()
        try:
            self.got.emit(out)
        except RuntimeError:
            pass       # 界面已销毁(关对话框超时后的自然收尾): 丢弃结果


class _ThumbSignals(QObject):
    ready = Signal(int, object)      # pid, QImage(None=拿不到图)


class _ThumbJob(QRunnable):
    """后台生成/读取一张缩略图(时间线/查重窗口同套路: 线程池+信号回传;
    绝不碰数据库和控件)。"""

    def __init__(self, root, pid, path, fhash, size, sig, stop):
        super().__init__()
        self._root, self._pid, self._path = root, pid, path
        self._fhash, self._size = fhash, size
        self._sig, self._stop = sig, stop

    def run(self):
        img = None
        try:
            if not self._stop.get("stop"):
                tp = ensure_thumbnail(self._root, self._path, self._fhash,
                                      self._size)
                if tp is not None:
                    img = QImage(str(tp))
        except Exception:
            img = None
        if self._stop.get("stop"):
            return
        try:
            self._sig.ready.emit(self._pid, img)
        except RuntimeError:
            pass


class _ThumbView(QFrame):
    """可点击缩略图区域: 点击请求看大图; 左上角浮角标显示建议/人工状态。"""

    clicked = Signal()
    W = 168
    H = 118

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("AutoCullThumb")
        self.setFixedSize(self.W, self.H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            f"QFrame#AutoCullThumb {{ background:{theme.FILL};"
            " border-radius:8px; }")
        self.img = QLabel(self)
        self.img.setGeometry(0, 0, self.W, self.H)
        self.img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img.setStyleSheet(f"color:{theme.LABEL_2};font-size:11px;"
                               "background:transparent;border:none;")
        self.img.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.badge = QLabel(self)
        self.badge.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.badge.move(6, 6)
        self.badge.hide()
        self.loaded = False
        self.setToolTip(t("点击缩略图查看大图", "Click thumbnail to view full photo"))

    def set_image(self, pm: QPixmap | None):
        if pm is None or pm.isNull():
            self.img.setPixmap(QPixmap())
            self.img.setText(t("无缩略图", "No thumbnail"))
            self.loaded = False
            return
        self.img.setPixmap(pm.scaled(
            self.W, self.H, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
        self.img.setText("")
        self.loaded = True

    def set_badge(self, text: str, bg: str, fg: str):
        self.badge.setText(text)
        self.badge.setStyleSheet(
            f"background:{bg};color:{fg};border-radius:7px;"
            f"padding:2px 6px;font-size:11px;font-weight:600;"
            "border:none;")
        self.badge.adjustSize()
        self.badge.show()
        self.badge.raise_()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class _AutoCullTile(QFrame):
    """一张照片的缩略图卡片: 缩略图(点击看大图) + 状态角标 + 人工取舍下拉框。"""

    view_requested = Signal(int)
    decision_changed = Signal(int, object)

    def __init__(self, pid: int, meta: dict, writable: bool, parent=None):
        super().__init__(parent)
        self.pid = int(pid)
        self.meta = dict(meta or {})
        self.writable = bool(writable)
        self.state: dict = {}
        self._syncing = False
        self.setObjectName("AutoCullTile")
        self.setFixedWidth(186)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(9, 9, 9, 9)
        lay.setSpacing(5)
        self.thumb_view = _ThumbView(self)
        self.thumb_view.clicked.connect(
            lambda: self.view_requested.emit(self.pid))
        lay.addWidget(self.thumb_view, 0,
                      Qt.AlignmentFlag.AlignHCenter)
        full = Path(str(self.meta.get("path") or "")).name or str(pid)
        self.full_name = full
        shown = full if len(full) <= 24 else full[:10] + "…" + full[-12:]
        self.name_lab = QLabel(shown, self)
        self.name_lab.setToolTip(str(self.meta.get("path") or ""))
        self.name_lab.setFixedWidth(168)
        self.name_lab.setStyleSheet(
            f"color:{theme.LABEL};font-size:12px;background:transparent;"
            "border:none;")
        lay.addWidget(self.name_lab, 0, Qt.AlignmentFlag.AlignHCenter)
        extra = []
        rating = int(self.meta.get("rating") or 0)
        if rating > 0:
            extra.append("★" * rating)
        sp = self.meta.get("sp_cn") or self.meta.get("sp_en") or ""
        if sp:
            extra.append(str(sp))
        self.info_lab = QLabel(" · ".join(extra), self)
        self.info_lab.setFixedWidth(168)
        self.info_lab.setStyleSheet(
            f"color:{theme.LABEL_2};font-size:11px;background:transparent;"
            "border:none;")
        self.info_lab.setVisible(bool(extra))
        lay.addWidget(self.info_lab, 0, Qt.AlignmentFlag.AlignHCenter)
        self.lock_lab = None
        self.decision_combo = None
        if self.writable:
            self.decision_combo = QComboBox(self)
            self.decision_combo.setFixedWidth(168)
            self.decision_combo.addItem("", None)
            for key, label in (("keep", t("保留", "Keep")),
                               ("reject", t("不要", "Reject")),
                               ("pending", t("待定", "Pending")),
                               ("none", t("不处理", "Leave"))):
                self.decision_combo.addItem(label, key)
            self.decision_combo.currentIndexChanged.connect(self._on_combo)
            lay.addWidget(self.decision_combo, 0,
                          Qt.AlignmentFlag.AlignHCenter)
        else:
            self.lock_lab = QLabel("", self)
            self.lock_lab.setFixedWidth(168)
            self.lock_lab.setWordWrap(True)
            self.lock_lab.setStyleSheet(
                f"color:{theme.LABEL_2};font-size:11px;"
                "background:transparent;border:none;")
            lay.addWidget(self.lock_lab, 0, Qt.AlignmentFlag.AlignHCenter)

    def _on_combo(self, idx: int):
        if self._syncing:
            return
        data = self.decision_combo.itemData(idx)
        self.decision_changed.emit(self.pid, data)

    def apply_state(self, state: dict, auto_label: str,
                    locked_text: str = ""):
        self.state = dict(state)
        # V07-③/硬规则3: 角标文字压在亮色填充上用 ON_ACCENT 不用白字
        # (白字压 GREEN/ORANGE/RED 只有 1.7~3.6:1); 填充色不变
        self.thumb_view.set_badge(state.get("badge") or "",
                                  state.get("badge_bg") or theme.LABEL_3,
                                  state.get("badge_fg") or theme.ON_ACCENT)
        self.setStyleSheet(
            f"QFrame#AutoCullTile {{ background:{theme.BG};"
            f" border:{int(state.get('border_w') or 2)}px solid "
            f"{state.get('color') or theme.LABEL_3}; border-radius:12px; }}")
        if self.decision_combo is not None:
            self._syncing = True
            try:
                self.decision_combo.setItemText(0, auto_label)
                override = state.get("override")
                idx = 0
                if override is not None:
                    found = self.decision_combo.findData(override)
                    idx = found if found >= 0 else 0
                self.decision_combo.setCurrentIndex(idx)
                self.decision_combo.setToolTip(auto_label)
            finally:
                self._syncing = False
        if self.lock_lab is not None:
            self.lock_lab.setText(locked_text or "")


class _GroupCard(QFrame):
    """一组照片的卡片: 标题 + 缩略图网格(每行最多 4 张)。"""

    def __init__(self, kind: str, header: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.ids: list[int] = []
        self.tiles: list[_AutoCullTile] = []
        self.header = header
        self.setObjectName("Card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 12)
        lay.setSpacing(8)
        self.header_lab = QLabel(header, self)
        self.header_lab.setWordWrap(True)
        self.header_lab.setStyleSheet(
            f"color:{theme.LABEL};font-size:13px;font-weight:600;"
            "background:transparent;border:none;")
        lay.addWidget(self.header_lab)
        self.grid_host = QWidget(self)
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        lay.addWidget(self.grid_host)

    def add_tiles(self, tiles: list, cols: int = 4):
        self.tiles = list(tiles)
        for i, tl in enumerate(tiles):
            self.grid.addWidget(
                tl, i // cols, i % cols,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)


class AutoCullDialog(QDialog):
    def __init__(self, lib, win, ids: list[int], parent=None, *,
                 date_from=None, date_to=None):
        super().__init__(parent or win)
        self.lib = lib
        self.win = win
        self._ids = [int(i) for i in (ids or [])]
        self._all_rows: dict[int, dict] = {}  # 本次过片范围内的全部行(含日期)
        self._rows: dict[int, dict] = {}     # 候选(操作范围内): id → 行数据
        self._op_ids: set[int] = set(self._ids)  # 操作范围(可被修改)
        self._missing_time = 0               # 范围启用时缺拍摄时间的张数
        self._res_scope: dict = {}           # find_duplicates 的 scope 元信息
        self._scan_seq = 0
        self._scan_ui_ready = False
        self._init_date_from = date_from
        self._init_date_to = date_to
        self._meta: dict[int, dict] = {}     # 展示元数据: id → 行(路径/哈希等)
        self._proc_groups: list[dict] = []   # 被处理的组(find_candidate_groups)
        self._plan: dict | None = None       # 扫描完成后的计划(界面用)
        self._overrides: dict[int, str] = {}  # 人工逐张修改 pid → 决定
        self._tiles: dict[int, _AutoCullTile] = {}
        self._group_cards: list[_GroupCard] = []
        self._group_by_pid: dict[int, list[int]] = {}
        self._unrec_card: _GroupCard | None = None
        self._unrec_ids: list[int] = []
        self._n_rated = self._n_marked = self._n_excluded = 0
        self._worker: _DupScanWorker | None = None
        self._workers: set = set()           # 全部在途扫描线程(含被取代的)
        self.plan: dict | None = None        # 应用后给调用方看
        # 缩略图后台加载
        self._thumb_sig = _ThumbSignals(self)
        self._thumb_sig.ready.connect(self._thumb_ready)
        self._thumb_cache: dict[str, QPixmap | None] = {}
        self._thumb_req: set[str] = set()
        self._thumb_pending: set[int] = set()
        self._thumb_pending_fh: dict[str, list[int]] = {}
        self._thumb_stop = {"stop": False}
        self._closing = False
        self.setWindowTitle(t("自动预选", "Auto preselect"))
        # 窗口级模态(不是应用级): 仍挡住父过片窗口, 但允许点缩略图打开的
        # 非模态照片查看器正常交互(应用级模态会把查看器一起锁住)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setModal(True)
        self.setMinimumSize(840, 520)    # 缩略图主界面: 够宽放下一行多张
        self._build_ui()
        if self._init_date_from or self._init_date_to:
            self._set_date_widgets(self._init_date_from, self._init_date_to)
        self._scan_ui_ready = True
        self._load_rows()
        self._start_scan()
        self._refresh()
        self._fit_size()

    # ---------- UI ----------
    def _fit_size(self):
        """窗口大小: 宽度够 4 张卡片, 高度按屏幕可用区域封顶(150% 下也
        不超出屏幕); 不靠无限缩小字号。"""
        w, h = 980, 660
        scr = QApplication.primaryScreen()
        if scr is not None:
            ag = scr.availableGeometry()
            w = min(w, max(self.minimumWidth(), int(ag.width() * 0.92)))
            h = min(h, max(self.minimumHeight(), int(ag.height()) - 50))
        self.resize(w, h)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)

        # ① 说明行: 参与候选 N 张(含已评星/人工标记), 其余不动
        self.desc_lab = QLabel("")
        self.desc_lab.setWordWrap(True)
        self.desc_lab.setStyleSheet(
            f"font-size:14px;font-weight:600;color:{theme.LABEL};"
            "background:transparent;")
        root.addWidget(self.desc_lab)
        self.hint_lab = QLabel(t(
            "与查重取舍共用同一套分组与建议（完全相同＝内容指纹一样的"
            "文件；画面相似＝同一个月里画面接近，按「标准」档）。主界面"
            "逐组显示缩略图：绿框「建议保留」、红框「建议不要」；点击"
            "缩略图看大图；应用前可在每张下方改为保留/不要/待定/不处理"
            "（人工取舍优先；原星级与人工标记不会被覆盖）。",
            "Same grouping and suggestions as Compare & cull (identical "
            "= same content hash; similar = same month and close in look, "
            "Standard tier). Thumbnails are shown per group: green = keep "
            "suggested, red = reject suggested; click a thumbnail for the "
            "full photo; before applying you can change any photo to "
            "keep/reject/pending/leave (your choice wins; original star "
            "ratings and manual marks are never overwritten)."))
        self.hint_lab.setWordWrap(True)
        self.hint_lab.setStyleSheet(
            f"font-size:12px;color:{theme.LABEL_2};background:transparent;")
        root.addWidget(self.hint_lab)
        self._hint_default = self.hint_lab.text()

        # 日期范围(默认全库; 与查重窗口同一范围语义: 范围内可修改, 范围外
        # 只作比较/推荐上下文; 无拍摄时间不入操作集并单独提示)
        drow = QHBoxLayout()
        drow.setSpacing(8)
        self.scope_chk = QCheckBox(t("按拍摄日期范围", "Shoot date range"))
        self.scope_chk.setToolTip(t(
            "只允许修改拍摄日期在范围内的照片（两端均包含）；范围外照片"
            "仍参与查重判断（exact 全局跨月 / similar 同月完整上下文），"
            "但只作比较与推荐参考、不会被修改。",
            "Only photos taken within the range (inclusive) may be changed; "
            "out-of-range photos still take part in duplicate detection "
            "but are never modified."))
        drow.addWidget(self.scope_chk)
        lo, hi = self._library_date_bounds()
        self.date_from_edit = ThemedDateEdit(lo)
        self.date_to_edit = ThemedDateEdit(hi)
        for ed, d in ((self.date_from_edit, lo), (self.date_to_edit, hi)):
            ed.setDateRange(lo, hi)
            ed.setDate(d)
            ed.setEnabled(False)
            ed.dateChanged.connect(self._date_changed)
        drow.addWidget(QLabel(t("从", "From"), self))
        drow.addWidget(self.date_from_edit)
        drow.addWidget(QLabel(t("到", "To"), self))
        drow.addWidget(self.date_to_edit)
        drow.addStretch(1)
        self.scope_chk.toggled.connect(self._date_range_toggled)
        root.addLayout(drow)
        self.scope_lab = QLabel("")
        self.scope_lab.setWordWrap(True)
        self.scope_lab.setObjectName("Hint")
        self.scope_lab.setVisible(False)
        root.addWidget(self.scope_lab)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{theme.SEP};background:{theme.SEP};"
                          "max-height:1px;border:none;")
        root.addWidget(sep)

        # ② 等待态
        self.busy_lab = QLabel(t("正在查找重复组…", "Finding duplicate groups…"))
        self.busy_lab.setStyleSheet(f"font-size:13px;background:transparent;")
        root.addWidget(self.busy_lab)

        # ③ 分区预览(数量为 0 的行隐藏; 文案在 _refresh 里按数字重写)
        self.grp_lab = QLabel("")
        self.grp_lab.setWordWrap(True)
        self.grp_lab.setStyleSheet(
            f"font-size:13px;color:{theme.LABEL};background:transparent;")
        root.addWidget(self.grp_lab)

        self.dup_chk = QCheckBox("")
        self.dup_chk.setChecked(True)   # 默认采用完全相同组的「不要」建议
        self.dup_chk.toggled.connect(self._refresh)
        root.addWidget(self.dup_chk)

        self.sim_lab = QLabel("")
        self.sim_lab.setWordWrap(True)
        self.sim_lab.setStyleSheet(
            f"font-size:13px;color:{theme.LABEL};background:transparent;")
        root.addWidget(self.sim_lab)

        self.unrec_lab = QLabel("")
        self.unrec_lab.setWordWrap(True)
        self.unrec_lab.setStyleSheet(
            f"font-size:13px;color:{theme.LABEL};background:transparent;")
        root.addWidget(self.unrec_lab)
        self.unrec_row = QWidget(self)      # 下拉行整行随数量显隐
        ur = QHBoxLayout(self.unrec_row)
        ur.setContentsMargins(14, 0, 0, 0)
        self.unrec_combo = QComboBox()
        for key, txt in (("none", t("不处理", "No action")),
                         ("pending", t("标「待定」", "Mark pending")),
                         ("reject", t("标「不要」", "Mark reject"))):
            self.unrec_combo.addItem(txt, key)
        self.unrec_combo.currentIndexChanged.connect(self._refresh)
        ur.addWidget(self.unrec_combo)
        ur.addWidget(QLabel(t("（也可在下方逐张修改）",
                              "(or change photo by photo below)"), self))
        ur.addStretch(1)
        root.addWidget(self.unrec_row)

        self.manual_lab = QLabel("")
        self.manual_lab.setWordWrap(True)
        self.manual_lab.setStyleSheet(
            f"font-size:13px;color:{theme.LABEL};background:transparent;")
        root.addWidget(self.manual_lab)

        self.singles_lab = QLabel("")
        self.singles_lab.setWordWrap(True)
        self.singles_lab.setStyleSheet(
            f"font-size:13px;color:{theme.LABEL};background:transparent;")
        root.addWidget(self.singles_lab)

        self.note_lab = QLabel("")
        self.note_lab.setWordWrap(True)
        self.note_lab.setObjectName("Hint")
        self.note_lab.setVisible(False)
        root.addWidget(self.note_lab)
        self.empty_lab = QLabel(t(
            "还没有可应用的选择（可在缩略图下选择保留/不要/待定）。",
            "Nothing to apply yet (choose keep/reject/pending below a "
            "thumbnail)."))
        self.empty_lab.setWordWrap(True)
        # V07-③(硬规则2): ORANGE 当文字色→ORANGE_TEXT
        self.empty_lab.setStyleSheet(f"color:{theme.ORANGE_TEXT};"
                                     f"font-size:13px;background:transparent;")
        self.empty_lab.setVisible(False)
        root.addWidget(self.empty_lab)

        # ④ 缩略图主界面(逐组卡片; 可滚动)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_content = QWidget(self.scroll)
        self.cards_lay = QVBoxLayout(self.scroll_content)
        self.cards_lay.setContentsMargins(0, 0, 4, 0)
        self.cards_lay.setSpacing(10)
        self.cards_lay.addStretch(1)
        self.scroll.setWidget(self.scroll_content)
        self.scroll.setVisible(False)
        root.addWidget(self.scroll, 1)

        btn_row = QHBoxLayout()
        self.detail_btn = QPushButton(t("查看明细…", "Details…"))
        self.detail_btn.setAutoDefault(False)
        self.detail_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.detail_btn.clicked.connect(self._show_detail)
        btn_row.addWidget(self.detail_btn)
        btn_row.addStretch(1)
        self.cancel_btn = QPushButton(t("取消", "Cancel"))
        self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)
        self.apply_btn = QPushButton(t("应用", "Apply"))
        self.apply_btn.setObjectName("Primary")
        self.apply_btn.setAutoDefault(False)
        self.apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_btn.clicked.connect(self._apply)
        btn_row.addWidget(self.apply_btn)
        root.addLayout(btn_row)

    # ---------- 数据 ----------
    def _library_date_bounds(self):
        today = QDate.currentDate()
        lo = hi = today
        try:
            row = self.lib.conn.execute(
                "SELECT MIN(substr(COALESCE(e.dt_original, p.added_at),1,10)) a, "
                "MAX(substr(COALESCE(e.dt_original, p.added_at),1,10)) b "
                "FROM photos p LEFT JOIN exif e ON e.photo_id=p.id").fetchone()
            if row is not None:
                qa = QDate.fromString(str(row["a"] or "")[:10], "yyyy-MM-dd")
                qb = QDate.fromString(str(row["b"] or "")[:10], "yyyy-MM-dd")
                if qa.isValid():
                    lo = qa
                if qb.isValid():
                    hi = qb
        except Exception:
            pass
        if lo > hi:
            lo, hi = hi, lo
        return lo, hi

    def _set_date_widgets(self, date_from=None, date_to=None):
        if not getattr(self, "scope_chk", None):
            return
        lo, hi = self._library_date_bounds()
        s1 = str(date_from or "").strip()[:10]
        s2 = str(date_to or "").strip()[:10]
        q1 = QDate.fromString(s1, "yyyy-MM-dd") if s1 else lo
        q2 = QDate.fromString(s2, "yyyy-MM-dd") if s2 else hi
        if not q1.isValid():
            q1 = lo
        if not q2.isValid():
            q2 = hi
        if q1 > q2:
            q1, q2 = q2, q1
        mn = min(lo, q1)
        mx = max(hi, q2)
        self.scope_chk.blockSignals(True)
        self.scope_chk.setChecked(True)
        self.scope_chk.blockSignals(False)
        for ed, q in ((self.date_from_edit, q1), (self.date_to_edit, q2)):
            ed.blockSignals(True)
            ed.setDateRange(mn, mx)
            ed.setDate(q)
            ed.setEnabled(True)
            ed.blockSignals(False)

    def _date_enabled(self) -> bool:
        return bool(getattr(self, "scope_chk", None)
                    and self.scope_chk.isChecked())

    def _date_range(self) -> tuple[str | None, str | None]:
        if not self._date_enabled():
            return None, None
        d1 = self.date_from_edit.date().toString("yyyy-MM-dd")
        d2 = self.date_to_edit.date().toString("yyyy-MM-dd")
        if d1 > d2:
            d1, d2 = d2, d1
        return d1, d2

    def set_date_range(self, date_from=None, date_to=None, *,
                       rescan: bool = True):
        """设置日期范围(两者皆空=全库; 否则启用并重扫/重算候选)。"""
        if not (date_from or date_to):
            if getattr(self, "scope_chk", None):
                self.scope_chk.blockSignals(True)
                self.scope_chk.setChecked(False)
                self.scope_chk.blockSignals(False)
                self.date_from_edit.setEnabled(False)
                self.date_to_edit.setEnabled(False)
        else:
            self._set_date_widgets(date_from, date_to)
        if rescan and self._scan_ui_ready:
            self._reload_for_scope()

    def _date_range_toggled(self, on: bool):
        on = bool(on)
        if getattr(self, "date_from_edit", None) is not None:
            self.date_from_edit.setEnabled(on)
            self.date_to_edit.setEnabled(on)
        if self._scan_ui_ready:
            self._reload_for_scope()

    def _date_changed(self, _d=None):
        if self._scan_ui_ready and self._date_enabled():
            self._reload_for_scope()

    def _reload_for_scope(self):
        """日期范围变化: 重算候选与操作范围, 清旧结果并重新后台扫描。"""
        self._load_rows()
        self._plan = None
        self._proc_groups = []
        self._overrides = {}
        self._clear_cards()
        self._start_scan()
        self._refresh()
        self._fit_size()

    def _update_scope_lab(self):
        lab = getattr(self, "scope_lab", None)
        if lab is None:
            return
        d1, d2 = self._date_range()
        if d1 or d2:
            op = len(self._op_ids)
            ctx = max(0, len(self._ids) - op)
            text = t(
                f"操作范围：拍摄日期 {d1 or '…'} ~ {d2 or '…'}（范围内 "
                f"{op} 张，本次可能被修改 {len(self._rows)} 张；范围外 "
                f"{ctx} 张仅作比较参考，不会被修改）",
                f"Scope: shoot date {d1 or '…'} ~ {d2 or '…'} ({op} in "
                f"range, up to {len(self._rows)} may be changed; {ctx} "
                "outside range are comparison context only and are never "
                "modified)")
            if self._missing_time:
                text += t(
                    f"；有 {self._missing_time} 张照片因缺少拍摄时间未纳入"
                    "本次操作范围",
                    f"; {self._missing_time} photo(s) excluded because they "
                    "lack a shooting date")
        else:
            text = t(f"操作范围：本次过片范围 {len(self._ids)} 张（本次可能"
                     f"被修改 {len(self._rows)} 张）",
                     f"Scope: {len(self._ids)} photos in this culling range "
                     f"(up to {len(self._rows)} may be changed)")
        lab.setText(text)
        lab.setVisible(bool(text))

    def _load_rows(self):
        """候选(第 11 项): 本次范围里非视频/原图在本机/未标「不要」的照片
        (含已评星与人工 keep/pending 标记); 原星级与人工 pick 不覆盖。
        启用日期范围时: 操作范围 = 过片范围 ∩ 日期范围(两端均含; 无拍摄
        时间不纳入并计数); 范围外的过片照片仍可能作为判断上下文出现在组
        里, 但不在候选/可修改集合中。"""
        d1, d2 = self._date_range()
        range_on = bool(d1 or d2)
        self._all_rows = {}
        for r in self.lib.cull_candidates(self._ids):
            self._all_rows[int(r["id"])] = r
        def _has_dt(r):
            # 与 find_duplicates 同口径: EXIF dt_original 空=无拍摄时间,
            # 不用导入时间 added_at 顶替。
            if "dt_original" in r:
                return has_shot_time(r.get("dt_original"))
            return has_shot_time(r.get("taken_at"))

        if range_on:
            op_ids = {pid for pid, r in self._all_rows.items()
                      if _has_dt(r)
                      and in_shot_date_range(r.get("taken_at"), d1, d2)}
            missing = sum(1 for r in self._all_rows.values() if not _has_dt(r))
        else:
            op_ids = set(self._ids)
            missing = 0
        self._op_ids = set(op_ids)
        self._missing_time = int(missing)
        self._rows = {}
        for pid, r in self._all_rows.items():
            if pid in self._op_ids and is_candidate(r):
                self._rows[pid] = r
        n = len(self._rows)
        total = len(self._ids)
        excluded = total - n
        self._n_rated = sum(1 for r in self._rows.values()
                            if int(r.get("rating") or 0) > 0)
        self._n_marked = sum(1 for r in self._rows.values()
                             if (r.get("pick") or ""))
        self._n_excluded = excluded
        # R2(C-03): 选了日期范围时, excluded 还包含「范围外」——在「不动」
        # 后面用括号说明构成(a=范围外, b=无拍摄时间, 计数现成; 为 0 的项
        # 不写, 两项都为 0 或未启用日期范围时不加括号, 句子回到 v1.0.0 原句)
        out_of_range = total - len(self._op_ids) - self._missing_time
        if range_on and out_of_range > 0 and self._missing_time > 0:
            tail = t(
                f"（其中拍摄日期在范围外 {out_of_range} 张、无拍摄时间 "
                f"{self._missing_time} 张）。",
                f" (of which {out_of_range} are outside the date range and "
                f"{self._missing_time} have no shooting time).")
        elif range_on and out_of_range > 0:
            tail = t(
                f"（其中拍摄日期在范围外 {out_of_range} 张）。",
                f" (of which {out_of_range} are outside the date range).")
        elif range_on and self._missing_time > 0:
            tail = t(
                f"（其中无拍摄时间 {self._missing_time} 张）。",
                f" (of which {self._missing_time} have no shooting time).")
        else:
            tail = t("。", ".")
        self.desc_lab.setText(t(
            f"本次过片范围 {total} 张：可参与自动预选 {n} 张（其中已评星 "
            f"{self._n_rated} 张、人工已标记 {self._n_marked} 张；星级与"
            f"人工标记不修改），已标「不要」/视频/原图不在本机 {excluded} "
            "张不动",
            f"{total} photos in this culling range: {n} can take part in "
            f"auto preselect ({self._n_rated} rated, {self._n_marked} "
            f"manually marked; stars and manual marks are not changed); "
            f"{excluded} rejected/video/offline photo(s) stay untouched")
            + tail)
        default_hint = getattr(self, "_hint_default", None)
        if n == 0:
            self.hint_lab.setText(t(
                "这个范围里没有可自动预选的照片。",
                "No photos here can be auto-preselected."))
        elif default_hint is not None:
            self.hint_lab.setText(default_hint)
        self._update_scope_lab()

    def _cands(self) -> dict[int, dict]:
        """候选 → plan_auto_cull 用的 {id: 行}(含 rating/pick: 第 11 项
        已评星参与、人工 pick 不覆盖)。"""
        out: dict[int, dict] = {}
        for pid, r in self._rows.items():
            out[pid] = {
                "id": pid,
                "species_code": r["species_code"] or "",
                "taken_at": r["taken_at"],
                "phash": r["phash"],
                "aesthetic": r["aesthetic"],
                "sharpness": r["sharpness"],
                "confidence": r["confidence"],
                "has_bird": bool(r["species_code"]),
                "rec_fail": int(r["rec_fail"] or 0),
                "rating": int(r.get("rating") or 0),
                "pick": r.get("pick") or "",
            }
        return out

    def _start_scan(self):
        """候选 <2 张: 直接给空结果(任何组都凑不满 2 张候选); 否则后台
        线程跑查重(带当前日期范围), 期间「应用」禁用(见 _refresh 的
        plan None 分支)。改日期范围/再次调用会取消旧线程, 旧结果按代数
        丢弃。"""
        self._scan_seq += 1
        seq = self._scan_seq
        for old in list(getattr(self, "_workers", set())):
            try:
                old.stop()
            except Exception:
                pass
        if getattr(self, "_worker", None) is not None:
            self._worker = None
        self.busy_lab.setText(t("正在查找重复组…",
                                "Finding duplicate groups…"))
        if len(self._rows) < 2:
            self._on_scan({"groups": [], "res": None, "error": ""},
                          _seq=seq)
            return
        d1, d2 = self._date_range()
        w = _DupScanWorker(self.lib, d1, d2)
        self._worker = w
        self._workers.add(w)
        _LIVE.append(w)
        w.got.connect(lambda out, _s=seq: self._on_scan(out, _seq=_s))
        w.progress.connect(
            lambda d, tot, st, _s=seq: self._on_scan_progress(_s, d, tot, st))

        def _fin(_w=w):
            try:
                self._workers.discard(_w)
            except Exception:
                pass
            _live_discard(_w)

        w.finished.connect(_fin)
        self.busy_lab.setVisible(True)
        w.start()

    def _on_scan_progress(self, seq, done, total, stage):
        if seq != self._scan_seq or stage == "cached":
            return
        if getattr(self, "_closing", False):
            return
        pct = 0
        if total and total > 0:
            pct = max(0, min(99, int(done * 100 / total)))
        try:
            self.busy_lab.setText(
                t(f"正在查找重复组… {pct}%",
                  f"Finding duplicate groups… {pct}%"))
        except RuntimeError:
            pass

    def _on_scan(self, out: dict, _seq=None):
        if _seq is not None and _seq != self._scan_seq:
            return
        if getattr(self, "_closing", False):
            return
        w = getattr(self, "_worker", None)
        if w is not None:
            _live_discard(w)
            self._worker = None
        self.busy_lab.setText(t("正在查找重复组…",
                                "Finding duplicate groups…"))
        self.busy_lab.setVisible(False)
        if out.get("cancelled"):
            self._res_scope = {}
            self._plan = self._empty_plan()
            self._refresh()
            return
        if out.get("error"):
            self._res_scope = {}
            self._plan = self._empty_plan()
            self.note_lab.setText(t(
                f"查找重复组失败：{out['error']}",
                f"Failed to find duplicate groups: {out['error']}"))
            self.note_lab.setVisible(True)
            self._refresh()
            self._fit_size()
            return
        self._res_scope = (out.get("res") or {}).get("scope") or {}
        groups = out.get("groups") or []
        # 过片范围也是操作范围: 组内可修改集合收敛到 本次范围 ∩ 日期范围;
        # 范围外/无拍摄时间照片只作比较与推荐上下文(不可修改)。
        for g in groups:
            g["scope_ids"] = [int(p) for p in (g.get("ids") or [])
                              if int(p) in self._op_ids]
        picked = find_candidate_groups(set(self._rows), groups)
        self._proc_groups = picked["process"]
        plan = plan_auto_cull(self._cands(), picked["process"])
        plan["skipped_groups"] = len(picked["skip"])
        self._plan = plan
        self._overrides = {}
        self._build_cards()
        self._refresh()
        self._fit_size()      # 缩略图卡片出现后高度再定一次

    @staticmethod
    def _empty_plan() -> dict:
        return {"keep": {}, "reject": {}, "pending": {}, "manual": [],
                "unrecognized": [], "singles": 0,
                "groups": {"exact": 0, "similar": 0}, "skipped_groups": 0}

    # ---------- 缩略图卡片 ----------
    def _ensure_meta(self, ids):
        """补齐展示元数据(路径/哈希/星级/标记/鸟种): 组行通常已带,
        未识别等散图用 load_photo_rows 一次取回。"""
        need = sorted({int(p) for p in ids if int(p) not in self._meta})
        for i in range(0, len(need), 500):
            chunk = need[i:i + 500]
            try:
                rows = load_photo_rows(self.lib, chunk)
            except Exception:
                rows = {}
            for pid, row in rows.items():
                self._meta.setdefault(int(pid), dict(row))
        for pid in need:
            if pid not in self._meta:
                row = dict(self._rows.get(pid) or {})
                if not row:
                    row = {"id": pid, "path": "", "file_hash": "",
                           "rating": 0, "pick": "", "is_video": 0}
                self._meta[pid] = row

    def _clear_cards(self):
        while self.cards_lay.count() > 1:
            it = self.cards_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
        self._tiles = {}
        self._group_cards = []
        self._group_by_pid = {}
        self._unrec_card = None
        self._unrec_ids = []

    def _group_header(self, g: dict, p: dict) -> str:
        kind = g.get("kind") or "exact"
        ids = [int(x) for x in (g.get("ids") or [])]
        cand_ids = [pid for pid in ids if pid in self._rows]
        n_all = len(ids)
        n_cand = len(cand_ids)
        if kind == "exact":
            base = tn(f"完全相同 · {n_all} 张",
                      f"Identical · {n_all} photo",
                      f"Identical · {n_all} photos", n_all)
        else:
            base = tn(f"画面相似 · {n_all} 张",
                      f"Similar · {n_all} photo",
                      f"Similar · {n_all} photos", n_all)
        if n_cand != n_all:
            base += t(f"（参与预选 {n_cand} 张）",
                      f" ({n_cand} in scope)")
        man = next((m for m in (p.get("manual") or [])
                    if set(int(x) for x in (m.get("ids") or []))
                    == set(cand_ids)), None)
        if man is not None:
            why = man.get("why")
            if why == WHY_KEEP_REJECTED:
                reason = t("请手动选择：建议保留的那张已被标「不要」",
                           "Needs your call: the suggested keep is rejected")
            elif why == WHY_KEEP_UNRECOGNIZED:
                reason = t("请手动选择：建议保留的那张识别不到鸟",
                           "Needs your call: the suggested keep is "
                           "unrecognized")
            elif why == WHY_KEEP_OUT_OF_SCOPE:
                reason = t("请手动选择：建议保留的那张在操作范围外",
                           "Needs your call: the suggested keep is outside "
                           "the operation scope")
            else:
                reason = t("请手动选择：缺少评分",
                           "Needs your call: no scores")
            return f"{base} · {reason}"
        n_keep = sum(1 for pid in cand_ids
                     if pid in (p.get("keep") or {}))
        n_rej = sum(1 for pid in cand_ids
                    if pid in (p.get("reject") or {}))
        if kind == "exact":
            parts = []
            if n_keep:
                parts.append(t(f"建议保留 {n_keep} 张", f"keep {n_keep}"))
            if n_rej:
                parts.append(t(f"建议不要 {n_rej} 张", f"reject {n_rej}"))
            if not parts:
                parts.append(t("人工标记不覆盖", "manual marks kept"))
            return base + t(" · ", " · ") + t(" / ", " / ").join(parts)
        if n_keep:
            return base + t(f" · 建议保留 {n_keep} 张，其余由你决定",
                            f" · keep {n_keep} suggested, rest is your call")
        return base + t(" · 由你决定", f" · your call")

    def _unrec_header(self, n: int) -> str:
        return tn(
            f"识别不到鸟 · {n} 张（未能识别不等于没有价值）",
            f"Unrecognized · {n} photo (unrecognized does not mean "
            "worthless)",
            f"Unrecognized · {n} photos (unrecognized does not mean "
            "worthless)", n)

    def _build_cards(self):
        self._clear_cards()
        p = self._plan or self._empty_plan()
        # 组行自带展示元数据(load_duplicate_groups), 收集后补缺
        display_ids: list[int] = []
        for g in self._proc_groups:
            for pid in (g.get("ids") or []):
                pid = int(pid)
                display_ids.append(pid)
                row = (g.get("rows") or {}).get(pid)
                if row:
                    self._meta[pid] = dict(row)
        unrec = [int(x) for x in (p.get("unrecognized") or [])]
        self._unrec_ids = list(unrec)
        display_ids.extend(unrec)
        self._ensure_meta(display_ids)

        for g in self._proc_groups:
            ids = [int(x) for x in (g.get("ids") or [])]
            if not ids:
                continue
            cand_ids = [pid for pid in ids if pid in self._rows]
            if len(cand_ids) < 2:
                continue
            card = _GroupCard(g.get("kind") or "exact",
                              self._group_header(g, p), self)
            card.ids = list(ids)
            tiles = []
            for pid in ids:
                meta = self._meta.get(pid) or self._rows.get(pid) or {}
                writable = (pid in self._rows
                            and not (meta.get("pick") or ""))
                tile = _AutoCullTile(pid, meta, writable, card)
                tile.view_requested.connect(self._open_viewer)
                tile.decision_changed.connect(self._on_tile_decision)
                self._tiles[pid] = tile
                self._group_by_pid[pid] = list(ids)
                tiles.append(tile)
                self._request_thumb(pid, meta)
            card.add_tiles(tiles)
            self._group_cards.append(card)
            self.cards_lay.insertWidget(self.cards_lay.count() - 1, card)

        lone = [pid for pid in unrec if pid not in self._tiles]
        if lone:
            card = _GroupCard("unrecognized",
                              self._unrec_header(len(lone)), self)
            card.ids = list(lone)
            tiles = []
            viewer_ids = list(unrec) or list(lone)
            for pid in lone:
                meta = self._meta.get(pid) or self._rows.get(pid) or {}
                writable = (pid in self._rows
                            and not (meta.get("pick") or ""))
                tile = _AutoCullTile(pid, meta, writable, card)
                tile.view_requested.connect(self._open_viewer)
                tile.decision_changed.connect(self._on_tile_decision)
                self._tiles[pid] = tile
                self._group_by_pid[pid] = viewer_ids
                tiles.append(tile)
                self._request_thumb(pid, meta)
            card.add_tiles(tiles)
            self._unrec_card = card
            self.cards_lay.insertWidget(self.cards_lay.count() - 1, card)

    def _request_thumb(self, pid: int, meta: dict):
        pid = int(pid)
        tile = self._tiles.get(pid)
        if tile is None:
            return
        fhash = str(meta.get("file_hash") or "")
        path = str(meta.get("path") or "")
        if not fhash or not path:
            tile.thumb_view.set_image(None)
            return
        # 完全相同组的多张照片共享同一 file_hash: 同一缩略图只跑一个任务,
        # 完成时统一回填(也避免并发写同一缓存文件互相干扰)。
        if fhash in self._thumb_cache:
            tile.thumb_view.set_image(self._thumb_cache[fhash])
            return
        self._thumb_pending.add(pid)
        self._thumb_pending_fh.setdefault(fhash, [])
        if pid not in self._thumb_pending_fh[fhash]:
            self._thumb_pending_fh[fhash].append(pid)
        if fhash in self._thumb_req:
            return
        self._thumb_req.add(fhash)
        QThreadPool.globalInstance().start(_ThumbJob(
            self.lib.root, pid, path, fhash, THUMB_SIZE,
            self._thumb_sig, self._thumb_stop))

    def _thumb_ready(self, pid: int, img):
        pid = int(pid)
        meta = self._meta.get(pid) or {}
        fhash = str(meta.get("file_hash") or "")
        self._thumb_req.discard(fhash)
        waiters = self._thumb_pending_fh.pop(fhash, [])
        if pid not in waiters:
            waiters.append(pid)
        for p in waiters:
            self._thumb_pending.discard(int(p))
        if self._closing:
            return
        pm = None if (img is None or img.isNull()) else QPixmap.fromImage(img)
        self._thumb_cache[fhash] = pm
        done_pids = {int(p) for p in waiters}
        # 日期范围/范围切换后重建卡片时, 新卡片可能复用了同 hash 的在途
        # 任务: 按 hash 回填所有当前卡片, 不只看旧 waiters。
        for p, tile in list(self._tiles.items()):
            m = self._meta.get(p) or {}
            if str(m.get("file_hash") or "") == fhash:
                done_pids.add(int(p))
        for p in done_pids:
            self._thumb_pending.discard(int(p))
            tile = self._tiles.get(int(p))
            if tile is not None:
                try:
                    tile.thumb_view.set_image(pm)
                except RuntimeError:
                    pass

    def _open_viewer(self, pid: int):
        """点击缩略图: 复用现有非模态照片查看器看大图(组内左右切换)。"""
        pid = int(pid)
        ids = list(self._group_by_pid.get(pid) or [pid])
        if pid not in ids:
            ids.insert(0, pid)
        from .viewer import open_photo_viewer
        open_photo_viewer(self.lib, self.win, pid, ids, owner=self.win)

    def _on_tile_decision(self, pid: int, value):
        if getattr(self, "_syncing_tiles", False):
            return
        pid = int(pid)
        if value is None:
            self._overrides.pop(pid, None)
        else:
            self._overrides[pid] = str(value)
        self._refresh()

    def _suggestion_for(self, pid: int) -> str:
        p = self._plan or {}
        if pid in (p.get("keep") or {}):
            return "keep"
        if pid in (p.get("reject") or {}):
            return "reject"
        if pid in set(int(x) for x in (p.get("unrecognized") or [])):
            return "unrecognized"
        return "none"

    def _default_decision(self, pid: int) -> str:
        p = self._plan or {}
        if pid in (p.get("keep") or {}):
            return "keep"
        if pid in (p.get("reject") or {}):
            return "reject" if self.dup_chk.isChecked() else "none"
        if pid in set(int(x) for x in (p.get("unrecognized") or [])):
            mode = self.unrec_combo.currentData()
            return mode if mode in ("pending", "reject") else "none"
        return "none"

    def _state_for(self, pid: int) -> dict:
        pid = int(pid)
        meta = self._meta.get(pid) or self._rows.get(pid) or {}
        pick = meta.get("pick") or ""
        cand = pid in self._rows
        override = self._overrides.get(pid)
        suggestion = self._suggestion_for(pid)
        writable = cand and pick == ""
        state = {
            "pid": pid, "suggestion": suggestion, "override": override,
            "writable": writable, "locked": not writable,
            "decision": "none", "manual": override is not None,
            "badge": "", "color": theme.LABEL_3,
            "badge_bg": theme.LABEL_3, "badge_fg": theme.ON_ACCENT,
            "border_w": 2, "locked_text": "",
        }
        if not cand:
            state["locked"] = True
            if pid not in self._op_ids:
                state.update(
                    badge=t("范围外", "Out of scope"),
                    color=theme.LABEL_3,
                    locked_text=t(
                        "日期/过片操作范围外（仅作比较参考，不修改）",
                        "Outside the operation scope (context only)"))
            elif pick == "reject":
                state.update(badge=t("已标不要", "Rejected"),
                             color=theme.RED, locked_text=t(
                                 "已标「不要」（不参与自动预选）",
                                 "Marked reject (excluded)"))
            elif int(meta.get("is_video") or 0):
                state.update(badge=t("视频", "Video"),
                             locked_text=t("视频（不处理）",
                                           "Video (untouched)"))
            else:
                state.update(badge=t("不参与", "Excluded"),
                             locked_text=t("不参与自动预选",
                                           "Not eligible"))
            return state
        if pick:
            state["locked"] = True
            if pick == "keep":
                state.update(badge=t("人工保留", "Manual keep"),
                             color=theme.GREEN, locked_text=t(
                                 "人工已保留（不覆盖）",
                                 "Manually kept (kept as is)"))
            elif pick == "pending":
                state.update(badge=t("人工待定", "Manual pending"),
                             color=theme.ORANGE, locked_text=t(
                                 "人工已待定（不覆盖）",
                                 "Manually pending (kept as is)"))
            else:
                state.update(badge=t("人工标记", "Manual mark"),
                             color=theme.LABEL_3, locked_text=t(
                                 "人工已标记（不覆盖）",
                                 "Manually marked (kept as is)"))
            return state
        # 可写入候选
        decision = override if override is not None \
            else self._default_decision(pid)
        state["decision"] = decision
        if override is not None:
            if override == "keep":
                state.update(badge=t("人工保留", "Manual keep"),
                             color=theme.GREEN, badge_bg=theme.GREEN,
                             badge_fg=theme.ON_ACCENT, border_w=3)
            elif override == "reject":
                state.update(badge=t("人工不要", "Manual reject"),
                             color=theme.RED, badge_bg=theme.RED,
                             badge_fg=theme.ON_ACCENT, border_w=3)
            elif override == "pending":
                state.update(badge=t("人工待定", "Manual pending"),
                             color=theme.ORANGE, badge_bg=theme.ORANGE,
                             badge_fg=theme.ON_ACCENT, border_w=3)
            else:
                state.update(badge=t("人工不处理", "Manual leave"),
                             color=theme.LABEL_3, badge_bg=theme.LABEL_3,
                             badge_fg=theme.ON_ACCENT, border_w=2)
            return state
        if suggestion == "keep":
            state.update(badge=t("建议保留", "Keep suggested"),
                         color=theme.GREEN, badge_bg=theme.GREEN,
                         badge_fg=theme.ON_ACCENT, border_w=3)
        elif suggestion == "reject":
            state.update(badge=t("建议不要", "Reject suggested"),
                         color=theme.RED, badge_bg=theme.RED,
                         badge_fg=theme.ON_ACCENT, border_w=3)
        elif suggestion == "unrecognized":
            if decision == "pending":
                txt = t("未识别 · 待定", "Unrecognized · pending")
            elif decision == "reject":
                txt = t("未识别 · 不要", "Unrecognized · reject")
            else:
                txt = t("未识别 · 不处理", "Unrecognized · leave")
            state.update(badge=txt, color=theme.ORANGE,
                         badge_bg=theme.ORANGE, badge_fg=theme.ON_ACCENT,
                         border_w=2)
        else:
            state.update(badge=t("不处理", "Leave"),
                         color=theme.LABEL_3, badge_bg=theme.LABEL_3,
                         badge_fg=theme.ON_ACCENT, border_w=2)
        return state

    def _auto_label(self, pid: int, suggestion: str) -> str:
        if suggestion == "keep":
            return t("按建议：保留", "By suggestion: keep")
        if suggestion == "reject":
            if self.dup_chk.isChecked():
                return t("按建议：不要", "By suggestion: reject")
            return t("按建议：不要（未应用）",
                     "By suggestion: reject (not applied)")
        if suggestion == "unrecognized":
            lbl = self.unrec_combo.currentText()
            return t(f"未识别：{lbl}", f"Unrecognized: {lbl}")
        return t("按建议：不处理", "By suggestion: leave")

    def _update_tiles(self):
        self._syncing_tiles = True
        try:
            for pid, tile in self._tiles.items():
                state = self._state_for(pid)
                tile.apply_state(state,
                                 self._auto_label(pid, state["suggestion"]),
                                 state.get("locked_text") or "")
        finally:
            self._syncing_tiles = False

    # ---------- 刷新(③④分区数字与按钮) ----------
    @staticmethod
    def _stats(p: dict) -> dict:
        """分区数字: x=重复组总数 a/b=完全相同/画面相似组数 c=建议保留
        张数 d/e=其中完全相同/画面相似 f=完全相同组其余照片 g=识别不到
        鸟 h/k/m=请手动选择(其中已被标不要/缺评分) s=单张。"""
        keeps = p.get("keep") or {}
        ge = int((p.get("groups") or {}).get("exact") or 0)
        gs = int((p.get("groups") or {}).get("similar") or 0)
        man = p.get("manual") or []
        return {
            "a": ge, "b": gs, "x": ge + gs,
            "c": len(keeps),
            "d": sum(1 for v in keeps.values() if v == REASON_EXACT_KEEP),
            "e": sum(1 for v in keeps.values() if v == REASON_SIMILAR_KEEP),
            "f": len(p.get("reject") or {}),
            "g": len(p.get("unrecognized") or []),
            "h": len(man),
            "k": sum(1 for m in man if m.get("why") == WHY_KEEP_REJECTED),
            "ku": sum(1 for m in man
                      if m.get("why") == WHY_KEEP_UNRECOGNIZED),
            "ko": sum(1 for m in man
                      if m.get("why") == WHY_KEEP_OUT_OF_SCOPE),
            "m": sum(1 for m in man if m.get("why") == WHY_NO_SCORES),
            "s": int(p.get("singles") or 0),
        }

    def _bottom_counts(self) -> tuple[int, int, int]:
        """④底部按钮的 X/Y/Z: 保留 + 不要 + 待定(按当前勾选/下拉/人工修改
        计算, 与 _apply 同一口径)。"""
        p = self._plan
        if p is None:
            return 0, 0, 0
        keep, rej, pend = _effective_plan_sets(
            p, bool(self.dup_chk.isChecked()), self.unrec_combo.currentData(),
            getattr(self, "_overrides", None) or {})
        return len(keep), len(rej), len(pend)

    def _refresh(self):
        ready = self._plan is not None
        st = self._stats(self._plan or self._empty_plan())
        # 各分区: 数量为 0 的行隐藏
        self.grp_lab.setVisible(ready and st["x"] > 0)
        if st["x"] > 0:
            self.grp_lab.setText(t(
                f"重复组 {st['x']} 组（完全相同 {st['a']} 组 / 画面相似 "
                f"{st['b']} 组），建议保留 {st['c']} 张（完全相同 "
                f"{st['d']} 张 / 画面相似 {st['e']} 张）。",
                f"{st['x']} duplicate groups ({st['a']} identical / "
                f"{st['b']} similar); {st['c']} keeps suggested "
                f"({st['d']} identical / {st['e']} similar)."))
        self.dup_chk.setVisible(ready and st["f"] > 0)
        if st["f"] > 0:
            self.dup_chk.setText(t(
                f"完全相同组的其余照片 {st['f']} 张 → 建议标「不要」"
                f"（可在下方逐张修改）",
                f"{st['f']} photos in identical groups → suggest "
                "\"reject\" (or change photo by photo below)"))
        self.sim_lab.setVisible(ready and st["b"] > 0)
        if st["b"] > 0:
            self.sim_lab.setText(t(
                "画面相似组的其余照片不处理，留给你决定（可在下方逐张修改）。",
                "Other photos in similar groups stay untouched — your call "
                "(change photo by photo below)."))
        has_unrec = ready and st["g"] > 0
        self.unrec_lab.setVisible(has_unrec)
        self.unrec_row.setVisible(has_unrec)
        if has_unrec:
            self.unrec_lab.setText(t(
                f"识别不到鸟的照片 {st['g']} 张（未能识别不等于没有价值）：",
                f"{st['g']} unrecognized photos (unrecognized does not "
                "mean worthless):"))
        self.manual_lab.setVisible(ready and st["h"] > 0)
        if st["h"] > 0:
            parts = []
            if st["k"]:
                parts.append(t(
                    f"建议保留的那张已被标「不要」{st['k']} 组",
                    f"{st['k']} with the suggested keep already rejected"))
            if st["ku"]:
                parts.append(t(
                    f"建议保留的那张识别不到鸟 {st['ku']} 组",
                    f"{st['ku']} with the suggested keep unrecognized"))
            if st.get("ko"):
                parts.append(t(
                    f"建议保留的那张在操作范围外 {st['ko']} 组",
                    f"{st['ko']} with the suggested keep outside scope"))
            if st["m"]:
                parts.append(t(f"缺少评分 {st['m']} 组",
                               f"{st['m']} without scores"))
            txt = t(f"请手动选择 {st['h']} 组",
                    f"{st['h']} groups need your call")
            if parts:
                txt += t("（", " (") + t(" · ", " · ").join(parts) \
                    + t("）", ")")
            self.manual_lab.setText(txt)
        self.singles_lab.setVisible(ready and st["s"] > 0)
        if st["s"] > 0:
            self.singles_lab.setText(t(
                f"不在重复组里的单张照片 {st['s']} 张：不处理。",
                f"{st['s']} standalone photos (in no duplicate group): "
                "untouched."))
        # 缩略图主界面: 有卡片才显示
        has_cards = bool(self._group_cards or self._unrec_card)
        self.scroll.setVisible(ready and has_cards)
        if ready:
            self._update_tiles()
        # ④底部: 应用按钮文案与可用性(为 0 的项不显示; 全 0 禁用并提示)
        x, y, z = self._bottom_counts()
        seg = []
        if x:
            seg.append(t(f"保留 {x} 张", f"keep {x}"))
        if y:
            seg.append(t(f"不要 {y} 张", f"reject {y}"))
        if z:
            seg.append(t(f"待定 {z} 张", f"pending {z}"))
        if seg:
            self.apply_btn.setText(t("应用：", "Apply: ")
                                   + t("、", ", ").join(seg))
        else:
            self.apply_btn.setText(t("应用", "Apply"))
        any_sugg = bool(ready and (x or y or z))
        self.apply_btn.setEnabled(any_sugg)
        self.empty_lab.setVisible(ready and not any_sugg)
        self.detail_btn.setEnabled(bool(self._proc_groups or self._unrec_ids))

    # ---------- ⑤ 明细 ----------
    def _show_detail(self):
        if not self._plan or not self._proc_groups:
            return
        lines: list[str] = []
        unrec = set(self._plan.get("unrecognized") or [])
        grouped: set[int] = set()
        for g in self._proc_groups:
            ids = [int(p) for p in g["ids"] if int(p) in self._rows]
            if len(ids) < 2:
                continue
            grouped.update(ids)
            n = len(ids)
            id_set = set(ids)
            if g["kind"] == "exact":
                head = tn(f"完全相同 · {n} 张", f"Identical · {n} photo",
                          f"Identical · {n} photos", n)
            else:
                head = tn(f"画面相似 · {n} 张", f"Similar · {n} photo",
                          f"Similar · {n} photos", n)
            man = next((m for m in self._plan["manual"]
                        if set(m["ids"]) == id_set), None)
            if man is not None:
                if man["why"] == WHY_KEEP_REJECTED:
                    lines.append(t(
                        f"{head}｜请手动选择：建议保留的那张已被标「不要」",
                        f"{head} | Needs your call: the suggested keep "
                        "is already rejected"))
                elif man["why"] == WHY_KEEP_UNRECOGNIZED:
                    lines.append(t(
                        f"{head}｜请手动选择：建议保留的那张识别不到鸟",
                        f"{head} | Needs your call: the suggested keep "
                        "is unrecognized"))
                elif man["why"] == WHY_KEEP_OUT_OF_SCOPE:
                    lines.append(t(
                        f"{head}｜请手动选择：建议保留的那张在操作范围外",
                        f"{head} | Needs your call: the suggested keep is "
                        "outside the operation scope"))
                else:
                    lines.append(t(
                        f"{head}｜请手动选择：缺少评分",
                        f"{head} | Needs your call: no scores"))
                continue
            rows = g.get("rows") or {}

            def nm(pid, _rows=rows):
                row = (self._meta.get(pid) or self._rows.get(pid)
                       or _rows.get(pid) or {})
                return Path(row.get("path") or "").name or str(pid)

            kp = next((p for p, v in (self._plan["keep"] or {}).items()
                       if p in id_set), None)
            if kp is not None:
                lines.append(t(f"{head}｜建议保留：{nm(kp)}",
                               f"{head} | Keep: {nm(kp)}"))
            else:
                lines.append(t(
                    f"{head}｜建议保留：那张已有人工保留/待定标记（不写入）",
                    f"{head} | Keep: that photo already has a manual "
                    "keep/pending mark (not written)"))
            rej = [p for p in (self._plan["reject"] or {}) if p in id_set]
            if rej:
                names = t("、", ", ").join(nm(p) for p in rej)
                lines.append(t(f"　　建议不要：{names}",
                               f"    Reject: {names}"))
            ur = sorted(unrec & id_set)
            if ur:
                names = t("、", ", ").join(nm(p) for p in ur)
                lines.append(t(
                    f"　　识别不到鸟（由你选择处理方式）：{names}",
                    f"    Unrecognized (your call): {names}"))
        lone = sorted(unrec - grouped)      # 未入重复组的识别不到鸟
        if lone:
            names = t("、", ", ").join(
                Path((self._meta.get(p) or self._rows.get(p) or {})
                     .get("path") or "").name or str(p) for p in lone)
            lines.append(t(
                f"识别不到鸟（未入重复组，由你选择处理方式）：{names}",
                f"Unrecognized (not in any group, your call): {names}"))
        if self._overrides:
            lines.append(t("　　已人工修改：",
                           "    Manually changed: ")
                         + t("、", ", ").join(
                             f"{Path((self._meta.get(p) or {}).get('path') or '').name or p}"
                             f"→{v}" for p, v in sorted(self._overrides.items())))
        skipped = int(self._plan.get("skipped_groups") or 0)
        if skipped:
            lines.append(t(
                f"另有 {skipped} 组只有 1 张在本次范围里：留给查重取舍窗口。",
                f"{skipped} more group(s) have 1 photo in this range: "
                "left to Compare & cull."))
        box = QDialog(self)
        box.setWindowTitle(t("自动预选明细", "Auto preselect details"))
        v = QVBoxLayout(box)
        ed = QTextEdit()
        ed.setReadOnly(True)
        ed.setPlainText("\n".join(lines)
                        if lines else t("（没有需要展示的组）",
                                        "(no groups to show)"))
        ed.setMinimumSize(560, 400)
        v.addWidget(ed, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        close_btn = QPushButton(t("关闭", "Close"))
        close_btn.setAutoDefault(False)
        close_btn.clicked.connect(box.accept)
        row.addWidget(close_btn)
        v.addLayout(row)
        box.exec()

    # ---------- 应用 ----------
    def _apply(self):
        p = self._plan
        if not p:
            return
        keep, rej, pend = _effective_plan_sets(
            p, bool(self.dup_chk.isChecked()), self.unrec_combo.currentData(),
            getattr(self, "_overrides", None) or {})
        if not (keep or rej or pend):
            return
        state = {"mu": None, "ids": [],
                 "protected": {"skipped": [], "risks": []},
                 "out": None}

        def _apply_inner():
            # 写之前再次复核: 每张此刻仍满足可写候选条件(pick=='', 非视频/
            # 在本机; 第 11 项: 不覆盖人工 pick, 已 reject 不是候选),
            # 不满足的跳过。
            ids_now = sorted(set(keep) | set(rej) | set(pend))
            still = set()
            op_ids = getattr(self, "_op_ids", None)
            for r in self.lib.cull_candidates(ids_now):
                if (op_ids is None or int(r["id"]) in op_ids) \
                        and is_candidate(r) and not (r.get("pick") or ""):
                    still.add(int(r["id"]))
            kept = [pid for pid in sorted(keep) if pid in still]
            rejn = [pid for pid in sorted(rej) if pid in still]
            pendn = [pid for pid in sorted(pend) if pid in still]
            if not (kept or rejn or pendn):
                return "empty"
            # 批量拒绝的集合效应保护: 按本批次拟落标后的最终状态模拟,
            # 只跳过会让某鸟种可用照片归零的 reject; pending/keep 不减少
            # 可用照片数、不因本规则跳过。一张照片多鸟种按每种分别判断;
            # 同鸟种多张同批 reject 整体判断跳过其一。
            if rejn and hasattr(self.lib, "protect_last_usable_rejects"):
                prot = self.lib.protect_last_usable_rejects(rejn)
                rejn = [int(x) for x in (prot.get("reject") or [])]
                state["protected"] = {
                    "skipped": [int(x) for x in (prot.get("skipped") or [])],
                    "risks": list(prot.get("risks") or []),
                }
            final_ids = sorted(set(kept) | set(rejn) | set(pendn))
            if final_ids:
                mu = MarkUndo.get(self.lib)
                mu.push_pick(final_ids, "",
                             label=t("自动预选", "Auto preselect"))
                state["mu"] = mu
                state["ids"] = final_ids
                groups: dict[str, list[int]] = {
                    "keep": kept, "pending": pendn, "reject": rejn}
                if hasattr(self.lib, "set_pick_groups_atomic"):
                    self.lib.set_pick_groups_atomic(groups)
                else:
                    for tier in ("keep", "pending", "reject"):
                        if groups[tier]:
                            self.lib.set_pick(groups[tier], tier)
            state["out"] = (kept, rejn, pendn)
            return "ok"

        # C1: 复核/保护/keep+pending+reject 写入同一事务原子提交; 失败
        # 整体回滚且撤销记录与成功提交一致(不留下虚假的撤销步)。
        try:
            if hasattr(self.lib, "batch_transaction"):
                with self.lib.batch_transaction():
                    outcome = _apply_inner()
            else:
                outcome = _apply_inner()
        except Exception as exc:
            if state["mu"] is not None:
                state["mu"].discard_last(kind="pick", ids=state["ids"])
            try:
                self.note_lab.setText(t(
                    f"应用自动预选失败：{exc}（未修改任何照片）",
                    f"Failed to apply auto preselect: {exc} "
                    "(no photo was changed)"))
                self.note_lab.setVisible(True)
            except Exception:
                pass
            return
        if outcome == "empty":
            self.note_lab.setText(t(
                "没有可应用的建议（这些照片刚被处理过）。",
                "No suggestions to apply (the photos were just processed)."))
            self.note_lab.setVisible(True)
            return
        kept, rejn, pendn = state["out"]
        plan = dict(p)
        plan["keep"] = {pid: keep[pid] for pid in kept}
        plan["reject"] = {pid: rej[pid] for pid in rejn}
        plan["pending"] = {pid: pend[pid] for pid in pendn}
        plan["applied"] = {"keep": len(kept), "pending": len(pendn),
                           "reject": len(rejn)}
        skipped = list(state["protected"]["skipped"])
        plan["protected_skipped"] = len(skipped)
        plan["protected_ids"] = skipped
        plan["protected_risks"] = list(state["protected"]["risks"])
        if skipped:
            note = t(f"{len(skipped)} 张被保护照片已跳过，需手动确认",
                     f"{len(skipped)} protected photo(s) skipped — "
                     "confirm manually")
            plan["protected_note"] = note
            try:
                self.note_lab.setText(note)
                self.note_lab.setVisible(True)
            except Exception:
                pass
            try:
                self.protected_skipped = len(skipped)
                self.protected_ids = skipped
                self.protected_note = note
            except Exception:
                pass
            # 汇总提示(非模态, 不逐张弹窗): 主窗口右下角通知一条; 过片
            # 窗口的状态行也会带上这句(见 cull_dialog._auto_preselect)
            win = getattr(self, "win", None)
            if win is not None:
                try:
                    from .notify_popup import NotifyPopup
                    NotifyPopup.show(win, note, ms=6000)
                except Exception:
                    pass
        self.plan = plan
        self.accept()

    # ---------- 收尾 ----------
    def done(self, r):
        """关闭安全: 后台扫描线程先断开回调再等待(带超时); 超时后线程
        自然收尾(结果信号已断开, emit 也兜 RuntimeError), 不会碰已销毁
        的控件; 引用挂在 _LIVE 由退出清单兜底。"""
        self._closing = True
        self._thumb_stop["stop"] = True
        try:
            self._thumb_sig.ready.disconnect(self._thumb_ready)
        except (TypeError, RuntimeError):
            pass
        ws = list(getattr(self, "_workers", set()))
        if self._worker is not None and self._worker not in ws:
            ws.append(self._worker)
        for w in ws:
            try:
                w.stop()
            except Exception:
                pass
        for w in ws:
            try:
                w.wait(10000)
            except Exception:
                pass
            _live_discard(w)
        try:
            self._workers.clear()
        except Exception:
            pass
        self._worker = None
        super().done(r)
