from __future__ import annotations

import base64
import gzip
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from prepare_authorized_corporate_actions import decode_export, main


class PrepareAuthorisedCorporateActionsTests(unittest.TestCase):
    def test_decode_export_accepts_gzip_base64_payload(self):
        source = b'{"source":"NSE_AUTHORISED_EXPORT","actions":[]}'
        encoded = base64.b64encode(gzip.compress(source)).decode("ascii")
        self.assertEqual(decode_export(encoded), source)

    def test_decode_export_rejects_uncompressed_or_invalid_payload(self):
        with self.assertRaises(Exception):
            decode_export("not-a-valid-base64-gzip")

    def test_decode_export_enforces_github_secret_size_limit(self):
        from prepare_authorized_corporate_actions import MAX_SECRET_BYTES
        with self.assertRaisesRegex(RuntimeError, "size_limit"):
            decode_export("A" * (MAX_SECRET_BYTES + 1))

    def test_missing_private_evidence_keeps_ledger_absent_and_fails_closed(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "build" / "athena-audit"
            ledger = out / "verified_corporate_actions.json"
            ledger.parent.mkdir(parents=True)
            ledger.write_text('{"fake":true}', encoding="utf-8")
            rights = root / "data" / "rights" / "data_use_authorisations.json"
            with patch.dict("os.environ", {
                "ATHENA_DATA_USE_AUTHORIZATIONS_JSON": "",
                "ATHENA_CORPORATE_ACTIONS_EXPORT_GZIP_B64": "",
            }, clear=False), \
                 patch("prepare_authorized_corporate_actions.OUT", out), \
                 patch("prepare_authorized_corporate_actions.RIGHTS_PATH", rights), \
                 patch("prepare_authorized_corporate_actions.LEDGER_PATH", ledger), \
                 patch("prepare_authorized_corporate_actions.SUMMARY_PATH", out / "summary.json"):
                self.assertEqual(main(), 0)
            self.assertFalse(ledger.exists())
            report = json.loads((out / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "blocked_missing_authorised_evidence")
            self.assertFalse(report["corporate_action_coverage_verified"])


if __name__ == "__main__":
    unittest.main()
