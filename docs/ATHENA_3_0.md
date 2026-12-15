# Athena 3.0 — NSE-only research ranking and prediction architecture

**Operating mode:** NSE cash-equity historical research, Small/Mid-cap EQ discovery, rank-only output and paper-only development. Broker data adapters have been retired from the active code tree.

## Current state

Athena has three distinct layers. They must not be conflated:

1. **Discovery rankers:** V2, V3 and Precision-first produce ordinal research rankings from completed NSE sessions.
2. **Consensus and focus:** Consensus v2 aggregates published ranker positions. The independent RRF focus pipeline builds a maximum-five research shortlist. Neither layer is a fitted forecast.
3. **Fitted ML challenger:** Ridge, Extra Trees, Random Forest and Histogram Gradient Boosting are implemented, but no production model has passed data admission and completed a walk-forward/holdout release. No calibrated probabilities or expected-return forecasts are currently authorised for release.

The current live server uses NSE CM Market MCP for delayed informational snapshots and NSE Bhavcopy MCP for historical daily OHLCV. Those snapshots are not execution-grade order-book evidence. The live Trade Filter therefore remains fail-closed and does not certify paper-trade eligibility.

## V3.1 ranking quality gates

The prior V3 ranking could assign a high renormalised score to a security with only one or two populated features. That made sparse rows look deceptively strong. V3.1 now enforces a minimum **75% coverage of its eight required features** before a security can receive a V3 score or rank.

The Precision-first challenger now requires both:
- At least two independent evidence families: momentum, participation and structure.
- At least 75% coverage of its eight-feature entry set.

Low-coverage securities remain in the full-universe audit with their missing fields and gate outcome. They cannot receive a rank and do not influence the percentile distributions of admitted securities. The gate is a data-quality rule, not a prediction-confidence score.

These eight-feature weights and percentile transformations are still heuristic. They have not been statistically fitted or calibrated. They are to be evaluated chronologically against simple baselines before any weight tuning or promotion.

## Versioned shadow activation

V3.1 is stored as a separate immutable forecast generation. A session may now have both:
- `data/shadow/daily/YYYY-MM-DD.json`: legacy V3.0 snapshot, preserved byte-for-byte.
- `data/shadow/daily/YYYY-MM-DD-v3.1.json`: V3.1 snapshot with the 75% feature-coverage gates and explicit algorithm version.

The associated full-universe feature sidecar, focus shortlist, full entry-opportunity ranking, consensus archive, performance report and opportunity report also use the `-v3.1` suffix. The mutable `current.json` pointers select V3.1 only after the versioned snapshot and its matching feature input have been built.

The performance and opportunity evaluators select the matching generation for each forecast date. They do not attach a V3.0 focus/consensus archive to a V3.1 shadow forecast, and the scorecard labels V3.0 and V3.1 separately. This avoids both stale-archive activation and mixed-version performance statistics. Legacy archives are retained for historical traceability.

## Consensus v2

Consensus v2 aggregates ranks across all active released engines. A candidate missing from a published Top-50 list is not assumed to have rank 51. Its exact rank is unknown. For ordering only, the missing output receives a **censored boundary penalty of 51**, the first ordinal position outside the published Top 50. The output preserves the observed-rank mean separately for diagnosis.

The algorithm writes immutable, versioned archives at `data/consensus/daily/YYYY-MM-DD-v2.json`. The previous unversioned consensus archives remain unchanged. Performance and opportunity diagnostics prefer the v2 archive and fall back to the old archive only when no v2 archive exists.

This fixes a selection bias in the earlier mean of observed ranks: a candidate supported by two very high ranks could previously outrank a candidate supported by all three engines because the missing rank was ignored. The 51 penalty is not an inferred rank; it is an explicit conservative boundary for a published Top-50 output.

The independent RRF Top-5 focus list is unchanged. It remains a separate research-prioritisation output, not the mean-rank consensus. Ranker agreement does not imply statistical independence or predictive confidence.

## Daily research and historical evaluation

Every research snapshot must be date-matched to the verified NSE session and preserve the complete feature cross-section used at that session. Current rankers must never be used to rewrite an old immutable prediction archive.

The historical performance scorecard currently contains only a small number of matured frozen forecast dates. Available outcome returns are raw/unadjusted and gross of execution costs. Corporate actions, small sample size and possible regime concentration prevent a reliable claim about predictive skill. The new V3.1 ranking must be evaluated on new chronological snapshots and compared with the same-session baselines before promotion.

Opportunity diagnostics compare frozen rankings with the next verified session's actual open-to-close movers. They are diagnostic, not a training step, and may not reconstruct old published rankings using today's code.

## Data and training admission

The latest audited history examined **515 verified sessions from 2024-11-12 through 2026-12-14**, containing 1,184,678 main-board EQ rows. Five AMFI half-year snapshots passed integrity checks. Conservative point-in-time symbol/category mapping admits 907,916 Small/Mid-cap EQ rows; unmatched and ambiguous rows remain excluded.

The training panel now computes the required NSE-native feature set and next-session open-to-close target, but ML training remains blocked because:
- No manually reviewed written data-use authorisation manifest covers the required NSE EOD, NSE corporate-action and AMFI classification inputs for the full history window.
- No complete authorised corporate-action export has been imported for the same exact window. No historical rows are currently marked corporate-action adjusted.
- A large historical universe remains conservatively unmatched or unclassified; only verified Small/Mid EQ rows are admitted.

The rights manifest is stored locally at `data/rights/data_use_authorisations.json` and is git-ignored. It requires written agreement references, source/product scope, complete dates and explicit permissions for internal storage, ML training and model validation. Paper-trading simulation permission is a separate field. The manifest is an operator attestation after manual review; code cannot interpret the agreement.

Corporate-action import accepts a user-supplied authorised JSON export only. It does not scrape NSE or infer missing action ratios. Unparsed or incomplete actions remain blocked.

The exact import scope and manifest format are documented in `docs/NSE_DATA_RIGHTS_AND_CORPORATE_ACTION_IMPORT.md`.

## Model target and validation contract

The ML challenger target is next-session open-to-close return (`FWD1_OPEN_TO_CLOSE`), aligned to entry at the next session's open and exit at that same session's close. It is not a close-to-close overnight return.

The model layer must use chronological splits with a five-session embargo, fold-local preprocessing, and point-in-time eligible Small/Mid-cap EQ rows. Its evaluation compares against previous-session momentum, five-session momentum, relative-volume surprise and 20-session breakout.

Required release evidence includes:
- At least 60 chronological out-of-sample sessions after warm-up, purging and embargo.
- Superiority over the strongest simple baseline on a locked chronological holdout.
- Robustness across multiple market regimes.
- Realistic Indian transaction costs, slippage and execution assumptions for any economic claim.
- A separate calibration and drift review before probability outputs are ever displayed.

The present ranking engines do not produce expected returns or calibrated probabilities.

## Paper-trading policy

The project remains paper-only. Existing sizing primitives use INR 6,000 starting capital and a planned risk budget of INR 120 (2% of starting capital). Whole-share sizing and stop-risk budgets are planning controls, not guarantees of maximum loss; gaps, halts, locked circuits and slippage can exceed the planned stop.

Paper-trade eligibility remains false until the relevant data-use permission, execution-grade feed, corporate-action clearance and instrument-level controls are independently verified. The NSE CM Market informational snapshot does not supply the complete execution-grade book and surveillance evidence needed to pass these controls.

## Non-negotiable interpretation

- A successful CI workflow proves code behavior on its tested inputs, not market prediction skill.
- A training preflight that ran successfully does not mean it admitted training.
- A V2/V3/Precision-first or consensus rank is a research ordering, not a forecast, probability, buy signal or trade recommendation.
- No missing data or legal permission is converted into a pass by changing code or manually setting a flag without the written evidence.
