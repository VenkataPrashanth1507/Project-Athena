# Athena Trade Filter observation contract

The Trade Filter is a downstream execution-safety layer. It must never alter the Radar score/rank or remove a discovery. A rejection is recorded as research-only/untradeable with explicit missing or failed controls.

## Optional observation file

Path: `data/tradeability/observations.json`

The file is optional. If absent, every discovery remains visible and fails closed as research-only (or untradeable for an ineligible instrument). Never fill missing values from daily OHLCV.

Example:

```json
{
  "source": "Licensed market-data provider / official exchange feed",
  "observations": {
    "EXAMPLE:EQ": {
      "source": "Licensed market-data provider",
      "sourceAuthorised": true,
      "sourceLicenseReference": "Reference to the applicable licence/permission",
      "asOf": "2026-12-01T09:20:00+05:30",
      "referenceOrderSize": "Provider-defined standard paper-order unit; disclose units and notional in provider metadata",
      "instrumentVerified": true,
      "corporateActionClear": true,
      "halted": false,
      "restricted": false,
      "spreadPct": 0.18,
      "depthCoverageMultiple": 6.2,
      "marketImpactPct": 0.12,
      "priceBandHeadroomPct": 4.5,
      "openingGapPct": 0.8,
      "circuitLocked": false,
      "surveillanceClear": true,
      "stopDistancePct": 2.8,
      "volatility20Pct": 1.4
    }
  }
}
```

The example values are illustrative only, not live data or recommended thresholds. The reference order-size field must identify the provider-defined sizing basis used to calculate depth coverage and market impact; do not infer or silently choose a rupee allocation.

## Initial transparent checks

- Observation source and timestamp must be present; source authorisation must be explicitly attested by the trusted ingestion adapter and include a licence/permission reference; the static file itself does not cryptographically prove a licence.
- The candidate must match the exact symbol/series/ISIN and asset-class row in the full Radar export, which is built from the official NSE security master and AMFI ISIN classification. A syntactically valid ISIN is not identity verification.
- Each control is tri-state: `pass` means evidence verified; `fail` means a known violation; `unverified` means evidence is missing or ambiguous. Missing observations must never hide a deterministic identity, category or series failure.
- Corporate-action/event-risk clearance must be explicitly confirmed.
- Observation timestamp must be timezone-aware, not in the future and no older than 15 minutes. The Upstox live adapter also requires a fresh quote, recent last trade and two-sided book; a fresh HTTP response alone is insufficient.
- An absent source-authorisation attestation, instrument halt/restriction status, circuit/surveillance status or corporate-action clearance is unverified, not a pass.
- Instrument must be verified, not halted and not restricted.
- Only AMFI Small Cap/Mid Cap, main-board common-equity EQ series can pass.
- Tier 1 initial heuristic: score ≥70, at least four independent evidence families and trailing 20-session median turnover ≥₹5 crore.
- Tier 2 initial heuristic: score ≥45, at least two independent evidence families and trailing 20-session median turnover ≥₹0.25 crore.
- Initial execution checks: spread ≤0.50%; depth coverage ≥5× declared reference paper-order size; market impact ≤0.25%; price-band headroom ≥2%; opening gap within ±3%; circuit unlocked; official surveillance clear.
- A volatility-aware stop requires stop distance ≥1.5× the 20-session volatility measure and below the available price-band headroom.

These are engineering starting points, not empirically optimised or validated cutoffs. The reference order-size basis must be declared by the observation provider; the system does not invent a rupee allocation. A paper candidate is conditional only and never sends an order.

## Live runtime assessment

The authenticated Node service exposes `GET /api/trade-filter/snapshot`. It joins the 50 discovery suggestions to a fresh Upstox quote snapshot and to the exact security-master-derived Radar identity. It returns the same independent controls and explicit feed health; it does not write live quotes into GitHub or a static artifact.

Two optional Render environment settings control checks that must not be guessed:

- `UPSTOX_PRIVATE_DATA_RIGHTS_CONFIRMED=true` is an explicit operator acknowledgement that the private account-holder use remains within the provider's current policy. Without it, source authorisation is unverified.
- `ATHENA_PAPER_ORDER_NOTIONAL_INR` declares the reference paper-order notional used for top-five depth coverage and a conservative top-five book-sweep impact estimate. Without a positive value, depth coverage and impact remain unverified. This is a sizing reference only; it does not change paper capital or place orders.

The adapter derives spread, top-five depth, band headroom and opening gap only when source values support them. It does not infer trading halts, surveillance status, corporate-action clearance or volatility-aware stop feasibility from a quote. These remain unverified until connected to authoritative sources.

## Dashboard output

`scripts/build_trade_filter.py` consumes the Radar discoveries and optional observation file, writes the `tradeFilter` object into `dashboard/dashboard_data.json`, updates the embedded HTML payload, and loads `dashboard/trade_filter.js`. The report preserves every input discovery and exposes each check as pass, fail or unverified.

The GitHub Actions dashboard workflow runs this step and its unit tests after the core dashboard build.
