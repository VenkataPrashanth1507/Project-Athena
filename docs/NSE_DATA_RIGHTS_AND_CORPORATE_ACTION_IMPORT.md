# NSE data rights and corporate-action admission

This document describes the two external evidence items required before Athena can fit its NSE-only ML challenger. It does not claim that any licence has been obtained.

## Current audited panel window

The latest completed build examined the verified NSE session archive from **2024-11-12 through 2026-12-14**. The window advances whenever a later NSE cash-equity session is added. The authorisation and corporate-action files must cover the full current panel window; a short recent export is not sufficient.

## 1. Written data-use authorisations

A public download, API response, source URL or SHA-256 digest proves neither a model-training licence nor a simulation right. Obtain written terms from each relevant data owner that explicitly cover the intended use. NSE data products and use restrictions are governed by the applicable NSE Data Sharing & Usage Policy and Relevant Agreement. The NSE MCP disclaimer separately states that access does not itself grant permission to train or fine-tune models.

Useful official contacts and routes:
- NSE Market Data / EOD and historical data subscription: marketdata@nse.co.in.
- NSE Data for Research: nseri@nse.co.in. This programme is described for academic and policy research and is not assumed to cover commercial product development.
- Request written confirmation for the exact products, storage duration, internal ML training, model validation and any paper-trading simulation. Do not infer a right from general API access or from the fact that a file can be downloaded.

### Private authorisation manifest

After the agreement has been reviewed by the operator, create this file locally:

`data/rights/data_use_authorisations.json`

The directory is git-ignored. Never commit the contract or private agreement details to the public repository.

Example structure (illustrative only; do not copy it as evidence):

```json
{
  "schema_version": 1,
  "authorisations": [
    {
      "source": "NSE",
      "agreement_reference": "REPLACE_WITH_SIGNED_AGREEMENT_REFERENCE",
      "data_products": [
        "NSE_CM_EOD_BHAVCOPY",
        "NSE_CM_CORPORATE_ACTIONS"
      ],
      "coverage_start": "2024-11-12",
      "coverage_end": "2026-12-14",
      "manual_legal_review_confirmed": true,
      "permissions": {
        "internal_storage": true,
        "ml_training": true,
        "model_validation": true,
        "paper_trading_simulation": false
      }
    },
    {
      "source": "AMFI",
      "agreement_reference": "REPLACE_WITH_APPLICABLE_WRITTEN_PERMISSION_REFERENCE",
      "data_products": [
        "AMFI_SMALL_MID_CAP_CLASSIFICATION"
      ],
      "coverage_start": "2024-11-12",
      "coverage_end": "2026-12-14",
      "manual_legal_review_confirmed": true,
      "permissions": {
        "internal_storage": true,
        "ml_training": true,
        "model_validation": true,
        "paper_trading_simulation": false
      }
    }
  ]
}
```

The gate checks that every required data product has a reviewed agreement reference, that its coverage contains the complete panel window, and that storage, ML training and model-validation permissions are all explicitly true. The separate paper-trading simulation flag is only true when every relevant agreement explicitly permits it. The code cannot interpret a contract: `manual_legal_review_confirmed` is an operator attestation, not an automated legal opinion or cryptographic verification.

Missing, expired, ambiguous or insufficient permissions remain blocked. The audit records the permission reference but does not store signed agreements.

## 2. Complete corporate-action history

Athena requires an authorised action export for the exact historical window. The importer accepts a user-supplied JSON export and makes no NSE website requests or scraping calls.

Expected input JSON:

```json
{
  "source": "NSE_AUTHORISED_EXPORT",
  "from_date": "2024-11-12",
  "to_date": "2026-12-14",
  "coverage_complete": true,
  "actions": [
    {
      "symbol": "EXAMPLE",
      "series": "EQ",
      "exDate": "2025-04-01",
      "purpose": "Split from Rs. 10 to Rs. 2",
      "remarks": "Illustrative only",
      "faceVal": 2
    }
  ]
}
```

Use the schema and exact field values supplied by the authorised provider. Do not construct a synthetic export from incomplete web pages or infer a missing action ratio. Unsupported or unparsed actions remain blocked for the affected feature-contamination window.

Import command (run locally after obtaining the authorised export):

```bash
python scripts/nse_corporate_actions.py import \
  --input /secure/path/nse_corporate_actions.json \
  --start-date 2024-11-12 \
  --end-date 2026-12-14 \
  --rights-evidence REPLACE_WITH_WRITTEN_PERMISSION_REFERENCE
```

The importer writes two local, git-ignored files:
- `data/corporate_actions/nse_equity_actions.json`
- `data/corporate_actions/coverage.json`

The audit builder checks exact start/end alignment, matching source identifiers and completeness. The import's `rights_evidence` value must exactly match an `agreement_reference` on a manually reviewed, date-complete `NSE_CM_CORPORATE_ACTIONS` authorisation record whose permissions include internal storage, ML training and validation. A non-empty free-text reference by itself is insufficient. It applies supported bonus, split/consolidation and cash-dividend adjustments. Unparsed actions remain unadjusted and prevent affected rows passing the training gate.

## 3. GitHub Actions private-input bridge

The public repository intentionally ignores `data/rights/` and `data/corporate_actions/`. The NSE-only GitHub Actions workflow can now load those files into its ephemeral runner from two repository Actions secrets:

- `ATHENA_DATA_USE_AUTHORIZATIONS_JSON`: the complete UTF-8 JSON text of the reviewed authorisation manifest.
- `ATHENA_CORPORATE_ACTIONS_EXPORT_GZIP_B64`: base64-encoded gzip-compressed UTF-8 JSON for the complete authorised corporate-action export.

The loader derives the required coverage window from the current NSE session manifest, runs the existing source-specific rights audit, and accepts the action export only when its date range exactly matches and its rights reference matches an admitted NSE corporate-action agreement. It never prints secret values, and the private files are not committed to the public repository.

Missing secrets do not create or infer permissions. The training audit remains blocked until actual evidence is supplied. Malformed or mismatched private inputs fail the workflow rather than being silently accepted.

Add the two values under the repository's GitHub **Settings → Secrets and variables → Actions**. Do not place signed agreements or restricted export files in public repository paths.

## 4. What happens after the evidence is supplied

The next NSE-only refresh will:
1. Audit the private data-use authorisation manifest against the full current archive window.
2. Audit the authorised corporate-action export and apply supported adjustments.
3. Rebuild the historical panel and next-session open-to-close target.
4. Re-run point-in-time identity, row-count, feature-coverage and chronological-session checks.
5. Start the model challenger only if all independent gates pass. Otherwise it will publish the exact remaining blockers and keep training disabled.

Passing this authorisation audit is not a prediction-quality release. The fitted models must separately beat simple baselines in chronological walk-forward evaluation and a locked holdout before any return estimates or probabilities can be released.
