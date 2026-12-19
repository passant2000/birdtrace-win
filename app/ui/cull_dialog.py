# -*- coding: utf-8 -*-
"""过片模式(TL3, 2026-12-14): 逐张看大图、打星级/标记后按开关自动前进。
左边大图(复用查看器的缩放视图 ZoomableView, 不能看时等比适配, 窗口
拉伸/最大化都会重新适配); 顶部「第 i / n」+ 鸟种名 + 识别把握; 底部一条
紧凑动作行(星级 | 三态, 照查看器「选片」区的写法; 右侧「已处理 m · 保留
a · 待定 b · 拒绝 c」计数=本次会话内的改动)+ 快捷键提示行。打星(1~5/0)
留在当前张, 方便继续打保留/待定/拒绝; K/P/X 打上三态后按开关自动前进;
U 清除标记留在当前张。开关: 「保留/待定/拒绝后自动前进」「跳过已处理」;
范围下拉: 全部 / 未处理(未评星且未标记) / 待定, 切换后回到第一张。
快捷键: 1~5、0、K、P、X、U、←/→、空格/回车(主键盘与小键盘)=切一张
不改、Ctrl+Z 撤销、Esc=结束。写入一律先 MarkUndo 入栈; 星级走
rating_sync.set_rating(开关打开时写回文件)。结束时若本次有改动, 在
大图位置换成小结: 「本次：保留 a · 待定 b · 拒绝 c · 打星 d」+ 分享卡/
加入作品集/导出/关闭(handlers 传入时按钮交给调用方的函数, 没有对应
handler 时分享卡与导出走独立路径, 「加入作品集…」没有独立路径就隐藏);
没有改动时直接关闭。窗口带最小化/最大化按钮, 尺寸与最大化状态用 prefs
记忆(键 cull_dialog), 首次打开(无存档)约 90% 可用桌面并直接最大化。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import theme
from ..core import prefs, rating_sync
from ..core.mark_undo import MarkUndo
from ..i18n import sname, t
from .viewer import ZoomableView

PICK_ON = {"keep": "GREEN", "pending": "ORANGE", "reject": "RED"}


class CullDialog(QDialog):
    def __init__(self, lib, win, photo_ids: list[int], parent=None,
                 handlers: dict | None = None):
        super().__init__(parent or win)
        self.lib = lib
        self.win = win
        self._handlers = handlers or {}
        self._on_closed_cb = None
        self._ids = [int(i) for i in (photo_ids or [])]   # 按显示顺序
        self._scope_ids: list[int] = []                   # 当前范围里的照片
        self._idx = 0
        self._scope = 0            # 0全部 1未处理 2待定
        self._auto_adv = True
        self._skip_done = True
        self._ended = False        # 已进小结页
        self._cur_photo: dict | None = None
        self._pick_ops: dict[int, list] = {}    # 会话内依次打上的标记
        self._rating_ops: dict[int, list] = {}  # 会话内依次打上的星级
        self._build_ui()
        self._install_keys()
        self._rebuild_scope()
        # 窗口大小/最大化接着上次(prefs.remember/recall, 键 cull_dialog);
        # 首次打开(没存过尺寸)用约 90% 可用桌面, 并直接最大化
        m = prefs.recall(lib, "cull_dialog")
        if m.get("w") and m.get("h"):
            w = int(m["w"]) if int(m["w"]) >= 640 else 1200
            h = int(m["h"]) if int(m["h"]) >= 440 else 780
            self.resize(w, h)
            if m.get("max"):
                self.setWindowState(self.windowState() | Qt.WindowMaximized)
        else:
            scr = QGuiApplication.primaryScreen().availableGeometry()
            self.resize(min(1440, scr.width() - 80),
                        min(920, scr.height() - 80))
            self.setWindowState(self.windowState() | Qt.WindowMaximized)
        self._normal_w, self._normal_h = self.width(), self.height()
        self._status_timer = QTimer(self)   # 状态行「已撤销」2 秒后清掉
        self._status_timer.setSingleShot(True)
        self._status_timer.timeout.connect(self._clear_status)

    # ---------- UI ----------
    def _build_ui(self):
        self.setWindowTitle(t("过片", "Cull"))
        # 带最小化/最大化按钮(照查看器/对比对话框): 大图过片习惯先最大化
        self.setWindowFlags(Qt.Window | Qt.WindowTitleHint |
                            Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        self.setMinimumSize(760, 520)
        self.setModal(False)
        self.setWindowModality(Qt.NonModal)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(8)

        # 顶部一行: 第 i / n + 鸟种名 + 识别把握
        top = QHBoxLayout()
        top.setSpacing(12)
        self.pos_lab = QLabel("")
        self.pos_lab.setStyleSheet("font-size:15px;font-weight:600;"
                                   "background:transparent;")
        top.addWidget(self.pos_lab)
        self.sp_lab = QLabel("")
        self.sp_lab.setStyleSheet(f"color:{theme.LABEL};font-size:15px;"
                                  "font-weight:600;background:transparent;")
        top.addWidget(self.sp_lab)
        self.conf_lab = QLabel("")
        self.conf_lab.setStyleSheet(f"color:{theme.LABEL_3};font-size:13px;"
                                    "background:transparent;")
        top.addWidget(self.conf_lab)
        top.addStretch(1)
        root.addLayout(top)

        # 开关与范围
        ctl = QHBoxLayout()
        ctl.setSpacing(14)
        self.chk_auto = QCheckBox(t("保留/待定/拒绝后自动前进",
                                    "Auto-advance after keep/pending/reject"))
        self.chk_auto.setChecked(True)
        self.chk_auto.setToolTip(t(
            "打星(1~5)留在当前张，方便继续打保留/待定/拒绝；"
            "按 K/P/X 后自动跳下一张",
            "Rating (1–5) stays on the current photo so you can also set "
            "keep/pending/reject; K/P/X advances automatically"))
        self.chk_auto.toggled.connect(self._auto_toggled)
        ctl.addWidget(self.chk_auto)
        self.chk_skip = QCheckBox(t("跳过已处理", "Skip processed"))
        self.chk_skip.setChecked(True)
        self.chk_skip.setToolTip(t(
            "自动前进时跳过已有星级或已有标记的照片",
            "Auto-advance skips photos that already have a rating or a mark"))
        self.chk_skip.toggled.connect(self._skip_toggled)
        ctl.addWidget(self.chk_skip)
        ctl.addWidget(QLabel(t("范围", "Scope")))
        self.scope_combo = QComboBox()
        for lab, data, tip in (
                (t("全部", "All"), 0, ""),
                (t("未处理", "Unprocessed"), 1,
                 t("未评星且未标记的照片", "Photos with no rating and no mark")),
                (t("待定", "Pending"), 2, "")):
            self.scope_combo.addItem(lab, data)
            if tip:
                self.scope_combo.setItemData(
                    self.scope_combo.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
        self.scope_combo.setCurrentIndex(0)
        self.scope_combo.currentIndexChanged.connect(self._scope_changed)
        ctl.addWidget(self.scope_combo)
        ctl.addStretch(1)
        # 自动预选(2026-12-15): 批内配额分档+同姿态去重, 见 auto_cull_dialog
        self.btn_auto = QPushButton(t("自动预选…", "Auto preselect…"))
        self.btn_auto.setAutoDefault(False)
        self.btn_auto.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_auto.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_auto.setToolTip(t(
            "按本批相对排名的配额给没打星、没标记的照片分保留/待定/不要"
            "(同一姿态的近重复只留最优); 应用后可 Ctrl+Z 一次还原",
            "Assign keep/pending/reject by in-batch rank quotas to unrated, "
            "unmarked photos (near-duplicate same-pose shots keep only the "
            "best); Ctrl+Z undoes the whole batch"))
        self.btn_auto.clicked.connect(self._auto_preselect)
        ctl.addWidget(self.btn_auto)
        root.addLayout(ctl)

        # 中部: 大图(可缩放) ⇄ 小结页
        self.stack = QStackedWidget()
        self.view = ZoomableView()
        self.stack.addWidget(self.view)
        self.stack.addWidget(self._build_summary())
        root.addWidget(self.stack, 1)

        # 底部动作行(紧凑一行, 给大图留更多空间): 星级 | 三态, 右端计数。
        # 「清除 (U)」不做选中态(永不蓝色高亮), 只有 保留/待定/拒绝 会亮。
        self.counter_lab = QLabel("")       # 已处理 m · 保留 a · 待定 b · 拒绝 c
        self.counter_lab.setObjectName("Hint")
        act_row = QHBoxLayout()
        act_row.setSpacing(4)
        self.star_btns = []
        for n in range(1, 6):
            b = QPushButton("★")
            b.setObjectName("StarBtn")
            b.setCheckable(True)
            b.setAutoDefault(False)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedSize(36, 32)
            b.setToolTip(t(f"{n} 星（快捷键 {n}）", f"{n} star (shortcut {n})"))
            b.clicked.connect(lambda _=False, _n=n: self._set_rating(_n))
            self.star_btns.append(b)
            act_row.addWidget(b)
        self.star_clear = QPushButton(t("清星", "Clear"))
        self.star_clear.setAutoDefault(False)
        self.star_clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.star_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.star_clear.setToolTip(t("清除星级（快捷键 0）",
                                     "Clear rating (shortcut 0)"))
        self.star_clear.clicked.connect(lambda: self._set_rating(0))
        act_row.addWidget(self.star_clear)

        sep = QFrame()                      # 星级 | 三态 的细分隔线
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet(f"color:{theme.SEP};background:{theme.SEP};"
                          "max-width:1px;border:none;")
        act_row.addWidget(sep)
        act_row.addSpacing(10)

        self.pick_btns = {}
        for k, lab in [("keep", t("保留 (K)", "Keep (K)")),
                       ("pending", t("待定 (P)", "Pending (P)")),
                       ("reject", t("拒绝 (X)", "Reject (X)")),
                       ("", t("清除 (U)", "Clear (U)"))]:
            b = QPushButton(lab)
            b.setCheckable(bool(k))   # 「清除 (U)」不选中: 不卡蓝色高亮
            b.setAutoDefault(False)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, _k=k: self._set_pick(_k))
            self.pick_btns[k] = b
            act_row.addWidget(b)
        act_row.addStretch(1)
        act_row.addWidget(self.counter_lab)
        root.addLayout(act_row)

        # 快捷键提示行 + 状态行(Ctrl+Z 后写「已撤销」)
        hint_row = QHBoxLayout()
        self.hint_lab = QLabel(t(
            "1~5 打星(不跳) · 0 清星 · K 保留 · P 待定 · X 拒绝 · U 清除 · "
            "←→/回车/空格 切图 · Ctrl+Z 撤销 · Esc 结束",
            "1–5 rate (stays) · 0 clear · K keep · P pending · X reject · "
            "U clear · ←→/Enter/Space nav · Ctrl+Z undo · Esc finish"))
        self.hint_lab.setObjectName("Hint")
        hint_row.addWidget(self.hint_lab, 1)
        self.status_lab = QLabel("")
        self.status_lab.setObjectName("Hint")
        hint_row.addWidget(self.status_lab)
        root.addLayout(hint_row)

    def _build_summary(self) -> QWidget:
        """小结页: 本次改动统计 + 后续功能入口(替换大图位置)。"""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(48, 32, 48, 32)
        v.setSpacing(16)
        title = QLabel(t("过片结束", "Culling finished"))
        title.setStyleSheet("font-size:18px;font-weight:700;"
                            "background:transparent;")
        v.addWidget(title)
        self.sum_lab = QLabel("")
        self.sum_lab.setWordWrap(True)
        self.sum_lab.setStyleSheet("font-size:14px;background:transparent;")
        v.addWidget(self.sum_lab)
        v.addStretch(1)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        self.sum_share_btn = QPushButton(t("生成分享卡", "Create share cards"))
        self.sum_share_btn.setObjectName("Primary")
        self.sum_share_btn.clicked.connect(self._share_from_summary)
        grid.addWidget(self.sum_share_btn, 0, 0)
        self.sum_col_btn = QPushButton(t("加入作品集…", "Add to collection…"))
        self.sum_col_btn.clicked.connect(self._collect_from_summary)
        grid.addWidget(self.sum_col_btn, 0, 1)
        self.sum_exp_btn = QPushButton(t("导出…", "Export…"))
        self.sum_exp_btn.clicked.connect(self._export_from_summary)
        grid.addWidget(self.sum_exp_btn, 1, 0)
        self.sum_close_btn = QPushButton(t("关闭", "Close"))
        self.sum_close_btn.clicked.connect(self.accept)
        grid.addWidget(self.sum_close_btn, 1, 1)
        v.addLayout(grid)
        v.addStretch(1)
        return w

    def _install_keys(self):
        """快捷键(与查看器「选片」区同一套习惯): 打星(1~5/0)与清除标记(U)
        作用后留在当前张; K/P/X 打三态后按「自动前进」开关跳下一张;
        空格/回车(主键盘 Return 与小键盘 Enter)=切一张不改; Ctrl+Z 撤销;
        Esc=结束(小结页上=关闭)。按钮一律 setAutoDefault(False)+NoFocus,
        回车/空格不会被按钮吃掉; 小结页上 _ended 时 _step 直接返回。"""
        for k, fn in [("1", lambda: self._set_rating(1)),
                      ("2", lambda: self._set_rating(2)),
                      ("3", lambda: self._set_rating(3)),
                      ("4", lambda: self._set_rating(4)),
                      ("5", lambda: self._set_rating(5)),
                      ("0", lambda: self._set_rating(0)),
                      ("k", lambda: self._set_pick("keep")),
                      ("p", lambda: self._set_pick("pending")),
                      ("x", lambda: self._set_pick("reject")),
                      ("u", lambda: self._set_pick(""))]:
            QShortcut(QKeySequence(k), self, fn)
        QShortcut(QKeySequence(Qt.Key_Left), self, lambda: self._step(-1))
        QShortcut(QKeySequence(Qt.Key_Right), self, lambda: self._step(1))
        QShortcut(QKeySequence(Qt.Key_Space), self, lambda: self._step(1))
        QShortcut(QKeySequence(Qt.Key_Return), self, lambda: self._step(1))
        QShortcut(QKeySequence(Qt.Key_Enter), self, lambda: self._step(1))
        QShortcut(QKeySequence("Ctrl+Z"), self, self._undo)
        QShortcut(QKeySequence(Qt.Key_Escape), self, self._esc)

    # ---------- 数据 ----------
    def _cur_id(self) -> int | None:
        if 0 <= self._idx < len(self._scope_ids):
            return self._scope_ids[self._idx]
        return None

    def _in_scope(self, pid: int) -> bool:
        """范围: 0全部; 1未处理(未评星且未标记); 2待定。"""
        if self._scope == 0:
            return True
        r = self.lib.conn.execute(
            "SELECT rating, pick FROM photos WHERE id=?", (pid,)).fetchone()
        if not r:
            return False
        if self._scope == 2:
            return (r["pick"] or "") == "pending"
        return not (int(r["rating"] or 0) or (r["pick"] or ""))

    def _rebuild_scope(self):
        self._scope_ids = [pid for pid in self._ids if self._in_scope(pid)]
        self._idx = 0               # 切换范围后回到第一张
        self._reload()

    def _reload(self):
        """刷新当前照片: 大图/占位、顶部行、按钮态、计数行。"""
        pid = self._cur_id()
        n = len(self._scope_ids)
        if pid is None:
            self.pos_lab.setText(t(f"第 0 / {n}", f"0 / {n}"))
            self.sp_lab.setText("")
            self.conf_lab.setText("")
            self._cur_photo = None
            self.view.set_placeholder(t("这个范围里没有照片",
                                        "No photos in this scope"))
            self._sync_mark_ui()
            self._sync_counter()
            return
        self.pos_lab.setText(t(f"第 {self._idx + 1} / {n}",
                               f"{self._idx + 1} / {n}"))
        photo, recs = self.lib.photo_detail(pid)
        self._cur_photo = photo
        if photo is None:
            self.sp_lab.setText("")
            self.conf_lab.setText("")
            self.view.set_placeholder(t("照片已不在库中",
                                        "Photo is no longer in the library"))
            self._sync_mark_ui()
            self._sync_counter()
            return
        rec = recs[0] if recs else None
        if rec is not None:
            self.sp_lab.setText(sname(rec["cn"], rec["en"]))
            conf = rec.get("confidence") or 0
            self.conf_lab.setText(t(f"识别把握 {conf * 100:.0f}%",
                                    f"Confidence {conf * 100:.0f}%"))
        else:
            self.sp_lab.setText(t("尚未识别", "Not identified yet"))
            self.conf_lab.setText("")
        missing = not Path(photo["path"]).exists()
        if photo.get("is_video"):
            self.view.set_image("")
            self.view.set_placeholder(t("视频请在查看器里播放",
                                        "Play videos in the photo viewer"))
        elif missing:
            self.view.set_image("")
            self.view.set_placeholder(t("原图不在这台电脑上，看不了大图",
                                        "Original file not on this computer"))
        else:
            self.view.set_placeholder(None)
            self.view.set_image(photo["path"])
        self._sync_mark_ui()
        self._sync_counter()

    def _sync_mark_ui(self):
        """星级/三态按钮的选中态与配色(照查看器 _sync_pick_ui 的写法)。"""
        photo = self._cur_photo or {}
        rating = int(photo.get("rating") or 0)
        pick = photo.get("pick") or ""
        for i, b in enumerate(self.star_btns, 1):
            b.blockSignals(True)
            b.setChecked(i <= rating)
            b.blockSignals(False)
        for k, b in self.pick_btns.items():
            b.blockSignals(True)
            b.setChecked(k == pick)
            b.blockSignals(False)
            if not b.isCheckable():
                # 「清除 (U)」: 永远中性描边, 不做选中高亮(不会卡蓝色)
                b.setStyleSheet(
                    "QPushButton{background:transparent;"
                    "border:1px solid %s;border-radius:8px;"
                    "padding:3px 8px;}" % theme.SEP)
                continue
            on = getattr(theme, PICK_ON.get(k, "BLUE"))
            b.setStyleSheet(
                "QPushButton{background:transparent;border:1px solid %s;"
                "border-radius:8px;padding:3px 8px;}"
                "QPushButton:checked{color:white;background:%s;"
                "border:1px solid %s;}" % (theme.SEP, on, on))

    # ---------- 写入(一律先 MarkUndo 入栈) ----------
    def _set_rating(self, n: int):
        """打星(1~5)或清星(0): 只写库与刷新, 不自动前进——留在当前张,
        方便继续打保留/待定/拒绝(按 K/P/X 或回车/空格再走)。"""
        if self._ended or self._cur_photo is None:
            return
        pid = self._cur_id()
        MarkUndo.get(self.lib).push_rating([pid], n)
        # WP-R 统一入口: 开关打开时顺带把星级写回照片文件
        rating_sync.set_rating(self.lib, [pid], n)
        self._rating_ops.setdefault(pid, []).append(n)
        self._cur_photo["rating"] = n
        self._after_mark(advance=False)

    def _set_pick(self, pick: str):
        """打三态(keep/pending/reject)或清除("")。打上三态后按「自动前进」
        开关跳下一张; 清除(U)留在当前张, 方便重新标记。"""
        if self._ended or self._cur_photo is None:
            return
        pid = self._cur_id()
        MarkUndo.get(self.lib).push_pick([pid], pick)
        self.lib.set_pick([pid], pick)   # 不传备注: 批量打三态不清已有备注
        self._pick_ops.setdefault(pid, []).append(pick)
        self._cur_photo["pick"] = pick
        self._after_mark(advance=bool(pick))

    def _after_mark(self, advance: bool):
        """刷新按钮态与计数; advance 为真且「自动前进」开着才跳下一张。"""
        self._sync_mark_ui()
        self._sync_counter()
        if advance and self.chk_auto.isChecked():
            self._advance()

    # ---------- 前进/后退 ----------
    def _is_done(self, pid: int) -> bool:
        r = self.lib.conn.execute(
            "SELECT rating, pick FROM photos WHERE id=?", (pid,)).fetchone()
        return bool(r) and bool(int(r["rating"] or 0) or (r["pick"] or ""))

    def _advance(self):
        """自动前进: 「跳过已处理」开着时跳过已有星级或已有标记的照片;
        后面没有照片了就结束本次过片。"""
        j = self._idx + 1
        if self.chk_skip.isChecked():
            lst = self._scope_ids
            while j < len(lst) and self._is_done(lst[j]):
                j += 1
        if j >= len(self._scope_ids):
            self._finish()
            return
        self._idx = j
        self._reload()

    def _step(self, delta: int):
        """←/→/空格/回车: 前进或后退一张(不改库); 退到头不动,
        走过末尾=结束。"""
        if self._ended:
            return
        j = self._idx + delta
        if j < 0:
            return
        if j >= len(self._scope_ids):
            self._finish()
            return
        self._idx = j
        self._reload()

    # ---------- 撤销 ----------
    def _undo(self):
        """Ctrl+Z: 直接 undo() 并刷新大图与计数(状态行写「已撤销」,
        不弹通知)。撤销的可能不是本会话的改动(栈与时间线共用)。"""
        if self._ended:
            return
        ent = MarkUndo.get(self.lib).undo()
        if not ent:
            return
        if ent.get("ok") is False:
            self.status_lab.setText(t("撤销失败：未修改任何记录",
                                       "Undo failed: nothing changed"))
            self._status_timer.start(2000)
            return
        ops = self._rating_ops if ent["kind"] == "rating" else self._pick_ops
        for pid in ent["ids"]:
            lst = ops.get(pid)
            if lst:
                lst.pop()
                if not lst:
                    ops.pop(pid, None)
        self.status_lab.setText(t("已撤销", "Undone"))
        self._status_timer.start(2000)
        self._reload()

    def _clear_status(self):
        self.status_lab.setText("")

    # ---------- 计数 ----------
    def _final_pick(self, pid: int) -> str | None:
        lst = self._pick_ops.get(pid)
        return lst[-1] if lst else None

    def _final_rating(self, pid: int) -> int | None:
        lst = self._rating_ops.get(pid)
        return lst[-1] if lst else None

    def _counts(self) -> dict:
        """本次会话内的改动计数(按每张照片会话内的最终值)。"""
        pids = set(self._pick_ops) | set(self._rating_ops)
        picks = [self._final_pick(p) for p in pids]
        rates = [self._final_rating(p) for p in pids]
        return {
            "m": len(pids),
            "a": sum(1 for p in picks if p == "keep"),
            "b": sum(1 for p in picks if p == "pending"),
            "c": sum(1 for p in picks if p == "reject"),
            "d": sum(1 for r in rates if r is not None and r >= 1),
        }

    def _sync_counter(self):
        c = self._counts()
        self.counter_lab.setText(t(
            f"已处理 {c['m']} · 保留 {c['a']} · 待定 {c['b']} · 拒绝 {c['c']}",
            f"Done {c['m']} · Keep {c['a']} · Pending {c['b']} · "
            f"Reject {c['c']}"))

    # ---------- 结束与小结 ----------
    def _esc(self):
        if self._ended:
            self.accept()
        else:
            self._finish()

    def _finish(self):
        """结束本次过片: 有改动→大图位置换小结; 没有改动→直接关闭。"""
        if not any(self._pick_ops) and not any(self._rating_ops):
            self.reject()
            return
        c = self._counts()
        self.sum_lab.setText(t(
            f"本次：保留 {c['a']} · 待定 {c['b']} · 拒绝 {c['c']} · "
            f"打星 {c['d']}",
            f"This session: keep {c['a']} · pending {c['b']} · "
            f"reject {c['c']} · rated {c['d']}"))
        # 「生成分享卡」= 本次保留与 ★4+ 的照片
        ids = self._share_ids()
        self.sum_share_btn.setEnabled(bool(ids))
        self.sum_share_btn.setToolTip("" if ids else t(
            "本次没有保留或 ★4+ 的照片", "No kept or 4★+ photos this session"))
        # 「加入作品集…」没有独立路径: 没传 handler 就隐藏按钮
        self.sum_col_btn.setVisible("collection" in self._handlers)
        self._ended = True
        self.stack.setCurrentIndex(1)

    def _share_ids(self) -> list[int]:
        return [pid for pid in self._ids
                if self._final_pick(pid) == "keep"
                or (self._final_rating(pid) or 0) >= 4]

    def _kept_ids(self) -> list[int]:
        return [pid for pid in self._ids if self._final_pick(pid) == "keep"]

    def _share_from_summary(self):
        ids = self._share_ids()
        h = self._handlers.get("share")
        if h is not None:
            h(ids)              # 调用方接手; 过片对话框不关闭
            return
        from .batch_share_dialog import BatchShareDialog
        BatchShareDialog(self.lib, self.win, photo_ids=ids).exec()

    def _collect_from_summary(self):
        h = self._handlers.get("collection")
        if h is None:
            return              # 无独立路径时按钮已隐藏, 防御一下
        h(self._kept_ids())

    def _export_from_summary(self):
        h = self._handlers.get("export")
        if h is not None:
            h(self._kept_ids())     # 交给调用方(与「仅保留」同一批照片)
            return
        from .export_dialog import ExportDialog
        ExportDialog(self.lib, self.win).exec()   # 向导不支持选片预设: 只打开

    # ---------- 控件回调 ----------
    def _auto_preselect(self):
        """自动预选: 打开 AutoCullDialog; 应用后重读范围(当前范围选择
        保留), 状态行提示 2 秒。已进小结页后不再打开。"""
        if self._ended:
            return
        from .auto_cull_dialog import AutoCullDialog
        dlg = AutoCullDialog(self.lib, self.win, list(self._ids), self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._rebuild_scope()      # 保留 _scope: 只重过滤+回到第一张
            ap = (getattr(dlg, "plan", None) or {}).get("applied") or {}
            parts = [t(f"保留 {ap.get('keep', 0)}",
                       f"keep {ap.get('keep', 0)}")]
            if ap.get("pending"):
                parts.append(t(f"待定 {ap['pending']}",
                               f"pending {ap['pending']}"))
            if ap.get("reject"):
                parts.append(t(f"不要 {ap['reject']}",
                               f"drop {ap['reject']}"))
            summary = t(" · ", " · ").join(parts)
            self.status_lab.setText(t(
                f"自动预选已应用：{summary}（可 Ctrl+Z 撤销）",
                f"Auto preselect applied: {summary} (Ctrl+Z to undo)"))
            self._status_timer.start(2000)

    def _auto_toggled(self, on: bool):
        self._auto_adv = bool(on)

    def _skip_toggled(self, on: bool):
        self._skip_done = bool(on)

    def _scope_changed(self, idx: int):
        if self._ended:
            return
        data = self.scope_combo.itemData(idx)
        self._scope = int(data or 0)
        self._rebuild_scope()

    # ---------- 收尾 ----------
    def done(self, r):
        """记住常规尺寸与是否最大化(prefs, 键 cull_dialog): 最大化时存
        normalGeometry(还原后的尺寸), 存不到就用打开时的常规尺寸兜底。"""
        try:
            g = self.normalGeometry() if self.isMaximized() else self.geometry()
            w, h = g.width(), g.height()
            if w < 640 or h < 440:
                w, h = self._normal_w, self._normal_h   # 打开时的常规尺寸
            if w < 640 or h < 440:
                w, h = self.width(), self.height()
            prefs.remember(self.lib, "cull_dialog",
                           {"w": int(w), "h": int(h),
                            "max": bool(self.isMaximized())})
        except Exception:
            pass                # 设置表异常不拦关闭
        super().done(r)

    # P1-18: 单例复用刷新契约
    def set_on_closed(self, cb):
        self._on_closed_cb = cb

    def _emit_closed(self, result=0):
        cb = getattr(self, "_on_closed_cb", None)
        if callable(cb):
            cb(result)

    def reopen(self, photo_ids, handlers=None, on_closed=None):
        if on_closed is not None:
            self._on_closed_cb = on_closed
        self._handlers = handlers or {}
        self._ids = [int(i) for i in (photo_ids or [])]
        self._scope_ids = []
        self._idx = 0
        self._scope = 0
        self._ended = False
        self._cur_photo = None
        self._pick_ops = {}
        self._rating_ops = {}
        try:
            self.scope_combo.blockSignals(True)
            self.scope_combo.setCurrentIndex(0)
            self.scope_combo.blockSignals(False)
        except Exception:
            pass
        try:
            self.stack.setCurrentIndex(0)
            self.status_lab.setText("")
            self._status_timer.stop()
        except Exception:
            pass
        self._rebuild_scope()


def open_cull_dialog(lib, win, photo_ids, *, owner=None, handlers=None,
                     on_closed=None):
    """打开/复用非模态过片窗口（单实例；重复打开刷新完整上下文/回调/显示）。"""
    from .window_registry import get_window_registry
    from PySide6.QtWidgets import QWidget
    reg = get_window_registry()
    cls = globals()["CullDialog"]
    if reg.has("cull"):
        ex = reg.get("cull")
        if hasattr(ex, "set_on_closed"):
            ex.set_on_closed(on_closed)
        else:
            try:
                ex._on_closed_cb = on_closed
            except Exception:
                pass
        if hasattr(ex, "reopen"):
            ex.reopen(photo_ids, handlers=handlers)
        reg.present(ex)
        return ex
    dlg = cls(lib, win, photo_ids, parent=win, handlers=handlers)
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
    return reg.open("cull", lambda: dlg, owner=owner or win, category="A")
