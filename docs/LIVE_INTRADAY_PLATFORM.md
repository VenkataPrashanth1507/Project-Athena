# Athena Live Intraday Platform

## What the platform does

The Live Predictions workspace adds a live intraday technical scan and a five-minute candlestick view to the authenticated dashboard.

1. Candidate selection starts from the latest dashboard Radar and retains only NSE main-board EQ common equities classified AMFI Small Cap or Mid Cap.
2. Both the symbol-to-market-cap map and ISIN-to-market-cap map must agree with the Radar row. Large Cap, SME, non-EQ, unclassified, invalid-ISIN and ambiguous rows are excluded.
3. The server requests current-session five-minute OHLCV candles from Upstox API V3. It uses the existing strict candle validator and five-part entry confirmation engine.
4. The scan considers at most 15 of the highest-ranked verified Radar candidates per request (default 10). Provider requests run with bounded concurrency and reuse the existing short-lived per-symbol cache.
5. The chart displays completed OHLCV bars only. Incomplete, stale, malformed, duplicate, wrong-session or missing bars fail closed.
6. The browser stores newly observed completed-bar signals in a local JSON ledger, deduplicated by symbol and bar timestamp. The user can export this ledger.

## Configuration

Set these variables in the persistent dashboard host's server-side environment:

- `ATHENA_INTRADAY_PROVIDER=upstox_v3`
- `UPSTOX_ACCESS_TOKEN=<authorised Upstox access token>`
- `ATHENA_DASHBOARD_PASSWORD=<existing dashboard password>`

Never place the Upstox token in browser JavaScript, a URL, a committed file or chat. Restart/redeploy the server after changing environment variables. The access token must remain valid according to the provider's current authorisation rules.

## Endpoints

- `GET /api/live/predictions?limit=10` — ranked live intraday signal scan; limit is clamped to 1–15.
- `GET /api/intraday/entry?symbol=SYMBOL` — detailed checks, indicators and validated five-minute candle array for the selected Radar candidate.
- `GET /api/live/snapshot` — existing NSE market-mover snapshot.
- `GET /api/cm-market/snapshot` — existing cash-market index and breadth snapshot.

All endpoints except `/health` remain behind the existing dashboard Basic Authentication check.

## Signal semantics

- `BULLISH_SETUP`: all five initial price-action checks passed.
- `BREAKOUT_WATCH`: opening-range breakout condition is present, but one or more other checks did not pass.
- `NO_CONFIRMED_SETUP`: no complete bullish setup is confirmed.
- `OUTSIDE_SESSION`: outside the NSE cash session.
- `DATA_UNAVAILABLE`: authorised data is missing, invalid or stale.

Five checks: two completed closes above the first 15-minute range high; EMA(9) above EMA(20) and close above EMA(9); close above the OHLCV VWAP proxy; latest completed-bar volume at least 1.30 times the prior 20-bar median; and no more than 2.0% extension above that proxy.

The Radar score is an existing historical discovery heuristic. The five checks are unvalidated engineering heuristics. Neither is a probability, expected return, nor a guarantee of future direction. The engine always sets `paperTradeApproval=false`.

## Freshness and limitations

The current implementation polls the intraday-candle REST endpoint and refreshes the workspace approximately every 60 seconds. It only uses completed five-minute bars. This is not tick-by-tick streaming. Upstox documents a separate Market Data Feed V3 WebSocket for real-time updates and states that the candle API is not the preferred mechanism for tracking live prices; a WebSocket tick aggregation layer remains a separate follow-on build.

The scan is limited to the highest-ranked verified Radar candidates, not the full eligible universe. A missing provider token results in an explicit unavailable state, not fabricated candles or inferred values.

The browser ledger is local to that browser/profile. It is not an official central immutable Athena forecast archive. Do not use it as the official Top-10/Top-20 next-session forecast record.

A confirmed setup is not an instruction to trade. Spread, order-book depth, price bands, market impact, slippage, position sizing, risk limits and a separate Trade Filter are still required. No order is submitted by this platform.

## Test coverage

`server/live_predictions.test.js` verifies universe gating, ranking behaviour, distinct signal states and the no-approval invariant. The repository's `npm test` script discovers it alongside the existing server tests.
