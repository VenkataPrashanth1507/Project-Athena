from __future__ import annotations
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from run_indian_model_challenger import FEATURES, preflight

class ModelTrainingPreflightTests(unittest.TestCase):
    def test_unadjusted_audit_panel_is_blocked(self):
        columns = {
            "DATE", "SYMBOL", "SERIES", "RET1", "RET5", "RET20",
            "REL_VOL20", "REL_TURN20", "BREAK20", "FWD1_RAW_UNADJUSTED",
            "CORPORATE_ACTION_ADJUSTED",
        }
        result = preflight(columns, 1000)
        self.assertFalse(result["ready"])
        self.assertIn("ISIN", result["missing_columns"])
        self.assertIn("FWD1_ADJ", result["missing_columns"])
        self.assertTrue(any("ISIN mapping" in reason for reason in result["reasons"]))
        self.assertTrue(any("corporate-action-adjusted" in reason for reason in result["reasons"]))

    def test_complete_schema_passes_preflight(self):
        columns = {
            "DATE", "SYMBOL", "SERIES", "ISIN", "PIT_ELIGIBLE",
            "MARKET_CAP_CLASS", "ASSET_CLASS", "CORPORATE_ACTION_ADJUSTED",
            "FWD1_ADJ", *FEATURES,
        }
        result = preflight(columns, 1000)
        self.assertTrue(result["ready"])
        self.assertEqual(result["missing_columns"], [])

    def test_present_but_unverified_values_are_blocked(self):
        columns = {
            "DATE", "SYMBOL", "SERIES", "ISIN", "PIT_ELIGIBLE",
            "MARKET_CAP_CLASS", "ASSET_CLASS", "CORPORATE_ACTION_ADJUSTED",
            "FWD1_ADJ", *FEATURES,
        }
        import pandas as pd
        row = {column: 1.0 for column in columns}
        row.update({
            "DATE": "2026-12-01", "SYMBOL": "ABC", "SERIES": "EQ",
            "ISIN": None, "PIT_ELIGIBLE": False,
            "MARKET_CAP_CLASS": "Unverified", "ASSET_CLASS": "Equity",
            "CORPORATE_ACTION_ADJUSTED": False, "FWD1_ADJ": None,
        })
        result = preflight(columns, 1, pd.DataFrame([row]))
        self.assertFalse(result["ready"])
        self.assertEqual(result["value_checks"]["valid_isin_rows"], 0)
        self.assertEqual(result["value_checks"]["pit_eligible_rows"], 0)
        self.assertTrue(any("no valid Indian ISIN" in reason for reason in result["reasons"]))
        self.assertTrue(any("PIT_ELIGIBLE" in reason for reason in result["reasons"]))
        self.assertTrue(any("corporate-action-adjusted" in reason for reason in result["reasons"]))

    def test_verified_values_pass_value_checks(self):
        columns = {
            "DATE", "SYMBOL", "SERIES", "ISIN", "PIT_ELIGIBLE",
            "MARKET_CAP_CLASS", "ASSET_CLASS", "CORPORATE_ACTION_ADJUSTED",
            "FWD1_ADJ", *FEATURES,
        }
        import pandas as pd
        row = {column: 0.5 for column in columns}
        row.update({
            "DATE": "2026-12-01", "SYMBOL": "ABC", "SERIES": "EQ",
            "ISIN": "INE123A01010", "PIT_ELIGIBLE": True,
            "MARKET_CAP_CLASS": "Small Cap", "ASSET_CLASS": "Equity",
            "CORPORATE_ACTION_ADJUSTED": True, "FWD1_ADJ": 0.025,
        })
        result = preflight(columns, 1, pd.DataFrame([row]))
        self.assertTrue(result["ready"])
        self.assertEqual(result["value_checks"]["valid_isin_rows"], 1)
        self.assertEqual(result["value_checks"]["pit_eligible_rows"], 1)
        self.assertEqual(result["value_checks"]["corporate_action_adjusted_rows"], 1)

    def test_empty_panel_is_blocked(self):
        columns = {
            "DATE", "SYMBOL", "SERIES", "ISIN", "PIT_ELIGIBLE",
            "MARKET_CAP_CLASS", "ASSET_CLASS", "CORPORATE_ACTION_ADJUSTED",
            "FWD1_ADJ", *FEATURES,
        }
        result = preflight(columns, 0)
        self.assertFalse(result["ready"])
        self.assertTrue(any("no rows" in reason for reason in result["reasons"]))

if __name__ == "__main__":
    unittest.main()
