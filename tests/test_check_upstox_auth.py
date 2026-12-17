import unittest

from scripts.check_upstox_auth import (
    extract_error_code, select_probe_candidates, unresolved_isins_from_manifest,
    should_run_standalone_historical_probe,
)


class UpstoxErrorCodeTests(unittest.TestCase):
    def test_standalone_history_probe_is_off_by_default(self):
        self.assertFalse(should_run_standalone_historical_probe({}))
        self.assertFalse(should_run_standalone_historical_probe({
            "ATHENA_RUN_HISTORICAL_ISIN_PROBE": "false"
        }))

    def test_standalone_history_probe_is_explicitly_opt_in(self):
        for value in ("1", "true", "YES", "on"):
            self.assertTrue(should_run_standalone_historical_probe({
                "ATHENA_RUN_HISTORICAL_ISIN_PROBE": value
            }))

    def test_manifest_unresolved_sets_are_combined_and_normalized(self):
        self.assertEqual(
            unresolved_isins_from_manifest({
                "unmatched_historical_isins": ["ine123a01010", "INE456A01010"],
                "suspended_master_nse_eq_missing": ["INE456A01010", "INE789A01010"],
                "failed_isins": ["INE123A01010", "INE456A01010", "INE789A01010"],
            }),
            {"INE123A01010", "INE456A01010", "INE789A01010"},
        )

    def test_manifest_fails_when_category_lists_do_not_cover_all_failed_isins(self):
        with self.assertRaises(ValueError):
            unresolved_isins_from_manifest({
                "unmatched_historical_isins": ["INE123A01010"],
                "suspended_master_nse_eq_missing": [],
                "failed_isins": ["INE123A01010", "INE456A01010"],
            })

    def test_manifest_requires_all_three_unresolved_lists(self):
        with self.assertRaises(ValueError):
            unresolved_isins_from_manifest({
                "unmatched_historical_isins": [],
                "suspended_master_nse_eq_missing": [],
            })

    def test_probe_selects_only_failed_universe_targets(self):
        historical = {
            "INE123A01010": "AAA",
            "INE456A01010": "BBB",
            "INE789A01010": "CCC",
        }
        result = select_probe_candidates(
            historical,
            {"INE789A01010"},
            {"INE123A01010", "INE789A01010"},
            1000,
        )
        self.assertEqual(result["candidate_isins"], 1)
        self.assertEqual(result["unresolved_isins_now_in_current_master"], 1)
        self.assertEqual(result["candidates"], [("INE123A01010", "AAA")])

    def test_probe_targets_all_unresolved_instead_of_first_arbitrary_slice(self):
        historical = {
            f"INE{i:09d}": f"SYM{i}"
            for i in range(1, 401)
        }
        unresolved = {f"INE{i:09d}" for i in range(250, 401)}
        result = select_probe_candidates(
            historical, set(), unresolved, probe_limit=1000
        )
        self.assertEqual(result["targeted_unresolved_isins"], 151)
        self.assertEqual(result["candidate_isins"], 151)
        self.assertEqual(len(result["candidates"]), 151)
        self.assertEqual(result["unprobed_candidates"], 0)

    def test_probe_limit_reports_remaining_candidates_truthfully(self):
        historical = {
            f"INE{i:09d}": f"SYM{i}"
            for i in range(1, 401)
        }
        unresolved = {f"INE{i:09d}" for i in range(250, 401)}
        result = select_probe_candidates(
            historical, set(), unresolved, probe_limit=100
        )
        self.assertEqual(result["candidate_isins"], 151)
        self.assertEqual(len(result["candidates"]), 100)
        self.assertEqual(result["unprobed_candidates"], 51)

    def test_newly_current_isin_no_longer_requires_legacy_probe(self):
        result = select_probe_candidates(
            {"INE123A01010": "ABC", "INE456A01010": "XYZ"},
            {"INE456A01010"},
            {"INE123A01010", "INE456A01010"},
            probe_limit=1000,
        )
        self.assertEqual(result["unresolved_isins_now_in_current_master"], 1)
        self.assertEqual(result["unresolved_isins_without_probeable_symbol"], 0)
        self.assertEqual(result["candidate_isins"], 1)
        self.assertEqual(result["candidates"], [("INE123A01010", "ABC")])
    def test_extracts_provider_error_code(self):
        self.assertEqual(
            extract_error_code({"errors": [{"errorCode": "UDAPI100011"}]}),
            "UDAPI100011",
        )

    def test_extracts_nested_error_code(self):
        self.assertEqual(
            extract_error_code({"error": {"code": "UDAPI100011"}}),
            "UDAPI100011",
        )

    def test_ignores_untrusted_or_unbounded_error_text(self):
        self.assertIsNone(extract_error_code({"error": {"message": "invalid instrument"}}))
        self.assertIsNone(extract_error_code({"error": {"code": "x" * 100}}))
        self.assertIsNone(extract_error_code(None))


if __name__ == "__main__":
    unittest.main()
