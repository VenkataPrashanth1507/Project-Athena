from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from check_nse_daily_freshness import build_freshness_report, latest_expected_session

IST = ZoneInfo("Asia/Kolkata")


def fixture_calendar():
    return {
        "coverageStart": "2024-01-01",
        "coverageEnd": "2026-12-31",
        "holidays": [
            {"date": "2026-12-25", "name": "Christmas"},
            {"date": "2024-11-20", "name": "Election closure", "specialClosure": True},
            {"date": "2026-11-08", "name": "Diwali Muhurat", "specialSession": True},
        ],
        "specialSessions": [{"date": "2026-11-08", "name": "Diwali Muhurat"}],
    }


def at(value: str) -> datetime:
    return datetime.fromisoformat(value).replace(tzinfo=IST)


class NseDailyFreshnessTests(unittest.TestCase):
    def test_before_cutoff_uses_previous_expected_session(self):
        self.assertEqual(
            latest_expected_session(at("2026-12-15T09:00:00"), fixture_calendar()).isoformat(),
            "2026-12-14",
        )

    def test_after_cutoff_requires_current_trading_session(self):
        self.assertEqual(
            latest_expected_session(at("2026-12-15T20:00:00"), fixture_calendar()).isoformat(),
            "2026-12-15",
        )

    def test_1730_cutoff_accepts_verified_same_day_archive(self):
        self.assertEqual(
            latest_expected_session(at("2026-12-16T17:36:00"), fixture_calendar()).isoformat(),
            "2026-12-16",
        )

    def test_before_1730_cutoff_does_not_expect_same_day_archive(self):
        self.assertEqual(
            latest_expected_session(at("2026-12-16T17:29:00"), fixture_calendar()).isoformat(),
            "2026-12-15",
        )

    def test_regular_holiday_is_skipped(self):
        self.assertEqual(
            latest_expected_session(at("2026-12-25T20:00:00"), fixture_calendar()).isoformat(),
            "2026-12-24",
        )

    def test_weekend_special_session_overrides_weekend_and_holiday(self):
        self.assertEqual(
            latest_expected_session(at("2026-11-08T20:00:00"), fixture_calendar()).isoformat(),
            "2026-11-08",
        )

    def test_special_closure_is_not_treated_as_a_session(self):
        self.assertEqual(
            latest_expected_session(at("2024-11-20T20:00:00"), fixture_calendar()).isoformat(),
            "2024-11-19",
        )

    def test_stale_archive_is_blocked(self):
        report = build_freshness_report(
            {"sessions": {"2026-12-14": {"rows": 1}}},
            fixture_calendar(),
            now=at("2026-12-15T20:00:00"),
        )
        self.assertEqual(report["status"], "stale")
        self.assertEqual(report["expectedLatestSession"], "2026-12-15")
        self.assertEqual(report["latestVerifiedArchiveSession"], "2026-12-14")
        self.assertFalse(report["dataFetchPerformed"])

    def test_current_archive_passes(self):
        report = build_freshness_report(
            {"sessions": {"2026-12-14": {}, "2026-12-15": {}}},
            fixture_calendar(),
            now=at("2026-12-15T20:00:00"),
        )
        self.assertEqual(report["status"], "fresh")


if __name__ == "__main__":
    unittest.main()
