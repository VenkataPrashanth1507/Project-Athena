from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from collect_amfi_history import normalize_workbook
from build_audited_training_panel import audit_amfi_history


class AmfiHistoryNormalizationTests(unittest.TestCase):
    def test_header_discovery_and_isin_keyed_category_rows(self):
        rows = [
            ["AMFI market-cap list", None, None, None],
            ["Sr. No.", "Company name", "ISIN", "NSE Symbol", "Categorization as per SEBI Circular"],
        ]
        # The production parser requires a complete NSE Symbol, ISIN and category header.
        rows = [
            ["AMFI market-cap list", None, None, None, None],
            ["Sr. No.", "Company name", "ISIN", "NSE Symbol", "Categorization as per SEBI Circular"],
        ]
        for i in range(1001):
            category = "Large Cap" if i < 100 else "Mid Cap" if i < 250 else "Small Cap"
            rows.append([i+1, "Company "+str(i), "INE"+str(i).zfill(9), "SYM"+str(i), category])
        frame = pd.DataFrame(rows)
        snapshot = {"id":"fixture","data_as_of":"2026-06-30"}
        result = normalize_workbook(frame, snapshot)
        self.assertEqual(len(result), 1001)
        self.assertEqual(result[0]["category"], "Large Cap")
        self.assertEqual(result[100]["category"], "Mid Cap")
        self.assertEqual(result[250]["category"], "Small Cap")
        self.assertEqual(result[0]["isin"], "INE000000000")

    def test_conflicting_duplicate_isin_is_rejected(self):
        rows = [["Sr. No.","Company","ISIN","NSE Symbol","Categorization"]]
        for i in range(1000):
            rows.append([i+1,"Co","INE000000001","DUP","Large Cap" if i == 0 else "Small Cap"])
        with self.assertRaisesRegex(ValueError,"Conflicting duplicate ISIN"):
            normalize_workbook(pd.DataFrame(rows),{"id":"fixture"})

    def test_repeated_same_isin_symbol_category_is_deduplicated_and_ranks_preserved(self):
        rows = [["Sr. No.", "Company", "ISIN", "NSE Symbol", "Categorization"]]
        rows.append([1024, "DPSC LTD.", "INE360C01024", "DPSCLTD", "Small Cap"])
        rows.append([1026, "D P S C LTD", "INE360C01024", "DPSCLTD", "Small Cap"])
        for i in range(999):
            rows.append([i + 1, "Co" + str(i), "INE" + str(i).zfill(9), "SYM" + str(i), "Small Cap"])
        result = normalize_workbook(pd.DataFrame(rows), {"id": "2023H2"})
        self.assertEqual(len(result), 1000)
        dpsc = next(item for item in result if item["isin"] == "INE360C01024")
        self.assertEqual(dpsc["category"], "Small Cap")
        self.assertEqual(dpsc["nse_symbol"], "DPSCLTD")
        self.assertEqual(dpsc["amfi_printed_ranks"], [1024, 1026])
        self.assertEqual(dpsc["source_row_count"], 2)

    def test_small_or_invalid_workbook_is_rejected(self):
        frame = pd.DataFrame([["NSE Symbol","ISIN","Categorization"],["ABC","INE000000001","Small Cap"]])
        with self.assertRaisesRegex(ValueError,"fewer than 1,000"):
            normalize_workbook(frame,{"id":"fixture"})

    def test_missing_historical_snapshots_block_amfi_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "data" / "amfi_history"
            out.mkdir(parents=True)
            manifest = {
                "expected_snapshot_count": 18,
                "snapshots": [],
                "missing_snapshots": [
                    {"snapshot_id": "2017H2", "excel_url": "https://www.amfiindia.com/example.xlsx"}
                ],
            }
            (out / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            result = audit_amfi_history(root)
            self.assertFalse(result["valid"])
            self.assertEqual(result["expected_snapshots"], 18)
            self.assertEqual(result["missing_snapshots"][0], "2017H2")
            self.assertTrue(any("required snapshot missing" in error for error in result["errors"]))


if __name__ == '__main__':
    unittest.main()
