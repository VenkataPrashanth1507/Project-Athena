from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from collect_amfi_history import SNAPSHOTS


class AmfiSnapshotCatalogTests(unittest.TestCase):
    def test_catalog_has_all_officially_linked_half_year_snapshots(self):
        expected = [
            "2017H2", "2018H1", "2018H2", "2019H1", "2019H2",
            "2020H1", "2020H2", "2021H1", "2021H2", "2022H1",
            "2022H2", "2023H1", "2023H2", "2024H1", "2024H2",
            "2025H1", "2025H2", "2026H1",
        ]
        self.assertEqual([item["id"] for item in SNAPSHOTS], expected)

    def test_snapshot_ids_dates_urls_and_filenames_are_unique(self):
        self.assertEqual(len({item["id"] for item in SNAPSHOTS}), len(SNAPSHOTS))
        self.assertEqual(len({item["data_as_of"] for item in SNAPSHOTS}), len(SNAPSHOTS))
        self.assertEqual(len({item["url"] for item in SNAPSHOTS}), len(SNAPSHOTS))
        self.assertEqual(len({item["filename"] for item in SNAPSHOTS}), len(SNAPSHOTS))
        self.assertEqual(
            [item["data_as_of"] for item in SNAPSHOTS],
            sorted(item["data_as_of"] for item in SNAPSHOTS),
        )
        for item in SNAPSHOTS:
            self.assertTrue(item["url"].startswith("https://"))
            self.assertIn("amfiindia.com", item["url"])


if __name__ == "__main__":
    unittest.main()
