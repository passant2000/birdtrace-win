# -*- coding: utf-8 -*-
"""作品集页(UI重设计c4, 补⑮"只能加不能看"缺口): 页内 list↔detail 双模式
(仿 species_page)。list=作品集卡片(封面=集内美学最高照); detail=集内照片
网格 + 在时间线查看 / 导出本集 / 选择移出。数据层全复用 collections_*
现成接口, db 零 schema 改动。"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QMenu, QMessageBox,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .. import theme
from ..i18n import t, tn
from ..media import cached_thumbnail, ensure_thumbnail


class CollectionsPage(QWidget):
    def __init__(self, lib, win):
        super().__init__()
        self.lib = lib
        self.win = win
        self._mode = "list"          # list | detail
        self._cur_cid: int | None = None
        self._sel_mode = False
        self._sel: set[int] = set()
        self._detail_cols_used = None
        self._detail_items: dict[int, object] = {}
        self.sel_bar = None
        self.sel_count = None
        self.all_btn = None
        # R10: 详情网格随窗口宽度重排(防抖, 与鸟种详情同款)
        self._relayout_timer = QTimer(self)
        self._relayout_timer.setSingleShot(True)
        self._relayout_timer.setInterval(220)
        self._relayout_timer.timeout.connect(self._relayout_detail)
        self._build_ui()
        self.refresh()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._mode == "detail" and self._cur_cid is not None:
            self._relayout_timer.start()

    def _relayout_detail(self):
        """详情模式列数变化时重建(保留滚动位置/选中态)。"""
        if self._mode != "detail" or self._cur_cid is None:
            return
        from ..theme.widgets import grid_cols_for, grid_tile_of
        cols = grid_cols_for(self.width(), grid_tile_of(self.lib))
        if cols != self._detail_cols_used:
            self._detail_cols_used = cols
            self._show_detail(self._cur_cid, restore=True)

    # ---------- UI ----------
    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)

        from ..theme.widgets import PageHeader
        head = QHBoxLayout()
        # R8(5.8): 副标题独占标题/动作行下方一整行(可换行), 完整显示关系说明
        self.title = PageHeader(t("作品集", "Collections"),
                                subtitle=self._list_note(),
                                subtitle_below=True)
        head.addWidget(self.title, 1)
        # 持久按钮组(实测反馈3修复): 只建一次按模式显隐——原实现每次
        # refresh 都 add_action 一个新建"返回列表", 切几次页就堆几个
        self.new_btn = QPushButton(t("＋ 新建作品集", "＋ New collection"))
        self.new_btn.setObjectName("Primary")
        self.new_btn.setCursor(Qt.PointingHandCursor)
        self.new_btn.clicked.connect(self._new_collection)
        self.title.add_action(self.new_btn)
        # 导入作品集清单(WP-G2): 与「＋新建作品集」并排, 只在 list 模式出现
        self.import_btn = QPushButton(t("导入作品集…", "Import collections…"))
        self.import_btn.setToolTip(t(
            "从「导出作品集清单」生成的 JSON 文件把作品集导入本图库",
            "Import collections into this library from a JSON manifest "
            "written by \"Export manifest…\""))
        self.import_btn.setCursor(Qt.PointingHandCursor)
        self.import_btn.clicked.connect(self._import_collections)
        self.title.add_action(self.import_btn)
        # 由「保留」更新作品集(收口与长远 WP-M M3「保留就是作品」)
        self.sync_btn = QPushButton(t("由「保留」更新作品集…",
                                      "Update from Keep…"))
        self.sync_btn.setToolTip(t(
            "把「保留作品」作品集同步成当前所有打了「保留」的照片"
            "（没有这个作品集就先创建）",
            "Sync the \"Kept photos\" collection with every photo marked "
            "Keep (creating it if needed)"))
        self.sync_btn.setCursor(Qt.PointingHandCursor)
        self.sync_btn.clicked.connect(self._sync_from_keep)
        self.title.add_action(self.sync_btn)
        self.back_btn = QPushButton(t("← 返回列表", "← Back"))
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.clicked.connect(self._back)
        self.title.add_action(self.back_btn)
        self.view_btn = QPushButton(t("在时间线查看", "View in timeline"))
        self.view_btn.setToolTip(t(
            "跳到时间线并按本作品集过滤（再点筛选条「作品集: 全部」还原）",
            "Jump to the timeline filtered by this collection"))
        self.view_btn.setCursor(Qt.PointingHandCursor)
        self.view_btn.clicked.connect(self._view_in_timeline)
        self.title.add_action(self.view_btn)
        # P2-13: 详情「添加照片」→ 时间线选择模式(带目标集上下文)
        self.add_btn = QPushButton(t("添加照片", "Add photos"))
        self.add_btn.setToolTip(t(
            "跳到时间线并进入选择模式：选中照片后点「加入作品集…」加入本集",
            "Jump to the timeline in select mode: select photos, then use "
            "\"Add to collection…\" to add them to this collection"))
        self.add_btn.setCursor(Qt.PointingHandCursor)
        self.add_btn.clicked.connect(self._add_photos)
        self.title.add_action(self.add_btn)
        self.export_btn = QPushButton(t("导出…", "Export…"))
        self.export_btn.setToolTip(t(
            "导出画册 PDF（A4 排版，可直接分享/打印）或按本集范围导出原图",
            "Export this collection as an A4 album PDF, or export the "
            "original files via the export wizard"))
        self.export_btn.setCursor(Qt.PointingHandCursor)
        from ..theme.widgets import make_menu, mark_menu_button
        m = make_menu(self.export_btn)
        m.addAction(t("导出画册 PDF…", "Album PDF…"), self._export_pdf)
        m.addAction(t("导出原图…（导出向导）", "Originals… (wizard)"),
                    self._export_this)
        m.addSeparator()
        # 作品集清单(WP-G2): 本集 members 用 file_hash 表示, 可在别的图库导入
        m.addAction(t("导出作品集清单…", "Export manifest…"),
                    self._export_manifest)
        m.addAction(t("导出全部作品集…", "Export all collections…"),
                    self._export_all_manifest)
        self.export_btn.setMenu(m)
        mark_menu_button(self.export_btn)     # 右侧留箭头位+主题色自绘箭头
        self.title.add_action(self.export_btn)
        self.sel_btn = QPushButton(t("选择", "Select"))
        self.sel_btn.setCheckable(True)
        self.sel_btn.setCursor(Qt.PointingHandCursor)
        self.sel_btn.clicked.connect(self._toggle_sel)
        self.title.add_action(self.sel_btn)
        lay.addLayout(head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.content = QWidget()
        self.content_lay = QVBoxLayout(self.content)
        self.content_lay.setContentsMargins(0, 0, 16, 24)
        self.content_lay.setSpacing(14)
        self.scroll.setWidget(self.content)
        lay.addWidget(self.scroll, 1)

    # ---------- 数据 ----------
    def refresh(self):
        if self._mode == "detail" and self._cur_cid is not None:
            exists = self.lib.conn.execute(
                "SELECT 1 FROM collections WHERE id=?",
                (self._cur_cid,)).fetchone()
            if not exists:
                self._mode = "list"
                self._cur_cid = None
        if self._mode == "list":
            self._show_list()
        else:
            self._show_detail(self._cur_cid, restore=True)

    def on_page_hidden(self):
        pass

    # ---------- list 模式 ----------
    @staticmethod
    def _keep_note() -> str:
        """R8(5.8/8.8 C-32): 列表副标题——作品集与「保留」的关系说明。"""
        return t(
            "作品集是你按主题自选的相册；「保留」是长期去留决定。两者互相"
            "独立——可以让「保留作品」集与当前所有保留照片同步，但之后"
            "不会自动跟随。",
            "Collections are albums you curate by theme; Keep is a long-term "
            "decision. They are independent — you can sync the “Kept photos” "
            "collection with everything marked Keep, but it does not follow "
            "along afterwards.")

    def _list_note(self) -> str:
        """P2-1: 作品集总数(原首页档案统计) + 与「保留」的关系说明。"""
        n = len(self.lib.collections_list())
        return tn(f"{n} 个作品集 · ", f"{n} collection · ",
                  f"{n} collections · ", n) + self._keep_note()

    def _detail_summary(self, name: str, st: dict) -> str:
        """R8: 详情页标题下摘要行(数据来自 collection_stats)。"""
        n = int(st.get("n") or 0)
        m = int(st.get("species") or 0)
        parts = [tn(f"{n} 张", f"{n} photo", f"{n} photos", n),
                 tn(f"{m} 种", f"{m} species", f"{m} species", m)]
        a, b = (st.get("first") or "")[:7], (st.get("last") or "")[:7]
        if a and b:
            parts.append(f"{a} ~ {b}")
        parts.append(t("手动维护的作品集", "manually curated"))
        if name in ("保留作品", "Kept photos"):
            parts.append(t(
                "可用「由「保留」更新作品集…」与保留照片同步",
                "sync with Keep via \"Update from Keep…\""))
        return " · ".join(parts)

    def _show_list(self):
        self._clear_content()
        self.title.set_title(t("作品集", "Collections"))
        self.title.set_subtitle(self._list_note())
        self.new_btn.setVisible(True)
        self.import_btn.setVisible(True)
        self.sync_btn.setVisible(True)
        for b in ("back_btn", "view_btn", "add_btn", "export_btn", "sel_btn"):
            getattr(self, b).setVisible(False)
        # 智能视图(收口与长远 WP-M M3): 保留/★4+/待定 三张实时计数卡,
        # 点击跳时间线并套用对应筛选(接口由主窗口 show_timeline_filtered 提供)
        self.content_lay.addWidget(self._smart_views_row())
        cols_all = self.lib.collections_list()
        if not cols_all:
            empty = QFrame()
            empty.setObjectName("Card")
            ev = QVBoxLayout(empty)
            ev.setContentsMargins(24, 28, 24, 28)
            ev.setSpacing(10)
            big = QLabel(t("还没有作品集", "No collections yet"))
            big.setAlignment(Qt.AlignHCenter)
            big.setStyleSheet(f"font-size:17px;font-weight:700;"
                              f"color:{theme.LABEL};background:transparent;")
            ev.addWidget(big)
            hint = QLabel(t(
                "作品集=主题精选辑（猛禽专题 / 某次旅行 / 中国鸟类…）。\n"
                "入口：时间线 → 选择 → 选中照片 → 「加入作品集…」；"
                "鸟种详情照片也可从查看器右栏「标签/作品集…」勾入。",
                "A collection is a themed selection (raptors / a trip / "
                "China birds…).\nAdd photos via Timeline → Select → "
                "\"Add to collection…\", or from the viewer's right panel "
                "\"Tags & collections…\"."))
            hint.setAlignment(Qt.AlignHCenter)
            hint.setWordWrap(True)
            hint.setObjectName("Hint")
            ev.addWidget(hint)
            self.content_lay.addWidget(empty)
            self.content_lay.addStretch(1)
            return
        grid_widget = QWidget()
        grid = QGridLayout(grid_widget)
        grid.setContentsMargins(0, 0, 0, 12)
        grid.setSpacing(14)
        cw = 220
        cols = max(2, (self.width() - 60) // (cw + 14))
        for i, c in enumerate(cols_all):
            card = self._collection_card(c)
            grid.addWidget(card, i // cols, i % cols)
        grid.setColumnStretch(cols, 1)
        self.content_lay.addWidget(grid_widget)
        self.content_lay.addStretch(1)

    def _collection_card(self, c: dict) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        card.setFixedWidth(220)
        card.setCursor(Qt.PointingHandCursor)
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)
        cover = QLabel()
        cover.setFixedSize(196, 130)
        cover.setAlignment(Qt.AlignCenter)
        cover.setStyleSheet(f"background:{theme.FILL};border-radius:10px;")
        cid = c["id"]
        cov_pid = self.lib.collection_cover(cid)
        if cov_pid is not None:
            row = self.lib.conn.execute(
                "SELECT path, file_hash FROM photos WHERE id=?",
                (cov_pid,)).fetchone()
            if row and row["path"]:
                tp = cached_thumbnail(self.lib.root, row["file_hash"], 392) \
                    or ensure_thumbnail(self.lib.root, row["path"],
                                        row["file_hash"], 392)
                if tp:
                    pm = QPixmap(str(tp))
                    if not pm.isNull():
                        cover.setPixmap(pm.scaled(
                            cover.size(), Qt.KeepAspectRatioByExpanding,
                            Qt.SmoothTransformation))
        v.addWidget(cover)
        name = QLabel(c["name"])
        name.setWordWrap(True)
        name.setStyleSheet(f"font-size:15px;font-weight:700;"
                           f"color:{theme.LABEL};background:transparent;")
        v.addWidget(name)
        st = self.lib.collection_stats(cid)
        span = ""
        if st["first"]:
            # 跨月只到月(2024-05~2025-12), 旧版两个完整日期拼起来超出卡片宽,
            # 被截成"2024-05-12~2025-12-…"
            a, b = (st["first"] or "")[:10], (st["last"] or "")[:10]
            if a == b:
                span = f" · {a}"
            elif a[:7] == b[:7]:
                span = f" · {a}~{b[5:]}"
            else:
                span = f" · {a[:7]}~{b[:7]}"
        meta = QLabel(
            tn(f"{st['n']} 张 · {st['species']} 种",
               f"{st['n']} photo · {st['species']} species",
               f"{st['n']} photos · {st['species']} species", st['n']))
        meta.setObjectName("Hint")
        v.addWidget(meta)
        if span:
            # 时间范围单独一行: 和张数挤一行时英文放不下被截("2024-05~20")
            sp_lab = QLabel(span.lstrip(" ·"))
            sp_lab.setObjectName("Hint")
            v.addWidget(sp_lab)
        # 点击→detail; 右键→重命名/删除
        card.mousePressEvent = lambda e, _cid=cid: (
            self._context_menu(_cid) if e.button() == Qt.RightButton
            else self._open_detail(_cid))
        return card

    def _context_menu(self, cid: int):
        from PySide6.QtGui import QCursor
        name = self.lib.conn.execute(
            "SELECT name FROM collections WHERE id=?", (cid,)).fetchone()
        if not name:
            return
        from ..theme.widgets import make_menu
        m = make_menu(self)
        a_ren = m.addAction(t("重命名…", "Rename…"))
        m.addSeparator()
        a_del = m.addAction(t("删除作品集…", "Delete collection…"))
        act = m.exec(QCursor.pos())
        if act == a_ren:
            self._rename_collection(cid, name["name"])
        elif act == a_del:
            self._delete_collection(cid, name["name"])

    # ---------- 智能视图 / 由「保留」同步(WP-M M3) ----------
    def _smart_views_row(self) -> QWidget:
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(2, 2, 2, 2)
        h.setSpacing(10)
        cap = QLabel(t("智能视图", "Smart views"))
        cap.setStyleSheet(f"font-size:14px;font-weight:700;"
                          f"color:{theme.LABEL};background:transparent;")
        h.addWidget(cap)
        h.addSpacing(4)
        n_keep = self.lib.conn.execute(
            "SELECT COUNT(*) c FROM photos WHERE pick='keep'").fetchone()["c"]
        n_star = self.lib.conn.execute(
            "SELECT COUNT(*) c FROM photos WHERE IFNULL(rating,0)>=4"
        ).fetchone()["c"]
        n_pend = self.lib.conn.execute(
            "SELECT COUNT(*) c FROM photos WHERE pick='pending'"
        ).fetchone()["c"]
        # 名称/跳转参数与时间线筛选条一一对应; P2-15: ★4+ 是人工收藏
        # 语义(不改 rating/pick), 名称与提示写清楚避免与「保留」混淆
        for name, n, kw, tip in (
                (t("保留", "Keep"), n_keep, {"pick": "keep"},
                 t("在时间线查看所有标了「保留」的照片（实时计数，不是作品集）",
                   "View all photos marked Keep in the timeline (live count, "
                   "not a collection)")),
                (t("★4+ 精选（收藏）", "★4+ favourites"), n_star,
                 {"rating_min": 4},
                 t("★4 及以上的照片：你的人工收藏（与「保留」去留决定独立）",
                   "Photos rated ★4 or higher — your favourites (independent "
                   "of Keep decisions)")),
                (t("待定", "Pending"), n_pend, {"pick": "pending"},
                 t("所有标了「待定」的照片",
                   "All photos marked Pending"))):
            h.addWidget(self._smart_card(name, n, kw, tip))
        h.addStretch(1)
        return row

    def _smart_card(self, name: str, n: int, kw: dict, tip: str = "") -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        card.setCursor(Qt.PointingHandCursor)
        card.setToolTip(tip or t("在时间线查看", "View in timeline"))
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 8, 16, 8)
        v.setSpacing(2)
        num = QLabel(str(n))
        # R8/B6: 与首页「我的档案」卡一致, 数字用正文色 LABEL(原 BLUE)
        num.setStyleSheet(f"font-size:20px;font-weight:700;"
                          f"color:{theme.LABEL};background:transparent;")
        num.setAlignment(Qt.AlignHCenter)
        v.addWidget(num)
        cap = QLabel(name)
        cap.setObjectName("Hint")
        cap.setAlignment(Qt.AlignHCenter)
        v.addWidget(cap)
        card.mousePressEvent = lambda e: self._open_smart_view(kw)
        return card

    def _open_smart_view(self, kw: dict):
        fn = getattr(self.win, "show_timeline_filtered", None)
        if callable(fn):
            fn(**kw)
        else:                      # 主窗口没有该接口时退化为只切到时间线
            self.win.switch_to("timeline")

    def _sync_from_keep(self):
        """由「保留」更新作品集: 名为「保留作品」/"Kept photos" 的集
        就整体同步成当前所有保留照片, 没有就先创建。"""
        row = self.lib.conn.execute(
            "SELECT id FROM collections WHERE name IN (?, ?)",
            ("保留作品", "Kept photos")).fetchone()
        cid = row["id"] if row else \
            self.lib.collection_create(t("保留作品", "Kept photos"))
        res = self.lib.collection_sync_from_pick(cid, "keep")
        QMessageBox.information(
            self, t("保留作品", "Kept photos"),
            t(f"新增 {res['added']} 张、移出 {res['removed']} 张、"
              f"共 {res['total']} 张",
              f"Added {res['added']}, removed {res['removed']}, "
              f"{res['total']} in total"))
        self.refresh()

    # ---------- detail 模式 ----------
    def _open_detail(self, cid: int):
        self._mode = "detail"
        self._cur_cid = cid
        self._sel_mode = False
        self._sel = set()
        self._show_detail(cid)

    def _show_detail(self, cid: int | None, restore: bool = False):
        if cid is None:
            self._mode = "list"
            return self._show_list()
        self._clear_content()
        self._detail_items = {}
        self.sel_bar = None
        self.sel_count = None
        self.all_btn = None
        row = self.lib.conn.execute(
            "SELECT name FROM collections WHERE id=?", (cid,)).fetchone()
        name = row["name"] if row else "?"
        self.title.set_title(name)
        self.title.set_subtitle(
            self._detail_summary(name, self.lib.collection_stats(cid)))
        self.new_btn.setVisible(False)

        # 头部动作(持久按钮, _build_ui 建一次): 本模式显隐切换
        self.new_btn.setVisible(False)
        self.import_btn.setVisible(False)
        self.sync_btn.setVisible(False)
        for b in ("back_btn", "view_btn", "add_btn", "export_btn", "sel_btn"):
            getattr(self, b).setVisible(True)

        pids = self.lib.collection_photos_of(cid)
        if not pids:
            empty = QLabel(t("这个作品集还是空的——点上方「添加照片」，或在"
                             "时间线选中照片后「加入作品集…」",
                             "This collection is empty — click \"Add photos\" "
                             "above, or select photos on the timeline and "
                             "\"Add to collection…\""))
            empty.setObjectName("Hint")
            self.content_lay.addWidget(empty)
            self.content_lay.addStretch(1)
            self._sync_sel_ui()
            return

        # 移出工具条(选择模式)
        self.sel_bar = QFrame()
        self.sel_bar.setObjectName("Card")
        sb = QHBoxLayout(self.sel_bar)
        sb.setContentsMargins(16, 10, 16, 10)
        sb.setSpacing(8)
        self.sel_count = QLabel(t("已选 0 张", "0 selected"))
        self.sel_count.setStyleSheet(
            f"font-size:14px;font-weight:700;color:{theme.BLUE};"
            "background:transparent;")
        sb.addWidget(self.sel_count)
        sb.addStretch(1)
        # P2-13: 全选/全不选(只作用于本集)
        self.all_btn = QPushButton(t("全选", "Select all"))
        self.all_btn.setCursor(Qt.PointingHandCursor)
        self.all_btn.clicked.connect(self._select_all)
        sb.addWidget(self.all_btn)
        self.rm_btn = QPushButton(t("移出本集", "Remove from collection"))
        self.rm_btn.setCursor(Qt.PointingHandCursor)
        self.rm_btn.clicked.connect(self._remove_selected)
        sb.addWidget(self.rm_btn)
        done = QPushButton(t("完成", "Done"))
        done.setCursor(Qt.PointingHandCursor)
        done.clicked.connect(self._toggle_sel)
        sb.addWidget(done)
        self.sel_bar.setVisible(False)
        self.content_lay.addWidget(self.sel_bar)

        from ..theme.widgets import PhotoGridItem, grid_cols_for, grid_tile_of
        tile = grid_tile_of(self.lib)
        grid_widget = QWidget()
        grid = QGridLayout(grid_widget)
        grid.setContentsMargins(0, 0, 0, 12)
        grid.setSpacing(10)
        # R10-a/K9: 列数下限 1(原 max(3) 在 860 宽放不下→横向滚动条)
        cols = grid_cols_for(self.width(), tile)
        self._detail_cols_used = cols
        for i, pid in enumerate(pids):
            row = self.lib.conn.execute(
                "SELECT path, file_hash FROM photos WHERE id=?",
                (pid,)).fetchone()
            pm = None
            if row and row["path"]:
                tsize = max(256, tile)
                tp = cached_thumbnail(self.lib.root, row["file_hash"], tsize) \
                    or ensure_thumbnail(self.lib.root, row["path"],
                                        row["file_hash"], tsize)
                if tp:
                    pm = QPixmap(str(tp))
            item = PhotoGridItem(pm, tile=tile)
            item.setCursor(Qt.PointingHandCursor)
            self._detail_items[pid] = item
            if self._sel_mode:
                item.set_selected(pid in self._sel)
                item.mousePressEvent = lambda e, p=pid, it=item: \
                    self._sel_click(p, it)
            else:
                ids = list(pids)
                item.mousePressEvent = lambda e, p=pid, i2=ids: \
                    self._open(p, i2)
            grid.addWidget(item, i // cols, i % cols)
        grid.setColumnStretch(cols, 1)
        self.content_lay.addWidget(grid_widget)
        self.content_lay.addStretch(1)
        self._sync_sel_ui()

    # ---------- 选择/移出 ----------
    def _toggle_sel(self):
        self._sel_mode = not self._sel_mode
        if not self._sel_mode:
            self._sel = set()
        self._show_detail(self._cur_cid, restore=True)

    def _sel_click(self, pid: int, item):
        if pid in self._sel:
            self._sel.discard(pid)
        else:
            self._sel.add(pid)
        item.set_selected(pid in self._sel)
        self._sync_sel_ui()

    def _select_all(self):
        """P2-13: 全选/全不选本集照片(就地更新选中态, 不重建网格)。"""
        if self._cur_cid is None:
            return
        pids = set(self._detail_items) or set(
            self.lib.collection_photos_of(self._cur_cid))
        if not pids:
            return
        if self._sel >= pids:
            self._sel = set()
        else:
            self._sel = set(pids)
        for pid, it in self._detail_items.items():
            try:
                it.set_selected(pid in self._sel)
            except RuntimeError:
                pass
        self._sync_sel_ui()

    def _sync_sel_ui(self):
        bar = getattr(self, "sel_bar", None)
        if bar is not None:
            bar.setVisible(self._sel_mode)
        cnt = getattr(self, "sel_count", None)
        if cnt is not None:
            cnt.setText(t(f"已选 {len(self._sel)} 张",
                          f"{len(self._sel)} selected"))
        all_btn = getattr(self, "all_btn", None)
        if all_btn is not None:
            pids = set(self._detail_items)
            all_btn.setText(t("全不选", "Deselect all")
                            if pids and self._sel >= pids
                            else t("全选", "Select all"))
            all_btn.setEnabled(self._sel_mode)
        btn = getattr(self, "sel_btn", None)
        if btn is not None:
            btn.setChecked(self._sel_mode)

    def _remove_selected(self):
        if not self._sel or self._cur_cid is None:
            return
        mem = self.lib.collection_photos_of(self._cur_cid)
        self.lib.collection_set_photos(
            self._cur_cid, [p for p in mem if p not in self._sel])
        self._sel = set()
        self._show_detail(self._cur_cid, restore=True)

    # ---------- 动作 ----------
    def _back(self):
        self._mode = "list"
        self._cur_cid = None
        self._sel_mode = False
        self._sel = set()
        self.refresh()

    def _view_in_timeline(self):
        if self._cur_cid is None:
            return
        self.win.switch_to("timeline")
        tl = self.win.pages.get("timeline")
        if tl is not None and hasattr(tl, "apply_collection_filter"):
            tl.apply_collection_filter(self._cur_cid)

    def _add_photos(self):
        """P2-13: 跳时间线并进入选择模式, 带目标作品集上下文。"""
        if self._cur_cid is None:
            return
        row = self.lib.conn.execute(
            "SELECT name FROM collections WHERE id=?",
            (self._cur_cid,)).fetchone()
        name = row["name"] if row else ""
        fn = getattr(self.win, "open_timeline_for_collection", None)
        if callable(fn):
            fn(self._cur_cid)
        else:
            self.win.switch_to("timeline")
            pages = getattr(self.win, "pages", None)
            tl = pages.get("timeline") if hasattr(pages, "get") else None
            if tl is not None:
                if not getattr(tl, "_select_mode", False):
                    enter = getattr(tl, "_enter_select", None)
                    if callable(enter):
                        enter()
                    else:
                        toggle = getattr(tl, "_toggle_select", None)
                        if callable(toggle):
                            toggle()
                try:
                    tl._collection_add_target = self._cur_cid
                except Exception:
                    pass
        if name:
            try:
                from .notify_popup import NotifyPopup
                NotifyPopup.show(self.win, t(
                    f"为「{name}」添加照片：选中照片后点「加入作品集…」选择本集",
                    f"Adding photos to \"{name}\": select photos, then click "
                    f"\"Add to collection…\" and pick this collection"),
                    ms=6000)
            except Exception:
                pass

    def _export_this(self):
        if self._cur_cid is None:
            return
        from .export_dialog import ExportDialog
        dlg = ExportDialog(self.lib, self.win, preset_collection=self._cur_cid)
        dlg.exec()

    def _export_pdf(self):
        """导出画册 PDF(实测反馈3b): A4排版封面+作品页, 设计规范版式。"""
        if self._cur_cid is None:
            return
        from .collection_pdf import export_collection_pdf
        export_collection_pdf(self.lib, self.win, self._cur_cid)

    # ---------- 作品集清单导出/导入(收口与长远 WP-G2) ----------
    def _export_manifest(self):
        """导出作品集清单(JSON): 只导当前这一集。"""
        if self._cur_cid is None:
            return
        self._manifest_save_dialog([self._cur_cid])

    def _export_all_manifest(self):
        """导出作品集清单(JSON): 全部作品集合成一份。"""
        self._manifest_save_dialog(None)

    def _manifest_save_dialog(self, collection_ids):
        """选路径→写清单文件: UTF-8、ensure_ascii=False、缩进2(用户可看
        可手改); 默认文件名里的集名做文件名安全处理; 起始目录走 prefs
        (用途名 collections_io), 选完记住。"""
        from ..core import prefs
        default = t("鸟迹作品集-全部", "BirdTrace collections-All")
        if collection_ids:
            row = self.lib.conn.execute(
                "SELECT name FROM collections WHERE id=?",
                (collection_ids[0],)).fetchone()
            if row:
                default = (t("鸟迹作品集-", "BirdTrace collections-")
                           + self._safe_filename(row["name"]))
        start = prefs.last_dir(self.lib, "collections_io", Path.home())
        path, _ = QFileDialog.getSaveFileName(
            self, t("导出作品集清单", "Export collections manifest"),
            str(start / f"{default}.json"), "JSON (*.json)")
        if not path:
            return
        prefs.set_last_dir(self.lib, "collections_io", path)
        data = self.lib.collections_export_json(collection_ids)
        Path(path).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _safe_filename(name: str) -> str:
        """集名→文件名安全段: 去掉 Windows 文件名禁用字符。"""
        for ch in '\\/:*?"<>|':
            name = name.replace(ch, "")
        return name.strip() or t("作品集", "collection")

    def _import_collections(self):
        """导入作品集清单: 读文件与 json.loads 在页面做, 坏 JSON 与
        格式/版本不对统一报「不是鸟迹的作品集清单文件」; 结束报
        新建集数 / 关联张数 / 不在本库的张数。"""
        from ..core import prefs
        start = prefs.last_dir(self.lib, "collections_io", Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self, t("导入作品集", "Import collections"), str(start),
            "JSON (*.json)")
        if not path:
            return
        prefs.set_last_dir(self.lib, "collections_io", path)
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        except Exception:
            data = None
        if not isinstance(data, dict):
            QMessageBox.warning(
                self, t("导入作品集", "Import collections"),
                t("不是鸟迹的作品集清单文件",
                  "This is not a BirdTrace collections manifest"))
            return
        try:
            res = self.lib.collections_import_json(data)
        except ValueError as e:
            QMessageBox.warning(
                self, t("导入作品集", "Import collections"), str(e))
            return
        QMessageBox.information(
            self, t("导入作品集", "Import collections"),
            t(f"导入 {res['collections']} 个作品集，关联 {res['linked']} 张，"
              f"{res['missing']} 张照片不在本库",
              f"Imported {res['collections']} collections, linked "
              f"{res['linked']} photos, {res['missing']} photos are not "
              f"in this library"))
        self.refresh()

    def _new_collection(self):
        name, ok = self._ask_name(t("新建作品集", "New collection"), "")
        if ok and name.strip():
            try:
                cid = self.lib.collection_create(name.strip())
            except ValueError:
                QMessageBox.information(
                    self, t("已存在", "Exists"),
                    t("同名作品集已存在，已为你打开。",
                      "A collection with this name already exists; "
                      "opening it."))
                row = self.lib.conn.execute(
                    "SELECT id FROM collections WHERE name=?",
                    (name.strip(),)).fetchone()
                self._open_detail(row["id"])
                return
            self._open_detail(cid)

    def _rename_collection(self, cid: int, old: str):
        name, ok = self._ask_name(t("重命名作品集", "Rename collection"), old)
        if not ok or not name.strip() or name.strip() == old:
            return
        try:
            self.lib.collection_rename(cid, name.strip())
        except ValueError:
            QMessageBox.warning(
                self, t("无法重命名", "Cannot rename"),
                t("名字为空或与其他作品集重名。", "The name is empty or "
                  "duplicates another collection."))
        self.refresh()

    def _delete_collection(self, cid: int, name: str):
        r = QMessageBox.question(
            self, t("删除作品集", "Delete collection"),
            t(f"删除作品集「{name}」？\n\n只解散本作品集与照片的关联，"
              "照片与其标注安全保留在库中。",
              f"Delete collection \"{name}\"?\n\nOnly the membership is "
              "removed; photos and their annotations stay in the library."),
            defaultButton=QMessageBox.No)
        if r == QMessageBox.Yes:
            self.lib.collection_delete(cid)
            if self._cur_cid == cid:
                self._cur_cid = None
                self._mode = "list"
            self.refresh()

    def _ask_name(self, title: str, text: str):
        from PySide6.QtWidgets import QInputDialog
        s, ok = QInputDialog.getText(
            self, title, t("名称：", "Name:"), QLineEdit.Normal, text)
        return (s or "").strip(), ok

    def _open(self, photo_id: int, ids: list[int]):
        from .viewer import open_photo_viewer
        open_photo_viewer(self.lib, self.win, photo_id, ids,
                          owner=self.win, on_closed=self.refresh)

    # ---------- 通用 ----------
    def _clear_content(self):
        while self.content_lay.count():
            it = self.content_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
