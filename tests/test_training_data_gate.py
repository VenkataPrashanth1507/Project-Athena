from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from indian_prediction_model import FEATURES
from training_data_gate import evaluate_training_admission


def make_panel(sessions: int = 150) -> pd.DataFrame:
    dates = pd.bdate_range("2025-01-01", periods=sessions)
    rows = []
    for date in dates:
        for security_number in range(25):
            row = {
                "DATE": date,
                "SYMBOL": f"TEST{security_number:02d}",
                "SERIES": "EQ",
                "ISIN": f"INE{security_number:09d}",
                "PIT_ELIGIBLE": True,
                "MARKET_CAP_CLASS": "Small Cap",
                "ASSET_CLASS": "Equity",
                "CORPORATE_ACTION_ADJUSTED": True,
                "FWD1_ADJ": 0.01,
            }
            row.update({feature: 0.25 for feature in FEATURES})
            rows.append(row)
    return pd.DataFrame(rows)


class TrainingDataGateTests(unittest.TestCase):
    def _write_inputs(self, root: Path, panel: pd.DataFrame, readiness_overrides=None):
        panel_path = root / "panel.parquet"
        readiness_path = root / "training_readiness.json"
        panel.to_parquet(panel_path, index=False)
        readiness = {
            "schema_version": 1,
            "nse_source_provenance": {
                "all_verified": True, "checked": 150, "expected": 150,
                "missing": [], "mismatched": [],
            },
            "amfi_history": {
                "valid": True, "snapshots": 5, "expected_snapshots": 5,
                "valid_snapshots": 5, "errors": [],
            },
            "security_master_history": {
                "valid": True, "expected_sessions": 150,
                "collected_sessions": 150, "verified_sessions": 150,
                "missing_sessions": [], "errors": [],
            },
            "dataset": {
                "path": "panel.parquet",
                "rows": len(panel),
                "sha256": hashlib.sha256(panel_path.read_bytes()).hexdigest(),
                "forward_labels_are_corporate_action_adjusted": True,
                "historical_isin_mapping_verified": True,
                "point_in_time_category_join_verified": True,
                "point_in_time_feature_policy_verified": True,
                "target_policy_verified": True,
                "source_lineage_verified": True,
                "eligible_universe_coverage_verified": True,
                "source_usage_rights_verified": True,
                "licence_reference": "TEST-FIXTURE-LICENCE",
                "usage_scope": "synthetic test fixture only",
            },
            "model_training": {
                "status": "ready_for_training",
                "training_started": False,
                "eligible_rows": len(panel),
                "reasons": [],
            },
        }
        if readiness_overrides:
            for key, value in readiness_overrides.items():
                readiness[key] = value
        readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
        return panel_path, readiness_path

    def test_complete_audited_panel_is_admitted(self):
        with tempfile.TemporaryDirectory() as tmp:
            panel_path, readiness_path = self._write_inputs(Path(tmp), make_panel())
            result = evaluate_training_admission(panel_path, readiness_path)
            self.assertTrue(result["admitted"])
            self.assertEqual(result["decision"], "ADMIT")

    def test_current_audit_only_panel_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            panel = make_panel()
            panel["PIT_ELIGIBLE"] = False
            panel["CORPORATE_ACTION_ADJUSTED"] = False
            panel["ISIN"] = None
            panel["FWD1_ADJ"] = np.nan
            panel_path, readiness_path = self._write_inputs(Path(tmp), panel)
            readiness = json.loads(readiness_path.read_text(encoding="utf-8"))
            readiness["model_training"] = {
                "status": "blocked_data_quality",
                "training_started": False,
                "eligible_rows": 0,
                "reasons": ["Historical identity and adjusted target are missing."],
            }
            for flag in (
                "forward_labels_are_corporate_action_adjusted",
                "historical_isin_mapping_verified",
                "point_in_time_category_join_verified",
                "point_in_time_feature_policy_verified",
                "target_policy_verified",
                "source_lineage_verified",
                "eligible_universe_coverage_verified",
            ):
                readiness["dataset"][flag] = False
            readiness["dataset"]["source_usage_rights_verified"] = False
            readiness["dataset"]["licence_reference"] = None
            readiness["dataset"]["usage_scope"] = None
            readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
            result = evaluate_training_admission(panel_path, readiness_path)
            self.assertFalse(result["admitted"])
            self.assertEqual(result["decision"], "REJECT")

    def test_tampered_panel_is_rejected_even_when_readiness_claims_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            panel_path, readiness_path = self._write_inputs(Path(tmp), make_panel())
            changed = pd.read_parquet(panel_path)
            changed.loc[0, "FWD1_ADJ"] = 0.90
            changed.to_parquet(panel_path, index=False)
            result = evaluate_training_admission(panel_path, readiness_path)
            self.assertFalse(result["admitted"])
            self.assertIn("dataset_binding", [item["name"] for item in result["gates"] if not item["passed"]])

    def test_unknown_truthy_strings_do_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            panel = make_panel()
            panel["PIT_ELIGIBLE"] = "unknown"
            panel_path, readiness_path = self._write_inputs(Path(tmp), panel)
            result = evaluate_training_admission(panel_path, readiness_path)
            self.assertFalse(result["admitted"])

    def test_missing_source_training_rights_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            panel_path, readiness_path = self._write_inputs(Path(tmp), make_panel())
            readiness = json.loads(readiness_path.read_text(encoding="utf-8"))
            readiness["dataset"]["source_usage_rights_verified"] = False
            readiness["dataset"]["licence_reference"] = None
            readiness["dataset"]["usage_scope"] = None
            readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
            result = evaluate_training_admission(panel_path, readiness_path)
            self.assertFalse(result["admitted"])
            self.assertIn("source_usage_rights", [item["name"] for item in result["gates"] if not item["passed"]])

    def test_insufficient_history_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            panel_path, readiness_path = self._write_inputs(Path(tmp), make_panel(100))
            result = evaluate_training_admission(panel_path, readiness_path)
            self.assertFalse(result["admitted"])
            self.assertIn("chronological_history", [item["name"] for item in result["gates"] if not item["passed"]])


if __name__ == "__main__":
    unittest.main()
