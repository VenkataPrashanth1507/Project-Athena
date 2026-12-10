# Athena Independent Prediction Runtime Architecture

Status: proposed implementation baseline
Base: `feature/full-universe-stock-sentiment`
Operating mode: research and paper-trading only

## 1. Architecture decision

Athena's daily prediction and research pipeline must run independently of any CI provider. CircleCI is not a runtime dependency and must never be responsible for producing the daily candidate list.

Use the existing platform responsibilities:

- **GitHub Actions:** scheduled and manually dispatched orchestration for data refresh, feature generation, model/shadow ranking, validation, immutable output publication, and audit artifacts.
- **Render:** long-running Node.js dashboard/API hosting only. It serves published state and live provider snapshots; it is not the scheduler of record for the historical research pipeline.
- **GitHub repository:** versioned source, workflow definitions, immutable dated research outputs, manifests, and reproducibility metadata.
- **PostgreSQL (when configured):** operational/application state and queryable records. It must not become an undocumented substitute for versioned research artifacts.
- **Termux:** developer workstation for local inspection, tests, and safe diagnostics.
- **CircleCI:** optional read-only regression validation for selected branches. Its outage or removal must not stop scheduled research or publication.

Do not introduce a new paid service or duplicate scheduler unless an evidenced requirement cannot be met by the existing platform.

## 2. Pipeline boundaries

Keep these stages independently observable:

1. **Session and source gate**
   - Resolve the latest verified NSE cash-market session from the exchange-session manifest, not from weekday assumptions.
   - Check source availability, freshness, schema, coverage, and provenance.
   - Preserve the last verified dataset when a refresh fails.
2. **Universe reconstruction**
   - Use point-in-time AMFI Small/Mid Cap classifications and security-master/ISIN history.
   - Exclude ambiguous, unclassified, non-equity, SME, and unresolved instruments from eligible ranking.
   - Never apply today's constituents retrospectively.
3. **Feature generation**
   - Build price/volume, participation, sentiment, catalyst, and other supported features with explicit as-of timestamps.
   - Preserve missingness and source quality; do not synthesize values.
4. **Research discovery**
   - Run independent Athena 2.0 / 3.0 shadow rankers and equal-weight mean-rank consensus.
   - Keep heuristic research scores distinct from probabilities, expected returns, and calibrated confidence.
5. **Entry/risk assessment**
   - Apply data freshness, liquidity, spread/depth, gap, price-band, surveillance, and stop-feasibility checks where licensed observations exist.
   - Unknown or unavailable risk evidence remains unverified and fails closed for paper-trade admission.
6. **Publication**
   - Publish a frozen, dated snapshot with source/session dates, batch/run IDs, ranker support, evidence families, score definitions, and explicit limitations.
   - Publish up to five eligible candidates; never pad the list with stale or historical substitutes.
   - If fewer than five qualify, publish fewer and explain why. An explicit no-discovery state is valid.
7. **Outcome capture and evaluation**
   - Join predictions to realised outcomes only after the target session.
   - Keep an immutable prediction ledger and evaluate precision, recall/coverage, rank correlation, calibration, drawdown and risk-adjusted outcomes by model/version and market regime.
   - Do not tune on the same period used for final evaluation.

## 3. Release and publication gates

A green software test suite is necessary but not sufficient for a prediction release.

At minimum, a published research candidate must have:
- a valid point-in-time Small/Mid Cap main-board EQ identity;
- a verified data-as-of session and non-stale inputs;
- traceable source provenance and feature completeness;
- support from the required independent rankers/evidence families;
- a transparent, versioned ranking explanation;
- no unresolved data-integrity or leakage blocker.

A paper-trade candidate additionally requires separately verified execution/risk observations. Until the training corpus, corporate-action adjustments, point-in-time universe, walk-forward evaluation, and probability calibration gates pass, keep trained probabilities unavailable and `paperTradeEligible=false`.

The system must distinguish:
- `pipeline_status`: whether the scheduled software/data workflow completed;
- `data_readiness`: whether source data is complete and valid;
- `model_readiness`: whether the model is trained and validated;
- `discovery_status`: whether research candidates were found;
- `paper_trade_status`: whether any candidate passed the independent risk gate.

One status must not imply another.

## 4. Scheduling and failure isolation

- GitHub Actions is the scheduler/orchestrator for the existing daily research workflows.
- Shadow ranking and entry-opportunity refreshes consume the exact frozen upstream session/batch, not a mutable "latest" pointer without provenance.
- Upstox historical refresh is a separate private-data collection process and must preserve its personal-use-only restrictions.
- Render serves the current published snapshot and API. It must not be required for the scheduled computation to complete.
- CI workflows run tests and static checks only. A CI outage must not block a scheduled run that has its own required pre-publication validation.
- Use concurrency groups, idempotent writes, immutable dated outputs, and safe retry/rebase behavior. Never overwrite a verified prior snapshot with a failed or partial run.
- A failed source refresh may allow a clearly labelled rebuild from the last verified data only where the workflow explicitly permits it; it must not be presented as a fresh forecast.

## 5. Observability and audit contract

Every scheduled run should expose:
- run ID, workflow, code commit, model/ranker versions;
- exchange session date, source timestamps, and data age;
- universe counts at each eligibility filter;
- source success/failure and coverage;
- feature completeness and exclusion reasons;
- candidate count and ranker/evidence support;
- publication status and artifact/snapshot path;
- blockers and warnings in machine-readable JSON and human-readable run summary.

Alerts should be tied to actionable failures: missed scheduled run, stale/missing data, incomplete universe, failed validation, no output, or publication failure. "No qualifying candidates" is a valid research result, not automatically a pipeline failure.

## 6. Current repository observations to reconcile before changing workflows

- `.github/workflows/athena_dashboard.yml` contains a weekday schedule at `30 13 * * 1-5` UTC (19:00 Asia/Kolkata), while README wording on the inspected branch says 19:53 IST. Confirm the intended time and make the workflow and documentation agree.
- The dashboard workflow has a `workflow_run` hand-off for the Upstox historical bootstrap; the README's statement that there is no workflow_run hand-off is inconsistent with the workflow file.
- `.circleci/config.yml` exists on the inspected feature branch and performs read-only dependency, syntax, and regression checks. It is not the daily production scheduler. It was not present at the same path on the inspected `main` branch.
- `render.yaml` defines a Node web service and server-side environment variables. It is a dashboard/API deployment, not a scheduled prediction worker.
- Repository documentation states that the private Upstox historical corpus has not yet completed its initial bootstrap and that model training/probability output remains blocked pending data and validation gates. Verify the current manifests and workflow runs before claiming model readiness.

These are observations to verify, not permission to weaken any data, licensing, or model-readiness gate.

## 7. Non-goals

- No live order placement or broker execution.
- No fabricated five-stock list when fewer candidates qualify.
- No uncalibrated score labelled as a probability or expected return.
- No silent fallback from stale/partial data to an apparently fresh forecast.
- No public redistribution of private Upstox-derived data.
- No dependency on CircleCI for daily operation.
