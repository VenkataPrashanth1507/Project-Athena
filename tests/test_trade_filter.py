from __future__ import annotations
import sys
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from trade_filter import evaluate_candidate, evaluate_universe, tier_qualification


class TradeFilterTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)
        self.candidate = {"symbol":"ABC","series":"EQ","isin":"INE123A01016","marketCapClass":"Small Cap",
                          "assetClass":"Equity","identityVerified":True,
                          "score":76,"evidenceComponents":4,"medianTurnover":8.0}
        self.observation = {
            "source":"Licensed test feed", "sourceAuthorised":True,
            "sourceLicenseReference":"TEST-LICENCE-REF", "asOf":self.now.isoformat(),
            "referenceOrderSize":"Provider reference unit", "corporateActionClear":True,
            "instrumentVerified":True, "halted":False, "restricted":False, "quoteUsable":True,
            "spreadPct":0.2, "depthCoverageMultiple":8,
            "marketImpactPct":0.1, "priceBandHeadroomPct":5,
            "openingGapPct":1.0, "circuitLocked":False,
            "surveillanceClear":True, "stopDistancePct":3.0,
            "volatility20Pct":1.0
        }

    def test_missing_observations_fail_closed_but_keep_radar_discovery(self):
        row = evaluate_candidate(self.candidate, None, self.now)
        self.assertFalse(row["paperTradeEligible"])
        self.assertEqual(row["tradeabilityStatus"], "research_only")
        self.assertTrue(any(x["status"] == "unverified" for x in row["checks"]))
        identity = next(x for x in row["checks"] if x["name"] == "NSE instrument identity")
        self.assertEqual(identity["status"], "pass")

    def test_all_fresh_verified_controls_allow_conditional_paper_candidate(self):
        row = evaluate_candidate(self.candidate, self.observation, self.now)
        self.assertTrue(row["paperTradeEligible"])
        self.assertEqual(row["tradeabilityStatus"], "conditional_paper_candidate")

    def test_unattested_source_and_invalid_identity_fail_closed(self):
        unattested = dict(self.observation, sourceAuthorised=False)
        bad_identity = dict(self.candidate, identityVerified=False)
        self.assertFalse(evaluate_candidate(self.candidate, unattested, self.now)["paperTradeEligible"])
        bad = evaluate_candidate(bad_identity, self.observation, self.now)
        self.assertFalse(bad["paperTradeEligible"])
        identity = next(x for x in bad["checks"] if x["name"] == "NSE instrument identity")
        self.assertEqual(identity["status"], "fail")

    def test_stale_or_future_observations_fail_closed(self):
        stale = dict(self.observation, asOf=(self.now-timedelta(minutes=16)).isoformat())
        future = dict(self.observation, asOf=(self.now+timedelta(minutes=1)).isoformat())
        self.assertFalse(evaluate_candidate(self.candidate, stale, self.now)["paperTradeEligible"])
        self.assertFalse(evaluate_candidate(self.candidate, future, self.now)["paperTradeEligible"])

    def test_bz_and_large_cap_never_become_paper_candidates(self):
        bz = dict(self.candidate, series="BZ")
        large = dict(self.candidate, marketCapClass="Large Cap")
        self.assertFalse(evaluate_candidate(bz, self.observation, self.now)["paperTradeEligible"])
        self.assertFalse(evaluate_candidate(large, self.observation, self.now)["paperTradeEligible"])

    def test_bz_is_forced_to_radar_only_even_with_high_score(self):
        bz = dict(self.candidate, series="BZ")
        self.assertEqual(tier_qualification(bz)[0], "Tier 3 · Radar only")

    def test_naive_clock_is_rejected_for_freshness_validation(self):
        with self.assertRaises(ValueError):
            evaluate_candidate(self.candidate, self.observation, datetime(2026, 12, 1, 3, 0))

    def test_tier_heuristics_are_separate_from_execution_controls(self):
        tier, _ = tier_qualification(self.candidate)
        self.assertEqual(tier, "Tier 1 · Exceptional")
        weak = dict(self.candidate, score=44)
        self.assertEqual(tier_qualification(weak)[0], "Tier 3 · Radar only")


    def test_missing_identity_attestation_is_unverified_not_pass(self):
        candidate = dict(self.candidate)
        candidate.pop("identityVerified")
        row = evaluate_candidate(candidate, self.observation, self.now)
        identity = next(x for x in row["checks"] if x["name"] == "NSE instrument identity")
        self.assertEqual(identity["status"], "unverified")
        self.assertFalse(row["paperTradeEligible"])

    def test_missing_observation_does_not_mask_deterministic_failures(self):
        candidate = dict(self.candidate, series="BZ")
        row = evaluate_candidate(candidate, None, self.now)
        identity = next(x for x in row["checks"] if x["name"] == "NSE instrument identity")
        series = next(x for x in row["checks"] if x["name"] == "Main-board common equity")
        self.assertEqual(identity["status"], "pass")
        self.assertEqual(series["status"], "fail")

    def test_unknown_instrument_and_exchange_controls_remain_unverified(self):
        observation = dict(self.observation)
        observation.pop("halted")
        observation.pop("restricted")
        observation.pop("circuitLocked")
        observation.pop("surveillanceClear")
        observation.pop("corporateActionClear")
        row = evaluate_candidate(self.candidate, observation, self.now)
        for name in ("Instrument status", "Circuit and surveillance", "Corporate actions"):
            check = next(x for x in row["checks"] if x["name"] == name)
            self.assertEqual(check["status"], "unverified")

    def test_universe_summary_does_not_drop_rejected_discoveries(self):
        report = evaluate_universe([self.candidate], {}, self.now)
        self.assertEqual(report["candidateCount"], 1)
        self.assertEqual(len(report["candidates"]), 1)
        self.assertEqual(report["conditionalPaperEligible"], 0)


if __name__ == "__main__":
    unittest.main()
