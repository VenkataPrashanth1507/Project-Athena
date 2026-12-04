#!/usr/bin/env python3
"""Install the standalone Model Performance workspace into the generated dashboard."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAV_BUTTON = (
    '<button data-tab="performance"><b>07</b> Model Performance</button>'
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
    script_tag = '<script src="model_performance.js" defer></script>'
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
        report_path.write_text(json.dumps(placeholder, indent=2) + "\\n", encoding="utf-8")
    print("Model Performance workspace and pending report placeholder installed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
