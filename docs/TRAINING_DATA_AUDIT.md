# Athena audited training dataset

The scheduled NSE research pipeline builds an audit-only EQ price/feature panel from the verified daily full-bhavcopy archive.

## Generated artifacts

- price_panel_audit.parquet: main-board EQ rows with lagged technical/participation features, raw source SHA-256 lineage, and forward close-to-close labels explicitly named FWD*_RAW_UNADJUSTED.
- training_readiness.json: raw-source provenance, Parquet/session integrity, AMFI snapshot integrity, panel coverage and explicit model blockers.
- model_training_report.json: preflight result and, only if every required data gate passes, walk-forward model results.

These artifacts are uploaded by the nightly workflow and are not committed into the repository.

## Non-negotiable training gates

The bhavcopy contains symbol and series but does not establish historical ISIN identity on its own. The current AMFI half-year snapshots are keyed by ISIN and are not yet joined to every historical security-session through a verified historical security-master crosswalk. The raw close series also has not been verified as corporate-action-adjusted.

For these reasons, the generated panel is explicitly marked with missing ISIN, unverified category, PIT_ELIGIBLE=false, CORPORATE_ACTION_ADJUSTED=false, and raw unadjusted forward labels. The challenger runner must stop before fitting any model when these fields or required model features are missing. It must never alias FWD1_RAW_UNADJUSTED to FWD1_ADJ.

A later point-in-time mapping / adjustment implementation must preserve effective dates, source timestamps, corporate-action factors, ISIN lineage, raw source hashes and exclusion reasons. A model is not promoted merely because a walk-forward job completes: the locked holdout, baseline superiority and realistic Indian execution-cost gates remain in force.
