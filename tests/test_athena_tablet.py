from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from athena_tablet import parse_utc, select_active_run, select_dispatched_run, select_followup_run


class AthenaTabletControllerTests(unittest.TestCase):
    def test_parse_utc_accepts_gh_z_timestamp(self):
        value = parse_utc("2026-12-11T10:15:00Z")
        self.assertEqual(value, datetime(2026, 12, 11, 10, 15, tzinfo=timezone.utc))

    def test_parse_utc_rejects_invalid_input(self):
        self.assertIsNone(parse_utc("not-a-date"))
        self.assertIsNone(parse_utc(None))

    def test_selects_only_new_main_workflow_dispatch(self):
        start = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
        runs = [
            {"databaseId": 1, "event": "schedule", "headBranch": "main",
             "createdAt": "2026-12-11T10:01:00Z"},
            {"databaseId": 2, "event": "workflow_dispatch", "headBranch": "feature/x",
             "createdAt": "2026-12-11T10:02:00Z"},
            {"databaseId": 3, "event": "workflow_dispatch", "headBranch": "main",
             "createdAt": "2026-12-11T09:59:00Z"},
            {"databaseId": 4, "event": "workflow_dispatch", "headBranch": "main",
             "createdAt": "2026-12-11T10:03:00Z"},
            {"databaseId": 5, "event": "workflow_dispatch", "headBranch": "main",
             "createdAt": "2026-12-11T10:04:00Z"},
        ]
        # A recently completed run seen before dispatch must never be mistaken
        # for the new run merely because its timestamp is inside the clock window.
        selected = select_dispatched_run(runs, start, previously_seen_ids={"4"})
        self.assertEqual(selected["databaseId"], 5)

    def test_excludes_every_previously_seen_dispatch(self):
        start = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
        runs = [
            {"databaseId": 4, "event": "workflow_dispatch", "headBranch": "main",
             "createdAt": "2026-12-11T10:01:00Z"}
        ]
        self.assertIsNone(select_dispatched_run(runs, start, previously_seen_ids={"4"}))

    def test_reuses_existing_active_main_run_without_duplicate_dispatch(self):
        runs = [
            {"databaseId": 7, "headBranch": "feature/x", "status": "in_progress",
             "createdAt": "2026-12-11T10:05:00Z"},
            {"databaseId": 8, "headBranch": "main", "status": "completed",
             "createdAt": "2026-12-11T10:06:00Z"},
            {"databaseId": 9, "headBranch": "main", "status": "in_progress",
             "createdAt": "2026-12-11T10:07:00Z"},
        ]
        selected = select_active_run(runs)
        self.assertEqual(selected["databaseId"], 9)

    def test_selects_only_new_upstox_workflow_run_after_eod(self):
        start = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
        runs = [
            {"databaseId": 10, "event": "schedule", "headBranch": "main",
             "createdAt": "2026-12-11T10:05:00Z"},
            {"databaseId": 11, "event": "workflow_run", "headBranch": "feature/x",
             "createdAt": "2026-12-11T10:06:00Z"},
            {"databaseId": 12, "event": "workflow_run", "headBranch": "main",
             "createdAt": "2026-12-11T09:59:00Z"},
            {"databaseId": 13, "event": "workflow_run", "headBranch": "main",
             "createdAt": "2026-12-11T10:07:00Z"},
            {"databaseId": 14, "event": "workflow_run", "headBranch": "main",
             "createdAt": "2026-12-11T10:08:00Z"},
        ]
        selected = select_followup_run(runs, start)
        self.assertEqual(selected["databaseId"], 14)

    def test_no_upstox_followup_returns_none(self):
        self.assertIsNone(select_followup_run([
            {"databaseId": 10, "event": "schedule", "headBranch": "main",
             "createdAt": "2026-12-11T10:05:00Z"}
        ], datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)))

    def test_no_active_run_returns_none(self):
        self.assertIsNone(select_active_run([
            {"databaseId": 1, "headBranch": "main", "status": "completed",
             "createdAt": "2026-12-11T10:07:00Z"}
        ]))
 
    def test_recognizes_both_github_in_progress_spellings(self):
        for status in ("in_progress", "inProgress"):
            selected = select_active_run([
                {"databaseId": status, "headBranch": "main", "status": status,
                 "createdAt": "2026-12-11T10:07:00Z"}
            ])
            self.assertIsNotNone(selected)


if __name__ == "__main__":
    unittest.main()
