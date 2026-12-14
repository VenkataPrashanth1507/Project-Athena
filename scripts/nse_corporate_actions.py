#!/usr/bin/env python3
"""Collect and apply verifiable NSE corporate-action price adjustment factors.

Only mechanically parseable bonus issues, face-value splits/consolidations and
cash dividends are adjusted. Unrecognised events contaminate the subsequent
120-session feature window and remain excluded. This is deliberately fail-closed.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from nse_historical_collector import BASE_HEADERS, make_session  # noqa: E402

API_URL = "https://www.nseindia.com/api/corporates-corporateActions"
DATA_DIR = ROOT / "data" / "corporate_actions"
ACTIONS_PATH = DATA_DIR / "nse_equity_actions.json"
COVERAGE_PATH = DATA_DIR / "coverage.json"
MAX_FEATURE_LOOKBACK = 120
PRICE_COLUMNS = ("PREV_CLOSE", "OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE")
VOLUME_COLUMNS = ("TTL_TRD_QNTY", "DELIV_QTY")


def _parse_date(value: Any) -> date | None:
    if value is None or pd.isna(value):
        return None
    parsed = pd.to_datetime(str(value).strip(), errors="coerce", dayfirst=True)
    return None if pd.isna(parsed) else parsed.date()


def _first(record: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = record.get(key)
        if value not in (None, ""):
            return value
    return None


def _rows(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        rows = payload
    elif isinstance(payload, dict):
        rows = payload.get("data", payload.get("rows", []))
    else:
        raise ValueError("NSE corporate-actions response is not an object/list")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("NSE corporate-actions response has an invalid data collection")
    return rows


def _year_windows(start: date, end: date) -> list[tuple[date, date]]:
    windows = []
    cursor = start
    while cursor <= end:
        stop = min(date(cursor.year, 12, 31), end)
        windows.append((cursor, stop))
        cursor = stop + timedelta(days=1)
    return windows


def fetch_nse_actions(
    start: date,
    end: date,
    session: requests.Session | None = None,
    sleep_seconds: float = 0.65,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch each calendar-year window from NSE; no proxy or challenge bypass."""
    if start > end:
        raise ValueError("start date must be on or before end date")
    own_session = session is None
    http = session or make_session()
    all_rows: list[dict[str, Any]] = []
    windows, failures = [], []
    try:
        for window_start, window_end in _year_windows(start, end):
            params = {
                "index": "equities",
                "from_date": window_start.strftime("%d-%m-%Y"),
                "to_date": window_end.strftime("%d-%m-%Y"),
            }
            last_error = None
            for attempt in range(1, 4):
                try:
                    headers = dict(BASE_HEADERS)
                    headers.update({
                        "Accept": "application/json, text/plain, */*",
                        "Referer": "https://www.nseindia.com/market-data/corporate-actions",
                        "X-Requested-With": "XMLHttpRequest",
                    })
                    response = http.get(API_URL, params=params, headers=headers, timeout=(15, 45))
                    if response.status_code in (401, 403, 429, 500, 502, 503, 504):
                        last_error = f"HTTP {response.status_code}"
                        if attempt < 3:
                            time.sleep(1.0 * attempt)
                            continue
                        break
                    response.raise_for_status()
                    rows = _rows(response.json())
                    # Reject rows outside the requested window rather than silently
                    # claiming coverage for an invalid or stale response.
                    for row in rows:
                        event_date = _parse_date(_first(row, "exDate", "ex_date", "exdate"))
                        if event_date is not None and not (window_start <= event_date <= window_end):
                            raise ValueError("NSE response contains an out-of-window ex-date")
                    all_rows.extend(rows)
                    windows.append({
                        "from_date": window_start.isoformat(),
                        "to_date": window_end.isoformat(),
                        "status": "complete",
                        "rows": len(rows),
                    })
                    last_error = None
                    break
                except (requests.RequestException, ValueError) as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                    if attempt < 3:
                        time.sleep(1.0 * attempt)
            if last_error:
                failures.append({
                    "from_date": window_start.isoformat(),
                    "to_date": window_end.isoformat(),
                    "error": last_error,
                })
                windows.append({
                    "from_date": window_start.isoformat(),
                    "to_date": window_end.isoformat(),
                    "status": "blocked",
                })
            if sleep_seconds and window_end < end:
                time.sleep(sleep_seconds)
    finally:
        if own_session:
            http.close()

    # Deterministically de-duplicate repeated API rows without collapsing two
    # different actions that happen to share a symbol/date.
    unique: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for row in all_rows:
        key = (
            str(_first(row, "symbol", "Symbol") or "").strip().upper(),
            str(_first(row, "series", "Series") or "EQ").strip().upper(),
            str(_first(row, "exDate", "ex_date", "exdate") or "").strip(),
            str(_first(row, "purpose", "subject", "Purpose") or "").strip(),
        )
        unique[key] = row
    normalised = [unique[key] for key in sorted(unique)]
    report = {
        "schema_version": 1,
        "source": API_URL,
        "from_date": start.isoformat(),
        "to_date": end.isoformat(),
        "complete": len(failures) == 0 and len(windows) == len(_year_windows(start, end)),
        "windows": windows,
        "failed_windows": failures,
        "rows_returned": len(normalised),
        "retrieved_utc": datetime.now(timezone.utc).isoformat(),
    }
    return normalised, report


def collect(root: Path, start: date, end: date) -> dict[str, Any]:
    actions, report = fetch_nse_actions(start, end)
    root = Path(root)
    folder = root / "data" / "corporate_actions"
    folder.mkdir(parents=True, exist_ok=True)
    action_file = folder / "nse_equity_actions.json"
    action_file.write_text(
        json.dumps({"schema_version": 1, "source": API_URL, "actions": actions},
                   ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    report["actions_path"] = str(action_file.relative_to(root))
    (folder / "coverage.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "status": "complete" if report["complete"] else "blocked",
        "rows_returned": report["rows_returned"],
        "windows": len(report["windows"]),
        "failed_windows": report["failed_windows"],
    }, ensure_ascii=False, indent=2))
    # A blocked feed is an auditable state, not a reason to abort the dashboard.
    return report


def _classify_action(row: dict[str, Any]) -> dict[str, Any]:
    symbol = str(_first(row, "symbol", "Symbol") or "").strip().upper()
    series = str(_first(row, "series", "Series") or "EQ").strip().upper() or "EQ"
    ex_date = _parse_date(_first(row, "exDate", "ex_date", "exdate"))
    purpose = str(_first(row, "purpose", "subject", "Purpose") or "").strip()
    remarks = str(_first(row, "remarks", "Remarks") or "").strip()
    face_value_raw = _first(row, "faceVal", "faceValue", "face_value")
    try:
        face_value = float(str(face_value_raw).replace(",", "")) if face_value_raw is not None else None
    except (TypeError, ValueError):
        face_value = None
    text = f"{purpose} {remarks}".strip()
    lower = text.lower()
    base = {
        "symbol": symbol, "series": series, "ex_date": ex_date,
        "purpose": purpose, "face_value": face_value,
    }
    if not symbol or ex_date is None or series not in ("", "EQ"):
        return {**base, "kind": "unsupported", "reason": "missing_or_non_eq_identity"}
    if "bonus" in lower:
        match = re.search(r"bonus\s*(\d+)\s*:\s*(\d+)", lower)
        if match:
            bonus, held = float(match.group(1)), float(match.group(2))
            factor = held / (held + bonus) if held + bonus > 0 else np.nan
            if 0 < factor < 1:
                return {**base, "kind": "stock_benefit", "price_factor": factor, "volume_factor": 1 / factor}
        return {**base, "kind": "unsupported", "reason": "unparsed_bonus_ratio"}
    if "split" in lower or "sub-division" in lower or "sub division" in lower or "consolidat" in lower:
        match = re.search(
            r"from\s*(?:rs\.?|inr|₹)\s*([0-9]+(?:\.[0-9]+)?)"
            r".*?to\s*(?:rs\.?|inr|₹)\s*([0-9]+(?:\.[0-9]+)?)",
            lower,
        )
        if match:
            old_face, new_face = float(match.group(1)), float(match.group(2))
            factor = new_face / old_face if old_face > 0 else np.nan
            if 0 < factor < 100:
                return {**base, "kind": "stock_benefit", "price_factor": factor, "volume_factor": 1 / factor}
        return {**base, "kind": "unsupported", "reason": "unparsed_split_or_consolidation_ratio"}
    if "dividend" in lower:
        amount_match = re.search(
            r"(?:rs\.?|inr|₹)\s*([0-9]+(?:\.[0-9]+)?)\s*(?:/\-|per\s+share|/\s*share)",
            lower,
        )
        if amount_match:
            amount = float(amount_match.group(1))
            if amount > 0:
                return {**base, "kind": "cash_dividend", "cash_per_share": amount}
        percent_match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*%", lower)
        if percent_match and face_value and face_value > 0:
            amount = face_value * float(percent_match.group(1)) / 100.0
            if amount > 0:
                return {**base, "kind": "cash_dividend", "cash_per_share": amount}
        return {**base, "kind": "unsupported", "reason": "unparsed_dividend_amount"}
    return {**base, "kind": "unsupported", "reason": "complex_or_unrecognised_action"}


def apply_corporate_actions(
    frame: pd.DataFrame,
    actions: list[dict[str, Any]],
    coverage_complete: bool,
    max_lookback: int = MAX_FEATURE_LOOKBACK,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Return split/bonus/dividend-adjusted price history and row-level audit flags."""
    required = {"DATE", "SYMBOL", "SERIES", *PRICE_COLUMNS}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError("Corporate-action adjustment input missing: " + ", ".join(sorted(missing)))
    if max_lookback < 1:
        raise ValueError("max_lookback must be positive")
    out = frame.copy()
    out["DATE"] = pd.to_datetime(out["DATE"], errors="coerce").dt.normalize()
    if out["DATE"].isna().any():
        raise ValueError("Corporate-action adjustment input contains invalid dates")
    for col in PRICE_COLUMNS + VOLUME_COLUMNS:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce")
    out["CORPORATE_ACTION_ADJUSTED"] = False

    parsed = [_classify_action(row) for row in actions]
    symbols = set(out["SYMBOL"].astype(str).str.strip().str.upper())
    applicable = [
        event for event in parsed
        if event["symbol"] in symbols and event["ex_date"] is not None
        and event["series"] == "EQ"
        and out["DATE"].min().date() <= event["ex_date"] <= out["DATE"].max().date()
    ]
    unsupported = []
    applied = 0
    for event in sorted(applicable, key=lambda x: (x["symbol"], x["ex_date"], x["purpose"])):
        mask_symbol = (
            out["SYMBOL"].astype(str).str.strip().str.upper().eq(event["symbol"])
            & out["SERIES"].astype(str).str.strip().str.upper().eq("EQ")
        )
        ex_date_mask = mask_symbol & out["DATE"].eq(pd.Timestamp(event["ex_date"]))
        pre_mask = mask_symbol & out["DATE"].lt(pd.Timestamp(event["ex_date"]))
        if event["kind"] == "stock_benefit":
            factor = float(event["price_factor"])
            for col in PRICE_COLUMNS:
                if col in out.columns:
                    out.loc[pre_mask, col] = out.loc[pre_mask, col] * factor
            for col in VOLUME_COLUMNS:
                if col in out.columns:
                    out.loc[pre_mask, col] = out.loc[pre_mask, col] * float(event["volume_factor"])
            # Ex-date prior close is quoted in the pre-action share units;
            # put it on the same post-action basis as the ex-date OHLC values.
            out.loc[ex_date_mask, "PREV_CLOSE"] = (
                out.loc[ex_date_mask, "PREV_CLOSE"] * factor
            )
            applied += 1
        elif event["kind"] == "cash_dividend":
            prior = out.loc[pre_mask].sort_values("DATE")
            previous_close = float(prior.iloc[-1]["CLOSE_PRICE"]) if not prior.empty else np.nan
            cash_amount = float(event["cash_per_share"])
            factor = (previous_close - cash_amount) / previous_close if previous_close > 0 else np.nan
            if np.isfinite(factor) and 0 < factor < 1:
                for col in PRICE_COLUMNS:
                    if col in out.columns:
                        out.loc[pre_mask, col] = out.loc[pre_mask, col] * factor
                out.loc[ex_date_mask, "PREV_CLOSE"] = (
                    out.loc[ex_date_mask, "PREV_CLOSE"] * factor
                )
                applied += 1
            else:
                unsupported.append(event)
        else:
            unsupported.append(event)

    sessions = pd.DatetimeIndex(sorted(out["DATE"].unique()))
    adjusted_by_date = pd.Series(bool(coverage_complete), index=sessions)
    for event in unsupported:
        ex = pd.Timestamp(event["ex_date"])
        pos = int(sessions.searchsorted(ex))
        affected = sessions[pos:min(pos + max_lookback, len(sessions))]
        adjusted_by_date.loc[affected] = False
    out["CORPORATE_ACTION_ADJUSTED"] = out["DATE"].map(adjusted_by_date).fillna(False).astype(bool)
    meta = {
        "coverage_complete": bool(coverage_complete),
        "actions_in_scope": len(applicable),
        "actions_applied": applied,
        "unsupported_actions": [
            {
                "symbol": item["symbol"], "series": item["series"],
                "ex_date": item["ex_date"].isoformat(), "purpose": item["purpose"],
                "reason": item.get("reason", "dividend_factor_unavailable"),
            }
            for item in unsupported
        ],
        "rows_adjusted": int(out["CORPORATE_ACTION_ADJUSTED"].sum()),
        "rows_total": int(len(out)),
        "max_feature_lookback_sessions": int(max_lookback),
    }
    return out, meta


def load_action_data(root: Path) -> tuple[list[dict[str, Any]], bool, dict[str, Any]]:
    root = Path(root)
    action_path = root / "data" / "corporate_actions" / "nse_equity_actions.json"
    coverage_path = root / "data" / "corporate_actions" / "coverage.json"
    if not action_path.is_file() or not coverage_path.is_file():
        return [], False, {"coverage_complete": False, "reason": "NSE corporate-actions archive/coverage report is missing"}
    try:
        action_payload = json.loads(action_path.read_text(encoding="utf-8"))
        coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
        actions = action_payload.get("actions", [])
        if not isinstance(actions, list) or any(not isinstance(row, dict) for row in actions):
            raise ValueError("invalid actions collection")
        if action_payload.get("source") != API_URL or coverage.get("source") != API_URL:
            raise ValueError("corporate-actions source identity mismatch")
        return actions, bool(coverage.get("complete")), coverage
    except Exception as exc:
        return [], False, {"coverage_complete": False, "reason": f"corporate-actions archive invalid: {type(exc).__name__}: {exc}"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["collect"])
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    args = parser.parse_args()
    try:
        start, end = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
    except ValueError as exc:
        raise SystemExit("Dates must be YYYY-MM-DD") from exc
    collect(ROOT, start, end)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
