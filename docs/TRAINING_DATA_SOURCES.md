# Athena training-data source register

This is a source inventory for engineering and research planning. Availability on a public webpage is not a blanket licence to persist, transform, train on, redistribute or commercialise the data. The data-use terms for each source must be recorded before ingestion.

| Dataset | Primary source | Use in Athena | Current status / caveat |
|---|---|---|---|
| Daily NSE security OHLCV, quantity and turnover | [NSE historical reports](https://www.nseindia.in/static/resources/historical-reports-capital-market-daily-monthly-archives) and [NSE all reports](https://www.nseindia.in/all-reports/) | Price history and technical features | Existing repository collector archives full bhavcopy; confirm permitted research use and applicable terms. |
| Daily security master (symbol, ISIN, series) | NSE CM-MII security file exposed in [NSE All Reports](https://www.nseindia.in/all-reports/) | Current identity and crosswalk seed | Daily current master is not a substitute for an effective-dated historical security master. Historical masters may require a formal NSE data subscription. |
| AMFI Small/Mid/Large Cap classification | [AMFI Categorisation of Stocks](https://www.amfiindia.com/otherdata/categorisation-of-stocks) | Point-in-time market-cap category snapshots | Official half-year workbooks are publicly linked for 2017 onward; additions, symbol changes and effective-date interpretation still need explicit reconciliation. |
| Corporate actions | [NSE Corporate Actions](https://www.nseindia.in/companies-listing/corporate-filings-actions) and daily archives in NSE reports | Split, bonus, rights, demerger, dividend and event audit | Public query/download page exists; full historical coverage and machine-readable event factors must be validated. |
| Broad-market and sector indices | [NSE Historical Reports](https://www.nseindia.in/static/resources/historical-reports-capital-market-daily-monthly-archives) and [Nifty Indices historical data](https://www.niftyindices.com/reports/historical-data) | NIFTY, sector return and regime context | Public historical index interface includes OHLC and Total Return Index values; confirm permitted storage/use and map index histories correctly. |
| India VIX | NSE historical reports | Volatility-regime feature | Historical VIX is exposed in the NSE historical reports area; collect with date and source lineage. |
| Announcements and disclosures | NSE corporate filings and daily market activity archives | Catalyst/event features | Preserve announcement timestamp separately from event/effective date to avoid look-ahead. |
| Execution quality | Licensed broker/exchange feed or approved vendor | Spread, depth, slippage and fill simulation | Daily EOD OHLCV cannot reconstruct order book or realistic fills. |

## Licensing and access policy

- NSE's Data Sharing & Usage Policy describes subscriber agreements, intended-use terms and paid arrangements for commercial use; research-data access is routed through NSE's Economic Policy Research Department under its policy. See [NSE Data Sharing & Usage Policy](https://www.nseindia.in/static/market-data/nse-data-policy).
- [NSE Data & Analytics](https://www.nseindia.in/static/nse-data-and-analytics) offers end-of-day, historical, corporate and snapshot products. Historical masters, snapshots and trade-level history should be treated as licensed inputs until terms are confirmed.
- [NSE Indices data subscription](https://www.niftyindices.com/offerings/data-subscription) offers historical and constituent data products. Public historical index pages do not automatically confer commercial redistribution or training rights.
- The connected NSE cash-market live-data connector is for current informational/research queries. Do not persist its output into Athena's training corpus unless its provider terms expressly permit that use.

## Recommended acquisition order

1. Keep using the repository's verified NSE bhavcopy and AMFI collectors only within approved terms.
2. Download the official AMFI Excel snapshots and NSE daily security masters for all available dates; archive original bytes, hashes, retrieval time, publication/effective dates and source URLs.
3. Obtain effective-dated historical security masters and complete corporate-action data from NSE/NSE Data or another source whose licence permits the intended research/training use.
4. Acquire official historical NIFTY / sector index and India VIX series; store price-return and total-return series separately.
5. Add licensed intraday and order-book data only when a provider contract covers model research and storage.
6. Run every dataset through TDG. If a source cannot be lawfully or reliably acquired, mark the dependent features and claims unavailable; never fabricate or backfill them with current data.

## Provenance schema

Every ingested source should retain: `source_name`, `source_url`, `retrieved_at_utc`, `published_at`, `effective_from`, `effective_to`, `exchange_date`, `sha256`, `raw_path`, `licence_reference`, `usage_scope`, and `parser_version`.
