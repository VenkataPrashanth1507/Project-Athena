from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from audit_unresolved_upstox_identities import build_identity_audit


class UpstoxIdentityAuditTests(unittest.TestCase):
    def _fixture(self, root: Path):
        upstox = root / "data" / "upstox"
        normalized = root / "data" / "normalized"
        upstox.mkdir(parents=True)
        normalized.mkdir(parents=True)
        membership = pd.DataFrame([
            {"snapshot_id": "2026H1", "isin": "INE000A01011", "nse_symbol": "ALPHA",
             "category": "Small Cap", "valid_from": "2026-01-06", "valid_to": "2026-12-31"},
            {"snapshot_id": "2026H1", "isin": "INE000B01011", "nse_symbol": "BETA",
             "category": "Mid Cap", "valid_from": "2026-01-06", "valid_to": "2026-12-31"},
            {"snapshot_id": "2026H1", "isin": "INE000C01011", "nse_symbol": None,
             "category": "Small Cap", "valid_from": "2026-01-06", "valid_to": "2026-12-31"},
        ])
        membership_path = upstox / "amfi_membership.parquet"
        membership.to_parquet(membership_path, index=False)
        archive = pd.DataFrame([
            {"EXCHANGE_DATE": "2026-02-02", "SYMBOL": "ALPHA", "SERIES": "EQ"},
            {"EXCHANGE_DATE": "2026-02-03", "SYMBOL": "ALPHA", "SERIES": "EQ"},
            {"EXCHANGE_DATE": "2026-02-02", "SYMBOL": "BETA", "SERIES": "BE"},
        ])
        archive.to_parquet(normalized / "sec_bhavdata_full_2026_02.parquet", index=False)
        manifest = {
            "provider": "Upstox",
            "unresolved_selected_isin_count": 3,
            "unresolved_selected_isins": [
                "INE000A01011", "INE000B01011", "INE000C01011"
            ],
            "amfi_membership_file": "amfi_membership.parquet",
            "amfi_membership_file_sha256": hashlib.sha256(membership_path.read_bytes()).hexdigest(),
            "instrument_search_bse_only_isins": [
                {"isin": "INE000B01011", "instrument_key": "BSE_EQ|INE000B01011"}
            ],
            "suspended_instrument_matches": 1,
        }
        (upstox / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    def test_reconciles_only_exact_symbol_and_validity_window_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fixture(root)
            report = build_identity_audit(root)
            by_isin = {item["isin"]: item for item in report["results"]}
            self.assertEqual(by_isin["INE000A01011"]["identity_audit_outcome"], "nse_eq_history_observed")
            self.assertEqual(by_isin["INE000A01011"]["nse_eq_sessions_observed"], 2)
            self.assertEqual(by_isin["INE000B01011"]["identity_audit_outcome"], "nse_non_eq_history_only")
            self.assertTrue(by_isin["INE000B01011"]["upstox_bse_only_match"])
            self.assertEqual(by_isin["INE000C01011"]["identity_audit_outcome"], "no_amfi_nse_symbol_history")
            self.assertFalse(report["price_fields_read"])
            self.assertFalse(report["nse_prices_written_to_upstox_corpus"])
            self.assertTrue(Path(report["report_path"]).is_file())
            self.assertTrue(Path(report["csv_path"]).is_file())

    def test_does_not_match_a_symbol_outside_its_amfi_validity_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fixture(root)
            archive = root / "data" / "normalized" / "sec_bhavdata_full_2026_02.parquet"
            frame = pd.read_parquet(archive)
            frame.loc[frame["SYMBOL"].eq("ALPHA"), "EXCHANGE_DATE"] = [
                "2025-12-31", "2026-01-01"
            ]
            frame.to_parquet(archive, index=False)
            report = build_identity_audit(root)
            by_isin = {item["isin"]: item for item in report["results"]}
            self.assertEqual(
                by_isin["INE000A01011"]["identity_audit_outcome"],
                "amfi_symbols_not_observed_in_nse_archive",
            )

    def test_membership_hash_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fixture(root)
            membership = root / "data" / "upstox" / "amfi_membership.parquet"
            membership.write_bytes(membership.read_bytes() + b"x")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                build_identity_audit(root)


if __name__ == "__main__":
    unittest.main()
