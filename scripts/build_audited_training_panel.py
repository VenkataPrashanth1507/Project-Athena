#!/usr/bin/env python3
"""Build a provenance-checked, audit-only NSE EQ price/feature panel.

Forward returns are explicitly raw/unadjusted. The output is not eligible for
model training until historical ISIN mapping, point-in-time AMFI membership and
corporate-action-adjusted labels are verified.
"""
from __future__ import annotations
import argparse
import gzip
import hashlib
import json
import re
from pathlib import Path
from datetime import date, timedelta
import sys
from typing import Any
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from dashboard_metrics import add_market_session_features  # noqa: E402
from collect_amfi_history import SNAPSHOTS as AMFI_SNAPSHOTS  # noqa: E402

PRICE_REQUIRED = {
    "EXCHANGE_DATE", "SYMBOL", "SERIES", "PREV_CLOSE", "HIGH_PRICE",
    "LOW_PRICE", "CLOSE_PRICE", "TTL_TRD_QNTY", "TURNOVER_LACS",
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

def _amfi_validity(snapshot: dict[str, Any]) -> tuple[date, date]:
    as_of = date.fromisoformat(snapshot["data_as_of"])
    valid_from = as_of + timedelta(days=6)
    valid_to = date(valid_from.year, 6 if valid_from.month == 1 else 12,
                    30 if valid_from.month == 1 else 31)
    return valid_from, valid_to


def audit_amfi_history(
    root: Path,
    coverage_start: str | None = None,
    coverage_end: str | None = None,
) -> dict[str, Any]:
    manifest_path = root / "data" / "amfi_history" / "manifest.json"
    if not manifest_path.is_file():
        return {
            "snapshots": 0, "expected_snapshots": 0, "valid_snapshots": 0,
            "valid": False, "errors": ["AMFI manifest is missing"],
            "isin_rows_across_snapshots": 0,
        }
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw_hashes = {
        _sha256(path.read_bytes())
        for path in (root / "data" / "raw" / "amfi_market_cap").glob("*.xlsx")
    }
    start = date.fromisoformat(coverage_start) if coverage_start else date.min
    end = date.fromisoformat(coverage_end) if coverage_end else date.max
    required = []
    optional = []
    for snapshot in AMFI_SNAPSHOTS:
        valid_from, valid_to = _amfi_validity(snapshot)
        item = {**snapshot, "valid_from_conservative": valid_from.isoformat(),
                "valid_to": valid_to.isoformat()}
        (required if valid_from <= end and valid_to >= start else optional).append(item)
    required_ids = {item["id"] for item in required}
    records = manifest.get("snapshots", [])
    records_by_id = {str(item.get("snapshot_id")): item for item in records}
    missing_required = [
        item for item in required if item["id"] not in records_by_id
    ]
    catalog_missing = manifest.get("missing_snapshots", [])
    errors, optional_errors = [], []
    total_rows, valid_required = 0, 0

    for item in records:
        snapshot_id = str(item.get("snapshot_id", ""))
        is_required = snapshot_id in required_ids
        path = root / "data" / "amfi_history" / f"{snapshot_id}.json"
        issues = []
        if not path.is_file():
            issues.append("normalized snapshot missing")
        else:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                rows = payload.get("rows", [])
                ids = [str(row.get("isin", "")).strip().upper() for row in rows]
                counts: dict[str, int] = {}
                for row in rows:
                    category = str(row.get("category", ""))
                    counts[category] = counts.get(category, 0) + 1
                if payload.get("sha256") != item.get("sha256"):
                    issues.append("normalized payload SHA differs from manifest")
                if not item.get("sha256") or item.get("sha256") not in raw_hashes:
                    issues.append("matching original XLSX SHA-256 not found")
                if len(ids) != len(set(ids)):
                    issues.append("duplicate ISIN rows")
                if len(rows) != int(item.get("row_count", -1)):
                    issues.append("row count differs from manifest")
                if counts != item.get("category_counts", {}):
                    issues.append("category counts differ from manifest")
                if payload.get("valid_from_conservative") != item.get("valid_from_conservative"):
                    issues.append("conservative validity date mismatch")
                if not rows:
                    issues.append("empty classification snapshot")
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
                issues.append(f"snapshot JSON invalid ({type(exc).__name__})")
        if issues:
            target = errors if is_required else optional_errors
            target.extend(f"{snapshot_id}: {issue}" for issue in issues)
        elif is_required:
            valid_required += 1
            total_rows += len(rows)

    missing_ids = [item["id"] for item in missing_required]
    errors.extend(f"{item}: required snapshot missing for current price-panel date range" for item in missing_ids)
    expected_count = len(required)
    return {
        "snapshots": expected_count,
        "expected_snapshots": expected_count,
        "valid_snapshots": valid_required,
        "valid": valid_required == expected_count and not missing_ids and not errors,
        "required_snapshot_ids": sorted(required_ids),
        "coverage_start": coverage_start,
        "coverage_end": coverage_end,
        "missing_snapshots": missing_ids,
        "catalog_snapshot_count": len(AMFI_SNAPSHOTS),
        "catalog_missing_snapshots": [item.get("snapshot_id") for item in catalog_missing],
        "optional_historical_snapshot_errors": optional_errors,
        "isin_rows_across_snapshots": total_rows,
        "errors": errors,
        "point_in_time_policy": manifest.get("policy"),
        "latest_snapshot_as_of": max((str(item.get("data_as_of", "")) for item in records), default=None),
    }


def audit_security_master_history(root: Path, expected_sessions: list[str]) -> dict[str, Any]:
    manifest_path = root / "data" / "security_master" / "manifest.json"
    if not manifest_path.is_file():
        return {
            "valid": False, "expected_sessions": len(expected_sessions),
            "collected_sessions": 0, "verified_sessions": 0,
            "missing_sessions": expected_sessions,
            "errors": ["NSE CM security-master manifest is missing"],
        }
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_date = {str(item.get("exchange_date")): item for item in manifest.get("sessions", [])}
    errors, missing, verified = [], [], 0
    for session_date in expected_sessions:
        record = by_date.get(session_date)
        if not record:
            missing.append(session_date)
            continue
        raw_path = (root / str(record.get("raw_path", ""))).resolve()
        crosswalk_path = (root / str(record.get("crosswalk_path", ""))).resolve()
        if root.resolve() not in raw_path.parents or root.resolve() not in crosswalk_path.parents:
            errors.append(f"{session_date}: security-master path escapes repository root")
            continue
        try:
            raw = raw_path.read_bytes()
            crosswalk = crosswalk_path.read_bytes()
            if _sha256(raw) != record.get("raw_sha256"):
                raise ValueError("raw security-master SHA-256 mismatch")
            if len(raw) != int(record.get("raw_bytes", -1)):
                raise ValueError("raw security-master byte-count mismatch")
            if _sha256(crosswalk) != record.get("crosswalk_sha256"):
                raise ValueError("normalized crosswalk SHA-256 mismatch")
            mapped = pd.read_csv(gzip.open(crosswalk_path, "rb"), dtype="string")
            required = {"EXCHANGE_DATE", "SYMBOL", "SERIES", "ISIN"}
            if not required.issubset(mapped.columns):
                raise ValueError("normalized crosswalk schema is incomplete")
            if mapped.empty or mapped["EXCHANGE_DATE"].astype(str).ne(session_date).any():
                raise ValueError("normalized crosswalk is empty or has the wrong session date")
            if mapped.duplicated(["EXCHANGE_DATE", "SYMBOL", "SERIES"]).any():
                raise ValueError("duplicate security-session keys in crosswalk")
            if not mapped["ISIN"].str.fullmatch(r"INE[A-Z0-9]{9}", na=False).all():
                raise ValueError("crosswalk contains invalid Indian ISIN values")
            if len(mapped) != int(record.get("crosswalk_rows", -1)):
                raise ValueError("crosswalk row count differs from manifest")
            verified += 1
        except (OSError, ValueError, TypeError, EOFError) as exc:
            errors.append(f"{session_date}: {type(exc).__name__}: {exc}")
    return {
        "valid": verified == len(expected_sessions) and not missing and not errors,
        "expected_sessions": len(expected_sessions),
        "collected_sessions": len(by_date),
        "verified_sessions": verified,
        "missing_sessions": missing,
        "errors": errors,
        "source_url": manifest.get("source_url"),
        "public_daily_archive_effective_from": manifest.get("public_daily_archive_effective_from"),
        "first_expected_session": expected_sessions[0] if expected_sessions else None,
        "last_expected_session": expected_sessions[-1] if expected_sessions else None,
    }


def load_security_master_crosswalk(root: Path) -> pd.DataFrame:
    directory = root / "data" / "normalized" / "security_master_crosswalk"
    paths = sorted(directory.glob("*.csv.gz")) if directory.exists() else []
    if not paths:
        return pd.DataFrame(columns=["DATE", "SYMBOL", "SERIES", "ISIN"])
    frames = [pd.read_csv(path, compression="gzip", dtype="string") for path in paths]
    crosswalk = pd.concat(frames, ignore_index=True, sort=False)
    crosswalk["DATE"] = pd.to_datetime(crosswalk["EXCHANGE_DATE"], errors="coerce").dt.normalize()
    for column in ("SYMBOL", "SERIES", "ISIN"):
        crosswalk[column] = crosswalk[column].astype("string").str.strip().str.upper()
    crosswalk = crosswalk.drop(columns=["EXCHANGE_DATE"])
    return crosswalk


def apply_point_in_time_amfi(
    root: Path,
    featured: pd.DataFrame,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    out = featured.copy()
    out["MARKET_CAP_CLASS"] = "Unverified"
    out["AMFI_SNAPSHOT_ID"] = pd.NA
    directory = root / "data" / "amfi_history"
    snapshots_loaded, mapping_rows = [], 0
    if directory.exists():
        for path in sorted(directory.glob("20[0-9][0-9]H[12].json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                snapshot_id = str(payload.get("snapshot_id", path.stem))
                valid_from = pd.to_datetime(payload["valid_from_conservative"], errors="raise")
                valid_to = pd.to_datetime(payload["valid_to"], errors="raise")
                category_by_isin = {
                    str(item.get("isin", "")).strip().upper(): str(item.get("category", "")).strip().title()
                    for item in payload.get("rows", [])
                    if re.fullmatch(r"INE[A-Z0-9]{9}", str(item.get("isin", "")).strip().upper())
                }
                if not category_by_isin:
                    continue
                date_mask = out["DATE"].between(valid_from, valid_to)
                category = out.loc[date_mask, "ISIN"].astype("string").str.upper().map(category_by_isin)
                matched = category.isin(["Large Cap", "Mid Cap", "Small Cap"])
                matched_index = category.index[matched]
                out.loc[matched_index, "MARKET_CAP_CLASS"] = category.loc[matched_index]
                out.loc[matched_index, "AMFI_SNAPSHOT_ID"] = snapshot_id
                mapping_rows += int(matched.sum())
                snapshots_loaded.append(snapshot_id)
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
                # The separate AMFI audit records invalid snapshots; never infer categories here.
                continue
    out["PIT_ELIGIBLE"] = (
        out["MARKET_CAP_CLASS"].isin(["Small Cap", "Mid Cap"])
        & out["SERIES"].astype(str).str.upper().eq("EQ")
    )
    return out, {
        "snapshots_loaded": snapshots_loaded,
        "classification_rows": mapping_rows,
        "classified_rows": int(out["MARKET_CAP_CLASS"].isin(["Large Cap", "Mid Cap", "Small Cap"]).sum()),
        "unclassified_rows": int(out["MARKET_CAP_CLASS"].eq("Unverified").sum()),
        "small_mid_cap_rows": int(out["PIT_ELIGIBLE"].sum()),
    }


def load_price_history(root: Path) -> tuple[pd.DataFrame, dict[str, Any]]:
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
    numeric = ["PREV_CLOSE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE", "TTL_TRD_QNTY", "TURNOVER_LACS"]
    for col in numeric:
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    bad_prices = int((~frame["CLOSE_PRICE"].gt(0) | ~frame["HIGH_PRICE"].gt(0) | ~frame["LOW_PRICE"].gt(0) | ~frame["PREV_CLOSE"].gt(0)).sum())
    eq = frame.loc[frame["SERIES"].eq("EQ")].copy()
    if eq.empty:
        raise RuntimeError("No main-board EQ price rows found")
    eq["TURNOVER_CR"] = eq["TURNOVER_LACS"] / 100.0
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
    crosswalk = load_security_master_crosswalk(root)
    if not crosswalk.empty:
        featured = featured.merge(
            crosswalk, on=["DATE", "SYMBOL", "SERIES"],
            how="left", validate="many_to_one",
        )
    else:
        featured["ISIN"] = pd.NA
    featured["ISIN"] = featured["ISIN"].astype("string").str.strip().str.upper()
    featured["ASSET_CLASS"] = "Equity"
    featured, amfi_join = apply_point_in_time_amfi(root, featured)
    featured["CORPORATE_ACTION_ADJUSTED"] = False
    featured["LABEL_POLICY"] = "Raw close-to-close; corporate actions not adjusted"
    meta = {
        "normalized_partitions": len(paths), "manifest_sessions": len(expected_dates),
        "normalized_sessions": len(actual_dates),
        "first_session": min(actual_dates) if actual_dates else None,
        "latest_session": max(actual_dates) if actual_dates else None,
        "normalized_rows_all_series": int(len(frame)), "mainboard_eq_rows": int(len(featured)),
        "duplicate_security_session_rows": duplicate_count,
        "rows_with_nonpositive_ohlc_or_previous_close": bad_prices,
        "forward_label": "FWD1_RAW_UNADJUSTED",
        "security_master_mapped_eq_rows": int(featured["ISIN"].notna().sum()),
        "security_master_unmapped_eq_rows": int(featured["ISIN"].isna().sum()),
        "security_master_identity_complete": bool(featured["ISIN"].notna().all()),
        "amfi_join": amfi_join,
        "point_in_time_category_join_complete": bool(amfi_join["classified_rows"] == len(featured)),
    }
    return featured, meta

def build(root: Path, output_dir: Path) -> dict[str, Any]:
    root = root.resolve()
    output_dir = output_dir if output_dir.is_absolute() else root / output_dir
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    errors, price_meta, panel_rows = [], {}, 0
    panel_path = output_dir / "price_panel_audit.parquet"
    report_path = output_dir / "training_readiness.json"
    source_audit = {"all_verified": False}
    security_master = {"valid": False, "errors": ["NSE security-master audit not run."]}
    manifest: dict[str, Any] = {}
    try:
        manifest = json.loads((root / "data" / "manifest.json").read_text(encoding="utf-8"))
        source_audit = verify_source_sessions(root, manifest)
        if not source_audit.get("all_verified"):
            errors.append("One or more raw NSE source files failed provenance verification")
        panel, price_meta = load_price_history(root)
        panel.to_parquet(panel_path, index=False, compression="zstd")
        panel_rows = len(panel)
        expected_sessions = sorted(manifest.get("sessions", {}).keys())
        security_master = audit_security_master_history(root, expected_sessions)
        if not security_master.get("valid"):
            errors.append("Daily NSE CM security-master coverage or provenance is incomplete.")
            errors.extend(security_master.get("errors", []))
            if security_master.get("missing_sessions"):
                errors.append(
                    "NSE security-master files missing for sessions: "
                    + ", ".join(security_master["missing_sessions"][:20])
                )
    except Exception as exc:
        errors.append(f"Price-panel build failed: {type(exc).__name__}: {exc}")
        expected_sessions = sorted(manifest.get("sessions", {}).keys()) if manifest else []
    amfi = audit_amfi_history(
        root, price_meta.get("first_session"), price_meta.get("latest_session")
    )
    if not amfi.get("valid"):
        errors.extend(amfi.get("errors", []))

    identity_verified = bool(
        security_master.get("valid")
        and price_meta.get("security_master_identity_complete") is True
    )
    pit_join_verified = bool(
        amfi.get("valid")
        and price_meta.get("point_in_time_category_join_complete") is True
    )
    universe_verified = identity_verified and pit_join_verified and source_audit.get("all_verified") is True
    block_reasons = []
    if not source_audit.get("all_verified"):
        block_reasons.append("NSE raw bhavcopy source provenance is incomplete.")
    if not identity_verified:
        block_reasons.append("Historical per-session NSE security-master ISIN mapping is incomplete.")
    if not pit_join_verified:
        block_reasons.append("Point-in-time AMFI category membership is incomplete for the panel's date range.")
    if not price_meta.get("security_master_identity_complete"):
        block_reasons.append("One or more main-board EQ rows lack a verified session-specific ISIN.")
    if not price_meta.get("point_in_time_category_join_complete"):
        block_reasons.append("One or more main-board EQ rows lack an AMFI point-in-time category.")
    block_reasons.extend([
        "Forward labels are raw close-to-close returns; corporate-action adjustments are not verified.",
        "The audit panel does not contain the complete calibrated model feature and target schema.",
        "NSE data-source permissions for this intended model-training use have not been attested.",
    ])
    report = {
        "schema_version": 1,
        "status": "audit_complete_training_blocked" if panel_rows else "audit_blocked",
        "created_utc": pd.Timestamp.now(tz="UTC").isoformat(),
        "source_policy": "Official NSE full bhavcopy and daily CM MII security master; original source SHA-256 and byte counts checked against manifests.",
        "nse_source_provenance": source_audit,
        "security_master_history": security_master,
        "price_panel": price_meta,
        "amfi_history": amfi,
        "dataset": {
            "path": str(panel_path.relative_to(root)) if panel_path.exists() else None,
            "rows": int(panel_rows),
            "sha256": _sha256(panel_path.read_bytes()) if panel_path.exists() else None,
            "forward_labels_are_corporate_action_adjusted": False,
            "historical_isin_mapping_verified": identity_verified,
            "point_in_time_category_join_verified": pit_join_verified,
            "point_in_time_feature_policy_verified": False,
            "target_policy_verified": False,
            "source_lineage_verified": bool(source_audit.get("all_verified") and security_master.get("valid")),
            "eligible_universe_coverage_verified": universe_verified,
            "source_usage_rights_verified": False,
            "licence_reference": None,
            "usage_scope": None,
        },
        "model_training": {
            "status": "blocked_data_quality",
            "training_started": False,
            "eligible_rows": 0,
            "reasons": block_reasons,
        },
        "audit_errors": errors,
        "important": "This is an audit/research panel, not a training-ready or prediction dataset. Never use FWD*_RAW_UNADJUSTED as FWD1_ADJ. Complete identity and AMFI mapping does not waive corporate-action, source-rights, leakage or model-release gates.",
    }
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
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
