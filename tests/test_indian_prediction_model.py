import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from indian_prediction_model import (
    FEATURES, ModelPolicy, _cross_sectional_percentile_ranks, _metric,
    _sparse_rule_metric, fit_latest_ensemble, high_activity_pullback_score,
    release_gate, validate_panel, walk_forward_validate,
)


def make_panel(nd=155, ns=15):
    rng = np.random.default_rng(17)
    rows = []
    for date in pd.bdate_range("2025-01-01", periods=nd):
        for security in range(ns):
            features = {column: float(rng.normal()) for column in FEATURES}
            features.update({
                "DATE": date,
                "SYMBOL": f"S{security:03d}",
                "SERIES": "EQ",
                "ISIN": f"INE{security:09d}",
                "PIT_ELIGIBLE": True,
                "MARKET_CAP_CLASS": "Small Cap" if security % 2 else "Mid Cap",
                "ASSET_CLASS": "Equity",
                "CORPORATE_ACTION_ADJUSTED": True,
                "FWD1_OPEN_TO_CLOSE": (
                    0.002 * features["RET1"]
                    + 0.001 * features["REL_VOL20"]
                    + rng.normal(0, 0.02)
                ),
            })
            rows.append(features)
    return pd.DataFrame(rows)


class ModelTests(unittest.TestCase):
    def test_fail_closed_universe(self):
        panel = make_panel(3, 3)
        panel.loc[panel.SYMBOL.eq("S000"), "SERIES"] = "BE"
        panel.loc[panel.SYMBOL.eq("S001"), "PIT_ELIGIBLE"] = False
        panel.loc[panel.SYMBOL.eq("S002"), "CORPORATE_ACTION_ADJUSTED"] = False
        self.assertTrue(validate_panel(panel).empty)

    def test_false_strings_are_not_truthy(self):
        panel = make_panel(2, 3)
        panel.loc[panel.SYMBOL.eq("S000"), "PIT_ELIGIBLE"] = "False"
        panel.loc[panel.SYMBOL.eq("S001"), "CORPORATE_ACTION_ADJUSTED"] = "false"
        validated = validate_panel(panel)
        self.assertEqual(set(validated.SYMBOL), {"S002"})

    def test_blank_or_missing_symbol_is_excluded_even_with_valid_isin(self):
        panel = make_panel(1, 4)
        panel.loc[panel.SYMBOL.eq("S000"), "SYMBOL"] = ""
        panel.loc[panel.SYMBOL.eq("S001"), "SYMBOL"] = None
        validated = validate_panel(panel)
        self.assertEqual(set(validated.SYMBOL), {"S002", "S003"})
        self.assertEqual(len(validated), 2)

    def test_unknown_boolean_string_fails_closed(self):
        panel = make_panel(1, 2)
        panel["PIT_ELIGIBLE"] = panel["PIT_ELIGIBLE"].astype("object")
        panel.loc[panel.SYMBOL.eq("S000"), "PIT_ELIGIBLE"] = "maybe"
        self.assertNotIn("S000", set(validate_panel(panel).SYMBOL))

    def test_duplicates_rejected(self):
        panel = make_panel(2, 2)
        panel = pd.concat([panel, panel.iloc[[0]]])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            validate_panel(panel)

    def test_shared_ticker_with_distinct_isin_is_allowed(self):
        panel = make_panel(2, 2)
        second_security = panel.iloc[[0]].copy()
        second_security["ISIN"] = "INE999999999"
        panel = pd.concat([panel, second_security], ignore_index=True)
        validated = validate_panel(panel)
        same_ticker_session = validated.loc[
            validated["DATE"].eq(panel.iloc[0]["DATE"])
            & validated["SYMBOL"].eq(panel.iloc[0]["SYMBOL"])
        ]
        self.assertEqual(len(same_ticker_session), 2)
        self.assertEqual(same_ticker_session["ISIN"].nunique(), 2)

    def test_cross_sectional_ranks_are_independent_across_forecast_dates(self):
        dates = pd.Series(pd.to_datetime([
            "2026-01-01", "2026-01-01", "2026-01-02", "2026-01-02",
        ]), index=[0, 1, 2, 3])
        scores = pd.DataFrame({
            "model_a": [1.0, 2.0, 100.0, 200.0],
            "model_b": [1000.0, 2000.0, 10.0, 20.0],
        }, index=dates.index)

        original = _cross_sectional_percentile_ranks(scores, dates)
        extended_scores = pd.concat([
            scores,
            pd.DataFrame({"model_a": [1e9], "model_b": [-1e9]}, index=[4]),
        ])
        extended_dates = pd.concat([
            dates,
            pd.Series([pd.Timestamp("2026-01-03")], index=[4]),
        ])
        extended = _cross_sectional_percentile_ranks(
            extended_scores, extended_dates
        )

        pd.testing.assert_frame_equal(
            original.loc[[0, 1]], extended.loc[[0, 1]]
        )
        self.assertEqual(original.loc[0, "model_a"], 0.5)
        self.assertEqual(original.loc[1, "model_a"], 1.0)

    def test_missing_scores_do_not_shrink_full_universe_recall_denominator(self):
        day = pd.DataFrame({
            "FWD1_OPEN_TO_CLOSE": [0.20] + [0.10 - i * 0.003 for i in range(1, 20)],
        }, index=range(20))
        signal = pd.Series([float("nan")] * 20, index=day.index)
        signal.loc[10] = 0.95

        result = _metric(day, signal, 5)

        self.assertEqual(result["n"], 20)
        self.assertEqual(result["selected_count"], 1)
        self.assertEqual(result["top_5pct_recall_at_k"], 0.0)
        self.assertEqual(result["top_5pct_precision_at_k"], 0.0)

    def test_top_k_metrics_have_unambiguous_names(self):
        day = pd.DataFrame({"FWD1_OPEN_TO_CLOSE": [0.10, 0.08, 0.01, -0.01]}, index=[0, 1, 2, 3])
        score = pd.Series([4.0, 3.0, 2.0, 1.0], index=day.index)
        result = _metric(day, score, 2)
        self.assertEqual(result["top_k_overlap_rate"], 1.0)
        self.assertAlmostEqual(result["mean_forward_return_pct_gross"], 9.0)
        self.assertGreaterEqual(result["ndcg_at_k"], 0.0)
        self.assertLessEqual(result["ndcg_at_k"], 1.0)
        self.assertAlmostEqual(result["top_5pct_precision_at_k"], 0.5)
        self.assertAlmostEqual(result["top_5pct_recall_at_k"], 1.0)
        self.assertAlmostEqual(result["top_1pct_recall_at_k"], 1.0)
        self.assertNotIn("precision_at_k", result)

    def test_high_activity_pullback_benchmark_captures_quickheal_like_setup(self):
        day = pd.DataFrame({
            "RET1": [-0.0461, -0.02, 0.03],
            "RET5": [0.1309, 0.02, 0.08],
            "RET20": [0.086, 0.05, 0.12],
            "REL_VOL20": [26.65, 3.0, 4.0],
            "REL_TURN20": [31.34, 3.2, 5.0],
        }, index=["QUICKHEAL", "weak_trend", "positive_day"])
        scores = high_activity_pullback_score(day)
        self.assertGreater(scores["QUICKHEAL"], 0.0)
        self.assertTrue(pd.isna(scores["weak_trend"]))
        self.assertTrue(pd.isna(scores["positive_day"]))

    def test_high_activity_pullback_ranks_each_forecast_date_independently(self):
        first_date = pd.Timestamp("2026-01-01")
        first = pd.DataFrame({
            "DATE": [first_date, first_date],
            "RET1": [-0.05, -0.02],
            "RET5": [0.08, 0.12],
            "RET20": [0.15, 0.20],
            "REL_VOL20": [2.5, 5.0],
            "REL_TURN20": [2.2, 4.8],
        }, index=["FIRST_A", "FIRST_B"])
        second_date = pd.Timestamp("2026-01-02")
        second = pd.DataFrame({
            "DATE": [second_date, second_date],
            "RET1": [-0.03, -0.04],
            "RET5": [0.09, 0.11],
            "RET20": [0.12, 0.18],
            "REL_VOL20": [100.0, 200.0],
            "REL_TURN20": [100.0, 200.0],
        }, index=["SECOND_A", "SECOND_B"])

        combined = high_activity_pullback_score(pd.concat([first, second]))
        isolated = high_activity_pullback_score(first)

        pd.testing.assert_series_equal(combined.loc[first.index], isolated)

    def test_sparse_pullback_recall_uses_the_full_eligible_universe(self):
        day = pd.DataFrame({
            "FWD1_OPEN_TO_CLOSE": [0.20] + [0.10 - i * 0.003 for i in range(1, 20)],
        }, index=range(20))
        signal = pd.Series([float("nan")] * 20, index=day.index)
        # This lone signal is a moderate winner, not the universe's actual top-5% winner.
        signal.loc[10] = 0.95

        result = _sparse_rule_metric(day, signal, 5)

        self.assertEqual(result["n"], 20)
        self.assertEqual(result["selected_count"], 1)
        self.assertEqual(result["top_5pct_recall_at_k"], 0.0)

    def test_sparse_pullback_with_no_qualifiers_returns_empty_selection(self):
        day = pd.DataFrame({
            "FWD1_OPEN_TO_CLOSE": [0.12, 0.09, 0.06, 0.03],
        }, index=range(4))
        signal = pd.Series([float("nan")] * 4, index=day.index)

        result = _sparse_rule_metric(day, signal, 5)

        self.assertEqual(result["n"], 4)
        self.assertEqual(result["selected_count"], 0)
        self.assertEqual(result["top_k_overlap_rate"], 0.0)
        self.assertEqual(result["top_5pct_recall_at_k"], 0.0)
        self.assertIsNone(result["mean_forward_return_pct_gross"])

    def test_walk_forward_is_chronological_and_benchmarked(self):
        result = walk_forward_validate(make_panel(), ModelPolicy(80, 20, 5, 5))
        self.assertEqual(result["status"], "evaluated")
        self.assertIn("ensemble", result["methods"])
        self.assertIn("high_activity_pullback", result["methods"])
        pullback = result["baseline_definitions"]["high_activity_pullback"]
        self.assertEqual(pullback["prior_session_return_max_inclusive"], 0.0)
        self.assertEqual(pullback["five_session_return_min_inclusive"], 0.05)
        self.assertEqual(pullback["relative_volume_min_inclusive"], 2.0)
        self.assertIn("research benchmark only", pullback["scope"])
        self.assertIn("beats_best_baseline_gross", result["methods"]["ensemble"])
        for split in result["splits"]:
            self.assertLess(split["train_end"], split["test_start"])

    def test_walk_forward_caps_folds_and_rolling_training_window(self):
        policy = ModelPolicy(80, 20, 5, 5, max_train_sessions=120, max_folds=6)
        result = walk_forward_validate(make_panel(800, 10), policy)
        self.assertEqual(result["status"], "evaluated")
        self.assertLessEqual(len(result["splits"]), 6)
        self.assertTrue(all(split["train_sessions"] <= 120 for split in result["splits"]))
        self.assertTrue(all(1 <= split["test_sessions"] <= 20 for split in result["splits"]))

    def test_prediction_has_no_unvalidated_probabilities(self):
        result = fit_latest_ensemble(make_panel(), ModelPolicy(80, 20, 5, 5))
        self.assertEqual(result["status"], "research_rank_only")
        self.assertIsNone(result["probabilities"])
        self.assertIsNone(result["predicted_returns"])

    def test_gate_requires_holdout_and_data_quality(self):
        result = release_gate(
            point_in_time_universe_audited=True,
            corporate_actions_adjusted=True,
            out_of_sample_sessions=100,
            beats_best_baseline=True,
            beats_best_baseline_top5pct_recall=True,
            locked_holdout_passed=True,
        )
        self.assertTrue(result["ready"])
        self.assertFalse(result["probabilities_allowed"])


if __name__ == "__main__":
    unittest.main()
