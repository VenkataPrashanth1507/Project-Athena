from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_upstox_training_panel import (
    add_model_features,
    adjust_instrument_prices,
    build_panel,
    corporate_action_factor,
    join_pit_membership,
    parse_event_date,
    sha256,
)


class UpstoxTrainingPanelTests(unittest.TestCase):
    # Regression coverage for the fail-closed private-data training gate.
    # This commit ensures the current full model suite is exercised on main.
    def test_split_bonus_dividend_and_rights_factors_are_explicit(self):
        split = corporate_action_factor({"name": "Split", "ratio": "5:1"}, 100.0)
        self.assertEqual(split, (0.2, 5.0, "split"))
        bonus = corporate_action_factor({"name": "Bonus", "ratio": "1:1"}, 100.0)
        self.assertEqual(bonus, (0.5, 2.0, "bonus"))
        dividend = corporate_action_factor({"name": "Final Dividend", "amount": 5.0}, 100.0)
        self.assertEqual(dividend, (0.95, 1.0, "dividend"))
        rights = corporate_action_factor({
            "name": "Rights Issue", "ratio": "1:4",
            "event_details": [{"name": "Issue Price", "value": "Rs. 50"}],
        }, 100.0)
        self.assertEqual(rights, (0.9, 1.25, "rights"))

    def test_iso_expiry_date_is_not_shifted_by_dayfirst_parsing(self):
        self.assertEqual(
            parse_event_date({"expiry_date": "2026-12-11"}),
            pd.Timestamp("2026-12-11"),
        )

    def test_documented_ex_dividend_date_fallback_is_recognised(self):
        event = {
            "expiry_date": None,
            "event_details": [
                {"name": "Announcement date", "value": "01 Aug 2025"},
                {"name": "Ex dividend date", "value": "14 Aug 2025"},
            ],
        }
        self.assertEqual(parse_event_date(event), pd.Timestamp("2025-08-14"))

    def test_split_adjustment_removes_mechanical_price_gap_and_scales_volume(self):
        frame = pd.DataFrame([
            {"DATE": "2026-12-01", "OPEN_PRICE": 100.0, "HIGH_PRICE": 102.0,
             "LOW_PRICE": 98.0, "CLOSE_PRICE": 100.0, "TTL_TRD_QNTY": 1000},
            {"DATE": "2026-12-02", "OPEN_PRICE": 100.0, "HIGH_PRICE": 102.0,
             "LOW_PRICE": 98.0, "CLOSE_PRICE": 100.0, "TTL_TRD_QNTY": 1000},
            {"DATE": "2026-12-03", "OPEN_PRICE": 20.0, "HIGH_PRICE": 21.0,
             "LOW_PRICE": 19.0, "CLOSE_PRICE": 20.0, "TTL_TRD_QNTY": 5000},
            {"DATE": "2026-12-04", "OPEN_PRICE": 21.0, "HIGH_PRICE": 22.0,
             "LOW_PRICE": 20.0, "CLOSE_PRICE": 21.0, "TTL_TRD_QNTY": 5100},
        ])
        adjusted, audit = adjust_instrument_prices(frame, [{
            "isin": "INE123A01010", "name": "Split",
            "expiry_date": "03 Dec 2026", "ratio": "5:1",
        }])
        self.assertIsNotNone(adjusted)
        self.assertEqual(adjusted.loc[0, "CLOSE_PRICE"], 20.0)
        self.assertEqual(adjusted.loc[1, "TTL_TRD_QNTY"], 5000.0)
        self.assertEqual(adjusted.loc[2, "CLOSE_PRICE"], 20.0)
        self.assertEqual(audit[0]["status"], "adjusted")

    def test_dividend_adjustment_removes_mechanical_ex_date_drop(self):
        frame = pd.DataFrame([
            {"DATE": "2026-12-01", "OPEN_PRICE": 100.0, "HIGH_PRICE": 101.0,
             "LOW_PRICE": 99.0, "CLOSE_PRICE": 100.0, "TTL_TRD_QNTY": 1000},
            {"DATE": "2026-12-02", "OPEN_PRICE": 100.0, "HIGH_PRICE": 101.0,
             "LOW_PRICE": 99.0, "CLOSE_PRICE": 100.0, "TTL_TRD_QNTY": 1000},
            {"DATE": "2026-12-03", "OPEN_PRICE": 95.0, "HIGH_PRICE": 96.0,
             "LOW_PRICE": 94.0, "CLOSE_PRICE": 95.0, "TTL_TRD_QNTY": 1000},
        ])
        adjusted, _ = adjust_instrument_prices(frame, [{
            "isin": "INE123A01010", "name": "Final Dividend",
            "expiry_date": "03 Dec 2026", "amount": 5.0,
        }])
        self.assertIsNotNone(adjusted)
        self.assertAlmostEqual(adjusted.loc[0, "CLOSE_PRICE"], 95.0)
        self.assertEqual(adjusted.loc[2, "CLOSE_PRICE"], 95.0)

    def test_unknown_or_ambiguous_action_excludes_instrument(self):
        frame = pd.DataFrame([
            {"DATE": "2026-12-01", "OPEN_PRICE": 100.0, "HIGH_PRICE": 101.0,
             "LOW_PRICE": 99.0, "CLOSE_PRICE": 100.0, "TTL_TRD_QNTY": 1000},
            {"DATE": "2026-12-02", "OPEN_PRICE": 100.0, "HIGH_PRICE": 101.0,
             "LOW_PRICE": 99.0, "CLOSE_PRICE": 100.0, "TTL_TRD_QNTY": 1000},
        ])
        adjusted, audit = adjust_instrument_prices(frame, [{
            "isin": "INE123A01010", "name": "Demerger",
            "expiry_date": "02 Dec 2026",
        }])
        self.assertIsNone(adjusted)
        self.assertEqual(audit[0]["status"], "unsupported_corporate_action")

    def test_pit_membership_join_uses_calendar_and_preserves_large_cap_history(self):
        candles = pd.DataFrame([
            {"ISIN": "INE123A01010", "DATE": "2026-06-30", "OPEN_PRICE": 10.0,
             "HIGH_PRICE": 11.0, "LOW_PRICE": 9.0, "CLOSE_PRICE": 10.0,
             "TTL_TRD_QNTY": 1000.0, "CORPORATE_ACTION_ADJUSTED": True},
            {"ISIN": "INE123A01010", "DATE": "2026-07-06", "OPEN_PRICE": 12.0,
             "HIGH_PRICE": 13.0, "LOW_PRICE": 11.0, "CLOSE_PRICE": 12.0,
             "TTL_TRD_QNTY": 1200.0, "CORPORATE_ACTION_ADJUSTED": True},
            {"ISIN": "INE123B01010", "DATE": "2026-06-30", "OPEN_PRICE": 20.0,
             "HIGH_PRICE": 21.0, "LOW_PRICE": 19.0, "CLOSE_PRICE": 20.0,
             "TTL_TRD_QNTY": 2000.0, "CORPORATE_ACTION_ADJUSTED": True},
            {"ISIN": "INE123B01010", "DATE": "2026-07-03", "OPEN_PRICE": 21.0,
             "HIGH_PRICE": 22.0, "LOW_PRICE": 20.0, "CLOSE_PRICE": 21.0,
             "TTL_TRD_QNTY": 2100.0, "CORPORATE_ACTION_ADJUSTED": True},
            {"ISIN": "INE123B01010", "DATE": "2026-07-06", "OPEN_PRICE": 22.0,
             "HIGH_PRICE": 23.0, "LOW_PRICE": 21.0, "CLOSE_PRICE": 22.0,
             "TTL_TRD_QNTY": 2200.0, "CORPORATE_ACTION_ADJUSTED": True},
        ])
        members = pd.DataFrame([
            {"isin": "INE123A01010", "nse_symbol": "AAA", "category": "Small Cap",
             "valid_from": "2026-01-01", "valid_to": "2026-07-05"},
            {"isin": "INE123A01010", "nse_symbol": "AAA", "category": "Mid Cap",
             "valid_from": "2026-07-06", "valid_to": "2026-12-31"},
            {"isin": "INE123B01010", "nse_symbol": "BBB", "category": "Large Cap",
             "valid_from": "2026-01-01", "valid_to": "2026-12-31"},
        ])
        result = join_pit_membership(candles, members)
        self.assertEqual(len(result), 6)
        aaa = result.loc[result["ISIN"].eq("INE123A01010")].sort_values("DATE")
        self.assertEqual(aaa["MARKET_CAP_CLASS"].tolist(), ["Small Cap", "Small Cap", "Mid Cap"])
        self.assertTrue(aaa["PIT_ELIGIBLE"].all())
        self.assertTrue(pd.isna(aaa.iloc[1]["CLOSE_PRICE"]))
        bbb = result.loc[result["ISIN"].eq("INE123B01010")]
        self.assertTrue(bbb["MARKET_CAP_CLASS"].eq("Large Cap").all())
        self.assertFalse(bbb["PIT_ELIGIBLE"].any())

    def test_missing_global_session_does_not_create_a_false_one_day_return(self):
        candles = pd.DataFrame([
            {"ISIN": "INE123A01010", "DATE": "2026-06-30", "OPEN_PRICE": 10.0,
             "HIGH_PRICE": 11.0, "LOW_PRICE": 9.0, "CLOSE_PRICE": 10.0,
             "TTL_TRD_QNTY": 1000.0, "CORPORATE_ACTION_ADJUSTED": True},
            {"ISIN": "INE123A01010", "DATE": "2026-07-06", "OPEN_PRICE": 12.0,
             "HIGH_PRICE": 13.0, "LOW_PRICE": 11.0, "CLOSE_PRICE": 12.0,
             "TTL_TRD_QNTY": 1200.0, "CORPORATE_ACTION_ADJUSTED": True},
            {"ISIN": "INE123B01010", "DATE": "2026-06-30", "OPEN_PRICE": 20.0,
             "HIGH_PRICE": 21.0, "LOW_PRICE": 19.0, "CLOSE_PRICE": 20.0,
             "TTL_TRD_QNTY": 2000.0, "CORPORATE_ACTION_ADJUSTED": True},
            {"ISIN": "INE123B01010", "DATE": "2026-07-03", "OPEN_PRICE": 21.0,
             "HIGH_PRICE": 22.0, "LOW_PRICE": 20.0, "CLOSE_PRICE": 21.0,
             "TTL_TRD_QNTY": 2100.0, "CORPORATE_ACTION_ADJUSTED": True},
            {"ISIN": "INE123B01010", "DATE": "2026-07-06", "OPEN_PRICE": 22.0,
             "HIGH_PRICE": 23.0, "LOW_PRICE": 21.0, "CLOSE_PRICE": 22.0,
             "TTL_TRD_QNTY": 2200.0, "CORPORATE_ACTION_ADJUSTED": True},
        ])
        members = pd.DataFrame([
            {"isin": "INE123A01010", "nse_symbol": "AAA", "category": "Small Cap",
             "valid_from": "2026-01-01", "valid_to": "2026-12-31"},
            {"isin": "INE123B01010", "nse_symbol": "BBB", "category": "Large Cap",
             "valid_from": "2026-01-01", "valid_to": "2026-12-31"},
        ])
        aligned = join_pit_membership(candles, members)
        featured = add_model_features(aligned)
        aaa = featured.loc[featured["ISIN"].eq("INE123A01010")].sort_values("DATE")
        self.assertEqual(len(aaa), 3)
        self.assertTrue(pd.isna(aaa.iloc[0]["FWD1_OPEN_TO_CLOSE"]))
        self.assertTrue(pd.isna(aaa.iloc[2]["RET1"]))

    def test_features_and_open_to_close_target_use_exact_next_session_without_lookahead(self):
        dates = pd.bdate_range("2026-01-01", periods=70)
        close = np.linspace(100.0, 140.0, len(dates))
        frame = pd.DataFrame({
            "DATE": dates, "ISIN": "INE123A01010", "SYMBOL": "AAA",
            "SERIES": "EQ", "MARKET_CAP_CLASS": "Small Cap", "PIT_ELIGIBLE": True,
            "OPEN_PRICE": close - 0.2, "HIGH_PRICE": close + 1.0,
            "LOW_PRICE": close - 1.0, "CLOSE_PRICE": close,
            "TTL_TRD_QNTY": 1000.0, "CORPORATE_ACTION_ADJUSTED": True,
        })
        result = add_model_features(frame)
        expected = close[1] / (close[1] - 0.2) - 1.0
        self.assertAlmostEqual(result.loc[0, "FWD1_OPEN_TO_CLOSE"], expected)
        self.assertTrue(pd.isna(result.iloc[-1]["FWD1_OPEN_TO_CLOSE"]))
        self.assertGreater(result.iloc[-1]["RET60"], 0)
        self.assertTrue(pd.isna(result["NIFTY_RET5"]).all())

    def test_full_panel_build_verifies_hashes_pit_and_rights_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_dir = root / "data" / "upstox"
            output_dir = root / "build" / "upstox-training"
            shard = input_dir / "candles" / "year=2026" / "part-000.parquet"
            shard.parent.mkdir(parents=True)
            dates = pd.bdate_range("2026-01-01", periods=130)
            rows = []
            for isin, symbol, category, offset in [
                ("INE123A01010", "AAA", "Small Cap", 0.0),
                ("INE123B01010", "BBB", "Mid Cap", 10.0),
            ]:
                for i, date in enumerate(dates):
                    close = 100.0 + offset + i * 0.1
                    rows.append({
                        "isin": isin, "instrument_key": f"NSE_EQ|{isin}",
                        "instrument_key_source": "current_instrument_master",
                        "amfi_symbol_latest": symbol, "series": "EQ",
                        "date": date.strftime("%Y-%m-%d"),
                        "source_timestamp": "2026-12-07T10:00:00Z",
                        "open": close - 0.1, "high": close + 0.5,
                        "low": close - 0.5, "close": close, "volume": 1000,
                        "open_interest": 0,
                    })
            candles = pd.DataFrame(rows)
            candles.to_parquet(shard, index=False, compression="zstd")
            membership = pd.DataFrame([
                {"snapshot_id": "2026H1", "isin": "INE123A01010", "nse_symbol": "AAA",
                 "category": "Small Cap", "valid_from": "2026-01-01", "valid_to": "2026-12-31"},
                {"snapshot_id": "2026H1", "isin": "INE123B01010", "nse_symbol": "BBB",
                 "category": "Mid Cap", "valid_from": "2026-01-01", "valid_to": "2026-12-31"},
            ])
            membership_path = input_dir / "amfi_membership.parquet"
            membership.to_parquet(membership_path, index=False, compression="zstd")
            actions_path = input_dir / "corporate_actions.json"
            actions_path.write_text(json.dumps({
                "events": [], "request_success_count": 2, "request_error_count": 0,
            }), encoding="utf-8")
            manifest = {
                "provider": "Upstox", "rights_mode": "private_personal_use_only",
                "status": "complete", "training_started": False,
                "selected_isins": 2, "corporate_action_request_success_isins": 2,
                "corporate_action_error_count": 0, "candle_rows": len(candles),
                "candle_coverage_pct": 100.0, "candle_api_error_count": 0,
                "candles_files": [{
                    "path": "candles/year=2026/part-000.parquet", "rows": len(candles),
                    "sha256": sha256(shard),
                }],
                "amfi_membership_file": "amfi_membership.parquet",
                "amfi_membership_file_sha256": sha256(membership_path),
                "corporate_actions_file": "corporate_actions.json",
                "corporate_actions_file_sha256": sha256(actions_path),
            }
            (input_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            report = build_panel(input_dir, output_dir)
            self.assertEqual(report["status"], "panel_built_pending_model_preflight", report)
            self.assertFalse(report["training_ready"])
            self.assertEqual(report["uniqueIsins"], 2)
            self.assertEqual(report["sessionCount"], 130)
            self.assertEqual(report["lastSession"], dates[-1].strftime("%Y-%m-%d"))
            self.assertEqual(report["lastLabeledSession"], dates[-2].strftime("%Y-%m-%d"))
            self.assertEqual(report["latestFeatureSessionRows"], 2)
            self.assertEqual(report["latestFeatureSessionRowsWithoutOutcome"], 2)
            self.assertGreater(report["forwardLabelCoveragePct"], 90.0)
            panel = pd.read_parquet(output_dir / "training_panel.parquet")
            self.assertTrue((panel["DATA_PROVIDER"] == "Upstox").all())
            self.assertTrue(panel["DATA_RIGHTS_VERIFIED"].all())
            self.assertTrue(panel["CORPORATE_ACTION_ADJUSTED"].all())
            self.assertTrue(panel["PIT_ELIGIBLE"].all())
            self.assertEqual(int(panel["FWD1_OPEN_TO_CLOSE"].notna().sum()), report["forwardLabelRows"])
            latest_rows = panel.loc[pd.to_datetime(panel["DATE"]).eq(dates[-1])]
            self.assertEqual(len(latest_rows), 2)
            self.assertTrue(latest_rows["FWD1_OPEN_TO_CLOSE"].isna().all())

    def test_incomplete_source_manifest_fails_closed_without_panel(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_dir = root / "data" / "upstox"
            output_dir = root / "build" / "upstox-training"
            input_dir.mkdir(parents=True)
            (input_dir / "manifest.json").write_text(json.dumps({
                "provider": "Upstox", "rights_mode": "private_personal_use_only",
                "status": "partial", "training_started": False,
            }), encoding="utf-8")
            report = build_panel(input_dir, output_dir)
            self.assertEqual(report["status"], "blocked")
            self.assertIn("upstox_corpus_manifest_not_complete_or_usable", report["blockers"])
            self.assertFalse((output_dir / "training_panel.parquet").exists())


if __name__ == "__main__":
    unittest.main()
