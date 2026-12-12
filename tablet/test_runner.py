from __future__ import annotations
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

class TabletRunnerTests(unittest.TestCase):
    def test_recent_snapshot(self):
        self.assertTrue(runner.snapshot_freshness({"summary": {"latest": "2026-12-11"}}, 3, date(2026, 12, 12))["fresh"])

    def test_stale_snapshot(self):
        self.assertFalse(runner.snapshot_freshness({"summary": {"latest": "2026-12-08"}}, 3, date(2026, 12, 12))["fresh"])

    def test_future_snapshot(self):
        self.assertFalse(runner.snapshot_freshness({"summary": {"latest": "2026-12-14"}}, 3, date(2026, 12, 12))["fresh"])

    def test_invalid_snapshot(self):
        self.assertFalse(runner.snapshot_freshness({"summary": {"latest": "invalid"}}, 3, date(2026, 12, 12))["fresh"])

    def test_atomic_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "result.json"
            runner.write_json(path, {"status": "HISTORICAL_TEST"})
            self.assertEqual(json.loads(path.read_text()), {"status": "HISTORICAL_TEST"})
            self.assertFalse(path.with_suffix(".json.tmp").exists())

    def test_missing_ranks_block(self):
        blockers = runner.validate_outputs(
            "2026-12-11",
            {"status": "shadow_rankings_only", "asOf": "2026-12-11", "probabilities": False, "predictedReturns": False},
            {"asOf": "2026-12-11", "candidates": []},
            {"asOf": "2026-12-11", "status": "available"},
        )
        self.assertTrue(any("ranker" in item.lower() for item in blockers))

    def test_paper_trading_not_approved(self):
        shadow = {"status": "shadow_rankings_only", "asOf": "2026-12-11", "probabilities": False, "predictedReturns": False,
                  "v2Top50": [{}], "v3Top50": [{}], "precisionFirstTop50": [{}]}
        focus = {"asOf": "2026-12-11", "candidates": [{"series": "EQ", "marketCapClass": "Small Cap", "paperTradeEligible": True}]}
        consensus = {"asOf": "2026-12-11", "status": "available"}
        self.assertTrue(any("research-only" in x for x in runner.validate_outputs("2026-12-11", shadow, focus, consensus)))

if __name__ == "__main__":
    unittest.main()
