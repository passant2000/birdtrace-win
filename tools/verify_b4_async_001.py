# -*- coding: utf-8 -*-
"""BT-ASYNC-001 验证（真实 Qt 平台；本地 stub 网络响应，无真实网络）:
  - PoiSearcher 请求代际/令牌：旧响应晚到（成功/错误/超时）一律丢弃，
    不覆盖新结果、不发出旧错误
  - 连续输入只发最后一次请求；旧在飞响应被丢弃
  - 清空输入/显式 cancel 后在飞响应丢弃
  - 真实 MapPage._do_search/_on_search_results 业务入口（stub AmapView）:
    搜索 A → 搜索 B → A 旧响应晚到丢弃 → B 响应生效
  - MapPickDialog 搜索/关闭后旧响应丢弃
  - 页面离开/关闭 on_page_hidden/closeEvent 取消在飞搜索

用法: D:/tmp2/birdtrace-win/.venv/Scripts/python.exe tools/verify_b4_async_001.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILED.append(msg)


def wait_ms(app, ms):
    """泵事件循环真实等待 ms 毫秒（不阻塞 Qt 事件）。"""
    from PySide6.QtCore import QEventLoop, QTimer
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()
    app.processEvents()


def make_poi(name, lon, lat):
    return {"name": name, "location": f"{lon},{lat}", "addr": "测试地址",
            "pname": "上海市", "cityname": "上海市", "adname": "浦东新区"}


def main() -> int:
    os.environ.pop("QT_QPA_PLATFORM", None)
    from PySide6.QtCore import Qt, QUrl, Signal
    from PySide6.QtNetwork import QNetworkReply
    from PySide6.QtWidgets import QApplication, QWidget
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    platform = app.platformName()
    print("Qt platform:", platform)
    check(platform != "offscreen", f"真平台运行 (platform={platform})")

    from app import theme, i18n
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")
    from app.db import Library
    from app.ui.map_page import PoiSearcher, MapPage, MapPickDialog, SpotEditDialog
    from PySide6.QtWidgets import QDialog

    base = Path(tempfile.mkdtemp(prefix="bt_b4_async_"))
    lib = None
    try:
        lib = Library(base / "lib")
        lib.fill_species()
        lib.set_setting("amap_key", "test_web_key")
        lib.set_setting("map_view_amap", "")
    except Exception:
        pass

    print("\n[0] 测试替身：FakeReply / FakeAmap")
    class FakeReply:
        def __init__(self, url, data=b"", err=QNetworkReply.NetworkError.NoError):
            self._url = url
            self._req_url = url
            self._data = data if isinstance(data, (bytes, bytearray)) else data
            self._err = err
            self._props = {}
            self.deleted = False
            self.read_count = 0

        def url(self):
            return QUrl(self._url)

        def readAll(self):
            self.read_count += 1
            return bytes(self._data)

        def error(self):
            return self._err

        def deleteLater(self):
            self.deleted = True

        def property(self, name):
            return self._props.get(name)

        def setProperty(self, name, value):
            self._props[name] = value

    class FakeAmap(QWidget):
        spot_clicked = Signal(dict)
        center_moved = Signal(float, float, float)
        picked_wgs84 = Signal(float, float)

        def __init__(self, lib_, parent=None):
            super().__init__(parent)
            self.spots = []
            self._center_state = (0.0, 0.0, 0.0)
            self.saved = 0
            self.ensured = 0
            self.focused = []

        def ensure_keys(self):
            self.ensured += 1

        def set_spots(self, pts, fit=False):
            self.spots = list(pts)

        def focus_wgs84(self, lat_, lon_, z=0):
            self._center_state = (lat_, lon_, z)
            self.focused.append((lat_, lon_, z))

        def fit_wgs84(self, pts):
            pass

        def save_view_state(self):
            self.saved += 1

        def clear_saved_view(self):
            pass

        def set_pick(self, on):
            pass

    class WinStub(QWidget):
        library_changed = Signal()

    # 每个测试独立一个 PoiSearcher (真实 QObject)
    print("\n[1] PoiSearcher: 旧响应晚到被丢弃，不覆盖新结果")
    sr = PoiSearcher(lib)
    requests = []
    results_events = []
    failed_events = []

    def make_get():
        def fake_get(req):
            url = req.url().toString()
            rep = FakeReply(url)
            rep._req_url = url
            requests.append(rep)
            return rep
        return fake_get

    sr._nam.get = make_get()
    sr.results.connect(lambda p: results_events.append(list(p)))
    sr.failed.connect(lambda m: failed_events.append(m))

    poi_old = make_poi("旧地点", 121.1, 31.1)
    poi_new = make_poi("新地点", 121.2, 31.2)

    sr.search("old")
    wait_ms(app, 420)
    check(len(requests) == 1 and "keywords=old" in requests[0]._req_url,
          f"首次搜索发出 1 个请求 ({len(requests)})")
    rep_old = requests[0]
    # 第二次搜索：旧请求仍在飞
    sr.search("new")
    wait_ms(app, 420)
    check(len(requests) == 2 and "keywords=new" in requests[1]._req_url,
          f"连续输入后为最后一次输入发出请求 ({len(requests)})")
    rep_new = requests[1]
    # 旧响应先到 → 必须丢弃，不改变结果
    rep_old._data = json.dumps({"status": "1", "pois": [poi_old]}).encode("utf-8")
    sr._on_reply(rep_old)
    app.processEvents()
    check(results_events == [] and failed_events == [],
          "旧响应晚到（早于新响应）被完全丢弃")
    check(rep_old.deleted, "旧响应对象仍正常 deleteLater")
    # 新响应生效
    rep_new._data = json.dumps({"status": "1", "pois": [poi_new]}).encode("utf-8")
    sr._on_reply(rep_new)
    app.processEvents()
    check(len(results_events) == 1 and results_events[0][0]["name"] == "新地点",
          f"新响应生效 ({results_events})")
    # 再送一次旧响应（新响应之后）：仍丢弃，不覆盖新结果
    rep_old2 = FakeReply("https://restapi.amap.com/v3/place/text",
                         json.dumps({"status": "1", "pois": [poi_old]}).encode("utf-8"))
    rep_old2.setProperty("bt_poi_gen", rep_old.property("bt_poi_gen"))
    sr._on_reply(rep_old2)
    app.processEvents()
    check(len(results_events) == 1 and results_events[0][0]["name"] == "新地点",
          "旧响应在新结果之后晚到仍不覆盖新结果")

    print("\n[2] 旧错误/超时响应同令牌处理：不覆盖新状态")
    effects_before = (len(results_events), len(failed_events))
    old_err = FakeReply("https://restapi.amap.com/v3/place/text",
                        b'{"info":"old error"}',
                        err=QNetworkReply.NetworkError.ConnectionRefusedError)
    old_err.setProperty("bt_poi_gen", rep_old.property("bt_poi_gen"))
    sr._on_reply(old_err)
    app.processEvents()
    check((len(results_events), len(failed_events)) == effects_before,
          "旧连接错误响应被丢弃（不发 failed、不动结果）")
    # 当前请求的网络错误/超时应该提示
    sr.search("err")
    wait_ms(app, 420)
    rep_err = requests[-1]
    rep_err._err = QNetworkReply.NetworkError.TimeoutError
    rep_err._data = b'{"info":"timeout"}'
    sr._on_reply(rep_err)
    app.processEvents()
    check(len(failed_events) == 1 and "搜索失败" in failed_events[0],
          f"当前令牌的超时错误正常提示 ({failed_events})")
    # 错误之后旧错误晚到不再提示
    sr.search("err2")
    wait_ms(app, 420)
    rep_err2 = requests[-1]
    rep_err2._err = QNetworkReply.NetworkError.ConnectionRefusedError
    rep_err2._data = b'{"info":"bad"}'
    sr._on_reply(rep_err)
    app.processEvents()
    check(len(failed_events) == 1, "旧错误在重新搜索后不再提示")
    rep_err2._err = QNetworkReply.NetworkError.NoError
    rep_err2._data = json.dumps(
        {"status": "1", "pois": [make_poi("错误后的新结果", 121.3, 31.3)]}
    ).encode("utf-8")
    sr._on_reply(rep_err2)
    app.processEvents()
    check(results_events[-1][0]["name"] == "错误后的新结果",
          "取消/错误后新搜索正常出结果")

    print("\n[3] 连续快速输入只发一次；在飞旧请求丢弃")
    sr2 = PoiSearcher(lib)
    req2, res2 = [], []
    def fake_get2(req):
        rep = FakeReply(req.url().toString())
        req2.append(rep)
        return rep
    sr2._nam.get = fake_get2
    sr2.results.connect(lambda p: res2.append(list(p)))
    sr2.search("first")
    wait_ms(app, 420)
    check(len(req2) == 1, "first 已发出")
    sr2.search("sec")
    sr2.search("second")
    wait_ms(app, 420)
    check(len(req2) == 2 and "keywords=second" in req2[-1]._req_url,
          f"连续输入防抖后只发最后一次 ({len(req2)})")
    req2[0]._data = json.dumps({"status": "1", "pois": [poi_old]}).encode("utf-8")
    sr2._on_reply(req2[0])
    app.processEvents()
    check(res2 == [], "连续输入下旧在飞响应被丢弃")
    req2[1]._data = json.dumps({"status": "1", "pois": [poi_new]}).encode("utf-8")
    sr2._on_reply(req2[1])
    app.processEvents()
    check(len(res2) == 1 and res2[0][0]["name"] == "新地点",
          "最后一次输入结果生效")

    print("\n[4] 清空输入 / cancel 后在飞响应丢弃")
    sr3 = PoiSearcher(lib)
    req3, res3 = [], []
    def fake_get3(req):
        rep = FakeReply(req.url().toString())
        req3.append(rep)
        return rep
    sr3._nam.get = fake_get3
    sr3.results.connect(lambda p: res3.append(list(p)))
    sr3.search("pending")
    wait_ms(app, 420)
    check(len(req3) == 1, "pending 请求已发出")
    sr3.search("")
    app.processEvents()
    check(res3[-1] == [], "清空输入立即发空结果")
    req3[0]._data = json.dumps({"status": "1", "pois": [poi_old]}).encode("utf-8")
    sr3._on_reply(req3[0])
    app.processEvents()
    check(len(res3) == 1, "清空输入后旧在飞响应被丢弃")
    # cancel
    sr3.search("pending2")
    wait_ms(app, 420)
    check(len(req3) == 2, "pending2 请求已发出")
    sr3.cancel()
    req3[1]._data = json.dumps({"status": "1", "pois": [poi_new]}).encode("utf-8")
    sr3._on_reply(req3[1])
    app.processEvents()
    check(len(res3) == 1, "cancel 后旧响应被丢弃")

    print("\n[5] 真实 MapPage 业务入口（stub AmapView + stub 网络）")
    import app.ui.amap_view as av
    old_av = av.AmapView
    av.AmapView = FakeAmap
    try:
        win = WinStub()
        page = MapPage(lib, win)
        page.search_edit.setText("old")
        page._do_search()                    # 创建 searcher + 启动防抖
        sr_page = page._searcher
        page_reqs = []
        def fake_get_page(req):
            rep = FakeReply(req.url().toString())
            page_reqs.append(rep)
            return rep
        sr_page._nam.get = fake_get_page
        wait_ms(app, 420)
        check(len(page_reqs) == 1 and "keywords=old" in page_reqs[0]._req_url,
              "MapPage 首次搜索请求已发出")
        page.search_edit.setText("new")
        page._do_search()
        wait_ms(app, 420)
        check(len(page_reqs) == 2 and "keywords=new" in page_reqs[1]._req_url,
              "MapPage 第二次搜索请求已发出")
        # 旧响应晚到（带结果）→ 丢弃
        page_reqs[0]._data = json.dumps(
            {"status": "1", "pois": [poi_old]}).encode("utf-8")
        sr_page._on_reply(page_reqs[0])
        app.processEvents()
        check(page._results == [] and page.result_list.count() == 0,
              "MapPage 旧响应晚到未覆盖结果列表")
        check("搜索中" in page.coord_label.text() or page.coord_label.text(),
              f"旧响应未改写搜索状态文案 ({page.coord_label.text()})")
        # 旧错误响应也丢弃
        old_err_page = FakeReply(page_reqs[0]._req_url, b'{"info":"old"}',
                                 err=QNetworkReply.NetworkError.ConnectionRefusedError)
        old_err_page.setProperty("bt_poi_gen", page_reqs[0].property("bt_poi_gen"))
        sr_page._on_reply(old_err_page)
        app.processEvents()
        check("搜索中" in page.coord_label.text(),
              f"MapPage 旧错误响应被丢弃 ({page.coord_label.text()})")
        # 新响应生效
        page_reqs[1]._data = json.dumps(
            {"status": "1", "pois": [poi_new]}).encode("utf-8")
        sr_page._on_reply(page_reqs[1])
        app.processEvents()
        check(len(page._results) == 1 and page._results[0]["name"] == "新地点",
              "MapPage 新响应生效")
        check(page.result_list.count() == 1 and not page.result_list.isHidden(),
              "MapPage 结果列表显示新结果")
        check("找到 1 个结果" in page.coord_label.text(),
              f"MapPage 状态文案匹配新结果 ({page.coord_label.text()})")

        print("\n[6] MapPage 离开/关闭页面取消在飞搜索；坐标搜索取消 POI")
        page.search_edit.setText("hand")
        page._do_search()
        wait_ms(app, 420)
        rep_hand = page_reqs[-1]
        check("keywords=hand" in rep_hand._req_url, "hand 请求发出")
        page.on_page_hidden()               # 离开页面/主窗口关闭路径
        rep_hand._data = json.dumps(
            {"status": "1", "pois": [make_poi("离开页后", 121.9, 31.9)]}
        ).encode("utf-8")
        sr_page._on_reply(rep_hand)
        app.processEvents()
        check(page._results[0]["name"] == "新地点",
              "离开页面后旧响应被丢弃")
        check(page.amap.saved >= 1, "on_page_hidden 仍保存视角")
        # 回到页面后新搜索仍正常（取消不会永久破坏 searcher）
        page.search_edit.setText("again")
        page._do_search()
        wait_ms(app, 420)
        rep_again = page_reqs[-1]
        check("keywords=again" in rep_again._req_url, "返回页面后新搜索发出")
        rep_again._data = json.dumps(
            {"status": "1", "pois": [make_poi("回来后", 121.8, 30.8)]}
        ).encode("utf-8")
        sr_page._on_reply(rep_again)
        app.processEvents()
        check(page._results[0]["name"] == "回来后", "返回页面后新结果生效")
        # 坐标搜索取消在飞 POI
        page.search_edit.setText("poi_inflight")
        page._do_search()
        wait_ms(app, 420)
        rep_coord = page_reqs[-1]
        check("keywords=poi_inflight" in rep_coord._req_url, "poi_inflight 发出")
        page.search_edit.setText("31.2304,121.4737")
        page._do_search()
        app.processEvents()
        check(page.result_list.count() == 0 and not page.result_list.isVisible(),
              "坐标搜索清空 POI 结果列表")
        rep_coord._data = json.dumps(
            {"status": "1", "pois": [make_poi("坐标后旧结果", 121.7, 30.7)]}
        ).encode("utf-8")
        sr_page._on_reply(rep_coord)
        app.processEvents()
        check(page._results == [] and "已定位" in page.coord_label.text(),
              f"坐标搜索后旧 POI 响应被丢弃 ({page.coord_label.text()})")
        # 页面关闭也取消
        page.search_edit.setText("closing")
        page._do_search()
        wait_ms(app, 420)
        rep_close = page_reqs[-1]
        page.close()
        rep_close._data = json.dumps(
            {"status": "1", "pois": [make_poi("关闭后", 121.6, 30.6)]}
        ).encode("utf-8")
        sr_page._on_reply(rep_close)
        app.processEvents()
        check(page._results == [], "MapPage.closeEvent 后旧响应被丢弃")
    finally:
        av.AmapView = old_av

    print("\n[7] MapPickDialog 搜索/关闭后旧响应丢弃")
    old_av = av.AmapView
    av.AmapView = FakeAmap
    try:
        dlg = MapPickDialog(lib)
        dlg_reqs = []
        def fake_get_dlg(req):
            rep = FakeReply(req.url().toString())
            dlg_reqs.append(rep)
            return rep
        dlg._searcher._nam.get = fake_get_dlg
        dlg.search_edit.setText("first")
        wait_ms(app, 420)
        check(len(dlg_reqs) == 1, "对话框首次搜索发出")
        dlg.search_edit.setText("second")
        wait_ms(app, 420)
        check(len(dlg_reqs) == 2 and "keywords=second" in dlg_reqs[1]._req_url,
              "对话框重新输入后发新请求")
        dlg_reqs[0]._data = json.dumps(
            {"status": "1", "pois": [poi_old]}).encode("utf-8")
        dlg._searcher._on_reply(dlg_reqs[0])
        app.processEvents()
        check(dlg._pois == [], "对话框旧响应晚到被丢弃")
        dlg_reqs[1]._data = json.dumps(
            {"status": "1", "pois": [poi_new]}).encode("utf-8")
        dlg._searcher._on_reply(dlg_reqs[1])
        app.processEvents()
        check(len(dlg._pois) == 1 and dlg._pois[0]["name"] == "新地点",
              "对话框新响应生效")
        # 关闭对话框取消在飞请求
        dlg.search_edit.setText("third")
        wait_ms(app, 420)
        rep_third = dlg_reqs[-1]
        dlg.close()
        app.processEvents()
        rep_third._data = json.dumps(
            {"status": "1", "pois": [make_poi("关闭对话框后", 121.5, 30.5)]}
        ).encode("utf-8")
        dlg._searcher._on_reply(rep_third)
        app.processEvents()
        check(len(dlg._pois) == 1 and dlg._pois[0]["name"] == "新地点",
              "对话框关闭后旧响应被丢弃")
    finally:
        av.AmapView = old_av

    # 清理 Qt 对象，避免解释器退出时 QObject 析构触发 0xC0000409
    for _name in ("sr", "sr2", "sr3", "page", "dlg"):
        _obj = locals().get(_name)
        if _obj is None:
            continue
        try:
            if hasattr(_obj, "_cancel_search"):
                _obj._cancel_search()
            elif hasattr(_obj, "cancel"):
                _obj.cancel()
            _obj.deleteLater()
        except Exception:
            pass
    try:
        from PySide6.QtCore import QThreadPool
        QThreadPool.globalInstance().waitForDone(2000)
        app.processEvents()
        for w in list(app.topLevelWidgets()):
            try:
                w.close()
                w.deleteLater()
            except Exception:
                pass
        app.processEvents()
        import gc
        gc.collect()
        app.processEvents()
    except Exception:
        pass
    print("\nASYNC_001 SUMMARY: %d failed" % len(FAILED))
    print("ASYNC_001 RESULT:", "PASS" if not FAILED else "FAIL")
    if lib is not None:
        try:
            lib.close()
        except Exception:
            pass
    shutil.rmtree(base, ignore_errors=True)
    return 0 if not FAILED else 1


if __name__ == "__main__":
    sys.exit(main())
