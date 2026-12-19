from __future__ import annotations

import sys
import unittest
import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from verify_nse_corporate_actions import (
    audit_and_build_ledger,
    classify_action,
    deduplicate_exact_nse_rows,
    fetch_nse_actions,
    map_symbol_to_isin,
    parse_nse_terms,
    ratio_correlates,
    upstox_rights_terms_correlate,
    safe_error_detail,
    resolve_corpus_end_date,
)


class CorporateActionVerificationTests(unittest.TestCase):
    def test_exact_duplicate_nse_action_rows_are_removed(self):
        original = {
            "symbol": "ABC",
            "series": "EQ",
            "exDate": "12-Dec-2025",
            "subject": "Interim Dividend Rs. 2/-",
            "recDate": "13-Dec-2025",
        }
        rows, removed = deduplicate_exact_nse_rows([original, dict(original)])
        self.assertEqual(rows, [original])
        self.assertEqual(removed, 1)

    def test_distinct_nse_rows_sharing_symbol_date_purpose_are_retained(self):
        first = {
            "symbol": "ABC",
            "series": "EQ",
            "exDate": "12-Dec-2025",
            "subject": "Interim Dividend Rs. 2/-",
            "recDate": "13-Dec-2025",
        }
        second = {**first, "recDate": "14-Dec-2025"}
        rows, removed = deduplicate_exact_nse_rows([first, second])
        self.assertEqual(rows, [first, second])
        self.assertEqual(removed, 0)

    def _write_authorised_export(self, folder: Path, from_date="2024-11-12", to_date="2024-11-14",
                                  complete=True, rights="NSE:agreement-001", source="NSE_AUTHORISED_EXPORT"):
        actions_path = folder / "nse_equity_actions.json"
        coverage_path = folder / "coverage.json"
        actions = [{
            "symbol": "ABC", "series": "EQ", "exDate": "12-Nov-2024",
            "subject": "Interim Dividend Rs. 2/-", "faceVal": "10",
        }]
        actions_path.write_text(json.dumps({
            "schema_version": 1, "source": source,
            "from_date": from_date, "to_date": to_date, "actions": actions,
        }), encoding="utf-8")
        coverage_path.write_text(json.dumps({
            "schema_version": 1, "source": source,
            "from_date": from_date, "to_date": to_date,
            "complete": complete, "rows_returned": len(actions),
            "rights_evidence": rights,
        }), encoding="utf-8")
        return actions_path, coverage_path

    def test_authorised_local_export_is_loaded_for_exact_full_window(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            actions_path, coverage_path = self._write_authorised_export(folder)
            with patch("verify_nse_corporate_actions.NSE_ACTIONS_PATH", actions_path), \
                 patch("verify_nse_corporate_actions.NSE_COVERAGE_PATH", coverage_path):
                rows, coverage = fetch_nse_actions(date(2024, 11, 12), date(2024, 11, 14))
            self.assertEqual(len(rows), 1)
            self.assertEqual(coverage["provider"], "NSE_AUTHORISED_EXPORT")
            self.assertEqual(coverage["windows_completed"], 1)
            self.assertEqual(coverage["windows_requested"], 1)
            self.assertTrue(coverage["source_ids"][0].startswith("nse:authorised-export:"))

    def test_authorised_export_rejects_incomplete_coverage(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            actions_path, coverage_path = self._write_authorised_export(folder, complete=False)
            with patch("verify_nse_corporate_actions.NSE_ACTIONS_PATH", actions_path), \
                 patch("verify_nse_corporate_actions.NSE_COVERAGE_PATH", coverage_path):
                with self.assertRaisesRegex(RuntimeError, "does not attest complete"):
                    fetch_nse_actions(date(2024, 11, 12), date(2024, 11, 14))

    def test_authorised_export_rejects_partial_window_and_missing_rights(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            actions_path, coverage_path = self._write_authorised_export(
                folder, to_date="2024-11-13"
            )
            with patch("verify_nse_corporate_actions.NSE_ACTIONS_PATH", actions_path), \
                 patch("verify_nse_corporate_actions.NSE_COVERAGE_PATH", coverage_path):
                with self.assertRaisesRegex(RuntimeError, "exact requested panel window"):
                    fetch_nse_actions(date(2024, 11, 12), date(2024, 11, 14))
            actions_path, coverage_path = self._write_authorised_export(folder, rights="")
            with patch("verify_nse_corporate_actions.NSE_ACTIONS_PATH", actions_path), \
                 patch("verify_nse_corporate_actions.NSE_COVERAGE_PATH", coverage_path):
                with self.assertRaisesRegex(RuntimeError, "no written-rights"):
                    fetch_nse_actions(date(2024, 11, 12), date(2024, 11, 14))

    def test_authorised_export_rejects_unknown_source_or_out_of_window_event(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            actions_path, coverage_path = self._write_authorised_export(folder, source="PUBLIC_WEB_SCRAPE")
            with patch("verify_nse_corporate_actions.NSE_ACTIONS_PATH", actions_path), \
                 patch("verify_nse_corporate_actions.NSE_COVERAGE_PATH", coverage_path):
                with self.assertRaisesRegex(RuntimeError, "not tagged as an authorised"):
                    fetch_nse_actions(date(2024, 11, 12), date(2024, 11, 14))
            actions_path, coverage_path = self._write_authorised_export(folder)
            payload = json.loads(actions_path.read_text(encoding="utf-8"))
            payload["actions"][0]["exDate"] = "15-Nov-2024"
            actions_path.write_text(json.dumps(payload), encoding="utf-8")
            with patch("verify_nse_corporate_actions.NSE_ACTIONS_PATH", actions_path), \
                 patch("verify_nse_corporate_actions.NSE_COVERAGE_PATH", coverage_path):
                with self.assertRaisesRegex(RuntimeError, "outside the declared date window"):
                    fetch_nse_actions(date(2024, 11, 12), date(2024, 11, 14))

    def test_independent_audit_blocks_without_written_data_rights(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch("verify_nse_corporate_actions.ROOT", root), \
                 patch("verify_nse_corporate_actions.OUT", root / "build" / "audit"):
                with self.assertRaisesRegex(RuntimeError, "Written data-use rights are not verified"):
                    audit_and_build_ledger(date(2024, 11, 12), date(2026, 12, 18))

    def test_nse_verifier_has_no_website_scrape_endpoint(self):
        source = (ROOT / "scripts" / "verify_nse_corporate_actions.py").read_text(encoding="utf-8")
        self.assertNotIn("www.nseindia.in/api/corporates-corporateActions", source)
        self.assertNotIn("make_nse_session", source)

    def test_corpus_end_date_prefers_canonical_status_field(self):
        end, source = resolve_corpus_end_date({
            "corpus": {"toDate": "2026-12-16"},
            "syncState": {"A": {"latest_session": "2026-12-15"}},
        })
        self.assertEqual(end, date(2026, 12, 16))
        self.assertEqual(source, "corpus.toDate")

    def test_corpus_end_date_falls_back_to_historical_window_manifest(self):
        end, source = resolve_corpus_end_date({
            "corpus": {
                "status": "partial",
                "manifest": {"historical_window": {
                    "from": "2024-11-12", "to": "2026-12-16",
                }},
            }
        })
        self.assertEqual(end, date(2026, 12, 16))
        self.assertEqual(source, "corpus.manifest.historical_window.to")

    def test_corpus_end_date_falls_back_to_latest_persisted_candle_session(self):
        end, source = resolve_corpus_end_date({
            "syncState": {
                "A": {"latest_session": "2026-12-15"},
                "B": {"latest_session": "2026-12-16"},
                "C": {"latest_session": None},
                "D": None,
            }
        })
        self.assertEqual(end, date(2026, 12, 16))
        self.assertEqual(source, "syncState.max(latest_session)")

    def test_corpus_end_date_fails_closed_without_any_verified_session(self):
        end, source = resolve_corpus_end_date({
            "corpus": {"status": "partial", "manifest": {}},
            "syncState": {"A": {"latest_session": "not-a-date"}},
        })
        self.assertIsNone(end)
        self.assertIsNone(source)

    def test_audit_error_detail_is_bounded_and_redacts_credentials(self):
        detail = safe_error_detail(
            RuntimeError("HTTP 403\nAuthorization: Bearer secret-token-value"),
            "secret-token-value",
        )
        self.assertIn("HTTP 403", detail)
        self.assertNotIn("secret-token-value", detail)
        self.assertNotIn("\n", detail)
        self.assertLessEqual(len(detail), 360)

    def test_bonus_ratio_normalizes_bonus_shares_per_existing_shares(self):
        terms = parse_nse_terms({
            "subject": "Bonus 1:2", "faceVal": "10",
        })
        self.assertTrue(terms["terms_verified"])
        self.assertEqual(terms["event_type"], "bonus")
        self.assertEqual(terms["old_shares"], 2.0)
        self.assertEqual(terms["new_shares"], 1.0)
        self.assertEqual(terms["ratio_semantics"], "normalized_old_to_new")
        self.assertTrue(ratio_correlates(terms, "1:2"))
        self.assertTrue(ratio_correlates(terms, "2:1"))

    def test_split_face_value_ratio_normalizes_new_share_count(self):
        terms = parse_nse_terms({
            "subject": "Face Value Split (Sub-Division) - From Rs. 10/- Per Share To Rs. 2/- Per Share",
            "faceVal": "2",
        })
        self.assertTrue(terms["terms_verified"])
        self.assertEqual(terms["event_type"], "split")
        self.assertEqual(terms["old_shares"], 1.0)
        self.assertEqual(terms["new_shares"], 5.0)
        self.assertTrue(ratio_correlates(terms, "1:5"))

    def test_rights_ratio_requires_subscription_price(self):
        terms = parse_nse_terms({
            "subject": "Rights 1:4 at Rs. 25 per share",
        })
        self.assertTrue(terms["terms_verified"])
        self.assertEqual(terms["old_shares"], 4.0)
        self.assertEqual(terms["new_shares"], 1.0)
        self.assertEqual(terms["subscription_price"], 25.0)

    def test_nse_rights_premium_is_added_to_face_value(self):
        terms = parse_nse_terms({
            "subject": "Rights 51:290 @ Premium Rs 73/-",
            "faceVal": "10",
        })
        self.assertTrue(terms["terms_verified"])
        self.assertEqual(terms["old_shares"], 290.0)
        self.assertEqual(terms["new_shares"], 51.0)
        self.assertEqual(terms["rights_premium"], 73.0)
        self.assertEqual(terms["subscription_price"], 83.0)

    def test_rights_price_requires_explicit_upstox_event_detail_verification(self):
        nse_terms = {
            "rights_premium": 73.0,
            "subscription_price": 83.0,
        }
        self.assertTrue(upstox_rights_terms_correlate(nse_terms, {
            "event_details": [{"name": "Premium", "value": "Rs 73/-"}],
        }))
        self.assertTrue(upstox_rights_terms_correlate(nse_terms, {
            "event_details": [{"name": "Issue Price", "value": "83"}],
        }))
        self.assertFalse(upstox_rights_terms_correlate(nse_terms, {
            "event_details": [{"name": "Record Date", "value": "18-Dec-2026"}],
            "amount": 83,
        }))
        self.assertFalse(upstox_rights_terms_correlate(nse_terms, {
            "event_details": [{"name": "Premium", "value": "Rs 70/-"}],
        }))

    def test_dividend_amount_is_per_share(self):
        terms = parse_nse_terms({
            "subject": "Final Dividend Rs. 5.50 per share",
        })
        self.assertTrue(terms["terms_verified"])
        self.assertEqual(terms["cash_amount_per_share"], 5.5)

    def test_dividend_percent_uses_face_value(self):
        terms = parse_nse_terms({
            "subject": "Final Dividend 50%",
            "faceVal": "10",
        })
        self.assertTrue(terms["terms_verified"])
        self.assertEqual(terms["cash_amount_per_share"], 5.0)

    def test_unknown_and_incomplete_terms_fail_closed(self):
        self.assertEqual(classify_action("Buyback"), "other")
        terms = parse_nse_terms({"subject": "Bonus shares"})
        self.assertFalse(terms["terms_verified"])

    def test_symbol_mapping_requires_one_point_in_time_match(self):
        history = {
            "ABC": [
                {"isin": "INE123A01010", "valid_from": date(2024, 1, 1), "valid_to": date(2025, 12, 31)},
                {"isin": "INE999A01010", "valid_from": date(2026, 1, 1), "valid_to": date(2026, 12, 31)},
            ]
        }
        self.assertEqual(map_symbol_to_isin("ABC", date(2025, 1, 1), history), "INE123A01010")
        self.assertIsNone(map_symbol_to_isin("ABC", date(2027, 1, 1), history))


if __name__ == "__main__":
    unittest.main()
