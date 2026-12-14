# Indian Equity Prediction Model, Phase 1

The model module is a research-only cross-sectional ensemble challenger for point-in-time mapped NSE Small/Mid-cap main-board EQ securities. It consumes a separate audited NSE-only panel. It does not infer legal data rights, corporate-action factors or identity mappings.

## Architecture

- Ridge regression, Extra Trees, Random Forest and Histogram Gradient Boosting.
- Equal-weight percentile-rank ensemble to prevent raw score scales from dominating.
- Baselines: previous-session momentum, five-session momentum, relative-volume surprise, 20-session breakout and high-activity pullback.
- Expanding chronological walk-forward validation with a configurable five-session embargo.
- Target: next-session open-to-close return (`FWD1_OPEN_TO_CLOSE`), aligned to entry at the following session's open and exit at that same session's close. Close-to-close forward returns remain diagnostics only.

## NSE-only required features

All required features are computed from the normalized NSE full Bhavcopy panel after applying recognized corporate-action adjustments:

| Feature | Definition |
|---|---|
| `RET1`, `RET3`, `RET5`, `RET10`, `RET20`, `RET60` | Exchange-session aligned price returns |
| `REL_VOL20` | Current traded quantity divided by the prior 20-session median quantity |
| `REL_TURN20` | Current turnover divided by the prior 20-session median turnover |
| `BREAK20` | Close above the prior 20-session maximum high |
| `CLOSE_LOCATION` | Close position within the current session's high-low range |
| `RSI14` | Wilder-style 14-session relative-strength index |
| `MACD_HIST` | 12/26 EMA difference minus its 9-period signal |
| `ATR_PCT` | 14-session Wilder true range divided by close |
| `BB_ZSCORE` | Close z-score within a 20-session window |
| `STOCH_K` | 14-session stochastic %K |
| `OBV_TREND20` | 20-session OBV change normalized by 20-session traded quantity |
| `BROAD_MARKET_RET5` | Cross-sectional median five-session return across EQ securities |
| `CAP_BUCKET_RET5` | Cross-sectional median five-session return for the historical AMFI Small/Mid-cap bucket |
| `MARKET_VOL20` | 20-session standard deviation of daily median EQ returns |

The three context features above are transparent NSE-universe proxies. They are not official NIFTY, sector or India VIX values. Delivery premium is not a required input because the current normalized UDiFF history does not contain a dependable delivery-percentage series. These omitted fields must not be filled with invented values.

Indicators and return windows use a shared exchange-session calendar. Missing security observations stay missing rather than compressing lookback windows. Technical-feature warm-up nulls are retained and imputed only inside the model's fold-local pipeline. A feature with zero usable values blocks training admission.

## Identity and row eligibility

A row is admitted only when all of the following hold: valid Indian ISIN; `PIT_ELIGIBLE=true`; `PIT_MAPPING_STATUS=verified_small_mid_eq`; Small Cap or Mid Cap category; EQ series; Equity asset class; and corporate-action adjustment coverage for that row.

PIT mapping is conservative: exact NSE symbol must map uniquely in the AMFI snapshot whose validity interval covers the session. Unmatched, ambiguous, transition-window and large-cap rows are excluded. The current AMFI series does not replace a fully certified historical exchange security-master crosswalk; any ticker/ISIN transitions must remain visible in the audit report.

## Corporate actions and target integrity

The corporate-action importer accepts a user-supplied authorised export with exact-window coverage and rights evidence; it performs no network requests. The current adjustment engine mechanically recognizes bonus ratios, face-value splits/consolidations and explicit cash-dividend amounts. It adjusts prior OHLC history, adjusts volume for stock-benefit events, and places the ex-date previous-close field on the new share basis. Unsupported rights, merger, demerger or ambiguous events contaminate the following 120 exchange sessions, and those rows are excluded. Incomplete corporate-action feed coverage blocks every row from adjusted status.

The model target uses the next session's own open and close. This prevents an overnight split/dividend gap from being mistaken for an executable intraday return, although the historical feature series still requires complete and correct corporate-action adjustment.

## Evaluation metrics

- `top_k_overlap_rate`: overlap between predicted Top-K and realised Top-K, divided by K. It is not an event hit-rate; use the positive / greater-than-3% / greater-than-5% hit rates for those outcomes.
- `ndcg_at_k`: discounted cumulative gain using positive realised forward return as relevance gain.
- `rank_ic_spearman`: Spearman correlation between predicted score and realised forward return.
- `mean_forward_return_pct_gross`: mean selected return before costs.
- Positive-return, greater-than-3% and greater-than-5% selected hit rates.

The field `beats_best_baseline_gross` compares mean selected gross returns against the best simple baseline. It is not a net-of-cost release test and is not sufficient to claim profitability.

## Non-negotiable limitations

1. Written rights evidence for training/redistribution use of the NSE historical archive is not present. Public download and source integrity do not establish those rights. The preflight requires `DATA_RIGHTS_VERIFIED=true` and a non-empty evidence reference for every row. This gate remains closed.
2. AMFI snapshots support conservative PIT categorization, not a fully certified history of all exchange security identifiers, listings, delistings and symbol transitions.
3. The supported corporate-action parser is deliberately limited. Unrecognized events are excluded, not guessed.
4. No probabilities, expected returns, or live buy/sell signals are released. Model output remains research rank-only.
5. Promotion requires at least 60 out-of-sample sessions, audited point-in-time membership, adjusted labels, baseline superiority on a locked chronological holdout, realistic Indian costs and paper execution assumptions. Probability display requires a separate calibration pass.

A successful unit-test or workflow run is not evidence of predictive accuracy, profitability or legal data-use permission.
