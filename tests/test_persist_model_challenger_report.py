from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from persist_model_challenger_report import persist


def sample_report():
    return {
        "schema_version": 1,
        "status": "evaluated_not_promoted",
        "training_started": True,
        "rows_seen": 1000,
        "eligible_rows": 900,
        "walk_forward": {
            "status": "evaluated",
            "latest_session": "2026-12-07",
            "target": "next-session open-to-close return",
            "methods": {"ensemble": {"top_5pct_recall_at_k": 0.12}},
        },
        "latest_fit": {
            "status": "research_rank_only",
            "asOf": "2026-12-07",
            "candidates": [
                {"symbol": f"STOCK{i}", "rank": i + 1, "probability": None, "predictedReturnPct": None}
                for i in range(5)
            ],
        },
        "release_gate": {"ready": False, "reasons": ["Locked holdout not passed"]},
        "probabilities_allowed": False,
        "predicted_returns_allowed": False,
    }


class PersistModelChallengerReportTests(unittest.TestCase):
    def test_persists_current_and_immutable_daily_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report_path = root / "model_training_report.json"
            readiness_path = root / "training_readiness.json"
            output = root / "data" / "model_challenger"
            report_path.write_text(json.dumps(sample_report()), encoding="utf-8")
            readiness_path.write_text(json.dumps({
                "status": "panel_built_pending_model_preflight",
                "training_ready": False,
                "forwardLabelCoveragePct": 99.2,
            }), encoding="utf-8")

            result = persist(report_path, output, readiness_path, "abc123")
            archive = output / "daily" / "2026-12-07.json"
            current = json.loads((output / "current.json").read_text(encoding="utf-8"))
            self.assertTrue(archive.is_file())
            self.assertEqual(result["status"], "evaluated_not_promoted")
            self.assertEqual(result["candidateCount"], 5)
            self.assertFalse(current["probabilitiesAllowed"])
            self.assertFalse(current["predictedReturnsAllowed"])
            self.assertIn("NSE", current["source"])
            self.assertNotIn("Upstox", current["source"])
            self.assertEqual(current["trainingReadiness"]["forwardLabelCoveragePct"], 99.2)

            frozen_bytes = archive.read_bytes()
            changed = sample_report()
            changed["latest_fit"]["candidates"][0]["rank"] = 99
            report_path.write_text(json.dumps(changed), encoding="utf-8")
            second = persist(report_path, output, readiness_path, "def456")
            self.assertEqual(second["archiveStatus"], "preserved_existing_immutable_archive")
            self.assertEqual(archive.read_bytes(), frozen_bytes)
            self.assertEqual(
                json.loads((output / "current.json").read_text(encoding="utf-8"))["sourceCommit"],
                "def456",
            )

    def test_blocked_report_uses_verified_panel_session_for_immutable_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = sample_report()
            report["status"] = "blocked_data_quality"
            report["training_started"] = False
            report["walk_forward"] = {}
            report["latest_fit"] = {}
            path = root / "report.json"
            readiness = root / "readiness.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            readiness.write_text(json.dumps({
                "status": "audit_complete_training_blocked",
                "price_panel": {"latest_session": "2026-12-14"},
            }), encoding="utf-8")
            result = persist(path, root / "out", readiness)
            self.assertEqual(result["asOf"], "2026-12-14")
            self.assertTrue((root / "out" / "daily" / "2026-12-14.json").is_file())

    def test_rejects_probabilities_or_predicted_returns_in_research_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = sample_report()
            report["probabilities_allowed"] = True
            path = root / "report.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaises(ValueError):
                persist(path, root / "out")

    def test_rejects_more_than_five_candidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = sample_report()
            report["latest_fit"]["candidates"].append({"symbol": "STOCK6"})
            path = root / "report.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaises(ValueError):
                persist(path, root / "out")


if __name__ == "__main__":
    unittest.main()
