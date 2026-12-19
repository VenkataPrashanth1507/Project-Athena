#!/usr/bin/env python3
"""Cross-verify private Upstox corporate actions against NSE's equity actions feed.

All downloaded source data and reports stay in the gitignored build/ directory.
A verified ledger is emitted only when the full date window, instrument request
coverage, event matching, and event-term normalization all pass.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import requests

from nse_data_rights import audit_data_rights

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build" / "athena-audit"
UPSTOX_BASE = "https://api.upstox.com"
AUTHORISED_NSE_SOURCE = "NSE_AUTHORISED_EXPORT"
NSE_ACTIONS_PATH = ROOT / "data" / "corporate_actions" / "nse_equity_actions.json"
NSE_COVERAGE_PATH = ROOT / "data" / "corporate_actions" / "coverage.json"
START = date.fromisoformat(os.getenv("ATHENA_FROM_DATE", "2024-11-12"))
APP_URL = os.getenv("ATHENA_APP_URL", "https://project-athena-dashboard.onrender.com").rstrip("/")
TOKEN = os.getenv("UPSTOX_ANALYTICS_TOKEN", "").strip()
TIMEOUT = (15, 90)
PAGE_SIZE = 5000


def deduplicate_exact_nse_rows(rows: list[dict]) -> tuple[list[dict], int]:
    """Remove byte-for-byte-equivalent rows from a supplied authorised export."""
    seen = set()
    clean = []
    duplicates = 0
    for row in rows:
        fingerprint = json.dumps(
            row, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
            default=str,
        )
        if fingerprint in seen:
            duplicates += 1
            continue
        seen.add(fingerprint)
        clean.append(row)
    return clean, duplicates


def parse_date(value: object) -> date | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y", "%d-%m-%Y", "%d %b %Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            pass
    return None


def classify_action(value: object) -> str:
    name = str(value or "").strip().lower()
    if "bonus" in name:
        return "bonus"
    if "split" in name or "sub-division" in name or "sub division" in name or "face value" in name:
        return "split"
    if "right" in name:
        return "rights"
    if "dividend" in name:
        return "dividend"
    return "other"


def fetch_nse_actions(start: date, end: date) -> tuple[list[dict], dict]:
    """Load only a complete, rights-backed NSE export supplied by the operator.

    This deliberately performs no requests to NSE's website. The export is
    private, gitignored, and must cover the exact panel window.
    """
    if start > end:
        raise RuntimeError("Requested corporate-action window is invalid.")
    try:
        payload = json.loads(NSE_ACTIONS_PATH.read_text(encoding="utf-8"))
        coverage = json.loads(NSE_COVERAGE_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RuntimeError("A private authorised NSE corporate-action export is missing.") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("The private authorised NSE corporate-action export is invalid.") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise RuntimeError("The authorised NSE action export schema is invalid.")
    if payload.get("source") != AUTHORISED_NSE_SOURCE:
        raise RuntimeError("The NSE action export is not tagged as an authorised export.")
    if not isinstance(coverage, dict) or coverage.get("source") != AUTHORISED_NSE_SOURCE:
        raise RuntimeError("The NSE coverage record is not tagged as an authorised export.")
    expected_from, expected_to = start.isoformat(), end.isoformat()
    if (
        payload.get("from_date") != expected_from
        or payload.get("to_date") != expected_to
        or coverage.get("from_date") != expected_from
        or coverage.get("to_date") != expected_to
    ):
        raise RuntimeError("The authorised NSE export does not cover the exact requested panel window.")
    if coverage.get("complete") is not True:
        raise RuntimeError("The authorised NSE export does not attest complete date-window coverage.")
    if not str(coverage.get("rights_evidence") or "").strip():
        raise RuntimeError("The authorised NSE export has no written-rights reference.")
    rows = payload.get("actions")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise RuntimeError("The authorised NSE action export rows are invalid.")
    if coverage.get("rows_returned") != len(rows):
        raise RuntimeError("The authorised NSE row count does not match its coverage record.")
    for index, row in enumerate(rows):
        event_date = parse_date(row.get("exDate") or row.get("ex_date") or row.get("exdate"))
        if not str(row.get("symbol") or row.get("Symbol") or "").strip() or event_date is None:
            raise RuntimeError(f"Authorised NSE action row {index} has no valid symbol or ex-date.")
        if not (start <= event_date <= end):
            raise RuntimeError(f"Authorised NSE action row {index} is outside the declared date window.")
    clean, duplicates = deduplicate_exact_nse_rows(rows)
    digest = hashlib.sha256(NSE_ACTIONS_PATH.read_bytes()).hexdigest()
    return clean, {
        "exact_duplicate_rows_removed": duplicates,
        "status": "complete",
        "windows_requested": 1,
        "windows_completed": 1,
        "records_returned": len(clean),
        "from_date": expected_from,
        "to_date": expected_to,
        "provider": AUTHORISED_NSE_SOURCE,
        "source_ids": [f"nse:authorised-export:{digest}"],
        "rights_evidence": str(coverage.get("rights_evidence")),
    }


def load_symbol_history() -> dict[str, list[dict]]:
    manifest_path = ROOT / "data" / "amfi_history" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    mapping: dict[str, list[dict]] = {}
    for item in manifest.get("snapshots", []):
        snapshot_id = str(item.get("snapshot_id") or "")
        snapshot_path = ROOT / "data" / "amfi_history" / (snapshot_id + ".json")
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        if snapshot.get("snapshot_id") != snapshot_id:
            raise RuntimeError("AMFI PIT snapshot identity mismatch.")
        start = parse_date(snapshot.get("valid_from_conservative"))
        end = parse_date(snapshot.get("valid_to"))
        if not start or not end or end < start:
            raise RuntimeError("AMFI PIT snapshot has invalid validity dates.")
        for row in snapshot.get("rows", []):
            isin = str(row.get("isin") or "").strip().upper()
            symbol = str(row.get("nse_symbol") or "").strip().upper()
            if isin.startswith("INE") and len(isin) == 12 and symbol:
                mapping.setdefault(symbol, []).append({
                    "isin": isin, "valid_from": start, "valid_to": end,
                })
    return mapping


def map_symbol_to_isin(symbol: str, ex_date: date, history: dict[str, list[dict]]) -> str | None:
    candidates = {
        row["isin"] for row in history.get(symbol.upper(), [])
        if row["valid_from"] <= ex_date <= row["valid_to"]
    }
    return next(iter(candidates)) if len(candidates) == 1 else None


def parse_nse_terms(row: dict) -> dict:
    subject = str(row.get("subject") or row.get("purpose") or "").strip()
    kind = classify_action(subject)
    lower = subject.lower()
    result = {"event_type": kind, "terms_verified": False}
    if kind == "bonus":
        match = re.search(r"bonus[^0-9]{0,40}(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)", lower)
        if match:
            new_shares, old_shares = map(float, match.groups())
            if new_shares > 0 and old_shares > 0:
                result.update({
                    "old_shares": old_shares,
                    "new_shares": new_shares,
                    "ratio_semantics": "normalized_old_to_new",
                    "nse_ratio_text": match.group(1) + ":" + match.group(2),
                    "terms_verified": True,
                })
    elif kind == "split":
        match = re.search(
            r"from\s*(?:rs\.?|₹)?\s*(\d+(?:\.\d+)?)\s*(?:/-)?\s*(?:per\s+share\s*)?"
            r"to\s*(?:rs\.?|₹)?\s*(\d+(?:\.\d+)?)",
            lower,
        )
        if match:
            old_face, new_face = map(float, match.groups())
            if old_face > 0 and new_face > 0 and old_face > new_face:
                result.update({
                    "old_shares": 1.0,
                    "new_shares": old_face / new_face,
                    "ratio_semantics": "normalized_old_to_new",
                    "nse_ratio_text": f"{old_face:g}:{new_face:g}",
                    "terms_verified": True,
                })
    elif kind == "rights":
        match = re.search(
            r"rights[^0-9]{0,40}(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)"
            r".{0,100}?(?:at|@)\s*(?:(premium)\s*)?(?:rs\.?|₹)\s*(\d+(?:\.\d+)?)",
            lower,
        )
        if match:
            new_shares, old_shares = map(float, match.group(1, 2))
            quoted_value = float(match.group(4))
            if new_shares > 0 and old_shares > 0 and quoted_value > 0:
                if match.group(3):
                    try:
                        face_value = float(row.get("faceVal") or row.get("face_value"))
                    except (TypeError, ValueError):
                        face_value = 0
                    # NSE's "Premium Rs X" is the premium over face value,
                    # not the full rights subscription price.
                    subscription_price = face_value + quoted_value if face_value > 0 else None
                else:
                    subscription_price = quoted_value
                if subscription_price is not None:
                    result.update({
                        "old_shares": old_shares,
                        "new_shares": new_shares,
                        "subscription_price": subscription_price,
                        "rights_premium": quoted_value if match.group(3) else None,
                        "ratio_semantics": "normalized_old_to_new",
                        "nse_ratio_text": match.group(1) + ":" + match.group(2),
                        "terms_verified": True,
                    })
    elif kind == "dividend":
        amount = re.search(r"(?:rs\.?|₹)\s*(\d+(?:\.\d+)?)\s*(?:per\s+share)?", lower)
        if amount:
            result.update({
                "cash_amount_per_share": float(amount.group(1)),
                "terms_verified": True,
            })
        else:
            percentage = re.search(r"(\d+(?:\.\d+)?)\s*%", lower)
            face = row.get("faceVal") or row.get("face_value")
            try:
                face_value = float(face)
            except (TypeError, ValueError):
                face_value = 0
            if percentage and face_value > 0:
                result.update({
                    "cash_amount_per_share": float(percentage.group(1)) * face_value / 100.0,
                    "terms_verified": True,
                })
    return result


def parse_upstox_ratio(value: object) -> tuple[float, float] | None:
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)\s*", str(value or ""))
    if not match:
        return None
    return float(match.group(1)), float(match.group(2))


def ratio_correlates(nse_terms: dict, upstox_ratio: object) -> bool:
    values = parse_upstox_ratio(upstox_ratio)
    if not values:
        return False
    old = float(nse_terms.get("old_shares") or 0)
    new = float(nse_terms.get("new_shares") or 0)
    return (abs(values[0] - new) < 1e-8 and abs(values[1] - old) < 1e-8) or (
        abs(values[0] - old) < 1e-8 and abs(values[1] - new) < 1e-8
    )


def upstox_rights_terms_correlate(nse_terms: dict, upstox_row: dict) -> bool:
    """Require Upstox detail-level confirmation for the rights issue price.

    The documented Upstox amount field is dividend-oriented. Do not treat it
    as a rights subscription price. Accept only an explicitly labelled premium
    or issue/subscription price in event_details or the raw event object.
    """
    details = upstox_row.get("event_details") or (
        (upstox_row.get("raw_event") or {}).get("event_details")
        if isinstance(upstox_row.get("raw_event"), dict) else []
    )
    if not isinstance(details, list):
        details = []
    raw = upstox_row.get("raw_event")
    raw = raw if isinstance(raw, dict) else {}
    candidates = list(details)
    for key in ("premium", "rights_premium", "issue_price", "subscription_price"):
        if raw.get(key) is not None:
            candidates.append({"name": key, "value": raw.get(key)})
    for item in candidates:
        if not isinstance(item, dict):
            continue
        label = str(item.get("name") or item.get("key") or "").strip().lower()
        value = item.get("value")
        try:
            match = re.search(r"(\d+(?:\.\d+)?)", str(value or ""))
            if not match:
                continue
            observed = float(match.group(1))
        except (TypeError, ValueError):
            continue
        if "premium" in label and nse_terms.get("rights_premium") is not None:
            if abs(observed - float(nse_terms["rights_premium"])) <= 0.02:
                return True
        if ("subscription" in label or "issue price" in label or "issue_price" in label):
            if abs(observed - float(nse_terms.get("subscription_price") or 0)) <= 0.02:
                return True
    return False


def upstox_type(row: dict) -> str:
    return classify_action(row.get("event_name") or (row.get("raw_event") or {}).get("name"))


def upstox_event_date(row: dict) -> date | None:
    return parse_date(row.get("effective_date") or row.get("expiry_date") or (row.get("raw_event") or {}).get("expiry_date"))


def upstox_export(kind: str) -> list[dict]:
    if not TOKEN:
        raise RuntimeError("UPSTOX_ANALYTICS_TOKEN is missing.")
    headers = {"Authorization": "Bearer " + TOKEN, "Accept": "application/json"}
    rows: list[dict] = []
    offset = 0
    total = None
    while total is None or offset < total:
        query = {
            "kind": kind, "offset": offset, "limit": PAGE_SIZE,
            "includeTotal": "true" if total is None else "false",
        }
        response = requests.get(
            APP_URL + "/api/internal/upstox/export?" + urlencode(query),
            headers=headers, timeout=TIMEOUT,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("status") != "exported" or not isinstance(payload.get("rows"), list):
            raise RuntimeError(f"Private Upstox {kind} export failed validation.")
        if total is None:
            if payload.get("total") is None:
                raise RuntimeError("Private export omitted its total.")
            total = int(payload["total"])
        batch = payload["rows"]
        rows.extend(batch)
        if not batch:
            break
        offset += len(batch)
    if len(rows) != total:
        raise RuntimeError(f"Incomplete private {kind} export: {len(rows)} of {total}.")
    return rows


def canonical_nse_event(row: dict, history: dict[str, list[dict]]) -> dict | None:
    symbol = str(row.get("symbol") or row.get("comp") or "").strip().upper()
    series = str(row.get("series") or "EQ").strip().upper()
    ex_date = parse_date(row.get("exDate") or row.get("ex_date"))
    if not symbol or not ex_date:
        return None
    isin = map_symbol_to_isin(symbol, ex_date, history)
    if not isin:
        return {
            "symbol": symbol, "ex_date": ex_date.isoformat(),
            "event_type": classify_action(row.get("subject") or row.get("purpose")),
            "mapping_status": "unmapped_or_ambiguous",
        }
    terms = parse_nse_terms(row)
    subject = str(row.get("subject") or row.get("purpose") or "").strip()
    digest = hashlib.sha256((symbol + "|" + ex_date.isoformat() + "|" + subject).encode()).hexdigest()[:16]
    return {
        "isin": isin, "symbol": symbol, "ex_date": ex_date.isoformat(),
        "event_type": terms["event_type"], "subject": subject,
        "source_id": f"nse:{digest}", **terms,
        "mapping_status": "mapped",
    }


def safe_error_detail(exc: Exception, secret: str = "") -> str:
    """Return a bounded diagnostic without leaking bearer credentials."""
    detail = str(exc or type(exc).__name__).replace("\r", " ").replace("\n", " ")
    if secret:
        detail = detail.replace(secret, "[redacted]")
    return detail[:360]


def resolve_corpus_end_date(payload: dict) -> tuple[date | None, str | None]:
    """Resolve the verified latest Upstox session from supported private metadata.

    Prefer the canonical corpus toDate field. Older service versions and
    transitional responses can expose the same bound through to_date or the
    stored historical-window manifest. As a final fallback, use the maximum
    latest_session from the private instrument sync-state, which is backed by
    persisted Upstox candles rather than today's calendar date.
    """
    if not isinstance(payload, dict):
        return None, None
    corpus = payload.get("corpus")
    corpus = corpus if isinstance(corpus, dict) else {}
    manifest = corpus.get("manifest")
    manifest = manifest if isinstance(manifest, dict) else {}
    window = manifest.get("historical_window")
    window = window if isinstance(window, dict) else {}

    candidates = (
        (corpus.get("toDate"), "corpus.toDate"),
        (corpus.get("to_date"), "corpus.to_date"),
        (window.get("to"), "corpus.manifest.historical_window.to"),
        (manifest.get("toDate"), "corpus.manifest.toDate"),
        (manifest.get("to_date"), "corpus.manifest.to_date"),
    )
    for raw, source in candidates:
        parsed = parse_date(raw)
        if parsed:
            return parsed, source

    sync_state = payload.get("syncState")
    if isinstance(sync_state, dict):
        observed = []
        for item in sync_state.values():
            if not isinstance(item, dict):
                continue
            parsed = parse_date(item.get("latest_session"))
            if parsed:
                observed.append(parsed)
        if observed:
            return max(observed), "syncState.max(latest_session)"
    return None, None


def audit_and_build_ledger(start: date, end: date) -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    rights = audit_data_rights(ROOT, start.isoformat(), end.isoformat())
    if rights.get("training_use_verified") is not True:
        raise RuntimeError(
            "Written data-use rights are not verified for the full corporate-action audit window."
        )
    allowed_references = set(
        (rights.get("product_agreement_references") or {}).get("NSE_CM_CORPORATE_ACTIONS") or []
    )
    if not allowed_references:
        raise RuntimeError("No date-complete NSE corporate-action agreement reference was verified.")
    print(json.dumps({"stage": "fetch_nse_actions", "status": "started"}), flush=True)
    try:
        nse_rows, nse_coverage = fetch_nse_actions(start, end)
    except Exception as exc:
        raise RuntimeError("stage=fetch_nse_actions; " + safe_error_detail(exc, TOKEN)) from exc
    if nse_coverage.get("rights_evidence") not in allowed_references:
        raise RuntimeError("The authorised NSE export is not backed by the reviewed corporate-action agreement.")
    print(json.dumps({
        "stage": "fetch_nse_actions", "status": "completed",
        "rows": len(nse_rows), "windows_completed": nse_coverage["windows_completed"],
        "windows_requested": nse_coverage["windows_requested"],
        "rights_check": "passed",
    }), flush=True)

    print(json.dumps({"stage": "export_upstox_instruments", "status": "started"}), flush=True)
    try:
        instruments = upstox_export("instruments")
    except Exception as exc:
        raise RuntimeError("stage=export_upstox_instruments; " + safe_error_detail(exc, TOKEN)) from exc
    print(json.dumps({"stage": "export_upstox_instruments", "status": "completed", "rows": len(instruments)}), flush=True)

    print(json.dumps({"stage": "export_upstox_actions", "status": "started"}), flush=True)
    try:
        upstox_rows = upstox_export("actions")
    except Exception as exc:
        raise RuntimeError("stage=export_upstox_actions; " + safe_error_detail(exc, TOKEN)) from exc
    print(json.dumps({"stage": "export_upstox_actions", "status": "completed", "rows": len(upstox_rows)}), flush=True)
    required_isins = {str(row.get("isin") or "").strip().upper() for row in instruments}
    instruments_by_isin = {str(row.get("isin") or "").strip().upper(): row for row in instruments}
    universe_symbols = set()
    for instrument in instruments:
        symbol = str(instrument.get("symbol") or "").strip().upper()
        if symbol:
            universe_symbols.add(symbol)
        for membership in instrument.get("pit_membership") or []:
            historical_symbol = str(membership.get("nse_symbol") or "").strip().upper()
            if historical_symbol:
                universe_symbols.add(historical_symbol)
    history = load_symbol_history()
    nse_events = [
        canonical_nse_event(row, history) for row in nse_rows
    ]
    nse_events = [row for row in nse_events if row is not None]
    end_utc = datetime.now(timezone.utc)
    unchecked = []
    stale_checks = []
    for isin in sorted(required_isins):
        checked = instruments_by_isin.get(isin, {}).get("corporate_actions_checked_at")
        if not checked:
            unchecked.append(isin)
            continue
        try:
            checked_dt = datetime.fromisoformat(str(checked).replace("Z", "+00:00"))
            if checked_dt.tzinfo is None:
                checked_dt = checked_dt.replace(tzinfo=timezone.utc)
            if end_utc - checked_dt.astimezone(timezone.utc) > timedelta(days=8):
                stale_checks.append(isin)
        except ValueError:
            unchecked.append(isin)

    panel_actions = [
        row for row in nse_events
        if row.get("isin") in required_isins and start.isoformat() <= row.get("ex_date", "") <= end.isoformat()
    ]
    up_actions = []
    upstox_unparseable_dates = 0
    for row in upstox_rows:
        isin = str(row.get("isin") or "").strip().upper()
        if isin not in required_isins:
            continue
        event_day = upstox_event_date(row)
        if event_day is None:
            upstox_unparseable_dates += 1
            continue
        if start <= event_day <= end:
            up_actions.append({
                **row, "isin": isin, "ex_date": event_day.isoformat(),
                "event_type": upstox_type(row),
            })

    by_key_nse: dict[tuple, list[dict]] = {}
    by_key_up: dict[tuple, list[dict]] = {}
    for row in panel_actions:
        key = (row["isin"], row["ex_date"], row["event_type"])
        by_key_nse.setdefault(key, []).append(row)
    for row in up_actions:
        key = (row["isin"], row["ex_date"], row["event_type"])
        by_key_up.setdefault(key, []).append(row)

    matched = []
    unmatched_nse = []
    unmatched_upstox = []
    term_mismatches = []
    for key in sorted(set(by_key_nse) | set(by_key_up)):
        nse_list = by_key_nse.get(key, [])
        up_list = by_key_up.get(key, [])
        if len(nse_list) != 1 or len(up_list) != 1:
            if nse_list and not up_list:
                unmatched_nse.extend(nse_list)
            elif up_list and not nse_list:
                unmatched_upstox.extend(up_list)
            else:
                term_mismatches.append({
                    "isin": key[0], "ex_date": key[1], "event_type": key[2],
                    "reason": "ambiguous_duplicate_event_key",
                    "nse_count": len(nse_list), "upstox_count": len(up_list),
                })
            continue
        nse_event, up_event = nse_list[0], up_list[0]
        valid_terms = bool(nse_event.get("terms_verified"))
        if key[2] in {"bonus", "split", "rights"}:
            valid_terms = valid_terms and ratio_correlates(nse_event, up_event.get("ratio"))
            if key[2] == "rights":
                valid_terms = valid_terms and upstox_rights_terms_correlate(nse_event, up_event)
        elif key[2] == "dividend":
            try:
                up_amount = float(up_event.get("amount"))
                nse_amount = float(nse_event.get("cash_amount_per_share"))
                valid_terms = valid_terms and abs(up_amount - nse_amount) <= 0.02
            except (TypeError, ValueError):
                valid_terms = False
        else:
            valid_terms = False
        if not valid_terms:
            term_mismatches.append({
                "isin": key[0], "ex_date": key[1], "event_type": key[2],
                "reason": "event_terms_not_independently_correlated",
            })
            continue
        up_digest = hashlib.sha256(
            (key[0] + "|" + key[1] + "|" + str(up_event.get("event_name")) + "|" + str(up_event.get("ratio"))).encode()
        ).hexdigest()[:16]
        event = {
            "isin": key[0], "ex_date": key[1], "event_type": key[2],
            "source_status": "independently_verified",
            "source_ids": [nse_event["source_id"], f"upstox:{up_digest}"],
        }
        if key[2] in {"bonus", "split", "rights"}:
            event.update({
                "ratio_semantics": "normalized_old_to_new",
                "old_shares": nse_event["old_shares"],
                "new_shares": nse_event["new_shares"],
            })
        if key[2] == "rights":
            event["subscription_price"] = nse_event["subscription_price"]
        if key[2] == "dividend":
            event["cash_amount_per_share"] = nse_event["cash_amount_per_share"]
        matched.append(event)

    unmapped = [row for row in nse_events if row.get("mapping_status") != "mapped"]
    nonempty_action_unmapped = [
        row for row in unmapped
        if row.get("symbol") in universe_symbols
        and start.isoformat() <= row.get("ex_date", "") <= end.isoformat()
    ]
    all_nse_chunks_complete = (
        nse_coverage["windows_completed"] == nse_coverage["windows_requested"]
    )
    all_event_pairs_match = not unmatched_nse and not unmatched_upstox and not term_mismatches
    coverage_ok = (
        all_nse_chunks_complete and bool(required_isins)
        and not unchecked and not stale_checks
        and not nonempty_action_unmapped
        and upstox_unparseable_dates == 0
        and all_event_pairs_match
    )

    report = {
        "status": "verified" if coverage_ok else "incomplete",
        "from_date": start.isoformat(), "to_date": end.isoformat(),
        "nse_coverage": nse_coverage,
        "data_rights_status": rights.get("status"),
        "data_rights_products_verified": rights.get("covered_data_products", []),
        "universe_instruments": len(required_isins),
        "instrument_action_checks_unverified": len(unchecked),
        "instrument_action_checks_stale": len(stale_checks),
        "nse_actions_mapped_to_universe": len(panel_actions),
        "upstox_actions_in_window": len(up_actions),
        "matched_events": len(matched),
        "unmatched_nse_events": len(unmatched_nse),
        "unmatched_upstox_events": len(unmatched_upstox),
        "term_mismatches": len(term_mismatches),
        "unmapped_nse_actions": len(nonempty_action_unmapped),
        "upstox_action_events_without_effective_date": upstox_unparseable_dates,
        "corporate_action_coverage_verified": bool(coverage_ok),
        "adjusted_training_ledger_written": False,
        "raw_market_data_exposed": False,
    }
    audit_path = OUT / "corporate_action_verification_audit.json"
    audit_path.write_text(json.dumps({
        **report,
        "unmatched_nse": unmatched_nse,
        "unmatched_upstox": [
            {"isin": row["isin"], "ex_date": row["ex_date"], "event_type": row["event_type"]}
            for row in unmatched_upstox
        ],
        "term_mismatches_detail": term_mismatches,
        "unmapped_nse": nonempty_action_unmapped,
    }, indent=2), encoding="utf-8")

    if coverage_ok:
        ledger = {
            "schema_version": 1,
            "coverage": {
                "status": "independently_verified",
                "from_date": start.isoformat(), "to_date": end.isoformat(),
                "covered_isins": sorted(required_isins),
                "source_ids": [
                    *(nse_coverage.get("source_ids") or []),
                    "upstox:per-isin-corporate-actions",
                ],
            },
            "events": matched,
        }
        (OUT / "verified_corporate_actions.json").write_text(
            json.dumps(ledger, indent=2), encoding="utf-8"
        )
        report["adjusted_training_ledger_written"] = True
        audit_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    else:
        ledger_path = OUT / "verified_corporate_actions.json"
        if ledger_path.exists():
            ledger_path.unlink()
        audit_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    stage = "validate_credentials"
    try:
        if not TOKEN:
            raise RuntimeError("UPSTOX_ANALYTICS_TOKEN is missing.")
        stage = "load_private_corpus_status"
        response = requests.get(
            APP_URL + "/api/internal/upstox/sync-state",
            headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/json"},
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        payload = response.json()
        end, end_source = resolve_corpus_end_date(payload)
        if not end:
            corpus = payload.get("corpus")
            corpus = corpus if isinstance(corpus, dict) else {}
            sync_state = payload.get("syncState")
            sync_state_count = len(sync_state) if isinstance(sync_state, dict) else 0
            raise RuntimeError(
                "Private Upstox corpus has no verifiable end date; "
                f"corpus_fields={sorted(corpus.keys())}; "
                f"sync_state_instruments={sync_state_count}."
            )
        print(json.dumps({
            "stage": "load_private_corpus_status",
            "status": "completed",
            "end_date": end.isoformat(),
            "end_date_source": end_source,
            "corpus_status": (payload.get("corpus") or {}).get("status"),
        }), flush=True)
        stage = "cross_verify_nse_and_upstox_events"
        result = audit_and_build_ledger(START, end)
        print(json.dumps(result, indent=2))
        return 0
    except Exception as exc:
        OUT.mkdir(parents=True, exist_ok=True)
        report = {
            "status": "unavailable",
            "stage": stage,
            "error_type": type(exc).__name__,
            "error_detail": safe_error_detail(exc, TOKEN),
            "corporate_action_coverage_verified": False,
            "adjusted_training_ledger_written": False,
            "raw_market_data_exposed": False,
        }
        (OUT / "corporate_action_verification_audit.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print(json.dumps(report, indent=2))
        return 0  # The independent evidence audit is non-fatal; ML remains fail-closed.


if __name__ == "__main__":
    raise SystemExit(main())
