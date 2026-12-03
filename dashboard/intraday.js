/* Authenticated, provider-backed intraday entry confirmation panel. */
(function () {
  "use strict";
  var payloadNode = document.getElementById("payload");
  var nav = document.querySelector(".nav");
  var main = document.querySelector("main");
  if (!payloadNode || !nav || !main || document.getElementById("intraday-confirmation")) return;

  var payload;
  try { payload = JSON.parse(payloadNode.textContent); } catch (_) { return; }
  var rows = (Array.isArray(payload.radar) ? payload.radar : [])
    .filter(function (row) {
      return row && row.symbol && row.series === "EQ" &&
        row.assetClass === "Equity" &&
        (row.marketCapClass === "Small Cap" || row.marketCapClass === "Mid Cap") &&
        /^INE[A-Z0-9]{9}$/.test(String(row.isin || ""));
    })
    .slice(0, 5);

  var button = document.createElement("button");
  button.type = "button";
  button.setAttribute("data-tab", "intraday-confirmation");
  button.innerHTML = "<b>10</b> Intraday Entry";
  nav.appendChild(button);

  var section = document.createElement("section");
  section.className = "section";
  section.id = "intraday-confirmation";
  section.innerHTML =
    '<div class="head"><div><div class="eyebrow">10 / PRICE-ACTION CONFIRMATION</div>' +
    '<h2>Intraday Entry Confirmation</h2>' +
    '<p>5-minute candles · separate from Radar and the Trade Filter</p></div><span class="pill">Fail-closed</span></div>' +
    '<div class="notice">A confirmed price-action setup is not a paper-trade approval. The engine requires an authorised 5-minute candle feed; NSE quote snapshots are not substituted. VWAP is an OHLCV proxy.</div>' +
    '<div class="panel"><div class="panel-head"><div><h3>Current Radar focus</h3><div class="desc">Load the latest 5-minute confirmation for a verified Small/Mid-cap EQ instrument.</div></div></div>' +
    '<div id="intraday-candidates"></div></div>' +
    '<div class="panel" style="margin-top:13px"><h3>Latest assessment</h3><div id="intraday-result" class="fine">Select a stock to request its 5-minute confirmation.</div></div>';
  main.insertBefore(section, main.querySelector("footer"));

  function esc(value) {
    return String(value === null || value === undefined ? "—" : value)
      .replace(/[&<>"']/g, function (c) {
        return { "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[c];
      });
  }
  var list = document.getElementById("intraday-candidates");
  if (!rows.length) {
    list.textContent = "No verified Small/Mid-cap EQ Radar candidates are available in this dashboard snapshot.";
  } else {
    list.innerHTML = '<div class="tablewrap"><table><thead><tr><th>Symbol</th><th>Class</th><th>Radar score</th><th>Request</th></tr></thead><tbody>' +
      rows.map(function (row) {
        return '<tr><td><strong>' + esc(row.symbol) + '</strong></td><td>' + esc(row.marketCapClass) +
          '</td><td>' + esc(row.score) + '</td><td><button type="button" class="intraday-check" data-symbol="' +
          esc(row.symbol) + '">Check 5-minute setup</button></td></tr>';
      }).join("") + '</tbody></table></div>';
  }
  var result = document.getElementById("intraday-result");
  list.addEventListener("click", async function (event) {
    var target = event.target.closest("button.intraday-check");
    if (!target) return;
    var symbol = target.getAttribute("data-symbol");
    target.disabled = true;
    target.textContent = "Checking…";
    result.textContent = "Requesting completed 5-minute candles for " + symbol + "…";
    try {
      var response = await fetch("/api/intraday/entry?symbol=" + encodeURIComponent(symbol), {
        method: "GET", credentials: "same-origin", headers: { Accept: "application/json" }
      });
      var data = await response.json();
      var checks = Array.isArray(data.checks) ? data.checks : [];
      var indicatorText = data.indicators
        ? "Last close ₹" + esc(data.indicators.lastClose) +
          " · OR high ₹" + esc(data.indicators.openingRangeHigh) +
          " · EMA9 ₹" + esc(data.indicators.ema9) +
          " · EMA20 ₹" + esc(data.indicators.ema20) +
          " · VWAP proxy ₹" + esc(data.indicators.vwapProxy) +
          " · last-bar volume ratio " + esc(data.indicators.latestVolumeVsPrior20BarMedian) + "×"
        : esc(data.reason || data.error || "No indicator values returned.");
      result.innerHTML =
        '<div class="stat"><span>Symbol / provider</span><strong>' + esc(symbol) + ' / ' + esc(data.provider || "not connected") + '</strong></div>' +
        '<div class="stat"><span>Engine status</span><strong>' + esc(data.status) + '</strong></div>' +
        '<div class="stat"><span>Paper-trade approval</span><strong>No — always requires separate Trade Filter approval</strong></div>' +
        '<div class="stat"><span>Indicators</span><strong>' + indicatorText + '</strong></div>' +
        (checks.length ? checks.map(function (check) {
          return '<div class="stat"><span>' + esc(check.name) + '</span><strong>' +
            (check.passed ? "PASS" : "NOT PASSED") + '</strong></div>';
        }).join("") : "") +
        (Array.isArray(data.limitations) ? '<div class="fine">' + data.limitations.map(esc).join("<br>") + '</div>' : "") +
        (data.configurationRequired ? '<div class="fine">Server configuration required: ' + data.configurationRequired.map(esc).join(", ") + '</div>' : "");
    } catch (error) {
      result.textContent = "Intraday endpoint unavailable. Open the authenticated hosted dashboard and verify its provider configuration.";
    } finally {
      target.disabled = false;
      target.textContent = "Check 5-minute setup";
    }
  });

  button.addEventListener("click", function () {
    document.querySelectorAll(".section").forEach(function (node) {
      node.classList.toggle("active", node.id === "intraday-confirmation");
    });
    document.querySelectorAll(".nav button").forEach(function (node) {
      node.classList.toggle("active", node === button);
    });
  });
  document.querySelectorAll(".nav button[data-tab]").forEach(function (node) {
    if (node !== button) node.addEventListener("click", function () { section.classList.remove("active"); });
  });
})();
