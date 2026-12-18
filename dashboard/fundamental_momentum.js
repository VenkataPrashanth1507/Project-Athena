/* Project Athena — private fundamental acceleration + price confirmation research. */
(function () {
  "use strict";
  var root = document.getElementById("fundamental-momentum-content");
  var status = document.getElementById("fundamentalMomentumStatus");
  if (!root) return;

  function esc(value) {
    return String(value === null || value === undefined ? "" : value)
      .replace(/[&<>"']/g, function (c) {
        return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
      });
  }
  function n(value, digits) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    return Number(value).toLocaleString("en-IN", {
      minimumFractionDigits: digits === undefined ? 2 : digits,
      maximumFractionDigits: digits === undefined ? 2 : digits,
    });
  }
  function pct(value) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    return (Number(value) > 0 ? "+" : "") + n(value, 2) + "%";
  }
  function tone(value) {
    return value > 0 ? "pos" : value < 0 ? "neg" : "";
  }
  function card(label, value, hint, cls) {
    return '<div class="card"><div class="label">' + esc(label) + '</div><div class="value ' + (cls || "") + '">' +
      esc(value) + '</div><div class="hint">' + esc(hint || "") + '</div></div>';
  }
  function table(headers, rows) {
    return '<div class="tablewrap"><table><thead><tr>' + headers.map(function (h) {
      return "<th>" + esc(h) + "</th>";
    }).join("") + "</tr></thead><tbody>" + rows.join("") + "</tbody></table></div>";
  }
  function render(report) {
    if (!report || report.status !== "pilot_shadow_only") {
      status.textContent = "No report";
      root.innerHTML = '<div class="fine">No private fundamental research report is stored yet.</div>';
      return;
    }
    var study = report.eventStudy || {};
    var portfolio = report.paperPortfolio || {};
    var holdings = portfolio.holdings || [];
    var universe = report.universe || [];
    var summary = study.comparison || {};
    status.textContent = "SHADOW PILOT · " + esc(report.dataAsOf || "—");

    var kpis = [
      card("Pilot universe", n(report.universeCount, 0), "AMFI small/mid-cap sample · 10 each"),
      card("Historical gate passes", n(study.historicalEligibleCount, 0), "Point-in-time eligibility at filing"),
      card("Filter top-5 · 20 sessions", pct(summary.filterTop5Mean20dPct), n(summary.filterTop5N20d, 0) + " completed events", tone(summary.filterTop5Mean20dPct)),
      card("Momentum-only top-5", pct(summary.momentumTop5Mean20dPct), n(summary.momentumTop5N20d, 0) + " completed events", tone(summary.momentumTop5Mean20dPct)),
      card("Incremental vs momentum", pct(summary.incremental20dPct), "Gross difference · exploratory", tone(summary.incremental20dPct)),
      card("Paper capital", "₹" + n(portfolio.capital, 0), "90% allocated · 10% cash reserve")
    ].join("");

    var holdingRows = holdings.map(function (h) {
      return "<tr><td><strong>" + esc(h.symbol) + "</strong><div class='fine'>" + esc(h.company) + "</div></td>" +
        "<td>" + esc(h.category) + "</td><td>₹" + n(h.referencePrice, 2) + "</td>" +
        "<td>₹" + n(h.allocation, 0) + "</td><td>" + n(h.virtualUnits, 5) + "</td>" +
        "<td class='" + tone(h.momentum20dPct) + "'>" + pct(h.momentum20dPct) + "</td>" +
        "<td class='" + tone(h.momentum60dPct) + "'>" + pct(h.momentum60dPct) + "</td>" +
        "<td>" + n(h.rankScore, 3) + "</td></tr>";
    });
    var eventRows = (study.strategies || []).map(function (s) {
      return "<tr><td><strong>" + esc(s.label) + "</strong></td><td>" + n(s.sampleSize, 0) + "</td>" +
        "<td class='" + tone(s.mean1dPct) + "'>" + pct(s.mean1dPct) + "</td>" +
        "<td class='" + tone(s.mean5dPct) + "'>" + pct(s.mean5dPct) + "</td>" +
        "<td class='" + tone(s.mean20dPct) + "'>" + pct(s.mean20dPct) + "</td></tr>";
    });
    var companyRows = universe.map(function (x) {
      return "<tr><td><strong>" + esc(x.symbol) + "</strong><div class='fine'>" + esc(x.company) + "</div></td>" +
        "<td>" + esc(x.category) + "</td><td class='" + tone(x.revenueGrowthYoyPct) + "'>" + pct(x.revenueGrowthYoyPct) + "</td>" +
        "<td class='" + tone(x.pbtGrowthYoyPct) + "'>" + pct(x.pbtGrowthYoyPct) + "</td>" +
        "<td class='" + tone(x.patGrowthYoyPct) + "'>" + pct(x.patGrowthYoyPct) + "</td>" +
        "<td class='" + tone(x.ebitdaMarginChangePp) + "'>" + n(x.ebitdaMarginChangePp, 2) + " pp</td>" +
        "<td class='" + tone(x.momentum60dPct) + "'>" + pct(x.momentum60dPct) + "</td>" +
        "<td class='" + tone(x.eventReturn20dPct) + "'>" + pct(x.eventReturn20dPct) + "</td>" +
        "<td>" + (x.currentEligible ? '<span class="pos">PASS</span>' : '<span class="neg">FAIL</span>') + "</td>" +
        "<td>" + n(x.currentRankScore, 3) + "</td></tr>";
    });

    root.innerHTML =
      '<div class="cards">' + kpis + '</div>' +
      '<div class="panel" style="margin-top:13px"><div class="panel-head"><div><h3>₹5,000 paper portfolio</h3><div class="desc">Reference prices from Upstox close on ' + esc(portfolio.priceAsOf) + ' · fractional virtual units · no orders placed</div></div><span class="pill">PAPER ONLY</span></div>' +
      table(["Holding", "Class", "Reference price", "Allocation", "Virtual units", "20-session momentum", "60-session momentum", "Rank score"], holdingRows) +
      '<div class="fine">Portfolio reference value ₹' + n(portfolio.capital, 0) + ' · deployed ₹' + n(portfolio.deployed, 0) + ' · cash reserve ₹' + n(portfolio.cash, 0) + '. Fractional units are for paper accounting only and are not executable as ordinary NSE cash-equity orders.</div></div>' +
      '<div class="panel" style="margin-top:13px"><h3>Historical event-study comparison</h3><div class="desc">One earnings event per issuer. Entry is the next Upstox session after the BSE filing date. Returns are gross and dividend-adjusted only for observed cash actions.</div>' +
      table(["Strategy", "Events", "+1 session", "+5 sessions", "+20 sessions"], eventRows) +
      '<div class="fine">Filter strategy: point-in-time fundamentals + price confirmation. Baseline: top five by pre-announcement 20-session price momentum alone. ' +
      esc(study.methodNote || "") + '</div></div>' +
      '<div class="panel" style="margin-top:13px"><h3>Fundamental filter and current universe</h3><div class="desc">Standalone BSE financial statements compared year-over-year; EBITDA margin is a derived proxy, not a reported EBITDA figure.</div>' +
      table(["Company", "Class", "Revenue YoY", "Pre-exceptional PBT YoY", "PAT YoY", "EBITDA margin change", "60-session trend", "Post-filing +20d", "Gate", "Rank score"], companyRows) +
      '<div class="fine">Latest financial filing dates and full calculation details are retained in the private Neon report. Rank scores are relative ranks, not probabilities or predicted returns.</div></div>' +
      '<div class="panel" style="margin-top:13px"><h3>Research safeguards</h3><div class="fine">' +
      (report.limitations || []).map(esc).join("<br>") +
      '</div></div>';
  }

  fetch("/api/fundamental/research-report", { cache: "no-store" })
    .then(function (response) {
      if (!response.ok) throw new Error("HTTP " + response.status);
      return response.json();
    })
    .then(function (payload) { render(payload.report || null); })
    .catch(function (error) {
      if (status) status.textContent = "Unavailable";
      root.innerHTML = '<div class="fine">Private fundamental report could not be loaded: ' + esc(error.message) + '</div>';
    });
})();
