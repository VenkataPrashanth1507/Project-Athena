# Athena Trade Filter — Upstox-only data contract

## Operating mode

The active system uses Upstox private data only. Historical OHLCV comes from Upstox Historical Candle V3 and request-time quote snapshots come from Upstox Full Market Quotes V3. AMFI is classification metadata; it is not a market-data source.

## Required execution evidence

A rank-only research candidate is not paper-trade eligible. The Trade Filter must require fresh timestamped and authorised execution observations, a declared reference order size, verified two-sided spread and depth, a market-impact estimate, instrument/halt/restriction status, official price-band headroom, opening-gap controls, circuit/surveillance status, event-risk checks and a feasible volatility-aware stop.

A quote snapshot alone does not certify all these fields. Missing observations remain unverified and cannot become passes. Until the full contract is satisfied, paper-trade eligibility remains false.

## Data handling

Upstox data and the resulting five-name candidate list are private account-holder data. Keep them in Neon and authenticated dashboard responses. Do not commit raw data, quotes, reports or credentials to the public repository or redistribute them.
