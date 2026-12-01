import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from paper_trading import PaperPolicy, select_holding_horizon, size_paper_position, simulate_round_trip

class PaperTradingTests(unittest.TestCase):
    def setUp(self): self.policy=PaperPolicy()
    def test_budget_is_120(self): self.assertEqual(self.policy.starting_capital*self.policy.max_risk_fraction,120)
    def test_size_respects_cash_and_risk(self):
        r=size_paper_position(capital_available=6000,entry_price=100,stop_price=96,policy=self.policy)
        self.assertEqual((r["shares"],r["planned_risk"]),(30,120))
    def test_open_risk_reduces_remaining_budget(self):
        r=size_paper_position(capital_available=6000,entry_price=100,stop_price=96,policy=self.policy,open_planned_risk=40)
        self.assertEqual((r["shares"],r["planned_risk"]),(20,80))
    def test_stop_must_be_below_entry(self):
        with self.assertRaises(ValueError): size_paper_position(capital_available=6000,entry_price=100,stop_price=101,policy=self.policy)
    def test_horizon_is_model_selected_by_risk_adjusted_edge(self):
        rows=[{"sessions":1,"expected_return_pct":1.0,"risk_pct":1.0,"cost_pct":.2},{"sessions":3,"expected_return_pct":2.4,"risk_pct":1.2,"cost_pct":.3},{"sessions":5,"expected_return_pct":2.5,"risk_pct":2.0,"cost_pct":.4}]
        self.assertEqual(select_holding_horizon(rows,self.policy)["sessions"],3)
    def test_no_positive_edge_means_no_trade(self):
        r=select_holding_horizon([{"sessions":1,"expected_return_pct":.1,"risk_pct":.1,"cost_pct":.2}],self.policy)
        self.assertEqual(r["status"],"no_trade")
    def test_costs_reduce_pnl(self):
        r=simulate_round_trip(shares=10,entry_price=100,exit_price=110,buy_cost_pct=.1,sell_cost_pct=.1,buy_slippage_pct=.05,sell_slippage_pct=.05)
        self.assertLess(r["net_pnl"],r["gross_pnl"])
        self.assertTrue(r["paper_only"])
    def test_fractional_shares_rejected(self):
        with self.assertRaises(ValueError): simulate_round_trip(shares=1.5,entry_price=100,exit_price=110,buy_cost_pct=0,sell_cost_pct=0)

if __name__=="__main__": unittest.main()
