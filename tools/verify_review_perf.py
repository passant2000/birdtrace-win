# -*- coding: utf-8 -*-
"""待复核性能回归(2026-12-13, 用户反馈「确认/不是鸟非常慢」的修复守护):
1) 确认与「不是鸟」只增量摘掉那一行, 不再整页重建待复核列表;
2) library_changed 只刷当前可见页, 隐藏页留到切过去时由 switch_to 刷;
3) 摘行后当前行落到「原来下一张」(最后一张落到新的最后一行);
4) 摘空后退回整页刷新, 显示「全部处理完毕」;
5) _skip_next_refresh 标记只消费一次(防止整页重建抵消增量收益)。

自包含: 临时库与合成照片放 data/_review_perf/, 结束整个删除。
真实窗口平台; 不跑模型; 不碰真实图库。
用法: python tools/verify_review_perf.py   (离线, 合成图)
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_review_perf"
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
    """收尾(照 verify_culling_fix): 防退出阶段偶发段错误。"""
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
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (70 + (i * 40) % 160, 110, 150))
    d = ImageDraw.Draw(im)
    d.ellipse([30 + (i * 25) % 90, 40, 180 + (i * 25) % 90, 200],
              fill=(230, 200, 120))
    im.save(path, "JPEG")


def run(app):
    from PySide6.QtWidgets import QLabel, QMessageBox
    import app.media as media
    from app.db import Library
    from app.ui.main_window import MainWindow
    from app.ui.review_page import ReviewPage

    lib = Library(LIB_DIR)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    codes = [r["code"] for r in lib.conn.execute(
        "SELECT code FROM species WHERE in_classifier=1 LIMIT 8").fetchall()]
    added = [0]

    def add(conf) -> int:
        i = added[0]
        added[0] += 1
        p = LIB_DIR / f"p{i}.jpg"
        make_img(p, i)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, "2026-06-01 08:00:00"))
        lib.add_records(pid, [{"species_code": codes[i % len(codes)],
                               "confidence": conf, "source": "sp"}])
        return pid

    # 40 张正常照片(让各页有数据) + 6 张待复核(置信<0.5)
    for _ in range(40):
        add(0.9)
    pend = [add(0.10 + k * 0.05) for k in range(6)]
    lib.conn.commit()

    win = MainWindow(lib, PROJ / "assets")
    win.show()
    app.processEvents()

    # 给每个页面的 refresh 套调用计数(不改变行为)
    calls = {}

    def wrap(key, page):
        fn = getattr(page, "refresh", None)
        if not callable(fn):
            return
        def counted(*a, **kw):
            calls[key] = calls.get(key, 0) + 1
            return fn(*a, **kw)
        page.refresh = counted

    for k, p in win.pages.items():
        wrap(k, p)

    win.switch_to("review")
    app.processEvents()
    rv: ReviewPage = win.pages["review"]

    # ---------- [1] 初始 ----------
    print("[1] 初始状态")
    check(len(rv._rows) == 6, f"待复核 6 行 (得{len(rv._rows)})")
    check("6" in rv.title.title_label.text(),
          f"标题含张数 (得{rv.title.title_label.text()!r})")
    ids0 = [r["item"]["record_id"] for r in rv._rows]
    review_calls = calls.get("review", 0)

    # ---------- [2] 确认当前行: 增量, 不整页重建 ----------
    print("[2] 确认当前行=增量摘行")
    rv._set_current(ids0[0])
    app.processEvents()
    before_other = {k: v for k, v in calls.items() if k != "review"}
    it0 = rv._rows[0]
    rv._confirm(it0["item"], it0["combo"])
    app.processEvents()
    check(len(rv._rows) == 5, f"行数 6→5 (得{len(rv._rows)})")
    check(calls.get("review", 0) == review_calls,
          f"待复核页未整页重建 (refresh 调用 {calls.get('review', 0)} 次, "
          f"原 {review_calls} 次)")
    check("5" in rv.title.title_label.text(),
          f"标题张数跟着减 (得{rv.title.title_label.text()!r})")
    check(rv._cur_id == ids0[1],
          "当前行落到「原来下一张」")
    same = all(calls.get(k, 0) == v for k, v in before_other.items())
    check(same, "隐藏页没有被 library_changed 重算")
    check(rv._skip_next_refresh is False,
          "_skip_next_refresh 已被消费(不会漏到下一次)")

    # ---------- [3] 切页时才刷隐藏页 ----------
    print("[3] 切页补刷")
    sp_before = calls.get("species", 0)
    win.switch_to("species")
    app.processEvents()
    check(calls.get("species", 0) > sp_before,
          f"切到鸟种页时补刷 (调用 {calls.get('species', 0)} 次)")
    win.switch_to("review")
    app.processEvents()

    # ---------- [4] 确认最后一行: 当前行落到新的最后一行 ----------
    print("[4] 确认最后一行")
    last_id = rv._rows[-1]["item"]["record_id"]
    rv._set_current(last_id)
    app.processEvents()
    it_last = rv._rows[-1]
    rv._confirm(it_last["item"], it_last["combo"])
    app.processEvents()
    check(rv._cur_id == rv._rows[-1]["item"]["record_id"],
          "当前行落到新的最后一行")

    # ---------- [5] 不是鸟: 增量摘行 + 数据落库 ----------
    print("[5] 不是鸟")
    orig_q = QMessageBox.question
    QMessageBox.question = staticmethod(
        lambda *a, **kw: QMessageBox.StandardButton.Yes)
    try:
        n_before = len(rv._rows)
        it = rv._rows[0]
        pid = it["item"]["photo_id"]
        rc = calls.get("review", 0)
        rv._not_bird(it["item"])
        app.processEvents()
        check(len(rv._rows) == n_before - 1,
              f"行数 {n_before}→{len(rv._rows)}")
        check(calls.get("review", 0) == rc, "不是鸟同样不整页重建")
        nrec = lib.conn.execute(
            "SELECT COUNT(*) FROM records WHERE photo_id=?", (pid,)
        ).fetchone()[0]
        rf = lib.conn.execute(
            "SELECT rec_fail FROM photos WHERE id=?", (pid,)).fetchone()[0]
        check(nrec == 0 and rf == 3,
              f"记录已清、照片进未识别 (records={nrec}, rec_fail={rf})")
    finally:
        QMessageBox.question = orig_q

    # ---------- [6] 摘空 → 全部处理完毕 ----------
    print("[6] 摘空")
    while rv._rows:
        it = rv._rows[0]
        rv._confirm(it["item"], it["combo"])
        app.processEvents()
    labels = [w.text() for w in rv.findChildren(QLabel)]
    check(lib.review_queue() == [], "库里待复核队列已空")
    check(any("全部处理完毕" in s for s in labels),
          f"页面显示「全部处理完毕」 (标签: {labels[:4]})")

    win.close()
    app.quit()


if __name__ == "__main__":
    main()
