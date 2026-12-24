# -*- coding: utf-8 -*-
"""时间线页(c8拆包): 壳=组装+refresh调度; mixin分件——
filters(六维筛选+胶囊) / select_bar(多选+批量) / month_view(月块+时间树) /
actions(工具与批量对话框)。方法体自原 timeline_page.py 纯搬家零改动。"""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
from PySide6.QtCore import Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ...i18n import t, tn
from ... import theme
from ...theme.widgets import (PhotoGridItem, grid_tile_of,
                              make_grid_tier_control)
from ..viewer import PhotoViewer
from .actions import ActionsMixin
from .filters import FiltersMixin
from .select_bar import SelectBarMixin
from .month_view import MonthViewMixin, _FileScanJob, _ScanSignals, _ThumbSignals


class TimelinePage(FiltersMixin, SelectBarMixin, MonthViewMixin, ActionsMixin,
                   QWidget):
    open_photo = Signal(int, list)

    def __init__(self, lib, win):
        super().__init__()
        self.lib = lib
        self.win = win
        self._tile = grid_tile_of(lib)   # 网格档位(0.8.5全局持久化)
        self._offline_ids: set[int] = set()
        self._missing_ids: set[int] = set()
        self._group_level = "month"   # 内容区分组级别: month(默认)/day
        self._group_day = None        # day级别下聚焦的日期(YYYY-MM-DD)
        self._tl_sp = None            # 鸟种筛选code(None=全部, 0.8.6胶囊)
        self._chips_key = None        # 鸟种胶囊范围=最近树点击(年/月/日)
        # P2-3: 点过树根「全部照片」→ _chips_key=None 且 _chips_all=True,
        # 胶囊墙按全库统计/显示(区别于"从未点树"的 _chips_all=False 隐藏态)
        self._chips_all = False
        # 鸟种墙折叠(1.0用户: 年/月级下鸟种墙把日期树挤出视野): 年/月级
        # 且胶囊超过3行→折叠为前3行+「展开全部」切换钮, 展开时胶囊进
        # QScrollArea(上限=页高45%, 树+照片流至少留~55%); 点树/启动都
        # 回折叠态; 日级=整墙平铺(原行为)。见 filters._rebuild_chips。
        self._chips_open = False      # 鸟种墙展开态(仅可折叠形态下有意义)
        self._chips_capped = False    # 当前是否可折叠形态(年/月级且>3行)
        self._chips_total = 0         # 范围内鸟种数(切换钮「展开全部 N 种」用)
        self._raw = {}                # 未过滤时间线数据(胶囊统计用)
        # 缩略图内存缓存是 LRU(2026-12-13 大图库首刷优化): 只保留最近用过
        # 的 _thumb_cap 张, 滚一遍大库不再把所有缩略图永久留在内存
        self._thumb_cache: OrderedDict[int, tuple] = OrderedDict()   # pid→(尺寸, 图)
        self._thumb_cap = 1500
        self._thumb_tile = None          # 缓存里的缩略图档位: 档位变了清空重读
        self._blocks: list = []          # 月/日块(虚拟网格), 按视口物化行
        # 缩略图后台生成(同上): 缺的交线程池, 格子先占位, 生成完回填
        self._thumb_sig = _ThumbSignals(self)
        self._thumb_sig.ready.connect(self._thumb_ready)
        # 页面自有线程池(2026-12-13 退出收尾加固): 之前用全局池, 与其它模块
        # 共用且退出时不便只等自己的作业; 线程数不调(与全局池默认一致, 性能
        # 数字不变), 父对象是页面——页面销毁时析构会等作业结束
        self._thumb_pool = QThreadPool(self)
        self._thumb_stop = {}            # 应用退出时置stop: 后台不再回传
        self._thumb_pending = {}         # 已排队未完成: (pid, 尺寸)→path
        self._thumb_waiting = set()      # 屏上还等着缩略图的pid(滚走即移除)
        self._thumb_failed = set()       # 生成不了的(视频未抽帧等), 刷新前不重排
        # 原图可用性后台扫描(WP-V2 2026-12-13): 刷新不再同步等全库逐卷stat
        # (2万张0.7~1.7秒), 先按 photos.missing 画, 真扫描丢到页面自有的
        # 单线程池, 扫完与画的不一致才自动重画一次。单线程=同一时刻至多
        # 一个扫描(旧结果没必要重复算); 不与缩略图池混用——缩略图作业小
        # 而多, 全库扫描一坑到底会把回填堵死
        self._scan_pool = QThreadPool(self)
        self._scan_pool.setMaxThreadCount(1)
        self._scan_sig = _ScanSignals(self)
        self._scan_sig.done.connect(self._file_status_done)
        self._scan_running = False       # 已有一个扫描在跑/在队
        self._scan_stop = {}             # 应用退出时置stop: 在跑的不回传
        self._fs_dirty = False   # 页面隐藏期间扫出差异: 下次refresh强制重画
        self._vis_ok = (None, None)      # 上次物化行时覆盖的视口范围
        self._select_mode = False
        self._selected: set[int] = set()
        self._sel_cancelled = False      # 四态机: 是否由「取消选择」清空
        self._anchor_id: int | None = None   # Shift范围选择的锚点
        self._order_ids: list[int] = []      # 当前显示顺序(refresh填充)
        self._iso_dates: dict[int, str] = {}  # photo_id → YYYY-MM-DD
        self._keep_scroll = 0          # 刷新前位置: 识别完成等刷新不跳顶
        self._tl_sig = None            # 上次构建的数据签名(无变化跳过重建)
        self._view_narrowed = False    # 有任一筛选生效(全选口径收窄, 2026-12-13)
        self._visible_ids: set[int] = set()   # 筛选后全部照片id(refresh填充)
        self._visible_order: list[int] = []   # 同上, 按显示顺序(过片TL3用)
        # id→网格项。虚拟网格后只含**已物化**(视口附近)的格子; 就地更新
        # 选中/角标的代码都按「有就改、没有跳过」写, 新格子建出时按当前
        # 状态还原(_make_grid_item)
        self._grid_items: dict[int, PhotoGridItem] = {}
        self._ym_head: dict[str, QLabel] = {}   # "YYYY-MM"→月标题(时间树锚点)
        self._day_item = {}       # "YYYY-MM|DD"→(所在块, 行号) 跳转锚点, 不依赖格子
        self._cur_cols = 0             # 当前网格列数(窗口变化时自适应重排)
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._thumb_shutdown)
        self._resize_debounce = QTimer(self)
        self._resize_debounce.setSingleShot(True)
        self._resize_debounce.setInterval(250)
        self._resize_debounce.timeout.connect(self._on_relayout)
        # 鸟种墙折叠重排(1.0): 宽度变化→重算前3行放得下的胶囊/45%上限,
        # 与列数重排共用同一防抖拍
        self._resize_debounce.timeout.connect(self._refit_chips)
        self._build_ui()
        self._setup_shortcuts()
        # 上次的六维筛选(WP-Q1): 构造完成即恢复(动态下拉已填好), 之后
        # 首次refresh自然带上; 下拉变化由filters.py里防抖自动存
        self._restore_tl_filters()

    def _thumb_shutdown(self):
        """应用退出收尾(aboutToQuit): 只置「不再回传」的标记不够——用户刚
        滚过一片没生成过缩略图的照片就关窗口时, 后台线程还在跑 Python
        (PIL 生成缩略图), 解释器收尾阶段会崩(项目以前记录过的退出阶段
        0xC0000409 噪声即此类)。所以三步: 置 stop(在跑的不再回传) →
        clear(丢掉还没开始的作业) → waitForDone(等在跑的收尾, 限时 3 秒
        防卡退出)。页面自有线程池, 只等自己的作业不牵连别的模块。
        原图可用性扫描池(WP-V2)同样三步收尾: 扫描是纯文件系统判定,
        被打断的直接不回传(不回写 photos.missing), 不碰库不会崩。"""
        self._thumb_stop["stop"] = True
        self._thumb_pool.clear()
        self._thumb_pool.waitForDone(3000)
        self._scan_stop["stop"] = True
        self._scan_pool.clear()
        self._scan_pool.waitForDone(3000)

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)

        head = QHBoxLayout()
        from ...theme.widgets import PageHeader
        self.title = PageHeader(t("时间线", "Timeline"))
        head.addWidget(self.title, 1)
        self.burst_btn = QPushButton(t("连拍折叠", "Stack bursts"))
        self.burst_btn.setCheckable(True)
        self.burst_btn.setChecked(
            self.lib.get_setting("burst_collapse", "1") == "1")
        self.burst_btn.setCursor(Qt.PointingHandCursor)
        self.burst_btn.setToolTip(t(
            "2秒内同鸟种的连拍折成一张封面（角标 ×N），点开看全组；多选时自动展开",
            "Stack same-species burst shots taken within 2s into one cover "
            "(×N badge); click to browse the group. Auto-expanded in select mode"))
        self.burst_btn.toggled.connect(self._toggle_collapse)
        self.title.add_action(self.burst_btn)
        self.share_btn = QPushButton(t("批量分享卡…", "Batch share cards…"))
        self.share_btn.setCursor(Qt.PointingHandCursor)
        self.share_btn.clicked.connect(self._batch_share)
        self.title.add_action(self.share_btn)
        # 低频工具收纳(UI重设计c8): 导出/查重/记录中心/静态站 → 「工具 ▾」
        self.title.add_action(self._build_tools_button())
        # 过片入口(TL3 2026-12-13): 以当前筛选后所有可见照片开过片对话框;
        # 没有可见照片时置灰(可见集在refresh里填, 状态也随refresh更新)
        self.cull_btn = QPushButton(t("过片", "Cull"))
        self.cull_btn.setCursor(Qt.PointingHandCursor)
        self.cull_btn.setToolTip(t(
            "过片模式：逐张看，打标记后自动跳下一张",
            "Cull mode: view one by one; marking auto-advances to the next"))
        self.cull_btn.clicked.connect(self._open_cull_visible)
        self.title.add_action(self.cull_btn)
        self.select_btn = QPushButton(t("选择", "Select"))
        self.select_btn.setObjectName("Primary")
        self.select_btn.setCursor(Qt.PointingHandCursor)
        self.select_btn.clicked.connect(self._toggle_select)
        self.title.add_action(self.select_btn)
        self.title.add_action(make_grid_tier_control(self.lib, self._tier_changed))
        lay.addLayout(head)

        # 筛选条(c8: filters._build_fbar)
        lay.addLayout(self._build_fbar())

        # 多选工具条(c8: select_bar._build_sel_bar)
        lay.addWidget(self._build_sel_bar())

        # 鸟种胶囊行(0.8.6用户: 按选中月/日显示鸟种, 点击筛选):
        # 默认隐藏, 点了时间树节点才出现; FlowLayout自动换行。
        # 1.0鸟种墙折叠重构: 卡内三层——「正在只看」行(筛鸟种时给可见可
        # 清除的常驻指示) + 胶囊墙主体 + 页脚(提示+展开/收起钮)。胶囊墙
        # 主体同一个 chips_inner 实例, 平铺(日级/≤3行/折叠)时挂 card_v,
        # 年/月级展开时搬进 chips_scroll(上限=页高45%, 树+照片流至少留
        # ~55%); 页脚在滚动区外常驻, 展开态也能随时收起。
        from ...theme.widgets import FlowLayout
        self.chips_card = QFrame()
        self.chips_card.setObjectName("Card")
        card_v = QVBoxLayout(self.chips_card)
        card_v.setContentsMargins(16, 10, 16, 10)
        card_v.setSpacing(6)
        self.chips_inner = QWidget(self.chips_card)
        self.chips_lay = FlowLayout(self.chips_inner, spacing=8)
        # 显式setSpacing: QLayout.spacing()不设时返回样式默认值(6), 而
        # FlowLayout._do_layout实际用自持的_spacing(8)——两边同口径,
        # filters._chips_flow_fit 的折叠试排才测得准
        self.chips_lay.setSpacing(8)
        self.chips_scroll = QScrollArea()
        self.chips_scroll.setWidgetResizable(True)
        self.chips_scroll.setFrameShape(QFrame.NoFrame)
        self.chips_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.chips_scroll.hide()
        # 生效鸟种筛选行(1.0): 筛选条的活性胶囊只管六维下拉(见
        # filters._rebuild_filter_chips 注释), 鸟种筛选不在其中——被折叠
        # 到前3行之外/展开后滚走时, 这里仍可见且可一键清除
        act = QWidget(self.chips_card)
        act_h = QHBoxLayout(act)
        act_h.setContentsMargins(0, 0, 0, 0)
        act_h.setSpacing(8)
        self._chips_active = QLabel()
        # V07-③(硬规则2): ORANGE 当文字色→ORANGE_TEXT(填充/色点仍用原令牌)
        self._chips_active.setStyleSheet(
            f"font-size:12px;color:{theme.ORANGE_TEXT};background:transparent;")
        self._chips_active_clear = QPushButton(t("显示全部", "Show all"))
        self._chips_active_clear.setObjectName("Chip")
        self._chips_active_clear.setCursor(Qt.PointingHandCursor)
        self._chips_active_clear.clicked.connect(self._clear_species_filter)
        act_h.addWidget(self._chips_active, 1)
        act_h.addWidget(self._chips_active_clear)
        act.setVisible(False)
        self._chips_active_row = act
        # 页脚: 提示(左)+展开/收起钮(右, 右对齐贴卡边)
        foot = QWidget(self.chips_card)
        foot_h = QHBoxLayout(foot)
        foot_h.setContentsMargins(0, 0, 0, 0)
        foot_h.setSpacing(8)
        self._chips_tip = QLabel()
        self._chips_tip.setStyleSheet(f"font-size:12px;color:{theme.LABEL_2};"
                                      "background:transparent;")
        self._chips_tip.setWordWrap(True)
        self._chips_toggle = QPushButton()
        self._chips_toggle.setCursor(Qt.PointingHandCursor)
        self._chips_toggle.clicked.connect(self._toggle_chips_wall)
        self._chips_toggle.setVisible(False)
        foot_h.addWidget(self._chips_tip, 1)
        foot_h.addWidget(self._chips_toggle)
        self.chips_foot = foot
        card_v.addWidget(act)
        card_v.addWidget(self.chips_inner)
        card_v.addWidget(self.chips_scroll)
        card_v.addWidget(foot)
        self.chips_card.setVisible(False)
        lay.addWidget(self.chips_card)

        # 主体: 左侧时间树(年→月→日, 点击跳转) + 右侧照片流
        # (2026-10-31用户要求: 只按月份上下翻不方便)
        body = QHBoxLayout()
        body.setSpacing(12)
        self._body_lay = body
        self.tree_nav = self._make_tree()
        body.addWidget(self.tree_nav)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.content = QWidget()
        self.content_lay = QVBoxLayout(self.content)
        self.content_lay.setContentsMargins(0, 0, 16, 24)
        self.content_lay.setSpacing(10)
        self.scroll.setWidget(self.content)
        body.addWidget(self.scroll, 1)
        # 滚动→按视口物化/回收各块的行(虚拟网格; 2026-12-13 大图库首刷优化):
        # 连续滚动节流 40ms 合并, 大跳转立即处理(见 month_view._on_scroll)
        self._vis_timer = QTimer(self)
        self._vis_timer.setSingleShot(True)
        self._vis_timer.setInterval(40)
        self._vis_timer.timeout.connect(self._update_visible_blocks)
        self.scroll.verticalScrollBar().valueChanged.connect(self._on_scroll)
        lay.addLayout(body, 1)

    def _data_sig(self):
        """库内容廉价签名: 无变化的切页回来不重建(秒开, 位置天然保持)。
        日期入签名: 每日一鸟横幅跨天要更新。路径总长: 换电脑改路径。"""
        import datetime
        c = self.lib.conn
        p = c.execute("SELECT COUNT(*), IFNULL(SUM(LENGTH(path)),0) "
                      "FROM photos").fetchone()
        r = c.execute("SELECT COUNT(*), IFNULL(MAX(id),0), "
                      "CAST(IFNULL(SUM(CAST(confidence*1000 AS INT)),0) AS INT) "
                      "FROM records").fetchone()
        g = c.execute("SELECT COUNT(DISTINCT group_id) FROM photos "
                      "WHERE group_id IS NOT NULL").fetchone()[0]
        # 星级/三态校验和: 查看器/对比/选片里改评星或保留/拒绝后, 时间线的
        # 星级角标与折叠连拍封面要立即重建, 不能被旧签名吞掉
        m = c.execute(
            "SELECT IFNULL(SUM(id * (IFNULL(rating,0) + 1)),0), "
            "IFNULL(SUM(id * CASE pick WHEN 'keep' THEN 1 WHEN 'pending' "
            "THEN 2 WHEN 'reject' THEN 3 ELSE 0 END),0) FROM photos").fetchone()
        # BT-TL-001: 标签/作品集关系变化的廉价校验和（关联表增删/变更后
        # 时间线标签/作品集筛选与胶囊必须重建，不能被旧签名吞掉）。
        pt = c.execute(
            "SELECT COUNT(*), IFNULL(SUM(photo_id),0), IFNULL(SUM(tag_id),0), "
            "IFNULL(SUM(photo_id * tag_id),0) FROM photo_tags").fetchone()
        cp = c.execute(
            "SELECT COUNT(*), IFNULL(SUM(photo_id),0), "
            "IFNULL(SUM(collection_id),0), "
            "IFNULL(SUM(photo_id * collection_id),0) "
            "FROM collection_photos").fetchone()
        tt = c.execute("SELECT COUNT(*), IFNULL(MAX(id),0) FROM tags").fetchone()
        cc = c.execute(
            "SELECT COUNT(*), IFNULL(MAX(id),0) FROM collections").fetchone()
        # BT-SP-001 × BT-TL-001 同源：人工确认/改判只改 confirmed_code，
        # 时间线主鸟种标签/胶囊同样需要失效（confirmed 变化摘要 + 生效率）。
        e = c.execute(
            "SELECT COUNT(DISTINCT COALESCE(confirmed_code, species_code)), "
            "COUNT(confirmed_code) FROM records").fetchone()
        conf = tuple((row[0], row[1]) for row in c.execute(
            "SELECT id, COALESCE(confirmed_code, species_code) "
            "FROM records WHERE confirmed_code IS NOT NULL ORDER BY id"
        ).fetchall())
        return (p[0], p[1], r[0], r[1], r[2], datetime.date.today(),
                g, self._collapse_on(), self._select_mode, m[0], m[1],
                pt[0], pt[1], pt[2], pt[3],
                cp[0], cp[1], cp[2], cp[3],
                tt[0], tt[1], cc[0], cc[1],
                e[0], e[1], conf)

    def _collapse_on(self) -> bool:
        """连拍折叠生效: 开关开 且 不在选择模式(选择中必须看到每一张;
        完成/取消选择后 _select_mode=False → 自动恢复折叠)。
        模式切换由 _sync_selection_view 强制 refresh(force=True) 并纳入
        _data_sig, 确保展开/折叠立即生效不残留旧网格。"""
        return self.burst_btn.isChecked() and not self._select_mode

    def _toggle_collapse(self, on: bool):
        self.lib.set_setting("burst_collapse", "1" if on else "0")
        self.refresh(force=True)

    def _tier_changed(self):
        """网格档位切换(0.8.5实测修): 重读档位+force重建——
        self._tile构造时只读一次会stale, 且数据签名优化会吞掉无变化刷新。"""
        self._tile = grid_tile_of(self.lib)
        self.refresh(force=True)

    def refresh(self, force: bool = False):
        # 页面隐藏期间后台扫出了差异(WP-V2): 下一次刷新哪怕数据签名没变
        # 也要强制重画, 否则切回时间线会停留在旧标记
        if self._fs_dirty:
            force = True
            self._fs_dirty = False
        if not force and self._tl_sig == self._data_sig():
            # BT-SELECT-001: 其他页面移除照片后即使签名未触发重建，也要
            # 清理选择集中的失效 ID 并刷新计数/工具条。
            if self._prune_selected():
                self._sync_sel_ui()
            return
        if hasattr(self, "tag_filter"):
            self._refresh_tag_filter()
            self._refresh_col_filter()
            self._refresh_spot_filter()
            if getattr(self, "fbar", None) is not None:
                # 下拉项变了=自然宽变了, 可换行筛选条要重排
                self.fbar.invalidate()
        # 重建前记住位置: 识别完成/库变化刷新时用户可能正浏览, 不跳顶
        self._keep_scroll = self.scroll.verticalScrollBar().value()
        self._grid_items = {}
        self._blocks = []        # 月块(虚拟网格)随之重建
        self._vis_ok = (None, None)   # 重建期间任何滚动都按新视口重算
        self._thumb_waiting.clear()   # 旧行的缩略图请求作废(在跑的作业自己跳过)
        self._thumb_failed.clear()
        if self._thumb_tile != self._tile:   # 档位变了=缩略图尺寸不同, 重读
            self._thumb_cache.clear()
            self._thumb_tile = self._tile
        self._ym_head = {}       # "YYYY-MM"→月份标题QLabel(时间树锚点)
        self._day_item = {}      # "YYYY-MM|DD"→当日首个网格项(时间树锚点)
        self._order_ids = []     # 显示顺序(Shift范围选择/日期选择用)
        self._iso_dates = {}     # photo_id→YYYY-MM-DD
        self._anchor_id = None
        while self.content_lay.count():
            item = self.content_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        raw = self.lib.timeline()
        self._raw = raw             # 未过滤数据(鸟种胶囊范围统计用)
        if self._tl_sp:
            # 鸟种筛选(0.8.6胶囊; 1.0鸟种墙改): 只在胶囊范围(树点击的
            # 年/月/日)内过滤, 范围外月份/日期不出现——胶囊×N与所见照片
            # 同口径; 未点过树=整库。仍只动视图, 与其余筛选叠加。
            key = self._chips_key
            if key and "|" in key:     # 日范围: ym收窄到当月再按ISO日期
                day = "-".join(key.split("|", 1))
                raw = {ym: [p for p in v
                            if p.get("main_code") == self._tl_sp
                            and self._iso_date(p.get("taken_at")) == day]
                       for ym, v in raw.items() if ym.startswith(key[:7])}
            elif key:                  # 月/年范围: ym前缀匹配(年"YYYY"含各月)
                raw = {ym: [p for p in v
                            if p.get("main_code") == self._tl_sp]
                       for ym, v in raw.items() if ym.startswith(key)}
            else:
                raw = {ym: [p for p in v
                            if p.get("main_code") == self._tl_sp]
                       for ym, v in raw.items()}
            raw = {ym: v for ym, v in raw.items() if v}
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
        # 鸟点筛选(1.0冲刺⑤; 2026-12修: 名字取itemData, 不从显示文本反解)
        si = self.spot_filter.currentIndex() if hasattr(self, "spot_filter") else 0
        if si:
            spot_name = self.spot_filter.itemData(si)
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
        # 建议星筛选(模块二 D2): 「有建议星未采纳」走唯一权威谓词
        # adoptable_auto_rating_ids()(auto_rating 1–3 且 rating=0, 按 photo)
        sug = (self.suggest_filter.currentIndex()
               if hasattr(self, "suggest_filter") else 0)
        if sug:
            adopt_ids = set(self.lib.adoptable_auto_rating_ids())
            raw = {ym: [p for p in v if p["id"] in adopt_ids]
                   for ym, v in raw.items()}
            raw = {ym: v for ym, v in raw.items() if v}
        # 全选口径(2026-12-13修): 有任一筛选生效(鸟种胶囊/评分/选片/标签/
        # 作品集/鸟点/置信度/建议星)时「全选」只选当前筛选出的照片;
        # _visible_ids 取连拍折叠之前的raw
        # P0-2(日聚焦): 时间树点某日(_group_day)后内容区只显示当天, 全选/
        # 过片/批量/标题计数必须同口径收窄到当天(旧行为: 屏幕只见当天,
        # 全选却作用于全库)。时间树仍用未按日收窄的 raw 构建, 否则点一天
        # 后树里只剩那一天, 无法再点到别的日期。
        tree_raw = raw
        if self._group_day:
            focus = self._group_day
            raw = {ym: [p for p in v
                        if self._iso_date(p.get("taken_at")) == focus]
                   for ym, v in raw.items() if ym.startswith(focus[:7])}
            raw = {ym: v for ym, v in raw.items() if v}
        # P2-14: 排序下拉只改视图顺序(不改数据/不改按月分组; 默认倒序原样)
        raw = self._apply_sort(raw)
        self._view_narrowed = bool(self._tl_sp) or bool(
            ri or pi or ti or ci_col or si or ci or sug) or bool(self._group_day)
        self._visible_ids = {p["id"] for v in raw.values() for p in v}
        # 显示顺序(连拍折叠之前, TL3过片入口按此顺序处理全部可见照片)
        self._visible_order = [p["id"] for v in raw.values() for p in v]
        counts = {ym: len(v) for ym, v in raw.items()}
        if self._collapse_on():
            from ...core.burst import collapse_bursts
            data = {ym: collapse_bursts(v) for ym, v in raw.items()}
        else:
            data = raw
        lifer_ids = self.lib.lifer_photo_ids()
        import datetime
        year_ids = self.lib.year_bird_photo_ids(datetime.date.today().strftime('%Y'))
        total = sum(counts.values())
        self.title.set_title(tn(f"时间线 · {total} 张照片", f"Timeline · {total} photo",
                                  f"Timeline · {total} photos", total))
        # BT-SELECT-001: 刷新时按当前有效照片 ID 清理失效选择（跨筛选
        # 隐藏但仍存在的选择按拍板 5.7 保留并在工具条提示「隐藏项 N 张」）。
        self._prune_selected()
        self._sync_sel_ui()
        # 活动筛选胶囊(TL5): 六维下拉变化必走refresh(force=True)→这里重建;
        # 同时刷新头部「过片」按钮的可用态(可见照片数由本次refresh得出)
        self._rebuild_filter_chips()
        self.cull_btn.setEnabled(bool(self._visible_ids))
        # 原图可用性(0.8-②): 离线卷(移动硬盘没插)与真丢失分开——离线不是
        # 丢失, 缩略图/标注/统计照常, 插回即恢复, 不引导"重新链接"。
        # WP-V2: 这里不再同步等扫描(缓存过期就按 photos.missing 先画,
        # 后台真扫, 扫完不一致自动重画), 见 _file_status_for_paint。
        fs = self._file_status_for_paint()
        self._offline_ids = {i for ids in fs["offline"].values() for i in ids}
        self._missing_ids = set(fs["missing"])
        if fs["n_offline"]:
            from ...core.offline import drive_label
            drives = "、".join(drive_label(d) for d in fs["offline"])
            ob = QFrame()
            ob.setObjectName("Card")
            oh = QHBoxLayout(ob)
            oh.setContentsMargins(14, 10, 14, 10)
            ot = QLabel()
            txt = t(f"{fs['n_offline']} 张原图离线（{drives} 未接入）"
                    "——缩略图、标注、统计照常可用；插回硬盘后自动恢复，"
                    "只有查看大图/重新识别/分享卡需要原图。",
                    f"{fs['n_offline']} originals offline ({drives} "
                    "not connected) — thumbnails, labels and stats still "
                    "work; reconnect the drive to restore. Only full-size "
                    "view / re-identify / share cards need the originals.")
            from ...theme import icons
            if icons.available():
                # 系统单色图标(原为 emoji 📴); 文案走富文本
                import html as _h
                ot.setText(icons.markup("warning", "📴", theme.ORANGE, 17)
                           + " " + _h.escape(txt))
                ot.setTextFormat(Qt.RichText)
            else:
                ot.setText(f"📴 {txt}")
            ot.setWordWrap(True)
            ot.setStyleSheet(f"font-size:13px;color:{theme.LABEL_2};"
                             "background:transparent;")
            oh.addWidget(ot, 1)
            self._add_content(ob)
        if fs["missing"]:
            mb = QFrame()
            mb.setObjectName("Card")
            mh = QHBoxLayout(mb)
            mh.setContentsMargins(14, 10, 14, 10)
            mt = QLabel(t(f"⚠️ {len(fs['missing'])} 张照片的原文件不在原位置"
                          "（被移动/改名/删除，或引用模式记录的是另一台电脑的路径）。",
                          f"⚠️ The original files for {len(fs['missing'])} photos "
                          "are not at their recorded location (moved, renamed, "
                          "deleted, or the paths belong to another computer)."))
            mt.setWordWrap(True)
            mt.setStyleSheet(f"font-size:13px;color:{theme.ORANGE_TEXT};"
                             "background:transparent;")
            mh.addWidget(mt, 1)
            rb = QPushButton(t("重新链接…", "Relink…"))
            rb.setCursor(Qt.PointingHandCursor)
            rb.clicked.connect(self._relink)
            mh.addWidget(rb)
            self._add_content(mb)
        if not data:
            self._keep_scroll = 0
            self._tl_sig = self._data_sig()
            self._grid_items = {}
            # R5(C-23): 空结果分两种——图库为空(保持原句)与「有照片但当前
            # 筛选无结果」(给说明+「清除全部」, 不再显示空树)。
            # 判定: 图库照片数>0 或 有任一筛选生效(_view_narrowed) 即后者。
            n_total = self.lib.photo_count()
            if n_total > 0 or self._view_narrowed:
                card = QFrame()
                card.setObjectName("Card")
                cv = QVBoxLayout(card)
                cv.setContentsMargins(18, 16, 18, 18)
                cv.setSpacing(8)
                etitle = QLabel(t("没有符合当前筛选的照片",
                                  "No photos match the current filters"))
                etitle.setObjectName("CardTitle")
                cv.addWidget(etitle)
                edesc = QLabel(t(
                    f"图库里有 {n_total} 张照片，当前筛选条件下没有匹配。",
                    f"The library has {n_total} photos; none match the "
                    "current filters."))
                edesc.setWordWrap(True)
                edesc.setStyleSheet(f"color:{theme.LABEL_2};font-size:13px;"
                                    "background:transparent;")
                cv.addWidget(edesc)
                erow = QHBoxLayout()
                erow.addStretch(1)
                ebtn = QPushButton(t("清除全部", "Clear all"))
                ebtn.setCursor(Qt.PointingHandCursor)
                ebtn.clicked.connect(self._clear_all_filters)
                erow.addWidget(ebtn)
                cv.addLayout(erow)
                self._add_content(card)
                # 尾部占位(规格10.3: 留白留在底部, 不把卡片拉高填满)
                self.content_lay.addStretch(1)
                # 筛选无结果时左侧树不再出现(没有可点的节点); 之后再
                # refresh 出照片时 _build_tree 会重新 show 新树
                self._build_tree({})
                self.tree_nav.setVisible(False)
                self._rebuild_chips()
                return
            # 每次新建: 持久QLabel会被refresh的deleteLater删除, 复用会崩
            empty = QLabel(t("还没有照片 · 去「导入」页添加你的第一张鸟类照片吧",
                             "No photos yet · Add your first bird photo on the "
                             "\"Import\" page"))
            empty.setAlignment(Qt.AlignCenter)
            empty.setStyleSheet(f"color:{theme.LABEL_2};font-size:15px;padding:60px;")
            self._add_content(empty)
            # 全选删除后照片为空: 必须重建树, 否则年月日与张数留在旧状态
            # (2026-11-03用户实测"得重启才刷新")。此前直接return跳过了
            # 函数末尾的_build_tree。
            self._build_tree({})
            self._rebuild_chips()
            return
        import collections
        for ym, photos in data.items():
            year, month = (ym.split("-") + [""])[:2]
            n_ym = counts.get(ym, len(photos))
            head_txt = (t(f"{year}年{int(month)}月 · {n_ym} 张",
                          f"{year}-{int(month):02d} · {n_ym} photos")
                        if month else ym)
            # day级别: 只渲染聚焦日期所在月, 且月内按日再分小节
            day_mode = getattr(self, "_group_level", "month") == "day"
            if day_mode:
                focus = getattr(self, "_group_day", None)
                ym_of_focus = (focus or "")[:7]
                if focus and ym != ym_of_focus:
                    continue
                by_day = collections.OrderedDict()
                for ph in photos:
                    iso = self._iso_date(ph.get("taken_at")) or ""
                    by_day.setdefault(iso or "?", []).append(ph)
                if focus:
                    by_day = collections.OrderedDict(
                        (d, v) for d, v in by_day.items() if d == focus)
                for d, v in by_day.items():
                    self._render_month_block(ym, v, counts, lifer_ids,
                                             year_ids, day_label=d)
                continue
            self._render_month_block(ym, photos, counts, lifer_ids,
                                     year_ids, head_txt=head_txt)

        self.content_lay.addStretch(1)
        self._build_tree(tree_raw)
        self._rebuild_chips()
        self._restore_scroll_after_rebuild()
        self._tl_sig = self._data_sig()
        self._cur_cols = self._wanted_cols()
        # 重建后强制几何重算: offscreen/个别DPI下 QScrollArea收不到
        # LayoutRequest时 content 被压到 viewport 高, 网格行塌缩
        # (1.0冲刺实测verify_scroll_restore max=0px); 真实GUI此调用
        # 无害(sizeHint未变时零开销)
        self.content.adjustSize()
        # 重建后按当前视口同步物化可见行(虚拟网格; 2026-12-13 大图库首刷
        # 优化): 首帧就有内容。布局稳定后 singleShot 再校一次(此刻视口
        # 高度/列数可能还不是最终值)
        self.content_lay.activate()
        self._update_visible_blocks()
        QTimer.singleShot(0, self._update_visible_blocks)
        # 初次打开时页面尚未布局, 列数按陈旧宽度算(曾固定4列)——布局
        # 稳定后再校正一次(列数没变则直接返回, 无开销)
        QTimer.singleShot(0, self._on_relayout)

    def _file_status_for_paint(self) -> dict:
        """刷新画「原图离线/文件丢失」用的状态(WP-V2 2026-12-13): 缓存
        新鲜直接用; 过期就按库里上次扫描回写的 photos.missing 先拼一份
        (不碰磁盘, 刷新不被0.7~1.7秒的全库扫描挡住), 同时发起一次后台
        扫描, 扫完与画的不一致由 _file_status_done 重画。任何一步出错都
        退回「全部可用」的空结果, 不抛到界面。"""
        try:
            fs = self.lib.file_status_cached()
            if fs is not None:
                return fs
            fs = self.lib.file_status_known()
            self._file_status_scan()
            return fs
        except Exception:
            return {"offline": {}, "missing": [], "n_offline": 0}

    def _file_status_scan(self):
        """发起一次后台全库扫描(同一时刻至多一个): 行快照在界面线程取好,
        作业里只做纯文件系统判定(classify_paths), 不碰数据库。"""
        if self._scan_running or self._scan_stop.get("stop"):
            return
        try:
            rows = self.lib.file_status_rows()
        except Exception:
            return
        # 记下快照代数(WP-V2代际守卫): 快照之后库状态若被推进过(relink
        # 的 invalidate / 同步扫描), 回传时对不上号就整份丢弃重扫
        gen = getattr(self.lib, "_fs_gen", 0)
        self._scan_running = True
        self._scan_pool.start(_FileScanJob(rows, gen, self._scan_sig,
                                           self._scan_stop))

    def _file_status_done(self, gen: int, cls: dict):
        """扫描完成(界面线程): 回写 photos.missing + 记缓存; 与上次画上去
        的不一致才重画——页面可见立刻刷, 不可见记脏标记等下次刷新(切回
        时间线不停留在旧标记)。不会死循环: 重画时缓存刚刚刷新, 走
        file_status_cached 分支, 不再发起扫描。
        代际守卫(WP-V2): 快照期间库状态被推进过(relink/同步扫描推了
        代数)或在退出中 → 整份丢弃不回写, 并立刻按当前库状态重扫一遍
        (页面隐藏也重扫, 重画交给脏标记)——否则旧结果会把刚修好的照片
        又写成丢失、还挂进3秒缓存, 看起来像「重新链接没生效」。"""
        self._scan_running = False
        if gen != getattr(self.lib, "_fs_gen", 0) \
                or self._scan_stop.get("stop"):
            self._file_status_scan()
            return
        try:
            fs = self.lib.apply_file_status(cls)
        except Exception:
            return
        now = ({i for ids in fs["offline"].values() for i in ids}
               | set(fs["missing"]))
        if now == self._offline_ids | self._missing_ids:
            return                 # 与画的一致: 用户看到的已经是对的
        if self.isVisible():
            self.refresh(force=True)
        else:
            self._fs_dirty = True

    def _open(self, photo_id: int, ids: list[int]):
        from ..viewer import open_photo_viewer
        open_photo_viewer(self.lib, self.win, photo_id, ids,
                          owner=self.win, on_closed=self.refresh,
                          viewer_cls=PhotoViewer)
