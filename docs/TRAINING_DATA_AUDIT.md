# Athena NSE-only training-data audit

## Active source policy

The active historical research source is the official NSE cash-equity Bhavcopy archive. The collector verifies exchange dates, calendar coverage, raw source paths, gzip readability, SHA-256 hashes, and normalized-session consistency. The latest previously verified refresh contained 515 exchange sessions from 12 November 2024 through 14 December 2026 and 1,184,678 main-board EQ rows.

A valid download and matching hash establish provenance and integrity only. They do **not** establish permission to use the data for ML training, fine-tuning, simulation, redistribution, or commercial use. The builder therefore keeps `DATA_RIGHTS_VERIFIED=false` and `DATA_RIGHTS_EVIDENCE=""`. Do not change either field without applicable written permission and a recorded evidence reference.

NSE's website Terms of Use prohibit systematic or automated data collection from the site and state that website data/content may not be used for gaming, virtual trading or simulation. The active workflow therefore no longer schedules NSE website scraping. See [NSE Terms of Use](https://www.nse.in/static/nse-terms-of-use) and the [NSE Data Sharing & Usage Policy](https://www.nseindia.in/static/market-data/nse-data-policy). The historical Bhavcopy archive and any separately licensed data service must be treated according to their own applicable agreements.

## Current NSE-only panel

The audit builder now:
- Accepts only a user-supplied, explicitly authorised corporate-action export with exact Bhavcopy window coverage and a written-rights evidence reference. The importer performs no NSE website requests.
- Applies mechanically parsed bonus, split/consolidation and cash-dividend adjustment factors to pre-ex-date OHLCV history; it also adjusts the ex-date prior-close basis so the ex-date return is not distorted.
- Keeps complex or unparsed actions fail-closed. Their affected rows remain ineligible for the next 120 exchange sessions, matching the longest feature lookback. If the export is missing, its date window mismatches, or coverage/rights evidence is incomplete, no rows are marked adjusted.
- Creates a next-exchange-session `FWD1_OPEN_TO_CLOSE` label using the following session's open and close. It does not alias a raw close-to-close return to this target.
- Calculates RSI14, MACD histogram, ATR percentage, Bollinger z-score, stochastic %K and normalized OBV trend, alongside session-aligned momentum, relative volume/turnover and breakout features.
- Adds explicitly named context proxies: `BROAD_MARKET_RET5` is the median EQ five-session return, `CAP_BUCKET_RET5` is the median return for the point-in-time AMFI Small/Mid-cap bucket, and `MARKET_VOL20` is the rolling standard deviation of median EQ one-session returns. These are **not** official NIFTY returns or sector returns.
- Requires `PIT_MAPPING_STATUS=verified_small_mid_eq` as well as the point-in-time flag. Unmatched, ambiguous, transition-window and non-Small/Mid-cap rows are excluded.
- Keeps data rights explicitly unverified until written permission is supplied.

The current UDiFF-normalized archive does not provide a dependable delivery-percentage history for this model panel. Delivery premium is therefore not a required feature. The current feature set also does not pretend to contain true sector returns, NIFTY returns or India VIX changes. Those inputs can be added only after the relevant historical NSE time series and point-in-time mappings are independently ingested and audited.

## Audit artefacts

- `price_panel_audit.parquet`: provenance-checked NSE EQ history, adjustment flags, model features, target, PIT mapping status and explicit unverified rights status.
- `training_readiness.json`: source integrity, AMFI snapshot integrity, corporate-action coverage and panel-level blockers.
- `model_training_report.json`: result of the actual row-level model admission preflight. It reports missing schema, zero-value features, identity/target/session counts, and rights evidence checks.

These are audit/research artefacts. A full historical ISIN security-master reconciliation is still not certified merely because a symbol has one unique AMFI mapping in a half-year snapshot.

## Non-negotiable admission requirements

1. **Identity:** valid ISIN and explicit `verified_small_mid_eq` point-in-time mapping status. Historical symbol/ISIN transitions and identifier reuse still require an independently certified security-master crosswalk before model promotion.
2. **Point-in-time universe:** audited AMFI Small/Mid-cap membership effective on each historical session. Current membership must never be backfilled into the past.
3. **Corporate actions:** complete NSE corporate-action coverage for the historical window. Only mechanically understood bonus, face-value split/consolidation and dividend factors are applied. Complex actions are excluded for the 120-session feature-contamination window until their adjustment methodology is independently verified.
4. **Target integrity:** `FWD1_OPEN_TO_CLOSE` is calculated from the next exchange session's open and close. The open and close share the same ex-date share basis; unadjusted close-to-close returns remain diagnostics only.
5. **Features:** every required feature must be calculated from data available at the forecast cutoff, with session-aligned lookbacks and no future leakage. Required features with zero usable values block admission.
6. **Data rights:** every row must identify `NSE_BHAVCOPY_ARCHIVE`, carry `DATA_RIGHTS_VERIFIED=true`, and include a non-empty `DATA_RIGHTS_EVIDENCE` reference to applicable written permission.
7. **Validation:** at least 120 training sessions, a five-session embargo, at least 20 test sessions per validation window, and at least 60 chronological out-of-sample sessions for promotion.
8. **Promotion:** outperform the strongest simple baseline on a locked chronological holdout, then demonstrate positive net results under realistic Indian transaction costs and execution assumptions across multiple regimes. Probabilities require separate calibration and drift checks.

## Known blockers that code cannot manufacture

- **Data-use rights:** permission to train on the downloaded NSE historical archive is still unverified. Public availability is not treated as permission. This remains a hard model-admission blocker until an applicable written licence/permission and evidence reference are supplied.
- **Historical identity certification:** AMFI half-year snapshots provide conservative PIT category mapping, but do not by themselves establish every historical exchange symbol/ISIN transition. The full security-master crosswalk remains a release/promotion blocker.
- **Corporate-action coverage and interpretation:** the workflow only imports an authorised action export and applies recognized actions; it does not scrape or poll NSE website endpoints. If a year-window fetch is blocked or an event is ambiguous, the report must show that failure and the affected rows remain excluded. Do not mark unsupported merger, demerger, rights or reorganisation factors as adjusted by assumption.
- **Official index context:** the current model uses broad-market and cap-bucket proxies. Official NIFTY, sector and India VIX features remain absent until separately ingested and audited.

## Fail-closed behaviour

The NSE-only preflight requires actual NSE panel rows, explicit PIT mapping status, enough eligible historical sessions, non-empty required features, corporate-action-adjusted labels, and row-level rights evidence. A passing unit-test run or dashboard refresh is not evidence that model rights are cleared or that the predictor is accurate.

No fitted-model predictions, calibrated probabilities, or paper-trade eligibility may be claimed while the rights or other mandatory model gates remain unsatisfied.
