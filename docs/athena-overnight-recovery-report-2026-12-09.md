# Athena Recovery and Model-Quality Report
**Date:** 2026-12-09 (Asia/Kolkata)  
**Scope:** GitHub Actions recovery, Render dashboard health, Neon database audit, prediction-model evaluation.

## Executive summary
- The Athena dashboard is deployed and Render reports its latest deployment is live on `main` commit `1ef3899bcaab8603e5bc86c59c8f4abf8af98d69`.
- GitHub Actions validation and historical-research jobs are failing before any runner starts: the recorded jobs have no runner assignment and no executed steps. A retry reproduced the same symptom. The exact account-level cause remains unverified; billing/spending restrictions are a hypothesis, not a finding.
- The existing 500-session challenger report is stale relative to current source code. It was generated from commit `045b19cd87f2363a217f69bad908e5aab4c33b62`.
- The report found ensemble gross mean forward return of approximately +0.54%, but top-5%-gainer recall of 0.00646 versus 0.01121 for the strongest simple baseline. The release gate correctly remains closed; there is no locked chronological holdout.
- A real benchmark bug was identified: non-qualifying high-activity-pullback rows received zero scores and could enter a top-K list on ties. PR #69 contains a correction using sparse signal semantics and a full-universe recall denominator. It remains unmerged because CI did not execute.
- Render dashboard service and Neon database were inspected read-only. No production database records or schema were changed.

## 1. Infrastructure status

### GitHub Actions
Repository: `VenkataPrashanth1507/Project-Athena`  
Main commit at inspection: `1ef3899bcaab8603e5bc86c59c8f4abf8af98d69`.

Relevant runs:
- Historical research pipeline run #306, ID `48264580020`: failed in approximately 3 seconds; job runner ID was 0 and no steps were recorded.
- Pull request validation run ID `48265154254`: failed with no recorded steps.
- Parallel-shadow validation run ID `48265154212`: failed with no recorded steps.
- Re-running the PR checks reproduced the pre-runner failure.

This is evidence of runner allocation/startup failure, not evidence that the Python/Node tests failed. The connector could not inspect GitHub billing usage or the detailed pre-runner rejection annotation, so do not state that billing is definitively the cause.

### Render dashboard
Service: `project-athena-dashboard`  
URL: https://project-athena-dashboard.onrender.com  
Dashboard: https://dashboard.render.com/web/srv-dc8mrjei0phs73d7e190

- Service state: not suspended.
- Plan: Free.
- Auto-deploy: enabled from `main`.
- Latest deployment: live on `1ef3899bcaab8603e5bc86c59c8f4abf8af98d69`.
- Build completed successfully; runtime logs state that the Node server started and was listening on port 10000.
- Render toolset did not provide a direct HTTP probe action, so a browser-level request to `/health` was not independently completed here.

### Neon
Project: `my-first-project` (`shiny-poetry-78276490`), organization `Venkat`, Free plan.  
Branch: `production` (`br-proud-salad-aroocgxr`), ready and default.  
Logical size: approximately 32 MB.  
Tables: `athena_watchlist_eod_reviews`, `athena_watchlist_items`, `athena_watchlist_job_runs`.

The compute is configured to scale to zero when idle. Recent compute usage and data transfer were low. No database schema/data writes were performed. Do not create a new DB or leave compute permanently active simply to work around GitHub Actions.

## 2. Prediction-model evidence
The currently stored challenger report states:
- 500 historical sessions.
- 115 out-of-sample test sessions across six chronological folds.
- 904,746 panel rows.
- Ensemble mean selected gross forward return: approximately +0.5406%.
- Ensemble top-5%-gainer recall: approximately 0.0064569.
- Strongest simple baseline top-5%-gainer recall: approximately 0.0112131.
- No locked chronological holdout pass.
- Probabilities and predicted returns remain disabled.

The training readiness report also shows zero coverage for:
- `DELIVERY_PREMIUM`
- `SECTOR_RET5`
- `NIFTY_RET5`
- `INDIA_VIX_CHANGE`

These missing inputs materially limit the model. Supplementary market data must be added with point-in-time timestamps and trusted provenance. Do not fill these columns using future information or unverified substitutes.

## 3. Verified model bug and proposed fix
The main-branch implementation of `high_activity_pullback_score` currently ends with:
```python
return score.where(qualifies, 0.0).fillna(0.0)
```
This incorrectly allows non-qualifying rows to receive a numeric zero score. When fewer than K candidates qualify, ties can cause arbitrary non-signal rows to be selected.

PR #69 changes this to `score.where(qualifies)`, adds `_sparse_rule_metric`, and calculates actual top-1%/top-5% winners from the full eligible outcome universe, while selecting only qualifying signal rows. It also adds regression coverage proving a moderate signal cannot be counted as capturing the true universe top-5% winner.

PR: https://github.com/VenkataPrashanth1507/Project-Athena/pull/69

Static review found the patch directionally correct and consistent with the stated research-only contract. It has not been tested by GitHub Actions because both validation workflows failed before runner assignment. It must not be merged until those tests execute successfully or an equivalent isolated test run provides evidence.

## 4. Current candidate shortlist
The latest frozen focus list is dated 2026-12-08:
1. SRF
2. ASAHIINDIA
3. CARERATING
4. AWHCL
5. IFCI

The list indicates `confidence = Not predictive`, no probability values, `paperTradeEligible = false`, and `entryStatus = awaiting_intraday_confirmation` for these candidates. Preserve these safety gates.

## 5. Recovery plan
1. Inspect GitHub account Actions usage, spending limits, payment warnings, and repository Actions settings. Resolve any confirmed restriction; do not upgrade or enable paid spending without evaluating cost.
2. Re-run PR #69 `validate` and `full-validation`. Do not merge based on static review alone.
3. After CI passes, merge PR #69 and verify the exact merge SHA on `main`.
4. Only then trigger the 500-session historical research pipeline once. Avoid repeated pushes that retrigger the full job.
5. Confirm the regenerated report's `sourceCommit` matches current `main`, includes `high_activity_pullback` metrics computed with the sparse full-universe denominator, and excludes blank ticker identities.
6. Compare all methods against the strongest simple baseline on the same folds. Require a locked chronological holdout and execution-cost analysis before any release promotion.
7. Separately evaluate new point-in-time supplementary sources for delivery activity, sector/index returns, and India VIX; document source availability, licensing, coverage, and timestamps before adding features.
8. Keep dashboard and paper-trading outputs research-only until the release gate passes.

## 6. What was deliberately not done
- No production database migration or destructive operation.
- No changes to paper-trade eligibility, candidate list, or forecast probabilities.
- No forced Render redeploy/restart; the current version is already live.
- No blind GitHub Actions workflow-trigger rewrite that could disrupt the existing scheduled daily refresh.
- No additional paid compute or Figma AI credit usage.

## Bottom line
The dashboard is live, the database is healthy on its idle-cost configuration, and the principal blocker is GitHub Actions failing before jobs obtain runners. Separately, PR #69 fixes a real research benchmark defect, but it remains unmerged and unvalidated. Athena is not ready to promote its model: top-gainer recall is behind the simple baseline and no locked holdout has passed.
