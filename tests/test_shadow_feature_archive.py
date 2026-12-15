import sys
import unittest

import pandas as pd

ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from run_parallel_shadow import build_feature_universe, shadow_archive_path, shadow_feature_archive_path
from backfill_shadow_feature_archives import (
    add_lagged_median_turnover, build_session_feature_rows,
    ensure_turnover_cr, write_sidecar,
)


class FeatureUniverseArchiveTests(unittest.TestCase):
    def test_archives_every_row_and_both_rankers(self):
        ranked = pd.DataFrame([
            {
                "SYMBOL": "AAA", "SERIES": "EQ", "ISIN": "INE000A01011",
                "MARKET_CAP_CLASS": "Small Cap", "ASSET_CLASS": "Equity",
                "RET1": 0.02, "RET5": 0.04, "RET20": 0.08,
                "REL_VOL20": 2.0, "REL_TURN20": 1.8, "BREAK20": 1.0,
                "OPEN_PRICE": 10.0, "HIGH_PRICE": 11.0, "LOW_PRICE": 9.5,
                "CLOSE_PRICE": 10.8, "VOLATILITY20": 0.02, "MEDIAN_TURNOVER_CR": 2.5,
                "ACCELERATION": 0.012, "CLOSE_LOCATION": 0.8667,
                "VOL_NORM_MOM": 2.0, "RADAR_SCORE": 80.0,
                "V3_SCORE": 90.0, "V3_RANK": 1,
                "V3_FEATURE_COVERAGE": 1.0, "V3_COVERAGE_GATE_PASSED": True, "V3_MISSING_FEATURES": [],
            },
            {
                "SYMBOL": "BBB", "SERIES": "EQ", "ISIN": "INE000B01011",
                "MARKET_CAP_CLASS": "Mid Cap", "ASSET_CLASS": "Equity",
                "RET1": -0.01, "RET5": 0.01, "RET20": 0.03,
                "REL_VOL20": 0.8, "REL_TURN20": 0.9, "BREAK20": 0.0,
                "OPEN_PRICE": 20.0, "HIGH_PRICE": 20.5, "LOW_PRICE": 19.0,
                "CLOSE_PRICE": 19.5, "VOLATILITY20": 0.03, "MEDIAN_TURNOVER_CR": 1.2,
                "ACCELERATION": -0.012, "CLOSE_LOCATION": 0.3333,
                "VOL_NORM_MOM": 0.3333, "RADAR_SCORE": 40.0,
                "V3_SCORE": 20.0, "V3_RANK": 2,
                "V3_FEATURE_COVERAGE": 1.0, "V3_MISSING_FEATURES": [],
            },
        ]).set_index(pd.Index([10, 20]))
        precision = pd.DataFrame([
            {"PRECISION_SCORE": 85.0, "PRECISION_RANK": 1,
             "PRECISION_EVIDENCE_FAMILIES": 3, "PRECISION_FEATURE_COVERAGE": 1.0,
             "PRECISION_COVERAGE_GATE_PASSED": True, "PRECISION_MISSING_FEATURES": []},
            {"PRECISION_SCORE": 25.0, "PRECISION_RANK": 2,
             "PRECISION_EVIDENCE_FAMILIES": 2, "PRECISION_FEATURE_COVERAGE": 1.0,
             "PRECISION_COVERAGE_GATE_PASSED": True, "PRECISION_MISSING_FEATURES": []},
        ], index=[10, 20])

        liquidity = pd.DataFrame([
            {"LAF_SCORE": 95.0, "LAF_RANK": 1, "LAF_FEATURE_COVERAGE": 1.0,
             "LAF_COVERAGE_GATE_PASSED": True, "LAF_LIQUIDITY_GATE_PASSED": True,
             "LAF_EVIDENCE_FAMILIES": 5, "LAF_MISSING_FEATURES": []},
            {"LAF_SCORE": 80.0, "LAF_RANK": 2, "LAF_FEATURE_COVERAGE": 1.0,
             "LAF_COVERAGE_GATE_PASSED": True, "LAF_LIQUIDITY_GATE_PASSED": True,
             "LAF_EVIDENCE_FAMILIES": 5, "LAF_MISSING_FEATURES": []},
        ], index=[10, 20])
        rows = build_feature_universe(ranked, precision, liquidity)
        self.assertEqual(len(rows), 2)
        self.assertEqual([row["SYMBOL"] for row in rows], ["AAA", "BBB"])
        self.assertEqual(rows[0]["V3_RANK"], 1)
        self.assertEqual(rows[1]["PRECISION_RANK"], 2)
        self.assertEqual(rows[1]["RET1"], -0.01)

    def test_historical_backfill_uses_only_pit_small_mid_eq_rows(self):
        rows = []
        for symbol, isin, cap, eligible, ret1 in [
            ("AAA", "INE000A01011", "Small Cap", True, 0.02),
            ("BBB", "INE000B01011", "Mid Cap", True, 0.01),
            ("LARGE", "INE000C01011", "Large Cap", True, 0.03),
            ("UNVERIFIED", "INE000D01011", "Small Cap", False, 0.04),
        ]:
            rows.append({
                "DATE": pd.Timestamp("2026-12-01"), "SYMBOL": symbol,
                "SERIES": "EQ", "ISIN": isin, "MARKET_CAP_CLASS": cap,
                "PIT_ELIGIBLE": eligible, "ASSET_CLASS": "Equity",
                "RET1": ret1, "RET5": 0.05, "RET20": 0.10,
                "REL_VOL20": 2.0, "REL_TURN20": 1.8, "BREAK20": 1.0,
                "OPEN_PRICE": 10.0, "HIGH_PRICE": 11.0, "LOW_PRICE": 9.5,
                "CLOSE_PRICE": 10.8, "VOLATILITY20": 0.02,
                "MEDIAN_TURNOVER_CR": 1.5,
            })
        result = build_session_feature_rows(pd.DataFrame(rows), "2026-12-01")
        self.assertEqual({row["SYMBOL"] for row in result}, {"AAA", "BBB"})
        self.assertEqual(len(result), 2)
        self.assertTrue(all(row["V3_RANK"] is not None for row in result))

    def test_lagged_median_turnover_uses_shared_calendar_and_excludes_current_session(self):
        dates = list(pd.date_range("2026-01-01", periods=21, freq="B"))
        rows = []
        for index, date in enumerate(dates):
            if index == 3:
                continue  # Missing security row remains a missing exchange session.
            turnover = 1000.0 if index == 20 else float(index + 1)
            rows.append({"DATE": date, "SYMBOL": "AAA", "TURNOVER_CR": turnover})
        result = add_lagged_median_turnover(pd.DataFrame(rows), window_sessions=20, min_periods=15)
        current = result.loc[result["DATE"].eq(dates[20])].iloc[0]
        expected_previous = pd.Series([1, 2, 3, *range(5, 21)], dtype="float64").median()
        self.assertEqual(current["MEDIAN_TURNOVER_CR"], expected_previous)
        self.assertLess(current["MEDIAN_TURNOVER_CR"], 1000.0)

    def test_turnover_lakh_values_are_converted_to_crore_once(self):
        normalized = ensure_turnover_cr(pd.DataFrame({"TURNOVER_LACS": [1250.0, None]}))
        self.assertEqual(normalized.loc[0, "TURNOVER_CR"], 12.5)
        self.assertTrue(pd.isna(normalized.loc[1, "TURNOVER_CR"]))
        already_crore = ensure_turnover_cr(pd.DataFrame({"TURNOVER_CR": [12.5]}))
        self.assertEqual(already_crore.loc[0, "TURNOVER_CR"], 12.5)

    def test_sidecar_writer_is_immutable_and_date_scoped(self):
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = write_sidecar("2026-12-01", [{"SYMBOL": "AAA"}], root=root)
            path = root / "data" / "shadow" / "features" / "daily" / "2026-12-01-v3.2.json"
            original = path.read_bytes()
            second = write_sidecar("2026-12-01", [{"SYMBOL": "BBB"}], root=root)
            self.assertEqual(first, "created")
            self.assertEqual(second, "preserved")
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(json.loads(original)["rows"], [{"SYMBOL": "AAA"}])

    def test_v31_shadow_and_feature_archives_have_separate_immutable_names(self):
        from pathlib import Path
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy_shadow = root / "data" / "shadow" / "daily" / "2026-12-14.json"
            legacy_features = root / "data" / "shadow" / "features" / "daily" / "2026-12-14.json"
            legacy_shadow.parent.mkdir(parents=True)
            legacy_features.parent.mkdir(parents=True)
            legacy_shadow.write_text("legacy-v3.0", encoding="utf-8")
            legacy_features.write_text("legacy-v3.0-features", encoding="utf-8")
            self.assertEqual(
                shadow_archive_path("2026-12-14", root),
                root / "data" / "shadow" / "daily" / "2026-12-14-v3.2.json",
            )
            self.assertEqual(
                shadow_feature_archive_path("2026-12-14", root),
                root / "data" / "shadow" / "features" / "daily" / "2026-12-14-v3.2.json",
            )
            self.assertEqual(legacy_shadow.read_text(), "legacy-v3.0")
            self.assertEqual(legacy_features.read_text(), "legacy-v3.0-features")

    def test_refuses_incomplete_feature_archive(self):
        ranked = pd.DataFrame([{"SYMBOL": "AAA"}])
        precision = pd.DataFrame()
        with self.assertRaises(RuntimeError):
            build_feature_universe(ranked, precision)


if __name__ == "__main__":
    unittest.main()
