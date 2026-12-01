# Athena Profitability Upgrade — Paper Trading Specification

## Approved configuration
- Starting paper capital: INR 6,000.
- Optimisation: balanced.
- Holding period: model-selected from 1, 2, 3 and 5 exchange sessions.
- Maximum planned risk per trade: 2% of starting capital = INR 120.
- Execution: paper-only; no broker credentials, live orders or automatic execution.

## Components
1. Discovery retains a high-recall candidate pool and archives rejected discoveries.
2. Prediction is separate from discovery; heuristic scores are not probabilities.
3. Horizon selection chooses only among allowed horizons with supplied out-of-sample expected return, risk and cost estimates. No positive risk-adjusted net edge means no trade.
4. Tradeability remains independent and fail-closed when licensed spread/depth, price-band, surveillance, event or stop observations are missing.
5. Position sizing uses whole shares, available cash and the remaining INR 120 planned-risk budget.
6. Round-trip simulation records gross P&L, explicit costs, slippage and net P&L separately.

## Risk rules
- Risk budget = INR 6,000 × 2% = INR 120.
- Shares = floor(min(available cash / entry price, remaining planned risk / (entry price − stop price))) for long positions.
- Existing planned risk reduces the remaining budget.
- This is a planned stop-risk constraint, not a guaranteed maximum. Gaps, halts, locked circuits and slippage can cause larger losses.
- Fees/taxes/slippage must be explicit inputs. A zero-cost run must be labelled as such.
- No leverage, short selling, derivatives or forced capital deployment.

## Balanced objective
Optimise positive net expectancy after costs while penalising risk and drawdown. Report net P&L, net return, profit factor, expectancy, win/loss distribution, maximum drawdown, capital utilisation, concentration, trade count and no-trade days. Compare with cash and simple momentum baselines. Never tune on the locked holdout.

## Release gates
Before any strategy-performance claim: audit point-in-time AMFI membership and symbol/ISIN history; verify corporate-action-adjusted labels; pass chronological walk-forward and locked-holdout tests; model costs, slippage, halts and realistic entry timing; beat simple baselines net of costs across regimes; and pass calibration separately before displaying probabilities.

## Implementation
- \`scripts/paper_trading.py\`: policy, whole-share risk sizing, model-selected horizon and round-trip P&L.
- \`tests/test_paper_trading.py\`: deterministic risk, sizing, horizon, cost and input-validation tests.
- The module has no broker, network, order-placement or persistent-ledger side effects.
