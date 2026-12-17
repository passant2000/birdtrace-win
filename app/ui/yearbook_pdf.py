# -*- coding: utf-8 -*-
"""年度年鉴 PDF 导出(1.0, 2026-11-20 重做; 2026-12-13 WP-P 接记忆+可取消):
走 app/core/yearbook.py 统一 A4 页面模型——与软件内预览同一套排版规则
(规范 §3.4), 不再单独维护版式。导出前可选深浅主题与封面样式(两选项均
记住上次), 中文字体依赖系统字体嵌入(QPdfWriter 自带子集嵌入, verify 断言)。
导出在 QThread 工作对象里渲染(P3): 进度框可取消, 先写临时文件, 全部
完成才改名到目标——取消不留半截 PDF。"""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QEventLoop, QMarginsF, Qt, QThread, Signal
from PySide6.QtGui import QPageSize, QPainter, QPdfWriter
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog,
                               QDialogButtonBox, QFileDialog, QFormLayout,
                               QMessageBox, QProgressDialog, QVBoxLayout)

from ..core import prefs, yearbook as YB
from ..i18n import t


class _Options(QDialog):
    """导出选项: 主题(浅/深) + 封面样式(A/B); 两项均记住上次(WP-P)。"""

    def __init__(self, lib, parent=None):
        super().__init__(parent)
        self.setWindowTitle(t("导出年鉴 PDF", "Export yearbook PDF"))
        m = prefs.recall(lib, "yearbook_pdf")
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.theme = QComboBox()
        self.theme.addItem(t("浅色主题", "Light theme"), "light")
        self.theme.addItem(t("深色主题", "Dark theme"), "dark")
        if m.get("theme") in ("light", "dark"):
            i = self.theme.findData(m["theme"])
            if i >= 0:
                self.theme.setCurrentIndex(i)
        self.cover = QComboBox()
        self.cover.addItem(t("满版照片（推荐）", "Full-bleed photo"), "full")
        self.cover.addItem(t("上下分栏", "Split cover"), "split")
        if m.get("cover") in ("full", "split"):
            i = self.cover.findData(m["cover"])
            if i >= 0:
                self.cover.setCurrentIndex(i)
        form.addRow(t("主题", "Theme"), self.theme)
        form.addRow(t("封面", "Cover"), self.cover)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def theme_key(self) -> str:
        return self.theme.currentData()

    def cover_key(self) -> str:
        return self.cover.currentData()


_ACTIVE_PDF_WORKERS: set = set()


def _widget_alive(w) -> bool:
    try:
        if w is None:
            return False
        w.isVisible()
        return True
    except RuntimeError:
        return False


class _PdfWorker(QThread):
    """年鉴 PDF 渲染线程(P3): 先写临时文件; 取消/失败都删掉, 不留半截。"""

    tick = Signal(int, int)               # (已完成页, 总页数)
    done = Signal(bool, bool, int, str)   # (成功, 是否取消, 页数, 错误信息)

    def __init__(self, lib, year: str, tmp_path: str, target: str,
                 pal, cover: str):
        super().__init__()
        self.lib = lib
        self.year = year
        self.tmp_path = tmp_path
        self.target = target
        self.pal = pal
        self.cover = cover
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            doc = write_pdf(self.lib, self.year, self.tmp_path, self.pal,
                            self.cover,
                            progress=lambda d, n: self.tick.emit(d, n),
                            should_stop=lambda: self._cancel)
            if doc is None:               # 取消: 不留半截 PDF
                _quiet_remove(self.tmp_path)
                self.done.emit(False, True, 0, "")
                return
            os.replace(self.tmp_path, self.target)   # 全部完成才改名
            self.done.emit(True, False, doc.page_count, "")
        except Exception as e:            # 渲染失败同样不留半截
            _quiet_remove(self.tmp_path)
            self.done.emit(False, False, 0, str(e))
        finally:
            try:
                self.lib.close_thread_conn()
            except Exception:
                pass


def _quiet_remove(path: str):
    try:
        os.remove(path)
    except OSError:
        pass


def build_doc(lib, year: str, pal=None, cover: str = "full",
              max_px: int | None = None) -> YB.YearbookDoc:
    """按年份组装文档(预览与导出共用, 实现在 core/yearbook.build_doc)。"""
    return YB.build_doc(lib, year, pal or YB.LIGHT, cover, max_px)


def write_pdf(lib, year: str, path: str, pal=YB.LIGHT, cover: str = "full",
              progress=None, should_stop=None):
    """生成 PDF(不做对话框, 供导出与验证直呼)。返回文档对象。
    progress(已完成页, 总页数)与 should_stop(返回 True 中途停下, 返回 None)
    均可选(P3 可取消/可进度)。"""
    doc = build_doc(lib, year, pal, cover)
    writer = QPdfWriter(path)
    writer.setPageSize(QPageSize(QPageSize.A4))
    writer.setResolution(150)
    writer.setPageMargins(QMarginsF(0, 0, 0, 0))   # 边距在页面模型里画
    k = writer.width() / YB.PAGE_W                  # px per mm
    p = QPainter(writer)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    try:
        for i in range(doc.page_count):
            if should_stop is not None and should_stop():
                return None
            if i:
                writer.newPage()
            doc.draw(p, i, k)
            if progress is not None:
                progress(i + 1, doc.page_count)
            # processEvents 只许在界面线程(工作线程里调用会报错)
            if QThread.currentThread() == QApplication.instance().thread():
                QApplication.processEvents()
    finally:
        p.end()
    return doc


def export_yearbook_pdf(lib, win, year: str):
    opts = _Options(lib, win)
    if opts.exec() != QDialog.Accepted:
        return
    theme_key = opts.theme_key()
    cover = opts.cover_key()
    prefs.remember(lib, "yearbook_pdf", {"theme": theme_key, "cover": cover})
    pal = YB.DARK if theme_key == "dark" else YB.LIGHT
    # 起始目录=上次导出文件夹(WP-P), 没有才落主目录
    default_path = str(prefs.last_dir(lib, "yearbook_pdf", Path.home())
                       / f"{t('年鉴-', 'Yearbook-')}{year}.pdf")
    path, _ = QFileDialog.getSaveFileName(
        win, t("导出年鉴 PDF", "Export yearbook PDF"), default_path,
        "PDF (*.pdf)")
    if not path:
        return

    # P3: 渲染放 QThread; 进度框可取消; 先渲染到临时文件, 全部完成才改名
    tmp_path = f"{path}.part{os.getpid()}"
    pd = QProgressDialog(t("正在导出年鉴 PDF…", "Exporting yearbook PDF…"),
                         t("取消", "Cancel"), 0, 100, win)
    pd.setWindowModality(Qt.WindowModal)
    pd.setMinimumDuration(300)
    w = _PdfWorker(lib, year, tmp_path, path, pal, cover)

    def on_tick(done_pages: int, total: int):
        pd.setMaximum(max(total, 1))
        pd.setValue(done_pages)

    def on_done(ok: bool, cancelled: bool, pages: int, err: str):
        pd.cancel()
        if cancelled:
            QMessageBox.information(
                win, t("已取消", "Cancelled"),
                t("已取消，未生成 PDF。", "Cancelled; no PDF was written."))
        elif not ok:
            QMessageBox.warning(win, t("导出失败", "Export failed"), err)
        else:
            prefs.set_last_dir(lib, "yearbook_pdf", path)
            QMessageBox.information(
                win, t("导出完成", "Export complete"),
                t(f"年鉴已导出（{pages} 页）：\n{path}\n\n"
                  f"A4 版式可直接打印或分享。",
                  f"Yearbook exported ({pages} pages):\n{path}\n\n"
                  "A4 layout, ready to print or share."))

    def on_tick_safe(done_pages: int, total: int):
        try:
            on_tick(done_pages, total)
        except RuntimeError:
            pass

    def on_done_safe(ok: bool, cancelled: bool, pages: int, err: str):
        try:
            on_done(ok, cancelled, pages, err)
        except RuntimeError:
            # 进度框/主窗在导出期间被销毁：不弹窗、不访问已删除控件
            pass

    w.tick.connect(on_tick_safe)
    w.done.connect(on_done_safe)
    pd.canceled.connect(w.cancel)
    # P1-20: 主窗口关闭/销毁时也取消导出，不让线程在对象销毁后继续
    try:
        win.destroyed.connect(lambda *_a: w.cancel())
    except Exception:
        pass
    _ACTIVE_PDF_WORKERS.add(w)
    w.finished.connect(lambda _w=w: _ACTIVE_PDF_WORKERS.discard(_w))
    w.start()
    # 等线程结束再返回(与旧同步行为一致, 调用方无需关心线程)
    loop = QEventLoop()
    w.done.connect(loop.quit)
    w.finished.connect(loop.quit)
    try:
        loop.exec()
    finally:
        # 任何异常路径：先请求取消并等线程真正结束；超时则保留强引用，
        # 绝不带着运行中的 QThread 返回/销毁。
        if w.isRunning():
            w.cancel()
            w.wait(15000)
        if w.isRunning():
            _ACTIVE_PDF_WORKERS.add(w)
        else:
            w.wait()
            _ACTIVE_PDF_WORKERS.discard(w)
