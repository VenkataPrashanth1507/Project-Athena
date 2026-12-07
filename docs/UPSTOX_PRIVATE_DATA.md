# Upstox private market-data integration

## Purpose and rights boundary

Upstox is the primary provider for Athena's private live market-data monitor and, after the historical-ingestion and validation gates are completed, for Athena's private backtesting and ML research.

The Upstox Analytics Token is read-only. It cannot place, modify or cancel orders. Store it only as a server-side secret named `UPSTOX_ANALYTICS_TOKEN`. Never commit it, place it in browser JavaScript, add it to a dashboard payload, paste it into an issue, or send it in chat.

Upstox's current API Usage Policy permits private-use retrieval, storage, backtesting and ML research on the account holder's own data. It does not permit displaying or redistributing Upstox market data to other users. The password-protected Athena dashboard is therefore for the account holder's private use only; do not share the Upstox-connected dashboard or its credentials with friends, customers or other users. A third-party display requires the appropriate exchange-authorised market-data vendor / permission.

## Live quote architecture

- Provider: Upstox Full Market Quote API v2, requested server-side.
- Instrument identity: `NSE_EQ|<ISIN>`, after a strict cross-check between the current Radar row, AMFI Small/Mid-cap symbol map and AMFI ISIN map.
- Eligible universe: main-board common equity, series EQ, AMFI Small Cap or Mid Cap only. Large Cap, SME, BZ, BE and unclassified rows are excluded.
- Request batch: up to 500 instruments per quote request; the current eligible universe is fetched in sequentially indexed 500-key partitions with bounded parallelism.
- The dashboard's existing `GET /api/live/snapshot` route returns normalized quotes. The Analytics Token remains on the server and the browser receives only the quote fields permitted for private use.
- Server snapshot cache: 60 seconds. Dashboard polling: 60 seconds. The endpoint reports provider timestamp, request receipt time, batch coverage, stale/missing timestamps, top-five bid/ask depth and spread.
- A quote is marked market-data-usable only if last price is positive, its last-trade timestamp is no older than 120 seconds (and not materially in the future), and a valid two-sided top-of-book is present. This is a data-quality observation only; it is not an executable-trade approval.
- Failed batches are returned as partial/unavailable. No NSE, stale or historical price is substituted as a fallback. Missing quote rows stay missing.

The REST quote endpoint is a request-time exchange snapshot, not a continuous WebSocket stream. It is suitable for an initial live monitor and for confirming a candidate's current quote/depth. A later WebSocket V3 implementation may reduce latency and improve continuous coverage, but it must preserve source timestamps, reconnect handling and the same fail-closed checks.

## Upstox Analytics Token setup

1. Sign in to Upstox and open Developer Apps.
2. Open the Analytics section and generate the read-only Analytics Token.
3. In the Render service's Environment settings, add `UPSTOX_ANALYTICS_TOKEN` and paste the token there as a secret.
4. Redeploy the service. The token must never be added to this repository or shared in the chat.
5. Analytics Tokens expire after one year. Rotate the Render secret when renewed.

The GitHub workflow must not be given this token unless a separate private historical-data ingestion job needs it. Prefer a dedicated least-privilege secret and avoid sending it to logs or build artifacts.

## Historical training-data migration — sample validated, full bootstrap queued

The manual workflow `.github/workflows/upstox-historical-bootstrap.yml` collects daily Upstox candles V3 and ISIN-keyed corporate actions from the AMFI point-in-time Small/Mid-cap ISIN union. It uses the current Upstox NSE BOD instrument file where available and falls back to the documented `NSE_EQ|<ISIN>` key for historical ISINs; unresolved instruments are reported, never silently omitted.

1. The GitHub Actions secret `UPSTOX_ANALYTICS_TOKEN` is configured and the bounded 10-ISIN sample successfully retrieved 10/10 candle responses and 10/10 corporate-action responses.
2. The sample's separate unmapped-ISIN diagnostic confirmed that some historical ISINs have no usable Upstox NSE instrument key. These are not silently replaced with NSE prices.
3. The full run is rate-limited to about one request per second, below the documented 2,000 requests / 30-minute allowance. Several thousand ISINs plus corporate actions can take hours.
4. Full-mode candles are stored as year-partitioned Parquet shards under `data/upstox/candles/year=YYYY/` to avoid oversized single files. The workflow accepts `complete` or `complete_with_exclusions` only when resolved candle coverage is at least 90%, there are no candle API errors, and every selected ISIN has a successful corporate-action response. Unresolved historical ISINs are explicitly listed and excluded.
5. A successful corpus download still sets `training_ready=false`. The new `build_upstox_training_panel.py` verifies source hashes, joins point-in-time AMFI membership, filters NSE series EQ, adjusts supported split/bonus/dividend/rights events, excludes instruments with unresolved actions, and creates adjusted forward labels. The challenger then runs only against this Upstox-derived panel.

The historical NSE archive remains a separate exchange-record diagnostic. It is not used as a price or feature substitute in the Upstox training panel.


The live quote integration does not by itself build a training corpus. The next ingestion phase must use Upstox Historical Candle V3 plus instrument-master and corporate-action endpoints, with an auditable per-source manifest.

Before a row is admitted to training:
- retain the provider-normalized OHLCV / corporate-action records, retrieval timestamps, source manifest and per-file hashes under private storage;
- use Upstox's stable instrument key and ISIN crosswalk, not ticker text alone;
- audit exchange calendar, missing candles, duplicate sessions, symbol/ISIN changes, new listings and delistings;
- construct and validate split / bonus / rights adjustments and corporate-action-adjusted forward labels; do not assume candle OHLC is already adjusted;
- preserve point-in-time AMFI Small/Mid-cap membership. Today's classification must never be applied retrospectively;
- retain source timestamps and publication / availability dates to prevent look-ahead leakage;
- keep the current NSE archive as an exchange-record reference only unless a separate licence permits another use. Do not mix NSE MCP display-only fields into an Upstox ML dataset.

Historical ingestion and model training remain disabled until instrument identity, point-in-time universe membership, adjustment factors, target construction and coverage checks pass. The prior Athena preflight blockers (valid ISINs and verified `FWD1_OPEN_TO_CLOSE` (with `FWD1_ADJ` retained as a close-to-close diagnostic)) must be resolved from the new source. A successful download is not proof of model readiness.

## Calibration and executable-trade release gates

Do not show probabilities until the fitted model beats simple momentum / breakout / volume baselines on an untouched chronological holdout and passes independent calibration checks. Validation must be walk-forward and purged/embargoed; random train/test splits are prohibited for this time series.

Report ranking quality (Precision@K, Recall@K, NDCG and rank IC), probability quality (Brier score, log loss, reliability / expected calibration error), left-tail risk, regime stability and net performance after realistic Indian transaction costs and slippage. Calibrate only on validation data; use the final holdout once.

The executable paper-trade gate is independent of model rank. It requires fresh source timestamps, verified EQ/ISIN identity, two-sided depth, spread within the existing Trade Filter limit, order-size depth coverage, impact estimate, official circuit/price-band and surveillance status, catalyst/corporate-action clearance, opening-gap check, volatility-aware invalidation and net reward/risk after costs. If any required field is missing, output no executable setup.

No broker orders or unattended order placement are implemented by this integration.
