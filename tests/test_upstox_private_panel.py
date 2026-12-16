from __future__ import annotations

import sys
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_upstox_private_training_panel import add_forward_target, audit_actions, event_date, adjust_actions


class UpstoxPrivatePanelTests(unittest.TestCase):
    def test_split_ratio_adjusts_prior_price_by_existing_over_new_shares(self):
        frame = pd.DataFrame({
            "ISIN": ["INE123A01010"] * 3,
            "DATE": pd.to_datetime(["2026-05-29", "2026-06-01", "2026-06-02"]),
            "SYMBOL": ["TEST"] * 3,
            "SERIES": ["EQ"] * 3,
            "OPEN": [100.0, 10.0, 10.5],
            "HIGH": [105.0, 10.5, 11.0],
            "LOW": [95.0, 9.5, 10.0],
            "CLOSE": [100.0, 10.0, 10.5],
            "VOLUME": [1000.0, 10000.0, 9000.0],
        })
        actions = [{
            "isin": "INE123A01010",
            "event_name": "Split",
            "ratio": "10:1",
            "raw_event": {
                "expiry_date": "01 Jun 2026",
                "event_details": [{"name": "Ex split date", "value": "01 Jun 2026"}],
            },
        }]
        adjusted, unsupported, audit = adjust_actions(frame, actions)
        self.assertEqual(unsupported, set())
        self.assertAlmostEqual(adjusted.loc[0, "CLOSE"], 10.0)
        self.assertAlmostEqual(adjusted.loc[0, "VOLUME"], 10000.0)
        self.assertAlmostEqual(adjusted.loc[1, "CLOSE"], 10.0)
        self.assertEqual(audit["split_bonus_adjustments"], 1)

    def test_corporate_action_audit_preserves_raw_prices_until_semantics_verified(self):
        frame = pd.DataFrame({
            "ISIN": ["INE123A01010", "INE123A01010"],
            "SYMBOL": ["TEST", "TEST"],
            "DATE": pd.to_datetime(["2026-01-05", "2026-01-06"]),
            "OPEN": [100.0, 50.0],
            "HIGH": [105.0, 55.0],
            "LOW": [95.0, 48.0],
            "CLOSE": [100.0, 52.0],
            "PREV_CLOSE": [98.0, 100.0],
            "VOLUME": [1000.0, 2200.0],
        })
        action = {
            "isin": "INE123A01010",
            "event_name": "Stock Split",
            "effective_date": "2026-01-06",
            "ratio": "2:1",
            "raw_event": {},
            "event_details": [],
        }
        self.assertEqual(str(event_date(action).date()), "2026-01-06")
        audited, unsupported, audit = audit_actions(frame, [action])
        self.assertEqual(unsupported, set())
        self.assertEqual(audited.loc[0, "CLOSE"], 100.0)
        self.assertEqual(audited.loc[0, "VOLUME"], 1000.0)
        self.assertEqual(audit["events_within_candle_window"], 1)
        self.assertEqual(audit["ohlcv_adjustments_applied"], 0)
        self.assertFalse(audit["ratio_semantics_verified"])

    def test_forward_target_uses_immediately_next_exchange_session_before_pit_filter(self):
        frame = pd.DataFrame({
            "ISIN": ["INE123A01010"] * 3,
            "DATE": pd.to_datetime(["2026-01-05", "2026-01-06", "2026-01-07"]),
            "OPEN": [10.0, 11.0, 12.0],
            "CLOSE": [10.5, 12.0, 13.0],
            "PIT_ELIGIBLE": [True, False, True],
        })
        labelled = add_forward_target(frame)
        expected = 12.0 / 11.0 - 1.0
        self.assertAlmostEqual(labelled.loc[0, "FWD1_OPEN_TO_CLOSE"], expected)
        self.assertTrue(pd.isna(labelled.loc[2, "FWD1_OPEN_TO_CLOSE"]))


if __name__ == "__main__":
    unittest.main()
