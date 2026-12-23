# Athena tablet ML port contract

## Runtime architecture
- Android/SQLite is the private primary runtime. The model must train, validate, score and retain audit artifacts on-device without Neon, Render, Replit or paid inference services.
- Upstox Historical Candle V3 is the Android ML training source. Upstox's current API Usage Policy explicitly allows private local retention, backtesting and ML research for the account holder, subject to its rate limits and private-use restrictions: https://upstox.com/developer/api-documentation/api-usage-policy/
- The authenticated NSE Bhavcopy MCP connection is enabled separately on the tablet for informational market context and display. NSE's official MCP disclaimer says access does not grant permission to train or fine-tune AI systems, models or algorithms using that MCP data: https://www.nse.in/nse-mcp. The Android ML engine rejects any row not explicitly tagged `UPSTOX_HISTORICAL_CANDLE_V3`.
- No NSE website scraping, browser automation, cookie replay, endpoint circumvention or quota/lockout evasion is part of this design. A private device does not itself grant additional data-use rights. Use the MCP only within the permissions attached to that provider connection.

## Research universe and output
- NSE cash-equity EQ series only.
- Small-cap and mid-cap only. Large caps and unresolved mappings are excluded.
- Point-in-time AMFI membership must be reconstructed for every historical session. Current membership cannot be backfilled into history.
- Return five candidates, ranked by equal-weight average of the four model percentile ranks.
- Output is a research ranking, not a probability, expected return, price target, entry instruction or broker order. No live orders.

## Target and feature contract
- Target: next exchange session open-to-close return, using the next session's open and close on the same corporate-action-adjusted share basis.
- Required 19 features: RET1, RET3, RET5, RET10, RET20, RET60, REL_VOL20, REL_TURN20, BREAK20, CLOSE_LOCATION, RSI14, MACD_HIST, ATR_PCT, BB_ZSCORE, STOCH_K, OBV_TREND20, BROAD_MARKET_RET5, CAP_BUCKET_RET5, MARKET_VOL20.
- Features must be calculated only from information available at the forecast cutoff. No future-session values or cross-session raw-price discontinuity leakage.
- At least 75% of the 19 features must be present per row; remaining missing values may be imputed using training-fold-only statistics. Rows below the gate are excluded.

## Models
- Ridge regression (median imputation, scaling, alpha 10).
- Extra Trees regressor (100 trees, minimum leaf 5, max features 0.8).
- Random Forest regressor (100 trees, minimum leaf 5, max features 0.8).
- Histogram Gradient Boosting regressor (80 iterations, learning rate 0.05, max leaf nodes 15, L2 regularization 2).
- Each model is ranked cross-sectionally within each session. Average the model percentile ranks equally. A missing model score must not be replaced with a fabricated score.

## Validation and promotion
- Chronological walk-forward only; minimum 120 training sessions, five-session embargo, minimum 20 test sessions per fold, rolling training window capped at 500 sessions and no more than six folds.
- Keep a simple intraday momentum baseline and compare the ensemble against it.
- Promotion requires at least 60 chronological out-of-sample sessions, a locked chronological holdout, and positive results after realistic Indian brokerage, taxes, spread, slippage and market-impact assumptions across multiple regimes.
- Track top-five hit/overlap, top-1% and top-5% precision/recall, NDCG@5, Spearman rank IC, gross and net returns, positive-hit rate, turnover and drawdown.
- No confidence/probability output unless separately calibrated and drift-tested.
- Failed gates must produce explicit blockers and no promoted prediction.

## Tablet implementation status (current branch)
Implemented in native Kotlin:
- `AthenaMlRequirements.kt`: shared feature/model constants and fail-closed promotion policy.
- `AthenaOnDeviceMl.kt`: shared-session feature builder, 19-feature schema, next-session open-to-close labels, explicit per-row rights/PIT/corporate-action/identity admission, Ridge, Extra Trees, Random Forest and histogram-gradient-boosting model-family trainers, equal-weight per-session percentile ensemble, chronological embargoed walk-forward folds, top-five scoring and newest-unlabelled-session candidate ranking.
- Tree split search uses sorted prefix statistics and bounded depth/leaf counts to avoid repeated full-sample rescans on the tablet.
- `AthenaOnDeviceMlTest.kt`: synthetic regression tests for shared-session alignment, next-session open-to-close target, feature scales/context features, four-model walk-forward training and latest-session ranking.
- Android CI runs `testDebugUnitTest` before `assembleDebug`.

Not yet connected or certified:
- The local SQLite store and local screen do not yet load a real historical panel into `AthenaOnDeviceMl` or invoke this runner from the app UI. The engine is compiled/tested code, not a live data-backed tablet prediction screen yet.
- Current cap CSV import is not a historical point-in-time AMFI archive. Historical membership and the symbol/ISIN crosswalk must be imported and audited before model input can qualify.
- The tablet candle store currently retains raw Upstox history; there is not yet a complete corporate-action-adjustment pipeline producing the adjusted OHLCV rows that the model requires.
- Rights evidence must be supplied for the exact source and permitted purpose. On-device storage alone is not permission.
- A separate locked chronological holdout evaluator, realistic Indian transaction-cost/net-return evaluator and persistent model audit report are not yet implemented. The runner always reports promotion blockers for these gates.
- No real corpus training, live data-backed candidate output, physical tablet validation or model promotion has been performed.

The native trainers are therefore present, but Athena must not describe the Android ML system as production-ready or promotion-ready until the integration and evidence gates above pass.
