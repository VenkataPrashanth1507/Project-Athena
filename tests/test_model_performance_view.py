from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_model_performance_view import install_view


class ModelPerformanceViewTests(unittest.TestCase):
    def test_installs_nav_section_and_script(self):
        source = '<nav class="nav"><button data-tab="overview">Overview</button></nav><footer>End</footer></main></body></html>'
        result = install_view(source)
        self.assertIn('data-tab="performance"', result)
        self.assertIn('id="performance"', result)
        self.assertIn('src="model_performance.js" defer', result)
        self.assertIn('data-tab="watchlist"', result)
        self.assertIn('id="watchlist"', result)
        self.assertIn('id="watchlist-items"', result)
        self.assertIn('id="watchlist-chart"', result)
        self.assertIn('src="watchlist.js" defer', result)

    def test_install_is_idempotent(self):
        source = '<nav class="nav"></nav><footer>End</footer></main></body></html>'
        once = install_view(source)
        twice = install_view(once)
        self.assertEqual(twice.count('data-tab="performance"'), 1)
        self.assertEqual(twice.count('id="performance"'), 1)
        self.assertEqual(twice.count('src="model_performance.js" defer'), 1)
        self.assertEqual(twice.count('data-tab="watchlist"'), 1)
        self.assertEqual(twice.count('id="watchlist"'), 1)
        self.assertEqual(twice.count('src="watchlist.js" defer'), 1)

    def test_missing_generation_anchor_fails_closed(self):
        with self.assertRaises(ValueError):
            install_view("<html></html>")


if __name__ == "__main__":
    unittest.main()
