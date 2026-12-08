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
    .lp-toolbar #lp-chart-refresh{width:32px;height:32px;min-width:32px;padding:0;display:inline-flex;align-items:center;justify-content:center;border-radius:9px;font-size:17px;line-height:1}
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
    .lp-chart-canvas{display:block;width:100%;height:100%;background:#0b1218;border-radius:8px;touch-action:none;cursor:crosshair;outline:none}
    .lp-chart-canvas:focus-visible{outline:2px solid #eacb82;outline-offset:-3px}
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
    .lp-chart-panel:fullscreen,.lp-chart-panel.lp-chart-fullscreen{position:fixed;inset:0;z-index:99999;background:#0a151e;padding:12px 16px;box-sizing:border-box;overflow:hidden;border-radius:0;width:100vw;height:100vh;height:100dvh;display:flex;flex-direction:column;gap:9px}
    .lp-chart-panel:fullscreen .panel-head,.lp-chart-panel.lp-chart-fullscreen .panel-head,.lp-chart-panel:fullscreen>.lp-toolbar,.lp-chart-panel.lp-chart-fullscreen>.lp-toolbar{flex:0 0 auto}
    .lp-chart-panel:fullscreen .lp-chart-wrap,.lp-chart-panel.lp-chart-fullscreen .lp-chart-wrap{flex:1 1 auto;height:auto;min-height:0;width:100%;overflow:hidden}
    .lp-chart-panel:fullscreen #lp-chart-container,.lp-chart-panel.lp-chart-fullscreen #lp-chart-container,.lp-chart-panel:fullscreen .lp-chart-widget,.lp-chart-panel.lp-chart-fullscreen .lp-chart-widget,.lp-chart-panel:fullscreen .lp-chart-module,.lp-chart-panel.lp-chart-fullscreen .lp-chart-module{height:100%;min-height:0}
    .lp-chart-panel:fullscreen .lp-chart-module,.lp-chart-panel.lp-chart-fullscreen .lp-chart-module{gap:10px}
    .lp-chart-panel:fullscreen .lp-chart-stage,.lp-chart-panel.lp-chart-fullscreen .lp-chart-stage{flex:1 1 auto;min-height:0;border-color:#385160;border-radius:10px}
    .lp-chart-panel:fullscreen .lp-chart-actions,.lp-chart-panel.lp-chart-fullscreen .lp-chart-actions{gap:8px}
    .lp-chart-panel:fullscreen .lp-chart-actions button,.lp-chart-panel.lp-chart-fullscreen .lp-chart-actions button{font-size:12px;padding:8px 12px;min-height:34px}
    .lp-chart-panel:fullscreen .lp-chart-readout,.lp-chart-panel.lp-chart-fullscreen .lp-chart-readout{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:8px;padding:10px 12px;font-size:11px}
    .lp-chart-panel:fullscreen .lp-chart-readout>span,.lp-chart-panel.lp-chart-fullscreen .lp-chart-readout>span{display:flex;flex-direction:column;gap:3px}
    .lp-chart-panel:fullscreen .lp-chart-readout strong,.lp-chart-panel.lp-chart-fullscreen .lp-chart-readout strong{font-size:14px}
    .lp-chart-panel:fullscreen .lp-pattern-panel,.lp-chart-panel.lp-chart-fullscreen .lp-pattern-panel{flex:0 0 auto;max-height:14vh;overflow:auto}
    .lp-chart-panel:fullscreen #lp-chart-note,.lp-chart-panel.lp-chart-fullscreen #lp-chart-note{flex:0 0 auto;max-height:5vh;overflow:auto;font-size:10px}
    .lp-chart-actions button[data-range][aria-pressed="true"]{background:#234e42;border-color:#61c99d;color:#c9f2df}
    .lp-chart-actions button[data-pan="true"][aria-pressed="true"]{background:#234e42;border-color:#61c99d;color:#c9f2df}
    .lp-chart-canvas.pan-enabled{cursor:grab}.lp-chart-canvas.pan-enabled:active{cursor:grabbing}
    @media(max-width:980px){.lp-chart-panel:fullscreen .lp-chart-readout,.lp-chart-panel.lp-chart-fullscreen .lp-chart-readout{grid-template-columns:repeat(4,minmax(0,1fr))}}
    @media(max-width:620px){.lp-chart-panel:fullscreen .lp-chart-readout,.lp-chart-panel.lp-chart-fullscreen .lp-chart-readout{grid-template-columns:repeat(2,minmax(0,1fr))}.lp-chart-panel:fullscreen,.lp-chart-panel.lp-chart-fullscreen{padding:8px}.lp-chart-panel:fullscreen .lp-chart-actions button,.lp-chart-panel.lp-chart-fullscreen .lp-chart-actions button{font-size:10px;padding:6px 8px}}
    .lp-chart-empty{min-height:240px;display:flex;align-items:center;justify-content:center;text-align:center;padding:24px}
    .lp-status{display:inline-flex;align-items:center;gap:7px;border:1px solid var(--line);border-radius:18px;padding:6px 9px;color:var(--m);font-size:10px}
    .lp-dot{width:7px;height:7px;border-radius:50%;background:#e9bd72}
    #lp-notice[hidden]{display:none!important}
    .lp-status.ok .lp-dot{background:#61c99d;box-shadow:0 0 8px #61c99d88}
    .lp-status.down .lp-dot{background:#ec8084}
    .lp-up{color:#61c99d}.lp-down{color:#ec8084}
    @media(max-width:980px){.lp-layout{grid-template-columns:1fr}}
    @media(max-width:620px){.lp-chart-wrap{height:620px}.lp-pattern-panel{grid-template-columns:1fr}.lp-table{font-size:9px}}

    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-panel,
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-ai-recommendation{background:var(--panel-gradient);border-color:var(--line);color:var(--t)}
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-toolbar button,
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-toolbar select,
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-chart-actions button{background:#fff;border-color:var(--line);color:var(--t)}
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-chart-stage,
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-chart-canvas{background:var(--chart-bg);border-color:var(--line)}
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-chart-module{color:var(--t)}
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-chart-readout{background:#f3f6f8;border-color:var(--line);color:var(--m)}
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-chart-readout strong{color:var(--t)}
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-pattern-chip{background:#f1f5f7;border-color:#cbd8df;color:#263742}
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-pattern-chip span,
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-muted{color:#657680}
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-table th{background:#eaf0f3;color:#43545f}
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-table td{border-top-color:#e1e7eb;color:#263742}
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-table tr:hover td{background:#eef4f6}
    .lp-ai-analysis{border:1px solid var(--line);border-radius:11px;padding:14px;background:var(--panel-gradient);color:var(--t);display:grid;gap:12px}
    .lp-ai-analysis[hidden]{display:none}
    .lp-ai-heading{display:flex;gap:9px;align-items:center;flex-wrap:wrap}
    .lp-ai-heading strong{font-size:13px}
    .lp-ai-asof{font-size:10px;color:var(--m)}
    .lp-ai-bias{border-radius:16px;padding:3px 8px;font-size:9px;font-weight:800;letter-spacing:.06em;border:1px solid var(--line)}
    .lp-ai-bias.bullish{color:var(--g);background:rgba(35,150,100,.09)}
    .lp-ai-bias.bearish{color:var(--r);background:rgba(210,70,80,.09)}
    .lp-ai-bias.neutral{color:var(--a);background:rgba(210,160,50,.09)}
    .lp-ai-summary{margin:0;font-size:11px;color:var(--m)}
    .lp-ai-recommendation{border:1px solid var(--line);border-radius:9px;padding:11px;background:rgba(110,140,160,.06)}
    .lp-ai-recommendation-title{font-size:12px}
    .lp-ai-recommendation p{font-size:10px;line-height:1.6;color:var(--m);margin:6px 0 10px}
    .lp-ai-levels,.lp-ai-metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
    .lp-ai-levels>div,.lp-ai-metrics>div{min-width:0;border:1px solid var(--line);border-radius:7px;padding:8px}
    .lp-ai-levels span,.lp-ai-metrics span{display:block;color:var(--m);font-size:9px}
    .lp-ai-levels strong,.lp-ai-metrics strong{display:block;margin-top:3px;font-size:11px;overflow-wrap:anywhere}
    .lp-ai-section,.lp-ai-warnings{font-size:10px;line-height:1.6}
    .lp-ai-section ul,.lp-ai-warnings ul{margin:5px 0 0;padding-left:18px;color:var(--m)}
    .lp-ai-section li,.lp-ai-warnings li{margin:3px 0}
    .lp-ai-warnings{border-top:1px solid var(--line);padding-top:9px;color:var(--a)}
    .lp-ai-loading,.lp-ai-error{font-size:10px;color:var(--m);margin:0}
    .lp-ai-error{color:var(--r)}
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-chart-module:fullscreen,
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-chart-module.lp-chart-fullscreen,
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-chart-panel:fullscreen,
    html[data-theme="light"] :is(#live-platform,#watchlist) .lp-chart-panel.lp-chart-fullscreen{background:#f3f6f8;border-color:var(--line)}
    #live-platform .lp-chart-actions button[data-ai-analysis="true"],
    #watchlist .lp-chart-actions button[data-ai-analysis="true"]{border-color:var(--c);color:var(--c);font-weight:750}
    #live-platform .lp-chart-actions button:disabled,
    #watchlist .lp-chart-actions button:disabled{opacity:.55;cursor:wait}
    @media(max-width:760px){.lp-ai-levels,.lp-ai-metrics{grid-template-columns:repeat(2,minmax(0,1fr))}}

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
      '<div class="card"><div class="label">Forecast discoveries</div><div class="value">—</div><div class="hint">Awaiting current forecast</div></div>' +
      '<div class="card"><div class="label">Quotes received</div><div class="value">—</div><div class="hint">NSE delayed snapshot</div></div>' +
      '<div class="card"><div class="label">Quote source</div><div class="value" style="font-size:14px">NSE CM Market</div><div class="hint">Official NSE MCP snapshot</div></div>' +
      '<div class="card"><div class="label">Target NSE session</div><div class="value" style="font-size:15px">—</div><div class="hint">Current forecast target</div></div>' +
      '<div class="card"><div class="label">Last refresh</div><div class="value" style="font-size:15px">—</div><div class="hint">India time</div></div>' +
    '</div>' +
    '<div class="notice" id="lp-notice" role="alert" aria-live="polite" hidden></div>' +
    '<div class="lp-layout">' +
      '<div class="lp-panel"><div class="panel-head"><div><h3>Forecast research discoveries · observed NSE quotes</h3><div class="desc">The latest frozen Daily Equity Setups research list, with live quotes shown separately.</div></div><div class="lp-toolbar"><span class="pill" id="lp-updated">Not refreshed</span><button id="lp-refresh" type="button">Refresh ↻</button></div></div>' +
        '<div class="tablewrap" style="max-height:560px"><table class="lp-table"><thead><tr><th>Symbol</th><th>Last price</th><th>Change</th><th>Day high / low</th><th>Volume</th><th>Quote as of</th><th>Consensus score</th></tr></thead><tbody id="lp-market-rows"><tr><td colspan="7" class="lp-muted">Waiting for the NSE market feed.</td></tr></tbody></table></div>' +
        '<div class="lp-muted" id="lp-candidate-footnote" style="margin-top:9px">The table will show the latest forecast research discoveries, not the historical Radar universe. Consensus scores are uncalibrated and are not probabilities or expected returns. NSE quotes are display-only.</div>' +
      '</div>' +
      '<div class="lp-panel lp-chart-panel" id="lp-chart-panel"><div class="panel-head"><div><h3 id="lp-chart-title">NSE daily candlestick chart</h3><div class="desc" id="lp-chart-subtitle">Select a verified candidate to request official NSE Bhavcopy daily OHLCV history.</div></div><div class="lp-toolbar"><span class="lp-badge" id="lp-chart-source-badge">AUTO · DAILY / 1m</span><span class="lp-badge" id="lp-chart-quote" title="Delayed NSE CM quote snapshot, shown separately from the daily candles">CM snapshot · waiting</span></div></div>' +
        '<div class="lp-toolbar" style="margin-bottom:8px"><select id="lp-symbol-select" aria-label="Select instrument"><option value="">Select instrument</option></select><select id="lp-timeframe-select" aria-label="Candlestick timeframe" title="Candlestick timeframe"><option value="AUTO" selected>Auto · Session</option><option value="1D">1D · Daily</option><option value="1m">1m · Minute</option><option value="2m">2m</option><option value="3m">3m</option><option value="5m">5m</option><option value="10m">10m</option><option value="15m">15m</option><option value="30m">30m</option></select><button id="lp-chart-refresh" type="button" aria-label="Refresh candlestick history" title="Refresh candlestick history">↻</button></div>' +
        '<div class="lp-chart-wrap"><div id="lp-chart-container" class="lp-chart-widget"></div></div>' +
        '<div class="lp-muted" id="lp-chart-note" style="margin-top:8px">Auto mode shows the latest completed daily candle outside market hours and switches to Upstox 1-minute candles during the regular NSE session. Choose a manual timeframe to override Auto.</div>' +
      '</div>' +
    '</div>' +
    '<div class="lp-layout">' +
      '<div class="lp-panel"><h3>Data freshness & integrity</h3><div id="lp-freshness" class="lp-muted">No source timestamps received yet.</div></div>' +
      '<div class="lp-panel"><h3>Data boundaries</h3><div class="lp-muted">NSE CM Market MCP supplies delayed quote snapshots; NSE Bhavcopy MCP supplies daily end-of-day OHLCV history. Intraday OHLCV candles are requested separately from Upstox Intraday Candle Data V3 using the server-side Analytics Token. Upstox minute candles are time-bucketed data refreshed once per minute, not tick-by-tick events or an order book. Missing values remain unavailable; quote samples are never converted into fabricated candles. NSE MCP data is for informational/educational use and is not licensed for AI/model training or commercial use.</div></div>' +
    '</div>' +
    '<div class="fine">The dashboard checks NSE CM delayed quote snapshots every 10 seconds while this monitor is selected and visible; the server reuses a 45-second cache and NSE’s upstream snapshot may be older still. This is not a promise of a new NSE tick every 10 seconds. Daily Bhavcopy candles are refreshed after the trading day and are never fabricated from delayed quote samples. The chart defaults to daily NSE Bhavcopy candles and also offers Upstox 1-, 3-, 5- and 15-minute OHLCV intervals with a one-minute refresh while the monitor is visible. Minute bars are not a tick stream; the newest interval may still be forming. The chart includes cursor-anchored zoom, smooth fractional drag-pan, right-side price scale, volume, crosshair OHLCV, pattern annotations, quick date ranges, pop-out and fullscreen. The free Render service may sleep after 15 minutes without inbound activity and can take about a minute to wake.</div>';
  main.insertBefore(section, main.querySelector("footer"));

  var state = { selected: "", selectedSeries: "EQ", refreshing: false, chartSymbol: "", chartInterval: "1D", chartMode: "AUTO", chartRequestId: 0, lastResearchData: null };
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
  // Official 2026 NSE cash-equity holidays. Update when NSE publishes the next annual circular.
  var NSE_CASH_HOLIDAYS = new Set([
    "2026-01-26", "2026-03-03", "2026-03-26",
    "2026-03-31", "2026-04-03", "2026-04-14", "2026-05-01",
    "2026-05-28", "2026-06-26", "2026-09-14", "2026-10-02",
    "2026-10-20", "2026-11-10", "2026-11-24", "2026-12-25"
  ]);
  function isNseCashSessionWindow() {
    var parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "Asia/Kolkata",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false
    }).formatToParts(new Date());
    var values = {};
    parts.forEach(function (part) { values[part.type] = part.value; });
    var sessionDate = values.year + "-" + values.month + "-" + values.day;
    if (values.weekday === "Sat" || values.weekday === "Sun" ||
        NSE_CASH_HOLIDAYS.has(sessionDate)) return false;
    var minutes = Number(values.hour) * 60 + Number(values.minute);
    return minutes >= 555 && minutes < 930;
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
    var targetSession = data.targetSession || "—";
    var rows = [
      ["Forecast discoveries", String(data.candidateCount || 0), data.discoveryStatus === "available" ? "Validated research-candidate list" : "Current forecast status: " + (data.discoveryStatus || "unavailable")],
      ["Quotes received", String(data.quotesReceived || 0) + " / " + String(data.candidateCount || 0), "NSE quote matches"],
      ["Quote source", data.source || "NSE CM Market MCP", "Delayed informational snapshot"],
      ["Target NSE session", targetSession, "Latest forecast target"],
      ["Last refresh", data.capturedAt ? new Date(data.capturedAt).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" }) : "—", "Browser request time"]
    ];
    document.getElementById("lp-kpis").innerHTML = rows.map(function (r) {
      return '<div class="card"><div class="label">' + esc(r[0]) + '</div><div class="value" style="font-size:' + (r[0] === "Quote source" || r[0] === "Target NSE session" || r[0] === "Last refresh" ? "14px" : "23px") + '">' + esc(r[1]) + '</div><div class="hint">' + esc(r[2]) + '</div></div>';
    }).join("");
    var status = document.getElementById("lp-status");
    var isConnected = data.status === "connected";
    var noCandidates = data.status === "no_candidates";
    var stale = data.status === "stale_forecast";
    status.classList.toggle("ok", isConnected || noCandidates);
    status.classList.toggle("down", !isConnected && !noCandidates && !stale);
    document.getElementById("lp-status-text").textContent = isConnected ? "NSE QUOTES AVAILABLE" :
      noCandidates ? "NO RESEARCH DISCOVERIES" :
      stale ? "FORECAST OUT OF DATE" :
      data.providerStatus === "upstream_cache_unavailable" ? "NSE UPSTREAM CACHE UNAVAILABLE" : "NSE DATA UNAVAILABLE";
  }

  function renderRows(data) {
    var body = document.getElementById("lp-market-rows");
    var rows = Array.isArray(data.rows) ? data.rows : [];
    if (!rows.length) {
      var emptyReason = data.staleReason || data.error || data.unavailableReason ||
        (data.status === "no_candidates"
          ? "No research discoveries were published for target session " + (data.targetSession || "—") + "."
          : "No verified forecast research candidates are available for the current target session.");
      body.innerHTML = '<tr><td colspan="7" class="lp-muted">' + esc(emptyReason) + '</td></tr>';
    } else {
      body.innerHTML = rows.map(function (row) {
        var changeClass = row.quoteAvailable && row.changePct > 0 ? "lp-up" : row.quoteAvailable && row.changePct < 0 ? "lp-down" : "";
        var change = !row.quoteAvailable || row.changePct === null || row.changePct === undefined ? "—" :
          (row.changePct > 0 ? "+" : "") + number(row.changePct, 2) + "%";
        var tier = row.candidateTier || "Research only";
        var agreement = row.rankerAgreement || "Ranker agreement not supplied";
        var entryStatus = String(row.entryStatus || "not_assessed").replace(/_/g, " ");
        var riskText = Array.isArray(row.riskFlags) && row.riskFlags.length
          ? row.riskFlags.join(" · ") : "No daily risk flags supplied";
        var scoreTitle = row.scoreType || "Uncalibrated RRF score; not a probability or expected return";
        var opportunityScore = row.entryOpportunityScore === null || row.entryOpportunityScore === undefined
          ? row.riskAdjustedResearchScore : row.entryOpportunityScore;
        var adjustedScore = opportunityScore === null || opportunityScore === undefined
          ? "—" : number(opportunityScore, 2);
        return '<tr data-symbol="' + esc(row.symbol) + '">' +
          '<td><strong>' + esc(row.rank) + '. ' + esc(row.symbol) + '</strong><br><span class="lp-muted">' + esc(row.marketCapClass) + ' · ' + esc(tier) + ' · ' + esc(agreement) + '<br>Entry gate: ' + esc(entryStatus) + '<br>Risk: ' + esc(riskText) + '</span></td>' +
          '<td>' + esc(row.quoteAvailable ? price(row.ltp) : "—") + (row.quoteAvailable ? "" : '<br><span class="lp-muted">No verified quote</span>') + '</td>' +
          '<td class="' + changeClass + '">' + esc(change) + '</td>' +
          '<td>' + esc(row.quoteAvailable ? price(row.high) + ' / ' + price(row.low) : "—") + '</td>' +
          '<td>' + esc(row.quoteAvailable ? number(row.volume, 0) : "—") + '</td>' +
          '<td>' + esc(formatSourceTime(row.sourceTimestamp)) + '</td>' +
          '<td><span class="lp-badge" title="' + esc(scoreTitle) + '">' + esc(number(row.consensusScore, 2)) + '</span><br><span class="lp-muted">Entry-opportunity score (heuristic): ' + esc(adjustedScore) + '</span></td></tr>';
      }).join("");
    }

    var footnote = document.getElementById("lp-candidate-footnote");
    if (footnote) {
      var target = data.targetSession || "not supplied";
      var asOf = data.discoveryAsOf || "not supplied";
      var published = data.forecastPublishedAt ? formatSourceTime(data.forecastPublishedAt) : "time unavailable";
      var paperCount = Number(data.paperTradeCandidateCount || 0);
      footnote.textContent = "Forecast " + (data.forecastDate || "date unavailable") +
        " · target session " + target + " · discovery evidence through " + asOf +
        " · published " + published + ". RRF and risk-adjusted priority are heuristic research rankings, not predictions. Entry gate is a separate daily-context screen; intraday confirmation, spread/depth and stop feasibility remain mandatory. " +
        paperCount + " paper-trade candidate(s) admitted; research discoveries are not trade approvals.";
    }

    var select = document.getElementById("lp-symbol-select");
    var previous = state.selected || select.value;
    select.innerHTML = '<option value="">Select forecast candidate</option>' + rows.map(function (row) {
      return '<option value="' + esc(row.symbol) + '">' + esc(row.rank) + '. ' + esc(row.symbol) + ' · ' + esc(row.marketCapClass) + '</option>';
    }).join("");
    if (rows.some(function (row) { return row.symbol === previous; })) select.value = previous;
    else if (rows.length) select.value = rows[0].symbol;
    state.selected = select.value;

    if (state.selected) {
      loadChart(state.selected, false);
    } else {
      state.chartSymbol = "";
      document.getElementById("lp-chart-title").textContent = "No forecast candidate selected";
      document.getElementById("lp-chart-subtitle").textContent = "The chart follows the current forecast research list.";
      document.getElementById("lp-chart-container").innerHTML = '<div class="lp-chart-empty lp-muted">No current forecast candidate is available to chart.</div>';
      document.getElementById("lp-chart-quote").textContent = "CM quote · unavailable";
    }
  }

  function renderFreshness(data) {
    var freshness = data.feedFreshness || {};
    var allStocks = freshness.allStocks || {};
    var items = [
      ["Candidate source", data.candidateSource],
      ["Forecast date", data.forecastDate],
      ["Target NSE session", data.targetSession],
      ["Discovery data as of", data.discoveryAsOf],
      ["Forecast batch", data.forecastBatchId],
      ["Forecast published", data.forecastPublishedAt],
      ["Model status", data.modelStatus],
      ["Paper-trade gate", data.tradeFilterStatus],
      ["Quote source", data.source],
      ["Source data mode", data.dataMode],
      ["Provider status", data.providerStatus || data.sourceStatus || data.status],
      ["Provider response time", freshness.responseTimestamp || data.capturedAt],
      ...(allStocks.available === undefined ? [] : [[ "NSE upstream cache available", String(allStocks.available) ], [ "NSE upstream last crawled", allStocks.lastCrawled || "Timestamp not supplied" ]]),
      ["Quotes with source timestamps", (freshness.quoteSourceTimestampCount ?? 0) + " / " + (freshness.quoteCount ?? 0)],
      ["Quote receipt", data.capturedAt]
    ];
    document.getElementById("lp-freshness").innerHTML = items.map(function (item) {
      return '<div class="stat"><span>' + esc(item[0]) + '</span><strong>' + esc(item[1]) + '</strong></div>';
    }).join("");
  }

  
  function updateMonitorNotice(data, httpStatus) {
    var notice = document.getElementById("lp-notice");
    if (!notice) return;
    var message = "";
    if (data && data.status === "stale_forecast") {
      message = data.staleReason || "The latest forecast does not target the current or a future NSE session.";
    } else if (data && data.status !== "connected" && data.status !== "no_candidates") {
      message = data.error || data.unavailableReason ||
        (data.providerStatus === "upstream_cache_unavailable"
          ? "NSE CM Market's upstream all-stocks cache is unavailable. Athena cannot force the provider's crawler to refresh."
          : "The NSE CM Market provider returned no verified quote data.");
    }
    if (!message && httpStatus && httpStatus >= 400) {
      message = "The NSE market snapshot endpoint returned HTTP " + httpStatus + ".";
    }
    if (!message && !data) {
      message = "The NSE market snapshot has not returned a usable response.";
    }
    notice.textContent = message;
    notice.hidden = !message;
  }

  function updateChartQuote(data) {
    var badge = document.getElementById("lp-chart-quote");
    if (!badge) return;
    var rows = Array.isArray(data && data.rows) ? data.rows : [];
    var row = rows.find(function (item) { return item.symbol === state.selected; });
    if (row && row.quoteAvailable) {
      badge.textContent = "CM quote · " + formatSourceTime(row.sourceTimestamp);
      badge.title = "Delayed NSE CM Market quote for " + row.symbol +
        ". Source timestamp: " + (row.sourceTimestamp || "not supplied") +
        ". Received: " + (row.receivedAt || data.capturedAt || "not supplied");
    } else {
      badge.textContent = "CM quote · unavailable";
      badge.title = state.selected
        ? "No verified NSE CM Market quote is available for " + state.selected + "."
        : "Select a Radar candidate to inspect its separate delayed NSE CM Market quote.";
    }
  }

  async function refresh() {
    if (state.refreshing) return;
    state.refreshing = true;
    var refreshButton = document.getElementById("lp-refresh");
    var updated = document.getElementById("lp-updated");
    var status = document.getElementById("lp-status");
    var statusText = document.getElementById("lp-status-text");
    if (refreshButton) {
      refreshButton.disabled = true;
      refreshButton.textContent = "Checking…";
    }
    if (!state.lastResearchData && statusText) statusText.textContent = "CONNECTING";

    try {
      var response = await fetch("/api/live/free-research?limit=10&_=" + Date.now(), {
        method: "GET",
        credentials: "same-origin",
        cache: "no-store",
        headers: { Accept: "application/json", "Cache-Control": "no-cache" }
      });
      var data = await response.json().catch(function () { return null; });
      if (!data || typeof data !== "object") {
        throw new Error("NSE market endpoint returned an invalid JSON response (HTTP " + response.status + ").");
      }

      // A 503 can still contain a useful, structured status payload and EOD
      // candidate rows. Render it rather than leaving the panel at CONNECTING.
      state.lastResearchData = data;
      renderKpis(data);
      renderRows(data);
      renderFreshness(data);
      updateChartQuote(data);
      updateMonitorNotice(data, response.status);

      if (updated) {
        updated.textContent = data.capturedAt
          ? "Checked " + formatSourceTime(data.capturedAt)
          : "Checked · time unavailable";
      }
      if (!response.ok && data.status === "connected") {
        updateMonitorNotice(data, response.status);
      }
    } catch (error) {
      var message = error instanceof Error ? error.message : String(error);
      if (status) {
        status.classList.remove("ok");
        status.classList.add("down");
      }
      if (statusText) statusText.textContent = "CONNECTION FAILED";
      updateMonitorNotice({ status: "data_unavailable", error: message }, 0);
      if (updated) updated.textContent = "Refresh failed · " + formatSourceTime(new Date().toISOString());
      var body = document.getElementById("lp-market-rows");
      if (body && !state.lastResearchData) {
        body.innerHTML = '<tr><td colspan="7" class="lp-muted">' + esc(message) + '</td></tr>';
      }
    } finally {
      state.refreshing = false;
      if (refreshButton) {
        refreshButton.disabled = false;
        refreshButton.textContent = "Refresh ↻";
      }
    }
  }

  function createInteractiveCandlestickChart(root, symbol, candles, options) {
    options = options || {};
    var standalone = Boolean(options.standalone);
    var timeframe = String(options.timeframe || "1D");
    var isIntraday = timeframe !== "1D";
    var disableAI = Boolean(options.disableAI);
    var analysisEndpoint = options.analysisEndpoint || "/api/analysis/candlestick";
    var series = String(options.series || "EQ");
    if (!Array.isArray(candles) || !candles.length) {
      root.textContent = "No verified NSE daily candles are available.";
      return;
    }

    var module = document.createElement("div");
    module.className = "lp-chart-module";
    var actions = document.createElement("div");
    actions.className = "lp-chart-actions";
    var stage = document.createElement("div");
    stage.className = "lp-chart-stage";
    var canvas = document.createElement("canvas");
    canvas.className = "lp-chart-canvas";
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", symbol + " interactive " + timeframe + " OHLCV candlestick chart. Use left and right arrow keys to inspect candles, plus and minus to zoom, and Home to reset.");
    canvas.tabIndex = 0;
    stage.appendChild(canvas);
    var readout = document.createElement("div");
    readout.className = "lp-chart-readout";
    readout.setAttribute("aria-live", "polite");
    var patternPanel = document.createElement("div");
    patternPanel.className = "lp-pattern-panel";
    var patternLeft = document.createElement("div");
    var patternHeading = document.createElement("div");
    patternHeading.className = "lp-muted";
    patternHeading.style.marginBottom = "5px";
    patternHeading.textContent = "Detected candle structures · select one to inspect";
    var patternList = document.createElement("div");
    patternList.className = "lp-pattern-list";
    var patternRight = document.createElement("div");
    patternRight.className = "lp-muted";
    patternRight.textContent = "Pattern scans are heuristic OHLC-shape observations. They are not calibrated probabilities or standalone buy/sell signals.";
    var analysisPanel = document.createElement("section");
    analysisPanel.className = "lp-ai-analysis";
    analysisPanel.hidden = true;
    analysisPanel.setAttribute("aria-live", "polite");
    patternLeft.appendChild(patternHeading);
    patternLeft.appendChild(patternList);
    patternPanel.appendChild(patternLeft);
    patternPanel.appendChild(patternRight);
    module.appendChild(actions);
    module.appendChild(stage);
    module.appendChild(readout);
    module.appendChild(patternPanel);
    module.appendChild(analysisPanel);
    root.innerHTML = "";
    root.appendChild(module);

    function addAction(label, title, onClick, pressed) {
      var button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      button.title = title;
      button.setAttribute("aria-label", title);
      if (pressed !== undefined) button.setAttribute("aria-pressed", pressed ? "true" : "false");
      button.addEventListener("click", onClick);
      actions.appendChild(button);
      return button;
    }

    var view = {
      count: Math.min(candles.length, Math.max(25, Math.min(63, candles.length))),
      start: 0,
      selected: candles.length - 1,
      hover: -1,
      hoverY: null,
      patternsVisible: true,
      dayOnly: false,
      panEnabled: true,
      futureBars: 8,
      drag: null,
      moved: false,
    };
    view.start = view.count >= candles.length
      ? 0
      : Math.max(0, candles.length - view.count + Math.min(view.futureBars, Math.round(view.count * 0.12)));
    var patterns = detectPatterns(candles);
    var patternButton;
    var fullscreenButton;
    var aiAnalysisButton;

    function formatPrice(value) {
      return Number(value).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
    function formatVolume(value) {
      var n = Number(value);
      if (!Number.isFinite(n)) return "—";
      if (n >= 10000000) return (n / 10000000).toFixed(2) + " Cr";
      if (n >= 100000) return (n / 100000).toFixed(2) + " L";
      if (n >= 1000) return (n / 1000).toFixed(1) + " K";
      return Math.round(n).toLocaleString("en-IN");
    }
    function shortDate(candle) {
      return candle.date || new Date(candle.timestamp).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" });
    }
    function chartToken(name, fallback) {
      var value = window.getComputedStyle(document.documentElement).getPropertyValue(name).trim();
      return value || fallback;
    }
    function clampView() {
      view.count = Math.max(1, Math.min(candles.length, Math.round(view.count)));
      // Keep the viewport fractional for smooth drag-pan. Reserve at most a few
      // future slots, but never allow the real history to disappear off-screen.
      var futureOffset = view.count >= candles.length
        ? 0
        : Math.min(view.futureBars, Math.max(1, Math.round(view.count * 0.12)));
      var maxStart = Math.max(0, Math.min(candles.length - 1, candles.length - view.count + futureOffset));
      view.start = Math.max(0, Math.min(maxStart, view.start));
    }
    function setSelected(index) {
      if (!Number.isFinite(index)) return;
      var selected = Math.max(0, Math.min(candles.length - 1, Math.round(index)));
      if (selected < view.start) view.start = selected;
      else if (selected >= view.start + view.count) view.start = selected - view.count + 1;
      clampView();
      view.selected = selected;
      updateReadout(view.selected);
    }
    function updateReadout(index) {
      var candle = candles[index];
      if (!candle) return;
      var previous = candles[index - 1];
      var change = previous && Number(previous.close) > 0
        ? ((Number(candle.close) / Number(previous.close)) - 1) * 100
        : null;
      var changeText = change === null ? "—" : (change >= 0 ? "+" : "") + change.toFixed(2) + "%";
      var items = [
        [isIntraday ? "Time" : "Date", shortDate(candle)],
        ["Open", "₹" + formatPrice(candle.open)],
        ["High", "₹" + formatPrice(candle.high)],
        ["Low", "₹" + formatPrice(candle.low)],
        ["Close", "₹" + formatPrice(candle.close)],
        ["Change", changeText],
        ["Volume", formatVolume(candle.volume)],
      ];
      readout.innerHTML = "";
      items.forEach(function (item) {
        var span = document.createElement("span");
        var strong = document.createElement("strong");
        strong.textContent = item[1];
        span.textContent = item[0] + " ";
        span.appendChild(strong);
        readout.appendChild(span);
      });
      var changeNode = readout.querySelector("span:nth-child(6) strong");
      if (changeNode) changeNode.style.color = change !== null && change >= 0 ? "#61c99d" : "#ec8084";
      var activePatterns = patterns.filter(function (pattern) { return pattern.index === index; });
      if (activePatterns.length) {
        patternRight.textContent = activePatterns.map(function (pattern) {
          return pattern.name + " (" + pattern.bias + "): " + pattern.reason;
        }).join(" ");
      } else {
        patternRight.textContent = "No detected candle pattern on " + shortDate(candle) +
          ". Pattern scans are heuristic OHLC-shape observations, not calibrated probabilities or standalone signals.";
      }
    }

    function renderPatterns() {
      patternList.innerHTML = "";
      if (!view.patternsVisible) {
        patternPanel.style.display = "none";
        return;
      }
      patternPanel.style.display = "grid";
      var visiblePatterns = view.dayOnly
        ? patterns.filter(function (pattern) { return pattern.index === view.selected; })
        : patterns.slice(-8).reverse();
      if (!visiblePatterns.length) {
        var empty = document.createElement("div");
        empty.className = "lp-pattern-empty";
        empty.textContent = "No supported patterns detected in this daily history window.";
        patternList.appendChild(empty);
      } else {
        visiblePatterns.forEach(function (pattern) {
          var chip = document.createElement("button");
          chip.type = "button";
          chip.className = "lp-pattern-chip " + (pattern.bias === "Bullish" ? "bull" : pattern.bias === "Bearish" ? "bear" : "");
          var name = document.createElement("strong");
          name.textContent = pattern.name;
          var meta = document.createElement("span");
          meta.textContent = pattern.date + " · " + pattern.bias;
          chip.appendChild(name);
          chip.appendChild(meta);
          chip.addEventListener("click", function () {
            if (view.dayOnly) {
              view.count = 1;
              view.start = pattern.index;
            } else {
              view.count = Math.min(candles.length, Math.max(20, Math.min(40, view.count)));
              view.start = Math.max(0, Math.min(candles.length - view.count, pattern.index - Math.floor(view.count / 2)));
            }
            view.hover = pattern.index;
            view.hoverY = null;
            setSelected(pattern.index);
            if (view.dayOnly) {
              previousDayButton.disabled = pattern.index <= 0;
              nextDayButton.disabled = pattern.index >= candles.length - 1;
            }
            draw();
          });
          patternList.appendChild(chip);
        });
      }
      patternRight.textContent = view.dayOnly
        ? "Single-session view for " + shortDate(candles[view.selected]) + ". " +
          visiblePatterns.length + " pattern(s) detected on this candle; context from surrounding sessions still matters."
        : patterns.length + " pattern occurrence(s) detected across " +
          candles.length + (isIntraday ? " intraday candles. " : " daily sessions. ") +
          "Shapes are descriptive only; trend, volume, corporate actions and context still matter.";
    }

    function coordinates(event) {
      var rect = canvas.getBoundingClientRect();
      return { x: event.clientX - rect.left, y: event.clientY - rect.top, width: rect.width, height: rect.height };
    }

    function draw() {
      clampView();
      var width = Math.max(320, stage.clientWidth || 640);
      var height = Math.max(280, stage.clientHeight || 380);
      var ratio = window.devicePixelRatio || 1;
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      canvas.style.width = "100%";
      canvas.style.height = "100%";
      var ctx = canvas.getContext("2d");
      if (!ctx) {
        stage.textContent = "This browser could not create the NSE candle chart.";
        return;
      }
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, width, height);
      ctx.fillStyle = chartToken("--chart-bg", "#0b1218");
      ctx.fillRect(0, 0, width, height);

      var left = 18, right = 78, top = 22, priceBottom = height - 88;
      var volumeTop = priceBottom + 14, volumeBottom = height - 27;
      var plotWidth = Math.max(80, width - left - right);
      var plotHeight = Math.max(80, priceBottom - top);
      var visibleStart = Math.max(0, Math.floor(view.start));
      var visibleEnd = Math.min(candles.length, Math.ceil(view.start + view.count));
      var visible = candles.slice(visibleStart, visibleEnd);
      if (!visible.length) return;
      var highs = visible.map(function (item) { return Number(item.high); });
      var lows = visible.map(function (item) { return Number(item.low); });
      var maxPrice = Math.max.apply(null, highs);
      var minPrice = Math.min.apply(null, lows);
      var rawRange = Math.max(0.01, maxPrice - minPrice);
      maxPrice += rawRange * 0.08;
      minPrice -= rawRange * 0.08;
      var range = Math.max(0.01, maxPrice - minPrice);
      var maxVolume = Math.max(1, ...visible.map(function (item) { return Number(item.volume) || 0; }));
      var slot = plotWidth / view.count;
      var candleWidth = Math.max(2, Math.min(16, slot * 0.68));

      ctx.font = "10px system-ui";
      ctx.textBaseline = "middle";
      ctx.textAlign = "left";
      for (var grid = 0; grid <= 6; grid++) {
        var y = top + plotHeight * grid / 6;
        var value = maxPrice - range * grid / 6;
        ctx.strokeStyle = chartToken("--chart-grid", "#263945");
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(left, y);
        ctx.lineTo(width - right, y);
        ctx.stroke();
        ctx.fillStyle = chartToken("--chart-text", "#9ab0bd");
        ctx.fillText(formatPrice(value), width - right + 8, y);
      }
      ctx.strokeStyle = chartToken("--chart-grid-strong", "#304654");
      ctx.beginPath();
      ctx.moveTo(left, volumeTop - 7);
      ctx.lineTo(width - right, volumeTop - 7);
      ctx.stroke();
      ctx.fillStyle = chartToken("--chart-muted", "#7f96a4");
      ctx.textAlign = "left";
      ctx.fillText("VOLUME", 8, volumeTop + 8);

      var patternByIndex = new Map();
      patterns.forEach(function (pattern) {
        if (!patternByIndex.has(pattern.index)) patternByIndex.set(pattern.index, []);
        patternByIndex.get(pattern.index).push(pattern);
      });

      visible.forEach(function (candle, localIndex) {
        var globalIndex = visibleStart + localIndex;
        var x = left + slot * (globalIndex - view.start + 0.5);
        var open = Number(candle.open), high = Number(candle.high);
        var low = Number(candle.low), close = Number(candle.close);
        var rising = close >= open;
        var colour = rising ? chartToken("--chart-up", "#61c99d") : chartToken("--chart-down", "#ec8084");
        var yHigh = top + (maxPrice - high) / range * plotHeight;
        var yLow = top + (maxPrice - low) / range * plotHeight;
        var yOpen = top + (maxPrice - open) / range * plotHeight;
        var yClose = top + (maxPrice - close) / range * plotHeight;
        ctx.strokeStyle = colour;
        ctx.fillStyle = colour;
        ctx.lineWidth = 1.25;
        ctx.beginPath();
        ctx.moveTo(x, yHigh);
        ctx.lineTo(x, yLow);
        ctx.stroke();
        var bodyTop = Math.min(yOpen, yClose);
        var bodyHeight = Math.max(1.2, Math.abs(yClose - yOpen));
        ctx.fillRect(x - candleWidth / 2, bodyTop, candleWidth, bodyHeight);

        var volume = Math.max(0, Number(candle.volume) || 0);
        var volumeHeight = (volume / maxVolume) * Math.max(3, volumeBottom - volumeTop);
        ctx.globalAlpha = 0.62;
        ctx.fillStyle = colour;
        ctx.fillRect(x - candleWidth / 2, volumeBottom - volumeHeight, candleWidth, volumeHeight);
        ctx.globalAlpha = 1;

        if (view.patternsVisible && patternByIndex.has(globalIndex)) {
          var patternListForCandle = patternByIndex.get(globalIndex);
          var bullish = patternListForCandle.some(function (item) { return item.bias === "Bullish"; });
          var bearish = patternListForCandle.some(function (item) { return item.bias === "Bearish"; });
          var markerColour = bullish && !bearish ? chartToken("--chart-up", "#61c99d") : bearish && !bullish ? chartToken("--chart-down", "#ec8084") : chartToken("--chart-marker", "#e8c77a");
          ctx.fillStyle = markerColour;
          ctx.beginPath();
          ctx.arc(x, bullish && !bearish ? yLow + 11 : yHigh - 11, 3.5, 0, Math.PI * 2);
          ctx.fill();
        }

        if (globalIndex === view.selected) {
          ctx.strokeStyle = chartToken("--chart-highlight", "#eacb82");
          ctx.lineWidth = 1;
          ctx.setLineDash([3, 3]);
          ctx.strokeRect(x - slot / 2, top, slot, volumeBottom - top);
          ctx.setLineDash([]);
        }
      });

      ctx.fillStyle = chartToken("--chart-text", "#9ab0bd");
      ctx.textAlign = "center";
      ctx.font = "10px system-ui";
      var ticks = Math.min(7, visible.length);
      for (var tick = 0; tick < ticks; tick++) {
        var local = Math.round(tick * (visible.length - 1) / Math.max(1, ticks - 1));
        var item = visible[local];
        var globalIndex = visibleStart + local;
        var stamp = Date.parse(item.timestamp);
        var label = isIntraday
          ? String(item.date || (Number.isFinite(stamp) ? new Date(stamp).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false }) : ""))
          : Number.isFinite(stamp)
            ? new Date(stamp).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short" })
            : String(item.date || "");
        ctx.fillText(label, left + slot * (globalIndex - view.start + 0.5), height - 10);
      }

      // A subtle current-close guide mirrors the price marker in professional charting terminals.
      var latestIndex = candles.length - 1;
      if (latestIndex >= visibleStart && latestIndex < visibleEnd) {
        var latestClose = Number(candles[latestIndex].close);
        var latestY = top + (maxPrice - latestClose) / range * plotHeight;
        ctx.strokeStyle = chartToken("--chart-guide", "#16b99a");
        ctx.lineWidth = 1;
        ctx.setLineDash([2, 4]);
        ctx.beginPath();
        ctx.moveTo(left, latestY);
        ctx.lineTo(width - right, latestY);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = chartToken("--chart-guide-fill", "#0e9f86");
        ctx.fillRect(width - right + 2, latestY - 9, right - 4, 18);
        ctx.fillStyle = chartToken("--chart-guide-text", "#ffffff");
        ctx.textAlign = "center";
        ctx.fillText(formatPrice(latestClose), width - right / 2, latestY);
      }

      if (view.hover >= visibleStart && view.hover < visibleEnd) {
        var crossX = left + slot * (view.hover - view.start + 0.5);
        ctx.strokeStyle = chartToken("--chart-crosshair", "#b7c8d1");
        ctx.lineWidth = 1;
        ctx.setLineDash([4, 4]);
        ctx.beginPath();
        ctx.moveTo(crossX, top);
        ctx.lineTo(crossX, volumeBottom);
        if (Number.isFinite(view.hoverY) && view.hoverY >= top && view.hoverY <= priceBottom) {
          ctx.moveTo(left, view.hoverY);
          ctx.lineTo(width - right, view.hoverY);
        }
        ctx.stroke();
        ctx.setLineDash([]);
        if (Number.isFinite(view.hoverY) && view.hoverY >= top && view.hoverY <= priceBottom) {
          var hoverPrice = maxPrice - ((view.hoverY - top) / plotHeight) * range;
          ctx.fillStyle = chartToken("--chart-crosshair-fill", "#526b79");
          ctx.fillRect(width - right + 2, view.hoverY - 9, right - 4, 18);
          ctx.fillStyle = chartToken("--chart-guide-text", "#ffffff");
          ctx.textAlign = "center";
          ctx.fillText(formatPrice(hoverPrice), width - right / 2, view.hoverY);
        }
      }
    }

    function indexAt(x) {
      var width = Math.max(320, stage.clientWidth || 640);
      var left = 18, right = 78;
      var plotWidth = Math.max(80, width - left - right);
      var ratio = Math.max(0, Math.min(1, (x - left) / plotWidth));
      return Math.max(0, Math.min(candles.length - 1, Math.floor(view.start + ratio * view.count)));
    }

    function zoom(factor, anchorX) {
      var oldCount = view.count;
      var nextCount = Math.max(Math.min(5, candles.length), Math.min(candles.length, Math.round(oldCount * factor)));
      if (nextCount === oldCount) return;
      var width = Math.max(320, stage.clientWidth || 640);
      var left = 18, right = 78;
      var plotWidth = Math.max(80, width - left - right);
      var anchorRatio = Number.isFinite(anchorX)
        ? Math.max(0, Math.min(1, (anchorX - left) / plotWidth))
        : 0.5;
      // Preserve the exact data coordinate beneath the cursor/viewport centre.
      var anchorDataIndex = view.start + anchorRatio * oldCount;
      view.count = nextCount;
      view.start = anchorDataIndex - anchorRatio * nextCount;
      clampView();
      draw();
    }

    function fullscreen() {
      var panel = root.closest(".lp-chart-panel") || module;
      if (document.fullscreenElement === panel || panel.classList.contains("lp-chart-fullscreen")) {
        if (document.fullscreenElement === panel && document.exitFullscreen) {
          document.exitFullscreen().catch(function () {});
        } else {
          panel.classList.remove("lp-chart-fullscreen");
          fullscreenButton.textContent = "Fullscreen";
        }
      } else if (panel.requestFullscreen) {
        var request = panel.requestFullscreen();
        if (request && typeof request.catch === "function") {
          request.catch(function () { panel.classList.add("lp-chart-fullscreen"); fullscreenButton.textContent = "Exit fullscreen"; draw(); });
        }
      } else {
        panel.classList.add("lp-chart-fullscreen");
        fullscreenButton.textContent = "Exit fullscreen";
      }
      window.setTimeout(draw, 120);
    }

    function popout() {
      if (standalone) return;
      var popup = window.open("", "athena-candlestick-" + symbol, "popup=yes,width=1440,height=920,resizable=yes,scrollbars=yes");
      if (!popup) {
        window.alert("Pop-out was blocked. Allow pop-ups for the Athena dashboard and try again.");
        return;
      }
      var symbolJson = JSON.stringify(symbol).replace(/</g, "\\u003c");
      var candlesJson = JSON.stringify(candles).replace(/</g, "\\u003c");
      var renderSource = "(" + createInteractiveCandlestickChart.toString() + ")";
      var popupTheme = document.documentElement.getAttribute("data-theme") || "dark";
      var html = "<!doctype html><html data-theme='" + popupTheme + "'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>" +
        "<title>" + String(symbol).replace(/[&<>]/g, "") + " · NSE Daily Candles · Project Athena</title>" +
        "<style>:root{--chart-bg:#0b1218;--chart-grid:#263945;--chart-text:#9ab0bd;--chart-grid-strong:#304654;--chart-muted:#7f96a4;--chart-up:#61c99d;--chart-down:#ec8084;--chart-marker:#e8c77a;--chart-highlight:#eacb82;--chart-guide:#16b99a;--chart-guide-fill:#0e9f86;--chart-guide-text:#fff;--chart-crosshair:#b7c8d1;--chart-crosshair-fill:#526b79;--t:#d9e5ec;--m:#9eb3bf;--line:#263d4d;--control-bg:#15313b;--c:#62d8d0;--a:#e9bd72;--g:#61c99d;--r:#ec8084}html[data-theme='light']{color-scheme:light;--chart-bg:#fbfcfd;--chart-grid:#e1e7eb;--chart-text:#536571;--chart-grid-strong:#cbd5dc;--chart-muted:#6d7d88;--chart-up:#16845b;--chart-down:#c44953;--chart-marker:#9a6a12;--chart-highlight:#a16d13;--chart-guide:#087e8b;--chart-guide-fill:#087e8b;--chart-crosshair:#82929c;--chart-crosshair-fill:#536571;--t:#1c2a34;--m:#61727e;--line:#d8e1e7;--control-bg:#f3f6f8;--c:#087e8b;--a:#93651d;--g:#16845b;--r:#c44953}html,body{margin:0;height:100%;background:var(--chart-bg);color:var(--t);font:13px system-ui}body{padding:16px;box-sizing:border-box}.lp-chart-module{display:flex;flex-direction:column;gap:9px;height:calc(100vh - 32px)}.lp-chart-actions{display:flex;flex-wrap:wrap;gap:6px}.lp-chart-actions button{background:#15313b;border:1px solid #355567;border-radius:7px;color:#d9e5ec;padding:7px 10px;font:inherit;cursor:pointer}.lp-chart-actions button[aria-pressed=true]{background:#235042}.lp-chart-stage{position:relative;flex:1;min-height:260px;border:1px solid #233a48;border-radius:9px;background:#0b1218;overflow:hidden}.lp-chart-canvas{display:block;width:100%;height:100%;background:#0b1218;touch-action:none}.lp-chart-readout{display:flex;flex-wrap:wrap;gap:8px 14px;padding:9px;background:#10202b;border:1px solid #263d4d;border-radius:8px;font-size:11px;color:#9fb3c0}.lp-chart-readout strong{color:#e5edf2}.lp-pattern-panel{display:grid;grid-template-columns:minmax(0,1fr) minmax(220px,.9fr);gap:9px;max-height:110px;overflow:auto}.lp-pattern-list{display:flex;flex-wrap:wrap;gap:6px}.lp-pattern-chip{display:flex;flex-direction:column;gap:2px;text-align:left;background:#142b35;border:1px solid #345161;border-radius:7px;padding:6px 8px;color:#d8e5eb;font:inherit;font-size:9px;cursor:pointer}.lp-pattern-chip.bull{border-color:#35745d}.lp-pattern-chip.bear{border-color:#865057}.lp-pattern-chip span,.lp-muted{color:#9eb3bf;font-size:9px}.lp-chart-module:fullscreen{position:fixed;inset:0;background:#0c1720;padding:16px;height:100vh;width:100vw;box-sizing:border-box}.lp-chart-module:fullscreen .lp-chart-stage{min-height:0}html[data-theme='light'] body{background:#f3f6f8;color:#1c2a34}html[data-theme='light'] .lp-chart-stage,html[data-theme='light'] .lp-chart-canvas{background:var(--chart-bg);border-color:var(--line)}html[data-theme='light'] .lp-chart-actions button,html[data-theme='light'] .lp-chart-readout,html[data-theme='light'] .lp-pattern-chip{background:#fff;color:var(--t);border-color:var(--line)}html[data-theme='light'] .lp-chart-readout strong{color:var(--t)}html[data-theme='light'] .lp-muted,html[data-theme='light'] .lp-pattern-chip span{color:var(--m)}</style>" +
        "</head><body><h2 style='margin:0 0 10px'>" + String(symbol).replace(/[&<>]/g, "") + " · NSE Bhavcopy daily candlestick analysis</h2><div id='chart'></div>" +
        "<script>window.addEventListener('DOMContentLoaded',function(){(" + renderSource + ")(document.getElementById('chart')," +
        symbolJson + "," + candlesJson + ",{standalone:true});});" + "</" + "script></body></html>";
      popup.document.open();
      popup.document.write(html);
      popup.document.close();
      try { popup.focus(); } catch (_) {}
    }

    addAction("−", "Zoom out around the chart centre", function () { zoom(1.35); });
    addAction("+", "Zoom in around the chart centre", function () { zoom(0.74); });
    function setRange(sessions) {
      view.dayOnly = false;
      if (dayButton) dayButton.setAttribute("aria-pressed", "false");
      if (previousDayButton) previousDayButton.disabled = false;
      if (nextDayButton) nextDayButton.disabled = false;
      view.count = Math.min(candles.length, Math.max(5, sessions));
      view.start = view.count >= candles.length
        ? 0
        : Math.max(0, candles.length - view.count + Math.min(view.futureBars, Math.round(view.count * 0.12)));
      view.hover = -1;
      view.hoverY = null;
      setSelected(candles.length - 1);
      rangeButtons.forEach(function (button) {
        button.setAttribute("aria-pressed", Number(button.getAttribute("data-range")) === sessions ? "true" : "false");
      });
      renderPatterns();
      draw();
    }

    function addAnalysisText(parent, tag, className, value) {
      var element = document.createElement(tag);
      if (className) element.className = className;
      element.textContent = value === null || value === undefined || value === "" ? "—" : String(value);
      parent.appendChild(element);
      return element;
    }

    function renderAiAnalysis(report) {
      analysisPanel.innerHTML = "";
      analysisPanel.hidden = false;
      var heading = document.createElement("div");
      heading.className = "lp-ai-heading";
      addAnalysisText(heading, "strong", "", "Athena Technical Analysis Engine");
      var badge = addAnalysisText(heading, "span", "lp-ai-bias " + String(report.bias || "Neutral").toLowerCase(), String(report.bias || "Neutral").toUpperCase());
      badge.setAttribute("aria-label", "Technical bias: " + String(report.bias || "Neutral"));
      addAnalysisText(heading, "span", "lp-ai-asof", String(report.symbol || "") + " · " + String(report.timeframe || "1D") + " · " + String(report.asOf || "latest session"));
      analysisPanel.appendChild(heading);
      addAnalysisText(analysisPanel, "p", "lp-ai-summary", report.summary);
      if (report.recommendation) {
        var recommendation = document.createElement("div");
        recommendation.className = "lp-ai-recommendation";
        addAnalysisText(recommendation, "strong", "lp-ai-recommendation-title", report.recommendation.headline);
        addAnalysisText(recommendation, "p", "", report.recommendation.detail);
        var levels = document.createElement("div");
        levels.className = "lp-ai-levels";
        [
          ["Action", report.recommendation.action],
          ["Conditional trigger", report.recommendation.entryTrigger === null ? "Not provided" : "₹" + Number(report.recommendation.entryTrigger).toLocaleString("en-IN")],
          ["Invalidation", report.recommendation.invalidation === null ? "Not provided" : "₹" + Number(report.recommendation.invalidation).toLocaleString("en-IN")],
          ["Illustrative target", report.recommendation.illustrativeTarget === null ? "Not provided" : "₹" + Number(report.recommendation.illustrativeTarget).toLocaleString("en-IN")]
        ].forEach(function (item) {
          var cell = document.createElement("div");
          addAnalysisText(cell, "span", "", item[0]);
          addAnalysisText(cell, "strong", "", item[1]);
          levels.appendChild(cell);
        });
        recommendation.appendChild(levels);
        analysisPanel.appendChild(recommendation);
      }
      var indicators = report.indicators || {};
      var metricGrid = document.createElement("div");
      metricGrid.className = "lp-ai-metrics";
      [
        ["Evidence score", String(report.evidenceScore) + " pts · not probability"],
        ["Close", indicators.close === null ? "—" : "₹" + indicators.close],
        ["EMA20 / EMA50", (indicators.ema20 ?? "—") + " / " + (indicators.ema50 ?? "—")],
        ["RSI(14)", indicators.rsi14 ?? "—"],
        ["ATR(14)", indicators.atr14 ?? "—"],
        ["Volume vs 20D avg", indicators.volumeRatio20 === null ? "—" : Number(indicators.volumeRatio20).toFixed(2) + "x"],
        ["Support", (report.levels || {}).support ?? "—"],
        ["Resistance", (report.levels || {}).resistance ?? "—"]
      ].forEach(function (item) {
        var cell = document.createElement("div");
        addAnalysisText(cell, "span", "", item[0]);
        addAnalysisText(cell, "strong", "", item[1]);
        metricGrid.appendChild(cell);
      });
      analysisPanel.appendChild(metricGrid);

      var evidence = document.createElement("div");
      evidence.className = "lp-ai-section";
      addAnalysisText(evidence, "strong", "", "Why the engine reached this view");
      var evidenceList = document.createElement("ul");
      (report.evidence || []).forEach(function (item) { addAnalysisText(evidenceList, "li", "", item); });
      evidence.appendChild(evidenceList);
      analysisPanel.appendChild(evidence);

      var patterns = document.createElement("div");
      patterns.className = "lp-ai-section";
      addAnalysisText(patterns, "strong", "", "Latest candle patterns");
      var patternList = document.createElement("ul");
      if (!(report.latestPatterns || []).length) addAnalysisText(patternList, "li", "", "No supported named pattern on the latest candle.");
      (report.latestPatterns || []).forEach(function (item) {
        addAnalysisText(patternList, "li", "", item.name + " · " + item.bias + ": " + item.reason);
      });
      patterns.appendChild(patternList);
      analysisPanel.appendChild(patterns);

      var limits = document.createElement("div");
      limits.className = "lp-ai-warnings";
      addAnalysisText(limits, "strong", "", "Risk checks and limitations");
      var warningList = document.createElement("ul");
      (report.priceIntegrityWarnings || []).concat(report.conditionsToReassess || [], report.warnings || []).forEach(function (item) {
        addAnalysisText(warningList, "li", "", item);
      });
      limits.appendChild(warningList);
      analysisPanel.appendChild(limits);
    }

    async function runAiAnalysis() {
      analysisPanel.hidden = false;
      analysisPanel.innerHTML = "";
      addAnalysisText(analysisPanel, "p", "lp-ai-loading", "Reading the selected " + timeframe + " session and its prior context; checking trend, momentum, volume, support/resistance and candle structures…");
      aiAnalysisButton.disabled = true;
      try {
        var selectedCandle = candles[view.selected] || candles[candles.length - 1];
        var response = await fetch(analysisEndpoint, {
          method: "POST",
          credentials: "same-origin",
          cache: "no-store",
          headers: { "Content-Type": "application/json", "Accept": "application/json" },
          body: JSON.stringify({ symbol: symbol, series: series, asOf: selectedCandle.sessionDate || selectedCandle.date })
        });
        var report = await response.json();
        if (!response.ok) throw new Error(report.error || "Analysis service returned HTTP " + response.status);
        renderAiAnalysis(report);
      } catch (error) {
        analysisPanel.innerHTML = "";
        addAnalysisText(analysisPanel, "p", "lp-ai-error", "Analysis unavailable: " + (error && error.message ? error.message : "unknown error") + ". Check the NSE history feed and try again.");
      } finally {
        aiAnalysisButton.disabled = false;
      }
    }

    var rangeButtons = [];
    var presets = isIntraday
      ? [["30m", 30], ["1h", 60], ["3h", 180], ["All", candles.length]]
      : [["1W", 5], ["1M", 21], ["3M", 63], ["6M", 126], ["All", candles.length]];
    presets.forEach(function (preset) {
      var rangeButton = addAction(preset[0], "Show the last " + (preset[0] === "All" ? "available" : preset[0]) + " candles", function () {
        setRange(preset[1]);
      });
      rangeButton.setAttribute("data-range", String(preset[1]));
      if (preset[0] === (isIntraday ? "1h" : "3M")) rangeButton.setAttribute("aria-pressed", "true");
      rangeButtons.push(rangeButton);
    });
    var panButton = addAction("Pan: On", "Toggle drag-to-pan mode. Zoom remains anchored to the pointer.", function () {
      view.panEnabled = !view.panEnabled;
      panButton.textContent = view.panEnabled ? "Pan: On" : "Pan: Off";
      panButton.setAttribute("aria-pressed", view.panEnabled ? "true" : "false");
      panButton.setAttribute("data-pan", "true");
      canvas.classList.toggle("pan-enabled", view.panEnabled);
    }, true);
    panButton.setAttribute("data-pan", "true");
    canvas.classList.add("pan-enabled");
    var dayButton, previousDayButton, nextDayButton;
    if (!isIntraday) {
      dayButton = addAction("Single day", "Show only one selected daily candle. Use Latest or a date range to restore multiple sessions.", function () {
        setSingleDay(view.selected);
      }, false);
      previousDayButton = addAction("← Day", "Move to the previous NSE trading session", function () {
        setSingleDay(view.selected - 1);
      }, false);
      nextDayButton = addAction("Day →", "Move to the next NSE trading session", function () {
        setSingleDay(view.selected + 1);
      }, false);
    }
    function setSingleDay(index) {
      var selected = Math.max(0, Math.min(candles.length - 1, Math.round(index)));
      view.dayOnly = true;
      view.count = 1;
      view.start = selected;
      view.hover = -1;
      view.hoverY = null;
      setSelected(selected);
      if (dayButton) dayButton.setAttribute("aria-pressed", "true");
      rangeButtons.forEach(function (button) { button.setAttribute("aria-pressed", "false"); });
      if (previousDayButton) previousDayButton.disabled = selected <= 0;
      if (nextDayButton) nextDayButton.disabled = selected >= candles.length - 1;
      renderPatterns();
      draw();
    }
    var resetButton = addAction("Latest", "Return to the latest available candles", function () {
      view.dayOnly = false;
      if (dayButton) dayButton.setAttribute("aria-pressed", "false");
      setRange(isIntraday ? Math.min(candles.length, 60) : Math.min(candles.length, 45));
    });
    patternButton = addAction("Patterns: On", "Show or hide candlestick pattern markers and analysis", function () {
      view.patternsVisible = !view.patternsVisible;
      patternButton.textContent = view.patternsVisible ? "Patterns: On" : "Patterns: Off";
      patternButton.setAttribute("aria-pressed", view.patternsVisible ? "true" : "false");
      renderPatterns();
      draw();
    }, true);
    if (!disableAI) {
      aiAnalysisButton = addAction("AI Analysis", "Analyze this symbol's verified candles using Athena's technical analysis engine", runAiAnalysis);
      aiAnalysisButton.setAttribute("data-ai-analysis", "true");
    }
    fullscreenButton = addAction("Fullscreen", "Expand the candlestick panel to fullscreen", fullscreen);
    if (!standalone) addAction("Pop out ↗", "Open an interactive candlestick analysis in a separate window", popout);

    canvas.addEventListener("pointerdown", function (event) {
      if (view.dayOnly || !view.panEnabled || event.button !== 0) return;
      var point = coordinates(event);
      view.drag = { x: point.x, start: view.start };
      view.moved = false;
      canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener("pointermove", function (event) {
      var point = coordinates(event);
      if (view.drag) {
        var delta = point.x - view.drag.x;
        if (Math.abs(delta) > 3) view.moved = true;
        if (view.moved) {
          var plotWidth = Math.max(80, point.width - 96);
          // Fractional candle offsets prevent the jumpy, stepwise pan in the old view.
          view.start = view.drag.start - delta / (plotWidth / view.count);
          clampView();
          // Keep the crosshair and OHLCV strip attached to the pointer while panning.
          view.hover = indexAt(point.x);
          view.hoverY = point.y;
          view.selected = view.hover;
          updateReadout(view.selected);
          draw();
        }
      } else {
        view.hover = indexAt(point.x);
        view.hoverY = point.y;
        setSelected(view.hover);
        draw();
      }
    });
    canvas.addEventListener("pointerup", function (event) {
      if (!view.drag) return;
      var point = coordinates(event);
      if (!view.moved) {
        var index = indexAt(point.x);
        view.hover = index;
        view.hoverY = point.y;
        setSelected(index);
      }
      view.drag = null;
      view.moved = false;
      draw();
    });
    canvas.addEventListener("pointercancel", function () {
      view.drag = null;
      view.moved = false;
    });
    canvas.addEventListener("pointerleave", function () {
      if (!view.drag) {
        view.hover = -1;
        view.hoverY = null;
        draw();
      }
    });
    canvas.addEventListener("wheel", function (event) {
      if (view.dayOnly) return;
      event.preventDefault();
      var point = coordinates(event);
      zoom(event.deltaY < 0 ? 0.78 : 1.28, point.x);
    }, { passive: false });
    canvas.addEventListener("keydown", function (event) {
      if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        event.preventDefault();
        view.hover = -1;
        view.hoverY = null;
        setSelected(view.selected + (event.key === "ArrowRight" ? 1 : -1));
        draw();
      } else if (event.key === "+" || event.key === "=") {
        event.preventDefault();
        zoom(0.78);
      } else if (event.key === "-" || event.key === "_") {
        event.preventDefault();
        zoom(1.28);
      } else if (event.key === "Home") {
        event.preventDefault();
        view.count = Math.min(candles.length, 45);
        view.start = Math.max(0, candles.length - view.count);
        setSelected(candles.length - 1);
        draw();
      }
    });

    if (typeof ResizeObserver !== "undefined") {
      var observer = new ResizeObserver(function () { draw(); });
      observer.observe(stage);
    } else {
      window.addEventListener("resize", draw);
    }
    document.addEventListener("fullscreenchange", function () {
      var panel = root.closest(".lp-chart-panel") || module;
      var active = document.fullscreenElement === panel || panel.classList.contains("lp-chart-fullscreen");
      fullscreenButton.textContent = active ? "Exit fullscreen" : "Fullscreen";
      window.setTimeout(draw, 80);
    });

    renderPatterns();
    updateReadout(view.selected);
    draw();

    document.addEventListener("athena-theme-change", draw);

    function detectPatterns(data) {
      var hits = [];
      function candleInfo(c) {
        var o = Number(c.open), h = Number(c.high), l = Number(c.low), cl = Number(c.close);
        var range = Math.max(0.000001, h - l);
        var body = Math.max(0.000001, Math.abs(cl - o));
        return {
          open:o, high:h, low:l, close:cl, range:range, body:body,
          upper:h - Math.max(o, cl), lower:Math.min(o, cl) - l,
          bullish:cl > o, bearish:cl < o, bodyTop:Math.max(o, cl), bodyBottom:Math.min(o, cl)
        };
      }
      function add(index, name, bias, reason) {
        hits.push({ index:index, date:data[index].date, name:name, bias:bias, reason:reason });
      }
      for (var i = 0; i < data.length; i++) {
        var current = candleInfo(data[i]);
        var previous = i > 0 ? candleInfo(data[i - 1]) : null;
        var twoBack = i > 1 ? candleInfo(data[i - 2]) : null;
        var priorDown = previous && twoBack && previous.close < twoBack.close;
        var priorUp = previous && twoBack && previous.close > twoBack.close;
        var bodyRatio = current.body / current.range;

        if (bodyRatio <= 0.10) {
          add(i, "Doji", "Neutral", "Open and close are very close relative to the full daily range; this signals indecision, not direction.");
        }
        if (previous && previous.bearish && current.bullish &&
            current.open <= previous.close && current.close >= previous.open &&
            current.body > previous.body * 0.9) {
          add(i, "Bullish Engulfing", "Bullish", "The latest bullish real body engulfs the prior bearish real body.");
        }
        if (previous && previous.bullish && current.bearish &&
            current.open >= previous.close && current.close <= previous.open &&
            current.body > previous.body * 0.9) {
          add(i, "Bearish Engulfing", "Bearish", "The latest bearish real body engulfs the prior bullish real body.");
        }
        if (priorDown && bodyRatio <= 0.36 && current.lower >= current.body * 2 &&
            current.upper <= current.body * 0.65 && current.close >= current.low + current.range * 0.62) {
          add(i, "Hammer", "Bullish", "Long lower shadow and a compact upper body after a short-term decline; needs confirmation.");
        }
        if (priorUp && bodyRatio <= 0.36 && current.upper >= current.body * 2 &&
            current.lower <= current.body * 0.65 && current.close <= current.low + current.range * 0.38) {
          add(i, "Shooting Star", "Bearish", "Long upper shadow and a compact lower body after a short-term rise; needs confirmation.");
        }
        if (previous && previous.bearish && current.bullish &&
            current.bodyTop < previous.bodyTop && current.bodyBottom > previous.bodyBottom) {
          add(i, "Bullish Harami", "Bullish", "The latest real body sits inside the prior bearish body; watch for follow-through.");
        }
        if (previous && previous.bullish && current.bearish &&
            current.bodyTop < previous.bodyTop && current.bodyBottom > previous.bodyBottom) {
          add(i, "Bearish Harami", "Bearish", "The latest real body sits inside the prior bullish body; watch for follow-through.");
        }
        if (i >= 2) {
          var first = candleInfo(data[i - 2]);
          var middle = candleInfo(data[i - 1]);
          var firstLargeBear = first.bearish && first.body / first.range >= 0.5;
          var middleSmall = middle.body / middle.range <= 0.30;
          var finalStrongBull = current.bullish && current.close >= (first.open + first.close) / 2;
          var firstLargeBull = first.bullish && first.body / first.range >= 0.5;
          var finalStrongBear = current.bearish && current.close <= (first.open + first.close) / 2;
          if (firstLargeBear && middleSmall && finalStrongBull) {
            add(i, "Morning-Star Structure", "Bullish", "A strong bearish candle, small middle body and bullish recovery above the first body's midpoint; gap conditions are not assumed.");
          }
          if (firstLargeBull && middleSmall && finalStrongBear) {
            add(i, "Evening-Star Structure", "Bearish", "A strong bullish candle, small middle body and bearish reversal below the first body's midpoint; gap conditions are not assumed.");
          }
        }
        if (i >= 2) {
          var a = candleInfo(data[i - 2]), b = candleInfo(data[i - 1]);
          if (a.bullish && b.bullish && current.bullish &&
              b.close > a.close && current.close > b.close &&
              b.open >= Math.min(a.open, a.close) && b.open <= Math.max(a.open, a.close) &&
              current.open >= Math.min(b.open, b.close) && current.open <= Math.max(b.open, b.close)) {
            add(i, "Three White Soldiers", "Bullish", "Three consecutive bullish sessions with rising closes; assess whether the move is already extended.");
          }
          if (a.bearish && b.bearish && current.bearish &&
              b.close < a.close && current.close < b.close &&
              b.open >= Math.min(a.open, a.close) && b.open <= Math.max(a.open, a.close) &&
              current.open >= Math.min(b.open, b.close) && current.open <= Math.max(b.open, b.close)) {
            add(i, "Three Black Crows", "Bearish", "Three consecutive bearish sessions with falling closes; assess whether the move is already extended.");
          }
        }
      }
      return hits;
    }
  }

  window.AthenaCandlestickChart = createInteractiveCandlestickChart;
  document.dispatchEvent(new Event("athena-chart-ready"));

  function drawCandles(symbol, candles, interval) {
    var intraday = interval !== "1D";
    createInteractiveCandlestickChart(
      document.getElementById("lp-chart-container"),
      symbol,
      candles,
      {
        timeframe: interval,
        series: state.chartSeries || "EQ",
        disableAI: intraday,
        analysisEndpoint: "/api/analysis/candlestick"
      }
    );
  }

  async function loadChart(symbol, force) {
    if (!symbol) return;
    var intervalSelect = document.getElementById("lp-timeframe-select");
    var selectedMode = intervalSelect ? intervalSelect.value : "AUTO";
    var autoMode = selectedMode === "AUTO";
    var interval = autoMode ? (isNseCashSessionWindow() ? "1m" : "1D") : selectedMode;
    var chartKey = symbol + "|" + selectedMode + "|" + interval;
    if (!force && state.chartSymbol === chartKey) return;
    state.chartSymbol = chartKey;
    state.chartInterval = interval;
    state.chartMode = selectedMode;
    var requestId = ++state.chartRequestId;
    var title = document.getElementById("lp-chart-title");
    var subtitle = document.getElementById("lp-chart-subtitle");
    var root = document.getElementById("lp-chart-container");
    var note = document.getElementById("lp-chart-note");
    var sourceBadge = document.getElementById("lp-chart-source-badge");
    var intraday = interval !== "1D";
    if (sourceBadge) {
      sourceBadge.textContent = autoMode
        ? (intraday ? "AUTO · UPSTOX · 1m" : "AUTO · NSE EOD · 1D")
        : (intraday ? "UPSTOX · " + interval : "NSE BHAVCOPY · 1D");
    }
    title.textContent = symbol + " · " + (intraday ? interval + " Upstox intraday candles" : "NSE daily candles");
    subtitle.textContent = intraday
      ? (autoMode ? "Auto mode: current-session 1-minute OHLCV from Upstox…" : "Fetching current-session " + interval + " OHLCV from Upstox…")
      : (autoMode ? "Auto mode: latest completed NSE daily candle. It will switch to 1-minute bars when the regular cash session opens at 09:15 IST." : "Fetching official NSE Bhavcopy daily OHLCV history…");
    root.innerHTML = '<div class="lp-chart-empty lp-muted">Requesting ' + interval + ' candles…</div>';
    note.textContent = intraday
      ? "Source: Upstox Intraday Candle Data V3. Auto mode refreshes current-session 1-minute OHLCV every 60 seconds while this monitor is visible. This is time-bucketed data, not a tick stream. No NSE/quote fallback is substituted."
      : "Source: NSE Bhavcopy MCP · daily end-of-day OHLCV. Before/after the session this shows the latest completed trading day, not today's unfinished daily candle. Raw daily prices are not automatically adjusted for corporate actions.";
    try {
      var url = intraday
        ? "/api/upstox/candles?symbol=" + encodeURIComponent(symbol) + "&series=" + encodeURIComponent(state.chartSeries || "EQ") + "&timeframe=" + encodeURIComponent(interval) + (force ? "&refresh=1" : "") + "&_=" + Date.now()
        : "/api/nse/daily-history?symbol=" + encodeURIComponent(symbol) + "&refresh=" + (force ? "1" : "0") + "&_=" + Date.now();
      var response = await fetch(url, {
        cache: "no-store",
        credentials: "same-origin",
        headers: { Accept: "application/json", "Cache-Control": "no-cache" }
      });
      var data = await response.json();
      if (requestId !== state.chartRequestId) return;
      var candles = Array.isArray(data.candles) ? data.candles.filter(function (c) {
        return c && c.timestamp &&
          [c.open, c.high, c.low, c.close, c.volume].every(function (v) {
            return v !== null && v !== undefined && Number.isFinite(Number(v));
          });
      }) : [];
      if (response.ok && candles.length) {
        drawCandles(symbol, candles, interval);
        subtitle.textContent = (data.source || (intraday ? "Upstox Intraday Candle Data V3" : "NSE Bhavcopy")) +
          " · " + interval + " · " + candles.length + " candles · source time " + formatSourceTime(data.sourceTimestamp);
        if (!intraday) updateChartQuote(state.lastResearchData);
        var last = candles[candles.length - 1];
        note.textContent = "Source: " + (data.source || (intraday ? "Upstox" : "NSE Bhavcopy MCP")) +
          " · Latest candle: " + (last.date || last.timestamp) +
          " · Data received: " + formatSourceTime(data.capturedAt || data.receivedAt) +
          (data.cached ? " · Server cache age " + (data.cacheAgeSeconds ?? "—") + "s." : ". ") +
          (data.limitations || []).join(" ");
        if (intraday) {
          note.textContent += " AI technical analysis is currently available on daily candles only; intraday signal rules require separate validation.";
        }
        if (!intraday) {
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
          note.textContent += " " + corporateNote +
            (matchedMoves.length ? " Matched corporate-action price moves: " + matchedMoves.join(", ") + "." : "") +
            (unexplainedMoves.length ? " Unmatched moves over 20%: " + unexplainedMoves.join(", ") + "." : "") +
            " Raw daily prices are not adjusted; review corporate actions before comparing long-range returns.";
        }
        return;
      }
      root.innerHTML = '<div class="lp-chart-empty lp-muted"></div>';
      var reason = data.error || "The provider returned no valid " + interval + " OHLCV candles.";
      root.firstChild.textContent = reason;
      subtitle.textContent = intraday ? "Upstox intraday data unavailable" : "NSE daily history unavailable";
      note.textContent = "Status: " + (data.status || "candles_unavailable") + ". No synthetic bars, stale prices or alternative feeds were substituted.";
    } catch (error) {
      if (requestId !== state.chartRequestId) return;
      root.innerHTML = '<div class="lp-chart-empty lp-muted"></div>';
      root.firstChild.textContent = "Chart request failed: " + (error && error.message ? error.message : "unknown error");
      subtitle.textContent = "Candle data unavailable";
      note.textContent = "The selected provider request failed. Athena will not construct candles from quote snapshots.";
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
    state.selectedSeries = "EQ";
    state.chartSeries = state.selectedSeries;
    loadChart(state.selected, true);
  });
  document.getElementById("lp-timeframe-select").addEventListener("change", function () {
    state.chartMode = this.value;
    loadChart(state.selected, true);
  });
  document.getElementById("lp-chart-refresh").addEventListener("click", function () {
    loadChart(state.selected, true);
  });
  document.getElementById("lp-refresh").addEventListener("click", refresh);
  window.setInterval(function () {
    if (document.visibilityState === "visible" && section.classList.contains("active")) refresh();
  }, 10_000);
  window.setInterval(function () {
    if (document.visibilityState !== "visible" || !section.classList.contains("active") || !state.selected) return;
    var selector = document.getElementById("lp-timeframe-select");
    var autoMode = selector && selector.value === "AUTO";
    if (autoMode) {
      var expectedInterval = isNseCashSessionWindow() ? "1m" : "1D";
      if (state.chartInterval !== expectedInterval) {
        // Switch between last completed EOD data and today's minute bars at the session boundary.
        loadChart(state.selected, true);
      } else if (expectedInterval !== "1D") {
        // Forced refresh bypasses the server's 45-second candle cache.
        loadChart(state.selected, true);
      }
    } else if (isNseCashSessionWindow() && state.chartInterval !== "1D") {
      // Manual intraday intervals retain the one-minute refresh cadence.
      loadChart(state.selected, true);
    }
  }, 60_000);
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible" && section.classList.contains("active")) {
      refresh();
      var selector = document.getElementById("lp-timeframe-select");
      if (state.selected && selector && selector.value === "AUTO") {
        loadChart(state.selected, true);
      } else if (state.selected && state.chartInterval !== "1D" && isNseCashSessionWindow()) {
        loadChart(state.selected, true);
      }
    }
  });

  // The monitor may already be the active tab when the script is injected.
  // Do not rely only on the navigation click to trigger the first snapshot.
  if (section.classList.contains("active")) refresh();
})();