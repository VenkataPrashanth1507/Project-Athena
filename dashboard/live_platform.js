/* Zero-budget Athena monitor: NSE MCP quotes plus separate delayed TradingView chart. */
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
    .lp-chart-wrap{height:430px;width:100%;position:relative;overflow:hidden}
    .lp-chart-widget{height:100%;width:100%}
    .lp-chart-widget iframe{width:100%!important;height:100%!important}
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
    '<div class="head"><div><div class="eyebrow">11 / ZERO-BUDGET MARKET DATA</div><h2>NSE research monitor</h2><p>Delayed NSE quote snapshots + a separate TradingView candlestick display.</p></div><span class="lp-status" id="lp-status"><i class="lp-dot"></i><span id="lp-status-text">CONNECTING</span></span></div>' +
    '<div class="cards" id="lp-kpis">' +
      '<div class="card"><div class="label">Research candidates</div><div class="value">—</div><div class="hint">Awaiting radar snapshot</div></div>' +
      '<div class="card"><div class="label">Quotes received</div><div class="value">—</div><div class="hint">NSE delayed snapshot</div></div>' +
      '<div class="card"><div class="label">Quote delay</div><div class="value" style="font-size:15px">1–3 min approx.</div><div class="hint">NSE MCP published delay</div></div>' +
      '<div class="card"><div class="label">Radar EOD session</div><div class="value" style="font-size:15px">—</div><div class="hint">Candidate ranking date</div></div>' +
      '<div class="card"><div class="label">Last refresh</div><div class="value" style="font-size:15px">—</div><div class="hint">India time</div></div>' +
    '</div>' +
    '<div class="notice" id="lp-notice">Free research mode. NSE MCP quotes are delayed and intended for informational/educational use. No live prediction, AI training or trading signal is generated from this feed.</div>' +
    '<div class="lp-layout">' +
      '<div class="lp-panel"><div class="panel-head"><div><h3>Radar candidates · observed NSE quotes</h3><div class="desc">EOD research rank is shown separately from the current delayed quote.</div></div><div class="lp-toolbar"><span class="pill" id="lp-updated">Not refreshed</span><button id="lp-refresh" type="button">Refresh ↻</button></div></div>' +
        '<div class="tablewrap" style="max-height:560px"><table class="lp-table"><thead><tr><th>Symbol</th><th>Last price</th><th>Change</th><th>Day high / low</th><th>Volume</th><th>Quote as of</th><th>Radar</th></tr></thead><tbody id="lp-market-rows"><tr><td colspan="7" class="lp-muted">Waiting for the NSE market feed.</td></tr></tbody></table></div>' +
        '<div class="lp-muted" style="margin-top:9px">The Radar score comes from Athena’s separately generated end-of-day dataset. NSE MCP values are displayed only; they are not fed into a prediction or training model.</div>' +
      '</div>' +
      '<div class="lp-panel"><div class="panel-head"><div><h3 id="lp-chart-title">Candlestick chart</h3><div class="desc" id="lp-chart-subtitle">Select a candidate to open its chart.</div></div><span class="lp-badge">TradingView · 5m</span></div>' +
        '<div class="lp-toolbar" style="margin-bottom:8px"><select id="lp-symbol-select" aria-label="Select instrument"><option value="">Select instrument</option></select></div>' +
        '<div class="lp-chart-wrap"><div id="lp-chart-container" class="lp-chart-widget"></div></div>' +
        '<div class="lp-muted" id="lp-chart-note" style="margin-top:8px">TradingView NSE widget data is delayed by approximately 15 minutes. The chart is a separate display source and is not consumed by Athena.</div>' +
      '</div>' +
    '</div>' +
    '<div class="lp-layout">' +
      '<div class="lp-panel"><h3>Data freshness & integrity</h3><div id="lp-freshness" class="lp-muted">No source timestamps received yet.</div></div>' +
      '<div class="lp-panel"><h3>What this free mode does not provide</h3><div class="lp-muted">No tick-by-tick stream, no verified 5-minute OHLCV API, no order-book depth, no market-impact estimate, and no calibrated live predictions. NSE MCP terms restrict this data to informational/educational use and do not grant permission to train AI models or algorithms with it.</div></div>' +
    '</div>' +
    '<div class="fine">Auto-refresh: every 60 seconds while this NSE Market Monitor is selected and the browser tab is visible. NSE quote snapshots are delayed/cached; this is not a tick-by-tick real-time feed. The free Render service may sleep after 15 minutes without inbound activity and can take about a minute to wake. Candlestick availability depends on TradingView coverage for the selected NSE symbol.</div>';
  main.insertBefore(section, main.querySelector("footer"));

  var state = { selected: "", refreshing: false, chartSymbol: "" };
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
      ["Quote delay", "1–3 min approx.", "NSE published MCP delay"],
      ["Radar EOD session", data.radarSessionDate || "—", "Candidate ranking date"],
      ["Last refresh", data.capturedAt ? new Date(data.capturedAt).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" }) : "—", "Browser request time"]
    ];
    document.getElementById("lp-kpis").innerHTML = rows.map(function (r) {
      return '<div class="card"><div class="label">' + esc(r[0]) + '</div><div class="value" style="font-size:' + (r[0] === "Quote delay" || r[0] === "Radar EOD session" || r[0] === "Last refresh" ? "14px" : "23px") + '">' + esc(r[1]) + '</div><div class="hint">' + esc(r[2]) + '</div></div>';
    }).join("");
    var status = document.getElementById("lp-status");
    var connected = data.status === "connected";
    status.classList.toggle("ok", connected);
    status.classList.toggle("down", !connected);
    document.getElementById("lp-status-text").textContent = connected ? "NSE DATA AVAILABLE" : "NSE DATA UNAVAILABLE";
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
    if (state.selected) loadChart(state.selected);
  }

  function renderFreshness(data) {
    var freshness = data.feedFreshness || {};
    var allStocks = freshness.allStocks || {};
    var items = [
      ["NSE source", data.source],
      ["Source data mode", data.dataMode],
      ["Radar EOD session", data.radarSessionDate],
      ["Radar build UTC", data.radarBuiltAt],
      ["All-stocks cache", allStocks.lastCrawled || "Timestamp not supplied"],
      ["Quotes with source timestamps", (freshness.quoteSourceTimestampCount ?? 0) + " / " + (freshness.quoteCount ?? 0)],
      ["Quote receipt", data.capturedAt]
    ];
    document.getElementById("lp-freshness").innerHTML = items.map(function (item) {
      return '<div class="stat"><span>' + esc(item[0]) + '</span><strong>' + esc(item[1]) + '</strong></div>';
    }).join("");
  }

  function loadChart(symbol) {
    if (!symbol || state.chartSymbol === symbol) return;
    state.chartSymbol = symbol;
    var title = document.getElementById("lp-chart-title");
    var subtitle = document.getElementById("lp-chart-subtitle");
    var root = document.getElementById("lp-chart-container");
    title.textContent = symbol + " · NSE candlesticks";
    subtitle.textContent = "TradingView · 5-minute interval · delayed data";
    root.innerHTML = "";
    var widget = document.createElement("div");
    widget.className = "tradingview-widget-container";
    widget.style.height = "100%";
    widget.style.width = "100%";
    var chart = document.createElement("div");
    chart.className = "tradingview-widget-container__widget";
    chart.style.height = "calc(100% - 32px)";
    chart.style.width = "100%";
    widget.appendChild(chart);
    var script = document.createElement("script");
    script.type = "text/javascript";
    script.src = "https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js";
    script.async = true;
    script.text = JSON.stringify({
      autosize: true,
      symbol: "NSE:" + symbol,
      interval: "5",
      timezone: "Asia/Kolkata",
      theme: "dark",
      style: "1",
      locale: "en",
      allow_symbol_change: true,
      hide_side_toolbar: true,
      withdateranges: true,
      save_image: false,
      calendar: false,
      support_host: "https://www.tradingview.com"
    });
    widget.appendChild(script);
    root.appendChild(widget);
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
        notice.textContent = data.quotesReceived + " of " + data.candidateCount + " EOD Radar candidates matched an NSE EQ quote. NSE publishes this MCP feed with approximately 1–3 minutes of delay. Quotes are shown for information only; no live prediction or trade signal is derived from them.";
      } else {
        notice.textContent = "NSE quote data is currently unavailable. The free MCP cache may be empty outside the session or temporarily unavailable. " + (data.error || "No fresh quote values received.");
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
    loadChart(state.selected);
  });
  document.getElementById("lp-refresh").addEventListener("click", refresh);
  window.setInterval(function () {
    if (document.visibilityState === "visible" && section.classList.contains("active")) refresh();
  }, 60_000);
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible" && section.classList.contains("active")) refresh();
  });
})();