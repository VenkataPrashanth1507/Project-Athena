#!/usr/bin/env python3
"""Safely append a complete Upstox daily refresh to the private historical corpus.

The collector writes each run to a scratch directory. This merger accepts only
full-universe, rights-gated, timestamped incremental responses whose session
range starts strictly after the existing corpus. Old candles are never replaced:
duplicate ISIN/session keys fail closed. The manifest is written last.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from datetime import date, timedelta, datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_STATUSES = {"complete", "complete_with_exclusions"}
REQUIRED_CANDLE_COLUMNS = {
    "isin", "instrument_key", "instrument_key_source", "series", "date",
    "open", "high", "low", "close", "volume", "source_timestamp",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read valid JSON {path}: {type(exc).__name__}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return value


def _validate_source_manifest(manifest: dict[str, Any], label: str) -> None:
    if manifest.get("provider") != "Upstox":
        raise ValueError(f"{label} provider is not Upstox")
    if manifest.get("rights_mode") != "private_personal_use_only":
        raise ValueError(f"{label} private-use rights gate is not satisfied")
    if manifest.get("status") not in ALLOWED_STATUSES:
        raise ValueError(f"{label} collection status is not complete: {manifest.get('status')!r}")
    if manifest.get("training_started") is not False or manifest.get("training_ready") is not False:
        raise ValueError(f"{label} source manifest has an unexpected training state")
    if int(manifest.get("max_instruments_test_limit", -1)) != 0:
        raise ValueError(f"{label} is not a complete-universe collection")
    selected = int(manifest.get("selected_isins", 0))
    if selected <= 0:
        raise ValueError(f"{label} selected ISIN count is empty")
    if int(manifest.get("candle_api_error_count", -1)) != 0:
        raise ValueError(f"{label} contains failed Upstox candle requests")
    if float(manifest.get("resolved_nse_candle_coverage_pct", 0.0)) < 90.0:
        raise ValueError(f"{label} resolved NSE candle coverage is below 90%")
    if int(manifest.get("corporate_action_request_success_isins", -1)) != selected:
        raise ValueError(f"{label} corporate-action response coverage is incomplete")
    if int(manifest.get("corporate_action_error_count", -1)) != 0:
        raise ValueError(f"{label} contains corporate-action API errors")
    if not manifest.get("from_date") or not manifest.get("to_date"):
        raise ValueError(f"{label} has no explicit collection date range")


def _load_shards(base: Path, manifest: dict[str, Any], label: str) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    entries = manifest.get("candles_files")
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"{label} manifest has no partitioned candle shards")
    frames: list[pd.DataFrame] = []
    validated: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError(f"{label} contains an invalid candle-shard entry")
        relative = Path(str(entry.get("path") or ""))
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"{label} contains an unsafe candle-shard path")
        path = base / relative
        if not path.is_file() or sha256(path) != entry.get("sha256"):
            raise ValueError(f"{label} candle-shard missing or hash mismatch: {relative}")
        frame = pd.read_parquet(path)
        if len(frame) != int(entry.get("rows", -1)):
            raise ValueError(f"{label} candle-shard row count mismatch: {relative}")
        missing = REQUIRED_CANDLE_COLUMNS - set(frame.columns)
        if missing:
            raise ValueError(f"{label} candle shard missing columns: {', '.join(sorted(missing))}")
        frames.append(frame)
        validated.append({
            "path": relative.as_posix(),
            "year": int(entry.get("year")),
            "rows": int(len(frame)),
            "sha256": str(entry["sha256"]),
        })
    result = pd.concat(frames, ignore_index=True, sort=False)
    if result.empty:
        raise ValueError(f"{label} candle dataset is empty")
    result["isin"] = result["isin"].astype(str).str.strip().str.upper()
    result["date"] = pd.to_datetime(result["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    if result["date"].isna().any() or result["isin"].eq("").any():
        raise ValueError(f"{label} candles contain missing identity or invalid dates")
    if result.duplicated(["isin", "date"]).any():
        raise ValueError(f"{label} contains duplicate ISIN/session candles")
    return result, validated


def _atomic_copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    shutil.copyfile(source, temporary)
    os.replace(temporary, destination)


def merge_incremental(existing_dir: Path, incremental_dir: Path) -> dict[str, Any]:
    existing_dir = Path(existing_dir).resolve()
    incremental_dir = Path(incremental_dir).resolve()
    existing_manifest_path = existing_dir / "manifest.json"
    incremental_manifest_path = incremental_dir / "manifest.json"
    if not existing_manifest_path.is_file():
        raise FileNotFoundError("Existing Upstox manifest is missing; refusing to initialise by merge")
    if not incremental_manifest_path.is_file():
        raise FileNotFoundError("Incremental Upstox manifest is missing")

    existing_manifest = read_json(existing_manifest_path)
    incremental_manifest = read_json(incremental_manifest_path)
    _validate_source_manifest(existing_manifest, "Existing corpus")
    _validate_source_manifest(incremental_manifest, "Incremental collection")

    previous_to = date.fromisoformat(str(existing_manifest["to_date"]))
    incoming_from = date.fromisoformat(str(incremental_manifest["from_date"]))
    incoming_to = date.fromisoformat(str(incremental_manifest["to_date"]))
    if incoming_from <= previous_to:
        raise ValueError("Incremental date range overlaps the existing corpus; append-only merge refused")
    if incoming_to < incoming_from:
        raise ValueError("Incremental date range is reversed")

    old_rows, old_shards = _load_shards(existing_dir, existing_manifest, "Existing corpus")
    new_rows, new_shards = _load_shards(incremental_dir, incremental_manifest, "Incremental collection")
    if old_rows["series"].isna().any() or old_rows["series"].astype(str).str.strip().eq("").any():
        raise ValueError("Existing corpus has missing NSE series values; run the corrected full bootstrap before incremental refresh")
    if not old_rows["series"].astype(str).str.upper().eq("EQ").any():
        raise ValueError("Existing corpus has no verified EQ trading-series candles; run the corrected full bootstrap")
    if int(existing_manifest.get("candle_rows", -1)) != len(old_rows):
        raise ValueError("Existing manifest candle_rows does not match verified shards")
    if int(incremental_manifest.get("candle_rows", -1)) != len(new_rows):
        raise ValueError("Incremental manifest candle_rows does not match verified shards")
    new_dates = pd.to_datetime(new_rows["date"], errors="coerce")
    if (new_dates.dt.date < incoming_from).any() or (new_dates.dt.date > incoming_to).any():
        raise ValueError("Incremental candles fall outside the declared collection range")
    if new_rows["series"].isna().any() or new_rows["series"].astype(str).str.strip().eq("").any():
        raise ValueError("Incremental candles have no NSE trading-series identity")
    if not new_rows["instrument_key"].astype(str).str.startswith("NSE_EQ|").all():
        raise ValueError("Incremental candles contain a non-NSE instrument key")

    overlap = set(zip(old_rows["isin"], old_rows["date"])) & set(zip(new_rows["isin"], new_rows["date"]))
    if overlap:
        raise ValueError(f"Incremental collection overlaps {len(overlap)} existing ISIN/session keys")

    membership_name = str(incremental_manifest.get("amfi_membership_file") or "")
    actions_name = str(incremental_manifest.get("corporate_actions_file") or "")
    if not membership_name or not actions_name:
        raise ValueError("Incremental manifest is missing membership/corporate-action filenames")
    membership_source = incremental_dir / membership_name
    actions_source = incremental_dir / actions_name
    if not membership_source.is_file() or sha256(membership_source) != incremental_manifest.get("amfi_membership_file_sha256"):
        raise ValueError("Incremental AMFI membership file is missing or has a hash mismatch")
    if not actions_source.is_file() or sha256(actions_source) != incremental_manifest.get("corporate_actions_file_sha256"):
        raise ValueError("Incremental corporate-actions file is missing or has a hash mismatch")
    actions_payload = read_json(actions_source)
    if int(actions_payload.get("request_success_count", -1)) != int(incremental_manifest["selected_isins"]):
        raise ValueError("Incremental corporate-actions payload coverage does not match its manifest")
    if int(actions_payload.get("request_error_count", -1)) != 0:
        raise ValueError("Incremental corporate-actions payload contains errors")

    combined = pd.concat([old_rows, new_rows], ignore_index=True, sort=False)
    combined["date"] = pd.to_datetime(combined["date"], errors="raise").dt.strftime("%Y-%m-%d")
    combined = combined.sort_values(["date", "isin"]).reset_index(drop=True)
    if combined.duplicated(["isin", "date"]).any():
        raise ValueError("Combined Upstox corpus contains duplicate ISIN/session keys")

    old_by_path = {entry["path"]: entry for entry in old_shards}
    incoming_years = set(int(value) for value in pd.to_datetime(new_rows["date"]).dt.year.unique())
    merged_shards: list[dict[str, Any]] = []
    for year in sorted(int(value) for value in pd.to_datetime(combined["date"]).dt.year.unique()):
        path = existing_dir / "candles" / f"year={year}" / "part-000.parquet"
        relative = path.relative_to(existing_dir).as_posix()
        if year in incoming_years:
            group = combined.loc[pd.to_datetime(combined["date"]).dt.year.eq(year)].copy()
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(path.name + ".tmp")
            group.to_parquet(temporary, index=False, compression="zstd")
            os.replace(temporary, path)
            entry = {
                "path": relative,
                "year": year,
                "rows": int(len(group)),
                "sha256": sha256(path),
            }
        else:
            entry = old_by_path.get(relative)
            if entry is None:
                raise ValueError(f"Existing manifest is missing an unchanged year shard: {relative}")
        merged_shards.append(entry)

    membership_destination = existing_dir / "amfi_membership.parquet"
    actions_destination = existing_dir / "corporate_actions.json"
    _atomic_copy(membership_source, membership_destination)
    _atomic_copy(actions_source, actions_destination)

    merged_manifest = dict(incremental_manifest)
    merged_manifest.update({
        "from_date": str(existing_manifest["from_date"]),
        "to_date": str(incremental_manifest["to_date"]),
        "candle_rows": int(len(combined)),
        "candles_file": None,
        "candles_file_sha256": None,
        "candles_files": merged_shards,
        "candles_file_count": len(merged_shards),
        "amfi_membership_file": "amfi_membership.parquet",
        "amfi_membership_file_sha256": sha256(membership_destination),
        "corporate_actions_file": "corporate_actions.json",
        "corporate_actions_file_sha256": sha256(actions_destination),
        "training_started": False,
        "training_ready": False,
        "series_counts": {
            str(key): int(value)
            for key, value in combined["series"].fillna("").astype(str).str.upper().value_counts().items()
        },
        "rows_with_missing_series": int(
            combined["series"].isna().sum()
            + combined["series"].astype(str).str.strip().eq("").sum()
        ),
        "incremental_refresh": {
            "previous_to_date": previous_to.isoformat(),
            "appended_from_date": incoming_from.isoformat(),
            "appended_to_date": incoming_to.isoformat(),
            "appended_candle_rows": int(len(new_rows)),
            "total_candle_rows": int(len(combined)),
            "base_manifest_sha256": sha256(existing_manifest_path),
            "incremental_source_manifest_sha256": sha256(incremental_manifest_path),
            "merged_at": datetime.now(timezone.utc).isoformat(),
        },
    })
    merged_manifest["training_blockers"] = [
        item for item in merged_manifest.get("training_blockers", [])
        if "No Upstox historical-candle ingestion has yet passed" not in str(item)
    ]
    merged_manifest["training_blockers"].append(
        "Adjusted historical prices and complete chronological forward-test outcomes must be rebuilt and independently validated before scoring."
    )
    temporary_manifest = existing_manifest_path.with_name(existing_manifest_path.name + ".tmp")
    temporary_manifest.write_text(
        json.dumps(merged_manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary_manifest, existing_manifest_path)
    return {
        "status": merged_manifest["status"],
        "from_date": merged_manifest["from_date"],
        "to_date": merged_manifest["to_date"],
        "appended_candle_rows": int(len(new_rows)),
        "total_candle_rows": int(len(combined)),
        "candle_shards": len(merged_shards),
        "selected_isins": int(merged_manifest["selected_isins"]),
        "corporate_action_events": int(merged_manifest.get("corporate_action_event_rows", 0)),
        "manifest_sha256": sha256(existing_manifest_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--existing-dir", type=Path, default=ROOT / "data" / "upstox")
    parser.add_argument("--incremental-dir", type=Path, required=True)
    args = parser.parse_args()
    result = merge_incremental(args.existing_dir, args.incremental_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
