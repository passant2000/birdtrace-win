# -*- coding: utf-8 -*-
"""R2 UI 专项测试（真实 Qt 平台，本地运行）:
全未知 code / 已知+未知混合 / 未知 major / 正常完整回填 / 多张混合导入，
验证 ImportPage._import_done 的状态文案、查看入口与详情内容；
不改变任何产品行为，不跑模型。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        FAILED["v"] = True


def make_jpg(path: Path, color):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (320, 240), color).save(path, "JPEG", quality=90)
    return path


def add_species(lib, *codes):
    for c in codes:
        lib.conn.execute(
            "INSERT OR IGNORE INTO species(code,cn,en) VALUES(?,?,?)",
            (c, c, c))
    lib.conn.commit()


def write_sidecar(folder: Path, entries: dict, fmt="birdtrace-sidecar/1"):
    p = folder / ".birdtrace.json"
    p.write_text(json.dumps({"format": fmt, "app": "BirdTrace Test",
                             "photos": entries}, ensure_ascii=False),
                 encoding="utf-8")
    return p


def settle(app):
    from PySide6.QtCore import QThreadPool
    QThreadPool.globalInstance().waitForDone(3000)
    for _ in range(8):
        app.processEvents()


def make_page(app, lib, base: Path, tag: str):
    from PySide6.QtCore import QObject, Signal
    from app.ui.import_page import ImportPage

    class FakeWin(QObject):
        library_changed = Signal()

        def __init__(self):
            super().__init__()
            self._ctl = None
            self.recognition_starts = 0
            self._import_progress_tick = None

        def start_recognition(self):
            self.recognition_starts += 1

    win = FakeWin()
    page = ImportPage(lib, PROJ / "assets", win)
    page.show()
    app.processEvents()
    return page, win


def run_scenario(app, base: Path, tag: str, files_spec, sidecar_builder,
                 fmt="birdtrace-sidecar/1"):
    """files_spec: list of (name, color); sidecar_builder(hashes)->entries."""
    from app.db import Library
    from app.core.importer import import_files
    import app.media as media
    i18n = __import__("app.i18n", fromlist=["i18n"])
    i18n.set_lang("zh")
    lib = Library(base / f"r2ui_{tag}_lib")
    add_species(lib, "KNOWN1", "KNOWN2")
    folder = base / f"r2ui_{tag}_src"
    folder.mkdir(parents=True)
    paths = []
    hashes = {}
    for name, color in files_spec:
        p = make_jpg(folder / name, color)
        paths.append(p)
        hashes[name] = media.file_hash(p)
    scp = write_sidecar(folder, sidecar_builder(hashes), fmt=fmt)
    sc_before = scp.read_bytes()
    stats = import_files(lib, paths, mode="ref", region_id="GLOBAL",
                         auto_spot=False)
    page, win = make_page(app, lib, base, tag)
    try:
        page._import_done(stats)
        app.processEvents()
        status = page.status.text()
        details = page._sidecar_details_text(stats)
        btn = page.sidecar_btn
        return {
            "lib": lib, "folder": folder, "scp": scp, "sc_before": sc_before,
            "stats": stats, "status": status, "details": details,
            "btn": btn, "page": page, "win": win,
        }
    except Exception:
        try:
            page.close()
            page.deleteLater()
            lib.close()
        except Exception:
            pass
        raise


def close_result(res):
    try:
        res["page"].close()
        res["page"].deleteLater()
    finally:
        res["lib"].close()


def test_r2_ui(app, base: Path):
    print("\n[R2-UI] ImportPage 显示 Sidecar 失败/部分回填与查看入口")
    import app.ui.import_page as ipage
    from app.i18n import lang
    orig_lang = lang()
    try:
        # 1) 全未知 species code → 失败提示 + 查看入口显示未识别代码与原因
        res = run_scenario(
            app, base, "unknown",
            [("u.jpg", (10, 40, 80))],
            lambda hs: {hs["u.jpg"]: {"file": "u.jpg", "records": [
                {"code": "FUTURE_A", "rank": 1, "confidence": 0.9,
                 "source": "sidecar"},
                {"code": "FUTURE_B", "rank": 2, "confidence": 0.8,
                 "source": "sidecar"}]}})
        check("Sidecar 回填失败 1" in res["status"],
              f"R2-UI: 全未知导入状态显示 Sidecar 回填失败数量 ({res['status']})")
        check("Sidecar 部分回填" not in res["status"],
              "R2-UI: 全未知不误报为部分回填")
        check(not res["btn"].isHidden(),
              "R2-UI: 全未知显示 Sidecar 详情查看入口")
        check("FUTURE_A" in res["details"] and "FUTURE_B" in res["details"]
              and "未识别鸟种代码" in res["details"]
              and ("原因" in res["details"] or "species" in res["details"]),
              f"R2-UI: 详情包含未识别代码与原因 ({res['details']})")
        captured = {}
        orig_info = ipage.QMessageBox.information

        def fake_info(*args, **kwargs):
            captured["args"] = args

        ipage.QMessageBox.information = fake_info
        try:
            res["page"]._show_sidecar_details()
        finally:
            ipage.QMessageBox.information = orig_info
        check(captured.get("args")
              and "FUTURE_A" in str(captured["args"])
              and "FUTURE_B" in str(captured["args"]),
              "R2-UI: 点击查看入口展示未识别代码与原因")
        check(res["stats"].get("added") == 1
              and res["stats"].get("failed") == 0,
              "R2-UI: 全未知 Sidecar 不把整批照片导入判失败")
        close_result(res)

        # 2) 已知+未知混合 → 部分回填提示
        res = run_scenario(
            app, base, "mixed",
            [("m.jpg", (30, 70, 110))],
            lambda hs: {hs["m.jpg"]: {"file": "m.jpg", "records": [
                {"code": "UNKNOWN_X", "rank": 1, "confidence": 0.9,
                 "source": "sidecar"},
                {"code": "KNOWN2", "rank": 2, "confidence": 0.8,
                 "source": "sidecar"}]}})
        check("Sidecar 部分回填 1" in res["status"],
              f"R2-UI: 混合导入状态显示部分回填数量 ({res['status']})")
        check("Sidecar 回填失败" not in res["status"],
              "R2-UI: 混合导入不误报完全失败")
        check(not res["btn"].isHidden()
              and "UNKNOWN_X" in res["details"]
              and "跳过 1" in res["details"],
              f"R2-UI: 部分回填详情包含未识别代码/跳过数与原因 ({res['details']})")
        check(res["stats"].get("added") == 1
              and res["stats"].get("failed") == 0
              and len(res["stats"].get("sidecar", {}).get("partial") or []) == 1,
              "R2-UI: 混合 Sidecar 照片成功导入且统计为 partial=1")
        close_result(res)

        # 3) 未知 Sidecar major → 不支持版本提示，原文件保留
        res = run_scenario(
            app, base, "major",
            [("v.jpg", (50, 90, 130))],
            lambda hs: {hs["v.jpg"]: {"file": "v.jpg", "records": [
                {"code": "KNOWN1", "rank": 1, "confidence": 0.9,
                 "source": "sidecar"}]}},
            fmt="birdtrace-sidecar/2")
        check("Sidecar 回填失败 1" in res["status"]
              and "不支持版本 1" in res["status"],
              f"R2-UI: 未知 major 状态显示失败与不支持版本 ({res['status']})")
        check(not res["btn"].isHidden()
              and "Sidecar 不支持版本" in res["details"]
              and "birdtrace-sidecar/2" in res["details"],
              f"R2-UI: 未知 major 详情明确显示不支持版本 ({res['details']})")
        check(res["scp"].read_bytes() == res["sc_before"],
              "R2-UI: 未知 major 原始 Sidecar 文件逐字节保留")
        check(res["stats"].get("added") == 1
              and res["stats"].get("failed") == 0,
              "R2-UI: 未知 major 不阻止照片导入")
        close_result(res)

        # 4) 正常完整回填：不得出现错误提示
        res = run_scenario(
            app, base, "normal",
            [("n.jpg", (70, 110, 150))],
            lambda hs: {hs["n.jpg"]: {"file": "n.jpg", "records": [
                {"code": "KNOWN1", "rank": 1, "confidence": 0.9,
                 "source": "sidecar"}], "rating": 5}})
        check("导入完成" in res["status"]
              and "Sidecar 回填失败" not in res["status"]
              and "Sidecar 部分回填" not in res["status"],
              f"R2-UI: 正常回填无 Sidecar 错误提示 ({res['status']})")
        check(res["btn"].isHidden(),
              "R2-UI: 正常回填隐藏 Sidecar 详情入口")
        check("没有 Sidecar 回填问题" in res["details"],
              "R2-UI: 正常回填详情为空提示")
        check(res["stats"].get("sidecar", {}).get("failed") == []
              and res["stats"].get("sidecar", {}).get("partial") == [],
              "R2-UI: 正常回填 failed/partial 为空")
        close_result(res)

        # 5) 多张照片混合成功/部分/失败：统计正确、整批导入不误报失败
        lib = __import__("app.db", fromlist=["Library"]).Library(
            base / "r2ui_multi_lib")
        add_species(lib, "KNOWN1", "KNOWN2")
        f1 = base / "r2ui_multi_ok"
        f2 = base / "r2ui_multi_bad"
        f1.mkdir(parents=True)
        f2.mkdir(parents=True)
        import app.media as media
        from app.core.importer import import_files
        p1 = make_jpg(f1 / "ok.jpg", (15, 60, 100))
        p2 = make_jpg(f1 / "part.jpg", (35, 80, 120))
        p3 = make_jpg(f1 / "fail.jpg", (55, 100, 140))
        p4 = make_jpg(f2 / "major.jpg", (75, 120, 160))
        write_sidecar(f1, {
            media.file_hash(p1): {"file": "ok.jpg", "records": [
                {"code": "KNOWN1", "rank": 1, "confidence": 0.9,
                 "source": "sidecar"}], "rating": 5},
            media.file_hash(p2): {"file": "part.jpg", "records": [
                {"code": "UNKNOWN_X", "rank": 1, "confidence": 0.9,
                 "source": "sidecar"},
                {"code": "KNOWN2", "rank": 2, "confidence": 0.8,
                 "source": "sidecar"}]},
            media.file_hash(p3): {"file": "fail.jpg", "records": [
                {"code": "FUTURE_Z", "rank": 1, "confidence": 0.9,
                 "source": "sidecar"}]},
        })
        sc_major = write_sidecar(f2, {
            media.file_hash(p4): {"file": "major.jpg", "records": [
                {"code": "KNOWN1", "rank": 1, "confidence": 0.9,
                 "source": "sidecar"}],
            }}, fmt="birdtrace-sidecar/2")
        major_before = sc_major.read_bytes()
        stats = import_files(lib, [p1, p2, p3, p4], mode="ref",
                             region_id="GLOBAL", auto_spot=False)
        page, win = make_page(app, lib, base, "multi")
        try:
            page._import_done(stats)
            app.processEvents()
            txt = page.status.text()
            check(stats.get("added") == 4 and stats.get("failed") == 0,
                  f"R2-UI: 多张混合导入统计 added=4 failed=0 ({stats.get('added')}/{stats.get('failed')})")
            check("新增 4" in txt and "失败 0" not in txt,
                  f"R2-UI: 多张混合状态未把整批导入误报失败 ({txt})")
            check("Sidecar 回填失败 2" in txt and "Sidecar 部分回填 1" in txt,
                  f"R2-UI: 多张混合状态显示失败 2/部分 1 ({txt})")
            check(not page.sidecar_btn.isHidden(),
                  "R2-UI: 多张混合显示 Sidecar 详情入口")
            details = page._sidecar_details_text(stats)
            check("FUTURE_Z" in details and "UNKNOWN_X" in details
                  and "不支持版本" in details,
                  f"R2-UI: 多张混合详情覆盖失败/部分/不支持版本 ({details})")
            check(sc_major.read_bytes() == major_before,
                  "R2-UI: 多张混合未知 major 原文件保留")
        finally:
            page.close()
            page.deleteLater()
            lib.close()
    finally:
        try:
            __import__("app.i18n", fromlist=["i18n"]).set_lang(orig_lang)
        except Exception:
            pass


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication.instance() or QApplication(sys.argv)
    base = Path(tempfile.mkdtemp(prefix="bt_r1r2_ui_"))
    try:
        test_r2_ui(app, base)
    finally:
        settle(app)
        shutil.rmtree(base, ignore_errors=True)
    print("\nR1R2_UI RESULT:", "FAILED" if FAILED["v"] else "PASS")
    return 1 if FAILED["v"] else 0


if __name__ == "__main__":
    sys.exit(main())
