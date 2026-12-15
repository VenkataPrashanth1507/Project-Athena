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

## Admission status and remaining blockers

No fitted production model has been trained or released. The model preflight is deliberately fail-closed.

1. **Written data-use authorisation:** public download, API access, source URL and SHA-256 integrity do not establish permission for model training. The panel builder now reads the private, git-ignored `data/rights/data_use_authorisations.json` manifest. Every required input product must have a source-specific written agreement reference, complete date coverage, a manual legal-review attestation, and explicit internal-storage, ML-training and model-validation permissions. Missing or insufficient scope leaves `DATA_RIGHTS_VERIFIED=false` and evidence empty.
2. **Simulation scope:** paper-trading simulation permission is a separate manifest permission. Training permission does not imply simulation permission. If the written agreement does not expressly permit simulation, the paper-simulation flag remains false.
3. **Corporate actions:** the supported importer accepts a user-supplied authorised export for the exact panel window. It applies supported bonus, split/consolidation and cash-dividend factors. Unrecognised events are not guessed and contaminate the configured lookback window. No complete authorised export is currently present, so corporate-action-adjusted row count remains zero.
4. **Point-in-time identity:** five AMFI half-year snapshots pass integrity checks. The conservative exact-symbol join admits unique Small/Mid-cap EQ mappings only; unmatched, ambiguous, transition-window and non-EQ rows remain excluded. This gives a verified eligible subset, not a complete historical mapping for every security.
5. **No model release yet:** no fitted probabilities, expected returns or live buy/sell signals are released. V2, V3.1, Precision-first and Consensus v2 are rank-only research outputs.

### Private authorisation manifest

The required schema, data-product names and date-coverage rules are documented in `docs/NSE_DATA_RIGHTS_AND_CORPORATE_ACTION_IMPORT.md`. The manifest is excluded from Git. Its manual-review field is an operator attestation; the software cannot interpret an agreement or give a legal opinion.

### ML challenger row coverage

The fitted ML challenger also requires at least 75% of its 19 NSE-native features to be present on each security/session row (at least 15/19). Rows below this threshold are excluded before walk-forward fitting and latest-session scoring. The fold-local median imputer handles only the remaining missing values for rows that pass. The preflight reports row counts and eligible session counts after this gate. This 75% threshold is an explicit data-quality safeguard, not a statistically optimised hyperparameter.

### V3.1 feature coverage

V3.1 requires at least 75% coverage of its eight features before ranking a security. Precision-first requires both at least two evidence families and at least 75% coverage of its eight-feature entry set. Low-coverage rows remain auditable but receive no rank and cannot influence the admitted rows' percentile distributions. This is a data-quality control, not evidence of predictive accuracy.

### Promotion gates

Promotion requires:
- At least 60 chronological out-of-sample sessions after warm-up, purging and embargo.
- Audited point-in-time membership and complete corporate-action-adjusted labels.
- Baseline superiority on a locked chronological holdout.
- Robustness across multiple market regimes.
- Realistic Indian transaction costs and execution assumptions before any economic claim.
- A separate calibration pass before probability display.
- Written permission for every data product and intended use.

A successful unit-test or workflow run is not evidence of predictive accuracy, profitability or legal data-use permission. A preflight workflow returning success means the gate executed successfully; it does not imply that training was admitted.
