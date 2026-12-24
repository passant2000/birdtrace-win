# -*- coding: utf-8 -*-
"""导入页: 引用 / 复制 / 移动三种导入方式。

来源: 选择图片文件(可多选) 或 文件夹(+子文件夹开关)
模式: 引用原位置 / 复制到新位置
地区: 级联选择 全球/国家/省份, 识别时作为地理先验
"""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QThread, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QMessageBox, QProgressBar,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ..core import prefs, regions
from ..core.importer import IMPORT_EXTS, import_files, scan_sources
from ..core.scan import scan_roots_get, scan_roots_set
from ..db import Library
from ..i18n import t
from ..media import ensure_thumbnail, file_hash
from .. import theme
from ..theme.widgets import PhotoGridItem, SegmentedControl, ToggleSwitch, make_card

PREVIEW_THUMB = 120
GRID_COLS = 7
# 导入方式段位→方式键(与下面 SegmentedControl 的段序一一对应, 顺序固定)。
# 记忆里存键不存裸下标: 将来段序重排也不受影响; 恢复与 _start_import 共用
# 这一张表, 不会两边漂移。
MODE_SEG_KEYS = ("ref", "copy", "move")


def _is_unsupported_sidecar_issue(it) -> bool:
    """R2: 判断 Sidecar 失败项是否属于未知 major 版本（用于界面明确提示）。"""
    err = str((it or {}).get("error") or (it or {}).get("reason") or "").lower()
    return ("unsupported_version" in err
            or "unsupported sidecar major" in err
            or "不支持版本" in err)  # i18n:ok


class PreviewThread(QThread):
    """后台扫描+hash+缩略图: 选文件夹后UI不冻结(每张回传一个预览项)。"""
    item_ready = Signal(object, str, object, bool)   # Path, hash|None, QPixmap|None, imported
    scan_done = Signal(int, int)                     # total, duplicated

    def __init__(self, lib: Library, files, parent=None):
        super().__init__(parent)
        self.lib = lib
        self.files = files
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        total = len(self.files)
        dup = 0
        try:
            # 批量hash后一次性查库, 减少SQLite往返
            CHUNK = 200
            known_paths = set()
            for f in self.files:
                if self._stop:
                    break
                if self.lib.photo_by_path(str(f)):
                    known_paths.add(str(f))
            for i in range(0, total, CHUNK):
                if self._stop:
                    break
                chunk = self.files[i:i + CHUNK]
                hashes = {}
                for f in chunk:
                    try:
                        hashes[f] = file_hash(f)
                    except OSError:
                        hashes[f] = None
                known = self.lib.existing_hashes([h for h in hashes.values() if h])
                for f in chunk:
                    if self._stop:
                        break
                    fh = hashes.get(f)
                    imported = str(f) in known_paths or (fh in known if fh else False)
                    if imported:
                        dup += 1
                    pm = None
                    if fh:
                        tp = ensure_thumbnail(self.lib.root, f, fh, PREVIEW_THUMB * 2)
                        if tp:
                            pm = QPixmap(str(tp))
                    self.item_ready.emit(f, fh, pm, imported)
            self.scan_done.emit(total, dup)
        finally:
            if threading.current_thread() is not threading.main_thread():
                try:
                    self.lib.conn.close()
                except Exception:
                    pass


class ImportThread(QThread):
    progress = Signal(int, int, str)
    done = Signal(dict)

    def __init__(self, lib: Library, files, mode, dest, region_id,
                 spot_id=None, auto_spot=True, parent=None):
        super().__init__(parent)
        self.lib = lib
        self.files = files
        self.mode = mode
        self.dest = dest
        self.region_id = region_id
        self.spot_id = spot_id
        self.auto_spot = auto_spot
        self._stop = False   # request_stop 置位(WP-T T1), 线程安全

    def request_stop(self):
        """取消导入(WP-T T1): 置位标志, import_files 的 should_stop 里读;
        已入库的照片保留。"""
        self._stop = True

    def stop(self):
        """统一停止接口（V12 §3.9）：等价 request_stop()。"""
        self.request_stop()

    def is_stop_requested(self) -> bool:
        return bool(self._stop)

    def run(self):
        try:
            stats = import_files(self.lib, self.files, self.mode, self.dest,
                                 self.region_id, spot_id=self.spot_id,
                                 auto_spot=self.auto_spot,
                                 should_stop=lambda: self._stop,
                                 progress_cb=lambda d, t, name: self.progress.emit(d, t, name))
        finally:
            if threading.current_thread() is not threading.main_thread():
                try:
                    self.lib.conn.close()
                except Exception:
                    pass
        self.done.emit(stats)


class ImportPage(QWidget):
    def __init__(self, lib: Library, assets_dir: Path, win):
        super().__init__()
        self.lib = lib
        self.assets = assets_dir
        self.win = win
        self.files: list[Path] = []
        self.existing: set[str] = set()   # 已在库中的内容hash
        self.import_thread = None
        self._import_threads: list = []   # 并发导入时保留全部活动线程引用
        self.preview_thread = None
        self._known_hashes: dict = {}     # Path -> hash(预览线程回传)
        # WP-T T4 导入小结 + L: 按 batch_id 管理完整批次生命周期(并发导入
        # 不覆盖旧批; 每批各自等识别/自动评星/弹小结)。旧单槽属性
        # _pending_summary/_pending_summary_batch 保留为兼容视图。
        self._pending_batches: dict = {}
        self._pending_current_batch = None
        self._pending_legacy_ids = None
        self._last_import_stats = None
        self.setAcceptDrops(True)   # WP-T T2: 文件/文件夹拖进导入页
        self._build_ui()
        # WP-T T4: 识别收尾(controller信号)→有待小结批次就弹导入小结
        ctl = getattr(self.win, "_ctl", None)
        if ctl is not None and hasattr(ctl, "recognition_finished"):
            ctl.recognition_finished.connect(self._on_recognition_finished)
        if ctl is not None and hasattr(ctl, "auto_rating_finished"):
            ctl.auto_rating_finished.connect(self._on_auto_rating_finished)

    # ---------- 待小结批次生命周期(按 batch_id, 并发导入安全) ----------
    def _register_pending_batch(self, batch_id, new_ids, stats=None):
        bid = int(batch_id)
        rec = self._pending_batches.get(bid)
        if rec is None:
            rec = {
                "batch_id": bid, "new_ids": [], "stats": None,
                "recognition_done": False,
                "auto_rating_started": False,
                "auto_rating_done": False,
                "auto_rating_result": None,
            }
            self._pending_batches[bid] = rec
        if new_ids is not None:
            rec["new_ids"] = [int(x) for x in new_ids]
        if stats is not None:
            rec["stats"] = dict(stats)
        self._pending_current_batch = bid
        return rec

    def has_running_import(self) -> bool:
        """是否有导入线程仍在运行(并发导入时检查全部活动线程)。"""
        cands = list(getattr(self, "_import_threads", []) or [])
        if self.import_thread is not None:
            cands.append(self.import_thread)
        for th in cands:
            try:
                fn = getattr(th, "isRunning", None)
                if callable(fn) and fn():
                    return True
            except Exception:
                pass
        return False

    def pending_auto_rating_batches(self) -> list[int]:
        """尚未启动/完成自动评星的待小结批次(按登记顺序)。"""
        out = []
        for bid, rec in self._pending_batches.items():
            if rec.get("auto_rating_done") or rec.get("auto_rating_started"):
                continue
            out.append(int(bid))
        return out

    def mark_auto_rating_started(self, batch_id):
        rec = self._pending_batches.get(int(batch_id))
        if rec is not None:
            rec["auto_rating_started"] = True

    @property
    def _pending_summary(self):
        """兼容旧单槽视图: 当前/最近待小结批次的 new_ids; None=无待小结。"""
        if self._pending_legacy_ids is not None:
            return list(self._pending_legacy_ids)
        if not self._pending_batches:
            return None
        bid = self._pending_current_batch
        if bid is not None and bid in self._pending_batches:
            return list(self._pending_batches[bid]["new_ids"])
        last = next(reversed(self._pending_batches))
        return list(self._pending_batches[last]["new_ids"])

    @_pending_summary.setter
    def _pending_summary(self, value):
        if value is None:
            self._pending_batches.clear()
            self._pending_legacy_ids = None
            self._pending_current_batch = None
            return
        # 旧单槽用法: 先登记 ids、再设 _pending_summary_batch 时落到对应
        # batch_id 条目; 始终暂存, 避免并发直接设置时覆盖上一批
        self._pending_legacy_ids = [int(x) for x in list(value)]

    @property
    def _pending_summary_batch(self):
        """兼容旧单槽视图: 当前/最近待小结 batch_id。"""
        if self._pending_legacy_ids is not None and \
                self._pending_current_batch is None:
            return None
        if self._pending_current_batch is not None:
            return self._pending_current_batch
        if self._pending_batches:
            return next(reversed(self._pending_batches))
        return None

    @_pending_summary_batch.setter
    def _pending_summary_batch(self, value):
        if value is None:
            self._pending_current_batch = None
            return
        bid = int(value)
        ids = self._pending_legacy_ids
        self._pending_legacy_ids = None
        if ids is not None:
            self._register_pending_batch(bid, ids, None)
        else:
            self._pending_current_batch = bid

    def _build_ui(self):
        # 整页可滚动: 卡片多时不再撑大窗口最小高度(窗口可自由缩小)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        page_scroll = QScrollArea()
        page_scroll.setWidgetResizable(True)
        page_scroll.setFrameShape(QScrollArea.NoFrame)
        content = QWidget()
        outer.addWidget(page_scroll)
        page_scroll.setWidget(content)

        lay = QVBoxLayout(content)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)

        from ..theme.widgets import PageHeader
        lay.addWidget(PageHeader(t("导入照片", "Import photos")))

        # ---- 常用目录新照片内嵌提示(WP-T T3): controller后台扫描发现新
        # 照片时出现, 点「去导入」把目录填进来源并开始预览; 不弹模态框 ----
        self.roots_notice = QFrame()
        self.roots_notice.setObjectName("Card")
        rn = QHBoxLayout(self.roots_notice)
        rn.setContentsMargins(14, 8, 14, 8)
        self.roots_notice_lab = QLabel("")
        self.roots_notice_lab.setObjectName("Hint")
        rn.addWidget(self.roots_notice_lab, 1)
        self.roots_notice_btn = QPushButton(t("去导入", "Import now"))
        self.roots_notice_btn.setObjectName("Primary")
        self.roots_notice_btn.setCursor(Qt.PointingHandCursor)
        self.roots_notice_btn.clicked.connect(self._go_new_in_roots)
        rn.addWidget(self.roots_notice_btn)
        self.roots_notice.setVisible(False)
        lay.addWidget(self.roots_notice)

        # ---- 地区(重要: 边框高亮——选错地区=识别按错误名录跑, 2026-11-04用户) ----
        # 样式选择器必须限定#Card: 裸QFrame{}会级联到全部子控件(QLabel也继承
        # QFrame), 0.8.0-test2用户实测"橙色框难看"=卡内每个标签都被套了橙框
        card3, form3 = make_card(t("拍摄地区（提高识别准确率）", "Region (improves ID accuracy)"))
        card3.setStyleSheet(
            "QFrame#Card{border:2px solid #F5A623;border-radius:14px;}")
        reg_row = QHBoxLayout()
        self.country_combo = QComboBox()
        self.sub_combo = QComboBox()
        self.country_combo.setMinimumWidth(220)
        self.sub_combo.setMinimumWidth(220)
        self.country_combo.currentIndexChanged.connect(self._country_changed)
        reg_row.addWidget(self.country_combo)
        reg_row.addWidget(self.sub_combo)
        reg_row.addStretch(1)
        form3.addLayout(reg_row)
        reg_hint = QLabel(t("识别时会结合所选地区与拍摄月份的物种分布先验重新排序识别结果。",
                            "Identification results are reranked using species distribution "
                            "priors for the selected region and capture month."))
        reg_hint.setObjectName("Hint")
        reg_hint.setWordWrap(True)   # 长说明不换行会把整页撑宽(窄窗口出横向滚动条)
        form3.addWidget(reg_hint)
        lay.addWidget(card3)
        # ---- 来源 ----
        card, form = make_card(t("来源", "Source"))
        # 按钮行可换行(2026-11-30审视: 原来是不换行的QHBoxLayout, 860宽下
        # 四个按钮+子文件夹开关排不下, 把整页撑出横向滚动条)
        from ..theme.widgets import FlowLayout
        row = FlowLayout(spacing=10, compact_hint=True)
        b_files = QPushButton(t("选择图片文件…", "Select photos…"))
        b_files.setCursor(Qt.PointingHandCursor)
        b_files.clicked.connect(self._pick_files)
        b_folder = QPushButton(t("选择文件夹…", "Select folder…"))
        b_folder.setCursor(Qt.PointingHandCursor)
        b_folder.clicked.connect(self._pick_folder)
        row.addWidget(b_files)
        row.addWidget(b_folder)
        # 开始导入放在来源卡里(顶部): 选完文件夹按钮就在手边,
        # 不用再滚到底部(用户需求; 预览后台化后选完即可导入)
        self.go_btn = QPushButton(t("开始导入", "Start import"))
        self.go_btn.setObjectName("Primary")
        self.go_btn.setCursor(Qt.PointingHandCursor)
        self.go_btn.setEnabled(False)
        self.go_btn.clicked.connect(self._start_import)
        row.addWidget(self.go_btn)
        # 取消导入(WP-T T1): 导入期间显示在开始按钮旁
        self.cancel_btn = QPushButton(t("取消导入", "Cancel import"))
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self._cancel_import)
        row.addWidget(self.cancel_btn)
        # 临时识别: 截图/任选图片直接识别, 不入库
        from ..theme import icons
        self.tempid_btn = QPushButton(
            (t("临时识别…", "Quick ID…") if icons.available()
             else t("🔍 临时识别…", "🔍 Quick ID…")))
        icons.set_icon(self.tempid_btn, "search", None, 16)
        self.tempid_btn.setCursor(Qt.PointingHandCursor)
        self.tempid_btn.setToolTip(t(
            "对剪贴板截图或任选图片直接识别鸟种，不保存到照片库",
            "Recognize a pasted screenshot or any image without saving it "
            "to the library"))
        self.tempid_btn.clicked.connect(self._open_temp_id)
        row.addWidget(self.tempid_btn)

        self.recursive = ToggleSwitch(True)
        lab = QLabel(t("包含子文件夹", "Include subfolders"))
        lab.setObjectName("RowLabel")
        rec = QWidget()              # 标签+开关打成一件, 折行时也居中对齐
        rh = QHBoxLayout(rec)
        rh.setContentsMargins(0, 0, 0, 0)
        rh.setSpacing(8)
        rh.addWidget(lab)
        rh.addWidget(self.recursive)
        row.addWidget(rec)
        row.invalidate()
        form.addLayout(row)

        self.src_label = QLabel(t(
            "尚未选择 · 支持JPG / PNG / WebP / HEIC"
            "（同名 RAW/DNG 自动成对编目）",
            "Nothing selected · JPG / PNG / WebP / HEIC supported "
            "(same-name RAW/DNG pairs are cataloged together)"))
        self.src_label.setObjectName("Hint")
        self.src_label.setWordWrap(True)
        form.addWidget(self.src_label)
        lay.addWidget(card)

        # ---- 目标 ----
        card2, form2 = make_card(t("导入方式", "Import mode"))
        # 记忆统一(WP-P 推给 WP-T 补做): 恢复上次手选的导入方式。存的是
        # 方式键("ref"/"copy"/"move", 见 MODE_SEG_KEYS)不是裸下标; 没记过/
        # 存坏→默认第0段(引用原位置), 与改造前一致
        m = prefs.recall(self.lib, "import_page").get("mode")
        m_idx = MODE_SEG_KEYS.index(m) if m in MODE_SEG_KEYS else 0
        self.mode_seg = SegmentedControl(
            [t("引用原位置（文件不动）", "Reference (no move)"),
             t("复制到新位置", "Copy to new folder"),
             t("移动到新位置", "Move to new folder")], current=m_idx)
        form2.addWidget(self.mode_seg)
        # changed 只在用户点击段位时发(程序 setCurrent 不发): 在这里记用户
        # 手选; 构造恢复/程序赋值都不经过它, 不会把默认值写进记忆
        self.mode_seg.changed.connect(self._mode_changed)
        self.mode_seg.changed.connect(
            lambda i: prefs.remember(self.lib, "import_page",
                                     {"mode": MODE_SEG_KEYS[i]}))

        dest_row = QHBoxLayout()
        self.dest_edit = QLineEdit()
        self.dest_edit.setPlaceholderText(t("选择复制目标文件夹…", "Choose destination folder…"))
        self.dest_edit.setReadOnly(True)
        b_dest = QPushButton(t("选择…", "Browse…"))
        b_dest.setCursor(Qt.PointingHandCursor)
        b_dest.clicked.connect(self._pick_dest)
        dest_row.addWidget(self.dest_edit, 1)
        dest_row.addWidget(b_dest)
        self.dest_row_widget = QWidget()
        self.dest_row_widget.setLayout(dest_row)
        self.dest_row_widget.setVisible(False)
        form2.addWidget(self.dest_row_widget)

        hint = QLabel(t("引用：文件留在原地，鸟迹只做记录（最安全）；"
                        "复制：按 拍摄年月/ 归档副本到目标目录；"
                        "移动：把文件移入目标目录归档（原位置不再保留）。",
                        "Reference: files stay in place and BirdTrace only records them "
                        "(safest); Copy: archives copies to the destination folder by "
                        "year/month taken; Move: moves files into the destination folder "
                        "(originals not kept)."))
        hint.setObjectName("Hint")
        hint.setWordWrap(True)   # 长说明不换行会把整页撑宽(窄窗口出横向滚动条)
        form2.addWidget(hint)
        # 导入识别收尾后直接进入过片(2026-12-14): 设置存库, 小结弹窗里的
        # 同名勾选与本页双向同步(refresh/showEvent 各对一次表)。
        # 英文文案不带「&」——QCheckBox 同样把裸&当助记符吞掉
        self.chk_auto_cull = QCheckBox(
            t("导入识别完成后直接进入过片",
              "Go straight to culling after import and ID"))
        self.chk_auto_cull.setChecked(
            self.lib.get_setting("auto_cull_after_import", "0") == "1")
        self.chk_auto_cull.toggled.connect(self._auto_cull_toggled)
        form2.addWidget(self.chk_auto_cull)
        lay.addWidget(card2)


        # ---- 鸟点 ----
        card4, form4 = make_card(t("挂到鸟点（可省）", "Assign to spot (optional)"))
        spot_row = QHBoxLayout()
        self.spot_combo = QComboBox()
        self.spot_combo.setMinimumWidth(280)
        self.spot_combo.currentIndexChanged.connect(self._spot_changed)
        # activated 只在用户手选下拉项时发(程序赋值/恢复都不触发): 在这里
        # 记忆(WP-P); 拖拽/刷新设源等程序流程不会把默认项写进记忆
        self.spot_combo.activated.connect(self._spot_picked)
        spot_row.addWidget(self.spot_combo)
        spot_row.addStretch(1)
        form4.addLayout(spot_row)
        self.spot_hint = QLabel(t("自动：按照片EXIF的GPS归组，300米内并入已有鸟点，"
                                  "没有就自动新建。相机没有GPS时，导入完成后"
                                  "会询问是否为整批照片设置鸟点。",
                                  "Auto: groups photos by EXIF GPS, merging into existing "
                                  "spots within 300 meters and creating new ones as needed. "
                                  "If the camera has no GPS, you'll be asked after import "
                                  "whether to assign a spot to the whole batch."))
        self.spot_hint.setObjectName("Hint")
        self.spot_hint.setWordWrap(True)
        form4.addWidget(self.spot_hint)
        lay.addWidget(card4)

        # ---- 常用目录增量扫描(1.0冲刺⑯): 这里只手动扫描; 启动后的后台
        # 自动扫描在 controller(WP-T T3), 发现新照片走顶部内嵌提示 ----
        card_s, form_s = make_card(t("常用目录增量扫描", "Scan library folders"))
        srow = QHBoxLayout()
        from PySide6.QtWidgets import QStackedWidget
        self.scan_list = QListWidget()
        self.scan_list.setMaximumHeight(88)
        # 空态(2026-11-30审视: 一个目录都没登记时这里是一块空白, 没有任何提示)
        self.scan_empty = QLabel(t(
            "还没有登记常用目录——点「添加目录…」选一个你拍完经常往里存照片的"
            "文件夹，以后点「扫描增量」就只导入新照片。",
            "No folders registered yet — click \"Add folder…\" to pick one you "
            "copy new photos into; \"Scan for changes\" then imports only "
            "what's new."))
        self.scan_empty.setObjectName("Hint")
        self.scan_empty.setWordWrap(True)
        self.scan_empty.setAlignment(Qt.AlignCenter)
        self.scan_stack = QStackedWidget()
        self.scan_stack.addWidget(self.scan_list)
        self.scan_stack.addWidget(self.scan_empty)
        srow.addWidget(self.scan_stack, 1)
        self._scan_refresh()
        sbtns = QVBoxLayout()
        b_add = QPushButton(t("添加目录…", "Add folder…"))
        b_add.setCursor(Qt.PointingHandCursor)
        b_add.clicked.connect(self._scan_add)
        sbtns.addWidget(b_add)
        b_rm = QPushButton(t("移除所选", "Remove selected"))
        b_rm.setCursor(Qt.PointingHandCursor)
        b_rm.clicked.connect(self._scan_remove)
        sbtns.addWidget(b_rm)
        sbtns.addStretch(1)
        srow.addLayout(sbtns)
        form_s.addLayout(srow)
        srow2 = QHBoxLayout()
        b_scan = QPushButton(t("扫描增量", "Scan for changes"))
        b_scan.setObjectName("Primary")
        b_scan.setCursor(Qt.PointingHandCursor)
        b_scan.setToolTip(t(
            "手动扫描常用目录：新文件/疑似移动/内容变化三类候选；"
            "绝不自动改库或移动文件，导入/重链由你确认",
            "Manually scan library folders for new / moved / changed "
            "candidates; nothing is written until you confirm"))
        b_scan.clicked.connect(self._scan_run)
        srow2.addWidget(b_scan)
        self.scan_status = QLabel("")
        self.scan_status.setObjectName("Hint")
        srow2.addWidget(self.scan_status, 1)
        form_s.addLayout(srow2)
        scan_hint = QLabel(t(
            "说明：只对登记的目录手动扫描（分层判定，同路径同大小同修改时间"
            "的文件不重复算哈希）；文件消失不在这里处理——由离线/丢失机制管，"
            "扫描根不可访问时不会误标丢失。",
            "Manual scan only (layered checks; unchanged files are not "
            "re-hashed). Missing files are handled by the offline/missing "
            "mechanism, not here — an unreachable root never marks anything "
            "missing."))
        scan_hint.setWordWrap(True)
        scan_hint.setObjectName("Hint")
        scan_hint.setWordWrap(True)   # 长说明不换行会把整页撑宽(窄窗口出横向滚动条)
        form_s.addWidget(scan_hint)
        lay.addWidget(card_s)

        # ---- 预览网格 ----
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        self.scroll.setWidget(self.grid_host)
        self.scroll.setMinimumHeight(160)
        lay.addWidget(self.scroll, 1)

        # ---- 底部状态条(开始导入已挪到顶部来源卡) ----
        bottom = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setFixedHeight(10)
        self.progress.setVisible(False)
        self.status = QLabel("")
        self.status.setObjectName("Hint")
        bottom.addWidget(self.status, 1)
        self.sidecar_btn = QPushButton(t("查看 Sidecar 回填详情…",
                                          "View Sidecar restore details…"))
        self.sidecar_btn.setCursor(Qt.PointingHandCursor)
        self.sidecar_btn.setVisible(False)
        self.sidecar_btn.clicked.connect(self._show_sidecar_details)
        bottom.addWidget(self.sidecar_btn)
        bottom.addWidget(self.progress, 2)
        lay.addLayout(bottom)

        self._load_regions()
        self._load_spots()
        # setCurrent 不发 changed(SegmentedControl既有坑): 初值手动对齐——
        # 恢复的不是第0段时, 目标目录行的显隐也要跟上
        self._mode_changed(self.mode_seg.currentIndex())

    # ---------- 鸟点 ----------
    AUTO = "__auto__"
    NONE = "__none__"
    NEW = "__new__"

    # ---------- 常用目录增量扫描(1.0冲刺⑯) ----------
    def _scan_add(self):
        d = QFileDialog.getExistingDirectory(
            self, t("添加常用目录", "Add library folder"))
        if not d:
            return
        roots = scan_roots_get(self.lib)
        if d not in roots:
            roots.append(d)
            scan_roots_set(self.lib, roots)
        self._scan_refresh()

    def _scan_refresh(self):
        """重填常用目录列表; 一个都没有时显示空态说明而不是空白。"""
        roots = scan_roots_get(self.lib)
        self.scan_list.clear()
        for r in roots:
            self.scan_list.addItem(r)
        self.scan_stack.setCurrentWidget(
            self.scan_list if roots else self.scan_empty)

    def _scan_remove(self):
        for it in self.scan_list.selectedItems():
            roots = scan_roots_get(self.lib)
            if it.text() in roots:
                roots.remove(it.text())
                scan_roots_set(self.lib, roots)
        self._scan_refresh()

    def _scan_run(self):
        if self._shutdown_blocks_tasks():
            return
        roots = scan_roots_get(self.lib)
        if not roots:
            QMessageBox.information(
                self, t("扫描增量", "Scan"),
                t("先添加要扫描的目录。", "Add a folder to scan first."))
            return
        from ..core.scan import scan_increment
        new_entries, moved, changed, errs = [], [], [], []
        for r in roots:
            res = scan_increment(self.lib, r)
            if not res["ok"] and not res.get("partial"):
                errs.append(f"{r}: {res['error']}")
                continue
            if res.get("partial"):
                errs.append(f"{r}: {res['error']}")
            new_entries += res.get("new") or []
            moved += res.get("moved") or []
            changed += res.get("changed") or []
        self._last_scan = {"new": new_entries, "moved": moved,
                           "changed": changed}
        self.scan_status.setText(t(
            f"新增 {len(new_entries)} · 疑似移动/改名 {len(moved)} · "
            f"内容变化 {len(changed)}"
            + (f" · {len(errs)} 个目录出错" if errs else ""),
            f"New {len(new_entries)} · moved {len(moved)} · "
            f"changed {len(changed)}"
            + (f" · {len(errs)} folder error(s)" if errs else "")))
        if errs:
            QMessageBox.warning(self, t("部分目录出错", "Folder errors"),
                                "\n".join(errs))
        # 候选处理(全部人工确认, 绝不自动写库)
        if moved:
            q = QMessageBox.question(
                self, t("疑似移动/改名", "Moved or renamed"),
                t(f"发现 {len(moved)} 个文件疑似移动/改名（内容哈希与库内"
                  "记录一致）。按内容重新链接这些记录？",
                  f"{len(moved)} file(s) look moved/renamed (content hash "
                  "matches a library record). Relink these records by "
                  "content?"),
                QMessageBox.Yes | QMessageBox.No,
                defaultButton=QMessageBox.No)
            if q == QMessageBox.Yes:
                n = 0
                for e in moved:
                    n += self.lib.relink_one(e["relink_photo_ids"][0]
                                             if e.get("relink_photo_ids")
                                             else None, e["path"],
                                             e["hash"]) or 0
                self.scan_status.setText(self.scan_status.text() +
                                         t(f" · 已重链 {n}", f" · relinked {n}"))
                if hasattr(self.win, "library_changed"):
                    self.win.library_changed.emit()
        if new_entries:
            # 与手动导入同一套设置: 地区/鸟点取当前页面选择, 弹窗一次说清
            region = self.current_region()
            region_txt = self._region_choice_text(region)
            spot_txt = self._spot_choice_text()
            q = QMessageBox.question(
                self, t("新增文件", "New files"),
                t(f"发现 {len(new_entries)} 张新照片。\n拍摄地区：{region_txt}\n"
                  f"鸟点：{spot_txt}\n导入方式：引用原位置（文件不动）\n\n"
                  "导入后立即开始识别。现在导入？",
                  f"Found {len(new_entries)} new photo(s).\n"
                  f"Region: {region_txt}\n"
                  f"Spot: {spot_txt}\n"
                  "Mode: reference (files stay in place)\n\n"
                  "Recognition starts right after import. Import now?"),
                QMessageBox.Yes | QMessageBox.No,
                defaultButton=QMessageBox.No)
            if q == QMessageBox.Yes:
                # 上一次导入还在跑就不叠加启动(同页只有一个ImportThread)
                if self.import_thread is not None \
                        and self.import_thread.isRunning():
                    QMessageBox.information(
                        self, t("正在导入", "Import in progress"),
                        t("正在导入，请等当前导入完成后再扫描。",
                          "An import is still running — wait for it to "
                          "finish, then scan again."))
                    return
                # 与手动导入完全同一条链路: _launch_import→ImportThread→
                # _import_progress(逐张拉起识别)→_import_done(挂点询问+刷新)
                self._launch_import([Path(e["path"]) for e in new_entries],
                                    "ref", None, region)
                self.scan_status.setText(self.scan_status.text() +
                                         t(" · 已开始导入",
                                           " · import started"))
            else:
                self.scan_status.setText(self.scan_status.text() +
                                         t(" · 未导入", " · not imported"))
        if changed:
            QMessageBox.information(
                self, t("内容变化", "Changed"),
                t(f"{len(changed)} 个文件内容与入库时不同（同路径已重算哈希"
                  "不一致）——不自动覆盖。清单已写入状态栏，如确认是重修版"
                  "请先移除旧记录再导入。",
                  f"{len(changed)} file(s) differ from their library record "
                  "(re-hashed at same path) — not overwritten. Remove the "
                  "old record first if this is a re-export."))
        if not (new_entries or moved or changed):
            QMessageBox.information(
                self, t("扫描完成", "Scan done"),
                t("没有发现变化。", "Nothing changed."))

    # ---------- 常用目录自动扫描提示(WP-T T3) ----------
    def show_new_in_roots(self, n: int, root: str = ""):
        """controller后台自动扫描发现新照片后调用: 顶部内嵌提示一条
        (带「去导入」按钮), 不弹模态框。root=首个发现新照片的目录。"""
        self._roots_notice_root = root
        self.roots_notice_lab.setText(t(
            f"常用目录发现 {n} 张新照片",
            f"{n} new photo(s) found in your library folders"))
        self.roots_notice.setVisible(True)

    def _go_new_in_roots(self):
        """「去导入」: 把目录填进来源并开始预览(与手动选文件夹一致)。"""
        root = getattr(self, "_roots_notice_root", "")
        if root:
            self._set_sources([Path(root)], folder=True)
        self.roots_notice.setVisible(False)

    def _clear_roots_notice(self):
        """用户导入过后清掉提示(角标/首页数字由controller.clear_new_in_roots清)。"""
        self.roots_notice.setVisible(False)

    def _load_spots(self):
        """刷新鸟点下拉, 尽量保持当前选择。"""  # i18n:ok docstring
        cur = self.spot_combo.currentData()
        if cur is None:
            # 首次填充(只有构造时下拉是空的): 从记忆恢复上次手选的鸟点
            # (WP-P); 没记过/鸟点已删→None 或 findData 找不到, 都走下面的
            # 回落停在默认第0项「自动按GPS」, 不抛异常也不选错点
            cur = self._recall_spot()
        self.spot_combo.blockSignals(True)
        self.spot_combo.clear()
        self.spot_combo.addItem(t("自动按GPS归组（推荐）", "Auto-group by GPS (recommended)"), self.AUTO)
        self.spot_combo.addItem(t("不挂鸟点", "No spot"), self.NONE)
        for sp in self.lib.spots_overview():
            self.spot_combo.addItem(
                t(f"{sp['name']}（{sp['n_photos']} 张）",
                  f"{sp['name']} ({sp['n_photos']} photos)"), sp["id"])
        self.spot_combo.addItem(t("＋ 新建鸟点…", "＋ New spot…"), self.NEW)
        idx = self.spot_combo.findData(cur) if cur is not None else 0
        self.spot_combo.setCurrentIndex(max(0, idx))
        self.spot_combo.blockSignals(False)
        self._update_spot_hint()

    def _spot_changed(self, *_):
        data = self.spot_combo.currentData()
        if data != self.NEW:
            # 记住非"新建"的选择(取消"新建"输入后回到这里, 不再跳第0项)
            self._spot_prev_data = data
            self._update_spot_hint()
            return
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, t("新建鸟点", "New spot"),
                                        t("鸟点名称（导入后可在「鸟点」页修改）：",
                                          "Spot name (can be edited later on the Spots page):"))
        self.spot_combo.blockSignals(True)
        if ok and name.strip():
            sid = self.lib.create_spot(name.strip())
            n = self.spot_combo.count()
            self.spot_combo.insertItem(
                n - 1, t(f"{name.strip()}（0 张）",
                         f"{name.strip()} (0 photos)"), sid)
            self.spot_combo.setCurrentIndex(n - 1)
            # 成功支也要更新记忆(信号被block不会走上面的记录分支), 否则
            # 再选"新建"又取消时会回到更早的选择而不是刚建的这个点
            self._spot_prev_data = sid
        else:
            prev = getattr(self, "_spot_prev_data", None)
            idx = self.spot_combo.findData(prev) if prev is not None else -1
            self.spot_combo.setCurrentIndex(max(0, idx))
        self.spot_combo.blockSignals(False)
        self._update_spot_hint()

    def _recall_spot(self):
        """记忆里的鸟点选择→下拉项 data: 存的是鸟点id或选项键(AUTO/NONE),
        不存下标。没记过/存坏了/是「新建」动作项→None; 鸟点id已被删除时
        原样返回, 由 _load_spots 的 findData 找不到而回落默认项。"""
        v = prefs.recall(self.lib, "import_page").get("spot")
        if v in (self.AUTO, self.NONE) or isinstance(v, int):
            return v
        return None

    def _spot_picked(self, _idx: int):
        """用户手选鸟点后记忆(WP-P): activated 只由用户操作触发, _load_spots
        的恢复与程序赋值都不经过它——不会把默认值写进记忆。选「新建」时本
        信号在挂点对话框收尾后才发, 此刻 currentData 已是最终结果(新点id
        或回退项), 按它记即可; 「新建」本身是动作项, 永不落库。"""
        data = self.spot_combo.currentData()
        if data is None or data == self.NEW:
            return
        prefs.remember(self.lib, "import_page", {"spot": data})

    def _update_spot_hint(self):
        data = self.spot_combo.currentData()
        if data == self.AUTO:
            self.spot_hint.setText(
                t("自动：按照片EXIF的GPS归组，300米内并入已有鸟点，没有就自动新建。",
                  "Auto: groups photos by EXIF GPS, merging into existing spots within "
                  "300 meters and creating new ones as needed."))
        elif data == self.NONE:
            self.spot_hint.setText(t("本次导入的照片不关联任何鸟点。",
                                     "Photos in this import won't be linked to any spot."))
        else:
            self.spot_hint.setText(t("本批导入的全部照片将挂到所选鸟点。",
                                     "All photos in this batch will be assigned to the selected spot."))

    def refresh(self):
        """库变化后刷新鸟点列表(main_window统一调用)。"""
        self._load_spots()
        self._sync_auto_cull()

    # ---------- 导入后直接过片(auto_cull_after_import) ----------
    def _auto_cull_toggled(self, on: bool):
        self.lib.set_setting("auto_cull_after_import", "1" if on else "0")

    def _sync_auto_cull(self):
        """勾选态对齐设置: 小结弹窗里的同名勾选改过之后, 回到本页也要
        对上(blockSignals防回写)。"""
        self.chk_auto_cull.blockSignals(True)
        self.chk_auto_cull.setChecked(
            self.lib.get_setting("auto_cull_after_import", "0") == "1")
        self.chk_auto_cull.blockSignals(False)

    def showEvent(self, e):
        """回到导入页时同步一次勾选态(小结弹窗里改过也对上)。"""
        super().showEvent(e)
        self._sync_auto_cull()

    def _open_cull_ids(self, ids):
        """对指定照片直接开过片对话框: 优先走时间线现成能力(自动接线
        分享/收藏/导出并刷新发信号), 没有主窗口/时间线时就地构造兜底。"""
        tl = getattr(self.win, "timeline", None) if self.win else None
        if tl is None and hasattr(self.win, "pages"):
            tl = self.win.pages.get("timeline")
        if tl is not None and hasattr(tl, "_open_cull"):
            tl._open_cull(ids)
            return
        from .cull_dialog import open_cull_dialog

        def _after(_r=0):
            try:
                if self.win is not None and hasattr(
                        self.win, "library_changed"):
                    self.win.library_changed.emit()
            except RuntimeError:
                pass
        open_cull_dialog(self.lib, self.win, ids, owner=self.win,
                         on_closed=_after)

    # ---------- 地区 ----------
    def _load_regions(self):
        tree = regions.build_tree()
        self.country_combo.blockSignals(True)
        self.country_combo.clear()
        self.country_combo.addItem(tree["global_name"], "GLOBAL")
        for c in tree["countries"]:
            self.country_combo.addItem(c["name"], c["id"])
        self.country_combo.blockSignals(False)
        # 恢复默认地区(可能是国家或省级, 如 CN / CN-11)
        saved = self.lib.get_setting("default_region", "GLOBAL")
        country_id = saved.split("-")[0] if saved not in ("GLOBAL", "") and "-" in saved else saved
        idx = self.country_combo.findData(country_id)
        self.country_combo.setCurrentIndex(max(0, idx))
        self._country_changed()
        if country_id != saved:
            i = self.sub_combo.findData(saved)
            if i > 0:
                self.sub_combo.setCurrentIndex(i)

    def _country_changed(self, *_):
        cid = self.country_combo.currentData()
        tree = regions.build_tree()
        country = next((c for c in tree["countries"] if c["id"] == cid), None)
        self.sub_combo.blockSignals(True)
        self.sub_combo.clear()
        if country and country["subs"]:
            self.sub_combo.addItem(t(f"整个{country['name']}", f"Entire {country['name']}"), country["id"])
            for s in country["subs"]:
                self.sub_combo.addItem(s["name"], s["id"])
            self.sub_combo.setEnabled(True)
        else:
            self.sub_combo.setEnabled(False)
        self.sub_combo.blockSignals(False)

    def current_region(self) -> str:
        cid = self.country_combo.currentData() or "GLOBAL"
        if self.sub_combo.isEnabled() and self.sub_combo.currentData():
            return self.sub_combo.currentData()
        return cid

    # ---------- 来源选择 ----------
    def _open_temp_id(self):
        # 临时识别已升级为主窗口侧栏独立页(工具组, 2026-12-15): 按钮
        # 改为跳页(批量识别在那边); win没有switch_to(个别测试桩)时回落
        # 开旧的单张对话框(temp_id_dialog保留可用)。
        sw = getattr(self.win, "switch_to", None)
        if callable(sw):
            sw("tempid")
            return
        from .temp_id_dialog import TempIdDialog
        from .window_registry import get_window_registry
        reg = get_window_registry()

        def _factory():
            return TempIdDialog(self.lib, self.win, parent=self.win)
        dlg = reg.open("temp_id_dialog", _factory, owner=self.win,
                       category="A")
        self._tempid = dlg
        try:
            dlg.destroyed.connect(
                lambda *_: setattr(self, "_tempid", None))
        except Exception:
            pass

    def _pick_files(self):
        exts = " ".join(f"*{e}" for e in
                        [".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp", ".tif"])
        files, _ = QFileDialog.getOpenFileNames(
            self, t("选择图片", "Select photos"), self.lib.get_setting("last_import_dir", ""),
            t(f"图片文件 ({exts})", f"Image files ({exts})"))
        if files:
            self._set_sources([Path(f) for f in files])

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(
            self, t("选择文件夹", "Select folder"), self.lib.get_setting("last_import_dir", ""))
        if d:
            self._set_sources([Path(d)], folder=True)

    def _set_sources(self, paths: list[Path], folder: bool = False):
        self.lib.set_setting("last_import_dir", str(paths[0].parent if not folder else paths[0]))
        self.files = scan_sources(paths, self.recursive.isChecked())
        n = len(self.files)
        folder_txt = t(f"文件夹 {paths[0].name}", f"Folder {paths[0].name}") + (t("（含子文件夹）", " (with subfolders)") if folder else "")
        msg = (
            f"{folder_txt if folder else t(f'{len(paths)} 个文件', f'{len(paths)} files')}"
            + t(f" · 扫描到 {n} 张照片，预览在后台生成，可直接开始导入",
                f" · {n} photos found, previews build in the background — you can start importing now"))
        errs = list(getattr(self.files, "errors", []) or [])
        if errs:
            first = errs[0]
            detail = "; ".join("%s: %s" % (e.get("path"), e.get("error"))
                               for e in errs[:6])
            msg += t(f" · 扫描不完整：{len(errs)} 个路径/目录无法读取（{first.get('path')}）",
                     f" · Scan incomplete: {len(errs)} path(s)/folder(s) unreadable ({first.get('path')})")
            try:
                self.src_label.setToolTip(detail)
            except Exception:
                pass
            try:
                self.status.setText(t(
                    f"扫描不完整：{len(errs)} 个路径/目录无法读取，已找到 {n} 张可用照片",
                    f"Scan incomplete: {len(errs)} path(s)/folder(s) could not be read; {n} usable photo(s) found"))
            except Exception:
                pass
        self.src_label.setText(msg)
        # 预览只是可视化(hash/已导入角标), 导入流程不依赖它——
        # 立即放开按钮, 大文件夹不必等全量缩略图(用户实测等很久)
        self.go_btn.setEnabled(n > 0)
        self._start_preview()

    # ---------- 拖拽(WP-T T2): 文件/文件夹直接拖进导入页 ----------
    def dragEnterEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls()
                 if u.isLocalFile()]
        for p in paths:
            pp = Path(p)
            if pp.is_dir() or pp.suffix.lower() in IMPORT_EXTS:
                e.acceptProposedAction()
                return
        e.ignore()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls()
                 if u.isLocalFile()]
        e.acceptProposedAction()
        self.accept_dropped_paths(paths)

    def accept_dropped_paths(self, paths: list[str]):
        """拖拽入口(页面自身与主窗口整窗转发共用, WP-Q会把整窗拖拽转发到
        这里): 全是文件→与「选择图片文件…」相同的设源流程; 含文件夹→与
        「选择文件夹…」相同的流程(取第一个文件夹)。"""
        files = [p for p in paths if Path(p).is_file()]
        folders = [p for p in paths if Path(p).is_dir()]
        if folders:
            self._set_sources([Path(folders[0])], folder=True)
        elif files:
            self._set_sources([Path(f) for f in files])

    def _shutdown_blocks_tasks(self) -> bool:
        """正在退出或整窗重建时禁止新任务入队（V12 §3.9 / B2）。"""
        ctl = getattr(self.win, "_ctl", None)
        if ctl is not None:
            fn = getattr(ctl, "tasks_blocked", None)
            if callable(fn):
                try:
                    return bool(fn())
                except Exception:
                    pass
            fn = getattr(ctl, "is_shutting_down", None)
            if callable(fn):
                try:
                    if fn():
                        return True
                except Exception:
                    pass
            fn = getattr(ctl, "is_rebuilding", None)
            if callable(fn):
                try:
                    return bool(fn())
                except Exception:
                    pass
        return False

    def request_stop_background(self) -> list[str]:
        """请求停止导入页后台线程（统一退出流程调用/诊断用）。"""
        names = []
        stopped_one = False
        seen = set()
        for th in list(self._import_threads) + [self.import_thread]:
            if th is None or id(th) in seen:
                continue
            seen.add(id(th))
            try:
                running = th.isRunning()
            except Exception:
                running = False
            if running:
                try:
                    th.request_stop()
                except Exception:
                    try:
                        th.stop()
                    except Exception:
                        pass
                stopped_one = True
        if stopped_one:
            names.append("import")
        if self.preview_thread is not None and self.preview_thread.isRunning():
            self.preview_thread.stop()
            names.append("preview")
        return names

    def _start_preview(self):
        # 预览后台化(修bug: 大文件夹选完卡死几十秒): hash+缩略图全在子线程
        if self._shutdown_blocks_tasks():
            return
        if self.preview_thread and self.preview_thread.isRunning():
            self.preview_thread.stop()
            self.preview_thread.wait(2000)
        self._known_hashes = {}
        # 网格占位: 先放空位, item_ready逐个回填
        self._populate_grid()
        self.preview_thread = PreviewThread(self.lib, list(self.files))
        self.preview_thread.item_ready.connect(self._on_preview_item)
        self.preview_thread.scan_done.connect(self._on_preview_done)
        self.preview_thread.start()

    def _on_preview_item(self, f, fh, pm, imported):
        self._known_hashes[f] = fh
        if imported:
            self.existing.add(fh) if fh else None
        item = self.grid.itemAt(self.files.index(f)) if f in self.files else None
        w = item.widget() if item else None
        if w is None:
            return
        corner = t("已导入", "Imported") if imported else None
        w.pixmap = pm
        w.corner = corner
        w.setToolTip(t("已在照片库中，导入时将自动跳过",
                       "Already in the library; will be skipped during import") if imported else "")
        w.update()

    def _on_preview_done(self, total, dup):
        self.status.setText(t(f"{total} 张待导入", f"{total} photos to import") +
                            (t(f" · {dup} 张已在库中将跳过", f" · {dup} already in the library, will be skipped") if dup else ""))
        self.go_btn.setEnabled(bool(self.files))

    def _populate_grid(self):
        # 轻量占位网格: 重活(hash/查库/缩略图)在PreviewThread, 这里只铺位
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for i, f in enumerate(self.files):
            item = PhotoGridItem(None, label=f.name)
            self.grid.addWidget(item, i // GRID_COLS, i % GRID_COLS)
        for c in range(GRID_COLS):
            self.grid.setColumnStretch(c, 1)
        self.status.setText(t(f"{len(self.files)} 张待导入 · 预览生成中…",
                              f"{len(self.files)} photos to import · building previews…"))

    # ---------- 模式 ----------
    def _mode_changed(self, idx: int):
        # 复制和移动都需要目标文件夹(此前移动模式漏了)
        self.dest_row_widget.setVisible(idx >= 1)
        if idx >= 1:
            self.dest_edit.setPlaceholderText(
                t("选择目标文件夹…（按 拍摄年月/ 自动分目录）",
                  "Choose destination folder… (organized by year/month taken)"))

    def _pick_dest(self):
        d = QFileDialog.getExistingDirectory(self, t("选择复制目标文件夹", "Choose destination folder"))
        if d:
            self.dest_edit.setText(d)

    # ---------- 导入 ----------
    def _region_choice_text(self, region: str) -> str:
        """地区展示文案: 有地区且非GLOBAL用级联显示名, 否则「全球」。
        开始导入确认框与扫描导入弹窗共用。"""
        return regions.region_display(region) if region and region != "GLOBAL" \
            else t("全球（未指定地区）", "Global (no region set)")

    def _spot_choice_text(self) -> str:
        """鸟点下拉当前选择的展示文案: 开始导入确认框与扫描导入弹窗共用。"""
        spot_data = self.spot_combo.currentData()
        if spot_data == self.AUTO:
            return t("按GPS自动归点", "Auto by GPS")
        if isinstance(spot_data, int):
            info = self.lib.spot_info(spot_data)
            return info["name"] if info else str(spot_data)
        return t("不挂鸟点", "No spot")

    def _launch_import(self, files, mode: str, dest, region: str):
        """确认弹窗之后的统一启动链路(手动导入与扫描导入共用):
        ImportThread→_import_progress(逐张拉起识别)→_import_done(挂点询问)。"""
        if self._shutdown_blocks_tasks():
            self.status.setText(t("正在退出，无法开始新的导入",
                                  "Exiting — cannot start a new import"))
            return
        spot_data = self.spot_combo.currentData()
        self._last_spot_choice = spot_data
        spot_id = spot_data if isinstance(spot_data, int) else None
        auto_spot = spot_data == self.AUTO
        self.go_btn.setEnabled(False)
        # 取消导入(WP-T T1): 导入期间显示在开始按钮旁, 点了置停机标志
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setVisible(True)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.status.setText(t("导入中…", "Importing…"))
        # 并发导入: 保留每个活动线程引用(防 GC)且各自 done 携带 batch_id
        active = []
        for th in self._import_threads:
            if th is None:
                continue
            running = getattr(th, "isRunning", None)
            if callable(running):
                try:
                    if not running():
                        continue
                except Exception:
                    pass
            active.append(th)
        self._import_threads = active
        self.import_thread = ImportThread(self.lib, list(files), mode,
                                          Path(dest) if dest else None, region,
                                          spot_id=spot_id, auto_spot=auto_spot)
        self.import_thread.progress.connect(self._import_progress)
        self.import_thread.done.connect(self._import_done)
        self._import_threads.append(self.import_thread)
        self.import_thread.start()

    def _cancel_import(self):
        """「取消导入」(WP-T T1): 置停机标志, 当前照片处理完就停;
        已入库的保留。按钮停用防重复点。"""
        if self.import_thread is not None:
            self.import_thread.request_stop()
            self.cancel_btn.setEnabled(False)

    def _start_import(self):
        if self._shutdown_blocks_tasks():
            self.status.setText(t("正在退出，无法开始新的导入",
                                  "Exiting — cannot start a new import"))
            return
        # 段位→方式键走 MODE_SEG_KEYS(与记忆恢复共用同一张表, 不另写一份)
        mode = MODE_SEG_KEYS[self.mode_seg.currentIndex()]
        dest = None
        if mode in ("copy", "move"):
            dest = self.dest_edit.text().strip()
            if not dest:
                self.status.setText(
                    t(f"请先选择{'复制' if mode == 'copy' else '移动'}目标文件夹（点「选择…」）",
                      "Choose a destination folder first (click Browse…)"))
                return
        region = self.current_region()
        # 拍摄地区确认(2026-11-04用户: 地区太重要, 开始导入前确认一次;
        # 不对→返回修改地区再点开始导入)
        region_txt = self._region_choice_text(region)
        spot_txt = self._spot_choice_text()
        # mode是"ref"/"copy"/"move"字符串, 键必须同型(0.8.0-test2用户实测
        # "点击开始导入没有任何反应"=此处int键碰字符串值KeyError, 槽静默崩溃)
        mode_txt = {"ref": t("引用原位置", "Reference originals"),
                    "copy": t("复制到新位置", "Copy to new location"),
                    "move": t("移动到新位置", "Move to new location")}[mode]
        r = QMessageBox.question(
            self, t("确认拍摄地区", "Confirm shooting region"),
            t(f"拍摄地区：{region_txt}\n"
              f"鸟点：{spot_txt}\n"
              f"导入方式：{mode_txt}\n\n"
              "地区决定识别使用的物种名录与先验——确认无误再开始导入。"
              "\n（选错了？点 No 返回修改后再点「开始导入」）",
              f"Shooting region: {region_txt}\n"
              f"Spot: {spot_txt}\n"
              f"Import mode: {mode_txt}\n\n"
              "The region decides which species list and prior are used "
              "for ID — confirm before importing.\n"
              "(Wrong? Click No to go back and fix it.)"),
            QMessageBox.Yes | QMessageBox.No,
            defaultButton=QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        self.lib.set_setting("default_region", region)
        self._launch_import(self.files, mode, dest, region)

    def _import_progress(self, done, total, name):
        self.progress.setMaximum(max(total, 1))
        self.progress.setValue(done)
        # 状态栏双计数: 上报导入进度(并行识别时同屏显示 导入x/y·已识别N)
        tick = getattr(self.win, "_import_progress_tick", None)
        if tick is not None:
            tick(done, total)
        # 导入识别并行: 有照片入库即拉起识别(已在跑则跳过; worker的
        # 波次循环会自动拾取后续入库的照片——无需等全部导入完成)
        if self.win is not None and hasattr(self.win, "start_recognition"):
            self.win.start_recognition()

    def _import_done(self, stats: dict):
        self.progress.setVisible(False)
        self.cancel_btn.setVisible(False)   # 取消按钮只在导入期间显示(WP-T T1)
        if stats.get("cancelled"):
            # 可取消导入(WP-T T1): 停下时已入库的保留, 状态写明取消
            txt = t(f"已取消：已导入 {stats['added']} 张后停止",
                    f"Cancelled: stopped after importing {stats['added']} photo(s)")
        else:
            txt = (t(f"导入完成：新增 {stats['added']}，跳过重复 {stats['skipped_dup']}",
                     f"Import complete: {stats['added']} added, {stats['skipped_dup']} duplicates skipped")
                   + (t(f"，失败 {stats['failed']}", f", {stats['failed']} failed") if stats['failed'] else ""))
        if stats.get("spots_created"):
            txt += t(f"，自动新建 {stats['spots_created']} 个鸟点",
                     f", auto-created {stats['spots_created']} spot(s)")
        fails = stats.get("failures") or []
        warns = stats.get("warnings") or []
        raw_skips = stats.get("pure_raw_skipped") or []
        if fails:
            txt += t(f"，未入库失败 {len(fails)}", f", {len(fails)} failed")
        if warns:
            txt += t(f"，已入库后处理警告 {len(warns)}",
                     f", {len(warns)} post-import warning(s)")
        if raw_skips:
            txt += t(f"，纯RAW未入库 {len(raw_skips)}",
                     f", {len(raw_skips)} pure RAW skipped")
        sc = stats.get("sidecar") or {}
        sc_failed = list(sc.get("failed") or [])
        sc_partial = list(sc.get("partial") or [])
        if sc_failed:
            txt += t(f"，Sidecar 回填失败 {len(sc_failed)}",
                     f", {len(sc_failed)} Sidecar restore failure(s)")
            unsupported_n = sum(
                1 for it in sc_failed
                if _is_unsupported_sidecar_issue(it))
            if unsupported_n:
                txt += t(f"（其中不支持版本 {unsupported_n}）",
                         f" ({unsupported_n} unsupported version)")
        if sc_partial:
            txt += t(f"，Sidecar 部分回填 {len(sc_partial)}",
                     f", {len(sc_partial)} Sidecar partial restore(s)")
        self.status.setText(txt)
        self._last_sidecar_issues = {"failed": sc_failed, "partial": sc_partial}
        btn = getattr(self, "sidecar_btn", None)
        if btn is not None:
            btn.setVisible(bool(sc_failed or sc_partial))
            if sc_failed or sc_partial:
                btn.setToolTip(t(
                    "查看 Sidecar 回填失败/部分回填的照片、未识别鸟种代码与原因",
                    "View photos with failed/partial Sidecar restore, "
                    "unrecognized species codes and reasons"))
        self._last_import_stats = dict(stats)
        self.files = []
        # 用户导入过后清掉常用目录新照片提示(WP-T T3, 角标/首页数字一并清)
        ctl = getattr(self.win, "_ctl", None)
        if ctl is not None and hasattr(ctl, "clear_new_in_roots"):
            ctl.clear_new_in_roots()
        # WP-T T4 导入小结: 本次有新入库才登记待小结批次
        # (全为重复跳过时 new_ids 为空, 不登记也就不弹)
        new_ids = stats.get("new_ids") or []
        if new_ids and stats.get("batch_id") is not None:
            self._register_pending_batch(stats["batch_id"], new_ids, stats)

        # 导入后批量挂鸟点: 选了"不挂"或"自动但没有任何GPS可归组"时询问
        added_ids = [r["id"] for r in self.lib.conn.execute(
            "SELECT id FROM photos WHERE batch_id=? ORDER BY id",
            (stats["batch_id"],))]
        choice = getattr(self, "_last_spot_choice", None)
        note = ""
        if choice == self.NONE:
            note = t("这批照片还没有鸟点。国内相机大多没有GPS，\n"
                     "如果是同一个地方拍的，在这里一次挂好最省事。",
                     "These photos have no spot yet. Most cameras in China have no GPS.\n"
                     "If they were all taken at the same place, assign a spot to the whole batch here.")
        elif choice == self.AUTO and not stats.get("spots_created"):
            note = t("这批照片都没有GPS信息，无法自动归组。\n"
                     "如果是同一个地方拍的，在这里一次挂好最省事。",
                     "None of these photos have GPS data, so they can't be grouped automatically.\n"
                     "If they were all taken at the same place, assign a spot to the whole batch here.")
        # 识别立即启动(不等待挂点对话框——对话框模态阻塞期间识别也要跑,
        # 否则用户体感"识别完成0张/鸟种库空")
        self.win.library_changed.emit()
        self.win.start_recognition()

        if added_ids and note:
            from .spot_dialog import BatchSpotDialog
            dlg = BatchSpotDialog(self.lib, self.win, added_ids, note, self)
            dlg.exec()
            if dlg.applied:
                txt = self._spot_done_text(txt, dlg)
                self.status.setText(txt)
                self.win.library_changed.emit()

    def _sidecar_details_text(self, stats=None) -> str:
        """R2: Sidecar 完全失败/部分回填的逐条说明（含未识别代码及原因）。"""
        if stats is None:
            issues = getattr(self, "_last_sidecar_issues", None)
            if issues is None:
                st = getattr(self, "_last_import_stats", None) or {}
                sc = st.get("sidecar") or {}
                issues = {"failed": sc.get("failed") or [],
                          "partial": sc.get("partial") or []}
            failed = list(issues.get("failed") or [])
            partial = list(issues.get("partial") or [])
        else:
            sc = (stats or {}).get("sidecar") or {}
            failed = list(sc.get("failed") or [])
            partial = list(sc.get("partial") or [])
        lines = []

        def _who(it):
            pid = it.get("photo_id")
            fh = str(it.get("file_hash") or "")
            tag = f"#{pid}" if pid is not None else "#?"
            if fh:
                tag += f" ({fh[:8]})"
            return tag

        for it in failed:
            who = _who(it)
            err = str(it.get("error") or it.get("reason") or "")
            codes = ", ".join(str(c) for c in
                              (it.get("unrecognized_codes") or []))
            diag = str(it.get("diagnostic") or "")
            if _is_unsupported_sidecar_issue(it):
                lines.append(t(
                    f"照片 {who}：Sidecar 不支持版本 — {err}",
                    f"Photo {who}: unsupported Sidecar version — {err}"))
            elif codes:
                reason = diag or err
                lines.append(t(
                    f"照片 {who}：Sidecar 回填失败 — 未识别鸟种代码：{codes}；原因：{reason}",
                    f"Photo {who}: Sidecar restore failed — unrecognized "
                    f"species codes: {codes}; reason: {reason}"))
            else:
                lines.append(t(
                    f"照片 {who}：Sidecar 回填失败 — {err}",
                    f"Photo {who}: Sidecar restore failed — {err}"))
        unrec_default = t("部分记录未被当前物种库识别",
                          "some records are not recognized by the current "
                          "species database")
        for it in partial:
            who = _who(it)
            codes = ", ".join(str(c) for c in
                              (it.get("unrecognized_codes") or [])) or "(none)"
            skipped = int(it.get("records_skipped") or 0)
            reason = str(it.get("diagnostic") or "") or unrec_default
            lines.append(t(
                f"照片 {who}：Sidecar 部分回填（跳过 {skipped} 条）— "
                f"未识别鸟种代码：{codes}；原因：{reason}",
                f"Photo {who}: Sidecar partially restored ({skipped} skipped) "
                f"— unrecognized species codes: {codes}; reason: {reason}"))
        if not lines:
            return t("没有 Sidecar 回填问题。",
                     "No Sidecar restore issues.")
        return "\n".join(lines)

    def _show_sidecar_details(self):
        QMessageBox.information(
            self,
            t("Sidecar 回填详情", "Sidecar restore details"),
            self._sidecar_details_text())

    def _spot_done_text(self, txt: str, dlg) -> str:
        """挂点对话框关闭后的状态文案(分段挂载起一段可挂多个鸟点):
        1个鸟点→报名字; 多个→分段; 整批解除→取消挂载。不再出现「None」。"""
        spots = list(getattr(dlg, "applied_spots", None) or [])
        name = getattr(dlg, "spot_name", None)
        if len(spots) > 1:
            txt += t(f"，已分段挂到 {len(spots)} 个鸟点",
                     f", assigned to {len(spots)} spots in segments")
        elif name:
            txt += t(f"，已挂到「{name}」", f", assigned to “{name}”")
        else:
            txt += t("，已取消挂载", ", unmounted")
        return txt

    # ---------- 导入小结(WP-T T4) ----------
    def _on_recognition_finished(self, *_args):
        """识别收尾: 所有待小结批次标记识别完成, 再尝试弹小结。"""
        for rec in self._pending_batches.values():
            rec["recognition_done"] = True
        self._maybe_show_summary()

    def _on_auto_rating_finished(self, batch_id, res=None, *_args):
        """自动评星写回完成(带完整结果) → 记录到对应批次并继续小结流程。"""
        if batch_id is None:
            return
        try:
            bid = int(batch_id)
        except (TypeError, ValueError):
            return
        rec = self._pending_batches.get(bid)
        if rec is not None:
            rec["auto_rating_done"] = True
            rec["auto_rating_result"] = (dict(res)
                                         if isinstance(res, dict) else None)
        elif getattr(self, "_pending_legacy_ids", None) is not None and \
                self._pending_current_batch == bid:
            rec = self._register_pending_batch(
                bid, list(self._pending_legacy_ids), None)
            self._pending_legacy_ids = None
            rec["auto_rating_done"] = True
            rec["auto_rating_result"] = (dict(res)
                                         if isinstance(res, dict) else None)
        QTimer.singleShot(0, self._maybe_show_summary)

    def _auto_rating_waiting_for(self, bid: int) -> bool:
        ctl = getattr(self.win, "_ctl", None)
        if ctl is None:
            return False
        for fname in ("is_auto_rating_pending_for",
                      "is_auto_rating_running_for"):
            fn = getattr(ctl, fname, None)
            if callable(fn):
                try:
                    if fn(bid):
                        return True
                except Exception:
                    pass
        return False

    def _maybe_show_summary(self, *_args):
        """识别收尾/自动评星写回: 对按 batch_id 管理的待小结批次逐批弹
        ImportSummaryDialog(每批只弹一次); 挂点询问等模态还开着时稍后
        重试不叠弹; 该批自动评星尚未写回时等 auto_rating_finished。"""
        if not self._pending_batches:
            return
        chosen_bid = None
        for bid, rec in list(self._pending_batches.items()):
            if not rec.get("recognition_done"):
                continue
            if not rec.get("auto_rating_done") and                     self._auto_rating_waiting_for(bid):
                continue
            chosen_bid = bid
            break
        if chosen_bid is None:
            return
        from PySide6.QtWidgets import QApplication
        if QApplication.activeModalWidget() is not None:
            QTimer.singleShot(400, self._maybe_show_summary)
            return
        rec = self._pending_batches.pop(chosen_bid, None)
        if rec is None:
            return
        if self._pending_current_batch == chosen_bid:
            self._pending_current_batch = (
                next(reversed(self._pending_batches))
                if self._pending_batches else None)
        self._pending_legacy_ids = None
        batch_id = chosen_bid
        new_ids = list(rec.get("new_ids") or [])
        stats = rec.get("stats")
        rating_result = rec.get("auto_rating_result")
        # 勾了「导入识别完成后直接进入过片」: 不弹小结, 直接对本批过片
        if self.lib.get_setting("auto_cull_after_import", "0") == "1":
            ids = list(new_ids) or [r["id"] for r in self.lib.conn.execute(
                "SELECT id FROM photos WHERE batch_id=? ORDER BY id",
                (batch_id,)).fetchall()]
            if ids:
                self._open_cull_ids(ids)
                if self._pending_batches:
                    QTimer.singleShot(0, self._maybe_show_summary)
                return
        from .import_summary import ImportSummaryDialog
        dlg = ImportSummaryDialog(self.lib, batch_id, new_ids,
                                  win=self.win, parent=self.win,
                                  stats=stats, rating_result=rating_result)
        dlg.exec()
        if self._pending_batches:
            QTimer.singleShot(0, self._maybe_show_summary)
