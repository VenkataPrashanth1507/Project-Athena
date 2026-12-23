#!/usr/bin/env python3
"""Build a provenance-checked, audit-only NSE EQ price/feature panel.

The panel creates a next-session open-to-close target and corporate-action-aware
OHLCV features. It remains audit-only until source coverage, point-in-time identity
and explicit data-use rights evidence pass the independent training gate.
"""
from __future__ import annotations
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys
from typing import Any
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from dashboard_metrics import add_market_session_features  # noqa: E402
from nse_corporate_actions import apply_corporate_actions, load_action_data  # noqa: E402
from point_in_time_universe import load_amfi_snapshots, reconstruct_point_in_time_universe  # noqa: E402
from nse_data_rights import audit_data_rights  # noqa: E402

PRICE_REQUIRED = {
    "EXCHANGE_DATE", "SYMBOL", "SERIES", "PREV_CLOSE", "OPEN_PRICE",
    "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE", "TTL_TRD_QNTY", "TURNOVER_LACS",
}

def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def verify_source_sessions(root: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    sessions = manifest.get("sessions", {})
    checked, missing, mismatched = 0, [], []
    if not isinstance(sessions, dict):
        return {"checked": 0, "expected": 0, "missing": [], "mismatched": ["manifest.sessions is not an object"], "all_verified": False}
    for session_date, record in sorted(sessions.items()):
        raw_rel = record.get("sec_raw_path") if isinstance(record, dict) else None
        expected_hash = record.get("sec_sha256") if isinstance(record, dict) else None
        expected_bytes = record.get("raw_bytes") if isinstance(record, dict) else None
        if not raw_rel or not expected_hash:
            mismatched.append(f"{session_date}: missing source path or SHA-256")
            continue
        path = root / raw_rel
        if not path.is_file():
            missing.append(f"{session_date}: {raw_rel}")
            continue
        try:
            with gzip.open(path, "rb") as source:
                raw = source.read()
        except (OSError, EOFError) as exc:
            mismatched.append(f"{session_date}: gzip read failed ({type(exc).__name__})")
            continue
        checked += 1
        if _sha256(raw) != expected_hash:
            mismatched.append(f"{session_date}: source SHA-256 mismatch")
        if expected_bytes is not None and len(raw) != int(expected_bytes):
            mismatched.append(f"{session_date}: source byte-count mismatch")
    return {
        "checked": checked, "expected": len(sessions), "missing": missing,
        "mismatched": mismatched,
        "all_verified": checked == len(sessions) and not missing and not mismatched,
    }

def audit_amfi_history(root: Path) -> dict[str, Any]:
    manifest_path = root / "data" / "amfi_history" / "manifest.json"
    if not manifest_path.is_file():
        return {"snapshots": 0, "valid_snapshots": 0, "valid": False, "errors": ["AMFI manifest is missing"], "isin_rows_across_snapshots": 0}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw_hashes = {_sha256(path.read_bytes()) for path in (root / "data" / "raw" / "amfi_market_cap").glob("*.xlsx")}
    errors, total_rows, valid_snapshots = [], 0, 0
    records = manifest.get("snapshots", [])
    for record in records:
        snapshot_id = str(record.get("snapshot_id", ""))
        path = root / "data" / "amfi_history" / f"{snapshot_id}.json"
        if not path.is_file():
            errors.append(f"{snapshot_id}: normalized snapshot missing")
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        rows = payload.get("rows", [])
        ids = [str(row.get("isin", "")).strip().upper() for row in rows]
        counts: dict[str, int] = {}
        for row in rows:
            category = str(row.get("category", ""))
            counts[category] = counts.get(category, 0) + 1
        snapshot_errors = []
        if payload.get("sha256") != record.get("sha256"):
            snapshot_errors.append("normalized payload SHA differs from manifest")
        if not record.get("sha256") or record.get("sha256") not in raw_hashes:
            snapshot_errors.append("matching original XLSX SHA-256 not found")
        if len(ids) != len(set(ids)):
            snapshot_errors.append("duplicate ISIN rows")
        if len(rows) != int(record.get("row_count", -1)):
            snapshot_errors.append("row count differs from manifest")
        if counts != record.get("category_counts", {}):
            snapshot_errors.append("category counts differ from manifest")
        if payload.get("valid_from_conservative") != record.get("valid_from_conservative"):
            snapshot_errors.append("conservative validity date mismatch")
        if not rows:
            snapshot_errors.append("empty classification snapshot")
        errors.extend(f"{snapshot_id}: {item}" for item in snapshot_errors)
        if not snapshot_errors:
            valid_snapshots += 1
            total_rows += len(rows)
    return {
        "snapshots": len(records), "valid_snapshots": valid_snapshots,
        "isin_rows_across_snapshots": total_rows,
        "valid": valid_snapshots == len(records) and not errors,
        "errors": errors, "point_in_time_policy": manifest.get("policy"),
        "latest_snapshot_as_of": max((str(item.get("data_as_of", "")) for item in records), default=None),
    }

def add_universe_context_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Add transparent cross-sectional NSE proxies, not mislabelled index/sector data."""
    out = frame.copy()
    out["BROAD_MARKET_RET5"] = np.nan
    out["CAP_BUCKET_RET5"] = np.nan
    out["MARKET_VOL20"] = np.nan
    daily = out.groupby("DATE", sort=True).agg(
        broad_ret5=("RET5", "median"),
        broad_ret1=("RET1", "median"),
    )
    daily["market_vol20"] = daily["broad_ret1"].rolling(20, min_periods=15).std(ddof=0)
    out["BROAD_MARKET_RET5"] = out["DATE"].map(daily["broad_ret5"])
    out["MARKET_VOL20"] = out["DATE"].map(daily["market_vol20"])
    cap_daily = (
        out.loc[out["MARKET_CAP_CLASS"].isin(["Small Cap", "Mid Cap"])]
        .groupby(["DATE", "MARKET_CAP_CLASS"], sort=True)["RET5"]
        .median()
    )
    cap_keys = pd.MultiIndex.from_arrays([out["DATE"], out["MARKET_CAP_CLASS"]])
    out["CAP_BUCKET_RET5"] = cap_daily.reindex(cap_keys).to_numpy()
    return out


def validate_action_coverage_rights(
    action_coverage: dict[str, Any],
    data_rights: dict[str, Any],
) -> tuple[bool, dict[str, Any]]:
    """Require the action import evidence to match its training authorisation."""
    report = dict(action_coverage) if isinstance(action_coverage, dict) else {}
    rights = data_rights if isinstance(data_rights, dict) else {}
    imported_reference = str(report.get("rights_evidence") or "").strip()
    allowed_references = set(
        (rights.get("product_agreement_references") or {}).get(
            "NSE_CM_CORPORATE_ACTIONS", []
        )
    )
    authorised = (
        report.get("coverage_complete") is True
        and rights.get("training_use_verified") is True
        and bool(imported_reference)
        and imported_reference in allowed_references
    )
    if not authorised:
        report["coverage_complete"] = False
        report["status"] = "blocked_data_rights_mismatch"
        report["reason"] = (
            "Corporate-action import rights reference must exactly match a "
            "manually reviewed, date-complete agreement that permits ML training."
        )
    return bool(authorised), report


def load_price_history(
    root: Path,
    snapshots: list[dict[str, Any]] | None = None,
    actions: list[dict[str, Any]] | None = None,
    action_coverage_complete: bool = False,
    data_rights: dict[str, Any] | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    manifest = json.loads((root / "data" / "manifest.json").read_text(encoding="utf-8"))
    paths = sorted((root / "data" / "normalized").glob("sec_bhavdata_full_*.parquet"))
    if not paths:
        raise RuntimeError("No normalized NSE Parquet partitions found")
    frame = pd.concat([pd.read_parquet(path) for path in paths], ignore_index=True, sort=False)
    missing = PRICE_REQUIRED - set(frame.columns)
    if missing:
        raise RuntimeError("Normalized price schema missing: " + ", ".join(sorted(missing)))
    frame["DATE"] = pd.to_datetime(frame["EXCHANGE_DATE"], errors="coerce").dt.normalize()
    if frame["DATE"].isna().any():
        raise RuntimeError("Normalized history contains invalid exchange dates")
    frame["SYMBOL"] = frame["SYMBOL"].astype("string").str.strip().str.upper()
    frame["SERIES"] = frame["SERIES"].astype("string").str.strip().str.upper()
    if frame[["SYMBOL", "SERIES"]].isna().any().any():
        raise RuntimeError("Normalized history contains blank security identity")
    duplicate_count = int(frame.duplicated(["DATE", "SYMBOL", "SERIES"]).sum())
    if duplicate_count:
        raise RuntimeError(f"Normalized history contains {duplicate_count} duplicate security-session rows")
    expected_dates = set(manifest.get("sessions", {}).keys())
    actual_dates = set(frame["DATE"].dt.strftime("%Y-%m-%d").unique())
    missing_dates, extra_dates = sorted(expected_dates - actual_dates), sorted(actual_dates - expected_dates)
    if missing_dates or extra_dates:
        raise RuntimeError(f"Manifest/Parquet session mismatch: missing={missing_dates[:10]}, extra={extra_dates[:10]}")
    numeric = ["PREV_CLOSE", "OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE", "TTL_TRD_QNTY", "TURNOVER_LACS"]
    for col in numeric:
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    bad_prices = int((
        ~frame["CLOSE_PRICE"].gt(0) | ~frame["OPEN_PRICE"].gt(0)
        | ~frame["HIGH_PRICE"].gt(0) | ~frame["LOW_PRICE"].gt(0)
        | ~frame["PREV_CLOSE"].gt(0)
    ).sum())
    eq = frame.loc[frame["SERIES"].eq("EQ")].copy()
    if eq.empty:
        raise RuntimeError("No main-board EQ price rows found")
    eq["TURNOVER_CR"] = eq["TURNOVER_LACS"] / 100.0
    eq, action_meta = apply_corporate_actions(
        eq, actions or [], coverage_complete=bool(action_coverage_complete)
    )
    featured = add_market_session_features(eq)
    # Calculate extra returns on the shared exchange-session calendar. A missing
    # stock row must remain a missing observation, not compress the lookback.
    exchange_sessions = pd.DatetimeIndex(sorted(featured["DATE"].unique()))
    for horizon in (3, 10):
        values = pd.Series(index=featured.index, dtype="float64")
        for _, row_index in featured.groupby(["SYMBOL", "SERIES"], sort=False).groups.items():
            security = featured.loc[row_index].set_index("DATE")["CLOSE_PRICE"].sort_index()
            aligned = security.reindex(exchange_sessions)
            returns = aligned.div(aligned.shift(horizon)).sub(1)
            values.loc[row_index] = featured.loc[row_index, "DATE"].map(returns).to_numpy()
        featured[f"RET{horizon}"] = values
    intraday_range = featured["HIGH_PRICE"] - featured["LOW_PRICE"]
    featured["CLOSE_LOCATION"] = (
        (featured["CLOSE_PRICE"] - featured["LOW_PRICE"])
        / intraday_range.where(intraday_range.ne(0))
    )
    featured = featured.rename(columns={
        "FWD1": "FWD1_RAW_UNADJUSTED", "FWD5": "FWD5_RAW_UNADJUSTED",
        "FWD10": "FWD10_RAW_UNADJUSTED",
    })
    featured["ASSET_CLASS"] = "Equity"
    featured["LABEL_POLICY"] = (
        "Next exchange-session open-to-close; entry and exit share that session's "
        "post-action price basis. Close-to-close forward labels remain audit-only."
    )
    if snapshots:
        featured, pit_meta = reconstruct_point_in_time_universe(featured, snapshots)
    else:
        featured["ISIN"] = pd.NA
        featured["MARKET_CAP_CLASS"] = "Unverified"
        featured["PIT_ELIGIBLE"] = False
        featured["PIT_SNAPSHOT_ID"] = pd.NA
        featured["PIT_VALID_FROM"] = pd.NA
        featured["PIT_VALID_TO"] = pd.NA
        featured["PIT_MAPPING_STATUS"] = "amfi_history_unavailable"
        pit_meta = {
            "method": "No PIT join performed because the AMFI history failed integrity validation.",
            "rows_total": int(len(featured)), "rows_with_isin": 0,
            "rows_small_mid_eq_eligible": 0, "rows_not_eligible": int(len(featured)),
            "mapping_status_counts": {"amfi_history_unavailable": int(len(featured))},
        }
    featured = add_universe_context_features(featured)
    # These are cross-sectional proxies only: not official NIFTY returns or
    # sector-specific returns. Delivery fields are not available in UDiFF rows.
    featured["FEATURE_CONTEXT_POLICY"] = (
        "BROAD_MARKET_RET5 = median EQ RET5; CAP_BUCKET_RET5 = median RET5 by "
        "point-in-time AMFI cap category; MARKET_VOL20 = rolling 20-session "
        "standard deviation of median EQ RET1."
    )
    # Provenance hashes do not grant data-use rights. A reviewed, source-specific
    # authorisation manifest must explicitly cover every input and the full
    # historical window before this panel can be admitted for model training.
    rights = data_rights if isinstance(data_rights, dict) else {}
    rights_verified = rights.get("training_use_verified") is True
    featured["DATA_PROVIDER"] = "NSE_BHAVCOPY_ARCHIVE"
    featured["DATA_RIGHTS_VERIFIED"] = bool(rights_verified)
    featured["DATA_RIGHTS_EVIDENCE"] = (
        str(rights.get("evidence_reference") or "") if rights_verified else ""
    )
    featured["DATA_RIGHTS_SCOPE"] = (
        "Written NSE data permission verified for private ML research"
        if rights_verified else ""
    )
    featured["PAPER_TRADING_SIMULATION_ALLOWED"] = bool(
        rights.get("paper_trading_simulation_allowed") is True
    )
    meta = {
        "normalized_partitions": len(paths), "manifest_sessions": len(expected_dates),
        "normalized_sessions": len(actual_dates),
        "first_session": min(actual_dates) if actual_dates else None,
        "latest_session": max(actual_dates) if actual_dates else None,
        "normalized_rows_all_series": int(len(frame)), "mainboard_eq_rows": int(len(featured)),
        "duplicate_security_session_rows": duplicate_count,
        "rows_with_nonpositive_ohlc_or_previous_close": bad_prices,
        "forward_label": "FWD1_OPEN_TO_CLOSE",
        "corporate_actions": action_meta,
        "corporate_action_adjusted_rows": int(featured["CORPORATE_ACTION_ADJUSTED"].sum()),
        "feature_columns_present": [
            "RET1", "RET3", "RET5", "RET10", "RET20", "RET60",
            "REL_VOL20", "REL_TURN20", "BREAK20", "CLOSE_LOCATION",
            "RSI14", "MACD_HIST", "ATR_PCT", "BB_ZSCORE", "STOCH_K",
            "OBV_TREND20", "BROAD_MARKET_RET5", "CAP_BUCKET_RET5", "MARKET_VOL20",
        ],
        "feature_context_policy": "NSE EQ breadth and AMFI cap-bucket proxies; no fabricated sector, NIFTY or VIX fields.",
        "point_in_time_universe": pit_meta,
        "data_rights": data_rights if isinstance(data_rights, dict) else {},
    }
    return featured, meta

def build(root: Path, output_dir: Path) -> dict[str, Any]:
    root = root.resolve()
    output_dir = output_dir if output_dir.is_absolute() else root / output_dir
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    errors, price_meta, panel_rows = [], {}, 0
    panel_path, report_path = output_dir / "price_panel_audit.parquet", output_dir / "training_readiness.json"
    source_audit = {"all_verified": False}
    data_rights = {
        "status": "not_evaluated",
        "training_use_verified": False,
        "paper_trading_simulation_allowed": False,
        "evidence_reference": "",
        "errors": ["NSE session coverage is unavailable; data-use rights cannot be matched to the panel window."],
    }
    actions, action_coverage_complete = [], False
    action_coverage = {
        "coverage_complete": False,
        "reason": "An authorised NSE corporate-action export is not present.",
    }
    amfi = audit_amfi_history(root)
    snapshots = None
    if amfi.get("valid"):
        try:
            snapshots = load_amfi_snapshots(root)
        except Exception as exc:
            amfi["valid"] = False
            amfi.setdefault("errors", []).append("PIT snapshot load failed: " + type(exc).__name__ + ": " + str(exc))
    if not amfi.get("valid"):
        errors.extend(amfi.get("errors", []))
    try:
        manifest = json.loads((root / "data" / "manifest.json").read_text(encoding="utf-8"))
        session_dates = sorted(manifest.get("sessions", {}))
        if not session_dates:
            raise RuntimeError("NSE session manifest is empty")
        data_rights = audit_data_rights(root, session_dates[0], session_dates[-1])
        actions, action_coverage_complete, action_coverage = load_action_data(
            root, expected_start=session_dates[0], expected_end=session_dates[-1]
        )
        # Corporate-action rows may be marked adjusted only when the exact
        # import evidence reference is covered by the manually reviewed
        # corporate-action agreement in the data-rights manifest.
        action_coverage_complete, action_coverage = validate_action_coverage_rights(
            action_coverage, data_rights
        )
        source_audit = verify_source_sessions(root, manifest)
        if not source_audit.get("all_verified"):
            errors.append("One or more raw NSE source files failed provenance verification")
        panel, price_meta = load_price_history(
            root, snapshots=snapshots, actions=actions,
            action_coverage_complete=action_coverage_complete,
            data_rights=data_rights,
        )
        price_meta["corporate_action_coverage"] = action_coverage
        price_meta["data_rights"] = data_rights
        panel.to_parquet(panel_path, index=False, compression="zstd")
        panel_rows = len(panel)
    except Exception as exc:
        errors.append(f"Price-panel build failed: {type(exc).__name__}: {exc}")
    pit_summary = price_meta.get("point_in_time_universe", {})
    block_reasons = [
        "Historical ISIN/category identity is admitted only where the conservative point-in-time AMFI symbol join is unique; unmatched and ambiguous rows remain excluded.",
        "Only mapped Small/Mid-cap EQ rows are model-eligible; Large-cap, transition-window, unmatched and non-EQ rows are excluded.",
        "Corporate-action adjustment coverage must be complete and all unparsed actions must be outside the 120-session feature-contamination window.",
        "The next-session open-to-close target is generated directly from same-session NSE open/close prices; it is not a close-to-close return.",
        "NSE public-archive provenance does not establish permission for machine-learning training. A manually reviewed, source-specific authorisation manifest covering the complete window and required products is mandatory.",
    ]
    report = {
        "schema_version": 1,
        "status": "audit_complete_training_blocked" if panel_rows else "audit_blocked",
        "created_utc": pd.Timestamp.now(tz="UTC").isoformat(),
        "source_policy": "Official NSE full bhavcopy; original gzip payload SHA-256 and byte count checked against manifest.",
        "nse_source_provenance": source_audit,
        "price_panel": price_meta,
        "point_in_time_universe": price_meta.get("point_in_time_universe", {}),
        "amfi_history": amfi,
        "data_rights": data_rights,
        "dataset": {
            "path": str(panel_path.relative_to(root)) if panel_path.exists() else None,
            "rows": int(panel_rows),
            "forward_target": "FWD1_OPEN_TO_CLOSE",
            "historical_ohlcv_is_corporate_action_adjusted": bool(
                price_meta.get("corporate_actions", {}).get("coverage_complete")
                and price_meta.get("corporate_actions", {}).get("rows_adjusted", 0) > 0
            ),
            "forward_target_is_same_session_open_to_close": True,
            "historical_isin_mapping_verified": False,
            "point_in_time_category_join_verified": False,
            "corporate_action_coverage_complete": bool(action_coverage_complete),
            "corporate_action_coverage": action_coverage,
            "data_rights_verified_for_training": bool(data_rights.get("training_use_verified")),
            "paper_trading_simulation_allowed": bool(data_rights.get("paper_trading_simulation_allowed")),
        },
        "model_training": {
            "status": "blocked_data_quality", "training_started": False, "eligible_rows": 0,
            "reasons": block_reasons,
        },
        "audit_errors": errors,
        "important": "This is an audit/research panel. The target is next-session open-to-close. Training remains disabled until corporate-action, PIT identity and the manually reviewed written data-use authorisation manifest pass.",
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return report

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "build" / "athena-audit")
    args = parser.parse_args()
    result = build(args.root, args.output_dir)
    print(json.dumps({
        "status": result["status"], "latest_session": result.get("price_panel", {}).get("latest_session"),
        "price_panel_rows": result["dataset"]["rows"],
        "nse_source_provenance_verified": result["nse_source_provenance"].get("all_verified", False),
        "amfi_valid": result["amfi_history"].get("valid", False),
        "model_training": result["model_training"]["status"],
        "report": str(args.output_dir / "training_readiness.json"),
    }, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
