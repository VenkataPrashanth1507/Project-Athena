/* Presentation-only view for the isolated versioned censored-rank consensus output. */
(function () {
  "use strict";

  var pane = document.getElementById("consensus");
  if (!pane) return;

  var els = {
    date: document.getElementById("consensus-date"),
    notice: document.getElementById("consensus-notice"),
    kpis: document.getElementById("consensus-kpis"),
    count: document.getElementById("consensus-count"),
    search: document.getElementById("consensus-search"),
    support: document.getElementById("consensus-support"),
    order: document.getElementById("consensus-order"),
    table: document.getElementById("consensus-table"),
    ml: document.getElementById("consensus-ml-status"),
    limits: document.getElementById("consensus-limitations"),
  };

  var data = null;

  function safe(value) {
    return String(value === null || value === undefined ? "—" : value)
      .replace(/[&<>"']/g, function (char) {
        return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[char];
      });
  }

  function fmt(value, digits) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    return Number(value).toLocaleString("en-IN", {
      minimumFractionDigits: 0,
      maximumFractionDigits: digits === undefined ? 2 : digits
    });
  }

  function pill(label, className) {
    return '<span class="consensus-support ' + (className || "") + '">' + safe(label) + "</span>";
  }

  function renderKpis(rows) {
    var full = rows.filter(function (row) { return row.modelSupport === row.modelCount; }).length;
    var partial = rows.length - full;
    var single = Number(data.singleRankerOnlyCount || 0);
    els.kpis.innerHTML = [
      ["Corroborated candidates", rows.length, "At least 2 ranking engines"],
      ["Full agreement", full, "All " + fmt(data.rankerCount, 0) + " active engines"],
      ["Partial agreement", partial, "Two active engines"],
      ["Single-engine only", single, "Kept outside consensus ranking"]
    ].map(function (item) {
      return '<div class="card"><div class="label">' + safe(item[0]) +
        '</div><div class="value">' + safe(fmt(item[1], 0)) +
        '</div><div class="hint">' + safe(item[2]) + "</div></div>";
    }).join("");
  }

  function renderTable() {
    var rows = Array.isArray(data.candidates) ? data.candidates.slice() : [];
    var query = String(els.search.value || "").trim().toUpperCase();
    var support = els.support.value;
    var order = els.order.value;

    rows = rows.filter(function (row) {
      return (!query || String(row.symbol || "").toUpperCase().indexOf(query) >= 0) &&
        (support === "all" || String(row.modelSupport) === support);
    });

    rows.sort(function (a, b) {
      if (order === "spread") {
        return Number(a.rankStdDev) - Number(b.rankStdDev) ||
          Number(a.meanRank) - Number(b.meanRank) ||
          a.symbol.localeCompare(b.symbol);
      }
      if (order === "symbol") return a.symbol.localeCompare(b.symbol);
      return Number(a.meanRank) - Number(b.meanRank) ||
        Number(b.modelSupport) - Number(a.modelSupport) ||
        Number(a.rankStdDev) - Number(b.rankStdDev) ||
        a.symbol.localeCompare(b.symbol);
    });

    els.count.textContent = fmt(rows.length, 0) + " shown";
    if (!rows.length) {
      els.table.innerHTML = '<div class="fine">No consensus candidates match these filters.</div>';
      return;
    }

    els.table.innerHTML = '<table><thead><tr>' +
      '<th>Cumulative rank</th><th>Symbol</th><th>Censored mean ↓</th><th>Observed mean</th><th>Missing ranks</th>' +
      '<th>V2</th><th>V3</th><th>Precision-first</th>' +
      '<th>Model support</th><th>Rank dispersion</th><th>Market cap</th>' +
      '</tr></thead><tbody>' +
      rows.map(function (row) {
        var supportLabel = row.modelSupport + "/" + row.modelCount;
        var supportClass = row.modelSupport === row.modelCount ? "full" : "partial";
        return '<tr>' +
          '<td class="consensus-rank">' + safe(row.cumulativeRank) + "</td>" +
          '<td><strong>' + safe(row.symbol) + '</strong><span class="series">' + safe(row.series) + "</span></td>" +
          '<td><strong>' + safe(fmt(row.meanRank, 2)) + "</strong></td>" +
          "<td>" + safe(fmt(row.observedMeanRank, 2)) + "</td>" +
          "<td>" + safe(fmt(row.missingRankCount, 0)) + "</td>" +
          "<td>" + safe(row.v2Rank) + "</td>" +
          "<td>" + safe(row.v3Rank) + "</td>" +
          "<td>" + safe(row.precisionFirstRank) + "</td>" +
          "<td>" + pill(supportLabel, supportClass) + "</td>" +
          "<td>" + safe(fmt(row.rankStdDev, 2)) + "</td>" +
          "<td>" + safe(row.marketCapClass) + "</td>" +
          "</tr>";
      }).join("") + "</tbody></table>";
  }

  function render() {
    var rows = Array.isArray(data.candidates) ? data.candidates : [];
    var dashboardPayload = JSON.parse(document.getElementById("payload").textContent);
    var dashboardAsOf = dashboardPayload && dashboardPayload.summary
      ? String(dashboardPayload.summary.latest || "")
      : "";
    var rankAsOf = String(data.asOf || "");
    var stale = Boolean(dashboardAsOf && rankAsOf && rankAsOf < dashboardAsOf);
    els.date.textContent = (stale ? "Shadow lag · " : "Rank snapshot · ") + safe(rankAsOf || "undated");
    renderKpis(rows);
    renderTable();

    var names = (data.availableRankers || []).map(function (row) { return row.name; });
    var freshNotice = stale
      ? "STALE RANK SNAPSHOT: dashboard data is current through " + dashboardAsOf +
        ", but model ranks are only available through " + rankAsOf +
        ". The next shadow-ranking run has not published yet. "
      : "Shadow ranks match the latest available dashboard session. ";
    var rankPolicy = Number(data.consensusAlgorithmVersion) >= 2
      ? "Missing Top-50 outputs receive a censored penalty of 51 for ordering, not an invented actual rank. Observed mean is shown separately. "
      : "Legacy consensus uses the available published ranks only. ";
    els.notice.textContent = data.status === "available"
      ? freshNotice + rows.length + " corroborated candidates ranked from " + names.join(", ") +
        ". Lower censored mean rank is better. " + rankPolicy +
        "Model support measures ranking coverage, not predictive confidence."
      : "The legacy static consensus archive is retired. Current five-name research ranks are shown in the Upstox Market Monitor and Model Performance modules.";
    els.ml.innerHTML = (data.modelChallengers || []).map(function (model) {
      return '<div class="consensus-model"><strong>' + safe(model.name) +
        '</strong><span>NO LIVE RANK PUBLISHED</span><span>' +
        safe(model.reason || "Not included in the current released shadow-ranking output.") +
        "</span></div>";
    }).join("");
    els.limits.innerHTML = (data.limitations || []).map(function (limit) {
      return '<div class="stat"><span>' + safe(limit) + "</span></div>";
    }).join("");
  }

  els.search.addEventListener("input", renderTable);
  els.support.addEventListener("change", renderTable);
  els.order.addEventListener("change", renderTable);

  fetch("consensus_rankings.json", {cache: "no-store"})
    .then(function (response) {
      if (!response.ok) throw new Error("Consensus ranking file returned HTTP " + response.status);
      return response.json();
    })
    .then(function (payload) {
      if (!payload || !Array.isArray(payload.candidates) || !Array.isArray(payload.availableRankers)) {
        throw new Error("Consensus ranking file has an invalid schema");
      }
      data = payload;
      render();
    })
    .catch(function (error) {
      els.date.textContent = "Not available";
      els.notice.textContent = "Consensus rankings are not available: " + error.message;
      els.kpis.innerHTML = "";
      els.count.textContent = "0 shown";
      els.table.innerHTML = '<div class="fine">No current-session consensus ranking has been published. Source-model outputs will not be invented or approximated.</div>';
      els.ml.innerHTML = "";
      els.limits.innerHTML = "";
    });
})();
