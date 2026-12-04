from __future__ import annotations

import sys
import unittest
from unittest.mock import patch
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from nse_historical_collector import clear_date_flags, collection_exit_code, make_session, validate_full_bhavcopy


HEADER = (
    "SYMBOL,SERIES,DATE1,PREV_CLOSE,OPEN_PRICE,HIGH_PRICE,LOW_PRICE,"
    "CLOSE_PRICE,AVG_PRICE,TTL_TRD_QNTY,TURNOVER_LACS,NO_OF_TRADES,"
    "DELIV_QTY,DELIV_PER\n"
)
ROW = "ABC,EQ,23-Nov-2026,100,101,105,99,104,103,1000,10.3,500,600,60\n"


class BhavcopyValidationTests(unittest.TestCase):
    def test_valid_file_passes_and_counts_rows(self):
        fields, count = validate_full_bhavcopy((HEADER + ROW).encode(), date(2026, 11, 23))
        self.assertIn("SYMBOL", fields)
        self.assertEqual(count, 1)

    def test_every_row_must_match_expected_exchange_date(self):
        wrong = ROW.replace("23-Nov-2026", "20-Nov-2026")
        with self.assertRaisesRegex(ValueError, "exchange_date_mismatch"):
            validate_full_bhavcopy((HEADER + ROW + wrong).encode(), date(2026, 11, 23))

    def test_duplicate_symbol_series_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate_symbol_series"):
            validate_full_bhavcopy((HEADER + ROW + ROW).encode(), date(2026, 11, 23))

    def test_html_challenge_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "html_or_access_denied"):
            validate_full_bhavcopy(b"<html><body>Access Denied</body></html>", date(2026, 11, 23))

    def test_schema_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "schema_missing"):
            validate_full_bhavcopy(("SYMBOL,SERIES,DATE1\n" + ("A" * 120) + ",EQ,23-Nov-2026\n").encode(), date(2026, 11, 23))

    def test_column_count_mismatch_is_rejected(self):
        malformed = "ABC,EQ,23-Nov-2026\n"
        with self.assertRaisesRegex(ValueError, "column_count_mismatch"):
            validate_full_bhavcopy((HEADER + malformed).encode(), date(2026, 11, 23))



class SessionBootstrapTests(unittest.TestCase):
    @patch("nse_historical_collector.requests.Session.get")
    def test_landing_page_403_does_not_block_direct_archive_probe(self, mock_get):
        response = type("Response", (), {"status_code": 403})()
        mock_get.return_value = response

        # The landing page is only a cookie/bootstrap convenience. The caller must
        # still receive a session so smoke_test() can probe nsearchives.nseindia.com.
        session = make_session()

        self.assertIsNotNone(session)
        self.assertIn("Mozilla", session.headers.get("User-Agent", ""))


class CollectionRecoveryTests(unittest.TestCase):
    def test_successful_recovery_clears_all_stale_date_flags(self):
        manifest = {
            "failed_dates": {"2026-11-24": {"error": "temporary"}},
            "unavailable_dates": {"2026-11-24": {"http_status": 404}},
            "recovery_events": {"2026-11-24": {"reason": "missing"}},
        }
        clear_date_flags(manifest, "2026-11-24")
        self.assertEqual(manifest["failed_dates"], {})
        self.assertEqual(manifest["unavailable_dates"], {})
        self.assertEqual(manifest["recovery_events"], {})

    def test_incremental_runs_can_persist_verified_progress(self):
        self.assertEqual(collection_exit_code(420, 500, incremental=True), 0)
        self.assertEqual(collection_exit_code(500, 500, incremental=False), 0)
        self.assertEqual(collection_exit_code(420, 500, incremental=False), 3)


if __name__ == "__main__":
    unittest.main()
