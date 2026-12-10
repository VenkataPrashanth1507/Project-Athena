from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from stock_sentiment_engine import (
    build,
    build_payload,
    deduplicate_company_events,
    load_universe,
    score_events,
    SentimentIntensityAnalyzer,
)


class FakeVader:
    def polarity_scores(self, text: str) -> dict[str, float]:
        lowered = text.lower()
        if "loss" in lowered or "default" in lowered:
            return {"pos": 0.0, "neg": 0.8, "neu": 0.2, "compound": -0.7}
        if "record profit" in lowered or "wins large order" in lowered:
            return {"pos": 0.8, "neg": 0.0, "neu": 0.2, "compound": 0.7}
        return {"pos": 0.1, "neg": 0.1, "neu": 0.8, "compound": 0.0}


def event(
    symbol: str = "AAA",
    *,
    title: str = "Company reports record profit growth",
    published: str = "2026-12-09T08:00:00+00:00",
    collected: str = "2026-12-09T09:00:00+00:00",
    match_status: str = "exact_company_name",
    url: str = "https://nse.example/announcement/1",
    event_id: str = "event-1",
) -> dict:
    return {
        "eventId": event_id,
        "feedName": "announcements",
        "sourceHost": "nseindia.com",
        "sourceUrl": url,
        "title": title,
        "description": "Issuer disclosure",
        "publishedAt": published,
        "collectedAt": collected,
        "issuerMatchStatus": match_status,
        "issuers": [{
            "symbol": symbol,
            "series": "EQ" if match_status != "single_symbol_token" else None,
            "isin": "INE123A01010" if match_status == "exact_company_name" else None,
            "companyName": "Alpha Limited",
        }],
        "eventCategory": "earnings",
    }


class StockSentimentEngineTests(unittest.TestCase):
    def setUp(self):
        self.analyzer = FakeVader()
        self.universe = {"AAA": "Small Cap", "BBB": "Mid Cap"}

    def test_scores_only_single_confident_issuer_and_preserves_time(self):
        direct = event()
        ambiguous = event(
            symbol="BBB",
            match_status="multiple_symbol_tokens_review",
            event_id="ambiguous",
            url="https://nse.example/announcement/2",
        )
        missing_time = event(
            event_id="missing-time",
            published="",
            url="https://nse.example/announcement/3",
        )

        scored = score_events([direct, ambiguous, missing_time], self.analyzer)

        self.assertEqual(len(scored), 2)
        linked = next(row for row in scored if row["eventId"] == "event-1")
        self.assertEqual(linked["companySymbol"], "AAA")
        self.assertEqual(linked["issuerMatchConfidence"], "high")
        self.assertEqual(linked["availableAt"], "2026-12-09T09:00:00+00:00")
        self.assertEqual(linked["sentimentLabel"], "positive")
        unresolved = next(row for row in scored if row["eventId"] == "ambiguous")
        self.assertIsNone(unresolved["companySymbol"])
        self.assertEqual(unresolved["issuerMatchConfidence"], "unresolved")

    @unittest.skipIf(SentimentIntensityAnalyzer is None, "VADER package is not installed")
    def test_installed_vader_returns_bounded_compound_scores(self):
        from stock_sentiment_engine import create_analyzer
        analyzer = create_analyzer()
        scored = score_events([event()], analyzer)
        self.assertEqual(len(scored), 1)
        self.assertGreaterEqual(scored[0]["compound"], -1.0)
        self.assertLessEqual(scored[0]["compound"], 1.0)
        self.assertIn(scored[0]["sentimentLabel"], {"positive", "negative", "neutral"})

    def test_full_universe_rows_keep_no_news_as_null_not_neutral(self):
        scored = score_events([event()], self.analyzer)
        payload = build_payload(
            scored,
            self.universe,
            datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc),
        )
        rows = {row["symbol"]: row for row in payload["rows"]}

        self.assertEqual(set(rows), {"AAA", "BBB"})
        self.assertEqual(rows["AAA"]["coverageStatus"], "active_company_news")
        self.assertAlmostEqual(rows["AAA"]["sentimentMean24h"], 0.7)
        self.assertEqual(rows["BBB"]["coverageStatus"], "no_confident_company_news")
        self.assertIsNone(rows["BBB"]["sentimentMean24h"])
        self.assertIsNone(rows["BBB"]["positiveShare5d"])
        self.assertEqual(payload["universe"]["smallMidCapSymbols"], 2)

    def test_late_collected_historical_news_is_not_backdated(self):
        old_publication = event(
            published="2026-12-02T08:00:00+00:00",
            collected="2026-12-10T09:00:00+00:00",
        )
        scored = score_events([old_publication], self.analyzer)
        payload = build_payload(
            scored,
            self.universe,
            datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc),
        )
        rows = {row["symbol"]: row for row in payload["rows"]}
        self.assertEqual(rows["AAA"]["articleCount5d"], 0)
        self.assertIsNone(rows["AAA"]["sentimentMean5d"])

    def test_old_company_news_does_not_mark_current_five_day_coverage_available(self):
        old = event(
            published="2026-12-02T08:00:00+00:00",
            collected="2026-12-02T09:00:00+00:00",
        )
        payload = build_payload(
            score_events([old], self.analyzer),
            self.universe,
            datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(payload["status"], "no_confident_company_news")
        self.assertEqual(payload["coverage"]["symbolsWithCompanyNews5d"], 0)
        self.assertEqual(payload["coverage"]["deduplicatedCompanyLinkedArticlesInLedger"], 1)

    def test_same_boilerplate_without_url_is_not_deduplicated_across_issuers(self):
        first = event(symbol="AAA", url="", event_id="aaa")
        second = event(symbol="BBB", url="", event_id="bbb")
        scored = score_events([first, second], self.analyzer)
        deduplicated = deduplicate_company_events(
            scored, self.universe, datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
        )
        self.assertEqual(len(deduplicated), 2)
        self.assertEqual({row["companySymbol"] for row in deduplicated}, {"AAA", "BBB"})

    def test_future_available_news_is_excluded_until_cutoff(self):
        future = event(collected="2026-12-09T16:00:00+00:00")
        scored = score_events([future], self.analyzer)
        payload = build_payload(
            scored,
            self.universe,
            datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc),
        )
        rows = {row["symbol"]: row for row in payload["rows"]}
        self.assertEqual(rows["AAA"]["articleCount5d"], 0)

    def test_syndicated_duplicate_url_is_counted_once(self):
        first = event(event_id="first", url="https://nse.example/shared?utm_source=feed")
        duplicate = event(
            event_id="duplicate",
            title="Company reports record profit growth (copy)",
            url="https://nse.example/shared?utm_source=copy",
            match_status="single_symbol_token",
        )
        scored = score_events([first, duplicate], self.analyzer)
        deduplicated = deduplicate_company_events(
            scored, self.universe, datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
        )
        self.assertEqual(len(deduplicated), 1)
        self.assertEqual(deduplicated[0]["issuerMatchConfidence"], "high")

    def test_no_news_and_no_eligible_issuer_does_not_fake_coverage(self):
        ambiguous = event(match_status="multiple_symbol_tokens_review")
        payload = build_payload(
            score_events([ambiguous], self.analyzer),
            self.universe,
            datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(payload["coverage"]["symbolsWithCompanyNews5d"], 0)
        self.assertEqual(payload["status"], "no_confident_company_news")

    def test_load_universe_excludes_large_caps(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "universe.json"
            path.write_text(json.dumps({
                "AAA": "Small Cap", "BBB": "Mid Cap", "CCC": "Large Cap"
            }), encoding="utf-8")
            self.assertEqual(
                load_universe(path),
                {"AAA": "Small Cap", "BBB": "Mid Cap"},
            )

    def test_stale_collector_manifest_does_not_freeze_daily_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            events_path = root / "events.jsonl"
            events_path.write_text("", encoding="utf-8")
            universe_path = root / "universe.json"
            universe_path.write_text(json.dumps(self.universe), encoding="utf-8")
            manifest_path = root / "manifest.json"
            manifest_path.write_text(json.dumps({
                "updatedAt": "2026-12-08T15:00:00+00:00",
                "feedStatus": {"announcements": {"status": "ok"}},
            }), encoding="utf-8")
            output_dir = root / "sentiment"
            cutoff = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)

            result = build(events_path, universe_path, output_dir, cutoff, self.analyzer)

            daily = output_dir / "daily" / "2026-12-09.json"
            self.assertFalse(daily.exists())
            self.assertFalse(result["collection"]["dailySnapshotEligible"])

            manifest_path.write_text(json.dumps({
                "updatedAt": "2026-12-09T15:05:00+00:00",
                "feedStatus": {"announcements": {"status": "ok"}},
            }), encoding="utf-8")
            result = build(
                events_path, universe_path, output_dir,
                datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc),
                self.analyzer,
            )
            self.assertTrue(daily.exists())
            self.assertTrue(result["collection"]["dailySnapshotEligible"])

    def test_build_writes_current_and_immutable_daily_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            events_path = root / "events.jsonl"
            events_path.write_text(
                json.dumps(event()) + "\n", encoding="utf-8"
            )
            universe_path = root / "universe.json"
            universe_path.write_text(
                json.dumps(self.universe), encoding="utf-8"
            )
            (root / "manifest.json").write_text(json.dumps({
                "updatedAt": "2026-12-09T15:00:00+00:00",
                "feedStatus": {"announcements": {"status": "ok"}},
            }), encoding="utf-8")
            output_dir = root / "sentiment"
            cutoff = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)

            first = build(events_path, universe_path, output_dir, cutoff, self.analyzer)
            daily = output_dir / "daily" / "2026-12-09.json"
            self.assertTrue(daily.is_file())
            original_snapshot = daily.read_text(encoding="utf-8")

            later = build(
                events_path, universe_path, output_dir,
                datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc),
                self.analyzer,
            )
            self.assertTrue((output_dir / "current.json").is_file())
            self.assertTrue((output_dir / "scored_events.jsonl").is_file())
            self.assertEqual(daily.read_text(encoding="utf-8"), original_snapshot)
            self.assertEqual(first["forecastDate"], later["forecastDate"])


if __name__ == "__main__":
    unittest.main()
