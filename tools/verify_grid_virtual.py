# -*- coding: utf-8 -*-
"""时间线虚拟网格回归(2026-12-13 大图库首刷优化):
1) 只物化视口附近的行(远少于总张数); 顺序表/日期表仍是全量;
   行在块内等距、块总高按全量行数算(滚动条范围与旧实现一致);
2) 滚到底/回顶: 底部块建出格子、首块回收; 大跳转立即物化(不等节流);
   物化/回收前后内容总高不变; 可见行全部有格子;
3) 选中态跨回收保持(重新物化时按 _selected 还原), 未选中的不误带;
4) 滚动复用: 区间里已有的行/格子原样保留, 只增删进出区间的行;
5) 缩略图后台生成: 缺缩略图时格子先占位、refresh 不等生成; 页面自有
   线程池生成完逐张回填, 文件落盘;
6) 缩略图内存缓存有上限(LRU), 不随滚过的张数无限增长;
7) 切网格档位: 后台只认新尺寸(旧尺寸作业的图不进缓存不填格子);
8) 刷新后不再多余重建(时间树替换的空窗曾让列数来回变, 每次刷新白重建两遍);
9) 日锚点: (块,行号)算出的位置=当日首图实际位置; 点树的日期→按日分组;
10) 缩略图原子落盘: 生成途中目标路径不存在; 多线程同时生成同一张
    时读不到截断文件, 不留临时文件;
11) 原图可用性后台扫描(WP-V2): 刷新不被全库扫描挡住(先按 photos.missing
    画旧状态, 后台真扫); 扫完不一致自动重画, 丢失角标/横幅/photos.missing
    回写到位; 再扫一次结果没变时不重建、不写库; 页面隐藏期间扫出差异只
    记脏标记, 下次 refresh() 哪怕签名没变也强制重画; 文件恢复后标记与
    横幅清掉; classify_paths 的中止回调生效(要求停返回 None);
    代际守卫: 扫描在跑时库状态被推进(relink 改 path+invalidate)→
    旧快照回传整份丢弃并按当前库状态自动重扫, 不把刚修好的照片
    又写成丢失;
12) 退出收尾(必须放最后, stop 一旦置位不可逆): _thumb_shutdown 之后
    页面自有线程池在跑的作业全部收尾、不再排新作业、不再回传——防
    解释器收尾阶段还在跑 PIL 而崩(退出阶段 0xC0000409 噪声)。

自包含: 临时库与合成照片放 data/_grid_virtual/, 结束整个删除。
真实窗口平台; 不跑模型; 不碰真实图库。
用法: python tools/verify_grid_virtual.py
"""
from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_grid_virtual"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(
        Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")
    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    LIB_DIR.mkdir(parents=True)
    try:
        run(app)
    finally:
        settle_before_exit()
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


def settle_before_exit():
    import gc
    import time
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication
    # 页面自有线程池的退出收尾先做: _thumb_shutdown 等页面自己在跑的
    # 缩略图/原图可用性扫描作业结束(否则解释器收尾阶段还在跑 PIL, 会崩),
    # 之后才是原有的全局收尾(老页面没有该方法/该属性时自然跳过)
    app = QApplication.instance()
    if app is not None:
        for w in app.topLevelWidgets():
            pages = getattr(w, "pages", None)
            page = pages.get("timeline") if isinstance(pages, dict) else None
            if page is not None and hasattr(page, "_thumb_shutdown"):
                page._thumb_shutdown()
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
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (200, 150), (60 + (i * 31) % 180,
                                       90 + (i * 17) % 140,
                                       140 + (i * 7) % 100))
    d = ImageDraw.Draw(im)
    d.ellipse([20 + (i * 13) % 60, 30, 140 + (i * 13) % 60, 130],
              fill=(230, 200, 120))
    im.save(path, "JPEG", quality=70)


def visible_rows_missing(page, top: int, bot: int) -> int:
    """内容坐标 [top,bot) 视口范围内, 还没物化的行数(应为 0)。"""
    from PySide6.QtCore import QPoint
    bad = 0
    for blk in page._blocks:
        y = blk.mapTo(page.content, QPoint(0, 0)).y()
        for r in range(blk._rows):
            ry = y + r * blk.row_h
            if ry < bot and ry + blk.row_h > top and r not in blk._row_w:
                bad += 1
    return bad


def drain(page, app, timeout: float = 20.0):
    """等缩略图线程池跑完, 并且回填事件处理完。"""
    from PySide6.QtCore import QThreadPool
    pool = getattr(page, "_thumb_pool", None)   # 页面自有池(2026-12-13)
    if pool is not None:
        pool.waitForDone(int(timeout * 1000))
    else:                        # 老页面用全局池: 兜底
        QThreadPool.globalInstance().waitForDone(int(timeout * 1000))
    t0 = time.time()
    while page._thumb_pending and time.time() - t0 < 5:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def wait_scan(page, app, timeout: float = 20.0):
    """等后台原图可用性扫描(WP-V2)跑完, 并让界面线程处理完回传:
    扫完与画上去的不一致时页面会自动 refresh(force=True), 重画里被
    deleteLater 的旧横幅/格子要等真事件循环才销毁(单纯 processEvents
    冲不掉), 所以这里也用 QEventLoop 转拍, 之后的角标/横幅/库回写
    判定才是最终状态。"""
    from PySide6.QtCore import QEventLoop, QTimer
    pool = getattr(page, "_scan_pool", None)
    if pool is not None:
        pool.waitForDone(int(timeout * 1000))
    t0 = time.time()
    while getattr(page, "_scan_running", False) and time.time() - t0 < 5:
        loop = QEventLoop()
        QTimer.singleShot(30, loop.quit)
        loop.exec()
    loop = QEventLoop()
    QTimer.singleShot(150, loop.quit)
    loop.exec()
    app.processEvents()


def run(app):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    import app.media as media
    from app.db import Library
    from app.ui.main_window import MainWindow

    lib = Library(LIB_DIR)
    lib.fill_species()
    codes = [r["code"] for r in lib.conn.execute(
        "SELECT code FROM species WHERE in_classifier=1 LIMIT 20")]
    months = [(2026, m) for m in range(1, 7)]
    per_month = 60
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('CN-BJ')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    seq = 0
    ids_by_month: dict[str, list[int]] = {}
    for (yy, mm) in months:
        for k in range(per_month):
            i = seq
            seq += 1
            p = LIB_DIR / f"p{i:04d}.jpg"
            make_img(p, i)
            pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                                p.stat().st_mtime, 200, 150, bid)
            lib.conn.execute(
                "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                (pid, f"{yy}-{mm:02d}-{1 + k % 28:02d} 08:00:00"))
            lib.add_records(pid, [{"species_code": codes[i % len(codes)],
                                   "confidence": 0.9}])
            ids_by_month.setdefault(f"{yy}-{mm:02d}", []).append(pid)
    lib.conn.commit()

    win = MainWindow(lib, PROJ / "assets")
    win.show()
    win.switch_to("timeline")
    page = win.pages["timeline"]
    page.refresh(force=True)
    app.processEvents()
    QTest.qWait(150)            # 等 singleShot 的可见行更新
    app.processEvents()

    total = per_month * len(months)
    cols = page._wanted_cols()
    bar = page.scroll.verticalScrollBar()
    print(f"[1] 规模 {total} 张, {len(months)} 个月块, {cols} 列")
    check(len(page._blocks) == len(months),
          f"月块数={len(months)} (得{len(page._blocks)})")
    check(len(page._order_ids) == total,
          f"顺序表全量={total} (得{len(page._order_ids)})")
    check(len(page._iso_dates) == total,
          f"日期表全量={total} (得{len(page._iso_dates)})")
    n_mat = len(page._grid_items)
    check(0 < n_mat < total // 2,
          f"只物化可见行: 格子 {n_mat} 个 < 一半({total // 2})")
    check(bar.maximum() > 0, "内容高度正确(可滚动)")
    vp = page.scroll.viewport().height()
    lh = max(18, round(page._tile / 6))
    row_h = page._tile + lh + 10
    blk0 = page._blocks[0]
    exp_rows = (per_month + cols - 1) // cols
    check(blk0.row_h == row_h and blk0._rows == exp_rows,
          f"行高/总行数 (行高{blk0.row_h} 应{row_h}; 行数{blk0._rows} 应{exp_rows})")
    check(blk0.height() == blk0._rows * row_h - 10,
          f"块总高按全量行数算 (得{blk0.height()} 应{blk0._rows * row_h - 10})")
    check(all(w.y() == (r - blk0._first) * row_h
              for r, (w, _ps) in blk0._row_w.items()),
          "行在块内等距(没物化的高度没有摊进行距)")
    check(all(w.height() == page._tile + lh
              for w, _ps in blk0._row_w.values()), "行高=格子高")
    check(all(it.x() == c * (page._tile + 10) and it.parentWidget() is w
              and it.height() == page._tile + lh
              for w, ps in blk0._row_w.values()
              for c, (_pid, it) in enumerate(ps)),
          "格子在行内按列距排列, 尺寸正确")
    check(visible_rows_missing(page, bar.value(), bar.value() + vp) == 0,
          "可见行全部有格子")
    check(len(page._grid_items) == sum(len(ps) for b in page._blocks
                                        for _w, ps in b._row_w.values()),
          "_grid_items 与已物化格子一一对应")

    # ---------- [2] 滚到底/回顶 ----------
    print("[2] 滚到底/回顶")
    # 时间线是新的在前: 首块=最新月份, 末块=最早月份(按 lib.timeline() 顺序)
    ym_order = list(lib.timeline().keys())
    top_ids = ids_by_month[ym_order[0]]
    bot_ids = ids_by_month[ym_order[-1]]
    mx0, h0 = bar.maximum(), page.content.height()
    bar.setValue(bar.maximum())      # 大跳转: 不等 40ms 节流, 立即物化
    check(any(pid in page._grid_items for pid in bot_ids),
          "滚到底: 大跳转立即物化底部块(不等节流)")
    check(not any(pid in page._grid_items for pid in top_ids),
          f"滚到底: 首块已回收 (剩余格子 {len(page._grid_items)})")
    QTest.qWait(150)
    app.processEvents()
    page._update_visible_blocks()    # 定时器节流外再兜底一次, 断言稳定
    check(len(page._grid_items) < total // 2,
          f"滚动后仍只物化可见行 (得{len(page._grid_items)})")
    check(bar.maximum() == mx0 and page.content.height() == h0,
          f"物化/回收前后内容总高不变 (max {mx0}→{bar.maximum()})")
    check(visible_rows_missing(page, bar.value(), bar.value() + vp) == 0,
          "底部可见行全部有格子")
    blk_last = page._blocks[-1]
    check(blk_last._last == blk_last._rows - 1,
          f"末块: 最后一行已物化 (区间 {blk_last._first}..{blk_last._last}, "
          f"共 {blk_last._rows} 行)")
    bar.setValue(0)
    check(any(pid in page._grid_items for pid in top_ids),
          "回顶: 大跳转立即重新物化首块")
    QTest.qWait(150)
    app.processEvents()
    check(not any(pid in page._grid_items for pid in bot_ids),
          "回顶: 末块已回收")

    # ---------- [3] 选中态跨回收保持 ----------
    print("[3] 选中态")
    page._update_visible_blocks()
    pid0, pid1 = page._order_ids[0], page._order_ids[1]    # 首块首行前两张
    check(pid0 in page._grid_items and pid1 in page._grid_items,
          "首行两张已物化")
    page._selected.clear()
    page._selected.add(pid0)
    page._grid_items[pid0].set_selected(True)
    bar.setValue(bar.maximum())
    QTest.qWait(120)
    app.processEvents()
    check(pid0 not in page._grid_items, "滚到底: 选中格子已回收")
    bar.setValue(0)
    QTest.qWait(120)
    app.processEvents()
    it = page._grid_items.get(pid0)
    it1 = page._grid_items.get(pid1)
    check(it is not None and it.selected, "回收再物化后选中态保持")
    check(it1 is not None and not it1.selected, "未选中的格子不误带选中态")
    page._selected.clear()
    if it is not None:
        it.set_selected(False)

    # ---------- [4] 滚动复用 ----------
    print("[4] 滚动复用")
    page._update_visible_blocks()
    blk0 = page._blocks[0]
    rows0 = {r: id(w) for r, (w, _ps) in blk0._row_w.items()}
    its0 = {pid: id(it) for _w, ps in blk0._row_w.values()
            for pid, it in ps}
    y0 = blk0.mapTo(page.content, QPoint(0, 0)).y()
    # 滚到首块缓冲区之外一行: 区间至少上移一行(上面有行被回收), 下面补新行
    bar.setValue(y0 + blk0.BUFFER + row_h + 8)
    QTest.qWait(150)
    app.processEvents()
    kept = [r for r in rows0 if r >= blk0._first]
    check(1 <= blk0._first <= 3 and len(kept) >= 4,
          f"区间上移 (原0..{max(rows0)} 现{blk0._first}..{blk0._last})")
    check(all(id(blk0._row_w[r][0]) == rows0[r] for r in kept),
          f"已有的 {len(kept)} 行控件原样保留")
    kept_pids = [pid for r in kept for pid, _it in blk0._row_w[r][1]]
    check(all(id(page._grid_items[pid]) == its0[pid] for pid in kept_pids),
          "已有格子原样保留(不重建)")
    check(all(r not in blk0._row_w for r in rows0 if r < blk0._first),
          "离开区间的行已回收")
    new_rows = [r for r in blk0._row_w if r > max(rows0)]
    keep_ids = {rows0[r] for r in kept}
    check(bool(new_rows) and all(id(blk0._row_w[r][0]) not in keep_ids
                                 for r in new_rows),
          f"进入区间的是新建的行 ({len(new_rows)} 行)")
    check(len(page._grid_items) == sum(len(ps) for b in page._blocks
                                        for _w, ps in b._row_w.values()),
          "_grid_items 与已物化格子一一对应")
    check(visible_rows_missing(page, bar.value(), bar.value() + vp) == 0,
          "可见行全部有格子")
    bar.setValue(0)
    QTest.qWait(150)
    app.processEvents()

    # ---------- [5] 缩略图后台生成 ----------
    print("[5] 缩略图后台生成")
    drain(page, app)                 # 先让之前的作业跑完, 再清掉缓存文件重来
    shutil.rmtree(LIB_DIR / "thumbnails", ignore_errors=True)
    page._thumb_cache.clear()
    page._thumb_failed.clear()
    page.refresh(force=True)         # 同步返回, 中间不处理事件
    items = list(page._grid_items.values())
    check(bool(items) and all(it.pixmap is None for it in items),
          f"缺缩略图: {len(items)} 个格子先占位, refresh 不等生成")
    check(len(page._thumb_pending) == len(items),
          f"每个格子排了 1 个后台作业 (作业 {len(page._thumb_pending)})")
    drain(page, app)
    items = list(page._grid_items.values())
    check(all(it.pixmap is not None and not it.pixmap.isNull()
              for it in items), "线程池生成完: 可见格子全部回填缩略图")
    tdir = LIB_DIR / "thumbnails"
    n_files = len(list(tdir.rglob("*.webp"))) if tdir.exists() else 0
    check(n_files >= len(items), f"缩略图文件已落盘 ({n_files} 个)")
    check(not page._thumb_failed,
          f"没有生成失败的 (失败 {len(page._thumb_failed)})")
    check(len(page._thumb_cache) == len(items),
          f"回填的缩略图都进了内存缓存 (得{len(page._thumb_cache)})")

    # ---------- [6] 缩略图缓存上限 ----------
    print("[6] 缩略图缓存上限")
    phs = {p["id"]: p for lst in page._raw.values() for p in lst}
    hashes = {r["id"]: r["file_hash"] for r in lib.conn.execute(
        "SELECT id, file_hash FROM photos")}
    pids20 = ids_by_month["2026-01"][:20]
    page._thumb_cap = 8
    page._thumb_cache.clear()
    for pid in pids20:               # 先保证文件都在(测试准备, 不走后台)
        media.ensure_thumbnail(LIB_DIR, phs[pid]["path"], hashes[pid],
                               max(256, page._tile))
        page._thumb(phs[pid])
    check(len(page._thumb_cache) == 8,
          f"LRU 上限生效 (得{len(page._thumb_cache)} / 上限 8)")
    check(list(page._thumb_cache) == pids20[-8:],
          "留下的是最近用过的 8 张")
    page._thumb_cap = 1500

    # ---------- [7] 切档位: 后台只认新尺寸 ----------
    print("[7] 切档位与后台缩略图")
    shutil.rmtree(LIB_DIR / "thumbnails", ignore_errors=True)
    page._thumb_cache.clear()
    page._thumb_failed.clear()
    page.refresh(force=True)         # 132 档: (pid, 256) 作业排队, 还没回填
    lib.set_setting("grid_tile", "320")
    page._tier_changed()             # 立刻切到 320 档: (pid, 320) 也要排得上
    check(any(k[1] == 320 for k in page._thumb_pending),
          "切档位后新尺寸的作业排得上(不被旧尺寸的同名作业挡住)")
    drain(page, app)
    vis = list(page._grid_items.values())
    check(bool(vis) and all(it.pixmap is not None for it in vis),
          "切档位后可见格子都回填了缩略图")
    sizes = {page._thumb_cache[pid][0] for pid in page._thumb_cache}
    check(sizes == {320}, f"缓存里只有当前档位的 320 缩略图 (得{sorted(sizes)})")
    check(all(it.tile == 320 for it in vis), "格子按 320 档显示")
    lib.set_setting("grid_tile", "132")
    page._tier_changed()
    app.processEvents()
    QTest.qWait(150)
    app.processEvents()

    # ---------- [8] 刷新后不多余重建 ----------
    print("[8] 刷新后不多余重建")
    from PySide6.QtCore import QEventLoop, QTimer
    n_tree = {"n": 0}
    _orig_build_tree = page._build_tree

    def _count_tree(*a, **k):
        n_tree["n"] += 1
        return _orig_build_tree(*a, **k)

    page._build_tree = _count_tree
    page.refresh(force=True)
    n0 = n_tree["n"]
    check(page.tree_nav.isVisible(), "时间树刷新后立即可见")
    loop = QEventLoop()
    QTimer.singleShot(400, loop.quit)
    loop.exec()
    app.processEvents()
    check(n_tree["n"] == n0,
          f"刷新后不再触发整页重建 (多余重建 {n_tree['n'] - n0} 次)")
    check(page._cur_cols == page._wanted_cols(),
          f"列数稳定 (cur={page._cur_cols} want={page._wanted_cols()})")
    check(visible_rows_missing(page, bar.value(), bar.value() + vp) == 0,
          "可见行全部有格子")
    page._build_tree = _orig_build_tree

    # ---------- [10] 缩略图原子落盘 ----------
    # 后台线程生成缩略图后, 可能与界面线程同时写同一张: 旧的「直接写目标
    # 路径」会留下半截文件(压测 138 次读里 127 次读到截断图, 之后永远读不出)
    print("[10] 缩略图原子落盘")
    import threading
    from PIL import Image as _PILImage
    pid_c = pids20[0]
    h_c, path_c = hashes[pid_c], phs[pid_c]["path"]
    tp_c = media.thumb_path(LIB_DIR, h_c, 200)
    # 机制(确定性): 生成途中目标路径不存在, 图写进临时文件, 写完才替换
    tp_c.unlink(missing_ok=True)
    seen = []
    _orig_save = _PILImage.Image.save

    def _spy(self_im, fp, *a, **k):
        seen.append((Path(str(fp)), tp_c.exists()))
        return _orig_save(self_im, fp, *a, **k)

    _PILImage.Image.save = _spy
    try:
        out = media.ensure_thumbnail(LIB_DIR, path_c, h_c, 200)
    finally:
        _PILImage.Image.save = _orig_save
    check(len(seen) == 1 and seen[0][0] != tp_c
          and str(seen[0][0]).startswith(str(tp_c))
          and seen[0][0].suffix == ".tmp" and not seen[0][1],
          f"先写临时文件, 写的时候目标路径还不存在 "
          f"(写 {len(seen)} 次, 目标已存在={seen[0][1] if seen else None})")
    check(out == tp_c and tp_c.exists(), "写完才替换到目标路径")

    # 压力: 多线程反复「删掉→重新生成」同一张, 同时读——读到的都是完整文件
    def _writer():
        for _ in range(12):
            try:
                tp_c.unlink(missing_ok=True)
                media.ensure_thumbnail(LIB_DIR, path_c, h_c, 200)
            except Exception:
                pass
            time.sleep(0.002)

    ths = [threading.Thread(target=_writer) for _ in range(6)]
    for th in ths:
        th.start()
    n_read = torn = 0
    kinds: list[str] = []
    for _ in range(150):
        if tp_c.exists():
            n_read += 1
            try:
                with _PILImage.open(tp_c) as im:
                    im.load()
                    if im.size != (200, 150):
                        torn += 1
                        kinds.append(f"尺寸{im.size}")
            except (FileNotFoundError, PermissionError):
                pass            # 正被写线程删除(待删除状态): 不是半截文件
            except Exception as e:   # 截断/损坏才会走到这里
                torn += 1
                kinds.append(type(e).__name__)
        time.sleep(0.002)
    for th in ths:
        th.join()
    media.ensure_thumbnail(LIB_DIR, path_c, h_c, 200)
    check(torn == 0, f"边写边读 {n_read} 次, 没读到截断/损坏文件 (坏 {torn} {kinds[:4]})")
    leftovers = list((LIB_DIR / "thumbnails").rglob("*.tmp"))
    check(not leftovers, f"没有残留的临时文件 (得 {len(leftovers)})")

    # ---------- [9] 日锚点 ----------
    print("[9] 日锚点")
    page.refresh(force=True)
    app.processEvents()
    QTest.qWait(150)
    app.processEvents()
    # 月模式: 找一个行号≥3的日锚点, 核对「(块,行号)」算出的位置=
    # 当日首图(顺序表+日期表里该日期的第一张)的实际位置
    dk, (blk, r) = next((dk, e) for dk, e in page._day_item.items()
                        if e[1] >= 3)
    y_anchor = blk.mapTo(page.content, QPoint(0, 0)).y() + r * blk.row_h
    day_iso = dk.replace("|", "-")
    first_pid = next(pid for pid in page._order_ids
                     if page._iso_dates[pid] == day_iso)
    bar.setValue(y_anchor - 12)      # 与 _on_tree_click 同样的落点
    QTest.qWait(150)
    app.processEvents()
    it = page._grid_items.get(first_pid)
    got = it.mapTo(page.content, QPoint(0, 0)).y() if it is not None else None
    check(got == y_anchor,
          f"(块,行号)算出的位置=当日首图实际位置 ({dk}: 算 {y_anchor} / 实际 {got})")
    got_v = it.mapTo(page.scroll.viewport(), QPoint(0, 0)).y() \
        if it is not None else None
    check(got_v == 12, f"当日首图落在视口顶部 (得 y={got_v}, 应 12)")
    # 点时间树里的日期 → 按日分组并聚焦
    key = "2026-03|15"
    item = next((it for it in page._tree_all_items()
                 if it.data(0, Qt.UserRole) == key), None)
    check(item is not None, "时间树里有日期节点")
    if item is not None:
        page._on_tree_click(item, 0)
        app.processEvents()
        QTest.qWait(150)
        app.processEvents()
        check(page._group_level == "day" and page._group_day == "2026-03-15",
              "点日期→按日分组并聚焦该日")
        check(len(page._blocks) == 1,
              f"只建 1 个日块 (得{len(page._blocks)})")
        exp = [ids_by_month["2026-03"][14], ids_by_month["2026-03"][42]]
        check(all(pid in page._grid_items for pid in exp),
              "当天 2 张都建出了格子")
        check(page._day_item.get(key) == (page._blocks[0], 0),
              "日锚点指向该日块第 0 行")
        cur = page.tree_nav.currentItem()
        check(cur is not None and cur.data(0, Qt.UserRole) == key,
              "树里选中项=点的日期")
    page._group_level = "month"
    page._group_day = None
    page.refresh(force=True)
    app.processEvents()
    QTest.qWait(150)

    # ---------- [11] 原图可用性后台扫描(WP-V2) ----------
    # 时间线刷新不再同步等全库逐卷 stat(2万张0.7~1.7秒): 先按上次扫描
    # 回写的 photos.missing 画旧状态, 真扫描在页面自有单线程池里做,
    # 扫完与画的不一致才自动重画一次
    print("[11] 原图可用性后台扫描: 刷新不等扫描 / 扫完不一致自动重画")
    from PySide6.QtWidgets import QLabel as _QLabel
    import app.ui.timeline.month_view as _mv
    from app.core.offline import classify_paths as _real_cls
    bar.setValue(0)
    QTest.qWait(150)
    app.processEvents()
    wait_scan(page, app)             # 清场: 保证没有在跑/在队的扫描
    pidA = page._order_ids[0]        # 首行第一张
    pidB = page._order_ids[1]        # 首行第二张(第4小节用)
    pathA = Path(phs[pidA]["path"])
    pathB = Path(phs[pidB]["path"])

    # (1) 删文件造"不在原位置", 扫描换成先睡0.6s的替身放大后台窗口:
    # refresh 必须不等扫描就同步返回, 此刻画的还是旧状态
    pathA.unlink()
    check(lib.conn.execute("SELECT missing FROM photos WHERE id=?",
                           (pidA,)).fetchone()[0] == 0,
          "准备: 库里 missing 仍为 0(此前扫描全可用)")
    _orig_cls = _mv.classify_paths

    def _slow_cls(items, stop=None):
        time.sleep(0.6)
        return _orig_cls(items, stop)

    _mv.classify_paths = _slow_cls
    lib._fs_cache = None
    t0 = time.perf_counter()
    page.refresh(force=True)
    dt = time.perf_counter() - t0
    check(dt < 0.3, f"refresh 同步返回不被扫描挡住 ({dt * 1000:.0f} ms < 300 ms)")
    check(page._scan_running, "此刻后台扫描在跑")
    itA = page._grid_items.get(pidA)
    check(itA is not None and itA.corner != "文件丢失"
          and pidA not in page._missing_ids,
          f"此刻画的还是旧状态: 尚无文件丢失角标 (corner={getattr(itA, 'corner', None)})")

    # (2) 等扫描完成: 页面自动重画, 丢失角标/横幅/库回写都到位
    wait_scan(page, app)
    check(page._missing_ids == {pidA},
          f"扫描完成回画: _missing_ids={{pidA}} (得{sorted(page._missing_ids)})")
    itA = page._grid_items.get(pidA)
    check(itA is not None and itA.corner == "文件丢失", "格子角标=文件丢失")
    n_banner = sum(1 for w in page.content.findChildren(_QLabel)
                   if "不在原位置" in (w.text() or ""))
    check(n_banner == 1, f"丢失横幅出现 (得{n_banner})")
    check(lib.conn.execute("SELECT missing FROM photos WHERE id=?",
                           (pidA,)).fetchone()[0] == 2,
          "photos.missing 回写=2(不在原位置)")

    # (3) 撤替身再扫一次: 结果没变 → 不重建、不写库(此前每次扫描都写库)
    _mv.classify_paths = _orig_cls
    tc0 = lib.conn.total_changes
    n_tree = {"n": 0}
    _orig_build_tree = page._build_tree

    def _count_tree(*a, **k):
        n_tree["n"] += 1
        return _orig_build_tree(*a, **k)

    page._build_tree = _count_tree
    lib._fs_cache = None
    page.refresh(force=True)         # 只这一次重建本身该算 1 次
    wait_scan(page, app)
    check(n_tree["n"] == 1,
          f"结果没变: 没有额外重建 (build_tree {n_tree['n']} 次, 应 1)")
    check(lib.conn.total_changes == tc0,
          f"结果没变: 不写库 (total_changes {lib.conn.total_changes - tc0} 增量)")
    page._build_tree = _orig_build_tree

    # (4) 页面隐藏期间扫出差异: 只记脏标记, 下次 refresh() 哪怕数据签名
    # 没变也强制重画(切回时间线不停留在旧标记)
    page.setVisible(False)
    pathB.unlink()
    lib._fs_cache = None
    page.refresh(force=True)         # 隐藏时照常画, 画的是旧状态
    wait_scan(page, app)
    check(pidA in page._missing_ids and pidB not in page._missing_ids,
          f"隐藏时不重画: _missing_ids 还只有 pidA (得{sorted(page._missing_ids)})")
    check(page._fs_dirty, "隐藏期间扫出差异: 脏标记已记下")
    page.setVisible(True)
    page.refresh()                   # 不带 force: 数据签名没变, 靠脏标记强制
    check(pidA in page._missing_ids and pidB in page._missing_ids,
          f"切回可见后 refresh(): 脏标记触发重画 (得{sorted(page._missing_ids)})")
    check(not page._fs_dirty, "脏标记已被消费")

    # (5) 文件恢复: 重画后丢失集/横幅清空, 库回写 missing=0
    make_img(pathA, 0)
    make_img(pathB, 0)
    lib._fs_cache = None
    page.refresh(force=True)
    wait_scan(page, app)
    check(page._missing_ids == set(),
          f"文件恢复: 丢失集清空 (得{sorted(page._missing_ids)})")
    n_banner = sum(1 for w in page.content.findChildren(_QLabel)
                   if "不在原位置" in (w.text() or ""))
    check(n_banner == 0, f"丢失横幅消失 (得{n_banner})")
    col2 = {r["id"]: r["missing"] for r in lib.conn.execute(
        "SELECT id, missing FROM photos WHERE id IN (?,?)", (pidA, pidB))}
    check(col2 == {pidA: 0, pidB: 0}, f"库里两行 missing 回写=0 ({col2})")

    # (6) classify_paths 的中止回调: 要求停返回 None; 不传 stop 结果不变
    check(_real_cls([(1, str(pathA)), (2, str(pathB))],
                    stop=lambda: True) is None,
          "中止回调: 要求停 → 返回 None")
    free = next(f"{L}:\\" for L in reversed("ZYXWVUTSRQPONMLKJIHGFEDCBA")
                if not Path(f"{L}:\\").exists())   # 本机不存在的盘符
    cls6 = _real_cls([(1, str(pathA)), (2, str(LIB_DIR / "no_such.jpg")),
                      (3, free + "成片\\x.jpg"), (4, free + "x\\y.jpg")])
    check(cls6 == {"ok": [1], "missing": [2], "offline": {free: [3, 4]}},
          f"不传 stop: 结果与改造前一致 ({cls6})")

    # (7) 代际守卫: 扫描在跑期间库状态被推进(relink 改 path+invalidate),
    # 旧快照回传必须整份丢弃并自动按当前库状态重扫——否则旧结果会把刚
    # 修好的照片又写成丢失、还挂进3秒缓存, 看起来像「重新链接没生效」
    from PySide6.QtCore import QEventLoop, QTimer as _QTimer
    bar.setValue(0)
    QTest.qWait(150)
    app.processEvents()
    wait_scan(page, app)             # 清场: 没有在跑/在队的扫描
    check(pidA in page._grid_items and page._missing_ids == set()
          and pathA.exists(),
          f"代际守卫前提: pidA 在屏、无丢失、文件在 (得 {sorted(page._missing_ids)})")
    gate = threading.Event()
    reached = {"blocked": False}

    def _gated_cls(items, stop=None):
        reached["blocked"] = True    # 先标记已进入替身(说明快照已取好)
        gate.wait(10)                # 卡住旧扫描, 模拟扫描慢于库状态推进
        return _orig_cls(items, stop)

    _mv.classify_paths = _gated_cls
    n_apply = {"n": 0}
    _orig_apply = lib.apply_file_status

    def _count_apply(cls):
        n_apply["n"] += 1
        return _orig_apply(cls)

    lib.apply_file_status = _count_apply
    gen0 = getattr(lib, "_fs_gen", 0)
    lib._fs_cache = None
    page.refresh(force=True)         # 旧快照取好, 作业卡在替身上
    t0 = time.perf_counter()
    while not reached["blocked"] and time.perf_counter() - t0 < 5:
        loop = QEventLoop()
        _QTimer.singleShot(20, loop.quit)
        loop.exec()
    check(reached["blocked"] and page._scan_running,
          "代际守卫: 旧快照已在后台扫描中(替身卡住)")
    # 界面线程模拟 relink(relink_photos 同款收尾: 旧位置文件已没有,
    # path 换到新文件 + missing=0 + invalidate)
    pathA.unlink()
    relinked = LIB_DIR / "relinked_a.jpg"
    make_img(relinked, 1)
    lib.conn.execute("UPDATE photos SET path=?, missing=0 WHERE id=?",
                     (str(relinked), pidA))
    lib.conn.commit()
    lib.invalidate_file_status()
    check(getattr(lib, "_fs_gen", 0) == gen0 + 1,
          "relink 的 invalidate: 代数+1(旧快照就此作废)")
    gate.set()                       # 放行: 旧扫描带着旧路径快照回传
    wait_scan(page, app)             # 丢弃 → 自动重扫 → 回写落地
    check(n_apply["n"] == 1,
          f"旧快照被整份丢弃(apply 只被重扫调 1 次, 得 {n_apply['n']})")
    check(getattr(lib, "_fs_gen", 0) == gen0 + 1,
          "后台回传不推进代数(只有 invalidate 加过 1)")
    check(lib.conn.execute("SELECT missing FROM photos WHERE id=?",
                           (pidA,)).fetchone()[0] == 0,
          "旧结果没把重新链接好的照片写回 missing=2")
    itA = page._grid_items.get(pidA)
    check(itA is not None and itA.corner != "文件丢失"
          and pidA not in page._missing_ids,
          f"页面上没有它的丢失角标 (corner={getattr(itA, 'corner', None)})")
    check(not page._scan_running, "重扫已完成 (_scan_running 归假)")
    lib.apply_file_status = _orig_apply
    _mv.classify_paths = _orig_cls
    lib.conn.execute("UPDATE photos SET path=? WHERE id=?",
                     (str(pathA), pidA))   # 还原 path(文件在, 保持库一致)
    lib.conn.commit()

    # ---------- [12] 退出收尾(必须放最后) ----------
    # _thumb_shutdown 一旦把 stop 置位就不可逆: 后面任何节都别再排作业,
    # 所以整节放最后、win.close() 之前
    print("[12] 退出收尾: 在跑的作业收尾、不再排新作业、不再回传")
    drain(page, app)                 # 先让在跑的作业清零, 结果才是确定的
    shutil.rmtree(LIB_DIR / "thumbnails", ignore_errors=True)
    page._thumb_cache.clear()
    page._thumb_failed.clear()
    page._thumb_pending.clear()
    page._thumb_waiting.clear()
    page.refresh(force=True)         # 缺缩略图: 作业排上队(此处不处理事件)
    page._thumb_shutdown()
    check(page._thumb_pool.activeThreadCount() == 0,
          f"退出收尾: 在跑的作业都已结束 (active="
          f"{page._thumb_pool.activeThreadCount()})")
    k = len(page._thumb_pending)     # 在 shutdown 之后取: 回传会 pop 它
    page._thumb_async(999999, "x.jpg", "deadbeef", 256)
    check(len(page._thumb_pending) == k,
          f"退出后不再排新作业 (pending {len(page._thumb_pending)} 应 {k})")
    # 退出收尾置 stop 前完成、信号还在排队的那批作业, 其回传是合法的
    # (线程池作业不靠事件循环启动, 偶有作业赶在置 stop 前一瞬完成)——
    # 先 processEvents 冲掉这批旧回传, 计数器只统计 shutdown 之后的
    # 新回传: 置 stop 后 run() 里一律不再 emit, 这里必须恒为 0
    app.processEvents()
    n = {"n": 0}                     # 回传计数器(连信号本身一起数)
    page._thumb_sig.ready.connect(lambda *_a: n.__setitem__("n", n["n"] + 1))
    QTest.qWait(300)
    app.processEvents()
    check(n["n"] == 0, f"退出后不再回传 (回传 {n['n']} 次)")

    win.close()
    app.quit()


if __name__ == "__main__":
    main()
