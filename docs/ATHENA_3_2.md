# Athena 3.2 — Accuracy Engine

## Purpose
Athena 3.2 makes the existing ranking prototypes measurable through chronological research. It does not promise 10/10 outcomes or convert ranking scores into probabilities.

## What it runs
- Reads verified monthly NSE Parquet partitions and recomputes session-aligned features and forward labels.
- Applies conservative effective dates from archived AMFI half-year snapshots. Ambiguous symbol-to-ISIN matches and non-EQ series are excluded.
- Compares six simple baselines with Athena 2.0 discovery and Athena 3.0 ranking.
- Uses a trailing 60-labelled-session selector. Each forecast date's model is chosen only from prior dates using Precision@10.
- Produces a latest-session Top-10 research batch and a full JSON benchmark artifact.
- Pull-request runs upload the report as an artifact. A manual workflow_dispatch on main persists the research ledger.

## Metrics
Primary: Precision@10. Secondary: recall@10, NDCG@10, positive-return hit rate, >3% and >5% hit rates, mean and median return. Methods: previous-session momentum; 3–5-session momentum; turnover surprise; volume surprise; breakout-only; simple momentum/volume; Athena 2.0 discovery; Athena 3.0 ranker.

## Release gate
The report is provisional research only. Forecasts and probabilities remain blocked because:
1. Historical symbol/ISIN changes and monthly new listings are not independently audited.
2. Forward labels use unadjusted NSE close; corporate-action-adjusted returns are not verified.
3. A locked chronological holdout has not been reserved and passed after model selection.
4. Spread, slippage, market impact and execution costs are not modelled.

The Top-10 is a research ranking only, not an executable trade list. No probability, expected return, stop-loss or trade eligibility is inferred.

## Reproducibility
Run: python scripts/accuracy_engine.py --root . --output-dir artifacts/accuracy

Outputs: accuracy_report.json (coverage, walk-forward model comparison, adaptive selection history and release blockers) and latest_research_batch.json (latest-session research shortlist).
