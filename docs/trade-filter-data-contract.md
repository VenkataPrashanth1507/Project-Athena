# Athena Trade Filter observation contract

The Trade Filter is a downstream execution-safety layer. It never changes Radar scores or removes a discovery. Production mode is NSE-only and fail-closed.

## Current operating mode

The live Node service returns a not_certified assessment in NSE-only mode. It does not call a broker API, infer executable prices from delayed exchange snapshots, or grant paper-trading eligibility. The available NSE CM Market snapshot is informational and does not supply a complete execution-grade order book and all required trading controls.

The dashboard static Trade Filter reads dashboard/dashboard_data.json and the optional observation file below. Missing execution observations remain unverified; they are never converted into passes.

## Optional observation file

Path: data/tradeability/observations.json

Only ingest observations from a source whose licence expressly permits the intended research and simulation use. Each observation must include a named source, a timezone-aware timestamp, a permission/licence reference, and the fields needed for the same declared reference-order size.

Required evidence includes exact symbol/series/ISIN match against the current verified NSE security master and AMFI classification; halt/restriction state; official circuit/surveillance clearance; bid/ask spread; multi-level depth; market-impact estimate; price-band headroom; opening gap; corporate-action/event-risk clearance; and volatility-aware stop feasibility.

A static JSON field is not proof of a licence. The ingestion process must independently validate source permission. Missing, stale, future-dated or ambiguous fields are unverified, never a pass.

## Initial heuristic thresholds

- Main-board common-equity EQ series only, with verified AMFI Small Cap or Mid Cap classification.
- Tier 1: score at least 70, four evidence families, and 20-session median turnover of at least Rs 5 crore.
- Tier 2: score at least 45, two evidence families, and 20-session median turnover of at least Rs 0.25 crore.
- Spread no more than 0.50%; depth coverage at least 5x the declared reference order; estimated market impact no more than 0.25%.
- Price-band headroom at least 2%; opening gap within +/-3%; circuit unlocked and surveillance clear.
- Stop distance at least 1.5x the 20-session volatility measure and below available price-band headroom.

These are transparent engineering heuristics, not empirically validated cutoffs. They do not allocate paper capital or send orders. A candidate can be paper-eligible only after every required observation and permission check passes.

## Dashboard output

scripts/build_trade_filter.py builds the static NSE research assessment and attaches it to dashboard/dashboard_data.json. In the current live server mode, the dynamic execution assessment remains unavailable and fail-closed until a rights-verified execution-grade NSE feed and all controls are implemented.