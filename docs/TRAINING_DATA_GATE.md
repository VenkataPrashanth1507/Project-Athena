# Athena Training Data Gate (TDG) 1.0

## Purpose

TDG is the mandatory, fail-closed admission controller between historical data preparation and model fitting. A successful download, a valid Parquet file, or a green feature-builder run is not sufficient evidence that data can be used for training.

## Decision contract

- `ADMIT`: every mandatory source, dataset, row-level, feature and chronological-history gate passes.
- `REJECT`: any required artifact is absent, stale, mismatched, incomplete, ambiguous or unverified.
- A `REJECT` is an expected research state. CI should publish the report and continue non-training research outputs; it must never train on rejected data.

## Mandatory checks

1. NSE source provenance: every raw session is present, hash-verified and byte-count verified against the manifest.
2. AMFI snapshot integrity: every snapshot needed to cover the current panel date range is present and reconciles to its manifest and raw workbook hash. Older snapshots outside the panel's period are reported as optional historical coverage gaps, not silently treated as current training data.
3. NSE security-master history: every panel exchange session has a raw daily CM MII security file and normalized identity crosswalk with matching SHA-256, row count, exchange date and unique security keys.
4. Dataset attestations: historical ISIN mapping, point-in-time category join, corporate-action-adjusted labels, point-in-time feature policy, target policy, source lineage and full eligible-universe coverage are explicitly verified. Data-source training rights must also be marked verified with a non-empty licence reference and usage scope.
5. Producer readiness: upstream builder must report `ready_for_training` and `training_started=false`.
6. Dataset binding: SHA-256 and row count in readiness metadata must match the exact Parquet artifact passed to the gate.
7. Schema and identity: required model features, adjusted target, valid exchange dates, symbols and unique date/symbol/series keys.
8. Full-universe coverage attestation: the producer must verify that the point-in-time eligible universe was completely represented; the gate also requires at least 25 eligible securities on each of at least 145 target-bearing sessions.
9. Row-level eligibility: valid Indian ISIN, verified PIT flag, Small/Mid Cap category, main-board EQ, Equity asset class, adjusted flag and finite adjusted target must all hold on the same row.
10. Feature integrity: every required feature must contain finite observations among eligible rows. Missing values may be imputed fold-locally by the model pipeline; an entirely empty feature blocks admission.
11. Chronological history: at least 145 eligible target-bearing sessions by default (120 minimum train + 5 embargo + 20 test under the current model policy).
12. Upstream eligible-row count must equal the gate's independently recomputed eligible-row count.

Unknown values are false. The gate does not infer ISIN identity, category history, corporate-action factors, or feature availability.

## Running locally

```bash
python scripts/build_audited_training_panel.py --output-dir build/athena-audit
python scripts/training_data_gate.py \
  --panel build/athena-audit/price_panel_audit.parquet \
  --readiness build/athena-audit/training_readiness.json \
  --output build/athena-audit/training_gate_report.json
python scripts/run_indian_model_challenger.py \
  --panel build/athena-audit/price_panel_audit.parquet \
  --readiness build/athena-audit/training_readiness.json \
  --gate-report build/athena-audit/training_gate_report.json \
  --output build/athena-audit/model_training_report.json
```

The current audit-only panel is expected to be rejected because historical security identity, point-in-time category joins and corporate-action-adjusted targets have not yet been verified. Do not relax the gate to obtain an ADMIT result.

## Promotion is separate

An ADMIT decision means the dataset is eligible to enter model research—not that a model is accurate, calibrated, profitable or approved for live use. The existing walk-forward, locked-holdout, baseline-superiority, probability-calibration and execution-cost release gates remain mandatory.
