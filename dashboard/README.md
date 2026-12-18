# Project Athena dashboard

The hosted dashboard is an authenticated, private Upstox research application. The HTML shell contains no market-price archive or candidate list. Browser modules retrieve current information from authenticated server routes backed by private Neon PostgreSQL and Upstox APIs.

## Active data paths

- Historical OHLCV: Upstox Historical Candle V3, returned by `/api/upstox/daily-history`.
- Live quote snapshots: Upstox Full Market Quotes V3, returned by `/api/live/free-research` for the five private research candidates and by the Upstox watchlist routes.
- Research model report: private Neon record returned by `/api/upstox/research-report`.
- Instrument identity: Upstox instrument master joined by ISIN.
- Point-in-time market-cap category: AMFI membership intervals, used only as classification metadata.
- Corporate-action evidence: Upstox Fundamentals event records, retained and audited separately.

Raw Upstox payloads, candle archives, quote snapshots and candidate symbols are not published in Git or in a public static JSON export. Upstox source data and derived research candidates are account-holder private information.

## Research output

Athena Upstox Intraday Ensemble v1 is a four-model chronological research ranker. It uses same-session OHLC ratios, ranges and turnover features to rank five Small/Mid-cap candidates for next-session open-to-close research. Its ensemble percentile score is an ordinal rank, not a probability, confidence estimate or expected return.

Walk-forward results are historical gross statistics and exclude trading costs. The dashboard does not issue price targets, probabilities or expected returns. No paper-trade admissions or orders are generated.

## Dashboard modules

- Upstox Market Monitor: private five-name research list, separate Upstox quote snapshots, and Upstox historical charts.
- Model Performance: private training report and chronological walk-forward summary.
- Stock Intelligence: legacy NSE-derived snapshot modules have been retired from the active data path.
- Trade Filter: fail-closed execution safety view; quote snapshots alone do not prove executable depth or fills.
- Watchlist: account-holder private saved instruments and Upstox historical reviews.

## Legacy artifacts

Older NSE-derived dashboards, reports and data exports are retained only where needed for code-history or audit purposes. Public static snapshot files are replaced with empty retirement markers, and the legacy NSE dashboard builder exits without generating market data. These files are not active feeds or model inputs.
