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
      <p>Save Athena discoveries or add any verified NSE equity instrument. Select a saved stock to open its chart.</p>
    </div>
    <span class="pill"><strong id="watchlist-count">0</strong>&nbsp; saved stocks</span>
  </div>
  <div class="notice">Watchlist entries are saved locally in this browser. Intraday candles and daily history are requested from Upstox using the server-side Analytics Token. Minute bars refresh once per minute while this tab is open; this is not a tick-by-tick stream.</div>
  <div class="panel" style="margin-bottom:13px">
    <div class="panel-head"><div><h3>Watchlist performance</h3><div class="desc">Live session changes, volume and distance to verified daily support/resistance.</div></div>
      <div class="watchlist-chart-controls"><span class="pill" id="watchlist-performance-asof">Not refreshed</span><button type="button" id="watchlist-performance-refresh">Refresh performance ↻</button></div>
    </div>
    <div class="notice">During market hours, daily change uses the fresh Upstox last price versus the previous close, and “From open” uses the current price versus today's open. Session volume and its multiple versus the prior 20-session full-day average are provisional until close. If the quote or last-trade timestamp is stale, Athena falls back only to the latest completed daily candle and labels that basis. Support/resistance are historical technical references, not guaranteed floors or ceilings.</div>
    <div class="cards" id="watchlist-performance-kpis">
      <div class="card"><div class="label">Stocks tracked</div><div class="value">—</div><div class="hint">Saved NSE instruments</div></div>
      <div class="card"><div class="label">Best session move</div><div class="value">—</div><div class="hint">Latest completed session</div></div>
      <div class="card"><div class="label">Strong movers</div><div class="value">—</div><div class="hint">Daily gain ≥ 2%</div></div>
      <div class="card"><div class="label">Live quote coverage</div><div class="value">—</div><div class="hint">Fresh Upstox observations</div></div>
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
    <div class="notice">Athena compares the completed session's return, opening gap, intraday close, volume, breakout/trend evidence and relevant headlines. These are possible contributors—not proof of causation.</div>
    <div id="watchlist-eod-content" class="fine">The retrospective review appears after the cash session closes, or when you next open this workspace.</div>
  </div>
  <div class="panel" style="margin-bottom:13px">
    <form id="watchlist-search-form" class="watchlist-search-form">
      <div><label for="watchlist-search-input">Add an NSE stock</label><input id="watchlist-search-input" type="search" minlength="2" maxlength="40" autocomplete="off" placeholder="Search symbol or company name, e.g. RELIANCE" required></div>
      <button type="submit">Search NSE stocks</button>
    </form>
    <div id="watchlist-search-results" class="watchlist-search-results"></div>
    <div id="watchlist-message" class="fine" aria-live="polite">Bookmark a stock from Radar or search for an NSE instrument above.</div>
  </div>
  <div class="watchlist-layout">
    <div class="panel watchlist-list-panel">
      <div class="panel-head"><div><h3>Saved stocks</h3><div class="desc">Select a symbol to view its chart.</div></div></div>
      <div id="watchlist-items" class="watchlist-items"><div class="watchlist-empty">Loading saved stocks…</div></div>
    </div>
    <div class="panel watchlist-chart-panel">
      <div class="panel-head"><div><h3 id="watchlist-chart-title">Select a stock</h3><div class="desc">Daily candles or one-minute intraday OHLCV</div></div>
        <div class="watchlist-chart-controls">
          <select id="watchlist-timeframe" aria-label="Watchlist chart timeframe">
            <option value="1D">1D · Daily</option><option value="1m">1m · 1-minute candles</option>
            <option value="2m">2m</option><option value="3m">3m</option><option value="5m">5m</option>
            <option value="10m">10m</option><option value="15m">15m</option><option value="30m">30m</option>
          </select>
          <button type="button" id="watchlist-chart-refresh" aria-label="Refresh watchlist chart" title="Refresh chart">↻</button>
        </div>
      </div>
      <div id="watchlist-chart" class="watchlist-chart"><div class="watchlist-empty">Choose a saved stock to display its candlestick chart.</div></div>
      <div id="watchlist-chart-note" class="fine">Intraday 1-minute candles come from Upstox V3 for the current trading session and refresh once per minute while this tab is visible. This is OHLCV candle data, not a tick-by-tick stream.</div>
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
    return html.replace('<div class="value">30 sec</div><div class="hint">Upstox exchange quote snapshots</div>',
                        '<div class="value">1 min</div><div class="hint">Upstox REST quote snapshots</div>')


def main() -> int:
    dashboard = ROOT / "dashboard"
    path = dashboard / "index.html"
    html = path.read_text(encoding="utf-8")
    updated = install_view(html)
    path.write_text(updated, encoding="utf-8")
    report_path = dashboard / "model_performance.json"
    if not report_path.exists():
        import json
        placeholder = {
            "schemaVersion": 1,
            "status": "outcomes_pending",
            "updatedAt": None,
            "forecastCount": 0,
            "forecastDates": [],
            "marketData": {},
            "latestForecast": None,
            "scorecard": [],
            "limitations": [
                "The first independent daily model scorecard is generated after the frozen shadow-ranking workflow completes.",
                "No forecast is scored until later verified NSE exchange-session closes are available.",
            ],
        }
        report_path.write_text(json.dumps(placeholder, indent=2) + "\n")
    print("Model Performance and Watchlist workspaces installed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
