# Athena Android: tablet-local mode

Athena Android 0.3.2 is a tablet-local data-ingestion and corpus-audit foundation for the Xiaomi Pad 7.

## Architecture
- Local SQLite database: `athena-local.db` in the app-private Android data directory.
- Upstox NSE instrument master: downloaded directly from Upstox's official instrument-file host.
- Historical candles: Upstox Historical Candle Data V3, daily interval, 730-calendar-day lookback.
- Corporate actions: Upstox Fundamentals Corporate Actions endpoint.
- Upstox access token: encrypted with AES-GCM using a key held by Android Keystore; not sent to Render, Neon, GitHub or any third-party backend.
- No cloud database or dashboard backend is required for local ingestion.
- No broker order placement is implemented.

## Current capabilities
1. Save and validate an Upstox access token on-device.
2. Import the official NSE instrument master, restricted to `NSE_EQ`, `NSE`, `EQ`, valid ISINs and exact `NSE_EQ|ISIN` instrument keys.
3. Download daily candles in resumable batches of 40 instruments, or start a one-tap full-corpus sync.
4. Download corporate actions in resumable batches of 40 instruments, or start a one-tap full-universe action sync.
5. Full sync runs in the foreground with a 1.1-second request interval. Keep Athena open during a full run. If interrupted, start the full sync again to continue from pending rows.
6. Persist successful rows immediately in local SQLite; interrupted batches retain already saved rows.
7. Retry failed historical and corporate-action records separately.
8. Display successful, failed, pending and empty history responses separately.
9. Show per-instrument candle-count bands, median candle rows, and earliest/latest stored session dates.
10. Show corporate-action request responses separately from the number of event rows returned.

## Interpreting the audit
- A successful historical API response means Upstox returned a successful response; it does not certify 500 sessions or uninterrupted dates for that instrument.
- Candle-count bands are descriptive, not automatic pass/fail criteria. New listings, suspensions and instrument history boundaries can produce legitimate shorter series.
- A successful corporate-action response with an empty event array is not proof that the full corporate-action history is complete.
- The one-time SQLite v1-to-v2 migration adds date metadata columns without rewriting or deleting the existing candle corpus. Existing global session boundaries are read directly from the candle table; per-instrument boundaries are populated on subsequent syncs.
- Model training and candidate publication must remain blocked until instrument eligibility, date gaps, corporate-action evidence, point-in-time universe membership, and chronological/locked-holdout validation have been independently checked.

## API constraints
- Upstox Historical Candle V3 supports daily data back to January 2000 and a maximum one-decade retrieval range per request. This app currently requests a 730-calendar-day window.
- Historical data rate limits are respected conservatively with a one-request-per-1.1-second throttle.
- Data remains private to the account holder's device and subject to Upstox API usage policy.
- Failed, missing, or unverified records are not fabricated.

## Build
GitHub Actions workflow: `.github/workflows/android-apk.yml`.
