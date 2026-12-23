from __future__ import annotations

import sys
import unittest
from pathlib import Path

import pandas as pd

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
        "PIT_MAPPING_STATUS": "verified_small_mid_eq",
        "MARKET_CAP_CLASS": "Small Cap",
        "ASSET_CLASS": "Equity",
        "CORPORATE_ACTION_ADJUSTED": True,
        "FWD1_CLOSE_TO_CLOSE": 0.03,
        "FWD1_OPEN_TO_CLOSE": 0.025,
        "DATA_PROVIDER": "NSE_BHAVCOPY_ARCHIVE",
        "DATA_RIGHTS_VERIFIED": True,
        "DATA_RIGHTS_EVIDENCE": "NSE-LICENSE-REFERENCE-TEST",
        "DATA_RIGHTS_SCOPE": "private individual research only",
        "UNIVERSE_COVERAGE_VERIFIED": True,
        "CORPORATE_ACTION_COVERAGE_VERIFIED": True,
    })
    return row


class ModelTrainingPreflightTests(unittest.TestCase):
    def test_complete_nse_panel_with_explicit_rights_evidence_passes(self):
        row = valid_training_row()
        dates = pd.bdate_range("2026-01-01", periods=145)
        panel = pd.DataFrame([
            {**row, "DATE": day.date().isoformat()} for day in dates
        ])
        result = preflight(set(panel.columns), len(panel), panel)
        self.assertTrue(result["ready"], result["reasons"])
        self.assertEqual(result["missing_columns"], [])
        self.assertEqual(result["value_checks"]["nse_bhavcopy_provider_rows"], 145)
        self.assertEqual(result["value_checks"]["data_rights_verified_rows"], 145)
        self.assertEqual(result["value_checks"]["data_rights_evidence_rows"], 145)
        self.assertEqual(result["value_checks"]["eligible_label_sessions"], 145)

    def test_close_to_close_is_diagnostic_not_the_training_target(self):
        row = valid_training_row()
        row["FWD1_CLOSE_TO_CLOSE"] = None
        dates = pd.bdate_range("2026-01-01", periods=145)
        panel = pd.DataFrame([
            {**row, "DATE": day.date().isoformat()} for day in dates
        ])
        result = preflight(set(panel.columns), len(panel), panel)
        self.assertTrue(result["ready"], result["reasons"])
        self.assertEqual(result["value_checks"]["eligible_label_sessions"], 145)
        self.assertEqual(result["value_checks"]["non_null_close_to_close_gainer_target_rows"], 0)
        self.assertEqual(result["value_checks"]["non_null_open_to_close_entry_rows"], 145)

    def test_close_to_close_cannot_substitute_for_missing_open_to_close_target(self):
        row = valid_training_row()
        row["FWD1_OPEN_TO_CLOSE"] = None
        dates = pd.bdate_range("2026-01-01", periods=145)
        panel = pd.DataFrame([
            {**row, "DATE": day.date().isoformat()} for day in dates
        ])
        result = preflight(set(panel.columns), len(panel), panel)
        self.assertFalse(result["ready"])
        self.assertEqual(result["value_checks"]["eligible_label_sessions"], 0)
        self.assertTrue(any("open-to-close" in reason.lower() or "no rows simultaneously pass" in reason.lower()
                            for reason in result["reasons"]))

    def test_upstox_private_research_panel_passes_provider_and_scope_gate(self):
        row = valid_training_row()
        row["DATA_PROVIDER"] = "UPSTOX_HISTORICAL_CANDLE_V3"
        row["DATA_RIGHTS_EVIDENCE"] = "https://upstox.com/developer/api-documentation/api-usage-policy/"
        row["DATA_RIGHTS_SCOPE"] = "Private individual research only; no public display or redistribution."
        dates = pd.bdate_range("2026-01-01", periods=145)
        panel = pd.DataFrame([
            {**row, "DATE": day.date().isoformat()} for day in dates
        ])
        result = preflight(set(panel.columns), len(panel), panel)
        self.assertTrue(result["ready"], result["reasons"])
        self.assertEqual(result["value_checks"]["upstox_provider_rows"], 145)
        self.assertEqual(result["value_checks"]["private_use_scope_rows"], 145)

    def test_upstox_unverified_corporate_action_coverage_is_blocked(self):
        row = valid_training_row()
        row["DATA_PROVIDER"] = "UPSTOX_HISTORICAL_CANDLE_V3"
        row["DATA_RIGHTS_EVIDENCE"] = "https://upstox.com/developer/api-documentation/api-usage-policy/"
        row["CORPORATE_ACTION_COVERAGE_VERIFIED"] = False
        result = preflight(set(row), 1, pd.DataFrame([row]))
        self.assertFalse(result["ready"])
        self.assertEqual(result["value_checks"]["verified_corporate_action_coverage_rows"], 0)
        self.assertTrue(any("corporate-action coverage is not independently verified" in reason for reason in result["reasons"]))

    def test_upstox_incomplete_instrument_universe_is_blocked(self):
        row = valid_training_row()
        row["DATA_PROVIDER"] = "UPSTOX_HISTORICAL_CANDLE_V3"
        row["DATA_RIGHTS_EVIDENCE"] = "https://upstox.com/developer/api-documentation/api-usage-policy/"
        row["UNIVERSE_COVERAGE_VERIFIED"] = False
        result = preflight(set(row), 1, pd.DataFrame([row]))
        self.assertFalse(result["ready"])
        self.assertEqual(result["value_checks"]["complete_upstox_universe_rows"], 0)
        self.assertTrue(any("universe is incomplete" in reason for reason in result["reasons"]))

    def test_upstox_requires_exact_policy_evidence_reference(self):
        row = valid_training_row()
        row["DATA_PROVIDER"] = "UPSTOX_HISTORICAL_CANDLE_V3"
        row["DATA_RIGHTS_EVIDENCE"] = "https://example.com/permission"
        result = preflight(set(row), 1, pd.DataFrame([row]))
        self.assertFalse(result["ready"])
        self.assertTrue(any("licence/permission evidence" in reason for reason in result["reasons"]))

    def test_upstox_without_private_scope_is_blocked(self):
        row = valid_training_row()
        row["DATA_PROVIDER"] = "UPSTOX_HISTORICAL_CANDLE_V3"
        row["DATA_RIGHTS_SCOPE"] = "public dashboard redistribution"
        result = preflight(set(row), 1, pd.DataFrame([row]))
        self.assertFalse(result["ready"])
        self.assertTrue(any("private individual research only" in reason for reason in result["reasons"]))

    def test_nse_panel_without_rights_evidence_is_blocked(self):
        row = valid_training_row()
        row["DATA_RIGHTS_VERIFIED"] = False
        row["DATA_RIGHTS_EVIDENCE"] = ""
        result = preflight(set(row), 1, pd.DataFrame([row]))
        self.assertFalse(result["ready"])
        self.assertTrue(any("licence/permission evidence" in reason for reason in result["reasons"]))

    def test_pit_boolean_without_verified_mapping_status_is_blocked(self):
        row = valid_training_row()
        row["PIT_MAPPING_STATUS"] = "ambiguous_symbol_mapping"
        dates = pd.bdate_range("2026-01-01", periods=145)
        panel = pd.DataFrame([
            {**row, "DATE": day.date().isoformat()} for day in dates
        ])
        result = preflight(set(panel.columns), len(panel), panel)
        self.assertFalse(result["ready"])
        self.assertEqual(result["value_checks"]["verified_pit_status_rows"], 0)
        self.assertTrue(any("PIT_ELIGIBLE" in reason for reason in result["reasons"]))

    def test_required_feature_with_no_values_is_blocked(self):
        row = valid_training_row()
        dates = pd.bdate_range("2026-01-01", periods=145)
        panel = pd.DataFrame([
            {**row, "DATE": day.date().isoformat()} for day in dates
        ])
        panel["RSI14"] = float("nan")
        result = preflight(set(panel.columns), len(panel), panel)
        self.assertFalse(result["ready"])
        self.assertTrue(any("RSI14" in reason for reason in result["reasons"]))
        self.assertEqual(result["value_checks"]["feature_non_null_rows"]["RSI14"], 0)

    def test_preflight_excludes_sparse_rows_but_keeps_complete_rows(self):
        dates = pd.bdate_range("2026-01-01", periods=145)
        rows = []
        for day in dates:
            sparse = valid_training_row()
            sparse["SYMBOL"] = "SPARSE"
            for feature in FEATURES[:5]:
                sparse[feature] = float("nan")
            complete = valid_training_row()
            complete["SYMBOL"] = "COMPLETE"
            rows.extend([
                {**sparse, "DATE": day.date().isoformat()},
                {**complete, "DATE": day.date().isoformat()},
            ])
        result = preflight(set(rows[0]), len(rows), pd.DataFrame(rows))
        self.assertTrue(result["ready"], result["reasons"])
        self.assertEqual(result["value_checks"]["minimum_model_feature_coverage"], 0.75)
        self.assertEqual(result["value_checks"]["model_feature_coverage_rows"], 145)
        self.assertEqual(result["value_checks"]["model_eligible_rows"], 145)
        self.assertEqual(result["value_checks"]["model_eligible_sessions"], 145)

    def test_preflight_blocks_when_all_rows_have_sparse_features(self):
        dates = pd.bdate_range("2026-01-01", periods=145)
        rows = []
        for day in dates:
            row = valid_training_row()
            for feature in FEATURES[:5]:
                row[feature] = float("nan")
            rows.append({**row, "DATE": day.date().isoformat()})
        result = preflight(set(rows[0]), len(rows), pd.DataFrame(rows))
        self.assertFalse(result["ready"])
        self.assertEqual(result["value_checks"]["model_feature_coverage_rows"], 0)
        self.assertTrue(any("75%" in reason for reason in result["reasons"]))

    def test_legacy_or_non_nse_provider_is_blocked(self):
        row = valid_training_row()
        row["DATA_PROVIDER"] = "Yahoo Finance"
        result = preflight(set(row), 1, pd.DataFrame([row]))
        self.assertFalse(result["ready"])
        self.assertTrue(any("official NSE historical Bhavcopy" in reason for reason in result["reasons"]))

    def test_unverified_identity_and_adjustment_values_are_blocked(self):
        row = valid_training_row()
        row.update({
            "ISIN": None, "PIT_ELIGIBLE": False,
            "MARKET_CAP_CLASS": "Unverified",
            "CORPORATE_ACTION_ADJUSTED": False, "FWD1_CLOSE_TO_CLOSE": None, "FWD1_OPEN_TO_CLOSE": None,
        })
        result = preflight(set(row), 1, pd.DataFrame([row]))
        self.assertFalse(result["ready"])
        self.assertEqual(result["value_checks"]["valid_isin_rows"], 0)
        self.assertEqual(result["value_checks"]["pit_eligible_rows"], 0)
        self.assertTrue(any("no valid Indian ISIN" in reason for reason in result["reasons"]))
        self.assertTrue(any("PIT_ELIGIBLE" in reason for reason in result["reasons"]))
        self.assertTrue(any("corporate-action-adjusted" in reason for reason in result["reasons"]))

    def test_missing_panel_rows_are_blocked_even_if_schema_is_present(self):
        result = preflight({"DATE", "DATA_PROVIDER", "DATA_RIGHTS_VERIFIED", "DATA_RIGHTS_EVIDENCE"}, 0)
        self.assertFalse(result["ready"])
        self.assertTrue(any("no rows" in reason for reason in result["reasons"]))

    def test_schema_without_actual_provider_values_is_blocked(self):
        row = valid_training_row()
        result = preflight(set(row), 1)
        self.assertFalse(result["ready"])
        self.assertTrue(any("actual panel rows" in reason for reason in result["reasons"]))

    def test_missing_rights_evidence_column_is_reported(self):
        row = valid_training_row()
        row.pop("DATA_RIGHTS_EVIDENCE")
        result = preflight(set(row), 1, pd.DataFrame([row]))
        self.assertFalse(result["ready"])
        self.assertIn("DATA_RIGHTS_EVIDENCE", result["missing_columns"])


if __name__ == "__main__":
    unittest.main()
