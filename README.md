# Project Athena — NSE Historical Research Dashboard

A low-cost, cloud-run research pipeline for NSE cash-market history. Python handles ingestion, validation and feature engineering; the browser dashboard uses a separate JavaScript application and a clean JSON analysis export.

## Data scope

- Target baseline: 500 verified NSE trading sessions.
- Primary source: official NSE archive endpoints.
- Retain raw archive responses losslessly with SHA-256 checksums.
- Normalized Parquet partitions and dashboard exports are derived from validated source files.

## Automated pipeline

There is one primary GitHub Actions workflow: **Athena Historical Research Pipeline**.

- Runs on weekdays at 19:53 Asia/Kolkata, after the cash-market session and away from the top of the hour.
- Manual runs support incremental refresh or a 1–1,000-session bootstrap.
- Collector and feature-engineering tests run before collection.
- NSE availability is checked before fetching. A failed NSE refresh does not destroy the last verified dataset: the dashboard is still rebuilt from committed data, while the run is marked failed so the refresh problem remains visible.
- Dashboard generation, analysis tests, artifact upload and persistence happen in the same run. There is no second workflow or workflow_run hand-off.
- A collector-code change also performs an incremental live refresh as an integration check. Dashboard-only source changes rebuild from the last verified data without unnecessary NSE requests.

## Dashboard analysis

The **Market Analysis** panel adds a deterministic research brief from the latest verified NSE session:

- Daily advancers/decliners and 5-/20-session participation.
- Relative-volume expansion against each security's own preceding 20-session median.
- Closing breakouts above the prior 20-session high.
- Thin-liquidity exposure and daily return dispersion.
- Momentum and volume-confirmed breakout watchlists with an explicit turnover floor.
- 60- and 120-session returns in each security's detail view.

The Exceptional Radar remains a discovery heuristic, not a calibrated probability or trading recommendation. Watchlists are screens for further review, not buy/sell signals. Sector rotation is intentionally omitted because the current source data has no dependable industry classification.

## Dashboard files

- dashboard/index.html — page shell and embedded, snapshot-specific payload.
- dashboard/dashboard_app.js — interactive browser application.
- dashboard/dashboard_data.json — readable data and analysis export.

Open the latest pipeline run under Actions and download athena-market-radar-dashboard-<run number>. Extract the ZIP and open index.html, keeping all three files in the same directory.

The repository is private and GitHub Pages is not enabled, so the Actions artifact is the private delivery link; this is not a public hosted site.

## Data integrity and limitations

- Reject weekends, holidays, HTML challenges, schema mismatches, date mismatches and duplicate security/series rows as verified sessions.
- Recovered dates have stale failure markers cleared from the manifest.
- Incremental collection commits verified progress without pretending the full baseline is complete; bootstrap still requires its selected target.
- Keep all source series in the historical store; Radar membership is restricted to classified equity instruments.
- Price returns use unadjusted close prices. Corporate actions can distort multi-session comparisons and need an adjustment layer.
- Daily OHLCV does not establish bid-ask spread, market impact or execution feasibility.
- The separate SME archive feed is not yet complete.
- No access cookies, session tokens or credentials are stored in the repository.


## Live monitor and research suggestions

- The dashboard includes a Live Monitor section that polls a server-side `/api/live/snapshot` endpoint every 15 seconds. The static GitHub Actions artifact cannot itself host a persistent feed or WebSocket; until an authorised provider and persistent runtime are configured, the UI explicitly reports that no live feed is connected.
- The expected live endpoint must return connection status, source, feed mode, quote timestamps and quote rows. Provider credentials must remain server-side; the browser must never receive API secrets.
- The Suggestions section is a separate end-of-day research shortlist, not a live forecast. It uses positive momentum and/or volume-confirmed breakout rules, with minimum turnover safeguards.
- Suggestions are gated by the latest AMFI-published market-cap classification (30-Jun-2026 file as currently published). Only Small Cap and Mid Cap names are eligible. Large-cap and unclassified names are withheld. The build fails closed for suggestions if the AMFI workbook cannot be downloaded or parsed.
- Suggestions are transparent research candidates, not calibrated probabilities, guaranteed gainers or buy/sell instructions. Their performance must continue to be forward-tested against next-session Top-10/Top-20 gainer outcomes.
- Live-feed data licensing must explicitly permit the intended personal dashboard display and any storage or modelling use. No NSE website scraping or undocumented endpoints are used.

- The Suggestions section has two distinct sources: (1) the frozen 08:00 ChatGPT forecast, if the Daily Equity Setups automation has published `data/suggestions/current.json`; and (2) Athena's independent EOD signal screen. Every assistant forecast candidate is revalidated against the official AMFI Small/Mid-cap mapping before display.
- An update to `data/suggestions/**` triggers a dashboard rebuild so the morning assistant forecast can appear without waiting for the normal end-of-day schedule.
