"""Conservative point-in-time AMFI category reconstruction by exact NSE symbol.

NSE full bhavcopy does not contain ISIN. This module joins each historical
session only to the AMFI snapshot whose conservative validity interval covers
that session. It never uses the current category retrospectively.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

VALID_CLASSES = {"Large Cap", "Mid Cap", "Small Cap"}
ELIGIBLE_CLASSES = {"Mid Cap", "Small Cap"}


def load_amfi_snapshots(root: Path) -> list[dict[str, Any]]:
    """Load normalized AMFI snapshots named by their verified manifest."""
    root = Path(root)
    manifest_path = root / "data" / "amfi_history" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    snapshots: list[dict[str, Any]] = []
    for item in manifest.get("snapshots", []):
        snapshot_id = str(item.get("snapshot_id") or "")
        payload_path = root / "data" / "amfi_history" / (snapshot_id + ".json")
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        if payload.get("snapshot_id") != snapshot_id:
            raise ValueError(f"AMFI snapshot id mismatch: {snapshot_id}")
        if payload.get("sha256") != item.get("sha256"):
            raise ValueError(f"AMFI snapshot digest mismatch: {snapshot_id}")
        if payload.get("valid_from_conservative") != item.get("valid_from_conservative"):
            raise ValueError(f"AMFI snapshot validity mismatch: {snapshot_id}")
        if payload.get("valid_to") != item.get("valid_to"):
            raise ValueError(f"AMFI snapshot end date mismatch: {snapshot_id}")
        rows = payload.get("rows")
        if not isinstance(rows, list) or len(rows) != int(item.get("row_count", -1)):
            raise ValueError(f"AMFI snapshot row count mismatch: {snapshot_id}")
        snapshots.append(payload)
    if not snapshots:
        raise ValueError("No AMFI point-in-time snapshots are available")
    snapshots.sort(key=lambda x: str(x["valid_from_conservative"]))
    return snapshots


def _snapshot_index(snapshot: dict[str, Any]) -> tuple[dict[str, tuple[str, str]], set[str]]:
    """Return unique symbol mappings plus a set of ambiguous NSE symbols."""
    grouped: dict[str, set[tuple[str, str]]] = {}
    for row in snapshot.get("rows", []):
        symbol = str(row.get("nse_symbol") or "").strip().upper()
        isin = str(row.get("isin") or "").strip().upper()
        category = str(row.get("category") or "").strip()
        if not symbol or symbol in {"-", "NAN", "NONE"}:
            continue
        if not (len(isin) == 12 and isin.startswith("INE")):
            continue
        if category not in VALID_CLASSES:
            continue
        grouped.setdefault(symbol, set()).add((isin, category))
    ambiguous = {symbol for symbol, identities in grouped.items() if len(identities) != 1}
    unique = {
        symbol: next(iter(identities))
        for symbol, identities in grouped.items()
        if len(identities) == 1
    }
    return unique, ambiguous


def reconstruct_point_in_time_universe(
    frame: pd.DataFrame,
    snapshots: list[dict[str, Any]],
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Attach conservative PIT ISIN/category values to DATE/SYMBOL/SERIES rows."""
    required = {"DATE", "SYMBOL", "SERIES"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError("PIT join input missing: " + ", ".join(sorted(missing)))
    if not snapshots:
        raise ValueError("At least one AMFI snapshot is required")

    out = frame.copy()
    dates = pd.to_datetime(out["DATE"], errors="coerce").dt.date
    if dates.isna().any():
        raise ValueError("PIT join contains invalid dates")
    symbols = out["SYMBOL"].astype("string").str.strip().str.upper()
    series = out["SERIES"].astype("string").str.strip().str.upper()

    out["ISIN"] = pd.Series(pd.NA, index=out.index, dtype="string")
    out["MARKET_CAP_CLASS"] = pd.Series("Unverified", index=out.index, dtype="string")
    out["PIT_SNAPSHOT_ID"] = pd.Series(pd.NA, index=out.index, dtype="string")
    out["PIT_VALID_FROM"] = pd.Series(pd.NA, index=out.index, dtype="string")
    out["PIT_VALID_TO"] = pd.Series(pd.NA, index=out.index, dtype="string")
    out["PIT_MAPPING_STATUS"] = pd.Series("no_valid_snapshot", index=out.index, dtype="string")
    out["PIT_ELIGIBLE"] = False

    prepared = []
    for snapshot in snapshots:
        start = date.fromisoformat(str(snapshot["valid_from_conservative"]))
        end = date.fromisoformat(str(snapshot["valid_to"]))
        mapping, ambiguous = _snapshot_index(snapshot)
        prepared.append((start, end, str(snapshot.get("snapshot_id")), mapping, ambiguous))

    status_counts: dict[str, int] = {}
    for session_date in sorted(set(dates)):
        idx = dates.index[dates == session_date]
        selected = [item for item in prepared if item[0] <= session_date <= item[1]]
        if len(selected) > 1:
            raise ValueError(f"Overlapping AMFI validity intervals for {session_date}")
        if not selected:
            out.loc[idx, "PIT_MAPPING_STATUS"] = "no_valid_snapshot"
            continue
        start, end, snapshot_id, mapping, ambiguous = selected[0]
        out.loc[idx, "PIT_SNAPSHOT_ID"] = snapshot_id
        out.loc[idx, "PIT_VALID_FROM"] = start.isoformat()
        out.loc[idx, "PIT_VALID_TO"] = end.isoformat()
        for row_index in idx:
            raw_symbol = symbols.loc[row_index]
            raw_series = series.loc[row_index]
            symbol = "" if pd.isna(raw_symbol) else str(raw_symbol).strip()
            instrument_series = "" if pd.isna(raw_series) else str(raw_series).strip()
            if symbol in ambiguous:
                status = "ambiguous_symbol_mapping"
            elif symbol not in mapping:
                status = "symbol_not_in_snapshot"
            else:
                isin, category = mapping[symbol]
                out.at[row_index, "ISIN"] = isin
                out.at[row_index, "MARKET_CAP_CLASS"] = category
                if instrument_series != "EQ":
                    status = "not_mainboard_eq"
                elif category not in ELIGIBLE_CLASSES:
                    status = "not_small_mid_cap"
                else:
                    status = "verified_small_mid_eq"
                    out.at[row_index, "PIT_ELIGIBLE"] = True
            out.at[row_index, "PIT_MAPPING_STATUS"] = status

    for value, count in out["PIT_MAPPING_STATUS"].value_counts(dropna=False).items():
        status_counts[str(value)] = int(count)
    eligible = out["PIT_ELIGIBLE"].fillna(False).astype(bool)
    mapped = out["ISIN"].notna()
    metadata = {
        "method": "Exact NSE SYMBOL joined to the AMFI snapshot whose conservative validity interval contains the exchange session.",
        "snapshots_available": len(snapshots),
        "rows_total": int(len(out)),
        "rows_with_isin": int(mapped.sum()),
        "rows_small_mid_eq_eligible": int(eligible.sum()),
        "rows_not_eligible": int((~eligible).sum()),
        "mapping_status_counts": status_counts,
        "validity_policy": "First five calendar days after each AMFI half-year data boundary are deliberately unclassified.",
        "identity_warning": "NSE full bhavcopy has no ISIN field. Exact symbol joins with ambiguous/unmatched identities remain unverified; no current-symbol mapping is applied retrospectively.",
    }
    return out, metadata
