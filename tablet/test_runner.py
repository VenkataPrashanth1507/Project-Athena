from __future__ import annotations

import copy
import importlib.util
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

MODULE = Path(__file__).with_name("run_athena_tablet.py")
SPEC = importlib.util.spec_from_file_location("athena_tablet_runner", MODULE)
runner = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(runner)

AS_OF = "2026-12-11"
VALID_ISIN = "INE123A01016"


def valid_outputs():
    shadow = {
        "status": "shadow_rankings_only",
        "asOf": AS_OF,
        "probabilities": False,
        "predictedReturns": False,
        "v2Top50": [{
            "rank": 1, "symbol": "ABC", "series": "EQ",
            "isin": VALID_ISIN, "marketCapClass": "Small Cap",
        }],
        "v3Top50": [{
            "V3_RANK": 1, "SYMBOL": "ABC", "SERIES": "EQ",
            "ISIN": VALID_ISIN, "MARKET_CAP_CLASS": "Small Cap",
        }],
        "precisionFirstTop50": [{
            "PRECISION_RANK": 1, "SYMBOL": "ABC", "SERIES": "EQ",
            "ISIN": VALID_ISIN, "MARKET_CAP_CLASS": "Small Cap",
        }],
    }
    candidate = {
        "symbol": "ABC", "series": "EQ", "isin": VALID_ISIN,
        "marketCapClass": "Small Cap", "rankerSupport": 3,
        "paperTradeEligible": False, "entryStatus": "research_watch",
    }
    focus = {"status": "shortlist_ready", "asOf": AS_OF, "candidates": [candidate]}
    consensus = {
        "status": "available", "asOf": AS_OF,
        "candidates": [{
            "symbol": "ABC", "series": "EQ", "isin": VALID_ISIN,
            "marketCapClass": "Small Cap", "cumulativeRank": 1,
            "meanRank": 1.0, "modelSupport": 3,
        }],
    }
    return shadow, focus, consensus


class TabletRunnerTests(unittest.TestCase):
    def test_recent_snapshot(self):
        result = runner.snapshot_freshness(
            {"summary": {"latest": "2026-12-11"}}, 3, date(2026, 12, 12)
        )
        self.assertTrue(result["fresh"])

    def test_stale_snapshot(self):
        result = runner.snapshot_freshness(
            {"summary": {"latest": "2026-12-08"}}, 3, date(2026, 12, 12)
        )
        self.assertFalse(result["fresh"])

    def test_future_snapshot(self):
        result = runner.snapshot_freshness(
            {"summary": {"latest": "2026-12-14"}}, 3, date(2026, 12, 12)
        )
        self.assertFalse(result["fresh"])

    def test_invalid_snapshot(self):
        result = runner.snapshot_freshness(
            {"summary": {"latest": "invalid"}}, 3, date(2026, 12, 12)
        )
        self.assertFalse(result["fresh"])

    def test_atomic_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "result.json"
            runner.write_json(path, {"status": "HISTORICAL_TEST"})
            self.assertEqual(
                json.loads(path.read_text()),
                {"status": "HISTORICAL_TEST"},
            )
            self.assertFalse(path.with_suffix(".json.tmp").exists())

    def test_complete_research_outputs_pass(self):
        shadow, focus, consensus = valid_outputs()
        self.assertEqual(
            runner.validate_outputs(AS_OF, shadow, focus, consensus), []
        )

    def test_missing_ranker_payload_blocks(self):
        shadow, focus, consensus = valid_outputs()
        shadow["precisionFirstTop50"] = []
        blockers = runner.validate_outputs(AS_OF, shadow, focus, consensus)
        self.assertTrue(any("precisionFirstTop50" in item for item in blockers))

    def test_invalid_ranker_identity_blocks(self):
        shadow, focus, consensus = valid_outputs()
        shadow["v3Top50"][0]["ISIN"] = "NOT-AN-ISIN"
        blockers = runner.validate_outputs(AS_OF, shadow, focus, consensus)
        self.assertTrue(any("identity" in item for item in blockers))

    def test_duplicate_ranker_symbol_blocks(self):
        shadow, focus, consensus = valid_outputs()
        duplicate = dict(shadow["v2Top50"][0], rank=2)
        shadow["v2Top50"].append(duplicate)
        blockers = runner.validate_outputs(AS_OF, shadow, focus, consensus)
        self.assertTrue(any("duplicate" in item for item in blockers))

    def test_paper_trading_never_approved(self):
        shadow, focus, consensus = valid_outputs()
        focus["candidates"][0]["paperTradeEligible"] = True
        blockers = runner.validate_outputs(AS_OF, shadow, focus, consensus)
        self.assertTrue(any("research-only" in item for item in blockers))

    def test_bz_not_allowed_in_focus(self):
        shadow, focus, consensus = valid_outputs()
        focus["candidates"][0]["series"] = "BZ"
        blockers = runner.validate_outputs(AS_OF, shadow, focus, consensus)
        self.assertTrue(any("identity" in item for item in blockers))

    def test_weak_ranker_support_blocks(self):
        shadow, focus, consensus = valid_outputs()
        focus["candidates"][0]["rankerSupport"] = 1
        blockers = runner.validate_outputs(AS_OF, shadow, focus, consensus)
        self.assertTrue(any("corroboration" in item for item in blockers))

    def test_duplicate_focus_candidate_blocks(self):
        shadow, focus, consensus = valid_outputs()
        focus["candidates"].append(copy.deepcopy(focus["candidates"][0]))
        blockers = runner.validate_outputs(AS_OF, shadow, focus, consensus)
        self.assertTrue(any("duplicate candidates" in item for item in blockers))

    def test_wrong_session_date_blocks(self):
        shadow, focus, consensus = valid_outputs()
        blockers = runner.validate_outputs("2026-12-12", shadow, focus, consensus)
        self.assertTrue(any("date does not match" in item for item in blockers))

    def test_consensus_claim_without_rows_blocks(self):
        shadow, focus, consensus = valid_outputs()
        consensus["candidates"] = []
        blockers = runner.validate_outputs(AS_OF, shadow, focus, consensus)
        self.assertTrue(any("claims availability" in item for item in blockers))


if __name__ == "__main__":
    unittest.main(verbosity=2)
