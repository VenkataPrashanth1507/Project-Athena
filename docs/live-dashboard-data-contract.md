# Athena live-dashboard data contract

The hosted dashboard polls its same-origin server endpoint at `/api/live/snapshot` every 60 seconds. The backend calls NSE's official CM Market MCP `nse_get_market_movers` tool. The feed is delayed (NSE describes it as approximately 1–3 minutes) and the mover cache can refresh less frequently; it is not tick-by-tick data.

Expected JSON shape:

```json
{
  "status": "connected",
  "connected": true,
  "source": "Provider name",
  "feedMode": "live",
  "asOf": "2026-11-25T09:30:05+05:30",
  "quotes": [
    {
      "symbol": "EXAMPLE",
      "marketCapClass": "Small Cap",
      "last": 123.45,
      "changePct": 2.4,
      "volume": 123456,
      "turnoverCr": 4.5,
      "high": 124.0,
      "timestamp": "2026-11-25T09:30:05+05:30"
    }
  ]
}
```

The endpoint must:
- Use an authorised market-data source and comply with the provider and exchange licence.
- Keep provider credentials server-side.
- Filter to the AMFI Small Cap and Mid Cap universe before returning quote rows.
- Mark live versus delayed mode explicitly and provide each quote's timestamp.
- Return a disconnected/error status rather than stale or synthetic prices.
- Avoid persisting or using licensed data for model training until the provider confirms that use in writing.

The dashboard is currently delivered as a GitHub Actions artifact. This file defines the contract only; it does not itself provide a persistent server or connect a feed. A persistent host and provider credentials are required to activate continuous quote updates.

## Assistant forecast file

The daily 08:00 ChatGPT automation may publish `data/suggestions/current.json`. Its recommended structure is:

```json
{
  "source": "Daily Equity Setups assistant forecast",
  "forecastDate": "2026-11-25",
  "batchId": "ATHENA-YYYYMMDD-HHMMSS",
  "publishedAt": "2026-11-25T08:00:00+05:30",
  "dataCutoff": "2026-11-25T07:55:00+05:30",
  "noQualifyingCandidates": false,
  "message": "Short forecast summary",
  "candidates": [
    {
      "rank": 1,
      "symbol": "NSE_SYMBOL",
      "series": "EQ",
      "marketCapClass": "Small Cap",
      "predictedReturnPct": null,
      "predictedClosePrice": null,
      "probTop10Pct": null,
      "probTop20Pct": null,
      "radarScore": null,
      "tradeabilityStatus": "research_only",
      "rationale": ["Evidence and reasons"],
      "riskFlags": ["Risk notes"]
    }
  ]
}
```

The builder checks every candidate against AMFI's current classification. It excludes Large-cap, unclassified, or mismatched names. Null probabilities remain null; no probability is inferred from a heuristic score.


## Current NSE implementation

- Source endpoint: `https://mcp.nseindia.in/cmmkt/mcp` using the documented streamable HTTP MCP transport.
- Tool: `nse_get_market_movers`, up to 50 gainers and 50 losers per request.
- The backend filters each row against `dashboard/market_cap_universe.json`, generated from the latest AMFI categorisation workbook. Only AMFI Small Cap and Mid Cap are retained, and SME platform series are excluded.
- The browser never contacts the NSE MCP endpoint directly. The server holds a short-lived in-memory cache and exposes the normalized snapshot through `/api/live/snapshot`.
- No live quote is written to the repository, persistent database or training corpus. The NSE MCP terms do not grant commercial use or model-training/fine-tuning rights. Use it only for the private owner's personal informational view.
- The Render service requires `ATHENA_DASHBOARD_PASSWORD`. Static dashboard files and the snapshot API use HTTP Basic Authentication; `/health` exposes only a minimal service-health response.
