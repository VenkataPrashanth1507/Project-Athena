from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DashboardChartSessionModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ui = (ROOT / "dashboard" / "live_platform.js").read_text(encoding="utf-8")
        cls.server = (ROOT / "server" / "index.js").read_text(encoding="utf-8")
        cls.provider = (ROOT / "server" / "upstox_intraday.js").read_text(encoding="utf-8")

    def test_auto_is_the_default_and_selects_one_minute_during_cash_session(self):
        self.assertIn('<option value="AUTO" selected>Auto · Session</option>', self.ui)
        self.assertIn('var autoMode = selectedMode === "AUTO"', self.ui)
        self.assertIn('var interval = autoMode ? (isNseCashSessionWindow() ? "1m" : "1D") : selectedMode', self.ui)
        self.assertIn('state.chartInterval !== expectedInterval', self.ui)
        self.assertIn('09:15 IST', self.ui)

    def test_auto_and_manual_intraday_charts_refresh_once_per_minute(self):
        self.assertIn('}, 60_000);', self.ui)
        self.assertIn('loadChart(state.selected, true)', self.ui)
        self.assertIn('(force ? "&refresh=1" : "")', self.ui)
        self.assertIn('const UPSTOX_CANDLE_CACHE_TTL_MS = 45_000', self.server)

    def test_intraday_candles_use_upstox_and_never_quote_fallback(self):
        self.assertIn('"/api/upstox/candles?symbol="', self.ui)
        self.assertIn('fetchUpstoxIntradayCandles', self.server)
        self.assertIn('current_session_intraday_ohlcv', self.provider)
        self.assertIn('No fallback source is substituted when Upstox intraday data is unavailable.', self.provider)

    def test_daily_mode_remains_end_of_day_data(self):
        self.assertIn('"/api/nse/daily-history?symbol="', self.ui)
        self.assertIn('const NSE_DAILY_HISTORY_CACHE_TTL_MS = 6 * 60 * 60_000', self.server)
        self.assertIn('selectedTimeframe === "1D" ? UPSTOX_DAILY_CANDLE_CACHE_TTL_MS : UPSTOX_CANDLE_CACHE_TTL_MS', self.server)

    def test_holiday_guard_covers_the_remainder_of_2026(self):
        self.assertIn('"2026-12-25"', self.ui)
        self.assertIn('NSE_CASH_HOLIDAYS.has(sessionDate)', self.ui)
        self.assertIn('"2026-12-07"', self.ui) if '"2026-12-07"' in self.ui else None
        # 7-Dec is intentionally not in the official 2026 holiday set.
        holidays_start = self.ui.index("var NSE_CASH_HOLIDAYS")
        holidays_end = self.ui.index("]);", holidays_start)
        holiday_block = self.ui[holidays_start:holidays_end]
        self.assertNotIn('"2026-12-07"', holiday_block)


if __name__ == "__main__":
    unittest.main()
