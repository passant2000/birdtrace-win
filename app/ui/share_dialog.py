# -*- coding: utf-8 -*-
"""分享卡对话框: 预览 + 主题/署名/地点选项 + 复制剪贴板 / 保存。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QPushButton,
                               QScrollArea, QSlider, QVBoxLayout, QWidget)

import json
import os
from pathlib import Path

from ..core import prefs, regions
from ..core.sharecard import (ADJUST_ZOOM_MAX, DESIGN_W, TEXT_SCALE_MAX,
                              TEXT_SCALE_MIN, XHS_LAYOUTS, auto_text_scale,
                              nocrop_line, photo_placement, render_card,
                              resolve_layout)
from ..i18n import t, sname
from ..theme.widgets import (SegmentedControl, ToggleSwitch, make_card,
                             square_button)


def default_photographer(lib, photo_id: int, photo: dict | None = None) -> str:
    """BT-SHARE-001 分享卡默认署名（统一版权单源优先级）：
    照片级覆盖 > 库级默认 > EXIF Artist；照片级明确清空 creator 不回退 Artist。
    手改输入框仍为最高优先（由 UI 保存逻辑处理）。"""
    cp = lib.effective_copyright(photo_id)
    creator = (cp.get("creator") or "").strip()
    raw = None
    artist = None
    if photo is not None:
        raw = photo.get("cp_json")
        artist = photo.get("artist")
    elif photo_id:
        row = lib.conn.execute(
            "SELECT p.cp_json, e.artist FROM photos p "
            "LEFT JOIN exif e ON e.photo_id=p.id WHERE p.id=?",
            (photo_id,)).fetchone()
        if row:
            raw = row["cp_json"]
            artist = row["artist"]
    explicit_clear = False
    if raw:
        try:
            over = json.loads(raw)
        except ValueError:
            over = {}
        if (isinstance(over, dict) and "creator" in over
                and not (over.get("creator") or "").strip()):
            explicit_clear = True
    if creator:
        return creator
    if explicit_clear:
        return ""
    return (artist or "").strip()


def pinyin_spaced(cn: str) -> list[str]:
    """逐字音节列表(带声调), 与汉字一一对应; 多音节异常时回退整串。"""
    from ..core.pinyin import bird_pinyin_tone
    return bird_pinyin_tone(cn)


def exif_parts_of(p: dict) -> dict:
    """拍摄参数三段(机身/镜头/焦·孔·快·ISO); 库里有什么显示什么。

    纯函数, 供单卡ShareDialog与批量导出(0.8-⑥)共用; 字段取自库内
    EXIF(照片文件丢失也能显示)。机身/镜头过别名表(1.0冲刺⑫②:
    ILCE-7CM2→SONY α7C II 等友好名, assets/data/camera_aliases.json
    可扩展, 无命中原样)。"""
    from ..core.camera_aliases import alias_of
    make = (p.get("make") or "").strip()
    model = (p.get("model") or "").strip()
    body = model if model and make and model.startswith(make) \
        else " ".join(x for x in (make, model) if x)
    # 别名键兼容两种形态: 裸型号(ILCE-7CM2)与带品牌串(SONY ILCE-7CM2)
    body = alias_of(body) if alias_of(body) != body else alias_of(model)
    shot: list[str] = []
    if p.get("focal_len"):
        try:
            shot.append(f"{float(p['focal_len']):g}mm")
        except (TypeError, ValueError):
            pass
    if p.get("fnum"):
        try:
            shot.append(f"f/{float(p['fnum']):g}")
        except (TypeError, ValueError):
            pass
    if p.get("exposure"):
        shot.append(f"{str(p['exposure']).strip()}s")
    if p.get("iso"):
        shot.append(f"ISO {p['iso']}")
    return {"body": body, "lens": alias_of(str(p.get("lens") or "").strip()),
            "shot": " · ".join(shot)}


def rarity_info(code: str | None, region_id: str | None
                ) -> tuple[str | None, float | None, float | None]:
    """(罕见度档位, 百分位, 分值0-10) — 百分位/分值仅稀有/罕见档返回。

    分值=懂鸟式9.2风格(2026-11-10用户), 由同源百分位映射, 见
    prior_hint.rarity_score。异常/无数据/全球区域 = (None,)*3。
    单卡与批量导出共用。"""
    if not code:
        return None, None, None
    try:
        from ..core.prior_hint import get_hint
        hint = get_hint()
        tier = hint.rarity_tier(code, region_id)
        if tier not in ("稀有", "罕见"):  # i18n:ok
            return tier, None, None
        pct = hint.rarity_percentile(code, region_id)
        score = hint.rarity_score(code, region_id)
        return tier, pct, score
    except Exception:
        return None, None, None


def iucn_of(lib, code: str | None) -> str | None:
    """物种 IUCN 受威胁等级码(NT/VU/EN/CR/EW/EX); LC/无数据返回 None。

    供分享卡"濒危/易危"胶囊(2026-11-10用户): 只标受威胁物种,
    无危不显示。数据=species.iucn(assets iucn_status.json, 10812种)。"""
    if not code:
        return None
    try:
        # species_info返回sqlite3.Row(无.get方法), 用键访问+异常兜底
        row = lib.species_info(code)
        if row is None:
            return None
        v = row["iucn"]
        return v if v in ("NT", "VU", "EN", "CR", "EW", "EX") else None
    except (KeyError, IndexError, Exception):
        return None


def focus_point(lib, rec: dict | None, photo: dict) -> list | None:
    """框对准锚点(归一化[fx,fy], 0.8.4保头): 眼睛点优先(eye_json缓存,
    无则惰性算一次并落库)→检测框中心→None(裁剪居中)。
    rec=单卡v_records行(有id)或批量share_card行(有record_id)均可;
    眼点推理在导出/渲染路径, 与识别管线零耦合(keypoints.eye_for_photo)。"""
    if not rec or not photo.get("width") or not photo.get("height"):
        return None
    if rec.get("eye_json"):
        try:
            v = json.loads(rec["eye_json"])
            return [float(v[0]), float(v[1])]
        except Exception:
            pass
    box = None
    if rec.get("box_json"):
        try:
            box = json.loads(rec["box_json"])
        except Exception:
            box = None
    w, h = photo["width"], photo["height"]
    center = [(box[0] + box[2]) / 2 / w, (box[1] + box[3]) / 2 / h]         if box else None
    if not box:
        return center
    from ..ai.keypoints import eye_for_photo
    pt = eye_for_photo(photo.get("path") or "", box)
    if not pt:
        return center                      # 无眼点回落框心(下次再试)
    pt[0] = min(max(pt[0], 0.0), 1.0)
    pt[1] = min(max(pt[1], 0.0), 1.0)
    try:
        rid = rec.get("record_id") or rec.get("id")
        if rid:
            lib.conn.execute("UPDATE records SET eye_json=? WHERE id=?",
                             (json.dumps(pt), rid))
        else:
            lib.conn.execute("UPDATE records SET eye_json=? "
                             "WHERE photo_id=? AND rank=1",
                             (json.dumps(pt), rec.get("photo_id")))
        lib.conn.commit()
    except Exception:
        pass
    return pt


class _PreviewLabel(QLabel):
    """卡预览宿主(0.8.5): 鼠标/滚轮事件转发给ShareDialog做手动构图。
    必须AlignCenter——_pv_phys按居中算坐标, 左对齐时命中测试整体偏移
    (0.8.5实测: 卡贴左+拖动"不灵"的真因)。"""

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.setAlignment(Qt.AlignCenter)
        self.setMouseTracking(True)       # 悬停光标(交界线/照片)需要跟踪

    def mousePressEvent(self, e):
        self.host._pv_press(e)

    def mouseMoveEvent(self, e):
        self.host._pv_move(e)

    def mouseReleaseEvent(self, e):
        self.host._pv_release(e)

    def mouseDoubleClickEvent(self, e):
        self.host._pv_dbl(e)

    def wheelEvent(self, e):
        self.host._pv_wheel(e)


class ShareDialog(QDialog):
    def __init__(self, lib, win, photo_id: int):
        super().__init__(win)
        self.lib = lib
        self.win = win
        self.photo_id = photo_id
        self.setWindowTitle(t("生成分享卡", "Create share card"))
        self.setModal(True)
        # 0.8.5重做(用户: 下方预览太小看不清): 左预览右选项+默认最大化
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint)
        self.setMinimumSize(980, 640)
        self._adjust = None             # 手动构图{zoom,ox,oy}; None=自动
        self._tscale = 1.0              # 文字区高度缩放(0.8.6拖交界线)
        self._ts_touched = False        # 拖过交界线后不再跟无裁切默认走
        self._bdrag = None              # 交界线拖动(全局y锚)
        self._view = {"mode": "fit"}    # 预览缩放: fit=适应 | pct=百分比
        self._view_s = 1.0              # 预览像素/卡物理像素
        self._lay_key = None            # 解析出的固定版式key(classic=None)
        self._zh = 0                    # 照片区物理高(px)
        self._drag = None
        self._applying_preset = False   # 套用预设期间抑制"离开预设"回置
        self._build_ui()
        self._name_initial = self.name_edit.text()   # 记住用户改过的拍摄者
        self._update()
        # 默认窗口(0.8.5用户: 卡都是竖图, 不要最大化——竖向用满屏幕,
        # 左右紧凑: 宽=最宽卡(3:4)按高适配的宽度+右栏(0.8.6右栏宽随
        # 内容自适应, 窗宽同步用它), 留最大化按钮可手动放大)
        scr = QGuiApplication.primaryScreen().availableGeometry()
        h = scr.height() - 48
        extra = getattr(self, "_panel_w", 368) + 62
        w = min(scr.width() - 80, round(h * 0.78) + extra)
        self.resize(max(self.minimumWidth(), w), h)

    def _build_ui(self):
        m = prefs.recall(self.lib, "share_dialog")   # WP-P: 上次的选项
        root = QHBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(12)

        def rlabel(txt: str) -> QLabel:
            """行标签(0.8.6英文界面): 可换行不撑横向——右栏固定368px,
            旧版长英文标签把面板顶出横向滚动条。"""
            lb = QLabel(txt)
            lb.setWordWrap(True)
            lb.setMinimumWidth(0)
            return lb

        # ---- 左: 预览(视图缩放工具条+滚动视口, 0.8.5) ----
        left = QVBoxLayout()
        left.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        # −/＋: 旧版固定宽34却继承了全局按钮的左右各18px内边距, 字形被裁成
        # 两颗空胶囊; square_button 清掉内边距并定成与同行按钮等高
        self.vz_out = square_button("−", 38)
        self.vz_out.setToolTip(t("缩小预览", "Zoom out preview"))
        self.vz_out.clicked.connect(lambda: self._view_zoom(1 / 1.25))
        self.vz_pct = QLabel(t("适应", "Fit"))
        self.vz_pct.setMinimumWidth(56)
        self.vz_pct.setAlignment(Qt.AlignCenter)
        self.vz_in = square_button("＋", 38)
        self.vz_in.setToolTip(t("放大预览", "Zoom in preview"))
        self.vz_in.clicked.connect(lambda: self._view_zoom(1.25))
        self.vz_fit = QPushButton(t("适应窗口", "Fit window"))
        self.vz_fit.setCursor(Qt.PointingHandCursor)
        self.vz_fit.clicked.connect(self._view_fit)
        self.vz_100 = QPushButton("100%")
        self.vz_100.setCursor(Qt.PointingHandCursor)
        self.vz_100.clicked.connect(lambda: self._view_set(1.0))
        for w in (self.vz_out, self.vz_pct, self.vz_in, self.vz_fit,
                  self.vz_100):
            bar.addWidget(w)
        bar.addStretch(1)
        # 放不下时末尾省略号(普通QLabel是硬裁; 英文这句更长, 原被裁成"…resize te")
        from ..theme.widgets import ElideLabel
        self.crop_hint = ElideLabel(
            t("照片区拖动平移 · 滚轮缩放构图 · 拖交界线调文字区 · 双击复位 · "
              "Ctrl+滚轮缩放预览",
              "Drag the photo to pan · wheel to zoom framing · drag the "
              "divider to resize text · double-click resets · "
              "Ctrl+wheel zooms the preview"))
        self.crop_hint.setObjectName("Hint")
        bar.addWidget(self.crop_hint, 1)
        left.addLayout(bar)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.preview_host = _PreviewLabel(self)
        self.preview_host.setCursor(Qt.OpenHandCursor)
        self.scroll.setWidget(self.preview_host)
        left.addWidget(self.scroll, 1)
        root.addLayout(left, 1)

        # ---- 右: 选项面板(固定宽可滚动) + 底部动作钮 ----
        right = QVBoxLayout()
        right.setSpacing(10)
        panel = QScrollArea()
        panel.setWidgetResizable(True)
        # 0.8.6英文界面: 长标签顶出横向滚动条(得左右拖)——禁横向滚动+
        # 行标签可换行(rlabel), 面板内自然收缩
        panel.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        host = QWidget()
        pv = QVBoxLayout(host)
        pv.setContentsMargins(0, 0, 8, 0)
        pv.setSpacing(10)

        # 样式卡(选项与旧版一致)
        opt_card, opt = make_card(t("样式", "Style"))
        # 预设行(WP-P): 一键套用整套样式(只动样式选项, 不动拍摄者/地点文字)。
        # 窄面板分两行(下拉一行, 存/删一行)——旧版面板宽不因本行变宽
        preset_row = QHBoxLayout()
        preset_row.addWidget(rlabel(t("预设", "Preset")))
        self.preset_combo = QComboBox()
        self.preset_combo.setCursor(Qt.PointingHandCursor)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_selected)
        preset_row.addWidget(self.preset_combo, 1)
        opt.addLayout(preset_row)
        preset_btn_row = QHBoxLayout()
        preset_btn_row.addStretch(1)
        self.preset_save_btn = QPushButton(t("存为预设…", "Save preset…"))
        self.preset_save_btn.setCursor(Qt.PointingHandCursor)
        self.preset_save_btn.clicked.connect(self._save_preset)
        preset_btn_row.addWidget(self.preset_save_btn)
        self.preset_del_btn = QPushButton(t("删除预设", "Delete"))
        self.preset_del_btn.setCursor(Qt.PointingHandCursor)
        self.preset_del_btn.clicked.connect(self._delete_preset)
        self.preset_del_btn.setEnabled(False)   # 默认/内置不可删, 选中才点亮
        preset_btn_row.addWidget(self.preset_del_btn)
        opt.addLayout(preset_btn_row)
        self._reload_presets()

        theme_row = QHBoxLayout()
        theme_row.addWidget(rlabel(t("主题", "Theme")))
        self.theme_seg = SegmentedControl(
            [t("浅色", "Light"), t("深色", "Dark")],
            current=prefs.clamp_idx(m.get("theme"), 0, 2))
        self.theme_seg.changed.connect(lambda _=0: self._update())
        theme_row.addWidget(self.theme_seg, 1)
        opt.addLayout(theme_row)

        # 圆角卡片开关(0.8.6用户: 圆角做成可选项; 库设置持久化, 批量同源)
        round_row = QHBoxLayout()
        round_row.addWidget(rlabel(t("圆角卡片", "Rounded corners")))
        round_row.addStretch(1)
        self.round_toggle = ToggleSwitch(
            self.lib.get_setting("card_rounded", "1") == "1")
        self.round_toggle.toggled.connect(self._on_round_toggle)
        round_row.addWidget(self.round_toggle)
        opt.addLayout(round_row)

        # 分辨率档位(2026-11-10用户: 数毛细节): 标准2000/高清3000/原图,
        # 高清单卡文件更大, 适合存档/图床; 原图=卡宽取照片像素宽,
        # 照片1:1零重采样(竖图即原图短边)
        res_row = QHBoxLayout()
        res_row.addWidget(rlabel(t("分辨率", "Resolution")))
        # 英文段名缩短(2000/3000, 行标签已是Resolution)——旧"Standard 2000"
        # 三段在窄栏里末端裁切成"Orig…"(0.8.6英文适配实测)
        self.res_seg = SegmentedControl([t("标准 2000", "2000"),
                                         t("高清 3000", "3000"),
                                         t("原图", "Original")],
                                        current=prefs.clamp_idx(
                                            m.get("res"), 0, 3))
        self.res_seg.setToolTip(t(
            "原图档：卡片宽度=照片自身像素宽（竖图即原图短边），"
            "照片不做任何缩放；小图钳到1200防止文字过小。",
            "Original: card width = photo's own pixels (the short side "
            "for portrait photos), photo untouched; tiny photos clamp "
            "to 1200 so text stays readable."))
        self.res_seg.changed.connect(lambda _=0: self._update())
        res_row.addWidget(self.res_seg, 1)
        opt.addLayout(res_row)

        # 版式(2026-11-11小红书; 2026-11-17竖版改3:5即9:15): 自动=按照片
        # 方向(横3:4/竖3:5全屏); 3:4=feed预览不裁字; 经典=原自适应高度
        lay_row = QHBoxLayout()
        lay_row.addWidget(rlabel(t("版式", "Layout")))
        # 0.8.6: 英文段名缩短(3:5/3:4)——四段长英文在368px栏里挤出面板
        self.lay_seg = SegmentedControl(
            [t("自动", "Auto"), t("竖 3:5", "3:5"),
             t("横 3:4", "3:4"), t("经典", "Classic")],
            current=prefs.clamp_idx(m.get("lay"), 0, 4))
        self.lay_seg.setToolTip(t(
            "自动：按照片方向选版式（横图3:4，竖图/方图3:5）。\n"
            "3:5（=9:15）=小红书竖版全屏图文；3:4=信息流预览完整；"
            "经典=旧自适应。",
            "Auto: pick by photo orientation (landscape 3:4, "
            "portrait/square 3:5).\n3:5 (= 9:15) is Xiaohongshu's "
            "fullscreen post; 3:4 previews fully in the feed; "
            "Classic = old adaptive."))
        self.lay_seg.changed.connect(lambda _=0: self._update())
        lay_row.addWidget(self.lay_seg, 1)
        opt.addLayout(lay_row)

        life_row = QHBoxLayout()
        life_row.addWidget(rlabel(t("显示 Life # 序号", "Show Life #")))
        self.lifer_toggle = ToggleSwitch(bool(m.get("lifer", True)))
        self.lifer_toggle.toggled.connect(lambda _v: self._update())
        life_row.addStretch(1)
        life_row.addWidget(self.lifer_toggle)
        opt.addLayout(life_row)

        name_row = QHBoxLayout()
        name_row.addWidget(rlabel(t("拍摄者", "Photographer")))
        # 记忆值优先(用户上次改过的文字); 没有才落库级默认, EXIF 署名
        # 回填在 _build_info 里只对空框生效
        self._name_from_prefs = isinstance(m.get("name"), str)
        self.name_edit = QLineEdit(
            m["name"] if self._name_from_prefs
            else self.lib.copyright_defaults_get().get("creator", ""))
        self.name_edit.setPlaceholderText(t("你的名字", "Your name"))
        self.name_edit.setClearButtonEnabled(True)
        self.name_edit.textChanged.connect(lambda _t: self._update())
        name_row.addWidget(self.name_edit, 1)
        opt.addLayout(name_row)

        place_row = QHBoxLayout()
        place_row.addWidget(rlabel(t("地点", "Location")))
        # BT-PRIV-002: 默认地点只到城市/地区级，绝不自动带入精确鸟点名称；
        # 需要时用户显式打开下方「显示精确鸟点」开关（默认关）。
        self._place_custom = False
        self._place_setting = False
        self._place_spot = self._place_spot_name()
        self._place_auto = self._default_place(False)
        self.place_edit = QLineEdit(self._place_auto)
        self.place_edit.setPlaceholderText(
            t("如: 上海市 / 崇明东滩", "e.g. Shanghai / Chongming Dongtan"))
        self.place_edit.textChanged.connect(self._on_place_text_changed)
        place_row.addWidget(self.place_edit, 1)
        opt.addLayout(place_row)
        spot_row = QHBoxLayout()
        spot_row.addWidget(rlabel(t("显示精确鸟点", "Show exact spot")))
        self.place_spot_hint = QLabel(t(
            "默认仅城市/地区；开启后追加鸟点名。",
            "City/region only; enable to append spot."))
        self.place_spot_hint.setObjectName("Hint")
        self.place_spot_hint.setWordWrap(True)
        spot_row.addWidget(self.place_spot_hint, 1)
        self.place_spot_toggle = ToggleSwitch(False)
        self.place_spot_toggle.setToolTip(t(
            "默认不含精确鸟点名，避免公开敏感鸟点；需要时手动开启。",
            "Exact spot names are hidden by default to protect sensitive "
            "sites; turn on manually if you want to include it."))
        self.place_spot_toggle.toggled.connect(self._on_place_spot_toggled)
        self.place_spot_toggle.setEnabled(bool(self._place_spot))
        spot_row.addWidget(self.place_spot_toggle)
        opt.addLayout(spot_row)

        # 拍摄参数(EXIF: 机身/镜头/焦距/光圈/快门/ISO, 有什么显示什么)
        exif_row = QHBoxLayout()
        exif_row.addWidget(rlabel(t("拍摄参数", "Camera data")))
        self.exif_toggle = ToggleSwitch(bool(m.get("exif", True)))
        self.exif_toggle.toggled.connect(self._on_exif_toggle)
        exif_row.addStretch(1)
        exif_row.addWidget(self.exif_toggle)
        opt.addLayout(exif_row)
        self.exif_hint = QLabel()
        self.exif_hint.setObjectName("Hint")
        self.exif_hint.setWordWrap(True)
        self.exif_hint.setTextInteractionFlags(Qt.TextSelectableByMouse)
        opt.addWidget(self.exif_hint)
        # 手动改任一样式=离开预设: 下拉回「默认」(套用预设期间由标记抑制)
        for w in (self.theme_seg, self.res_seg, self.lay_seg):
            w.changed.connect(self._on_style_touched)
        for w in (self.lifer_toggle, self.exif_toggle, self.round_toggle):
            w.toggled.connect(self._on_style_touched)
        pv.addWidget(opt_card)

        # 照片构图卡(0.8.5手动裁切: 滑杆缩放+自动复位)
        crop_card, crop = make_card(t("照片构图", "Photo framing"))
        zr = QHBoxLayout()
        zr.addWidget(rlabel(t("缩放", "Zoom")))
        self.zoom_slider = QSlider(Qt.Horizontal)
        self.zoom_slider.setRange(100, 300)
        self.zoom_slider.setValue(100)
        self.zoom_slider.valueChanged.connect(self._on_slider)
        self.zoom_label = QLabel("100%")
        self.zoom_label.setMinimumWidth(46)
        zr.addWidget(self.zoom_slider, 1)
        zr.addWidget(self.zoom_label)
        crop.addLayout(zr)
        self.auto_btn = QPushButton(t("恢复自动构图", "Reset to auto"))
        self.auto_btn.setCursor(Qt.PointingHandCursor)
        self.auto_btn.clicked.connect(self._reset_adjust)
        crop.addWidget(self.auto_btn)
        self.crop_hint2 = QLabel(
            t("自动构图＝眼睛优先对准鸟心；手动调整后以你为准，出片即所见。",
              "Auto framing targets the bird's eye; once you adjust, "
              "yours wins — what you see is what you get."))
        self.crop_hint2.setObjectName("Hint")
        self.crop_hint2.setWordWrap(True)
        crop.addWidget(self.crop_hint2)
        pv.addWidget(crop_card)
        pv.addStretch(1)
        panel.setWidget(host)
        right.addWidget(panel, 1)

        # 动作(右栏底部固定, 不随选项滚动)
        row = QHBoxLayout()
        b_copy = QPushButton(t("复制到剪贴板", "Copy to clipboard"))
        b_copy.setObjectName("Primary")
        b_copy.setCursor(Qt.PointingHandCursor)
        b_copy.clicked.connect(self._copy)
        b_save = QPushButton(t("保存为图片…", "Save as image…"))
        b_save.setCursor(Qt.PointingHandCursor)
        b_save.clicked.connect(self._save)
        row.addWidget(b_copy, 1)
        row.addWidget(b_save, 1)
        right.addLayout(row)
        root.addLayout(right)

        # 右栏宽=内容自适应(0.8.6用户: 不按语言硬编码): 滚动内容与底部
        # 动作行取宽者(分段按钮/输入框/按钮的文字sizeHint驱动, 语言/DPI
        # 变了自动跟), 夹宽松界[340,520]防换行标签压扁/吃掉预览
        from ..theme.widgets import panel_width_of
        w_row = b_copy.sizeHint().width() + b_save.sizeHint().width() + 16
        self._panel_w = max(panel_width_of(host, 340, 520), w_row)
        panel.setFixedWidth(self._panel_w)

        self._build_info()


    def _place_spot_name(self) -> str:
        """该照片的精确鸟点显示名(简称优先, 无简称用全名); 无鸟点返回。"""
        photo, _recs = self.lib.photo_detail(self.photo_id)
        photo = photo or {}
        return ((photo.get("spot_short") or photo.get("spot_name")
                 or "").strip())

    def _default_place(self, show_spot: bool = False) -> str:
        """BT-PRIV-002 地点行默认值：默认只到城市/地区级，不含精确鸟点
        名称（隐私默认）；show_spot=True（用户显式开启开关）才追加鸟点
        简称/名称。城市优先（鸟点 city 字段），否则地区显示名。"""
        photo, _recs = self.lib.photo_detail(self.photo_id)
        photo = photo or {}
        city = (photo.get("city") or photo.get("spot_city") or "").strip()
        spot = (photo.get("spot_short") or photo.get("spot_name")
                or "").strip()
        if city:
            base = city
        else:
            rid = photo.get("region_id")
            base = (regions.region_display(rid)
                    if rid and rid != "GLOBAL" else "") or ""
            base = base.strip()
        if show_spot and spot:
            return f"{base}·{spot}" if base else spot
        return base

    def _on_place_text_changed(self, _t: str = ""):
        if not self._place_setting:
            self._place_custom = True
        self._update()

    def _on_place_spot_toggled(self, on: bool):
        """手动开启/关闭「显示精确鸟点」：自动组合地点行；若用户已手改
        地点文本则只追加/去除鸟点片段，不覆盖用户输入。"""
        base = self._default_place(False)
        spot = self._place_spot_name()
        auto_new = f"{base}·{spot}" if (on and spot) else base
        cur = self.place_edit.text()
        was_auto = (not self._place_custom
                    or cur.strip() in ("", self._place_auto.strip()))
        if was_auto:
            val = auto_new
            self._place_auto = val
        else:
            val = cur
            if on and spot and spot not in val:
                val = f"{val}·{spot}" if val else spot
            elif not on and spot and val.endswith("·" + spot):
                val = val[:-(len(spot) + 1)]
        self._place_setting = True
        try:
            self.place_edit.setText(val)
        finally:
            self._place_setting = False
        self._update()

    def _build_info(self):
        photo, recs = self.lib.photo_detail(self.photo_id)
        self.photo = photo
        # 原图(手动构图交互数学用; 文件缺失=null→交互自动禁用)
        self._src = QPixmap(photo.get("path") or "")
        rec = recs[0] if recs else None
        code = rec["eff_code"] if rec else None
        self.species = self.lib.species_info(code) if code else None
        # 框对准锚点(0.8.4保头): 眼睛点优先(惰性算一次落库)→框心→None
        self._focus = focus_point(self.lib, rec, photo)
        if rec and rec.get("box_json") and photo.get("width") \
                and photo.get("height"):
            try:
                x1, y1, x2, y2 = json.loads(rec["box_json"])
                w, h = photo["width"], photo["height"]
                self._focus = ((x1 + x2) / 2 / w, (y1 + y2) / 2 / h)
            except Exception:
                self._focus = None
        self.taken = (photo.get("dt_original") or photo.get("added_at") or "")[:10]
        # BT-SHARE-001: 照片级覆盖>库级默认>EXIF Artist；照片级明确清空
        # 不回退 Artist；用户框内手改仍是最高优先。
        self.photographer = default_photographer(
            self.lib, self.photo_id, photo)
        if self.photographer and not self.name_edit.text() \
                and not getattr(self, "_name_from_prefs", False):
            self.name_edit.setText(self.photographer)
        # 拍摄参数摘要(取自库内EXIF字段, 照片文件丢失也能显示)
        parts = self._exif_parts(respect_toggle=False)
        summary = " · ".join(v for v in parts.values() if v)
        text = summary if summary else t("照片未检测到拍摄参数",
                                         "No camera data in this photo")
        # 原图不可读(0.8-②): 卡片会没有照片, 提前说清原因
        from ..core.offline import OFFLINE, OK, drive_label, drive_root, path_state
        st = path_state(photo["path"])
        if st == OFFLINE:
            drv = drive_label(drive_root(photo["path"]))
            text = t(f"⚠️ 原图离线（{drv} 未接入），插回硬盘后再生成分享卡。\n",
                     f"⚠️ Original offline (drive {drv} not connected); "
                     "reconnect it before making the card.\n") + text
        elif st != OK:
            text = t("⚠️ 原图不在原位置，分享卡将没有照片。\n",
                     "⚠️ Original not at its recorded location; the card "
                     "will have no photo.\n") + text
        self.exif_hint.setText(text)
        self.exif_hint.setEnabled(self.exif_toggle.isChecked())

    def _on_round_toggle(self, on: bool):
        """圆角开关(0.8.6): 库设置持久化, 批量导出对话框同读此设置。"""
        self.lib.set_setting("card_rounded", "1" if on else "0")
        self._update()

    def _on_exif_toggle(self, on: bool):
        self.exif_hint.setEnabled(on)
        self._update()

    # ---------- 样式预设(WP-P, 批量分享卡同款) ----------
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
        """套用预设(只动样式选项, 不动拍摄者/地点等文字输入)。None=默认。"""
        self._applying_preset = True
        try:
            if p is None:
                self.theme_seg.setCurrent(0)
                self.res_seg.setCurrent(0)
                self.lay_seg.setCurrent(0)
                self.lifer_toggle.setChecked(True)
                self.exif_toggle.setChecked(True)
                self.round_toggle.setChecked(True)
            else:
                self.theme_seg.setCurrent(prefs.clamp_idx(p.get("theme"), 0, 2))
                self.res_seg.setCurrent(prefs.clamp_idx(p.get("res"), 0, 3))
                self.lay_seg.setCurrent(prefs.clamp_idx(p.get("layout"), 0, 4))
                self.lifer_toggle.setChecked(bool(p.get("lifer", True)))
                self.exif_toggle.setChecked(bool(p.get("exif", True)))
                self.round_toggle.setChecked(bool(p.get("rounded", True)))
        finally:
            self._applying_preset = False
        self._update()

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
            "rounded": self.round_toggle.isChecked(), "spot": False})
        self._reload_presets(select_name=name)

    def _delete_preset(self):
        p = self.preset_combo.currentData()
        if p is None or p.get("builtin"):
            return              # 只许删用户存的(按钮对默认/内置置灰)
        prefs.card_preset_delete(self.lib, p["name"])
        self._reload_presets()

    def done(self, r):
        """关窗记住样式选项(WP-P); 拍摄者只记用户改过的文字。"""
        vals = {"theme": self.theme_seg.currentIndex(),
                "res": self.res_seg.currentIndex(),
                "lay": self.lay_seg.currentIndex(),
                "lifer": self.lifer_toggle.isChecked(),
                "exif": self.exif_toggle.isChecked()}
        if self.name_edit.text() != getattr(self, "_name_initial", None):
            vals["name"] = self.name_edit.text()
        prefs.remember(self.lib, "share_dialog", vals)
        super().done(r)

    def _exif_parts(self, respect_toggle: bool = True) -> dict:
        """拍摄参数三段(勾选后); 取自库内EXIF字段。"""
        if respect_toggle and not self.exif_toggle.isChecked():
            return {}
        return exif_parts_of(self.photo or {})

    def _card_info(self) -> dict:
        species = self.species
        cn = species["cn"] if species else None
        # 大字标题: sname取当前语言名(英文模式为英文名)
        title = sname(cn, species["en"]) if species \
            else t("未识别", "Unidentified")
        pys = pinyin_spaced(title)
        if len(pys) != len(title):   # 英文标题(非逐字汉字)不叠画拼音
            pys = []
        lifer_no = None
        if species and self.lifer_toggle.isChecked():
            lifer_no = self.lib.lifer_no_for_species(species["code"])
        # 罕见度(参考birdtrace/慧眼观鸟分享卡): 按照片批次地区计算;
        # 稀有/罕见再取百分位("罕见 · 前 3%", 0.8方案⑤)
        code = species["code"] if species else None
        rarity, rarity_pct, rarity_score = rarity_info(
            code, self.photo.get("region_id"))
        return {
            "cn": title,
            "cn_raw": species["cn"] if species else "",
            "en_raw": species["en"] if species else "",
            "pinyin": pys,
            "en": species["en"] if species else "",
            "sci": species["sci"] if species else "",
            "lifer_no": lifer_no,
            "rarity": rarity,
            "rarity_pct": rarity_pct,
            "rarity_score": rarity_score,
            "iucn": iucn_of(self.lib, code),
            "photographer": self.name_edit.text().strip(),
            "date": self.taken,
            "place": self.place_edit.text().strip(),
            "exif": self._exif_parts(),
            "focus": getattr(self, "_focus", None),
        }

    def _update(self, interact_w: int | None = None, guide: bool = False):
        """重渲卡片。interact_w=拖动中的低清预览宽(松手/出片前必回全分辨率)。
        guide=True时叠画无裁切参考线(仅预览, 出片前必以guide=False重渲)。"""
        theme = "dark" if self.theme_seg.currentIndex() == 1 else "light"
        # BIRDTRACE_CARD_WIDTH: 测试钩子(强制卡宽→k=1)。offscreen无字体
        # 环境下画笔scale(k≠1)时drawText不出墨(tofu都不画), ink类测试
        # 需k=1才能断言文字渲染; 真实运行不受影响(见sharecard DESIGN_W)
        env_w = os.environ.get("BIRDTRACE_CARD_WIDTH")
        if env_w:
            w = int(env_w)
        elif interact_w:
            w = interact_w
        elif getattr(self, "res_seg", None) is not None \
                and self.res_seg.currentIndex() == 2:
            # 原图档: 卡宽=照片像素宽(竖图即短边), 照片1:1零重采样;
            # 小图下限1200(再小文字物理尺寸过小)
            w = max(1200, int(self.photo.get("width") or 2000))
        elif getattr(self, "res_seg", None) is not None \
                and self.res_seg.currentIndex() == 1:
            w = 3000
        else:
            w = 2000
        layout = ("auto", "3:5", "3:4", "classic")[
            self.lay_seg.currentIndex()
            if getattr(self, "lay_seg", None) is not None else 0]
        # 版式key与照片区几何(手动构图/交界线交互用, 数学与渲染单源)
        if not self._src.isNull():
            self._lay_key = resolve_layout(self._src.width(),
                                           self._src.height(), layout)
        else:
            self._lay_key = None
        # 0.8.6用户: 自动(未手动拖过分界线)默认分界线=无裁切线
        # (auto_text_scale按原图比例单源; 换版式/分辨率自动跟新)
        if not self._ts_touched and not self._src.isNull():
            self._tscale = auto_text_scale(self._src.width(),
                                           self._src.height(), self._lay_key)
        gy, gnote = self._no_crop_guide() if guide else (None, None)
        rounded = (getattr(self, "round_toggle", None) is not None
                   and self.round_toggle.isChecked())
        self.pm = render_card(self.photo["path"], self._card_info(), theme,
                              width=w, layout=layout, adjust=self._adjust,
                              text_scale=self._tscale, guide_y=gy,
                              guide_note=gnote, rounded=rounded)
        if self._lay_key:
            h0, ph0 = XHS_LAYOUTS[self._lay_key]
            th_now = round((h0 - ph0) * self._tscale)   # 0.8.6可调文字区
            self._zh = round((h0 - th_now) * self.pm.width() / DESIGN_W)
        else:
            self._zh = 0
        manual_ok = self._lay_key is not None
        self.zoom_slider.setEnabled(manual_ok)
        self.crop_hint2.setEnabled(manual_ok)
        self.auto_btn.setEnabled(manual_ok and self._adjust is not None)
        self._sync_slider()
        self._show_preview()

    # ---- 预览缩放(看图辅助, 不影响出片分辨率) ----
    def _show_preview(self):
        if not hasattr(self, "pm") or self.pm.isNull():
            return
        dpr = max(1.0, float(self.devicePixelRatioF()))
        if self._view["mode"] == "fit":
            # 整卡一屏看全: 宽高都适配视口(卡是长图, 只按宽缩看不到底)
            vp = self.scroll.viewport()
            vw = max(200, vp.width() - 24)
            vh = max(240, vp.height() - 24)
            scaled = self.pm.scaled(round(vw * dpr), round(vh * dpr),
                                    Qt.KeepAspectRatio,
                                    Qt.SmoothTransformation)
        else:
            lw = max(40, round(self.pm.width() * self._view["pct"]))
            lh = max(40, round(self.pm.height() * self._view["pct"]))
            scaled = self.pm.scaled(round(lw * dpr), round(lh * dpr),
                                    Qt.KeepAspectRatio,
                                    Qt.SmoothTransformation)
        scaled.setDevicePixelRatio(dpr)
        self._view_s = (scaled.width() / dpr) / max(1, self.pm.width())
        self.preview_host.setPixmap(scaled)
        self.vz_pct.setText(t("适应", "Fit")
                            if self._view["mode"] == "fit"
                            else f"{round(self._view_s * 100)}%")

    def _refit_if_fit(self):
        if self._view["mode"] == "fit":
            self._show_preview()

    def _view_zoom(self, factor: float):
        self._view_set(self._view_s * factor)

    def _view_set(self, pct: float):
        self._view = {"mode": "pct", "pct": min(4.0, max(0.1, pct))}
        self._show_preview()

    def _view_fit(self):
        self._view = {"mode": "fit"}
        self._show_preview()

    def showEvent(self, e):
        super().showEvent(e)
        if self._view["mode"] == "fit":
            self._show_preview()
            QTimer.singleShot(0, self._refit_if_fit)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._view["mode"] == "fit":
            self._show_preview()

    # ---- 手动构图(0.8.5): 拖动平移/滚轮缩放(锚=光标)/双击与按钮复位 ----
    def _pv_phys(self, e):
        """事件位置→卡物理像素坐标(None=卡外)。"""
        pm = self.preview_host.pixmap()
        if pm is None or pm.isNull() or self._view_s <= 0:
            return None
        dpr = max(1.0, float(pm.devicePixelRatio()))
        ox = (self.preview_host.width() - pm.width() / dpr) / 2
        oy = (self.preview_host.height() - pm.height() / dpr) / 2
        pos = e.position()
        return ((pos.x() - ox) / self._view_s,
                (pos.y() - oy) / self._view_s)

    def _in_photo(self, xy) -> bool:
        return (self._lay_key is not None and xy is not None
                and 0 <= xy[0] <= self.pm.width()
                and 0 <= xy[1] <= self._zh)

    def _placement(self, adj=None):
        """当前几何下的照片定位: adj=None且未手动=自动(带focus); 其余按adj。"""
        if adj is None and self._adjust is None:
            return photo_placement(self._src.width(), self._src.height(),
                                   self.pm.width(), self._zh, self._focus)
        a = self._adjust if adj is None else adj
        return photo_placement(self._src.width(), self._src.height(),
                               self.pm.width(), self._zh, None, a)

    def _ensure_adjust(self):
        """进入手动模式: 以自动定位结果为起点(无缝衔接)。"""
        if self._adjust is None:
            pl = self._placement()
            self._adjust = {"zoom": 1.0,
                            "ox": pl["sx"] / pl["rx"] if pl["rx"] else 0.5,
                            "oy": pl["sy"] / pl["ry"] if pl["ry"] else 0.5}
        return self._adjust

    def _sync_slider(self):
        z = round((self._adjust or {}).get("zoom", 1.0) * 100)
        self.zoom_slider.blockSignals(True)
        self.zoom_slider.setValue(min(300, max(100, z)))
        self.zoom_slider.blockSignals(False)
        self.zoom_label.setText(f"{z}%")

    def _on_slider(self, val: int):
        if self._lay_key is None:
            return
        adj = self._ensure_adjust()
        pl = self._placement(adj)
        new = min(ADJUST_ZOOM_MAX, max(1.0, val / 100))
        self.zoom_label.setText(f"{round(new * 100)}%")
        if abs(new - adj["zoom"]) < 1e-6:
            return
        grow = new / adj["zoom"]
        adj["zoom"] = new
        pl2 = photo_placement(self._src.width(), self._src.height(),
                              self.pm.width(), self._zh, None,
                              {"zoom": new, "ox": 0.0, "oy": 0.0})
        ax, ay = self.pm.width() / 2, self._zh / 2      # 锚=窗口中心
        if pl2["rx"]:
            adj["ox"] = min(1.0, max(0.0,
                                     ((pl["sx"] + ax) * grow - ax)
                                     / pl2["rx"]))
        if pl2["ry"]:
            adj["oy"] = min(1.0, max(0.0,
                                     ((pl["sy"] + ay) * grow - ay)
                                     / pl2["ry"]))
        self.auto_btn.setEnabled(True)
        self._update()

    def _reset_adjust(self):
        self._adjust = None
        self._update()

    # ---- 交界线拖动(0.8.6): 文字区高度手动 + 无裁切参考线 ----
    def _in_band(self, xy) -> bool:
        """照片/文字交界带(卡物理±16px), 优先于照片拖动。"""
        return (self._lay_key is not None and xy is not None
                and abs(xy[1] - self._zh) <= 16
                and 0 <= xy[0] <= self.pm.width())

    def _nocrop_th(self) -> float | None:
        """无裁切磁吸/参考线目标th(设计): exact/lo/hi有真实线, 其余None。
        lo/hi各留2设计px稳在bleed侧(cover判定是严格>)。"""
        if self._lay_key is None or self._src.isNull():
            return None
        ph, kind = nocrop_line(self._src.width(), self._src.height(),
                               self._lay_key)
        if kind not in ("exact", "lo", "hi"):
            return None
        if kind != "exact":
            ph += 2 if kind == "hi" else -2
        return XHS_LAYOUTS[self._lay_key][0] - ph

    def _no_crop_guide(self):
        """无裁切参考线(0.8.6重做: 单源nocrop_line, 按原图比例双边界)。
        exact/lo/hi→实位无注释; off→夹最近端注明方向; all→线跟当前
        分界线注明全程无裁切。classic不标。返回(设计y, 注释|None)。"""
        if self._lay_key is None or self._src.isNull():
            return None, None
        ph, kind = nocrop_line(self._src.width(), self._src.height(),
                               self._lay_key)
        if kind in ("exact", "lo", "hi"):
            return XHS_LAYOUTS[self._lay_key][0] - self._nocrop_th(), None
        if kind == "off_tall":
            return ph, t("无裁切需更小的文字区",
                         "No-crop needs a smaller text zone")
        if kind == "off_wide":
            return ph, t("无裁切需更大的文字区",
                         "No-crop needs a larger text zone")
        # all: 可拖范围内全程无裁切——线跟当前分界线, 告知不用挪
        h0, ph0 = XHS_LAYOUTS[self._lay_key]
        return h0 - round((h0 - ph0) * self._tscale), t(
            "范围内均无裁切", "No crop anywhere in range")

    def _tsnap(self, th: float) -> float:
        """磁吸: th距无裁切th<24设计px时吸附(仅exact/lo/hi真实线)。"""
        th_nc = self._nocrop_th()
        if th_nc is not None and abs(th - th_nc) < 24:
            return float(th_nc)
        return th

    def _bdrag_th(self, dy_design: float):
        """交界线拖动/滚轮: dy=手部位移(设计px, 向下为正)。**分界线跟手**:
        向下拖=分界线下移=照片区变大/文字区变小(th -= dy)。
        0.8.6实测修方向: 旧实现 th += dy, 分界线逆着手走。"""
        if self._lay_key is None:
            return
        self._ts_touched = True           # 手动拖过: 不再跟无裁切默认
        h0, ph0 = XHS_LAYOUTS[self._lay_key]
        base = h0 - ph0
        th = self._tsnap(round(base * self._tscale) - dy_design)
        self._tscale = min(TEXT_SCALE_MAX,
                           max(TEXT_SCALE_MIN, th / base))
        self._update(interact_w=1400, guide=True)

    def _pv_press(self, e):
        if e.button() != Qt.LeftButton:
            e.ignore()
            return
        xy = self._pv_phys(e)
        if self._in_band(xy):             # 交界线优先于照片拖动
            self._bdrag = e.globalPosition().toPoint()
            self.preview_host.setCursor(Qt.SizeVerCursor)
            self._update(interact_w=1400, guide=True)
            return
        if not self._in_photo(xy):
            e.ignore()
            return
        self._ensure_adjust()
        self.auto_btn.setEnabled(True)
        self._drag = e.globalPosition().toPoint()
        self.preview_host.setCursor(Qt.ClosedHandCursor)

    def _pv_move(self, e):
        if self._bdrag is not None:
            now = e.globalPosition().toPoint()
            self._bdrag_th((now.y() - self._bdrag.y()) / self._view_s)
            self._bdrag = now
            return
        if not self._drag:
            xy = self._pv_phys(e)         # 悬停光标: 交界线/照片/普通
            self.preview_host.setCursor(
                Qt.SizeVerCursor if self._in_band(xy)
                else (Qt.OpenHandCursor if self._in_photo(xy)
                      else Qt.ArrowCursor))
            return
        now = e.globalPosition().toPoint()
        self._pan_by((now.x() - self._drag.x()) / self._view_s,
                     (now.y() - self._drag.y()) / self._view_s)
        self._drag = now

    def _pv_release(self, e):
        if self._bdrag is not None:
            self._bdrag = None
            self.preview_host.setCursor(Qt.OpenHandCursor)
            self._update()               # 松手: 回全分辨率+去参考线
            return
        if self._drag:
            self._drag = None
            self.preview_host.setCursor(Qt.OpenHandCursor)
            self._update()               # 松手回全分辨率

    def _pv_dbl(self, e):
        xy = self._pv_phys(e)
        if self._in_band(xy):
            # 双击交界线=复位到自动(0.8.6: 自动默认=无裁切线, 非死1.0)
            self._ts_touched = False
            self._update()
            return
        if self._in_photo(xy):
            self._reset_adjust()

    def _pv_wheel(self, e):
        if e.modifiers() & Qt.ControlModifier:
            d = e.angleDelta().y()
            if d:
                self._view_zoom(1.1 if d > 0 else 1 / 1.1)
            return
        xy = self._pv_phys(e)
        if self._in_band(xy):            # 交界带上滚轮=调文字区
            d = e.angleDelta().y()
            if d:
                self._bdrag_th(8 if d > 0 else -8)
            return
        if not self._in_photo(xy):
            e.ignore()                   # 照片区外=正常滚动翻页
            return
        d = e.angleDelta().y()
        if d:
            self._crop_zoom(xy[0], xy[1], 1.1 if d > 0 else 1 / 1.1)

    def _pan_by(self, dx: float, dy: float):
        """抓取式平移(0.8.5实测修方向): 照片跟手——手往右(dx>0)照片右移
        =裁切窗口左移(sx减小)。旧实现sx+dx正好相反, 手和画面各走各的。"""
        adj = self._adjust
        pl = self._placement(adj)
        if pl["rx"]:
            adj["ox"] = min(1.0, max(0.0, (pl["sx"] - dx) / pl["rx"]))
        if pl["ry"]:
            adj["oy"] = min(1.0, max(0.0, (pl["sy"] - dy) / pl["ry"]))
        self._update(interact_w=1400)     # 拖动中低清, 松手回全分辨率

    def _crop_zoom(self, ax: float, ay: float, factor: float):
        adj = self._ensure_adjust()
        pl = self._placement(adj)                      # 旧窗口
        old = adj["zoom"]
        adj["zoom"] = min(ADJUST_ZOOM_MAX, max(1.0, old * factor))
        if adj["zoom"] == old:
            return
        grow = adj["zoom"] / old
        pl2 = photo_placement(self._src.width(), self._src.height(),
                              self.pm.width(), self._zh, None,
                              {"zoom": adj["zoom"], "ox": 0.0, "oy": 0.0})
        if pl2["rx"]:                    # 锚=光标: 该点画面不动
            adj["ox"] = min(1.0, max(0.0,
                                     ((pl["sx"] + ax) * grow - ax)
                                     / pl2["rx"]))
        if pl2["ry"]:
            adj["oy"] = min(1.0, max(0.0,
                                     ((pl["sy"] + ay) * grow - ay)
                                     / pl2["ry"]))
        self.auto_btn.setEnabled(True)
        self._update()

    def _copy(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setPixmap(self.pm)
        # WP-P: 首启三步「生成第一张分享卡」的完成标记
        self.lib.set_setting("share_card_exported", "1")
        self.accept()

    def _save(self):
        # 起始目录=上次保存的文件夹(WP-P), 没有才落图片目录
        start = prefs.last_dir(self.lib, "share_card_save",
                               Path.home() / "Pictures")
        path, _ = QFileDialog.getSaveFileName(
            self, t("保存分享卡", "Save share card"),
            str(start / f"bird_{self.species['cn'] if self.species else 'card'}.png"),
            t("PNG 图片 (*.png)", "PNG image (*.png)"))
        if path:
            self.pm.save(path, "PNG")
            prefs.set_last_dir(self.lib, "share_card_save", path)
            self.lib.set_setting("share_card_exported", "1")   # 同上
            self.accept()
