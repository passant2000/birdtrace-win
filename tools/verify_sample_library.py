# -*- coding: utf-8 -*-
"""随包示例库验证(WP-SAMPLE, 2026-12-13):
① make_sample_library 全链: 6张合成JPEG+meta → 暂存区建库 → 整体挪到
   data/_sample_library/out;
② 生成的库能被 Library(<out>) 打开, 照片数=6;
③ 每张照片有 meta 指定鸟种的 rank=1 人工确认记录(source=manual,
   reviewed=1, confirmed_code=生效种, 不跑AI);
④ 星级/保留标记与 meta 一致;
⑤ meta 鸟点存在且经纬度/城市正确, 照片挂在对应点上;
⑥ 缩略图存在(导入链生成的512px webp, 走 app.media 查);
⑦ 照片已复制进库(库内path都落在 <out> 下, 不引用源文件夹);
⑧ 菜单项可用性随示例库目录存在与否(源码运行兼容
   packaging/dist/sample_library), 置灰时给「这个包里没有带示例库」;
⑨ 启动命令拼装正确(源码模式; stub subprocess.Popen, 不真起第二实例)。

自包含: 全部产物放 data/_sample_library/, 结束整个删除; 真实窗口平台跑
(不设QT_QPA_PLATFORM), 过程中会短暂弹窗; 不跑模型。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_sample_library.py
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_sample_library"
OUT_DIR = LIB_DIR / "out"           # 示例库建成这里(临时, 结束整个删除)
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def settle_before_exit():
    """收尾(照 verify_shell_state): 防退出阶段偶发 0xC0000409/段错误。"""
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
            w.close()
            w.deleteLater()
        app.processEvents()
        gc.collect()


def make_img(path: Path, i: int):
    """i不同的合成JPEG(像素不同→hash不同), 有主体块供缩略图渲染。"""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (640, 480), (70 + (i * 37) % 160, 110, 150))
    d = ImageDraw.Draw(im)
    d.ellipse([120 + (i * 30) % 160, 90, 460 + (i * 30) % 160, 380],
              fill=(230, 200, 120))
    d.ellipse([250, 160, 330, 240], fill=(60, 60, 60))
    im.save(path, "JPEG", quality=88)


def meta_entries() -> list[dict]:
    """6张照片的标注: 覆盖星级0~5/保留/待定/拒绝/无标注/两个鸟点。
    鸟种代码取资产名录真实code(缺了就从名录顺序取, 保证库外键成立)。"""
    cat = json.loads((PROJ / "assets" / "data" / "species_catalog.json")
                     .read_text(encoding="utf-8"))
    codes = {c["code"] for c in cat}
    pool = iter([c["code"] for c in cat])
    want = [w if w in codes else next(pool)
            for w in ("mallar3", "graher1", "eutspa", "hoopoe", "manduc")]
    w0, w1, w2, w3, w4 = want
    return [
        {"file": "sample_1.jpg", "species": w0, "rating": 5, "pick": "keep",
         "spot": {"name": "野鸭湖", "lat": 40.53, "lon": 115.81,
                  "city": "北京"}},
        {"file": "sample_2.jpg", "species": w0, "rating": 4},
        {"file": "sample_3.jpg", "species": w1, "rating": 3, "pick": "keep",
         "spot": {"name": "野鸭湖", "lat": 40.53, "lon": 115.81,
                  "city": "北京"}},
        {"file": "sample_4.jpg", "species": w2, "pick": "pending",
         "spot": {"name": "奥森北园", "lat": 40.02, "lon": 116.38}},
        {"file": "sample_5.jpg", "species": w3, "rating": 2, "pick": "reject"},
        {"file": "sample_6.jpg", "species": w4},
    ]


def hide_sample_dirs(moved: list):
    """临时挪走仓库里已存在的示例库目录(还原用), 让「置灰」分支可测。"""
    for d in (PROJ / "示例库",
              PROJ / "packaging" / "dist" / "sample_library"):
        if d.exists():
            bak = d.with_name(d.name + "._verify_bak")
            d.rename(bak)
            moved.append((bak, d))


def restore_sample_dirs(moved: list):
    for bak, d in moved:
        if bak.exists() and not d.exists():
            bak.rename(d)


def run_builder() -> subprocess.CompletedProcess:
    meta_path = LIB_DIR / "meta.json"
    meta_path.write_text(json.dumps(meta_entries(), ensure_ascii=False,
                                    indent=2), encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-X", "utf8",
         str(PROJ / "tools" / "make_sample_library.py"),
         "--src", str(LIB_DIR / "src"), "--meta", str(meta_path),
         "--out", str(OUT_DIR)],
        capture_output=True, cwd=str(PROJ))


def check_library():
    """[1]~[7] 库内容断言(不建窗口, 纯数据链)。"""
    print("[1] 构建器整链跑通(6张合成图+meta → data/_sample_library/out)")
    r = run_builder()
    out_txt = ((r.stdout or b"").decode("utf-8", "replace")
               + (r.stderr or b"").decode("utf-8", "replace")).strip()
    check(r.returncode == 0, f"make_sample_library 退出码0 (得{r.returncode})")
    if r.returncode != 0:
        print(out_txt)
        return None
    print("  --- 构建器输出 ---")
    for ln in out_txt.splitlines():
        print("  |", ln)

    print("[2] 生成的库能被 Library(<out>) 打开")
    from app.db import Library
    from app.media import cached_thumbnail, file_hash
    lib = Library(OUT_DIR)
    n = lib.photo_count()
    check(n == 6, f"照片数=6 (得{n})")

    rows = {r["file_hash"]: r for r in lib.conn.execute(
        "SELECT * FROM photos")}
    entries = meta_entries()
    check(len(rows) == 6, "库内6条照片行(合成图hash互不相同)")

    print("[3] 每张照片有meta指定鸟种的rank=1人工确认记录")
    print("[4] 星级/保留标记与meta一致")
    print("[5] 鸟点存在且经纬度/城市正确, 照片挂在点上")
    print("[6] 缩略图存在")
    print("[7] 照片已复制进库")
    spots = {r["name"]: r for r in lib.conn.execute("SELECT * FROM spots")}
    n_spot = 0
    for e in entries:
        name = e["file"]
        h = file_hash(LIB_DIR / "src" / name)
        row = rows.get(h)
        if row is None:
            check(False, f"{name}: 库里找不到这张(hash对不上)")
            continue
        rec = lib.conn.execute(
            "SELECT * FROM records WHERE photo_id=? AND rank=1",
            (row["id"],)).fetchone()
        sp = e.get("species", "")
        check(rec is not None and rec["confirmed_code"] == sp
              and rec["reviewed"] == 1 and rec["source"] == "manual",
              f"{name}: rank=1人工确认记录 species={sp} "
              f"(得 confirmed={rec['confirmed_code'] if rec else None}, "
              f"reviewed={rec['reviewed'] if rec else None}, "
              f"source={rec['source'] if rec else None})")
        want_rating = int(e.get("rating") or 0)
        check((row["rating"] or 0) == want_rating,
              f"{name}: 星级={want_rating} (得{row['rating']})")
        want_pick = e.get("pick", "")
        check((row["pick"] or "") == want_pick,
              f"{name}: 保留标记={want_pick or '无'} (得{row['pick']})")
        spot = e.get("spot") or {}
        if spot:
            sname = spot["name"]
            s = spots.get(sname)
            ok = s is not None \
                and abs((s["lat"] or 0) - spot["lat"]) < 1e-6 \
                and abs((s["lon"] or 0) - spot["lon"]) < 1e-6 \
                and (s["city"] or "") == spot.get("city", "")
            check(ok, f"{name}: 鸟点「{sname}」坐标/城市正确 "
                      f"(得 lat={s['lat'] if s else None}, "
                      f"lon={s['lon'] if s else None}, "
                      f"city={s['city'] if s else None!r})")
            check(row["spot_id"] == (s["id"] if s else None),
                  f"{name}: 照片挂在鸟点上 (得{row['spot_id']})")
            n_spot += 1
        tp = cached_thumbnail(Path(lib.root), row["file_hash"], 512)
        check(tp is not None and tp.exists(),
              f"{name}: 512px缩略图存在")
        p = Path(row["path"])
        copied = p.is_file() \
            and str(p).lower().startswith(str(OUT_DIR).lower()) \
            and str(LIB_DIR / "src").lower() not in str(p).lower()
        check(copied, f"{name}: 照片已复制进库不引用源文件夹 (得{row['path']})")
    check(len(spots) == 2, f"两个鸟点各建一行 (得{len(spots)}行)")

    # 照片行数复核+收摊
    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.conn.close()
    return lib


def check_menu(app):
    """[8][9] 菜单项可用状态与启动命令(真实主窗口; Popen打桩)。"""
    print("[8] 菜单项可用性随示例库目录存在与否")
    from app.controller import AppController
    from app.ui.main_window import MainWindow, _sample_library_dir

    # 掐掉启动定时器的后台回调(美学回填8s/常用目录扫描/视频队列1.2s/
    # sidecar定时写3s——后两个会摸库, 不掐会在conn关闭后报错), 写法照
    # verify_shell_state; 必须在构造任何窗口之前打补丁
    MainWindow.start_aesthetic_backfill = lambda self: None
    for fn in ("_auto_scan_roots", "_video_tick", "_flush_sidecars_tick"):
        if hasattr(AppController, fn):
            setattr(AppController, fn, lambda self, *a, **k: None)

    moved: list = []
    mk = PROJ / "packaging" / "dist" / "sample_library"
    ui_lib = None
    try:
        hide_sample_dirs(moved)
        ui_lib = _ui_lib()
        win1 = MainWindow(ui_lib, PROJ / "assets")
        win1.show()
        app.processEvents()
        keys = list(win1._nav_buttons.keys())
        check("sample" in keys and "help" in keys,
              "导航里有「打开示例库」项")
        check(keys.index("sample") == keys.index("help") + 1,
              "「打开示例库」紧跟「帮助」下方")
        btn = win1._nav_buttons["sample"]
        check(btn.text() == "打开示例库", f"文案 (得{btn.text()!r})")
        check(not btn.isEnabled(), "包里没带示例库目录时置灰")
        check(btn.toolTip() == "这个包里没有带示例库",
              f"置灰提示 (得{btn.toolTip()!r})")
        check(_sample_library_dir() is None, "目录解析=无")
        win1.close()
        app.processEvents()

        mk.mkdir(parents=True, exist_ok=False)
        (mk / "catalog.db").write_text("verify marker", encoding="utf-8")
        win2 = MainWindow(ui_lib, PROJ / "assets")
        win2.show()
        app.processEvents()
        btn2 = win2._nav_buttons["sample"]
        check(btn2.isEnabled(), "目录存在(packaging/dist/sample_library)时可用")
        check(_sample_library_dir() == mk,
              f"源码运行识别构建产物目录 (得{_sample_library_dir()})")
        check(not btn2.toolTip(), "可用时没有置灰提示")

        print("[9] 启动命令拼装(源码模式, Popen打桩不真起第二实例)")
        calls = []
        orig = subprocess.Popen
        subprocess.Popen = lambda cmd, **kw: calls.append((cmd, kw))
        try:
            btn2.click()
            app.processEvents()
        finally:
            subprocess.Popen = orig
        check(len(calls) == 1, f"点击只发起一次进程 (得{len(calls)}次)")
        if calls:
            cmd, kw = calls[0]
            check(cmd == [sys.executable, "-X", "utf8", "-m", "app.main",
                          "--library", str(mk)],
                  f"源码模式命令=本解释器 -X utf8 -m app.main --library (得{cmd})")
            check(kw.get("cwd") == str(PROJ),
                  f"cwd=项目根 (得{kw.get('cwd')})")
        win2.close()
        app.processEvents()
    finally:
        if ui_lib is not None:
            ui_lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            ui_lib.conn.close()
        if mk.exists():
            shutil.rmtree(mk, ignore_errors=True)
        restore_sample_dirs(moved)


def _ui_lib():
    """菜单测试用小库: 1张照片有记录, 各页refresh有东西可画。"""
    from app.db import Library
    from app.media import file_hash
    d = LIB_DIR / "ui_lib"
    lib = Library(d)
    lib.fill_species()
    p = d / "one.jpg"
    make_img(p, 99)
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    code = lib.conn.execute("SELECT code FROM species LIMIT 1").fetchone()["code"]
    pid = lib.add_photo(str(p), file_hash(p), p.stat().st_size,
                        p.stat().st_mtime, 640, 480, bid)
    lib.add_manual_record(pid, code)
    return lib


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    (LIB_DIR / "src").mkdir(parents=True)
    for i in range(6):
        make_img(LIB_DIR / "src" / f"sample_{i + 1}.jpg", i)
    try:
        lib = check_library()
        if lib is not None:
            check_menu(app)
    except Exception as e:      # 脚本自身异常也算失败, 打印便于定位
        import traceback
        traceback.print_exc()
        check(False, f"脚本异常: {e}")
    finally:
        settle_before_exit()
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
