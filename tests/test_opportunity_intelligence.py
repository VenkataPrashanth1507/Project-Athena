from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from opportunity_intelligence import analyze_session


class OpportunityIntelligenceTests(unittest.TestCase):
    def test_actual_gainers_are_compared_with_frozen_rankings(self):
        rows = []
        for symbol, isin, before, after in [
            ("ALPHA", "INE000A01011", 100.0, 120.0),
            ("BETA", "INE000B01011", 100.0, 90.0),
            ("GAMMA", "INE000C01011", 100.0, 110.0),
        ]:
            for date, close in [("2026-12-01", before), ("2026-12-02", after)]:
                rows.append({
                    "date": date, "symbol": symbol, "series": "EQ", "isin": isin,
                    "marketCapClass": "Small Cap", "pitEligible": True, "close": close,
                })
        shadow = {
            "status": "shadow_rankings_only", "asOf": "2026-12-01",
            "predictedReturns": False, "probabilities": False,
            "v2Top50": [{"rank": 1, "symbol": "GAMMA", "series": "EQ", "isin": "INE000C01011", "marketCapClass": "Small Cap"}],
            "v3Top50": [], "precisionFirstTop50": [],
        }
        report = analyze_session("2026-12-01", "2026-12-02", rows, shadow, top_n=3)
        self.assertEqual(report["status"], "available")
        self.assertEqual(report["actualTopGainers"][0]["symbol"], "ALPHA")
        self.assertTrue(report["actualTopGainers"][0]["missedByAllPublishedLists"])
        self.assertEqual(report["actualTopGainers"][1]["modelRanks"]["V2"], 1)
        self.assertEqual(report["actualTopLosers"][0]["symbol"], "BETA")
        self.assertEqual(report["missedTopGainersCount"], 2)

    def test_unverified_and_non_small_mid_rows_are_excluded(self):
        rows = [{
            "date": "2026-12-01", "symbol": "X", "series": "EQ", "isin": "INE000X01011",
            "marketCapClass": "Large Cap", "pitEligible": True, "close": 100.0,
        }, {
            "date": "2026-12-02", "symbol": "X", "series": "EQ", "isin": "INE000X01011",
            "marketCapClass": "Large Cap", "pitEligible": True, "close": 150.0,
        }]
        shadow = {"status": "shadow_rankings_only", "asOf": "2026-12-01",
                  "predictedReturns": False, "probabilities": False,
                  "v2Top50": [], "v3Top50": [], "precisionFirstTop50": []}
        report = analyze_session("2026-12-01", "2026-12-02", rows, shadow)
        self.assertEqual(report["status"], "no_matched_pit_outcomes")
        self.assertEqual(report["universe"]["eligibleForecastSessionRows"], 0)


if __name__ == "__main__":
    unittest.main()
