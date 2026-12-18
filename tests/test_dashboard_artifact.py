from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DASH = ROOT / "dashboard"


class UpstoxDashboardContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (DASH / "index.html").read_text(encoding="utf-8")
        cls.app = (DASH / "dashboard_app.js").read_text(encoding="utf-8")
        cls.live = (DASH / "live_platform.js").read_text(encoding="utf-8")
        cls.performance = (DASH / "model_performance.js").read_text(encoding="utf-8")
        cls.watchlist = (DASH / "watchlist.js").read_text(encoding="utf-8")
        cls.server = (ROOT / "server" / "index.js").read_text(encoding="utf-8")

    def test_public_html_has_no_static_market_snapshot(self):
        match = re.search(r'<script[^>]*id="payload"[^>]*>(.*?)</script>', self.html, re.S | re.I)
        self.assertIsNotNone(match)
        payload = json.loads(match.group(1))
        self.assertEqual(payload, {"summary": {}})
        self.assertLess(len(match.group(1)), 64)
        self.assertNotRegex(self.html, r"\bNSE\b|Bhavcopy")

    def test_public_legacy_json_files_are_retired(self):
        data = json.loads((DASH / "dashboard_data.json").read_text(encoding="utf-8"))
        consensus = json.loads((DASH / "consensus_rankings.json").read_text(encoding="utf-8"))
        performance = json.loads((DASH / "model_performance.json").read_text(encoding="utf-8"))
        predictions = json.loads((DASH / "research_predictions.json").read_text(encoding="utf-8"))
        self.assertEqual(data["status"], "retired_legacy_snapshot")
        self.assertEqual(data["rows"], [])
        self.assertEqual(consensus["status"], "not_available")
        self.assertEqual(consensus["candidates"], [])
        self.assertEqual(consensus["availableRankers"], [])
        self.assertIsNone(performance["latestForecast"])
        self.assertEqual(performance["scorecard"], [])
        self.assertEqual(predictions["status"], "retired_legacy_model")
        self.assertEqual(predictions["candidates"], [])

    def test_active_market_data_paths_are_upstox_only(self):
        self.assertIn("/api/live/free-research", self.live)
        self.assertIn("/api/upstox/daily-history", self.live)
        self.assertIn("/api/upstox/research-report", self.performance)
        self.assertIn("Upstox Full Market Quotes V3", self.server)
        self.assertIn("Upstox Historical Candle V3", self.server)
        self.assertNotRegex(self.server, r"/api/nse/|/api/cm-market/|NSE_BHAVCOPY")
        self.assertNotIn("NSE CM Market MCP", self.app)
        self.assertNotIn("NSE-only", self.watchlist)

    def test_private_ranker_output_is_presented_as_research_only(self):
        self.assertIn("Latest five Upstox research candidates", self.performance)
        self.assertIn("not a probability or confidence estimate", self.performance)
        self.assertIn("paper-entry admissions remain disabled", self.performance)
        self.assertIn("UPSTOX PRIVATE RESEARCH", self.app)
        self.assertIn("Upstox Full Market Quotes V3", self.live)

    def test_legacy_builder_cannot_regenerate_public_market_snapshots(self):
        builder = (ROOT / "scripts" / "build_dashboard.py").read_text(encoding="utf-8")
        start = builder.index("def main():")
        body = builder[start:builder.index("\n\n", start)]
        self.assertIn("The legacy NSE dashboard builder is retired", body)
        self.assertIn("authenticated dashboard", body)

    def test_dashboard_javascript_parses(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is not installed")
        for name in ("dashboard_app.js", "live_platform.js", "model_performance.js", "watchlist.js", "trade_filter.js"):
            result = subprocess.run([node, "--check", str(DASH / name)], capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, name + ": " + result.stderr)


if __name__ == "__main__":
    unittest.main()
