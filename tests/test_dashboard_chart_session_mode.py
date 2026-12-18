from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DashboardChartSessionModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ui = (ROOT / "dashboard" / "live_platform.js").read_text(encoding="utf-8")
        cls.server = (ROOT / "server" / "index.js").read_text(encoding="utf-8")

    def test_nse_daily_is_the_only_selectable_chart_interval(self):
        self.assertIn('<option value="1D" selected>1D · NSE Daily</option>', self.ui)
        self.assertIn('var selectedMode = "1D"', self.ui)
        self.assertIn('var interval = "1D"', self.ui)
        self.assertNotIn('"/api/upstox/candles?symbol="', self.ui)
        self.assertNotIn('value="AUTO"', self.ui)

    def test_market_monitor_refreshes_quote_snapshot_every_ten_seconds(self):
        self.assertIn('}, 10_000);', self.ui)
        self.assertIn('document.visibilityState === "visible"', self.ui)
        self.assertIn('loadChart(state.selected, true)', self.ui)

    def test_daily_candles_use_nse_bhavcopy_without_intraday_fallback(self):
        self.assertIn('"/api/upstox/daily-history?symbol="', self.ui)
        self.assertIn('const UPSTOX_DAILY_HISTORY_CACHE_TTL_MS = 6 * 60 * 60_000', self.server)
        self.assertIn('url.pathname === "/api/upstox/daily-history"', self.server)
        self.assertIn('No synthetic bars, stale prices or alternative feeds were substituted.', self.ui)
        self.assertIn('Intraday broker candles are disabled in Upstox private mode.', self.ui)

    def test_chart_ui_does_not_call_upstox_intraday_endpoint(self):
        self.assertNotIn("UPSTOX", self.ui)
        self.assertNotIn("/api/upstox/candles", self.ui)

    def test_holiday_guard_covers_the_remainder_of_2026(self):
        self.assertIn('"2026-12-25"', self.ui)
        self.assertIn('NSE_CASH_HOLIDAYS.has(sessionDate)', self.ui)
        holidays_start = self.ui.index("var NSE_CASH_HOLIDAYS")
        holidays_end = self.ui.index("]);", holidays_start)
        holiday_block = self.ui[holidays_start:holidays_end]
        self.assertNotIn('"2026-12-07"', holiday_block)


if __name__ == "__main__":
    unittest.main()
