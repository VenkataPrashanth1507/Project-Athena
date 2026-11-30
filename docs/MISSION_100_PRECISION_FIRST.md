# Mission 100 — Precision-first development plan

## Approved policy

- **Primary optimisation priority:** precision among the highest-ranked unusual-gainer candidates.
- **Discovery universe:** the full eligible, point-in-time AMFI Small Cap and Mid Cap NSE main-board common-equity universe.
- **Excluded:** Large Cap, SME-platform, BZ/trade-to-trade for executable eligibility, partly-paid, preference, debt, ETF/ETP, REIT/InvIT, ambiguous or unclassified instruments.
- **Tradeability:** a separate downstream safety gate. It must not alter raw discovery rankings or erase research discoveries.
- **No promise:** 100% success is an aspirational target, not a statistically supportable guarantee.

## Phase 0 — restore reproducible CI

1. Fix syntax/import defects in `scripts/run_parallel_shadow.py`.
2. Compile the shadow runner and both ranking engines in CI.
3. Run unit tests on feature construction, ranking, universe exclusion and immutable archive behaviour.
4. Do not resume scheduled forecasts merely because CI turns green; the release gate remains authoritative.

## Phase 1 — precision-first challenger

The new `rank_precision_first` screen aggregates three evidence families:
- Momentum: cross-sectional percentile ranks of RET1, RET5 and RET20.
- Participation: cross-sectional percentile ranks of relative volume and relative turnover.
- Structure: breakout and close-location percentiles.

Family weights are initially 40% momentum, 40% participation and 20% structure, renormalized over observed families. A candidate must have at least two populated evidence families. Missing data does not count as evidence. The resulting score is an **untrained research heuristic**, not a probability, expected return or calibrated confidence.

The daily shadow output stores this list separately from the V2 control and V3 feature-percentile ranking. It does not change the V2 production ranking or create trades.

## Phase 2 — full-universe point-in-time evaluation

Evaluate the challenger against:
- Existing Athena 2.0 discovery ranking.
- Previous-session momentum.
- 3/5-session momentum.
- Relative-volume and relative-turnover surprise.
- Breakout-only and sector-adjusted momentum where reliable sector mappings exist.

Report Top-10 and Top-20 precision/recall, Top-1% capture, NDCG, lift, >3%/>5% hit rates, positive-close hit rate, ranking stability and the number of eligible securities. Show raw discovery performance separately from conditional paper-trade capture.

**Precision-first selection must be evaluated at fixed shortlist sizes (e.g. 3, 5, 10 and 20), not by quietly changing K or the eligible universe between models.** Report both micro-aggregated and session-averaged metrics. Do not compare a truncated Radar subset with the full eligible-universe ground truth.

### Phase 2 implementation

The executable evaluator is `scripts/mission_100_phase2.py`. It reads every verified monthly NSE normalized Parquet partition and the archived AMFI half-year snapshots. AMFI classifications are applied only inside each snapshot's conservative validity window; the first five calendar days after a half-year boundary remain excluded. Ambiguous NSE symbols mapping to multiple AMFI ISINs within a snapshot are withheld.

The report compares Mission 100 with the legacy Athena 2 Radar score, Athena 3 V3, previous-session/5-session/20-session momentum, relative volume, relative turnover and breakout-only baselines. Each session is scored at fixed K = 3, 5, 10 and 20. Outputs include session-average and pooled precision/recall, Top-1% capture and lift, NDCG using realised nonnegative next-session returns, >3%/>5% hit rates and lift, positive-close hit rate, ranking Jaccard stability, year/breadth-regime slices, missed Top-10 gainers with their eventual rank/evidence gaps, and false-positive shortlist events.

The legacy Athena 2 Radar control is recomputed with the dashboard's existing six weighted components. The report is written under `data/reports/mission_100_phase2/` and uploaded as a GitHub Actions artifact.

**Important identity limitation:** the historical NSE bhavcopy partitions do not contain an archived daily NSE security-master/ISIN crosswalk. The evaluator therefore applies the AMFI archived NSE-symbol mapping and excludes ambiguous symbols; it does not claim full historical ISIN reconciliation.

**Important label limitation:** forward returns currently use unadjusted bhavcopy close prices. Splits, bonuses, rights and other corporate actions can distort labels. Results are descriptive research evidence only until corporate-action-adjusted labels are independently verified.

## Phase 3 — data and leakage controls

Before category-specific historical claims:
- Audit official AMFI half-year snapshots and monthly new-listing additions.
- Reconcile historical ISIN/symbol/series changes and delistings.
- Adjust forward labels for splits, bonuses, rights and other corporate actions.
- Preserve point-in-time universe membership for each forecast date.
- Purge/embargo overlapping outcome windows and reserve a locked chronological holdout.
- Use only features available before the forecast cutoff.

If any security's point-in-time category or identity is uncertain, exclude it from category-specific metrics and report the exclusion.

## Phase 4 — conditional execution evaluation

The Trade Filter independently checks price bands, surveillance, spreads, depth, gap risk, market impact and stop feasibility. Daily OHLCV is not a substitute for order-book data. Missing execution inputs mean conditional/research-only status, not an inferred pass.

Report executable capture, fills, slippage, MFE/MAE, expectancy and drawdown separately from raw discovery precision.

## Release gate

No forecast automation or probability display is authorised until:
1. Point-in-time AMFI and security identity history is audited.
2. Corporate-action-adjusted labels are verified.
3. At least 60 chronological out-of-sample sessions are available after warm-up.
4. The precision-first challenger beats the strongest baseline on the locked holdout at the predeclared shortlist sizes.
5. The improvement is stable across sessions and does not come from universe leakage, look-ahead or a handful of outliers.
6. Probability calibration passes separately before probabilities are shown.
7. Execution-cost evaluation passes before a candidate is labelled paper-trade eligible.

A failed gate means continue shadow research. Never tune repeatedly against the locked holdout or rewrite frozen forecasts.
