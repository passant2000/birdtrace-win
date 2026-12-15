# -*- coding: utf-8 -*-
"""时间线右键菜单与改鸟种验证(WP-TL TL4/TL2, 2026-12-13):
① 单张右键菜单: 菜单项齐全与顺序(打开/生成分享卡/标记▸/星级▸/设置鸟点/
   加入作品集/在资源管理器中显示/——/从鸟迹移除·红), 作用对象=该张;
   非多选模式下标记/星级直接改那一张且不弹撤销通知;
② 连拍封面: 组级菜单在最前, 分隔线后追加同一套单项菜单(作用于封面那张);
③ 多选模式: 右键选区内照片 → 标记/星级/鸟点/作品集/移除作用于整个选区,
   右键不在选区内的照片 → 只作用该张; TL2撤销弹窗与Ctrl+Z还原;
④ 批量改鸟种: 确认文案含「候选里本就包含目标鸟种」命中数, 调
   lib.set_species_batch 写人工确认。

自包含: 临时库与合成照片放 data/_tl_ctx_test/, 结束整个删除。
UI 照 verify_culling_fix.py 的现成写法构建时间线页面(真实窗口平台跑,
过程中会短暂弹出窗口; 菜单只构建+程序化触发, 不 exec 阻塞)。
用法: .venv/Scripts/python.exe -X utf8 tools/verify_timeline_ctxmenu.py
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_tl_ctx_test"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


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


def run(app, holder):
    import app.ui.timeline.select_bar as sb_mod
    import app.ui.species_pick as sp_mod
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtWidgets import QLabel, QMenu, QMessageBox, QWidget
    from app import i18n
    from app import theme
    import app.media as media
    from app.db import Library

    # ---- 桩: 弹窗/对话框一律程序化应答, 不阻塞 ----
    real_question = QMessageBox.question
    real_info = QMessageBox.information
    answers = {"question": QMessageBox.Yes}

    def fake_question(*a, **k):
        return answers["question"]

    def fake_info(*a, **k):
        return QMessageBox.Ok

    QMessageBox.question = staticmethod(fake_question)
    QMessageBox.information = staticmethod(fake_info)

    # TL2弹窗(依赖另一子代理的notify_popup; 未就绪时相关断言标注SKIP)
    have_popup = (PROJ / "app/ui/notify_popup.py").is_file()
    popup_calls = []
    if have_popup:
        import app.ui.notify_popup as np_mod

        class _StubPopup:
            @staticmethod
            def show(parent, text, action_text=None, action_fn=None, ms=6000):
                popup_calls.append((text, action_text, action_fn))

        np_mod.NotifyPopup = _StubPopup
    # TL3过片(依赖cull_dialog; 未就绪时相关断言标注SKIP)
    have_cull = (PROJ / "app/ui/cull_dialog.py").is_file()
    cull_calls = []
    if have_cull:
        import app.ui.cull_dialog as cd_mod

        class _StubCull:
            def __init__(self, lib, win, photo_ids, parent=None, handlers=None):
                cull_calls.append(list(photo_ids))

            def exec(self):
                return 1

        cd_mod.CullDialog = _StubCull

    class _Win(QWidget):
        worker = None
        pages = {}
        library_changed = Signal()
        switched = []

        def switch_to(self, key):
            self.switched.append(key)

        def start_recognition(self):
            pass

    win = _Win()

    class _TestMenu(QMenu):
        """exec不阻塞: 右键/组级菜单只构建+程序化触发, 不真弹。"""

        def exec(self, *a, **k):
            return None

    lib = Library(LIB_DIR)
    holder["lib"] = lib           # 连接留给main收尾(settle之后再关)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]
    kcode = lib.conn.execute(
        "SELECT code FROM species LIMIT 1").fetchone()["code"]
    other = lib.conn.execute(
        "SELECT code FROM species WHERE code<>? LIMIT 1", (kcode,)).fetchone()["code"]

    added = [0]

    def add(day, burst=False) -> int:
        """合成照片一张: EXIF日期2026-05-{day}; burst=True挂到连拍组。"""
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
        if burst:
            lib.conn.execute("UPDATE photos SET group_id=1 WHERE id=?", (pid,))
        return pid

    from app.ui.timeline import TimelinePage
    page = TimelinePage(lib, win)
    page.resize(1400, 900)
    page.show()
    app.processEvents()
    page.refresh(force=True)
    app.processEvents()

    def pick_of(pid):
        return (lib.conn.execute(
            "SELECT pick FROM photos WHERE id=?", (pid,)).fetchone()["pick"]
            or "")

    def rating_of(pid):
        return lib.conn.execute(
            "SELECT rating FROM photos WHERE id=?", (pid,)).fetchone()["rating"]

    def menu_texts(m):
        """QMenu顶层项文本(分隔线=None, QWidgetAction取内嵌QLabel)。"""
        out = []
        for a in m.actions():
            if a.isSeparator():
                out.append(None)
                continue
            w = a.defaultWidget() if hasattr(a, "defaultWidget") else None
            out.append(w.text() if isinstance(w, QLabel) else a.text())
        return out

    def find_action(m, text):
        for a in m.actions():
            if a.text() == text:
                return a
        return None

    # ---------- [1] 单张右键菜单: 项与顺序 ----------
    print("[1] 单张右键菜单")
    p1 = add(20)
    p2 = add(20)
    p3 = add(21)
    page.refresh(force=True)
    app.processEvents()
    m = _TestMenu(page)
    sb_mod.make_menu = lambda parent=None: m   # 单项菜单构建进同一个菜单
    page._show_context_menu(p1, page.mapToGlobal(page.rect().center()))
    texts = menu_texts(m)
    check(texts[:2] == ["打开", "生成分享卡…"],
          f"菜单以「打开」「生成分享卡…」开头 (得{texts[:2]})")
    check("设置鸟点…" in texts and "加入作品集…" in texts
          and "在资源管理器中显示" in texts,
          "设置鸟点/加入作品集/在资源管理器中显示都在")
    check(texts[-2] is None and texts[-1] == "从鸟迹移除…",
          "分隔线后是「从鸟迹移除…」收尾")
    red_w = m.actions()[-1].defaultWidget()
    check(isinstance(red_w, QLabel) and theme.RED in red_w.styleSheet(),
          "「从鸟迹移除…」为红色项")
    mark_m = find_action(m, "标记").menu()
    check([a.text() for a in mark_m.actions()] ==
          ["保留", "待定", "拒绝", "清除"],
          f"标记▸子菜单四项 (得{[a.text() for a in mark_m.actions()]})")
    rate_m = find_action(m, "星级").menu()
    check([a.text() for a in rate_m.actions()] ==
          ["★", "★★", "★★★", "★★★★", "★★★★★", "清星"],
          "星级▸子菜单=★1~★5+清星")
    # 作用对象=该张: 非多选打标记不弹撤销通知
    n_calls = len(popup_calls)
    find_action(mark_m, "拒绝").trigger()
    app.processEvents()
    check(pick_of(p1) == "reject" and pick_of(p2) == "",
          "非多选右键「拒绝」只改那一张")
    check(len(popup_calls) == n_calls,
          "非多选右键打标记不弹撤销通知(TL2只覆盖多选与过片)")
    find_action(rate_m, "★★★★").trigger()
    app.processEvents()
    check(rating_of(p1) == 4, "非多选右键打★4落库")

    # ---------- [2] 连拍封面: 组级菜单在前 + 单项菜单追加 ----------
    print("[2] 连拍封面")
    import app.ui.burst_actions as ba
    import app.theme.widgets as tw
    g1 = add(22, burst=True)
    g2 = add(22, burst=True)
    lib.conn.execute("UPDATE photos SET group_id=1 WHERE id IN (?,?)",
                     (g1, g2))
    lib.conn.commit()
    page.refresh(force=True)
    app.processEvents()

    real_make_menu = tw.make_menu
    gm_holder = []

    def _make_gm(parent=None):
        gm_holder.append(_TestMenu(parent))
        return gm_holder[-1]

    tw.make_menu = _make_gm
    try:
        shown = ba.make_group_menu(lib, win, g1, page,
                                   page.mapToGlobal(page.rect().center()),
                                   single_fill=page._fill_single_ctx_menu)
    finally:
        tw.make_menu = real_make_menu
    gm = gm_holder[-1] if gm_holder else None
    check(bool(shown) and gm is not None, "连拍封面弹出组级菜单")
    if gm is not None:
        gtexts = menu_texts(gm)
        check(gtexts[:2] == ["整组改鸟种…", "整组重新识别（多取景）…"],
              f"组级菜单在最前 (得{gtexts[:2]})")
        check(gtexts[-2] is None and gtexts[-1] == "从鸟迹移除…",
              "分隔线后追加单项菜单(移除收尾)")
        check("打开" in gtexts and "生成分享卡…" in gtexts,
              "单项菜单齐全")
        n_calls = len(popup_calls)
        # 单项菜单作用于封面那张: 经封面右键触发标记/星级(非多选→不弹通知)
        single_mark = find_action(gm, "标记").menu()
        find_action(single_mark, "待定").trigger()
        app.processEvents()
        check(pick_of(g1) == "pending" and pick_of(g2) == ""
              and pick_of(p1) == "reject",
              "封面单项「待定」只作用于封面那张")
        find_action(find_action(gm, "星级").menu(), "★★").trigger()
        app.processEvents()
        check(rating_of(g1) == 2 and rating_of(g2) == 0,
              "封面单项「★★」只作用于封面那张")
        check(len(popup_calls) == n_calls, "封面单项打标不弹撤销通知(非多选)")

    # ---------- [3] 多选模式: 选区作用对象 + TL2撤销/Ctrl+Z ----------
    print("[3] 多选右键与TL2撤销")
    page._toggle_select()
    page._selected = {p1, p2}
    page._sync_sel_ui()
    app.processEvents()
    m2 = _TestMenu(page)
    sb_mod.make_menu = lambda parent=None: m2
    page._show_context_menu(p1, page.mapToGlobal(page.rect().center()))
    mark_m2 = find_action(m2, "标记").menu()
    find_action(mark_m2, "保留").trigger()
    app.processEvents()
    check(pick_of(p1) == "keep" and pick_of(p2) == "keep",
          "多选右键「保留」作用于整个选区")
    if have_popup:
        check(len(popup_calls) >= 1 and "保留" in popup_calls[-1][0]
              and popup_calls[-1][1] == "撤销",
              f"TL2撤销通知弹出(按钮「撤销」) (得{popup_calls[-1][:2] if popup_calls else '无'})")
        undo_fn = popup_calls[-1][2]
        check(callable(undo_fn), "通知带撤销回调")
    else:
        print("  ⚠ app/ui/notify_popup.py 未就绪, TL2弹窗断言本轮跳过")
    find_action(find_action(m2, "星级").menu(), "★★★★★").trigger()
    app.processEvents()
    check(rating_of(p1) == 5 and rating_of(p2) == 5,
          "多选右键「★★★★★」作用于整个选区")
    # Ctrl+Z/撤销: 还原星级
    from app.ui.timeline.select_bar import SelectBarMixin
    page._undo_last_mark()
    app.processEvents()
    check(rating_of(p1) == 4 and rating_of(p2) == 0,
          f"撤销把星级还原(4/0, 得{rating_of(p1)}/{rating_of(p2)})")
    if have_popup:
        check(any(t == "已撤销" for t, _a, _f in popup_calls), "撤销后弹「已撤销」")
    # 多选模式右键不在选区内的照片 → 只作用该张
    m3 = _TestMenu(page)
    sb_mod.make_menu = lambda parent=None: m3
    page._show_context_menu(p3, page.mapToGlobal(page.rect().center()))
    find_action(find_action(m3, "标记").menu(), "拒绝").trigger()
    app.processEvents()
    check(pick_of(p3) == "reject" and pick_of(p1) == "keep",
          "右键不在选区内的照片只改那一张")
    # 移除(带确认): p3不在选区内 → 只移除那一张
    n_before = lib.photo_count()
    answers["question"] = QMessageBox.No
    m4 = _TestMenu(page)
    sb_mod.make_menu = lambda parent=None: m4
    page._show_context_menu(p3, page.mapToGlobal(page.rect().center()))
    m4.actions()[-1].trigger()
    app.processEvents()
    check(lib.photo_count() == n_before, "移除应答No → 不删")
    answers["question"] = QMessageBox.Yes
    page._show_context_menu(p3, page.mapToGlobal(page.rect().center()))
    m4.actions()[-1].trigger()
    app.processEvents()
    check(lib.photo_count() == n_before - 1, "移除应答Yes → 那一张被移除")
    page._toggle_select()
    app.processEvents()

    # ---------- [4] 批量改鸟种(TL4/TL6) ----------
    print("[4] 批量改鸟种")
    p4 = add(23)
    p5 = add(23)
    page.refresh(force=True)
    app.processEvents()
    page._toggle_select()
    page._selected = {p4, p5}
    page._sync_sel_ui()
    # 候选命中: p4的top5里塞进目标种 → 命中提示=1
    lib.conn.execute(
        "UPDATE records SET top5_json=? WHERE photo_id=? AND rank=1",
        ('[{"code": "%s"}]' % other, p4))
    lib.conn.commit()
    check(page._top5_hit([p4, p5], other) == 1,
          "候选命中数统计=1(照鸟种页_top5_hit写法)")

    class _StubPickDlg:
        def __init__(self, lib_, title, parent=None):
            pass

        def exec(self):
            return 1

        selected_code = other

    real_spd = sp_mod.SpeciesPickDialog
    sp_mod.SpeciesPickDialog = _StubPickDlg
    try:
        page._batch_change_species()
    finally:
        sp_mod.SpeciesPickDialog = real_spd
    app.processEvents()
    eff = [r["confirmed_code"] for r in lib.conn.execute(
        "SELECT confirmed_code FROM records WHERE photo_id IN (?,?) "
        "AND rank=1", (p4, p5))]
    check(eff == [other, other],
          f"set_species_batch写人工确认 (得{eff})")
    page._toggle_select()
    app.processEvents()

    # ---------- [5] 过片入口(TL3, 依赖cull_dialog) ----------
    print("[5] 过片入口")
    if have_cull:
        page.refresh(force=True)
        app.processEvents()
        vis = list(page._visible_order)
        page._open_cull_visible()
        check(cull_calls and cull_calls[-1] == vis,
              "头部「过片」=全部可见照片按显示顺序")
        page._selected = {vis[0], vis[-1]}
        page._sync_sel_ui()
        page._open_cull_sel()
        check(cull_calls[-1] == [vis[0], vis[-1]],
              "工具条「过片…」=选区按显示顺序")
    else:
        print("  ⚠ app/ui/cull_dialog.py 未就绪, 过片入口断言本轮跳过")

    # ---------- [6] 静态检查 ----------
    print("[6] 静态检查")
    QMessageBox.question = real_question
    QMessageBox.information = real_info
    import subprocess
    for script in ("tools/check_i18n_static.py", "tools/check_undef_names.py",
                   "tools/check_dead_code.py"):
        r = subprocess.run([sys.executable, "-X", "utf8", str(PROJ / script)],
                           capture_output=True, cwd=str(PROJ))
        out = ((r.stdout or b"").decode("utf-8", "replace")
               + (r.stderr or b"").decode("utf-8", "replace")).strip()
        print(out if out else f"({script}: 无输出)")
        check(r.returncode == 0, f"{script} 退出码={r.returncode}")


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
    LIB_DIR.mkdir(parents=True)
    holder = {}
    try:
        run(app, holder)
    finally:
        settle_before_exit()   # 先排空事件(防resize防抖在关库后再refresh)
        lib = holder.get("lib")
        if lib is not None:
            try:
                lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                lib.conn.close()
            except Exception:
                pass
        shutil.rmtree(LIB_DIR, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
