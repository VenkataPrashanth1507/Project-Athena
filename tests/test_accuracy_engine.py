from __future__ import annotations
import sys, unittest
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from accuracy_engine import evaluate_one, select_model, attach_point_in_time_universe
class AccuracyEngineTests(unittest.TestCase):
    def test_selector_uses_prior_window_and_deterministic_tie_break(self):
        history={"alpha":[{"precision":.4} for _ in range(60)],"beta":[{"precision":.6} for _ in range(60)]}
        self.assertEqual(select_model(history),"beta")
        history["alpha"]=[{"precision":.6} for _ in range(60)]
        self.assertEqual(select_model(history),"alpha")
    def test_selector_waits_for_full_training_window(self):
        self.assertIsNone(select_model({"alpha":[{"precision":1.0} for _ in range(59)]}))
    def test_top_k_metrics_are_calculated_from_forward_labels(self):
        day=pd.DataFrame({"SYMBOL":[f"S{i:02d}" for i in range(30)],"SERIES":["EQ"]*30,"FWD1":np.arange(30,0,-1)/100})
        result=evaluate_one(day,pd.Series(np.arange(30,0,-1),index=day.index),10)
        self.assertEqual(result["precision"],1.0)
        self.assertEqual(result["recall"],1.0)
        self.assertEqual(result["positive_hit_rate"],1.0)
    def test_pit_mapping_requires_unique_symbol_and_eq(self):
        frame=pd.DataFrame({"DATE":pd.to_datetime(["2026-07-07"]*3),"SYMBOL":["GOOD","AMBIG","GOOD"],
                            "SERIES":["EQ","EQ","BZ"],"ASSET_CLASS":["Equity"]*3})
        snap={"valid_from":pd.Timestamp("2026-07-06"),"valid_to":pd.Timestamp("2026-12-31"),"id":"2026H1",
              "mapping":{"GOOD":{"category":"Small Cap","isin":"INE123456789"}}}
        result=attach_point_in_time_universe(frame,[snap])
        self.assertTrue(bool(result.iloc[0]["PIT_ELIGIBLE"]))
        self.assertFalse(bool(result.iloc[1]["PIT_ELIGIBLE"]))
        self.assertFalse(bool(result.iloc[2]["PIT_ELIGIBLE"]))
if __name__=="__main__":unittest.main()
