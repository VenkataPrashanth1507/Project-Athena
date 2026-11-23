# Athena dashboard files

The dashboard build produces three complementary files:

- **`index.html`** — the dashboard shell, layout, styles, navigation, chart containers and embedded data snapshot. Open this file in a modern browser.
- **`dashboard_app.js`** — the actual browser-side application code: charts, Radar filters, sorting, pagination, row-level signal details, and CSV/JSON exports. This is the file to inspect when you want the dashboard's JavaScript source.
- **`dashboard_data.json`** — a pure, formatted JSON data export. It is deliberately not executable code. It contains the calculated `summary`, `daily`, `radar`, `gainers`, `volume`, `turnoverLeaders`, `backtest`, `liquidity` and `method` sections.

The source-of-truth generator is **`../scripts/build_dashboard.py`**. It reads the normalized NSE Parquet partitions and emits all three dashboard artifacts. **`../scripts/dashboard_metrics.py`** contains shared feature engineering, including exchange-session-aligned historical and forward labels.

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
