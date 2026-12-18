# Athena Upstox intraday research ranker

The active research model is Upstox-only. Older NSE-specific training code remains as an archival comparison and is not called by the live system.

## Data and target

- Price source: Upstox Historical Candle V3.
- Universe identity: Upstox instrument master by ISIN.
- Point-in-time cap classification: AMFI Small/Mid snapshots.
- Target: next-session open-to-close return, measured within that next session.
- Features: same-session open/close return, rolling intraday returns and volatility, high-low range percentage, close location, turnover ratio, turnover momentum and turnover volatility.

No raw price return across two different sessions is supplied to the model. Same-session ratios and ranges are invariant to share-unit scaling within a session, reducing contamination from historical split-related raw-price discontinuities.

## Ensemble

The ranker blends four models: Ridge regression, Extra Trees, Random Forest and Histogram Gradient Boosting. Each model's cross-sectional prediction is converted to a percentile rank and the percentiles are averaged equally. Five candidates are selected from the current valid Small/Mid cohort.

## Validation

Validation uses chronological walk-forward folds with an embargo, a bounded rolling training window and a simple intraday momentum baseline. Reported returns are gross and exclude brokerage, taxes, spread, slippage and market impact. Historical outcomes do not guarantee future results.

## Output contract

The system emits candidate rank, symbol, AMFI bucket and an ensemble percentile score only. It does not emit probability, confidence, expected return, target price or trade-entry instruction. Paper-trade admissions remain zero. The research list is private to the authenticated account holder.
