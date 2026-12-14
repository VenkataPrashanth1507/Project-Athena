from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_dashboard as builder


class AssistantForecastContractTests(unittest.TestCase):
    def _load(self, payload, categories, actual_upstox_date=None):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            suggestions = root / "suggestions"
            suggestions.mkdir()
            (suggestions / "current.json").write_text(
                json.dumps(payload), encoding="utf-8"
            )
            if payload.get("schemaVersion") == 2 and isinstance(payload.get("dataFreshness"), dict):
                upstox = root / "upstox"
                upstox.mkdir()
                (upstox / "manifest.json").write_text(json.dumps({
                    "provider": "Upstox",
                    "rights_mode": "private_personal_use_only",
                    "status": "complete_with_exclusions",
                    "to_date": actual_upstox_date or payload["dataFreshness"].get("latestUpstoxCorpusDate"),
                }), encoding="utf-8")
            original = builder.DATA
            try:
                builder.DATA = root
                return builder.load_assistant_suggestions(categories)
            finally:
                builder.DATA = original

    def test_research_discoveries_survive_zero_paper_admissions_and_blocked_model(self):
        payload = {
            "forecastDate": "2026-12-07",
            "targetSession": "2026-12-08",
            "discoveryAsOf": "2026-12-04",
            "discoveryStatus": "available",
            "noResearchDiscoveries": False,
            "noExecutableCandidates": True,
            "researchCandidates": [{
                "rank": 1, "symbol": "AAA", "series": "EQ",
                "marketCapClass": "Small Cap", "consensusScore": 97.4,
                "rankerSupport": 3, "evidenceFamilyCount": 3,
                "predictedReturnPct": None, "probTop10Pct": None,
                "tradeabilityStatus": "Research only · model/live gate blocked",
                "rationale": ["Three engines agree"]
            }],
            "candidates": [],
            "modelStatus": "blocked",
            "tradeFilterStatus": "unverified"
        }
        result = self._load(payload, {"AAA": "Small Cap"})
        self.assertEqual(result["status"], "available")
        self.assertEqual([r["symbol"] for r in result["researchCandidates"]], ["AAA"])
        self.assertEqual(result["candidates"], [])
        self.assertFalse(result["noResearchDiscoveries"])
        self.assertTrue(result["noExecutableCandidates"])
        self.assertFalse(result["noQualifyingCandidates"])

    def test_legacy_upstox_schema_v2_research_list_is_withheld_in_nse_only_mode(self):
        payload = {
            "schemaVersion": 2,
            "forecastDate": "2026-12-14",
            "targetSession": "2026-12-14",
            "discoveryAsOf": "2026-12-08",
            "discoveryStatus": "available",
            "noResearchDiscoveries": False,
            "noExecutableCandidates": True,
            "researchCandidates": [{"rank": 1, "symbol": "AAA", "series": "EQ", "marketCapClass": "Small Cap"}],
            "candidates": [],
            "dataFreshness": {
                "status": "stale_for_current_session",
                "latestUpstoxCorpusDate": "2026-12-08",
                "requiredLatestCompletedSession": "2026-12-11",
            },
        }
        result = self._load(payload, {"AAA": "Small Cap"})
        self.assertEqual(result["status"], "data_blocked")
        self.assertEqual(result["discoveryStatus"], "data_blocked")
        self.assertIsNone(result["noResearchDiscoveries"])
        self.assertEqual(result["researchCandidates"], [])
        self.assertEqual(result["candidates"], [])
        self.assertIn("legacy non-NSE assistant forecast is disabled", result["message"])

    def test_schema_v2_freshness_status_cannot_hide_a_behind_corpus(self):
        payload = {
            "schemaVersion": 2,
            "forecastDate": "2026-12-14",
            "targetSession": "2026-12-14",
            "discoveryAsOf": "2026-12-08",
            "discoveryStatus": "available",
            "researchCandidates": [{"rank": 1, "symbol": "AAA", "series": "EQ", "marketCapClass": "Small Cap"}],
            "candidates": [],
            "dataFreshness": {
                "status": "fresh",
                "latestUpstoxCorpusDate": "2026-12-08",
                "requiredLatestCompletedSession": "2026-12-11",
            },
        }
        result = self._load(payload, {"AAA": "Small Cap"})
        self.assertEqual(result["discoveryStatus"], "data_blocked")
        self.assertIsNone(result["noResearchDiscoveries"])
        self.assertEqual(result["researchCandidates"], [])

    def test_legacy_upstox_manifest_is_not_used_as_an_nse_forecast_source(self):
        payload = {
            "schemaVersion": 2,
            "forecastDate": "2026-12-14",
            "targetSession": "2026-12-14",
            "discoveryAsOf": "2026-12-11",
            "discoveryStatus": "available",
            "noResearchDiscoveries": False,
            "researchCandidates": [{"rank": 1, "symbol": "AAA", "series": "EQ", "marketCapClass": "Small Cap"}],
            "candidates": [],
            "dataFreshness": {
                "status": "fresh",
                "latestUpstoxCorpusDate": "2026-12-11",
                "requiredLatestCompletedSession": "2026-12-11",
            },
        }
        result = self._load(payload, {"AAA": "Small Cap"}, actual_upstox_date="2026-12-08")
        self.assertEqual(result["discoveryStatus"], "data_blocked")
        self.assertIsNone(result["noResearchDiscoveries"])
        self.assertEqual(result["researchCandidates"], [])
        self.assertIn("legacy non-NSE assistant forecast is disabled", result["message"])

    def test_legacy_empty_candidate_array_is_not_misreported_as_zero_discoveries(self):
        payload = {
            "forecastDate": "2026-12-07",
            "noQualifyingCandidates": True,
            "candidates": [],
            "message": "Old conflated no-pick result"
        }
        result = self._load(payload, {})
        self.assertEqual(result["status"], "data_blocked")
        self.assertEqual(result["discoveryStatus"], "data_blocked")
        self.assertIsNone(result["noResearchDiscoveries"])
        self.assertFalse(result["noQualifyingCandidates"])

    def test_explicit_valid_zero_discovery_result_is_preserved(self):
        payload = {
            "forecastDate": "2026-12-07",
            "discoveryStatus": "no_discoveries",
            "noResearchDiscoveries": True,
            "noExecutableCandidates": True,
            "researchCandidates": [],
            "candidates": []
        }
        result = self._load(payload, {})
        self.assertEqual(result["status"], "empty")
        self.assertEqual(result["discoveryStatus"], "no_discoveries")
        self.assertTrue(result["noResearchDiscoveries"])
        self.assertTrue(result["noQualifyingCandidates"])

    def test_non_eq_and_large_cap_research_rows_are_not_promoted(self):
        payload = {
            "forecastDate": "2026-12-07",
            "discoveryStatus": "available",
            "researchCandidates": [
                {"symbol": "AAA", "series": "EQ", "marketCapClass": "Small Cap"},
                {"symbol": "BBB", "series": "BE", "marketCapClass": "Small Cap"},
                {"symbol": "CCC", "series": "EQ", "marketCapClass": "Large Cap"}
            ],
            "candidates": []
        }
        result = self._load(payload, {"AAA": "Small Cap", "BBB": "Small Cap", "CCC": "Large Cap"})
        self.assertEqual([r["symbol"] for r in result["researchCandidates"]], ["AAA"])
        self.assertEqual(result["excludedResearchByAmfiGate"], 2)

    def test_dashboard_renderer_keeps_discovery_and_execution_sections_independent(self):
        source = (ROOT / "scripts" / "build_dashboard.py").read_text(encoding="utf-8")
        self.assertIn("Array.isArray(data.researchCandidates)", source)
        self.assertIn("RESEARCH DISCOVERIES", source)
        self.assertIn("PAPER-TRADE ADMISSIONS", source)
        self.assertIn("not evidence that the market had zero opportunities", source)


if __name__ == "__main__":
    unittest.main()
