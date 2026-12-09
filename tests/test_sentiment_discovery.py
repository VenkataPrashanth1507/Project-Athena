from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from sentiment_discovery import build_payload


def source_payloads():
    universe = {"smallMidCapSymbols": 2, "smallCapSymbols": 1, "midCapSymbols": 1}
    vader = {
        "forecastDate": "2026-12-09",
        "generatedAt": "2026-12-09T15:30:00+00:00",
        "universe": universe,
        "collection": {
            "dailySnapshotEligible": True,
            "nseFeedManifestUpdatedAt": "2026-12-09T15:30:00+00:00",
        },
        "rows": [
            {
                "symbol": "AAA", "marketCapClass": "Small Cap",
                "sentimentMean5d": 0.65, "sentimentDelta24hVsPrior5d": 0.40,
                "positiveShare5d": 0.8, "articleCount5d": 4, "distinctSources5d": 3,
            },
            {
                "symbol": "BBB", "marketCapClass": "Mid Cap",
                "sentimentMean5d": -0.30, "sentimentDelta24hVsPrior5d": -0.20,
                "positiveShare5d": 0.1, "articleCount5d": 3, "distinctSources5d": 2,
            },
        ],
    }
    gdelt = {
        "forecastDate": "2026-12-09",
        "generatedAt": "2026-12-09T15:30:00+00:00",
        "universe": universe,
        "collection": {
            "dailySnapshotEligible": True,
            "latestAvailableBatchAt": "2026-12-09T15:30:00+00:00",
            "latestBatchFresh": True,
        },
        "rows": [
            {
                "symbol": "AAA", "marketCapClass": "Small Cap",
                "meanDocumentTone5d": 5.0, "documentToneDelta24hVsPrior5d": 1.5,
                "positiveToneShare5d": 0.75, "articleCount5d": 6, "distinctSources5d": 4,
            },
            {
                "symbol": "BBB", "marketCapClass": "Mid Cap",
                "meanDocumentTone5d": -3.0, "documentToneDelta24hVsPrior5d": -1.0,
                "positiveToneShare5d": 0.1, "articleCount5d": 2, "distinctSources5d": 1,
            },
        ],
    }
    return vader, gdelt


class SentimentDiscoveryTests(unittest.TestCase):
    def test_positive_confluence_candidate_is_ranked_without_forecast_claims(self):
        vader, gdelt = source_payloads()
        result = build_payload(
            vader,
            gdelt,
            datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc),
            min_cross_sectional_coverage=2,
        )
        self.assertEqual(result["status"], "research_only_available")
        self.assertEqual(result["coverage"]["tickerCount"], 2)
        self.assertEqual(result["coverage"]["twoSourceRankedConfluenceCount"], 2)
        self.assertEqual(result["candidates"][0]["symbol"], "AAA")
        self.assertEqual(result["confluenceCandidates"][0]["symbol"], "AAA")
        self.assertGreaterEqual(result["candidates"][0]["discoveryScore"], 0.60)
        self.assertEqual(result["candidates"][0]["sentimentDirection"], "bullish")
        self.assertIsNone(result["releaseControls"]["probabilities"])
        self.assertIsNone(result["releaseControls"]["predictedReturns"])
        self.assertFalse(result["releaseControls"]["paperTradeEligible"])

    def test_no_news_ticker_remains_unranked_not_neutral(self):
        vader, gdelt = source_payloads()
        vader["rows"][1]["sentimentMean5d"] = None
        vader["rows"][1]["sentimentDelta24hVsPrior5d"] = None
        vader["rows"][1]["positiveShare5d"] = None
        vader["rows"][1]["articleCount5d"] = 0
        gdelt["rows"][1]["meanDocumentTone5d"] = None
        gdelt["rows"][1]["documentToneDelta24hVsPrior5d"] = None
        gdelt["rows"][1]["positiveToneShare5d"] = None
        gdelt["rows"][1]["articleCount5d"] = 0

        result = build_payload(vader, gdelt, min_cross_sectional_coverage=2)
        bbb = next(row for row in result["rows"] if row["symbol"] == "BBB")

        self.assertEqual(bbb["coverageStatus"], "no_confident_sentiment")
        self.assertEqual(bbb["sentimentDirection"], "unavailable")
        self.assertIsNone(bbb["discoveryScore"])
        self.assertIsNone(bbb["sentimentRank"])

    def test_misaligned_dates_block_all_candidates(self):
        vader, gdelt = source_payloads()
        gdelt["forecastDate"] = "2026-12-08"
        result = build_payload(vader, gdelt, min_cross_sectional_coverage=2)
        self.assertEqual(result["status"], "blocked_misaligned_source_dates")
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["rows"], [])

    def test_misaligned_universes_block_all_candidates(self):
        vader, gdelt = source_payloads()
        gdelt["rows"].pop()
        result = build_payload(vader, gdelt, min_cross_sectional_coverage=2)
        self.assertEqual(result["status"], "blocked_misaligned_universes")
        self.assertEqual(result["candidates"], [])

    def test_matching_but_truncated_source_universes_are_blocked(self):
        vader, gdelt = source_payloads()
        vader["rows"].pop()
        gdelt["rows"].pop()
        result = build_payload(
            vader, gdelt, min_cross_sectional_coverage=2
        )
        self.assertEqual(result["status"], "blocked_incomplete_sources")
        self.assertEqual(result["candidates"], [])
        self.assertFalse(result["collection"]["dailySnapshotEligible"])
        self.assertTrue(any("complete declared" in item for item in result["blockers"]))

    def test_stale_or_partial_source_does_not_publish_candidate_list(self):
        vader, gdelt = source_payloads()
        gdelt["collection"]["dailySnapshotEligible"] = False
        result = build_payload(vader, gdelt, min_cross_sectional_coverage=2)
        self.assertEqual(result["status"], "blocked_incomplete_sources")
        self.assertFalse(result["collection"]["dailySnapshotEligible"])
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["confluenceCandidates"], [])

    def test_stale_source_snapshot_blocks_candidates_even_when_eligibility_flag_is_true(self):
        vader, gdelt = source_payloads()
        vader["generatedAt"] = "2026-12-09T08:00:00+00:00"
        result = build_payload(
            vader,
            gdelt,
            datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc),
            min_cross_sectional_coverage=2,
        )
        self.assertEqual(result["status"], "blocked_incomplete_sources")
        self.assertEqual(result["candidates"], [])
        self.assertFalse(result["collection"]["dailySnapshotEligible"])
        self.assertFalse(result["collection"]["sourceSnapshotFreshness"]["NSE disclosure"]["fresh"])

    def test_future_or_missing_source_generation_timestamp_blocks_candidates(self):
        for generated_at in ("2026-12-09T16:05:00+00:00", None):
            vader, gdelt = source_payloads()
            if generated_at is None:
                vader.pop("generatedAt")
            else:
                vader["generatedAt"] = generated_at
            result = build_payload(
                vader,
                gdelt,
                datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc),
                min_cross_sectional_coverage=2,
            )
            self.assertEqual(result["status"], "blocked_incomplete_sources")
            self.assertEqual(result["candidates"], [])
            self.assertFalse(result["collection"]["dailySnapshotEligible"])

    def test_stale_gdelt_batch_blocks_even_when_snapshot_itself_is_recent(self):
        vader, gdelt = source_payloads()
        gdelt["collection"]["latestAvailableBatchAt"] = "2026-12-09T14:00:00+00:00"
        result = build_payload(
            vader, gdelt,
            datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc),
            min_cross_sectional_coverage=2,
        )
        self.assertEqual(result["status"], "blocked_incomplete_sources")
        self.assertEqual(result["candidates"], [])
        self.assertFalse(result["collection"]["dailySnapshotEligible"])

    def test_stale_nse_collector_manifest_blocks_even_when_snapshot_is_recent(self):
        vader, gdelt = source_payloads()
        vader["collection"]["nseFeedManifestUpdatedAt"] = "2026-12-09T08:00:00+00:00"
        result = build_payload(
            vader, gdelt,
            datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc),
            min_cross_sectional_coverage=2,
        )
        self.assertEqual(result["status"], "blocked_incomplete_sources")
        self.assertEqual(result["candidates"], [])
        self.assertFalse(result["collection"]["dailySnapshotEligible"])

    def test_out_of_range_or_non_finite_source_values_are_ignored(self):
        vader, gdelt = source_payloads()
        gdelt["rows"][0]["meanDocumentTone5d"] = 1000.0
        gdelt["rows"][1]["positiveToneShare5d"] = float("nan")
        result = build_payload(
            vader,
            gdelt,
            datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc),
            min_cross_sectional_coverage=2,
        )
        rows = {row["symbol"]: row for row in result["rows"]}
        self.assertIsNone(rows["AAA"]["gdeltEvidence"]["meanDocumentTone5d"])
        self.assertIsNone(rows["BBB"]["gdeltEvidence"]["positiveToneShare5d"])
        self.assertIsNone(rows["AAA"]["componentPercentiles"]["gdeltLevel"])

    def test_conflicting_source_directions_are_flagged_as_mixed(self):
        vader, gdelt = source_payloads()
        vader["rows"][0]["sentimentMean5d"] = 0.5
        gdelt["rows"][0]["meanDocumentTone5d"] = -2.0
        result = build_payload(vader, gdelt, min_cross_sectional_coverage=2)
        aaa = next(row for row in result["rows"] if row["symbol"] == "AAA")
        self.assertEqual(aaa["sentimentDirection"], "mixed")
        self.assertNotIn(aaa, result["candidates"])

    def test_confluence_requires_both_sources_to_participate_in_the_rank(self):
        vader, gdelt = source_payloads()
        # One VADER-covered ticker is not a meaningful cross-section; GDELT has
        # enough coverage to rank, but the ticker must not be called confluence.
        for row in vader["rows"][1:]:
            row["sentimentMean5d"] = None
            row["sentimentDelta24hVsPrior5d"] = None
            row["positiveShare5d"] = None
        result = build_payload(
            vader, gdelt, min_cross_sectional_coverage=2
        )
        self.assertEqual(result["coverage"]["twoSourceEvidenceCount"], 1)
        self.assertEqual(result["coverage"]["twoSourceRankedConfluenceCount"], 0)
        self.assertEqual(result["confluenceCandidates"], [])

    def test_thin_cross_section_is_not_percentile_ranked(self):
        vader, gdelt = source_payloads()
        result = build_payload(
            vader,
            gdelt,
            datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc),
            min_cross_sectional_coverage=25,
        )
        self.assertEqual(result["status"], "no_rankable_sentiment_evidence")
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["confluenceCandidates"], [])
        self.assertTrue(all(row["discoveryScore"] is None for row in result["rows"]))

    def test_tied_values_get_same_average_percentile_score(self):
        vader, gdelt = source_payloads()
        vader["rows"][0]["sentimentMean5d"] = 0.1
        vader["rows"][1]["sentimentMean5d"] = 0.1
        result = build_payload(vader, gdelt, min_cross_sectional_coverage=2)
        rows = {row["symbol"]: row for row in result["rows"]}
        self.assertEqual(
            rows["AAA"]["componentPercentiles"]["vaderLevel"],
            rows["BBB"]["componentPercentiles"]["vaderLevel"],
        )


if __name__ == "__main__":
    unittest.main()
