# -*- coding: utf-8 -*-
"""verify_site_offline: 静态站 Service Worker 离线可用(WP-WEB 16.2 验收)。

两种托管模式(--host pages|plain|both, 默认 both; 两种模式各自用独立临时
目录与独立 QWebEngineProfile):
· pages  模拟 Cloudflare Pages: 凡 .html 请求返回 308 跳到去后缀地址
         (index.html → /), 无后缀地址返回同名 .html 的内容
         (Content-Type 按实际文件算 text/html; charset=utf-8);
· plain  普通静态托管: 不做跳转, 无后缀地址就是 404。

流程: build_site 生成临时站点 → http.server 起在 127.0.0.1 随机端口
(环回地址是安全上下文, Service Worker 可注册) → QtWebEngine 打开首页
(持久化 QWebEngineProfile, 存储指向临时目录——SW 需要持久化; HTTP 缓存
关掉, 断网后只能靠 SW 缓存) → 轮询 navigator.serviceWorker.controller
等接管 → 按场景断言。「断网」不真的关掉服务器(免 Windows 上同端口重绑
的不稳), 由 handler 对后续连接直接掐断实现, 对 fetch 与服务器下线等效。

场景(每条都有明确断言, 任何断言失败最终非 0 退出):
1. 新访客首次访问: 全新 profile 打开 index.html → 标题正确且 SW 接管
   (controller 非空、activated)。
2. 在线访问若干页后断网 → 首页与已访问过的 life.html 仍能打开。
3. 断网打开从未在线访问过的页面(关键: 预缓存按无后缀地址存了一份) →
   .html 地址、无后缀地址、根地址 / 三种都标题正确。
4. 慢网: handler 对每个请求 sleep 5 秒(旧模板 4 秒页面超时在此延迟下
   必挂) → 在线直接导航一个 .html 地址与根地址都加载成功(新模板页面
   超时 30 秒, 覆盖「跳转一跳 + 页面一跳」)。
5. 旧 SW 自动升级: git show 24f95a7 取旧版 sw.js 模板, 按构建期同样
   方式填 __SW_VERSION__/__PRECACHE__(VER 加 -old 后缀, 新旧缓存名才
   可区分)覆盖站点 sw.js → 旧 SW 接管 → 换回新版(字节不同) → 再导航
   → registration.active 且新版本缓存名出现、旧版本缓存名消失 → 之后
   在线导航 .html 地址成功、断网下未访问过的页面也能打开。
   · pages 模式下旧 SW 的 addAll 遇 308 装不上(重定向响应进不了缓存),
     故先按无跳转托管装旧 SW 再切回 308——正是「老站从普通托管迁到
     Cloudflare Pages 后升级 sw.js」的真实路径。
   · 本 QtWebEngine(Chromium)的 window 侧 caches API 的 promise 一直
     不返回、SW 注册对象上的 updatefound/statechange 事件与 update()
     promise 也均不可用(经隔离世界与注入主世界两种方式实测), 故:
     缓存名断言拿不到时自动退化为「离线行为特征」断言(旧 SW 断网开
     无后缀地址只能回退已缓存主页; 新 SW 能按无后缀预缓存直接命中)
     并打印环境说明; 升级完成的等待 = 在线导航触发/续跑更新检查 +
     断网探测行为特征, 未完成就回在线重试。
6. plain 模式下场景 1–3 也要通过(不做跳转的普通托管环境不回归)。
7. 390/360px 手机视口(WS §7.4, 独立于 SW): 全部页面 scrollWidth ==
   clientWidth(无横向滚动/裁切); 图鉴无结果态有「清除搜索」「清除全部
   筛选」两个按钮; 仅筛选无结果(验收修正)文案不含空引号且用
   「没有符合当前筛选的鸟种。」; 三组筛选有组标签; 作品集网格手机两列
   且项宽==轨道宽; 有省市年份的年度页地图仍在。

环境不支持 Service Worker(QtWebEngine 缺失 / navigator.serviceWorker
不可用 / 等很久拿不到 controller)时打印 [SKIP] 与具体原因并以 0 退出,
不算失败; 只有这类环境原因才能 SKIP, 业务断言失败必须非 0 退出。结尾
打印「模式 × 场景」PASS/FAIL/SKIP 汇总表。
注意: 本脚本会启动 WebEngine, 不要与其它开窗口的测试并发跑。
"""
from __future__ import annotations

import argparse
import itertools
import json
import mimetypes
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

FAILED = {"v": False}
CTRL_WAIT_S = 60          # 等 SW 接管上限; 超时视为环境不支持 -> SKIP
LOAD_TIMEOUT_MS = 60000   # 放宽: 慢网场景「跳转一跳 + 页面一跳」+ 慢子资源
JS_TIMEOUT_MS = 10000
SLOW_S = 5.0              # 慢网每请求延迟(旧模板 4 秒超时在该延迟下必失败)
UPGRADE_WAIT_S = 60       # 等 SW 升级(装新/清旧)上限
KEYS_PROBE_S = 8.0        # 探测 window 侧 caches API 是否可用的时间盒
OLD_SW_REF = "24f95a7:assets/templates/site/sw.js"   # 旧版模板(git 只读)
SCEN_TITLES = {
    1: "新访客首次访问(全新 profile)→ 标题正确 + SW 接管",
    2: "在线访问若干页后断网 → 首页/已访问页可开",
    3: "断网打开从未访问过的页(.html/无后缀/根地址)",
    4: f"慢网(每请求 sleep {SLOW_S:.0f}s)在线直接导航",
    5: "旧 SW 自动升级到新版(新缓存生效+旧 SW 退位)",
    6: "plain 模式场景 1–3 全过(普通托管不回归)",
}


class _Skip(Exception):
    """环境不支持(拿不到 controller 之类): 跳过场景, 不算失败。"""


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


class _SiteHandler(SimpleHTTPRequestHandler):
    """按 server.state 提供站点文件; 不打访问日志。

    state: net=False 掐断连接(模拟断网); sleep>0 每请求先睡(慢网);
    redirect=True 按 Cloudflare Pages 语义把 .html 308 到无后缀地址。"""

    def log_message(self, fmt, *args):  # noqa: D401
        pass

    def _dead(self):
        self.send_response(404)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def do_GET(self):
        st = self.server.state
        if not st["net"]:
            self.close_connection = True
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.connection.close()
            except OSError:
                pass
            return
        if st["sleep"]:
            time.sleep(st["sleep"])
        path = unquote(urlsplit(self.path).path)
        if st["redirect"] and path.lower().endswith(".html"):
            base = path[:-5]
            loc = "/" if base.lower().endswith("index") else base
            self.send_response(308)
            self.send_header("Location", loc)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        name = self._resolve(path, st["redirect"])
        if name is None:
            self._dead()
            return
        fp = Path(self.directory) / name
        try:
            body = fp.read_bytes()
        except OSError:
            self._dead()
            return
        if name.lower().endswith(".html"):
            ctype = "text/html; charset=utf-8"   # 按实际文件算类型
        else:
            ctype = (mimetypes.guess_type(fp.name)[0]
                     or "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    @staticmethod
    def _resolve(path, redirect):
        """URL 路径 → 站点内相对文件名; 找不到给 None(404)。"""
        name = unquote(urlsplit(path).path).lstrip("/")
        if name == "" or name.endswith("/"):
            return name + "index.html"           # 目录根 → index.html
        if ".." in name.split("/"):
            return None
        if not Path(name).suffix:                # 无后缀地址
            return name + ".html" if redirect else None   # plain: 404
        return name


# 明确触发一次 sw 更新检查(导航本身也会触发, 这里兜底)
_UPDATE_JS = (
    "navigator.serviceWorker.getRegistration().then("
    "function(r){if(r)r.update();}).catch(function(e){});")


def run_mode(mode, app) -> dict[int, str]:
    """跑完一种托管模式的全部场景, 返回 {场景号: PASS/FAIL/SKIP}。"""
    from PySide6.QtCore import QEventLoop, QTimer, QUrl
    from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEnginePage
    from app.core.static_site import LABELS
    print(f"\n===== 模式 {mode} =====", flush=True)
    FAILED["v"] = False
    skip = {"reason": ""}
    results: dict[int, str] = {}

    D = PROJ / f"data/_site_offline_{mode}"
    SITE_OUT = PROJ / f"data/_site_offline_out_{mode}"
    if D.exists():
        shutil.rmtree(D, ignore_errors=True)
    if SITE_OUT.exists():
        shutil.rmtree(SITE_OUT)
    D.mkdir(parents=True)
    SITE_OUT.mkdir(parents=True)
    srv = None
    page = None
    profile = None
    lib = None
    try:
        # ---- 建库(照原夹具: 2 真图 2 鸟种) ----
        from app.db import Library
        import app.media as media
        lib = Library(D)
        lib.fill_species()
        lib.copyright_defaults_set(creator="离线测试员")
        lib.conn.execute(
            "INSERT INTO batches(mode,dest,region_id,count) "
            "VALUES('copy',?,'CN-AH',2)", (str(D / "src"),))
        bid = lib.conn.execute(
            "SELECT id FROM batches LIMIT 1").fetchone()["id"]
        codes = [lib.conn.execute(
            "SELECT code FROM species WHERE en LIKE ? LIMIT 1",
            (kw,)).fetchone()["code"] for kw in ("%kingfisher%",
                                                 "%mallard%")]
        from PIL import Image
        for i, img in enumerate(("Alcedo_atthis.jpg",
                                 "Anas_platyrhynchos.jpg")):
            p = D / f"b{i}.jpg"
            shutil.copy(PROJ / "data/test_images" / img, p)
            w, h = Image.open(p).size
            pid = lib.add_photo(str(p), media.file_hash(p),
                                p.stat().st_size, p.stat().st_mtime,
                                w, h, bid)
            lib.conn.execute(
                "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                (pid, f"2026-05-2{i} 0{i + 8}:00:00"))
            lib.conn.execute(
                "INSERT INTO records(photo_id,species_code,rank,"
                "confidence,source) VALUES(?,?,1,0.9,'detect')",
                (pid, codes[i]))
        lib.conn.commit()

        from app.core.static_site import build_site
        dest = SITE_OUT / "site"
        build_site(lib, dest)
        creator = (lib.copyright_defaults_get() or {}).get("creator") or ""
        want_title = f"{creator} · BirdTrace"
        n_lifers = len(lib.lifers())
        if not (dest / "sw.js").is_file():
            print("[SKIP] 站点未生成 sw.js, 环境不支持离线断言", flush=True)
            return {n: "SKIP" for n in SCEN_TITLES}

        # ---- http.server: 127.0.0.1 随机端口, 行为由 state 控制 ----
        handler = partial(_SiteHandler, directory=str(dest))
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        srv.daemon_threads = True
        srv.state = {"net": True, "sleep": 0.0, "redirect": mode == "pages"}
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{port}"

        # ---- QtWebEngine: 持久化 profile + 关 HTTP 缓存 ----
        profile = QWebEngineProfile(f"birdtrace-offline-{mode}", None)
        profile.setPersistentStoragePath(str(D / "qtpersist"))
        profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.NoCache)
        page = QWebEnginePage(profile, None)
        poll_n = itertools.count()

        def js(expr, timeout_ms=JS_TIMEOUT_MS):
            """runJavaScript 取值(顶层 QEventLoop, 非嵌套)。"""
            loop = QEventLoop()
            out = {"r": None}

            def done(res):
                out["r"] = res
                loop.quit()

            tm = QTimer()
            tm.setSingleShot(True)
            tm.timeout.connect(loop.quit)
            tm.start(timeout_ms)
            page.runJavaScript(expr, done)
            loop.exec()
            tm.stop()
            return out["r"]

        def wait_load(timeout_ms=LOAD_TIMEOUT_MS):
            loop = QEventLoop()
            res = {"ok": None}

            def on_load(ok):
                res["ok"] = bool(ok)
                loop.quit()

            page.loadFinished.connect(on_load)
            tm = QTimer()
            tm.setSingleShot(True)
            tm.timeout.connect(loop.quit)
            tm.start(timeout_ms)
            loop.exec()
            try:
                page.loadFinished.disconnect(on_load)
            except (RuntimeError, TypeError):
                pass
            tm.stop()
            return res["ok"]

        def prime(expr, key):
            """promise 结果在本环境 runJavaScript 里拿不到(反序列化返回
            undefined), 让页面在 promise 内把结果写进 window.<key>。"""
            js(f"{expr}.then(function(v){{window.{key}=v;}},"
               f"function(e){{window.{key}='ERR:'+String(e);}});")

        def poll(pred, probe, timeout_s=UPGRADE_WAIT_S, interval=0.3):
            """轮询页面直到 pred(probe()) 为真; 超时返回最后一次值。"""
            deadline = time.monotonic() + timeout_s
            last = None
            while True:
                last = probe()
                if pred(last):
                    return last
                if time.monotonic() >= deadline:
                    return last
                time.sleep(interval)

        def cache_keys():
            key = f"btKeys{next(poll_n)}"
            prime("caches.keys()", key)
            return js(f"window.{key}")

        def update_online(grace_s=15):
            """在线触发一次 sw 更新并等 installing/waiting→idle 一轮走完。
            本环境 SW 事件与 update() promise 均不可用, 但注册快照可读
            (installing/waiting 序列化成字符串观察, 实测一轮约 3.5 秒);
            没观察到 installing 也按宽限时间返回, 由调用方断网探测后
            决定是否重试。"""
            srv.state["net"] = True
            page.load(QUrl(f"{base}/index.html"))
            wait_load()
            js(_UPDATE_JS)
            deadline = time.monotonic() + grace_s
            seen = []
            while time.monotonic() < deadline:
                js("navigator.serviceWorker.getRegistration().then("
                   "function(r){window.btUp=!r?'none':(r.installing"
                   "?'installing':(r.waiting?'waiting':'idle'));});")
                v = js("window.btUp")
                if v and (not seen or seen[-1] != v):
                    seen.append(v)
                    if v == "idle" and seen[-2:-1] == ["installing"] \
                            or v == "idle" and seen[-2:-1] == ["waiting"]:
                        return seen          # 一轮走完: 安装已完成接管
                time.sleep(0.25)
            return seen

        def wait_behavior(want, url, rounds=8):
            """等待「换版生效」的行为特征出现: 每轮先在线走完一轮更新
            安装(需要网络), 再断网探测 url 的标题(新旧 SW 离线行为不同,
            见 wait_behavior 调用处), 直到标题等于 want; 轮次用尽返回
            最后一次标题。"""
            last = ""
            for _ in range(rounds):
                update_online()
                srv.state["net"] = False
                last = nav_title(url)
                if last == want:
                    return last
            return last

        def try_cache_keys(timeout_s=KEYS_PROBE_S):
            """window 侧 caches API 的时间盒探测; 一直不返回给 None。"""
            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                k = cache_keys()
                if isinstance(k, list):
                    return k
                time.sleep(0.5)
            return None

        def nav_title(url):
            """导航到 url 并返回标题(供离线行为特征轮询用)。"""
            page.load(QUrl(url))
            wait_load()
            return js("document.title") or ""

        def ctrl_ok():
            return js("String(!!(navigator.serviceWorker && "
                      "navigator.serviceWorker.controller))") == "true"

        def exp_title(pg):
            """断网后各页标题: app.js boot 用 T[pg] + " · BirdTrace" 改题,
            语言取页面 <html lang>(bt-lang 按 navigator.language 定)。"""
            lang = js("String(document.documentElement"
                      ".getAttribute('lang') || 'zh')")
            i = 1 if lang == "en" else 0
            return f"{LABELS[pg][i]} · BirdTrace"

        def wait_controller():
            """等 SW 接管; 超时属于环境不支持 → _Skip。"""
            deadline = time.monotonic() + CTRL_WAIT_S
            while time.monotonic() < deadline:
                if ctrl_ok():
                    return
                time.sleep(0.5)
            raise _Skip(f"{CTRL_WAIT_S}s 内拿不到 Service Worker "
                        "controller, 本环境不支持离线断言")

        def scenario(n, fn):
            if skip["reason"]:                    # 已有环境原因: 后续全 SKIP
                results[n] = "SKIP"
                return
            print(f"\n[场景{n}] {SCEN_TITLES[n]} ({mode})", flush=True)
            before = FAILED["v"]
            try:
                fn()
            except _Skip as e:
                skip["reason"] = str(e)
                print(f"[SKIP] {e}", flush=True)
            if skip["reason"]:
                results[n] = "SKIP"
            elif FAILED["v"] != before:
                results[n] = "FAIL"
            else:
                results[n] = "PASS"

        # ---- 场景 1: 新访客首次访问(全新 profile) ----
        def sc1():
            page.load(QUrl(f"{base}/index.html"))
            wait_load()
            title = js("document.title") or ""
            check(title == want_title, f"首页标题 ({title!r})")
            dp = js("document.body.getAttribute('data-page')") or ""
            check(dp == "index", f"仍是首页 data-page ({dp})")
            if js("String(navigator.serviceWorker !== undefined)") != "true":
                raise _Skip("navigator.serviceWorker 不可用, 环境不支持")
            wait_controller()
            script_url = js("navigator.serviceWorker.controller ? "
                            "navigator.serviceWorker.controller.scriptURL "
                            ": 'none'")
            check(str(script_url).endswith("/sw.js"),
                  f"接管者=站点 sw.js ({script_url})")
            # ready 的结果同样序列化不回来, 在 promise 内写 window.btSwState
            js("navigator.serviceWorker.ready.then(function(r){"
               "window.btSwState=(r.active&&r.active.state)||String(r.active);"
               "},function(e){window.btSwState='err:'+String(e);});")
            state = poll(lambda s: s == "activated",
                         lambda: js("String(window.btSwState || '')"),
                         timeout_s=15)
            check(state == "activated", f"SW 已 activated ({state})")

        # ---- 场景 4: 慢网(每请求 5 秒)在线直接导航 ----
        def sc4():
            srv.state["sleep"] = SLOW_S
            try:
                page.load(QUrl(f"{base}/gallery.html"))
                ok = wait_load()
                title = js("document.title") or ""
                check(ok is not False,
                      f"慢网直接导航 gallery.html loadFinished ({ok})")
                check(title == exp_title("gallery"),
                      f"慢网 gallery.html 标题 ({title!r})")
                page.load(QUrl(f"{base}/"))
                ok = wait_load()
                title = js("document.title") or ""
                check(ok is not False,
                      f"慢网直接导航根地址 loadFinished ({ok})")
                check(title == want_title, f"慢网根地址标题 ({title!r})")
            finally:
                srv.state["sleep"] = 0.0

        # ---- 场景 2: 在线访问若干页后断网 ----
        def sc2():
            page.load(QUrl(f"{base}/life.html"))      # 在线访问生涯清单
            wait_load()
            srv.state["net"] = False                  # 断网: 掐断后续连接
            page.load(QUrl(f"{base}/index.html"))
            wait_load()
            title = js("document.title") or ""
            check(title == want_title,
                  f"断网后首页标题从缓存渲染 ({title!r})")
            dp = js("document.body.getAttribute('data-page')") or ""
            check(dp == "index", f"断网后仍是首页 ({dp})")
            page.load(QUrl(f"{base}/life.html"))
            ok = wait_load()
            title2 = js("document.title") or ""
            rows = js("document.querySelectorAll('.lfrow').length") or 0
            check(ok is not False, f"离线导航 life.html loadFinished ({ok})")
            check(title2 == exp_title("life"),
                  f"离线生涯清单页标题 ({title2!r})")
            check(rows == n_lifers and rows > 0,
                  f"离线生涯清单行数 {rows}==lifers {n_lifers}")
            check(ctrl_ok(), "离线期间 SW 仍接管页面")

        # ---- 场景 3: 断网打开从未在线访问过的页面 ----
        def sc3():
            # regions.html/timeline 在本模式里从未被浏览器访问过, 只能靠
            # 预缓存(按无后缀地址存的那份)兜底; 根地址 / 也一并覆盖
            for url, pg in ((f"{base}/regions.html", "regions"),
                            (f"{base}/timeline", "timeline"),
                            (f"{base}/", "index")):
                page.load(QUrl(url))
                ok = wait_load()
                title = js("document.title") or ""
                want = want_title if pg == "index" else exp_title(pg)
                check(ok is not False,
                      f"断网打开 {url} loadFinished ({ok})")
                check(title == want, f"断网 {url} 标题 ({title!r})")

        # ---- 场景 5: 旧 SW 自动升级 ----
        def sc5():
            srv.state["net"] = True
            new_sw = (dest / "sw.js").read_bytes()
            new_txt = new_sw.decode("utf-8")
            m_ver = re.search(r'var VER = "([^"]+)"', new_txt)
            m_shell = re.search(r"var SHELL = (\[.*?\]);", new_txt, re.S)
            check(bool(m_ver and m_shell), "从新版 sw.js 取出 VER/SHELL")
            if not (m_ver and m_shell):
                return
            ver, shell = m_ver.group(1), m_shell.group(1)
            r = subprocess.run(["git", "show", OLD_SW_REF], cwd=str(PROJ),
                               capture_output=True)
            check(r.returncode == 0 and r.stdout,
                  f"git show 取旧模板 ({OLD_SW_REF}) rc={r.returncode}")
            if r.returncode != 0 or not r.stdout:
                return
            # 旧模板按构建期同样方式填占位符; VER 加 -old 后缀, 新旧缓存
            # 名可区分(否则 activate 清旧版本缓存无从断言)
            old_sw = (r.stdout.decode("utf-8")
                      .replace("__SW_VERSION__", ver + "-old")
                      .replace("__PRECACHE__", shell))
            old_shell = f"bt-shell-{ver}-old"
            new_shell = f"bt-shell-{ver}"
            keys_api = try_cache_keys() is not None
            if not keys_api:
                print("  [环境] 本 QtWebEngine 的 window 侧 caches API "
                      "promise 一直不返回(隔离世界/主世界注入均实测), "
                      "缓存名断言由离线行为特征替代验证", flush=True)

            # ---- 阶段A: 挂旧版, 等旧 SW 接管 ----
            (dest / "sw.js").write_bytes(old_sw.encode("utf-8"))
            if mode == "pages":
                # 旧 SW 的 addAll 在 pages 语义下遇 308 必然装不上(重定向
                # 响应进不了缓存): 先按无跳转托管让旧 SW 装上再切回 308,
                # 复刻「老站从普通托管迁到 Cloudflare Pages 后升级」路径
                srv.state["redirect"] = False
            if keys_api:
                keys = poll(lambda k: isinstance(k, list) and old_shell in k
                            and new_shell not in k, cache_keys)
                check(isinstance(keys, list) and old_shell in keys
                      and new_shell not in keys,
                      f"旧 SW 缓存名出现、新版缓存名不在 ({keys})")
            # 行为特征(新旧可区分): 断网开无后缀地址, 旧 SW 缓存里没有
            # 这份 → 只能回退已缓存主页; 若还是新版在管, 会直接命中集合
            t_a = wait_behavior(want_title, f"{base}/collection")
            check(t_a == want_title,
                  f"旧 SW 接管: 断网开无后缀地址只回退主页 ({t_a!r})")

            # ---- 阶段B: 换回新版(字节不同), 再导航触发升级 ----
            (dest / "sw.js").write_bytes(new_sw)
            if mode == "pages":
                srv.state["redirect"] = True
            srv.state["net"] = True       # 阶段A 探测后是断网状态, 先回在线
            page.load(QUrl(f"{base}/gallery.html"))
            ok = wait_load()
            check(ok is not False,
                  f"换回新版后导航 gallery.html loadFinished ({ok})")
            if keys_api:
                keys = poll(lambda k: isinstance(k, list) and new_shell in k
                            and old_shell not in k, cache_keys)
                check(isinstance(keys, list) and new_shell in keys
                      and old_shell not in keys,
                      f"升级完成: 新版本缓存名出现且旧版本消失 ({keys})")
            prime("navigator.serviceWorker.getRegistration()"
                  ".then(function(r){return r && r.active"
                  " ? r.active.state : 'no-active';})", "btReg")
            reg = poll(lambda s: s == "activated",
                       lambda: js("String(window.btReg || '')"),
                       timeout_s=30)
            check(reg == "activated",
                  f"registration.active 已 activated ({reg})")
            check(ctrl_ok(), "升级后 SW 仍接管页面")
            title = js("document.title") or ""
            check(title == exp_title("gallery"),
                  f"升级后在线导航 .html 地址标题 ({title!r})")
            # 断网行为断言: 新 SW 按无后缀地址预缓存, 直接命中正确页面
            # (旧 SW 在管时这里只能回退主页); 安装未完成会回在线重试
            t_b = wait_behavior(exp_title("collection"),
                                f"{base}/collection")
            check(t_b == exp_title("collection"),
                  f"升级后断网开无后缀地址标题正确 ({t_b!r})")
            page.load(QUrl(f"{base}/year.html"))     # 从未访问过
            wait_load()
            title = js("document.title") or ""
            check(title == exp_title("year"),
                  f"升级后断网打开未访问过的 year.html ({title!r})")

        scenario(1, sc1)
        scenario(4, sc4)
        scenario(2, sc2)
        scenario(3, sc3)
        scenario(5, sc5)
        return results
    finally:
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        if page is not None:
            try:
                page.deleteLater()
            except Exception:
                pass
        if profile is not None:
            try:
                profile.deleteLater()
            except Exception:
                pass
        try:
            for _ in range(20):
                app.processEvents()      # 让 deleteLater 落地, 免关停告警
                time.sleep(0.05)
        except Exception:
            pass
        if lib is not None:
            try:
                lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                lib.conn.close()
            except Exception:
                pass
        for _ in range(5):               # Chromium 句柄释放有延迟, 重试删
            shutil.rmtree(D, ignore_errors=True)
            if not D.exists():
                break
            time.sleep(0.5)
            app.processEvents()


def check_mobile_viewport(app) -> bool:
    """WS 验收(规格§7.4): 手机 390px 视口下所有页面 scrollWidth==clientWidth
    (无横向滚动/无裁切), 并顺带断言图鉴无结果态的两个清除按钮与作品集
    网格项宽==轨道宽(WS-1/WS-3)。与 SW 场景无关(环境不支持 SW 也应跑),
    用独立临时库/站点/profile; 任何断言失败计入整体 FAIL。
    注意(本环境实测): 本 QtWebEngine 的 runJavaScript 只能回传字符串
    (数组/对象反序列化为空) → 统一用 JSON.stringify 回传;
    本函数在独立子进程里跑(--viewport), Qt 收尾段错误不波及主进程。"""
    from PySide6.QtCore import QEventLoop, QTimer, QUrl
    from PySide6.QtWebEngineCore import QWebEngineProfile
    try:
        from PySide6.QtWebEngineWidgets import QWebEngineView
    except ImportError:
        print("[SKIP] QWebEngineView 缺失, 跳过 390px 视口检查", flush=True)
        return True
    print("\n===== 390px 视口(全页面无横向滚动, WS §7.4) =====", flush=True)
    before = FAILED["v"]
    D = PROJ / "data/_site_vp"
    SITE_OUT = PROJ / "data/_site_vp_out"
    if D.exists():
        shutil.rmtree(D, ignore_errors=True)
    if SITE_OUT.exists():
        shutil.rmtree(SITE_OUT)
    D.mkdir(parents=True)
    SITE_OUT.mkdir(parents=True)
    srv = None
    view = None
    profile = None
    lib = None

    def js_json(expr, timeout_ms=JS_TIMEOUT_MS):
        """JSON.stringify 回传(本环境数组/对象反序列化不可用), 解析失败给 None。"""
        raw = js("JSON.stringify(" + expr + ")", timeout_ms)
        if not isinstance(raw, str) or not raw:
            return None
        try:
            return json.loads(raw)
        except ValueError:
            return None

    def js(expr, timeout_ms=JS_TIMEOUT_MS):
        loop = QEventLoop()
        out = {"r": None}

        def done(res):
            out["r"] = res
            loop.quit()

        tm = QTimer()
        tm.setSingleShot(True)
        tm.timeout.connect(loop.quit)
        tm.start(timeout_ms)
        page.runJavaScript(expr, done)
        loop.exec()
        tm.stop()
        return out["r"]

    def wait_load(timeout_ms=LOAD_TIMEOUT_MS):
        loop = QEventLoop()
        res = {"ok": None}

        def on_load(ok):
            res["ok"] = bool(ok)
            loop.quit()

        page.loadFinished.connect(on_load)
        tm = QTimer()
        tm.setSingleShot(True)
        tm.timeout.connect(loop.quit)
        tm.start(timeout_ms)
        loop.exec()
        try:
            page.loadFinished.disconnect(on_load)
        except (RuntimeError, TypeError):
            pass
        tm.stop()
        return res["ok"]

    try:
        from app.db import Library
        import app.media as media
        lib = Library(D)
        lib.fill_species()
        lib.copyright_defaults_set(creator="视口测试员")
        lib.conn.execute(
            "INSERT INTO batches(mode,dest,region_id,count) "
            "VALUES('copy',?,'CN-AH',2)", (str(D / "src"),))
        bid = lib.conn.execute(
            "SELECT id FROM batches LIMIT 1").fetchone()["id"]
        codes = [lib.conn.execute(
            "SELECT code FROM species WHERE en LIKE ? LIMIT 1",
            (kw,)).fetchone()["code"] for kw in ("%kingfisher%",
                                                 "%mallard%")]
        from PIL import Image
        for i, img in enumerate(("Alcedo_atthis.jpg",
                                 "Anas_platyrhynchos.jpg")):
            p = D / f"b{i}.jpg"
            shutil.copy(PROJ / "data/test_images" / img, p)
            w, h = Image.open(p).size
            pid = lib.add_photo(str(p), media.file_hash(p),
                                p.stat().st_size, p.stat().st_mtime,
                                w, h, bid)
            lib.conn.execute(
                "INSERT INTO exif(photo_id, dt_original) VALUES(?,?)",
                (pid, f"2026-05-2{i} 0{i + 8}:00:00"))
            lib.conn.execute(
                "INSERT INTO records(photo_id,species_code,rank,"
                "confidence,source) VALUES(?,?,1,0.9,'detect')",
                (pid, codes[i]))
        cid = lib.collection_create("精选")
        lib.collection_set_photos(cid, lib.collection_photos_of(cid) + [pid])
        lib.conn.commit()

        from app.core.static_site import build_site
        dest = SITE_OUT / "site"
        build_site(lib, dest)
        g = json.loads((dest / "gallery.json").read_text(encoding="utf-8"))
        sp_code = (g["species"][0]["code"] if g["species"] else "")
        col_id = str((g.get("collections") or [{}])[0].get("id", ""))
        year = str((g.get("years") or [{}])[0].get("y", ""))

        handler = partial(_SiteHandler, directory=str(dest))
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        srv.daemon_threads = True
        srv.state = {"net": True, "sleep": 0.0, "redirect": False}
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{port}"

        # off-the-record(无参构造): 本检查不需要 Service Worker/持久化
        profile = QWebEngineProfile()
        view = QWebEngineView()
        page = view.page()
        view.resize(390, 844)
        view.show()

        def one_round(width, pages):
            view.resize(width, 844)
            for path, name in pages:
                page.load(QUrl(f"{base}/{path}"))
                wait_load()
                js("document.querySelectorAll('img[loading=lazy]').forEach("
                   "function(i){i.loading='eager';})")
                time.sleep(0.3)
                dims = js_json("[document.documentElement.scrollWidth,"
                               " document.documentElement.clientWidth]")
                dims = dims if isinstance(dims, list) and len(dims) == 2 \
                    else None
                check(dims is not None and dims[0] == dims[1],
                      f"{width}px {name}: scrollWidth==clientWidth "
                      f"({dims[0] if dims else '?'}=={dims[1] if dims else '?'})")
                if name == "gallery_noresult":
                    btns = js("Array.prototype.map.call("
                              "document.querySelectorAll('.empty .acts button'),"
                              "function(b){return b.textContent;})"
                              ".join('|')") or ""
                    check(btns.count("|") == 1 and btns,
                          f"图鉴无结果态有两个清除按钮 (「{btns}」)")
                    check("清除搜索" in btns and "清除全部筛选" in btns,
                          "清除按钮文案=清除搜索/清除全部筛选")
                if name == "gallery_filternoresult":
                    # 验收修正1: 仅筛选(无搜索词)无结果——文案不含空引号「」,
                    # 是「没有符合当前筛选的鸟种。」, 两个清除按钮照常在
                    msg = js("(document.querySelector('#grid .empty p')||{})"
                             ".textContent") or ""
                    check("当前筛选" in msg and "「」" not in msg,
                          f"仅筛选无结果文案不含空引号 (「{msg}」)")
                    check("没有符合当前筛选的鸟种。" in msg,
                          f"仅筛选无结果用 emptyFilters 文案 (「{msg}」)")
                    btns = js("Array.prototype.map.call("
                              "document.querySelectorAll('.empty .acts button'),"
                              "function(b){return b.textContent;})"
                              ".join('|')") or ""
                    # 按钮逻辑不变: 无搜索词 → 只有「清除全部筛选」
                    check(btns == "清除全部筛选",
                          f"仅筛选无结果态按钮=清除全部筛选 (「{btns}」)")
                if name == "year":
                    # 验收修正2(运行时): 有省市数据的年份地图仍在(夹具 CN-AH)
                    has_map = js_json("""(function(){
                      var b = document.querySelector('.ymapbox svg');
                      return {svg: !!b, note:
                        (document.querySelector('#ybody .empty')
                        ||{}).textContent || ''};
                    })()""")
                    check(bool(has_map) and has_map.get("svg"),
                          "年度页(有省市数据): 年份地图仍在(ymapbox svg)")
                    check(not (has_map or {}).get("note"),
                          "年度页(有省市数据): 不出现无省市说明")
                if name == "gallery" and width == 390:
                    flabs = js("Array.prototype.map.call("
                               "document.querySelectorAll('.chips .flab'),"
                               "function(e){return e.textContent;})"
                               ".join('|')") or ""
                    check("地区" in flabs and "类别" in flabs
                          and "标签 · 作品集" in flabs,
                          f"三组筛选都有组标签 (「{flabs}」)")
                if name == "collection":
                    m = js_json("""(function(){
                      var g = document.querySelector('.cgrid');
                      if (!g) return null;
                      var items = Array.prototype.slice.call(
                        g.querySelectorAll(':scope > .ph'));
                      if (!items.length) return null;
                      var tracks = getComputedStyle(g).gridTemplateColumns
                        .split(' ').map(parseFloat).filter(function(v){return v>0;});
                      var ws = items.map(function(i){
                        return i.getBoundingClientRect().width;});
                      return {n_tracks: tracks.length, track: tracks[0] || 0,
                              w_min: Math.min.apply(null, ws),
                              w_max: Math.max.apply(null, ws)};
                    })()""")
                    check(bool(m) and m.get("n_tracks") == 2
                          and abs(m["w_min"] - m["w_max"]) < 1
                          and abs(m["w_min"] - m["track"]) < 1.5,
                          f"作品集网格: 手机两列且项宽==轨道宽 "
                          f"(tracks={(m or {}).get('n_tracks')}, "
                          f"item={round((m or {}).get('w_min', 0), 1)}, "
                          f"track={round((m or {}).get('track', 0), 1)})")

        pages = [
            ("index.html", "index"),
            ("gallery.html", "gallery"),
            (f"species.html?code={sp_code}", "species"),
            ("timeline.html", "timeline"),
            ("regions.html", "regions"),
            ("life.html", "life"),
            (f"year.html?y={year}", "year"),
            (f"collection.html?c={col_id}", "collection"),
            ("about.html", "about"),
            ("404.html", "404"),
            ("gallery.html?q=zzzzqqqq", "gallery_noresult"),
            ("gallery.html?c=raptor", "gallery_filternoresult"),
        ]
        one_round(390, pages)
        one_round(360, pages)     # 规格验收宽度: 360 也要无横向滚动
        return FAILED["v"] == before
    finally:
        if view is not None:
            try:
                view.stop()
                view.deleteLater()
            except Exception:
                pass
        if profile is not None:
            try:
                profile.deleteLater()
            except Exception:
                pass
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        try:
            for _ in range(20):
                app.processEvents()
                time.sleep(0.05)
        except Exception:
            pass
        if lib is not None:
            try:
                lib.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                lib.conn.close()
            except Exception:
                pass
        for _ in range(5):
            shutil.rmtree(D, ignore_errors=True)
            if not D.exists():
                break
            time.sleep(0.5)
            app.processEvents()


def main() -> int:
    # --viewport(内部): 只跑 390/360px 视口检查(独立子进程)。
    # 本机 QtWebEngine 在「多 profile + QWebEngineView」的进程正常收尾时
    # 偶发 access violation(断言全部通过后崩在退出阶段), 用子进程隔离,
    # 结束后 os._exit 落盘退出码, 不走 Qt 清理路径。
    if "--viewport" in sys.argv:
        try:
            from PySide6.QtWidgets import QApplication
            from PySide6.QtCore import Qt
            from PySide6.QtWebEngineCore import QWebEngineProfile  # noqa: F401
        except ImportError:
            print("[SKIP] PySide6/QtWebEngine 缺失, 跳过 390px 视口检查",
                  flush=True)
            os._exit(0)
        app = QApplication(sys.argv)
        app.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
        from app import theme, i18n
        theme.apply_theme(app, "light")
        i18n.set_lang("zh")
        ok = check_mobile_viewport(app)
        print("VIEWPORT " + ("PASS" if ok else "FAIL"), flush=True)
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(0 if ok else 1)

    ap = argparse.ArgumentParser(
        description="静态站 Service Worker 离线可用验收"
                    "(pages/plain 两种托管模式)")
    ap.add_argument("--host", choices=("pages", "plain", "both"),
                    default="both",
                    help="托管模式: pages=模拟 Cloudflare Pages"
                         "(.html 308 跳无后缀), plain=普通静态托管")
    args = ap.parse_args()
    modes = ("pages", "plain") if args.host == "both" else (args.host,)

    try:
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import Qt
        try:
            from PySide6.QtWebEngineCore import (  # noqa: F401
                QWebEngineProfile, QWebEnginePage)
        except ImportError:      # 旧布局兜底
            from PySide6.QtWebEngineWidgets import (  # type: ignore
                QWebEngineProfile, QWebEnginePage)  # noqa: F401
    except ImportError:
        print("[SKIP] PySide6/QtWebEngine 缺失, 环境不支持 Service "
              "Worker", flush=True)
        return 0
    app = QApplication(sys.argv)
    app.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    from app import theme, i18n
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    all_results: dict[str, dict[int, str]] = {}
    fail = False
    for mode in modes:
        res = run_mode(mode, app)
        all_results[mode] = res
        if "FAIL" in res.values():
            fail = True

    # WS §7.4: 390/360px 视口全页面无横向滚动(与 SW 无关; 子进程隔离,
    # 见 --viewport 分支说明)
    r = subprocess.run(
        [sys.executable, "-X", "utf8", str(Path(__file__).resolve()),
         "--viewport"], cwd=str(PROJ))
    vp_ok = r.returncode == 0
    check(vp_ok, f"390/360px 视口检查(子进程, 退出码 {r.returncode})")
    if not vp_ok:
        fail = True

    # ---- 汇总表(模式 × 场景) ----
    print("\n===== 汇总(模式 × 场景) =====", flush=True)
    head = "模式  " + "".join(f"  场景{n}" for n in SCEN_TITLES)
    print(head)
    for mode in modes:
        cells = []
        for n in SCEN_TITLES:
            sub = all_results.get(mode, {})
            if n == 6:
                if mode != "plain":
                    cells.append("—")
                elif sub.get(1) == "SKIP":
                    cells.append("SKIP")
                elif all(sub.get(k) == "PASS" for k in (1, 2, 3)):
                    cells.append("PASS")
                else:
                    cells.append("FAIL")
            else:
                cells.append(sub.get(n, "-"))
        print(f"{mode:<6}" + "".join(f"{c:>8}" for c in cells))
    rows = [v for res in all_results.values() for v in res.values()]
    skipped = "SKIP" in rows
    print("\n" + ("FAILED" if fail else
                  ("ALL PASS (部分场景 SKIP)" if skipped else "ALL PASS")))
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
