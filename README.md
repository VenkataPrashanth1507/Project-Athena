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

## Point-in-time AMFI classification archive

`scripts/collect_amfi_history.py` archives official AMFI half-year workbooks for the 2024H1 through 2026H1 measurement windows. It preserves the original XLSX files, SHA-256 hashes and normalized ISIN-keyed category snapshots under `data/raw/amfi_market_cap/` and `data/amfi_history/`.

The conservative validity policy starts a snapshot six calendar days after its measurement-window end, leaving the first five transition days unclassified because SEBI requires AMFI publication within five calendar days. This avoids using a newly published classification before it could have been available. Monthly newly-listed-stock classifications and historical symbol-change/corporate-action crosswalks still require separate handling; missing or ambiguous mappings must remain excluded.

Historical small/mid-cap backtests stay disabled until the snapshots are collected and audited and the monthly-new-listing / symbol-history gaps are addressed. Having 500 price sessions alone does not establish a leakage-safe 500-session category universe.
## Athena 2.0 discovery research

The current Radar candidate list uses a transparent six-agent discovery ensemble:

- Momentum continuation
- Volume ignition
- 20-session breakout
- Turnover ignition
- Early-reversal price-action proxy
- Emerging multi-session trend

Each agent ranks the eligible current cross-section independently. Candidate discovery is the union of triggered agents; the evidence count counts four deduplicated evidence families (price trend, participation, breakout structure and reversal structure), not non-null columns or correlated sub-signals. The ensemble score is an uncalibrated 0–100 research ranking, **not** a probability, expected return or accuracy estimate.

Catalyst intelligence is not yet connected to a verified corporate-announcement feed. Market regime is contextual, not yet a separately validated per-stock prediction agent. The current operating mode is research-only: all candidates have paper-trade eligibility disabled. BZ trade-to-trade securities may remain visible for discovery but are forced to Tier 3 research-only.

The 500-session repository is a data foundation, not proof of 500-session model validation. Historical small/mid-cap backtests remain disabled until point-in-time AMFI snapshots are collected and audited and monthly new listings / symbol changes are handled. No trained ensemble or calibrated Top-10/Top-20 probabilities are claimed.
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
- The Suggestions section is a separate end-of-day high-recall discovery shortlist, not a live forecast. Independent positive-momentum, breakout, early relative-volume ignition and turnover-ignition signals are unioned; one missing confirmation does not veto another valid discovery path.
- The live Radar universe is restricted to AMFI Small Cap and Mid Cap common-equity securities on main-board EQ/BZ series. Large-cap, unclassified, SME-platform, partly-paid, BE-ambiguous and non-equity instruments are excluded from candidate rankings. The AMFI workbook parser locates its header row and reads the published category, with rank bands as a fallback. Candidate membership is cross-checked through AMFI ISINs and the official NSE main-board symbol/series/ISIN security master; mismatches are excluded.
- Suggestions are separated into Tier 1 Exceptional, Tier 2 Speculative and Tier 3 Radar-only. Tier 1/2 are conditional paper candidates, not real orders: price-band, surveillance, live spread/depth, gap and stop-feasibility checks remain mandatory. Tier 2 requires reduced paper sizing and explicit invalidation.
- Radar scores are transparent discovery heuristics, never probabilities or expected returns. No Top-10/Top-20 probability is shown until calibrated walk-forward evidence exists. Historical category-specific backtests are disabled until point-in-time AMFI constituent snapshots are available; current membership is not applied retrospectively.
- Live-feed data licensing must explicitly permit the intended personal dashboard display and any storage or modelling use. No NSE website scraping or undocumented endpoints are used.

- The Suggestions section has two distinct sources: (1) the frozen 08:00 ChatGPT forecast, if the Daily Equity Setups automation has published `data/suggestions/current.json`; and (2) Athena's independent EOD signal screen. Every assistant forecast candidate is revalidated against the official AMFI Small/Mid-cap mapping before display.
- An update to `data/suggestions/**` triggers a dashboard rebuild so the morning assistant forecast can appear without waiting for the normal end-of-day schedule.


## Delayed live dashboard (no broker account)

- The dashboard backend uses NSE's official CM Market MCP via its documented `nse_get_market_movers` tool. It does not scrape NSE HTML or use undocumented endpoints.
- The feed is approximately 1–3 minutes delayed. The dashboard polls every 60 seconds; NSE's mover cache may update less frequently.
- The server filters returned movers using the official AMFI market-cap universe exported by the dashboard build. Only Small Cap and Mid Cap are displayed; Large-cap, unclassified and SME-platform series are excluded.
- NSE MCP is for personal informational viewing only. It is not a real-time execution feed, and its access does not grant commercial-use, model-training or fine-tuning rights. Live quotes are held in short-lived server memory only; they are not committed to GitHub or used to train Athena.
- ChatGPT morning forecasts and Athena's historical signal screen remain separate from the NSE delayed-price feed.

### Deploy on Render Free

1. Sign in to Render and connect your GitHub account with access to this private repository.
2. Choose **New → Blueprint** and select this repository on the `main` branch. Render reads `render.yaml`.
3. Set the required `ATHENA_DASHBOARD_PASSWORD` environment variable to a strong password. The dashboard uses server-side HTTP Basic Authentication; the password is never embedded in browser JavaScript.
4. Deploy the Blueprint. Open the HTTPS `onrender.com` URL and enter the password when prompted.

Render Free services can sleep after 15 minutes without inbound traffic and may take about a minute to wake. Keeping the dashboard open polls the service every 60 seconds. The free service has ephemeral storage and may restart, so only transient in-memory quote caching is used. This is a personal research view, not execution-grade trading infrastructure.

## Athena 3.0 — prediction-first rebuild (forecasting suspended)

Athena 3.0 is being developed alongside Athena 2.0. Existing raw NSE files, normalized Parquet history, manifests, dashboard artifacts and immutable forecast archives are retained. The scheduled morning forecast automation is paused until the release gate passes.

- `scripts/prediction_engine.py` defines strict point-in-time AMFI Small/Mid-cap main-board EQ eligibility, next-session cross-sectional extreme-gainer targets, simple ranking baselines, Top-10/Top-20 precision and recall, NDCG, Top-1% capture and >3%/>5% hit rates.
- `tests/test_prediction_engine.py` covers universe exclusion, target construction, ranking metrics and the release gate.
- `docs/ATHENA_3_0.md` documents architecture, known blockers and the definition of done.
- Forecasts remain suspended until audited point-in-time AMFI snapshots, corporate-action-adjusted labels, at least 60 chronological out-of-sample sessions, baseline superiority and a locked-holdout pass are demonstrated. Probabilities require a separate calibration pass.
- The AMFI history collector's 2024H1 workbook URL has been corrected, and its CI step now fails visibly instead of silently continuing after a snapshot-collection error.

The new prediction module is a benchmark/evaluation harness, not yet a trained model and not a forecast generator. A green CI run does not by itself authorize forecast resumption.



## Athena 3.1 — Corporate Catalyst Intelligence (initial ingestion layer)

- Collects NSE-hosted RSS feeds for announcements, financial results, board meetings, corporate actions, integrated financials, shareholding, insider trading and circulars.
- Resolves issuer names conservatively against the official NSE equity security master; ambiguous and unresolved items remain flagged for review.
- Preserves feed snapshots with SHA-256 hashes and appends deduplicated event records to `data/catalysts/events.jsonl`.
- Stores original publication timestamps, collection timestamps, source links, feed provenance, extracted money/percentage mentions and deterministic event categories.
- Catalyst direction, materiality and review status intentionally remain unassessed/pending. The ingestion layer does not claim that an announcement is positive or price-sensitive merely because it is official.
- The collector is scheduled every 30 minutes during the India cash-market window. RSS is a discovery layer, not a complete archival guarantee; NSE corporate-filings CSV/XBRL reconciliation and attachment retrieval/verification are follow-on stages.
- Catalyst data is isolated from Athena 2.0 and 3.0 ranking features until point-in-time backtesting demonstrates incremental value. It must not rewrite or retrospectively explain frozen predictions.


## Athena 3.2 — Accuracy Engine

- Adds a chronological benchmark across six simple baselines, Athena 2.0 discovery and Athena 3.0 ranking.
- Uses a trailing 60-labelled-session selector, choosing the model for each date only from prior-session Precision@10 results.
- Applies conservative AMFI snapshot effective dates and excludes ambiguous symbol/ISIN matches and non-EQ series.
- Produces an immutable dated research batch, current pointer and model-comparison JSON artifact. A pull-request run evaluates and uploads an artifact; a manual workflow dispatch on main persists the dated research ledger.
- The latest Top-10 remains research-only. Forecast release is blocked pending historical symbol/ISIN and new-listing audit, corporate-action-adjusted labels, locked holdout validation and realistic execution-cost analysis.
- A 10/10 hit rate is an aspiration, not a guaranteed outcome or model acceptance criterion.

See docs/ATHENA_3_2.md for the methodology and release gate.
