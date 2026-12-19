# -*- coding: utf-8 -*-
"""临时识别页(主窗口侧栏「工具」组): 批量识别不在照片库里的照片。

与照片库识别同一条链路(常驻子进程 --recognize-worker, 协议与解码纯函数
见 app/core/temp_id.py / app/ai/recognize_sub), 但结果只在本次运行期间
留在内存里, 绝不写 photos/records, 照片也不导入——旧的单张对话框
(temp_id_dialog.py)保留, 这里是其批量版:

· 拖放/选图/粘贴(截图或路径文本)一次多张, 文件夹递归一层;
· 队列逐张发给常驻子进程(子进程一次一问一答), RAW 先线程解码;
· 左侧卡片网格(缩略图+状态角标), 右侧详情面板(大图带编号检测框可点
  切框 / 前5名概率条 / 文件信息 / 地区 / 操作按钮); 大图预览走 PIL 的
  EXIF 转正(temp_id.load_preview), 与识别子进程读图同口径——旋转照片
  的框才画得对, 缓存只留当前选中一张;
· 框选识别: 详情大图上拖拽框一只鸟, 走同一子进程的框识别协议(第5列),
  结果追加为 manual 记录; 轻拖(<8px)不触发识别并恢复界面; 同一张照片
  重渲染保持用户缩放(F2); 候选点选: 点概率条行选中候选, 复制/查看作用
  于选中候选;
· 键盘 ←/→/↑/↓ 移动选择, Delete 移除卡片, Ctrl+V 页面任意处粘贴,
  Esc 取消画框;
· 停止=清掉未开始的队列(在途结果照常显示); 结果不落库不写文件。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QProcess, QThread, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QGuiApplication,
                           QImage, QKeySequence, QPainter, QPainterPath,
                           QPen, QPixmap, QShortcut)
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFrame,
                               QGraphicsRectItem, QGraphicsSimpleTextItem,
                               QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QSizePolicy, QStackedWidget, QVBoxLayout,
                               QWidget)

from .. import theme
from ..core import regions
from ..core.temp_id import (ACCEPT_EXTS, RAW_EXTS, box_request_line,
                            collect_images, decode_raw, image_box,
                            load_preview, parse_response, region_param,
                            request_line, tmp_dir)
from ..i18n import sname, t
from ..theme.widgets import FlowLayout, PageHeader
from .viewer import ZoomableView

# 卡片尺寸(拖放条/详情面板的比例也按它对齐)
CARD_W = 176
THUMB_W, THUMB_H = CARD_W - 16, 106
# 预览大图最长边(内存: 8256×5504 的内嵌JPEG全量加载≈180MB, 降一档)
PREVIEW_MAX = 2200


def _pil_to_pixmap(im) -> QPixmap:
    """PIL RGB图→QPixmap(RGB888)。bytesPerLine必须显式给(=宽×3, PIL的
    raw RGB无行填充), 否则宽非4倍数时会错位/灰条; fromImage拷贝脱离
    Python bytes 的生命周期。"""
    if im is None:
        return QPixmap()
    w, h = im.size
    if w <= 0 or h <= 0:
        return QPixmap()
    data = im.tobytes("raw", "RGB")
    qimg = QImage(data, w, h, w * 3, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(qimg.copy())


def _badge_of(state: str) -> tuple[str, str]:
    """状态→(角标文案, 角标底色)。文案走t()现取(语言切换整窗重建后跟新)。"""
    color = {"queued": None, "decoding": "blue", "recognizing": "blue",
             "boxrec": "blue", "done": "green", "nobird": "orange",
             "failed": "red"}.get(state, None)
    txt = {"queued": t("排队中", "Queued"), "decoding": t("解码中", "Decoding"),
           "recognizing": t("识别中", "Working"),
           "boxrec": t("识别中", "Working"), "done": t("完成", "Done"),
           "nobird": t("无鸟", "No bird"), "failed": t("失败", "Failed")}.get(
        state, state)
    return txt, color


class _Item:
    """一张待识别/已识别的照片(结果只在内存, 不落库)。"""

    def __init__(self, path: Path):
        self.path = path            # 原始路径(打开文件位置/文件信息用)
        self.work = path            # 实际送识别的路径(RAW解码后=临时JPG)
        self.state = "queued"       # queued/decoding/recognizing/done/nobird/failed
        self.records: list = []     # 检测框记录(box/top5/confidence)
        self.error = ""
        self.region = ""            # 本次识别用的地区(请求行里的)
        self.pid = 0
        self.box_pending = False    # 在途的是框选识别请求(响应按追加处理)
        self.thumb: QPixmap | None = None
        # 预览缓存(单张): PIL+EXIF转正解码一次; 只给当前选中项保留
        # (select切走时置None), work变了(_preview_src不同)重解码
        self.preview: QPixmap | None = None
        self.img_wh: tuple[int, int] = (0, 0)   # 转正后原图宽高(画框换算用)
        self._preview_src = ""

    def load_thumb(self):
        """缩略图(懒加载, 只存卡片尺寸的小图省内存; RAW先占位)。
        走 load_preview(PIL+EXIF转正): 与详情预览同一口径——竖拍照片
        在卡片里也是正的, 不会和点开后的预览方向打架(R3-1)。"""
        src = self.work if self.state not in ("queued", "decoding") \
            else (self.path if self.path.suffix.lower() not in RAW_EXTS
                  else None)
        if src is None or not Path(src).is_file():
            return
        im, _ow, _oh = load_preview(src, max(THUMB_W * 2, THUMB_H * 2))
        pm = _pil_to_pixmap(im)
        if not pm.isNull():
            self.thumb = pm.scaled(
                round(THUMB_W * 2), round(THUMB_H * 2),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)

    def display_name(self, lib) -> str:
        """卡片主行文案: 有结果=鸟名, 否则文件名。"""
        if self.state == "done" and self.records:
            return _species_text(lib, self.records[0])
        return self.path.name

    def line2(self) -> str:
        """卡片副行文案: 置信度/状态说明。"""
        if self.state == "done" and self.records:
            pct = int(round(self.records[0].get("confidence", 0) * 100))
            txt = f"{pct}%"
            if len(self.records) > 1:
                txt += t(f" · {len(self.records)} 只", f" · {len(self.records)} birds")
            return txt
        if self.state == "nobird":
            return t("没有检测到鸟", "No bird detected")
        if self.state == "failed":
            return (self.error or t("识别失败", "Failed"))[:60]
        if self.state == "boxrec":
            return t("框选识别中…", "Recognizing box…")
        if self.state == "recognizing":
            return t("识别中…", "Recognizing…")
        if self.state == "decoding":
            return t("RAW 解码中…", "Decoding RAW…")
        return t("排队中…", "Queued…")


def _species_text(lib, rec: dict) -> str:
    """识别结果的展示名(中文模式=中文名, 英文模式=英文名)。"""
    code = rec.get("species_code", "")
    try:
        info = lib.species_info(code)
        if info:
            return sname(info["cn"], info["en"])
    except Exception:
        pass
    return code or "?"


class _RawDecodeThread(QThread):
    """RAW解码放子线程(rawpy解码期间界面不再整段冻结; 一次只有一张在解码)。"""
    done = Signal(object, object, str)   # item, 解码后路径|None, 错误(""/unsupported/消息)

    def __init__(self, item: _Item, tmp: Path, parent=None):
        super().__init__(parent)
        self.item = item
        self.tmp = tmp
        self._stop = False

    def stop(self):
        """协作停止：仅检查解码开始/结束边界（rawpy 单次解码本身无法中断）。"""
        self._stop = True

    def is_stop_requested(self) -> bool:
        return self._stop

    def run(self):
        if self._stop:
            return
        out, err = decode_raw(self.item.path, self.tmp)
        if self._stop:
            return
        self.done.emit(self.item, out, err or "")


class _Card(QWidget):
    """结果卡: 缩略图 + 状态角标 + 鸟名/文件名 + 置信度/状态行。"""

    def __init__(self, item: _Item, page: "TempIdPage"):
        super().__init__()
        self.item = item
        self.page = page
        self.setFixedSize(CARD_W, THUMB_H + 58)
        self.setCursor(Qt.PointingHandCursor)

    def refresh(self):
        self.item.load_thumb()
        self.update()

    def mousePressEvent(self, e):
        self.page.select(self.item)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        path = QPainterPath()
        path.addRoundedRect(r, 12, 12)
        p.setClipPath(path)
        p.fillRect(r, QColor(theme.CARD))
        # 缩略图(信纸式整图可见, 与照片网格同一规则)
        tr = QRectF(8, 8, THUMB_W, THUMB_H)
        p.fillRect(tr, QColor(theme.FILL))
        pm = self.item.thumb
        if pm is not None and not pm.isNull():
            p.drawPixmap(tr.toRect(), pm,
                         pm.rect())
        # 状态角标(右上)
        txt, color = _badge_of(self.item.state)
        if color is None:
            color = theme.LABEL_2
        elif color == "blue":
            color = theme.BLUE
        elif color == "green":
            color = theme.GREEN
        elif color == "orange":
            color = theme.ORANGE
        else:
            color = theme.RED
        f = QFont(self.font())
        f.setPointSize(10)
        f.setBold(True)
        p.setFont(f)
        bw = p.fontMetrics().horizontalAdvance(txt) + 14
        bh = max(18, QFontMetrics(f).height() + 6)
        pr = QPainterPath()
        pr.addRoundedRect(QRectF(8 + THUMB_W - bw - 4, 12, bw, bh), bh / 2, bh / 2)
        p.setPen(QPen(QColor(theme.CARD), 0))
        p.setBrush(QColor(color))
        p.drawPath(pr)
        p.setPen(QColor("white"))
        p.drawText(QRectF(8 + THUMB_W - bw - 4, 12, bw, bh), Qt.AlignCenter, txt)
        # 主行: 鸟名(有结果)/文件名(其余)
        y = 8 + THUMB_H + 8
        f2 = QFont(self.font())
        f2.setPointSize(12)
        f2.setBold(True)
        p.setFont(f2)
        fm = QFontMetrics(f2)
        name = fm.elidedText(self.item.display_name(self.page.lib),
                             Qt.TextElideMode.ElideMiddle, self.width() - 16)
        p.setPen(QColor(theme.LABEL))
        p.drawText(QRectF(8, y, self.width() - 16, fm.height()),
                   Qt.AlignVCenter | Qt.AlignHCenter, name)
        # 副行: 置信度/状态
        y += fm.height() + 2
        f3 = QFont(self.font())
        f3.setPointSize(11)
        p.setFont(f3)
        fm3 = QFontMetrics(f3)
        sub = fm3.elidedText(self.item.line2(),
                             Qt.TextElideMode.ElideRight, self.width() - 16)
        pen_c = theme.LABEL_2
        if self.item.state == "failed":
            pen_c = theme.RED
        elif self.item.state == "nobird":
            pen_c = theme.ORANGE
        p.setPen(QColor(pen_c))
        p.drawText(QRectF(8, y, self.width() - 16, fm3.height()),
                   Qt.AlignVCenter | Qt.AlignHCenter, sub)
        p.end()
        # 选中描边(裁剪外重画, 不被圆角裁掉)
        if self.page._sel is self.item:
            p2 = QPainter(self)
            p2.setRenderHint(QPainter.Antialiasing)
            p2.setPen(QPen(QColor(theme.BLUE), 2))
            p2.setBrush(Qt.BrushStyle.NoBrush)
            p2.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), 12, 12)
            p2.end()


class _BoxView(ZoomableView):
    """带编号检测框的大图预览: 点框切换选中框(详情面板前5名随之切换)。

    编号标签与框线按"屏幕恒定大小"绘制: 文字10.5pt粗体(逻辑高约13px)、
    框线恒2逻辑px、命中容差6逻辑px——不随图像分辨率/窗口大小/滚轮缩放
    变化。做法: 标签图形项按 1/视图缩放 setScale(场景单位=逻辑px/s),
    框线笔宽=2/s; 每次 set_annotated/fit/_zoom_by/wheelEvent/
    resizeEvent/showEvent 后 _relabel() 重算(变换无效或未显示时跳过)。
    """
    box_clicked = Signal(int)
    draw_ended = Signal()       # 画框松手(无论是否触发回调; 轻拖恢复UI用)

    _TEXT_PT = 10.0      # 编号文字(10pt粗体, YaHei下行高≈16逻辑px ∈ [12,18])
    _PEN_W = 2.0         # 框线逻辑宽(屏幕像素)
    _HIT_PAD = 6.0       # 点击命中容差(逻辑px)
    _PAD = 3.0           # 底色块内边距(逻辑px)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._box_rects: list[QRectF] = []
        self._box_items: list = []      # (框线item, 框scene rect, 序号)
        self._label_items: list = []    # (文字item, 底色item, 框scene rect)
        self._pm_w = 1.0
        self._pm_h = 1.0
        self._sel_box = 0

    # ---- 标签/框线: 屏幕恒定大小 ----
    def _label_font(self) -> QFont:
        f = QFont(self.font())          # 从控件字体起手(别用空QFont)
        f.setPointSizeF(self._TEXT_PT)
        f.setBold(True)
        return f

    def _scale(self) -> float:
        """视图缩放(变换无效返回0, 调用方跳过重算)。"""
        return self.transform().m11() if self.transform().isAffine() else 0.0

    def set_annotated(self, pm: QPixmap, records: list, sel_box: int,
                      k: float = 1.0, refit: bool = True):
        """设置预览图与检测框记录。records 的 box 是原图像素坐标(EXIF转正
        后的坐标系), k=预览宽/原图宽——框坐标先乘k换算到预览坐标系再画
        (_box_rects 存预览坐标, 点击命中沿用); 预览未缩小时 k=1 行为与旧版
        一致。rec["manual"]=True 的手工框: 未选中时框线/编号底色用
        theme.BLUE(自动框未选中=红)。

        refit=False: 同一张照片重渲染(点框/点候选/画框后), 保持用户的
        滚轮缩放与平移——只换pixmap/重画框项并_relabel; refit=True(换了
        照片或首次渲染): 重新适配整图(与旧版一致)。双击复位/窗口拉伸
        跟随的既有行为不受影响。"""
        self._sel_box = sel_box
        self._pm_w, self._pm_h = float(pm.width()), float(pm.height())
        for it in list(self._scene.items()):
            if it is not self._item:
                self._scene.removeItem(it)
        self._box_items = []
        self._label_items = []
        self._box_rects = []
        self._item.setPixmap(pm)
        self._scene.setSceneRect(QRectF(pm.rect()))
        if refit:
            self._need_fit = True
            self._user_zoomed = False
            self._fit_if_ready()
        kk = float(k) if k and float(k) > 0 else 1.0
        col_sel = QColor("#12B76A")
        col_hit = QColor("#E5484D")
        col_man = QColor(theme.BLUE)
        for i, rec in enumerate(records):
            box = rec.get("box")
            if not box or len(box) != 4:
                continue
            manual = bool(rec.get("manual"))
            r = QRectF(float(box[0]) * kk, float(box[1]) * kk,
                       float(box[2] - box[0]) * kk,
                       float(box[3] - box[1]) * kk)
            self._box_rects.append(r)
            ri = QGraphicsRectItem(r)
            ri.setBrush(Qt.BrushStyle.NoBrush)
            self._scene.addItem(ri)
            self._box_items.append([ri, r, i, manual])
            ti = QGraphicsSimpleTextItem(f"#{i + 1}")
            ti.setFont(self._label_font())
            ti.setBrush(QColor("white"))
            self._scene.addItem(ti)
            bg = QGraphicsRectItem(QRectF(0, 0, 1, 1))
            bg.setPen(QPen(Qt.PenStyle.NoPen))
            bg.setBrush(col_sel if i == sel_box
                        else (col_man if manual else col_hit))
            self._scene.addItem(bg)
            ti.setZValue(2)      # 文字必须压住同层的底色块(插入序在bg前)
            bg.setZValue(1)
            self._label_items.append([ti, bg, r, manual])
        self._relabel()

    def _relabel(self):
        """按当前视图缩放重算: 标签保持屏幕恒定大小、位置规则(框左上角
        上方→上方放不下进框内上沿→右侧贴右)、框线恒2逻辑px。"""
        s = self._scale()
        if s <= 0 or not self.isVisible():
            return      # 构造期视口是占位大小/未显示: 等showEvent再算
        k = 1.0 / s     # 场景单位 = 逻辑px * k
        pen_w = self._PEN_W * k
        f = self._label_font()
        fm = QFontMetrics(f)
        th = float(fm.height())
        pad = self._PAD * k
        col_sel = QColor("#12B76A")
        col_hit = QColor("#E5484D")
        col_man = QColor(theme.BLUE)
        # 框线: widthF * m11 == 2(±0.3)
        for ri, r, i, man in self._box_items:
            ri.setPen(QPen(col_sel if i == self._sel_box
                           else (col_man if man else col_hit), pen_w))
        for ti, bi, r, man in self._label_items:
            tw = float(fm.horizontalAdvance(ti.text()))
            bg_w = (tw + self._PAD * 2.0) * k
            bg_h = (th + self._PAD * 2.0) * k
            ti.setFont(f)
            ti.setScale(k)
            bx = r.left()
            if bx + bg_w > self._pm_w:          # 右侧放不下: 贴右
                bx = max(0.0, self._pm_w - bg_w)
            by = r.top() - bg_h                  # 默认框左上角上方
            if by < 0:                           # 上方放不下: 框内上沿
                by = r.top()
            bi.setRect(QRectF(0, 0, bg_w, bg_h))
            bi.setPos(bx, by)
            ti.setPos(bx + pad, by + pad)

    def fit(self):
        super().fit()
        self._relabel()

    def _zoom_by(self, factor: float):
        super()._zoom_by(factor)
        self._relabel()

    def wheelEvent(self, e):
        super().wheelEvent(e)
        self._relabel()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relabel()

    def showEvent(self, e):
        super().showEvent(e)
        self._relabel()

    def mousePressEvent(self, ev):
        if self.drawing():
            super().mousePressEvent(ev)   # 画框中: 不做框命中(框内也能起笔)
            return
        pos = self.mapToScene(ev.position().toPoint())
        s = self._scale()
        pad = self._HIT_PAD / s if s > 0 else self._HIT_PAD   # 逻辑px→场景
        for i, r in enumerate(self._box_rects):
            if r.adjusted(-pad, -pad, pad, pad).contains(pos):
                self.box_clicked.emit(i)
                return      # 命中框: 不进入拖拽平移
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):
        was_drawing = self.drawing()
        super().mouseReleaseEvent(ev)     # ZoomableView结束画框(可能带回调)
        if was_drawing and not self.drawing():
            # 松手结束画框。回调是否触发(框≥8px)由页面按状态判断:
            # 轻拖(<8px)被忽略时界面不能卡在画框提示态(F3)
            self.draw_ended.emit()

    def label_viewport_rect(self, idx: int = 0):
        """第idx个编号标签映射到视口后的包围盒(逻辑px, 供验证断言)。"""
        ti = self._label_items[idx][0]
        return self.mapFromScene(ti.mapRectToScene(ti.boundingRect())) \
            .boundingRect()


class _ProbBar(QWidget):
    """前5名单行的概率条(自绘: 轨道+蓝色填充+百分比文字)。

    候选点选: 点击整行发出 clicked(0起的行号), 页面据此切换选中候选;
    选中行=左侧3px蓝色竖条+名称加粗+序号用主题蓝。"""

    clicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(22)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(t("点击选中；复制与查看用选中的这条",
                          "Click to select; copy and view act on the "
                          "selected row"))
        # 防御: 没调set_data就被设为可见时paintEvent不炸(正常流程走不到)
        self.rank = 0
        self.name = ""
        self.prob = 0.0
        self.label = ""
        self._selected = False

    def set_data(self, rank: int, name: str, prob: float):
        self.rank = rank
        self.name = name
        self.prob = max(0.0, min(1.0, float(prob)))
        self.label = f"{rank}  {name}"
        self.update()

    def set_selected(self, on: bool):
        """切换选中态(状态变化才重绘, 换卡片整组刷新时不出多余重绘)。"""
        on = bool(on)
        if self._selected != on:
            self._selected = on
            self.update()

    @property
    def selected(self) -> bool:
        """本行是否为选中候选(只读)。"""
        return self._selected

    def mousePressEvent(self, e):
        self.clicked.emit(self.rank - 1)    # rank从1起 → 行号0起
        super().mousePressEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont(self.font())
        f.setPointSize(12)
        f.setBold(self._selected)           # 选中行名称加粗
        p.setFont(f)
        fm = QFontMetrics(f)
        rank_w = 20   # 序号列固定20px, 名字紧跟其后(不空一大段)
        # 一行四段: 序号 | 名称(最多50%宽, 超宽省略) | 概率条 | 百分比
        pct_w = 36
        avail = max(0, self.width() - rank_w - pct_w - 12)
        name_w = min(avail // 2,
                     fm.horizontalAdvance(self.name) + 8)
        nm = fm.elidedText(self.name, Qt.TextElideMode.ElideRight,
                           max(0, name_w))
        rx = 0.0
        if self._selected:
            # 选中行: 左侧3px蓝色竖条, 序号右移让位并用主题蓝
            rx = 6.0
            p.setPen(QPen(QColor(theme.BLUE), 0))
            p.setBrush(QColor(theme.BLUE))
            p.drawRoundedRect(QRectF(0, 2, 3, self.height() - 4), 1.5, 1.5)
        p.setPen(QColor(theme.BLUE if self._selected else theme.LABEL_2))
        p.drawText(QRectF(rx, 0, rank_w - 4, self.height()),
                   Qt.AlignVCenter | Qt.AlignLeft, str(self.rank))
        p.setPen(QColor(theme.LABEL))
        p.drawText(QRectF(rank_w, 0, name_w, self.height()),
                   Qt.AlignVCenter | Qt.AlignLeft, nm)
        # 概率条(紧跟名称之后, 不与文字重叠)
        bar_x0 = rank_w + name_w + 8
        bar_x = self.width() - pct_w
        bar_w = max(24, bar_x - bar_x0 - 4)
        track = QRectF(bar_x0, (self.height() - 8) / 2, bar_w, 8)
        path = QPainterPath()
        path.addRoundedRect(track, 4, 4)
        p.setPen(QPen(QColor(theme.SEP), 0))
        p.setBrush(QColor(theme.FILL))
        p.drawPath(path)
        if self.prob > 0:
            fill = QRectF(track.x(), track.y(),
                          track.width() * self.prob, track.height())
            fp = QPainterPath()
            fp.addRoundedRect(fill, 4, 4)
            p.setPen(QPen(QColor(theme.BLUE), 0))
            p.setBrush(QColor(theme.BLUE))
            p.drawPath(fp)
        # 百分比
        p.setPen(QColor(theme.LABEL_2))
        f2 = QFont(self.font())
        f2.setPointSize(11)
        p.setFont(f2)
        p.drawText(QRectF(bar_x + 2, 0, 38, self.height()),
                   Qt.AlignVCenter | Qt.AlignLeft,
                   f"{int(round(self.prob * 100))}")
        p.end()


class _ElideMiddleLabel(QLabel):
    """路径标签: 中间省略(文件名保两端), 点击复制完整路径。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored,
                           QSizePolicy.Policy.Preferred)
        self.setCursor(Qt.PointingHandCursor)

    def set_path(self, path: str):
        self._full = path
        self.setToolTip(t(f"{path}\n(点击复制路径)",
                          f"{path}\n(click to copy the path)"))
        self.update()

    def mousePressEvent(self, e):
        QGuiApplication.clipboard().setText(self._full)
        self.setToolTip(t(f"{self._full}\n(已复制 ✓)",
                          f"{self._full}\n(copied ✓)"))
        super().mousePressEvent(e)

    def paintEvent(self, e):
        from PySide6.QtGui import QPainter as _QP
        fm = QFontMetrics(self.font())
        txt = fm.elidedText(self._full, Qt.TextElideMode.ElideMiddle,
                            max(0, self.width()))
        p = _QP(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(self.rect(),
                   int(Qt.AlignVCenter | Qt.AlignLeft), txt)
        p.end()


class TempIdPage(QWidget):
    """临时识别批量页: 队列+常驻worker(QProcess), 结果不落库。"""

    def __init__(self, lib, win):
        super().__init__()
        self.lib = lib
        self.win = win
        self._items: list[_Item] = []
        self._sel: _Item | None = None
        self._sel_box = 0
        self._sel_cand = 0                  # 选中的候选行(0起, 候选点选)
        self._cur: _Item | None = None      # 在途(解码中/识别中)的那张
        self._box_queue: list[tuple[_Item, tuple]] = []   # 等发的框选请求
        self._preview_k = 1.0               # 预览宽/原图宽(详情渲染时更新)
        self._img_wh = (0, 0)               # 原图宽高(画框换算/clamp用)
        self._last_detail_item: _Item | None = None   # 上次渲染详情的那张
        self._last_preview_src = ""         # (F2)同张同src重渲染→保持缩放
        self._box_hint = ""                 # 框选提示(渲染时应用, 粘到清除点)
        self._proc: QProcess | None = None
        self._buf = ""
        self._pid = 0
        self._pending_line: bytes | None = None
        self._decode_thread: _RawDecodeThread | None = None
        self._decode_all: list[_RawDecodeThread] = []   # 含被取代的旧解码线程
        self._card_widgets: list[_Card] = []
        self._paste_n = 0
        self._applied_region = ""   # 本页当前生效的识别地区(T7, 不写回设置)
        self._tmp = tmp_dir()
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self._build_ui()
        self._build_shortcuts()
        self._sync_empty()

    # ---------- UI ----------
    def _build_ui(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(28, 24, 28, 16)
        v.setSpacing(12)
        v.addWidget(PageHeader(
            t("临时识别", "Quick ID"),
            t("识别不在照片库里的照片，结果不会写进照片库",
              "Identify photos that are not in the library; results are "
              "never written to it")))

        self.body = QStackedWidget()
        v.addWidget(self.body, 1)
        self.body.addWidget(self._build_empty())
        self.body.addWidget(self._build_work())

    def _build_empty(self) -> QWidget:
        """空状态: 居中虚线大投放框(带选择/粘贴按钮, 整框可点) + 两句说明。"""
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.addStretch(2)
        wrap = QHBoxLayout()
        wrap.addStretch(1)
        self.big_drop = _DropTarget(
            "⌗",
            t("把照片拖到这里（可一次多张，支持 JPG/PNG/RAW）",
              "Drop photos here (multiple at once; "
              "JPG/PNG/RAW supported)"), big=True)
        self.big_drop.page = self
        self.big_drop.click_cb = self._pick_files   # 整框可点=开文件对话框
        b_file, b_clip = self._source_buttons(primary=True)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch(1)
        row.addWidget(b_file)
        row.addWidget(b_clip)
        row.addStretch(1)
        self.big_drop.lay.addSpacing(6)
        self.big_drop.lay.addLayout(row)
        wrap.addWidget(self.big_drop)
        wrap.addStretch(1)
        lay.addLayout(wrap)
        lay.addSpacing(16)
        hint1 = QLabel(t("粘贴截图、拖入或选择照片",
                         "Paste a screenshot, drop, or choose photos"))
        hint2 = QLabel(t("识别走和照片库同一条本地链路，照片不会被导入",
                         "Recognition uses the same local pipeline as the "
                         "library — photos are not imported"))
        for lb in (hint1, hint2):
            lb.setAlignment(Qt.AlignCenter)
            theme.set_inline_style(lb, f"color:{theme.LABEL_2};font-size:{theme.fpx(13)}px;"
                             "background:transparent;")
        lay.addWidget(hint1)
        lay.addWidget(hint2)
        lay.addStretch(3)
        return host

    def _build_work(self) -> QWidget:
        """有结果后的工作态: 顶部投放条 + 卡片列表 | 详情面板 + 底部状态。"""
        host = QWidget()
        v = QVBoxLayout(host)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)

        self.drop_bar = _DropTarget(
            "⌗",
            # 短提示: 长句在EN下会被地区选择挤到省略(T8a); 长句只在空状态大框
            t("把照片拖到这里", "Drop photos here"))
        self.drop_bar.page = self
        bar = QHBoxLayout(self.drop_bar)
        bar.setContentsMargins(12, 8, 8, 8)
        bar.setSpacing(8)
        ic = QLabel("⌗")
        theme.set_inline_style(ic, f"color:{theme.LABEL_2};font-size:{theme.fpx(18)}px;"
                         "background:transparent;")
        bar.addWidget(ic)
        self.drop_lab = QLabel(self.drop_bar.hint)
        theme.set_inline_style(self.drop_lab, f"color:{theme.LABEL_2};font-size:{theme.fpx(13)}px;"
                                    "background:transparent;")
        # 可压缩(挤了省略号让位给地区选择, 保证投放条一行放得下)
        self.drop_lab.setSizePolicy(QSizePolicy.Policy.Ignored,
                                    QSizePolicy.Policy.Preferred)
        bar.addWidget(self.drop_lab, 1)
        # 识别地区选择(T7): 本页临时选择, 初始=设置的default_region,
        # 不写回设置。外地照片最常见——默认地区会把省外鸟种整条丢掉
        reg_lab = QLabel(t("识别地区", "Region"))
        theme.set_inline_style(reg_lab, f"color:{theme.LABEL_2};font-size:{theme.fpx(13)}px;"
                              "background:transparent;")
        bar.addWidget(reg_lab)
        self.region_country = QComboBox()
        self.region_sub = QComboBox()
        self.region_country.setMinimumWidth(88)
        self.region_sub.setMinimumWidth(96)
        # sizeHint别跟着最长国家名走(EN最长国名≈370px, 150%下会把投放条
        # 撑爆、提示被挤没): hint按最短内容长度取, 关闭态长名自动裁剪,
        # 弹出的完整列表不受影响
        self.region_country.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.region_sub.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.region_country.setMinimumContentsLength(6)
        self.region_sub.setMinimumContentsLength(6)
        self.region_country.setCursor(Qt.PointingHandCursor)
        self.region_sub.setCursor(Qt.PointingHandCursor)
        # activated=只在用户手选时发: 程序装填(_load_regions)不触发,
        # 不会把初始值误当成"用户改了地区"
        self.region_country.activated.connect(self._country_changed)
        self.region_country.activated.connect(self._on_region_picked)
        self.region_sub.activated.connect(self._on_region_picked)
        bar.addWidget(self.region_country)
        bar.addWidget(self.region_sub)
        b_file, b_clip = self._source_buttons()
        bar.addWidget(b_file)
        bar.addWidget(b_clip)
        self._load_regions()
        v.addWidget(self.drop_bar)

        mid = QHBoxLayout()
        mid.setSpacing(12)
        mid.addWidget(self._build_cards(), 58)
        mid.addWidget(self._build_detail(), 42)
        v.addLayout(mid, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.status_lab = QLabel("")
        self.status_lab.setObjectName("Hint")
        bottom.addWidget(self.status_lab, 1)
        self.stop_btn = QPushButton(t("停止", "Stop"))
        self.stop_btn.setObjectName("Danger")
        self.stop_btn.setCursor(Qt.PointingHandCursor)
        self.stop_btn.clicked.connect(self._stop_queue)
        bottom.addWidget(self.stop_btn)
        self.clear_btn = QPushButton(t("清空全部", "Clear all"))
        self.clear_btn.setObjectName("Danger")
        self.clear_btn.setCursor(Qt.PointingHandCursor)
        self.clear_btn.clicked.connect(self._clear_all)
        bottom.addWidget(self.clear_btn)
        v.addLayout(bottom)
        self._update_buttons()
        return host

    def _source_buttons(self, primary: bool = False):
        """「选择照片…」+「粘贴截图」一对按钮(空状态大框与工作态投放条
        共用同一构造, 文案/图标/行为一致)。primary=True 时选择照片为主按钮。"""
        from ..theme import icons
        has_ic = icons.available()
        b_file = QPushButton(t("选择照片…", "Choose photos…") if has_ic
                             else t("🖼️ 选择照片…", "🖼️ Choose photos…"))
        icons.set_icon(b_file, "photo", None, 16)
        b_file.setCursor(Qt.PointingHandCursor)
        if primary:
            b_file.setObjectName("Primary")
        b_file.clicked.connect(self._pick_files)
        b_clip = QPushButton(t("粘贴截图", "Paste screenshot") if has_ic
                             else t("📋 粘贴截图", "📋 Paste screenshot"))
        icons.set_icon(b_clip, "copy", None, 16)
        b_clip.setCursor(Qt.PointingHandCursor)
        b_clip.clicked.connect(self._paste)
        # 存属性: 验证断言投放条一行时定位末位按钮用(工作态构造在最后)
        self.b_file = b_file
        self.b_clip = b_clip
        return b_file, b_clip

    def _build_cards(self) -> QWidget:
        """左: 卡片网格(可滚动)。"""
        self.cards_scroll = QScrollArea()
        self.cards_scroll.setWidgetResizable(True)
        self.cards_scroll.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        self.cards_lay = FlowLayout(host, spacing=10, compact_hint=False)
        self.cards_scroll.setWidget(host)
        return self.cards_scroll

    def _build_detail(self) -> QWidget:
        """右: 详情面板(始终显示当前选中卡片)。

        面板整体套一层无边框QScrollArea(横向不滚): 高度足够时没有滚动条
        (预览stretch=1照常吃掉剩余高度), 窗口矮(1366×768开125%缩放约
        614逻辑高)时面板内部可滚——底部两行按钮永远能滚到, 不会像原先
        那样被硬裁出可视区(主窗口最小860×540, 面板5行候选时最小高>600)。"""
        self.detail_stack = QStackedWidget()
        # 空态: 未选中
        empty = QWidget()
        ev = QVBoxLayout(empty)
        ev.addStretch(1)
        e_lab = QLabel(t("识别后在左侧选一张照片，这里显示大图、"
                         "前5名候选与文件信息",
                         "Pick a photo on the left to see the large "
                         "preview, top-5 candidates and file info"))
        e_lab.setWordWrap(True)
        e_lab.setAlignment(Qt.AlignCenter)
        theme.set_inline_style(e_lab, f"color:{theme.LABEL_2};font-size:{theme.fpx(13)}px;"
                            "background:transparent;")
        ev.addWidget(e_lab)
        ev.addStretch(1)
        self.detail_stack.addWidget(empty)

        panel = QWidget()
        self.detail_panel = panel     # 验收断言用: 面板底边=按钮行底边的界
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(8)
        self.view = _BoxView()
        self.view.setMinimumHeight(200)   # 竖图时更高: 预览吃掉剩余高度
        self.view.box_clicked.connect(self._on_box_clicked)
        self.view.draw_ended.connect(self._on_draw_ended)
        # 预览stretch=1吃掉全部剩余高度; 候选/文件信息/按钮按自然高度
        # 排在下方——不再给候选区留固定比例的空白, 5行候选也不会把底部
        # 按钮挤出面板(1280×820 100%/150%实测, 见verify_temp_id_page)
        pv.addWidget(self.view, 1)

        self.top5_box = QWidget()
        t5 = QVBoxLayout(self.top5_box)
        t5.setContentsMargins(0, 0, 0, 0)
        t5.setSpacing(2)
        self.top5_title = QLabel(t("识别结果（前 5 名）", "Top 5 candidates"))
        theme.set_inline_style(self.top5_title,
            f"color:{theme.LABEL};font-size:{theme.fpx(13)}px;font-weight:700;"
            "background:transparent;")
        t5.addWidget(self.top5_title)
        self.prob_rows: list[_ProbBar] = []
        for _i in range(5):
            row = _ProbBar()
            row.clicked.connect(self._on_cand_clicked)
            row.setVisible(False)   # 最多5行, 没有数据不占位
            self.prob_rows.append(row)
            t5.addWidget(row)
        pv.addWidget(self.top5_box)

        info = QVBoxLayout()
        info.setSpacing(2)
        self.f_name = QLabel("")
        theme.set_inline_style(self.f_name, f"color:{theme.LABEL};font-size:{theme.fpx(13)}px;"
                                  "font-weight:600;background:transparent;")
        self.f_path = _ElideMiddleLabel()
        theme.set_inline_style(self.f_path, f"color:{theme.LABEL_2};font-size:{theme.fpx(12)}px;"
                                  "background:transparent;")
        self.f_region = QLabel("")
        theme.set_inline_style(self.f_region, f"color:{theme.LABEL_2};font-size:{theme.fpx(12)}px;"
                                    "background:transparent;")
        info.addWidget(self.f_name)
        info.addWidget(self.f_path)
        info.addWidget(self.f_region)
        pv.addLayout(info)

        btns = QWidget()
        flow = FlowLayout(btns, spacing=8, compact_hint=True)
        # 框选识别=按钮行第一位(在详情大图上拖框补识别, 见 _start_box_draw)
        self.b_box = QPushButton(t("框选识别", "Box && recognize"))
        self.b_copy_name = QPushButton(t("复制鸟名", "Copy name"))
        self.b_copy_sci = QPushButton(t("复制学名", "Copy sci name"))
        self.b_reveal = QPushButton(t("打开文件位置", "Reveal in folder"))
        self.b_species = QPushButton(t("在鸟种库中查看", "View in Species"))
        self.b_remove = QPushButton(t("移除这条", "Remove"))
        self.b_remove.setObjectName("Danger")
        for b in (self.b_box, self.b_copy_name, self.b_copy_sci,
                  self.b_reveal, self.b_species, self.b_remove):
            b.setCursor(Qt.PointingHandCursor)
            flow.addWidget(b)
        self.b_box.clicked.connect(self._start_box_draw)
        self.b_copy_name.clicked.connect(self._copy_name)
        self.b_copy_sci.clicked.connect(self._copy_sci)
        self.b_reveal.clicked.connect(self._reveal)
        self.b_species.clicked.connect(self._open_in_species)
        self.b_remove.clicked.connect(self._remove_current)
        pv.addWidget(btns)
        self.detail_stack.addWidget(panel)
        # 无边框滚动壳(T5): 高度够→无滚动条; 窗口矮→面板内部可滚
        self.detail_scroll = QScrollArea()
        self.detail_scroll.setWidgetResizable(True)
        self.detail_scroll.setFrameShape(QFrame.NoFrame)
        self.detail_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.detail_scroll.setWidget(self.detail_stack)
        return self.detail_scroll

    def _build_shortcuts(self):
        """页面内快捷键: ←/→/↑/↓ 移动选择, Delete 移除, Ctrl+V 粘贴,
        Esc 取消画框(仅画框中)。WidgetWithChildren=焦点在页内才生效,
        不干扰其他页面。"""
        for seq, fn in ((QKeySequence.MoveToNextChar, lambda: self._move(1)),
                        (QKeySequence.MoveToPreviousChar, lambda: self._move(-1)),
                        (QKeySequence.MoveToNextLine, lambda: self._move(1)),
                        (QKeySequence.MoveToPreviousLine, lambda: self._move(-1)),
                        (QKeySequence.Delete, self._remove_current),
                        (QKeySequence.Paste, self._paste)):
            sc = QShortcut(seq, self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)
        sc = QShortcut(QKeySequence("Esc"), self)
        sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc.activated.connect(self._on_esc)

    # ---------- 数据入口 ----------
    def add_paths(self, paths):
        """批量入口: 文件/文件夹(递归一层)→队列尾。拖放/选图/粘贴路径共用。"""
        files = collect_images(paths)
        if not files:
            return 0
        for f in files:
            self._items.append(_Item(f))
        self._sync_empty()
        self._rebuild_cards()
        if self._sel is None:
            self.select(self._items[0])
        self._pump()
        return len(files)

    def _pick_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, t("选择照片", "Choose photos"), "",
            t("图片文件 (*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff "
              "*.arw *.cr2 *.cr3 *.nef *.raf *.orf *.rw2 *.dng *.pef *.srw)",
              "Images (*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff "
              "*.arw *.cr2 *.cr3 *.nef *.raf *.orf *.rw2 *.dng *.pef *.srw)"))
        if files:
            self.add_paths(files)

    def _paste(self):
        """Ctrl+V / 粘贴截图按钮: 剪贴板有图→贴图; 是路径文本→按路径识别。"""
        img = QGuiApplication.clipboard().image()
        if not img.isNull():
            self._paste_n += 1
            path = self._tmp / f"clipboard_{self._paste_n}.jpg"
            img.save(str(path), "JPG", 92)
            self.add_paths([path])
            return
        text = (QGuiApplication.clipboard().text() or "").strip()
        if not text:
            return
        paths = []
        for raw in text.replace('"', "").splitlines():
            raw = raw.strip()
            if raw:
                paths.append(Path(raw))
        if paths:
            self.add_paths(paths)

    # ---------- 识别地区(T7: 本页临时选择, 不写回设置) ----------
    def _load_regions(self):
        """装填国家/省级下拉(与导入页同一套regions数据与联动逻辑)。
        初始值=设置里的default_region; 之后页内改动不写回。"""
        tree = regions.build_tree()
        self._region_tree = tree
        saved = self.lib.get_setting("default_region", "GLOBAL") or "GLOBAL"
        self.region_country.blockSignals(True)
        self.region_country.clear()
        self.region_country.addItem(tree["global_name"], "GLOBAL")
        for c in tree["countries"]:
            self.region_country.addItem(c["name"], c["id"])
        country_id = saved.split("-")[0] \
            if saved not in ("GLOBAL", "") and "-" in saved else saved
        self.region_country.setCurrentIndex(
            max(0, self.region_country.findData(country_id)))
        self.region_country.blockSignals(False)
        self._country_changed()
        if country_id != saved:
            i = self.region_sub.findData(saved)
            if i > 0:
                self.region_sub.setCurrentIndex(i)
        self._applied_region = region_param(saved)

    def _country_changed(self, *_):
        """国家→省级联动(照导入页): 有省级列表加「整个X」(data=国家id)
        并启用; 无省级(含全球)禁用。装填期已blockSignals, 不触发重排。"""
        cid = self.region_country.currentData()
        country = next((c for c in self._region_tree["countries"]
                        if c["id"] == cid), None)
        self.region_sub.blockSignals(True)
        self.region_sub.clear()
        if country and country["subs"]:
            self.region_sub.addItem(
                t(f"整个{country['name']}", f"Entire {country['name']}"),
                country["id"])
            for s in country["subs"]:
                self.region_sub.addItem(s["name"], s["id"])
            self.region_sub.setEnabled(True)
            self.region_sub.setVisible(True)
        else:
            # 全球/无省级: 禁用且隐藏(不留一个空灰框, T8b)
            self.region_sub.setEnabled(False)
            self.region_sub.setVisible(False)
        self.region_sub.blockSignals(False)

    def current_region(self) -> str:
        """本页当前选择的地区(全球→GLOBAL, 国家有省级→「整个X」=国家id)。"""
        cid = self.region_country.currentData() or "GLOBAL"
        if self.region_sub.isEnabled() and self.region_sub.currentData():
            return self.region_sub.currentData()
        return cid

    def _on_region_picked(self, *_):
        """用户改地区: 记住本页选择; 已有照片→全部清空结果重新排队
        (没有照片时只记住选择)。迟到响应/解码按过期pid与代次丢弃。"""
        new_region = region_param(self.current_region())
        if new_region == self._applied_region:
            return
        self._applied_region = new_region
        self._requeue_all()

    def _requeue_all(self):
        """按新地区把全部照片清空结果重新排队(结果只在内存, 代价小)。
        在途那张作废: 迟到响应按pid过期丢弃, 迟到解码结果按线程代次丢弃
        ——不卡死、不重复排队。"""
        if not self._items:
            return
        self._cancel_box_draw()
        for it in self._items:
            it.state = "queued"
            it.records = []
            it.error = ""
            it.pid = 0
            it.box_pending = False   # 在途框选请求同样作废(响应按过期丢弃)
            # it.work保留: RAW已解码的临时JPG仍有效, 未解码的_pump会重解
        self._box_queue = []   # 等发的框选请求一并作废
        self._cur = None       # 在途响应到达时按过期pid丢弃
        self._sel_box = 0
        self._sel_cand = 0
        self._box_hint = ""
        self._rebuild_cards()
        if self._sel is not None:
            self._render_detail()
        self._refresh_counts()
        self._pump()

    # ---------- 队列 ----------
    def _pump(self):
        """出队下一张(一次只有一张在途; 子进程一问一答)。
        框选识别请求优先: 用户刚画的框排在整图批量队列前面。"""
        while self._cur is None and self._box_queue:
            it, box = self._box_queue.pop(0)
            if it not in self._items or it.state not in ("done", "nobird"):
                continue      # 已移除/被重排: 丢弃
            self._send_box(it, box)
            return
        if self._cur is not None:
            return
        nxt = next((it for it in self._items if it.state == "queued"), None)
        if nxt is None:
            self._update_buttons()
            return
        self._cur = nxt
        if nxt.path.suffix.lower() in RAW_EXTS:
            nxt.state = "decoding"
            self._refresh_card(nxt)
            self._decode_thread = _RawDecodeThread(nxt, self._tmp, self)
            self._decode_all.append(self._decode_thread)
            self._decode_thread.done.connect(self._on_decoded)
            self._decode_thread.start()
        else:
            self._send(nxt)

    def _on_decoded(self, item, out, err):
        """RAW解码完成: 成功→发识别请求; 失败→这张记失败并继续下一张。"""
        th = self.sender()
        if th is not None and th is not self._decode_thread:
            # 过期解码(改地区重排/被更新解码取代): 结果丢弃, 不抢发请求
            if th in self._decode_all:
                self._decode_all.remove(th)
            return
        self._decode_all = [t for t in self._decode_all if t.isFinished()]
        if item not in self._items or self._cur is not item:
            return      # 已被移除/清空: 结果丢弃
        if out is None:
            item.state = "failed"
            item.error = self._raw_err_text(err)
            self._cur = None
            self._refresh_card(item)
            self._refresh_detail_if(item)
            self._pump()
            return
        item.work = out
        self._send(item)

    def _raw_err_text(self, err: str) -> str:
        if err == "unsupported":
            return t("RAW解码器不支持该压缩档，也未找到内嵌预览",
                     "RAW decoder unsupported, no embedded preview")
        return (err or "?")[:80]

    def _send(self, item: _Item):
        if not self._ensure_proc():
            item.state = "failed"
            item.error = t("识别组件不可用(缺少模型资产)",
                           "Recognition unavailable (model assets missing)")
            self._cur = None
            self._refresh_card(item)
            self._refresh_detail_if(item)
            self._pump()
            return
        self._pid += 1
        item.pid = self._pid
        item.region = region_param(self._applied_region)
        item.state = "recognizing"
        self._refresh_card(item)
        self._refresh_detail_if(item)
        line = request_line(item.pid, item.work, item.region)
        if self._proc.state() == QProcess.Starting:
            # 刚start还没起来: 直接write可能被丢, 挂到started信号再发
            self._pending_line = line
        else:
            self._proc.write(line)

    def _send_box(self, item: _Item, box):
        """发送框选识别请求(协议第5列=原图坐标框, 见 temp_id.box_request_line)。
        与整图识别同一条子进程、同一个「一次一问一答」: _cur 占住直到响应。"""
        if not self._ensure_proc():
            item.state = "done" if item.records else "nobird"
            # 提示走 _box_hint(渲染时应用): 画框松手后还有一次 draw_ended
            # 重渲染, 直接setText会被它覆盖掉
            self._box_hint = t("识别失败：识别组件不可用(缺少模型资产)",
                               "Failed: Recognition unavailable "
                               "(model assets missing)")
            self._refresh_card(item)
            self._refresh_detail_if(item, force=True)
            self._pump()
            return
        self._pid += 1
        item.pid = self._pid
        item.region = region_param(self._applied_region)
        item.box_pending = True
        item.state = "boxrec"
        self._cur = item
        self._refresh_card(item)
        self._refresh_detail_if(item)
        line = box_request_line(item.pid, item.work, item.region, box)
        if self._proc.state() == QProcess.Starting:
            self._pending_line = line
        else:
            self._proc.write(line)

    def _ensure_proc(self) -> bool:
        if self._proc is not None:
            return self._proc.state() != QProcess.NotRunning
        from ..ai.recognize_sub import build_worker_cmd
        assets = getattr(self.win, "assets", None)
        if assets is None:
            return False
        cmd, cwd = build_worker_cmd(
            str(assets), self.lib.get_setting("detect_conf", "0.25"),
            use_gpu=False)
        p = QProcess(self)
        p.setProgram(cmd[0])
        p.setArguments(cmd[1:])
        if cwd:
            p.setWorkingDirectory(cwd)
        p.readyReadStandardOutput.connect(self._on_proc_out)
        p.started.connect(self._flush_pending)
        p.start()
        self._proc = p
        return True

    def _flush_pending(self):
        if self._pending_line is not None and self._proc is not None:
            self._proc.write(self._pending_line)
            self._pending_line = None

    def _on_proc_out(self):
        if self._proc is None:
            return
        self._buf += bytes(self._proc.readAllStandardOutput()) \
            .decode("utf-8", "replace")
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            res = parse_response(line)
            if res is None:
                continue    # EP告警等杂线
            cur = self._cur
            if cur is None or int(res.get("pid", -1)) != cur.pid:
                continue    # 过期结果(已移除/清空的那张等)
            if getattr(cur, "box_pending", False):
                self._apply_box_response(cur, res)
            elif not res.get("ok"):
                cur.state = "failed"
                cur.error = str(res.get("error", ""))[:120]
            else:
                recs = res.get("records") or []
                if recs:
                    cur.state = "done"
                    cur.records = recs
                else:
                    cur.state = "nobird"
                if self._sel is cur:
                    self._sel_cand = 0    # 新结果到达: 候选选择回0
            cur.load_thumb()
            self._cur = None
            self._refresh_card(cur)
            self._refresh_detail_if(cur, force=True)
            self._pump()
        # 兜底: 在途项被移除/清空后, 过期响应被丢弃时子进程已空闲,
        # 这里也要把队列推起来(否则卡在排队不动)
        if self._cur is None:
            self._pump()

    def _apply_box_response(self, item: _Item, res: dict) -> None:
        """框选识别响应: 有鸟→追加一条manual记录并选中新框; 无鸟/失败→
        原有记录保持不变, 状态回done/nobird。提示文案记入 _box_hint,
        由 _render_detail 应用(粘到下次画框/切卡/新结果, 免得被
        draw_ended 等后续渲染覆盖掉)。"""
        item.box_pending = False
        if res.get("ok"):
            recs = res.get("records") or []
            if recs:
                rec = dict(recs[0])
                rec["manual"] = True
                item.records.append(rec)
                item.state = "done"
                self._box_hint = ""     # 新框已加入: 清掉旧提示
                if self._sel is item:
                    self._sel_box = len(item.records) - 1   # 自动选中新框
                    self._sel_cand = 0
                return
            item.state = "done" if item.records else "nobird"
            self._box_hint = t("这个框里没认出鸟，请把框对准鸟身再试一次",
                               "No bird recognized in this box — try "
                               "framing the bird more tightly")
            return
        item.state = "done" if item.records else "nobird"
        self._box_hint = t(f"识别失败：{str(res.get('error', ''))[:80]}",
                           f"Failed: {str(res.get('error', ''))[:80]}")

    def _stop_queue(self):
        """停止: 清掉未开始的队列; 在途的那张结果来了照常显示。"""
        self._items = [it for it in self._items if it.state != "queued"]
        if self._sel is not None and self._sel not in self._items:
            self._sel = None
        self._sync_empty()
        self._rebuild_cards()
        self._refresh_detail_if(None, force=True)

    def _clear_all(self):
        """清空全部(内存里的结果; 文件不动, 子进程保留下次接着用)。"""
        self._cancel_box_draw()
        self._items = []
        self._sel = None
        self._sel_box = 0
        self._sel_cand = 0
        self._box_hint = ""
        self._box_queue = []
        self._cur = None        # 在途响应到达时按过期pid丢弃
        self._sync_empty()
        self._rebuild_cards()
        self._refresh_detail_if(None, force=True)

    # ---------- 框选识别(B2) / 候选点选(B3) ----------
    def _start_box_draw(self):
        """「框选识别」: 详情大图进入画框模式, 松手自动识别这个框。"""
        it = self._sel
        if it is None or it.state not in ("done", "nobird") \
                or self.view.drawing():
            return
        self._box_hint = ""     # 新画框: 上一条的提示让位给画框提示
        self.view.begin_draw(self._on_drawn)
        self._render_detail()   # 末尾统一刷新(画框中→按钮禁用)
        self.top5_title.setText(t("在图上拖拽框出一只鸟 · Esc 取消",
                                  "Drag a box around a bird · Esc to cancel"))

    def _on_drawn(self, rect: QRectF):
        """画框松手(预览场景坐标)→换算原图坐标→发框选识别请求。
        子进程一次一问一答: 空闲立即发, 在途则先入 _box_queue 等(_pump发)。"""
        it = self._sel
        ow, oh = self._img_wh
        if it is None or ow <= 0 or oh <= 0 \
                or it.state not in ("done", "nobird"):
            return
        box = image_box(rect, self._preview_k, ow, oh)
        if self._cur is None:
            self._send_box(it, box)
        else:
            self._box_queue.append((it, box))

    def _on_draw_ended(self):
        """画框松手但未触发识别(轻拖<8px被忽略, 或请求入队还没发):
        恢复常规标题与按钮。回调已发请求时状态是boxrec, 这里直接返回
        (渲染已由 _send_box 做过, 不多刷一次)。"""
        it = self._sel
        if it is None or it.state not in ("done", "nobird"):
            return
        self._render_detail()   # _box_hint 若有会在此重新应用(失败提示不丢)

    def _cancel_box_draw(self):
        """若在画框中→取消并恢复详情标题/按钮(切卡/移除/清空/重排/离页共用)。"""
        if self.view.drawing():
            self.view.cancel_draw()
            self._refresh_detail_if(self._sel, force=True)

    def _on_esc(self):
        """Esc: 仅在画框中取消画框并恢复提示, 其余情况什么都不做。"""
        if self.view.drawing():
            self.view.cancel_draw()
            self._render_detail()

    def _on_cand_clicked(self, idx: int):
        """候选点选: 第idx行(0起)成为选中候选, 复制/查看作用于它。"""
        if idx < 0 or not self._sel:
            return
        self._sel_cand = idx
        for i, row in enumerate(self.prob_rows):
            row.set_selected(i == idx)

    # ---------- 选择与详情 ----------
    def select(self, item: _Item | None, box: int | None = None):
        """选中卡片(以及可选的第几个框); 换卡时框号/候选选择回0。"""
        self._cancel_box_draw()
        prev = self._sel
        if prev is not None and prev is not item:
            prev.preview = None    # 预览缓存只给当前选中项(每张≈2200宽)
        self._sel = item
        self._sel_box = box if (item is not None and box is not None) else 0
        self._sel_cand = 0
        self._box_hint = ""        # 换卡: 上一条的框选提示不再跟过来
        for w in self._card_widgets:
            w.update()
        self._render_detail()

    def _on_box_clicked(self, idx: int):
        if self._sel is not None and idx < len(self._sel.records):
            self._sel_box = idx
            self._sel_cand = 0     # 换框: 候选选择回0
            self._render_detail()

    def _move(self, delta: int):
        if not self._items:
            return
        try:
            i = self._items.index(self._sel) if self._sel else -1
        except ValueError:
            i = -1
        i = max(0, min(len(self._items) - 1, i + delta))
        self.select(self._items[i])

    def _remove_current(self):
        """Delete: 只移除这条结果(卡片), 不删文件。"""
        if self._sel is None:
            return
        self._cancel_box_draw()
        i = self._items.index(self._sel)
        was_cur = self._sel is self._cur
        self._items.remove(self._sel)
        self._sel = None
        if was_cur:
            self._cur = None    # 它的响应到达时按过期pid丢弃
            self._pump()        # 移除的是在途那张: 让队列继续(别卡住不动)
        self._sync_empty()
        self._rebuild_cards()
        # 选中就近一张
        if self._items:
            self.select(self._items[max(0, min(i, len(self._items) - 1))])
        else:
            self._refresh_detail_if(None, force=True)

    def _render_detail(self):
        """详情面板 = 当前选中卡片(无选中→空态说明)。"""
        it = self._sel
        if it is None:
            self.detail_stack.setCurrentIndex(0)
            self.b_box.setEnabled(False)
            self._last_detail_item = None
            return
        self.detail_stack.setCurrentIndex(1)
        self.f_name.setText(it.path.name)
        self.f_path.set_path(str(it.path))
        self.f_region.setText(t(
            f"识别地区：{regions.region_display(it.region or 'GLOBAL')}",
            f"Region: {regions.region_display(it.region or 'GLOBAL')}"))
        # 预览(带编号框): PIL加载+EXIF方向转正——识别子进程读图走
        # pipeline.load_rgb 的 exif_transpose, 框坐标在转正后的坐标系;
        # QPixmap/QImageReader都不应用EXIF方向, 旋转照片的框会整体错位。
        # 原图宽高取转正后的, k=预览宽/原图宽(画框松手按它还原坐标)。
        # 预览缓存在_Item上(每张只解码一次), 只给当前选中项保留。
        pm = self._load_preview(it)
        k = 1.0
        if not pm.isNull() and it.img_wh[0] > 0:
            k = pm.width() / float(it.img_wh[0])
        self._preview_k = k
        self._img_wh = it.img_wh if not pm.isNull() else (0, 0)
        # (F2)同一张照片(同work)重渲染: 保持用户缩放; 换照片才重新适配
        same_photo = (it is self._last_detail_item
                      and self._last_preview_src == str(it.work))
        if pm.isNull():
            self.view.set_placeholder(t(
                "RAW 解码中，稍等片刻…" if it.state == "decoding"
                else "排队等待识别…",
                "Decoding RAW, please wait…" if it.state == "decoding"
                else "Waiting in queue…"))
            self._last_detail_item = None   # 无图: 下次有图必须重新适配
        else:
            self.view.set_placeholder(None)
            self.view.set_annotated(pm, it.records, self._sel_box, k=k,
                                    refit=not same_photo)
            self._last_detail_item = it
            self._last_preview_src = str(it.work)
        # 前5名(选中框)
        recs = it.records
        top5 = recs[min(self._sel_box, len(recs) - 1)].get("top5") \
            if recs else None
        rows = (top5 or [])[:5] if isinstance(top5, list) else []
        sel_cand = self._sel_cand if 0 <= self._sel_cand < len(rows) else 0
        for i, row in enumerate(self.prob_rows):
            if i < len(rows) and isinstance(rows[i], dict):
                a = rows[i]
                row.set_data(i + 1, self._cand_name(a), a.get("prob", 0))
                row.set_selected(i == sel_cand)
                row.setVisible(True)
            else:
                row.setVisible(False)
        self.top5_title.setText(t(
            f"识别结果（前 5 名 · 第 {self._sel_box + 1} 框）"
            if len(recs) > 1 else "识别结果（前 5 名）",
            f"Top 5 (box {self._sel_box + 1})" if len(recs) > 1
            else "Top 5 candidates"))
        if it.state == "nobird":
            self.top5_title.setText(t("没有检测到鸟", "No bird detected"))
        elif it.state == "failed":
            self.top5_title.setText(t(f"识别失败：{it.error[:80]}",
                                      f"Failed: {it.error[:80]}"))
        elif it.state in ("queued", "decoding", "recognizing", "boxrec"):
            self.top5_title.setText(t("识别中…", "Recognizing…"))
        # 按钮可用性(框选识别: 有选中项、已到终态、不在画框中才可用)
        has_rec = bool(recs)
        self.b_copy_name.setEnabled(has_rec)
        self.b_copy_sci.setEnabled(has_rec)
        self.b_species.setEnabled(has_rec
                                  and hasattr(self.win, "open_species"))
        self.b_reveal.setEnabled(Path(it.path).is_file())
        self.b_box.setEnabled(it.state in ("done", "nobird")
                              and not self.view.drawing())
        # 框选提示(空框/失败/组件不可用): 渲染完应用, 粘到清除点
        # (select/新画框/新结果/重排/清空), 免得被 draw_ended 等重渲染覆盖
        if (self._box_hint and self._sel is it
                and it.state in ("done", "nobird")):
            self.top5_title.setText(self._box_hint)

    def _load_preview(self, it: _Item) -> QPixmap:
        """当前项预览QPixmap(带单张缓存): PIL+EXIF转正只解码一次;
        work变了(RAW解码后)重解码; preview被select清掉后也重解码。"""
        src = str(it.work)
        if it._preview_src != src or it.preview is None:
            im, ow, oh = load_preview(src, PREVIEW_MAX)
            it.img_wh = (int(ow), int(oh))
            it.preview = _pil_to_pixmap(im)
            it._preview_src = src
        pm = it.preview
        return pm if pm is not None else QPixmap()

    def _cand_name(self, a: dict) -> str:
        """候选dict(code/en)→展示名(库内中/英文名优先, 库外回退候选自带)。"""
        name = _species_text(self.lib, {"species_code": a.get("code", "")})
        if not name or name == (a.get("code") or "?"):
            name = (a.get("en") or a.get("code") or "?").replace("_", " ")
        return name

    def _sel_cand_of(self, it: _Item) -> dict | None:
        """当前选中框的选中候选(top5[_sel_cand]); 无top5/空→None。
        候选点选(B3): 复制鸟名/复制学名/在鸟种库中查看都作用于这条。"""
        if not it.records:
            return None
        rec = it.records[min(self._sel_box, len(it.records) - 1)]
        t5 = rec.get("top5") or []
        if isinstance(t5, list) and t5:
            a = t5[min(self._sel_cand, len(t5) - 1)]
            if isinstance(a, dict):
                return a
        return None

    def _refresh_detail_if(self, item, force: bool = False):
        """item是当前选中(或强制)时重渲染详情。"""
        if force or self._sel is item:
            self._render_detail()

    # ---------- 其他动作 ----------
    def _copy_name(self):
        """复制鸟名(候选点选): 作用域=选中候选的code; 无top5回退主记录。"""
        it = self._sel
        if it is None or not it.records:
            return
        a = self._sel_cand_of(it)
        if a is not None:
            QGuiApplication.clipboard().setText(self._cand_name(a))
            return
        rec = it.records[min(self._sel_box, len(it.records) - 1)]
        QGuiApplication.clipboard().setText(_species_text(self.lib, rec))

    def _copy_sci(self):
        """复制学名(候选点选): 选中候选的sci; 没有再回退库内species_info。"""
        it = self._sel
        if it is None or not it.records:
            return
        rec = it.records[min(self._sel_box, len(it.records) - 1)]
        sci = (self._sel_cand_of(it) or {}).get("sci", "")
        if not sci:
            for a in (rec.get("top5") or []):
                if isinstance(a, dict) and a.get("sci"):
                    sci = a["sci"]
                    break
        if not sci:
            try:
                info = self.lib.species_info(rec.get("species_code", ""))
                sci = info["sci"] if info else ""
            except Exception:
                sci = ""
        if sci:
            QGuiApplication.clipboard().setText(sci)

    def _reveal(self):
        """打开文件位置(与查看器/时间线同一做法: explorer /select)。"""
        it = self._sel
        if it is None or not Path(it.path).is_file():
            return
        import subprocess
        subprocess.Popen(["explorer", "/select,", str(it.path)])

    def _open_in_species(self):
        """在鸟种库中查看(候选点选): 作用域=选中候选的code。"""
        it = self._sel
        if it is None or not it.records:
            return
        code = (self._sel_cand_of(it) or {}).get("code", "")
        if not code:
            code = it.records[min(self._sel_box, len(it.records) - 1)].get(
                "species_code", "")
        if code and hasattr(self.win, "open_species"):
            self.win.open_species(code)

    # ---------- 卡片网格 / 空态切换 / 底部状态 ----------
    def _sync_empty(self):
        n = len(self._items)
        self.body.setCurrentIndex(0 if n == 0 else 1)
        self._update_buttons()

    def _rebuild_cards(self):
        while self.cards_lay.count():
            it = self.cards_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self._card_widgets = []
        for it in self._items:
            c = _Card(it, self)
            self.cards_lay.addWidget(c)
            self._card_widgets.append(c)
        if self._sel is not None and self._sel in self._items:
            self._sel_box = min(self._sel_box,
                                max(0, len(self._sel.records) - 1))
        self._refresh_counts()

    def _refresh_card(self, item):
        for w in self._card_widgets:
            if w.item is item:
                w.item.load_thumb()
                w.update()
        self._refresh_counts()
        self._refresh_detail_if(item)

    def _refresh_counts(self):
        n = len(self._items)
        doing = sum(1 for it in self._items
                    if it.state in ("decoding", "recognizing", "boxrec"))
        done = sum(1 for it in self._items if it.state == "done")
        nobird = sum(1 for it in self._items if it.state == "nobird")
        failed = sum(1 for it in self._items if it.state == "failed")
        queued = sum(1 for it in self._items if it.state == "queued")
        parts = [t(f"共 {n} 张", f"{n} photo(s) total")]
        if doing:
            parts.append(t(f"识别中 {doing}", f"{doing} in progress"))
        if queued:
            parts.append(t(f"排队 {queued}", f"{queued} queued"))
        parts.append(t(f"完成 {done}", f"{done} done"))
        if nobird:
            parts.append(t(f"无鸟 {nobird}", f"{nobird} no bird"))
        if failed:
            parts.append(t(f"失败 {failed}", f"{failed} failed"))
        self.status_lab.setText(" · ".join(parts))
        self._update_buttons()

    def _update_buttons(self):
        self.stop_btn.setEnabled(
            any(it.state == "queued" for it in self._items))
        self.clear_btn.setEnabled(bool(self._items))

    # ---------- 生命周期 ----------
    def refresh(self):
        """主窗口统一刷新入口: 队列在后台照常跑, 这里只同步状态文案;
        焦点不在页内时把焦点收到页面(保证 Ctrl+V 等页面快捷键可用)。"""
        from PySide6.QtWidgets import QApplication
        self._refresh_counts()
        fw = QApplication.focusWidget()
        if fw is None or not self.isAncestorOf(fw):
            self.setFocus()

    def on_page_hidden(self):
        """离开页面: 队列与常驻子进程照常在后台跑(回来结果已在卡片上),
        不杀进程——主窗口关闭时由 on_app_closing 统一收尾。
        画框中先取消(回来时详情是常规的标题/按钮态)。"""
        self._cancel_box_draw()

    def on_app_closing(self):
        """主窗口closeEvent钩子: 杀常驻识别子进程, 收掉RAW解码线程。"""
        for th in list(self._decode_all):
            stop_fn = getattr(th, "stop", None)
            if callable(stop_fn):
                stop_fn()
            if th.isRunning():
                th.wait(1500)
        if self._proc is not None \
                and self._proc.state() != QProcess.NotRunning:
            self._proc.kill()
            self._proc.waitForFinished(1500)

    # ---------- 拖放 ----------
    def dragEnterEvent(self, ev):
        urls = ev.mimeData().urls() if ev.mimeData() else []
        for u in urls:
            p = u.toLocalFile()
            if p and (Path(p).is_dir()
                      or Path(p).suffix.lower() in ACCEPT_EXTS):
                ev.acceptProposedAction()
                if hasattr(self, "big_drop"):
                    self.big_drop.set_hover(True)
                if hasattr(self, "drop_bar"):
                    self.drop_bar.set_hover(True)
                return
        ev.ignore()

    def dragLeaveEvent(self, ev):
        if hasattr(self, "big_drop"):
            self.big_drop.set_hover(False)
        if hasattr(self, "drop_bar"):
            self.drop_bar.set_hover(False)
        super().dragLeaveEvent(ev)

    def dropEvent(self, ev):
        if hasattr(self, "big_drop"):
            self.big_drop.set_hover(False)
        if hasattr(self, "drop_bar"):
            self.drop_bar.set_hover(False)
        paths = [u.toLocalFile() for u in (ev.mimeData().urls() or [])
                 if u.isLocalFile()]
        ev.acceptProposedAction()
        if paths:
            self.add_paths(paths)


class _DropTarget(QFrame):
    """投放区: 空状态=居中大虚线框(带大字提示与选择/粘贴按钮, 整框可点
    开文件对话框, click_cb 由页面注入), 工作态=顶部细条。悬停高亮。"""

    def __init__(self, glyph: str, hint: str, big: bool = False):
        super().__init__()
        self.hint = hint
        self.big = big
        self._hover = False
        self.click_cb = None          # 整框点击回调(big框; 页面注入)
        self.lay: QVBoxLayout | None = None
        if big:
            self.setFixedSize(520, 262)
        else:
            self.setFixedHeight(56)
        self.setObjectName("TempIdDrop")
        self._apply_style()
        if big:
            self.setCursor(Qt.PointingHandCursor)
            self.lay = QVBoxLayout(self)
            self.lay.setContentsMargins(20, 18, 20, 18)
            self.lay.setSpacing(10)
            g = QLabel(glyph)
            g.setAlignment(Qt.AlignCenter)
            g.setStyleSheet(f"color:{theme.LABEL_2};font-size:44px;"
                            "background:transparent;")
            self.lay.addWidget(g)
            lb = QLabel(hint)
            lb.setWordWrap(True)
            lb.setAlignment(Qt.AlignCenter)
            theme.set_inline_style(lb, f"color:{theme.LABEL_2};font-size:{theme.fpx(14)}px;"
                             "background:transparent;")
            self.lay.addWidget(lb)

    def mousePressEvent(self, e):
        if self.click_cb is not None:
            self.click_cb()
            return
        super().mousePressEvent(e)

    def set_hover(self, on: bool):
        if self._hover != on:
            self._hover = on
            self._apply_style()

    def _apply_style(self):
        col = theme.BLUE if self._hover else theme.LABEL_3
        w = 3 if self._hover else 2
        bg = theme.CHIP_BG if (self._hover or self.big) else theme.CARD
        self.setStyleSheet(
            f"QFrame#TempIdDrop{{border:{w}px dashed {col};"
            f"border-radius:14px;background:{bg};}}")
