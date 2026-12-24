/* Shared page JS: CSRF for HTMX, ECharts series charts, optional MapLibre. No build step. */
(function () {
  function csrf() {
    var m = document.querySelector('meta[name="csrf-token"]');
    return m ? m.getAttribute("content") : "";
  }

  document.body.addEventListener("htmx:configRequest", function (e) {
    var t = csrf();
    if (t) e.detail.headers["X-CSRFToken"] = t;
  });


  function loadPieCharts() {
    if (typeof echarts === "undefined") return;
    document.querySelectorAll("[data-pie-chart]").forEach(function (wrap) {
      if (wrap._chartInit) return;
      wrap._chartInit = true;
      var canvas = wrap.querySelector(".chart-canvas");
      var raw = wrap.getAttribute("data-pie") || "[]";
      var data = [];
      try { data = JSON.parse(raw); } catch (e) { data = []; }
      if (!data.length) return;
      var chart = echarts.init(canvas);
      chart.setOption({
        tooltip: { trigger: "item" },
        series: [{ type: "pie", radius: ["35%", "65%"], data: data,
                   label: { formatter: "{b}: {d}%" } }]
      });
      window.addEventListener("resize", function () { chart.resize(); });
    });
  }

  function loadCharts() {
    if (typeof echarts === "undefined") return;
    document.querySelectorAll("[data-series-chart]").forEach(function (wrap) {
      if (wrap._chartInit) return;
      var url = wrap.getAttribute("data-url");
      // A wrapper can carry data-series-chart without data-url (thesis detail).
      // fetch(null) would request a relative URL "null" and 404 in the console.
      if (!url) return;
      wrap._chartInit = true;
      var title = wrap.getAttribute("data-title") || "";
      var canvas = wrap.querySelector(".chart-canvas");
      var status = wrap.querySelector(".chart-status");
      fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (r) {
          if (!r.ok) throw new Error("HTTP " + r.status);
          return r.json();
        })
        .then(function (data) {
          var obs = data.observations || [];
          if (status) status.remove();
          var chart = echarts.init(canvas);
          chart.setOption({
            title: { text: title || data.key || "", left: "center", textStyle: { fontSize: 14 } },
            tooltip: { trigger: "axis" },
            grid: { left: 48, right: 24, top: 40, bottom: 32 },
            xAxis: { type: "category", data: obs.map(function (o) { return o.date; }) },
            yAxis: { type: "value", name: data.units || "" },
            series: [{ type: "line", showSymbol: obs.length < 40, data: obs.map(function (o) { return o.value; }),
                       smooth: true, areaStyle: { opacity: 0.08 } }]
          });
          window.addEventListener("resize", function () { chart.resize(); });
        })
        .catch(function () {
          if (status) {
            status.className = "state state-error small chart-status";
            status.textContent = "The chart did not load. Refresh the page and try again.";
          }
        });
    });
  }

  function loadMaps() {
    if (typeof maplibregl === "undefined") return;
    document.querySelectorAll("[data-maplibre]").forEach(function (el) {
      if (el._mapInit) return;
      el._mapInit = true;
      var style = el.getAttribute("data-style");
      var points = [];
      try { points = JSON.parse(el.getAttribute("data-points") || "[]"); } catch (e) { points = []; }
      if (!style || !points.length) return;
      var map = new maplibregl.Map({ container: el, style: style, center: [points[0].lon, points[0].lat], zoom: 8 });
      map.addControl(new maplibregl.NavigationControl(), "top-right");
      var bounds = new maplibregl.LngLatBounds();
      points.forEach(function (p) {
        new maplibregl.Marker().setLngLat([p.lon, p.lat])
          .setPopup(new maplibregl.Popup().setText(p.name || ""))
          .addTo(map);
        bounds.extend([p.lon, p.lat]);
      });
      if (points.length > 1) map.fitBounds(bounds, { padding: 40, maxZoom: 12 });
    });
  }

  function loadLineCharts() {
    if (typeof echarts === "undefined") return;
    document.querySelectorAll("[data-line-chart]").forEach(function (wrap) {
      if (wrap._chartInit) return;
      wrap._chartInit = true;
      var canvas = wrap.querySelector(".chart-canvas");
      var lines = [];
      try { lines = JSON.parse(wrap.getAttribute("data-lines") || "[]"); } catch (e) { lines = []; }
      if (!lines.length || !canvas) return;
      var labels = [];
      lines.forEach(function (line) {
        (line.points || []).forEach(function (point) {
          if (labels.indexOf(point.date) === -1) labels.push(point.date);
        });
      });
      labels.sort();
      var chart = echarts.init(canvas);
      chart.setOption({
        tooltip: { trigger: "axis" },
        legend: { bottom: 0, type: "scroll" },
        grid: { left: 48, right: 16, top: 16, bottom: 48 },
        xAxis: { type: "category", data: labels },
        yAxis: { type: "value", scale: true },
        series: lines.map(function (line) {
          var byDate = {};
          (line.points || []).forEach(function (point) { byDate[point.date] = point.value; });
          return {
            name: line.name,
            type: "line",
            showSymbol: labels.length < 40,
            data: labels.map(function (label) {
              return Object.prototype.hasOwnProperty.call(byDate, label) ? byDate[label] : null;
            })
          };
        })
      });
      window.addEventListener("resize", function () { chart.resize(); });
    });
  }

  function loadSeasonality() {
    if (typeof echarts === "undefined") return;
    document.querySelectorAll("[data-seasonality-chart]").forEach(function (wrap) {
      if (wrap._chartInit) return;
      wrap._chartInit = true;
      var payload = {};
      try { payload = JSON.parse(wrap.getAttribute("data-seasonality") || "{}"); } catch (e) { return; }
      var months = payload.months || [];
      if (!months.length) return;
      var chart = echarts.init(wrap.querySelector(".chart-canvas"));
      chart.setOption({
        tooltip: { trigger: "axis" },
        legend: { data: ["Month average", String(payload.year || "Current")], top: 0 },
        grid: { left: 48, right: 24, top: 36, bottom: 32 },
        xAxis: { type: "category", data: months.map(function (m) { return m.label; }) },
        yAxis: { type: "value" },
        series: [
          { name: "Month average", type: "line", smooth: true,
            data: months.map(function (m) { return m.avg; }) },
          { name: String(payload.year || "Current"), type: "line", smooth: true,
            data: months.map(function (m) { return m.current; }) }
        ]
      });
      window.addEventListener("resize", function () { chart.resize(); });
    });
  }

  function bindPrint() {
    // CSP blocks javascript: links and on*= handlers, so print buttons use data-print.
    document.querySelectorAll("[data-print]").forEach(function (el) {
      if (el._printBound) return;
      el._printBound = true;
      el.addEventListener("click", function (ev) {
        ev.preventDefault();
        window.print();
      });
    });
  }

  function bindAutoSubmit() {
    document.querySelectorAll("[data-auto-submit]").forEach(function (el) {
      if (el._autoSubmit) return;
      el._autoSubmit = true;
      el.addEventListener("change", function () {
        if (el.form) el.form.submit();
      });
    });
  }

  function bindNavToggle() {
    var box = document.getElementById("nav-toggle");
    var btn = document.getElementById("nav-toggle-btn");
    if (!box || !btn || btn._navToggle) return;
    btn._navToggle = true;
    document.documentElement.classList.add("js");
    btn.hidden = false;
    function sync() {
      btn.setAttribute("aria-expanded", box.checked ? "true" : "false");
    }
    btn.addEventListener("click", function () {
      box.checked = !box.checked;
      sync();
    });
    box.addEventListener("change", sync);
    sync();
  }

  function bindCookTimer() {
    var btn = document.querySelector("[data-timer-start]");
    if (!btn || btn._timerBound) return;
    btn._timerBound = true;
    btn.addEventListener("click", function () {
      var wrap = document.querySelector("[data-timer-minutes]");
      var left = document.querySelector("[data-timer-left]");
      if (!wrap || !left) return;
      var remain = parseInt(wrap.getAttribute("data-timer-minutes"), 10) * 60;
      btn.disabled = true;
      var tick = setInterval(function () {
        remain -= 1;
        var m = Math.floor(remain / 60), s = remain % 60;
        left.textContent = m + ":" + (s < 10 ? "0" : "") + s;
        if (remain <= 0) { clearInterval(tick); left.textContent = "done"; }
      }, 1000);
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    bindNavToggle();
    bindPrint();
    bindAutoSubmit();
    bindCookTimer();
    loadCharts();
    loadSeasonality();
    loadPieCharts();
    loadLineCharts();
    loadMaps();
  });
  document.body.addEventListener("htmx:afterSettle", function () {
    bindNavToggle();
    bindPrint();
    bindAutoSubmit();
    bindCookTimer();
    loadCharts();
    loadSeasonality();
    loadPieCharts();
    loadLineCharts();
    loadMaps();
  });
})();
