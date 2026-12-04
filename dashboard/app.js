/*
 * The dashboard as one app: segments (Today, India, Crypto, News, Research, System) shown one at a time, India's
 * indexes through the day from the dashboard's own server (/api/india, dashboard/india_live.py), and the page
 * keeping itself current: the server rebuilds it every 15 minutes, and the page reloads itself when a newer
 * build exists and nobody is typing, or offers a tap to reload. Prices only: nothing here places an order.
 */
(function () {
  "use strict";
  var D = JSON.parse(document.getElementById("data").textContent);
  var LW = window.LightweightCharts;
  var IST = 19800;
  var SEGS = Array.prototype.map.call(document.querySelectorAll(".tabs button"), function (b) { return b.dataset.seg; });
  function $(id) { return document.getElementById(id); }
  function esc(t) { return String(t).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } return null; }

  // ---- segments
  function show(seg, remember) {
    if (SEGS.indexOf(seg) < 0) seg = SEGS[0];
    document.body.dataset.seg = seg;
    document.querySelectorAll(".tabs button").forEach(function (b) { b.classList.toggle("on", b.dataset.seg === seg); });
    if (remember) { store("ml-seg", seg); history.replaceState(null, "", "#" + seg); }
    requestAnimationFrame(function () { window.dispatchEvent(new Event("resize")); });
    if (seg === "india") india();
  }
  document.querySelectorAll(".tabs button").forEach(function (b) {
    b.addEventListener("click", function () { show(b.dataset.seg, true); window.scrollTo(0, 0); });
  });
  document.querySelectorAll("a[data-goto]").forEach(function (a) {
    a.addEventListener("click", function (ev) { ev.preventDefault(); show(a.dataset.goto, true); });
  });
  show((location.hash || "").slice(1) || store("ml-seg") || SEGS[0], false);

  // ---- India through the day
  var inChart = null, inSeries = null, inTimer = null;
  function money(x, d) { return x.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d }); }
  function drawIndia(s) {
    var tiles = $("in-tiles"), note = $("in-note");
    if (!tiles) return;
    if (!s.indexes || !s.indexes.length) {
      if (note) note.innerHTML = '<span class="down">India prices could not be read: ' + esc(s.error || "no answer") + "</span>";
      return;
    }
    tiles.innerHTML = s.indexes.map(function (r) {
      var ch = r.change === null || r.change === undefined ? "" :
        '<span class="ch ' + (r.change >= 0 ? "up" : "down") + '">' + (r.change > 0 ? "+" : "") + (r.change * 100).toFixed(2) + "%</span>";
      return '<div class="itile"><b>' + esc(r.name) + '</b><span class="px">' + money(r.last, 2) + "</span>" + ch +
        '<span class="muted">at ' + esc(r.time.slice(11, 16)) + "</span></div>";
    }).join("");
    var n = s.indexes[0], el = $("in-chart");
    if (el && LW && n && n.bars && n.bars.length) {
      if (!inChart) {
        inChart = LW.createChart(el, {
          height: 200, width: el.clientWidth,
          layout: { background: { type: "solid", color: "transparent" }, textColor: "#8b95a7", fontSize: 11 },
          grid: { vertLines: { color: "#1a2130" }, horzLines: { color: "#1a2130" } },
          rightPriceScale: { borderColor: "#243045" }, timeScale: { borderColor: "#243045", timeVisible: true, secondsVisible: false },
          crosshair: { mode: 0 }, handleScroll: { vertTouchDrag: false }
        });
        inSeries = inChart.addAreaSeries({ lineColor: "#4da3ff", topColor: "rgba(77,163,255,.28)", bottomColor: "rgba(77,163,255,0)", lineWidth: 2 });
        window.addEventListener("resize", function () { if (el.clientWidth) inChart.applyOptions({ width: el.clientWidth }); });
      }
      inSeries.setData(n.bars.map(function (b) { return { time: b[0] + IST, value: b[1] }; }));
      inChart.timeScale().fitContent();
      var t = $("in-chart-title");
      if (t) t.textContent = "NIFTY 50 · every minute of " + n.session + (n.prev ? " · vs close " + money(n.prev, 2) + " (" + n.prev_day + ", " + n.prev_source + ")" : "");
    }
    if (note) {
      var open = s.indexes.some(function (r) { return r.session === new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" }); });
      note.innerHTML = (s.stale ? '<span class="down">Stale: the last ask failed (' + esc(s.error || "") + "); showing the last good numbers. </span>" : "") +
        (open ? "" : "Market closed: the last session's numbers. ") +
        "From " + esc(s.source) + ". Asked " + esc((s.asked || "").slice(11, 16)) + " IST; refreshed every minute while this is open.";
    }
  }
  function india() {
    if (!$("in-tiles")) return;
    fetch("api/india", { cache: "no-store" }).then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(drawIndia).catch(function (e) {
        var note = $("in-note");
        if (note) note.innerHTML = '<span class="down">India prices need the dashboard’s own server (' + esc(e.message) + ").</span>";
      });
    clearTimeout(inTimer);
    inTimer = setTimeout(function () {
      if (document.body.dataset.seg === "india" && document.visibilityState === "visible") india();
      else inTimer = null;
    }, 60000);
  }
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible" && document.body.dataset.seg === "india" && !inTimer) india();
  });

  // ---- keeping the page current
  var chip = $("built-chip"), first = null, touched = Date.now();
  ["touchstart", "keydown", "scroll", "input"].forEach(function (e) { window.addEventListener(e, function () { touched = Date.now(); }, { passive: true }); });
  function age() {
    if (!chip || !D.built_ts) return;
    var mins = Math.round((Date.now() / 1000 - D.built_ts) / 60);
    if (chip.dataset.fresh === "new") return;
    chip.textContent = "updated " + (mins < 1 ? "now" : mins + " min ago");
    chip.className = "chip " + (mins > 30 ? "off" : mins > 20 ? "wait" : "");
  }
  function busy() {
    var a = document.activeElement;
    return (a && (a.tagName === "TEXTAREA" || a.tagName === "INPUT")) || Date.now() - touched < 45000;
  }
  function check() {
    fetch("api/built", { cache: "no-store" }).then(function (r) { return r.ok ? r.json() : null; }).then(function (b) {
      if (!b || !b.built) return;
      if (first === null) { first = b.built; return; }
      if (b.built > first) {
        if (!busy()) { location.reload(); return; }
        chip.dataset.fresh = "new";
        chip.textContent = "NEW DATA ↻";
        chip.className = "chip live";
      }
    }).catch(function () {});
  }
  if (chip) chip.addEventListener("click", function () { location.reload(); });
  setInterval(age, 30000); age();
  setInterval(check, 60000); check();
})();
