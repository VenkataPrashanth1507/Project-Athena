# Upstox Intraday Candles and Athena Watchlist

## Data source and credentials

Athena obtains intraday and daily candles from Upstox Candle Data V3. The server reads
`UPSTOX_ANALYTICS_TOKEN` from the Render environment. The token is never sent to the browser, written to dashboard files, or committed to Git.

NSE instruments are resolved from Upstox's public NSE BOD JSON instrument master. Athena filters to the NSE equity segment, validates the ISIN-backed `NSE_EQ|<ISIN>` instrument key, and requires an exact trading-symbol and series match before requesting candles.

## Runtime endpoints

- `GET /api/upstox/instruments?query=<symbol-or-company>` searches the cached NSE BOD instrument master.
- `GET /api/upstox/candles?symbol=<symbol>&series=EQ&timeframe=1m` resolves the instrument and fetches a current-session intraday V3 response.
- `GET /api/upstox/candles?symbol=<symbol>&series=EQ&timeframe=1D` fetches daily V3 history for watchlist charts.
- `POST /api/upstox/analysis/candlestick` applies Athena's existing deterministic daily technical-analysis rules to the selected watchlist instrument.

All application API routes remain behind the dashboard's existing authentication gate.

## Refresh and chart behavior

Supported UI intervals are 1, 2, 3, 5, 10, 15 and 30 minutes, plus 1D. The selected intraday chart is refreshed every 60 seconds only when its tab is visible and the local time is within the weekday NSE cash-market session window (09:15–15:30 Asia/Kolkata). The server coalesces concurrent requests and caches a symbol/series/timeframe response for up to 45 seconds. An explicit chart refresh bypasses the cache.

The newest intraday candle is marked as potentially in progress. These are interval OHLCV bars, not tick events, an order book, or a WebSocket stream. No stale NSE quote snapshot is converted into a candle. When Upstox does not return valid current-session bars, the chart shows an unavailable state.

## Watchlist

The Watchlist tab supports:
- Bookmarking symbols on Athena's dynamically rendered stock tables and suggestion cards.
- Searching the NSE equity instrument master by trading symbol or company name.
- Selecting an instrument with its reported NSE series.
- A saved-stock list beside an interactive candlestick chart with daily and intraday intervals.

Saved watchlist entries live in the current browser's local storage (`athena-watchlist-v1`). They are not synchronized between browsers or devices. The list is limited to 100 entries.

## AI analysis boundary

The current technical-analysis engine is used on daily candles. Intraday AI interpretations are intentionally not exposed until a separate minute-bar rule set has been validated. Daily analysis is deterministic and evidence-based; it does not output calibrated win probabilities or place orders.
