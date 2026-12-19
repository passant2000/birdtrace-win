# -*- coding: utf-8 -*-
"""固定字号 + 系统 DPI 缩放验证(RC2 第 13 项整改)。

方案: 全局字号固定 px, 不随窗口宽度分档; 高 DPI 由 Qt 自动缩放
(逻辑 px 不变, 物理像素随 devicePixelRatio 放大, 应用代码不手乘/手除 DPR)。
NavItem 固定 15px(原 14px 一次性调大, 解决侧栏字小)。

覆盖:
  [1] 静态检查:
      - theme.py 已移除窗口分档机制(FONT_TIER_SCALE / tier_for_width /
        set_font_tier / fpx / set_inline_style / resolve_inline_fonts /
        on_font_tier_changed / scaled_font_px / html_font_vars_js 等);
      - main_window.py 无 resizeEvent/showEvent 档位评估与防抖定时器;
      - app/ui + app/theme 内联样式恢复固定 font-size:Npx, 无 fpx/__BT_FPX/
        --bt-fs- 残留;
      - QSS 全部字号为固定值, NavItem = 15px(非 14px)。
  [2] 子进程 QT_SCALE_FACTOR=1.0 / 1.25 / 1.5 / 2.0(真实平台窗口,
      WA_DontShowOnScreen 精确控制逻辑尺寸):
      - devicePixelRatio 跟随缩放(1.0/1.25/1.5/2.0);
      - 逻辑宽 1280 在 200% 下仍是 1280(不手乘/手除 DPR);
      - 窗口宽度 860/1000/1280/1680/1920 变化时 NavItem 始终 15px,
        AppTitle 20px 等 QSS 字号与首页内联字号固定不变(不随宽度变化);
      - resize 不改 app.styleSheet()(字号不随窗口变);
      - 侧栏不截字/不压扁, NavItem 最小高 30 保留, 垂直滚动策略允许滚动
        (ScrollBarAsNeeded), 860×540 最小尺寸下可滚动且选中项可见;
      - 截图物理像素 = 逻辑尺寸 × DPR(由 Qt 自动缩放)。
  [3] 截图留档: 100%/150% × 浅/深 × 侧栏 + 首页 + 设置页 共 12 张
      (通过 --shots-dir 指定; 默认 data/_accept/font_fixed_shots)。

用法:
  .venv/Scripts/python.exe -X utf8 tools/verify_font_tiers.py \
      [--shots-dir data/_accept/font_tier_shots]

父进程不建 QApplication, 分别拉起四个缩放子进程并汇总比对。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}
DEFAULT_SHOTS = PROJ / "data/_accept/font_fixed_shots"
SCALES = ["1.0", "1.25", "1.5", "2.0"]
SHOT_SCALES = {1.0, 1.5}
SHOT_MODES = ("light", "dark")
SWEEP_WIDTHS = [860, 1000, 1280, 1680, 1920]
EXPECTED_NAV_PX = 15

# QSS 选择器 → 固定字号 px(与 theme.py 一致; NavItem 本次由 14→15)
EXPECTED_FONT_PX = {
    "app_title": 20,
    "app_subtitle": 12,
    "sidebar_group": 12,
    "nav_item": 15,
    "card_title": 15,
    "section_header": 13,
    "button": 14,
    "button_primary": 15,
    "chip": 13,
    "square_btn": 16,
    "star_btn": 17,
    "tool_button": 14,
    "menu": 14,
    "input": 14,
    "progress": 9,
    "tree": 14,
    "check": 14,
    "row_label": 14,
    "row_value": 13,
    "hint": 12,
    "badge": 12,
}

SELECTOR_FONT_PATTERNS = {
    "app_title": r'QLabel#AppTitle\s*\{[^}]*?font-size:\s*(\d+)px',
    "app_subtitle": r'QLabel#AppSubtitle\s*\{[^}]*?font-size:\s*(\d+)px',
    "sidebar_group": r'QLabel#SidebarGroup\s*\{[^}]*?font-size:\s*(\d+)px',
    "nav_item": r'QPushButton#NavItem\s*\{[^}]*?font-size:\s*(\d+)px',
    "card_title": r'QLabel#CardTitle\s*\{[^}]*?font-size:\s*(\d+)px',
    "section_header": r'QLabel#SectionHeader\s*\{[^}]*?font-size:\s*(\d+)px',
    "button": r'\nQPushButton\s*\{[^}]*?font-size:\s*(\d+)px',
    "button_primary": r'QPushButton#Primary\s*\{[^}]*?font-size:\s*(\d+)px',
    "chip": r'QPushButton#Chip\s*\{[^}]*?font-size:\s*(\d+)px',
    "square_btn": r'QPushButton#SquareBtn\s*\{[^}]*?font-size:\s*(\d+)px',
    "star_btn": r'QPushButton#StarBtn\s*\{[^}]*?font-size:\s*(\d+)px',
    "tool_button": r'\nQToolButton\s*\{[^}]*?font-size:\s*(\d+)px',
    "menu": r'\nQMenu\s*\{[^}]*?font-size:\s*(\d+)px',
    "input": r'QLineEdit, QComboBox\s*\{[^}]*?font-size:\s*(\d+)px',
    "progress": r'QProgressBar\s*\{[^}]*?font-size:\s*(\d+)px',
    "tree": r'QTreeView, QTreeWidget\s*\{[^}]*?font-size:\s*(\d+)px',
    "check": r'QCheckBox, QRadioButton\s*\{[^}]*?font-size:\s*(\d+)px',
    "row_label": r'QLabel#RowLabel\s*\{[^}]*?font-size:\s*(\d+)px',
    "row_value": r'QLabel#RowValue\s*\{[^}]*?font-size:\s*(\d+)px',
    "hint": r'QLabel#Hint\s*\{[^}]*?font-size:\s*(\d+)px',
    "badge": r'QLabel#Badge\s*\{[^}]*?font-size:\s*(\d+)px',
}

REMOVED_THEME_ATTRS = [
    "FONT_TIER_SCALE", "FONT_TIER_ENTER", "FONT_TIER_EXIT",
    "NAV_ITEM_FONT_BASE", "FONT_BASE", "current_font_tier", "current_qss",
    "font_scale", "scaled_font_px", "fpx", "set_inline_style",
    "resolve_inline_fonts", "on_font_tier_changed", "html_font_vars_js",
    "tier_for_width", "set_font_tier", "build_qss",
]

FORBIDDEN_SOURCE_TOKENS = [
    "theme.fpx(", "theme.set_inline_style(", "__BT_FPX", "--bt-fs-",
    "set_font_tier(", "tier_for_width(", "scaled_font_px(",
    "on_font_tier_changed", "html_font_vars_js(", "resolve_inline_fonts(",
    "FONT_TIER_SCALE", "FONT_TIER_ENTER", "FONT_TIER_EXIT", "FONT_BASE",
    "NAV_ITEM_FONT_BASE",
]


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True
    return bool(cond)


def qss_font_for(qss: str, key: str):
    m = re.search(SELECTOR_FONT_PATTERNS[key], qss)
    return int(m.group(1)) if m else None


def source_files() -> list[Path]:
    return sorted(
        [p for p in (PROJ / "app/ui").rglob("*.py")]
        + [p for p in (PROJ / "app/theme").rglob("*.py")])


def check_static(theme) -> dict:
    """[1] 静态: 分档机制已移除 / QSS 与内联恢复固定 px / NavItem 15px。"""
    print("\n[1] 静态: 已移除窗口分档 / 固定字号 + NavItem 15px")
    left = [a for a in REMOVED_THEME_ATTRS if hasattr(theme, a)]
    check(not left,
          "theme 已移除窗口分档/内联缩放 API" +
          (f" 残留={left}" if left else " (fpx/set_font_tier/tier_for_width 等均无)"))

    main_src = (PROJ / "app/ui/main_window.py").read_text(encoding="utf-8")
    tier_main = [t for t in ("resizeEvent", "showEvent",
                             "FONT_TIER_DEBOUNCE_MS",
                             "set_font_tier", "tier_for_width")
                 if t in main_src]
    if re.search(r"\b_font_tier\b|\b_font_tier_timer\b", main_src):
        tier_main.append("_font_tier")
    check(not tier_main,
          "main_window 无 resize/show 档位评估、防抖定时器与 set_font_tier"
          + (f" 残留={tier_main}" if tier_main else ""))

    bad = []
    for p in source_files():
        rel = p.relative_to(PROJ).as_posix()
        text = p.read_text(encoding="utf-8")
        for tok in FORBIDDEN_SOURCE_TOKENS:
            if tok in text:
                bad.append(f"{rel}:{tok}")
        if "var(--bt-fs-" in text:
            bad.append(f"{rel}:var(--bt-fs-)")
    check(not bad,
          "app/ui + app/theme 无 fpx/__BT_FPX/--bt-fs-/set_font_tier 残留"
          + (f" 命中={bad[:6]}" if bad else ""))

    fs_literals = []
    for p in source_files():
        if p.name == "theme.py":
            continue
        for m in re.finditer(r"font-size:\s*(\d+(?:\.\d+)?)px",
                             p.read_text(encoding="utf-8")):
            fs_literals.append(float(m.group(1)))
    check(len(fs_literals) >= 100
          and all(6 <= v <= 200 for v in fs_literals),
          f"内联字号已恢复固定 px 硬编码 ({len(fs_literals)} 处, 无档位缩放)")

    qss_ok = True
    for mode, cdict in (("light", theme.LIGHT), ("dark", theme.DARK)):
        qss = theme._build_qss(cdict, mode)
        bad_qss = []
        for key, want in EXPECTED_FONT_PX.items():
            got = qss_font_for(qss, key)
            if got != want:
                bad_qss.append(f"{key}:{got}!={want}")
        check(not bad_qss,
              f"{mode} QSS 固定字号: {len(EXPECTED_FONT_PX)} 条选择器全部符合"
              + (f" 不符={bad_qss}" if bad_qss else ""))
        qss_ok &= not bad_qss
        nav_px = qss_font_for(qss, "nav_item")
        check(nav_px == EXPECTED_NAV_PX,
              f"{mode} QSS NavItem 固定 {EXPECTED_NAV_PX}px (实际 {nav_px}px)")
    src = (PROJ / "app/theme/theme.py").read_text(encoding="utf-8")
    check("FONT_TIER" not in src and "tier_for_width" not in src
          and "set_font_tier" not in src and "def fpx" not in src,
          "theme.py 源码不再含分档常量/函数")
    return {"qss_ok": qss_ok, "inline_literals": len(fs_literals)}


def nav_no_clip(win) -> bool:
    """每个 NavItem 不截字/不被压扁。

    横向: 文字 advance ≤ 按钮内容宽(QSS padding 左右各 14px);
    纵向: 高度 ≥ max(30, 字体高+8-1)(最小高 30 保留, 字号固定 15px)。"""
    for b in win._nav_buttons.values():
        if win._nav_lay.indexOf(b) < 0 or not b.isVisible():
            continue
        fm = b.fontMetrics()
        if fm.horizontalAdvance(b.text()) > b.width() - 28 + 1:
            return False
        if b.height() < max(30, fm.height() + 8 - 1):
            return False
    return True


def nav_selected_visible(win) -> bool:
    """当前选中导航项完整落在导航可视区内(允许滚动但不遮住当前页入口)。"""
    cur = next((b for b in win._nav_buttons.values() if b.isChecked()), None)
    if cur is None:
        return False
    vp = win.nav_scroll.viewport()
    top = cur.mapTo(vp, cur.rect().topLeft()).y()
    bot = cur.mapTo(vp, cur.rect().bottomRight()).y()
    return top >= 0 and bot <= vp.height()


def find_home_inline_controls(home):
    """首页里稳定的内联字号控件(文本→固定 px), 验证不随窗口宽度变化。"""
    from PySide6.QtWidgets import QLabel
    out = {}
    for lab in home.findChildren(QLabel):
        ss = lab.styleSheet()
        if "font-size:" not in ss:
            continue
        txt = lab.text()
        if "导入第一批照片" in txt and "step_lab" not in out:
            out["step_lab"] = (lab, 14)
        elif txt in ("1", "2", "3", "✓") and "min-width:22px" in ss \
                and "step_mark" not in out:
            out["step_mark"] = (lab, 17)
        elif "打星与选片" in txt and "tour_detail" not in out:
            out["tour_detail"] = (lab, 13)
        elif "每日一鸟" in txt and "daily_tag" not in out:
            out["daily_tag"] = (lab, 12)
    return out


def child_main(scale_s: str, shots_dir: Path) -> int:
    os.environ.pop("QT_QPA_PLATFORM", None)
    scale = float(scale_s)
    sc_label = int(round(scale * 100))
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QFrame, QLabel

    app = QApplication([sys.argv[0]])
    from app import i18n, theme
    from app.db import Library
    from app.ui.main_window import MainWindow, _nav

    i18n.set_lang("zh")
    print(f"\n================ 子进程 QT_SCALE_FACTOR={scale_s} ================")
    static = check_static(theme)

    root = Path(tempfile.mkdtemp(prefix="birdtrace-font-fixed-"))
    lib = Library(root)
    lib.fill_species()
    summary = {
        "scale": scale,
        "sc_label": sc_label,
        "dpr": None,
        "nav_px": None,
        "nav_count": None,
        "modes": {},
        "shots": {},
        "static": static,
    }
    try:
        for theme_mode in ("light", "dark"):
            print(f"\n[2] 运行时 主题={theme_mode} 缩放={scale_s}")
            lib.set_setting("win_geometry", "")
            lib.set_setting("win_max", "")
            lib.set_setting("last_page", "")
            theme.apply_theme(app, theme_mode)
            i18n.set_lang("zh")
            win = MainWindow(lib, PROJ / "assets")
            win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            win.show()
            for _ in range(4):
                app.processEvents()
            win.resize(1280, 820)
            for _ in range(4):
                app.processEvents()

            dpr = win.devicePixelRatioF()
            summary["dpr"] = dpr
            check(abs(dpr - scale) < 0.02,
                  f"devicePixelRatio={dpr:.2f} (期望 {scale:.2f})")
            check(win.width() == 1280 and win.height() == 820,
                  f"逻辑尺寸 1280×820 不随 DPI 变 (实际 {win.width()}×{win.height()})")
            check(not hasattr(win, "_font_tier")
                  and not hasattr(win, "_font_tier_timer"),
                  "主窗口无档位状态/防抖定时器")
            nav_keys = [k for k, _l, _g in _nav()]
            summary["nav_count"] = len(win._nav_buttons)
            check(len(win._nav_buttons) == 15 and len(nav_keys) == 15,
                  f"侧栏 15 项 ({len(win._nav_buttons)} 个: {nav_keys})")
            check(win.nav_scroll.verticalScrollBarPolicy()
                  == Qt.ScrollBarPolicy.ScrollBarAsNeeded,
                  "侧栏垂直滚动策略允许滚动 (ScrollBarAsNeeded)")

            win.switch_to("home")
            for _ in range(4):
                app.processEvents()
            home = win.pages["home"]
            qss0 = app.styleSheet()

            mode_summary = {
                "widths": {},
                "nav_px": None,
                "home_px": {},
                "scroll_allowed": True,
                "small_scroll_max": None,
                "sidebar_logical": None,
                "sidebar_phys": None,
                "central_phys": None,
            }
            # ---- 宽度扫描: 固定 15px 不随窗口宽度变化 ----
            for w in SWEEP_WIDTHS:
                win.resize(w, 820)
                QTest.qWait(60)
                for _ in range(4):
                    app.processEvents()
                nav_btn = win._nav_buttons["home"]
                nav_px = nav_btn.font().pixelSize()
                title = win.findChild(QLabel, "AppTitle")
                title_px = title.font().pixelSize() if title else None
                ctrls = find_home_inline_controls(home)
                home_ok = bool(ctrls) and all(
                    lab.font().pixelSize() == want
                    for lab, want in ctrls.values())
                mode_summary["widths"][str(w)] = nav_px
                if w == 1280:
                    mode_summary["nav_px"] = nav_px
                check(win.width() == w and nav_px == EXPECTED_NAV_PX
                      and title_px == 20 and home_ok
                      and nav_no_clip(win) and nav_selected_visible(win),
                      f"w={w}: NavItem={nav_px}px(期望{EXPECTED_NAV_PX}), "
                      f"AppTitle={title_px}px, 首页内联固定={home_ok}, "
                      f"不截字={nav_no_clip(win)}, 选中可见={nav_selected_visible(win)}")
                check(app.styleSheet() == qss0,
                      f"w={w}: resize 未重刷 QSS(字号不随窗口变)")

            # 首页内联字号详细值
            ctrls = find_home_inline_controls(home)
            for k, (lab, want) in sorted(ctrls.items()):
                got = lab.font().pixelSize()
                mode_summary["home_px"][k] = got
                check(got == want,
                      f"首页内联 {k} = {got}px (固定 {want}px)")
            title = home.title.title_label
            check(title.font().pixelSize() == 26,
                  f"PageHeader 标题 26px 固定 ({title.font().pixelSize()}px)")

            # ---- 最小尺寸: 允许滚动 + 不截字 + 选中可见 ----
            win.resize(860, 540)
            QTest.qWait(60)
            for _ in range(4):
                app.processEvents()
            sb = win.nav_scroll.verticalScrollBar()
            mode_summary["small_scroll_max"] = sb.maximum()
            check(sb.maximum() > 0,
                  f"860×540 侧栏允许滚动 (max={sb.maximum()}, "
                  f"内容{win.nav_scroll.widget().sizeHint().height()}"
                  f"/视口{win.nav_scroll.viewport().height()})")
            check(nav_no_clip(win),
                  f"860×540 NavItem 不截字/不压扁 (h={win._nav_buttons['home'].height()}, "
                  f"fm={win._nav_buttons['home'].fontMetrics().height()})")
            win.switch_to("settings")
            for _ in range(4):
                app.processEvents()
            check(nav_selected_visible(win),
                  f"860×540 选中「设置」完整可见 (max={sb.maximum()})")
            win.switch_to("home")
            for _ in range(4):
                app.processEvents()
            check(nav_selected_visible(win), "860×540 切回「首页」完整可见")

            # ---- 截图与 DPI 缩放检查 ----
            win.resize(1280, 820)
            QTest.qWait(60)
            for _ in range(4):
                app.processEvents()
            side = win.findChild(QFrame, "Sidebar")
            mode_summary["sidebar_logical"] = [side.width(), side.height()]
            pm_side = side.grab()
            mode_summary["sidebar_phys"] = [pm_side.width(), pm_side.height()]
            exp_w = int(round(side.width() * dpr))
            exp_h = int(round(side.height() * dpr))
            check(abs(pm_side.width() - exp_w) <= 2
                  and abs(pm_side.height() - exp_h) <= 2,
                  f"侧栏截图物理像素=逻辑×DPR ({pm_side.width()}×{pm_side.height()} "
                  f"vs {side.width()}×{side.height()}×{dpr:.2f}={exp_w}×{exp_h})")

            # 侧栏 + 首页截图
            if scale in SHOT_SCALES:
                check(save_pm(pm_side, shots_dir / f"sidebar_scale{sc_label:03d}_{theme_mode}.png",
                              summary, "sidebar"),
                      f"侧栏截图 sidebar_scale{sc_label:03d}_{theme_mode}.png 已保存")
                win.switch_to("home")
                for _ in range(4):
                    app.processEvents()
                pm_home = win.centralWidget().grab()
                mode_summary["central_phys"] = [pm_home.width(), pm_home.height()]
                cw, ch = win.centralWidget().width(), win.centralWidget().height()
                check(abs(pm_home.width() - int(round(cw * dpr))) <= 2
                      and abs(pm_home.height() - int(round(ch * dpr))) <= 2,
                      f"首页截图物理像素=逻辑×DPR ({pm_home.width()}×{pm_home.height()} "
                      f"vs {cw}×{ch}×{dpr:.2f})")
                check(save_pm(pm_home, shots_dir / f"home_scale{sc_label:03d}_{theme_mode}.png",
                              summary, "home"),
                      f"首页截图 home_scale{sc_label:03d}_{theme_mode}.png 已保存")

                # 设置页截图
                win.switch_to("settings")
                for _ in range(4):
                    app.processEvents()
                check(nav_selected_visible(win), "设置页选中项完整可见")
                pm_set = win.centralWidget().grab()
                check(save_pm(pm_set, shots_dir / f"settings_scale{sc_label:03d}_{theme_mode}.png",
                              summary, "settings"),
                      f"设置页截图 settings_scale{sc_label:03d}_{theme_mode}.png 已保存")
            else:
                # 非截图缩放仍抓首页记录物理尺寸(跳过保存)
                win.switch_to("home")
                for _ in range(4):
                    app.processEvents()
                pm_home = win.centralWidget().grab()
                mode_summary["central_phys"] = [pm_home.width(), pm_home.height()]
                cw, ch = win.centralWidget().width(), win.centralWidget().height()
                check(abs(pm_home.width() - int(round(cw * dpr))) <= 2
                      and abs(pm_home.height() - int(round(ch * dpr))) <= 2,
                      f"首页截图物理像素=逻辑×DPR ({pm_home.width()}×{pm_home.height()} "
                      f"vs {cw}×{ch}×{dpr:.2f})")

            mode_summary["nav_px"] = win._nav_buttons["home"].font().pixelSize()
            summary["nav_px"] = mode_summary["nav_px"]
            summary["modes"][theme_mode] = mode_summary
            win._allow_close = True
            win.close()
            win.deleteLater()
            for _ in range(4):
                app.processEvents()
    except Exception:
        import traceback
        print("子进程异常:")
        print(traceback.format_exc())
        FAILED["v"] = True
    finally:
        try:
            lib.close()
        except Exception:
            pass
        shutil.rmtree(root, ignore_errors=True)

    print(f"SUMMARY_JSON:{json.dumps(summary, ensure_ascii=False)}")
    print(f"CHILD_SCALE={scale_s}: {'FAILED' if FAILED['v'] else 'ALL PASS'}")
    return 1 if FAILED["v"] else 0


def save_pm(pm, path: Path, summary: dict, view: str) -> bool:
    if pm is None:
        return False
    ok = pm.save(str(path), "PNG")
    size = path.stat().st_size if path.exists() else 0
    summary["shots"][path.name] = [pm.width(), pm.height(), size]
    return bool(ok and path.exists() and size > 0)


def run_child(scale_s: str, shots_dir: Path):
    env = dict(os.environ)
    env.pop("QT_QPA_PLATFORM", None)
    env["QT_SCALE_FACTOR"] = scale_s
    env["PYTHONIOENCODING"] = "utf-8"
    cmd = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()),
           "--child", "--scale", scale_s, "--shots-dir", str(shots_dir)]
    print(f"\n>>> 拉起子进程 QT_SCALE_FACTOR={scale_s}")
    p = subprocess.run(cmd, env=env, cwd=str(PROJ), capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    out = p.stdout or ""
    if p.stderr and p.stderr.strip():
        print(p.stderr)
    print(out, end="" if out.endswith("\n") else "\n")
    summary = None
    for line in out.splitlines():
        if line.startswith("SUMMARY_JSON:"):
            try:
                summary = json.loads(line[len("SUMMARY_JSON:"):])
            except Exception:
                summary = None
    return p.returncode, summary


def main():
    os.environ.pop("QT_QPA_PLATFORM", None)
    shots_dir = DEFAULT_SHOTS
    argv = sys.argv[1:]
    if "--child" in argv:
        scale_s = "1.0"
        if "--scale" in argv:
            scale_s = argv[argv.index("--scale") + 1]
        if "--shots-dir" in argv:
            shots_dir = Path(argv[argv.index("--shots-dir") + 1])
        shots_dir.mkdir(parents=True, exist_ok=True)
        sys.exit(child_main(scale_s, shots_dir))

    if "--shots-dir" in argv:
        shots_dir = Path(argv[argv.index("--shots-dir") + 1])
    shots_dir = shots_dir.resolve()
    shots_dir.mkdir(parents=True, exist_ok=True)
    for pat in ("sidebar_scale*.png", "home_scale*.png",
                "settings_scale*.png", "inner_*.png"):
        for p in shots_dir.glob(pat):
            p.unlink()
    print(f"[截图目录] {shots_dir}")

    results = {}
    for s in SCALES:
        rc, summary = run_child(s, shots_dir)
        results[s] = (rc, summary)

    print("\n[3] 跨缩放汇总 (100%/125%/150%/200%)")
    all_ok = True
    for s in SCALES:
        rc, summary = results[s]
        all_ok &= check(rc == 0, f"{s} 子进程全部通过 (rc={rc})")
        all_ok &= check(summary is not None, f"{s} 子进程摘要可解析")
        if not summary:
            continue
        scale = float(s)
        all_ok &= check(abs(summary["dpr"] - scale) < 0.02,
                        f"{s}: DPR={summary['dpr']:.2f}")
        all_ok &= check(summary.get("nav_px") == EXPECTED_NAV_PX,
                        f"{s}: NavItem 固定 {EXPECTED_NAV_PX}px "
                        f"(实际 {summary.get('nav_px')})")
        all_ok &= check(summary.get("nav_count") == 15,
                        f"{s}: 侧栏 15 项 (实际 {summary.get('nav_count')})")
        for mode, ms in summary.get("modes", {}).items():
            all_ok &= check(ms.get("nav_px") == EXPECTED_NAV_PX
                            and all(v == EXPECTED_NAV_PX
                                    for v in ms.get("widths", {}).values())
                            and set(ms.get("widths", {}))
                            == {str(w) for w in SWEEP_WIDTHS},
                            f"{s}/{mode}: 宽度 860–1920 全部 NavItem=15px "
                            f"({ms.get('widths')})")
            all_ok &= check(ms.get("small_scroll_max", 0) > 0,
                            f"{s}/{mode}: 860×540 侧栏允许滚动 "
                            f"(max={ms.get('small_scroll_max')})")
            phys = ms.get("sidebar_phys")
            logical = ms.get("sidebar_logical")
            all_ok &= check(phys and logical
                            and abs(phys[0] - int(round(logical[0] * scale))) <= 2
                            and abs(phys[1] - int(round(logical[1] * scale))) <= 2,
                            f"{s}/{mode}: 侧栏物理像素随 DPR 缩放 "
                            f"({phys} vs {logical}×{scale})")

    s1 = results.get("1.0", (1, None))[1]
    s2 = results.get("1.5", (1, None))[1]
    if s1 and s2:
        all_ok &= check(
            abs(s1["modes"]["light"]["sidebar_phys"][0] * 1.5
                - s2["modes"]["light"]["sidebar_phys"][0]) <= 3,
            "侧栏物理像素 150% = 100% × 1.5 "
            f"({s1['modes']['light']['sidebar_phys'][0]} → "
            f"{s2['modes']['light']['sidebar_phys'][0]})")

    expected = [f"{view}_scale{int(round(float(sc) * 100)):03d}_{mode}.png"
                for sc in ("1.0", "1.5")
                for mode in SHOT_MODES
                for view in ("sidebar", "home", "settings")]
    missing = [n for n in expected
               if not (shots_dir / n).exists()
               or (shots_dir / n).stat().st_size <= 0]
    all_ok &= check(not missing,
                    f"截图齐备: {len(expected)} 张 "
                    f"(100%/150% × 浅/深 × 侧栏/首页/设置页)" +
                    (f" 缺={missing}" if missing else ""))
    print(f"\n[截图路径] {shots_dir}")
    for name in expected:
        p = shots_dir / name
        if p.exists():
            print(f"  {name} ({p.stat().st_size}B)")

    print()
    if FAILED["v"] or not all_ok:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
