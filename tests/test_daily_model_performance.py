from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from daily_model_performance import _rank_rows, _row_lookup, attach_frozen_consensus_archive, attach_frozen_focus_archive, evaluate_forecast, load_model_challenger_summary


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


class DailyModelPerformanceTests(unittest.TestCase):
    def test_model_challenger_is_reported_separately_and_stays_research_only(self):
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
            self.assertEqual(result["status"], "evaluated_not_promoted")
            self.assertTrue(result["trainingStarted"])
            self.assertFalse(result["releaseReady"])
            self.assertFalse(result["probabilitiesAllowed"])
            self.assertEqual(result["outOfSampleMetrics"]["test_sessions"], 120)
            self.assertEqual(result["topCandidates"][0]["symbol"], "AAA")

    def test_model_challenger_missing_report_is_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = load_model_challenger_summary(Path(tmp))
            self.assertEqual(result["status"], "not_available")
            self.assertFalse(result["trainingStarted"])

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
