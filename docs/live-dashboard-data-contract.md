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
