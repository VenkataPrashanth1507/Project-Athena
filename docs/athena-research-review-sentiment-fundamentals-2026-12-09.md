# Athena Research Review: Sentiment and Fundamental Features
**Review date:** 2026-12-09  
**Scope:** Research translation for the small-/mid-cap NSE prediction engine. This note separates findings reported by the papers from methodological assessment and Athena implementation decisions.

## Executive decision

Do not import either paper's headline accuracy into Athena's expectations. Both papers are useful as design references, but neither validates a next-session small-/mid-cap NSE ranking strategy.

The immediate priority is to make the existing OHLCV research comparison trustworthy. The current PR also fixes date-local cross-sectional ranking and full-universe recall denominators. Sentiment and fundamentals should be developed as separate, point-in-time shadow datasets and promoted only after incremental out-of-sample value is demonstrated.

## Paper 1: Predicting Indian Stock Prices through Sentiment Score and Data Mining Techniques (2019)

### What the paper reports
- The proposed framework has a fundamental/news module, a technical time-series module, and a correlation module that combines their outputs.
- News is collected from financial RSS feeds. The article body is analysed using VADER; the title is excluded because it can be misleading.
- VADER compound sentiment is in [-1, 1]. The paper averages article scores to derive a daily sentiment score.
- A recurrent neural network forecasts a percentage price move using recent price history; the correlation module compares the model output with the day's sentiment to indicate confidence/risk.
- The authors report stronger correlation for NIFTY 50 than for individual stocks: approximately 0.753 for NIFTY 50 and 0.416 for HDFC Bank in their correlation table.
- The paper explicitly identifies poor availability of company-specific historical Indian financial news as a limitation.

### What Athena can use
1. Preserve article body text, not just headlines, while retaining headline as a separate field.
2. Build an auditable news archive with at least: canonical URL, publisher/domain, title, body or licensed text, published timestamp, first-seen timestamp, fetch timestamp, entity mentions, source-quality tag, duplicate/story-cluster key and content hash.
3. Separate company, sector and market-wide sentiment. These are different signals and should not be collapsed into one daily market score.
4. Start with a reproducible lexicon baseline (VADER compound, positive, negative, neutral), then compare it with a finance-domain classifier only when labelled data and compute are justified.
5. Treat source coverage and confidence as features. No articles, unavailable feeds, or unrecognised entities must remain missing/unknown, not be silently converted to neutral sentiment.
6. Evaluate usefulness through precision, recall, F1, event-window response, rank lift and incremental top-K performance over the OHLCV-only baseline. Sentiment classification accuracy alone is insufficient.

### Limitations and safeguards
- The paper's strongest result is for an index, not the small-/mid-cap security universe Athena is designed to discover.
- The paper itself says company-specific Indian news coverage was sparse. The claimed 89% NIFTY 50 accuracy is not evidence of an 89% hit rate on Athena's target universe.
- Historical RSS availability is a serious blocker for a valid historical backtest. Start capturing forward-only data; do not backfill publication timestamps from today's pages or treat current articles as if they were historically available.
- A forecast cutoff must be explicit. For an after-close forecast, use only items published and first observed before the cutoff. For an intraday forecast, the cutoff and latency must be stricter.
- The paper discusses averaging neighbouring days to handle missing values. That can leak future information when the later day is not yet observable. Athena must not use backward-and-forward averaging across a forecast boundary.

## Paper 2: Fundamental-Indicator-Driven Stock Price Prediction for NSE-Listed Equities: A Hybrid GEO–CatBoost Framework with SHAP Explainability (2026)

### What the paper reports
- A CatBoost model is combined with Golden Eagle Optimization (GEO) for feature selection and hyperparameter search, with SHAP used for explanation.
- Four reported features are SGA/Revenue, Capital Expenditure Coverage, Return on Equity and Quick Ratio.
- The study stresses feature leakage audits, chronological train/validation/test partitions, train-only normalization, and feature-redundancy checks.
- It reports strong normalized error and directional metrics on a small annual-data proof of concept involving five large-cap NSE stocks.
- The paper itself acknowledges no transaction costs, limited large-cap scope, and performance degradation during the 2020–2022 shock period.

### What Athena can use
1. Add a formal feature provenance/leakage register. Each candidate feature needs a formula, source, effective period, public/available timestamp, transform, missingness policy and forecast cutoff rule.
2. For fundamentals, use the public filing/announcement availability timestamp, not merely the fiscal period end. Join a ratio to a trading date only after the filing was public.
3. Check pairwise redundancy and stability inside chronological training folds. Do not select features once using the whole dataset.
4. Use SHAP or fold-local permutation importance for explanation, but interpret importance as model attribution, not proof of causality.
5. Keep fundamentals in a separate slower-horizon model or contextual overlay. They should not be assumed to explain next-session open-to-close moves without direct evidence.

### Critical methodological reservations
- The paper's midpoint interpolation creates a synthetic observation at t+0.5 by averaging the observations at t and t+1. The t+1 value is not known at t+0.5, so this is not a valid point-in-time augmentation for forecasting. It can smooth a series and make evaluation look easier.
- The reported comparison table labels several LSTM/GRU/GARCH-LSTM/GARCH-GRU baselines as CatBoost tabular regularization variants. These are not genuine recurrent or GARCH-recurrent implementations, so the paper does not establish that CatBoost beats actual LSTM/GRU models.
- The optimizer comparison uses GradientBoostingRegressor as a proxy. Results are mixed: Bayesian optimization has the best reported test RMSE in the optimizer table, while GEO's directional score ties the no-optimization baseline.
- Some reported split/ablation sample counts differ between sections. This reduces reproducibility without the underlying raw dataset and code.
- The paper explicitly notes that transaction costs are absent and its 79.17% directional accuracy is not evidence of net investment outperformance.
- The 2020 shock performance deterioration is evidence that slow fundamentals can decouple from market prices during event-driven regimes.

### What not to copy
- Do not use future-informed midpoint interpolation.
- Do not add PE/PB/PEG, market cap, yields or ratios derived from market price into a price target model without a complete target-dependency audit.
- Do not copy the reported GEO hyperparameters or assume GEO is superior without a same-budget, nested chronological comparison against simpler optimizers.
- Do not transfer the large-cap annual model's accuracy claims to Athena's small-/mid-cap daily discovery problem.

## Athena-specific implementation plan

| Priority | Workstream | Implementation decision | Promotion condition |
|---|---|---|---|
| P0 | Evaluation correctness | Rank model scores within each forecast date; evaluate actual winners against the full eligible universe; retain sparse-selection counts. | Regression tests pass and chronological research is regenerated from the exact commit. |
| P1 | Existing OHLCV model | Keep current features as the control; add fold-local feature diagnostics, regime-sliced results, rank stability and confidence/coverage diagnostics. | Beats the strongest simple baseline on the same dates, especially top-5% recall and net-of-cost top-K results. |
| P2 | News sentiment | Build a forward-only shadow news archive; derive separate market, sector and company sentiment features with availability timestamps. | Adequate point-in-time coverage and incremental benefit on a locked chronological evaluation. |
| P3 | Fundamentals | Build a separate PIT fundamentals table keyed by ISIN and filing availability timestamp; begin with ROE, CapEx coverage, SGA/Revenue and liquidity ratios where reliable. | Coverage and data lineage audited; appropriate slower horizon; improves a separate benchmark or risk overlay. |

## Required evaluation contract

- Keep a fixed point-in-time small-/mid-cap universe and canonical ISIN identity.
- Use only features available by the declared forecast cutoff.
- Use chronological, non-overlapping test windows with an embargo appropriate to the label horizon.
- Lock a final holdout before tuning; do not repeatedly use it to select features or hyperparameters.
- Compare every challenger to simple momentum, volume and breakout baselines on identical sessions and eligible universes.
- Report top-K gross and net returns, top-1%/top-5% winner precision and recall, hit rates, rank correlation, turnover, drawdown and uncertainty. Never rely on accuracy or R-squared alone.
- Model comparisons need paired date-level tests or a block bootstrap that respects serial dependence; repeated random seeds on a tiny set of dates are not independent market observations.
- Apply conservative fees, taxes, spread, slippage and market-impact assumptions before any paper-trading promotion.
- Keep predicted probabilities and returns disabled until calibration and the separate locked-holdout release gate pass.

## Current code changes in this research branch

This review accompanies the changes that:
- rank model predictions cross-sectionally within each forecast date;
- use the full target-eligible universe when defining actual winners, even where a model/rule emits no score;
- add regression tests for date-local ranking invariance and sparse-score recall denominator integrity.

These changes are research-only. They do not change production candidate rankings, paper-trade eligibility, probabilities, predicted returns, or the live release gate.

## Source papers reviewed

1. Govind S., Narayanan Prasanth, Sureshkumar W. I. and Balamurugan R., *Predicting Indian Stock Prices through Sentiment Score and Data Mining Techniques*, International Journal of Recent Technology and Engineering, Vol. 8, Issue 4, 2019, DOI: 10.35940/ijrte.C4830.118419.
2. Shailaja K. P. and S. Anupama Kumar, *Fundamental-Indicator-Driven Stock Price Prediction for NSE-Listed Equities: A Hybrid GEO–CatBoost Framework with SHAP Explainability*, International Journal of Artificial Intelligence and Machine Learning, Vol. 6, No. 10s, 2026. The review is based on the supplied PDF; raw data and executable replication code were not supplied.
