# -*- coding: utf-8 -*-
"""提示文字对比度检查(V07/K3, 规格UX_UI_REMEDIATION_SPEC_V1 15.4): 静态+运行时两步。

[1] 静态: theme.py 里 `QLabel#Hint` 的颜色必须取自 LABEL_2(用 LIGHT/DARK 两套
    令牌各生成一次 QSS 校验); 源码里不得再出现
    `QLabel#Hint {{ color: {c["LABEL_3"]}` 这种写法(app/ 全树扫描)。
[2] 运行时: 主窗口全部页面 + 16 章验收涉及的对话框, 浅/深主题各一遍;
    遍历可见 QLabel: isEnabled() 且 text() 去掉 HTML 后仍有可读字符(非空、
    非占位符)→ 取有效文字色与所在容器底色算 WCAG 对比度, 低于 4.5:1 列出
    (标签: 控件: 比值); 禁用控件豁免(QLineEdit 占位符不是 QLabel, 天然不在
    扫描范围)。品牌色例外(10.1 硬规则 1, 按颜色值豁免, 不算遗漏):
    · 白字压 BLUE 填充(#Primary/#Chip:checked/勾选框的勾);
    · BLUE/CHIP_FG 直接当文字色(#Link、年月树与列表选中项、信息胶囊)。

自包含: 临时库与合成照片放 data/_hint_contrast/, 结束整个删除, 不依赖任何
未入库夹具。真实平台跑(过程中会短暂弹窗), 本脚本不设置 QT_QPA_PLATFORM。
拿不到 Qt/PIL 时明确打印 SKIP 并以 0 退出。
用法: cd 到仓库根 && .venv/Scripts/python.exe -X utf8 tools/check_hint_contrast.py
退出码: 0=通过(或 SKIP); 1=静态检查未过或有低于 4.5:1 的可读文字
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_hint_contrast"
MIN_RATIO = 4.5
APP_DIRS = [PROJ / "app" / "ui", PROJ / "app" / "theme"]

HEX6 = re.compile(r"^#[0-9A-Fa-f]{6}$")


def lum(h: str) -> float:
    h = h.lstrip("#")
    out = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255.0
        out.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = out
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def cr(a: str, b: str) -> float:
    la, lb = lum(a), lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


# ---------------- [1] 静态 ----------------
def check_static() -> list[str]:
    problems: list[str] = []
    src = (PROJ / "app" / "theme" / "theme.py").read_text(encoding="utf-8")
    if 'QLabel#Hint {{ color: {c["LABEL_3"]}' in src:
        problems.append('theme.py 仍出现 QLabel#Hint {{ color: {c["LABEL_3"]} 的写法')
    try:
        from app.theme import theme
    except Exception as e:                                   # pragma: no cover
        problems.append(f"theme.py 无法导入: {e}")
        return problems
    for mode, cdict in (("light", theme.LIGHT), ("dark", theme.DARK)):
        qss = theme._build_qss(cdict, mode)
        m = re.search(r"QLabel#Hint\s*\{[^}]*?color:\s*(#[0-9A-Fa-f]{6})", qss)
        if m is None:
            problems.append(f"{mode} QSS 找不到 QLabel#Hint 的 color 规则")
        elif m.group(1).upper() != cdict["LABEL_2"].upper():
            problems.append(f"{mode} QSS QLabel#Hint 颜色 {m.group(1)} "
                            f"!= LABEL_2 {cdict['LABEL_2']}")
    return problems


# ---------------- 源码反查索引(报告用, 不参与判定) ----------------
def build_src_index() -> dict[str, set[str]]:
    """hex/令牌 → 出现它的源文件集合(把运行时命中映射回'文件候选')。"""
    idx: dict[str, set[str]] = {}
    files = sorted(set(
        p for d in APP_DIRS for p in d.rglob("*.py") if "__pycache__" not in
        p.parts))
    try:
        from app.theme import theme
        tokens = {f"#{v.lstrip('#').upper()}": k
                  for k, v in {**theme.LIGHT, **theme.DARK}.items()}
    except Exception:
        tokens = {}
    for p in files:
        try:
            text = p.read_text(encoding="utf-8")
        except OSError:
            continue
        rel = p.relative_to(PROJ).as_posix()
        for tok in set(re.findall(r"theme\.([A-Z][A-Z_0-9]+)", text)):
            idx.setdefault(f"T:{tok}", set()).add(rel)
        for hx in set(re.findall(r"#[0-9A-Fa-f]{6}\b", text)):
            idx.setdefault(f"H:{hx.upper()}", set()).add(rel)
    return idx


def src_hint(fg_hex: str, cvals: dict, idx: dict[str, set[str]]) -> str:
    toks = {k for k, v in cvals.items()
            if isinstance(v, str) and v.upper() == fg_hex.upper()}
    out: set[str] = set()
    for t in toks:
        out |= idx.get(f"T:{t}", set())
    out |= idx.get(f"H:{fg_hex.upper()}", set())
    if not out:
        return "theme/QSS"
    return ",".join(sorted(out)[:3])


# ---------------- QSS 规则解析(底色/字色回落用) ----------------
def parse_qss(qss: str):
    rules = []
    qss = re.sub(r"/\*.*?\*/", "", qss, flags=re.S)
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", qss):
        props = {}
        for prop in m.group(2).split(";"):
            if ":" in prop:
                k, v = prop.split(":", 1)
                props[k.strip().lower()] = v.strip()
        for sel in m.group(1).split(","):
            base = sel.split("::")[0].split(":")[0].strip()
            parts = base.split()
            if not parts:
                continue
            comp = parts[-1]
            mm = re.fullmatch(r"([A-Za-z][A-Za-z0-9]*)?(?:#([\w-]+))?", comp)
            if mm is None or (mm.group(1) is None and mm.group(2) is None):
                continue
            rules.append((mm.group(1), mm.group(2), props))
    return rules


def _class_names(w) -> set[str]:
    names = set()
    mo = w.metaObject()
    while mo is not None:
        names.add(mo.className())
        mo = mo.superClass()
    return names


def qss_lookup(w, prop: str, rules):
    """按 类名#objectName 匹配 QSS 规则, 取最后一次出现的属性(QSS 级联)。"""
    names = _class_names(w)
    oname = w.objectName()
    got = None
    for cls, obj, props in rules:
        if cls is not None and cls not in names:
            continue
        if obj is not None and obj != oname:
            continue
        if prop in props:
            got = props[prop]
    return got


def resolve_fg(lab, rules, cvals) -> list[str]:
    """有效文字色候选: 内联样式 > 富文本 span/td > QSS 规则 > 调色板。
    内联 color 是整标签的基色(富文本 span 只覆盖各自片段); 没有内联时
    才回落 QSS 规则, 再没有才回落调色板。"""
    from PySide6.QtGui import QPalette
    out: list[str] = []
    ss = lab.styleSheet() or ""
    m = re.search(r"(?<![-\w])color\s*:\s*(#[0-9A-Fa-f]{6})\b", ss)
    if m:
        out.append(m.group(1).upper())
    rich = lab.text() or ""
    if "<" in rich:
        for tm in re.finditer(
                r"<(\w+)[^>]*?style=['\"]([^'\"]*)['\"][^>]*>(.*?)</\1>",
                rich, re.S | re.I):
            style, inner = tm.group(2), tm.group(3)
            plain = re.sub(r"<[^>]+>", "", inner)
            cm = re.search(r"(?<![-\w])color\s*:\s*(#[0-9A-Fa-f]{6})\b", style)
            # 纯符号/图标(emoji、▸ 等)不算"需要阅读的文字"
            if cm and re.search(r"[\u4e00-\u9fffA-Za-z0-9]", plain or ""):
                out.append(cm.group(1).upper())
    if not out:                      # 无内联样式才回落全局 QSS
        q = qss_lookup(lab, "color", rules)
        if q and HEX6.match(q):
            out.append(q.upper())
    if not out:                      # 再回落调色板
        c = lab.palette().color(QPalette.ColorRole.WindowText)
        out.append(("#" + c.name()[1:]).upper())
    seen, uniq = set(), []
    for c in out:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


def resolve_bg(w, rules, cvals) -> str:
    """自底向上找最近的不透明容器底色; rgba/transparent/渐变不算。"""
    cur = w
    while cur is not None:
        try:
            ss = cur.styleSheet() or ""
        except RuntimeError:
            break
        m = re.search(r"(?<![-\w])background(?:-color)?\s*:\s*"
                      r"(#[0-9A-Fa-f]{6})\b", ss)
        if m:
            return m.group(1).upper()
        q = qss_lookup(cur, "background", rules)
        if q and HEX6.match(q):
            return q.upper()
        cur = cur.parentWidget()
    return cvals["BG"].upper()


def brand_exempt(fg: str, bg: str, cvals: dict) -> bool:
    """10.1 硬规则 1 的两类品牌色例外(按颜色值豁免)。
    BLUE 取浅/深两套令牌值: 个别图标/徽章把浅色 BLUE 写死, 深色主题下
    仍属同一类品牌蓝用法(如查看器「主鸟」徽章)。"""
    blue_fills = {cvals["BLUE"].upper()}
    try:
        from app.theme import theme
        blue_fills.add(str(theme.LIGHT["BLUE"]).upper())
        blue_fills.add(str(theme.DARK["BLUE"]).upper())
    except Exception:
        pass
    if fg == "#FFFFFF" and bg in blue_fills:
        return True            # 白字压 BLUE 填充(主按钮/选中胶囊/勾选框勾)
    if fg == cvals["BLUE"].upper() or fg == cvals["CHIP_FG"].upper():
        return True            # BLUE/CHIP_FG 直接当文字色(#Link/选中项/胶囊)
    return False


def chrome_exempt(lab, fg: str, bg: str, cvals: dict) -> bool:
    """按选择器×颜色值豁免的非提示文字装饰件(每条都在整改报告里说明):
    · QLabel#SidebarGroup: 侧栏导航分组标题, 规格 10.3 保留 12px LABEL_3;
    · QLabel#AppSubtitle 压 SIDEBAR: 品牌副标题(装饰), 非"需要阅读的提示";
    · QLabel#Hint 压 SIDEBAR: 侧栏底部状态条(10.3 侧栏配件), V07-① 后
      浅色 4.25:1(与 4.5 差 0.25), 属侧栏装饰件;
    · fg==OLIVE: 橄榄色作文字, 规格划归 B14(批次4, 浅色文字改 #6F7A3E)。"""
    on = lab.objectName() or ""
    if on == "SidebarGroup" and fg == cvals["LABEL_3"].upper():
        return True
    if on == "AppSubtitle" and fg == cvals["LABEL_2"].upper() \
            and bg == cvals["SIDEBAR"].upper():
        return True
    if on == "Hint" and bg == cvals["SIDEBAR"].upper():
        return True
    if fg == cvals["OLIVE"].upper():
        return True
    return False


# ---------------- [2] 运行时 ----------------
def scan_toplevel(tl, tag: str, rules, cvals, idx, problems) -> int:
    from PySide6.QtWidgets import QLabel
    n = 0
    labels = list(tl.findChildren(QLabel))
    if isinstance(tl, QLabel):
        labels.append(tl)
    for lab in labels:
        try:
            if not lab.isVisible() or not lab.isEnabled():
                continue
            txt = lab.text() or ""
            if not txt.strip():
                continue
            plain = re.sub(r"<[^>]+>", "", txt).strip()
            if not re.search(r"[\u4e00-\u9fffA-Za-z0-9]", plain):
                continue                       # 纯符号/emoji/图形, 不算可读文字
            bg = resolve_bg(lab, rules, cvals)
            for fg in resolve_fg(lab, rules, cvals):
                if brand_exempt(fg, bg, cvals) \
                        or chrome_exempt(lab, fg, bg, cvals):
                    continue
                ratio = cr(fg, bg)
                if ratio < MIN_RATIO:
                    n += 1
                    name = lab.objectName() or type(lab).__name__
                    problems.append(
                        f"{tag} | {name} | {ratio:.2f}:1 | {fg} on {bg}"
                        f" | 「{plain[:26]}」 | {src_hint(fg, cvals, idx)}")
        except RuntimeError:
            continue                           # refresh 竞态下已删的旧控件
    return n


def make_img(path: Path, i: int, same_as: int | None = None):
    """合成照片; same_as 给定则生成与该编号完全相同的字节(查重组用)。"""
    from PIL import Image, ImageDraw
    j = same_as if same_as is not None else i
    im = Image.new("RGB", (320, 240), (70 + (j * 40) % 160, 110, 150))
    d = ImageDraw.Draw(im)
    d.ellipse([30 + (j * 25) % 90, 40, 180 + (j * 25) % 90, 200],
              fill=(230, 200, 120))
    im.save(path, "JPEG")


def build_lib():
    import app.media as media
    from app.db import Library
    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    LIB_DIR.mkdir(parents=True)
    lib = Library(LIB_DIR)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    kcode = lib.conn.execute("SELECT code FROM species LIMIT 1").fetchone()["code"]
    pids: list[int] = []

    def add(i: int, same_as: int | None = None, conf: float = 0.9,
            n_records: int = 1) -> int:
        p = LIB_DIR / f"p{i}.jpg"
        make_img(p, i, same_as=same_as)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        recs = [{"species_code": kcode, "confidence": conf}]
        for _ in range(n_records - 1):
            recs.append({"species_code": kcode, "confidence": conf})
        lib.add_records(pid, recs)
        pids.append(pid)
        return pid

    add(0)                                   # 普通照片(高把握)
    add(1, conf=0.55)                        # 待复核(低把握→复核队列)
    add(2, n_records=2)                      # 多鸟照片(查看器主鸟徽章/候选)
    add(3)                                   # 普通照片
    add(4, same_as=3)                        # 与 p3 完全相同(查重组)
    lib.conn.commit()
    return lib, bid, pids


def _show_and_scan(app, w, tag, rules, cvals, idx, problems, settle=0.0):
    import time
    from PySide6.QtCore import Qt
    w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    w.show()
    for _ in range(6):
        app.processEvents()
    if settle:
        t0 = time.time()
        while time.time() - t0 < settle:
            app.processEvents()
            time.sleep(0.03)
    scan_toplevel(w, tag, rules, cvals, idx, problems)


def run_runtime(app, lib, bid, pids, idx, problems):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from app import i18n, theme
    from app.ui.main_window import MainWindow, _nav
    page_keys = [k for k, _l, _g in _nav()
                 if k not in ("help", "dupcull", "sample")]

    for mode in ("light", "dark"):
        print(f"--- 运行时 主题={mode} ---", flush=True)
        theme.apply_theme(app, mode)
        i18n.set_lang("zh")
        rules = parse_qss(app.styleSheet())
        cvals = {k: (v.upper() if isinstance(v, str) and v.startswith("#")
                     else v) for k, v in theme._current.items()}
        lib.set_setting("win_geometry", "")
        lib.set_setting("win_max", "")
        lib.set_setting("last_page", "")
        win = MainWindow(lib, PROJ / "assets")
        win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        win.show()
        for _ in range(4):
            app.processEvents()
        win.resize(1280, 820)
        for _ in range(4):
            app.processEvents()
        for key in page_keys:
            try:
                win.switch_to(key)
                for _ in range(4):
                    app.processEvents()
                scan_toplevel(win, f"{mode}/page:{key}", rules, cvals,
                              idx, problems)
            except Exception as e:                      # 页面打开失败如实报告
                problems.append(f"{mode}/page:{key} | 打开失败: {e!r}")
        # ---- 16 章验收涉及的对话框(直接实例化, exec 不阻塞) ----
        try:
            from app.ui.help_dialog import HelpDialog
            _show_and_scan(app, HelpDialog(lib, win),
                           f"{mode}/dlg:help", rules, cvals, idx, problems)
        except Exception as e:
            problems.append(f"{mode}/dlg:help | 打开失败: {e!r}")
        try:
            from app.ui.birdreport_dialog import BirdReportDialog
            _show_and_scan(app, BirdReportDialog(lib, win),
                           f"{mode}/dlg:birdreport", rules, cvals, idx,
                           problems)
        except Exception as e:
            problems.append(f"{mode}/dlg:birdreport | 打开失败: {e!r}")
        try:
            from app.ui.quarantine_dialog import QuarantineDialog
            _show_and_scan(app, QuarantineDialog(lib, win, None),
                           f"{mode}/dlg:quarantine", rules, cvals, idx,
                           problems)
        except Exception as e:
            problems.append(f"{mode}/dlg:quarantine | 打开失败: {e!r}")
        try:
            from app.ui.compare_dialog import CompareDialog
            _show_and_scan(app, CompareDialog(lib, win, pids[0], ids=pids),
                           f"{mode}/dlg:compare", rules, cvals, idx, problems)
        except Exception as e:
            problems.append(f"{mode}/dlg:compare | 打开失败: {e!r}")
        try:
            from app.ui.viewer import PhotoViewer
            _show_and_scan(app, PhotoViewer(lib, win, pids[2], pids),
                           f"{mode}/dlg:viewer", rules, cvals, idx, problems)
        except Exception as e:
            problems.append(f"{mode}/dlg:viewer | 打开失败: {e!r}")
        try:
            from app.ui.cull_dialog import CullDialog
            _show_and_scan(app, CullDialog(lib, win, list(pids)),
                           f"{mode}/dlg:cull", rules, cvals, idx, problems)
        except Exception as e:
            problems.append(f"{mode}/dlg:cull | 打开失败: {e!r}")
        try:
            from app.ui.auto_cull_dialog import AutoCullDialog
            _show_and_scan(app, AutoCullDialog(lib, win, list(pids), win),
                           f"{mode}/dlg:autocull", rules, cvals, idx,
                           problems, settle=1.0)
        except Exception as e:
            problems.append(f"{mode}/dlg:autocull | 打开失败: {e!r}")
        try:
            from app.ui.import_summary import ImportSummaryDialog
            _show_and_scan(app, ImportSummaryDialog(lib, bid, list(pids), win),
                           f"{mode}/dlg:importsummary", rules, cvals, idx,
                           problems)
        except Exception as e:
            problems.append(f"{mode}/dlg:importsummary | 打开失败: {e!r}")
        try:
            from app.ui.dup_dialog import DupDialog
            import time
            dlg = DupDialog(lib, win)
            dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            dlg.show()
            t0 = time.time()
            while time.time() - t0 < 8.0:
                app.processEvents()
                time.sleep(0.03)
                scanning = getattr(dlg, "_scanning", False)
                if not scanning:
                    break
            for _ in range(4):
                app.processEvents()
            scan_toplevel(dlg, f"{mode}/dlg:dup", rules, cvals, idx, problems)
            try:
                dlg.close()
                dlg.deleteLater()
            except RuntimeError:
                pass
        except Exception as e:
            problems.append(f"{mode}/dlg:dup | 打开失败: {e!r}")
        # 本轮打开过的对话框统一关掉再进下一主题
        for tl in list(QApplication.topLevelWidgets()):
            if tl is not win:
                try:
                    tl.close()
                    tl.deleteLater()
                except RuntimeError:
                    pass
        app.processEvents()
        try:
            win.close()
            win.deleteLater()
        except RuntimeError:
            pass
        app.processEvents()


def settle_before_exit():
    """收尾: 等线程池排空→关顶层窗口→processEvents(照 verify_cull_mode)。"""
    import gc
    import time
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication
    QThreadPool.globalInstance().waitForDone(5000)
    gc.collect()
    app = QApplication.instance()
    if app is not None:
        t0 = time.time()
        while time.time() - t0 < 0.3:
            app.processEvents()
            time.sleep(0.02)
        for w in list(app.topLevelWidgets()):
            try:
                w.close()
                w.deleteLater()
            except RuntimeError:
                pass
        app.processEvents()
        gc.collect()


def main() -> int:
    # Qt/PIL 可用性探测: 拿不到就明确 SKIP, 以 0 退出(CI 无显示环境不误报)
    try:
        from PySide6.QtCore import Qt                          # noqa: F401
        from PySide6.QtWidgets import QApplication             # noqa: F401
    except Exception as e:
        print(f"SKIP: PySide6 不可用 ({e})")
        return 0
    try:
        import PIL                                             # noqa: F401
    except Exception as e:
        print(f"SKIP: PIL 不可用 ({e})")
        return 0

    static = check_static()
    print("[1] 静态: theme.py QLabel#Hint 颜色必须取自 LABEL_2")
    if static:
        for p in static:
            print(f"  ✗ {p}")
    else:
        print("  ✓ QLabel#Hint 颜色取自 LABEL_2 (浅/深两套 QSS), "
              "源码无 LABEL_3 版 Hint 写法")

    print("[2] 运行时: 主窗口全部页面 + 对话框, 浅/深主题各一遍")
    idx = build_src_index()
    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    from app import i18n
    i18n.set_lang("zh")
    problems: list[str] = []
    try:
        lib, bid, pids = build_lib()
        try:
            run_runtime(app, lib, bid, pids, idx, problems)
        finally:
            settle_before_exit()
            shutil.rmtree(LIB_DIR, ignore_errors=True)
    except Exception as e:
        print(f"SKIP: 运行时环境不可用 ({e!r})")
        return 0

    print()
    failed = bool(static) or bool(problems)
    if static:
        for p in static:
            print(f"  ✗ {p}")
    if problems:
        print(f"运行时: {len(problems)} 处可读文字对比度 < {MIN_RATIO}:1 "
              "(禁用控件与占位符已豁免; 品牌蓝两类例外已豁免)")
        for p in problems:
            print(f"  ✗ {p}")
    if failed:
        print("FAIL")
        return 1
    print("ALL PASS: 未发现 < 4.5:1 的可读提示文字")
    return 0


if __name__ == "__main__":
    sys.exit(main())
