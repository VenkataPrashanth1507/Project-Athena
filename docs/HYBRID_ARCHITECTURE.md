# Project Athena architecture: NSE-only operating mode

Current mode: NSE cash-equity research and rank-only discovery. Broker-derived feeds and broker-based training pipelines are retired from the active product.

## Active runtime

The Render Node service uses NSE CM Market MCP for delayed informational snapshots and NSE Bhavcopy MCP for historical daily OHLCV. The verified historical archive and manifest provide session provenance. AMFI market-cap snapshots and NSE security-master data support conservative Small/Mid-cap universe classification.

Athena 2.0 and 3.0 shadow rankers, consensus ranking and the research focus list produce rank-only discovery outputs. The live service does not query a broker endpoint. The dynamic Trade Filter returns not_certified and remains fail-closed because informational NSE snapshots do not provide complete execution-grade order-book depth, permission evidence and market controls.

## Data and model boundaries

1. Historical archives retain source hashes, session dates and an auditable manifest.
2. A public download or successful API response does not prove permission for model training or simulation.
3. Corporate-action history must be complete and authorised across the exact adjustment window.
4. Historical symbol/ISIN and market-cap classification must be point-in-time verified. Current security masters cannot silently stand in for historical identity.
5. Current engines publish rank-only research. They do not publish predicted returns or calibrated probabilities.
6. Paper-trade eligibility stays false until execution-grade data, rights and all instrument controls are verified.

## Model admission

The NSE-only training preflight is deliberately fail-closed. It requires written data-use rights, complete corporate-action-adjusted labels, certified point-in-time identity and sufficient chronological sessions. Regression tests can validate implementation, but cannot manufacture this evidence.

## Deployment and daily operation

The production dashboard is hosted on Render and deploys from main. The daily NSE-only GitHub Actions workflow validates the latest expected exchange session and rebuilds research outputs from already verified archives. It does not scrape NSE websites or invent a missing session. If an authorised historical feed is unavailable, the run fails closed and preserves the last verified archive without presenting stale results as current.

## Research-only contract

All discovery rankings, consensus lists and five-stock focus lists are research outputs, not trade recommendations. Missing forecast outcomes, calibrated probabilities or execution observations must be shown as unavailable. No process may turn missing data into a pass or infer live order flow from daily OHLCV.