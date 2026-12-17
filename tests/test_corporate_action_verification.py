from __future__ import annotations

import sys
import unittest
from unittest.mock import Mock, patch
from datetime import date

ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from verify_nse_corporate_actions import (
    classify_action,
    deduplicate_exact_nse_rows,
    date_windows,
    map_symbol_to_isin,
    parse_nse_terms,
    ratio_correlates, upstox_rights_terms_correlate, safe_error_detail,
    NSE_HOME, NSE_PORTAL, NSE_API, make_nse_session, resolve_corpus_end_date,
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

    @patch("verify_nse_corporate_actions.requests.Session")
    def test_nse_session_uses_same_origin_ajax_headers(self, session_factory):
        session = Mock()
        session_factory.return_value = session
        response = Mock()
        response.raise_for_status.return_value = None
        session.get.return_value = response

        result = make_nse_session()

        self.assertIs(result, session)
        headers = session.headers.update.call_args.args[0]
        self.assertEqual(headers["Host"], "www.nseindia.in")
        self.assertEqual(headers["X-Requested-With"], "XMLHttpRequest")
        self.assertEqual(headers["Referer"], NSE_PORTAL)
        self.assertEqual(headers["Origin"], NSE_HOME)
        self.assertEqual(len(session.get.call_args_list), 2)
        self.assertEqual(session.get.call_args_list[0].args[0], NSE_HOME)
        self.assertEqual(session.get.call_args_list[1].args[0], NSE_PORTAL)

    def test_nse_audit_uses_official_corporate_actions_portal(self):
        self.assertEqual(NSE_HOME, "https://www.nseindia.in")
        self.assertEqual(
            NSE_PORTAL,
            "https://www.nseindia.in/companies-listing/corporate-filings-actions",
        )
        self.assertEqual(
            NSE_API,
            "https://www.nseindia.in/api/corporates-corporateActions",
        )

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

    def test_date_windows_are_contiguous_and_non_overlapping(self):
        windows = list(date_windows(date(2024, 11, 12), date(2025, 2, 10), days=30))
        self.assertEqual(windows[0][0], date(2024, 11, 12))
        self.assertEqual(windows[-1][1], date(2025, 2, 10))
        for left, right in zip(windows, windows[1:]):
            self.assertEqual(right[0], left[1] + __import__("datetime").timedelta(days=1))


if __name__ == "__main__":
    unittest.main()
