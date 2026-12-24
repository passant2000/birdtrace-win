# -*- coding: utf-8 -*-
"""导出向导(0.8-④): 范围(日期/鸟种/鸟点/评分) → 复制到新位置 | 原地重命名。

用户定案: "导出本质=复制+重命名, 给个只改名不导出的选项"。
  · 复制: 目录层级(时间→鸟种/鸟种→时间/平铺) + 文件名(原名/日期_鸟种_序号),
    树形实时预览; 原图绝不动。
  · 原地重命名: 只改名不复制不移动; 库 path 按 file_hash 同步(先改文件后改库,
    失败的文件不动库记录); 显式确认框列新旧对照; RAW+JPG 同名对成对改名。
两种模式都: 重名安全编号绝不覆盖; 原图离线的跳过并列在结果里。
与 .birdtrace.json 兼容(按 hash 键), 改名后新旧目录的 sidecar 由 flush 更新。
"""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QDate, QEventLoop, Qt, QThread, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QProgressBar, QPushButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import theme
from ..core import exporter, prefs
from ..i18n import t, sname
from ..theme.widgets import (SegmentedControl, ThemedDateEdit,
                             ToggleSwitch, make_card)


class _ExportWorker(QThread):
    """导出执行线程(P3): copy 按 200 批执行；rename 以完整计划为协调单位执行。

    cancel() 仅在文件操作阶段开始前允许取消重命名；copy 仍保留批间取消。
    执行抛异常也照常回 done(带错误文本)，界面线程照常收尾，绝不无声死亡。
    """

    tick = Signal(int)
    done = Signal(list, list, bool, str)   # (完整成功op列表, 失败/待恢复列表,
                                           #  是否取消, 错误文本)
    summary = Signal(dict)                 # 结构化结果（文件/DB/journal 分类计数）
    file_ops_started = Signal()            # rename 文件操作阶段开始（之后取消失效）

    def __init__(self, lib, ops: list[dict], action: str):
        super().__init__()
        self.lib = lib
        self.ops = ops
        self.action = action
        self._cancel = False
        self._file_phase_started = False
        self.result = {}

    def cancel(self):
        if self.action == "rename" and self._file_phase_started:
            return
        self._cancel = True

    def _emit_summary(self, summary: dict):
        self.result = dict(summary)
        self.summary.emit(self.result)

    def run(self):
        done_all: list[dict] = []
        failed: list[dict] = []
        BATCH = 200
        try:
            if self.action == "rename":
                if self._cancel:
                    self._emit_summary({
                        "action": "rename", "total": len(self.ops),
                        "file_done": 0, "file_failed": 0,
                        "expected_db_updates": 0, "db_updated": 0,
                        "db_failed": 0, "journal_failed": 0,
                        "full_success": 0, "failed": 0,
                        "pending_recovery": 0, "ok": False,
                        "cancelled": True})
                    self.done.emit([], [], True, "")
                    return
                # 完整重命名计划一次协调执行；进入文件阶段后忽略普通取消
                self._file_phase_started = True
                self.file_ops_started.emit()
                res = exporter.execute_plan(self.ops, action="rename",
                                            lib=self.lib)
                file_done = list(res.get("done", []))
                file_failed = list(res.get("failed", []))
                det = exporter.apply_rename_to_db_detailed(
                    self.lib, file_done, journal_mode=True)
                done_all = list(det.get("done", []))
                failed = file_failed + list(det.get("failed", []))
                self.tick.emit(len(self.ops))
                summary = {
                    "action": "rename", "total": len(self.ops),
                    "file_done": len(file_done),
                    "file_failed": len(file_failed),
                    "expected_db_updates": int(det.get("expected_db_updates", 0)),
                    "db_updated": int(det.get("db_updated", 0)),
                    "db_failed": sum(1 for f in failed
                                     if f.get("stage") == "db"),
                    "journal_failed": sum(1 for f in failed
                                          if f.get("stage") in ("journal", "context")),
                    "full_success": len(done_all),
                    "failed": len(failed),
                    "pending_recovery": sum(1 for f in failed
                                            if f.get("needs_recovery")),
                    "ok": bool(det.get("ok")) and not failed,
                    "cancelled": False,
                }
                self._emit_summary(summary)
                self.done.emit(done_all, failed, False, "")
                return
            for i in range(0, len(self.ops), BATCH):
                if self._cancel:
                    self._emit_summary({
                        "action": "copy", "total": len(self.ops),
                        "full_success": len(done_all), "failed": len(failed),
                        "ok": False, "cancelled": True})
                    self.done.emit(done_all, failed, True, "")
                    return
                chunk = self.ops[i:i + BATCH]
                res = exporter.execute_plan(chunk, action=self.action,
                                            lib=self.lib)
                done_all += res["done"]
                failed += res["failed"]
                self.tick.emit(min(i + BATCH, len(self.ops)))
            self._emit_summary({
                "action": "copy", "total": len(self.ops),
                "full_success": len(done_all), "failed": len(failed),
                "ok": not failed, "cancelled": False})
            self.done.emit(done_all, failed, False, "")
        except Exception as e:
            self._emit_summary({
                "action": self.action, "total": len(self.ops),
                "full_success": len(done_all), "failed": len(failed),
                "ok": False, "cancelled": False, "error": str(e)})
            # 出错收尾: 已完成的保留, 报告错误文本给界面收尾
            self.done.emit(done_all, failed, False, str(e))
        finally:
            try:
                self.lib.close_thread_conn()
            except Exception:
                pass


class ExportDialog(QDialog):
    PREVIEW_MAX = 300          # 预览树最多行数(防卡)

    def __init__(self, lib, win, preset_collection: int | None = None,
                 preset_photo_ids: list[int] | None = None):
        super().__init__(win)
        self.lib = lib
        self.win = win
        self._plan: dict | None = None
        self._mode = "copy"
        self._worker: _ExportWorker | None = None
        self._close_after = False    # 导出中点关闭: 先取消, 收尾后再关
        self._export_total = 0
        self._last_plan: dict | None = None
        self._last_export_summary: dict | None = None
        self._last_export_result: dict | None = None
        # P2-12: 过片小结「导出…」传入的保留照片集合——打开即限定为该批,
        # 不再默认全库; None=不限定(常规入口保持原行为)。
        self._preset_ids: set[int] | None = None
        if preset_photo_ids is not None:
            ids: set[int] = set()
            for raw in (preset_photo_ids or []):
                try:
                    ids.add(int(raw))
                except (TypeError, ValueError):
                    continue
            self._preset_ids = ids
        self.setWindowTitle(t("导出照片", "Export photos"))
        self.setModal(True)
        self.resize(860, 760)
        self._build_ui()
        # 作品集预选(UI重设计c4): 作品集页「导出本集…」直达
        if preset_collection is not None:
            idx = self.col_combo.findData(preset_collection)
            if idx >= 0:
                self.col_combo.setCurrentIndex(idx)
        if self._preset_ids is not None:
            n = len(self._preset_ids)
            self.preset_lab.setText(t(
                f"已限定为本次过片保留的 {n} 张照片（仅此批）",
                f"Limited to the {n} kept photo(s) from this culling "
                "session (this batch only)"))
            self.preset_lab.setVisible(True)
        self._update_preview()

    # ---------- UI ----------
    def _build_ui(self):
        m = prefs.recall(self.lib, "export")   # WP-P: 上次的选项
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        # 范围
        range_card, rc = make_card(t("范围", "Range"))
        qrow = QHBoxLayout()
        qrow.addWidget(QLabel(t("快捷", "Quick")))
        self.quick_seg = SegmentedControl(
            [t("今天", "Today"), t("近7天", "Last 7d"), t("本月", "This month"),
             t("今年", "This year"), t("全部", "All")])
        self.quick_seg.changed.connect(self._apply_quick)
        qrow.addWidget(self.quick_seg, 1)
        rc.addLayout(qrow)
        drow = QHBoxLayout()
        drow.addWidget(QLabel(t("日期从", "From")))
        # 日期控件=ThemedDateEdit(弹层年份/月份下拉一点直达, 主题配色;
        # 原日期旁的"年份…"下拉与控件年份重复且看着没功能, 已移除)
        self.from_date = ThemedDateEdit(QDate(2000, 1, 1))
        self.from_date.setSpecialValueText(" ")     # 空=不限
        self.from_date.setMinimumDate(QDate(2000, 1, 1))
        drow.addWidget(self.from_date)
        drow.addSpacing(10)
        drow.addWidget(QLabel(t("到", "to")))
        self.to_date = ThemedDateEdit(QDate.currentDate())
        drow.addWidget(self.to_date)
        drow.addStretch(1)
        rc.addLayout(drow)

        srow = QHBoxLayout()
        srow.addWidget(QLabel(t("鸟种", "Species")))
        self.species_lab = QLabel(t("全部", "All"))
        self.species_lab.setStyleSheet(
            f"font-weight:600;color:{theme.LABEL};background:transparent;")
        self._species_code = None
        b_sp = QPushButton(t("选择…", "Choose…"))
        b_sp.setCursor(Qt.PointingHandCursor)
        b_sp.clicked.connect(self._pick_species)
        b_spc = QPushButton(t("清除", "Clear"))
        b_spc.setCursor(Qt.PointingHandCursor)
        b_spc.clicked.connect(self._clear_species)
        srow.addWidget(self.species_lab, 1)
        srow.addWidget(b_sp)
        srow.addWidget(b_spc)
        rc.addLayout(srow)

        prow = QHBoxLayout()
        prow.addWidget(QLabel(t("鸟点", "Spot")))
        self.spot_combo = QComboBox()
        self.spot_combo.addItem(t("全部鸟点", "All spots"), None)
        for sp in self.lib.spots_overview():
            self.spot_combo.addItem(sp["name"], sp["id"])
        prow.addWidget(self.spot_combo, 1)
        rated_row = QHBoxLayout()
        rated_row.addWidget(QLabel(t("仅带星级的照片", "Rated photos only")))
        self.rated_toggle = ToggleSwitch(bool(m.get("rated", False)))
        rated_row.addStretch(1)
        rated_row.addWidget(self.rated_toggle)
        prow.addLayout(rated_row)
        # 选片筛选(1.0冲刺⑨): 默认排除拒绝片(通用诉求), 可改为仅保留等
        pickrow = QHBoxLayout()
        pickrow.addWidget(QLabel(t("选片", "Pick")))
        self.pick_combo = QComboBox()
        self.pick_combo.addItem(t("排除拒绝片", "Exclude rejected"), "!reject")
        self.pick_combo.addItem(t("全部", "All"), None)
        self.pick_combo.addItem(t("仅保留", "Keep only"), "keep")
        self.pick_combo.addItem(t("仅待定", "Pending only"), "pending")
        self.pick_combo.addItem(t("仅拒绝", "Rejected only"), "reject")
        self.pick_combo.setCurrentIndex(prefs.clamp_idx(m.get("pick"), 0, 5))
        self.pick_combo.setCursor(Qt.PointingHandCursor)
        pickrow.addWidget(self.pick_combo, 1)
        rc.addLayout(pickrow)
        # 作品集范围(UI重设计c4, 方案⑮"导出向导按作品集选范围"):
        # 只读筛选, 与鸟种/鸟点等叠加; 可由作品集页「导出本集…」预选
        colrow = QHBoxLayout()
        colrow.addWidget(QLabel(t("作品集", "Collection")))
        self.col_combo = QComboBox()
        self.col_combo.addItem(t("全部作品集", "All collections"), None)
        for c in self.lib.collections_list():
            self.col_combo.addItem(c["name"], c["id"])
        self.col_combo.setCursor(Qt.PointingHandCursor)
        colrow.addWidget(self.col_combo, 1)
        rc.addLayout(colrow)
        rc.addLayout(prow)
        self.range_hint = QLabel()
        self.range_hint.setObjectName("Hint")
        rc.addWidget(self.range_hint)
        self.preset_lab = QLabel("")
        self.preset_lab.setObjectName("Hint")
        self.preset_lab.setWordWrap(True)
        self.preset_lab.setVisible(False)
        rc.addWidget(self.preset_lab)
        lay.addWidget(range_card)

        # 模式
        mode_card, mc = make_card(t("方式", "Mode"))
        self.mode_seg = SegmentedControl([t("复制到新位置", "Copy to folder"),
                                          t("原地重命名（不复制）",
                                            "Rename in place (no copy)")],
                                         current=prefs.clamp_idx(
                                             m.get("mode"), 0, 2))
        self.mode_seg.changed.connect(self._on_mode)
        mc.addWidget(self.mode_seg)
        self.copy_box = QWidget()
        cb = QVBoxLayout(self.copy_box)
        cb.setContentsMargins(0, 6, 0, 0)
        cb.setSpacing(8)
        drow2 = QHBoxLayout()
        drow2.addWidget(QLabel(t("导出到", "Export to")))
        # WP-P: 起始=上次导出目录, 没有才用默认
        self.dir_edit = QLineEdit(str(prefs.last_dir(
            self.lib, "export_dir",
            Path.home() / "Pictures" / t("鸟迹导出", "BirdTrace Export"))))
        drow2.addWidget(self.dir_edit, 1)
        b_dir = QPushButton(t("浏览…", "Browse…"))
        b_dir.setCursor(Qt.PointingHandCursor)
        b_dir.clicked.connect(self._browse_dir)
        drow2.addWidget(b_dir)
        cb.addLayout(drow2)
        hrow = QHBoxLayout()
        hrow.addWidget(QLabel(t("目录层级", "Folder layout")))
        self.hier_seg = SegmentedControl([t("时间→鸟种", "Time→Species"),
                                          t("鸟种→时间", "Species→Time"),
                                          t("平铺", "Flat")],
                                         current=prefs.clamp_idx(
                                             m.get("hier"), 0, 3))
        hrow.addWidget(self.hier_seg, 1)
        cb.addLayout(hrow)
        mc.addWidget(self.copy_box)
        # 文件名模板: CameraRaw式下拉组合(2026-11-04用户)
        # 每段∈ 无/原文件名/日期/鸟名/序号/鸟点, 用"_"连接;
        # 默认 日期+鸟名+序号 (=原"日期_鸟种_序号")
        self._SEG_ITEMS = [t("（无）", "(none)"), t("原文件名", "Filename"),
                           t("识别把握", "Confidence"),
                           t("日期", "Date"), t("鸟名", "Species"),
                           t("序号", "No."), t("鸟点", "Spot")]
        self._SEG_KEYS = [None, "filename", "confidence", "date", "name", "seq",
                          "spot"]
        tpl_row = QHBoxLayout()
        tpl_row.addWidget(QLabel(t("文件名", "File names")))
        self.tpl_combos = []
        for _i in range(4):
            combo = QComboBox()
            for it in self._SEG_ITEMS:
                combo.addItem(it)
            combo.setMaximumWidth(110)
            combo.activated.connect(lambda _ix: self._update_preview())
            tpl_row.addWidget(combo)
            self.tpl_combos.append(combo)
        self.tpl_combos[0].setCurrentIndex(self._SEG_ITEMS.index(t("日期", "Date")))
        self.tpl_combos[1].setCurrentIndex(self._SEG_ITEMS.index(t("鸟名", "Species")))
        self.tpl_combos[2].setCurrentIndex(self._SEG_ITEMS.index(t("序号", "No.")))
        # WP-P: 上次的文件名模板(四段索引)
        tpl_m = m.get("tpl")
        if isinstance(tpl_m, list) and len(tpl_m) == 4:
            for c, idx in zip(self.tpl_combos, tpl_m):
                c.setCurrentIndex(prefs.clamp_idx(idx, 0, len(self._SEG_ITEMS)))
        tpl_row.addStretch(1)
        mc.addLayout(tpl_row)
        self.warn_lab = QLabel()
        self.warn_lab.setWordWrap(True)
        self.warn_lab.setStyleSheet(
            f"font-size:12px;color:{theme.ORANGE};background:transparent;")
        mc.addWidget(self.warn_lab)
        lay.addWidget(mode_card)

        # 预览
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([t("预览（原 → 新）", "Preview (old → new)"),
                                   ""])
        self.tree.setColumnWidth(0, 360)
        # 目标路径列吃掉剩余宽度; 路径过长时中间省略(两头都看得见)——
        # 原来首列固定480、次列超出对话框右缘被硬裁
        self.tree.header().setStretchLastSection(True)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.tree.setRootIsDecorated(True)
        lay.addWidget(self.tree, 1)

        # 底部
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        prog_row = QHBoxLayout()
        prog_row.addWidget(self.progress, 1)
        # P3: 进度条旁的取消(导出进行中可见; 已复制的文件保留)
        self.cancel_btn = QPushButton(t("取消", "Cancel"))
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.clicked.connect(self._cancel_export)
        self.cancel_btn.setVisible(False)
        prog_row.addWidget(self.cancel_btn)
        lay.addLayout(prog_row)
        row = QHBoxLayout()
        self.hint = QLabel()
        self.hint.setObjectName("Hint")
        self.hint.setWordWrap(True)
        row.addWidget(self.hint, 1)
        self.go_btn = QPushButton(t("开始导出", "Start export"))
        self.go_btn.setObjectName("Primary")
        self.go_btn.setCursor(Qt.PointingHandCursor)
        self.go_btn.clicked.connect(self._run)
        row.addWidget(self.go_btn)
        close = QPushButton(t("关闭", "Close"))
        close.setCursor(Qt.PointingHandCursor)
        close.clicked.connect(self.reject)
        row.addWidget(close)
        lay.addLayout(row)

        # 信号
        self.from_date.dateChanged.connect(lambda _q: self._update_preview())
        self.to_date.dateChanged.connect(lambda _q: self._update_preview())
        self.spot_combo.currentIndexChanged.connect(lambda _i: self._update_preview())
        self.hier_seg.changed.connect(lambda _i: self._update_preview())
        self.rated_toggle.toggled.connect(lambda _v: self._update_preview())
        self.pick_combo.currentIndexChanged.connect(
            lambda _v: self._update_preview())
        # WP-P: 记忆值的可见性同步(重命名模式藏复制区; 放在本方法末尾,
        # warn_lab/tree 都已就位——_on_mode 内部会刷预览)
        self._on_mode(self.mode_seg.currentIndex())

    def _apply_quick(self, idx: int):
        # 快捷范围: 今天/近7天/本月/今年/全部(2000-01-01=不限)
        today = QDate.currentDate()
        spans = {
            0: (today, today),
            1: (today.addDays(-6), today),
            2: (QDate(today.year(), today.month(), 1), today),
            3: (QDate(today.year(), 1, 1), today),
            4: (QDate(2000, 1, 1), today),
        }
        d1, d2 = spans.get(idx, (today, today))
        self.from_date.setDate(d1)
        self.to_date.setDate(d2)

    def _pick_species(self):
        from .species_pick import SpeciesPickDialog
        dlg = SpeciesPickDialog(self.lib, t("选择鸟种", "Choose species"), self)
        if dlg.exec() and dlg.selected_code:
            self._species_code = dlg.selected_code
            info = self.lib.species_info(self._species_code)
            self.species_lab.setText(
                sname(info["cn"], info["en"]) if info else self._species_code)
            self._update_preview()

    def _clear_species(self):
        self._species_code = None
        self.species_lab.setText(t("全部", "All"))
        self._update_preview()

    def _browse_dir(self):
        d = QFileDialog.getExistingDirectory(self, t("选择导出文件夹",
                                                     "Choose export folder"),
                                             self.dir_edit.text())
        if d:
            self.dir_edit.setText(d)
            prefs.set_last_dir(self.lib, "export_dir", d)

    def _on_mode(self, idx: int):
        self._mode = "copy" if idx == 0 else "rename"
        self.copy_box.setVisible(self._mode == "copy")
        self.warn_lab.setText(
            "" if self._mode == "copy" else t(
                "⚠️ 原地重命名会直接修改硬盘上的文件名（不复制不移动），"
                "鸟迹里的记录、缩略图、统计会自动跟着新名字走。同名 RAW+JPG "
                "会成对改名。此操作不可一键撤销。",
                "⚠️ Rename in place changes file names on disk directly "
                "(no copy, no move). Records, thumbnails and stats follow "
                "automatically. RAW+JPG same-name pairs are renamed together. "
                "This cannot be undone with one click."))
        self._update_preview()

    def _range_rows(self) -> list[dict]:
        d1 = None if self.from_date.date() == self.from_date.minimumDate() \
            else self.from_date.date().toString("yyyy-MM-dd")
        d2 = self.to_date.date().toString("yyyy-MM-dd")
        spot_id = self._spot_id()
        rows = exporter.select_range(
            self.lib, d1, d2, self._species_code, spot_id,
            rated_only=self.rated_toggle.isChecked(),
            pick_filter=self.pick_combo.currentData(),
            collection_id=self.col_combo.currentData())
        if self._preset_ids is not None:
            # P2-12: 只保留过片小结本次保留的那批照片(与其它筛选叠加)
            rows = [r for r in rows
                    if int(r.get("photo_id") or 0) in self._preset_ids]
        return rows

    def _template(self):
        # 下拉组合 → 段列表(跳过无); 全空=None(原文件名)
        out = [self._SEG_KEYS[c.currentIndex()] for c in self.tpl_combos]
        out = [k for k in out if k]
        return out or None

    def _plan_now(self) -> dict:
        rows = self._range_rows()
        tpl = self._template()
        if self._mode == "copy":
            return exporter.plan_ops(
                rows, Path(self.dir_edit.text().strip()),
                hierarchy=("flat" if self.hier_seg.currentIndex() == 2 else
                           "species_time" if self.hier_seg.currentIndex() == 1
                           else "time_species"),
                naming="date_name" if tpl == ["date", "name", "seq"]
                else "original", template=tpl)
        return exporter.plan_ops(rows, None,
                                 naming="date_name"
                                 if tpl == ["date", "name", "seq"]
                                 else "original", template=tpl)

    def _update_preview(self):
        rows = self._range_rows()
        self.range_hint.setText(t(
            f"范围内 {len(rows)} 张照片（{len({r['eff_code'] for r in rows})} 种）",
            f"{len(rows)} photos in range "
            f"({len({r['eff_code'] for r in rows})} species)"))
        self._plan = self._plan_now()
        self.tree.clear()
        root = self.tree.invisibleRootItem()
        n = 0
        for op in self._plan["ops"][:self.PREVIEW_MAX]:
            src, dst = op["src"], op["dst"]
            it = QTreeWidgetItem([f"{Path(src).name}", f"→  {dst}"])
            it.setToolTip(1, dst)
            root.addChild(it)
            n += 1
        skipped = self._plan["skipped_offline"]
        if skipped:
            it = QTreeWidgetItem([t(f"⚠ {len(skipped)} 张原图离线，跳过",
                                    f"⚠ {len(skipped)} offline, skipped"), ""])
            root.addChild(it)
        mode_txt = t("重命名", "rename") if self._mode == "rename" \
            else t("复制", "copy")
        self.go_btn.setEnabled(bool(self._plan["ops"]))
        self.hint.setText(t(
            f"将{mode_txt} {len(self._plan['ops'])} 个文件"
            f"（含同名成对文件）",
            f"Will {mode_txt} {len(self._plan['ops'])} files "
            "(including same-name pairs)"))

    # ---------- 执行 ----------
    def _spot_id(self) -> int | None:
        return self.spot_combo.currentData()

    def done(self, r):
        """关窗记住选项(WP-P); 导出进行中→先请求取消, 收尾后再关。"""
        if self._worker is not None and self._worker.isRunning():
            self._close_after = True
            self._worker.cancel()
            return
        prefs.remember(self.lib, "export", {
            "mode": self.mode_seg.currentIndex(),
            "hier": self.hier_seg.currentIndex(),
            "tpl": [c.currentIndex() for c in self.tpl_combos],
            "rated": self.rated_toggle.isChecked(),
            "pick": self.pick_combo.currentIndex()})
        super().done(r)

    def _cancel_export(self):
        if self._worker is not None:
            self._worker.cancel()

    def _on_export_summary(self, data: dict):
        self._last_export_summary = dict(data or {})

    def _on_file_ops_started(self):
        # 重命名文件操作阶段开始后不再响应普通取消，避免破坏两阶段操作
        if self._mode == "rename":
            self.cancel_btn.setEnabled(False)
            self.cancel_btn.setText(t("重命名执行中…", "Renaming…"))

    def _failed_lines(self, items: list[dict]) -> list[str]:
        lines = []
        for f in items[:8]:
            op = f.get("op") or {}
            src = op.get("src") or ""
            nm = Path(src).name if src else f"#{f.get('photo_id', '?')}"
            stage = f.get("stage") or "file"
            phase = f.get("phase") or ""
            reason = f.get("error") or ""
            tag = f"{stage}/{phase}" if phase else stage
            lines.append(f"  {nm} [{tag}]: {reason}")
        if len(items) > 8:
            lines.append(t(f"  …另有 {len(items) - 8} 个",
                           f"  ...and {len(items) - 8} more"))
        return lines

    def _on_export_done(self, done_all: list, failed: list, cancelled: bool,
                        err: str = ""):
        self._worker = None
        plan = self._last_plan or {}
        summary = dict(getattr(self, "_last_export_summary", None) or {})
        failed = list(failed or [])
        # B1: 使用带结构化报告的刷新并检查结果；失败时不清 dirty，提示必须
        # 区分「文件导出成功」与「Sidecar 同步失败（已保留待重试）」。
        sidecar_rep = {}
        sidecar_errors = []
        sidecar_ok = True
        try:
            flush_fn = getattr(self.lib, "flush_sidecars_detailed", None)
            if callable(flush_fn):
                sidecar_rep = dict(flush_fn() or {})
            else:
                self.lib.flush_sidecars()
                sidecar_rep = {"flushed": [], "remaining": [],
                               "errors": [], "dirty_left": 0}
            sidecar_errors = list(sidecar_rep.get("errors") or [])
            sidecar_remaining = list(sidecar_rep.get("remaining") or [])
            sidecar_ok = not sidecar_errors and not sidecar_remaining
        except Exception as exc:
            sidecar_ok = False
            sidecar_errors = [{"dir": "", "error": str(exc)}]
            sidecar_rep = {"flushed": [], "remaining": [],
                           "errors": sidecar_errors, "dirty_left": None}
        sidecar_failed = not sidecar_ok
        sidecar_bad_dirs = []
        for e in sidecar_rep.get("errors") or []:
            d = str(e.get("dir") or "")
            if d and d not in sidecar_bad_dirs:
                sidecar_bad_dirs.append(d)
        for d in sidecar_rep.get("remaining") or []:
            d = str(d)
            if d and d not in sidecar_bad_dirs:
                sidecar_bad_dirs.append(d)
        sidecar_fail_n = len(sidecar_bad_dirs) or len(sidecar_errors) \
            or (1 if sidecar_failed else 0)
        self.progress.setValue(self._export_total)
        self.progress.setVisible(False)
        self.cancel_btn.setVisible(False)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setText(t("取消", "Cancel"))
        self.go_btn.setEnabled(True)
        n = len(done_all)
        is_rename = self._mode == "rename"
        file_fail = [f for f in failed
                     if (f.get("stage") or "file") == "file"]
        db_fail = [f for f in failed if f.get("stage") == "db"]
        journal_fail = [f for f in failed
                        if f.get("stage") in ("journal", "context")]
        incomplete = bool(err or failed or (is_rename and not cancelled
                                            and not summary.get("ok", True)))
        if err:
            # P3 收尾兜底: 执行线程异常也照常恢复界面并说明(已完成的保留)
            title = t("导出失败", "Export failed")
            msg = t(f"导出时出错，已停止：{err}",
                    f"Something went wrong while exporting; stopped: {err}")
            if n:
                msg += "\n" + t(f"已完成 {n} 个文件，保留在\n"
                                f"{self.dir_edit.text().strip()}",
                                f"{n} files finished and kept in\n"
                                f"{self.dir_edit.text().strip()}")
        elif cancelled:
            # P3: 已完成的保留, 结果写完成数; 不做打开文件夹这类收尾
            title = t("导出", "Export")
            msg = t(f"已取消：完成 {n} / 共 {self._export_total}",
                    f"Cancelled: {n} of {self._export_total} done")
        elif is_rename and incomplete:
            title = t("重命名未完成", "Rename incomplete")
            file_ok = int(summary.get("file_done",
                                      n + len(db_fail) + len(journal_fail)))
            expected = int(summary.get("expected_db_updates", 0))
            db_ok = int(summary.get("db_updated", 0))
            msg = t(
                f"重命名结果：完整成功 {n} 个；文件改名成功 {file_ok} 个"
                f"（期望更新 DB {expected} 个，实际 {db_ok} 个）",
                f"Rename result: {n} fully successful; {file_ok} files renamed "
                f"(expected DB updates {expected}, actual {db_ok})")
            if file_fail:
                msg += "\n" + t(
                    f"文件操作失败 {len(file_fail)} 个：",
                    f"{len(file_fail)} file operation failure(s):")
                msg += "\n" + "\n".join(self._failed_lines(file_fail))
            if db_fail:
                msg += "\n" + t(
                    f"DB 待恢复 {len(db_fail)} 个（文件已改名，DB 未完整更新）：",
                    f"{len(db_fail)} DB pending recovery "
                    "(file renamed, DB update incomplete):")
                msg += "\n" + "\n".join(self._failed_lines(db_fail))
            if journal_fail:
                msg += "\n" + t(
                    f"日志待恢复 {len(journal_fail)} 个（DB/文件完成但日志未终态）：",
                    f"{len(journal_fail)} journal pending recovery "
                    "(DB/file done but journal not finalized):")
                msg += "\n" + "\n".join(self._failed_lines(journal_fail))
            other = [f for f in failed
                     if f not in file_fail and f not in db_fail
                     and f not in journal_fail]
            if other:
                msg += "\n" + t(f"其他待恢复 {len(other)} 个：",
                                f"{len(other)} other pending item(s):")
                msg += "\n" + "\n".join(self._failed_lines(other))
        else:
            title = t("导出", "Export")
            if not failed:
                msg = t(f"完成：{mode_txt(self._mode)} {n} 个文件",
                        f"Done: {n} files")
            else:
                msg = t(f"导出结果：完整成功 {n} 个；失败 {len(failed)} 个：",
                        f"Export result: {n} fully successful; "
                        f"{len(failed)} failed:")
        if failed and not (is_rename and incomplete) and not err:
            msg += "\n" + "\n".join(self._failed_lines(failed))
        if sidecar_failed:
            if not err and not cancelled and not (is_rename and incomplete) \
                    and not failed:
                title = t("导出完成（Sidecar 同步失败）",
                          "Export finished (Sidecar sync failed)")
                msg = t(
                    f"文件导出成功：{mode_txt(self._mode)} {n} 个文件\n"
                    f"Sidecar 同步失败（已保留待重试）：{sidecar_fail_n} 个目录",
                    f"Files exported successfully: {n} "
                    f"{mode_txt(self._mode)} file(s)\n"
                    f"Sidecar sync failed (kept for retry): "
                    f"{sidecar_fail_n} folder(s)")
            else:
                msg += "\n\n" + t(
                    f"文件导出结果如上；Sidecar 同步失败（已保留待重试）："
                    f"{sidecar_fail_n} 个目录",
                    f"File export result as above; Sidecar sync failed "
                    f"(kept for retry): {sidecar_fail_n} folder(s)")
            detail_lines = []
            for e in (sidecar_rep.get("errors") or [])[:8]:
                d = str(e.get("dir") or "")
                nm = Path(d).name if d else ""
                line = f"  {nm or d}: {e.get('error') or ''}".rstrip()
                detail_lines.append(line)
            if not detail_lines:
                for d in (sidecar_rep.get("remaining") or [])[:8]:
                    detail_lines.append(
                        f"  {Path(str(d)).name or str(d)}")
            if detail_lines:
                msg += "\n" + "\n".join(detail_lines)
        skipped = plan.get("skipped_offline")
        if skipped and not err:
            msg += "\n\n" + t(
                f"跳过 {len(skipped)} 张原图离线的照片（插回硬盘后再导出）",
                f"Skipped {len(skipped)} photos whose originals are offline "
                "(reconnect the drive and export again)")
        if err or incomplete or failed or sidecar_failed:
            QMessageBox.warning(self, title, msg)
        else:
            QMessageBox.information(self, title, msg)
        self._last_export_result = {
            "summary": summary, "done": list(done_all),
            "failed": list(failed), "cancelled": bool(cancelled),
            "error": err, "message": msg, "title": title,
            "sidecar_sync": sidecar_rep, "sidecar_ok": sidecar_ok,
            "sidecar_failed": sidecar_failed}
        if not cancelled and not err and not failed and not sidecar_failed \
                and not (is_rename and not summary.get("ok", True)):
            # 只在全部成功时打开文件夹；任何失败/待恢复都不自动打开
            try:
                if self._mode == "copy" and done_all:
                    root = self.dir_edit.text().strip()
                    prefs.set_last_dir(self.lib, "export_dir", root)
                    os.startfile(root if root
                                 else str(Path(done_all[0]["dst"]).parent))
                elif self._mode == "rename" and plan.get("ops"):
                    os.startfile(str(Path(plan["ops"][0]["src"]).parent))
            except OSError:
                pass
        self._update_preview()
        if self._close_after:      # 导出中点了关闭: 线程已收尾, 现在关
            self._close_after = False
            QDialog.done(self, QDialog.Rejected)

    def _run(self):
        plan = self._plan_now()          # 以按下时点为准重新计划
        ops = plan["ops"]
        if not ops:
            return
        if self._mode == "rename":
            photos = [o for o in ops if o["photo_id"]]
            r = QMessageBox.question(
                self, t("原地重命名", "Rename in place"),
                t(f"将原地重命名 {len(photos)} 张照片"
                  f"（连同同名成对文件共 {len(ops)} 个文件）。\n\n"
                  "确定要修改硬盘上的文件名吗？",
                  f"Rename {len(photos)} photos in place "
                  f"({len(ops)} files including pairs)?\n\n"
                  "Rename files on disk?"),
                defaultButton=QMessageBox.No)
            if r != QMessageBox.Yes:
                return
        self.go_btn.setEnabled(False)
        self.cancel_btn.setVisible(True)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setText(t("取消", "Cancel"))
        self.progress.setVisible(True)
        self.progress.setRange(0, len(ops))
        self.progress.setValue(0)
        self._export_total = len(ops)
        self._last_plan = plan
        self._last_export_summary = None
        self._last_export_result = None
        # P3: 执行放工作线程, 界面线程跑事件循环保持响应
        self._worker = w = _ExportWorker(
            self.lib, ops, "rename" if self._mode == "rename" else "copy")
        w.tick.connect(self.progress.setValue)
        w.summary.connect(self._on_export_summary)
        w.file_ops_started.connect(self._on_file_ops_started)
        w.done.connect(self._on_export_done)
        loop = QEventLoop()
        w.done.connect(loop.quit)
        w.finished.connect(loop.quit)   # 线程异常退出也能收尾
        w.start()
        loop.exec()
        w.wait()                        # 等线程真正退出再放手(防"Destroyed
        self._worker = None             # while running")


def mode_txt(mode: str) -> str:
    return t("重命名", "renamed") if mode == "rename" else t("复制", "copied")
