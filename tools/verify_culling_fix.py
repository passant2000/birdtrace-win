# -*- coding: utf-8 -*-
"""选片标记四项修复验证(2026-12-13):
① 时间线「全选」在筛选生效时只选当前筛选出的照片(旧行为=整个图库);
② best_of_year(年度十八图)不选「拒绝」片;
③ best_share_cards(按日期范围批量分享卡)不选「拒绝」片,
   share_card_rows(用户显式挑选)不受限;
④ set_pick 批量打三态不再清掉已有备注(note=None=保留原备注,
   显式传串含空串=改写/清空, pick=''清态仍清备注)。

自包含: 临时库与合成照片放 data/_culling_fix_test/, 结束整个删除。
UI 部分照 verify_culling.py / verify_scroll_restore.py 的现成写法构建
时间线页面(真实窗口平台跑, 过程中会短暂弹出窗口)。
用法: python tools/verify_culling_fix.py   (离线, 合成图, 不跑模型)
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_culling_fix_test"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QWidget
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    from app import i18n, theme
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    if LIB_DIR.exists():
        shutil.rmtree(LIB_DIR)
    LIB_DIR.mkdir(parents=True)
    page = None
    try:
        run(app)
    finally:
        settle_before_exit()
        for d in (LIB_DIR,):
            shutil.rmtree(d, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


def settle_before_exit():
    """收尾(照 verify_batch_share._settle_before_exit): 防退出阶段
    偶发 0xC0000409/段错误——等线程池排空→关顶层窗口→processEvents。"""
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
    """i不同的合成图(像素不同→hash不同), 有主体块供缩略图渲染。"""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (70 + (i * 40) % 160, 110, 150))
    d = ImageDraw.Draw(im)
    d.ellipse([30 + (i * 25) % 90, 40, 180 + (i * 25) % 90, 200],
              fill=(230, 200, 120))
    im.save(path, "JPEG")


def run(app):
    import app.media as media
    from app.db import Library

    lib = Library(LIB_DIR)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    kcode = lib.conn.execute(
        "SELECT code FROM species LIMIT 1").fetchone()["code"]

    added = [0]

    def add(aest, day) -> int:
        """同鸟种合成照片一张: EXIF日期2026-05-{day}, 可选美学分。"""
        i = added[0]
        added[0] += 1
        p = LIB_DIR / f"p{i}.jpg"
        make_img(p, i)
        pid = lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                            p.stat().st_mtime, 320, 240, bid)
        lib.conn.execute(
            "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
            (pid, f"2026-05-{day:02d} 08:00:00"))
        lib.add_records(pid, [{"species_code": kcode, "confidence": 0.9}])
        if aest is not None:
            lib.set_aesthetic(pid, aest)
        return pid

    def picks() -> dict:
        return {r["id"]: (r["pick"] or "", r["pick_note"] or "")
                for r in lib.conn.execute(
                    "SELECT id, pick, pick_note FROM photos")}

    # ---------- [1] 年度十八图: 拒绝片不参与 ----------
    print("[1] 十八图(best_of_year)不选拒绝片")
    a_top = add(0.90, 20)     # 同鸟种三张, 美学分最高的那张
    b_mid = add(0.80, 20)
    c_low = add(0.70, 20)
    lib.set_pick([a_top], "reject", "糊了")
    ids = [b["photo_id"] for b in lib.best_of_year("2026")]
    check(a_top not in ids and b_mid in ids,
          "美学最高的拒绝片被排除, 次高补上")
    lib.set_pick([a_top], "")
    ids2 = [b["photo_id"] for b in lib.best_of_year("2026")]
    check(ids2[:1] == [a_top], "清掉标记后回到第一位")
    lib.set_pick([a_top], "keep")
    ids3 = [b["photo_id"] for b in lib.best_of_year("2026")]
    check(ids3[:1] == [a_top], "标「保留」不受影响")
    lib.set_pick([a_top], "pending")
    ids4 = [b["photo_id"] for b in lib.best_of_year("2026")]
    check(ids4[:1] == [a_top], "标「待定」不受影响")
    lib.set_pick([a_top], "")   # 还原, 后面章节重设

    # ---------- [2] 分享卡: 拒绝片不参与, 显式挑选仍返回 ----------
    print("[2] 分享卡(best_share_cards)不选拒绝片")
    lib.set_pick([a_top], "reject", "糊了")
    cards = lib.best_share_cards("2026-01-01", "2026-12-31")
    cids = [c["photo_id"] for c in cards]
    check(a_top not in cids and b_mid in cids,
          "日期范围出卡的候选不含拒绝片(次高补上)")
    rows = lib.share_card_rows([a_top])
    check([r["photo_id"] for r in rows] == [a_top],
          "share_card_rows 显式传入拒绝片仍返回(用户显式挑选优先)")
    lib.set_pick([a_top], "")
    cards2 = lib.best_share_cards("2026-01-01", "2026-12-31")
    check(bool(cards2) and cards2[0]["photo_id"] == a_top,
          "清除拒绝后回到候选首位")

    # ---------- [3] set_pick 备注语义 ----------
    print("[3] 批量打三态保留备注")
    lib.set_pick([b_mid], "keep", "构图最佳")
    check(picks()[b_mid] == ("keep", "构图最佳"), "三态+备注落库")
    lib.set_pick([b_mid], "pending")            # 不传note
    check(picks()[b_mid] == ("pending", "构图最佳"),
          "改三态不传note → 备注保留")
    lib.set_pick([b_mid], "reject", "糊了")     # 显式传串
    check(picks()[b_mid] == ("reject", "糊了"), "显式备注覆盖旧备注")
    lib.set_pick([b_mid], "keep", "")           # 空串=显式清空
    check(picks()[b_mid] == ("keep", ""), "显式空串清空备注")
    lib.set_pick([b_mid], "")                   # 清态
    check(picks()[b_mid] == ("", ""), "清态同时清三态与备注")
    # 批量: 有备注/无备注混在一批, 打三态各保原样
    lib.set_pick([a_top], "keep", "甲")
    lib.set_pick([c_low], "keep", "丙")
    lib.set_pick([a_top, b_mid, c_low], "keep")   # b_mid 此时无备注
    got = picks()
    check(got[a_top] == ("keep", "甲") and got[b_mid] == ("keep", "")
          and got[c_low] == ("keep", "丙"),
          "批量打三态: 有备注保留原样, 无备注仍为空")
    lib.set_pick([a_top, b_mid, c_low], "")   # 还原全清, [4]重设

    # ---------- [4] 时间线全选: 筛选生效只选当前显示 ----------
    print("[4] 全选(界面层)")
    d_rej = add(None, 21)
    e_free = add(None, 21)
    f_free = add(None, 21)
    keeps = {a_top, b_mid}
    lib.set_pick([a_top, b_mid], "keep", "好")
    lib.set_pick([c_low, d_rej], "reject", "糊")
    lib.set_pick([e_free, f_free], "")
    from PySide6.QtWidgets import QWidget
    from app.ui.timeline import TimelinePage

    class _Win(QWidget):
        worker = None
        pages = {}

    win = _Win()
    page = TimelinePage(lib, win)
    page.resize(1400, 900)
    page.show()
    app.processEvents()
    page.refresh(force=True)
    app.processEvents()
    check(page.isVisible(), "时间线页面可见")
    check(not page._view_narrowed and len(page._visible_ids) == 6,
          f"无筛选: 口径=全库6张 (得{len(page._visible_ids)})")
    # 残留选区复现(2026-12-13主代理补): 未筛选先乱选3张(拒绝/未标/保留
    # 各1), 再切「选片:保留」→ 点全选应把残留选择替换成可见集, 非清空
    page._toggle_select()
    app.processEvents()
    page._selected = {c_low, e_free, a_top}
    for _pid in (c_low, e_free, a_top):
        _it = page._grid_items.get(_pid)
        if _it is not None:
            _it.set_selected(True)
    page._sync_sel_ui()
    page.pick_filter.setCurrentIndex(1)   # 选片: 保留 (可见=2张保留)
    app.processEvents()
    check(page._view_narrowed and page._visible_ids == keeps,
          f"选片:保留 → 可见集合=2张保留 (得{len(page._visible_ids)})")
    check(len(page._selected) == 3, "切筛选不清残留选择(复现前提)")
    page._select_all()
    app.processEvents()
    check(page._selected == keeps,
          f"全选把残留选择替换成可见的2张保留 (得{len(page._selected)}张)")
    check("全不选" in page.all_btn.text(), "按钮切换为全不选")
    page._select_all()   # 选中已覆盖全部可见片 → 翻成全不选
    app.processEvents()
    check(not page._selected and page.all_btn.text() == "全选",
          "选中已覆盖可见集 → 再点翻成全不选, 按钮回「全选」")
    page._select_all()   # 再点全选, 重新选上可见2张, 接着按X
    app.processEvents()
    check(page._selected == keeps and "全不选" in page.all_btn.text(),
          "再点全选重新选上可见的2张保留")
    page._mark_apply("reject")
    app.processEvents()
    got = picks()
    check(got[a_top][0] == "reject" and got[b_mid][0] == "reject",
          "按X后这2张保留片变拒绝")
    check(got[c_low][0] == "reject" and got[d_rej][0] == "reject"
          and got[e_free][0] == "" and got[f_free][0] == "",
          "其余4张不受影响(拒绝仍拒绝, 未标仍未标)")
    page.pick_filter.setCurrentIndex(0)   # 选片: 全部
    app.processEvents()
    check(not page._view_narrowed and len(page._visible_ids) == 6,
          "筛选切回全部 → 口径恢复全库")
    page._select_all()
    app.processEvents()
    sel_items = sum(1 for it in page._grid_items.values() if it.selected)
    check(len(page._selected) == 6 and sel_items == 6,
          f"无筛选全选=6张(旧行为): 集合{len(page._selected)}, "
          f"界面高亮{sel_items}")

    # ---------- [5] 界面入口批量打三态不清备注 ----------
    print("[5] 界面入口不清备注")
    lib.set_pick([e_free], "keep", "光最好")
    page._selected = {e_free}
    it = page._grid_items.get(e_free)
    if it is not None:
        it.set_selected(True)
    page._mark_apply("pending")
    app.processEvents()
    got = picks()[e_free]
    check(got == ("pending", "光最好"),
          f"多选打「待定」后备注仍在 (得{got})")

    # ---------- [6] 静态检查 ----------
    print("[6] 静态检查")
    import subprocess
    for script in ("tools/check_i18n_static.py", "tools/check_undef_names.py",
                   "tools/check_dead_code.py"):
        r = subprocess.run([sys.executable, "-X", "utf8", str(PROJ / script)],
                           capture_output=True, cwd=str(PROJ))
        out = ((r.stdout or b"").decode("utf-8", "replace")
               + (r.stderr or b"").decode("utf-8", "replace")).strip()
        print(out if out else f"({script}: 无输出)")
        check(r.returncode == 0, f"{script} 退出码={r.returncode}")

    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.conn.close()


if __name__ == "__main__":
    main()
