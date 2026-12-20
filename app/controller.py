# -*- coding: utf-8 -*-
"""后台编排控制器(UI重设计c12): 自 MainWindow 纯搬家的后台任务编排——
识别 worker / 美学回填 / 连拍分组 / sidecar 定时写 / 状态文案。
红线: RecognizeWorker(core/worker.py) 一行未动, 纯编排搬家;
MainWindow 持本实例并以同签名方法/property 委托, 全部调用点零改动。
状态属性(worker/aes_worker/burst_worker/_imp_prog/_aes_prog/
_rec_last_summary/_rec_done_at/_skipped_pages)随迁到本类, MainWindow
经 property 只读转发。"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Qt, QTimer, Signal

from .i18n import t


# ============================================================ forced exit marker
def write_forced_exit_marker(root, workers, extra=None):
    """V12 §3.9: 写独立原子标记文件 <库>/.forced_exit.marker（不经 SQLite）。

    同目录独占临时文件 → write + fsync → os.replace 到正式名。
    返回 (ok: bool, error: str, path)。任何失败都不抛出、不删除原文件。
    """
    from .core import db_safety as S
    root = Path(root)
    path = S.lib_paths(root)["forced"]
    payload = {
        "version": 1,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "time": time.time(),
        "pid": os.getpid(),
        "workers": list(workers or []),
        "library": str(root),
    }
    if extra:
        payload.update(extra)
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    try:
        S.write_replace_atomic(path, data)
        return True, "", path
    except Exception as e:
        return False, str(e), path


def force_exit_with_marker(root, workers, *, exit_func=os._exit, extra=None):
    """强制退出兜底: 仅在标记写入成功后才调用 exit_func(1)，绝不 flush/关库。

    标记写失败返回 (False, error) 且不退出（保守策略，由调用方回到等待对话框）。
    """
    ok, err, _path = write_forced_exit_marker(root, workers, extra=extra)
    if not ok:
        return False, err
    exit_func(1)
    return True, ""


class _RootsScanThread(QThread):
    """常用目录自动扫描(WP-T T3): 后台线程对每个常用目录跑 scan_increment,
    只取「新照片」计数(绝不写库/移动文件), done带回新照片总数与首个
    有新照片的目录。lib.conn 是线程本地连接, 子线程自取, 互不干扰。"""
    done = Signal(int, str)   # 新照片总数, 首个发现新照片的目录
    partial = Signal(str, list)   # P1-14: 扫描不完整/目录错误报告

    def __init__(self, lib, roots, parent=None):
        super().__init__(parent)
        self.lib = lib
        self.roots = roots
        self._stop_event = threading.Event()

    def stop(self):
        """协作停止标志：当前目录扫描完/当前文件结束后不再继续。"""
        self._stop_event.set()

    def is_stop_requested(self) -> bool:
        return self._stop_event.is_set()

    def run(self):
        from .core.scan import scan_increment
        import inspect
        try:
            _params = inspect.signature(scan_increment).parameters
            _accepts_stop = ("should_stop" in _params or any(
                p.kind == p.VAR_KEYWORD for p in _params.values()))
        except Exception:
            _accepts_stop = True
        n = 0
        first_root = ""
        try:
            for r in self.roots:
                if self._stop_event.is_set():
                    break
                try:
                    if _accepts_stop:
                        res = scan_increment(
                            self.lib, r,
                            should_stop=self._stop_event.is_set)
                    else:
                        res = scan_increment(self.lib, r)
                    if res.get("cancelled"):
                        break
                    if res.get("partial") or not res.get("ok"):
                        errs = [str(res.get("error") or "scan error")]
                        for it in (res.get("errors") or [])[:3]:
                            if isinstance(it, dict):
                                errs.append("%s: %s" % (it.get("path"),
                                                       it.get("error")))
                        self.partial.emit(str(r), errs)
                    cnt = len(res.get("new") or [])
                except Exception as exc:
                    self.partial.emit(str(r), ["%s: %s" % (type(exc).__name__, exc)])
                    cnt = 0   # 单个目录出错不拖垮其余目录
                if cnt:
                    n += cnt
                    if not first_root:
                        first_root = r
                if self._stop_event.is_set():
                    break
            self.done.emit(n, first_root)
        finally:
            if threading.current_thread() is not threading.main_thread():
                try:
                    self.lib.conn.close()
                except Exception:
                    pass


class AppController(QObject):
    # 识别刚完成且库有变化: MainWindow.library_changed 原样透传
    # (信号本体仍在 MainWindow, controller 经 win.library_changed.emit 触发)
    # 一轮识别收尾且导入已结束(WP-T T4): 导入页据此弹导入小结
    recognition_finished = Signal()
    # 自动评星收尾(batch_id, 批次完整结果): 导入小结据此区分完整成功/
    # 部分成功/未完成/模型不可用/失败, 并在写回后再弹
    auto_rating_finished = Signal(int, object)
    # 历史建议星补算进度/收尾(模块一): 设置页进度条/取消/结果展示用
    auto_rating_backfill_progress = Signal(int, int)   # done, total
    auto_rating_backfill_finished = Signal(object)     # 补算结果 dict
    # V12 §3.9 统一退出流程
    shutdown_progress = Signal(str, list, float)  # 状态文案, 剩余项名称, 已等待秒
    shutdown_timeout = Signal(list, float)        # 超时: 剩余项名称, 已等待秒
    shutdown_finished = Signal()                  # 全部停止 + flush + 关闭完成

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.worker = None
        self.aes_worker = None
        self.burst_worker = None
        self.auto_rating_worker = None
        self._auto_rating_batch = None
        self._auto_rating_queue = []
        self._auto_rating_results = {}
        self.auto_rating_backfill_worker = None
        self._auto_rating_backfill_prog = (0, 0)
        self._auto_rating_backfill_last = None
        self._regroup_pending = False   # 识别刚完成: 新照片待分组
        self._regroup_unify = False     # 该次分组是否附带鸟种统一
        # V12 §3.9 退出统一停止状态机（可配置超时；默认单线程 5s / 总 15s）
        self.stop_wait_per_worker = 5.0
        self.stop_wait_total = 15.0
        self._shutting_down = False
        self._shutdown_completed = False
        # B2: 整窗重建独立状态（不得复用/永久设置 _shutting_down）
        self._rebuilding = False
        self._rebuild_prev_timers = {}
        self._shutdown_phase = "idle"      # idle | waiting | timeout | completed
        self._shutdown_items = []
        self._shutdown_stage_idx = 0
        self._shutdown_round_start = 0.0
        self._shutdown_stage_start = 0.0
        self._shutdown_last_text = ""
        self._shutdown_timer = QTimer(self)
        self._shutdown_timer.setInterval(50)
        self._shutdown_timer.timeout.connect(self._poll_shutdown)
        self.shutdown_trace = []          # 退出顺序/请求时刻（测试/诊断用）
        self.last_shutdown_report = {}
        # 标注随文件夹走(0.8-①): 标注变更→库标脏目录, 定时flush(识别进行中不动)
        self._sc_timer = QTimer(self)
        self._sc_timer.setInterval(3000)
        self._sc_timer.timeout.connect(self._flush_sidecars_tick)
        self._sc_timer.start()
        # ⑬视频后处理队列: 新入库视频补时长+首帧缩略图(GUI线程, Qt多媒体
        # 只能在主线程; 每拍处理1个不卡UI, 处理完自停)
        # 会话内防重复: 探测不到时长的视频 duration 保持 NULL, 取行条件
        # (duration IS NULL)会永远命中它→每1.2s无限重探测+重抽帧;
        # 记住本会话已处理过的 photo id, 取行时跳过(不改库结构)
        self._vid_done: set[int] = set()
        self._vid_retry: set[int] = set()          # BT-QUEUE-001 显式重试队列
        self._vid_thumb_failed: set[int] = set()    # 本会话首帧失败记录
        self._vid_timer = QTimer(self)
        self._vid_timer.setInterval(1200)
        self._vid_timer.timeout.connect(self._video_tick)
        self._vid_timer.start()
        # 常用目录自动扫描(WP-T T3): 启动10秒后安静扫一次, 之后每10分钟
        # 最多一次; 不弹模态框, 有新照片→导航角标+首页数字+导入页内嵌提示
        self._roots_thread = None
        self._roots_last = 0.0   # 上次实际扫描时间(10分钟内不重复)
        QTimer.singleShot(10000, self._auto_scan_roots)

    # ---------- ⑬视频后处理 ----------
    def _video_tick(self):
        """队列式补视频元数据: duration + 首帧缩略图(webp进缩略图缓存)。
        BT-QUEUE-001: duration 已成功但首帧失败/缺失的视频，由
        queue_video_thumb_retry() 显式重新入队；普通队列仍只取 duration NULL。"""
        if self._tasks_blocked():
            self._vid_timer.stop()
            return
        lib = self.win.lib
        row = None
        is_retry = False
        if self._vid_retry:
            q = ",".join("?" * len(self._vid_retry))
            row = lib.conn.execute(
                "SELECT p.id, p.path, p.file_hash h, p.duration FROM photos p "
                f"WHERE p.is_video=1 AND p.id IN ({q}) ORDER BY p.id LIMIT 1",
                sorted(self._vid_retry)).fetchone()
            if row is not None:
                is_retry = True
                self._vid_retry.discard(int(row["id"]))
            else:
                self._vid_retry.clear()
        if row is None:
            sql = ("SELECT p.id, p.path, p.file_hash h, p.duration FROM photos p "
                   "WHERE p.is_video=1 AND (p.duration IS NULL) ")
            args: list = []
            if self._vid_done:
                # 本会话已处理过的不再取(探测不到时长的否则被无限重处理);
                # 注意 NOT IN 必须拼在 WHERE 里、ORDER BY 之前
                sql += f"AND p.id NOT IN ({','.join('?' * len(self._vid_done))}) "
                args = sorted(self._vid_done)
            row = lib.conn.execute(sql + "ORDER BY p.id LIMIT 1",
                                   args).fetchone()
            if not row:
                self._vid_timer.stop()   # 队列空: 自停, 新导入时 refresh 唤醒
                return
            # 无论成败, 本会话不重处理这一条
            self._vid_done.add(int(row["id"]))
        from .core.video import probe_duration, extract_frame
        from .media import thumb_path
        dur = row["duration"]
        if dur is None:
            dur = probe_duration(row["path"], timeout_ms=8000)
            if dur:
                lib.conn.execute(
                    "UPDATE photos SET duration=? WHERE id=?",
                    (dur, row["id"]))
                lib.conn.commit()
        img = extract_frame(row["path"], at_ms=int((dur or 0.5) * 500),
                            timeout_ms=8000)
        if img is not None and not img.isNull():
            for size in (256, 512):
                tp = thumb_path(lib.root, row["h"], size)
                tp.parent.mkdir(parents=True, exist_ok=True)
                img.scaled(size, size, Qt.KeepAspectRatio,
                           Qt.SmoothTransformation).save(str(tp), "WEBP")
            self._vid_thumb_failed.discard(int(row["id"]))
        else:
            # BT-QUEUE-001: 首帧失败记录，可由显式入口重新入队重试
            self._vid_thumb_failed.add(int(row["id"]))
        self._update_status()

    def queue_video_thumb_retry(self, photo_ids=None) -> int:
        """BT-QUEUE-001: 把 duration 已成功但首帧缩略图缺失/失败过的视频
        重新加入队列；返回实际入队数量。可由设置页入口或调用方显式触发。"""
        if self._tasks_blocked():
            return 0
        lib = self.win.lib
        from .media import thumb_path
        if photo_ids is None:
            rows = lib.conn.execute(
                "SELECT id, file_hash FROM photos WHERE is_video=1 "
                "AND duration IS NOT NULL").fetchall()
        else:
            ids = [int(i) for i in photo_ids]
            if not ids:
                return 0
            q = ",".join("?" * len(ids))
            rows = lib.conn.execute(
                f"SELECT id, file_hash FROM photos WHERE is_video=1 "
                f"AND id IN ({q})", ids).fetchall()
        queued = []
        for r in rows:
            try:
                ok = all(thumb_path(lib.root, r["file_hash"], s).is_file()
                         for s in (256, 512))
            except OSError:
                ok = False
            if ok:
                self._vid_thumb_failed.discard(int(r["id"]))
                continue
            self._vid_done.discard(int(r["id"]))
            self._vid_retry.add(int(r["id"]))
            queued.append(int(r["id"]))
        if queued:
            self.wake_video_queue()
        return len(queued)

    def wake_video_queue(self):
        if self._tasks_blocked():
            return
        if not self._vid_timer.isActive():
            self._vid_timer.start()

    # ---------- 常用目录自动扫描(WP-T T3) ----------
    def _auto_scan_roots(self):
        """到点先排下一次(10分钟后, 同一次运行里10分钟内不重复扫描);
        没有导入/识别在跑且常用目录非空才真正扫。"""
        if self._tasks_blocked():
            if self._rebuilding:
                # 重建结束后继续自动扫描节拍，不永久丢失该 timer
                QTimer.singleShot(10000, self._auto_scan_roots)
            return
        QTimer.singleShot(600000, self._auto_scan_roots)
        if self._roots_thread is not None and self._roots_thread.isRunning():
            return
        if time.time() - self._roots_last < 600:
            return   # 10分钟内已扫过
        if self.worker and self.worker.isRunning():
            return
        imp = self.win.pages.get("import")
        if imp is not None and imp.import_thread is not None \
                and imp.import_thread.isRunning():
            return
        from .core.scan import scan_roots_get
        roots = scan_roots_get(self.win.lib)
        if not roots:
            return
        self._roots_last = time.time()
        self._roots_thread = _RootsScanThread(self.win.lib, roots, parent=self)
        self._roots_thread.done.connect(self._roots_scan_done)
        self._roots_thread.partial.connect(self._roots_scan_partial)
        self._roots_thread.start()

    def _roots_scan_done(self, n: int, root: str):
        self._roots_thread = None
        if self._tasks_blocked():
            return
        if n > 0:
            self.set_new_in_roots(n, root)

    def _roots_scan_partial(self, root: str, errs: list):
        """P1-14: 自动扫描部分失败明确报告，不把失败显示为正常零新增。"""
        if self._tasks_blocked():
            return
        try:
            self._roots_scan_errors = list(errs or [])
        except Exception:
            pass
        chip = getattr(self.win, "status_chip", None)
        if chip is not None:
            try:
                chip.setText(t("常用目录扫描不完整：%s",
                               "Folder scan incomplete: %s") % (errs[0] if errs else root))
            except Exception:
                pass

    def set_new_in_roots(self, n: int, root: str = ""):
        """常用目录发现新照片: ① 导航「导入」角标「导入  ● N」;
        ② 首页待办数字(首页没有该方法就不显示该行); ③ 导入页顶部内嵌提示。"""
        btn = getattr(self.win, "_nav_buttons", {}).get("import")
        if btn is not None:
            btn.setText(t("导入", "Import") + f"  ● {n}")
        home = self.win.pages.get("home")
        if home is not None and hasattr(home, "set_new_in_roots"):
            home.set_new_in_roots(n)
        imp = self.win.pages.get("import")
        if imp is not None and hasattr(imp, "show_new_in_roots"):
            imp.show_new_in_roots(n, root)

    def clear_new_in_roots(self):
        """用户导入过后清掉提醒: 角标复原+首页数字清零+导入页提示隐藏。"""
        btn = getattr(self.win, "_nav_buttons", {}).get("import")
        if btn is not None:
            btn.setText(t("导入", "Import"))
        home = self.win.pages.get("home")
        if home is not None and hasattr(home, "set_new_in_roots"):
            home.set_new_in_roots(0)
        imp = self.win.pages.get("import")
        if imp is not None and hasattr(imp, "_clear_roots_notice"):
            imp._clear_roots_notice()

    # ---------- 识别(自 main_window 纯搬家) ----------
    def start_recognition(self):
        """后台识别所有待处理照片(导入后自动调用)。"""
        if self._tasks_blocked():
            return
        if self.worker and self.worker.isRunning():
            return  # 已在跑, 会自动拾取新增
        # 防御: species表空会让识别结果"查无此鸟"(鸟种库/成就全0)
        if not self.win.lib.species_filled():
            self.win.lib.fill_species()
        from .core.worker import RecognizeWorker
        pending = self.win.lib.pending_photo_ids()
        if not pending:
            return
        self.worker = RecognizeWorker(self.win.lib, self.win.assets, parent=self)
        self.worker.progress.connect(self._recognition_progress)
        self.worker.finished_all.connect(self._recognition_done)
        self._recognition_progress(0, len(pending), "")
        self.worker.start()

    def _recognition_progress(self, done: int, total: int, name: str):
        # 波次循环下done/total每波归零会闪烁——统一展示"已识别N"(累计)
        if self._tasks_blocked():
            return
        self._update_status()

    def _import_progress_tick(self, done: int, total: int):
        """导入进度上报(并行识别时状态栏双计数用)。"""
        if self._tasks_blocked():
            return
        self._imp_prog = (done, total)
        self._update_status()

    def _recognition_done(self, summary: dict):
        self.worker = None
        if self._tasks_blocked():
            return
        # 导入仍在进行(并行识别的一波结束): 静默收尾, 不抢导入的状态显示,
        # 文件丢失弹窗也等导入结束后由最后一波给出
        imp = self.win.pages.get("import")
        importing = False
        if imp is not None:
            fn = getattr(imp, "has_running_import", None)
            if callable(fn):
                try:
                    importing = bool(fn())
                except Exception:
                    importing = False
            if not importing:
                importing = (imp.import_thread is not None
                             and imp.import_thread.isRunning())
        if importing:
            return
        self._rec_done_at = time.time()
        self._rec_last_summary = summary
        # 识别运行中被跳过的页(timeline/review)此刻补刷,
        # 否则停留在这些页的用户会一直看旧列表直到手动切页
        self.win.library_changed.emit()
        self._refresh_skipped()
        self._update_status()
        # 新识别的照片接着补美学分(鸟种排序/年度十八图要用), 之后重算连拍分组
        self._regroup_pending = True
        self._regroup_unify = True   # 识别完成: 连拍组鸟种统一(学SP)
        self.start_aesthetic_backfill()
        # 导入批自动评星(SuperPicky V2, D8): 后台采集头部锐度/裁剪美学并写
        # auto_rating; 导入小结在 auto_rating_finished 后再弹
        self._maybe_start_auto_rating()
        # 大量原文件丢失(典型: 引用模式库拷到别的电脑): 明确告知
        missing = summary.get("missing_files", 0)
        if missing and missing >= max(3, summary.get("total", 0) // 2):
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(
                self.win, t("很多照片的原文件不在这台电脑上",
                            "Many photos' original files aren't on this "
                            "computer"),
                t(f"本次识别有 {missing} 张照片的原文件找不到。\n\n"
                  "它们是用「引用原位置」方式导入的，记录的路径属于"
                  "另一台电脑或已移动的盘。\n\n"
                  "处理办法（任选）：\n"
                  "· 把原照片拷到这台电脑的相同路径下\n"
                  "· 在时间线用「选择」批量移除这些记录\n"
                  "· 重新用「复制/移动到新位置」方式导入",
                  f"Recognition couldn't find the original files for "
                  f"{missing} photos.\n\n"
                  "They were imported in “reference original location” "
                  "mode, so the recorded paths belong to another computer "
                  "or a drive that has moved.\n\n"
                  "To fix it (pick one):\n"
                  "· Copy the original photos to the same paths on this "
                  "computer\n"
                  "· Use “Select” on the Timeline to remove these records "
                  "in bulk\n"
                  "· Re-import with “copy/move to a new location”"))
        # TL1(2026-12-13): 识别收尾弹一条结果通知——文字与侧栏状态栏同一份
        # (status_chip 刚由 _update_status 写好, 直接复用, 不另组口径),
        # 侧栏文字原样保留, 弹窗只是额外提醒。导入小结马上会弹的那轮
        # (_pending_summary 非空)内容重复, 这一轮跳过通知。
        imp = self.win.pages.get("import")
        if imp is None or not getattr(imp, "_pending_summary", None):
            self._rec_notify()
        # WP-T T4: 本轮识别彻底收尾(导入已结束的分支末尾)——导入页据此
        # 在有待小结批次时弹导入小结
        self.recognition_finished.emit()

    def _rec_notify(self):
        """识别结果通知(TL1): 复用侧栏状态栏刚写的文案; 有待复核照片时
        给「去待复核」按钮直达复核页。弹窗不抢焦点、自动消失。"""
        text = self.win.status_chip.text()
        if not text:
            return
        # 与 _update_status 同一条待复核口径(只为决定是否给按钮, 不改文案)
        review_n = self.win.lib.review_pending_counts()["photos"]
        from .ui.notify_popup import NotifyPopup
        if review_n:
            NotifyPopup.show(self.win, text, t("去待复核", "Review now"),
                             lambda: self.win.switch_to("review"))
        else:
            NotifyPopup.show(self.win, text)

    def _refresh_skipped(self):
        for key in getattr(self, "_skipped_pages", set()):
            page = self.win.pages.get(key)
            if page is not None and hasattr(page, "refresh"):
                page.refresh()
        self._skipped_pages = set()

    # ---------- 自动评星(SuperPicky V2, D8 新增字段) ----------
    def _pending_auto_rating_batch_ids(self, imp) -> list[int]:
        """导入页里尚未完成自动评星的批次(batch_id 列表, 按登记顺序)。"""
        fn = getattr(imp, "pending_auto_rating_batches", None)
        if callable(fn):
            try:
                return [int(b) for b in (fn() or []) if b is not None]
            except Exception:
                pass
        bid = getattr(imp, "_pending_summary_batch", None)
        return [int(bid)] if bid is not None else []

    def _mark_auto_rating_started(self, imp, bid: int):
        fn = getattr(imp, "mark_auto_rating_started", None)
        if callable(fn):
            try:
                fn(int(bid))
            except Exception:
                pass

    def _maybe_start_auto_rating(self):
        """识别收尾后: 对导入页所有待小结导入批排队启动自动评星。

        多个导入并发时按 batch_id 各自走完整生命周期, 顺序执行不覆盖旧批。"""
        imp = self.win.pages.get("import")
        if imp is None:
            return
        from .core.auto_rating_worker import empty_batch_result
        for bid in self._pending_auto_rating_batch_ids(imp):
            if bid in self._auto_rating_queue:
                continue
            if self.auto_rating_worker is not None and \
                    self._auto_rating_batch == bid:
                try:
                    if self.auto_rating_worker.isRunning():
                        continue
                except Exception:
                    pass
            try:
                rows = self.win.lib.pending_auto_rating(bid)
            except Exception:
                rows = []
            if not rows:
                # 没有待评照片(例如全是视频): 仍回传空结果, 让小结结束等待
                res = empty_batch_result(bid)
                self._auto_rating_results[bid] = res
                try:
                    self.auto_rating_finished.emit(int(bid), res)
                except Exception:
                    pass
                continue
            self._mark_auto_rating_started(imp, bid)
            self._auto_rating_queue.append(bid)
        self._start_next_auto_rating()

    def _start_next_auto_rating(self):
        """按队列顺序启动下一个批次的自动评星(一次只跑一个 worker)。"""
        if self._tasks_blocked():
            return
        if self.auto_rating_worker is not None:
            try:
                if self.auto_rating_worker.isRunning():
                    return
            except Exception:
                pass
        from .core.auto_rating_worker import empty_batch_result
        while self._auto_rating_queue:
            bid = int(self._auto_rating_queue.pop(0))
            if self._tasks_blocked():
                return
            try:
                rows = self.win.lib.pending_auto_rating(bid)
            except Exception:
                rows = []
            if not rows:
                res = empty_batch_result(bid)
                self._auto_rating_results[bid] = res
                try:
                    self.auto_rating_finished.emit(bid, res)
                except Exception:
                    pass
                continue
            try:
                w = self.start_auto_rating(bid)
            except Exception:
                w = None
            if w is not None:
                return

    def start_auto_rating(self, batch_id: int):
        """后台对指定导入批跑 V2 自动评星(auto_rating IS NULL 的照片)。"""
        if self._tasks_blocked():
            return None
        if self.auto_rating_worker is not None:
            try:
                if self.auto_rating_worker.isRunning():
                    return self.auto_rating_worker
            except Exception:
                pass
        bid = int(batch_id)
        try:
            rows = self.win.lib.pending_auto_rating(bid)
        except Exception:
            rows = []
        if not rows:
            self._auto_rating_batch = None
            return None
        from .core.auto_rating_worker import AutoRatingWorker
        assets = getattr(self.win, "assets", None)
        if assets is None:
            from .paths import assets_dir
            assets = assets_dir()
        w = AutoRatingWorker(self.win.lib, bid, assets, parent=self)
        self.auto_rating_worker = w
        self._auto_rating_batch = bid
        w.progress.connect(self._auto_rating_progress)
        w.finished_all.connect(self._auto_rating_done)
        w.start()
        self._update_status()
        return w

    def is_auto_rating_running_for(self, batch_id) -> bool:
        """指定导入批的自动评星是否仍在跑(导入小结等它写回后再弹)。"""
        if batch_id is None:
            return False
        w = self.auto_rating_worker
        if w is None:
            return False
        try:
            if self._auto_rating_batch is None or int(self._auto_rating_batch) != int(batch_id):
                return False
            return bool(w.isRunning())
        except Exception:
            return False

    def is_auto_rating_pending_for(self, batch_id) -> bool:
        """该批自动评星是否仍在运行或排队(并发多批时小结据此等待该批)。"""
        if batch_id is None:
            return False
        try:
            bid = int(batch_id)
        except (TypeError, ValueError):
            return False
        if bid in getattr(self, "_auto_rating_queue", []):
            return True
        return self.is_auto_rating_running_for(bid)

    def _auto_rating_progress(self, done: int, total: int):
        if self._tasks_blocked():
            return
        self._auto_rating_prog = (done, total)
        self._update_status()

    def _auto_rating_done(self, res: dict):
        self.auto_rating_worker = None
        bid = None
        if isinstance(res, dict):
            bid = res.get("batch_id")
        if bid is None:
            bid = self._auto_rating_batch
        self._auto_rating_batch = None
        if isinstance(res, dict) and bid is not None:
            try:
                self._auto_rating_results[int(bid)] = res
            except Exception:
                pass
        if not self._tasks_blocked():
            self.win.library_changed.emit()
            self._refresh_skipped()
            self._update_status()
            if bid is not None:
                try:
                    self.auto_rating_finished.emit(
                        int(bid), res if isinstance(res, dict) else None)
                except Exception:
                    pass
            # 并发多批: 本批完成后再启动队列中的下一批
            self._start_next_auto_rating()

    # ---------- 历史建议星补算(模块一: 按原导入批次分片, 照片级断点续跑) ----------
    def start_auto_rating_backfill(self):
        """后台补算历史照片建议星(auto_rating IS NULL 且非视频).

        按原有导入批次逐批调 run_auto_rating_batch; 断点在照片级(DB 状态+
        指标有效), 取消/重启后再次调用从未完成处继续. 返回 worker 或 None
        (任务被阻止/无候选/已有补算或导入批自动评星在跑)."""
        if self._tasks_blocked():
            return None
        w = self.auto_rating_backfill_worker
        if w is not None:
            try:
                if w.isRunning():
                    return w
            except Exception:
                pass
        # 与导入批自动评星互斥(避免同批并发写/模型争用); 补算走自己的队列
        if self.auto_rating_worker is not None:
            try:
                if self.auto_rating_worker.isRunning():
                    return None
            except Exception:
                pass
        if getattr(self, "_auto_rating_queue", None):
            return None
        summary = {}
        try:
            summary = self.win.lib.auto_rating_backfill_summary()
        except Exception:
            summary = {}
        total = int(summary.get("restorable") or 0)
        if total <= 0:
            return None
        assets = getattr(self.win, "assets", None)
        if assets is None:
            from .paths import assets_dir
            assets = assets_dir()
        from .core.auto_rating_worker import AutoRatingBackfillWorker
        w = AutoRatingBackfillWorker(self.win.lib, assets, parent=self)
        self.auto_rating_backfill_worker = w
        self._auto_rating_backfill_prog = (0, total)
        w.progress.connect(self._on_auto_rating_backfill_progress)
        w.finished_all.connect(self._on_auto_rating_backfill_finished)
        w.start()
        self._update_status()
        try:
            self.auto_rating_backfill_progress.emit(0, total)
        except Exception:
            pass
        return w

    def cancel_auto_rating_backfill(self) -> bool:
        """请求取消历史建议星补算(已处理的照片结果保留, 下次续跑)."""
        w = self.auto_rating_backfill_worker
        if w is None:
            return False
        try:
            if not w.isRunning():
                return False
        except Exception:
            return False
        try:
            w.stop()
            return True
        except Exception:
            return False

    def is_auto_rating_backfill_running(self) -> bool:
        w = self.auto_rating_backfill_worker
        if w is None:
            return False
        try:
            return bool(w.isRunning())
        except Exception:
            return False

    def _on_auto_rating_backfill_progress(self, done: int, total: int):
        self._auto_rating_backfill_prog = (int(done), int(total))
        if self._tasks_blocked():
            return
        try:
            self.auto_rating_backfill_progress.emit(int(done), int(total))
        except Exception:
            pass
        self._update_status()

    def _on_auto_rating_backfill_finished(self, res: dict):
        self.auto_rating_backfill_worker = None
        if isinstance(res, dict):
            self._auto_rating_backfill_last = res
        else:
            res = {}
        if self._tasks_blocked():
            return
        try:
            self.win.library_changed.emit()
        except Exception:
            pass
        try:
            self.auto_rating_backfill_finished.emit(res)
        except Exception:
            pass
        self._refresh_skipped()
        self._auto_rating_backfill_prog = (0, 0)
        self._update_status()
        try:
            from .ui.notify_popup import NotifyPopup
            from .ui.settings_page import format_auto_rating_backfill_result
            NotifyPopup.show(self.win,
                             format_auto_rating_backfill_result(res),
                             ms=8000)
        except Exception:
            pass

    # ---------- 美学评分回填(自 main_window 纯搬家) ----------
    def start_aesthetic_backfill(self):
        """给未评分照片补美学分(单线程后台; 导入/识别进行中自动让路)。"""
        if self._tasks_blocked():
            return
        if self.aes_worker and self.aes_worker.isRunning():
            return
        imp = self.win.pages.get("import")
        if imp is not None and imp.import_thread is not None \
                and imp.import_thread.isRunning():
            return          # 导入结束后识别完成钩子会再拉起
        if self.worker and self.worker.isRunning():
            return          # _recognition_done 会拉起
        if not self.win.lib.pending_aesthetic():
            self.start_burst_regroup()   # 没有美学可补也要保证分组是新的
            return
        from .core.aesthetic_worker import AestheticWorker
        self.aes_worker = AestheticWorker(self.win.lib, self.win.assets,
                                          parent=self)
        self.aes_worker.progress.connect(self._aes_progress)
        self.aes_worker.finished_all.connect(self._aes_done)
        self.aes_worker.start()
        self._update_status()

    def _aes_progress(self, done: int, total: int):
        if self._tasks_blocked():
            return
        self._aes_prog = (done, total)
        self._update_status()

    def _aes_done(self, summary: dict):
        self.aes_worker = None
        self._aes_last = summary
        if self._tasks_blocked():
            return
        # 排序变了(封面/详情/报告): 刷新相关页
        self._refresh_skipped()
        sp = self.win.pages.get("species")
        if sp is not None:
            sp.refresh()
        tl = self.win.pages.get("timeline")
        if tl is not None:
            tl.refresh()
        self._update_status()
        self.start_burst_regroup(force=True)   # 美学分变了→封面可能变

    # ---------- 连拍分组(0.8-③, 自 main_window 纯搬家) ----------
    def start_burst_regroup(self, force: bool = False):
        """后台重算连拍分组: 识别/美学回填完成后(force)或规则版本变化。"""
        if self._tasks_blocked():
            return
        if self.burst_worker and self.burst_worker.isRunning():
            return
        imp = self.win.pages.get("import")
        if imp is not None and imp.import_thread is not None \
                and imp.import_thread.isRunning():
            return
        if self.worker and self.worker.isRunning():
            return
        if not (force or self._regroup_pending
                or self.win.lib.bursts_stale()):
            return
        from .core.aesthetic_worker import BurstWorker
        self.burst_worker = BurstWorker(self.win.lib, unify=getattr(
            self, "_regroup_unify", False), parent=self)
        self.burst_worker.finished_all.connect(self._burst_done)
        self.burst_worker.start()

    def _burst_done(self, res: dict):
        self.burst_worker = None
        self._regroup_pending = False
        if self._tasks_blocked():
            return
        if res.get("changed"):
            for key in ("timeline", "species"):
                page = self.win.pages.get(key)
                if page is not None:
                    page.refresh()

    def _flush_sidecars_tick(self):
        """定时写 .birdtrace.json; 识别/导入运行中让路(避免与worker抢库)。"""
        if self._tasks_blocked():
            return
        try:
            if not self.win.lib.sidecar_dirty_count():
                return
            if self.worker and self.worker.isRunning():
                return
            imp = self.win.pages.get("import")
            if imp is not None and imp.import_thread is not None \
                    and imp.import_thread.isRunning():
                return
            self.win.lib.flush_sidecars()
        except Exception as exc:
            self._last_sidecar_flush_error = str(exc)

    # ---------- V12 §3.9 统一退出流程 ----------
    def is_shutting_down(self) -> bool:
        return self._shutting_down or self._shutdown_completed

    def is_shutdown_completed(self) -> bool:
        return self._shutdown_completed

    def is_rebuilding(self) -> bool:
        return bool(self._rebuilding)

    def _tasks_blocked(self) -> bool:
        """退出或整窗重建期间均禁止新后台任务启动。"""
        return bool(self._shutting_down or self._shutdown_completed
                    or self._rebuilding)

    def tasks_blocked(self) -> bool:
        """公共查询：当前是否禁止启动新后台任务（退出/重建中）。"""
        return self._tasks_blocked()

    def _enter_rebuild_state(self) -> bool:
        """进入独立 rebuilding 状态：禁止新任务并停止自动 timer。"""
        if self._shutting_down or self._shutdown_completed:
            return False
        if self._rebuilding:
            return True
        self._rebuilding = True
        self._rebuild_prev_timers = {
            "sc": bool(self._sc_timer.isActive()),
            "vid": bool(self._vid_timer.isActive()),
        }
        try:
            self._sc_timer.stop()
        except Exception:
            pass
        try:
            self._vid_timer.stop()
        except Exception:
            pass
        self.shutdown_trace.append(("rebuild_begin", time.monotonic()))
        return True

    def cancel_rebuild(self) -> bool:
        """取消/失败重建后恢复旧窗口正常工作状态（解除 rebuilding 并恢复 timer）。"""
        if self._shutting_down or self._shutdown_completed:
            return False
        if not self._rebuilding:
            return True
        self._rebuilding = False
        prev = dict(getattr(self, "_rebuild_prev_timers", {}) or {})
        self._rebuild_prev_timers = {}
        try:
            if prev.get("sc", True) and not self._sc_timer.isActive():
                self._sc_timer.start()
        except Exception:
            pass
        try:
            if prev.get("vid", True) and not self._vid_timer.isActive():
                self._vid_timer.start()
        except Exception:
            pass
        self.shutdown_trace.append(("rebuild_cancel", time.monotonic()))
        return True

    def _is_running_obj(self, obj) -> bool:
        if obj is None:
            return False
        try:
            fn = getattr(obj, "isRunning", None)
            if callable(fn):
                return bool(fn())
            return bool(getattr(obj, "_running", False))
        except Exception:
            return False

    def _temp_id_active(self, tp) -> bool:
        """临时识别页是否有常驻解码线程/识别子进程在跑。"""
        if tp is None:
            return False
        for th in list(getattr(tp, "_decode_all", []) or []):
            if self._is_running_obj(th):
                return True
        proc = getattr(tp, "_proc", None)
        if proc is not None:
            try:
                from PySide6.QtCore import QProcess
                if proc.state() != QProcess.NotRunning:
                    return True
            except Exception:
                pass
        return False

    def _collect_shutdown_items(self):
        """收集全部需停止的后台 worker（按等待阶段分组）。

        阶段顺序（§3.9）: 0 扫描 → 1 导入 → 2 识别 → 3 其他
        （美学/连拍/清晰度/临时识别页）。
        """
        items = []
        try:
            imp = self.win.pages.get("import")
        except Exception:
            imp = None

        def add(key, name, stage, getter, stop_fn):
            try:
                obj = getter()
            except Exception:
                obj = None
            if obj is None:
                return
            if key == "tempid":
                if not self._temp_id_active(obj):
                    return
            elif not self._is_running_obj(obj):
                return
            items.append({
                "key": key, "name": name, "stage": stage,
                "get": getter, "stop_fn": stop_fn,
                "stop_requested": False, "stop_at": None, "obj": obj,
            })

        add("scan", t("常用目录扫描线程", "Folder scan"), 0,
            lambda: self._roots_thread,
            lambda th: th.stop())
        add("import", t("导入线程", "Import thread"), 1,
            lambda: getattr(imp, "import_thread", None),
            lambda th: (th.request_stop() if hasattr(th, "request_stop")
                        else th.stop()))
        add("import_preview", t("导入预览线程", "Import preview"), 1,
            lambda: getattr(imp, "preview_thread", None),
            lambda th: th.stop())
        add("recognize", t("识别线程", "Recognition thread"), 2,
            lambda: self.worker, lambda th: th.stop())
        add("aesthetic", t("美学评分线程", "Aesthetic worker"), 3,
            lambda: self.aes_worker, lambda th: th.stop())
        add("auto_rating", t("自动评星线程", "Auto-rating worker"), 3,
            lambda: self.auto_rating_worker, lambda th: th.stop())
        add("auto_rating_backfill",
            t("建议星补算线程", "Suggested-star backfill"), 3,
            lambda: self.auto_rating_backfill_worker,
            lambda th: th.stop())

        def _stop_burst(th):
            fn = getattr(th, "stop", None)
            if callable(fn):
                return fn()
            return False

        add("burst", t("连拍分组线程", "Burst grouping"), 3,
            lambda: self.burst_worker, _stop_burst)
        # 云端同步任务(2026-12-19, RC1 反馈): sync_task.SyncTask 提供
        # isRunning()/_running 约定与 request_cancel(), 退出前请求取消
        try:
            from .ui import sync_task as _sync_task
        except Exception:
            _sync_task = None
        if _sync_task is not None:
            add("cloud_sync", t("云端同步任务", "Cloud sync task"), 3,
                lambda: _sync_task.current_task(),
                lambda task: task.request_cancel())
        # P1-16: 设置页自身的后台线程也纳入统一关闭清单
        try:
            sp = self.win.pages.get("settings")
        except Exception:
            sp = None
        if sp is not None:
            add("settings_dp", t("数据更新后台线程", "Data update worker"), 3,
                lambda: getattr(sp, "_dp_worker", None),
                lambda th: th.cancel())
            add("settings_integrity", t("完整性检查线程", "Integrity check"), 3,
                lambda: getattr(sp, "_integrity_worker", None),
                lambda th: None)
        try:
            from .ui import auto_cull_dialog as _acd
            for w in list(getattr(_acd, "_LIVE", []) or []):
                if self._is_running_obj(w):
                    items.append({
                        "key": "sharpness_%d" % id(w),
                        "name": t("清晰度计算线程", "Sharpness worker"),
                        "stage": 3, "get": (lambda w=w: w),
                        "stop_fn": (lambda th: th.stop()),
                        "stop_requested": False, "stop_at": None, "obj": w,
                    })
        except Exception:
            pass
        try:
            from .ui import dup_dialog as _dd_mod
            for w in list(getattr(_dd_mod, "_LIVE", []) or []):
                if self._is_running_obj(w):
                    items.append({
                        "key": "dup_scan_%d" % id(w),
                        "name": t("查重扫描线程", "Duplicate scan worker"),
                        "stage": 3, "get": (lambda w=w: w),
                        "stop_fn": (lambda th: th.stop()),
                        "stop_requested": False, "stop_at": None, "obj": w,
                    })
        except Exception:
            pass
        try:
            tp = self.win.pages.get("tempid")
        except Exception:
            tp = None
        if tp is not None and callable(getattr(tp, "on_app_closing", None)) \
                and self._temp_id_active(tp):
            items.append({
                "key": "tempid",
                "name": t("临时识别页后台进程/解码线程", "Quick ID worker"),
                "stage": 3, "get": (lambda: tp),
                "stop_fn": (lambda th: th.on_app_closing()),
                "stop_requested": False, "stop_at": None, "obj": tp,
            })
        return items

    def stop_for_rebuild(self, *, timeout_per: float | None = None,
                         timeout_total: float | None = None,
                         cancel_cb=None) -> dict:
        """P1-16: 整窗重建统一关闭后台任务（复用退出流程的完整清单/停止接口）。

        与主窗口退出相同：收集扫描/导入/预览/识别/美学/连拍/清晰度/临时识别/
        设置页后台线程，全部发出停止请求，轮询直到所有任务真正结束；超时或
        用户取消返回 ok=False（调用方必须保留旧窗口，不得销毁仍在运行的线程）。
        """
        if self._shutting_down or self._shutdown_completed:
            return {"ok": False, "timed_out": False, "cancelled": False,
                    "reason": "shutdown_in_progress", "remaining": []}
        if not self._enter_rebuild_state():
            return {"ok": False, "timed_out": False, "cancelled": False,
                    "reason": "shutdown_in_progress", "remaining": []}
        items = self._collect_shutdown_items()
        if not items:
            return {"ok": True, "timed_out": False, "cancelled": False,
                    "remaining": [], "names": [], "elapsed": 0.0}
        for it in items:
            self._stop_item(it)
        per = float(timeout_per if timeout_per is not None
                    else getattr(self, "stop_wait_per_worker", 5.0))
        total = float(timeout_total if timeout_total is not None
                      else getattr(self, "stop_wait_total", 15.0))
        try:
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
        except Exception:
            app = None
        start = time.monotonic()
        while True:
            remaining = [it for it in items if self._is_item_running(it)]
            if not remaining:
                return {"ok": True, "timed_out": False, "cancelled": False,
                        "remaining": [], "names": [],
                        "elapsed": time.monotonic() - start}
            now = time.monotonic()
            elapsed = now - start
            per_hit = any(
                it.get("stop_at") is not None
                and (now - float(it["stop_at"])) >= per
                for it in remaining)
            if elapsed >= total or per_hit:
                names = self._names_of(remaining)
                return {"ok": False, "timed_out": True, "cancelled": False,
                        "remaining": [{"key": it["key"], "name": it["name"]}
                                      for it in remaining],
                        "names": names, "elapsed": elapsed}
            if cancel_cb is not None:
                try:
                    if cancel_cb():
                        rem = [{"key": it["key"], "name": it["name"]}
                               for it in remaining]
                        names = self._names_of(remaining)
                        self.cancel_rebuild()
                        return {"ok": False, "timed_out": False,
                                "cancelled": True, "remaining": rem,
                                "names": names, "elapsed": elapsed}
                except Exception:
                    pass
            if app is not None:
                try:
                    app.processEvents()
                except Exception:
                    pass
            time.sleep(0.02)

    def _stop_item(self, item, *, reissue: bool = False):
        if item["stop_requested"] and not reissue:
            return
        try:
            obj = item["get"]()
        except Exception:
            obj = None
        if obj is None:
            return
        status = "requested"
        try:
            fn = item.get("stop_fn")
            if fn is None:
                status = "no_stop_api"
            else:
                res = fn(obj)
                if res is False:
                    status = "no_stop_api"
        except Exception as e:
            status = "error:%s" % e
        item["stop_requested"] = True
        item["stop_at"] = time.monotonic()
        self.shutdown_trace.append(
            ("stop_requested", item["key"], item["stop_at"], status))

    def _is_item_running(self, item) -> bool:
        if item["key"] == "tempid":
            return self._temp_id_active(item.get("obj"))
        try:
            obj = item["get"]()
        except Exception:
            return False
        return self._is_running_obj(obj)

    def _remaining_items(self):
        return [it for it in self._shutdown_items
                if self._is_item_running(it)]

    def _names_of(self, items) -> list[str]:
        out = []
        for it in items:
            if it["name"] not in out:
                out.append(it["name"])
        return out

    def _set_shutdown_status(self, text: str):
        self._shutdown_last_text = text
        chip = getattr(self.win, "status_chip", None)
        if chip is not None:
            try:
                chip.setText(text)
            except Exception:
                pass

    def _emit_progress(self, remaining=None, elapsed=None):
        if remaining is None:
            remaining = self._remaining_items()
        if elapsed is None:
            elapsed = self.shutdown_elapsed()
        names = self._names_of(remaining)
        if names:
            text = t(f"正在停止后台任务：{'、'.join(names)}",
                     f"Stopping background tasks: {', '.join(names)}")
        else:
            text = ""
        if text != self._shutdown_last_text:
            self._set_shutdown_status(text)
        self.shutdown_progress.emit(text, names, float(elapsed))

    def _request_stop_items(self, *, reissue: bool = False):
        for item in list(self._shutdown_items):
            if item["stop_requested"] and not reissue:
                continue
            if reissue and not self._is_item_running(item):
                continue
            self._stop_item(item, reissue=reissue)

    def request_stop_all(self):
        """步骤 1+2: 禁止新任务、清队列、通知全部 worker 协作停止（幂等）。"""
        if self._shutdown_completed:
            return list(self._shutdown_items)
        if not self._shutting_down:
            self._shutting_down = True
            self._sc_timer.stop()
            self._vid_timer.stop()
            self._vid_retry.clear()
            self.shutdown_trace.append(("block_new_tasks", time.monotonic()))
            self._shutdown_items = self._collect_shutdown_items()
        self._request_stop_items()
        return list(self._shutdown_items)

    def shutdown_elapsed(self) -> float:
        if not self._shutdown_round_start:
            return 0.0
        return max(0.0, time.monotonic() - self._shutdown_round_start)

    def remaining_names(self) -> list[str]:
        return self._names_of(self._remaining_items())

    def _reset_round(self):
        now = time.monotonic()
        self._shutdown_round_start = now
        self._shutdown_stage_idx = 0
        self._shutdown_stage_start = now

    def begin_shutdown(self):
        """开始统一退出（同步路径仅当没有后台 worker 时直接完成）。

        返回 "done"（已 flush + 关连接，可立即放行关闭）或 "waiting"（异步
        轮询等待，超时发 shutdown_timeout 信号；全部停止后发 shutdown_finished）。
        """
        if self._shutdown_completed:
            return "done"
        if self._shutdown_phase in ("waiting", "timeout"):
            return "waiting"
        self.request_stop_all()
        remaining = self._remaining_items()
        if not remaining:
            self._finish_shutdown(notify=False)
            return "done"
        self._reset_round()
        self._shutdown_phase = "waiting"
        self._shutdown_timer.start()
        self._emit_progress(remaining, 0.0)
        return "waiting"

    def _advance_stages(self, now: float):
        stages = (0, 1, 2, 3)
        while self._shutdown_stage_idx < len(stages):
            stage = stages[self._shutdown_stage_idx]
            stage_items = [it for it in self._shutdown_items
                           if it["stage"] == stage]
            for it in stage_items:
                if not it["stop_requested"]:
                    self._stop_item(it)
            running = [it for it in stage_items if self._is_item_running(it)]
            if not running:
                self._shutdown_stage_idx += 1
                self._shutdown_stage_start = now
                continue
            if now - self._shutdown_stage_start >= self.stop_wait_per_worker:
                self._shutdown_stage_idx += 1
                self._shutdown_stage_start = now
                continue
            break

    def _poll_shutdown(self):
        if self._shutdown_phase != "waiting":
            return
        now = time.monotonic()
        self._advance_stages(now)
        remaining = self._remaining_items()
        elapsed = self.shutdown_elapsed()
        if not remaining:
            self._finish_shutdown(notify=True)
            return
        if elapsed >= self.stop_wait_total or self._shutdown_stage_idx >= 4:
            self._enter_timeout(remaining, elapsed)
            return
        self._emit_progress(remaining, elapsed)

    def _enter_timeout(self, remaining, elapsed):
        self._shutdown_phase = "timeout"
        self._shutdown_timer.stop()
        names = self._names_of(remaining)
        self.shutdown_trace.append(("timeout", tuple(names), float(elapsed)))
        self._emit_progress(remaining, elapsed)
        self.shutdown_timeout.emit(names, float(elapsed))

    def continue_waiting(self):
        """超时对话框「继续等待」: 再等一轮（不退、不 flush、不关库）。"""
        if self._shutdown_completed or not self._shutting_down:
            return
        self._reset_round()
        self._shutdown_phase = "waiting"
        self._shutdown_timer.start()
        self._emit_progress(self._remaining_items(), 0.0)
        self._poll_shutdown()

    def retry_waiting(self):
        """超时对话框「重试等待」: 重新请求停止 + 再等一轮。"""
        if self._shutdown_completed or not self._shutting_down:
            return
        self.shutdown_trace.append(("retry_requested", time.monotonic()))
        self._request_stop_items(reissue=True)
        self._reset_round()
        self._shutdown_phase = "waiting"
        self._shutdown_timer.start()
        self._emit_progress(self._remaining_items(), 0.0)
        self._poll_shutdown()

    def _close_library_connections(self):
        """关闭主线程 SQLite 连接（工作线程均已停止；各线程本地连接随
        线程结束释放）。重置主线程 _local.conn 允许非进程退出场景重连。"""
        lib = getattr(self.win, "lib", None)
        if lib is None:
            return
        try:
            lib.close()
        except Exception:
            pass
        try:
            local = getattr(lib, "_local", None)
            if local is not None and hasattr(local, "conn"):
                local.conn = None
        except Exception:
            pass

    def _finish_shutdown(self, *, notify: bool = True):
        if self._shutdown_completed:
            return
        self._shutdown_timer.stop()
        self._shutdown_phase = "completed"
        lib = getattr(self.win, "lib", None)
        flushed, dirty_left, flush_ok, flush_error = 0, None, True, ""
        flush_errors = []
        if lib is not None:
            try:
                flushed = int(lib.flush_sidecars() or 0)
                rep = getattr(lib, "last_flush_report", None)
                if isinstance(rep, dict):
                    dirty_left = int(rep.get("dirty_left"))
                    flush_errors = list(rep.get("errors") or [])
                    flush_ok = len(flush_errors) == 0
                    if flush_errors:
                        flush_error = "; ".join(
                            "%s: %s" % (e.get("dir"), e.get("error"))
                            for e in flush_errors[:3])
                else:
                    dirty_left = int(lib.sidecar_dirty_count())
                    flush_ok = int(dirty_left) == 0
            except Exception as e:
                flush_ok = False
                flush_error = str(e)
                try:
                    dirty_left = int(lib.sidecar_dirty_count())
                except Exception:
                    dirty_left = None
        self.shutdown_trace.append(
            ("flush_sidecars", time.monotonic(), flushed, dirty_left, flush_ok))
        self._close_library_connections()
        self.shutdown_trace.append(("close_connections", time.monotonic()))
        self._set_shutdown_status("")
        self._shutdown_completed = True
        self.last_shutdown_report = {
            "flushed_dirs": flushed, "dirty_left": dirty_left,
            "flush_ok": flush_ok, "flush_error": flush_error,
            "flush_errors": flush_errors,
            "closed": True,
        }
        if notify:
            self.shutdown_finished.emit()

    def retry_sidecar_flush(self) -> dict:
        """P1-07: 退出时用户选择「重试写回」——重新打开连接重试 flush 并更新报告。

        绝不为了成功退出而清除未写成功的 dirty 标记；返回最新报告。
        """
        lib = getattr(self.win, "lib", None)
        if lib is None:
            return dict(self.last_shutdown_report or {})
        prev = dict(self.last_shutdown_report or {})
        added = 0
        errors = []
        dirty_left = prev.get("dirty_left")
        try:
            added = int(lib.flush_sidecars() or 0)
            rep = getattr(lib, "last_flush_report", None)
            if isinstance(rep, dict):
                errors = list(rep.get("errors") or [])
                dirty_left = int(rep.get("dirty_left"))
            else:
                dirty_left = int(lib.sidecar_dirty_count())
        except Exception as exc:
            errors = [{"dir": "*", "error": str(exc)}]
            try:
                dirty_left = int(lib.sidecar_dirty_count())
            except Exception:
                dirty_left = None
        try:
            self._close_library_connections()
        except Exception:
            pass
        ok = (dirty_left == 0 and not errors)
        report = {
            "flushed_dirs": int(prev.get("flushed_dirs") or 0) + added,
            "dirty_left": dirty_left, "flush_ok": ok,
            "flush_error": "; ".join("%s: %s" % (e.get("dir"), e.get("error"))
                                     for e in errors[:3]),
            "flush_errors": errors, "closed": True,
            "retried": True,
        }
        self.last_shutdown_report = report
        return report

    def force_exit(self, workers=None):
        """V12 §3.9「强制退出」: 仅写独立原子标记后 os._exit(1)。

        不经 SQLite、不 flush Sidecar、不关闭任何连接；标记写失败返回
        (False, error) 且绝不退出（调用方必须回到等待对话框告知用户）。
        """
        names = list(workers or [])
        if not names:
            names = self.remaining_names()
        root = getattr(getattr(self.win, "lib", None), "root", None)
        if root is None:
            return False, "library root unavailable"
        return force_exit_with_marker(root, names)

    def stop_bg_workers(self):
        """旧入口兼容/应用 quit 兜底: 同步请求停止并按序等待（不弹对话框）。

        遵循铁律：全部停止后才 flush；有 worker 未停则不 flush、不关库，
        返回 False（主关闭流程走 begin_shutdown 的异步超时对话框）。
        """
        if self._shutdown_completed:
            return True
        if not self._shutting_down:
            self.request_stop_all()
        items = list(self._shutdown_items)
        per = max(0.0, float(self.stop_wait_per_worker))
        total_deadline = time.monotonic() + max(0.0, float(self.stop_wait_total))
        for stage in (0, 1, 2, 3):
            if time.monotonic() >= total_deadline:
                break
            stage_items = [it for it in items if it["stage"] == stage]
            for it in stage_items:
                if not it["stop_requested"]:
                    self._stop_item(it)
            stage_deadline = min(time.monotonic() + per, total_deadline)
            while time.monotonic() < stage_deadline:
                if not any(self._is_item_running(it) for it in stage_items):
                    break
                time.sleep(0.02)
        if self._remaining_items():
            self._set_shutdown_status("")
            return False
        self._shutdown_timer.stop()
        self._finish_shutdown(notify=False)
        return True

    def handle_app_quit(self):
        """aboutToQuit 兜底: 若正常 closeEvent 流程尚未收尾，同步尽力收尾。"""
        if self._shutdown_completed:
            return True
        return self.stop_bg_workers()

    # ---------- 状态文案(自 main_window 纯搬家) ----------
    def _update_status(self):
        imp = self.win.pages.get("import")
        importing = False
        if imp is not None:
            fn = getattr(imp, "has_running_import", None)
            if callable(fn):
                try:
                    importing = bool(fn())
                except Exception:
                    importing = False
            if not importing:
                importing = (imp.import_thread is not None
                             and imp.import_thread.isRunning())
        # 导入与识别并行: 双计数同时显示(导入x/y · 已识别N), 不互相抢
        if importing:
            idone, itotal = getattr(self, "_imp_prog", (0, 0))
            rec_n = self.win.lib.conn.execute(
                "SELECT COUNT(DISTINCT photo_id) c FROM records"
            ).fetchone()["c"]
            if self.worker and self.worker.isRunning():
                self.win.status_chip.setText(
                    t(f"导入中 {idone}/{itotal} · 已识别 {rec_n} 张\n"
                      "导入与识别并行进行，可正常使用其他功能",
                      f"Importing {idone}/{itotal} · {rec_n} photos "
                      "identified\n"
                      "Import and recognition run in parallel; feel free "
                      "to use other features"))
            else:
                self.win.status_chip.setText(
                    t(f"导入中 {idone}/{itotal} · 已识别 {rec_n} 张\n"
                      "照片入库后自动开始识别",
                      f"Importing {idone}/{itotal} · {rec_n} photos "
                      "identified\n"
                      "Recognition starts automatically as photos are "
                      "added"))
            return
        # 识别刚完成(120s内)优先显示结果摘要, 不被"库内N张"覆盖
        if getattr(self, "_rec_last_summary", None) is not None \
                and time.time() - getattr(self, "_rec_done_at", 0) < 120:
            s = self._rec_last_summary
            # 0张识别出鸟(文件丢失/无鸟/全拒识): 明确说清, 不留"完成0"的困惑
            if s["ok"] == 0 and s["total"] > 0:
                self.win.status_chip.setText(
                    t("识别完成，但没有照片识别出鸟\n"
                      "可能原因：原文件已被移动或删除（引用模式下）",
                      "Recognition finished, but no photo was identified "
                      "as a bird\n"
                      "Likely cause: the original files were moved or "
                      "deleted (in reference mode)"))
                return
            review_n = self.win.lib.review_pending_counts()["photos"]
            extra = (t(f"待复核 {review_n} 张", f"{review_n} pending review")
                     if review_n else t("全部识别把握高", "All high confidence"))
            self.win.status_chip.setText(
                t(f"识别完成 {s['ok']}/{s['total']}\n{extra}，鸟种库已更新",
                  f"Recognition done: {s['ok']}/{s['total']}\n"
                  f"{extra} — species library updated"))
            return
        if self.worker and self.worker.isRunning():
            rec_n = self.win.lib.conn.execute(
                "SELECT COUNT(DISTINCT photo_id) c FROM records"
            ).fetchone()["c"]
            pending = len(self.win.lib.pending_photo_ids())
            self.win.status_chip.setText(
                t(f"识别中… 已识别 {rec_n} 张",
                  f"Recognizing… {rec_n} photos identified") +
                (t(f"（剩 {pending}）", f" ({pending} to go)") if pending
                 else "") +
                "\n" + t("可正常使用其他功能", "Other features remain usable"))
            return
        # 历史建议星补算中(用户显式启动的后台任务, 可随时取消)
        if self.auto_rating_backfill_worker is not None:
            try:
                _bf_running = self.auto_rating_backfill_worker.isRunning()
            except Exception:
                _bf_running = False
            if _bf_running:
                bdone, btotal = getattr(self, "_auto_rating_backfill_prog",
                                        (0, 0))
                self.win.status_chip.setText(
                    t(f"补算建议星中 {bdone}/{btotal}（可随时取消，"
                      "已算结果会保留）",
                      f"Backfilling suggested stars {bdone}/{btotal} "
                      "(you can cancel anytime; finished photos are kept)"))
                return
        # 美学评分回填中(识别/导入之后台任务, 优先级最低)
        if self.aes_worker and self.aes_worker.isRunning():
            adone, atotal = getattr(self, "_aes_prog", (0, 0))
            self.win.status_chip.setText(
                t(f"AI 美学评分中 {adone}/{atotal}（挑最美照片，可正常使用）",
                  f"Scoring aesthetics {adone}/{atotal} "
                  "(picking your best-looking photos; you can keep working)"))
            return
        pending = len(self.win.lib.pending_photo_ids())
        if pending:
            self.win.status_chip.setText(
                t(f"{pending} 张照片待识别\n点击「导入」页开始识别",
                  f"{pending} photos awaiting recognition\n"
                  "Open the Import page to start"))
        else:
            self.win.status_chip.setText(
                t(f"库内 {self.win.lib.photo_count()} 张照片",
                  f"{self.win.lib.photo_count()} photos in library"))
