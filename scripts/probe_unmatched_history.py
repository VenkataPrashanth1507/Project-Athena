#!/usr/bin/env python3
"""NSE-only Upstox probe for unresolved PIT ISINs and post-corporate-action successors."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests

from check_upstox_auth import (
    probe_unmatched_amfi_isins,
    unresolved_isins_from_manifest,
)
from sync_upstox_private import (
    API_BASE,
    RateLimiter,
    UpstoxApiError,
    fetch_candles,
    latest_upstox_session,
    upstox_get,
)

ROOT = Path(__file__).resolve().parents[1]
APP_URL = os.environ.get("ATHENA_APP_URL", "https://project-athena-dashboard.onrender.com").rstrip("/")
TOKEN = os.environ.get("UPSTOX_ANALYTICS_TOKEN", "").strip()
OUT = ROOT / "build" / "athena-audit" / "historical_isin_probe.json"
TIMEOUT = (15, 90)
CACHE_TTL = timedelta(days=30)
PROBE_LIMIT = 1000


def fetch_private_sync_state(session: requests.Session, attempts: int = 15) -> dict:
    headers = {"Authorization": "Bearer " + TOKEN, "Accept": "application/json"}
    last_error = "private Upstox sync-state route did not respond"
    for attempt in range(attempts):
        try:
            response = session.get(
                APP_URL + "/api/internal/upstox/sync-state",
                headers=headers,
                timeout=TIMEOUT,
            )
            if response.status_code in {502, 503, 504}:
                last_error = "HTTP " + str(response.status_code)
            else:
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    raise RuntimeError("Private sync-state response is not a JSON object.")
                return payload
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_error = type(exc).__name__ + ": " + str(exc)[:120]
        if attempt + 1 < attempts:
            time.sleep(min(20, 3 + attempt * 2))
    raise RuntimeError("Private Athena API did not become ready: " + last_error)


def load_recent_conclusive_rejections(payload: dict, now: datetime) -> dict[str, dict]:
    if not isinstance(payload, dict) or payload.get("status") != "success":
        return {}
    try:
        generated = datetime.fromisoformat(str(payload.get("generated_at")))
        if generated.tzinfo is None:
            return {}
        age = now - generated.astimezone(now.tzinfo)
    except (TypeError, ValueError):
        return {}
    if age < timedelta(0) or age > CACHE_TTL:
        return {}
    cached = {}
    for row in payload.get("results", []):
        if not isinstance(row, dict):
            continue
        isin = str(row.get("isin") or "").strip().upper()
        if isin.startswith("INE") and len(isin) == 12 and row.get("status") == "http_400" and row.get("provider_error_code") == "UDAPI100011":
            cached[isin] = {"status": "http_400", "provider_error_code": "UDAPI100011"}
    return cached


def load_historical_symbols(unresolved: set[str]) -> dict[str, list[str]]:
    """Return every unique NSE ticker alias observed across PIT snapshots."""
    result: dict[str, list[str]] = {isin: [] for isin in unresolved}
    snapshot_dir = ROOT / "data" / "amfi_history"
    for path in sorted(snapshot_dir.glob("*.json")):
        if path.name == "manifest.json":
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        for row in payload.get("rows", []):
            isin = str(row.get("isin") or "").strip().upper()
            if isin not in result or str(row.get("category") or "") not in {"Small Cap", "Mid Cap"}:
                continue
            symbol = str(row.get("nse_symbol") or "").strip().upper()
            if symbol and symbol not in result[isin]:
                result[isin].append(symbol)
    return result


def valid_nse_eq(row: dict) -> bool:
    isin = str(row.get("isin") or "").strip().upper()
    key = str(row.get("instrument_key") or "").strip()
    symbol = str(row.get("trading_symbol") or "").strip().upper()
    return bool(
        isin.startswith("INE") and len(isin) == 12
        and row.get("segment") == "NSE_EQ"
        and row.get("exchange") == "NSE"
        and str(row.get("instrument_type") or "").strip().upper() == "EQ"
        and key == "NSE_EQ|" + isin
        and symbol
    )


def search_symbol_candidates(
    session: requests.Session,
    token: str,
    aliases: dict[str, list[str]],
    to_date: str,
) -> dict:
    limiter = RateLimiter(1.05)
    # A ticker is usable as an ISIN successor hint only when it belongs to one
    # historical ISIN in the PIT source. Ambiguous/reused tickers are held out.
    symbol_to_old_isins: dict[str, set[str]] = {}
    for old_isin, symbols in aliases.items():
        for symbol in symbols:
            symbol_to_old_isins.setdefault(symbol, set()).add(old_isin)

    search_errors = 0
    search_requests = 0
    matched_rows: dict[tuple[str, str], dict] = {}
    for symbol in sorted(symbol_to_old_isins):
        search_requests += 1
        try:
            url = (
                API_BASE + "/v2/instruments/search?query=" + quote(symbol, safe="")
                + "&exchanges=NSE&segments=EQ&page_number=1&records=30"
            )
            payload = upstox_get(session, url, token, limiter)
            for row in payload.get("data") or []:
                if not isinstance(row, dict) or not valid_nse_eq(row):
                    continue
                if str(row.get("trading_symbol") or "").strip().upper() != symbol:
                    continue
                for old_isin in symbol_to_old_isins[symbol]:
                    matched_rows[(old_isin, str(row["isin"]).strip().upper())] = {
                        "old_isin": old_isin,
                        "isin": str(row["isin"]).strip().upper(),
                        "old_symbol": symbol,
                        "trading_symbol": str(row["trading_symbol"]).strip().upper(),
                        "instrument_key": str(row["instrument_key"]).strip(),
                        "instrument_name": str(row.get("name") or row["trading_symbol"]),
                        "instrument_type": "EQ",
                        "segment": "NSE_EQ",
                        "exchange": "NSE",
                    }
        except UpstoxApiError as exc:
            if exc.status_code in (401, 403):
                raise
            search_errors += 1
        except Exception:
            search_errors += 1

    # Do not guess through reused symbols: a successor is only eligible when
    # the historical ticker mapped to exactly one old ISIN in all PIT snapshots.
    unique_candidates = []
    for (old_isin, current_isin), row in matched_rows.items():
        if len(symbol_to_old_isins.get(row["old_symbol"], set())) != 1:
            continue
        unique_candidates.append(row)

    history_available = []
    empty_history = []
    rejected = []
    for row in unique_candidates:
        try:
            candles = fetch_candles(
                session, token, row["instrument_key"],
                "2024-11-12", to_date, limiter,
            )
            dates = sorted(
                str(item[0])[:10] for item in candles
                if isinstance(item, list) and item and item[0]
            )
            result = {
                **row,
                "status": "history_available" if dates else "empty_history",
                "first_session": dates[0] if dates else None,
                "latest_session": dates[-1] if dates else None,
                "candle_count": len(candles),
            }
            (history_available if dates else empty_history).append(result)
        except UpstoxApiError as exc:
            rejected.append({
                **row,
                "status": "http_400" if exc.status_code == 400 else "provider_error",
                "provider_error_code": exc.api_error_code,
            })
        except Exception as exc:
            rejected.append({**row, "status": "probe_error", "error_type": type(exc).__name__})

    same_isin = [
        row for row in history_available
        if row["old_isin"] == row["isin"]
    ]
    successors = [
        row for row in history_available
        if row["old_isin"] != row["isin"]
    ]
    return {
        "status": "success",
        "search_requests": search_requests,
        "search_errors": search_errors,
        "instrument_matches": len(unique_candidates),
        "history_available": len(history_available),
        "same_isin_history_available": len(same_isin),
        "successor_history_available": len(successors),
        "empty_history": len(empty_history),
        "rejected_or_failed": len(rejected),
        "same_isin_fallbacks": same_isin,
        "successor_fallbacks": successors,
        "empty_history_candidates": empty_history,
        "rejected_candidates": rejected,
    }


def main() -> int:
    if not TOKEN:
        raise RuntimeError("UPSTOX_ANALYTICS_TOKEN is missing.")
    session = requests.Session()
    sync_state = fetch_private_sync_state(session)
    corpus = sync_state.get("corpus") or {}
    manifest = corpus.get("manifest") or {}
    unresolved = unresolved_isins_from_manifest(manifest)
    if not unresolved and str(corpus.get("status") or "") in {"partial", "incomplete"}:
        raise RuntimeError("Private corpus is partial but has no unresolved ISIN register.")

    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    today = now.date().isoformat()
    previous = {}
    if OUT.is_file():
        try:
            previous = json.loads(OUT.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            previous = {}
    cache = load_recent_conclusive_rejections(previous, now)
    direct = probe_unmatched_amfi_isins(
        session, TOKEN, today, probe_limit=PROBE_LIMIT,
        unresolved_isins=unresolved, cached_unsupported_results=cache,
    )
    if direct.get("unprobed_candidates", 0):
        raise RuntimeError("Direct NSE ISIN probe did not cover every candidate.")
    aliases = load_historical_symbols(unresolved)
    without_symbol = [isin for isin, symbols in aliases.items() if not symbols]
    if without_symbol:
        raise RuntimeError("Some unresolved ISINs have no NSE ticker alias in the PIT snapshots.")

    limiter = RateLimiter(1.05)
    to_date = latest_upstox_session(session, TOKEN, limiter, today)
    lookup = search_symbol_candidates(session, TOKEN, aliases, to_date)
    document = {
        "status": "success",
        "generated_at": now.isoformat(),
        "corpus_status": corpus.get("status"),
        "source_run_id": corpus.get("latestRunId") or corpus.get("latest_run_id"),
        "probe": {key: value for key, value in direct.items() if key != "results"},
        "results": direct.get("results", []),
        "nse_probe": {
            "instrument_search_matches": lookup["instrument_matches"],
            "search_errors": lookup["search_errors"],
            "history_available": lookup["same_isin_history_available"],
            "empty_history": lookup["empty_history"],
            "rejected_or_failed": lookup["rejected_or_failed"],
        },
        "nse_fallbacks": lookup["same_isin_fallbacks"],
        "symbol_probe": {
            "instrument_search_matches": lookup["instrument_matches"],
            "search_errors": lookup["search_errors"],
            "history_available": lookup["same_isin_history_available"],
            "empty_history": lookup["empty_history"],
            "rejected_or_failed": lookup["rejected_or_failed"],
        },
        "symbol_fallbacks": lookup["same_isin_fallbacks"],
        "successor_probe": {
            "search_requests": lookup["search_requests"],
            "search_errors": lookup["search_errors"],
            "instrument_matches": lookup["instrument_matches"],
            "history_available": lookup["successor_history_available"],
            "empty_history": len(lookup["empty_history_candidates"]),
            "rejected_or_failed": lookup["rejected_or_failed"],
            "unique_historical_symbols": sum(len(set(v)) for v in aliases.values()),
            "unresolved_isins": len(unresolved),
            "unresolved_isins_without_symbol": 0,
        },
        "successor_fallbacks": lookup["successor_fallbacks"],
        "empty_history_candidates": lookup["empty_history_candidates"],
        "rejected_candidates": lookup["rejected_candidates"],
        "bse_provider_used": False,
        "data_provider": "Upstox NSE_EQ only",
        "token_value_exposed": False,
        "market_data_values_exposed": False,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "success",
        "unresolved_isins": len(unresolved),
        "direct_isin_probes": direct.get("probes", 0),
        "direct_history_available": direct.get("history_available", 0),
        "historical_symbol_aliases": sum(len(set(v)) for v in aliases.values()),
        "symbol_search_requests": lookup["search_requests"],
        "symbol_search_errors": lookup["search_errors"],
        "nse_search_matches": lookup["instrument_matches"],
        "nse_same_isin_history_available": lookup["same_isin_history_available"],
        "nse_successor_history_available": lookup["successor_history_available"],
        "nse_empty_history": len(lookup["empty_history_candidates"]),
        "nse_rejected_or_failed": lookup["rejected_or_failed"],
        "bse_provider_used": False,
        "raw_market_data_committed_to_github": False,
        "token_value_exposed": False,
    }, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except UpstoxApiError as exc:
        print(json.dumps({
            "status": "upstox_api_failure",
            "http_status": exc.status_code,
            "error": str(exc),
            "token_value_exposed": False,
        }))
        raise SystemExit(1)
    except Exception as exc:
        print(json.dumps({
            "status": "probe_failed",
            "error_type": type(exc).__name__,
            "error": str(exc)[:300],
            "token_value_exposed": False,
        }))
        raise SystemExit(1)
