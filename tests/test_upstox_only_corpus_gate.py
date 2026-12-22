from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "athena-upstox-private-corpus.yml"


class UpstoxOnlyCorpusGateTests(unittest.TestCase):
    def test_training_requires_exact_complete_zero_missing_corpus(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn('corpus.get("status") == "complete"', source)
        self.assertIn("matched == universe", source)
        self.assertIn("processed == matched", source)
        self.assertIn("missing == 0", source)
        self.assertIn("without_history == 0", source)
        self.assertIn("candle_api_errors == 0", source)
        self.assertIn("corporate_action_api_errors == 0", source)
        self.assertIn("corpus_from <= requested_from", source)
        self.assertNotIn('corpus.get("status") in {"complete", "partial"}', source)

    def test_ranker_requires_verified_panel_and_full_session_sequence(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("id: panel_gate", source)
        self.assertIn("corporate_action_coverage_verified", source)
        self.assertIn("session_sequence_audit", source)
        self.assertIn("steps.panel_gate.outputs.panel_ready == 'true'", source)

    def test_workflow_has_no_retired_exchange_corporate_action_export(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertNotIn("Load authorised NSE export", source)
        self.assertNotIn("prepare_authorized_corporate_actions.py", source)
        self.assertNotIn("ATHENA_CORPORATE_ACTIONS_EXPORT_GZIP_B64", source)

    def test_workflow_has_only_upstox_history_ingestion(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("scripts/sync_upstox_private.py", source)
        self.assertNotIn("bhavcopy", source.lower())
        self.assertNotIn("nse_corporate_actions.py", source)
        self.assertNotIn("BSE", source)


if __name__ == "__main__":
    unittest.main()
