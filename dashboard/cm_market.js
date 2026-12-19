/* Private Upstox Watchlist quote view. Uses the authenticated same-origin server API. */
(function () {
  var nav = document.querySelector(".nav");
  var main = document.querySelector("main");
  if (!nav || !main || document.getElementById("upstox-quotes")) return;

  var button = document.createElement("button");
  button.type = "button";
  button.setAttribute("data-tab", "upstox-quotes");
  button.innerHTML = "<b>10</b> Upstox Quotes";
  nav.appendChild(button);

  var section = document.createElement("section");
  section.className = "section";
  section.id = "upstox-quotes";
  section.innerHTML =
    '<div class="head"><div><div class="eyebrow">10 / UPSTOX PRIVATE DATA</div><h2>Upstox Watchlist Quotes</h2><p>Account-authenticated quote snapshots for instruments in your private Watchlist.</p></div><span class="pill" id="upstox-quotes-status">Connecting…</span></div>' +
    '<div class="notice">Private-use data only. This view covers saved Watchlist instruments, not the full exchange universe. Quotes are informational snapshots, not guaranteed fills or paper-trade approvals.</div>' +
    '<div class="cards" id="upstox-quotes-kpis"></div>' +
    '<div class="panel"><div class="panel-head"><div><h3>Saved-instrument quote coverage</h3><div class="desc" id="upstox-quotes-asof">Waiting for Upstox</div></div></div><div class="tablewrap" id="upstox-quotes-table"></div></div>' +
    '<div class="stat" id="upstox-quotes-limits"></div>';
  main.insertBefore(section, main.querySelector("footer"));

  function safe(value) {
    return String(value === null || value === undefined || value === "" ? "—" : value)
      .replace(/[&<>"']/g, function (c) {
        return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];
      });
  }
  function pct(value) {
    var n = Number(value);
    return value === null || value === undefined || !Number.isFinite(n) ? "—" : (n > 0 ? "+" : "") + n.toFixed(2) + "%";
  }
  function age(value) {
    var n = Number(value);
    return value === null || value === undefined || !Number.isFinite(n) ? "—" : Math.round(n) + "s";
  }
  function activate() {
    document.querySelectorAll(".section").forEach(function (x) { x.classList.toggle("active", x.id === "upstox-quotes"); });
    document.querySelectorAll(".nav button").forEach(function (x) { x.classList.toggle("active", x === button); });
    refresh();
  }
  button.addEventListener("click", activate);
  document.querySelectorAll(".nav button[data-tab]").forEach(function (b) {
    if (b !== button) b.addEventListener("click", function () { section.classList.remove("active"); });
  });

  function render(data) {
    var rows = Array.isArray(data.stocks) ? data.stocks : [];
    var fresh = rows.filter(function (x) { return x.quoteFresh; }).length;
    var received = Number(data.quotesReceived ?? rows.filter(function (x) { return x.ltp !== null; }).length);
    var expected = Number(data.savedInstrumentCount ?? data.candidateCount ?? rows.length);
    var eligible = Number(data.eligibleCandidateCount ?? expected);
    var marketOpen = Boolean(data.marketSession && data.marketSession.isOpen);
    document.getElementById("upstox-quotes-status").textContent =
      data.marketSession && data.marketSession.status === "market_closed" ? "Market closed" :
      data.status === "connected" ? "Connected" : "Partial / unavailable";
    document.getElementById("upstox-quotes-kpis").innerHTML = [
      ["Saved instruments", expected + " saved"],
      ["Quotes received", received + " / " + expected],
      ["Fresh quotes", fresh],
      ["Not quote-eligible", Math.max(0, expected - eligible)]
    ].map(function (item) {
      return '<div class="card"><div class="label">' + safe(item[0]) + '</div><div class="value">' + safe(item[1]) + '</div><div class="hint">' +
        safe(item[0] === "Saved instruments" ? "Saved in the Neon Watchlist" :
          item[0] === "Not quote-eligible" ? "Outside current Upstox EQ / Small-Mid cohort" : "Upstox Full Market Quotes V3") + '</div></div>';
    }).join("");
    document.getElementById("upstox-quotes-asof").textContent = "Checked " + safe(data.receivedAt || data.capturedAt) +
      " · " + (marketOpen ? "cash session open" : "market closed; live quotes paused") +
      " · Source " + safe(data.source || "Upstox Full Market Quotes V3");
    var ordered = rows.slice().sort(function (a,b) { return (Number(b.changePct) || 0) - (Number(a.changePct) || 0); });
    document.getElementById("upstox-quotes-table").innerHTML = '<table><thead><tr><th>Symbol</th><th>LTP</th><th>Change</th><th>Volume</th><th>Quote age</th><th>Last trade age</th><th>Bid / ask</th><th>Spread</th><th>Status</th></tr></thead><tbody>' +
      ordered.map(function (x) {
        var state = x.quoteEligible === false ? "Not in supported EQ cohort" :
          !marketOpen ? "Market closed" : x.quoteFresh ? "Fresh" :
          x.ltp === null ? "No quote returned" : "Stale / incomplete";
        var reason = x.quoteEligible === false && x.eligibilityReason ? ' title="' + safe(x.eligibilityReason) + '"' : "";
        return '<tr><td>' + safe(x.symbol) + '</td><td>' + safe(x.ltp) + '</td><td>' + safe(pct(x.changePct)) + '</td><td>' + safe(x.volume) + '</td><td>' + safe(age(x.quoteAgeSeconds)) + '</td><td>' + safe(age(x.lastTradeAgeSeconds)) + '</td><td>' + safe(x.bestBid) + ' / ' + safe(x.bestAsk) + '</td><td>' + safe(pct(x.spreadPct)) + '</td><td' + reason + '>' + state + '</td></tr>';
      }).join("") + '</tbody></table>';
    document.getElementById("upstox-quotes-limits").textContent =
      (data.resolutionFailures || []).map(function (x) { return x.symbol + ": " + x.reason; }).join(" · ") +
      ((data.resolutionFailures || []).length ? " " : "") + (data.limitations || []).join(" ");
  }

  async function refresh() {
    if (!section.classList.contains("active")) return;
    try {
      var response = await fetch("/api/upstox/watchlist-snapshot", {credentials:"same-origin",cache:"no-store"});
      var data = await response.json();
      if (!response.ok && !Array.isArray(data.stocks)) throw new Error(data.error || "Upstox quote request returned HTTP " + response.status);
      render(data);
    } catch (error) {
      document.getElementById("upstox-quotes-status").textContent = "Unavailable";
      document.getElementById("upstox-quotes-limits").textContent = error.message || "Upstox quote snapshot unavailable.";
    }
  }
  refresh();
  window.setInterval(refresh, 60000);
})();
