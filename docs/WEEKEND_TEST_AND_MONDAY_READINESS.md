# Athena weekend tests and Monday readiness

## Read-only validation

`.github/workflows/athena-weekend-readiness.yml` runs the Python and Node regression suites, verifies the public-core staging boundary and checks the current market-data manifest, source hashes, normalized partitions, AMFI archive, shadow snapshot and focus shortlist. It is scheduled for Saturday/Sunday 09:30 IST and Monday 08:33 IST, and can also be started manually.

The readiness script is read-only. A stale market snapshot or a date mismatch blocks the research shortlist. A fresh rank-only shortlist is not an execution approval, a calibrated probability or a predicted return.

## Sunday production recovery

The private `Athena Historical Research Pipeline` now has an additional Sunday 19:00 IST schedule. It checks the previous ten calendar days and can collect up to five missing verified exchange sessions in one incremental run. This is intended to recover a missed Friday close before Monday. The existing workflow hand-off then runs the established shadow rankings and focus-list process when the historical pipeline succeeds.

If the Sunday historical pipeline or downstream ranking workflow fails, the Monday readiness check must remain blocked. Do not use an older snapshot as a fallback.

## Monday schedule

- 08:15 IST: hosted-runner allocation probe.
- 08:33 IST: data freshness, provenance and full regression gate, after the 08:00 forecast and before the 09:15 open.
- 09:15 IST: NSE cash-market open.
- Monday 19:00 IST: normal end-of-day historical refresh after the completed session.

## Limitations

The readiness workflow does not collect market data itself. The Sunday historical pipeline owns market-data recovery. Both require GitHub Actions runners to be provisioned. An Actions job that fails before runner assignment has not run its tests or collector steps.

## Runner-allocation diagnostic

`.github/workflows/athena-runner-probe.yml` runs a single no-dependency command at 08:30 IST on Saturday/Sunday and 08:15 IST on Monday, with a manual dispatch option. It separates hosted-runner availability from Python/Node setup. If this job fails with `runner_id=0` and zero steps, inspect the job annotation for an account billing, spending-budget or Actions-policy reason before changing project code.

The gate also validates the Daily Equity Setups feed independently: its discovery session must match the latest verified market session, its forecast/target date must still be in the future and match, and both verification passes must be recorded as passed. A stale shortlist or an unverified two-pass result is blocked even when the older shadow/focus files look structurally valid.
