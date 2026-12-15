from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from daily_model_performance import _rank_rows, _row_lookup, attach_frozen_consensus_archive, attach_frozen_entry_ranking_archive, attach_frozen_focus_archive, evaluate_forecast, load_model_challenger_summary, resolve_consensus_archive_path, aggregate_scorecard, resolve_shadow_archive_path, resolve_shadow_archive_dates, resolve_versioned_session_archive


def shadow_snapshot():
    return {
        "status": "shadow_rankings_only",
        "asOf": "2026-12-01",
        "predictedReturns": False,
        "probabilities": False,
        "v2Top50": [
            {"rank": 1, "symbol": "ALPHA", "series": "EQ", "isin": "INE000A01011", "marketCapClass": "Small Cap"},
            {"rank": 2, "symbol": "BETA", "series": "EQ", "isin": "INE000B01011", "marketCapClass": "Mid Cap"},
        ],
        "v3Top50": [],
        "precisionFirstTop50": [],
    }


def price_panel():
    rows = []
    closes = {
        "ALPHA": [100.0, 110.0, 120.0],
        "BETA": [100.0, 90.0, 95.0],
        "GAMMA": [100.0, 105.0, 110.0],
    }
    opens = {
        "ALPHA": [99.0, 100.0, 110.0],
        "BETA": [99.0, 100.0, 92.0],
        "GAMMA": [99.0, 100.0, 105.0],
    }
    dates = ["2026-12-01", "2026-12-02", "2026-12-03"]
    isins = {"ALPHA": "INE000A01011", "BETA": "INE000B01011", "GAMMA": "INE000C01011"}
    for symbol, values in closes.items():
        for date, open_price, close in zip(dates, opens[symbol], values):
            rows.append({
                "DATE": date, "SYMBOL": symbol, "SERIES": "EQ", "ISIN": isins[symbol],
                "MARKET_CAP_CLASS": "Small Cap", "PIT_ELIGIBLE": True,
                "OPEN_PRICE": open_price, "CLOSE_PRICE": close,
                "PIT_MAPPING_STATUS": "verified_small_mid_eq",
            })
    frame = pd.DataFrame(rows)
    return _row_lookup(frame)


def entry_ranking_archive():
    return {
        "schemaVersion": 1,
        "asOf": "2026-12-01",
        "entryScoringVersion": 2,
        "rankCount": 2,
        "rankedCandidates": [
            {
                "symbol": "ALPHA", "series": "EQ", "isin": "INE000A01011",
                "marketCapClass": "Small Cap", "consensusRank": 2,
                "entryOpportunityRank": 1, "consensusScore": 70.0,
                "entryOpportunityScore": 70.0, "entryStatus": "awaiting_intraday_confirmation",
            },
            {
                "symbol": "BETA", "series": "EQ", "isin": "INE000B01011",
                "marketCapClass": "Mid Cap", "consensusRank": 1,
                "entryOpportunityRank": 2, "consensusScore": 90.0,
                "entryOpportunityScore": 40.0, "entryStatus": "blocked_risk_review",
            },
        ],
    }


class DailyModelPerformanceTests(unittest.TestCase):
    def test_legacy_model_challenger_artifact_is_not_loaded_in_nse_only_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "data" / "model_challenger" / "current.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({
                "asOf": "2026-12-07",
                "probabilitiesAllowed": False,
                "predictedReturnsAllowed": False,
                "trainingReadiness": {"status": "panel_built_pending_model_preflight"},
                "report": {
                    "status": "evaluated_not_promoted",
                    "training_started": True,
                    "walk_forward": {
                        "target": "next-session open-to-close return",
                        "methods": {"ensemble": {
                            "test_sessions": 120,
                            "top_5pct_recall_at_k": 0.12,
                            "beats_best_baseline_top5pct_recall": True,
                        }},
                    },
                    "latest_fit": {"candidates": [{"symbol": "AAA", "rank": 1}]},
                    "release_gate": {"ready": False, "reasons": ["Holdout not passed"]},
                },
            }), encoding="utf-8")
            result = load_model_challenger_summary(root)
            self.assertEqual(result["status"], "disabled_nse_only_mode")
            self.assertFalse(result["trainingStarted"])
            self.assertFalse(result["releaseReady"])
            self.assertFalse(result["probabilitiesAllowed"])
            self.assertEqual(result["topCandidates"], [])
            self.assertIn("NSE-only mode", result["note"])

    def test_model_challenger_missing_report_is_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = load_model_challenger_summary(Path(tmp))
            self.assertEqual(result["status"], "disabled_nse_only_mode")
            self.assertFalse(result["trainingStarted"])

    def test_v31_ranker_labels_do_not_mix_with_legacy_v3(self):
        shadow = shadow_snapshot()
        shadow["rankingAlgorithmVersion"] = "athena-v3.1"
        shadow["v3Top50"] = [{
            "V3_RANK": 1, "SYMBOL": "ALPHA", "SERIES": "EQ",
            "ISIN": "INE000A01011", "MARKET_CAP_CLASS": "Small Cap",
        }]
        shadow["precisionFirstTop50"] = [{
            "PRECISION_RANK": 1, "SYMBOL": "BETA", "SERIES": "EQ",
            "ISIN": "INE000B01011", "MARKET_CAP_CLASS": "Mid Cap",
        }]
        ranked = _rank_rows(shadow)
        self.assertIn("V3.1", ranked)
        self.assertIn("Precision-first v3.1", ranked)
        self.assertNotIn("V3", ranked)
        self.assertNotIn("Precision-first", ranked)
        lookup, universe = price_panel()
        report = evaluate_forecast(shadow, ["2026-12-01", "2026-12-02", "2026-12-03"], lookup, universe)
        self.assertEqual(report["rankingAlgorithmVersion"], "athena-v3.1")
        self.assertIn("V3.1", {row["model"] for row in report["models"]})
        self.assertNotIn("V3", {row["model"] for row in report["models"]})

    def test_v32_ranker_labels_and_laf_outcomes_are_kept_separate(self):
        shadow = shadow_snapshot()
        shadow["rankingAlgorithmVersion"] = "athena-v3.2"
        shadow["v3Top50"] = [{
            "V3_RANK": 1, "SYMBOL": "ALPHA", "SERIES": "EQ",
            "ISIN": "INE000A01011", "MARKET_CAP_CLASS": "Small Cap",
        }]
        shadow["precisionFirstTop50"] = [{
            "PRECISION_RANK": 1, "SYMBOL": "BETA", "SERIES": "EQ",
            "ISIN": "INE000B01011", "MARKET_CAP_CLASS": "Mid Cap",
        }]
        shadow["liquidityAwareTop50"] = [{
            "LAF_RANK": 1, "SYMBOL": "ALPHA", "SERIES": "EQ",
            "ISIN": "INE000A01011", "MARKET_CAP_CLASS": "Small Cap",
        }]
        ranked = _rank_rows(shadow)
        self.assertIn("V3.2", ranked)
        self.assertIn("Precision-first v3.2", ranked)
        self.assertIn("Liquidity-aware v3.2", ranked)
        self.assertNotIn("V3", ranked)
        lookup, universe = price_panel()
        report = evaluate_forecast(shadow, ["2026-12-01", "2026-12-02", "2026-12-03"], lookup, universe)
        self.assertEqual(report["schemaVersion"], 3)
        self.assertIn("Liquidity-aware v3.2", {row["model"] for row in report["models"]})

    def test_v32_ranker_labels_and_laf_outcomes_are_kept_separate(self):
        shadow = shadow_snapshot()
        shadow["rankingAlgorithmVersion"] = "athena-v3.2"
        shadow["v3Top50"] = [{
            "V3_RANK": 1, "SYMBOL": "ALPHA", "SERIES": "EQ",
            "ISIN": "INE000A01011", "MARKET_CAP_CLASS": "Small Cap",
        }]
        shadow["precisionFirstTop50"] = [{
            "PRECISION_RANK": 1, "SYMBOL": "BETA", "SERIES": "EQ",
            "ISIN": "INE000B01011", "MARKET_CAP_CLASS": "Mid Cap",
        }]
        shadow["liquidityAwareTop50"] = [{
            "LAF_RANK": 1, "SYMBOL": "ALPHA", "SERIES": "EQ",
            "ISIN": "INE000A01011", "MARKET_CAP_CLASS": "Small Cap",
        }]
        ranked = _rank_rows(shadow)
        self.assertIn("V3.2", ranked)
        self.assertIn("Precision-first v3.2", ranked)
        self.assertIn("Liquidity-aware v3.2", ranked)
        self.assertNotIn("V3", ranked)
        lookup, universe = price_panel()
        report = evaluate_forecast(shadow, ["2026-12-01", "2026-12-02", "2026-12-03"], lookup, universe)
        self.assertEqual(report["schemaVersion"], 3)
        self.assertIn("Liquidity-aware v3.2", {row["model"] for row in report["models"]})

    def test_scorecard_keeps_v30_and_v31_model_labels_separate(self):
        reports = [
            {"models": [{
                "model": "V3", "topK": 10, "status": "available",
                "horizons": [{
                    "status": "scored", "horizonSessions": 1,
                    "scoredCandidates": 10, "availableRankedCandidates": 10,
                    "positiveHitRatePct": 60.0, "meanReturnPct": 2.0,
                    "medianReturnPct": 1.5, "excessVsUniverseMeanPct": 0.5,
                    "precisionAtKActualTopPerformersPct": 40.0,
                    "recallAtKActualTopPerformersPct": 40.0,
                }],
            }]},
            {"models": [{
                "model": "V3.1", "topK": 10, "status": "available",
                "horizons": [{
                    "status": "scored", "horizonSessions": 1,
                    "scoredCandidates": 8, "availableRankedCandidates": 8,
                    "positiveHitRatePct": 50.0, "meanReturnPct": 1.0,
                    "medianReturnPct": 0.8, "excessVsUniverseMeanPct": -0.2,
                    "precisionAtKActualTopPerformersPct": 30.0,
                    "recallAtKActualTopPerformersPct": 30.0,
                }],
            }]},
        ]
        scorecard = aggregate_scorecard(reports)
        self.assertEqual({row["model"] for row in scorecard}, {"V3", "V3.1"})
        self.assertEqual(len(scorecard), 2)

    def test_v32_shadow_archive_is_preferred_over_v31_and_v30(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / "data" / "shadow" / "daily"
            directory.mkdir(parents=True)
            legacy = directory / "2026-12-14.json"
            v31 = directory / "2026-12-14-v3.1.json"
            v32 = directory / "2026-12-14-v3.2.json"
            legacy.write_text('{"rankingAlgorithmVersion":"legacy-v3.0"}', encoding="utf-8")
            v31.write_text('{"rankingAlgorithmVersion":"athena-v3.1"}', encoding="utf-8")
            self.assertEqual(resolve_shadow_archive_path(root, "2026-12-14"), v31)
            v32.write_text('{"rankingAlgorithmVersion":"athena-v3.2"}', encoding="utf-8")
            self.assertEqual(resolve_shadow_archive_path(root, "2026-12-14"), v32)
            self.assertEqual(resolve_shadow_archive_dates(root), ["2026-12-14"])

    def test_v32_shadow_archive_is_preferred_over_v31_and_v30(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / "data" / "shadow" / "daily"
            directory.mkdir(parents=True)
            legacy = directory / "2026-12-14.json"
            v31 = directory / "2026-12-14-v3.1.json"
            v32 = directory / "2026-12-14-v3.2.json"
            legacy.write_text('{"rankingAlgorithmVersion":"legacy-v3.0"}', encoding="utf-8")
            v31.write_text('{"rankingAlgorithmVersion":"athena-v3.1"}', encoding="utf-8")
            self.assertEqual(resolve_shadow_archive_path(root, "2026-12-14"), v31)
            v32.write_text('{"rankingAlgorithmVersion":"athena-v3.2"}', encoding="utf-8")
            self.assertEqual(resolve_shadow_archive_path(root, "2026-12-14"), v32)
            self.assertEqual(resolve_shadow_archive_dates(root), ["2026-12-14"])

    def test_v31_shadow_archive_is_preferred_without_rewriting_v30(self):
        from daily_model_performance import resolve_shadow_archive_path, resolve_shadow_archive_dates

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / "data" / "shadow" / "daily"
            directory.mkdir(parents=True)
            legacy = directory / "2026-12-14.json"
            versioned = directory / "2026-12-14-v3.1.json"
            legacy.write_text('{"asOf":"2026-12-14","rankingAlgorithmVersion":"legacy-v3.0"}', encoding="utf-8")
            self.assertEqual(resolve_shadow_archive_path(root, "2026-12-14"), legacy)
            versioned.write_text('{"asOf":"2026-12-14","rankingAlgorithmVersion":"athena-v3.1"}', encoding="utf-8")
            self.assertEqual(resolve_shadow_archive_path(root, "2026-12-14"), versioned)
            self.assertEqual(resolve_shadow_archive_dates(root), ["2026-12-14"])
            self.assertEqual(json.loads(legacy.read_text())["rankingAlgorithmVersion"], "legacy-v3.0")

    def test_v31_related_archives_never_fall_back_to_v30(self):
        from daily_model_performance import resolve_versioned_session_archive

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / "data" / "focus" / "daily"
            directory.mkdir(parents=True)
            legacy = directory / "2026-12-14.json"
            legacy.write_text("{}", encoding="utf-8")
            self.assertIsNone(resolve_versioned_session_archive(
                root, "focus/daily", "2026-12-14", "athena-v3.1"
            ))
            versioned = directory / "2026-12-14-v3.1.json"
            versioned.write_text("{}", encoding="utf-8")
            self.assertEqual(resolve_versioned_session_archive(
                root, "focus/daily", "2026-12-14", "athena-v3.1"
            ), versioned)
            self.assertEqual(resolve_versioned_session_archive(
                root, "focus/daily", "2026-12-14", "legacy-v3.0"
            ), legacy)

    def test_v32_session_and_consensus_archives_do_not_fall_back_to_v31(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            focus = root / "data" / "focus" / "daily"
            consensus = root / "data" / "consensus" / "daily"
            focus.mkdir(parents=True)
            consensus.mkdir(parents=True)
            (focus / "2026-12-14-v3.1.json").write_text("{}", encoding="utf-8")
            (consensus / "2026-12-14-v2-v3.1.json").write_text("{}", encoding="utf-8")
            self.assertIsNone(resolve_versioned_session_archive(
                root, "focus/daily", "2026-12-14", "athena-v3.2"
            ))
            self.assertIsNone(resolve_consensus_archive_path(
                root, "2026-12-14", "athena-v3.2"
            ))
            focus_v32 = focus / "2026-12-14-v3.2.json"
            consensus_v32 = consensus / "2026-12-14-v2-v3.2.json"
            focus_v32.write_text("{}", encoding="utf-8")
            consensus_v32.write_text("{}", encoding="utf-8")
            self.assertEqual(resolve_versioned_session_archive(
                root, "focus/daily", "2026-12-14", "athena-v3.2"
            ), focus_v32)
            self.assertEqual(resolve_consensus_archive_path(
                root, "2026-12-14", "athena-v3.2"
            ), consensus_v32)

    def test_v32_session_and_consensus_archives_do_not_fall_back_to_v31(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            focus = root / "data" / "focus" / "daily"
            consensus = root / "data" / "consensus" / "daily"
            focus.mkdir(parents=True)
            consensus.mkdir(parents=True)
            (focus / "2026-12-14-v3.1.json").write_text("{}", encoding="utf-8")
            (consensus / "2026-12-14-v2-v3.1.json").write_text("{}", encoding="utf-8")
            self.assertIsNone(resolve_versioned_session_archive(
                root, "focus/daily", "2026-12-14", "athena-v3.2"
            ))
            self.assertIsNone(resolve_consensus_archive_path(
                root, "2026-12-14", "athena-v3.2"
            ))
            focus_v32 = focus / "2026-12-14-v3.2.json"
            consensus_v32 = consensus / "2026-12-14-v2-v3.2.json"
            focus_v32.write_text("{}", encoding="utf-8")
            consensus_v32.write_text("{}", encoding="utf-8")
            self.assertEqual(resolve_versioned_session_archive(
                root, "focus/daily", "2026-12-14", "athena-v3.2"
            ), focus_v32)
            self.assertEqual(resolve_consensus_archive_path(
                root, "2026-12-14", "athena-v3.2"
            ), consensus_v32)

    def test_consensus_archive_loader_prefers_version_two_then_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / "data" / "consensus" / "daily"
            directory.mkdir(parents=True)
            legacy = directory / "2026-12-01.json"
            versioned = directory / "2026-12-01-v2.json"
            legacy.write_text("{}", encoding="utf-8")
            self.assertEqual(resolve_consensus_archive_path(root, "2026-12-01"), legacy)
            versioned.write_text("{}", encoding="utf-8")
            self.assertEqual(resolve_consensus_archive_path(root, "2026-12-01"), versioned)
            self.assertIsNone(resolve_consensus_archive_path(root, "2026-12-02"))

    def test_mean_rank_consensus_uses_frozen_published_archive(self):
        shadow = shadow_snapshot()
        consensus = {
            "asOf": "2026-12-01",
            "candidates": [{
                "cumulativeRank": 1, "symbol": "ALPHA", "series": "EQ",
                "isin": "INE000A01011", "marketCapClass": "Small Cap",
            }],
        }
        attached = attach_frozen_consensus_archive(shadow, consensus, "2026-12-01")
        ranked = _rank_rows(attached)
        self.assertEqual([row["symbol"] for row in ranked["Mean-rank consensus"]], ["ALPHA"])

    def test_mean_rank_consensus_is_not_recomputed_without_frozen_archive(self):
        ranked = _rank_rows(shadow_snapshot())
        self.assertEqual(ranked["Mean-rank consensus"], [])

    def test_rrf_evaluation_uses_frozen_published_focus_archive(self):
        shadow = shadow_snapshot()
        focus = {
            "asOf": "2026-12-01",
            "candidates": [{
                "rank": 1, "symbol": "BETA", "series": "EQ",
                "isin": "INE000B01011", "marketCapClass": "Mid Cap",
            }],
        }
        attached = attach_frozen_focus_archive(shadow, focus, "2026-12-01")
        ranked = _rank_rows(attached)
        self.assertEqual([row["symbol"] for row in ranked["RRF Top-5"]], ["BETA"])
        self.assertEqual(ranked["RRF Top-5"][0]["rank"], 1)

    def test_rrf_evaluation_does_not_recompute_when_frozen_focus_archive_is_missing(self):
        ranked = _rank_rows(shadow_snapshot())
        self.assertEqual(ranked["RRF Top-5"], [])

    def test_mismatched_frozen_focus_archive_is_not_attached(self):
        shadow = shadow_snapshot()
        focus = {"asOf": "2026-12-02", "candidates": [{"symbol": "BETA"}]}
        attached = attach_frozen_focus_archive(shadow, focus, "2026-12-01")
        self.assertNotIn("_frozenFocusList", attached)

    def test_outcomes_use_next_session_open_to_horizon_close_and_exact_exchange_sessions(self):
        lookup, universe = price_panel()
        report = evaluate_forecast(
            shadow_snapshot(),
            ["2026-12-01", "2026-12-02", "2026-12-03"],
            lookup,
            universe,
        )
        v2_top5 = next(x for x in report["models"] if x["model"] == "V2" and x["topK"] == 5)
        one = next(x for x in v2_top5["horizons"] if x["horizonSessions"] == 1)
        self.assertEqual(one["entryDate"], "2026-12-02")
        self.assertEqual(one["targetDate"], "2026-12-02")
        self.assertEqual(one["returnBasis"], "raw next-session open-to-horizon-close; gross of execution costs")
        self.assertEqual(one["scoredCandidates"], 2)
        self.assertAlmostEqual(one["meanReturnPct"], 0.0, places=10)
        self.assertAlmostEqual(one["positiveHitRatePct"], 50.0, places=10)
        five = next(x for x in v2_top5["horizons"] if x["horizonSessions"] == 5)
        self.assertEqual(five["status"], "pending_target_session")
        self.assertIsNone(five["meanReturnPct"])

    def test_same_day_price_is_not_counted_as_forecast_success(self):
        lookup, universe = price_panel()
        report = evaluate_forecast(
            shadow_snapshot(),
            ["2026-12-01", "2026-12-02", "2026-12-03"],
            lookup,
            universe,
        )
        row = report["models"][0]["rankedCandidates"][0]
        self.assertEqual(row["outcomes"][0]["entryDate"], "2026-12-02")
        self.assertEqual(row["outcomes"][0]["targetDate"], "2026-12-02")
        self.assertEqual(row["outcomes"][0]["entryOpen"], 100.0)
        self.assertAlmostEqual(
            row["outcomes"][0]["returnPct"],
            (row["outcomes"][0]["targetClose"] / row["outcomes"][0]["entryOpen"] - 1.0) * 100.0,
        )

    def test_unverified_identity_is_excluded_from_model_score(self):
        lookup, universe = price_panel()
        lookup.pop(("2026-12-01", "BETA", "EQ", "INE000B01011"))
        report = evaluate_forecast(
            shadow_snapshot(),
            ["2026-12-01", "2026-12-02", "2026-12-03"],
            lookup,
            universe,
        )
        v2_top5 = next(x for x in report["models"] if x["model"] == "V2" and x["topK"] == 5)
        one = next(x for x in v2_top5["horizons"] if x["horizonSessions"] == 1)
        self.assertEqual(one["scoredCandidates"], 1)
        self.assertEqual(one["outcomeCoveragePct"], 50.0)

    def test_entry_opportunity_v2_is_compared_with_raw_rrf_on_same_frozen_cohort(self):
        shadow = attach_frozen_entry_ranking_archive(
            shadow_snapshot(), entry_ranking_archive(), "2026-12-01"
        )
        ranked = _rank_rows(shadow)
        self.assertEqual(
            [row["symbol"] for row in ranked["Raw RRF Discovery"]],
            ["BETA", "ALPHA"],
        )
        self.assertEqual(
            [row["symbol"] for row in ranked["Entry Opportunity V2"]],
            ["ALPHA", "BETA"],
        )
        lookup, universe = price_panel()
        report = evaluate_forecast(
            shadow,
            ["2026-12-01", "2026-12-02", "2026-12-03"],
            lookup,
            universe,
        )
        entry_top5 = next(
            row for row in report["models"]
            if row["model"] == "Entry Opportunity V2" and row["topK"] == 5
        )
        self.assertEqual(entry_top5["rankedCandidates"][0]["symbol"], "ALPHA")

    def test_entry_opportunity_v3_is_labelled_separately_from_v2(self):
        payload = entry_ranking_archive()
        payload["entryScoringVersion"] = 3
        shadow = attach_frozen_entry_ranking_archive(
            shadow_snapshot(), payload, "2026-12-01"
        )
        ranked = _rank_rows(shadow)
        self.assertIn("Entry Opportunity V3", ranked)
        self.assertNotIn("Entry Opportunity V2", ranked)
        self.assertEqual([row["symbol"] for row in ranked["Entry Opportunity V3"]], ["ALPHA", "BETA"])

    def test_entry_opportunity_archive_requires_exact_date_and_supported_version(self):
        shadow = shadow_snapshot()
        stale = entry_ranking_archive()
        stale["asOf"] = "2026-12-02"
        self.assertNotIn(
            "_frozenEntryOpportunityRankings",
            attach_frozen_entry_ranking_archive(shadow, stale, "2026-12-01"),
        )
        wrong_version = entry_ranking_archive()
        wrong_version["entryScoringVersion"] = 1
        with self.assertRaises(ValueError):
            attach_frozen_entry_ranking_archive(shadow, wrong_version, "2026-12-01")

    def test_entry_opportunity_archive_rejects_incomplete_ordinal_ranks(self):
        payload = entry_ranking_archive()
        payload["rankedCandidates"][1]["entryOpportunityRank"] = 4
        with self.assertRaises(ValueError):
            attach_frozen_entry_ranking_archive(shadow_snapshot(), payload, "2026-12-01")

    def test_missing_frozen_aggregate_archives_are_explicitly_reported(self):
        lookup, universe = price_panel()
        report = evaluate_forecast(
            shadow_snapshot(),
            ["2026-12-01", "2026-12-02", "2026-12-03"],
            lookup,
            universe,
        )
        rrf = next(x for x in report["models"] if x["model"] == "RRF Top-5" and x["topK"] == 5)
        consensus = next(
            x for x in report["models"] if x["model"] == "Mean-rank consensus" and x["topK"] == 5
        )
        self.assertEqual(rrf["status"], "missing_frozen_archive")
        self.assertEqual(consensus["status"], "missing_frozen_archive")
        self.assertFalse(report["archiveAvailability"]["RRF Top-5"])
        self.assertFalse(report["archiveAvailability"]["Mean-rank consensus"])
        self.assertFalse(report["archiveAvailability"]["Entry Opportunity V2"])
        self.assertFalse(report["archiveAvailability"]["Entry Opportunity V3"])
        self.assertFalse(report["archiveAvailability"]["Entry Opportunity V3"])
        entry = next(
            x for x in report["models"]
            if x["model"] == "Entry Opportunity V2" and x["topK"] == 5
        )
        self.assertEqual(entry["status"], "missing_frozen_archive")

    def test_focus_top_five_is_not_padded_to_larger_requested_sizes(self):
        lookup, universe = price_panel()
        report = evaluate_forecast(
            shadow_snapshot(),
            ["2026-12-01", "2026-12-02", "2026-12-03"],
            lookup,
            universe,
        )
        rrf10 = next(x for x in report["models"] if x["model"] == "RRF Top-5" and x["topK"] == 10)
        self.assertEqual(rrf10["status"], "unsupported_list_length")
        self.assertEqual(rrf10["candidateCount"], 0)


if __name__ == "__main__":
    unittest.main()
