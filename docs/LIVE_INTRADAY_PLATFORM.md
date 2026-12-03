# Athena Live Intraday Platform

## Quote sources

The authenticated `GET /api/live/free-research?limit=10` endpoint reads the latest EOD Radar shortlist and retains only verified NSE main-board EQ Small-/Mid-cap candidates with matching AMFI symbol and ISIN classifications.

Two quote sources are supported:

### NSE CM Market MCP (no broker token)

- Set no quote-provider override; Athena defaults to `ATHENA_QUOTE_PROVIDER=nse_mcp`.
- Athena requests per-symbol quotes only for the verified shortlist and retains source timestamps separately from request-receipt times.
- NSE describes the CM Market MCP feed as approximately 1–3 minutes delayed and informational/educational. It is not a tick stream, an execution feed or a licensed model-training source.
- The MCP quote tools depend on an upstream all-stocks cache. If that cache reports `available:false` or `lastCrawled:"never"`, Athena now fails fast and displays the exact cache state instead of sending repeated requests that cannot return prices.
- This source supplies quote snapshots only. It does not provide verified five-minute OHLCV candles.

### Upstox Market Quote V3 (optional zero-subscription API)

- Set `ATHENA_QUOTE_PROVIDER=upstox_v3` and `UPSTOX_ACCESS_TOKEN` in the Render service Environment page.
- The backend requests verified instrument keys in the form `NSE_EQ|{ISIN}` and checks each returned NSE EQ symbol/instrument identity before displaying any value.
- Upstox's Full Market Quotes V3 endpoint returns a request-time exchange snapshot for up to 500 instruments. Athena uses it for the current verified shortlist; it does not call the API from the browser.
- Upstox currently documents its APIs as free. Its Analytics Token is free, read-only and valid for one year; market-data APIs do not require a registered static IP. An Upstox account is required to generate the token.
- The token is sensitive. Store it only as the Render environment variable `UPSTOX_ACCESS_TOKEN`; never put it in Git, dashboard JSON, browser code or chat.
- This quote path is still a periodic request-time snapshot, not a persistent WebSocket stream. The dashboard requests updates every 60 seconds while the monitor tab is selected and visible.

## Native five-minute candlestick view

The monitor no longer embeds TradingView. It draws its own candlestick/volume chart only from validated provider OHLCV rows returned by the server endpoint `GET /api/intraday/entry?symbol=SYMBOL`.

To enable the native NSE-equity five-minute chart, configure these Render environment variables:

- `ATHENA_INTRADAY_PROVIDER=upstox_v3`
- `UPSTOX_ACCESS_TOKEN` — the same server-side read-only Analytics Token used by the quote adapter.

The server derives the Upstox instrument key from the verified candidate ISIN. The existing ingestion gates remain active: current India-local session date, NSE cash-market hours, five-minute timestamp alignment, OHLCV integrity, duplicate rejection, incomplete-bar removal and no gap filling. The browser receives only validated candle rows, never the token.

When the provider or token is absent, the chart displays an explicit configuration/data-unavailable state. It does not use TradingView, convert a quote snapshot into a candle, forward-fill missing bars or fabricate OHLCV.

The five-minute REST endpoint provides current-day candle snapshots. It is not a tick-by-tick stream. Candle updates are therefore bounded by provider availability and the dashboard refresh cycle.

## Provider configuration matrix

| Environment variable | Default | Upstox configuration |
|---|---|---|
| `ATHENA_QUOTE_PROVIDER` | `nse_mcp` | `upstox_v3` |
| `ATHENA_INTRADAY_PROVIDER` | `disabled` | `upstox_v3` |
| `UPSTOX_ACCESS_TOKEN` | unset | Free read-only Analytics Token |

Both provider flags must be set to `upstox_v3` to use Upstox for quotes and candles. If only quote mode is enabled, prices may appear while the candle panel correctly remains unavailable.

## Data and research boundaries

- NSE CM MCP data is for informational/educational display. Its access does not grant permission to train or fine-tune AI systems/models/algorithms.
- Upstox's API usage policy permits market-data retrieval for the user's own private analysis, subject to its conditions and rate limits. Do not redistribute or use the dashboard as a third-party commercial data product.
- No quote is converted into an OHLCV candle.
- Missing, stale, invalid or mismatched values remain unavailable; the dashboard never forward-fills or fabricates them.
- Quote snapshots and candle data do not independently approve a trade. Intraday entry checks are research heuristics, probabilities are not inferred, and `paperTradeApproval` remains false.
- No live prediction is generated from the NSE MCP quote source. Model training remains separate and subject to the selected provider's data-use permissions.
- The chart and quote display do not provide a persistent market-data WebSocket, execution-grade depth, slippage, order-size impact or trade approval.

## Hosting

The monitor uses the existing Render free web service. The browser polls every 60 seconds while the NSE Market Monitor is selected and the tab is visible. Render Free web services may spin down after 15 minutes without inbound requests; a sleeping service may take time to wake. Render's filesystem is ephemeral, so only transient in-memory quote caching is used.

## Why Dhan is not the default

Dhan's Trading API is free, but its Data API (real-time prices and historical intraday candles) is a paid subscription and requires a static-IP allowlist. Athena's default no-token path therefore remains NSE CM MCP, while the optional no-subscription Upstox Analytics Token path is available to users with an Upstox account.

## References

- [NSE CM Market MCP](https://www.nse.in/nse-mcp) — delayed informational quote snapshots and use restrictions.
- [Upstox Analytics Token](https://upstox.com/developer/api-documentation/analytics-token/) — free, read-only, one-year token.
- [Upstox Full Market Quotes V3](https://upstox.com/developer/api-documentation/get-full-market-quote-v3/) — request-time market quote snapshot.
- [Upstox Intraday Candle Data V3](https://upstox.com/developer/api-documentation/v3/get-intra-day-candle-data/) — current-day OHLCV intervals.
- [Upstox API Usage Policy](https://upstox.com/developer/api-documentation/api-usage-policy/) — private-use conditions and credential handling.
