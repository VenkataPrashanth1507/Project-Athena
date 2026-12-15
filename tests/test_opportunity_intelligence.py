from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from opportunity_intelligence import _price_records, analyze_session, attach_feature_sidecar, summarize_feature_diagnostics


class OpportunityIntelligenceTests(unittest.TestCase):
    def test_price_record_builder_preserves_target_open_for_open_to_close_returns(self):
        import pandas as pd

        frame = pd.DataFrame([{
            "DATE": "2026-12-08",
            "SYMBOL": "ALPHA",
            "SERIES": "EQ",
            "ISIN": "INE000A01011",
            "MARKET_CAP_CLASS": "Small Cap",
            "PIT_ELIGIBLE": True,
            "OPEN_PRICE": 110.0,
            "CLOSE_PRICE": 121.0,
        }])
        records = _price_records(frame)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["open"], 110.0)
        self.assertEqual(records[0]["close"], 121.0)

        shadow = {
            "status": "shadow_rankings_only", "asOf": "2026-12-07",
            "predictedReturns": False, "probabilities": False,
            "v2Top50": [], "v3Top50": [], "precisionFirstTop50": [],
        }
        prior = dict(records[0], date="2026-12-07", open=100.0, close=100.0)
        report = analyze_session("2026-12-07", "2026-12-08", [prior, *records], shadow, top_n=1)
        self.assertEqual(report["status"], "available")
        self.assertAlmostEqual(report["actualTopGainers"][0]["returnPct"], 10.0)
    def test_feature_sidecar_is_attached_only_to_matching_session(self):
        shadow = {"asOf": "2026-12-01", "v2Top50": []}
        sidecar = {"asOf": "2026-12-01", "rowCount": 1, "rows": [{"SYMBOL": "ALPHA"}]}
        attached = attach_feature_sidecar(shadow, sidecar, "2026-12-01")
        self.assertEqual(attached["featureUniverse"], [{"SYMBOL": "ALPHA"}])
        self.assertEqual(attached["_featureUniverseMeta"]["rankSource"], "legacy_unknown")
        self.assertFalse(attached["_featureUniverseMeta"]["rankComparableToPublished"])
        self.assertNotIn("featureUniverse", shadow)
        stale = attach_feature_sidecar(shadow, sidecar, "2026-12-02")
        self.assertNotIn("featureUniverse", stale)

    def test_feature_sidecar_row_count_mismatch_fails_closed(self):
        shadow = {"asOf": "2026-12-01"}
        sidecar = {"asOf": "2026-12-01", "rowCount": 2, "rows": [{"SYMBOL": "ALPHA"}]}
        with self.assertRaises(ValueError):
            attach_feature_sidecar(shadow, sidecar, "2026-12-01")

    def test_actual_gainers_are_compared_with_frozen_rankings(self):
        rows = []
        for symbol, isin, before, after in [
            ("ALPHA", "INE000A01011", 100.0, 120.0),
            ("BETA", "INE000B01011", 100.0, 90.0),
            ("GAMMA", "INE000C01011", 100.0, 110.0),
        ]:
            for date, close in [("2026-12-01", before), ("2026-12-02", after)]:
                rows.append({
                    "date": date, "symbol": symbol, "series": "EQ", "isin": isin,
                    "marketCapClass": "Small Cap", "pitEligible": True,
                    "open": before, "close": close,
                })
        shadow = {
            "status": "shadow_rankings_only", "asOf": "2026-12-01",
            "predictedReturns": False, "probabilities": False,
            "v2Top50": [{"rank": 1, "symbol": "GAMMA", "series": "EQ", "isin": "INE000C01011", "marketCapClass": "Small Cap"}],
            "v3Top50": [], "precisionFirstTop50": [],
        }
        report = analyze_session("2026-12-01", "2026-12-02", rows, shadow, top_n=3)
        self.assertEqual(report["status"], "available")
        self.assertEqual(report["actualTopGainers"][0]["symbol"], "ALPHA")
        self.assertAlmostEqual(report["actualTopGainers"][0]["returnPct"], 20.0)
        self.assertAlmostEqual(report["actualTopGainers"][0]["overnightGapPct"], 0.0)
        self.assertTrue(report["actualTopGainers"][0]["missedByAllPublishedLists"])
        self.assertEqual(report["actualTopGainers"][1]["modelRanks"]["V2"], 1)
        self.assertEqual(report["actualTopLosers"][0]["symbol"], "BETA")
        self.assertEqual(report["missedTopGainersCount"], 2)

    def test_full_universe_archive_explains_missed_winner_rank_and_features(self):
        rows = []
        for date, close in [("2026-12-01", 100.0), ("2026-12-02", 120.0)]:
            rows.append({
                "date": date, "symbol": "ALPHA", "series": "EQ",
                "isin": "INE000A01011", "marketCapClass": "Small Cap",
                "pitEligible": True, "open": 100.0, "close": close,
            })
        shadow = {
            "status": "shadow_rankings_only", "asOf": "2026-12-01",
            "predictedReturns": False, "probabilities": False,
            "v2Top50": [], "v3Top50": [], "precisionFirstTop50": [],
            "_featureUniverseMeta": {
                "rankSource": "same_run_frozen_ranked_cross_section",
                "rankComparableToPublished": True,
            },
            "featureUniverse": [{
                "SYMBOL": "ALPHA", "SERIES": "EQ", "ISIN": "INE000A01011",
                "V3_RANK": 83, "PRECISION_RANK": 71,
                "RET1": 0.02, "RET5": 0.04, "RET20": 0.08,
                "REL_VOL20": 1.7, "REL_TURN20": 1.5, "BREAK20": 1.0,
                "CLOSE_LOCATION": 0.8, "VOL_NORM_MOM": 2.0,
                "VOLATILITY20": 0.02, "V3_FEATURE_COVERAGE": 1.0,
                "V3_MISSING_FEATURES": [], "PRECISION_FEATURE_COVERAGE": 1.0,
                "PRECISION_MISSING_FEATURES": [],
            }],
        }
        report = analyze_session("2026-12-01", "2026-12-02", rows, shadow, top_n=1)
        winner = report["actualTopGainers"][0]
        self.assertEqual(winner["diagnosisStatus"], "full_universe_ranked_but_outside_top50")
        self.assertEqual(winner["fullUniverseRanks"]["V3"], 83)
        self.assertEqual(winner["fullUniverseRanks"]["Precision-first"], 71)
        self.assertEqual(winner["featureSnapshot"]["RET20"], 0.08)

    def test_feature_diagnostic_summary_preserves_missing_values(self):
        summary = summarize_feature_diagnostics([
            {
                "diagnosisStatus": "full_universe_ranked_but_outside_top50",
                "featureSnapshot": {"RET1": 0.10, "REL_VOL20": 3.0},
                "fullUniverseRanks": {"V3": 80, "Precision-first": 90},
            },
            {
                "diagnosisStatus": "full_universe_rank_incomplete",
                "featureSnapshot": {"RET1": None, "REL_VOL20": 5.0},
                "fullUniverseRanks": {"V3": 70, "Precision-first": None},
            },
        ])
        self.assertEqual(summary["candidateCount"], 2)
        self.assertEqual(summary["featureDiagnosedCount"], 2)
        self.assertEqual(summary["medianFeatureValues"]["RET1"], 0.10)
        self.assertEqual(summary["medianFeatureValues"]["REL_VOL20"], 4.0)
        self.assertEqual(summary["medianFullUniverseRanks"]["V3"], 75.0)
        self.assertEqual(summary["diagnosisStatusCounts"]["full_universe_rank_incomplete"], 1)

    def test_v31_opportunity_report_uses_version_specific_model_labels(self):
        rows = [{
            "date": "2026-12-01", "symbol": "ALPHA", "series": "EQ",
            "isin": "INE000A01011", "marketCapClass": "Small Cap",
            "pitEligible": True, "open": 100.0, "close": 100.0,
        }, {
            "date": "2026-12-02", "symbol": "ALPHA", "series": "EQ",
            "isin": "INE000A01011", "marketCapClass": "Small Cap",
            "pitEligible": True, "open": 100.0, "close": 120.0,
        }]
        shadow = {
            "status": "shadow_rankings_only",
            "asOf": "2026-12-01",
            "rankingAlgorithmVersion": "athena-v3.1",
            "predictedReturns": False,
            "probabilities": False,
            "v2Top50": [],
            "v3Top50": [{
                "V3_RANK": 1, "SYMBOL": "ALPHA", "SERIES": "EQ",
                "ISIN": "INE000A01011", "MARKET_CAP_CLASS": "Small Cap",
            }],
            "precisionFirstTop50": [],
            "featureUniverse": [{
                "SYMBOL": "ALPHA", "SERIES": "EQ", "ISIN": "INE000A01011",
                "V3_RANK": 1, "PRECISION_RANK": None,
                "RET1": 0.1, "V3_FEATURE_COVERAGE": 1.0,
            }],
            "_featureUniverseMeta": {
                "rankSource": "same_run_frozen_ranked_cross_section",
                "rankComparableToPublished": True,
            },
        }
        report = analyze_session("2026-12-01", "2026-12-02", rows, shadow, top_n=1)
        self.assertEqual(report["schemaVersion"], 2)
        self.assertEqual(report["rankingAlgorithmVersion"], "athena-v3.1")
        self.assertIn("V3.1", report["modelsCompared"])
        self.assertNotIn("V3", report["modelsCompared"])
        winner = report["actualTopGainers"][0]
        self.assertEqual(winner["modelRanks"]["V3.1"], 1)
        self.assertNotIn("V3", winner["modelRanks"])
        self.assertEqual(winner["fullUniverseRanks"]["V3.1"], 1)

    def test_published_model_hit_is_not_counted_as_archive_inconsistency(self):
        rows = [{
            "date": "2026-12-01", "symbol": "ALPHA", "series": "EQ",
            "isin": "INE000A01011", "marketCapClass": "Small Cap",
            "pitEligible": True, "open": 100.0, "close": 100.0,
        }, {
            "date": "2026-12-02", "symbol": "ALPHA", "series": "EQ",
            "isin": "INE000A01011", "marketCapClass": "Small Cap",
            "pitEligible": True, "open": 100.0, "close": 120.0,
        }]
        shadow = {
            "asOf": "2026-12-01",
            "v2Top50": [],
            "v3Top50": [{
                "V3_RANK": 1, "SYMBOL": "ALPHA", "SERIES": "EQ",
                "ISIN": "INE000A01011", "MARKET_CAP_CLASS": "Small Cap",
            }],
            "precisionFirstTop50": [],
            "_featureUniverseMeta": {
                "rankSource": "same_run_frozen_ranked_cross_section",
                "rankComparableToPublished": True,
            },
            "featureUniverse": [{
                "SYMBOL": "ALPHA", "SERIES": "EQ", "ISIN": "INE000A01011",
                "V3_RANK": 2, "PRECISION_RANK": 70,
            }],
        }
        report = analyze_session("2026-12-01", "2026-12-02", rows, shadow, top_n=1)
        winner = report["actualTopGainers"][0]
        self.assertFalse(winner["missedByAllPublishedLists"])
        self.assertEqual(winner["diagnosisStatus"], "ranked_by_at_least_one_model")
        self.assertEqual(winner["fullUniverseRankConsistency"]["V3"], "rank_mismatch")

    def test_incomplete_full_universe_ranks_are_not_mislabelled_as_outside_top50(self):
        rows = [{
            "date": "2026-12-01", "symbol": "ALPHA", "series": "EQ",
            "isin": "INE000A01011", "marketCapClass": "Small Cap",
            "pitEligible": True, "open": 100.0, "close": 100.0,
        }, {
            "date": "2026-12-02", "symbol": "ALPHA", "series": "EQ",
            "isin": "INE000A01011", "marketCapClass": "Small Cap",
            "pitEligible": True, "open": 100.0, "close": 120.0,
        }]
        shadow = {
            "asOf": "2026-12-01", "v2Top50": [], "v3Top50": [],
            "precisionFirstTop50": [],
            "_featureUniverseMeta": {
                "rankSource": "same_run_frozen_ranked_cross_section",
                "rankComparableToPublished": True,
            },
            "featureUniverse": [{
                "SYMBOL": "ALPHA", "SERIES": "EQ", "ISIN": "INE000A01011",
                "V3_RANK": 83, "PRECISION_RANK": None,
            }],
        }
        report = analyze_session("2026-12-01", "2026-12-02", rows, shadow, top_n=1)
        self.assertEqual(
            report["actualTopGainers"][0]["diagnosisStatus"],
            "full_universe_rank_incomplete",
        )

    def test_unverified_and_non_small_mid_rows_are_excluded(self):
        rows = [{
            "date": "2026-12-01", "symbol": "X", "series": "EQ", "isin": "INE000X01011",
            "marketCapClass": "Large Cap", "pitEligible": True, "open": 100.0, "close": 100.0,
        }, {
            "date": "2026-12-02", "symbol": "X", "series": "EQ", "isin": "INE000X01011",
            "marketCapClass": "Large Cap", "pitEligible": True, "open": 100.0, "close": 150.0,
        }]
        shadow = {"status": "shadow_rankings_only", "asOf": "2026-12-01",
                  "predictedReturns": False, "probabilities": False,
                  "v2Top50": [], "v3Top50": [], "precisionFirstTop50": []}
        report = analyze_session("2026-12-01", "2026-12-02", rows, shadow)
        self.assertEqual(report["status"], "no_matched_pit_outcomes")
        self.assertEqual(report["universe"]["eligibleForecastSessionRows"], 0)


if __name__ == "__main__":
    unittest.main()
