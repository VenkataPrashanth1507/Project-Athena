# Athena 3.0 — Upstox-only private research architecture

**Operating mode:** private Upstox historical research, Small/Mid-cap discovery, split-invariant intraday ranking and paper-only development. The system does not place orders.

## Active architecture

`Upstox APIs → private Neon corpus → ISIN + point-in-time AMFI membership → intraday features → chronological walk-forward research → private dashboard`

- Historical candles: Upstox Historical Candle V3.
- Quote snapshots: Upstox Full Market Quotes V3.
- Corporate-action events: Upstox Fundamentals API. Events are retained and audited; an event response is not treated as a guarantee of complete historical coverage.
- Universe metadata: Upstox instrument master joined to AMFI Small/Mid-cap membership intervals by ISIN.
- Storage: private Neon PostgreSQL. Raw candles, quote payloads, event payloads and candidate lists do not enter the public Git repository.
- Runtime: Render Node service with authenticated dashboard routes; ingestion and model jobs run on GitHub Actions.

## Research ranker

The current ranker is `Athena Upstox Intraday Ensemble v1`. It uses same-session OHLC ratios, candle range, close location and turnover features. Its target is the next session's open-to-close return, measured within that session. No raw close-to-close return or absolute cross-session price feature enters this ranker.

The ensemble blends Ridge, Extra Trees, Random Forest and Histogram Gradient Boosting. Validation is chronological, uses an embargo between train and test windows, and is compared with a simple momentum baseline. The report records gross results before brokerage, taxes, spread, slippage and market impact.

The five-name output is an ordinal research ranking. Its percentile score is not a probability, calibrated confidence or expected return. No price targets, expected returns, automated entries or paper-trade admissions are published.

## Execution policy

Upstox quotes are private informational snapshots. They do not by themselves establish executable depth, market impact, circuit status, price-band headroom or a fill. The Trade Filter therefore remains fail-closed and the model sets paper admissions to zero. No broker order API is called.

## Historical artifacts

Older NSE-derived archives and model outputs are retained only as historical audit material. They are not active inputs, fallbacks, forecast sources or training data for this architecture.
