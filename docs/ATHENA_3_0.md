# Athena 3.0 — prediction-first rebuild

## Operating state

**Forecasts are suspended.** The Daily Equity Setups automation is paused. Athena 2.0 data, raw NSE files, normalized Parquet partitions, manifest, dashboard and immutable forecast archives are preserved. Athena 2.0 remains the benchmark; 3.0 is developed alongside it.

## Design contract

1. Discovery and prediction are separate. The six existing 2.0 agents remain a high-recall discovery benchmark; their score is never interpreted as expected return or probability.
2. The prediction target is next-exchange-session percentage return rank within the date-specific AMFI Small Cap/Mid Cap main-board EQ universe. Large Cap, BZ, SME, partly-paid, ambiguous, unclassified and non-equity securities do not enter the model universe.
3. Targets are generated cross-sectionally per forecast date: Top-10, Top-20, Top-1%, positive close, >3% and >5%. Rupee price movement is not a substitute for percentage return.
4. Baselines are evaluated first: previous-session momentum, 3/5-session momentum, turnover surprise, volume surprise, breakout-only and a transparent momentum/volume combination.
5. Fitted models are considered only after point-in-time membership, corporate-action-adjusted labels and leakage-safe features are available. Any fitted model must beat the best simple baseline chronologically and on a locked holdout after realistic costs.
6. Probabilities remain null until the exact outcome model passes out-of-sample calibration and locked-holdout checks.
7. The Tradeability engine is independent. Its missing spread/depth/circuit inputs cannot erase Radar discoveries or alter the raw discovery score. It only determines whether a separate conditional paper-trade record can be emitted.
8. Every daily forecast candidate, including rejected/untradeable discoveries, must be archived as structured data before outcomes are known. Archives are immutable.

## New implementation

- `scripts/prediction_engine.py`: strict point-in-time universe filter, cross-sectional forward labels, transparent baseline rankings, daily precision/recall/NDCG evaluation and forecast release gate.
- `tests/test_prediction_engine.py`: target, universe, metric and release-gate tests.

The evaluator is deliberately a benchmark harness, not a trained predictive model. It must not be presented as a forecast. It evaluates historical daily ranks and refuses to open the release gate while required evidence is missing.

## Release gates

Forecast generation remains disabled until all are true:
- AMFI half-year constituent snapshots are downloaded, hashed, parsed, date-effective and independently audited.
- Monthly newly-listed additions and historical symbol/ISIN changes are handled or excluded.
- Corporate actions are reconciled and forward-return labels are adjusted.
- At least 60 chronological out-of-sample sessions are available after feature warm-up, with purging/embargo where outcome windows overlap.
- Candidate ranking beats the strongest simple baseline on the locked chronological holdout, using Top-10/Top-20 precision and recall, Top-1% capture, NDCG/lift and >3%/>5% hit rates.
- Calibration is separately passed before any probabilities are displayed.
- Tradeability is reported separately from raw discovery capture.

## Known blockers at rebuild start

- The existing AMFI collector's first 2024H1 URL has an underscore mismatch against the published AMFI URL. Fix and verify the official workbook before claiming historical snapshots are collected.
- The current historical price data uses unadjusted close; corporate-action-adjusted labels are not yet verified.
- The existing discovery ensemble preserves triggered agents but not complete independent pre-ensemble ranked lists.
- Corporate announcement, sector classification, licensed order-book and intraday sources are not integrated into the prediction dataset.
- Existing 501-session price coverage alone does not make a valid point-in-time 501-session AMFI backtest.

## Definition of done

A successful CI build is necessary but not sufficient. Athena 3.0 is forecast-ready only when the release gate passes and the complete validation report, baselines, locked holdout, universe coverage and data limitations are published. No accuracy target is promised.
