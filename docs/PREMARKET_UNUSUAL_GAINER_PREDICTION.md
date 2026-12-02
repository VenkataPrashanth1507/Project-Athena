# Pre-Market Unusual-Gainer Prediction — Design and Release Gates

## Objective

Predict, **before the NSE cash session opens**, which eligible NSE Small-cap and Mid-cap main-board common equities are most likely to become unusually large percentage gainers during that same session. The primary ranking targets are the session's Top-10 and Top-20 percentage gainers. Secondary targets are positive close, >3% close-to-close gain, >5% close-to-close gain, and intraday continuation versus reversal.

This is a prediction task, not a live-gainer screen. A stock's post-open percentage move, VWAP, opening range, intraday volume, order flow or later announcement must never enter the frozen pre-market forecast.

## Forecast contract

- **Forecast date:** target NSE trading session.
- **Information cutoff:** 08:00 Asia/Kolkata on the target session (or an explicitly versioned earlier cutoff).
- **Allowed information:** latest completed NSE session data; corporate actions and point-in-time security master / AMFI category known by cutoff; company/exchange announcements published by cutoff; timestamped overnight macro/global information published by cutoff.
- **Forbidden in the frozen forecast:** target-session pre-open auction data (not available at 08:00), opening prices, intraday prices/volume, VWAP, order-book changes, or any information published after cutoff.
- **Publication:** immutable forecast with generated timestamp, cutoff, target session, source timestamps, eligible universe size, excluded/unclassified count, model/version, feature snapshot hash, and explicit missing-data warnings.
- **No-pick rule:** if source freshness, universe integrity, model release gate or minimum evidence conditions fail, publish a blocked/no-sufficient-evidence result. Never backfill a missed pre-market forecast using live movers and never relabel a live-gainer list as a forecast.

## Two distinct prediction layers

### A. Pre-market unusual-gainer ranking (primary)

Rank the eligible cross-section for same-session extreme positive return / Top-10 and Top-20 gainer outcomes. Maintain separate outputs for:
- Top-10 probability and Top-20 probability (only after exact-target calibration passes);
- probability of positive close, >3% and >5% close-to-close gain (only after calibration);
- expected return distribution / rank score (only after out-of-sample validation);
- high-upside research-only names versus conditional paper-trade candidates.

Do not derive probabilities or expected returns from heuristic scores.

### B. Intraday continuation / exhaustion (secondary, separate timestamp)

After 09:15, a separately timestamped update may evaluate whether an already-discovered candidate is sustaining or losing momentum. It may use opening gap, opening-range structure, time-of-day-normalised volume, VWAP, realised volatility, price/volume divergence, circuit headroom and licensed bid/ask/order-book observations when genuinely available. This layer must not rewrite the original pre-market forecast or be used to claim pre-market predictive success.

The 2 December 2026 case is a post-open discovery / continuation study only. The 09:53 snapshot contained five later-watchlisted names, but it is not a pre-market forecast. The 15:53 screenshot shows a later quote snapshot. These observations can motivate hypotheses, but cannot establish which features caused the moves or be used as training labels without full timestamped source data.

## Candidate signal families

Build independent, auditable feature groups; retain each group's raw values, percentile/z-score, source timestamp, missingness and contribution.

1. **Prior-session price structure:** multi-horizon returns, acceleration, close location, range expansion/contraction, distance from rolling highs/lows, volatility-normalised momentum, gap history and reversal patterns.
2. **Participation / abnormal activity:** volume, turnover and trade-count surprise versus the security's own trailing distribution; median turnover; delivery quantity/percentage where available. Delivery is not order flow or proof of institutional buying.
3. **Volatility / setup geometry:** ATR percentage, realised volatility, range compression, price-band/circuit distance and historical gap/reversal propensity.
4. **Verified catalyst:** timestamped NSE/BSE/company filings, novelty, materiality, source credibility, event type, announcement time, quantified disclosed value only when explicitly stated, and whether the information was public before cutoff. A catalyst is not automatically bullish.
5. **Overnight / macro / market regime:** global indices/futures, relevant commodities, USD/INR, rates, India VIX and broad-market context, only where timestamped and materially relevant. Keep stock-specific and regime features distinguishable.
6. **Cross-sectional / peer context:** eligible peer and sector relative strength only when reliable sector classifications and point-in-time mappings exist.
7. **Data quality / uncertainty:** stale/missing observations, symbol/ISIN ambiguity, recent listing, corporate-action uncertainty, surveillance/price-band flags and source disagreement.

No single universal threshold should veto all discovery pathways. Low liquidity is a risk flag, not a positive signal. A sharp prior-session gain can imply continuation or exhaustion; model both outcomes.

## Learning from 2 December 2026

The early live snapshot was:
- MOSCHIP +13.29% at about 09:53 IST;
- VEEGALAND +12.68%;
- NELCAST +11.58%;
- ENNATURE +11.19%;
- THOMASCOTT +10.93%.

The later user screenshot (about 15:53 IST) showed previous-close gains of +9.70%, +5.07%, +5.70%, +9.38% and +17.87%, respectively, while the app's separate "Today" field showed post-open movement from the watchlist-add reference price. The two sources are not a synchronised tick/candle dataset; they do not prove exact executable returns or the timing/causes of reversals.

Hypotheses to test, not assumptions:
- Relative volume/turnover surprise may identify early participation, but must be normalised by each stock's own history and time-of-day if intraday.
- Thomas Scott may have shown stronger continuation structure than the other four; confirm with timestamped bars before asserting the reason.
- Weakening price despite heavy volume, failed opening-range reclaim, lower highs, VWAP loss and declining participation may signal exhaustion; test each separately.
- A late live-mover ranking is not evidence that an 08:00 pre-market model predicted the stock.

Do not add these five names as positive pre-market examples merely because they became gainers. Reconstruct the information actually available at 08:00 on 2 December, if a complete timestamped archive exists; otherwise mark the case as non-trainable anecdotal evidence.

## Labels and evaluation

Use a point-in-time eligible universe for each target session. Define labels from the target session's full official market data:
- rank by percentage return using a documented, consistent close/adjusted-close convention;
- Top-10 and Top-20 membership;
- Top-1% membership;
- positive, >3% and >5% close-to-close return;
- maximum favourable excursion, maximum adverse excursion, intraday peak time and peak-to-close giveback only if reliable intraday bars are licensed and complete;
- separate tradability/execution labels, never conflated with raw discovery labels.

Use chronological walk-forward validation with embargo, purged overlapping label windows where relevant, and a locked final holdout. Report daily and aggregate precision/recall, Top-10/20 recall and precision, average precision, NDCG, lift over universe/base rate, Top-1% capture, positive/>3%/>5% hit rates, rank IC, calibration error/Brier score and stability by market regime, liquidity band and market-cap category. Compare against random, previous-session momentum, 3/5/20-session momentum, turnover surprise, breakout-only and a simple transparent ensemble.

A model is promoted only if it beats the strongest relevant baseline on the locked out-of-sample objective and remains positive after realistic costs for its intended trading use. High recall for research discovery and net profitability for executable paper trades are separate release gates. No 80–85% or 100% success promise.

## Execution realism

For each conditional paper setup, simulate entry only after a timestamped, observable trigger; do not assume fills at the previous close, opening price or candle low. Model bid/ask spread, slippage, brokerage, STT, exchange transaction charges, GST, SEBI charges, stamp duty, price bands/circuits, liquidity and position-size impact. Use actual licensed observations where available. Daily OHLCV cannot prove spread, depth or market impact. If those data are absent, classify execution as unverified and do not report a precise capturable return.

## Data and governance blockers

- Existing historical price archive contains unadjusted closes; corporate-action-adjusted labels and features are not yet established.
- Point-in-time AMFI membership, newly listed securities and historical symbol/ISIN changes need complete reconciliation.
- Current CM Market live feed access does not establish rights for model training, historical storage or redistribution. Obtain explicit provider permission or use a source whose licence allows the intended research/training.
- The repository does not yet contain a complete, licensed, point-in-time overnight news/catalyst dataset or reliable intraday bars/order-book history.
- Do not fabricate unavailable features or silently substitute later data.
- Preserve all source payload hashes, publication timestamps, retrieval timestamps and cutoff eligibility.

## Implementation phases

### Phase 0 — forecast integrity and case-study audit
1. Add a pre-market forecast schema with explicit target date, cutoff, source timestamps, model version and immutable archive.
2. Add a hard cutoff validator rejecting any target-session/post-cutoff feature.
3. Keep pre-market forecast, live discovery and intraday continuation outputs in separate files/namespaces.
4. Reconstruct 2 December only if timestamped 08:00-eligible source data exists; otherwise store it as a non-training case note.

### Phase 1 — point-in-time feature and label pipeline
1. Audit and resolve adjusted price history, security master, corporate actions and AMFI membership.
2. Build prior-session-only price/participation/volatility features and next-session labels.
3. Add data freshness, identity and completeness gates.
4. Add leakage tests proving no target-session fields enter pre-market rows.

### Phase 2 — benchmark and model evaluation
1. Run transparent baseline ranks first.
2. Add calibrated classifiers / learning-to-rank only after enough audited observations exist.
3. Evaluate Top-10/20, Top-1%, >3%/>5% and regime stability using walk-forward + locked holdout.
4. Release probabilities only after exact-target calibration validation.

### Phase 3 — catalyst and overnight intelligence
1. Integrate verified, licensed, timestamped exchange/company announcements and overnight macro sources.
2. Deduplicate, classify novelty/materiality, and preserve publication-time cutoff.
3. Run ablation tests to establish incremental value beyond price/volume baselines.

### Phase 4 — separate intraday continuation model
1. Obtain licensed intraday bars; add VWAP/time-of-day volume/opening-range features.
2. Add exhaustion/reversal labels and continuation targets.
3. Test entry/exit rules with costs, circuits, spread/depth and conservative fill assumptions.
4. Keep this layer separate from the frozen pre-market forecast.

## Definition of done

- A frozen forecast is generated before 09:15 IST and clearly states the 08:00 cutoff.
- Every feature is traceable to a source timestamp no later than cutoff.
- Small/Mid-cap main-board equity membership is point-in-time verified.
- Leakage, identity, corporate-action and missing-data tests pass.
- Model beats simple baselines on locked chronological out-of-sample Top-10/20 objectives.
- Calibrated probabilities pass reliability checks before display.
- Execution claims are net of costs and supported by realistic fill data.
- If any gate fails, Athena says so and returns a research-only ranking or no forecast; it does not manufacture certainty.
