# -*- coding: utf-8 -*-
"""查重取舍(WP-DUPCULL, 2026-12-15): 视觉查重对话框重做——从「列文件名
和路径」改成「一组一组并排对比、快速取舍」。

数据两层不变(Library.find_duplicates 只读, 不改 db.py):
· exact = 同内容哈希(含重复导入);
· similar = 同月感知哈希汉距≤阈值(dHash), 三档: 精确6/标准8/宽松12。

核心语义(S5, 2026-12-15 用户拍板; 2026-12-19 整改「未取舍」口径):
「已处理」由**库里的选片标记**决定,
不用会话字典——
· 一组算已处理 ⇔ 组内任意一张的 pick ∈ keep/pending/reject
  (keep/pending/reject 任一非空即算; 全部未标记才算未处理;
  「全部拒绝」也属已处理);
· 照片块状态直接按库 pick 显示: reject=「拒绝」(变暗+红框+✕),
  keep/pending 在信息条上带小标; 单击/←→ 只选中(蓝色焦点框),
  空格/数字键/底部按钮切换「拒绝」↔ 恢复到
  本次会话开始前的值(上次会话留下的 reject 恢复成 '');
  双击只打开查看器(R4, 2026-12-19 用户拍板);
· 回车 = 本组还没标记的照片全部写成 pick='keep'(MarkUndo.push_pick +
  lib.set_pick, 与写 reject 同一条路), 重建列表/筛选排序后跳到下一
  个未取舍组(按最新状态查找, 尾部没有则从列表头部重新定位);
  仅 PgUp/PgDn/点列表切组不写任何标记;
· 择优对比(≥2 张可用, C 键): 左「当前最优」右「挑战者」两两比,
  →/K 挑战者更好、X 挑战者拒绝、空格跳过、←回退、回车=冠军成
  建议保留(戴皇冠)+未标记全写 keep+下一组、Esc 退出; 两边 ZoomableView
  同步缩放(同缩放系数、同相对位置), 原图后台解码。

其余:
· 建议保留提示(不自动动手): 打过星→星级最高; 并列/没星→AI美学最高;
  再并列→拍摄最早; 完全相同组=最早导入(added_at 最小), 其余虚线
  「建议拒绝」; 皇冠/组头只是参考;
· 大组(S2): 1~4 张一行; 5~8 张两行(5,6→上3+底2/3, 7,8→上4+底3/4);
  ≥9 张每页 8 张两行四列+翻页条(‹ ›/照片区滚轮), 数字键作用于当前页,
  其他页的取舍汇总在翻页条上; 左侧列表 «/» 或 Tab 收起(记 prefs),
  满足不了最小宽时自动收起一次;
· 左列表(S6): 第一行 全部/完全相同/画面相似, 第二行 未取舍/已处理
  (默认未取舍); 未取舍组永远排在已处理组前面; 已处理组可二次取舍;
  未取舍视图为空 → 「没有需要取舍的相似照片」+「查看已处理的 N 组」;
  重扫前后成员 PID 差集非空且组里有标记又有未标记(S7 新照片并入) →
  组头提示「本组有新加入的照片」; 初次就部分标记等无新增基线的情况
  用中性文案（不把「有标记也有未标记」误报成新增）;
· 次要动作: 移入隔离区(QuarantineDialog)/从库中移除记录(沿用旧确认
  文案与 remove_photo, 只删记录与缩略图, 原始文件绝不动);
· 窗口尺寸/最大化/列表收起/同步缩放用 prefs 记忆(键 dup_dialog),
  首次打开(无存档)直接最大化; 扫描先显示窗口再扫(singleShot(0),
  「正在扫描…」+等待光标); 缩略图懒加载+后台解码(512px 缓存优先,
  代际守卫丢弃过期结果); 入口不依赖时间线(侧栏可直接打开), 关闭时
  有改动自己 emit win.library_changed。
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from PySide6.QtCore import (QDate, QObject, QPoint, QPointF, QRect, QRectF,
                            QRunnable, QSize, Qt, QThread, QThreadPool, QTimer,
                            Signal)
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QImage, QKeySequence,
                           QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
                           QShortcut)
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel,
                               QMessageBox, QPushButton, QScrollArea,
                               QSizePolicy, QStackedWidget, QVBoxLayout,
                               QWidget)

from .. import theme
from ..core import prefs
from ..core.auto_cull import (WHY_KEEP_OUT_OF_SCOPE, WHY_KEEP_REJECTED,
                              WHY_KEEP_UNRECOGNIZED, WHY_NO_SCORES)
from ..core.dup_rules import (load_duplicate_groups, resolve_keep,
                              suggest_keep, suggest_key)
from ..core.mark_undo import MarkUndo
from ..db import DuplicateScanCancelled
from ..i18n import sname, t, tn
from ..media import ensure_thumbnail
from ..theme.widgets import (ElideLabel, SegmentedControl, ThemedDateEdit,
                             square_button)
from .viewer import ZoomableView

THRESHOLDS = (6, 8, 12)      # 精确/标准/宽松 → find_duplicates 阈值
GAP = 10                     # 照片块间距
TILE_MIN_W = 240             # 两行档位每张的期望最小宽(1280x820 口径)
PAGE = 8                     # ≥9 张的组每页张数(两行四列)
LIST_W = 300                 # 左侧组列表宽
LIST_W_COLLAPSED = 56        # 收起时只剩 «/» 按钮
PICKS_MARKED = ("keep", "pending", "reject")
ROW_THUMB = 96               # 列表行小图缓存档(46px 显示, 留放大余量)
ROW_CACHE_MAX = 3000         # 行小图缓存上限(张)
TILE_CACHE_MAX = 32          # 照片块大图缓存上限(张; 只留当前/最近几组)
ROW_VIEW_MARGIN = 2          # 列表可视区上下各多请求几行


def _font(w: QWidget, px: int, bold: bool = False) -> QFont:
    """自绘文字字体: 以控件自身字体为底(不能用 QFont(""), 会丢字族)。"""
    f = QFont(w.font())
    f.setPixelSize(px)
    f.setBold(bold)
    return f


def _elide_mid(s: str, limit: int = 32) -> str:
    """路径中间省略(尾部是文件夹名, 比右省略更有信息量)。
    32 字符≈200px: 1024 宽英文界面头部也放得下(再窄由 ElideLabel 省略)。"""
    if len(s) <= limit:
        return s
    half = max(4, (limit - 1) // 2)
    return s[:half] + "…" + s[-half:]


# 运行中的后台扫描线程(防 GC; app/controller.py 退出清单会逐个 stop)
_LIVE: list = []


def _live_discard(w) -> None:
    try:
        _LIVE.remove(w)
    except ValueError:
        pass


def _dlg_group_scope(dlg, g) -> set:
    """组内可修改 id(兼容只带 _groups 的测试桩)。"""
    fn = getattr(dlg, "_group_scope_ids", None)
    if callable(fn):
        return {int(p) for p in fn(g)}
    return {int(p) for p in (g.get("ids") or [])}


def _dlg_can_modify(dlg, pid) -> bool:
    fn = getattr(dlg, "_can_modify", None)
    if callable(fn):
        return bool(fn(pid))
    return True


def _dlg_scope_brief(dlg) -> str:
    fn = getattr(dlg, "_scope_brief", None)
    if callable(fn):
        try:
            return str(fn() or "")
        except Exception:
            return ""
    return ""


# ---------- SQLite 权威源 / 采用建议统一语义(RC4 模块二) ----------
# 这些 helper 只依赖对话框公开的少量属性(_lib/_groups/_marks/_pick_now/
# _group_scope_ids...), 兼容只带 _groups/_marks 的测试桩(verify_crosscheck_ui)。
def _dlg_pick(dlg, pid) -> str:
    """当前界面缓存的 pick(优先 _pick_now, 退 _marks)。"""
    fn = getattr(dlg, "_pick_now", None)
    if callable(fn):
        try:
            return (fn(pid) or "")
        except Exception:
            pass
    return ((getattr(dlg, "_marks", {}) or {}).get(int(pid), "") or "")


def _dlg_raw_keep(dlg, g, pick_of=None) -> int:
    """忽略 reject 的原始建议保留(用于识别「建议保留被标拒绝」)。"""
    if pick_of is None:
        pick_of = lambda p: _dlg_pick(dlg, p)   # noqa: E731
    ids = [int(p) for p in (g.get("ids") or [])]
    if not ids:
        return 0
    rows = g.get("rows") or {}
    if all(p not in rows for p in ids):
        k = g.get("keep")
        return int(k) if k is not None and int(k) in ids else ids[0]
    return suggest_keep(g, pick_of, exclude_reject=False)


def _dlg_resolve_keep(dlg, g, pick_of=None, scope=None):
    """统一解析当前建议保留 → (pid, status), 语义见 dup_rules.resolve_keep。"""
    if pick_of is None:
        pick_of = lambda p: _dlg_pick(dlg, p)   # noqa: E731
    if scope is None:
        scope = _dlg_group_scope(dlg, g)
    ids = [int(p) for p in (g.get("ids") or [])]
    if not ids:
        return None, "empty"
    rows = g.get("rows") or {}
    if all(p not in rows for p in ids):
        live = [p for p in ids if (pick_of(p) or "") != "reject"]
        if not live:
            return None, "all_rejected"
        k = g.get("keep")
        k = int(k) if k is not None and int(k) in live else live[0]
        if k not in scope:
            return k, "keep_out_of_scope"
        return k, "ok"
    return resolve_keep(g, pick_of, scope)


def _dlg_db_picks(dlg, ids) -> dict[int, str]:
    """从 SQLite 读最新 pick(唯一权威源); 批量事务执行前复核用。"""
    lib = getattr(dlg, "lib", None)
    if lib is None:
        return {}
    uniq = []
    for p in ids or []:
        p = int(p)
        if p not in uniq:
            uniq.append(p)
    out: dict[int, str] = {}
    for i in range(0, len(uniq), 500):
        chunk = uniq[i:i + 500]
        q = ",".join("?" * len(chunk))
        for r in lib.conn.execute(
                f"SELECT id, pick FROM photos WHERE id IN ({q})", chunk):
            out[int(r["id"])] = r["pick"] or ""
    return out


def _classify_exact_group(dlg, g, pick_of=None) -> dict:
    """完全相同组的采用建议分类(_adopt_group/_adopt_all 共用):

    category:
    · 'decided' 已有明确人工决定 → 保留现有决定, 不重复处理;
    · 'alt'     建议保留被标「拒绝」→ 排除后改选替代候选(仅未标记照片);
    · 'auto'    可安全自动采用(建议保留在范围内, 只有未标记照片待标拒绝);
    · 'manual'  需人工比较(建议保留在范围外 / 全部已标拒绝);
    · 'empty'   空组/无成员。
    返回 dict: category, ids(待标拒绝的未标记照片), group_ids, keep, why。"""
    if pick_of is None:
        pick_of = lambda p: _dlg_pick(dlg, p)   # noqa: E731
    ids = [int(p) for p in (g.get("ids") or [])]
    if not ids:
        return {"category": "empty", "ids": [], "group_ids": [], "keep": None,
                "why": ""}
    scope = _dlg_group_scope(dlg, g)
    picks = {p: (pick_of(p) or "") for p in ids}
    raw = _dlg_raw_keep(dlg, g, pick_of=pick_of)
    raw_pick = picks.get(raw, pick_of(raw) or "")
    has_kp = any(v in ("keep", "pending") for v in picks.values())
    has_rej = any(v == "reject" for v in picks.values())
    if has_kp:
        return {"category": "decided", "ids": ids, "group_ids": ids,
                "keep": raw, "why": "manual_decision"}
    if has_rej and raw_pick == "reject":
        live, st = _dlg_resolve_keep(dlg, g, pick_of, scope)
        if st == "ok":
            todo = [p for p in ids
                    if p in scope and p != live and picks.get(p, "") == ""]
            if not todo:
                return {"category": "decided", "ids": ids, "group_ids": ids,
                        "keep": live, "why": "already_done"}
            return {"category": "alt", "ids": todo, "group_ids": ids,
                    "keep": live, "why": "keep_rejected_replaced"}
        if st == "keep_out_of_scope":
            return {"category": "manual", "ids": ids, "group_ids": ids,
                    "keep": live, "why": WHY_KEEP_OUT_OF_SCOPE}
        return {"category": "manual", "ids": ids, "group_ids": ids,
                "keep": live, "why": WHY_KEEP_REJECTED}
    if has_rej:
        # 已有明确人工决定(非建议保留被标拒绝) → 保留, 不重复处理
        return {"category": "decided", "ids": ids, "group_ids": ids,
                "keep": raw, "why": "manual_decision"}
    live, st = _dlg_resolve_keep(dlg, g, pick_of, scope)
    if st == "keep_out_of_scope":
        return {"category": "manual", "ids": ids, "group_ids": ids,
                "keep": live, "why": WHY_KEEP_OUT_OF_SCOPE}
    if st == "all_rejected":
        return {"category": "manual", "ids": ids, "group_ids": ids,
                "keep": None, "why": WHY_KEEP_REJECTED}
    if st == "empty" or live is None:
        return {"category": "empty", "ids": [], "group_ids": [], "keep": None,
                "why": ""}
    todo = [p for p in ids
            if p in scope and p != live and picks.get(p, "") == ""]
    if not todo:
        return {"category": "decided", "ids": ids, "group_ids": ids,
                "keep": live, "why": "already_done"}
    return {"category": "auto", "ids": todo, "group_ids": ids,
            "keep": live, "why": "safe_auto"}


def _adopt_plan(dlg, pick_of=None) -> dict:
    """全部完全相同组四类分组(不静默跳过)。返回四类条目列表 dict。"""
    out = {"auto": [], "alt": [], "decided": [], "manual": []}
    for g in (getattr(dlg, "_groups", None) or []):
        if g.get("kind") != "exact":
            continue
        info = _classify_exact_group(dlg, g, pick_of=pick_of)
        info["g"] = g
        out[info["category"]].append(info)
    return out


def _dlg_open_manual(dlg, g, why="", keep=None):
    fn = getattr(dlg, "_open_manual_compare", None)
    if callable(fn):
        try:
            return fn(g, why=why, keep=keep)
        except Exception:
            return None
    return None


def _dlg_manual_summary(dlg, plan) -> str:
    parts = []
    n_dec = len(plan.get("decided") or [])
    n_auto = len(plan.get("auto") or [])
    n_alt = len(plan.get("alt") or [])
    n_man = len(plan.get("manual") or [])
    if n_auto or n_alt:
        parts.append(t(
            f"可自动采用 {n_auto + n_alt} 组（其中替代候选 {n_alt} 组）",
            f"{n_auto + n_alt} auto group(s) ({n_alt} via alternative keep)"))
    if n_dec:
        parts.append(t(f"保留已有决定 {n_dec} 组",
                       f"{n_dec} already decided (kept)"))
    if n_man:
        whys = {}
        for e in plan.get("manual") or []:
            whys[e.get("why") or ""] = whys.get(e.get("why") or "", 0) + 1
        sub = []
        if whys.get(WHY_KEEP_OUT_OF_SCOPE):
            sub.append(t(f"建议保留在范围外 {whys[WHY_KEEP_OUT_OF_SCOPE]} 组",
                         f"{whys[WHY_KEEP_OUT_OF_SCOPE]} keep out of scope"))
        if whys.get(WHY_KEEP_REJECTED):
            sub.append(t(f"建议保留被标拒绝且无可替代 {whys[WHY_KEEP_REJECTED]} 组",
                         f"{whys[WHY_KEEP_REJECTED]} keep rejected, no alternative"))
        rest = sum(v for k, v in whys.items()
                   if k not in (WHY_KEEP_OUT_OF_SCOPE, WHY_KEEP_REJECTED))
        if rest:
            sub.append(t(f"其他需人工 {rest} 组", f"{rest} other manual"))
        parts.append(t(f"需人工比较 {n_man} 组",
                       f"{n_man} need manual compare")
                     + (t("（", " (") + t(" · ", " · ").join(sub) + "）"
                        if sub else ""))
    return "；".join(parts) if parts else t("没有完全相同组",
                                             "No identical groups")


def _manual_reason_text(why: str) -> str:
    if why == WHY_KEEP_OUT_OF_SCOPE:
        return t("建议保留在日期范围外（操作范围外），无法安全自动处置",
                 "Suggested keep is outside the date range (operation "
                 "range); cannot be handled automatically")
    if why == WHY_KEEP_REJECTED:
        return t("建议保留已被标「拒绝」且没有可替代候选",
                 "Suggested keep is marked rejected and no alternative remains")
    if why == WHY_KEEP_UNRECOGNIZED:
        return t("建议保留那张识别不到鸟", "Suggested keep is unrecognized")
    if why == WHY_NO_SCORES:
        return t("组内缺少评分依据", "No scores to base a suggestion on")
    return t("需人工比较决定", "Needs manual comparison")


def _adopt_all_scope_text(dlg) -> str:
    base = t(
        "作用域：当前查重结果中的全部完全相同组（不随左侧「全部/完全相同/"
        "画面相似」「未取舍/已处理」筛选变化；受日期范围约束）",
        "Scope: all identical groups in the current duplicate scan (not "
        "affected by the left-side scope/stage filters; date range applies)")
    sc = _dlg_scope_brief(dlg)
    if sc:
        base += "\n" + sc
    return base


def _adopt_reason_text(dlg, g) -> str:
    if getattr(dlg, "_scanning", False):
        return ""
    groups = getattr(dlg, "_groups", None) or []
    exacts = [x for x in groups if x.get("kind") == "exact"]
    if not exacts:
        return t(
            "没有完全相同组：采用建议仅适用于完全相同组；画面相似组请逐张"
            "取舍或按 C 择优对比。",
            "No identical groups: apply-suggestion works on identical "
            "groups only; cull similar groups one by one or press C to "
            "compare.")
    if g is None:
        return t("选择一组后可用「采用建议(本组)」（仅完全相同组）。",
                 "Select a group to use Apply (group) (identical groups "
                 "only).")
    if g.get("kind") != "exact":
        return t(
            "当前组是画面相似组：相似组不做自动采用，请逐张取舍或按 C "
            "择优对比。",
            "This is a similar group: suggestions are not auto-applied to "
            "similar groups — cull one by one or press C to compare.")
    info = _classify_exact_group(dlg, g)
    cat = info.get("category")
    why = info.get("why") or ""
    if cat == "decided":
        if why == "already_done":
            return t("当前组没有需要标为「拒绝」的未标记照片。",
                     "No unmarked photos are left to mark reject in this "
                     "group.")
        return t(
            "当前组已有明确人工决定（保留/待定/拒绝）：采用建议会保留现有"
            "决定，不重复处理。",
            "This group already has explicit manual decisions (keep/pending/"
            "reject): apply-suggestion keeps them and will not reprocess.")
    if cat == "manual":
        return t(
            "当前组需人工比较：「" + _manual_reason_text(why) + "」——请点击"
            "「采用建议(本组)」或按 D 进入比较界面决定。",
            "This group needs a manual comparison: " + _manual_reason_text(why)
            + " — click Apply (group) or press D to open the compare view.")
    if cat == "alt":
        return t(
            "当前组建议保留已被标「拒绝」：采用建议将改选替代候选（按建议"
            "排序次位），其余未标记照片标为「拒绝」。",
            "The suggested keep here is marked rejected: apply-suggestion will "
            "switch to the next alternative candidate and mark the other "
            "unmarked photos rejected.")
    if cat == "auto":
        return t(
            "采用建议：保留建议照片，其余未标记照片标为「拒绝」（仅当前"
            "完全相同组；不覆盖任何人工决定）。",
            "Apply suggestion: keep the suggested photo and mark other "
            "unmarked photos rejected (current identical group only; never "
            "overwrites manual decisions).")
    return ""


class _DupScanWorker(QThread):
    """后台查重扫描: find_duplicates + load_duplicate_groups 一次跑完
    (查重/建组/懒算 phash 都不占 UI 线程), 结果经 got 信号回主线程;
    退出前 finally 关闭本线程的 thread-local 数据库连接。progress 透传
    find_duplicates 的进度; stop() 置取消标志(find_duplicates 在阶段/
    取 phash/逐对比较边界检查并抛 DuplicateScanCancelled)。"""

    got = Signal(object)
    progress = Signal(int, int, str)

    def __init__(self, lib, threshold: int, date_from=None, date_to=None,
                 parent=None):
        super().__init__(parent)
        self.lib = lib
        self.threshold = int(threshold)
        self.date_from = (date_from or "").strip() or None
        self.date_to = (date_to or "").strip() or None
        self._cancel = threading.Event()

    def stop(self):
        self._cancel.set()

    def run(self):
        out = {"res": None, "groups": None, "error": "", "cancelled": False,
               "threshold": self.threshold,
               "date_from": self.date_from or "",
               "date_to": self.date_to or ""}

        def _prog(done, total, stage=""):
            try:
                self.progress.emit(int(done), int(total), str(stage))
            except RuntimeError:
                pass

        try:
            res = self.lib.find_duplicates(
                similar_threshold=self.threshold,
                date_from=self.date_from, date_to=self.date_to,
                progress=_prog, cancel=self._cancel)
            if self._cancel.is_set():
                out["cancelled"] = True
            else:
                out["res"] = res
                out["groups"] = load_duplicate_groups(self.lib, res)
        except DuplicateScanCancelled:
            out["cancelled"] = True
        except Exception as exc:
            out["error"] = str(exc)
        finally:
            self.lib.close_thread_conn()
        try:
            self.got.emit(out)
        except RuntimeError:
            pass


class _PicSignals(QObject):
    # pid, 代数, 缩略图档位, QImage(None=拿不到图)
    ready = Signal(int, int, int, object)


class _FullSignals(QObject):
    # 择优对比原图解码: pid, 代数, QImage(None=读不出)
    ready = Signal(int, int, object)


class _ThumbJob(QRunnable):
    """后台生成/读取一张缩略图(时间线 _ThumbJob 同套路: 线程池+信号回传;
    绝不碰数据库和控件)。size=96(列表行小图) / 512 / 1024(照片块,
    按实际显示大小选档, 两档都有磁盘缓存)。"""

    def __init__(self, root, pid, path, fhash, size, gen, sig, stop):
        super().__init__()
        self._root, self._pid, self._path = root, pid, path
        self._fhash, self._size = fhash, size
        self._gen, self._sig, self._stop = gen, sig, stop

    def run(self):
        img = None
        try:
            if not self._stop.get("stop"):
                tp = ensure_thumbnail(self._root, self._path, self._fhash,
                                      self._size)
                if tp is not None:
                    img = QImage(str(tp))
        except Exception:
            img = None
        if self._stop.get("stop"):
            return
        try:
            self._sig.ready.emit(self._pid, self._gen, self._size, img)
        except RuntimeError:
            pass


class _FullJob(QRunnable):
    """择优对比: 后台解码**原图**(QImage 线程安全), 回界面线程转 QPixmap。"""

    def __init__(self, path, pid, gen, sig, stop):
        super().__init__()
        self._path, self._pid, self._gen = path, pid, gen
        self._sig, self._stop = sig, stop

    def run(self):
        img = None
        try:
            if not self._stop.get("stop"):
                img = QImage(self._path)
        except Exception:
            img = None
        if self._stop.get("stop"):
            return
        try:
            self._sig.ready.emit(self._pid, self._gen, img)
        except RuntimeError:
            pass


class SyncView(ZoomableView):
    """带「视角变化」信号的缩放视图: 择优对比两边同步缩放用。"""

    moved = Signal()

    def wheelEvent(self, e):
        super().wheelEvent(e)
        self.moved.emit()

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        if e.buttons() & Qt.LeftButton:
            self.moved.emit()

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        self.moved.emit()

    def mouseDoubleClickEvent(self, e):
        super().mouseDoubleClickEvent(e)
        self.moved.emit()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._user_zoomed:        # 自动适配态两边各自 refit, 不需要同步
            self.moved.emit()


class PhotoTile(QWidget):
    """并排对比的照片块: 整幅可见不裁切 + 叠层信息(序号/时间/建议/信息条)
    + 状态(拒绝=变暗+红框+✕; 焦点=蓝框; 网格布局由对话框统一摆放)。"""

    def __init__(self, dlg, pid: int, parent=None):
        super().__init__(parent)
        self._dlg = dlg
        self.pid = int(pid)
        self.idx = 0                # 页内序号(0基, 圆标=idx+1)
        self.meta: dict = {}
        self.is_drop = False
        self.is_focus = False
        self.sugg_keep = False
        self.sugg_drop = False
        self.is_out_scope = False
        self._video = False
        self._failed = False        # 缩略图最终加载失败: 占位并支持点击重试
        self._pm: QPixmap | None = None
        self._disp: QPixmap | None = None
        self.setCursor(Qt.PointingHandCursor)

    def set_index(self, i: int):
        self.idx = int(i)

    def set_pixmap(self, pm):
        self._pm = pm
        if pm is not None and not pm.isNull():
            self._failed = False
        self._rescale()

    def set_failed(self, on: bool):
        on = bool(on)
        if on != self._failed:
            self._failed = on
            self.update()

    def _rescale(self):
        if self._pm is not None and not self._pm.isNull() \
                and self.width() > 4 and self.height() > 4:
            self._disp = self._pm.scaled(
                self.width(), self.height(), Qt.KeepAspectRatio,
                Qt.SmoothTransformation)
        else:
            self._disp = None
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._rescale()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            if self._failed:
                fn = getattr(self._dlg, "_retry_tile_thumb", None)
                if callable(fn):
                    try:
                        fn(self)
                    except Exception:
                        pass
            self._dlg.tile_clicked(self)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._dlg.tile_double_clicked(self)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        w, h = self.width(), self.height()
        rect = QRectF(0, 0, w, h)
        path = QPainterPath()
        path.addRoundedRect(rect, 8, 8)
        p.setClipPath(path)
        p.fillRect(rect, QColor(theme.FILL))
        if self._disp is not None:
            p.drawPixmap(QPointF((w - self._disp.width()) / 2,
                                 (h - self._disp.height()) / 2), self._disp)
        elif self._video:
            p.setPen(QColor(theme.LABEL_3))
            p.setFont(_font(self, 24))
            p.drawText(rect.adjusted(0, 0, 0, -24), Qt.AlignCenter, "▶")
        if self._disp is None and self._failed:
            # RC4 模块三: 最终失败给明确占位态(不永久空白), 点击重试
            p.setPen(QColor(theme.LABEL_2))
            p.setFont(_font(self, 12))
            msg = t("缩略图不可用（点击重试）",
                    "Thumbnail unavailable (click to retry)")
            box = rect.adjusted(4, 0, -4, -4)
            if self._video:
                box = QRectF(0, h / 2 + 4, w, max(18, h / 2 - 8))
            p.drawText(box, Qt.AlignCenter | Qt.TextWordWrap, msg)
        p.setClipping(False)

        m = self.meta or {}
        # 左上: 序号圆标
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.BLUE))
        p.drawEllipse(QRectF(8, 8, 22, 22))
        p.setPen(QColor("white"))
        p.setFont(_font(self, 12, True))
        p.drawText(QRectF(8, 8, 22, 22), Qt.AlignCenter, str(self.idx + 1))
        # 右上: 时间 HH:MM:SS
        tstr = m.get("time") or ""
        if tstr:
            fm = QFontMetrics(_font(self, 11))
            tw = fm.horizontalAdvance(tstr) + 12
            pill = QRectF(w - tw - 8, 10, tw, 18)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 150))
            p.drawRoundedRect(pill, 9, 9)
            p.setPen(QColor("white"))
            p.setFont(_font(self, 11))
            p.drawText(pill, Qt.AlignCenter, tstr)

        # 顶部中间: 建议保留(金冠) / 完全相同组的「建议拒绝」(红标)
        if self.sugg_keep:
            txt = t("建议保留", "Suggested")
            f = _font(self, 11, True)
            fm = QFontMetrics(f)
            tw = fm.horizontalAdvance(txt) + 30
            pill = QRectF((w - tw) / 2, 10, tw, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FFD60A"))
            p.drawRoundedRect(pill, 10, 10)
            cx, cy = pill.x() + 8, pill.y() + 10
            pts = [QPointF(cx - 5, cy + 3), QPointF(cx - 5, cy - 2),
                   QPointF(cx - 2.5, cy), QPointF(cx, cy - 4),
                   QPointF(cx + 2.5, cy), QPointF(cx + 5, cy - 2),
                   QPointF(cx + 5, cy + 3)]
            p.setBrush(QColor("#7A5800"))
            p.drawPolygon(QPolygonF(pts))
            p.setPen(QColor("#5B4000"))
            p.setFont(f)
            p.drawText(QRectF(pill.x() + 17, pill.y(), tw - 17, pill.height()),
                       Qt.AlignVCenter, txt)
        elif self.sugg_drop:
            txt = t("建议拒绝", "Duplicate")
            f = _font(self, 11, True)
            fm = QFontMetrics(f)
            tw = fm.horizontalAdvance(txt) + 12
            pill = QRectF((w - tw) / 2, 10, tw, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.RED))
            p.drawRoundedRect(pill, 10, 10)
            p.setPen(QColor("white"))
            p.setFont(f)
            p.drawText(pill, Qt.AlignCenter, txt)

        # 日期范围外的照片: 灰色角标(仅作比较/推荐上下文, 不会被修改)
        if self.is_out_scope:
            txt = t("范围外 · 仅参考", "Out of range · context")
            f = _font(self, 10, True)
            fm = QFontMetrics(f)
            tw = fm.horizontalAdvance(txt) + 12
            oy = 34 if (self.sugg_keep or self.sugg_drop) else 10
            pill = QRectF((w - tw) / 2, oy, tw, 18)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(60, 60, 67, 210))
            p.drawRoundedRect(pill, 9, 9)
            p.setPen(QColor("white"))
            p.setFont(f)
            p.drawText(pill, Qt.AlignCenter, txt)

        # 底部信息条: 星级 / 美学 / 保留-待定小标 | 文件名(右省略)
        bh = 22
        bar = QRectF(0, h - bh, w, bh)
        p.fillRect(bar, QColor(0, 0, 0, 140))
        fm = QFontMetrics(_font(self, 11))
        x = 8.0
        rating = int(m.get("rating") or 0)
        if rating > 0:
            stars = "★" * min(5, rating) + "☆" * max(0, 5 - rating)
            p.setPen(QColor("#FFD60A"))
            p.setFont(_font(self, 11))
            p.drawText(QRectF(x, h - bh, w - x, bh), Qt.AlignVCenter, stars)
            x += fm.horizontalAdvance(stars) + 6
        if m.get("aesthetic") is not None:
            atxt = t(f"美学 {float(m['aesthetic']):.0f}",
                     f"AI {float(m['aesthetic']):.0f}")
            p.setPen(QColor("white"))
            p.setFont(_font(self, 11))
            p.drawText(QRectF(x, h - bh, w - x, bh), Qt.AlignVCenter, atxt)
            x += fm.horizontalAdvance(atxt) + 8
        pick = m.get("pick") or ""
        if pick in ("keep", "pending") and not self.is_drop:
            btxt = t("保留", "Keep") if pick == "keep" else t("待定", "Pending")
            bcol = QColor(theme.GREEN) if pick == "keep" \
                else QColor(theme.ORANGE)
            pw = fm.horizontalAdvance(btxt) + 10
            pill = QRectF(x, h - bh + 3, pw, bh - 6)
            p.setPen(Qt.NoPen)
            p.setBrush(bcol)
            p.drawRoundedRect(pill, 8, 8)
            p.setPen(QColor("white"))
            p.setFont(_font(self, 10, True))
            p.drawText(pill, Qt.AlignCenter, btxt)
            x += pw + 6
        name = m.get("loc") or m.get("name") or ""
        if name:
            mode = Qt.ElideMiddle if m.get("elide_mid") else Qt.ElideRight
            el = fm.elidedText(name, mode, max(0, int(w - x - 8)))
            p.setPen(QColor("white"))
            p.setFont(_font(self, 11))
            p.drawText(QRectF(x, h - bh, w - x - 8, bh),
                       Qt.AlignVCenter | Qt.AlignRight, el)

        # 状态: 拒绝 = 整体变暗约45% + 红框 + 居中大红✕
        if self.is_drop:
            p.fillRect(rect, QColor(0, 0, 0, 115))
            pen = QPen(QColor(theme.RED))
            pen.setWidth(max(4, min(w, h) // 24))
            p.setPen(pen)
            ln = min(w, h) * 0.20
            cx, cy = w / 2, h / 2
            p.drawLine(QPointF(cx - ln, cy - ln), QPointF(cx + ln, cy + ln))
            p.drawLine(QPointF(cx - ln, cy + ln), QPointF(cx + ln, cy - ln))
            p.setPen(QPen(QColor(theme.RED), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 8, 8)
        elif self.sugg_drop:
            # 完全相同组里「建议拒绝」: 虚线红框提示(不代劳)
            p.setPen(QPen(QColor(theme.RED), 2, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 8, 8)
        if self.is_focus:
            p.setPen(QPen(QColor(theme.BLUE), 2.5))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 8, 8)
        p.end()


class GroupRow(QWidget):
    """左侧组列表一行: 叠3缩略图 + 鸟种名/日期/N张 + 状态小字。
    decided(任意一张有标记=已处理)的行打勾并稍微变淡(S6)。"""

    H = 60

    def __init__(self, dlg, g, info: dict):
        super().__init__()
        self._dlg = dlg
        self.g = g
        self._active = False
        self._decided = bool(info["decided"])
        self._status = info["status"]
        self._title = info["title"]
        self._date = info["date"]
        self._count = info["count"]
        self._thumb_pids = list(info["thumb_pids"])
        self._thumbs_scaled = [None, None, None]
        self._thumbs_failed = [False, False, False]
        self.setFixedHeight(self.H)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(info["tip"])
        # RC4 模块三 #5a: 创建/重建行立即从行小图缓存回填(缓存命中不再空白)
        self.refresh_thumbs()

    def set_active(self, on: bool):
        if on != self._active:
            self._active = on
            self.update()

    def set_status(self, text: str, decided: bool):
        self._status = text
        self._decided = decided
        self.update()

    def refresh_thumbs(self):
        """行小图来自 96px 缓存, 在这里一次性预缩到 46px(R1a: paintEvent
        不做 scaled)。RC4: 记录失败占位态供 paintEvent 绘制。"""
        fh_map = getattr(self._dlg, "_fh_map", {}) or {}
        cache = getattr(self._dlg, "_row_thumbs", {}) or {}
        failed = getattr(self._dlg, "_row_failed", set()) or set()
        self._thumbs_scaled = []
        self._thumbs_failed = []
        for p in self._thumb_pids:
            fh = fh_map.get(p)
            pm = cache.get(fh)
            if pm is not None and not pm.isNull():
                self._thumbs_scaled.append(
                    pm.scaled(46, 46, Qt.KeepAspectRatio,
                              Qt.SmoothTransformation))
                self._thumbs_failed.append(False)
            else:
                self._thumbs_scaled.append(None)
                self._thumbs_failed.append(bool(fh and fh in failed))
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            if any(self._thumbs_failed):
                fn = getattr(self._dlg, "_retry_row_thumbs", None)
                if callable(fn):
                    try:
                        fn(self)
                    except Exception:
                        pass
            self._dlg.select_group(self)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        w, h = self.width(), self.height()
        if self._active:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.HOVER))
            p.drawRoundedRect(QRectF(0, 0, w, h), 10, 10)
            p.fillRect(QRectF(0, 5, 3, h - 10), QColor(theme.BLUE))
        # 叠层缩略图(最多3张; 先画后面的, 首张压在最前)
        for i in (2, 1, 0):
            pm = self._thumbs_scaled[i] if i < len(self._thumbs_scaled) else None
            r = QRectF(8 + i * 13, 6, 46, 46)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.FILL))
            p.drawRoundedRect(r, 8, 8)
            if pm is not None and not pm.isNull():
                scaled = pm.scaled(int(r.width()), int(r.height()),
                                   Qt.KeepAspectRatio, Qt.SmoothTransformation)
                clip = QPainterPath()
                clip.addRoundedRect(r, 8, 8)
                p.setClipPath(clip)
                p.drawPixmap(QPointF(r.x() + (r.width() - scaled.width()) / 2,
                                     r.y() + (r.height() - scaled.height()) / 2),
                             scaled)
                p.setClipping(False)
            elif i < len(self._thumbs_failed) and self._thumbs_failed[i]:
                # 缩略图加载失败占位(不永久空白)
                p.setPen(QColor(theme.LABEL_3))
                p.setFont(_font(self, 16, True))
                p.drawText(r, Qt.AlignCenter, "!")
            p.setPen(QPen(QColor(theme.SEP), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r, 8, 8)
        x = 8 + 46 + 26 + 8
        alpha = 150 if self._decided else 255

        def col(c):
            cc = QColor(c)
            cc.setAlpha(alpha)
            return cc

        fm13 = QFontMetrics(_font(self, 13, True))
        fm11 = QFontMetrics(_font(self, 11))
        count_w = fm11.horizontalAdvance(self._count)
        date_w = fm11.horizontalAdvance(self._date)
        title_w = max(20, int(w - x - 8 - count_w - 8 - date_w - 8))
        p.setFont(_font(self, 13, True))
        p.setPen(col(theme.LABEL))
        p.drawText(QRectF(x, 7, title_w, 18), Qt.AlignVCenter,
                   fm13.elidedText(self._title, Qt.ElideRight, title_w))
        p.setFont(_font(self, 11))
        p.setPen(col(theme.LABEL_2))
        p.drawText(QRectF(w - 8 - count_w - 6 - date_w, 9, date_w, 16),
                   Qt.AlignVCenter | Qt.AlignRight, self._date)
        p.drawText(QRectF(w - 8 - count_w, 9, count_w, 16),
                   Qt.AlignVCenter | Qt.AlignRight, self._count)
        # 第二行小字状态: 已处理打勾(绿) + 摘要
        p.setFont(_font(self, 11))
        if self._decided:
            p.setPen(col(theme.GREEN))
            p.drawText(QRectF(x, 30, 16, 18), Qt.AlignVCenter, "✓")
            p.setPen(col(theme.LABEL_2))
            p.drawText(QRectF(x + 16, 30, max(10, w - x - 24), 18),
                       Qt.AlignVCenter, self._status)
        else:
            p.setPen(col(theme.LABEL_2))
            p.drawText(QRectF(x, 30, max(10, w - x - 8), 18),
                       Qt.AlignVCenter, self._status)
        p.end()


class _TileHost(QWidget):
    """照片网格宿主: 尺寸变化重排 + ≥9 张时滚轮翻页。"""

    def __init__(self, dlg):
        super().__init__()
        self._dlg = dlg
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._dlg._relayout_tiles()

    def wheelEvent(self, e):
        self._dlg._host_wheel(e)


class GroupView(QWidget):
    """一组对比页: 组头(第i/N·鸟种·时间范围·徽标·提示·文件夹) + 页栈
    (0=照片网格+翻页条, 1=择优对比)。"""

    def __init__(self, dlg):
        super().__init__()
        self._dlg = dlg
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 4, 14, 4)
        v.setSpacing(6)
        # ---- 组头 ----
        head = QHBoxLayout()
        head.setSpacing(10)
        self.pos_lab = QLabel("")
        self.pos_lab.setStyleSheet(f"font-size:15px;font-weight:700;"
                                   "background:transparent;")
        head.addWidget(self.pos_lab)
        self.sp_lab = QLabel("")
        self.sp_lab.setStyleSheet(f"font-size:15px;font-weight:700;"
                                  f"color:{theme.LABEL};"
                                  "background:transparent;")
        head.addWidget(self.sp_lab)
        self.range_lab = QLabel("")
        self.range_lab.setStyleSheet(f"color:{theme.LABEL_2};font-size:13px;"
                                     "background:transparent;")
        head.addWidget(self.range_lab)
        self.badge_lab = QLabel("")
        head.addWidget(self.badge_lab)
        self.hint_lab = QLabel("")
        self.hint_lab.setStyleSheet(f"color:{theme.LABEL_2};font-size:12px;"
                                    "background:transparent;")
        head.addWidget(self.hint_lab)
        head.addStretch(1)
        self.folder_lab = ElideLabel("")
        # Preferred(非 Ignored): 宽窗口按 sizeHint 显示, 放不下时才收缩省略
        self.folder_lab.setSizePolicy(QSizePolicy.Policy.Preferred,
                                      QSizePolicy.Policy.Preferred)
        self.folder_lab.setStyleSheet(f"color:{theme.LABEL_2};font-size:12px;"
                                      "background:transparent;")
        head.addWidget(self.folder_lab)
        v.addLayout(head)
        # R7(规格 5.7/8.7 C-31): 组标题行下方、照片区上方常驻图例; 无组空态
        # 由 main_stack 的 _EmptyState 接管(本 GroupView 不可见), 不显示图例
        self.legend_lab = QLabel(t(
            "图例：🟡 金标 = 建议保留 · 红色虚线框 = 建议标「拒绝」（还没"
            "执行）· 红色实线框 = 已标「拒绝」· 蓝框 = 键盘焦点",
            "Legend: gold badge = suggested keep · red dashed frame = "
            "suggested reject (not applied) · red solid frame = marked rejected · "
            "blue frame = keyboard focus"))
        self.legend_lab.setObjectName("Hint")
        self.legend_lab.setWordWrap(True)
        self.legend_lab.setStyleSheet(
            f"color:{theme.LABEL_2};font-size:12px;background:transparent;")
        v.addWidget(self.legend_lab)
        # ---- 页栈 ----
        self.stack = QStackedWidget()
        # 页0: 照片网格 + 翻页条
        pg = QWidget()
        pv = QVBoxLayout(pg)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(4)
        self.host = _TileHost(dlg)
        pv.addWidget(self.host, 1)
        pager = QHBoxLayout()
        pager.setSpacing(8)
        self.prev_btn = square_button("‹", 30)
        self.prev_btn.setToolTip(t("上一页（照片区滚轮也可翻页）",
                                   "Previous page (mouse wheel over the "
                                   "photos also flips)"))
        self.prev_btn.setAccessibleName(self.prev_btn.toolTip())
        self.prev_btn.clicked.connect(lambda: dlg._flip_page(-1))
        pager.addWidget(self.prev_btn)
        self.next_btn = square_button("›", 30)
        self.next_btn.setToolTip(t("下一页（照片区滚轮也可翻页）",
                                   "Next page (mouse wheel over the "
                                   "photos also flips)"))
        self.next_btn.setAccessibleName(self.next_btn.toolTip())
        self.next_btn.clicked.connect(lambda: dlg._flip_page(1))
        pager.addWidget(self.next_btn)
        self.page_lab = QLabel("")
        self.page_lab.setStyleSheet(f"color:{theme.LABEL_2};font-size:12px;"
                                    "background:transparent;")
        pager.addWidget(self.page_lab)
        self.page_sum = QLabel("")
        self.page_sum.setObjectName("Hint")
        pager.addWidget(self.page_sum)
        pager.addStretch(1)
        pv.addLayout(pager)
        self.pager_widgets = [self.prev_btn, self.next_btn, self.page_lab,
                              self.page_sum]
        self.stack.addWidget(pg)
        # 页1: 择优对比(左=当前最优, 右=挑战者; ZoomableView 同步缩放)
        cp = QWidget()
        cv = QVBoxLayout(cp)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(6)
        self.cmp_prog = QLabel("")
        self.cmp_prog.setStyleSheet(f"color:{theme.LABEL};font-size:13px;"
                                    "font-weight:600;background:transparent;")
        cv.addWidget(self.cmp_prog)
        body = QHBoxLayout()
        body.setSpacing(10)
        self.view_l = SyncView()
        self.view_l.setMinimumSize(280, 240)
        self.info_l = QLabel("")
        self.info_l.setStyleSheet(f"color:{theme.LABEL_2};font-size:12px;"
                                  "background:transparent;")
        self.view_r = SyncView()
        self.view_r.setMinimumSize(280, 240)
        self.info_r = QLabel("")
        self.info_r.setStyleSheet(f"color:{theme.LABEL_2};font-size:12px;"
                                  "background:transparent;")
        for view, info in ((self.view_l, self.info_l),
                           (self.view_r, self.info_r)):
            colw = QVBoxLayout()
            colw.setSpacing(4)
            colw.addWidget(view, 1)
            colw.addWidget(info)
            body.addLayout(colw, 1)
            view.moved.connect(self._moved)
        cv.addLayout(body, 1)
        ctl = QHBoxLayout()
        ctl.setSpacing(10)
        self.sync_chk = QCheckBox(t("同步缩放", "Sync zoom"))
        self.sync_chk.setChecked(True)
        self.sync_chk.toggled.connect(dlg._sync_toggled)
        ctl.addWidget(self.sync_chk)
        self.cmp_exit_btn = QPushButton(t("退出对比 (Esc)", "Exit (Esc)"))
        self.cmp_exit_btn.setAutoDefault(False)
        self.cmp_exit_btn.setFocusPolicy(Qt.NoFocus)
        self.cmp_exit_btn.clicked.connect(dlg._cmp_exit)
        ctl.addWidget(self.cmp_exit_btn)
        self.cmp_keys = QLabel(t(
            "→/K 挑战者更好 · X 挑战者拒绝 · 空格 跳过 · ← 回退 · "
            "回车 完成 · Esc 退出",
            "→/K challenger wins · X reject challenger · Space skip · "
            "← undo step · Enter finish · Esc exit"))
        self.cmp_keys.setObjectName("Hint")
        ctl.addWidget(self.cmp_keys, 1)
        cv.addLayout(ctl)
        self.stack.addWidget(cp)
        v.addWidget(self.stack, 1)

    def _moved(self):
        self._dlg._cmp_sync(self.sender())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._dlg._maybe_autocollapse()   # 摆不下时自动收起一次列表(S2)

    def set_badge(self, kind: str):
        if kind == "exact":
            txt, col = t("完全相同", "Identical"), theme.RED
        else:
            txt, col = t("画面相似", "Similar"), theme.BLUE
        # V07-③/硬规则3: 压在亮色填充上的文字用 ON_ACCENT(白字压 RED 只有
        # 3.4~3.6:1); 蓝底白字属硬规则1① 的品牌色例外, 保持不变
        fg = "white" if col == theme.BLUE else theme.ON_ACCENT
        self.badge_lab.setText(txt)
        self.badge_lab.setStyleSheet(
            f"color:{fg};background:{col};border-radius:9px;"
            f"font-size:12px;font-weight:700;padding:2px 10px;")

    def set_header(self, g, pos: int, total: int):
        self.pos_lab.setText(t(f"第 {pos + 1} / {total} 组",
                               f"Group {pos + 1} / {total}"))
        sp = ""
        for p in g["ids"]:
            r = g["rows"][p]
            if r["main_code"]:
                sp = sname(r["sp_cn"], r["sp_en"])
                break
        self.sp_lab.setText(sp)
        tss = sorted((g["rows"][p]["taken_at"] or "")[:19] for p in g["ids"])
        a, b = (tss[0], tss[-1]) if tss else ("", "")
        if not a:
            rng = ""
        elif a == b:
            rng = a
        elif a[:10] == b[:10]:
            rng = f"{a} – {b[11:]}"
        else:
            rng = f"{a} – {b}"
        self.range_lab.setText(rng)
        self.set_badge(g["kind"])
        common = g.get("common") or ""
        self.folder_lab.setText(_elide_mid(common))
        self.folder_lab.setToolTip(common)
        self.stack.setCurrentIndex(0)
        self.update_hint()

    def update_hint(self):
        """组头提示行: 列表收起 > 大组建议择优 > 新照片并入(S7)。"""
        dlg = self._dlg
        if dlg._collapsed:
            self.hint_lab.setText(t("列表已收起：按 Tab 或 » 展开",
                                    "List hidden: Tab or » to show it"))
            self.hint_lab.setStyleSheet(
                f"color:{theme.LABEL_2};font-size:12px;background:transparent;")
            return
        g = dlg._cur_group()
        if g is not None and len(g["ids"]) > PAGE and not dlg._cmp_on:
            self.hint_lab.setText(t(
                f"这组有 {len(g['ids'])} 张，按 C 两两择优",
                f"{len(g['ids'])} photos here — press C to compare pairwise"))
            self.hint_lab.setStyleSheet(
                f"color:{theme.ORANGE_TEXT};font-size:12px;background:transparent;")
            return
        if g is not None:
            n = len(g["ids"])
            marked = sum(1 for p in g["ids"]
                         if dlg._pick_now(p) in PICKS_MARKED)
            added = set(g.get("new_ids") or ())
            if added:
                # 5.2: 只有重扫前后真实成员 PID 差集非空才提示「新加入」,
                # 不能把「有标记也有未标记」误当新增成员。
                if 0 < marked < n:
                    self.hint_lab.setText(t(
                        "本组有新加入的照片（有标记也有未标记）",
                        "New photos joined this group (some marked, some not)"))
                else:
                    self.hint_lab.setText(t(
                        "本组有新加入的照片",
                        "New photos joined this group"))
                self.hint_lab.setStyleSheet(
                    f"color:{theme.ORANGE_TEXT};font-size:12px;"
                    "background:transparent;")
                return
            if 0 < marked < n:
                # 初次打开就已部分标记 / 重扫无新增时, 用语义准确的中性文案
                self.hint_lab.setText(t(
                    "本组部分照片已标记，仍有未标记的照片",
                    "Some photos in this group are marked, some are not"))
                self.hint_lab.setStyleSheet(
                    f"color:{theme.LABEL_2};font-size:12px;"
                    "background:transparent;")
                return
        self.hint_lab.setText("")


class _EmptyState(QWidget):
    """空态: 没找到 / 默认视图全处理完 / 筛选无结果 / 正在扫描。"""

    def __init__(self, dlg):
        super().__init__()
        self._dlg = dlg
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 24, 24, 24)
        v.setSpacing(10)
        v.addStretch(2)
        self.big = QLabel("")
        self.big.setAlignment(Qt.AlignCenter)
        self.big.setStyleSheet(f"font-size:18px;font-weight:700;"
                               "background:transparent;")
        v.addWidget(self.big)
        self.sub = QLabel("")
        self.sub.setAlignment(Qt.AlignCenter)
        self.sub.setWordWrap(True)
        self.sub.setStyleSheet(f"color:{theme.LABEL_2};font-size:13px;"
                               "background:transparent;")
        v.addWidget(self.sub)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch(1)
        self.rescan_btn = QPushButton(t("重新扫描", "Rescan"))
        self.rescan_btn.clicked.connect(dlg._scan)
        row.addWidget(self.rescan_btn)
        self.see_btn = QPushButton("")
        self.see_btn.clicked.connect(dlg._see_decided)
        row.addWidget(self.see_btn)
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(3)

    def set_mode(self, mode: str, n_dec: int = 0):
        if mode == "scanning":
            self.big.setText(t("正在扫描…", "Scanning…"))
            self.sub.setText("")
            self.rescan_btn.setVisible(False)
            self.see_btn.setVisible(False)
        elif mode == "none":
            self.big.setText(t("没有找到重复或相似的照片",
                               "No duplicate or similar photos found"))
            self.sub.setText(t(
                "完全相同=同内容哈希的文件（含重复导入）；画面相似=同月内"
                "画面接近（不同裁切/重新导出）。相似照片≠重复照片，"
                "是否取舍由你逐组决定。",
                "Identical = same content hash (incl. re-imports); similar "
                "= close perceptual hash within a month. Similar is not "
                "duplicate — you decide group by group."))
            self.rescan_btn.setVisible(True)
            self.see_btn.setVisible(False)
        elif mode == "alldone":
            self.big.setText(t("没有需要取舍的相似照片",
                               "Nothing left to cull"))
            self.sub.setText(t(
                "当前视图没有未取舍的组；已处理的组随时可以回头二次取舍。",
                "No undecided groups in this view; processed groups can "
                "be revisited anytime."))
            self.rescan_btn.setVisible(True)
            self.see_btn.setText(tn(
                f"查看已处理的 {n_dec} 组", f"View {n_dec} processed group",
                f"View {n_dec} processed groups", n_dec))
            self.see_btn.setVisible(True)
        else:
            self.big.setText(t("当前筛选下没有组",
                               "No groups match the filter"))
            self.sub.setText("")
            self.rescan_btn.setVisible(True)
            self.see_btn.setVisible(False)


class DupDialog(QDialog):
    def __init__(self, lib, win, *, date_from=None, date_to=None,
                 range_source=None):
        super().__init__(win)
        self.lib = lib
        self.win = win
        self._res = {"exact": [], "similar": [], "scanned": 0}
        self._scan_err = ""
        self._scan_worker = None   # 当前后台扫描线程
        self._workers: set = set()  # 全部在途扫描线程(含被新扫描取代的)
        self._scan_seq = 0         # 扫描代数(旧结果回来即丢弃)
        self._scanning = False
        self._closing = False
        self._op_set = None        # 操作范围 id 集合(None=旧结果/全可改)
        self._scan_ui_ready = False
        self._init_date_from = date_from
        self._init_date_to = date_to
        # P1-9: 当前范围来源(如 "timeline"=继承时间线树节点/可见集范围);
        # 用户在窗口内手动改日期后清空, 顶部不再标「当前范围（来自时间线）」。
        self._range_source = str(range_source or "")
        self._groups = []          # 全部组(未过滤)
        self._prev_members = None  # 上次扫描各组 pid 集合(5.2 新增成员差集)
        self._visible = []         # 过滤+排序后的组(S6: 未取舍在前)
        self._cur = -1             # 在 _visible 里的位置
        self._rows: list[GroupRow] = []
        self._fh_map = {}          # pid → file_hash
        self._orig = {}            # pid → 会话开始时的 pick(S5 恢复基准)
        self._orig_note = {}       # pid → 会话开始时的 pick_note
        self._marks = {}           # pid → 当前已知 pick(库镜像, 显示用)
        self._user_keep = {}       # 组key → 择优冠军(建议保留覆盖)
        self._ever_dirty = False   # 本次会话动过库(关闭时发 library_changed)
        self._scope = 0            # seg1: 0全部 1完全相同 2画面相似
        self._stage = 0            # seg2: 0未取舍(默认) 1已处理
        self._page = 0
        self._focus = 0
        self._tiles: list[PhotoTile] = []
        self._gen = 0              # 缩略图代数(重扫后过期结果丢弃)
        self._tile_size = 512      # 当前页照片块用的缩略图档(按显示大小选)
        # R1 双缓存: 照片块大图(小上限, 淘汰时同步清 _req_tile 以便重载)
        self._tile_cache = {}      # (file_hash, size) → QPixmap
        self._req_tile = set()     # 已发任务 (file_hash, size)
        # 列表行小图(96px, 大上限, 只为可视行请求)
        self._row_thumbs = {}      # file_hash → QPixmap
        self._req_row = set()      # 已发任务 file_hash
        self._row_failed = set()   # 加载失败的 file_hash(占位, 清除在途可重试)
        self._tile_failed = set()  # 加载失败的 (file_hash, size)
        self._video_regen_req = set()   # 本代已请求补生成的视频 pid
        self._row_jobs = 0         # 行小图任务计数(规模验证用)
        self._tile_jobs = 0        # 块大图任务计数(规模验证用)
        self._tile_cache_peak = 0
        self._row_cache_peak = 0
        self._full_cache = {}      # pid → QImage(原图, 择优对比用)
        self._cmp_req = set()
        self._stop = {"stop": False}
        self._self_emit = False    # 自己 emit library_changed 时不让重读槽重入
        self._lib_changed_sig = None
        self._tile_sig = _PicSignals()
        self._tile_sig.ready.connect(self._tile_ready)
        self._row_sig = _PicSignals()
        self._row_sig.ready.connect(self._row_ready)
        self._full_sig = _FullSignals()
        self._full_sig.ready.connect(self._full_ready)
        # 择优对比状态
        self._cmp_on = False
        self._cmp_gen = 0
        self._cmp_best = None
        self._cmp_queue: list[int] = []
        self._cmp_idx = 0
        self._cmp_seen = 0
        self._cmp_hist: list[dict] = []
        self._sync_zoom = True
        self._in_sync = False
        self._collapsed = False
        self._auto_collapsed = False
        self._build_ui()
        self._install_keys()
        # 窗口记忆(prefs 键 dup_dialog; 无存档 → 1180x760 且直接最大化)
        m = prefs.recall(lib, "dup_dialog")
        self._collapsed = bool(m.get("collapsed"))
        self._sync_zoom = m.get("sync", True) is not False
        if m.get("w") and m.get("h"):
            w = int(m["w"]) if int(m["w"]) >= 940 else 1180
            h = int(m["h"]) if int(m["h"]) >= 600 else 760
            self.resize(w, h)
            if m.get("max"):
                self.setWindowState(self.windowState() | Qt.WindowMaximized)
        else:
            self.resize(1180, 760)
            self.setWindowState(self.windowState() | Qt.WindowMaximized)
        self._normal_w, self._normal_h = self.width(), self.height()
        self._status_timer = QTimer(self)     # 状态行提示 2.5 秒后清掉
        self._status_timer.setSingleShot(True)
        self._status_timer.timeout.connect(lambda: self.status_lab.setText(""))
        self._apply_left_state()
        self._apply_sync_ui()
        # RC4 模块二 #1: 其他入口(查看器/对比/过片/时间线)修改人工决定后
        # 通过 win.library_changed 通知; 本窗口收到后重读 DB(不依赖信号旧值)。
        sig = getattr(win, "library_changed", None)
        if sig is not None and hasattr(sig, "connect"):
            try:
                sig.connect(self._on_library_changed)
                self._lib_changed_sig = sig
            except Exception:
                self._lib_changed_sig = None
        # 可选日期范围构造参数(默认全库; 供调用方/测试直接指定)
        if self._init_date_from or self._init_date_to:
            self._set_date_widgets(self._init_date_from, self._init_date_to)
        self._update_current_scope_label()
        self._scan_ui_ready = True
        # 先显示窗口再扫(singleShot(0); 期间「正在扫描…」)
        self._set_scanning_ui(True)
        self.summary.setText(t("正在扫描…", "Scanning…"))
        self.empty.set_mode("scanning")
        self.main_stack.setCurrentIndex(1)
        QTimer.singleShot(0, self._scan)

    # ---------- UI ----------
    def _build_ui(self):
        self.setWindowTitle(t("查重取舍", "Compare & cull"))
        self.setWindowFlags(Qt.Window | Qt.WindowTitleHint |
                            Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        self.setMinimumSize(940, 600)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(6)
        # 顶部一行: 摘要 + 重新扫描 + 相似度三档
        top = QHBoxLayout()
        top.setSpacing(10)
        self.summary = ElideLabel("")
        self.summary.setStyleSheet(f"font-size:14px;font-weight:700;"
                                   f"color:{theme.LABEL};"
                                   "background:transparent;")
        top.addWidget(self.summary, 1)
        self.rescan_btn = QPushButton(t("重新扫描", "Rescan"))
        self.rescan_btn.setAutoDefault(False)
        self.rescan_btn.setFocusPolicy(Qt.NoFocus)
        self.rescan_btn.clicked.connect(self._scan)
        top.addWidget(self.rescan_btn)
        self._thr = SegmentedControl(
            [t("精确", "Strict"), t("标准", "Standard"), t("宽松", "Loose")],
            current=1, stretch=False)
        self._thr.setToolTip(t("画面相似的判定距离：6 / 8（默认）/ 12，切换即重扫",
                               "Perceptual distance for similar: 6 / 8 "
                               "(default) / 12; rescan on change"))
        self._thr.changed.connect(lambda _idx: self._scan())
        top.addWidget(self._thr)
        root.addLayout(top)
        # 日期范围选择器(默认全库): 范围内照片可被修改; 范围外仅作比较/
        # 推荐上下文, 不会被修改; 无拍摄时间照片不入操作范围并单独提示。
        drow = QHBoxLayout()
        drow.setSpacing(8)
        self.scope_chk = QCheckBox(t("按拍摄日期范围", "Shoot date range"))
        self.scope_chk.setToolTip(t(
            "只允许修改拍摄日期在范围内的照片（两端均包含）；范围外照片"
            "仍参与查重判断（exact 全局跨月 / similar 同月完整上下文），"
            "但只作比较与推荐参考、不会被修改。",
            "Only photos taken within the range (inclusive) may be changed; "
            "out-of-range photos still take part in duplicate detection "
            "(exact global / similar full-month context) but are never "
            "modified."))
        drow.addWidget(self.scope_chk)
        lo, hi = self._library_date_bounds()
        self.date_from_edit = ThemedDateEdit(lo)
        self.date_to_edit = ThemedDateEdit(hi)
        for ed, d in ((self.date_from_edit, lo), (self.date_to_edit, hi)):
            ed.setDateRange(lo, hi)
            ed.setDate(d)
            ed.setEnabled(False)
            ed.dateChanged.connect(self._date_changed)
        drow.addWidget(QLabel(t("从", "From")))
        drow.addWidget(self.date_from_edit)
        drow.addWidget(QLabel(t("到", "To")))
        drow.addWidget(self.date_to_edit)
        drow.addStretch(1)
        self.cancel_scan_btn = QPushButton(t("取消扫描", "Cancel scan"))
        self.cancel_scan_btn.setAutoDefault(False)
        self.cancel_scan_btn.setFocusPolicy(Qt.NoFocus)
        self.cancel_scan_btn.clicked.connect(self._cancel_scan)
        self.cancel_scan_btn.setVisible(False)
        drow.addWidget(self.cancel_scan_btn)
        self.scope_chk.toggled.connect(self._date_range_toggled)
        root.addLayout(drow)
        # 一行灰色小字说明(悬浮显示全文)
        self.hint = ElideLabel(t(
            "完全相同=同内容哈希(含重复导入)；画面相似=同月感知哈希接近。"
            "相似≠重复，是否取舍由你逐组决定；移除只删鸟迹记录，原始文件"
            "绝不动。",
            "Identical = same content hash (incl. re-imports); similar = "
            "close perceptual hash within a month. Similar is not duplicate "
            "— decide group by group. Removing deletes the BirdTrace record "
            "only; originals are never touched."))
        self.hint.setStyleSheet(f"font-size:12px;color:{theme.LABEL_2};"
                                "background:transparent;")
        root.addWidget(self.hint)
        # P1-9: 从时间线打开时标明「当前范围」（继承的树节点/可见集日期）;
        # 不进日期范围能力/不新增控件, 只把已有范围说清楚。
        self.range_src_lab = QLabel("")
        self.range_src_lab.setWordWrap(True)
        self.range_src_lab.setStyleSheet(
            f"font-size:12px;color:{theme.LABEL_2};background:transparent;")
        self.range_src_lab.setVisible(False)
        root.addWidget(self.range_src_lab)
        # 操作范围/判断范围与执行前提示(修改数量 / 无拍摄时间提示)
        self.scope_lab = QLabel("")
        self.scope_lab.setWordWrap(True)
        self.scope_lab.setStyleSheet(f"font-size:12px;color:{theme.LABEL_2};"
                                     "background:transparent;")
        self.scope_lab.setVisible(False)
        root.addWidget(self.scope_lab)
        # 主体: 左列表(可收起) + 右侧主栈
        body = QHBoxLayout()
        body.setSpacing(8)
        self.left_host = QWidget()
        self.left_host.setFixedWidth(LIST_W)
        lh = QVBoxLayout(self.left_host)
        lh.setContentsMargins(0, 0, 0, 0)
        lh.setSpacing(6)
        lh.setAlignment(Qt.AlignTop)      # R6: 收起时 «/» 也贴顶不居中
        self.collapse_btn = square_button("«", 30)
        self.collapse_btn.setToolTip(t("收起/展开组列表（Tab）",
                                       "Hide/show the group list (Tab)"))
        self.collapse_btn.setAccessibleName(self.collapse_btn.toolTip())
        self.collapse_btn.clicked.connect(self._key_tab)
        lh.addWidget(self.collapse_btn, 0, Qt.AlignLeft)
        self.left_body = QWidget()
        lb = QVBoxLayout(self.left_body)
        lb.setContentsMargins(0, 0, 0, 0)
        lb.setSpacing(6)
        self.seg_scope = SegmentedControl(
            [t("全部", "All"), t("完全相同", "Identical"),
             t("画面相似", "Similar")], current=0, stretch=True)
        self.seg_scope.changed.connect(self._scope_changed)
        lb.addWidget(self.seg_scope)
        self.seg_stage = SegmentedControl(
            [t("未取舍", "Open"), t("已处理", "Processed")], current=0, stretch=True)
        self.seg_stage.setToolTip(t(
            "已处理 = 组内任意一张照片有选片标记(保留/待定/拒绝)；"
            "已处理的组随时可以回头二次取舍",
            "Processed = any photo in the group carries a culling mark "
            "(keep/pending/reject); processed groups can be revisited"))
        self.seg_stage.changed.connect(self._stage_changed)
        lb.addWidget(self.seg_stage)
        self.list_scroll = QScrollArea()
        self.list_scroll.setWidgetResizable(True)
        self.list_scroll.setFrameShape(QScrollArea.NoFrame)
        self.list_host = QWidget()
        self.list_lay = QVBoxLayout(self.list_host)
        self.list_lay.setContentsMargins(2, 2, 6, 8)
        self.list_lay.setSpacing(4)
        self.list_lay.addStretch(1)
        self.list_scroll.setWidget(self.list_host)
        # R1a: 滚动到新行时补请求行小图(只请求可视范围 ±2 行)
        self.list_scroll.verticalScrollBar().valueChanged.connect(
            lambda _v: self._request_visible_row_thumbs())
        lb.addWidget(self.list_scroll, 1)
        lh.addWidget(self.left_body, 1)
        body.addWidget(self.left_host)
        self.main_stack = QStackedWidget()
        self.gv = GroupView(self)
        self.main_stack.addWidget(self.gv)
        self.empty = _EmptyState(self)
        self.main_stack.addWidget(self.empty)
        body.addWidget(self.main_stack, 1)
        root.addLayout(body, 1)
        # 状态行(左) 
        stat = QHBoxLayout()
        stat.setSpacing(10)
        self.group_lab = QLabel("")
        self.group_lab.setStyleSheet(f"font-size:13px;color:{theme.LABEL};"
                                     "background:transparent;")
        stat.addWidget(self.group_lab)
        self.stat_lab = QLabel("")
        self.stat_lab.setObjectName("Hint")
        stat.addWidget(self.stat_lab, 1)
        self.status_lab = QLabel("")          # 瞬时提示(已撤销/下一步建议)
        self.status_lab.setObjectName("Hint")
        stat.addWidget(self.status_lab)
        self.undo_all_btn = QPushButton(t("撤销本次全部",
                                          "Undo all this session"))
        self.undo_all_btn.setAutoDefault(False)
        self.undo_all_btn.setFocusPolicy(Qt.NoFocus)
        self.undo_all_btn.clicked.connect(self._undo_all)
        self.undo_all_btn.setVisible(False)
        stat.addWidget(self.undo_all_btn)
        root.addLayout(stat)
        # RC4 模块二 #2: 「采用建议」入口显式原因/作用域说明(不再只隐藏/置灰)
        self.adopt_lab = QLabel("")
        self.adopt_lab.setWordWrap(True)
        self.adopt_lab.setObjectName("Hint")
        self.adopt_lab.setStyleSheet(
            f"color:{theme.LABEL_2};font-size:12px;background:transparent;")
        root.addWidget(self.adopt_lab)
        # 动作行(右)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.adopt_btn = QPushButton(t("采用建议(本组)", "Apply (group)"))
        self.adopt_btn.setToolTip(t(
            "只对完全相同组可用：把建议拒绝的标为拒绝",
            "Identical groups only: mark the suggested duplicates as "
            "rejected"))
        self.adopt_btn.clicked.connect(self._adopt_group)
        btns.addWidget(self.adopt_btn)
        self.adopt_all_btn = QPushButton(t("全部采用建议",
                                           "Apply all suggestions"))
        self.adopt_all_btn.setToolTip(t(
            "作用域：当前查重结果中的全部完全相同组（不随左侧筛选变化；"
            "受日期范围约束）",
            "Scope: all identical groups in the current duplicate scan "
            "(independent of the left-side filters; date range applies)"))
        self.adopt_all_btn.clicked.connect(self._adopt_all)
        btns.addWidget(self.adopt_all_btn)
        # R5: 明确的鼠标淘汰入口——作用于焦点照片(与空格键同一 _toggle 语义)
        self.drop_btn = QPushButton(t("标为拒绝", "Mark reject"))
        self.drop_btn.setToolTip(t("作用于选中的照片（等同空格键）",
                                   "Acts on the selected photo (same as "
                                   "Space)"))
        self.drop_btn.clicked.connect(self._drop_btn_clicked)
        btns.addWidget(self.drop_btn)
        self.cmp_btn = QPushButton(t("择优对比…", "Compare best…"))
        self.cmp_btn.setToolTip(t(
            "左右两两比，留下当前最优（≥2 张可用，快捷键 C）",
            "Compare two at a time and keep the best (2+ photos, key C)"))
        self.cmp_btn.clicked.connect(self._key_c)
        btns.addWidget(self.cmp_btn)
        self.quar_btn = QPushButton(t("把本次「拒绝」移入隔离区…",
                                      "Quarantine rejects from this session…"))
        self.quar_btn.setToolTip(t(
            "只处理本次查重里标「拒绝」的照片；以前标的「拒绝」不受影响",
            "Only photos marked rejected in this session; earlier rejects are "
            "not affected"))
        self.quar_btn.clicked.connect(self._quarantine)
        btns.addWidget(self.quar_btn)
        self.rm_btn = QPushButton(t("从库中移除本次「拒绝」的记录…",
                                    "Remove this session's rejected records…"))
        self.rm_btn.setToolTip(t(
            "只移除本次查重里标「拒绝」的照片的鸟迹记录；原始文件绝不动",
            "Only deletes the BirdTrace records of photos marked rejected in "
            "this session; original files are never touched"))
        self.rm_btn.clicked.connect(self._remove_dropped)
        btns.addWidget(self.rm_btn)
        close_btn = QPushButton(t("关闭", "Close"))
        close_btn.clicked.connect(self.accept)
        close_btn.setAutoDefault(False)
        close_btn.setFocusPolicy(Qt.NoFocus)
        for b in (self.adopt_btn, self.adopt_all_btn, self.drop_btn,
                  self.cmp_btn, self.quar_btn, self.rm_btn):
            b.setAutoDefault(False)
            b.setFocusPolicy(Qt.NoFocus)
        btns.addStretch(1)
        btns.addWidget(close_btn)
        root.addLayout(btns)
        # 快捷键提示行(B13: 拆两行——常用 / 进阶)
        self.keys_lab = QLabel(t(
            "点击/←→ 选中 · 空格/数字键/按钮 标「拒绝」 · 双击/V 查看 · "
            "K 撤回本组「拒绝」 · Ctrl+Z 撤销 · Esc 关闭\n"
            "C 择优对比 · D 只留建议 · 回车 全保留并下一组 · "
            "PgUp/PgDn 换组 · Tab 收起列表",
            "Click/←→ select · Space/1-8/button toggle reject · "
            "Double-click/V viewer · K restore this group · Ctrl+Z undo · "
            "Esc close\n"
            "C pairwise · D keep suggested · Enter keep-all & next · "
            "PgUp/PgDn group · Tab list"))
        self.keys_lab.setStyleSheet(f"color:{theme.LABEL_2};font-size:12px;"
                                    "background:transparent;")
        root.addWidget(self.keys_lab)

    def _install_keys(self):
        """快捷键(QShortcut, 与过片同一套习惯)。数字键 1~9 在 ≥9 张的组里
        作用于当前页(页内 1..8)。"""
        for k in "123456789":
            QShortcut(QKeySequence(k), self, lambda n=int(k): self._key_digit(n))
        QShortcut(QKeySequence(Qt.Key_Space), self, self._key_space)
        QShortcut(QKeySequence(Qt.Key_Left), self, self._key_left)
        QShortcut(QKeySequence(Qt.Key_Right), self, self._key_right)
        QShortcut(QKeySequence("d"), self, self._key_d)
        QShortcut(QKeySequence("x"), self, self._key_x)
        QShortcut(QKeySequence("k"), self, self._key_k)
        QShortcut(QKeySequence("v"), self, self._key_v)
        QShortcut(QKeySequence("c"), self, self._key_c)
        QShortcut(QKeySequence(Qt.Key_Tab), self, self._key_tab)
        QShortcut(QKeySequence(Qt.Key_Return), self, self._key_return)
        QShortcut(QKeySequence(Qt.Key_Enter), self, self._key_return)
        QShortcut(QKeySequence(Qt.Key_PageDown), self, self._next_group)
        QShortcut(QKeySequence(Qt.Key_PageUp), self, self._prev_group)
        QShortcut(QKeySequence("Ctrl+Z"), self, self._undo)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            e.accept()
            if self._cmp_on:
                self._cmp_exit()
            else:
                self.accept()
            return
        super().keyPressEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._request_visible_row_thumbs()   # 视口变高 → 可能露出新的行

    # ---------- 日期范围 / 操作范围 ----------
    def _library_date_bounds(self):
        today = QDate.currentDate()
        lo = hi = today
        try:
            row = self.lib.conn.execute(
                "SELECT MIN(substr(COALESCE(e.dt_original, p.added_at),1,10)) a, "
                "MAX(substr(COALESCE(e.dt_original, p.added_at),1,10)) b "
                "FROM photos p LEFT JOIN exif e ON e.photo_id=p.id").fetchone()
            if row is not None:
                qa = QDate.fromString(str(row["a"] or "")[:10], "yyyy-MM-dd")
                qb = QDate.fromString(str(row["b"] or "")[:10], "yyyy-MM-dd")
                if qa.isValid():
                    lo = qa
                if qb.isValid():
                    hi = qb
        except Exception:
            pass
        if lo > hi:
            lo, hi = hi, lo
        return lo, hi

    def _set_date_widgets(self, date_from=None, date_to=None):
        """程序化设置日期范围控件(不触发信号, 不扫描)。"""
        if not getattr(self, "scope_chk", None):
            return
        lo, hi = self._library_date_bounds()
        s1 = str(date_from or "").strip()[:10]
        s2 = str(date_to or "").strip()[:10]
        q1 = QDate.fromString(s1, "yyyy-MM-dd") if s1 else lo
        q2 = QDate.fromString(s2, "yyyy-MM-dd") if s2 else hi
        if not q1.isValid():
            q1 = lo
        if not q2.isValid():
            q2 = hi
        if q1 > q2:
            q1, q2 = q2, q1
        mn = min(lo, q1)
        mx = max(hi, q2)
        self.scope_chk.blockSignals(True)
        self.scope_chk.setChecked(True)
        self.scope_chk.blockSignals(False)
        for ed, q in ((self.date_from_edit, q1), (self.date_to_edit, q2)):
            ed.blockSignals(True)
            ed.setDateRange(mn, mx)
            ed.setDate(q)
            ed.setEnabled(True)
            ed.blockSignals(False)

    def _date_range(self) -> tuple[str | None, str | None]:
        """当前界面日期范围(默认全库 → (None, None)); 两端均含, 自动排序。"""
        if not getattr(self, "scope_chk", None) \
                or not self.scope_chk.isChecked():
            return None, None
        d1 = self.date_from_edit.date().toString("yyyy-MM-dd")
        d2 = self.date_to_edit.date().toString("yyyy-MM-dd")
        if d1 > d2:
            d1, d2 = d2, d1
        return d1, d2

    def set_date_range(self, date_from=None, date_to=None, *,
                       rescan: bool = True, source=None):
        """设置日期范围(供调用方/测试): 两者皆空=全库; 否则启用范围并重扫。
        P1-9: source="timeline" 标明范围来自时间线(窗口顶部标「当前范围」);
        source=None 保持原来源标记, source="" 清除标记。"""
        if source is not None:
            self._range_source = str(source)
        if not (date_from or date_to):
            if getattr(self, "scope_chk", None):
                self.scope_chk.blockSignals(True)
                self.scope_chk.setChecked(False)
                self.scope_chk.blockSignals(False)
                self.date_from_edit.setEnabled(False)
                self.date_to_edit.setEnabled(False)
        else:
            self._set_date_widgets(date_from, date_to)
        if rescan and self._scan_ui_ready:
            self._scan()
        else:
            self._update_current_scope_label()

    def _date_range_toggled(self, on: bool):
        on = bool(on)
        if getattr(self, "date_from_edit", None) is not None:
            self.date_from_edit.setEnabled(on)
            self.date_to_edit.setEnabled(on)
        if self._scan_ui_ready:
            self._range_source = ""      # 用户手动改范围: 不再是继承时间线
            self._scan()

    def _date_changed(self, _d=None):
        if self._scan_ui_ready and self.scope_chk.isChecked():
            self._range_source = ""      # 用户手动改范围: 不再是继承时间线
            self._scan()

    def _scope_meta(self) -> dict:
        if not isinstance(self._res, dict):
            return {}
        sc = self._res.get("scope")
        return sc if isinstance(sc, dict) else {}

    def _group_scope_ids(self, g) -> set:
        """组内允许被本次修改的照片(日期范围外的只作上下文)。"""
        s = g.get("scope_ids")
        if s is None:
            ids = {int(p) for p in (g.get("ids") or [])}
            if self._op_set is None:
                return ids
            return {p for p in ids if p in self._op_set}
        return {int(p) for p in s}

    def _can_modify(self, pid) -> bool:
        if getattr(self, "_op_set", None) is None:
            return True
        return int(pid) in self._op_set

    def _scope_brief(self) -> str:
        sc = self._scope_meta()
        if not sc:
            return ""
        enabled = bool(sc.get("enabled"))
        op = int(sc.get("op_count") or 0)
        ctx = int(sc.get("context_count") or 0)
        miss = int(sc.get("missing_time") or 0)
        if not enabled:
            text = t(f"操作范围：全库（本次可能被修改 {op} 张）",
                     f"Scope: whole library ({op} photo(s) may be changed)")
        else:
            d1 = sc.get("date_from") or "…"
            d2 = sc.get("date_to") or "…"
            text = t(
                f"操作范围：{d1} ~ {d2} · 范围内 {op} 张（本次可能被修改 "
                f"{op} 张）· 范围外 {ctx} 张仅作比较参考，不会被修改",
                f"Scope: {d1} ~ {d2} · {op} in range ({op} may be changed); "
                f"{ctx} outside range used as comparison context only")
        if miss:
            text += t(f"；有 {miss} 张照片因缺少拍摄时间未纳入本次操作范围",
                      f"; {miss} photo(s) excluded from this scope because "
                      "they lack a shooting date")
        return text

    def _update_scope_lab(self):
        self._update_current_scope_label()
        lab = getattr(self, "scope_lab", None)
        if lab is None:
            return
        if self._scanning or self._scan_err:
            lab.setVisible(False)
            return
        text = self._scope_brief()
        lab.setText(text)
        lab.setVisible(bool(text))

    def _update_current_scope_label(self):
        """P1-9: 窗口内标明继承自时间线的「当前范围」(全库或日期范围)。"""
        lab = getattr(self, "range_src_lab", None)
        if lab is None:
            return
        if getattr(self, "_range_source", "") != "timeline":
            lab.setText("")
            lab.setVisible(False)
            return
        d1, d2 = self._date_range()
        if d1 or d2:
            text = t(f"当前范围（来自时间线）：{d1 or '…'} ~ {d2 or '…'}",
                     f"Current scope (from timeline): {d1 or '…'} ~ "
                     f"{d2 or '…'}")
        else:
            text = t("当前范围（来自时间线）：全库（未筛选）",
                     "Current scope (from timeline): whole library "
                     "(unfiltered)")
        lab.setText(text)
        lab.setVisible(True)

    # ---------- 扫描与建组(后台线程 + 进度 + 取消 + 结果缓存) ----------
    def _set_scanning_ui(self, on: bool):
        self._scanning = bool(on)
        btn = getattr(self, "cancel_scan_btn", None)
        if btn is not None:
            btn.setVisible(bool(on))
            btn.setEnabled(bool(on))

    def _cancel_scan(self):
        if not self._scanning:
            return
        w = self._scan_worker
        if w is not None:
            w.stop()
        self.set_status(t("正在取消扫描…", "Cancelling scan…"))

    def _worker_finished(self, w):
        try:
            self._workers.discard(w)
        except Exception:
            pass
        _live_discard(w)
        if self._scan_worker is w:
            self._scan_worker = None

    def _scan(self):
        if getattr(self, "_closing", False):
            return
        self._scan_seq += 1
        seq = self._scan_seq
        for w in list(getattr(self, "_workers", set())):
            try:
                w.stop()
            except Exception:
                pass
        th = THRESHOLDS[self._thr.currentIndex()]
        date_from, date_to = self._date_range()
        self._set_scanning_ui(True)
        self.summary.setText(t("正在扫描…", "Scanning…"))
        self.empty.set_mode("scanning")
        self.main_stack.setCurrentIndex(1)
        self._update_scope_lab()
        w = _DupScanWorker(self.lib, th, date_from, date_to)
        w.got.connect(lambda out, _s=seq: self._on_scan_result(_s, out))
        w.progress.connect(
            lambda d, tot, st, _s=seq: self._on_scan_progress(_s, d, tot, st))
        w.finished.connect(lambda _w=w: self._worker_finished(_w))
        self._workers.add(w)
        _LIVE.append(w)
        self._scan_worker = w
        w.start()

    def _on_scan_progress(self, seq, done, total, stage):
        if seq != self._scan_seq or not self._scanning:
            return
        if stage == "cached":
            return
        pct = 0
        if total and total > 0:
            pct = max(0, min(99, int(done * 100 / total)))
        txt = t(f"正在扫描… {pct}%", f"Scanning… {pct}%")
        try:
            if self.summary.text() != txt:
                self.summary.setText(txt)
            if self.main_stack.currentIndex() == 1:
                self.empty.sub.setText(f"{pct}%")
        except RuntimeError:
            pass

    def _on_scan_result(self, seq, out):
        if seq != self._scan_seq or getattr(self, "_closing", False):
            return
        w = self._scan_worker
        if w is not None:
            _live_discard(w)
            self._scan_worker = None
        self._set_scanning_ui(False)
        if out.get("cancelled"):
            self.set_status(t("已取消扫描", "Scan cancelled"))
            try:
                self.empty.sub.setText("")
            except RuntimeError:
                pass
            if self._groups:
                self._refresh_all()
            else:
                self._res = {"exact": [], "similar": [], "scanned": 0}
                self._scan_err = ""
                self.summary.setText(t("已取消扫描", "Scan cancelled"))
                self.empty.set_mode("none")
                self.main_stack.setCurrentIndex(1)
                self._refresh_all()
            return
        if out.get("error"):
            self._res = {"exact": [], "similar": [], "scanned": 0}
            self._scan_err = str(out.get("error") or "")
            groups = []
        else:
            self._res = out.get("res") or {"exact": [], "similar": [],
                                           "scanned": 0}
            self._scan_err = ""
            groups = out.get("groups")
        self._gen += 1
        # 旧代数的在途任务回来即被丢弃; 清掉占位让需要的新任务能发出
        self._req_tile.clear()
        self._req_row.clear()
        # 新扫描代: 失败占位清零, 允许重新尝试(文件/缓存可能已变化)
        self._row_failed.clear()
        self._tile_failed.clear()
        self._video_regen_req.clear()
        self._cmp_exit()
        old = set(self._cur_group()["ids"]) if self._cur_group() else set()
        self._build_groups(groups=groups)
        self._rebuild_list(keep_ids=old)
        self._refresh_all()

    def _build_groups(self, groups=None):
        # 分组、组序(exact 在前, similar 按组内最新拍摄时间倒序)与
        # 「建议保留」都在 core/dup_rules.py, 与过片自动预选共用;
        # 窗口只补 UI 专用字段(R4)并做会话记账。
        if groups is None:
            groups = load_duplicate_groups(self.lib, self._res)
        sc = self._scope_meta()
        if sc.get("op_ids") is not None:
            self._op_set = {int(p) for p in (sc.get("op_ids") or [])}
        else:
            self._op_set = None
        # 5.2: 重扫前后真实成员 PID 集合对比 —— 只有上次扫描已出现过的
        # 分组快照存在时才计算新增成员; 初次扫描没有基线 → 全部视为未知
        # (不能把「本来就有部分标记」误报成「新加入的照片」)。
        prev_all = set()
        if self._prev_members is not None:
            for s in self._prev_members:
                prev_all |= s
        for g in groups:
            # R4: 组内照片所在文件夹(跨多个文件夹时每块显示相对路径)
            rows = g["rows"]
            dirs = []
            for p in g["ids"]:
                d = str(Path(rows[p]["path"]).parent)
                if d not in dirs:
                    dirs.append(d)
            try:
                common = os.path.commonpath(dirs) if dirs else ""
            except ValueError:
                common = ""       # 跨盘等算不出公共目录
            g["dirs"], g["common"] = dirs, common
            g["multi_dir"] = len(dirs) > 1
            g["new_ids"] = (set(g["ids"]) - prev_all
                            if self._prev_members is not None else set())
        self._groups = groups
        if not self._scan_err:
            # 扫描失败时保留上次成功快照(下次成功重扫仍能正确算新增成员)
            self._prev_members = [set(g["ids"]) for g in groups]
        self._fh_map = {}
        for g in self._groups:
            for p in g["ids"]:
                r = g["rows"][p]
                self._fh_map[p] = r["file_hash"]
                # RC4 模块二 #1: _marks 只是界面缓存 —— 每次重扫/重建组
                # 以数据库最新 pick 覆盖(setdefault 改覆盖); 若与界面缓存
                # 不同说明是外部入口改的人工决定, 同步更新会话起点 _orig,
                # 避免把别处的人工决定误算成本窗口修改。
                self._cache_pick_from_db(p, r["pick"] or "", r["pick_note"])

    def _cache_pick_from_db(self, pid: int, pick: str, note=None):
        """以 DB 最新 pick 更新界面缓存; 外部变更时同步会话起点。"""
        pid = int(pid)
        pick = pick or ""
        old = self._marks.get(pid)
        if old is None:
            self._marks[pid] = pick
            self._orig.setdefault(pid, pick)
            self._orig_note.setdefault(pid, note or "")
            return False
        if old != pick:
            self._marks[pid] = pick
            self._orig[pid] = pick
            if note is not None:
                self._orig_note[pid] = note or ""
            return True
        self._marks[pid] = pick
        self._orig.setdefault(pid, pick)
        self._orig_note.setdefault(pid, note or "")
        return False

    def _reload_marks_from_db(self, *, refresh: bool = True) -> bool:
        """从 SQLite 重读所有组内照片的 pick(唯一权威源)。

        查看器/对比/过片等入口改过人工决定后, 窗口收到 library_changed
        或比较窗口关闭回调时调用: 不依赖信号携带的旧值, 直接以库为准。
        返回是否有变化。"""
        if getattr(self, "_closing", False) or not self._groups:
            return False
        lib = getattr(self, "lib", None)
        if lib is None:
            return False
        all_ids: list[int] = []
        seen: set[int] = set()
        for g in self._groups:
            for p in g.get("ids") or []:
                p = int(p)
                if p not in seen:
                    seen.add(p)
                    all_ids.append(p)
        if not all_ids:
            return False
        db_rows = {}
        try:
            for i in range(0, len(all_ids), 500):
                chunk = all_ids[i:i + 500]
                q = ",".join("?" * len(chunk))
                for r in lib.conn.execute(
                        f"SELECT id, pick, pick_note FROM photos "
                        f"WHERE id IN ({q})", chunk):
                    db_rows[int(r["id"])] = (r["pick"] or "",
                                             r["pick_note"] or "")
        except Exception:
            return False
        changed = False
        for g in self._groups:
            rows = g.get("rows") or {}
            for p in g.get("ids") or []:
                p = int(p)
                if p not in db_rows:
                    continue
                pick, note = db_rows[p]
                r = rows.get(p)
                if r is not None and (r.get("pick") or "") != pick:
                    r["pick"] = pick
                if self._cache_pick_from_db(p, pick, note):
                    changed = True
        if changed and refresh:
            # 外部把冠军标成 reject → 让位给当前有效建议
            for k, p in list(self._user_keep.items()):
                if self._pick_now(p) == "reject":
                    self._user_keep.pop(k, None)
            self._refilter()
            self._refresh_all()
        return changed

    def _on_library_changed(self):
        """其他入口修改人工决定后的变更通知: 重读 DB(不看信号旧值)。"""
        if getattr(self, "_closing", False) \
                or getattr(self, "_self_emit", False):
            return
        try:
            self._reload_marks_from_db(refresh=True)
        except RuntimeError:
            pass

    def _emit_library_changed(self):
        """本窗口主动发通知前打标记, 避免自己的槽重入刷新。"""
        if not hasattr(self.win, "library_changed"):
            return
        self._self_emit = True
        try:
            self.win.library_changed.emit()
        except RuntimeError:
            pass
        except Exception:
            pass
        finally:
            self._self_emit = False

    def _sugg_key(self, g, p):
        """规则在 core/dup_rules.py, 与过片自动预选共用。"""
        return suggest_key(g["rows"], g["kind"], p)

    def _suggest(self, g) -> int:
        """规则在 core/dup_rules.py, 与过片自动预选共用; 排除 reject 重选。"""
        return suggest_keep(g, self._pick_now)

    def _eff_keep(self, g) -> int:
        """生效的建议保留: 择优对比冠军(未 reject) > 排除 reject 的建议。"""
        uk = self._user_keep.get(g["key"])
        if uk is not None and uk in g["ids"] and self._pick_now(uk) != "reject":
            return uk
        return self._suggest(g)

    def _raw_keep(self, g) -> int:
        return _dlg_raw_keep(self, g)

    def _resolve_keep(self, g, pick_of=None):
        return _dlg_resolve_keep(self, g, pick_of,
                                 self._group_scope_ids(g))

    # ---------- 状态口径(S5: 一切以库里的 pick 为准) ----------
    def _pick_now(self, pid) -> str:
        return self._marks.get(pid, "")

    def _is_decided(self, g) -> bool:
        """已处理 ⇔ 组内任意一张的 pick ∈ keep/pending/reject;
        全无标记才算未处理; 「全部拒绝」仍属已处理。"""
        return any(self._pick_now(p) in PICKS_MARKED for p in g["ids"])

    def _pick_counts(self, g) -> dict:
        out = {"keep": 0, "pending": 0, "reject": 0}
        for p in g["ids"]:
            v = self._pick_now(p)
            if v in out:
                out[v] += 1
        return out

    def _restore_target(self, pid) -> str:
        """取消「拒绝」的落点: 会话开始前的值; 上次会话留下的 reject
        恢复成 ''(S5)。"""
        o = self._orig.get(pid, "")
        return "" if o == "reject" else o

    def _changed_ids(self) -> set:
        """本次会话有净改动的 pid(当前值 ≠ 会话起点值)。"""
        return {p for p, v in self._marks.items()
                if v != self._orig.get(p, "")}

    def _drop_ids(self) -> list:
        return sorted(p for p, v in self._marks.items() if v == "reject")

    def _session_drop_ids(self) -> list:
        """本次会话新写成 reject 的照片(R2: 移入隔离区/移除记录只认这些,
        以前会话标的「拒绝」不在范围内)。"""
        return sorted(p for p in self._changed_ids()
                      if self._pick_now(p) == "reject")

    def _pre_existing_rejects_all(self) -> int:
        """所有组里以前标的「拒绝」张数(R9: 两个动作的范围是本次会话、
        跨全部组, 所以提示也按全部组算)。"""
        return sum(1 for g in self._groups for p in g["ids"]
                   if self._pick_now(p) == "reject"
                   and p not in self._changed_ids())

    def _prune_orphans(self):
        """重扫后从会话记录里清掉已不在任何组的 pid(被移除/隔离的)。"""
        for pid in list(self._marks):
            if pid not in self._fh_map:
                self._marks.pop(pid, None)
                self._orig.pop(pid, None)
                self._orig_note.pop(pid, None)

    # ---------- 左列表 ----------
    def _row_info(self, g) -> dict:
        rows = g["rows"]
        title = ""
        for p in g["ids"]:
            r = rows[p]
            if r["main_code"]:
                title = sname(r["sp_cn"], r["sp_en"])
                break
        if not title:
            title = Path(rows[g["ids"][0]]["path"]).name
        c = self._pick_counts(g)
        parts = []
        if c["keep"]:
            parts.append(t(f"保留 {c['keep']}", f"Keep {c['keep']}"))
        if c["pending"]:
            parts.append(t(f"待定 {c['pending']}", f"Pending {c['pending']}"))
        if c["reject"]:
            parts.append(t(f"拒绝 {c['reject']}", f"Reject {c['reject']}"))
        status = " · ".join(parts) if parts else t("未标记", "Unmarked")
        n = len(g["ids"])
        return {"title": title, "date": (g["ts"] or "")[:10],
                "count": tn(f"{n} 张", f"{n} photo", f"{n} photos", n),
                "status": status, "decided": self._is_decided(g),
                "tip": f"{title} · {(g['ts'] or '')[:10]} · {status}",
                "thumb_pids": g["ids"][:3]}

    def _rebuild_list(self, keep_ids: set | None = None, *,
                      fallback_pos: int | None = None,
                      prefer_undecided: bool = False,
                      wrap: bool = True):
        while self.list_lay.count() > 1:      # 末尾是 stretch
            it = self.list_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
        self._rows = []
        self._wanted_rows = set()

        def in_scope(g):
            if self._scope == 1 and g["kind"] != "exact":
                return False
            if self._scope == 2 and g["kind"] != "similar":
                return False
            return True

        flt = [g for g in self._groups
               if in_scope(g)
               and ((self._stage == 0) != self._is_decided(g))]
        undec = [g for g in flt if not self._is_decided(g)]
        dec = [g for g in flt if self._is_decided(g)]
        self._visible = undec + dec          # S6: 未取舍永远在前
        for g in self._visible:
            row = GroupRow(self, g, self._row_info(g))
            self.list_lay.insertWidget(max(0, self.list_lay.count() - 1), row)
            self._rows.append(row)
        self.list_scroll.verticalScrollBar().setValue(0)
        # R1a: 行小图只请求可视行(±2 行), 滚动时经 valueChanged 再补
        self._request_visible_row_thumbs()
        # 恢复选中: 与旧组重叠最多的新组; 旧组已移出筛选时按旧位置找
        # 下一个未取舍组(必要时从列表头部回绕定位, 5.1)
        pos = 0
        matched = False
        if keep_ids and self._visible:
            best_ov, bi = 0, -1
            for i, g in enumerate(self._visible):
                ov = len(keep_ids & set(g["ids"]))
                if ov > best_ov:
                    best_ov, bi = ov, i
            if bi >= 0:
                pos, matched = bi, True
        if self._visible and not matched and prefer_undecided:
            start = self._cur if fallback_pos is None else fallback_pos
            np = self._next_undecided_pos(start, wrap=wrap)
            if np is not None:
                pos = np
            elif fallback_pos is not None:
                pos = max(0, min(int(fallback_pos), len(self._visible) - 1))
        elif self._visible and not matched and fallback_pos is not None:
            pos = max(0, min(int(fallback_pos), len(self._visible) - 1))
        self._cur = -1
        self._select(pos if self._visible else -1)

    def _next_undecided_pos(self, start: int, wrap: bool = True):
        """按最新 _visible/标记状态找 start 起最近的未取舍组;
        wrap=True 时尾部找不到从列表头部重新定位。"""
        n = len(self._visible)
        if n <= 0:
            return None
        start = max(0, min(int(start), n))
        order = list(range(start, n))
        if wrap:
            order += list(range(0, min(start, n)))
        for i in order:
            if not self._is_decided(self._visible[i]):
                return i
        return None

    def _refilter(self):
        self._rebuild_list(
            keep_ids=set(self._cur_group()["ids"]) if self._cur_group() else None)

    def select_group(self, row: GroupRow):
        for i, g in enumerate(self._visible):
            if g is row.g:
                self._select(i)
                return

    def _select(self, pos: int):
        self._cmp_exit()      # R1b: 换组(PgUp/PgDn/点列表/回车跳转/重扫)先退出对比
        self._cur = pos
        for i, row in enumerate(self._rows):
            row.set_active(i == pos)
        self._page = 0
        self._focus = 0
        if pos < 0 or not self._visible:
            self._show_empty_auto()
            self._sync_status()
            return
        g = self._visible[pos]
        self.main_stack.setCurrentIndex(0)
        self.gv.set_header(g, pos, len(self._visible))
        self.gv.stack.setCurrentIndex(0)
        self._build_page_tiles()
        self._maybe_autocollapse()
        self._sync_status()

    def _show_empty_auto(self):
        if not self._groups:
            self.empty.set_mode("none")
        else:

            def in_scope(g):
                if self._scope == 1 and g["kind"] != "exact":
                    return False
                if self._scope == 2 and g["kind"] != "similar":
                    return False
                return True

            n_dec = sum(1 for g in self._groups
                        if in_scope(g) and self._is_decided(g))
            if self._stage == 0 and n_dec:
                self.empty.set_mode("alldone", n_dec)
            else:
                self.empty.set_mode("filtered")
        self.main_stack.setCurrentIndex(1)

    def _see_decided(self):
        self._stage = 1
        self.seg_stage.setCurrent(1)     # setCurrent 不发 changed(既有坑)
        self._refilter()

    def _scope_changed(self, idx: int):
        self._scope = int(idx)
        self._refilter()

    def _stage_changed(self, idx: int):
        self._stage = int(idx)
        self._refilter()

    # ---------- 页与照片块 ----------
    def _build_page_tiles(self):
        for tl in self._tiles:
            tl.hide()
            tl.deleteLater()
        self._tiles = []
        g = self._cur_group()
        if g is None:
            self._refresh_pager()
            return
        p0 = self._page * PAGE
        page_ids = g["ids"][p0:p0 + PAGE]
        host = self.gv.host
        for i, pid in enumerate(page_ids):
            tile = PhotoTile(self, pid, host)
            tile.set_index(i)
            tile.show()
            self._tiles.append(tile)
        self._relayout_tiles()
        # R1c: 缩略图档位按实际显示宽×DPR 选(≤480px 用 512, 否则 1024)
        maxw = max((t.width() for t in self._tiles), default=0)
        self._tile_size = 512 if maxw * self.devicePixelRatioF() <= 480 \
            else 1024
        for i, pid in enumerate(page_ids):
            fh = self._fh_map.get(pid)
            key = (fh, self._tile_size)
            pm = self._tile_cache.get(key)
            if pm is not None:
                self._tiles[i].set_pixmap(pm)
            else:
                if key in self._tile_failed:
                    self._tiles[i].set_failed(True)
                self._request_tile_thumb(pid, self._tile_size)
        self._sync_tiles()
        self._refresh_pager()

    def _relayout_tiles(self):
        """S2 档位: 1~4 张一行; 5~8 张两行(上3+底2/3 或 上4+底3/4);
        ≥9 张按页(≤8 张/页)同两行规则。整幅可见不裁切, 行内等高。"""
        host = self.gv.host
        n = len(self._tiles)
        w, h = host.width(), host.height()
        if n == 0 or w < 40 or h < 40:
            return
        if n <= 4:
            tw = (w - (n - 1) * GAP) / n
            for i, tl in enumerate(self._tiles):
                tl.setGeometry(QRect(QPoint(int(i * (tw + GAP)), 0),
                                     QSize(int(tw), int(h))))
            return
        top = 3 if n <= 6 else 4
        rows = (self._tiles[:top], self._tiles[top:])
        rowh = (h - GAP) / 2
        y = 0
        for row in rows:
            c = max(1, len(row))
            tw = (w - (c - 1) * GAP) / c
            for j, tl in enumerate(row):
                tl.setGeometry(QRect(QPoint(int(j * (tw + GAP)), int(y)),
                                     QSize(int(tw), int(rowh))))
            y += rowh + GAP

    def _maybe_autocollapse(self):
        """满足不了两行档位的最小宽度时, 自动收起一次列表(S2)。"""
        if self._auto_collapsed or self._collapsed:
            return
        g = self._cur_group()
        if g is None or len(g["ids"]) < 5:
            return
        n = len(g["ids"])
        top = 3 if n <= 6 else 4
        need = TILE_MIN_W * top + (top - 1) * GAP
        hw = self.gv.host.width()
        if hw > 20 and hw < need:
            self._auto_collapsed = True
            self._set_left_visible(False)
            self.set_status(t("窗口放不下列表，已自动收起（Tab 或 » 展开）",
                              "List auto-hidden to fit (Tab or » to show)"))

    def _host_wheel(self, e):
        g = self._cur_group()
        if g is None or len(g["ids"]) <= PAGE:
            e.ignore()
            return
        e.accept()
        self._flip_page(-1 if e.angleDelta().y() > 0 else 1)

    def _flip_page(self, delta: int):
        g = self._cur_group()
        if g is None:
            return
        pages = max(1, -(-len(g["ids"]) // PAGE))
        np = min(pages - 1, max(0, self._page + delta))
        if np == self._page:
            return
        self._page = np
        self._focus = 0
        self._build_page_tiles()

    def _refresh_pager(self):
        g = self._cur_group()
        paged = g is not None and len(g["ids"]) > PAGE
        for wgt in self.gv.pager_widgets:
            wgt.setVisible(paged)
        if not paged:
            return
        pages = max(1, -(-len(g["ids"]) // PAGE))
        self.gv.page_lab.setText(t(f"第 {self._page + 1} / {pages} 页",
                                   f"Page {self._page + 1} / {pages}"))
        self.gv.prev_btn.setEnabled(self._page > 0)
        self.gv.next_btn.setEnabled(self._page < pages - 1)
        # 其他页上的取舍汇总(S2: 不能让人忘了后面还有标过的)
        parts = []
        for pi in range(pages):
            seg = g["ids"][pi * PAGE:(pi + 1) * PAGE]
            nd = sum(1 for p in seg if self._pick_now(p) == "reject")
            if nd:
                parts.append(t(f"第{pi + 1}页 · 本页拒绝 {nd}",
                               f"P{pi + 1} · {nd} rejected"))
        self.gv.page_sum.setText("   ".join(parts))

    def tile_clicked(self, tile: PhotoTile):
        """R4(2026-12-19 用户拍板): 单击只选中(移动蓝色焦点框), 不写任何
        标记; 淘汰走 空格/数字键/底部「标为拒绝」按钮, 双击只开查看器。"""
        self._focus = tile.idx
        self._sync_tiles()

    def tile_double_clicked(self, tile: PhotoTile):
        self._open_viewer(tile.pid)

    def apply_tile_state(self, tile: PhotoTile):
        g = self._cur_group()
        if g is None:
            return
        pid = tile.pid
        r = g["rows"][pid]
        pick = self._pick_now(pid)
        tile.is_drop = pick == "reject"
        tile.is_focus = tile.idx == self._focus
        tile.is_out_scope = not self._can_modify(pid)
        keep = self._eff_keep(g)
        keep_ok = self._pick_now(keep) != "reject"
        keep_in_scope = self._can_modify(keep)
        tile.sugg_keep = pid == keep and not tile.is_drop   # R5: 标了拒绝不戴冠
        # 建议保留那张已被标「拒绝」或落在日期范围外(无法安全独立处置)
        # 时不再提示其余为「建议拒绝」(转人工)
        tile.sugg_drop = g["kind"] == "exact" and keep_ok and keep_in_scope \
            and pid != keep and not tile.is_drop and not tile.is_out_scope
        tile._video = bool(r["is_video"])
        # R4: 跨多个文件夹的组, 信息条显示相对公共目录的路径
        fname = Path(r["path"]).name
        if g["multi_dir"] and g["common"]:
            loc = os.path.relpath(r["path"], g["common"])
            elide_mid = True
        elif not g["common"]:
            loc = r["path"]           # 算不出公共目录 → 完整路径(中间省略)
            elide_mid = True
        else:
            loc = fname
            elide_mid = False
        tile.meta = {"rating": int(r["rating"] or 0),
                     "aesthetic": r["aesthetic"],
                     "name": fname, "loc": loc, "elide_mid": elide_mid,
                     "path": r["path"],
                     "time": (r["taken_at"] or "")[11:19], "pick": pick}
        pos = g["ids"].index(pid) + 1
        tip = t(
            f"#{pos} {fname}\n{r['path']}\n{r['taken_at']}\n"
            "点击=选中 · 双击=查看器打开 · 空格=切换「拒绝」",
            f"#{pos} {fname}\n{r['path']}\n{r['taken_at']}\n"
            "Click=select · Double-click=open in viewer · "
            "Space=toggle reject")
        if tile.is_out_scope:
            tip += "\n" + t("日期范围外：仅作比较/推荐参考，不会被本次修改",
                            "Out of date range: context only, not modified")
        # R7(5.7): 三类徽章/框的 tooltip 写明下一步; 蓝框沿用帮助里的说法
        if tile.sugg_keep:
            tip += "\n" + t(
                "建议保留：系统建议保留这一张（完全相同组取最早导入；"
                "画面相似组取星级最高的）。只是建议。",
                "Suggested keep: the system suggests keeping this one "
                "(identical groups keep the earliest imported; similar "
                "groups keep the highest-rated). Just a suggestion.")
        elif tile.sugg_drop:
            tip += "\n" + t(
                "建议拒绝（红色虚线框）：与建议保留那张重复。按 空格 或 "
                "回车 采纳；也可以不动。",
                "Suggested reject (red dashed frame): duplicate of the "
                "suggested keep. Press Space or Enter to accept; or leave it.")
        if tile.is_focus:
            tip += "\n" + t(
                "蓝框 = 键盘焦点（单击/←→ 只选中，双击在查看器打开大图）",
                "Blue frame = keyboard focus (click/←→ selects only; "
                "double-click opens the viewer)")
        tile.setToolTip(tip)
        tile.update()

    def _sync_tiles(self):
        for tl in self._tiles:
            self.apply_tile_state(tl)
        self._sync_drop_btn()      # R5: 按钮文字/可用性跟着焦点照片走

    # ---------- R5: 鼠标淘汰入口 ----------
    def _focus_tile(self):
        """焦点照片块(_focus 指向的那块; 不在有效范围时取第 0 块)。"""
        if not self._tiles:
            return None
        if 0 <= self._focus < len(self._tiles):
            return self._tiles[self._focus]
        return self._tiles[0]

    def _drop_btn_clicked(self):
        """R5: 底部按钮标/撤「拒绝」——与空格键完全相同的 _toggle 语义。"""
        if self._cmp_on:
            return
        tl = self._focus_tile()
        if tl is None:
            return
        self._toggle(tl.pid)

    def _sync_drop_btn(self):
        """R5: 文字随焦点照片状态切换(标为拒绝/撤回拒绝); 当前页没有
        照片块或对比模式下禁用。"""
        if self._cmp_on or not self._tiles or self._cur_group() is None:
            self.drop_btn.setEnabled(False)
            return
        tl = self._focus_tile()
        if not self._can_modify(tl.pid):
            self.drop_btn.setEnabled(False)
            self.drop_btn.setToolTip(t("日期范围外的照片仅作参考，不会被修改",
                                       "Out-of-range photos are context only "
                                       "and cannot be modified"))
            return
        self.drop_btn.setEnabled(True)
        dropped = self._pick_now(tl.pid) == "reject"
        self.drop_btn.setText(t("撤回拒绝", "Undo reject") if dropped
                              else t("标为拒绝", "Mark reject"))
        self.drop_btn.setToolTip(t("作用于选中的照片（等同空格键）",
                                   "Acts on the selected photo (same as "
                                   "Space)"))

    # ---------- 缩略图(后台; R1 双管线) ----------
    def _path_of(self, pid: int):
        r = self._cur_group()["rows"].get(pid) if self._cur_group() else None
        if r is None:
            for g in self._groups:
                if pid in g["rows"]:
                    r = g["rows"][pid]
                    break
        return r["path"] if r is not None else None

    def _start_job(self, pid: int, size: int, sig):
        path = self._path_of(pid)
        if path is None:
            return False
        QThreadPool.globalInstance().start(_ThumbJob(
            self.lib.root, pid, path, self._fh_map.get(pid), size,
            self._gen, sig, self._stop))
        return True

    # ---- 照片块大图: 只服务当前页; 档位按显示宽×DPR 选(R1c) ----
    def _request_tile_thumb(self, pid: int, size: int):
        fh = self._fh_map.get(pid)
        if not fh:
            return False
        key = (fh, size)
        if key in self._tile_cache or key in self._req_tile:
            return False
        if self._start_job(pid, size, self._tile_sig):
            self._req_tile.add(key)
            self._tile_jobs += 1
            return True
        self._tile_failed.add(key)
        for tl in self._tiles:
            if self._fh_map.get(tl.pid) == fh and size == self._tile_size:
                tl.set_failed(True)
        return False

    def _tile_ready(self, pid: int, gen: int, size: int, img):
        if gen != self._gen:
            return
        fh = self._fh_map.get(pid)
        if not fh:
            return
        key = (fh, size)
        # RC4 模块三: 成功/失败都清在途标记 → 失败后允许再次请求(重试)
        self._req_tile.discard(key)
        if img is None or img.isNull():
            self._tile_failed.add(key)
            for tl in self._tiles:
                if self._fh_map.get(tl.pid) == fh \
                        and size == self._tile_size:
                    tl.set_failed(True)
            self._maybe_queue_video_retry(pid)
            return
        self._tile_failed.discard(key)
        pm = QPixmap.fromImage(img)
        self._tile_cache[key] = pm
        while len(self._tile_cache) > TILE_CACHE_MAX:
            old = next(iter(self._tile_cache))   # 丢最早的一张
            self._tile_cache.pop(old)
            self._req_tile.discard(old)          # R1b: 允许再次请求
        self._tile_cache_peak = max(self._tile_cache_peak,
                                    len(self._tile_cache))
        # R8: 完全相同组的照片共用一个 file_hash → 同哈希的当前页块都要贴图
        for tl in self._tiles:
            if self._fh_map.get(tl.pid) == fh:
                tl.set_failed(False)
                tl.set_pixmap(pm)

    # ---- 列表行小图: 只为可视行(±2 行)请求, 滚动时补(R1a) ----
    def _visible_row_range(self):
        sb = self.list_scroll.verticalScrollBar()
        vh = max(0, self.list_scroll.viewport().height())
        row_h = GroupRow.H + 4
        first = max(0, sb.value() // row_h - ROW_VIEW_MARGIN)
        last = min(len(self._rows) - 1,
                   (sb.value() + vh) // row_h + ROW_VIEW_MARGIN)
        return first, max(first - 1, last)

    def _request_visible_row_thumbs(self):
        if not self._rows or not self._fh_map:
            return
        a, b = self._visible_row_range()
        for i in range(a, b + 1):
            if not (0 <= i < len(self._rows)):
                continue
            for pid in self._rows[i]._thumb_pids:
                fh = self._fh_map.get(pid)
                if fh and fh in self._row_failed:
                    continue      # 失败行保留占位; 显式点击/重试/重扫时再请求
                self._request_row_thumb(pid)

    def _request_row_thumb(self, pid: int):
        fh = self._fh_map.get(pid)
        if not fh:
            return False
        if fh in self._row_thumbs or fh in self._req_row:
            return False
        if self._start_job(pid, ROW_THUMB, self._row_sig):
            self._req_row.add(fh)
            self._row_jobs += 1
            return True
        self._row_failed.add(fh)
        for row in self._rows:
            if any(self._fh_map.get(p) == fh for p in row._thumb_pids):
                row.refresh_thumbs()
        return False

    def _row_ready(self, pid: int, gen: int, size: int, img):
        if gen != self._gen or size != ROW_THUMB:
            return
        fh = self._fh_map.get(pid)
        if not fh:
            return
        # RC4 模块三: 成功/失败都清在途标记 → 失败后允许再次请求(重试)
        self._req_row.discard(fh)
        if img is None or img.isNull():
            self._row_failed.add(fh)
            self._maybe_queue_video_retry(pid)
            for row in self._rows:
                if any(self._fh_map.get(p) == fh for p in row._thumb_pids):
                    row.refresh_thumbs()
            return
        self._row_failed.discard(fh)
        self._row_thumbs[fh] = QPixmap.fromImage(img)
        while len(self._row_thumbs) > ROW_CACHE_MAX:
            old = next(iter(self._row_thumbs))
            self._row_thumbs.pop(old)
            self._req_row.discard(old)
        self._row_cache_peak = max(self._row_cache_peak,
                                   len(self._row_thumbs))
        # R8 同类: 行按 file_hash 命中就刷新(别的组/行可能含同哈希照片)
        for row in self._rows:
            if any(self._fh_map.get(p) == fh for p in row._thumb_pids):
                row.refresh_thumbs()

    def _maybe_queue_video_retry(self, pid: int) -> bool:
        """视频缩略图缓存缺失/加载失败: 若有 controller 则请求补生成
        (占位 + 手动点击/重扫可重试; 绝不在此解码视频文件)。"""
        pid = int(pid)
        if pid in self._video_regen_req:
            return False
        is_video = False
        for g in self._groups:
            r = (g.get("rows") or {}).get(pid)
            if r is not None:
                is_video = bool(int(r.get("is_video") or 0))
                break
        if not is_video:
            return False
        ctl = getattr(self.win, "_ctl", None)
        fn = getattr(ctl, "queue_video_thumb_retry", None) if ctl else None
        if not callable(fn):
            return False
        self._video_regen_req.add(pid)
        try:
            fn([pid])
            return True
        except Exception:
            return False

    def _retry_tile_thumb(self, tile: PhotoTile) -> bool:
        """点击失败占位块: 清在途/失败标记后重试一次缩略图请求。"""
        pid = int(tile.pid)
        fh = self._fh_map.get(pid)
        if not fh:
            return False
        key = (fh, self._tile_size)
        self._tile_failed.discard(key)
        tile.set_failed(False)
        self._maybe_queue_video_retry(pid)
        return self._request_tile_thumb(pid, self._tile_size)

    def _retry_row_thumbs(self, row: GroupRow) -> int:
        """点击失败占位行/显式刷新: 清失败标记后重试该行缩略图。"""
        n = 0
        for pid in row._thumb_pids:
            fh = self._fh_map.get(pid)
            if not fh or fh in self._row_thumbs:
                continue
            self._row_failed.discard(fh)
            self._maybe_queue_video_retry(pid)
            if self._request_row_thumb(pid):
                n += 1
        row.refresh_thumbs()
        return n

    def _retry_failed_thumbs(self) -> int:
        """显式重试所有失败占位(当前可见行 + 当前页照片块)。"""
        n = 0
        for row in self._rows:
            if any(getattr(row, "_thumbs_failed", []) or []):
                n += self._retry_row_thumbs(row)
        for tl in self._tiles:
            if getattr(tl, "_failed", False):
                if self._retry_tile_thumb(tl):
                    n += 1
        return n

    # ---------- 写库(一律先 MarkUndo 入栈; S5 语义) ----------
    def _block_out_of_scope(self, pid) -> bool:
        """日期范围外的照片不得被修改(只作比较/推荐上下文)。"""
        if self._can_modify(pid):
            return False
        self.set_status(t(
            "日期范围外的照片仅作比较参考，不会被修改",
            "Out-of-range photos are comparison context only and are not "
            "modified"))
        return True

    def _mark_drop(self, pid: int):
        if self._block_out_of_scope(pid):
            return False
        if self._pick_now(pid) == "reject":
            return True
        from .last_usable import confirm_last_usable, show_blocked
        ok, confirmed = confirm_last_usable(self, self.lib, [pid])
        if not ok:
            return False
        mu = MarkUndo.get(self.lib)
        mu.push_pick([pid], "reject")
        try:
            res = self.lib.set_pick_checked(
                [pid], "reject", confirmed_risks=confirmed)
            if not res.get("ok"):
                mu.discard_last(kind="pick", ids=[pid])
                show_blocked(self, res.get("blocked") or [])
                return False
        except Exception as exc:
            mu.discard_last(kind="pick", ids=[pid])
            self.set_status(t(f"标记失败：{exc}（未修改任何记录）",
                              f"Mark failed: {exc} (nothing changed)"))
            return False
        self._marks[pid] = "reject"
        self._ever_dirty = True
        self._after_change()
        return True

    def _restore_pid(self, pid: int):
        if self._block_out_of_scope(pid):
            return False
        if self._pick_now(pid) != "reject":
            return True
        target = self._restore_target(pid)
        mu = MarkUndo.get(self.lib)
        mu.push_pick([pid], target)
        try:
            if target == "":
                self.lib.set_pick([pid], "", note=self._orig_note.get(pid, ""))
            else:
                self.lib.set_pick([pid], target)
        except Exception as exc:
            mu.discard_last(kind="pick", ids=[pid])
            self.set_status(t(f"恢复标记失败：{exc}（未修改任何记录）",
                              f"Restore mark failed: {exc} (nothing changed)"))
            return False
        self._marks[pid] = target
        self._ever_dirty = True
        self._after_change()
        return True

    def _toggle(self, pid: int):
        if self._pick_now(pid) == "reject":
            self._restore_pid(pid)
        else:
            self._mark_drop(pid)

    def _commit_group(self):
        """回车(S5): 本组还没标记的照片全部写成 keep, 跳下一个未取舍组。"""
        g = self._cur_group()
        if g is None:
            return
        old_ids = set(g["ids"])
        old_pos = self._cur
        todo0 = [pid for pid in g["ids"]
                 if self._can_modify(pid) and self._pick_now(pid) == ""]
        if todo0:
            mu = MarkUndo.get(self.lib)
            state = {"ids": list(todo0), "undo_ids": None}
            try:
                # RC4 模块二 #1: 批量操作系统事务内复核 DB 最新人工决定
                with self.lib.batch_transaction():
                    db = _dlg_db_picks(self, g["ids"])
                    todo = [pid for pid in todo0
                            if db.get(int(pid), self._pick_now(pid)) == ""]
                    state["ids"] = todo
                    if todo:
                        mu.push_pick(todo, "keep")
                        state["undo_ids"] = list(todo)
                        self.lib.set_pick(todo, "keep")
            except Exception as exc:
                if state.get("undo_ids"):
                    mu.discard_last(kind="pick", ids=state["undo_ids"])
                self.set_status(t(f"提交本组失败：{exc}（未修改任何记录）",
                                  f"Commit group failed: {exc} (nothing changed)"))
                return
            for pid in state["ids"]:
                self._marks[pid] = "keep"
            if state["ids"]:
                self._ever_dirty = True
        self._jump_next_undecided(after_ids=old_ids, after_pos=old_pos)

    def _jump_next_undecided(self, after_ids: set | None = None,
                             after_pos: int | None = None,
                             wrap: bool = True):
        """按最新状态重建列表/筛选排序并更新选中项, 选下一个未取舍组;
        旧组已被移出筛选时按旧位置向后找, 找不到从列表头部重新定位。"""
        g = self._cur_group()
        if after_ids is None:
            after_ids = set(g["ids"]) if g is not None else None
        if after_pos is None:
            after_pos = self._cur
        self._after_change(rebuild=True, keep_ids=after_ids,
                           fallback_pos=after_pos, prefer_undecided=True,
                           wrap=wrap)
        cur = self._cur_group()
        # 若调用时旧组本身仍是未取舍(非提交路径), 未匹配移出时应继续往后找
        if cur is not None and not self._is_decided(cur) and after_ids \
                and set(cur["ids"]) == set(after_ids):
            np = self._next_undecided_pos(self._cur + 1, wrap=wrap)
            if np is not None and np != self._cur:
                self._select(np)
                cur = self._cur_group()
        if cur is None or self._is_decided(cur) or (
                after_ids and set(cur["ids"]) == set(after_ids)):
            self.set_status(t("后面没有未取舍的组了",
                              "No undecided groups left"))

    def _after_change(self, *, rebuild: bool = False,
                      keep_ids: set | None = None,
                      fallback_pos: int | None = None,
                      prefer_undecided: bool = False,
                      wrap: bool = True):
        if rebuild:
            if keep_ids is None:
                g = self._cur_group()
                keep_ids = set(g["ids"]) if g is not None else None
            if fallback_pos is None:
                fallback_pos = self._cur
            self._rebuild_list(keep_ids=keep_ids, fallback_pos=fallback_pos,
                               prefer_undecided=prefer_undecided, wrap=wrap)
        else:
            self._sync_tiles()
            for row in self._rows:
                info = self._row_info(row.g)
                row.set_status(info["status"], info["decided"])
                row.setToolTip(info["tip"])
        self._refresh_pager()
        self._refresh_summary()
        self._sync_status()
        self.gv.update_hint()

    def _undo(self):
        """Ctrl+Z: 直接 undo() 并刷新(栈与时间线/过片共用)。"""
        if self._cmp_on:
            self._cmp_exit()
        ent = MarkUndo.get(self.lib).undo()
        if not ent:
            return
        if ent.get("ok") is False:
            self.set_status(t("撤销失败：未修改任何记录",
                              "Undo failed: nothing changed"))
            return
        for pid in ent["ids"]:
            if pid in self._fh_map:
                r = self.lib.conn.execute(
                    "SELECT pick FROM photos WHERE id=?", (pid,)).fetchone()
                if r is not None:
                    self._marks[pid] = r["pick"] or ""
        self._after_change(rebuild=True, prefer_undecided=True)
        self.set_status(t("已撤销", "Undone"))

    def _undo_all(self):
        """撤销本次全部: 所有 pick 回到会话起点值(含备注)。"""
        ids = sorted(self._changed_ids())
        if not ids:
            return
        mu = MarkUndo.get(self.lib)
        mu.push_pick(ids, "")
        old = {pid: {"pick": self._orig.get(pid, ""),
                     "note": self._orig_note.get(pid, "")} for pid in ids}
        try:
            if hasattr(self.lib, "batch_transaction"):
                with self.lib.batch_transaction():
                    for pid in ids:
                        target = old[pid]["pick"]
                        if target == "":
                            self.lib.set_pick(
                                [pid], "", note=old[pid]["note"])
                        else:
                            self.lib.set_pick([pid], target)
            elif hasattr(self.lib, "restore_mark_snapshot"):
                res = self.lib.restore_mark_snapshot(ids, old, "pick")
                if not res.get("ok"):
                    raise RuntimeError(res.get("error") or "db_error")
            else:
                for pid in ids:
                    target = old[pid]["pick"]
                    if target == "":
                        self.lib.set_pick([pid], "", note=old[pid]["note"])
                    else:
                        self.lib.set_pick([pid], target)
        except Exception as exc:
            mu.discard_last(kind="pick", ids=ids)
            self.set_status(t(f"撤销本次全部失败：{exc}（未修改任何记录）",
                              f"Undo all failed: {exc} (nothing changed)"))
            return
        for pid in ids:
            self._marks[pid] = old[pid]["pick"]
        self._user_keep.clear()
        self._ever_dirty = True
        self._after_change(rebuild=True, prefer_undecided=True)
        self.set_status(t("已撤销本次全部", "Undone all this session"))

    # ---------- 建议与批量动作 ----------
    def _open_manual_compare(self, g, *, why="", keep=None):
        """RC4 模块二 #5: 需人工处理的分支复用 CompareDialog(不新建页):
        传入完整候选组 + 推荐理由 + 范围内外状态, 可执行保留/拒绝/暂不处理。"""
        if g is None or not (g.get("ids") or []):
            return None
        ids = [int(p) for p in g["ids"]]
        scope = {int(p) for p in self._group_scope_ids(g)}
        if keep is None:
            kp, st = self._resolve_keep(g)
            keep = kp if st == "ok" else None
        else:
            keep = int(keep) if int(keep) in ids else None
        pid0 = keep if keep in ids else next(
            (p for p in ids if p in scope), ids[0])
        kind = g.get("kind") or "similar"
        if kind == "exact":
            rule = t("完全相同组：建议保留=最早导入",
                     "Identical group: suggested keep = earliest imported")
        else:
            rule = t("画面相似组：建议保留=星级最高→AI美学最高→拍摄最早",
                     "Similar group: suggested keep = highest rating → "
                     "highest AI aesthetic → earliest shot")
        context = {
            "source": "dup",
            "kind": kind,
            "scope_ids": sorted(scope),
            "suggested_keep": keep,
            "manual_why": why or "",
            "manual_text": _manual_reason_text(why) if why else "",
            "reason_rule": rule,
        }
        try:
            from .compare_dialog import open_compare_dialog
            return open_compare_dialog(
                self.lib, self.win, pid0, owner=self.win, ids=ids,
                context=context, on_closed=self._on_manual_compare_closed)
        except Exception as exc:
            self.set_status(t(f"打开比较窗口失败：{exc}",
                              f"Failed to open compare dialog: {exc}"))
            return None

    def _on_manual_compare_closed(self, _r=0):
        if getattr(self, "_closing", False):
            return
        self._reload_marks_from_db(refresh=True)

    def _adopt_group(self):
        """RC4: 完全相同组按建议标记; 建议保留被 reject 时改选替代候选;
        范围外/全部拒绝转人工比较; 已有明确人工决定保留不重复处理;
        执行前事务内复核 DB 最新人工决定(不覆盖人工决定)。"""
        g = self._cur_group()
        if g is None:
            return
        if g.get("kind") != "exact":
            self.set_status(_adopt_reason_text(self, g))
            return
        info = _classify_exact_group(self, g)
        cat = info.get("category")
        if cat == "decided":
            self.set_status(_adopt_reason_text(self, g))
            return
        if cat == "manual":
            why = info.get("why") or ""
            self.set_status(_manual_reason_text(why))
            _dlg_open_manual(self, g, why=why, keep=info.get("keep"))
            return
        if cat == "empty":
            return
        keep = int(info["keep"])
        ids = list(info["ids"] or [])
        if not ids:
            self.set_status(_adopt_reason_text(self, g))
            return
        from .last_usable import confirm_last_usable, show_blocked
        ok, confirmed = confirm_last_usable(self, self.lib, ids)
        if not ok:
            return
        mu = MarkUndo.get(self.lib)
        state = {"ids": list(ids), "undo_ids": None, "outcome": None,
                 "fresh": None, "blocked": None, "user_keep": None}
        try:
            with self.lib.batch_transaction():
                db = _dlg_db_picks(self, g["ids"])
                pick_of = lambda p, _db=db: _db.get(
                    int(p), self._pick_now(p))   # noqa: E731
                fresh = _classify_exact_group(self, g, pick_of=pick_of)
                state["fresh"] = fresh
                if fresh.get("category") in ("decided", "manual", "empty"):
                    state["outcome"] = "changed"
                    return
                fkeep = int(fresh.get("keep") or 0)
                orig_ids = set(ids)
                ids2 = [p for p in (fresh.get("ids") or [])
                        if p in orig_ids and p != fkeep
                        and pick_of(p) == ""]
                state["ids"] = ids2
                if not ids2:
                    state["outcome"] = "empty"
                    return
                if fresh.get("why") == "keep_rejected_replaced":
                    state["user_keep"] = fkeep
                mu.push_pick(ids2, "reject")
                state["undo_ids"] = list(ids2)
                res = self.lib.set_pick_checked(
                    ids2, "reject", confirmed_risks=confirmed)
                if not res.get("ok"):
                    state["outcome"] = "blocked"
                    state["blocked"] = res.get("blocked") or []
                    return
                state["outcome"] = "ok"
        except Exception as exc:
            if state.get("undo_ids"):
                mu.discard_last(kind="pick", ids=state["undo_ids"])
            self.set_status(t(f"采用建议失败：{exc}（未修改任何记录）",
                              f"Apply suggestion failed: {exc} "
                              "(nothing changed)"))
            return
        if state["outcome"] == "ok":
            if state.get("user_keep") is not None:
                self._user_keep[g["key"]] = int(state["user_keep"])
            for pid in state["ids"]:
                self._marks[pid] = "reject"
                r = (g.get("rows") or {}).get(pid)
                if r is not None:
                    r["pick"] = "reject"
            self._ever_dirty = True
            self._after_change(rebuild=True, prefer_undecided=True)
            return
        if state.get("undo_ids"):
            mu.discard_last(kind="pick", ids=state["undo_ids"])
        if state["outcome"] == "blocked":
            show_blocked(self, state.get("blocked") or [])
            return
        if state["outcome"] == "changed":
            self._reload_marks_from_db(refresh=True)
            fresh = state.get("fresh") or {}
            if fresh.get("category") == "manual":
                why = fresh.get("why") or ""
                self.set_status(_manual_reason_text(why))
                _dlg_open_manual(self, g, why=why, keep=fresh.get("keep"))
            else:
                self.set_status(_adopt_reason_text(self, self._cur_group() or g))
            return
        if state["outcome"] == "empty":
            self._reload_marks_from_db(refresh=True)
            self.set_status(_adopt_reason_text(self, self._cur_group() or g))

    def _adopt_all(self):
        """RC4 模块二 #4: 全部采用建议四类分组(不静默跳过):
        已有明确人工决定→保留不重复处理; 建议保留被 reject→替代候选或人工;
        建议保留在范围外→人工比较; 可安全自动→事务内复核 DB 后自动执行。
        作用域=当前查重结果中的全部完全相同组(不随左侧筛选变化)。"""
        plan0 = _adopt_plan(self)
        decided = plan0.get("decided") or []
        manual = plan0.get("manual") or []
        auto_entries = list(plan0.get("auto") or []) + list(plan0.get("alt") or [])
        n = sum(len(e.get("ids") or []) for e in auto_entries)
        if n == 0:
            if manual:
                self.set_status(t(
                    "没有可自动采用的照片；" + _dlg_manual_summary(self, plan0)
                    + "。已打开人工比较界面。",
                    "Nothing can be applied automatically; "
                    + _dlg_manual_summary(self, plan0)
                    + ". Manual compare opened."))
                _dlg_open_manual(self, manual[0]["g"],
                                 why=manual[0].get("why") or "",
                                 keep=manual[0].get("keep"))
                return
            if decided:
                QMessageBox.information(
                    self, t("全部采用建议", "Apply all suggestions"),
                    t("没有可处理的完全相同组：已有明确人工决定的组会保留"
                      "现有决定，不重复处理。",
                      "No identical groups to process: groups with explicit "
                      "manual decisions keep them and are not reprocessed."))
            else:
                QMessageBox.information(
                    self, t("全部采用建议", "Apply all suggestions"),
                    t("没有可处理的完全相同组。",
                      "No identical groups to process."))
            return
        from .last_usable import confirm_last_usable, show_blocked
        ids_plan = [p for e in auto_entries for p in (e.get("ids") or [])]
        ok, confirmed = confirm_last_usable(self, self.lib, ids_plan)
        if not ok:
            return
        body = t(
            f"对当前查重结果中的全部完全相同组按建议标记？\n\n将把 {n} 张"
            "照片标为「拒绝」（=拒绝，可撤销；原始文件绝不动）；只处理未"
            "标记的照片，绝不覆盖人工决定。",
            f"Apply suggestions to all identical groups in this duplicate "
            f"scan?\n\n{n} photo(s) will be marked rejected (= reject, undoable; "
            "original files are never touched); only unmarked photos are "
            "touched and manual decisions are never overwritten.")
        body += "\n\n" + _adopt_all_scope_text(self)
        summary = _dlg_manual_summary(self, plan0)
        if summary:
            body += "\n\n" + t("分组处置：" + summary, "Breakdown: " + summary)
        if manual:
            body += "\n\n" + t(
                f"其中 {len(manual)} 组需人工比较；确认后将自动打开比较界面"
                "（可暂不处理）。",
                f"{len(manual)} group(s) need a manual comparison; the "
                "compare view will open after applying.")
        if QMessageBox.question(
                self, t("全部采用建议", "Apply all suggestions"), body,
                QMessageBox.Yes | QMessageBox.No,
                defaultButton=QMessageBox.No) != QMessageBox.Yes:
            return
        mu = MarkUndo.get(self.lib)
        state = {"ids": None, "undo_ids": None, "outcome": None,
                 "blocked": None, "fresh_plan": None, "entries": None}
        try:
            with self.lib.batch_transaction():
                all_ids = [p for g in self._groups
                           if g.get("kind") == "exact"
                           for p in (g.get("ids") or [])]
                db = _dlg_db_picks(self, all_ids)
                pick_of = lambda p, _db=db: _db.get(
                    int(p), self._pick_now(p))   # noqa: E731
                fresh = _adopt_plan(self, pick_of=pick_of)
                state["fresh_plan"] = fresh
                orig_groups = {id(e["g"]) for e in auto_entries}
                orig_ids = set(ids_plan)
                entries = []
                for e in (fresh.get("auto") or []) + (fresh.get("alt") or []):
                    if id(e["g"]) not in orig_groups:
                        continue
                    fkeep = int(e.get("keep") or 0)
                    sel = [p for p in (e.get("ids") or [])
                           if p in orig_ids and p != fkeep
                           and pick_of(p) == ""]
                    if sel:
                        entries.append((e, sel))
                ids_all = []
                for _e, sel in entries:
                    for p in sel:
                        if p not in ids_all:
                            ids_all.append(p)
                state["ids"] = ids_all
                state["entries"] = entries
                if not ids_all:
                    state["outcome"] = "empty"
                    return
                mu.push_pick(ids_all, "reject")
                state["undo_ids"] = list(ids_all)
                res = self.lib.set_pick_checked(
                    ids_all, "reject", confirmed_risks=confirmed)
                if not res.get("ok"):
                    state["outcome"] = "blocked"
                    state["blocked"] = res.get("blocked") or []
                    return
                state["outcome"] = "ok"
        except Exception as exc:
            if state.get("undo_ids"):
                mu.discard_last(kind="pick", ids=state["undo_ids"])
            self.set_status(t(f"全部采用建议失败：{exc}（未修改任何记录）",
                              f"Apply all suggestions failed: {exc} "
                              "(nothing changed)"))
            return
        if state["outcome"] == "ok":
            for e, _sel in state.get("entries") or []:
                if e.get("why") == "keep_rejected_replaced":
                    self._user_keep[e["g"]["key"]] = int(e["keep"])
            applied_ids = set(state.get("ids") or [])
            for pid in applied_ids:
                self._marks[pid] = "reject"
                for g in self._groups:
                    if pid in (g.get("ids") or []) \
                            and pid in (g.get("rows") or {}):
                        g["rows"][pid]["pick"] = "reject"
            self._ever_dirty = True
            self._after_change(rebuild=True, prefer_undecided=True)
            msg = t(f"已应用建议：标记 {len(applied_ids)} 张为拒绝",
                    f"Applied suggestions: {len(applied_ids)} marked rejected")
            if decided:
                msg += " · " + t(f"保留已有决定 {len(decided)} 组",
                                 f"{len(decided)} decided group(s) kept")
            if manual:
                msg += " · " + t(f"{len(manual)} 组需人工比较",
                                 f"{len(manual)} group(s) need manual compare")
            self.set_status(msg)
            if manual:
                _dlg_open_manual(self, manual[0]["g"],
                                 why=manual[0].get("why") or "",
                                 keep=manual[0].get("keep"))
            return
        if state.get("undo_ids"):
            mu.discard_last(kind="pick", ids=state["undo_ids"])
        if state["outcome"] == "blocked":
            show_blocked(self, state.get("blocked") or [])
            return
        if state["outcome"] == "empty":
            self._reload_marks_from_db(refresh=True)
            self.set_status(t(
                "没有可应用的建议（人工决定已更新，未修改任何照片）。",
                "No suggestions to apply (manual decisions changed; "
                "nothing was modified)."))
            fresh = state.get("fresh_plan") or {}
            fman = fresh.get("manual") or []
            if fman:
                _dlg_open_manual(self, fman[0]["g"],
                                 why=fman[0].get("why") or "",
                                 keep=fman[0].get("keep"))

    # ---------- 次要动作(R2: 范围只限本次会话标的) ----------
    def _db_recheck_session_drops(self, ids):
        """RC4 模块二 #1: 批量动作执行前以 DB 最新人工决定复核;
        只保留库里仍为 reject 的照片(别处已改回则不再处理)。"""
        if not ids:
            return []
        db = _dlg_db_picks(self, ids)
        still = [p for p in ids if db.get(int(p)) == "reject"]
        if len(still) != len(ids):
            self._reload_marks_from_db(refresh=False)
        return still

    def _quarantine(self):
        ids = self._db_recheck_session_drops(self._session_drop_ids())
        if not ids:
            return                    # 本次没标/已被别处改回 → 不再处理
        from .quarantine_dialog import QuarantineDialog
        QuarantineDialog(self.lib, self.win, selected=ids).exec()
        self._scan()      # 文件位置变了: 重扫刷新路径与缩略图
        self._prune_orphans()   # 被隔离的 pid 已不在任何组, 清出会话记录

    def _remove_dropped(self):
        ids = self._db_recheck_session_drops(self._session_drop_ids())
        if not ids:
            return
        from .last_usable import confirm_last_usable, show_blocked
        ok, confirmed = confirm_last_usable(
            self, self.lib, ids, target="delete")
        if not ok:
            return
        n = len(ids)
        m = self._pre_existing_rejects_all()
        body = t(
            f"本次标记 {n} 张「拒绝」。\n\n移除这些记录？\n\n"
            "只删鸟迹记录与缩略图缓存，原始文件绝不会被移动或删除。",
            f"{n} photo(s) marked rejected in this session.\n\nRemove these "
            "records?\n\nOnly the BirdTrace record and thumbnail cache are "
            "deleted; original files are never touched.")
        if m:
            body += "\n\n" + t(
                f"这些组里另有 {m} 张以前标的「拒绝」不在本次范围内。",
                f"{m} photo(s) in these groups were rejected earlier and "
                "are not in this session's scope.")
        scope_note = _dlg_scope_brief(self)
        if scope_note:
            body += "\n\n" + scope_note
        r = QMessageBox.question(
            self, t("从鸟迹移除", "Remove from BirdTrace"), body,
            QMessageBox.Yes | QMessageBox.No, defaultButton=QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        try:
            res = self.lib.remove_photos_checked(
                ids, confirmed_risks=confirmed)
        except Exception as exc:
            self.set_status(t(f"移除失败：{exc}（未修改任何记录）",
                              f"Remove failed: {exc} (nothing changed)"))
            return
        if not res.get("ok"):
            if res.get("blocked"):
                show_blocked(self, res.get("blocked"))
            else:
                self.set_status(t(
                    f"移除失败：{res.get('error') or 'db_error'}"
                    "（未修改任何记录）",
                    f"Remove failed: {res.get('error') or 'db_error'} "
                    "(nothing changed)"))
            return
        self._ever_dirty = True
        # 已移除的记录立即清出会话记录(不等后台重扫回来)
        for pid in ids:
            self._marks.pop(pid, None)
            self._orig.pop(pid, None)
            self._orig_note.pop(pid, None)
        self._emit_library_changed()
        self._scan()
        self._prune_orphans()

    def _open_viewer(self, pid=None):
        g = self._cur_group()
        if g is None:
            return
        ids = list(g["ids"])
        if pid is None:
            pid = self._tiles[self._focus].pid \
                if 0 <= self._focus < len(self._tiles) else ids[0]
        if pid not in ids:
            pid = ids[0]
        from .viewer import open_photo_viewer
        open_photo_viewer(self.lib, self.win, pid, ids, owner=self.win)

    # ---------- 状态与按钮 ----------
    def _cur_group(self):
        if 0 <= self._cur < len(self._visible):
            return self._visible[self._cur]
        return None

    def _refresh_summary(self):
        ne = len(self._res.get("exact") or [])
        ns = len(self._res.get("similar") or [])
        if self._scan_err:
            self.summary.setText(t(f"扫描失败: {self._scan_err}",
                                   f"Scan failed: {self._scan_err}"))
        else:
            self.summary.setText(t(
                f"扫描 {self._res.get('scanned', 0)} 张：完全相同 {ne} 组 · "
                f"画面相似 {ns} 组",
                f"Scanned {self._res.get('scanned', 0)}: {ne} identical · "
                f"{ns} similar"))
        lab_scope = [t("全部", "All"),
                     t(f"完全相同 ({ne})", f"Identical ({ne})"),
                     t(f"画面相似 ({ns})", f"Similar ({ns})")]
        n_dec = sum(1 for g in self._groups if self._is_decided(g))
        n_open = len(self._groups) - n_dec
        lab_stage = [t(f"未取舍 ({n_open})", f"Open ({n_open})"),
                     t(f"已处理 ({n_dec})", f"Processed ({n_dec})")]
        for seg, labs in ((self.seg_scope, lab_scope),
                          (self.seg_stage, lab_stage)):
            for b, txt in zip(seg.buttons, labs):
                if b.text() != txt:
                    b.setText(txt)
                b.setMinimumWidth(b.sizeHint().width())
        nd = len(self._changed_ids() & set(self._drop_ids()))
        self.stat_lab.setText(t(
            f"未取舍 {n_open} 组 · 已处理 {n_dec} 组 · 本次标记拒绝 {nd} 张",
            f"{n_open} open · {n_dec} processed · {nd} rejected this session"))

    def _sync_status(self):
        g = self._cur_group()
        if g is None:
            self.group_lab.setText("")
        else:
            c = self._pick_counts(g)
            self.group_lab.setText(t(
                f"本组：保留 {c['keep']} · 待定 {c['pending']} · "
                f"拒绝 {c['reject']}",
                f"This group: keep {c['keep']} · pending {c['pending']} · "
                f"reject {c['reject']}"))
        self.undo_all_btn.setVisible(bool(self._changed_ids()))
        # R2: 隔离/移除只针对本次会话标的「拒绝」
        has_session_drop = bool(self._session_drop_ids())
        self.quar_btn.setEnabled(has_session_drop)
        self.rm_btn.setEnabled(has_session_drop)
        # RC4 模块二 #2: 采用建议入口显性化 —— 无 exact/相似组/已处理/
        # 建议保留被拒/范围外都给明确原因文案(adopt_lab + tooltip), 不再
        # 只隐藏/置灰; 「全部采用建议」作用域在 tooltip/确认框标明。
        has_exact = any(g["kind"] == "exact" for g in self._groups)
        self.adopt_btn.setVisible(has_exact)
        self.adopt_all_btn.setVisible(has_exact)
        self.adopt_btn.setEnabled(has_exact and g is not None
                                  and g["kind"] == "exact")
        reason_txt = _adopt_reason_text(self, g)
        self.adopt_lab.setText(reason_txt)
        self.adopt_lab.setVisible(bool(reason_txt))
        if has_exact:
            scope_tip = _adopt_all_scope_text(self)
            self.adopt_all_btn.setToolTip(scope_tip)
            if reason_txt:
                self.adopt_btn.setToolTip(reason_txt)
        self.cmp_btn.setEnabled(g is not None and len(g["ids"]) >= 2)
        self._sync_drop_btn()      # R5: 文字/可用性随状态行一起刷新
        self.adopt_all_btn.setEnabled(has_exact)

    def _refresh_all(self):
        self._refresh_summary()
        self._sync_status()
        self._sync_tiles()
        self._refresh_pager()
        self._update_scope_lab()
        self.gv.update_hint()

    def set_status(self, text: str):
        self.status_lab.setText(text)
        self._status_timer.start(2500)

    # ---------- 左列表收起(S2) ----------
    def _set_left_visible(self, on: bool):
        self._collapsed = not on
        self.left_body.setVisible(on)
        self.left_host.setFixedWidth(LIST_W if on else LIST_W_COLLAPSED)
        self.collapse_btn.setText("«" if on else "»")
        self.gv.update_hint()

    def _apply_left_state(self):
        self._set_left_visible(not self._collapsed)

    def _key_tab(self):
        self._set_left_visible(self._collapsed)

    # ---------- 快捷键分发 ----------
    def _key_digit(self, n: int):
        if self._cmp_on:
            return
        if 1 <= n <= len(self._tiles):
            tl = self._tiles[n - 1]
            self._focus = n - 1
            self._toggle(tl.pid)

    def _key_space(self):
        if self._cmp_on:
            self._cmp_skip()
            return
        if 0 <= self._focus < len(self._tiles):
            self._toggle(self._tiles[self._focus].pid)

    def _key_left(self):
        if self._cmp_on:
            self._cmp_back()
            return
        self._focus = max(0, self._focus - 1)
        self._sync_tiles()

    def _key_right(self):
        if self._cmp_on:
            self._cmp_better()
            return
        self._focus = min(max(0, len(self._tiles) - 1), self._focus + 1)
        self._sync_tiles()

    def _key_d(self):
        """D 只留建议(与 _adopt_group/_adopt_all/plan_auto_cull 语义统一):
        建议保留被 reject → 排除后改选替代候选或转人工; 范围外→人工比较;
        只标未标记照片(pick==''), 绝不覆盖人工决定。"""
        if self._cmp_on:
            return
        g = self._cur_group()
        if g is None:
            return
        scope = self._group_scope_ids(g)
        keep, st = self._resolve_keep(g)
        if st == "keep_out_of_scope":
            why = WHY_KEEP_OUT_OF_SCOPE
            self.set_status(_manual_reason_text(why))
            _dlg_open_manual(self, g, why=why, keep=keep)
            return
        if st == "all_rejected" or st == "empty" or keep is None:
            self.set_status(t("本组已全部标「拒绝」",
                              "Every photo here is already marked rejected"))
            _dlg_open_manual(self, g, why=WHY_KEEP_REJECTED, keep=None)
            return
        raw = self._raw_keep(g)
        if raw != keep and self._pick_now(raw) == "reject":
            self._user_keep[g["key"]] = keep   # 皇冠让位, 跟着替代候选走
        for pid in g["ids"]:
            if pid != keep and pid in scope and self._pick_now(pid) == "":
                self._mark_drop(pid)

    def _key_x(self):
        if self._cmp_on:
            self._cmp_reject()

    def _key_k(self):
        if self._cmp_on:
            self._cmp_better()
            return
        g = self._cur_group()
        if g is None:
            return
        for pid in list(g["ids"]):
            if self._can_modify(pid) and self._pick_now(pid) == "reject":
                self._restore_pid(pid)

    def _key_v(self):
        if not self._cmp_on:
            self._open_viewer()

    def _key_c(self):
        if self._cmp_on:
            self._cmp_exit()
        else:
            self._cmp_enter()

    def _key_return(self):
        if self._cmp_on:
            self._cmp_finish()
        else:
            self._commit_group()

    def _next_group(self):
        if self._cur + 1 < len(self._visible):
            self._select(self._cur + 1)

    def _prev_group(self):
        if self._cur > 0:
            self._select(self._cur - 1)

    def _sync_toggled(self, on: bool):
        self._sync_zoom = bool(on)

    def _apply_sync_ui(self):
        self.gv.sync_chk.blockSignals(True)
        self.gv.sync_chk.setChecked(self._sync_zoom)
        self.gv.sync_chk.blockSignals(False)

    # ---------- 择优对比(S3) ----------
    def _cmp_enter(self):
        g = self._cur_group()
        if g is None:
            return
        if len(g["ids"]) < 2:
            self.set_status(t("至少 2 张才能择优对比",
                              "Need at least 2 photos to compare"))
            return
        cands = [p for p in g["ids"] if self._pick_now(p) != "reject"]
        if len(cands) < 2:
            self.set_status(t("可对比的照片不足（其余已标「拒绝」）",
                              "Not enough photos left to compare"))
            return
        best = self._eff_keep(g)
        if best not in cands:
            best = cands[0]
        self._cmp_best = best
        self._cmp_queue = [p for p in cands if p != best]
        self._cmp_idx = 0
        self._cmp_seen = 0
        self._cmp_hist = []
        self._cmp_req = set()
        self._cmp_gen += 1
        self._cmp_on = True
        self.gv.stack.setCurrentIndex(1)
        self._cmp_load()
        self._sync_drop_btn()      # R5: 对比模式下「标为拒绝」按钮禁用

    def _cmp_exit(self):
        """退出对比并清空全部对比状态(R1b): 不留对旧组照片的引用, 两个
        对比视图的画面与标签一并清掉, 保证换组后不会显示上一组的照片
        (P1 根因: 换组路漏了退出, 残留状态吞 V/回车/X/D)。幂等, 可在
        未进对比时安全调用。"""
        was_on = self._cmp_on
        self._cmp_on = False
        self._cmp_best = None
        self._cmp_queue = []
        self._cmp_hist = []
        self._cmp_req = set()
        self._cmp_idx = 0
        self._cmp_seen = 0
        if not was_on:
            return
        self._cmp_gen += 1          # 在途原图任务回来即丢弃
        self.gv.stack.setCurrentIndex(0)
        # 清掉对比视图的残留画面与标签(不显示上一组照片)
        self.gv.cmp_prog.setText("")
        self.gv.info_l.setText("")
        self.gv.info_l.setToolTip("")
        self.gv.info_r.setText("")
        self.gv.info_r.setToolTip("")
        for view in (self.gv.view_l, self.gv.view_r):
            view._item.setPixmap(QPixmap())
            view._scene.setSceneRect(QRectF(0, 0, 0, 0))
            view.set_placeholder(None)
        self._sync_tiles()

    def _cmp_challenger(self):
        if 0 <= self._cmp_idx < len(self._cmp_queue):
            return self._cmp_queue[self._cmp_idx]
        return None

    def _cmp_valid(self) -> bool:
        """R2b: 对比状态仍属于当前组(残留态防御)——当前有组、对比进行中、
        冠军还在当前组里。挑战者是否有效由各动作单独判: 队列看完时挑战者
        为 None 是正常态(2026-12-19 验收: 静默留在对比, 不当无效踢出)。"""
        g = self._cur_group()
        if g is None or not self._cmp_on:
            return False
        return self._cmp_best is not None and self._cmp_best in g["ids"]

    def _cmp_load(self):
        if not self._cmp_valid():
            self._cmp_exit()
            return
        g = self._cur_group()
        for role, pid in (("best", self._cmp_best),
                          ("chall", self._cmp_challenger())):
            view = self.gv.view_l if role == "best" else self.gv.view_r
            if pid is None:
                view.set_placeholder(t("没有更多挑战者",
                                       "No challenger left"))
                continue
            img = self._full_cache.get(pid)
            if img is not None:
                self._cmp_apply(role, pid, img)
            else:
                view.set_placeholder(t("载入中…", "Loading…"))
                if pid not in self._cmp_req:
                    self._cmp_req.add(pid)
                    QThreadPool.globalInstance().start(_FullJob(
                        g["rows"][pid]["path"], pid, self._cmp_gen,
                        self._full_sig, self._stop))
        self._cmp_labels()

    def _full_ready(self, pid: int, gen: int, img):
        if gen != self._cmp_gen or not self._cmp_on:
            return
        if img is None or img.isNull():
            if pid in (self._cmp_best, self._cmp_challenger()):
                view = self.gv.view_l if pid == self._cmp_best \
                    else self.gv.view_r
                view.set_placeholder(t("原图不可读", "Original not readable"))
            return
        if len(self._full_cache) > 24:
            first = next(iter(self._full_cache))
            self._full_cache.pop(first, None)
        self._full_cache[pid] = img
        if pid == self._cmp_best:
            self._cmp_apply("best", pid, img)
        elif pid == self._cmp_challenger():
            self._cmp_apply("chall", pid, img)

    def _cmp_apply(self, role: str, pid: int, img):
        if role == "best":
            view = self.gv.view_l
            mirror = None
            if not self.gv.view_r._item.pixmap().isNull():
                mirror = self.gv.view_r
        else:
            view = self.gv.view_r
            mirror = None
            if not self.gv.view_l._item.pixmap().isNull():
                mirror = self.gv.view_l
        self._set_view_pm(view, QPixmap.fromImage(img), mirror)
        self._cmp_info_label(role, pid)
        self._cmp_labels()

    def _set_view_pm(self, view: SyncView, pm: QPixmap, mirror):
        view._item.setPixmap(pm)
        view._scene.setSceneRect(QRectF(pm.rect()))
        view.set_placeholder(None)
        if mirror is not None and self._sync_zoom and mirror._user_zoomed:
            self._apply_view_fr(view, mirror)   # 跟随另一边视角
            view._need_fit = False
        else:
            view._need_fit = True
            view._user_zoomed = False
            view._fit_if_ready()

    def _apply_view_fr(self, dst: SyncView, src: SyncView):
        """把 src 的视角(缩放系数+可见区相对位置)套到 dst。"""
        sw, sh = src.scene().width(), src.scene().height()
        dw, dh = dst.scene().width(), dst.scene().height()
        if sw <= 1 or sh <= 1 or dw <= 1 or dh <= 1:
            return
        vis = src.mapToScene(src.viewport().rect()).boundingRect()
        if vis.width() <= 0 or vis.height() <= 0:
            return
        fx = vis.center().x() / sw
        fy = vis.center().y() / sh
        s = src.transform().m11()
        dst.resetTransform()
        dst.scale(s, s)
        dst.centerOn(fx * dw, fy * dh)
        dst._user_zoomed = True

    def _cmp_sync(self, src: SyncView):
        """一边缩放/拖动 → 另一边做同样的缩放、停在同一相对位置。"""
        if not self._sync_zoom or self._in_sync or not self._cmp_on:
            return
        dst = self.gv.view_r if src is self.gv.view_l else self.gv.view_l
        if src._item.pixmap().isNull() or dst._item.pixmap().isNull():
            return
        if not (src._user_zoomed or dst._user_zoomed):
            return                    # 两边都在自动适配态, 各自 fit 即可
        self._in_sync = True
        try:
            self._apply_view_fr(dst, src)
        finally:
            self._in_sync = False

    def _cmp_info_label(self, role: str, pid: int):
        g = self._cur_group()
        if g is None or pid not in g["rows"]:
            return
        r = g["rows"][pid]
        pos = g["ids"].index(pid) + 1
        parts = [f"#{pos}"]
        if r["taken_at"] and len(r["taken_at"]) >= 19:
            parts.append(r["taken_at"][11:19])
        if int(r["rating"] or 0):
            parts.append("★" * int(r["rating"]))
        if r["aesthetic"] is not None:
            parts.append(t(f"美学 {float(r['aesthetic']):.0f}",
                           f"AI {float(r['aesthetic']):.0f}"))
        parts.append(Path(r["path"]).name)
        prefix = t("当前最优 ", "Best ") if role == "best" \
            else t("挑战者 ", "Challenger ")
        lbl = self.gv.info_l if role == "best" else self.gv.info_r
        lbl.setText(prefix + " · ".join(parts))
        lbl.setToolTip(r["path"])

    def _cmp_labels(self):
        g = self._cur_group()
        if g is None or not self._cmp_on:
            return
        remaining = max(0, len(self._cmp_queue) - self._cmp_idx)
        total = self._cmp_seen + remaining
        bpos = g["ids"].index(self._cmp_best) + 1 \
            if self._cmp_best in g["ids"] else 0
        self.gv.cmp_prog.setText(t(
            f"对比进度 {self._cmp_seen} / {total} · 当前最优：第 {bpos} 张",
            f"Compare {self._cmp_seen} / {total} · best #{bpos}"))

    def _cmp_push_hist(self, undrop=None):
        self._cmp_hist.append({"best": self._cmp_best,
                               "queue": list(self._cmp_queue),
                               "idx": self._cmp_idx, "seen": self._cmp_seen,
                               "undrop": undrop})

    def _cmp_better(self):
        if not self._cmp_valid():
            self._cmp_exit()
            return
        ch = self._cmp_challenger()
        if ch is None:
            return                # 队列看完: 静默留在对比(旧行为)
        if ch not in self._cur_group()["ids"]:
            self._cmp_exit()      # 残留态防御
            return
        self._cmp_push_hist()
        old = self._cmp_best
        self._cmp_best = ch
        self._cmp_queue[self._cmp_idx] = old   # 原最优回到待看序列(原位)
        self._cmp_idx += 1
        self._cmp_seen += 1
        self._cmp_load()

    def _cmp_reject(self):
        if not self._cmp_valid():
            self._cmp_exit()
            return
        ch = self._cmp_challenger()
        if ch is None:
            return                # 队列看完: 静默留在对比(旧行为)
        if ch not in self._cur_group()["ids"]:
            self._cmp_exit()      # 残留态防御
            return
        self._cmp_push_hist(undrop=ch)
        if not self._mark_drop(ch):
            self._cmp_hist.pop()      # 用户取消/复核中止: 不前进也不留历史
            return
        self._cmp_queue.pop(self._cmp_idx)
        self._cmp_seen += 1
        self._cmp_load()

    def _cmp_skip(self):
        if not self._cmp_valid():
            self._cmp_exit()
            return
        ch = self._cmp_challenger()
        if ch is None:
            return                # 队列看完: 静默留在对比(旧行为)
        if ch not in self._cur_group()["ids"]:
            self._cmp_exit()      # 残留态防御
            return
        self._cmp_push_hist()
        self._cmp_queue.append(self._cmp_queue.pop(self._cmp_idx))
        self._cmp_seen += 1
        self._cmp_load()

    def _cmp_back(self):
        if not self._cmp_valid():
            self._cmp_exit()
            return
        if not self._cmp_hist:
            return
        st = self._cmp_hist.pop()
        if st["undrop"] is not None:
            self._restore_pid(st["undrop"])
        self._cmp_best = st["best"]
        self._cmp_queue = st["queue"]
        self._cmp_idx = st["idx"]
        self._cmp_seen = st["seen"]
        self._cmp_load()

    def _cmp_finish(self):
        """回车结束: 冠军=本组建议保留(戴皇冠), 未标记的全写 keep, 下一组。
        R2b: 冠军必须属于当前组, 防把冠军记到别的组(P1 残留态)。"""
        if not self._cmp_valid():
            self._cmp_exit()
            return
        g = self._cur_group()
        self._user_keep[g["key"]] = self._cmp_best
        self._cmp_exit()
        self._commit_group()
        self.set_status(t("按 D 只留最优，其余标「拒绝」",
                          "Press D to reject everything but the best"))

    # ---------- 收尾 ----------
    def done(self, r):
        """记忆窗口(prefs 键 dup_dialog) + 有改动时发 library_changed
        (S1: 本对话框可能从侧栏直接打开, 不依赖时间线的刷新)。"""
        try:
            g = self.normalGeometry() if self.isMaximized() else self.geometry()
            w, h = g.width(), g.height()
            if w < 940 or h < 600:
                w, h = self._normal_w, self._normal_h
            if w < 940 or h < 600:
                w, h = self.width(), self.height()
            prefs.remember(self.lib, "dup_dialog",
                           {"w": int(w), "h": int(h),
                            "max": bool(self.isMaximized()),
                            "collapsed": bool(self._collapsed),
                            "sync": bool(self._sync_zoom)})
        except Exception:
            pass                # 设置表异常不拦关闭
        self._closing = True
        self._scan_seq += 1
        sig = getattr(self, "_lib_changed_sig", None)
        if sig is not None:
            try:
                sig.disconnect(self._on_library_changed)
            except Exception:
                pass
            self._lib_changed_sig = None
        workers = list(getattr(self, "_workers", set()))
        for w in workers:
            try:
                w.stop()
            except Exception:
                pass
        for w in workers:
            try:
                w.wait(10000)
            except Exception:
                pass
            _live_discard(w)
        try:
            self._workers.clear()
        except Exception:
            pass
        self._scan_worker = None
        self._stop["stop"] = True
        if self._ever_dirty:
            self._emit_library_changed()
        super().done(r)

def open_dup_dialog(lib, win, *, owner=None, on_closed=None,
                    date_from=None, date_to=None, range_source=None):
    """打开/复用非模态查重取舍窗口（单实例；重复打开置顶现有窗口）。

    P1-9: 传入 date_from/date_to 时按该日期范围扫描（新窗口直接作为构造
    参数；已有窗口调 set_date_range 更新并重扫）；range_source="timeline"
    时窗口内标明「当前范围」。不传范围(侧栏直接打开)则保持窗口现有范围。"""
    from .window_registry import get_window_registry
    from PySide6.QtWidgets import QWidget
    reg = get_window_registry()
    cls = globals()["DupDialog"]
    want_from = str(date_from or "").strip()[:10] or None
    want_to = str(date_to or "").strip()[:10] or None
    if want_from and want_to and want_from > want_to:
        want_from, want_to = want_to, want_from
    update_scope = (range_source is not None or want_from is not None
                    or want_to is not None)
    if reg.has("dupcull"):
        ex = reg.get("dupcull")
        if update_scope and hasattr(ex, "set_date_range"):
            cur = (None, None)
            fn = getattr(ex, "_date_range", None)
            if callable(fn):
                try:
                    cur = tuple(fn())
                except Exception:
                    cur = (None, None)
            src_same = (getattr(ex, "_range_source", "") ==
                        str(range_source or ""))
            if tuple(cur) != (want_from, want_to) or not src_same:
                try:
                    ex.set_date_range(want_from, want_to,
                                      source=(range_source or ""))
                except TypeError:
                    ex.set_date_range(want_from, want_to)
        reg.present(ex)
        return ex
    kw = {}
    if want_from is not None or want_to is not None:
        kw["date_from"], kw["date_to"] = want_from, want_to
    if range_source is not None:
        kw["range_source"] = range_source
    dlg = cls(lib, win, **kw) if kw else cls(lib, win)
    if not isinstance(dlg, QWidget):
        res = dlg.exec()
        if on_closed:
            on_closed(res)
        return dlg
    if on_closed:
        dlg.finished.connect(lambda r=0: on_closed(r))
    return reg.open("dupcull", lambda: dlg, owner=owner or win, category="A")
