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

No exchange price, quote, volume, historical-candle, corporate-action or security-master feed is used as a fallback. The official cash-equity calendar is retained strictly as session-schedule metadata. All instrument identity, OHLCV, quotes and corporate-action events used by Athena must come from Upstox. The `NSE_EQ|ISIN` string is an Upstox instrument key, not a second market-data provider.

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

## Legacy data retirement

This migration removes the old Bhavcopy raw archive, normalized Bhavcopy panels, exchange-specific ingestion collectors and retired CM Market/Bhavcopy runtime adapters from the current branch. The calendar file remains schedule metadata only. Frozen focus, shadow and validation records remain historical cohort evidence, not active price inputs or training fallbacks. Earlier Git commits may still contain removed files; this change does not rewrite repository history.
