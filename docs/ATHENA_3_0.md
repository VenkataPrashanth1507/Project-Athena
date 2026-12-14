# Athena 3.0 — prediction-first research and daily Top-5 focus list

> **Data-provider migration — 4 December 2026:** The current NSE historical archive remains a reference dataset and the previous challenger preflight is still blocked. The future fitted-model training corpus must be built from Upstox private-use historical candles and audited corporate-action data, with point-in-time AMFI / instrument identity. The live Upstox REST quote route is being introduced separately; it does not mean historical ingestion or model training has started. No probabilities or executable suggestions are enabled by this migration alone.

## Current operating state

Athena maintains two separate lanes:

1. **Discovery and research prioritisation:** existing V2/V3/Precision-first rankers surface unusual-mover candidates. The feature branch adds a consensus layer that returns no more than five research-focus names.
2. **Fitted prediction and execution research:** the scikit-learn model challengers and paper-trading calculations are implemented as components, but the fitted-model data panel, corporate-action-adjusted labels, locked holdout and end-to-end paper simulation are not yet release-ready.

The scheduled Daily Equity Setups assistant workflow is separate from the fitted Athena ML model. Its qualitative daily shortlist must not be represented as a statistically calibrated forecast or an instruction to trade.

## Research quality and entry-risk controls (7 December 2026)

The focus pipeline now keeps discovery and entry quality separate. The raw RRF discovery order is `consensusRank`; the entry-aware ordering is `entryOpportunityRank`, driven by `entryOpportunityScore`. The score is computed as the raw RRF score less graduated, additive penalties for completed one-, five- and twenty-session advances, a combined late-extension cluster, abnormal relative volume after a price jump, a weak close location and missing daily context. The combined penalty can reach 100 points and the score floors at zero. The older `riskAdjustedResearchScore` field remains as a backward-compatible alias.

Scoring version 2 is deliberately conservative and transparent, not empirically calibrated: one-session surge penalties range from 10 to 32 points; five-session advance penalties from 6 to 24; twenty-session advance penalties from 6 to 16; the late-extension cluster adds 18; abnormal relative-volume tiers add 12, 16 or 22; a weak close-location adds 12; and missing required fields add 4 each up to 24. These weights are guardrails, not fitted coefficients. The score is not a fitted-model output, expected return, win probability or proof of improved predictive accuracy. It must be validated on chronological point-in-time outcomes before thresholds or weights can be described as calibrated or optimal.

Each focus candidate now reports ranker agreement (not predictive confidence), feature completeness, explicit risk flags, an entry status and an always-false `entryConfirmed` / `paperTradeEligible` field. Missing daily context blocks entry confirmation rather than being silently inferred. Excessive recent returns and anomalous relative-volume/turnover combinations trigger review flags; they do not by themselves delete a discovery. Daily features alone never confirm an intraday entry. NSE quote/depth availability, catalyst/event checks, spread, liquidity, gap risk, stop feasibility and the independent Trade Filter remain separate requirements.

The native NSE Monitor candidate list is sourced from `data/focus/current.json`, cross-checked against `data/shadow/current.json` for an identical session date and validated against the current target session and AMFI symbol/ISIN universe. It no longer consumes the assistant shortlist as its candidate-name source, nor silently falls back to historical Radar rows. A mismatched or stale focus/shadow pair is shown as unavailable instead of being presented as a fresh forecast.

The current-pointer builder regenerates the mutable `data/focus/current.json` from the latest validated shadow snapshot while preserving any existing `data/focus/daily/YYYY-MM-DD.json` archive byte-for-byte. This allows a new schema to be used without mutating historical daily evidence.

These controls improve transparency and prevent several known classes of silent failure. They do not make the current heuristic rankers predictive. The fitted ML model remains blocked until NSE historical data-use rights are evidenced, point-in-time identity is audited, corporate-action-adjusted labels and the complete feature panel are verified, and chronological validation and economic release gates have all passed.

## Daily Top-5 focus list

The feature branch adds:

- scripts/daily_focus_list.py: ordinal rank fusion across V2, V3 and Precision-first.
- scripts/build_daily_focus_list.py: writes data/focus/current.json and an immutable data/focus/daily/YYYY-MM-DD.json archive.
- tests/test_daily_focus_list.py: fusion, identity, eligibility, no-padding, immutability and repeat-run tests.

The fusion uses equal-weight Reciprocal Rank Fusion:

RRF_i = sum over rankers m of 1 / (60 + rank(i,m)).

where rank(i,m) is security i's ordinal rank in ranker m. The displayed 0–100 consensus score is the RRF value normalised to the maximum possible score for three rankers. It is a ranking score—not a probability, expected return or accuracy estimate.

The focus list fails closed unless the security has a valid NSE ISIN, is AMFI Small Cap or Mid Cap, and is main-board EQ. A candidate must appear in at least two rankers and have at least two evidence families. At most five names are returned; the list is not padded. High/Medium predictive-confidence labels are not used; the output says Not predictive and reports descriptive ranker agreement. The three rankers share underlying features and are not statistically independent votes.

A focus-list candidate is not thereby tradeable. Trade Filter remains a separate fail-closed assessment. Missing spread, depth, price-band, surveillance, gap or stop data cannot be inferred from daily OHLCV. The consensus output includes no generated return, probability or execution permission.

## Historical data foundation and remaining integrity gaps

The repository contains 504 verified NSE cash-market sessions through 30 November 2026 and five archived AMFI half-year classification snapshots from June 2024 through June 2026. This is useful research infrastructure, but does not by itself create a leakage-safe, corporate-action-adjusted ML dataset.

Known gaps:
- Historical prices and returns use unadjusted bhavcopy close data. Splits, bonuses, rights and other corporate actions can distort multi-session features and labels.
- Monthly newly listed stocks and historical symbol/ISIN changes still require complete point-in-time handling.
- The feature panel consumed by scripts/indian_prediction_model.py is not yet generated by a verified end-to-end data pipeline.
- Catalyst sources, sector/industry mapping, licensed intraday and order-book data are incomplete or unavailable.
- NSE CM Market snapshots are for permitted personal informational research; they must not be persisted or used for AI training without explicit rights.

## Model evaluation contract

The ML challenger layer compares Ridge, Extra Trees, Random Forest and Histogram Gradient Boosting against previous-session momentum, five-session momentum, relative-volume surprise and 20-session breakout. It uses expanding chronological walk-forward splits with an embargo. Features must only contain information available at the forecast cutoff.

Metrics:
- Top-K overlap rate: overlap between the predicted Top-K and realised Top-K.
- NDCG@K: discounted ranking quality using positive realised forward return as gain.
- Spearman rank IC.
- Mean selected forward return before costs.
- Positive, above-3% and above-5% selected hit rates.

Gross baseline superiority is only a research screen, not a profitability release test. Transaction costs, taxes, spread, slippage, market impact, gaps and realistic paper fills must be modelled before an economic claim can be made. Eligibility booleans are parsed strictly; unknown text is false, never implicitly true.

## Paper-trading policy

The existing paper-only primitives use INR 6,000 starting capital, a maximum planned risk budget of INR 120 (2% of starting capital), balanced selection, and allowed 1/2/3/5-session horizons. Whole-share sizing respects cash and remaining planned stop-risk budget. This is not a guaranteed maximum loss: gaps, halts, locked circuits and slippage can exceed the planned stop.

The sizing and P&L primitives are not yet a complete persistent end-to-end portfolio backtest or broker integration. No broker/order execution is included or intended in this research release.

## Release gates before fitted forecasts or probabilities

- Audited point-in-time AMFI memberships and historical symbol/ISIN mapping.
- Verified corporate-action-adjusted historical prices and forward targets.
- Complete leakage-safe features generated from permitted sources.
- At least 60 chronological out-of-sample sessions after warm-up, purging and embargo.
- Candidate ranking beats the strongest simple baseline on a locked chronological holdout.
- Net performance remains positive after realistic Indian transaction costs and execution assumptions across multiple market regimes.
- Separate calibration and calibration-drift checks before any probabilities are displayed.
- Independent tradeability assessment; no promotion based solely on a ranking score.

A green test suite proves that code paths behave as specified on tested inputs. It does not prove that a model predicts winners or that a strategy is profitable.