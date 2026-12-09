from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from catalyst_intelligence import load_security_master, match_issuer


class FakeResponse:
    def __init__(self, content: bytes):
        self.content = content

    def raise_for_status(self):
        return None


class FakeSession:
    def __init__(self, content: bytes):
        self.content = content

    def get(self, *args, **kwargs):
        return FakeResponse(self.content)


class CatalystIssuerMatchTests(unittest.TestCase):
    def test_security_master_only_uses_eq_series_for_issuer_matches(self):
        csv = (
            "SYMBOL,SERIES,ISIN,NAME OF COMPANY\n"
            "AAA,EQ,INE123A01010,Alpha Limited\n"
            "AAA,BE,INE123A01010,Alpha Limited\n"
            "BBB,BE,INE123B01010,Beta Limited\n"
        ).encode("utf-8")

        by_name, symbols = load_security_master(FakeSession(csv))
        alpha = by_name["ALPHALIMITED"]

        self.assertEqual(alpha["series"], "EQ")
        self.assertEqual(alpha["symbol"], "AAA")
        self.assertEqual(symbols, {"AAA"})
        self.assertNotIn("BETALIMITED", by_name)
        self.assertNotIn("BBB", symbols)

    def test_issuer_match_returns_only_the_eq_company_identity(self):
        csv = (
            "SYMBOL,SERIES,ISIN,NAME OF COMPANY\n"
            "AAA,EQ,INE123A01010,Alpha Limited\n"
            "AAA,BE,INE123A01010,Alpha Limited\n"
        ).encode("utf-8")

        by_name, symbols = load_security_master(FakeSession(csv))
        issuers, status = match_issuer(
            "Alpha Limited - announces quarterly results", "", by_name, symbols
        )

        self.assertEqual(status, "company_name_in_title")
        self.assertEqual(len(issuers), 1)
        self.assertEqual(issuers[0]["series"], "EQ")
        self.assertEqual(issuers[0]["isin"], "INE123A01010")


if __name__ == "__main__":
    unittest.main()
