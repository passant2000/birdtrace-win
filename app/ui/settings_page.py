# -*- coding: utf-8 -*-
"""设置页: 语言 / 拍摄者名 / 默认地区 / 照片库位置 / 识别参数。"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout,
                               QLabel, QLineEdit, QProgressBar, QProgressDialog,
                               QPlainTextEdit, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from ..core import regions
from .. import theme
from ..i18n import t


def format_auto_rating_backfill_result(res: dict) -> str:
    """把历史建议星补算结果格式化成本次任务的五类统计(展示用, 含未完成批次
    单独计数说明; 不混历史累计)。设置页结果区与完成通知共用同一文案。"""
    res = res if isinstance(res, dict) else {}
    st = res.get("stats") or {}
    processed = int(st.get("processed") or 0)
    ok = int(st.get("metrics_ok") or 0)
    missing = int(st.get("metrics_missing") or 0)
    changed = int(st.get("rating_changed") or 0)
    manual = int(st.get("manual_preserved") or 0)
    status = str(res.get("status") or "")
    if status == "cancelled":
        head = t("补算已取消，已完成的结果已保留，可再次点击从断点继续。",
                 "Backfill cancelled; finished results are kept — click again "
                 "to resume from the last completed photo.")
    elif status == "complete":
        head = t("历史建议星补算完成。", "Suggested-star backfill complete.")
    elif status == "model_unavailable":
        head = t("模型不可用，未能补算指标；请补齐模型后重试。",
                 "Model unavailable; metrics could not be backfilled — "
                 "restore the model and try again.")
    elif status == "failed":
        err = res.get("error") or t("未知错误", "unknown error")
        head = t(f"补算失败：{err}", f"Backfill failed: {err}")
    elif status == "empty":
        head = t("没有需要补算的历史照片。",
                 "No historical photos need backfill.")
    else:
        head = t("补算已结束：仍有照片缺少指标或尚未处理，可再次补算。",
                 "Backfill finished: some photos still lack metrics or are "
                 "unprocessed; you can run it again.")
    lines = [
        head,
        t(f"本次处理数：{processed} 张", f"Processed this run: {processed}"),
        t(f"指标补算成功数：{ok} 张", f"Metrics obtained: {ok}"),
        t(f"缺失/失效指标数：{missing} 张",
          f"Missing/invalid metrics: {missing}"),
        t(f"自动星级变化数：{changed} 张",
          f"Suggested stars changed: {changed}"),
        t(f"人工评分保留数：{manual} 张",
          f"Manual ratings preserved: {manual}"),
    ]
    batch_missing = int(res.get("batch_missing") or 0)
    if batch_missing:
        lines.append(t(
            f"另有 {batch_missing} 张照片没有有效导入批次，无法补算，"
            "已单独统计（未擅自归批）。",
            f"{batch_missing} photo(s) have no valid import batch and were "
            "counted separately (not assigned to any batch)."))
    remaining = res.get("remaining")
    try:
        remaining_n = int(remaining or 0)
    except (TypeError, ValueError):
        remaining_n = 0
    if remaining_n > 0 and status != "empty":
        lines.append(t(f"仍有 {remaining_n} 张待补算。",
                       f"{remaining_n} photo(s) still pending backfill."))
    extra = res.get("extra") or {}
    reused = int(extra.get("metrics_reused") or 0)
    if reused:
        lines.append(t(f"其中复用已有指标：{reused} 张（未重跑模型）。",
                       f"Reused existing metrics: {reused} (no model re-run)."))
    return "\n".join(lines)


# ================================================================ BT-DB-005 (B6)
# 只展示/复核 B1 已产出的数据（恢复报告 JSON、foreign_key_check、恢复
# 标记、_needs_attention*.json）；不重新实现恢复逻辑。

def _diag_root(lib_or_root) -> Path:
    if hasattr(lib_or_root, "root") and not isinstance(
            lib_or_root, (str, os.PathLike)):
        return Path(lib_or_root.root)
    return Path(lib_or_root)


def _w_running(w) -> bool:
    try:
        fn = getattr(w, "isRunning", None)
        return bool(fn()) if callable(fn) else False
    except Exception:
        return False


def load_needs_attention(lib_or_root) -> list[dict]:
    """统一读取 _needs_attention.json（对账/迁移后外键）+ schema 登记 +
    恢复标记，返回带来源的明细列表（不改动任何文件）。"""
    root = _diag_root(lib_or_root)
    out: list[dict] = []
    for fname, source in (("_needs_attention.json", "reconcile"),
                          ("_needs_attention_schema.json", "schema")):
        p = root / fname
        if not p.is_file():
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            out.append({"_source": source, "_file": fname,
                        "kind": "unreadable_list",
                        "message": f"{fname} unreadable: {exc}"})
            continue
        items = data if isinstance(data, list) else [data]
        for it in items:
            if isinstance(it, dict):
                out.append({**it, "_source": source, "_file": fname})
            else:
                out.append({"_source": source, "_file": fname,
                            "kind": "raw", "message": str(it)})
    marker = root / ".db_recovery.json"
    if marker.is_file():
        try:
            m = json.loads(marker.read_text(encoding="utf-8"))
            if isinstance(m, dict):
                out.append({
                    "_source": "recovery_marker",
                    "_file": ".db_recovery.json",
                    "kind": "recovery_marker",
                    "recovery_id": m.get("recovery_id"),
                    "stage": m.get("stage"),
                    "reason": m.get("reason"),
                    "message": m.get("message")
                    or f"stage={m.get('stage')} reason={m.get('reason')}",
                    "updated_at": m.get("updated_at"),
                })
        except Exception as exc:
            out.append({"_source": "recovery_marker",
                        "_file": ".db_recovery.json",
                        "kind": "unreadable_marker",
                        "message": str(exc)})
    return out


def load_recovery_reports(lib_or_root) -> dict:
    """读取 <库>/recovery_reports/*.json（B1 write_recovery_report 产物）。"""
    root = _diag_root(lib_or_root)
    rep_dir = root / "recovery_reports"
    reports: list[dict] = []
    baselines: list[str] = []
    if rep_dir.is_dir():
        files = sorted(rep_dir.glob("*.json"),
                       key=lambda p: p.stat().st_mtime_ns, reverse=True)
        for p in files:
            if p.name.endswith("-baseline.json"):
                baselines.append(p.name)
                continue
            entry = {"file": p.name, "mtime": p.stat().st_mtime}
            try:
                doc = json.loads(p.read_text(encoding="utf-8"))
                entry["doc"] = doc if isinstance(doc, dict) else {"value": doc}
            except Exception as exc:
                entry["error"] = str(exc)
            reports.append(entry)
    return {"reports": reports, "baselines": sorted(baselines),
            "dir": str(rep_dir)}


def grade_integrity_rows(rows) -> dict:
    """把 PRAGMA integrity_check 的原始行分级（ok / warning / error）。"""
    vals = []
    for r in rows or []:
        if isinstance(r, (tuple, list)):
            vals.append(str(r[0]) if r else "")
        else:
            vals.append(str(r))
    vals = [v for v in vals if v.strip()]
    if vals == ["ok"]:
        return {"level": "ok", "rows": [], "ok": True,
                "summary": t("完整性检查通过", "Integrity check passed")}
    if not vals:
        return {"level": "error", "rows": ["integrity_check returned no rows"],
                "ok": False,
                "summary": t("完整性检查未返回结果", "Integrity check returned no result")}
    text = "\n".join(vals).lower()
    index_only = ("missing from index" in text
                  or "wrong # of entries in index" in text
                  or "non-unique entry in index" in text) \
        and "corrupt" not in text and "malformed" not in text \
        and "page" not in text
    level = "warning" if index_only else "error"
    summary = (
        t("警告：索引与表数据不一致（建议先备份后重建索引/按恢复指引处理）",
          "Warning: index/table mismatch (back up first, then rebuild index "
          "or follow recovery guidance)")
        if level == "warning" else
        t("严重：数据库完整性检查发现损坏（请先备份并保留现场）",
          "Critical: database integrity check found corruption (back up and "
          "preserve the scene first)"))
    return {"level": level, "rows": vals, "ok": False, "summary": summary}


def non_ntfs_guidance(lib_or_root) -> str:
    """B1 supports_auto_recovery → 非 NTFS 时的人工处理指引文案。"""
    root = _diag_root(lib_or_root)
    try:
        from ..core import db_safety as S
        if S.supports_auto_recovery(root):
            return ""
        info = S.volume_info(root)
        fs = info.get("filesystem") or t("未知", "unknown")
    except Exception:
        fs = t("未知", "unknown")
    return t(
        f"当前图库位于非 NTFS 文件系统（检测到：{fs}）。B1 自动恢复仅对 NTFS "
        "放行：若启动时发现数据库损坏，程序不会自动改写数据库；请按提示"
        "退出并保留现场文件，用 backups/ 中可用备份在副本上人工恢复，"
        "或联系维护者处理。",
        f"The library volume is not NTFS (detected: {fs}). Automatic "
        "recovery is only allowed on NTFS: if database corruption is found "
        "at startup, the program will not rewrite the database automatically. "
        "Exit as prompted, keep the scene intact, and restore manually from "
        "a usable copy in backups/ on a copy, or contact the maintainer.")


def run_full_integrity_check(lib_or_root, db_path=None) -> dict:
    """手动完整 PRAGMA integrity_check + 当前 foreign_key_check（只读）。"""
    root = _diag_root(lib_or_root)
    db = Path(db_path) if db_path else (root / "catalog.db")
    started = time.time()
    out = {
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "db_path": str(db),
        "duration_s": 0.0,
        "level": "error",
        "ok": False,
        "summary": "",
        "rows": [],
        "fk": {"ok": False, "rows": [], "summary": {}, "error": ""},
    }
    if not db.is_file():
        out["summary"] = t("数据库文件不存在", "Database file not found")
        out["rows"] = [f"catalog.db not found: {db}"]
        return out
    uri_path = str(db).replace("\\", "/")
    rows: list = []
    err = ""
    try:
        con = sqlite3.connect(f"file:{uri_path}?mode=ro", uri=True,
                              timeout=10.0)
        try:
            rows = con.execute("PRAGMA integrity_check").fetchall()
        finally:
            con.close()
    except Exception as exc:  # noqa: BLE001
        err = str(exc)
    if err:
        g = {"level": "error", "rows": [err], "ok": False,
             "summary": t("完整性检查未能执行：", "Integrity check could not "
                          "run: ") + err}
    else:
        g = grade_integrity_rows(rows)
    out.update(level=g["level"], ok=g["ok"], summary=g["summary"],
               rows=g["rows"])
    try:
        from ..core import db_safety as S
        fk_rows = S.fk_rows(db)
        fk_sum = S.fk_summary(fk_rows)
        out["fk"] = {"ok": True, "rows": fk_rows, "summary": fk_sum,
                     "error": ""}
    except Exception as exc:  # noqa: BLE001
        out["fk"] = {"ok": False, "rows": [], "summary": {},
                     "error": str(exc)}
    out["needs_attention"] = load_needs_attention(root)
    out["reports"] = load_recovery_reports(root)
    out["non_ntfs_guidance"] = non_ntfs_guidance(root)
    out["duration_s"] = round(time.time() - started, 3)
    return out


def build_diagnostics_report(lib_or_root, lib=None) -> dict:
    """汇总完整性/外键/恢复报告/需人工处理项为可导出 JSON 文档。"""
    root = _diag_root(lib_or_root if lib is None else lib)
    integrity = run_full_integrity_check(lib or root)
    try:
        from ..core import db_safety as S
        vinfo = S.volume_info(root)
        auto_rec = bool(S.supports_auto_recovery(root))
    except Exception as exc:  # noqa: BLE001
        vinfo = {"error": str(exc)}
        auto_rec = False
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "library_root": str(root),
        "db_path": str(root / "catalog.db"),
        "filesystem": vinfo,
        "auto_recovery_supported": auto_rec,
        "non_ntfs_guidance": non_ntfs_guidance(root),
        "integrity_check": {
            "checked_at": integrity.get("checked_at"),
            "level": integrity.get("level"),
            "ok": integrity.get("ok"),
            "summary": integrity.get("summary"),
            "rows": integrity.get("rows") or [],
            "duration_s": integrity.get("duration_s"),
        },
        "foreign_key_check": integrity.get("fk") or {},
        "recovery_reports": integrity.get("reports") or {},
        "needs_attention": integrity.get("needs_attention") or [],
        "note": "Display/export of B1 recovery report JSON, "
                "foreign_key_check results and _needs_attention entries; "
                "no recovery logic is recomputed here.",
    }


def export_diagnostics_report(lib_or_root, dest, lib=None) -> Path:
    """导出诊断报告到指定 JSON 路径（UTF-8，原子落盘）。"""
    doc = build_diagnostics_report(lib_or_root, lib=lib)
    dst = Path(dest)
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=str(dst.parent), prefix=".bt_diag-",
                                suffix=".tmp")
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(json.dumps(doc, ensure_ascii=False, indent=1)
                    .encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, dst)
        tmp = None
    except BaseException:
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass
        raise
    return dst


def format_db_diagnostics_text(lib_or_root, lib=None) -> str:
    """诊断明细界面文本（纯函数，便于测试）。"""
    doc = build_diagnostics_report(lib_or_root, lib=lib)
    lines: list[str] = []
    lines.append(t("数据库诊断报告（只展示 B1 产物，不重算恢复逻辑）",
                   "Database diagnostics (shows B1 outputs only; no recovery "
                   "logic recomputed)"))
    lines.append(f"{t('生成时间', 'Generated')}: {doc['generated_at']}")
    lines.append(f"{t('图库', 'Library')}: {doc['library_root']}")
    fs = doc.get("filesystem") or {}
    lines.append(f"{t('文件系统', 'Filesystem')}: "
                 f"{fs.get('filesystem') or t('未知', 'unknown')} | "
                 f"{t('自动恢复放行', 'auto recovery allowed')}: "
                 f"{doc['auto_recovery_supported']}")
    if doc.get("non_ntfs_guidance"):
        lines.append(doc["non_ntfs_guidance"])
    ic = doc["integrity_check"]
    lines.append("")
    lines.append(f"== {t('完整性检查', 'Integrity check')} "
                 f"[{ic.get('level')}] ==")
    lines.append(str(ic.get("summary") or ""))
    for r in ic.get("rows") or []:
        for ln in str(r).splitlines():
            lines.append("  " + ln)
    fk = doc.get("foreign_key_check") or {}
    lines.append("")
    lines.append(f"== {t('外键检查', 'Foreign key check')} ==")
    if fk.get("ok"):
        summ = fk.get("summary") or {}
        lines.append(t(f"共 {summ.get('total', 0)} 条孤立外键记录（只报告不删除）",
                       f"{summ.get('total', 0)} orphan foreign-key row(s) "
                       "(reported only, never deleted)"))
        for k, v in (summ.get("by_table_parent") or {}).items():
            lines.append(f"  {k}: {v}")
        for row in (fk.get("rows") or [])[:200]:
            lines.append(f"  {row}")
        if len(fk.get("rows") or []) > 200:
            lines.append(f"  ... (+{len(fk['rows']) - 200})")
    else:
        lines.append(t("外键检查未完成：", "Foreign key check failed: ")
                     + str(fk.get("error") or ""))
    rp = doc.get("recovery_reports") or {}
    lines.append("")
    lines.append(f"== {t('恢复报告', 'Recovery reports')} "
                 f"({len(rp.get('reports') or [])}) ==")
    for ent in rp.get("reports") or []:
        d = ent.get("doc") or {}
        lines.append(f"- {ent.get('file')}: result={d.get('result')} "
                     f"finished={d.get('finished_at')} "
                     f"recovery_id={d.get('recovery_id')}")
        if d.get("error") or ent.get("error"):
            lines.append(f"    error={d.get('error') or ent.get('error')}")
            continue
        lines.append(f"    backup={d.get('backup', {}).get('path')}")
        lines.append(f"    quick_check={d.get('quick_check')} "
                     f"fk_baseline_total="
                     f"{(d.get('fk_baseline') or {}).get('total')} "
                     f"fk_after_total="
                     f"{(d.get('fk_after') or {}).get('total')} "
                     f"added={len(d.get('added') or [])} "
                     f"missing={len(d.get('missing') or [])}")
    if rp.get("baselines"):
        lines.append(f"  baselines: {len(rp['baselines'])} file(s)")
    na = doc.get("needs_attention") or []
    lines.append("")
    lines.append(f"== {t('需人工处理项', 'Needs attention')} ({len(na)}) ==")
    for it in na[:200]:
        src = it.get("_source") or "?"
        msg = (it.get("message") or it.get("reason") or it.get("kind") or "")
        extra = ""
        if it.get("table"):
            extra = f" table={it.get('table')}"
        lines.append(f"- [{src}]{extra} {msg}")
        if it.get("detail"):
            lines.append(f"    detail={it.get('detail')}")
    if len(na) > 200:
        lines.append(f"  ... (+{len(na) - 200})")
    return "\n".join(lines)


class _IntegrityWorker(QThread):
    finished_check = Signal(object)

    def __init__(self, root, parent=None):
        super().__init__(parent)
        self.root = root

    def run(self):
        try:
            self.finished_check.emit(run_full_integrity_check(self.root))
        except Exception as exc:  # noqa: BLE001
            self.finished_check.emit({
                "ok": False, "level": "error",
                "summary": t("完整性检查失败：", "Integrity check failed: ")
                + str(exc),
                "rows": [str(exc)], "fk": {"ok": False, "rows": [],
                                           "summary": {}, "error": str(exc)},
                "needs_attention": [], "reports": {"reports": [],
                                                   "baselines": []},
                "non_ntfs_guidance": "",
            })


class DbDiagnosticsDialog(QDialog):
    """BT-DB-005: 恢复报告/外键异常/_needs_attention 明细界面 + 导出。"""

    def __init__(self, lib, parent=None):
        super().__init__(parent)
        self.lib = lib
        self.setWindowTitle(t("数据库诊断与恢复报告",
                              "Database diagnostics & recovery reports"))
        self.resize(920, 660)
        lay = QVBoxLayout(self)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setPlainText(format_db_diagnostics_text(lib, lib=lib))
        lay.addWidget(self.text, 1)
        row = QHBoxLayout()
        self.export_btn = QPushButton(t("导出诊断报告…", "Export diagnostics…"))
        self.export_btn.setCursor(Qt.PointingHandCursor)
        self.export_btn.clicked.connect(self._export)
        close_btn = QPushButton(t("关闭", "Close"))
        close_btn.clicked.connect(self.accept)
        row.addWidget(self.export_btn)
        row.addStretch(1)
        row.addWidget(close_btn)
        lay.addLayout(row)

    def _export(self):
        from PySide6.QtWidgets import QMessageBox
        default = Path(self.lib.root) / (
            f"birdtrace_diagnostics_{time.strftime('%Y%m%d-%H%M%S')}.json")
        path, _ = QFileDialog.getSaveFileName(
            self, t("导出诊断报告", "Export diagnostics"), str(default),
            "JSON (*.json)")
        if not path:
            return
        try:
            out = export_diagnostics_report(self.lib, path, lib=self.lib)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, t("导出失败", "Export failed"),
                                str(exc))
            return
        QMessageBox.information(
            self, t("已导出", "Exported"),
            t(f"诊断报告已导出到：\n{out}", f"Diagnostics exported to:\n{out}"))


class _DataPackWorker(QThread):
    """数据包后台任务(WP-G3): 检查/下载+暂存都在子线程, 网络不冻结界面,
    结果经信号回 GUI 线程。kind ∈ check/download/error, payload 为清单/
    暂存结果dict/中文错误串。"""
    progress = Signal(int, int)
    finished_work = Signal(str, object)

    def __init__(self, lib, assets_data, parent=None):
        super().__init__(parent)
        self.lib = lib
        self.assets_data = assets_data
        self.mode = "check"       # check=只拉清单 / download=下载+暂存
        self.remote = None        # download 模式: 检查时拉到的远端清单
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def _base_url(self):
        from ..core import data_pack
        return (self.lib.get_setting("data_update_url", "").strip()
                or data_pack.DEFAULT_DATA_URL)

    def run(self):
        from ..core import data_pack
        try:
            if self.mode == "check":
                self.finished_work.emit(
                    "check", data_pack.fetch_remote_manifest(self._base_url()))
                return
            remote = self.remote or {}
            url = remote.get("url") or ""
            if not url:
                raise data_pack.DataPackError("format", t(
                    "更新清单里没有下载地址，请稍后再试",
                    "The update manifest has no download address. "
                    "Try again later"))
            ver = remote.get("data_version") or "unknown"
            dest = self.lib.root / "data_update" / f"birdtrace-data-{ver}.zip"
            data_pack.download_pack(
                url, dest,
                progress_cb=lambda c, tt: self.progress.emit(c, tt),
                cancel_cb=lambda: self._cancel,
                sha256=remote.get("sha256") or "",
                size=int(remote.get("size") or -1))
            res = data_pack.stage_pack(dest, self.lib.root / "data_update",
                                       remote)
            self.finished_work.emit("download", res)
        except data_pack.DataPackError as e:
            self.finished_work.emit("error", str(e))
        except Exception as e:   # 兜底: 不弹堆栈, 一句人话
            self.finished_work.emit("error", f"{t('更新失败', 'Update failed')}：{e}")
        finally:
            try:
                self.lib.close_thread_conn()
            except Exception:
                pass


class SettingsPage(QWidget):
    def __init__(self, lib, win):
        super().__init__()
        self.lib = lib
        self.win = win
        self._integrity_worker = None
        self._last_integrity = None
        self._diag_dialog = None
        self._build_ui()
        ctl = getattr(win, "_ctl", None) if win is not None else None
        if ctl is not None:
            try:
                if hasattr(ctl, "auto_rating_backfill_progress"):
                    ctl.auto_rating_backfill_progress.connect(
                        self._on_backfill_progress)
                if hasattr(ctl, "auto_rating_backfill_finished"):
                    ctl.auto_rating_backfill_finished.connect(
                        self._on_backfill_finished)
            except Exception:
                pass

    def _build_ui(self):
        # 整页可滚动: 卡片多时不再撑大窗口最小高度
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        page_scroll = QScrollArea()
        page_scroll.setWidgetResizable(True)
        page_scroll.setFrameShape(QScrollArea.NoFrame)
        content = QWidget()
        outer.addWidget(page_scroll)
        page_scroll.setWidget(content)

        lay = QVBoxLayout(content)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)

        from ..theme.widgets import PageHeader
        lay.addWidget(PageHeader(t("设置", "Settings")))

        from ..theme.widgets import (ElideLabel, FlowLayout, SegmentedControl,
                                     make_card, make_form_row)

        # ---- 外观 ----
        card_ap, form_ap = make_card(t("外观", "Appearance"))
        lang_row = QHBoxLayout()
        lang_lab = QLabel(t("语言 Language", "Language 语言"))
        lang_lab.setObjectName("RowLabel")
        # 分段控件用紧凑模式(2026-11-30审视: 拉满整行时"中文/English"两个词
        # 相隔四百多像素); 输入框限最大宽(900px 宽的框里只有两三个字)
        self.lang_seg = SegmentedControl(["中文", "English"],  # i18n:ok
                                         stretch=False)
        self.lang_seg.setCurrent(1 if self.lib.get_setting("lang", "zh") == "en" else 0)
        self.lang_seg.changed.connect(self._save_lang)
        lang_row.addWidget(lang_lab)
        lang_row.addWidget(self.lang_seg)
        lang_row.addStretch(1)
        form_ap.addLayout(lang_row)

        ap_row = QHBoxLayout()
        ap_lab = QLabel(t("主题", "Theme"))
        ap_lab.setObjectName("RowLabel")
        self.theme_seg = SegmentedControl(
            [t("跟随系统", "System"), t("浅色", "Light"), t("深色", "Dark")],
            stretch=False)
        saved_theme = self.lib.get_setting("theme", "system")
        self.theme_seg.setCurrent({"system": 0, "light": 1, "dark": 2}.get(saved_theme, 0))
        self.theme_seg.changed.connect(self._save_theme)
        ap_row.addWidget(ap_lab)
        ap_row.addWidget(self.theme_seg)
        ap_row.addStretch(1)
        form_ap.addLayout(ap_row)
        ap_hint = QLabel(t("切换语言或主题立即生效（窗口自动重建）。",
                           "Language and theme take effect immediately "
                           "(the window is rebuilt)."))
        ap_hint.setObjectName("Hint")
        ap_hint.setWordWrap(True)
        form_ap.addWidget(ap_hint)
        lay.addWidget(card_ap)

        # 个人卡已并入版权卡(实测反馈4: 拍摄者名字与"创作者"重复)——
        # 分享卡署名单源=版权默认.创作者; 旧键一次性迁移后弃用
        _po = self.lib.get_setting("photographer_name", "")
        if _po.strip():
            _d = self.lib.copyright_defaults_get()
            if not _d.get("creator", "").strip():
                self.lib.copyright_defaults_set(creator=_po.strip())
            self.lib.set_setting("photographer_name", "")

        # 版权信息(1.0冲刺⑰): 库级默认五字段, 三处消费单源
        # (分享卡署名/静态站展示/XMP写回)。原图绝不动(写回走⑪显式开关)
        card_cp, form_cp = make_card(t("版权信息（默认）", "Copyright (defaults)"))
        self.cp_edits: dict[str, QLineEdit] = {}
        defaults = self.lib.copyright_defaults_get()
        cp_labels = [
            ("creator", t("创作者", "Creator"),
             t("如：张三（分享卡署名默认从这里取）", "e.g. Zhang San")),
            ("copyright_owner", t("版权所有者", "Owner"), ""),
            ("copyright_notice", t("版权声明", "Notice"), ""),
            ("credit_line", t("署名行", "Credit line"), ""),
            ("rights_usage_terms", t("使用条款", "Usage terms"), ""),
        ]
        for key, lab_t, ph in cp_labels:
            l2 = QLabel(lab_t)
            l2.setObjectName("RowLabel")
            l2.setFixedWidth(150)        # 标签列定宽: 各行输入框左缘对齐
            e2 = QLineEdit(defaults.get(key, ""))
            e2.setPlaceholderText(ph or t("可省", "optional"))
            e2.editingFinished.connect(self._save_copyright)
            self.cp_edits[key] = e2
            # V01/K6: 字段 min 260 / max 560 Expanding(不再定宽 520)
            form_cp.addLayout(make_form_row(l2, e2))
        cp_hint = QLabel(t(
            "库级默认，全部照片共用；只存鸟迹库与 sidecar，不改原图 EXIF。",
            "Library-level defaults shared by all photos; stored in the "
            "BirdTrace DB and sidecar only, original EXIF never touched."))
        cp_hint.setWordWrap(True)
        cp_hint.setObjectName("Hint")
        form_cp.addWidget(cp_hint)
        # ⑪XMP写回(可选, 默认关): 人工确认后把鸟种关键词/日期/版权写进
        # JPEG 的 XMP(供支持 XMP 的第三方软件读取); 首次启用弹"先在副本上验证"提示
        xrow = QHBoxLayout()
        xl = QLabel(t("XMP 鸟种写回（实验）", "XMP species write-back (experimental)"))
        xl.setObjectName("RowLabel")
        xl.setToolTip(t(
            "开启后人工确认鸟种时, 把鸟种关键词/拍摄日期/版权声明写入该照片 "
            "JPEG 的 XMP 段(供支持 XMP 的第三方软件读取)。只写 JPEG; 原子写, 失败不动原文件。",
            "When on, confirming a species writes keywords/date/copyright "
            "into the JPEG's XMP segment for third-party XMP-aware software. "
            "JPEG only; atomic write that never touches the original on failure."))
        from ..theme.widgets import ToggleSwitch as _TS
        self.xmp_toggle = _TS(self.lib.get_setting("xmp_writeback", "0") == "1")
        xrow.setSpacing(12)
        xrow.addWidget(xl)
        xrow.addWidget(self.xmp_toggle)
        xrow.addStretch(1)
        form_cp.addLayout(xrow)
        self.xmp_toggle.toggled.connect(self._toggle_xmp)
        # WP-R星级写回(可选, 默认关, 2026-12-13): 鸟迹里打的星级写进
        # JPEG XMP 的 xmp:Rating(支持 XMP 的第三方软件/资源管理器可见), 与「从文件
        # 读星级」互为逆操作; 首次启用弹确认框(会改照片文件)
        rrow = QHBoxLayout()
        rl = QLabel(t("星级写回（把鸟迹里的星级写进照片）", "Rating write-back"))
        rl.setObjectName("RowLabel")
        rl.setToolTip(t(
            "开启后，在鸟迹里给照片打星/清星会把星级写进该照片 JPEG 的 "
            "XMP（xmp:Rating，供支持 XMP 的第三方软件 / 资源管理器读取）；清掉星级会"
            "把文件里的星级一并移除。只写 JPEG；原子写，失败不动原文件。",
            "When on, ratings you set in BirdTrace are written into the "
            "JPEG's XMP (xmp:Rating) for XMP-aware third-party software / "
            "Windows Explorer; clearing stars removes the rating from the "
            "file. JPEG only; atomic write that never touches the original "
            "on failure."))
        self.rating_wb_toggle = _TS(
            self.lib.get_setting("rating_writeback", "0") == "1")
        rrow.setSpacing(12)
        rrow.addWidget(rl)
        rrow.addWidget(self.rating_wb_toggle)
        rrow.addStretch(1)
        form_cp.addLayout(rrow)
        self.rating_wb_toggle.toggled.connect(self._toggle_rating_wb)
        lay.addWidget(card_cp)

        card2, form2 = make_card(t("识别", "Recognition"))
        row2 = QHBoxLayout()
        lab2 = QLabel(t("默认拍摄地区", "Default region"))
        lab2.setObjectName("RowLabel")
        self.region_combo = QComboBox()
        self.sub_combo = QComboBox()
        # V01 英文窄窗口: 下拉最小宽不再由最长国名决定(弹出列表仍显示全名)
        for cb in (self.region_combo, self.sub_combo):
            cb.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(8)
        tree = regions.build_tree()
        self.region_combo.addItem(tree["global_name"], "GLOBAL")
        for c in tree["countries"]:
            self.region_combo.addItem(c["name"], c["id"])
        self.region_combo.currentIndexChanged.connect(self._country_changed)
        self.sub_combo.currentIndexChanged.connect(self._save_region)
        row2.addWidget(lab2)
        row2.addWidget(self.region_combo)
        row2.addWidget(self.sub_combo)
        row2.addStretch(1)
        form2.addLayout(row2)
        reg_hint2 = QLabel(
            t("选到省份识别更准；导入页可临时换地区。新导入的照片生效。",
              "Selecting a province improves accuracy; the Import page can "
              "override per batch. Applies to newly imported photos."))
        reg_hint2.setObjectName("Hint")
        reg_hint2.setWordWrap(True)
        form2.addWidget(reg_hint2)
        # 恢复保存值(可能是国家或省, 如 CN / CN-11→实际为CN-BJ式代码)
        saved = self.lib.get_setting("default_region", "GLOBAL")
        country_id = saved.split("-")[0] if "-" in saved and saved != "GLOBAL" else saved
        self.region_combo.setCurrentIndex(max(0, self.region_combo.findData(country_id)))
        self._country_changed()
        if "-" in saved and saved != "GLOBAL":
            i = self.sub_combo.findData(saved)
            if i > 0:
                self.sub_combo.setCurrentIndex(i)

        row3 = FlowLayout(spacing=8, compact_hint=True)
        lab3 = QLabel(t("检测灵敏度", "Detection sensitivity"))
        lab3.setObjectName("RowLabel")
        lab3.setFixedHeight(36)          # 与分段控件同高, 同行时垂直居中
        lab3.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        self.sens_seg = SegmentedControl(
            [t("低（少误检）", "Low (fewer false hits)"),
             t("中", "Medium"), t("高（多检出）", "High (more detections)")],
            stretch=False)
        conf = self.lib.get_setting("detect_conf", "0.25")
        self.sens_seg.setCurrent({"0.35": 0, "0.25": 1, "0.15": 2}.get(conf, 1))
        self.sens_seg.changed.connect(self._save_sens)
        row3.addWidget(lab3)
        row3.addWidget(self.sens_seg)
        form2.addLayout(row3)
        hint = QLabel(
            t("灵敏度影响检测器的鸟框召回，新导入的照片生效。",
              "Sensitivity controls how many bird boxes the detector recalls. "
              "Applies to newly imported photos."))
        hint.setObjectName("Hint")
        form2.addWidget(hint)
        # 识别引擎说明(2026-10-31定版: 彻底移植SuperPicky为唯一引擎, 不设切换;
        # 0.6引擎代码保留在app/ai/pipeline.py, 仅作开发对照不进UI)
        eng_hint = QLabel(
            t("识别引擎：SuperPicky 同款（bbox方形裁剪＋eBird地区名录硬过滤）。"
              "识别不了的照片不写鸟名，进鸟种库「未识别」不计鸟种数。",
              "Engine: identical to SuperPicky (bbox square crop + hard eBird "
              "regional filtering). Photos it cannot identify keep no species "
              "name and appear under \"Unidentified\" in the species library, "
              "not counted as species."))
        eng_hint.setObjectName("Hint")
        eng_hint.setWordWrap(True)
        form2.addWidget(eng_hint)
        lay.addWidget(card2)

        # ---- 自动评星建议(模块一): 历史照片补算入口 + 进度/取消/五类统计 ----
        card_ar, form_ar = make_card(t("自动评星建议", "Suggested stars"))
        ar_row = QHBoxLayout()
        ar_lab = QLabel(t("历史照片补算", "Historical backfill"))
        ar_lab.setObjectName("RowLabel")
        self.bf_count_label = QLabel("")
        self.bf_count_label.setObjectName("RowValue")
        self.bf_count_label.setWordWrap(True)
        self.bf_btn = QPushButton(t("为历史照片补算建议星",
                                    "Backfill suggested stars"))
        self.bf_btn.setCursor(Qt.PointingHandCursor)
        self.bf_btn.clicked.connect(self.prompt_auto_rating_backfill)
        ar_row.addWidget(ar_lab)
        ar_row.addWidget(self.bf_count_label, 1)
        ar_row.addWidget(self.bf_btn)
        form_ar.addLayout(ar_row)
        ar_hint = QLabel(t(
            "为尚未自动评定建议星的历史照片补算：按原有导入批次逐批处理，"
            "已有有效指标的照片直接复用、不重跑模型；只写建议星与指标，"
            "不会改动人工星级和保留/拒绝标记。可随时取消，下次从断点继续。",
            "Backfill suggested stars for historical photos not yet rated: "
            "processed batch by batch in their original import batches; photos "
            "with valid metrics are reused without re-running models; only "
            "suggested stars and metrics are written — manual ratings and "
            "keep/reject flags stay untouched. Cancellable; resumes from the "
            "last completed photo."))
        ar_hint.setObjectName("Hint")
        ar_hint.setWordWrap(True)
        form_ar.addWidget(ar_hint)
        self.bf_progress = QProgressBar()
        self.bf_progress.setRange(0, 1)
        self.bf_progress.setValue(0)
        self.bf_progress.setVisible(False)
        form_ar.addWidget(self.bf_progress)
        bf_row2 = QHBoxLayout()
        self.bf_status = QLabel("")
        self.bf_status.setObjectName("Hint")
        self.bf_status.setWordWrap(True)
        self.bf_cancel_btn = QPushButton(t("取消补算", "Cancel backfill"))
        self.bf_cancel_btn.setCursor(Qt.PointingHandCursor)
        self.bf_cancel_btn.clicked.connect(self._cancel_backfill)
        self.bf_cancel_btn.setVisible(False)
        bf_row2.addWidget(self.bf_status, 1)
        bf_row2.addWidget(self.bf_cancel_btn)
        form_ar.addLayout(bf_row2)
        self.bf_result = QLabel("")
        self.bf_result.setObjectName("Hint")
        self.bf_result.setWordWrap(True)
        self.bf_result.setVisible(False)
        form_ar.addWidget(self.bf_result)
        lay.addWidget(card_ar)
        self._refresh_backfill_ui(show_last_state=True)

        card3, form3 = make_card(t("照片库", "Library"))
        row3 = QHBoxLayout()
        lab3 = QLabel(t("库位置", "Library location"))
        lab3.setObjectName("RowLabel")
        # V01: 长库路径/备份文件名末尾省略(完整值进 tooltip), 不把 860 宽
        # 卡片撑出横向滚动条
        self.lib_label = ElideLabel(str(self.lib.root))
        self.lib_label.setObjectName("RowValue")
        self.lib_label.setToolTip(str(self.lib.root))
        b = QPushButton(t("在资源管理器中打开", "Open in Explorer"))
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(self._open_lib)
        row3.addWidget(lab3)
        row3.addWidget(self.lib_label, 1)
        row3.addWidget(b)
        form3.addLayout(row3)
        note = QLabel(
            t("catalog.db 为编目数据库, thumbnails/ 为缩略图缓存; "
              "原始照片文件不受影响。",
              "catalog.db is the catalog database, thumbnails/ is the cache; "
              "your original photos are never touched."))
        note.setObjectName("Hint")
        note.setWordWrap(True)
        form3.addWidget(note)

        bk_row = QHBoxLayout()
        bk_lab = QLabel(t("自动备份", "Auto backup"))
        bk_lab.setObjectName("RowLabel")
        _bk_txt = str(self.lib.last_backup_info() or "")
        self.bk_label = ElideLabel(_bk_txt)
        self.bk_label.setObjectName("RowValue")
        self.bk_label.setToolTip(_bk_txt)
        bk_btn = QPushButton(t("立即备份", "Back up now"))
        bk_btn.setCursor(Qt.PointingHandCursor)
        bk_btn.clicked.connect(self._backup_now)
        bk_row.addWidget(bk_lab)
        bk_row.addWidget(self.bk_label, 1)
        bk_row.addWidget(bk_btn)
        form3.addLayout(bk_row)
        bk_note = QLabel(
            t("每次启动自动检查，距上次备份超过24小时即备份一份，保留最近7份；"
              "备份在 <库>/backups/，只备数据库，原照片不在内。",
              "Checked on every launch; a new backup is made if the last one is "
              "over 24h old, keeping the most recent 7. Backups live in "
              "<library>/backups/ and contain the database only."))
        bk_note.setObjectName("Hint")
        bk_note.setWordWrap(True)
        form3.addWidget(bk_note)

        # ---- BT-DB-005 (B6): 手动完整 integrity_check + 报告明细/导出 ----
        int_row = QHBoxLayout()
        int_lab = QLabel(t("数据库完整性", "Database integrity"))
        int_lab.setObjectName("RowLabel")
        self.integrity_label = QLabel(t("未检查", "Not checked"))
        self.integrity_label.setObjectName("RowValue")
        self.integrity_label.setWordWrap(True)
        self.integrity_btn = QPushButton(
            t("运行完整完整性检查", "Run full integrity check"))
        self.integrity_btn.setCursor(Qt.PointingHandCursor)
        self.integrity_btn.clicked.connect(self._run_integrity_check)
        int_row.addWidget(int_lab)
        int_row.addWidget(self.integrity_label, 1)
        int_row.addWidget(self.integrity_btn)
        form3.addLayout(int_row)
        int_note = QLabel(t(
            "只读执行 PRAGMA integrity_check（大图库可能耗时数秒到数十秒），"
            "不改动数据库；结果按 通过/警告/严重 分级。恢复报告、外键孤立记录"
            "与需人工处理项可在明细界面查看并导出为 JSON 诊断报告。",
            "Runs PRAGMA integrity_check read-only (may take seconds on large "
            "libraries) without modifying the database; results are graded "
            "passed/warning/critical. Recovery reports, foreign-key orphans "
            "and needs-attention items can be viewed and exported as a JSON "
            "diagnostics report."))
        int_note.setObjectName("Hint")
        int_note.setWordWrap(True)
        form3.addWidget(int_note)
        diag_row = QHBoxLayout()
        self.integrity_detail_btn = QPushButton(
            t("查看明细 / 恢复报告 / 外键异常",
              "View details / recovery & FK reports"))
        self.integrity_detail_btn.setCursor(Qt.PointingHandCursor)
        self.integrity_detail_btn.clicked.connect(self._show_db_diagnostics)
        self.diag_export_btn = QPushButton(
            t("导出诊断报告…", "Export diagnostics…"))
        self.diag_export_btn.setCursor(Qt.PointingHandCursor)
        self.diag_export_btn.clicked.connect(self._export_db_diagnostics)
        diag_row.addWidget(self.integrity_detail_btn)
        diag_row.addWidget(self.diag_export_btn)
        diag_row.addStretch(1)
        form3.addLayout(diag_row)
        self.needs_attention_label = QLabel()
        self.needs_attention_label.setObjectName("Hint")
        self.needs_attention_label.setWordWrap(True)
        form3.addWidget(self.needs_attention_label)
        self._refresh_needs_attention()
        _guidance = non_ntfs_guidance(self.lib)
        self.non_ntfs_label = None
        if _guidance:
            self.non_ntfs_label = QLabel(_guidance)
            self.non_ntfs_label.setObjectName("Hint")
            self.non_ntfs_label.setWordWrap(True)
            form3.addWidget(self.non_ntfs_label)
        # BT-QUEUE-001: 视频时长成功但首帧缩略图失败后，显式重试入口
        vr_row = QHBoxLayout()
        vr_lab = QLabel(t("视频缩略图", "Video thumbnails"))
        vr_lab.setObjectName("RowLabel")
        self.video_retry_btn = QPushButton(
            t("重试缺失的视频缩略图", "Retry missing video thumbnails"))
        self.video_retry_btn.setCursor(Qt.PointingHandCursor)
        self.video_retry_btn.clicked.connect(self._retry_video_thumbs)
        vr_row.addWidget(vr_lab)
        vr_row.addStretch(1)
        vr_row.addWidget(self.video_retry_btn)
        form3.addLayout(vr_row)
        vr_note = QLabel(t(
            "视频时长成功但首帧缩略图生成失败时，可在此重新入队生成。",
            "If a video duration succeeded but its first-frame thumbnail "
            "failed, re-queue it here."))
        vr_note.setObjectName("Hint")
        vr_note.setWordWrap(True)
        form3.addWidget(vr_note)
        lay.addWidget(card3)

        # WP-KEYS: 凭据是否随包内置(个人版=是, 开源版=否), 决定占位文案
        bi = self._builtin()
        card5, form5 = make_card(t("地图", "Map"))

        eng_row = QHBoxLayout()
        eng_lab = QLabel(t("地图引擎", "Map engine"))
        eng_lab.setObjectName("RowLabel")
        self.engine_seg = SegmentedControl(
            [t("免Key高德底图", "Keyless Amap tiles"), t("高德官方", "Amap official")],
            stretch=False)
        eng_saved = self.lib.get_setting("map_engine", "maplibre_free")
        # 旧值 maplibre/maptiler(MapTiler引擎已移除, 政治合规)→默认引擎
        if eng_saved in ("maplibre", "maptiler"):
            eng_saved = "maplibre_free"
        self.engine_seg.setCurrent({"maplibre_free": 0, "amap": 1}.get(eng_saved, 0))
        self.engine_seg.changed.connect(self._save_engine)
        eng_row.addWidget(eng_lab)
        eng_row.addWidget(self.engine_seg)
        eng_row.addStretch(1)
        form5.addLayout(eng_row)

        row5 = QHBoxLayout()
        lab5 = QLabel(t("高德 Key（地点搜索用，Web服务）",
                        "Amap key (place search, Web service)"))
        lab5.setObjectName("RowLabel")
        # 不回填已存值(用户要求"设置界面不显式显示"): 控件始终为空,
        # 占位文案说明状态; 留空=保持现状, 输入新值=覆盖, 也不用明文/掩码
        # 形式把Key带进界面
        stored = self.lib.get_setting("amap_key", "")
        self.key_edit = QLineEdit("")
        self.key_edit.setEchoMode(QLineEdit.Password)
        if stored:
            self.key_edit.setPlaceholderText(
                t("已保存自填Key（不显示）——留空保持，输入新值替换",
                  "A custom key is saved (hidden) — leave blank to keep, "
                  "type to replace"))
        else:
            self.key_edit.setPlaceholderText(
                t("已内置免费Key（隐藏），开箱可搜；可填自己的替换",
                  "A free built-in key (hidden) works out of the box; "
                  "optionally enter your own")
                if bi["web"] else
                t("未内置——请申请并填写自己的 Key（申请方法见下方链接）",
                  "Not built in — apply for your own key "
                  "(see How to apply below)"))
        self.key_edit.editingFinished.connect(self._save_amap_key)
        form5.addLayout(make_form_row(lab5, self.key_edit))

        row6 = QHBoxLayout()
        lab6 = QLabel(t("高德 Key（地图渲染用，JS API）",
                        "Amap key (map rendering, JS API)"))
        lab6.setObjectName("RowLabel")
        # 同Web Key: 不回填已存值(用户要求不显式显示), 留空=保持现状
        self.jskey_edit = QLineEdit("")
        self.jskey_edit.setEchoMode(QLineEdit.Password)   # Key不明文回显
        if (self.lib.get_setting("map_js_key", "") or "").strip():
            self.jskey_edit.setPlaceholderText(
                self._cred_saved_placeholder())
        else:
            self.jskey_edit.setPlaceholderText(
                t("已内置（隐藏），开箱可用；留空保持，输入新值替换",
                  "Built-in key (hidden) works out of the box; leave blank "
                  "to keep, type to replace")
                if bi["js"] else
                t("请填写自己申请的高德 JS API Key",
                  "Enter your own Amap JS API key"))
        self.jskey_edit.editingFinished.connect(self._save_js_key)
        form5.addLayout(make_form_row(lab6, self.jskey_edit))

        row7 = QHBoxLayout()
        lab7 = QLabel(t("安全密钥（securityJsCode）", "Security code (securityJsCode)"))
        lab7.setObjectName("RowLabel")
        self.jssec_edit = QLineEdit("")
        self.jssec_edit.setEchoMode(QLineEdit.Password)
        if (self.lib.get_setting("map_js_secret", "") or "").strip():
            self.jssec_edit.setPlaceholderText(
                self._cred_saved_placeholder())
        else:
            self.jssec_edit.setPlaceholderText(
                t("已内置（隐藏）；与高德JS Key成对使用，留空保持",
                  "Built-in (hidden); paired with the Amap JS key, leave "
                  "blank to keep")
                if bi["js"] else
                t("与上面的 JS Key 一起填写（安全密钥）",
                  "Enter together with the JS key above (security code)"))
        self.jssec_edit.editingFinished.connect(self._save_js_key)
        form5.addLayout(make_form_row(lab7, self.jssec_edit))

        key_hint = QLabel(
            t("「免Key高德底图」（默认）= 开源MapLibre引擎 + 高德栅格瓦片，"
              "不需要任何Key，国内速度最快；\n「高德官方」= 高德JS交互地图"
              "（需填自己的Key）。地名搜索走高德Web服务，请填自己的Key。\n"
              "换引擎或改Key后重开地图页生效。",
              "\"Keyless Amap tiles\" (default) = open-source MapLibre + Amap "
              "raster tiles, no key needed, fastest in China;\n"
              "\"Amap official\" = the official Amap JS map (your own key "
              "required). Place search uses the Amap Web service — enter "
              "your own key.\nReopen the map page to apply engine/key changes.")
            + ("" if bi["web"] and bi["js"]
               else t("申请方法见下方链接。", "See How to apply below.")))
        key_hint.setObjectName("Hint")
        key_hint.setWordWrap(True)
        form5.addWidget(key_hint)
        # BT-CONFIG-001 / BT-SEC-001 / BT-LIC-001: 维持现状 + 明确说明
        # （凭据本地明文/可逆混淆不是加密；公开版无凭据；地图/省界授权披露）
        self.credential_hint_map = QLabel(t(
            "凭据与授权说明：高德 Key 仅保存在本机图库数据库（settings 表，"
            "明文保存，不是加密）；公开版不内置任何 Key 或凭据，个人包可能"
            "内置构建机本地凭据（残余风险按已接受方案披露，未轮换/未重构"
            "存储）。默认免 Key 高德底图与随包省界数据的授权风险见 NOTICE.md"
            "（按 2026-12-16 拍板维持现状并持续披露，不代表风险已消除）。"
            "请勿把图库或程序目录交给不可信的人。",
            "Credentials & licensing: Amap keys are stored only in the local "
            "library database (settings table, plaintext — not encrypted). "
            "Public builds embed no keys or credentials; personal builds may "
            "embed build-machine credentials (residual risk disclosed and "
            "accepted; no key rotation or storage redesign). License status "
            "of the default keyless Amap tiles and bundled province boundary "
            "data is documented in NOTICE.md (kept as-is per the 2026-12-16 "
            "decision and continuously disclosed; not claimed resolved). Do "
            "not hand your library or app folder to untrusted people."))
        self.credential_hint_map.setObjectName("Hint")
        self.credential_hint_map.setWordWrap(True)
        form5.addWidget(self.credential_hint_map)
        form5.addWidget(self._apply_link())   # WP-KEYS 申请方法链接
        lay.addWidget(card5)

        # ---- 数据与更新(WP-G3): 名录/地区/图鉴数据不发整包也能更新 ----
        from ..core import data_pack
        from ..paths import assets_dir
        # win=None(测试桩)时回落到程序目录的 assets
        self.assets_data = Path(
            getattr(self.win, "assets", None) or assets_dir()) / "data"
        self._dp_worker = None
        self._dp_progress = None
        card_d, form_d = make_card(t("数据与更新", "Data & updates"))
        drow = QHBoxLayout()
        dlab = QLabel(t("当前数据版本", "Current data version"))
        dlab.setObjectName("RowLabel")
        self.data_ver_label = QLabel()
        self.data_ver_label.setObjectName("RowValue")
        drow.addWidget(dlab)
        drow.addWidget(self.data_ver_label, 1)
        self.data_check_btn = QPushButton(t("检查更新", "Check for updates"))
        self.data_check_btn.setCursor(Qt.PointingHandCursor)
        self.data_check_btn.clicked.connect(self._check_data_update)
        drow.addWidget(self.data_check_btn)
        form_d.addLayout(drow)
        # 自动检查更新(默认关): 开着时启动15秒后后台查一次, 有更新只提醒
        drow2 = QHBoxLayout()
        dlab2 = QLabel(t("自动检查更新", "Automatic update check"))
        dlab2.setObjectName("RowLabel")
        self.data_auto_toggle = _TS(
            self.lib.get_setting("data_auto_check", "0") == "1")
        drow2.setSpacing(12)
        drow2.addWidget(dlab2)
        drow2.addWidget(self.data_auto_toggle)
        drow2.addStretch(1)
        form_d.addLayout(drow2)
        self.data_auto_toggle.toggled.connect(self._toggle_data_auto)
        # 更新地址(留空用内置 DEFAULT_DATA_URL, 即 GitHub Releases 的
        # data-latest 标签; 清单未发布前查更新会提示暂无可更新的数据包)
        drow3 = QHBoxLayout()
        dlab3 = QLabel(t("更新地址", "Update URL"))
        dlab3.setObjectName("RowLabel")
        self.data_url_edit = QLineEdit(
            self.lib.get_setting("data_update_url", ""))
        self.data_url_edit.setMinimumWidth(420)
        self.data_url_edit.setPlaceholderText(
            t(f"留空用内置地址（{data_pack.DEFAULT_DATA_URL}）",
              f"Leave blank for the built-in URL ({data_pack.DEFAULT_DATA_URL})"))
        self.data_url_edit.editingFinished.connect(self._save_data_url)
        drow3.addWidget(dlab3)
        drow3.addWidget(self.data_url_edit, 1)   # 撑满卡片宽, 占位文案不截断
        form_d.addLayout(drow3)
        # 恢复内置数据: 有备份才可用(更新数据前会自动备份), 点了先确认
        drow4 = QHBoxLayout()
        dlab4 = QLabel(t("更新出问题时", "If an update goes wrong"))
        dlab4.setObjectName("RowLabel")
        self.data_restore_btn = QPushButton(
            t("恢复内置数据", "Restore built-in data"))
        self.data_restore_btn.setCursor(Qt.PointingHandCursor)
        self.data_restore_btn.setEnabled(data_pack.has_backup(self.lib.root))
        self.data_restore_btn.clicked.connect(self._restore_builtin)
        drow4.addWidget(dlab4)
        drow4.addStretch(1)
        drow4.addWidget(self.data_restore_btn)
        form_d.addLayout(drow4)
        d_hint = QLabel(t(
            "数据包含名录、地区清单与图鉴数据；安装会把程序目录 assets/data/ "
            "下的同名文件替换掉（更新前自动备份），重启鸟迹生效。模型与"
            "鸟种目录不随数据包更新。",
            "A data pack holds the species lists, region lists and field "
            "guide data; installing replaces the matching files under "
            "assets/data/ (a backup is made first) and takes effect after "
            "restarting BirdTrace. Models and the species catalog are "
            "never touched."))
        d_hint.setObjectName("Hint")
        d_hint.setWordWrap(True)
        form_d.addWidget(d_hint)
        self.data_hint = d_hint
        lay.addWidget(card_d)
        self._refresh_data_version()

        # 迁徙数据缓存(与安卓 Clear Downloaded Migration Data 同款)
        card_m, form_m = make_card(t("迁徙数据", "Migration data"))
        mrow = QHBoxLayout()
        self.mig_label = QLabel()
        self.mig_label.setObjectName("RowLabel")
        mrow.addWidget(self.mig_label, 1)
        mig_btn = QPushButton(t("清除迁徙缓存", "Clear migration cache"))
        mig_btn.clicked.connect(self._clear_migration)
        mrow.addWidget(mig_btn)
        form_m.addLayout(mrow)
        mig_hint = QLabel(t(
            "迁徙地图按需下载的鸟种数据缓存在照片库 migration 文件夹，"
            "清除后再次打开会重新下载。",
            "Species data downloaded by the migration map is cached in the "
            "library's migration folder; clearing it re-downloads on next "
            "open."))
        mig_hint.setObjectName("Hint")
        mig_hint.setWordWrap(True)
        form_m.addWidget(mig_hint)
        lay.addWidget(card_m)
        self._refresh_mig_size()

        # 站点(静态站v2, 2026-12-02): 站名/简介/网址——个人站身份信息
        card_st, form_st = make_card(t("站点", "Site"))
        st_title = QLabel(t("站名", "Site title"))
        st_title.setObjectName("RowLabel")
        st_title.setFixedWidth(150)
        self.site_title_edit = QLineEdit()
        self.site_title_edit.setText(self.lib.get_setting("site_title", "") or "")
        _creator0 = (self.lib.copyright_defaults_get() or {}).get(
            "creator", "")
        self.site_title_edit.setPlaceholderText(
            t(f"留空使用署名（{_creator0 or '版权信息-署名'}）",
              f"Leave blank to use your name ({_creator0 or 'credit'})"))
        self.site_title_edit.editingFinished.connect(self._save_site_title)
        form_st.addLayout(make_form_row(st_title, self.site_title_edit))
        st_bio = QLabel(t("简介", "Bio"))
        st_bio.setObjectName("RowLabel")
        st_bio.setFixedWidth(150)
        self.site_bio_edit = QPlainTextEdit()
        self.site_bio_edit.setFixedHeight(72)
        self.site_bio_edit.setPlainText(self.lib.get_setting("site_bio", "") or "")
        self.site_bio_edit.setPlaceholderText(
            t("一句话简介 + 更详细的介绍（可多行）。",
              "One-line tagline + longer intro (multi-line)."))
        self.site_bio_edit.textChanged.connect(self._save_site_bio)
        st_row2 = make_form_row(st_bio, self.site_bio_edit)
        st_row2.setAlignment(st_bio, Qt.AlignTop)
        st_row2.setAlignment(self.site_bio_edit, Qt.AlignTop)
        form_st.addLayout(st_row2)
        st_url = QLabel(t("网站地址", "Site URL"))
        st_url.setObjectName("RowLabel")
        st_url.setFixedWidth(150)
        self.site_url_edit = QLineEdit()
        self.site_url_edit.setText(self.lib.get_setting("site_url", "") or "")
        self.site_url_edit.setPlaceholderText(
            t("https://your-site.example（同步成功后自动填写）",
              "https://your-site.example (filled automatically after sync)"))
        self.site_url_edit.editingFinished.connect(self._save_site_url)
        form_st.addLayout(make_form_row(st_url, self.site_url_edit))
        st_hint = QLabel(t(
            "用于静态站与线上站：站名显示在首页大标题、浏览器标签与页脚；"
            "留空时用版权信息里的署名。网站地址用于 canonical、分享卡片、"
            "sitemap 与 robots 的绝对链接；留空时用中性占位地址，同步成功后"
            "自动填入接口返回的真实部署网址（也支持自定义域名）。"
            "改动后重新生成或同步站点生效。",
            "Used by the static site and the online site: the title appears "
            "as the home headline, in browser tabs and in the footer; leave "
            "blank to use the copyright credit. Site URL is the base for "
            "canonical, share-card, sitemap and robots absolute links; when "
            "blank a neutral placeholder is used, and a successful cloud "
            "sync fills in the real deployed URL returned by the API (custom "
            "domains are supported too). Regenerate or sync to apply."))
        st_hint.setObjectName("Hint")
        st_hint.setWordWrap(True)
        form_st.addWidget(st_hint)
        lay.addWidget(card_st)

        # 同步到云端(静态站, 2026-12-01): Cloudflare Pages 直传
        card_s, form_s = make_card(t("同步到云端（静态站）",
                                     "Cloud sync (static site)"))
        row_a = QHBoxLayout()
        lab_a = QLabel(t("Account ID", "Account ID"))
        lab_a.setObjectName("RowLabel")
        self.cf_acc_edit = QLineEdit()
        if self.lib.get_setting("cf_account_id", ""):
            self.cf_acc_edit.setPlaceholderText(
                self._cred_saved_placeholder())
        else:
            self.cf_acc_edit.setPlaceholderText(
                t("已内置（隐藏）——留空保持，输入新值替换",
                  "Built-in (hidden) — leave blank to keep, type to replace")
                if bi["cf_acc"] else
                t("未内置——请填写你自己的 Account ID",
                  "Not built in — enter your own Account ID"))
        self.cf_acc_edit.editingFinished.connect(self._save_cf_account)
        form_s.addLayout(make_form_row(lab_a, self.cf_acc_edit))

        row_t = QHBoxLayout()
        lab_t = QLabel(t("API Token", "API Token"))
        lab_t.setObjectName("RowLabel")
        # 不回填(与高德Key同款): 留空=保持现状, 输入新值=替换
        self.cf_tok_edit = QLineEdit("")
        self.cf_tok_edit.setEchoMode(QLineEdit.Password)
        if self.lib.get_setting("cf_pages_token", ""):
            self.cf_tok_edit.setPlaceholderText(
                self._cred_saved_placeholder())
        else:
            self.cf_tok_edit.setPlaceholderText(
                t("已内置（隐藏），开箱可用；留空保持，输入新值替换",
                  "Built-in token (hidden) works out of the box; "
                  "leave blank to keep, type to replace")
                if bi["cf_tok"] else
                t("未内置——请填写你自己的 API Token",
                  "Not built in — enter your own API Token"))
        self.cf_tok_edit.editingFinished.connect(self._save_cf_token)
        form_s.addLayout(make_form_row(lab_t, self.cf_tok_edit))

        row_p = QHBoxLayout()
        lab_p = QLabel(t("项目名", "Project name"))
        lab_p.setObjectName("RowLabel")
        self.cf_proj_edit = QLineEdit(
            self.lib.get_setting("cf_pages_project", "") or "birdtrace")
        self.cf_proj_edit.setPlaceholderText(
            t("建议改自己的项目名，被占会加随机后缀",
              "Use your own project name; if taken, a random suffix is added"))
        self.cf_proj_edit.setToolTip(
            t("建议改自己的项目名，被占会加随机后缀。最终部署网址以接口返回"
              "为准，并自动写入「网站地址」。",
              "Use your own project name; if taken, a random suffix is "
              "added. The final deployment URL comes from the API and is "
              "saved to Site URL automatically."))
        self.cf_proj_edit.editingFinished.connect(self._save_cf_project)
        form_s.addLayout(make_form_row(lab_p, self.cf_proj_edit))

        check_row = QHBoxLayout()
        check_btn = QPushButton(t("检查连接", "Check connection"))
        check_btn.clicked.connect(self._cf_check_connection)
        check_row.addWidget(check_btn)
        check_row.addWidget(self._apply_link())   # WP-KEYS 申请方法链接
        check_row.addStretch(1)
        form_s.addLayout(check_row)

        self.cf_status = QLabel()
        self.cf_status.setObjectName("Hint")
        self.cf_status.setWordWrap(True)
        form_s.addWidget(self.cf_status)

        if bi["cf_acc"] and bi["cf_tok"]:
            sync_hint = QLabel(t(
                "「时间线 → 工具 → 同步到云端…」把静态站发布到 Cloudflare Pages，"
                "项目名可自定义（建议改自己的项目名，被占会加随机后缀），"
                "最终网址以接口返回为准并自动写入「网站地址」；\n增量上传"
                "（只传新图）。凭据已内置，换机零配置；也可粘贴自己的 "
                "Account ID / Token 覆盖。首次部署自动创建项目。",
                "Timeline → Tools → Sync to cloud publishes the static site to "
                "Cloudflare Pages. The project name is customizable — use your "
                "own name (if taken, a random suffix is added); the final URL "
                "comes from the API and is saved to Site URL automatically,\n"
                "with incremental uploads. Credentials are built in (works on "
                "any machine); you can paste your own Account ID / Token to "
                "override. The project is created automatically on first sync."))
        else:
            sync_hint = QLabel(t(
                "「时间线 → 工具 → 同步到云端…」把静态站发布到 Cloudflare Pages，"
                "项目名可自定义（建议改自己的项目名，被占会加随机后缀），"
                "最终网址以接口返回为准并自动写入「网站地址」；\n增量上传"
                "（只传新图）。需要填写你自己的 Account ID / Token（Cloudflare "
                "免费注册，申请方法见下方链接）。首次部署自动创建项目。",
                "Timeline → Tools → Sync to cloud publishes the static site to "
                "Cloudflare Pages. The project name is customizable — use your "
                "own name (if taken, a random suffix is added); the final URL "
                "comes from the API and is saved to Site URL automatically,\n"
                "with incremental uploads. You need your own Account ID / Token "
                "(Cloudflare is free to sign up — see How to apply below). "
                "The project is created automatically on first sync."))
        sync_hint.setObjectName("Hint")
        sync_hint.setWordWrap(True)
        form_s.addWidget(sync_hint)
        self.credential_hint_cf = QLabel(t(
            "凭据与隐私说明：Cloudflare Account ID / Token 保存在本机图库数据库"
            "（Account 明文；Token 仅做可逆的简单混淆，不是加密，能读取图库文件"
            "的人仍可还原）；公开版不内置任何凭据，个人包可能内置构建机凭据，"
            "请勿转交他人。同步完成后会尝试删除旧预览部署（保留当前生产部署、"
            "上一版回滚点、带别名或无法确认归属的部署）；删除部署不等于清除 "
            "CDN/浏览器缓存，保留/失败项仍可能短期可访问。",
            "Credentials & privacy: the Cloudflare Account ID / Token are "
            "stored in the local library database (Account plaintext; Token "
            "only reversibly obfuscated — NOT encryption; anyone who can read "
            "the library files can recover it). Public builds embed no "
            "credentials; personal builds may embed build-machine credentials, "
            "so do not share them. After syncing, old preview deployments "
            "are cleaned up where safe (current production deployment, "
            "previous rollback version, aliased or unclassifiable "
            "deployments are kept). Deleting deployments does NOT purge "
            "CDN/browser caches; kept/failed items may stay reachable for a "
            "short time."))
        self.credential_hint_cf.setObjectName("Hint")
        self.credential_hint_cf.setWordWrap(True)
        form_s.addWidget(self.credential_hint_cf)
        lay.addWidget(card_s)

        card4, form4 = make_card(t("关于", "About"))
        from ..db import iucn_version_label, load_iucn_status
        from ..version import VERSION
        # IUCN 数据缺失时这一项不出现
        _iucn_lbl = iucn_version_label()
        iucn_item = (t(f" · 保护等级: {_iucn_lbl}", f" · Red list: {_iucn_lbl}")
                     if load_iucn_status() else "")
        about = QLabel(
            f"BirdTrace for Windows {VERSION}\n"
            + t("识别模型: BirdTrace FastViT-MA36 (10480类) · 检测: YOLO11n\n"
                "分类体系: eBird v2025 · 地理先验: eBird Status & Trends"
                + iucn_item,
                "Recognition: BirdTrace FastViT-MA36 (10,480 species) · "
                "Detector: YOLO11n\nTaxonomy: eBird v2025 · Geo prior: eBird "
                "Status & Trends" + iucn_item))
        about.setObjectName("Hint")
        about.setWordWrap(True)
        form4.addWidget(about)
        lay.addWidget(card4)

        lay.addStretch(1)

    # ---- 自动评星建议补算(模块一): 入口确认 / 进度 / 取消 / 结果 ----
    def _controller(self):
        return getattr(self.win, "_ctl", None) if self.win is not None else None

    def _backfill_running(self) -> bool:
        ctl = self._controller()
        fn = getattr(ctl, "is_auto_rating_backfill_running", None)
        if callable(fn):
            try:
                return bool(fn())
            except Exception:
                return False
        return False

    def _backfill_summary(self) -> dict:
        try:
            return self.lib.auto_rating_backfill_summary() or {}
        except Exception:
            return {}

    def refresh(self):
        """切到设置页时刷新(主窗 switch_to 对带 refresh 的页自动调用)。"""
        self._refresh_backfill_ui(show_last_state=True)

    def _refresh_backfill_ui(self, show_last_state: bool = False):
        if not hasattr(self, "bf_count_label"):
            return
        s = self._backfill_summary()
        total = int(s.get("total") or 0)
        restorable = int(s.get("restorable") or 0)
        batch_missing = int(s.get("batch_missing") or 0)
        batches = int(s.get("batches") or 0)
        ready = int(s.get("metrics_ready") or 0)
        manual = int(s.get("manual_rated") or 0)
        running = self._backfill_running()
        if total <= 0:
            self.bf_count_label.setText(t(
                "全部历史照片已有建议星", "All photos have suggested stars"))
        else:
            txt = t(
                f"待补算 {total} 张（{batches} 个导入批次；"
                f"其中 {ready} 张已有可复用指标，{manual} 张已有人工评分）",
                f"{total} pending ({batches} import batch(es); {ready} with "
                f"reusable metrics, {manual} with manual ratings)")
            if batch_missing:
                txt += " " + t(
                    f"另有 {batch_missing} 张无有效导入批次、无法补算",
                    f"{batch_missing} without a valid import batch cannot be "
                    "backfilled")
            self.bf_count_label.setText(txt)
        self.bf_btn.setEnabled(restorable > 0 and not running)
        if running:
            self.bf_progress.setVisible(True)
            self.bf_cancel_btn.setVisible(True)
            self.bf_cancel_btn.setEnabled(True)
            if not self.bf_status.text():
                self.bf_status.setText(t("正在补算建议星…",
                                         "Backfilling suggested stars…"))
            return
        self.bf_progress.setVisible(False)
        self.bf_cancel_btn.setVisible(False)
        self.bf_status.setText("")
        if not show_last_state:
            return
        # 进度记录仅辅助展示: 上次中断/取消时在结果区提示(不影响本次统计口径)
        if self.bf_result.text():
            return
        try:
            st = self.lib.get_auto_rating_backfill_state() or {}
        except Exception:
            st = {}
        if st and str(st.get("status") or "") in (
                "cancelled", "partial", "failed", "model_unavailable"):
            prev = {
                "status": st.get("status"),
                "stats": st.get("stats") or {},
                "extra": st.get("extra") or {},
                "batch_missing": st.get("batch_missing") or 0,
                "remaining": restorable,
            }
            self.bf_result.setText(
                t("上次补算未完成：\n", "Last backfill did not finish:\n")
                + format_auto_rating_backfill_result(prev))
            self.bf_result.setVisible(True)
        elif total <= 0:
            self.bf_result.setVisible(False)

    def prompt_auto_rating_backfill(self):
        """入口确认(设置页按钮/首页待办共用): 展示涉及照片数, 确认后后台跑。"""
        if self._backfill_running():
            return
        s = self._backfill_summary()
        total = int(s.get("total") or 0)
        restorable = int(s.get("restorable") or 0)
        batch_missing = int(s.get("batch_missing") or 0)
        batches = int(s.get("batches") or 0)
        ready = int(s.get("metrics_ready") or 0)
        needs = int(s.get("needs_metrics") or 0)
        manual = int(s.get("manual_rated") or 0)
        if restorable <= 0:
            self._refresh_backfill_ui(show_last_state=True)
            try:
                from .notify_popup import NotifyPopup
                msg = (t(f"另有 {batch_missing} 张照片没有有效导入批次，"
                         "无法补算。",
                         f"{batch_missing} photo(s) have no valid import "
                         "batch and cannot be backfilled.")
                       if batch_missing else
                       t("没有需要补算的历史照片。",
                         "No historical photos need backfill."))
                NotifyPopup.show(self.win, msg, ms=3500)
            except Exception:
                pass
            return
        msg = t(
            f"将为 {restorable} 张历史照片补算建议星，按原有 {batches} 个"
            f"导入批次逐批处理。\n\n"
            f"其中 {ready} 张已有可复用指标（不重跑模型），"
            f"{needs} 张需补算/重试指标；{manual} 张已有人工评分，"
            "不会被覆盖。\n\n"
            "只写入建议星和指标，不会改动人工星级和保留/拒绝标记。"
            "中途取消后可再次点击从断点继续。",
            f"Backfill suggested stars for {restorable} photo(s), processed "
            f"batch by batch in their original {batches} import batch(es).\n\n"
            f"{ready} already have reusable metrics (no model re-run), "
            f"{needs} need metrics computed/retried; {manual} have manual "
            "ratings and will not be overwritten.\n\n"
            "Only suggested stars and metrics are written — manual ratings "
            "and keep/reject flags stay untouched. You can cancel anytime and "
            "resume from the last completed photo.")
        if batch_missing:
            msg += t(
                f"\n\n另有 {batch_missing} 张照片没有有效导入批次，无法补算，"
                "将单独统计，不会擅自归批。",
                f"\n\n{batch_missing} photo(s) have no valid import batch and "
                "cannot be backfilled; they are counted separately and left "
                "unassigned.")
        msg += t("\n\n继续吗？", "\n\nContinue?")
        from PySide6.QtWidgets import QMessageBox
        if QMessageBox.question(
                self, t("为历史照片补算建议星",
                        "Backfill suggested stars"), msg,
                QMessageBox.Yes | QMessageBox.No,
                defaultButton=QMessageBox.No) != QMessageBox.Yes:
            return
        ctl = self._controller()
        fn = getattr(ctl, "start_auto_rating_backfill", None)
        if not callable(fn):
            return
        w = fn()
        if w is None:
            self._refresh_backfill_ui(show_last_state=True)
            try:
                from .notify_popup import NotifyPopup
                NotifyPopup.show(
                    self.win,
                    t("当前有自动评星任务在进行，请稍后再试。",
                      "An auto-rating task is already running; try again "
                      "later."), ms=3000)
            except Exception:
                pass
            return
        self.bf_result.setText("")
        self.bf_result.setVisible(False)
        self.bf_progress.setRange(0, max(1, restorable))
        self.bf_progress.setValue(0)
        self.bf_progress.setVisible(True)
        self.bf_cancel_btn.setVisible(True)
        self.bf_cancel_btn.setEnabled(True)
        self.bf_status.setText(t(
            f"正在补算建议星：0/{restorable}",
            f"Backfilling suggested stars: 0/{restorable}"))
        self.bf_btn.setEnabled(False)

    def _on_backfill_progress(self, done: int, total: int):
        if not hasattr(self, "bf_progress"):
            return
        try:
            done_i, total_i = int(done), int(total)
        except (TypeError, ValueError):
            return
        total_i = max(0, total_i)
        done_i = max(0, min(done_i, total_i))
        self.bf_progress.setRange(0, max(1, total_i))
        self.bf_progress.setValue(min(done_i, max(1, total_i)))
        self.bf_progress.setVisible(True)
        self.bf_cancel_btn.setVisible(True)
        self.bf_cancel_btn.setEnabled(True)
        self.bf_btn.setEnabled(False)
        self.bf_status.setText(t(
            f"正在补算建议星：{done_i}/{total_i}（可取消，已算结果会保留）",
            f"Backfilling suggested stars: {done_i}/{total_i} "
            "(cancellable; finished photos are kept)"))

    def _cancel_backfill(self):
        ctl = self._controller()
        fn = getattr(ctl, "cancel_auto_rating_backfill", None)
        if callable(fn):
            try:
                fn()
            except Exception:
                pass
        if hasattr(self, "bf_status"):
            self.bf_status.setText(t(
                "正在取消，等待当前照片处理结束…",
                "Cancelling; waiting for the current photo to finish…"))
        if hasattr(self, "bf_cancel_btn"):
            self.bf_cancel_btn.setEnabled(False)

    def _on_backfill_finished(self, res: dict):
        if not hasattr(self, "bf_result"):
            return
        self.bf_progress.setVisible(False)
        self.bf_cancel_btn.setVisible(False)
        self.bf_status.setText("")
        self.bf_result.setText(format_auto_rating_backfill_result(res))
        self.bf_result.setVisible(True)
        self._refresh_backfill_ui(show_last_state=False)

    # ---- WP-KEYS: 「是否内置」判断与申请方法链接 ----
    def _builtin(self) -> dict[str, bool]:
        """各类凭据是否随包内置: 取 core/map_creds(轻, 不依赖Qt) 与
        site_sync 的模块级默认值是否非空。模块在方法里(而非文件顶)导入,
        测试可先替换模块属性再构造本页, 强制「未内置」; 也保证设置页
        构造不拉起 amap_view/QtWebEngine(保持地图模块懒加载)。"""
        from ..core import map_creds, site_sync
        return {"web": bool(map_creds.AMAP_WEB_KEY),
                "js": bool(map_creds.AMAP_JS_KEY),
                "cf_acc": bool(site_sync.DEFAULT_CF_ACCOUNT),
                "cf_tok": bool(site_sync.DEFAULT_CF_TOKEN)}

    def _apply_link(self) -> QLabel:
        """「申请方法详见使用说明」富文本链接(WP-KEYS): 与查看器「打开
        位置」链接同款(去下划线的 <a>), 点击打开使用指南并定位「申请」章。"""
        lab = QLabel(
            "<a href='apply-guide' style='text-decoration:none'>"
            + t("申请方法详见使用说明", "How to apply: see the user guide")
            + "</a>")
        lab.setTextFormat(Qt.RichText)
        lab.setOpenExternalLinks(False)
        lab.linkActivated.connect(lambda _url: self._open_apply_guide())
        return lab

    def _open_apply_guide(self):
        """打开使用指南并定位到申请章; win 为 None 或没有 show_help
        (测试桩)时点击不动作、不报错。定位关键字随界面语言(t() 点击时
        求值): 说明书章节标题中文「申请高德 Key 与 Cloudflare 凭据」、
        英文 "Apply for Amap keys and Cloudflare credentials"(WP-KEYS)。"""
        show = getattr(self.win, "show_help", None)
        if show is not None:
            show(t("申请", "Apply"))

    def _toggle_xmp(self, on: bool):
        from PySide6.QtWidgets import QMessageBox
        if on and self.lib.get_setting("xmp_writeback", "0") != "1":
            r = QMessageBox.warning(
                self, t("开启 XMP 写回", "Enable XMP write-back"),
                t("开启后，人工确认鸟种会直接修改照片文件的 XMP 数据段"
                  "（原图像素不动，但确实在写文件）。\n\n"
                  "建议先拿一两张照片的副本试一轮，确认支持 XMP 的第三方"
                  "软件能正常读取后再全量使用。现在开启吗？",
                  "Confirming species will now write an XMP segment into "
                  "the photo files themselves (pixels untouched, but files "
                  "are modified).\n\nTry it on copies of one or two "
                  "photos first and make sure your third-party XMP-aware "
                  "software reads them, then enable for real. Enable now?"),
                QMessageBox.Yes | QMessageBox.No, defaultButton=QMessageBox.No)
            if r != QMessageBox.Yes:
                self.xmp_toggle.setChecked(False)
                return
        self.lib.set_setting("xmp_writeback", "1" if on else "0")

    def _toggle_rating_wb(self, on: bool):
        # WP-R星级写回首次启用确认(照 _toggle_xmp 的做法): 说清会改
        # 照片文件、只写 JPEG、清星会移除文件里的星级、建议先拿副本试
        from PySide6.QtWidgets import QMessageBox
        if on and self.lib.get_setting("rating_writeback", "0") != "1":
            r = QMessageBox.warning(
                self, t("开启星级写回", "Enable rating write-back"),
                t("开启后，在鸟迹里给照片打星/清星会直接修改照片文件，"
                  "把星级写进 JPEG 的 XMP（原图像素不动，但确实在写文"
                  "件）；清掉星级会把文件里已有的星级一并移除。"
                  "只写 JPEG，其他格式不动。\n\n"
                  "建议先拿一两张照片的副本试一轮，确认支持 XMP 的第三方"
                  "软件 / 资源管理器能正常读取后再全量使用。现在开启吗？",
                  "Ratings you set in BirdTrace will now be written into "
                  "the photo files themselves, as XMP rating in JPEGs "
                  "(pixels untouched, but files are modified); clearing "
                  "stars removes the rating from the file. JPEG only.\n\n"
                  "Try it on copies of one or two photos first and make "
                  "sure XMP-aware third-party software / Explorer reads "
                  "them, then enable for real. Enable now?"),
                QMessageBox.Yes | QMessageBox.No, defaultButton=QMessageBox.No)
            if r != QMessageBox.Yes:
                self.rating_wb_toggle.setChecked(False)
                return
        self.lib.set_setting("rating_writeback", "1" if on else "0")

    def _save_copyright(self):
        self.lib.copyright_defaults_set(
            **{k: e.text() for k, e in self.cp_edits.items()})

    def _ask_rebuild_timeout(self, result: dict) -> str:
        """P1-16: 重建等待超时对话框（测试可替换）；返回 retry/cancel。"""
        from PySide6.QtWidgets import QMessageBox
        names = "、".join(result.get("names") or [])
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(t("正在重建窗口", "Rebuilding window"))
        box.setText(t(
            f"后台任务尚未停止，暂时不能重建窗口。\n\n仍在运行：{names or '—'}\n\n"
            "继续等待可让任务安全结束；取消重建将保留当前窗口，不会销毁仍在运行的任务。",
            f"Background tasks are still running; cannot rebuild yet.\n\n"
            f"Still running: {names or '—'}\n\n"
            "Keep waiting to let them finish, or cancel to keep the current window "
            "(running tasks will not be destroyed)."))
        b_wait = box.addButton(t("继续等待", "Keep waiting"),
                               QMessageBox.ButtonRole.AcceptRole)
        b_cancel = box.addButton(t("取消重建", "Cancel rebuild"),
                                 QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(b_wait)
        box.exec()
        return "retry" if box.clickedButton() is b_wait else "cancel"

    def _host_tasks_blocked(self) -> bool:
        """B2: 退出或整窗重建期间拒绝启动新的设置页后台任务。"""
        ctl = getattr(self.win, "_ctl", None)
        if ctl is not None:
            fn = getattr(ctl, "tasks_blocked", None)
            if callable(fn):
                try:
                    return bool(fn())
                except Exception:
                    pass
            fn = getattr(ctl, "is_shutting_down", None)
            if callable(fn):
                try:
                    if fn():
                        return True
                except Exception:
                    pass
            fn = getattr(ctl, "is_rebuilding", None)
            if callable(fn):
                try:
                    return bool(fn())
                except Exception:
                    pass
        return False

    def _rebuild_window(self):
        """整窗重建(语言/主题切换共用): 新窗构建时按当前设置重新取文案。

        P1-16: 与主窗口退出共用统一后台任务关闭状态机（controller
        stop_for_rebuild），检查每个任务真正结束；超时/取消保留旧窗口，
        绝不在 QThread 仍运行时销毁其所属对象。
        """
        old = self.win
        ctl = getattr(old, "_ctl", None)
        self._last_rebuild_result = {"ok": False, "reason": "not_started"}
        if ctl is not None and hasattr(ctl, "stop_for_rebuild"):
            try:
                old.setEnabled(False)   # 等待/重建期间禁止旧窗口触发新任务
            except Exception:
                pass
            while True:
                res = ctl.stop_for_rebuild()
                self._last_rebuild_result = dict(res or {})
                if res.get("ok"):
                    break
                if res.get("reason") == "shutdown_in_progress":
                    # B1: 正式关闭流程已开始：立即终止重建，绝不构造新 MainWindow
                    try:
                        old.setEnabled(True)
                    except Exception:
                        pass
                    try:
                        chip = getattr(old, "status_chip", None)
                        if chip is not None:
                            chip.setText(t("正在关闭，已中止窗口重建",
                                           "Shutting down; window rebuild aborted"))
                    except Exception:
                        pass
                    return False
                if res.get("reason") == "rebuild_in_progress":
                    try:
                        old.setEnabled(True)
                    except Exception:
                        pass
                    return False
                action = self._ask_rebuild_timeout(res)
                if action == "retry":
                    continue
                # B2: 取消重建：解除 rebuilding 状态并恢复旧窗口自动任务状态
                try:
                    cancel = getattr(ctl, "cancel_rebuild", None)
                    if callable(cancel):
                        cancel()
                except Exception:
                    pass
                try:
                    old.setEnabled(True)
                except Exception:
                    pass
                # 保留旧窗口，显示失败/等待状态
                try:
                    chip = getattr(old, "status_chip", None)
                    if chip is not None:
                        chip.setText(t("重建已取消：后台任务仍在运行",
                                       "Rebuild cancelled: background tasks still running"))
                except Exception:
                    pass
                return False
        else:
            # 无 controller 的极简/测试宿主：仍检查全部已知 worker 是否真正结束
            workers = []
            for obj in (getattr(old, "worker", None),
                        getattr(old, "aes_worker", None),
                        getattr(old, "burst_worker", None),
                        getattr(old, "_roots_thread", None),
                        getattr(self, "_dp_worker", None),
                        getattr(self, "_integrity_worker", None)):
                if obj is not None:
                    workers.append(obj)
            for w in workers:
                try:
                    if w.isRunning():
                        fn = getattr(w, "stop", None) or getattr(w, "cancel", None)
                        if callable(fn):
                            fn()
                except Exception:
                    pass
            deadline = time.monotonic() + 5.0
            while any(_w_running(w) for w in workers):
                if time.monotonic() >= deadline:
                    res = {"ok": False, "timed_out": True,
                           "names": [type(w).__name__ for w in workers
                                     if _w_running(w)]}
                    self._last_rebuild_result = res
                    action = self._ask_rebuild_timeout(res)
                    if action == "retry":
                        deadline = time.monotonic() + 5.0
                        continue
                    try:
                        chip = getattr(old, "status_chip", None)
                        if chip is not None:
                            chip.setText(t("重建已取消：后台任务仍在运行",
                                           "Rebuild cancelled: background tasks still running"))
                    except Exception:
                        pass
                    return False
                try:
                    from PySide6.QtWidgets import QApplication
                    app = QApplication.instance()
                except Exception:
                    app = None
                if app is not None:
                    app.processEvents()
                time.sleep(0.02)
            self._last_rebuild_result = {"ok": True, "names": []}
        from .main_window import MainWindow
        from .window_registry import get_window_registry
        get_window_registry().close_all(owner=old)
        try:
            new = MainWindow(old.lib, old.assets)
        except Exception as exc:
            try:
                if ctl is not None and callable(getattr(ctl, "cancel_rebuild", None)):
                    ctl.cancel_rebuild()
            except Exception:
                pass
            try:
                old.setEnabled(True)
            except Exception:
                pass
            try:
                chip = getattr(old, "status_chip", None)
                if chip is not None:
                    chip.setText(t(f"重建失败：{exc}", f"Rebuild failed: {exc}"))
            except Exception:
                pass
            self._last_rebuild_result = {"ok": False, "reason": f"build_failed: {exc}"}
            return False
        new.show()
        new.switch_to("settings")
        old.hide()
        old.deleteLater()
        # 旧 MainWindow 持有的隐藏窗口引用也释放（P1-17）
        try:
            old._help_dlg = None
        except Exception:
            pass
        self._last_rebuild_result = {"ok": True, "names": []}
        return True

    def _save_lang(self, idx: int):
        lang = "en" if idx == 1 else "zh"
        if lang == self.lib.get_setting("lang", "zh"):
            return
        self.lib.set_setting("lang", lang)
        from .. import i18n
        i18n.set_lang(lang)
        # P1-1: Qt 标准按钮翻译随语言即时安装/移除, 再重建窗口
        from PySide6.QtWidgets import QApplication
        from ..qt_i18n import apply_qt_translator
        apply_qt_translator(QApplication.instance(), lang)
        self._rebuild_window()

    def _save_theme(self, idx: int):
        mode = {0: "system", 1: "light", 2: "dark"}[idx]
        if mode == self.lib.get_setting("theme", "system"):
            return
        self.lib.set_setting("theme", mode)
        # 立即生效: 应用主题后整窗重建(内联样式在窗口构建时求值新色)
        from PySide6.QtWidgets import QApplication
        theme.apply_theme(QApplication.instance(), mode)
        self._rebuild_window()

    def _country_changed(self, *_):
        cid = self.region_combo.currentData()
        tree = regions.build_tree()
        country = next((c for c in tree["countries"] if c["id"] == cid), None)
        self.sub_combo.blockSignals(True)
        self.sub_combo.clear()
        has_subs = bool(country and country["subs"])
        # B5(规格 11.2): 没有省级子项(全球/无省国家)时隐藏空下拉框
        self.sub_combo.setVisible(has_subs)
        if has_subs:
            self.sub_combo.addItem(
                t(f"整个{country['name']}", f"All of {country['name']}"),
                country["id"])
            for s in country["subs"]:
                self.sub_combo.addItem(s["name"], s["id"])
            self.sub_combo.setEnabled(True)
        else:
            self.sub_combo.setEnabled(False)
        self.sub_combo.blockSignals(False)
        self._save_region()

    def _save_region(self):
        # 省级选择优先(识别先验更准); 无省国家存国家码
        if self.sub_combo.isEnabled() and self.sub_combo.currentData():
            rid = self.sub_combo.currentData()
        else:
            rid = self.region_combo.currentData() or "GLOBAL"
        self.lib.set_setting("default_region", rid)

    def _save_sens(self, idx: int):
        conf = {0: "0.35", 1: "0.25", 2: "0.15"}[idx]
        self.lib.set_setting("detect_conf", conf)

    def _save_engine(self, idx: int):
        engine = {0: "maplibre_free", 1: "amap"}[idx]
        if engine != self.lib.get_setting("map_engine", "maplibre_free"):
            self.lib.set_setting("map_engine", engine)
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(
                self, t("地图引擎已切换", "Map engine changed"),
                t("已切换地图引擎，重新打开地图页（或重启鸟迹）后生效。",
                  "Engine switched. Reopen the map page (or restart BirdTrace) "
                  "to apply."))

    def _save_amap_key(self):
        txt = self.key_edit.text().strip()
        if not txt:
            return          # 留空=保持现状(内置或已存Key), 不清空
        self.lib.set_setting("amap_key", txt)
        self.key_edit.clear()
        self.key_edit.setPlaceholderText(
            t("已保存自填Key（不显示）——留空保持，输入新值替换",
              "A custom key is saved (hidden) — leave blank to keep, "
              "type to replace"))

    def _cred_saved_placeholder(self) -> str:
        """三格(JS Key / 安全密钥 / Account ID)统一成功态占位文案。"""
        return t("已保存（不显示）——留空保持，输入新值替换",
                 "Saved (hidden) — leave blank to keep, type to replace")

    # ---- 同步到云端(静态站, Cloudflare Pages) ----
    def _save_site_title(self):
        self.lib.set_setting("site_title", self.site_title_edit.text().strip())

    def _save_site_bio(self):
        self.lib.set_setting("site_bio", self.site_bio_edit.toPlainText())

    def _save_site_url(self):
        self.lib.set_setting(
            "site_url", self.site_url_edit.text().strip().rstrip("/"))

    def _save_cf_account(self):
        from ..core import site_sync
        txt = self.cf_acc_edit.text().strip()
        if not txt:
            return True     # 留空=保持现状(内置或已存), 不清空
        try:
            site_sync.save_account(self.lib, txt)
        except Exception:   # noqa: BLE001 — 写库失败: 不显示成功, 保留输入
            return False
        self.cf_acc_edit.clear()
        self.cf_acc_edit.setPlaceholderText(self._cred_saved_placeholder())
        return True

    def _save_cf_token(self):
        from ..core import site_sync
        txt = self.cf_tok_edit.text().strip()
        if not txt:
            return True     # 留空=保持现状, 不清空
        try:
            site_sync.save_token(self.lib, txt)
        except Exception:   # noqa: BLE001 — 写库失败: 不显示成功, 保留输入
            return False
        self.cf_tok_edit.clear()
        self.cf_tok_edit.setPlaceholderText(self._cred_saved_placeholder())
        return True

    def _save_cf_project(self):
        from ..core import site_sync
        from PySide6.QtWidgets import QMessageBox
        try:
            site_sync.save_project(self.lib, self.cf_proj_edit.text())
        except site_sync.SyncError as e:
            QMessageBox.warning(self, t("项目名不合法", "Invalid project name"),
                                str(e))
            self.cf_proj_edit.setText(
                self.lib.get_setting("cf_pages_project", "") or "birdtrace")
            return False
        except Exception as e:  # noqa: BLE001 — 写库异常: 保留输入, 不假成功
            QMessageBox.warning(
                self, t("项目名保存失败", "Could not save project name"),
                t(f"项目名未保存：{e}", f"Project name was not saved: {e}"))
            return False
        return True

    def _cf_check_connection(self):
        from ..core import site_sync
        # 先把没失焦的输入落库(editingFinished在点按钮时可能还没触发)
        # 保存失败时绝不能用旧凭据继续检查连接（要先明确提示保存失败）。
        acc_saved = self._save_cf_account()
        tok_saved = self._save_cf_token()
        if not acc_saved or not tok_saved:
            self.cf_status.setText(
                "✗ " + t("凭据保存失败，未检查连接",
                         "Could not save credentials; connection not checked"))
            return
        try:
            site_sync.save_project(self.lib, self.cf_proj_edit.text())
        except site_sync.SyncError as e:
            self.cf_status.setText(f"✗ {e}")
            return
        except Exception as e:  # noqa: BLE001 — 写库异常
            self.cf_status.setText(
                "✗ " + t(f"项目名保存失败：{e}",
                         f"Could not save project name: {e}"))
            return
        try:
            ok, msg = site_sync.connection_status(self.lib)
        except Exception as e:  # noqa: BLE001 — 未预期异常也别让界面崩
            ok, msg = False, str(e)
        self.cf_status.setText(("✓ " if ok else "✗ ") + msg)

    # ---- 数据与更新(WP-G3) ----
    def _refresh_data_version(self):
        """当前数据版本与生成日期: 已应用的远端数据包清单(data_update/
        applied.json)优先, 没有则显示内置清单。"""
        from ..core import data_pack
        m = None
        if self.lib.get_setting("data_version_applied", ""):
            ap = self.lib.root / "data_update" / "applied.json"
            try:
                m = json.loads(ap.read_text(encoding="utf-8"))
            except Exception:
                m = None
        if m is None:
            m = data_pack.builtin_manifest(self.assets_data)
        ver = str(m.get("data_version") or "未知")  # i18n:ok(数据兜底值)
        # 仅显示层翻译哨兵值; ver 本身仍是数据值, 不回传 data_pack
        shown = t("未知", "Unknown") if ver == "未知" else ver  # i18n:ok(比对哨兵)
        built = (str(m.get("built_at") or "")[:10]).strip()
        self.data_ver_label.setText(f"{shown}（{built}）" if built else shown)

    def _set_dp_busy(self, busy: bool):
        self.data_check_btn.setEnabled(not busy)

    def _make_dp_worker(self, mode, remote=None):
        w = _DataPackWorker(self.lib, self.assets_data)
        w.mode = mode
        w.remote = remote
        self._dp_worker = w
        return w

    def _toggle_data_auto(self, on: bool):
        self.lib.set_setting("data_auto_check", "1" if on else "0")

    def _save_data_url(self):
        txt = self.data_url_edit.text().strip().rstrip("/")
        if txt == self.lib.get_setting("data_update_url", "").rstrip("/"):
            return
        self.lib.set_setting("data_update_url", txt)

    def _check_data_update(self):
        """检查更新(后台线程拉远端清单): 无更新/有更新/连不上/清单损坏
        四种结果各有各的人话提示, 不弹堆栈。"""
        if self._host_tasks_blocked():
            return
        if self._dp_worker is not None and self._dp_worker.isRunning():
            return
        self._set_dp_busy(True)
        w = self._make_dp_worker("check")
        w.finished_work.connect(self._data_check_done)
        w.finished.connect(w.deleteLater)
        w.start()

    def _data_check_done(self, kind, payload):
        from PySide6.QtWidgets import QMessageBox
        from ..core import data_pack
        self._set_dp_busy(False)
        if kind == "error":
            QMessageBox.warning(self, t("检查更新", "Check for updates"),
                                str(payload))
            return
        builtin = data_pack.builtin_manifest(self.assets_data)
        if not data_pack.has_update(
                payload, builtin,
                self.lib.get_setting("data_version_applied", "")):
            cur = (self.lib.get_setting("data_version_applied", "")
                   or str(builtin.get("data_version") or "未知"))  # i18n:ok(数据兜底值)
            # 仅显示层翻译哨兵值; cur 本身仍是数据值 (同 _refresh_data_version)
            shown = t("未知", "Unknown") if cur == "未知" else cur  # i18n:ok(比对哨兵)
            QMessageBox.information(
                self, t("检查更新", "Check for updates"),
                t(f"已是最新（当前 {shown}）。", f"Up to date (current {shown})."))
            return
        # 有更新 → 弹对话框列出版本/日期/说明/包含文件, 「更新」进下载
        remote = payload
        ver = str(remote.get("data_version") or "")
        built = (str(remote.get("built_at") or "")[:10]).strip()
        notes = str(remote.get("notes") or "")
        files = remote.get("files") or []
        names = [str(f.get("path") or "") for f in files]
        flist = "\n".join(f"· {n}" for n in names[:12])
        if len(names) > 12:
            flist += t(f"\n… 共 {len(names)} 个文件",
                       f"\n… {len(names)} files in total")
        r = QMessageBox.question(
            self, t("有新版本数据包", "New data pack available"),
            t(f"数据包 {ver}（{built}）\n说明：{notes}\n\n包含文件：\n{flist}"
              f"\n\n下载并暂存后重启鸟迹生效。现在更新吗？",
              f"Data pack {ver} ({built})\nNotes: {notes}\n\nFiles:\n{flist}"
              f"\n\nIt installs after a restart. Update now?"),
            QMessageBox.Yes | QMessageBox.No,
            defaultButton=QMessageBox.No)
        if r == QMessageBox.Yes:
            self._start_data_download(remote)

    def _start_data_download(self, remote):
        """下载(进度框可取消)→ 暂存到 <图库>/data_update/pending/。"""
        if self._host_tasks_blocked():
            return
        self._dp_progress = QProgressDialog(
            t("正在下载数据包…", "Downloading data pack…"),
            t("取消", "Cancel"), 0, 100, self)
        self._dp_progress.setWindowTitle(t("更新数据", "Update data"))
        self._dp_progress.setMinimumDuration(0)
        self._dp_progress.setWindowModality(Qt.WindowModal)
        self._dp_progress.setMinimumWidth(360)
        self._dp_progress.show()
        self._set_dp_busy(True)
        w = self._make_dp_worker("download", remote)
        w.progress.connect(self._data_download_progress)
        w.finished_work.connect(self._data_download_done)
        w.finished.connect(w.deleteLater)
        w.start()

    def _data_download_progress(self, cur, total):
        dlg = self._dp_progress
        if dlg is None:
            return
        if total > 0:
            dlg.setRange(0, 100)
            dlg.setValue(min(100, int(cur * 100 / total)))
        else:
            dlg.setRange(0, 0)   # 总量未知: 忙碌指示
        dlg.setLabelText(t(f"正在下载数据包… {cur / 1048576:.1f} MB",
                           f"Downloading data pack… {cur / 1048576:.1f} MB"))
        if dlg.wasCanceled() and self._dp_worker is not None:
            self._dp_worker.cancel()

    def _data_download_done(self, kind, payload):
        from PySide6.QtWidgets import QMessageBox
        if self._dp_progress is not None:
            self._dp_progress.close()
            self._dp_progress = None
        cancelled = (self._dp_worker is not None and self._dp_worker._cancel)
        self._dp_worker = None
        self._set_dp_busy(False)
        if kind == "error":
            if not cancelled:   # 用户主动取消: 静默关框即可
                QMessageBox.warning(self, t("更新数据", "Update data"),
                                    str(payload))
            return
        if not payload.get("accepted"):
            QMessageBox.warning(
                self, t("更新数据", "Update data"),
                t("这个数据包里没有可安装的数据文件。",
                  "This data pack contains no installable data files."))
            return
        QMessageBox.information(
            self, t("数据已准备好", "Data is ready"),
            t("数据已准备好，重启鸟迹后生效。",
              "The data pack is staged and installs the next time you "
              "start BirdTrace."))

    def _restore_builtin(self):
        """恢复内置数据：按出厂快照校验并恢复全部受影响文件（事务化）。"""
        if self._host_tasks_blocked():
            return
        from PySide6.QtWidgets import QMessageBox
        from ..core import data_pack
        r = QMessageBox.question(
            self, t("恢复内置数据", "Restore built-in data"),
            t("按内置出厂快照（版本 + 逐文件 sha256）校验并恢复所有与出厂"
              "不一致的数据文件？恢复前会自动备份当前数据，中途失败会回滚；"
              "重启鸟迹后生效。",
              "Verify against the built-in factory snapshot (version + "
              "per-file sha256) and restore every file that differs from "
              "the factory state? Current data is backed up first and "
              "failures roll back. Takes effect after restarting "
              "BirdTrace."),
            QMessageBox.Yes | QMessageBox.No, defaultButton=QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        try:
            out = data_pack.restore_builtin(self.assets_data, self.lib)
        except data_pack.DataPackError as e:
            QMessageBox.warning(
                self, t("恢复内置数据", "Restore built-in data"), str(e))
            return
        # 鸟种表回刷内置中文名/濒危等级(下次启动 fill_species 重刷)
        self.lib.set_setting("species_data_version", "")
        QMessageBox.information(
            self, t("已恢复内置数据", "Built-in data restored"),
            t(f"已恢复到出厂快照（{out.get('data_version', '')}），"
              f"写入 {out.get('restored', 0)} 个文件；重启鸟迹后生效。",
              f"Restored to factory snapshot "
              f"({out.get('data_version', '')}), "
              f"{out.get('restored', 0)} file(s) written; takes effect after "
              "restarting BirdTrace."))

    # ---- BT-DB-005 (B6): 完整性检查/诊断明细/导出/需人工处理项 ----
    def _refresh_needs_attention(self):
        try:
            items = load_needs_attention(self.lib)
        except Exception as exc:  # noqa: BLE001
            items = [{"_source": "error", "message": str(exc)}]
        if items:
            self.needs_attention_label.setText(t(
                f"需人工处理项：{len(items)} 项（点击「查看明细 / 恢复报告 / "
                "外键异常」查看，可导出诊断报告）",
                f"Needs attention: {len(items)} item(s) (open View details / "
                "recovery & FK reports, or export diagnostics)"))
        else:
            self.needs_attention_label.setText(t(
                "需人工处理项：0 项", "Needs attention: 0 item(s)"))
        return items

    def _run_integrity_check(self):
        if self._host_tasks_blocked():
            return
        if self._integrity_worker is not None \
                and self._integrity_worker.isRunning():
            return
        self.integrity_btn.setEnabled(False)
        self.integrity_label.setText(t("正在检查…", "Checking…"))
        self._integrity_worker = _IntegrityWorker(self.lib.root, self)
        self._integrity_worker.finished_check.connect(self._on_integrity_done)
        self._integrity_worker.finished.connect(
            self._integrity_worker.deleteLater)
        self._integrity_worker.start()

    def _on_integrity_done(self, result):
        self.integrity_btn.setEnabled(True)
        self._last_integrity = result
        self.apply_integrity_result(result)

    def apply_integrity_result(self, result: dict):
        lvl = result.get("level")
        name = {"ok": t("通过", "Passed"),
                "warning": t("警告", "Warning"),
                "error": t("严重", "Critical")}.get(lvl, str(lvl))
        summary = result.get("summary") or ""
        fk = result.get("fk") or {}
        fk_n = (fk.get("summary") or {}).get("total", 0) if fk.get("ok") else 0
        self.integrity_label.setText(
            f"{name} — {summary}"
            + (t(f"（外键孤立记录 {fk_n} 条，只报告）",
                 f" ({fk_n} FK orphan row(s), report only)") if fk_n else ""))
        self._refresh_needs_attention()

    def _show_db_diagnostics(self):
        dlg = DbDiagnosticsDialog(self.lib, self)
        self._diag_dialog = dlg
        dlg.exec()

    def _export_db_diagnostics(self):
        from PySide6.QtWidgets import QMessageBox
        default = Path(self.lib.root) / (
            f"birdtrace_diagnostics_{time.strftime('%Y%m%d-%H%M%S')}.json")
        path, _ = QFileDialog.getSaveFileName(
            self, t("导出诊断报告", "Export diagnostics"), str(default),
            "JSON (*.json)")
        if not path:
            return
        try:
            out = export_diagnostics_report(self.lib, path, lib=self.lib)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, t("导出失败", "Export failed"),
                                str(exc))
            return
        QMessageBox.information(
            self, t("已导出", "Exported"),
            t(f"诊断报告已导出到：\n{out}", f"Diagnostics exported to:\n{out}"))

    # ---- 迁徙缓存 ----
    def _refresh_mig_size(self):
        root = self.lib.root / "migration"
        total = 0
        if root.is_dir():
            for f in root.rglob("*"):
                try:
                    if f.is_file():
                        total += f.stat().st_size
                except OSError:
                    pass
        mb = total / 1048576
        self.mig_label.setText(
            t(f"已缓存 {mb:.0f} MB", f"{mb:.0f} MB cached"))

    def _clear_migration(self):
        from PySide6.QtWidgets import QMessageBox
        import shutil
        if QMessageBox.question(
                self, t("清除迁徙缓存", "Clear migration cache"),
                t("清除迁徙地图已下载的全部鸟种数据？",
                  "Delete all species data downloaded by the migration map?"),
                defaultButton=QMessageBox.No) != QMessageBox.Yes:
            return
        shutil.rmtree(self.lib.root / "migration", ignore_errors=True)
        self._refresh_mig_size()

    def _save_js_key(self):
        k = self.jskey_edit.text().strip()
        s = self.jssec_edit.text().strip()
        if not k and not s:
            return True     # 留空=保持现状(内置或已存)
        # 写库失败时回滚已写入的项并保留全部输入, 不显示成功态
        old = {"map_js_key": self.lib.get_setting("map_js_key", ""),
               "map_js_secret": self.lib.get_setting("map_js_secret", "")}
        written: list[str] = []
        try:
            if k:
                self.lib.set_setting("map_js_key", k)
                written.append("map_js_key")
            if s:
                self.lib.set_setting("map_js_secret", s)
                written.append("map_js_secret")
        except Exception:   # noqa: BLE001
            for key in reversed(written):
                try:
                    self.lib.set_setting(key, old.get(key, ""))
                except Exception:   # noqa: BLE001
                    pass
            return False
        if k:
            self.jskey_edit.clear()
            self.jskey_edit.setPlaceholderText(
                self._cred_saved_placeholder())
        if s:
            self.jssec_edit.clear()
            self.jssec_edit.setPlaceholderText(
                self._cred_saved_placeholder())
        return True

    def _retry_video_thumbs(self):
        from PySide6.QtWidgets import QMessageBox
        ctl = getattr(self.win, "_ctl", None) if self.win else None
        if ctl is None or not hasattr(ctl, "queue_video_thumb_retry"):
            QMessageBox.information(
                self, t("视频缩略图", "Video thumbnails"),
                t("当前窗口不支持视频缩略图重试。",
                  "Video thumbnail retry is unavailable."))
            return
        n = ctl.queue_video_thumb_retry()
        QMessageBox.information(
            self, t("视频缩略图", "Video thumbnails"),
            t(f"已重新加入队列：{n} 个视频。", f"Queued {n} video(s)."))

    def _backup_now(self):
        dst = self.lib.maybe_backup(force=True)
        self.bk_label.setText(self.lib.last_backup_info())
        from PySide6.QtWidgets import QMessageBox
        if dst:
            QMessageBox.information(
                self, t("备份完成", "Backup done"),
                t(f"已备份到：\n{dst}", f"Backed up to:\n{dst}"))
        else:
            # B1 DB-003: 手动备份失败必须有明确提示（不再静默）
            QMessageBox.warning(
                self, t("备份失败", "Backup failed"),
                t("数据库备份失败：请检查磁盘空间、库目录 backups/ 权限或文件占用后重试。",
                  "Database backup failed: check free disk space, write permission "
                  "on backups/ or file locks and retry."))

    def _open_lib(self):
        import subprocess
        subprocess.Popen(["explorer", str(self.lib.root)])
