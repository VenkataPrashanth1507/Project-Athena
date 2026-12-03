# Athena Intraday Data — NSE-Only Release Boundary

## Current supported NSE data

Athena's no-broker implementation has two official NSE data paths:

1. **CM Market Live MCP** provides delayed/cached quote snapshots (NSE describes approximately 1–3 minutes of delay).
2. **NSE Bhavcopy MCP** provides daily end-of-day OHLCV history.

CM Market quote snapshots are not OHLCV candle records. The dashboard must never convert an occasional LTP sample into a purported exchange candle or fill missing open, high, low, close or volume fields.

## Five-minute candles are not in the free NSE MCP feed

The public NSE Bhavcopy MCP provides daily OHLCV, not intraday five-minute bars. The public CM Market MCP provides delayed quote snapshots and market data, not a documented five-minute OHLCV series.

NSE separately lists a 1-minute and 5-minute Snapshot Data product. It is delivered as binary files through SFTP and is part of NSE's paid real-time data offering. Athena does not currently subscribe to this product.

Therefore the current NSE-only dashboard:
- Displays the latest available delayed quote snapshot when the CM Market cache is populated.
- Displays official daily Bhavcopy candles for the selected verified Radar candidate.
- Does not claim intraday five-minute candle coverage.
- Does not create intraday entry confirmations from quote snapshots.
- Does not use a broker account, broker API token or third-party market-data provider.

## Live cache failure handling

The CM Market watchlist endpoint checks NSE's all-stocks cache before requesting quotes.

- `available:false` is a provider-unavailable state.
- `lastCrawled:"never"` means the cache has not been populated.
- Athena fails fast and returns a visible explanation instead of retrying all candidates against the same empty cache.
- The external NSE MCP crawler is not controlled by this application. If it remains unavailable during the cash session, the issue is upstream and must be escalated to the NSE MCP service owner.

## Daily candle integrity

Daily Bhavcopy rows are accepted only when:
- A valid trading date is present.
- Open, high, low, close and volume are numeric and present.
- Prices are positive, volume is non-negative and OHLC inequalities hold.
- Duplicate session dates are removed.
- The rows are sorted chronologically.

NSE's Bhavcopy history is end-of-day and raw as published. Corporate actions such as splits and bonuses must be checked before comparing older prices or calculating long-window returns.

## NSE MCP use restrictions

NSE states that MCP data is for informational/educational purposes. Access does not grant permission to commercially exploit the data or train/fine-tune AI systems, models, algorithms or third-party applications using it. Athena must keep this data in its display path only, not in model training or redistributed data products.

## Future release gate for 5-minute candles

A future NSE-only intraday release requires an authorised NSE 1-minute/5-minute Snapshot Data subscription and:
- Confirmed display/non-display permissions for Athena's intended private research use.
- SFTP access and file-format specification.
- A parser tested against official snapshot files and trading-calendar gaps.
- Timestamp and sequence validation, no synthetic or forward-filled bars.
- Reconciliation against independently observed NSE session data.
- Separate validation of any downstream technical rules.

Until those conditions are satisfied, intraday candle and signal status remains unavailable / research-only. Athena will not show fabricated candles or claim a 5-minute live feed.

## Official references

- [NSE Market Data MCP](https://www.nseindia.in/nse-mcp)
- [NSE Paid Real-time Data and 1-minute/5-minute snapshots](https://www.nseindia.in/static/market-data/real-time-data-subscription)
- [NSE Data Sharing & Usage Policy](https://www.nseindia.in/static/market-data/nse-data-policy)
