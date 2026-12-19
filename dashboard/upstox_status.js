/* Upstox-only dashboard status and cohort views. No legacy NSE JSON is reused. */
(function () {
  "use strict";
  var healthUrl = "/health/market-data?_=" + Date.now();
  var reportUrl = "/api/upstox/research-report?_=" + Date.now();
  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
      return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];
    });
  }
  function n(value, digits) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    return Number(value).toLocaleString("en-IN", {maximumFractionDigits: digits === undefined ? 0 : digits});
  }
  function pct(value) {
    return value === null || value === undefined || !Number.isFinite(Number(value)) ? "—" : Number(value).toFixed(2) + "%";
  }
  function card(label, value, hint) {
    return '<div class="card"><div class="label">' + esc(label) + '</div><div class="value">' +
      esc(value) + '</div><div class="hint">' + esc(hint || "") + '</div></div>';
  }
  function stat(label, value) {
    return '<div class="stat"><span>' + esc(label) + '</span><strong>' + esc(value) + '</strong></div>';
  }
  function clearAfterHead(root, html) {
    var head = root.querySelector(":scope > .head");
    Array.from(root.children).forEach(function (node) { if (node !== head) node.remove(); });
    root.insertAdjacentHTML("beforeend", html);
  }
  function renderCandidates(report) {
    var rows = Array.isArray(report && report.topCandidates) ? report.topCandidates : [];
    var target = document.getElementById("suggestionList");
    var kpis = document.getElementById("suggestionKpis");
    var notice = document.getElementById("suggestionNotice");
    var date = document.getElementById("suggestionDate");
    var method = document.getElementById("suggestionMethod");
    if (!target || !kpis || !notice || !date || !method) return;
    date.textContent = "Research as of " + String(report && report.forecastDate || "not reported");
    kpis.innerHTML = [
      card("Upstox rank candidates", n(rows.length), "Private research shortlist"),
      card("Small-cap", n(rows.filter(function (x) { return x.marketCapClass === "Small Cap"; }).length), "Point-in-time AMFI bucket"),
      card("Mid-cap", n(rows.filter(function (x) { return x.marketCapClass === "Mid Cap"; }).length), "Point-in-time AMFI bucket"),
      card("Paper-trade admissions", "0", "Rank-only research. No orders.")
    ].join("");
    notice.textContent = rows.length
      ? "These are the current private Upstox rank-only discoveries from the trained intraday ensemble. They are ordinal research priorities, not probabilities, predicted returns, independent signal confirmations or buy/sell instructions. All remain research-only."
      : "No Upstox rank report is currently published. The empty legacy NSE screen is not being substituted.";
    target.innerHTML = rows.length ? rows.map(function (row, index) {
      return '<article class="suggestion-card"><div class="suggestion-top"><div><div class="eyebrow">RANK ' +
        esc(row.rank || index + 1) + ' · ' + esc(row.marketCapClass || "Unclassified") +
        '</div><h3>' + esc(row.symbol) + ' <span class="series">EQ</span></h3></div><span class="score">' +
        esc(n(row.rankScore, 2)) + '</span></div><div class="suggestion-meta">' +
        '<span class="suggestion-chip">Private Upstox rank</span><span class="suggestion-chip">Research only</span></div>' +
        '<div class="stat"><span>Market-cap bucket</span><strong>' + esc(row.marketCapClass || "Unclassified") + '</strong></div>' +
        '<div class="suggestion-risk">Rank score is a percentile blend, not a calibrated confidence estimate. No entry, target, stop or paper-trade admission is generated.</div></article>';
    }).join("") : '<div class="fine">No validated private Upstox research ranking is available right now.</div>';
    method.textContent = "Source: the private Upstox intraday research report in Neon. The five-name rank list is separate from live quotations and execution checks. Legacy NSE Radar, momentum and breakout rules are not being presented as current Upstox outputs.";
  }
  function renderOverview(health, report) {
    var root = document.getElementById("overview");
    if (!root) return;
    var up = health.providers && health.providers.upstox || {};
    var walk = report && report.walkForward || {};
    var training = report || {};
    var coverage = Number(up.historyCoveragePct || 0);
    var processed = Number(up.processedInstruments || 0);
    var matched = Number(up.matchedInstruments || 0);
    var headText = document.getElementById("daterange");
    if (headText) headText.textContent = "Upstox Historical Candle V3 · " + String(up.firstSession || "—") +
      " to " + String(up.latestSession || "—") + " · " + n(processed) + " / " + n(matched) +
      " current point-in-time cohort instruments with history (" + pct(coverage) + ")";
    var header = document.getElementById("datetag");
    if (header) header.textContent = "Latest session · Upstox " + String(up.latestSession || "—") + " · " + pct(coverage) + " coverage";
    var banner = document.querySelector("main > .notice");
    if (banner) banner.textContent = "UPSTOX-ONLY PRIVATE RESEARCH. Historical corpus: " + n(up.candleRows) +
      " daily candle rows across " + n(processed) + " / " + n(matched) + " point-in-time cohort instruments (" +
      pct(coverage) + "). " + n(up.missingInstruments) + " unsupported historical instrument keys remain excluded and disclosed. " +
      "Live quotes are requested only during the NSE cash session. Research ranks are not probabilities or trade approvals.";
    clearAfterHead(root,
      '<div class="cards">' +
        card("Supported PIT cohort", n(processed) + " / " + n(matched), "Mapped instruments with historical coverage") +
        card("History coverage", pct(coverage), "Supported point-in-time cohort, not exchange-wide coverage") +
        card("Daily candle rows", n(up.candleRows), "Private Neon · Upstox Historical Candle V3") +
        card("Ranker training rows", n(training.trainingRows), n(training.trainingSessions) + " training sessions") +
        card("Walk-forward test days", n(walk.test_sessions), "Chronological out-of-sample sessions") +
      '</div>' +
      '<div class="grid2" style="margin-top:13px">' +
        '<div class="panel"><h3>Historical corpus</h3>' +
          stat("First stored session", up.firstSession || "—") +
          stat("Latest stored session", up.latestSession || "—") +
          stat("Verified successor ISIN mappings", n(up.verifiedSuccessorIsinMappings)) +
          stat("Unsupported / unresolved instrument keys", n(up.unsupportedHistoricalInstruments && up.unsupportedHistoricalInstruments.total)) +
          stat("Paper-trade admissions", "0 · disabled") +
        '</div>' +
        '<div class="panel"><h3>Corporate-action ledger</h3>' +
          stat("Stored action rows", n(up.corporateActionRows)) +
          stat("ISINs represented", n(up.corporateActionInstrumentCount)) +
          stat("Ledger date range", (up.firstCorporateActionDate || "—") + " to " + (up.latestCorporateActionDate || "—")) +
          '<div class="fine">This is the currently stored corporate-action ledger, not proof of complete adjustment coverage for every instrument and every historical session. Multi-session return interpretation remains subject to event-level verification.</div>' +
        '</div>' +
      '</div>' +
      '<div class="panel" style="margin-top:13px"><h3>Latest five rank-only research discoveries</h3>' +
        '<div class="desc">These are private research rankings, not calibrated probabilities, expected returns or orders.</div>' +
        (report && Array.isArray(report.topCandidates) && report.topCandidates.length ?
          '<div class="tablewrap" style="margin-top:9px"><table><thead><tr><th>Rank</th><th>Symbol</th><th>AMFI cohort</th><th>Rank score</th></tr></thead><tbody>' +
          report.topCandidates.map(function (x) { return '<tr><td>' + esc(x.rank) + '</td><td><strong>' + esc(x.symbol) +
            '</strong></td><td>' + esc(x.marketCapClass) + '</td><td>' + esc(n(x.rankScore, 2)) + '</td></tr>'; }).join("") +
          '</tbody></table></div>' : '<div class="fine">No private Upstox rank-only report is available.</div>') +
      '</div>' +
      '<div class="fine">The old NSE-derived market breadth, aggregate turnover, historical Radar and static chart payloads are intentionally not reused in this Upstox-only workspace. Their historical zero placeholders have been removed rather than treated as current market observations.</div>'
    );
  }
  function renderQuality(health) {
    var root = document.getElementById("quality");
    if (!root) return;
    var up = health.providers && health.providers.upstox || {};
    var unsupported = up.unsupportedHistoricalInstruments || {};
    clearAfterHead(root,
      '<div class="cards">' +
        card("Supported PIT instruments", n(up.processedInstruments) + " / " + n(up.matchedInstruments), "Mapped historical cohort") +
        card("History coverage", pct(up.historyCoveragePct), "Current supported cohort") +
        card("Daily candle rows", n(up.candleRows), "Stored in private Neon") +
        card("Successor ISIN mappings", n(up.verifiedSuccessorIsinMappings), "Verified identity transitions retained") +
        card("Corporate-action rows", n(up.corporateActionRows), n(up.corporateActionInstrumentCount) + " ISINs represented") +
        card("Excluded instrument keys", n(unsupported.total), "Not fabricated or retried by default") +
      '</div>' +
      '<div class="grid2" style="margin-top:13px">' +
        '<div class="panel"><h3>Historical coverage window</h3>' +
          stat("First session", up.firstSession || "—") +
          stat("Latest session", up.latestSession || "—") +
          stat("Supported cohort denominator", n(up.universeInstruments || up.matchedInstruments)) +
          stat("Processed with history", n(up.processedInstruments)) +
          stat("Coverage", pct(up.historyCoveragePct)) +
        '</div>' +
        '<div class="panel"><h3>Known exclusions and identity handling</h3>' +
          stat("Legacy ISIN keys", n(unsupported.legacyIsinKeys)) +
          stat("Suspended-master NSE_EQ keys", n(unsupported.suspendedMasterNseEqKeys)) +
          stat("Upstox provider code", unsupported.providerErrorCode || "—") +
          stat("Verified successor mappings", n(up.verifiedSuccessorIsinMappings)) +
          stat("Superseded historical rows without candles", n(up.supersededNoHistoryInstrumentRows)) +
        '</div>' +
      '</div>' +
      '<div class="panel" style="margin-top:13px"><h3>Corporate-action coverage</h3>' +
        stat("Stored rows", n(up.corporateActionRows)) +
        stat("ISINs represented", n(up.corporateActionInstrumentCount)) +
        stat("Available event window", (up.firstCorporateActionDate || "—") + " to " + (up.latestCorporateActionDate || "—")) +
        '<div class="fine">The endpoint does not publish row-level duplicate, missing-close or exchange-date audit totals for this Upstox corpus. Those values are therefore not shown as zero. The action ledger is not represented as complete outside its recorded event window.</div>' +
      '</div>' +
      '<div class="panel" style="margin-top:13px"><h3>Interpretation and release boundaries</h3>' +
        '<div class="fine">The 93 unresolved keys comprise ' + n(unsupported.legacyIsinKeys) + ' legacy ISIN keys and ' +
          n(unsupported.suspendedMasterNseEqKeys) + ' suspended-master NSE_EQ keys that Upstox does not recognise (' +
          esc(unsupported.providerErrorCode || "provider error unavailable") + '). They remain explicit exclusions; no candle history is inferred for them.</div>' +
        '<div class="fine">The supported cohort is ' + n(up.processedInstruments) + ' of ' + n(up.matchedInstruments) +
          ' instruments. This is not a claim of 100% exchange-wide historical coverage, and the cohort may not represent excluded or suspended names.</div>' +
        '<div class="fine">Historical prices remain subject to corporate-action adjustment limitations. The ranker remains rank-only; probabilities, predicted returns and paper-trade admissions stay disabled.</div>' +
      '</div>'
    );
  }
  function renderRetiredPages() {
    var activity = document.getElementById("activity");
    if (activity) clearAfterHead(activity,
      '<div class="panel"><h3>Upstox activity scanner not published</h3><div class="fine">The previous relative-volume and turnover tables were populated from the retired NSE dashboard payload. They are not currently recalculated from the supported Upstox corpus, so no zero rankings or substitute values are shown here.</div></div>');
    var backtest = document.getElementById("backtest");
    if (backtest) clearAfterHead(backtest,
      '<div class="panel"><h3>Legacy Radar diagnostics retired</h3><div class="fine">The old top-5% NSE Radar test is not valid for the current Upstox intraday ranker and is intentionally not shown as an empty or zero-return test.</div><button type="button" id="open-upstox-performance">Open Upstox Model Performance</button></div>');
    var open = document.getElementById("open-upstox-performance");
    if (open) open.addEventListener("click", function () {
      var button = document.querySelector('.nav button[data-tab="performance"]');
      if (button) button.click();
    });
    ["analysis", "radar"].forEach(function (id) {
      var pane = document.getElementById(id);
      if (!pane) return;
      var head = pane.querySelector(":scope > .head");
      Array.from(pane.children).forEach(function (node) { if (node !== head) node.remove(); });
      pane.insertAdjacentHTML("beforeend",
        '<div class="panel"><h3>Legacy NSE engine not active</h3><div class="fine">This independent screen has not yet been rebuilt against the supported private Upstox corpus. Its retired NSE-era empty results are not market findings. Use the current Upstox rank-only shortlist for research; keep execution checks separate.</div></div>');
    });
    var fundamental = document.getElementById("fundamental-momentum");
    if (fundamental) {
      var fundamentalHead = fundamental.querySelector(":scope > .head");
      Array.from(fundamental.children).forEach(function (node) {
        if (node !== fundamentalHead) node.remove();
      });
      var fundamentalStatus = document.getElementById("fundamentalMomentumStatus");
      if (fundamentalStatus) fundamentalStatus.textContent = "PAUSED · BSE SOURCE RETIRED";
      fundamental.insertAdjacentHTML("beforeend",
        '<div class="panel"><h3>Fundamental module paused for the Upstox-only scope</h3>' +
        '<div class="fine">The previous pilot used standalone BSE financial-statement filings. BSE is outside the active NSE / Upstox data scope, so those records and its pilot performance are not displayed or used by Athena. This module remains paused until an authorised, point-in-time fundamental source compatible with the active scope is integrated and validated. No BSE-based fundamental signal is passed to the Upstox ranker.</div></div>');
    }
  }
  async function load() {
    try {
      var responses = await Promise.all([
        fetch(healthUrl, {cache:"no-store",headers:{Accept:"application/json"}}),
        fetch(reportUrl, {cache:"no-store",credentials:"same-origin",headers:{Accept:"application/json"}})
      ]);
      var health = await responses[0].json();
      if (!responses[0].ok || !health || !health.providers || !health.providers.upstox) {
        throw new Error("Upstox corpus health did not return its expected data shape.");
      }
      var reportPayload = responses[1].ok ? await responses[1].json() : null;
      var report = reportPayload && reportPayload.modelChallenger;
      if (report && report.status !== "research_rank_only") report = null;
      renderOverview(health, report);
      renderQuality(health);
      renderCandidates(report);
      renderRetiredPages();
    } catch (error) {
      var note = document.querySelector("main > .notice");
      if (note) note.textContent = "Upstox status panels could not refresh: " + String(error && error.message || error) +
        ". The dashboard will not substitute legacy NSE values.";
    }
  }
  load();
})();