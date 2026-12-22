#!/usr/bin/env python3
"""Build an audited, private Upstox panel from the private Neon export bridge.

No raw market data is committed to Git. Output is written under build/ (gitignored).
Only private personal research / ML use is allowed by the source-policy gate.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode

import numpy as np
import pandas as pd
import requests

from corporate_action_engine import (
    apply_adjustments,
    build_adjustment_decisions,
    decisions_as_records,
)

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build" / "athena-audit"
START = os.getenv("ATHENA_FROM_DATE", "2024-11-12")
END = os.getenv("ATHENA_TO_DATE", "")
BASE = os.getenv("ATHENA_APP_URL", "https://project-athena-dashboard.onrender.com").rstrip("/")
TOKEN = os.getenv("UPSTOX_ANALYTICS_TOKEN", "").strip()
PAGE_SIZE = 3000
EXPORT_RETRIES = 6
RIGHTS_EVIDENCE = "https://upstox.com/developer/api-documentation/api-usage-policy/"
RIGHTS_SCOPE = "Private individual research only; includes analysis, backtesting and ML research; no public display, redistribution, or serving data to third parties."
UPSTOX_EVIDENCE_FAMILIES = frozenset({"upstox_fundamentals_api", "upstox_historical_candle_v3"})
SESSION_CALENDAR_PATH = ROOT / "data" / "calendar" / "nse_cash_equity_calendar.json"

def private_corpus_status():
    response = requests.get(
        BASE + "/api/internal/upstox/sync-state",
        headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/json"},
        timeout=(20, 60),
    )
    if response.status_code != 200:
        raise RuntimeError(f"Private Upstox corpus status failed: HTTP {response.status_code}")
    payload = response.json()
    corpus = payload.get("corpus") or {}
    corpus["dataRightsConfirmed"] = payload.get("dataRightsConfirmed") is True
    latest = corpus.get("toDate")
    if not latest:
        raise RuntimeError("Private Upstox corpus has no verified latest session date.")
    latest = str(latest)[:10]
    date.fromisoformat(latest)
    corpus["toDate"] = latest
    return corpus

EXPORT_HTTP = requests.Session()

def wait_for_keyset_export(to_date: str):
    """Wait until the deployed authenticated export route supports stable keyset paging."""
    headers = {"Authorization": "Bearer " + TOKEN, "Accept": "application/json"}
    base_query = {
        "kind": "candles", "offset": 0, "limit": 1,
        "fromDate": START, "toDate": to_date, "includeTotal": "false",
    }
    for attempt in range(16):
        try:
            first_response = EXPORT_HTTP.get(
                BASE + "/api/internal/upstox/export?" + urlencode(base_query),
                headers=headers, timeout=(20, 60),
            )
            if first_response.status_code == 200:
                first = first_response.json()
                cursor = first.get("nextCursor")
                rows = first.get("rows") or []
                if first.get("status") == "exported" and cursor and rows:
                    second_query = {
                        **base_query,
                        "cursorDate": cursor.get("sessionDate"),
                        "cursorIsin": cursor.get("isin"),
                    }
                    second_response = EXPORT_HTTP.get(
                        BASE + "/api/internal/upstox/export?" + urlencode(second_query),
                        headers=headers, timeout=(20, 60),
                    )
                    if second_response.status_code == 200:
                        second = second_response.json()
                        second_rows = second.get("rows") or []
                        if second.get("status") == "exported" and second_rows:
                            first_key = (str(rows[0]["session_date"]), str(rows[0]["isin"]))
                            second_key = (
                                str(second_rows[0]["session_date"]),
                                str(second_rows[0]["isin"]),
                            )
                            if second_key > first_key:
                                return
        except (requests.RequestException, ValueError, KeyError, TypeError):
            pass
        time.sleep(15 if attempt < 8 else 30)
    raise RuntimeError(
        "The private Upstox export service did not become keyset-pagination ready; "
        "the full historical panel was not built."
    )

def api_get(kind: str, offset: int, *, cursor=None, include_total=True, **params):
    query = {
        "kind": kind,
        "offset": offset,
        "limit": PAGE_SIZE,
        "includeTotal": "true" if include_total else "false",
        **params,
    }
    if cursor:
        query["cursorDate"] = cursor["sessionDate"]
        query["cursorIsin"] = cursor["isin"]
    url = BASE + "/api/internal/upstox/export?" + urlencode(query)
    headers = {"Authorization": "Bearer " + TOKEN, "Accept": "application/json"}
    last_error = "no response"
    for attempt in range(EXPORT_RETRIES):
        try:
            response = EXPORT_HTTP.get(url, headers=headers, timeout=(20, 180))
            if response.status_code in {408, 425, 429, 500, 502, 503, 504}:
                last_error = f"HTTP {response.status_code}"
                retry_after = response.headers.get("Retry-After")
                try:
                    delay = min(float(retry_after), 30) if retry_after else min(2 ** attempt, 20)
                except ValueError:
                    delay = min(2 ** attempt, 20)
                time.sleep(delay)
                continue
            if response.status_code != 200:
                try:
                    error_payload = response.json()
                except ValueError:
                    error_payload = {}
                safe_error = str(error_payload.get("error") or error_payload.get("status") or "no diagnostic returned")[:240]
                date_window = (
                    f", from={params.get('fromDate')}, to={params.get('toDate')}"
                    if kind == "candles" else ""
                )
                raise RuntimeError(
                    f"Private Upstox export failed: kind={kind}, HTTP {response.status_code}"
                    f"{date_window}, reason={safe_error}"
                )
            payload = response.json()
            if payload.get("status") != "exported" or not isinstance(payload.get("rows"), list):
                raise RuntimeError(f"Private Upstox export returned invalid {kind} page.")
            return payload
        except requests.RequestException as exc:
            last_error = type(exc).__name__
            time.sleep(min(2 ** attempt, 20))
    cursor_note = f", cursor={cursor}" if cursor else f", offset={offset}"
    raise RuntimeError(
        f"Private Upstox export exhausted {EXPORT_RETRIES} retries: kind={kind}{cursor_note}, last={last_error}"
    )

def fetch_all(kind: str, **params):
    offset, rows, expected = 0, [], None
    cursor = None
    while True:
        page = api_get(
            kind,
            offset,
            cursor=cursor if kind == "candles" else None,
            include_total=(expected is None),
            **params,
        )
        if expected is None:
            if page.get("total") is None:
                raise RuntimeError(f"{kind} first export page omitted the corpus total.")
            expected = int(page["total"])
        elif page.get("total") is not None and int(page["total"]) != expected:
            raise RuntimeError(f"{kind} corpus changed while paging; restart export.")
        batch = page["rows"]
        rows.extend(batch)
        print(json.dumps({"export":kind,"received":len(rows),"total":expected}))
        if not batch:
            break
        if kind == "candles":
            next_cursor = page.get("nextCursor")
            if not next_cursor or next_cursor == cursor:
                if len(rows) < expected:
                    raise RuntimeError(f"Incomplete candles export: {len(rows)} of {expected}; cursor missing.")
                break
            cursor = next_cursor
        else:
            offset += len(batch)
            if offset >= expected:
                break
    if len(rows) != expected:
        raise RuntimeError(f"Incomplete {kind} export: {len(rows)} of {expected}.")
    return rows

def load_cash_equity_sessions(calendar_path: Path, from_date: str, to_date: str) -> list[str]:
    """Build scheduled sessions from calendar metadata, never from price data."""
    payload = json.loads(Path(calendar_path).read_text(encoding="utf-8"))
    start = date.fromisoformat(from_date)
    end = date.fromisoformat(to_date)
    coverage_start = date.fromisoformat(str(payload.get("coverageStart") or ""))
    coverage_end = date.fromisoformat(str(payload.get("coverageEnd") or ""))
    if start < coverage_start or end > coverage_end or end < start:
        raise ValueError("Cash-equity session calendar does not cover the requested Upstox window.")
    holidays = {str(item.get("date")) for item in payload.get("holidays", []) if isinstance(item, dict) and item.get("date")}
    special_sessions = {str(item.get("date")) for item in payload.get("specialSessions", []) if isinstance(item, dict) and item.get("date")}
    sessions = []
    current = start
    while current <= end:
        iso = current.isoformat()
        if iso in special_sessions or (current.weekday() < 5 and iso not in holidays):
            sessions.append(iso)
        current += timedelta(days=1)
    return sessions


def filter_to_scheduled_sessions(frame: pd.DataFrame, expected_sessions: list[str]):
    """Exclude rows outside the schedule and return an explicit audit."""
    out = frame.copy()
    if "DATE" not in out.columns:
        raise ValueError("Session filtering requires a DATE column.")
    dates = pd.to_datetime(out["DATE"], errors="coerce").dt.strftime("%Y-%m-%d")
    allowed = set(expected_sessions)
    keep = dates.isin(allowed)
    excluded_dates = sorted(set(dates.loc[~keep].dropna().astype(str)))
    return out.loc[keep].copy(), {
        "excluded_rows": int((~keep).sum()),
        "excluded_dates": excluded_dates,
        "calendar_role": "session_schedule_only",
    }


def reconcile_isin_session_sequence(frame: pd.DataFrame, expected_sessions: list[str]) -> dict:
    """Require every scheduled session within each ISIN observed date range."""
    if not {"ISIN", "DATE"}.issubset(frame.columns):
        raise ValueError("Per-ISIN reconciliation requires ISIN and DATE columns.")
    out = frame.copy()
    out["DATE"] = pd.to_datetime(out["DATE"], errors="coerce").dt.normalize()
    invalid_dates = int(out["DATE"].isna().sum())
    if invalid_dates:
        return {"status": "incomplete", "complete": False, "invalid_date_rows": invalid_dates}
    duplicate_count = int(out.duplicated(["ISIN", "DATE"], keep=False).sum())
    missing_by_isin = {}
    unexpected_by_isin = {}
    expected_set = set(expected_sessions)
    for isin, group in out.groupby("ISIN", sort=False):
        observed = sorted(set(group["DATE"].dt.strftime("%Y-%m-%d")))
        if not observed:
            continue
        observed_set = set(observed)
        expected = [session for session in expected_sessions if observed[0] <= session <= observed[-1]]
        missing = [session for session in expected if session not in observed_set]
        unexpected = [session for session in observed if session not in expected_set]
        if missing:
            missing_by_isin[str(isin)] = missing[:100]
        if unexpected:
            unexpected_by_isin[str(isin)] = unexpected[:100]
    complete = duplicate_count == 0 and not missing_by_isin and not unexpected_by_isin
    return {
        "status": "complete" if complete else "incomplete",
        "complete": bool(complete),
        "instrument_count": int(out["ISIN"].nunique()),
        "observed_rows": int(len(out)),
        "duplicate_isin_session_rows": duplicate_count,
        "missing_session_isins": len(missing_by_isin),
        "missing_sessions_by_isin": missing_by_isin,
        "unexpected_sessions_by_isin": unexpected_by_isin,
    }

def membership_for_day(records, session):
    matches = []
    for item in records or []:
        try:
            lo = date.fromisoformat(str(item.get("valid_from", "")))
            hi = date.fromisoformat(str(item.get("valid_to", "")))
        except ValueError:
            continue
        if lo <= session <= hi:
            matches.append(item)
    if len(matches) != 1:
        return None
    item = matches[0]
    if item.get("category") not in ("Small Cap", "Mid Cap"):
        return None
    if not item.get("nse_symbol"):
        return None
    return item

def apply_point_in_time_membership(frame, instruments):
    """Apply AMFI membership by ISIN and effective date, Small/Mid only."""
    out = frame.copy()
    out["PIT_ELIGIBLE"] = False
    out["PIT_MAPPING_STATUS"] = "no_valid_snapshot"
    out["MARKET_CAP_CLASS"] = "Unverified"
    for isin, indices in out.groupby("ISIN", sort=False).groups.items():
        records = instruments.get(str(isin), {}).get("pit_membership") or []
        idx = pd.Index(indices)
        day_dates = out.loc[idx, "DATE"].dt.date
        assigned = pd.Series(False, index=idx)
        for item in records:
            try:
                start = date.fromisoformat(str(item["valid_from"]))
                end = date.fromisoformat(str(item["valid_to"]))
            except (KeyError, TypeError, ValueError):
                continue
            if end < start:
                raise RuntimeError(f"Invalid AMFI validity interval for {isin}.")
            mask = day_dates.ge(start) & day_dates.le(end)
            if (assigned & mask).any():
                raise RuntimeError(f"Overlapping AMFI validity intervals for {isin}.")
            matched = day_dates.index[mask]
            category = str(item.get("category") or "")
            historical_symbol = str(item.get("nse_symbol") or "").strip().upper()
            if len(matched) and category in ("Small Cap", "Mid Cap") and historical_symbol:
                out.loc[matched, "SYMBOL"] = historical_symbol
                out.loc[matched, "PIT_ELIGIBLE"] = True
                out.loc[matched, "PIT_MAPPING_STATUS"] = "verified_small_mid_eq"
                out.loc[matched, "MARKET_CAP_CLASS"] = category
            assigned |= mask
    return out


def event_date(event):
    raw = event.get("raw_event") or {}
    # The private Neon export already normalizes Upstox expiry_date into
    # effective_date. Prefer that canonical date; retain raw-event fallbacks
    # for older stored rows and any event-detail-specific ex-date.
    candidates = [event.get("effective_date"), event.get("expiry_date"), raw.get("expiry_date")]
    details = event.get("event_details") or raw.get("event_details") or []
    for item in details:
        name = str(item.get("name", "")).lower()
        if "ex " in name and "date" in name:
            candidates.insert(0, item.get("value"))
    for value in candidates:
        # Neon exports canonical effective_date as ISO YYYY-MM-DD. Parse that
        # format explicitly before trying Upstox's human-readable DD Mon YYYY.
        dt = pd.to_datetime(value, format="%Y-%m-%d", errors="coerce")
        if pd.isna(dt):
            dt = pd.to_datetime(value, errors="coerce", dayfirst=True)
        if not pd.isna(dt):
            return dt.normalize()
    return pd.NaT

def probe_reference_action_history():
    """Check whether Upstox returns a known 2024 NSE corporate action.

    The NSE security page lists Reliance Industries' 1:1 bonus ex-date as
    2024-10-28. A matching event still would not prove complete coverage.
    """
    isin = "INE002A01018"
    url = f"https://api.upstox.com/v2/fundamentals/{isin}/corporate-actions"
    response = requests.get(
        url,
        headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/json"},
        timeout=(20, 60),
    )
    if response.status_code != 200:
        return {
            "status": "unavailable",
            "http_status": response.status_code,
            "known_2024_bonus_present": False,
            "full_historical_coverage_verified": False,
        }
    payload = response.json()
    events = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(events, list):
        return {
            "status": "invalid_response",
            "http_status": response.status_code,
            "known_2024_bonus_present": False,
            "full_historical_coverage_verified": False,
        }
    dates = []
    known_bonus = False
    for event in events:
        if not isinstance(event, dict):
            continue
        name = str(event.get("name") or event.get("event_name") or "").lower()
        ratio = str(event.get("ratio") or "").strip()
        ex_date = event_date(event)
        if not pd.isna(ex_date):
            dates.append(ex_date)
        if "bonus" in name and ratio == "1:1" and not pd.isna(ex_date) and ex_date.date().isoformat() == "2024-10-28":
            known_bonus = True
    return {
        "status": "available",
        "http_status": response.status_code,
        "reference_isin": isin,
        "events_returned": len(events),
        "earliest_event_date": min(dates).date().isoformat() if dates else None,
        "latest_event_date": max(dates).date().isoformat() if dates else None,
        "known_2024_bonus_present": known_bonus,
        "full_historical_coverage_verified": False,
        "raw_event_payload_exposed": False,
    }


def audit_actions(frame, actions):
    """Audit returned corporate actions without guessing adjustment semantics.

    Upstox documents the event ratio field but does not specify the ratio
    direction/normalization needed to transform historical OHLCV safely.
    Its API documentation also does not attest complete historical coverage.
    Therefore this builder preserves raw candles and blocks adjusted-price
    training until both questions are independently verified.
    """
    out = frame.copy()
    available_isins = set(out["ISIN"].astype(str))
    by_type = {}
    affected = set()
    undated = 0
    within_window = 0
    for action in actions:
        isin = str(action.get("isin") or "")
        if isin not in available_isins:
            continue
        name = str(action.get("event_name") or "unknown").strip().lower()
        kind = (
            "dividend" if "dividend" in name else
            "bonus" if "bonus" in name else
            "split" if "split" in name else
            "rights" if "right" in name else
            "other"
        )
        by_type[kind] = by_type.get(kind, 0) + 1
        ex_date = event_date(action)
        if pd.isna(ex_date):
            undated += 1
            continue
        if out["DATE"].min() <= ex_date <= out["DATE"].max():
            within_window += 1
            affected.add(isin)
    audit = {
        "events_returned_for_corpus_isins": int(sum(by_type.values())),
        "events_within_candle_window": int(within_window),
        "affected_isins_in_candle_window": int(len(affected)),
        "events_without_effective_date": int(undated),
        "event_counts_by_type": by_type,
        "ohlcv_adjustments_applied": 0,
        "ratio_semantics_verified": False,
        "historical_coverage_verified": False,
        "unsupported_rights_or_other_events": int(by_type.get("rights", 0) + by_type.get("other", 0)),
    }
    return out, set(), audit


def load_verified_action_ledger(path: Path, frame: pd.DataFrame):
    """Load a separately curated action ledger; never promote provider events by inference.

    Coverage is certified only when the ledger covers the complete panel date
    window and every ISIN present in the panel. Every event must have two
    independent source IDs and normalized terms. Missing ledger = no adjustment.
    """
    empty = {
        "status": "missing",
        "coverage_verified": False,
        "reason": "No independently verified corporate-action ledger was supplied.",
        "events": [],
        "coverage": {},
    }
    if not path.is_file():
        return [], empty
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [], {**empty, "status": "invalid", "reason": f"Ledger could not be read: {type(exc).__name__}"}
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        return [], {**empty, "status": "invalid", "reason": "Ledger schema_version must equal 1."}
    coverage = payload.get("coverage")
    events = payload.get("events")
    if not isinstance(coverage, dict) or not isinstance(events, list):
        return [], {**empty, "status": "invalid", "reason": "Ledger coverage and events fields are required."}
    try:
        covered_from = date.fromisoformat(str(coverage.get("from_date", "")))
        covered_to = date.fromisoformat(str(coverage.get("to_date", "")))
        panel_from = pd.Timestamp(frame["DATE"].min()).date()
        panel_to = pd.Timestamp(frame["DATE"].max()).date()
    except (TypeError, ValueError):
        return [], {**empty, "status": "invalid", "reason": "Ledger or panel coverage dates are invalid."}
    coverage_sources = {str(x).strip() for x in coverage.get("source_ids", []) if str(x).strip()}
    coverage_families = {source.split(":", 1)[0].lower() for source in coverage_sources if ":" in source}
    covered_isins = {str(x).strip().upper() for x in coverage.get("covered_isins", [])}
    required_isins = set(frame["ISIN"].astype(str).str.upper())
    coverage_ok = (
        coverage.get("status") == "upstox_reconciled"
        and coverage_families == UPSTOX_EVIDENCE_FAMILIES
        and covered_from <= panel_from and covered_to >= panel_to
        and required_isins.issubset(covered_isins)
    )
    reasons = []
    if coverage.get("status") != "upstox_reconciled":
        reasons.append("Coverage status must be upstox_reconciled.")
    if coverage_families != UPSTOX_EVIDENCE_FAMILIES:
        reasons.append("Coverage requires Upstox Fundamentals API and Upstox Historical Candle V3 evidence only.")
    if covered_from > panel_from or covered_to < panel_to:
        reasons.append("Ledger coverage does not span the complete candle window.")
    missing_isins = sorted(required_isins - covered_isins)
    if missing_isins:
        reasons.append(f"Coverage is missing {len(missing_isins)} panel ISINs.")
    seen = set()
    clean_events = []
    for event in events:
        if not isinstance(event, dict):
            reasons.append("Ledger contains a non-object event.")
            continue
        isin = str(event.get("isin", "")).strip().upper()
        ex_date = str(event.get("ex_date", "")).strip()
        key = (isin, ex_date)
        source_ids = {str(x).strip() for x in event.get("source_ids", []) if str(x).strip()}
        source_families = {source.split(":", 1)[0].lower() for source in source_ids if ":" in source}
        try:
            date.fromisoformat(ex_date)
        except ValueError:
            reasons.append(f"Event has invalid ex_date for {isin or 'unknown ISIN'}.")
            continue
        if isin not in required_isins or key in seen:
            reasons.append(f"Event ISIN/date is outside the panel or duplicated: {isin} {ex_date}.")
            continue
        seen.add(key)
        if event.get("source_status") != "upstox_reconciled" or source_families != UPSTOX_EVIDENCE_FAMILIES:
            reasons.append(f"Event {isin} {ex_date} lacks both required Upstox evidence channels.")
            continue
        event_type = str(event.get("event_type", "")).strip().lower()
        if event_type in {"bonus", "split", "rights"} and event.get("ratio_semantics") != "normalized_old_to_new":
            reasons.append(f"Event {isin} {ex_date} has unnormalized share-ratio semantics.")
            continue
        clean_events.append({**event, "isin": isin, "event_type": event_type, "source_ids": sorted(source_ids)})
    if reasons:
        coverage_ok = False
    status = "verified" if coverage_ok else "incomplete"
    return clean_events, {
        "status": status,
        "coverage_verified": bool(coverage_ok),
        "coverage": coverage,
        "panel_isins": len(required_isins),
        "covered_panel_isins": len(required_isins & covered_isins),
        "events_loaded": len(clean_events),
        "reason": "Coverage and event provenance passed strict checks." if coverage_ok else "; ".join(reasons),
    }


def apply_verified_action_ledger(frame: pd.DataFrame, events: list[dict], coverage_verified: bool):
    """Adjust OHLCV before features/labels; keep source candles untouched."""
    original = frame.copy(deep=True)
    previous_closes = {}
    for event in events:
        isin = event["isin"]
        ex_date = pd.Timestamp(event["ex_date"])
        matches = frame.loc[(frame["ISIN"].astype(str) == isin) & (frame["DATE"] == ex_date), "PREV_CLOSE"]
        if len(matches) == 1 and pd.notna(matches.iloc[0]) and float(matches.iloc[0]) > 0:
            previous_closes[(isin, ex_date.date().isoformat())] = float(matches.iloc[0])
    decisions = build_adjustment_decisions(events, previous_closes)
    adjusted = apply_adjustments(frame, decisions)
    adjusted["PREV_CLOSE"] = adjusted.groupby("ISIN", sort=False)["CLOSE"].shift(1)
    all_decisions_verified = all(item.status == "verified" for item in decisions)
    applied = bool(coverage_verified and all_decisions_verified)
    adjusted["CORPORATE_ACTION_ADJUSTED"] = applied
    adjusted["CORPORATE_ACTION_COVERAGE_VERIFIED"] = bool(coverage_verified and all_decisions_verified)
    audit = {
        "coverage_verified": bool(coverage_verified and all_decisions_verified),
        "decisions": decisions_as_records(decisions),
        "decision_counts": {
            status: sum(item.status == status for item in decisions)
            for status in ("verified", "unverified", "rejected")
        },
        "adjusted_rows": int((adjusted["ADJUSTMENT_FACTOR"] != 1.0).sum()),
        "raw_frame_unchanged": all(
            frame[column].equals(original[column])
            for column in ("OPEN", "HIGH", "LOW", "CLOSE", "VOLUME")
        ),
    }
    return adjusted, audit


def add_forward_target(frame, expected_sessions: list[str] | None = None):
    """Create distinct gainer, entry-return and overnight-gap labels."""
    out = frame.copy()
    out["DATE"] = pd.to_datetime(out["DATE"], errors="coerce").dt.normalize()
    out = out.sort_values(["ISIN", "DATE"]).reset_index(drop=True)
    if expected_sessions is None:
        expected_sessions = sorted(set(out["DATE"].dropna().dt.strftime("%Y-%m-%d")))
    expected_next = {
        current: expected_sessions[index + 1]
        for index, current in enumerate(expected_sessions[:-1])
    }
    grouped = out.groupby("ISIN", sort=False)
    next_open = grouped["OPEN"].shift(-1)
    next_close = grouped["CLOSE"].shift(-1)
    next_date = grouped["DATE"].shift(-1)
    current_close = pd.to_numeric(out["CLOSE"], errors="coerce")
    current_date = out["DATE"].dt.strftime("%Y-%m-%d")
    expected_next_date = current_date.map(expected_next)
    observed_next_date = next_date.dt.strftime("%Y-%m-%d")
    valid_next_session = observed_next_date.eq(expected_next_date) & expected_next_date.notna()
    gap_days = (next_date - out["DATE"]).dt.days
    out["FWD1_SESSION_GAP_DAYS"] = gap_days
    out["FWD1_CLOSE_TO_CLOSE"] = next_close / current_close - 1
    out["FWD1_OPEN_TO_CLOSE"] = next_close / next_open - 1
    out["FWD1_OPEN_GAP"] = next_open / current_close - 1
    invalid = (
        ~valid_next_session
        | gap_days.isna() | gap_days.le(0)
        | current_close.isna() | current_close.le(0)
        | next_open.isna() | next_open.le(0)
        | next_close.isna() | next_close.le(0)
    )
    for column in ("FWD1_CLOSE_TO_CLOSE", "FWD1_OPEN_TO_CLOSE", "FWD1_OPEN_GAP"):
        out.loc[invalid, column] = np.nan
    return out


def add_intraday_features(frame):
    """Build split-invariant features from same-session OHLCV and turnover.

    No feature compares raw prices across sessions. This makes the target and
    inputs suitable for same-session open-to-close research even where the
    upstream historical series has not been fully corporate-action adjusted.
    """
    pieces=[]
    for isin, g in frame.groupby("ISIN", sort=False):
        g=g.sort_values("DATE").copy()
        op=pd.to_numeric(g["OPEN"],errors="coerce")
        high=pd.to_numeric(g["HIGH"],errors="coerce")
        low=pd.to_numeric(g["LOW"],errors="coerce")
        close=pd.to_numeric(g["CLOSE"],errors="coerce")
        volume=pd.to_numeric(g["VOLUME"],errors="coerce")
        intraday=close/op-1.0
        turnover=close*volume
        log_turnover=np.log(turnover.where(turnover>0))
        g["INTRADAY_RET1"]=intraday
        g["INTRADAY_RET3"]=intraday.rolling(3,min_periods=3).mean()
        g["INTRADAY_RET5"]=intraday.rolling(5,min_periods=5).mean()
        g["INTRADAY_VOL20"]=intraday.rolling(20,min_periods=15).std(ddof=0)
        g["RANGE_PCT"]=(high-low)/op
        g["RANGE_MEAN20"]=g["RANGE_PCT"].rolling(20,min_periods=15).mean()
        g["CLOSE_LOCATION"]=((close-low)-(high-close))/(high-low).replace(0,np.nan)
        prior_turnover=turnover.shift(1).rolling(20,min_periods=15).median()
        g["REL_TURN20"]=turnover/prior_turnover.replace(0,np.nan)
        g["TURNOVER_MOM5"]=log_turnover-log_turnover.shift(5)
        g["TURNOVER_VOL20"]=log_turnover.diff().rolling(20,min_periods=15).std(ddof=0)
        pieces.append(g)
    return pd.concat(pieces,ignore_index=True) if pieces else pd.DataFrame()

def add_features(frame):
    pieces=[]
    for isin, g in frame.groupby("ISIN", sort=False):
        g=g.sort_values("DATE").copy()
        close=g["CLOSE"].astype(float)
        op=g["OPEN"].astype(float)
        high=g["HIGH"].astype(float)
        low=g["LOW"].astype(float)
        volume=g["VOLUME"].astype(float)
        prev=close.shift(1)
        ret=close.pct_change()
        for n in (1,3,5,10,20,60):
            g[f"RET{n}"]=close.pct_change(n)
        g["REL_VOL20"]=volume/(volume.rolling(20,min_periods=15).mean())
        turnover=close*volume
        g["REL_TURN20"]=turnover/(turnover.rolling(20,min_periods=15).mean())
        g["BREAK20"]=close/(high.shift(1).rolling(20,min_periods=15).max())-1
        g["CLOSE_LOCATION"]=((close-low)-(high-close))/(high-low).replace(0,np.nan)
        delta=close.diff()
        gain=delta.clip(lower=0).rolling(14,min_periods=10).mean()
        loss=(-delta.clip(upper=0)).rolling(14,min_periods=10).mean()
        rs=gain/loss.replace(0,np.nan)
        g["RSI14"]=100-(100/(1+rs))
        ema12=close.ewm(span=12,adjust=False,min_periods=12).mean()
        ema26=close.ewm(span=26,adjust=False,min_periods=26).mean()
        macd=ema12-ema26
        g["MACD_HIST"]=(macd-macd.ewm(span=9,adjust=False,min_periods=9).mean())/close
        tr=pd.concat([(high-low),(high-prev).abs(),(low-prev).abs()],axis=1).max(axis=1)
        g["ATR_PCT"]=tr.rolling(14,min_periods=10).mean()/close
        ma=close.rolling(20,min_periods=15).mean()
        sd=close.rolling(20,min_periods=15).std(ddof=0)
        g["BB_ZSCORE"]=(close-ma)/sd.replace(0,np.nan)
        lowest=low.rolling(14,min_periods=10).min()
        highest=high.rolling(14,min_periods=10).max()
        g["STOCH_K"]=100*(close-lowest)/(highest-lowest).replace(0,np.nan)
        direction=np.sign(close.diff()).fillna(0)
        obv=(direction*volume).cumsum()
        g["OBV_TREND20"]=obv.pct_change(20).replace([np.inf,-np.inf],np.nan)
        g["ASSET_CLASS"]="Equity"
        pieces.append(g)
    return pd.concat(pieces,ignore_index=True) if pieces else pd.DataFrame()

def main():
    if not TOKEN or not BASE.startswith("https://"):
        raise RuntimeError("Missing private Upstox credentials or HTTPS application endpoint.")
    date.fromisoformat(START)
    corpus=private_corpus_status()
    instruments=fetch_all("instruments")
    actions=fetch_all("actions")
    reference_action_probe=probe_reference_action_history()
    verified_end = END or str(corpus["toDate"])
    universe_coverage_verified = (
        corpus.get("status") == "complete"
        and int(corpus.get("missingInstruments") or 0) == 0
        and int(corpus.get("processedInstruments") or 0) == int(corpus.get("matchedInstruments") or -1)
    )
    if verified_end < START:
        raise RuntimeError("Private Upstox corpus ends before the requested panel start.")
    wait_for_keyset_export(verified_end)
    candle_params={"fromDate":START,"toDate":verified_end}
    candles=fetch_all("candles",**candle_params)
    if not candles: raise RuntimeError("Private Upstox candle corpus is empty.")
    inst={str(x["isin"]):x for x in instruments}
    df=pd.DataFrame(candles)
    df["ISIN"]=df["isin"].astype(str).str.strip().str.upper()
    df["DATE"]=pd.to_datetime(df["session_date"],errors="coerce").dt.normalize()
    for c in ("open","high","low","close","volume"):
        df[c]=pd.to_numeric(df[c],errors="coerce")
    df=df.rename(columns={"open":"OPEN","high":"HIGH","low":"LOW","close":"CLOSE","volume":"VOLUME"})
    expected_sessions = load_cash_equity_sessions(SESSION_CALENDAR_PATH, START, verified_end)
    df, session_calendar_audit = filter_to_scheduled_sessions(df, expected_sessions)
    if df.empty:
        raise RuntimeError("No Upstox rows remain after scheduled-session filtering.")
    session_sequence_audit = reconcile_isin_session_sequence(df, expected_sessions)
    if session_sequence_audit.get("complete") is not True:
        raise RuntimeError(
            "Upstox per-ISIN session sequence is incomplete: "
            + json.dumps({
                "missing_session_isins": session_sequence_audit.get("missing_session_isins"),
                "duplicate_isin_session_rows": session_sequence_audit.get("duplicate_isin_session_rows"),
                "missing_sessions_by_isin": session_sequence_audit.get("missing_sessions_by_isin"),
            }, sort_keys=True)
        )
    df["PREV_CLOSE"]=df.groupby("ISIN")["CLOSE"].shift(1)
    df["SYMBOL"]=df["ISIN"].astype(str).map(
        lambda isin: str(inst.get(str(isin), {}).get("trading_symbol") or "")
    ).str.upper()
    df["SERIES"]="EQ"
    df["DATA_PROVIDER"]="UPSTOX_HISTORICAL_CANDLE_V3"
    data_rights_confirmed = corpus.get("dataRightsConfirmed") is True
    df["DATA_RIGHTS_VERIFIED"]=data_rights_confirmed
    df["DATA_RIGHTS_EVIDENCE"]=RIGHTS_EVIDENCE
    df["DATA_RIGHTS_SCOPE"]=RIGHTS_SCOPE
    df["UNIVERSE_COVERAGE_VERIFIED"]=universe_coverage_verified
    # Vectorized per-ISIN AMFI interval join. The helper explicitly rejects
    # Large Cap rows and ambiguous/overlapping membership intervals.
    df=apply_point_in_time_membership(df,inst)
    # Keep every exchange session through feature and target construction.
    # Filtering to PIT-eligible rows first would silently turn FWD1 into a
    # multi-session label whenever an instrument temporarily left the AMFI
    # Small/Mid universe or its PIT mapping was unavailable.
    df, unsupported, action_audit=audit_actions(df,actions)
    if unsupported:
        df=df[~df["ISIN"].astype(str).isin(unsupported)].copy()
    if df.empty: raise RuntimeError("No rows remain after corporate-action exclusions.")
    ledger_path = Path(os.getenv(
        "ATHENA_VERIFIED_CORPORATE_ACTIONS_PATH",
        str(OUT / "verified_corporate_actions.json"),
    ))
    verified_events, ledger_audit = load_verified_action_ledger(ledger_path, df)
    df, adjustment_audit = apply_verified_action_ledger(
        df, verified_events, ledger_audit["coverage_verified"]
    )
    action_audit["verified_ledger"] = ledger_audit
    action_audit["adjustment_engine"] = adjustment_audit
    df=add_features(df)
    df=add_intraday_features(df)
    df=df.sort_values(["DATE","ISIN"]).reset_index(drop=True)
    df=add_forward_target(df, expected_sessions)
    # Only now admit rows with verified, session-specific Small/Mid identity.
    df=df[df["PIT_ELIGIBLE"]].copy()
    if df.empty: raise RuntimeError("No rows remain after point-in-time Small/Mid eligibility checks.")
    daily=df.groupby("DATE").agg(broad_ret5=("RET5","median"),broad_ret1=("RET1","median"))
    daily["market_vol20"]=daily["broad_ret1"].rolling(20,min_periods=15).std(ddof=0)
    df["BROAD_MARKET_RET5"]=df["DATE"].map(daily["broad_ret5"])
    df["MARKET_VOL20"]=df["DATE"].map(daily["market_vol20"])
    cap=df.groupby(["DATE","MARKET_CAP_CLASS"])["RET5"].median()
    df["CAP_BUCKET_RET5"]=[cap.get((d,c),np.nan) for d,c in zip(df["DATE"],df["MARKET_CAP_CLASS"])]
    # Upstox documents the event fields but does not declare the complete
    # historical coverage window of this endpoint. We must not certify a
    # price-adjusted training panel merely because the API returned events.
    # Keep the derived panel audit-only until coverage is independently attested.
    # The verified ledger integration sets these flags before features and labels.
    # Never override a failed or incomplete coverage audit here.
    feature_cols=["RET1","RET3","RET5","RET10","RET20","RET60","REL_VOL20","REL_TURN20","BREAK20","CLOSE_LOCATION","RSI14","MACD_HIST","ATR_PCT","BB_ZSCORE","STOCH_K","OBV_TREND20","BROAD_MARKET_RET5","CAP_BUCKET_RET5","MARKET_VOL20"]
    intraday_feature_cols=["INTRADAY_RET1","INTRADAY_RET3","INTRADAY_RET5","INTRADAY_VOL20","RANGE_PCT","RANGE_MEAN20","TURNOVER_MOM5","TURNOVER_VOL20"]
    keep=["DATE","SYMBOL","SERIES","ISIN","PIT_ELIGIBLE","PIT_MAPPING_STATUS","MARKET_CAP_CLASS","ASSET_CLASS","CORPORATE_ACTION_ADJUSTED","CORPORATE_ACTION_COVERAGE_VERIFIED","FWD1_CLOSE_TO_CLOSE","FWD1_OPEN_TO_CLOSE","FWD1_OPEN_GAP","FWD1_SESSION_GAP_DAYS","DATA_PROVIDER","DATA_RIGHTS_VERIFIED","DATA_RIGHTS_EVIDENCE","DATA_RIGHTS_SCOPE","UNIVERSE_COVERAGE_VERIFIED"]+feature_cols+intraday_feature_cols
    panel=df[keep].replace([np.inf,-np.inf],np.nan)
    OUT.mkdir(parents=True,exist_ok=True)
    target=OUT/"price_panel_audit.parquet"
    panel.to_parquet(target,index=False)
    corporate_action_coverage_verified = bool(df["CORPORATE_ACTION_COVERAGE_VERIFIED"].all())
    session_sequence_complete = session_sequence_audit.get("complete") is True
    training_blockers = []
    if not data_rights_confirmed:
        training_blockers.append("upstox_private_data_rights_not_confirmed")
    if not corporate_action_coverage_verified:
        training_blockers.append("upstox_corporate_action_coverage_not_verified")
    if not session_sequence_complete:
        training_blockers.append("per_isin_session_sequence_incomplete")
    report={
      "status":"built_private_upstox_panel","provider":"Upstox Historical Candle V3",
      "source_rights_policy":RIGHTS_EVIDENCE,"use_scope":"private individual research only",
      "rows":len(panel),"unique_isins":int(panel["ISIN"].nunique()),
      "universe_coverage_verified":universe_coverage_verified,
      "corpus_status":corpus.get("status"),
      "corpus_matched_instruments":int(corpus.get("matchedInstruments") or 0),
      "corpus_processed_instruments":int(corpus.get("processedInstruments") or 0),
      "corpus_missing_instruments":int(corpus.get("missingInstruments") or 0),
      "sessions":int(panel["DATE"].nunique()),"first_session":str(panel["DATE"].min().date()),
      "last_session":str(panel["DATE"].max().date()),"unsupported_action_isins_excluded":len(unsupported),
      "corporate_action_audit":action_audit,
      "reference_action_history_probe":reference_action_probe,
      "corporate_action_coverage_verified":corporate_action_coverage_verified,
      "session_sequence_audit":session_sequence_audit,
      "session_calendar_audit":session_calendar_audit,
      "corporate_action_coverage_blocker":(
          None if bool(df["CORPORATE_ACTION_COVERAGE_VERIFIED"].all()) else
          (
              ledger_audit.get("reason") if not ledger_audit.get("coverage_verified")
              else "One or more corporate-action factor decisions failed validation or lack a verified prior-session close."
          ) + " Raw candles remain available separately; only independently verified adjustments are applied."
      ),
      "verified_action_ledger":ledger_audit,
      "adjustment_engine_audit":adjustment_audit,
      "training_use_verified":data_rights_confirmed,
      "user_private_use_confirmation_received":data_rights_confirmed,
      "model_training_allowed":bool(
          data_rights_confirmed and len(panel)>0
          and corporate_action_coverage_verified and session_sequence_complete
      ),
      "model_training_blockers":training_blockers,
      "model_training_mode":"split_invariant_intraday_open_to_close_rank_only",
      "corporate_action_adjustment_required_for_intraday_target":False,
      "corporate_action_adjustment_rationale":"Training inputs are same-session ratios and turnover; the target is next-session close divided by that same session open minus one. No cross-session raw price return is used by this ranker.",
      "public_display_or_redistribution_allowed":False,"raw_data_written_to_repo":False,
      "panel_path":str(target.relative_to(ROOT))
    }
    (OUT/"upstox_panel_manifest.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2))
if __name__=="__main__":
    main()
