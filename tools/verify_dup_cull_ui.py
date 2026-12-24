# -*- coding: utf-8 -*-
"""查重取舍窗口真窗口截图证据(2026-12-19 P1/P2/P3 整改; 独立脚本, 不进 CI)。

夹具库(临时目录自建自删, 不碰真实图库): 标准阈值下恰好 3 组画面相似、
0 组完全相同——s 族 4 张(shift 0/6/12/18)、m 族 2 张(0/4)、l 族 3 张
(1.0/1.25/1.5); s 族预置最后一张 pick=reject(「拒绝」态)。
D1=A 口径(组内任意一张有 pick 即已处理): 含预置 reject 的 s 组属「已处理」,
默认「未取舍」视图只剩未标记的 m/l 两组; 截 s 组需切到「已处理」视图。

截图(浅色/深色 × 100%/150%, 每组合 4 张 PNG):
  grid_{theme}_{scale}.png            s 组(已处理视图)网格: 一块蓝色焦点框
                                      (选中态)、一块变暗红✕(拒绝态), 底部
                                      可见「标为拒绝」按钮与快捷键提示行;
  cmp2_{theme}_{scale}.png            2 张组的择优对比视图(左最优右挑战者);
  cmp4_{theme}_{scale}.png            4 张组的择优对比视图;
  grid_after_pgdn_{theme}_{scale}.png 对比中按 PgDn 换组后的网格
                                      (R1: 对比已退出、无残留画面)。

用法: .venv/Scripts/python.exe -X utf8 tools/verify_dup_cull_ui.py
      [--out-dir data/_accept/dup_ui_shots]
真 Windows 平台跑(会短暂弹窗); 截图用 widget.grab(), 等待用 QTest.qWait,
不用嵌套 QEventLoop; QT_SCALE_FACTOR 在 QApplication 创建前设置(子进程)。
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))


# ---------- 夹具(与 verify_dup_cull 同一套场景标定: 标准 8 档下
# s 族 4 张成组、m 族 2 张成组、l 族 3 张成组, 跨族距离 ≥18) ----------
def scene_s(shift: int):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (400, 300), (200, 210, 220))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 200, 400, 300], fill=(90, 130, 80))
    d.ellipse([150 + shift, 80, 250 + shift, 180], fill=(230, 190, 90))
    d.ellipse([180 + shift, 100, 220 + shift, 140], fill=(40, 40, 40))
    return im


def scene_m(k: int):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (400, 300), (235, 228, 210))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 210, 400, 300], fill=(120, 100, 70))
    d.polygon([(40, 210), (150 + k, 90), (260, 210)], fill=(150, 120, 100))
    d.ellipse([290 + k // 2, 40, 350 + k // 2, 100], fill=(240, 200, 120))
    return im


def scene_l(v: float):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (400, 300), (25 + int(v * 6), 40, 70))
    d = ImageDraw.Draw(im)
    d.rectangle([60 + int(v * 30), 140, 180 + int(v * 30), 260],
                fill=(200, 170, 60))
    d.ellipse([250, 50, 330, 130], fill=(230, 230, 230))
    return im


def build_fixture(root: Path):
    """返回 (lib, pids, src); pids: s0..s3 / m0,m1 / l0..l2。"""
    import app.media as media
    from app.db import Library

    src = root / "_src"
    src.mkdir(parents=True)
    plan = []
    for i, sh in enumerate((0, 6, 12, 18)):
        p = src / f"s{i}.jpg"
        scene_s(sh).save(p, quality=92)
        plan.append((p, f"2026-07-10 09:0{i}:00", f"s{i}"))
    for i, k in enumerate((0, 4)):
        p = src / f"m{i}.jpg"
        scene_m(k).save(p, quality=90)
        plan.append((p, f"2026-07-09 08:0{i}:00", f"m{i}"))
    for i, v in enumerate((1.0, 1.25, 1.5)):
        p = src / f"l{i}.jpg"
        scene_l(v).save(p, quality=90)
        plan.append((p, f"2026-07-08 07:0{i}:00", f"l{i}"))

    lib = Library(root)
    lib.fill_species()
    lib.conn.execute(
        "INSERT INTO batches(mode,dest,region_id,count) "
        "VALUES('copy',NULL,'CN',0)")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    code = lib.conn.execute(
        "SELECT code FROM species LIMIT 1").fetchone()["code"]
    pids = {}
    for p, ts, name in plan:
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 400, 300, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)", (pid, ts))
        lib.add_records(pid, [{"species_code": code, "confidence": 0.9}])
        pids[name] = pid
    lib.set_pick([pids["s3"]], "reject")   # 预置「拒绝」态(网格截图用)
    lib.conn.commit()
    return lib, pids, src


# ---------- 等待助手(QTest.qWait, 不用嵌套 QEventLoop) ----------
def qwait_scan(dlg) -> bool:
    """等后台查重扫描完成: 用 processEvents+sleep(QTest.qWait 期间
    Python 线程/线程池会被饿住, 参见 verify_auto_cull_dialog.wait_thumbs)。"""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    t0 = time.time()
    while time.time() - t0 < 30:
        QApplication.processEvents()
        s = dlg.summary.text()
        if s and ("正在扫描" not in s) and ("Scanning" not in s):
            QTest.qWait(50)
            return True
        time.sleep(0.01)
    return False


def qwait_tiles(dlg) -> bool:
    from PySide6.QtCore import QThreadPool
    from PySide6.QtTest import QTest
    for _ in range(150):
        QThreadPool.globalInstance().waitForDone(20)
        if dlg._tiles and all(tl._pm is not None for tl in dlg._tiles):
            QTest.qWait(60)
            return True
        QTest.qWait(20)
    return False


def qwait_cmp(dlg) -> bool:
    from PySide6.QtCore import QThreadPool
    from PySide6.QtTest import QTest
    for _ in range(200):
        QThreadPool.globalInstance().waitForDone(20)
        vl = dlg.gv.view_l._item.pixmap()
        vr = dlg.gv.view_r._item.pixmap()
        if (vl is not None and vr is not None
                and not vl.isNull() and not vr.isNull()):
            QTest.qWait(60)
            return True
        QTest.qWait(20)
    return False


def one(theme: str, scale: str, out_dir: Path) -> int:
    os.environ["QT_SCALE_FACTOR"] = "1.5" if scale == "150" else "1.0"
    os.environ.pop("QT_QPA_PLATFORM", None)      # 真 Windows 平台
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget

    app = QApplication.instance() or QApplication(sys.argv)
    from app import i18n
    from app import theme as app_theme
    app_theme.apply_theme(app, "dark" if theme == "dark" else "light")
    i18n.set_lang("zh")

    td = Path(tempfile.mkdtemp(prefix="bt_dup_ui_shots_"))
    lib = None
    try:
        lib, pids, _src = build_fixture(td / "lib")

        class WinStub(QWidget):
            library_changed = Signal()

        win = WinStub()
        win.assets = None

        from app.ui.dup_dialog import DupDialog
        dlg = DupDialog(lib, win)
        dlg.show()
        if not qwait_scan(dlg):
            print("FAIL: 扫描未完成", flush=True)
            return 1
        res = lib.find_duplicates(similar_threshold=8)
        if (len(res["similar"]) != 3
                or sorted(len(g) for g in res["similar"]) != [2, 3, 4]):
            print(f"FAIL: 夹具分组不是 4/2/3 (得 {res['similar']})", flush=True)
            return 1

        def grab(name: str, note: str) -> bool:
            QTest.qWait(80)
            ok = dlg.grab().save(str(out_dir / f"{name}_{theme}_{scale}.png"))
            print(f"  [{theme}/{scale}] {name}.png save={ok} —— {note}",
                  flush=True)
            return ok

        out_dir.mkdir(parents=True, exist_ok=True)

        def set_stage(idx: int):
            """切换 未取舍/已处理 分段(按钮点击=真实路径, 触发 _refilter)。"""
            dlg.seg_stage.buttons[idx].click()
            QTest.qWait(80)

        def find_group(key: str):
            return next((g for g in dlg._visible
                         if pids[key] in g["ids"]), None)

        # D1=A: 默认「未取舍」视图只剩未标记的 m/l 两组; s 组(含 s3 reject)
        # 属已处理, 不在默认视图里。
        if (len(dlg._visible) != 2
                or any(pids["s0"] in g["ids"] for g in dlg._visible)):
            print("FAIL: D1=A 口径: 默认未取舍视图应只剩 m/l 两组", flush=True)
            return 1
        # ---- ① s 组(4 张)网格: 切到「已处理」视图再找 s 组 ----
        set_stage(1)
        if dlg._stage != 1:
            print("FAIL: 未能切到已处理视图", flush=True)
            return 1
        g_s = find_group("s0")
        if g_s is None:
            print("FAIL: 已处理视图找不到 s 组(含预置 reject)", flush=True)
            return 1
        dlg._select(dlg._visible.index(g_s))
        if not qwait_tiles(dlg):
            print("FAIL: s 组缩略图未就绪", flush=True)
            return 1
        QTest.mouseClick(dlg._tiles[0], Qt.LeftButton, Qt.NoModifier,
                         dlg._tiles[0].rect().center())
        QTest.qWait(60)
        ok1 = grab("grid", "网格(已处理视图): 第1块蓝色焦点框(选中), "
                          "第4块变暗红✕(拒绝), 底部「标为拒绝」按钮与快捷键提示行")
        # ---- ② 2 张组对比视图(切回默认「未取舍」视图) ----
        set_stage(0)
        g_m = find_group("m0")
        if g_m is None:
            print("FAIL: 未取舍视图找不到 m 组", flush=True)
            return 1
        dlg._select(dlg._visible.index(g_m))
        qwait_tiles(dlg)
        if not dlg.cmp_btn.isEnabled():
            print("FAIL: 2 张组 cmp_btn 未启用", flush=True)
            return 1
        QTest.keyClick(dlg, Qt.Key_C)
        if not qwait_cmp(dlg):
            print("FAIL: 2 张组对比视图未加载", flush=True)
            return 1
        ok2 = grab("cmp2", "2 张组对比: 左=当前最优(m0) 右=挑战者(m1), "
                           "顶部进度行, 底部退出对比按钮")
        # ---- ④ 对比中按 PgDn 换组后的网格(R1: 立刻退出对比) ----
        # 未取舍视图顺序 m → l: 在 m 组对比中 PgDn → 换到 l 组并退出对比
        QTest.keyClick(dlg, Qt.Key_PageDown)
        QTest.qWait(60)
        if dlg._cmp_on or dlg.gv.stack.currentIndex() != 0:
            print("FAIL: PgDn 后未退出对比", flush=True)
            return 1
        cur_grp = dlg._cur_group()
        if cur_grp is None or pids["l0"] not in cur_grp["ids"]:
            print("FAIL: PgDn 后未换到 l 组", flush=True)
            return 1
        qwait_tiles(dlg)
        ok4 = grab("grid_after_pgdn", "对比中按 PgDn → 回到 l 组(3 张)网格"
                                      "(R1: 对比已退出, 无残留画面)")
        # ---- ③ 4 张组对比视图(切回「已处理」视图) ----
        set_stage(1)
        g_s = find_group("s0")
        if g_s is None:
            print("FAIL: 已处理视图找不到 s 组", flush=True)
            return 1
        dlg._select(dlg._visible.index(g_s))
        qwait_tiles(dlg)
        QTest.keyClick(dlg, Qt.Key_C)
        if not qwait_cmp(dlg):
            print("FAIL: 4 张组对比视图未加载", flush=True)
            return 1
        ok3 = grab("cmp4", "4 张组对比: 左最优=第1张 右挑战者=第2张 "
                           "(预置「拒绝」的第4张不参与)")
        QTest.keyClick(dlg, Qt.Key_Escape)       # Esc 退出对比
        QTest.qWait(60)
        QTest.keyClick(dlg, Qt.Key_Escape)       # 关闭(无改动也安全)
        QTest.qWait(60)
        return 0 if (ok1 and ok2 and ok3 and ok4) else 1
    finally:
        from PySide6.QtCore import QThreadPool
        QThreadPool.globalInstance().waitForDone(5000)
        app.processEvents()
        for w in list(app.topLevelWidgets()):
            try:
                w.close()
                w.deleteLater()
            except RuntimeError:
                pass
        app.processEvents()
        if lib is not None:
            try:
                lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                lib.conn.close()
            except Exception:
                pass
        shutil.rmtree(td, ignore_errors=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir",
                    default="data/_accept/dup_ui_shots")
    ap.add_argument("--one", action="store_true")
    ap.add_argument("--theme", default="light", choices=("light", "dark"))
    ap.add_argument("--scale", default="100", choices=("100", "150"))
    args = ap.parse_args(argv)
    out_dir = Path(args.out_dir)
    if args.one:
        return one(args.theme, args.scale, out_dir)
    combos = [(t, s) for t in ("light", "dark") for s in ("100", "150")]
    for theme, scale in combos:
        env = dict(os.environ)
        env.pop("QT_SCALE_FACTOR", None)     # 子进程自己按参数设置
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", str(Path(__file__)), "--one",
             "--theme", theme, "--scale", scale, "--out-dir", str(out_dir)],
            cwd=str(PROJ), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=240)
        print(f"[{theme}/{scale}] rc={proc.returncode}", flush=True)
        if proc.stdout.strip():
            print(proc.stdout.strip(), flush=True)
        if proc.returncode != 0:
            print(proc.stderr[-1500:], flush=True)
            return 1
    names = sorted(p.name for p in out_dir.glob("*.png"))
    print("screenshots:", names, flush=True)
    want = {f"{n}_{t}_{s}.png" for n in
            ("grid", "cmp2", "cmp4", "grid_after_pgdn")
            for t in ("light", "dark") for s in ("100", "150")}
    missing = sorted(want - set(names))
    if missing:
        print("FAIL: 缺截图", missing, flush=True)
        return 1
    print("DUP_UI_SHOTS ALL PASS (16 张)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
