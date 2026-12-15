import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_daily_focus_list import _version_suffix


class DailyFocusArchiveVersionTests(unittest.TestCase):
    def test_v31_uses_separate_focus_and_rank_archive_suffix(self):
        self.assertEqual(_version_suffix("athena-v3.1"), "-v3.1")

    def test_v32_uses_separate_focus_and_rank_archive_suffix(self):
        self.assertEqual(_version_suffix("athena-v3.2"), "-v3.2")

    def test_legacy_rankers_keep_unversioned_archive_suffix(self):
        self.assertEqual(_version_suffix("legacy-v3.0"), "")
        self.assertEqual(_version_suffix(None), "")


if __name__ == "__main__":
    unittest.main()
