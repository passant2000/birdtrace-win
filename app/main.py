# -*- coding: utf-8 -*-
"""鸟迹 BirdTrace for Windows 入口。

用法: python -m app.main
可选参数: --library <照片库目录>  --no-gpu
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from pathlib import Path

from .i18n import t
from .paths import assets_dir


def _notify_data_message(win, text: str):
    """WP-G3: 数据包提示优先用通知弹窗(WP-TL 的 NotifyPopup); 该模块
    不存在(或调用失败)时退回侧栏状态栏一句话。"""
    try:
        from .ui.notify_popup import NotifyPopup
    except ImportError:
        win.status_chip.setText(text)
        return
    try:
        NotifyPopup.show(win, text)
    except Exception:
        win.status_chip.setText(text)


def _schedule_auto_update_check(win, lib, assets):
    """自动检查更新(G3-3, 设置 data_auto_check 默认关): 启动 15 秒后后台
    查一次远端清单, 有更新只提醒(通知弹窗+侧栏状态栏一句话), 不自动下载;
    查不到(服务没架好/断网)静默, 不打扰用户。"""
    from PySide6.QtCore import QObject, QTimer, Signal

    class _Done(QObject):
        fired = Signal(str)

    sig = _Done()
    sig.fired.connect(lambda text: _notify_data_message(win, text))

    def work():
        from .core import data_pack
        url = lib.get_setting("data_update_url", "").strip() \
            or data_pack.DEFAULT_DATA_URL
        try:
            remote = data_pack.fetch_remote_manifest(url)
            if data_pack.has_update(
                    remote, data_pack.builtin_manifest(assets / "data"),
                    lib.get_setting("data_version_applied", "")):
                ver = remote.get("data_version") or ""
                sig.fired.emit(t(
                    f"数据包有新版本 {ver}，可在「设置 → 数据与更新」里更新",
                    f"New data pack {ver} is available — see Settings → "
                    "Data & updates"))
        except Exception:
            pass            # 自动检查失败不提示(下次启动再试)

    QTimer.singleShot(15000, lambda: threading.Thread(
        target=work, daemon=True, name="data-auto-check").start())


def default_library_dir_hidden():
    from .db import default_library_dir
    return default_library_dir()


# BT-PKG-001：启动前模型资产检查。识别主模型/检测模型缺失 = 无法识别，
# 给出可见 GUI 对话框（中英双语、缺哪些资产、如何修复）后以退出码 2 退出；
# 不再只用 sys.exit(文本)（console=False 的便携包看不到）。可选模型
# （美学/眼点）缺失保持既有降级策略，只在主窗口建好后提示一句。
REQUIRED_MODEL_FILES = ("models/BirdTraceRecognitionModel.onnx",)
DETECTOR_MODEL_CANDIDATES = (
    "BirdTraceBirdDetector_YOLO11lSeg.onnx",
    "BirdTraceBirdDetector_YOLO11m.onnx",
    "BirdTraceBirdDetector_FP32.onnx",
)
OPTIONAL_MODEL_FILES = (
    ("models/AestheticTOPIQ_fp16.onnx", "美学评分 / Aesthetic scoring"),
    ("models/cub200_keypoint.onnx", "眼点辅助构图 / Eye-anchor framing"),
)


def missing_model_assets(assets) -> list[str]:
    """返回缺失的必需模型资产（相对 assets/ 的路径）；正常返回 []。"""
    assets = Path(assets)
    missing: list[str] = []
    for rel in REQUIRED_MODEL_FILES:
        if not (assets / rel).is_file():
            missing.append(rel)
    if not any((assets / "models" / n).is_file()
               for n in DETECTOR_MODEL_CANDIDATES):
        missing.append("models/BirdTraceBirdDetector_YOLO11lSeg.onnx"
                       " (or fallback YOLO11m / FP32)")
    return missing


def missing_optional_models(assets) -> list[str]:
    assets = Path(assets)
    return [rel for rel, _label in OPTIONAL_MODEL_FILES
            if not (assets / rel).is_file()]


def missing_model_dialog_text(missing: list[str], assets) -> tuple[str, str]:
    """缺失模型对话框标题与正文（中英双语，启动早期无设置可读）。"""
    assets = Path(assets)
    files = "\n".join("  - " + x for x in missing)
    title = "鸟迹 BirdTrace — 缺少模型资产 / Missing model assets"  # i18n:ok
    body = (
        "鸟迹无法启动：缺少以下模型资产：\n"  # i18n:ok
        f"{files}\n\n"  # i18n:ok
        f"程序资产目录 / Assets folder：{assets}\n\n"  # i18n:ok
        "修复方法：请把完整的 assets/ 目录放在程序（exe 或启动脚本）旁边，"  # i18n:ok
        "或重新解压完整的便携版压缩包；从源码运行时可按 README 运行 "
        "tools/extract_assets.py 准备资产。\n\n"  # i18n:ok
        "BirdTrace cannot start because required model assets are missing:\n"
        f"{files}\n\n"
        "Fix: place the complete assets/ folder next to the executable "
        "(or launcher), re-extract the full portable package, or when "
        "running from source prepare the assets as described in README "
        "(tools/extract_assets.py)."
    )
    return title, body


def _native_message_box(title: str, body: str):
    """Qt 不可用时的 Windows 原生兜底（纯 ctypes，无控制台也能看见）。"""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, body, title, 0x10 | 0x0)   # MB_ICONERROR | MB_OK
            return True
        except Exception:
            pass
    try:
        print(body, file=sys.stderr)
    except Exception:
        pass
    return False


def show_missing_model_dialog(missing: list[str], assets) -> None:
    """显示缺失模型资产的可见错误对话框（Qt QMessageBox，失败退原生）。"""
    title, body = missing_model_dialog_text(missing, assets)
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox
        app = QApplication.instance()
        if app is None:
            app = QApplication(sys.argv[:1])
        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle(title)
        box.setText(title)
        box.setInformativeText(body)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()
        return
    except Exception:
        _native_message_box(title, body)


def handle_missing_models(assets, show_fn=None) -> int:
    """返回 0=资产齐全；2=缺必需模型（已调用对话框）。便于单元测试与
    启动顺序保持：本函数必须在创建主 QApplication/启动门之前调用。"""
    missing = missing_model_assets(assets)
    if not missing:
        return 0
    (show_fn or show_missing_model_dialog)(missing, assets)
    return 2


class _QtStartupUI:
    """B1: 启动保护/恢复阶段的 Qt 对话框适配（StartupUI 协议）。"""

    def notify(self, message: str):
        print(message)

    def progress(self, message: str):
        print(message)

    def blocked_action(self, ctx: dict) -> str:
        from PySide6.QtWidgets import QMessageBox
        kind = ctx.get("kind", "")
        msg = ctx.get("message") or ctx.get("reason") or t(
            "启动保护", "Startup protection")
        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(t("鸟迹 BirdTrace", "BirdTrace"))
        box.setText(str(msg))
        files = ctx.get("files") or []
        if files:
            box.setInformativeText(
                t("涉及文件：\n", "Files involved:\n")
                + "\n".join(str(x) for x in files[:10]))
        retry_label = {
            "needs_user": t("重新检查", "Check again"),
            "rollback_failed": t("重试回退", "Retry rollback"),
        }.get(kind, t("重试", "Retry"))
        b_retry = box.addButton(retry_label, QMessageBox.ButtonRole.AcceptRole)
        b_exit = box.addButton(t("退出", "Exit"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(b_retry)
        box.exec()
        return "retry" if box.clickedButton() is b_retry else "exit"

    def choose_backup(self, ctx: dict):
        from PySide6.QtWidgets import QInputDialog, QMessageBox
        cands = ctx.get("candidates") or []
        if not cands:
            return None
        labels = []
        for i, c in enumerate(cands):
            fr = c.get("file_record") or {}
            try:
                mt = time.strftime("%Y-%m-%d %H:%M:%S",
                                   time.localtime(os.path.getmtime(str(c["path"]))))
            except OSError:
                mt = "?"
            kind_cn = (t("日常备份", "Normal backup")
                       if c.get("kind") == "normal" else
                       t("保护备份(业务状态可能未收敛)",
                         "Protection backup (state may not be reconciled)"))
            labels.append(t(
                "%d) %s | %s | %.1f MB | 历史外键异常 %d 条",
                "%d) %s | %s | %.1f MB | %d historical FK orphan(s)") % (
                i + 1, kind_cn, mt, (fr.get("size") or 0) / 1048576.0,
                c.get("fk_count", 0)))
        QMessageBox.information(
            None, t("鸟迹 BirdTrace", "BirdTrace"),
            t("检测到数据库损坏：%s\n\n请选择用于恢复的备份（日常备份优先）：",
              "Database corruption detected: %s\n\n"
              "Choose a backup to restore (normal backups preferred):")
            % (ctx.get("evidence") or ""))
        text, ok = QInputDialog.getItem(
            None, t("选择恢复备份", "Choose recovery backup"),
            t("可用备份：", "Available backups:"), labels, 0, False)
        if not ok or not text:
            return None
        try:
            idx = labels.index(text)
        except ValueError:
            return None
        chosen = cands[idx]
        ans = QMessageBox.question(
            None, t("确认恢复", "Confirm restore"),
            t("将从所选备份恢复数据库：\n%s\n\n"
              "原数据库将改名存档（不会删除）；是否继续？",
              "The database will be restored from the selected backup:\n%s\n\n"
              "The original database will be renamed and archived "
              "(not deleted). Continue?") % chosen["path"],
            defaultButton=QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return None
        return chosen["path"]


def _startup_mark(name: str):
    """启动分段计时(BT_TIMING=1时写exe旁startup_timing.log, 排查启动慢用)。"""
    import os
    import time
    if os.environ.get("BT_TIMING") != "1":
        return
    global _T0
    if "_T0" not in globals():
        _T0 = time.time()
    try:
        from .paths import proj_root
        with open(proj_root() / "startup_timing.log", "a", encoding="utf-8") as f:
            f.write(f"{time.time() - _T0:6.2f}s  {name}\n")
    except OSError:
        pass


def main():
    _startup_mark("main入口")  # i18n:ok
    ap = argparse.ArgumentParser()
    ap.add_argument("--library", default=None, help="照片库目录")  # i18n:ok
    ap.add_argument("--no-gpu", action="store_true", help="禁用DirectML, 用CPU推理")  # i18n:ok
    ap.add_argument("--open-page", default=None,
                    help="启动后直接切到某页(如 map)，测试用")  # i18n:ok
    ap.add_argument("--recognize-worker", action="store_true",
                    help="内部: 以识别worker模式运行(不建GUI, 冻结态识别子进程复用本exe)")  # i18n:ok
    ap.add_argument("--share-video-worker", action="store_true",
                    help="内部: 以分享视频worker模式运行(不建GUI, 命令行编码MP4)")  # i18n:ok
    ap.add_argument("--gpu-probe", action="store_true",
                    help="显卡诊断: 测试DirectML各配置并写gpu_probe_result.txt")  # i18n:ok
    ap.add_argument("--cpu", action="store_true",
                    help=argparse.SUPPRESS)  # 冻结态worker自我复用时的CPU开关
    ap.add_argument("--conf", default="0.25", help=argparse.SUPPRESS)
    ap.add_argument("--engine", default="sp", choices=["sp", "v06"],
                    help=argparse.SUPPRESS)   # 冻结态worker自我复用时的引擎选择
    args, _ = ap.parse_known_args()

    if args.recognize_worker:
        # 识别worker模式: 读stdin行任务, 写stdout JSON行; 不初始化任何GUI
        from .ai.recognize_sub import run_worker
        run_worker(assets_dir(), conf=args.conf,
                   use_gpu=not getattr(args, "cpu", False),
                   engine=getattr(args, "engine", "sp"))
        return

    if args.share_video_worker:
        # 分享视频worker模式: 无界面编码(不建任何窗口/控件)
        from .share_video_worker import run_worker
        rc = run_worker(_)
        if rc:
            sys.exit(rc)
        return

    if args.gpu_probe:
        # 显卡诊断模式: 不建GUI, 结果写在exe旁
        from .ai.gpu_probe import run_probe
        run_probe(assets_dir())
        return

    assets = assets_dir()
    _model_rc = handle_missing_models(assets)
    if _model_rc:
        sys.exit(_model_rc)
    optional_missing = missing_optional_models(assets)

    # WebEngine(地图页)要求: AA_ShareOpenGLContexts属性在QApplication创建前设置。
    # QtWebEngineWidgets本身懒加载(地图页首开时import), 不在启动期拉起194MB DLL
    _startup_mark("资产检查完")  # i18n:ok
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)

    from . import theme
    from .db import Library, default_library_dir

    app = QApplication(sys.argv)
    app.setApplicationName("鸟迹 BirdTrace")  # i18n:ok
    # 任务栏图标三件套(2026-10-31定版, 依据用户实测"刚开不显示、过会儿自己
    # 好了"=任务栏按钮创建时绑定Qt窗口类的空白图标, 某后续事件才触发重读):
    # ①显式AUMID让任务栏分组稳定(先前"加了AUMID反而不显示"是误判——
    #   当时用户测的是未含该修复的旧包, 见PROGRESS 2026-10-30夜3);
    # ②app+窗口两级图标;
    # ③show()后300ms再重设一次窗口图标——重发WM_SETICON强制任务栏
    #   立刻刷新, 不再等系统自己想起来的随机时刻。
    import sys as _sys
    if _sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BirdTrace.Win")
        except OSError:
            pass
    from PySide6.QtGui import QIcon
    _icon = QIcon(str(assets_dir() / "brand" / "logo.png"))
    if not _icon.isNull():
        app.setWindowIcon(_icon)
    _startup_mark("QApplication创建")  # i18n:ok

    # B1: V12 T0–T14 启动保护时序（恢复标记优先 → 备份/quick_check →
    # C-B 恢复状态机 → 图库锁 → 锁内重读 → 对账/dirty → normal 备份 →
    # Library(首次 DDL) → Sidecar flush → foreign_key_check 报告）
    from .core.db_recovery import startup_gate
    _root = Path(args.library) if args.library else default_library_dir()
    # Read language preference before startup dialogs (read-only peek; corrupt
    # or missing DB falls back to zh, matching prior behavior).
    try:
        import sqlite3 as _sqlite3
        _con = _sqlite3.connect(
            "file:%s?mode=ro" % (_root / "catalog.db").as_posix(),
            uri=True, timeout=2)
        try:
            _row = _con.execute(
                "SELECT value FROM settings WHERE key='lang'").fetchone()
        finally:
            _con.close()
        from . import i18n as _i18n
        _i18n.set_lang(_row[0] if _row and _row[0] in ("zh", "en") else "zh")
    except Exception:
        pass
    # P1-1: 中文界面加载 Qt 自带 qt_zh_CN.qm, 使启动保护/恢复对话框的
    # 标准按钮也显示中文(读取失败时 i18n 默认 zh, 仍按 zh 安装; 缺 .qm
    # 静默回退英文, 不影响启动)
    from . import i18n as _i18n
    from .qt_i18n import apply_qt_translator
    apply_qt_translator(app, _i18n.lang())
    _gate = startup_gate(_root, ui=_QtStartupUI())
    if _gate.status != "ready" or _gate.library is None:
        print(f"startup blocked: {_gate.reason} {_gate.message}")  # i18n:ok
        sys.exit(1)
    lib = _gate.library
    _schema_attn = getattr(lib, "schema_attention", None)
    if _schema_attn:
        # DB-008: 无法无损自动修复的结构异常 → 明确进入人工处理状态
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.warning(
            None, t("鸟迹 BirdTrace", "BirdTrace"),
            t("数据库结构异常，已进入人工处理状态（原表数据未删除）：\n",
              "Database schema anomaly — manual attention required "
              "(original table data not deleted):\n")
            + "\n".join("- %s: %s" % (x.get("table"), x.get("reason"))
                        for x in _schema_attn))
    # 主题须在创建任何窗口前应用(库先行以读取设置)
    theme.apply_theme(app, lib.get_setting("theme", "system"))
    from . import i18n
    i18n.set_lang(lib.get_setting("lang", "zh"))
    apply_qt_translator(app, i18n.lang())
    # WP-G3: 启动早期应用待安装的数据包(在填充鸟种表之前)。成功后置空
    # species_data_version, 让 fill_species 用新中文名/濒危等级覆盖重刷。
    from .core import data_pack
    try:
        _dp = data_pack.apply_pending(assets / "data", lib, log=print)
        if _dp.get("blocked"):
            _msg = _dp.get("detail") or _dp.get("reason") or "data pack blocked"
            print(f"data pack blocked: {_msg}")  # i18n:ok
            try:
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.critical(
                    None, t("鸟迹 BirdTrace", "BirdTrace"),
                    t("数据包更新无法证明文件一致性，已阻断启动（原备份与诊断已保留）：\n",
                      "Data pack update consistency cannot be verified; startup "
                      "is blocked (backup and diagnostics preserved):\n") + _msg)
            except Exception:
                pass
            sys.exit(2)
        if _dp.get("applied"):
            lib.set_setting("species_data_version", "")
    except Exception as _e:
        if getattr(_e, "reason", "") in (
                "rollback_failed", "apply_state_corrupt",
                "apply_state_inconsistent"):
            print(f"data pack blocked: {_e}")  # i18n:ok
            try:
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.critical(
                    None, t("鸟迹 BirdTrace", "BirdTrace"),
                    t("数据包更新无法证明文件一致性，已阻断启动：\n",
                      "Data pack update consistency cannot be verified; startup "
                      "is blocked:\n") + str(_e))
            except Exception:
                pass
            sys.exit(2)
        print(f"data pack: {_e}")  # i18n:ok
    # 鸟种表随资产版本重刷: 只在空库填充会让旧库永远用不到资产更新
    # (用户实测: 新包里改的中文名在改鸟种列表里搜不到, 2026-11-03)。
    # 版本号变更才重刷, 平时零开销。
    from .db import SPECIES_DATA_VERSION
    if not lib.species_filled() or \
            lib.get_setting("species_data_version", "") != SPECIES_DATA_VERSION:
        lib.fill_species()
        lib.set_setting("species_data_version", SPECIES_DATA_VERSION)
    lib.maybe_backup()   # 自动备份(24h节流)
    _startup_mark("库打开+species+备份")  # i18n:ok

    from .ui.main_window import MainWindow
    win = MainWindow(lib, assets)
    _startup_mark("MainWindow构建")  # i18n:ok
    win.show()
    _startup_mark("show")  # i18n:ok
    if optional_missing:
        _notify_data_message(win, t(
            "检测到可选模型缺失，相关功能将降级运行："
            + ", ".join(optional_missing),
            "Optional model assets are missing; related features will run "
            "in degraded mode: " + ", ".join(optional_missing)))
    if isinstance(_gate.notices, list) and _gate.notices:
        _notify_data_message(win, "\n".join(str(x) for x in _gate.notices))
    # WP-G3: 数据包应用结果的两条提示(主窗口建好后), 提示完清掉标志
    if lib.get_setting("data_update_notice", "") == "1":
        _notify_data_message(win, t(
            f"数据已更新到 {lib.get_setting('data_version_applied', '')}",
            f"Data updated to {lib.get_setting('data_version_applied', '')}"))
        lib.set_setting("data_update_notice", "")
    _dp_err = lib.get_setting("data_update_error", "")
    if _dp_err:
        _notify_data_message(win, _dp_err)
        lib.set_setting("data_update_error", "")
    # 自动检查更新(G3-3, data_auto_check 默认关): 开着时启动15秒后查一次
    if lib.get_setting("data_auto_check", "") == "1":
        _schedule_auto_update_check(win, lib, assets)
    # 任务栏图标③: 延迟重设窗口图标, 强制任务栏按钮立刻重读(见QApplication
    # 创建处的三件套说明)——先Show再重设, 覆盖"按钮已按空白类图标创建"的场景
    if not _icon.isNull():
        from PySide6.QtCore import QTimer
        QTimer.singleShot(300, lambda: win.setWindowIcon(_icon))
    if args.open_page:
        if args.open_page in win.pages:
            win.switch_to(args.open_page)
        else:
            print(f"unknown page: {args.open_page}, valid: {list(win.pages)}")
    win.start_recognition()  # 恢复上次未完成的识别
    _startup_mark("启动完成")  # i18n:ok

    # WebEngine预热的收益=消除用户第一次切「鸟点地图」的数秒卡顿
    # (2026-10-31真库实测冷态首切9.2s, 热态0.3s——大头是QtWebEngine
    # 194MB系DLL的磁盘IO)。延迟+后台线程: 不与启动IO抢, 也不冻结UI
    # (import在子线程执行, DLL加载的文件IO释放GIL)。
    from .core.prewarm import schedule_webengine_prewarm
    schedule_webengine_prewarm()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
