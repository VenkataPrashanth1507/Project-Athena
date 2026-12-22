from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_upstox_private_training_panel import (
    add_forward_target, apply_point_in_time_membership, audit_actions, event_date,
    load_cash_equity_sessions, filter_to_scheduled_sessions, reconcile_isin_session_sequence,
    load_verified_action_ledger, apply_verified_action_ledger,
)
from sync_upstox_private import (
    parse_suspended_instrument_master_rows, extract_upstox_error_code,
    PROBE_CONFIRMED_HISTORY_ISINS, history_coverage_is_complete,
    is_known_unsupported_suspended, confirmed_history_isins_from_probe,
    retryable_history_isins_from_probe,
)


class UpstoxPrivatePanelTests(unittest.TestCase):
    def test_latest_candle_does_not_prove_full_historical_window_coverage(self):
        previous = {
            "first_session": "2025-06-02",
            "latest_session": "2026-12-16",
            "candle_count": 380,
        }
        self.assertFalse(history_coverage_is_complete(previous, "2024-11-12"))

    def test_explicit_full_backfill_marker_proves_requested_window(self):
        previous = {
            "first_session": "2025-06-02",
            "latest_session": "2026-12-16",
            "history_coverage_from": "2024-11-12",
            "candle_count": 380,
        }
        self.assertTrue(history_coverage_is_complete(previous, "2024-11-12"))
        self.assertFalse(history_coverage_is_complete(previous, "2024-01-01"))

    def test_existing_history_starting_before_requested_window_is_covered(self):
        previous = {
            "first_session": "2024-11-12",
            "latest_session": "2026-12-16",
            "candle_count": 506,
        }
        self.assertTrue(history_coverage_is_complete(previous, "2024-11-12"))

    def test_invalid_or_missing_history_dates_fail_closed(self):
        self.assertFalse(history_coverage_is_complete({}, "2024-11-12"))
        self.assertFalse(history_coverage_is_complete(
            {"first_session": "not-a-date"}, "2024-11-12"
        ))
    def test_only_documented_invalid_key_probe_failures_remain_skipped(self):
        retryable = retryable_history_isins_from_probe({
            "status": "success",
            "results": [
                {"isin": "INE123A01010", "status": "history_available"},
                {"isin": "INE456A01010", "status": "http_400", "provider_error_code": "UDAPI100011"},
                {"isin": "INE789A01010", "status": "http_400", "provider_error_code": "UDAPI100012"},
                {"isin": "INE987A01010", "status": "Timeout"},
            ],
        })
        self.assertEqual(
            retryable,
            {"INE123A01010", "INE789A01010", "INE987A01010"},
        )

    def test_same_run_probe_positive_results_override_prior_unsupported_codes(self):
        confirmed = confirmed_history_isins_from_probe({
            "status": "success",
            "results": [
                {"isin": "ine123a01010", "status": "history_available"},
                {"isin": "INE456A01010", "status": "http_400"},
                {"isin": "BADISIN", "status": "history_available"},
            ],
        })
        self.assertEqual(confirmed, {"INE123A01010"})
        self.assertFalse(is_known_unsupported_suspended(
            "INE123A01010", "UDAPI100011", True, confirmed
        ))
        self.assertTrue(is_known_unsupported_suspended(
            "INE456A01010", "UDAPI100011", True, confirmed
        ))
        self.assertEqual(
            confirmed_history_isins_from_probe({"status": "probe_failed", "results": []}),
            set(),
        )

    def test_probe_confirmed_history_overrides_stale_suspended_unsupported_code(self):
        confirmed_isin = "INE005I01014"
        self.assertIn(confirmed_isin, PROBE_CONFIRMED_HISTORY_ISINS)
        self.assertFalse(is_known_unsupported_suspended(
            confirmed_isin, "UDAPI100011", True
        ))
        self.assertTrue(is_known_unsupported_suspended(
            "INE008Z01020", "UDAPI100011", True
        ))
        self.assertFalse(is_known_unsupported_suspended(
            "INE008Z01020", "UDAPI100011", False
        ))
        self.assertFalse(is_known_unsupported_suspended(
            "INE008Z01020", "UDAPI100012", True
        ))

    def test_probe_confirmed_historical_isins_are_retried_after_stale_provider_rejection(self):
        self.assertEqual(len(PROBE_CONFIRMED_HISTORY_ISINS), 122)
        self.assertTrue(all(len(isin) == 12 and isin.startswith("INE") for isin in PROBE_CONFIRMED_HISTORY_ISINS))
        self.assertIn("INE005I01014", PROBE_CONFIRMED_HISTORY_ISINS)
        self.assertIn("INE626Z01029", PROBE_CONFIRMED_HISTORY_ISINS)
    def test_upstox_error_code_extraction_is_specific_and_bounded(self):
        self.assertEqual(
            extract_upstox_error_code({
                "errors": [{"errorCode": "UDAPI100011", "message": "untrusted detail"}]
            }),
            "UDAPI100011",
        )
        self.assertIsNone(extract_upstox_error_code({"errors": [{"message": "bad key"}]}))
        self.assertIsNone(extract_upstox_error_code({"errors": [{"errorCode": "x" * 100}]}))
    def test_suspended_master_admits_only_exact_nse_eq_equity_instruments(self):
        rows = [
            {
                "segment": "NSE_EQ", "exchange": "NSE", "instrument_type": "EQ",
                "isin": "INE123A01010", "instrument_key": "NSE_EQ|INE123A01010",
                "trading_symbol": "TESTEQ", "name": "Test Equity",
            },
            {
                "segment": "NSE_EQ", "exchange": "NSE", "instrument_type": "BE",
                "isin": "INE123A01011", "instrument_key": "NSE_EQ|INE123A01011",
                "trading_symbol": "TESTBE", "name": "Test BE series",
            },
            {
                "segment": "BSE_EQ", "exchange": "BSE", "instrument_type": "EQ",
                "isin": "INE123A01012", "instrument_key": "BSE_EQ|INE123A01012",
                "trading_symbol": "BSETEST", "name": "BSE Equity",
            },
            {
                "segment": "NSE_EQ", "exchange": "NSE", "instrument_type": "EQ",
                "isin": "INE123A01013", "instrument_key": "NSE_EQ|INE000000000",
                "trading_symbol": "BADKEY", "name": "Mismatched key",
            },
        ]
        parsed = parse_suspended_instrument_master_rows(rows, "2026-12-17")
        self.assertEqual(set(parsed), {"INE123A01010"})
        self.assertEqual(parsed["INE123A01010"]["instrument_type"], "EQ")
        self.assertEqual(parsed["INE123A01010"]["segment"], "NSE_EQ")
        self.assertEqual(parsed["INE123A01010"]["instrument_master_status"], "suspended_upstox_master")

    def test_calendar_is_used_only_to_build_scheduled_session_sequence(self):
        calendar = ROOT / "data" / "calendar" / "nse_cash_equity_calendar.json"
        expected = load_cash_equity_sessions(calendar, "2025-04-25", "2025-04-28")
        self.assertEqual(expected, ["2025-04-25", "2025-04-28"])
        frame = pd.DataFrame({
            "DATE": pd.to_datetime(["2025-04-25", "2025-04-26", "2025-04-28"]),
            "ISIN": ["INE123A01010"] * 3,
        })
        scheduled, audit = filter_to_scheduled_sessions(frame, expected)
        self.assertEqual(
            list(scheduled["DATE"].dt.strftime("%Y-%m-%d")),
            ["2025-04-25", "2025-04-28"],
        )
        self.assertEqual(audit["excluded_rows"], 1)
        self.assertEqual(audit["calendar_role"], "session_schedule_only")

    def test_per_isin_sequence_fails_when_a_scheduled_session_is_missing(self):
        expected = ["2026-01-05", "2026-01-06", "2026-01-07"]
        frame = pd.DataFrame({
            "ISIN": ["INE123A01010", "INE123A01010"],
            "DATE": pd.to_datetime(["2026-01-05", "2026-01-07"]),
        })
        audit = reconcile_isin_session_sequence(frame, expected)
        self.assertFalse(audit["complete"])
        self.assertEqual(audit["missing_sessions_by_isin"]["INE123A01010"], ["2026-01-06"])

    def test_per_isin_sequence_passes_when_all_scheduled_sessions_are_present(self):
        expected = ["2026-01-05", "2026-01-06", "2026-01-07"]
        frame = pd.DataFrame({
            "ISIN": ["INE123A01010"] * 3,
            "DATE": pd.to_datetime(expected),
        })
        audit = reconcile_isin_session_sequence(frame, expected)
        self.assertTrue(audit["complete"])


    def test_corporate_action_audit_preserves_raw_prices_until_semantics_verified(self):
        frame = pd.DataFrame({
            "ISIN": ["INE123A01010", "INE123A01010"],
            "SYMBOL": ["TEST", "TEST"],
            "DATE": pd.to_datetime(["2026-01-05", "2026-01-06"]),
            "OPEN": [100.0, 50.0],
            "HIGH": [105.0, 55.0],
            "LOW": [95.0, 48.0],
            "CLOSE": [100.0, 52.0],
            "PREV_CLOSE": [98.0, 100.0],
            "VOLUME": [1000.0, 2200.0],
        })
        action = {
            "isin": "INE123A01010",
            "event_name": "Stock Split",
            "effective_date": "2026-01-06",
            "ratio": "2:1",
            "raw_event": {},
            "event_details": [],
        }
        self.assertEqual(str(event_date(action).date()), "2026-01-06")
        audited, unsupported, audit = audit_actions(frame, [action])
        self.assertEqual(unsupported, set())
        self.assertEqual(audited.loc[0, "CLOSE"], 100.0)
        self.assertEqual(audited.loc[0, "VOLUME"], 1000.0)
        self.assertEqual(audit["events_within_candle_window"], 1)
        self.assertEqual(audit["ohlcv_adjustments_applied"], 0)
        self.assertFalse(audit["ratio_semantics_verified"])

    def test_verified_action_ledger_adjusts_prices_before_ex_date_and_preserves_raw_frame(self):
        frame = pd.DataFrame({
            "ISIN": ["INE123A01010"] * 3,
            "DATE": pd.to_datetime(["2026-01-05", "2026-01-06", "2026-01-07"]),
            "OPEN": [100.0, 20.0, 21.0],
            "HIGH": [105.0, 22.0, 22.0],
            "LOW": [95.0, 19.0, 20.0],
            "CLOSE": [100.0, 21.0, 21.5],
            "VOLUME": [1000.0, 5000.0, 4500.0],
        })
        frame["PREV_CLOSE"] = frame.groupby("ISIN")["CLOSE"].shift(1)
        original = frame.copy(deep=True)
        ledger = {
            "schema_version": 1,
            "coverage": {
                "status": "upstox_reconciled",
                "from_date": "2026-01-05",
                "to_date": "2026-01-07",
                "covered_isins": ["INE123A01010"],
                "source_ids": ["upstox_fundamentals_api:coverage:2026", "upstox_historical_candle_v3:coverage:2026"],
            },
            "events": [{
                "isin": "INE123A01010", "ex_date": "2026-01-06",
                "event_type": "split", "source_status": "upstox_reconciled",
                "source_ids": ["upstox_fundamentals_api:event:123", "upstox_historical_candle_v3:exdate:123"],
                "ratio_semantics": "normalized_old_to_new",
                "old_shares": 1, "new_shares": 5,
            }],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "verified_corporate_actions.json"
            path.write_text(json.dumps(ledger), encoding="utf-8")
            events, audit = load_verified_action_ledger(path, frame)
        self.assertTrue(audit["coverage_verified"])
        adjusted, result = apply_verified_action_ledger(frame, events, audit["coverage_verified"])
        self.assertTrue(result["coverage_verified"])
        self.assertTrue(result["raw_frame_unchanged"])
        self.assertTrue(frame.equals(original))
        self.assertAlmostEqual(adjusted.loc[0, "CLOSE"], 20.0)
        self.assertAlmostEqual(adjusted.loc[0, "VOLUME"], 5000.0)
        self.assertAlmostEqual(adjusted.loc[1, "CLOSE"], 21.0)
        self.assertTrue(adjusted["CORPORATE_ACTION_ADJUSTED"].all())

    def test_verified_action_ledger_fails_closed_without_both_upstox_evidence_channels(self):
        frame = pd.DataFrame({
            "ISIN": ["INE123A01010", "INE123A01010"],
            "DATE": pd.to_datetime(["2026-01-05", "2026-01-06"]),
            "OPEN": [100.0, 50.0], "HIGH": [105.0, 55.0],
            "LOW": [95.0, 48.0], "CLOSE": [100.0, 52.0],
            "VOLUME": [1000.0, 2200.0],
        })
        frame["PREV_CLOSE"] = frame.groupby("ISIN")["CLOSE"].shift(1)
        ledger = {
            "schema_version": 1,
            "coverage": {
                "status": "upstox_reconciled",
                "from_date": "2026-01-05", "to_date": "2026-01-06",
                "covered_isins": ["INE123A01010"],
                "source_ids": ["upstox_fundamentals_api:coverage:only"],
            },
            "events": [],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "verified_corporate_actions.json"
            path.write_text(json.dumps(ledger), encoding="utf-8")
            events, audit = load_verified_action_ledger(path, frame)
        self.assertFalse(audit["coverage_verified"])
        adjusted, result = apply_verified_action_ledger(frame, events, audit["coverage_verified"])
        self.assertFalse(result["coverage_verified"])
        self.assertFalse(adjusted["CORPORATE_ACTION_ADJUSTED"].any())
        self.assertEqual(adjusted.loc[0, "CLOSE"], 100.0)

    def test_point_in_time_join_admits_small_mid_and_rejects_large_cap(self):
        frame = pd.DataFrame({
            "ISIN": ["INE123A01010", "INE123A01010"],
            "DATE": pd.to_datetime(["2026-01-05", "2026-01-07"]),
            "SYMBOL": ["OLD", "OLD"],
        })
        instruments = {
            "INE123A01010": {
                "pit_membership": [
                    {
                        "valid_from": "2026-01-01", "valid_to": "2026-01-06",
                        "category": "Small Cap", "nse_symbol": "SMALL",
                    },
                    {
                        "valid_from": "2026-01-07", "valid_to": "2026-01-31",
                        "category": "Large Cap", "nse_symbol": "LARGE",
                    },
                ]
            }
        }
        joined = apply_point_in_time_membership(frame, instruments)
        self.assertTrue(bool(joined.loc[0, "PIT_ELIGIBLE"]))
        self.assertEqual(joined.loc[0, "MARKET_CAP_CLASS"], "Small Cap")
        self.assertEqual(joined.loc[0, "SYMBOL"], "SMALL")
        self.assertFalse(bool(joined.loc[1, "PIT_ELIGIBLE"]))
        self.assertEqual(joined.loc[1, "MARKET_CAP_CLASS"], "Unverified")

    def test_forward_labels_block_when_intermediate_scheduled_session_is_missing(self):
        frame = pd.DataFrame({
            "ISIN": ["INE123A01010"] * 2,
            "DATE": pd.to_datetime(["2026-01-05", "2026-01-07"]),
            "OPEN": [10.0, 12.0],
            "CLOSE": [10.5, 13.0],
        })
        labelled = add_forward_target(frame, ["2026-01-05", "2026-01-06", "2026-01-07"])
        self.assertTrue(pd.isna(labelled.loc[0, "FWD1_CLOSE_TO_CLOSE"]))
        self.assertTrue(pd.isna(labelled.loc[0, "FWD1_OPEN_TO_CLOSE"]))
        self.assertTrue(pd.isna(labelled.loc[0, "FWD1_OPEN_GAP"]))

    def test_forward_target_uses_immediately_next_exchange_session_before_pit_filter(self):
        frame = pd.DataFrame({
            "ISIN": ["INE123A01010"] * 3,
            "DATE": pd.to_datetime(["2026-01-05", "2026-01-06", "2026-01-07"]),
            "OPEN": [10.0, 11.0, 12.0],
            "CLOSE": [10.5, 12.0, 13.0],
            "PIT_ELIGIBLE": [True, False, True],
        })
        labelled = add_forward_target(frame, ["2026-01-05", "2026-01-06", "2026-01-07"])
        expected_gainer = 12.0 / 10.5 - 1.0
        expected_entry = 12.0 / 11.0 - 1.0
        expected_gap = 11.0 / 10.5 - 1.0
        self.assertAlmostEqual(labelled.loc[0, "FWD1_CLOSE_TO_CLOSE"], expected_gainer)
        self.assertAlmostEqual(labelled.loc[0, "FWD1_OPEN_TO_CLOSE"], expected_entry)
        self.assertAlmostEqual(labelled.loc[0, "FWD1_OPEN_GAP"], expected_gap)
        self.assertTrue(pd.isna(labelled.loc[2, "FWD1_CLOSE_TO_CLOSE"]))
        self.assertTrue(pd.isna(labelled.loc[2, "FWD1_OPEN_TO_CLOSE"]))
        self.assertTrue(pd.isna(labelled.loc[2, "FWD1_OPEN_GAP"]))


if __name__ == "__main__":
    unittest.main()
