# Athena training-data source register

This is a source inventory for engineering and research planning. Availability on a public webpage is not a blanket licence to persist, transform, train on, redistribute or commercialise the data. The data-use terms for each source must be recorded before ingestion.

| Dataset | Primary source | Use in Athena | Current status / caveat |
|---|---|---|---|
| Daily NSE security OHLCV, quantity and turnover | [NSE historical reports](https://www.nseindia.in/static/resources/historical-reports-capital-market-daily-monthly-archives) and [NSE all reports](https://www.nseindia.in/all-reports/) | Price history and technical features | Existing repository collector archives full bhavcopy; confirm permitted research use and applicable terms. |
| Daily security master (symbol, ISIN, series) | NSE CM-MII security file exposed in [NSE All Reports](https://www.nseindia.in/all-reports/) | Daily public file pattern: `NSE_CM_security_DDMMYYYY.csv.gz`; archive pattern `https://nsearchives.nseindia.com/content/cm/NSE_CM_security_{DDMMYYYY}.csv.gz` | NSE Circular MSD60315 says daily website dissemination became effective 5 February 2024. Collector fetches the file for every verified price session and retains raw gzip + checksum + normalized crosswalk. For older periods, use the historical security-master product below. See [NSE circular MSD60315](https://nsearchives.nseindia.com/content/circulars/MSD60315.pdf). |
| AMFI Small/Mid/Large Cap classification | [AMFI Categorisation of Stocks](https://www.amfiindia.com/otherdata/categorisation-of-stocks) | Point-in-time market-cap category snapshots | Official half-year workbooks are publicly linked for 2017 onward; additions, symbol changes and effective-date interpretation still need explicit reconciliation. |
| Corporate actions | [NSE Corporate Actions](https://www.nseindia.in/companies-listing/corporate-filings-actions) and daily archives in NSE reports | Split, bonus, rights, demerger, dividend and event audit | Public query/download page exists; full historical coverage and machine-readable event factors must be validated. |
| Broad-market and sector indices | [NSE Historical Reports](https://www.nseindia.in/static/resources/historical-reports-capital-market-daily-monthly-archives) and [Nifty Indices historical data](https://www.niftyindices.com/reports/historical-data) | NIFTY, sector return and regime context | Public historical index interface includes OHLC and Total Return Index values; confirm permitted storage/use and map index histories correctly. |
| India VIX | NSE historical reports | Volatility-regime feature | Historical VIX is exposed in the NSE historical reports area; collect with date and source lineage. |
| Announcements and disclosures | NSE corporate filings and daily market activity archives | Catalyst/event features | Preserve announcement timestamp separately from event/effective date to avoid look-ahead. |
| Execution quality | Licensed broker/exchange feed or approved vendor | Spread, depth, slippage and fill simulation | Daily EOD OHLCV cannot reconstruct order book or realistic fills. |

## Licensing and access policy

- NSE's Data Sharing & Usage Policy describes subscriber agreements, intended-use terms and paid arrangements for commercial use; research-data access is routed through NSE's Economic Policy Research Department under its policy. See [NSE Data Sharing & Usage Policy](https://www.nseindia.in/static/market-data/nse-data-policy).
- [NSE Data & Analytics — EOD / Historical subscription](https://www.nseindia.com/static/market-data/eod-historical-data-subscription) offers end-of-day and historical products. NSE's Data Sharing & Usage Policy identifies Historical Securities/Contracts master as a data-list item and says subscriber use is governed by a relevant agreement. Historical masters outside the public daily-file period, full adjusted history and any licensed corporate-data feed must be acquired under an agreed licence.
- [NSE Indices data subscription](https://www.niftyindices.com/offerings/data-subscription) offers historical and constituent data products. Public historical index pages do not automatically confer commercial redistribution or training rights.
- The connected NSE cash-market live-data connector is for current informational/research queries. Do not persist its output into Athena's training corpus unless its provider terms expressly permit that use.


## Current acquisition notes

- **AMFI 2017 H2:** the official Excel link listed on AMFI currently returned HTTP 404 during automated ingestion. AMFI also lists the corresponding official PDF. The acquisition report records both links and will not silently substitute later classifications. Official PDF: https://www.amfiindia.com/Themes/Theme1/downloads/Avg.%20Market%20Capitalization%20of%20listed%20companies%20during%20-%20Jul-Dec%202017.pdf
- **NSE CM MII security master:** daily public files are listed from 5 February 2024. The repository's current bhavcopy history begins after that date, so the collector is attempting a date-matched file for each panel session. Any missing date is written to `data/security_master/acquisition_report.json`.
- **Corporate actions:** the official NSE page offers a date-filtered CSV export, but the full machine-readable historical range must be tested and reconciled before it can be used as a complete adjustment-factor ledger. Do not treat the current page result as proof of all-years coverage.
- **Older security master / historical corporate data:** if NSE daily archives do not cover the requested period, request the official historical-data/corporate-data product from NSE Data & Analytics using the subscription link above. Ask for effective-dated security master (symbol, series, ISIN, listing/delisting/suspension status) and corporate-action events with adjustment factors and event dates.

## Recommended acquisition order

1. Keep using the repository's verified NSE bhavcopy and AMFI collectors only within approved terms.
2. Download the official AMFI Excel snapshots and NSE daily security masters for all available dates; archive original bytes, hashes, retrieval time, publication/effective dates and source URLs.
3. Obtain effective-dated historical security masters and complete corporate-action data from NSE/NSE Data or another source whose licence permits the intended research/training use.
4. Acquire official historical NIFTY / sector index and India VIX series; store price-return and total-return series separately.
5. Add licensed intraday and order-book data only when a provider contract covers model research and storage.
6. Run every dataset through TDG. If a source cannot be lawfully or reliably acquired, mark the dependent features and claims unavailable; never fabricate or backfill them with current data.

## Provenance schema

Every ingested source should retain: `source_name`, `source_url`, `retrieved_at_utc`, `published_at`, `effective_from`, `effective_to`, `exchange_date`, `sha256`, `raw_path`, `licence_reference`, `usage_scope`, and `parser_version`.
