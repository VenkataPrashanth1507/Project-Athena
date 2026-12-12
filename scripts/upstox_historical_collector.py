#!/usr/bin/env python3
"""Private Upstox daily-candle and corporate-action bootstrap for Athena.

This collector deliberately does not train a model or adjust prices. It writes
source-attributed raw OHLCV and event data plus an audit manifest. A separate,
reviewed adjustment/panel builder must pass before the model gate can open.
"""
# Full-bootstrap launch marker: this comment is intentionally inert.
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
AMFI_DIR = ROOT / "data" / "amfi_history"
AMFI_MANIFEST = AMFI_DIR / "manifest.json"
UPSTOX_BASE = "https://api.upstox.com"
INSTRUMENT_MASTER_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
SUSPENDED_INSTRUMENT_MASTER_URL = "https://assets.upstox.com/market-quote/instruments/exchange/suspended-instrument.json.gz"
HISTORICAL_DOC = "https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/"
CORPORATE_ACTIONS_DOC = "https://upstox.com/developer/api-documentation/get-corporate-actions/"
INSTRUMENTS_DOC = "https://upstox.com/developer/api-documentation/instruments/"
INSTRUMENT_SEARCH_DOC = "https://upstox.com/developer/api-documentation/instrument-search/"
INSTRUMENT_SEARCH_ENDPOINT = f"{UPSTOX_BASE}/v2/instruments/search"
INSTRUMENT_SEARCH_EXCHANGES = "NSE,BSE"
ISIN_RE = re.compile(r"^INE[A-Z0-9]{9}$")
OHLC_COLUMNS = [
    "isin", "instrument_key", "instrument_key_source", "amfi_symbol_latest", "series", "date", "source_timestamp",
    "open", "high", "low", "close", "volume", "open_interest",
]
MEMBERSHIP_COLUMNS = [
    "snapshot_id", "isin", "nse_symbol", "category", "amfi_printed_rank",
    "valid_from", "valid_to", "data_as_of",
]


class UpstoxRequestError(RuntimeError):
    pass


class RateLimiter:
    """Conservative 1.1-second spacing: respects the 2,000/30-minute cap."""
    def __init__(self, min_interval: float = 1.1, clock=time.monotonic, sleeper=time.sleep):
        self.min_interval = min_interval
        self.clock = clock
        self.sleeper = sleeper
        self.last_request: float | None = None

    def wait(self) -> None:
        now = self.clock()
        if self.last_request is not None:
            delay = self.min_interval - (now - self.last_request)
            if delay > 0:
                self.sleeper(delay)
        self.last_request = self.clock()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_date(value: str, label: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be YYYY-MM-DD") from exc


def calculate_collection_coverage_metrics(
    candle_success: int,
    selected_isins: int,
    nse_candle_targets: int,
) -> dict[str, float | None]:
    """Keep full selected-universe coverage separate from resolved-key coverage."""
    values = (candle_success, selected_isins, nse_candle_targets)
    if any(not isinstance(value, int) or isinstance(value, bool) or value < 0 for value in values):
        raise ValueError("Candle coverage counts must be non-negative integers")
    if selected_isins == 0:
        raise ValueError("Cannot calculate collection coverage for an empty selected universe")
    if nse_candle_targets > selected_isins:
        raise ValueError("Resolved NSE candle targets cannot exceed selected ISINs")
    if candle_success > nse_candle_targets:
        raise ValueError("Successful candle responses cannot exceed resolved NSE targets")

    return {
        "candle_coverage_pct": round(100.0 * candle_success / selected_isins, 3),
        "resolved_nse_candle_coverage_pct": (
            round(100.0 * candle_success / nse_candle_targets, 3)
            if nse_candle_targets else None
        ),
    }


def validate_range(from_date: str, to_date: str) -> tuple[date, date]:
    start = parse_date(from_date, "from_date")
    end = parse_date(to_date, "to_date")
    if start > end:
        raise ValueError("from_date must not be after to_date")
    if (end - start).days > 3653:
        raise ValueError("Upstox daily-candle range must not exceed approximately one decade")
    return start, end


def load_amfi_universe(root: Path = ROOT) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Load the archived AMFI PIT snapshots; keep all classes for explicit exclusion."""
    manifest_path = root / "data" / "amfi_history" / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError("Verified AMFI half-year manifest is missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    snapshots = manifest.get("snapshots")
    if not isinstance(snapshots, list) or not snapshots:
        raise ValueError("AMFI manifest contains no snapshots")

    members: list[dict[str, Any]] = []
    latest_symbol_by_isin: dict[str, str | None] = {}
    latest_snapshot_by_isin: dict[str, str] = {}
    nse_symbol_ever_by_isin: set[str] = set()
    latest_nse_symbol_snapshot_by_isin: dict[str, str] = {}
    latest_nse_symbol_by_isin: dict[str, str] = {}
    eligible_isins: set[str] = set()
    for item in snapshots:
        sid = str(item.get("snapshot_id", "")).strip()
        if not re.fullmatch(r"\d{4}H[12]", sid):
            raise ValueError(f"Invalid AMFI snapshot id: {sid!r}")
        path = manifest_path.parent / f"{sid}.json"
        if not path.is_file():
            raise FileNotFoundError(f"AMFI normalized snapshot missing: {sid}")
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("snapshot_id") != sid:
            raise ValueError(f"AMFI snapshot identity mismatch: {sid}")
        if payload.get("sha256") != item.get("sha256"):
            raise ValueError(f"AMFI source SHA mismatch: {sid}")
        valid_from = parse_date(str(item.get("valid_from_conservative")), "valid_from_conservative")
        valid_to = parse_date(str(item.get("valid_to")), "valid_to")
        if valid_from > valid_to:
            raise ValueError(f"Invalid AMFI validity window: {sid}")
        seen: dict[str, str] = {}
        for row in payload.get("rows", []):
            isin = str(row.get("isin", "")).strip().upper()
            category = str(row.get("category", "")).strip()
            if not ISIN_RE.fullmatch(isin):
                raise ValueError(f"Invalid ISIN in AMFI snapshot {sid}: {isin!r}")
            if category not in {"Large Cap", "Mid Cap", "Small Cap"}:
                raise ValueError(f"Unexpected AMFI category in {sid}: {category!r}")
            if isin in seen and seen[isin] != category:
                raise ValueError(f"Conflicting category for {isin} in {sid}")
            seen[isin] = category
            symbol = str(row.get("nse_symbol") or "").strip().upper() or None
            members.append({
                "snapshot_id": sid,
                "isin": isin,
                "nse_symbol": symbol,
                "category": category,
                "amfi_printed_rank": row.get("amfi_printed_rank"),
                "valid_from": valid_from.isoformat(),
                "valid_to": valid_to.isoformat(),
                "data_as_of": str(item.get("data_as_of")),
            })
            previous_snapshot = latest_snapshot_by_isin.get(isin)
            if previous_snapshot is None or sid >= previous_snapshot:
                latest_snapshot_by_isin[isin] = sid
                latest_symbol_by_isin[isin] = symbol
            if category in {"Small Cap", "Mid Cap"}:
                eligible_isins.add(isin)
            if symbol:
                nse_symbol_ever_by_isin.add(isin)
                previous_nse_symbol_snapshot = latest_nse_symbol_snapshot_by_isin.get(isin)
                if previous_nse_symbol_snapshot is None or sid >= previous_nse_symbol_snapshot:
                    latest_nse_symbol_snapshot_by_isin[isin] = sid
                    latest_nse_symbol_by_isin[isin] = symbol

    by_isin = {
        isin: latest_symbol_by_isin.get(isin)
        for isin in sorted(eligible_isins)
    }
    universe = [
        {
            "isin": isin,
            "amfi_symbol_latest": by_isin[isin],
            "latest_snapshot_id": latest_snapshot_by_isin.get(isin),
            "nse_symbol_ever_observed": isin in nse_symbol_ever_by_isin,
            "nse_symbol_last_seen_snapshot_id": latest_nse_symbol_snapshot_by_isin.get(isin),
            "nse_symbol_last_seen": latest_nse_symbol_by_isin.get(isin),
        }
        for isin in sorted(eligible_isins)
    ]
    return universe, members, {
        "snapshot_count": len(snapshots),
        "snapshot_ids": [str(item["snapshot_id"]) for item in snapshots],
        "eligible_unique_isins": len(universe),
        "eligible_isins_with_nse_symbol_history": sum(1 for isin in eligible_isins if isin in nse_symbol_ever_by_isin),
        "eligible_isins_without_nse_symbol_history": sum(1 for isin in eligible_isins if isin not in nse_symbol_ever_by_isin),
        "membership_rows": len(members),
        "classification_source": manifest.get("source"),
        "classification_policy": manifest.get("policy"),
    }


def load_nse_equity_instrument_master(
    session: requests.Session,
    timeout: int = 60,
) -> tuple[dict[str, dict[str, str]], str, int]:
    response = session.get(INSTRUMENT_MASTER_URL, timeout=timeout)
    response.raise_for_status()
    compressed = response.content
    try:
        decoded = gzip.decompress(compressed)
    except OSError as exc:
        raise ValueError("Upstox NSE BOD instrument master is not valid gzip") from exc
    try:
        items = json.loads(decoded)
    except json.JSONDecodeError as exc:
        raise ValueError("Upstox NSE BOD instrument master is not valid JSON") from exc
    if not isinstance(items, list) or not items:
        raise ValueError("Upstox NSE BOD instrument master is empty or has an invalid schema")

    by_isin: dict[str, dict[str, str]] = {}
    ambiguous: set[str] = set()
    for row in items:
        if not isinstance(row, dict):
            continue
        # NSE cash-equity series are broader than the "EQ" trading series
        # (e.g. BE/BZ). The segment + provider-issued key identify cash equity;
        # do not discard those securities just because their series differs.
        if row.get("segment") != "NSE_EQ":
            continue
        isin = str(row.get("isin") or "").strip().upper()
        key = str(row.get("instrument_key") or "").strip()
        if not ISIN_RE.fullmatch(isin) or not key.startswith("NSE_EQ|"):
            continue
        instrument_type = str(row.get("instrument_type") or "").strip().upper()
        if not instrument_type:
            raise ValueError(
                f"Upstox NSE BOD instrument is missing instrument_type for ISIN {isin}"
            )
        entry = {
            "instrument_key": key,
            "trading_symbol": str(row.get("trading_symbol") or "").strip().upper(),
            "name": str(row.get("name") or "").strip(),
            # Preserve the actual NSE trading series. The downstream adjusted
            # panel deliberately admits EQ only and excludes BE/BZ/other series.
            "instrument_type": instrument_type,
        }
        if isin in by_isin and by_isin[isin]["instrument_key"] != key:
            ambiguous.add(isin)
        else:
            by_isin[isin] = entry
    for isin in ambiguous:
        by_isin.pop(isin, None)
    return by_isin, sha256(compressed), len(ambiguous)


def load_upstox_suspended_nse_equity_instrument_master(
    session: requests.Session,
    timeout: int = 60,
) -> tuple[dict[str, dict[str, str]], str, int]:
    """Load Upstox's non-tradeable suspended list for historical key resolution only."""
    response = session.get(SUSPENDED_INSTRUMENT_MASTER_URL, timeout=timeout)
    response.raise_for_status()
    compressed = response.content
    try:
        decoded = gzip.decompress(compressed)
    except OSError as exc:
        raise ValueError("Upstox suspended instrument master is not valid gzip") from exc
    try:
        items = json.loads(decoded)
    except json.JSONDecodeError as exc:
        raise ValueError("Upstox suspended instrument master is not valid JSON") from exc
    if not isinstance(items, list):
        raise ValueError("Upstox suspended instrument master has an invalid schema")

    by_isin: dict[str, dict[str, str]] = {}
    ambiguous: set[str] = set()
    for row in items:
        if not isinstance(row, dict):
            continue
        if row.get("exchange") != "NSE" or row.get("segment") != "NSE_EQ":
            continue
        isin = str(row.get("isin") or "").strip().upper()
        key = str(row.get("instrument_key") or "").strip()
        if not ISIN_RE.fullmatch(isin) or not key.startswith("NSE_EQ|") or key == "NSE_EQ|":
            continue
        entry = {
            "instrument_key": key,
            "trading_symbol": str(row.get("trading_symbol") or "").strip().upper(),
            "name": str(row.get("name") or "").strip(),
            "instrument_type": str(row.get("instrument_type") or "").strip().upper(),
        }
        if isin in by_isin and by_isin[isin]["instrument_key"] != key:
            ambiguous.add(isin)
        else:
            by_isin[isin] = entry
    for isin in ambiguous:
        by_isin.pop(isin, None)
    return by_isin, sha256(compressed), len(ambiguous)


def choose_nse_instrument_key(
    isin: str,
    current_master: dict[str, dict[str, str]],
    suspended_master: dict[str, dict[str, str]],
) -> tuple[str | None, str | None]:
    """Return only a BOD key for Upstox V3; suspended rows are audit-only identifiers."""
    current = current_master.get(isin)
    if current:
        return current["instrument_key"], "current_instrument_master"
    if isin in suspended_master:
        # Upstox exposes a suspended file, but V3 historical-candle rejects its
        # keys (UDAPI100011). Route their historical prices to the NSE archive.
        return None, "suspended_instrument_master_audit_only"
    return None, None


def select_instruments_for_collection(
    universe: list[dict[str, Any]],
    instruments: dict[str, dict[str, str]],
    max_instruments: int,
    include_unmapped_sample: bool = False,
) -> list[dict[str, Any]]:
    """Select an NSE-evidenced universe; unmapped smoke tests require a latest AMFI NSE symbol."""
    def has_nse_history(item: dict[str, Any]) -> bool:
        # Backward-compatible fallback for synthetic/older rows with only the latest symbol.
        return bool(item.get("nse_symbol_ever_observed", item.get("amfi_symbol_latest")))

    nse_candidates = [
        item for item in universe
        if item["isin"] in instruments or has_nse_history(item)
    ]
    if max_instruments == 0:
        return nse_candidates

    if include_unmapped_sample:
        # First test ISINs with an NSE symbol in the latest official AMFI snapshot.
        # If fewer than requested exist, fill from older AMFI snapshots that
        # provide historical NSE-symbol evidence (e.g. subsequently delisted).
        candidates = [item for item in nse_candidates if item["isin"] not in instruments]
        candidates.sort(
            key=lambda item: (
                bool(item.get("amfi_symbol_latest")),
                str(item.get("latest_snapshot_id") or "") if item.get("amfi_symbol_latest") else "",
                str(item.get("nse_symbol_last_seen_snapshot_id") or ""),
            ),
            reverse=True,
        )
    else:
        candidates = [item for item in nse_candidates if item["isin"] in instruments]
    if len(candidates) < max_instruments:
        label = "without" if include_unmapped_sample else "with"
        raise ValueError(
            f"Requested {max_instruments} sample ISINs {label} current Upstox NSE_EQ master mappings; "
            f"only {len(candidates)} are available"
        )
    return candidates[:max_instruments]


def request_upstox_json(
    session: requests.Session,
    url: str,
    token: str,
    limiter: RateLimiter,
    *,
    timeout: int = 30,
    max_retries: int = 5,
) -> tuple[dict[str, Any] | None, str | None]:
    """Return (payload, error_code); 401/403 and rate-limit exhaustion abort the run."""
    for attempt in range(max_retries):
        limiter.wait()
        try:
            response = session.get(
                url,
                headers={
                    "Accept": "application/json",
                    "Authorization": "Bearer " + token,
                },
                timeout=timeout,
            )
        except requests.RequestException as exc:
            if attempt + 1 >= max_retries:
                return None, "network_error:" + type(exc).__name__
            time.sleep(min(2 ** attempt, 30))
            continue

        if response.status_code in {401, 403}:
            raise UpstoxRequestError(
                f"Upstox authentication/permission failed (HTTP {response.status_code}); verify the Analytics Token and endpoint access"
            )
        if response.status_code == 429:
            if attempt + 1 >= max_retries:
                raise UpstoxRequestError("Upstox rate limit remained active after retries; run stopped to protect the API quota")
            retry_after = response.headers.get("Retry-After")
            try:
                delay = max(float(retry_after), 1.0) if retry_after else min(30 * (attempt + 1), 180)
            except ValueError:
                delay = min(30 * (attempt + 1), 180)
            time.sleep(delay)
            continue
        if response.status_code == 404:
            return None, "not_found"
        if response.status_code >= 500:
            if attempt + 1 >= max_retries:
                return None, f"upstream_http_{response.status_code}"
            time.sleep(min(2 ** attempt, 30))
            continue
        if not response.ok:
            body = response.text[:220].replace("\n", " ")
            return None, f"http_{response.status_code}:{body}"
        try:
            payload = response.json()
        except ValueError:
            return None, "invalid_json"
        if not isinstance(payload, dict) or payload.get("status") != "success":
            message = payload.get("message") if isinstance(payload, dict) else "invalid response"
            return None, "provider_error:" + str(message)[:180]
        return payload, None
    return None, "retry_exhausted"


def parse_equity_instrument_search(
    payload: dict[str, Any],
    isin: str,
) -> tuple[dict[str, Any] | None, str | None]:
    """Resolve exact NSE equity first; classify BSE-only matches without mixing exchanges."""
    data = payload.get("data")
    if not isinstance(data, list):
        return None, "instrument_search_invalid_response_schema"

    expected_isin = str(isin).strip().upper()
    nse_matches: dict[str, dict[str, Any]] = {}
    bse_matches: dict[str, dict[str, Any]] = {}
    for row in data:
        if not isinstance(row, dict):
            continue
        if str(row.get("isin") or "").strip().upper() != expected_isin:
            continue
        exchange = str(row.get("exchange") or "").strip().upper()
        segment = str(row.get("segment") or "").strip().upper()
        key = str(row.get("instrument_key") or "").strip()
        if exchange == "NSE" and segment == "NSE_EQ":
            if key.startswith("NSE_EQ|") and key != "NSE_EQ|":
                nse_matches[key] = row
        elif exchange == "BSE" and segment == "BSE_EQ":
            if key.startswith("BSE_EQ|") and key != "BSE_EQ|":
                bse_matches[key] = row

    if len(nse_matches) > 1:
        return None, "instrument_search_ambiguous_exact_nse_equity_matches"
    if nse_matches:
        row = next(iter(nse_matches.values())).copy()
        row["resolved_exchange"] = "NSE"
        return row, None
    if bse_matches:
        row = next(iter(bse_matches.values())).copy()
        row["resolved_exchange"] = "BSE"
        row["bse_matching_instrument_count"] = len(bse_matches)
        return row, None
    return None, "instrument_search_no_exact_nse_or_bse_equity_match"


def _search_equity_query(
    session: requests.Session,
    query: str,
    exchanges: str,
    token: str,
    limiter: RateLimiter,
) -> tuple[dict[str, Any] | None, str | None]:
    params = {
        "query": query,
        "exchanges": exchanges,
        "segments": "EQ",
        "page_number": 1,
        "records": 30,
    }
    url = INSTRUMENT_SEARCH_ENDPOINT + "?" + urlencode(params)
    payload, error = request_upstox_json(session, url, token, limiter)
    if error:
        return None, "instrument_search_request:" + error
    return payload, None


def resolve_equity_instrument(
    session: requests.Session,
    isin: str,
    token: str,
    limiter: RateLimiter,
    nse_symbol: str | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Resolve by ISIN first, then verify the archived NSE symbol against the same ISIN."""
    payload, error = _search_equity_query(
        session, isin, INSTRUMENT_SEARCH_EXCHANGES, token, limiter
    )
    if error:
        isin_result, isin_error = None, error
    else:
        isin_result, isin_error = parse_equity_instrument_search(payload, isin)
        if isin_result and isin_result.get("resolved_exchange") == "NSE":
            isin_result["resolution_method"] = "exact_isin_search"
            return isin_result, None

    symbol = str(nse_symbol or "").strip().upper()
    if symbol:
        symbol_payload, symbol_error = _search_equity_query(
            session, symbol, "NSE", token, limiter
        )
        if not symbol_error:
            symbol_result, parse_error = parse_equity_instrument_search(symbol_payload, isin)
            if symbol_result and symbol_result.get("resolved_exchange") == "NSE":
                symbol_result["resolution_method"] = "exact_isin_verified_nse_symbol_search"
                return symbol_result, None
            if parse_error:
                symbol_error = parse_error
        if isin_result and isin_result.get("resolved_exchange") == "BSE":
            isin_result["resolution_method"] = "isin_search_bse_only_after_nse_symbol_fallback"
            return isin_result, None
        combined = symbol_error or isin_error or "instrument_search_no_exact_nse_equity_match"
        return None, combined

    if isin_result:
        isin_result["resolution_method"] = "exact_isin_search"
        return isin_result, None
    return None, isin_error or "instrument_search_no_exact_nse_or_bse_equity_match"


def parse_daily_candles(
    payload: dict[str, Any],
    *,
    isin: str,
    instrument_key: str,
    amfi_symbol_latest: str | None,
    from_date: str,
    to_date: str,
    instrument_key_source: str = "current_instrument_master",
    series: str | None = None,
) -> list[dict[str, Any]]:
    start, end = validate_range(from_date, to_date)
    candles = payload.get("data", {}).get("candles")
    if not isinstance(candles, list):
        raise ValueError("Historical candle response is missing data.candles")
    rows = []
    seen_dates: set[str] = set()
    for item in candles:
        if not isinstance(item, list) or len(item) < 6:
            raise ValueError("Historical candle row has fewer than six fields")
        timestamp = str(item[0])
        try:
            dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"Invalid candle timestamp: {timestamp!r}") from exc
        session_date = dt.date()
        if session_date < start or session_date > end:
            raise ValueError(f"Out-of-range candle returned for {isin}: {session_date}")
        if session_date.isoformat() in seen_dates:
            raise ValueError(f"Duplicate Upstox candle date for {isin}: {session_date}")
        seen_dates.add(session_date.isoformat())
        try:
            open_price, high, low, close = [float(x) for x in item[1:5]]
            volume = int(item[5])
            open_interest = int(item[6]) if len(item) > 6 and item[6] is not None else 0
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"Non-numeric OHLCV for {isin} on {session_date}") from exc
        if any(not pd.notna(v) for v in (open_price, high, low, close)):
            raise ValueError(f"Non-finite OHLC for {isin} on {session_date}")
        if min(open_price, high, low, close) <= 0:
            raise ValueError(f"Non-positive OHLC for {isin} on {session_date}")
        if low > min(open_price, close) or high < max(open_price, close) or low > high:
            raise ValueError(f"Impossible OHLC relationship for {isin} on {session_date}")
        if volume < 0 or open_interest < 0:
            raise ValueError(f"Negative volume/open interest for {isin} on {session_date}")
        rows.append({
            "isin": isin,
            "instrument_key": instrument_key,
            "instrument_key_source": instrument_key_source,
            "amfi_symbol_latest": amfi_symbol_latest,
            "series": None if series is None else str(series).strip().upper(),
            "date": session_date.isoformat(),
            "source_timestamp": timestamp,
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "open_interest": open_interest,
        })
    rows.sort(key=lambda row: row["date"])
    return rows


def parse_corporate_actions(payload: dict[str, Any], isin: str, retrieved_at: str) -> list[dict[str, Any]]:
    events = payload.get("data")
    if not isinstance(events, list):
        raise ValueError("Corporate-actions response is missing data array")
    parsed = []
    for event in events:
        if not isinstance(event, dict):
            raise ValueError("Corporate-actions event has invalid schema")
        parsed.append({
            "isin": isin,
            "retrieved_at": retrieved_at,
            "name": event.get("name"),
            "expiry_date": event.get("expiry_date"),
            "amount": event.get("amount"),
            "ratio": event.get("ratio"),
            "event_details": event.get("event_details") if isinstance(event.get("event_details"), list) else [],
        })
    return parsed


def write_candle_dataset(
    candles_df: pd.DataFrame,
    output_dir: Path,
    *,
    partitioned: bool,
) -> tuple[str | None, str | None, list[dict[str, Any]]]:
    """Write raw candles as bounded Parquet shards to stay below GitHub file limits."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    files: list[dict[str, Any]] = []
    if partitioned:
        if candles_df.empty:
            return None, None, files
        work = candles_df.copy()
        work["_year"] = pd.to_datetime(work["date"], errors="raise").dt.year
        for year, group in work.groupby("_year", sort=True):
            destination = output_dir / "candles" / f"year={int(year)}" / "part-000.parquet"
            destination.parent.mkdir(parents=True, exist_ok=True)
            payload = group.drop(columns=["_year"]).sort_values(["isin", "date"])
            payload.to_parquet(destination, index=False, compression="zstd")
            files.append({
                "path": str(destination.relative_to(output_dir)).replace("\\", "/"),
                "year": int(year),
                "rows": int(len(payload)),
                "sha256": sha256(destination.read_bytes()),
            })
        return None, None, files

    destination = output_dir / "candles.parquet"
    candles_df.to_parquet(destination, index=False, compression="zstd")
    digest = sha256(destination.read_bytes())
    files.append({
        "path": destination.name,
        "year": None,
        "rows": int(len(candles_df)),
        "sha256": digest,
    })
    return destination.name, digest, files


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def collect(
    *,
    token: str,
    from_date: str,
    to_date: str,
    output_dir: Path,
    max_instruments: int = 10,
    include_corporate_actions: bool = True,
    include_unmapped_sample: bool = False,
    root: Path = ROOT,
    session: requests.Session | None = None,
    limiter: RateLimiter | None = None,
) -> dict[str, Any]:
    validate_range(from_date, to_date)
    if not token or not token.strip():
        raise ValueError("UPSTOX_ANALYTICS_TOKEN is required; it must remain a server-side secret")
    if max_instruments < 0:
        raise ValueError("max_instruments must be zero (all instruments) or a positive sample size")

    session = session or requests.Session()
    session.headers.update({"User-Agent": "ProjectAthena/3.0 private historical research"})
    limiter = limiter or RateLimiter()

    universe, membership_rows, amfi_meta = load_amfi_universe(root)
    instruments, master_hash, ambiguous_master_isins = load_nse_equity_instrument_master(session)
    suspended_instruments: dict[str, dict[str, str]] = {}
    suspended_master_hash: str | None = None
    ambiguous_suspended_master_isins = 0
    suspended_master_error: str | None = None
    try:
        (
            suspended_instruments,
            suspended_master_hash,
            ambiguous_suspended_master_isins,
        ) = load_upstox_suspended_nse_equity_instrument_master(session)
    except Exception as exc:
        # Keep live BOD collection available if the supplemental suspended list
        # is unavailable; record the omission as an explicit data-quality blocker.
        suspended_master_error = type(exc).__name__ + ":" + str(exc)[:180]
    selected = select_instruments_for_collection(universe, instruments, max_instruments, include_unmapped_sample)
    nse_universe = [
        item for item in universe
        if item["isin"] in instruments or bool(item.get("nse_symbol_ever_observed"))
    ]
    non_nse_evidenced_count = len(universe) - len(nse_universe)
    started_at = datetime.now(timezone.utc).isoformat()
    candle_rows: list[dict[str, Any]] = []
    action_rows: list[dict[str, Any]] = []
    candle_errors: list[dict[str, str]] = []
    candle_api_errors: list[dict[str, str]] = []
    empty_candle_history_isins: list[str] = []
    action_errors: list[dict[str, str]] = []
    master_misses: list[str] = []
    instrument_search_attempts = 0
    suspended_instrument_matches = 0
    instrument_search_nse_matches = 0
    instrument_search_symbol_fallback_successes = 0
    instrument_search_bse_only: list[dict[str, str]] = []
    instrument_search_errors: list[dict[str, str]] = []
    candle_success = 0
    action_success = 0
    total = len(selected)

    for index, item in enumerate(selected, start=1):
        isin = item["isin"]
        key, key_source = choose_nse_instrument_key(
            isin, instruments, suspended_instruments
        )
        series = (
            instruments.get(isin, {}).get("instrument_type")
            if key_source == "current_instrument_master" else None
        )
        if isin not in instruments:
            master_misses.append(isin)
        if key_source == "suspended_instrument_master_audit_only":
            suspended_instrument_matches += 1
        if key is None:
            instrument_search_attempts += 1
            try:
                resolved, resolution_error = resolve_equity_instrument(
                    session, isin, token, limiter,
                    item.get("amfi_symbol_latest") or item.get("nse_symbol_last_seen"),
                )
            except UpstoxRequestError:
                raise
            except Exception as exc:
                resolved = None
                resolution_error = type(exc).__name__ + ":" + str(exc)[:180]

            if resolved and resolved.get("resolved_exchange") == "NSE":
                key = str(resolved["instrument_key"])
                series = resolved.get("instrument_type")
                if resolved.get("resolution_method") == "exact_isin_verified_nse_symbol_search":
                    key_source = "instrument_search_symbol_fallback"
                    instrument_search_symbol_fallback_successes += 1
                else:
                    key_source = "instrument_search_api"
                instrument_search_nse_matches += 1
            elif resolved and resolved.get("resolved_exchange") == "BSE":
                key = None
                key_source = "bse_only_historical_nse_candidate"
                bse_match = {
                    "isin": isin,
                    "trading_symbol": str(resolved.get("trading_symbol") or ""),
                    "instrument_key": str(resolved.get("instrument_key") or ""),
                    "nse_symbol_ever_observed": bool(item.get("nse_symbol_ever_observed")),
                    "reason": "Upstox returned only a BSE equity key for an ISIN with AMFI NSE-symbol history; historical NSE instrument continuity remains unresolved",
                }
                instrument_search_bse_only.append(bse_match)
                candle_errors.append({
                    "isin": isin,
                    "error": "historical_nse_candidate_resolved_bse_only_requires_nse_history_reconciliation",
                    "instrument_key_source": key_source,
                })
            else:
                key = None
                key_source = "instrument_search_unresolved"
                error_text = resolution_error or "instrument_search_unresolved"
                instrument_search_errors.append({"isin": isin, "error": error_text})
                candle_errors.append({
                    "isin": isin,
                    "error": error_text,
                    "instrument_key_source": key_source,
                })

        # Only request candles after an exact, provider-returned NSE equity key
        # has been established. A syntactically plausible key is not sufficient.
        if key:
            encoded_key = quote(key, safe="")
            url = f"{UPSTOX_BASE}/v3/historical-candle/{encoded_key}/days/1/{to_date}/{from_date}"
            try:
                payload, error = request_upstox_json(session, url, token, limiter)
                if error:
                    api_error = {"isin": isin, "error": error, "instrument_key_source": key_source}
                    candle_errors.append(api_error)
                    candle_api_errors.append(api_error)
                else:
                    parsed = parse_daily_candles(
                        payload, isin=isin, instrument_key=key,
                        amfi_symbol_latest=item["amfi_symbol_latest"],
                        from_date=from_date, to_date=to_date,
                        instrument_key_source=key_source,
                        series=series,
                    )
                    # A schema-valid empty candle array is not an API failure.
                    # It can mean the security had no trade in the requested
                    # session window (common in illiquid cash equities). Record
                    # it explicitly; malformed/missing candle arrays still raise
                    # from parse_daily_candles and remain hard errors.
                    if not parsed:
                        empty_candle_history_isins.append(isin)
                    else:
                        candle_rows.extend(parsed)
                    candle_success += 1
            except UpstoxRequestError:
                raise
            except Exception as exc:
                api_error = {"isin": isin, "error": type(exc).__name__ + ":" + str(exc)[:180], "instrument_key_source": key_source}
                candle_errors.append(api_error)
                candle_api_errors.append(api_error)

        if include_corporate_actions:
            action_url = f"{UPSTOX_BASE}/v2/fundamentals/{isin}/corporate-actions"
            try:
                payload, error = request_upstox_json(session, action_url, token, limiter)
                if error:
                    action_errors.append({"isin": isin, "error": error})
                else:
                    action_rows.extend(parse_corporate_actions(
                        payload, isin, datetime.now(timezone.utc).isoformat()
                    ))
                    action_success += 1
            except UpstoxRequestError:
                raise
            except Exception as exc:
                action_errors.append({"isin": isin, "error": type(exc).__name__ + ":" + str(exc)[:180]})

        if index == 1 or index % 100 == 0 or index == total:
            print(
                f"Upstox bootstrap progress: {index}/{total} ISINs; "
                f"candle responses={candle_success}; "
                f"suspended identifiers (audit-only)={suspended_instrument_matches}; "
                f"instrument-search NSE matches={instrument_search_nse_matches}; "
                f"symbol fallbacks={instrument_search_symbol_fallback_successes}; "
                f"BSE-only={len(instrument_search_bse_only)}; "
                f"search unresolved={len(instrument_search_errors)}; "
                f"corporate-action responses={action_success}; "
                f"failed candle requests={len(candle_errors)}; "
                f"failed action requests={len(action_errors)}",
                flush=True,
            )

    candles_df = pd.DataFrame(candle_rows, columns=OHLC_COLUMNS)
    if not candles_df.empty:
        candles_df = candles_df.sort_values(["isin", "date"]).drop_duplicates(["isin", "date"], keep="last")
    membership_df = pd.DataFrame(membership_rows, columns=MEMBERSHIP_COLUMNS)

    output_dir.mkdir(parents=True, exist_ok=True)
    membership_path = output_dir / "amfi_membership.parquet"
    membership_df.to_parquet(membership_path, index=False, compression="zstd")
    candles_file, candles_digest, candles_files = write_candle_dataset(
        candles_df, output_dir, partitioned=(max_instruments == 0)
    )

    actions_path = output_dir / "corporate_actions.json"
    atomic_write_json(actions_path, {
        "source": "Upstox Corporate Actions API",
        "documentation": CORPORATE_ACTIONS_DOC,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "events": action_rows,
        "request_success_count": action_success,
        "request_error_count": len(action_errors),
    })

    complete_universe = max_instruments == 0
    nse_candle_targets = (
        sum(1 for item in selected if item["isin"] in instruments)
        + instrument_search_nse_matches
    )
    candles_complete = candle_success == nse_candle_targets and not candle_api_errors
    actions_complete = include_corporate_actions and action_success == len(selected) and not action_errors
    coverage_metrics = calculate_collection_coverage_metrics(
        candle_success=candle_success,
        selected_isins=len(selected),
        nse_candle_targets=nse_candle_targets,
    )
    candle_coverage_pct = coverage_metrics["candle_coverage_pct"]
    resolved_nse_candle_coverage_pct = coverage_metrics["resolved_nse_candle_coverage_pct"]
    unresolved_selected_isins = sorted({
        item.get("isin") for item in (instrument_search_errors + instrument_search_bse_only)
        if item.get("isin")
    })
    if complete_universe and candles_complete and actions_complete:
        status = "complete" if not unresolved_selected_isins else "complete_with_exclusions"
    elif not complete_universe and not candle_api_errors and (not include_corporate_actions or not action_errors):
        status = "sample_only"
    else:
        status = "partial"
    training_blockers = []
    training_warnings = []
    if candle_api_errors:
        training_blockers.append("Upstox candle API returned errors for one or more resolved NSE instruments")
    if not actions_complete:
        training_blockers.append("Corporate-action responses are incomplete")
    if candle_coverage_pct < 90.0:
        training_blockers.append("Resolved Upstox candle coverage is below the 90% training threshold")
    if unresolved_selected_isins:
        training_warnings.append(
            f"{len(unresolved_selected_isins)} historical ISINs could not be resolved to a usable NSE instrument and are excluded"
        )
    manifest = {
        "schema_version": 1,
        "provider": "Upstox",
        "purpose": "Private-use historical research and future supervised training, subject to separate data-quality gates",
        "rights_mode": "private_personal_use_only",
        "training_started": False,
        "training_ready": False,
        "status": status,
        "candle_coverage_pct": candle_coverage_pct,
        "resolved_nse_candle_coverage_pct": resolved_nse_candle_coverage_pct,
        "candle_api_error_count": len(candle_api_errors),
        "unresolved_selected_isin_count": len(unresolved_selected_isins),
        "unresolved_selected_isins": unresolved_selected_isins,
        "training_blockers": training_blockers,
        "training_warnings": training_warnings,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "started_at": started_at,
        "from_date": from_date,
        "to_date": to_date,
        "candle_interval": "days/1",
        "historical_api_documentation": HISTORICAL_DOC,
        "corporate_actions_documentation": CORPORATE_ACTIONS_DOC,
        "instrument_master_documentation": INSTRUMENTS_DOC,
        "instrument_search_documentation": INSTRUMENT_SEARCH_DOC,
        "instrument_search_endpoint": INSTRUMENT_SEARCH_ENDPOINT,
        "instrument_search_exchanges": INSTRUMENT_SEARCH_EXCHANGES,
        "instrument_master_url": INSTRUMENT_MASTER_URL,
        "instrument_master_sha256": master_hash,
        "suspended_instrument_master_url": SUSPENDED_INSTRUMENT_MASTER_URL,
        "suspended_instrument_master_sha256": suspended_master_hash,
        "suspended_instrument_master_rows": len(suspended_instruments),
        "ambiguous_suspended_instrument_master_isins": ambiguous_suspended_master_isins,
        "suspended_instrument_master_error": suspended_master_error,
        "instrument_master_rows": len(instruments),
        "ambiguous_instrument_master_isins": ambiguous_master_isins,
        "amfi": amfi_meta,
        "eligible_unique_isins_in_full_amfi_union": len(universe),
        "eligible_nse_evidenced_isins": len(nse_universe),
        "eligible_without_amfi_nse_symbol_or_current_nse_master": non_nse_evidenced_count,
        "selected_isins": len(selected),
        "max_instruments_test_limit": max_instruments,
        "current_instrument_master_matches": sum(1 for item in selected if item["isin"] in instruments),
        "current_instrument_master_misses": master_misses,
        "selected_suspended_instrument_matches": suspended_instrument_matches,
        "instrument_search_attempts": instrument_search_attempts,
        "instrument_search_successes": instrument_search_nse_matches,
        "instrument_search_bse_only_current_matches": len(instrument_search_bse_only),
        "instrument_search_nse_unresolved_count": len(instrument_search_errors) + len(instrument_search_bse_only),
        "suspended_instrument_matches": suspended_instrument_matches,
        "instrument_search_nse_matches": instrument_search_nse_matches,
        "instrument_search_symbol_fallback_successes": instrument_search_symbol_fallback_successes,
        "instrument_search_bse_only_count": len(instrument_search_bse_only),
        "instrument_search_bse_only_isins": instrument_search_bse_only,
        "instrument_search_misses": len(instrument_search_errors),
        "instrument_search_errors": instrument_search_errors,
        "nse_candle_target_isins": nse_candle_targets,
        "eligible_universe_current_instrument_master_matches": sum(
            1 for item in nse_universe if item["isin"] in instruments
        ),
        "eligible_universe_suspended_master_matches": sum(
            1 for item in nse_universe
            if item["isin"] not in instruments and item["isin"] in suspended_instruments
        ),
        "eligible_universe_current_instrument_master_miss_count": sum(
            1 for item in nse_universe if item["isin"] not in instruments
        ),
        "eligible_universe_unmapped_isins_sample": [
            item["isin"] for item in nse_universe if item["isin"] not in instruments
        ][:100],
        "candle_request_success_isins": candle_success,
        "candle_error_count": len(candle_errors),
        "candle_errors": candle_errors,
        "empty_candle_history_count": len(empty_candle_history_isins),
        "empty_candle_history_isins": empty_candle_history_isins,
        "candle_rows": len(candles_df),
        "corporate_actions_requested": include_corporate_actions,
        "corporate_action_request_success_isins": action_success,
        "corporate_action_error_count": len(action_errors),
        "corporate_action_errors": action_errors,
        "corporate_action_event_rows": len(action_rows),
        "candles_file": candles_file,
        "candles_file_sha256": candles_digest,
        "candles_files": candles_files,
        "candles_file_count": len(candles_files),
        "amfi_membership_file": membership_path.name,
        "amfi_membership_file_sha256": sha256(membership_path.read_bytes()),
        "corporate_actions_file": actions_path.name,
        "corporate_actions_file_sha256": sha256(actions_path.read_bytes()),
        "training_limitations": [
            "No audited corporate-action adjustment factors or FWD1_ADJ labels have been built from the events.",
            "Historical inactive/delisted instrument coverage and ISIN/symbol continuity require explicit reconciliation.",
            "Upstox suspended-list keys are audit-only: standard V3 historical-candle requests reject them. Historical prices for these securities require the separate NSE exchange archive; they are not tradeability evidence.",
            *(
                ["Upstox suspended-instrument file could not be loaded; unresolved historical NSE keys may remain."]
                if suspended_master_error else []
            ),
            "AMFI membership includes BSE/MSEI-only securities; the NSE historical cohort is restricted to ISINs with an NSE symbol in at least one archived AMFI snapshot or an exact current NSE BOD instrument-master match.",
            "The current AMFI archive begins in 2024H1; earlier data is not point-in-time classified by this corpus.",
            "No Upstox historical-candle ingestion has yet passed an end-to-end completeness audit.",
            "No chronological walk-forward, locked-holdout or probability-calibration evaluation has been run on this corpus.",
        ],
        "note": "The Upstox dataset contains only ISINs resolved to current BOD or exact provider-returned NSE keys. Suspended-list matches are audit-only because standard V3 candle requests reject those keys. Alternative NSE-archive candles are stored separately with independent provenance and are not eligible for the Upstox-only training gate. This does not prove historical delisted-security completeness, price adjustment, model readiness, prediction accuracy or tradeability.",
    }
    atomic_write_json(output_dir / "manifest.json", manifest)
    print(json.dumps({
        "status": status,
        "selected_isins": len(selected),
        "candle_request_success_isins": candle_success,
        "candle_rows": len(candles_df),
        "corporate_action_request_success_isins": action_success,
        "corporate_action_event_rows": len(action_rows),
        "instrument_search_nse_matches": instrument_search_nse_matches,
        "instrument_search_bse_only_count": len(instrument_search_bse_only),
        "instrument_search_unresolved": len(instrument_search_errors),
        "nse_candle_target_isins": nse_candle_targets,
        "training_started": False,
        "training_ready": False,
        "manifest": str(output_dir / "manifest.json"),
    }, indent=2))
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-date", default="2024-11-12")
    parser.add_argument("--to-date", required=True)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "build" / "upstox-bootstrap")
    parser.add_argument("--max-instruments", type=int, default=10, help="10 for token smoke test; 0 for the full NSE-evidenced AMFI Small/Mid-cap ISIN cohort")
    parser.add_argument("--skip-corporate-actions", action="store_true")
    parser.add_argument("--include-unmapped-sample", action="store_true", help="Select recent unmapped ISINs with a current AMFI NSE symbol to validate Upstox NSE Instrument Search resolution")
    args = parser.parse_args()
    token = ("" + str(__import__("os").environ.get("UPSTOX_ANALYTICS_TOKEN", ""))).strip()
    if not token:
        print("UPSTOX_ANALYTICS_TOKEN is not configured; set it as a GitHub Actions secret. Do not paste it into logs or chat.", file=sys.stderr)
        return 2
    try:
        result = collect(
            token=token,
            from_date=args.from_date,
            to_date=args.to_date,
            output_dir=args.output_dir,
            max_instruments=args.max_instruments,
            include_corporate_actions=not args.skip_corporate_actions,
            include_unmapped_sample=args.include_unmapped_sample,
        )
    except Exception as exc:
        print(f"Upstox historical ingestion stopped: {type(exc).__name__}: {str(exc)[:240]}", file=sys.stderr)
        return 1
    return 0 if result["status"] in {"complete", "complete_with_exclusions", "sample_only"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
