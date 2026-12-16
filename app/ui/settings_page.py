# -*- coding: utf-8 -*-
"""设置页: 语言 / 拍摄者名 / 默认地区 / 照片库位置 / 识别参数。"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QProgressDialog, QPlainTextEdit,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ..core import regions
from .. import theme
from ..i18n import t


class _DataPackWorker(QThread):
    """数据包后台任务(WP-G3): 检查/下载+暂存都在子线程, 网络不冻结界面,
    结果经信号回 GUI 线程。kind ∈ check/download/error, payload 为清单/
    暂存结果dict/中文错误串。"""
    progress = Signal(int, int)
    finished_work = Signal(str, object)

    def __init__(self, lib, assets_data, parent=None):
        super().__init__(parent)
        self.lib = lib
        self.assets_data = assets_data
        self.mode = "check"       # check=只拉清单 / download=下载+暂存
        self.remote = None        # download 模式: 检查时拉到的远端清单
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def _base_url(self):
        from ..core import data_pack
        return (self.lib.get_setting("data_update_url", "").strip()
                or data_pack.DEFAULT_DATA_URL)

    def run(self):
        from ..core import data_pack
        try:
            if self.mode == "check":
                self.finished_work.emit(
                    "check", data_pack.fetch_remote_manifest(self._base_url()))
                return
            remote = self.remote or {}
            url = remote.get("url") or ""
            if not url:
                raise data_pack.DataPackError("format", t(
                    "更新清单里没有下载地址，请稍后再试",
                    "The update manifest has no download address. "
                    "Try again later"))
            ver = remote.get("data_version") or "unknown"
            dest = self.lib.root / "data_update" / f"birdtrace-data-{ver}.zip"
            data_pack.download_pack(
                url, dest,
                progress_cb=lambda c, tt: self.progress.emit(c, tt),
                cancel_cb=lambda: self._cancel,
                sha256=remote.get("sha256") or "",
                size=int(remote.get("size") or -1))
            res = data_pack.stage_pack(dest, self.lib.root / "data_update",
                                       remote)
            self.finished_work.emit("download", res)
        except data_pack.DataPackError as e:
            self.finished_work.emit("error", str(e))
        except Exception as e:   # 兜底: 不弹堆栈, 一句人话
            self.finished_work.emit("error", f"{t('更新失败', 'Update failed')}：{e}")


class SettingsPage(QWidget):
    def __init__(self, lib, win):
        super().__init__()
        self.lib = lib
        self.win = win
        self._build_ui()

    def _build_ui(self):
        # 整页可滚动: 卡片多时不再撑大窗口最小高度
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
        lay.addWidget(PageHeader(t("设置", "Settings")))

        from ..theme.widgets import SegmentedControl, make_card

        # ---- 外观 ----
        card_ap, form_ap = make_card(t("外观", "Appearance"))
        lang_row = QHBoxLayout()
        lang_lab = QLabel(t("语言 Language", "Language 语言"))
        lang_lab.setObjectName("RowLabel")
        # 分段控件用紧凑模式(2026-11-30审视: 拉满整行时"中文/English"两个词
        # 相隔四百多像素); 输入框限最大宽(900px 宽的框里只有两三个字)
        self.lang_seg = SegmentedControl(["中文", "English"],  # i18n:ok
                                         stretch=False)
        self.lang_seg.setCurrent(1 if self.lib.get_setting("lang", "zh") == "en" else 0)
        self.lang_seg.changed.connect(self._save_lang)
        lang_row.addWidget(lang_lab)
        lang_row.addWidget(self.lang_seg)
        lang_row.addStretch(1)
        form_ap.addLayout(lang_row)

        ap_row = QHBoxLayout()
        ap_lab = QLabel(t("主题", "Theme"))
        ap_lab.setObjectName("RowLabel")
        self.theme_seg = SegmentedControl(
            [t("跟随系统", "System"), t("浅色", "Light"), t("深色", "Dark")],
            stretch=False)
        saved_theme = self.lib.get_setting("theme", "system")
        self.theme_seg.setCurrent({"system": 0, "light": 1, "dark": 2}.get(saved_theme, 0))
        self.theme_seg.changed.connect(self._save_theme)
        ap_row.addWidget(ap_lab)
        ap_row.addWidget(self.theme_seg)
        ap_row.addStretch(1)
        form_ap.addLayout(ap_row)
        ap_hint = QLabel(t("切换语言或主题立即生效（窗口自动重建）。",
                           "Language and theme take effect immediately "
                           "(the window is rebuilt)."))
        ap_hint.setObjectName("Hint")
        form_ap.addWidget(ap_hint)
        lay.addWidget(card_ap)

        # 个人卡已并入版权卡(实测反馈4: 拍摄者名字与"创作者"重复)——
        # 分享卡署名单源=版权默认.创作者; 旧键一次性迁移后弃用
        _po = self.lib.get_setting("photographer_name", "")
        if _po.strip():
            _d = self.lib.copyright_defaults_get()
            if not _d.get("creator", "").strip():
                self.lib.copyright_defaults_set(creator=_po.strip())
            self.lib.set_setting("photographer_name", "")

        # 版权信息(1.0冲刺⑰): 库级默认五字段, 三处消费单源
        # (分享卡署名/静态站展示/XMP写回)。原图绝不动(写回走⑪显式开关)
        card_cp, form_cp = make_card(t("版权信息（默认）", "Copyright (defaults)"))
        self.cp_edits: dict[str, QLineEdit] = {}
        defaults = self.lib.copyright_defaults_get()
        cp_labels = [
            ("creator", t("创作者", "Creator"),
             t("如：张三（分享卡署名默认从这里取）", "e.g. Zhang San")),
            ("copyright_owner", t("版权所有者", "Owner"), ""),
            ("copyright_notice", t("版权声明", "Notice"), ""),
            ("credit_line", t("署名行", "Credit line"), ""),
            ("rights_usage_terms", t("使用条款", "Usage terms"), ""),
        ]
        for key, lab_t, ph in cp_labels:
            r2 = QHBoxLayout()
            l2 = QLabel(lab_t)
            l2.setObjectName("RowLabel")
            l2.setFixedWidth(150)        # 标签列定宽: 各行输入框左缘对齐
            e2 = QLineEdit(defaults.get(key, ""))
            e2.setFixedWidth(520)       # 不拉伸: 弹性空间留在右边而不是夹在中间
            e2.setPlaceholderText(ph or t("可省", "optional"))
            e2.editingFinished.connect(self._save_copyright)
            self.cp_edits[key] = e2
            r2.addWidget(l2)
            r2.addWidget(e2)
            r2.addStretch(1)
            form_cp.addLayout(r2)
        cp_hint = QLabel(t(
            "库级默认，全部照片共用；只存鸟迹库与 sidecar，不改原图 EXIF。",
            "Library-level defaults shared by all photos; stored in the "
            "BirdTrace DB and sidecar only, original EXIF never touched."))
        cp_hint.setWordWrap(True)
        cp_hint.setObjectName("Hint")
        form_cp.addWidget(cp_hint)
        # ⑪XMP写回(可选, 默认关): 人工确认后把鸟种关键词/日期/版权写进
        # JPEG 的 XMP(供 Lightroom 读取); 首次启用弹"先在副本上验证"提示
        xrow = QHBoxLayout()
        xl = QLabel(t("XMP 鸟种写回（实验）", "XMP species write-back (experimental)"))
        xl.setObjectName("RowLabel")
        xl.setToolTip(t(
            "开启后人工确认鸟种时, 把鸟种关键词/拍摄日期/版权声明写入该照片 "
            "JPEG 的 XMP 段(供 Lightroom 等读取)。只写 JPEG; 原子写, 失败不动原文件。",
            "When on, confirming a species writes keywords/date/copyright "
            "into the JPEG's XMP segment for Lightroom. JPEG only; atomic "
            "write that never touches the original on failure."))
        from ..theme.widgets import ToggleSwitch as _TS
        self.xmp_toggle = _TS(self.lib.get_setting("xmp_writeback", "0") == "1")
        xrow.addWidget(xl)
        xrow.addStretch(1)
        xrow.addWidget(self.xmp_toggle)
        form_cp.addLayout(xrow)
        self.xmp_toggle.toggled.connect(self._toggle_xmp)
        # WP-R星级写回(可选, 默认关, 2026-12-13): 鸟迹里打的星级写进
        # JPEG XMP 的 xmp:Rating(Lightroom/资源管理器可见), 与「从文件
        # 读星级」互为逆操作; 首次启用弹确认框(会改照片文件)
        rrow = QHBoxLayout()
        rl = QLabel(t("星级写回（把鸟迹里的星级写进照片）", "Rating write-back"))
        rl.setObjectName("RowLabel")
        rl.setToolTip(t(
            "开启后，在鸟迹里给照片打星/清星会把星级写进该照片 JPEG 的 "
            "XMP（xmp:Rating，供 Lightroom / 资源管理器读取）；清掉星级会"
            "把文件里的星级一并移除。只写 JPEG；原子写，失败不动原文件。",
            "When on, ratings you set in BirdTrace are written into the "
            "JPEG's XMP (xmp:Rating) for Lightroom / Windows Explorer; "
            "clearing stars removes the rating from the file. JPEG only; "
            "atomic write that never touches the original on failure."))
        self.rating_wb_toggle = _TS(
            self.lib.get_setting("rating_writeback", "0") == "1")
        rrow.addWidget(rl)
        rrow.addStretch(1)
        rrow.addWidget(self.rating_wb_toggle)
        form_cp.addLayout(rrow)
        self.rating_wb_toggle.toggled.connect(self._toggle_rating_wb)
        lay.addWidget(card_cp)

        card2, form2 = make_card(t("识别", "Recognition"))
        row2 = QHBoxLayout()
        lab2 = QLabel(t("默认拍摄地区", "Default region"))
        lab2.setObjectName("RowLabel")
        self.region_combo = QComboBox()
        self.sub_combo = QComboBox()
        tree = regions.build_tree()
        self.region_combo.addItem(tree["global_name"], "GLOBAL")
        for c in tree["countries"]:
            self.region_combo.addItem(c["name"], c["id"])
        self.region_combo.currentIndexChanged.connect(self._country_changed)
        self.sub_combo.currentIndexChanged.connect(self._save_region)
        row2.addWidget(lab2)
        row2.addWidget(self.region_combo)
        row2.addWidget(self.sub_combo)
        row2.addStretch(1)
        form2.addLayout(row2)
        reg_hint2 = QLabel(
            t("选到省份识别更准；导入页可临时换地区。新导入的照片生效。",
              "Selecting a province improves accuracy; the Import page can "
              "override per batch. Applies to newly imported photos."))
        reg_hint2.setObjectName("Hint")
        form2.addWidget(reg_hint2)
        # 恢复保存值(可能是国家或省, 如 CN / CN-11→实际为CN-BJ式代码)
        saved = self.lib.get_setting("default_region", "GLOBAL")
        country_id = saved.split("-")[0] if "-" in saved and saved != "GLOBAL" else saved
        self.region_combo.setCurrentIndex(max(0, self.region_combo.findData(country_id)))
        self._country_changed()
        if "-" in saved and saved != "GLOBAL":
            i = self.sub_combo.findData(saved)
            if i > 0:
                self.sub_combo.setCurrentIndex(i)

        row3 = QHBoxLayout()
        lab3 = QLabel(t("检测灵敏度", "Detection sensitivity"))
        lab3.setObjectName("RowLabel")
        self.sens_seg = SegmentedControl(
            [t("低（少误检）", "Low (fewer false hits)"),
             t("中", "Medium"), t("高（多检出）", "High (more detections)")],
            stretch=False)
        conf = self.lib.get_setting("detect_conf", "0.25")
        self.sens_seg.setCurrent({"0.35": 0, "0.25": 1, "0.15": 2}.get(conf, 1))
        self.sens_seg.changed.connect(self._save_sens)
        row3.addWidget(lab3)
        row3.addWidget(self.sens_seg)
        row3.addStretch(1)
        form2.addLayout(row3)
        hint = QLabel(
            t("灵敏度影响检测器的鸟框召回，新导入的照片生效。",
              "Sensitivity controls how many bird boxes the detector recalls. "
              "Applies to newly imported photos."))
        hint.setObjectName("Hint")
        form2.addWidget(hint)
        # 识别引擎说明(2026-10-31定版: 彻底移植SuperPicky为唯一引擎, 不设切换;
        # 0.6引擎代码保留在app/ai/pipeline.py, 仅作开发对照不进UI)
        eng_hint = QLabel(
            t("识别引擎：SuperPicky 同款（bbox方形裁剪＋eBird地区名录硬过滤）。"
              "识别不了的照片不写鸟名，进鸟种库「未识别」不计鸟种数。",
              "Engine: identical to SuperPicky (bbox square crop + hard eBird "
              "regional filtering). Photos it cannot identify keep no species "
              "name and appear under \"Unidentified\" in the species library, "
              "not counted as species."))
        eng_hint.setObjectName("Hint")
        eng_hint.setWordWrap(True)
        form2.addWidget(eng_hint)
        lay.addWidget(card2)

        card3, form3 = make_card(t("照片库", "Library"))
        row3 = QHBoxLayout()
        lab3 = QLabel(t("库位置", "Library location"))
        lab3.setObjectName("RowLabel")
        self.lib_label = QLabel(str(self.lib.root))
        self.lib_label.setObjectName("RowValue")
        b = QPushButton(t("在资源管理器中打开", "Open in Explorer"))
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(self._open_lib)
        row3.addWidget(lab3)
        row3.addWidget(self.lib_label, 1)
        row3.addWidget(b)
        form3.addLayout(row3)
        note = QLabel(
            t("catalog.db 为编目数据库, thumbnails/ 为缩略图缓存; "
              "原始照片文件不受影响。",
              "catalog.db is the catalog database, thumbnails/ is the cache; "
              "your original photos are never touched."))
        note.setObjectName("Hint")
        form3.addWidget(note)

        bk_row = QHBoxLayout()
        bk_lab = QLabel(t("自动备份", "Auto backup"))
        bk_lab.setObjectName("RowLabel")
        self.bk_label = QLabel(self.lib.last_backup_info())
        self.bk_label.setObjectName("RowValue")
        bk_btn = QPushButton(t("立即备份", "Back up now"))
        bk_btn.setCursor(Qt.PointingHandCursor)
        bk_btn.clicked.connect(self._backup_now)
        bk_row.addWidget(bk_lab)
        bk_row.addWidget(self.bk_label, 1)
        bk_row.addWidget(bk_btn)
        form3.addLayout(bk_row)
        bk_note = QLabel(
            t("每次启动自动检查，距上次备份超过24小时即备份一份，保留最近7份；"
              "备份在 <库>/backups/，只备数据库，原照片不在内。",
              "Checked on every launch; a new backup is made if the last one is "
              "over 24h old, keeping the most recent 7. Backups live in "
              "<library>/backups/ and contain the database only."))
        bk_note.setObjectName("Hint")
        bk_note.setWordWrap(True)
        form3.addWidget(bk_note)
        # BT-QUEUE-001: 视频时长成功但首帧缩略图失败后，显式重试入口
        vr_row = QHBoxLayout()
        vr_lab = QLabel(t("视频缩略图", "Video thumbnails"))
        vr_lab.setObjectName("RowLabel")
        self.video_retry_btn = QPushButton(
            t("重试缺失的视频缩略图", "Retry missing video thumbnails"))
        self.video_retry_btn.setCursor(Qt.PointingHandCursor)
        self.video_retry_btn.clicked.connect(self._retry_video_thumbs)
        vr_row.addWidget(vr_lab)
        vr_row.addStretch(1)
        vr_row.addWidget(self.video_retry_btn)
        form3.addLayout(vr_row)
        vr_note = QLabel(t(
            "视频时长成功但首帧缩略图生成失败时，可在此重新入队生成。",
            "If a video duration succeeded but its first-frame thumbnail "
            "failed, re-queue it here."))
        vr_note.setObjectName("Hint")
        vr_note.setWordWrap(True)
        form3.addWidget(vr_note)
        lay.addWidget(card3)

        # WP-KEYS: 凭据是否随包内置(个人版=是, 开源版=否), 决定占位文案
        bi = self._builtin()
        card5, form5 = make_card(t("地图", "Map"))

        eng_row = QHBoxLayout()
        eng_lab = QLabel(t("地图引擎", "Map engine"))
        eng_lab.setObjectName("RowLabel")
        self.engine_seg = SegmentedControl(
            [t("免Key高德底图", "Keyless Amap tiles"), t("高德官方", "Amap official")],
            stretch=False)
        eng_saved = self.lib.get_setting("map_engine", "maplibre_free")
        # 旧值 maplibre/maptiler(MapTiler引擎已移除, 政治合规)→默认引擎
        if eng_saved in ("maplibre", "maptiler"):
            eng_saved = "maplibre_free"
        self.engine_seg.setCurrent({"maplibre_free": 0, "amap": 1}.get(eng_saved, 0))
        self.engine_seg.changed.connect(self._save_engine)
        eng_row.addWidget(eng_lab)
        eng_row.addWidget(self.engine_seg)
        eng_row.addStretch(1)
        form5.addLayout(eng_row)

        row5 = QHBoxLayout()
        lab5 = QLabel(t("高德 Key（地点搜索用，Web服务）",
                        "Amap key (place search, Web service)"))
        lab5.setObjectName("RowLabel")
        # 不回填已存值(用户要求"设置界面不显式显示"): 控件始终为空,
        # 占位文案说明状态; 留空=保持现状, 输入新值=覆盖, 也不用明文/掩码
        # 形式把Key带进界面
        stored = self.lib.get_setting("amap_key", "")
        self.key_edit = QLineEdit("")
        self.key_edit.setFixedWidth(520)
        self.key_edit.setEchoMode(QLineEdit.Password)
        if stored:
            self.key_edit.setPlaceholderText(
                t("已保存自填Key（不显示）——留空保持，输入新值替换",
                  "A custom key is saved (hidden) — leave blank to keep, "
                  "type to replace"))
        else:
            self.key_edit.setPlaceholderText(
                t("已内置免费Key（隐藏），开箱可搜；可填自己的替换",
                  "A free built-in key (hidden) works out of the box; "
                  "optionally enter your own")
                if bi["web"] else
                t("未内置——请申请并填写自己的 Key（申请方法见下方链接）",
                  "Not built in — apply for your own key "
                  "(see How to apply below)"))
        self.key_edit.editingFinished.connect(self._save_amap_key)
        row5.addWidget(lab5)
        row5.addWidget(self.key_edit)
        row5.addStretch(1)
        form5.addLayout(row5)

        row6 = QHBoxLayout()
        lab6 = QLabel(t("高德 Key（地图渲染用，JS API）",
                        "Amap key (map rendering, JS API)"))
        lab6.setObjectName("RowLabel")
        # 同Web Key: 不回填已存值(用户要求不显式显示), 留空=保持现状
        self.jskey_edit = QLineEdit("")
        self.jskey_edit.setFixedWidth(520)
        self.jskey_edit.setEchoMode(QLineEdit.Password)   # Key不明文回显
        self.jskey_edit.setPlaceholderText(
            t("已内置（隐藏），开箱可用；留空保持，输入新值替换",
              "Built-in key (hidden) works out of the box; leave blank "
              "to keep, type to replace")
            if bi["js"] else
            t("请填写自己申请的高德 JS API Key",
              "Enter your own Amap JS API key"))
        self.jskey_edit.editingFinished.connect(self._save_js_key)
        row6.addWidget(lab6)
        row6.addWidget(self.jskey_edit)
        row6.addStretch(1)
        form5.addLayout(row6)

        row7 = QHBoxLayout()
        lab7 = QLabel(t("安全密钥（securityJsCode）", "Security code (securityJsCode)"))
        lab7.setObjectName("RowLabel")
        self.jssec_edit = QLineEdit("")
        self.jssec_edit.setFixedWidth(520)
        self.jssec_edit.setEchoMode(QLineEdit.Password)
        self.jssec_edit.setPlaceholderText(
            t("已内置（隐藏）；与高德JS Key成对使用，留空保持",
              "Built-in (hidden); paired with the Amap JS key, leave "
              "blank to keep")
            if bi["js"] else
            t("与上面的 JS Key 一起填写（安全密钥）",
              "Enter together with the JS key above (security code)"))
        self.jssec_edit.editingFinished.connect(self._save_js_key)
        row7.addWidget(lab7)
        row7.addWidget(self.jssec_edit)
        row7.addStretch(1)
        form5.addLayout(row7)

        key_hint = QLabel(
            t("「免Key高德底图」（默认）= 开源MapLibre引擎 + 高德栅格瓦片，"
              "不需要任何Key，国内速度最快；\n「高德官方」= 高德JS交互地图"
              "（需填自己的Key）。地名搜索走高德Web服务，请填自己的Key。\n"
              "换引擎或改Key后重开地图页生效。",
              "\"Keyless Amap tiles\" (default) = open-source MapLibre + Amap "
              "raster tiles, no key needed, fastest in China;\n"
              "\"Amap official\" = the official Amap JS map (your own key "
              "required). Place search uses the Amap Web service — enter "
              "your own key.\nReopen the map page to apply engine/key changes.")
            + ("" if bi["web"] and bi["js"]
               else t("申请方法见下方链接。", "See How to apply below.")))
        key_hint.setObjectName("Hint")
        key_hint.setWordWrap(True)
        form5.addWidget(key_hint)
        form5.addWidget(self._apply_link())   # WP-KEYS 申请方法链接
        lay.addWidget(card5)

        # ---- 数据与更新(WP-G3): 名录/地区/图鉴数据不发整包也能更新 ----
        from ..core import data_pack
        from ..paths import assets_dir
        # win=None(测试桩)时回落到程序目录的 assets
        self.assets_data = Path(
            getattr(self.win, "assets", None) or assets_dir()) / "data"
        self._dp_worker = None
        self._dp_progress = None
        card_d, form_d = make_card(t("数据与更新", "Data & updates"))
        drow = QHBoxLayout()
        dlab = QLabel(t("当前数据版本", "Current data version"))
        dlab.setObjectName("RowLabel")
        self.data_ver_label = QLabel()
        self.data_ver_label.setObjectName("RowValue")
        drow.addWidget(dlab)
        drow.addWidget(self.data_ver_label, 1)
        self.data_check_btn = QPushButton(t("检查更新", "Check for updates"))
        self.data_check_btn.setCursor(Qt.PointingHandCursor)
        self.data_check_btn.clicked.connect(self._check_data_update)
        drow.addWidget(self.data_check_btn)
        form_d.addLayout(drow)
        # 自动检查更新(默认关): 开着时启动15秒后后台查一次, 有更新只提醒
        drow2 = QHBoxLayout()
        dlab2 = QLabel(t("自动检查更新", "Automatic update check"))
        dlab2.setObjectName("RowLabel")
        self.data_auto_toggle = _TS(
            self.lib.get_setting("data_auto_check", "0") == "1")
        drow2.addWidget(dlab2)
        drow2.addStretch(1)
        drow2.addWidget(self.data_auto_toggle)
        form_d.addLayout(drow2)
        self.data_auto_toggle.toggled.connect(self._toggle_data_auto)
        # 更新地址(留空用内置 DEFAULT_DATA_URL, 即 GitHub Releases 的
        # data-latest 标签; 清单未发布前查更新会提示暂无可更新的数据包)
        drow3 = QHBoxLayout()
        dlab3 = QLabel(t("更新地址", "Update URL"))
        dlab3.setObjectName("RowLabel")
        self.data_url_edit = QLineEdit(
            self.lib.get_setting("data_update_url", ""))
        self.data_url_edit.setMinimumWidth(420)
        self.data_url_edit.setPlaceholderText(
            t(f"留空用内置地址（{data_pack.DEFAULT_DATA_URL}）",
              f"Leave blank for the built-in URL ({data_pack.DEFAULT_DATA_URL})"))
        self.data_url_edit.editingFinished.connect(self._save_data_url)
        drow3.addWidget(dlab3)
        drow3.addWidget(self.data_url_edit, 1)   # 撑满卡片宽, 占位文案不截断
        form_d.addLayout(drow3)
        # 恢复内置数据: 有备份才可用(更新数据前会自动备份), 点了先确认
        drow4 = QHBoxLayout()
        dlab4 = QLabel(t("更新出问题时", "If an update goes wrong"))
        dlab4.setObjectName("RowLabel")
        self.data_restore_btn = QPushButton(
            t("恢复内置数据", "Restore built-in data"))
        self.data_restore_btn.setCursor(Qt.PointingHandCursor)
        self.data_restore_btn.setEnabled(data_pack.has_backup(self.lib.root))
        self.data_restore_btn.clicked.connect(self._restore_builtin)
        drow4.addWidget(dlab4)
        drow4.addStretch(1)
        drow4.addWidget(self.data_restore_btn)
        form_d.addLayout(drow4)
        d_hint = QLabel(t(
            "数据包含名录、地区清单与图鉴数据；安装会把程序目录 assets/data/ "
            "下的同名文件替换掉（更新前自动备份），重启鸟迹生效。模型与"
            "鸟种目录不随数据包更新。",
            "A data pack holds the species lists, region lists and field "
            "guide data; installing replaces the matching files under "
            "assets/data/ (a backup is made first) and takes effect after "
            "restarting BirdTrace. Models and the species catalog are "
            "never touched."))
        d_hint.setObjectName("Hint")
        d_hint.setWordWrap(True)
        form_d.addWidget(d_hint)
        self.data_hint = d_hint
        lay.addWidget(card_d)
        self._refresh_data_version()

        # 迁徙数据缓存(与安卓 Clear Downloaded Migration Data 同款)
        card_m, form_m = make_card(t("迁徙数据", "Migration data"))
        mrow = QHBoxLayout()
        self.mig_label = QLabel()
        self.mig_label.setObjectName("RowLabel")
        mrow.addWidget(self.mig_label, 1)
        mig_btn = QPushButton(t("清除迁徙缓存", "Clear migration cache"))
        mig_btn.clicked.connect(self._clear_migration)
        mrow.addWidget(mig_btn)
        form_m.addLayout(mrow)
        mig_hint = QLabel(t(
            "迁徙地图按需下载的鸟种数据缓存在照片库 migration 文件夹，"
            "清除后再次打开会重新下载。",
            "Species data downloaded by the migration map is cached in the "
            "library's migration folder; clearing it re-downloads on next "
            "open."))
        mig_hint.setObjectName("Hint")
        mig_hint.setWordWrap(True)
        form_m.addWidget(mig_hint)
        lay.addWidget(card_m)
        self._refresh_mig_size()

        # 站点(静态站v2, 2026-12-02): 站名/简介/网址——个人站身份信息
        card_st, form_st = make_card(t("站点", "Site"))
        st_title = QLabel(t("站名", "Site title"))
        st_title.setObjectName("RowLabel")
        st_title.setFixedWidth(150)
        self.site_title_edit = QLineEdit()
        self.site_title_edit.setFixedWidth(520)
        self.site_title_edit.setText(self.lib.get_setting("site_title", "") or "")
        _creator0 = (self.lib.copyright_defaults_get() or {}).get(
            "creator", "")
        self.site_title_edit.setPlaceholderText(
            t(f"留空使用署名（{_creator0 or '版权信息-署名'}）",
              f"Leave blank to use your name ({_creator0 or 'credit'})"))
        self.site_title_edit.editingFinished.connect(self._save_site_title)
        st_row1 = QHBoxLayout()
        st_row1.addWidget(st_title)
        st_row1.addWidget(self.site_title_edit)
        st_row1.addStretch(1)
        form_st.addLayout(st_row1)
        st_bio = QLabel(t("简介", "Bio"))
        st_bio.setObjectName("RowLabel")
        st_bio.setFixedWidth(150)
        self.site_bio_edit = QPlainTextEdit()
        self.site_bio_edit.setFixedWidth(520)
        self.site_bio_edit.setFixedHeight(72)
        self.site_bio_edit.setPlainText(self.lib.get_setting("site_bio", "") or "")
        self.site_bio_edit.setPlaceholderText(
            t("一句话简介 + 更详细的介绍（可多行）。",
              "One-line tagline + longer intro (multi-line)."))
        self.site_bio_edit.textChanged.connect(self._save_site_bio)
        st_row2 = QHBoxLayout()
        st_row2.addWidget(st_bio)
        st_row2.setAlignment(st_bio, Qt.AlignTop)
        st_row2.addWidget(self.site_bio_edit)
        st_row2.setAlignment(self.site_bio_edit, Qt.AlignTop)
        st_row2.addStretch(1)
        form_st.addLayout(st_row2)
        st_url = QLabel(t("网站地址", "Site URL"))
        st_url.setObjectName("RowLabel")
        st_url.setFixedWidth(150)
        self.site_url_edit = QLineEdit()
        self.site_url_edit.setFixedWidth(520)
        self.site_url_edit.setText(self.lib.get_setting("site_url", "") or "")
        self.site_url_edit.setPlaceholderText("https://birdtrace.pages.dev")
        self.site_url_edit.editingFinished.connect(self._save_site_url)
        st_row3 = QHBoxLayout()
        st_row3.addWidget(st_url)
        st_row3.addWidget(self.site_url_edit)
        st_row3.addStretch(1)
        form_st.addLayout(st_row3)
        st_hint = QLabel(t(
            "用于静态站与线上站：站名显示在首页大标题、浏览器标签与页脚；"
            "留空时用版权信息里的署名。改动后重新生成或同步站点生效。",
            "Used by the static site and the online site: the title appears "
            "as the home headline, in browser tabs and in the footer; leave "
            "blank to use the copyright credit. Regenerate or sync to apply."))
        st_hint.setObjectName("Hint")
        st_hint.setWordWrap(True)
        form_st.addWidget(st_hint)
        lay.addWidget(card_st)

        # 同步到云端(静态站, 2026-12-01): Cloudflare Pages 直传
        card_s, form_s = make_card(t("同步到云端（静态站）",
                                     "Cloud sync (static site)"))
        row_a = QHBoxLayout()
        lab_a = QLabel(t("Account ID", "Account ID"))
        lab_a.setObjectName("RowLabel")
        self.cf_acc_edit = QLineEdit()
        self.cf_acc_edit.setFixedWidth(520)
        if self.lib.get_setting("cf_account_id", ""):
            self.cf_acc_edit.setPlaceholderText(
                t("已保存（不显示）——留空保持，输入新值替换",
                  "Saved (hidden) — leave blank to keep, type to replace"))
        else:
            self.cf_acc_edit.setPlaceholderText(
                t("已内置（隐藏）——留空保持，输入新值替换",
                  "Built-in (hidden) — leave blank to keep, type to replace")
                if bi["cf_acc"] else
                t("未内置——请填写你自己的 Account ID",
                  "Not built in — enter your own Account ID"))
        self.cf_acc_edit.editingFinished.connect(self._save_cf_account)
        row_a.addWidget(lab_a)
        row_a.addWidget(self.cf_acc_edit)
        row_a.addStretch(1)
        form_s.addLayout(row_a)

        row_t = QHBoxLayout()
        lab_t = QLabel(t("API Token", "API Token"))
        lab_t.setObjectName("RowLabel")
        # 不回填(与高德Key同款): 留空=保持现状, 输入新值=替换
        self.cf_tok_edit = QLineEdit("")
        self.cf_tok_edit.setFixedWidth(520)
        self.cf_tok_edit.setEchoMode(QLineEdit.Password)
        if self.lib.get_setting("cf_pages_token", ""):
            self.cf_tok_edit.setPlaceholderText(
                t("已保存（不显示）——留空保持，输入新值替换",
                  "A token is saved (hidden) — leave blank to keep, "
                  "type to replace"))
        else:
            self.cf_tok_edit.setPlaceholderText(
                t("已内置（隐藏），开箱可用；留空保持，输入新值替换",
                  "Built-in token (hidden) works out of the box; "
                  "leave blank to keep, type to replace")
                if bi["cf_tok"] else
                t("未内置——请填写你自己的 API Token",
                  "Not built in — enter your own API Token"))
        self.cf_tok_edit.editingFinished.connect(self._save_cf_token)
        row_t.addWidget(lab_t)
        row_t.addWidget(self.cf_tok_edit)
        row_t.addStretch(1)
        form_s.addLayout(row_t)

        row_p = QHBoxLayout()
        lab_p = QLabel(t("项目名", "Project name"))
        lab_p.setObjectName("RowLabel")
        self.cf_proj_edit = QLineEdit(
            self.lib.get_setting("cf_pages_project", "") or "birdtrace")
        self.cf_proj_edit.setFixedWidth(520)
        self.cf_proj_edit.editingFinished.connect(self._save_cf_project)
        row_p.addWidget(lab_p)
        row_p.addWidget(self.cf_proj_edit)
        row_p.addStretch(1)
        form_s.addLayout(row_p)

        check_row = QHBoxLayout()
        check_btn = QPushButton(t("检查连接", "Check connection"))
        check_btn.clicked.connect(self._cf_check_connection)
        check_row.addWidget(check_btn)
        check_row.addWidget(self._apply_link())   # WP-KEYS 申请方法链接
        check_row.addStretch(1)
        form_s.addLayout(check_row)

        self.cf_status = QLabel()
        self.cf_status.setObjectName("Hint")
        self.cf_status.setWordWrap(True)
        form_s.addWidget(self.cf_status)

        if bi["cf_acc"] and bi["cf_tok"]:
            sync_hint = QLabel(t(
                "「时间线 → 工具 → 同步到云端…」把静态站发布到 Cloudflare Pages，"
                "网址 = https://<项目名>.pages.dev，\n增量上传（只传新图）。"
                "凭据已内置，换机零配置；也可粘贴自己的 Account ID / Token 覆盖。"
                "首次部署自动创建项目。",
                "Timeline → Tools → Sync to cloud publishes the static site to "
                "Cloudflare Pages at https://<project>.pages.dev,\nwith "
                "incremental uploads. Credentials are built in (works on any "
                "machine); you can paste your own Account ID / Token to "
                "override. The project is created automatically on first sync."))
        else:
            sync_hint = QLabel(t(
                "「时间线 → 工具 → 同步到云端…」把静态站发布到 Cloudflare Pages，"
                "网址 = https://<项目名>.pages.dev，\n增量上传（只传新图）。"
                "需要填写你自己的 Account ID / Token（Cloudflare 免费注册，"
                "申请方法见下方链接）。首次部署自动创建项目。",
                "Timeline → Tools → Sync to cloud publishes the static site to "
                "Cloudflare Pages at https://<project>.pages.dev,\nwith "
                "incremental uploads. You need your own Account ID / Token "
                "(Cloudflare is free to sign up — see How to apply below). "
                "The project is created automatically on first sync."))
        sync_hint.setObjectName("Hint")
        sync_hint.setWordWrap(True)
        form_s.addWidget(sync_hint)
        lay.addWidget(card_s)

        card4, form4 = make_card(t("关于", "About"))
        from ..db import iucn_version_label, load_iucn_status
        from ..version import VERSION
        # IUCN 数据缺失时这一项不出现
        _iucn_lbl = iucn_version_label()
        iucn_item = (t(f" · 保护等级: {_iucn_lbl}", f" · Red list: {_iucn_lbl}")
                     if load_iucn_status() else "")
        about = QLabel(
            f"BirdTrace for Windows {VERSION}\n"
            + t("识别模型: BirdTrace FastViT-MA36 (10480类) · 检测: YOLO11n\n"
                "分类体系: eBird v2025 · 地理先验: eBird Status & Trends"
                + iucn_item,
                "Recognition: BirdTrace FastViT-MA36 (10,480 species) · "
                "Detector: YOLO11n\nTaxonomy: eBird v2025 · Geo prior: eBird "
                "Status & Trends" + iucn_item))
        about.setObjectName("Hint")
        about.setWordWrap(True)
        form4.addWidget(about)
        lay.addWidget(card4)

        lay.addStretch(1)

    # ---- WP-KEYS: 「是否内置」判断与申请方法链接 ----
    def _builtin(self) -> dict[str, bool]:
        """各类凭据是否随包内置: 取 core/map_creds(轻, 不依赖Qt) 与
        site_sync 的模块级默认值是否非空。模块在方法里(而非文件顶)导入,
        测试可先替换模块属性再构造本页, 强制「未内置」; 也保证设置页
        构造不拉起 amap_view/QtWebEngine(保持地图模块懒加载)。"""
        from ..core import map_creds, site_sync
        return {"web": bool(map_creds.AMAP_WEB_KEY),
                "js": bool(map_creds.AMAP_JS_KEY),
                "cf_acc": bool(site_sync.DEFAULT_CF_ACCOUNT),
                "cf_tok": bool(site_sync.DEFAULT_CF_TOKEN)}

    def _apply_link(self) -> QLabel:
        """「申请方法详见使用说明」富文本链接(WP-KEYS): 与查看器「打开
        位置」链接同款(去下划线的 <a>), 点击打开使用指南并定位「申请」章。"""
        lab = QLabel(
            "<a href='apply-guide' style='text-decoration:none'>"
            + t("申请方法详见使用说明", "How to apply: see the user guide")
            + "</a>")
        lab.setTextFormat(Qt.RichText)
        lab.setOpenExternalLinks(False)
        lab.linkActivated.connect(lambda _url: self._open_apply_guide())
        return lab

    def _open_apply_guide(self):
        """打开使用指南并定位到申请章; win 为 None 或没有 show_help
        (测试桩)时点击不动作、不报错。定位关键字随界面语言(t() 点击时
        求值): 说明书章节标题中文「申请高德 Key 与 Cloudflare 凭据」、
        英文 "Apply for Amap keys and Cloudflare credentials"(WP-KEYS)。"""
        show = getattr(self.win, "show_help", None)
        if show is not None:
            show(t("申请", "Apply"))

    def _toggle_xmp(self, on: bool):
        from PySide6.QtWidgets import QMessageBox
        if on and self.lib.get_setting("xmp_writeback", "0") != "1":
            r = QMessageBox.warning(
                self, t("开启 XMP 写回", "Enable XMP write-back"),
                t("开启后，人工确认鸟种会直接修改照片文件的 XMP 数据段"
                  "（原图像素不动，但确实在写文件）。\n\n"
                  "建议先拿一两张照片的副本试一轮，确认 Lightroom 等"
                  "软件能正常读取后再全量使用。现在开启吗？",
                  "Confirming species will now write an XMP segment into "
                  "the photo files themselves (pixels untouched, but files "
                  "are modified).\n\nTry it on copies of one or two "
                  "photos first and make sure Lightroom reads them, then "
                  "enable for real. Enable now?"),
                QMessageBox.Yes | QMessageBox.No)
            if r != QMessageBox.Yes:
                self.xmp_toggle.setChecked(False)
                return
        self.lib.set_setting("xmp_writeback", "1" if on else "0")

    def _toggle_rating_wb(self, on: bool):
        # WP-R星级写回首次启用确认(照 _toggle_xmp 的做法): 说清会改
        # 照片文件、只写 JPEG、清星会移除文件里的星级、建议先拿副本试
        from PySide6.QtWidgets import QMessageBox
        if on and self.lib.get_setting("rating_writeback", "0") != "1":
            r = QMessageBox.warning(
                self, t("开启星级写回", "Enable rating write-back"),
                t("开启后，在鸟迹里给照片打星/清星会直接修改照片文件，"
                  "把星级写进 JPEG 的 XMP（原图像素不动，但确实在写文"
                  "件）；清掉星级会把文件里已有的星级一并移除。"
                  "只写 JPEG，其他格式不动。\n\n"
                  "建议先拿一两张照片的副本试一轮，确认 Lightroom / "
                  "资源管理器能正常读取后再全量使用。现在开启吗？",
                  "Ratings you set in BirdTrace will now be written into "
                  "the photo files themselves, as XMP rating in JPEGs "
                  "(pixels untouched, but files are modified); clearing "
                  "stars removes the rating from the file. JPEG only.\n\n"
                  "Try it on copies of one or two photos first and make "
                  "sure Lightroom / Explorer reads them, then enable for "
                  "real. Enable now?"),
                QMessageBox.Yes | QMessageBox.No)
            if r != QMessageBox.Yes:
                self.rating_wb_toggle.setChecked(False)
                return
        self.lib.set_setting("rating_writeback", "1" if on else "0")

    def _save_copyright(self):
        self.lib.copyright_defaults_set(
            **{k: e.text() for k, e in self.cp_edits.items()})

    def _rebuild_window(self):
        """整窗重建(语言/主题切换共用): 新窗构建时按当前设置重新取文案。"""
        from PySide6.QtWidgets import QApplication
        old = self.win
        if old.worker and old.worker.isRunning():
            old.worker.stop()
            old.worker.wait(3000)
        if getattr(old, "aes_worker", None) and old.aes_worker.isRunning():
            old.aes_worker.stop()
            old.aes_worker.wait(3000)
        from .main_window import MainWindow
        new = MainWindow(old.lib, old.assets)
        new.show()
        new.switch_to("settings")
        old.hide()
        old.deleteLater()

    def _save_lang(self, idx: int):
        lang = "en" if idx == 1 else "zh"
        if lang == self.lib.get_setting("lang", "zh"):
            return
        self.lib.set_setting("lang", lang)
        from .. import i18n
        i18n.set_lang(lang)
        self._rebuild_window()

    def _save_theme(self, idx: int):
        mode = {0: "system", 1: "light", 2: "dark"}[idx]
        if mode == self.lib.get_setting("theme", "system"):
            return
        self.lib.set_setting("theme", mode)
        # 立即生效: 应用主题后整窗重建(内联样式在窗口构建时求值新色)
        from PySide6.QtWidgets import QApplication
        theme.apply_theme(QApplication.instance(), mode)
        self._rebuild_window()

    def _country_changed(self, *_):
        cid = self.region_combo.currentData()
        tree = regions.build_tree()
        country = next((c for c in tree["countries"] if c["id"] == cid), None)
        self.sub_combo.blockSignals(True)
        self.sub_combo.clear()
        if country and country["subs"]:
            self.sub_combo.addItem(
                t(f"整个{country['name']}", f"All of {country['name']}"),
                country["id"])
            for s in country["subs"]:
                self.sub_combo.addItem(s["name"], s["id"])
            self.sub_combo.setEnabled(True)
        else:
            self.sub_combo.setEnabled(False)
        self.sub_combo.blockSignals(False)
        self._save_region()

    def _save_region(self):
        # 省级选择优先(识别先验更准); 无省国家存国家码
        if self.sub_combo.isEnabled() and self.sub_combo.currentData():
            rid = self.sub_combo.currentData()
        else:
            rid = self.region_combo.currentData() or "GLOBAL"
        self.lib.set_setting("default_region", rid)

    def _save_sens(self, idx: int):
        conf = {0: "0.35", 1: "0.25", 2: "0.15"}[idx]
        self.lib.set_setting("detect_conf", conf)

    def _save_engine(self, idx: int):
        engine = {0: "maplibre_free", 1: "amap"}[idx]
        if engine != self.lib.get_setting("map_engine", "maplibre_free"):
            self.lib.set_setting("map_engine", engine)
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(
                self, t("地图引擎已切换", "Map engine changed"),
                t("已切换地图引擎，重新打开地图页（或重启鸟迹）后生效。",
                  "Engine switched. Reopen the map page (or restart BirdTrace) "
                  "to apply."))

    def _save_amap_key(self):
        txt = self.key_edit.text().strip()
        if not txt:
            return          # 留空=保持现状(内置或已存Key), 不清空
        self.lib.set_setting("amap_key", txt)
        self.key_edit.clear()
        self.key_edit.setPlaceholderText(
            t("已保存自填Key（不显示）——留空保持，输入新值替换",
              "A custom key is saved (hidden) — leave blank to keep, "
              "type to replace"))

    # ---- 同步到云端(静态站, Cloudflare Pages) ----
    def _save_site_title(self):
        self.lib.set_setting("site_title", self.site_title_edit.text().strip())

    def _save_site_bio(self):
        self.lib.set_setting("site_bio", self.site_bio_edit.toPlainText())

    def _save_site_url(self):
        self.lib.set_setting(
            "site_url", self.site_url_edit.text().strip().rstrip("/"))

    def _save_cf_account(self):
        from ..core import site_sync
        site_sync.save_account(self.lib, self.cf_acc_edit.text())

    def _save_cf_token(self):
        from ..core import site_sync
        txt = self.cf_tok_edit.text().strip()
        if not txt:
            return          # 留空=保持现状, 不清空
        site_sync.save_token(self.lib, txt)
        self.cf_tok_edit.clear()
        self.cf_tok_edit.setPlaceholderText(
            t("已保存（不显示）——留空保持，输入新值替换",
              "A token is saved (hidden) — leave blank to keep, "
              "type to replace"))

    def _save_cf_project(self):
        from ..core import site_sync
        from PySide6.QtWidgets import QMessageBox
        try:
            site_sync.save_project(self.lib, self.cf_proj_edit.text())
        except site_sync.SyncError as e:
            QMessageBox.warning(self, t("项目名不合法", "Invalid project name"),
                                str(e))
            self.cf_proj_edit.setText(
                self.lib.get_setting("cf_pages_project", "") or "birdtrace")

    def _cf_check_connection(self):
        from ..core import site_sync
        # 先把没失焦的输入落库(editingFinished在点按钮时可能还没触发)
        self._save_cf_account()
        self._save_cf_token()
        try:
            site_sync.save_project(self.lib, self.cf_proj_edit.text())
        except site_sync.SyncError as e:
            self.cf_status.setText(f"✗ {e}")
            return
        ok, msg = site_sync.connection_status(self.lib)
        self.cf_status.setText(("✓ " if ok else "✗ ") + msg)

    # ---- 数据与更新(WP-G3) ----
    def _refresh_data_version(self):
        """当前数据版本与生成日期: 已应用的远端数据包清单(data_update/
        applied.json)优先, 没有则显示内置清单。"""
        from ..core import data_pack
        m = None
        if self.lib.get_setting("data_version_applied", ""):
            ap = self.lib.root / "data_update" / "applied.json"
            try:
                m = json.loads(ap.read_text(encoding="utf-8"))
            except Exception:
                m = None
        if m is None:
            m = data_pack.builtin_manifest(self.assets_data)
        ver = str(m.get("data_version") or "未知")  # i18n:ok(数据兜底值)
        # 仅显示层翻译哨兵值; ver 本身仍是数据值, 不回传 data_pack
        shown = t("未知", "Unknown") if ver == "未知" else ver  # i18n:ok(比对哨兵)
        built = (str(m.get("built_at") or "")[:10]).strip()
        self.data_ver_label.setText(f"{shown}（{built}）" if built else shown)

    def _set_dp_busy(self, busy: bool):
        self.data_check_btn.setEnabled(not busy)

    def _make_dp_worker(self, mode, remote=None):
        w = _DataPackWorker(self.lib, self.assets_data)
        w.mode = mode
        w.remote = remote
        self._dp_worker = w
        return w

    def _toggle_data_auto(self, on: bool):
        self.lib.set_setting("data_auto_check", "1" if on else "0")

    def _save_data_url(self):
        txt = self.data_url_edit.text().strip().rstrip("/")
        if txt == self.lib.get_setting("data_update_url", "").rstrip("/"):
            return
        self.lib.set_setting("data_update_url", txt)

    def _check_data_update(self):
        """检查更新(后台线程拉远端清单): 无更新/有更新/连不上/清单损坏
        四种结果各有各的人话提示, 不弹堆栈。"""
        if self._dp_worker is not None and self._dp_worker.isRunning():
            return
        self._set_dp_busy(True)
        w = self._make_dp_worker("check")
        w.finished_work.connect(self._data_check_done)
        w.finished.connect(w.deleteLater)
        w.start()

    def _data_check_done(self, kind, payload):
        from PySide6.QtWidgets import QMessageBox
        from ..core import data_pack
        self._set_dp_busy(False)
        if kind == "error":
            QMessageBox.warning(self, t("检查更新", "Check for updates"),
                                str(payload))
            return
        builtin = data_pack.builtin_manifest(self.assets_data)
        if not data_pack.has_update(
                payload, builtin,
                self.lib.get_setting("data_version_applied", "")):
            cur = (self.lib.get_setting("data_version_applied", "")
                   or str(builtin.get("data_version") or "未知"))  # i18n:ok(数据兜底值)
            # 仅显示层翻译哨兵值; cur 本身仍是数据值 (同 _refresh_data_version)
            shown = t("未知", "Unknown") if cur == "未知" else cur  # i18n:ok(比对哨兵)
            QMessageBox.information(
                self, t("检查更新", "Check for updates"),
                t(f"已是最新（当前 {shown}）。", f"Up to date (current {shown})."))
            return
        # 有更新 → 弹对话框列出版本/日期/说明/包含文件, 「更新」进下载
        remote = payload
        ver = str(remote.get("data_version") or "")
        built = (str(remote.get("built_at") or "")[:10]).strip()
        notes = str(remote.get("notes") or "")
        files = remote.get("files") or []
        names = [str(f.get("path") or "") for f in files]
        flist = "\n".join(f"· {n}" for n in names[:12])
        if len(names) > 12:
            flist += t(f"\n… 共 {len(names)} 个文件",
                       f"\n… {len(names)} files in total")
        r = QMessageBox.question(
            self, t("有新版本数据包", "New data pack available"),
            t(f"数据包 {ver}（{built}）\n说明：{notes}\n\n包含文件：\n{flist}"
              f"\n\n下载并暂存后重启鸟迹生效。现在更新吗？",
              f"Data pack {ver} ({built})\nNotes: {notes}\n\nFiles:\n{flist}"
              f"\n\nIt installs after a restart. Update now?"),
            QMessageBox.Yes | QMessageBox.No)
        if r == QMessageBox.Yes:
            self._start_data_download(remote)

    def _start_data_download(self, remote):
        """下载(进度框可取消)→ 暂存到 <图库>/data_update/pending/。"""
        self._dp_progress = QProgressDialog(
            t("正在下载数据包…", "Downloading data pack…"),
            t("取消", "Cancel"), 0, 100, self)
        self._dp_progress.setWindowTitle(t("更新数据", "Update data"))
        self._dp_progress.setMinimumDuration(0)
        self._dp_progress.setWindowModality(Qt.WindowModal)
        self._dp_progress.setMinimumWidth(360)
        self._dp_progress.show()
        self._set_dp_busy(True)
        w = self._make_dp_worker("download", remote)
        w.progress.connect(self._data_download_progress)
        w.finished_work.connect(self._data_download_done)
        w.finished.connect(w.deleteLater)
        w.start()

    def _data_download_progress(self, cur, total):
        dlg = self._dp_progress
        if dlg is None:
            return
        if total > 0:
            dlg.setRange(0, 100)
            dlg.setValue(min(100, int(cur * 100 / total)))
        else:
            dlg.setRange(0, 0)   # 总量未知: 忙碌指示
        dlg.setLabelText(t(f"正在下载数据包… {cur / 1048576:.1f} MB",
                           f"Downloading data pack… {cur / 1048576:.1f} MB"))
        if dlg.wasCanceled() and self._dp_worker is not None:
            self._dp_worker.cancel()

    def _data_download_done(self, kind, payload):
        from PySide6.QtWidgets import QMessageBox
        if self._dp_progress is not None:
            self._dp_progress.close()
            self._dp_progress = None
        cancelled = (self._dp_worker is not None and self._dp_worker._cancel)
        self._dp_worker = None
        self._set_dp_busy(False)
        if kind == "error":
            if not cancelled:   # 用户主动取消: 静默关框即可
                QMessageBox.warning(self, t("更新数据", "Update data"),
                                    str(payload))
            return
        if not payload.get("accepted"):
            QMessageBox.warning(
                self, t("更新数据", "Update data"),
                t("这个数据包里没有可安装的数据文件。",
                  "This data pack contains no installable data files."))
            return
        QMessageBox.information(
            self, t("数据已准备好", "Data is ready"),
            t("数据已准备好，重启鸟迹后生效。",
              "The data pack is staged and installs the next time you "
              "start BirdTrace."))

    def _restore_builtin(self):
        """恢复内置数据(最近一次备份→程序目录), 点了先确认。"""
        from PySide6.QtWidgets import QMessageBox
        from ..core import data_pack
        r = QMessageBox.question(
            self, t("恢复内置数据", "Restore built-in data"),
            t("把程序目录的数据文件恢复到最近一次备份（更新数据前自动"
              "备份的那份）？重启鸟迹后生效。",
              "Restore the program folder's data files from the most "
              "recent backup (made automatically before updating)? "
              "Takes effect after restarting BirdTrace."),
            QMessageBox.Yes | QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        try:
            data_pack.restore_builtin(self.assets_data, self.lib)
        except data_pack.DataPackError as e:
            QMessageBox.warning(
                self, t("恢复内置数据", "Restore built-in data"), str(e))
            return
        # 鸟种表回刷内置中文名/濒危等级(下次启动 fill_species 重刷)
        self.lib.set_setting("species_data_version", "")
        QMessageBox.information(
            self, t("已恢复内置数据", "Built-in data restored"),
            t("已从备份恢复内置数据，重启鸟迹后生效。",
              "Restored from backup; takes effect after restarting "
              "BirdTrace."))

    # ---- 迁徙缓存 ----
    def _refresh_mig_size(self):
        root = self.lib.root / "migration"
        total = 0
        if root.is_dir():
            for f in root.rglob("*"):
                try:
                    if f.is_file():
                        total += f.stat().st_size
                except OSError:
                    pass
        mb = total / 1048576
        self.mig_label.setText(
            t(f"已缓存 {mb:.0f} MB", f"{mb:.0f} MB cached"))

    def _clear_migration(self):
        from PySide6.QtWidgets import QMessageBox
        import shutil
        if QMessageBox.question(
                self, t("清除迁徙缓存", "Clear migration cache"),
                t("清除迁徙地图已下载的全部鸟种数据？",
                  "Delete all species data downloaded by the migration map?"),
                ) != QMessageBox.Yes:
            return
        shutil.rmtree(self.lib.root / "migration", ignore_errors=True)
        self._refresh_mig_size()

    def _save_js_key(self):
        k = self.jskey_edit.text().strip()
        s = self.jssec_edit.text().strip()
        if k:
            self.lib.set_setting("map_js_key", k)
        if s:
            self.lib.set_setting("map_js_secret", s)
        # 留空=保持现状(内置或已存), 不清空; 保存后清输入框
        self.jskey_edit.clear()
        self.jssec_edit.clear()

    def _retry_video_thumbs(self):
        from PySide6.QtWidgets import QMessageBox
        ctl = getattr(self.win, "_ctl", None) if self.win else None
        if ctl is None or not hasattr(ctl, "queue_video_thumb_retry"):
            QMessageBox.information(
                self, t("视频缩略图", "Video thumbnails"),
                t("当前窗口不支持视频缩略图重试。",
                  "Video thumbnail retry is unavailable."))
            return
        n = ctl.queue_video_thumb_retry()
        QMessageBox.information(
            self, t("视频缩略图", "Video thumbnails"),
            t(f"已重新加入队列：{n} 个视频。", f"Queued {n} video(s)."))

    def _backup_now(self):
        dst = self.lib.maybe_backup(force=True)
        self.bk_label.setText(self.lib.last_backup_info())
        from PySide6.QtWidgets import QMessageBox
        if dst:
            QMessageBox.information(
                self, t("备份完成", "Backup done"),
                t(f"已备份到：\n{dst}", f"Backed up to:\n{dst}"))
        else:
            # B1 DB-003: 手动备份失败必须有明确提示（不再静默）
            QMessageBox.warning(
                self, t("备份失败", "Backup failed"),
                t("数据库备份失败：请检查磁盘空间、库目录 backups/ 权限或文件占用后重试。",
                  "Database backup failed: check free disk space, write permission "
                  "on backups/ or file locks and retry."))

    def _open_lib(self):
        import subprocess
        subprocess.Popen(["explorer", str(self.lib.root)])
