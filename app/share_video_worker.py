# -*- coding: utf-8 -*-
"""分享视频无界面 worker(冻结包/源码命令行入口)。

入口:
  源码态  python -X utf8 -B -m app.main --share-video-worker --out out.mp4 a.webp ...
  冻结态  鸟迹BirdTrace.exe --share-video-worker --out out.mp4 a.webp ...
  富素材  在 --out 前加 --materials-json spec.json(含鸟种/日期/top_species)

不创建任何窗口/控件: 只建 offscreen 平台的 QGuiApplication(QFontDatabase
与 QPainter 画字需要 QGuiApplication, 纯 QCoreApplication 会加载字体失败),
随后显式加载 Windows 系统中文字体(Qt 6.12 不再随包附带字体, offscreen 也
不会自动加载系统字体, 不加载则中文全部画成方框), 再调用
ShareVideoEncoder.start() 完成编码; 结束后在 stdout 打印一行
结果 JSON: {"ok": bool, "path": str, "sent": int, "total": int, "message": str}
退出码: 0=成功, 1=失败。
"""
from __future__ import annotations

import argparse
import json
import os
import sys


def _force_utf8_stdout() -> None:
    stream = getattr(sys, "stdout", None)
    if stream is None:
        return
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def _emit(obj: dict) -> None:
    """输出一行结果 JSON(冻结 windowed exe 的 stdout 可能为 None, 退回 fd 1)。"""
    line = json.dumps(obj, ensure_ascii=False) + "\n"
    stream = getattr(sys, "stdout", None)
    if stream is None:
        try:
            os.write(1, line.encode("utf-8", errors="replace"))
            return
        except OSError:
            return
    try:
        stream.write(line)
        stream.flush()
    except UnicodeEncodeError:
        stream.write(json.dumps(obj, ensure_ascii=True) + "\n")
        stream.flush()


_SYSTEM_FONT_FILES = (
    "msyh.ttc",       # Microsoft YaHei / Microsoft YaHei UI
    "msyhbd.ttc",     # Microsoft YaHei Bold
    "simhei.ttf",     # SimHei
    "simsun.ttc",     # SimSun / NSimSun
)


def _system_font_paths() -> list[str]:
    """返回存在的系统字体候选文件路径(按 Windows 路径规则去重保序)。"""
    dirs: list[str] = []
    seen_dirs: set[str] = set()
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") \
        or "C:/Windows"
    for d in ("C:/Windows/Fonts", os.path.join(windir, "Fonts")):
        if not os.path.isdir(d):
            continue
        key = os.path.normcase(os.path.abspath(d))
        if key in seen_dirs:
            continue
        seen_dirs.add(key)
        dirs.append(d)
    out: list[str] = []
    seen_files: set[str] = set()
    for d in dirs:
        for name in _SYSTEM_FONT_FILES:
            p = os.path.join(d, name)
            if not os.path.isfile(p):
                continue
            key = os.path.normcase(os.path.abspath(p))
            if key in seen_files:
                continue
            seen_files.add(key)
            out.append(p)
    return out


def _load_system_fonts() -> list[str]:
    """显式加载 Windows 系统字体, 返回加载成功的字体家族名列表。

    Qt 6.12 不再随包附带字体, offscreen 平台也不会自动使用系统字体;
    不加载时 QFontDatabase.families() 为空, QPainter 把中文全部画成方框。
    加载 msyh.ttc 后会注册 "Microsoft YaHei"/"Microsoft YaHei UI",
    与 sharecard._font() 的候选字体族匹配。
    """
    try:
        from PySide6.QtGui import QFontDatabase
    except Exception:
        return []
    families: list[str] = []
    for path in _system_font_paths():
        try:
            font_id = QFontDatabase.addApplicationFont(path)
        except Exception:
            continue
        if font_id < 0:
            continue
        try:
            fams = QFontDatabase.applicationFontFamilies(font_id)
        except Exception:
            fams = []
        for fam in fams:
            name = str(fam or "").strip()
            if name and name not in families:
                families.append(name)
    return families


def make_materials(paths: list[str]) -> list[dict]:
    """由照片路径直接构造阶段1素材行(纯照片无鸟种/无日期)。"""
    return [
        {
            "photo_id": i,
            "path": str(p),
            "taken_at": "",
            "eff_code": "",
            "cn": "",
            "en": "",
            "sci": "",
            "species_displayable": False,
        }
        for i, p in enumerate(paths, 1)
    ]


def _top_species_from_materials(materials: list[dict],
                                limit: int = 3) -> list[dict]:
    """与 Library.share_video_top_species 同口径: 统计可展示鸟种出现照片数,
    数量降序、同数按首次出现顺序, 取前 limit 个。

    返回每项: {"code", "cn", "en", "sci", "count"}。
    """
    counts: dict[str, dict] = {}
    order: list[str] = []
    for m in materials or []:
        if not m.get("species_displayable"):
            continue
        code = str(m.get("eff_code") or "")
        if not code:
            continue
        if code not in counts:
            counts[code] = {
                "code": code,
                "cn": str(m.get("cn") or ""),
                "en": str(m.get("en") or ""),
                "sci": str(m.get("sci") or ""),
                "count": 0,
            }
            order.append(code)
        counts[code]["count"] += 1
    order.sort(key=lambda c: -counts[c]["count"])
    return [counts[c] for c in order[:max(0, int(limit))]]


def _normalize_material(raw, index: int) -> dict:
    """校验并补全单条素材行(字段口径与 share_video_materials 一致)。"""
    if not isinstance(raw, dict):
        raise ValueError(f"第 {index} 个素材不是对象")  # i18n:ok
    path = str(raw.get("path") or "").strip()
    if not path:
        raise ValueError(f"第 {index} 个素材缺少 path")  # i18n:ok
    try:
        photo_id = int(raw.get("photo_id", index))
    except (TypeError, ValueError):
        photo_id = index
    return {
        "photo_id": photo_id,
        "path": path,
        "taken_at": str(raw.get("taken_at") or ""),
        "eff_code": str(raw.get("eff_code") or ""),
        "cn": str(raw.get("cn") or ""),
        "en": str(raw.get("en") or ""),
        "sci": str(raw.get("sci") or ""),
        "species_displayable": bool(raw.get("species_displayable")),
    }


def _load_materials_json(path: str) -> tuple[list[dict], list[dict] | None, str | None]:
    """读取富素材 JSON(演示/测试用): 顶层可为素材列表, 或
    {"materials": [...], "top_species": [...], "title": "..."}。
    """
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    top_species: list[dict] | None = None
    title: str | None = None
    if isinstance(data, dict):
        raw_mats = data.get("materials")
        if "top_species" in data and data.get("top_species") is not None:
            raw_top = data.get("top_species")
            if not isinstance(raw_top, list):
                raise ValueError("top_species 必须是列表")  # i18n:ok
            top_species = [dict(t or {}) for t in raw_top]
        if data.get("title"):
            title = str(data.get("title"))
    else:
        raw_mats = data
    if not isinstance(raw_mats, list):
        raise ValueError("materials 必须是列表")  # i18n:ok
    mats = [_normalize_material(m, i) for i, m in enumerate(raw_mats, 1)]
    if not mats:
        raise ValueError("没有可用的照片素材")  # i18n:ok
    return mats, top_species, title


def run_worker(argv: list[str] | None = None) -> int:
    _force_utf8_stdout()
    ap = argparse.ArgumentParser(prog="鸟迹BirdTrace --share-video-worker")  # i18n:ok
    ap.add_argument("--out", required=True, help="输出 mp4 路径")  # i18n:ok
    ap.add_argument("--materials-json", default=None,
                    help="素材列表 JSON 文件(含鸟种/日期等字段; 省略时按 photos 构造纯照片素材)")  # i18n:ok
    ap.add_argument("photos", nargs="*", help="照片路径(至少 1 张)")  # i18n:ok
    args = ap.parse_args(list(argv) if argv is not None else None)

    def fail(message: str, *, sent: int = 0, total: int = 0) -> int:
        _emit({"ok": False, "path": "", "sent": int(sent),
               "total": int(total), "message": str(message)})
        return 1

    if not args.materials_json and not args.photos:
        return fail("没有可用的照片素材")  # i18n:ok
    if not str(args.out).strip():
        return fail("输出路径为空")  # i18n:ok
    if args.materials_json:
        try:
            materials, top_species, title = _load_materials_json(
                str(args.materials_json))
        except Exception as e:
            return fail(f"素材 JSON 读取失败: {type(e).__name__}: {e}")  # i18n:ok
    else:
        materials = make_materials(list(args.photos))
        top_species = None
        title = None
    if top_species is None:
        top_species = _top_species_from_materials(materials, limit=3)

    # 合成要画文字(字体库依赖 QGuiApplication); offscreen 平台无窗口/无显示器。
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PySide6.QtGui import QGuiApplication
        from .core.share_video import ShareVideoEncoder
    except Exception as e:
        return fail(f"视频编码器不可用: {type(e).__name__}: {e}",  # i18n:ok
                    total=len(materials))

    app = QGuiApplication.instance()
    if app is None:
        app = QGuiApplication(["birdtrace-share-video-worker"])
    # Qt 6.12 不随包带字体/offscreen 不自动加载系统字体: 显式加载中文字体。
    _load_system_fonts()
    enc = ShareVideoEncoder()
    outcome = {"done": False, "ok": False, "path": "", "sent": 0,
               "total": 0, "message": ""}

    def _collect(ok: bool, path: str, message: str) -> None:
        if outcome["done"]:
            return
        last = dict(getattr(enc, "last_result", {}) or {})
        outcome.update({
            "done": True,
            "ok": bool(ok),
            "path": str(path or last.get("path") or ""),
            "sent": int(last.get("sent") or 0),
            "total": int(last.get("total") or 0),
            "message": str(message or last.get("message") or ""),
        })
        try:
            app.quit()
        except Exception:
            pass

    def _on_finished(path: str) -> None:
        _collect(True, path, "")

    def _on_error(msg: str) -> None:
        _collect(False, "", msg)

    def _on_cancelled() -> None:
        _collect(False, "", "已取消")  # i18n:ok

    enc.finished.connect(_on_finished)
    enc.error.connect(_on_error)
    enc.cancelled.connect(_on_cancelled)
    try:
        started = bool(enc.start(materials, str(args.out),
                                 top_species=top_species, title=title))
    except Exception as e:
        return fail(f"编码器启动失败: {type(e).__name__}: {e}",  # i18n:ok
                    total=len(materials))
    if not started and not outcome["done"]:
        return fail("编码器启动失败", total=len(materials))  # i18n:ok
    if started and not outcome["done"]:
        app.exec()
    try:
        enc.wait(3000)
    except Exception:
        pass
    _emit({
        "ok": bool(outcome["ok"]),
        "path": str(outcome["path"]),
        "sent": int(outcome["sent"]),
        "total": int(outcome["total"]),
        "message": str(outcome["message"]),
    })
    return 0 if outcome["ok"] else 1


if __name__ == "__main__":
    sys.exit(run_worker())
