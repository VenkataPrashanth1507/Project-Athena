#!/usr/bin/env python3
"""Install the standalone Model Performance and Watchlist workspaces into the dashboard."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAV_BUTTON = (
    '<button data-tab="performance"><b>07</b> Model Performance</button>'
)
WATCHLIST_NAV_BUTTON = (
    '<button data-tab="watchlist"><b>08</b> Watchlist</button>'
)
SECTION = """
<section class="section" id="performance">
  <div class="head">
    <div><div class="eyebrow">07 / MODEL VALIDATION</div><h2>Daily model performance</h2>
      <p>Frozen end-of-day rankings matched against later verified NSE exchange-session closes.</p>
    </div>
    <span class="pill" id="performanceAsOf">Awaiting scorecard</span>
  </div>
  <div class="notice">This scorecard measures what each frozen ranker actually selected and what happened afterwards. Returns are currently raw and unadjusted; they are not trading P&amp;L, corporate-action-adjusted returns, or calibrated probability scores.</div>
  <div class="cards" id="performanceKpis">
    <div class="card"><div class="label">Forecast dates</div><div class="value">—</div><div class="hint">Frozen daily snapshots</div></div>
    <div class="card"><div class="label">Latest market session</div><div class="value">—</div><div class="hint">Verified NSE close</div></div>
    <div class="card"><div class="label">Matured scorecard rows</div><div class="value">—</div><div class="hint">Model × Top-K × horizon</div></div>
    <div class="card"><div class="label">Return basis</div><div class="value" style="font-size:15px">Raw</div><div class="hint">Corporate actions not adjusted</div></div>
    <div class="card"><div class="label">Prediction status</div><div class="value" style="font-size:15px">Rank-only</div><div class="hint">No calibrated return forecasts</div></div>
  </div>
  <div class="panel" style="margin-bottom:13px">
    <div class="panel-head"><div><h3>Aggregated model scorecard</h3><div class="desc">Top 5 / 10 / 15 / 20; one, five, ten and twenty subsequent NSE sessions.</div></div><span class="pill" id="performanceStatus">Loading</span></div>
    <div id="performanceTable" class="fine">Loading model outcomes…</div>
  </div>
  <div class="grid2">
    <div class="panel"><h3>Latest forecast · outcome maturity</h3><div id="performanceLatest" class="fine">Waiting for daily report.</div></div>
    <div class="panel"><h3>Case studies · ranker inclusion</h3><div id="performanceCases" class="fine">Waiting for daily report.</div></div>
  </div>
  <div class="panel" style="margin-top:13px"><h3>Methodology and limitations</h3><div id="performanceLimitations" class="fine">Scorecard metrics will be displayed with their data-quality limitations.</div></div>
</section>
"""

WATCHLIST_SECTION = """
<section class="section" id="watchlist">
  <div class="head">
    <div><div class="eyebrow">08 / PERSONAL MARKET TRACKER</div><h2>Watchlist</h2>
      <p>Save Athena discoveries or add any verified Small/Mid-cap NSE EQ/BZ Radar instrument. Select a saved stock to open its chart.</p>
    </div>
    <span class="pill"><strong id="watchlist-count">0</strong>&nbsp; saved stocks</span>
  </div>
  <div id="watchlist-alert" class="watchlist-alert" role="alert" aria-live="assertive" hidden></div>
    <div class="panel" style="margin-bottom:13px">
    <div class="panel-head"><div><h3>Watchlist performance</h3><div class="desc">NSE daily session changes, volume and distance to verified daily support/resistance.</div></div>
      <div class="watchlist-chart-controls"><span class="pill" id="watchlist-performance-asof">Not refreshed</span><button type="button" id="watchlist-performance-refresh">Refresh performance ↻</button></div>
    </div>
        <div class="cards" id="watchlist-performance-kpis">
      <div class="card"><div class="label">Stocks tracked</div><div class="value">—</div><div class="hint">Saved NSE instruments</div></div>
      <div class="card"><div class="label">Best session move</div><div class="value">—</div><div class="hint">Latest completed session</div></div>
      <div class="card"><div class="label">Strong movers</div><div class="value">—</div><div class="hint">Daily gain ≥ 2%</div></div>
      <div class="card"><div class="label">NSE EOD history coverage</div><div class="value">—</div><div class="hint">Verified daily Bhavcopy histories</div></div>
    </div>
    <div class="tablewrap" style="margin-top:10px">
      <table class="lp-table"><thead><tr><th>Stock</th><th>Daily change</th><th>From open</th><th>Volume</th><th>Vol / 20D avg</th><th>To support</th><th>To resistance</th><th>Bias</th><th>Analysis</th></tr></thead>
        <tbody id="watchlist-performance-rows"><tr><td colspan="9" class="watchlist-empty">Save a stock to begin monitoring its performance.</td></tr></tbody>
      </table>
    </div>
    <div id="watchlist-performance-detail" class="watchlist-performance-detail fine" aria-live="polite">Select Analyse on a stock to inspect its technical evidence, levels, indicators and available news context.</div>
  </div>
  <div class="panel" id="watchlist-eod-review" style="margin-bottom:13px">
    <div class="panel-head"><div><h3>End-of-day review</h3><div class="desc">Why did a saved stock move during the latest completed NSE session?</div></div><span class="pill" id="watchlist-eod-session">Waiting for session close</span></div>
        <div id="watchlist-eod-content" class="fine">The retrospective review appears after the cash session closes, or when you next open this workspace.</div>
  </div>
  <div class="panel" style="margin-bottom:13px">
    <form id="watchlist-search-form" class="watchlist-search-form">
      <div><label for="watchlist-search-input">Add an NSE stock</label><input id="watchlist-search-input" type="search" minlength="2" maxlength="40" autocomplete="off" placeholder="Search symbol or company name, e.g. DOMS" required></div>
      <button type="submit">Search NSE stocks</button>
    </form>
    <div id="watchlist-search-results" class="watchlist-search-results"></div>
  </div>
  <div class="watchlist-layout">
    <div class="panel watchlist-list-panel">
      <div class="panel-head"><div><h3>Saved stocks</h3><div class="desc">Select a symbol to view its chart.</div></div></div>
      <div id="watchlist-items" class="watchlist-items"><div class="watchlist-empty">Loading saved stocks…</div></div>
    </div>
    <div class="panel watchlist-chart-panel">
      <div class="panel-head"><div><h3 id="watchlist-chart-title">Select a stock</h3><div class="desc">NSE Bhavcopy daily candles only</div></div>
        <div class="watchlist-chart-controls">
          <select id="watchlist-timeframe" aria-label="Watchlist chart timeframe">
            <option value="1D">1D · NSE Daily</option>
          </select>
          <button type="button" id="watchlist-chart-refresh" aria-label="Refresh watchlist chart" title="Refresh chart">↻</button>
        </div>
      </div>
      <div id="watchlist-chart" class="watchlist-chart"><div class="watchlist-empty">Choose a saved stock to display its candlestick chart.</div></div>
      <div id="watchlist-chart-note" class="fine">NSE Bhavcopy daily OHLCV only. Intraday broker candles are disabled in NSE-only mode; daily prices are not automatically adjusted for corporate actions.</div>
    </div>
  </div>
</section>
"""


def install_view(html: str) -> str:
    if 'data-tab="performance"' not in html:
        anchor = '</nav>'
        if html.count(anchor) != 1:
            raise ValueError("Dashboard navigation anchor is missing or ambiguous")
        html = html.replace(anchor, NAV_BUTTON + anchor, 1)
    if 'id="performance"' not in html:
        anchor = '<footer>'
        if html.count(anchor) != 1:
            raise ValueError("Dashboard footer anchor is missing or ambiguous")
        html = html.replace(anchor, SECTION + anchor, 1)
    if 'data-tab="watchlist"' not in html:
        anchor = '</nav>'
        if html.count(anchor) != 1:
            raise ValueError("Dashboard navigation anchor is missing or ambiguous")
        html = html.replace(anchor, WATCHLIST_NAV_BUTTON + anchor, 1)
    if 'id="watchlist"' not in html:
        anchor = '<footer>'
        if html.count(anchor) != 1:
            raise ValueError("Dashboard footer anchor is missing or ambiguous")
        html = html.replace(anchor, WATCHLIST_SECTION + anchor, 1)
    for script_tag in (
        '<script src="model_performance.js" defer></script>',
        '<script src="watchlist.js" defer></script>',
    ):
        if script_tag not in html:
            anchor = '</body></html>'
            if html.count(anchor) != 1:
                raise ValueError("Dashboard closing body anchor is missing or ambiguous")
            html = html.replace(anchor, script_tag + anchor, 1)
    return html.replace('<div class="value">30 sec</div><div class="hint">NSE CM Market informational cache</div>',
                        '<div class="value">45 sec</div><div class="hint">NSE CM Market informational cache</div>')


def main() -> int:
    dashboard = ROOT / "dashboard"
    path = dashboard / "index.html"
    html = path.read_text(encoding="utf-8")
    updated = install_view(html)
    path.write_text(updated, encoding="utf-8")
    report_path = dashboard / "model_performance.json"
    import json
    from datetime import datetime, timezone

    existing = {}
    if report_path.exists():
        try:
            existing = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing = {}
    legacy_upstox = (
        "data_freshness" in existing
        or "latestUpstoxCorpusDate" in json.dumps(existing, ensure_ascii=False)
        or "Upstox" in json.dumps(existing, ensure_ascii=False)
    )
    if existing.get("schemaVersion") != 1 or not isinstance(existing.get("marketData"), dict) or legacy_upstox:
        manifest_path = ROOT / "data" / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
        sessions = sorted((manifest.get("sessions") or {}).keys())
        audit = manifest.get("calendarAudit") or {}
        placeholder = {
            "schemaVersion": 1,
            "status": "blocked_data_quality",
            "updatedAt": datetime.now(timezone.utc).isoformat(),
            "forecastCount": 0,
            "forecastDates": [],
            "maturedForecastDateCount": 0,
            "pendingForecastDateCount": 0,
            "marketData": {
                "verified_sessions": len(sessions),
                "first_session": sessions[0] if sessions else None,
                "latest_session": sessions[-1] if sessions else None,
                "calendar_audit": {
                    "status": audit.get("status", "not_run"),
                    "expected_sessions": audit.get("expectedSessions"),
                    "actual_sessions": audit.get("actualSessions"),
                    "missing_sessions": audit.get("missingSessions", []),
                    "unresolved_fetch_dates": audit.get("unresolvedFetchDates", []),
                },
                "pit": {"rows_with_isin": 0, "rows_total": 0},
            },
            "latestForecast": None,
            "scorecard": [],
            "modelChallenger": {
                "status": "disabled_nse_only_mode",
                "trainingStarted": False,
                "releaseReady": False,
                "probabilitiesAllowed": False,
                "predictedReturnsAllowed": False,
                "topCandidates": [],
            },
            "limitations": [
                "The NSE archive is used for research rankings and outcome evaluation only.",
                "No fitted-model predictions or calibrated probabilities are published.",
                "ML training remains blocked until applicable NSE data-use rights and corporate-action-adjusted labels are independently verified.",
                "A scorecard is withheld when the point-in-time universe or source audit is incomplete; no stale broker report is reused.",
            ],
        }
        report_path.write_text(json.dumps(placeholder, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Model Performance and Watchlist workspaces installed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
