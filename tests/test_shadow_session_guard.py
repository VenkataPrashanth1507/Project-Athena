from __future__ import annotations

import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from shadow_session_guard import is_recent_verified_session


class ShadowSessionGuardTests(unittest.TestCase):
    def test_friday_verified_session_can_be_ranked_on_saturday_and_sunday(self):
        friday = date(2026, 12, 4)
        self.assertTrue(is_recent_verified_session(date(2026, 12, 5), friday))
        self.assertTrue(is_recent_verified_session(date(2026, 12, 6), friday))

    def test_latest_verified_session_can_be_ranked_after_exchange_holiday(self):
        self.assertTrue(
            is_recent_verified_session(date(2026, 12, 8), date(2026, 12, 4))
        )

    def test_snapshot_six_days_old_is_rejected(self):
        self.assertFalse(
            is_recent_verified_session(date(2026, 12, 14), date(2026, 12, 8))
        )

    def test_future_or_stale_sessions_are_rejected(self):
        self.assertFalse(
            is_recent_verified_session(date(2026, 12, 4), date(2026, 12, 5))
        )
        self.assertFalse(
            is_recent_verified_session(date(2026, 12, 12), date(2026, 12, 4))
        )

    def test_custom_freshness_window_and_invalid_window(self):
        self.assertTrue(
            is_recent_verified_session(
                date(2026, 12, 7), date(2026, 12, 4), maximum_age_days=3
            )
        )
        self.assertFalse(
            is_recent_verified_session(
                date(2026, 12, 8), date(2026, 12, 4), maximum_age_days=3
            )
        )
        with self.assertRaises(ValueError):
            is_recent_verified_session(
                date(2026, 12, 4), date(2026, 12, 4), maximum_age_days=-1
            )


if __name__ == "__main__":
    unittest.main()
