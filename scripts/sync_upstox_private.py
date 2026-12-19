#!/usr/bin/env python3
"""Fetch private Upstox NSE EQ history and corporate actions into Athena's Neon DB.

No Upstox market data, token, raw responses, or predictions are written to Git.
The only public workflow output is aggregate ingestion health.
"""
from __future__ import annotations

import gzip
import json
import os
import sys
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

ROOT = Path(__file__).resolve().parents[1]
API_BASE = "https://api.upstox.com"
INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
SUSPENDED_INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/suspended-instrument.json.gz"
DEFAULT_FROM_DATE = "2024-11-12"
BATCH_SIZE = 8
MIN_API_INTERVAL_SECONDS = 0.25  # 240 requests/minute, below Upstox's 500/min Standard API limit
MAX_RETRIES = 5

# ISINs independently probed against Historical Candle V3 on 2026-12-17.
PROBE_CONFIRMED_HISTORY_ISINS = frozenset(["INE005I01014","INE006Z01016","INE00RL01028","INE013801027","INE017W01010","INE022C01012","INE023M01027","INE02AR01019","INE033B01011","INE036A01016","INE03DD01011","INE03V001013","INE041025011","INE048C01025","INE060J01017","INE06H201014","INE06IR01021","INE071A01013","INE071E01023","INE083A01026","INE083D01012","INE089C01029","INE08KP01019","INE098201036","INE0A1101019","INE0CCU25019","INE0CG401037","INE0DSF01015","INE0FDU25010","INE0G1L01025","INE0IQ001011","INE0JSX01015","INE0NDH25011","INE0UH301010","INE0XAD01024","INE106I01010","INE112X01025","INE115S01010","INE120D01012","INE127B01011","INE139B01016","INE141D01018","INE142I01023","INE144D01012","INE152C01025","INE157H01023","INE159N01027","INE161G01027","INE170V01027","INE191I01012","INE195N01013","INE1BZC01019","INE1JAR25012","INE1SPP01016","INE203Y01012","INE210A01017","INE215B01022","INE217G01035","INE217K01011","INE229A01017","INE251C01025","INE251H01024","INE253B01015","INE258Y01016","INE262A01018","INE266Y01019","INE278R01034","INE285H01022","INE291W01037","INE2OVN25015","INE301A01014","INE319Z01021","INE320X01016","INE326B01035","INE330H01018","INE333I01044","INE338D01028","INE342A01018","INE343B01030","INE360C01024","INE361K01017","INE364Z01019","INE369I01014","INE376C01038","INE392A01021","INE395U01014","INE416A01051","INE416D01022","INE421A01028","INE431F01018","INE436A01026","INE440L01017","INE451L01014","INE452O01016","INE458B01036","INE472M01018","INE480M01011","INE482B01010","INE521J01018","INE523B01011","INE526G01021","INE533D01032","INE534A01028","INE542F01020","INE544H01014","INE553C01016","INE561H01026","INE566K01011","INE573K01025","INE573R01012","INE583L01014","INE583V01021","INE586X01012","INE587G01015","INE610B01024","INE610C01014","INE610E01010","INE615R01029","INE618N01022","INE619I01012","INE623B01027","INE626Z01029"])
TIMEOUT = (15, 60)


class UpstoxApiError(RuntimeError):
    def __init__(
        self, message: str, status_code: int | None = None,
        api_error_code: str | None = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.api_error_code = api_error_code


def extract_upstox_error_code(payload: Any) -> str | None:
    """Extract only a bounded provider error code; never persist provider messages."""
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


class RateLimiter:
    def __init__(self, interval: float):
        self.interval = interval
        self.last_request = 0.0

    def wait(self) -> None:
        now = time.monotonic()
        delay = self.interval - (now - self.last_request)
        if delay > 0:
            time.sleep(delay)
        self.last_request = time.monotonic()


def successor_history_covers_pit_membership(
    first_session: str,
    memberships: list[dict[str, str]],
    from_date: str,
    to_date: str,
) -> bool:
    """Require successor candles from the first PIT membership date in the corpus.

    Securities can enter the AMFI Small/Mid-cap research universe after the
    corpus start date. Requiring every successor to have candles from the
    global start incorrectly rejects a successor whose history fully predates
    that security's first in-universe session. This function still fails
    closed when a successor starts after any required membership begins.
    """
    try:
        observed_first = date.fromisoformat(str(first_session)[:10])
        corpus_start = date.fromisoformat(str(from_date))
        corpus_end = date.fromisoformat(str(to_date))
    except (TypeError, ValueError):
        return False
    required_starts: list[date] = []
    if not isinstance(memberships, list) or not memberships:
        return False
    for membership in memberships:
        if not isinstance(membership, dict):
            return False
        try:
            valid_from = date.fromisoformat(str(membership.get("valid_from") or "")[:10])
            valid_to = date.fromisoformat(str(membership.get("valid_to") or "")[:10])
        except ValueError:
            return False
        if valid_to < valid_from:
            return False
        # Only membership intervals that intersect the requested candle window
        # create a history requirement.
        if valid_to < corpus_start or valid_from > corpus_end:
            continue
        required_starts.append(max(valid_from, corpus_start))
    return bool(required_starts) and observed_first <= min(required_starts)


def history_coverage_is_complete(previous: dict[str, Any], from_date: str) -> bool:
    """Return true only when a full request from the desired start is evidenced.

    A latest candle alone is not proof of historical coverage. Prefer the
    explicit full-window marker; older rows can be recognized when their first
    stored session already reaches the configured start date.
    """
    requested_start = date.fromisoformat(from_date)
    for field in ("history_coverage_from", "first_session"):
        raw = previous.get(field)
        if not raw:
            continue
        try:
            observed = date.fromisoformat(str(raw)[:10])
        except ValueError:
            continue
        if observed <= requested_start:
            return True
    return False


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def confirmed_history_isins_from_probe(payload: dict[str, Any]) -> set[str]:
    """Return only positive per-ISIN Historical Candle V3 probe results."""
    if not isinstance(payload, dict) or payload.get("status") != "success":
        return set()
    results = payload.get("results")
    if not isinstance(results, list):
        return set()
    confirmed = set()
    for row in results:
        if not isinstance(row, dict) or row.get("status") != "history_available":
            continue
        isin = str(row.get("isin") or "").strip().upper()
        if isin.startswith("INE") and len(isin) == 12:
            confirmed.add(isin)
    return confirmed


def retryable_history_isins_from_probe(payload: dict[str, Any]) -> set[str]:
    """Return confirmed history and inconclusive failures that must be retried.

    Only an explicit HTTP 400 plus Upstox UDAPI100011 remains conclusive.
    Timeouts, rate limits, empty responses and other codes override stale
    permanent-failure manifest entries and get a real ingestion retry.
    """
    if not isinstance(payload, dict) or payload.get("status") != "success":
        return set()
    results = payload.get("results")
    if not isinstance(results, list):
        return set()
    retryable = set()
    for row in results:
        if not isinstance(row, dict):
            continue
        isin = str(row.get("isin") or "").strip().upper()
        if not (isin.startswith("INE") and len(isin) == 12):
            continue
        status = str(row.get("status") or "")
        code = str(row.get("provider_error_code") or "")
        conclusively_unsupported = status == "http_400" and code == "UDAPI100011"
        if not conclusively_unsupported:
            retryable.add(isin)
    return retryable


def load_probe_retryable_history_isins() -> set[str]:
    """Load private, same-run diagnostics written before the ingestion step."""
    path = ROOT / "build" / "athena-audit" / "historical_isin_probe.json"
    if not path.is_file():
        return set()
    try:
        return retryable_history_isins_from_probe(read_json(path))
    except (OSError, ValueError, TypeError):
        return set()


def is_known_unsupported_suspended(
    isin: str, code: str, suspended_source_previously_attempted: bool,
    retryable_history_isins: set[str] | None = None,
) -> bool:
    """Skip only truly repeatable suspended-key failures.

    A positive or inconclusive targeted probe overrides a stale UDAPI100011
    manifest entry, including for securities found in the suspended master.
    """
    normalized = str(isin or "").strip().upper()
    return bool(
        suspended_source_previously_attempted
        and str(code) == "UDAPI100011"
        and normalized not in PROBE_CONFIRMED_HISTORY_ISINS
        and normalized not in (retryable_history_isins or set())
    )


def load_pit_small_mid_universe() -> tuple[dict[str, list[dict[str, str]]], int]:
    manifest = read_json(ROOT / "data" / "amfi_history" / "manifest.json")
    membership: dict[str, list[dict[str, str]]] = {}
    seen_snapshots = 0
    for record in manifest.get("snapshots", []):
        snapshot_id = str(record.get("snapshot_id") or "")
        snapshot_path = ROOT / "data" / "amfi_history" / (snapshot_id + ".json")
        if not snapshot_path.is_file():
            raise RuntimeError(f"AMFI point-in-time snapshot is missing: {snapshot_id}")
        snapshot = read_json(snapshot_path)
        if snapshot.get("snapshot_id") != snapshot_id:
            raise RuntimeError(f"AMFI snapshot identity mismatch: {snapshot_id}")
        seen_snapshots += 1
        seen: set[str] = set()
        for row in snapshot.get("rows", []):
            isin = str(row.get("isin") or "").strip().upper()
            category = str(row.get("category") or "").strip()
            if category not in {"Small Cap", "Mid Cap"}:
                continue
            if not isin.startswith("INE") or len(isin) != 12:
                continue
            if isin in seen:
                raise RuntimeError(f"Duplicate ISIN in AMFI snapshot {snapshot_id}")
            seen.add(isin)
            membership.setdefault(isin, []).append({
                "snapshot_id": snapshot_id,
                "valid_from": str(snapshot.get("valid_from_conservative") or ""),
                "valid_to": str(snapshot.get("valid_to") or ""),
                "category": category,
                "nse_symbol": str(row.get("nse_symbol") or "").strip().upper(),
            })
    # The AMFI table includes securities with no NSE symbol as well as
    # NSE-listed securities. Athena's training universe is NSE-only, so keep
    # an ISIN only if at least one audited AMFI snapshot maps it to an NSE symbol.
    membership = {
        isin: records
        for isin, records in membership.items()
        if any(record.get("nse_symbol") for record in records)
    }
    if seen_snapshots < 2 or not membership:
        raise RuntimeError("Insufficient verified AMFI point-in-time NSE history.")
    return membership, seen_snapshots


def latest_upstox_session(
    session: requests.Session, token: str, limiter: RateLimiter, today: str
) -> str:
    # A liquid NSE EQ reference resolves the latest completed Upstox session,
    # including weekends and exchange holidays, without guessing a calendar date.
    reference = fetch_candles(
        session, token, "NSE_EQ|INE002A01018",
        (date.fromisoformat(today) - timedelta(days=14)).isoformat(),
        today, limiter,
    )
    dates = [str(row[0])[:10] for row in reference if isinstance(row, list) and row and row[0]]
    if not dates:
        raise RuntimeError("Upstox returned no reference candles to determine the latest completed session.")
    return max(dates)


def load_upstox_instrument_master(session: requests.Session) -> tuple[dict[str, dict[str, Any]], str]:
    response = session.get(INSTRUMENTS_URL, timeout=TIMEOUT)
    response.raise_for_status()
    try:
        raw = gzip.decompress(response.content)
        rows = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Upstox NSE instrument master is not valid gzip JSON.") from exc
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("Upstox NSE instrument master is empty or has an unexpected schema.")
    as_of = datetime.now(timezone.utc).date().isoformat()
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get("segment") != "NSE_EQ" or row.get("instrument_type") != "EQ":
            continue
        isin = str(row.get("isin") or "").strip().upper()
        key = str(row.get("instrument_key") or "").strip()
        symbol = str(row.get("trading_symbol") or "").strip().upper()
        if not isin.startswith("INE") or len(isin) != 12 or key != "NSE_EQ|" + isin or not symbol:
            continue
        result[isin] = {
            "isin": isin,
            "instrument_key": key,
            "trading_symbol": symbol,
            "instrument_name": str(row.get("name") or symbol),
            "segment": "NSE_EQ",
            "instrument_type": "EQ",
            "exchange": "NSE",
            "source_master_asof": as_of,
            "lot_size": row.get("lot_size"),
            "tick_size": row.get("tick_size"),
        }
    return result, as_of



def parse_suspended_instrument_master_rows(
    rows: list[Any], as_of: str
) -> dict[str, dict[str, Any]]:
    """Keep only exact NSE cash-equity EQ instruments from Upstox's suspended master.

    The suspended master also contains BSE listings, debt, funds and non-EQ
    trading series. Those records must never enter Athena's main-board EQ
    universe merely because they share an ISIN with an AMFI snapshot.
    """
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("Upstox suspended-instrument master is empty or has an unexpected schema.")
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        if (
            row.get("segment") != "NSE_EQ"
            or row.get("exchange") != "NSE"
            or row.get("instrument_type") != "EQ"
        ):
            continue
        isin = str(row.get("isin") or "").strip().upper()
        key = str(row.get("instrument_key") or "").strip()
        symbol = str(row.get("trading_symbol") or "").strip().upper()
        if (
            not isin.startswith("INE")
            or len(isin) != 12
            or key != "NSE_EQ|" + isin
            or not symbol
        ):
            continue
        result[isin] = {
            "isin": isin,
            "instrument_key": key,
            "trading_symbol": symbol,
            "instrument_name": str(row.get("name") or symbol),
            "segment": "NSE_EQ",
            "instrument_type": "EQ",
            "exchange": "NSE",
            "source_master_asof": as_of,
            "instrument_master_status": "suspended_upstox_master",
            "lot_size": row.get("lot_size"),
            "tick_size": row.get("tick_size"),
        }
    return result


def load_suspended_instrument_master(
    session: requests.Session,
) -> tuple[dict[str, dict[str, Any]], str]:
    response = session.get(SUSPENDED_INSTRUMENTS_URL, timeout=TIMEOUT)
    response.raise_for_status()
    try:
        raw = gzip.decompress(response.content)
        rows = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Upstox suspended-instrument master is not valid gzip JSON.") from exc
    as_of = datetime.now(timezone.utc).date().isoformat()
    return parse_suspended_instrument_master_rows(rows, as_of), as_of


def parse_api_response(response: requests.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise UpstoxApiError("Upstox returned a non-JSON response.", response.status_code) from exc
    if response.status_code in (401, 403):
        raise UpstoxApiError("Upstox rejected the Analytics Token.", response.status_code)
    if response.status_code == 429:
        raise UpstoxApiError("Upstox rate limit reached.", 429)
    if response.status_code >= 500:
        raise UpstoxApiError("Upstox server error.", response.status_code)
    if response.status_code >= 400:
        raise UpstoxApiError(
            "Upstox rejected an instrument or request.",
            response.status_code,
            extract_upstox_error_code(payload),
        )
    if not isinstance(payload, dict) or payload.get("status") != "success":
        raise UpstoxApiError("Upstox response did not pass its success/schema check.", response.status_code)
    return payload


def upstox_get(
    session: requests.Session,
    url: str,
    token: str,
    limiter: RateLimiter,
) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(MAX_RETRIES):
        limiter.wait()
        try:
            response = session.get(
                url,
                headers={"Accept": "application/json", "Authorization": "Bearer " + token},
                timeout=TIMEOUT,
            )
            return parse_api_response(response)
        except UpstoxApiError as exc:
            last_error = exc
            if exc.status_code in (401, 403):
                raise
            if exc.status_code == 429:
                time.sleep(min(90, 30 * (attempt + 1)))
                continue
            if exc.status_code is not None and 400 <= exc.status_code < 500:
                raise
        except requests.RequestException as exc:
            last_error = exc
        time.sleep(min(30, 2 ** attempt))
    raise RuntimeError("Upstox request failed after retries: " + type(last_error).__name__)


def fetch_candles(
    session: requests.Session,
    token: str,
    instrument_key: str,
    from_date: str,
    to_date: str,
    limiter: RateLimiter,
) -> list[list[Any]]:
    key = quote(instrument_key, safe="")
    url = (
        f"{API_BASE}/v3/historical-candle/{key}/days/1/"
        f"{to_date}/{from_date}"
    )
    payload = upstox_get(session, url, token, limiter)
    rows = payload.get("data", {}).get("candles")
    if not isinstance(rows, list):
        raise UpstoxApiError("Historical Candle V3 returned an unexpected candle collection.")
    return rows


def fetch_corporate_actions(
    session: requests.Session,
    token: str,
    isin: str,
    limiter: RateLimiter,
) -> list[dict[str, Any]]:
    payload = upstox_get(
        session,
        f"{API_BASE}/v2/fundamentals/{isin}/corporate-actions",
        token,
        limiter,
    )
    rows = payload.get("data")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise UpstoxApiError("Corporate Actions API returned an unexpected event collection.")
    return rows


def get_private(
    session: requests.Session, app_url: str, token: str, path: str
) -> dict[str, Any]:
    response = session.get(
        app_url.rstrip("/") + path,
        headers={"Accept": "application/json", "Authorization": "Bearer " + token},
        timeout=(15, 120),
    )
    try:
        data = response.json()
    except ValueError as exc:
        raise RuntimeError("Private Athena endpoint returned a non-JSON response.") from exc
    if not response.ok or not isinstance(data, dict):
        raise RuntimeError("Private Athena sync-state endpoint rejected the request.")
    return data


def post_private(
    session: requests.Session,
    app_url: str,
    token: str,
    path: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    response = session.post(
        app_url.rstrip("/") + path,
        headers={"Accept": "application/json", "Content-Type": "application/json",
                 "Authorization": "Bearer " + token},
        json=payload,
        timeout=(15, 120),
    )
    try:
        data = response.json()
    except ValueError as exc:
        raise RuntimeError("Private Athena endpoint returned a non-JSON response.") from exc
    if not response.ok:
        # Do not echo the request, credentials, market data or full upstream body.
        detail = str(data.get("error") or "")
        safe_prefixes = (
            "Invalid ISIN", "Upstox instrument key", "Invalid Upstox trading symbol",
            "Only NSE EQ", "Invalid historical coverage", "Invalid or duplicate Upstox",
            "Non-numeric Upstox", "Upstox candle failed",
        )
        safe_detail = detail[:160] if detail.startswith(safe_prefixes) else "server-side validation/database rejection"
        raise RuntimeError(
            "Private Athena endpoint rejected the batch (HTTP "
            + str(response.status_code) + "; status="
            + str(data.get("status", "unknown")) + "; detail="
            + safe_detail + ")."
        )
    if not isinstance(data, dict):
        raise RuntimeError("Private Athena endpoint returned an invalid response.")
    return data


def restore_successor_candidates(
    historical_map: dict[str, str],
    sync_state: dict[str, dict[str, Any]],
    instruments: dict[str, dict[str, Any]],
    suspended_instruments: dict[str, dict[str, Any]],
    pit_membership: dict[str, list[dict[str, str]]],
    from_date: str,
    to_date: str,
) -> list[dict[str, Any]]:
    """Rehydrate previously verified NSE successor mappings from private history."""
    if not isinstance(historical_map, dict):
        return []
    restored: list[dict[str, Any]] = []
    for raw_old_isin, raw_new_isin in sorted(historical_map.items()):
        old_isin = str(raw_old_isin or "").strip().upper()
        new_isin = str(raw_new_isin or "").strip().upper()
        if (
            not old_isin.startswith("INE") or len(old_isin) != 12
            or not new_isin.startswith("INE") or len(new_isin) != 12
            or old_isin == new_isin or old_isin not in pit_membership
        ):
            continue
        persisted = sync_state.get(new_isin) or {}
        current = instruments.get(new_isin) or suspended_instruments.get(new_isin) or {}
        metadata = {**persisted, **current}
        instrument_key = str(metadata.get("instrument_key") or "").strip()
        symbol = str(metadata.get("trading_symbol") or "").strip().upper()
        segment = str(metadata.get("segment") or "").strip().upper()
        exchange = str(metadata.get("exchange") or "").strip().upper()
        instrument_type = str(metadata.get("instrument_type") or "").strip().upper()
        first_session = str(persisted.get("first_session") or metadata.get("first_session") or "")[:10]
        candle_count = int(persisted.get("candle_count") or metadata.get("candle_count") or 0)
        if (
            instrument_key != "NSE_EQ|" + new_isin
            or segment != "NSE_EQ" or exchange != "NSE"
            or instrument_type != "EQ" or not symbol or candle_count < 1
            or not successor_history_covers_pit_membership(
                first_session, pit_membership[old_isin], from_date, to_date
            )
        ):
            continue
        restored.append({
            "old_isin": old_isin, "isin": new_isin,
            "instrument_key": instrument_key, "trading_symbol": symbol,
            "instrument_name": str(metadata.get("instrument_name") or symbol),
            "segment": "NSE_EQ", "exchange": "NSE", "instrument_type": "EQ",
            "first_session": first_session, "status": "history_available",
            "source": "persisted_verified_successor_crosswalk",
        })
    return restored


def main() -> int:
    token = os.environ.get("UPSTOX_ANALYTICS_TOKEN", "").strip()
    app_url = os.environ.get(
        "ATHENA_APP_URL", "https://project-athena-dashboard.onrender.com"
    ).strip()
    if not token:
        print(json.dumps({"status": "missing_secret", "secret": "UPSTOX_ANALYTICS_TOKEN"}))
        return 2
    if not app_url.startswith("https://"):
        print(json.dumps({"status": "invalid_private_endpoint"}))
        return 2

    from_date = os.environ.get("ATHENA_FROM_DATE", DEFAULT_FROM_DATE).strip()
    try:
        date.fromisoformat(from_date)
    except ValueError:
        print(json.dumps({"status": "invalid_from_date"}))
        return 2

    run_id = str(uuid.uuid4())
    http = requests.Session()
    limiter = RateLimiter(MIN_API_INTERVAL_SECONDS)
    today = datetime.now().astimezone().date().isoformat()
    to_date = latest_upstox_session(http, token, limiter, today)
    if from_date > to_date:
        print(json.dumps({"status": "invalid_date_window", "from_date": from_date, "to_date": to_date}))
        return 2

    pit_membership, snapshot_count = load_pit_small_mid_universe()
    instruments, master_asof = load_upstox_instrument_master(http)
    suspended_instruments, suspended_master_asof = load_suspended_instrument_master(http)
    probe_path = ROOT / "build" / "athena-audit" / "historical_isin_probe.json"
    try:
        probe_payload = read_json(probe_path) if probe_path.is_file() else {}
    except (OSError, ValueError, TypeError):
        probe_payload = {}
    sync_state_response = get_private(
        http, app_url, token, "/api/internal/upstox/sync-state"
    )
    if sync_state_response.get("status") != "connected":
        raise RuntimeError("Athena private corpus status endpoint is not ready.")
    sync_state = sync_state_response.get("syncState") or {}
    corpus_state = sync_state_response.get("corpus") or {}
    previous_manifest = corpus_state.get("manifest") or {}
    historical_successor_map = corpus_state.get("historicalSuccessorIsinMap") or {}
    successor_groups: dict[str, dict[str, dict[str, Any]]] = {}
    for row in probe_payload.get("successor_fallbacks", []) if probe_payload.get("status") == "success" else []:
        if not isinstance(row, dict) or row.get("status") != "history_available":
            continue
        old_isin = str(row.get("old_isin") or "").strip().upper()
        new_isin = str(row.get("isin") or "").strip().upper()
        key = str(row.get("instrument_key") or "").strip()
        symbol = str(row.get("trading_symbol") or "").strip().upper()
        first_session = str(row.get("first_session") or "")[:10]
        if (
            not old_isin.startswith("INE") or len(old_isin) != 12
            or not new_isin.startswith("INE") or len(new_isin) != 12
            or old_isin == new_isin
            or key != "NSE_EQ|" + new_isin
            or row.get("segment") != "NSE_EQ" or row.get("exchange") != "NSE"
            or row.get("instrument_type") != "EQ" or not symbol
            or not successor_history_covers_pit_membership(
                first_session,
                pit_membership.get(old_isin, []),
                from_date,
                to_date,
            )
        ):
            continue
        successor_groups.setdefault(old_isin, {})[new_isin] = row

    restored_successors = restore_successor_candidates(
        historical_successor_map, sync_state, instruments, suspended_instruments,
        pit_membership, from_date, to_date,
    )
    for restored_row in restored_successors:
        old_isin = str(restored_row["old_isin"])
        new_isin = str(restored_row["isin"])
        successor_groups.setdefault(old_isin, {})[new_isin] = restored_row

    successor_mapping: dict[str, str] = {}
    for old_isin, group in successor_groups.items():
        # Ambiguous successor ISIN assignments are never auto-merged.
        if len(group) != 1 or old_isin not in pit_membership:
            continue
        new_isin, row = next(iter(group.items()))
        successor_mapping[old_isin] = new_isin
        moved_memberships = []
        for membership in pit_membership.pop(old_isin):
            moved_memberships.append({
                **membership,
                "historical_isin": old_isin,
                "successor_isin": new_isin,
            })
        pit_membership.setdefault(new_isin, []).extend(moved_memberships)
        if new_isin not in instruments:
            instruments[new_isin] = {
                "isin": new_isin,
                "instrument_key": row["instrument_key"],
                "trading_symbol": row["trading_symbol"],
                "instrument_name": str(row.get("instrument_name") or row["trading_symbol"]),
                "segment": "NSE_EQ",
                "instrument_type": "EQ",
                "exchange": "NSE",
                "source_master_asof": master_asof,
                "instrument_master_status": "nse_successor_symbol_search",
            }

    nse_search_fallback_matches = 0
    symbol_search_fallback_matches = 0
    for row in probe_payload.get("symbol_fallbacks", []) if probe_payload.get("status") == "success" else []:
        if not isinstance(row, dict) or row.get("status") != "history_available":
            continue
        isin = str(row.get("isin") or "").strip().upper()
        key = str(row.get("instrument_key") or "").strip()
        symbol = str(row.get("trading_symbol") or "").strip().upper()
        segment = str(row.get("segment") or "")
        exchange = str(row.get("exchange") or "")
        instrument_type = str(row.get("instrument_type") or "").strip().upper()
        if not (isin and key.startswith(segment + "|") and key.split("|", 1)[1] and symbol):
            continue
        if segment == "NSE_EQ" and exchange == "NSE" and instrument_type == "EQ" and isin not in instruments:
            instruments[isin] = {
                "isin": isin, "instrument_key": key, "trading_symbol": symbol,
                "instrument_name": str(row.get("instrument_name") or symbol),
                "segment": "NSE_EQ", "instrument_type": "EQ", "exchange": "NSE",
                "source_master_asof": row.get("source_master_asof"),
                "instrument_master_status": "nse_symbol_search_fallback",
            }
            symbol_search_fallback_matches += 1
    for row in probe_payload.get("nse_fallbacks", []) if probe_payload.get("status") == "success" else []:
        if not isinstance(row, dict) or row.get("status") != "history_available":
            continue
        isin = str(row.get("isin") or "").strip().upper()
        key = str(row.get("instrument_key") or "").strip()
        symbol = str(row.get("trading_symbol") or "").strip().upper()
        if (
            row.get("segment") == "NSE_EQ" and row.get("exchange") == "NSE"
            and row.get("instrument_type") == "EQ"
            and key.startswith("NSE_EQ|") and key.split("|", 1)[1]
            and symbol and isin not in instruments
        ):
            instruments[isin] = {
                "isin": isin,
                "instrument_key": key,
                "trading_symbol": symbol,
                "instrument_name": str(row.get("instrument_name") or symbol),
                "segment": "NSE_EQ",
                "instrument_type": "EQ",
                "exchange": "NSE",
                "source_master_asof": row.get("source_master_asof"),
                "instrument_master_status": "nse_instrument_search_fallback",
            }
            nse_search_fallback_matches += 1
    candidates: list[dict[str, Any]] = []
    legacy_nse_isins: list[str] = []
    suspended_master_nse_isins: list[str] = []
    for isin, memberships in sorted(pit_membership.items()):
        if isin in instruments:
            candidates.append({**instruments[isin], "pit_membership": memberships})
            continue
        # Suspended securities are published in a separate Upstox master.
        # Admit only exact NSE_EQ/EQ rows; non-EQ series remain out of scope.
        if isin in suspended_instruments:
            candidates.append({
                **suspended_instruments[isin],
                "pit_membership": memberships,
            })
            suspended_master_nse_isins.append(isin)
            continue
        # Some historical NSE listings are absent from both current masters.
        # Probe their stable ISIN key directly, then validate returned candles.
        symbols = [row["nse_symbol"] for row in memberships if row.get("nse_symbol")]
        if not symbols:
            continue
        symbol = symbols[-1]
        candidates.append({
            "isin": isin,
            "instrument_key": f"NSE_EQ|{isin}",
            "trading_symbol": symbol,
            "instrument_name": symbol,
            "segment": "NSE_EQ",
            "instrument_type": "EQ",
            "exchange": "NSE",
            "source_master_asof": None,
            "instrument_master_status": "legacy_amfi_nse_key_probe",
            "pit_membership": memberships,
        })
        legacy_nse_isins.append(isin)
    previous_failure_codes = previous_manifest.get("candle_failure_codes") or {}
    # HTTP 400/404 for a legacy ISIN that is still absent from today's BOD
    # master is a deterministic unsupported-key result, not a transient feed
    # outage. Keep it visibly unresolved, but do not spend API quota retrying it
    # every day. If a future BOD master includes the ISIN, it is not skipped.
    # Only Upstox's documented invalid-instrument-key code is conclusive.
    # Historical HTTP-only 400/404 records are deliberately retried once so
    # their provider error codes can be captured; status alone is not proof
    # that an ISIN is permanently unsupported.
    retryable_history_isins = (
        set(PROBE_CONFIRMED_HISTORY_ISINS)
        | load_probe_retryable_history_isins()
    )
    known_unsupported_legacy = {
        str(isin).upper()
        for isin, code in previous_failure_codes.items()
        if str(code) == "UDAPI100011"
        and isin not in instruments
        and isin not in suspended_instruments
        and isin not in retryable_history_isins
    }
    # The earlier corpus recorded 400s before the suspended master was
    # considered. Force one retry through this newly discovered source; only
    # treat later 400/404s as permanent after the manifest proves that source
    # has already been attempted at least once.
    suspended_source_previously_attempted = bool(previous_manifest.get("suspended_master_asof"))
    known_unsupported_suspended = {
        str(isin).upper()
        for isin, code in previous_failure_codes.items()
        if isin in suspended_instruments
        and is_known_unsupported_suspended(
            isin, str(code), suspended_source_previously_attempted,
            retryable_history_isins,
        )
    }

    processed = 0
    candle_rows = 0
    corporate_rows = 0
    api_errors = 0
    candle_api_errors = 0
    corporate_action_api_errors = 0
    missing: list[str] = []
    legacy_missing: list[str] = []
    suspended_master_missing: list[str] = []
    corporate_action_missing: list[str] = []
    candle_failure_codes: dict[str, str] = {}
    corporate_action_failure_codes: dict[str, str] = {}
    pending: list[dict[str, Any]] = []
    started = time.monotonic()
    for index, instrument in enumerate(candidates, start=1):
        isin = instrument["isin"]
        master_status = instrument.get("instrument_master_status")
        if (
            master_status == "legacy_amfi_nse_key_probe"
            and isin in known_unsupported_legacy
        ):
            missing.append(isin)
            legacy_missing.append(isin)
            candle_failure_codes[isin] = str(previous_failure_codes[isin])
            continue
        if (
            master_status == "suspended_upstox_master"
            and isin in known_unsupported_suspended
        ):
            missing.append(isin)
            suspended_master_missing.append(isin)
            candle_failure_codes[isin] = str(previous_failure_codes[isin])
            continue
        previous = sync_state.get(isin) or {}
        last_session = previous.get("latest_session")
        full_history_covered = history_coverage_is_complete(previous, from_date)
        actions_checked = previous.get("corporate_actions_checked_at")
        action_due = True
        if actions_checked:
            try:
                checked_at = datetime.fromisoformat(str(actions_checked).replace("Z", "+00:00"))
                action_due = datetime.now(timezone.utc) - checked_at >= timedelta(days=7)
            except ValueError:
                action_due = True

        needs_candles = (
            not last_session
            or str(last_session) < to_date
            or not full_history_covered
        )
        needs_full_history_backfill = not full_history_covered
        needs_actions = action_due
        candles: list[list[Any]] = []
        actions: list[dict[str, Any]] = []
        candle_failed = False
        action_failed = False

        # Keep the two feeds independent: a corporate-action API failure must
        # never discard valid historical candles already fetched for this ISIN.
        if needs_candles:
            try:
                if last_session and not needs_full_history_backfill:
                    overlap = date.fromisoformat(str(last_session)) - timedelta(days=7)
                    candle_from = max(date.fromisoformat(from_date), overlap).isoformat()
                else:
                    # Rebuild the entire requested history when the database
                    # has a recent candle but no evidence of a complete backfill.
                    candle_from = from_date
                candles = fetch_candles(
                    http, token, instrument["instrument_key"], candle_from, to_date, limiter
                )
                returned_dates = [
                    str(row[0])[:10] for row in candles
                    if isinstance(row, list) and row and row[0]
                ]
                if candles and max(returned_dates) > to_date:
                    raise RuntimeError("Upstox returned a candle beyond the verified NSE session.")
                # A successful response with no candles is not a verified match.
                if not candles:
                    candle_failed = True
            except UpstoxApiError as exc:
                if exc.status_code in (401, 403):
                    raise
                api_errors += 1
                candle_api_errors += 1
                candle_failure_codes[isin] = exc.api_error_code or f"HTTP_{exc.status_code}"
                candle_failed = True
            except Exception as exc:
                api_errors += 1
                candle_api_errors += 1
                candle_failure_codes[isin] = type(exc).__name__
                candle_failed = True
            if candle_failed and isin not in candle_failure_codes:
                candle_failure_codes[isin] = "empty_candle_response"

        if needs_actions:
            try:
                actions = fetch_corporate_actions(http, token, isin, limiter)
            except UpstoxApiError as exc:
                if exc.status_code in (401, 403):
                    raise
                api_errors += 1
                corporate_action_api_errors += 1
                corporate_action_failure_codes[isin] = exc.api_error_code or f"HTTP_{exc.status_code}"
                action_failed = True
            except Exception as exc:
                api_errors += 1
                corporate_action_api_errors += 1
                corporate_action_failure_codes[isin] = type(exc).__name__
                action_failed = True

        if candle_failed:
            missing.append(isin)
            if master_status == "legacy_amfi_nse_key_probe":
                legacy_missing.append(isin)
            elif master_status == "suspended_upstox_master":
                suspended_master_missing.append(isin)
        if action_failed:
            corporate_action_missing.append(isin)

        # Persist whichever feed succeeded. An action failure leaves its checked
        # timestamp untouched so the next sync retries it instead of certifying
        # an empty or incomplete corporate-action history.
        if needs_candles or needs_actions or not previous:
            if not candle_failed or not action_failed or not previous:
                pending.append({
                    **instrument,
                    "candles": candles if not candle_failed else [],
                    "corporate_actions": actions if not action_failed else [],
                    "corporate_actions_checked": needs_actions and not action_failed,
                    "history_coverage_from": (
                        from_date
                        if needs_candles and needs_full_history_backfill and not candle_failed
                        else None
                    ),
                })

        if not candle_failed:
            processed += 1
        candle_rows += len(candles)
        corporate_rows += len(actions)

        if len(pending) >= BATCH_SIZE:
            post_private(
                http, app_url, token, "/api/internal/upstox/ingest",
                {
                    "schemaVersion": 1, "runId": run_id,
                    "fromDate": from_date, "toDate": to_date,
                    "universeIsins": len(pit_membership),
                    "matchedInstruments": len(candidates),
                    "instruments": pending,
                },
            )
            pending = []
        if index % 50 == 0:
            elapsed = round(time.monotonic() - started)
            print(json.dumps({
                "progress": "ingesting",
                "instruments_checked": index,
                "instruments_total": len(candidates),
                "processed": processed,
                "missing": len(missing),
                "api_errors": api_errors,
                "candle_api_errors": candle_api_errors,
                "corporate_action_api_errors": corporate_action_api_errors,
                "corporate_action_missing": len(corporate_action_missing),
                "elapsed_seconds": elapsed,
            }))

    if pending:
        post_private(
            http, app_url, token, "/api/internal/upstox/ingest",
            {
                "schemaVersion": 1, "runId": run_id,
                "fromDate": from_date, "toDate": to_date,
                "universeIsins": len(pit_membership),
                "matchedInstruments": len(candidates),
                "instruments": pending,
            },
        )

    status = (
        "complete"
        if not missing and not corporate_action_missing and processed == len(candidates)
        else "partial"
    )
    current_master_matches = sum(
        1 for item in candidates
        if item.get("instrument_master_status") not in {
            "legacy_amfi_nse_key_probe", "suspended_upstox_master"
        }
    )
    legacy_resolved = len(legacy_nse_isins) - len(legacy_missing)
    suspended_master_resolved = len(suspended_master_nse_isins) - len(suspended_master_missing)
    manifest = {
        "provider": "Upstox",
        "price_api": "Historical Candle V3",
        "corporate_actions_api": "Fundamentals Corporate Actions",
        "source_master": "Upstox NSE BOD JSON, suspended NSE_EQ/EQ master, and verified NSE-only successor-key history",
        "source_master_asof": master_asof,
        "nse_instrument_search_fallback_matches": nse_search_fallback_matches,
        "nse_successor_isin_mappings": len(successor_mapping),
        "nse_successor_isin_map": successor_mapping,
        "nse_instrument_search_fallback_selected": sum(1 for item in candidates if item.get("instrument_master_status") == "nse_instrument_search_fallback"),
        "symbol_search_fallback_matches": symbol_search_fallback_matches,
        "symbol_search_fallback_selected": sum(1 for item in candidates if item.get("instrument_master_status") == "nse_symbol_search_fallback"),
        "suspended_master_asof": suspended_master_asof,
        "pit_source": "AMFI half-year snapshots, joined by ISIN",
        "pit_snapshots": snapshot_count,
        "historical_window": {"from": from_date, "to": to_date},
        "nse_pit_isins": len(pit_membership),
        "current_master_matches": current_master_matches,
        "suspended_master_nse_eq_matches": len(suspended_master_nse_isins),
        "suspended_master_nse_eq_resolved": suspended_master_resolved,
        "suspended_master_nse_eq_missing": suspended_master_missing,
        "suspended_master_nse_eq_unsupported_400_skipped": sum(
            1 for isin in suspended_master_nse_isins if isin in known_unsupported_suspended
        ),
        "legacy_isin_key_probes": len(legacy_nse_isins),
        "legacy_isin_key_history_resolved": legacy_resolved,
        "legacy_isin_key_permanent_400_skipped": sum(
            1 for isin in legacy_nse_isins if isin in known_unsupported_legacy
        ),
        "unmatched_historical_isins": legacy_missing,
        "failed_isins": missing,
        "candle_failure_codes": candle_failure_codes,
        "corporate_action_failed_isins": corporate_action_missing,
        "corporate_action_failure_codes": corporate_action_failure_codes,
        "candle_api_errors": candle_api_errors,
        "corporate_action_api_errors": corporate_action_api_errors,
        "data_storage": "Private Neon PostgreSQL; no market data committed to GitHub",
        "all_rows_are_upstox": True,
        "exchange_scope": "NSE only",
        "bse_provider_used": False,
        "point_in_time_limitations": [
            "AMFI records without an NSE symbol are excluded from this NSE-only corpus.",
            "Historical ISIN changes are merged only when a unique historical NSE ticker resolves through Upstox to a current NSE_EQ/EQ key and that successor key returns candles from the requested corpus start date.",
            "NSE suspended EQ keys are retained only when Upstox historical candles are recognised.",
            "Historical Small/Mid-cap membership is retained by snapshot validity intervals.",
            "Upstox daily candles are not assumed corporate-action-adjusted; the adjustment audit is a separate gate.",
        ],
    }
    result = post_private(
        http, app_url, token, "/api/internal/upstox/complete",
        {
            "runId": run_id, "status": status,
            "fromDate": from_date, "toDate": to_date,
            "universeIsins": len(pit_membership),
            "matchedInstruments": len(candidates),
            "processedInstruments": processed,
            "missingInstruments": len(set(missing) | set(corporate_action_missing)),
            "candleRows": candle_rows,
            "corporateActionRows": corporate_rows,
            "apiErrors": api_errors,
            "manifest": manifest,
        },
    )
    print(json.dumps({
        "status": status,
        "run_id": run_id,
        "historical_window": {"from": from_date, "to": to_date},
        "pit_small_mid_unique_isins": len(pit_membership),
        "upstox_nse_eq_matches": len(candidates),
        "processed_instruments": processed,
        "unmatched_historical_isins": len(legacy_missing),
        "failed_instruments": len(missing),
        "corporate_action_failed_instruments": len(corporate_action_missing),
        "candle_api_errors": candle_api_errors,
        "corporate_action_api_errors": corporate_action_api_errors,
        "api_errors": api_errors,
        "candles_received": candle_rows,
        "corporate_action_events_received": corporate_rows,
        "private_store_status": result.get("status"),
        "elapsed_seconds": round(time.monotonic() - started),
        "raw_market_data_committed_to_github": False,
        "token_value_exposed": False,
    }, indent=2))
    if api_errors and processed == 0:
        return 1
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
            "status": "ingestion_failed",
            "error_type": type(exc).__name__,
            "error": str(exc)[:300],
            "token_value_exposed": False,
        }))
        raise SystemExit(1)
