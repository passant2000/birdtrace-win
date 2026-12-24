# -*- coding: utf-8 -*-
"""时间线动作(c8): 批量分享卡/导出向导/查重/记录中心/静态站/「工具▾」菜单。"""
from __future__ import annotations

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


def _url_source_note(source) -> str:
    """url_source 的人话来源（未确认/兜底不当作正式网址）。"""
    src = str(source or "")
    if src == "aliases":
        return t("接口返回的部署别名", "deployment alias returned by the API")
    if src == "subdomain":
        return t("接口返回的项目子域", "project subdomain returned by the API")
    if src == "deployment_url":
        return t("接口返回的部署地址", "deployment URL returned by the API")
    if src == "fallback":
        return t("项目名拼接的兜底地址，未经接口确认",
                 "fallback built from the project name, not confirmed by the API")
    return t("来源未知，未经接口确认", "unknown source, not confirmed by the API")


def _site_url_result_note(out: dict) -> str:
    """site_url_result 的人话回写状态（成功/保留/未写/失败分开）。"""
    result = str((out or {}).get("site_url_result") or "")
    if result == "updated":
        return t("成功（已写入「网站地址」设置）",
                 "succeeded (saved to Site URL settings)")
    if result == "unchanged":
        return t("无需修改（「网站地址」已是该网址）",
                 "no change needed (Site URL already matches)")
    if result == "preserved_custom_domain":
        return t("保留已设置的自定义网站地址，未覆盖",
                 "kept the existing custom Site URL (not overwritten)")
    if result == "skipped_no_real_url":
        return t("未写入（未取得接口确认的真实网址）",
                 "not written (no API-confirmed URL)")
    if result == "no_lib" or not result:
        return t("未执行（未提供设置库）", "not performed (no settings store)")
    if result.startswith("error:"):
        return t(f"失败：{result[6:].strip()}",
                 f"failed: {result[6:].strip()}")
    return result


def site_sync_done_text(res: dict, out: dict) -> str:
    """同步完成弹窗正文(纯函数, 便于单测)。
    TL10(2026-12-13): 低置信鸟种数之后补上 WP-M build_site 的三个排除数
    (因待定/拒绝/1~2星未上站的照片张数, 为0的项不显示)。
    WP-WEB(2026-12-13): 正式网址/本次部署两行之后、低置信句之前加固定
    提示——站内含生涯清单页, 手机「添加到主屏幕」后已打开的页面可离线看。
    2026-12-20 RC2: 不再忽略 url_source / site_url_result：只有接口真实
    来源(aliases/subdomain/deployment_url)才显示「正式网址（已确认）」；
    fallback/缺失明确标「未确认」，且分开列出部署成功、正式网址确认、
    「网站地址」数据库回写三种状态。"""
    out = out or {}
    res = res or {}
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

    project_url = str(out.get("project_url") or "").strip()
    dep_url = str(out.get("url") or "").strip() or project_url
    source = str(out.get("url_source") or "")
    from ...core.site_sync import is_confirmed_url_source
    confirmed = (is_confirmed_url_source(source)
                 and bool(project_url)
                 and project_url.lower().startswith(("http://", "https://")))
    source_note = _url_source_note(source)
    writeback_note = _site_url_result_note(out)

    if confirmed:
        url_block_zh = (f"正式网址：{project_url}（已确认：{source_note}）\n"  # i18n:ok
                        f"本次部署：{dep_url or '—'}")  # i18n:ok
        url_block_en = (f"Site URL: {project_url} (confirmed: {source_note})\n"
                        f"This deployment: {dep_url or '—'}")
    else:
        ref = project_url or "—"
        url_block_zh = (f"正式网址：未确认（{source_note}；接口未返回可确认的"  # i18n:ok
                        f"正式网址）\n参考地址：{ref}\n"  # i18n:ok
                        f"本次部署：{dep_url or '—'}")  # i18n:ok
        url_block_en = (f"Site URL: unconfirmed ({source_note}; the API did "
                        f"not return a confirmable URL)\nReference URL: {ref}\n"
                        f"This deployment: {dep_url or '—'}")

    return t(
        f"已部署 {res.get('species', 0)} 个鸟种 / "
        f"{res.get('thumb', 0)} 张图。\n"
        "部署结果：成功\n\n" + url_block_zh +  # i18n:ok
        f"\n网站地址回写：{writeback_note}"  # i18n:ok
        + cleanup_note + tip + exc_note + extra,
        f"Deployed {res.get('species', 0)} species / "
        f"{res.get('thumb', 0)} images.\n"
        "Deployment: succeeded\n\n" + url_block_en +
        f"\nSite URL writeback: {writeback_note}"
        + cleanup_note + tip + exc_note + extra)


class ActionsMixin:
    """ActionsMixin(c8自timeline_page纯搬家, 方法体零改动)。"""  # i18n:ok

    def _batch_share(self):
        """批量分享卡导出(0.8-⑥): 日期范围+可选鸟种 → 每鸟种一张最美。  # i18n:ok
        0.8.6: 默认日期=时间线当前选中节点(年/月/日), 没点过=今天。"""  # i18n:ok
        from ..batch_share_dialog import BatchShareDialog
        BatchShareDialog(self.lib, self.win,
                         preset=self._sel_date_range()).exec()

    def _export_wizard(self):
        """导出向导(0.8-④): 复制到新位置 / 原地重命名。"""  # i18n:ok
        from ..export_dialog import ExportDialog
        ExportDialog(self.lib, self.win).exec()

    def _dups_scope_dates(self):
        """P1-9: 时间线当前范围 → (date_from, date_to), 都 None=全库。

        只复用现有两项能力(不新增日期范围控件/筛选能力):
        · 时间树点选年/月/日节点(_chips_key) → 该节点起止日期;
        · 有生效筛选/鸟种胶囊 → 当前可见照片(_visible_ids)的最早~最晚拍摄日;
        · 两者都有取交集; 没有节点也没有筛选 → 全库 (None, None)。"""
        node = None
        fn = getattr(self, "_sel_date_range", None)
        if callable(fn):
            try:
                node = fn()
            except Exception:
                node = None
        vis = None
        sp = getattr(self, "_tl_sp", None)
        af = getattr(self, "_active_filters", None)
        try:
            filtered = bool(sp) or bool(af() if callable(af) else False)
        except Exception:
            filtered = bool(sp)
        if filtered:
            ids = getattr(self, "_visible_ids", None) or set()
            iso = getattr(self, "_iso_dates", None) or {}
            dates = [d for pid, d in iso.items() if pid in ids and d]
            if dates:
                vis = (min(dates), max(dates))
        ranges = [r for r in (node, vis) if r and r[0] and r[1]]
        if not ranges:
            return None, None
        d1 = max(r[0] for r in ranges)
        d2 = min(r[1] for r in ranges)
        if d1 > d2:                 # 异常态(两范围无交集): 以可见集为准
            d1, d2 = (vis or node)
        return d1, d2

    def _open_dups(self):
        """查重取舍(WP-DUPCULL, 2026-12-15 重做): 画面相近的照片一组一组  # i18n:ok
        并排比较并快速取舍——标「不要」= 选片里的拒绝(立即写库可撤销,  # i18n:ok
        原始文件绝不动); 关闭后整页强刷。  # i18n:ok
        P1-9(阶段3): 继承时间线当前范围(树节点日期 / 生效筛选的可见集日期),  # i18n:ok
        传给查重窗口; 窗口已开时由 open_dup_dialog 更新其范围并重扫。"""  # i18n:ok
        from ..dup_dialog import open_dup_dialog

        def _after(r=0):
            try:
                if r:
                    self.refresh(force=True)
            except RuntimeError:
                pass
        date_from, date_to = self._dups_scope_dates()
        open_dup_dialog(self.lib, self.win, owner=self.win, on_closed=_after,
                        date_from=date_from, date_to=date_to,
                        range_source="timeline")

    def _auto_cull_scope_ids(self) -> list[int]:
        """P2-16: 自动预选范围=当前选区(有则优先)或当前可见照片(显示顺序)。"""
        order = list(getattr(self, "_visible_order", [])
                     or getattr(self, "_order_ids", []) or [])
        sel = set(getattr(self, "_selected", set()) or set())
        if sel:
            ids = [pid for pid in order if pid in sel]
            ids += sorted(sel - set(ids))
            fn = getattr(self, "_existing_ids", None)
            if callable(fn):
                ids = fn(ids)
            return ids
        return list(order)

    def _open_auto_cull(self):
        """P2-16: 工具菜单「自动预选…」入口(过片窗口内原入口保留)。

        以当前选区(优先)或当前可见照片为范围打开 AutoCullDialog; 应用后
        强制刷新时间线并广播 library_changed(选片状态变化)。"""
        ids = self._auto_cull_scope_ids()
        if not ids:
            QMessageBox.information(
                self, t("自动预选", "Auto preselect"),
                t("当前没有可见照片——先在时间线筛选出要自动预选的范围。",
                  "No visible photos — filter the timeline to the range you "
                  "want to auto-preselect."))
            return
        from ..auto_cull_dialog import AutoCullDialog
        dlg = AutoCullDialog(self.lib, self.win, ids, self)
        if not dlg.exec():
            return
        try:
            self.refresh(force=True)
        except RuntimeError:
            pass
        if self.win is not None and hasattr(self.win, "library_changed"):
            try:
                self.win.library_changed.emit()
            except Exception:
                pass
        plan = getattr(dlg, "plan", None) or {}
        ap = plan.get("applied") or {}
        if ap:
            parts = []
            if ap.get("keep"):
                parts.append(t(f"保留 {ap['keep']}",
                               f"keep {ap['keep']}"))
            if ap.get("pending"):
                parts.append(t(f"待定 {ap['pending']}",
                               f"pending {ap['pending']}"))
            if ap.get("reject"):
                parts.append(t(f"拒绝 {ap['reject']}",
                               f"reject {ap['reject']}"))
            summary = t(" · ", " · ").join(parts)
            prot = plan.get("protected_note") or ""
            tail = (f" · {prot}") if prot else ""
            txt = t(
                f"自动预选已应用：{summary}（可 Ctrl+Z 撤销）{tail}",
                f"Auto preselect applied: {summary} (Ctrl+Z to undo){tail}")
            try:
                from ..notify_popup import NotifyPopup
                NotifyPopup.show(self.win, txt, ms=5000)
            except Exception:
                pass

    def _open_birdreport(self):
        """观鸟记录中心导出(1.0冲刺④): CSV上报行+最美照归集。"""  # i18n:ok
        from ..birdreport_dialog import BirdReportDialog
        BirdReportDialog(self.lib, self.win).exec()

    def _open_site(self):
        """静态图库站(1.0冲刺⑩): 一键生成纯静态站。"""  # i18n:ok
        from PySide6.QtWidgets import QFileDialog, QProgressDialog
        # WP-P: 起始=上次站点输出目录, 没有才落图片目录  # i18n:ok
        dest = QFileDialog.getExistingDirectory(
            self, t("选择站点输出文件夹（建议空目录）",  # i18n:ok
                    "Choose output folder (empty recommended)"),
            str(prefs.last_dir(self.lib, "static_site",
                               Path.home() / "Pictures")))
        if not dest:
            return
        prefs.set_last_dir(self.lib, "static_site", dest)
        from ...core.static_site import build_site
        pd = QProgressDialog(t("正在生成站点…", "Building site…"),  # i18n:ok
                             t("取消", "Cancel"), 0, 0, self)  # i18n:ok
        pd.setWindowModality(Qt.WindowModal)
        pd.setMinimumDuration(300)
        try:
            res = build_site(self.lib, Path(dest))
        except Exception as e:
            pd.cancel()
            QMessageBox.warning(self, t("生成失败", "Build failed"), str(e))  # i18n:ok
            return
        pd.cancel()
        # TL10(2026-12-13): 完成提示补上因待定/拒绝/低星未上站的张数(0不显示)  # i18n:ok
        lines = []
        for key, zh_t, en_t in (
                ("excluded_pending", "因标记为待定未上站 {n} 张",  # i18n:ok
                 "{n} photo(s) not published: marked pending"),
                ("excluded_reject", "因标记为拒绝未上站 {n} 张",  # i18n:ok
                 "{n} photo(s) not published: marked reject"),
                ("excluded_low_star", "因星级只有 1~2 星未上站 {n} 张",  # i18n:ok
                 "{n} photo(s) not published: rating only 1~2 stars")):
            n = res.get(key) or 0
            if n:
                lines.append(t(zh_t.format(n=n), en_t.format(n=n)))
        excl_note = ("\n\n" + "\n".join(lines)) if lines else ""
        QMessageBox.information(
            self, t("静态站已生成", "Site built"),  # i18n:ok
            t(f"已生成 {res['species']} 个鸟种 / {res['thumb']} 张缩略图 到\n"  # i18n:ok
              f"{res['dest']}\n\n把该文件夹拖到 Cloudflare Pages（免费）"  # i18n:ok
              "即可上线；index.html 双击本地也能看。",  # i18n:ok
              f"Built {res['species']} species / {res['thumb']} thumbs at\n"
              f"{res['dest']}\n\nDrag the folder to Cloudflare Pages to "
              "publish; index.html also opens locally.") + excl_note)

    def _sync_site_cloud(self, force: bool = False):
        """同步到云端(2026-12-01): 静态站直传 Cloudflare Pages,  # i18n:ok
        wrangler同款直传+增量(check-missing只补缺)。  # i18n:ok
        force=True = 强制全量重传: 跳过 check-missing, 所有文件重传一遍  # i18n:ok
        (修复云端漏图/404; 由独立菜单入口触发, 默认仍走增量)。  # i18n:ok
        2026-12-19(RC1 反馈): 模态进度框改为非模态独立进度小窗+侧栏  # i18n:ok
        状态条(app/ui/sync_ui.py), 任务纳管/取消/退出编排见  # i18n:ok
        app/ui/sync_task.py——同步期间主窗口照常可用; 确认对话框保持  # i18n:ok
        原样, 结果一律走非模态通知(不再弹模态 QMessageBox)。"""  # i18n:ok
        from ...core import site_sync
        cfg = site_sync.read_config(self.lib)
        if not cfg["account"] or not cfg["token"]:
            QMessageBox.information(
                self, t("先配置同步", "Set up sync first"),  # i18n:ok
                t("请先到 设置 → 同步到云端（静态站）填写 Account ID 与 "  # i18n:ok
                  "API Token。",
                  "Fill in the Account ID and API token under Settings → "
                  "Cloud sync (static site) first."))
            return
        if force:
            if QMessageBox.question(
                    self,
                    t("同步到云端（强制全量重传）",
                      "Sync to cloud (force full re-upload)"),
                    t(f"重建静态站并把所有文件强制全量重传到 "  # i18n:ok
                      f"https://{cfg['project']}.pages.dev ？\n"  # i18n:ok
                      "将跳过「云端已有」判断，逐个重传全部文件（耗时更长、"
                      "消耗流量更多），用于修复云端漏图/404。",
                      f"Rebuild the site and force a full re-upload of every "
                      f"file to https://{cfg['project']}.pages.dev?\n"
                      "The existing-asset check is skipped and every file is "
                      "uploaded again (slower, more data) — use this to "
                      "repair missing images or 404s."),
                    QMessageBox.Yes | QMessageBox.No,
                    defaultButton=QMessageBox.No) != QMessageBox.Yes:
                return
        elif QMessageBox.question(
                self, t("同步到云端", "Sync to cloud"),  # i18n:ok
                t(f"重建静态站并部署到 https://{cfg['project']}.pages.dev ？\n"  # i18n:ok
                  "增量上传：云端已有内容自动跳过；首次部署自动创建项目。",  # i18n:ok
                  f"Rebuild the site and deploy to "
                  f"https://{cfg['project']}.pages.dev?\n"
                  "Incremental: existing assets are skipped; the project is "
                  "created automatically on first deploy."),
                QMessageBox.Yes | QMessageBox.No,
                defaultButton=QMessageBox.No) != QMessageBox.Yes:
            return
        from ..sync_task import SyncTask
        SyncTask.start(self.lib, self.win, self, force=force)

    def _sync_site_cloud_force(self):
        """菜单「同步到云端（强制全量重传）…」入口：跳过云端查重全量重传。"""
        self._sync_site_cloud(force=True)

    def _read_file_ratings(self):
        """从照片文件读取星级(2026-12-13): 把其他软件(支持 XMP/EXIF 分级的软件/资源管理器等)  # i18n:ok
        写进照片文件的星级带入鸟迹——给已导入但还没评星的照片补星。  # i18n:ok
        只填还没有评星的照片, 已评过星的不改动; 只读文件, 绝不写回。  # i18n:ok
        照 _sync_site_cloud 范式: 后台线程只逐张 read_rating(不碰数据库),  # i18n:ok
        扫完回界面线程确认+一次性写库。"""  # i18n:ok
        from ...core.importer import (apply_file_ratings,
                                      collect_file_ratings,
                                      file_rating_candidates)
        if getattr(self, "_file_rating_busy", False):
            QMessageBox.information(
                self, t("正在读取", "Scan in progress"),  # i18n:ok
                t("上一次读取还在后台进行，请等它结束。",  # i18n:ok
                  "The previous scan is still running; please wait."))
            return
        from PySide6.QtCore import QObject
        from PySide6.QtCore import Signal as QSignal
        from PySide6.QtWidgets import QProgressDialog

        candidates = file_rating_candidates(self.lib)   # 界面线程查库  # i18n:ok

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
        pd = QProgressDialog(t("正在读取照片文件里的星级…",  # i18n:ok
                               "Reading star ratings from files…"),
                             t("取消", "Cancel"), 0, max(len(candidates), 1),  # i18n:ok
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
                    self, t("从照片文件读取星级", "Read star ratings from files"),  # i18n:ok
                    t("没有发现文件里带星级且尚未评星的照片",  # i18n:ok
                      "No unrated photos with star ratings in their files "
                      "were found"))
                return
            if QMessageBox.question(
                    self, t("从照片文件读取星级", "Read star ratings from files"),  # i18n:ok
                    t(f"库里有 {len(candidates)} 张尚未评星的照片，其中 {m} 张的"  # i18n:ok
                      f"文件里带有星级。带入这 {m} 张？（在鸟迹里已评过星的"  # i18n:ok
                      "照片不会改动）",  # i18n:ok
                      f"{len(candidates)} photos in the library have no star "
                      f"rating yet, and {m} of them carry a rating inside "
                      f"their file. Apply these {m}? (Photos already rated "
                      "in BirdTrace are not touched)"),
                    QMessageBox.Yes | QMessageBox.No,
                    defaultButton=QMessageBox.No) != QMessageBox.Yes:
                return
            n = apply_file_ratings(self.lib, found)   # 界面线程一次性写库  # i18n:ok
            self.lib._mark_dirty_tx(photo_ids=[pid for pid, _s in found])
            self.lib.conn.commit()
            self.refresh(force=True)
            if hasattr(self.win, "library_changed"):
                self.win.library_changed.emit()
            QMessageBox.information(
                self, t("从照片文件读取星级", "Read star ratings from files"),  # i18n:ok
                t(f"已带入 {n} 张星级",  # i18n:ok
                  f"Applied star ratings to {n} photos"))

        w.progress.connect(on_prog)
        w.finished.connect(on_fin)
        pd.canceled.connect(w.cancel)
        threading.Thread(target=w.run, daemon=True).start()

    # ---------- 标签/作品集(1.0冲刺⑭⑮) ----------  # i18n:ok

    def _build_tools_button(self):
        """「工具」菜单按钮(UI重设计c8): 低频工具降级收纳——导出/查重/  # i18n:ok
        记录中心/静态站收进菜单, 头部只留高频(选择/批量分享/连拍折叠/档位)。  # i18n:ok
        右侧箭头由全局QSS(QToolButton#ToolsBtn + ::menu-indicator)用主题色  # i18n:ok
        自绘——旧版文字里带「▾」且 QToolButton 没有任何全局样式, 深色主题下  # i18n:ok
        是白底原生外观。  # i18n:ok
        WP-P(2026-12-13): 菜单按用途分三组(导出/发布/整理), 组间加分隔,  # i18n:ok
        组名用 QMenu.addSection; 各项的槽与提示文字不变。"""  # i18n:ok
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
        a_force = m.addAction(t("同步到云端（强制全量重传）…",
                                "Sync to cloud (force full re-upload)…"))
        a_force.setToolTip(t(
            "跳过「云端已有」判断，把所有文件重新上传一遍，用于修复云端"
            "漏图/404；耗时更长，通常请用普通「同步到云端…」",
            "Skip the existing-asset check and re-upload every file to fix "
            "missing images/404s on the site; slower — normally use "
            "\u201cSync to cloud\u2026\u201d"))
        m.addSection(t("整理", "Organize"))
        a_dup = m.addAction(t("查重取舍…", "Dedup && cull…"))
        a_dup.setToolTip(t(
            "把画面相近的照片一组一组并排比较并取舍；"
            "标「不要」=选片里的拒绝，文件不动",
            "Compare similar photos side by side, group by group, and cull "
            "them; marking \u201cdrop\u201d = Reject in culling, files are "
            "never touched"))
        # P2-16: 自动预选入口外露(以当前选区/可见照片为范围; 过片里原入口保留)
        a_auto = m.addAction(t("自动预选…", "Auto preselect…"))
        a_auto.setToolTip(t(
            "以当前选区（没有选区则当前可见照片）为范围自动预选："
            "只给建议，确认后才写入选片状态，不动星级，可 Ctrl+Z 撤销",
            "Auto-preselect the current selection (or visible photos if "
            "nothing is selected): suggestions only, applied after you "
            "confirm; stars are never changed, Ctrl+Z undoes the batch"))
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
        a_auto.triggered.connect(self._open_auto_cull)
        a_rep.triggered.connect(self._open_birdreport)
        a_site.triggered.connect(self._open_site)
        a_day.triggered.connect(self._open_day_card)
        a_sync.triggered.connect(lambda: self._sync_site_cloud())
        a_force.triggered.connect(self._sync_site_cloud_force)
        a_rate.triggered.connect(self._read_file_ratings)
        # B15: 窄窗口(最小窗口 860)下页头的「连拍折叠」「批量分享卡…」
        # 收进本菜单; 宽窗口也保留菜单项(状态与头部按钮同步)
        m.addSection(t("显示", "View"))
        burst_btn = getattr(self, "burst_btn", None)
        a_burst = m.addAction(t("连拍折叠", "Stack bursts"))
        a_burst.setCheckable(True)
        if burst_btn is not None:
            a_burst.setChecked(burst_btn.isChecked())
            a_burst.toggled.connect(burst_btn.setChecked)
            burst_btn.toggled.connect(a_burst.setChecked)
        a_bshare = m.addAction(t("批量分享卡…", "Batch share cards…"))
        a_bshare.triggered.connect(self._batch_share)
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
