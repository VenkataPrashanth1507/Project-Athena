# Indian Equity Prediction Model — Phase 1

The first model layer is a research-only, cross-sectional ensemble for verified NSE Small/Mid-cap main-board EQ securities.

## Architecture
- Ridge regression, Extra Trees, Random Forest and Histogram Gradient Boosting challengers.
- Equal-weight percentile-rank ensemble; raw model scales cannot dominate.
- Benchmarks: previous-session momentum, five-session momentum, relative volume and 20-session breakout.
- Expanding chronological walk-forward validation with a configurable embargo (default five sessions).
- Target: next-session corporate-action-adjusted close-to-close return.

## Required input
One row per date/security. Requires valid ISIN, audited point-in-time AMFI eligibility, EQ series, Equity asset class, verified corporate-action-adjusted label, and the feature columns in the Python module. Features include multi-horizon returns, volume/turnover surprise, breakout, close location, RSI, MACD, ATR, Bollinger, stochastic, OBV, delivery and market-regime context.

## Important limitations
This module is the model/validation layer, not the data pipeline. It does not fetch historical data or calculate every indicator. Upstream features must be calculated only from data available at the forecast timestamp. The current repository's unadjusted-close history cannot pass the adjusted-label gate. Current AMFI constituents must never be applied retrospectively. CM Market live quotes must not be used for AI training unless the provider explicitly grants those rights.

No probabilities, expected returns or buy/sell signals are released. A successful unit-test run is not evidence of profitability. Promotion requires at least 60 out-of-sample sessions, audited point-in-time membership, adjusted labels, baseline superiority after realistic Indian transaction costs and a locked chronological holdout. Probability display requires separate calibration.

Validation note: the CI workflow compiles this module and runs deterministic synthetic-panel tests before merge.
