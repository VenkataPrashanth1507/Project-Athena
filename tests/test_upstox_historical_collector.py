from __future__ import annotations

import ast
import gzip
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from upstox_historical_collector import (
    RateLimiter,
    load_amfi_universe,
    load_nse_equity_instrument_master,
    load_upstox_suspended_nse_equity_instrument_master,
    choose_nse_instrument_key,
    calculate_collection_coverage_metrics,
    parse_corporate_actions,
    parse_daily_candles,
    parse_equity_instrument_search,
    resolve_equity_instrument,
    select_instruments_for_collection,
    validate_range,
    write_candle_dataset,
)


class UpstoxHistoricalCollectorTests(unittest.TestCase):
    def test_collection_coverage_distinguishes_selected_and_resolved_universes(self):
        metrics = calculate_collection_coverage_metrics(
            candle_success=2429,
            selected_isins=2618,
            nse_candle_targets=2429,
        )
        self.assertEqual(metrics["candle_coverage_pct"], 92.781)
        self.assertEqual(metrics["resolved_nse_candle_coverage_pct"], 100.0)

        partial = calculate_collection_coverage_metrics(
            candle_success=100,
            selected_isins=120,
            nse_candle_targets=110,
        )
        self.assertEqual(partial["candle_coverage_pct"], 83.333)
        self.assertEqual(partial["resolved_nse_candle_coverage_pct"], 90.909)

    def test_collection_coverage_rejects_impossible_counts(self):
        with self.assertRaisesRegex(ValueError, "empty selected universe"):
            calculate_collection_coverage_metrics(0, 0, 0)
        with self.assertRaisesRegex(ValueError, "cannot exceed selected"):
            calculate_collection_coverage_metrics(1, 10, 11)
        with self.assertRaisesRegex(ValueError, "cannot exceed resolved"):
            calculate_collection_coverage_metrics(11, 20, 10)
        with self.assertRaisesRegex(ValueError, "non-negative"):
            calculate_collection_coverage_metrics(-1, 20, 10)

    def test_collector_manifest_has_no_duplicate_top_level_fields(self):
        source = (ROOT / "scripts" / "upstox_historical_collector.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        manifest_dicts = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Dict):
                continue
            if not any(isinstance(target, ast.Name) and target.id == "manifest" for target in node.targets):
                continue
            keys = [
                key.value for key in node.value.keys
                if isinstance(key, ast.Constant) and isinstance(key.value, str)
            ]
            required = {
                "candle_coverage_pct", "resolved_nse_candle_coverage_pct",
                "training_blockers", "training_limitations",
            }
            if required.issubset(set(keys)):
                manifest_dicts.append(keys)
        self.assertEqual(len(manifest_dicts), 1)
        keys = manifest_dicts[0]
        self.assertEqual(len(keys), len(set(keys)), "manifest dict contains duplicate keys")

    def test_date_range_is_validated_and_limited_to_one_decade(self):
        self.assertEqual(validate_range("2024-11-12", "2026-12-03"), (date(2024, 11, 12), date(2026, 12, 3)))
        with self.assertRaises(ValueError):
            validate_range("2026-01-01", "2025-01-01")
        with self.assertRaises(ValueError):
            validate_range("2000-01-01", "2026-01-01")

    def test_amfi_loader_preserves_pit_windows_and_only_requests_small_mid_union(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "data" / "amfi_history"
            folder.mkdir(parents=True)
            snapshot = {
                "snapshot_id": "2026H1",
                "data_as_of": "2026-06-30",
                "valid_from_conservative": "2026-07-06",
                "valid_to": "2026-12-31",
                "sha256": "test-sha",
            }
            manifest = {"source": "AMFI", "policy": "six-day delay", "snapshots": [snapshot]}
            (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            payload = {
                "snapshot_id": "2026H1",
                "sha256": "test-sha",
                "rows": [
                    {"isin": "INE123A01010", "nse_symbol": "SMALL", "category": "Small Cap", "amfi_printed_rank": 251},
                    {"isin": "INE123B01010", "nse_symbol": "MID", "category": "Mid Cap", "amfi_printed_rank": 101},
                    {"isin": "INE123C01010", "nse_symbol": "LARGE", "category": "Large Cap", "amfi_printed_rank": 1},
                ],
            }
            (folder / "2026H1.json").write_text(json.dumps(payload), encoding="utf-8")
            universe, members, metadata = load_amfi_universe(root)
            self.assertEqual({row["isin"] for row in universe}, {"INE123A01010", "INE123B01010"})
            self.assertEqual(len(members), 3)
            self.assertEqual(metadata["eligible_unique_isins"], 2)
            self.assertEqual(universe[0]["amfi_symbol_latest"], "MID" if universe[0]["isin"] == "INE123B01010" else "SMALL")
            self.assertEqual({row["latest_snapshot_id"] for row in universe}, {"2026H1"})
            self.assertEqual(members[0]["valid_from"], "2026-07-06")
            self.assertTrue(all(row["nse_symbol_ever_observed"] for row in universe))
            self.assertTrue(all(row["nse_symbol_last_seen"] for row in universe))
            self.assertEqual(metadata["eligible_isins_with_nse_symbol_history"], 2)


    def test_suspended_master_loader_keeps_only_exact_nse_equity_keys(self):
        rows = [
            {"segment": "NSE_EQ", "exchange": "NSE", "isin": "INE123A01010",
             "instrument_key": "NSE_EQ|INE123A01010", "trading_symbol": "SUSP1",
             "name": "Suspended One", "instrument_type": "BE"},
            {"segment": "BSE_EQ", "exchange": "BSE", "isin": "INE123B01010",
             "instrument_key": "BSE_EQ|INE123B01010", "trading_symbol": "BSESUSP"},
            {"segment": "NSE_FO", "exchange": "NSE", "isin": "INE123C01010",
             "instrument_key": "NSE_EQ|INE123C01010", "trading_symbol": "FUT"},
            {"segment": "NSE_EQ", "exchange": "NSE", "isin": "INE123D01010",
             "instrument_key": "BSE_EQ|INE123D01010", "trading_symbol": "BADKEY"},
            {"segment": "NSE_EQ", "exchange": "NSE", "isin": "INE123E01010",
             "instrument_key": "NSE_EQ|INE123E01010", "trading_symbol": "DUP1"},
            {"segment": "NSE_EQ", "exchange": "NSE", "isin": "INE123E01010",
             "instrument_key": "NSE_EQ|OTHERKEY", "trading_symbol": "DUP2"},
        ]

        class FakeResponse:
            content = gzip.compress(json.dumps(rows).encode("utf-8"))

            def raise_for_status(self):
                return None

        class FakeSession:
            def get(self, url, timeout=None):
                self.url = url
                return FakeResponse()

        session = FakeSession()
        instruments, digest, ambiguous = load_upstox_suspended_nse_equity_instrument_master(session)
        self.assertIn("suspended-instrument.json.gz", session.url)
        self.assertEqual(ambiguous, 1)
        self.assertTrue(digest)
        self.assertEqual(
            sorted(instruments),
            ["INE123A01010"],
        )
        self.assertEqual(instruments["INE123A01010"]["instrument_key"], "NSE_EQ|INE123A01010")

    def test_suspended_key_is_audit_only_and_never_used_for_upstox_v3(self):
        current = {"INE123A01010": {"instrument_key": "NSE_EQ|CURRENT"}}
        suspended = {
            "INE123A01010": {"instrument_key": "NSE_EQ|SUSPENDED"},
            "INE123B01010": {"instrument_key": "NSE_EQ|HISTORICAL"},
        }
        self.assertEqual(
            choose_nse_instrument_key("INE123A01010", current, suspended),
            ("NSE_EQ|CURRENT", "current_instrument_master"),
        )
        self.assertEqual(
            choose_nse_instrument_key("INE123B01010", current, suspended),
            (None, "suspended_instrument_master_audit_only"),
        )
        self.assertEqual(
            choose_nse_instrument_key("INE123C01010", current, suspended),
            (None, None),
        )

    def test_sample_selector_uses_only_current_master_mapped_isins(self):
        universe = [
            {"isin": "INE001F01019", "amfi_symbol_latest": None},
            {"isin": "INE001O01029", "amfi_symbol_latest": None},
            {"isin": "INE123A01010", "amfi_symbol_latest": "ACTIVE1"},
            {"isin": "INE123B01010", "amfi_symbol_latest": "ACTIVE2"},
            {"isin": "INE123C01010", "amfi_symbol_latest": "ACTIVE3"},
        ]
        instruments = {
            "INE123A01010": {"instrument_key": "NSE_EQ|INE123A01010"},
            "INE123B01010": {"instrument_key": "NSE_EQ|INE123B01010"},
            "INE123C01010": {"instrument_key": "NSE_EQ|INE123C01010"},
        }
        selected = select_instruments_for_collection(universe, instruments, 2)
        self.assertEqual(
            [row["isin"] for row in selected],
            ["INE123A01010", "INE123B01010"],
        )

    def test_unmapped_sample_selector_excludes_bse_only_and_historic_blank_symbols(self):
        universe = [
            {"isin": "INE001F01019", "amfi_symbol_latest": None, "nse_symbol_ever_observed": False},
            {"isin": "INE123A01010", "amfi_symbol_latest": "ACTIVE1", "nse_symbol_ever_observed": True},
            {"isin": "INE001O01029", "amfi_symbol_latest": None, "nse_symbol_ever_observed": False},
            {"isin": "INE999A01010", "amfi_symbol_latest": None, "nse_symbol_ever_observed": True},
            {"isin": "INE888A01010", "amfi_symbol_latest": "CURRENTNSE", "nse_symbol_ever_observed": True, "latest_snapshot_id": "2026H1"},
            {"isin": "INE777A01010", "amfi_symbol_latest": "CURRENTNSE2", "nse_symbol_ever_observed": True, "latest_snapshot_id": "2026H1"},
        ]
        instruments = {"INE123A01010": {"instrument_key": "NSE_EQ|INE123A01010"}}
        selected = select_instruments_for_collection(universe, instruments, 2, include_unmapped_sample=True)
        self.assertEqual(
            [row["isin"] for row in selected],
            ["INE888A01010", "INE777A01010"],
        )


    def test_unmapped_sample_fills_current_nse_candidates_before_historical_only(self):
        universe = [
            {"isin": "INE001A01010", "amfi_symbol_latest": None,
             "latest_snapshot_id": "2026H1", "nse_symbol_ever_observed": True,
             "nse_symbol_last_seen_snapshot_id": "2024H1"},
            {"isin": "INE002A01010", "amfi_symbol_latest": "CURRENT",
             "latest_snapshot_id": "2026H1", "nse_symbol_ever_observed": True,
             "nse_symbol_last_seen_snapshot_id": "2026H1"},
            {"isin": "INE003A01010", "amfi_symbol_latest": None,
             "latest_snapshot_id": "2026H1", "nse_symbol_ever_observed": True,
             "nse_symbol_last_seen_snapshot_id": "2025H2"},
        ]
        selected = select_instruments_for_collection(
            universe, {}, 3, include_unmapped_sample=True
        )
        self.assertEqual(
            [row["isin"] for row in selected],
            ["INE002A01010", "INE003A01010", "INE001A01010"],
        )

    def test_unmapped_sample_prioritizes_latest_amfi_snapshot(self):
        universe = [
            {"isin": "INE001A01010", "amfi_symbol_latest": "OLD1", "latest_snapshot_id": "2024H1", "nse_symbol_ever_observed": True},
            {"isin": "INE002A01010", "amfi_symbol_latest": "NEW1", "latest_snapshot_id": "2026H1", "nse_symbol_ever_observed": True},
            {"isin": "INE003A01010", "amfi_symbol_latest": "OLD2", "latest_snapshot_id": "2025H1", "nse_symbol_ever_observed": True},
        ]
        selected = select_instruments_for_collection(
            universe, {}, 2, include_unmapped_sample=True
        )
        self.assertEqual(
            [row["isin"] for row in selected],
            ["INE002A01010", "INE003A01010"],
        )

    def test_candle_rows_record_instrument_key_provenance(self):
        payload = {"data": {"candles": [
            ["2026-12-03T00:00:00+05:30", 100, 110, 95, 105, 12345, 0],
        ]}}
        rows = parse_daily_candles(
            payload, isin="INE123A01010", instrument_key="NSE_EQ|INE123A01010",
            amfi_symbol_latest="ABC", from_date="2026-12-01", to_date="2026-12-03",
            instrument_key_source="instrument_search_api", series="BE",
        )
        self.assertEqual(rows[0]["instrument_key_source"], "instrument_search_api")
        self.assertEqual(rows[0]["series"], "BE")


    def test_instrument_search_requires_exact_nse_equity_identity(self):
        isin = "INE123A01010"
        payload = {"data": [
            {"isin": isin, "exchange": "BSE", "segment": "BSE_EQ",
             "instrument_type": "EQ", "instrument_key": "BSE_EQ|123"},
            {"isin": "INE999A01010", "exchange": "NSE", "segment": "NSE_EQ",
             "instrument_type": "EQ", "instrument_key": "NSE_EQ|WRONG"},
            {"isin": isin, "exchange": "NSE", "segment": "NSE_FO",
             "instrument_type": "FUT", "instrument_key": "NSE_FO|456"},
            {"isin": isin, "exchange": "NSE", "segment": "NSE_EQ",
             "instrument_type": "EQ", "instrument_key": "NSE_EQ|REALKEY"},
        ]}
        match, error = parse_equity_instrument_search(payload, isin)
        self.assertIsNone(error)
        self.assertEqual(match["instrument_key"], "NSE_EQ|REALKEY")



    def test_instrument_master_preserves_exact_nse_trading_series(self):
        rows = [
            {
                "segment": "NSE_EQ",
                "instrument_type": "BE",
                "isin": "INE123A01010",
                "instrument_key": "NSE_EQ|INE123A01010",
                "trading_symbol": "SERIESBE",
                "name": "Example Limited BE",
            },
            {
                "segment": "NSE_EQ",
                "instrument_type": "EQ",
                "isin": "INE456B01010",
                "instrument_key": "NSE_EQ|INE456B01010",
                "trading_symbol": "SERIESEQ",
                "name": "Example Limited EQ",
            },
        ]

        class FakeResponse:
            content = gzip.compress(json.dumps(rows).encode("utf-8"))

            def raise_for_status(self):
                return None

        class FakeSession:
            def get(self, url, timeout=None):
                return FakeResponse()

        instruments, _digest, ambiguous = load_nse_equity_instrument_master(FakeSession())
        self.assertEqual(ambiguous, 0)
        self.assertEqual(
            instruments["INE123A01010"]["instrument_key"],
            "NSE_EQ|INE123A01010",
        )
        self.assertEqual(instruments["INE123A01010"]["instrument_type"], "BE")
        self.assertEqual(instruments["INE456B01010"]["instrument_type"], "EQ")

    def test_instrument_master_rejects_missing_nse_trading_series(self):
        rows = [{
            "segment": "NSE_EQ",
            "isin": "INE123A01010",
            "instrument_key": "NSE_EQ|INE123A01010",
            "trading_symbol": "NO_SERIES",
            "name": "Missing Series Limited",
        }]

        class FakeResponse:
            content = gzip.compress(json.dumps(rows).encode("utf-8"))

            def raise_for_status(self):
                return None

        class FakeSession:
            def get(self, url, timeout=None):
                return FakeResponse()

        with self.assertRaisesRegex(ValueError, "missing instrument_type"):
            load_nse_equity_instrument_master(FakeSession())


    def test_instrument_search_accepts_nse_equity_series_other_than_eq(self):
        isin = "INE123A01010"
        payload = {"data": [{
            "isin": isin, "exchange": "NSE", "segment": "NSE_EQ",
            "instrument_type": "BE", "instrument_key": "NSE_EQ|INE123A01010",
        }]}
        match, error = parse_equity_instrument_search(payload, isin)
        self.assertIsNone(error)
        self.assertEqual(match["resolved_exchange"], "NSE")
        self.assertEqual(match["instrument_type"], "BE")

    def test_instrument_search_classifies_bse_only_without_using_it_for_nse(self):
        isin = "INE123A01010"
        payload = {"data": [{
            "isin": isin, "exchange": "BSE", "segment": "BSE_EQ",
            "instrument_type": "A", "instrument_key": "BSE_EQ|12345",
            "trading_symbol": "BSEONLY",
        }]}
        match, error = parse_equity_instrument_search(payload, isin)
        self.assertIsNone(error)
        self.assertEqual(match["resolved_exchange"], "BSE")
        self.assertEqual(match["instrument_key"], "BSE_EQ|12345")

    def test_instrument_search_rejects_missing_and_ambiguous_matches(self):
        isin = "INE123A01010"
        missing, missing_error = parse_equity_instrument_search(
            {"data": [{"isin": "INE999A01010", "exchange": "NSE",
                       "segment": "NSE_EQ", "instrument_type": "EQ",
                       "instrument_key": "NSE_EQ|OTHER"}]},
            isin,
        )
        self.assertIsNone(missing)
        self.assertEqual(missing_error, "instrument_search_no_exact_nse_or_bse_equity_match")

        rows = [
            {"isin": isin, "exchange": "NSE", "segment": "NSE_EQ",
             "instrument_type": "EQ", "instrument_key": "NSE_EQ|KEY1"},
            {"isin": isin, "exchange": "NSE", "segment": "NSE_EQ",
             "instrument_type": "EQ", "instrument_key": "NSE_EQ|KEY2"},
        ]
        ambiguous, ambiguous_error = parse_equity_instrument_search({"data": rows}, isin)
        self.assertIsNone(ambiguous)
        self.assertEqual(ambiguous_error, "instrument_search_ambiguous_exact_nse_equity_matches")

    def test_instrument_search_calls_isin_query_with_nse_equity_filters(self):
        isin = "INE123A01010"

        class FakeResponse:
            status_code = 200
            ok = True
            headers = {}
            text = ""

            def json(self):
                return {"status": "success", "data": [{
                    "isin": isin, "exchange": "NSE", "segment": "NSE_EQ",
                    "instrument_type": "EQ", "instrument_key": "NSE_EQ|RESOLVED",
                }]}

        class FakeSession:
            def __init__(self):
                self.headers = {}
                self.url = None

            def get(self, url, headers=None, timeout=None):
                self.url = url
                return FakeResponse()

        session = FakeSession()
        match, error = resolve_equity_instrument(
            session, isin, "test-token", RateLimiter(min_interval=0)
        )
        self.assertIsNone(error)
        self.assertEqual(match["instrument_key"], "NSE_EQ|RESOLVED")
        self.assertIn("query=INE123A01010", session.url)
        self.assertIn("exchanges=NSE%2CBSE", session.url)
        self.assertIn("segments=EQ", session.url)


    def test_instrument_search_falls_back_to_amfi_nse_symbol_but_rechecks_isin(self):
        isin = "INE123A01010"
        responses = [
            {"status": "success", "data": [{
                "isin": isin, "exchange": "BSE", "segment": "BSE_EQ",
                "instrument_type": "A", "instrument_key": "BSE_EQ|12345",
            }]},
            {"status": "success", "data": [
                {"isin": "INE999A01010", "exchange": "NSE", "segment": "NSE_EQ",
                 "instrument_type": "EQ", "instrument_key": "NSE_EQ|WRONG"},
                {"isin": isin, "exchange": "NSE", "segment": "NSE_EQ",
                 "instrument_type": "BE", "instrument_key": "NSE_EQ|RIGHT"},
            ]},
        ]

        class FakeResponse:
            status_code = 200
            ok = True
            headers = {}
            text = ""

            def __init__(self, payload):
                self.payload = payload

            def json(self):
                return self.payload

        class FakeSession:
            def __init__(self):
                self.headers = {}
                self.urls = []
                self.responses = list(responses)

            def get(self, url, headers=None, timeout=None):
                self.urls.append(url)
                return FakeResponse(self.responses.pop(0))

        session = FakeSession()
        match, error = resolve_equity_instrument(
            session, isin, "test-token", RateLimiter(min_interval=0),
            nse_symbol="VALIDNSE",
        )
        self.assertIsNone(error)
        self.assertEqual(match["instrument_key"], "NSE_EQ|RIGHT")
        self.assertEqual(match["resolution_method"], "exact_isin_verified_nse_symbol_search")
        self.assertIn("query=INE123A01010", session.urls[0])
        self.assertIn("exchanges=NSE%2CBSE", session.urls[0])
        self.assertIn("query=VALIDNSE", session.urls[1])
        self.assertIn("exchanges=NSE", session.urls[1])

    def test_instrument_search_symbol_fallback_does_not_accept_another_isin(self):
        isin = "INE123A01010"
        responses = [
            {"status": "success", "data": []},
            {"status": "success", "data": [{
                "isin": "INE999A01010", "exchange": "NSE", "segment": "NSE_EQ",
                "instrument_type": "EQ", "instrument_key": "NSE_EQ|WRONG",
            }]},
        ]

        class FakeResponse:
            status_code = 200
            ok = True
            headers = {}
            text = ""

            def __init__(self, payload):
                self.payload = payload

            def json(self):
                return self.payload

        class FakeSession:
            def __init__(self):
                self.headers = {}
                self.responses = list(responses)

            def get(self, url, headers=None, timeout=None):
                return FakeResponse(self.responses.pop(0))

        match, error = resolve_equity_instrument(
            FakeSession(), isin, "test-token", RateLimiter(min_interval=0),
            nse_symbol="SIMILAR",
        )
        self.assertIsNone(match)
        self.assertEqual(error, "instrument_search_no_exact_nse_or_bse_equity_match")

    def test_sample_selector_fails_instead_of_silently_returning_too_few_isins(self):
        universe = [
            {"isin": "INE123A01010", "amfi_symbol_latest": "ACTIVE1"},
            {"isin": "INE123B01010", "amfi_symbol_latest": "ACTIVE2"},
        ]
        instruments = {
            "INE123A01010": {"instrument_key": "NSE_EQ|INE123A01010"},
        }
        with self.assertRaisesRegex(ValueError, "only 1"):
            select_instruments_for_collection(universe, instruments, 2)

    def test_full_selector_keeps_historical_nse_candidates_and_excludes_non_nse_amfi_rows(self):
        universe = [
            {"isin": "INE001F01019", "amfi_symbol_latest": None, "nse_symbol_ever_observed": False},
            {"isin": "INE123A01010", "amfi_symbol_latest": "ACTIVE1", "nse_symbol_ever_observed": True},
            {"isin": "INE123B01010", "amfi_symbol_latest": None, "nse_symbol_ever_observed": True},
            {"isin": "INE123C01010", "amfi_symbol_latest": None, "nse_symbol_ever_observed": False},
        ]
        instruments = {
            "INE123A01010": {"instrument_key": "NSE_EQ|INE123A01010"},
            "INE123C01010": {"instrument_key": "NSE_EQ|INE123C01010"},
        }
        selected = select_instruments_for_collection(universe, instruments, 0)
        self.assertEqual(
            [row["isin"] for row in selected],
            ["INE123A01010", "INE123B01010", "INE123C01010"],
        )

    def test_daily_candle_parser_validates_and_normalizes_rows(self):
        payload = {
            "status": "success",
            "data": {"candles": [
                ["2026-12-03T00:00:00+05:30", 100, 110, 95, 105, 12345, 0],
                ["2026-12-02T00:00:00+05:30", 90, 105, 85, 100, 9876, 0],
            ]},
        }
        rows = parse_daily_candles(
            payload, isin="INE123A01010", instrument_key="NSE_EQ|INE123A01010",
            amfi_symbol_latest="ABC", from_date="2026-12-01", to_date="2026-12-03",
        )
        self.assertEqual([row["date"] for row in rows], ["2026-12-02", "2026-12-03"])
        self.assertEqual(rows[0]["close"], 100)
        self.assertEqual(rows[1]["volume"], 12345)

    def test_daily_candle_parser_accepts_valid_empty_no_trade_window(self):
        rows = parse_daily_candles(
            {"data": {"candles": []}},
            isin="INE123A01010",
            instrument_key="NSE_EQ|INE123A01010",
            amfi_symbol_latest="NO_TRADE",
            from_date="2026-12-08",
            to_date="2026-12-08",
            series="EQ",
        )
        self.assertEqual(rows, [])

    def test_duplicate_dates_and_invalid_ohlc_are_rejected(self):
        duplicate = {"data": {"candles": [
            ["2026-12-03T00:00:00+05:30", 100, 110, 95, 105, 123],
            ["2026-12-03T00:00:00+05:30", 100, 110, 95, 105, 123],
        ]}}
        kwargs = {
            "isin": "INE123A01010", "instrument_key": "NSE_EQ|INE123A01010",
            "amfi_symbol_latest": "ABC", "from_date": "2026-12-01", "to_date": "2026-12-03",
        }
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            parse_daily_candles(duplicate, **kwargs)
        impossible = {"data": {"candles": [
            ["2026-12-03T00:00:00+05:30", 100, 90, 95, 105, 123],
        ]}}
        with self.assertRaisesRegex(ValueError, "Impossible OHLC"):
            parse_daily_candles(impossible, **kwargs)

    def test_corporate_action_parser_preserves_event_details(self):
        payload = {"data": [{
            "name": "Split", "expiry_date": "10 Dec 2026", "amount": None,
            "ratio": "5:1",
            "event_details": [{"name": "Announcement date", "value": "30 Nov 2026"}],
        }]}
        rows = parse_corporate_actions(payload, "INE123A01010", "2026-12-04T00:00:00Z")
        self.assertEqual(rows[0]["ratio"], "5:1")
        self.assertEqual(rows[0]["event_details"][0]["value"], "30 Nov 2026")

    def test_full_candle_dataset_is_sharded_by_year_and_hashes_are_recorded(self):
        import pandas as pd

        frame = pd.DataFrame([
            {"isin": "INE123A01010", "date": "2025-12-31", "open": 10.0,
             "high": 11.0, "low": 9.0, "close": 10.5, "volume": 100,
             "instrument_key": "NSE_EQ|INE123A01010"},
            {"isin": "INE123A01010", "date": "2026-01-01", "open": 10.5,
             "high": 12.0, "low": 10.0, "close": 11.5, "volume": 150,
             "instrument_key": "NSE_EQ|INE123A01010"},
        ])
        with tempfile.TemporaryDirectory() as tmp:
            legacy_file, legacy_hash, legacy_files = write_candle_dataset(
                frame, Path(tmp) / "sample", partitioned=False
            )
            self.assertEqual(legacy_file, "candles.parquet")
            self.assertTrue(legacy_hash)
            self.assertEqual(len(legacy_files), 1)

            full_file, full_hash, full_files = write_candle_dataset(
                frame, Path(tmp) / "full", partitioned=True
            )
            self.assertIsNone(full_file)
            self.assertIsNone(full_hash)
            self.assertEqual([item["year"] for item in full_files], [2025, 2026])
            self.assertEqual(sum(item["rows"] for item in full_files), 2)
            self.assertTrue(all(item["sha256"] for item in full_files))
            self.assertTrue(all((Path(tmp) / "full" / item["path"]).is_file() for item in full_files))

    def test_rate_limiter_obeys_spacing(self):
        now = [0.0]
        sleeps = []
        def clock():
            return now[0]
        def sleeper(delay):
            sleeps.append(delay)
            now[0] += delay
        limiter = RateLimiter(min_interval=1.1, clock=clock, sleeper=sleeper)
        limiter.wait()
        limiter.wait()
        limiter.wait()
        self.assertEqual(len(sleeps), 2)
        self.assertAlmostEqual(sleeps[0], 1.1)
        self.assertAlmostEqual(sleeps[1], 1.1)


if __name__ == "__main__":
    unittest.main()
