from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "dashboard"


class DashboardArtifactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html_path = DASHBOARD / "index.html"
        cls.data_path = DASHBOARD / "dashboard_data.json"
        if not cls.html_path.exists() or not cls.data_path.exists():
            raise RuntimeError("Dashboard build must run before artifact tests")
        cls.html = cls.html_path.read_text(encoding="utf-8")
        cls.payload = json.loads(cls.data_path.read_text(encoding="utf-8"))

    def test_dashboard_payload_is_valid_json_and_500_sessions(self):
        summary = self.payload["summary"]
        self.assertEqual(summary["sessions"], 500)
        self.assertGreater(summary["rows"], 1_000_000)
        self.assertEqual(summary["duplicates"], 0)
        self.assertEqual(summary["badClose"], 0)
        self.assertEqual(summary["dateMismatch"], 0)

    def test_radar_search_dataset_contains_full_latest_universe(self):
        summary = self.payload["summary"]
        self.assertEqual(len(self.payload["radar"]), summary["radarUniverseRows"])
        self.assertGreater(len(self.payload["radar"]), 1000)

    def test_dashboard_sections_and_filters_exist(self):
        for section in ("overview", "radar", "activity", "backtest", "quality"):
            self.assertIn(f'id="{section}"', self.html)
        for control in ('id="search"', 'id="rs"', 'id="liq"', 'id="rset"', 'id="minscore"', 'id="minvol"', 'id="csvExport"', 'id="radarCount"', 'id="assetbars"', 'id="unknownbars"'):
            self.assertIn(control, self.html)
        self.assertIn("Insufficient history", self.html)

    def test_radar_scores_are_bounded(self):
        scores = [r["score"] for r in self.payload["radar"] if r["score"] is not None]
        self.assertTrue(scores)
        self.assertGreaterEqual(min(scores), 0)
        self.assertLessEqual(max(scores), 100)

    def test_json_is_data_payload_not_javascript(self):
        self.assertEqual(set(self.payload.keys()), {
            "summary", "daily", "radar", "gainers", "volume",
            "turnoverLeaders", "backtest", "liquidity", "method"
        })
        self.assertEqual(len(self.payload["daily"]), 500)
        self.assertTrue(self.payload["summary"]["radarUniverseRows"] > 1000)
        self.assertIn("assetClass", self.payload["radar"][0])

    def test_radar_filters_and_csv_export_are_present(self):
        for control in ('id="minscore"', 'id="minvol"', 'id="csvExport"', 'id="radarCount"'):
            self.assertIn(control, self.html)
        self.assertIn("athena_radar_", self.html)
        self.assertIn("window.athenaFilteredRadar", self.html)

    def test_dashboard_javascript_parses(self):
        scripts = re.findall(r"<script>(.*?)</script>", self.html, flags=re.DOTALL)
        self.assertTrue(scripts, "No executable dashboard script found")
        js = scripts[-1]
        # Node is present on GitHub-hosted Ubuntu runners. The inline source is
        # syntax-checked without requiring a browser or external network.
        import shutil, subprocess, tempfile
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is not installed")
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as f:
            f.write(js)
            path = f.name
        try:
            result = subprocess.run([node, "--check", path], capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
        finally:
            Path(path).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
