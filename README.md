# Project Athena — NSE Historical Data Pipeline

Cloud-hosted historical-data collection and normalization for NSE cash-market equities.

## Scope
- All NSE cash-market security series, including SME and low-liquidity discovery.
- Target coverage: 500 verified trading sessions.
- Primary source: official NSE archive endpoints only.
- Raw files are stored losslessly (gzip-compressed original bytes) with SHA-256 checksums.
- Normalized outputs are derived data and can be rebuilt from raw files.

## Data sources
- Full bhavcopy and security deliverable report: sec_bhavdata_full_DDMMYYYY.csv
- SME bhavcopy: smeDDMMYYYY.csv
- UDiFF CM bhavcopy: BhavCopy_NSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip

Official report catalogue: https://www.nseindia.com/all-reports

## Cloud execution
GitHub Actions runs the collector on GitHub-hosted runners. A small connectivity/format smoke test runs first. Historical collection starts only after the smoke test succeeds.

## Integrity and safety
- Validate HTTP status, MIME/content signature, required columns, and exchange date inside each file.
- Never count weekends, holidays, errors, HTML challenge pages, or empty files as sessions.
- Retain raw original bytes, checksums, source URL, response metadata and date-level status.
- Keep all security series distinct; do not silently exclude SME, BE, BL, or low-liquidity securities.
- Do not commit access cookies, session tokens, or secrets.
- Do not generate predictions or infer execution feasibility from daily OHLCV alone.

## Storage
Losslessly gzip-compressed daily raw files and derived monthly normalized partitions are committed to the private repository by the workflow. If the repository approaches GitHub storage limits, move immutable raw partitions to an object store rather than deleting provenance.
