from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DashboardChartSessionModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ui = (ROOT / "dashboard" / "live_platform.js").read_text(encoding="utf-8")
        cls.server = (ROOT / "server" / "index.js").read_text(encoding="utf-8")
        cls.session = (ROOT / "server" / "nse_market_session.js").read_text(encoding="utf-8")

    def test_upstox_daily_is_the_only_selectable_chart_interval(self):
        self.assertIn('<option value="1D" selected>1D · Upstox Daily</option>', self.ui)
        self.assertIn('var selectedMode = "1D"', self.ui)
        self.assertIn('var interval = "1D"', self.ui)
        self.assertNotIn('value="AUTO"', self.ui)
        self.assertNotIn('value="1m"', self.ui)
        self.assertNotIn('value="5m"', self.ui)

    def test_market_monitor_refreshes_quote_snapshot_every_ten_seconds(self):
        self.assertIn('}, 10_000);', self.ui)
        self.assertIn('document.visibilityState === "visible"', self.ui)
        self.assertIn('loadChart(state.selected, true)', self.ui)

    def test_daily_candles_use_upstox_historical_v3_without_intraday_fallback(self):
        self.assertIn('"/api/upstox/daily-history?symbol="', self.ui)
        self.assertIn('const UPSTOX_DAILY_HISTORY_CACHE_TTL_MS = 6 * 60 * 60_000', self.server)
        self.assertIn('url.pathname === "/api/upstox/daily-history"', self.server)
        self.assertIn('getUpstoxDailyCandlesByIsin(candidate.isin, 600)', self.server)
        self.assertIn('Upstox Historical Candle V3', self.server)
        self.assertNotIn('"/api/upstox/candles?symbol="', self.ui)
        self.assertNotIn('/v3/historical-candle/intraday', self.ui)

    def test_chart_ui_uses_upstox_daily_history_and_does_not_call_intraday_endpoint(self):
        self.assertIn("Upstox Historical Candle V3", self.ui)
        self.assertIn("/api/upstox/daily-history", self.ui)
        self.assertNotIn("/api/upstox/candles", self.ui)
        self.assertNotIn("/v3/historical-candle/intraday", self.ui)

    def test_holiday_guard_covers_the_remainder_of_2026(self):
        self.assertIn('"2026-12-25"', self.session)
        self.assertIn('CASH_EQUITY_HOLIDAYS_2026.has(localDate)', self.session)
        holidays_start = self.session.index("CASH_EQUITY_HOLIDAYS_2026")
        holidays_end = self.session.index("]);", holidays_start)
        holiday_block = self.session[holidays_start:holidays_end]
        self.assertNotIn('"2026-12-07"', holiday_block)


if __name__ == "__main__":
    unittest.main()
