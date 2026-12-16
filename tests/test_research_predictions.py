from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_research_predictions as model


def sample_panel(rows: int = 25) -> pd.DataFrame:
    dates = pd.bdate_range("2026-01-01", periods=rows)
    data = []
    for index, day in enumerate(dates):
        close = 108.0 + index
        data.append({
            "DATE": day,
            "SYMBOL": "AAA",
            "SERIES": "EQ",
            "PREV_CLOSE": 100.0 + index,
            "OPEN_PRICE": 102.0 + index,
            "HIGH_PRICE": 110.0 + index,
            "LOW_PRICE": 101.0 + index,
            "CLOSE_PRICE": close,
            "TURNOVER_CR": 5.0,
            "LIQUIDITY_MED20_CR": 2.0,
            "REL_TURN20": 2.5,
            "VOLATILITY20": 0.02,
            "RET1": 0.01,
            "RET5": 0.05,
            "RET20": 0.20,
            "FWD1_OPEN_TO_CLOSE": 0.012 + index / 10000.0,
        })
    return pd.DataFrame(data)


class FrozenDateTime(datetime):
    fixed_now = datetime(2026, 12, 16, 8, 0, tzinfo=ZoneInfo("Asia/Kolkata"))

    @classmethod
    def now(cls, tz=None):
        if tz is None:
            return cls.fixed_now.replace(tzinfo=None)
        return cls.fixed_now.astimezone(tz)


class ResearchPredictionTests(unittest.TestCase):
    def _write_source_readiness(self, folder: Path, **overrides):
        report = {
            "nse_source_provenance": {
                "checked": 516,
                "expected": 516,
                "missing": [],
                "mismatched": [],
                "all_verified": True,
            },
            "price_panel": {
                "latest_session": "2026-12-15",
                "normalized_sessions": 516,
                "duplicate_security_session_rows": 0,
                "rows_with_nonpositive_ohlc_or_previous_close": 0,
                "mainboard_eq_rows": 1187481,
            },
            "data_rights": {
                "training_use_verified": True,
                "evidence_reference": "TEST-NSE-ML-AUTH-001",
            },
            "amfi_history": {"valid": False},
            "dataset": {
                "corporate_action_coverage_complete": True,
                "data_rights_verified_for_training": True,
                "corporate_action_coverage": {"coverage_complete": True},
            },
        }
        report.update(overrides)
        path = folder / "training_readiness.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        return path

    def test_experimental_source_gate_requires_every_raw_archive_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = self._write_source_readiness(folder)
            result = model.audit_experimental_source_readiness(
                path, "2026-12-15", 516
            )
        self.assertTrue(result["rawSourceHashesVerified"])
        self.assertEqual(result["rawArchivesChecked"], 516)
        self.assertEqual(result["mainboardEqRows"], 1187481)
        self.assertTrue(result["trainingRightsIndependentlyVerified"])
        self.assertTrue(result["corporateActionCoverageComplete"])
        self.assertTrue(result["trainingAdmissionReady"])
        self.assertEqual(result["trainingBlockers"], [])
        self.assertFalse(result["productionAdmissionChanged"])

    def test_experimental_source_gate_blocks_missing_training_rights(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = self._write_source_readiness(folder)
            report = json.loads(path.read_text(encoding="utf-8"))
            report["data_rights"]["training_use_verified"] = False
            report["dataset"]["data_rights_verified_for_training"] = False
            path.write_text(json.dumps(report), encoding="utf-8")
            result = model.audit_experimental_source_readiness(path, "2026-12-15", 516)
        self.assertFalse(result["trainingAdmissionReady"])
        self.assertFalse(result["trainingRightsIndependentlyVerified"])
        self.assertTrue(any("Written, source-specific" in item for item in result["trainingBlockers"]))

    def test_experimental_source_gate_blocks_incomplete_corporate_actions(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = self._write_source_readiness(folder)
            report = json.loads(path.read_text(encoding="utf-8"))
            report["dataset"]["corporate_action_coverage_complete"] = False
            report["dataset"]["corporate_action_coverage"]["coverage_complete"] = False
            path.write_text(json.dumps(report), encoding="utf-8")
            result = model.audit_experimental_source_readiness(path, "2026-12-15", 516)
        self.assertFalse(result["trainingAdmissionReady"])
        self.assertFalse(result["corporateActionCoverageComplete"])
        self.assertTrue(any("corporate-action export" in item for item in result["trainingBlockers"]))

    def test_experimental_source_gate_rejects_any_unverified_raw_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            bad = {
                "nse_source_provenance": {
                    "checked": 515,
                    "expected": 516,
                    "missing": ["2026-01-01: missing file"],
                    "mismatched": [],
                    "all_verified": False,
                },
                "price_panel": {
                    "latest_session": "2026-12-15",
                    "normalized_sessions": 516,
                    "duplicate_security_session_rows": 0,
                    "rows_with_nonpositive_ohlc_or_previous_close": 0,
                    "mainboard_eq_rows": 1187481,
                },
            }
            path = self._write_source_readiness(folder, **bad)
            with self.assertRaisesRegex(ValueError, "every raw NSE archive"):
                model.audit_experimental_source_readiness(path, "2026-12-15", 516)

    def test_experimental_source_gate_rejects_panel_integrity_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = self._write_source_readiness(folder)
            report = json.loads(path.read_text(encoding="utf-8"))
            report["price_panel"]["duplicate_security_session_rows"] = 1
            path.write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "panel integrity gate"):
                model.audit_experimental_source_readiness(path, "2026-12-15", 516)

    def test_feature_calculation_and_target_is_not_a_predictor(self):
        panel = sample_panel()
        featured = model.add_research_features(panel)

        first = featured.iloc[0]
        self.assertAlmostEqual(first["INTRADAY_RETURN"], 108.0 / 102.0 - 1.0)
        self.assertAlmostEqual(first["INTRADAY_RANGE_PCT"], 9.0 / 102.0)
        self.assertAlmostEqual(first["GAP_PCT"], 0.02)
        self.assertAlmostEqual(first["CLOSE_LOCATION"], 7.0 / 9.0)
        self.assertIn("MODEL_TARGET", featured.columns)
        self.assertNotIn("MODEL_TARGET", model.FEATURES)
        self.assertAlmostEqual(featured.iloc[-1]["MOMENTUM_5"], 0.05)

        changed_targets = panel.copy()
        changed_targets["FWD1_OPEN_TO_CLOSE"] = np.linspace(-0.2, 0.2, len(changed_targets))
        recomputed = model.add_research_features(changed_targets)
        pd.testing.assert_frame_equal(
            featured[model.FEATURES],
            recomputed[model.FEATURES],
            check_dtype=False,
        )

    def test_momentum_does_not_compress_missing_exchange_sessions(self):
        panel = sample_panel(25)
        missing_date = panel.loc[10, "DATE"]
        missing_market_row = panel.loc[panel["DATE"].eq(missing_date)].iloc[0].copy()
        missing_market_row["SYMBOL"] = "BBB"
        panel = panel.loc[panel["DATE"].ne(missing_date)].copy()
        panel = pd.concat([panel, pd.DataFrame([missing_market_row])], ignore_index=True)
        featured = model.add_research_features(panel)
        after_gap = featured.loc[
            featured["SYMBOL"].eq("AAA") & featured["DATE"].gt(missing_date)
        ].iloc[0]
        self.assertAlmostEqual(after_gap["MOMENTUM_5"], 0.04)

    def test_top20_labels_are_cross_sectional_within_each_date(self):
        rows = pd.DataFrame({
            "DATE": [pd.Timestamp("2026-01-01")] * 10,
            "MODEL_TARGET": np.arange(10, dtype=float),
        })
        labelled = model.add_top20_labels(rows)
        self.assertEqual(int(labelled["IS_TOP20"].sum()), 2)
        self.assertEqual(labelled.loc[labelled["IS_TOP20"].eq(1), "MODEL_TARGET"].tolist(), [8.0, 9.0])

    def test_walk_forward_evaluation_preserves_fold_ids_for_calibration(self):
        rows = []
        dates = pd.bdate_range("2025-01-01", periods=240)
        for day_index, day in enumerate(dates):
            for rank in range(10):
                target = (rank - 4.5) / 1000.0 + (day_index % 7 - 3) / 100000.0
                row = {
                    "DATE": day,
                    "SYMBOL": f"SYM{rank:02d}",
                    "SERIES": "EQ",
                    "MODEL_TARGET": target,
                    "DAILY_RET": target,
                    "REL_TURN20": 1.5 + rank / 10.0,
                }
                for feature in model.FEATURES:
                    row.setdefault(feature, target if feature == "DAILY_RET" else (rank + 1) / 10.0)
                rows.append(row)
        panel = pd.DataFrame(rows)

        class FakeRegressor:
            def predict(self, frame):
                return frame["DAILY_RET"].to_numpy(dtype=float)

        class FakeClassifier:
            def predict_proba(self, frame):
                score = frame["DAILY_RET"].to_numpy(dtype=float)
                positive = 1.0 / (1.0 + np.exp(-1000.0 * score))
                return np.column_stack([1.0 - positive, positive])

        with patch.object(
            model, "fit_pair", return_value=(FakeRegressor(), FakeClassifier())
        ), patch.object(
            model,
            "fit_alternative_regressors",
            return_value={"extra_trees": FakeRegressor(), "ridge": FakeRegressor()},
        ):
            validation, calibrator = model.evaluate_walk_forward(panel)

        self.assertEqual(validation["status"], "evaluated")
        self.assertEqual(validation["folds"], 3)
        self.assertEqual(validation["selectionFolds"], [1, 2])
        self.assertEqual(validation["finalHoldoutFold"], 3)
        self.assertGreater(validation["validationSessions"], 0)
        self.assertIsNotNone(calibrator)
        self.assertFalse(validation["championValidated"])
        self.assertIsNone(validation["championModel"])
        self.assertEqual(validation["researchAssessment"], "no_edge")

    def test_challenger_is_accepted_only_after_beating_locked_baseline_on_final_holdout(self):
        rows = []
        dates = pd.bdate_range("2025-01-01", periods=360)
        for day_index, day in enumerate(dates):
            for rank in range(10):
                target = (rank - 4.5) / 1000.0 + (day_index % 7 - 3) / 100000.0
                row = {
                    "DATE": day,
                    "SYMBOL": f"SYM{rank:02d}",
                    "SERIES": "EQ",
                    "MODEL_TARGET": target,
                    "DAILY_RET": -target,
                    "MOMENTUM_5": -target,
                    "MOMENTUM_20": -target,
                    "REL_TURN20": 1.5 + rank / 10.0,
                    "INTRADAY_RETURN": target,
                }
                for feature in model.FEATURES:
                    row.setdefault(feature, 0.1 + rank / 100.0)
                rows.append(row)
        panel = pd.DataFrame(rows)

        class SignalRegressor:
            def predict(self, frame):
                return frame["INTRADAY_RETURN"].to_numpy(dtype=float)

        class SignalClassifier:
            def predict_proba(self, frame):
                score = frame["INTRADAY_RETURN"].to_numpy(dtype=float)
                positive = 1.0 / (1.0 + np.exp(-1000.0 * score))
                return np.column_stack([1.0 - positive, positive])

        with patch.object(
            model, "fit_pair", return_value=(SignalRegressor(), SignalClassifier())
        ), patch.object(
            model,
            "fit_alternative_regressors",
            return_value={"extra_trees": SignalRegressor(), "ridge": SignalRegressor()},
        ):
            validation, _ = model.evaluate_walk_forward(panel)

        self.assertTrue(validation["championValidated"])
        self.assertEqual(validation["championModel"], "hist_gradient_boosting")
        self.assertEqual(validation["challengerTournament"]["selectionBaseline"], "one_session_momentum")
        self.assertGreater(validation["top5LiftPercentagePoints"], 0)
        self.assertGreater(validation["rankIcSpearman"], 0)
        self.assertEqual(validation["finalHoldoutFold"], 3)

    def test_challenger_tournament_reports_all_models_and_simple_baselines(self):
        rows = []
        dates = pd.bdate_range("2025-01-01", periods=240)
        for day_index, day in enumerate(dates):
            for rank in range(10):
                target = (rank - 4.5) / 1000.0 + (day_index % 7 - 3) / 100000.0
                row = {
                    "DATE": day,
                    "SYMBOL": f"SYM{rank:02d}",
                    "SERIES": "EQ",
                    "MODEL_TARGET": target,
                    "DAILY_RET": target,
                    "MOMENTUM_5": target * 0.5,
                    "MOMENTUM_20": target * 0.25,
                    "REL_TURN20": 1.5 + rank / 10.0,
                    "INTRADAY_RETURN": target,
                }
                for feature in model.FEATURES:
                    row.setdefault(feature, 0.1 + rank / 100.0)
                rows.append(row)
        panel = pd.DataFrame(rows)

        class BaselineRegressor:
            def predict(self, frame):
                return frame["DAILY_RET"].to_numpy(dtype=float)

        class BaselineClassifier:
            def predict_proba(self, frame):
                score = frame["DAILY_RET"].to_numpy(dtype=float)
                positive = 1.0 / (1.0 + np.exp(-1000.0 * score))
                return np.column_stack([1.0 - positive, positive])

        with patch.object(
            model, "fit_pair", return_value=(BaselineRegressor(), BaselineClassifier())
        ), patch.object(
            model,
            "fit_alternative_regressors",
            return_value={"extra_trees": BaselineRegressor(), "ridge": BaselineRegressor()},
        ):
            validation, _ = model.evaluate_walk_forward(panel)

        tournament = validation["challengerTournament"]
        self.assertEqual(
            {item["model"] for item in tournament["models"]},
            {"hist_gradient_boosting", "extra_trees", "ridge"},
        )
        self.assertIn(
            tournament["selectionBaseline"],
            {"one_session_momentum", "five_session_momentum", "twenty_session_momentum"},
        )
        self.assertIn("untouched final holdout", tournament["decisionRule"])

    def test_walk_forward_folds_have_label_maturity_embargo(self):
        dates = list(pd.bdate_range("2024-01-01", periods=240))
        folds = model._folds(dates)
        self.assertEqual(len(folds), 3)
        for train_dates, test_dates in folds:
            self.assertLess(train_dates[-1], test_dates[0])
            first_test = test_dates[0]
            first_test_position = dates.index(first_test)
            self.assertEqual(train_dates[-1], dates[first_test_position - 2])

    def test_current_inference_universe_is_small_mid_eq_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            sidecar_path = Path(tmp) / "feature-sidecar.json"
            sidecar = {
                "asOf": "2026-12-15",
                "rowCount": 3,
                "rankSource": "test-sidecar",
                "rankComparableToPublished": True,
                "marketCapAsOf": "2026-06-30",
                "rows": [
                    {"SYMBOL": "ABC", "SERIES": "EQ", "ISIN": "INE000A01021",
                     "MARKET_CAP_CLASS": "Small Cap", "ASSET_CLASS": "Equity"},
                    {"SYMBOL": "LARGE", "SERIES": "EQ", "ISIN": "INE000A01022",
                     "MARKET_CAP_CLASS": "Large Cap", "ASSET_CLASS": "Equity"},
                    {"SYMBOL": "SME", "SERIES": "SM", "ISIN": "INE000A01023",
                     "MARKET_CAP_CLASS": "Small Cap", "ASSET_CLASS": "Equity"},
                ],
            }
            sidecar_path.write_text(json.dumps(sidecar), encoding="utf-8")
            features = pd.DataFrame([
                {"DATE": pd.Timestamp("2026-12-15"), "SYMBOL": "ABC", "SERIES": "EQ"},
                {"DATE": pd.Timestamp("2026-12-15"), "SYMBOL": "LARGE", "SERIES": "EQ"},
                {"DATE": pd.Timestamp("2026-12-15"), "SYMBOL": "SME", "SERIES": "EQ"},
            ])
            selected, meta = model._current_candidates(
                features, sidecar_path, "2026-12-15"
            )
        self.assertEqual(selected["SYMBOL"].tolist(), ["ABC"])
        self.assertEqual(selected["CANDIDATE_MARKET_CAP_CLASS"].tolist(), ["Small Cap"])
        self.assertEqual(selected["CANDIDATE_ISIN"].tolist(), ["INE000A01021"])
        self.assertEqual(meta["smallMidEqRows"], 1)
        self.assertEqual(meta["matchedRows"], 1)

    def test_current_inference_sidecar_must_match_panel_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            sidecar_path = Path(tmp) / "feature-sidecar.json"
            sidecar_path.write_text(json.dumps({
                "asOf": "2026-12-14",
                "rowCount": 0,
                "rows": [],
            }), encoding="utf-8")
            features = pd.DataFrame([
                {"DATE": pd.Timestamp("2026-12-15"), "SYMBOL": "ABC", "SERIES": "EQ"},
            ])
            with self.assertRaisesRegex(ValueError, "sidecar is stale"):
                model._current_candidates(features, sidecar_path, "2026-12-15")

    def test_preopen_target_requires_immediately_previous_nse_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "data" / "calendar"
            folder.mkdir(parents=True)
            (folder / "nse_cash_equity_calendar.json").write_text(json.dumps({
                "coverageEnd": "2026-12-31",
                "holidays": [{"date": "2026-12-25", "name": "Christmas"}],
                "specialSessions": [{"date": "2026-11-08", "name": "Muhurat"}],
            }), encoding="utf-8")
            with patch.object(model, "datetime", FrozenDateTime):
                result = model._next_session_target(root, "2026-12-15")
                stale = model._next_session_target(root, "2026-12-14")
        self.assertEqual(result["targetSession"], "2026-12-16")
        self.assertEqual(result["cutoff"], "pre-open")
        self.assertEqual(stale["status"], "latest_session_stale")
        self.assertIsNone(stale["targetSession"])

    def test_after_close_targets_next_valid_exchange_session(self):
        class AfterClose(FrozenDateTime):
            fixed_now = datetime(2026, 12, 24, 20, 0, tzinfo=ZoneInfo("Asia/Kolkata"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "data" / "calendar"
            folder.mkdir(parents=True)
            (folder / "nse_cash_equity_calendar.json").write_text(json.dumps({
                "coverageEnd": "2026-12-31",
                "holidays": [{"date": "2026-12-25", "name": "Christmas"}],
                "specialSessions": [],
            }), encoding="utf-8")
            with patch.object(model, "datetime", AfterClose):
                result = model._next_session_target(root, "2026-12-24")
        self.assertEqual(result["targetSession"], "2026-12-28")
        self.assertEqual(result["cutoff"], "after-close")

    def test_cli_accepts_training_blocked_report_without_training_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / "data" / "manifest.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps({"sessions": {"2026-12-16": {}}}), encoding="utf-8")
            blocked_report = {
                "status": "training_blocked",
                "predictionStatus": "training_admission_blocked",
                "asOf": "2026-12-16",
                "targetSession": "2026-12-17",
                "training": {"status": "blocked_before_fit", "trainingStarted": False, "rows": 0},
                "validation": {"status": "not_run"},
                "candidates": [],
                "probabilitiesCalibratedForResearch": False,
            }
            argv = ["build_research_predictions.py", "--root", str(root)]
            with patch.object(sys, "argv", argv), patch.object(model, "build", return_value=blocked_report), patch.object(model, "write_outputs", return_value={}):
                self.assertEqual(model.main(), 0)

    def test_weekend_is_never_marked_as_a_regular_forecast_session(self):
        class SaturdayMorning(FrozenDateTime):
            fixed_now = datetime(2026, 12, 19, 8, 0, tzinfo=ZoneInfo("Asia/Kolkata"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "data" / "calendar"
            folder.mkdir(parents=True)
            (folder / "nse_cash_equity_calendar.json").write_text(json.dumps({
                "coverageEnd": "2026-12-31",
                "holidays": [],
                "specialSessions": [],
            }), encoding="utf-8")
            with patch.object(model, "datetime", SaturdayMorning):
                result = model._next_session_target(root, "2026-12-18")
        self.assertEqual(result["status"], "non_trading_day")
        self.assertIsNone(result["targetSession"])


if __name__ == "__main__":
    unittest.main()
