from __future__ import annotations

import csv
import gzip
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from collect_nse_security_master import identify_columns, parse_security_master


class NseSecurityMasterTests(unittest.TestCase):
    def _gzip_csv(self, rows):
        text = io.StringIO()
        writer = csv.writer(text, lineterminator="\n")
        writer.writerows(rows)
        return gzip.compress(text.getvalue().encode("utf-8"), mtime=0)

    def test_iso_20022_style_columns_make_session_scoped_isin_crosswalk(self):
        raw = self._gzip_csv([
            ["FinInstrmId", "ISIN", "TckrSymb", "SctySrs"],
            ["10001", "INE002A01018", "RELIANCE", "EQ"],
            ["10002", "INE467B01029", "TCS", "EQ"],
        ])
        panel, meta = parse_security_master(raw, "2026-12-03")
        self.assertEqual(len(panel), 2)
        self.assertEqual(panel.iloc[0]["EXCHANGE_DATE"], "2026-12-03")
        self.assertEqual(panel.iloc[0]["SYMBOL"], "RELIANCE")
        self.assertEqual(panel.iloc[0]["SERIES"], "EQ")
        self.assertEqual(panel.iloc[0]["ISIN"], "INE002A01018")
        self.assertEqual(meta["valid_identity_rows"], 2)

    def test_duplicate_identical_security_identity_is_deduplicated(self):
        raw = self._gzip_csv([
            ["ISIN", "TckrSymb", "SctySrs"],
            ["INE002A01018", "RELIANCE", "EQ"],
            ["INE002A01018", "RELIANCE", "EQ"],
        ])
        panel, meta = parse_security_master(raw, "2026-12-03")
        self.assertEqual(len(panel), 1)
        self.assertEqual(meta["valid_identity_rows"], 1)

    def test_unknown_schema_fails_closed(self):
        raw = self._gzip_csv([
            ["Code", "Name"],
            ["10001", "RELIANCE"],
        ])
        with self.assertRaisesRegex(ValueError, "Unrecognized NSE MII header"):
            parse_security_master(raw, "2026-12-03")

    def test_conflicting_symbol_series_to_isin_mapping_is_rejected(self):
        raw = self._gzip_csv([
            ["ISIN", "TckrSymb", "SctySrs"],
            ["INE002A01018", "RELIANCE", "EQ"],
            ["INE467B01029", "RELIANCE", "EQ"],
        ])
        with self.assertRaisesRegex(ValueError, "Conflicting ISIN mapping"):
            parse_security_master(raw, "2026-12-03")


if __name__ == "__main__":
    unittest.main()
