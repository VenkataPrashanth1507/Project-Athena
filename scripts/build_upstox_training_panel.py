#!/usr/bin/env python3
# Keep this builder wired into the historical research CI path.
"""Build an audited Upstox-only, point-in-time, corporate-action-adjusted training panel.

This script never substitutes NSE prices and never marks unresolved corporate
actions as adjusted. It writes a panel only from a complete private Upstox corpus.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from indian_prediction_model import FEATURES

ROOT = Path(__file__).resolve().parents[1]
ISIN_RE = re.compile(r"^INE[A-Z0-9]{9}$")
RATIO_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)\s*$")


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def parse_ratio(value: Any) -> tuple[float, float] | None:
    match = RATIO_RE.fullmatch(str(value or ""))
    if not match:
        return None
    first, second = float(match.group(1)), float(match.group(2))
    if first <= 0 or second <= 0:
        return None
    return first, second


def _parse_action_date(value: Any) -> pd.Timestamp | None:
    """Parse ISO dates without day-first ambiguity; accept Upstox's text dates too."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if re.match(r"^\d{4}-\d{2}-\d{2}(?:$|[Tt\s])", text):
        parsed = pd.to_datetime(text[:10], format="%Y-%m-%d", errors="coerce")
    else:
        parsed = pd.to_datetime(text, errors="coerce", dayfirst=True)
    return pd.Timestamp(parsed).normalize() if pd.notna(parsed) else None


def parse_event_date(event: dict[str, Any]) -> pd.Timestamp | None:
    parsed = _parse_action_date(event.get("expiry_date"))
    if parsed is not None:
        return parsed
    for detail in event.get("event_details", []) or []:
        if not isinstance(detail, dict):
            continue
        label = re.sub(r"[^a-z0-9]+", " ", str(detail.get("name") or "").lower()).strip()
        # Upstox documents labels such as "Ex dividend date", not only "Ex date".
        if re.search(r"\bex\b.*\bdate\b", label):
            parsed = _parse_action_date(detail.get("value"))
            if parsed is not None:
                return parsed
    return None


def event_issue_price(event: dict[str, Any]) -> float | None:
    for detail in event.get("event_details", []) or []:
        if not isinstance(detail, dict):
            continue
        label = str(detail.get("name") or "").lower()
        if "issue price" in label or "subscription price" in label:
            match = re.search(r"(\d+(?:\.\d+)?)", str(detail.get("value") or ""))
            if match:
                value = float(match.group(1))
                return value if value > 0 else None
    return None


def corporate_action_factor(
    event: dict[str, Any],
    previous_close: float | None,
) -> tuple[float, float, str] | tuple[None, None, str]:
    """Return (historical price factor, historical share-volume factor, type).

    Upstox ratio A:B is treated as new shares : existing shares. Ambiguous or
    unsupported price-affecting actions fail closed for that instrument.
    """
    name = str(event.get("name") or "").strip().lower()
    ratio = parse_ratio(event.get("ratio"))
    if "split" in name or "stock split" in name:
        if ratio is None:
            return None, None, "unresolved_split_ratio"
        new_shares, old_shares = ratio
        return old_shares / new_shares, new_shares / old_shares, "split"
    if "bonus" in name:
        if ratio is None:
            return None, None, "unresolved_bonus_ratio"
        bonus_shares, existing_shares = ratio
        multiplier = (bonus_shares + existing_shares) / existing_shares
        return 1.0 / multiplier, multiplier, "bonus"
    if "dividend" in name:
        try:
            amount = float(event.get("amount"))
        except (TypeError, ValueError):
            return None, None, "unresolved_dividend_amount"
        if previous_close is None or previous_close <= 0 or amount <= 0 or amount >= previous_close:
            return None, None, "unresolved_dividend_reference_price"
        return (previous_close - amount) / previous_close, 1.0, "dividend"
    if "rights" in name:
        if ratio is None or previous_close is None or previous_close <= 0:
            return None, None, "unresolved_rights_ratio_or_reference_price"
        issue_price = event_issue_price(event)
        if issue_price is None:
            return None, None, "unresolved_rights_issue_price"
        new_shares, existing_shares = ratio
        terp = (
            previous_close * existing_shares + issue_price * new_shares
        ) / (existing_shares + new_shares)
        factor = terp / previous_close
        multiplier = (new_shares + existing_shares) / existing_shares
        if factor <= 0:
            return None, None, "invalid_rights_adjustment_factor"
        return factor, multiplier, "rights"
    # These events do not mechanically change per-share OHLC. They remain in
    # the audit ledger but do not create a price-series adjustment.
    non_price_events = (
        "buyback", "board meeting", "agm", "egm", "annual general",
        "extraordinary general", "financial results", "interest payment",
        "coupon payment", "debenture redemption",
    )
    if any(token in name for token in non_price_events):
        return 1.0, 1.0, "no_mechanical_price_adjustment"
    return None, None, "unsupported_corporate_action"


def adjust_instrument_prices(
    frame: pd.DataFrame,
    events: list[dict[str, Any]],
) -> tuple[pd.DataFrame | None, list[dict[str, Any]]]:
    """Adjust OHLCV to a consistent post-action share/price basis."""
    data = frame.sort_values("DATE").copy().reset_index(drop=True)
    dates = pd.to_datetime(data["DATE"]).dt.normalize()
    unique_dates = list(dates)
    price_factor = np.ones(len(data), dtype=float)
    share_factor = np.ones(len(data), dtype=float)
    audit: list[dict[str, Any]] = []
    first_date, last_date = unique_dates[0], unique_dates[-1]

    dated_events: dict[pd.Timestamp, list[dict[str, Any]]] = {}
    non_price_event_tokens = (
        "buyback", "board meeting", "agm", "egm", "annual general",
        "extraordinary general", "financial results", "interest payment",
        "coupon payment", "debenture redemption",
    )
    for event in events:
        event_name = str(event.get("name") or "").strip().lower()
        if any(token in event_name for token in non_price_event_tokens):
            audit.append({
                "isin": str(event.get("isin") or ""),
                "name": event.get("name"),
                "exDate": None,
                "status": "no_mechanical_price_adjustment",
            })
            continue
        ex_date = parse_event_date(event)
        if ex_date is None:
            # Events with no recognizable ex-date cannot safely be aligned.
            audit.append({
                "isin": str(event.get("isin") or ""),
                "name": event.get("name"),
                "exDate": None,
                "status": "unresolved_missing_ex_date",
            })
            return None, audit
        if ex_date < first_date or ex_date > last_date:
            audit.append({
                "isin": str(event.get("isin") or ""),
                "name": event.get("name"),
                "exDate": ex_date.date().isoformat(),
                "status": "outside_candle_history_no_adjustment_needed",
            })
            continue
        ex_positions = [i for i, value in enumerate(unique_dates) if value >= ex_date]
        if not ex_positions:
            continue
        ex_session_index = ex_positions[0]
        ex_session = unique_dates[ex_session_index]
        dated_events.setdefault(ex_session, []).append(event)

    for ex_session, session_events in dated_events.items():
        # Multiple price-affecting events on one ex-date can interact (e.g.
        # split + dividend). Without a documented sequencing rule, exclude.
        if len(session_events) > 1:
            audit.append({
                "isin": str(session_events[0].get("isin") or ""),
                "exDate": ex_session.date().isoformat(),
                "status": "unresolved_multiple_actions_same_ex_date",
                "eventNames": [event.get("name") for event in session_events],
            })
            return None, audit
        event = session_events[0]
        ex_index = unique_dates.index(ex_session)
        previous_close = float(data.loc[ex_index - 1, "CLOSE_PRICE"]) if ex_index > 0 else None
        factor, share_multiplier, action_type = corporate_action_factor(event, previous_close)
        if factor is None or share_multiplier is None:
            audit.append({
                "isin": str(event.get("isin") or ""),
                "name": event.get("name"),
                "exDate": ex_session.date().isoformat(),
                "status": action_type,
            })
            return None, audit
        if not (0.001 <= factor <= 10.0 and 0.1 <= share_multiplier <= 1000.0):
            audit.append({
                "isin": str(event.get("isin") or ""),
                "name": event.get("name"),
                "exDate": ex_session.date().isoformat(),
                "status": "implausible_adjustment_factor",
                "priceFactor": factor,
                "shareMultiplier": share_multiplier,
            })
            return None, audit
        price_factor[:ex_index] *= factor
        share_factor[:ex_index] *= share_multiplier
        audit.append({
            "isin": str(event.get("isin") or ""),
            "name": event.get("name"),
            "exDate": ex_session.date().isoformat(),
            "status": "adjusted",
            "actionType": action_type,
            "historicalPriceFactor": factor,
            "historicalShareFactor": share_multiplier,
        })

    for column in ("OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE"):
        data[column] = pd.to_numeric(data[column], errors="coerce") * price_factor
    data["TTL_TRD_QNTY"] = pd.to_numeric(data["TTL_TRD_QNTY"], errors="coerce") * share_factor
    data["ADJ_PRICE_FACTOR"] = price_factor
    data["ADJ_SHARE_FACTOR"] = share_factor
    data["CORPORATE_ACTION_ADJUSTED"] = True
    return data, audit


def add_model_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Compute only backward-looking features from adjusted Upstox OHLCV."""
    result = frame.sort_values(["ISIN", "DATE"]).copy()
    groups = result.groupby("ISIN", sort=False, group_keys=False)

    result["PREV_CLOSE"] = groups["CLOSE_PRICE"].shift(1)
    result["RET1"] = groups["CLOSE_PRICE"].pct_change(1, fill_method=None)
    result["RET3"] = groups["CLOSE_PRICE"].pct_change(3, fill_method=None)
    result["RET5"] = groups["CLOSE_PRICE"].pct_change(5, fill_method=None)
    result["RET10"] = groups["CLOSE_PRICE"].pct_change(10, fill_method=None)
    result["RET20"] = groups["CLOSE_PRICE"].pct_change(20, fill_method=None)
    result["RET60"] = groups["CLOSE_PRICE"].pct_change(60, fill_method=None)

    result["TURNOVER_CR"] = result["CLOSE_PRICE"] * result["TTL_TRD_QNTY"] / 10_000_000.0
    result["REL_VOL20"] = groups["TTL_TRD_QNTY"].transform(
        lambda s: s / s.shift(1).rolling(20, min_periods=10).median()
    )
    result["REL_TURN20"] = groups["TURNOVER_CR"].transform(
        lambda s: s / s.shift(1).rolling(20, min_periods=10).median()
    )
    result["BREAK20"] = (
        result["CLOSE_PRICE"] >
        groups["HIGH_PRICE"].transform(lambda s: s.shift(1).rolling(20, min_periods=10).max())
    ).astype(float)
    result["VOLATILITY20"] = groups["RET1"].transform(
        lambda s: s.shift(1).rolling(20, min_periods=10).std()
    )
    result["ACCELERATION"] = result["RET1"] - result["RET5"] / 5.0
    result["CLOSE_LOCATION"] = (
        (result["CLOSE_PRICE"] - result["LOW_PRICE"]) /
        (result["HIGH_PRICE"] - result["LOW_PRICE"]).replace(0, np.nan)
    )
    result["VOL_NORM_MOM"] = result["RET5"] / result["VOLATILITY20"].replace(0, np.nan)

    def per_symbol(group: pd.DataFrame) -> pd.DataFrame:
        close = group["CLOSE_PRICE"].astype(float)
        high = group["HIGH_PRICE"].astype(float)
        low = group["LOW_PRICE"].astype(float)
        volume = group["TTL_TRD_QNTY"].astype(float)
        delta = close.diff()
        gain = delta.clip(lower=0)
        loss = -delta.clip(upper=0)
        avg_gain = gain.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
        avg_loss = loss.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
        rs = avg_gain / avg_loss.replace(0, np.nan)
        group["RSI14"] = 100.0 - 100.0 / (1.0 + rs)
        ema12 = close.ewm(span=12, adjust=False, min_periods=12).mean()
        ema26 = close.ewm(span=26, adjust=False, min_periods=26).mean()
        macd = ema12 - ema26
        group["MACD_HIST"] = macd - macd.ewm(span=9, adjust=False, min_periods=9).mean()
        previous = close.shift(1)
        true_range = pd.concat(
            [(high - low), (high - previous).abs(), (low - previous).abs()],
            axis=1,
        ).max(axis=1)
        group["ATR_PCT"] = true_range.rolling(14, min_periods=14).mean() / close
        mean20 = close.rolling(20, min_periods=20).mean()
        std20 = close.rolling(20, min_periods=20).std(ddof=0)
        group["BB_ZSCORE"] = (close - mean20) / std20.replace(0, np.nan)
        low14 = low.rolling(14, min_periods=14).min()
        high14 = high.rolling(14, min_periods=14).max()
        group["STOCH_K"] = (close - low14) / (high14 - low14).replace(0, np.nan) * 100.0
        obv = (np.sign(close.diff()).fillna(0.0) * volume).cumsum()
        denominator = volume.shift(1).rolling(20, min_periods=10).sum()
        group["OBV_TREND20"] = (obv - obv.shift(20)) / denominator.replace(0, np.nan)
        return group

    result = result.groupby("ISIN", group_keys=False).apply(per_symbol)
    # These fields require separate licensed/index/sector sources. Leave them
    # explicitly missing rather than substituting NSE display-only values.
    for column in ("DELIVERY_PREMIUM", "SECTOR_RET5", "NIFTY_RET5", "INDIA_VIX_CHANGE"):
        if column not in result:
            result[column] = np.nan
    next_close = result.groupby("ISIN", sort=False)["CLOSE_PRICE"].shift(-1)
    next_open = result.groupby("ISIN", sort=False)["OPEN_PRICE"].shift(-1)
    result["NEXT_SESSION_OPEN_PRICE"] = next_open
    result["NEXT_SESSION_CLOSE_PRICE"] = next_close
    result["FWD1_ADJ"] = next_close / result["CLOSE_PRICE"] - 1.0
    result["FWD1_OPEN_TO_CLOSE"] = next_close / next_open - 1.0
    result.loc[(next_open <= 0) | (next_close <= 0), "FWD1_OPEN_TO_CLOSE"] = np.nan
    for column in FEATURES:
        if column not in result:
            result[column] = np.nan
    return result


def load_candle_files(input_dir: Path, manifest: dict[str, Any]) -> pd.DataFrame:
    entries = manifest.get("candles_files")
    if isinstance(entries, list) and entries:
        frames = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError("Invalid candles_files manifest entry")
            relative = Path(str(entry.get("path") or ""))
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("Unsafe candle shard path in manifest")
            path = input_dir / relative
            if not path.is_file() or sha256(path) != entry.get("sha256"):
                raise ValueError(f"Candle shard missing or hash mismatch: {relative}")
            frame = pd.read_parquet(path)
            if len(frame) != int(entry.get("rows", -1)):
                raise ValueError(f"Candle shard row-count mismatch: {relative}")
            frames.append(frame)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    name = str(manifest.get("candles_file") or "candles.parquet")
    path = input_dir / name
    if not path.is_file() or sha256(path) != manifest.get("candles_file_sha256"):
        raise ValueError("Legacy candle file missing or hash mismatch")
    return pd.read_parquet(path)


def join_pit_membership(
    candles: pd.DataFrame,
    membership: pd.DataFrame,
    session_calendar: Any = None,
) -> pd.DataFrame:
    """Create a complete per-ISIN exchange-session grid, then attach PIT membership.

    Missing instrument candles remain explicit NaNs. This prevents shift-based
    features and forward labels from silently jumping over a suspended/missing
    session. All AMFI categories are retained for feature history; PIT Small/Mid
    filtering happens only after features have been calculated.
    """
    required = {"isin", "nse_symbol", "category", "valid_from", "valid_to"}
    missing = required - set(membership.columns)
    if missing:
        raise ValueError("AMFI membership missing fields: " + ", ".join(sorted(missing)))
    if not {"ISIN", "DATE", "CLOSE_PRICE", "OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "TTL_TRD_QNTY"}.issubset(candles.columns):
        raise ValueError("Adjusted candles missing required identity, date or OHLCV fields")

    members = membership.copy()
    members["isin"] = members["isin"].astype(str).str.upper()
    members["valid_from"] = pd.to_datetime(members["valid_from"], errors="coerce").dt.normalize()
    members["valid_to"] = pd.to_datetime(members["valid_to"], errors="coerce").dt.normalize()
    if members[["valid_from", "valid_to"]].isna().any().any():
        raise ValueError("AMFI membership has invalid effective-date windows")
    for isin, group in members.sort_values("valid_from").groupby("isin"):
        ordered = group.sort_values("valid_from")
        if len(ordered) > 1:
            previous_ends = ordered["valid_to"].iloc[:-1].to_numpy()
            next_starts = ordered["valid_from"].iloc[1:].to_numpy()
            if any(next_start <= previous_end for next_start, previous_end in zip(next_starts, previous_ends)):
                raise ValueError(f"Overlapping AMFI point-in-time windows for {isin}")

    prices = candles.copy()
    # The collector preserves provider-native lower-case identity fields and
    # this builder adds canonical upper-case fields for adjustment. Reconcile
    # and remove the duplicate aliases before renaming; otherwise pandas can
    # create two columns named "isin" and fail later during sort/merge.
    if "isin" in prices.columns and "ISIN" in prices.columns:
        native_isin = prices["isin"].astype("string").str.strip().str.upper()
        canonical_isin = prices["ISIN"].astype("string").str.strip().str.upper()
        if not native_isin.equals(canonical_isin):
            raise ValueError("Provider and canonical ISIN identity columns disagree")
        prices = prices.drop(columns=["isin"])
    if "date" in prices.columns and "DATE" in prices.columns:
        native_date = pd.to_datetime(prices["date"], errors="coerce").dt.normalize()
        canonical_date = pd.to_datetime(prices["DATE"], errors="coerce").dt.normalize()
        if not native_date.equals(canonical_date):
            raise ValueError("Provider and canonical session-date columns disagree")
        prices = prices.drop(columns=["date"])
    prices["ISIN"] = prices["ISIN"].astype(str).str.upper()
    prices["DATE"] = pd.to_datetime(prices["DATE"], errors="coerce").dt.normalize()
    if prices["DATE"].isna().any():
        raise ValueError("Adjusted candle dataset contains invalid dates")
    if prices.duplicated(["ISIN", "DATE"]).any():
        raise ValueError("Duplicate adjusted ISIN/date candles detected")

    # Use every verified market date, not just dates on which each stock traded.
    calendar_values = prices["DATE"] if session_calendar is None else pd.to_datetime(session_calendar, errors="coerce")
    sessions = sorted(pd.Series(calendar_values).dropna().dt.normalize().unique())
    isins = sorted(prices["ISIN"].unique())
    grid = pd.MultiIndex.from_product(
        [isins, sessions], names=["ISIN", "DATE"]
    ).to_frame(index=False)
    grid = grid.rename(columns={"ISIN": "isin", "DATE": "date"})
    grid = grid.sort_values(["date", "isin"])
    right = members.sort_values(["valid_from", "isin"])
    joined = pd.merge_asof(
        grid,
        right,
        left_on="date",
        right_on="valid_from",
        by="isin",
        direction="backward",
        allow_exact_matches=True,
    )
    membership_valid = joined["valid_to"].notna() & joined["date"].le(joined["valid_to"])
    invalid_membership_columns = ["nse_symbol", "category"]
    if "snapshot_id" in joined.columns:
        invalid_membership_columns.append("snapshot_id")
    joined.loc[~membership_valid, invalid_membership_columns] = np.nan

    prices = prices.rename(columns={"ISIN": "isin", "DATE": "date"})
    price_columns = [
        "isin", "date", "OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE",
        "TTL_TRD_QNTY", "ADJ_PRICE_FACTOR", "ADJ_SHARE_FACTOR",
        "CORPORATE_ACTION_ADJUSTED", "instrument_key", "instrument_key_source",
        "amfi_symbol_latest", "source_timestamp",
    ]
    price_columns = [column for column in price_columns if column in prices.columns]
    joined = joined.merge(
        prices[price_columns],
        on=["isin", "date"],
        how="left",
        validate="one_to_one",
    )
    joined["DATE"] = joined["date"]
    joined["ISIN"] = joined["isin"]
    symbol_fallback = (
        joined["amfi_symbol_latest"]
        if "amfi_symbol_latest" in joined.columns
        else pd.Series("", index=joined.index)
    )
    joined["SYMBOL"] = joined["nse_symbol"].fillna(symbol_fallback).fillna("").astype(str).str.upper()
    joined["MARKET_CAP_CLASS"] = joined["category"].fillna("Unclassified")
    joined["PIT_ELIGIBLE"] = joined["category"].isin(["Small Cap", "Mid Cap"])
    joined["ASSET_CLASS"] = "Equity"
    joined["SERIES"] = "EQ"
    adjusted_flag = (
        joined["CORPORATE_ACTION_ADJUSTED"]
        if "CORPORATE_ACTION_ADJUSTED" in joined.columns
        else pd.Series(True, index=joined.index)
    )
    joined["CORPORATE_ACTION_ADJUSTED"] = adjusted_flag.fillna(True).astype(bool)
    return joined


def build_panel(input_dir: Path, output_dir: Path) -> dict[str, Any]:
    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / "training_readiness.json"
    blockers: list[str] = []
    manifest_path = input_dir / "manifest.json"
    if not manifest_path.is_file():
        blockers.append("missing_upstox_manifest")
        report = {"status": "blocked", "training_ready": False, "blockers": blockers}
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        return report

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("provider") != "Upstox" or manifest.get("rights_mode") != "private_personal_use_only":
        blockers.append("provider_or_private_use_rights_gate_failed")
    if manifest.get("status") not in {"complete", "complete_with_exclusions"}:
        blockers.append("upstox_corpus_manifest_not_complete_or_usable")
    if float(manifest.get("candle_coverage_pct", 0.0)) < 90.0:
        blockers.append("upstox_resolved_candle_coverage_below_90_percent")
    if int(manifest.get("candle_api_error_count", -1)) != 0:
        blockers.append("upstox_candle_api_errors_present")
    if manifest.get("training_started") is not False:
        blockers.append("source_manifest_training_state_not_pristine")
    if int(manifest.get("corporate_action_request_success_isins", -1)) != int(manifest.get("selected_isins", -2)):
        blockers.append("corporate_action_request_coverage_incomplete")
    if int(manifest.get("corporate_action_error_count", -1)) != 0:
        blockers.append("corporate_action_request_errors_present")

    membership_name = str(manifest.get("amfi_membership_file") or "amfi_membership.parquet")
    membership_path = input_dir / membership_name
    if not membership_path.is_file() or sha256(membership_path) != manifest.get("amfi_membership_file_sha256"):
        blockers.append("amfi_membership_file_missing_or_hash_mismatch")
    actions_name = str(manifest.get("corporate_actions_file") or "corporate_actions.json")
    actions_path = input_dir / actions_name
    if not actions_path.is_file() or sha256(actions_path) != manifest.get("corporate_actions_file_sha256"):
        blockers.append("corporate_actions_file_missing_or_hash_mismatch")
    if blockers:
        report = {"status": "blocked", "training_ready": False, "blockers": blockers, "manifest": manifest}
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
        return report

    try:
        candles = load_candle_files(input_dir, manifest)
        membership = pd.read_parquet(membership_path)
        actions_payload = json.loads(actions_path.read_text(encoding="utf-8"))
        events = actions_payload.get("events", [])
        if not isinstance(events, list):
            raise ValueError("Corporate-actions payload missing events list")
        if int(actions_payload.get("request_success_count", -1)) != int(manifest.get("selected_isins", -2)):
            raise ValueError("Corporate-actions payload request coverage does not match manifest")
        if int(actions_payload.get("request_error_count", -1)) != 0:
            raise ValueError("Corporate-actions payload contains request errors")
        required_candle_fields = {
            "isin", "instrument_key", "instrument_key_source", "series", "date",
            "open", "high", "low", "close", "volume",
        }
        missing = required_candle_fields - set(candles.columns)
        if missing:
            raise ValueError("Candle dataset missing required fields: " + ", ".join(sorted(missing)))
        if candles.empty:
            raise ValueError("Upstox candle dataset is empty")
        if len(candles) != int(manifest.get("candle_rows", -1)):
            raise ValueError("Candle shard total row count does not match manifest")
        if candles.duplicated(["isin", "date"]).any():
            raise ValueError("Duplicate ISIN/date candles detected")
        candles["isin"] = candles["isin"].astype(str).str.upper()
        candles["series"] = candles["series"].astype(str).str.upper()
        if not candles["isin"].map(lambda value: bool(ISIN_RE.fullmatch(value))).all():
            raise ValueError("Invalid ISIN present in Upstox candles")
        if not candles["instrument_key"].astype(str).str.startswith("NSE_EQ|").all():
            raise ValueError("Non-NSE instrument key present in Upstox candles")
        unknown_series_rows = int(candles["series"].isin(["NONE", "NAN", "<NA>", ""]).sum())
        non_eq_rows = int((candles["series"] != "EQ").sum())
        for column in ("open", "high", "low", "close", "volume"):
            candles[column] = pd.to_numeric(candles[column], errors="coerce")
        valid_ohlc = (
            candles[["open", "high", "low", "close", "volume"]].notna().all(axis=1)
            & (candles[["open", "high", "low", "close"]] > 0).all(axis=1)
            & (candles["volume"] >= 0)
            & (candles["high"] >= candles[["open", "low", "close"]].max(axis=1))
            & (candles["low"] <= candles[["open", "high", "close"]].min(axis=1))
        )
        if not valid_ohlc.all():
            raise ValueError(f"Invalid OHLCV rows: {int((~valid_ohlc).sum())}")

        eq_candles = candles.loc[candles["series"].eq("EQ")].copy()
        if eq_candles.empty:
            raise ValueError("No NSE series EQ candles available for model training")

        events_by_isin: dict[str, list[dict[str, Any]]] = {}
        for event in events:
            if isinstance(event, dict) and event.get("isin"):
                events_by_isin.setdefault(str(event["isin"]).upper(), []).append(event)

        adjusted_frames = []
        adjustment_audit = []
        unresolved_isins = []
        for isin, group in eq_candles.groupby("isin", sort=False):
            raw = group.copy()
            raw["DATE"] = pd.to_datetime(raw["date"], errors="raise").dt.normalize()
            raw["ISIN"] = str(isin).upper()
            raw["SERIES"] = "EQ"
            raw["OPEN_PRICE"] = raw["open"]
            raw["HIGH_PRICE"] = raw["high"]
            raw["LOW_PRICE"] = raw["low"]
            raw["CLOSE_PRICE"] = raw["close"]
            raw["TTL_TRD_QNTY"] = raw["volume"]
            adjusted, audit = adjust_instrument_prices(raw, events_by_isin.get(str(isin).upper(), []))
            adjustment_audit.extend(audit)
            if adjusted is None:
                unresolved_isins.append(str(isin).upper())
                continue
            adjusted_frames.append(adjusted)

        if not adjusted_frames:
            raise ValueError("No instruments remained after corporate-action adjustment audit")
        adjusted_prices = pd.concat(adjusted_frames, ignore_index=True)
        aligned = join_pit_membership(
            adjusted_prices, membership, session_calendar=candles["date"]
        )
        calendar_grid_rows = int(len(aligned))
        pit_eligible_price_rows = int(
            (aligned["PIT_ELIGIBLE"] & aligned["CLOSE_PRICE"].notna()).sum()
        )
        featured = add_model_features(aligned)
        # Keep the latest eligible feature cross-section even though its
        # next-session outcome is not known yet. Training/evaluation code filters
        # null targets; fit_latest_ensemble uses these rows for the current forecast.
        symbol_ok = (
            featured["SYMBOL"].astype("string").str.strip().notna()
            & featured["SYMBOL"].astype("string").str.strip().ne("")
        )
        panel = featured.loc[
            featured["PIT_ELIGIBLE"]
            & featured["CLOSE_PRICE"].notna()
            & symbol_ok
        ].copy()
        forward_label_rows = int(panel["FWD1_OPEN_TO_CLOSE"].notna().sum())
        forward_label_coverage_pct = round(
            100.0 * forward_label_rows / max(1, pit_eligible_price_rows), 3
        )
        if forward_label_coverage_pct < 90.0:
            raise ValueError(
                f"Next-session open-to-close label coverage is only {forward_label_coverage_pct:.3f}%; "
                "at least 90% is required before model evaluation"
            )
        panel["SERIES"] = "EQ"
        panel["DATA_PROVIDER"] = "Upstox"
        panel["DATA_RIGHTS_VERIFIED"] = True
        panel["CORPORATE_ACTION_ADJUSTED"] = True
        panel["TARGET_HORIZON_SESSIONS"] = 1
        panel = panel.replace([np.inf, -np.inf], np.nan)
        panel = panel.sort_values(["DATE", "ISIN"]).reset_index(drop=True)
        if panel.empty or forward_label_rows == 0:
            raise ValueError("No eligible feature rows or labelled training outcomes")

        panel_path = output_dir / "training_panel.parquet"
        panel.to_parquet(panel_path, index=False, compression="zstd")
        adjustment_path = output_dir / "corporate_action_adjustment_audit.json"
        adjustment_path.write_text(
            json.dumps({
                "status": "available",
                "events": adjustment_audit,
                "unresolvedInstrumentCount": len(unresolved_isins),
                "unresolvedInstruments": unresolved_isins,
            }, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
        feature_coverage = {
            name: round(float(panel[name].notna().mean() * 100), 3)
            for name in FEATURES
        }
        sessions = sorted(pd.to_datetime(panel["DATE"]).dt.strftime("%Y-%m-%d").unique().tolist())
        labeled_sessions = sorted(
            pd.to_datetime(
                panel.loc[panel["FWD1_OPEN_TO_CLOSE"].notna(), "DATE"]
            ).dt.strftime("%Y-%m-%d").unique().tolist()
        )
        latest_session_rows = panel.loc[
            pd.to_datetime(panel["DATE"]).dt.strftime("%Y-%m-%d").eq(sessions[-1])
        ]
        report = {
            "status": "panel_built_pending_model_preflight",
            "training_ready": False,
            "training_started": False,
            "provider": "Upstox",
            "rights_mode": manifest.get("rights_mode"),
            "rowCount": int(len(panel)),
            "calendarGridRows": calendar_grid_rows,
            "pitEligiblePriceRows": pit_eligible_price_rows,
            "forwardLabelRows": forward_label_rows,
            "missingNextSessionRows": max(0, pit_eligible_price_rows - forward_label_rows),
            "forwardLabelCoveragePct": forward_label_coverage_pct,
            "uniqueIsins": int(panel["ISIN"].nunique()),
            "sessionCount": len(sessions),
            "firstSession": sessions[0],
            "lastSession": sessions[-1],
            "lastLabeledSession": labeled_sessions[-1] if labeled_sessions else None,
            "latestFeatureSessionRows": int(len(latest_session_rows)),
            "latestFeatureSessionRowsWithoutOutcome": int(
                latest_session_rows["FWD1_OPEN_TO_CLOSE"].isna().sum()
            ),
            "marketCapClassCounts": panel["MARKET_CAP_CLASS"].value_counts().to_dict(),
            "seriesCounts": panel["SERIES"].value_counts().to_dict(),
            "unknownSeriesRowsExcluded": unknown_series_rows,
            "nonEqSeriesRowsExcluded": non_eq_rows,
            "corporateActionEventCount": len(events),
            "corporateActionAdjustmentAuditRows": len(adjustment_audit),
            "unresolvedActionInstrumentCount": len(unresolved_isins),
            "unresolvedActionInstruments": unresolved_isins,
            "amfiSmallMidUnionIsins": int(manifest.get("eligible_unique_isins_in_full_amfi_union", 0)),
            "nseEvidencedAmfiIsins": int(manifest.get("eligible_nse_evidenced_isins", 0)),
            "excludedWithoutNseEvidence": int(manifest.get("eligible_without_amfi_nse_symbol_or_current_nse_master", 0)),
            "sourceUnresolvedHistoricalIsinCount": int(manifest.get("unresolved_selected_isin_count", 0)),
            "sourceUnresolvedHistoricalIsins": manifest.get("unresolved_selected_isins", []),
            "sourceCandleCoveragePct": float(manifest.get("candle_coverage_pct", 0.0)),
            "featureCoveragePct": feature_coverage,
            "missingSupplementarySources": [
                "DELIVERY_PREMIUM: not supplied by Upstox daily candles",
                "SECTOR_RET5: no licensed sector classification/index history in this corpus",
                "NIFTY_RET5: benchmark index history not yet included",
                "INDIA_VIX_CHANGE: India VIX index history not yet included",
            ],
            "panelPath": str(panel_path),
            "panelSha256": sha256(panel_path),
            "corporateActionAuditPath": str(adjustment_path),
            "blockers": [],
            "limitations": [
                "Only NSE main-board EQ rows with point-in-time AMFI Small/Mid membership are admitted.",
                "Instruments with unresolved or unsupported corporate actions are excluded in full.",
                "Historical inactive/delisted ISIN completeness remains limited by the Upstox instrument-key resolution manifest.",
                "No model probabilities or tradeable predictions are produced by this panel builder.",
            ],
        }
    except Exception as exc:
        report = {
            "status": "blocked",
            "training_ready": False,
            "training_started": False,
            "blockers": [type(exc).__name__ + ": " + str(exc)[:500]],
        }
        stale_panel = output_dir / "training_panel.parquet"
        if stale_panel.exists():
            stale_panel.unlink()
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", default=str(ROOT / "data" / "upstox"))
    parser.add_argument("--output-dir", default=str(ROOT / "build" / "upstox-training"))
    args = parser.parse_args()
    report = build_panel(Path(args.input_dir), Path(args.output_dir))
    print(json.dumps({
        "status": report.get("status"),
        "training_ready": report.get("training_ready"),
        "rowCount": report.get("rowCount", 0),
        "uniqueIsins": report.get("uniqueIsins", 0),
        "sessionCount": report.get("sessionCount", 0),
        "blockers": report.get("blockers", []),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
