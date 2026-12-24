# -*- coding: utf-8 -*-
"""过片模式(TL3, 2026-12-14; R3 双轴改版 2026-12-23): 逐张看大图、打
星级/标记后按范围的目标轴决定是否自动前进。

两条轴(数据语义不变, 全部由现有字段派生): 评星轴 R(未评星→已评星)与
保留轴 P(未决定→已保留/待定/拒绝)。范围下拉四项取代旧的 全部/未处理/
待定: 「全部」=给每张做出保留决定(完成=pick≠''); 「未评星」=补星级
(完成=rating>0); 「未决定」=做保留决定(完成=pick≠''); 「待定」=把待定
定下来(完成=pick∈{keep,reject})。

一条前进规则: 某个写入动作使当前照片在当前范围的目标轴上「由未完成
变为已完成」且「完成后自动前进」勾着 → 前进(勾着「跳过已完成」就跳过
已完成的)。清除类动作(0 清星、U 清除)永不前进; ←→/空格/回车手动切图
永不跳过。打星只在「未评星」范围前进, 其余范围留在当前张。

顶部一行右侧显示队列进度(目标轴完成了多少); 下拉四项带实时张数; 底部
动作行右端是本次计数(打星 d · 保留 a · 待定 b · 拒绝 c)。走到末尾出
小结(7.10): 标题/两行统计/跳过行/「继续处理 X (N)」按钮(小结页与占位
页共用, 切到还有剩余的其它范围, 本次计数延续); 撤销(Ctrl+Z)浏览中与
小结页都可用, 状态行写「已撤销：{标签}（N 张）」。

会话内保存一份内存快照 self._st[pid]=(rating,pick), 范围/完成/计数都
读快照, 不逐张查库; 快照只是缓存、库才是准绳——三个刷新点(7.3)直接
读库: 显示当前张(_reload 用 photo_detail 覆盖)、回到对话框
(_on_reactivate)、自动前进跳人时(_advance 复核跳过段)。

窗口带最小化/最大化按钮, 尺寸与最大化状态用 prefs 记忆(键 cull_dialog);
写入一律先 MarkUndo 入栈, 星级走 rating_sync.set_rating(开关打开时写回
文件); 结束时本次没有改动直接关闭。快捷键: 1~5、0、K、P、X、U、←/→、
空格/回车(主键盘与小键盘)=切一张不改、Ctrl+Z 撤销、Esc=结束。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame,
                               QHBoxLayout, QLabel, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import theme
from ..core import prefs, rating_sync
from ..core.mark_undo import MarkUndo
from ..i18n import sname, t
from ..theme.widgets import make_empty_state, make_star_bar, pick_button_style
from .viewer import ZoomableView

PICK_ON = {"keep": "GREEN", "pending": "ORANGE", "reject": "RED"}

# 范围(7.3): data 值 0~3 与下拉/小结/占位共用的名字
SCOPE_NAMES = {0: ("全部", "All"), 1: ("未评星", "Unrated"),
               2: ("未决定", "Undecided"), 3: ("待定", "Pending")}


def _ids_fingerprint(ids) -> str:
    """P1-10: 打开列表指纹（按照片 id 集合，顺序/重复不影响）——用于判断
    重开的是否同一批照片，从而恢复范围/开关/位置。"""
    import hashlib
    uniq = sorted({int(i) for i in (ids or [])})
    return hashlib.sha1(",".join(map(str, uniq)).encode("ascii")).hexdigest()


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
        self._st: dict[int, tuple[int, str]] = {}  # 快照 pid -> (rating, pick)
        self._idx = 0
        self._scope = 0            # 0全部 1未评星 2未决定 3待定
        self._auto_adv = True
        self._skip_done = True
        self._ended = False        # 已进小结页
        self._cur_photo: dict | None = None
        self._pick_ops: dict[int, list] = {}    # 会话内依次打上的标记
        self._rating_ops: dict[int, list] = {}  # 会话内依次打上的星级
        # P1-10: 打开列表指纹 + 持久化的范围/开关/位置（键 cull_dialog，与
        # 窗口尺寸同键；仅同一批照片才恢复，换批用默认值）。
        self._fp = _ids_fingerprint(self._ids)
        self._resume_pid: int | None = None
        self._resumed = False
        m = prefs.recall(lib, "cull_dialog")
        if self._ids and m.get("fp") == self._fp:
            try:
                saved_scope = int(m.get("scope", 0))
            except (TypeError, ValueError):
                saved_scope = 0
            if saved_scope in SCOPE_NAMES:
                self._scope = saved_scope
            self._auto_adv = bool(m.get("auto", True))
            self._skip_done = bool(m.get("skip", True))
            cur = m.get("cur_id")
            if cur is not None:
                try:
                    self._resume_pid = int(cur)
                except (TypeError, ValueError):
                    self._resume_pid = None
            self._resumed = (self._resume_pid is not None
                             or self._scope != 0
                             or not self._auto_adv
                             or not self._skip_done)
        self._build_ui()
        self._install_keys()
        self._rebuild_scope(resume_pid=self._resume_pid if self._resumed
                            else None)
        # 窗口大小/最大化接着上次(prefs.recall/recall, 键 cull_dialog);
        # 首次打开(没存过尺寸)用约 90% 可用桌面, 并直接最大化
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
        self._status_timer = QTimer(self)   # 状态行「已撤销…」3 秒后清掉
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

        # 顶部一行: 第 i / n + 鸟种名 + 识别把握 + (右端)队列进度
        top = QHBoxLayout()
        top.setSpacing(12)
        self.pos_lab = QLabel("")
        self.pos_lab.setStyleSheet(f"font-size:15px;font-weight:600;"
                                   "background:transparent;")
        top.addWidget(self.pos_lab)
        self.sp_lab = QLabel("")
        self.sp_lab.setStyleSheet(f"color:{theme.LABEL};font-size:15px;"
                                  "font-weight:600;background:transparent;")
        top.addWidget(self.sp_lab)
        self.conf_lab = QLabel("")
        self.conf_lab.setStyleSheet(f"color:{theme.LABEL_2};font-size:13px;"
                                    "background:transparent;")
        top.addWidget(self.conf_lab)
        top.addStretch(1)
        # 队列进度(R3, 7.7): 当前范围目标轴完成了多少, 与位置并列
        self.progress_lab = QLabel("")
        self.progress_lab.setObjectName("Hint")
        self.progress_lab.setAlignment(Qt.AlignmentFlag.AlignRight
                                       | Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self.progress_lab)
        root.addLayout(top)

        # 开关与范围
        ctl = QHBoxLayout()
        ctl.setSpacing(14)
        self.chk_auto = QCheckBox(t("完成后自动前进",
                                    "Auto-advance when done"))
        self.chk_auto.setChecked(self._auto_adv)
        self.chk_auto.toggled.connect(self._auto_toggled)
        ctl.addWidget(self.chk_auto)
        self.chk_skip = QCheckBox(t("跳过已完成", "Skip completed"))
        self.chk_skip.setChecked(self._skip_done)
        self.chk_skip.toggled.connect(self._skip_toggled)
        ctl.addWidget(self.chk_skip)
        ctl.addWidget(QLabel(t("范围", "Scope")))
        self.scope_combo = QComboBox()
        for data, tip in (
                (0, ("这批里的全部照片", "Every photo in this batch")),
                (1, ("还没有星级的照片", "Photos without a star rating")),
                (2, ("还没有保留/待定/拒绝决定的照片",
                     "Photos with no keep/pending/reject decision yet")),
                (3, ("标了待定、还没定下来的照片",
                     "Photos marked pending and not yet decided"))):
            zh, en = SCOPE_NAMES[data]
            self.scope_combo.addItem(t(f"{zh} · 0", f"{en} · 0"), data)
            self.scope_combo.setItemData(
                self.scope_combo.count() - 1, t(*tip),
                Qt.ItemDataRole.ToolTipRole)
        scope_idx = self.scope_combo.findData(self._scope)
        self.scope_combo.setCurrentIndex(scope_idx if scope_idx >= 0 else 0)
        self.scope_combo.currentIndexChanged.connect(self._scope_changed)
        # activated: 小结页上重选「同一个」范围也要生效(currentIndexChanged
        # 只在变化时发); 两个信号都进 _scope_changed, 同选择会去重
        self.scope_combo.activated.connect(self._scope_changed)
        ctl.addWidget(self.scope_combo)
        # P1-10: 同一批照片重开默认继续上次；这里提供显式「从头开始」入口
        # （重置范围/开关/位置并清空本次计数），仅恢复过状态时显示。
        self.restart_btn = QPushButton(t("从头开始", "Start over"))
        self.restart_btn.setAutoDefault(False)
        self.restart_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.restart_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.restart_btn.setToolTip(t(
            "重置范围为「全部」、打开「自动前进/跳过已完成」，并从第 1 张"
            "重新开始（清空本次会话计数）",
            "Reset the scope to All, turn auto-advance/skip-completed on, "
            "and start again from the first photo (clears this session's "
            "counts)"))
        self.restart_btn.setVisible(self._resumed)
        self.restart_btn.clicked.connect(self._restart_from_beginning)
        ctl.addWidget(self.restart_btn)
        ctl.addStretch(1)
        # 自动预选(2026-12-15): 只给建议、等你确认——完全相同组取最早导入,
        # 画面相似组按 星级→AI美学→拍摄时间 建议保留一张, 见 auto_cull_dialog
        self.btn_auto = QPushButton(t("自动预选…", "Auto preselect…"))
        self.btn_auto.setAutoDefault(False)
        self.btn_auto.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_auto.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_auto.setToolTip(t(
            "自动预选只给建议、等你确认：完全相同的文件建议保留最早导入的一张、"
            "其余标「不要」；画面相似的一组只建议保留一张（星级 → AI 美学 → "
            "拍摄时间），其余留给你决定。只改选片状态，不动星级；应用后可 "
            "Ctrl+Z 一次还原",
            "Auto preselect only suggests — you confirm: identical files keep "
            "the earliest imported one and mark the rest “Drop”; a "
            "similar-looking group suggests one keeper (stars → AI "
            "aesthetic → time) and leaves the rest to you. Only pick "
            "marks change, never your stars; Ctrl+Z undoes the whole batch"))
        self.btn_auto.clicked.connect(self._auto_preselect)
        ctl.addWidget(self.btn_auto)
        root.addLayout(ctl)

        # 中部: 大图(可缩放) ⇄ 小结页 / 「都已完成」占位页
        self.stack = QStackedWidget()
        self.view = ZoomableView()
        self.stack.addWidget(self.view)
        self.stack.addWidget(self._build_summary())
        self.stack.addWidget(self._build_done_page())
        root.addWidget(self.stack, 1)

        # 底部动作行(紧凑一行, 给大图留更多空间): 星级 | 建议星 | 三态,
        # 右端本次计数。「清除 (U)」不做选中态(永不填充高亮)。
        # 动作行与提示行各自包一个容器, 小结页整体显隐(7.10)。
        self.counter_lab = QLabel("")       # 本次：打星 d · 保留 a · 待定 b · 拒绝 c
        self.counter_lab.setObjectName("Hint")
        # 文字在标签内右下对齐: 网格项不带水平对齐才能横向填满伸展列
        # (一带对齐 Qt 就只给 sizeHint 宽, 计数会被折行), 右对齐交给标签自身
        self.counter_lab.setAlignment(Qt.AlignmentFlag.AlignRight
                                      | Qt.AlignmentFlag.AlignVCenter)
        # 折行仅作极端窄宽度的兜底: 布局用网格, 计数行放得下就与按钮同
        # 行右对齐单行(_sync_counter_layout), 放不下整体挪到自己的一行
        # 右对齐, 不挤按钮也不裁字(见 _sync_counter_layout 注释)
        self.counter_lab.setWordWrap(True)
        # 网格布局(批次2修正二): 第 0 行 = 各按钮, 第 1 行 = 计数独立行。
        # 计数放第 0 行末列(该列 stretch=1 吃掉多余宽度, 计数右对齐)或
        # 第 1 行跨全列右对齐, 由 _sync_counter_layout 按可用宽度切换。
        from PySide6.QtWidgets import QGridLayout
        self._act_grid = QGridLayout()
        self._act_grid.setContentsMargins(0, 0, 0, 0)
        self._act_grid.setHorizontalSpacing(4)
        self._act_grid.setVerticalSpacing(2)
        # C-21: 星按钮左侧「星级」12px 小标题, 与「建议星」对称
        star_tag = QLabel(t("星级", "Stars"))
        star_tag.setStyleSheet(f"color:{theme.LABEL_2};font-size:12px;"
                               "background:transparent;")
        # 星条(K2): 5 个 #StarBtn + 清星, 与查看器/对比共用同一构件
        self.star_bar, self.star_btns, self.star_clear = make_star_bar(
            self, self._set_rating)
        star_bar = self.star_bar
        # 建议星(SuperPicky V2, D8): 星级旁灰色, 不写 rating; 采纳只写 1–3★
        self.auto_star_lab = QLabel("")
        self.auto_star_lab.setStyleSheet(
            f"font-size:12px;color:{theme.LABEL_2};"
            "background:transparent;")
        # 「采纳建议」固定占位(5.4-d): 按钮在固定宽度容器里 setVisible,
        # 出现/消失时右侧的分隔线与三态按钮不横移
        self.adopt_btn = QPushButton(t("采纳建议", "Adopt"))
        self.adopt_btn.setAutoDefault(False)
        self.adopt_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.adopt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.adopt_btn.setToolTip(t(
            "一键采纳本张建议星（只采纳 1–3★，0/无鸟不写；不覆盖人工星）",
            "Adopt this photo's suggested stars (only 1–3★; never overwrites "
            "a manual rating)"))
        self.adopt_btn.setVisible(False)
        self.adopt_btn.clicked.connect(self._adopt_auto_rating)
        self.adopt_slot = QWidget(self)
        adopt_lay = QHBoxLayout(self.adopt_slot)
        adopt_lay.setContentsMargins(0, 0, 0, 0)
        adopt_lay.addWidget(self.adopt_btn)
        self._sync_adopt_slot()

        sep = QFrame()                      # 星级 | 三态 的细分隔线
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet(f"color:{theme.SEP};background:{theme.SEP};"
                          "max-width:1px;border:none;")

        self.pick_btns = {}
        pick_labs = [("keep", t("保留 (K)", "Keep (K)")),
                     ("pending", t("待定 (P)", "Pending (P)")),
                     ("reject", t("拒绝 (X)", "Reject (X)")),
                     ("", t("清除 (U)", "Clear (U)"))]
        for k, lab in pick_labs:
            b = QPushButton(lab)
            b.setCheckable(bool(k))   # 「清除 (U)」不选中: 不卡高亮(K1)
            b.setAutoDefault(False)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, _k=k: self._set_pick(_k))
            self.pick_btns[k] = b
        # 第 0 行: 9 个控件; 列 5 是分隔线后的 10px 间隔列(空, 设最小宽)
        self._act_row_items = [star_tag, star_bar, self.auto_star_lab,
                               self.adopt_slot, sep]
        self._act_row_items += [self.pick_btns[k] for k, _l in pick_labs]
        item_cols = (0, 1, 2, 3, 4, 6, 7, 8, 9)
        for wgt, col in zip(self._act_row_items, item_cols):
            self._act_grid.addWidget(wgt, 0, col, Qt.AlignmentFlag.AlignVCenter)
        self._counter_col = 10              # 间隔列之后的伸展列
        self._act_grid.setColumnMinimumWidth(5, 10)
        self._act_grid.setColumnStretch(self._counter_col, 1)
        self._counter_own_row = None
        self._act_grid.addWidget(self.counter_lab, 0, self._counter_col,
                                 Qt.AlignmentFlag.AlignRight
                                 | Qt.AlignmentFlag.AlignVCenter)
        self.act_row_w = QWidget(self)      # 动作行容器(小结页整体隐藏)
        self.act_row_w.setLayout(self._act_grid)
        root.addWidget(self.act_row_w)

        # 快捷键提示行 + 状态行(Ctrl+Z 后写「已撤销：…」)
        hint_row = QHBoxLayout()
        self._hint_browse = t(
            "1~5 打星 · 0 清星 · K 保留 · P 待定 · X 拒绝 · U 清除 · "
            "←→/回车/空格 切图 · Ctrl+Z 撤销 · Esc 结束",
            "1–5 rate · 0 clear · K keep · P pending · X reject · "
            "U clear · ←→/Enter/Space nav · Ctrl+Z undo · Esc finish")
        self._hint_ended = t("Ctrl+Z 撤销上一步 · Esc 关闭",
                             "Ctrl+Z undo last step · Esc close")
        self.hint_lab = QLabel(self._hint_browse)
        self.hint_lab.setObjectName("Hint")
        hint_row.addWidget(self.hint_lab, 1)
        self.status_lab = QLabel("")
        self.status_lab.setObjectName("Hint")
        hint_row.addWidget(self.status_lab)
        self.hint_row_w = QWidget(self)     # 提示行容器
        self.hint_row_w.setLayout(hint_row)
        root.addWidget(self.hint_row_w)

    def _act_item_width(self, wgt) -> int:
        """动作行第 0 行各控件的有效占宽(决策用): sizeHint 对两个控件会
        失真——auto_star_lab 空文本时 hint≈6(有文字后 70+), adopt_slot
        子按钮隐藏时 hint=0 但按 5.4-d 固定宽恒占位。"""
        hint = wgt.sizeHint().width()
        if wgt is self.auto_star_lab:
            hint = max(hint, self.auto_star_lab.fontMetrics()
                       .horizontalAdvance(self.auto_star_lab.text()) + 8)
        if wgt is self.adopt_slot:
            hint = max(hint, self.adopt_btn.sizeHint().width())
        return max(hint, wgt.minimumSizeHint().width())

    def _sync_counter_layout(self):
        """按可用宽度决定「本次：…」计数的位置(A, 批次2验收修正二):
        · 第 0 行按钮宽度 + 计数单行宽度 ≤ 动作行可用宽度 → 计数留在
          第 0 行末列(伸展列)右对齐——单行, 与按钮同行;
        · 放不下 → 计数整体挪到第 1 行跨全列右对齐——仍是单行, 且按钮
          不被挤瘪(伸展列吃掉多余宽, 各按钮保持自己的 sizeHint)。
        在 resizeEvent / _sync_counter / 语言与 DPI 变化时重判。
        可用宽度用 self.width()-32(根布局左右边距 16×2)而不是子控件
        当前宽度——resizeEvent 阶段子控件还没按新尺寸重排, 拿旧值会在
        放大窗口时把计数留在独立行。"""
        grid = getattr(self, "_act_grid", None)
        if grid is None:
            return
        text = self.counter_lab.text()
        need = (self.counter_lab.fontMetrics().horizontalAdvance(text) + 8
                if text else 0)
        row_w = 0
        for wgt in self._act_row_items:
            wgt.ensurePolished()   # QSS 内边距影响 sizeHint, 先打磨再量
            row_w += self._act_item_width(wgt)
        row_w += 4 * (len(self._act_row_items) + 1) + 10   # 间距 + 间隔列
        avail = max(self.width() - 32, 10)
        own_row = row_w + need > avail
        if own_row != self._counter_own_row:
            self._act_grid.removeWidget(self.counter_lab)
            # 只带 AlignVCenter: 横向填满单元格(伸展列/跨全列), 纵向居中;
            # 带水平对齐会让 Qt 不再横向拉伸, 计数宽度缩回 sizeHint 被折行
            v = Qt.AlignmentFlag.AlignVCenter
            if own_row:
                self._act_grid.addWidget(
                    self.counter_lab, 1, 0, 1, self._counter_col + 1, v)
            else:
                self._act_grid.addWidget(
                    self.counter_lab, 0, self._counter_col, v)
            self._counter_own_row = own_row

    def resizeEvent(self, ev):
        self._sync_counter_layout()
        super().resizeEvent(ev)

    def _build_summary(self) -> QWidget:
        """小结页(R3, 7.10): 标题 + 两行统计(±跳过行) + 「继续处理 X (N)」
        + 动作按钮行(右对齐)。进入时隐藏动作行、提示行换成撤销/关闭。"""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(48, 32, 48, 32)
        v.setSpacing(12)
        self.sum_title_lab = QLabel(t("过片结束", "Culling finished"))
        self.sum_title_lab.setStyleSheet(f"font-size:18px;font-weight:700;"
                                         "background:transparent;")
        v.addWidget(self.sum_title_lab)
        self.sum_lab = QLabel("")
        self.sum_lab.setWordWrap(True)
        self.sum_lab.setStyleSheet(f"font-size:14px;background:transparent;")
        v.addWidget(self.sum_lab)
        # 「继续处理 X (N)」(C-17): 另外三个范围还有剩余的各一个
        self.sum_cont_row = QHBoxLayout()
        self.sum_cont_row.setSpacing(10)
        self.sum_cont_row.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.sum_cont_btns: list[QPushButton] = []
        v.addLayout(self.sum_cont_row)
        v.addStretch(1)
        # 动作按钮行(右对齐, 「关闭」在最右)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch(1)
        self.sum_share_btn = QPushButton(t("生成分享卡", "Create share cards"))
        self.sum_share_btn.setObjectName("Primary")
        self.sum_share_btn.clicked.connect(self._share_from_summary)
        row.addWidget(self.sum_share_btn)
        self.sum_col_btn = QPushButton(t("加入作品集…", "Add to collection…"))
        self.sum_col_btn.clicked.connect(self._collect_from_summary)
        row.addWidget(self.sum_col_btn)
        self.sum_exp_btn = QPushButton(t("导出…", "Export…"))
        self.sum_exp_btn.clicked.connect(self._export_from_summary)
        row.addWidget(self.sum_exp_btn)
        self.sum_close_btn = QPushButton(t("关闭", "Close"))
        self.sum_close_btn.clicked.connect(self.accept)
        row.addWidget(self.sum_close_btn)
        v.addLayout(row)
        return w

    def _build_done_page(self) -> QWidget:
        """占位页(7.12 大图占位第二行): 没有当前照片时替换大图。目标轴
        对打开列表里所有照片真正完成 → 完成页; 本轴暂时为空但未全部完成
        (如待定照片被 U 清除回未决定)→ 空态。两态共用此控件与下方
        「继续处理 X (N)」按钮, 文案由 _set_placeholder_texts 切换。"""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(48, 32, 48, 32)
        v.setSpacing(12)
        v.addStretch(1)
        self.done_empty = make_empty_state(
            t("这个范围里的照片都已完成", "All done in this scope"),
            desc=t("取消勾选「跳过已完成」可以逐张再看",
                   "Uncheck “Skip completed” to review them one by one"),
            card=False)
        # make_empty_state 里标题标签在前、说明标签在后; 保存引用以便
        # 完成页/空态切换文案(无说明时空态会隐藏说明行)
        lay = self.done_empty.layout()
        self._ph_title = lay.itemAt(0).widget() if lay.count() > 0 else None
        self._ph_desc = lay.itemAt(1).widget() if lay.count() > 1 else None
        v.addWidget(self.done_empty, 0, Qt.AlignmentFlag.AlignHCenter)
        self.done_cont_row = QHBoxLayout()
        self.done_cont_row.setSpacing(10)
        self.done_cont_row.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.done_cont_btns: list[QPushButton] = []
        cont_wrap = QHBoxLayout()
        cont_wrap.addStretch(1)
        cont_wrap.addLayout(self.done_cont_row)
        cont_wrap.addStretch(1)
        v.addLayout(cont_wrap)
        v.addStretch(1)
        return w

    def _sync_adopt_slot(self):
        """「采纳建议」固定占位宽度(5.4-d): 取按钮 sizeHint, 语言/DPI
        变化时经 changeEvent 重算, 整行不因按钮出现/消失而横移。"""
        self.adopt_slot.setFixedWidth(self.adopt_btn.sizeHint().width())

    def _install_keys(self):
        """快捷键(与查看器「选片」区同一套习惯): 打星(1~5/0)与清除标记(U)
        走不走由范围目标轴决定(未评星范围打星前进, 其余留在当前张);
        K/P/X 打三态后按「完成后自动前进」与目标轴跳下一张; 空格/回车
        (主键盘 Return 与小键盘 Enter)=切一张不改、永不跳过; Ctrl+Z
        撤销(浏览中与小结页都可以); Esc=结束(小结页上=关闭)。按钮一律
        setAutoDefault(False)+NoFocus, 回车/空格不会被按钮吃掉。"""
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

    # ---------- 快照(7.3): 缓存 + 三个直读库的刷新点 ----------
    def _refresh_snapshot(self, pids: list[int] | None = None):
        """一条(批) SQL 重读 rating/pick 覆盖快照; pids=None 读整个打开
        列表(打开/重建范围/回到对话框), 否则只读给定的那一段。"""
        ids = list(self._ids if pids is None else pids)
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            qs = ",".join("?" * len(chunk))
            for r in self.lib.conn.execute(
                    f"SELECT id, rating, pick FROM photos WHERE id IN ({qs})",
                    chunk):
                self._st[int(r["id"])] = (int(r["rating"] or 0),
                                          r["pick"] or "")

    def _in_scope_of(self, pid: int, scope: int) -> bool:
        """pid 是否属于 scope 范围(读快照; 7.3)。"""
        st = self._st.get(pid)
        if st is None:
            return False
        r, p = st
        if scope == 0:
            return True
        if scope == 1:
            return r == 0
        if scope == 2:
            return p == ""
        return p == "pending"

    def _done_in(self, pid: int, scope: int) -> bool:
        """pid 在 scope 的目标轴上是否已完成(读快照; 7.3)。"""
        r, p = self._st.get(pid, (0, ""))
        if scope == 1:
            return r > 0
        if scope == 3:
            return p in ("keep", "reject")
        return p != ""              # 全部 / 未决定: 有保留决定即完成

    def _in_scope(self, pid: int) -> bool:
        return self._in_scope_of(pid, self._scope)

    def _done(self, pid: int) -> bool:
        return self._done_in(pid, self._scope)

    # ---------- 数据 ----------
    def _cur_id(self) -> int | None:
        if 0 <= self._idx < len(self._scope_ids):
            return self._scope_ids[self._idx]
        return None

    def _start_index(self) -> int:
        """进入定位(7.5): 「跳过已完成」勾着 → 第一张未完成; 否则第 1 张;
        全部已完成(或空范围)→ 返回 len(占位页/空占位)。"""
        if not self.chk_skip.isChecked():
            return 0
        for j, pid in enumerate(self._scope_ids):
            if not self._done(pid):
                return j
        return len(self._scope_ids)

    def _rebuild_scope(self, anchor: bool = False,
                       resume_pid: int | None = None):
        """重建范围(7.5 六个重建点共用): 重读快照 → 过滤 → 定位 → reload
        → 刷新下拉张数。anchor=True 且当前张仍是成员时停在当前张
        (重新激活/撤销); resume_pid 是 P1-10 重开恢复的位置（仍是成员时
        回到该张），否则按进入定位规则。"""
        self._refresh_snapshot()
        cur = self._cur_id()
        self._scope_ids = [pid for pid in self._ids if self._in_scope(pid)]
        if anchor and cur is not None and cur in self._scope_ids:
            self._idx = self._scope_ids.index(cur)
        elif resume_pid is not None and resume_pid in self._scope_ids:
            self._idx = self._scope_ids.index(resume_pid)
        else:
            self._idx = self._start_index()
        self._reload()
        self._sync_scope_counts()

    def _scope_complete(self) -> bool:
        """占位页完成判定(P0-3): 当前范围的目标轴是否对打开列表里所有
        照片都已真正完成——不是「队列空 + 本次见过成员」。例如「待定」
        范围按 U 清除后 pick="" 仍未决定, 不能算完成。"""
        if not self._ids:
            return False
        return all(self._done_in(pid, self._scope) for pid in self._ids)

    def _reload(self):
        """刷新当前照片: 大图/占位、顶部行、按钮态、进度、计数、tooltip。
        动作行/提示行的显隐也集中在这里按「有没有当前照片」切换
        (小结页自己的显隐仍由 _finish/_undo 管, _reload 不会在小结页上跑)。"""
        pid = self._cur_id()
        n = len(self._scope_ids)
        if pid is None:
            # 没有当前照片的页面(空态 / 都已完成占位): 位置留空, 隐藏
            # 动作行, 提示行换成与小结页相同的撤销/关闭
            self.pos_lab.setText("")
            self.sp_lab.setText("")
            self.conf_lab.setText("")
            self._cur_photo = None
            self.view.set_image("")
            self.view.set_placeholder(None)
            # 完成页只在目标轴对打开列表里所有照片真正完成时才显示;
            # 否则(如待定照片按 U 清除回未决定)是空态, 不能误报「都已完成」
            if self._scope_complete():
                self._show_done_page()
            else:
                self._show_empty_page()
            self.act_row_w.setVisible(False)
            self.hint_lab.setText(self._hint_ended)
            self._sync_mark_ui()
            self._sync_counter()
            self._sync_progress()
            self._sync_scope_tooltips()
            return
        self.act_row_w.setVisible(True)
        self.hint_lab.setText(self._hint_browse)
        self.stack.setCurrentIndex(0)
        self.view.set_placeholder(None)
        self.pos_lab.setText(t(f"第 {self._idx + 1} / {n}",
                               f"{self._idx + 1} / {n}"))
        photo, recs = self.lib.photo_detail(pid)
        self._cur_photo = photo
        # 刷新点1(7.3): 显示当前张时用库覆盖快照
        if photo is not None:
            self._st[pid] = (int(photo.get("rating") or 0),
                             photo.get("pick") or "")
        if photo is None:
            self.sp_lab.setText("")
            self.conf_lab.setText("")
            # 先清掉上一张的大图, 否则它还留在「照片已不在库中」药丸后面
            self.view.set_image("")
            self.view.set_placeholder(t("照片已不在库中",
                                        "Photo is no longer in the library"))
            self._sync_mark_ui()
            self._sync_counter()
            self._sync_progress()
            self._sync_scope_tooltips()
            return
        self._set_species_labels(recs)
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
        self._sync_progress()
        self._sync_scope_tooltips()

    def _set_species_labels(self, recs: list) -> None:
        """顶部一行的鸟种名 + 识别把握(_reload 与 _refresh_current 共用)。"""
        rec = recs[0] if recs else None
        if rec is not None:
            self.sp_lab.setText(sname(rec["cn"], rec["en"]))
            conf = rec.get("confidence") or 0
            self.conf_lab.setText(t(f"识别把握 {conf * 100:.0f}%",
                                    f"Confidence {conf * 100:.0f}%"))
        else:
            self.sp_lab.setText(t("尚未识别", "Not identified yet"))
            self.conf_lab.setText("")

    def _refresh_current(self):
        """回到对话框的轻量刷新(7.3 刷新点2): 当前 pid 不变且库里还取得到
        时, 只更新 _cur_photo/快照/顶部标签/位置/按钮态/进度/计数/tooltip——
        **不调 set_image**, 大图与用户缩放保持原样(原图很大时每次切回
        重解码既慢又会把缩放归 1)。当前张被删除/文件位置变了才转完整
        _reload()。"""
        pid = self._cur_id()
        if pid is None:
            return                      # 占位页上没有当前张可刷新
        photo, recs = self.lib.photo_detail(pid)
        if photo is None:
            self._reload()              # 当前张已被别处删除 → 完整重载
            return
        old = self._cur_photo or {}
        if old.get("path") != photo.get("path"):
            self._reload()              # 文件位置变了 → 完整重载
            return
        self._cur_photo = photo
        self._st[pid] = (int(photo.get("rating") or 0),
                         photo.get("pick") or "")
        # 队列成员可能已在重建点变化(未决定并入 E 等), 位置标签跟着刷新
        self.pos_lab.setText(t(f"第 {self._idx + 1} / {len(self._scope_ids)}",
                               f"{self._idx + 1} / {len(self._scope_ids)}"))
        self._set_species_labels(recs)
        self._sync_mark_ui()
        self._sync_counter()
        self._sync_progress()
        self._sync_scope_tooltips()

    def _empty_text(self) -> str:
        """空态文案(P1-2): 只说当前没有可处理的照片, 不把「本轴暂时为空」
        说成「整批已完成」。"""
        if not self._ids:
            return t("没有可过片的照片", "Nothing to cull")
        return t("当前没有待处理的照片",
                 "No photos to process right now")

    def _scope_remaining(self, scope: int) -> int:
        """scope 范围里还有多少没完成(按打开列表与快照; 「继续处理」用)。"""
        return sum(1 for pid in self._ids
                   if self._in_scope_of(pid, scope)
                   and not self._done_in(pid, scope))

    def _make_cont_buttons(self) -> list[QPushButton]:
        """「继续处理 X (N)」(C-17): 另外三个范围里剩余 > 0 的各一个,
        小结页与占位页共用。"""
        from PySide6.QtWidgets import QSizePolicy
        out: list[QPushButton] = []
        for s in (1, 2, 3):
            if s == self._scope:
                continue
            remain = self._scope_remaining(s)
            if remain <= 0:
                continue
            zh, en = SCOPE_NAMES[s]
            b = QPushButton(t(f"继续处理{zh} ({remain})",
                              f"Continue {en.lower()} ({remain})"))
            # Maximum: 只取 sizeHint 宽, 不被行布局拉成通栏大条
            b.setSizePolicy(QSizePolicy.Policy.Maximum,
                            QSizePolicy.Policy.Fixed)
            b._cont_scope = s
            b.clicked.connect(lambda _=False, _s=s: self._continue_scope(_s))
            out.append(b)
        return out

    @staticmethod
    def _fill_cont_row(row, holder: list, btns: list[QPushButton]):
        while holder:
            old = holder.pop()
            row.removeWidget(old)
            old.deleteLater()
        for b in btns:
            row.addWidget(b)
            holder.append(b)

    def _set_placeholder_texts(self, title: str, desc: str = ""):
        """完成页/空态共用占位页: 更新标题与说明; 无说明时隐藏说明行。"""
        if self._ph_title is not None:
            self._ph_title.setText(title)
        if self._ph_desc is not None:
            self._ph_desc.setText(desc)
            self._ph_desc.setVisible(bool(desc))

    def _show_done_page(self):
        """目标轴对打开列表里所有照片真正完成: 完成页 + 继续处理入口。"""
        self._set_placeholder_texts(
            t("这个范围里的照片都已完成", "All done in this scope"),
            t("取消勾选「跳过已完成」可以逐张再看",
              "Uncheck “Skip completed” to review them one by one"))
        self._fill_cont_row(self.done_cont_row, self.done_cont_btns,
                            self._make_cont_buttons())
        self.stack.setCurrentIndex(2)

    def _show_empty_page(self):
        """本轴暂时为空、但目标轴尚未对全部照片完成(如待定按 U 清除回
        未决定): 显示空态占位, 并给出与完成页一致的「继续处理 X (N)」
        入口(P0-3/P1-2)。"""
        btns = self._make_cont_buttons()
        desc = (t("可以从下面的入口继续处理其他范围",
                  "Continue with another scope below") if btns else "")
        self._set_placeholder_texts(self._empty_text(), desc)
        self._fill_cont_row(self.done_cont_row, self.done_cont_btns, btns)
        self.stack.setCurrentIndex(2)

    def _sync_scope_tooltips(self):
        """两个复选框的 tooltip 随范围变化(C-06/C-08); 开关行为不随范围变。"""
        if self._scope in (0, 2):
            self.chk_auto.setToolTip(t(
                "标了保留/待定/拒绝后自动跳下一张；打星留在当前张",
                "Keep/Pending/Reject advances to the next photo; "
                "rating stays"))
            self.chk_skip.setToolTip(t(
                "自动前进时跳过已经做出保留决定的照片",
                "Auto-advance skips photos that already have a keep decision"))
        elif self._scope == 1:
            self.chk_auto.setToolTip(t(
                "打了星级或采纳建议星后自动跳下一张；标保留状态留在当前张",
                "Rating or adopting suggested stars advances; pick marks stay"))
            self.chk_skip.setToolTip(t(
                "自动前进时跳过已有星级的照片",
                "Auto-advance skips photos that already have a star rating"))
        else:
            self.chk_auto.setToolTip(t(
                "改为保留或拒绝后自动跳下一张；打星留在当前张",
                "Changing to Keep or Reject advances; rating stays"))
            self.chk_skip.setToolTip(t(
                "自动前进时跳过已改为保留或拒绝的照片",
                "Auto-advance skips photos that were already changed to "
                "Keep or Reject"))

    def _sync_scope_counts(self):
        """下拉四项文字带实时张数(按打开列表与快照; 7.7)。"""
        self.scope_combo.blockSignals(True)
        try:
            for data, (zh, en) in SCOPE_NAMES.items():
                idx = self.scope_combo.findData(data)
                if idx < 0:
                    continue
                cnt = sum(1 for pid in self._ids
                          if self._in_scope_of(pid, data))
                self.scope_combo.setItemText(
                    idx, t(f"{zh} · {cnt}", f"{en} · {cnt}"))
        finally:
            self.scope_combo.blockSignals(False)

    def _sync_progress(self):
        """队列进度(7.7): 当前范围目标轴完成了多少; n=重建时的成员数。
        队列空(空范围/做完的 1/2/3 范围)时留空——0/0 没有信息量。"""
        n = len(self._scope_ids)
        if n == 0:
            self.progress_lab.setText("")
            return
        if self._scope == 0:
            x = sum(1 for pid in self._scope_ids
                    if self._st.get(pid, (0, ""))[0] > 0)
            y = sum(1 for pid in self._scope_ids
                    if self._st.get(pid, (0, ""))[1] != "")
            self.progress_lab.setText(t(
                f"评星 {x}/{n} · 保留决定 {y}/{n}",
                f"Rated {x}/{n} · Decided {y}/{n}"))
        elif self._scope == 1:
            x = sum(1 for pid in self._scope_ids
                    if self._st.get(pid, (0, ""))[0] > 0)
            self.progress_lab.setText(t(f"已评星 {x}/{n}", f"Rated {x}/{n}"))
        else:
            x = sum(1 for pid in self._scope_ids
                    if self._st.get(pid, (0, ""))[1] != "")
            self.progress_lab.setText(t(f"已决定 {x}/{n}",
                                        f"Decided {x}/{n}"))
        self.progress_lab.setToolTip(t(
            "n 是进入这个范围时的照片数；清除星级/标记会让进度回退。",
            "n is the photo count when you entered this scope; clearing "
            "stars or marks moves the progress back."))

    def _sync_mark_ui(self):
        """星级/三态按钮的选中态与配色(K1: 统一走 pick_button_style)。"""
        photo = self._cur_photo or {}
        rating = int(photo.get("rating") or 0)
        pick = photo.get("pick") or ""
        for i, b in enumerate(self.star_btns, 1):
            b.blockSignals(True)
            b.setChecked(i <= rating)
            b.blockSignals(False)
        for k, b in self.pick_btns.items():
            b.blockSignals(True)
            b.setChecked(k == pick and b.isCheckable())
            b.blockSignals(False)
            # 「清除 (U)」on_token=None: 永远中性描边, 不做选中填充
            b.setStyleSheet(pick_button_style(PICK_ON.get(k)))
        self._sync_auto_ui()

    def _sync_auto_ui(self):
        """建议星(auto_rating)灰色显示在星级旁; 可采纳时在固定占位里
        显示「采纳建议」。tooltip 第一句固定说明 AI 参考的性质(C-22)。"""
        lab = getattr(self, "auto_star_lab", None)
        btn = getattr(self, "adopt_btn", None)
        if lab is None:
            return
        photo = self._cur_photo or {}
        ar = photo.get("auto_rating")
        reason = str(photo.get("auto_reason") or "")
        text = ""
        n_ar = None
        if ar is not None:
            try:
                n_ar = int(ar)
            except (TypeError, ValueError):
                n_ar = None
        if n_ar is not None and 1 <= n_ar <= 3:
            text = t("建议星 ", "Suggested stars ") + "★" * n_ar
        elif n_ar == 0:
            text = t("建议星：淘汰", "Suggested stars: reject")
        elif n_ar == -1:
            text = t("建议星：无鸟", "Suggested stars: no bird")
        elif ar is None and reason == "low_confidence":
            # P1-1 冻结基线: 低置信 = 未评估(待确认物种), 不是淘汰
            text = t("建议星：待确认物种 · 暂未评分",
                     "Suggested stars: pending species confirmation · "
                     "not scored yet")
        elif ar is None and reason == "detection_failed":
            text = t("建议星：未评分", "Suggested stars: unscored")
        lab.setText(text)
        lab.setToolTip(t(
            "AI 按技术表现给的参考（清晰度、美学），不代表你的喜好，"
            "也不会自动变成星级。\n",
            "An AI reference based on technical quality (sharpness, "
            "aesthetics). Not your taste, and it never becomes a star "
            "rating by itself.\n") + reason)
        from ..core.auto_rating import is_adoptable_suggestion
        show_adopt = is_adoptable_suggestion(ar, photo.get("rating"))
        if btn is not None:
            btn.setVisible(show_adopt)
        # 建议星文字/采纳建议显隐都会改第 0 行有效占宽, 换行重判一次
        self._sync_counter_layout()

    def _adopt_auto_rating(self):
        """过片窗口采纳本张建议星(1–3★ → rating; 不覆盖人工星)。

        操作时再校验: 点击时重读库内当前 auto_rating/rating, 不依赖过片
        加载时的快照(防另一窗口改了评分后覆盖/显示陈旧)。"""
        if self._ended or self._cur_photo is None:
            return
        pid = self._cur_id()
        if pid is None:
            return
        before = self._done(pid)
        from ..core.auto_rating import is_adoptable_suggestion
        state = self.lib.auto_rating_state(pid)
        if state is None:
            return
        self._cur_photo["auto_rating"] = state.get("auto_rating")
        self._cur_photo["auto_reason"] = state.get("auto_reason")
        self._cur_photo["rating"] = int(state.get("rating") or 0)
        if not is_adoptable_suggestion(state.get("auto_rating"),
                                       state.get("rating")):
            self._sync_mark_ui()
            return
        try:
            ar_int = int(state.get("auto_rating"))
        except (TypeError, ValueError):
            self._sync_mark_ui()
            return
        mu = MarkUndo.get(self.lib)
        mu.push_rating([pid], ar_int)
        n = self.lib.adopt_auto_rating([pid])
        if not n:
            mu.discard_last(kind="rating", ids=[pid])
            st2 = self.lib.auto_rating_state(pid) or {}
            self._cur_photo["auto_rating"] = st2.get("auto_rating")
            self._cur_photo["auto_reason"] = st2.get("auto_reason")
            self._cur_photo["rating"] = int(st2.get("rating") or 0)
            self._sync_mark_ui()
            return
        self._cur_photo["rating"] = ar_int
        self._rating_ops.setdefault(pid, []).append(ar_int)
        self._st[pid] = (ar_int, self._st.get(pid, (0, ""))[1])
        self._after_mark(advance=(not before) and self._done(pid))

    # ---------- 写入(一律先 MarkUndo 入栈; 目标轴刚完成才前进) ----------
    def _set_rating(self, n: int):
        """打星(1~5)或清星(0): 写库+快照; 只在「未评星」范围(目标轴=星级)
        由未完成变已完成时按开关前进, 其余范围留在当前张。"""
        if self._ended or self._cur_photo is None:
            return
        pid = self._cur_id()
        before = self._done(pid)
        MarkUndo.get(self.lib).push_rating([pid], n)
        # WP-R 统一入口: 开关打开时顺带把星级写回照片文件
        rating_sync.set_rating(self.lib, [pid], n)
        self._rating_ops.setdefault(pid, []).append(n)
        self._cur_photo["rating"] = n
        self._st[pid] = (n, self._st.get(pid, (0, ""))[1])
        self._after_mark(advance=(not before) and self._done(pid))

    def _set_pick(self, pick: str):
        """打三态(keep/pending/reject)或清除("")。目标轴(保留决定)由未
        完成变为已完成且开关开着才前进; 清除(U)与重复按同一态不前进。"""
        if self._ended or self._cur_photo is None:
            return
        pid = self._cur_id()
        before = self._done(pid)
        confirmed = set()
        if pick == "reject":
            from .last_usable import confirm_last_usable, show_blocked
            ok, confirmed = confirm_last_usable(self, self.lib, [pid])
            if not ok:
                return
        mu = MarkUndo.get(self.lib)
        mu.push_pick([pid], pick)
        try:
            if pick == "reject":
                res = self.lib.set_pick_checked(
                    [pid], pick, confirmed_risks=confirmed)
                if not res.get("ok"):
                    mu.discard_last(kind="pick", ids=[pid])
                    show_blocked(self, res.get("blocked") or [])
                    return
            else:
                # 不传备注: 批量打三态不清已有备注
                self.lib.set_pick([pid], pick)
        except Exception as exc:
            mu.discard_last(kind="pick", ids=[pid])
            self.status_lab.setText(t(
                f"标记失败：{exc}（未修改任何记录）",
                f"Mark failed: {exc} (nothing changed)"))
            self._status_timer.start(2500)
            return
        self._pick_ops.setdefault(pid, []).append(pick)
        self._cur_photo["pick"] = pick
        self._st[pid] = (self._st.get(pid, (0, ""))[0], pick)
        # pick == ''(清除)恒不前进; 目标轴刚完成且开关开着才前进
        self._after_mark(
            advance=bool(pick) and (not before) and self._done(pid))
        # RC4 模块二 #1: 过片修改人工决定后发变更通知(查重窗口重读 DB)
        if self.win is not None and hasattr(self.win, "library_changed"):
            try:
                self.win.library_changed.emit()
            except Exception:
                pass

    def _after_mark(self, advance: bool):
        """刷新按钮态与进度/计数; advance 为真且「自动前进」开着才跳。"""
        self._sync_mark_ui()
        self._sync_counter()
        self._sync_progress()
        if advance and self.chk_auto.isChecked():
            self._advance()

    # ---------- 前进/后退 ----------
    def _advance(self):
        """自动前进(7.5): 「跳过已完成」开着时, 对要跳过的那一段先用一条
        SQL 复核快照(刷新点3, 7.3), 再按复核后的快照判断跳不跳——库里
        已经不是完成的就停在那张, 不会漏片。走到末尾=结束。"""
        j = self._idx + 1
        if self.chk_skip.isChecked():
            verified = j - 1
            while j < len(self._scope_ids):
                if verified < j:
                    # 从 j 起第一张快照里未完成的下标; 复核 [j, k) 一段
                    k = j
                    while k < len(self._scope_ids) \
                            and self._done(self._scope_ids[k]):
                        k += 1
                    self._refresh_snapshot(self._scope_ids[j:k])
                    verified = k
                if not self._done(self._scope_ids[j]):
                    break               # 停在第一张未完成的
                j += 1
        skipped = j - (self._idx + 1)
        if j >= len(self._scope_ids):
            self._finish(skipped=skipped)
            return
        self._idx = j
        self._reload()

    def _step(self, delta: int):
        """←/→/空格/回车: 手动前进或后退一张(不改库、永不跳过); 退到头
        不动, 走过末尾=结束。没有当前照片(空态/都已完成占位页)时直接
        返回——用户在占位页上按键想逐张看, 不该把窗口关掉(→ 之前会经
        _finish→reject 直接关窗)。"""
        if self._ended or self._cur_id() is None:
            return
        j = self._idx + delta
        if j < 0:
            return
        if j >= len(self._scope_ids):
            self._finish()
            return
        self._idx = j
        self._reload()

    # ---------- 回到对话框(刷新点2, 7.3) ----------
    def changeEvent(self, ev):
        if ev.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self._on_reactivate()
        elif ev.type() == QEvent.Type.LanguageChange \
                or ev.type() == QEvent.Type.DevicePixelRatioChange:
            self._sync_adopt_slot()
            self._sync_counter_layout()   # 文字宽度/字距变了, 换行重判
        super().changeEvent(ev)

    def _on_reactivate(self):
        """窗口重新激活(刷新点2, 7.3): 重读整个打开列表的快照; 范围≠全部
        时重建队列成员、锚定当前张, 两种范围都经 _refresh_current 刷新
        当前张——库里的星级/标记变了, 按钮态要跟上(16.3-9), 但**不重设
        大图**: 用户放大看图切去时间线再切回来, 缩放不该被归 1, 大图也
        不该重新解码。

        占位页(完成页/空态)时按新快照重新定位: 范围里已有未完成的
        照片 → 离开占位页落到第一张未完成(7.5「重新激活 → 否则进入定位
        规则」); 仍无当前张 → 按目标轴是否真正完成留在完成页/空态,
        「继续处理 X (N)」张数按最新数据重建。小结页(_ended)不抢页面,
        只刷进度与张数。

        成员重算规则(7.11 场景 11③④/P23②③): 新进范围的按打开顺序并入;
        原成员「不因做完而移出」仍保留——外部只可能把照片做完, 若把做完
        的移出, 当前张会凭空跳走, 与「成员只在重建点变、编号不跳动」的
        结论冲突; 移出只发生在其余重建点(undo/切范围/继续处理)。"""
        if not self._ids:
            return
        self._refresh_snapshot()
        if self._scope != 0:
            prev = set(self._scope_ids)
            cur = self._cur_id()
            self._scope_ids = [pid for pid in self._ids
                               if pid in prev or self._in_scope(pid)]
            if cur is not None and cur in self._scope_ids:
                self._idx = self._scope_ids.index(cur)
                self._refresh_current()
            elif self._ended:
                pass                    # 小结页: 不抢页面
            else:
                self._idx = self._start_index()
                self._reload()          # 占位页按新快照重新定位/刷新
            self._sync_scope_counts()
        else:
            if self._cur_id() is None and not self._ended:
                # 占位页: 别处可能把照片改回未完成 → 按新快照重新定位;
                # 仍全部完成时 _reload 会留在占位页并重建继续处理按钮
                self._idx = self._start_index()
                self._reload()
            else:
                self._refresh_current()
            self._sync_progress()
            self._sync_scope_counts()

    # ---------- 撤销 ----------
    def _undo(self):
        """Ctrl+Z: 浏览中与小结页都可用(7.8)。还原栈顶那一步自己的轴,
        重新过滤范围(范围≠全部时成员可能变化), 状态行写
        「已撤销：{标签}（N 张）」(3 秒)。撤销的可能不是本会话的改动
        (栈与时间线共用), 本次计数只在动了本会话碰过的照片时回退。"""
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
        self._refresh_snapshot(list(ent["ids"]))
        # 重新过滤 + 定位(7.8): 成员没变且当前张仍在范围 → 原地;
        # 否则跳到第一张「被撤销且仍在范围内」的照片; 再否则按进入定位
        prev_members = list(self._scope_ids)
        cur = self._cur_id()
        self._scope_ids = [pid for pid in self._ids if self._in_scope(pid)]
        if cur is not None and cur in self._scope_ids \
                and set(prev_members) == set(self._scope_ids):
            self._idx = self._scope_ids.index(cur)
        else:
            target = next((p for p in ent["ids"] if p in self._scope_ids),
                          None)
            self._idx = (self._scope_ids.index(target) if target is not None
                         else self._start_index())
        if self._ended:
            # 小结页撤销 → 回到浏览态(动作行/提示行恢复), 下次走到末尾
            # 重新生成小结
            self._ended = False
            self.act_row_w.setVisible(True)
            self.hint_lab.setText(self._hint_browse)
            self.stack.setCurrentIndex(0)
        self._reload()
        self._sync_scope_counts()
        self.status_lab.setText(t(
            f"已撤销：{ent['label']}（{ent['n']} 张）",
            f"Undone: {ent['label']} ({ent['n']})"))
        self._status_timer.start(3000)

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
        """本次会话内的改动计数(按每张照片会话内的最终值; R3 起去掉 m)。"""
        pids = set(self._pick_ops) | set(self._rating_ops)
        picks = [self._final_pick(p) for p in pids]
        rates = [self._final_rating(p) for p in pids]
        return {
            "a": sum(1 for p in picks if p == "keep"),
            "b": sum(1 for p in picks if p == "pending"),
            "c": sum(1 for p in picks if p == "reject"),
            "d": sum(1 for r in rates if r is not None and r >= 1),
        }

    def _sync_counter(self):
        c = self._counts()
        self.counter_lab.setText(t(
            f"本次：打星 {c['d']} · 保留 {c['a']} · 待定 {c['b']} · "
            f"拒绝 {c['c']}",
            f"This time: rated {c['d']} · keep {c['a']} · "
            f"pending {c['b']} · reject {c['c']}"))
        self._sync_counter_layout()   # 文字变了, 同行/换行重新判一次

    # ---------- 结束与小结 ----------
    def _esc(self):
        if self._ended:
            self.accept()
        else:
            self._finish()

    def _finish(self, skipped: int = 0):
        """结束本次过片(R3, 7.10): 有改动→大图位置换小结(标题/两行统计/
        跳过行/继续处理按钮); 没有改动→直接关闭。进入小结页时隐藏底部
        动作行, 提示行换成「Ctrl+Z 撤销上一步 · Esc 关闭」。"""
        if not any(self._pick_ops) and not any(self._rating_ops):
            self.reject()
            return
        c = self._counts()
        if self._scope == 0:
            self.sum_title_lab.setText(t("过片结束", "Culling finished"))
        else:
            zh, en = SCOPE_NAMES[self._scope]
            self.sum_title_lab.setText(t(f"「{zh}」范围已看完",
                                         f"“{en}” finished"))
        total = len(self._ids)
        x = sum(1 for pid in self._ids if self._st.get(pid, (0, ""))[0] > 0)
        y = sum(1 for pid in self._ids if self._st.get(pid, (0, ""))[1] != "")
        text = t(f"这批照片 {total} 张：已评星 {x} · 已决定 {y}",
                 f"{total} photos: {x} rated · {y} decided") + "\n" + t(
            f"本次：打星 {c['d']} · 保留 {c['a']} · 待定 {c['b']} · "
            f"拒绝 {c['c']}",
            f"This time: rated {c['d']} · keep {c['a']} · "
            f"pending {c['b']} · reject {c['c']}")
        if skipped > 0:
            text += "\n" + t(
                f"（已跳过 {skipped} 张已完成的照片：勾着「跳过已完成」；"
                f"取消勾选可逐张看）",
                f"({skipped} completed photos skipped — “Skip completed” "
                f"is on; uncheck it to review them one by one)")
        self.sum_lab.setText(text)
        self._fill_cont_row(self.sum_cont_row, self.sum_cont_btns,
                            self._make_cont_buttons())
        # 「生成分享卡」= 本次保留与 ★4+ 的照片
        ids = self._share_ids()
        self.sum_share_btn.setEnabled(bool(ids))
        self.sum_share_btn.setToolTip("" if ids else t(
            "本次没有保留或 ★4+ 的照片", "No kept or 4★+ photos this session"))
        # 「加入作品集…」没有独立路径: 没传 handler 就隐藏按钮
        self.sum_col_btn.setVisible("collection" in self._handlers)
        self._ended = True
        self.act_row_w.setVisible(False)
        self.hint_lab.setText(self._hint_ended)
        self.stack.setCurrentIndex(1)

    def _continue_scope(self, s: int):
        """「继续处理 X (N)」(小结页与占位页共用): 切到范围 X, 按进入定位
        规则落在第一张未完成; 本次计数延续不清零(同一回过片)。"""
        self._scope = int(s)
        self.scope_combo.blockSignals(True)
        try:
            idx = self.scope_combo.findData(self._scope)
            if idx >= 0:
                self.scope_combo.setCurrentIndex(idx)
        finally:
            self.scope_combo.blockSignals(False)
        self._ended = False
        self.act_row_w.setVisible(True)
        self.hint_lab.setText(self._hint_browse)
        self.stack.setCurrentIndex(0)
        self._rebuild_scope()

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
        """自动预选: 打开 AutoCullDialog; 应用后重建范围(内部已含定位,
        只重过滤+按进入定位规则落位), 状态行提示 2 秒。已进小结页后
        不再打开。"""
        if self._ended:
            return
        from .auto_cull_dialog import AutoCullDialog
        dlg = AutoCullDialog(self.lib, self.win, list(self._ids), self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._rebuild_scope()
            plan = getattr(dlg, "plan", None) or {}
            ap = plan.get("applied") or {}
            parts = [t(f"保留 {ap.get('keep', 0)}",
                       f"keep {ap.get('keep', 0)}")]
            if ap.get("pending"):
                parts.append(t(f"待定 {ap['pending']}",
                               f"pending {ap['pending']}"))
            if ap.get("reject"):
                parts.append(t(f"不要 {ap['reject']}",
                               f"drop {ap['reject']}"))
            summary = t(" · ", " · ").join(parts)
            prot_note = plan.get("protected_note") or ""
            if not prot_note and plan.get("protected_skipped"):
                n_p = int(plan.get("protected_skipped") or 0)
                prot_note = t(
                    f"{n_p} 张被保护照片已跳过，需手动确认",
                    f"{n_p} protected photo(s) skipped — confirm manually")
            tail = (f" · {prot_note}") if prot_note else ""
            self.status_lab.setText(t(
                f"自动预选已应用：{summary}（可 Ctrl+Z 撤销）{tail}",
                f"Auto preselect applied: {summary} (Ctrl+Z to undo){tail}"))
            self._status_timer.start(2500 if prot_note else 2000)

    def _auto_toggled(self, on: bool):
        self._auto_adv = bool(on)

    def _skip_toggled(self, on: bool):
        self._skip_done = bool(on)
        # 不立即跳转, 只影响之后的自动前进; 但当前处于占位页(有照片)
        # 时, 取消勾选后回到第 1 张(7.3 表)
        if not self._ended and self._scope_ids and self._cur_id() is None:
            self._idx = self._start_index()
            self._reload()

    def _scope_changed(self, idx: int):
        """范围切换(currentIndexChanged 与 activated 都接: 小结页上重选
        「同一个」范围也要生效——activated 在同选择时也会发)。
        · 小结页上换范围 = 换一批接着看: 回到浏览态(_ended=False、stack
          回 0、动作行/浏览提示恢复, 本次计数延续)再重建;
        · 浏览中重选当前范围(activated 的同选择)→ 不重建;
        · 小结页/占位页上重选同一个范围 → 也回浏览态重建(按数据落在
          该范围的完成页或空态, 并给出继续处理入口)。"""
        data = int(self.scope_combo.itemData(idx) or 0)
        if self._ended:
            self._scope = data
            self._ended = False
            self.act_row_w.setVisible(True)
            self.hint_lab.setText(self._hint_browse)
            self.stack.setCurrentIndex(0)
            self._rebuild_scope()
            return
        if data == self._scope:
            return              # 浏览中重选同一范围: 已经在该范围, 不重建
        self._scope = data
        self._rebuild_scope()

    # ---------- 收尾 ----------
    def _restart_from_beginning(self):
        """P1-10: 「从头开始」——范围/两个开关回默认、从第 1 张开始、清空
        本次会话计数（与重新打开一份全新会话一致，只是不用关窗）。"""
        self._scope = 0
        self._auto_adv = True
        self._skip_done = True
        self._pick_ops = {}
        self._rating_ops = {}
        self._ended = False
        self._resume_pid = None
        self._resumed = False
        try:
            self.restart_btn.setVisible(False)
            for chk, val in ((self.chk_auto, True), (self.chk_skip, True)):
                chk.blockSignals(True)
                chk.setChecked(val)
                chk.blockSignals(False)
            self.scope_combo.blockSignals(True)
            idx = self.scope_combo.findData(0)
            if idx >= 0:
                self.scope_combo.setCurrentIndex(idx)
            self.scope_combo.blockSignals(False)
            self.act_row_w.setVisible(True)
            self.hint_lab.setText(self._hint_browse)
            self.stack.setCurrentIndex(0)
            self.status_lab.setText("")
            self._status_timer.stop()
        except Exception:
            pass
        self._rebuild_scope()
        if self._scope_ids:
            self._idx = 0            # 「从头开始」= 第 1 张
            self._reload()
        self._save_state()

    def _save_state(self):
        """P1-10: 记住窗口尺寸/最大化 + 打开列表指纹 + 范围/开关/位置
        （prefs 键 cull_dialog；位置用当前照片 id，重开时按成员恢复）。"""
        try:
            g = self.normalGeometry() if self.isMaximized() else self.geometry()
            w, h = g.width(), g.height()
            if w < 640 or h < 440:
                w, h = self._normal_w, self._normal_h   # 打开时的常规尺寸
            if w < 640 or h < 440:
                w, h = self.width(), self.height()
            prefs.remember(self.lib, "cull_dialog", {
                "w": int(w), "h": int(h),
                "max": bool(self.isMaximized()),
                "fp": self._fp,
                "scope": int(self._scope),
                "skip": bool(self._skip_done),
                "auto": bool(self._auto_adv),
                "cur_id": self._cur_id(),
            })
        except Exception:
            pass                # 设置表异常不拦关闭

    def done(self, r):
        """记住常规尺寸与是否最大化 + P1-10 范围/开关/位置（prefs, 键
        cull_dialog）: 最大化时存 normalGeometry(还原后的尺寸), 存不到就用
        打开时的常规尺寸兜底。"""
        self._save_state()
        super().done(r)

    # P1-18: 单例复用刷新契约
    def set_on_closed(self, cb):
        self._on_closed_cb = cb

    def _emit_closed(self, result=0):
        cb = getattr(self, "_on_closed_cb", None)
        if callable(cb):
            cb(result)

    def reopen(self, photo_ids, handlers=None, on_closed=None):
        """复用窗口换上下文/回调。P1-10: 同一批照片（按 id 集合指纹）默认
        继续上次（保留范围/开关/位置与会话计数）；换成另一批则清空会话计数，
        若有该批的持久化状态就恢复，否则按默认值从进入定位开始。"""
        if on_closed is not None:
            self._on_closed_cb = on_closed
        self._handlers = handlers or {}
        new_ids = [int(i) for i in (photo_ids or [])]
        new_fp = _ids_fingerprint(new_ids)
        same_batch = bool(new_ids) and new_fp == self._fp
        old_cur = self._cur_id()
        if same_batch:
            self._ids = new_ids
            self._resume_pid = old_cur
            self._ended = False
            self._cur_photo = None
            try:
                self.act_row_w.setVisible(True)
                self.hint_lab.setText(self._hint_browse)
                self.stack.setCurrentIndex(0)
                self.status_lab.setText("")
                self._status_timer.stop()
                self.restart_btn.setVisible(True)
            except Exception:
                pass
            self._rebuild_scope(resume_pid=self._resume_pid)
            return
        # 换了一批：旧会话计数清空；按新批指纹查持久化状态（默认全部/开/开）
        saved = prefs.recall(self.lib, "cull_dialog")
        saved_match = bool(new_ids) and saved.get("fp") == new_fp
        self._ids = new_ids
        self._fp = new_fp
        self._scope_ids = []
        self._st = {}
        self._idx = 0
        self._scope = 0
        self._auto_adv = True
        self._skip_done = True
        self._resume_pid = None
        self._resumed = False
        if saved_match:
            try:
                sc = int(saved.get("scope", 0))
            except (TypeError, ValueError):
                sc = 0
            if sc in SCOPE_NAMES:
                self._scope = sc
            self._auto_adv = bool(saved.get("auto", True))
            self._skip_done = bool(saved.get("skip", True))
            cur = saved.get("cur_id")
            if cur is not None:
                try:
                    self._resume_pid = int(cur)
                except (TypeError, ValueError):
                    self._resume_pid = None
            self._resumed = (self._resume_pid is not None
                             or self._scope != 0
                             or not self._auto_adv
                             or not self._skip_done)
        self._ended = False
        self._cur_photo = None
        self._pick_ops = {}
        self._rating_ops = {}
        try:
            self.chk_auto.blockSignals(True)
            self.chk_auto.setChecked(self._auto_adv)
            self.chk_auto.blockSignals(False)
            self.chk_skip.blockSignals(True)
            self.chk_skip.setChecked(self._skip_done)
            self.chk_skip.blockSignals(False)
            self.scope_combo.blockSignals(True)
            idx = self.scope_combo.findData(self._scope)
            self.scope_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.scope_combo.blockSignals(False)
            self.restart_btn.setVisible(self._resumed)
        except Exception:
            pass
        try:
            self.act_row_w.setVisible(True)
            self.hint_lab.setText(self._hint_browse)
            self.stack.setCurrentIndex(0)
            self.status_lab.setText("")
            self._status_timer.stop()
        except Exception:
            pass
        self._rebuild_scope(resume_pid=self._resume_pid if self._resumed
                            else None)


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
