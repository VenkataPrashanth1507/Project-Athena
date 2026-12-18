from __future__ import annotations

import gzip
import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from probe_unmatched_history import load_recent_conclusive_rejections
from check_upstox_auth import probe_unmatched_amfi_isins
from sync_upstox_private import parse_bse_instrument_master_rows


class BseInstrumentFallbackTests(unittest.TestCase):
    def test_only_verified_bse_eq_instrument_keys_are_admitted(self):
        rows = [
            {
                "segment": "BSE_EQ", "exchange": "BSE", "instrument_type": "A",
                "isin": "INE123A01010", "instrument_key": "BSE_EQ|INE123A01010",
                "trading_symbol": "ALPHA", "name": "Alpha Limited",
            },
            {
                "segment": "NSE_EQ", "exchange": "NSE", "instrument_type": "EQ",
                "isin": "INE123A01011", "instrument_key": "NSE_EQ|INE123A01011",
                "trading_symbol": "BETA", "name": "Beta Limited",
            },
            {
                "segment": "BSE_EQ", "exchange": "BSE", "instrument_type": "INDEX",
                "isin": "INE123A01012", "instrument_key": "BSE_EQ|INE123A01012",
                "trading_symbol": "GAMMA", "name": "Gamma Future",
            },
            {
                "segment": "BSE_EQ", "exchange": "BSE", "instrument_type": "EQ",
                "isin": "INE123A01013", "instrument_key": "BSE_EQ|WRONGKEY",
                "trading_symbol": "DELTA", "name": "Delta Limited",
            },
        ]
        parsed = parse_bse_instrument_master_rows(rows, "2026-12-18")
        self.assertEqual(list(parsed), ["INE123A01010"])
        self.assertEqual(parsed["INE123A01010"]["instrument_key"], "BSE_EQ|INE123A01010")
        self.assertEqual(parsed["INE123A01010"]["segment"], "BSE_EQ")
        self.assertEqual(parsed["INE123A01010"]["exchange"], "BSE")
        self.assertEqual(parsed["INE123A01010"]["instrument_master_status"], "bse_bod_fallback")


class ProbeCacheTests(unittest.TestCase):
    def test_only_recent_definitive_invalid_instrument_errors_are_cached(self):
        now = datetime(2026, 12, 17, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        payload = {
            "status": "success",
            "generated_at": (now - timedelta(days=3)).isoformat(),
            "results": [
                {
                    "isin": "INE123A01010", "status": "http_400",
                    "provider_error_code": "UDAPI100011",
                },
                {
                    "isin": "INE123A01011", "status": "http_400",
                    "provider_error_code": "HTTP_400",
                },
                {
                    "isin": "INE123A01012", "status": "history_available",
                },
                {
                    "isin": "INE123A01013", "status": "http_429",
                    "provider_error_code": "UDAPI100011",
                },
            ],
        }
        cached = load_recent_conclusive_rejections(payload, now)
        self.assertEqual(list(cached), ["INE123A01010"])
        self.assertEqual(cached["INE123A01010"]["provider_error_code"], "UDAPI100011")

    def test_expired_or_invalid_probe_cache_is_ignored(self):
        now = datetime(2026, 12, 17, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        result = {
            "isin": "INE123A01010", "status": "http_400",
            "provider_error_code": "UDAPI100011",
        }
        expired = {
            "status": "success",
            "generated_at": (now - timedelta(days=31)).isoformat(),
            "results": [result],
        }
        failed = {
            "status": "probe_failed",
            "generated_at": now.isoformat(),
            "results": [result],
        }
        self.assertEqual(load_recent_conclusive_rejections(expired, now), {})
        self.assertEqual(load_recent_conclusive_rejections(failed, now), {})
        self.assertEqual(load_recent_conclusive_rejections({}, now), {})

    @patch("check_upstox_auth.time.sleep")
    @patch("check_upstox_auth.get_json")
    @patch("check_upstox_auth.select_probe_candidates")
    def test_cached_invalid_key_is_not_requested_again_but_new_candidate_is_probed(
        self, select_candidates, get_json, sleep
    ):
        session = Mock()
        master_response = Mock()
        master_response.content = gzip.compress(b"[]")
        master_response.raise_for_status.return_value = None
        session.get.return_value = master_response
        select_candidates.return_value = {
            "candidates": [
                ("INE123A01010", "OLDKEY"),
                ("INE123A01011", "NEWKEY"),
            ],
            "candidate_isins": 2,
            "targeted_unresolved_isins": 2,
            "unresolved_isins_without_probeable_symbol": 0,
            "unresolved_isins_now_in_current_master": 0,
        }
        get_json.return_value = (
            200,
            {"status": "success", "data": {"candles": [["2026-12-16", 1, 1, 1, 1, 10, 0]]}},
        )
        result = probe_unmatched_amfi_isins(
            session,
            "test-token",
            "2026-12-17",
            unresolved_isins={"INE123A01010", "INE123A01011"},
            cached_unsupported_results={
                "INE123A01010": {
                    "status": "http_400",
                    "provider_error_code": "UDAPI100011",
                }
            },
        )
        self.assertEqual(get_json.call_count, 1)
        self.assertEqual(result["api_requests"], 1)
        self.assertEqual(result["cached_results_reused"], 1)
        self.assertEqual(result["targeted_unresolved_isins"], 2)
        self.assertEqual(result["probed_candidates"], 2)
        self.assertEqual(result["unprobed_candidates"], 0)
        self.assertEqual(result["history_available"], 1)
        self.assertEqual(result["provider_error_code_counts"], {"UDAPI100011": 1})


if __name__ == "__main__":
    unittest.main()
