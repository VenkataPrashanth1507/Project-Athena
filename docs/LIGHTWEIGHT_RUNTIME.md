# Athena lightweight runtime branch

This private branch is a **source-only development and regression-test view** of Project Athena.

## Why this branch exists

The production `main` snapshot is approximately 249 MB. About 243 MB is under `data/` and consists of audited source archives, normalized market panels, Upstox historical records, frozen rankings, feature archives and other persistent research state. Those records are deliberately retained on `main`; they are not disposable build files.

The source, tests and supporting documentation snapshot is approximately 1.3 MB. This branch carries that source-only view and omits:
- `data/**` and all private market-data/research state
- `dashboard/index.html` and generated JSON dashboard payloads
- generated reports and model outputs

The prediction modules and their unit tests are copied unchanged from the source commit used to create this branch.

## Shallow checkout

Use a shallow clone so Git does not download the full parent history:

```bash
git clone --depth 1 --single-branch --branch athena-lite-runtime https://github.com/VenkataPrashanth1507/Project-Athena.git
cd Project-Athena
python -m pip install -r requirements.txt
npm install --ignore-scripts --no-audit --no-fund
python -m compileall -q scripts tests
npm test
python -m unittest discover -s tests -v
```

This checkout is useful for source review, development and synthetic regression testing. It is **not** a production dataset checkout and cannot generate Monday's live shortlist by itself.

## Architecture boundary

- Full private production data and scheduled workflows remain on `main`.
- Prediction logic stays private. No model is moved into a public repository.
- Public-core staging contains documentation and a basic hygiene checker only.
- No production token is needed by this branch's CI; no workflow receives production secrets.
- Use the full `main` branch for production runs and market-data reconstruction.

## Size and safety limitations

The source-only branch reduces the content of a depth-1 checkout from roughly 249 MB to about 1.3 MB (before Git compression and dependency installation). It does **not** reduce the remote repository's total stored Git history or remove historical blobs from `main`. A true remote storage reduction requires a reviewed data-store migration and coordinated history rewrite, which is intentionally not attempted in this deployment window.
