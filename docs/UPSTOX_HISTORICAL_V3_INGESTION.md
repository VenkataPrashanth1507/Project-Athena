# Upstox Historical Candle V3 ingestion

This collector is a provider adapter, not a permission bypass and not a model-admission switch.

## Operation

1. Supply a point-in-time ISIN universe CSV with at least an `isin` column (an optional `symbol` column is retained for readability).
2. Configure `UPSTOX_ACCESS_TOKEN` as a protected environment secret. Never paste it into chat, commit it, print it, or expose it in workflow logs.
3. Run:

```bash
python scripts/upstox_historical_collector.py \
  --universe-csv /path/to/point-in-time-universe.csv \
  --start 2024-01-01 --end 2026-12-15
```

The collector downloads the official Upstox complete instrument master, maps by ISIN (not ticker alone), requests daily V3 candles in date windows no longer than ten years, validates OHLCV, and writes Parquet plus a provenance manifest under `data/upstox/`. The default one-second request spacing is intentionally conservative.

## Safety and admission

- `data/upstox/` is gitignored. Raw provider data must not be committed to this public repository or uploaded as a public Actions artifact.
- A successful download means only that data was retrieved. It does not prove that account terms permit the intended research/training use. Confirm permitted use under the account's current agreement.
- Upstox V3 response schema does not itself establish corporate-action adjustment. Every row is therefore marked `UNADJUSTED_UNVERIFIED`; do not compute adjusted returns or admit it to training until a separately sourced and validated adjustment layer is applied.
- Missing ISIN mappings, 401/403/429 responses, malformed candles, and empty results fail closed.
- This adapter does not change production predictions, rankings, paper-trading admission, or model weights.

## Current integration boundary

The existing production pipeline remains fail-closed until a point-in-time ISIN universe file, valid token, authorised research-use basis, durable private storage, and corporate-action adjustment evidence are all available. Do not connect raw output directly to the production feature panel.
