# Athena lightweight runtime guide

The athena-lite-runtime branch is a source-only development and regression-test checkout. It preserves the NSE-only application source, ranking engines, tests and documentation, but omits verified market-data archives, research outputs and generated dashboard snapshots.

## Shallow checkout

```bash
git clone --depth 1 --single-branch --branch athena-lite-runtime https://github.com/VenkataPrashanth1507/Project-Athena.git
cd Project-Athena
python -m pip install -r requirements.txt
npm install --ignore-scripts --no-audit --no-fund --no-package-lock
python -m compileall -q scripts tests
npm test
```

The source-only tree is approximately 1.3 MB before dependency installation. The --depth 1 option avoids downloading the parent main history.

## What this branch can and cannot do

It supports source review and deterministic/synthetic regression tests. It has no production data directory or generated dashboard snapshot, so it cannot generate current NSE rankings or a daily focus list independently.

Use the full main branch for production NSE archive validation, daily rank-only research and dashboard publishing. Actual training remains subject to separate data-rights, corporate-action and point-in-time admission gates.

## Repository size caveat

This branch makes a shallow development checkout lighter. It does not rewrite the remote repository's complete Git history or delete historical market-data blobs from old commits.