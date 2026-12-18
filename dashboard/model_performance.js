/* Project Athena — frozen daily forecast performance scorecard. */
(function () {
  "use strict";
  var root = document.getElementById("performance");
  if (!root) return;

  function esc(value) {
    return String(value === null || value === undefined ? "" : value)
      .replace(/[&<>"']/g, function (c) {
        return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
      });
  }
  function num(value, digits) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    return Number(value).toLocaleString("en-IN", {
      minimumFractionDigits: digits === undefined ? 2 : digits,
      maximumFractionDigits: digits === undefined ? 2 : digits,
    });
  }
  function pct(value) {
    return value === null || value === undefined ? "—" : (Number(value) > 0 ? "+" : "") + num(value, 2) + "%";
  }
  function tone(value) {
    if (value === null || value === undefined) return "";
    return Number(value) > 0 ? "pos" : Number(value) < 0 ? "neg" : "";
  }
  function stat(label, value, hint) {
    return '<div class="card"><div class="label">' + esc(label) + '</div><div class="value">' +
      esc(value) + '</div><div class="hint">' + esc(hint || "") + '</div></div>';
  }
  function renderScorecard(rows) {
    if (!rows.length) return '<div class="fine">No matured forecast outcomes yet. New predictions are frozen after the exchange close and evaluated only when later verified Upstox cash-equity sessions arrive.</div>';
    var html = "<div class='tablewrap'><table><thead><tr>" +
      ["Model", "Top-K", "Horizon", "Forecast dates", "Scored predictions", "Coverage", "Mean return", "Positive hit rate", "Excess vs universe", "Precision@K", "Recall@K"].map(function (x) {
        return "<th>" + x + "</th>";
      }).join("") + "</tr></thead><tbody>";
    rows.forEach(function (row) {
      html += "<tr><td>" + esc(row.model) + "</td><td>" + esc(row.topK) + "</td><td>" +
        esc(row.horizonSessions) + " sessions</td><td>" + esc(row.forecastDatesScored) + "</td><td>" +
        esc(row.scoredPredictions) + "</td><td>" + esc(num(row.predictionCoveragePct, 1)) + "%</td><td class='" +
        tone(row.meanReturnPctPerForecastDate) + "'>" + esc(pct(row.meanReturnPctPerForecastDate)) +
        "</td><td>" + esc(row.positiveHitRatePct === null ? "—" : num(row.positiveHitRatePct, 1) + "%") +
        "</td><td class='" + tone(row.meanExcessVsUniversePct) + "'>" + esc(pct(row.meanExcessVsUniversePct)) +
        "</td><td>" + esc(row.meanPrecisionAtKActualTopPerformersPct === null ? "—" : num(row.meanPrecisionAtKActualTopPerformersPct, 1) + "%") +
        "</td><td>" + esc(row.meanRecallAtKActualTopPerformersPct === null ? "—" : num(row.meanRecallAtKActualTopPerformersPct, 1) + "%") +
        "</td></tr>";
    });
    return html + "</tbody></table></div>";
  }
  function renderLatest(latest) {
    if (!latest) return '<div class="fine">No frozen forecast archive is attached. See the current Upstox research ranking below.</div>';
    var html = '<div class="stat"><span>Forecast session</span><strong>' + esc(latest.forecastDate) + '</strong></div>' +
      '<div class="stat"><span>Evaluation data through</span><strong>' + esc(latest.dataAsOf) + '</strong></div>';
    var models = (latest.models || []).filter(function (row) { return row.topK === 5; });
    html += '<div class="tablewrap" style="margin-top:10px"><table><thead><tr><th>Ranker</th><th>1 session</th><th>5 sessions</th><th>10 sessions</th><th>20 sessions</th></tr></thead><tbody>';
    models.forEach(function (model) {
      html += "<tr><td>" + esc(model.model) + "</td>";
      [1, 5, 10, 20].forEach(function (horizon) {
        var result = (model.horizons || []).find(function (item) { return item.horizonSessions === horizon; });
        var value = result && result.status === "scored"
          ? pct(result.meanReturnPct) + " · " + num(result.positiveHitRatePct, 0) + "% hit"
          : "Pending";
        html += "<td>" + esc(value) + "</td>";
      });
      html += "</tr>";
    });
    html += "</tbody></table></div><div class='fine'>Pending horizons are intentionally left blank until the required number of later cash-equity sessions has elapsed.</div>";
    return html;
  }
  function renderCases(cases) {
    if (!cases || !cases.length) return '<div class="fine">No tracked case-study symbols appear in the current frozen rank arrays.</div>';
    return cases.map(function (item) {
      var included = Object.keys(item.selectedAtTopK || {}).filter(function (k) { return item.selectedAtTopK[k]; });
      var finding = item.rank === null || item.rank === undefined
        ? "Not in published ranking"
        : "Rank " + item.rank + (included.length ? " · selected Top " + included.join("/") : " · outside Top 5 / 10 / 15 / 20");
      var oneDay = (item.outcomes || []).find(function (row) { return row.horizonSessions === 1; });
      var oneDayText = oneDay
        ? (oneDay.returnPct === null || oneDay.returnPct === undefined ? "1D pending" : "1D " + pct(oneDay.returnPct))
        : "";
      return '<div class="stat"><span><strong>' + esc(item.symbol) + '</strong> · ' + esc(item.model) +
        (oneDayText ? " · " + esc(oneDayText) : "") + '</span><strong>' + esc(finding) + '</strong></div>';
    }).join("");
  }
  function render(data) {
    var latest = data.latestForecast || null;
    var challenger = data.modelChallenger || {};
    document.getElementById("performanceAsOf").textContent =
      "Upstox data through " + (data.marketData && data.marketData.latest_session || "—");
    document.getElementById("performanceStatus").textContent =
      data.status === "available" ? "Scorecard available" : data.status || "Unavailable";
    document.getElementById("performanceKpis").innerHTML = [
      stat("Frozen forecast dates", num(data.forecastCount, 0), "Archived daily rankings"),
      stat("Latest market session", data.marketData && data.marketData.latest_session || "—", "Latest Upstox historical session"),
      stat("Forecast maturity", num(data.maturedForecastDateCount, 0) + " / " + num(data.forecastCount, 0),
        num(data.pendingForecastDateCount, 0) + " pending · not yet scored"),
      stat("Research target", "Intraday", "Next-session open to close"),
      stat("Forecast type", "Rank-only", "No probability or return estimate"),
    ].join("");
    document.getElementById("performanceTable").innerHTML = renderScorecard(data.scorecard || []);
    var candidates = Array.isArray(challenger.topCandidates) ? challenger.topCandidates : [];
    var candidateHtml = '<div class="panel" style="margin-top:12px"><div class="panel-head"><div><h3>Latest five Upstox research candidates</h3><div class="desc">Ensemble rank score is a percentile blend, not a probability or confidence estimate.</div></div></div>';
    if (candidates.length) {
      candidateHtml += '<div class="tablewrap"><table><thead><tr><th>Rank</th><th>Symbol</th><th>AMFI bucket</th><th>Rank score</th></tr></thead><tbody>' +
        candidates.map(function (item) {
          return '<tr><td>' + esc(item.rank) + '</td><td><strong>' + esc(item.symbol) + '</strong></td><td>' +
            esc(item.marketCapClass) + '</td><td>' + esc(num(item.rankScore, 2)) + '</td></tr>';
        }).join("") + '</tbody></table></div>';
    } else {
      candidateHtml += '<div class="fine">No private Upstox research ranking has been stored yet.</div>';
    }
    candidateHtml += '<div class="fine">Target: next-session open-to-close return. Historical walk-forward results are gross; probability, expected-return and paper-entry outputs remain disabled.</div></div>';
    document.getElementById("performanceLatest").innerHTML = renderLatest(latest) + candidateHtml;
    document.getElementById("performanceCases").innerHTML = renderCases(latest && latest.caseStudies);
    var market = data.marketData || {};
    var pit = market.pointInTimeUniverse || market.pit || {};
    document.getElementById("performanceLimitations").innerHTML =
      '<div class="stat"><span>Upstox historical corpus</span><strong>' +
      esc(market.ingestionStatus || "Not reported") + " · " +
      esc(num(market.processedInstruments, 0)) + " / " + esc(num(market.matchedInstruments, 0)) +
      " instruments · " + esc(num(market.missingInstruments, 0)) + " missing · " +
      esc(num(market.candleRows, 0)) + " candles · " + esc(num(market.sessions, 0)) + " sessions</strong></div>" +
      '<div class="stat"><span>Private training panel</span><strong>' + esc(num(market.panelRows, 0)) + ' rows · ' +
      esc(market.pointInTimeUniverse && market.pointInTimeUniverse.status || "Pending") + '</strong></div>' +
      '<div class="stat"><span>Point-in-time identity gaps</span><strong>' +
      esc(num(pit.unmatchedHistoricalIsins, 0)) + ' unmatched historical ISINs</strong></div>' +
      '<div class="stat"><span>Corporate-action coverage</span><strong>' +
      esc(market.corporate_action_coverage || data.forwardTestStatus && data.forwardTestStatus.corporateActionCoverage || "Unverified") +
      ' · ' + esc(num(market.corporateActionRows, 0)) + ' events stored, not completeness-certified</strong></div>' +
      '<div class="stat"><span>ML challenger</span><strong>' + esc(challenger.status || "Not started") + '</strong></div>' +
      '<div class="stat"><span>Training started</span><strong>' + (challenger.trainingStarted ? "Yes" : "No") + '</strong></div>' +
      (data.limitations || []).map(function (item) { return '<div class="stat"><span>' + esc(item) + '</span></div>'; }).join("");
  }
  async function load() {
    document.getElementById("performanceStatus").textContent = "Refreshing";
    try {
      var response = await fetch("/api/upstox/research-report?_" + Date.now(), {
        cache: "no-store",
        credentials: "same-origin",
        headers: { Accept: "application/json", "Cache-Control": "no-cache" },
      });
      if (!response.ok) throw new Error("HTTP " + response.status);
      var data = await response.json();
      render(data);
    } catch (error) {
      document.getElementById("performanceStatus").textContent = "Unavailable";
      document.getElementById("performanceTable").textContent =
        "No verified performance report is currently available. " + String(error.message || error);
    }
  }
  load();
  var nav = document.querySelector('.nav button[data-tab="performance"]');
  if (nav) nav.addEventListener("click", load);
})();
