from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DashboardChartSessionModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ui = (ROOT / "dashboard" / "live_platform.js").read_text(encoding="utf-8")
        cls.server = (ROOT / "server" / "index.js").read_text(encoding="utf-8")
        cls.calendar = (ROOT / "server" / "nse_market_session.js").read_text(encoding="utf-8")

    def test_upstox_daily_is_the_only_selectable_chart_interval(self):
        self.assertIn('<option value="1D" selected>1D · Upstox Daily</option>', self.ui)
        self.assertIn('var selectedMode = "1D"', self.ui)
        self.assertIn('var interval = "1D"', self.ui)
        self.assertIn('"/api/upstox/daily-history?symbol="', self.ui)
        self.assertNotIn('"/api/upstox/candles?symbol="', self.ui)
        self.assertNotIn('value="AUTO"', self.ui)

    def test_market_monitor_refreshes_quote_snapshot_every_ten_seconds(self):
        self.assertIn('}, 10_000);', self.ui)
        self.assertIn('document.visibilityState === "visible"', self.ui)
        self.assertIn('loadChart(state.selected, true)', self.ui)

    def test_daily_candles_use_only_the_authenticated_upstox_history_route(self):
        self.assertIn('"/api/upstox/daily-history?symbol="', self.ui)
        self.assertIn('const UPSTOX_DAILY_HISTORY_CACHE_TTL_MS = 6 * 60 * 60_000', self.server)
        self.assertIn('url.pathname === "/api/upstox/daily-history"', self.server)
        self.assertIn('No synthetic bars, stale prices or alternative feeds were substituted.', self.ui)
        self.assertIn('Intraday broker candles are disabled in Upstox private mode.', self.ui)

    def test_chart_ui_never_calls_an_intraday_or_legacy_history_endpoint(self):
        self.assertIn("Upstox Historical Candle V3", self.ui)
        self.assertNotIn("/api/upstox/candles", self.ui)
        self.assertNotIn("nse_bhavcopy", self.ui.lower())
        self.assertNotIn("cm_market", self.ui.lower())

    def test_cash_equity_calendar_is_schedule_metadata_not_a_price_provider(self):
        self.assertIn('import { getNseCashMarketState } from "./nse_market_session.js";', self.server)
        self.assertIn('"2026-12-25"', self.calendar)
        self.assertNotIn('src="cm_market.js"', self.server)
        self.assertNotIn("fetchNseDailyHistory", self.server)


if __name__ == "__main__":
    unittest.main()
