import sys
import unittest

import pandas as pd

ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from run_parallel_shadow import build_feature_universe


class FeatureUniverseArchiveTests(unittest.TestCase):
    def test_archives_every_row_and_both_rankers(self):
        ranked = pd.DataFrame([
            {
                "SYMBOL": "AAA", "SERIES": "EQ", "ISIN": "INE000A01011",
                "MARKET_CAP_CLASS": "Small Cap", "ASSET_CLASS": "Equity",
                "RET1": 0.02, "RET5": 0.04, "RET20": 0.08,
                "REL_VOL20": 2.0, "REL_TURN20": 1.8, "BREAK20": 1.0,
                "OPEN_PRICE": 10.0, "HIGH_PRICE": 11.0, "LOW_PRICE": 9.5,
                "CLOSE_PRICE": 10.8, "VOLATILITY20": 0.02,
                "ACCELERATION": 0.012, "CLOSE_LOCATION": 0.8667,
                "VOL_NORM_MOM": 2.0, "RADAR_SCORE": 80.0,
                "V3_SCORE": 90.0, "V3_RANK": 1,
                "V3_FEATURE_COVERAGE": 1.0, "V3_MISSING_FEATURES": [],
            },
            {
                "SYMBOL": "BBB", "SERIES": "EQ", "ISIN": "INE000B01011",
                "MARKET_CAP_CLASS": "Mid Cap", "ASSET_CLASS": "Equity",
                "RET1": -0.01, "RET5": 0.01, "RET20": 0.03,
                "REL_VOL20": 0.8, "REL_TURN20": 0.9, "BREAK20": 0.0,
                "OPEN_PRICE": 20.0, "HIGH_PRICE": 20.5, "LOW_PRICE": 19.0,
                "CLOSE_PRICE": 19.5, "VOLATILITY20": 0.03,
                "ACCELERATION": -0.012, "CLOSE_LOCATION": 0.3333,
                "VOL_NORM_MOM": 0.3333, "RADAR_SCORE": 40.0,
                "V3_SCORE": 20.0, "V3_RANK": 2,
                "V3_FEATURE_COVERAGE": 1.0, "V3_MISSING_FEATURES": [],
            },
        ]).set_index(pd.Index([10, 20]))
        precision = pd.DataFrame([
            {"PRECISION_SCORE": 85.0, "PRECISION_RANK": 1,
             "PRECISION_EVIDENCE_FAMILIES": 3, "PRECISION_FEATURE_COVERAGE": 1.0,
             "PRECISION_MISSING_FEATURES": []},
            {"PRECISION_SCORE": 25.0, "PRECISION_RANK": 2,
             "PRECISION_EVIDENCE_FAMILIES": 2, "PRECISION_FEATURE_COVERAGE": 1.0,
             "PRECISION_MISSING_FEATURES": []},
        ], index=[10, 20])

        rows = build_feature_universe(ranked, precision)
        self.assertEqual(len(rows), 2)
        self.assertEqual([row["SYMBOL"] for row in rows], ["AAA", "BBB"])
        self.assertEqual(rows[0]["V3_RANK"], 1)
        self.assertEqual(rows[1]["PRECISION_RANK"], 2)
        self.assertEqual(rows[1]["RET1"], -0.01)

    def test_refuses_incomplete_feature_archive(self):
        ranked = pd.DataFrame([{"SYMBOL": "AAA"}])
        precision = pd.DataFrame()
        with self.assertRaises(RuntimeError):
            build_feature_universe(ranked, precision)


if __name__ == "__main__":
    unittest.main()
