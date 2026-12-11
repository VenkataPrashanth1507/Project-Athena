# Athena hybrid architecture

Status: implementation plan and private-repository boundary scaffold.
Production repository: private. Prediction code and operating data remain here.

## Non-negotiable invariants

1. Do not modify, rename, move, or re-parameterise the existing prediction engines as part of the repository split:
   - `scripts/prediction_engine.py`
   - `scripts/prediction_engine_v3.py`
   - `scripts/indian_prediction_model.py`
   - their associated tests, training gates, challenger and shadow workflows.
2. Upstox credentials, Upstox-derived history/candles/corporate actions, model panels, forecasts, watchlists, performance ledgers, dashboard exports and paper-trading state are private.
3. Public CI receives no production secrets and no private-data artifacts. Public CI uses synthetic fixtures only.
4. No public workflow may call a private-data endpoint, publish a private artifact, or write into the production repository.
5. Keep the private repository private. A public mirror must be a separate repository created from an audited allowlist export, never by changing this repository's visibility.

## Repository responsibilities

### Private production repository (this repository)

Owns the complete product and production state:
- Prediction models, model weights/configuration, feature definitions where proprietary, and model evaluation.
- Upstox ingestion, historical corpus, corporate-action data and PIT universe.
- Candidate rankings, forecast records, paper-trading records and performance outcomes.
- Render deployment configuration and server-side provider adapters.
- Scheduled refresh, shadow validation, training preflight, dashboard assembly and private artifacts.

Existing workflows remain private and continue to own production tasks. Their schedules and model logic are not changed by this scaffold.

### Public Athena Core (separate repository, not yet created)

May contain only:
- A generic, documented input/output contract.
- Synthetic fixtures and deterministic contract tests.
- Non-sensitive developer documentation and contribution guidance.
- Generic utilities only after a source-level IP and data-license review.

Must not contain:
- Prediction engines, ensemble weights, proprietary feature logic or model parameters.
- Any real ticker/date/price/volume history, Upstox-derived content, AMFI snapshots, NSE archives, rankings, forecasts or performance outputs.
- Dashboard snapshots or embedded payloads.
- Credentials, deployment secrets, private URLs, internal run logs or production artifacts.

## Safe data-flow boundary

```text
Public Core CI
  synthetic fixtures only
  no secrets / no production network
          |
          | versioned, non-sensitive contract
          v
Private Athena Engine
  Upstox adapter -> private historical store
  PIT / corporate-action gates
  preserved prediction engines
  walk-forward + calibration gates
  rankings / paper trading / private dashboard
          |
          v
Private Render service and private GitHub artifacts
```

Public Core CI must never be used as a worker for private Athena production data. A public runner is not a safe compute subsidy for private data merely because a token is stored as a GitHub secret: logs, outputs, dependencies and artifacts create additional disclosure paths. Private data processing stays in the private pipeline or a separately controlled private runner.

## Deployment and compute policy

- Keep the current production schedules and credentials in this private repository.
- Public Core CI runs only on the public repository after it exists and is audited.
- Do not pass Upstox tokens or production datasets from the private repository into public CI.
- Keep private dashboard artifacts private; do not publish GitHub Pages or public artifacts from the production workflow.
- Use a stable contract version between the public utilities and private engine. The private engine remains authoritative for forecasts.
- Any future move of a generic utility into Public Core must preserve a private copy or use a reviewed, version-pinned dependency. Do not make production depend on an unreviewed moving branch.

## Migration sequence

1. Audit source, Git history, workflow outputs, artifacts, licenses and secrets.
2. Create a new, empty public repository. Do not change this repository's visibility.
3. Export only explicitly allowlisted files into that repository. Do not use a full clone, branch push, fork or subtree of this private repository.
4. Run secret scanning and data/IP review on the export and its complete new Git history.
5. Enable a public CI workflow that runs synthetic contract tests only, with read-only permissions and no secrets.
6. Verify that the public repository has no private-data endpoints, production workflow triggers, deploy credentials or private artifact publishing.
7. Integrate only through a reviewed versioned contract. Keep all private production execution here.

## Current implementation status

This private branch establishes the architecture and a CI boundary check for the proposed export directory. The connected GitHub actions available in this session can edit this repository, but do not expose a repository-creation operation. Therefore the separate public repository and its visibility cannot be created here. No visibility change has been made, and no production model or workflow has been changed.


## Lightweight development and test branch

The private branch `athena-lite-runtime` is the source-only development view. It keeps the prediction modules, application source, tests and documentation, but omits the 243 MB of committed market-data/research state and generated dashboard snapshots. A shallow, single-branch checkout is approximately 1.3 MB.

Use:

```bash
git clone --depth 1 --single-branch --branch athena-lite-runtime https://github.com/VenkataPrashanth1507/Project-Athena.git
```

This branch is for source review and regression testing only. It does not contain the production dataset and cannot produce current market rankings independently. `main` remains the sole production data branch.

The separate public repository has not been created: the connected GitHub integration in this environment does not provide a repository-creation operation. Do not expose this repository by changing its visibility.
