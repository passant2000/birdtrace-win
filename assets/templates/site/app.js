/* BirdTrace 静态图库站 · 前端(无框架, 静态站v2)
   数据: gallery.js 注入 window.G / window.L(双语)。
   规格 docs/执行规格-静态站v2 §六: 双语切换/灯箱/筛选(年·类·拼音·排序·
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
  var T2 = L[lang === "zh" ? "en" : "zh"] || {};

  function esc(s) {
    return (s == null ? "" : String(s)).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;",
        "'": "&#39;" }[c];
    });
  }
  function img(h, size) { return "images/" + h + "." + size + ".webp"; }
  function speciesUrl(code) {
    return "species.html?code=" + encodeURIComponent(code);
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
  function unit(n) { return n + " " + (T.unit || ""); }
  function regionName(disp) {
    var d = L["regions_" + lang] || {};
    return d[disp] || disp || "";
  }
  function bigSrc(h) {
    var m = G.photos_by_h && G.photos_by_h[h];
    return img(h, m && m.big === 1 ? 1280 : 256);
  }
  function cardSrcset(h) {
    return 'srcset="' + img(h, 256) + ' 256w, ' + img(h, 640) +
      ' 640w" sizes="(max-width:767px) 50vw, (max-width:1023px) 33vw, 240px"';
  }

  /* ---------- 卡片 ---------- */
  function card(s) {
    var regs = s.regions || [];
    var sub = [s.count + " " + (T.unit || "")];
    if (regs.length) {
      sub.push(regionName(regs[0]) +
        (regs.length > 1 ? "+" + (regs.length - 1) : ""));
    }
    return '<a class="card" href="' + speciesUrl(s.code) + '">' +
      '<div class="ph"><img loading="lazy" decoding="async" src="' +
      img(s.best, 256) + '" ' + cardSrcset(s.best) +
      ' alt="' + esc(s.cn) + '" onerror="imgErr(this)"></div>' +
      '<div class="cap"><div class="cn">' + esc(s.cn) + "</div>" +
      (s.en ? '<div class="en">' + esc(s.en) + "</div>" : "") +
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
      u.set("p", it.h);
      history.replaceState(null, "", "?" + u.toString());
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
      history.replaceState(null, "", qs ? "?" + qs : location.pathname);
    } catch (e) {}
  }
  function lbMove(d) {
    if (!lb.list.length) return;
    lb.idx = (lb.idx + d + lb.list.length) % lb.list.length;
    lbRender();
  }
  function lbInit() {
    var host = document.createElement("div");
    host.id = "lb";
    host.className = "lb";
    host.hidden = true;
    host.innerHTML =
      '<div class="lb-stage"><img class="lb-img" alt=""></div>' +
      '<button class="lb-close" aria-label="Close">✕</button>' +
      '<button class="lb-prev" aria-label="‹">‹</button>' +
      '<button class="lb-next" aria-label="›">›</button>' +
      '<div class="lb-bar"><div class="lb-name"></div>' +
      '<div class="lb-meta"></div></div><div class="lb-count"></div>';
    document.body.appendChild(host);
    lb.el = host;
    host.querySelector(".lb-close").addEventListener("click", lbClose);
    host.querySelector(".lb-prev").addEventListener("click",
      function () { lbMove(-1); });
    host.querySelector(".lb-next").addEventListener("click",
      function () { lbMove(1); });
    host.querySelector(".lb-stage").addEventListener("click", function (e) {
      if (e.target === e.currentTarget) lbClose();
    });
    document.addEventListener("keydown", function (e) {
      if (lb.el.hidden) return;
      if (e.key === "ArrowLeft") lbMove(-1);
      else if (e.key === "ArrowRight") lbMove(1);
      else if (e.key === "Escape") lbClose();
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
      var box = t.closest("[data-list]");
      var nodes = Array.prototype.slice.call(
        (box || document).querySelectorAll("[data-h]"));
      var list = nodes.map(function (n) {
        var h = n.getAttribute("data-h");
        var m = (G.photos_by_h || {})[h] || {};
        return { h: h, cn: m.cn || n.getAttribute("alt") || "",
                 en: m.en || "", code: m.code || "" };
      });
      var idx = 0;
      for (var i = 0; i < nodes.length; i++) {
        if (nodes[i] === t) { idx = i; break; }
      }
      lbOpen(list, idx);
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

  /* ---------- 图鉴: 筛选(年/类/地区/拼音/排序, URL 状态) ---------- */
  var F = { r: "", y: "", c: "", q: "", sort: "best" };
  function initF() {
    try {
      var u = new URLSearchParams(location.search);
      F.r = u.get("r") || "";
      F.y = u.get("y") || "";
      F.c = u.get("c") || "";
      F.q = u.get("q") || "";
      var s = u.get("sort");
      if (s === "most" || s === "new") F.sort = s;
    } catch (e) {}
  }
  function matchQ(s) {
    if (!F.q) return true;
    var hay = (s.cn + " " + (s.en || "") + " " + (s.code || "") + " " +
      (s.py || "") + " " + (s.ini || "")).toLowerCase().replace(/\s+/g, "");
    return hay.indexOf(F.q.toLowerCase().replace(/\s+/g, "")) >= 0;
  }
  function renderGallery() {
    var host = document.getElementById("grid");
    if (!host) return;
    initF();
    var q0 = document.getElementById("q");
    if (q0 && F.q) q0.value = F.q;
    var chips = document.getElementById("chips");
    if (chips && !chips.dataset.ready) {
      chips.dataset.ready = "1";
      var regions = [];
      G.species.forEach(function (s) {
        (s.regions || []).forEach(function (r) {
          if (regions.indexOf(r) < 0) regions.push(r);
        });
      });
      var html = '<button class="chip' + (F.r ? "" : " on") +
        '" data-r="">' + esc(T.all || "") + "</button>";
      regions.forEach(function (r) {
        html += '<button class="chip' + (F.r === r ? " on" : "") +
          '" data-r="' + esc(r) + '">' + esc(regionName(r)) + "</button>";
      });
      chips.innerHTML = html;
      chips.addEventListener("click", function (e) {
        var b = e.target.closest(".chip");
        if (!b) return;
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
        var yh = '<button class="chip' + (F.y ? "" : " on") +
          '" data-y="">' + esc(T.all || "") + "</button>";
        ys.forEach(function (y) {
          yh += '<button class="chip' + (F.y === y ? " on" : "") +
            '" data-y="' + esc(y) + '">' + esc(y) + "</button>";
        });
        ych.innerHTML = yh;
        ych.addEventListener("click", function (e) {
          var b = e.target.closest(".chip");
          if (!b) return;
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
      cch.innerHTML = cats.map(function (c) {
        return '<button class="chip' + (F.c === c[0] ? " on" : "") +
          '" data-c="' + c[0] + '">' + esc(c[1]) + "</button>";
      }).join("");
      cch.addEventListener("click", function (e) {
        var b = e.target.closest(".chip");
        if (!b) return;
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
          encodeURIComponent(t.name), label: t.name, n: t.n ||
          t.photos.length });
      });
      (G.collections || []).forEach(function (c) {
        groups.push({ href: "collection.html?c=" + c.id,
          label: c.name, n: c.n || c.photos.length });
      });
      if (groups.length) {
        gch.innerHTML = '<span class="n" style="font-size:' +
          'var(--f-xs);color:var(--ink3)">' + esc(T.groups || "") +
          "</span>" + groups.map(function (g) {
            return '<a class="chip" href="' + esc(g.href) + '">' +
              esc(g.label) + " · " + g.n + "</a>";
          }).join("");
      } else { gch.style.display = "none"; }
    }
    var q = document.getElementById("q");
    if (q && !q.dataset.ready) {
      q.dataset.ready = "1";
      q.addEventListener("input", function () {
        F.q = (q.value || "").trim();
        paint();
      });
    }
    var sort = document.getElementById("sort");
    if (sort && !sort.dataset.ready) {
      sort.dataset.ready = "1";
      sort.value = F.sort;
      sort.addEventListener("change", function () {
        F.sort = sort.value;
        paint();
      });
    }
    paint();

    function paint() {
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
      host.innerHTML = list.length ? list.map(card).join("")
        : '<div class="empty">' + esc(T.emptySearch || "") + "</div>";
      var n = document.getElementById("count");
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
    var names = { NT: "近危 NT", VU: "易危 VU", EN: "濒危 EN",
      CR: "极危 CR", EW: "野外灭绝", EX: "灭绝", DD: "数据缺乏",
      NE: "未评估" };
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
    var st = G.meta.site_title || "BirdTrace";
    document.title = s.cn + " · " + st;
    var prev = idx > 0 ? G.species[idx - 1] : null;
    var next = idx < G.species.length - 1 ? G.species[idx + 1] : null;
    var pn = '<span class="pn">' +
      (prev ? '<a href="' + speciesUrl(prev.code) + '">‹ ' +
        esc(prev.cn) + "</a>" : "") +
      (next ? '<a href="' + speciesUrl(next.code) + '">' + esc(next.cn) +
        " ›</a>" : "") + "</span>";
    var bestMeta = (G.photos_by_h || {})[s.best] || {};
    var ratio = bestMeta.w && bestMeta.ht
      ? "aspect-ratio:" + bestMeta.w + "/" + bestMeta.ht
      : "aspect-ratio:4/4.6";
    var months = s.months || [];
    var mx = Math.max.apply(null, months.concat([1]));
    var bars = months.map(function (v) {
      var h = Math.max(3, Math.round(v / mx * 78));
      return '<i class="' + (v ? "" : "z") + '" style="height:' + h +
        'px" title="' + v + '"></i>';
    }).join("");
    var ruler = months.map(function (_v, i) {
      return "<span>" + (i + 1) + "</span>";
    }).join("");
    var rows = [
      [T.count, s.count + " " + (T.unit || "")],
      [T.firstLast, (s.first || "—") + " · " + (s.last || "—")],
      [T.region, (s.regions || []).map(regionName).join("、") || "—"],
    ];
    if (s.sci) rows.push([T.sciName, "<i>" + esc(s.sci) + "</i>"]);
    if (s.family || s.order) {
      rows.push([T.taxonomy, esc(s.family || "") +
        (s.family && s.order ? " · " : "") + esc(s.order || "")]);
    }
    if (s.rarity_tier) {
      rows.push([T.rarity, esc(s.rarity_tier) +
        (s.rarity_score != null ? " " + s.rarity_score : "") +
        "（" + esc(regionName(s.rarity_region)) + "）"]);
    }
    var metaRows = rows.map(function (r) {
      return '<div class="mrow"><span>' + esc(r[0]) + "</span><b>" +
        r[1] + "</b></div>";
    }).join("");
    var PH = 24;
    var photos = s.photos || [];
    var rel = photos.slice(0, PH).map(function (p) {
      return '<div class="ph" data-h="' + esc(p.h) + '">' +
        phImg(p.h, 256, s.cn) + "</div>";
    }).join("");
    var more = photos.length > PH
      ? '<button id="more" data-i18n="more">' + esc(T.more || "") +
        "</button>" : "";
    host.innerHTML =
      '<div class="crumb"><a href="gallery.html">‹ ' + esc(T.gallery || "") +
      "</a>　/　" + esc(s.cn) + pn + "</div>" +
      '<div class="detail"><div class="big" data-h="' + esc(s.best) +
      '" style="' + ratio + '">' + phImg(s.best, 1280, s.cn) +
      "</div><div><h3>" + esc(s.cn) + "</h3>" +
      (s.en ? '<div class="en2">' + esc(s.en) + "</div>" : "") +
      iucnHtml(s.iucn) +
      '<div class="meta">' + metaRows + "</div>" +
      '<div class="mchart"><div class="ct">' + esc(T.months || "") +
      '</div><div class="mbars">' + bars + '</div><div class="mruler">' +
      ruler + "</div></div></div></div>" +
      '<div class="rel"><div class="ct">' + esc(T.works || "") + " (" +
      photos.length + ')</div><div class="grid" id="relgrid">' + rel +
      "</div>" + more + "</div>";
    var moreBtn = document.getElementById("more");
    if (moreBtn) {
      moreBtn.addEventListener("click", function () {
        var grid = document.getElementById("relgrid");
        var have = grid.querySelectorAll(".ph").length;
        var add = photos.slice(have, have + PH).map(function (p) {
          return '<div class="ph" data-h="' + esc(p.h) + '">' +
            phImg(p.h, 256, s.cn) + "</div>";
        }).join("");
        grid.insertAdjacentHTML("beforeend", add);
        if (have + PH >= photos.length) moreBtn.remove();
      });
    }
    lbDeepLink((s.photos || []).map(function (p) {
      return { h: p.h, cn: s.cn, en: s.en, code: s.code };
    }).concat([{ h: s.best, cn: s.cn, en: s.en, code: s.code }]));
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
    if (chips && !chips.dataset.ready) {
      chips.dataset.ready = "1";
      chips.innerHTML = ys.map(function (y) {
        var u = new URLSearchParams(location.search);
        var cur = u.get("y") || ys[0].y;
        return '<a class="chip' + (y.y === cur ? " on" : "") +
          '" href="year.html?y=' + y.y + '">' + y.y + "</a>";
      }).join("");
    }
    var cur = "";
    try { cur = new URLSearchParams(location.search).get("y") || ""; }
    catch (e) {}
    var y = ys[0];
    for (var i = 0; i < ys.length; i++) {
      if (ys[i].y === cur) { y = ys[i]; break; }
    }
    var mx1 = Math.max.apply(null, (y.monthly || [1]).concat([1]));
    var mx2 = Math.max.apply(null,
      (y.monthly_species || [1]).concat([1]));
    var dual = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11].map(function (i) {
      var h1 = Math.round((y.monthly[i] || 0) / mx1 * 120);
      var h2 = Math.round((y.monthly_species[i] || 0) / mx2 * 120);
      return '<div class="grp" title="' + (i + 1) + '月 ' +
        (y.monthly[i] || 0) + ' / ' + (y.monthly_species[i] || 0) + '">' +
        '<i class="a" style="height:' + Math.max(h1, 2) + 'px"></i>' +
        '<i class="d" style="height:' + Math.max(h2, 2) + 'px"></i></div>';
    }).join("");
    var ruler = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11].map(function (i) {
      return "<span>" + (i + 1) + "</span>";
    }).join("");
    var b18 = (y.best18 || []).filter(function (b) { return b.h; })
      .map(function (b) {
        return '<div><button class="ph" data-h="' + esc(b.h) +
          '" style="width:100%;aspect-ratio:1/1;border-radius:var(--r-m);' +
          'overflow:hidden;cursor:zoom-in;background:var(--chip);' +
          'padding:0">' + phImg(b.h, 640, b.cn) + "</button>" +
          '<div class="en" style="font-size:var(--f-xs);color:var(--ink2);' +
          'margin-top:var(--s1)">' + esc(b.cn) + "</div></div>";
      }).join("");
    var lifers = (y.lifers || []).map(function (x) {
      return '<div class="lf">' +
        (x.first_record ? '<span class="new">' + esc(T.newLifer || "") +
          "</span>" : "") +
        '<a href="' + speciesUrl(x.code) + '">' + esc(x.cn) +
        (x.en ? ' <small style="color:var(--ink3)">' + esc(x.en) +
          "</small>" : "") + "</a>" +
        '<span>' + esc(x.d) + "</span></div>";
    }).join("");
    host.innerHTML =
      '<div class="y4">' +
      '<div><b>' + y.photos + "</b><label data-i18n=\"photosYear\">" +
      esc(T.photosYear || "") + "</label></div>" +
      '<div><b>' + y.species + "</b><label data-i18n=\"species\">" +
      esc(T.species || "") + "</label></div>" +
      '<div><b>' + y.new + "</b><label data-i18n=\"newSpecies\">" +
      esc(T.newSpecies || "") + "</label></div>" +
      '<div><b>' + y.days + "</b><label data-i18n=\"shootDays\">" +
      esc(T.shootDays || "") + "</label></div></div>" +
      '<div class="ydual"><div class="legend"><span><i class="a" ' +
      'style="background:var(--accent)"></i>' +
      esc(T.photosYear || "") + '</span><span><i class="d"></i>' +
      esc(T.newSpecies || "") + "</span></div>" +
      '<div class="ybars">' + dual + '</div><div class="yruler">' +
      ruler + "</div></div>" +
      '<div class="rel" style="margin-top:var(--s6)"><div class="ct" ' +
      'data-i18n="best18">' + esc(T.best18 || "") +
      '</div><div class="grid" style="grid-template-columns:repeat(6,1fr)" ' +
      'data-list>' + b18 + "</div></div>" +
      '<div class="ylifers"><div class="ct" data-i18n="newList">' +
      esc(T.newList || "") + "</div>" + lifers + "</div>" +
      '<div class="ymapbox" id="ymap"></div>';
    var ymap = document.getElementById("ymap");
    if (ymap && y.map) ymap.innerHTML = y.map;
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
    var photos = (c.photos || []).map(function (p) {
      return '<div class="ph" data-h="' + esc(p.h) + '">' +
        phImg(p.h, 256, p.cn) + "</div>";
    }).join("");
    var range = c.first || c.last
      ? " · " + (c.first || "") + " ~ " + (c.last || "") : "";
    host.innerHTML =
      cover +
      '<div class="cinfo"><b style="font-size:var(--f-l)">' + esc(c.name) +
      "</b> · " + c.n + " " + esc(T.unit || "") + " · " + c.species + " " +
      esc(T.species || "") + esc(range) + "</div>" +
      '<div class="grid" data-list style="margin-top:var(--s4)">' + photos +
      "</div>";
    lbDeepLink(c.photos || []);
  }

  /* ---------- 启动 ---------- */
  function applyI18nText() {
    document.querySelectorAll("[data-i18n]").forEach(function (el) {
      var k = el.getAttribute("data-i18n");
      if (T[k] != null && k.indexOf("month_") !== 0) {
        el.textContent = T[k];
      }
    });
    if (lang === "en") {
      document.querySelectorAll(".en[data-i18n]").forEach(function (el) {
        el.style.display = "none";   // 英文模式 h2/眉标同文, 隐藏眉标
      });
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
    renderGallery();
    renderDetail();
    renderYear();
    renderCollection();
    applyI18nText();
    var themeBtn = document.getElementById("theme");
    if (themeBtn) {
      var root = document.documentElement;
      var setIcon = function () {
        var dark = root.getAttribute("data-theme") === "dark" ||
          (!root.getAttribute("data-theme") && window.matchMedia &&
          window.matchMedia("(prefers-color-scheme: dark)").matches);
        themeBtn.textContent = dark ? "☀" : "☾";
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
    // 时间轴 #m-ym 滚动 + 展开
    var hm = (location.hash || "").match(/^#m-(\d{4}-\d{2})$/);
    if (hm) {
      var g = document.getElementById("m-" + hm[1]);
      if (g) {
        var dt = g.querySelector("details");
        if (dt) dt.open = true;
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
