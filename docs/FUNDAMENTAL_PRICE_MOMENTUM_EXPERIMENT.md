# Athena Fundamental-to-Price Momentum Experiment

Status: an initial 20-issuer exploratory event-study pilot has been run using official BSE standalone filings and private Upstox daily candles. Results are stored in private Neon and displayed in Athena's authenticated dashboard. This is not a statistically validated or release-ready signal.

## Research question

Do changes and surprises in revenue and operating profitability add out-of-sample predictive value for subsequent small- and mid-cap stock returns beyond price momentum alone?

The objective is incremental, repeatable research value, not a guaranteed return or a "sure-shot" signal.

## Terminology

"EPL" is not a standard financial-statement line item. Keep the following fields distinct:
- Revenue / net sales
- EBIT (earnings before interest and tax)
- EBITDA
- Profit before tax (PBT)
- Profit after tax (PAT) / diluted EPS

Never substitute one for another. Store reported values, units, currency, period end, filing/publication timestamp, source, and whether consolidated or standalone.

## Candidate hypothesis

The leading hypothesis to test is a *fundamental acceleration + price confirmation* pattern:

1. Revenue growth is positive and accelerating on a year-over-year basis.
2. EBIT or EBITDA growth exceeds revenue growth, with operating margin improving. Track PBT and PAT separately as confirmation, not as substitutes for operating profit.
3. Cash conversion is sound: operating cash flow / PAT over a trailing multi-quarter window is positive and not deteriorating materially.
4. The price has not already exhausted the information: require positive but not extreme relative strength, then test both announcement-day confirmation and subsequent continuation.
5. Penalise leverage deterioration, dilution, one-off income, falling margins, and profit growth unsupported by operating cash flow.

The candidate score must be learned or calibrated only on past observations within each training fold. Start with transparent factor ranks and compare against learned models.

## Required point-in-time data

One row per issuer, financial period and public filing event:
- stable ISIN, symbol history and sector
- fiscal period start/end and quarter/year
- publication timestamp (date and time, timezone)
- revenue, EBIT, EBITDA, PBT, PAT, diluted EPS
- operating cash flow, capex, debt, share count / dilution
- consolidated/standalone flag, units, currency
- source URL / provenance and restatement/version timestamp
- consensus estimates and actual surprise only where reliable, timestamped analyst consensus exists

A financial value is usable only after its actual public release timestamp. Never backfill a later restatement into an earlier historical decision.

## Event-study and backtest protocol

- Universe: point-in-time Indian listed small- and mid-cap ordinary equities. Include delisted securities where data permits; do not use today's constituents to define the historical universe.
- Event timestamp: first public filing timestamp, not fiscal quarter end.
- Entry: next tradable session after the filing becomes public. If timestamp/market calendar cannot prove this, exclude the event.
- Outcomes: market- and sector-adjusted returns over +1, +5, +20 and +60 trading sessions; also measure maximum adverse/favourable excursion.
- Compare pre-event windows separately to detect leakage/anticipation: -20 to -1 and -5 to -1.
- Baselines: (A) price momentum only, (B) revenue growth only, (C) EBIT/EBITDA/PBT/PAT growth only, (D) revenue + earnings, (E) fundamentals + price confirmation, (F) full quality-adjusted pattern.
- Use chronological expanding/rolling walk-forward splits by announcement date, issuer grouping where appropriate, and a final untouched locked holdout.
- Deduplicate multiple filings for the same issuer/period; handle earnings restatements, corporate actions, suspensions and stale prices explicitly.
- Evaluate gross and net performance. Net results must include brokerage, STT, exchange charges, GST, stamp duty, SEBI charges, spread, slippage and market impact using conservative assumptions.
- Report top-5 precision/hit rate, average and median excess return, rank IC, drawdown, turnover, tail losses, sector concentration, sample count and confidence intervals. Compare every metric with the price-only baseline.
- Test robustness across market regimes, sectors, market-cap buckets and liquidity buckets. Correct for multiple testing; do not select a pattern from the same holdout used to report it.

## Promotion gates

A candidate pattern is not promoted merely because its average return is positive. Require:
1. Positive incremental net excess return versus the price-only baseline in walk-forward and locked holdout.
2. Consistent effect across multiple chronological folds, not one exceptional quarter.
3. Adequate event count and confidence intervals that exclude a trivial/no-effect result.
4. No material dependence on one sector, one stock, one market regime or one parameter choice.
5. No leakage, restatement look-ahead, survivorship bias or unmodelled execution costs.
6. Stable performance under reasonable parameter perturbations.

If any gate fails, retain it as research-only or reject it. Never call any pattern certain.

## Integration boundary

This is a separate quarterly/event-driven fundamental research module. It must not silently alter Athena's existing Upstox intraday ranker. It can contribute a separately reported fundamental score only after the experiment passes the promotion gates. No live-trading action is authorised. Paper-trading consideration requires a separate approval gate.

## Data dependency

The current Upstox historical-candle price panel provides market prices and turnover, not the complete timestamped financial-statement history required by this experiment. Therefore the design and code can be prepared independently, but a genuine historical result cannot be calculated until a lawful, provenance-backed, point-in-time fundamentals dataset is available. Do not fabricate a result from price-only data.
