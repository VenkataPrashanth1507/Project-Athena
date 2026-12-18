# Project Athena architecture — Upstox-only private mode

## Active runtime

The active market-data provider is Upstox. The Render dashboard and GitHub Actions jobs use:

- Upstox Historical Candle V3 for daily OHLCV.
- Upstox Full Market Quotes V3 for private quote snapshots.
- Upstox Fundamentals API for corporate-action events.
- The Upstox instrument master for instrument identity.
- AMFI point-in-time snapshots only for historical Small/Mid-cap classification, not as a price or quote provider.

The active data flow is:

`Upstox → private Neon PostgreSQL → ISIN/PIT validation → research panel → Upstox intraday ranker → authenticated Athena dashboard`

No NSE Bhavcopy, NSE market-data MCP, cached NSE market snapshot or alternative-provider fallback may enter the active price, quote, feature, label or model path.

## Private data boundary

Upstox market data and derived candidate lists are account-holder private research data. Raw data and candidate records remain in Neon and authenticated dashboard responses. They must not be committed to the public repository or redistributed to other users.

## Model path

The active model uses same-session price ratios, ranges and turnover features with a next-session open-to-close target. The ensemble ranks five Small/Mid-cap candidates. It reports historical walk-forward performance as gross research statistics only. Rank scores are percentiles, not probabilities or return forecasts.

## Execution boundary

The dashboard does not place orders. Quote snapshots are not guaranteed fills or complete execution evidence. The downstream Trade Filter remains fail-closed, and paper-trade admissions are zero until a separately authorised, execution-grade evidence path is implemented and passes its own tests.

## Legacy material

Retained NSE files, scripts, frozen results and documentation are archival records only. They are not refreshed or used as data sources in the active system.
