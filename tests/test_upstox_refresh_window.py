from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from resolve_upstox_refresh_window import resolve_refresh_window

IST = ZoneInfo("Asia/Kolkata")


def manifest(to_date="2026-12-08"):
    return {
        "provider": "Upstox",
        "rights_mode": "private_personal_use_only",
        "status": "complete_with_exclusions",
        "to_date": to_date,
    }


class UpstoxRefreshWindowTests(unittest.TestCase):
    def test_after_close_uses_upstox_corpus_watermark_not_nse_manifest(self):
        result = resolve_refresh_window(
            manifest(),
            datetime(2026, 12, 14, 19, 30, tzinfo=IST),
        )
        self.assertFalse(result["skip"])
        self.assertEqual(result["from_date"], "2026-12-09")
        self.assertEqual(result["to_date"], "2026-12-14")

    def test_before_close_uses_previous_calendar_date(self):
        result = resolve_refresh_window(
            manifest(),
            datetime(2026, 12, 15, 6, 0, tzinfo=IST),
        )
        self.assertEqual(result["to_date"], "2026-12-14")

    def test_already_current_corpus_skips_without_advancing_watermark(self):
        result = resolve_refresh_window(
            manifest("2026-12-14"),
            datetime(2026, 12, 14, 19, 30, tzinfo=IST),
        )
        self.assertTrue(result["skip"])
        self.assertNotIn("from_date", result)

    def test_private_data_rights_gate_is_mandatory(self):
        invalid = manifest()
        invalid["rights_mode"] = "public"
        with self.assertRaisesRegex(ValueError, "private-use"):
            resolve_refresh_window(
                invalid,
                datetime(2026, 12, 14, 19, 30, tzinfo=IST),
            )


if __name__ == "__main__":
    unittest.main()
