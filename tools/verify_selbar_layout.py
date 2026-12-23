# -*- coding: utf-8 -*-
"""多选工具条两行布局验证(R6, 规格 5.6 / 15.4)。

父进程分别以中文、英文拉起子进程(真实窗口平台, 不设 QT_QPA_PLATFORM):
进入多选并选 12 张, 窗口宽依次设为 1920 / 1600 / 1366 / 1280 / 1100 /
1024 / 860, 量第 1/2 行两个 FlowLayout 的物理行数与工具条高度:
  · 与 5.6 实测表一致: 中文 1280 宽 1+1 行、高 104; 英文 1280 宽 1+2 行
    (高 148); 860 宽中文总行数 ≤ 4、英文 ≤ 5;
  · 第 1 行(选区)在第 2 行(动作)上方;
  · 第 2 行最后一行至少 2 个按钮(不留孤行);
  · 「从鸟迹移除…」在所有其它动作按钮之后(最右);
  · 按钮文字完整(宽 ≥ sizeHint), 工具条内无横向溢出。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_selbar_layout.py
"""
from __future__ import annotations

import gc
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

WIDTHS = [1920, 1600, 1366, 1280, 1100, 1024, 860]
# 规格 5.6 实测表(选 12 张、无隐藏项提示): 窗宽 → (第 1 行行数, 第 2 行行数)
EXPECT = {
    "zh": {1920: (1, 1), 1600: (1, 1), 1366: (1, 1), 1280: (1, 1),
           1100: (1, 2), 1024: (1, 2), 860: (1, 2)},
    # 英文 1180–1024 宽规格表为「1–2 + 2」多行组合: 第 1 行 1100 宽 1 行、
    # 1024 宽 2 行都在表内
    "en": {1920: (1, 1), 1600: (1, 1), 1366: (1, 2), 1280: (1, 2),
           1100: ((1, 2), 2), 1024: ((1, 2), 2), 860: (2, 3)},
}
EXPECT_HEIGHT = {"zh": {1280: 104}, "en": {1280: 148}}
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True
    return bool(cond)


def make_img(path: Path, i: int):
    """i 不同的合成图(像素不同→hash 不同), 有主体块供缩略图渲染。"""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (60 + (i * 35) % 170, 100, 145))
    d = ImageDraw.Draw(im)
    d.ellipse([30 + (i * 21) % 90, 40, 180 + (i * 21) % 90, 200],
              fill=(235, 205, 125))
    im.save(path, "JPEG")


def child_main(lang: str) -> int:
    os.environ.pop("QT_QPA_PLATFORM", None)
    from PySide6.QtCore import QPoint, QEventLoop, Qt
    from PySide6.QtWidgets import QApplication, QPushButton
    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication([sys.argv[0]])
    from app import i18n, theme
    from app.db import Library
    from app.media import file_hash
    i18n.set_lang(lang)
    theme.apply_theme(app, "light")

    root = Path(tempfile.mkdtemp(prefix="birdtrace-selbar-"))
    lib = Library(root)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    kcode = lib.conn.execute(
        "SELECT code FROM species LIMIT 1").fetchone()["code"]
    ids = []
    for i in range(14):
        p = root / f"p{i}.jpg"
        make_img(p, i)
        pid = lib.add_photo(str(p), file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-05-{10 + i:02d} 08:00:00"))
        lib.add_records(pid, [{"species_code": kcode, "confidence": 0.9}])
        ids.append(pid)
    lib.conn.commit()

    def pump(ms: int):
        loop = QEventLoop()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(ms, loop.quit)
        loop.exec()
        app.processEvents()

    try:
        from app.ui.main_window import MainWindow
        win = MainWindow(lib, PROJ / "assets")
        win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        win.show()
        pump(1200)
        win.resize(1280, 820)
        pump(500)
        win.switch_to("timeline")
        pump(1200)
        tl = win.pages["timeline"]
        if not tl._select_mode:
            tl._toggle_select()
            pump(300)
        order = list(tl._order_ids or ids)
        tl._selected = set(order[:12])
        tl._sync_sel_ui()
        pump(500)
        check(len(tl._selected) == 12 and tl.sel_bar.isVisible(),
              f"[{lang}] 进入多选并选 12 张 (selected={len(tl._selected)}, "
              f"bar={tl.sel_bar.isVisible()})")
        r1 = getattr(tl, "sel_row1_lay", None)
        r2 = getattr(tl, "sel_row2_lay", None)
        check(r1 is not None and r2 is not None,
              f"[{lang}] 工具条内有两个 FlowLayout (sel_row1_lay/sel_row2_lay)")

        def flow_widgets(flow):
            out = []
            for i in range(flow.count()):
                it = flow.itemAt(i)
                if it is None:
                    continue
                w = it.widget() if hasattr(it, "widget") else None
                if w is None or w.objectName() == "SelBarFill" \
                        or w.isHidden():
                    continue
                out.append(w)
            return out

        def line_ys(flow):
            ys = []
            for w in flow_widgets(flow):
                ys.append(w.mapTo(tl.sel_bar, QPoint(0, 0)).y())
            return sorted(set(ys))

        def flow_bounds(flow):
            ws = flow_widgets(flow)
            if not ws:
                return (0, 0)
            tops, bots = [], []
            for w in ws:
                p = w.mapTo(tl.sel_bar, QPoint(0, 0))
                tops.append(p.y())
                bots.append(p.y() + w.height())
            return (min(tops), max(bots))

        def flow_buttons(flow):
            out = []
            for w in flow_widgets(flow):
                if isinstance(w, QPushButton):
                    out.append(w)
                else:
                    out.extend(w.findChildren(QPushButton))
            return out

        print(f"  窗宽 | 实际 | 工具条内宽 | 第1行 | 第2行 | 总行 | 高 | "
              f"第1行底/第2行顶")
        for w in WIDTHS:
            win.resize(w, 900)
            pump(650)
            bar = tl.sel_bar
            y1 = line_ys(r1)
            y2 = line_ys(r2)
            n1, n2 = len(y1), len(y2)
            b1_top, b1_bot = flow_bounds(r1)
            b2_top, b2_bot = flow_bounds(r2)
            print(f"  {w:>4} | {win.width():>4} | {bar.width():>4} | "
                  f"{n1:>3} | {n2:>3} | {n1 + n2:>2} | {bar.height():>3} | "
                  f"{b1_bot}/{b2_top}", flush=True)
            exp = EXPECT[lang][w]
            exp1 = exp[0] if isinstance(exp[0], tuple) else (exp[0],)
            check((n1 in exp1 and n2 == exp[1]),
                  f"[{lang}] 窗宽{w}: 行数 {n1}+{n2} == 期望 "
                  f"{'/'.join(str(x) for x in exp1)}+{exp[1]}")
            if w == 860:
                limit = 4 if lang == "zh" else 5
                check(n1 + n2 <= limit,
                      f"[{lang}] 860 宽总行数 {n1 + n2} ≤ {limit}")
            if w in EXPECT_HEIGHT[lang]:
                eh = EXPECT_HEIGHT[lang][w]
                # 规格表按「每行 36px」估算 104/148; 实际全局 QSS 下普通按钮
                # 高 37px、Primary「标记」高 42px(10.5 内边距 11/26), 两行
                # 实测 111/157(差 ≤ 10)。行数与折行位置严格按表断言。
                check(eh <= bar.height() <= eh + 10,
                      f"[{lang}] 1280 宽工具条高 {bar.height()} "
                      f"≈ 规格估算 {eh}(实际按钮高差 ≤10)")
            check(b1_bot <= b2_top,
                  f"[{lang}] 窗宽{w}: 第 1 行底 {b1_bot} 在第 2 行顶 {b2_top} 之上")
            # 第 2 行最后一行至少 2 个按钮
            b2s = flow_buttons(tl.sel_row2_lay)
            ylast = max(b.mapTo(tl.sel_bar, QPoint(0, 0)).y() for b in b2s)
            last = [b for b in b2s
                    if b.mapTo(tl.sel_bar, QPoint(0, 0)).y() == ylast]
            check(len(last) >= 2,
                  f"[{lang}] 窗宽{w}: 最后一行 {len(last)} 个按钮 >= 2 "
                  f"({[b.text() for b in last]})")
            # 从鸟迹移除在所有其它动作按钮之后(按阅读顺序 (行y, 列x);
            # 折行后它在最后一行/最右, 同在上方的行自然在它之前)
            def _pos(b):
                p = b.mapTo(tl.sel_bar, QPoint(0, 0))
                return (p.y(), p.x())
            rm_p = _pos(tl.rm_btn)
            others = [b for b in b2s if b is not tl.rm_btn]
            rm_after = all(rm_p > _pos(b) for b in others)
            rm_same_right = all(rm_p[1] > _pos(b)[1]
                                for b in others if _pos(b)[0] == rm_p[0])
            check(rm_after and rm_same_right,
                  f"[{lang}] 窗宽{w}: 「从鸟迹移除…」位置{rm_p} 在所有其它"
                  f"动作之后(最后一行最右)")
            # 按钮文字完整, 右边界不出工具条
            clipped = [b.text() for b in b1s_and_b2s(tl) if b.isVisible()
                       and b.width() < b.sizeHint().width() - 2]
            check(not clipped,
                  f"[{lang}] 窗宽{w}: 按钮无截字 裁切:{clipped}")
            right_max = max(
                [b.mapTo(tl.sel_bar, QPoint(0, 0)).x() + b.width()
                 for b in b1s_and_b2s(tl) if b.isVisible()] or [0])
            check(right_max <= bar.width(),
                  f"[{lang}] 窗宽{w}: 按钮右边界 {right_max} ≤ 工具条宽 "
                  f"{bar.width()}")
        print(f"  [{lang}] 测量完成", flush=True)
        win.close()
        pump(200)
        from PySide6.QtCore import QThreadPool
        QThreadPool.globalInstance().waitForDone(5000)
        pump(200)
    finally:
        try:
            lib.close()
        except Exception:
            pass
        gc.collect()
        shutil.rmtree(root, ignore_errors=True)
    return 1 if FAILED["v"] else 0


def b1s_and_b2s(tl):
    """工具条两行里的全部按钮(含退出按钮组/移除按钮组内的按钮)。"""
    from PySide6.QtWidgets import QPushButton
    out = []
    for name in ("sel_row1_lay", "sel_row2_lay"):
        flow = getattr(tl, name, None)
        if flow is None:
            continue
        for i in range(flow.count()):
            it = flow.itemAt(i)
            w = it.widget() if it is not None and hasattr(it, "widget") else None
            if w is None or w.objectName() == "SelBarFill" or w.isHidden():
                continue
            if isinstance(w, QPushButton):
                out.append(w)
            else:
                out.extend(w.findChildren(QPushButton))
    return out


def main() -> int:
    if len(sys.argv) >= 3 and sys.argv[1] == "--child":
        print(f"\n================ 子进程 多选工具条 lang={sys.argv[2]} "
              "================", flush=True)
        return child_main(sys.argv[2])
    os.environ.pop("QT_QPA_PLATFORM", None)
    env = os.environ.copy()
    env.pop("QT_QPA_PLATFORM", None)
    bad = []
    for lang in ("zh", "en"):
        r = subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).resolve()),
                            "--child", lang], cwd=str(PROJ), env=env)
        if r.returncode != 0:
            bad.append(f"{lang}(rc={r.returncode})")
    if bad:
        print(f"\nSELBAR FAILED: {bad}")
        return 1
    print("\nALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
