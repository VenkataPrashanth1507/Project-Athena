# Athena 2.0 / 3.0 parallel shadow evaluation

## Operating decision

Athena 2.0 remains the frozen control. Athena 3.0 is developed and evaluated independently on the `athena-parallel-shadow-v3` branch. No 3.0 score, rank, feature, threshold or result is fed into 2.0. No 2.0 output is used as a feature or training label for 3.0.

Both systems are research-only during the comparison. Do not resume morning forecasts or paper-trade eligibility from either system until the validation gates below are met.

## Independent roles

- **2.0 control:** existing `discovery_ensemble.py` and existing dashboard pipeline, unchanged on `main`.
- **3.0 challenger:** prediction-first feature/ranking/evaluation primitives in `prediction_engine_v3.py`. It ranks acceleration, relative volume, relative turnover, momentum, breakout, close location and volatility-normalised momentum. Its score is a ranking heuristic, not a predicted return or probability.
- **Tradeability:** remains a separate downstream gate. Missing spread/depth/auction data cannot be used to label a prediction as incorrect.

## Ground-truth and leakage rules

1. Each forecast row uses only features timestamped on or before that forecast's cutoff.
2. Next-session labels use the next exchange session, not the next observed row for an individual symbol.
3. Eligible universe membership must be joined by historical ISIN and the AMFI classification effective at that forecast date. Never apply today's AMFI list retrospectively.
4. Large caps, SME platform, partly-paid, BE-ambiguous, non-equity, suspended/restricted and unclassified instruments are excluded from category-specific scoring.
5. Purge/embargo overlapping outcome windows before any multi-session model fitting.
6. Keep a locked chronological holdout. Do not tune against it.

## Current hard blocker

The repository README and pipeline indicate that point-in-time AMFI snapshots and historical symbol/ISIN crosswalk coverage are incomplete. Until audited historical membership exists, the evaluator must return `blocked_no_point_in_time_universe`; no category-specific Top-10/Top-20 accuracy claim is permitted.

The current Parquet history is useful for engineering and feature tests, but it is not by itself a valid point-in-time Small/Mid-cap training universe. Corporate-action-adjusted return labels are also outstanding.

## Metrics

Compare V2 and V3 separately on Top-10/Top-20 precision and recall, NDCG, lift, Top-1% capture, positive-close, >3% and >5% hit rates, selected return distributions, rank stability, and then execution-adjusted tradeable capture. Report raw discovery capture separately from tradeable capture.

The initial module supplies descriptive ranking metrics only. It does not train an ML model, calibrate probabilities, model execution costs or claim walk-forward predictive accuracy.

## Promotion gates

V3 can replace or influence the production forecast only after:
- audited point-in-time AMFI/ISIN history is complete for the evaluated dates;
- corporate-action-adjusted next-session labels pass integrity checks;
- chronological train/validation/locked-test periods and purging are implemented;
- V3 beats V2 and simple baselines on predeclared Top-10/Top-20 and extreme-mover metrics across enough sessions;
- confidence intervals, calibration and stability are reported;
- independent code review and reproducible CI pass.

Until then, keep both outputs in shadow research and publish no forecast from this comparison.


## Daily shadow operation

After merge, the existing V2 end-of-day pipeline remains the control and runs on its existing schedule. A separate V3 shadow workflow triggers when the existing V2 end-of-day pipeline completes successfully, avoiding a race against its data refresh. It reads only the verified current dashboard cross-section, writes independent V2 and V3 top-50 rankings under `data/shadow/daily/YYYY-MM-DD.json`, and refuses to overwrite an existing dated archive. It also updates `data/shadow/current.json`.

The daily workflow skips if the verified dashboard does not contain a session dated today in Asia/Kolkata (including weekends, holidays and upstream collection failures). It does not produce a forecast, expected return, probability, paper trade or execution instruction. Historical evaluation remains blocked until the audited point-in-time universe is available.
