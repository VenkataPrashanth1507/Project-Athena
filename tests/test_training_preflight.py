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
