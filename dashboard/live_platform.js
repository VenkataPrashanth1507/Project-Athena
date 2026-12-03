/* Athena NSE monitor: validated watchlist quotes plus native server-fed OHLCV candles. */
(function () {
  if (document.getElementById("live-platform")) return;
  var nav = document.querySelector(".nav");
  var main = document.querySelector("main");
  if (!nav || !main) return;

  var style = document.createElement("style");
  style.textContent = `
    .lp-layout{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(320px,1fr);gap:13px;margin-top:13px}
    .lp-panel{background:linear-gradient(155deg,#142532,#101b25);border:1px solid var(--line);border-radius:12px;padding:15px;min-width:0}
    .lp-toolbar{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
    .lp-toolbar button,.lp-toolbar select{background:#15313b;border:1px solid #355567;border-radius:8px;color:var(--t);padding:8px 11px;font:inherit;font-size:11px;cursor:pointer}
    .lp-muted{font-size:10px;color:var(--m);line-height:1.6}
    .lp-table{width:100%;border-collapse:collapse;white-space:nowrap;font-size:10px}
    .lp-table th{background:#1a2b38;color:#a9bdc9;padding:9px 8px;text-align:right;position:sticky;top:0}
    .lp-table td{padding:9px 8px;border-top:1px solid #263945;text-align:right}
    .lp-table th:first-child,.lp-table td:first-child{text-align:left}
    .lp-table tr{cursor:pointer}
    .lp-table tr:hover td{background:#1c303c}
    .lp-badge{display:inline-block;padding:4px 7px;border-radius:6px;border:1px solid #365063;color:#b8cbd5;font-size:9px}
    .lp-chart-wrap{height:560px;width:100%;position:relative;overflow:hidden}
    .lp-chart-widget{height:100%;width:100%;min-height:0}
    .lp-chart-module{display:flex;flex-direction:column;gap:9px;height:100%;min-height:0;color:#d9e5ec}
    .lp-chart-actions{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
    .lp-chart-actions button{background:#15313b;border:1px solid #355567;border-radius:7px;color:#d9e5ec;padding:6px 9px;font:inherit;font-size:10px;cursor:pointer}
    .lp-chart-actions button:hover{background:#214554;border-color:#5f91a5}
    .lp-chart-actions button[aria-pressed="true"]{background:#235042;border-color:#61c99d;color:#bff2da}
    .lp-chart-stage{position:relative;flex:1;min-height:250px;width:100%;overflow:hidden;border:1px solid #233a48;border-radius:9px;background:#0b1218}
    .lp-chart-canvas{display:block;width:100%;height:100%;background:#0b1218;border-radius:8px;touch-action:none;cursor:crosshair}
    .lp-chart-readout{display:flex;flex-wrap:wrap;gap:8px 14px;padding:8px 10px;background:#10202b;border:1px solid #263d4d;border-radius:8px;font-size:10px;color:#9fb3c0}
    .lp-chart-readout strong{color:#e5edf2;font-weight:650}
    .lp-pattern-panel{display:grid;grid-template-columns:minmax(0,1fr) minmax(220px,0.9fr);gap:9px;min-height:80px}
    .lp-pattern-list{display:flex;flex-wrap:wrap;gap:6px;align-content:flex-start;max-height:95px;overflow:auto}
    .lp-pattern-chip{display:flex;flex-direction:column;gap:2px;text-align:left;background:#142b35;border:1px solid #345161;border-radius:7px;padding:6px 8px;color:#d8e5eb;font:inherit;font-size:9px;cursor:pointer}
    .lp-pattern-chip.bull{border-color:#35745d}.lp-pattern-chip.bear{border-color:#865057}
    .lp-pattern-chip span{color:#9eb3bf;font-size:8px}
    .lp-pattern-empty{font-size:10px;color:#92a7b4;padding:4px 0}
    .lp-chart-module:fullscreen,.lp-chart-module.lp-chart-fullscreen{position:fixed;inset:0;z-index:99999;background:#0c1720;padding:16px;height:100vh;width:100vw;box-sizing:border-box;overflow:auto}
    .lp-chart-module:fullscreen .lp-chart-stage,.lp-chart-module.lp-chart-fullscreen .lp-chart-stage{min-height:0}
    .lp-chart-module:fullscreen .lp-chart-wrap,.lp-chart-module.lp-chart-fullscreen .lp-chart-wrap{height:calc(100vh - 210px)}
    .lp-chart-panel:fullscreen,.lp-chart-panel.lp-chart-fullscreen{position:fixed;inset:0;z-index:99999;background:#101b25;padding:18px;box-sizing:border-box;overflow:auto;border-radius:0}
    .lp-chart-panel:fullscreen .lp-chart-wrap,.lp-chart-panel.lp-chart-fullscreen .lp-chart-wrap{height:calc(100vh - 245px);min-height:420px}
    .lp-chart-panel:fullscreen .lp-chart-stage,.lp-chart-panel.lp-chart-fullscreen .lp-chart-stage{min-height:300px}
    .lp-chart-empty{min-height:240px;display:flex;align-items:center;justify-content:center;text-align:center;padding:24px}
    .lp-status{display:inline-flex;align-items:center;gap:7px;border:1px solid var(--line);border-radius:18px;padding:6px 9px;color:var(--m);font-size:10px}
    .lp-dot{width:7px;height:7px;border-radius:50%;background:#e9bd72}
    .lp-status.ok .lp-dot{background:#61c99d;box-shadow:0 0 8px #61c99d88}
    .lp-status.down .lp-dot{background:#ec8084}
    .lp-up{color:#61c99d}.lp-down{color:#ec8084}
    @media(max-width:980px){.lp-layout{grid-template-columns:1fr}}
    @media(max-width:620px){.lp-chart-wrap{height:360px}.lp-table{font-size:9px}}
  `;
  document.head.appendChild(style);

  // Reuse the existing primary Live Monitor navigation item. Keeping one
  // monitor prevents users from landing on the retired endpoint by mistake.
  var button = nav.querySelector('button[data-tab="live"]');
  if (!button) {
    button = document.createElement("button");
    button.type = "button";
    nav.appendChild(button);
  }
  button.type = "button";
  button.setAttribute("data-tab", "live-platform");
  button.setAttribute("aria-label", "Open the NSE market monitor");
  button.innerHTML = "<b>02</b> NSE Market Monitor";

  var section = document.createElement("section");
  section.className = "section";
  section.id = "live-platform";
  section.innerHTML =
    '<div class="head"><div><div class="eyebrow">02 / NSE MARKET DATA</div><h2>NSE research monitor</h2><p>NSE CM Market quote snapshots + official NSE Bhavcopy daily OHLCV candles. No broker account or API token.</p></div><span class="lp-status" id="lp-status"><i class="lp-dot"></i><span id="lp-status-text">CONNECTING</span></span></div>' +
    '<div class="cards" id="lp-kpis">' +
      '<div class="card"><div class="label">Research candidates</div><div class="value">—</div><div class="hint">Awaiting radar snapshot</div></div>' +
      '<div class="card"><div class="label">Quotes received</div><div class="value">—</div><div class="hint">NSE delayed snapshot</div></div>' +
      '<div class="card"><div class="label">Quote source</div><div class="value" style="font-size:14px">NSE CM Market</div><div class="hint">Official NSE MCP snapshot</div></div>' +
      '<div class="card"><div class="label">Radar EOD session</div><div class="value" style="font-size:15px">—</div><div class="hint">Candidate ranking date</div></div>' +
      '<div class="card"><div class="label">Last refresh</div><div class="value" style="font-size:15px">—</div><div class="hint">India time</div></div>' +
    '</div>' +
    '<div class="notice" id="lp-notice">Free research mode. NSE MCP quotes are delayed and intended for informational/educational use. No live prediction, AI training or trading signal is generated from this feed.</div>' +
    '<div class="lp-layout">' +
      '<div class="lp-panel"><div class="panel-head"><div><h3>Radar candidates · observed NSE quotes</h3><div class="desc">EOD research rank is shown separately from the current delayed quote.</div></div><div class="lp-toolbar"><span class="pill" id="lp-updated">Not refreshed</span><button id="lp-refresh" type="button">Refresh ↻</button></div></div>' +
        '<div class="tablewrap" style="max-height:560px"><table class="lp-table"><thead><tr><th>Symbol</th><th>Last price</th><th>Change</th><th>Day high / low</th><th>Volume</th><th>Quote as of</th><th>Radar</th></tr></thead><tbody id="lp-market-rows"><tr><td colspan="7" class="lp-muted">Waiting for the NSE market feed.</td></tr></tbody></table></div>' +
        '<div class="lp-muted" style="margin-top:9px">The Radar score comes from Athena’s separately generated end-of-day dataset. NSE MCP values are displayed only; they are not fed into a prediction or training model.</div>' +
      '</div>' +
      '<div class="lp-panel lp-chart-panel" id="lp-chart-panel"><div class="panel-head"><div><h3 id="lp-chart-title">NSE daily candlestick chart</h3><div class="desc" id="lp-chart-subtitle">Select a verified candidate to request official NSE Bhavcopy daily OHLCV history.</div></div><span class="lp-badge">NSE Bhavcopy · 1D</span></div>' +
        '<div class="lp-toolbar" style="margin-bottom:8px"><select id="lp-symbol-select" aria-label="Select instrument"><option value="">Select instrument</option></select><button id="lp-chart-refresh" type="button">Refresh history ↻</button></div>' +
        '<div class="lp-chart-wrap"><div id="lp-chart-container" class="lp-chart-widget"></div></div>' +
        '<div class="lp-muted" id="lp-chart-note" style="margin-top:8px">Interactive daily candles from NSE Bhavcopy MCP. Use wheel/pinch to zoom, drag to pan, and select a pattern to inspect the candles.</div>' +
      '</div>' +
    '</div>' +
    '<div class="lp-layout">' +
      '<div class="lp-panel"><h3>Data freshness & integrity</h3><div id="lp-freshness" class="lp-muted">No source timestamps received yet.</div></div>' +
      '<div class="lp-panel"><h3>Data boundaries</h3><div class="lp-muted">NSE CM Market MCP supplies delayed quote snapshots; NSE Bhavcopy MCP supplies daily end-of-day OHLCV history. The free MCP endpoints do not supply official five-minute OHLCV candles or a tick-by-tick stream. NSE&#39;s official 1- and 5-minute snapshot feed is a separate paid SFTP product. Missing values remain unavailable; quote samples are never turned into fabricated candles. NSE MCP data is for informational/educational use and is not licensed for AI/model training or commercial use.</div></div>' +
    '</div>' +
    '<div class="fine">NSE CM quotes refresh every 60 seconds while this monitor is selected and visible (when the NSE source cache is available). Daily Bhavcopy candles refresh from NSE after each trading day; use “Refresh history” to request the latest published daily series. The chart is 1D, not 5-minute. The chart supports pan, zoom, crosshair OHLCV inspection, heuristic pattern annotations, pop-out and fullscreen. The free Render service may sleep after 15 minutes without inbound activity and can take about a minute to wake.</div>';
  main.insertBefore(section, main.querySelector("footer"));

  var state = { selected: "", refreshing: false, chartSymbol: "", chartRequestId: 0 };
  function esc(value) {
    return String(value === null || value === undefined ? "—" : value)
      .replace(/[&<>"']/g, function (c) { return { "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[c]; });
  }
  function number(value, digits) {
    if (value === null || value === undefined || value === "" || !Number.isFinite(Number(value))) return "—";
    return Number(value).toLocaleString("en-IN", { minimumFractionDigits: digits || 0, maximumFractionDigits: digits === undefined ? 2 : digits });
  }
  function price(value) {
    if (value === null || value === undefined || value === "" || !Number.isFinite(Number(value))) return "—";
    return "₹" + number(value, 2);
  }
  function formatSourceTime(value) {
    if (!value) return "Time unknown";
    var stamp = Date.parse(value);
    if (!Number.isFinite(stamp)) return "Time unavailable";
    return new Date(stamp).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" });
  }
  function activate() {
    document.querySelectorAll(".section").forEach(function (node) { node.classList.toggle("active", node.id === "live-platform"); });
    document.querySelectorAll(".nav button").forEach(function (node) { node.classList.toggle("active", node === button); });
    refresh();
  }
  // dashboard_app.js handles the selected tab; this listener triggers an
  // immediate data refresh whenever the user opens the monitor.
  button.addEventListener("click", activate);

  function renderKpis(data) {
    var rows = [
      ["Research candidates", String(data.candidateCount || 0), "Verified EOD Radar list"],
      ["Quotes received", String(data.quotesReceived || 0) + " / " + String(data.candidateCount || 0), "NSE quote matches"],
      ["Quote source", data.source || "NSE CM Market MCP", data.dataMode === "request_time_exchange_snapshot" ? "Request-time exchange snapshot" : "Delayed informational snapshot"],
      ["Radar EOD session", data.radarSessionDate || "—", "Candidate ranking date"],
      ["Last refresh", data.capturedAt ? new Date(data.capturedAt).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" }) : "—", "Browser request time"]
    ];
    document.getElementById("lp-kpis").innerHTML = rows.map(function (r) {
      return '<div class="card"><div class="label">' + esc(r[0]) + '</div><div class="value" style="font-size:' + (r[0] === "Quote source" || r[0] === "Radar EOD session" || r[0] === "Last refresh" ? "14px" : "23px") + '">' + esc(r[1]) + '</div><div class="hint">' + esc(r[2]) + '</div></div>';
    }).join("");
    var status = document.getElementById("lp-status");
    var connected = data.status === "connected";
    status.classList.toggle("ok", connected);
    status.classList.toggle("down", !connected);
    document.getElementById("lp-status-text").textContent = connected ? "MARKET DATA AVAILABLE" : "MARKET DATA UNAVAILABLE";
  }

  function renderRows(data) {
    var body = document.getElementById("lp-market-rows");
    var rows = Array.isArray(data.rows) ? data.rows : [];
    if (!rows.length) {
      body.innerHTML = '<tr><td colspan="7" class="lp-muted">No eligible Radar candidates were returned.</td></tr>';
    } else {
      body.innerHTML = rows.map(function (row) {
        var changeClass = row.quoteAvailable && row.changePct > 0 ? "lp-up" : row.quoteAvailable && row.changePct < 0 ? "lp-down" : "";
        var change = !row.quoteAvailable || row.changePct === null || row.changePct === undefined ? "—" :
          (row.changePct > 0 ? "+" : "") + number(row.changePct, 2) + "%";
        return '<tr data-symbol="' + esc(row.symbol) + '">' +
          '<td><strong>' + esc(row.symbol) + '</strong><br><span class="lp-muted">' + esc(row.marketCapClass) + '</span></td>' +
          '<td>' + esc(row.quoteAvailable ? price(row.ltp) : "—") + (row.quoteAvailable ? "" : '<br><span class="lp-muted">No verified quote</span>') + '</td>' +
          '<td class="' + changeClass + '">' + esc(change) + '</td>' +
          '<td>' + esc(row.quoteAvailable ? price(row.high) + ' / ' + price(row.low) : "—") + '</td>' +
          '<td>' + esc(row.quoteAvailable ? number(row.volume, 0) : "—") + '</td>' +
          '<td>' + esc(formatSourceTime(row.sourceTimestamp)) + '</td>' +
          '<td><span class="lp-badge">' + esc(number(row.radarScore, 1)) + '</span></td></tr>';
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
    if (state.selected) loadChart(state.selected, false);
  }

  function renderFreshness(data) {
    var freshness = data.feedFreshness || {};
    var allStocks = freshness.allStocks || {};
    var items = [
      ["Quote source", data.source],
      ["Source data mode", data.dataMode],
      ["Provider status", data.providerStatus || data.sourceStatus || data.status],
      ["Radar EOD session", data.radarSessionDate],
      ["Radar build UTC", data.radarBuiltAt],
      ["Provider response time", freshness.responseTimestamp || data.capturedAt],
      ...(allStocks.available === undefined ? [] : [[ "NSE upstream cache available", String(allStocks.available) ], [ "NSE upstream last crawled", allStocks.lastCrawled || "Timestamp not supplied" ]]),
      ["Quotes with source timestamps", (freshness.quoteSourceTimestampCount ?? 0) + " / " + (freshness.quoteCount ?? 0)],
      ["Quote receipt", data.capturedAt]
    ];
    document.getElementById("lp-freshness").innerHTML = items.map(function (item) {
      return '<div class="stat"><span>' + esc(item[0]) + '</span><strong>' + esc(item[1]) + '</strong></div>';
    }).join("");
  }

  function drawCandles(symbol, candles) {
    var root = document.getElementById("lp-chart-container");
    root.innerHTML = "";
    var canvas = document.createElement("canvas");
    canvas.className = "lp-chart-canvas";
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", symbol + " NSE daily OHLCV candlestick chart");
    root.appendChild(canvas);

    var width = Math.max(320, root.clientWidth || 640);
    var height = Math.max(260, root.clientHeight || 430);
    var ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    var ctx = canvas.getContext("2d");
    if (!ctx) {
      root.textContent = "This browser could not create the NSE candle chart.";
      return;
    }
    ctx.scale(ratio, ratio);

    var left = 64, right = 18, top = 18, priceBottom = height - 82;
    var volumeTop = priceBottom + 14, volumeBottom = height - 28;
    var plotWidth = width - left - right;
    var plotHeight = priceBottom - top;
    var highs = candles.map(function (c) { return Number(c.high); });
    var lows = candles.map(function (c) { return Number(c.low); });
    var maxPrice = Math.max.apply(null, highs);
    var minPrice = Math.min.apply(null, lows);
    var range = Math.max(0.01, maxPrice - minPrice);
    maxPrice += range * 0.08;
    minPrice -= range * 0.08;
    range = maxPrice - minPrice;
    var maxVolume = Math.max(1, ...candles.map(function (c) { return Number(c.volume) || 0; }));

    ctx.fillStyle = "#0b1218";
    ctx.fillRect(0, 0, width, height);
    ctx.font = "10px system-ui";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (var grid = 0; grid <= 4; grid++) {
      var y = top + plotHeight * grid / 4;
      var value = maxPrice - range * grid / 4;
      ctx.strokeStyle = "#263945";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(left, y);
      ctx.lineTo(width - right, y);
      ctx.stroke();
      ctx.fillStyle = "#93a9b6";
      ctx.fillText(value.toLocaleString("en-IN", { maximumFractionDigits: 2 }), left - 8, y);
    }
    ctx.strokeStyle = "#263945";
    ctx.beginPath();
    ctx.moveTo(left, volumeTop - 5);
    ctx.lineTo(width - right, volumeTop - 5);
    ctx.stroke();

    var slot = plotWidth / candles.length;
    var candleWidth = Math.max(2, Math.min(12, slot * 0.62));
    candles.forEach(function (candle, index) {
      var x = left + slot * (index + 0.5);
      var open = Number(candle.open), high = Number(candle.high);
      var low = Number(candle.low), close = Number(candle.close);
      var rising = close >= open;
      var colour = rising ? "#61c99d" : "#ec8084";
      var yHigh = top + (maxPrice - high) / range * plotHeight;
      var yLow = top + (maxPrice - low) / range * plotHeight;
      var yOpen = top + (maxPrice - open) / range * plotHeight;
      var yClose = top + (maxPrice - close) / range * plotHeight;
      ctx.strokeStyle = colour;
      ctx.fillStyle = colour;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(x, yHigh);
      ctx.lineTo(x, yLow);
      ctx.stroke();
      var bodyTop = Math.min(yOpen, yClose);
      var bodyHeight = Math.max(1, Math.abs(yClose - yOpen));
      ctx.fillRect(x - candleWidth / 2, bodyTop, candleWidth, bodyHeight);

      var volume = Math.max(0, Number(candle.volume) || 0);
      var volumeHeight = (volume / maxVolume) * Math.max(3, volumeBottom - volumeTop);
      ctx.globalAlpha = 0.65;
      ctx.fillRect(x - candleWidth / 2, volumeBottom - volumeHeight, candleWidth, volumeHeight);
      ctx.globalAlpha = 1;
    });

    ctx.fillStyle = "#93a9b6";
    ctx.font = "10px system-ui";
    ctx.textAlign = "center";
    [0, Math.floor((candles.length - 1) / 2), candles.length - 1].forEach(function (index) {
      var candle = candles[index];
      if (!candle) return;
      var stamp = Date.parse(candle.timestamp);
      if (!Number.isFinite(stamp)) return;
      var label = new Date(stamp).toLocaleDateString("en-IN", {
        timeZone: "Asia/Kolkata", day: "2-digit", month: "short"
      });
      ctx.fillText(label, left + slot * (index + 0.5), height - 10);
    });
    ctx.textAlign = "left";
    ctx.fillStyle = "#93a9b6";
    ctx.fillText("VOLUME", 8, volumeTop + 8);
  }

  async function loadChart(symbol, force) {
    if (!symbol || (!force && state.chartSymbol === symbol)) return;
    state.chartSymbol = symbol;
    var requestId = ++state.chartRequestId;
    var title = document.getElementById("lp-chart-title");
    var subtitle = document.getElementById("lp-chart-subtitle");
    var root = document.getElementById("lp-chart-container");
    var note = document.getElementById("lp-chart-note");
    title.textContent = symbol + " · NSE daily candles";
    subtitle.textContent = "Fetching official NSE Bhavcopy daily OHLCV history…";
    root.innerHTML = '<div class="lp-chart-empty lp-muted">Requesting daily history from NSE Bhavcopy MCP…</div>';
    note.textContent = "End-of-day daily bars only. No external chart widget or broker market-data API is used.";
    try {
      var response = await fetch("/api/nse/daily-history?symbol=" + encodeURIComponent(symbol) + "&refresh=" + (force ? "1" : "0") + "&_=" + Date.now(), {
        cache: "no-store",
        credentials: "same-origin",
        headers: { Accept: "application/json", "Cache-Control": "no-cache" }
      });
      var data = await response.json();
      if (requestId !== state.chartRequestId) return;
      var candles = Array.isArray(data.candles) ? data.candles.filter(function (c) {
        return c && /^\d{4}-\d{2}-\d{2}$/.test(String(c.date || "")) &&
          [c.open, c.high, c.low, c.close, c.volume].every(function (v) {
            return v !== null && v !== undefined && Number.isFinite(Number(v));
          });
      }) : [];
      if (response.ok && candles.length) {
        drawCandles(symbol, candles);
        subtitle.textContent = "NSE Bhavcopy · Daily OHLCV · " + candles.length + " sessions";
        var last = candles[candles.length - 1];
        var corporateNote = data.corporateActionsStatus === "unavailable"
          ? "Corporate actions could not be verified: " + (data.corporateActionsWarning || "NSE lookup unavailable") + "."
          : data.corporateActionsStatus === "incomplete"
            ? "Corporate-action list may be incomplete: " + (data.corporateActionsWarning || "NSE warning returned") + "."
            : (data.corporateActions || []).length + " NSE corporate-action event(s) checked.";
        var matchedMoves = (data.corporateActionDiscontinuities || []).map(function (event) {
          return event.date + " " + event.actionType + " (" + number(event.changePct, 2) + "%)";
        });
        var unexplainedMoves = (data.unexplainedPriceDiscontinuities || []).map(function (event) {
          return event.date + " " + number(event.changePct, 2) + "%";
        });
        note.textContent = "Source: NSE Bhavcopy MCP · Latest published session: " + last.date +
          " · Retrieved: " + formatSourceTime(data.receivedAt) + " · " + corporateNote +
          (matchedMoves.length ? " Matched corporate-action price moves: " + matchedMoves.join(", ") + "." : "") +
          (unexplainedMoves.length ? " Unmatched moves over 20%: " + unexplainedMoves.join(", ") + "." : "") +
          " Raw daily prices are not adjusted; review corporate actions before comparing long-range returns.";
        return;
      }
      root.innerHTML = '<div class="lp-chart-empty lp-muted"></div>';
      var reason = data.error || "NSE Bhavcopy returned no valid daily OHLCV rows.";
      root.firstChild.textContent = reason;
      subtitle.textContent = "NSE daily history unavailable";
      note.textContent = "Status: " + (data.status || "history_unavailable") + " · " + reason;
    } catch (error) {
      if (requestId !== state.chartRequestId) return;
      root.innerHTML = '<div class="lp-chart-empty lp-muted"></div>';
      root.firstChild.textContent = "Unable to load NSE Bhavcopy history: " + error.message;
      subtitle.textContent = "NSE daily history request failed";
      note.textContent = "No external chart provider, broker API or synthetic candle data is substituted.";
    }
  }

  async function refresh() {
    if (state.refreshing) return;
    state.refreshing = true;
    var buttonRefresh = document.getElementById("lp-refresh");
    buttonRefresh.disabled = true;
    buttonRefresh.textContent = "Refreshing…";
    try {
      var response = await fetch("/api/live/free-research?limit=10&_=" + Date.now(), {
        cache: "no-store",
        credentials: "same-origin",
        headers: { Accept: "application/json", "Cache-Control": "no-cache" }
      });
      var data = await response.json();
      document.getElementById("lp-updated").textContent = data.capturedAt
        ? "Received " + new Date(data.capturedAt).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" }) : "No response";
      renderKpis(data);
      renderRows(data);
      renderFreshness(data);
      var notice = document.getElementById("lp-notice");
      if (data.status === "connected") {
        notice.textContent = data.quotesReceived + " of " + data.candidateCount + " EOD Radar candidates matched a verified EQ quote from " + (data.source || "the configured provider") + ". " + (data.expectedDelay || "Provider timestamps are shown where available.") + " Quotes are displayed for research only; no live prediction or trade signal is derived from them.";
      } else {
        notice.textContent = (data.error || "The configured quote provider returned no verified quote values.") + " The monitor is polling, but it will not carry forward stale prices or substitute an unverified source.";
      }
    } catch (error) {
      var status = document.getElementById("lp-status");
      status.classList.remove("ok");
      status.classList.add("down");
      document.getElementById("lp-status-text").textContent = "REQUEST FAILED";
      document.getElementById("lp-updated").textContent = "Refresh failed at " +
        new Date().toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" });
      document.getElementById("lp-notice").textContent =
        "Unable to retrieve the NSE snapshot. Previous rows, if any, may be stale. " + error.message;
    } finally {
      state.refreshing = false;
      buttonRefresh.disabled = false;
      buttonRefresh.textContent = "Refresh ↻";
    }
  }

  document.getElementById("lp-market-rows").addEventListener("click", function (event) {
    var row = event.target.closest("tr[data-symbol]");
    if (!row) return;
    var symbol = row.getAttribute("data-symbol");
    document.getElementById("lp-symbol-select").value = symbol;
    state.selected = symbol;
    loadChart(symbol);
  });
  document.getElementById("lp-symbol-select").addEventListener("change", function (event) {
    state.selected = event.target.value;
    loadChart(state.selected, true);
  });
  document.getElementById("lp-chart-refresh").addEventListener("click", function () {
    loadChart(state.selected, true);
  });
  document.getElementById("lp-refresh").addEventListener("click", refresh);
  window.setInterval(function () {
    if (document.visibilityState === "visible" && section.classList.contains("active")) refresh();
  }, 60_000);
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible" && section.classList.contains("active")) refresh();
  });
})();