# -*- coding: utf-8 -*-
"""组内对比选片(1.0冲刺⑨②): 连拍组两格并排原像素对比(滚轮缩放/
双击复位, 左右独立) + 组内推荐三档模式。推荐因子=美学×置信, 但
"知道何时闭嘴"(调研 WingScribe 的降级设计):
· 稳妥=组内主体尺度差异过大就不推荐, 只按因子排序交人工;
· 辅助=只给顺序+风险提示(无检测框/低置信);
· 宽松=最多荐3张且须复核。
推荐绝不自动写任何标注——打星/三态都由人工按键。"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel,
                               QPushButton, QSplitter, QVBoxLayout, QWidget)

from .. import theme
from ..core import rating_sync
from ..core.dup_rules import suggest_key
from ..db import mark_tier
from ..i18n import t
from ..theme.widgets import make_star_bar
from .burst_actions import group_photo_ids
from .viewer import (ZoomableView, media_problem_text,
                     unreadable_image_text)

MODES = ("safe", "assist", "loose")


class CompareDialog(QDialog):
    def __init__(self, lib, win, photo_id: int, *, ids=None, context=None):
        super().__init__(win)
        self.lib = lib
        self.win = win
        # RC4 模块二 #5: 复用本对话框做人工作业(查重人工比较)时, 调用方
        # 可传完整候选组 ids + context(推荐理由/范围内外/人工原因), 不新建页。
        self._ctx = dict(context or {})
        self.ids = self._resolve_ids(photo_id, ids)
        self.frames = self._load_frames()
        # A格=组内序列游标; B格=推荐序列游标
        self.a_idx = max(0, self.ids.index(photo_id)) if photo_id in self.ids else 0
        ranked, state = self._recommend("safe")
        self.ranked = ranked
        self.rec_state = state
        self.b_idx = 1 if len(ranked) > 1 else 0
        self.mode = "safe"
        self._on_closed_cb = None
        self.setWindowTitle(t("人工比较选择", "Compare & decide")
                            if self._is_dup_context()
                            else t("组内对比选片", "Compare & pick in burst"))
        self.setWindowFlags(Qt.Window | Qt.WindowTitleHint |
                            Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        self.setModal(False)
        self.setWindowModality(Qt.NonModal)
        self.resize(1180, 760)

        from PySide6.QtGui import QKeySequence, QShortcut
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        top = QHBoxLayout()
        self.mode_lab = QLabel(t("推荐模式", "Suggest mode"))
        top.addWidget(self.mode_lab)
        self.mode_combo = QComboBox()
        self.mode_combo.addItems([
            t("稳妥（差异大不推荐）", "Safe (no suggest on variance)"),
            t("辅助（顺序+风险提示）", "Assist (order + risk hints)"),
            t("宽松（荐3张须复核）", "Loose (top-3, must review)")])
        self.mode_combo.setCurrentIndex(0)
        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        top.addWidget(self.mode_combo)
        self.hint_lab = QLabel("")
        self.hint_lab.setStyleSheet(f"font-size:12px;color:{theme.LABEL_2};"
                                    "background:transparent;")
        top.addWidget(self.hint_lab, 1)
        lay.addLayout(top)
        # 人工比较上下文: 完整候选组/推荐理由/范围内外/人工原因
        self.ctx_lab = QLabel("")
        self.ctx_lab.setWordWrap(True)
        self.ctx_lab.setStyleSheet(
            f"font-size:13px;color:{theme.LABEL};background:transparent;")
        self.ctx_lab.setVisible(False)
        lay.addWidget(self.ctx_lab)

        split = QSplitter(Qt.Horizontal)
        lay.addWidget(split, 1)
        self.views = []
        self.labs = []
        for side in range(2):
            w = QWidget()
            wl = QVBoxLayout(w)
            wl.setContentsMargins(0, 0, 0, 0)
            wl.setSpacing(4)
            v = ZoomableView()
            v.setMinimumSize(380, 320)
            wl.addWidget(v, 1)
            lab = QLabel("")
            lab.setWordWrap(True)
            lab.setStyleSheet(f"font-size:12px;color:{theme.LABEL_2};"
                              "background:transparent;")
            wl.addWidget(lab)
            split.addWidget(w)
            self.views.append(v)
            self.labs.append(lab)

        # A格操作行(打星/三态只作用于A格=当前浏览帧)
        ops = QHBoxLayout()
        self.prev_btn = QPushButton(t("◀ 上一帧", "◀ Prev"))
        self.prev_btn.setCursor(Qt.PointingHandCursor)
        self.prev_btn.clicked.connect(lambda: self._move_a(-1))
        ops.addWidget(self.prev_btn)
        self.next_btn = QPushButton(t("下一帧 ▶", "Next ▶"))
        self.next_btn.setCursor(Qt.PointingHandCursor)
        self.next_btn.clicked.connect(lambda: self._move_a(1))
        ops.addWidget(self.next_btn)
        ops.addStretch(1)
        # V12/K2: 星条改用 make_star_bar(#StarBtn 方框星 + 清星), 与
        # 查看器/过片同一外观
        self.star_bar_w, self.star_btns, self.star_clear = make_star_bar(
            self, self._rate)
        ops.addWidget(self.star_bar_w)
        for k, lab2 in [("keep", t("保留", "Keep")),
                        ("pending", t("待定", "Pending")),
                        ("reject", t("拒绝", "Reject")),
                        ("", t("清除", "Clear"))]:
            b = QPushButton(lab2)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, _k=k: self._pick(_k))
            ops.addWidget(b)
        self.defer_btn = QPushButton(t("暂不处理", "Decide later"))
        self.defer_btn.setCursor(Qt.PointingHandCursor)
        self.defer_btn.setToolTip(t(
            "暂不处理：关闭比较窗口，保持现有标记不变（稍后可再回来）",
            "Decide later: close the compare window without changing marks"))
        self.defer_btn.clicked.connect(self._defer)
        ops.addWidget(self.defer_btn)
        lay.addLayout(ops)

        for k, fn in [("left", lambda: self._move_a(-1)),
                      ("right", lambda: self._move_a(1)),
                      ("1", lambda: self._rate(1)), ("2", lambda: self._rate(2)),
                      ("3", lambda: self._rate(3)), ("4", lambda: self._rate(4)),
                      ("5", lambda: self._rate(5)), ("0", lambda: self._rate(0)),
                      ("k", lambda: self._pick("keep")),
                      ("p", lambda: self._pick("pending")),
                      ("x", lambda: self._pick("reject")),
                      ("u", lambda: self._pick(""))]:
            QShortcut(QKeySequence(k), self, fn)
        self._apply_context_ui()
        self._render()

    # ---------- 上下文 / 数据 ----------
    def _resolve_ids(self, photo_id: int, ids=None) -> list[int]:
        if ids:
            out: list[int] = []
            for p in ids:
                p = int(p)
                if p not in out:
                    out.append(p)
            if out:
                return out
        return group_photo_ids(self.lib, photo_id)

    def _is_dup_context(self) -> bool:
        return bool(self._ctx) and (
            self._ctx.get("source") == "dup"
            or self._ctx.get("kind") in ("exact", "similar"))

    def _apply_context_ui(self):
        dup = self._is_dup_context()
        for w in (getattr(self, "mode_lab", None),
                  getattr(self, "mode_combo", None)):
            if w is not None:
                w.setVisible(not dup)
        try:
            self.setWindowTitle(t("人工比较选择", "Compare & decide")
                                if dup
                                else t("组内对比选片",
                                       "Compare & pick in burst"))
        except RuntimeError:
            pass

    def _load_frames(self) -> list[dict]:
        out = []
        scope = self._ctx.get("scope_ids")
        scope_set = ({int(x) for x in scope} if scope is not None else None)
        for pid in self.ids:
            r = self.lib.conn.execute(
                "SELECT p.path, p.aesthetic, p.rating, p.pick, p.added_at, "
                "  COALESCE(e.dt_original, p.added_at) AS taken_at, "
                "  (SELECT r.confidence FROM records r WHERE r.photo_id=p.id "
                "   AND r.rank=1 LIMIT 1) AS conf, "
                "  (SELECT r.box_json FROM records r WHERE r.photo_id=p.id "
                "   AND r.rank=1 LIMIT 1) AS box_json, "
                "  (SELECT COUNT(*) FROM records r WHERE r.photo_id=p.id) AS nrec "
                "FROM photos p LEFT JOIN exif e ON e.photo_id=p.id "
                "WHERE p.id=?", (pid,)).fetchone()
            if not r:
                continue
            box_ratio = None
            try:
                box = json.loads(r["box_json"]) if r["box_json"] else None
                if isinstance(box, (list, tuple)) and len(box) == 4:
                    ph = self.lib.conn.execute(
                        "SELECT height FROM photos WHERE id=?", (pid,)).fetchone()
                    if ph and ph["height"]:
                        box_ratio = float(box[3]) / float(ph["height"])
            except (ValueError, TypeError):
                box_ratio = None
            score = (r["aesthetic"] or 0) * (r["conf"] or 0)
            out.append({"id": pid, "path": r["path"],
                        "aesthetic": r["aesthetic"], "rating": r["rating"] or 0,
                        "pick": r["pick"] or "", "conf": r["conf"],
                        "box_ratio": box_ratio, "nrec": r["nrec"],
                        "score": score,
                        "added_at": r["added_at"] or "",
                        "taken_at": r["taken_at"] or "",
                        "out_of_scope": bool(
                            scope_set is not None and int(pid) not in scope_set)})
        return out

    def _dup_recommend(self) -> tuple[list[dict], str]:
        """查重人工比较: 推荐顺序与查重窗口/自动预选共用 dup_rules.suggest_key
        (exact=最早导入; similar=星级→美学→拍摄时间), 排除 reject; 调用的
        建议保留(未 reject)优先排第一。"""
        scored = [f for f in self.frames if (f.get("pick") or "") != "reject"]
        kind = self._ctx.get("kind") or "similar"
        rows = {}
        for f in scored:
            rows[f["id"]] = {
                "added_at": f.get("added_at") or "",
                "taken_at": f.get("taken_at") or "",
                "rating": f.get("rating") or 0,
                "aesthetic": f.get("aesthetic"),
            }
        pref = self._ctx.get("suggested_keep")
        try:
            pref = int(pref) if pref is not None else None
        except (TypeError, ValueError):
            pref = None

        def _key(f):
            base = suggest_key(rows, kind, f["id"])
            return (0 if pref is not None and f["id"] == pref else 1, base)

        scored.sort(key=_key)
        return scored, "dup"

    def _recommend(self, mode: str):
        """返回(推荐序列, 状态)。推荐候选排除 pick='reject'(规格V1 §3
        P0-3, 与查重/自动预选一致); reject 帧仍留在 self.frames, A 格
        可照常查看/比较, 只是不进入「推荐」侧与推荐列表。
        稳妥: 主体尺度差(框高比极差)>0.5
        →不推荐(交人工); 宽松: 只标前3。推荐永不自动写标注。
        排序: 标记档位(mark_tier)在前, 同档 美学×把握(2026-12-14:
        5★不再被无星高美学帧压过)。查重人工比较上下文用 dup_rules 规则。"""
        if self._is_dup_context():
            return self._dup_recommend()
        scored = sorted(
            [f for f in self.frames if (f.get("pick") or "") != "reject"],
            key=lambda f: (-mark_tier(f.get("rating"), f.get("pick")),
                           -f["score"]))
        if mode == "safe":
            ratios = [f["box_ratio"] for f in scored if f["box_ratio"]]
            if len(scored) >= 2 and ratios and (max(ratios) - min(ratios)) > 0.5:
                return scored, "varied"
            return scored, "ok"
        if mode == "loose":
            return scored[:3], "loose"
        return scored, "ok"

    # ---------- 交互 ----------
    def _mode_changed(self, i: int):
        self.mode = MODES[i]
        self.ranked, self.rec_state = self._recommend(self.mode)
        self.b_idx = min(self.b_idx, max(0, len(self.ranked) - 1))
        self._render()

    def _move_a(self, d: int):
        if not self.frames:
            return
        self.a_idx = (self.a_idx + d) % len(self.frames)
        self._render()

    def _cur(self):
        return self.frames[self.a_idx] if self.frames else None

    def _b_cur(self):
        return self.ranked[self.b_idx] if self.ranked else None

    def _refresh_ranking(self):
        """BT-CMP-001: 人工打星/改选片后按当前模式重算推荐排序。
        保持用户当前浏览的 A 格不重置；B 格尽量保持同一张照片（仍在
        推荐集内则跟随其新排名，否则按原索引钳制）。"""
        cur_b = self._b_cur()
        self.ranked, self.rec_state = self._recommend(self.mode)
        if not self.ranked:
            self.b_idx = 0
            return
        if cur_b is not None:
            for i, f in enumerate(self.ranked):
                if f["id"] == cur_b["id"]:
                    self.b_idx = i
                    return
        self.b_idx = min(self.b_idx, len(self.ranked) - 1)

    def _notify_changed(self):
        """人工决定修改后发 library_changed(查重窗口等收到后重读 DB)。"""
        w = self.win
        if w is None or not hasattr(w, "library_changed"):
            return
        try:
            w.library_changed.emit()
        except Exception:
            pass

    def _block_out_of_scope(self, f) -> bool:
        if not f or not f.get("out_of_scope"):
            return False
        self.hint_lab.setText(t(
            "范围外照片仅作比较参考，不会被修改",
            "Out-of-scope photos are comparison context only and are not "
            "modified"))
        return True

    def _defer(self):
        """暂不处理: 关闭窗口, 不写任何标记。"""
        self.reject()

    def _rate(self, n: int):
        f = self._cur()
        if not f:
            return
        if self._block_out_of_scope(f):
            return
        # WP-R: 经 rating_sync 统一入口——开关打开时顺带把星级写进
        # JPEG 的 XMP(rating_writeback, 默认关, 关闭时行为与从前一致)
        self._last_writeback_result = rating_sync.set_rating(
            self.lib, [f["id"]], n)
        f["rating"] = n
        self._notify_changed()
        self._refresh_ranking()
        self._render()

    def _pick(self, pick: str):
        f = self._cur()
        if not f:
            return
        if self._block_out_of_scope(f):
            return
        confirmed = set()
        if pick == "reject":
            from .last_usable import confirm_last_usable, show_blocked
            ok, confirmed = confirm_last_usable(self, self.lib, [f["id"]])
            if not ok:
                return
        try:
            if pick == "reject":
                res = self.lib.set_pick_checked(
                    [f["id"]], pick, confirmed_risks=confirmed)
                if not res.get("ok"):
                    show_blocked(self, res.get("blocked") or [])
                    return
            else:
                self.lib.set_pick([f["id"]], pick)
        except Exception as exc:
            self.hint_lab.setText(t(
                f"标记失败：{exc}（未修改任何记录）",
                f"Mark failed: {exc} (nothing changed)"))
            return
        f["pick"] = pick
        self._notify_changed()
        self._refresh_ranking()
        self._render()

    # ---------- 渲染 ----------
    def _lab_text(self, f, tag: str, is_b: bool) -> str:
        if not f:
            return t("（空）", "(empty)")
        stars = "★" * int(f["rating"] or 0) if f["rating"] else ""
        # 选片三态: 彩色圆点+文字(颜色与网格角标/查看器一致); 原来是 emoji 🟢🟠🔴
        from .. import theme
        pickc = {"keep": (theme.GREEN, t("保留", "Keep")),
                 "pending": (theme.ORANGE, t("待定", "Pending")),
                 "reject": (theme.RED, t("拒绝", "Reject"))}.get(f.get("pick") or "")
        pick_html = (f"<span style='color:{pickc[0]}'>●</span> {pickc[1]}"
                     if pickc else "")
        marks = []
        if not f["nrec"]:
            marks.append(t("未识别", "unidentified"))
        elif f["conf"] is not None and f["conf"] < 0.5:
            marks.append(t(f"把握低 {f['conf']:.0%}", f"low confidence {f['conf']:.0%}"))
        risk = (" · ⚠" + "、".join(marks)) if marks else ""
        recommend = ""
        if is_b and self.rec_state == "loose" and f in self.ranked:
            recommend = t(" · 荐（须复核）", " · suggested (review)")
        scope_tag = ""
        if f.get("out_of_scope"):
            scope_tag = t(" · 范围外（仅参考）", " · out of range (context)")
        elif self._is_dup_context():
            scope_tag = t(" · 范围内", " · in range")
        sugg_tag = ""
        if self._is_dup_context() and self.ranked \
                and f["id"] == self.ranked[0]["id"]:
            sugg_tag = t(" · 建议保留", " · suggested keep")
        return (f"<b>{tag}</b> {Path(f['path']).name}"
                f"{'  ' + stars if stars else ''}{'  ' + pick_html if pick_html else ''}"
                f"{scope_tag}{sugg_tag}"
                f"<br>{t('AI 美学', 'AI aesthetic')} "
                f"{(f['aesthetic'] or 0):.1f} × "
                f"{t('识别把握', 'confidence')} {(f['conf'] or 0):.0%}"
                f" = {f['score']:.1f}{risk}{recommend}")

    def _show_side(self, side: int, frame: dict | None):
        """BT-CMP-002: 单格加载；离线/缺失/损坏显示占位说明，不白屏。"""
        view = self.views[side]
        if not frame:
            view.set_placeholder(None)
            view.set_image("")
            return
        path = frame.get("path") or ""
        problem = media_problem_text(path) if path else media_problem_text("")
        if problem:
            view.set_placeholder(None)
            view.set_image("")
            view.set_placeholder(problem)
            return
        view.set_placeholder(None)
        if not view.set_image(path):
            view.set_image("")
            view.set_placeholder(unreadable_image_text(path))

    def _dup_ctx_text(self) -> str:
        if not self._is_dup_context():
            return ""
        kind = self._ctx.get("kind") or "similar"
        kind_txt = (t("完全相同组", "Identical group")
                    if kind == "exact" else t("画面相似组", "Similar group"))
        n = len(self.frames)
        n_out = sum(1 for f in self.frames if f.get("out_of_scope"))
        n_in = n - n_out
        lines = [t(
            f"{kind_txt} · 候选 {n} 张（范围内 {n_in} 张可修改"
            + (f"；范围外 {n_out} 张仅作参考" if n_out else "") + "）",
            f"{kind_txt} · {n} candidate photo(s) ({n_in} in range"
            + (f"; {n_out} out of range — context only" if n_out else "")
            + ")")]
        rule = self._ctx.get("reason_rule") or (
            t("完全相同组：建议保留=最早导入",
              "Identical: suggested keep = earliest imported")
            if kind == "exact" else
            t("画面相似组：建议保留=星级最高→AI美学最高→拍摄最早",
              "Similar: highest rating → highest AI aesthetic → earliest shot"))
        if self.ranked:
            top = self.ranked[0]
            name = Path(top.get("path") or "").name or str(top.get("id"))
            if top.get("out_of_scope"):
                lines.append(t(
                    f"推荐保留（范围外·仅参考）：{name}（{rule}）",
                    f"Suggested keep (out of range · context only): {name} "
                    f"({rule})"))
            else:
                lines.append(t(f"推荐保留：{name}（{rule}）",
                               f"Suggested keep: {name} ({rule})"))
        else:
            lines.append(t(
                "没有可建议保留的照片（组内其余已标「不要」=拒绝），请人工决定",
                "No photo can be suggested as keep (others are marked drop) "
                "— decide manually"))
        man = str(self._ctx.get("manual_text") or "")
        if man:
            lines.append(t("需人工处理：" + man,
                           "Needs manual decision: " + man))
        return "\n".join(lines)

    def _render(self):
        af, bf = self._cur(), self._b_cur()
        # 星按钮选中态跟随 A 格当前帧的人工星级(与查看器/过片一致)
        rating = int((af or {}).get("rating") or 0)
        for i, b in enumerate(self.star_btns, 1):
            b.blockSignals(True)
            b.setChecked(i <= rating)
            b.blockSignals(False)
        self._show_side(0, af)
        self._show_side(1, bf)
        self.labs[0].setText(self._lab_text(af, "A", False))
        self.labs[1].setText(self._lab_text(bf, t("推荐", "Suggest"), True))
        if self._is_dup_context():
            self.ctx_lab.setText(self._dup_ctx_text())
            self.ctx_lab.setVisible(True)
        else:
            self.ctx_lab.setText("")
            self.ctx_lab.setVisible(False)
        hints = {"varied": t("组内主体尺度差异过大——不做自动推荐，请人工判断",
                             "Subject scale varies too much — no auto suggestion"),
                 "loose": t("宽松模式：最多荐 3 张，采纳前请逐张复核",
                            "Loose mode: top-3 suggestions, review before keeping"),
                 "ok": t("按 AI 美学×识别把握 排序；A格 ←→ 换帧，1~5 打星，K/P/X 标记",
                         "Sorted by aesthetic×confidence; ←→ to switch A, "
                         "1-5 to rate, K/P/X to mark"),
                 "dup": t(
                     "A格 ←→ 换帧；K 保留 / P 待定 / X 拒绝 / U 清除；"
                     "Esc 或「暂不处理」关闭（范围外照片不会被修改）",
                     "A: ←→ to switch; K keep / P pending / X reject / U "
                     "clear; Esc or Decide later to close (out-of-range "
                     "photos are never modified)")}
        fail_msgs = []
        seen_fail_pids = set()
        for f in (af, bf):
            if not f or f["id"] in seen_fail_pids:
                continue
            seen_fail_pids.add(f["id"])
            try:
                fail = rating_sync.writeback_failure(self.lib, f["id"])
            except Exception:
                fail = None
            if fail:
                fail_msgs.append(t(
                    f"文件星级写回失败（{fail.get('reason')}）：{Path(f['path']).name} "
                    "的库内星级已保存，照片文件可能仍是旧值",
                    f"Star rating file write-back failed ({fail.get('reason')}): "
                    f"library rating for {Path(f['path']).name} is saved, but "
                    "the photo file may still hold the old value"))
        base_hint = hints.get(self.rec_state, "")
        if fail_msgs:
            self.hint_lab.setText(" / ".join(fail_msgs)
                                  + (" · " + base_hint if base_hint else ""))
            try:
                self.hint_lab.setToolTip(t(
                    "写回失败不撤销你在鸟迹内设置的星级；可稍后重试写回。",
                    "A failed file write-back does not revert the rating you "
                    "set in BirdTrace; retry later."))
            except Exception:
                pass
        else:
            self.hint_lab.setText(base_hint)
            try:
                self.hint_lab.setToolTip("")
            except Exception:
                pass

    # P1-18: 单例复用刷新契约（上下文/回调/显示状态）
    def set_on_closed(self, cb):
        self._on_closed_cb = cb

    def _emit_closed(self, result=0):
        cb = getattr(self, "_on_closed_cb", None)
        if callable(cb):
            cb(result)

    def reopen(self, photo_id: int, on_closed=None, *, ids=None, context=None):
        if on_closed is not None or hasattr(self, "_on_closed_cb"):
            self._on_closed_cb = on_closed if on_closed is not None else self._on_closed_cb
        self._ctx = dict(context or {})
        self.ids = self._resolve_ids(photo_id, ids)
        self.frames = self._load_frames()
        self.a_idx = max(0, self.ids.index(photo_id)) if photo_id in self.ids else 0
        self.ranked, self.rec_state = self._recommend(self.mode)
        self.b_idx = 1 if len(self.ranked) > 1 else 0
        self._apply_context_ui()
        self._render()


def open_compare_dialog(lib, win, photo_id: int, *, owner=None, on_closed=None,
                        ids=None, context=None):
    """打开/复用非模态 CompareDialog（单实例；重复打开刷新完整上下文与回调）。
    ids/context 供查重人工比较传入完整候选组与推荐/范围上下文(不新建页)。"""
    from .window_registry import get_window_registry
    from PySide6.QtWidgets import QWidget
    reg = get_window_registry()
    cls = globals()["CompareDialog"]
    if reg.has("compare_dialog"):
        ex = reg.get("compare_dialog")
        if hasattr(ex, "set_on_closed"):
            ex.set_on_closed(on_closed)
        else:
            try:
                ex._on_closed_cb = on_closed
            except Exception:
                pass
        if hasattr(ex, "reopen"):
            try:
                ex.reopen(photo_id, ids=ids, context=context)
            except TypeError:
                ex.reopen(photo_id)
        reg.present(ex)
        return ex
    dlg = cls(lib, win, photo_id, ids=ids, context=context)
    if not isinstance(dlg, QWidget):
        res = dlg.exec()
        if on_closed:
            on_closed(res)
        return dlg
    if hasattr(dlg, "set_on_closed"):
        dlg.set_on_closed(on_closed)
    if hasattr(dlg, "_emit_closed"):
        dlg.finished.connect(lambda r=0, _d=dlg: _d._emit_closed(r))
    elif on_closed:
        dlg.finished.connect(lambda r=0: on_closed(r))
    return reg.open("compare_dialog", lambda: dlg, owner=owner or win,
                    category="A")
