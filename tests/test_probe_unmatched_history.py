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
from sync_upstox_private import (
    parse_suspended_instrument_master_rows,
    restore_successor_candidates,
    successor_history_covers_pit_membership,
)


class SuccessorHistoryCoverageTests(unittest.TestCase):
    def test_later_universe_entry_accepts_successor_history_before_first_membership(self):
        memberships = [
            {"valid_from": "2026-01-06", "valid_to": "2026-06-30"},
            {"valid_from": "2026-07-06", "valid_to": "2026-12-31"},
        ]
        self.assertTrue(successor_history_covers_pit_membership(
            "2025-09-03", memberships, "2024-11-12", "2026-12-18"
        ))

    def test_successor_starting_after_required_membership_remains_unresolved(self):
        memberships = [
            {"valid_from": "2024-07-06", "valid_to": "2024-12-31"},
            {"valid_from": "2025-01-06", "valid_to": "2025-06-30"},
            {"valid_from": "2025-07-06", "valid_to": "2025-12-31"},
        ]
        self.assertFalse(successor_history_covers_pit_membership(
            "2025-09-04", memberships, "2024-11-12", "2026-12-18"
        ))

    def test_memberships_ending_before_corpus_window_do_not_set_required_start(self):
        memberships = [
            {"valid_from": "2024-01-01", "valid_to": "2024-10-31"},
            {"valid_from": "2026-07-06", "valid_to": "2026-12-31"},
        ]
        self.assertTrue(successor_history_covers_pit_membership(
            "2025-01-09", memberships, "2024-11-12", "2026-12-18"
        ))

    def test_invalid_or_non_intersecting_memberships_fail_closed(self):
        self.assertFalse(successor_history_covers_pit_membership(
            "2026-01-01", [{"valid_from": "bad", "valid_to": "2026-12-31"}],
            "2024-11-12", "2026-12-18"
        ))
        self.assertFalse(successor_history_covers_pit_membership(
            "2026-01-01", [{"valid_from": "2024-01-01", "valid_to": "2024-10-31"}],
            "2024-11-12", "2026-12-18"
        ))


class PersistedSuccessorRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.old_isin = "INE123A01010"
        self.new_isin = "INE123A01028"
        self.pit = {
            self.old_isin: [
                {"valid_from": "2024-07-06", "valid_to": "2024-12-31", "nse_symbol": "ALPHA"},
                {"valid_from": "2025-01-06", "valid_to": "2025-06-30", "nse_symbol": "ALPHA"},
            ]
        }
        self.sync_state = {
            self.new_isin: {
                "first_session": "2024-11-12",
                "candle_count": 250,
                "instrument_key": "NSE_EQ|" + self.new_isin,
                "trading_symbol": "ALPHA",
                "instrument_name": "Alpha Limited",
                "segment": "NSE_EQ",
                "instrument_type": "EQ",
                "exchange": "NSE",
            }
        }

    def test_restores_prior_verified_map_from_persisted_corpus_metadata(self):
        restored = restore_successor_candidates(
            {self.old_isin: self.new_isin}, self.sync_state, {}, {},
            self.pit, "2024-11-12", "2026-12-18"
        )
        self.assertEqual(len(restored), 1)
        self.assertEqual(restored[0]["old_isin"], self.old_isin)
        self.assertEqual(restored[0]["isin"], self.new_isin)
        self.assertEqual(restored[0]["source"], "persisted_verified_successor_crosswalk")

    def test_revalidates_pit_start_before_restoring_old_map(self):
        self.sync_state[self.new_isin]["first_session"] = "2025-03-01"
        restored = restore_successor_candidates(
            {self.old_isin: self.new_isin}, self.sync_state, {}, {},
            self.pit, "2024-11-12", "2026-12-18"
        )
        self.assertEqual(restored, [])

    def test_rejects_non_nse_or_non_eq_persisted_instrument(self):
        self.sync_state[self.new_isin]["exchange"] = "BSE"
        restored = restore_successor_candidates(
            {self.old_isin: self.new_isin}, self.sync_state, {}, {},
            self.pit, "2024-11-12", "2026-12-18"
        )
        self.assertEqual(restored, [])

    def test_current_master_metadata_can_refresh_persisted_instrument(self):
        self.sync_state[self.new_isin].pop("trading_symbol")
        current = {
            self.new_isin: {
                "instrument_key": "NSE_EQ|" + self.new_isin,
                "trading_symbol": "ALPHA",
                "instrument_name": "Alpha Limited",
                "segment": "NSE_EQ",
                "instrument_type": "EQ",
                "exchange": "NSE",
            }
        }
        restored = restore_successor_candidates(
            {self.old_isin: self.new_isin}, self.sync_state, current, {},
            self.pit, "2024-11-12", "2026-12-18"
        )
        self.assertEqual(len(restored), 1)


class NseSuspendedInstrumentTests(unittest.TestCase):
    def test_only_exact_nse_eq_keys_are_admitted(self):
        rows = [
            {
                "segment": "NSE_EQ", "exchange": "NSE", "instrument_type": "EQ",
                "isin": "INE123A01010", "instrument_key": "NSE_EQ|INE123A01010",
                "trading_symbol": "ALPHA", "name": "Alpha Limited",
            },
            {
                "segment": "BSE_EQ", "exchange": "BSE", "instrument_type": "A",
                "isin": "INE123A01011", "instrument_key": "BSE_EQ|INE123A01011",
                "trading_symbol": "BETA", "name": "Beta Limited",
            },
            {
                "segment": "NSE_EQ", "exchange": "NSE", "instrument_type": "NCD",
                "isin": "INE123A01012", "instrument_key": "NSE_EQ|INE123A01012",
                "trading_symbol": "GAMMA", "name": "Gamma Debt",
            },
            {
                "segment": "NSE_EQ", "exchange": "NSE", "instrument_type": "EQ",
                "isin": "INE123A01013", "instrument_key": "NSE_EQ|WRONGKEY",
                "trading_symbol": "DELTA", "name": "Delta Limited",
            },
        ]
        parsed = parse_suspended_instrument_master_rows(rows, "2026-12-18")
        self.assertEqual(list(parsed), ["INE123A01010"])
        self.assertEqual(parsed["INE123A01010"]["instrument_key"], "NSE_EQ|INE123A01010")
        self.assertEqual(parsed["INE123A01010"]["segment"], "NSE_EQ")
        self.assertEqual(parsed["INE123A01010"]["exchange"], "NSE")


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
