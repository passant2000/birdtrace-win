# -*- coding: utf-8 -*-
"""时间线动作(c8): 批量分享卡/导出向导/查重/记录中心/静态站/「工具▾」菜单。"""
from __future__ import annotations

import shutil
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QPushButton

from ...i18n import t, sname
from ...core import prefs
from ... import theme
from ...media import ensure_thumbnail
from ...theme.widgets import (PhotoGridItem, grid_tile_of, ThemedDateEdit,
                              make_menu)


def site_sync_done_text(res: dict, out: dict) -> str:
    """同步完成弹窗正文(纯函数, 便于单测)。
    TL10(2026-12-13): 低置信鸟种数之后补上 WP-M build_site 的三个排除数
    (因待定/拒绝/1~2星未上站的照片张数, 为0的项不显示)。
    WP-WEB(2026-12-13): 正式网址/本次部署两行之后、低置信句之前加固定
    提示——站内含生涯清单页, 手机「添加到主屏幕」后已打开的页面可离线看。"""
    exc = res.get("excluded_species") or 0
    exc_note = ""
    if exc:
        exc_note = t(
            f"\n\n另有 {exc} 个识别把握低的鸟种未上站，可在待复核"
            "页确认后重新同步。",
            f"\n\n{exc} low-confidence species are not "
            "published; confirm them in Review and sync "
            "again.")
    # 因标记档位未上站的照片数(WP-M excluded_*): 各自一行, 0不显示
    lines = []
    for key, zh_t, en_t in (
            ("excluded_pending", "因标记为待定未上站 {n} 张",
             "{n} photo(s) not published: marked pending"),
            ("excluded_reject", "因标记为拒绝未上站 {n} 张",
             "{n} photo(s) not published: marked reject"),
            ("excluded_low_star", "因星级只有 1~2 星未上站 {n} 张",
             "{n} photo(s) not published: rating only 1~2 stars")):
        n = res.get(key) or 0
        if n:
            lines.append(t(zh_t.format(n=n), en_t.format(n=n)))
    extra = ("\n\n" + "\n".join(lines)) if lines else ""
    tip = t(
        "\n\n网站含生涯清单页。手机浏览器打开后可选「添加到主屏幕」，"
        "断网也能看已经打开过的页面。",
        "\n\nThe site includes a life-list page. On your phone, open "
        "it in the browser and choose Add to Home Screen — pages you "
        "have opened keep working offline.")
    cleanup_note = ""
    if out.get("cleanup"):
        from ...core.site_sync import cleanup_summary_text
        cleanup_note = "\n\n" + cleanup_summary_text(out)
    return t(
        f"已部署 {res['species']} 个鸟种 / {res['thumb']} 张图。\n\n"
        f"正式网址：{out['project_url']}\n"
        f"本次部署：{out['url'] or out['project_url']}"
        + cleanup_note + tip + exc_note + extra,
        f"Deployed {res['species']} species / "
        f"{res['thumb']} images.\n\nSite: "
        f"{out['project_url']}\nThis deployment: "
        f"{out['url'] or out['project_url']}" + cleanup_note + tip + exc_note + extra)


class ActionsMixin:
    """ActionsMixin(c8自timeline_page纯搬家, 方法体零改动)。"""

    def _batch_share(self):
        """批量分享卡导出(0.8-⑥): 日期范围+可选鸟种 → 每鸟种一张最美。
        0.8.6: 默认日期=时间线当前选中节点(年/月/日), 没点过=今天。"""
        from ..batch_share_dialog import BatchShareDialog
        BatchShareDialog(self.lib, self.win,
                         preset=self._sel_date_range()).exec()

    def _export_wizard(self):
        """导出向导(0.8-④): 复制到新位置 / 原地重命名。"""
        from ..export_dialog import ExportDialog
        ExportDialog(self.lib, self.win).exec()

    def _open_dups(self):
        """查重取舍(WP-DUPCULL, 2026-12-15 重做): 画面相近的照片一组一组
        并排比较并快速取舍——标「不要」= 选片里的拒绝(立即写库可撤销,
        原始文件绝不动); 关闭后整页强刷。"""
        from ..dup_dialog import open_dup_dialog

        def _after(r=0):
            try:
                if r:
                    self.refresh(force=True)
            except RuntimeError:
                pass
        open_dup_dialog(self.lib, self.win, owner=self.win, on_closed=_after)

    def _open_birdreport(self):
        """观鸟记录中心导出(1.0冲刺④): CSV上报行+最美照归集。"""
        from ..birdreport_dialog import BirdReportDialog
        BirdReportDialog(self.lib, self.win).exec()

    def _open_site(self):
        """静态图库站(1.0冲刺⑩): 一键生成纯静态站。"""
        from PySide6.QtWidgets import QFileDialog, QProgressDialog
        # WP-P: 起始=上次站点输出目录, 没有才落图片目录
        dest = QFileDialog.getExistingDirectory(
            self, t("选择站点输出文件夹（建议空目录）",
                    "Choose output folder (empty recommended)"),
            str(prefs.last_dir(self.lib, "static_site",
                               Path.home() / "Pictures")))
        if not dest:
            return
        prefs.set_last_dir(self.lib, "static_site", dest)
        from ...core.static_site import build_site
        pd = QProgressDialog(t("正在生成站点…", "Building site…"),
                             t("取消", "Cancel"), 0, 0, self)
        pd.setWindowModality(Qt.WindowModal)
        pd.setMinimumDuration(300)
        try:
            res = build_site(self.lib, Path(dest))
        except Exception as e:
            pd.cancel()
            QMessageBox.warning(self, t("生成失败", "Build failed"), str(e))
            return
        pd.cancel()
        # TL10(2026-12-13): 完成提示补上因待定/拒绝/低星未上站的张数(0不显示)
        lines = []
        for key, zh_t, en_t in (
                ("excluded_pending", "因标记为待定未上站 {n} 张",
                 "{n} photo(s) not published: marked pending"),
                ("excluded_reject", "因标记为拒绝未上站 {n} 张",
                 "{n} photo(s) not published: marked reject"),
                ("excluded_low_star", "因星级只有 1~2 星未上站 {n} 张",
                 "{n} photo(s) not published: rating only 1~2 stars")):
            n = res.get(key) or 0
            if n:
                lines.append(t(zh_t.format(n=n), en_t.format(n=n)))
        excl_note = ("\n\n" + "\n".join(lines)) if lines else ""
        QMessageBox.information(
            self, t("静态站已生成", "Site built"),
            t(f"已生成 {res['species']} 个鸟种 / {res['thumb']} 张缩略图 到\n"
              f"{res['dest']}\n\n把该文件夹拖到 Cloudflare Pages（免费）"
              "即可上线；index.html 双击本地也能看。",
              f"Built {res['species']} species / {res['thumb']} thumbs at\n"
              f"{res['dest']}\n\nDrag the folder to Cloudflare Pages to "
              "publish; index.html also opens locally.") + excl_note)

    def _sync_site_cloud(self):
        """同步到云端(2026-12-01): 静态站直传 Cloudflare Pages,
        wrangler同款直传+增量(check-missing只补缺)。后台线程+进度对话框。"""
        from ...core import site_sync
        cfg = site_sync.read_config(self.lib)
        if not cfg["account"] or not cfg["token"]:
            QMessageBox.information(
                self, t("先配置同步", "Set up sync first"),
                t("请先到 设置 → 同步到云端（静态站）填写 Account ID 与 "
                  "API Token。",
                  "Fill in the Account ID and API token under Settings → "
                  "Cloud sync (static site) first."))
            return
        if getattr(self, "_sync_in_progress", False):
            QMessageBox.information(
                self, t("正在同步", "Sync in progress"),
                t("上一次同步还在后台进行，请等它结束。",
                  "The previous sync is still running; please wait."))
            return
        if QMessageBox.question(
                self, t("同步到云端", "Sync to cloud"),
                t(f"重建静态站并部署到 https://{cfg['project']}.pages.dev ？\n"
                  "增量上传：云端已有内容自动跳过；首次部署自动创建项目。",
                  f"Rebuild the site and deploy to "
                  f"https://{cfg['project']}.pages.dev?\n"
                  "Incremental: existing assets are skipped; the project is "
                  "created automatically on first deploy."),
                ) != QMessageBox.Yes:
            return

        from PySide6.QtCore import QObject, QUrl
        from PySide6.QtCore import Signal as QSignal
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtWidgets import QProgressDialog

        class _Worker(QObject):
            progress = QSignal(int, str)
            finished = QSignal(bool, str, str, str)   # ok, title, body, url

            def __init__(self, lib, cfg):
                super().__init__()
                self.lib = lib
                self.cfg = cfg
                self._cancel = threading.Event()

            def cancel(self):
                self._cancel.set()

            def run(self):
                from ...core.static_site import build_site
                tmp = Path(tempfile.mkdtemp(prefix="birdtrace-sync-"))
                try:
                    self.progress.emit(2, t("正在生成站点…", "Building site…"))
                    res = build_site(self.lib, tmp)

                    def cb(stage, done, total, detail):
                        if stage == "hash":
                            pct = 5 + int(25 * done / max(total, 1))
                            self.progress.emit(pct, f"{done}/{total}  {detail}")
                        elif stage == "upload":
                            pct = 35 + int(60 * done / max(total, 1))
                            self.progress.emit(pct, detail)
                        else:
                            self.progress.emit(
                                32 if stage == "missing" else 97, detail)

                    out = site_sync.deploy_folder(
                        self.cfg["account"], self.cfg["token"],
                        self.cfg["project"], tmp, progress=cb,
                        cancel_check=self._cancel.is_set,
                        state_dir=self.lib.root)
                    body = site_sync_done_text(res, out)
                    self.finished.emit(True, t("同步完成", "Sync complete"),
                                       body, out["project_url"])
                except site_sync.SyncCancelled:
                    self.finished.emit(
                        False, t("已取消", "Cancelled"),
                        t("同步已取消，站点未上线。",
                          "Sync cancelled; nothing was published."), "")
                except Exception as e:      # SyncError与意外错误同样呈现
                    self.finished.emit(False, t("同步失败", "Sync failed"),
                                        str(e), "")
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)

        self._sync_in_progress = True
        self._sync_worker = w = _Worker(self.lib, cfg)
        pd = QProgressDialog("", t("取消", "Cancel"), 0, 100, self)
        pd.setWindowModality(Qt.WindowModal)
        pd.setMinimumDuration(300)
        pd.setMinimumWidth(430)

        def on_prog(pct, label):
            if not pd.wasCanceled():
                pd.setValue(min(int(pct), 99))   # 100会让进度框自动收尾
                pd.setLabelText(label)

        def on_fin(ok, title, body, url):
            self._sync_in_progress = False
            pd.cancel()
            if not ok:
                QMessageBox.warning(self, title, body)
                return
            if not url:
                QMessageBox.information(self, title, body)
                return
            box = QMessageBox(self)
            box.setWindowTitle(title)
            box.setText(body)
            open_btn = box.addButton(t("打开网页", "Open site"),
                                     QMessageBox.AcceptRole)
            box.addButton(t("关闭", "Close"), QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is open_btn:
                QDesktopServices.openUrl(QUrl(url))

        w.progress.connect(on_prog)
        w.finished.connect(on_fin)
        pd.canceled.connect(w.cancel)
        threading.Thread(target=w.run, daemon=True).start()

    def _read_file_ratings(self):
        """从照片文件读取星级(2026-12-13): 把其他软件(支持 XMP/EXIF 分级的软件/资源管理器等)
        写进照片文件的星级带入鸟迹——给已导入但还没评星的照片补星。
        只填还没有评星的照片, 已评过星的不改动; 只读文件, 绝不写回。
        照 _sync_site_cloud 范式: 后台线程只逐张 read_rating(不碰数据库),
        扫完回界面线程确认+一次性写库。"""
        from ...core.importer import (apply_file_ratings,
                                      collect_file_ratings,
                                      file_rating_candidates)
        if getattr(self, "_file_rating_busy", False):
            QMessageBox.information(
                self, t("正在读取", "Scan in progress"),
                t("上一次读取还在后台进行，请等它结束。",
                  "The previous scan is still running; please wait."))
            return
        from PySide6.QtCore import QObject
        from PySide6.QtCore import Signal as QSignal
        from PySide6.QtWidgets import QProgressDialog

        candidates = file_rating_candidates(self.lib)   # 界面线程查库

        class _Worker(QObject):
            progress = QSignal(int, int)
            finished = QSignal(list, bool)   # found, cancelled

            def __init__(self, cands):
                super().__init__()
                self.cands = cands
                self._cancel = False

            def cancel(self):
                self._cancel = True

            def run(self):
                found = collect_file_ratings(
                    self.cands, progress_cb=self.progress.emit,
                    cancelled_cb=lambda: self._cancel)
                self.finished.emit(found, self._cancel)

        self._file_rating_busy = True
        w = self._file_rating_worker = _Worker(candidates)
        pd = QProgressDialog(t("正在读取照片文件里的星级…",
                               "Reading star ratings from files…"),
                             t("取消", "Cancel"), 0, max(len(candidates), 1),
                             self)
        pd.setWindowModality(Qt.WindowModal)
        pd.setMinimumDuration(300)

        def on_prog(done, total):
            if not pd.wasCanceled():
                pd.setValue(min(int(done), int(total)))

        def on_fin(found, cancelled):
            self._file_rating_busy = False
            pd.cancel()
            if cancelled:
                return
            m = len(found)
            if not m:
                QMessageBox.information(
                    self, t("从照片文件读取星级", "Read star ratings from files"),
                    t("没有发现文件里带星级且尚未评星的照片",
                      "No unrated photos with star ratings in their files "
                      "were found"))
                return
            if QMessageBox.question(
                    self, t("从照片文件读取星级", "Read star ratings from files"),
                    t(f"库里有 {len(candidates)} 张尚未评星的照片，其中 {m} 张的"
                      f"文件里带有星级。带入这 {m} 张？（在鸟迹里已评过星的"
                      "照片不会改动）",
                      f"{len(candidates)} photos in the library have no star "
                      f"rating yet, and {m} of them carry a rating inside "
                      f"their file. Apply these {m}? (Photos already rated "
                      "in BirdTrace are not touched)"),
                    ) != QMessageBox.Yes:
                return
            n = apply_file_ratings(self.lib, found)   # 界面线程一次性写库
            self.lib._mark_dirty_tx(photo_ids=[pid for pid, _s in found])
            self.lib.conn.commit()
            self.refresh(force=True)
            if hasattr(self.win, "library_changed"):
                self.win.library_changed.emit()
            QMessageBox.information(
                self, t("从照片文件读取星级", "Read star ratings from files"),
                t(f"已带入 {n} 张星级",
                  f"Applied star ratings to {n} photos"))

        w.progress.connect(on_prog)
        w.finished.connect(on_fin)
        pd.canceled.connect(w.cancel)
        threading.Thread(target=w.run, daemon=True).start()

    # ---------- 标签/作品集(1.0冲刺⑭⑮) ----------

    def _build_tools_button(self):
        """「工具」菜单按钮(UI重设计c8): 低频工具降级收纳——导出/查重/
        记录中心/静态站收进菜单, 头部只留高频(选择/批量分享/连拍折叠/档位)。
        右侧箭头由全局QSS(QToolButton#ToolsBtn + ::menu-indicator)用主题色
        自绘——旧版文字里带「▾」且 QToolButton 没有任何全局样式, 深色主题下
        是白底原生外观。
        WP-P(2026-12-13): 菜单按用途分三组(导出/发布/整理), 组间加分隔,
        组名用 QMenu.addSection; 各项的槽与提示文字不变。"""
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QToolButton
        btn = QToolButton()
        btn.setObjectName("ToolsBtn")
        btn.setText(t("工具", "Tools"))
        btn.setCursor(Qt.PointingHandCursor)
        btn.setPopupMode(QToolButton.InstantPopup)
        m = make_menu(btn)
        m.addSection(t("导出", "Export"))
        a_exp = m.addAction(t("导出…", "Export…"))
        a_exp.setToolTip(t("按范围/方式批量导出或原地重命名",
                           "Batch export or rename in place by range/mode"))
        a_rep = m.addAction(t("记录中心…", "Bird report…"))
        a_rep.setToolTip(t(
            "按观鸟记录中心(birdreport.cn)导入思路导出上报行 CSV，"
            "并归集每鸟种最美照配合上传",
            "Export report rows as CSV for birdreport.cn-style upload, "
            "plus one best photo per species"))
        a_site = m.addAction(t("静态站…", "Static site…"))
        a_site.setToolTip(t(
            "一键生成纯静态图库站（手机优先/深浅跟随系统/鸟种·时间·地区"
            "三视图）——鸟点名与坐标绝不进站点数据，原图绝不出库",
            "Generate a static gallery site (mobile-first, three views); "
            "spot names/coordinates never included, originals never "
            "exported"))
        # 今日收获卡入口(TL9 2026-12-13, WP-CARD): 以日期树选中的日期打开
        a_day = m.addAction(t("今日收获卡…", "Today's harvest card…"))
        a_day.setToolTip(t(
            "把某一天的照片做成一张可分享的收获卡",
            "Turn one day's photos into a shareable harvest card"))
        m.addSection(t("发布", "Publish"))
        a_sync = m.addAction(t("同步到云端…", "Sync to cloud…"))
        a_sync.setToolTip(t(
            "把静态站一键发布到 Cloudflare Pages（增量，只传新图）；"
            "需先在设置页填 Account ID 与 API Token",
            "Publish the static site to Cloudflare Pages in one click "
            "(incremental); set the Account ID and API token in Settings "
            "first"))
        m.addSection(t("整理", "Organize"))
        a_dup = m.addAction(t("查重取舍…", "Dedup && cull…"))
        a_dup.setToolTip(t(
            "把画面相近的照片一组一组并排比较并取舍；"
            "标「不要」=选片里的拒绝，文件不动",
            "Compare similar photos side by side, group by group, and cull "
            "them; marking \u201cdrop\u201d = Reject in culling, files are "
            "never touched"))
        a_rate = m.addAction(t("从照片文件读取星级…",
                               "Read star ratings from files…"))
        a_rate.setToolTip(t(
            "把照片文件里由其他软件写入的星级（资源管理器「详细信息-"
            "分级」等支持 XMP/EXIF 分级的软件）带入鸟迹；只填还没有评星的照片，"
            "已评过星的不改动，也不写回照片文件",
            "Bring in star ratings written into photo files by other "
            "apps (Explorer \"Details - Rating\" and other XMP/EXIF-aware "
            "software); only unrated photos are filled, rated photos are "
            "untouched, and files are never modified"))
        a_exp.triggered.connect(self._export_wizard)
        a_dup.triggered.connect(self._open_dups)
        a_rep.triggered.connect(self._open_birdreport)
        a_site.triggered.connect(self._open_site)
        a_day.triggered.connect(self._open_day_card)
        a_sync.triggered.connect(self._sync_site_cloud)
        a_rate.triggered.connect(self._read_file_ratings)
        btn.setMenu(m)
        return btn

    def _open_day_card(self):
        """今日收获卡(TL9→WP-CARD): 以当前日期树选中的日期(没有则None)
        打开收获卡对话框; 惰性import(对话框由WP-CARD提供)。"""
        from ..day_card_dialog import open_day_card_dialog
        key = getattr(self, "_chips_key", None)
        # 只有日节点("YYYY-MM|DD")是具体日期; 年/月节点不带日期
        day = "-".join(key.split("|", 1)) if key and "|" in key else None
        open_day_card_dialog(self.lib, self.win, date=day, parent=self)
