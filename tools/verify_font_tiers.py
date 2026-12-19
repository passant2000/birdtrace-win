# -*- coding: utf-8 -*-
"""全局字号自适应(分档)验证。

覆盖:
  [1] 档位参数: 窄/中/宽 S=1.00/1.10/1.20; 进入1120/1520, 退出1060/1460;
      NavItem 基准 14px → 14/15/17px; theme.py QSS 模板无硬编码 font-size,
      21 条 QSS 字号规则全量 = round(base × S);
      app/ui + app/theme 内联 font-size 11–19px 已全部收敛(theme.fpx +
      set_inline_style / HTML模板变量 / 富文本表达式), >=20px 保持固定,
      动态表达式(help_dialog A-/A+、icons {size})保持原样;
  [2] 纯函数分档/滞回: 阈值附近来回拖拽不振荡(1060~1120 / 1460~1520);
      860→1920→860 单调切档;
  [3] 子进程 QT_SCALE_FACTOR=1.0 与 1.5 分别运行(真实平台窗口,
      WA_DontShowOnScreen 精确控制逻辑尺寸):
      - 同一逻辑宽度在两档缩放下得同一档位;
      - 150% 下 width() 已是逻辑 px(1280 不是 1920 物理宽、也不是 853):
        不除 DPR, 1280→mid(若除DPR=853→narrow / 若乘DPR=1920→wide 都是错的);
      - 运行时实际字体像素 = round(base×S)(NavItem/AppTitle/Hint);
      - 切档只重刷 app.setStyleSheet(页面对象不变, 不整窗重建);
      - resize 防抖(150ms, 120–200ms 区间) + 运行时滞回不振荡 +
        860→1920→860 单调切档;
      - 侧栏允许滚动: NavItem 不截字/不压扁(最小高30保留/自然增高),
        选中项完整可见(含 1000×540 最小尺寸滚动场景);
  [3b] 内联字号随档位切换: 首页真实内联控件(步骤文字14/序号17/导览说明13/
      每日一鸟标签12)实测像素 = round(base×S); PageHeader 26px 与
      theme.fpx(22) 保持固定; 切窄/中/宽三档均校验;
  [4] 截图留档: 100%/150% × 窄/中/宽 × 浅/深 共12张侧栏截图 + 24张内页截图
      (首页/设置页各12张, 含 PageHeader 与内联字号控件)
      (默认 data/_accept/font_tier_shots/, 可用 --shots-dir 指定)。

用法:
  .venv/Scripts/python.exe -X utf8 tools/verify_font_tiers.py \
      [--shots-dir data/_accept/font_tier_shots]

父进程不建 QApplication, 分别拉起 QT_SCALE_FACTOR=1.0/1.5 子进程并比对结果。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import shutil
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}
WAIT_MS = 230                 # > 防抖 150ms + 余量
DEFAULT_SHOTS = PROJ / "data/_accept/font_tier_shots"

SHOT_TIERS = [("narrow", 1000), ("mid", 1280), ("wide", 1680)]
SHOT_WIDTHS = [w for _t, w in SHOT_TIERS]
WIDTH_TIERS = [860, 1000, 1119, 1120, 1280, 1519, 1520, 1680, 1920]

# 每个 QSS 字号基准对应的选择器(抓取该块里的 font-size Npx)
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

INLINE_FS_RE = re.compile(r"font-size\s*:\s*(\d+(?:\.\d+)?)px")


def check_inline_font_sources(theme) -> dict:
    """[1b] app/ui + app/theme 内联字号收敛静态检查。

    11–19px 正文/标签/标题内联字号不再出现硬编码字面量; >=20px 设计元素
    保持固定; help_dialog/icons 的动态表达式保持原样; 校验 fpx 标记解析。
    """
    print("\n[1b] 内联字号收敛: 11–19px 随档位 / >=20px 固定 / 动态保留")
    files = sorted(
        [p for p in (PROJ / "app/ui").rglob("*.py")]
        + [p for p in (PROJ / "app/theme").rglob("*.py")
           if p.name != "theme.py"])
    low, fixed = [], []
    for p in files:
        rel = p.relative_to(PROJ).as_posix()
        for ln, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            for m in INLINE_FS_RE.finditer(line):
                v = float(m.group(1))
                if 11 <= v <= 19:
                    low.append(f"{rel}:{ln}:{v:g}px")
                else:
                    fixed.append((rel, ln, v))
    check(not low,
          "app/ui + app/theme 无硬编码 11–19px 内联字号"
          + (f" 残留={low[:6]}" if low else " (已全部收敛)"))
    check(bool(fixed) and all(v >= 20 for _r, _ln, v in fixed),
          f">=20px 设计元素字号保持固定 ({len(fixed)} 处, 值="
          f"{sorted({int(v) for _r, _ln, v in fixed})})")
    help_src = (PROJ / "app/ui/help_dialog.py").read_text(encoding="utf-8")
    icons_src = (PROJ / "app/theme/icons.py").read_text(encoding="utf-8")
    dyn_ok = all(s in help_src for s in (
        "font-size:{font_px}px",
        "font-size:{max(11, font_px - 2)}px",
        "font-size:{font_px + 1}px",
        "font-size:{max(11, int(font_px) - 1)}px")) \
        and "font-size:{size}px" in icons_src
    check(dyn_ok, "动态字号表达式保留未改(help_dialog A-/A+ 与 icons {size}px)")
    for tier, s in theme.FONT_TIER_SCALE.items():
        want14 = int(round(14 * s))
        got = theme.resolve_inline_fonts(
            f"font-size:{theme.fpx(14)}px;", tier)
        fixed_res = theme.resolve_inline_fonts(
            f"font-size:{theme.fpx(22)}px;", tier)
        html_res = theme.resolve_inline_fonts(
            "font-size:__BT_FPX11__px;", tier)
        dyn_res = theme.resolve_inline_fonts(
            "font-size:{font_px}px;", tier)
        check(got == f"font-size:{want14}px;"
              and fixed_res == "font-size:22px;"
              and html_res == f"font-size:{int(round(11 * s))}px;"
              and dyn_res == "font-size:{font_px}px;",
              f"{tier}: fpx(14)→{want14}px / fpx(22) 固定 22px / "
              f"HTML标记11→{int(round(11 * s))}px / 动态表达式原样")
    fpx_n = sum(p.read_text(encoding="utf-8").count("theme.fpx(")
                for p in files)
    inline_n = sum(p.read_text(encoding="utf-8").count("theme.set_inline_style(")
                   for p in files)
    html_n = sum(p.read_text(encoding="utf-8").count("__BT_FPX")
                 for p in files)
    check(fpx_n >= 200 and inline_n >= 200 and html_n >= 6,
          f"内联收敛接入: theme.fpx {fpx_n} 处 / set_inline_style "
          f"{inline_n} 处 / HTML模板变量 {html_n} 处")
    return {"fpx": fpx_n, "inline": inline_n, "html": html_n,
            "fixed": len(fixed)}


def find_home_inline_controls(home):
    """首页里稳定的内联字号控件(文本→基准px), 供档位切换实测。"""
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


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True
    return bool(cond)


def nav_no_clip(win) -> bool:
    """每个 NavItem 不截字/不被压扁: 文字宽 ≤ 内容宽(padding 左右14),
    高度 ≥ max(30, 字体高+8-1)(最小高30保留, 宽档允许自然增高)。"""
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
    """当前选中导航项完整落在导航可视区内。"""
    cur = next((b for b in win._nav_buttons.values() if b.isChecked()), None)
    if cur is None:
        return False
    vp = win.nav_scroll.viewport()
    top = cur.mapTo(vp, cur.rect().topLeft()).y()
    bot = cur.mapTo(vp, cur.rect().bottomRight()).y()
    return top >= 0 and bot <= vp.height()


def qss_font_for(qss: str, key: str):
    m = re.search(SELECTOR_FONT_PATTERNS[key], qss)
    return int(m.group(1)) if m else None


def check_static_qss(theme) -> dict[str, int]:
    """[1] 档位常量 + QSS 全量字号 = round(基准 × S)。返回 NavItem 三档字号。"""
    print("\n[1] 档位参数 / QSS 字号 = round(基准 × S)")
    check(theme.FONT_TIER_SCALE == {"narrow": 1.00, "mid": 1.10, "wide": 1.20},
          f"档位系数 S = 1.00/1.10/1.20 ({theme.FONT_TIER_SCALE})")
    check(theme.FONT_TIER_ENTER == {"mid": 1120, "wide": 1520}
          and theme.FONT_TIER_EXIT == {"mid": 1060, "wide": 1460},
          f"进入阈值 {theme.FONT_TIER_ENTER} / 退出阈值 {theme.FONT_TIER_EXIT}"
          " (滞回带宽 60 逻辑 px)")
    check(theme.NAV_ITEM_FONT_BASE == 14,
          f"NavItem 基准常量 = 14px ({theme.NAV_ITEM_FONT_BASE})")
    src = (PROJ / "app/theme/theme.py").read_text(encoding="utf-8")
    check(not re.search(r"font-size:\s*\d+px", src),
          "theme.py QSS 模板已无硬编码 font-size(全部走基准×S)")
    check(len(theme.FONT_BASE) == len(SELECTOR_FONT_PATTERNS),
          f"QSS 字号基准清单 {len(theme.FONT_BASE)} 项 = 校验选择器 "
          f"{len(SELECTOR_FONT_PATTERNS)} 项")

    nav_px = {}
    for tier, s in theme.FONT_TIER_SCALE.items():
        qss = theme.build_qss("light", tier)
        bad = []
        for key in SELECTOR_FONT_PATTERNS:
            got = qss_font_for(qss, key)
            want = int(round(theme.FONT_BASE[key] * s))
            if got != want:
                bad.append(f"{key}:{got}!={want}")
        check(not bad,
              f"{tier}(S={s}): {len(SELECTOR_FONT_PATTERNS)} 条 QSS 字号均 = "
              f"round(base×S)" + (f" 不符={bad}" if bad else ""))
        # scaled_font_px 公式与独立 round(base×S) 一致
        formula_bad = [k for k, b in theme.FONT_BASE.items()
                       if theme.scaled_font_px(b, tier) != int(round(b * s))]
        check(not formula_bad, f"{tier}: scaled_font_px 与 round(base×S) 一致")
        nav_px[tier] = qss_font_for(qss, "nav_item")
    check([nav_px[t] for t in ("narrow", "mid", "wide")] == [14, 15, 17],
          f"NavItem 三档字号 round(14×S) = 14/15/17 ({nav_px})")
    return nav_px


def check_tier_function(theme):
    """[2] 纯函数: 初始分档/滞回/单调切档。"""
    print("\n[2] 纯函数分档 / 滞回 / 860→1920→860 单调")
    expect = [(860, "narrow"), (1000, "narrow"), (1119, "narrow"),
              (1120, "mid"), (1280, "mid"), (1519, "mid"),
              (1520, "wide"), (1680, "wide"), (1920, "wide")]
    got = [(w, theme.tier_for_width(w)) for w in WIDTH_TIERS]
    check(got == expect, f"初始分档(进入阈值): {got}")

    # 中档滞回带 1060~1120: 进1120 / 退1060; 来回拖拽不振荡
    cur = "narrow"
    trace = []
    ok = True
    for w, want in [(1120, "mid"), (1130, "mid"), (1110, "mid"),
                    (1070, "mid"), (1060, "mid"), (1059, "narrow"),
                    (1070, "narrow"), (1119, "narrow"), (1120, "mid"),
                    (1110, "mid")]:
        cur = theme.tier_for_width(w, cur)
        trace.append((w, cur))
        ok &= (cur == want)
    check(ok, f"中档滞回(进1120/退1060)来回拖拽不振荡: {trace}")

    cur = "mid"
    trace = []
    ok = True
    for w, want in [(1520, "wide"), (1530, "wide"), (1500, "wide"),
                    (1470, "wide"), (1460, "wide"), (1459, "mid"),
                    (1470, "mid"), (1519, "mid"), (1520, "wide")]:
        cur = theme.tier_for_width(w, cur)
        trace.append((w, cur))
        ok &= (cur == want)
    check(ok, f"宽档滞回(进1520/退1460)来回拖拽不振荡: {trace}")

    check(theme.tier_for_width(860, "wide") == "narrow"
          and theme.tier_for_width(1920, "narrow") == "wide",
          "直接跨档跳变: wide+860→narrow / narrow+1920→wide")

    idx = {"narrow": 0, "mid": 1, "wide": 2}
    cur = None
    asc = []
    for w in range(860, 1921, 20):
        cur = theme.tier_for_width(w, cur)
        asc.append((w, cur))
    mono_up = all(idx[asc[i][1]] <= idx[asc[i + 1][1]]
                  for i in range(len(asc) - 1))
    up_tiers = [t for _w, t in asc]
    check(mono_up and up_tiers[0] == "narrow" and up_tiers[-1] == "wide"
          and "mid" in up_tiers,
          f"纯函数 860→1920 单调升档: {_compact(asc)}")
    cur = None
    desc = []
    for w in range(1920, 859, -20):
        cur = theme.tier_for_width(w, cur)
        desc.append((w, cur))
    mono_dn = all(idx[desc[i][1]] >= idx[desc[i + 1][1]]
                  for i in range(len(desc) - 1))
    dn_tiers = [t for _w, t in desc]
    check(mono_dn and dn_tiers[0] == "wide" and dn_tiers[-1] == "narrow"
          and "mid" in dn_tiers,
          f"纯函数 1920→860 单调降档: {_compact(desc)}")


def _compact(trace):
    """把长阶梯序列压成 [(起宽, 档位), ...] 便于阅读。"""
    out = []
    for w, t in trace:
        if not out or out[-1][1] != t:
            out.append((w, t))
    return out


def child_main(scale_s: str, shots_dir: Path) -> int:
    os.environ.pop("QT_QPA_PLATFORM", None)
    scale = float(scale_s)
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QFrame, QLabel

    app = QApplication([sys.argv[0]])
    from app import i18n, theme
    from app.ui import main_window as mw
    from app.db import Library

    i18n.set_lang("zh")
    print(f"\n================ 子进程 QT_SCALE_FACTOR={scale_s} ================")
    nav_px = check_static_qss(theme)
    check_tier_function(theme)
    check_inline_font_sources(theme)
    check(120 <= mw.FONT_TIER_DEBOUNCE_MS <= 200,
          f"resize 防抖 {mw.FONT_TIER_DEBOUNCE_MS}ms 在 120–200ms 区间")

    root = Path(tempfile.mkdtemp(prefix="birdtrace-font-tier-"))
    lib = Library(root)
    lib.fill_species()
    summary = {
        "scale": scale,
        "dpr": None,
        "nav_px": nav_px,
        "width_tiers": {str(w): theme.tier_for_width(w) for w in WIDTH_TIERS},
        "runtime_width_tiers": {},
        "shots": {},
        "debounce_ms": mw.FONT_TIER_DEBOUNCE_MS,
    }
    try:
        for theme_mode in ("light", "dark"):
            print(f"\n[3] 运行时 主题={theme_mode} 缩放={scale_s}")
            theme.apply_theme(app, theme_mode)
            i18n.set_lang("zh")
            from app.ui.main_window import MainWindow
            win = MainWindow(lib, PROJ / "assets")
            win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            win.show()
            for _ in range(4):
                app.processEvents()
            dpr = win.devicePixelRatioF()
            summary["dpr"] = dpr
            check(abs(dpr - scale) < 0.01,
                  f"devicePixelRatio={dpr:.2f} (期望{scale:.2f})")
            check(win.width() == 1280 and theme.current_font_tier() == "mid"
                  and win._font_tier == "mid",
                  f"初始 show 后档位评估: 逻辑宽{win.width()} → "
                  f"{theme.current_font_tier()} (期望 mid)")
            if dpr > 1.01:
                divided = int(win.width() / dpr)
                physical = int(win.width() * dpr)
                check(theme.tier_for_width(divided) == "narrow"
                      and theme.tier_for_width(physical) == "wide"
                      and theme.current_font_tier() == "mid",
                      f"{int(round(scale * 100))}% 不除DPR: 逻辑宽{win.width()}"
                      f"→mid (除DPR={divided}→narrow/错, "
                      f"物理宽={physical}→wide/错)")

            # ---- [3b] 内联字号随档位切换(首页真实内联控件 + 固定字号) ----
            print(f"\n[3b] 内联字号随档位切换(主题={theme_mode} 缩放={scale_s})")
            win.switch_to("home")
            for _ in range(4):
                app.processEvents()
            home = win.pages["home"]
            probe_fixed = QLabel()
            theme.set_inline_style(
                probe_fixed, f"font-size:{theme.fpx(22)}px;")
            for tier, width in SHOT_TIERS:
                s = theme.FONT_TIER_SCALE[tier]
                win.resize(width, 820)
                QTest.qWait(WAIT_MS)
                for _ in range(4):
                    app.processEvents()
                cur_tier = theme.current_font_tier()
                ctrls = find_home_inline_controls(home)
                check(cur_tier == tier,
                      f"内联抽查前档位={cur_tier}(期望{tier})")
                keys = ["step_lab", "step_mark", "tour_detail"]
                if "daily_tag" in ctrls:
                    keys.append("daily_tag")
                found = [k for k in keys if k in ctrls]
                check(len(found) >= 3,
                      f"{tier}: 抽查到 {len(found)} 个 11–19px 内联控件 "
                      f"{found}")
                for k in found:
                    lab, base = ctrls[k]
                    want = int(round(base * s))
                    got = lab.font().pixelSize()
                    check(got == want,
                          f"{tier}: {k} 内联字号 {got}px = "
                          f"round({base}×{s})={want}px")
                title = home.title.title_label
                check(title.font().pixelSize() == 26,
                      f"{tier}: PageHeader 标题 26px 固定不缩放 "
                      f"({title.font().pixelSize()}px)")
                check("font-size:22px" in probe_fixed.styleSheet(),
                      f"{tier}: fpx(22) >=20px 保持固定 22px 未随档位变化")
                sc = int(round(scale * 100))
                iname = (f"inner_home_scale{sc:03d}_{theme_mode}_"
                         f"{tier}_w{width}.png")
                pm_in = win.centralWidget().grab()
                iout = shots_dir / iname
                saved_in = bool(pm_in is not None
                                and pm_in.save(str(iout), "PNG"))
                isize = iout.stat().st_size if iout.exists() else 0
                summary.setdefault("inner_shots", {})[iname] = [
                    pm_in.width() if pm_in else 0,
                    pm_in.height() if pm_in else 0, isize]
                check(saved_in and iout.exists() and isize > 0,
                      f"{tier}/{theme_mode}: 首页内页截图 {iname} "
                      f"({pm_in.width() if pm_in else 0}×"
                      f"{pm_in.height() if pm_in else 0}px, {isize}B)")

            root_widget = win.centralWidget()
            home_page = win.pages["home"]
            for tier, width in SHOT_TIERS:
                s = theme.FONT_TIER_SCALE[tier]
                win.resize(width, 820)
                QTest.qWait(WAIT_MS)
                for _ in range(4):
                    app.processEvents()
                cur_tier = theme.current_font_tier()
                summary["runtime_width_tiers"][str(width)] = cur_tier
                check(win.width() == width and cur_tier == tier
                      and win._font_tier == tier,
                      f"{width}×820: 逻辑宽{win.width()} → 档位{cur_tier} "
                      f"(期望{tier}, S={s})")

                nav_btn = win._nav_buttons["home"]
                want_nav = int(round(theme.NAV_ITEM_FONT_BASE * s))
                check(nav_btn.font().pixelSize() == want_nav,
                      f"{tier}: NavItem 实际字体 "
                      f"{nav_btn.font().pixelSize()}px = "
                      f"round(14×{s})={want_nav}px")
                title = win.findChild(QLabel, "AppTitle")
                want_title = int(round(theme.FONT_BASE["app_title"] * s))
                check(title is not None
                      and title.font().pixelSize() == want_title,
                      f"{tier}: AppTitle 实际字体 "
                      f"{title.font().pixelSize() if title else None}px = "
                      f"round(20×{s})={want_title}px")
                hint = win.findChild(QLabel, "Hint")
                want_hint = int(round(theme.FONT_BASE["hint"] * s))
                check(hint is not None
                      and hint.font().pixelSize() == want_hint,
                      f"{tier}: Hint 实际字体 "
                      f"{hint.font().pixelSize() if hint else None}px = "
                      f"round(12×{s})={want_hint}px")

                qss_nav = qss_font_for(app.styleSheet(), "nav_item")
                check(qss_nav == want_nav,
                      f"{tier}: app.styleSheet() 已重刷 NavItem={qss_nav}px")
                check(win.centralWidget() is root_widget
                      and win.pages["home"] is home_page,
                      f"{tier}: 切档仅重刷 QSS, 未整窗重建(页面对象不变)")
                check(nav_no_clip(win),
                      f"{tier}: NavItem 不截字/不压扁 "
                      f"(font={nav_btn.font().pixelSize()}px, "
                      f"h={nav_btn.height()}, fm={nav_btn.fontMetrics().height()})")

                if tier == "narrow":
                    # 首次切到最底部「设置」: 验证 switch_to 滚入可视区
                    win.switch_to("settings")
                    for _ in range(4):
                        app.processEvents()
                check(nav_selected_visible(win),
                      f"{tier}: 当前选中项完整可见 "
                      f"(max={win.nav_scroll.verticalScrollBar().maximum()})")

                side = win.findChild(QFrame, "Sidebar")
                pm = side.grab() if side is not None else None
                name = (f"sidebar_scale{int(round(scale * 100)):03d}_"
                        f"{theme_mode}_{tier}_w{width}.png")
                out = shots_dir / name
                saved = bool(pm is not None and pm.save(str(out), "PNG"))
                size = out.stat().st_size if out.exists() else 0
                summary["shots"][name] = [
                    pm.width() if pm else 0, pm.height() if pm else 0, size]
                check(saved and out.exists() and size > 0,
                      f"{tier}/{theme_mode}: 侧栏截图 {name} "
                      f"({pm.width() if pm else 0}×{pm.height() if pm else 0}px, "
                      f"{size}B)")
                pw, ph = int(round(190 * dpr)), int(round(820 * dpr))
                check(pm is not None and abs(pm.width() - pw) <= 2
                      and abs(pm.height() - ph) <= 2,
                      f"截图物理像素随DPR缩放 "
                      f"({pm.width() if pm else 0}×{pm.height() if pm else 0} "
                      f"vs {pw}×{ph})")
                # 内页截图: 设置页(标签列/卡片; PageHeader 固定 26px)
                sc = int(round(scale * 100))
                iname = (f"inner_settings_scale{sc:03d}_{theme_mode}_"
                         f"{tier}_w{width}.png")
                pm_in = win.centralWidget().grab()
                iout = shots_dir / iname
                saved_in = bool(pm_in is not None
                                and pm_in.save(str(iout), "PNG"))
                isize = iout.stat().st_size if iout.exists() else 0
                summary.setdefault("inner_shots", {})[iname] = [
                    pm_in.width() if pm_in else 0,
                    pm_in.height() if pm_in else 0, isize]
                check(saved_in and iout.exists() and isize > 0,
                      f"{tier}/{theme_mode}: 设置页内页截图 {iname} "
                      f"({pm_in.width() if pm_in else 0}×"
                      f"{pm_in.height() if pm_in else 0}px, {isize}B)")

            if theme_mode == "light":
                # ---- 最小尺寸侧栏滚动 ----
                win.resize(1000, 540)
                QTest.qWait(WAIT_MS)
                for _ in range(4):
                    app.processEvents()
                sb = win.nav_scroll.verticalScrollBar()
                check(theme.current_font_tier() == "narrow"
                      and sb.maximum() > 0,
                      f"1000×540 最小尺寸: 档位narrow, 侧栏允许滚动 "
                      f"(max={sb.maximum()}, 内容{win.nav_scroll.widget().sizeHint().height()}"
                      f"/视口{win.nav_scroll.viewport().height()})")
                check(nav_selected_visible(win),
                      "1000×540 选中「设置」完整可见(滚动补齐)")
                check(nav_no_clip(win),
                      "1000×540 NavItem 仍不截字/不压扁(最小高30/自然增高)")
                win.switch_to("home")
                for _ in range(4):
                    app.processEvents()
                check(nav_selected_visible(win),
                      "1000×540 切回「首页」完整可见(滚回顶部)")

                # ---- 防抖 ----
                print("\n[4] resize 防抖 + 运行时滞回 + 860→1920→860 单调")
                win.resize(1000, 820)
                QTest.qWait(WAIT_MS)
                app.processEvents()
                check(theme.current_font_tier() == "narrow", "起点 1000→narrow")
                win.resize(1280, 820)
                app.processEvents()
                check(theme.current_font_tier() == "narrow",
                      "resize 后立即: 档位仍 narrow(未绕过防抖立刻重刷)")
                QTest.qWait(WAIT_MS)
                app.processEvents()
                check(theme.current_font_tier() == "mid",
                      f"等待>{mw.FONT_TIER_DEBOUNCE_MS}ms 后: 1280→mid")
                # 连续拖动: 每次 resize 重启防抖; 首次被拖过 150ms 也不应提前切档
                win.resize(1000, 820)
                QTest.qWait(WAIT_MS)
                app.processEvents()
                win.resize(1200, 820)
                app.processEvents()
                QTest.qWait(60)
                win.resize(1400, 820)
                app.processEvents()
                QTest.qWait(60)
                win.resize(1300, 820)
                app.processEvents()
                QTest.qWait(60)
                check(theme.current_font_tier() == "narrow",
                      "连续拖动中(每次 resize 重启防抖)不提前切档")
                QTest.qWait(WAIT_MS)
                app.processEvents()
                check(theme.current_font_tier() == "mid"
                      and win.width() == 1300,
                      "拖动停在 1300 → 防抖到期后切 mid")

                # ---- 运行时滞回: 中档 ----
                win.resize(1000, 820)
                QTest.qWait(WAIT_MS)
                app.processEvents()
                check(theme.current_font_tier() == "narrow", "滞回起点 1000→narrow")
                for w, want in [(1120, "mid"), (1100, "mid"), (1065, "mid"),
                                (1050, "narrow"), (1100, "narrow"),
                                (1125, "mid")]:
                    win.resize(w, 820)
                    QTest.qWait(WAIT_MS)
                    app.processEvents()
                    got = theme.current_font_tier()
                    check(got == want,
                          f"运行时中档滞回: w={w} → {got} (期望{want})")
                # ---- 运行时滞回: 宽档 ----
                for w, want in [(1520, "wide"), (1500, "wide"), (1470, "wide"),
                                (1455, "mid"), (1490, "mid"), (1525, "wide")]:
                    win.resize(w, 820)
                    QTest.qWait(WAIT_MS)
                    app.processEvents()
                    got = theme.current_font_tier()
                    check(got == want,
                          f"运行时宽档滞回: w={w} → {got} (期望{want})")

                # ---- 运行时 860→1920→860 单调 ----
                idx = {"narrow": 0, "mid": 1, "wide": 2}
                asc_w = [860, 1000, 1120, 1300, 1520, 1700, 1920]
                asc = []
                for w in asc_w:
                    win.resize(w, 820)
                    QTest.qWait(WAIT_MS)
                    app.processEvents()
                    asc.append((w, theme.current_font_tier()))
                mono_up = all(idx[asc[i][1]] <= idx[asc[i + 1][1]]
                              for i in range(len(asc) - 1))
                check(mono_up and asc[0][1] == "narrow"
                      and asc[-1][1] == "wide" and "mid" in [t for _w, t in asc],
                      f"运行时 860→1920 单调升档: {asc}")
                desc_w = [1920, 1700, 1520, 1300, 1120, 1000, 860]
                desc = [(1920, asc[-1][1])]
                for w in desc_w[1:]:
                    win.resize(w, 820)
                    QTest.qWait(WAIT_MS)
                    app.processEvents()
                    desc.append((w, theme.current_font_tier()))
                mono_dn = all(idx[desc[i][1]] >= idx[desc[i + 1][1]]
                              for i in range(len(desc) - 1))
                check(mono_dn and desc[0][1] == "wide"
                      and desc[-1][1] == "narrow"
                      and "mid" in [t for _w, t in desc],
                      f"运行时 1920→860 单调降档: {desc}")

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
    stale = list(shots_dir.glob("sidebar_scale*.png")) \
        + list(shots_dir.glob("inner_*.png"))
    for p in stale:
        p.unlink()
    print(f"[截图目录] {shots_dir} (清理旧截图 {len(stale)} 张)")

    rc1, s1 = run_child("1.0", shots_dir)
    rc2, s2 = run_child("1.5", shots_dir)

    print("\n[5] 跨缩放比对 (100% vs 150%)")
    check(rc1 == 0, "100% 子进程全部通过")
    check(rc2 == 0, "150% 子进程全部通过")
    check(s1 is not None and s2 is not None, "两子进程摘要可解析")
    if s1 and s2:
        check(abs(s1["dpr"] - 1.0) < 0.01 and abs(s2["dpr"] - 1.5) < 0.01,
              f"DPR: 100%→{s1['dpr']}, 150%→{s2['dpr']}")
        same = [str(w) for w in WIDTH_TIERS
                if s1["width_tiers"].get(str(w)) == s2["width_tiers"].get(str(w))]
        check(len(same) == len(WIDTH_TIERS),
              f"同一逻辑宽度 100%/150% 档位一致 "
              f"({s1['width_tiers']})")
        rt_same = all(
            s1["runtime_width_tiers"].get(str(w))
            == s2["runtime_width_tiers"].get(str(w))
            for w in SHOT_WIDTHS)
        check(rt_same,
              f"运行时 1000/1280/1680 档位一致: "
              f"100%={s1['runtime_width_tiers']} "
              f"150%={s2['runtime_width_tiers']}")
        want_nav = {"narrow": 14, "mid": 15, "wide": 17}
        check(s1["nav_px"] == want_nav and s2["nav_px"] == want_nav,
              f"NavItem 字号两缩放一致: {s1['nav_px']} / {s2['nav_px']}")
        expected = [f"sidebar_scale{int(round(sc * 100)):03d}_{mode}_"
                    f"{tier}_w{width}.png"
                    for sc in (1.0, 1.5)
                    for mode in ("light", "dark")
                    for tier, width in SHOT_TIERS]
        missing = []
        for name in expected:
            p = shots_dir / name
            if not p.exists() or p.stat().st_size <= 0:
                missing.append(name)
        check(not missing,
              f"侧栏截图齐备: {len(expected)} 张 "
              f"(100%/150% × 窄/中/宽 × 浅/深)" +
              (f" 缺={missing}" if missing else ""))
        expected_inner = [
            f"inner_{page}_scale{int(round(sc * 100)):03d}_{mode}_"
            f"{tier}_w{width}.png"
            for sc in (1.0, 1.5)
            for mode in ("light", "dark")
            for tier, width in SHOT_TIERS
            for page in ("home", "settings")]
        missing_inner = [name for name in expected_inner
                         if not (shots_dir / name).exists()
                         or (shots_dir / name).stat().st_size <= 0]
        check(not missing_inner,
              f"内页截图齐备: {len(expected_inner)} 张 "
              f"(首页/设置 × 100%/150% × 窄/中/宽 × 浅/深)" +
              (f" 缺={missing_inner}" if missing_inner else ""))
        check(len(s1.get("inner_shots", {})) == len(expected_inner) // 2
              and len(s2.get("inner_shots", {})) == len(expected_inner) // 2,
              f"内页截图摘要: 100%="
              f"{len(s1.get('inner_shots', {}))} 150%="
              f"{len(s2.get('inner_shots', {}))}")
        print(f"\n[截图路径] {shots_dir}")
        for name in expected:
            p = shots_dir / name
            if p.exists():
                print(f"  {name} ({p.stat().st_size}B)")
        for name in expected_inner:
            p = shots_dir / name
            if p.exists():
                print(f"  {name} ({p.stat().st_size}B)")

    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
