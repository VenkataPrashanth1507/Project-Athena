# Athena Android: tablet-local mode

Athena Android 0.3.0 is a tablet-local data ingestion foundation for the Xiaomi Pad 7.

## Architecture
- Local SQLite database: `athena-local.db` in the app-private Android data directory.
- Upstox NSE BOD JSON master: downloaded directly from Upstox's official instrument-file host.
- Historical candles: Upstox Historical Candle Data V3, daily interval, 730-calendar-day lookback (roughly 500 trading sessions).
- Corporate actions: Upstox Fundamentals Corporate Actions endpoint.
- Upstox access token: encrypted with AES-GCM using a key held by Android Keystore; not sent to Render, Neon, GitHub or any third-party backend.
- No cloud database or dashboard backend is required for local ingestion.
- No broker order placement is implemented.

## Current 0.3.0 capabilities
1. Save and validate an Upstox access token on-device.
2. Import the official NSE instrument master, restricted to `NSE_EQ`, `NSE`, `EQ`, valid ISINs and exact `NSE_EQ|ISIN` instrument keys.
3. Download daily candles in resumable batches of 40 instruments.
4. Download corporate actions in resumable batches of 40 instruments.
5. Persist successful rows immediately in local SQLite; interrupted batches retain already saved rows.
6. Retry failed historical and corporate-action records separately.
7. Display local instrument, candle, corporate-action and history coverage counts.

## API constraints
- Upstox V3 daily candles permit a maximum one-decade date range per request. The app currently requests 730 calendar days.
- Historical data rate limits are respected conservatively with a one-second pause between instrument requests.
- Upstox market data may be stored locally for the account holder's private use, subject to Upstox API usage policy.
- Empty corporate-action responses are recorded as checked responses, not proof that no corporate action ever occurred.
- Failed and missing records are not fabricated.

## Build
GitHub Actions workflow: `.github/workflows/android-apk.yml`.
