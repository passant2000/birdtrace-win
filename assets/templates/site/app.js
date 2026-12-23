/* BirdTrace 静态图库站 · 前端(无框架, 静态站v2)
   数据: gallery.js 注入 window.G / window.L(双语)。
   双语切换/灯箱/筛选(年·类·拼音·排序·
   URL)/详情增强(学名·IUCN·稀有度·更多·上下鸟种)/年度页/作品集页。 */
(function () {
  "use strict";
  var G = window.G || { meta: {}, species: [], months: [], days: [],
    years: [], regions: [], tags: [], collections: [], about: {},
    photos_by_h: {} };
  var L = window.L || {};
  var lang = "zh";
  try {
    lang = localStorage.getItem("bt-lang")
      || (navigator.language &&
          navigator.language.toLowerCase().indexOf("zh") === 0
          ? "zh" : "en") || "zh";
  } catch (e) {}
  if (!L[lang]) lang = "zh";
  var T = L[lang] || {};
  var MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  function esc(s) {
    return (s == null ? "" : String(s)).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;",
        "'": "&#39;" }[c];
    });
  }
  function img(h, size) {
    return "images/" + encodeURIComponent(String(h == null ? "" : h)) +
      "." + encodeURIComponent(String(size)) + ".webp";
  }
  function speciesUrl(code) {
    return "species.html?code=" + encodeURIComponent(String(code == null ? "" : code))
      .replace(/'/g, "%27");
  }
  window.imgErr = function (im) {
    im.classList.add("missing");
    if (im.parentElement) im.parentElement.classList.add("miss");
  };
  function phImg(h, size, alt, extra) {
    return '<img loading="lazy" decoding="async" src="' + img(h, size) +
      '"' + (extra || "") + ' alt="' + esc(alt) +
      '" onerror="imgErr(this)">';
  }
  function spName(cn, en) {
    var main = lang === "zh" ? (cn || en || "") : (en || cn || "");
    var sub = lang === "zh" ? (en || "") : (cn || "");
    if (sub === main) sub = "";
    return { main: main, sub: sub };
  }
  function tierName(tier) {
    var map = {
      "常见": T.tierCommon,
      "较常见": T.tierFairly,
      "不常见": T.tierUncommon,
      "稀有": T.tierRare,
      "罕见": T.tierVagrant
    };
    return map[tier] || tier || "";
  }
  function regionName(disp) {
    var d = L["regions_" + lang] || {};
    return d[disp] || disp || "";
  }
  function bigSrc(h) {
    /* WP-M M4 + WS-15(W-S3): 每张上站照片都有 1920 大图; 灯箱按视口宽×
       像素比选档——不大于 1280 且该照片确有 1280 档(photos_by_h.big=1,
       即鸟种详情大图/hero 显示档)时取 1280, 其余一律 1920(全量灯箱档,
       不存在 404 风险)。不改图片档位与上传协议。 */
    try {
      var need = (window.innerWidth || 0) * (window.devicePixelRatio || 1);
      var m = (G.photos_by_h || {})[h];
      if (need > 0 && need <= 1280 && m && m.big) return img(h, 1280);
    } catch (e) {}
    return img(h, 1920);
  }
  function cardSrcset(h) {
    return 'srcset="' + img(h, 256) + ' 256w, ' + img(h, 640) +
      ' 640w" sizes="(max-width:767px) 50vw, (max-width:1023px) 33vw, 240px"';
  }

  /* ---------- 卡片 ---------- */
  function card(s) {
    var nm = spName(s.cn, s.en);
    var regs = s.regions || [];
    var sub;
    if (F.r && s.rc && s.rc[F.r] != null) {
      sub = [s.rc[F.r] + " " + (T.unit || "")];
      sub.push(regionName(F.r) +
        (regs.length > 1 ? "+" + (regs.length - 1) : ""));
    } else {
      sub = [s.count + " " + (T.unit || "")];
      if (regs.length) {
        sub.push(regionName(regs[0]) +
          (regs.length > 1 ? "+" + (regs.length - 1) : ""));
      }
    }
    var best = s.best || "";
    var hasPublic = !!(s.photos && s.photos.length);
    var phHtml = best
      ? '<div class="ph"><img loading="lazy" decoding="async" src="' +
        img(best, 256) + '" ' + (hasPublic ? cardSrcset(best) + " " : "") +
        'alt="' + esc(nm.main) + '" onerror="imgErr(this)"></div>'
      : '<div class="ph nophoto" aria-hidden="true"></div>';
    return '<a class="card" href="' + speciesUrl(s.code) +
      (F.r ? "&r=" + encodeURIComponent(F.r) : "") + '">' +
      phHtml +
      '<div class="cap"><div class="cn">' + esc(nm.main) + "</div>" +
      (nm.sub ? '<div class="en">' + esc(nm.sub) + "</div>" : "") +
      '<div class="n">' + esc(sub.join(" · ")) + "</div></div></a>";
  }

  /* ---------- 灯箱(规格§六.4) ---------- */
  var lb = { el: null, list: [], idx: 0, scale: 1, from: null };
  function lbInfo(h) {
    var m = (G.photos_by_h || {})[h] || {};
    var meta = [];
    if (m.d) meta.push(m.d);
    if (m.region) meta.push(regionName(m.region));
    var ex = m.ex || {};
    var cam = [];
    if (ex.body) cam.push(ex.body);
    if (ex.lens) cam.push(ex.lens);
    if (cam.length) meta.push(cam.join(" "));
    var ev = [];
    if (ex.f) ev.push("f/" + ex.f);
    if (ex.t) ev.push(ex.t + "s");
    if (ex.iso) ev.push("ISO" + ex.iso);
    if (ex.fl) ev.push(ex.fl + "mm");
    if (ev.length) meta.push(ev.join(" "));
    return meta.join(" · ");
  }
  function lbRender() {
    var it = lb.list[lb.idx];
    if (!it) return;
    var im = lb.el.querySelector(".lb-img");
    im.style.transform = "scale(1)";
    im.src = bigSrc(it.h);
    im.alt = it.cn || "";
    var nameEl = lb.el.querySelector(".lb-name");
    var main = lang === "zh" ? (it.cn || it.en || "")
                             : (it.en || it.cn || "");
    var sub = lang === "zh" ? (it.en || "") : (it.cn || "");
    nameEl.innerHTML = esc(main) +
      (sub ? '<small>' + esc(sub) + "</small>" : "");
    lb.el.querySelector(".lb-meta").textContent = lbInfo(it.h);
    lb.el.querySelector(".lb-count").textContent =
      (lb.idx + 1) + " / " + lb.list.length;
    try {
      var u = new URLSearchParams(location.search);
      if (it.code) u.set("code", it.code);
      u.set("p", it.h);
      history.replaceState(null, "", "?" + u.toString() + (location.hash || ""));
    } catch (e) {}
  }
  function lbOpen(list, idx) {
    lb.list = list;
    lb.idx = Math.max(0, Math.min(idx, list.length - 1));
    lb.from = document.activeElement;
    lb.el.hidden = false;
    lb.el.querySelector(".lb-close").focus();
    lbRender();
  }
  function lbClose() {
    lb.el.hidden = true;
    if (lb.from && lb.from.focus) lb.from.focus();
    try {
      var u = new URLSearchParams(location.search);
      u.delete("p");
      var qs = u.toString();
      history.replaceState(null, "",
        (qs ? "?" + qs : location.pathname) + (location.hash || ""));
    } catch (e) {}
  }
  function lbMove(d) {
    if (!lb.list.length) return;
    lb.idx = (lb.idx + d + lb.list.length) % lb.list.length;
    lbRender();
  }
  function nodesToLbList(nodes) {
    return nodes.map(function (n) {
      var h = n.getAttribute("data-h");
      var m = (G.photos_by_h || {})[h] || {};
      return { h: h, cn: m.cn || n.getAttribute("alt") || "",
               en: m.en || "", code: m.code || "" };
    });
  }
  function lbInit() {
    var host = document.createElement("div");
    host.id = "lb";
    host.className = "lb";
    host.hidden = true;
    /* WS-16(W-A1): 灯箱是对话框, 焦点困在内部, Tab 不落到背景页;
       验收修正: aria-label 随站点语言(不再写死英文) */
    host.setAttribute("role", "dialog");
    host.setAttribute("aria-modal", "true");
    host.setAttribute("aria-label", T.lightbox || "Lightbox");
    host.innerHTML =
      '<div class="lb-stage"><img class="lb-img" alt=""></div>' +
      '<button class="lb-close" aria-label="Close">✕</button>' +
      '<button class="lb-prev" aria-label="‹">‹</button>' +
      '<button class="lb-next" aria-label="›">›</button>' +
      '<div class="lb-bar"><div class="lb-name"></div>' +
      '<div class="lb-meta"></div></div><div class="lb-count"></div>';
    document.body.appendChild(host);
    lb.el = host;
    var stage = host.querySelector(".lb-stage");
    host.querySelector(".lb-close").addEventListener("click", lbClose);
    host.querySelector(".lb-prev").addEventListener("click",
      function () { lbMove(-1); });
    host.querySelector(".lb-next").addEventListener("click",
      function () { lbMove(1); });
    host.addEventListener("click", function (e) {
      if (e.target === host || e.target === stage) lbClose();
    });
    document.addEventListener("keydown", function (e) {
      if (lb.el.hidden) return;
      if (e.key === "ArrowLeft") lbMove(-1);
      else if (e.key === "ArrowRight") lbMove(1);
      else if (e.key === "Escape") lbClose();
      else if (e.key === "Tab") {
        /* 焦点陷阱: 只在灯箱自己的按钮间循环(隐藏的 prev/next 已 display:none) */
        var btns = Array.prototype.filter.call(
          host.querySelectorAll("button"),
          function (b) { return b.offsetParent !== null; });
        if (!btns.length) return;
        var first = btns[0], last = btns[btns.length - 1];
        var cur = document.activeElement;
        if (!host.contains(cur)) {
          first.focus();
          e.preventDefault();
        } else if (e.shiftKey && cur === first) {
          last.focus();
          e.preventDefault();
        } else if (!e.shiftKey && cur === last) {
          first.focus();
          e.preventDefault();
        }
      }
    });
    var tx = null, pinch0 = 0;
    host.addEventListener("touchstart", function (e) {
      if (e.touches.length === 1) tx = e.touches[0].clientX;
      else if (e.touches.length === 2) {
        pinch0 = Math.hypot(
          e.touches[0].clientX - e.touches[1].clientX,
          e.touches[0].clientY - e.touches[1].clientY);
      }
    }, { passive: true });
    host.addEventListener("touchmove", function (e) {
      if (e.touches.length === 2 && pinch0 > 0) {
        var d = Math.hypot(
          e.touches[0].clientX - e.touches[1].clientX,
          e.touches[0].clientY - e.touches[1].clientY);
        var s = Math.max(1, Math.min(3, d / pinch0));
        lb.el.querySelector(".lb-img").style.transform = "scale(" + s + ")";
      }
    }, { passive: true });
    host.addEventListener("touchend", function (e) {
      var im = lb.el.querySelector(".lb-img");
      im.style.transform = "scale(1)";
      if (tx !== null && e.changedTouches.length === 1) {
        var dx = e.changedTouches[0].clientX - tx;
        if (Math.abs(dx) > 40) lbMove(dx > 0 ? -1 : 1);
      }
      tx = null; pinch0 = 0;
    }, { passive: true });
    window.addEventListener("popstate", function () {
      if (!lb.el.hidden) lbClose();
    });
    // 统一委托: [data-h] 可点开灯箱; 列表 = 最近 [data-list] 容器内全部
    document.addEventListener("click", function (e) {
      var t = e.target.closest("[data-h]");
      if (!t || t.tagName === "A") return;
      var nodes;
      var idx = 0;
      if (t.classList.contains("big")) {
        var rel = document.getElementById("relgrid");
        nodes = rel ? Array.prototype.slice.call(rel.querySelectorAll("[data-h]"))
          : [t];
        var bh = t.getAttribute("data-h");
        idx = -1;
        for (var j = 0; j < nodes.length; j++) {
          if (nodes[j].getAttribute("data-h") === bh) { idx = j; break; }
        }
        if (idx < 0) {
          nodes.unshift(t);
          idx = 0;
        }
      } else {
        var box = t.closest("[data-list]");
        nodes = Array.prototype.slice.call(
          (box || document).querySelectorAll("[data-h]"));
        for (var i = 0; i < nodes.length; i++) {
          if (nodes[i] === t) { idx = i; break; }
        }
      }
      lbOpen(nodesToLbList(nodes), idx);
    });
  }
  function lbDeepLink(list) {
    if (!list.length) return;
    var p = "";
    try { p = new URLSearchParams(location.search).get("p") || ""; }
    catch (e) {}
    if (!p) return;
    for (var i = 0; i < list.length; i++) {
      if (list[i].h === p) { lbOpen(list, i); return; }
    }
  }
  function lbDeepLinkDom() {
    if (!lb.el || !lb.el.hidden) return;
    var p = "";
    try { p = new URLSearchParams(location.search).get("p") || ""; }
    catch (e) {}
    if (!p) return;
    var all = document.querySelectorAll("[data-h]");
    var target = null;
    for (var i = 0; i < all.length; i++) {
      if (all[i].tagName !== "A" && all[i].getAttribute("data-h") === p) {
        target = all[i];
        break;
      }
    }
    if (!target) return;
    var box = target.closest("[data-list]");
    var nodes = Array.prototype.slice.call(
      (box || document).querySelectorAll("[data-h]")).filter(function (n) {
      return n.tagName !== "A";
    });
    var idx = 0;
    for (var j = 0; j < nodes.length; j++) {
      if (nodes[j] === target) { idx = j; break; }
    }
    lbOpen(nodesToLbList(nodes), idx);
  }

  /* ---------- 图鉴: 筛选(年/类/地区/拼音/排序, URL 状态) ---------- */
  var F = { r: "", y: "", c: "", q: "", sort: "best", tag: "" };
  function flab(text, key) {
    /* WS-3(W-V3): 筛选组标签(地区/年份/类别/标签·作品集) */
    return '<span class="flab"' +
      (key ? ' data-i18n="' + key + '"' : "") + ">" + esc(text) + "</span>";
  }
  function hasFilters() {
    return !!(F.r || F.y || F.c || F.q);
  }
  function syncClearFilter(forceOff) {
    /* WS-3③: 有筛选生效时, 计数旁出现「清除筛选」; 标签视图无筛选语义 */
    var n = document.getElementById("count");
    if (!n) return null;
    var cf = document.getElementById("clearfilter");
    var want = !forceOff && hasFilters();
    if (want && !cf) {
      cf = document.createElement("button");
      cf.type = "button";
      cf.id = "clearfilter";
      cf.className = "chip cfilt";
      cf.textContent = T.clearFilter || "";
      n.parentNode.insertBefore(cf, n.nextSibling);
    } else if (!want && cf) {
      cf.parentNode.removeChild(cf);
      cf = null;
    }
    return cf;
  }
  function initF() {
    try {
      var u = new URLSearchParams(location.search);
      F.r = u.get("r") || "";
      F.y = u.get("y") || "";
      F.c = u.get("c") || "";
      F.q = u.get("q") || "";
      F.tag = u.get("tag") || "";
      var s = u.get("sort");
      if (s === "most" || s === "new") F.sort = s;
    } catch (e) {}
  }
  function matchQ(s) {
    if (!F.q) return true;
    var hay = [s.cn, s.en, s.code, s.py, s.ini].map(function (x) {
      return (x || "").toLowerCase().replace(/\s+/g, "");
    }).join("|");
    var raw = F.q.toLowerCase().trim();
    if (!raw) return true;
    if (hay.indexOf(raw.replace(/\s+/g, "")) >= 0) return true;
    var parts = raw.split(/\s+/);
    if (parts.length > 1) {
      for (var i = 0; i < parts.length; i++) {
        if (hay.indexOf(parts[i]) < 0) return false;
      }
      return true;
    }
    return false;
  }
  function renderGallery() {
    var host = document.getElementById("grid");
    if (!host) return;
    initF();
    var q0 = document.getElementById("q");
    if (q0 && F.q) q0.value = F.q;
    function clearTag() {
      if (!F.tag) return;
      F.tag = "";
      var g0 = document.getElementById("gchips");
      if (g0) {
        Array.prototype.forEach.call(g0.querySelectorAll(".chip"), function (c) {
          c.classList.remove("on");
        });
      }
    }
    var chips = document.getElementById("chips");
    if (chips && !chips.dataset.ready) {
      chips.dataset.ready = "1";
      var regions = [];
      G.species.forEach(function (s) {
        (s.regions || []).forEach(function (r) {
          if (regions.indexOf(r) < 0) regions.push(r);
        });
      });
      var html = flab(T.region || "", "region") +
        '<button class="chip' + (F.r ? "" : " on") +
        '" data-r="">' + esc(T.all || "") + "</button>";
      regions.forEach(function (r) {
        html += '<button class="chip' + (F.r === r ? " on" : "") +
          '" data-r="' + esc(r) + '">' + esc(regionName(r)) + "</button>";
      });
      chips.innerHTML = html;
      chips.addEventListener("click", function (e) {
        var b = e.target.closest(".chip");
        if (!b) return;
        clearTag();
        F.r = b.getAttribute("data-r") || "";
        Array.prototype.forEach.call(chips.children, function (c) {
          c.classList.toggle("on", c === b);
        });
        paint();
      });
    }
    var ych = document.getElementById("ychips");
    if (ych && !ych.dataset.ready) {
      ych.dataset.ready = "1";
      var ys = (G.meta && G.meta.year_list) || [];
      if (ys.length > 1) {
        var yh = flab(T.years || "", "years") +
          '<button class="chip' + (F.y ? "" : " on") +
          '" data-y="">' + esc(T.all || "") + "</button>";
        ys.forEach(function (y) {
          yh += '<button class="chip' + (F.y === y ? " on" : "") +
            '" data-y="' + esc(y) + '">' + esc(y) + "</button>";
        });
        ych.innerHTML = yh;
        ych.addEventListener("click", function (e) {
          var b = e.target.closest(".chip");
          if (!b) return;
          clearTag();
          F.y = b.getAttribute("data-y") || "";
          Array.prototype.forEach.call(ych.children, function (c) {
            c.classList.toggle("on", c === b);
          });
          paint();
        });
      } else { ych.style.display = "none"; }
    }
    var cch = document.getElementById("cchips");
    if (cch && !cch.dataset.ready) {
      cch.dataset.ready = "1";
      var cats = [["", T.all || ""], ["raptor", T.catRaptor || ""],
        ["waterbird", T.catWater || ""], ["other", T.catOther || ""]];
      cch.innerHTML = flab(T.fCategory || "", "fCategory") + cats.map(function (c) {
        return '<button class="chip' + (F.c === c[0] ? " on" : "") +
          '" data-c="' + c[0] + '">' + esc(c[1]) + "</button>";
      }).join("");
      cch.addEventListener("click", function (e) {
        var b = e.target.closest(".chip");
        if (!b) return;
        clearTag();
        F.c = b.getAttribute("data-c") || "";
        Array.prototype.forEach.call(cch.children, function (c) {
          c.classList.toggle("on", c === b);
        });
        paint();
      });
    }
    var gch = document.getElementById("gchips");
    if (gch && !gch.dataset.ready) {
      gch.dataset.ready = "1";
      var groups = [];
      (G.tags || []).forEach(function (t) {
        groups.push({ href: "gallery.html?tag=" +
          encodeURIComponent(t.name), label: t.name,
          n: t.photos ? t.photos.length : (t.n || 0),
          on: F.tag === t.name });
      });
      (G.collections || []).forEach(function (c) {
        groups.push({ href: "collection.html?c=" + encodeURIComponent(String(c.id == null ? "" : c.id)),
          label: c.name, n: c.photos ? c.photos.length : (c.n || 0),
          on: false });
      });
      if (groups.length) {
        gch.innerHTML = flab(T.groups || "", "groups") +
          groups.map(function (g) {
            return '<a class="chip' + (g.on ? " on" : "") + '" href="' +
              esc(g.href) + '">' + esc(g.label) + " · " + g.n + "</a>";
          }).join("");
      } else { gch.style.display = "none"; }
    }
    var q = document.getElementById("q");
    if (q && !q.dataset.ready) {
      q.dataset.ready = "1";
      q.addEventListener("input", function () {
        clearTag();
        F.q = (q.value || "").trim();
        paint();
      });
    }
    var sort = document.getElementById("sort");
    if (sort && !sort.dataset.ready) {
      sort.dataset.ready = "1";
      sort.value = F.sort;
      sort.addEventListener("change", function () {
        clearTag();
        F.sort = sort.value;
        paint();
      });
    }
    paint();

    /* WS-3: 空态按钮(清除搜索 / 清除全部筛选)用事件委托, 重绘后仍有效 */
    host.addEventListener("click", function (e) {
      var cq = e.target.closest("#clearq");
      var ca = e.target.closest("#clearall");
      if (!cq && !ca) return;
      if (cq) {
        F.q = "";
        var q0 = document.getElementById("q");
        if (q0) q0.value = "";
      } else {
        F.r = F.y = F.c = F.q = "";
        var q1 = document.getElementById("q");
        if (q1) q1.value = "";
        ["chips", "ychips", "cchips"].forEach(function (id) {
          var g = document.getElementById(id);
          if (!g) return;
          Array.prototype.forEach.call(g.querySelectorAll(".chip"),
            function (c, i) {
              c.classList.toggle("on",
                i === 0);   /* 每组第一项是「全部」 */
            });
        });
      }
      paint();
    });

    function paint() {
      var tagBar = document.getElementById("tagbar");
      var n = document.getElementById("count");
      if (F.tag) {
        syncClearFilter(true);
        if (!tagBar) {
          tagBar = document.createElement("div");
          tagBar.id = "tagbar";
          tagBar.className = "chips";
          host.parentNode.insertBefore(tagBar, host);
        }
        var prefix = T.tagPrefix || "";
        var clearTxt = T.backGallery || "";
        tagBar.innerHTML =
          '<span style="font-size:var(--f-s);font-weight:600">' +
          esc(prefix + F.tag) + '</span>' +
          '<a class="chip" href="gallery.html">‹ ' + esc(clearTxt) + "</a>";
        var tagObj = null;
        (G.tags || []).forEach(function (t) {
          if (t.name === F.tag) tagObj = t;
        });
        var ps = (tagObj && tagObj.photos) || [];
        host.innerHTML = ps.length ? ps.map(function (p) {
          var pm = (G.photos_by_h || {})[p.h] || {};
          var nm = spName(p.cn || pm.cn, pm.en);
          var inner = '<div class="ph">' + phImg(p.h, 256, nm.main) +
            '</div><div class="cap"><div class="cn">' + esc(nm.main) +
            "</div>" + (nm.sub ? '<div class="en">' + esc(nm.sub) +
            "</div>" : "") + "</div>";
          return p.code
            ? '<a class="card" href="' + speciesUrl(p.code) + '">' + inner +
              "</a>"
            : '<div class="card">' + inner + "</div>";
        }).join("") : '<div class="empty">' + esc(T.emptySearch || "") +
          "</div>";
        if (n) n.textContent = ps.length + " " + (T.unit || "");
        try {
          var tu = new URLSearchParams();
          tu.set("tag", F.tag);
          history.replaceState(null, "", "?" + tu.toString());
        } catch (e) {}
        return;
      }
      if (tagBar) tagBar.remove();
      var list = G.species.filter(function (s) {
        if (F.r && (s.regions || []).indexOf(F.r) < 0) return false;
        if (F.y && (s.first || "").slice(0, 4) !== F.y) return false;
        if (F.c && s.cat !== F.c) return false;
        return matchQ(s);
      });
      if (F.sort === "most") {
        list = list.slice().sort(function (a, b) { return b.count - a.count; });
      } else if (F.sort === "new") {
        list = list.slice().sort(function (a, b) {
          return (b.first || "").localeCompare(a.first || "");
        });
      }
      var emptyMsg;
      if (!G.species.length) {
        emptyMsg = T.emptySpecies || "";
      } else if (F.q) {
        /* 有搜索词: 报出搜索词本身 */
        emptyMsg = (T.emptySearchFmt || T.emptySearch || "")
          .replace("{q}", F.q);
      } else {
        /* 仅筛选无结果(验收修正): 空引号「」不出现 */
        emptyMsg = T.emptyFilters || "";
      }
      var emptyHtml = '<div class="empty"><p>' + esc(emptyMsg) + "</p>";
      if (G.species.length) {
        /* WS-3(W-B3): 无结果空态给操作出口——清除搜索 / 清除全部筛选 */
        emptyHtml += '<div class="acts">' +
          (F.q ? '<button type="button" class="chip" id="clearq">' +
                 esc(T.clearSearch || "") + "</button>" : "") +
          '<button type="button" class="chip" id="clearall">' +
          esc(T.clearFilters || "") + "</button></div>";
      }
      emptyHtml += "</div>";
      host.innerHTML = list.length ? list.map(card).join("") : emptyHtml;
      syncClearFilter();
      if (n) {
        n.textContent = list.length + " / " + G.species.length + " " +
          (T.species || "");
      }
      try {
        var u = new URLSearchParams();
        if (F.r) u.set("r", F.r);
        if (F.y) u.set("y", F.y);
        if (F.c) u.set("c", F.c);
        if (F.q) u.set("q", F.q);
        if (F.sort && F.sort !== "best") u.set("sort", F.sort);
        history.replaceState(null, "", u.toString() ? "?" + u.toString()
          : location.pathname);
      } catch (e) {}
    }
  }

  /* ---------- 详情(学名/科目/IUCN/稀有度/更多/上下鸟种) ---------- */
  function iucnHtml(code) {
    if (!code || code === "LC") return "";
    var zh = { NT: "近危", VU: "易危", EN: "濒危", CR: "极危" };
    var lab = (lang === "zh" ? (zh[code] || "") + " " + code : code)
      || code;
    return '<span class="iucn iucn-' + esc(code) + '" style="--iucn:' +
      ({ NT: "#B7791F", VU: "#C05621", EN: "#C53030", CR: "#7B1E1E" }[code]
       || "#888") + '">' + esc(lab) + "</span>";
  }
  function renderDetail() {
    var host = document.getElementById("detail");
    if (!host) return;
    var u = new URLSearchParams(location.search);
    var code = u.get("code") || "";
    var idx = -1;
    for (var i = 0; i < G.species.length; i++) {
      if (G.species[i].code === code) { idx = i; break; }
    }
    if (idx < 0) {
      host.innerHTML = '<div class="empty">' + esc(T.emptySpecies || "") +
        "</div>";
      return;
    }
    var s = G.species[idx];
    var nm = spName(s.cn, s.en);
    var st = G.meta.site_title || "BirdTrace";
    document.title = nm.main + " · " + st;
    var prev = idx > 0 ? G.species[idx - 1] : null;
    var next = idx < G.species.length - 1 ? G.species[idx + 1] : null;
    var pn = '<span class="pn">' +
      (prev ? '<a href="' + speciesUrl(prev.code) + '">‹ ' +
        esc(spName(prev.cn, prev.en).main) + "</a>" : "") +
      (next ? '<a href="' + speciesUrl(next.code) + '">' +
        esc(spName(next.cn, next.en).main) + " ›</a>" : "") + "</span>";
    var photos = s.photos || [];
    var bestP = null;
    for (var bi = 0; bi < photos.length; bi++) {
      if (photos[bi].h === s.best) { bestP = photos[bi]; break; }
    }
    var bw = bestP ? Number(bestP.w) : 0;
    var bh = bestP ? Number(bestP.ht) : 0;
    var ratio = bw > 0 && bh > 0
      ? "aspect-ratio:" + bw + "/" + bh
      : "aspect-ratio:4/4.6";
    var months = s.months || [];
    var mx = Math.max.apply(null, months.concat([1]));
    var bars = months.map(function (v) {
      var h = Math.max(3, Math.round(v / mx * 78));
      var vnum = Number(v) || 0;
      return '<i class="' + (vnum ? "" : "z") + '" style="height:' + h +
        'px"' + (vnum ? ' data-v="' + vnum + '"' : "") +
        ' title="' + esc(vnum) + '"></i>';
    }).join("");
    var ruler = months.map(function (_v, i) {
      return "<span>" + (i + 1) + "</span>";
    }).join("");
    var ur = u.get("r") || "";
    var regs = (s.regions || []).slice();
    var rc = s.rc || {};
    if (ur && regs.indexOf(ur) >= 0) {
      regs = [ur].concat(regs.filter(function (x) { return x !== ur; }));
    }
    var regTxt = regs.map(function (x) {
      var t = esc(regionName(x));
      if (rc[x] != null) {
        t += " " + rc[x] + " " + esc(T.unit || "");
      }
      return t;
    }).join(lang === "zh" ? "、" : ", ") || "—";
    var rows = [
      [T.count, esc(s.count + " " + (T.unit || ""))],
      [T.firstLast, esc((s.first || "—") + " · " + (s.last || "—"))],
      [T.region, regTxt],
    ];
    if (s.sci) rows.push([T.sciName, "<i>" + esc(s.sci) + "</i>"]);
    if (s.family || s.order) {
      rows.push([T.taxonomy, esc(s.family || "") +
        (s.family && s.order ? " · " : "") + esc(s.order || "")]);
    }
    if (s.rarity_tier) {
      var rReg = regionName(s.rarity_region);
      var rTxt = esc(tierName(s.rarity_tier));
      if (rReg) {
        rTxt += lang === "zh"
          ? "（" + esc(rReg) + "）"
          : " (" + esc(rReg) + ")";
      }
      rows.push([T.rarity, rTxt]);
    }
    var metaRows = rows.map(function (r) {
      return '<div class="mrow"><span>' + esc(r[0]) + "</span><b>" +
        r[1] + "</b></div>";
    }).join("");
    var PH = 24;
    // 第5项: 无公开照片鸟种在详情页显示占位图(代表照只用于图鉴卡片
    // 与生涯清单缩略图, 详情页大图/作品墙不扩散; 也避免 images/.1280)
    var bigHtml = (s.best && photos.length)
      ? '<div class="big" data-h="' + esc(s.best) + '" style="' + ratio +
        '">' + phImg(s.best, 1280, nm.main) + "</div>"
      : '<div class="big nophoto" aria-hidden="true"></div>';
    var rel = photos.slice(0, PH).map(function (p) {
      return '<div class="ph" data-h="' + esc(p.h) + '">' +
        phImg(p.h, 256, nm.main) + "</div>";
    }).join("");
    var more = photos.length > PH
      ? '<button id="more" data-i18n="more">' + esc(T.more || "") +
        "</button>" : "";
    host.innerHTML =
      '<div class="crumb"><a href="gallery.html">‹ ' + esc(T.gallery || "") +
      "</a>　/　" + esc(nm.main) + pn + "</div>" +
      '<div class="detail">' + bigHtml + '<div><h3>' + esc(nm.main) + "</h3>" +
      (nm.sub ? '<div class="en2">' + esc(nm.sub) + "</div>" : "") +
      iucnHtml(s.iucn) +
      '<div class="meta">' + metaRows + "</div>" +
      '<div class="mchart"><div class="ct">' + esc(T.months || "") +
      '</div><div class="mbars">' + bars + '</div><div class="mruler">' +
      ruler + "</div></div></div></div>" +
      '<div class="rel"><h3 class="sect">' + esc(T.works || "") + " (" +
      photos.length + ')</h3><div class="grid" id="relgrid" data-list>' +
      rel + "</div>" + more + "</div>";
    var moreBtn = document.getElementById("more");
    if (moreBtn) {
      moreBtn.addEventListener("click", function () {
        var grid = document.getElementById("relgrid");
        var have = grid.querySelectorAll(".ph").length;
        var add = photos.slice(have, have + PH).map(function (p) {
          return '<div class="ph" data-h="' + esc(p.h) + '">' +
            phImg(p.h, 256, nm.main) + "</div>";
        }).join("");
        grid.insertAdjacentHTML("beforeend", add);
        if (have + PH >= photos.length) moreBtn.remove();
      });
    }
    lbDeepLink(photos.map(function (p) {
      return { h: p.h, cn: s.cn, en: s.en, code: s.code };
    }));
  }

  /* ---------- 年度回顾页 ---------- */
  function renderYear() {
    var host = document.getElementById("ybody");
    if (!host) return;
    var chips = document.getElementById("ychips");
    var ys = G.years || [];
    if (!ys.length) {
      host.innerHTML = '<div class="empty">' + esc(T.emptyYear || "") +
        "</div>";
      return;
    }
    var cur = "";
    try { cur = new URLSearchParams(location.search).get("y") || ""; }
    catch (e) {}
    var activeY = cur || ys[0].y;
    if (chips && !chips.dataset.ready) {
      chips.dataset.ready = "1";
      chips.innerHTML = ys.map(function (item) {
        return '<a class="chip' + (item.y === activeY ? " on" : "") +
          '" href="year.html?y=' + encodeURIComponent(item.y) + '">' +
          esc(item.y) + "</a>";
      }).join("");
    }
    var y = null;
    for (var i = 0; i < ys.length; i++) {
      if (ys[i].y === activeY) { y = ys[i]; break; }
    }
    if (!y) {
      host.innerHTML = '<div class="empty">' + esc(T.emptyYear || "") +
        "</div>";
      return;
    }
    var mx1 = Math.max.apply(null, (y.monthly || [1]).concat([1]));
    var mx2 = Math.max.apply(null,
      (y.monthly_species || [1]).concat([1]));
    var dual = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11].map(function (i) {
      var h1 = Math.round((y.monthly[i] || 0) / mx1 * 120);
      var h2 = Math.round((y.monthly_species[i] || 0) / mx2 * 120);
      var mLab = lang === "zh" ? (i + 1) + "月" : MON[i];
      var v1 = Number(y.monthly[i]) || 0;
      var v2 = Number(y.monthly_species[i]) || 0;
      return '<div class="grp" title="' + esc(mLab) + ' ' +
        v1 + ' / ' + v2 + '">' +
        '<i class="a" style="height:' + Math.max(h1, 2) + 'px"' +
        (v1 ? ' data-v="' + v1 + '"' : "") + "></i>" +
        '<i class="d" style="height:' + Math.max(h2, 2) + 'px"' +
        (v2 ? ' data-v="' + v2 + '"' : "") + "></i></div>";
    }).join("");
    var ruler = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11].map(function (i) {
      return "<span>" + (i + 1) + "</span>";
    }).join("");
    var b18 = (y.best18 || []).filter(function (b) { return b.h; })
      .map(function (b) {
        var bName = spName(b.cn, b.en).main;
        return '<div><button class="ph" type="button" data-h="' + esc(b.h) +
          '" style="width:100%;aspect-ratio:1/1;border-radius:var(--r-m);' +
          'overflow:hidden;cursor:zoom-in;background:var(--chip);' +
          'padding:0">' + phImg(b.h, 640, bName) + "</button>" +
          '<div class="en" style="font-size:var(--f-xs);color:var(--ink2);' +
          'margin-top:var(--s1)">' + esc(bName) + "</div></div>";
      }).join("");
    var lifers = (y.lifers || []).map(function (x) {
      var xnm = spName(x.cn, x.en);
      return '<div class="lf">' +
        (x.first_record ? '<span class="new">' + esc(T.newLifer || "") +
          "</span>" : "") +
        '<a href="' + speciesUrl(x.code) + '">' + esc(xnm.main) +
        (xnm.sub ? ' <small style="color:var(--ink2)">' + esc(xnm.sub) +
          "</small>" : "") + "</a>" +
        '<span class="lfd">' + esc(x.d) + "</span></div>";
    }).join("");
    var provN = (y.provinces || []).length;
    host.innerHTML =
      '<div class="y4">' +
      '<div><b>' + esc(Number(y.photos) || 0) + "</b><label data-i18n=\"photosYear\">" +
      esc(T.photosYear || "") + "</label></div>" +
      '<div><b>' + esc(Number(y.species) || 0) + "</b><label data-i18n=\"species\">" +
      esc(T.species || "") + "</label></div>" +
      '<div><b>' + esc(Number(y.new) || 0) + "</b><label data-i18n=\"newSpecies\">" +
      esc(T.newSpecies || "") + "</label></div>" +
      '<div><b>' + esc(Number(y.days) || 0) + "</b><label data-i18n=\"shootDays\">" +
      esc(T.shootDays || "") + "</label></div>" +
      '<div class="yprov"><b>' + esc(provN) +
      '</b><label data-i18n="provincesVisited">' +
      esc(T.provincesVisited || "") + "</label></div></div>" +
      '<div class="ydual"><div class="legend"><span><i class="a" ' +
      'style="background:var(--accent)"></i>' +
      esc(T.photosYear || "") + '</span><span><i class="d"></i>' +
      esc(T.newSpecies || "") + "</span></div>" +
      '<div class="ybars">' + dual + '</div><div class="yruler">' +
      ruler + "</div></div>" +
      '<div class="rel" style="margin-top:var(--s6)"><h3 class="sect" data-i18n="best18">' +
      esc(T.best18 || "") +
      '</h3><div class="grid ybest" data-list>' + b18 + "</div></div>" +
      '<div class="ylifers"><h3 class="sect" data-i18n="newList">' +
      esc(T.newList || "") + '</h3><div class="lfgrid">' + lifers +
      "</div></div>" +
      (y.map
        ? '<div class="ymapbox" id="ymap">' + y.map + "</div>"
        : '<div class="empty" data-i18n="noProvinces">' +
          esc(T.noProvinces || "") + "</div>");
    lbDeepLink(y.best18 || []);
  }

  /* ---------- 作品集页 ---------- */
  function renderCollection() {
    var host = document.getElementById("cbody");
    if (!host) return;
    var u = new URLSearchParams(location.search);
    var cid = u.get("c") || "";
    var c = null;
    (G.collections || []).forEach(function (x) {
      if (String(x.id) === cid) c = x;
    });
    if (!c) {
      host.innerHTML = '<div class="empty">' + esc(T.emptyCollection || "") +
        "</div>";
      return;
    }
    var cover = c.cover
      ? '<div class="ccover">' + phImg(c.cover, 640, c.name) + "</div>"
      : "";
    var plist = c.photos || [];
    var spSet = {};
    var spCount = 0;
    plist.forEach(function (p) {
      if (p.code && !spSet[p.code]) {
        spSet[p.code] = 1;
        spCount++;
      }
    });
    var photos = plist.map(function (p) {
      var m = (G.photos_by_h || {})[p.h] || {};
      var nm = spName(p.cn || m.cn, p.en || m.en);
      return '<div class="ph" data-h="' + esc(p.h) + '">' +
        phImg(p.h, 256, nm.main) + "</div>";
    }).join("");
    var range = c.first || c.last
      ? " · " + (c.first || "") + " ~ " + (c.last || "") : "";
    host.innerHTML =
      cover +
      '<div class="cinfo"><b>' + esc(c.name) +
      "</b> · " + plist.length + " " + esc(T.unit || "") + " · " + spCount +
      " " + esc(T.species || "") + esc(range) + "</div>" +
      /* WS-1(W-B1): 作品集网格独立类 cgrid——等宽轨道, 项不小于轨道宽 */
      '<div class="grid cgrid" data-list style="margin-top:var(--s4)">' +
      photos + "</div>";
    lbDeepLink(plist.map(function (p) {
      var m = (G.photos_by_h || {})[p.h] || {};
      return { h: p.h, cn: p.cn || m.cn || "", en: p.en || m.en || "",
               code: p.code || m.code || "" };
    }));
  }

  /* ---------- 启动 ---------- */
  /* WS-16(W-A2): 主题按钮改内联 SVG(月亮/太阳), 不再用字体字符 ☾/☀ */
  var ICON_MOON = '<svg viewBox="0 0 24 24" aria-hidden="true">' +
    '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/></svg>';
  var ICON_SUN = '<svg viewBox="0 0 24 24" aria-hidden="true">' +
    '<circle cx="12" cy="12" r="4.2"/>' +
    '<path d="M12 2.5v2.4M12 19.1v2.4M2.5 12h2.4M19.1 12h2.4' +
    'M4.9 4.9l1.7 1.7M17.4 17.4l1.7 1.7M19.1 4.9l-1.7 1.7' +
    'M6.6 17.4l-1.7 1.7"/></svg>';
  function applyI18nText() {
    document.querySelectorAll("[data-i18n]").forEach(function (el) {
      var k = el.getAttribute("data-i18n");
      if (T[k] != null) {
        el.textContent = T[k];
      }
    });
    document.querySelectorAll("[data-alt-" + lang + "]").forEach(function (el) {
      el.setAttribute("alt", el.getAttribute("data-alt-" + lang));
    });
    document.querySelectorAll("[data-title-" + lang + "]").forEach(function (el) {
      var val = el.getAttribute("data-title-" + lang);
      if (el.tagName && el.tagName.toLowerCase() === "title") {
        el.textContent = val;
      } else {
        el.setAttribute("title", val);
      }
    });
    document.querySelectorAll("[data-aria-label-" + lang + "]").forEach(function (el) {
      el.setAttribute("aria-label", el.getAttribute("data-aria-label-" + lang));
    });
    var langBtnEl = document.getElementById("lang");
    if (langBtnEl && T.lang) {
      langBtnEl.setAttribute("title", T.lang);
      langBtnEl.setAttribute("aria-label", T.lang);
    }
    var themeBtnEl = document.getElementById("theme");
    if (themeBtnEl && T.theme) {
      themeBtnEl.setAttribute("title", T.theme);
      themeBtnEl.setAttribute("aria-label", T.theme);
    }
    var qEl = document.getElementById("q");
    if (qEl && T.search) {
      qEl.placeholder = T.search;
      qEl.setAttribute("aria-label", T.search);
    }
    var sortEl = document.getElementById("sort");
    if (sortEl) {
      if (T.sort) sortEl.setAttribute("aria-label", T.sort);
      var optMap = { best: T.sortBest, most: T.sortMost, new: T.sortNew };
      Array.prototype.forEach.call(sortEl.options, function (op) {
        if (optMap[op.value]) op.textContent = optMap[op.value];
      });
    }
    var pg = document.body && document.body.getAttribute("data-page");
    if (pg && pg !== "species") {
      if (pg === "index") {
        var meta = (G && G.meta) || {};
        document.title = (meta.site_title || meta.creator || "BirdTrace") + " · BirdTrace";
      } else if (pg === "404") {
        document.title = "404 · BirdTrace";
      } else if (T[pg]) {
        document.title = T[pg] + " · BirdTrace";
      }
    }
  }
  function boot() {
    document.documentElement.setAttribute("lang", lang);
    try {
      var u = new URLSearchParams(location.search);
      var th = u.get("theme");
      if (th === "dark" || th === "light") {
        document.documentElement.setAttribute("data-theme", th);
      }
    } catch (e) {}
    lbInit();
    // 时间轴(第6项): 展开按日查看时收起该月照片墙(避免双份内容挤压/
    // 横向溢出); 深链/点开都同步 mgroup.days-open。缩略图本身 lazy。
    Array.prototype.forEach.call(document.querySelectorAll("details.days"),
      function (dt) {
        var mg = dt.closest(".mgroup");
        var sync = function () {
          if (mg) mg.classList.toggle("days-open", dt.open);
        };
        dt.addEventListener("toggle", sync);
        sync();
      });
    renderGallery();
    renderDetail();
    renderYear();
    renderCollection();
    lbDeepLinkDom();
    applyI18nText();
    var themeBtn = document.getElementById("theme");
    if (themeBtn) {
      var root = document.documentElement;
      var setIcon = function () {
        var dark = root.getAttribute("data-theme") === "dark" ||
          (!root.getAttribute("data-theme") && window.matchMedia &&
          window.matchMedia("(prefers-color-scheme: dark)").matches);
        themeBtn.innerHTML = dark ? ICON_SUN : ICON_MOON;
      };
      setIcon();
      try {
        window.matchMedia("(prefers-color-scheme: dark)")
          .addEventListener("change", setIcon);
      } catch (e) {}
      themeBtn.addEventListener("click", function () {
        var cur = root.getAttribute("data-theme");
        if (!cur) {
          cur = window.matchMedia &&
            window.matchMedia("(prefers-color-scheme: dark)").matches
            ? "dark" : "light";
        }
        var next = cur === "dark" ? "light" : "dark";
        root.setAttribute("data-theme", next);
        try { localStorage.setItem("bt-theme", next); } catch (e) {}
        setIcon();
      });
    }
    var langBtn = document.getElementById("lang");
    if (langBtn) {
      langBtn.textContent = lang === "zh" ? "EN" : "中";
      langBtn.addEventListener("click", function () {
        try {
          localStorage.setItem("bt-lang", lang === "zh" ? "en" : "zh");
        } catch (e) {}
        location.reload();
      });
    }
    // 时间轴 ?m=YYYY-MM 或 #m-YYYY-MM 滚动 + 展开
    var ymTarget = "";
    try {
      var qm = new URLSearchParams(location.search).get("m") || "";
      if (/^\d{4}-\d{2}$/.test(qm)) ymTarget = qm;
    } catch (e) {}
    if (!ymTarget) {
      var hm = (location.hash || "").match(/^#m-(\d{4}-\d{2})$/);
      if (hm) ymTarget = hm[1];
    }
    if (ymTarget) {
      var g = document.getElementById("m-" + ymTarget);
      if (g) {
        var dt = g.querySelector("details");
        if (dt) {
          dt.open = true;
          g.classList.add("days-open");
        }
        g.scrollIntoView();
      }
    }
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
