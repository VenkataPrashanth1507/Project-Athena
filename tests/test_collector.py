from __future__ import annotations

import sys
import unittest
import io
import zipfile
from unittest.mock import patch
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from nse_historical_collector import (clear_date_flags, collection_exit_code, make_session, validate_full_bhavcopy, extract_udiff_csv, udiff_to_legacy_csv, validate_source_payload, smoke_test)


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



class UDiFFCompatibilityTests(unittest.TestCase):
    HEADER = (
        "TradDt,TckrSymb,SctySrs,PrvsClsgPric,OpnPric,HghPric,LwPric,"
        "ClsPric,LastPric,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,ISIN\n"
    )
    ROW = "2026-12-11,ABC,EQ,100,101,105,99,104,104,1000,1030000,500,INE000A01001\n"

    def make_zip(self, payload):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("BhavCopy_NSE_CM_test.csv", payload)
        return buffer.getvalue()

    def test_udiff_zip_maps_to_canonical_schema(self):
        raw_zip = self.make_zip((self.HEADER + self.ROW).encode())
        csv_bytes = extract_udiff_csv(raw_zip)
        canonical, fields, count = udiff_to_legacy_csv(csv_bytes, date(2026, 12, 11))
        self.assertEqual(count, 1)
        self.assertIn("SYMBOL", fields)
        self.assertIn("CLOSE_PRICE", fields)
        self.assertIn("ABC,EQ,11-Dec-2026", canonical.decode())
        self.assertIn("10.3", canonical.decode())

    @patch("nse_historical_collector.make_session")
    @patch("nse_historical_collector.request_bytes")
    def test_smoke_probes_udiff_before_legacy_and_passes_on_udiff(self, mock_request_bytes, mock_make_session):
        payload = self.make_zip((self.HEADER + self.ROW).encode())
        mock_request_bytes.return_value = (payload, 200, "application/zip")

        code = smoke_test(date(2026, 12, 11))

        self.assertEqual(code, 0)
        self.assertIn("/content/cm/BhavCopy_NSE_CM_0_0_0_20261211_F_0000.csv.zip",
                      mock_request_bytes.call_args.args[1])

    @patch("nse_historical_collector.make_session")
    @patch("nse_historical_collector.request_bytes")
    def test_smoke_uses_legacy_only_after_udiff_archive_is_missing(self, mock_request_bytes, mock_make_session):
        payload = (HEADER + ROW).replace("23-Nov-2026", "11-Dec-2026").encode()
        mock_request_bytes.side_effect = [
            (None, 404, "text/html"),
            (payload, 200, "text/csv"),
        ]

        code = smoke_test(date(2026, 12, 11))

        self.assertEqual(code, 0)
        self.assertEqual(mock_request_bytes.call_count, 2)
        self.assertIn("/content/cm/BhavCopy_", mock_request_bytes.call_args_list[0].args[1])
        self.assertIn("sec_bhavdata_full_11122026.csv", mock_request_bytes.call_args_list[1].args[1])

    def test_udiff_wrong_exchange_date_is_rejected(self):
        wrong = self.ROW.replace("2026-12-11", "2026-12-10")
        with self.assertRaisesRegex(ValueError, "exchange_date_mismatch"):
            udiff_to_legacy_csv((self.HEADER + wrong).encode(), date(2026, 12, 11))

    def test_udiff_zip_must_contain_exactly_one_csv(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("one.csv", self.HEADER + self.ROW)
            archive.writestr("two.csv", self.HEADER + self.ROW)
        with self.assertRaisesRegex(ValueError, "expected_one_csv"):
            extract_udiff_csv(buffer.getvalue())

    def test_stored_udiff_archive_revalidates_from_original_bytes(self):
        raw_zip = self.make_zip((self.HEADER + self.ROW).encode())
        fields, count, canonical = validate_source_payload(
            raw_zip, date(2026, 12, 11), "nse_udiff_zip"
        )
        self.assertEqual(count, 1)
        self.assertIn("SYMBOL", fields)
        self.assertIn("ABC", canonical.decode())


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
