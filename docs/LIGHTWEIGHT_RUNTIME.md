# Athena lightweight runtime guide

The private branch `athena-lite-runtime` is a source-only development and regression-test checkout. It preserves Athena's prediction engines, tests, server code and application source, but omits production market-data archives, Upstox history, model outputs and generated dashboard snapshots.

## Shallow checkout

```bash
git clone --depth 1 --single-branch --branch athena-lite-runtime https://github.com/VenkataPrashanth1507/Project-Athena.git
cd Project-Athena
python -m pip install -r requirements.txt
npm install --ignore-scripts --no-audit --no-fund --no-package-lock
python -m compileall -q scripts tests
npm test
```

The source-only tree is approximately 1.3 MB before dependency installation. The `--depth 1` option is important because it avoids downloading the parent `main` history.

## What this branch can and cannot do

It is intended for source review and deterministic/synthetic regression tests. It has no `data/` directory and no generated dashboard snapshot, so it cannot generate current live rankings or a Monday shortlist independently.

Use the full private `main` branch for production market-data ingestion, daily rankings, paper-trade research and dashboard publishing.

## Repository size caveat

This branch makes a shallow development checkout dramatically lighter. It does not delete the historical market-data blobs from the remote repository or rewrite the full `main` history. Those assets are intentionally preserved until a private external data store and a verified migration are available.
