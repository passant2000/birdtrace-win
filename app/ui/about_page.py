# -*- coding: utf-8 -*-
"""关于页: 软件介绍(开发者原文案) / 开发者 / 开源生态致谢。"""
from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QThread, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QTextBrowser,
                               QVBoxLayout, QWidget)

from .. import theme
from ..core import app_update
from ..core.app_update import RELEASES_PAGE
from ..db import load_iucn_meta, load_iucn_status
from ..i18n import t
from ..version import VERSION


def _card(title: str) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("Card")
    v = QVBoxLayout(card)
    v.setContentsMargins(20, 16, 20, 18)
    v.setSpacing(10)
    t = QLabel(title)
    t.setObjectName("CardTitle")
    v.addWidget(t)
    return card, v


def _body(text: str) -> QLabel:
    lb = QLabel(text.replace("\n", "<br>"))
    lb.setWordWrap(True)
    theme.set_inline_style(lb, f"font-size:{theme.fpx(14)}px;color:{theme.LABEL_2};background:transparent;")
    lb.setTextFormat(Qt.RichText)
    return lb


class _AppUpdateWorker(QThread):
    """后台检查更新(不阻塞界面线程); 结果经信号回传界面。"""

    done = Signal(dict)
    failed = Signal(str, str)            # (kind, msg)

    def run(self):
        try:
            self.done.emit(app_update.check_app_update())
        except app_update.AppUpdateError as e:
            self.failed.emit(e.kind, e.message)
        except Exception as e:           # 兜底: 未预期异常也要让界面恢复
            self.failed.emit("http", str(e))


# 运行中的检查线程(模块级强引用): 页面中途销毁(语言/主题切换整窗重建)或
# 窗口关闭时, 线程对象不会被连带销毁/回收; 跑完由 _watch_worker 收尾。
# 应用退出(aboutToQuit)再兜底等一手, 不留 "QThread: Destroyed while running"。
_LIVE_WORKERS: list = []


def _watch_worker(w: QThread):
    """登记运行中的检查线程: finished 后移出列表并 deleteLater 收尾;
    应用退出(aboutToQuit)时等它跑完(检查自带15s超时)。"""
    _LIVE_WORKERS.append(w)
    qapp = QCoreApplication.instance()

    def _wait_on_quit():
        if w.isRunning():
            w.wait(15000)

    def _cleanup():
        if w in _LIVE_WORKERS:
            _LIVE_WORKERS.remove(w)
        if qapp is not None:
            try:
                qapp.aboutToQuit.disconnect(_wait_on_quit)
            except (RuntimeError, TypeError):
                pass
        w.deleteLater()

    w.finished.connect(_cleanup)
    if qapp is not None:
        qapp.aboutToQuit.connect(_wait_on_quit)


def _notes_text(body: str) -> str:
    """发布说明整理: 掐头去尾/压掉连续空行; 空则给占位文案; 超长截断。"""
    txt = (body or "").replace("\r\n", "\n").strip()
    while "\n\n\n" in txt:
        txt = txt.replace("\n\n\n", "\n\n")
    if not txt:
        txt = t("这个版本没有填写发布说明。",
                "No release notes for this version.")
    if len(txt) > 40000:
        txt = txt[:40000] + "\n\n" + t("……（说明过长，已截断）",
                                       "… (notes truncated)")
    return txt


class _UpdateResultDialog(QDialog):
    """发现新版本弹窗: 版本头(当前→最新) + 便携升级说明 + 发布说明 +
    「打开下载页」主按钮。560×440 可拉伸, 配色全走主题常量(明暗通用)。"""

    def __init__(self, info: dict, parent=None):
        super().__init__(parent)
        self.info = info
        latest = str(info.get("latest") or "")
        self.setWindowTitle(
            t(f"发现新版本 {latest}", f"New version available: {latest}"))
        self.resize(560, 440)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel(f"{VERSION} → {latest}")
        title.setStyleSheet(f"font-size:20px;font-weight:800;"
                            f"color:{theme.LABEL};background:transparent;")
        head.addWidget(title)
        if info.get("prerelease"):
            chip = QLabel(t("预发布版", "Pre-release"))
            chip.setAlignment(Qt.AlignCenter)
            theme.set_inline_style(chip, f"color:{theme.CHIP_FG};"
                               f"background:{theme.CHIP_BG};"
                               f"border-radius:9px;font-size:{theme.fpx(12)}px;"
                               "font-weight:700;padding:2px 8px;")
            head.addWidget(chip)
        head.addStretch(1)
        v.addLayout(head)

        note = QLabel(t("绿色便携版：下载新压缩包解压后直接运行即可，"
                        "你的照片库不受影响。",
                        "Portable app: download and unzip the new build to "
                        "run it — your photo library stays untouched."))
        note.setWordWrap(True)
        theme.set_inline_style(note, f"font-size:{theme.fpx(13)}px;color:{theme.LABEL_2};"
                           "background:transparent;")
        v.addWidget(note)

        asset_name = str(info.get("asset_name") or "")
        if asset_name:
            try:
                mb = int(info.get("asset_size") or 0) / (1024 * 1024)
            except (TypeError, ValueError):
                mb = 0.0
            asset = QLabel(t(f"下载文件：{asset_name}（{mb:.1f} MB）",
                             f"Download: {asset_name} ({mb:.1f} MB)"))
            asset.setWordWrap(True)
            theme.set_inline_style(asset, f"font-size:{theme.fpx(12)}px;color:{theme.LABEL_3};"
                                "background:transparent;")
            v.addWidget(asset)

        self.notes = QTextBrowser()
        self.notes.setReadOnly(True)
        self.notes.setOpenExternalLinks(True)
        theme.set_inline_style(self.notes,
            f"QTextBrowser {{ background:{theme.CARD}; color:{theme.LABEL}; "
            f"border:1px solid {theme.CARD_BORDER}; border-radius:10px; "
            f"font-size:{theme.fpx(13.5)}px; }}"
        )
        self.notes.document().setDocumentMargin(14)
        self.notes.setMarkdown(_notes_text(str(info.get("notes") or "")))
        v.addWidget(self.notes, 1)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.addStretch(1)
        close = QPushButton(t("关闭", "Close"))
        close.setCursor(Qt.PointingHandCursor)
        close.clicked.connect(self.reject)
        btns.addWidget(close)
        dl = QPushButton(t("打开下载页", "Open download page"))
        dl.setObjectName("Primary")
        dl.setCursor(Qt.PointingHandCursor)
        dl.clicked.connect(self._open_page)
        btns.addWidget(dl)
        v.addLayout(btns)

    def _open_page(self):
        QDesktopServices.openUrl(
            QUrl(str(self.info.get("html_url") or RELEASES_PAGE)))
        self.accept()


class AboutPage(QWidget):
    def __init__(self, lib, win, assets_dir: Path):
        super().__init__()
        self.lib = lib
        self.win = win
        self.assets = assets_dir
        self._upd_worker = None          # 检查中禁重复点击; finished 时清引用
        self._build_ui()
        # 页面销毁(语言/主题切换整窗重建, 或退出)时等后台检查收尾,
        # 防 "QThread: Destroyed while thread is still running"
        self.destroyed.connect(lambda *_: self._wait_update_worker())

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)
        from ..theme.widgets import PageHeader
        lay.addWidget(PageHeader(t("关于", "About")))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        cv = QVBoxLayout(content)
        cv.setContentsMargins(0, 0, 16, 24)
        cv.setSpacing(14)
        scroll.setWidget(content)
        lay.addWidget(scroll, 1)

        # ---- 头卡: logo + 名称 + 版本 ----
        head = QFrame()
        head.setObjectName("Card")
        hv = QVBoxLayout(head)
        hv.setContentsMargins(24, 20, 24, 20)
        hv.setSpacing(6)
        logo = QLabel()
        logo.setAlignment(Qt.AlignHCenter)
        pm = QIcon(str(self.assets / "brand" / "logo.png")).pixmap(110, 110)
        if not pm.isNull():
            logo.setPixmap(pm)
        hv.addWidget(logo)
        name = QLabel(t("BirdTrace Windows 版", "BirdTrace for Windows"))
        name.setAlignment(Qt.AlignHCenter)
        name.setStyleSheet(f"font-size:24px;font-weight:800;color:{theme.LABEL};"
                           "background:transparent;padding-top:6px;")
        hv.addWidget(name)
        ver = QLabel(t(f"版本 {VERSION} · 便携版 · Windows 鸟图收容所",
                       f"Version {VERSION} · Portable · "
                       "A Windows shelter for your bird photos"))
        ver.setAlignment(Qt.AlignHCenter)
        theme.set_inline_style(ver, f"font-size:{theme.fpx(13)}px;color:{theme.BLUE};font-weight:600;"
                          "background:transparent;")
        hv.addWidget(ver)
        # 使用指南(WP-Q4): 与导航「帮助」/F1 开同一个对话框(主窗口复用);
        # 检查软件更新: 后台查 GitHub Releases, 结果走 update_status / 弹窗
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch(1)
        guide = QPushButton(t("使用指南", "User guide"))
        guide.setCursor(Qt.PointingHandCursor)
        guide.clicked.connect(self._open_guide)
        row.addWidget(guide)
        self.btn_check_update = QPushButton(t("检查软件更新", "Check for updates"))
        self.btn_check_update.setCursor(Qt.PointingHandCursor)
        self.btn_check_update.clicked.connect(self._check_update)
        row.addWidget(self.btn_check_update)
        row.addStretch(1)
        hv.addLayout(row)
        # 检查结果/失败提示(默认隐藏, 点「检查软件更新」才出现): 12px 弱化色
        self.update_status = QLabel("")
        self.update_status.setAlignment(Qt.AlignHCenter)
        self.update_status.setWordWrap(True)
        theme.set_inline_style(self.update_status,
            f"font-size:{theme.fpx(12)}px;color:{theme.LABEL_3};background:transparent;")
        self.update_status.hide()
        hv.addWidget(self.update_status)
        cv.addWidget(head)

        # ---- 关于（原文案精简排版）----
        c1, v1 = _card(t("这是什么", "What this is"))
        v1.addWidget(_body(
            t("一个 Windows 鸟友的鸟图管理自救项目。\n"
              "选片有师兄的 <b>SuperPicky</b>，手机端有师兄的 <b>慧眼观鸟</b>和"
              " WarDen 的 <b>BirdTrace</b>——都很优秀，优秀到我一度觉得"
              "“只要负责拍糊就行”。但成片在 Windows 上往哪儿放、怎么管、怎么认，"
              "一直是痛点，总不能靠文件夹命名“最终版_真的最终版_这只肯定是某鸟”续命。"
              "于是借鉴师兄们的思路，<b>给 Windows 补个作业</b>。",
              "A Windows birder's do-it-yourself rescue project for bird "
              "photo management.\n"
              "For culling there is a senior birder's <b>SuperPicky</b>, "
              "and on the phone a senior birder's <b>Huiyan Birding</b> and "
              "WarDen's <b>BirdTrace</b> — all excellent, so excellent that "
              "for a while I figured my only job was to “be in charge of "
              "the blurry shots”. But where keepers should live on Windows, "
              "how to organize them, how to identify them — that has always "
              "been the pain point; you can't keep a library alive on folder "
              "names like “final_really-final_this-one-is-definitely-some-"
              "bird”. So, borrowing the seniors' ideas, <b>I'm turning in "
              "the missing homework for Windows</b>.")))
        cv.addWidget(c1)

        c2, v2 = _card(t("使用须知", "Good to know"))
        v2.addWidget(_body(
            t("<b>无偿使用</b>：不收费、不订阅、不弹窗问你要不要“升级专业版”。\n"
              "<b>识别模型</b>：WarDen 个人训练的 BirdTrace 模型。"
              "加了地区筛选，识别率很能打；不加？偶尔“鸟界脸盲但很自信”"
              "——别故意拿非洲鸟考它。\n"
              "<b>持续完善</b>：有空就干，干完再说。发现问题欢迎反馈；"
              "没发现问题？说明今天运气不错。",
              "<b>Free of charge</b>: no fees, no subscriptions, and no "
              "pop-ups asking whether you'd like to “upgrade to Pro”.\n"
              "<b>Recognition model</b>: the BirdTrace model, trained "
              "personally by WarDen. With regional filtering on, its "
              "accuracy really holds its own; without it? Occasionally "
              "“face-blind about birds but very confident” — please don't "
              "quiz it on African birds on purpose.\n"
              "<b>Always improving</b>: I work on it when I find the time, "
              "and we'll see from there. Spotted a problem? Feedback is "
              "welcome. Spotted nothing? Then today must be your lucky day.")))
        cv.addWidget(c2)

        # ---- 开发者 ----
        c3, v3 = _card(t("开发者", "Developer"))
        who = self.lib.copyright_defaults_get().get("creator", "")
        dev_txt = (t(f"设计与开发：{who}<br>",
                     f"Design &amp; development: {who}<br>") if who
                   else t("设计与开发：一位 Windows 鸟友<br>",
                          "Design &amp; development: a Windows birder<br>"))
        v3.addWidget(_body(
            dev_txt +
            t("全球征集<b>同济校友观鸟爱好者</b>——是校友且观鸟，"
              "属于“双重稀有刷新”，欢迎来聊；不是也没关系，软件照样免费用。"
              "微信：<b>tubage989525</b>",
              "Calling worldwide for <b>Tongji alumni who love birding</b> "
              "— being both an alumnus and a birder counts as a “double "
              "rare sighting”, so come say hi; if you're neither, no "
              "worries — the app is still free. "
              "WeChat: <b>tubage989525</b>")))
        cv.addWidget(c3)

        # ---- 致谢 ----
        c4, v4 = _card(t("致谢 · 开源与数据", "Acknowledgments · Open source & data"))
        # IUCN 数据缺失时「保护等级数据」一项不出现
        if load_iucn_status():
            _im = load_iucn_meta()
            _iver = str(_im.get("red_list_version") or "").strip()
            _ifat = str(_im.get("fetched_at") or "").strip()
            # 年份只取自版本号或抓取时间; 都没有就不写年份(不写死)
            _iyr = (_iver[:4] if len(_iver) >= 4 and _iver[:4].isdigit()
                    else (_ifat[:4] if len(_ifat) >= 4 and _ifat[:4].isdigit()
                          else ""))
            _icite = ((f"IUCN {_iyr}. " if _iyr else "IUCN. ")
                      + "IUCN Red List of Threatened Species. "
                      + (f"Version {_iver}. " if _iver else "")
                      + "www.iucnredlist.org")
            iucn_item = t(
                f"· 保护等级数据：{_icite}（仅含各鸟种等级码；非商业使用，不代表 IUCN 认可本软件）<br>",
                f"· Conservation status data: {_icite} (category codes only; non-commercial use; not an endorsement by IUCN)<br>",
            )
            # AviList 对应表署名(CC BY 4.0): 版本/引用取自 iucn_meta 的
            # crosswalk 块, 不写死年份; meta 没带对应表(--no-crosswalk 构建)
            # 时不显示这一行
            _cx = _im.get("crosswalk")
            _cx = _cx if isinstance(_cx, dict) else {}
            _cver = str(_cx.get("version") or "").strip()
            _ccite = str(_cx.get("citation") or "").strip()
            _clic = str(_cx.get("license") or "").strip()
            if _cx:
                _cxname = "AviList" + (f" {_cver}" if _cver else "")
                _cxpart_zh = "；".join(p for p in (_ccite, _clic) if p)
                _cxpart_en = "; ".join(p for p in (_ccite, _clic) if p)
                _cxtail_zh = f"（{_cxpart_zh}）" if _cxpart_zh else ""
                _cxtail_en = f" ({_cxpart_en})" if _cxpart_en else ""
                iucn_item += t(
                    f"· 鸟种与 IUCN 评估的对应关系参考 {_cxname}{_cxtail_zh}<br>",
                    f"· Species-to-assessment mapping refers to {_cxname}"
                    f"{_cxtail_en}<br>",
                )
        else:
            iucn_item = ""
        v4.addWidget(_body(
            t("· 鸟类识别模型 BirdTrace FastViT-MA36（10480类）· 鸟体检测模型"
              " —— <b>BirdTrace（by WarDen）</b><br>"
              "· 分类体系 eBird/Clements v2025 · 地理先验 eBird Status &amp; Trends<br>"
              + iucn_item +
              "· 中文名《中国观鸟年报》（中国观鸟记录中心）<br>"
              "· 地图引擎 MapLibre GL JS（开源）· 底图 高德<br>"
              "· 照片美学评分模型 TOPIQ-IAA（IQA-PyTorch，Chaofeng Chen）："
              "权重许可 CC BY-NC-SA 4.0（非商业、署名、相同方式共享），"
              "模型文件不随 AGPL 覆盖；许可全文见包内 "
              "licenses/CC-BY-NC-SA-4.0.txt<br>"
              "· 界面 PySide6/Qt · 推理 ONNX Runtime<br><br>"
              "灵感与生态伙伴：BirdTrace（Android）· 慧眼观鸟（iOS）· "
              "SuperPicky 慧眼选鸟 · SuperBirdTools<br>"
              "同一个模型，同一群人，让拍鸟人各取所需。",
              "· Bird recognition model BirdTrace FastViT-MA36 (10,480 "
              "classes) · bird detection model — <b>BirdTrace (by "
              "WarDen)</b><br>"
              "· Taxonomy eBird/Clements v2025 · geographic prior eBird "
              "Status &amp; Trends<br>"
              + iucn_item +
              "· Chinese names: China Bird Annual Report (China Bird Record Center)<br>"
              "· Map engine MapLibre GL JS (open source) · basemap Amap<br>"
              "· Photo aesthetics model TOPIQ-IAA (IQA-PyTorch, Chaofeng "
              "Chen): weights licensed CC BY-NC-SA 4.0 (non-commercial, "
              "attribution, share-alike); the model file is not covered "
              "by the AGPL; full text in licenses/CC-BY-NC-SA-4.0.txt<br>"
              "· UI PySide6/Qt · inference ONNX Runtime<br><br>"
              "Inspiration and fellow apps: BirdTrace (Android) · Huiyan "
              "Birding (iOS) · SuperPicky · SuperBirdTools<br>"
              "One model, one community, letting every birder take what "
              "they need.")))
        cv.addWidget(c4)

        tail = QLabel(t("© 2026 BirdTrace Windows版 · 无偿使用 · 放心用，别客气",
                        "© 2026 BirdTrace for Windows · Free to use · "
                        "Make yourself at home"))
        tail.setAlignment(Qt.AlignHCenter)
        theme.set_inline_style(tail, f"font-size:{theme.fpx(12)}px;color:{theme.LABEL_3};background:transparent;"
                           "padding:6px;")
        cv.addWidget(tail)
        cv.addStretch(1)

    # ---- 检查软件更新(GitHub Releases) ----
    def _check_update(self):
        """后台线程查 GitHub Releases; 界面只接信号, 全程不阻塞。"""
        w = self._upd_worker
        if w is not None and w.isRunning():
            return                        # 检查进行中: 忽略重复点击
        self.btn_check_update.setEnabled(False)
        self.btn_check_update.setText(t("正在检查…", "Checking…"))
        self.update_status.setTextFormat(Qt.PlainText)
        self.update_status.setText(t("正在检查更新…", "Checking for updates…"))
        self.update_status.show()
        w = _AppUpdateWorker()            # 不设父对象: 页面销毁不连带销毁运行中的线程
        self._upd_worker = w
        w.done.connect(self._on_update_done)
        w.failed.connect(self._on_update_failed)
        w.finished.connect(self._on_update_finished)
        _watch_worker(w)                  # 模块级持有 + aboutToQuit 兜底收尾
        w.start()

    def _on_update_finished(self):
        # finished 晚于 done/failed 派发; 比对 sender, 防旧线程清掉新引用
        w = self.sender()
        if w is not None and self._upd_worker is w:
            self._upd_worker = None

    def _wait_update_worker(self):
        w = getattr(self, "_upd_worker", None)
        if w is not None and w.isRunning():
            w.wait(8000)                  # 检查自带15s超时, 收尾最多等8秒

    def _reset_update_button(self):
        self.btn_check_update.setEnabled(True)
        self.btn_check_update.setText(t("检查软件更新", "Check for updates"))

    def _on_update_done(self, info: dict):
        self._reset_update_button()
        latest = str(info.get("latest") or "")
        if info.get("has_update"):
            self.update_status.setText(
                t(f"发现新版本 {latest}", f"New version available: {latest}"))
            _UpdateResultDialog(info, self).exec()
        elif latest:
            self.update_status.setText(
                t(f"已是最新版本（当前 {VERSION}）",
                  f"You are up to date ({VERSION})"))
        else:
            self.update_status.setText(
                t(f"当前版本 {VERSION}（暂未发布更新版本）",
                  f"Current version {VERSION} (no newer release "
                  "published yet)"))

    def _on_update_failed(self, kind: str, msg: str):
        self._reset_update_button()
        # 失败文案做成可点链接: 离线/限流时一键直达 Releases 页兜底
        self.update_status.setTextFormat(Qt.RichText)
        self.update_status.setOpenExternalLinks(True)
        self.update_status.setText(
            f'<a href="{RELEASES_PAGE}">{html.escape(msg)}</a>')

    def _open_guide(self):
        """打开主窗口的使用指南对话框(WP-Q4; 无主窗口引用时静默)。"""
        fn = getattr(self.win, "show_help", None)
        if callable(fn):
            fn()

    def refresh(self):
        pass
