from __future__ import annotations

import io
import zipfile
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from nse_udiff_bhavcopy_collector import (
    RateLimiter,
    collect_nse_udiff_archive,
    parse_udiff_bhavcopy,
)


def make_udiff_zip(rows: list[dict[str, str]]) -> bytes:
    columns = [
        "TradDt", "BizDt", "Sgmt", "Src", "FinInstrmTp", "ISIN",
        "TckrSymb", "SctySrs", "OpnPric", "HghPric", "LwPric",
        "ClsPric", "TtlTradgVol", "TtlTrfVal", "TtlNbOfTxsExctd",
    ]
    frame = pd.DataFrame(rows, columns=columns)
    payload = frame.to_csv(index=False).encode("utf-8")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("BhavCopy_test.csv", payload)
    return output.getvalue()


class NSEUdiffBhavcopyTests(unittest.TestCase):
    def test_parser_keeps_exact_isin_cm_rows_and_multiple_cash_series(self):
        day = "2026-12-03"
        blob = make_udiff_zip([
            {
                "TradDt": day, "BizDt": day, "Sgmt": "CM", "Src": "NSE",
                "FinInstrmTp": "STK", "ISIN": "INE123A01010",
                "TckrSymb": "ABC", "SctySrs": "BE",
                "OpnPric": "100", "HghPric": "110", "LwPric": "95",
                "ClsPric": "105", "TtlTradgVol": "1500",
                "TtlTrfVal": "155000", "TtlNbOfTxsExctd": "45",
            },
            {
                "TradDt": day, "BizDt": day, "Sgmt": "CM", "Src": "NSE",
                "FinInstrmTp": "STK", "ISIN": "INE123A01010",
                "TckrSymb": "ABC", "SctySrs": "EQ",
                "OpnPric": "101", "HghPric": "112", "LwPric": "99",
                "ClsPric": "110", "TtlTradgVol": "2200",
                "TtlTrfVal": "240000", "TtlNbOfTxsExctd": "55",
            },
            {
                "TradDt": day, "BizDt": day, "Sgmt": "CM", "Src": "NSE",
                "FinInstrmTp": "STK", "ISIN": "INE999A01010",
                "TckrSymb": "OTHER", "SctySrs": "EQ",
                "OpnPric": "200", "HghPric": "210", "LwPric": "190",
                "ClsPric": "205", "TtlTradgVol": "1000",
                "TtlTrfVal": "205000", "TtlNbOfTxsExctd": "20",
            },
            {
                "TradDt": day, "BizDt": day, "Sgmt": "FO", "Src": "NSE",
                "FinInstrmTp": "STK", "ISIN": "INE123A01010",
                "TckrSymb": "ABC", "SctySrs": "EQ",
                "OpnPric": "100", "HghPric": "110", "LwPric": "95",
                "ClsPric": "105", "TtlTradgVol": "1500",
                "TtlTrfVal": "155000", "TtlNbOfTxsExctd": "45",
            },
        ])
        rows, audit = parse_udiff_bhavcopy(
            blob, date(2026, 12, 3), ["INE123A01010"],
            "https://nsearchives.nseindia.com/example.zip",
        )
        self.assertEqual(audit["status"], "ok")
        self.assertEqual(len(rows), 2)
        self.assertEqual({row["series"] for row in rows}, {"EQ", "BE"})
        self.assertEqual({row["isin"] for row in rows}, {"INE123A01010"})
        self.assertEqual(rows[0]["data_provider"], "NSE_UDIFF_CM_BHAVCOPY")
        self.assertTrue(rows[0]["source_file_sha256"])
        self.assertEqual(rows[0]["volume"], 1500)

    def test_parser_rejects_stale_previous_session_archive(self):
        blob = make_udiff_zip([{
            "TradDt": "2026-12-03", "BizDt": "2026-12-03",
            "Sgmt": "CM", "Src": "NSE", "FinInstrmTp": "STK",
            "ISIN": "INE123A01010", "TckrSymb": "ABC", "SctySrs": "EQ",
            "OpnPric": "100", "HghPric": "110", "LwPric": "95",
            "ClsPric": "105", "TtlTradgVol": "1500",
            "TtlTrfVal": "155000", "TtlNbOfTxsExctd": "45",
        }])
        rows, audit = parse_udiff_bhavcopy(
            blob, date(2026, 12, 4), ["INE123A01010"], "https://example.invalid/file.zip"
        )
        self.assertEqual(rows, [])
        self.assertEqual(audit["status"], "stale_copy")
        self.assertEqual(audit["observed_dates"], ["2026-12-03"])

    def test_parser_drops_invalid_ohlc_and_zero_volume_rows(self):
        day = "2026-12-03"
        blob = make_udiff_zip([
            {
                "TradDt": day, "BizDt": day, "Sgmt": "CM", "Src": "NSE",
                "FinInstrmTp": "STK", "ISIN": "INE123A01010",
                "TckrSymb": "BAD", "SctySrs": "EQ",
                "OpnPric": "100", "HghPric": "90", "LwPric": "95",
                "ClsPric": "105", "TtlTradgVol": "1500",
                "TtlTrfVal": "155000", "TtlNbOfTxsExctd": "45",
            },
            {
                "TradDt": day, "BizDt": day, "Sgmt": "CM", "Src": "NSE",
                "FinInstrmTp": "STK", "ISIN": "INE123A01010",
                "TckrSymb": "ZERO", "SctySrs": "EQ",
                "OpnPric": "100", "HghPric": "110", "LwPric": "95",
                "ClsPric": "105", "TtlTradgVol": "0",
                "TtlTrfVal": "0", "TtlNbOfTxsExctd": "0",
            },
        ])
        rows, audit = parse_udiff_bhavcopy(
            blob, date(2026, 12, 3), ["INE123A01010"], "https://example.invalid/file.zip"
        )
        self.assertEqual(rows, [])
        self.assertEqual(audit["status"], "no_target_rows")

    def test_collection_uses_one_archive_file_for_all_target_isins(self):
        day1 = make_udiff_zip([{
            "TradDt": "2026-12-03", "BizDt": "2026-12-03",
            "Sgmt": "CM", "Src": "NSE", "FinInstrmTp": "STK",
            "ISIN": "INE123A01010", "TckrSymb": "ABC", "SctySrs": "EQ",
            "OpnPric": "100", "HghPric": "110", "LwPric": "95",
            "ClsPric": "105", "TtlTradgVol": "1500",
            "TtlTrfVal": "155000", "TtlNbOfTxsExctd": "45",
        }, {
            "TradDt": "2026-12-03", "BizDt": "2026-12-03",
            "Sgmt": "CM", "Src": "NSE", "FinInstrmTp": "STK",
            "ISIN": "INE123B01010", "TckrSymb": "XYZ", "SctySrs": "BE",
            "OpnPric": "50", "HghPric": "60", "LwPric": "45",
            "ClsPric": "55", "TtlTradgVol": "900",
            "TtlTrfVal": "49500", "TtlNbOfTxsExctd": "12",
        }])
        day2 = make_udiff_zip([{
            "TradDt": "2026-12-04", "BizDt": "2026-12-04",
            "Sgmt": "CM", "Src": "NSE", "FinInstrmTp": "STK",
            "ISIN": "INE123A01010", "TckrSymb": "ABC", "SctySrs": "EQ",
            "OpnPric": "105", "HghPric": "112", "LwPric": "100",
            "ClsPric": "110", "TtlTradgVol": "1800",
            "TtlTrfVal": "198000", "TtlNbOfTxsExctd": "60",
        }])
        class FakeResponse:
            def __init__(self, content):
                self.status_code = 200
                self.content = content
                self.ok = True

        class FakeSession:
            def __init__(self):
                self.headers = {}
                self.calls = []
            def get(self, url, headers=None, timeout=None):
                self.calls.append(url)
                return FakeResponse(day1 if "20261203" in url else day2)

        with tempfile.TemporaryDirectory() as tmp:
            session = FakeSession()
            manifest = collect_nse_udiff_archive(
                target_isins=["INE123A01010", "INE123B01010"],
                from_date="2026-12-03",
                to_date="2026-12-04",
                output_dir=Path(tmp),
                session=session,
                limiter=RateLimiter(min_interval=0),
            )
            self.assertEqual(len(session.calls), 2)
            self.assertEqual(manifest["rows"], 3)
            self.assertEqual(manifest["target_isins_with_rows"], 2)
            self.assertFalse(manifest["training_eligible"])
            self.assertTrue((Path(tmp) / "nse_udiff_candles.parquet").is_file())
            self.assertTrue((Path(tmp) / "manifest.json").is_file())


if __name__ == "__main__":
    unittest.main()
