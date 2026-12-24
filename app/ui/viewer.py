# -*- coding: utf-8 -*-
"""大图查看器: 左右切换 / 缩放平移 / EXIF信息 / 识别确认 / 分享。"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import (QEvent, QPointF, QRectF, QRect, Qt,
                            QTimer, Signal, QUrl)
from PySide6.QtGui import (QColor, QKeySequence, QPainter, QPainterPath,
                           QPen, QPixmap, QShortcut)
from PySide6.QtWidgets import (QComboBox, QDialog, QFrame,
                               QGraphicsPixmapItem,
                               QGraphicsRectItem, QGraphicsScene,
                               QGraphicsView, QHBoxLayout,
                               QLabel, QPushButton, QScrollArea, QSplitter,
                               QVBoxLayout, QWidget)

from ..core import prefs, rating_sync, regions
from ..core.mark_undo import MarkUndo
from ..i18n import t, sname
from .. import theme
from ..theme.widgets import badge, make_star_bar, pick_button_style

# 三态选片按钮 -> 主题模块色名(与过片 PICK_ON 同口径; K1)
PICK_ON = {"keep": "GREEN", "pending": "ORANGE", "reject": "RED"}

# P2-9: auto_reason 机器键 → 用户可读短句(只用于展示, 不改库内存储)。
# 每个值都是 (中文, English) 成对常量, 走 t(*pair) 取当前语言。
AUTO_REASON_TEXT = {
    "low_sharpness": ("清晰度不足（锐度偏低）", "Low sharpness"),
    "top_quota": ("同组排名靠后（高星名额已满）",
                  "Ranked below the high-star quota"),
    "floor_capped": ("同组排名靠后（最低星级名额已满）",
                     "Ranked below the floor-capped quota"),
    "mid_quota": ("同组排名靠后（中星名额已满）",
                  "Ranked below the mid-star quota"),
    "rest_quota": ("同组排名靠后（剩余名额已满）",
                   "Ranked below the remaining quota"),
    "eye_capped": ("眼部清晰度偏低", "Low eye visibility"),
    "burst_capped": ("连拍组内名额已满", "Burst group quota reached"),
    "low_aesthetics": ("构图/美学评分偏低", "Low aesthetic score"),
    "angle_poor": ("拍摄角度欠佳（眼/喙不清晰）",
                   "Poor angle (eye or beak unclear)"),
    "low_confidence": ("物种识别置信度低，待确认物种",
                       "Low species confidence; pending confirmation"),
    "no_bird": ("未检测到鸟", "No bird detected"),
    "detection_failed": ("关键点检测失败，暂未评分",
                         "Keypoint detection failed; not scored"),
    "incomplete_metrics": ("评分指标不完整，暂未评分",
                           "Incomplete metrics; not scored"),
    "batch_incomplete": ("批次尚未处理完，暂未评分",
                         "Batch incomplete; not scored yet"),
    "not_recognized": ("尚未识别，暂未评分",
                       "Not recognized yet; not scored"),
    "recognition_failed": ("识别失败，可重试",
                           "Recognition failed; retryable"),
    "result_incomplete": ("识别结果不完整，可重试",
                          "Result incomplete; retryable"),
    "low_visibility": ("关键点可见度低", "Low keypoint visibility"),
}


def auto_reason_text(reason: str) -> str:
    """P2-9: auto_reason 机器键 → 当前语言短句; 空/未知返回空/其他原因。"""
    key = str(reason or "").strip()
    if not key:
        return ""
    pair = AUTO_REASON_TEXT.get(key)
    if pair is not None:
        return t(*pair)
    return t("其他原因", "Other reason")


def auto_suggestion_text(ar, reason: str) -> str:
    """P2-9/P2-10: 建议星一行的统一展示文案。

    · 1–3★ → 「AI 建议：★★★」
    · 0    → 「AI 建议：不推荐（仅参考）」(不再叫「淘汰」, 避免与人工拒绝混淆)
    · -1   → 「AI 建议：无鸟（仅参考）」
    · NULL → 未评分并带中文原因(不足/未完成/失败/低置信等), 不再空白。
    """
    reason = str(reason or "")
    n_ar = None
    if ar is not None and not isinstance(ar, bool):
        try:
            n_ar = int(ar)
        except (TypeError, ValueError):
            n_ar = None
    if n_ar is not None and 1 <= n_ar <= 3:
        return t("AI 建议：", "AI suggestion: ") + "★" * n_ar
    if n_ar == 0:
        return t("AI 建议：不推荐（仅参考）",
                 "AI suggestion: not recommended (reference only)")
    if n_ar == -1:
        return t("AI 建议：无鸟（仅参考）",
                 "AI suggestion: no bird (reference only)")
    if n_ar is not None:
        return t(f"AI 建议：{n_ar}★（仅参考）",
                 f"AI suggestion: {n_ar}★ (reference only)")
    if reason == "low_confidence":
        # P1-1 冻结基线: 低置信 = 未评估(待确认物种), 不是淘汰
        return t("AI 建议：待确认物种 · 暂未评分（仅参考）",
                 "AI suggestion: pending species confirmation · "
                 "not scored yet (reference only)")
    rtxt = auto_reason_text(reason)
    if rtxt:
        return t(f"AI 建议：未评分 · {rtxt}",
                 f"AI suggestion: not scored · {rtxt}")
    # 既无建议星也无原因(旧数据/从未评估): 不占位置, 保持原空白口径
    return ""


def auto_suggestion_tooltip(reason: str) -> str:
    """P2-9: 建议星 tooltip = 固定 AI 参考说明 + 中文原因(不显示机器键)。"""
    tip = t(
        "AI 按技术表现给的参考（清晰度、美学），不代表你的喜好；"
        "仅参考，不会自动改星级/保留决定。",
        "An AI reference based on technical quality (sharpness, "
        "aesthetics). Not your taste; reference only — it never changes "
        "your stars or keep/reject decision.")
    rtxt = auto_reason_text(reason)
    if rtxt:
        tip += "\n" + t(f"原因：{rtxt}", f"Reason: {rtxt}")
    return tip


def media_problem_text(path: str) -> str:
    """BT-MED-001/CMP-002: 路径级不可读说明（离线/缺失）；正常返回 ""。
    查看器与对比模式共用同一口径的标题与原因分类。"""
    p = str(path or "")
    from ..core.offline import OFFLINE, OK, drive_label, drive_root, path_state
    st = path_state(p)
    if st == OFFLINE:
        drv = drive_label(drive_root(p))
        return t(f"原图离线：所在硬盘（{drv}）未接入\n\n记录的路径：{p}\n\n"
                 "插回硬盘后即可查看大图；缩略图、标注、统计不受影响。",
                 f"Original offline: drive {drv} is not connected\n\n"
                 f"Recorded path: {p}\n\nReconnect the drive to view the "
                 "full image; thumbnails, labels and stats are unaffected.")
    if st != OK:
        return t(f"原始照片文件不存在\n\n记录的路径：{p}\n\n"
                 "可能被移动、重命名或删除。",
                 f"Original photo file not found\n\nRecorded path: {p}\n\n"
                 "It may have been moved, renamed or deleted.")
    return ""


def unreadable_image_text(path: str) -> str:
    """BT-MED-001/CMP-002: 文件存在但解码失败的明确说明（与离线/缺失区分）。"""
    p = str(path or "")
    return t(
        f"原图文件存在但无法解码\n\n记录的路径：{p}\n\n"
        "文件可能已损坏、格式不受支持，或扩展名与实际内容不符。"
        "识别记录、标注和统计不受影响；可尝试用其他软件另存为 JPG 后"
        "重新导入/重新识别，或在时间线用「重新链接」找回正确文件。",
        f"File exists but could not be decoded\n\nRecorded path: {p}\n\n"
        "The file may be corrupted, in an unsupported format, or its "
        "extension does not match its content. Identification records, "
        "labels and stats are unaffected; try saving it as JPG in another "
        "application and re-importing/re-identifying, or use \"Relink\" on "
        "the Timeline to find the correct file.")


class ZoomableView(QGraphicsView):
    """滚轮缩放(以鼠标为中心) + 拖拽平移 + 双击复位。

    自适应规则: 未手动缩放时, 图片始终自动适配视口大小(窗口拉伸/最大化
    都会重新适配, 不留四周空白); 一旦滚轮/加减键手动缩放, 则尊重用户的
    缩放, 不再自动变; 双击回到自适应。

    画框模式(begin_draw): 按住拖拽框出一个矩形, 松手回调; 供画框识别
    工具使用, 平时(查看器)不启用。
    """
    zoomChanged = Signal(float)     # P2-8: 实际显示缩放(1.0 = 100%)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._item = QGraphicsPixmapItem()
        self._scene.addItem(self._item)
        self.setRenderHint(QPainter.Antialiasing)
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setBackgroundBrush(QColor(theme.VIEWER_BG))
        self.setFrameShape(QGraphicsView.NoFrame)
        self._zoom = 1.0
        self._fit_scale = 1.0        # P2-8: 最近一次适应窗口时的实际比例
        self._need_fit = False
        self._user_zoomed = False
        self._draw_cb = None         # 重画模式回调(QRectF)

    def set_image(self, path: str, keep_view: bool = False) -> bool:
        """加载原图; 空路径/解码失败也会清空旧图并返回 False(BT-MED-001)。

        P1-10: keep_view=True 且当前处于用户手动缩放态时，换图保留缩放
        变换与视口中心对焦点（按相对位置映射到新图）；自动适配态仍按新图
        重新适配。keep_view=False（默认/新开/其它对话框）或空路径/解码
        失败时复位为自适应。"""
        old_pm = self._item.pixmap()
        old_rect = QRectF(self._scene.sceneRect())
        keep = (keep_view and self._user_zoomed and not old_pm.isNull()
                and old_rect.width() > 0 and old_rect.height() > 0)
        rel_center = None
        if keep:
            c = self.mapToScene(self.viewport().rect().center())
            rel_center = ((c.x() - old_rect.x()) / old_rect.width(),
                          (c.y() - old_rect.y()) / old_rect.height())
        pm = QPixmap(path) if path else QPixmap()
        ok = not pm.isNull()
        self._item.setPixmap(pm)
        new_rect = QRectF(pm.rect())
        self._scene.setSceneRect(new_rect)
        if ok and keep:
            # 保留用户的缩放/平移：不改 transform；对焦点按相对位置恢复
            self._need_fit = False
            if rel_center is not None:
                self.centerOn(QPointF(
                    new_rect.x() + rel_center[0] * new_rect.width(),
                    new_rect.y() + rel_center[1] * new_rect.height()))
        else:
            # 新开 / 自动适配态 / 空路径 / 解码失败：复位为自适应
            self._need_fit = True
            self._user_zoomed = False
            self._fit_if_ready()
        self._emit_zoom()
        return ok

    def set_placeholder(self, text: str | None):
        """原图不可读时在视口上覆盖说明文字; None=撤掉。

        不动场景/_item(此前用 _scene.clear() 连 _item 一起删了, 之后
        _render_records 取裁剪缩略图/左右切图再碰 _item 就崩; 改用
        QGraphicsProxyWidget 又在 removeItem 时触发 Qt 断言——0.8-②
        离线验证两次踩坑, 覆盖层最省事也最稳)。"""
        ov = getattr(self, "_overlay", None)
        if text is None:
            if ov is not None:
                ov.hide()
            return
        if ov is None:
            ov = QLabel(self.viewport())
            ov.setWordWrap(True)
            ov.setAlignment(Qt.AlignCenter)
            ov.setStyleSheet(f"color:{theme.LABEL_2};font-size:13px;"
                             f"background:{theme.CARD};border-radius:10px;"
                             "padding:20px;")
            self._overlay = ov
        ov.setText(text)
        ov.show()
        self._place_overlay()

    def _place_overlay(self):
        ov = getattr(self, "_overlay", None)
        if ov is None or not ov.isVisible():
            return
        vw, vh = self.viewport().width(), self.viewport().height()
        w = max(240, min(640, vw - 80))
        ov.setFixedWidth(w)
        ov.adjustSize()
        ov.move((vw - w) // 2, max(20, (vh - ov.height()) // 2))

    def _fit_if_ready(self):
        # 必须已可见且拿到真实视口尺寸: 构造期视口还是占位大小,
        # 提前fit会让图片按错误尺寸渲染(打开后四周一圈空白)
        if self._need_fit and self.isVisible() and self.viewport().width() > 10:
            self.fit()
            self._need_fit = False

    def current_zoom(self) -> float:
        """P2-8: 当前实际显示比例(1.0 = 图片原始像素 100%)。"""
        try:
            return float(self.transform().m11())
        except RuntimeError:
            return 1.0

    def _emit_zoom(self):
        """P2-8: 通知外部刷新缩放百分比(构造期/销毁期忽略异常)。"""
        try:
            self.zoomChanged.emit(self.current_zoom())
        except RuntimeError:
            pass

    def fit(self):
        self.resetTransform()
        self.fitInView(self._item, Qt.KeepAspectRatio)
        self._zoom = 1.0
        try:
            self._fit_scale = float(self.transform().m11()) or 1.0
        except RuntimeError:
            self._fit_scale = 1.0
        self._emit_zoom()

    def fit_from_button(self):
        """P2-8: 「适应窗口」按钮——回到自动适配态(窗口变化继续跟随)。"""
        self._user_zoomed = False
        self._need_fit = False
        self.fit()

    def zoom_100(self):
        """P2-8: 「100%」按钮——按原始像素 1:1 显示(居中)。"""
        if self._item.pixmap().isNull() or self._scene.sceneRect().isEmpty():
            return
        self.resetTransform()
        self._need_fit = False
        self._user_zoomed = True
        fs = self._fit_scale if self._fit_scale > 0 else 1.0
        self._zoom = max(0.15, min(12.0, 1.0 / fs))
        self.centerOn(self._item)
        self._emit_zoom()

    def showEvent(self, e):
        super().showEvent(e)
        self._fit_if_ready()
        self._emit_zoom()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_overlay()
        # 用户没动过缩放时跟随窗口大小, 手动缩放后不抢用户的视角
        if self.isVisible() and not self._user_zoomed:
            self._need_fit = False
            self.fit()
        else:
            self._emit_zoom()

    def wheelEvent(self, e):
        delta = e.angleDelta().y()
        factor = 1.25 if delta > 0 else 1 / 1.25
        self._zoom_by(factor)

    def _zoom_by(self, factor: float):
        if not (0.15 <= self._zoom * factor <= 12):
            return
        self._zoom *= factor
        self._user_zoomed = True
        self.scale(factor, factor)
        self._emit_zoom()

    def mouseDoubleClickEvent(self, e):
        self._user_zoomed = False
        self.fit()
        super().mouseDoubleClickEvent(e)

    # ---- 重画模式: 框选新检测框 ----
    def begin_draw(self, on_drawn):
        """进入重画模式: 在图上按住拖拽框一个矩形, 松手回调
        on_drawn(QRectF 图像坐标); Esc取消。"""
        self._draw_cb = on_drawn
        self._draw_start = None
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.viewport().setCursor(Qt.CrossCursor)

    def cancel_draw(self):
        self._draw_cb = None
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.viewport().unsetCursor()

    def drawing(self) -> bool:
        return getattr(self, "_draw_cb", None) is not None

    def mousePressEvent(self, e):
        if self.drawing() and e.button() == Qt.MouseButton.LeftButton:
            self._draw_start = self.mapToScene(e.position().toPoint())
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if self.drawing() and e.button() == Qt.MouseButton.LeftButton                 and self._draw_start is not None:
            p2 = self.mapToScene(e.position().toPoint())
            rect = QRectF(self._draw_start, p2).normalized()                 .intersected(self._scene.sceneRect())
            cb = self._draw_cb
            self.cancel_draw()
            super().mouseReleaseEvent(e)
            # 太小的框当误触忽略(不触发识别)
            if rect.width() >= 8 and rect.height() >= 8:
                cb(rect)
            return
        super().mouseReleaseEvent(e)


class PhotoViewer(QDialog):
    def __init__(self, lib, win, photo_id: int, ids: list[int]):
        super().__init__(win)
        self.lib = lib
        self.win = win
        self.ids = ids
        self.index = ids.index(photo_id) if photo_id in ids else 0
        self.setWindowTitle(t("照片查看", "Photo viewer"))
        # 带最小化/最大化按钮: 大图查看时用户习惯先把窗口最大化
        self.setWindowFlags(Qt.Window | Qt.WindowTitleHint |
                            Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        # 独立浏览/选片工作窗口：非模态，允许主窗口继续操作；
        # 实例由 window_registry 统一持有/复用/清理（见 open_photo_viewer）。
        self.setModal(False)
        self.setWindowModality(Qt.NonModal)
        # P1-10: 窗口几何（尺寸/最大化）用 prefs 记忆（键 viewer）
        m = prefs.recall(lib, "viewer")
        if m.get("w") and m.get("h"):
            w = int(m["w"]) if int(m["w"]) >= 640 else 1200
            h = int(m["h"]) if int(m["h"]) >= 440 else 780
            self.resize(w, h)
            if m.get("max"):
                self.setWindowState(self.windowState() | Qt.WindowMaximized)
        else:
            self.resize(1200, 780)
        self._normal_w, self._normal_h = self.width(), self.height()
        self._dirty = False   # P1-4: 打开期间的改动延迟到关闭时一次刷新主窗口
        self._build_ui()
        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.timeout.connect(self._clear_status)
        QShortcut(QKeySequence(Qt.Key_Left), self,
                  self._single_key(self._prev))
        QShortcut(QKeySequence(Qt.Key_Right), self,
                  self._single_key(self._next))
        QShortcut(QKeySequence(Qt.Key_Escape), self, self.reject)
        QShortcut(QKeySequence("Ctrl+Z"), self, self._single_key(self._undo))
        self.rejected.connect(self._video_stop)   # ⑬关闭即停播
        QShortcut(QKeySequence("+"), self,
                  self._single_key(lambda: self.view._zoom_by(1.25)))
        QShortcut(QKeySequence("-"), self,
                  self._single_key(lambda: self.view._zoom_by(1 / 1.25)))
        # 选片快捷键(1.0冲刺①+⑨): 模态对话框内, 与缩放+/-不冲突;
        # P1-5: 备注输入框获得焦点时让位给输入(数字/字母是文字不是命令)
        for k, fn in [("1", lambda: self._rate(1)), ("2", lambda: self._rate(2)),
                      ("3", lambda: self._rate(3)), ("4", lambda: self._rate(4)),
                      ("5", lambda: self._rate(5)), ("0", lambda: self._rate(0)),
                      ("k", lambda: self._pick("keep")),
                      ("p", lambda: self._pick("pending")),
                      ("x", lambda: self._pick("reject")),
                      ("u", lambda: self._pick(""))]:
            QShortcut(QKeySequence(k), self, self._single_key(fn))
        # 兜底: 任何走 accept()/done()/reject() 的关闭路径都冲刷一次改动
        self.finished.connect(lambda _r=0: self._flush_changes())
        # 新开查看器：缩放复位按新图自适应
        self._load(keep_view=False)

    def open_photo(self, photo_id: int, ids: list[int]):
        """复用同一查看器实例切换当前照片/导航列表（独立非模态窗口）。"""
        # P1-5: 切图前提交当前照片的未回车备注; 无论成败都清掉待提交标记,
        # 旧备注绝不带到下一张
        self._commit_pending_note()
        self._note_pid = None
        self.ids = list(ids or [])
        self.index = self.ids.index(photo_id) if photo_id in self.ids else 0
        # P1-10: 从外部重新打开（新开）复位缩放；会话内 ←→ 翻图保留
        self._load(keep_view=False)

    @property
    def assets(self):
        return getattr(self.win, "assets", None)

    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        split = QSplitter(Qt.Horizontal)
        root.addWidget(split, 1)

        # 左: 大图(可缩放) / 视频播放(⑬视频归档) 堆叠切换
        from PySide6.QtWidgets import QStackedLayout
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(6)
        stage = QWidget()
        stage_lay = QHBoxLayout(stage)
        stage_lay.setContentsMargins(0, 0, 0, 0)
        stage_lay.setSpacing(6)
        self.view = ZoomableView()
        # R11: 大图最小 400×240, 窗口可缩到 1024×600 逻辑尺寸
        self.view.setMinimumSize(400, 240)
        self._video_box = self._build_video_player()
        stack_host = QWidget()
        self._left_stack = QStackedLayout(stack_host)
        self._left_stack.addWidget(self.view)
        self._left_stack.addWidget(self._video_box)
        # P1-2: 纯鼠标翻页入口——大图两侧「‹ ›」(复用 _prev/_next, 首/尾禁用)
        self.prev_btn = QPushButton("‹")
        self.next_btn = QPushButton("›")
        for b, tip, fn in [
            (self.prev_btn, t("上一张 (←)", "Previous (←)"), self._prev),
            (self.next_btn, t("下一张 (→)", "Next (→)"), self._next),
        ]:
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(tip)
            b.setFixedSize(34, 72)
            b.setAutoDefault(False)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setStyleSheet(
                f"QPushButton{{font-size:24px;font-weight:600;"
                f"color:{theme.LABEL_2};background:{theme.CARD};"
                f"border:1px solid {theme.SEP};border-radius:14px;padding:0;}}"
                f"QPushButton:hover{{background:{theme.HOVER};}}"
                f"QPushButton:pressed{{background:{theme.PRESSED};}}"
                f"QPushButton:disabled{{color:{theme.DISABLED_TEXT};"
                f"background:{theme.CARD};border-color:{theme.SEP};}}")
            b.clicked.connect(fn)
        stage_lay.addWidget(self.prev_btn, 0, Qt.AlignVCenter)
        stage_lay.addWidget(stack_host, 1)
        stage_lay.addWidget(self.next_btn, 0, Qt.AlignVCenter)
        left_lay.addWidget(stage, 1)
        # 「第 i / N」页码(与 navi 提示同口径; 鼠标/键盘翻页都同步更新)
        self.page_lab = QLabel("")
        self.page_lab.setObjectName("Hint")
        self.page_lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left_lay.addWidget(self.page_lab)
        # P2-8: 缩放工具栏——适应窗口 / 100% + 当前缩放百分比
        zoom_row = QHBoxLayout()
        zoom_row.setSpacing(6)
        zoom_row.addStretch(1)
        self.zoom_pct_lab = QLabel("—")
        self.zoom_pct_lab.setObjectName("Hint")
        self.zoom_pct_lab.setMinimumWidth(44)
        self.zoom_pct_lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.zoom_pct_lab.setToolTip(t(
            "当前显示缩放比例（100% = 原始像素 1:1）",
            "Current zoom (100% = original pixels 1:1)"))
        zoom_row.addWidget(self.zoom_pct_lab)
        self.fit_btn = QPushButton(t("适应窗口", "Fit window"))
        self.fit_btn.setCursor(Qt.PointingHandCursor)
        self.fit_btn.setToolTip(t(
            "让整张图片适配窗口（也可双击图片复位）",
            "Fit the whole photo in the window (also double-click the "
            "photo)"))
        self.fit_btn.clicked.connect(self.view.fit_from_button)
        zoom_row.addWidget(self.fit_btn)
        self.zoom_100_btn = QPushButton("100%")
        self.zoom_100_btn.setCursor(Qt.PointingHandCursor)
        self.zoom_100_btn.setToolTip(t(
            "按原始像素 1:1 显示（100%）",
            "Show at original pixels 1:1 (100%)"))
        self.zoom_100_btn.clicked.connect(self.view.zoom_100)
        zoom_row.addWidget(self.zoom_100_btn)
        zoom_row.addStretch(1)
        left_lay.addLayout(zoom_row)
        self.status_lab = QLabel("")
        self.status_lab.setObjectName("Hint")
        self.status_lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_lab.setVisible(False)
        left_lay.addWidget(self.status_lab)
        self.view.zoomChanged.connect(self._on_zoom_changed)
        split.addWidget(left)

        # 右: 信息面板(宽随内容自适应: 340下英文2×2动作钮两端裁切
        # "reate share car"/"nove from BirdTrac", 0.8.6英文适配实测;
        # 用按钮行sizeHint推导, 语言/DPI变了自动跟)
        # P1-3: 右栏三层 = 判断区(固定置顶) + 信息区(可滚动) + 底部固定动作区
        # 小窗/多鸟时星级、建议星、保留、备注仍在首屏, 不被识别结果顶出
        panel = QWidget()
        panel_lay = QVBoxLayout(panel)
        panel_lay.setContentsMargins(4, 4, 4, 4)
        panel_lay.setSpacing(10)

        # ---- 判断区(固定, 不在滚动区内) ----
        judgment_box = QWidget()
        judgment_box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        jl = QVBoxLayout(judgment_box)
        jl.setContentsMargins(0, 0, 0, 0)
        jl.setSpacing(8)
        self.judgment_box = judgment_box

        # 选片块(1.0冲刺①+⑨): 星级/三态/备注——人工值与AI美学互不干扰;
        # 快捷键 1~5打星 0清星 K保留 P待定 X拒绝 U清除
        # R4-f/C-19/K11: 分组标题 12px LABEL_2; 三条轴分开呈现
        jl.addWidget(self._group_title(t("星级 · 你的喜好",
                                         "Stars · your taste")))
        star_row = QHBoxLayout()
        star_row.setSpacing(4)
        # K2: 星条统一走 make_star_bar(#StarBtn + 清星)
        self._star_bar_w, self.star_btns, self.star_clear = make_star_bar(
            self, self._rate)
        star_row.addWidget(self._star_bar_w)
        star_row.addStretch(1)
        jl.addLayout(star_row)

        # 自动评星建议星(SuperPicky V2, D8): 单独一行放星级下面, 避免与
        # 5 颗星挤一行导致右栏超宽「采纳建议」文字被裁; 建议星灰色显示,
        # 不写入 rating; 一键采纳只把 1–3★ 写进人工星, -1/0 不写
        auto_row = QHBoxLayout()
        auto_row.setSpacing(4)
        self.auto_star_lab = QLabel("")
        self.auto_star_lab.setStyleSheet(
            f"font-size:13px;color:{theme.LABEL_2};"
            "background:transparent;")
        auto_row.addWidget(self.auto_star_lab)
        self.adopt_btn = QPushButton(t("采纳建议", "Adopt"))
        self.adopt_btn.setCursor(Qt.PointingHandCursor)
        self.adopt_btn.setVisible(False)
        self.adopt_btn.setToolTip(t(
            "一键采纳本张的建议星（只采纳 1–3★，0/无鸟不写；不覆盖人工星）",
            "Adopt this photo's suggested stars (only 1–3★; never overwrites "
            "a manual rating)"))
        self.adopt_btn.clicked.connect(self._adopt_auto_rating)
        # R4-d: 固定宽度占位, 采纳按钮显隐时右侧按钮不横移
        self.adopt_slot = QWidget()
        adopt_slot_lay = QHBoxLayout(self.adopt_slot)
        adopt_slot_lay.setContentsMargins(0, 0, 0, 0)
        adopt_slot_lay.setSpacing(0)
        adopt_slot_lay.addWidget(self.adopt_btn)
        self._sync_adopt_slot()
        auto_row.addWidget(self.adopt_slot)
        auto_row.addStretch(1)
        jl.addLayout(auto_row)

        # R4-f/C-20/K11: 保留状态分组标题(三态轴)
        jl.addWidget(self._group_title(t("保留状态 · 长期去留",
                                         "Pick status · long-term")))
        pick_row = QHBoxLayout()
        pick_row.setSpacing(4)
        self.pick_btns = {}
        for k, lab in [("keep", t("保留 (K)", "Keep (K)")),
                       ("pending", t("待定 (P)", "Pending (P)")),
                       ("reject", t("拒绝 (X)", "Reject (X)")),
                       ("", t("清除 (U)", "Clear (U)"))]:
            b = QPushButton(lab)
            # R4-a: 「清除」不可选中(永不高亮)
            b.setCheckable(bool(k))
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, _k=k: self._pick(_k))
            self.pick_btns[k] = b
            pick_row.addWidget(b)
        pick_row.addStretch(1)
        jl.addLayout(pick_row)

        from PySide6.QtWidgets import QLineEdit
        self.pick_note_edit = QLineEdit()
        self.pick_note_edit.setPlaceholderText(t(
            "备注（只记在鸟迹，不碰文件；回车保存）",
            "Note (stored in BirdTrace only; Enter to save)"))
        self.pick_note_edit.textEdited.connect(self._note_started)
        self.pick_note_edit.editingFinished.connect(self._note_commit)
        jl.addWidget(self.pick_note_edit)
        self._note_pid = None
        panel_lay.addWidget(judgment_box)

        # ---- 信息区(可滚动: 识别结果 + 元数据 + 标签/作品集 + 版权 + 连拍组) ----
        self.info_scroll = QScrollArea()
        self.info_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.info_scroll.setWidgetResizable(True)
        self.info_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.info_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        # 键盘翻图(←→)由查看器 QShortcut 接管; 滚动区自身不抢焦点(备注框除外)
        self.info_scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.info_scroll.viewport().setFocusPolicy(Qt.FocusPolicy.NoFocus)
        info_host = QWidget()
        info_host.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        pl = QVBoxLayout(info_host)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(10)
        self.info_scroll.setWidget(info_host)
        panel_lay.addWidget(self.info_scroll, 1)
        self.info_host = info_host

        self.navi = QLabel("")
        self.navi.setObjectName("Hint")
        self.navi.setWordWrap(True)
        self.navi.setText(t(
            "1 / 1  ·  ← → 切换\n"
            "1~5 打星 · 0 清星 · K 保留 · P 待定 · X 拒绝 · U 清除 · "
            "Ctrl+Z 撤销\n"
            "滚轮缩放 · 拖动平移 · 双击适应窗口 · +/− 缩放",
            "1 / 1  ·  ← → to switch\n"
            "1–5 rate · 0 clear · K keep · P pending · X reject · "
            "U clear · Ctrl+Z undo\n"
            "Wheel zoom · drag to pan · double-click to fit · +/− zoom"))
        pl.addWidget(self.navi)

        pl.addWidget(QLabel(t("识别结果", "Identification results")))
        self.records_box = QVBoxLayout()
        self.records_box.setSpacing(8)
        pl.addLayout(self.records_box)

        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.RichText)
        self.info.setStyleSheet(f"background:transparent;font-size:13px;color:{theme.LABEL_2};")
        self.info.setOpenExternalLinks(False)
        self.info.linkActivated.connect(self._path_clicked)
        pl.addWidget(self.info)

        # C6: 单张星级写回文件失败时的可见状态（库内星级已保存，不回滚）
        self.wb_lab = QLabel("")
        self.wb_lab.setWordWrap(True)
        self.wb_lab.setVisible(False)
        self.wb_lab.setStyleSheet(
            f"background:transparent;font-size:12px;color:{theme.ORANGE};")
        pl.addWidget(self.wb_lab)

        # 标签/作品集(1.0冲刺⑭⑮): 一行展示+编辑入口(勾选式编辑器)
        tag_row = QHBoxLayout()
        self.tags_lab = QLabel("")
        self.tags_lab.setWordWrap(True)
        self.tags_lab.setStyleSheet(f"font-size:12px;color:{theme.LABEL_2};"
                                    "background:transparent;")
        tag_row.addWidget(self.tags_lab, 1)
        self.tag_edit_btn = QPushButton(t("标签/作品集…", "Tags…"))
        self.tag_edit_btn.setCursor(Qt.PointingHandCursor)
        self.tag_edit_btn.setToolTip(t(
            "编辑本照片的自定义标签(飞行/捕食/逆光…自建)与所属作品集",
            "Edit custom tags (flight/hunting/backlight…) and collections "
            "for this photo"))
        self.tag_edit_btn.clicked.connect(self._edit_tags)
        tag_row.addWidget(self.tag_edit_btn)
        pl.addLayout(tag_row)

        # 版权状态行(UI重设计c6, 补⑰照片级UI): 展示三态概要+编辑入口
        cp_row = QHBoxLayout()
        self.cp_lab = QLabel("")
        self.cp_lab.setWordWrap(True)
        self.cp_lab.setStyleSheet(f"font-size:12px;color:{theme.LABEL_2};"
                                  "background:transparent;")
        cp_row.addWidget(self.cp_lab, 1)
        self.cp_btn = QPushButton(t("版权…", "Copyright…"))
        self.cp_btn.setCursor(Qt.PointingHandCursor)
        self.cp_btn.setToolTip(t(
            "本照片的版权三态：留空继承库级默认 / 填写覆盖 / 置空不用默认"
            "（分享卡署名与静态站展示单源取这里）",
            "Per-photo copyright tri-state: empty inherits library "
            "defaults / typed overrides / ∅ explicitly none"))
        self.cp_btn.clicked.connect(self._edit_copyright)
        cp_row.addWidget(self.cp_btn)
        pl.addLayout(cp_row)

        pl.addStretch(1)

        # 连拍组级操作(0.8.6用户: 连拍一组都识别错): 当前照片属于连拍组
        # 时显示——整组改鸟种(P1)/整组重识别=多取景全局最优(P2)
        from .burst_actions import change_group_species, reidentify_group
        self.group_bar = QWidget()
        gb = QHBoxLayout(self.group_bar)
        gb.setContentsMargins(0, 0, 0, 0)
        gb.setSpacing(8)
        self.gpick_btn = QPushButton(t("整组改鸟种…",
                                       "Change species for burst…"))
        self.gpick_btn.setCursor(Qt.PointingHandCursor)
        self.gpick_btn.setToolTip(t(
            "当前照片所属的连拍整组一次改判（弹一次选鸟器，全组生效；"
            "人工改判不会被自动识别/连拍统一覆盖）",
            "Re-assign the whole burst this photo belongs to (one picker "
            "for all; manual verdicts are never overwritten)"))
        self.gpick_btn.clicked.connect(
            lambda: (change_group_species(self.lib, self.win, self,
                                          self.ids[self.index]),
                     self._load()))
        gb.addWidget(self.gpick_btn)
        self.grescue_btn = QPushButton(t("整组重新识别…",
                                         "Re-identify burst…"))
        self.grescue_btn.setCursor(Qt.PointingHandCursor)
        self.grescue_btn.setToolTip(t(
            "每帧尝试多种取景、取全局最优结果应用到整组——连拍各帧姿态"
            "不同，常有一帧换个取景就认对",
            "Each frame is tried with several crops; the globally best "
            "result is applied to the whole group — a different pose often "
            "gets identified correctly"))
        self.grescue_btn.clicked.connect(
            lambda: reidentify_group(self.lib, self.win, self,
                                     self.ids[self.index],
                                     on_done=lambda _s: self._load()))
        gb.addWidget(self.grescue_btn)
        # 组内对比入口(UI重设计c6): 连拍右键菜单之外的第二入口——
        # 用户实测"组内对比太隐蔽"
        self.gcmp_btn = QPushButton(t("组内对比选片…", "Compare & pick…"))
        self.gcmp_btn.setToolTip(t(
            "并排对比整组连拍（滚轮缩放/推荐排序辅助），边看边打星定保留",
            "Compare burst frames side by side (zoomable, with pick "
            "recommendations); star and pick as you go"))
        self.gcmp_btn.clicked.connect(self._compare_group)
        gb.addWidget(self.gcmp_btn)
        gb.addStretch(1)
        pl.addWidget(self.group_bar)

        # 底部固定动作区(R11/6.10): 两行, 不随右栏滚动
        #   行 1: [✚ 画框识别…] ······ [设为鸟点]
        #   行 2: [从鸟迹移除…(红字)] ······ [生成分享卡(主按钮)]
        self.actions_box = QWidget()
        ab = QVBoxLayout(self.actions_box)
        ab.setContentsMargins(0, 0, 0, 0)
        ab.setSpacing(8)

        self.rebox_btn = QPushButton(t("✚ 画框识别…", "✚ Box identify…"))
        self.rebox_btn.setCursor(Qt.PointingHandCursor)
        self.rebox_btn.setToolTip(
            t("打开画框识别工具：在照片上框出一只鸟，\n"
              "松手自动识别，确认后加入这张照片的结果。\n"
              "适合补识别被漏掉的鸟。",
              "Open the box-identification tool: drag a box around a bird,\n"
              "release to identify it automatically, then confirm to add it "
              "to this photo's results.\n"
              "Good for recovering birds the first pass missed."))
        self.rebox_btn.clicked.connect(self._rebox_dialog)
        self.spot_btn = QPushButton(t("设为鸟点", "Set as birding spot"))
        self.spot_btn.setCursor(Qt.PointingHandCursor)
        self.spot_btn.clicked.connect(self._pick_spot)
        row1 = QHBoxLayout()
        row1.setSpacing(8)
        row1.addWidget(self.rebox_btn)
        row1.addStretch(1)
        row1.addWidget(self.spot_btn)
        ab.addLayout(row1)

        self.remove_btn = QPushButton(t("从鸟迹移除…", "Remove from BirdTrace…"))
        self.remove_btn.setCursor(Qt.PointingHandCursor)
        self.remove_btn.setToolTip(
            t("只从鸟迹库移除，原始照片文件不会被动",
              "Removes it from the BirdTrace library only; "
              "the original photo file is untouched"))
        self.remove_btn.setStyleSheet(
            f"QPushButton{{color:{theme.RED};background:transparent;"
            f"border:1px solid {theme.RED};border-radius:10px;}}"
            f"QPushButton:disabled{{color:{theme.DISABLED_TEXT};"
            f"border-color:{theme.SEP};}}")
        self.remove_btn.clicked.connect(self._remove_photo)
        self.share_btn = QPushButton(t("生成分享卡", "Create share card"))
        self.share_btn.setObjectName("Primary")
        self.share_btn.setCursor(Qt.PointingHandCursor)
        self.share_btn.clicked.connect(self._share)
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        row2.addWidget(self.remove_btn)
        row2.addStretch(1)
        row2.addWidget(self.share_btn)
        ab.addLayout(row2)
        panel_lay.addWidget(self.actions_box)

        split.addWidget(panel)
        split.setStretchFactor(0, 1)
        # 面板宽=内容自适应(0.8.6): 判断区/信息区/底部动作区 sizeHint 推导, 夹[320,460]
        from ..theme.widgets import panel_width_of
        panel_w = max(panel_width_of(judgment_box, 320, 460, pad=16),
                      panel_width_of(info_host, 320, 460, pad=16),
                      panel_width_of(self.actions_box, 320, 460, pad=16))
        panel.setFixedWidth(panel_w)
        # P2-8: 所有按钮不抢回车/空格(不成为默认按钮, 也不拿键盘焦点)
        self._polish_buttons()

    def _polish_buttons(self):
        """P2-8: 查看器内按钮统一 setAutoDefault(False)+NoFocus,
        避免回车/空格被按钮吃掉(选片快捷键始终由窗口级 QShortcut 接管)。"""
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    @staticmethod
    def _group_title(text: str) -> QLabel:
        """右栏分组标题(R4-f/C-19/C-20/K11): 12px LABEL_2(与 #Hint 同款)。"""
        lab = QLabel(text)
        lab.setObjectName("Hint")
        return lab

    def _sync_adopt_slot(self):
        """R4-d: 「采纳建议」固定占位宽度 = 按钮 sizeHint(语言/DPI 变时重算)。"""
        slot = getattr(self, "adopt_slot", None)
        btn = getattr(self, "adopt_btn", None)
        if slot is None or btn is None:
            return
        try:
            w = max(0, int(btn.sizeHint().width()))
            if slot.minimumWidth() != w or slot.maximumWidth() != w:
                slot.setFixedWidth(w)
        except RuntimeError:
            pass

    def changeEvent(self, e):
        super().changeEvent(e)
        et = e.type()
        dpr_ev = getattr(QEvent.Type, "DevicePixelRatioChange", None)
        if et in (QEvent.Type.LanguageChange, QEvent.Type.FontChange) \
                or (dpr_ev is not None and et == dpr_ev):
            self._sync_adopt_slot()

    # ---------- 快捷键让位 / 关闭刷新(P1-4/P1-5) ----------
    @staticmethod
    def _is_text_input(w) -> bool:
        """与 review_page._is_text_input 同口径: 文本输入/可编辑下拉获得
        焦点时, 数字/字母/方向键是输入动作, 单键命令让位。"""
        from PySide6.QtWidgets import (QAbstractSpinBox, QComboBox, QLineEdit,
                                       QPlainTextEdit, QTextEdit)
        return isinstance(w, (QLineEdit, QTextEdit, QPlainTextEdit,
                              QAbstractSpinBox, QComboBox))

    def _hotkey_allowed(self) -> bool:
        from PySide6.QtWidgets import QApplication
        fw = QApplication.focusWidget()
        if fw is None:
            return True
        if fw is not self and not self.isAncestorOf(fw):
            return True
        return not self._is_text_input(fw)

    def _single_key(self, fn):
        """P1-5: 包一层焦点判断, 输入框聚焦时不触发单键命令。"""
        def _run():
            if self._hotkey_allowed():
                fn()
        return _run

    def _mark_dirty(self):
        """P1-4: 记录查看器内有改动, 关闭时统一通知主窗口一次。"""
        self._dirty = True

    def _flush_changes(self) -> bool:
        """P1-4: 打开期间 K/P/X/打星/备注只标记脏; 关闭时一次发
        library_changed, 让时间线角标/筛选与当前页刷新(不再逐次整页刷新)。"""
        if not getattr(self, "_dirty", False):
            return False
        self._dirty = False
        win = self.win
        if win is not None and hasattr(win, "library_changed"):
            try:
                win.library_changed.emit()
            except Exception:
                pass
        return True

    def _save_geometry(self):
        """P1-10: 记住窗口尺寸/最大化（prefs 键 viewer；最大化时存还原
        后的 normalGeometry，取不到就用打开时的尺寸兜底）。"""
        try:
            g = self.normalGeometry() if self.isMaximized() else self.geometry()
            w, h = g.width(), g.height()
            if w < 640 or h < 440:
                w, h = self._normal_w, self._normal_h
            if w < 640 or h < 440:
                w, h = self.width(), self.height()
            prefs.remember(self.lib, "viewer", {
                "w": int(w), "h": int(h),
                "max": bool(self.isMaximized()),
            })
        except Exception:
            pass

    def closeEvent(self, e):
        self._flush_changes()
        self._save_geometry()
        super().closeEvent(e)

    def reject(self):
        self._flush_changes()
        self._save_geometry()
        super().reject()

    def done(self, r):
        # 任何走 accept()/done() 的关闭路径也记一次几何（幂等）
        self._flush_changes()
        self._save_geometry()
        super().done(r)

    # ---------- ⑬视频播放 ----------
    def _build_video_player(self) -> QWidget:
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(8)
        from PySide6.QtMultimediaWidgets import QVideoWidget
        self._vwidget = QVideoWidget()
        v.addWidget(self._vwidget, 1)
        ctrl = QHBoxLayout()
        from PySide6.QtMultimedia import QMediaPlayer
        self._vplayer = QMediaPlayer()
        self._vplayer.setVideoOutput(self._vwidget)
        self._vplay_btn = QPushButton(t("▶ 播放", "▶ Play"))
        self._vplay_btn.setCursor(Qt.PointingHandCursor)
        self._vplay_btn.clicked.connect(self._video_toggle)
        ctrl.addWidget(self._vplay_btn)
        from PySide6.QtWidgets import QSlider
        self._vslider = QSlider(Qt.Horizontal)
        self._vslider.setRange(0, 0)
        self._vslider.sliderMoved.connect(self._vplayer.setPosition)
        ctrl.addWidget(self._vslider, 1)
        self._vtime = QLabel("0:00")
        self._vtime.setObjectName("Hint")
        ctrl.addWidget(self._vtime)
        v.addLayout(ctrl)
        self._vplayer.positionChanged.connect(self._video_pos)
        self._vplayer.durationChanged.connect(
            lambda d: self._vslider.setRange(0, int(d)))
        self._vplayer.playbackStateChanged.connect(self._video_state)
        return box

    def _video_fmt(self, ms: int) -> str:
        s = int(ms // 1000)
        return f"{s // 60}:{s % 60:02d}"

    def _video_pos(self, pos: int):
        self._vslider.setValue(pos)
        self._vtime.setText(t(
            f"{self._video_fmt(pos)} / {self._video_fmt(self._vplayer.duration())}",
            f"{self._video_fmt(pos)} / "
            f"{self._video_fmt(self._vplayer.duration())}"))

    def _video_state(self, st):
        from PySide6.QtMultimedia import QMediaPlayer
        playing = st == QMediaPlayer.PlaybackState.PlayingState
        self._vplay_btn.setText(t("⏸ 暂停", "⏸ Pause") if playing
                                else t("▶ 播放", "▶ Play"))

    def _video_toggle(self):
        from PySide6.QtMultimedia import QMediaPlayer
        if self._vplayer.playbackState() == \
                QMediaPlayer.PlaybackState.PlayingState:
            self._vplayer.pause()
        else:
            self._vplayer.play()

    def _video_stop(self):
        self._vplayer.stop()
        self._vplayer.setSource(QUrl())

    # ---------- 数据 ----------
    def _load(self, keep_view: bool = True):
        cur_pid = self.ids[self.index]
        # P1-5: 兜底——旧照片的未提交备注标记绝不能带到新照片
        if getattr(self, "_note_pid", None) not in (None, cur_pid):
            self._note_pid = None
        photo, recs = self.lib.photo_detail(cur_pid)
        self.photo = photo
        self.recs = recs
        # 连拍组级操作行: 属于连拍组(≥2张)才显示(0.8.6)
        from .burst_actions import group_photo_ids
        try:
            gids = group_photo_ids(self.lib, photo["id"])
        except Exception:
            gids = [photo["id"]]
        self.group_bar.setVisible(len(gids) >= 2)
        missing = not Path(photo["path"]).exists()
        if missing:
            # 引用模式下原文件不可读: 区分"硬盘没插"(0.8-②, 插回即好)与
            # "被移动/删除", 明示原因+去向建议, 不留空白
            from ..core.offline import OFFLINE, drive_label, drive_root, path_state
            if path_state(photo["path"]) == OFFLINE:
                drv = drive_label(drive_root(photo["path"]))
                body = (t(f"原图离线：所在硬盘（{drv}）未接入\n\n",
                          f"Original offline: drive {drv} is not connected\n\n")
                        + t(f"记录的路径：{photo['path']}\n\n",
                            f"Recorded path: {photo['path']}\n\n")
                        + t("插回硬盘后即可查看大图；缩略图、标注、统计、分享卡文字"
                            "等不受影响。",
                            "Reconnect the drive to view the full image; "
                            "thumbnails, labels, stats and card text are "
                            "unaffected."))
            else:
                body = (t("原始照片文件不存在\n\n", "Original photo file not found\n\n")
                        + t(f"记录的路径：{photo['path']}\n\n",
                            f"Recorded path: {photo['path']}\n\n")
                        + t("可能被移动、重命名或删除。"
                            "把文件放回原位置后点「重新识别」可恢复；"
                            "在时间线用「重新链接」按内容找回；"
                            "或直接「从鸟迹移除」这条记录。",
                            "It may have been moved, renamed or deleted. "
                            "Put the file back and click \"Re-identify\" to "
                            "restore it, use \"Relink\" on the Timeline to find "
                            "it by content, or \"Remove from BirdTrace\" to drop "
                            "this record."))
            self.view.set_image("")
            self.view.set_placeholder(body)
        else:
            self.view.set_placeholder(None)
            if not photo.get("is_video"):
                # BT-MED-001: 文件存在但无法解码（损坏/格式不符）→清空旧图
                # 并显示明确说明，不误报为丢失/离线、不空白。
                # P1-10: 会话内翻图保留手动缩放/对焦点（新开时 keep_view=False）
                if not self.view.set_image(photo["path"],
                                           keep_view=keep_view):
                    self.view.set_image("")
                    self.view.set_placeholder(
                        unreadable_image_text(photo["path"]))
        self._sync_nav_ui()
        # 视频归档(⑬): 视频走播放页(内嵌QMediaPlayer, 不跳系统播放器),
        # 缩略图沿用抽帧缓存; 离线/缺失文案与照片一致
        is_vid = bool(photo.get("is_video")) and not missing
        self._left_stack.setCurrentIndex(1 if is_vid else 0)
        if is_vid:
            self._vplayer.setSource(QUrl.fromLocalFile(photo["path"]))
            dur = photo.get("duration")
            if dur:
                self._vtime.setText(t(
                    f"{self._video_fmt(int(dur * 1000))} / "
                    f"{self._video_fmt(int(dur * 1000))}",
                    f"{self._video_fmt(int(dur * 1000))} / "
                    f"{self._video_fmt(int(dur * 1000))}"))
        else:
            self._video_stop()

        taken = photo.get("dt_original") or (photo.get("added_at") or "")
        make = (photo.get("make") or "").strip()
        model = (photo.get("model") or "").strip()
        if make and model.lower().startswith(make.lower()):
            cam = model
        else:
            cam = " ".join(x for x in [make, model] if x)
        params = [x for x in [
            f"ISO{photo['iso']}" if photo.get("iso") else None,
            photo.get("exposure") or None,
            f"ƒ/{photo['fnum']:g}" if photo.get("fnum") else None,
            f"{photo['focal_len']:g}mm" if photo.get("focal_len") else None,
        ] if x]
        region = regions.region_display(photo.get("region_id"))
        fname = Path(photo["path"]).name
        # 信息区(2026-11-30审视重排): 原来文件名下面整行蓝色完整路径、各行的
        # 格式也不统一(有的带标签有的不带), 像一段调试输出。现在=文件名+
        # 「打开位置」小链接(完整路径进悬停提示), 下面是"标签 | 值"两列表格;
        # 坐标这类备查信息降一档颜色, 仍在。
        import html as _html
        from ..theme import icons
        open_link = (icons.markup("folder", "📂", theme.LABEL_3, 16)
                     if icons.available() else t("打开位置", "Show in folder"))
        head = (f"<span style='font-size:15px;font-weight:700'>"
                f"{_html.escape(fname)}</span>　"
                f"<a href='open-path' style='text-decoration:none'>"
                f"{open_link}</a>")

        def _row(lab: str, value: str, dim: bool = False):
            # K3(V07): 行标签与弱化值都是要读的文字, LABEL_2(原 LABEL_3 只有
            # 2.21:1); 弱化语义由「降一档色」保留, 不再降到不可读
            vc = f" style='color:{theme.LABEL_2}'" if dim else ""
            return (f"<tr><td width='48' style='color:{theme.LABEL_2}'>"
                    f"{lab}</td><td{vc}>{value}</td></tr>")

        rows = [_row(t("拍摄", "Taken"), _html.escape(taken[:19]))]
        if cam:
            rows.append(_row(t("相机", "Camera"), _html.escape(cam)))
        if params:
            rows.append(_row(t("参数", "Settings"),
                             _html.escape(" · ".join(params))))
        if photo.get("lens"):
            rows.append(_row(t("镜头", "Lens"), _html.escape(str(photo["lens"]))))
        rows.append(_row(t("地区", "Region"), _html.escape(region)))
        rows.append(_row(t("位置", "Location"), _html.escape(
            photo.get("spot_name") or t("未挂鸟点", "no birding spot"))))
        if photo.get("aesthetic") is not None:
            # 美学分弱化(dim=数值降一档色): 原计划「标成 AI 美学并弱化」,
            # 火花图标自带橙色 span 不受 td 颜色影响(16.5补丁②, 2026-12-13)
            rows.append(_row(t("AI 美学", "AI aesthetic"),
                             icons.markup("sparkles", "✨", theme.ORANGE, 15)
                             + f" {float(photo['aesthetic']):.1f} / 10",
                             dim=True))
        if photo.get("gps_lat") is not None and photo.get("gps_lon") is not None:
            rows.append(_row(t("坐标", "GPS"),
                             f"{photo['gps_lat']:.4f}, {photo['gps_lon']:.4f}",
                             dim=True))
        # RAW/DNG附属(1.0冲刺⑧): 成对编目后主文件行显示附属位置
        rp = (photo.get("raw_path") or "").strip()
        if rp:
            rows.append(_row(t("RAW/DNG", "RAW/DNG"),
                             _html.escape(Path(rp).name), dim=True))
        self.info.setText(head + "<br/>"
                          f"<table cellspacing='3'>{''.join(rows)}</table>")
        self.info.setToolTip(str(photo["path"]))

        self._render_records()
        self._sync_pick_ui()
        self._sync_tags_lab()

    def _sync_nav_ui(self):
        """P1-2: 同步页码「第 i / N」、navi 提示与两侧翻页按钮可用状态。"""
        n = len(self.ids)
        i = self.index + 1 if n else 0
        self.navi.setText(t(
            f"{i} / {n}  ·  ← → 切换\n"
            "1~5 打星 · 0 清星 · K 保留 · P 待定 · X 拒绝 · U 清除 · "
            "Ctrl+Z 撤销\n"
            "滚轮缩放 · 拖动平移 · 双击适应窗口 · +/− 缩放",
            f"{i} / {n}  ·  ← → to switch\n"
            "1–5 rate · 0 clear · K keep · P pending · X reject · "
            "U clear · Ctrl+Z undo\n"
            "Wheel zoom · drag to pan · double-click to fit · +/− zoom"))
        self.page_lab.setText(t(f"第 {i} / {n}", f"{i} / {n}"))
        self.prev_btn.setEnabled(self.index > 0)
        self.next_btn.setEnabled(self.index < n - 1)

    # ---------- P2-8: 缩放百分比 / 撤销 / 瞬时状态 ----------
    def _on_zoom_changed(self, scale: float):
        lab = getattr(self, "zoom_pct_lab", None)
        if lab is None:
            return
        try:
            pct = max(1, int(round(float(scale) * 100)))
        except (TypeError, ValueError):
            pct = 100
        lab.setText(f"{pct}%")

    def _show_status(self, text: str, ms: int = 2500):
        lab = getattr(self, "status_lab", None)
        if lab is None:
            return
        lab.setText(text)
        lab.setVisible(bool(text))
        timer = getattr(self, "_status_timer", None)
        if text and timer is not None:
            timer.start(ms)

    def _clear_status(self):
        lab = getattr(self, "status_lab", None)
        if lab is not None:
            lab.setText("")
            lab.setVisible(False)

    def _undo(self):
        """P2-8: Ctrl+Z 撤销最近一步(与时间线/过片共用 MarkUndo 栈)。"""
        if not self.photo or not self.ids:
            return
        try:
            ent = MarkUndo.get(self.lib).undo()
        except Exception:
            ent = None
        if not ent:
            self._show_status(t("没有可撤销的操作", "Nothing to undo"))
            return
        if ent.get("ok") is False:
            self._show_status(t("撤销失败：未修改任何记录",
                                "Undo failed: nothing changed"))
            return
        ids = [int(i) for i in (ent.get("ids") or [])]
        cur_pid = self.ids[self.index]
        if cur_pid in ids:
            try:
                row = self.lib.conn.execute(
                    "SELECT rating, pick, pick_note FROM photos WHERE id=?",
                    (cur_pid,)).fetchone()
            except Exception:
                row = None
            if row is not None:
                self.photo["rating"] = int(row["rating"] or 0)
                self.photo["pick"] = row["pick"] or ""
                self.photo["pick_note"] = row["pick_note"] or ""
                self._note_pid = None
            self._sync_pick_ui()
            self._refresh_writeback_status()
        self._mark_dirty()
        label = ent.get("label") or ""
        self._show_status(t(
            f"已撤销：{label}（{ent.get('n', 0)} 张）",
            f"Undone: {label} ({ent.get('n', 0)})"))

    # ---------- 选片(1.0冲刺①+⑨) ----------
    def _rate(self, n: int):
        if not self.photo:
            return
        pid = self.ids[self.index]
        # P2-8: 先入撤销栈(与时间线/过片共用); WP-R 经 rating_sync 统一入口
        #——开关打开时顺带把星级写进 JPEG 的 XMP
        MarkUndo.get(self.lib).push_rating([pid], n)
        rating_sync.set_rating(self.lib, [pid], n)
        self.photo["rating"] = n
        self._sync_pick_ui()
        self._refresh_writeback_status()
        # P1-4: 打星与保留统一语义——只标记脏, 关闭查看器时一次通知主窗口
        self._mark_dirty()

    def _pick(self, pick: str):
        if not self.photo:
            return
        pid = self.ids[self.index]
        # P1-5: 备注只取当前照片输入框(切图时已提交并重置, 不会串图);
        # 「清除保留」也保留备注(显式传当前备注, 不再清空 pick_note)
        note = self.pick_note_edit.text().strip()
        confirmed = set()
        if pick == "reject":
            from .last_usable import confirm_last_usable, show_blocked
            ok, confirmed = confirm_last_usable(self, self.lib, [pid])
            if not ok:
                return
        mu = MarkUndo.get(self.lib)
        mu.push_pick([pid], pick, new_note=note)
        if pick == "reject":
            try:
                res = self.lib.set_pick_checked(
                    [pid], pick, confirmed_risks=confirmed, note=note)
            except Exception as exc:
                mu.discard_last(kind="pick", ids=[pid])
                self._notify_mark_failed(exc)
                return
            if not res.get("ok"):
                mu.discard_last(kind="pick", ids=[pid])
                show_blocked(self, res.get("blocked") or [])
                return
        else:
            try:
                self.lib.set_pick([pid], pick, note)
            except Exception as exc:
                mu.discard_last(kind="pick", ids=[pid])
                self._notify_mark_failed(exc)
                return
        self.photo["pick"] = pick
        self.photo["pick_note"] = note
        self._note_pid = None
        self._sync_pick_ui()
        # P1-4: 不逐次刷新主窗口; 关闭查看器时由 _flush_changes 统一发一次
        self._mark_dirty()

    def _note_started(self):
        # 用户真正敲字才记录目标照片; 程序化setText(textChanged)不触发,
        # 切图时不会把上一张的备注误写进下一张
        self._note_pid = self.ids[self.index]

    def _notify_mark_failed(self, exc):
        try:
            from .notify_popup import NotifyPopup
            NotifyPopup.show(self, t(
                f"标记失败：{exc}（未修改任何记录）",
                f"Mark failed: {exc} (nothing changed)"), ms=5000)
        except Exception:
            pass

    def _commit_pending_note(self) -> bool:
        """P1-5: 提交备注框里尚未回车的编辑(仅当前照片)。

        切图前调用: 成功/无待提交 → True; 用户在「拒绝」保护确认里取消
        或写库被阻止 → False(保留输入与待提交标记, 调用方据此不切图)。
        提交后只标记脏, 关闭查看器时统一通知主窗口(P1-4)。"""
        pid = getattr(self, "_note_pid", None)
        if pid is None or not self.photo or pid != self.ids[self.index]:
            self._note_pid = None
            return True
        note = self.pick_note_edit.text().strip()
        if note == (self.photo.get("pick_note") or ""):
            self._note_pid = None
            return True
        pick = self.photo.get("pick") or ""
        if pick == "reject":
            from .last_usable import confirm_last_usable, show_blocked
            ok, confirmed = confirm_last_usable(self, self.lib, [pid])
            if not ok:
                return False
        else:
            confirmed = set()
        mu = MarkUndo.get(self.lib)
        mu.push_pick([pid], pick, new_note=note,
                     label=t("备注", "Note"))
        if pick == "reject":
            try:
                res = self.lib.set_pick_checked(
                    [pid], pick, confirmed_risks=confirmed, note=note)
            except Exception as exc:
                mu.discard_last(kind="pick", ids=[pid])
                self._notify_mark_failed(exc)
                return False
            if not res.get("ok"):
                mu.discard_last(kind="pick", ids=[pid])
                show_blocked(self, res.get("blocked") or [])
                return False
        else:
            try:
                self.lib.set_pick([pid], pick, note)
            except Exception as exc:
                mu.discard_last(kind="pick", ids=[pid])
                self._notify_mark_failed(exc)
                return False
        self.photo["pick_note"] = note
        self._note_pid = None
        self._mark_dirty()
        return True

    def _note_commit(self):
        self._commit_pending_note()

    def _refresh_writeback_status(self):
        """C6: 显示当前照片的文件星级写回失败状态（不撤销库内星级）。"""
        lab = getattr(self, "wb_lab", None)
        if lab is None:
            return
        try:
            if not self.photo:
                lab.setVisible(False)
                return
            pid = int(self.photo.get("id") or self.ids[self.index])
            fail = rating_sync.writeback_failure(self.lib, pid)
            if not fail:
                lab.setText("")
                lab.setVisible(False)
                return
            reason = str(fail.get("reason") or "")
            detail = str(fail.get("detail") or "")
            lab.setText(t(
                f"文件星级写回失败（{reason}）：库内星级已保存为 "
                f"{int(self.photo.get('rating') or 0)} 星，照片文件可能仍是旧值。"
                + (f" 详情：{detail}" if detail else ""),
                f"Star rating file write-back failed ({reason}): the library "
                f"rating is saved as {int(self.photo.get('rating') or 0)} star(s), "
                "but the photo file may still hold the old value."
                + (f" Detail: {detail}" if detail else "")))
            lab.setToolTip(str(fail.get("path") or ""))
            lab.setVisible(True)
        except Exception:
            lab.setVisible(False)

    def _sync_pick_ui(self):
        rating = int((self.photo or {}).get("rating") or 0)
        pick = (self.photo or {}).get("pick") or ""
        for i, b in enumerate(self.star_btns, 1):
            b.blockSignals(True)
            b.setChecked(i <= rating)
            b.blockSignals(False)
        # K1/R4-a/b/c: 共用 pick_button_style(选中=填充+ON_ACCENT 深色字;
        # 「清除」不可选中、永远中性描边)
        for k, b in self.pick_btns.items():
            b.blockSignals(True)
            b.setChecked(bool(k) and k == pick)
            b.blockSignals(False)
            b.setStyleSheet(pick_button_style(PICK_ON.get(k)))
        # P1-5: 仅当输入框正在编辑「当前照片」时保留未提交文字; 切图后
        # (_note_pid != 当前 id)总是重置为当前照片备注, 旧备注不串图
        cur_pid = self.ids[self.index]
        if getattr(self, "_note_pid", None) != cur_pid:
            self._note_pid = None
            self.pick_note_edit.blockSignals(True)
            self.pick_note_edit.setText(
                (self.photo or {}).get("pick_note") or "")
            self.pick_note_edit.blockSignals(False)
        self._sync_auto_ui()
        self._refresh_writeback_status()

    def _sync_auto_ui(self):
        """建议星(auto_rating)灰色显示在星级旁; 可采纳时显示「采纳建议」。
        P2-9/P2-10: 文案统一走 auto_suggestion_text / tooltip(中文原因)。"""
        lab = getattr(self, "auto_star_lab", None)
        btn = getattr(self, "adopt_btn", None)
        if lab is None:
            return
        photo = self.photo or {}
        ar = photo.get("auto_rating") if photo else None
        reason = str(photo.get("auto_reason") or "") if photo else ""
        text = auto_suggestion_text(ar, reason) if photo else ""
        lab.setText(text)
        lab.setVisible(bool(text))
        lab.setToolTip(auto_suggestion_tooltip(reason))
        from ..core.auto_rating import is_adoptable_suggestion
        show_adopt = bool(photo) and is_adoptable_suggestion(
            ar, photo.get("rating"))
        if btn is not None:
            btn.setVisible(show_adopt)
        self._sync_adopt_slot()

    def _adopt_auto_rating(self):
        """查看器采纳本张建议星(1–3★ → rating; 不覆盖人工星)。

        操作时再校验: 点击时重读库内当前 auto_rating/rating, 不依赖打开
        查看器时的快照(防另一窗口改了评分后覆盖/显示陈旧)。"""
        if not self.photo:
            return
        from ..core.auto_rating import is_adoptable_suggestion
        pid = self.ids[self.index]
        state = self.lib.auto_rating_state(pid)
        if state is None:
            return
        self.photo["auto_rating"] = state.get("auto_rating")
        self.photo["auto_reason"] = state.get("auto_reason")
        self.photo["rating"] = int(state.get("rating") or 0)
        if not is_adoptable_suggestion(state.get("auto_rating"),
                                       state.get("rating")):
            self._sync_pick_ui()
            return
        n = self.lib.adopt_auto_rating([pid])
        if n:
            self.photo["rating"] = int(state.get("auto_rating") or 0)
            self._sync_pick_ui()
            # P1-4: 采纳建议星同属打星, 统一延迟到关闭时一次刷新
            self._mark_dirty()
        else:
            # 选中→写入之间状态又变了: 重读并以库内为准刷新 UI
            st2 = self.lib.auto_rating_state(pid) or {}
            self.photo["auto_rating"] = st2.get("auto_rating")
            self.photo["auto_reason"] = st2.get("auto_reason")
            self.photo["rating"] = int(st2.get("rating") or 0)
            self._sync_pick_ui()

    def _sync_tags_lab(self):
        pid = self.ids[self.index]
        tags = self.lib.tags_of(pid)
        cols = [c["name"] for c in self.lib.collections_of(pid)]
        parts = []
        if tags:
            parts.append(t("标签: ", "Tags: ") + "、".join(tags))
        if cols:
            parts.append(t("作品集: ", "Collections: ") + "、".join(cols))
        self.tags_lab.setText("\n".join(parts) or
                              t("（未打标签）", "(no tags)"))
        self._sync_copyright_lab()

    # ---------- 版权三态(UI重设计c6) ----------
    def _sync_copyright_lab(self):
        row = self.lib.conn.execute(
            "SELECT cp_json FROM photos WHERE id=?",
            (self.ids[self.index],)).fetchone()
        over: dict = {}
        if row and row["cp_json"]:
            try:
                got = json.loads(row["cp_json"])
                if isinstance(got, dict):
                    over = got
            except ValueError:
                over = {}
        if not over:
            self.cp_lab.setText(t("版权：继承库级默认",
                                  "Copyright: library defaults"))
        else:
            n_val = len([v for v in over.values() if v is not None])
            n_none = len([v for v in over.values() if v is None])
            self.cp_lab.setText(t(
                f"版权：本照片自定义（{n_val} 项覆盖 · {n_none} 项置空）",
                f"Copyright: customized for this photo "
                f"({n_val} overrides · {n_none} blanked)"))

    def _edit_copyright(self):
        from .copyright_dialog import CopyrightDialog
        dlg = CopyrightDialog(self.lib, self.win, self.ids[self.index])
        dlg.exec()
        if dlg.changed:
            self._sync_copyright_lab()

    def _compare_group(self):
        from .compare_dialog import open_compare_dialog

        def _after(_r=0):
            try:
                self._load()
            except RuntimeError:
                pass
        open_compare_dialog(self.lib, self.win, self.ids[self.index],
                            owner=self.win, on_closed=_after)

    def _edit_tags(self):
        if not self.photo:
            return
        from .tag_pick_dialog import TagPickDialog
        pid = self.ids[self.index]
        dlg = TagPickDialog(self.lib, self.win, pid)
        dlg.exec()
        self._sync_tags_lab()

    def _path_clicked(self, link: str):
        """点击路径: 资源管理器打开所在文件夹并选中该文件。"""
        if link != "open-path":
            return
        import subprocess
        p = (self.photo or {}).get("path", "")
        if p and Path(p).exists():
            subprocess.Popen(["explorer", "/select,", p])

    def _render_records(self):
        while self.records_box.count():
            item = self.records_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for rec in self.recs:
            w = QWidget()
            row = QHBoxLayout(w)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)

            # 左: 该记录对应的检测框裁剪图(多鸟照片一眼分清哪条是哪只)
            try:
                box = json.loads(rec.get("box_json") or "null")
            except (TypeError, json.JSONDecodeError):
                box = None
            pm = self.view._item.pixmap()
            if box and len(box) == 4 and not pm.isNull():
                crop = pm.copy(QRect(int(box[0]), int(box[1]),
                                     int(box[2] - box[0]), int(box[3] - box[1])))
                thumb = QLabel()
                thumb.setPixmap(crop.scaled(
                    72, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                row.addWidget(thumb, 0, Qt.AlignTop)

            # 右: 名称/操作/候选
            body = QWidget()
            v = QVBoxLayout(body)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(4)
            head = QHBoxLayout()
            conf_pct = f"{rec['confidence']*100:.0f}%" if rec["confidence"] else ""
            if rec["source"] == "whole":
                head.addWidget(badge(t("整图", "Whole image"), "#8E8E93"))
            if rec["source"] == "manual":
                head.addWidget(badge(t("手工", "Manual"), "#34C759"))
            if rec["source"] == "rebox":
                head.addWidget(badge(t("改框", "Reboxed"), "#FF9500"))
            if len(self.recs) > 1:
                if rec["rank"] == 1:
                    head.addWidget(badge(t("主鸟", "Main bird"), "#007AFF"))
                else:
                    main_btn = QPushButton(t("设为主鸟", "Set as main bird"))
                    main_btn.setCursor(Qt.PointingHandCursor)
                    main_btn.setStyleSheet(f"QPushButton{{font-size:12px;padding:3px 9px;}}")
                    main_btn.clicked.connect(
                        lambda _=False, rid=rec["record_id"]: self._set_main(rid))
                    head.addWidget(main_btn)
            title = QLabel(f"{sname(rec['cn'], rec['en'])}  "
                           f"<span style='color:{theme.LABEL_2}'>{conf_pct}</span>")
            title.setTextFormat(Qt.RichText)
            # 纯展示标签: 点鸟种名弹候选改鸟的功能已按用户要求移除
            # (2026-11-05)——改鸟种走下方候选下拉或「改鸟种…」按钮
            head.addWidget(title, 1)
            fix = QPushButton(t("改鸟种…", "Change species…"))
            fix.setCursor(Qt.PointingHandCursor)
            fix.setStyleSheet(f"QPushButton{{font-size:12px;padding:3px 9px;}}")
            fix.clicked.connect(lambda _=False, rid=rec["record_id"]:
                                self._pick_species(rid))
            head.addWidget(fix)
            # 单条删除: 清掉误识的次要鸟(如同种鸟只拍到屁股被认成别的种)
            dele = QPushButton(t("删除", "Delete"))
            dele.setCursor(Qt.PointingHandCursor)
            dele.setStyleSheet(
                f"QPushButton{{font-size:12px;padding:3px 9px;color:{theme.RED};}}")
            dele.setToolTip(
                t("删除这条识别记录（鸟种库同步去掉该鸟种）\n"
                  "适合清掉误识的次要鸟；主鸟用「设为主鸟」调整",
                  "Delete this identification record (the species library "
                  "is updated accordingly)\n"
                  "Good for clearing misidentified secondary birds; adjust "
                  "the main bird with \"Set as main bird\""))
            dele.clicked.connect(lambda _=False, rid=rec["record_id"]:
                                  self._delete_record(rid))
            head.addWidget(dele)
            v.addLayout(head)

            combo = QComboBox()
            options: list[tuple[str, str]] = []
            current_idx = 0
            eff_code = rec.get("eff_code") or rec.get("species_code")
            found_eff = False
            try:
                top5 = json.loads(rec.get("top5_json") or "[]")
            except (TypeError, json.JSONDecodeError):
                top5 = []
            if not isinstance(top5, list):
                top5 = []
            for cand in top5:
                if not isinstance(cand, dict) or not cand.get("code"):
                    continue
                s = self.lib.species_info(cand["code"])
                nm = sname(s["cn"], s["en"]) if s else cand["code"]
                mark = "✓ " if cand["code"] == eff_code else ""
                options.append((f"{mark}{nm}  {cand.get('prob', 0)*100:.0f}%",
                                cand["code"]))
                if cand["code"] == eff_code:
                    current_idx = len(options) - 1
                    found_eff = True
            # BT-VIEW-001: 当前生效种(eff_code)始终必须在候选中——人工确认
            # 种不在 AI top5 时追加并选中；空候选兜底也用 eff_code。
            if not found_eff and eff_code:
                s = self.lib.species_info(eff_code)
                if s:
                    nm = sname(s["cn"], s["en"])
                else:
                    nm = (sname(rec.get("cn"), rec.get("en"))
                          or str(eff_code))
                options.append((f"✓ {nm}", eff_code))
                current_idx = len(options) - 1
            if not options:
                fallback_code = eff_code or rec.get("species_code")
                options = [(sname(rec.get("cn"), rec.get("en"))
                            or str(fallback_code or ""), fallback_code)]
                current_idx = 0
            for label, code in options:
                combo.addItem(label, code)
            combo.setCurrentIndex(current_idx)
            combo.currentIndexChanged.connect(
                lambda _=0, rid=rec["record_id"], cb=combo:
                self._confirm(rid, cb.currentData()))
            v.addWidget(combo)
            row.addWidget(body, 1)
            self.records_box.addWidget(w)
        if not self.recs:
            tip = QLabel(t("尚未识别", "Not identified yet"))
            tip.setObjectName("Hint")
            self.records_box.addWidget(tip)
            add = QPushButton(t("＋ 标注鸟种…", "＋ Add species…"))
            add.setCursor(Qt.PointingHandCursor)
            add.clicked.connect(self._add_species)
            self.records_box.addWidget(add)
        # 动态创建的记录按钮同样不抢回车/空格(P2-8)
        self._polish_buttons()

    def _delete_record(self, record_id: int):
        from PySide6.QtWidgets import QMessageBox
        rec = next((r for r in self.recs if r["record_id"] == record_id), None)
        name = sname(rec["cn"], rec["en"]) if rec else t("该记录", "this record")
        r = QMessageBox.question(
            self, t("删除识别记录", "Delete identification record"),
            t(f"从这张照片删除「{name}」的识别记录？\n\n"
              f"鸟种库里这个鸟种的照片数会同步减一"
              f"（如果它只出现在这张照片，鸟种会从库里消失）。",
              f"Delete the identification record for \"{name}\" from this "
              f"photo?\n\n"
              f"The species' photo count in the library drops by one "
              f"(if this is its only photo, the species disappears from "
              f"the library)."),
            QMessageBox.Yes | QMessageBox.No, defaultButton=QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        self.lib.remove_record(record_id)
        _, recs = self.lib.photo_detail(self.ids[self.index])
        self.recs = recs
        self._render_records()
        self.win.library_changed.emit()

    def _rebox_dialog(self):
        """工具栏「画框识别…」: 打开独立工具窗口框鸟重识别。"""
        if self.win is not None and self.win.worker is not None \
                and self.win.worker.isRunning():
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(
                self, t("稍等", "Please wait"),
                t("后台正在批量识别，等它结束后再画框识别。",
                  "Batch recognition is running in the background; wait for "
                  "it to finish before using box identification."))
            return
        if self.assets is None:
            return
        from .rebox_dialog import ReboxDialog
        dlg = ReboxDialog(self.lib, self.win, self.ids[self.index], self)
        dlg.exec()

    def _confirm(self, record_id: int, code: str):
        self.lib.set_confirmed(record_id, code)
        _, recs = self.lib.photo_detail(self.ids[self.index])
        self.recs = recs
        self._render_records()
        self.win.library_changed.emit()

    def _set_main(self, record_id: int):
        self.lib.set_main_record(self.ids[self.index], record_id)
        _, recs = self.lib.photo_detail(self.ids[self.index])
        self.recs = recs
        self._render_records()
        self.win.library_changed.emit()

    def _pick_species(self, record_id: int):
        from .species_pick import SpeciesPickDialog
        dlg = SpeciesPickDialog(self.lib, t("改鸟种", "Change species"), self)
        if dlg.exec() and dlg.selected_code:
            self._confirm(record_id, dlg.selected_code)

    def _add_species(self):
        from .species_pick import SpeciesPickDialog
        dlg = SpeciesPickDialog(self.lib, t("标注鸟种", "Add species"), self)
        if dlg.exec() and dlg.selected_code:
            self.lib.add_manual_record(self.ids[self.index], dlg.selected_code)
            self._load()
            self.win.library_changed.emit()

    def _remove_photo(self):
        from PySide6.QtWidgets import QMessageBox
        from .last_usable import confirm_last_usable, show_blocked
        pid = self.ids[self.index]
        photo, _ = self.lib.photo_detail(pid)
        ok, confirmed = confirm_last_usable(
            self, self.lib, [pid], target="delete")
        if not ok:
            return
        if not confirmed:
            r = QMessageBox.question(
                self, t("从鸟迹移除", "Remove from BirdTrace"),
                t("从鸟迹移除这张照片？\n\n"
                  "原始照片文件不会被移动或删除，"
                  "只是鸟迹不再记录它（识别记录、鸟点挂载一并移除）。",
                  "Remove this photo from BirdTrace?\n\n"
                  "The original photo file is not moved or deleted; BirdTrace "
                  "simply stops tracking it (identification records and spot "
                  "links are removed too)."),
                QMessageBox.Yes | QMessageBox.No, defaultButton=QMessageBox.No)
            if r != QMessageBox.Yes:
                return
        res = self.lib.remove_photos_checked(
            [pid], confirmed_risks=confirmed)
        if not res.get("ok"):
            if res.get("blocked"):
                show_blocked(self, res.get("blocked"))
            else:
                try:
                    from .notify_popup import NotifyPopup
                    NotifyPopup.show(self, t(
                        f"移除失败：{res.get('error') or 'db_error'}"
                        "（未修改任何记录）",
                        f"Remove failed: {res.get('error') or 'db_error'} "
                        "(nothing changed)"), ms=5000)
                except Exception:
                    pass
            return
        self._note_pid = None
        self.ids.pop(self.index)
        if self.index >= len(self.ids):
            self.index = max(0, len(self.ids) - 1)
        self.win.library_changed.emit()
        if not self.ids:
            self.reject()
            return
        self._load()

    def _pick_spot(self):
        from .spot_dialog import SpotPickDialog
        dlg = SpotPickDialog(self.lib, self.photo, self)
        dlg.exec()
        if dlg.changed:
            self.win.library_changed.emit()
            self._load()

    def _share(self):
        from .share_dialog import ShareDialog
        dlg = ShareDialog(self.lib, self.win, self.ids[self.index])
        dlg.exec()

    # ---------- 导航 ----------
    def _prev(self):
        if self.index <= 0:
            return
        # P1-5: 切图前提交未回车备注; 用户取消拒绝保护确认时不切图
        if not self._commit_pending_note():
            return
        self.index -= 1
        self._load()

    def _next(self):
        if self.index >= len(self.ids) - 1:
            return
        if not self._commit_pending_note():
            return
        self.index += 1
        self._load()

def open_photo_viewer(lib, win, photo_id: int, ids: list[int], *,
                      owner=None, on_closed=None, viewer_cls=None):
    """打开/复用非模态 PhotoViewer（单实例；重复打开切换照片并置顶）。"""
    from .window_registry import get_window_registry
    from PySide6.QtWidgets import QWidget
    reg = get_window_registry()
    cls = viewer_cls or globals()["PhotoViewer"]
    if reg.has("photo_viewer"):
        existing = reg.get("photo_viewer")
        if hasattr(existing, "open_photo"):
            existing.open_photo(photo_id, ids)
        if on_closed is not None and hasattr(existing, "finished"):
            existing.finished.connect(lambda _r=0: on_closed())
        reg.present(existing)
        return existing
    dlg = cls(lib, win, photo_id, ids)
    if not isinstance(dlg, QWidget):
        # 兼容测试替身（非 QWidget stub 只实现 exec()）
        dlg.exec()
        return dlg
    if on_closed is not None:
        dlg.finished.connect(lambda _r=0: on_closed())
    return reg.open("photo_viewer", lambda: dlg, owner=owner or win,
                    category="A")
