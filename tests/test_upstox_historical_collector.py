from __future__ import annotations

import gzip
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from upstox_historical_collector import (
    UpstoxV3Client, date_chunks, load_universe, normalize_candles,
)


class UpstoxCollectorTests(unittest.TestCase):
    def test_date_chunks_respect_ten_year_maximum(self):
        chunks = list(date_chunks(date(2000, 1, 1), date(2026, 12, 15)))
        self.assertEqual(chunks[0][0], date(2000, 1, 1))
        self.assertEqual(chunks[-1][1], date(2026, 12, 15))
        self.assertTrue(all((end - start).days < 3650 for start, end in chunks))
        self.assertEqual(chunks[1][0], chunks[0][1].fromordinal(chunks[0][1].toordinal() + 1))

    def test_universe_requires_isin_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "universe.csv"
            path.write_text("symbol,isin\nABC,INE000A01001\nABC,INE000A01001\n", encoding="utf-8")
            rows = load_universe(path)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["isin"], "INE000A01001")

    def test_candle_validation_and_unadjusted_flag(self):
        payload = {"status": "success", "data": {"candles": [
            ["2026-12-14T00:00:00+05:30", 100, 110, 95, 105, 1000, 0]
        ]}}
        rows = normalize_candles(payload, "INE000A01001", "ABC", "NSE_EQ|INE000A01001")
        self.assertEqual(rows[0]["close"], 105)
        self.assertEqual(rows[0]["price_adjustment_status"], "UNADJUSTED_UNVERIFIED")

    def test_invalid_ohlc_is_rejected(self):
        payload = {"status": "success", "data": {"candles": [
            ["2026-12-14T00:00:00+05:30", 100, 90, 95, 105, 1000, 0]
        ]}}
        with self.assertRaisesRegex(ValueError, "invalid_ohlc_bounds"):
            normalize_candles(payload, "INE000A01001", "ABC", "NSE_EQ|INE000A01001")

    def test_duplicate_dates_are_rejected(self):
        candle = ["2026-12-14T00:00:00+05:30", 100, 110, 95, 105, 1000, 0]
        with self.assertRaisesRegex(ValueError, "duplicate_candle_date"):
            normalize_candles({"status": "success", "data": {"candles": [candle, candle]}},
                              "INE000A01001", "ABC", "NSE_EQ|INE000A01001")

    def test_missing_token_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "UPSTOX_ACCESS_TOKEN_missing"):
            UpstoxV3Client("")


if __name__ == "__main__":
    unittest.main()
