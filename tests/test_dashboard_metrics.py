from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from dashboard_metrics import add_market_session_features, liquidity_band


def make_rows(missing_indexes=(), n=12):
    dates = pd.bdate_range("2025-01-01", periods=n)
    rows = []
    for i, d in enumerate(dates):
        if i in missing_indexes:
            continue
        close = 100.0 + i
        rows.append({
            "DATE": d, "SYMBOL": "TEST", "SERIES": "EQ",
            "PREV_CLOSE": close - 1 if i else 99.0,
            "OPEN_PRICE": close, "HIGH_PRICE": close + 0.5,
            "LOW_PRICE": close - 0.5, "CLOSE_PRICE": close,
            "TTL_TRD_QNTY": float(i + 1), "TURNOVER_CR": float(i + 1) / 10,
            "DELIV_PER": 40.0 + i,
        })
    return pd.DataFrame(rows)


class SessionAlignmentTests(unittest.TestCase):
    def with_market_calendar(self, df, n):
        # A second security trades every day and supplies the full market-session calendar.
        dates = pd.bdate_range("2025-01-01", periods=n)
        anchor = pd.DataFrame([{
            "DATE": d, "SYMBOL": "CALENDAR", "SERIES": "EQ",
            "PREV_CLOSE": 199.0 + i, "OPEN_PRICE": 200.0 + i,
            "HIGH_PRICE": 201.0 + i, "LOW_PRICE": 199.0 + i,
            "CLOSE_PRICE": 200.0 + i, "TTL_TRD_QNTY": 1000.0,
            "TURNOVER_CR": 20.0, "DELIV_PER": 50.0,
        } for i, d in enumerate(dates)])
        return pd.concat([df, anchor], ignore_index=True)

    def test_forward_horizon_is_exchange_session_not_symbol_observation(self):
        source = self.with_market_calendar(make_rows(missing_indexes={2}, n=8), n=8)
        df = add_market_session_features(source)
        date1 = pd.Timestamp("2025-01-02")
        row = df.loc[df["SYMBOL"].eq("TEST") & df["DATE"].eq(date1)].iloc[0]
        # The next market session has no TEST row. The old per-symbol shift would
        # incorrectly jump to 5-Jan and report that as a one-session forward return.
        self.assertTrue(pd.isna(row["FWD1"]))
        # Five exchange sessions after Jan-2 is Jan-9 (close 106), even though
        # the TEST security did not trade on Jan-3.
        self.assertAlmostEqual(row["FWD5"], (106.0 / 101.0) - 1.0, places=10)

    def test_historical_return_uses_exact_market_session_lag(self):
        source = self.with_market_calendar(make_rows(missing_indexes={2}, n=8), n=8)
        df = add_market_session_features(source)
        row = df.loc[df["SYMBOL"].eq("TEST") & df["DATE"].eq(pd.Timestamp("2025-01-08"))].iloc[0]
        # Five exchange sessions before Jan-8 is Jan-1 (close 100), not the
        # fifth previous observation after skipping the missing row.
        self.assertAlmostEqual(row["RET5"], (105.0 / 100.0) - 1.0, places=10)

    def test_volume_baseline_excludes_current_session(self):
        df = add_market_session_features(make_rows(n=12))
        row = df.loc[df["DATE"].eq(pd.Timestamp("2025-01-16"))].iloc[0]
        # On session 12, prior volumes are 1..11 (median 6); current is 12.
        self.assertAlmostEqual(row["VOL_MED20"], 6.0, places=10)
        self.assertAlmostEqual(row["REL_VOL20"], 2.0, places=10)

    def test_volatility20_uses_only_prior_exchange_sessions(self):
        source = make_rows(n=12)
        baseline = add_market_session_features(source)
        jan14 = baseline.loc[baseline["DATE"].eq(pd.Timestamp("2025-01-14"))].iloc[0]
        jan15 = baseline.loc[baseline["DATE"].eq(pd.Timestamp("2025-01-15"))].iloc[0]
        self.assertTrue(pd.isna(jan14["VOLATILITY20"]))
        self.assertTrue(np.isfinite(jan15["VOLATILITY20"]))

        changed = source.copy()
        changed.loc[changed["DATE"].eq(pd.Timestamp("2025-01-15")), "CLOSE_PRICE"] += 50.0
        rerun = add_market_session_features(changed)
        changed_jan15 = rerun.loc[rerun["DATE"].eq(pd.Timestamp("2025-01-15"))].iloc[0]
        self.assertAlmostEqual(
            jan15["VOLATILITY20"], changed_jan15["VOLATILITY20"], places=12
        )

    def test_missing_history_is_not_classified_using_current_turnover(self):
        df = add_market_session_features(make_rows(n=9))
        self.assertTrue(df["LIQUIDITY_MED20_CR"].isna().all())
        self.assertEqual(set(df["LIQUIDITY_BAND"]), {"Insufficient history"})
        self.assertEqual(liquidity_band(np.nan), "Insufficient history")

    def test_equity_series_are_separated_from_non_equity_instruments(self):
        rows = []
        for i, series in enumerate(["EQ", "BE", "BZ", "SM", "ST", "SZ", "E1", "X1", "GS", "GB", "MF", "IV", "RR"]):
            close = 100.0 + i
            rows.append({
                "DATE": pd.Timestamp("2025-01-02"), "SYMBOL": f"S{i}", "SERIES": series,
                "PREV_CLOSE": close - 1, "OPEN_PRICE": close, "HIGH_PRICE": close + 1,
                "LOW_PRICE": close - 1, "CLOSE_PRICE": close, "TTL_TRD_QNTY": 1000.0,
                "TURNOVER_CR": 1.0, "DELIV_PER": 50.0,
            })
        result = add_market_session_features(pd.DataFrame(rows))
        classes = result.set_index("SERIES")["ASSET_CLASS"].to_dict()
        for series in ("EQ", "BZ", "SM", "ST", "SZ", "E1", "X1"):
            self.assertEqual(classes[series], "Equity")
        self.assertEqual(classes["BE"], "Equity / rights-entitlement ambiguous (BE series)")
        for series in ("GS", "GB"):
            self.assertEqual(classes[series], "Government / sovereign instrument")
        self.assertEqual(classes["MF"], "Mutual fund")
        self.assertEqual(classes["IV"], "InvIT")
        self.assertEqual(classes["RR"], "REIT")

    def test_next_session_open_to_close_target_uses_the_shared_exchange_calendar(self):
        source = self.with_market_calendar(make_rows(missing_indexes={2}, n=8), n=8)
        result = add_market_session_features(source)
        jan1 = result.loc[
            result["SYMBOL"].eq("TEST") & result["DATE"].eq(pd.Timestamp("2025-01-01"))
        ].iloc[0]
        jan2 = result.loc[
            result["SYMBOL"].eq("TEST") & result["DATE"].eq(pd.Timestamp("2025-01-02"))
        ].iloc[0]
        # Jan-2 open is 101 and close is 101 in the fixture, so the next-session
        # intraday return is zero. Jan-3 is missing for TEST, so Jan-2 has no label.
        self.assertAlmostEqual(jan1["FWD1_OPEN_TO_CLOSE"], 0.0, places=12)
        self.assertTrue(pd.isna(jan2["FWD1_OPEN_TO_CLOSE"]))

    def test_technical_features_are_generated_after_sufficient_history(self):
        result = add_market_session_features(make_rows(n=60))
        latest = result.sort_values("DATE").iloc[-2]
        for column in ("RSI14", "MACD_HIST", "ATR_PCT", "BB_ZSCORE", "STOCH_K", "OBV_TREND20"):
            self.assertTrue(np.isfinite(latest[column]), f"{column} was not calculated")
        self.assertAlmostEqual(latest["RSI14"], 100.0, places=8)
        self.assertTrue(np.isfinite(latest["FWD1_OPEN_TO_CLOSE"]))

    def test_duplicate_security_session_key_is_rejected(self):
        df = make_rows(n=4)
        df = pd.concat([df, df.iloc[[0]]], ignore_index=True)
        with self.assertRaisesRegex(ValueError, "Duplicate DATE/SYMBOL/SERIES"):
            add_market_session_features(df)


if __name__ == "__main__":
    unittest.main()
