import sys,unittest
from pathlib import Path
import numpy as np,pandas as pd
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"scripts"))
from indian_prediction_model import *
def make_panel(nd=155,ns=15):
 rng=np.random.default_rng(17);rows=[]
 for d in pd.bdate_range("2025-01-01",periods=nd):
  for s in range(ns):
   x={c:float(rng.normal()) for c in FEATURES}
   x.update(DATE=d,SYMBOL=f"S{s:03d}",SERIES="EQ",ISIN=f"INE{s:09d}",PIT_ELIGIBLE=True,MARKET_CAP_CLASS="Small Cap" if s%2 else "Mid Cap",ASSET_CLASS="Equity",CORPORATE_ACTION_ADJUSTED=True,FWD1_ADJ=.002*x["RET1"]+.001*x["REL_VOL20"]+rng.normal(0,.02))
   rows.append(x)
 return pd.DataFrame(rows)
class ModelTests(unittest.TestCase):
 def test_fail_closed_universe(self):
  p=make_panel(3,3);p.loc[p.SYMBOL.eq("S000"),"SERIES"]="BE";p.loc[p.SYMBOL.eq("S001"),"PIT_ELIGIBLE"]=False;p.loc[p.SYMBOL.eq("S002"),"CORPORATE_ACTION_ADJUSTED"]=False
  self.assertTrue(validate_panel(p).empty)
 def test_duplicates_rejected(self):
  p=make_panel(2,2);p=pd.concat([p,p.iloc[[0]]])
  with self.assertRaisesRegex(ValueError,"Duplicate"):validate_panel(p)
 def test_walk_forward_is_chronological_and_benchmarked(self):
  r=walk_forward_validate(make_panel(),ModelPolicy(80,20,5,5))
  self.assertEqual(r["status"],"evaluated");self.assertIn("ensemble",r["methods"])
  for split in r["splits"]:self.assertLess(split["train_end"],split["test_start"])
 def test_prediction_has_no_unvalidated_probabilities(self):
  r=fit_latest_ensemble(make_panel(),ModelPolicy(80,20,5,5))
  self.assertEqual(r["status"],"research_rank_only");self.assertIsNone(r["probabilities"]);self.assertIsNone(r["predicted_returns"])
 def test_gate_requires_holdout_and_data_quality(self):
  r=release_gate(point_in_time_universe_audited=True,corporate_actions_adjusted=True,out_of_sample_sessions=100,beats_best_baseline=True,locked_holdout_passed=True)
  self.assertTrue(r["ready"]);self.assertFalse(r["probabilities_allowed"])
if __name__=="__main__":unittest.main()
