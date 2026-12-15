from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from prediction_engine_v3 import add_prediction_features, rank_v3, rank_precision_first, evaluate_rankings
from run_parallel_shadow import parse_binary_feature, json_safe_rows


def sample():
    return pd.DataFrame([
        {"DATE":"2026-01-02","SYMBOL":"A","SERIES":"EQ","ISIN":"INE000000001","MARKET_CAP_CLASS":"Small Cap","ASSET_CLASS":"Equity","RADAR_SCORE":50,"RET1":.08,"RET5":.12,"RET20":.15,"REL_VOL20":4.0,"REL_TURN20":3.5,"BREAK20":1,"HIGH_PRICE":110,"LOW_PRICE":95,"CLOSE_PRICE":109,"VOLATILITY20":.04,"FWD1":.02,"PIT_ELIGIBLE":True},
        {"DATE":"2026-01-02","SYMBOL":"B","SERIES":"EQ","ISIN":"INE000000002","MARKET_CAP_CLASS":"Mid Cap","ASSET_CLASS":"Equity","RADAR_SCORE":75,"RET1":.01,"RET5":.02,"RET20":.03,"REL_VOL20":1.1,"REL_TURN20":1.0,"BREAK20":0,"HIGH_PRICE":105,"LOW_PRICE":95,"CLOSE_PRICE":99,"VOLATILITY20":.02,"FWD1":.08,"PIT_ELIGIBLE":True},
        {"DATE":"2026-01-02","SYMBOL":"C","SERIES":"EQ","ISIN":"INE000000003","MARKET_CAP_CLASS":"Small Cap","ASSET_CLASS":"Equity","RADAR_SCORE":25,"RET1":.03,"RET5":.04,"RET20":.05,"REL_VOL20":2.0,"REL_TURN20":2.1,"BREAK20":0,"HIGH_PRICE":108,"LOW_PRICE":95,"CLOSE_PRICE":106,"VOLATILITY20":.03,"FWD1":-.01,"PIT_ELIGIBLE":True},
    ])


class PredictionEngineV3Tests(unittest.TestCase):
    def test_shadow_serializer_preserves_lists_and_converts_nan_to_null(self):
        payload = json_safe_rows(pd.DataFrame({
            "missing": [np.nan, 1.5],
            "reasons": [["CLOSE_LOCATION", "VOL_NORM_MOM"], []],
        }))
        self.assertIsNone(payload[0]["missing"])
        self.assertEqual(payload[0]["reasons"], ["CLOSE_LOCATION", "VOL_NORM_MOM"])
        self.assertEqual(payload[1]["missing"], 1.5)
        self.assertEqual(payload[1]["reasons"], [])

    def test_breakout_parser_preserves_unknown_values_as_missing(self):
        self.assertEqual(parse_binary_feature(True), 1.0)
        self.assertEqual(parse_binary_feature(False), 0.0)
        self.assertEqual(parse_binary_feature("yes"), 1.0)
        self.assertEqual(parse_binary_feature("0"), 0.0)
        self.assertTrue(np.isnan(parse_binary_feature(None)))
        self.assertTrue(np.isnan(parse_binary_feature("unknown")))
        self.assertTrue(np.isnan(parse_binary_feature(2)))
    def test_features_are_point_in_time_and_no_forward_label_used(self):
        frame = add_prediction_features(sample())
        self.assertAlmostEqual(frame.loc[frame.SYMBOL.eq("A"), "ACCELERATION"].iloc[0], .056)
        self.assertAlmostEqual(frame.loc[frame.SYMBOL.eq("A"), "CLOSE_LOCATION"].iloc[0], 14/15)
        self.assertAlmostEqual(frame.loc[frame.SYMBOL.eq("A"), "VOL_NORM_MOM"].iloc[0], 3.0)
        ranked1 = rank_v3(frame.drop(columns=["FWD1"]))
        ranked2 = rank_v3(frame.assign(FWD1=[-1, 100, 50]))
        self.assertEqual(ranked1["SYMBOL"].tolist(), ranked2["SYMBOL"].tolist())
        self.assertTrue((ranked1["V3_FEATURE_COVERAGE"] <= 1.0).all())
        self.assertTrue((ranked1["V3_FEATURE_COVERAGE"] > 0.0).all())
        self.assertTrue(ranked1["V3_MISSING_FEATURES"].map(lambda x: isinstance(x, list)).all())

    def test_precision_first_requires_two_independent_evidence_families(self):
        frame = sample().drop(columns=["FWD1"])
        # A retains momentum only; B and C retain at least two families.
        frame.loc[frame.SYMBOL.eq("A"), ["REL_VOL20", "REL_TURN20", "BREAK20", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE"]] = np.nan
        ranked = rank_precision_first(add_prediction_features(frame), min_families=2)
        a = ranked.loc[ranked.SYMBOL.eq("A")].iloc[0]
        self.assertEqual(int(a["PRECISION_EVIDENCE_FAMILIES"]), 1)
        self.assertTrue(pd.isna(a["PRECISION_SCORE"]))
        self.assertGreaterEqual(float(a["PRECISION_FEATURE_COVERAGE"]), 0.0)
        self.assertTrue(isinstance(a["PRECISION_MISSING_FEATURES"], list))
        self.assertIn("CLOSE_LOCATION", a["PRECISION_MISSING_FEATURES"])
        self.assertTrue(ranked.loc[ranked.SYMBOL.isin(["B", "C"]), "PRECISION_SCORE"].notna().all())
        self.assertEqual(ranked.loc[ranked.PRECISION_SCORE.notna(), "PRECISION_RANK"].min(), 1)

    def test_low_feature_coverage_cannot_receive_a_rank_even_with_three_families(self):
        frame = sample().drop(columns=["FWD1"])
        # A has an attractive but sparse momentum/participation/structure
        # combination. It covers only 2/8 V3 inputs and 3/8 entry inputs.
        frame.loc[frame.SYMBOL.eq("A"), [
            "RET5", "RET20", "REL_TURN20", "HIGH_PRICE", "LOW_PRICE",
            "CLOSE_PRICE", "VOLATILITY20",
        ]] = np.nan
        featured = add_prediction_features(frame)

        v3 = rank_v3(featured)
        a_v3 = v3.loc[v3.SYMBOL.eq("A")].iloc[0]
        self.assertAlmostEqual(a_v3["V3_FEATURE_COVERAGE"], 2 / 8)
        self.assertFalse(bool(a_v3["V3_COVERAGE_GATE_PASSED"]))
        self.assertTrue(pd.isna(a_v3["V3_SCORE"]))
        self.assertTrue(pd.isna(a_v3["V3_RANK"]))
        self.assertTrue(v3.loc[v3.SYMBOL.isin(["B", "C"]), "V3_SCORE"].notna().all())

        precision = rank_precision_first(featured, min_families=2)
        a_precision = precision.loc[precision.SYMBOL.eq("A")].iloc[0]
        self.assertEqual(int(a_precision["PRECISION_EVIDENCE_FAMILIES"]), 3)
        self.assertAlmostEqual(a_precision["PRECISION_FEATURE_COVERAGE"], 3 / 8)
        self.assertFalse(bool(a_precision["PRECISION_COVERAGE_GATE_PASSED"]))
        self.assertTrue(pd.isna(a_precision["PRECISION_SCORE"]))
        self.assertTrue(pd.isna(a_precision["PRECISION_RANK"]))
        self.assertTrue(
            precision.loc[precision.SYMBOL.isin(["B", "C"]), "PRECISION_SCORE"].notna().all()
        )

    def test_precision_first_rejects_invalid_family_threshold(self):
        with self.assertRaisesRegex(ValueError, "min_families"):
            rank_precision_first(sample(), min_families=4)

    def test_duplicate_keys_rejected(self):
        frame = sample()
        frame = pd.concat([frame, frame.iloc[[0]]], ignore_index=True)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            add_prediction_features(frame)

    def test_rank_v3_requires_one_cross_section(self):
        frame = sample()
        other = frame.copy()
        other["DATE"] = "2026-01-05"
        with self.assertRaisesRegex(ValueError, "exactly one"):
            rank_v3(pd.concat([frame, other], ignore_index=True))

    def test_evaluation_fails_closed_without_pit_universe(self):
        frame = sample().drop(columns=["PIT_ELIGIBLE"])
        with self.assertRaisesRegex(ValueError, "PIT_ELIGIBLE"):
            evaluate_rankings(frame)

    def test_precision_first_challenger_is_in_walk_forward_metrics(self):
        result = evaluate_rankings(sample(), min_universe=2)
        self.assertEqual(result["status"], "evaluated")
        self.assertIn("precision_first_consensus", result["methods"])
        self.assertIsNotNone(result["methods"]["precision_first_consensus"]["10"]["precision_at_k"])
        self.assertIsNotNone(result["methods"]["precision_first_consensus"]["20"]["precision_at_k"])

    def test_empty_pit_universe_is_blocked_not_guessed(self):
        frame = sample().assign(PIT_ELIGIBLE=False)
        result = evaluate_rankings(frame)
        self.assertEqual(result["status"], "blocked_no_point_in_time_universe")
        self.assertEqual(result["dates_evaluated"], 0)


if __name__ == "__main__":
    unittest.main()
