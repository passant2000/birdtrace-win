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
from PySide6.QtGui import QGuiApplication, QPageSize, QPainter, QPdfWriter
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog,
                               QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QMessageBox,
                               QProgressDialog, QPushButton, QTextEdit,
                               QVBoxLayout)

from ..core import prefs, yearbook as YB
from ..core.pdf_text_fix import _fix_cmap_radicals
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


class _CompleteDialog(QDialog):
    """导出完成对话框(PD-4/YS-5): 结果文案; 有降级/缺失的照片时追加规格
    说明段, 并提供「显示详情」展开清单(文件名 · 页码 · 原因, 可复制)。
    「打开 PDF」「打开所在文件夹」的动作用回调注入(测试桩化, 不真拉起
    外部程序); X、Y 都为 0 时文案不变、不出现详情区。"""

    def __init__(self, parent, title: str, message: str,
                 issues=None, on_open_pdf=None, on_open_folder=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        self._on_open_pdf = on_open_pdf
        self._on_open_folder = on_open_folder
        self._issues = list(issues or [])
        lay = QVBoxLayout(self)
        msg = QLabel(message)
        msg.setWordWrap(True)
        msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(msg)
        if self._issues:
            deg = {i["hash"] for i in self._issues if i["kind"] == "degraded"}
            mis = {i["hash"] for i in self._issues if i["kind"] == "missing"}
            note = QLabel(t(
                f"有 {len(deg)} 张照片的原图不可用，已用现有缩略图代替，"
                f"清晰度可能偏低；{len(mis)} 张没有可用图片，保留了空白位。",
                f"{len(deg)} photos' originals were unavailable and were "
                f"replaced with existing thumbnails, which may look less "
                f"sharp; {len(mis)} photos had no usable image and were "
                f"left blank."))
            note.setWordWrap(True)
            note.setStyleSheet("color:#8A6D1A;background:#FFF7DB;"
                               "border:1px solid #E4D48D;border-radius:4px;"
                               "padding:8px;")
            lay.addWidget(note)
            self._detail = QTextEdit()
            self._detail.setReadOnly(True)
            self._detail.setVisible(False)
            lines = []
            for i in self._issues:
                page_no = i.get("page", 0)
                lines.append(
                    f"{i.get('file') or t('（未知文件）', '(unknown)')} · "
                    + t(f"第 {page_no} 页", f"page {page_no}")
                    + " · " + YB.reason_text(i.get("reason", "")))
            self._detail.setPlainText("\n".join(lines))
            lay.addWidget(self._detail, 1)
            row = QHBoxLayout()
            self._toggle = QPushButton(t("显示详情", "Show details"))
            self._toggle.setCursor(Qt.PointingHandCursor)
            self._toggle.clicked.connect(self._flip)
            row.addWidget(self._toggle)
            copy_btn = QPushButton(t("复制清单", "Copy list"))
            copy_btn.setCursor(Qt.PointingHandCursor)
            copy_btn.clicked.connect(self._copy)
            row.addWidget(copy_btn)
            row.addStretch(1)
            lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok)
        bb.accepted.connect(self.accept)
        if self._on_open_pdf is not None:
            b = bb.addButton(t("打开 PDF", "Open PDF"),
                             QDialogButtonBox.ActionRole)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(self._open_pdf)
        if self._on_open_folder is not None:
            b = bb.addButton(t("打开所在文件夹", "Show in folder"),
                             QDialogButtonBox.ActionRole)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(self._open_folder)
        lay.addWidget(bb)

    def _flip(self):
        show = not self._detail.isVisible()
        self._detail.setVisible(show)
        self._toggle.setText(t("收起详情", "Hide details") if show
                             else t("显示详情", "Show details"))
        self.adjustSize()

    def _copy(self):
        QGuiApplication.clipboard().setText(self._detail.toPlainText())

    def _open_pdf(self):
        try:
            self._on_open_pdf()
        except Exception:
            pass

    def _open_folder(self):
        try:
            self._on_open_folder()
        except Exception:
            pass


class _PdfWorker(QThread):
    """年鉴 PDF 渲染线程(P3): 先写临时文件; 取消/失败都删掉, 不留半截。"""

    tick = Signal(int, int)               # (已完成页, 总页数)
    done = Signal(bool, bool, int, str, object)
    # (成功, 是否取消, 页数, 错误信息, 取图状态清单 PD-3)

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
                self.done.emit(False, True, 0, "", None)
                return
            os.replace(self.tmp_path, self.target)   # 全部完成才改名
            self.done.emit(True, False, doc.page_count, "",
                           doc.photo_issues)
        except Exception as e:            # 渲染失败同样不留半截
            _quiet_remove(self.tmp_path)
            self.done.emit(False, False, 0, str(e), None)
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


def _open_path(path: str):
    """用系统默认方式打开文件/文件夹(YS-5; 仅界面线程调用)。"""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def build_doc(lib, year: str, pal=None, cover: str = "full",
              max_px: int | None = None) -> YB.YearbookDoc:
    """按年份组装文档(预览与导出共用, 实现在 core/yearbook.build_doc)。"""
    return YB.build_doc(lib, year, pal or YB.LIGHT, cover, max_px)


def write_pdf(lib, year: str, path: str, pal=YB.LIGHT, cover: str = "full",
              progress=None, should_stop=None):
    """生成 PDF(不做对话框, 供导出与验证直呼)。返回文档对象——含取图
    状态汇总(PD-3: doc.photo_issues / photo_issue_counts()); 返回前已在
    当前路径上做过字符映射修正(PD-6: 导出流程传入 .part 临时名, 即在
    原子改名之前; 修正失败保护: 不符条件整体跳过, 文件原样落盘)。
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
    # PD-6: 部首码位 → 汉字的等长 CMap 修正(复制/搜索/读屏用字正确,
    # 字形与版面不变)。任何异常都不拦导出: 文件按未修正原样落盘。
    try:
        _fix_cmap_radicals(path, doc.drawn_chars)
    except Exception:
        pass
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

    def on_done(ok: bool, cancelled: bool, pages: int, err: str,
                issues=None):
        pd.cancel()
        if cancelled:
            QMessageBox.information(
                win, t("已取消", "Cancelled"),
                t("已取消，未生成 PDF。", "Cancelled; no PDF was written."))
        elif not ok:
            QMessageBox.warning(win, t("导出失败", "Export failed"), err)
        else:
            prefs.set_last_dir(lib, "yearbook_pdf", path)
            # YS-5: 打开结果的动作走系统默认程序; 测试里桩化回调
            dlg = _CompleteDialog(
                win, t("导出完成", "Export complete"),
                t(f"年鉴已导出（{pages} 页）：\n{path}\n\n"
                  f"A4 版式可直接打印或分享。",
                  f"Yearbook exported ({pages} pages):\n{path}\n\n"
                  "A4 layout, ready to print or share."),
                issues=issues,
                on_open_pdf=lambda: _open_path(path),
                on_open_folder=lambda: _open_path(str(Path(path).parent)))
            dlg.exec()

    def on_tick_safe(done_pages: int, total: int):
        try:
            on_tick(done_pages, total)
        except RuntimeError:
            pass

    def on_done_safe(ok: bool, cancelled: bool, pages: int, err: str,
                     issues=None):
        try:
            on_done(ok, cancelled, pages, err, issues)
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
