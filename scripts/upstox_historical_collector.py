#!/usr/bin/env python3
"""Auditable Upstox Historical Candle V3 collector.

Raw provider candles are stored locally under data/upstox (gitignored). They are
not committed or uploaded as public workflow artifacts. V3 candles are treated
as UNADJUSTED until a separate, verified corporate-action adjustment layer runs.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
MASTER_URL = "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"
API_BASE = "https://api.upstox.com/v3/historical-candle"
DEFAULT_OUT = ROOT / "data" / "upstox"
MAX_RANGE_DAYS = 3650


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_date(value: str) -> date:
    return date.fromisoformat(value)


def date_chunks(start: date, end: date, max_days: int = MAX_RANGE_DAYS):
    if start > end:
        raise ValueError("start_date_after_end_date")
    cursor = start
    while cursor <= end:
        chunk_end = min(end, cursor + timedelta(days=max_days - 1))
        yield cursor, chunk_end
        cursor = chunk_end + timedelta(days=1)


def load_universe(path: Path) -> list[dict[str, str]]:
    rows = []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fields = {str(x).strip().lower() for x in (reader.fieldnames or [])}
        if not {"isin"}.issubset(fields):
            raise ValueError("universe_csv_requires_isin_column")
        for row in reader:
            lowered = {str(k).strip().lower(): (v or "").strip() for k, v in row.items() if k}
            isin = lowered.get("isin", "").upper()
            if isin:
                rows.append({"isin": isin, "symbol": lowered.get("symbol", "")})
    if not rows:
        raise ValueError("universe_csv_has_no_isins")
    seen = set()
    unique = []
    for row in rows:
        if row["isin"] not in seen:
            seen.add(row["isin"])
            unique.append(row)
    return unique


def load_instrument_master(session: requests.Session, cache_path: Path) -> tuple[dict[str, str], str]:
    if cache_path.exists():
        raw = cache_path.read_bytes()
    else:
        response = session.get(MASTER_URL, timeout=(15, 90))
        response.raise_for_status()
        raw = response.content
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_bytes(raw)
    try:
        payload = gzip.decompress(raw)
    except OSError:
        payload = raw
    instruments = json.loads(payload.decode("utf-8"))
    mapping: dict[str, str] = {}
    for item in instruments:
        if not isinstance(item, dict):
            continue
        isin = str(item.get("isin") or "").strip().upper()
        key = str(item.get("instrument_key") or "").strip()
        segment = str(item.get("segment") or "")
        instrument_type = str(item.get("instrument_type") or "")
        if isin and key.startswith("NSE_EQ|") and segment in {"NSE_EQ", "NSE"} and instrument_type in {"EQ", ""}:
            if isin in mapping and mapping[isin] != key:
                raise ValueError(f"ambiguous_instrument_master_isin:{isin}")
            mapping[isin] = key
    if not mapping:
        raise ValueError("instrument_master_has_no_nse_equity_isins")
    return mapping, sha256(raw)


def normalize_candles(payload: dict[str, Any], isin: str, symbol: str, instrument_key: str) -> list[dict[str, Any]]:
    if payload.get("status") != "success":
        raise ValueError("upstox_response_not_success")
    candles = payload.get("data", {}).get("candles")
    if not isinstance(candles, list):
        raise ValueError("upstox_candles_missing")
    result = []
    seen = set()
    for candle in candles:
        if not isinstance(candle, list) or len(candle) < 6:
            raise ValueError("malformed_candle")
        timestamp = datetime.fromisoformat(str(candle[0]).replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        session_date = timestamp.date().isoformat()
        if session_date in seen:
            raise ValueError(f"duplicate_candle_date:{session_date}")
        seen.add(session_date)
        values = [float(x) for x in candle[1:6]]
        open_, high, low, close, volume = values
        if min(open_, high, low, close) <= 0 or volume < 0:
            raise ValueError(f"invalid_ohlcv:{session_date}")
        if high < max(open_, low, close) or low > min(open_, high, close):
            raise ValueError(f"invalid_ohlc_bounds:{session_date}")
        result.append({
            "date": session_date, "isin": isin, "symbol": symbol,
            "instrument_key": instrument_key, "open": open_, "high": high,
            "low": low, "close": close, "volume": int(volume),
            "open_interest": int(candle[6]) if len(candle) > 6 and candle[6] is not None else None,
            "price_adjustment_status": "UNADJUSTED_UNVERIFIED",
            "source": "UPSTOX_HISTORICAL_CANDLE_V3",
        })
    return result


class UpstoxV3Client:
    def __init__(self, token: str, min_interval_seconds: float = 1.0, session=None):
        if not token or not token.strip():
            raise ValueError("UPSTOX_ACCESS_TOKEN_missing")
        self.session = session or requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {token.strip()}",
            "Accept": "application/json",
            "Api-Version": "2.0",
            "User-Agent": "Project-Athena-HistoricalResearch/1.0",
        })
        self.min_interval = max(0.0, float(min_interval_seconds))
        self.last_request = 0.0

    def fetch_daily(self, instrument_key: str, start: date, end: date) -> dict[str, Any]:
        elapsed = time.monotonic() - self.last_request
        if self.last_request and elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        url = f"{API_BASE}/{quote(instrument_key, safe='|')}/days/1/{end.isoformat()}/{start.isoformat()}"
        response = self.session.get(url, timeout=(15, 60))
        self.last_request = time.monotonic()
        if response.status_code == 401:
            raise RuntimeError("upstox_authentication_failed_401")
        if response.status_code == 403:
            raise RuntimeError("upstox_entitlement_or_permission_failed_403")
        if response.status_code == 429:
            raise RuntimeError("upstox_rate_limit_429_retry_later")
        response.raise_for_status()
        try:
            return response.json()
        except ValueError as exc:
            raise ValueError("upstox_response_not_json") from exc


def collect(universe_csv: Path, start: date, end: date, out_dir: Path,
            token: str | None = None, min_interval: float = 1.0) -> dict[str, Any]:
    token = token or os.environ.get("UPSTOX_ACCESS_TOKEN")
    if not token:
        raise RuntimeError("UPSTOX_ACCESS_TOKEN secret/environment variable is not configured")
    out_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    master_path = out_dir / "instrument_master.json.gz"
    master, master_hash = load_instrument_master(session, master_path)
    universe = load_universe(universe_csv)
    client = UpstoxV3Client(token, min_interval_seconds=min_interval, session=session)
    all_rows: list[dict[str, Any]] = []
    unresolved = []
    for item in universe:
        isin = item["isin"]
        instrument_key = master.get(isin)
        if not instrument_key:
            unresolved.append(isin)
            continue
        for chunk_start, chunk_end in date_chunks(start, end):
            payload = client.fetch_daily(instrument_key, chunk_start, chunk_end)
            all_rows.extend(normalize_candles(payload, isin, item["symbol"], instrument_key))
    if not all_rows:
        raise RuntimeError("no_candles_collected; unresolved_isins=" + str(len(unresolved)))
    frame = pd.DataFrame(all_rows).sort_values(["isin", "date"]).drop_duplicates(["isin", "date"], keep=False)
    if frame.empty:
        raise RuntimeError("no_unique_candles_after_validation")
    output = out_dir / f"daily_{start.isoformat()}_{end.isoformat()}.parquet"
    frame.to_parquet(output, index=False)
    manifest = {
        "schema_version": 1,
        "provider": "Upstox Historical Candle V3",
        "requested_start": start.isoformat(),
        "requested_end": end.isoformat(),
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "instrument_master_sha256": master_hash,
        "universe_isins": len(universe),
        "resolved_isins": len(universe) - len(unresolved),
        "unresolved_isins": unresolved,
        "rows": len(frame),
        "unique_isins": int(frame["isin"].nunique()),
        "first_candle_date": str(frame["date"].min()),
        "last_candle_date": str(frame["date"].max()),
        "parquet_sha256": sha256(output.read_bytes()),
        "corporate_action_status": "NOT_ADJUSTED_OR_VERIFIED",
        "research_admission": "BLOCKED_PENDING_DATA_RIGHTS_AND_CORPORATE_ACTION_AUDIT",
        "raw_data_storage": "LOCAL_GITIGNORED_ONLY",
    }
    manifest_path = out_dir / f"manifest_{start.isoformat()}_{end.isoformat()}.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe-csv", required=True, type=Path,
                        help="ISIN-keyed point-in-time universe CSV; must include an isin column")
    parser.add_argument("--start", required=True, type=parse_date)
    parser.add_argument("--end", required=True, type=parse_date)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--min-interval", type=float, default=1.0,
                        help="Minimum seconds between API calls; default is conservative")
    args = parser.parse_args(argv)
    try:
        result = collect(args.universe_csv, args.start, args.end, args.output_dir,
                         min_interval=args.min_interval)
    except Exception as exc:
        print(json.dumps({"status": "DATA_BLOCKED", "error": str(exc)}, indent=2), file=sys.stderr)
        return 2
    print(json.dumps({"status": "COLLECTED_RAW_UNADJUSTED", **result}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
