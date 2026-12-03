#!/usr/bin/env python3
"""Run the Indian cross-sectional model only after the audited-panel gate passes."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
from typing import Any
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from indian_prediction_model import FEATURES, ModelPolicy, fit_latest_ensemble, release_gate, validate_panel, walk_forward_validate  # noqa: E402
from training_data_gate import evaluate_training_admission  # noqa: E402

REQUIRED = {
    "DATE", "SYMBOL", "SERIES", "ISIN", "PIT_ELIGIBLE", "MARKET_CAP_CLASS",
    "ASSET_CLASS", "CORPORATE_ACTION_ADJUSTED", "FWD1_ADJ", *FEATURES,
}

def preflight(columns: set[str], rows: int, panel: pd.DataFrame | None = None) -> dict[str, Any]:
    missing = sorted(REQUIRED - columns)
    reasons = []
    value_checks: dict[str, int] = {}
    if "ISIN" not in columns:
        reasons.append("Historical per-session ISIN mapping is missing.")
    if "PIT_ELIGIBLE" not in columns or "MARKET_CAP_CLASS" not in columns:
        reasons.append("Point-in-time AMFI category eligibility is missing.")
    if "CORPORATE_ACTION_ADJUSTED" not in columns or "FWD1_ADJ" not in columns:
        reasons.append("Verified corporate-action-adjusted target FWD1_ADJ is missing.")
    absent_features = sorted(set(FEATURES) - columns)
    if absent_features:
        reasons.append("Required model features are missing: " + ", ".join(absent_features))
    if rows <= 0:
        reasons.append("The input panel contains no rows.")

    if panel is not None and not panel.empty:
        false_mask = pd.Series(False, index=panel.index)
        isin_ok = (
            panel["ISIN"].astype("string").str.fullmatch(r"INE[A-Z0-9]{9}", na=False)
            if "ISIN" in panel else false_mask
        )
        pit_ok = (
            panel["PIT_ELIGIBLE"].astype("string").str.strip().str.lower().isin({"true", "1", "yes", "y"})
            if "PIT_ELIGIBLE" in panel else false_mask
        )
        adjusted_ok = (
            panel["CORPORATE_ACTION_ADJUSTED"].astype("string").str.strip().str.lower().isin({"true", "1", "yes", "y"})
            if "CORPORATE_ACTION_ADJUSTED" in panel else false_mask
        )
        small_mid_ok = (
            panel["MARKET_CAP_CLASS"].astype("string").str.strip().str.lower().isin({"small cap", "mid cap"})
            if "MARKET_CAP_CLASS" in panel else false_mask
        )
        value_checks = {
            "valid_isin_rows": int(isin_ok.sum()),
            "pit_eligible_rows": int(pit_ok.sum()),
            "small_mid_cap_rows": int(small_mid_ok.sum()),
            "corporate_action_adjusted_rows": int(adjusted_ok.sum()),
            "non_null_adjusted_target_rows": int(pd.to_numeric(panel["FWD1_ADJ"], errors="coerce").notna().sum()) if "FWD1_ADJ" in panel else 0,
        }
        if not isin_ok.any():
            reasons.append("ISIN column exists but contains no valid Indian ISIN values.")
        if not pit_ok.any():
            reasons.append("No rows are marked PIT_ELIGIBLE by a verified point-in-time universe join.")
        if not small_mid_ok.any():
            reasons.append("No rows have verified Small Cap or Mid Cap classification.")
        if not adjusted_ok.any():
            reasons.append("No rows are positively flagged as corporate-action-adjusted.")
        if "FWD1_ADJ" in panel and not value_checks["non_null_adjusted_target_rows"]:
            reasons.append("FWD1_ADJ exists but contains no usable adjusted forward-return labels.")

    if missing or rows <= 0 or reasons:
        return {
            "ready": False,
            "missing_columns": missing,
            "value_checks": value_checks,
            "reasons": reasons or ["Required model-panel schema is incomplete."],
        }
    return {"ready": True, "missing_columns": [], "value_checks": value_checks, "reasons": []}

def run(
    panel_path: Path,
    output_path: Path,
    readiness_path: Path | None = None,
    gate_report_path: Path | None = None,
) -> dict[str, Any]:
    readiness_path = readiness_path or panel_path.parent / "training_readiness.json"
    gate_report_path = gate_report_path or output_path.parent / "training_gate_report.json"

    # The admission controller is re-run immediately before every fitting attempt.
    # A previously generated report is not accepted as a reusable approval token.
    admission = evaluate_training_admission(panel_path, readiness_path)
    gate_report_path.parent.mkdir(parents=True, exist_ok=True)
    gate_report_path.write_text(
        json.dumps(admission, ensure_ascii=False, indent=2, allow_nan=False) + "\\n",
        encoding="utf-8",
    )

    if not admission["admitted"]:
        result = {
            "schema_version": 1,
            "status": "blocked_training_gate",
            "training_started": False,
            "rows_seen": admission.get("rows_seen", 0),
            "eligible_rows": 0,
            "metrics": None,
            "candidates": [],
            "reasons": admission["reasons"],
            "training_gate": admission,
            "training_gate_report": str(gate_report_path),
        }
    else:
        panel = pd.read_parquet(panel_path)
        gate = preflight(set(panel.columns), len(panel), panel)
        if not gate["ready"]:
            result = {
                "schema_version": 1,
                "status": "blocked_preflight",
                "training_started": False,
                "rows_seen": int(len(panel)),
                "metrics": None,
                "candidates": [],
                **gate,
                "training_gate": admission,
                "training_gate_report": str(gate_report_path),
            }
        else:
            eligible = validate_panel(panel)
            if eligible.empty:
                result = {
                    "schema_version": 1,
                    "status": "blocked_no_eligible_rows",
                    "training_started": False,
                    "rows_seen": int(len(panel)),
                    "eligible_rows": 0,
                    "metrics": None,
                    "candidates": [],
                    "reasons": ["No rows passed strict identity, point-in-time and adjustment gates."],
                    "training_gate": admission,
                    "training_gate_report": str(gate_report_path),
                }
            else:
                policy = ModelPolicy()
                metrics = walk_forward_validate(eligible, policy)
                fit = fit_latest_ensemble(eligible, policy)
                method = metrics.get("methods", {}).get("ensemble", {})
                test_sessions = int(method.get("test_sessions", 0))
                release = release_gate(
                    point_in_time_universe_audited=True,
                    corporate_actions_adjusted=True,
                    out_of_sample_sessions=test_sessions,
                    beats_best_baseline=bool(method.get("beats_best_baseline_gross", False)),
                    locked_holdout_passed=False,
                )
                result = {
                    "schema_version": 1,
                    "status": "evaluated_not_promoted" if metrics.get("status") == "evaluated" else metrics.get("status"),
                    "training_started": True,
                    "rows_seen": int(len(panel)),
                    "eligible_rows": int(len(eligible)),
                    "walk_forward": metrics,
                    "latest_fit": fit,
                    "release_gate": release,
                    "probabilities_allowed": False,
                    "predicted_returns_allowed": False,
                    "training_gate": admission,
                    "training_gate_report": str(gate_report_path),
                    "note": "A completed walk-forward run is research evidence only; locked holdout, probability calibration and execution-cost release gates remain mandatory.",
                }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False, default=str) + "\\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "status": result["status"],
        "training_started": result["training_started"],
        "rows_seen": result.get("rows_seen", 0),
        "eligible_rows": result.get("eligible_rows", 0),
        "failed_training_gates": [gate["name"] for gate in admission["gates"] if not gate["passed"]],
        "reasons": result.get("reasons", []),
        "gate_report": str(gate_report_path),
        "report": str(output_path),
    }, ensure_ascii=False, indent=2))
    return result

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--panel", type=Path, default=ROOT / "build" / "athena-audit" / "price_panel_audit.parquet")
    parser.add_argument("--readiness", type=Path, default=ROOT / "build" / "athena-audit" / "training_readiness.json")
    parser.add_argument("--gate-report", type=Path, default=ROOT / "build" / "athena-audit" / "training_gate_report.json")
    parser.add_argument("--output", type=Path, default=ROOT / "build" / "athena-audit" / "model_training_report.json")
    args = parser.parse_args()
    run(args.panel, args.output, args.readiness, args.gate_report)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
