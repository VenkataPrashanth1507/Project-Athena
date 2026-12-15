from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from nse_data_rights import audit_data_rights


def rights_manifest():
    return {
        "schema_version": 1,
        "authorisations": [
            {
                "source": "NSE",
                "agreement_reference": "NSE-WRITTEN-AGREEMENT-REF",
                "data_products": ["NSE_CM_EOD_BHAVCOPY", "NSE_CM_CORPORATE_ACTIONS"],
                "coverage_start": "2024-10-01",
                "coverage_end": "2026-12-31",
                "manual_legal_review_confirmed": True,
                "permissions": {
                    "internal_storage": True,
                    "ml_training": True,
                    "model_validation": True,
                    "paper_trading_simulation": False,
                },
            },
            {
                "source": "AMFI",
                "agreement_reference": "AMFI-WRITTEN-PERMISSION-REF",
                "data_products": ["AMFI_SMALL_MID_CAP_CLASSIFICATION"],
                "coverage_start": "2024-01-01",
                "coverage_end": "2026-12-31",
                "manual_legal_review_confirmed": True,
                "permissions": {
                    "internal_storage": True,
                    "ml_training": True,
                    "model_validation": True,
                    "paper_trading_simulation": False,
                },
            },
        ],
    }


class NseDataRightsTests(unittest.TestCase):
    def test_missing_manifest_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = audit_data_rights(Path(tmp), "2024-11-12", "2026-12-14")
        self.assertEqual(result["status"], "missing")
        self.assertFalse(result["training_use_verified"])
        self.assertFalse(result["paper_trading_simulation_allowed"])

    def test_all_products_and_training_permissions_are_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "data" / "rights"
            folder.mkdir(parents=True)
            (folder / "data_use_authorisations.json").write_text(
                json.dumps(rights_manifest()), encoding="utf-8"
            )
            result = audit_data_rights(root, "2024-11-12", "2026-12-14")
        self.assertEqual(result["status"], "verified_for_training_only")
        self.assertTrue(result["training_use_verified"])
        self.assertFalse(result["paper_trading_simulation_allowed"])
        self.assertEqual(len(result["covered_data_products"]), 3)
        self.assertIn("NSE-WRITTEN-AGREEMENT-REF", result["evidence_reference"])
        self.assertEqual(
            result["product_agreement_references"]["NSE_CM_CORPORATE_ACTIONS"],
            ["NSE-WRITTEN-AGREEMENT-REF"],
        )

    def test_missing_product_permission_blocks_training(self):
        payload = rights_manifest()
        payload["authorisations"][0]["permissions"]["ml_training"] = False
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "data" / "rights"
            folder.mkdir(parents=True)
            (folder / "data_use_authorisations.json").write_text(
                json.dumps(payload), encoding="utf-8"
            )
            result = audit_data_rights(root, "2024-11-12", "2026-12-14")
        self.assertFalse(result["training_use_verified"])
        self.assertEqual(result["status"], "blocked_incomplete_or_unverified")
        self.assertTrue(result["errors"])

    def test_manual_review_and_complete_date_coverage_are_mandatory(self):
        payload = rights_manifest()
        payload["authorisations"][1]["manual_legal_review_confirmed"] = False
        payload["authorisations"][0]["coverage_end"] = "2026-12-10"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "data" / "rights"
            folder.mkdir(parents=True)
            (folder / "data_use_authorisations.json").write_text(
                json.dumps(payload), encoding="utf-8"
            )
            result = audit_data_rights(root, "2024-11-12", "2026-12-14")
        self.assertFalse(result["training_use_verified"])
        self.assertTrue(any("does not cover the complete" in x for x in result["errors"]))
        self.assertTrue(any("manually reviewed" in x for x in result["errors"]))

    def test_simulation_requires_an_explicit_separate_permission(self):
        payload = rights_manifest()
        for record in payload["authorisations"]:
            record["permissions"]["paper_trading_simulation"] = True
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "data" / "rights"
            folder.mkdir(parents=True)
            (folder / "data_use_authorisations.json").write_text(
                json.dumps(payload), encoding="utf-8"
            )
            result = audit_data_rights(root, "2024-11-12", "2026-12-14")
        self.assertTrue(result["training_use_verified"])
        self.assertTrue(result["paper_trading_simulation_allowed"])
        self.assertEqual(result["status"], "verified_for_training_and_simulation")


if __name__ == "__main__":
    unittest.main()
