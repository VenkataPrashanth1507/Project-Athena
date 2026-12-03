#!/usr/bin/env python3
"""Collect daily NSE CM MII security masters for the repository's verified sessions.

The NSE circular states that daily CM MII security files are published on NSE
All Reports from 5 February 2024. Raw compressed files are archived unchanged,
hashed, and parsed into an effective-session ISIN/security crosswalk.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import re
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SOURCE_MANIFEST = DATA / "manifest.json"
RAW_DIR = DATA / "raw" / "nse_cm_security"
CROSSWALK_DIR = DATA / "normalized" / "security_master_crosswalk"
OUT_DIR = DATA / "security_master"
NSE_REPORTS = "https://www.nseindia.com/all-reports"
BASE_URL = "https://nsearchives.nseindia.com/content/cm/NSE_CM_security_{date}.csv.gz"
PUBLIC_DAILY_START = date(2024, 2, 5)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
    "Accept": "application/gzip,application/octet-stream,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": NSE_REPORTS,
    "Connection": "keep-alive",
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def norm_header(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value).upper())


def identify_columns(fields: list[str]) -> dict[str, str]:
    normalized = {norm_header(field): field for field in fields}
    def pick(candidates: tuple[str, ...]) -> str | None:
        for candidate in candidates:
            if candidate in normalized:
                return normalized[candidate]
        return None

    columns = {
        "isin": pick(("ISIN", "ISINNUMBER", "ISINNO")),
        "symbol": pick(("TCKRSYMB", "SYMBOL", "TRADINGSYMBOL", "SCTYSYMB")),
        "series": pick(("SCTYSRS", "SERIES", "SERIESCODE", "SCTYSERIES")),
    }
    if not all(columns.values()):
        raise ValueError(f"Unrecognized NSE MII header; required ISIN/symbol/series columns, found={fields}")
    return {key: str(value) for key, value in columns.items()}


def parse_security_master(raw_gzip: bytes, session_date: str) -> tuple[pd.DataFrame, dict[str, Any]]:
    try:
        raw_csv = gzip.decompress(raw_gzip)
    except (OSError, EOFError) as exc:
        raise ValueError(f"Invalid gzip security master: {type(exc).__name__}") from exc
    text = raw_csv.decode("utf-8-sig", errors="strict")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("NSE MII CSV has no header")
    columns = identify_columns(reader.fieldnames)
    rows, seen = [], {}
    source_rows = 0
    invalid_isin = 0
    blank_identity = 0
    for record in reader:
        if not record or not any(str(value or "").strip() for value in record.values()):
            continue
        source_rows += 1
        symbol = str(record.get(columns["symbol"], "") or "").strip().upper()
        series = str(record.get(columns["series"], "") or "").strip().upper()
        isin = str(record.get(columns["isin"], "") or "").strip().upper()
        if not symbol or not series:
            blank_identity += 1
            continue
        if not re.fullmatch(r"INE[A-Z0-9]{9}", isin):
            invalid_isin += 1
            continue
        key = (symbol, series)
        previous = seen.get(key)
        if previous and previous != isin:
            raise ValueError(f"Conflicting ISIN mapping for {symbol}/{series} on {session_date}")
        seen[key] = isin
    rows = [
        {"EXCHANGE_DATE": session_date, "SYMBOL": symbol, "SERIES": series, "ISIN": isin}
        for (symbol, series), isin in sorted(seen.items())
    ]
    if not rows:
        raise ValueError("NSE MII file contains no rows with valid symbol/series/Indian ISIN")
    return pd.DataFrame(rows), {
        "source_rows": source_rows,
        "valid_identity_rows": len(rows),
        "invalid_isin_rows": invalid_isin,
        "blank_identity_rows": blank_identity,
        "columns": columns,
        "source_header": reader.fieldnames,
    }


def _valid_existing(path: Path, expected_sha: str | None = None) -> tuple[bool, bytes | None]:
    if not path.is_file():
        return False, None
    try:
        content = path.read_bytes()
        if expected_sha and sha256(content) != expected_sha:
            return False, None
        gzip.decompress(content)
        return True, content
    except (OSError, EOFError):
        return False, None


def collect(end_date: date | None = None) -> dict[str, Any]:
    if not SOURCE_MANIFEST.is_file():
        raise FileNotFoundError(f"NSE source manifest is missing: {SOURCE_MANIFEST}")
    source_manifest = json.loads(SOURCE_MANIFEST.read_text(encoding="utf-8"))
    sessions = sorted(source_manifest.get("sessions", {}).keys())
    if not sessions:
        raise ValueError("NSE source manifest contains no verified sessions")

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    CROSSWALK_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers.update(HEADERS)
    # The NSE landing page may deny a cloud-hosted collector while the public
    # archive endpoint remains available. Record that condition, then try the
    # exact public archive URLs once; do not bypass access controls.
    landing_status = None
    try:
        landing = session.get(NSE_REPORTS, timeout=(10, 30))
        landing_status = landing.status_code
    except requests.RequestException:
        landing_status = "unavailable"

    records, missing = [], []
    for session_text in sessions:
        session_date = date.fromisoformat(session_text)
        file_date = session_date.strftime("%d%m%Y")
        relative_raw = Path("data") / "raw" / "nse_cm_security" / f"{session_date:%Y}" / f"{session_date:%m}" / f"NSE_CM_security_{file_date}.csv.gz"
        raw_path = ROOT / relative_raw
        relative_crosswalk = Path("data") / "normalized" / "security_master_crosswalk" / f"{session_date:%Y%m%d}.csv.gz"
        crosswalk_path = ROOT / relative_crosswalk
        url = BASE_URL.format(date=file_date)

        if session_date < PUBLIC_DAILY_START:
            missing.append({
                "exchange_date": session_text,
                "status": "outside_public_daily_master_coverage",
                "url": url,
                "acquisition_request": "Request historical NSE CM security master archive from NSE Data & Analytics.",
                "request_url": "https://www.nseindia.com/static/market-data/eod-historical-data-subscription",
            })
            continue

        try:
            expected_sha = None
            manifest_path = OUT_DIR / "manifest.json"
            if manifest_path.exists():
                old_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                expected_sha = next((x.get("raw_sha256") for x in old_manifest.get("sessions", []) if x.get("exchange_date") == session_text), None)
            valid, raw_bytes = _valid_existing(raw_path, expected_sha)
            source_method = "verified_existing_archive"
            if not valid:
                response = session.get(url, timeout=(15, 60))
                response.raise_for_status()
                raw_bytes = response.content
                if not raw_bytes or raw_bytes[:2] != b"\x1f\x8b":
                    raise ValueError(f"Response was not a gzip archive; content_type={response.headers.get('Content-Type','')}")
                gzip.decompress(raw_bytes)
                raw_path.parent.mkdir(parents=True, exist_ok=True)
                raw_path.write_bytes(raw_bytes)
                source_method = "downloaded_official_nse_archive"

            raw_hash = sha256(raw_bytes)
            crosswalk, parse_meta = parse_security_master(raw_bytes, session_text)
            # Deterministic gzip archive for the minimal point-in-time identity crosswalk.
            csv_buffer = io.StringIO()
            crosswalk.to_csv(csv_buffer, index=False, lineterminator="\n")
            crosswalk_bytes = csv_buffer.getvalue().encode("utf-8")
            compressed = io.BytesIO()
            with gzip.GzipFile(fileobj=compressed, mode="wb", mtime=0) as gz:
                gz.write(crosswalk_bytes)
            crosswalk_payload = compressed.getvalue()
            crosswalk_path.parent.mkdir(parents=True, exist_ok=True)
            crosswalk_path.write_bytes(crosswalk_payload)

            records.append({
                "exchange_date": session_text,
                "source_url": url,
                "source_method": source_method,
                "raw_path": relative_raw.as_posix(),
                "raw_sha256": raw_hash,
                "raw_bytes": len(raw_bytes),
                "crosswalk_path": relative_crosswalk.as_posix(),
                "crosswalk_sha256": sha256(crosswalk_payload),
                "crosswalk_rows": int(len(crosswalk)),
                **parse_meta,
            })
            time.sleep(0.12)
        except Exception as exc:
            missing.append({
                "exchange_date": session_text,
                "status": "failed",
                "url": url,
                "error_type": type(exc).__name__,
                "error": str(exc),
                "acquisition_request": "Provide the official NSE CM MII security file for this exchange date or request the historical archive from NSE Data & Analytics.",
                "request_url": "https://www.nseindia.com/static/market-data/eod-historical-data-subscription",
            })
            print(json.dumps({"missing_security_master": session_text, "error": str(exc)}))

    manifest = {
        "schema_version": 1,
        "source": "NSE CM MII Security File (NSE Listed securities)",
        "source_url": NSE_REPORTS,
        "landing_page_http_status": landing_status,
        "source_circular_url": "https://nsearchives.nseindia.com/content/circulars/MSD60315.pdf",
        "public_daily_archive_effective_from": PUBLIC_DAILY_START.isoformat(),
        "expected_sessions": len(sessions),
        "collected_sessions": len(records),
        "complete": len(records) == len(sessions) and not missing,
        "first_expected_session": sessions[0],
        "last_expected_session": sessions[-1],
        "missing_sessions": missing,
        "sessions": records,
        "created_utc": datetime.now(timezone.utc).isoformat(),
    }
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (OUT_DIR / "acquisition_report.json").write_text(json.dumps({
        "status": "complete" if manifest["complete"] else "partial",
        "expected_sessions": len(sessions),
        "collected_sessions": len(records),
        "missing_sessions": missing,
        "request_url": "https://www.nseindia.com/static/market-data/eod-historical-data-subscription",
    }, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end-date", type=date.fromisoformat, default=None)
    args = parser.parse_args()
    result = collect(args.end_date)
    print(json.dumps({
        "status": "complete" if result["complete"] else "partial",
        "expected_sessions": result["expected_sessions"],
        "collected_sessions": result["collected_sessions"],
        "missing": len(result["missing_sessions"]),
        "first_expected_session": result["first_expected_session"],
        "last_expected_session": result["last_expected_session"],
        "report": str(OUT_DIR / "acquisition_report.json"),
    }, ensure_ascii=False, indent=2))
    # Partial collection is an auditable state; TDG admission fails closed downstream.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
