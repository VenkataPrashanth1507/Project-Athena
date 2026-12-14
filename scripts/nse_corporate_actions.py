#!/usr/bin/env python3
"""Import an authorised NSE corporate-action export and adjust historical OHLCV.

This module intentionally performs no network requests. NSE website terms restrict
automated data extraction. A licensed/authorised export with explicit coverage and
rights evidence must be supplied before corporate-action rows can be admitted.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "corporate_actions"
ACTIONS_PATH = DATA_DIR / "nse_equity_actions.json"
COVERAGE_PATH = DATA_DIR / "coverage.json"
SOURCE_ID = "NSE_AUTHORISED_EXPORT"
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


def import_authorised_export(
    root: Path,
    input_path: Path,
    start: date,
    end: date,
    rights_evidence: str,
) -> dict[str, Any]:
    """Import a user-supplied authorised JSON export; never fetch NSE website data."""
    if start > end:
        raise ValueError("start date must be on or before end date")
    evidence = str(rights_evidence or "").strip()
    if not evidence:
        raise ValueError("A written permission/licence evidence reference is required")
    payload = json.loads(Path(input_path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("source") != SOURCE_ID:
        raise ValueError(f"Input must identify source as {SOURCE_ID}")
    declared_start = _parse_date(payload.get("from_date"))
    declared_end = _parse_date(payload.get("to_date"))
    if declared_start != start or declared_end != end:
        raise ValueError(
            f"Export coverage must exactly match requested panel window {start} to {end}"
        )
    if payload.get("coverage_complete") is not True:
        raise ValueError("The supplied export does not attest complete coverage for the requested window")
    actions = payload.get("actions")
    if not isinstance(actions, list) or any(not isinstance(row, dict) for row in actions):
        raise ValueError("Input actions must be a list of objects")
    for index, row in enumerate(actions):
        symbol = str(_first(row, "symbol", "Symbol") or "").strip()
        ex_date = _parse_date(_first(row, "exDate", "ex_date", "exdate"))
        if not symbol or ex_date is None:
            raise ValueError(f"Action row {index} is missing a parseable symbol or ex-date")
        if not (start <= ex_date <= end):
            raise ValueError(f"Action row {index} has an ex-date outside the requested window")
    root = Path(root)
    folder = root / "data" / "corporate_actions"
    folder.mkdir(parents=True, exist_ok=True)
    actions_path = folder / "nse_equity_actions.json"
    coverage_path = folder / "coverage.json"
    stored = {
        "schema_version": 1,
        "source": SOURCE_ID,
        "from_date": start.isoformat(),
        "to_date": end.isoformat(),
        "actions": actions,
    }
    report = {
        "schema_version": 1,
        "source": SOURCE_ID,
        "from_date": start.isoformat(),
        "to_date": end.isoformat(),
        "complete": True,
        "rows_returned": len(actions),
        "rights_evidence": evidence,
        "input_file_name": Path(input_path).name,
        "actions_path": str(actions_path.relative_to(root)),
    }
    actions_path.write_text(
        json.dumps(stored, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    coverage_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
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
    if not symbol or ex_date is None or series != "EQ":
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
    if frame.empty:
        raise ValueError("Corporate-action adjustment input contains no rows")
    out = frame.copy()
    out["DATE"] = pd.to_datetime(out["DATE"], errors="coerce").dt.normalize()
    if out["DATE"].isna().any():
        raise ValueError("Corporate-action adjustment input contains invalid dates")
    for col in PRICE_COLUMNS + VOLUME_COLUMNS:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce")
    out["CORPORATE_ACTION_ADJUSTED"] = False

    parsed = [_classify_action(row) for row in actions]
    eq_symbols = set(
        out.loc[
            out["SERIES"].astype(str).str.strip().str.upper().eq("EQ"), "SYMBOL"
        ].astype(str).str.strip().str.upper()
    )
    applicable = [
        event for event in parsed
        if event["symbol"] in eq_symbols and event["ex_date"] is not None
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
            # Ex-date previous close is pre-action share units; match it to ex-date OHLC.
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


def load_action_data(
    root: Path,
    expected_start: str | None = None,
    expected_end: str | None = None,
) -> tuple[list[dict[str, Any]], bool, dict[str, Any]]:
    root = Path(root)
    action_path = root / "data" / "corporate_actions" / "nse_equity_actions.json"
    coverage_path = root / "data" / "corporate_actions" / "coverage.json"
    if not action_path.is_file() or not coverage_path.is_file():
        return [], False, {
            "source": SOURCE_ID, "coverage_complete": False,
            "reason": "An authorised NSE corporate-action export and coverage report are required.",
        }
    try:
        action_payload = json.loads(action_path.read_text(encoding="utf-8"))
        coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
        actions = action_payload.get("actions", [])
        if not isinstance(actions, list) or any(not isinstance(row, dict) for row in actions):
            raise ValueError("invalid actions collection")
        if action_payload.get("source") != SOURCE_ID or coverage.get("source") != SOURCE_ID:
            raise ValueError("corporate-actions source identity mismatch")
        if action_payload.get("from_date") != coverage.get("from_date") or action_payload.get("to_date") != coverage.get("to_date"):
            raise ValueError("corporate-actions payload/coverage window mismatch")
        if expected_start and coverage.get("from_date") != expected_start:
            raise ValueError("corporate-actions start date does not cover the complete price history")
        if expected_end and coverage.get("to_date") != expected_end:
            raise ValueError("corporate-actions end date does not cover the complete price history")
        rights_evidence = str(coverage.get("rights_evidence") or "").strip()
        complete = bool(coverage.get("complete") is True and rights_evidence)
        if not complete:
            coverage = {
                **coverage,
                "coverage_complete": False,
                "reason": "Export coverage or written data-use rights evidence is incomplete.",
            }
        else:
            coverage["coverage_complete"] = True
        return actions, complete, coverage
    except Exception as exc:
        return [], False, {
            "source": SOURCE_ID, "coverage_complete": False,
            "reason": f"Authorised corporate-action export invalid: {type(exc).__name__}: {exc}",
        }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Import a user-supplied authorised NSE corporate-action export; no network access is performed."
    )
    parser.add_argument("command", choices=["import"])
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    parser.add_argument("--rights-evidence", required=True)
    args = parser.parse_args()
    try:
        start, end = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
    except ValueError as exc:
        raise SystemExit("Dates must be YYYY-MM-DD") from exc
    report = import_authorised_export(
        ROOT, args.input, start, end, args.rights_evidence
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
