import unittest

from scripts.fundamental_momentum_filter import score_universe


class FundamentalMomentumFilterTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {
                "symbol": "AAA", "isin": "INE000A01010",
                "revenue_growth_yoy_pct": 30, "pbt_pre_exceptional_growth_yoy_pct": 40,
                "pat_growth_yoy_pct": 35, "ebitda_margin_change_pp": 2,
                "momentum_20d_pct": 5, "momentum_60d_pct": 8,
                "event_momentum_20d_pct": 4, "event_momentum_60d_pct": 7,
                "forward_return_20d_pct": -99,
            },
            {
                "symbol": "BBB", "isin": "INE000B01010",
                "revenue_growth_yoy_pct": 20, "pbt_pre_exceptional_growth_yoy_pct": 25,
                "pat_growth_yoy_pct": 22, "ebitda_margin_change_pp": 1,
                "momentum_20d_pct": 3, "momentum_60d_pct": 4,
                "event_momentum_20d_pct": 2, "event_momentum_60d_pct": 3,
                "forward_return_20d_pct": 999,
            },
            {
                "symbol": "CCC", "isin": "INE000C01010",
                "revenue_growth_yoy_pct": 50, "pbt_pre_exceptional_growth_yoy_pct": 60,
                "pat_growth_yoy_pct": 55, "ebitda_margin_change_pp": -1,
                "momentum_20d_pct": 10, "momentum_60d_pct": 12,
                "event_momentum_20d_pct": 10, "event_momentum_60d_pct": 11,
            },
            {
                "symbol": "DDD", "isin": "INE000D01010",
                "revenue_growth_yoy_pct": 40, "pbt_pre_exceptional_growth_yoy_pct": -5,
                "pat_growth_yoy_pct": -4, "ebitda_margin_change_pp": 1,
                "momentum_20d_pct": 9, "momentum_60d_pct": 10,
                "event_momentum_20d_pct": 9, "event_momentum_60d_pct": 9,
            },
            {
                "symbol": "EEE", "isin": "INE000E01010",
                "revenue_growth_yoy_pct": 15, "pbt_pre_exceptional_growth_yoy_pct": 18,
                "pat_growth_yoy_pct": 16, "ebitda_margin_change_pp": 0,
                "momentum_20d_pct": 2, "momentum_60d_pct": -1,
                "event_momentum_20d_pct": 1, "event_momentum_60d_pct": -2,
            },
        ]

    def test_filters_reject_margin_profit_and_trend_failures(self):
        result = score_universe(self.rows, top_k=5)
        self.assertEqual({row["symbol"] for row in result["candidates"]}, {"AAA", "BBB"})
        self.assertEqual(result["current_eligible_count"], 2)
        self.assertEqual(result["historical_eligible_count"], 2)

    def test_future_outcomes_do_not_change_scores(self):
        first = score_universe(self.rows)
        changed = [dict(row, forward_return_20d_pct=1000000) for row in self.rows]
        second = score_universe(changed)
        first_scores = {r["symbol"]: r["current_rank_score"] for r in first["rows"]}
        second_scores = {r["symbol"]: r["current_rank_score"] for r in second["rows"]}
        self.assertEqual(first_scores, second_scores)

    def test_score_is_never_a_probability_or_predicted_return(self):
        result = score_universe(self.rows)
        self.assertIs(result["score_is_probability"], False)
        self.assertIs(result["predicted_return_allowed"], False)
        self.assertTrue(all(row["score_is_probability"] is False for row in result["rows"]))

    def test_missing_required_feature_fails_closed(self):
        bad = [dict(row) for row in self.rows]
        del bad[0]["pat_growth_yoy_pct"]
        with self.assertRaises(ValueError):
            score_universe(bad)

    def test_empty_universe_is_safe(self):
        result = score_universe([])
        self.assertEqual(result["status"], "empty_universe")
        self.assertEqual(result["candidates"], [])


if __name__ == "__main__":
    unittest.main()
