/* BirdTrace 静态站 Service Worker(WP-WEB 16.2 离线缓存)。
   __SW_VERSION__ / __PRECACHE__ 由构建期填: 版本号每次构建不同,
   改版后旧缓存随 activate 清理自然作废。本脚本只在 http(s) 页面注册,
   本地双击打开(file 协议)的预览不会加载。策略:
   · install 预缓存外壳(全部页面 HTML/样式/脚本/数据/图标/manifest)并 skipWaiting();
   · activate 清旧版本缓存并 clients.claim();
   · fetch 只管同源 GET: 页面网络优先(约 30 秒超时)→缓存→已缓存主页;
     样式/脚本/图标/manifest 缓存优先 + 后台更新; 站点图片访问到才缓存,
     上限约 400 张、淘汰最早的; 其余(跨域/非 GET/音视频等)一律不碰。
   托管端注意(Cloudflare Pages): 所有 .html 地址都被 308 到无后缀地址
   (gallery.html → gallery, index.html → /)。导航请求的重定向模式是 manual:
   脚本内 fetch 只拿得到 opaqueredirect, 「已重定向」的响应也不能回给导航
   (浏览器判为网络错误)。所以页面按无后缀地址预缓存, 遇到跳转原样交还浏览器。 */
var VER = "__SW_VERSION__";
var SHELL_CACHE = "bt-shell-" + VER;
var IMG_CACHE = "bt-img-" + VER;
var SHELL = __PRECACHE__;
var IMG_MAX = 400;
var PAGE_TIMEOUT_MS = 30000;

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

/* 缓存里的页面: 只取「未重定向」的响应(已重定向的不能回给导航请求) */
function cachePage(url) {
  return caches.match(url, { ignoreSearch: true }).then(function (hit) {
    return (hit && !hit.redirected) ? hit : null;
  });
}

/* 页面: 网络优先(超时/失败回退) → 缓存(同一地址) → 已缓存主页 */
function fetchPage(req) {
  var nav = req.redirect === "manual";      /* 浏览器导航 / 内嵌框架 */
  return timeoutFetch(req, PAGE_TIMEOUT_MS).then(function (res) {
    if (nav && res && res.type === "opaqueredirect")
      return res;                           /* 托管端跳转 .html → 无后缀: 交还浏览器跟随 */
    if (res && res.ok && !(nav && res.redirected)) {
      cachePut(SHELL_CACHE, req, res.clone());
      return res;
    }
    throw new Error("bad-response");
  }).catch(function () {
    return cachePage(req.url).then(function (hit) {
      return hit || cachePage(self.registration.scope);
    }).then(function (home) {
      return home || Response.error();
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

/* 预缓存一项外壳文件。页面先按无后缀地址取(托管端把 .html 跳转到无后缀
   地址时, 这样拿到的才是能回给导航请求的「未重定向」响应), 取不到再按
   原文件名取(不做跳转的托管端)。两个地址都存一份, 离线时不管访客用的
   哪个地址都命中。 */
function precache(c, name) {
  var clean = name.replace(/index\.html?$/i, "").replace(/\.html?$/i, "");
  var rels = clean === name ? [name] : [clean, name];
  var urls = rels.map(function (r) {
    return new URL(r, self.registration.scope).href;
  });
  function attempt(i) {
    if (i >= urls.length)
      return Promise.reject(new Error("precache " + name));
    return fetch(urls[i], { cache: "reload" }).then(function (res) {
      if (!res.ok || res.redirected)
        throw 0;                            /* 这个地址取不到 → 换下一个 */
      return Promise.all(
        urls.map(function (u) { return c.put(u, res.clone()); }));
    }).catch(function (err) {
      if (err === 0) return attempt(i + 1);
      throw err;
    });
  }
  return attempt(0);
}

self.addEventListener("install", function (e) {
  e.waitUntil(
    caches.open(SHELL_CACHE).then(function (c) {
      return Promise.all(
        SHELL.map(function (n) { return precache(c, n); }))
        .catch(function (err) {             /* 有一项取不到: 整批作废, 下次更新重装 */
          return caches.delete(SHELL_CACHE).then(function () { throw err; });
        });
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
