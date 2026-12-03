# Athena Intraday Data and Entry Confirmation — Phase 1

## Purpose

This phase adds a provider-backed 5-minute candle ingestion path and a deterministic price-action confirmation engine. It is deliberately downstream of Radar and upstream of the existing independent Trade Filter.

It does not change Radar rankings, claim calibrated probabilities, approve orders, or bypass Trade Filter.

## Data provider and licensing boundary

The existing NSE CM Market MCP returns delayed/cached quote and market-mover snapshots, not a documented 5-minute OHLCV candle series. It is not used as a candle fallback. NSE's MCP terms also do not grant permission to train or fine-tune models with MCP data.

The optional Phase 1 adapter uses Upstox API V3's current-day intraday candle endpoint with a 5-minute interval:

- GET /v3/historical-candle/intraday/{instrument_key}/minutes/5
- Instrument key is derived from the verified NSE ISIN: NSE_EQ|{ISIN}.
- The token is read only from the server-side UPSTOX_ACCESS_TOKEN environment variable.
- Data is held in request memory only; no candle is persisted by this endpoint.

Upstox requires an Upstox account. Its Analytics Token is documented as free, read-only and valid for one year; market-data APIs do not require a registered static IP. The token cannot place, modify or cancel orders. Upstox's API usage policy permits private users to fetch and use their own market data for private analysis, subject to its rules and rate limits.

Configuration:

- ATHENA_INTRADAY_PROVIDER=upstox_v3
- ATHENA_QUOTE_PROVIDER=upstox_v3 (for request-time quotes from the same provider)
- UPSTOX_ACCESS_TOKEN=<server-side Analytics Token>

When either is absent, GET /api/intraday/entry?symbol=HUBTOWN returns a disconnected/fail-closed status. It never substitutes a quote snapshot for candles. No credential belongs in browser code, Git, dashboard JSON or logs.

## Candle quality gates

- Only verified Radar candidates in Small Cap/Mid Cap main-board EQ are accepted.
- The server derives the provider instrument key from the candidate's ISIN in the current verified Radar data.
- Only 5-minute candles for the current India-local date and NSE cash session (09:15–15:30 IST) are accepted.
- OHLCV fields, price inequalities, positive prices, non-negative volume, timestamps, duplicate timestamps and 5-minute alignment are validated.
- In-progress candles are discarded; no partial candle is treated as complete.
- Missing candles are never forward-filled.
- The complete current-session 5-minute sequence from the 09:15 opening bar through the latest completed bar must be contiguous; a missing bar invalidates the session VWAP proxy and blocks confirmation. The most recent completed bar must be no more than 10 minutes old for confirmation.

## Price-action confirmation rules

The initial deterministic long-setup filter requires all five conditions:

1. Two consecutive completed 5-minute closes above the first 15-minute opening-range high.
2. EMA(9) above EMA(20), with last close above EMA(9).
3. Last close above the session VWAP proxy.
4. Latest-bar volume at least 1.30 times the prior 20-bar median volume.
5. Last close no more than 2.0% above the VWAP proxy, to avoid chasing extended moves.

The VWAP calculation is explicitly an OHLCV typical-price proxy: ((H+L+C)/3 × volume). It is not trade-by-trade exchange VWAP. Thresholds are initial engineering heuristics, not validated profitability thresholds. They must be calibrated using point-in-time, authorised 5-minute history before any claim of predictive value.

Possible states include confirmed_price_action_setup, breakout_watch, no_trade, and explicit data failure statuses. The response always sets paperTradeApproval=false. A price-action setup is not a trade instruction.

## Separation from execution safety

A confirmed intraday setup does not automatically pass:
- Spread and order-book depth
- Reference-order market impact
- Official price-band headroom
- Circuit / surveillance state
- Corporate-action and event checks
- Volatility-aware stop feasibility
- Risk-based position sizing
- Official trading-day/calendar validation

The existing Trade Filter remains independent and fail-closed. No entry may be called executable unless all applicable checks from both systems pass.

## Execution case: 3 December 2026

See data/execution_cases/unscored/2026-12-03-manual-positions.json.

It records the user screenshot at 14:42 IST with Hubtown (10 shares, ₹246.00 average entry, ₹243.61 mark, -₹23.90 unrealised) and Sukhjit (9 shares, ₹190.40 average entry, ₹188.29 mark, -₹18.99 unrealised). Combined displayed unrealised P&L was -₹42.89.

This was not an Athena-approved trade. The frozen forecast batch ATHENA-20261203-080001 recorded zero qualifying executable paper candidates; these names were research-focus only. The case is explicitly excluded from official forecast precision/recall, strategy backtests and model training. Realised P&L is unknown because broker fills, exits and costs were not supplied.

## Recommendation confidence and release gates

Athena must not equate a high Radar score, engine consensus, or an intraday setup with high confidence. Any future actionable recommendation must pass all of these independent gates:

1. **Data integrity:** current point-in-time AMFI Small/Mid-cap EQ identity; authorised, fresh and complete candle data; no synthetic or forward-filled bars.
2. **Predictive evidence:** a fitted model trained only on permitted data, with at least 60 chronological out-of-sample sessions after warm-up, purging and embargo; comparison against the strongest simple baseline and a locked holdout.
3. **Calibration:** no displayed Top-10 / Top-20 or return probability until a separate calibration and drift review passes. Confidence labels must come from observed out-of-sample frequencies, not arbitrary score thresholds.
4. **Entry quality:** the five-part intraday price-action confirmation plus a separately validated threshold set; no chase entries beyond tested extension limits.
5. **Economic viability:** expected return remains positive after brokerage, statutory charges, spread, slippage, market impact and gap assumptions; the strategy's risk and drawdown profile is reported.
6. **Execution and risk:** the existing independent Trade Filter passes all fresh licensed spread/depth, order-size impact, price-band, circuit/surveillance, corporate-action and stop-feasibility controls. Position size must be derived from a defined risk budget.
7. **Monitoring:** every forecast is frozen before the outcome; all discoveries, rejections, missed winners, fills, costs and exits are retained for unbiased evaluation.

If any gate is unavailable, status is research-only / no trade. Athena will not promise 100% accuracy or guarantee profits. The objective is measurable improvement in out-of-sample precision, net expectancy and capture of the target gainer cohort.

## Provider references

- [Upstox V3 Intraday Candle Data](https://upstox.com/developer/api-documentation/v3/get-intra-day-candle-data/) — endpoint, interval and response schema.
- [Upstox API Usage Policy](https://upstox.com/developer/api-documentation/api-usage-policy/) — private-use and market-data handling conditions.
- [NSE MCP](https://www.nseindia.com/nse-mcp) — existing quote snapshot access is not treated as a licensed candle feed or ML dataset.

## Validation

Run npm test to validate the provider response parser, OHLCV integrity, timestamp/session gates, completed-bar filtering, missing-candle handling, five-part confirmation rules, no-provider behaviour and server-side credential handling.

## Future release gates

Before recommending any stock as a high-confidence actionable candidate, Athena needs:
- A user-authorised provider connection with documented data rights.
- Multi-session 5-minute history with point-in-time candidate membership and corporate-action handling.
- Walk-forward validation by session and regime, with realistic fees, spread, slippage and gaps.
- A separately tested calibration layer for probabilities.
- Combined performance measurement for discovery + entry confirmation + execution filter, including candidates it rejects and misses.

A high rule score is not a guarantee of profit. The objective is to improve measured net expectancy and capture of extreme gainers, not to promise 100% accuracy.
