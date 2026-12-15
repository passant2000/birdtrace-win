/* BirdTrace 静态站 Service Worker(WP-WEB 16.2 离线缓存)。
   __SW_VERSION__ / __PRECACHE__ 由构建期填: 版本号每次构建不同,
   改版后旧缓存随 activate 清理自然作废。本脚本只在 http(s) 页面注册,
   本地双击打开(file 协议)的预览不会加载。策略:
   · install 预缓存外壳(全部页面 HTML/样式/脚本/数据/图标/manifest)并 skipWaiting();
   · activate 清旧版本缓存并 clients.claim();
   · fetch 只管同源 GET: 页面网络优先(约 4 秒超时)→缓存→已缓存主页;
     样式/脚本/图标/manifest 缓存优先 + 后台更新; 站点图片访问到才缓存,
     上限约 400 张、淘汰最早的; 其余(跨域/非 GET/音视频等)一律不碰。 */
var VER = "__SW_VERSION__";
var SHELL_CACHE = "bt-shell-" + VER;
var IMG_CACHE = "bt-img-" + VER;
var SHELL = __PRECACHE__;
var IMG_MAX = 400;
var PAGE_TIMEOUT_MS = 4000;

function timeoutFetch(req, ms) {
  return new Promise(function (resolve, reject) {
    var done = false;
    var timer = setTimeout(function () {
      if (!done) { done = true; reject(new Error("timeout")); }
    }, ms);
    fetch(req).then(function (res) {
      if (!done) { done = true; clearTimeout(timer); resolve(res); }
    }, function (err) {
      if (!done) { done = true; clearTimeout(timer); reject(err); }
    });
  });
}

function cachePut(cacheName, req, res) {
  return caches.open(cacheName).then(function (c) {
    return c.put(req, res);
  });
}

/* 页面: 网络优先(超时/失败回退) → 缓存 → 已缓存主页 */
function fetchPage(req) {
  return timeoutFetch(req, PAGE_TIMEOUT_MS).then(function (res) {
    if (res && res.ok) {
      cachePut(SHELL_CACHE, req, res.clone());
      return res;
    }
    throw new Error("bad-response");
  }).catch(function () {
    return caches.match(req, { ignoreSearch: true }).then(function (hit) {
      if (hit) return hit;
      return caches.match("index.html", { ignoreSearch: true })
        .then(function (home) { return home || Response.error(); });
    });
  });
}

/* 样式/脚本/图标/manifest: 缓存优先, 命中的同时后台更新 */
function fetchStatic(req) {
  return caches.match(req).then(function (hit) {
    var net = fetch(req).then(function (res) {
      if (res && res.ok) cachePut(SHELL_CACHE, req, res.clone());
      return res;
    }).catch(function () { return hit || Response.error(); });
    return hit || net;
  });
}

/* 站点图片: 访问到才缓存, 不预缓存; 超上限淘汰最早的 */
function fetchImage(req) {
  return caches.match(req).then(function (hit) {
    if (hit) return hit;
    return fetch(req).then(function (res) {
      if (res && res.ok) {
        var cp = res.clone();
        caches.open(IMG_CACHE).then(function (c) {
          c.put(req, cp).then(function () {
            c.keys().then(function (keys) {
              var excess = keys.length - IMG_MAX;
              for (var i = 0; i < excess; i++) c.delete(keys[i]);
            });
          });
        });
      }
      return res;
    }).catch(function () { return Response.error(); });
  });
}

self.addEventListener("install", function (e) {
  e.waitUntil(
    caches.open(SHELL_CACHE).then(function (c) {
      return c.addAll(SHELL);
    }).then(function () { return self.skipWaiting(); }));
});

self.addEventListener("activate", function (e) {
  e.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.map(function (k) {
        return (k === SHELL_CACHE || k === IMG_CACHE)
          ? null : caches.delete(k);
      }));
    }).then(function () { return self.clients.claim(); }));
});

self.addEventListener("fetch", function (e) {
  var req = e.request;
  if (req.method !== "GET") return;
  var url = new URL(req.url);
  if (url.origin !== location.origin) return;
  var p = url.pathname;
  var isPage = req.mode === "navigate" || /\.html?$/i.test(p) ||
    /\/$/.test(p);
  var isSiteImg = /(^|\/)images\//.test(p) && /\.webp$/i.test(p);
  var isStatic = /\.(css|js|json|png|ico|webmanifest)$/i.test(p);
  if (isPage) e.respondWith(fetchPage(req));
  else if (isSiteImg) e.respondWith(fetchImage(req));
  else if (isStatic) e.respondWith(fetchStatic(req));
  /* 其余请求(音视频/字体/未知)一律不拦截 */
});
