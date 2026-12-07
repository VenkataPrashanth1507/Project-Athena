# Indian Equity Prediction Model — Phase 1

The model module is a research-only cross-sectional ensemble challenger for verified NSE Small/Mid-cap main-board EQ securities. It is not yet connected to a real, audited training panel.

## Architecture

- Ridge regression, Extra Trees, Random Forest and Histogram Gradient Boosting.
- Equal-weight percentile-rank ensemble to prevent raw score scales from dominating.
- Baselines: previous-session momentum, five-session momentum, relative-volume surprise and 20-session breakout.
- Expanding chronological walk-forward validation with a configurable embargo (default five sessions).
- Target: next-session open-to-close return (FWD1_OPEN_TO_CLOSE), aligned to entry at the market open. FWD1_ADJ remains a close-to-close diagnostic only.

## Required input

One row per date/security. Requires valid ISIN, audited point-in-time AMFI eligibility, EQ series, Equity asset class, verified corporate-action-adjusted label, and the feature columns in the Python module. Features include multi-horizon returns, volume/turnover surprise, breakout, close location, RSI, MACD, ATR, Bollinger, stochastic, OBV, delivery and market-regime context.

Eligibility flags are parsed strictly. Boolean True, 1, true, yes and y are accepted; explicit false values and unknown strings are rejected. This prevents string False from being treated as a truthy Python object.

## Evaluation metrics

- top_k_overlap_rate: overlap between predicted Top-K and realised Top-K, divided by K. It is not an event hit-rate; use the positive / >3% / >5% hit rates for those outcomes.
- ndcg_at_k: discounted cumulative gain using positive realised forward return as relevance gain.
- rank_ic_spearman: Spearman correlation between predicted score and realised forward return.
- mean_forward_return_pct_gross: mean selected return before costs.
- Positive-return, >3% and >5% selected hit rates.

The field beats_best_baseline_gross only compares mean selected gross returns against the best simple baseline. It is not a net-of-cost release test and is not sufficient to claim profitability.

## Important limitations

This module consumes a separately prepared panel; it does not fetch history or calculate all indicators. The existing repository history uses unadjusted close and cannot pass the corporate-action-adjusted label gate. AMFI snapshots exist for half-year periods, but monthly new listings and historical symbol/ISIN changes are not fully reconciled. Do not apply today's AMFI membership retrospectively.

CM Market live quotes must not be used for AI training unless the provider explicitly grants those rights. No probabilities, expected returns or buy/sell signals are released.

Promotion requires at least 60 out-of-sample sessions, audited point-in-time membership, adjusted labels, baseline superiority on locked chronological holdout, realistic Indian costs and paper execution assumptions. Probability display requires a separate calibration pass.

A successful unit-test run is not evidence of predictive accuracy or profitability.