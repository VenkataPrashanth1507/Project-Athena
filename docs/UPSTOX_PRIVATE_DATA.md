# Archived integration note

This document describes a retired broker integration and is retained only as historical project context. It is **not** an installation guide or a description of the active application.

As of 15 December 2026, Project Athena operates in NSE-only mode:
- The active server contains no broker adapter imports, quote functions, candle functions, broker routes or broker-token configuration.
- The active Watchlist and chart use NSE Bhavcopy completed daily candles only.
- NSE CM Market snapshots are delayed informational display data only.
- No broker credentials should be added to Render or GitHub Actions.
- Do not re-enable this legacy integration as part of the NSE-only build.

See [the current NSE-only market-data platform](LIVE_INTRADAY_PLATFORM.md) and [the training-data audit](TRAINING_DATA_AUDIT.md) for the active design and release gates.
