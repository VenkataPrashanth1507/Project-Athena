/* Live intraday platform: completed 5-minute candles only; no synthetic quotes. */
(function () {
  if (document.getElementById("athena-live-platform")) return;
  var nav = document.querySelector(".nav");
  var main = document.querySelector("main");
  if (!nav || !main) return;

  var style = document.createElement("style");
  style.textContent = `
    .lp-layout{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(300px,1fr);gap:13px;margin-top:13px}
    .lp-panel{background:linear-gradient(155deg,#142532,#101b25);border:1px solid var(--line);border-radius:12px;padding:15px;min-width:0}
    .lp-toolbar{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
    .lp-toolbar button,.lp-toolbar select,.lp-export{background:#15313b;border:1px solid #355567;border-radius:8px;color:var(--t);padding:8px 11px;font:inherit;font-size:11px;cursor:pointer}
    .lp-muted{font-size:10px;color:var(--m);line-height:1.6}
    .lp-table{width:100%;border-collapse:collapse;white-space:nowrap;font-size:10px}
    .lp-table th{background:#1a2b38;color:#a9bdc9;padding:9px 8px;text-align:right;position:sticky;top:0}
    .lp-table td{padding:9px 8px;border-top:1px solid #263945;text-align:right}
    .lp-table th:first-child,.lp-table td:first-child{text-align:left}
    .lp-table tr{cursor:pointer}
    .lp-table tr:hover td{background:#1c303c}
    .lp-signal{display:inline-block;padding:4px 7px;border-radius:6px;font-size:9px;border:1px solid var(--line)}
    .lp-signal.bull{color:#79e0b4;border-color:#286a57;background:#12352c}
    .lp-signal.watch{color:#f0ce88;border-color:#69562f;background:#2b2519}
    .lp-signal.none{color:#aab9c2}
    .lp-signal.bad{color:#f29a9d;border-color:#693a42;background:#351d25}
    .lp-chart-wrap{position:relative;width:100%;height:390px}
    #lp-candles{width:100%;height:100%;display:block;touch-action:pan-y}
    .lp-chart-hover{min-height:18px;color:var(--m);font-size:10px;margin-top:5px;font-variant-numeric:tabular-nums}
    .lp-ledger{max-height:280px;overflow:auto}
    .lp-mini{font-size:9px;color:#90a5b4}
    .lp-status{display:inline-flex;align-items:center;gap:7px;border:1px solid var(--line);border-radius:18px;padding:6px 9px;color:var(--m);font-size:10px}
    .lp-dot{width:7px;height:7px;border-radius:50%;background:#e9bd72}
    .lp-status.ok .lp-dot{background:#61c99d;box-shadow:0 0 8px #61c99d88}
    .lp-status.down .lp-dot{background:#ec8084}
    @media(max-width:950px){.lp-layout{grid-template-columns:1fr}}
    @media(max-width:620px){.lp-chart-wrap{height:310px}.lp-table{font-size:9px}}
  `;
  document.head.appendChild(style);

  var button = document.createElement("button");
  button.type = "button";
  button.setAttribute("data-tab", "live-platform");
  button.innerHTML = "<b>11</b> Live Predictions";
  nav.appendChild(button);

  var section = document.createElement("section");
  section.className = "section";
  section.id = "live-platform";
  section.innerHTML =
    '<div class="head"><div><div class="eyebrow">11 / INTRADAY INTELLIGENCE</div><h2>Live predictions & candlesticks</h2><p>Verified Small-/Mid-cap NSE EQ candidates · completed 5-minute candles · exploratory signals</p></div><span class="lp-status" id="lp-status"><i class="lp-dot"></i><span id="lp-status-text">CONNECTING</span></span></div>' +
    '<div class="cards" id="lp-kpis">' +
      '<div class="card"><div class="label">Scanned candidates</div><div class="value">—</div><div class="hint">Awaiting candle feed</div></div>' +
      '<div class="card"><div class="label">Confirmed setups</div><div class="value">—</div><div class="hint">Five rule checks required</div></div>' +
      '<div class="card"><div class="label">Breakout watches</div><div class="value">—</div><div class="hint">Not entry confirmation</div></div>' +
      '<div class="card"><div class="label">Candle source</div><div class="value" style="font-size:14px">Not connected</div><div class="hint">Server-side token required</div></div>' +
      '<div class="card"><div class="label">Last scan</div><div class="value" style="font-size:14px">—</div><div class="hint">No live data received</div></div>' +
    '</div>' +
    '<div class="notice" id="lp-notice">No authenticated candle feed has been confirmed. Add the Upstox settings to the hosted server environment to activate this view. No price, candle or prediction is fabricated.</div>' +
    '<div class="lp-layout">' +
      '<div class="lp-panel"><div class="panel-head"><div><h3>Live signal scan</h3><div class="desc">Select any row to inspect its candlestick chart.</div></div><div class="lp-toolbar"><span class="pill" id="lp-updated">Not refreshed</span><button id="lp-refresh" type="button">Refresh scan ↻</button></div></div>' +
        '<div class="tablewrap" style="max-height:540px"><table class="lp-table"><thead><tr><th>Symbol</th><th>Signal</th><th>Checks</th><th>Last close</th><th>Radar</th><th>Liquidity</th></tr></thead><tbody id="lp-prediction-rows"><tr><td colspan="6" class="lp-muted">Waiting for an authenticated five-minute candle scan.</td></tr></tbody></table></div>' +
        '<div class="lp-muted" style="margin-top:9px">Radar score is a historical discovery heuristic, not a probability. The live signal is derived from completed candles and is not an order instruction.</div>' +
      '</div>' +
      '<div class="lp-panel"><div class="panel-head"><div><h3 id="lp-chart-title">Candlestick chart</h3><div class="desc" id="lp-chart-subtitle">Choose a verified candidate from the signal scan.</div></div><span class="pill">5-minute OHLCV</span></div>' +
        '<div class="lp-toolbar" style="margin-bottom:8px"><select id="lp-symbol-select" aria-label="Select instrument"><option value="">Select instrument</option></select><button id="lp-chart-refresh" type="button">Refresh chart</button></div>' +
        '<div class="lp-chart-wrap"><canvas id="lp-candles" aria-label="Five-minute candlestick chart"></canvas></div>' +
        '<div class="lp-chart-hover" id="lp-chart-hover">No candle data loaded.</div>' +
        '<div class="lp-muted" id="lp-chart-note">Only completed five-minute candles are drawn. The final incomplete bar is intentionally omitted.</div>' +
      '</div>' +
    '</div>' +
    '<div class="lp-layout">' +
      '<div class="lp-panel"><div class="panel-head"><div><h3>Latest signal diagnostics</h3><div class="desc">Rule-by-rule confirmation for the selected symbol.</div></div></div><div id="lp-diagnostics" class="lp-muted">Select a symbol to see its indicators and confirmation checks.</div></div>' +
      '<div class="lp-panel"><div class="panel-head"><div><h3>Frozen signal ledger</h3><div class="desc">Automatically stores each new completed-bar observation in this browser.</div></div><button class="lp-export" id="lp-export" type="button">Export JSON ↓</button></div><div class="lp-muted" id="lp-ledger-count">No snapshots recorded yet.</div><div class="lp-ledger" id="lp-ledger"></div><div class="lp-mini" style="margin-top:7px">Ledger is browser-local; it is not yet a shared server-side audit archive.</div></div>' +
    '</div>' +
    '<div class="fine">Feed design: Upstox API V3 intraday candles, refreshed by polling. Not tick-by-tick streaming. The current confirmation thresholds are unvalidated heuristics; the engine never approves a trade. A separate Trade Filter and real execution-risk checks remain mandatory.</div>';
  main.insertBefore(section, main.querySelector("footer"));

  var state = { scan: null, chartData: null, selected: "", poll: null };
  var LEDGER_KEY = "athena.live.signal.ledger.v1";
  var MAX_LEDGER = 1500;
  var chartCanvas = document.getElementById("lp-candles");
  var chartHover = document.getElementById("lp-chart-hover");

  function esc(value) {
    return String(value === null || value === undefined ? "—" : value)
      .replace(/[&<>"']/g, function (c) { return { "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[c]; });
  }
  function money(value) {
    if (value === null || value === undefined || value === "") return "—";
    return Number.isFinite(Number(value)) ? "₹" + Number(value).toLocaleString("en-IN", { maximumFractionDigits: 2 }) : "—";
  }
  function statusClass(signal) {
    if (signal === "BULLISH_SETUP") return "bull";
    if (signal === "BREAKOUT_WATCH") return "watch";
    if (signal === "DATA_UNAVAILABLE") return "bad";
    return "none";
  }
  function activate() {
    document.querySelectorAll(".section").forEach(function (node) { node.classList.toggle("active", node.id === "live-platform"); });
    document.querySelectorAll(".nav button").forEach(function (node) { node.classList.toggle("active", node === button); });
    if (!state.scan) refreshScan();
  }
  button.addEventListener("click", activate);
  document.querySelectorAll(".nav button[data-tab]").forEach(function (node) {
    if (node !== button) node.addEventListener("click", function () { section.classList.remove("active"); });
  });

  function renderKpis(data) {
    var count = Number(data.candidateCount || 0);
    var confirmed = Number(data.confirmedSetups || 0);
    var watches = Number(data.breakoutWatches || 0);
    var connected = data.status === "connected";
    var rows = [
      ["Scanned candidates", String(count), connected ? "Verified eligible candidates" : "Awaiting candle data"],
      ["Confirmed setups", String(confirmed), "All five checks passed"],
      ["Breakout watches", String(watches), "Not entry confirmation"],
      ["Candle source", connected ? "Upstox V3" : "Not connected", "5-minute completed OHLCV"],
      ["Last scan", data.capturedAt ? new Date(data.capturedAt).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" }) : "—", "India time"]
    ];
    document.getElementById("lp-kpis").innerHTML = rows.map(function (row) {
      return '<div class="card"><div class="label">' + esc(row[0]) + '</div><div class="value" style="font-size:' + (row[0] === "Candle source" || row[0] === "Last scan" ? "14px" : "23px") + '">' + esc(row[1]) + '</div><div class="hint">' + esc(row[2]) + '</div></div>';
    }).join("");
    var status = document.getElementById("lp-status");
    status.classList.toggle("ok", connected);
    status.classList.toggle("down", !connected);
    document.getElementById("lp-status-text").textContent = connected ? "CANDLE DATA RECEIVED" : "CANDLE FEED UNAVAILABLE";
  }

  function readLedger() {
    try {
      var data = JSON.parse(localStorage.getItem(LEDGER_KEY) || "[]");
      return Array.isArray(data) ? data : [];
    } catch (_) { return []; }
  }
  function saveLedger(rows) {
    try { localStorage.setItem(LEDGER_KEY, JSON.stringify(rows.slice(-MAX_LEDGER))); }
    catch (_) { document.getElementById("lp-ledger-count").textContent = "Browser storage is unavailable; signal snapshots were not saved."; }
  }
  function recordObservations(data) {
    if (!data || data.status !== "connected") return;
    var ledger = readLedger();
    var known = new Set(ledger.map(function (item) { return item.key; }));
    (data.rows || []).forEach(function (row) {
      if (!row.lastCompletedBarAt) return;
      var key = row.symbol + "|" + row.lastCompletedBarAt;
      if (known.has(key)) return;
      known.add(key);
      ledger.push({
        key: key,
        capturedAt: data.capturedAt,
        barAt: row.lastCompletedBarAt,
        symbol: row.symbol,
        marketCapClass: row.marketCapClass,
        signal: row.signal,
        checksPassed: row.checksPassed,
        lastClose: row.lastClose,
        radarScore: row.radarScore,
        liquidity: row.liquidity,
        provider: row.provider,
        engine: data.engine
      });
    });
    saveLedger(ledger);
    renderLedger();
  }
  function renderLedger() {
    var ledger = readLedger().slice().reverse();
    document.getElementById("lp-ledger-count").textContent = ledger.length + " frozen observations · browser-local";
    document.getElementById("lp-ledger").innerHTML = ledger.slice(0, 12).map(function (item) {
      return '<div class="stat"><span><strong>' + esc(item.symbol) + '</strong> · ' + esc(item.signal) + '<br><span class="lp-mini">' + esc(item.barAt) + '</span></span><strong>' + esc(item.checksPassed === null ? "—" : item.checksPassed + "/5") + '</strong></div>';
    }).join("") || '<div class="lp-muted">No completed-bar snapshots have been stored yet.</div>';
  }

  function renderPredictions(data) {
    state.scan = data;
    renderKpis(data);
    var radarAsOf = data.radarSessionDate ? "Radar EOD " + data.radarSessionDate : "Radar EOD date unavailable";
    document.getElementById("lp-updated").textContent = data.capturedAt
      ? "Scanned " + new Date(data.capturedAt).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" }) + " · " + radarAsOf : radarAsOf;
    var notice = document.getElementById("lp-notice");
    if (data.status === "connected") {
      notice.textContent = "Candle data received from " + data.source + ". " + data.candlesReceived + " of " + data.candidateCount + " candidates have a completed five-minute bar. Candidate selection uses " + radarAsOf + (data.radarBuiltAt ? " (dashboard built " + data.radarBuiltAt + ")" : "") + ". Signals are exploratory technical setups, not calibrated probabilities.";
      notice.className = "notice";
    } else {
      notice.textContent = "No authenticated five-minute candle data is available. Configure ATHENA_INTRADAY_PROVIDER=upstox_v3 and UPSTOX_ACCESS_TOKEN on the hosted server. Do not paste the token into this page or chat. " + (Array.isArray(data.rows) && data.rows[0] ? data.rows[0].reason : "");
      notice.className = "notice";
    }
    var tbody = document.getElementById("lp-prediction-rows");
    var rows = Array.isArray(data.rows) ? data.rows : [];
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="6" class="lp-muted">No eligible Small-/Mid-cap EQ candidates were available in the verified Radar snapshot.</td></tr>';
    } else {
      tbody.innerHTML = rows.map(function (row) {
        return '<tr data-symbol="' + esc(row.symbol) + '">' +
          '<td><strong>' + esc(row.symbol) + '</strong><br><span class="lp-mini">' + esc(row.marketCapClass) + '</span></td>' +
          '<td><span class="lp-signal ' + statusClass(row.signal) + '">' + esc(row.signal.replace(/_/g, " ")) + '</span></td>' +
          '<td>' + esc(row.checksPassed === null ? "—" : row.checksPassed + "/5") + '</td>' +
          '<td>' + esc(money(row.lastClose)) + '</td>' +
          '<td>' + esc(row.radarScore === null ? "—" : row.radarScore.toFixed(1)) + '</td>' +
          '<td>' + esc(row.liquidity) + '</td></tr>';
      }).join("");
    }
    var select = document.getElementById("lp-symbol-select");
    var previous = state.selected || select.value;
    select.innerHTML = '<option value="">Select instrument</option>' + rows.map(function (row) {
      return '<option value="' + esc(row.symbol) + '">' + esc(row.symbol) + ' · ' + esc(row.marketCapClass) + '</option>';
    }).join("");
    if (rows.some(function (row) { return row.symbol === previous; })) select.value = previous;
    else if (rows.length) select.value = rows[0].symbol;
    state.selected = select.value;
    recordObservations(data);
  }

  function renderDiagnostics(data) {
    var root = document.getElementById("lp-diagnostics");
    if (!data) { root.textContent = "No diagnostics available."; return; }
    var indicators = data.indicators || {};
    var checks = Array.isArray(data.checks) ? data.checks : [];
    var stats = [
      ["Provider / symbol", (data.provider || "not connected") + " / " + (data.symbol || "")],
      ["Engine status", data.status || "unavailable"],
      ["Completed bars", data.candles && data.candles.length],
      ["Last completed bar", data.sourceTimestamp || data.providerTimestamp],
      ["Last close", money(indicators.lastClose)],
      ["Opening-range high", money(indicators.openingRangeHigh)],
      ["EMA 9 / EMA 20", money(indicators.ema9) + " / " + money(indicators.ema20)],
      ["VWAP proxy", money(indicators.vwapProxy)],
      ["Latest volume / prior median", indicators.latestVolumeVsPrior20BarMedian === undefined ? "—" : indicators.latestVolumeVsPrior20BarMedian + "×"]
    ];
    root.innerHTML = stats.map(function (item) {
      return '<div class="stat"><span>' + esc(item[0]) + '</span><strong>' + esc(item[1]) + '</strong></div>';
    }).join("") + (checks.length ? checks.map(function (item) {
      return '<div class="stat"><span>' + esc(item.name) + '</span><strong class="' + (item.passed ? "pos" : "warn") + '">' + (item.passed ? "PASS" : "NOT PASSED") + '</strong></div>';
    }).join("") : "") + '<div class="lp-muted" style="margin-top:8px">' + esc(data.reason || data.error || (data.limitations || []).join(" ")) + '</div>';
  }

  var chartPlot = null;
  function drawCandles(candles) {
    var canvas = chartCanvas;
    var box = canvas.getBoundingClientRect();
    var width = Math.max(320, Math.floor(box.width || 680));
    var height = Math.max(250, Math.floor(box.height || 390));
    var dpr = window.devicePixelRatio || 1;
    canvas.width = Math.floor(width * dpr);
    canvas.height = Math.floor(height * dpr);
    var ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = "#0d1922";
    ctx.fillRect(0, 0, width, height);
    if (!candles || !candles.length) {
      ctx.fillStyle = "#90a5b4";
      ctx.font = "12px system-ui";
      ctx.fillText("No verified candles to display", 18, 34);
      chartPlot = null;
      return;
    }
    var left = 72, right = 14, top = 16, bottom = 30, volumeHeight = 66;
    var priceBottom = height - bottom - volumeHeight;
    var plotWidth = width - left - right;
    var highs = candles.map(function (c) { return Number(c.high); });
    var lows = candles.map(function (c) { return Number(c.low); });
    var min = Math.min.apply(null, lows);
    var max = Math.max.apply(null, highs);
    var pad = Math.max((max - min) * 0.08, max * 0.001);
    min -= pad; max += pad;
    var priceY = function (v) { return top + (max - v) / (max - min) * (priceBottom - top); };
    var maxVol = Math.max.apply(null, candles.map(function (c) { return Number(c.volume) || 0; }).concat([1]));
    var step = plotWidth / candles.length;
    var bodyWidth = Math.max(2, Math.min(11, step * 0.62));
    ctx.strokeStyle = "#243947";
    ctx.lineWidth = 1;
    ctx.fillStyle = "#91a5b2";
    ctx.font = "10px system-ui";
    for (var grid = 0; grid <= 4; grid++) {
      var y = top + grid * (priceBottom - top) / 4;
      ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(width - right, y); ctx.stroke();
      var val = max - grid * (max - min) / 4;
      ctx.fillText(val.toFixed(2), 4, y + 3);
    }
    candles.forEach(function (candle, index) {
      var x = left + index * step + step / 2;
      var yOpen = priceY(Number(candle.open));
      var yClose = priceY(Number(candle.close));
      var yHigh = priceY(Number(candle.high));
      var yLow = priceY(Number(candle.low));
      var up = Number(candle.close) >= Number(candle.open);
      var color = up ? "#61c99d" : "#ec8084";
      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x, yHigh); ctx.lineTo(x, yLow); ctx.stroke();
      ctx.fillStyle = color;
      var bodyTop = Math.min(yOpen, yClose);
      var bodyHeight = Math.max(1, Math.abs(yClose - yOpen));
      ctx.fillRect(x - bodyWidth / 2, bodyTop, bodyWidth, bodyHeight);
      var volHeight = (Number(candle.volume) || 0) / maxVol * (volumeHeight - 10);
      ctx.globalAlpha = 0.62;
      ctx.fillRect(x - bodyWidth / 2, height - bottom - volHeight, bodyWidth, volHeight);
      ctx.globalAlpha = 1;
    });
    ctx.strokeStyle = "#314956";
    ctx.beginPath(); ctx.moveTo(left, priceBottom + 7); ctx.lineTo(width - right, priceBottom + 7); ctx.stroke();
    var labels = 5;
    for (var j = 0; j <= labels; j++) {
      var idx = Math.min(candles.length - 1, Math.round(j * (candles.length - 1) / labels));
      var date = new Date(candles[idx].timestamp);
      var label = date.toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit" });
      var xLabel = left + idx * step + step / 2;
      ctx.fillStyle = "#90a5b4";
      ctx.fillText(label, Math.max(left, Math.min(width - right - 30, xLabel - 16)), height - 7);
    }
    ctx.fillStyle = "#8298a7"; ctx.fillText("VOLUME", left, height - bottom - volumeHeight + 11);
    chartPlot = { left: left, right: right, step: step, candles: candles };
  }

  async function loadChart(symbol) {
    if (!symbol) return;
    state.selected = symbol;
    document.getElementById("lp-chart-title").textContent = symbol + " · 5-minute candlesticks";
    document.getElementById("lp-chart-subtitle").textContent = "Loading verified intraday OHLCV…";
    chartHover.textContent = "Fetching completed candles…";
    try {
      var response = await fetch("/api/intraday/entry?symbol=" + encodeURIComponent(symbol), {
        credentials: "same-origin", headers: { Accept: "application/json" }
      });
      var data = await response.json();
      if (!response.ok && data.status === undefined) throw new Error("Candle endpoint returned HTTP " + response.status);
      state.chartData = data;
      document.getElementById("lp-chart-subtitle").textContent = data.provider
        ? data.provider + " · " + (data.candles ? data.candles.length : 0) + " completed bars"
        : "Provider unavailable · no fabricated candles";
      document.getElementById("lp-chart-note").textContent = data.reason || (Array.isArray(data.limitations) ? data.limitations.join(" ") : "Completed five-minute OHLCV; incomplete bar omitted.");
      drawCandles(Array.isArray(data.candles) ? data.candles : []);
      renderDiagnostics(data);
      if (data.candles && data.candles.length) {
        var last = data.candles[data.candles.length - 1];
        chartHover.textContent = "Latest completed bar " + last.timestamp + " · O " + money(last.open) + " H " + money(last.high) + " L " + money(last.low) + " C " + money(last.close) + " · Vol " + Number(last.volume).toLocaleString("en-IN");
      } else chartHover.textContent = data.reason || data.error || "Candle data unavailable. Check provider configuration.";
    } catch (error) {
      drawCandles([]);
      chartHover.textContent = "Chart unavailable: " + error.message;
      document.getElementById("lp-chart-subtitle").textContent = "Data request failed";
    }
  }

  async function refreshScan() {
    var refresh = document.getElementById("lp-refresh");
    refresh.disabled = true;
    refresh.textContent = "Scanning…";
    try {
      var response = await fetch("/api/live/predictions?limit=10", {
        credentials: "same-origin", headers: { Accept: "application/json" }
      });
      var data = await response.json();
      renderPredictions(data);
      if (state.selected) await loadChart(state.selected);
    } catch (error) {
      document.getElementById("lp-notice").textContent = "Live prediction endpoint unavailable: " + error.message;
      document.getElementById("lp-status-text").textContent = "SCAN FAILED";
    } finally {
      refresh.disabled = false;
      refresh.textContent = "Refresh scan ↻";
    }
  }

  document.getElementById("lp-prediction-rows").addEventListener("click", function (event) {
    var row = event.target.closest("tr[data-symbol]");
    if (!row) return;
    var symbol = row.getAttribute("data-symbol");
    document.getElementById("lp-symbol-select").value = symbol;
    loadChart(symbol);
  });
  document.getElementById("lp-symbol-select").addEventListener("change", function (event) { loadChart(event.target.value); });
  document.getElementById("lp-refresh").addEventListener("click", refreshScan);
  document.getElementById("lp-chart-refresh").addEventListener("click", function () { loadChart(state.selected); });
  document.getElementById("lp-export").addEventListener("click", function () {
    var content = JSON.stringify({ exportedAt: new Date().toISOString(), ledger: readLedger() }, null, 2);
    var url = URL.createObjectURL(new Blob([content], { type: "application/json" }));
    var link = document.createElement("a");
    link.href = url; link.download = "athena-live-signal-ledger.json"; link.click();
    URL.revokeObjectURL(url);
  });
  renderLedger();
  window.addEventListener("resize", function () {
    if (state.chartData) drawCandles(Array.isArray(state.chartData.candles) ? state.chartData.candles : []);
  });
  window.setInterval(function () {
    if (document.visibilityState === "visible" && section.classList.contains("active")) {
      refreshScan();
    }
  }, 60_000);
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible" && section.classList.contains("active")) refreshScan();
  });
})();