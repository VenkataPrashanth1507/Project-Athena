# Athena tablet ML port contract

## Runtime architecture
- Android/SQLite is the private primary runtime. The model must train, validate, score and retain audit artifacts on-device without Neon, Render, Replit or paid inference services.
- Upstox remains the historical candle and company-data provider for the existing historical corpus.
- The authenticated NSE Bhavcopy MCP connection is enabled as a separate, first-party market-context feed on the tablet. Its returned data is tagged with source, timestamp and purpose. It must not be silently mixed with Upstox history or relabelled as a historical training set.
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

## Tablet implementation status
The first native Kotlin contract is in `AthenaMlRequirements.kt`. It fixes the model list, feature schema, 75% row coverage gate, equal-weight percentile ensemble policy and fail-closed promotion evidence. This is not yet the fitted four-model training implementation; the native feature builder, model trainers, fold runner, holdout evaluator, cost model and on-device report persistence remain to be ported and tested before Athena can claim ML parity.
