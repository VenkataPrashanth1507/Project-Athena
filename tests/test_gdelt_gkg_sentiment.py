from __future__ import annotations

import csv
import io
import json
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from gdelt_gkg_sentiment import (
    GKG_COLUMN_COUNT,
    build_payload,
    build_company_alias_map,
    canonical_url,
    extract_organization_names,
    load_universe,
    map_organizations_to_security,
    normalize_org_name,
    parse_gkg_line,
    parse_gkg_zip,
)


def make_alias_map():
    universe = {"AAA": "Small Cap", "BBB": "Mid Cap"}
    security_master = {
        "ALPHALIMITED": {
            "symbol": "AAA", "isin": "INE123A01010",
            "series": "EQ", "companyName": "Alpha Limited",
        },
        "BETATECHNOLOGIES": {
            "symbol": "BBB", "isin": "INE123B01010",
            "series": "EQ", "companyName": "Beta Technologies Limited",
        },
        "LARGECORP": {
            "symbol": "CCC", "isin": "INE123C01010",
            "series": "EQ", "companyName": "Large Corp Limited",
        },
    }
    return universe, build_company_alias_map(universe, security_master)


def make_gkg_fields(
    *,
    record_id: str = "20261209150000-1",
    published: str = "20261209143000",
    url: str = "https://news.example/alpha-story?utm_source=feed",
    orgs: str = "Alpha Limited,100",
    tone: str = "4.2,7.5,3.3,0.6,0.1,0.1,450",
) -> list[str]:
    fields = [""] * GKG_COLUMN_COUNT
    fields[0] = record_id
    fields[1] = published
    fields[2] = "1"
    fields[3] = "news.example"
    fields[4] = url
    fields[13] = ""
    fields[14] = orgs
    fields[15] = tone
    return fields


class GdeltGkgSentimentTests(unittest.TestCase):
    def setUp(self):
        self.universe, self.alias_map = make_alias_map()

    def test_company_name_normalization_removes_legal_suffixes_only(self):
        self.assertEqual(
            normalize_org_name("The Alpha Limited"),
            "THE ALPHA",
        )
        self.assertEqual(
            normalize_org_name("Beta Technologies Pvt. Ltd."),
            "BETA TECHNOLOGIES",
        )

    def test_offset_aware_organizations_preferred_over_legacy_field(self):
        names = extract_organization_names(
            "Legacy Corp;Another Ltd",
            "Alpha Limited,100;Alpha Limited,450;Beta Technologies,900",
        )
        self.assertEqual(
            names,
            ["Alpha Limited", "Beta Technologies"],
        )

    def test_exact_company_match_links_single_security(self):
        security, error = map_organizations_to_security(
            ["Alpha Limited", "Reserve Bank of India"],
            self.alias_map,
        )
        self.assertIsNone(error)
        self.assertEqual(security["symbol"], "AAA")
        self.assertEqual(security["isin"], "INE123A01010")

    def test_multi_issuer_document_is_excluded(self):
        security, error = map_organizations_to_security(
            ["Alpha Limited", "Beta Technologies Limited"],
            self.alias_map,
        )
        self.assertIsNone(security)
        self.assertEqual(error, "multiple_small_mid_cap_issuers_in_document")

    def test_ambiguous_alias_does_not_guess(self):
        aliases = dict(self.alias_map)
        aliases["SHARED NAME"] = [
            {"symbol": "AAA", "isin": "INE123A01010"},
            {"symbol": "BBB", "isin": "INE123B01010"},
        ]
        security, error = map_organizations_to_security(["Shared Name"], aliases)
        self.assertIsNone(security)
        self.assertEqual(error, "ambiguous_company_name_alias")

    def test_parse_gkg_row_uses_publish_and_seen_timestamps(self):
        row = parse_gkg_line(make_gkg_fields(), "english", self.alias_map)
        self.assertIsNotNone(row)
        assert row is not None
        self.assertEqual(row["companySymbol"], "AAA")
        self.assertEqual(row["documentTone"], 4.2)
        self.assertEqual(row["positiveScore"], 7.5)
        self.assertEqual(row["negativeScore"], 3.3)
        self.assertEqual(row["wordCount"], 450)
        self.assertEqual(row["publishedAt"], "2026-12-09T14:30:00+00:00")
        self.assertEqual(row["seenAt"], "2026-12-09T15:00:00+00:00")
        self.assertEqual(row["availableAt"], "2026-12-09T15:00:00+00:00")
        self.assertNotIn("body", row)
        self.assertNotIn("title", row)

    def test_publication_after_gdelt_seen_time_is_rejected(self):
        fields = make_gkg_fields(
            record_id="20261209150000-1",
            published="20261209151500",
        )
        self.assertIsNone(parse_gkg_line(fields, "english", self.alias_map))

    def test_non_http_url_is_rejected(self):
        fields = make_gkg_fields(url="javascript:alert(1)")
        self.assertIsNone(parse_gkg_line(fields, "english", self.alias_map))

    def test_tone_outside_documented_bounds_is_rejected(self):
        fields = make_gkg_fields(tone="100.1,10,0,0.1,0.1,0.1,300")
        self.assertIsNone(parse_gkg_line(fields, "english", self.alias_map))

    def test_zip_parser_reads_gkg_21_tab_delimited_file(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("sample.gkg.csv", "\t".join(make_gkg_fields()) + "\n")
        rows = parse_gkg_zip(buffer.getvalue(), "english", self.alias_map)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["companySymbol"], "AAA")

    def test_full_universe_media_tone_rows_preserve_no_news_as_null(self):
        row = parse_gkg_line(make_gkg_fields(), "english", self.alias_map)
        assert row is not None
        manifest = {
            "updatedAt": "2026-12-09T15:55:00+00:00",
            "streamStatus": {
                "english": {
                    "status": "ok",
                    "downloadedSlots": 1,
                    "latestAvailableBatch": "20261209154500",
                    "coverageStartBatch": "20261203150000",
                },
                "translation": {"status": "partial", "downloadedSlots": 1},
            },
        }
        payload = build_payload(
            [row],
            self.universe,
            datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc),
            manifest,
        )
        stock_rows = {item["symbol"]: item for item in payload["rows"]}
        self.assertEqual(set(stock_rows), {"AAA", "BBB"})
        self.assertEqual(stock_rows["AAA"]["coverageStatus"], "media_news_available")
        self.assertEqual(stock_rows["AAA"]["meanDocumentTone5d"], 4.2)
        self.assertEqual(stock_rows["BBB"]["coverageStatus"], "no_confident_media_news")
        self.assertIsNone(stock_rows["BBB"]["meanDocumentTone5d"])
        self.assertTrue(payload["collection"]["dailySnapshotEligible"])
        self.assertIn("GDELT Project", payload["sourceAttribution"])

    def test_future_article_is_excluded_by_forecast_cutoff(self):
        row = parse_gkg_line(
            make_gkg_fields(record_id="20261209170000-1", published="20261209163000"),
            "english", self.alias_map,
        )
        assert row is not None
        payload = build_payload(
            [row],
            self.universe,
            datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc),
            {"updatedAt": "2026-12-09T15:55:00+00:00", "streamStatus": {
                "english": {"status": "ok", "downloadedSlots": 1, "latestAvailableBatch": "20261209154500"}
            }},
        )
        aaa = next(item for item in payload["rows"] if item["symbol"] == "AAA")
        self.assertEqual(aaa["articleCount5d"], 0)
        self.assertIsNone(aaa["meanDocumentTone5d"])

    def test_daily_snapshot_requires_fresh_complete_english_stream_and_six_day_warmup(self):
        row = parse_gkg_line(make_gkg_fields(), "english", self.alias_map)
        assert row is not None
        cutoff = datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc)
        stale = build_payload(
            [row], self.universe, cutoff,
            {"updatedAt": "2026-12-08T15:00:00+00:00", "streamStatus": {
                "english": {
                    "status": "ok", "downloadedSlots": 1,
                    "latestAvailableBatch": "20261209154500",
                    "coverageStartBatch": "20261201150000",
                }
            }},
        )
        partial = build_payload(
            [row], self.universe, cutoff,
            {"updatedAt": "2026-12-09T15:55:00+00:00", "streamStatus": {
                "english": {
                    "status": "partial", "downloadedSlots": 1,
                    "latestAvailableBatch": "20261209154500",
                    "coverageStartBatch": "20261201150000",
                }
            }},
        )
        fresh_but_warming_up = build_payload(
            [row], self.universe, cutoff,
            {"updatedAt": "2026-12-09T15:55:00+00:00", "streamStatus": {
                "english": {
                    "status": "ok", "downloadedSlots": 1,
                    "latestAvailableBatch": "20261209154500",
                    "coverageStartBatch": "20261209150000",
                }
            }},
        )
        warmed_up = build_payload(
            [row], self.universe, cutoff,
            {"updatedAt": "2026-12-09T15:55:00+00:00", "streamStatus": {
                "english": {
                    "status": "ok", "downloadedSlots": 1,
                    "latestAvailableBatch": "20261209154500",
                    "coverageStartBatch": "20261203150000",
                }
            }},
        )
        self.assertFalse(stale["collection"]["dailySnapshotEligible"])
        self.assertFalse(partial["collection"]["dailySnapshotEligible"])
        self.assertFalse(fresh_but_warming_up["collection"]["dailySnapshotEligible"])
        self.assertFalse(fresh_but_warming_up["collection"]["sixDayLookbackComplete"])
        self.assertTrue(warmed_up["collection"]["dailySnapshotEligible"])
        self.assertTrue(warmed_up["collection"]["sixDayLookbackComplete"])

    def test_latest_gdelt_batch_must_be_recent_and_not_future_dated(self):
        row = parse_gkg_line(make_gkg_fields(), "english", self.alias_map)
        assert row is not None
        cutoff = datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc)

        def payload_for(latest_batch):
            return build_payload(
                [row],
                self.universe,
                cutoff,
                {
                    "updatedAt": "2026-12-09T15:55:00+00:00",
                    "streamStatus": {
                        "english": {
                            "status": "ok",
                            "downloadedSlots": 1,
                            "latestAvailableBatch": latest_batch,
                            "coverageStartBatch": "20261203000000",
                        }
                    },
                },
            )

        stale = payload_for("20261209134500")
        future = payload_for("20261209161500")
        fresh = payload_for("20261209154500")

        self.assertFalse(stale["collection"]["latestBatchFresh"])
        self.assertFalse(stale["collection"]["dailySnapshotEligible"])
        self.assertFalse(future["collection"]["latestBatchFresh"])
        self.assertFalse(future["collection"]["dailySnapshotEligible"])
        self.assertTrue(fresh["collection"]["latestBatchFresh"])
        self.assertTrue(fresh["collection"]["dailySnapshotEligible"])

    def test_missing_latest_gdelt_batch_fails_closed(self):
        row = parse_gkg_line(make_gkg_fields(), "english", self.alias_map)
        assert row is not None
        payload = build_payload(
            [row],
            self.universe,
            datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc),
            {"updatedAt": "2026-12-09T15:55:00+00:00", "streamStatus": {
                "english": {
                    "status": "ok", "downloadedSlots": 1,
                    "coverageStartBatch": "20261203000000",
                }
            }},
        )
        self.assertFalse(payload["collection"]["latestBatchFresh"])
        self.assertFalse(payload["collection"]["dailySnapshotEligible"])

    def test_url_canonicalization_removes_tracking_parameters_only(self):
        canonical = canonical_url(
            "https://news.example/story?id=17&utm_source=mail&fbclid=abc"
        )
        self.assertEqual(canonical, "https://news.example/story?id=17")

    def test_load_universe_excludes_large_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "universe.json"
            path.write_text(json.dumps({
                "AAA": "Small Cap", "BBB": "Mid Cap", "CCC": "Large Cap"
            }), encoding="utf-8")
            self.assertEqual(
                load_universe(path),
                {"AAA": "Small Cap", "BBB": "Mid Cap"},
            )


if __name__ == "__main__":
    unittest.main()
