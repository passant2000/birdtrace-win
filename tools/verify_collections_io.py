# -*- coding: utf-8 -*-
"""作品集清单导出/导入验证(收口与长远 WP-G2, 2026-12-13):
① collections_export_json 结构(format/version/exported_at/成员=库内顺序
   的 file_hash)与单集导出;
② 导出→清空→导入往返一致(名字/成员/顺序);
③ 导入容错: 非 dict、format 不对、version 不对、结构不对 → ValueError
   报「不是鸟迹的作品集清单文件」且不崩; 空清单合法返回三个 0;
④ 缺照片 missing 计数、同指纹多条取 id 最小、同名冲突命名
   「名 (导入)」「名 (导入 2)」、中途出错整体回滚不留半截;
⑤ 导出文件 UTF-8 无转义(json.loads 能读回, 中文原样);
⑥ 页面三个入口存在并接到正确的方法(桩掉 QFileDialog/QMessageBox 真跑
   导出与导入, 断言 prefs 记目录与结果文案)。

自包含: 临时库与合成照片放 data/_collections_io_test/, 结束整个删除。
真实窗口平台跑(不设 QT_QPA_PLATFORM), 不跑模型。
用法: python tools/verify_collections_io.py
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

LIB_DIR = PROJ / "data" / "_collections_io_test"
FAILED = {"v": False}


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts,
                              True)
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
        for d in (LIB_DIR,):
            shutil.rmtree(d, ignore_errors=True)
    print()
    if FAILED["v"]:
        print("FAILED")
        sys.exit(1)
    print("ALL PASS")


def settle_before_exit():
    """收尾(照 verify_culling_fix): 防退出阶段偶发崩溃——等线程池排空→
    关顶层窗口→processEvents。"""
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
    """i不同的合成图(像素不同→hash不同), 与 verify_culling_fix 同款。"""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (70 + (i * 40) % 160, 110, 150))
    d = ImageDraw.Draw(im)
    d.ellipse([30 + (i * 25) % 90, 40, 180 + (i * 25) % 90, 200],
              fill=(230, 200, 120))
    im.save(path, "JPEG")


class _Win:
    """CollectionsPage 构造期不调 win 的方法; 本脚本也不触发要跳页的动作。"""
    switch_to = staticmethod(lambda *a, **k: None)
    pages = {}


def run(app):
    import json
    import app.media as media
    import app.ui.collections_page as cp
    from app.core import prefs
    from app.db import Library

    lib = Library(LIB_DIR)
    lib.fill_species()
    lib.conn.execute("INSERT INTO batches(region_id) VALUES('GLOBAL')")
    bid = lib.conn.execute("SELECT id FROM batches").fetchone()["id"]

    added = [0]

    def add() -> int:
        """合成照片一张入库, 返回 photo id。"""
        i = added[0]
        added[0] += 1
        p = LIB_DIR / f"p{i}.jpg"
        make_img(p, i)
        return lib.add_photo(str(p), media.file_hash(p), p.stat().st_size,
                             p.stat().st_mtime, 320, 240, bid)

    def hash_of(pid: int) -> str:
        return lib.conn.execute(
            "SELECT file_hash FROM photos WHERE id=?",
            (pid,)).fetchone()["file_hash"]

    def members(cid: int) -> list[int]:
        return lib.collection_photos_of(cid)

    def names() -> list[str]:
        return sorted(c["name"] for c in lib.collections_list())

    # 测试数据: 6张合成照 + 两个作品集(成员按显式顺序入集, c2 与 c1 共享 p1)
    pids = [add() for _ in range(6)]
    c1 = lib.collection_create("云南之行")
    lib.collection_set_photos(c1, pids[:3])
    c2 = lib.collection_create("猛禽专题")
    lib.collection_set_photos(c2, [pids[3], pids[1]])

    # ---------- [1] 导出: 结构与顺序 ----------
    print("[1] collections_export_json 结构/顺序/单集")
    data = lib.collections_export_json()
    check(data["format"] == "birdtrace-collections"
          and data["version"] == 1, "format/version 正确")
    check(bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}",
                            data.get("exported_at") or "")),
          f"exported_at=本地时间ISO ({data.get('exported_at')})")
    got = {c["name"]: c["members"] for c in data["collections"]}
    check(got.get("云南之行") == [hash_of(p) for p in pids[:3]],
          "集成员=库内顺序的 file_hash")
    check(got.get("猛禽专题") == [hash_of(pids[3]), hash_of(pids[1])],
          "第二个集成员顺序也保持库内顺序")
    check(len(data["collections"]) == 2, "导出全部=两个集")
    one = lib.collections_export_json([c2])
    check(len(one["collections"]) == 1
          and one["collections"][0]["name"] == "猛禽专题",
          "按 id 只导出指定的那一集")

    # ---------- [2] 往返: 导出→清空→导入一致 ----------
    print("[2] 导出→清空→导入往返一致")
    blob = json.dumps(data, ensure_ascii=False, indent=2)   # 与页面同参
    f = LIB_DIR / "清单.json"
    f.write_text(blob, encoding="utf-8")
    raw = f.read_text(encoding="utf-8")
    check("云南之行" in raw and "\\u" not in raw,
          "JSON 文件中文原样(ensure_ascii=False, 无 \\u 转义)")
    back = json.loads(raw)
    check(back == data, "文件能被 json.loads 读回且与导出 dict 相等")
    for c in lib.collections_list():
        lib.collection_delete(c["id"])
    check(lib.collections_list() == [], "已清空全部作品集")
    res = lib.collections_import_json(back)
    check(res == {"collections": 2, "linked": 5, "missing": 0},
          f"往返导入返回三个数 (got {res})")
    check(names() == ["云南之行", "猛禽专题"], f"集名还原 ({names()})")
    r1 = lib.conn.execute(
        "SELECT id FROM collections WHERE name='云南之行'").fetchone()["id"]
    r2 = lib.conn.execute(
        "SELECT id FROM collections WHERE name='猛禽专题'").fetchone()["id"]
    check(members(r1) == pids[:3], "成员按导入顺序还原(=原库内顺序)")
    check(members(r2) == [pids[3], pids[1]], "共享照片的集成员也还原")
    n_ph = lib.conn.execute("SELECT COUNT(*) c FROM photos").fetchone()["c"]
    check(n_ph == 6, "导入只建集与成员关系, 不动照片")

    # ---------- [3] 导入容错/计数/冲突/回滚 ----------
    print("[3] 导入容错/missing/同指纹/同名冲突/回滚")
    ERR = "不是鸟迹的作品集清单文件"

    def bad(obj) -> bool:
        try:
            lib.collections_import_json(obj)
            return False
        except ValueError as e:
            return ERR in str(e)

    check(bad("不是json{{{"), "非 dict→ValueError 带那句话")
    check(bad({"format": "birdtrace-x", "version": 1, "collections": []}),
          "format 不对→ValueError 带那句话")
    check(bad({"format": "birdtrace-collections", "version": 2,
               "collections": []}), "version 不对→ValueError 带那句话")
    check(bad({"format": "birdtrace-collections", "version": 1,
               "collections": "x"}), "collections 非数组→ValueError")
    check(bad({"format": "birdtrace-collections", "version": 1,
               "collections": [{"members": []}]}), "缺 name→ValueError")
    check(bad({"format": "birdtrace-collections", "version": 1,
               "collections": [{"name": "x", "members": [1]}]}),
          "members 含非串→ValueError")

    res0 = lib.collections_import_json(
        {"format": "birdtrace-collections", "version": 1,
         "exported_at": "2026-12-13T00:00:00", "collections": []})
    check(res0 == {"collections": 0, "linked": 0, "missing": 0},
          f"空清单合法返回三个0 (got {res0})")

    # 缺照片: 不在本库的指纹计入 missing, 不建成员
    res_m = lib.collections_import_json(
        {"format": "birdtrace-collections", "version": 1,
         "collections": [{"name": "缺照集",
                          "members": [hash_of(pids[0]), "deadbeef",
                                      "cafebabe"]}]})
    mx = lib.conn.execute(
        "SELECT id FROM collections WHERE name='缺照集'").fetchone()["id"]
    check(res_m == {"collections": 1, "linked": 1, "missing": 2}
          and members(mx) == [pids[0]],
          f"missing=不在本库的成员数 (got {res_m})")

    # 同指纹多条照片行 → 取 id 最小
    pdup = LIB_DIR / "pdup.jpg"
    make_img(pdup, 99)
    shutil.copy(pdup, LIB_DIR / "pdup2.jpg")   # 同字节→同指纹
    h_dup = media.file_hash(pdup)
    lo = lib.add_photo(str(pdup), h_dup, pdup.stat().st_size,
                       pdup.stat().st_mtime, 320, 240, bid)
    hi = lib.add_photo(str(LIB_DIR / "pdup2.jpg"), h_dup,
                       pdup.stat().st_size, pdup.stat().st_mtime,
                       320, 240, bid)
    lo, hi = min(lo, hi), max(lo, hi)
    res_d = lib.collections_import_json(
        {"format": "birdtrace-collections", "version": 1,
         "collections": [{"name": "同指纹集", "members": [h_dup]}]})
    dx = lib.conn.execute(
        "SELECT id FROM collections WHERE name='同指纹集'").fetchone()["id"]
    check(res_d["linked"] == 1 and members(dx) == [lo],
          f"同指纹多条取 id 最小 (got {members(dx)}, want [{lo}])")
    lib.collection_delete(dx)
    lib.collection_delete(mx)

    # 同名冲突: 已存在 → 「名 (导入)」→「名 (导入 2)」
    lib.collections_import_json(
        {"format": "birdtrace-collections", "version": 1,
         "collections": [{"name": "云南之行",
                          "members": [hash_of(pids[4])]}]})
    check("云南之行 (导入)" in names(), f"第一次冲突→(导入) ({names()})")
    lib.collections_import_json(
        {"format": "birdtrace-collections", "version": 1,
         "collections": [{"name": "云南之行",
                          "members": [hash_of(pids[5])]}]})
    check("云南之行 (导入 2)" in names(), f"第二次冲突→(导入 2) ({names()})")
    check(names().count("云南之行") == 1, "原集不受影响, 不改名")
    for nm in ("云南之行 (导入)", "云南之行 (导入 2)"):
        row = lib.conn.execute(
            "SELECT id FROM collections WHERE name=?", (nm,)).fetchone()
        if row:
            lib.collection_delete(row["id"])

    # 中途出错整体回滚: 第二个集创建时炸 → 不留半截
    before_names = names()
    before_mem = lib.conn.execute(
        "SELECT COUNT(*) c FROM collection_photos").fetchone()["c"]
    orig_create = lib._collection_create_import
    calls = {"n": 0}

    def boom(name: str) -> int:
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("模拟中途失败")
        return orig_create(name)

    lib._collection_create_import = boom
    try:
        lib.collections_import_json(
            {"format": "birdtrace-collections", "version": 1,
             "collections": [{"name": "甲集",
                              "members": [hash_of(pids[0])]},
                             {"name": "乙集",
                              "members": [hash_of(pids[1])]}]})
        check(False, "中途出错应把异常抛出")
    except RuntimeError:
        check(True, "中途出错把异常抛出")
    finally:
        lib._collection_create_import = orig_create
    check(names() == before_names
          and lib.conn.execute(
              "SELECT COUNT(*) c FROM collection_photos").fetchone()["c"]
          == before_mem, "回滚后不留半截作品集与成员关系")

    # ---------- [4] 页面入口: 存在且接到正确的方法 ----------
    print("[4] 页面三个入口与对话框接线(桩 QFileDialog/QMessageBox)")
    page = cp.CollectionsPage(lib, _Win())
    page.resize(1000, 700)
    page.show()
    app.processEvents()
    texts = [a.text() for a in page.export_btn.menu().actions()]
    check("导出作品集清单…" in texts and "导出全部作品集…" in texts,
          f"导出菜单含两个清单项 ({texts})")
    check(page.import_btn.text() == "导入作品集…"
          and page.import_btn.isVisible(), "「导入作品集…」按钮在 list 模式")
    page._open_detail(r1)
    app.processEvents()
    check(not page.import_btn.isVisible(), "detail 模式隐藏导入按钮")

    class _FakeDlg:
        save = ""
        open = ""

        @staticmethod
        def getSaveFileName(*a, **k):
            return _FakeDlg.save, "JSON (*.json)"

        @staticmethod
        def getOpenFileName(*a, **k):
            return _FakeDlg.open, "JSON (*.json)"

    class _FakeBox:
        info: list[str] = []
        warn: list[str] = []

        @staticmethod
        def information(_parent, _title, text):
            _FakeBox.info.append(text)

        @staticmethod
        def warning(_parent, _title, text):
            _FakeBox.warn.append(text)

    real_dlg, real_box = cp.QFileDialog, cp.QMessageBox
    outdir = LIB_DIR / "io_out"
    outdir.mkdir()
    n_before = len(lib.collections_list())
    try:
        cp.QFileDialog = _FakeDlg
        cp.QMessageBox = _FakeBox
        # 本集导出(触发菜单项, 证明接线)
        _FakeDlg.save = str(outdir / "导出.json")
        for a in page.export_btn.menu().actions():
            if a.text() == "导出作品集清单…":
                a.trigger()
        f2 = outdir / "导出.json"
        if f2.exists():
            fd = json.loads(f2.read_text(encoding="utf-8"))
            want = lib.collections_export_json([r1])
            check(fd["format"] == want["format"]
                  and fd["collections"] == want["collections"],
                  "触发菜单项「导出作品集清单…」真的写出本集清单")
        else:
            check(False, "触发菜单项「导出作品集清单…」未写出文件")
        check(prefs.last_dir(lib, "collections_io", Path("Z:/不存在"))
              == outdir, "选完目录已记进 prefs(collections_io)")
        # 全部导出(触发菜单项)
        _FakeDlg.save = str(outdir / "全部.json")
        for a in page.export_btn.menu().actions():
            if a.text() == "导出全部作品集…":
                a.trigger()
        f3 = outdir / "全部.json"
        if f3.exists():
            fa = json.loads(f3.read_text(encoding="utf-8"))
            want_all = lib.collections_export_json()
            check(fa["collections"] == want_all["collections"],
                  "「导出全部作品集…」写出全集清单")
        else:
            check(False, "触发菜单项「导出全部作品集…」未写出文件")
        # 导入: 坏文件 → warning 报那句话且不崩
        badf = outdir / "坏.json"
        badf.write_text("{{{{", encoding="utf-8")
        _FakeDlg.open = str(badf)
        page.import_btn.click()
        app.processEvents()
        check(len(_FakeBox.warn) == 1 and ERR in _FakeBox.warn[0],
              f"坏文件导入弹 warning 报那句话 ({_FakeBox.warn})")
        check(len(lib.collections_list()) == n_before, "坏文件不建任何集")
        # 导入: 好文件(全集清单, 同名→(导入)) → information 报三个数
        _FakeDlg.open = str(f3)
        page.import_btn.click()
        app.processEvents()
        check(len(_FakeBox.info) == 1
              and _FakeBox.info[0] == "导入 2 个作品集，关联 5 张，"
                                      "0 张照片不在本库",
              f"导入完成弹 information 报三个数 ({_FakeBox.info})")
    finally:
        cp.QFileDialog = real_dlg
        cp.QMessageBox = real_box

    lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    lib.conn.close()


if __name__ == "__main__":
    main()
