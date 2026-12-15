from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from prediction_engine import (
    add_extreme_gainer_targets, baseline_scores, eligible_point_in_time,
    evaluate_rankings, probability_release_allowed, release_gate,
)


def sample():
    rows = []
    for d, offset in [(pd.Timestamp("2025-01-02"), 0), (pd.Timestamp("2025-01-03"), 1)]:
        for i in range(30):
            rows.append({
                "DATE": d, "SYMBOL": f"S{i:02d}", "SERIES": "EQ",
                "MARKET_CAP_CLASS": "Small Cap" if i < 25 else "Large Cap",
                "ASSET_CLASS": "Equity", "FWD1": (30-i+offset)/100,
                "RET1": i/100, "RET5": (30-i)/100,
                "RET20": i/200, "REL_VOL20": i+1,
                "REL_TURN20": i+1, "BREAK20": int(i > 20),
            })
    return pd.DataFrame(rows)


class PredictionEngineTests(unittest.TestCase):
    def test_universe_fails_closed_for_large_cap_and_non_eq(self):
        df = sample()
        df.loc[df.index[0], "SERIES"] = "BZ"
        eligible = eligible_point_in_time(df)
        self.assertFalse((eligible["MARKET_CAP_CLASS"] == "Large Cap").any())
        self.assertFalse((eligible["SERIES"] != "EQ").any())

    def test_targets_are_cross_sectional_and_small_mid_only(self):
        labelled = add_extreme_gainer_targets(sample())
        self.assertEqual(len(labelled), 50)
        self.assertEqual(int(labelled["TOP10"].sum()), 20)
        self.assertEqual(int(labelled["TOP20"].sum()), 40)
        self.assertFalse((labelled["MARKET_CAP_CLASS"] == "Large Cap").any())

    def test_rank_metrics_are_bounded_and_repeatable(self):
        df = add_extreme_gainer_targets(sample())
        scores = baseline_scores(df)
        result = evaluate_rankings(df, scores)
        self.assertEqual(result["sessions"], 2)
        for metrics in result["summary"].values():
            for value in metrics.values():
                self.assertGreaterEqual(value, 0.0)
                self.assertLessEqual(value, 1.0)

    def test_release_gate_stays_closed_until_all_conditions_pass(self):
        blocked = release_gate(
            point_in_time_snapshots_audited=False, corporate_actions_adjusted=False,
            out_of_sample_sessions=10, beats_best_baseline=False, locked_holdout_passed=False,
        )
        self.assertFalse(blocked.ready)
        self.assertGreaterEqual(len(blocked.reasons), 4)
        passed = release_gate(
            point_in_time_snapshots_audited=True, corporate_actions_adjusted=True,
            out_of_sample_sessions=90, beats_best_baseline=True, locked_holdout_passed=True,
            data_rights_verified=True,
        )
        self.assertTrue(passed.ready)

    def test_release_gate_rejects_missing_written_data_rights(self):
        result = release_gate(
            point_in_time_snapshots_audited=True, corporate_actions_adjusted=True,
            out_of_sample_sessions=90, beats_best_baseline=True, locked_holdout_passed=True,
        )
        self.assertFalse(result.ready)
        self.assertTrue(any("data-use authorisation" in reason for reason in result.reasons))

    def test_probabilities_require_calibration_holdout_and_data_rights(self):
        self.assertFalse(probability_release_allowed(False, True, True))
        self.assertFalse(probability_release_allowed(True, False, True))
        self.assertFalse(probability_release_allowed(True, True))
        self.assertTrue(probability_release_allowed(True, True, True))


if __name__ == "__main__":
    unittest.main()
