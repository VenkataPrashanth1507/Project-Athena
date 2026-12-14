# Athena NSE-only training-data audit

## Active source policy

The active historical research source is the official NSE cash-equity full Bhavcopy archive. The collector verifies exchange dates, calendar coverage, raw source paths, gzip readability, SHA-256 hashes, and normalized-session consistency. The 14 December 2026 refresh verified 515 exchange sessions from 12 November 2024 through 14 December 2026 and 1,184,678 main-board EQ rows in the audit panel.

A valid download and matching hash establish provenance and integrity only. They do **not** establish a licence or permission to use the data for ML training, model fine-tuning, simulation, redistribution, or commercial use. The panel therefore sets `DATA_RIGHTS_VERIFIED=false` and leaves `DATA_RIGHTS_EVIDENCE` empty. Do not change either field to pass a gate unless an applicable written permission/licence has been reviewed and its evidence reference recorded.

NSE MCP data is display/research-only under its published disclaimer and must not be used for AI training or fine-tuning. The historical archive and MCP are distinct source paths; rights for one must not be inferred from the other.

## Current audit artefacts

- `price_panel_audit.parquet`: provenance-checked NSE EQ rows, technical features, raw unadjusted forward labels, and explicit unverified rights status.
- `training_readiness.json`: archive integrity, AMFI snapshot integrity, panel coverage and source-policy blockers.
- `model_training_report.json`: output of the actual model admission preflight. It is generated on every NSE-only refresh and uploaded with the dashboard artefacts.

These are audit/research artefacts. The panel is not currently a model-training dataset.

## Non-negotiable admission requirements

1. **Identity:** exact historical symbol-to-ISIN mapping, including symbol changes, listings, delistings, and transition dates. Unmatched or ambiguous rows remain excluded.
2. **Point-in-time universe:** audited AMFI Small/Mid-cap membership effective on each historical session. Current membership must never be backfilled into the past.
3. **Corporate actions:** independently verified split, bonus, rights, merger and other adjustment factors; adjusted price series and labels must be reproducible from raw source plus factor provenance.
4. **Target integrity:** the model target must be explicitly defined and calculated from adjusted prices. Raw close-to-close labels must never be renamed or aliased to adjusted or executable open-to-close targets.
5. **Features:** every required feature must be available at the forecast cutoff, with session-aligned lookbacks and no future leakage. Missingness and coverage must be reported, not silently filled from future or stale data.
6. **Data rights:** every row must identify `NSE_BHAVCOPY_ARCHIVE`, carry `DATA_RIGHTS_VERIFIED=true`, and include a non-empty `DATA_RIGHTS_EVIDENCE` reference to applicable written permission.
7. **Validation:** at least 120 training sessions, a five-session embargo, at least 20 test sessions per validation window, and at least 60 chronological out-of-sample sessions for promotion.
8. **Promotion:** outperform the strongest simple baseline on a locked chronological holdout, then demonstrate positive net results under realistic Indian transaction costs and execution assumptions across multiple regimes. Probabilities require separate calibration and drift checks.

## Current blockers

- Data-use rights for ML training on the downloaded NSE historical archive have not been verified. The public availability of the files is not treated as permission.
- The audit panel's forward labels are raw close-to-close and explicitly unadjusted. No verified adjusted `FWD1_ADJ` or adjusted executable target is currently admitted.
- Historical identity and point-in-time classification are reconstructed conservatively from AMFI snapshots; the full historical security-master crosswalk and every transition still require audit before the mapping can be called fully verified.
- The current audit panel does not yet satisfy the model's complete feature/target schema, including the full set of 20 model features.
- No chronological walk-forward run, locked holdout pass, net-of-cost superiority result, or probability calibration result is admitted from this panel.

## Fail-closed behaviour

The NSE-only challenger preflight accepts only the official NSE historical Bhavcopy source label. It requires explicit row-level rights evidence and the full identity, point-in-time, adjustment, target and feature schema. The preflight is now run in the production NSE-only workflow and its report is uploaded with the dashboard artefacts.

Passing unit tests or producing a research ranking does not open the fitted-model release gate. No model fitting, predicted returns, calibrated probabilities, or paper-trade eligibility may be claimed while any required gate remains unsatisfied.
