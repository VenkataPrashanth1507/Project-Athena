from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from nse_corporate_actions import (
    SOURCE_ID, _classify_action, apply_corporate_actions,
    import_authorised_export, load_action_data,
)


def price_rows(n: int = 4) -> pd.DataFrame:
    dates = pd.bdate_range("2025-01-01", periods=n)
    return pd.DataFrame({
        "DATE": dates,
        "SYMBOL": ["ABC"] * n,
        "SERIES": ["EQ"] * n,
        "PREV_CLOSE": [100.0] * n,
        "OPEN_PRICE": [101.0] * n,
        "HIGH_PRICE": [103.0] * n,
        "LOW_PRICE": [99.0] * n,
        "CLOSE_PRICE": [102.0] * n,
        "TTL_TRD_QNTY": [1000.0] * n,
        "DELIV_QTY": [500.0] * n,
    })


class AuthorisedExportImportTests(unittest.TestCase):
    def test_exact_window_and_written_evidence_are_required(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "actions.json"
            source.write_text(json.dumps({
                "source": SOURCE_ID,
                "from_date": "2025-01-01",
                "to_date": "2025-01-31",
                "coverage_complete": True,
                "actions": [{
                    "symbol": "ABC", "series": "EQ",
                    "exDate": "06-Jan-2025", "purpose": "Bonus 1:1",
                }],
            }), encoding="utf-8")
            report = import_authorised_export(
                root, source, date(2025, 1, 1), date(2025, 1, 31),
                "LICENCE-REF-TEST",
            )
            self.assertTrue(report["complete"])
            actions, complete, coverage = load_action_data(
                root, expected_start="2025-01-01", expected_end="2025-01-31"
            )
            self.assertTrue(complete)
            self.assertEqual(len(actions), 1)
            self.assertEqual(coverage["rights_evidence"], "LICENCE-REF-TEST")

    def test_missing_written_evidence_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "actions.json"
            source.write_text(json.dumps({
                "source": SOURCE_ID, "from_date": "2025-01-01",
                "to_date": "2025-01-31", "coverage_complete": True, "actions": [],
            }), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "written permission/licence"):
                import_authorised_export(
                    root, source, date(2025, 1, 1), date(2025, 1, 31), ""
                )

    def test_mismatched_export_window_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "actions.json"
            source.write_text(json.dumps({
                "source": SOURCE_ID, "from_date": "2025-01-02",
                "to_date": "2025-01-31", "coverage_complete": True, "actions": [],
            }), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "coverage must exactly match"):
                import_authorised_export(
                    root, source, date(2025, 1, 1), date(2025, 1, 31), "LICENCE-REF"
                )

class CorporateActionClassificationTests(unittest.TestCase):
    def test_bonus_ratio_is_parsed(self):
        parsed = _classify_action({
            "symbol": "ABC", "series": "EQ", "exDate": "06-Jan-2025",
            "purpose": "Bonus 1:1",
        })
        self.assertEqual(parsed["kind"], "stock_benefit")
        self.assertAlmostEqual(parsed["price_factor"], 0.5)
        self.assertAlmostEqual(parsed["volume_factor"], 2.0)

    def test_face_value_split_is_parsed(self):
        parsed = _classify_action({
            "symbol": "ABC", "series": "EQ", "exDate": "06-Jan-2025",
            "purpose": "Face Value Split From Rs. 10/- to Rs. 2/-",
        })
        self.assertEqual(parsed["kind"], "stock_benefit")
        self.assertAlmostEqual(parsed["price_factor"], 0.2)

    def test_dividend_is_parsed(self):
        parsed = _classify_action({
            "symbol": "ABC", "series": "EQ", "exDate": "06-Jan-2025",
            "purpose": "Interim Dividend Rs. 5/- per share",
        })
        self.assertEqual(parsed["kind"], "cash_dividend")
        self.assertAlmostEqual(parsed["cash_per_share"], 5.0)

    def test_unrecognised_action_fails_closed(self):
        parsed = _classify_action({
            "symbol": "ABC", "series": "EQ", "exDate": "06-Jan-2025",
            "purpose": "Demerger of undertaking",
        })
        self.assertEqual(parsed["kind"], "unsupported")


class CorporateActionAdjustmentTests(unittest.TestCase):
    def test_bonus_adjusts_pre_ex_prices_volume_and_exdate_previous_close(self):
        frame = price_rows()
        actions = [{
            "symbol": "ABC", "series": "EQ", "exDate": "06-Jan-2025",
            "purpose": "Bonus 1:1",
        }]
        adjusted, meta = apply_corporate_actions(frame, actions, coverage_complete=True)
        pre = adjusted.loc[adjusted["DATE"] < pd.Timestamp("2025-01-06")].iloc[0]
        ex = adjusted.loc[adjusted["DATE"] == pd.Timestamp("2025-01-06")].iloc[0]
        self.assertAlmostEqual(pre["CLOSE_PRICE"], 51.0)
        self.assertAlmostEqual(pre["TTL_TRD_QNTY"], 2000.0)
        self.assertAlmostEqual(ex["PREV_CLOSE"], 50.0)
        self.assertAlmostEqual(ex["OPEN_PRICE"], 101.0)
        self.assertTrue(adjusted["CORPORATE_ACTION_ADJUSTED"].all())
        self.assertEqual(meta["actions_applied"], 1)

    def test_dividend_adjusts_prior_history_and_exdate_previous_close(self):
        frame = price_rows()
        actions = [{
            "symbol": "ABC", "series": "EQ", "exDate": "06-Jan-2025",
            "purpose": "Interim Dividend Rs. 5/- per share",
        }]
        adjusted, meta = apply_corporate_actions(frame, actions, coverage_complete=True)
        pre = adjusted.loc[adjusted["DATE"] < pd.Timestamp("2025-01-06")].iloc[-1]
        ex = adjusted.loc[adjusted["DATE"] == pd.Timestamp("2025-01-06")].iloc[0]
        self.assertAlmostEqual(pre["CLOSE_PRICE"], 97.0)
        self.assertAlmostEqual(ex["PREV_CLOSE"], 100.0 * 97.0 / 102.0)
        self.assertEqual(meta["actions_applied"], 1)

    def test_missing_coverage_blocks_every_row(self):
        adjusted, meta = apply_corporate_actions(price_rows(), [], coverage_complete=False)
        self.assertFalse(adjusted["CORPORATE_ACTION_ADJUSTED"].any())
        self.assertFalse(meta["coverage_complete"])

    def test_unparsed_action_blocks_lookback_after_ex_date(self):
        frame = price_rows(n=130)
        action = {
            "symbol": "ABC", "series": "EQ", "exDate": "06-Jan-2025",
            "purpose": "Demerger of undertaking",
        }
        adjusted, meta = apply_corporate_actions(frame, [action], coverage_complete=True)
        affected = adjusted.loc[adjusted["DATE"] >= pd.Timestamp("2025-01-06")]
        self.assertFalse(affected.head(120)["CORPORATE_ACTION_ADJUSTED"].any())
        self.assertTrue(affected.iloc[120:]["CORPORATE_ACTION_ADJUSTED"].all())
        self.assertEqual(len(meta["unsupported_actions"]), 1)

    def test_unknown_series_defaults_to_eq_but_other_series_is_ignored(self):
        frame = price_rows()
        action = {
            "symbol": "ABC", "exDate": "06-Jan-2025", "purpose": "Bonus 1:1",
        }
        adjusted, meta = apply_corporate_actions(frame, [action], coverage_complete=True)
        self.assertEqual(meta["actions_applied"], 1)
        frame["SERIES"] = "BE"
        unchanged, other_meta = apply_corporate_actions(frame, [action], coverage_complete=True)
        self.assertEqual(other_meta["actions_applied"], 0)
        self.assertTrue((unchanged["CLOSE_PRICE"] == frame["CLOSE_PRICE"]).all())

    def test_action_before_start_of_dataset_does_not_change_in_sample_series(self):
        frame = price_rows()
        action = {
            "symbol": "ABC", "series": "EQ", "exDate": "01-Dec-2024",
            "purpose": "Bonus 1:1",
        }
        adjusted, meta = apply_corporate_actions(frame, [action], coverage_complete=True)
        pd.testing.assert_frame_equal(adjusted.drop(columns=["CORPORATE_ACTION_ADJUSTED"]), frame)
        self.assertEqual(meta["actions_in_scope"], 0)


if __name__ == "__main__":
    unittest.main()
