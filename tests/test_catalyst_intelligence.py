import json
import tempfile
import unittest
from pathlib import Path

from scripts.catalyst_intelligence import (
    classify_event, match_issuer, parse_datetime, parse_feed, sha256,
)


class CatalystIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.by_name = {
            "ACMEINDUSTRIESLIMITED": {
                "symbol": "ACME", "series": "EQ", "isin": "INE000A01000",
                "companyName": "Acme Industries Limited",
            }
        }
        self.symbols = {"ACME", "BETA"}

    def test_exact_company_name_match(self):
        issuers, status = match_issuer("Acme Industries Limited", "Order update", self.by_name, self.symbols)
        self.assertEqual(status, "exact_company_name")
        self.assertEqual(issuers[0]["symbol"], "ACME")

    def test_unmatched_is_not_guessed(self):
        issuers, status = match_issuer("Unknown issuer", "A generic announcement", self.by_name, self.symbols)
        self.assertEqual(issuers, [])
        self.assertEqual(status, "unmatched")

    def test_multi_symbol_match_requires_review(self):
        issuers, status = match_issuer("ACME and BETA", "Both issuers mentioned", self.by_name, self.symbols)
        self.assertEqual(status, "multiple_symbol_tokens_review")
        self.assertEqual({x["symbol"] for x in issuers}, {"ACME", "BETA"})

    def test_event_classification(self):
        self.assertEqual(classify_event("Outcome of Board Meeting", "", "announcements"), "board_or_management")
        self.assertEqual(classify_event("Financial Results", "", "announcements"), "earnings")

    def test_parse_rss_and_keep_source_timestamps(self):
        xml = b"""<?xml version="1.0"?><rss version="2.0"><channel><item>
        <title>Acme Industries Limited</title><link>https://www.nseindia.in/filing/123</link>
        <description>Order worth Rs. 25 crore; revenue growth 18%.</description>
        <pubDate>Wed, 25 Nov 2026 10:30:00 +0530</pubDate><guid>filing-123</guid>
        </item></channel></rss>"""
        rows = parse_feed(xml, "announcements", "https://archives.nseindia.com/feed.xml",
                          self.by_name, self.symbols, "2026-11-25T06:00:00+00:00")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["issuers"][0]["symbol"], "ACME")
        self.assertEqual(row["eventCategory"], "order_or_contract")
        self.assertEqual(row["publishedAt"], "2026-11-25T05:00:00+00:00")
        self.assertEqual(row["direction"], "unassessed")
        self.assertEqual(row["reviewStatus"], "pending")
        self.assertTrue(row["eventId"])
        self.assertEqual(row["sourceHost"], "www.nseindia.in")

    def test_bad_published_date_stays_missing(self):
        self.assertIsNone(parse_datetime("not-a-date"))


if __name__ == "__main__":
    unittest.main()
