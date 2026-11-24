# Athena live-dashboard data contract

The dashboard polls a server-side endpoint at `/api/live/snapshot` every 15 seconds.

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
