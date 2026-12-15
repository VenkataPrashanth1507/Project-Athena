from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_audited_training_panel import add_universe_context_features, validate_action_coverage_rights


class AuditedPanelContextFeatureTests(unittest.TestCase):
    def test_broad_market_and_cap_bucket_proxies_are_not_index_or_sector_labels(self):
        dates = pd.bdate_range("2025-01-01", periods=20)
        rows = []
        for i, day in enumerate(dates):
            rows.extend([
                {"DATE": day, "SYMBOL": "SMALL", "SERIES": "EQ",
                 "MARKET_CAP_CLASS": "Small Cap", "RET1": 0.01 + i / 1000,
                 "RET5": 0.10},
                {"DATE": day, "SYMBOL": "MID", "SERIES": "EQ",
                 "MARKET_CAP_CLASS": "Mid Cap", "RET1": -0.01 + i / 2000,
                 "RET5": 0.30},
            ])
        source = pd.DataFrame(rows)
        out = add_universe_context_features(source)
        latest = out.loc[out["DATE"].eq(dates[-1])].set_index("SYMBOL")
        self.assertAlmostEqual(latest.loc["SMALL", "BROAD_MARKET_RET5"], 0.20)
        self.assertAlmostEqual(latest.loc["MID", "BROAD_MARKET_RET5"], 0.20)
        self.assertAlmostEqual(latest.loc["SMALL", "CAP_BUCKET_RET5"], 0.10)
        self.assertAlmostEqual(latest.loc["MID", "CAP_BUCKET_RET5"], 0.30)
        self.assertTrue(np.isfinite(latest.loc["SMALL", "MARKET_VOL20"]))
        self.assertTrue(np.isfinite(latest.loc["MID", "MARKET_VOL20"]))

    def test_corporate_action_adjustment_requires_exact_training_rights_reference(self):
        coverage = {
            "coverage_complete": True,
            "rights_evidence": "NSE-CA-AGREEMENT-REF",
            "from_date": "2024-11-12",
            "to_date": "2026-12-14",
        }
        rights = {
            "training_use_verified": True,
            "product_agreement_references": {
                "NSE_CM_CORPORATE_ACTIONS": ["NSE-CA-AGREEMENT-REF"],
            },
        }
        allowed, report = validate_action_coverage_rights(coverage, rights)
        self.assertTrue(allowed)
        self.assertTrue(report["coverage_complete"])

        mismatch = dict(coverage, rights_evidence="UNRELATED-FREE-TEXT")
        allowed, report = validate_action_coverage_rights(mismatch, rights)
        self.assertFalse(allowed)
        self.assertFalse(report["coverage_complete"])
        self.assertEqual(report["status"], "blocked_data_rights_mismatch")

        no_training_rights = dict(rights, training_use_verified=False)
        allowed, report = validate_action_coverage_rights(coverage, no_training_rights)
        self.assertFalse(allowed)
        self.assertFalse(report["coverage_complete"])

    def test_unverified_market_cap_rows_do_not_receive_bucket_proxy(self):
        source = pd.DataFrame([
            {"DATE": pd.Timestamp("2025-01-01"), "SYMBOL": "A", "SERIES": "EQ",
             "MARKET_CAP_CLASS": "Unverified", "RET1": 0.01, "RET5": 0.05},
            {"DATE": pd.Timestamp("2025-01-01"), "SYMBOL": "B", "SERIES": "EQ",
             "MARKET_CAP_CLASS": "Small Cap", "RET1": 0.02, "RET5": 0.10},
        ])
        out = add_universe_context_features(source).set_index("SYMBOL")
        self.assertTrue(pd.isna(out.loc["A", "CAP_BUCKET_RET5"]))
        self.assertAlmostEqual(out.loc["B", "CAP_BUCKET_RET5"], 0.10)


if __name__ == "__main__":
    unittest.main()
