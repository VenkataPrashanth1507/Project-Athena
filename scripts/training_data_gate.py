#!/usr/bin/env python3
"""Fail-closed admission controller for Athena model-training datasets.

The gate checks the producer's audited readiness artifact, binds it to the exact
Parquet bytes by SHA-256, independently validates row-level eligibility, and
requires sufficient chronological history before model fitting is allowed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys_path = str(ROOT / "scripts")
if sys_path not in sys.path:
    sys.path.insert(0, sys_path)

from indian_prediction_model import FEATURES, TARGET  # noqa: E402

IDENTITY = ["DATE", "SYMBOL", "SERIES", "ISIN"]
REQUIRED = set(
    IDENTITY
    + [
        "PIT_ELIGIBLE",
        "MARKET_CAP_CLASS",
        "ASSET_CLASS",
        "CORPORATE_ACTION_ADJUSTED",
        TARGET,
    ]
    + FEATURES
)
TRUE_VALUES = {"true", "1", "yes", "y"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def strict_bool(value: Any) -> bool:
    """Unknown, blank, null and arbitrary strings are always false."""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    try:
        if pd.isna(value):
            return False
    except (TypeError, ValueError):
        return False
    if isinstance(value, (int, float)):
        return value == 1
    return str(value).strip().lower() in TRUE_VALUES


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _check(name: str, passed: bool, detail: Any, reason: str) -> dict[str, Any]:
    return {
        "name": name,
        "status": "PASS" if passed else "BLOCKED",
        "passed": bool(passed),
        "detail": detail,
        "reason": None if passed else reason,
    }


def evaluate_training_admission(
    panel_path: Path,
    readiness_path: Path,
    *,
    minimum_training_sessions: int = 145,
    minimum_universe_size_per_session: int = 25,
) -> dict[str, Any]:
    """Return an auditable ADMIT/REJECT decision without fitting any model."""
    panel_path = panel_path.resolve()
    readiness_path = readiness_path.resolve()
    checks: list[dict[str, Any]] = []
    reasons: list[str] = []
    panel: pd.DataFrame | None = None
    readiness: dict[str, Any] = {}

    panel_exists = panel_path.is_file()
    checks.append(_check(
        "panel_file",
        panel_exists,
        {"path": str(panel_path)},
        "Training panel file is missing.",
    ))
    readiness_exists = readiness_path.is_file()
    checks.append(_check(
        "readiness_file",
        readiness_exists,
        {"path": str(readiness_path)},
        "Audited training readiness artifact is missing.",
    ))

    if readiness_exists:
        try:
            loaded = json.loads(readiness_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                readiness = loaded
                checks.append(_check("readiness_json", True, {"schema_version": loaded.get("schema_version")}, ""))
            else:
                checks.append(_check("readiness_json", False, "Top-level JSON is not an object.", "Readiness artifact must be a JSON object."))
        except (OSError, json.JSONDecodeError) as exc:
            checks.append(_check("readiness_json", False, type(exc).__name__, "Readiness artifact cannot be parsed."))
    else:
        checks.append(_check("readiness_json", False, "Not available.", "Readiness artifact cannot be checked."))

    if panel_exists:
        try:
            panel = pd.read_parquet(panel_path)
            checks.append(_check("parquet_read", True, {"rows": int(len(panel)), "columns": int(len(panel.columns))}, ""))
        except Exception as exc:
            checks.append(_check("parquet_read", False, f"{type(exc).__name__}: {exc}", "Training panel cannot be read as Parquet."))
    else:
        checks.append(_check("parquet_read", False, "Not available.", "Training panel cannot be read."))

    # Source provenance is not inferred from successful Parquet parsing.
    nse = readiness.get("nse_source_provenance", {})
    if not isinstance(nse, dict):
        nse = {}
    nse_ok = (
        isinstance(nse, dict)
        and nse.get("all_verified") is True
        and _safe_int(nse.get("checked"), 0) > 0
        and _safe_int(nse.get("checked"), 0) == _safe_int(nse.get("expected"), -1)
        and not nse.get("missing")
        and not nse.get("mismatched")
    )
    checks.append(_check(
        "nse_source_provenance",
        nse_ok,
        {
            "checked": nse.get("checked"),
            "expected": nse.get("expected"),
            "missing": len(nse.get("missing", []) or []),
            "mismatched": len(nse.get("mismatched", []) or []),
        },
        "NSE raw-source provenance is incomplete or failed verification.",
    ))

    amfi = readiness.get("amfi_history", {})
    if not isinstance(amfi, dict):
        amfi = {}
    amfi_ok = (
        isinstance(amfi, dict)
        and amfi.get("valid") is True
        and _safe_int(amfi.get("snapshots"), 0) > 0
        and _safe_int(amfi.get("valid_snapshots"), -1) == _safe_int(amfi.get("snapshots"), 0)
        and not amfi.get("errors")
    )
    checks.append(_check(
        "amfi_snapshot_integrity",
        amfi_ok,
        {
            "snapshots": amfi.get("snapshots"),
            "valid_snapshots": amfi.get("valid_snapshots"),
            "errors": len(amfi.get("errors", []) or []),
        },
        "AMFI snapshot integrity is incomplete or failed verification.",
    ))

    security_master = readiness.get("security_master_history", {})
    if not isinstance(security_master, dict):
        security_master = {}
    expected_security_sessions = _safe_int(security_master.get("expected_sessions"), 0)
    collected_security_sessions = _safe_int(security_master.get("collected_sessions"), 0)
    verified_security_sessions = _safe_int(security_master.get("verified_sessions"), 0)
    security_master_ok = (
        security_master.get("valid") is True
        and expected_security_sessions > 0
        and collected_security_sessions == expected_security_sessions
        and verified_security_sessions == expected_security_sessions
        and not security_master.get("missing_sessions")
        and not security_master.get("errors")
    )
    checks.append(_check(
        "security_master_history",
        security_master_ok,
        {
            "expected_sessions": expected_security_sessions,
            "collected_sessions": collected_security_sessions,
            "verified_sessions": verified_security_sessions,
            "missing_sessions": len(security_master.get("missing_sessions", []) or []),
            "errors": len(security_master.get("errors", []) or []),
        },
        "Daily NSE CM security-master history is incomplete or its raw/crosswalk provenance failed verification.",
    ))

    dataset = readiness.get("dataset", {})
    if not isinstance(dataset, dict):
        dataset = {}
    required_dataset_flags = (
        "forward_labels_are_corporate_action_adjusted",
        "historical_isin_mapping_verified",
        "point_in_time_category_join_verified",
        "point_in_time_feature_policy_verified",
        "target_policy_verified",
        "source_lineage_verified",
        "eligible_universe_coverage_verified",
    )
    dataset_flags = {key: dataset.get(key) is True for key in required_dataset_flags}
    dataset_flags_ok = all(dataset_flags.values())
    checks.append(_check(
        "dataset_integrity_flags",
        dataset_flags_ok,
        dataset_flags,
        "One or more mandatory dataset identity, point-in-time, adjustment or lineage attestations are not verified.",
    ))
    source_rights_ok = (
        dataset.get("source_usage_rights_verified") is True
        and isinstance(dataset.get("licence_reference"), str)
        and bool(dataset.get("licence_reference").strip())
        and isinstance(dataset.get("usage_scope"), str)
        and bool(dataset.get("usage_scope").strip())
    )
    checks.append(_check(
        "source_usage_rights",
        source_rights_ok,
        {
            "source_usage_rights_verified": dataset.get("source_usage_rights_verified"),
            "licence_reference_present": bool(str(dataset.get("licence_reference") or "").strip()),
            "usage_scope_present": bool(str(dataset.get("usage_scope") or "").strip()),
        },
        "Training-use rights have not been explicitly verified and documented for the source data.",
    ))

    model_status = readiness.get("model_training", {})
    if not isinstance(model_status, dict):
        model_status = {}
    producer_ready = (
        isinstance(model_status, dict)
        and model_status.get("status") == "ready_for_training"
        and model_status.get("training_started") is False
        and not model_status.get("reasons")
    )
    checks.append(_check(
        "producer_readiness",
        producer_ready,
        {
            "status": model_status.get("status") if isinstance(model_status, dict) else None,
            "training_started": model_status.get("training_started") if isinstance(model_status, dict) else None,
        },
        "The upstream audited builder has not explicitly declared this dataset ready for training.",
    ))

    if panel is not None:
        missing = sorted(REQUIRED - set(panel.columns))
        checks.append(_check(
            "model_schema",
            not missing,
            {"missing_columns": missing, "required_column_count": len(REQUIRED)},
            "Required identity, feature or adjusted-target columns are missing.",
        ))

        if not missing:
            dataset_hash = dataset.get("sha256")
            actual_hash = sha256_file(panel_path)
            hash_ok = isinstance(dataset_hash, str) and len(dataset_hash) == 64 and dataset_hash.lower() == actual_hash
            declared_rows = dataset.get("rows")
            rows_ok = isinstance(declared_rows, int) and declared_rows == len(panel)
            checks.append(_check(
                "dataset_binding",
                hash_ok and rows_ok,
                {
                    "sha256_matches": hash_ok,
                    "declared_rows": declared_rows,
                    "actual_rows": int(len(panel)),
                    "actual_sha256": actual_hash,
                },
                "Readiness artifact does not bind to the exact Parquet file and row count being submitted.",
            ))

            dates = pd.to_datetime(panel["DATE"], errors="coerce")
            symbols = panel["SYMBOL"].astype("string").str.strip()
            series = panel["SERIES"].astype("string").str.strip().str.upper()
            isins = panel["ISIN"].astype("string").str.strip().str.upper()
            duplicate_count = int(panel.assign(_DATE=dates, _SYMBOL=symbols, _SERIES=series).duplicated(["_DATE", "_SYMBOL", "_SERIES"]).sum())
            base_integrity_ok = (
                len(panel) > 0
                and dates.notna().all()
                and symbols.notna().all()
                and symbols.ne("").all()
                and series.notna().all()
                and series.ne("").all()
                and duplicate_count == 0
            )
            checks.append(_check(
                "session_identity_integrity",
                base_integrity_ok,
                {
                    "rows": int(len(panel)),
                    "invalid_dates": int(dates.isna().sum()),
                    "blank_symbols": int((symbols.isna() | symbols.eq("")).sum()),
                    "blank_series": int((series.isna() | series.eq("")).sum()),
                    "duplicate_security_sessions": duplicate_count,
                },
                "Dataset contains invalid exchange dates, blank security identifiers or duplicate security-session rows.",
            ))

            pit = panel["PIT_ELIGIBLE"].map(strict_bool)
            adjusted = panel["CORPORATE_ACTION_ADJUSTED"].map(strict_bool)
            valid_isin = isins.str.fullmatch(r"INE[A-Z0-9]{9}", na=False)
            eligible_class = panel["MARKET_CAP_CLASS"].astype("string").str.strip().isin(["Small Cap", "Mid Cap"])
            eligible_series = series.eq("EQ")
            eligible_asset = panel["ASSET_CLASS"].astype("string").str.strip().eq("Equity")
            target = pd.to_numeric(panel[TARGET], errors="coerce")
            target_finite = target.map(lambda value: pd.notna(value) and math.isfinite(float(value)))
            eligible = (
                pit & adjusted & valid_isin & eligible_class & eligible_series
                & eligible_asset & target_finite
            )
            eligible_rows = int(eligible.sum())
            eligible_dates = pd.to_datetime(panel.loc[eligible, "DATE"], errors="coerce").dt.normalize()
            eligible_sessions = int(eligible_dates.nunique())
            per_session_counts = panel.loc[eligible].assign(_GATE_DATE=eligible_dates).groupby("_GATE_DATE")["ISIN"].nunique()
            qualified_sessions = int((per_session_counts >= int(minimum_universe_size_per_session)).sum())
            checks.append(_check(
                "row_level_eligibility",
                eligible_rows > 0,
                {
                    "eligible_rows": eligible_rows,
                    "rows_seen": int(len(panel)),
                    "valid_isin_rows": int(valid_isin.sum()),
                    "pit_eligible_rows": int(pit.sum()),
                    "small_mid_cap_rows": int(eligible_class.sum()),
                    "corporate_action_adjusted_rows": int(adjusted.sum()),
                    "usable_adjusted_target_rows": int(target_finite.sum()),
                    "sessions_with_minimum_universe": qualified_sessions,
                    "minimum_universe_size_per_session": int(minimum_universe_size_per_session),
                },
                "No rows satisfy all identity, point-in-time, universe, adjustment and target requirements.",
            ))

            coverage: dict[str, float] = {}
            feature_integrity_ok = True
            eligible_panel = panel.loc[eligible]
            for feature in FEATURES:
                numeric = pd.to_numeric(eligible_panel[feature], errors="coerce")
                numeric = numeric.where(numeric.map(lambda value: pd.isna(value) or math.isfinite(float(value))))
                valid_count = int(numeric.notna().sum())
                coverage[feature] = round(valid_count / eligible_rows, 4) if eligible_rows else 0.0
                if valid_count == 0:
                    feature_integrity_ok = False
            checks.append(_check(
                "feature_integrity",
                feature_integrity_ok,
                {"eligible_rows": eligible_rows, "non_null_fraction_by_feature": coverage},
                "At least one required model feature has no finite values across eligible observations.",
            ))

            required_sessions = max(145, int(minimum_training_sessions))
            sufficient_history = (
                eligible_sessions >= required_sessions
                and qualified_sessions >= required_sessions
            )
            checks.append(_check(
                "chronological_history",
                sufficient_history,
                {
                    "eligible_sessions": eligible_sessions,
                    "sessions_with_minimum_universe": qualified_sessions,
                    "minimum_required_sessions": required_sessions,
                    "minimum_universe_size_per_session": int(minimum_universe_size_per_session),
                },
                "Insufficient eligible chronological sessions or too few eligible securities per session for the configured training policy.",
            ))

            declared_eligible = model_status.get("eligible_rows") if isinstance(model_status, dict) else None
            eligible_count_match = isinstance(declared_eligible, int) and declared_eligible == eligible_rows
            checks.append(_check(
                "eligible_row_count_binding",
                eligible_count_match,
                {"declared_eligible_rows": declared_eligible, "recomputed_eligible_rows": eligible_rows},
                "Upstream readiness eligible-row count does not match the independently recomputed count.",
            ))
    else:
        for name, reason in (
            ("model_schema", "Training panel is unavailable for schema validation."),
            ("dataset_binding", "Training panel is unavailable for dataset binding."),
            ("session_identity_integrity", "Training panel is unavailable for identity validation."),
            ("row_level_eligibility", "Training panel is unavailable for eligibility validation."),
            ("feature_integrity", "Training panel is unavailable for feature validation."),
            ("chronological_history", "Training panel is unavailable for history validation."),
            ("eligible_row_count_binding", "Training panel is unavailable for row-count validation."),
        ):
            checks.append(_check(name, False, None, reason))

    for item in checks:
        if not item["passed"] and item["reason"]:
            reasons.append(f'{item["name"]}: {item["reason"]}')

    admitted = all(item["passed"] for item in checks)
    return {
        "schema_version": 1,
        "decision": "ADMIT" if admitted else "REJECT",
        "admitted": admitted,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "panel_path": str(panel_path),
        "readiness_path": str(readiness_path),
        "rows_seen": int(len(panel)) if panel is not None else 0,
        "minimum_training_sessions": max(145, int(minimum_training_sessions)),
        "minimum_universe_size_per_session": int(minimum_universe_size_per_session),
        "gates": checks,
        "reasons": reasons,
        "policy": {
            "fail_closed": True,
            "unknown_values_are_false": True,
            "training_starts_only_after_admit": True,
            "probability_calibration_is_a_separate_release_gate": True,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panel", type=Path, default=ROOT / "build" / "athena-audit" / "price_panel_audit.parquet")
    parser.add_argument("--readiness", type=Path, default=ROOT / "build" / "athena-audit" / "training_readiness.json")
    parser.add_argument("--output", type=Path, default=ROOT / "build" / "athena-audit" / "training_gate_report.json")
    args = parser.parse_args()
    report = evaluate_training_admission(args.panel, args.readiness)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "decision": report["decision"],
        "rows_seen": report["rows_seen"],
        "failed_gates": [gate["name"] for gate in report["gates"] if not gate["passed"]],
        "report": str(args.output),
    }, ensure_ascii=False, indent=2))
    # A REJECT is an expected, auditable research state; it does not fail CI.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
