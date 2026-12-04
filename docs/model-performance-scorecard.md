# Athena daily model performance scorecard

## Daily schedule and hand-off

The main NSE research workflow is scheduled for 19:00 Asia/Kolkata on trading weekdays. It verifies the NSE archive, refreshes the dashboard and audit panel, and writes the current daily V2/V3/Precision-first shadow ranking snapshot. The shadow-ranking workflow persists that frozen session snapshot. The independent **Athena Daily Model Performance Scorecard** workflow starts after the shadow-ranking workflow completes successfully.

The scorecard is therefore generated after the forecast is frozen; it does not race the market-data collection job. It updates `data/performance/current.json`, `data/performance/scorecard.csv`, the per-forecast-date reports under `data/performance/daily/`, and `dashboard/model_performance.json`.

## What is evaluated

For each frozen forecast date, the evaluator records the Top 5, Top 10, Top 15 and Top 20 for:

- V2 discovery ensemble
- V3 feature-percentile ranker
- Precision-first ranker
- Mean-rank consensus
- RRF corroborated Top-5 focus list (Top-5 only; no padding to 10/15/20)

It evaluates subsequent NSE exchange-session closes at +1, +5, +10 and +20 sessions. A forecast generated after the close on session D is first evaluated against the close of the next verified NSE session. The same-session move is never treated as a forecast result.

Metrics include candidate coverage, mean and median return, positive/negative outcome rate, best/worst candidate return, excess versus the forecast-date point-in-time Small/Mid EQ equal-weight mean, and precision/recall for capturing the actual Top-K performers in that universe. The report preserves candidate-level outcomes and case studies even when a candidate is outside the selected Top-K.

## Identity and point-in-time eligibility

NSE Full Bhavcopy does not contain ISIN. The historical audit panel now joins each `DATE/SYMBOL` row to the AMFI snapshot whose conservative validity interval covers that exchange date. Only exact, unique symbol-to-ISIN matches are assigned. Ambiguous symbols, absent symbols, non-EQ instruments, Large Cap rows and conservative transition-gap dates remain ineligible. No current symbol/category snapshot is applied retrospectively.

The source AMFI XLSX hashes and normalized snapshot manifests are verified before the join. NSE raw archive SHA-256 hashes and byte counts are also checked before model outcomes are calculated.

## Important limitations

- Athena's current V2/V3/Precision-first outputs are ranking heuristics, not predicted returns or calibrated probabilities. The scorecard tests their ranking selections; it does not turn their scores into a probability.
- Scorecard price returns are raw NSE close-to-close returns and are not adjusted for splits, bonus issues, rights issues or cash dividends. A corporate-action adjustment layer remains required before describing these returns as total-return performance or using them as training labels.
- The NSE outcome panel is public NSE research data. It is separate from the private-use Upstox data source required by Athena's model-training gate. It cannot be relabelled as Upstox data.
- The existing Training Data Gate remains fail-closed until adjusted labels, complete model features, verified Upstox provenance and rights, and the remaining release checks are satisfied.
- Forecast archives are initially short. Small sample sizes and pending horizons must be shown, not hidden. No model should be promoted from a few sessions.

## Live quote refresh

The Live Monitor polls the protected Upstox Full Market Quote REST endpoint once per minute while the dashboard is open. The API token stays server-side. The live quote overlay shows the frozen Athena rank score alongside LTP, daily move, spread, depth and freshness. It does **not** refit the model or regenerate its daily ranking every minute. Rankings remain pinned to the completed exchange-session snapshot so evaluation is reproducible.

The candlestick panel uses daily NSE Bhavcopy bars. **Per day** isolates a single daily candle and its pattern readout, with previous/next session navigation; it does not imply intraday one-minute candles.

## 4 December 2026: Ola Electric case study

The 4 December frozen V2 ranking included OLA Electric (INE0LXG01040) at rank 25, while V3 and Precision-first did not publish it in their top-50 lists. It was therefore outside the evaluated Top 5/10/15/20 selections and absent from the corroborated RRF Top-5. The daily scorecard tracks its future session returns separately as a case study without treating it as a selected Top-K result.

Athena's verified NSE Full Bhavcopy dashboard snapshot records a 34.11 close, +18.27% daily return, 716,513,119 shares, and 16.97× relative volume for the session. The scorecard will evaluate later-session returns only after those later NSE sessions are available.
