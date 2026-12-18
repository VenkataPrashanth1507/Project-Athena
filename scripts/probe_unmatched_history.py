#!/usr/bin/env python3
"""Probe every currently unresolved PIT Small/Mid ISIN before private ingestion."""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timedelta
from urllib.parse import quote
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from check_upstox_auth import (
    unresolved_isins_from_manifest,
    probe_unmatched_amfi_isins,
)
from sync_upstox_private import (
    RateLimiter,
    UpstoxApiError,
    fetch_candles,
    latest_upstox_session,
    load_upstox_bse_instrument_master,
    load_suspended_bse_instrument_master,
    parse_bse_instrument_master_rows,
    upstox_get,
    API_BASE,
)

ROOT = Path(__file__).resolve().parents[1]
APP_URL = os.environ.get(
    "ATHENA_APP_URL", "https://project-athena-dashboard.onrender.com"
).rstrip("/")
TOKEN = os.environ.get("UPSTOX_ANALYTICS_TOKEN", "").strip()
OUT = ROOT / "build" / "athena-audit" / "historical_isin_probe.json"
TIMEOUT = (15, 90)
PROBE_LIMIT = 1000


CACHE_TTL = timedelta(days=30)


def load_recent_conclusive_rejections(
    payload: dict, now: datetime | None = None
) -> dict[str, dict]:
    """Reuse only recent definitive invalid-instrument-key results.

    A transient provider error, empty history, a positive history result, an
    invalid report or an expired cache is always probed again.
    """
    if not isinstance(payload, dict) or payload.get("status") != "success":
        return {}
    generated_at = payload.get("generated_at")
    try:
        checked = datetime.fromisoformat(str(generated_at))
    except (TypeError, ValueError):
        return {}
    if checked.tzinfo is None:
        return {}
    current = now or datetime.now(ZoneInfo("Asia/Kolkata"))
    age = current - checked.astimezone(current.tzinfo)
    if age < timedelta(0) or age > CACHE_TTL:
        return {}
    cached = {}
    for row in payload.get("results", []):
        if not isinstance(row, dict):
            continue
        isin = str(row.get("isin") or "").strip().upper()
        if (
            len(isin) == 12
            and isin.startswith("INE")
            and row.get("status") == "http_400"
            and row.get("provider_error_code") == "UDAPI100011"
        ):
            cached[isin] = {
                "status": "http_400",
                "provider_error_code": "UDAPI100011",
            }
    return cached


def fetch_private_sync_state(
    session: requests.Session,
    attempts: int = 15,
    sleep_fn=time.sleep,
) -> dict:
    """Wait through transient Render restarts before reading the private corpus state."""
    headers = {
        "Authorization": "Bearer " + TOKEN,
        "Accept": "application/json",
    }
    last_error = "The private Upstox sync-state route did not respond."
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
                    raise RuntimeError("The private Upstox sync-state response is not a JSON object.")
                return payload
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_error = type(exc).__name__ + ": " + str(exc)[:160]
        if attempt + 1 < attempts:
            sleep_fn(min(20, 3 + attempt * 2))
    raise RuntimeError(
        "The private Athena API did not become ready after "
        + str(attempts) + " attempts: " + last_error
    )


def main() -> int:
    try:
        if not TOKEN:
            raise RuntimeError("UPSTOX_ANALYTICS_TOKEN is missing.")
        session = requests.Session()
        payload = fetch_private_sync_state(session)
        corpus = payload.get("corpus") or {}
        manifest = corpus.get("manifest") or {}
        unresolved = unresolved_isins_from_manifest(manifest)
        corpus_status = str(corpus.get("status") or "")
        if corpus_status in {"partial", "incomplete"} and not unresolved:
            raise RuntimeError(
                "Private corpus is partial but its manifest has no unresolved ISIN lists."
            )

        now = datetime.now(ZoneInfo("Asia/Kolkata"))
        today = now.date().isoformat()
        previous_probe = {}
        if OUT.is_file():
            try:
                previous_probe = json.loads(OUT.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                previous_probe = {}
        cached_rejections = load_recent_conclusive_rejections(previous_probe, now)
        result = probe_unmatched_amfi_isins(
            session,
            TOKEN,
            today,
            probe_limit=PROBE_LIMIT,
            unresolved_isins=unresolved,
            cached_unsupported_results=cached_rejections,
        )
        if result.get("unprobed_candidates", 0) > 0:
            raise RuntimeError(
                "Historical ISIN probe limit left unresolved candidates unchecked."
            )
        if result.get("unresolved_isins_without_probeable_symbol", 0) > 0:
            raise RuntimeError(
                "Some unresolved ISINs have no current NSE symbol to construct a provider key."
            )

        source_run_id = corpus.get("latestRunId") or corpus.get("latest_run_id")
        cached_bse_summary = previous_probe.get("bse_probe") or {}
        cached_generated = previous_probe.get("generated_at")
        try:
            cached_bse_time = datetime.fromisoformat(str(cached_generated))
            cached_bse_age = now - cached_bse_time.astimezone(now.tzinfo)
        except (TypeError, ValueError):
            cached_bse_age = timedelta(days=999)
        cached_probe_isins = {
            str(row.get("isin") or "").strip().upper()
            for row in previous_probe.get("results", [])
            if isinstance(row, dict) and row.get("isin")
        }
        reuse_previous_full_probe = (
            previous_probe.get("status") == "success"
            and timedelta(0) <= cached_bse_age <= timedelta(days=1)
            and cached_probe_isins == set(unresolved)
            and isinstance(previous_probe.get("bse_fallbacks"), list)
            and isinstance(previous_probe.get("nse_fallbacks"), list)
            and isinstance(cached_bse_summary, dict)
            and isinstance(previous_probe.get("nse_probe"), dict)
        )
        reuse_bse_probe = reuse_previous_full_probe
        bse_limiter = RateLimiter(1.05)
        if reuse_bse_probe:
            bse_probe_summary = dict(cached_bse_summary)
            bse_fallbacks = list(previous_probe.get("bse_fallbacks") or [])
            bse_master_asof = bse_probe_summary.get("master_asof") or today
            bse_suspended_asof = bse_probe_summary.get("bse_suspended_master_asof") or today
            bse_master_matches = int(bse_probe_summary.get("bse_master_matches") or 0)
            bse_suspended_matches = int(bse_probe_summary.get("bse_suspended_master_matches") or 0)
            bse_search_matches = int(bse_probe_summary.get("bse_instrument_search_matches") or 0)
            bse_search_errors = int(bse_probe_summary.get("bse_instrument_search_errors") or 0)
            bse_history_available = int(bse_probe_summary.get("history_available") or 0)
            bse_empty_history = int(bse_probe_summary.get("empty_history") or 0)
            bse_rejected = int(bse_probe_summary.get("rejected_or_failed") or 0)
            bse_to_date = latest_upstox_session(session, TOKEN, bse_limiter, today)
        else:
            # The NSE ISIN key can be unrecognised even when the same issuer has
            # a valid BSE EQ listing in Upstox. Probe that exact BSE instrument key
            # before declaring the historical ISIN irretrievable.
            bse_master, bse_master_asof = load_upstox_bse_instrument_master(session)
            bse_suspended, bse_suspended_asof = load_suspended_bse_instrument_master(session)
            bse_instruments = dict(bse_master)
            bse_suspended_matches = 0
            for isin, instrument in bse_suspended.items():
                if isin not in bse_instruments:
                    bse_instruments[isin] = instrument
                    bse_suspended_matches += 1
            bse_limiter = RateLimiter(1.05)
            bse_search_matches = 0
            bse_search_errors = 0
            # Search by ISIN as a second independent Upstox lookup. The search
            # endpoint returns all exchange listings for the same security and can
            # surface a BSE series that is absent from the downloadable BOD file.
            for isin in unresolved:
                if isin in bse_instruments:
                    continue
                try:
                    search_url = (
                        API_BASE + "/v2/instruments/search?query=" + isin
                        + "&exchanges=BSE&segments=EQ&page_number=1&records=30"
                    )
                    search_payload = upstox_get(session, search_url, TOKEN, bse_limiter)
                    search_rows = search_payload.get("data") or []
                    if search_rows:
                        parsed = parse_bse_instrument_master_rows(search_rows, bse_master_asof)
                        if isin in parsed:
                            parsed[isin]["instrument_master_status"] = "bse_instrument_search_fallback"
                            bse_instruments[isin] = parsed[isin]
                            bse_search_matches += 1
                except UpstoxApiError:
                    bse_search_errors += 1
            bse_candidates = [
                (isin, bse_instruments[isin])
                for isin in unresolved
                if isin in bse_instruments
            ]
            bse_to_date = latest_upstox_session(session, TOKEN, bse_limiter, today)
            bse_fallbacks = []
            for isin, instrument in bse_candidates:
                try:
                    candles = fetch_candles(
                        session, TOKEN, instrument["instrument_key"],
                        "2024-11-12", bse_to_date, bse_limiter,
                    )
                    dates = sorted(
                        str(row[0])[:10] for row in candles
                        if isinstance(row, list) and row and row[0]
                    )
                    bse_fallbacks.append({
                        "isin": isin,
                        "instrument_key": instrument["instrument_key"],
                        "trading_symbol": instrument["trading_symbol"],
                        "instrument_name": instrument.get("instrument_name") or instrument["trading_symbol"],
                        "instrument_type": instrument.get("instrument_type") or "A",
                        "segment": "BSE_EQ",
                        "exchange": "BSE",
                        "source_master_asof": instrument.get("source_master_asof") or bse_master_asof,
                        "instrument_master_status": instrument.get("instrument_master_status") or "bse_bod_fallback",
                        "status": "history_available" if dates else "empty_history",
                        "first_session": dates[0] if dates else None,
                        "latest_session": dates[-1] if dates else None,
                        "candle_count": len(candles),
                    })
                except UpstoxApiError as exc:
                    bse_fallbacks.append({
                        "isin": isin,
                        "instrument_key": instrument["instrument_key"],
                        "status": "http_400" if exc.status_code == 400 else "provider_error",
                        "provider_error_code": exc.api_error_code,
                    })
                except Exception as exc:
                    bse_fallbacks.append({
                        "isin": isin,
                        "instrument_key": instrument["instrument_key"],
                        "status": "probe_error",
                        "error_type": type(exc).__name__,
                    })

            bse_history_available = sum(
                row["status"] == "history_available" for row in bse_fallbacks
            )
            bse_empty_history = sum(
                row["status"] == "empty_history" for row in bse_fallbacks
            )
            bse_rejected = sum(
                row["status"] in {"http_400", "provider_error", "probe_error"}
                for row in bse_fallbacks
            )

        bse_probe_summary = {
            "master_asof": bse_master_asof,
            "bse_master_matches": bse_master_matches,
            "bse_suspended_master_matches": bse_suspended_matches,
            "bse_suspended_master_asof": bse_suspended_asof,
            "bse_instrument_search_matches": bse_search_matches,
            "bse_instrument_search_errors": bse_search_errors,
            "history_available": bse_history_available,
            "empty_history": bse_empty_history,
            "rejected_or_failed": bse_rejected,
        }
        if reuse_previous_full_probe:
            nse_probe_summary = dict(previous_probe.get("nse_probe") or {})
            nse_fallbacks = list(previous_probe.get("nse_fallbacks") or [])
            nse_search_matches = int(nse_probe_summary.get("instrument_search_matches") or 0)
            nse_search_errors = int(nse_probe_summary.get("search_errors") or 0)
            nse_history_available = int(nse_probe_summary.get("history_available") or 0)
            nse_empty_history = int(nse_probe_summary.get("empty_history") or 0)
            nse_rejected_or_failed = int(nse_probe_summary.get("rejected_or_failed") or 0)
        else:
            # The NSE BOD and suspended files can lag the instrument-search index.
            # Search by ISIN and accept only an exact same-ISIN NSE EQ result.
            nse_known_unsupported = {
                str(row.get("isin") or "").strip().upper()
                for row in result.get("results", [])
                if isinstance(row, dict)
                and row.get("status") == "http_400"
                and row.get("provider_error_code") == "UDAPI100011"
            }
            nse_search_matches = 0
            nse_search_errors = 0
            nse_fallbacks = []
            for isin in unresolved:
                try:
                    search_url = (
                        API_BASE + "/v2/instruments/search?query=" + isin
                        + "&exchanges=NSE&segments=EQ&page_number=1&records=30"
                    )
                    search_payload = upstox_get(session, search_url, TOKEN, bse_limiter)
                    for row in search_payload.get("data") or []:
                        if (
                            not isinstance(row, dict)
                            or row.get("segment") != "NSE_EQ"
                            or row.get("exchange") != "NSE"
                            or row.get("instrument_type") != "EQ"
                            or str(row.get("isin") or "").strip().upper() != isin
                        ):
                            continue
                        key = str(row.get("instrument_key") or "").strip()
                        symbol = str(row.get("trading_symbol") or "").strip().upper()
                        if not key.startswith("NSE_EQ|") or not key.split("|", 1)[1] or not symbol:
                            continue
                        nse_search_matches += 1
                        if key == "NSE_EQ|" + isin and isin in nse_known_unsupported:
                            nse_fallbacks.append({
                                "isin": isin, "instrument_key": key, "trading_symbol": symbol,
                                "instrument_name": str(row.get("name") or symbol),
                                "instrument_type": "EQ", "segment": "NSE_EQ", "exchange": "NSE",
                                "source_master_asof": datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
                                "instrument_master_status": "nse_instrument_search_fallback",
                                "status": "known_unsupported_key",
                            })
                            continue
                        try:
                            candles = fetch_candles(
                                session, TOKEN, key, "2024-11-12", bse_to_date, bse_limiter,
                            )
                            dates = sorted(
                                str(candle[0])[:10] for candle in candles
                                if isinstance(candle, list) and candle and candle[0]
                            )
                            status = "history_available" if dates else "empty_history"
                            nse_fallbacks.append({
                                "isin": isin, "instrument_key": key, "trading_symbol": symbol,
                                "instrument_name": str(row.get("name") or symbol),
                                "instrument_type": "EQ", "segment": "NSE_EQ", "exchange": "NSE",
                                "source_master_asof": datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
                                "instrument_master_status": "nse_instrument_search_fallback",
                                "status": status,
                                "first_session": dates[0] if dates else None,
                                "latest_session": dates[-1] if dates else None,
                                "candle_count": len(candles),
                            })
                        except UpstoxApiError as exc:
                            nse_fallbacks.append({
                                "isin": isin, "instrument_key": key,
                                "status": "http_400" if exc.status_code == 400 else "provider_error",
                                "provider_error_code": exc.api_error_code,
                            })
                        except Exception as exc:
                            nse_fallbacks.append({
                                "isin": isin, "instrument_key": key,
                                "status": "probe_error", "error_type": type(exc).__name__,
                            })
                except UpstoxApiError:
                    nse_search_errors += 1
                except Exception:
                    nse_search_errors += 1

            nse_history_available = sum(row.get("status") == "history_available" for row in nse_fallbacks)
            nse_empty_history = sum(row.get("status") == "empty_history" for row in nse_fallbacks)
            nse_rejected_or_failed = sum(
                row.get("status") in {"http_400", "provider_error", "probe_error"}
                for row in nse_fallbacks
            )

        reuse_symbol_search = (
            reuse_previous_full_probe
            and isinstance(previous_probe.get("symbol_fallbacks"), list)
            and isinstance(previous_probe.get("symbol_probe"), dict)
        )
        if reuse_symbol_search:
            symbol_probe_summary = dict(previous_probe.get("symbol_probe") or {})
            symbol_fallbacks = list(previous_probe.get("symbol_fallbacks") or [])
            symbol_search_matches = int(symbol_probe_summary.get("instrument_search_matches") or 0)
            symbol_search_errors = int(symbol_probe_summary.get("search_errors") or 0)
            symbol_history_available = int(symbol_probe_summary.get("history_available") or 0)
            symbol_empty_history = int(symbol_probe_summary.get("empty_history") or 0)
            symbol_rejected_or_failed = int(symbol_probe_summary.get("rejected_or_failed") or 0)
        else:
            symbol_by_isin = {
                str(row.get("isin") or "").strip().upper(): str(row.get("symbol") or "").strip().upper()
                for row in result.get("results", [])
                if isinstance(row, dict) and row.get("isin") and row.get("symbol")
            }
            known_unsupported_keys = {
                "NSE_EQ|" + str(row.get("isin") or "").strip().upper()
                for row in result.get("results", [])
                if isinstance(row, dict) and row.get("status") == "http_400"
                and row.get("provider_error_code") == "UDAPI100011"
            }
            known_unsupported_keys.update(
                str(row.get("instrument_key") or "").strip()
                for row in bse_fallbacks
                if row.get("status") == "http_400" and row.get("provider_error_code") == "UDAPI100011"
            )
            symbol_search_matches = 0
            symbol_search_errors = 0
            symbol_fallbacks = []
            for isin in unresolved:
                symbol = symbol_by_isin.get(isin)
                if not symbol:
                    continue
                try:
                    search_url = (
                        API_BASE + "/v2/instruments/search?query=" + quote(symbol, safe="")
                        + "&exchanges=NSE,BSE&segments=EQ&page_number=1&records=30"
                    )
                    search_payload = upstox_get(session, search_url, TOKEN, bse_limiter)
                    candidates = []
                    for row in search_payload.get("data") or []:
                        if not isinstance(row, dict) or str(row.get("isin") or "").strip().upper() != isin:
                            continue
                        segment = str(row.get("segment") or "")
                        exchange = str(row.get("exchange") or "")
                        instrument_type = str(row.get("instrument_type") or "").strip().upper()
                        key = str(row.get("instrument_key") or "").strip()
                        trading_symbol = str(row.get("trading_symbol") or "").strip().upper()
                        valid_nse = segment == "NSE_EQ" and exchange == "NSE" and instrument_type == "EQ"
                        valid_bse = segment == "BSE_EQ" and exchange == "BSE" and 1 <= len(instrument_type) <= 3 and instrument_type.isalpha()
                        if not (valid_nse or valid_bse) or not key.startswith(segment + "|") or not key.split("|", 1)[1] or not trading_symbol:
                            continue
                        symbol_search_matches += 1
                        if key in known_unsupported_keys:
                            continue
                        candidates.append((row, segment, exchange, instrument_type, key, trading_symbol))
                    for row, segment, exchange, instrument_type, key, trading_symbol in candidates:
                        try:
                            candles = fetch_candles(
                                session, TOKEN, key, "2024-11-12", bse_to_date or today, bse_limiter,
                            )
                            dates = sorted(
                                str(candle[0])[:10] for candle in candles
                                if isinstance(candle, list) and candle and candle[0]
                            )
                            status = "history_available" if dates else "empty_history"
                            symbol_fallbacks.append({
                                "isin": isin,
                                "instrument_key": key,
                                "trading_symbol": trading_symbol,
                                "instrument_name": str(row.get("name") or trading_symbol),
                                "instrument_type": instrument_type,
                                "segment": segment,
                                "exchange": exchange,
                                "source_master_asof": today,
                                "instrument_master_status": "nse_symbol_search_fallback" if segment == "NSE_EQ" else "bse_symbol_search_fallback",
                                "status": status,
                                "first_session": dates[0] if dates else None,
                                "latest_session": dates[-1] if dates else None,
                                "candle_count": len(candles),
                            })
                            if status == "history_available":
                                break
                        except UpstoxApiError as exc:
                            symbol_fallbacks.append({
                                "isin": isin, "instrument_key": key,
                                "status": "http_400" if exc.status_code == 400 else "provider_error",
                                "provider_error_code": exc.api_error_code,
                            })
                        except Exception as exc:
                            symbol_fallbacks.append({
                                "isin": isin, "instrument_key": key,
                                "status": "probe_error", "error_type": type(exc).__name__,
                            })
                except UpstoxApiError:
                    symbol_search_errors += 1
                except Exception:
                    symbol_search_errors += 1
            symbol_history_available = sum(row.get("status") == "history_available" for row in symbol_fallbacks)
            symbol_empty_history = sum(row.get("status") == "empty_history" for row in symbol_fallbacks)
            symbol_rejected_or_failed = sum(
                row.get("status") in {"http_400", "provider_error", "probe_error"}
                for row in symbol_fallbacks
            )
        symbol_probe_summary = {
            "instrument_search_matches": symbol_search_matches,
            "search_errors": symbol_search_errors,
            "history_available": symbol_history_available,
            "empty_history": symbol_empty_history,
            "rejected_or_failed": symbol_rejected_or_failed,
        }

        document = {
            "status": "success",
            "generated_at": datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(),
            "corpus_status": corpus_status,
            "source_run_id": corpus.get("latestRunId") or corpus.get("latest_run_id"),
            "probe": {
                key: value for key, value in result.items() if key != "results"
            },
            "bse_probe": bse_probe_summary,
            "bse_fallbacks": bse_fallbacks,
            "nse_probe": nse_probe_summary,
            "nse_fallbacks": nse_fallbacks,
            "symbol_probe": symbol_probe_summary,
            "symbol_fallbacks": symbol_fallbacks,
            "results": result.get("results", []),
        }
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(document, indent=2), encoding="utf-8")
        print(json.dumps({
            "status": "success",
            "targeted_unresolved_isins": result.get("targeted_unresolved_isins"),
            "probeable_candidates": result.get("candidate_isins"),
            "probed_candidates": result.get("probed_candidates"),
            "unprobed_candidates": result.get("unprobed_candidates"),
            "history_available": result.get("history_available"),
            "empty_history": result.get("empty_history"),
            "rejected_or_failed": result.get("rejected_or_failed"),
            "provider_error_code_counts": result.get("provider_error_code_counts"),
            "api_requests": result.get("api_requests"),
            "cached_results_reused": result.get("cached_results_reused"),
            "unresolved_isins_now_in_current_master": result.get(
                "unresolved_isins_now_in_current_master"
            ),
            "unresolved_isins_without_probeable_symbol": result.get(
                "unresolved_isins_without_probeable_symbol"
            ),
            "bse_master_matches": bse_master_matches,
            "bse_suspended_master_matches": bse_suspended_matches,
            "bse_instrument_search_matches": bse_search_matches,
            "bse_instrument_search_errors": bse_search_errors,
            "bse_history_available": bse_history_available,
            "bse_empty_history": bse_empty_history,
            "bse_rejected_or_failed": bse_rejected,
            "nse_instrument_search_matches": nse_search_matches,
            "nse_instrument_search_errors": nse_search_errors,
            "nse_history_available": nse_history_available,
            "nse_empty_history": nse_empty_history,
            "nse_rejected_or_failed": nse_rejected_or_failed,
            "symbol_search_matches": symbol_search_matches,
            "symbol_search_errors": symbol_search_errors,
            "symbol_history_available": symbol_history_available,
            "symbol_empty_history": symbol_empty_history,
            "symbol_rejected_or_failed": symbol_rejected_or_failed,
            "bse_failure_status_counts": {
                status: sum(row.get("status") == status for row in bse_fallbacks)
                for status in sorted({str(row.get("status")) for row in bse_fallbacks})
            },
            "bse_provider_error_codes": {
                code: sum(row.get("provider_error_code") == code for row in bse_fallbacks)
                for code in sorted({str(row.get("provider_error_code")) for row in bse_fallbacks if row.get("provider_error_code")})
            },
        }, indent=2))
        return 0
    except Exception as exc:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        document = {
            "status": "probe_failed",
            "error_type": type(exc).__name__,
            "error_detail": str(exc)[:300],
            "results": [],
        }
        OUT.write_text(json.dumps(document, indent=2), encoding="utf-8")
        print(json.dumps({
            "status": "probe_failed",
            "error_type": type(exc).__name__,
            "error_detail": str(exc)[:300],
        }, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
