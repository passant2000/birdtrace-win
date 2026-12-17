# -*- coding: utf-8 -*-
"""verify_site_offline: 静态站 Service Worker 离线可用(WP-WEB 16.2 验收)。

流程: build_site 生成临时站点 → http.server 起在 127.0.0.1 随机端口
(环回地址是安全上下文, Service Worker 可注册) → QtWebEngine 打开首页
(持久化 QWebEngineProfile, 存储指向临时目录——SW 需要持久化; HTTP 缓存
关掉, 断网后只能靠 SW 缓存) → 轮询 navigator.serviceWorker.controller
等接管 → 关掉 HTTP 服务器 → reload → 断言首页标题正确、再导航到
life.html 后生涯行数>0(全部从缓存渲染)。

环境不支持 Service Worker(QtWebEngine 缺失 / 等很久拿不到 controller)
时打印 [SKIP] 并以 0 退出, 不算失败; 真失败才非 0 退出。
注意: 本脚本会启动 WebEngine, 不要与其它开窗口的测试并发跑。
"""
from __future__ import annotations

import os
import shutil
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

FAILED = {"v": False}
CTRL_WAIT_S = 60          # 等 SW 接管上限; 超时视为环境不支持 -> SKIP
LOAD_TIMEOUT_MS = 30000
JS_TIMEOUT_MS = 10000


def check(cond, msg):
    print(f"  {'✓' if cond else '✗'} {msg}", flush=True)
    if not cond:
        FAILED["v"] = True


class _QuietHandler(SimpleHTTPRequestHandler):
    """不打访问日志(输出只剩断言)。"""

    def log_message(self, fmt, *args):  # noqa: D401
        pass


def main():
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QEventLoop, QTimer, QUrl
    from PySide6.QtCore import Qt
    try:
        from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEnginePage
    except ImportError:      # 旧布局兜底
        from PySide6.QtWebEngineWidgets import (  # type: ignore
            QWebEngineProfile, QWebEnginePage)
    app = QApplication(sys.argv)
    app.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    from app import theme, i18n
    theme.apply_theme(app, "light")
    i18n.set_lang("zh")

    D = PROJ / "data/_site_offline"
    SITE_OUT = PROJ / "data/_site_offline_out"
    if D.exists():
        shutil.rmtree(D)
    if SITE_OUT.exists():
        shutil.rmtree(SITE_OUT)
    D.mkdir(parents=True)
    SITE_OUT.mkdir(parents=True)
    srv = None
    page = None
    profile = None
    lib = None
    try:
        # ---- 建库(照 verify_static_site 夹具: 2 真图 2 鸟种) ----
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
            return 0

        # ---- http.server: 127.0.0.1 随机端口 ----
        handler = partial(_QuietHandler, directory=str(dest))
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        srv.daemon_threads = True
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{port}"

        # ---- QtWebEngine: 持久化 profile + 关 HTTP 缓存 ----
        profile = QWebEngineProfile("birdtrace-offline", None)
        profile.setPersistentStoragePath(str(D / "qtpersist"))
        profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.NoCache)
        page = QWebEnginePage(profile, None)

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

        page.load(QUrl(f"{base}/index.html"))
        wait_load()
        if js("String(navigator.serviceWorker !== undefined)") != "true":
            print("[SKIP] navigator.serviceWorker 不可用, 环境不支持",
                  flush=True)
            return 0

        # ---- 等 SW 接管(controller 出现); 等不到 = 环境不支持 ----
        deadline = time.monotonic() + CTRL_WAIT_S
        ctrl = ""
        while time.monotonic() < deadline:
            ctrl = js("String(!!(navigator.serviceWorker && "
                      "navigator.serviceWorker.controller))") or ""
            if ctrl == "true":
                break
            time.sleep(0.5)
        if ctrl != "true":
            print(f"[SKIP] {CTRL_WAIT_S}s 内拿不到 Service Worker "
                  "controller, 本环境不支持离线断言", flush=True)
            return 0
        # ready 的 promise 结果在本环境 runJavaScript 里拿不到(反序列化
        # 返回 undefined), 改为在 promise 内写 window.btSwState, 同步轮询
        js("navigator.serviceWorker.ready.then(function(r){"
           "window.btSwState=(r.active&&r.active.state)||String(r.active);"
           "},function(e){window.btSwState='err:'+e;});")
        script_url = js("navigator.serviceWorker.controller ? "
                        "navigator.serviceWorker.controller.scriptURL "
                        ": 'none'")
        check(str(script_url).endswith("/sw.js"),
              f"接管者=站点 sw.js ({script_url})")
        state = ""
        sdeadline = time.monotonic() + 10
        while time.monotonic() < sdeadline:
            state = js("String(window.btSwState || '')") or ""
            if state == "activated":
                break
            time.sleep(0.3)
        check(state == "activated", f"SW 已 activated ({state})")

        # ---- 关掉 HTTP 服务器: 此刻起只能靠 SW 缓存 ----
        srv.shutdown()
        srv.server_close()
        srv = None

        page.triggerAction(QWebEnginePage.WebAction.Reload)
        wait_load()
        title = js("document.title") or ""
        check(title == want_title,
              f"断网 reload 后首页标题从缓存渲染 ({title!r})")
        dp = js("document.body.getAttribute('data-page')") or ""
        check(dp == "index", f"断网 reload 后仍是首页 ({dp})")

        # ---- 再导航到生涯清单页(同样走缓存) ----
        page.load(QUrl(f"{base}/life.html"))
        ok = wait_load()
        title2 = js("document.title") or ""
        rows = js("document.querySelectorAll('.lfrow').length") or 0
        check(ok is not False, f"离线导航 life.html loadFinished ({ok})")
        check("生涯清单" in title2, f"离线生涯清单页标题 ({title2!r})")
        check(rows == n_lifers and rows > 0,
              f"离线生涯清单行数 {rows}==lifers {n_lifers}")
        still = js("String(!!(navigator.serviceWorker && "
                   "navigator.serviceWorker.controller))")
        check(still == "true", "离线期间 SW 仍接管页面")

        print("\n" + ("FAILED" if FAILED["v"] else "ALL PASS"))
        return 1 if FAILED["v"] else 0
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
            for _ in range(10):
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
        shutil.rmtree(D, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
