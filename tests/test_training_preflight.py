from __future__ import annotations
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from run_indian_model_challenger import FEATURES, preflight


def valid_training_row():
    row = {column: 0.5 for column in FEATURES}
    row.update({
        "DATE": "2026-12-01",
        "SYMBOL": "ABC",
        "SERIES": "EQ",
        "ISIN": "INE123A01010",
        "PIT_ELIGIBLE": True,
        "MARKET_CAP_CLASS": "Small Cap",
        "ASSET_CLASS": "Equity",
        "CORPORATE_ACTION_ADJUSTED": True,
        "FWD1_OPEN_TO_CLOSE": 0.025,
        "DATA_PROVIDER": "Upstox",
        "DATA_RIGHTS_VERIFIED": True,
    })
    return row


class ModelTrainingPreflightTests(unittest.TestCase):
    def test_unadjusted_nse_audit_panel_is_blocked(self):
        columns = {
            "DATE", "SYMBOL", "SERIES", "RET1", "RET5", "RET20",
            "REL_VOL20", "REL_TURN20", "BREAK20", "FWD1_RAW_UNADJUSTED",
            "CORPORATE_ACTION_ADJUSTED",
        }
        result = preflight(columns, 1000)
        self.assertFalse(result["ready"])
        self.assertIn("ISIN", result["missing_columns"])
        self.assertIn("FWD1_OPEN_TO_CLOSE", result["missing_columns"])
        self.assertIn("DATA_PROVIDER", result["missing_columns"])
        self.assertTrue(any("ISIN mapping" in reason for reason in result["reasons"]))
        self.assertTrue(any("Upstox" in reason for reason in result["reasons"]))

    def test_complete_schema_with_upstox_provenance_passes_preflight(self):
        import pandas as pd
        row = valid_training_row()
        result = preflight(set(row), 1, pd.DataFrame([row]))
        self.assertTrue(result["ready"])
        self.assertEqual(result["missing_columns"], [])
        self.assertEqual(result["value_checks"]["upstox_provider_rows"], 1)
        self.assertEqual(result["value_checks"]["data_rights_verified_rows"], 1)

    def test_nse_price_panel_is_rejected_even_when_other_fields_are_valid(self):
        import pandas as pd
        row = valid_training_row()
        row["DATA_PROVIDER"] = "NSE"
        result = preflight(set(row), 1, pd.DataFrame([row]))
        self.assertFalse(result["ready"])
        self.assertTrue(any("NSE-derived price panels are not eligible" in reason for reason in result["reasons"]))

    def test_unverified_provider_rights_are_rejected(self):
        import pandas as pd
        row = valid_training_row()
        row["DATA_RIGHTS_VERIFIED"] = False
        result = preflight(set(row), 1, pd.DataFrame([row]))
        self.assertFalse(result["ready"])
        self.assertTrue(any("private-use data-rights" in reason for reason in result["reasons"]))

    def test_present_but_unverified_identity_and_adjustment_values_are_blocked(self):
        import pandas as pd
        row = valid_training_row()
        row.update({
            "ISIN": None, "PIT_ELIGIBLE": False,
            "MARKET_CAP_CLASS": "Unverified",
            "CORPORATE_ACTION_ADJUSTED": False, "FWD1_OPEN_TO_CLOSE": None,
        })
        result = preflight(set(row), 1, pd.DataFrame([row]))
        self.assertFalse(result["ready"])
        self.assertEqual(result["value_checks"]["valid_isin_rows"], 0)
        self.assertEqual(result["value_checks"]["pit_eligible_rows"], 0)
        self.assertTrue(any("no valid Indian ISIN" in reason for reason in result["reasons"]))
        self.assertTrue(any("PIT_ELIGIBLE" in reason for reason in result["reasons"]))
        self.assertTrue(any("corporate-action-adjusted" in reason for reason in result["reasons"]))

    def test_missing_panel_rows_are_blocked_even_if_schema_is_present(self):
        result = preflight({"DATE", "DATA_PROVIDER", "DATA_RIGHTS_VERIFIED"}, 0)
        self.assertFalse(result["ready"])
        self.assertTrue(any("no rows" in reason for reason in result["reasons"]))

    def test_schema_without_actual_provider_values_is_blocked(self):
        row = valid_training_row()
        result = preflight(set(row), 1)
        self.assertFalse(result["ready"])
        self.assertTrue(any("actual panel rows" in reason for reason in result["reasons"]))


if __name__ == "__main__":
    unittest.main()
