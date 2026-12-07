/* Independent execution-safety view. Radar discovery rows remain untouched. */
(function () {
  var payload = JSON.parse(document.getElementById("payload").textContent);
  var report = payload.tradeFilter || {status:"unavailable", candidates:[], dataLimitations:["Trade Filter output is missing."]};
  var panes = document.getElementById("stock-intelligence-panes");
  var tabButton = document.getElementById("si-tab-trade-filter");
  if (!panes || !tabButton || document.getElementById("trade-filter")) return;
  var section = document.createElement("section");
  section.className = "si-pane";
  section.setAttribute("role", "tabpanel");
  section.setAttribute("aria-labelledby", "si-tab-trade-filter");
  section.setAttribute("aria-hidden", "true");
  section.id = "trade-filter";
  section.innerHTML = '<div class="head"><div><div class="eyebrow">09 / EXECUTION SAFETY</div><h2>Independent Trade Filter</h2><p>Safety gate downstream of Radar; rejected names remain discoveries.</p></div><span class="pill" id="tf-status">Fail-closed</span></div>' +
    '<div class="notice">Tradeability never changes Radar ranking. Missing licensed spread/depth, price-band, surveillance, market-impact or gap observations block paper eligibility. Daily OHLCV is not order flow.</div>' +
    '<div class="panel" style="margin:12px 0"><div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap"><button id="tf-refresh" type="button" style="border:1px solid var(--line);background:var(--control-bg);color:var(--t);padding:9px 13px;border-radius:9px;font-weight:650;cursor:pointer">Refresh live assessment</button><span id="tf-live-meta" class="desc">Showing the last saved research assessment. Refresh to request a new Upstox snapshot.</span></div></div>' +
    '<div class="cards" id="tf-kpis"></div><div class="panel"><div class="panel-head"><div><h3>Candidate-by-candidate execution assessment</h3><div class="desc">Tier thresholds are initial heuristics, not statistically validated cutoffs.</div></div></div><div id="tf-table" class="tablewrap"></div></div>' +
    '<div class="panel" style="margin-top:13px"><h3>Data contract and missing controls</h3><div id="tf-limits"></div></div>';
  panes.appendChild(section);
  function safe(v) { return String(v === null || v === undefined ? "—" : v).replace(/[&<>"']/g, function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];}); }
  function render() {
    var rows = Array.isArray(report.candidates) ? report.candidates : [];
    var eligible = rows.filter(function(r){return r.paperTradeEligible;}).length;
    var mode = report.mode === "fail_closed";
    document.getElementById("tf-status").textContent = mode ? "Fail-closed · " + eligible + " eligible" : "Unavailable";
    var feed = report.feed || {};
    var quoteCoverage = feed.quoteCoveragePct === null || feed.quoteCoveragePct === undefined ? "—" : Number(feed.quoteCoveragePct).toFixed(1) + "%";
    document.getElementById("tf-kpis").innerHTML = [
      ["Shortlisted discoveries assessed", report.candidateCount || rows.length],
      ["Conditional paper candidates", report.conditionalPaperEligible || 0],
      ["Research only", report.researchOnly || 0],
      ["Untradeable / excluded", report.untradeable || 0],
      ["Upstox quote coverage", quoteCoverage],
      ["Quote feed", feed.status || report.observationFileStatus || "not refreshed"]
    ].map(function(x){return '<div class="card"><div class="label">'+safe(x[0])+'</div><div class="value">'+safe(x[1])+'</div><div class="hint">Separate from Radar score and rank</div></div>';}).join("");
    document.getElementById("tf-table").innerHTML = '<table><thead><tr><th>Symbol</th><th>Tier</th><th>Score</th><th>Median turnover</th><th>Status</th><th>Failed / unverified controls</th></tr></thead><tbody>' +
      rows.map(function(r){
        var checks=r.checks||[];
        var failed=checks.filter(function(c){return c.status==="fail";}).map(function(c){return "FAIL "+c.name+": "+c.detail;});
        var unknown=checks.filter(function(c){return c.status==="unverified";}).map(function(c){return "UNVERIFIED "+c.name+": "+c.detail;});
        var reasons=failed.concat(unknown);
        return '<tr><td>'+safe(r.symbol)+' <span class="series">'+safe(r.series)+'</span></td><td>'+safe(r.candidateTier)+'</td><td>'+safe(r.score===null?"—":Number(r.score).toFixed(1))+'</td><td>'+(r.medianTurnover===null?'—':'₹'+Number(r.medianTurnover).toFixed(2)+' Cr')+'</td><td>'+safe(r.tradeabilityStatus)+'</td><td>'+safe(reasons.join(" · ") || "All required checks passed")+'</td></tr>';
      }).join("") +
      '</tbody></table>';
    var limits=(report.dataLimitations||[]).slice();
    if (feed.error) limits.unshift("Live feed: "+feed.error);
    if (feed.capturedAt) limits.unshift("Snapshot captured: "+feed.capturedAt);
    if (feed.source) limits.unshift("Quote source: "+feed.source);
    document.getElementById("tf-limits").innerHTML = limits.map(function(x){return '<div class="stat"><span>'+safe(x)+'</span></div>';}).join("");
  }
  render();
  document.getElementById("tf-refresh").addEventListener("click", async function () {
    var button=this;
    var meta=document.getElementById("tf-live-meta");
    button.disabled=true;
    button.textContent="Refreshing…";
    meta.textContent="Requesting a fresh, server-side Upstox snapshot. Missing controls will remain unverified.";
    try {
      var response=await fetch("/api/trade-filter/snapshot",{method:"GET",headers:{Accept:"application/json"},cache:"no-store"});
      var fresh=await response.json();
      if (!response.ok || !fresh || !Array.isArray(fresh.candidates)) {
        throw new Error(fresh && fresh.error ? fresh.error : "Live Trade Filter snapshot is unavailable.");
      }
      report=fresh;
      render();
      meta.textContent="Live assessment captured at "+safe(fresh.asOf || fresh.feed?.capturedAt || "unknown time")+".";
    } catch (error) {
      meta.textContent="Refresh failed: "+safe(error && error.message ? error.message : "Unknown error")+". The saved research assessment is unchanged.";
    } finally {
      button.disabled=false;
      button.textContent="Refresh live assessment";
    }
  });
})();
