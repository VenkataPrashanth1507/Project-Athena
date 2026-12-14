#!/usr/bin/env python3
"""Collect official NSE full bhavcopy archives and normalize up to N sessions.

Only exchange-date-verified CSV files count as sessions. Raw responses are preserved
losslessly under data/raw and compressed with gzip. This collector is intended for
GitHub-hosted runners; it does not require execution on the user's machine.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import re
import sys
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]


def load_special_trading_dates() -> set[str]:
    calendar_path = ROOT / "data" / "calendar" / "nse_cash_equity_calendar.json"
    try:
        calendar = json.loads(calendar_path.read_text(encoding="utf-8"))
        return {str(item["date"]) for item in calendar.get("specialSessions", [])}
    except Exception:
        return set()


SPECIAL_TRADING_DATES = load_special_trading_dates()
DATA = ROOT / "data"
RAW = DATA / "raw"
NORMALIZED = DATA / "normalized"
REPORTS = DATA / "reports"
MANIFEST = DATA / "manifest.json"

BASE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "text/csv,application/csv,application/octet-stream,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/all-reports",
    "Connection": "keep-alive",
}

REQUIRED = {
    "SYMBOL", "SERIES", "DATE1", "PREV_CLOSE", "OPEN_PRICE",
    "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE", "TTL_TRD_QNTY",
    "TURNOVER_LACS", "NO_OF_TRADES",
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_exchange_date(value: str) -> date | None:
    value = (value or "").strip()
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%d-%m-%Y", "%Y-%m-%d",
                "%d/%m/%Y", "%d-%b-%y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    try:
        return pd.to_datetime(value, dayfirst=True, errors="raise").date()
    except Exception:
        return None


def validate_full_bhavcopy(raw: bytes, expected: date) -> tuple[list[str], int]:
    """Validate file type, schema, every row's exchange date and row-key uniqueness."""
    if not raw:
        raise ValueError("empty_or_too_small")
    head = raw[:500].lstrip().lower()
    if (head.startswith(b"<!doctype html") or head.startswith(b"<html")
            or b"access denied" in head or b"captcha" in head):
        raise ValueError("html_or_access_denied_response")
    if len(raw) < 100:
        raise ValueError("empty_or_too_small")

    text = raw.decode("utf-8-sig", errors="strict")
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration:
        raise ValueError("missing_csv_header")
    fields = [str(x).strip().upper() for x in header]
    if len(set(fields)) != len(fields):
        raise ValueError("duplicate_csv_columns")
    missing = sorted(REQUIRED - set(fields))
    if missing:
        raise ValueError("schema_missing:" + ",".join(missing))

    date_idx, symbol_idx, series_idx = fields.index("DATE1"), fields.index("SYMBOL"), fields.index("SERIES")
    rows = 0
    seen: set[tuple[str, str]] = set()
    for line_no, values in enumerate(reader, start=2):
        if not values or all(str(v).strip() == "" for v in values):
            continue
        if len(values) != len(fields):
            raise ValueError(f"column_count_mismatch:line={line_no}:expected={len(fields)}:found={len(values)}")
        rows += 1
        parsed = parse_exchange_date(str(values[date_idx] or ""))
        if parsed != expected:
            raise ValueError(f"exchange_date_mismatch:line={line_no}:expected={expected}:found={parsed}")
        symbol = str(values[symbol_idx] or "").strip().upper()
        series = str(values[series_idx] or "").strip().upper()
        if not symbol or not series:
            sample = [str(v).strip()[:80] for v in values[:min(len(values), 14)]]
            raise ValueError(
                f"blank_symbol_or_series:line={line_no}:symbol={symbol!r}:series={series!r}:"
                f"date={str(values[date_idx] or '').strip()!r}:sample={sample!r}"
            )
        key = (symbol, series)
        if key in seen:
            raise ValueError(f"duplicate_symbol_series:{symbol}:{series}")
        seen.add(key)
    if rows == 0:
        raise ValueError("no_data_rows")
    return fields, rows


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(BASE_HEADERS)
    # Ordinary homepage visit to establish standard public-site cookies; no challenge bypass.
    try:
        landing = session.get("https://www.nseindia.com/all-reports",
                              headers=BASE_HEADERS, timeout=(10, 25))
        print(f"NSE landing page HTTP {landing.status_code}")
        if landing.status_code in (401, 403, 429):
            # The public landing page and the historical archive host are separate
            # endpoints. A landing-page block must not prevent the direct archive probe.
            print(
                f"NSE landing page HTTP {landing.status_code}; "
                "continuing to probe the archive host directly"
            )
        elif landing.status_code >= 400:
            print(
                f"NSE landing page returned HTTP {landing.status_code}; "
                "continuing to probe the archive host directly"
            )
    except requests.RequestException as exc:
        print(f"Landing page unavailable; probing archive host directly: {exc}")
    return session


def request_bytes(session: requests.Session, url: str) -> tuple[bytes | None, int, str]:
    last_error = "unknown"
    for attempt in range(1, 4):
        try:
            resp = session.get(url, headers=BASE_HEADERS, timeout=(15, 45))
            status = resp.status_code
            ctype = resp.headers.get("Content-Type", "")
            if status in (404, 410):
                return None, status, ctype
            if status in (401, 403, 429):
                last_error = f"nse_access_denied_http_{status}: {url}"
                if attempt == 3:
                    raise RuntimeError(last_error)
                # Retry transient edge/WAF responses with bounded backoff. This is
                # an ordinary retry only; no challenge or access-control bypass.
                time.sleep(1.2 * attempt)
                continue
            if status == 200:
                body = resp.content
                prefix = body[:500].lstrip().lower()
                if (not body or prefix.startswith(b"<!doctype html")
                        or prefix.startswith(b"<html") or b"access denied" in prefix
                        or b"captcha" in prefix):
                    raise RuntimeError(f"nse_non_data_or_access_challenge_response: {url}")
                return body, status, ctype
            if status >= 500:
                last_error = f"http_{status}"
                time.sleep(1.2 * attempt)
                continue
            resp.raise_for_status()
            last_error = f"http_{status}"
        except RuntimeError:
            raise
        except requests.RequestException as exc:
            last_error = f"{type(exc).__name__}:{exc}"
        time.sleep(1.2 * attempt)
    raise RuntimeError(last_error)


def sec_url(d: date) -> str:
    """Legacy full bhavcopy with delivery; retained as a format fallback."""
    return f"https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv"


def udiff_url(d: date) -> str:
    """Official NSE CM UDiFF common bhavcopy final archive."""
    return (
        "https://nsearchives.nseindia.com/content/cm/"
        f"BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"
    )


def extract_udiff_csv(archive: bytes) -> bytes:
    """Extract the single CSV payload from an official UDiFF ZIP; reject ambiguity."""
    if not archive.startswith(b"PK"):
        raise ValueError("udiff_response_not_zip")
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".csv") and not n.endswith("/")]
            if len(names) != 1:
                raise ValueError(f"udiff_zip_expected_one_csv_found_{len(names)}")
            info = zf.getinfo(names[0])
            if info.file_size <= 100:
                raise ValueError("udiff_csv_empty_or_too_small")
            return zf.read(names[0])
    except zipfile.BadZipFile as exc:
        raise ValueError("udiff_invalid_zip") from exc


def udiff_to_legacy_csv(raw_csv: bytes, expected: date) -> tuple[bytes, list[str], int]:
    """Validate NSE UDiFF and retain only identified CM cash-equity stock rows.

    UDiFF archives can contain non-stock/index records with blank ticker or
    series fields. Those records are not equity securities and must be filtered
    by the exchange's explicit Sgmt/FinInstrmTp fields, never by dropping
    arbitrary blank-identity rows.
    """
    frame = pd.read_csv(io.BytesIO(raw_csv), dtype=str, encoding="utf-8-sig")
    frame.columns = [str(c).strip() for c in frame.columns]

    # Validate the exchange date across the complete source file before applying
    # the stock-only universe filter. A mixed/stale archive must never pass.
    date_source = next((name for name in ("TradDt", "BizDt", "DATE1") if name in frame.columns), None)
    if date_source is None:
        raise ValueError("udiff_schema_missing:DATE1")
    parsed_dates = pd.to_datetime(frame[date_source], errors="coerce", dayfirst=False)
    if parsed_dates.isna().any() or not (parsed_dates.dt.date == expected).all():
        found = sorted({str(x) for x in parsed_dates.dt.strftime("%Y-%m-%d").dropna().unique()})
        raise ValueError(f"exchange_date_mismatch:expected={expected}:found={found}")

    # The CM UDiFF file's explicit segment and instrument type identify cash
    # equity securities. Non-stock rows (e.g. index records) are excluded only
    # when the source classifies them; missing classifications fail closed.
    if "Sgmt" in frame.columns:
        segment = frame["Sgmt"].fillna("").astype(str).str.strip().str.upper()
        if segment.eq("").any():
            raise ValueError("udiff_blank_segment_classification")
        frame = frame.loc[segment.eq("CM")].copy()
    if "FinInstrmTp" in frame.columns:
        instrument_type = frame["FinInstrmTp"].fillna("").astype(str).str.strip().str.upper()
        if instrument_type.eq("").any():
            raise ValueError("udiff_blank_instrument_type_classification")
        frame = frame.loc[instrument_type.eq("STK")].copy()

    # NSE CM UDiFF also carries debt/NCD instruments as STK records. They have
    # no equity security series (SctySrs is blank), despite having a ticker-like
    # contract symbol and traded prices. Keep only rows with an explicit series;
    # a blank ticker inside a populated equity series still fails below.
    series_column = next((name for name in ("SctySrs", "SERIES") if name in frame.columns), None)
    if series_column is None:
        raise ValueError("udiff_schema_missing:SERIES")
    series_values = frame[series_column].fillna("").astype(str).str.strip().str.upper()
    excluded_blank_series = int(series_values.eq("").sum())
    if excluded_blank_series:
        print(
            f"UDiFF excluded {excluded_blank_series} CM/STK rows with blank security series "
            "(non-equity debt/other instruments)"
        )
        frame = frame.loc[~series_values.eq("")].copy()
    if frame.empty:
        raise ValueError("udiff_no_cash_equity_stock_rows")

    aliases = {
        "SYMBOL": ("TckrSymb", "SYMBOL"),
        "SERIES": ("SctySrs", "SERIES"),
        "DATE1": ("TradDt", "BizDt", "DATE1"),
        "PREV_CLOSE": ("PrvsClsgPric", "PREV_CLOSE"),
        "OPEN_PRICE": ("OpnPric", "OPEN_PRICE"),
        "HIGH_PRICE": ("HghPric", "HIGH_PRICE"),
        "LOW_PRICE": ("LwPric", "LOW_PRICE"),
        "CLOSE_PRICE": ("ClsPric", "CLOSE_PRICE"),
        "LAST_PRICE": ("LastPric", "LAST_PRICE"),
        "TTL_TRD_QNTY": ("TtlTradgVol", "TTL_TRD_QNTY"),
        "TURNOVER_LACS": ("TtlTrfVal", "TURNOVER_LACS"),
        "NO_OF_TRADES": ("TtlNbOfTxsExctd", "NO_OF_TRADES"),
        "ISIN": ("ISIN", "ISINCode"),
    }
    selected = {}
    for target, candidates in aliases.items():
        source = next((name for name in candidates if name in frame.columns), None)
        if source is not None:
            selected[target] = source
    missing = sorted(set(REQUIRED) - set(selected))
    if missing:
        raise ValueError("udiff_schema_missing:" + ",".join(missing))
    symbol_source, series_source = selected["SYMBOL"], selected["SERIES"]
    blank_identity = (
        frame[symbol_source].fillna("").astype(str).str.strip().eq("")
        | frame[series_source].fillna("").astype(str).str.strip().eq("")
    )
    if blank_identity.any():
        sample_rows = frame.loc[blank_identity].head(5).fillna("").to_dict("records")
        raise ValueError(
            "udiff_blank_cash_stock_identity:"
            + str(sample_rows)
        )
    canonical = pd.DataFrame()
    for target, source in selected.items():
        canonical[target] = frame[source]
    parsed_dates = pd.to_datetime(canonical["DATE1"], errors="coerce", dayfirst=False)
    if parsed_dates.isna().any() or not (parsed_dates.dt.date == expected).all():
        found = sorted({str(x) for x in parsed_dates.dt.strftime("%Y-%m-%d").dropna().unique()})
        raise ValueError(f"exchange_date_mismatch:expected={expected}:found={found}")
    canonical["DATE1"] = parsed_dates.dt.strftime("%d-%b-%Y")
    canonical["AVG_PRICE"] = ""
    canonical["DELIV_QTY"] = ""
    canonical["DELIV_PER"] = ""
    # UDiFF turnover is in rupees; Athena's legacy field is turnover in lakh rupees.
    canonical["TURNOVER_LACS"] = pd.to_numeric(
        canonical["TURNOVER_LACS"].astype(str).str.replace(",", "", regex=False),
        errors="coerce"
    ) / 100000.0
    ordered = [
        "SYMBOL", "SERIES", "DATE1", "PREV_CLOSE", "OPEN_PRICE", "HIGH_PRICE",
        "LOW_PRICE", "CLOSE_PRICE", "TTL_TRD_QNTY",
        "TURNOVER_LACS", "NO_OF_TRADES",
    ]
    if "LAST_PRICE" in canonical.columns:
        ordered.insert(8, "LAST_PRICE")
    if "ISIN" in canonical.columns:
        ordered.append("ISIN")
    canonical = canonical[ordered + ["AVG_PRICE", "DELIV_QTY", "DELIV_PER"]]
    output = canonical.to_csv(index=False).encode("utf-8")
    fields, count = validate_full_bhavcopy(output, expected)
    return output, fields, count


def validate_source_payload(raw: bytes, expected: date, source_format: str) -> tuple[list[str], int, bytes]:
    """Return canonical CSV bytes after validating the stored original source payload."""
    if source_format == "nse_udiff_zip":
        csv_bytes = extract_udiff_csv(raw)
        canonical, fields, count = udiff_to_legacy_csv(csv_bytes, expected)
        return fields, count, canonical
    fields, count = validate_full_bhavcopy(raw, expected)
    return fields, count, raw


def sme_url(d: date) -> str:
    return f"https://nsearchives.nseindia.com/archives/sme/sme{d:%d%m%Y}.csv"


def save_gzip(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        with gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as gz:
            gz.write(raw)


def save_raw(kind: str, d: date, raw: bytes, extension: str = "csv") -> str:
    rel = Path("data") / "raw" / kind / f"{d:%Y}" / f"{d:%m}" / f"{d:%Y%m%d}.{extension}.gz"
    save_gzip(ROOT / rel, raw)
    return rel.as_posix()


def load_manifest() -> dict[str, Any]:
    if MANIFEST.exists():
        try:
            return json.loads(MANIFEST.read_text(encoding="utf-8"))
        except Exception as exc:
            raise RuntimeError(f"Existing manifest is invalid; refusing to reset historical state: {exc}") from exc
    return {
        "project": "Project Athena",
        "source_policy": "official NSE archive endpoints only",
        "target_sessions": 500,
        "sessions": {},
        "created_utc": datetime.now(timezone.utc).isoformat(),
    }


def norm_rows(raw: bytes, d: date, source_hash: str, source_url: str) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw), dtype=str, encoding="utf-8-sig")
    df.columns = [str(c).strip().upper() for c in df.columns]
    df["EXCHANGE_DATE"] = d.isoformat()
    df["SOURCE_SHA256"] = source_hash
    df["SOURCE_URL"] = source_url
    # Normalize known numeric fields; retain original string columns as raw_*.
    for col in ("PREV_CLOSE", "OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE",
                "CLOSE_PRICE", "AVG_PRICE", "TTL_TRD_QNTY", "TURNOVER_LACS",
                "NO_OF_TRADES", "DELIV_QTY", "DELIV_PER"):
        if col in df.columns:
            df[f"RAW_{col}"] = df[col]
            df[col] = pd.to_numeric(df[col].astype(str).str.replace(",", "", regex=False),
                                    errors="coerce")
    return df


def write_normalized(frames: list[pd.DataFrame]) -> list[str]:
    if not frames:
        return []
    all_df = pd.concat(frames, ignore_index=True, sort=False)
    all_df["EXCHANGE_DATE"] = pd.to_datetime(all_df["EXCHANGE_DATE"], errors="coerce")
    saved = []
    for period, frame in all_df.groupby(all_df["EXCHANGE_DATE"].dt.strftime("%Y-%m"), dropna=True):
        out = NORMALIZED / f"sec_bhavdata_full_{period}.parquet"
        out.parent.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(out, index=False, compression="zstd")
        saved.append(out.relative_to(ROOT).as_posix())
    return saved


def write_reports(manifest: dict[str, Any]) -> None:
    REPORTS.mkdir(parents=True, exist_ok=True)
    dates = sorted(manifest["sessions"])
    rows = []
    for ds in dates:
        rec = manifest["sessions"][ds]
        rows.append({"date": ds, "rows": rec.get("rows", 0),
                     "symbol_count": rec.get("symbol_count", 0),
                     "series_count": rec.get("series_count", 0),
                     "turnover_lacs": rec.get("turnover_lacs"),
                     "sec_sha256": rec.get("sec_sha256"),
                     "sme_downloaded": bool(rec.get("sme_raw_path")),
                     "source": rec.get("sec_url")})
    pd.DataFrame(rows).to_csv(REPORTS / "coverage.csv", index=False)
    target_sessions = int(manifest.get("target_sessions", 500))
    summary = {
        "target_sessions": target_sessions,
        "verified_sessions": len(dates),
        "first_session": dates[0] if dates else None,
        "last_session": dates[-1] if dates else None,
        "complete": len(dates) >= target_sessions,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    (REPORTS / "coverage_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")


def smoke_test(end_date: date) -> int:
    session = make_session()
    errors = []
    # Try the most recent ten weekdays; this handles weekends and exchange holidays.
    for offset in range(0, 15):
        d = end_date - timedelta(days=offset)
        if d.weekday() >= 5 and d.isoformat() not in SPECIAL_TRADING_DATES:
            continue
        url = sec_url(d)
        try:
            raw, status, ctype = request_bytes(session, url)
            if raw is None:
                errors.append({"date": str(d), "url": url, "error": f"archive_not_found_http_{status}"})
                continue
            fields, row_count = validate_full_bhavcopy(raw, d)
            print(json.dumps({"smoke_test": "PASS", "date": str(d), "status": status,
                              "content_type": ctype, "rows": row_count,
                              "fields": fields, "url": url}))
            return 0
        except Exception as exc:
            errors.append({"date": str(d), "url": url, "error": str(exc)})
            if "nse_access_denied" in str(exc) or "non_data_or_access_challenge" in str(exc):
                break
            time.sleep(0.25)
    print(json.dumps({"smoke_test": "FAIL", "end_date": str(end_date), "errors": errors}, indent=2))
    return 2



def clear_date_flags(manifest: dict[str, Any], session_date: str) -> None:
    """Remove stale failure markers once a date has been successfully collected."""
    for field in ("failed_dates", "unavailable_dates", "recovery_events"):
        bucket = manifest.get(field)
        if isinstance(bucket, dict):
            bucket.pop(session_date, None)


def collection_exit_code(session_count: int, target_sessions: int, incremental: bool = False) -> int:
    """Incremental runs persist verified progress; bootstrap requires its full target."""
    return 0 if incremental or session_count >= target_sessions else 3


def collect(target_sessions: int, end_date: date, max_calendar_days: int, start_date: date | None, incremental: bool = False) -> int:
    manifest = load_manifest()
    sessions: dict[str, Any] = manifest.setdefault("sessions", {})
    frames: list[pd.DataFrame] = []
    # Rebuild normalized partitions only from manifest entries whose immutable raw
    # files still exist, match their SHA-256, and pass exchange-date/schema validation.
    # Invalid or missing raw files are removed from the verified-session index so the
    # collector can recover them from NSE instead of silently skipping them.
    session = make_session()
    attempts = 0
    newly_added = 0
    recovery_quota = len(manifest.get("recovery_events", {}))
    incremental_quota = target_sessions + recovery_quota
    for ds, record in list(sessions.items()):
        try:
            expected = date.fromisoformat(ds)
            relative = record.get("sec_raw_path")
            if not relative:
                raise ValueError("manifest_missing_raw_path")
            raw_path = (ROOT / relative).resolve()
            if ROOT.resolve() not in raw_path.parents:
                raise ValueError("raw_path_outside_repository")
            if not raw_path.is_file():
                raise FileNotFoundError(relative)
            raw = gzip.decompress(raw_path.read_bytes())
            actual_hash = sha256(raw)
            if actual_hash != record.get("sec_sha256"):
                raise ValueError("raw_sha256_mismatch")
            source_format = record.get("sec_source_format", "legacy_csv")
            _, _, canonical_csv = validate_source_payload(raw, expected, source_format)
            frames.append(norm_rows(canonical_csv, expected, actual_hash, record.get("sec_url", sec_url(expected))))
        except Exception as exc:
            print(f"RECOVERY REQUIRED {ds}: {exc}", file=sys.stderr)
            manifest.setdefault("recovery_events", {})[ds] = {
                "reason": str(exc), "checked_utc": datetime.now(timezone.utc).isoformat()
            }
            sessions.pop(ds, None)

    cursor = end_date
    oldest = start_date or (end_date - timedelta(days=max_calendar_days))
    while cursor >= oldest and (newly_added < incremental_quota if incremental else len(sessions) < target_sessions):
        d = cursor
        cursor -= timedelta(days=1)
        if (d.weekday() >= 5 and d.isoformat() not in SPECIAL_TRADING_DATES) or d.isoformat() in sessions:
            continue
        attempts += 1
        url = udiff_url(d)
        source_format = "nse_udiff_zip"
        try:
            raw, status, ctype = request_bytes(session, url)
            if raw is None:
                legacy = sec_url(d)
                legacy_raw, legacy_status, legacy_ctype = request_bytes(session, legacy)
                if legacy_raw is None:
                    manifest.setdefault("unavailable_dates", {})[d.isoformat()] = {
                        "url": url, "http_status": status,
                        "fallback_url": legacy, "fallback_http_status": legacy_status,
                        "checked_utc": datetime.now(timezone.utc).isoformat()
                    }
                    print(f"NO REPORT {d}: UDiFF HTTP {status}; legacy HTTP {legacy_status}")
                    time.sleep(0.12)
                    continue
                raw, status, ctype, url = legacy_raw, legacy_status, legacy_ctype, legacy
                source_format = "legacy_csv"
            fields, row_count, canonical_csv = validate_source_payload(raw, d, source_format)
            raw_hash = sha256(raw)
            extension = "zip" if source_format == "nse_udiff_zip" else "csv"
            raw_path = save_raw("sec_bhavdata_full", d, raw, extension=extension)
            df = norm_rows(canonical_csv, d, raw_hash, url)
            symbols = int(df["SYMBOL"].nunique()) if "SYMBOL" in df else 0
            series = int(df["SERIES"].nunique()) if "SERIES" in df else 0
            turnover = None
            if "TURNOVER_LACS" in df:
                turnover = float(df["TURNOVER_LACS"].fillna(0).sum())
            record: dict[str, Any] = {
                "exchange_date": d.isoformat(), "sec_url": url,
                "sec_status": status, "sec_content_type": ctype,
                "sec_raw_path": raw_path, "sec_sha256": raw_hash,
                "sec_source_format": source_format,
                "raw_bytes": len(raw), "rows": row_count,
                "symbol_count": symbols, "series_count": series,
                "turnover_lacs": turnover,
                "validated_columns": fields,
            }
            # SME archive is a separate official series, optional on dates where no SME file exists.
            sm_url = sme_url(d)
            try:
                sm_raw, sm_status, sm_ctype = request_bytes(session, sm_url)
                if sm_raw and not sm_raw.lstrip().startswith(b"<"):
                    sm_hash = sha256(sm_raw)
                    sm_path = save_raw("sme", d, sm_raw)
                    record.update({"sme_url": sm_url, "sme_status": sm_status,
                                   "sme_content_type": sm_ctype, "sme_raw_path": sm_path,
                                   "sme_sha256": sm_hash, "sme_raw_bytes": len(sm_raw)})
                else:
                    record["sme_error"] = "non_csv_response"
            except Exception as sme_exc:
                record["sme_error"] = str(sme_exc)
            sessions[d.isoformat()] = record
            clear_date_flags(manifest, d.isoformat())
            frames.append(df)
            newly_added += 1
            print(f"OK {d} rows={row_count} symbols={symbols} sessions={len(sessions)}/{target_sessions}")
            time.sleep(0.18)
        except Exception as exc:
            if "nse_access_denied" in str(exc) or "non_data_or_access_challenge" in str(exc):
                raise
            # A failed date is recorded but not counted as a trading session.
            manifest.setdefault("failed_dates", {})[d.isoformat()] = {
                "url": url, "error": str(exc), "checked_utc": datetime.now(timezone.utc).isoformat()
            }
            print(f"SKIP {d}: source_format={source_format}; source_url={url}; error={exc}")
            time.sleep(0.12)

    normalized_paths = write_normalized(frames)
    # Incremental runs add a new session without shrinking the configured historical
    # baseline (normally 500). Bootstrap runs set the requested target explicitly.
    if incremental:
        manifest.setdefault("target_sessions", 500)
    else:
        manifest["target_sessions"] = target_sessions
    manifest["universe"] = "all NSE cash market series; SME archive collected separately where available"
    manifest["last_collection"] = {
        "end_date": end_date.isoformat(),
        "attempted_weekdays": attempts,
        "newly_added_sessions": newly_added,
        "verified_sessions_total": len(sessions),
        "normalized_partitions_written": normalized_paths,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    write_reports(manifest)
    print(json.dumps({
        **manifest["last_collection"],
        "target_sessions": int(manifest.get("target_sessions", 500)),
        "coverage_complete": len(sessions) >= int(manifest.get("target_sessions", 500)),
    }, indent=2))
    return collection_exit_code(len(sessions), int(manifest.get("target_sessions", target_sessions)), incremental)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["smoke", "collect"])
    parser.add_argument("--date", default=os.getenv("ATHENA_END_DATE"))
    parser.add_argument("--sessions", type=int, default=int(os.getenv("ATHENA_TARGET_SESSIONS", "500")))
    parser.add_argument("--max-calendar-days", type=int, default=1100)
    parser.add_argument("--start-date", default=None)
    parser.add_argument("--incremental", action="store_true",
                        help="Collect only new sessions inside the supplied date window.")
    args = parser.parse_args()
    end = date.fromisoformat(args.date) if args.date else date.today()
    start = date.fromisoformat(args.start_date) if args.start_date else None
    if args.mode == "smoke":
        return smoke_test(end)
    return collect(args.sessions, end, args.max_calendar_days, start, args.incremental)


if __name__ == "__main__":
    raise SystemExit(main())
