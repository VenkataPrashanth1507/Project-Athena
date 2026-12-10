#!/usr/bin/env python3
"""Identity-only reconciliation of Upstox-unresolved ISINs against PIT AMFI symbols and NSE archives.

This audit reads only EXCHANGE_DATE, SYMBOL and SERIES from normalized NSE archives.
It never reads OHLCV/turnover columns and never writes NSE prices or labels into the
Upstox training corpus. A match is corroborating identity evidence, not an Upstox
instrument key and not permission to use NSE prices for model training.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
NSE_IDENTITY_COLUMNS = ["EXCHANGE_DATE", "SYMBOL", "SERIES"]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_symbol(value: Any) -> str:
    if value is None or pd.isna(value):
        return ""
    symbol = str(value).strip().upper()
    return "" if symbol in {"", "-", "NAN", "NONE", "<NA>"} else symbol


def _load_nse_identity_index(
    root: Path, target_symbols: set[str]
) -> tuple[pd.DataFrame, int, int]:
    """Read only identity columns and retain only symbols relevant to unresolved ISINs."""
    paths = sorted((root / "data" / "normalized").glob("sec_bhavdata_full_*.parquet"))
    if not paths:
        raise FileNotFoundError("No normalized NSE bhavcopy partitions found")
    frames = []
    archive_rows_scanned = 0
    for path in paths:
        frame = pd.read_parquet(path, columns=NSE_IDENTITY_COLUMNS)
        missing = set(NSE_IDENTITY_COLUMNS) - set(frame.columns)
        if missing:
            raise ValueError(f"{path.name} is missing identity columns: {sorted(missing)}")
        archive_rows_scanned += len(frame)
        frame["SYMBOL"] = frame["SYMBOL"].map(_normalize_symbol)
        frame = frame.loc[frame["SYMBOL"].isin(target_symbols)].copy()
        if frame.empty:
            continue
        frame["DATE"] = pd.to_datetime(frame["EXCHANGE_DATE"], errors="coerce").dt.normalize()
        if frame["DATE"].isna().any():
            raise ValueError(f"{path.name} has invalid dates for a target symbol")
        frame["SERIES"] = frame["SERIES"].astype("string").str.strip().str.upper()
        if frame["SERIES"].isna().any():
            raise ValueError(f"{path.name} has missing series for a target symbol")
        frames.append(frame[["DATE", "SYMBOL", "SERIES"]])
    if frames:
        index = pd.concat(frames, ignore_index=True)
    else:
        index = pd.DataFrame({
            "DATE": pd.Series(dtype="datetime64[ns]"),
            "SYMBOL": pd.Series(dtype="string"),
            "SERIES": pd.Series(dtype="string"),
        })
    duplicate = index.duplicated(["DATE", "SYMBOL", "SERIES"])
    if duplicate.any():
        raise ValueError(
            f"NSE identity index contains {int(duplicate.sum())} duplicate date/symbol/series rows"
        )
    return (
        index.sort_values(["DATE", "SYMBOL", "SERIES"]).reset_index(drop=True),
        len(paths),
        archive_rows_scanned,
    )


def build_identity_audit(root: Path = ROOT, output_dir: Path | None = None) -> dict[str, Any]:
    root = Path(root).resolve()
    upstox_dir = root / "data" / "upstox"
    manifest_path = upstox_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError("Upstox corpus manifest is missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    unresolved = sorted(set(str(value).strip().upper() for value in manifest.get("unresolved_selected_isins", [])))
    declared_count = int(manifest.get("unresolved_selected_isin_count", len(unresolved)))
    if len(unresolved) != declared_count:
        raise ValueError(
            f"Unresolved ISIN count mismatch: manifest says {declared_count}, list contains {len(unresolved)}"
        )
    if any(not value.startswith("INE") or len(value) != 12 for value in unresolved):
        raise ValueError("Unresolved ISIN list contains an invalid ISIN")

    membership_name = str(manifest.get("amfi_membership_file") or "amfi_membership.parquet")
    membership_path = upstox_dir / membership_name
    expected_hash = str(manifest.get("amfi_membership_file_sha256") or "")
    if not membership_path.is_file() or not expected_hash or sha256(membership_path) != expected_hash:
        raise ValueError("AMFI membership file is missing or its SHA-256 does not match the Upstox manifest")
    membership = pd.read_parquet(membership_path)
    required_membership = {"isin", "nse_symbol", "category", "valid_from", "valid_to", "snapshot_id"}
    missing = required_membership - set(membership.columns)
    if missing:
        raise ValueError(f"AMFI membership file is missing columns: {sorted(missing)}")
    membership["isin"] = membership["isin"].astype("string").str.strip().str.upper()
    membership["nse_symbol"] = membership["nse_symbol"].map(_normalize_symbol)
    membership["valid_from"] = pd.to_datetime(membership["valid_from"], errors="coerce").dt.normalize()
    membership["valid_to"] = pd.to_datetime(membership["valid_to"], errors="coerce").dt.normalize()
    if membership[["valid_from", "valid_to"]].isna().any().any():
        raise ValueError("AMFI membership contains invalid validity windows")
    if (membership["valid_from"] > membership["valid_to"]).any():
        raise ValueError("AMFI membership contains reversed validity windows")

    target_membership = membership.loc[membership["isin"].isin(unresolved)]
    target_symbols = {
        symbol for symbol in target_membership["nse_symbol"].map(_normalize_symbol)
        if symbol
    }
    nse, nse_partitions, archive_rows_scanned = _load_nse_identity_index(
        root, target_symbols
    )
    nse_by_symbol = {
        symbol: group
        for symbol, group in nse.groupby("SYMBOL", sort=False)
    }
    empty_observations = nse.iloc[0:0]
    bse_only = {
        str(item.get("isin", "")).strip().upper()
        for item in manifest.get("instrument_search_bse_only_isins", [])
        if isinstance(item, dict) and item.get("isin")
    }

    results: list[dict[str, Any]] = []
    for isin in unresolved:
        rows = membership.loc[membership["isin"].eq(isin)].sort_values("valid_from")
        detail: list[dict[str, Any]] = []
        symbols: set[str] = set()
        categories: set[str] = set()
        eq_sessions: set[str] = set()
        other_series_sessions: set[str] = set()
        for member in rows.itertuples(index=False):
            symbol = _normalize_symbol(member.nse_symbol)
            category = str(member.category or "").strip()
            categories.add(category) if category else None
            entry = {
                "snapshot_id": str(member.snapshot_id),
                "symbol": symbol or None,
                "category": category or None,
                "valid_from": member.valid_from.date().isoformat(),
                "valid_to": member.valid_to.date().isoformat(),
                "eq_session_count": 0,
                "eq_first_seen": None,
                "eq_last_seen": None,
                "other_series_counts": {},
            }
            if symbol:
                symbols.add(symbol)
                observed = nse_by_symbol.get(symbol, empty_observations)
                observed = observed.loc[
                    observed["DATE"].between(member.valid_from, member.valid_to)
                ]
                eq = observed.loc[observed["SERIES"].eq("EQ"), "DATE"]
                others = observed.loc[~observed["SERIES"].eq("EQ")]
                entry["eq_session_count"] = int(eq.nunique())
                if not eq.empty:
                    entry["eq_first_seen"] = eq.min().date().isoformat()
                    entry["eq_last_seen"] = eq.max().date().isoformat()
                    eq_sessions.update(eq.dt.strftime("%Y-%m-%d").tolist())
                if not others.empty:
                    counts = others["SERIES"].value_counts().to_dict()
                    entry["other_series_counts"] = {str(k): int(v) for k, v in counts.items()}
                    other_series_sessions.update(others["DATE"].dt.strftime("%Y-%m-%d").tolist())
            detail.append(entry)

        if eq_sessions:
            outcome = "nse_eq_history_observed"
        elif other_series_sessions:
            outcome = "nse_non_eq_history_only"
        elif symbols:
            outcome = "amfi_symbols_not_observed_in_nse_archive"
        else:
            outcome = "no_amfi_nse_symbol_history"
        results.append({
            "isin": isin,
            "identity_audit_outcome": outcome,
            "upstox_bse_only_match": isin in bse_only,
            "amfi_snapshots": len(rows),
            "amfi_symbols": sorted(symbols),
            "amfi_categories": sorted(categories),
            "nse_eq_sessions_observed": len(eq_sessions),
            "nse_non_eq_sessions_observed": len(other_series_sessions),
            "snapshot_details": detail,
        })

    outcome_counts = pd.Series(
        [item["identity_audit_outcome"] for item in results], dtype="string"
    ).value_counts().to_dict()
    report = {
        "schema_version": 1,
        "status": "identity_audit_complete",
        "created_utc": pd.Timestamp.now(tz="UTC").isoformat(),
        "purpose": "Corroborate historical AMFI ISIN-to-NSE-symbol identity for Upstox-unresolved ISINs.",
        "unresolved_selected_isins": len(unresolved),
        "outcome_counts": {str(k): int(v) for k, v in outcome_counts.items()},
        "upstox_bse_only_matches": len(bse_only.intersection(unresolved)),
        "suspended_master_matches_total_from_source_manifest": int(manifest.get("suspended_instrument_matches", 0)),
        "nse_identity_archive": {
            "partitions": nse_partitions,
            "archive_rows_scanned_identity_columns_only": archive_rows_scanned,
            "target_symbol_rows_indexed": int(len(nse)),
            "target_symbol_count": len(target_symbols),
            "first_date": nse["DATE"].min().date().isoformat() if not nse.empty else None,
            "last_date": nse["DATE"].max().date().isoformat() if not nse.empty else None,
            "columns_read": NSE_IDENTITY_COLUMNS,
        },
        "amfi_membership_sha256_verified": True,
        "upstox_corpus_manifest_sha256": sha256(manifest_path),
        "price_fields_read": False,
        "nse_prices_written_to_upstox_corpus": False,
        "interpretation": (
            "An NSE EQ archive match corroborates an AMFI symbol/ISIN mapping within that snapshot's conservative validity window. "
            "It does not create an Upstox instrument key, does not recover Upstox candles, and does not authorize NSE prices for Upstox training."
        ),
        "results": results,
    }

    output_dir = Path(output_dir) if output_dir else root / "build" / "upstox-identity-audit"
    output_dir = output_dir if output_dir.is_absolute() else root / output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "identity_reconciliation.json"
    csv_path = output_dir / "identity_reconciliation.csv"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    flat_rows = [{
        key: value for key, value in item.items() if key != "snapshot_details"
    } for item in results]
    pd.DataFrame(flat_rows).to_csv(csv_path, index=False)
    report["report_path"] = str(json_path)
    report["csv_path"] = str(csv_path)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output-dir", type=Path, default=None)
    args = parser.parse_args()
    report = build_identity_audit(args.root, args.output_dir)
    print(json.dumps({
        "status": report["status"],
        "unresolved_selected_isins": report["unresolved_selected_isins"],
        "outcome_counts": report["outcome_counts"],
        "upstox_bse_only_matches": report["upstox_bse_only_matches"],
        "nse_identity_archive": report["nse_identity_archive"],
        "report_path": report["report_path"],
        "csv_path": report["csv_path"],
        "price_fields_read": report["price_fields_read"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
