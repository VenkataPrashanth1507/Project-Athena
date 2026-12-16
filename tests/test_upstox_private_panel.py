from __future__ import annotations

import sys
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_upstox_private_training_panel import add_forward_target


class UpstoxPrivatePanelTests(unittest.TestCase):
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
