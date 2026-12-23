# -*- coding: utf-8 -*-
"""批量分享卡导出(0.8-⑥): 日期范围(+可选鸟种) → 每鸟种一张"最美"落盘。

"最美" = 美学分 × 置信度 最高, 且只取已确认或原始置信≥0.5的记录
(待复核错名不印进卡, 选取逻辑在 db.best_share_cards)。主题/署名/Life#/
拍摄参数 = 一次批量设置, 对整批生效(用户定"弹一次"——即本对话框的样式卡,
不做逐卡设置)。渲染复用 render_card 纯函数循环调用。

文件名: 拍摄日期_鸟种名.png; 原图离线的候选跳过并在结果中说明。
"""
from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path

from PySide6.QtCore import QDate, QEventLoop, Qt, QThread, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFrame,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMessageBox, QProgressBar, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from .. import theme
from ..core import prefs, regions
from ..core.sharecard import auto_text_scale, render_card, resolve_layout
from ..i18n import t, sname
from ..theme.widgets import (SegmentedControl, ThemedDateEdit, ToggleSwitch,
                             make_card)
from .share_dialog import (exif_parts_of, focus_point, iucn_of, pinyin_spaced,
                           rarity_info)


def _place_with_spot(row: dict, rid: str | None) -> str:
    """地点行: 市有值时=市·鸟点(⑫③升级), 否则 国别·省级·鸟点;
    分隔点统一紧排"·"; 简称优先(单卡同款)。"""
    spot = row.get("spot_short") or row.get("spot_name") or ""
    city = (row.get("spot_city") or "").strip()
    if city:
        return f"{city}·{spot}" if spot else city
    if not rid or rid == "GLOBAL":
        return spot
    place = regions.region_display(rid)
    if spot:
        place += "·" + spot
    return place


def _safe_name(s: str) -> str:
    """鸟种名 → 文件名安全串(鸟种名可能含"/"、空格等)。"""
    return re.sub(r'[\\/:*?"<>|\s]+', "_", s).strip("_") or "card"


class _CardsWorker(QThread):
    """批量出卡工作线程(P3): 渲染在此线程, 界面线程只收进度/结果;
    cancel() 后停在下一张之前(已出的卡保留); 渲染抛异常也照常回 done
    (带错误文本), 界面线程照常收尾——绝不让线程"无声死亡"。"""

    tick = Signal(int)                      # 完成张数(进度条)
    done = Signal(list, list, bool, str)    # (已导出路径, 离线标题, 是否取消,
                                            #  错误文本: ""=成功/取消)

    def __init__(self, dlg, cands: list[dict], out_dir: Path, style: dict):
        super().__init__()
        self._dlg = dlg                     # 只用其 lib 与 _card_info(库读+纯函数)
        self.cands = cands
        self.out_dir = out_dir
        self.style = style
        self._used: set[str] = set()        # 同计划内文件名去重(绝不覆盖)
        self._cancel = False

    def cancel(self):
        self._cancel = True

    @staticmethod
    def _place_no_replace(tmp: Path, dst: Path):
        """C3/C4: 原子落位且绝不覆盖已有文件；失败清理本次半成品。"""
        try:
            os.link(str(tmp), str(dst))
            try:
                tmp.unlink()
            except OSError:
                pass
            return
        except FileExistsError:
            raise
        except OSError:
            pass
        # 某些文件系统不支持硬链接：独占创建目标后复制临时文件内容
        fd = None
        try:
            fd = os.open(str(dst), os.O_WRONLY | os.O_CREAT | os.O_EXCL
                         | getattr(os, "O_BINARY", 0))
            with open(str(tmp), "rb") as fi:
                fo = os.fdopen(fd, "wb")
                fd = None
                with fo:
                    while True:
                        b = fi.read(1 << 20)
                        if not b:
                            break
                        fo.write(b)
                    fo.flush()
                    os.fsync(fo.fileno())
        except FileExistsError:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            raise
        except Exception:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            try:
                if os.path.lexists(str(dst)):
                    os.unlink(str(dst))
            except OSError:
                pass
            raise
        try:
            tmp.unlink()
        except OSError:
            pass

    def _pick_name(self, base: str) -> str:
        name = base
        seq = 2
        while True:
            dst_try = self.out_dir / f"{name}.png"
            if name not in self._used and not os.path.lexists(str(dst_try)):
                self._used.add(name)
                return name
            name = f"{base}_{seq}"
            seq += 1

    def run(self):
        exported: list[Path] = []
        offline: list[str] = []
        style = self.style
        theme_name = "dark" if style["theme"] == 1 else "light"
        tmp: Path | None = None
        try:
            for i, row in enumerate(self.cands):
                if self._cancel:
                    self.done.emit(exported, offline, True, "")
                    return
                self.tick.emit(i)
                tmp = None
                title = sname(row["cn"], row["en_name"])
                if not os.path.exists(row["path"]):
                    offline.append(title)
                    continue
                date = (row.get("taken_at") or "")[:10]
                base = f"{date}_{_safe_name(title)}"
                # C3: 同批次与目标目录已存在文件都绝不覆盖（冲突自动递增）
                name = self._pick_name(base)
                if style["res"] == 2:
                    # 原图档: 卡宽=照片像素宽(竖图即短边), 1:1零重采样
                    w = max(1200, int(row.get("width") or 2000))
                else:
                    w = 3000 if style["res"] == 1 else 2000
                layout = ("auto", "3:5", "3:4", "classic")[style["lay"]]
                # 自动默认分界线=无裁切线(与单卡同源, 按每张原图比例算)
                ts = 1.0
                try:
                    rw, rh = int(row["width"]), int(row["height"])
                    if rw > 0 and rh > 0:
                        key = resolve_layout(rw, rh, layout)
                        ts = auto_text_scale(rw, rh, key)
                except (KeyError, IndexError, TypeError, ValueError):
                    pass
                pm = render_card(row["path"], self._dlg._card_info(row, style),
                                 theme_name, width=w, layout=layout,
                                 text_scale=ts, rounded=style["rounded"])
                # C4: 先写同目录唯一临时文件；QPixmap.save 返回 False 视为失败
                tmp = self.out_dir / (
                    f".{name}.{uuid.uuid4().hex[:8]}.part.png")
                saved = pm.save(str(tmp), "PNG")
                if not saved or not tmp.is_file() or tmp.stat().st_size <= 0:
                    raise OSError("save failed for %s" % title)
                while True:
                    dst = self.out_dir / f"{name}.png"
                    try:
                        self._place_no_replace(tmp, dst)
                        tmp = None
                        break
                    except FileExistsError:
                        # 落位前竞态出现同名文件：换下一个不冲突名字
                        name = self._pick_name(base)
                exported.append(dst)
            self.done.emit(exported, offline, False, "")
        except Exception as e:
            # 出错收尾: 清理本次未落定临时文件；已成功导出的保留并准确报告
            try:
                if tmp is not None and os.path.lexists(str(tmp)):
                    tmp.unlink()
            except OSError:
                pass
            self.done.emit(exported, offline, False, str(e))
        finally:
            try:
                self._dlg.lib.close_thread_conn()
            except Exception:
                pass


class BatchShareDialog(QDialog):
    def __init__(self, lib, win, photo_ids: list[int] | None = None,
                 preset: tuple[str, str] | None = None):
        super().__init__(win)
        self.lib = lib
        self.win = win
        self._photo_ids = list(photo_ids) if photo_ids else None
        self._preset = preset          # (d1,d2)初始日期范围(0.8.6
                                      # 时间线: 默认=当前选中日期非今天)
        self._exported: list[Path] = []
        self._worker: _CardsWorker | None = None
        self._close_after = False      # 导出中点关闭: 先取消, 收尾后再关
        self._export_total = 0
        self._applying_preset = False  # 套用预设期间抑制"离开预设"回置
        self.setWindowTitle(t("批量分享卡", "Batch share cards")
                            if not self._photo_ids else
                            t(f"批量分享卡 · 已选 {len(self._photo_ids)} 张",
                              f"Batch share cards · {len(self._photo_ids)} selected"))
        self.setModal(True)
        self.setMinimumWidth(560)
        self._build_ui()
        if self._preset:
            self.quick_seg.setCurrent(-1)   # 已带日期范围, 快捷段不点亮
        self._update_count()

    # ---------- UI ----------
    def _build_ui(self):
        m = prefs.recall(self.lib, "batch_share")   # WP-P: 上次的选项
        # 15.4: 两张大卡片放进竖向滚动区, 对话框可缩到 1024×600;
        # 底部进度与动作行固定在滚动区外
        root_lay = QVBoxLayout(self)
        root_lay.setContentsMargins(20, 20, 20, 20)
        root_lay.setSpacing(12)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        scroll.setWidget(content)
        root_lay.addWidget(scroll, 1)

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
        today = QDate.currentDate()
        # 日期控件=ThemedDateEdit: 弹层里年份/月份都是下拉一点直达,
        # 配色跟随主题。此前日期旁还有"年份…"下拉, 与控件年份重复且
        # 常驻显示单一库年份=看着像坏的(用户2026-11-05反馈), 已移除。
        d1 = QDate.fromString(self._preset[0], "yyyy-MM-dd") if self._preset else None
        d2 = QDate.fromString(self._preset[1], "yyyy-MM-dd") if self._preset else None
        if self._preset and (not d1.isValid() or not d2.isValid()):
            d1 = d2 = None            # 非法预设回落今天
        if d1 and d2 and d1 > d2:
            d1, d2 = d2, d1
        self.from_date = ThemedDateEdit(d1 or today)
        drow.addWidget(self.from_date)
        drow.addSpacing(12)
        drow.addWidget(QLabel(t("到", "to")))
        self.to_date = ThemedDateEdit(d2 or today)
        drow.addWidget(self.to_date)
        drow.addStretch(1)
        rc.addLayout(drow)

        srow = QHBoxLayout()
        srow.addWidget(QLabel(t("鸟种", "Species")))
        # 每种张数(2026-11-04用户: 可选多张, 不足几张出几张)
        self.per_combo = QComboBox()
        for n in (1, 2, 3, 4):
            self.per_combo.addItem(t(f"每种 {n} 张", f"{n} per species"), n)
        self.per_combo.setCurrentIndex(prefs.clamp_idx(m.get("per"), 0, 4))
        self.per_combo.currentIndexChanged.connect(lambda _i: self._update_count())
        srow.addWidget(self.per_combo)
        self.species_combo = QLineEdit()
        self.species_combo.setReadOnly(True)
        srow.addWidget(self.species_combo, 1)
        b_pick = QPushButton(t("选择…", "Choose…"))
        b_pick.setCursor(Qt.PointingHandCursor)
        b_pick.clicked.connect(self._pick_species)
        srow.addWidget(b_pick)
        b_clear = QPushButton(t("清除", "Clear"))
        b_clear.setCursor(Qt.PointingHandCursor)
        b_clear.clicked.connect(self._clear_species)
        srow.addWidget(b_clear)
        rc.addLayout(srow)

        orow = QHBoxLayout()
        orow.addWidget(QLabel(t("导出到", "Export to")))
        # WP-P: 起始=上次导出目录, 没有才用默认
        self.dir_edit = QLineEdit(str(prefs.last_dir(
            self.lib, "batch_card_dir", self._default_dir())))
        orow.addWidget(self.dir_edit, 1)
        b_dir = QPushButton(t("浏览…", "Browse…"))
        b_dir.setCursor(Qt.PointingHandCursor)
        b_dir.clicked.connect(self._browse_dir)
        orow.addWidget(b_dir)
        rc.addLayout(orow)

        self.count_hint = QLabel()
        self.count_hint.setObjectName("Hint")
        self.count_hint.setWordWrap(True)
        rc.addWidget(self.count_hint)
        # 挑片指引(用户反馈: 自动"最美"≠想要的那张): 告诉用户可多选自选片
        # 走"分享卡…"逐张出卡。只在日期范围模式显示——清单模式(多选→分享卡…)
        # 本身就是用户自选片在用, 无需指引。按钮名与时间线实际文字一致。
        self.pick_hint = QLabel()
        self.pick_hint.setObjectName("Hint")
        self.pick_hint.setWordWrap(True)
        self.pick_hint.setText(t(
            "想自己挑片？在时间线点「选择」进入多选，勾选照片后点工具条上的"
            "「分享卡…」，会按所选照片逐张出卡。",
            "Want to pick the photos yourself? In the timeline, click "
            "Select, tick the photos, then click “Share cards…” in the "
            "toolbar — one card per selected photo."))
        self.pick_hint.setVisible(not self._photo_ids)
        rc.addWidget(self.pick_hint)
        lay.addWidget(range_card)

        style_card, sc = make_card(t("卡片样式（对整批生效）",
                                     "Card style (applies to the batch)"))
        # 预设行(WP-P): 与单卡分享同一套预设(card_presets); 只套样式不动文字
        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel(t("预设", "Preset")))
        self.preset_combo = QComboBox()
        self.preset_combo.setCursor(Qt.PointingHandCursor)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_selected)
        preset_row.addWidget(self.preset_combo, 1)
        self.preset_save_btn = QPushButton(t("存为预设…", "Save preset…"))
        self.preset_save_btn.setCursor(Qt.PointingHandCursor)
        self.preset_save_btn.clicked.connect(self._save_preset)
        preset_row.addWidget(self.preset_save_btn)
        self.preset_del_btn = QPushButton(t("删除预设", "Delete"))
        self.preset_del_btn.setCursor(Qt.PointingHandCursor)
        self.preset_del_btn.clicked.connect(self._delete_preset)
        self.preset_del_btn.setEnabled(False)   # 默认/内置不可删, 选中才点亮
        preset_row.addWidget(self.preset_del_btn)
        sc.addLayout(preset_row)
        self._reload_presets()

        theme_row = QHBoxLayout()
        theme_row.addWidget(QLabel(t("主题", "Theme")))
        self.theme_seg = SegmentedControl(
            [t("浅色", "Light"), t("深色", "Dark")],
            current=prefs.clamp_idx(m.get("theme"), 0, 2))
        theme_row.addWidget(self.theme_seg, 1)
        sc.addLayout(theme_row)

        # 圆角卡片开关(0.8.6用户; 与单卡共用库设置card_rounded)
        round_row = QHBoxLayout()
        round_row.addWidget(QLabel(t("圆角卡片", "Rounded corners")))
        round_row.addStretch(1)
        self.round_toggle = ToggleSwitch(
            self.lib.get_setting("card_rounded", "1") == "1")
        self.round_toggle.toggled.connect(
            lambda on: self.lib.set_setting("card_rounded",
                                             "1" if on else "0"))
        round_row.addWidget(self.round_toggle)
        sc.addLayout(round_row)

        # 分辨率档位(与单卡同款, 2026-11-10用户; 0.8.3加原图档)
        res_row = QHBoxLayout()
        res_row.addWidget(QLabel(t("分辨率", "Resolution")))
        self.res_seg = SegmentedControl([t("标准 2000", "Standard 2000"),
                                         t("高清 3000", "HD 3000"),
                                         t("原图", "Original")],
                                        current=prefs.clamp_idx(
                                            m.get("res"), 0, 3))
        self.res_seg.setToolTip(t(
            "原图档：卡片宽度=照片自身像素宽（竖图即原图短边），"
            "照片不做任何缩放；超大原图文件会非常大。",
            "Original: card width = photo's own pixels (the short side "
            "for portrait photos), photo untouched; very large originals "
            "produce very large files."))
        res_row.addWidget(self.res_seg, 1)
        sc.addLayout(res_row)

        # 版式(与单卡同款; 2026-11-17竖版改3:5即9:15): 自动=横3:4/竖3:5
        lay_row = QHBoxLayout()
        lay_row.addWidget(QLabel(t("版式", "Layout")))
        # 0.8.6: 英文段名缩短(3:5/3:4), 长英文挤溢出窄面板
        self.lay_seg = SegmentedControl(
            [t("自动", "Auto"), t("竖 3:5", "3:5"),
             t("横 3:4", "3:4"), t("经典", "Classic")],
            current=prefs.clamp_idx(m.get("lay"), 0, 4))
        self.lay_seg.setToolTip(t(
            "自动：每张照片按方向选版式（横图3:4，竖图/方图3:5）。\n"
            "3:5（=9:15）=小红书竖版全屏图文；3:4=信息流预览完整；"
            "经典=旧自适应。",
            "Auto: pick per photo by orientation (landscape 3:4, "
            "portrait/square 3:5).\n3:5 (= 9:15) is Xiaohongshu's "
            "fullscreen post; 3:4 previews fully in the feed; "
            "Classic = old adaptive."))
        lay_row.addWidget(self.lay_seg, 1)
        sc.addLayout(lay_row)

        life_row = QHBoxLayout()
        life_row.addWidget(QLabel(t("显示 Life # 序号", "Show Life #")))
        self.lifer_toggle = ToggleSwitch(bool(m.get("lifer", True)))
        life_row.addStretch(1)
        life_row.addWidget(self.lifer_toggle)
        sc.addLayout(life_row)

        name_row = QHBoxLayout()
        name_row.addWidget(QLabel(t("拍摄者", "Photographer")))
        self.name_edit = QLineEdit(
            m["name"] if isinstance(m.get("name"), str)
            else self.lib.copyright_defaults_get().get("creator", ""))
        self.name_edit.setPlaceholderText(t("留空则用照片EXIF署名",
                                            "Empty = use photo EXIF artist"))
        name_row.addWidget(self.name_edit, 1)
        sc.addLayout(name_row)

        exif_row = QHBoxLayout()
        exif_row.addWidget(QLabel(t("拍摄参数", "Camera data")))
        self.exif_toggle = ToggleSwitch(bool(m.get("exif", True)))
        exif_row.addStretch(1)
        exif_row.addWidget(self.exif_toggle)
        sc.addLayout(exif_row)

        # 鸟点上卡(0.8.3): 地点行追加" · 鸟点名"; 发稀有鸟记得关——
        # 分享卡常发公开平台, 鸟点=精确位置(防盗猎/骚扰)
        spot_row = QHBoxLayout()
        spot_row.addWidget(QLabel(t("显示鸟点", "Show birding spot")))
        self.spot_toggle = ToggleSwitch(bool(m.get("spot", True)))
        spot_row.addStretch(1)
        spot_row.addWidget(self.spot_toggle)
        sc.addLayout(spot_row)
        # 手动改任一样式=离开预设: 下拉回「默认」(套用预设期间由标记抑制)
        for w in (self.theme_seg, self.res_seg, self.lay_seg):
            w.changed.connect(self._on_style_touched)
        for w in (self.lifer_toggle, self.exif_toggle, self.spot_toggle,
                  self.round_toggle):
            w.toggled.connect(self._on_style_touched)
        lay.addWidget(style_card)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        prog_row = QHBoxLayout()
        prog_row.addWidget(self.progress, 1)
        # P3: 进度条旁的取消(导出进行中可见; 已出的卡保留)
        self.cancel_btn = QPushButton(t("取消", "Cancel"))
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.clicked.connect(self._cancel_export)
        self.cancel_btn.setVisible(False)
        prog_row.addWidget(self.cancel_btn)
        root_lay.addLayout(prog_row)

        row = QHBoxLayout()
        self.open_btn = QPushButton(t("打开导出文件夹", "Open export folder"))
        self.open_btn.setCursor(Qt.PointingHandCursor)
        self.open_btn.clicked.connect(self._open_dir)
        self.open_btn.setVisible(False)
        row.addWidget(self.open_btn)
        # 阶段3: 明确选中照片模式才提供「生成分享视频」; 日期范围模式不创建该按钮
        if self._photo_ids:
            self.video_btn = QPushButton(t("生成分享视频",
                                           "Generate share video"))
            self.video_btn.setCursor(Qt.PointingHandCursor)
            self.video_btn.clicked.connect(self._open_video)
            row.addWidget(self.video_btn)
        row.addStretch(1)
        self.go_btn = QPushButton(t("开始导出", "Start export"))
        self.go_btn.setObjectName("Primary")
        self.go_btn.setCursor(Qt.PointingHandCursor)
        self.go_btn.clicked.connect(self._export)
        row.addWidget(self.go_btn)
        root_lay.addLayout(row)

        # 信号 → 计数刷新
        self.from_date.dateChanged.connect(lambda _q: self._update_count())
        self.to_date.dateChanged.connect(lambda _q: self._update_count())
        # 内容已进滚动区: 默认高度沿用旧的 560×854(可用屏幕不够时夹到
        # 屏幕高 − 80); 仍可缩到 1024×600
        try:
            from PySide6.QtGui import QGuiApplication
            scr = QGuiApplication.primaryScreen()
            avail_h = scr.availableGeometry().height() if scr else 0
            h0 = min(854, avail_h - 80) if avail_h > 0 else 854
            self.resize(560, max(480, h0))
        except Exception:
            pass

    def _default_dir(self) -> Path:
        """默认导出目录(导出时才创建, 构造不落盘)。"""
        return Path.home() / "Pictures" / t("BirdTrace分享卡", "BirdTrace Cards")

    # ---------- 范围选择 ----------
    def _apply_quick(self, idx: int):
        """快捷范围: 今天/近7天/本月/今年/全部(2000-01-01起)。"""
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
            info = self.lib.species_info(dlg.selected_code)
            self.species_combo.setProperty("code", dlg.selected_code)
            self.species_combo.setText(
                sname(info["cn"], info["en"]) if info else dlg.selected_code)
            self._update_count()

    def _clear_species(self):
        self.species_combo.setProperty("code", None)
        self.species_combo.setText("")
        self._update_count()

    def _browse_dir(self):
        d = QFileDialog.getExistingDirectory(self, t("选择导出文件夹",
                                                     "Choose export folder"),
                                             self.dir_edit.text())
        if d:
            self.dir_edit.setText(d)
            prefs.set_last_dir(self.lib, "batch_card_dir", d)

    # ---------- 预设(WP-P, 单卡分享同款) ----------
    def _reload_presets(self, select_name: str | None = None):
        """重填预设下拉(默认 / 内置 / 用户存的); select_name 选中同名项。"""
        self._applying_preset = True
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        self.preset_combo.addItem(t("默认", "Default"), None)
        for p in prefs.card_presets_get(self.lib):
            self.preset_combo.addItem(prefs.preset_label(p), p)
        if select_name:
            for i in range(self.preset_combo.count()):
                d = self.preset_combo.itemData(i)
                if d and d.get("name") == select_name:
                    self.preset_combo.setCurrentIndex(i)
                    break
        self.preset_combo.blockSignals(False)
        self._applying_preset = False
        p = self.preset_combo.currentData()
        self.preset_del_btn.setEnabled(p is not None and not p.get("builtin"))

    def _on_preset_selected(self, _i: int):
        if getattr(self, "_applying_preset", False):
            return
        p = self.preset_combo.currentData()
        self.preset_del_btn.setEnabled(p is not None and not p.get("builtin"))
        self._apply_preset(p)

    def _apply_preset(self, p: dict | None):
        """套用预设(只动样式选项, 不动拍摄者/鸟种等文字输入)。None=默认。"""
        self._applying_preset = True
        try:
            if p is None:
                self.theme_seg.setCurrent(0)
                self.res_seg.setCurrent(0)
                self.lay_seg.setCurrent(0)
                self.lifer_toggle.setChecked(True)
                self.exif_toggle.setChecked(True)
                self.spot_toggle.setChecked(True)
                self.round_toggle.setChecked(True)
            else:
                self.theme_seg.setCurrent(prefs.clamp_idx(p.get("theme"), 0, 2))
                self.res_seg.setCurrent(prefs.clamp_idx(p.get("res"), 0, 3))
                self.lay_seg.setCurrent(prefs.clamp_idx(p.get("layout"), 0, 4))
                self.lifer_toggle.setChecked(bool(p.get("lifer", True)))
                self.exif_toggle.setChecked(bool(p.get("exif", True)))
                self.spot_toggle.setChecked(bool(p.get("spot", True)))
                self.round_toggle.setChecked(bool(p.get("rounded", True)))
        finally:
            self._applying_preset = False
        self._update_count()

    def _on_style_touched(self, *_a):
        """手动改任一样式选项=离开预设(下拉回「默认」)。"""
        if getattr(self, "_applying_preset", False):
            return
        if self.preset_combo.currentIndex() != 0:
            self.preset_combo.setCurrentIndex(0)
        self.preset_del_btn.setEnabled(False)

    def _save_preset(self):
        """存当前样式为预设(QInputDialog 取名, 同名覆盖)。"""
        cur = self.preset_combo.currentData()
        name, ok = QInputDialog.getText(
            self, t("存为预设", "Save as preset"),
            t("预设名称", "Preset name"),
            text="" if cur is None else cur.get("name", ""))
        if not ok:
            return
        name = name.strip()
        if not name:
            return
        prefs.card_preset_upsert(self.lib, {
            "name": name, "theme": self.theme_seg.currentIndex(),
            "layout": self.lay_seg.currentIndex(),
            "res": self.res_seg.currentIndex(),
            "lifer": self.lifer_toggle.isChecked(),
            "exif": self.exif_toggle.isChecked(),
            "rounded": self.round_toggle.isChecked(),
            "spot": self.spot_toggle.isChecked()})
        self._reload_presets(select_name=name)

    def _delete_preset(self):
        p = self.preset_combo.currentData()
        if p is None or p.get("builtin"):
            return              # 只许删用户存的(按钮对默认/内置置灰)
        prefs.card_preset_delete(self.lib, p["name"])
        self._reload_presets()

    def done(self, r):
        """关窗记住样式选项(WP-P); 导出进行中→先请求取消, 收尾后再关。"""
        if self._worker is not None and self._worker.isRunning():
            self._close_after = True
            self._worker.cancel()
            return
        prefs.remember(self.lib, "batch_share", {
            "per": self.per_combo.currentIndex(),
            "theme": self.theme_seg.currentIndex(),
            "res": self.res_seg.currentIndex(),
            "lay": self.lay_seg.currentIndex(),
            "lifer": self.lifer_toggle.isChecked(),
            "exif": self.exif_toggle.isChecked(),
            "spot": self.spot_toggle.isChecked(),
            "name": self.name_edit.text()})
        super().done(r)

    def _selected_code(self) -> str | None:
        return self.species_combo.property("code") or None

    def _update_count(self):
        if self._photo_ids:
            self.count_hint.setText(t(
                f"将按所选 {len(self._photo_ids)} 张照片逐张出卡（以照片当前鸟种命名）。",
                f"Exports one card per selected photo ({len(self._photo_ids)}), "
                "named by each photo's species."))
            return
        d1 = self.from_date.date().toString("yyyy-MM-dd")
        d2 = self.to_date.date().toString("yyyy-MM-dd")
        try:
            cands = self.lib.best_share_cards(d1, d2, self._selected_code(),
                                              self.per_combo.currentData() or 1)
        except Exception:
            cands = []
        n = len(cands)
        self.count_hint.setText(t(
            f"共 {n} 张（每鸟种 {self.per_combo.currentData() or 1} 张「最美」："
            "AI 美学×识别把握，仅已确认或识别把握≥0.5）",
            f"{n} cards ({self.per_combo.currentData() or 1} “best” per "
            "species: AI aesthetic × confidence; confirmed or "
            "confidence ≥ 0.5 only)"))

    # ---------- 导出 ----------
    def _card_info(self, row: dict, style: dict | None = None) -> dict:
        # P3: 工作线程里按导出开始时的样式快照出卡, 不再回读控件
        if style is None:
            style = {"lifer": self.lifer_toggle.isChecked(),
                     "name": self.name_edit.text(),
                     "spot": self.spot_toggle.isChecked(),
                     "exif": self.exif_toggle.isChecked()}
        code = row["eff_code"]
        title = sname(row["cn"], row["en_name"])
        pys = pinyin_spaced(title)
        if len(pys) != len(title):   # 非逐字汉字(英文名)不叠画拼音
            pys = []
        rid = row.get("region_id")
        rarity, pct, score = rarity_info(code, rid)
        # 署名单源化(1.0冲刺⑫同批⑰): cp.creator(照片级>库级)>EXIF Artist
        # >手填设置; 框内手填仍是最高(显式临时覆盖)
        cp = self.lib.effective_copyright(row.get("photo_id"))
        photographer = style["name"].strip() or \
            cp.get("creator") or (row.get("artist") or "").strip()
        # 框对准锚点(0.8.4保头): 眼睛点优先(惰性算一次落库)→框心→None
        focus = focus_point(self.lib, row, row)
        return {
            "cn": title,
            "cn_raw": row["cn"] or "",
            "en_raw": row["en_name"] or "",
            "pinyin": pys,
            "en": row["en_name"] or "",
            "sci": row["sci"] or "",
            "lifer_no": self.lib.lifer_no_for_species(code)
                        if style["lifer"] else None,
            "rarity": rarity,
            "rarity_pct": pct,
            "rarity_score": score,
            "iucn": iucn_of(self.lib, code),
            "photographer": photographer,
            "date": (row.get("taken_at") or "")[:10],
            "place": _place_with_spot(row, rid) if style["spot"]
                      else (regions.region_display(rid)
                            if rid and rid != "GLOBAL" else ""),
            "exif": exif_parts_of(row) if style["exif"] else {},
            "focus": focus,
        }

    def _export(self):
        d1 = self.from_date.date().toString("yyyy-MM-dd")
        d2 = self.to_date.date().toString("yyyy-MM-dd")
        cands = (self.lib.share_card_rows(self._photo_ids)
                 if self._photo_ids else
                 self.lib.best_share_cards(
                     d1, d2, self._selected_code(),
                     self.per_combo.currentData() or 1))
        if not cands:
            QMessageBox.information(self, t("批量分享卡", "Batch share cards"),
                                    t("该范围内没有可出卡的照片",
                                      "No eligible photos in this range"))
            return
        out_dir = Path(self.dir_edit.text().strip())
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        if not out_dir.is_dir():
            QMessageBox.warning(self, t("批量分享卡", "Batch share cards"),
                                t("导出文件夹不存在且无法创建",
                                  "Export folder missing and cannot be created"))
            return
        prefs.set_last_dir(self.lib, "batch_card_dir", out_dir)
        # P3: 渲染放工作线程(样式在按下时快照), 界面线程跑事件循环保持
        # 响应; 取消即停, 已出的卡保留
        style = {"theme": self.theme_seg.currentIndex(),
                 "res": self.res_seg.currentIndex(),
                 "lay": self.lay_seg.currentIndex(),
                 "lifer": self.lifer_toggle.isChecked(),
                 "exif": self.exif_toggle.isChecked(),
                 "spot": self.spot_toggle.isChecked(),
                 "rounded": self.round_toggle.isChecked(),
                 "name": self.name_edit.text()}
        self.go_btn.setEnabled(False)
        btn = getattr(self, "video_btn", None)
        if btn is not None:
            btn.setEnabled(False)
        self.cancel_btn.setVisible(True)
        self.progress.setVisible(True)
        self.progress.setRange(0, len(cands))
        self.progress.setValue(0)
        self._exported = []
        self._export_total = len(cands)
        self._worker = w = _CardsWorker(self, cands, out_dir, style)
        w.tick.connect(self.progress.setValue)
        w.done.connect(self._on_cards_done)
        loop = QEventLoop()
        w.done.connect(loop.quit)
        w.finished.connect(loop.quit)   # 线程异常退出也能收尾
        w.start()
        loop.exec()
        w.wait()                        # 等线程真正退出再放手(防"Destroyed
        self._worker = None             # while running")

    def _cancel_export(self):
        if self._worker is not None:
            self._worker.cancel()

    def _on_cards_done(self, exported: list, offline: list, cancelled: bool,
                       err: str = ""):
        self._worker = None
        self.progress.setValue(self._export_total)
        self.progress.setVisible(False)
        self.cancel_btn.setVisible(False)
        self.go_btn.setEnabled(True)
        btn = getattr(self, "video_btn", None)
        if btn is not None:
            btn.setEnabled(True)
        self._exported = list(exported)
        self.open_btn.setVisible(bool(self._exported))
        n, m = len(self._exported), self._export_total
        out_dir = Path(self.dir_edit.text().strip())
        if err:
            # P3 收尾兜底: 渲染线程异常也照常恢复界面并说明(出错的这张不计)
            title = t("导出失败", "Export failed")
            msg = t(f"出卡时出错，已停止：{err}",
                    f"Something went wrong while making the cards; "
                    f"stopped: {err}")
            if n:
                msg += "\n" + t(f"已完成 {n} 张，保留在\n{out_dir}",
                                f"{n} finished and kept in\n{out_dir}")
        else:
            title = t("批量分享卡", "Batch share cards")
            if cancelled:
                # P3: 已出的卡保留, 结果写完成数
                msg = t(f"已取消：完成 {n} / 共 {m}",
                        f"Cancelled: {n} of {m} done")
                msg += "\n" + t(f"已出的 {n} 张保留在\n{out_dir}",
                                f"The {n} finished cards remain in\n{out_dir}")
            else:
                msg = t(f"已导出 {n} 张分享卡到\n{out_dir}",
                        f"Exported {n} cards to\n{out_dir}")
            if offline:
                msg += "\n\n" + t(
                    f"跳过 {len(offline)} 张（原图离线）："
                    + "、".join(offline[:6]) + ("…" if len(offline) > 6 else ""),
                    f"Skipped {len(offline)} (original offline): "
                    + ", ".join(offline[:6]) + ("…" if len(offline) > 6 else ""))
        if err:
            QMessageBox.warning(self, title, msg)
        else:
            QMessageBox.information(self, title, msg)
        if self._close_after:      # 导出中点了关闭: 线程已收尾, 现在关
            self._close_after = False
            QDialog.done(self, QDialog.Rejected)

    def _open_dir(self):
        d = self.dir_edit.text().strip()
        if d and os.path.isdir(d):
            os.startfile(d)  # noqa: S606 (Windows shell open)

    # ---------- 阶段3: 生成分享视频(仅明确选中照片模式) ----------
    def _open_video(self):
        """按当前明确选中的照片打开分享视频对话框。"""
        if not self._photo_ids:
            return
        if self._worker is not None and self._worker.isRunning():
            return
        try:
            from .share_video_dialog import ShareVideoDialog
            dlg = ShareVideoDialog(self.lib, self, list(self._photo_ids))
            dlg.exec()
        except Exception as e:
            QMessageBox.warning(
                self, t("生成分享视频", "Generate share video"),
                t(f"无法打开分享视频对话框：{e}",
                  f"Could not open the share video dialog: {e}"))
