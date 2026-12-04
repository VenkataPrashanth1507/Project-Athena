/* NSE CM Market research view. Uses the authenticated same-origin server API. */
(function () {
  var nav = document.querySelector(".nav");
  var main = document.querySelector("main");
  if (!nav || !main || document.getElementById("cm-market")) return;

  var button = document.createElement("button");
  button.type = "button";
  button.setAttribute("data-tab", "cm-market");
  button.innerHTML = "<b>10</b> CM Market";
  nav.appendChild(button);

  var section = document.createElement("section");
  section.className = "section";
  section.id = "cm-market";
  section.innerHTML =
    '<div class="head"><div><div class="eyebrow">10 / NSE CASH MARKET</div><h2>NSE CM Market Intelligence</h2><p>Market-wide snapshot, index regime and equity universe coverage.</p></div><span class="pill" id="cm-status">Connecting…</span></div>' +
    '<div class="notice">Research feed only. Source timestamps are retained separately from receipt time. Partial universe coverage is never labelled complete; this feed does not provide verified order-book depth or market impact.</div>' +
    '<div class="cards" id="cm-kpis"></div>' +
    '<div class="panel"><div class="panel-head"><div><h3>Index regime</h3><div class="desc" id="cm-index-time">Waiting for NSE index snapshot</div></div></div><div class="tablewrap" id="cm-indices"></div></div>' +
    '<div class="panel" style="margin-top:13px"><div class="panel-head"><div><h3>Equity movers and participation</h3><div class="desc" id="cm-stock-time">Waiting for equity snapshot</div></div></div><div class="tablewrap" id="cm-stocks"></div></div>' +
    '<div class="stat" id="cm-limits"></div>';
  main.insertBefore(section, main.querySelector("footer"));

  function safe(v) {
    return String(v === null || v === undefined || v === "" ? "—" : v).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function pct(v) {
    if (v === null || v === undefined || !Number.isFinite(Number(v))) return "—";
    return (Number(v) > 0 ? "+" : "") + Number(v).toFixed(2) + "%";
  }
  function activate() {
    document.querySelectorAll(".section").forEach(function (x) { x.classList.toggle("active", x.id === "cm-market"); });
    document.querySelectorAll(".nav button").forEach(function (x) { x.classList.toggle("active", x === button); });
  }
  button.addEventListener("click", activate);
  document.querySelectorAll(".nav button[data-tab]").forEach(function (b) {
    if (b !== button) b.addEventListener("click", function () { section.classList.remove("active"); });
  });

  function render(data) {
    var universe = data.universe || {};
    var stocks = Array.isArray(data.stocks) ? data.stocks : [];
    var indices = Array.isArray(data.indices) ? data.indices : [];
    var movers = data.movers || {};
    var gainers = Array.isArray(movers.gainers) ? movers.gainers : [];
    var losers = Array.isArray(movers.losers) ? movers.losers : [];
    document.getElementById("cm-status").textContent = data.status === "connected"
      ? "Connected · " + safe(universe.coverage || "coverage unknown") : "Unavailable";
    document.getElementById("cm-kpis").innerHTML = [
      ["Equity universe", safe(universe.retrievedUniqueCount) + " / " + safe(universe.expectedCount)],
      ["Universe coverage", universe.coveragePct === null ? "Unverified" : safe(universe.coveragePct) + "%"],
      ["NSE indices", indices.length],
      ["Market movers", gainers.length + " gainers / " + losers.length]
    ].map(function (x) {
      return '<div class="card"><div class="label">' + safe(x[0]) + '</div><div class="value">' + safe(x[1]) + '</div><div class="hint">NSE CM Market snapshot</div></div>';
    }).join("");

    var indexRows = indices.filter(function (x) {
      return /^(NIFTY 50|NIFTY BANK|NIFTY IT|NIFTY FIN SERVICE|NIFTY SMLCAP 100|NIFTY MIDCAP 100|INDIA VIX|NIFTY AUTO|NIFTY PHARMA|NIFTY METAL|NIFTY FMCG)$/.test(x.indexName || "");
    });
    document.getElementById("cm-index-time").textContent = "NSE source timestamp: " + safe(data.feedFreshness && data.feedFreshness.allStocks && data.feedFreshness.allStocks.lastCrawled);
    document.getElementById("cm-indices").innerHTML = '<table><thead><tr><th>Index</th><th>Group</th><th>Last</th><th>Change</th><th>Day high / low</th></tr></thead><tbody>' +
      indexRows.map(function (x) {
        return '<tr><td>' + safe(x.indexName) + '</td><td>' + safe(x.group) + '</td><td>' + safe(x.last) + '</td><td>' + safe(pct(x.percChange)) + '</td><td>' + safe(x.high) + ' / ' + safe(x.low) + '</td></tr>';
      }).join("") + '</tbody></table>';

    var ranked = stocks.slice().sort(function (a, b) {
      return (Number(b.changePct) || 0) - (Number(a.changePct) || 0);
    }).slice(0, 50);
    document.getElementById("cm-stock-time").textContent = "Server received: " + safe(data.receivedAt) + " · Displaying up to 50 highest percentage gainers from retrieved rows";
    document.getElementById("cm-stocks").innerHTML = '<table><thead><tr><th>Symbol</th><th>Series</th><th>LTP</th><th>Change</th><th>Volume</th><th>Source time</th></tr></thead><tbody>' +
      ranked.map(function (x) {
        return '<tr><td>' + safe(x.symbol) + '</td><td>' + safe(x.series) + '</td><td>' + safe(x.ltp) + '</td><td>' + safe(pct(x.changePct)) + '</td><td>' + safe(x.volume) + '</td><td>' + safe(x.sourceTimestamp) + '</td></tr>';
      }).join("") + '</tbody></table>';
    document.getElementById("cm-limits").textContent = (data.limitations || []).join(" ");
  }

  async function refresh() {
    try {
      var response = await fetch("/api/cm-market/snapshot", { credentials: "same-origin", cache: "no-store" });
      var data = await response.json();
      if (!response.ok) throw new Error(data.error || data.unavailableReason || "CM Market API returned HTTP " + response.status);
      render(data);
    } catch (error) {
      document.getElementById("cm-status").textContent = "Feed unavailable";
      document.getElementById("cm-limits").textContent = error.message + " · Existing Radar and Trade Filter data remain separate.";
    }
  }
  refresh();
  window.setInterval(refresh, 60000);
})();
