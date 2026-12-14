from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_dashboard


class CachedAmfiClassificationTests(unittest.TestCase):
    def test_hash_verified_latest_snapshot_is_used_when_live_sources_are_blocked(self):
        with patch("build_dashboard.requests.get", side_effect=RuntimeError("HTTP 403")):
            symbols, isins, meta = build_dashboard.load_market_cap_map()
            securities, security_meta = build_dashboard.load_nse_security_master()

        self.assertEqual(meta["status"], "available")
        self.assertTrue(meta["cached"])
        self.assertEqual(meta["snapshotId"], "2026H1")
        self.assertGreater(len(symbols), 1000)
        self.assertGreater(len(isins), 5000)
        self.assertEqual(security_meta["status"], "available")
        self.assertTrue(security_meta["cached"])
        self.assertIn(("RELIANCE", "EQ"), securities)
        self.assertTrue(securities[("RELIANCE", "EQ")].startswith("INE"))


if __name__ == "__main__":
    unittest.main()
