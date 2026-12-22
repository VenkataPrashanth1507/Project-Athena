# Athena Upstox-only training-data audit

## Active source contract

Upstox is the only market-data provider. Historical OHLCV comes from Upstox Historical Candle V3, live quote snapshots from Upstox Full Market Quotes V3, corporate-action events from the Upstox Fundamentals API, and instrument identity from the Upstox instrument master. AMFI Small/Mid-cap snapshots are used only for point-in-time classification by ISIN. The cash-equity calendar is used only to identify scheduled sessions; it never supplies prices, volumes, quotes, corporate-action events or security-master mappings.

Raw Upstox payloads and normalized market data remain in the authenticated private Neon corpus. They must never be committed to Git or exposed through public endpoints.

## Corporate-action ledger

Upstox corporate-action responses provide event terms and relevant dates, but a successful response, an empty event array or an event count is not proof that the entire historical period is covered. The published endpoint documentation does not specify a complete historical coverage window.

The evidence ledger accepts only two Upstox evidence families:
- `upstox_fundamentals_api`: event identity, type, effective date and normalized terms.
- `upstox_historical_candle_v3`: the corresponding instrument/session candle sequence used to reconcile event timing and price/share-basis behavior.

Coverage is accepted only when both evidence families are present, the ledger spans the complete panel window and every panel ISIN, every event has both source references, ratio semantics are normalized where applicable, and no event is duplicated or ambiguous. A missing file, incomplete date range, failed request, missing ISIN, unverified ratio or unresolved event keeps the ledger blocked. Raw OHLCV is preserved; adjustments are applied only when every coverage and event decision passes.

## Complete per-ISIN sessions and forward labels

The research panel is built on each instrument's complete Upstox candle sequence before point-in-time AMFI row filtering. A cash-equity calendar is used strictly to construct the expected session sequence, including explicitly scheduled special sessions. Unscheduled candle rows are audited and excluded. Duplicate ISIN/session keys or a missing expected session inside an instrument's observed history block panel admission.

The three next-session labels remain separate and are calculated only when the next observed candle equals the immediately following scheduled session:

- `FWD1_CLOSE_TO_CLOSE`: next-session close / current-session close - 1. This is the next-session unusual-gainer target.
- `FWD1_OPEN_TO_CLOSE`: next-session close / next-session open - 1. This is the next-open entry-return target.
- `FWD1_OPEN_GAP`: next-session open / current-session close - 1. This is an overnight-gap diagnostic.

They are calculated before point-in-time AMFI filtering and never substituted for one another.

## Strict admission gate

Training remains closed unless all of the following pass:
1. Corpus status is `complete`.
2. Every universe ISIN has an exact Upstox instrument match: matched instruments equal universe instruments.
3. Every matched instrument has a complete history: processed equals matched, missing equals zero and historyless instruments equal zero.
4. Candle and corporate-action API errors are zero, with no unresolved instrument failure codes.
5. Stored history starts no later than the requested backfill date and reaches a verified latest session.
6. Private-use data rights are explicitly confirmed.
7. The per-ISIN scheduled session sequence is complete with no missing or duplicate sessions.
8. The Upstox-only corporate-action ledger covers the entire panel window and all panel ISINs, and every adjustment decision is verified.
9. Chronological walk-forward and locked-holdout requirements pass before any predictive or release claim.

A passing code-check workflow is evidence of software correctness only. It is not proof that the private corpus is complete or that the model is predictive.

## Known external blockers

The Upstox corporate-actions endpoint documentation does not publish a complete historical coverage window. Until the ledger can demonstrate complete per-ISIN and date coverage from Upstox evidence, adjusted-return validation and ML admission remain blocked. Neon quota and archived-branch failures also prevent production ingestion and database-backed validation; these must be resolved in the production Neon project before new data can be certified.
