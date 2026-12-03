# Athena — data acquisition requests for Venkat

This file is the hand-off list for any source that the automated collectors cannot retrieve, any period not available through the public archive, or any dataset whose terms require a subscriber agreement. Do not create synthetic historical values to fill a gap.

## A. Public sources — Athena fetches these first

| Dataset | Official link | What Athena retains |
|---|---|---|
| NSE daily full bhavcopy + delivery | https://www.nseindia.com/resources/historical-reports-capital-market-daily-monthly-archives | Original source file, exchange date, SHA-256, bytes, normalized OHLCV/delivery |
| NSE CM MII security master | https://www.nseindia.com/all-reports | Date-matched `NSE_CM_security_DDMMYYYY.csv.gz`, raw file hash and symbol/series/ISIN crosswalk |
| AMFI market-cap classifications | https://www.amfiindia.com/otherdata/categorisation-of-stocks | Original XLSX/PDF, ISIN/category rows, measurement date and conservative publication-validity interval |
| NSE corporate actions | https://www.nseindia.com/companies-listing/corporate-filings-actions | CSV export with symbol, ISIN, series, action purpose, ex-date, record date, book-closure dates and action ratio |
| NIFTY / sector index history | https://www.niftyindices.com/reports/historical-data | Daily OHLC and Total Return Index values with index name and date |

## B. Known AMFI historical exception

AMFI's official categorisation page lists the 2017 H2 report, but its linked Excel file returned HTTP 404 during GitHub Actions acquisition. The matching official PDF is available from the same AMFI download directory:

- AMFI 2017 H2 PDF: https://www.amfiindia.com/Themes/Theme1/downloads/Avg.%20Market%20Capitalization%20of%20listed%20companies%20during%20-%20Jul-Dec%202017.pdf
- AMFI categorisation landing page: https://www.amfiindia.com/otherdata/categorisation-of-stocks
- Excel URL that returned 404: https://www.amfiindia.com/Themes/Theme1/downloads/Avg.%20Market%20Capitalization%20of%20listed%20companies%20during%20-%20Jul-Dec%202017.xlsx

Please download the PDF only if we are extending historical prices into the 2017–2018 period. Athena's present NSE bhavcopy panel begins in November 2024, so this older snapshot does not overlap the current panel's eligibility window. The current training gate must not reject otherwise complete 2024–2026 AMFI coverage just because this older, out-of-range period is missing.

## C. Licensed / subscriber datasets — send the official request, not an unauthorised scrape

### 1. Historical NSE security masters and EOD history

Official acquisition pages:

- NSE EOD / Historical Data subscription: https://www.nseindia.com/static/market-data/eod-historical-data-subscription
- NSE Data & Analytics: https://www.nseindia.com/static/nse-data-and-analytics
- NSE Data Sharing & Usage Policy: https://www.nseindia.com/static/market-data/nse-data-policy

Request the historical CM security master for every exchange session in the desired period, with at minimum:
- Trading symbol, ISIN, series and security name
- Effective/valid-from date and valid-to date, where supplied
- Listing, delisting, suspension and series-change status
- Corporate-action-driven symbol or security-identity changes
- Publication timestamp or file-as-of date
- Original file format and field dictionary

Athena's public daily MII security-master collector targets files from 5 February 2024 onward. For any requested session where NSE does not provide the public archive file, the generated `data/security_master/acquisition_report.json` records the exact exchange date, URL and missing reason. Send those missing-date rows rather than buying an entire period unnecessarily.

### 2. Corporate-action event history / adjustment data

Start with the public NSE Corporate Actions page above. If its date-filtered CSV export does not provide the full requested range or complete event details, request the historical Corporate Data product from NSE Data & Analytics.

Required fields:
- ISIN and symbol/series as of the event
- Action type: split, bonus, rights, dividend, demerger, consolidation, merger or other capital restructuring
- Announcement date/time, ex-date, record date and effective date
- Old/new face value, split or bonus ratio, rights ratio and rights price where applicable
- Cash distribution per share and currency where applicable
- Cancellation, revision or correction status
- Adjustment factor or enough authoritative terms for Athena to calculate and independently reconcile it

Do not send only a current adjusted-price chart as a replacement for event-level history. We need the events and their effective dates to avoid leakage and to calculate labels reproducibly.

### 3. Index history and constituents

- Public NIFTY / sector index history: https://www.niftyindices.com/reports/historical-data
- NIFTY Indices data subscription: https://www.niftyindices.com/offerings/data-subscription

Request daily OHLC and Total Return Index values for NIFTY 50, broad-market, relevant sectoral indices and India VIX. If a historical sector-relative or index-membership feature is required, request effective-dated constituent membership and sector/industry mapping, not today's constituents copied backwards.

### 4. Intraday and order-book data (later execution phase)

Only needed for realistic spread, depth, market-impact, order-flow and fill simulation. Request a licensed, timestamped product that permits storage and model research. Daily OHLCV cannot reconstruct the order book or realistic fills.

## D. What to send back to Athena

For each acquired package, provide:
1. Original files unchanged (ZIP/GZIP/CSV/XLSX/PDF as supplied).
2. The exact download/source link or subscriber product name.
3. The date range and exchange/session coverage.
4. The file dictionary / field definitions.
5. The licence, order form or written confirmation that the intended internal research/model-training use is permitted.
6. Any restrictions on storage, derived data, redistribution, retention or commercial use.

Do not edit, rename columns, resave or manually correct the source files. Athena will hash the original bytes before parsing and preserve a separate normalized copy.


## F. Supplying licensed files through Athena's external-data intake

You can attach the original data files in this chat, or place them under `data/incoming/<source-name>/` in the private repository. Do not edit or re-save the original files.

For every source file, add a sibling metadata file named exactly `<filename>.metadata.json`. Example:

```json
{
  "source_name": "NSE Corporate Actions",
  "source_url": "https://www.nseindia.com/companies-listing/corporate-filings-actions",
  "retrieved_at_utc": "2026-12-04T00:00:00Z",
  "published_at": "2026-12-03",
  "effective_from": "2024-11-01",
  "effective_to": "2026-12-03",
  "licence_reference": "NSE subscription / order / terms reference",
  "usage_scope": "Internal research and model training; no redistribution",
  "licence_evidence_path": "licences/nse_data_terms.pdf",
  "training_use_permitted": false,
  "usage_rights_reviewed": false
}
```

Use `training_use_permitted=true` and `usage_rights_reviewed=true` only after the supplied agreement or official terms have actually been checked and explicitly permit the intended model-training use. Place the actual terms/order/permission file at the relative `licence_evidence_path` inside `data/incoming/`. The importer hashes and preserves it; it does not make a legal determination.

Run:

```bash
python scripts/ingest_external_data.py
```

The importer writes immutable originals under `data/raw/external/<source-name>/` and a provenance record to `data/external/ingestion_manifest.json`. It never changes the training panel or bypasses TDG. Each imported file remains `training_eligible=false` until its schema, date coverage, identity and feature/label semantics have been separately validated and a new audited panel has been built.

## E. Automated request output

After the ingestion workflows complete, download their GitHub Actions artifacts:
- `athena-amfi-source-validation-*` — successful AMFI source workbooks, normalized snapshots and missing-file links.
- `athena-nse-security-master-*` — raw daily NSE security masters, normalized crosswalks and missing dates.

The artifact's `acquisition_report.json` is the authoritative list of what Athena could not fetch. This document is the standing source/request register; the generated reports contain the run-specific dates and error details.
