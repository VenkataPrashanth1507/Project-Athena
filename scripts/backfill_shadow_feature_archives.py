#!/usr/bin/env python3
"""Backfill immutable full-universe feature sidecars from verified PIT NSE history."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
import re

import numpy as np
import pandas as pd

from dashboard_metrics import add_market_session_features
from daily_model_performance import load_verified_prices
from prediction_engine_v3 import add_prediction_features, rank_liquidity_aware, rank_precision_first, rank_v3
from run_parallel_shadow import build_feature_universe

ROOT = Path(__file__).resolve().parents[1]
SHADOW_DAILY = ROOT / "data" / "shadow" / "daily"
FEATURE_DAILY = ROOT / "data" / "shadow" / "features" / "daily"
ELIGIBLE_CLASSES = {"Small Cap", "Mid Cap"}
ISIN_PATTERN = re.compile(r"INE[A-Z0-9]{9}")


def add_lagged_median_turnover(
    frame: pd.DataFrame,
    *,
    window_sessions: int = 20,
    min_periods: int = 15,
) -> pd.DataFrame:
    """Add the prior-session turnover median on the shared exchange calendar."""
    required = {"DATE", "SYMBOL", "TURNOVER_CR"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError("Turnover panel missing fields: " + ", ".join(sorted(missing)))
    if window_sessions < 1 or min_periods < 1 or min_periods > window_sessions:
        raise ValueError("Invalid turnover rolling-window policy")
    out = frame.copy()
    out["DATE"] = pd.to_datetime(out["DATE"], errors="coerce").dt.normalize()
    if out["DATE"].isna().any():
        raise ValueError("Turnover panel contains invalid dates")
    out["SYMBOL"] = out["SYMBOL"].astype("string").str.strip().str.upper()
    out["TURNOVER_CR"] = pd.to_numeric(out["TURNOVER_CR"], errors="coerce")
    sessions = pd.DatetimeIndex(sorted(out["DATE"].unique()))
    out["MEDIAN_TURNOVER_CR"] = np.nan
    for symbol, indices in out.groupby("SYMBOL", sort=False).groups.items():
        security = out.loc[indices].set_index("DATE")["TURNOVER_CR"].sort_index()
        aligned = security.reindex(sessions)
        trailing = aligned.shift(1).rolling(
            window=window_sessions, min_periods=min_periods
        ).median()
        mapped = out.loc[indices, "DATE"].map(trailing)
        out.loc[indices, "MEDIAN_TURNOVER_CR"] = mapped.to_numpy()
    return out


def build_session_feature_rows(featured: pd.DataFrame, session: str) -> list[dict]:
    """Recreate the exact lagged V3/Precision feature cross-section for one date."""
    date_value = pd.Timestamp(session).normalize()
    daily = featured.loc[pd.to_datetime(featured["DATE"]).dt.normalize().eq(date_value)].copy()
    if daily.empty:
        return []
    isin = daily["ISIN"].astype("string").str.strip().str.upper()
    eligible = (
        daily["PIT_ELIGIBLE"].fillna(False).astype(bool)
        & daily["MARKET_CAP_CLASS"].isin(ELIGIBLE_CLASSES)
        & daily["SERIES"].astype(str).str.upper().eq("EQ")
        & daily["ASSET_CLASS"].astype(str).eq("Equity")
        & isin.str.fullmatch(ISIN_PATTERN, na=False)
    )
    daily = daily.loc[eligible].copy()
    if daily.empty:
        return []
    daily["ISIN"] = isin.loc[daily.index]
    daily["DATE"] = date_value
    # RADAR_SCORE is retained only as a nullable audit field. It is not an input
    # to V3/Precision-first and must not be reconstructed from future data.
    if "RADAR_SCORE" not in daily:
        daily["RADAR_SCORE"] = np.nan
    for column in ("OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE", "VOLATILITY20"):
        if column not in daily:
            daily[column] = np.nan
    featured_daily = add_prediction_features(daily)
    ranked = rank_v3(featured_daily)
    precision_ranked = rank_precision_first(featured_daily, min_families=2)
    liquidity_ranked = rank_liquidity_aware(
        featured_daily, min_turnover_cr=0.25, min_feature_coverage=0.80
    )
    return build_feature_universe(ranked, precision_ranked, liquidity_ranked)


def write_sidecar(session: str, rows: list[dict], *, root: Path = ROOT) -> str:
    """Create an immutable session-keyed sidecar; never overwrite a prior snapshot."""
    directory = Path(root) / "data" / "shadow" / "features" / "daily"
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / f"{session}-v3.2.json"
    if destination.exists():
        frozen = json.loads(destination.read_text(encoding="utf-8"))
        if frozen.get("asOf") != session or not isinstance(frozen.get("rows"), list):
            raise ValueError(f"Existing feature sidecar is invalid for {session}")
        if len(frozen["rows"]) != int(frozen.get("rowCount", -1)):
            raise ValueError(f"Existing feature sidecar row count mismatch for {session}")
        return "preserved"
    payload = {
        "schemaVersion": 1,
        "asOf": session,
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "rowCount": len(rows),
        "source": "verified NSE history + point-in-time AMFI membership; V3.2 lagged features only",
        "rankSource": "V3.2 historical reconstruction; not comparable to frozen published ranks",
        "rankComparableToPublished": False,
        "rows": rows,
    }
    temporary = destination.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(destination)
    return "created"


def ensure_turnover_cr(frame: pd.DataFrame) -> pd.DataFrame:
    """Normalize NSE turnover from lakh rupees to crore rupees exactly once."""
    result = frame.copy()
    if "TURNOVER_CR" in result:
        result["TURNOVER_CR"] = pd.to_numeric(result["TURNOVER_CR"], errors="coerce")
    elif "TURNOVER_LACS" in result:
        result["TURNOVER_CR"] = pd.to_numeric(result["TURNOVER_LACS"], errors="coerce") / 100.0
    else:
        raise ValueError("Verified NSE history has neither TURNOVER_CR nor TURNOVER_LACS")
    return result


def build(root: Path = ROOT) -> dict:
    root = Path(root).resolve()
    manifest = json.loads((root / "data" / "manifest.json").read_text(encoding="utf-8"))
    sessions = set(manifest.get("sessions", {}))
    shadow_paths = sorted(SHADOW_DAILY.glob("*-v3.2.json"))
    pending_paths = []
    preserved = []
    for shadow_path in shadow_paths:
        match = re.fullmatch(r"(\\d{4}-\\d{2}-\\d{2})-v3\\.2", shadow_path.stem)
        if not match:
            continue
        session = match.group(1)
        if session not in sessions:
            continue
        sidecar = root / "data" / "shadow" / "features" / "daily" / f"{session}-v3.2.json"
        if sidecar.exists():
            frozen = json.loads(sidecar.read_text(encoding="utf-8"))
            if frozen.get("asOf") != session or not isinstance(frozen.get("rows"), list):
                raise ValueError(f"Existing feature sidecar is invalid for {session}")
            if len(frozen["rows"]) != int(frozen.get("rowCount", -1)):
                raise ValueError(f"Existing feature sidecar row count mismatch for {session}")
            preserved.append({"session": session, "rows": len(frozen["rows"]), "status": "preserved"})
        else:
            pending_paths.append(shadow_path)

    # Avoid rebuilding the entire 500+ session feature matrix on every daily run
    # once all immutable historical sidecars have been created and validated.
    if not pending_paths:
        return {
            "status": "up_to_date",
            "sessionsWithFrozenShadow": len(preserved),
            "sidecarsCreated": 0,
            "sidecarsPreserved": len(preserved),
            "sessions": preserved,
            "sourceSessions": len(sessions),
            "sourceFirstSession": min(sessions) if sessions else None,
            "sourceLatestSession": max(sessions) if sessions else None,
            "featureBasis": "same-session close-known daily features; no forward labels or future-session inputs",
        }

    prices, verified_sessions, source_meta = load_verified_prices(root)
    if set(verified_sessions) != sessions:
        raise ValueError("Verified price history session set differs from the NSE manifest")
    required = {"DATE", "SYMBOL", "SERIES", "ISIN", "MARKET_CAP_CLASS",
                "PIT_ELIGIBLE", "PREV_CLOSE", "HIGH_PRICE", "LOW_PRICE",
                "CLOSE_PRICE", "TTL_TRD_QNTY"}
    missing = required - set(prices.columns)
    if missing:
        raise ValueError("Verified NSE history missing feature inputs: " + ", ".join(sorted(missing)))
    prices = ensure_turnover_cr(prices)
    featured = add_market_session_features(prices)
    # Reconstruct the prior 20 exchange-session median, aligned to the shared
    # exchange calendar. Missing security sessions remain missing, not compressed.
    featured = add_lagged_median_turnover(
        featured, window_sessions=20, min_periods=15
    )
    written = []
    skipped = preserved
    for shadow_path in pending_paths:
        session = shadow_path.stem
        rows = build_session_feature_rows(featured, session)
        status = write_sidecar(session, rows, root=root)
        (written if status == "created" else skipped).append({
            "session": session, "rows": len(rows), "status": status,
        })
    result = {
        "status": "available",
        "sessionsWithFrozenShadow": len(written) + len(skipped),
        "sidecarsCreated": len(written),
        "sidecarsPreserved": len(skipped),
        "sessions": written + skipped,
        "sourceSessions": len(sessions),
        "sourceFirstSession": source_meta["first_session"],
        "sourceLatestSession": source_meta["latest_session"],
        "featureBasis": "same-session close-known daily features; no forward labels or future-session inputs",
    }
    return result


if __name__ == "__main__":
    print(json.dumps(build(), ensure_ascii=False, indent=2))
