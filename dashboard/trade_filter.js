/* Independent fail-closed execution-safety view. Upstox-only private research; no order execution. */
(function () {
  "use strict";

  var payloadNode = document.getElementById("payload");
  var panes = document.getElementById("stock-intelligence-panes");
  var tabButton = document.getElementById("si-tab-trade-filter");
  if (!payloadNode || !panes || !tabButton || document.getElementById("trade-filter")) return;

  var payload;
  try {
    payload = JSON.parse(payloadNode.textContent || "{}");
  } catch (_) {
    payload = {};
  }
  var report = payload.tradeFilter || {
    status: "unavailable",
    mode: "fail_closed",
    candidates: [],
    dataLimitations: ["Trade Filter output is missing."]
  };

  var section = document.createElement("section");
  section.className = "si-pane";
  section.setAttribute("role", "tabpanel");
  section.setAttribute("aria-labelledby", "si-tab-trade-filter");
  section.setAttribute("aria-hidden", "true");
  section.id = "trade-filter";
  section.innerHTML =
    '<div class="head"><div><div class="eyebrow">09 / EXECUTION SAFETY</div><h2>Independent Trade Filter</h2><p>Safety gate downstream of Radar; rejected names remain discoveries.</p></div><span class="pill" id="tf-status">Fail-closed</span></div>' +
    '<div class="notice">Upstox-only private research mode. This panel does not place orders or certify paper-entry execution. Daily Upstox OHLCV supports research discovery, but cannot verify a live spread, order-book depth, market impact, circuit status or opening gap. Missing execution evidence blocks paper eligibility.</div>' +
    '<div class="cards" id="tf-kpis"></div>' +
    '<div class="panel"><div class="panel-head"><div><h3>Candidate-by-candidate execution assessment</h3><div class="desc">Tier thresholds are initial heuristics, not statistically validated cutoffs.</div></div></div><div id="tf-table" class="tablewrap"></div></div>' +
    '<div class="panel" style="margin-top:13px"><h3>Data contract and missing controls</h3><div id="tf-limits"></div></div>';
  panes.appendChild(section);

  function safe(value) {
    return String(value === null || value === undefined ? "—" : value)
      .replace(/[&<>"']/g, function (character) {
        return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[character];
      });
  }

  function render() {
    var rows = Array.isArray(report.candidates) ? report.candidates : [];
    var eligible = rows.filter(function (row) { return row.paperTradeEligible === true; }).length;
    var researchOnly = rows.filter(function (row) { return row.tradeabilityStatus === "research_only"; }).length;
    var untradeable = rows.filter(function (row) { return row.tradeabilityStatus === "untradeable"; }).length;
    var status = report.mode === "fail_closed"
      ? "Fail-closed · " + eligible + " paper eligible"
      : "Unavailable";
    document.getElementById("tf-status").textContent = status;

    var cards = [
      ["Shortlisted discoveries assessed", report.candidateCount || rows.length],
      ["Conditional paper candidates", report.conditionalPaperEligible || eligible],
      ["Research only", report.researchOnly === undefined ? researchOnly : report.researchOnly],
      ["Untradeable / excluded", report.untradeable === undefined ? untradeable : report.untradeable],
      ["Execution observation archive", report.observationFileStatus || "not supplied"],
      ["Assessment mode", report.mode || "fail_closed"]
    ];
    document.getElementById("tf-kpis").innerHTML = cards.map(function (item) {
      return '<div class="card"><div class="label">' + safe(item[0]) +
        '</div><div class="value">' + safe(item[1]) +
        '</div><div class="hint">Independent of Radar score and rank</div></div>';
    }).join("");

    var table = document.getElementById("tf-table");
    if (!rows.length) {
      table.innerHTML = '<div class="fine">No trade-filter candidates are available. The panel remains fail-closed.</div>';
    } else {
      table.innerHTML = '<table><thead><tr><th>Symbol</th><th>Tier</th><th>Score</th><th>Median turnover</th><th>Status</th><th>Failed / unverified controls</th></tr></thead><tbody>' +
        rows.map(function (row) {
          var checks = Array.isArray(row.checks) ? row.checks : [];
          var reasons = checks.filter(function (check) {
            return check.status === "fail" || check.status === "unverified";
          }).map(function (check) {
            return check.status.toUpperCase() + " " + check.name + ": " + check.detail;
          });
          var turnover = row.medianTurnover === null || row.medianTurnover === undefined
            ? "—"
            : "₹" + Number(row.medianTurnover).toFixed(2) + " Cr";
          var score = row.score === null || row.score === undefined ? "—" : Number(row.score).toFixed(1);
          return '<tr><td>' + safe(row.symbol) + ' <span class="series">' + safe(row.series) +
            '</span></td><td>' + safe(row.candidateTier) + '</td><td>' + safe(score) +
            '</td><td>' + safe(turnover) + '</td><td>' + safe(row.tradeabilityStatus) +
            '</td><td>' + safe(reasons.join(" · ") || "All required checks passed") + '</td></tr>';
        }).join("") + "</tbody></table>";
    }

    var limits = Array.isArray(report.dataLimitations) ? report.dataLimitations.slice() : [];
    limits.unshift("Upstox-only private dashboard. Research quotes do not establish executable fills or paper-trade eligibility.");
    limits.unshift("A paper-eligible status requires fresh, authorised, timestamped execution observations; OHLCV alone is insufficient.");
    document.getElementById("tf-limits").innerHTML = limits.map(function (item) {
      return '<div class="stat"><span>' + safe(item) + "</span></div>";
    }).join("");
  }

  render();
})();
