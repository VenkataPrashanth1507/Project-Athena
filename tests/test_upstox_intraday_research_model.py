from __future__ import annotations

import sys
import unittest

import numpy as np
import pandas as pd

ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_upstox_private_training_panel import add_intraday_features, add_forward_target
from upstox_intraday_research_model import FEATURES, ResearchPolicy, validate_panel, walk_forward_validate, fit_latest_ranker


class UpstoxIntradayResearchTests(unittest.TestCase):
    def panel(self, sessions=55, symbols=8):
        rows = []
        dates = pd.bdate_range("2026-01-01", periods=sessions)
        for sid in range(symbols):
            isin = "INE" + f"{sid:09d}"
            base = 100.0 + sid * 4
            for ix, day in enumerate(dates):
                op = base * (1 + 0.0002 * ix)
                intraday = 0.004 * np.sin(ix / 4 + sid) + 0.001 * (sid % 3)
                close = op * (1 + intraday)
                high = max(op, close) * 1.01
                low = min(op, close) * 0.99
                volume = 100000 + sid * 3000 + ix * 20
                rows.append({
                    "DATE": day, "SYMBOL": f"S{sid:02d}", "SERIES": "EQ", "ISIN": isin,
                    "PIT_ELIGIBLE": True, "PIT_MAPPING_STATUS": "verified_small_mid_eq",
                    "MARKET_CAP_CLASS": "Small Cap" if sid % 2 else "Mid Cap",
                    "ASSET_CLASS": "Equity", "DATA_PROVIDER": "UPSTOX_HISTORICAL_CANDLE_V3",
                    "DATA_RIGHTS_VERIFIED": True,
                    "DATA_RIGHTS_EVIDENCE": "https://upstox.com/developer/api-documentation/api-usage-policy/",
                    "DATA_RIGHTS_SCOPE": "Private individual research only",
                    "FWD1_OPEN_TO_CLOSE": float(0.002 * np.cos(ix / 3 + sid)) if ix < sessions - 1 else np.nan,
                    **{feature: float(np.sin(ix / 7 + sid / 5)) for feature in FEATURES},
                })
        return pd.DataFrame(rows)

    def test_intraday_features_are_invariant_to_share_unit_scaling(self):
        frame = pd.DataFrame({
            "DATE": pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-05"]),
            "ISIN": ["INE123A01010"] * 3,
            "OPEN": [100.0, 102.0, 101.0],
            "HIGH": [105.0, 104.0, 103.0],
            "LOW": [98.0, 100.0, 99.0],
            "CLOSE": [104.0, 101.0, 102.0],
            "VOLUME": [1000.0, 1100.0, 1050.0],
        })
        original = add_intraday_features(frame)
        scaled = frame.copy()
        for column in ("OPEN", "HIGH", "LOW", "CLOSE"):
            scaled[column] = scaled[column] * 0.2
        scaled["VOLUME"] = scaled["VOLUME"] * 5
        transformed = add_intraday_features(scaled)
        for feature in FEATURES:
            np.testing.assert_allclose(
                original[feature].to_numpy(dtype=float),
                transformed[feature].to_numpy(dtype=float),
                rtol=1e-9, atol=1e-9, equal_nan=True,
            )

    def test_forward_intraday_label_rejects_long_session_gaps(self):
        frame = pd.DataFrame({
            "ISIN": ["INE123A01010"] * 3,
            "DATE": pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-20"]),
            "OPEN": [100.0, 101.0, 102.0],
            "CLOSE": [101.0, 102.0, 103.0],
        })
        result = add_forward_target(frame)
        self.assertEqual(result.loc[0, "FWD1_SESSION_GAP_DAYS"], 1)
        self.assertTrue(pd.isna(result.loc[1, "FWD1_OPEN_TO_CLOSE"]))

    def test_model_accepts_upstox_intraday_panel_without_adjustment_claims(self):
        data = validate_panel(self.panel())
        self.assertGreater(len(data), 0)
        self.assertEqual(data["DATA_PROVIDER"].nunique(), 1)
        self.assertEqual(data["DATA_PROVIDER"].iloc[0], "UPSTOX_HISTORICAL_CANDLE_V3")

    def test_model_rejects_non_upstox_provider_rows(self):
        frame = self.panel()
        frame.loc[0, "DATA_PROVIDER"] = "NSE_BHAVCOPY_ARCHIVE"
        frame.loc[0, "PIT_ELIGIBLE"] = False
        data = validate_panel(frame)
        self.assertNotIn("NSE_BHAVCOPY_ARCHIVE", set(data["DATA_PROVIDER"]))

    def test_walk_forward_and_latest_rank_are_rank_only(self):
        frame = self.panel(sessions=55, symbols=8)
        policy = ResearchPolicy(
            min_train_sessions=25, min_test_sessions=8, embargo_sessions=2,
            max_train_sessions=50, max_folds=2, max_fit_rows=1000,
        )
        walk = walk_forward_validate(frame, policy)
        latest = fit_latest_ranker(frame, policy)
        self.assertEqual(walk["status"], "evaluated")
        self.assertGreaterEqual(walk["test_sessions"], 8)
        self.assertEqual(latest["status"], "research_rank_only")
        self.assertEqual(len(latest["candidates"]), 5)
        self.assertIsNone(latest["probabilities"])
        self.assertIsNone(latest["predicted_returns"])
        self.assertTrue(all("rankScore" in item for item in latest["candidates"]))
        self.assertFalse(any("expectedReturn" in item for item in latest["candidates"]))


if __name__ == "__main__":
    unittest.main()
