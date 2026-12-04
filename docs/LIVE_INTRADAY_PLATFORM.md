# Athena Market Data Platform

> **Provider migration — 4 December 2026:** The primary Athena Live Monitor now uses the Upstox Full Market Quote API v2 through the protected server route `GET /api/live/snapshot`. The NSE CM Market MCP and Bhavcopy material below describes legacy/reference-only components; it is not the primary live quote source and NSE MCP data is not admitted to the Upstox ML training corpus. See [UPSTOX_PRIVATE_DATA.md](UPSTOX_PRIVATE_DATA.md) for token setup, private-use restrictions and calibration gates. Historical Upstox ingestion is not yet active, so no fitted model is claimed.

## Operating principle

Project Athena uses NSE's own public MCP servers only. The dashboard does not require a broker account, broker API key, paid broker market-data product, TradingView embed or third-party quote provider.

Two separate NSE MCP servers are used because they provide different data products:

- **CM Market Live:** delayed quote snapshots and market data.
- **NSE Bhavcopy:** daily end-of-day OHLCV history.

They are not interchangeable. The quote feed is not a candle feed.

## Live quote snapshots — NSE CM Market MCP

The authenticated endpoint `GET /api/live/free-research?limit=10`:

1. Reads Athena's latest end-of-day Radar candidates.
2. Retains only verified NSE main-board EQ Small-/Mid-cap securities where AMFI category, symbol and ISIN mappings agree.
3. Requests per-symbol quote snapshots from the official NSE CM Market MCP.
4. Counts a quote only when the returned symbol/series matches the verified candidate and LTP is finite and positive.
5. Preserves source timestamp and receipt time separately. Missing fields remain null.

NSE describes CM Market MCP prices as approximately 1–3 minutes delayed. This is an informational snapshot, not a tick-by-tick stream, exchange order book, or execution feed.

### Cache health and fail-closed behaviour

The watchlist quote tool depends on the upstream all-stocks cache. Athena checks `cm_get_allstocks_status` before requesting per-symbol quotes.

- If `available:false`, Athena stops immediately and reports the upstream cache status.
- If `lastCrawled:"never"`, Athena reports that the upstream crawler has not populated the cache.
- It does not repeatedly call quote endpoints that depend on the same empty cache.
- It does not substitute a previous price, invent a timestamp, or mark an old value as fresh.

The NSE MCP service owns that crawler/cache. Athena cannot force the external crawler to run. A cache state that remains unavailable during the NSE cash session must be treated as an upstream NSE MCP service issue, not a dashboard refresh failure.

The browser checks the watchlist snapshot every 10 seconds while the monitor is selected and visible. The server keeps a 45-second in-memory cache, so those browser checks do not force a new NSE MCP request every time. The upstream snapshot itself is typically delayed by approximately 1–3 minutes and may remain unchanged across several checks. Athena displays cache age and preserves the provider's source timestamp when supplied.

## Daily candlestick chart — NSE Bhavcopy MCP

The dashboard's native candlestick/volume chart uses the official NSE Bhavcopy MCP endpoint:

`https://mcp.nseindia.in/bhavcopy/cm/mcp`

The authenticated endpoint is:

`GET /api/nse/daily-history?symbol=SYMBOL`

The server accepts only a currently verified Radar candidate. It first calls NSE's `get_corporate_actions` tool for the latest three-month window, then calls `get_stock_history` with the required `symbol`, `months=3`, and `endDate=today` arguments. It validates the daily date and OHLCV fields, sorts the rows and removes duplicate dates. The browser draws those returned rows directly.

NSE also returns the next pagination date for older history chunks. The current dashboard requests the latest three-month chunk only; longer history can be added with sequential, schema-verified requests.

The dashboard cross-checks corporate-action ex-dates against single-session price moves exceeding 20%. Matching events (for example splits or bonus issues) are called out in the chart note with NSE's adjustment factor. Unmatched large moves are flagged for review. If the corporate-action lookup fails or is incomplete, the chart remains visible but displays a warning; Athena does not silently treat a failed lookup as an empty event list. Raw prices are not automatically adjusted.

NSE documents the Bhavcopy service as:

- Daily end-of-day OHLCV.
- Updated after each trading day.
- Up to three months of history per request.
- Five years of historical coverage on the service.

The current dashboard requests one history window per symbol; longer history pagination can be added separately. Daily Bhavcopy prices are raw exchange-published values and must not be treated as split/bonus adjusted. Review NSE corporate actions before long-horizon return comparisons.

This is a **daily (1D) chart**, not an intraday 5-minute chart. The chart updates when NSE publishes the new Bhavcopy after market close. It does not redraw from quote snapshots or fabricate intraday candles.

## Interactive candlestick analysis window

The daily Bhavcopy chart is rendered natively in Athena and supports:

- **Zoom:** toolbar controls and mouse-wheel/trackpad scrolling. Wheel zoom preserves the data coordinate under the pointer; zooming no longer snaps the view by whole-candle increments.
- **Pan:** drag the chart horizontally with fractional candle offsets for smooth movement. The explicit Pan toggle switches drag navigation on or off, and the viewport preserves a small future margin without allowing the full history to disappear.
- **Price scale:** price labels appear on the right, with a current-close guide and a crosshair price readout.
- **Quick ranges:** 1W, 1M, 3M, 6M and All select windows of daily sessions; these are history ranges, not intraday timeframes.
- **Crosshair and OHLCV readout:** hover or tap a candle to inspect its session date, open, high, low, close, daily close-to-close change and volume.
- **Keyboard navigation:** focus the chart and use left/right arrows to move between candles, `+` / `-` to zoom, and `Home` to reset to the latest view.
- **Pattern annotations:** heuristic Doji, bullish/bearish Engulfing, Hammer, Shooting Star, Harami, Morning-/Evening-Star structures and Three White Soldiers/Black Crows are annotated when their OHLC geometry matches. The pattern list is clickable and recent occurrences can be selected to jump to the corresponding candle.
- **Fullscreen:** expands the complete panel into a full-viewport workspace, enlarging the plot and OHLCV strip while keeping ranges, patterns and source notes accessible. Browsers that do not support element fullscreen use an in-page fullscreen fallback.
- **Pop out:** opens a separate interactive browser window with the currently loaded NSE daily OHLCV history. The pop-out retains zoom, pan, crosshair, pattern annotations and fullscreen controls.

The live CM Market quote appears as a separate, timestamped delayed quote snapshot in the chart header. It is not appended to daily candles and is not used to fabricate intraday OHLCV bars.

Pattern matches are descriptive technical heuristics, not predictive probabilities or independent buy/sell recommendations. A candle's shape must be assessed alongside trend, volume, liquidity, corporate actions, market regime and subsequent confirmation. No pattern is used to manufacture a price or expected return.

The chart always uses verified NSE Bhavcopy daily OHLCV rows. Its interval stays **1D**; interactions do not change the source granularity or convert quote snapshots into intraday candles. Corporate-action warnings and raw-price limitations remain visible below the chart.

## What NSE provides for intraday candles

NSE's own real-time data page lists a separate **1-minute and 5-minute Snapshot Data** product. The snapshots are generated in binary files at regular intervals and delivered over SFTP. NSE lists this under its paid real-time data products; it is not part of the free CM Market or Bhavcopy MCP endpoints.

Athena therefore does not claim a free official NSE 5-minute OHLCV feed. Until an authorised NSE intraday snapshot subscription is in place, the product shows daily candles plus delayed live quote snapshots.

No third-party broker provider is substituted.

## Data-use boundaries

NSE's MCP terms describe the data as informational/educational and do not grant permission to commercially exploit, train or fine-tune AI models, algorithms or third-party applications with the data. Athena keeps MCP quote and Bhavcopy values in the display path only; they must not be fed into model training or redistributed as a market-data product.

This is not a trading or execution platform. No quote snapshot or daily candle independently authorises a trade. The Radar score is an end-of-day discovery heuristic, not a calibrated probability or expected return.

## Hosting and refresh behaviour

- Live quote snapshots: browser polling every 60 seconds when the monitor is active and visible.
- Daily chart: fetched on symbol selection and manual **Refresh history**; server-side history cache is six hours.
- Render Free service: may sleep after 15 minutes without inbound activity and may take time to wake.
- Render filesystem: ephemeral. Quote/history caches are in-memory only.

## Official references

- [NSE Market Data MCP](https://www.nseindia.in/nse-mcp) — public CM Market and Bhavcopy MCP services, coverage and use disclaimer.
- [NSE Paid Real-time Data](https://www.nseindia.in/static/market-data/real-time-data-subscription) — official 1-minute/5-minute snapshot data product and SFTP delivery.
- [NSE Data Sharing & Usage Policy](https://www.nseindia.in/static/market-data/nse-data-policy) — terms governing use, display and redistribution.
