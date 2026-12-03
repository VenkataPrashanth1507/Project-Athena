# Athena dashboard files

The dashboard build produces three complementary files:

- **`index.html`** — the dashboard shell, layout, styles, navigation, chart containers and embedded data snapshot. Open this file in a modern browser.
- **`dashboard_app.js`** — the actual browser-side application code: charts, Radar filters, sorting, pagination, row-level signal details, and CSV/JSON exports. This is the file to inspect when you want the dashboard's JavaScript source.
- **`dashboard_data.json`** — a pure, formatted JSON data export. It is deliberately not executable code. It contains the calculated `summary`, `daily`, `radar`, `gainers`, `volume`, `turnoverLeaders`, `backtest`, `liquidity` and `method` sections.

The source-of-truth generator is **`../scripts/build_dashboard.py`**. It reads the normalized NSE Parquet partitions and emits all three dashboard artifacts. **`../scripts/dashboard_metrics.py`** contains shared feature engineering, including exchange-session-aligned historical and forward labels.

## Stock Intelligence workspace

The sidebar groups Suggestions, Market Analysis, Exceptional Radar and Trade Filter under one **Stock Intelligence** workspace. The modules are presented as in-page tabs so a stock-research workflow is easier to navigate.

This is a presentation-only grouping. It does **not** blend or replace the underlying calculations:

- **Suggestions** keeps its existing assistant-forecast and independent discovery-ensemble inputs.
- **Market Analysis** keeps its separate market-regime, breadth, participation, activity and risk calculations.
- **Exceptional Radar** keeps its broad-universe score, filters, sorting, pagination and exports.
- **Trade Filter** keeps its independently generated fail-closed execution assessment.

Scores, ranking order, candidate membership, tiers, thresholds and tradeability decisions remain owned by their existing modules. Selecting a tab changes only which view is displayed.

## Stock Intelligence and Consensus Ranking

The Stock Intelligence workspace presents Suggestions, Market Analysis, Exceptional Radar, Trade Filter and Consensus Ranking as separate in-page views.

The Consensus Ranking view is a separate aggregation output built from the three released shadow rank arrays: V2, V3 and Precision-first. It calculates the equal-weight arithmetic mean of the ordinal ranks actually published for a candidate, then assigns a cumulative rank (lower mean is better). A missing rank outside an engine's published top-50 list is not imputed. The existing evidence-family and minimum-two-ranker corroboration gates are preserved. This does not change the source models or the separate RRF Top-5 focus-list output.

Four fitted ML challengers—Ridge, Extra Trees, Random Forest and Histogram Gradient Boosting—are shown as unavailable until they publish a released current-session rank from an audited training workflow. Model agreement is not a calibrated probability or a prediction hit rate.

The Trade Filter remains an independent fail-closed execution assessment. Its table is constrained to the panel width and may scroll internally rather than widening the entire dashboard.

## Radar features

The Exceptional-mover Radar supports symbol search, series/liquidity/discovery filters, minimum score and relative-volume thresholds, multi-field sorting, configurable page size, pagination, filtered CSV export and filtered JSON export. Select a row to inspect its complete signal and liquidity breakdown.

## Open the dashboard

Open `index.html` in a modern browser. The HTML embeds its matching data snapshot, while loading `dashboard_app.js` from the same folder. Keep the three generated files together when copying or downloading the dashboard bundle.

## Build validation

The GitHub Actions dashboard workflow builds all three artifacts, runs feature/ingestion/dashboard regression tests, validates JSON structure and size, checks that the JS source is separately linked, and runs Node.js syntax validation before publishing the bundle.

## Important research limitations

- Radar scores are transparent discovery heuristics, not calibrated probabilities or investment recommendations.
- Historical bhavcopy prices are not corporate-action adjusted.
- The separate daily SME archive feed is not yet complete.
- Liquidity bands use historical turnover; they do not prove executable liquidity, spreads or market impact.
- Backtest diagnostics omit fees, slippage, circuit restrictions and market impact.
