# Project Athena — Upstox Historical Research Dashboard

A private, Upstox-powered market research and prediction system. Upstox is the sole market-data provider for active ingestion, historical OHLCV, corporate actions, quotes, Watchlist charts and model-training research. Market data is stored in the authenticated Neon database and must remain private to the account holder.

## Active provider architecture — Upstox only

**Upstox → private Neon corpus → point-in-time AMFI/ISIN validation → research features → chronological model validation → private Athena dashboard.**

- Historical prices: Upstox Historical Candle V3.
- Live quote snapshots: Upstox Full Market Quotes V3, using the account's Analytics Token.
- Corporate actions: Upstox Fundamentals API. Event availability is not treated as proof of complete history or adjustment correctness.
- Instrument identity: Upstox instrument master, joined to AMFI point-in-time Small/Mid-cap snapshots by ISIN.
- Storage: private Neon PostgreSQL. The public Git repository must never contain raw Upstox candles, quote payloads, corporate-action payloads or credentials.
- Automation: GitHub Actions workflow **Athena private Upstox historical corpus**. It ingests, audits the panel, executes the fail-closed training gate and checks that no private corpus data entered Git.

NSE market-data APIs, MCP feeds, Bhavcopy archives and NSE-derived cached snapshots are not active providers and must not be used as fallbacks. NSE is still the listing venue represented by Upstox instrument keys (for example, `NSE_EQ|ISIN`); that identifier does not mean Athena is fetching data from NSE.

## Model and release policy

The existing research rankings are not calibrated return predictions. The fitted challenger remains fail-closed until all of the following pass using the Upstox corpus:

- Point-in-time identity and Small/Mid-cap membership coverage.
- Complete, independently audited Upstox corporate-action evidence for the relevant instruments and dates.
- Correctly adjusted or safely event-screened outcome labels.
- Chronological walk-forward validation and a locked holdout.
- Sufficient matured forecast sessions and reproducible out-of-sample metrics.

Until then, Athena must not publish model probabilities, predicted returns, or paper-trade admissions as if they were validated. A successful ingestion or code-check workflow is not evidence of predictive validity.

## Private data and licensing

Upstox market data is for the account holder's permitted private use. Do not redistribute, publicly expose, or commit private market-data responses. The Render dashboard and internal corpus endpoints must remain authenticated. Keep `UPSTOX_ANALYTICS_TOKEN` in GitHub/Render secrets only.

## Dashboard

- Watchlist search reads the synced Upstox instrument master.
- Watchlist and candlestick history read the private Upstox daily-candle corpus.
- Live Watchlist quote snapshots use Upstox Full Market Quotes V3.
- If a symbol is not present in the synced corpus, Athena reports it unavailable; it never substitutes another provider's prices.
- Corporate-action coverage and raw-price limitations are shown explicitly.

## Legacy artifacts

Older NSE research archives, forecasts and workflows may remain in repository history for auditability. They are not a source of current market data and must not be refreshed, republished, or used for training. The legacy NSE refresh workflow is being retired.


A low-cost, cloud-run research pipeline for NSE cash-market history. Python handles ingestion, validation and feature engineering; the browser dashboard uses a separate JavaScript application and a clean JSON analysis export.

## Current operating mode — 15 December 2026

**NSE-only historical research is now the active operating path.** The consolidated workflow is [Athena NSE-only refresh and research](.github/workflows/athena-nse-only-refresh.yml). On a GitHub-hosted runner it incrementally collects missing official NSE daily Bhavcopy archives, preferring the UDiFF ZIP and falling back to the legacy full-Bhavcopy CSV, then validates exchange dates, schema, duplicate keys and raw-file hashes. It rebuilds the dashboard and runs the independent Athena 2.0 / 3.0 research rankings only when the archive is current.

The current NSE research outputs are **rankings and discovery shortlists, not calibrated return predictions**. The current shadow/consensus contract explicitly publishes no predicted returns or probabilities. The fitted ML challenger remains blocked until the point-in-time AMFI/ISIN universe, corporate-action-adjusted labels, data rights, and chronological validation gates are genuinely satisfied. Paper-trade eligibility remains fail-closed.

The public repository may retain legacy broker-era files and routes from earlier experiments. They are not used by the active NSE-only training pipeline. Repository visibility means every tracked file is public; do not treat any legacy data as private. Historical Git commits may retain prior files even if a later commit removes them.


## Current provider architecture — NSE-only (15 December 2026)

- The active `GET /api/live/snapshot` and `GET /api/cm-market/snapshot` routes use Upstox Full Market Quotes V3. Requests are batched within Upstox's documented instrument-key limit, and feed age and last-trade age are checked separately.
- The active `GET /api/upstox/daily-history?symbol=SYMBOL` route reads private Upstox Historical Candle V3 data from the authenticated Neon corpus. Watchlist and candlestick history use this same Upstox source.
- Upstox corporate actions are retrieved through the Upstox Fundamentals API. The dashboard explicitly marks event coverage and ratio semantics as unverified; raw candles are not represented as adjusted prices.
- The Upstox Analytics Token is a private server-side credential. Market data is for the account holder's private use only and is not redistributed or exposed to other users.
- NSE CM Market and NSE Bhavcopy MCP access is restricted to informational/display use. It is not a permitted shortcut for model training, fine-tuning, virtual trading or paper-trading simulation.
- **Fitted-model training remains blocked by evidence, not by a software flag.** A compatible written data-use agreement, complete corporate-action history, certified point-in-time identity, and chronological validation are still required. See [the NSE training-data audit](docs/TRAINING_DATA_AUDIT.md).

## Data scope

- Target baseline: 500 verified NSE trading sessions.
- Primary source: official NSE archive endpoints.
- Retain raw archive responses losslessly with SHA-256 checksums.
- Normalized Parquet partitions and dashboard exports are derived from validated source files.

## Automated pipeline

The active GitHub Actions workflow is **Athena NSE-only refresh and research**.

- Scheduled daily at 20:00 Asia/Kolkata, including weekends so official special sessions are not missed.
- Before any dashboard or ranking build, a calendar-aware gate checks that the verified archive reaches the latest expected cash session. The cutoff is 17:30 Asia/Kolkata, after the cash-market close and a conservative archive-publication buffer.
- If the expected session is missing, the workflow stops before rebuilding or publishing rankings and uploads a freshness diagnostic. It does not label an older shortlist as current.
- The workflow incrementally requests only official NSE archive files from a GitHub-hosted runner. It uses documented archive file formats, validates each session before admission, and does not bypass access controls or solve CAPTCHAs.
- Collection freshness and provenance are separate from ML training admission. A successful download or regression run does not establish model-training permission or bypass the independent data-quality, corporate-action and chronological-validation gates.
- Manual dispatch runs the same collection, freshness and provenance checks; it does not bypass them.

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

GitHub Pages is not enabled. The dashboard bundle is attached to the corresponding GitHub Actions run as an artifact; this is separate from the Render-hosted dashboard.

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

- The dashboard includes a separate Trade Filter panel showing per-candidate pass/fail/unverified controls, independent of the high-recall Radar. It remains fail-closed when no licensed execution observations are supplied.
- The dashboard includes a Live Monitor section that polls a server-side `/api/live/snapshot` endpoint every 15 seconds. The static GitHub Actions artifact cannot itself host a persistent feed or WebSocket; until an authorised provider and persistent runtime are configured, the UI explicitly reports that no live feed is connected.
- The expected live endpoint must return connection status, source, feed mode, quote timestamps and quote rows. Provider credentials must remain server-side; the browser must never receive API secrets.
- The Suggestions section is a separate end-of-day high-recall discovery shortlist, not a live forecast. Independent positive-momentum, breakout, early relative-volume ignition and turnover-ignition signals are unioned; one missing confirmation does not veto another valid discovery path.
- The live Radar universe is restricted to AMFI Small Cap and Mid Cap common-equity securities on main-board EQ/BZ series. Large-cap, unclassified, SME-platform, partly-paid, BE-ambiguous and non-equity instruments are excluded from candidate rankings. The AMFI workbook parser locates its header row and reads the published category, with rank bands as a fallback. Candidate membership is cross-checked through AMFI ISINs and the official NSE main-board symbol/series/ISIN security master; mismatches are excluded.
- Suggestions are separated into Tier 1 Exceptional, Tier 2 Speculative and Tier 3 Radar-only. Tier 1/2 are conditional paper candidates, not real orders: price-band, surveillance, live spread/depth, gap and stop-feasibility checks remain mandatory. Tier 2 requires reduced paper sizing and explicit invalidation.
- Radar scores are transparent discovery heuristics, never probabilities or expected returns. No Top-10/Top-20 probability is shown until calibrated walk-forward evidence exists. Historical category-specific backtests are disabled until point-in-time AMFI constituent snapshots are available; current membership is not applied retrospectively.
- Live-feed data licensing must explicitly permit the intended personal dashboard display and any storage or modelling use. No NSE website scraping or undocumented endpoints are used.

- The Suggestions section has two distinct sources: (1) the frozen 08:00 ChatGPT forecast, if the Daily Equity Setups automation has published `data/suggestions/current.json`; and (2) Athena's independent EOD signal screen. Every assistant forecast candidate is revalidated against the official AMFI Small/Mid-cap mapping before display.
- An update to `data/suggestions/**` triggers a dashboard rebuild so the morning assistant forecast can appear without waiting for the normal end-of-day schedule.


## Live dashboard data sources

- The dashboard backend uses NSE's official CM Market MCP via its documented `nse_get_market_movers` tool. It does not scrape NSE HTML or use undocumented endpoints.
- The feed is approximately 1–3 minutes delayed. The dashboard polls every 60 seconds; NSE's mover cache may update less frequently.
- The server filters returned movers using the official AMFI market-cap universe exported by the dashboard build. Only Small Cap and Mid Cap are displayed; Large-cap, unclassified and SME-platform series are excluded.
- NSE MCP is for personal informational viewing only. It is not a real-time execution feed, and its access does not grant commercial-use, model-training or fine-tuning rights. Live quotes are held in short-lived server memory only; they are not committed to GitHub or used to train Athena.
- ChatGPT morning forecasts and Athena's historical signal screen remain separate from the NSE delayed-price feed.


### NSE CM Market ingestion API

- The authenticated dashboard adds a **CM Market** tab and exposes `GET /api/cm-market/snapshot` for the NSE CM Market research snapshot: equity quotes, grouped broad/sectoral/strategy indices, market movers, source timestamps and provider cache status.
- Because the provider caps each equity request at 500 rows, the server queries 36 alphanumeric symbol prefixes with bounded concurrency, deduplicates symbol/series pairs and compares the retrieved count against the provider's reported EQUITY count (currently 3,157 in the feed status checked during integration).
- The response reports `universe.coverage` as `complete`, `partial`, `ambiguous` or `unverified`. Athena must not treat a partial scan as a complete universe. A prefix returning 500 rows is flagged as potentially truncated.
- The response is cached in server memory for 60 seconds. Raw provider timestamps and the server receipt timestamp are retained separately. The data is not committed to GitHub or treated as a historical training archive.
- The provider's `value` / `turnover` field is preserved as `turnoverValue`; its unit must be confirmed before it is converted into rupee-denominated liquidity thresholds.
- This endpoint supports research discovery and regime context only. It does not supply verified Level 1/2 order-book depth, executable spread, market impact or trading permissions. Trade Filter remains fail-closed until separately authorised observations are available.
- The CM Market tab displays universe coverage, selected broad/sectoral indices and the strongest retrieved equity movers; it refreshes once per minute. Server tests cover prefix scanning, source payload parsing, grouped-index flattening and explicit partial-universe reporting. They run through the existing `npm test` command and the Actions workflow path trigger for `server/**`.

### Deploy on Render Free

1. Sign in to Render and connect your GitHub account with access to this repository.
2. Choose **New → Blueprint** and select this repository on the `main` branch. Render reads `render.yaml`.
3. Set the required `ATHENA_DASHBOARD_PASSWORD` environment variable to a strong password. The dashboard uses server-side HTTP Basic Authentication; the password is never embedded in browser JavaScript.
4. Deploy the Blueprint. Open the HTTPS `onrender.com` URL and enter the password when prompted.

Render Free services can sleep after 15 minutes without inbound traffic and may take about a minute to wake. Keeping the dashboard open polls the service every 60 seconds. The free service has ephemeral storage and may restart, so only transient in-memory quote caching is used. This is a personal research view, not execution-grade trading infrastructure.


## NSE informational market-data paths

Athena's **02 – NSE Market Monitor** uses only the two official NSE public MCP data services. No broker account, broker API key, TradingView embed or third-party market-data provider is required.

### Live quotes — NSE CM Market MCP

- The authenticated `GET /api/live/free-research?limit=10` endpoint reads the latest frozen `data/suggestions/current.json` `researchCandidates` list, validates each NSE EQ Small-/Mid-cap symbol/ISIN pair against the AMFI maps, and attaches per-symbol NSE CM Market quote snapshots. It does not fall back to the historical EOD Radar list when the forecast is missing, empty or expired.
- The NSE Monitor shows the forecast date, target session, discovery data-as-of date and batch ID. The consensus score is uncalibrated research ranking, not a probability or expected return; research discoveries remain separate from paper-trade admissions.
- NSE describes this quote feed as approximately 1–3 minutes delayed and informational/educational only.
- The quote service depends on NSE's upstream all-stocks cache. When `cm_get_allstocks_status` returns `available:false` or `lastCrawled:"never"`, Athena fails fast and reports the exact cache status. It does not issue repeated calls against an empty cache or reuse an old price as fresh.
- The browser checks the watchlist snapshot every 10 seconds while the monitor is selected and visible. The server retains a 45-second in-memory cache, so the 10-second browser check is not a promise of a new upstream NSE request or a new tick each time. A successful refresh timestamp proves only that the endpoint was checked; source timestamps and cache age remain visible.

### Daily candlesticks — NSE Bhavcopy MCP

- The authenticated `GET /api/upstox/daily-history?symbol=SYMBOL` endpoint reads Upstox Historical Candle V3 data from the private Neon corpus.
- It resolves the instrument by ISIN and reads the stored daily candles and provider-returned corporate-action events from Upstox.
- The server validates date and OHLCV fields, positive prices, non-negative volume and OHLC consistency. It also checks returned corporate-action ex-dates against single-session price moves over 20%.
- The dashboard draws an Athena-native, interactive daily (1D) candlestick and volume chart. Smooth fractional drag-pan, cursor-anchored wheel zoom, a right-side price scale, crosshair OHLCV readout, keyboard navigation, quick daily-history ranges, heuristic pattern annotations, a pop-out analysis window and an expanded fullscreen workspace are available. The separate delayed CM Market quote is displayed as a quote snapshot, never converted into a synthetic candle.
- Pattern annotations are descriptive OHLC heuristics, not predictive probabilities or standalone buy/sell signals. They do not change the source granularity.
- This data updates after NSE publishes each day's Bhavcopy; it is not intraday five-minute data. Raw Bhavcopy prices are not automatically adjusted for splits or bonus issues. Matched corporate-action discontinuities and unexplained moves are called out; failed corporate-action lookup is shown as a warning.

### Intraday and Watchlist boundary — NSE-only

- Broker quote and candle integrations have been removed from the active server runtime. No broker credentials are required or read.
- The Watchlist uses verified current Radar-universe instruments and NSE Bhavcopy completed daily candles only. Intraday candles are unavailable in NSE-only mode.
- NSE CM Market quotes are delayed informational snapshots. They are displayed separately and are never converted into candles or used as execution evidence.
- The independent Trade Filter remains fail-closed because daily OHLCV and delayed snapshots do not supply an execution-grade order book, verified spread, market impact, or all official trading restrictions.

### Data-use restrictions

NSE states that MCP data is for informational/educational purposes. Its MCP disclaimer does not grant permission to commercially exploit the data or train/fine-tune AI models, algorithms or third-party applications using it. Athena therefore keeps MCP data in the dashboard display path only; it is not used as a model-training dataset or redistributed as a data product.

The monitor remains a research display, not a trading or execution system. NSE quote snapshots and daily candles do not independently approve a trade.

### Hosting and refresh

- Live quote requests: every 60 seconds while the monitor is active and visible.
- Daily history: loaded on symbol selection and manual **Refresh history**; cached in server memory for six hours.
- Render Free service: may sleep after 15 minutes without inbound activity and may take time to wake.
- Render filesystem: ephemeral. Market data caches are transient only.

See `docs/LIVE_INTRADAY_PLATFORM.md` and `docs/INTRADAY_ENTRY_CONFIRMATION.md` for provider boundaries, failure handling and the future release gate for official NSE five-minute data.


## Athena 3.0 — prediction-first research and daily focus list

Athena 3.0 is being developed alongside Athena 2.0. Existing raw NSE files, normalized Parquet history, manifests, dashboard artifacts and immutable forecast archives are retained. Fitted ML forecasts and calibrated probabilities remain suspended until the release gate passes. The separately scheduled Daily Equity Setups assistant workflow is a research process; its qualitative shortlist is not a validated ML forecast or an order instruction.

- `scripts/prediction_engine.py` defines strict point-in-time AMFI Small/Mid-cap main-board EQ eligibility, next-session cross-sectional extreme-gainer targets, simple ranking baselines, Top-10/Top-20 precision and recall, NDCG, Top-1% capture and >3%/>5% hit rates.
- `tests/test_prediction_engine.py` covers universe exclusion, target construction, ranking metrics and the release gate.
- `docs/ATHENA_3_0.md` documents architecture, known blockers and the definition of done.
- Forecasts remain suspended until audited point-in-time AMFI snapshots, corporate-action-adjusted labels, at least 60 chronological out-of-sample sessions, baseline superiority and a locked-holdout pass are demonstrated. Probabilities require a separate calibration pass.
- The AMFI history collector's 2024H1 workbook URL has been corrected, and its CI step now fails visibly instead of silently continuing after a snapshot-collection error.

The prediction module is a benchmark/evaluation harness, not yet a trained model and not a forecast generator. The feature branch adds a daily Top-5 research-focus layer that fuses V2, V3 and Precision-first ordinal rankings using Reciprocal Rank Fusion; it requires at least two rankers and two evidence families, and only allows verified Small/Mid-cap main-board EQ instruments. It writes data/focus/current.json and an immutable data/focus/daily/YYYY-MM-DD.json archive. This is a prioritised research watchlist, not a probability model or an executable trade list. A green CI run does not authorize fitted-model forecasts.



## Lightweight development checkout

For fast source review and weekend regression testing, use the private `athena-lite-runtime` branch. It excludes production market data and generated dashboard snapshots while preserving the prediction code and tests. Clone it shallowly:

```bash
git clone --depth 1 --single-branch --branch athena-lite-runtime https://github.com/VenkataPrashanth1507/Project-Athena.git
```

Use the full `main` branch for production data and scheduled market research. The lightweight branch is not a standalone production-data environment. See [the hybrid architecture](docs/HYBRID_ARCHITECTURE.md) and [lightweight runtime guide](docs/LIGHTWEIGHT_RUNTIME.md).
