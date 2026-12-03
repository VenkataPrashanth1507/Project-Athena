# Athena Live Intraday Platform

## Zero-budget operating mode

The default deployment uses the official NSE CM Market MCP as a display-only information source. No Dhan or Upstox market-data subscription, API token or static outbound IP is required.

The authenticated `GET /api/live/free-research?limit=10` endpoint:

1. Reads the latest end-of-day Radar list and its security metadata.
2. Retains only NSE main-board EQ common equities in the AMFI Small/Mid-cap classes where the symbol and ISIN category maps agree.
3. Calls the per-symbol NSE quote endpoint only for the shortlisted verified candidates, with bounded concurrency and a 45-second server cache. The full-universe 36-prefix scan remains reserved for the existing CM Market research tab.
4. Counts a quote as received only when its LTP is a finite positive number. Returns source timestamps where supplied and leaves missing fields null. It does not calculate a live signal, expected return, probability or trade decision from NSE MCP values.

NSE publishes CM Market MCP data with approximately 1–3 minutes of delay. The feed has no tick-by-tick or order-book data. The upstream cache can be empty or unavailable outside market hours; missing prices/timestamps remain null.

**Permitted-use boundary:** NSE describes MCP data as informational and educational, not for real-time trading, commercial products or AI/model/algorithm training/fine-tuning. Athena's implementation treats it as display-only and does not feed it into a prediction or training pipeline. This private dashboard must not be marketed or redistributed as an NSE real-time trading product.

## Candlestick view

The Zero Budget Monitor embeds the TradingView Advanced Chart widget for the selected NSE symbol at a five-minute interval. TradingView's free embedded NSE widget data is delayed by approximately 15 minutes. It is a separate visual source and does not supply data to Athena's model, signals or training logic. Symbol coverage depends on TradingView.

## Hosting

The monitor uses the existing Render free web service and the authenticated server routes. Render free web services can spin down after 15 minutes without inbound requests; while the dashboard is open it polls every 60 seconds. Render free filesystems are ephemeral, so this mode does not rely on local files for persistent quote storage.

## Dhan / Upstox are not configured

Dhan's Trading API is free but its Data API (market quotes, real-time WebSocket and historical intraday candles) is a paid subscription; Dhan also mandates static-IP allowlisting. Upstox V3 remains an optional authorised provider route in the existing backend but is not needed for zero-budget mode. The paid-provider intraday entry tab is not injected in the zero-budget deployment.

## Higher-quality live feed roadmap

A true tick/stream-driven 5-minute candle service and model-driven intraday predictions require an authorised market-data source whose licence permits those uses, a stable backend and independent historical validation. Do not use NSE MCP data for training or live trading. Do not present the free TradingView chart as a real-time feed.
