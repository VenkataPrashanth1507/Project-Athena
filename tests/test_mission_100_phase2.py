from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from mission_100_phase2 import (
    KS, METHODS, _daily_metrics, attach_point_in_time_amfi,
    evaluate, score_cross_section,
)


def panel():
    rows = []
    for i in range(40):
        rows.append({
            "DATE": "2026-08-03",
            "SYMBOL": f"S{i:03d}",
            "SERIES": "EQ",
            "MARKET_CAP_CLASS": "Small Cap" if i < 30 else "Mid Cap",
            "ASSET_CLASS": "Equity",
            "RET1": i / 1000,
            "RET5": i / 500,
            "RET20": i / 250,
            "REL_VOL20": 1 + i / 10,
            "REL_TURN20": 1 + i / 12,
            "BREAK20": float(i % 3 == 0),
            "HIGH_PRICE": 110 + i,
            "LOW_PRICE": 90 + i,
            "CLOSE_PRICE": 108 + i,
            "VOLATILITY20": 0.03,
            "RADAR_SCORE": float(i),
            "TTL_TRD_QNTY": 1000 + i,
            "FWD1": (39 - i) / 1000,
        })
    return pd.DataFrame(rows)


class Mission100Phase2Tests(unittest.TestCase):
    def test_fixed_shortlist_metrics_and_missed_gainers(self):
        frame = panel()
        featured, scores = score_cross_section(frame)
        result = _daily_metrics(featured, scores, 5)
        metrics, selected, misses, false_positives, unlabelled, truth = result
        self.assertEqual(set(metrics), set(METHODS))
        self.assertEqual(metrics["mission_100_precision_first"]["k"], 5)
        self.assertIn("top1pct_capture", metrics["mission_100_precision_first"])
        self.assertIn("gt5_lift", metrics["mission_100_precision_first"])
        self.assertTrue(all(row["miss_reason"] in {"insufficient_independent_evidence", "rank_below_fixed_shortlist"} for row in misses))
        self.assertTrue(all(row["precision_first_rank"] >= 1 for row in misses))
        self.assertTrue(all(row["precision_first_rank"] <= 40 for row in false_positives))
        self.assertLessEqual(len(selected["mission_100_precision_first"]), 5)
        self.assertEqual(truth["universe_n"], 40)

    def test_unlabelled_candidates_remain_in_the_fixed_k_denominator(self):
        frame = panel()
        frame.loc[frame.SYMBOL.eq("S039"), "FWD1"] = np.nan
        featured, scores = score_cross_section(frame)
        metrics, selected, misses, false_positives, unlabelled, truth = _daily_metrics(featured, scores, 5)
        row = metrics["mission_100_precision_first"]
        self.assertEqual(row["universe_n"], 40)
        self.assertEqual(row["labelled_universe_n"], 39)
        self.assertEqual(row["k"], 5)
        self.assertLess(row["selected_label_coverage"], 1.0)
        self.assertGreaterEqual(row["unlabelled_selected"], 1)
        self.assertTrue(any(item["symbol"] == "S039" for item in unlabelled))

    def test_evaluation_reports_session_average_and_pooled_metrics(self):
        result = evaluate(panel())
        self.assertEqual(result["status"], "evaluated")
        self.assertEqual(result["sessions_evaluated"], 1)
        method = result["methods"]["mission_100_precision_first"]["5"]
        self.assertIn("session_average", method)
        self.assertIn("pooled", method)
        self.assertEqual(method["pooled"]["total_selected_slots"], 5)
        self.assertEqual(len(result["daily_metrics"]), len(METHODS) * len(KS))

    def test_point_in_time_amfi_mapping_excludes_unclassified_and_sme(self):
        frame = panel().iloc[:3].copy()
        frame.loc[frame.index[2], "SERIES"] = "SM"
        snapshot = {
            "id": "2026H1",
            "valid_from": pd.Timestamp("2026-07-06"),
            "valid_to": pd.Timestamp("2026-12-31"),
            "mapping": {
                "S000": {"category": "Small Cap", "isin": "INE000000001"},
                "S001": {"category": "Large Cap", "isin": "INE000000002"},
            },
            "ambiguous_symbols": 0,
            "rows": 2,
        }
        eligible = attach_point_in_time_amfi(frame, [snapshot])
        self.assertEqual(eligible["SYMBOL"].tolist(), ["S000"])
        self.assertEqual(eligible["MARKET_CAP_CLASS"].tolist(), ["Small Cap"])


if __name__ == "__main__":
    unittest.main()
