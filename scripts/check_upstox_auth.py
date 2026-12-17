#!/usr/bin/env python3
"""Validate private Upstox equity-history and corporate-action API access."""
from __future__ import annotations

import gzip
import json
import os
import time
import sys
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests

BASE = "https://api.upstox.com"
INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
ROOT = Path(__file__).resolve().parents[1]
TIMEOUT = (10, 40)


def extract_error_code(payload: dict | None) -> str | None:
    if not isinstance(payload, dict):
        return None
    candidates = []
    error = payload.get("error")
    if isinstance(error, dict):
        candidates.extend([error.get("errorCode"), error.get("code")])
    errors = payload.get("errors")
    if isinstance(errors, list):
        for item in errors[:5]:
            if isinstance(item, dict):
                candidates.extend([item.get("errorCode"), item.get("code")])
    for candidate in candidates:
        value = str(candidate or "").strip()
        if value and len(value) <= 64 and value.replace("_", "").replace("-", "").isalnum():
            return value
    return None


def get_json(session: requests.Session, url: str, token: str) -> tuple[int, dict | None]:
    response = session.get(
        url,
        headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
        timeout=TIMEOUT,
    )
    try:
        payload = response.json()
    except ValueError:
        payload = None
    return response.status_code, payload if isinstance(payload, dict) else None


def unresolved_isins_from_manifest(manifest: dict) -> set[str]:
    """Combine and cross-check every outstanding historical candle ISIN."""
    unresolved = set()
    for field in ("unmatched_historical_isins", "suspended_master_nse_eq_missing"):
        if field not in manifest or not isinstance(manifest.get(field), list):
            raise ValueError(f"Corpus manifest field {field} is missing or is not a list.")
        unresolved.update(
            str(value or "").strip().upper()
            for value in manifest[field]
            if str(value or "").strip()
        )
    failed = manifest.get("failed_isins")
    if not isinstance(failed, list):
        raise ValueError("Corpus manifest field failed_isins is missing or is not a list.")
    failed_set = {
        str(value or "").strip().upper()
        for value in failed
        if str(value or "").strip()
    }
    if failed_set != unresolved:
        raise ValueError(
            "Corpus manifest unresolved categories do not reconcile with failed_isins."
        )
    return failed_set


def select_probe_candidates(
    historical: dict[str, str],
    current_isins: set[str],
    unresolved_isins: set[str] | None,
    probe_limit: int,
) -> dict:
    all_candidates = sorted(
        (isin, symbol)
        for isin, symbol in historical.items()
        if symbol and isin not in current_isins
    )
    if unresolved_isins is None:
        requested_candidates = all_candidates
        targeted_unresolved = None
        unresolved_without_symbol = 0
        unresolved_now_current = 0
    else:
        targeted_unresolved = {
            str(isin or "").strip().upper()
            for isin in unresolved_isins
            if str(isin or "").strip()
        }
        candidate_isins = {isin for isin, _ in all_candidates}
        requested_candidates = [
            item for item in all_candidates if item[0] in targeted_unresolved
        ]
        unresolved_now_current = len(targeted_unresolved & current_isins)
        unresolved_without_symbol = len(targeted_unresolved - candidate_isins - current_isins)
    selected = requested_candidates[:probe_limit] if probe_limit > 0 else requested_candidates
    return {
        "candidates": selected,
        "candidate_isins": len(requested_candidates),
        "targeted_unresolved_isins": (
            len(targeted_unresolved) if targeted_unresolved is not None else None
        ),
        "unresolved_isins_without_probeable_symbol": unresolved_without_symbol,
        "unresolved_isins_now_in_current_master": (
            unresolved_now_current if unresolved_isins is not None else None
        ),
        "unprobed_candidates": max(0, len(requested_candidates) - len(selected)),
    }


def probe_unmatched_amfi_isins(
    session: requests.Session, token: str, today: str, probe_limit: int = 250,
    unresolved_isins: set[str] | None = None,
    cached_unsupported_results: dict[str, dict] | None = None,
) -> dict:
    """Check whether Upstox retains daily candles for historical ISINs absent
    from its current NSE_EQ BOD master. Only aggregate results are logged.
    """
    response = session.get(INSTRUMENTS_URL, timeout=TIMEOUT)
    response.raise_for_status()
    rows = json.loads(gzip.decompress(response.content).decode("utf-8"))
    current_isins = {
        str(row.get("isin") or "").strip().upper()
        for row in rows
        if isinstance(row, dict)
        and row.get("segment") == "NSE_EQ"
        and row.get("instrument_type") == "EQ"
    }
    historical = {}
    snapshot_dir = ROOT / "data" / "amfi_history"
    for snapshot_path in sorted(snapshot_dir.glob("*.json")):
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        for row in snapshot.get("rows", []):
            if str(row.get("category") or "") not in {"Small Cap", "Mid Cap"}:
                continue
            isin = str(row.get("isin") or "").strip().upper()
            if not (isin.startswith("INE") and len(isin) == 12) or isin in current_isins:
                continue
            symbol = str(row.get("nse_symbol") or "").strip().upper()
            # Later snapshots can contain the corrected/current NSE ticker for
            # a security whose oldest snapshot omitted it or used an older name.
            if symbol or isin not in historical:
                historical[isin] = symbol

    selection = select_probe_candidates(
        historical, current_isins, unresolved_isins, probe_limit
    )
    cached_source = cached_unsupported_results or {}
    cached_results = []
    candidates = []
    for isin, symbol in selection["candidates"]:
        prior = cached_source.get(isin)
        if (
            isinstance(prior, dict)
            and prior.get("status") == "http_400"
            and prior.get("provider_error_code") == "UDAPI100011"
        ):
            cached_results.append({
                "isin": isin,
                "symbol": symbol,
                "status": "http_400",
                "provider_error_code": "UDAPI100011",
                "cache_reused": True,
            })
        else:
            candidates.append((isin, symbol))
    from_date = "2024-11-12"
    results = list(cached_results)
    fresh_results = 0
    for isin, symbol in candidates:
        key = quote(f"NSE_EQ|{isin}", safe="")
        url = f"{BASE}/v3/historical-candle/{key}/days/1/{today}/{from_date}"
        time.sleep(1.05)
        try:
            fresh_results += 1
            status, payload = get_json(session, url, token)
            if status in (401, 403):
                raise RuntimeError("Upstox rejected the token during the unresolved historical ISIN sweep.")
            candles = payload.get("data", {}).get("candles", []) if payload else []
            if status == 200 and payload and payload.get("status") == "success" and isinstance(candles, list):
                dates = [str(row[0])[:10] for row in candles if isinstance(row, list) and row]
                results.append({
                    "isin": isin,
                    "symbol": symbol,
                    "status": "history_available" if dates else "empty_history",
                    "candles": len(candles),
                    "first_session": min(dates) if dates else None,
                    "latest_session": max(dates) if dates else None,
                })
            else:
                results.append({
                    "isin": isin,
                    "symbol": symbol,
                    "status": f"http_{status}",
                    "provider_error_code": extract_error_code(payload),
                })
        except requests.RequestException as exc:
            results.append({"isin": isin, "symbol": symbol, "status": type(exc).__name__})
    available = [row for row in results if row["status"] == "history_available"]
    status_counts = {}
    error_code_counts = {}
    for row in results:
        status_counts[row["status"]] = status_counts.get(row["status"], 0) + 1
        code = row.get("provider_error_code")
        if code:
            error_code_counts[code] = error_code_counts.get(code, 0) + 1
    return {
        "candidate_isins": selection["candidate_isins"],
        "probe_limit": probe_limit,
        "probes": len(results),
        "probed_candidates": len(results),
        "api_requests": fresh_results,
        "cached_results_reused": len(cached_results),
        "unprobed_candidates": max(0, selection["candidate_isins"] - len(results)),
        "targeted_unresolved_isins": selection["targeted_unresolved_isins"],
        "unresolved_isins_without_probeable_symbol": selection["unresolved_isins_without_probeable_symbol"],
        "unresolved_isins_now_in_current_master": selection["unresolved_isins_now_in_current_master"],
        "status_counts": status_counts,
        "provider_error_code_counts": error_code_counts,
        "history_available": len(available),
        "empty_history": sum(row["status"] == "empty_history" for row in results),
        "rejected_or_failed": len(results) - len(available) - sum(row["status"] == "empty_history" for row in results),
        "results": results,
        "token_value_exposed": False,
        "market_data_values_exposed": False,
    }


def should_run_standalone_historical_probe(environ: dict | None = None) -> bool:
    """The private corpus workflow owns the targeted unresolved-ISIN sweep.

    Keep the legacy standalone sweep opt-in so the auth-health workflow does not
    compete with the production pre-ingestion diagnostic for provider quota.
    """
    source = os.environ if environ is None else environ
    return str(source.get("ATHENA_RUN_HISTORICAL_ISIN_PROBE", "")).strip().lower() in {
        "1", "true", "yes", "on"
    }


def parse_action_date(value: object):
    if not value:
        return None
    from datetime import date
    raw = str(value).strip()
    for fmt in ("%d %b %Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def audit_reference_action_history(action_rows: list[dict]) -> dict:
    """Probe a known pre-2025 NSE corporate action without logging raw payloads.

    NSE's official security page lists Reliance's 1:1 bonus with ex-date
    2024-10-28. If Upstox omits it, its current corporate-action response is
    not a complete historical adjustment source for the 2024-11 training start.
    """
    dates = []
    known_bonus_present = False
    for row in action_rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip().lower()
        expiry = parse_action_date(row.get("expiry_date"))
        detail_dates = []
        for item in row.get("event_details") or []:
            label = str(item.get("name") or "").strip().lower()
            if "ex" in label and "date" in label:
                parsed = parse_action_date(item.get("value"))
                if parsed:
                    detail_dates.append(parsed)
        event_date = detail_dates[0] if detail_dates else expiry
        if event_date:
            dates.append(event_date)
        ratio = str(row.get("ratio") or "").strip()
        if "bonus" in name and ratio == "1:1" and event_date and event_date.isoformat() == "2024-10-28":
            known_bonus_present = True
    return {
        "reference_isin": "INE002A01018",
        "events_returned": len(action_rows),
        "earliest_event_date": min(dates).isoformat() if dates else None,
        "latest_event_date": max(dates).isoformat() if dates else None,
        "known_nse_2024_10_28_bonus_present": known_bonus_present,
        "known_historical_event_probe_passed": known_bonus_present,
        "full_historical_coverage_proven": False,
        "raw_event_payload_exposed": False,
    }


def main() -> int:
    token = os.environ.get("UPSTOX_ANALYTICS_TOKEN", "").strip()
    if not token:
        print(json.dumps({
            "status": "missing_secret",
            "secret_name": "UPSTOX_ANALYTICS_TOKEN",
            "token_value_exposed": False,
        }))
        return 2

    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    to_date = today.isoformat()
    from_date = (today - timedelta(days=30)).isoformat()
    session = requests.Session()

    # Main-board equity probe: an index-only success is not sufficient for Athena.
    isin = "INE002A01018"
    instrument_key = quote(f"NSE_EQ|{isin}", safe="")
    candle_url = (
        f"{BASE}/v3/historical-candle/{instrument_key}/days/1/"
        f"{to_date}/{from_date}"
    )
    try:
        candle_status, candle_payload = get_json(session, candle_url, token)
        if candle_status in (401, 403):
            print(json.dumps({
                "status": "rejected",
                "http_status": candle_status,
                "message": "Upstox rejected the configured token or its API permissions.",
                "token_value_exposed": False,
            }))
            return 4
        if candle_status != 200 or not candle_payload:
            print(json.dumps({
                "status": "historical_api_error",
                "http_status": candle_status,
                "token_value_exposed": False,
            }))
            return 5
        candles = candle_payload.get("data", {}).get("candles")
        if candle_payload.get("status") != "success" or not isinstance(candles, list):
            print(json.dumps({
                "status": "unexpected_historical_schema",
                "http_status": candle_status,
                "token_value_exposed": False,
            }))
            return 6

        actions_url = f"{BASE}/v2/fundamentals/{isin}/corporate-actions"
        actions_status, actions_payload = get_json(session, actions_url, token)
        if actions_status in (401, 403):
            print(json.dumps({
                "status": "historical_access_ok_corporate_actions_rejected",
                "historical_http_status": candle_status,
                "corporate_actions_http_status": actions_status,
                "token_value_exposed": False,
            }))
            return 7
        if actions_status != 200 or not actions_payload:
            print(json.dumps({
                "status": "corporate_actions_api_error",
                "historical_http_status": candle_status,
                "corporate_actions_http_status": actions_status,
                "token_value_exposed": False,
            }))
            return 8
        action_rows = actions_payload.get("data")
        if actions_payload.get("status") != "success" or not isinstance(action_rows, list):
            print(json.dumps({
                "status": "unexpected_corporate_actions_schema",
                "historical_http_status": candle_status,
                "corporate_actions_http_status": actions_status,
                "token_value_exposed": False,
            }))
            return 9

        quote_url = f"{BASE}/v3/market-quote/quotes?instrument_key={instrument_key}"
        quote_status, quote_payload = get_json(session, quote_url, token)
        if quote_status in (401, 403):
            print(json.dumps({
                "status": "historical_and_corporate_actions_ok_market_quotes_rejected",
                "market_quotes_http_status": quote_status,
                "token_value_exposed": False,
            }))
            return 12
        if quote_status != 200 or not quote_payload:
            print(json.dumps({
                "status": "market_quotes_api_error",
                "market_quotes_http_status": quote_status,
                "token_value_exposed": False,
            }))
            return 13
        quote_data = quote_payload.get("data")
        if quote_payload.get("status") != "success" or not isinstance(quote_data, dict):
            print(json.dumps({
                "status": "unexpected_market_quotes_schema",
                "market_quotes_http_status": quote_status,
                "token_value_exposed": False,
            }))
            return 14
        reference_quote = next((
            row for row in quote_data.values()
            if isinstance(row, dict) and row.get("instrument_token") == f"NSE_EQ|{isin}"
        ), None)
        if not reference_quote:
            print(json.dumps({
                "status": "market_quote_missing_reference_instrument",
                "market_quotes_http_status": quote_status,
                "token_value_exposed": False,
            }))
            return 15
        now_ist = datetime.now(ZoneInfo("Asia/Kolkata"))
        feed_time = None
        try:
            feed_time = datetime.fromisoformat(str(reference_quote.get("timestamp")))
        except ValueError:
            pass
        last_trade_time = None
        try:
            last_trade_ms = int(reference_quote.get("last_trade_time") or 0)
            if last_trade_ms > 0:
                last_trade_time = datetime.fromtimestamp(last_trade_ms / 1000, tz=ZoneInfo("Asia/Kolkata"))
        except (TypeError, ValueError, OSError):
            pass
        quote_age_seconds = max(0, (now_ist - feed_time.astimezone(ZoneInfo("Asia/Kolkata"))).total_seconds()) if feed_time else None
        last_trade_age_seconds = max(0, (now_ist - last_trade_time).total_seconds()) if last_trade_time else None
        depth = reference_quote.get("depth") or {}
        has_bid = any(
            isinstance(level, dict) and float(level.get("price") or 0) > 0 and int(level.get("quantity") or 0) > 0
            for level in depth.get("buy", [])
        )
        has_ask = any(
            isinstance(level, dict) and float(level.get("price") or 0) > 0 and int(level.get("quantity") or 0) > 0
            for level in depth.get("sell", [])
        )
        market_quote_audit = {
            "status": "available",
            "api": "Full Market Quotes V3",
            "http_status": quote_status,
            "reference_quote_found": True,
            "feed_timestamp_present": feed_time is not None,
            "last_trade_time_present": last_trade_time is not None,
            "previous_close_present": reference_quote.get("prev_close_price") is not None,
            "two_sided_top_of_book": has_bid and has_ask,
            "quote_age_seconds": round(quote_age_seconds, 1) if quote_age_seconds is not None else None,
            "last_trade_age_seconds": round(last_trade_age_seconds, 1) if last_trade_age_seconds is not None else None,
            "fresh_for_execution": bool(
                quote_age_seconds is not None and quote_age_seconds <= 120
                and last_trade_age_seconds is not None and last_trade_age_seconds <= 120
                and has_bid and has_ask
            ),
            "raw_prices_exposed": False,
        }

        action_history_audit = audit_reference_action_history(action_rows)

        # Confirm Render has deployed the private ingestion bridge and that its
        # Neon schema is reachable. This call sends no market data.
        app_url = os.environ.get(
            "ATHENA_APP_URL", "https://project-athena-dashboard.onrender.com"
        ).rstrip("/")
        private_response = session.get(
            app_url + "/api/internal/upstox/sync-state",
            headers={"Accept": "application/json", "Authorization": "Bearer " + token},
            timeout=TIMEOUT,
        )
        try:
            private_payload = private_response.json()
        except ValueError:
            private_payload = None
        if private_response.status_code != 200 or not isinstance(private_payload, dict):
            print(json.dumps({
                "status": "private_ingestion_bridge_unavailable",
                "private_http_status": private_response.status_code,
                "token_value_exposed": False,
            }))
            return 10
        if private_payload.get("status") != "connected" or not isinstance(private_payload.get("syncState"), dict):
            print(json.dumps({
                "status": "private_ingestion_store_not_ready",
                "private_http_status": private_response.status_code,
                "token_value_exposed": False,
            }))
            return 11
    except requests.RequestException as exc:
        print(json.dumps({
            "status": "network_error",
            "error_type": type(exc).__name__,
            "token_value_exposed": False,
        }))
        return 3

    today_for_probe = today.isoformat()
    if should_run_standalone_historical_probe():
        try:
            unmatched_probe = probe_unmatched_amfi_isins(
                session, token, today_for_probe
            )
        except (OSError, ValueError, requests.RequestException) as exc:
            unmatched_probe = {
                "status": "probe_failed",
                "error_type": type(exc).__name__,
                "token_value_exposed": False,
            }
    else:
        unmatched_probe = {
            "status": "delegated_to_private_corpus_workflow",
            "reason": "The targeted unresolved-ISIN sweep runs before private ingestion.",
            "token_value_exposed": False,
        }

    print(json.dumps({
        "status": "authenticated",
        "provider": "Upstox",
        "historical_api": {
            "status": "available",
            "api": "Historical Candle V3",
            "http_status": candle_status,
            "instrument": f"NSE_EQ|{isin}",
            "window": {"from": from_date, "to": to_date},
            "candles_returned": len(candles),
        },
        "corporate_actions_api": {
            "status": "available",
            "api": "Corporate Actions",
            "http_status": actions_status,
            "events_returned": len(action_rows),
            "historical_coverage_audit": action_history_audit,
        },
        "market_quotes_api": market_quote_audit,
        "private_athena_store": {
            "status": "connected",
            "http_status": private_response.status_code,
            "database_status": private_payload.get("corpus", {}).get("status", "not_started"),
        },
        "historical_isin_probe": unmatched_probe,
        "token_value_exposed": False,
        "raw_market_data_exposed": False,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
