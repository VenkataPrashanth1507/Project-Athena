from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from ingest_external_data import ingest, sha256_file


class ExternalDataIntakeTests(unittest.TestCase):
    def test_original_file_is_copied_with_provenance_and_not_marked_training_eligible(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            incoming = root / "incoming"
            source_dir = incoming / "corporate_actions"
            licences = incoming / "licences"
            source_dir.mkdir(parents=True)
            licences.mkdir()
            source = source_dir / "nse_actions.csv"
            source.write_bytes(b"SYMBOL,ISIN,EX_DATE\nABC,INE123A01010,2026-01-01\n")
            (licences / "terms.pdf").write_bytes(b"%PDF-1.4 test evidence")
            metadata = {
                "source_name": "NSE Corporate Actions",
                "source_url": "https://example.invalid/source",
                "retrieved_at_utc": "2026-12-04T00:00:00Z",
                "effective_from": "2026-01-01",
                "effective_to": "2026-01-01",
                "licence_reference": "NSE-SUBSCRIPTION-TEST",
                "usage_scope": "Internal model research",
                "training_use_permitted": True,
                "usage_rights_reviewed": True,
                "licence_evidence_path": "licences/terms.pdf",
            }
            source.with_name(source.name + ".metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
            raw, report_path = root / "raw", root / "report.json"
            result = ingest(incoming, raw, report_path)
            self.assertEqual(result["files_ingested"], 1)
            entry = result["entries"][0]
            stored = raw / "nse_corporate_actions" / source.name
            self.assertTrue(stored.is_file())
            self.assertEqual(source.read_bytes(), stored.read_bytes())
            self.assertEqual(entry["sha256"], sha256_file(stored))
            self.assertTrue(entry["source_usage_rights_verified"])
            self.assertFalse(entry["training_eligible"])
            self.assertFalse(result["training_started"])

    def test_missing_metadata_and_hash_mismatch_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            incoming = Path(tmp) / "incoming"
            incoming.mkdir()
            missing = incoming / "missing.csv"
            missing.write_text("a,b\n1,2\n", encoding="utf-8")
            mismatch = incoming / "mismatch.csv"
            mismatch.write_text("a,b\n3,4\n", encoding="utf-8")
            mismatch.with_name(mismatch.name + ".metadata.json").write_text(json.dumps({
                "source_name": "Test Source",
                "source_url": "https://example.invalid",
                "retrieved_at_utc": "2026-12-04T00:00:00Z",
                "usage_scope": "test",
                "expected_sha256": "0" * 64,
            }), encoding="utf-8")
            result = ingest(incoming, Path(tmp) / "raw", Path(tmp) / "report.json")
            self.assertEqual(result["files_ingested"], 0)
            self.assertEqual(result["files_rejected"], 2)
            self.assertFalse(result["training_started"])


if __name__ == "__main__":
    unittest.main()
