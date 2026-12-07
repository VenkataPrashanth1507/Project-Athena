# Athena Market Data Platform

> **Current provider architecture — 6 December 2026:** Athena's private Live Monitor uses Upstox Full Market Quote API v2. The candlestick workspace keeps NSE Bhavcopy daily history for the NSE monitor's 1D view and uses Upstox Intraday Candle Data V3 for minute-based views. The dedicated Watchlist uses Upstox daily and intraday candle endpoints. The Analytics Token remains server-side as `UPSTOX_ANALYTICS_TOKEN`. See [UPSTOX_PRIVATE_DATA.md](UPSTOX_PRIVATE_DATA.md) for setup, private-use restrictions and data-quality gates.

## Operating principle

Athena separates end-of-day discovery/ranking from current market observations. Upstox is the authorised private market-data source for live quotes and intraday OHLCV. NSE Bhavcopy remains a separate daily-history source for the NSE monitor's 1D chart. Quote snapshots are never converted into synthetic candles, and intraday candles do not change the daily prediction ranking or training gate.


## Live quote snapshots — NSE CM Market MCP

The authenticated endpoint `GET /api/live/free-research?limit=10`:

1. Reads the committed `data/suggestions/current.json` Daily Equity Setups feed and uses its `researchCandidates` list for the published `targetSession`.
2. Does **not** substitute the historical `dashboard_data.radar` universe when the forecast is missing, malformed, empty or expired.
3. Retains only verified NSE main-board EQ Small-/Mid-cap securities where the forecast symbol/ISIN pair agrees with both the AMFI symbol map and AMFI ISIN map.
4. Requests per-symbol quote snapshots from the official NSE CM Market MCP for those exact forecast discoveries.
5. Counts a quote only when the returned symbol/series matches the verified forecast candidate and LTP is finite and positive.
6. Preserves forecast date, target session, discovery data-as-of date, batch ID, publication time and quote source/receipt timestamps separately. Missing fields remain null.

The NSE Monitor table is a **forecast research-discovery list**, not a list of paper-trade approvals. It displays the uncalibrated cross-engine consensus score and candidate tier; those values are not probabilities or expected returns. The paper-trade admission count and model/trade-filter status remain separate. If the current forecast has no research discoveries or has expired, the table remains empty and explains why; it never falls back to an older Radar list.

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

The chart's default mode is **Auto · Session**. Before/after the regular NSE cash session it displays the latest completed NSE Bhavcopy daily candle. During the regular session it automatically switches to Upstox 1-minute OHLCV and refreshes every 60 seconds while the monitor is visible. Selecting 1D or another minute interval manually overrides Auto until Auto is selected again. It never redraws candles from quote snapshots or fabricates intraday OHLCV. The browser session guard includes the official 2026 NSE cash-equity holidays; update that list when the next annual NSE holiday circular is published.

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

## Upstox intraday candles

The NSE Market Monitor timeframe selector uses the protected `GET /api/upstox/candles?symbol=SYMBOL&series=EQ&timeframe=1m` route for intraday views. The server resolves the symbol against Upstox's current NSE instrument master and sends the read-only Analytics Token only in the server-side Authorization header. The token is never returned to browser JavaScript.

The backend calls Upstox Intraday Candle Data V3:

`GET https://api.upstox.com/v3/historical-candle/intraday/{instrument_key}/minutes/{interval}`

Supported intervals in Athena are 1, 2, 3, 5, 10, 15 and 30 minutes. Upstox returns current-session OHLCV bars. The response is validated for timestamps, positive OHLC prices, non-negative volume and OHLC consistency, then sorted chronologically and deduplicated. The latest candle is marked potentially in progress rather than treated as a completed bar.

While the NSE Market Monitor is visible during the cash-market session, the selected intraday chart refreshes once per minute. The Watchlist chart follows the same one-minute refresh cadence when an intraday timeframe is selected and the Watchlist is open. This is a one-minute candle refresh, not a tick-by-tick WebSocket stream or guaranteed exchange execution feed. The API documentation explicitly recommends the Market Data Feed for tracking live prices rather than polling the candle endpoint.

The chart does not synthesize OHLCV from LTP snapshots. If Upstox authentication, instrument resolution, API availability or candle validation fails, Athena displays the error and leaves the chart unavailable; it does not fall back to NSE delayed quotes or stale candles. The selected chart timeframe is independent of Athena's daily ranking and does not refit or rerun prediction models.

The dedicated Watchlist tab supports:
- Bookmark controls on Athena's stock tables and recommendation cards.
- Manual search against the Upstox NSE instrument master.
- Up to 100 saved symbol/series pairs in browser-local storage.
- A stock list on the left and the selected stock's interactive OHLCV chart on the right.
- Daily and intraday Upstox candles with the same zoom, pan, crosshair, pattern display and fullscreen chart component used elsewhere in Athena.

Watchlist entries are browser-local; they do not modify prediction rankings, candidate eligibility, the model training corpus or paper-trade records. Upstox market data is for the account holder's private use only and must not be displayed or redistributed to other users.

## Private Watchlist performance and end-of-day review

The Watchlist includes a separate performance table backed by the authenticated `POST /api/upstox/watchlist-performance` route. The request accepts the saved NSE instrument list from the authenticated browser session; the server resolves each symbol/series against the Upstox NSE instrument master and uses the server-only Analytics Token. Watchlist stocks are not required to belong to Athena's AMFI Small/Mid-cap Radar universe, but their exchange symbol, series and ISIN-backed instrument key must resolve uniquely.

For each saved instrument, Athena combines the Upstox Full Market Quote API v2 snapshot with Upstox daily Candle Data V3 history. It reports:

- Daily percentage change from previous close and session percentage change from today's open when the quote and last-trade timestamps pass the freshness check.
- Current session volume and its multiple versus the prior 20-session average. During the session this is a partial-to-date volume compared with full-session historical averages, so it is explicitly provisional until market close.
- When a live quote or last-trade timestamp is stale/missing, the table falls back only to the latest completed daily candle and labels that reference basis. It never reuses an old live price as current.
- Daily support and resistance from recent local swing points, with prior 20-session low/high fallbacks when no nearer swing is available. The table shows the percentage distance from the selected reference price; a negative resistance distance means the reference level is already below the current price.
- Explainable technical context: EMA20/EMA50 trend, RSI(14), MACD, ATR, volume ratio, 20-session breakout/breakdown, opening gap and daily candle patterns. Evidence points are not probabilities.

The **Analyse** drilldown exposes the technical evidence, indicator values, support/resistance calculation method, pattern rationale, and available company headlines. Technical/volume evidence describes co-movement and context; it does not establish why a stock moved or prove causation.

### End-of-day retrospective

After 15:45 India time (or when the user next opens the Watchlist), the browser refreshes daily candles and requests timestamp-matched company headlines for the top five positive performers from the saved list. The retrospective ranks positive movers and largest declines and lists the observed technical contributors plus headline links and publication times. The report uses the latest completed provider session, not the current date by assumption. Headline publication times are filtered to that India-local session date and no later than 15:45 IST, so post-close articles are not presented as explanations for an earlier intraday move. If no relevant headline matches the session window, it says so instead of inventing a catalyst.

This retrospective runs while the authenticated Watchlist page is open, or on the next visit after close; it is not a server-side scheduled job and does not run in the background while every browser is closed. A manual **Refresh performance** action is available. News search results are leads to review, not official filings by default and not proof of the cause of a price move.

## Data-use boundaries

NSE's MCP terms describe the data as informational/educational and do not grant permission to commercially exploit, train or fine-tune AI models, algorithms or third-party applications with the data. Athena keeps MCP quote and Bhavcopy values in the display path only; they must not be fed into model training or redistributed as a market-data product.

This is not a trading or execution platform. No quote snapshot or daily candle independently authorises a trade. The Radar score is an end-of-day discovery heuristic, not a calibrated probability or expected return.

## NSE Monitor candidate source

The NSE Monitor reads the native Athena focus pointer (`data/focus/current.json`) and requires its `asOf` to equal the current shadow snapshot date in `data/shadow/current.json`. It also requires the schema-v2 focus contract and a valid upcoming target session. A stale, missing, old-schema or mismatched input produces an explicit unavailable state; the endpoint does not fall back to the historical dashboard Radar or the separate assistant suggestion list.

The table distinguishes raw RRF rank score from heuristic risk-adjusted research priority, displays ranker agreement rather than predictive confidence, and shows feature completeness, overextension flags and entry status. Daily entry status is not an intraday entry signal. `entryConfirmed` and `paperTradeEligible` remain false in this research-only lane; the fitted ML model and Trade Filter retain their independent release/admission gates.

## Hosting and refresh behaviour

- Radar quote table: browser polling every 10 seconds while the monitor is active and visible; the endpoint uses a 45-second in-memory response cache. NSE's upstream CM Market feed is delayed/cached and may not publish a new source timestamp on every poll.
- Auto chart: latest completed NSE Bhavcopy daily candle outside regular cash hours; Upstox 1-minute candles during the regular cash session.
- Upstox intraday chart: refreshes every 60 seconds while the monitor is active and visible. The browser forces a fresh request, bypassing the server's 45-second candle cache; the newest interval may still be forming.
- Manual 1D chart: daily end-of-day data, fetched on symbol selection or manual chart refresh, with a six-hour server cache unless the user forces a refresh.
- Render Free service: may sleep after 15 minutes without inbound activity and may take time to wake.
- Render filesystem: ephemeral. Quote/history caches are in-memory only.

## Official references

- [NSE Market Data MCP](https://www.nseindia.in/nse-mcp) — public CM Market and Bhavcopy MCP services, coverage and use disclaimer.
- [NSE Paid Real-time Data](https://www.nseindia.in/static/market-data/real-time-data-subscription) — official 1-minute/5-minute snapshot data product and SFTP delivery.
- [NSE Data Sharing & Usage Policy](https://www.nseindia.in/static/market-data/nse-data-policy) — terms governing use, display and redistribution.
