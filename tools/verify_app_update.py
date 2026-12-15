# -*- coding: utf-8 -*-
"""软件版本更新检查全链路验证(app/core/app_update.py + 关于页接入):

[0] 常量: RELEASES_API / RELEASES_PAGE / USER_AGENT 与仓库/版本一致;
    AppUpdateError 是 RuntimeError 且带 kind/message。
[1] parse_version / is_prerelease_version / is_newer: 全序链
    0.8.6 < 1.0.0-test9 < 1.0.0-test10 < 1.0.0-test12 < 1.0.0-rc1 <
    1.0.0 < 1.0.1-test1 < 1.0.1; v前导/首尾空白/test.9·test-9 连写;
    data-latest / data-2026-12-20 / 1.0 / 1.0.0.0 等一律 None。
[2] select_latest_release(纯函数): 跳过 draft / data-latest / 非dict;
    预发布当前版(1.0.0-test10)看到 test12 与 1.0.0; 正式版当前(1.0.0)
    忽略 1.0.1-test1 只认 1.0.1; 显式 include_prerelease 两档;
    空候选 → 空结果(html_url 回退 RELEASES_PAGE); .zip 资产三件套。
[3] check_app_update 对本地 http.server: 200 正常列表(请求头 UA/Accept
    核对 + opener 注入路径) / 404 空结果 / 403·429 rate_limit /
    500 http / 坏JSON与非列表 corrupt / 拒连 offline。
[4] 真实 Qt 关于页(ZH/EN): btn_check_update 存在、update_status 初始
    隐藏; EN 模式全树零中文; _UpdateResultDialog 两种语言 ×(正式/预发布)
    mock 渲染干净(截图存 data/ui_shots/); worker 全链路(成功三态/失败/
    页面中途销毁收尾)用桩函数, 不走真网。
用法: .venv/Scripts/python.exe tools/verify_app_update.py
"""
from __future__ import annotations

import json
import os
import re
import socket
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

FAILED = {"v": False}
ZH = re.compile(r"[\u4e00-\u9fff]")


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


def _rel(tag, name="", pre=False, draft=False, assets=None,
         body="", url="", pub=""):
    """造一条 GitHub releases 条目(字段够测试用即可)。"""
    return {"tag_name": tag, "name": name, "draft": draft,
            "prerelease": pre, "assets": assets or [], "body": body,
            "html_url": url, "published_at": pub}


def sec_const():
    print("[0] 常量与异常类型")
    from app.core import app_update as au
    from app.version import VERSION as CUR

    check(au.RELEASES_API == "https://api.github.com/repos/passant2000/"
          "birdtrace-win/releases?per_page=20",
          "RELEASES_API = …/repos/passant2000/birdtrace-win/releases"
          "?per_page=20")
    check(au.RELEASES_PAGE == "https://github.com/passant2000/"
          "birdtrace-win/releases", "RELEASES_PAGE = …/releases")
    check(au.USER_AGENT == f"BirdTrace-Win/{CUR}",
          f"USER_AGENT = BirdTrace-Win/{CUR}")
    e = au.AppUpdateError("offline", "x")
    check(isinstance(e, RuntimeError) and e.kind == "offline"
          and e.message == "x" and str(e) == "x",
          "AppUpdateError 是 RuntimeError 且带 kind/message")


def sec_parse():
    print("[1] parse_version / is_prerelease_version / is_newer")
    from app.core.app_update import is_newer, is_prerelease_version, \
        parse_version

    chain = ["0.8.6", "1.0.0-test9", "1.0.0-test10", "1.0.0-test12",
             "1.0.0-rc1", "1.0.0", "1.0.1-test1", "1.0.1"]
    check(all(parse_version(v) is not None for v in chain),
          "链上全部版本号均可解析")
    for a, b in zip(chain, chain[1:]):
        pa, pb = parse_version(a), parse_version(b)
        check(pa is not None and pb is not None and pa < pb,
              f"{a} < {b}  (元组 {pa} < {pb})")
    check(parse_version("v1.0.0") == parse_version("1.0.0")
          and parse_version("V1.2.3") == (1, 2, 3, 1, 0, 0),
          "前导 v/V 剥掉后等价")
    check(parse_version(" 1.0.0-test10 ") == (1, 0, 0, 0, 3, 10),
          "首尾空白剥掉")
    check(parse_version("1.0.0-test.9") == parse_version("1.0.0-test-9")
          == parse_version("1.0.0-test9") == (1, 0, 0, 0, 3, 9),
          "test.9 / test-9 / test9 三种连写等价")
    check(parse_version("1.0.0-alpha") == (1, 0, 0, 0, 1, 0),
          "无编号预发布(alpha)解析, 编号记0")
    check(parse_version("1.0.0-dev1") == (1, 0, 0, 0, 0, 1),
          "未知预发布标签(dev)排序位记0, 仍是预发布")
    for bad in ("data-latest", "data-2026-12-20", "", "   ", "abc",
                "1.0", "1.0.0.0", "1.0.0-", "release-1.0.0", None):
        check(parse_version(bad) is None, f"非版本号 {bad!r} → None")
    check(is_prerelease_version("1.0.0-test10")
          and is_prerelease_version("1.0.0-rc1")
          and is_prerelease_version("1.0.0-beta2")
          and is_prerelease_version("1.0.0-alpha")
          and is_prerelease_version("1.0.0-dev1"),
          "is_prerelease_version: test/rc/beta/alpha/未知标签 → True")
    check(not is_prerelease_version("1.0.0")
          and not is_prerelease_version("0.8.6")
          and not is_prerelease_version("data-latest"),
          "is_prerelease_version: 正式版/解析失败 → False")
    check(is_newer("1.0.0", "1.0.0-test10"), "1.0.0 > 1.0.0-test10")
    check(is_newer("1.0.0-test12", "1.0.0-test10"),
          "1.0.0-test12 > 1.0.0-test10")
    check(is_newer("1.0.1-test1", "1.0.0"), "1.0.1-test1 > 1.0.0")
    check(is_newer("1.0.1", "1.0.1-test1"), "1.0.1 > 1.0.1-test1")
    check(not is_newer("1.0.0", "1.0.0"), "同版本 → False")
    check(not is_newer("1.0.0-rc1", "1.0.0"), "rc1 不比正式版新")
    check(not is_newer("0.8.6", "1.0.0-test10"), "旧版 → False")
    check(not is_newer("data-latest", "1.0.0"),
          "远端tag解析不了 → False")


def sec_select():
    print("[2] select_latest_release(纯函数)")
    from app.core.app_update import RELEASES_PAGE, select_latest_release

    zip1 = {"name": "BirdTrace-1.0.0-portable-win64.zip",
            "browser_download_url": "https://example.com/bt.zip",
            "size": 120586240}
    rels = [
        _rel("data-latest", name="数据包"),
        _rel("data-2026-12-20", name="数据包旧"),
        _rel("2.0.0", draft=True),
        _rel("not-a-version"),
        {"nope": 1},
        _rel("1.0.0-test9", pre=True),
        _rel("v1.0.0-test12", pre=True),
        _rel("1.0.0", name="BirdTrace 1.0.0 正式版",
             assets=[{"name": "checksums.txt", "size": 12}, zip1],
             body="## 更新内容\n- 修复若干问题",
             url="https://github.com/passant2000/birdtrace-win/releases"
                 "/tag/v1.0.0",
             pub="2026-12-01T00:00:00Z"),
    ]
    r = select_latest_release(rels, "1.0.0-test10")   # 预发布当前版
    check(r["latest"] == "1.0.0" and r["has_update"],
          "test10 当前 → test12 与 1.0.0 都可见, 取最高 1.0.0")
    check(not r["prerelease"] and r["name"] == "BirdTrace 1.0.0 正式版",
          "1.0.0 是正式版: prerelease=False, name 带出")
    check(r["asset_name"] == zip1["name"]
          and r["asset_url"] == zip1["browser_download_url"]
          and r["asset_size"] == 120586240,
          "首选 .zip 资产: 文件名/直链/字节数")
    check(r["html_url"].endswith("/releases/tag/v1.0.0")
          and r["published_at"] == "2026-12-01T00:00:00Z"
          and "更新内容" in r["notes"],
          "html_url / published_at / notes 原样带出")
    check(r["current"] == "1.0.0-test10", "current 原样带出")
    r2 = select_latest_release(rels, "1.0.0")         # 正式版当前
    check(r2["latest"] == "1.0.0" and not r2["has_update"],
          "正式版 1.0.0 当前: 自身即最高候选, has_update=False")
    r3 = select_latest_release(rels + [_rel("1.0.1-test1", pre=True),
                                       _rel("1.0.1")], "1.0.0")
    check(r3["latest"] == "1.0.1" and r3["has_update"]
          and not r3["prerelease"],
          "正式版当前: 忽略 1.0.1-test1, 检出 1.0.1")
    r4 = select_latest_release([_rel("1.0.1-test1", pre=True)], "1.0.0")
    check(r4["latest"] == "" and not r4["has_update"]
          and r4["html_url"] == RELEASES_PAGE and r4["asset_size"] == 0
          and r4["prerelease"] is False,
          "正式版当前且只有预发布: 空结果, html_url 回退 RELEASES_PAGE")
    r5 = select_latest_release([_rel("1.0.1-test1", pre=True)],
                               "1.0.0-test10")
    check(r5["latest"] == "1.0.1-test1" and r5["has_update"]
          and r5["prerelease"],
          "预发布当前: 1.0.1-test1 可见且标记 prerelease")
    r6 = select_latest_release([_rel("1.0.0-test12", pre=True)],
                               "1.0.0-test10")
    check(r6["latest"] == "1.0.0-test12" and r6["has_update"],
          "预发布当前: 同通道 test12 检出")
    r7 = select_latest_release([_rel("1.0.1-test1", pre=True),
                                _rel("1.0.1")], "1.0.0",
                               include_prerelease=True)
    check(r7["latest"] == "1.0.1",
          "显式 include_prerelease=True 仍取最高(1.0.1)")
    r8 = select_latest_release([_rel("1.0.1-test1", pre=True)], "1.0.0",
                               include_prerelease=True)
    check(r8["latest"] == "1.0.1-test1" and r8["has_update"],
          "显式 include_prerelease=True: 正式版当前也看到 1.0.1-test1")
    r9 = select_latest_release([_rel("1.0.1-test1", pre=True)], "1.0.0",
                               include_prerelease=False)
    check(r9["latest"] == "",
          "显式 include_prerelease=False: 预发布一律过滤")
    r10 = select_latest_release([], "1.0.0")
    check(r10["latest"] == "" and not r10["has_update"]
          and r10["html_url"] == RELEASES_PAGE, "空列表 → 空结果")
    r11 = select_latest_release([_rel("v1.0.2")], "1.0.0")
    check(r11["latest"] == "1.0.2", "tag 前导 v 剥掉(latest=1.0.2)")
    r12 = select_latest_release([_rel("1.0.0", assets=[zip1]),
                                 _rel("1.0.1")], "1.0.0")
    check(r12["latest"] == "1.0.1" and r12["asset_name"] == "",
          "选中条目无 .zip 资产: 资产三件为空")


class _FakeGH(BaseHTTPRequestHandler):
    """本地假 GitHub Releases API: 返回预设状态码/载荷, 记下请求头。"""

    def log_message(self, fmt, *args):   # 静音
        pass

    def do_GET(self):
        self.server.seen_headers = {k.lower(): v
                                    for k, v in self.headers.items()}
        status, body = self.server.response
        payload = body if isinstance(body, bytes) \
            else json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass


def _serve(status, body):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _FakeGH)
    srv.daemon_threads = True
    srv.response = (status, body)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _url_of(srv):
    return f"http://127.0.0.1:{srv.server_address[1]}/releases?per_page=20"


def sec_http():
    print("[3] check_app_update 对本地 http.server")
    from app.core.app_update import (AppUpdateError, RELEASES_PAGE,
                                     USER_AGENT, check_app_update)

    zip1 = {"name": "BirdTrace-1.0.0-portable-win64.zip",
            "browser_download_url": "https://example.com/bt.zip",
            "size": 120586240}
    rels = [_rel("1.0.0-test12", pre=True),
            _rel("1.0.0",
                 assets=[{"name": "checksums.txt", "size": 12}, zip1],
                 url="https://github.com/passant2000/birdtrace-win/releases"
                     "/tag/v1.0.0", pub="2026-12-01T00:00:00Z")]
    srv = _serve(200, rels)
    try:
        url = _url_of(srv)
        r = check_app_update(current_ver="1.0.0-test10", api_url=url)
        check(r["latest"] == "1.0.0" and r["has_update"]
              and r["asset_name"] == zip1["name"]
              and r["asset_size"] == 120586240,
              "200 正常列表 → 1.0.0 检出且 .zip 资产带出")
        ua = srv.seen_headers.get("user-agent", "")
        acc = srv.seen_headers.get("accept", "")
        check(ua == USER_AGENT and acc == "application/vnd.github+json",
              f"请求头正确(User-Agent={ua!r}, Accept={acc!r})")
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        r2 = check_app_update(current_ver="1.0.0-test10", api_url=url,
                              opener=op)
        check(r2["latest"] == "1.0.0" and r2["has_update"],
              "opener=OpenerDirector 注入路径亦通")
        r3 = check_app_update(current_ver="9.9.9", api_url=url)
        check(not r3["has_update"] and r3["current"] == "9.9.9",
              "当前 9.9.9 比远端新: has_update=False")
    finally:
        srv.shutdown()
        srv.server_close()

    srv = _serve(404, {"message": "Not Found"})
    try:
        r = check_app_update(api_url=_url_of(srv))
        check(r["latest"] == "" and not r["has_update"]
              and r["html_url"] == RELEASES_PAGE,
              "404(还没有发布) → 空结果, html_url 回退 RELEASES_PAGE")
    finally:
        srv.shutdown()
        srv.server_close()

    for status, kind in ((403, "rate_limit"), (429, "rate_limit"),
                         (500, "http")):
        srv = _serve(status, {})
        try:
            try:
                check_app_update(api_url=_url_of(srv))
                check(False, f"HTTP {status} 应抛 AppUpdateError({kind})")
            except AppUpdateError as e:
                check(e.kind == kind and e.message,
                      f"HTTP {status} → AppUpdateError kind={e.kind}")
        finally:
            srv.shutdown()
            srv.server_close()

    srv = _serve(200, b"this is not json{{{")
    try:
        try:
            check_app_update(api_url=_url_of(srv))
            check(False, "坏JSON 应抛 corrupt")
        except AppUpdateError as e:
            check(e.kind == "corrupt", f"坏JSON → corrupt(实际 {e.kind})")
    finally:
        srv.shutdown()
        srv.server_close()

    srv = _serve(200, {"ok": True})
    try:
        try:
            check_app_update(api_url=_url_of(srv))
            check(False, "非列表JSON 应抛 corrupt")
        except AppUpdateError as e:
            check(e.kind == "corrupt", f"非列表JSON → corrupt(实际 {e.kind})")
    finally:
        srv.shutdown()
        srv.server_close()

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    try:
        check_app_update(api_url=f"http://127.0.0.1:{port}/releases",
                         timeout=3.0)
        check(False, "拒连应抛 offline")
    except AppUpdateError as e:
        check(e.kind == "offline", f"拒连 → offline(实际 {e.kind})")


def sec_qt():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from shiboken6 import Shiboken
    from PySide6.QtWidgets import (QApplication, QLabel, QPushButton,
                                   QTextBrowser, QWidget)
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts,
                              True)
    app = QApplication(sys.argv)
    from app import i18n, theme
    from app.core import app_update as au
    from app.ui.about_page import AboutPage, _UpdateResultDialog
    from app.version import VERSION as CUR

    theme.apply_theme(app, "light")
    shots = PROJ / "data/ui_shots"
    shots.mkdir(parents=True, exist_ok=True)

    class _StubLib:
        def copyright_defaults_get(self):
            return {"creator": ""}

    class _StubWin:
        pass

    def texts_of(w):
        """收集树内全部用户可见文案(窗口标题/QLabel/按钮/浏览器文本)。"""
        out = []
        for x in [w] + w.findChildren(QWidget):
            try:
                if x.isWindow():
                    out.append(x.windowTitle())
                if isinstance(x, QLabel):
                    out.append(x.text())
                elif isinstance(x, QPushButton):
                    out.append(x.text())
                    out.append(x.toolTip() or "")
                elif isinstance(x, QTextBrowser):
                    out.append(x.toPlainText())
            except RuntimeError:
                continue
        return [s for s in out if s and s.strip()]

    info = {
        "current": CUR, "latest": "1.0.0", "has_update": True,
        "prerelease": False, "name": "BirdTrace 1.0.0",
        "notes": "## What's new\n- Fixed several bugs\n- Faster import",
        "html_url": "https://github.com/passant2000/birdtrace-win"
                    "/releases/tag/v1.0.0",
        "published_at": "2026-12-01T00:00:00Z",
        "asset_name": "BirdTrace-1.0.0-portable-win64.zip",
        "asset_url": "https://example.com/bt.zip",
        "asset_size": 115 * 1024 * 1024,
    }
    info_pre = {**info, "latest": "1.0.1-rc1", "prerelease": True,
                "name": "BirdTrace 1.0.1-rc1",
                "asset_name": "BirdTrace-1.0.1-rc1-portable-win64.zip",
                "notes": "## Release candidate\n- Last polish before 1.0.1"}

    print("[4] 真实 Qt 关于页(ZH/EN) + 结果弹窗 + worker 全链路")
    for lang in ("zh", "en"):
        i18n.set_lang(lang)
        page = AboutPage(_StubLib(), _StubWin(), PROJ / "assets")
        page.resize(1000, 820)
        page.show()
        app.processEvents()
        btn = page.btn_check_update
        check(isinstance(btn, QPushButton) and btn.isVisible(),
              f"[{lang}] btn_check_update 存在且可见")
        check(page.update_status.isHidden(),
              f"[{lang}] update_status 初始隐藏")
        if lang == "zh":
            check(btn.text() == "检查软件更新", "[zh] 按钮文案=检查软件更新")
            check(any(ZH.search(s) for s in texts_of(page)),
                  "[zh] 界面确有中文(语言生效)")
        else:
            check(btn.text() == "Check for updates",
                  "[en] 按钮文案=Check for updates")
            bad = [s for s in texts_of(page) if ZH.search(s)]
            check(not bad, "[en] 页面全树零中文残留"
                  + (f"(残留: {bad[:3]})" if bad else ""))
        pm = page.grab()
        check(not pm.isNull(), f"[{lang}] 页面渲染成功")
        pm.save(str(shots / f"verify_app_update_{lang}_page.png"))

        for tag, dinfo in (("upd", info), ("pre", info_pre)):
            dlg = _UpdateResultDialog(dinfo, page)
            dlg.show()
            app.processEvents()
            labels = [lb.text() for lb in dlg.findChildren(QLabel)]
            want_title = (f"发现新版本 {dinfo['latest']}" if lang == "zh"
                          else f"New version available: {dinfo['latest']}")
            check(dlg.windowTitle() == want_title,
                  f"[{lang}] 弹窗标题={want_title}")
            check(any(s == f"{CUR} → {dinfo['latest']}" for s in labels),
                  f"[{lang}] 版本头 {CUR} → {dinfo['latest']}")
            has_chip = any(s in ("预发布版", "Pre-release") for s in labels)
            check(has_chip == bool(dinfo["prerelease"]),
                  f"[{lang}] 预发布徽章随 prerelease 出现")
            check(any(dinfo["asset_name"] in s and "115.0 MB" in s
                      for s in labels),
                  f"[{lang}] 资产行含文件名与 115.0 MB")
            want_note = ("Fixed several bugs" if tag == "upd"
                         else "Last polish before 1.0.1")
            check(want_note in dlg.notes.toPlainText(),
                  f"[{lang}] 发布说明已渲染进 QTextBrowser")
            if lang == "en":
                bad = [s for s in texts_of(dlg) if ZH.search(s)]
                check(not bad, "[en] 弹窗全树零中文残留"
                      + (f"(残留: {bad[:3]})" if bad else ""))
            else:
                check(any(ZH.search(s) for s in texts_of(dlg)),
                      "[zh] 弹窗确有中文文案")
            pm = dlg.grab()
            check(not pm.isNull(), f"[{lang}] 弹窗渲染成功({tag})")
            pm.save(str(shots / f"verify_app_update_{lang}_{tag}.png"))
            dlg.deleteLater()
        page.deleteLater()
        app.processEvents()
    i18n.set_lang("zh")

    # ---- worker 全链路(桩 check_app_update, 不走真网) ----
    import app.ui.about_page as ap

    page = AboutPage(_StubLib(), _StubWin(), PROJ / "assets")
    page.resize(1000, 820)
    page.show()
    app.processEvents()
    real_check = au.check_app_update
    real_dlg = ap._UpdateResultDialog
    opened = []

    class _StubDlg:
        def __init__(self, dinfo, parent=None):
            opened.append(dinfo)

        def exec(self):
            return 0

    def _wait_idle(pg, timeout_s=5.0):
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            app.processEvents()
            if pg._upd_worker is None:
                return True
            time.sleep(0.02)
        app.processEvents()
        return pg._upd_worker is None

    try:
        ap._UpdateResultDialog = _StubDlg
        au.check_app_update = lambda **kw: dict(info)
        page.btn_check_update.click()
        check(_wait_idle(page), "worker 完成(done)")
        check(page.btn_check_update.isEnabled()
              and page.btn_check_update.text() == "检查软件更新",
              "done: 按钮恢复可用与原文案")
        check(page.update_status.isVisible()
              and page.update_status.text()
              == f"发现新版本 {info['latest']}",
              "done: 状态栏显示「发现新版本 1.0.0」")
        check(bool(opened) and opened[-1]["latest"] == "1.0.0"
              and opened[-1]["has_update"], "done: 结果弹窗带 info 打开")

        au.check_app_update = lambda **kw: {**info, "has_update": False}
        page.btn_check_update.click()
        check(_wait_idle(page), "worker 完成(up-to-date)")
        check(page.update_status.text() == f"已是最新版本（当前 {CUR}）",
              "已是最新: 状态栏文案")

        au.check_app_update = lambda **kw: {**info, "has_update": False,
                                            "latest": ""}
        page.btn_check_update.click()
        check(_wait_idle(page), "worker 完成(no-release)")
        check(page.update_status.text()
              == f"当前版本 {CUR}（暂未发布更新版本）",
              "无发布: 状态栏文案")

        def _boom(**kw):
            raise au.AppUpdateError(
                "offline", "连不上 GitHub（请检查网络或代理设置）")

        au.check_app_update = _boom
        page.btn_check_update.click()
        check(_wait_idle(page), "worker 完成(failed)")
        check(page.btn_check_update.isEnabled()
              and page.btn_check_update.text() == "检查软件更新",
              "failed: 按钮恢复可用")
        st = page.update_status.text()
        check(page.update_status.isVisible() and "<a href=" in st
              and "连不上 GitHub" in st and "https://github.com/" in st,
              "failed: 状态栏为可点链接(带 RELEASES_PAGE)")

        # 页面中途销毁(语言切换重建窗口的真实路径): deleteLater 需要真事件
        # 循环/强制投递才会销毁; 销毁后 destroyed 钩子等线程收尾。线程对象
        # 另有模块级 _LIVE_WORKERS 持有 + aboutToQuit 退出兜底。
        def _slow(**kw):
            time.sleep(0.4)
            return {**info, "has_update": False, "latest": ""}

        au.check_app_update = _slow
        page2 = AboutPage(_StubLib(), _StubWin(), PROJ / "assets")
        page2.btn_check_update.click()
        w = page2._upd_worker
        check(w is not None and w.isRunning(), "销毁测试: worker 运行中")
        check(bool(ap._LIVE_WORKERS) and w in ap._LIVE_WORKERS,
              "销毁测试: worker 被模块级 _LIVE_WORKERS 持有")
        page2.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        check(not Shiboken.isValid(page2), "销毁测试: 页面已真实销毁")
        check(w is not None and not w.isRunning(),
              "页面销毁: destroyed 钩子等到线程收尾(线程已停)")
        app.processEvents()
        check(w not in ap._LIVE_WORKERS,
              "销毁路径: 线程收尾后已从 _LIVE_WORKERS 清理")
        check(not opened or opened[-1]["latest"] == "1.0.0",
              "销毁路径: 结果弹窗未被误开")

        # 退出兜底: aboutToQuit 时等运行中的检查跑完再退出
        def _slow2(**kw):
            time.sleep(0.4)
            return {**info, "has_update": False, "latest": ""}

        au.check_app_update = _slow2
        page3 = AboutPage(_StubLib(), _StubWin(), PROJ / "assets")
        page3.btn_check_update.click()
        w3 = page3._upd_worker
        check(w3 is not None and w3.isRunning(), "退出测试: worker 运行中")
        app.aboutToQuit.emit()            # 真实退出路径即此信号
        check(w3 is not None and not w3.isRunning(),
              "退出测试: aboutToQuit 兜底等到线程收尾")
        app.processEvents()
        check(not ap._LIVE_WORKERS, "退出测试: 收尾后 _LIVE_WORKERS 清空")
        page3.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    finally:
        au.check_app_update = real_check
        ap._UpdateResultDialog = real_dlg
    page.deleteLater()
    app.processEvents()
    i18n.set_lang("zh")


def main() -> int:
    sec_const()
    sec_parse()
    sec_select()
    sec_http()
    sec_qt()
    print()
    if FAILED["v"]:
        print("FAILED")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
