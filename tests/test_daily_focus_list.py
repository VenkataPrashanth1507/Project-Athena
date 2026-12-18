import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from daily_focus_list import build_focus_list
from entry_confirmation import assess_entry_confirmation


def snapshot():
    return {
        "status": "shadow_rankings_only",
        "asOf": "2026-12-01",
        "v2Top50": [
            {"rank": 1, "symbol": "AAA", "series": "EQ", "isin": "INE000A01011",
             "marketCapClass": "Small Cap", "evidenceFamilies": ["Price", "Participation", "Structure"],
             "candidateTier": "Tier 2"},
            {"rank": 2, "symbol": "BBB", "series": "EQ", "isin": "INE000B01011",
             "marketCapClass": "Mid Cap", "evidenceFamilies": ["Price", "Participation"]},
            {"rank": 3, "symbol": "CCC", "series": "EQ", "isin": "INE000C01011",
             "marketCapClass": "Small Cap", "evidenceFamilies": ["Price", "Structure"]},
            {"rank": 4, "symbol": "ONLYV2", "series": "EQ", "isin": "INE000D01011",
             "marketCapClass": "Small Cap", "evidenceFamilies": ["Price", "Participation"]},
        ],
        "v3Top50": [
            {"V3_RANK": 1, "SYMBOL": "AAA", "SERIES": "EQ", "ISIN": "INE000A01011",
             "MARKET_CAP_CLASS": "Small Cap", "V3_FEATURE_COVERAGE": 1.0},
            {"V3_RANK": 2, "SYMBOL": "BBB", "SERIES": "EQ", "ISIN": "INE000B01011",
             "MARKET_CAP_CLASS": "Mid Cap", "V3_FEATURE_COVERAGE": 1.0},
            {"V3_RANK": 3, "SYMBOL": "CCC", "SERIES": "EQ", "ISIN": "INE000C01011",
             "MARKET_CAP_CLASS": "Small Cap", "V3_FEATURE_COVERAGE": 1.0},
        ],
        "precisionFirstTop50": [
            {"PRECISION_RANK": 1, "SYMBOL": "AAA", "SERIES": "EQ", "ISIN": "INE000A01011",
             "MARKET_CAP_CLASS": "Small Cap", "PRECISION_EVIDENCE_FAMILIES": 3, "PRECISION_FEATURE_COVERAGE": 1.0,
             "RET1": 0.02, "RET5": 0.05, "RET20": 0.10, "REL_VOL20": 1.5,
             "REL_TURN20": 1.3, "BREAK20": 1.0, "CLOSE_LOCATION": 0.8,
             "VOL_NORM_MOM": 0.5, "MEDIAN_TURNOVER_CR": 2.5},
            {"PRECISION_RANK": 2, "SYMBOL": "BBB", "SERIES": "EQ", "ISIN": "INE000B01011",
             "MARKET_CAP_CLASS": "Mid Cap", "PRECISION_EVIDENCE_FAMILIES": 2, "PRECISION_FEATURE_COVERAGE": 1.0,
             "RET1": 0.03, "RET5": 0.07, "RET20": 0.12, "REL_VOL20": 1.7,
             "REL_TURN20": 1.5, "BREAK20": 1.0, "CLOSE_LOCATION": 0.7,
             "VOL_NORM_MOM": 0.6, "MEDIAN_TURNOVER_CR": 1.2},
            {"PRECISION_RANK": 3, "SYMBOL": "CCC", "SERIES": "EQ", "ISIN": "INE000C01011",
             "MARKET_CAP_CLASS": "Small Cap", "PRECISION_EVIDENCE_FAMILIES": 2, "PRECISION_FEATURE_COVERAGE": 0.125,
             "RET1": 0.18, "MEDIAN_TURNOVER_CR": 1.5},
        ],
        "liquidityAwareTop50": [
            {"LAF_RANK": 1, "SYMBOL": "AAA", "SERIES": "EQ", "ISIN": "INE000A01011",
             "MARKET_CAP_CLASS": "Small Cap", "LAF_FEATURE_COVERAGE": 1.0,
             "LAF_LIQUIDITY_GATE_PASSED": True, "LAF_EVIDENCE_FAMILIES": 5,
             "LAF_SCORE": 95.0, "MEDIAN_TURNOVER_CR": 2.5,
             "RET1": 0.02, "RET5": 0.05, "RET20": 0.10, "REL_VOL20": 1.5,
             "REL_TURN20": 1.3, "BREAK20": 1.0, "CLOSE_LOCATION": 0.8,
             "VOL_NORM_MOM": 0.5},
            {"LAF_RANK": 2, "SYMBOL": "BBB", "SERIES": "EQ", "ISIN": "INE000B01011",
             "MARKET_CAP_CLASS": "Mid Cap", "LAF_FEATURE_COVERAGE": 1.0,
             "LAF_LIQUIDITY_GATE_PASSED": True, "LAF_EVIDENCE_FAMILIES": 5,
             "LAF_SCORE": 80.0, "MEDIAN_TURNOVER_CR": 1.2,
             "RET1": 0.03, "RET5": 0.07, "RET20": 0.12, "REL_VOL20": 1.7,
             "REL_TURN20": 1.5, "BREAK20": 1.0, "CLOSE_LOCATION": 0.7,
             "VOL_NORM_MOM": 0.6},
        ],
    }


class DailyFocusListTests(unittest.TestCase):
    def test_late_extension_cluster_is_flagged(self):
        result = assess_entry_confirmation({
            "RET1": 0.0655, "RET5": 0.1153, "RET20": 0.2235,
            "REL_VOL20": 5.74, "REL_TURN20": 6.99, "BREAK20": 1.0,
            "CLOSE_LOCATION": 0.816, "VOL_NORM_MOM": 4.64, "MEDIAN_TURNOVER_CR": 1.5,
        }, consensus_score=80.0)
        self.assertEqual(result["entryStatus"], "blocked_risk_review")
        self.assertGreaterEqual(result["riskPenaltyPoints"], 12)
        self.assertTrue(any("Late-extension cluster" in flag for flag in result["riskFlags"]))
        self.assertFalse(result["entryConfirmed"])
        self.assertFalse(result["paperTradeEligible"])

    def test_abnormal_volume_is_flagged_before_twenty_x_when_price_jumps(self):
        result = assess_entry_confirmation({
            "RET1": 0.05, "RET5": 0.08, "RET20": 0.12,
            "REL_VOL20": 12.0, "REL_TURN20": 13.0, "BREAK20": 1.0,
            "CLOSE_LOCATION": 0.8, "VOL_NORM_MOM": 1.0, "MEDIAN_TURNOVER_CR": 1.5,
        }, consensus_score=75.0)
        self.assertEqual(result["entryStatus"], "blocked_risk_review")
        self.assertTrue(any("Relative volume >=10x" in flag for flag in result["riskFlags"]))

    def test_normal_continuation_is_not_penalized_by_new_exhaustion_gate(self):
        result = assess_entry_confirmation({
            "RET1": 0.02, "RET5": 0.06, "RET20": 0.12,
            "REL_VOL20": 2.0, "REL_TURN20": 2.2, "BREAK20": 1.0,
            "CLOSE_LOCATION": 0.8, "VOL_NORM_MOM": 0.7, "MEDIAN_TURNOVER_CR": 1.5,
        }, consensus_score=75.0)
        self.assertEqual(result["entryStatus"], "awaiting_intraday_confirmation")
        self.assertEqual(result["riskPenaltyPoints"], 0)

    def test_reciprocal_rank_fusion_and_top_five_cap(self):
        result = build_focus_list(snapshot(), generated_at="2026-12-01T03:00:00+00:00")
        self.assertEqual(result["status"], "shortlist_ready")
        self.assertEqual([x["symbol"] for x in result["candidates"]], ["AAA", "BBB", "CCC"])
        self.assertEqual([x["symbol"] for x in result["riskBlockedCandidates"]], ["CCC"])
        self.assertEqual([x["symbol"] for x in result["entryQualifiedCandidates"]], ["AAA", "BBB"])
        self.assertTrue(all(x["rankerSupport"] == 2 and x["independentFamilySupport"] == 2 for x in result["candidates"]))
        self.assertTrue(all(x["probability"] is None for x in result["candidates"]))
        self.assertEqual(result["candidates"][0]["confidence"], "Not predictive")
        self.assertEqual(result["candidates"][0]["rankerAgreement"], "2/2 evidence families (4/4 rankers)")
        self.assertEqual(len(result["rankedCandidates"]), result["eligibleConsensusCount"])
        self.assertEqual(
            sorted(row["entryOpportunityRank"] for row in result["rankedCandidates"]),
            list(range(1, result["eligibleConsensusCount"] + 1)),
        )

    def test_full_universe_snapshot_discovers_names_outside_published_top50(self):
        data = snapshot()
        data["featureUniverse"] = [{
            "SYMBOL": "MISSEDWINNER", "SERIES": "EQ", "ISIN": "INE999Z01011",
            "MARKET_CAP_CLASS": "Small Cap", "V3_RANK": 75,
            "PRECISION_RANK": 82, "PRECISION_EVIDENCE_FAMILIES": 3,
            "RET1": 0.015, "RET5": 0.04, "RET20": 0.09,
            "REL_VOL20": 2.0, "REL_TURN20": 2.2, "BREAK20": 1.0,
            "CLOSE_LOCATION": 0.82, "VOL_NORM_MOM": 0.7,
            "VOLATILITY20": 0.025, "MEDIAN_TURNOVER_CR": 1.5,
        }]
        result = build_focus_list(data)
        missed = next(x for x in result["technicalOnlyDiscoveries"] if x["symbol"] == "MISSEDWINNER")
        self.assertEqual(missed["engineRanks"]["V3"], 75)
        self.assertEqual(missed["engineRanks"]["Precision-first"], 82)
        self.assertEqual(missed["technicalRankerSupport"], 2)
        self.assertEqual(missed["discoveryStatus"], "technical_only_unconfirmed")
        self.assertEqual(missed["featureCoverageSources"]["RET1"], "Full-universe snapshot")
        self.assertEqual(missed["entryStatus"], "awaiting_intraday_confirmation")

    def test_full_universe_denominator_includes_low_coverage_unranked_identities(self):
        data = snapshot()
        low_coverage = {
            "SYMBOL": "LOWCOVERAGE", "SERIES": "EQ", "ISIN": "INE999L01011",
            "MARKET_CAP_CLASS": "Small Cap",
            "V3_RANK": None, "PRECISION_RANK": None, "LAF_RANK": None,
            "V3_FEATURE_COVERAGE": 0.375, "PRECISION_FEATURE_COVERAGE": 0.375,
            "LAF_FEATURE_COVERAGE": 0.4,
            "V3_MISSING_FEATURES": ["RET20", "REL_VOL20", "REL_TURN20"],
        }
        ranked = {
            "SYMBOL": "RANKEDONLY", "SERIES": "EQ", "ISIN": "INE999R01011",
            "MARKET_CAP_CLASS": "Small Cap",
            "V3_RANK": 75, "PRECISION_RANK": 82,
            "PRECISION_EVIDENCE_FAMILIES": 3,
            "V3_FEATURE_COVERAGE": 1.0, "PRECISION_FEATURE_COVERAGE": 1.0,
        }
        # Duplicate rows must not inflate the point-in-time universe denominator.
        data["featureUniverse"] = [ranked, low_coverage, dict(low_coverage)]

        result = build_focus_list(data)

        self.assertEqual(result["fullUniverseRowCount"], 2)
        self.assertEqual(result["fullUniverseRankedRowCount"], 1)
        self.assertEqual(result["fullUniverseUnrankedRowCount"], 1)
        self.assertNotIn("LOWCOVERAGE", {x["symbol"] for x in result["candidates"]})
        self.assertNotIn("LOWCOVERAGE", {x["symbol"] for x in result["technicalOnlyDiscoveries"]})
        self.assertIn("RANKEDONLY", {x["symbol"] for x in result["technicalOnlyDiscoveries"]})

    def test_full_universe_identity_conflict_is_excluded(self):
        data = snapshot()
        data["featureUniverse"] = [{
            "SYMBOL": "AAA", "SERIES": "EQ", "ISIN": "INE999Z01011",
            "MARKET_CAP_CLASS": "Small Cap", "V3_RANK": 70,
            "PRECISION_RANK": 71, "PRECISION_EVIDENCE_FAMILIES": 3,
            "RET1": 0.01, "RET5": 0.02, "RET20": 0.04,
            "REL_VOL20": 1.0, "REL_TURN20": 1.0, "BREAK20": 0.0,
            "CLOSE_LOCATION": 0.5, "VOL_NORM_MOM": 0.2,
        }]
        result = build_focus_list(data)
        self.assertNotIn("AAA", {x["symbol"] for x in result["candidates"]})
        self.assertGreaterEqual(result["identityConflictsExcluded"], 1)
        self.assertEqual(result["fullUniverseRowCount"], 0)

    def test_cli_loads_matching_feature_sidecar_for_immutable_shadow(self):
        payload = snapshot()
        sidecar_rows = [{
            "SYMBOL": "MISSEDWINNER", "SERIES": "EQ", "ISIN": "INE999Z01011",
            "MARKET_CAP_CLASS": "Small Cap", "V3_RANK": 75,
            "PRECISION_RANK": 82, "PRECISION_EVIDENCE_FAMILIES": 3,
            "RET1": 0.015, "RET5": 0.04, "RET20": 0.09,
            "REL_VOL20": 2.0, "REL_TURN20": 2.2, "BREAK20": 1.0,
            "CLOSE_LOCATION": 0.82, "VOL_NORM_MOM": 0.7,
            "VOLATILITY20": 0.025,
        }]
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_path = root / "shadow.json"
            feature_path = root / "features.json"
            output_dir = root / "focus"
            input_path.write_text(json.dumps(payload), encoding="utf-8")
            feature_path.write_text(json.dumps({
                "asOf": payload["asOf"], "rowCount": len(sidecar_rows),
                "source": "same verified point-in-time dashboard cross-section used by V3 and Precision-first",
                "rows": sidecar_rows,
            }), encoding="utf-8")
            command = [
                sys.executable, str(ROOT / "scripts" / "build_daily_focus_list.py"),
                "--input", str(input_path), "--feature-input", str(feature_path),
                "--output-dir", str(output_dir),
            ]
            completed = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            current = json.loads((output_dir / "current.json").read_text(encoding="utf-8"))
            found = next(x for x in current["technicalOnlyDiscoveries"] if x["symbol"] == "MISSEDWINNER")
            self.assertEqual(found["engineRanks"]["V3"], 75)
            self.assertEqual(found["engineRanks"]["Precision-first"], 82)

    def test_historical_reconstructed_sidecar_is_not_used_for_live_focus(self):
        payload = snapshot()
        sidecar_rows = [{
            "SYMBOL": "RECONSTRUCTED", "SERIES": "EQ", "ISIN": "INE999Z01011",
            "MARKET_CAP_CLASS": "Small Cap", "V3_RANK": 1,
            "PRECISION_RANK": 1, "PRECISION_EVIDENCE_FAMILIES": 3,
            "RET1": 0.01, "RET5": 0.02, "RET20": 0.04,
            "REL_VOL20": 1.0, "REL_TURN20": 1.0, "BREAK20": 0.0,
            "CLOSE_LOCATION": 0.5, "VOL_NORM_MOM": 0.2,
        }]
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_path = root / "shadow.json"
            feature_path = root / "features.json"
            output_dir = root / "focus"
            input_path.write_text(json.dumps(payload), encoding="utf-8")
            feature_path.write_text(json.dumps({
                "asOf": payload["asOf"], "rowCount": 1,
                "rankComparableToPublished": False, "rows": sidecar_rows,
            }), encoding="utf-8")
            command = [
                sys.executable, str(ROOT / "scripts" / "build_daily_focus_list.py"),
                "--input", str(input_path), "--feature-input", str(feature_path),
                "--output-dir", str(output_dir),
            ]
            completed = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            current = json.loads((output_dir / "current.json").read_text(encoding="utf-8"))
            self.assertNotIn("RECONSTRUCTED", {x["symbol"] for x in current["candidates"]})

    def test_single_ranker_candidates_are_not_promoted(self):
        result = build_focus_list(snapshot())
        symbols = {x["symbol"] for x in result["candidates"]}
        self.assertNotIn("ONLYV2", symbols)
        self.assertEqual(result["rejectedSingleRankerOrLess"], 1)

    def test_rejects_non_eq_large_cap_and_invalid_isin(self):
        data = snapshot()
        data["v2Top50"].extend([
            {"rank": 1, "symbol": "BEONLY", "series": "BE", "isin": "INE000E01011",
             "marketCapClass": "Small Cap", "evidenceFamilies": ["A", "B"]},
            {"rank": 1, "symbol": "LARGECAP", "series": "EQ", "isin": "INE000F01011",
             "marketCapClass": "Large Cap", "evidenceFamilies": ["A", "B"]},
            {"rank": 1, "symbol": "BADISIN", "series": "EQ", "isin": "BAD",
             "marketCapClass": "Small Cap", "evidenceFamilies": ["A", "B"]},
        ])
        result = build_focus_list(data)
        symbols = {x["symbol"] for x in result["candidates"]}
        self.assertFalse({"BEONLY", "LARGECAP", "BADISIN"} & symbols)

    def test_identity_conflicts_are_excluded(self):
        data = snapshot()
        data["v3Top50"].append({
            "V3_RANK": 4, "SYMBOL": "AAA", "SERIES": "EQ", "ISIN": "INE999A01011",
            "MARKET_CAP_CLASS": "Small Cap"
        })
        result = build_focus_list(data)
        self.assertNotIn("AAA", {x["symbol"] for x in result["candidates"]})
        self.assertEqual(result["identityConflictsExcluded"], 1)

    def test_fewer_than_five_are_returned_without_padding(self):
        data = snapshot()
        data["v3Top50"] = data["v3Top50"][:1]
        data["precisionFirstTop50"] = data["precisionFirstTop50"][:1]
        data["liquidityAwareTop50"] = data["liquidityAwareTop50"][:1]
        result = build_focus_list(data)
        self.assertEqual(len(result["candidates"]), 1)

    def test_large_prior_day_move_is_flagged_not_automatically_rejected(self):
        result = build_focus_list(snapshot())
        ccc = next(x for x in result["riskBlockedCandidates"] if x["symbol"] == "CCC")
        self.assertTrue(ccc["riskFlags"])
        self.assertIn("Prior-session surge", ccc["riskFlags"][0])
        self.assertEqual(ccc["entryStatus"], "blocked_risk_review")
        self.assertFalse(ccc["entryConfirmed"])

    def test_builder_writes_newline_and_preserves_daily_archive(self):
        payload = snapshot()
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_path = root / "shadow.json"
            output_dir = root / "focus"
            input_path.write_text(json.dumps(payload), encoding="utf-8")
            command = [
                sys.executable, str(ROOT / "scripts" / "build_daily_focus_list.py"),
                "--input", str(input_path), "--output-dir", str(output_dir),
            ]
            first = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(first.returncode, 0, first.stderr)
            archive = output_dir / "daily" / "2026-12-01.json"
            current = output_dir / "current.json"
            original_archive = archive.read_bytes()
            self.assertTrue(original_archive.endswith(bytes([10])))
            ranking_archive = output_dir / "rankings" / "daily" / "2026-12-01.json"
            self.assertTrue(ranking_archive.is_file())
            original_ranking_archive = ranking_archive.read_bytes()
            ranking_payload = json.loads(original_ranking_archive.decode("utf-8"))
            self.assertEqual(ranking_payload["entryScoringVersion"], 3)
            self.assertEqual(ranking_payload["rankCount"], len(ranking_payload["rankedCandidates"]))
            self.assertNotIn("features", ranking_payload["rankedCandidates"][0])
            self.assertNotIn("rankedCandidates", json.loads(current.read_text(encoding="utf-8")))
            self.assertNotIn(bytes([92, 110]), original_archive)
            payload["v2Top50"][0]["rank"] = 50
            input_path.write_text(json.dumps(payload), encoding="utf-8")
            second = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(archive.read_bytes(), original_archive)
            self.assertEqual(ranking_archive.read_bytes(), original_ranking_archive)
            current_payload = json.loads(current.read_text(encoding="utf-8"))
            self.assertEqual(current_payload["candidates"][0]["symbol"], "BBB")
            self.assertEqual(current_payload["focusContractVersion"], 3)
            self.assertIn("discoveryStatus", current_payload)

    def test_real_repository_shadow_snapshot_is_compatible(self):
        shadow_path = ROOT / "data" / "shadow" / "current.json"
        if not shadow_path.is_file():
            self.skipTest("Repository shadow snapshot is not present in this checkout")
        shadow = json.loads(shadow_path.read_text(encoding="utf-8"))
        result = build_focus_list(shadow)
        self.assertIn(result["status"], {"shortlist_ready", "no_qualifying_candidates"})
        self.assertLessEqual(len(result["candidates"]), 5)
        for candidate in result["candidates"]:
            self.assertEqual(candidate["series"], "EQ")
            self.assertIn(candidate["marketCapClass"], {"Small Cap", "Mid Cap"})
            self.assertEqual(candidate["independentFamilySupport"], 2)
            self.assertGreaterEqual(candidate["rankerSupport"], 2)
            self.assertGreaterEqual(candidate["evidenceFamilyCount"], 2)
            self.assertIsNone(candidate["probability"])

        # Exercise the actual CLI against the checked-in snapshot, not just the
        # pure ranking function, and verify both current + immutable outputs.
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir) / "focus"
            command = [
                sys.executable,
                str(ROOT / "scripts" / "build_daily_focus_list.py"),
                "--input", str(shadow_path),
                "--output-dir", str(output_dir),
            ]
            completed = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            current_path = output_dir / "current.json"
            version_suffix = (
                "-v3.2" if shadow.get("rankingAlgorithmVersion") == "athena-v3.2"
                else "-v3.1" if shadow.get("rankingAlgorithmVersion") == "athena-v3.1"
                else ""
            )
            archive_path = output_dir / "daily" / f"{result['asOf']}{version_suffix}.json"
            self.assertTrue(current_path.is_file())
            self.assertTrue(archive_path.is_file())
            actual = json.loads(current_path.read_text(encoding="utf-8"))
            self.assertEqual(actual["asOf"], result["asOf"])
            self.assertLessEqual(len(actual["candidates"]), 5)
            self.assertTrue(archive_path.read_bytes().endswith(bytes([10])))

    def test_missing_ranker_payload_is_data_blocked_not_zero_discoveries(self):
        data = snapshot()
        data["v3Top50"] = None
        data["precisionFirstTop50"] = None
        data["liquidityAwareTop50"] = None
        result = build_focus_list(data)
        self.assertEqual(result["status"], "blocked_incomplete_shadow_data")
        self.assertEqual(result["discoveryStatus"], "data_blocked")
        self.assertIsNone(result["noResearchDiscoveries"])

    def test_empty_ranker_payloads_are_data_blocked_not_zero_discoveries(self):
        data = snapshot()
        data["v2Top50"] = []
        data["v3Top50"] = []
        data["precisionFirstTop50"] = []
        data["liquidityAwareTop50"] = []
        result = build_focus_list(data)
        self.assertEqual(result["status"], "blocked_incomplete_shadow_data")
        self.assertEqual(result["discoveryStatus"], "data_blocked")
        self.assertIsNone(result["noResearchDiscoveries"])

    def test_valid_focus_result_uses_discovery_not_tradeability_semantics(self):
        result = build_focus_list(snapshot())
        self.assertEqual(result["discoveryStatus"], "available")
        self.assertFalse(result["noResearchDiscoveries"])
        self.assertFalse(result["noQualifyingCandidates"])
        self.assertTrue(all(row["tradeabilityStatus"] == "Research only · entry confirmation and Trade Filter not passed"
                            for row in result["candidates"]))
        self.assertTrue(all(row["confidence"] == "Not predictive" for row in result["candidates"]))
        self.assertTrue(all(row["entryConfirmed"] is False for row in result["candidates"]))

    def test_entry_gate_penalizes_late_moves_without_deleting_discoveries(self):
        result = build_focus_list(snapshot())
        ccc = next(x for x in result["riskBlockedCandidates"] if x["symbol"] == "CCC")
        self.assertGreater(ccc["riskPenaltyPoints"], 0)
        self.assertLess(ccc["riskAdjustedResearchScore"], ccc["consensusScore"])
        self.assertEqual(ccc["entryStatus"], "blocked_risk_review")
        self.assertFalse(ccc["entryConfirmed"])
        self.assertFalse(ccc["paperTradeEligible"])
        self.assertIsNone(ccc["predictedReturnPct"])
        self.assertIsNone(ccc["probability"])

    def test_all_blocked_discoveries_do_not_masquerade_as_no_discoveries(self):
        data = snapshot()
        for source in (data["precisionFirstTop50"][:2], data["liquidityAwareTop50"][:2]):
            for row in source:
                for key in ("RET1", "RET5", "RET20", "REL_VOL20", "REL_TURN20", "BREAK20",
                            "CLOSE_LOCATION", "VOL_NORM_MOM", "MEDIAN_TURNOVER_CR"):
                    row.pop(key, None)
        result = build_focus_list(data)
        self.assertTrue(result["candidates"])
        self.assertEqual(result["entryQualifiedCandidates"], [])
        self.assertGreater(result["riskBlockedCandidateCount"], 0)
        self.assertEqual(result["discoveryStatus"], "available")
        self.assertFalse(result["noResearchDiscoveries"])
        self.assertFalse(result["noQualifyingCandidates"])

    def test_missing_entry_features_are_explicit_and_fail_closed(self):
        data = snapshot()
        # Give all rankers enough metadata to discover AAA, but leave daily
        # confirmation context incomplete.
        for source in (data["precisionFirstTop50"], data["liquidityAwareTop50"]):
            for key in ("RET1", "RET5", "RET20", "REL_VOL20", "REL_TURN20", "BREAK20",
                        "CLOSE_LOCATION", "VOL_NORM_MOM", "MEDIAN_TURNOVER_CR"):
                source[0].pop(key, None)
        result = build_focus_list(data)
        aaa = next(x for x in result["candidates"] if x["symbol"] == "AAA")
        self.assertEqual(aaa["entryStatus"], "blocked_incomplete_features")
        self.assertGreater(aaa["featureCompleteness"]["missing"].__len__(), 0)
        self.assertFalse(aaa["entryConfirmed"])
        self.assertIn("CLOSE_LOCATION", aaa["featureCompleteness"]["missing"])

    def test_risk_adjusted_sort_is_separate_from_raw_consensus_rank(self):
        data = snapshot()
        data["v2Top50"][0]["rank"], data["v2Top50"][1]["rank"] = 2, 1
        data["v3Top50"][0]["V3_RANK"], data["v3Top50"][1]["V3_RANK"] = 2, 1
        data["precisionFirstTop50"][0]["PRECISION_RANK"], data["precisionFirstTop50"][1]["PRECISION_RANK"] = 2, 1
        data["precisionFirstTop50"][0].update({
            "RET1": 0.02, "RET5": 0.05, "RET20": 0.10,
            "REL_VOL20": 1.5, "REL_TURN20": 1.3, "BREAK20": 1.0,
            "CLOSE_LOCATION": 0.8, "VOL_NORM_MOM": 0.5, "MEDIAN_TURNOVER_CR": 2.5,
        })
        data["precisionFirstTop50"][1].update({
            "RET1": 0.16, "RET5": 0.35, "RET20": 0.45,
            "REL_VOL20": 40.0, "REL_TURN20": 35.0, "BREAK20": 1.0,
            "CLOSE_LOCATION": 0.9, "VOL_NORM_MOM": 1.5, "MEDIAN_TURNOVER_CR": 1.2,
        })
        data["liquidityAwareTop50"][0].update(data["precisionFirstTop50"][0])
        data["liquidityAwareTop50"][1].update(data["precisionFirstTop50"][1])
        result = build_focus_list(data)
        rows = {x["symbol"]: x for x in result["entryQualifiedCandidates"]}
        blocked = {x["symbol"]: x for x in result["riskBlockedCandidates"]}
        self.assertIn("AAA", rows)
        self.assertIn("BBB", blocked)
        self.assertLess(blocked["BBB"]["riskAdjustedResearchScore"], blocked["BBB"]["consensusScore"])
        self.assertLess(blocked["BBB"]["entryOpportunityScore"], rows["AAA"]["entryOpportunityScore"])
        self.assertEqual(blocked["BBB"]["consensusRank"], 1)
        self.assertIn("BBB", {x["symbol"] for x in result["candidates"]})
        self.assertLess(rows["AAA"]["entryOpportunityRank"], blocked["BBB"]["entryOpportunityRank"])
        self.assertEqual(rows["AAA"]["entryStatus"], "awaiting_intraday_confirmation")
        self.assertFalse(rows["AAA"]["entryConfirmed"])

    def test_legacy_immutable_archive_is_not_overwritten_but_current_pointer_is_migrated(self):
        payload = snapshot()
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_path = root / "shadow.json"
            output_dir = root / "focus"
            archive_dir = output_dir / "daily"
            archive_dir.mkdir(parents=True)
            legacy = {
                "schemaVersion": 1,
                "status": "shortlist_ready",
                "asOf": "2026-12-01",
                "candidates": [{"symbol": "LEGACY"}],
                "noQualifyingCandidates": False,
            }
            archive = archive_dir / "2026-12-01.json"
            legacy_bytes = (json.dumps(legacy, indent=2) + "\n").encode("utf-8")
            archive.write_bytes(legacy_bytes)
            input_path.write_text(json.dumps(payload), encoding="utf-8")
            command = [
                sys.executable, str(ROOT / "scripts" / "build_daily_focus_list.py"),
                "--input", str(input_path), "--output-dir", str(output_dir),
            ]
            completed = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(archive.read_bytes(), legacy_bytes)
            current = json.loads((output_dir / "current.json").read_text(encoding="utf-8"))
            self.assertEqual(current["focusContractVersion"], 3)
            self.assertEqual(current["discoveryStatus"], "available")
            self.assertFalse(current["noResearchDiscoveries"])
            self.assertNotEqual(current["candidates"][0]["symbol"], "LEGACY")

    def test_invalid_snapshot_fails_closed(self):
        result = build_focus_list({"status": "wrong", "asOf": "2026-12-01"})
        self.assertEqual(result["status"], "blocked_invalid_shadow_input")
        self.assertEqual(result["candidates"], [])


    def test_absolute_turnover_floor_moves_thin_discovery_to_review_queue(self):
        result = assess_entry_confirmation({
            "RET1": 0.02, "RET5": 0.03, "RET20": 0.08,
            "REL_VOL20": 2.0, "REL_TURN20": 2.0, "BREAK20": 1.0,
            "CLOSE_LOCATION": 0.8, "VOL_NORM_MOM": 0.6,
            "MEDIAN_TURNOVER_CR": 0.05,
        }, consensus_score=80.0)
        self.assertEqual(result["entryScoringVersion"], 3)
        self.assertEqual(result["entryStatus"], "blocked_risk_review")
        self.assertTrue(any("median turnover below INR 0.25 crore" in x for x in result["riskFlags"]))
        self.assertFalse(result["paperTradeEligible"])

    def test_entry_opportunity_v3_deprioritises_completed_surges(self):
        result = assess_entry_confirmation({
            "RET1": 0.1297, "RET5": 0.3121, "RET20": 0.2934,
            "REL_VOL20": 90.23, "REL_TURN20": 119.78, "BREAK20": 1.0,
            "CLOSE_LOCATION": 0.9, "VOL_NORM_MOM": 1.0, "MEDIAN_TURNOVER_CR": 2.0,
        }, consensus_score=100.0)
        self.assertEqual(result["entryScoringVersion"], 3)
        self.assertEqual(result["riskPenaltyPoints"], 88)
        self.assertEqual(result["entryOpportunityScore"], 12.0)
        self.assertEqual(result["riskAdjustedResearchScore"], result["entryOpportunityScore"])
        self.assertFalse(result["entryConfirmed"])
        self.assertFalse(result["paperTradeEligible"])

    def test_entry_opportunity_score_is_floored_at_zero_not_capped_at_fifty_penalty(self):
        result = assess_entry_confirmation({
            "RET1": 0.20, "RET5": 0.50, "RET20": 0.50,
            "REL_VOL20": 100.0, "REL_TURN20": 100.0, "BREAK20": 1.0,
            "CLOSE_LOCATION": 0.1, "VOL_NORM_MOM": 2.0, "MEDIAN_TURNOVER_CR": 2.0,
        }, consensus_score=100.0)
        self.assertEqual(result["riskPenaltyPoints"], 100)
        self.assertEqual(result["entryOpportunityScore"], 0.0)

if __name__ == "__main__":
    unittest.main()
