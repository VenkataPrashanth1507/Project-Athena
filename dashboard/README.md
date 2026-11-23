# Athena dashboard files

This folder contains the generated dashboard and its data export.

- **`index.html`** is the dashboard application. It contains the HTML layout, CSS styling and JavaScript used to render charts, filters, tables and navigation. It is self-contained and embeds a matching copy of the data payload, so it can be opened without a web server.
- **`dashboard_data.json`** is deliberately **data only**, not application code. It stores the dashboard's calculated metrics and records in JSON format. A JSON file is not supposed to contain JavaScript or Python. Its top-level sections are `summary`, `daily`, `radar`, `gainers`, `volume`, `turnoverLeaders`, `backtest`, `liquidity` and `method`.
- **`../scripts/build_dashboard.py`** is the Python source that reads the normalized NSE Parquet partitions, computes the research metrics, and generates both files.
- **`../scripts/dashboard_metrics.py`** contains the shared feature engineering logic, including exchange-session-aligned lags and forward labels.

## Open the dashboard

Open `index.html` in a modern browser. The JSON export is useful for data inspection and integration with other tools; it is not the dashboard itself.

## Build validation

The GitHub Actions dashboard workflow runs the builder, regression tests, JavaScript syntax validation, JSON parsing and payload integrity checks before publishing the output.

## Important research limitations

The Radar score is a discovery heuristic, not a calibrated probability. Historical prices are not corporate-action adjusted. The separate daily SME file feed is not yet complete. Liquidity bands use historical turnover and do not prove executable liquidity, spreads or market impact.
