from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "athena-upstox-private-corpus.yml"


class UpstoxOnlyCorpusGateTests(unittest.TestCase):
    def test_training_requires_complete_zero_missing_exact_match_corpus(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        gate = source.split("ready = (", 1)[1].split(")", 1)[0]
        self.assertIn('corpus.get("status") == "complete"', gate)
        self.assertIn("processed == matched", gate)
        self.assertIn("missing == 0", gate)
        self.assertNotIn('corpus.get("status") in {"complete", "partial"}', gate)

    def test_corporate_action_step_does_not_import_retired_exchange_export(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertNotIn("Load authorised NSE export", source)
        self.assertNotIn("prepare_authorized_corporate_actions.py", source)
        self.assertNotIn("ATHENA_CORPORATE_ACTIONS_EXPORT_GZIP_B64", source)

    def test_upstox_is_the_only_price_history_provider_in_workflow(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("scripts/sync_upstox_private.py", source)
        self.assertNotIn("bhavcopy", source.lower())
        self.assertNotIn("nse_corporate_actions.py", source)


if __name__ == "__main__":
    unittest.main()
