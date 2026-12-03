/* Independent execution-safety view. Radar discovery rows remain untouched. */
(function () {
  var report = (window.ATHENA_TRADE_FILTER = (window.ATHENA_TRADE_FILTER || null)) || null;
  var payload = JSON.parse(document.getElementById("payload").textContent);
  report = payload.tradeFilter || {status:"unavailable", candidates:[], dataLimitations:["Trade Filter output is missing."]};
  var tabs = document.getElementById("stock-intelligence-tabs");
  var panes = document.getElementById("stock-intelligence-panes");
  if (!tabs || !panes || document.getElementById("trade-filter")) return;
  var button = document.createElement("button");
  button.type = "button";
  button.className = "si-tab";
  button.id = "si-tab-trade-filter";
  button.setAttribute("data-si-tab", "trade-filter");
  button.setAttribute("role", "tab");
  button.setAttribute("aria-selected", "false");
  button.setAttribute("aria-controls", "trade-filter");
  button.setAttribute("tabindex", "-1");
  button.innerHTML = '<span class="si-tab-index">04</span><span class="si-tab-copy"><strong>Trade Filter</strong><small>Independent execution safety</small></span>';
  tabs.appendChild(button);
  var section = document.createElement("section");
  section.className = "si-pane";
  section.setAttribute("role", "tabpanel");
  section.setAttribute("aria-labelledby", "si-tab-trade-filter");
  section.setAttribute("aria-hidden", "true");
  section.id = "trade-filter";
  section.innerHTML = '<div class="head"><div><div class="eyebrow">09 / EXECUTION SAFETY</div><h2>Independent Trade Filter</h2><p>Safety gate downstream of Radar; rejected names remain discoveries.</p></div><span class="pill" id="tf-status">Fail-closed</span></div>' +
    '<div class="notice">Tradeability never changes Radar ranking. Missing licensed spread/depth, price-band, surveillance, market-impact or gap observations block paper eligibility. Daily OHLCV is not order flow.</div>' +
    '<div class="cards" id="tf-kpis"></div><div class="panel"><div class="panel-head"><div><h3>Candidate-by-candidate execution assessment</h3><div class="desc">Tier thresholds are initial heuristics, not statistically validated cutoffs.</div></div></div><div id="tf-table" class="tablewrap"></div></div>' +
    '<div class="panel" style="margin-top:13px"><h3>Data contract and missing controls</h3><div id="tf-limits"></div></div>';
  panes.appendChild(section);
  function safe(v) { return String(v === null || v === undefined ? "—" : v).replace(/[&<>"']/g, function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];}); }
  var rows = Array.isArray(report.candidates) ? report.candidates : [];
  var eligible = rows.filter(function(r){return r.paperTradeEligible;}).length;
  document.getElementById("tf-status").textContent = report.mode === "fail_closed" ? "Fail-closed · " + eligible + " eligible" : "Unavailable";
  document.getElementById("tf-kpis").innerHTML = [
    ["Shortlisted discoveries assessed", report.candidateCount || 0],
    ["Conditional paper candidates", report.conditionalPaperEligible || 0],
    ["Research only", report.researchOnly || 0],
    ["Untradeable / excluded", report.untradeable || 0],
    ["Observation file", report.observationFileStatus || "missing"]
  ].map(function(x){return '<div class="card"><div class="label">'+safe(x[0])+'</div><div class="value">'+safe(x[1])+'</div><div class="hint">Separate from Radar score and rank</div></div>';}).join("");
  document.getElementById("tf-table").innerHTML = '<table><thead><tr><th>Symbol</th><th>Tier</th><th>Score</th><th>Median turnover</th><th>Status</th><th>Failed / missing controls</th></tr></thead><tbody>' +
    rows.map(function(r){var failed=(r.checks||[]).filter(function(c){return c.status!=="pass";}).map(function(c){return c.name+": "+c.detail;}); return '<tr><td>'+safe(r.symbol)+' <span class="series">'+safe(r.series)+'</span></td><td>'+safe(r.candidateTier)+'</td><td>'+safe(r.score===null?"—":Number(r.score).toFixed(1))+'</td><td>'+(r.medianTurnover===null?'—':'₹'+Number(r.medianTurnover).toFixed(2)+' Cr')+'</td><td>'+safe(r.tradeabilityStatus)+'</td><td>'+safe(failed.join(" · ") || "All required checks passed")+'</td></tr>';}).join("") +
    '</tbody></table>';
  document.getElementById("tf-limits").innerHTML = (report.dataLimitations || []).map(function(x){return '<div class="stat"><span>'+safe(x)+'</span></div>';}).join("");
  button.addEventListener("click", function(){
    if (typeof window.athenaSelectIntelligenceTab === "function") {
      window.athenaSelectIntelligenceTab("trade-filter");
    }
  });
})();
