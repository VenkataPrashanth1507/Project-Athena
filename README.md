# Project Athena — NSE Historical Data Pipeline

Cloud-hosted historical-data collection and research dashboard for NSE cash-market securities.

## Data scope

- Target: 500 verified NSE trading sessions.
- Primary source: official NSE archive endpoints.
- Retain raw archive responses losslessly with SHA-256 checksums.
- Normalized Parquet partitions and dashboard exports are derived from validated source files.

## Data sources

- Full Bhavcopy: `sec_bhavdata_full_DDMMYYYY.csv`
- SME Bhavcopy: `smeDDMMYYYY.csv`
- UDiFF CM Bhavcopy: `BhavCopy_NSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip`

Official report catalogue: https://www.nseindia.com/all-reports

## Automated flow

1. **NSE coverage workflow** — validates the collector, checks the official archive, collects incremental sessions on weekdays (or runs a requested bootstrap), and commits data only when collection succeeds.
2. **Dashboard workflow** — runs after a successful collector workflow, or when dashboard source/tests change, or when manually dispatched. It computes metrics in Python, validates the research features, builds the application, tests the JSON and JavaScript, and uploads the three-file dashboard bundle.
3. **Dashboard output** — `dashboard/index.html` is the page shell, `dashboard/dashboard_app.js` is the interactive application, and `dashboard/dashboard_data.json` is the data export.

The workflows use separate responsibilities but share one concurrency lock while committing to `main`. Data commits made with `GITHUB_TOKEN` do not trigger a normal `push` workflow, so the dashboard uses the collector's successful `workflow_run` completion as its hand-off. Failed or partial collector runs do not commit data.

## Open the dashboard

For the latest build, open the successful **Athena Historical Research Dashboard** run under Actions and download the artifact named `athena-market-radar-dashboard-<run number>`. Extract the ZIP and open `index.html`; keep the HTML, JavaScript and JSON files in the same folder.

The repository is private and GitHub Pages is not enabled, so the Actions artifact is the current private dashboard delivery link. No public site is created.

## Integrity and research limitations

- Reject weekends, holidays, HTML challenges, schema mismatches, date mismatches and duplicate security/series rows as verified sessions.
- Keep all source series in the historical store; stock Radar membership is separately restricted to classified equity instruments.
- Radar scores are discovery heuristics, not calibrated probabilities or investment recommendations.
- Historical prices are not corporate-action adjusted. Daily OHLCV does not establish spreads, market impact or execution feasibility.
- The separate SME archive feed is not yet complete.
- Store no access cookies, session tokens or credentials in the repository.
