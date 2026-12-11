# Athena weekend test and Monday readiness runbook

## Purpose

The weekend workflow runs regression tests without collecting market data, writing forecast files, refreshing the dashboard, or changing a model. The Monday pre-market invocation runs the same checks plus a freshness/provenance gate.

## What is tested

- Python compilation and the full Python unit-test suite.
- Node.js syntax and server regression tests.
- Public-core staging hygiene.
- Raw NSE source hashes and manifest coverage.
- AMFI point-in-time snapshot integrity.
- Latest normalized Parquet partition alignment.
- Freshness and same-session alignment of the shadow ranking and five-name focus shortlist.
- Presence of private Upstox/Render credentials, checked only as booleans. Secret values are never injected into or printed by the readiness script.
- Research-only safeguards: no calibrated probability claims and no paper-trading approval.

## Schedule (Asia/Kolkata)

- Saturday and Sunday at 09:30.
- Monday at 09:00, before the 09:15 NSE cash-market open.
- A manual run is available through GitHub Actions > Athena Weekend and Monday Readiness > Run workflow.

## Interpreting the gate

`READY_RESEARCH_SHORTLIST` means the latest rank-only research shortlist is fresh, source-verified and aligned with the market manifest. It does not mean model probabilities are calibrated or that a setup is executable. Paper trading remains disabled unless separate gates are explicitly changed after validation.

`BLOCKED` means the workflow must not present an old shortlist as current. A stale manifest, missing source archive, failed hash audit, AMFI integrity failure, or ranking/focus date mismatch stops the run.

## Lightweight checkout

For source review and synthetic unit tests, use the `athena-lite-runtime` branch with a depth-1 clone. It omits production data and generated dashboard snapshots. The full `main` branch remains the only production data checkout.
