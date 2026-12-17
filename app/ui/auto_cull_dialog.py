# -*- coding: utf-8 -*-
"""自动预选对话框(2026-12-15): 过片窗口里对「本次范围里还没打星、没
标记」的照片做批量预选——按本批相对排名的配额分档(保留/待定/不要),
同姿态近重复只留最优(见 core/auto_cull.py)。

· 清晰度缺的先点「计算清晰度」: SharpnessWorker 后台补算(头部锐度,
  模型缺失自动走整框回退), 算完刷新预览;
· 两个比例(保留/不要)之和 >100% 时红字提示并禁用「应用」;
· 比例用 prefs 记忆(键 auto_cull);
· 「应用」: 整批只入栈一步撤销(MarkUndo.push_pick label=自动预选),
  Ctrl+Z 一次全部还原; 只动候选照片, 不碰星级;
· 计算中关对话框: worker.stop()+wait(3000), 不 kill。
"""
from __future__ import annotations

import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel,
                               QProgressBar, QPushButton, QSpinBox,
                               QVBoxLayout)

from .. import theme
from ..core import prefs
from ..core.auto_cull import plan_auto_cull
from ..core.mark_undo import MarkUndo
from ..core.sharpness_worker import SharpnessWorker
from ..i18n import t

# 运行中的 worker 引用(防 GC; 线程结束后 deleteLater, 见 _release)
_LIVE: list[SharpnessWorker] = []


def _release(w: SharpnessWorker):
    try:
        _LIVE.remove(w)
    except ValueError:
        pass
    w.deleteLater()


class AutoCullDialog(QDialog):
    def __init__(self, lib, win, ids: list[int], parent=None):
        super().__init__(parent or win)
        self.lib = lib
        self.win = win
        self._ids = [int(i) for i in (ids or [])]
        self._rows: dict[int, dict] = {}     # 候选: id → 行数据
        self._worker: SharpnessWorker | None = None
        self.plan: dict | None = None        # 应用后给调用方看
        self.setWindowTitle(t("自动预选", "Auto preselect"))
        self.setModal(True)
        self.setMinimumSize(460, 360)
        self.resize(560, 430)
        self._build_ui()
        self._load_rows()
        self._refresh()

    # ---------- UI ----------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)

        self.desc_lab = QLabel("")
        self.desc_lab.setWordWrap(True)
        self.desc_lab.setStyleSheet("font-size:14px;font-weight:600;"
                                    "background:transparent;")
        root.addWidget(self.desc_lab)
        self.hint_lab = QLabel(t(
            "无鸟照片也按规则处理；低把握(识别<50%)、缺美学分、"
            "缺清晰度分的放待定",
            "No-bird photos follow the same rules; low confidence (<50%), "
            "missing aesthetic or sharpness scores go to pending"))
        self.hint_lab.setWordWrap(True)
        self.hint_lab.setObjectName("Hint")
        root.addWidget(self.hint_lab)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{theme.SEP};background:{theme.SEP};"
                          "max-height:1px;border:none;")
        root.addWidget(sep)

        # 两个比例(接着上次的值; prefs 键 auto_cull)
        m = prefs.recall(self.lib, "auto_cull")
        r1 = QSpinBox()
        self.keep_spin = r1
        self.reject_spin = QSpinBox()
        for sp, default in ((self.keep_spin, 30), (self.reject_spin, 30)):
            sp.setRange(0, 100)
            sp.setValue(max(0, min(100, int(m.get(
                "keep" if sp is self.keep_spin else "reject", default)))))
            sp.setSuffix("%")
            sp.setFixedWidth(90)
            sp.setAlignment(Qt.AlignmentFlag.AlignCenter)
            sp.valueChanged.connect(self._refresh)
        ratio_row = QHBoxLayout()
        ratio_row.setSpacing(10)
        ratio_row.addWidget(QLabel(t("保留比例", "Keep ratio")))
        ratio_row.addWidget(self.keep_spin)
        ratio_row.addSpacing(10)
        ratio_row.addWidget(QLabel(t("不要比例", "Reject ratio")))
        ratio_row.addWidget(self.reject_spin)
        ratio_row.addStretch(1)
        root.addLayout(ratio_row)

        # 实时预览 + 超额警告
        self.preview_lab = QLabel("")
        self.preview_lab.setStyleSheet("font-size:13px;background:transparent;")
        root.addWidget(self.preview_lab)
        self.warn_lab = QLabel(t(
            "两个比例之和超过 100%，请调整后再应用。",
            "Keep + reject exceed 100%; adjust before applying."))
        self.warn_lab.setWordWrap(True)
        self.warn_lab.setStyleSheet(f"color:{theme.RED};background:transparent;")
        self.warn_lab.setVisible(False)
        root.addWidget(self.warn_lab)

        # 清晰度行 + 计算按钮 + 进度条
        sharp_row = QHBoxLayout()
        sharp_row.setSpacing(10)
        self.sharp_lab = QLabel("")
        self.sharp_lab.setStyleSheet("background:transparent;")
        sharp_row.addWidget(self.sharp_lab, 1)
        self.compute_btn = QPushButton(t("计算清晰度", "Compute sharpness"))
        self.compute_btn.setAutoDefault(False)
        self.compute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.compute_btn.clicked.connect(self._start_compute)
        sharp_row.addWidget(self.compute_btn)
        root.addLayout(sharp_row)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setFormat("%v / %m")
        root.addWidget(self.progress)
        self.note_lab = QLabel("")
        self.note_lab.setWordWrap(True)
        self.note_lab.setObjectName("Hint")
        self.note_lab.setVisible(False)
        root.addWidget(self.note_lab)

        root.addStretch(1)

        btn_row = QHBoxLayout()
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
    def _load_rows(self):
        """候选 = 本次范围里 rating==0 且 pick=='' 且非视频且原图在本机
        的照片; 其余(已有星级/标记等)一律不动。"""
        self._rows = {}
        for r in self.lib.cull_candidates(self._ids):
            if int(r["rating"] or 0) != 0 or (r["pick"] or ""):
                continue
            if int(r["is_video"] or 0) or int(r["missing"] or 0):
                continue
            self._rows[int(r["id"])] = r
        n = len(self._rows)
        m = len(self._ids) - n
        self.desc_lab.setText(t(
            f"处理本次过片范围里还没打星、没标记的 {n} 张；"
            f"已有星级/标记的 {m} 张不动。",
            f"Processes the {n} unprocessed photos in this culling range; "
            f"the {m} already rated/marked photos stay untouched."))
        if n == 0:
            self.hint_lab.setText(t(
                "这个范围里没有可自动预选的照片。",
                "No photos here can be auto-preselected."))

    def _cands(self) -> list[dict]:
        out = []
        for r in self._rows.values():
            out.append({
                "id": int(r["id"]),
                "species_code": r["species_code"] or "",
                "taken_at": r["taken_at"],
                "phash": r["phash"],
                "aesthetic": r["aesthetic"],
                "sharpness": r["sharpness"],
                "confidence": r["confidence"],
                "has_bird": bool(r["species_code"]),
                "rec_fail": int(r["rec_fail"] or 0),
            })
        return out

    def _to_compute(self) -> list[int]:
        """还差清晰度且算得动的候选(有 rank=1 框、原图在本机):
        没框的照片算不了, 留 sharpness NULL→计划里按待定处理。"""
        out = []
        for pid, r in self._rows.items():
            if r["sharpness"] is not None:
                continue
            try:
                box = json.loads(r["box_json"]) if r["box_json"] else None
            except (TypeError, ValueError):
                box = None
            if box and len(box) >= 4:
                out.append(pid)
        return sorted(out)

    # ---------- 刷新 ----------
    def _refresh(self):
        keep = self.keep_spin.value()
        reject = self.reject_spin.value()
        over = keep + reject > 100
        self.warn_lab.setVisible(over)
        plan = plan_auto_cull(self._cands(), keep, reject)
        st = plan["stats"]
        self.preview_lab.setText(t(
            f"预计：保留 {st['keep']} · 待定 {st['pending']} · "
            f"不要 {st['reject']}",
            f"Estimate: keep {st['keep']} · pending {st['pending']} · "
            f"reject {st['reject']}"))
        x = sum(1 for r in self._rows.values() if r["sharpness"] is not None)
        y = len(self._to_compute())
        self.sharp_lab.setText(t(
            f"清晰度：已有 {x} 张，待算 {y} 张",
            f"Sharpness: {x} done, {y} to compute"))
        busy = self._worker is not None
        self.compute_btn.setEnabled(y > 0 and not busy)
        self.apply_btn.setEnabled(len(self._rows) > 0 and not over
                                  and y == 0 and not busy)

    # ---------- 清晰度计算 ----------
    def _start_compute(self):
        if self._worker is not None:
            return
        ids = self._to_compute()
        if not ids:
            return
        # win.assets 验证夹具可能没设 → 用随包 assets 兜底
        assets = getattr(self.win, "assets", None)
        if not assets:
            from ..paths import assets_dir
            assets = assets_dir()
        w = SharpnessWorker(self.lib, ids, assets)
        self._worker = w
        _LIVE.append(w)
        w.progress.connect(self._on_progress)
        w.finished_all.connect(self._on_done)
        w.finished_all.connect(lambda _s, _w=w: _release(_w))
        self.progress.setRange(0, max(1, len(ids)))
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.compute_btn.setEnabled(False)
        self._refresh()
        w.start()

    def _on_progress(self, done: int, _total: int):
        self.progress.setValue(done)

    def _on_done(self, summary: dict):
        self._worker = None
        self.progress.setVisible(False)
        if summary.get("missing_model"):
            self.note_lab.setText(t(
                "关键点模型缺失：已按整框清晰度回退计算。",
                "Keypoint model missing: computed with whole-crop "
                "sharpness fallback."))
            self.note_lab.setVisible(True)
        if summary.get("failed"):
            self.note_lab.setText(self.note_lab.text() + t(
                f" {summary['failed']} 张读取失败已跳过。",
                f" {summary['failed']} unreadable photos were skipped."))
            self.note_lab.setVisible(True)
        self._load_rows()      # 重新读行数据(分数已落库)
        self._refresh()

    # ---------- 应用 ----------
    def _apply(self):
        if not self._rows:
            return
        keep = self.keep_spin.value()
        reject = self.reject_spin.value()
        if keep + reject > 100:
            return
        plan = plan_auto_cull(self._cands(), keep, reject)
        ids_all = sorted(self._rows)
        # C1: keep/pending/reject 三组同一事务原子提交；失败整体回滚且
        # 撤销记录与成功提交一致（不留下虚假的撤销步）。
        groups: dict[str, list[int]] = {"keep": [], "pending": [],
                                        "reject": []}
        for cid, tier in plan["tiers"].items():
            groups.setdefault(tier, []).append(cid)
        mu = MarkUndo.get(self.lib)
        mu.push_pick(ids_all, "", label=t("自动预选", "Auto preselect"))
        try:
            if hasattr(self.lib, "set_pick_groups_atomic"):
                self.lib.set_pick_groups_atomic(groups)
            else:
                for tier in ("keep", "pending", "reject"):
                    if groups[tier]:
                        self.lib.set_pick(groups[tier], tier)
        except Exception as exc:
            mu.discard_last(kind="pick", ids=ids_all)
            try:
                self.note_lab.setText(t(
                    f"应用自动预选失败：{exc}（未修改任何照片）",
                    f"Failed to apply auto preselect: {exc} "
                    "(no photo was changed)"))
                self.note_lab.setVisible(True)
            except Exception:
                pass
            return
        prefs.remember(self.lib, "auto_cull",
                       {"keep": keep, "reject": reject})
        self.plan = plan
        self.accept()

    # ---------- 收尾 ----------
    def done(self, r):
        """关闭安全: 计算中的 worker 先 stop 再等(不 kill); 3 秒还没停
        就让它自然跑完(_release 会 deleteLater, 引用在 _LIVE 里不掉)。"""
        w = self._worker
        if w is not None:
            w.stop()
            w.wait(3000)
        super().done(r)
