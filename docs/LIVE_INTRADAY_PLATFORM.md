# Athena Market Data Platform — NSE-only

> **Current operating mode — 15 December 2026:** The active server uses NSE CM Market MCP for delayed informational snapshots and NSE Bhavcopy MCP for completed daily OHLCV. Broker adapters, broker credentials, minute candles and broker-dependent Watchlist routes have been removed from the active runtime.

## Data paths

### NSE CM Market MCP

- `GET /api/live/snapshot` provides delayed gainers/losers after AMFI Small-/Mid-cap filtering.
- `GET /api/cm-market/snapshot` provides an NSE CM Market informational snapshot, with universe coverage, indices, movers and provider freshness metadata.
- Provider source timestamps and Athena receipt timestamps are kept separately. A successful request only proves that the provider returned a response; it does not prove tick freshness or execution readiness.
- These values are not converted into OHLCV bars, persisted as the historical training corpus, or used to approve an entry.

### Upstox Historical Candle V3

- `GET /api/upstox/daily-history?symbol=SYMBOL` returns stored daily OHLCV for a verified Small/Mid EQ ISIN from the private Upstox corpus.
- The dashboard reads Upstox Historical Candle V3 candles and Upstox Fundamentals corporate-action events from Neon. It never labels provider-returned events as a complete historical ledger.
- The chart and Watchlist use completed daily bars only. Intraday 1-, 2-, 3-, 5-, 10-, 15- and 30-minute candles are not available in the active NSE-only runtime.
- Raw Upstox history is not automatically treated as corporate-action-adjusted training data.

## Watchlist

- Search is restricted to Athena's verified NSE Small-/Mid-cap Radar universe.
- Saved instruments are analysed with completed NSE daily candles. The Watchlist does not request broker quotes or construct synthetic candles from delayed LTP snapshots.
- Performance summaries, technical indicators and candle-pattern annotations are descriptive historical observations, not expected returns or calibrated predictions.
- Missing or stale history is shown as unavailable; the UI must not silently substitute an older or unrelated price.

## Trade Filter

The Trade Filter is fail-closed. Daily OHLCV and delayed informational snapshots do not provide an execution-grade bid/ask book, order-book depth, market-impact estimates, verified price-band headroom, or all current surveillance restrictions. No paper-trade candidate is admitted from these fields alone.

## Training and data-use boundary

NSE MCP access is intended for informational/educational display. Access does not itself grant permission to train or fine-tune models or to use the data for virtual trading or simulation. Athena therefore keeps MCP snapshots in the display path only.

The historical NSE panel remains blocked from model training until the intended data use is supported by a compatible written agreement and the data-quality gates are satisfied. Required technical evidence includes complete corporate-action adjustment coverage, certified historical symbol/ISIN identity and point-in-time market-cap membership, valid forward labels, and chronological walk-forward evaluation.

## Freshness and automation

The workflow `.github/workflows/athena-nse-only-refresh.yml` runs a daily archive-freshness check at 20:00 Asia/Kolkata. It compares the latest verified session with the official NSE trading calendar, including listed special sessions and closures. When the archive is stale or future-dated, the workflow stops before dashboard/ranking publication and uploads a diagnostic-only artifact.

This schedule is a freshness guard, not a data collector. It deliberately does not scrape NSE pages or use undocumented endpoints. A new historical session must be supplied through an authorised import path before the dashboard can be rebuilt for that session.

## Deployment

The Render service requires the dashboard password and database settings only. It does not require a broker access token. The server exposes authenticated research routes and read-only health diagnostics; it is not a trading or execution service.
