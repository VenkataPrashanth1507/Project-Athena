from __future__ import annotations

import json
import tempfile
import unittest
import sys
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pandas as pd

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import athena_readiness_check as readiness


class AthenaReadinessCheckTests(unittest.TestCase):
    def _root(self, root: Path, session: str = "2026-12-11") -> None:
        (root / "data" / "normalized").mkdir(parents=True)
        (root / "data" / "shadow").mkdir(parents=True)
        (root / "data" / "focus").mkdir(parents=True)
        (root / "data" / "suggestions").mkdir(parents=True)
        (root / "data" / "upstox").mkdir(parents=True)
        (root / "dashboard").mkdir()
        (root / "data" / "manifest.json").write_text(
            json.dumps({"sessions": {session: {}}}), encoding="utf-8"
        )
        pd.DataFrame({"EXCHANGE_DATE": [session]}).to_parquet(
            root / "data" / "normalized" / f"sec_bhavdata_full_{session[:7]}.parquet",
            index=False,
        )
        (root / "data" / "shadow" / "current.json").write_text(json.dumps({
            "status": "shadow_rankings_only",
            "asOf": session,
            "predictedReturns": False,
            "probabilities": False,
        }), encoding="utf-8")
        (root / "data" / "focus" / "current.json").write_text(json.dumps({
            "status": "shortlist_ready",
            "asOf": session,
            "candidates": [{
                "series": "EQ",
                "marketCapClass": "Small Cap",
                "paperTradeEligible": False,
            }],
        }), encoding="utf-8")
        (root / "data" / "suggestions" / "current.json").write_text(json.dumps({
            "forecastDate": "2026-12-14",
            "targetSession": "2026-12-14",
            "discoveryAsOf": session,
            "discoveryStatus": "available",
            "researchCandidateCount": 1,
            "executableCandidateCount": 0,
            "researchCandidates": [{}],
            "candidates": [],
            "twoPassVerification": {
                "status": "passed",
                "pass1": {"status": "passed", "asOf": session},
                "pass2": {"status": "passed", "checks": ["synthetic test check"]},
            },
        }), encoding="utf-8")
        (root / "data" / "upstox" / "manifest.json").write_text(json.dumps({
            "status": "complete_with_exclusions",
            "training_ready": False,
        }), encoding="utf-8")
        (root / "dashboard" / "index.html").write_text("<html></html>", encoding="utf-8")
        (root / "dashboard" / "dashboard_data.json").write_text("{}", encoding="utf-8")

    def test_fresh_rank_only_snapshot_is_research_ready_not_execution_approved(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._root(root)
            with patch.object(readiness, "verify_source_sessions", return_value={
                "checked": 1, "expected": 1, "all_verified": True, "missing": [], "mismatched": []
            }), patch.object(readiness, "audit_amfi_history", return_value={
                "valid": True, "snapshots": 1, "valid_snapshots": 1, "errors": []
            }):
                report = readiness.inspect_readiness(root, today=date(2026, 12, 12))
            self.assertEqual(report["status"], "READY_RESEARCH_SHORTLIST")
            self.assertTrue(report["research_shortlist_ready"])
            self.assertFalse(report["execution_approved"])
            self.assertFalse(report["probabilities_allowed"])
            self.assertEqual(report["evidence"]["focus_candidate_count"], 1)

    def test_stale_suggestions_discovery_session_is_blocked(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._root(root)
            suggestions_file = root / "data" / "suggestions" / "current.json"
            suggestions = json.loads(suggestions_file.read_text(encoding="utf-8"))
            suggestions["discoveryAsOf"] = "2026-12-08"
            suggestions["twoPassVerification"]["pass1"]["asOf"] = "2026-12-08"
            suggestions_file.write_text(json.dumps(suggestions), encoding="utf-8")
            with patch.object(readiness, "verify_source_sessions", return_value={
                "checked": 1, "expected": 1, "all_verified": True, "missing": [], "mismatched": []
            }), patch.object(readiness, "audit_amfi_history", return_value={
                "valid": True, "snapshots": 1, "valid_snapshots": 1, "errors": []
            }):
                report = readiness.inspect_readiness(root, today=date(2026, 12, 12))
            self.assertTrue(any("Suggestions discovery snapshot" in item for item in report["blockers"]))

    def test_unverified_two_pass_suggestions_are_blocked(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._root(root)
            suggestions_file = root / "data" / "suggestions" / "current.json"
            suggestions = json.loads(suggestions_file.read_text(encoding="utf-8"))
            suggestions["twoPassVerification"]["status"] = "not_passed"
            suggestions_file.write_text(json.dumps(suggestions), encoding="utf-8")
            with patch.object(readiness, "verify_source_sessions", return_value={
                "checked": 1, "expected": 1, "all_verified": True, "missing": [], "mismatched": []
            }), patch.object(readiness, "audit_amfi_history", return_value={
                "valid": True, "snapshots": 1, "valid_snapshots": 1, "errors": []
            }):
                report = readiness.inspect_readiness(root, today=date(2026, 12, 12))
            self.assertTrue(any("two-pass verification" in item.lower() for item in report["blockers"]))

    def test_stale_market_snapshot_is_blocked(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._root(root, session="2026-12-08")
            with patch.object(readiness, "verify_source_sessions", return_value={
                "checked": 1, "expected": 1, "all_verified": True, "missing": [], "mismatched": []
            }), patch.object(readiness, "audit_amfi_history", return_value={
                "valid": True, "snapshots": 1, "valid_snapshots": 1, "errors": []
            }):
                report = readiness.inspect_readiness(root, today=date(2026, 12, 12), max_age_days=3)
            self.assertEqual(report["status"], "BLOCKED")
            self.assertTrue(any("stale" in item.lower() for item in report["blockers"]))

    def test_shadow_session_must_match_market_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._root(root)
            shadow_file = root / "data" / "shadow" / "current.json"
            shadow = json.loads(shadow_file.read_text(encoding="utf-8"))
            shadow["asOf"] = "2026-12-10"
            shadow_file.write_text(json.dumps(shadow), encoding="utf-8")
            with patch.object(readiness, "verify_source_sessions", return_value={
                "checked": 1, "expected": 1, "all_verified": True, "missing": [], "mismatched": []
            }), patch.object(readiness, "audit_amfi_history", return_value={
                "valid": True, "snapshots": 1, "valid_snapshots": 1, "errors": []
            }):
                report = readiness.inspect_readiness(root, today=date(2026, 12, 12))
            self.assertTrue(any("Shadow ranking snapshot" in item for item in report["blockers"]))

    def test_unverified_source_history_blocks_readiness(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._root(root)
            with patch.object(readiness, "verify_source_sessions", return_value={
                "checked": 0, "expected": 1, "all_verified": False,
                "missing": ["raw source missing"], "mismatched": []
            }), patch.object(readiness, "audit_amfi_history", return_value={
                "valid": True, "snapshots": 1, "valid_snapshots": 1, "errors": []
            }):
                report = readiness.inspect_readiness(root, today=date(2026, 12, 12))
            self.assertTrue(any("provenance audit" in item for item in report["blockers"]))


if __name__ == "__main__":
    unittest.main()
