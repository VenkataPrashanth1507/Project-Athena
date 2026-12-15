from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_consensus_rankings import build_consensus_rankings, persist_consensus_archive


def shadow_fixture():
    return {
        "status": "shadow_rankings_only",
        "asOf": "2026-12-03",
        "createdAt": "2026-12-03T15:30:00+05:30",
        "predictedReturns": False,
        "probabilities": False,
        "historicalValidation": "blocked",
        "universe": {"rows": 2000},
        "v2Top50": [
            {"rank": 1, "symbol": "AAA", "series": "EQ", "isin": "INE000A01011",
             "marketCapClass": "Small Cap", "evidenceFamilies": ["Price", "Volume"],
             "v2DiscoveryScore": 99.0},
            {"rank": 4, "symbol": "BBB", "series": "EQ", "isin": "INE000B01011",
             "marketCapClass": "Mid Cap", "evidenceFamilies": ["Price", "Structure"]},
            {"rank": 3, "symbol": "SOLO", "series": "EQ", "isin": "INE000C01011",
             "marketCapClass": "Small Cap", "evidenceFamilies": ["Price"]},
            {"rank": 2, "symbol": "BZONLY", "series": "BZ", "isin": "INE000D01011",
             "marketCapClass": "Small Cap", "evidenceFamilies": ["Price", "Volume"]},
        ],
        "v3Top50": [
            {"V3_RANK": 3, "SYMBOL": "AAA", "SERIES": "EQ", "ISIN": "INE000A01011",
             "MARKET_CAP_CLASS": "Small Cap", "V3_SCORE": 90.0, "V3_FEATURE_COVERAGE": 1.0},
            {"V3_RANK": 1, "SYMBOL": "BBB", "SERIES": "EQ", "ISIN": "INE000B01011",
             "MARKET_CAP_CLASS": "Mid Cap", "V3_SCORE": 95.0, "V3_FEATURE_COVERAGE": 1.0},
            {"V3_RANK": 2, "SYMBOL": "CONFLICT", "SERIES": "EQ", "ISIN": "INE000E01011",
             "MARKET_CAP_CLASS": "Small Cap", "V3_FEATURE_COVERAGE": 1.0},
        ],
        "precisionFirstTop50": [
            {"PRECISION_RANK": 2, "SYMBOL": "AAA", "SERIES": "EQ", "ISIN": "INE000A01011",
             "MARKET_CAP_CLASS": "Small Cap", "PRECISION_EVIDENCE_FAMILIES": 3,
             "PRECISION_SCORE": 91.0, "PRECISION_FEATURE_COVERAGE": 1.0, "RET1": 0.03},
            {"PRECISION_RANK": 3, "SYMBOL": "BBB", "SERIES": "EQ", "ISIN": "INE000B01011",
             "MARKET_CAP_CLASS": "Mid Cap", "PRECISION_EVIDENCE_FAMILIES": 2, "PRECISION_FEATURE_COVERAGE": 1.0},
            {"PRECISION_RANK": 1, "SYMBOL": "CONFLICT", "SERIES": "EQ", "ISIN": "INE999E01011",
             "MARKET_CAP_CLASS": "Small Cap", "PRECISION_EVIDENCE_FAMILIES": 3, "PRECISION_FEATURE_COVERAGE": 1.0},
        ],
    }


class ConsensusRankingsTests(unittest.TestCase):
    def test_grouped_two_family_rrf_sorts_by_score_and_keeps_mean_rank_diagnostic(self):
        result = build_consensus_rankings(shadow_fixture())
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["schemaVersion"], 3)
        self.assertEqual(result["consensusAlgorithmVersion"], 3)
        self.assertEqual(result["rankerCoverageThresholds"]["V3_FEATURE_COVERAGE"], 0.75)
        self.assertEqual(result["rankerCoverageThresholds"]["PRECISION_FEATURE_COVERAGE"], 0.75)
        self.assertEqual([row["symbol"] for row in result["candidates"]], ["AAA", "BBB"])
        aaa, bbb = result["candidates"]
        self.assertEqual(aaa["meanRank"], 1.75)
        self.assertEqual((aaa["v2Rank"], aaa["v3Rank"], aaa["precisionFirstRank"]), (1, 3, 2))
        self.assertEqual(aaa["modelSupport"], 3)
        self.assertEqual(aaa["independentFamilySupport"], 2)
        self.assertEqual(aaa["technicalRankerSupport"], 2)
        self.assertEqual(aaa["modelCoveragePct"], 100.0)
        self.assertEqual(aaa["cumulativeRank"], 1)
        self.assertAlmostEqual(
            aaa["consensusScore"],
            100.0 * ((1.0 / 61.0 + 1.0 / 62.5) / (2.0 / 61.0)),
            places=4,
        )
        self.assertLess(aaa["consensusScore"], 100.0)
        self.assertGreater(aaa["consensusScore"], bbb["consensusScore"])
        self.assertEqual(result["rankDirection"], "descending")
        self.assertEqual(result["independentFamilies"], ["Discovery", "Technical"])
        self.assertFalse(result["statisticalIndependenceProven"])
        self.assertEqual(bbb["meanRank"], 3.0)
        self.assertEqual(bbb["modelSupport"], 3)
        self.assertEqual(bbb["cumulativeRank"], 2)

    def test_missing_rank_is_censored_and_not_averaged_as_if_observed(self):
        data = shadow_fixture()
        data["v2Top50"].append({
            "rank": 2, "symbol": "PARTIAL", "series": "EQ", "isin": "INE000F01011",
            "marketCapClass": "Small Cap", "evidenceFamilies": ["Price", "Volume"],
        })
        data["precisionFirstTop50"].append({
            "PRECISION_RANK": 1, "SYMBOL": "PARTIAL", "SERIES": "EQ",
            "ISIN": "INE000F01011", "MARKET_CAP_CLASS": "Small Cap",
            "PRECISION_EVIDENCE_FAMILIES": 2, "PRECISION_FEATURE_COVERAGE": 1.0,
        })
        result = build_consensus_rankings(data)
        partial = next(row for row in result["candidates"] if row["symbol"] == "PARTIAL")
        complete = next(row for row in result["candidates"] if row["symbol"] == "AAA")
        self.assertEqual(partial["modelSupport"], 2)
        self.assertEqual(partial["missingRankCount"], 1)
        self.assertEqual(partial["missingRankPenalty"], 51)
        self.assertEqual(partial["observedMeanRank"], 1.5)
        self.assertEqual(partial["meanRank"], 14.0)
        self.assertLess(complete["meanRank"], partial["meanRank"])
        self.assertEqual(result["rankAggregation"]["missingRankPenalty"], 51)
        self.assertLess(partial["consensusScore"], complete["consensusScore"])

    def test_single_ranker_bz_and_conflicted_identity_are_not_in_consensus(self):
        result = build_consensus_rankings(shadow_fixture())
        symbols = {row["symbol"] for row in result["candidates"]}
        self.assertNotIn("SOLO", symbols)
        self.assertNotIn("BZONLY", symbols)
        self.assertNotIn("CONFLICT", symbols)
        self.assertEqual(result["identityConflictsExcluded"], 1)
        self.assertEqual(result["singleRankerOnlyCount"], 1)

    def test_low_coverage_rankers_do_not_contribute_to_consensus(self):
        data = shadow_fixture()
        data["v3Top50"][0]["V3_FEATURE_COVERAGE"] = 0.08
        data["precisionFirstTop50"][0]["PRECISION_FEATURE_COVERAGE"] = 0.25
        result = build_consensus_rankings(data)
        symbols = {row["symbol"] for row in result["candidates"]}
        self.assertNotIn("AAA", symbols)
        self.assertEqual(result["lowCoverageRankerRowsExcluded"]["V3"], 1)
        self.assertEqual(result["lowCoverageRankerRowsExcluded"]["Precision-first"], 1)
        self.assertEqual(result["rankerCoverageThresholds"]["minimumIndependentFamilySupport"], 2)
        self.assertEqual(result["independentFamilyCount"], 2)

    def test_requires_existing_evidence_gate_and_reports_ml_models_unavailable(self):
        data = shadow_fixture()
        data["v2Top50"][0]["evidenceFamilies"] = ["Price"]
        data["precisionFirstTop50"][0]["PRECISION_EVIDENCE_FAMILIES"] = 1
        result = build_consensus_rankings(data)
        self.assertNotIn("AAA", {row["symbol"] for row in result["candidates"]})
        self.assertEqual(len(result["modelChallengers"]), 4)
        self.assertTrue(all(not row["rankAvailable"] for row in result["modelChallengers"]))
        self.assertFalse(result["predictionStatus"]["calibratedProbabilitiesAvailable"])

    def test_daily_consensus_archive_is_immutable(self):
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            payload = build_consensus_rankings(shadow_fixture())
            first, status = persist_consensus_archive(payload, Path(directory))
            self.assertEqual(status, "created_new_immutable_archive")
            path = Path(directory) / "data" / "consensus" / "daily" / "2026-12-03-v2.json"
            original = path.read_bytes()
            changed = dict(payload)
            changed["candidates"] = []
            frozen, status = persist_consensus_archive(changed, Path(directory))
            self.assertEqual(status, "preserved_existing_immutable_archive")
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(frozen["candidates"], payload["candidates"])
            self.assertEqual(json.loads(original)["asOf"], "2026-12-03")

    def test_correlated_technical_rankers_count_as_one_consensus_family(self):
        data = shadow_fixture()
        data["rankingAlgorithmVersion"] = "athena-v3.2"
        data["liquidityAwareTop50"] = [
            {"LAF_RANK": 1, "SYMBOL": "AAA", "SERIES": "EQ", "ISIN": "INE000A01011",
             "MARKET_CAP_CLASS": "Small Cap", "LAF_SCORE": 95.0,
             "LAF_FEATURE_COVERAGE": 1.0, "LAF_LIQUIDITY_GATE_PASSED": True,
             "LAF_EVIDENCE_FAMILIES": 5, "MEDIAN_TURNOVER_CR": 2.5},
            {"LAF_RANK": 2, "SYMBOL": "BBB", "SERIES": "EQ", "ISIN": "INE000B01011",
             "MARKET_CAP_CLASS": "Mid Cap", "LAF_SCORE": 80.0,
             "LAF_FEATURE_COVERAGE": 1.0, "LAF_LIQUIDITY_GATE_PASSED": True,
             "LAF_EVIDENCE_FAMILIES": 5, "MEDIAN_TURNOVER_CR": 1.2},
        ]
        result = build_consensus_rankings(data)
        aaa = next(row for row in result["candidates"] if row["symbol"] == "AAA")
        self.assertEqual(result["schemaVersion"], 3)
        self.assertEqual(aaa["independentFamilySupport"], 2)
        self.assertEqual(aaa["technicalRankerSupport"], 3)
        self.assertEqual(aaa["liquidityAwareRank"], 1)
        self.assertEqual(aaa["technicalFamilyRank"], 2.0)
        self.assertEqual(aaa["meanRank"], 1.5)

    def test_liquidity_aware_candidate_fails_consensus_turnover_gate(self):
        data = shadow_fixture()
        data["liquidityAwareTop50"] = [
            {"LAF_RANK": 1, "SYMBOL": "AAA", "SERIES": "EQ", "ISIN": "INE000A01011",
             "MARKET_CAP_CLASS": "Small Cap", "LAF_SCORE": 95.0,
             "LAF_FEATURE_COVERAGE": 1.0, "LAF_LIQUIDITY_GATE_PASSED": False,
             "LAF_EVIDENCE_FAMILIES": 5, "MEDIAN_TURNOVER_CR": 0.05},
        ]
        result = build_consensus_rankings(data)
        self.assertEqual(result["lowCoverageRankerRowsExcluded"]["Liquidity-aware"], 1)
        aaa = next(row for row in result["candidates"] if row["symbol"] == "AAA")
        self.assertIsNone(aaa["liquidityAwareRank"])
        self.assertTrue(aaa["liquidityGatePassed"] is None)

    def test_v31_consensus_uses_a_separate_immutable_archive(self):
        import tempfile

        data = shadow_fixture()
        data["rankingAlgorithmVersion"] = "athena-v3.1"
        payload = build_consensus_rankings(data)
        self.assertEqual(payload["sourceRankingAlgorithmVersion"], "athena-v3.1")
        with tempfile.TemporaryDirectory() as directory:
            frozen, status = persist_consensus_archive(payload, Path(directory))
            self.assertEqual(status, "created_new_immutable_archive")
            versioned = Path(directory) / "data" / "consensus" / "daily" / "2026-12-03-v2-v3.1.json"
            legacy = Path(directory) / "data" / "consensus" / "daily" / "2026-12-03-v2.json"
            self.assertTrue(versioned.is_file())
            self.assertFalse(legacy.exists())
            self.assertEqual(frozen["sourceRankingAlgorithmVersion"], "athena-v3.1")

    def test_v32_consensus_uses_a_separate_immutable_archive(self):
        import tempfile

        data = shadow_fixture()
        data["rankingAlgorithmVersion"] = "athena-v3.2"
        payload = build_consensus_rankings(data)
        self.assertEqual(payload["sourceRankingAlgorithmVersion"], "athena-v3.2")
        with tempfile.TemporaryDirectory() as directory:
            frozen, status = persist_consensus_archive(payload, Path(directory))
            self.assertEqual(status, "created_new_immutable_archive")
            versioned = Path(directory) / "data" / "consensus" / "daily" / "2026-12-03-v2-v3.2.json"
            legacy = Path(directory) / "data" / "consensus" / "daily" / "2026-12-03-v2.json"
            self.assertTrue(versioned.is_file())
            self.assertFalse(legacy.exists())
            self.assertEqual(frozen["sourceRankingAlgorithmVersion"], "athena-v3.2")

    def test_rejects_unexpected_probability_bearing_shadow_payload(self):
        data = shadow_fixture()
        data["probabilities"] = True
        with self.assertRaises(ValueError):
            build_consensus_rankings(data)

    def test_rejects_invalid_session_date(self):
        data = shadow_fixture()
        data["asOf"] = "not-a-date"
        with self.assertRaises(ValueError):
            build_consensus_rankings(data)


if __name__ == "__main__":
    unittest.main()
