"""Paper-only portfolio sizing, horizon selection and P&L primitives."""
from __future__ import annotations
from dataclasses import dataclass, asdict
from math import floor, isfinite
from typing import Iterable

@dataclass(frozen=True)
class PaperPolicy:
    starting_capital: float = 6000.0
    max_risk_fraction: float = 0.02
    optimisation: str = "balanced"
    allowed_horizons: tuple[int, ...] = (1, 2, 3, 5)
    min_net_edge_pct: float = 0.0
    risk_aversion: float = 0.50
    def __post_init__(self):
        if not isfinite(self.starting_capital) or self.starting_capital <= 0: raise ValueError("starting_capital must be positive and finite")
        if not 0 < self.max_risk_fraction <= 0.02: raise ValueError("max_risk_fraction must be in (0, 0.02]")
        if self.optimisation not in {"balanced", "aggressive", "capital_preservation"}: raise ValueError("unsupported optimisation style")
        if not self.allowed_horizons or any(int(x) <= 0 for x in self.allowed_horizons): raise ValueError("allowed_horizons must contain positive sessions")
        if not 0 <= self.risk_aversion <= 2: raise ValueError("risk_aversion must be between 0 and 2")

def _positive(value, name):
    try: number = float(value)
    except (TypeError, ValueError): raise ValueError(f"{name} must be numeric")
    if not isfinite(number) or number <= 0: raise ValueError(f"{name} must be positive and finite")
    return number

def select_holding_horizon(horizon_estimates: Iterable[dict], policy: PaperPolicy) -> dict:
    candidates = []
    for row in horizon_estimates:
        sessions = int(row["sessions"])
        if sessions not in policy.allowed_horizons: continue
        expected, risk, costs = (float(row[k]) for k in ("expected_return_pct", "risk_pct", "cost_pct"))
        if not all(isfinite(x) for x in (expected, risk, costs)) or risk < 0 or costs < 0: continue
        edge = expected - costs
        utility = edge - policy.risk_aversion * risk
        if edge > policy.min_net_edge_pct: candidates.append((utility, edge, sessions, risk, costs))
    if not candidates: return {"status":"no_trade","reason":"No allowed horizon has positive estimated net edge after costs."}
    utility, edge, sessions, risk, costs = max(candidates, key=lambda x:(x[0],x[1],-x[2]))
    if utility <= 0 and policy.optimisation != "aggressive": return {"status":"no_trade","reason":"Risk-adjusted utility is not positive."}
    return {"status":"selected","sessions":sessions,"estimated_net_edge_pct":edge,"risk_pct":risk,"estimated_cost_pct":costs,"utility_pct":utility}

def size_paper_position(*, capital_available: float, entry_price: float, stop_price: float, policy: PaperPolicy, open_planned_risk: float = 0.0) -> dict:
    cash, entry, stop = (_positive(v,n) for v,n in ((capital_available,"capital_available"),(entry_price,"entry_price"),(stop_price,"stop_price")))
    if stop >= entry: raise ValueError("long-position stop_price must be below entry_price")
    open_risk = float(open_planned_risk)
    if not isfinite(open_risk) or open_risk < 0: raise ValueError("open_planned_risk must be non-negative and finite")
    budget = policy.starting_capital * policy.max_risk_fraction
    remaining = max(0.0, budget-open_risk)
    shares = max(0,min(floor(cash/entry),floor(remaining/(entry-stop))))
    planned = shares*(entry-stop)
    return {"status":"sized" if shares else "no_trade","shares":shares,"entry_price":entry,"stop_price":stop,"capital_required":round(shares*entry,2),"planned_risk":round(planned,2),"risk_budget":round(budget,2),"remaining_risk_budget":round(remaining,2),"risk_fraction_of_starting_capital":planned/policy.starting_capital,"warning":"Planned stop risk is not a guaranteed maximum; gaps, halts and slippage can cause larger losses."}

def simulate_round_trip(*, shares: int, entry_price: float, exit_price: float, buy_cost_pct: float, sell_cost_pct: float, buy_slippage_pct: float=0.0, sell_slippage_pct: float=0.0) -> dict:
    if int(shares) != shares or shares <= 0: raise ValueError("shares must be a positive whole number")
    entry, exit_ = _positive(entry_price,"entry_price"), _positive(exit_price,"exit_price")
    rates = [float(x) for x in (buy_cost_pct,sell_cost_pct,buy_slippage_pct,sell_slippage_pct)]
    if any(not isfinite(x) or x < 0 or x >= 100 for x in rates): raise ValueError("cost and slippage percentages must be in [0, 100)")
    buy = entry*(1+(rates[0]+rates[2])/100)
    sell = exit_*(1-(rates[1]+rates[3])/100)
    gross, net, invested = shares*(exit_-entry), shares*(sell-buy), shares*buy
    return {"shares":int(shares),"entry_price":entry,"exit_price":exit_,"gross_pnl":round(gross,2),"net_pnl":round(net,2),"net_return_pct":net/invested*100 if invested else 0.0,"buy_cost_pct":rates[0],"sell_cost_pct":rates[1],"buy_slippage_pct":rates[2],"sell_slippage_pct":rates[3],"capital_deployed":round(invested,2),"paper_only":True}

def policy_snapshot(policy: PaperPolicy) -> dict:
    result=asdict(policy)
    result["risk_budget_inr"]=round(policy.starting_capital*policy.max_risk_fraction,2)
    result["execution_mode"]="paper_only"
    return result
