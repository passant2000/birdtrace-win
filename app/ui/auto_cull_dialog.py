# -*- coding: utf-8 -*-
"""自动预选对话框(2026-12-19 重做): 过片窗口里对「本次范围里还没打星、
没标记」的照片按查重组给预选建议——与查重取舍窗口共用分组与「建议保留」
规则(core/dup_rules.py, 阈值 8), 只动重复照片, 不再做百分比配额(见
core/auto_cull.py)。

· 打开即后台线程跑 find_duplicates + load_duplicate_groups(与查重取舍
  窗口同一口径同一建议), 期间显示「正在查找重复组…」、「应用」禁用;
  线程里用完连接 finally 调 lib.close_thread_conn(); 关对话框先断开
  回调再 wait(带超时), 不留会碰已销毁控件的回调; 候选 <2 张直接给空
  结果不跑线程;
· 分区预览(数字准确, 数量为 0 的行隐藏): 重复组 X 组 / 完全相同组的
  其余照片(默认勾选才写「不要」, 可在查重取舍里逐组复核) / 画面相似组
  其余照片不处理 / 识别不到鸟(三选一默认不处理, 未能识别不等于没有
  价值) / 请手动选择 / 不在组里的单张;
· 「应用」: 保留 + 勾选的「不要」+ 识别不到鸟的用户选择, 一次写入
  (set_pick_groups_atomic + MarkUndo.push_pick 整批一步撤销, Ctrl+Z
  一次全部还原); 写之前逐张复核此刻仍是候选(rating==0 且 pick==''),
  不满足的跳过; 失败整体回滚并丢弃撤销步;
· 后台线程引用记在模块级 _LIVE(app/controller.py 退出清单会逐个 stop)。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame,
                               QHBoxLayout, QLabel, QPushButton, QTextEdit,
                               QVBoxLayout, QWidget)

from .. import theme
from ..core.auto_cull import (REASON_EXACT_KEEP, REASON_SIMILAR_KEEP,
                              REASON_UNREC, WHY_KEEP_REJECTED,
                              WHY_KEEP_UNRECOGNIZED, WHY_NO_SCORES,
                              find_candidate_groups, is_candidate,
                              plan_auto_cull)
from ..core.dup_rules import load_duplicate_groups
from ..core.mark_undo import MarkUndo
from ..i18n import t, tn

SIMILAR_THRESHOLD = 8      # 与查重取舍窗口默认档一致

# 运行中的后台扫描线程引用(防 GC; app/controller.py 退出清单会 import
# 本列表逐个 stop; 线程结束后由 finished 回调移除)
_LIVE: list = []


def _live_discard(w) -> None:
    """线程结束时把它移出 _LIVE(挂在 finished 信号上, 与界面无关)。"""
    try:
        _LIVE.remove(w)
    except ValueError:
        pass


class _DupScanWorker(QThread):
    """后台查重组扫描: find_duplicates + load_duplicate_groups 一次跑完
    (与查重取舍窗口同一口径), 结果(纯 dict)经 got 信号回界面线程;
    退出前 finally 关闭本线程的 thread-local 数据库连接。"""

    got = Signal(object)       # {"groups": [...], "error": ""}

    def __init__(self, lib, parent=None):
        super().__init__(parent)
        self.lib = lib
        self._stop = False

    def stop(self):
        """app 退出/关对话框时请求快停: find_duplicates 是一次大查询停
        不到半路, 但可跳过后续的行装载提前收尾。"""
        self._stop = True

    def run(self):
        out = {"groups": [], "error": ""}
        try:
            res = self.lib.find_duplicates(similar_threshold=SIMILAR_THRESHOLD)
            if not self._stop:
                out["groups"] = load_duplicate_groups(self.lib, res)
        except Exception as exc:
            out = {"groups": [], "error": str(exc)}
        finally:
            self.lib.close_thread_conn()
        try:
            self.got.emit(out)
        except RuntimeError:
            pass       # 界面已销毁(关对话框超时后的自然收尾): 丢弃结果


class AutoCullDialog(QDialog):
    def __init__(self, lib, win, ids: list[int], parent=None):
        super().__init__(parent or win)
        self.lib = lib
        self.win = win
        self._ids = [int(i) for i in (ids or [])]
        self._rows: dict[int, dict] = {}     # 候选: id → 行数据
        self._proc_groups: list[dict] = []   # 被处理的组(find_candidate_groups)
        self._plan: dict | None = None       # 扫描完成后的计划(界面用)
        self._worker: _DupScanWorker | None = None
        self.plan: dict | None = None        # 应用后给调用方看
        self.setWindowTitle(t("自动预选", "Auto preselect"))
        self.setModal(True)
        self.setMinimumSize(480, 240)    # 高度下限: 内容自适应, 不留大片空白
        self._build_ui()
        self._load_rows()
        self._start_scan()
        self._refresh()
        self._fit_height()

    # ---------- UI ----------
    def _fit_height(self):
        """高度贴合内容: 宽度固定 620, 高度按布局 heightForWidth 计算
        (下限=setMinimumSize 的 240; 640 兜底)。分区显隐变化后重调,
        不大片空白也不裁切。"""
        w = 620
        self.resize(w, self.height())
        lay = self.layout()
        m = lay.contentsMargins()
        try:
            h = lay.heightForWidth(w - m.left() - m.right()) \
                + m.top() + m.bottom()
        except Exception:
            h = 0
        if h <= 0:
            h = self.sizeHint().height()
        self.resize(w, max(self.minimumHeight(), min(h, 640)))

    # ---------- UI ----------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)

        # ① 说明行: 处理未处理的 N 张, 已处理的 M 张不动
        self.desc_lab = QLabel("")
        self.desc_lab.setWordWrap(True)
        self.desc_lab.setStyleSheet("font-size:14px;font-weight:600;"
                                    "background:transparent;")
        root.addWidget(self.desc_lab)
        self.hint_lab = QLabel(t(
            "与查重取舍共用同一套分组与建议（完全相同＝内容指纹一样的"
            "文件；画面相似＝同一个月里画面接近，按「标准」档）：只动"
            "重复照片；画面相似组只建议留一张，其余由你决定。",
            "Same grouping and suggestions as Compare & cull (identical "
            "= files with the same content hash; similar = same month "
            "and close in look, Standard tier): only duplicates are "
            "touched; for similar groups one keep is suggested, the "
            "rest is your call."))
        self.hint_lab.setWordWrap(True)
        self.hint_lab.setObjectName("Hint")
        root.addWidget(self.hint_lab)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{theme.SEP};background:{theme.SEP};"
                          "max-height:1px;border:none;")
        root.addWidget(sep)

        # ② 等待态
        self.busy_lab = QLabel(t("正在查找重复组…", "Finding duplicate groups…"))
        self.busy_lab.setStyleSheet("font-size:13px;background:transparent;")
        root.addWidget(self.busy_lab)

        # ③ 分区预览(数量为 0 的行隐藏; 文案在 _refresh 里按数字重写)
        self.grp_lab = QLabel("")
        self.grp_lab.setWordWrap(True)
        self.grp_lab.setStyleSheet("font-size:13px;background:transparent;")
        root.addWidget(self.grp_lab)

        self.dup_chk = QCheckBox("")
        self.dup_chk.setChecked(True)   # 默认采用完全相同组的「不要」建议
        self.dup_chk.toggled.connect(self._refresh)
        root.addWidget(self.dup_chk)

        self.sim_lab = QLabel("")
        self.sim_lab.setWordWrap(True)
        self.sim_lab.setStyleSheet("font-size:13px;background:transparent;")
        root.addWidget(self.sim_lab)

        self.unrec_lab = QLabel("")
        self.unrec_lab.setWordWrap(True)
        self.unrec_lab.setStyleSheet("font-size:13px;background:transparent;")
        root.addWidget(self.unrec_lab)
        self.unrec_row = QWidget(self)      # 下拉行整行随数量显隐
        ur = QHBoxLayout(self.unrec_row)
        ur.setContentsMargins(14, 0, 0, 0)
        self.unrec_combo = QComboBox()
        for key, txt in (("none", t("不处理", "No action")),
                         ("pending", t("标「待定」", "Mark pending")),
                         ("reject", t("标「不要」", "Mark reject"))):
            self.unrec_combo.addItem(txt, key)
        self.unrec_combo.currentIndexChanged.connect(self._refresh)
        ur.addWidget(self.unrec_combo)
        ur.addStretch(1)
        root.addWidget(self.unrec_row)

        self.manual_lab = QLabel("")
        self.manual_lab.setWordWrap(True)
        self.manual_lab.setStyleSheet("font-size:13px;background:transparent;")
        root.addWidget(self.manual_lab)

        self.singles_lab = QLabel("")
        self.singles_lab.setWordWrap(True)
        self.singles_lab.setStyleSheet("font-size:13px;background:transparent;")
        root.addWidget(self.singles_lab)

        self.note_lab = QLabel("")
        self.note_lab.setWordWrap(True)
        self.note_lab.setObjectName("Hint")
        self.note_lab.setVisible(False)
        root.addWidget(self.note_lab)
        self.empty_lab = QLabel(t("没有可应用的建议。", "No suggestions to apply."))
        self.empty_lab.setWordWrap(True)
        self.empty_lab.setStyleSheet(f"color:{theme.ORANGE};"
                                     "font-size:13px;background:transparent;")
        self.empty_lab.setVisible(False)
        root.addWidget(self.empty_lab)

        root.addStretch(1)

        btn_row = QHBoxLayout()
        self.detail_btn = QPushButton(t("查看明细…", "Details…"))
        self.detail_btn.setAutoDefault(False)
        self.detail_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.detail_btn.clicked.connect(self._show_detail)
        btn_row.addWidget(self.detail_btn)
        btn_row.addStretch(1)
        self.cancel_btn = QPushButton(t("取消", "Cancel"))
        self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)
        self.apply_btn = QPushButton(t("应用", "Apply"))
        self.apply_btn.setObjectName("Primary")
        self.apply_btn.setAutoDefault(False)
        self.apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_btn.clicked.connect(self._apply)
        btn_row.addWidget(self.apply_btn)
        root.addLayout(btn_row)

    # ---------- 数据 ----------
    def _load_rows(self):
        """候选 = 本次范围里 rating==0 且 pick=='' 且非视频且原图在本机
        的照片; 其余(已有星级/标记等)一律不动。"""
        self._rows = {}
        for r in self.lib.cull_candidates(self._ids):
            if not is_candidate(r):
                continue
            self._rows[int(r["id"])] = r
        n = len(self._rows)
        m = len(self._ids) - n
        self.desc_lab.setText(t(
            f"处理本次过片范围里还没打星、没标记的 {n} 张；"
            f"已有星级/标记的 {m} 张不动。",
            f"Processes the {n} unprocessed photos in this culling range; "
            f"the {m} already rated/marked photos stay untouched."))
        if n == 0:
            self.hint_lab.setText(t(
                "这个范围里没有可自动预选的照片。",
                "No photos here can be auto-preselected."))

    def _cands(self) -> dict[int, dict]:
        """候选 → plan_auto_cull 用的 {id: 行}(键沿用旧口径; 新规则只用
        鸟种/美学/评分, 其余字段保留不碍事)。"""
        out: dict[int, dict] = {}
        for pid, r in self._rows.items():
            out[pid] = {
                "id": pid,
                "species_code": r["species_code"] or "",
                "taken_at": r["taken_at"],
                "phash": r["phash"],
                "aesthetic": r["aesthetic"],
                "sharpness": r["sharpness"],
                "confidence": r["confidence"],
                "has_bird": bool(r["species_code"]),
                "rec_fail": int(r["rec_fail"] or 0),
            }
        return out

    def _start_scan(self):
        """候选 <2 张: 直接给空结果(任何组都凑不满 2 张候选); 否则后台
        线程跑查重, 期间「应用」禁用(见 _refresh 的 plan None 分支)。"""
        if len(self._rows) < 2:
            self._on_scan({"groups": [], "error": ""})
            return
        w = _DupScanWorker(self.lib)
        self._worker = w
        _LIVE.append(w)
        w.got.connect(self._on_scan)
        w.finished.connect(lambda _w=w: _live_discard(_w))
        self.busy_lab.setVisible(True)
        w.start()

    def _on_scan(self, out: dict):
        w = self._worker
        if w is not None:
            try:
                w.got.disconnect(self._on_scan)
            except (TypeError, RuntimeError):
                pass
            _live_discard(w)
            self._worker = None
        self.busy_lab.setVisible(False)
        if out.get("error"):
            self._plan = self._empty_plan()
            self.note_lab.setText(t(
                f"查找重复组失败：{out['error']}",
                f"Failed to find duplicate groups: {out['error']}"))
            self.note_lab.setVisible(True)
            self._refresh()
            self._fit_height()
            return
        picked = find_candidate_groups(set(self._rows),
                                       out.get("groups") or [])
        self._proc_groups = picked["process"]
        plan = plan_auto_cull(self._cands(), picked["process"])
        plan["skipped_groups"] = len(picked["skip"])
        self._plan = plan
        self._refresh()
        self._fit_height()      # 分区行出现后高度再贴合一次

    @staticmethod
    def _empty_plan() -> dict:
        return {"keep": {}, "reject": {}, "pending": {}, "manual": [],
                "unrecognized": [], "singles": 0,
                "groups": {"exact": 0, "similar": 0}, "skipped_groups": 0}

    # ---------- 刷新(③④分区数字与按钮) ----------
    @staticmethod
    def _stats(p: dict) -> dict:
        """分区数字: x=重复组总数 a/b=完全相同/画面相似组数 c=建议保留
        张数 d/e=其中完全相同/画面相似 f=完全相同组其余照片 g=识别不到
        鸟 h/k/m=请手动选择(其中已被标不要/缺评分) s=单张。"""
        keeps = p.get("keep") or {}
        ge = int((p.get("groups") or {}).get("exact") or 0)
        gs = int((p.get("groups") or {}).get("similar") or 0)
        man = p.get("manual") or []
        return {
            "a": ge, "b": gs, "x": ge + gs,
            "c": len(keeps),
            "d": sum(1 for v in keeps.values() if v == REASON_EXACT_KEEP),
            "e": sum(1 for v in keeps.values() if v == REASON_SIMILAR_KEEP),
            "f": len(p.get("reject") or {}),
            "g": len(p.get("unrecognized") or []),
            "h": len(man),
            "k": sum(1 for m in man if m.get("why") == WHY_KEEP_REJECTED),
            "ku": sum(1 for m in man
                      if m.get("why") == WHY_KEEP_UNRECOGNIZED),
            "m": sum(1 for m in man if m.get("why") == WHY_NO_SCORES),
            "s": int(p.get("singles") or 0),
        }

    def _bottom_counts(self) -> tuple[int, int, int]:
        """④底部按钮的 X/Y/Z: 保留 + 不要(勾选的 exact 建议 + 识别不到鸟
        选「不要」) + 待定(识别不到鸟选「待定」)。"""
        p = self._plan
        if p is None:
            return 0, 0, 0
        y = len(p.get("reject") or {}) if self.dup_chk.isChecked() else 0
        g = len(p.get("unrecognized") or [])
        mode = self.unrec_combo.currentData()
        if mode == "reject":
            y += g
        z = g if mode == "pending" else 0
        return len(p.get("keep") or {}), y, z

    def _refresh(self):
        ready = self._plan is not None
        st = self._stats(self._plan or self._empty_plan())
        # 各分区: 数量为 0 的行隐藏
        self.grp_lab.setVisible(ready and st["x"] > 0)
        if st["x"] > 0:
            self.grp_lab.setText(t(
                f"重复组 {st['x']} 组（完全相同 {st['a']} 组 / 画面相似 "
                f"{st['b']} 组），建议保留 {st['c']} 张（完全相同 "
                f"{st['d']} 张 / 画面相似 {st['e']} 张）。",
                f"{st['x']} duplicate groups ({st['a']} identical / "
                f"{st['b']} similar); {st['c']} keeps suggested "
                f"({st['d']} identical / {st['e']} similar)."))
        self.dup_chk.setVisible(ready and st["f"] > 0)
        if st["f"] > 0:
            self.dup_chk.setText(t(
                f"完全相同组的其余照片 {st['f']} 张 → 建议标「不要」"
                f"（可在查重取舍里逐组复核）",
                f"{st['f']} photos in identical groups → suggest "
                "\"reject\" (review group by group in Compare & cull)"))
        self.sim_lab.setVisible(ready and st["b"] > 0)
        if st["b"] > 0:
            self.sim_lab.setText(t(
                "画面相似组的其余照片不处理，留给你决定。",
                "Other photos in similar groups stay untouched — your call."))
        has_unrec = ready and st["g"] > 0
        self.unrec_lab.setVisible(has_unrec)
        self.unrec_row.setVisible(has_unrec)
        if has_unrec:
            self.unrec_lab.setText(t(
                f"识别不到鸟的照片 {st['g']} 张（未能识别不等于没有价值）：",
                f"{st['g']} unrecognized photos (unrecognized does not "
                "mean worthless):"))
        self.manual_lab.setVisible(ready and st["h"] > 0)
        if st["h"] > 0:
            parts = []
            if st["k"]:
                parts.append(t(
                    f"建议保留的那张已被标「不要」{st['k']} 组",
                    f"{st['k']} with the suggested keep already rejected"))
            if st["ku"]:
                parts.append(t(
                    f"建议保留的那张识别不到鸟 {st['ku']} 组",
                    f"{st['ku']} with the suggested keep unrecognized"))
            if st["m"]:
                parts.append(t(f"缺少评分 {st['m']} 组",
                               f"{st['m']} without scores"))
            txt = t(f"请手动选择 {st['h']} 组",
                    f"{st['h']} groups need your call")
            if parts:
                txt += t("（", " (") + t(" · ", " · ").join(parts) \
                    + t("）", ")")
            self.manual_lab.setText(txt)
        self.singles_lab.setVisible(ready and st["s"] > 0)
        if st["s"] > 0:
            self.singles_lab.setText(t(
                f"不在重复组里的单张照片 {st['s']} 张：不处理。",
                f"{st['s']} standalone photos (in no duplicate group): "
                "untouched."))
        # ④底部: 应用按钮文案与可用性(为 0 的项不显示; 全 0 禁用并提示)
        x, y, z = self._bottom_counts()
        seg = []
        if x:
            seg.append(t(f"保留 {x} 张", f"keep {x}"))
        if y:
            seg.append(t(f"不要 {y} 张", f"reject {y}"))
        if z:
            seg.append(t(f"待定 {z} 张", f"pending {z}"))
        if seg:
            self.apply_btn.setText(t("应用：", "Apply: ")
                                   + t("、", ", ").join(seg))
        else:
            self.apply_btn.setText(t("应用", "Apply"))
        any_sugg = bool(ready and (x or y or z))
        self.apply_btn.setEnabled(any_sugg)
        self.empty_lab.setVisible(ready and not any_sugg)
        self.detail_btn.setEnabled(bool(self._proc_groups))

    # ---------- ⑤ 明细 ----------
    def _show_detail(self):
        if not self._plan or not self._proc_groups:
            return
        lines: list[str] = []
        unrec = set(self._plan.get("unrecognized") or [])
        grouped: set[int] = set()
        for g in self._proc_groups:
            ids = [int(p) for p in g["ids"] if int(p) in self._rows]
            if len(ids) < 2:
                continue
            grouped.update(ids)
            n = len(ids)
            id_set = set(ids)
            if g["kind"] == "exact":
                head = tn(f"完全相同 · {n} 张", f"Identical · {n} photo",
                          f"Identical · {n} photos", n)
            else:
                head = tn(f"画面相似 · {n} 张", f"Similar · {n} photo",
                          f"Similar · {n} photos", n)
            man = next((m for m in self._plan["manual"]
                        if set(m["ids"]) == id_set), None)
            if man is not None:
                if man["why"] == WHY_KEEP_REJECTED:
                    lines.append(t(
                        f"{head}｜请手动选择：建议保留的那张已被标「不要」",
                        f"{head} | Needs your call: the suggested keep "
                        "is already rejected"))
                elif man["why"] == WHY_KEEP_UNRECOGNIZED:
                    lines.append(t(
                        f"{head}｜请手动选择：建议保留的那张识别不到鸟",
                        f"{head} | Needs your call: the suggested keep "
                        "is unrecognized"))
                else:
                    lines.append(t(
                        f"{head}｜请手动选择：缺少评分",
                        f"{head} | Needs your call: no scores"))
                continue
            rows = g.get("rows") or {}

            def nm(pid, _rows=rows):
                row = self._rows.get(pid) or _rows.get(pid) or {}
                return Path(row.get("path") or "").name or str(pid)

            kp = next((p for p, v in (self._plan["keep"] or {}).items()
                       if p in id_set), None)
            if kp is not None:
                lines.append(t(f"{head}｜建议保留：{nm(kp)}",
                               f"{head} | Keep: {nm(kp)}"))
            else:
                lines.append(t(
                    f"{head}｜建议保留：那张已有星级/标记（不写入）",
                    f"{head} | Keep: that photo is already rated/"
                    "marked (not written)"))
            rej = [p for p in (self._plan["reject"] or {}) if p in id_set]
            if rej:
                names = t("、", ", ").join(nm(p) for p in rej)
                lines.append(t(f"　　建议不要：{names}",
                               f"    Reject: {names}"))
            ur = sorted(unrec & id_set)
            if ur:
                names = t("、", ", ").join(nm(p) for p in ur)
                lines.append(t(
                    f"　　识别不到鸟（由你选择处理方式）：{names}",
                    f"    Unrecognized (your call): {names}"))
        lone = sorted(unrec - grouped)      # 未入重复组的识别不到鸟
        if lone:
            names = t("、", ", ").join(
                Path((self._rows.get(p) or {}).get("path") or "").name
                or str(p) for p in lone)
            lines.append(t(
                f"识别不到鸟（未入重复组，由你选择处理方式）：{names}",
                f"Unrecognized (not in any group, your call): {names}"))
        skipped = int(self._plan.get("skipped_groups") or 0)
        if skipped:
            lines.append(t(
                f"另有 {skipped} 组只有 1 张在本次范围里：留给查重取舍窗口。",
                f"{skipped} more group(s) have 1 photo in this range: "
                "left to Compare & cull."))
        box = QDialog(self)
        box.setWindowTitle(t("自动预选明细", "Auto preselect details"))
        v = QVBoxLayout(box)
        ed = QTextEdit()
        ed.setReadOnly(True)
        ed.setPlainText("\n".join(lines)
                        if lines else t("（没有需要展示的组）",
                                        "(no groups to show)"))
        ed.setMinimumSize(560, 400)
        v.addWidget(ed, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        close_btn = QPushButton(t("关闭", "Close"))
        close_btn.setAutoDefault(False)
        close_btn.clicked.connect(box.accept)
        row.addWidget(close_btn)
        v.addLayout(row)
        box.exec()

    # ---------- 应用 ----------
    def _apply(self):
        p = self._plan
        if not p:
            return
        keep = dict(p.get("keep") or {})
        rej = dict(p.get("reject") or {}) if self.dup_chk.isChecked() else {}
        pend = dict(p.get("pending") or {})
        mode = self.unrec_combo.currentData()
        if mode == "reject":
            for pid in p.get("unrecognized") or []:
                rej[pid] = REASON_UNREC
        elif mode == "pending":
            for pid in p.get("unrecognized") or []:
                pend[pid] = REASON_UNREC
        if not (keep or rej or pend):
            return
        # 写之前再次复核: 每张此刻仍满足候选条件(rating==0 且 pick=='',
        # 且非视频/在本机), 不满足的跳过。
        ids_all = sorted(set(keep) | set(rej) | set(pend))
        still = set()
        for r in self.lib.cull_candidates(ids_all):
            if is_candidate(r):
                still.add(int(r["id"]))
        kept = [pid for pid in sorted(keep) if pid in still]
        rejn = [pid for pid in sorted(rej) if pid in still]
        pendn = [pid for pid in sorted(pend) if pid in still]
        if not (kept or rejn or pendn):
            self.note_lab.setText(t(
                "没有可应用的建议（这些照片刚被处理过）。",
                "No suggestions to apply (the photos were just processed)."))
            self.note_lab.setVisible(True)
            return
        # 撤销记录只覆盖真正写入的那批(复核后仍在候选里的 id)
        ids_all = sorted(set(kept) | set(rejn) | set(pendn))
        groups: dict[str, list[int]] = {"keep": kept, "pending": pendn,
                                        "reject": rejn}
        # C1: keep/pending/reject 三组同一事务原子提交; 失败整体回滚且
        # 撤销记录与成功提交一致(不留下虚假的撤销步)。
        mu = MarkUndo.get(self.lib)
        mu.push_pick(ids_all, "", label=t("自动预选", "Auto preselect"))
        try:
            if hasattr(self.lib, "set_pick_groups_atomic"):
                self.lib.set_pick_groups_atomic(groups)
            else:
                for tier in ("keep", "pending", "reject"):
                    if groups[tier]:
                        self.lib.set_pick(groups[tier], tier)
        except Exception as exc:
            mu.discard_last(kind="pick", ids=ids_all)
            try:
                self.note_lab.setText(t(
                    f"应用自动预选失败：{exc}（未修改任何照片）",
                    f"Failed to apply auto preselect: {exc} "
                    "(no photo was changed)"))
                self.note_lab.setVisible(True)
            except Exception:
                pass
            return
        plan = dict(p)
        plan["keep"] = {pid: keep[pid] for pid in kept}
        plan["reject"] = {pid: rej[pid] for pid in rejn}
        plan["pending"] = {pid: pend[pid] for pid in pendn}
        plan["applied"] = {"keep": len(kept), "pending": len(pendn),
                           "reject": len(rejn)}
        self.plan = plan
        self.accept()

    # ---------- 收尾 ----------
    def done(self, r):
        """关闭安全: 后台扫描线程先断开回调再等待(带超时); 超时后线程
        自然收尾(结果信号已断开, emit 也兜 RuntimeError), 不会碰已销毁
        的控件; 引用挂在 _LIVE 由退出清单兜底。"""
        w = self._worker
        if w is not None:
            w.stop()
            try:
                w.got.disconnect(self._on_scan)
            except (TypeError, RuntimeError):
                pass
            w.wait(10000)
        super().done(r)
