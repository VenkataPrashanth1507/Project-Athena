(() => {
  const root = document.getElementById("system-control");
  if (!root) return;
  const API = "https://api.github.com/repos/VenkataPrashanth1507/Project-Athena/actions/runs?per_page=12";
  const $ = (id) => document.getElementById(id);
  const esc = (value) => String(value == null ? "" : value).replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const date = (value) => {
    if (!value) return "Not reported";
    const d = new Date(value);
    return Number.isNaN(d.getTime()) ? "Not reported" : d.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" }) + " IST";
  };
  function set(id, title, detail, state) {
    const node = $(id);
    if (!node) return;
    node.innerHTML = '<strong>' + esc(title) + '</strong><span>' + esc(detail) + '</span>';
    node.className = "sc-status " + (state || "unknown");
  }
  async function json(url, allowBlocked) {
    const response = await fetch(url, { cache: "no-store", headers: { Accept: "application/json" } });
    const body = await response.json().catch(() => ({}));
    if (!response.ok && !allowBlocked) throw new Error(body.error || body.message || ("HTTP " + response.status));
    return body;
  }
  async function refresh() {
    const button = $("sc-refresh");
    if (button) { button.disabled = true; button.textContent = "Refreshing…"; }
    $("sc-checked").textContent = "Checking services and GitHub Actions…";
    const checks = await Promise.allSettled([
      json("/health"),
      json("/health/market-data"),
      json("/api/live/free-research?limit=1", true),
      json("/api/trade-filter/snapshot", true),
      json("/api/watchlist/status"),
      json(API)
    ]);
    const value = (i) => checks[i].status === "fulfilled" ? checks[i].value : null;
    const error = (i) => checks[i].status === "rejected" ? checks[i].reason.message : "";
    const app = value(0);
    set("sc-app", app && app.ok ? "Web application healthy" : "Application health unavailable", app && app.service ? app.service : error(0), app && app.ok ? "good" : "bad");
    const market = value(1);
    const providers = market && market.providers ? market.providers : {};
    const up = providers.upstox || {};
    const tokenReady = up.credentialState === "validated_on_ingestion_requests" ||
      up.transport === "request_scoped_bearer_auth" ||
      up.transport === "credential_configured";
    const coveragePct = Number(up.historyCoveragePct || 0);
    const supportedReady = tokenReady && Number(up.processedInstruments || 0) > 0 &&
      Number(up.candleRows || 0) > 0 && coveragePct >= 95;
    const corpusDetail = "Token: " + (tokenReady ? "validated per ingestion request" : "validation unavailable") +
      " · Supported PIT cohort: " + (up.processedInstruments == null ? "—" : up.processedInstruments) +
      " / " + (up.matchedInstruments == null ? "—" : up.matchedInstruments) +
      " · Coverage: " + (up.historyCoveragePct == null ? "—" : coveragePct.toFixed(2) + "%") +
      " · Excluded: " + (up.missingInstruments == null ? "—" : up.missingInstruments) +
      " · Candles: " + (up.candleRows == null ? "—" : Number(up.candleRows).toLocaleString("en-IN")) +
      " · Corporate actions: " + (up.corporateActionRows == null ? "—" : Number(up.corporateActionRows).toLocaleString("en-IN")) +
      " · Corpus record: " + (up.corpusStatus || "not started") +
      " · Latest: " + (up.latestSession || "—");
    set("sc-market",
      !tokenReady ? "Upstox credential validation unavailable" :
        supportedReady ? "Upstox research corpus ready · scoped cohort" : "Upstox corpus needs review",
      corpusDetail + (market && market.checkedAt ? " · " + date(market.checkedAt) : " · " + error(1)),
      supportedReady ? "good" : tokenReady ? "warn" : "bad");
    const research = value(2);
    set("sc-research", research ? (research.status === "data_unavailable" ? "Upstox discovery cohort pending validation" : research.status) : "Research endpoint unavailable",
      research ? (research.error || ("Candidates: " + (research.candidateCount == null ? "not reported" : research.candidateCount) + " · Data cutoff: " + (research.discoveryAsOf || "not reported") + " · Target: " + (research.targetSession || "not reported"))) : error(2),
      research && ["connected","available","no_candidates"].includes(research.status) ? "good" : "warn");
    const trade = value(3);
    set("sc-trade", trade ? (trade.mode || trade.status || "Assessment returned") : "Trade Filter unavailable",
      trade ? ("Paper eligible: " + (trade.conditionalPaperEligible == null ? "not reported" : trade.conditionalPaperEligible) + " · Research only: " + (trade.researchOnly == null ? "not reported" : trade.researchOnly)) : error(3),
      trade && Number(trade.conditionalPaperEligible || 0) === 0 ? "warn" : "good");
    const watch = value(4);
    set("sc-watchlist", watch ? (watch.status || "Watchlist status returned") : "Watchlist status unavailable",
      watch ? (watch.database && watch.database.status ? "Database: " + watch.database.status : "Database status received") : error(4),
      watch && watch.status === "connected" ? "good" : "warn");
    const actions = value(5);
    const runs = actions && Array.isArray(actions.workflow_runs) ? actions.workflow_runs : [];
    const workflowRows = runs.map((run) => {
      const state = run.conclusion || run.status || "unknown";
      return "<tr><td>" + esc(run.name) + "</td><td>" + esc(run.event) + "</td><td><span class='sc-run " + esc(state) + "'>" + esc(state) + "</span></td><td>" + esc(date(run.created_at)) + "</td><td><a href='" + esc(run.html_url) + "' target='_blank' rel='noopener noreferrer'>Open run</a></td></tr>";
    }).join("");
    $("sc-runs").innerHTML = workflowRows || "<tr><td colspan='5'>" + esc(error(5) || "No recent workflow runs were returned.") + "</td></tr>";
    $("sc-run-count").textContent = runs.length + " recent runs";
    $("sc-checked").textContent = "Last checked " + date(new Date().toISOString()) + ". GitHub run history is read-only; this page does not trigger or modify pipelines.";
    if (button) { button.disabled = false; button.textContent = "Refresh system status"; }
  }
  $("sc-refresh").addEventListener("click", refresh);
  refresh();
  window.setInterval(refresh, 60000);
})();