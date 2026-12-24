# -*- coding: utf-8 -*-
"""云端同步任务(2026-12-19): 「同步到云端」的任务纳管——替换旧的
模态 QProgressDialog + 裸 threading.Thread + 收尾 QMessageBox 方案
(RC1 用户反馈: 模态框阻断整个主窗口、pd.cancel() 只是隐藏不发
canceled() 信号导致取消要等建站结束、裸线程不进退出编排)。

· 同一时间只有一个任务(重复触发 = 把现有进度小窗提到前面, C8);
· 后台线程跑 build_site + deploy_folder(接口契约见两模块 docstring),
  进度/结束一律走 Qt 信号回界面线程, 后台线程绝不碰控件;
· request_cancel() 设取消事件, 后台在下一个安全边界停止(建站在
  循环边界、上传沿用 deploy_folder 的 cancel_check 语义), 取消不留
  半成品(build_site 自建自清临时目录、目标目录不变);
· 线程 finally 里 close_thread_conn()(库连接是线程本地的, 见
  app/db.py)+清理临时目录;
· 成功/失败/取消都用非模态 NotifyPopup 收尾, 不再弹模态 QMessageBox;
· isRunning() 按 AppController._is_running_obj 的约定提供, 退出编排
  (controller._collect_shutdown_items, key=cloud_sync)据此纳入。
"""
from __future__ import annotations

import shutil
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices

from ..i18n import t
from .notify_popup import NotifyPopup
from .sync_ui import SyncProgressWindow, SyncResultWindow

# 统一进度刻度(0-100): 各阶段的百分比区间, 段内按 done/total 线性映射
_STAGE_RANGES = {
    "collect": (0, 10), "images": (10, 55), "render": (55, 60),
    "hash": (60, 65), "missing": (65, 68), "upload": (68, 93),
    "final": (93, 95), "deploy": (95, 100),
}
# deploy_folder 的 hash/upload/final 等阶段自带双语 detail 文字, 直接用;
# build_site 的三个阶段文字在 _stage_label 里给。

_current: "SyncTask | None" = None

# 首次部署/地址变更后最多自动重建重部署的次数（有限，防循环）。
# 典型场景：部署接口返回自定义域名 alias（首次构建前只知道 pages.dev
# 子域）→ 用接口确认的正式网址重建一次并重新部署，让站内 canonical/
# OG/sitemap/robots 与最终网址同源。
MAX_REDEPLOYS = 1


def current_task() -> "SyncTask | None":
    """模块级访问: 当前同步任务(没有/已结束 = None)。

    退出编排(controller._collect_shutdown_items)经此取任务对象。"""
    return _current


def _stage_label(stage: str, done: int, total: int) -> str:
    if stage == "collect":
        return t("正在收集照片…", "Collecting photos…")
    if stage == "images":
        return t("正在生成站点图片", "Generating site images") \
            + f" {max(int(done), 0)}/{max(int(total), 0)}"
    if stage == "render":
        return t("正在生成页面…", "Rendering pages…")
    if stage == "missing":
        return t("正在查询云端已有内容…", "Querying existing assets…")
    if stage == "upload":
        return t("正在上传…", "Uploading…")
    if stage == "hash":
        return t("正在核对文件…", "Hashing files…")
    if stage == "final":
        return t("正在创建部署…", "Creating deployment…")
    if stage == "deploy":
        return t("正在收尾…", "Finishing…")
    return t("正在同步…", "Syncing…")


def _norm_url(u) -> str:
    return str(u or "").strip().rstrip("/")


def _confirmed_url(out: dict) -> str:
    """部署结果里接口确认的真实网址（aliases/subdomain/deployment_url）；
    项目名硬拼的 fallback 或缺失一律返回空（未确认）。"""
    from ..core import site_sync
    u = _norm_url((out or {}).get("project_url"))
    src = str((out or {}).get("url_source") or "")
    if site_sync.is_confirmed_url_source(src) and site_sync._is_valid_http_url(u):
        return u
    return ""


def run_sync_pipeline(lib, cfg: dict, *, build_progress=None,
                      deploy_progress=None, cancel_check=None,
                      force: bool = False):
    """一次「同步到云端」的完整流程（后台线程与联调脚本共用）：
    1) 先准备项目（不存在则创建；重名自动加随机后缀）并取项目信息和
       初始正式网址（项目 subdomain）；已有自定义网站地址则保留它；
    2) 用该网址作为构建期覆盖（不写库）建站 → 部署；force=True 时
       透传给 deploy_folder 做强制全量重传（跳过 check-missing）；
    3) 若部署接口确认的最终网址（如自定义域名 alias）与构建所用网址
       不同，则用确认后的网址重建并重新部署（最多 MAX_REDEPLOYS 次）；
    4) 成功后把接口真实网址回写 site_url（自定义域名保留）；fallback/
       未确认不写。返回 (build_res, deploy_out)。
    取消语义同 build_site/deploy_folder：cancel_check 返回 True 抛
    SiteBuildCancelled / SyncCancelled。"""
    from ..core import site_sync
    from ..core import static_site as _static_site
    build_site = _static_site.build_site
    acc = cfg["account"]
    token = cfg["token"]
    requested = cfg["project"]
    # 1) 项目准备：首次部署也要先知道项目子域，避免先按占位地址/旧地址
    #    生成 canonical/OG/sitemap/robots 再部署。
    project, proj_info = site_sync.prepare_project(acc, token, requested)
    if project != requested:
        # 项目名被占用已加随机后缀创建：写回设置，下次复用同一项目
        try:
            site_sync.save_project(lib, project)
        except Exception:       # noqa: BLE001 — 写库失败不影响本次同步
            pass
    existing = _norm_url(lib.get_setting("site_url", ""))
    existing_custom = ""
    if (existing and site_sync._is_valid_http_url(existing)
            and not site_sync._is_pages_dev_url(existing)):
        existing_custom = existing
    build_url = ""
    if existing_custom:
        build_url = existing_custom
    else:
        pre_url, pre_src = site_sync.project_site_url(proj_info, project)
        if site_sync.is_confirmed_url_source(pre_src):
            build_url = _norm_url(pre_url)
        elif existing and site_sync._is_valid_http_url(existing):
            build_url = existing
    tmp = Path(tempfile.mkdtemp(prefix="birdtrace-sync-"))
    try:
        res = out = None
        deploys = 0
        while True:
            if build_url:
                res = build_site(lib, tmp, progress=build_progress,
                                 cancel_check=cancel_check,
                                 site_url=build_url)
            else:
                res = build_site(lib, tmp, progress=build_progress,
                                 cancel_check=cancel_check)
            out = site_sync.deploy_folder(
                acc, token, project, tmp, progress=deploy_progress,
                cancel_check=cancel_check, state_dir=lib.root,
                force=force)
            deploys += 1
            confirmed = _confirmed_url(out)
            target = existing_custom or confirmed
            if (not target or target == _norm_url(build_url)
                    or deploys > MAX_REDEPLOYS):
                break
            # 接口确认的正式网址（如自定义域名 alias）与本次构建地址不一致：
            # 用确认后的网址重建站点并重新部署，保证站内 SEO 元数据同源。
            build_url = target
        out["build_site_url"] = _norm_url(build_url)
        out["deploy_count"] = deploys
        out.setdefault("project", project)
        out.setdefault("requested_project", requested)
        # 4) 最终部署成功后回写「网站地址」（接口真实网址才写；自定义
        #    域名保留；fallback/失败不写）。写库失败只记状态不影响部署。
        try:
            out["site_url_result"] = site_sync.save_deployed_site_url(lib, out)
        except Exception as exc:    # noqa: BLE001
            out["site_url_result"] = f"error: {exc}"
        return res, out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class SyncTask(QObject):
    """一次「同步到云端」= 建站(build_site) + 部署(deploy_folder)。"""

    # 后台线程 → 界面线程: 全走 Qt 信号(QObject 在界面线程创建, 跨线程
    # 发射自动排队), 进度(0-100, 阶段说明) / 结束(kind: ok|cancel|error)
    progress = Signal(int, str)
    finished = Signal(str, str, str)

    def __init__(self, lib, win, page, force: bool = False):
        super().__init__(win)        # 挂在主窗口下: 随界面线程收发信号
        self.lib = lib
        self.win = win
        self.page = page
        self._force = bool(force)    # True = 强制全量重传（跳过 check-missing）
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._pct = 0                # 已发过的最大百分比(保证单调不减)
        # 进度小窗挂主窗口为属主(不拦 quitOnLastWindowClosed, 验收补)
        self._win = SyncProgressWindow(win)
        try:
            win._sync_progress_win = self._win   # 供主窗口放行关闭时收窗
        except RuntimeError:
            pass
        self._win.cancel_requested.connect(self.request_cancel)
        self._win.background_requested.connect(self._go_background)
        self._bar = getattr(win, "sync_status", None)   # 侧栏状态条(可能有)
        if self._bar is not None:
            self._bar.request_show.connect(self._show_window)
            self.progress.connect(self._bar.set_progress)
        self.progress.connect(self._win.set_progress)
        self.finished.connect(self._on_finished)

    # ---------- 启动/单例 ----------
    @classmethod
    def start(cls, lib, win, page, *, force: bool = False) -> "SyncTask":
        """触发同步入口(actions._sync_site_cloud 调用)。

        force=True 时强制全量重传（跳过 check-missing 查重）。
        已有任务在跑: 不新建, 把进度小窗提到前面(C8)并原样返回。"""
        cur = current_task()
        if cur is not None and cur.is_alive():
            cur._show_window()
            return cur
        task = cls(lib, win, page, force=force)
        global _current
        _current = task
        task._begin()
        return task

    def _begin(self):
        from ..core import site_sync   # 函数名在 actions 里就这么取, 便于替换
        self._cfg = site_sync.read_config(self.lib)   # 界面线程读配置
        self._win.bring_to_front()
        self._thread = threading.Thread(
            target=self._run, name="birdtrace-cloud-sync", daemon=True)
        self._thread.start()

    # ---------- 探测(退出编排用) ----------
    def is_alive(self) -> bool:
        th = self._thread
        return bool(th is not None and th.is_alive())

    def isRunning(self) -> bool:
        # AppController._is_running_obj 约定: 优先认 isRunning()
        return self.is_alive()

    # ---------- 取消(C3) ----------
    def request_cancel(self):
        """设取消事件; 后台在下一个安全边界停止(不中断当前步, 不留半成品)。"""
        self._cancel.set()
        try:
            self._win.set_cancelling()
        except RuntimeError:
            pass

    # ---------- 后台运行/找回小窗(C5) ----------
    def _go_background(self):
        win = self.win
        try:
            show = getattr(win, "show_sync_status", None)
            if callable(show):
                show(self)
        except RuntimeError:
            pass

    def _show_window(self):
        try:
            self._win.bring_to_front()
        except RuntimeError:
            pass

    # ---------- 进度换算(后台线程里调用, 只发信号不碰控件) ----------
    def _emit_stage(self, stage: str, done: int, total: int, detail: str = ""):
        lo, hi = _STAGE_RANGES.get(stage, (0, 0))
        if total and total > 0:
            done = min(max(int(done), 0), int(total))
            pct = lo + (hi - lo) * done / total
        else:
            pct = hi
        pct = int(pct)
        if pct < self._pct:
            pct = self._pct
        self._pct = pct
        self.progress.emit(pct, detail or _stage_label(stage, done, total))

    # ---------- 后台线程主体(C2) ----------
    def _run(self):
        from ..core import site_sync
        from ..core import static_site as _static_site
        # 对方模块并行实现中: 名字齐了认 SiteBuildCancelled, 没齐退回
        # SyncCancelled(语义相同 = 用户取消, 无副作用)
        site_cancelled = getattr(_static_site, "SiteBuildCancelled",
                                 site_sync.SyncCancelled)
        try:
            def build_cb(done, total, stage):
                self._emit_stage(stage, done, total)

            def deploy_cb(stage, done, total, detail=""):
                self._emit_stage(stage, done, total, detail)

            res, out = run_sync_pipeline(
                self.lib, self._cfg, build_progress=build_cb,
                deploy_progress=deploy_cb,
                cancel_check=self._cancel.is_set, force=self._force)
            self._emit_stage("deploy", 1, 1)
            # 详细汇总(2026-12-19 验收补): 正式网址/本次部署/因待定·拒绝·
            # 低星未上站张数/低置信提示不能丢——延迟导入防循环
            # (actions→sync_task 是惰性导入, 此处 actions 必已加载)
            from .timeline.actions import site_sync_done_text
            body = (f"{t('已同步到云端', 'Synced to cloud')}\n\n"
                    + site_sync_done_text(res, out))
            self.finished.emit("ok", body,
                               out.get("project_url") or out.get("url") or "")
        except (site_cancelled, site_sync.SyncCancelled) as e:
            # 验收补(2026-12-19): 轮询期间取消带说明文字(如「已停止等待:
            # 部署已提交到云端…」), 非空就照实展示; 空才回落「同步已取消」
            msg = (str(e) or "").strip()
            self.finished.emit("cancel",
                               msg or t("同步已取消", "Sync cancelled"), "")
        except Exception as e:       # SyncError 与意外错误同样呈现(含原因)
            self.finished.emit("error", str(e), "")
        finally:
            # 库连接是线程本地的(db.py), 线程收尾自己关; 幂等
            self.lib.close_thread_conn()

    # ---------- 结束(界面线程) ----------
    def _on_finished(self, kind: str, body: str, url: str):
        global _current
        if current_task() is self:
            _current = None
        win = self.win
        try:
            self._win.deleteLater()
        except RuntimeError:
            pass
        try:
            hide = getattr(win, "hide_sync_status", None)
            if callable(hide):
                hide(self)   # 报上身份: 旧任务的收尾不许藏新任务的状态条
        except RuntimeError:
            pass
        if kind == "ok":
            def open_site():
                QDesktopServices.openUrl(QUrl(url))
            # 气泡只放短句; 详细汇总在非模态结果窗里(装得下、不自动消失)
            NotifyPopup.show(win, body.split("\n", 1)[0],
                             t("打开网页", "Open site"), open_site)
            self._show_result(win, body, url)
        elif kind == "cancel":
            NotifyPopup.show(win, body or t("同步已取消", "Sync cancelled"))
        else:
            NotifyPopup.show(win, f"{t('同步失败', 'Sync failed')}\n{body}")
        self.deleteLater()

    def _show_result(self, win, body: str, url: str):
        """成功详细汇总窗(非模态): 上一次的还开着就先关, 只留最新一份。"""
        try:
            old = getattr(win, "_sync_result_win", None)
            if old is not None:
                old.close()
        except RuntimeError:
            pass
        try:
            rw = SyncResultWindow(body, url, parent=win)   # 有属主(验收补)
            win._sync_result_win = rw
            rw.place_over(win)
            rw.show()
            rw.settle_height()   # 布局落定后按真实换行宽补足高度(不裁正文)
            rw.raise_()
            rw.activateWindow()
        except RuntimeError:
            pass
