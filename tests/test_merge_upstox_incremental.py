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
from merge_upstox_incremental import merge_incremental, sha256


def _write_source(root: Path, *, dates: list[str], isins: list[str], series: str | None,
                  from_date: str, to_date: str, events: list[dict] | None = None) -> None:
    candles_dir = root / "candles" / "year=2026"
    candles_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for date in dates:
        for isin in isins:
            rows.append({
                "isin": isin,
                "instrument_key": f"NSE_EQ|{isin}",
                "instrument_key_source": "current_instrument_master",
                "amfi_symbol_latest": "TEST",
                "series": series,
                "date": date,
                "source_timestamp": f"{date}T00:00:00+05:30",
                "open": 100.0,
                "high": 102.0,
                "low": 99.0,
                "close": 101.0,
                "volume": 1000,
                "open_interest": 0,
            })
    frame = pd.DataFrame(rows)
    shard = candles_dir / "part-000.parquet"
    frame.to_parquet(shard, index=False, compression="zstd")

    membership = root / "amfi_membership.parquet"
    pd.DataFrame([{
        "snapshot_id": "2026H1",
        "isin": isins[0],
        "nse_symbol": "TEST",
        "category": "Small Cap",
        "amfi_printed_rank": 1,
        "valid_from": "2026-07-06",
        "valid_to": "2026-12-31",
        "data_as_of": "2026-06-30",
    }]).to_parquet(membership, index=False, compression="zstd")
    actions = root / "corporate_actions.json"
    actions.write_text(json.dumps({
        "source": "Upstox Corporate Actions API",
        "events": events or [],
        "request_success_count": len(isins),
        "request_error_count": 0,
    }), encoding="utf-8")
    manifest = {
        "schema_version": 1,
        "provider": "Upstox",
        "rights_mode": "private_personal_use_only",
        "status": "complete_with_exclusions",
        "training_started": False,
        "training_ready": False,
        "max_instruments_test_limit": 0,
        "from_date": from_date,
        "to_date": to_date,
        "selected_isins": len(isins),
        "candle_api_error_count": 0,
        "resolved_nse_candle_coverage_pct": 100.0,
        "corporate_action_request_success_isins": len(isins),
        "corporate_action_error_count": 0,
        "corporate_action_event_rows": len(events or []),
        "candle_rows": len(frame),
        "candles_file": None,
        "candles_file_sha256": None,
        "candles_files": [{
            "path": "candles/year=2026/part-000.parquet",
            "year": 2026,
            "rows": len(frame),
            "sha256": sha256(shard),
        }],
        "candles_file_count": 1,
        "amfi_membership_file": "amfi_membership.parquet",
        "amfi_membership_file_sha256": sha256(membership),
        "corporate_actions_file": "corporate_actions.json",
        "corporate_actions_file_sha256": sha256(actions),
        "training_blockers": [],
    }
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


class UpstoxIncrementalMergeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.existing = self.root / "existing"
        self.incremental = self.root / "incremental"
        self.existing.mkdir()
        self.incremental.mkdir()
        self.isins = ["INE123A01010", "INE456B01010"]
        _write_source(
            self.existing,
            dates=["2026-12-07"],
            isins=self.isins,
            series="EQ",
            from_date="2024-11-12",
            to_date="2026-12-07",
            events=[{"isin": self.isins[0], "name": "Dividend", "amount": 1}],
        )
        _write_source(
            self.incremental,
            dates=["2026-12-08"],
            isins=self.isins,
            series="EQ",
            from_date="2026-12-08",
            to_date="2026-12-08",
            events=[{"isin": self.isins[0], "name": "Dividend", "amount": 2}],
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_appends_new_session_and_preserves_existing_history(self):
        result = merge_incremental(self.existing, self.incremental)
        manifest = json.loads((self.existing / "manifest.json").read_text(encoding="utf-8"))
        shard_info = manifest["candles_files"][0]
        shard = self.existing / shard_info["path"]
        frame = pd.read_parquet(shard)

        self.assertEqual(result["appended_candle_rows"], 2)
        self.assertEqual(result["total_candle_rows"], 4)
        self.assertEqual(manifest["from_date"], "2024-11-12")
        self.assertEqual(manifest["to_date"], "2026-12-08")
        self.assertEqual(manifest["candle_rows"], 4)
        self.assertEqual(len(frame), 4)
        self.assertEqual(set(frame["date"]), {"2026-12-07", "2026-12-08"})
        self.assertEqual(set(frame.loc[frame["date"].eq("2026-12-08"), "series"]), {"EQ"})
        self.assertEqual(sha256(shard), shard_info["sha256"])
        actions = json.loads((self.existing / "corporate_actions.json").read_text(encoding="utf-8"))
        self.assertEqual(actions["events"][0]["amount"], 2)
        self.assertEqual(manifest["incremental_refresh"]["previous_to_date"], "2026-12-07")

    def test_refuses_overlapping_range_without_mutating_existing_manifest(self):
        before = (self.existing / "manifest.json").read_bytes()
        incoming = json.loads((self.incremental / "manifest.json").read_text(encoding="utf-8"))
        incoming["from_date"] = "2026-12-07"
        (self.incremental / "manifest.json").write_text(json.dumps(incoming), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "overlaps"):
            merge_incremental(self.existing, self.incremental)
        self.assertEqual((self.existing / "manifest.json").read_bytes(), before)

    def test_refuses_legacy_existing_corpus_until_full_rebootstrap(self):
        shard = self.existing / "candles" / "year=2026" / "part-000.parquet"
        frame = pd.read_parquet(shard)
        frame["series"] = None
        frame.to_parquet(shard, index=False, compression="zstd")
        manifest = json.loads((self.existing / "manifest.json").read_text(encoding="utf-8"))
        manifest["candles_files"][0]["sha256"] = sha256(shard)
        (self.existing / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

        before = (self.existing / "manifest.json").read_bytes()
        with self.assertRaisesRegex(ValueError, "existing corpus has missing NSE series"):
            merge_incremental(self.existing, self.incremental)
        self.assertEqual((self.existing / "manifest.json").read_bytes(), before)

    def test_refuses_incremental_candles_without_series_identity(self):
        shard = self.incremental / "candles" / "year=2026" / "part-000.parquet"
        frame = pd.read_parquet(shard)
        frame["series"] = None
        frame.to_parquet(shard, index=False, compression="zstd")
        incoming = json.loads((self.incremental / "manifest.json").read_text(encoding="utf-8"))
        incoming["candles_files"][0]["sha256"] = sha256(shard)
        (self.incremental / "manifest.json").write_text(json.dumps(incoming), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "no NSE trading-series"):
            merge_incremental(self.existing, self.incremental)

    def test_refuses_incomplete_corporate_actions_without_mutating_existing_manifest(self):
        before = (self.existing / "manifest.json").read_bytes()
        incoming = json.loads((self.incremental / "manifest.json").read_text(encoding="utf-8"))
        incoming["corporate_action_request_success_isins"] = 1
        (self.incremental / "manifest.json").write_text(json.dumps(incoming), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "corporate-action response coverage"):
            merge_incremental(self.existing, self.incremental)
        self.assertEqual((self.existing / "manifest.json").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
