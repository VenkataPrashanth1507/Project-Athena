from __future__ import annotations

import base64
import gzip
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import load_private_training_inputs as loader  # noqa: E402


class PrivateTrainingInputTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        sessions = {"2026-12-14": {}, "2026-12-15": {}}
        (self.data / "manifest.json").write_text(
            json.dumps({"sessions": sessions}), encoding="utf-8"
        )

    def tearDown(self):
        self.tmp.cleanup()

    def rights_payload(self):
        products = [
            "NSE_CM_EOD_BHAVCOPY",
            "NSE_CM_CORPORATE_ACTIONS",
            "AMFI_SMALL_MID_CAP_CLASSIFICATION",
        ]
        records = []
        for product in products:
            records.append({
                "source": "NSE" if product.startswith("NSE_") else "AMFI",
                "agreement_reference": f"reviewed-{product}",
                "data_products": [product],
                "coverage_start": "2026-12-14",
                "coverage_end": "2026-12-15",
                "manual_legal_review_confirmed": True,
                "permissions": {
                    "internal_storage": True,
                    "ml_training": True,
                    "model_validation": True,
                    "paper_trading_simulation": False,
                },
            })
        return {"schema_version": 1, "authorisations": records}

    @staticmethod
    def encoded_actions(start="2026-12-14", end="2026-12-15"):
        payload = {
            "source": "NSE_AUTHORISED_EXPORT",
            "from_date": start,
            "to_date": end,
            "coverage_complete": True,
            "actions": [{
                "symbol": "TESTCO", "series": "EQ", "exDate": "2026-12-15",
                "purpose": "Bonus 1:2", "remarks": "", "faceVal": 10,
            }],
        }
        raw = json.dumps(payload).encode("utf-8")
        return base64.b64encode(gzip.compress(raw)).decode("ascii")

    def fake_modules(self, rights_ok=True):
        rights_module = types.ModuleType("nse_data_rights")

        def audit_data_rights(root, start, end):
            if not (Path(root) / "data" / "rights" / "data_use_authorisations.json").exists():
                return {
                    "status": "missing",
                    "training_use_verified": False,
                    "product_agreement_references": {},
                }
            return {
                "status": "verified_for_training_only" if rights_ok else "blocked_incomplete_or_unverified",
                "training_use_verified": rights_ok,
                "product_agreement_references": {
                    "NSE_CM_CORPORATE_ACTIONS": ["reviewed-NSE_CM_CORPORATE_ACTIONS"]
                } if rights_ok else {},
            }

        rights_module.audit_data_rights = audit_data_rights

        actions_module = types.ModuleType("nse_corporate_actions")

        def import_authorised_export(root, input_path, start, end, evidence):
            payload = json.loads(Path(input_path).read_text(encoding="utf-8"))
            folder = Path(root) / "data" / "corporate_actions"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "nse_equity_actions.json").write_text(json.dumps({
                "schema_version": 1,
                "source": payload["source"],
                "from_date": start.isoformat(),
                "to_date": end.isoformat(),
                "actions": payload["actions"],
            }), encoding="utf-8")
            report = {
                "schema_version": 1,
                "source": payload["source"],
                "from_date": start.isoformat(),
                "to_date": end.isoformat(),
                "complete": True,
                "rows_returned": len(payload["actions"]),
                "rights_evidence": evidence,
            }
            (folder / "coverage.json").write_text(json.dumps(report), encoding="utf-8")
            return report

        actions_module.import_authorised_export = import_authorised_export
        return {
            "nse_data_rights": rights_module,
            "nse_corporate_actions": actions_module,
        }

    def call_prepare(self, env, rights_ok=True):
        with patch.dict(sys.modules, self.fake_modules(rights_ok=rights_ok)):
            return loader.prepare(self.root, env=env)

    def test_missing_private_inputs_never_fabricate_evidence(self):
        result = self.call_prepare(env={})
        self.assertEqual(result["rights_status"], "missing")
        self.assertFalse(result["rights_training_verified"])
        self.assertFalse((self.data / "rights" / "data_use_authorisations.json").exists())
        self.assertFalse((self.data / "corporate_actions" / "coverage.json").exists())

    def test_rights_and_compressed_action_export_are_loaded_ephemerally(self):
        env = {
            loader.RIGHTS_ENV: json.dumps(self.rights_payload()),
            loader.ACTIONS_ENV: self.encoded_actions(),
        }
        result = self.call_prepare(env=env)
        self.assertTrue(result["rights_training_verified"])
        self.assertEqual(result["corporate_action_export"], "loaded_ephemerally")
        coverage = json.loads(
            (self.data / "corporate_actions" / "coverage.json").read_text()
        )
        self.assertTrue(coverage["complete"])
        self.assertEqual(
            coverage["rights_evidence"], "reviewed-NSE_CM_CORPORATE_ACTIONS"
        )
        self.assertEqual(coverage["from_date"], "2026-12-14")
        self.assertEqual(coverage["to_date"], "2026-12-15")

    def test_action_export_is_rejected_without_complete_rights(self):
        with self.assertRaisesRegex(ValueError, "rights audit did not pass"):
            self.call_prepare(env={loader.ACTIONS_ENV: self.encoded_actions()})
        self.assertFalse((self.data / "corporate_actions" / "coverage.json").exists())

    def test_action_export_must_match_exact_panel_window(self):
        env = {
            loader.RIGHTS_ENV: json.dumps(self.rights_payload()),
            loader.ACTIONS_ENV: self.encoded_actions(start="2026-12-13"),
        }
        with self.assertRaisesRegex(
            ValueError, "exactly 2026-12-14 through 2026-12-15"
        ):
            self.call_prepare(env=env)

    def test_plain_or_corrupt_action_secret_is_rejected(self):
        env = {
            loader.RIGHTS_ENV: json.dumps(self.rights_payload()),
            loader.ACTIONS_ENV: "not-a-gzip-payload",
        }
        with self.assertRaisesRegex(ValueError, "base64-encoded gzip JSON"):
            self.call_prepare(env=env)


if __name__ == "__main__":
    unittest.main()
