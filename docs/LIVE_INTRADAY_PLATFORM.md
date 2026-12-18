# Athena live research monitor — Upstox

## Provider contract

The live monitor is based only on the account holder's Upstox connection:

- Upstox Full Market Quotes V3 supplies request-time quote snapshots for the five current private research candidates or saved Watchlist instruments.
- Upstox Historical Candle V3 supplies completed daily OHLCV candles for charts and technical analysis.
- Upstox Fundamentals supplies corporate-action event records for the private research audit.
- Upstox instrument-master keys are resolved by ISIN, and AMFI point-in-time metadata is used only to validate Small/Mid-cap membership.

The monitor keeps the provider timestamp separate from Athena's receipt timestamp. A quote response does not prove that the last trade is fresh or that an order can be filled. Missing or stale values remain blank. Quote samples are never converted into fabricated candles.

## Five-name monitor

The private Upstox intraday ensemble publishes five rank-only research candidates into the authenticated dashboard. The monitor resolves those symbols against the currently valid Upstox Small/Mid universe and requests Upstox quote snapshots. The percentile rank is not a probability, confidence or expected return.

## Execution safety

The dashboard does not submit orders. Quote snapshots do not establish full depth, market impact, circuit status, opening gap or stop-loss feasibility. The Trade Filter remains fail-closed and paper-trade admissions are zero.

## Operations

GitHub Actions runs private ingestion, corpus checks, panel construction, chronological model validation and report publication. Render serves the dashboard and authenticated private report endpoints. Raw Upstox candles, quote payloads, corporate-action payloads and candidate rows remain outside public Git.
