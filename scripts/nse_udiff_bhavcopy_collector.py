#!/usr/bin/env python3
"""Audit-only downloader for NSE UDiFF CM bhavcopy rows, keyed by exact ISIN.

This is a separate public-exchange source. It must never be written into the
Upstox private corpus or admitted to the Upstox-only training preflight.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pandas as pd
import requests

UDIFF_START = date(2024, 7, 8)
UDIFF_URL_TEMPLATE = (
    "https://nsearchives.nseindia.com/content/cm/"
    "BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip"
)
NSE_REPORTS_PAGE = "https://www.nseindia.in/all-reports"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0.0.0 Safari/537.36"
)
ISIN_RE = re.compile(r"^INE[A-Z0-9]{9}$")
OUTPUT_COLUMNS = [
    "date", "isin", "symbol", "series", "instrument_type",
    "open", "high", "low", "close", "volume", "traded_value", "trades",
    "data_provider", "source_url", "source_file_sha256", "retrieved_at",
]


class NSEArchiveAccessError(RuntimeError):
    """NSE archive is blocking the client or its rate limits are active."""


class RateLimiter:
    def __init__(self, min_interval: float = 2.0, clock=time.monotonic, sleeper=time.sleep):
        self.min_interval = float(min_interval)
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


def sha256(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def parse_date(value: str, label: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be YYYY-MM-DD") from exc


def validate_range(from_date: str, to_date: str) -> tuple[date, date]:
    start, end = parse_date(from_date, "from_date"), parse_date(to_date, "to_date")
    if start > end:
        raise ValueError("from_date must not be after to_date")
    if start < UDIFF_START:
        raise ValueError(f"UDiFF ISIN bhavcopy starts {UDIFF_START.isoformat()}; legacy format needs a separate parser")
    if (end - start).days > 3653:
        raise ValueError("NSE archive range must not exceed approximately one decade")
    return start, end


def normalize_isins(values: list[str]) -> list[str]:
    result = sorted({str(value).strip().upper() for value in values if str(value).strip()})
    invalid = [value for value in result if not ISIN_RE.fullmatch(value)]
    if invalid:
        raise ValueError(f"Invalid ISIN(s): {', '.join(invalid[:5])}")
    if not result:
        raise ValueError("At least one target ISIN is required")
    return result


def _read_csv_from_zip(blob: bytes) -> tuple[pd.DataFrame, str]:
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            csv_names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
            if len(csv_names) != 1:
                raise ValueError(f"Expected one CSV in NSE zip, found {len(csv_names)}")
            csv_name = csv_names[0]
            raw = archive.read(csv_name)
    except zipfile.BadZipFile as exc:
        raise ValueError("NSE bhavcopy response is not a valid ZIP archive") from exc

    frame = pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False)
    frame.columns = [str(column).strip() for column in frame.columns]
    for column in frame.columns:
        if frame[column].dtype == object:
            frame[column] = frame[column].astype(str).str.strip()
    required = {
        "TradDt", "Sgmt", "Src", "ISIN", "TckrSymb", "SctySrs",
        "OpnPric", "HghPric", "LwPric", "ClsPric", "TtlTradgVol",
    }
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"UDiFF CSV missing required column(s): {', '.join(missing)}")
    return frame, csv_name


def parse_trade_date(value: Any) -> date | None:
    """Parse NSE trade dates without applying day-first rules to ISO strings."""
    text = str(value).strip()
    if not text:
        return None
    try:
        if re.fullmatch(r"\\d{4}-\\d{2}-\\d{2}", text):
            return date.fromisoformat(text)
    except ValueError:
        return None
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def parse_udiff_bhavcopy(
    blob: bytes,
    requested_date: date,
    target_isins: list[str],
    source_url: str,
    retrieved_at: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Parse one UDiFF archive, rejecting stale copies and enforcing exact ISIN/date."""
    targets = set(normalize_isins(target_isins))
    frame, csv_name = _read_csv_from_zip(blob)
    file_digest = sha256(blob)

    parsed_dates = frame["TradDt"].map(parse_trade_date)
    frame = frame.assign(_trad_date=parsed_dates)
    observed_dates = sorted({value.isoformat() for value in frame["_trad_date"].dropna()})
    requested_text = requested_date.isoformat()
    if requested_date not in set(frame["_trad_date"].dropna()):
        return [], {
            "status": "stale_copy",
            "requested_date": requested_text,
            "observed_dates": observed_dates[:5],
            "csv_file": csv_name,
            "source_file_sha256": file_digest,
            "rows": 0,
        }

    rows = frame[
        (frame["_trad_date"] == requested_date)
        & (frame["Sgmt"].str.upper() == "CM")
        & (frame["Src"].str.upper() == "NSE")
        & (frame["ISIN"].str.upper().isin(targets))
    ].copy()

    retrieved = retrieved_at or datetime.now(timezone.utc).isoformat()
    parsed: list[dict[str, Any]] = []
    for row in rows.to_dict(orient="records"):
        isin = str(row["ISIN"]).strip().upper()
        try:
            open_price = float(row["OpnPric"])
            high = float(row["HghPric"])
            low = float(row["LwPric"])
            close = float(row["ClsPric"])
            volume = int(float(row["TtlTradgVol"]))
        except (TypeError, ValueError, OverflowError):
            continue
        if min(open_price, high, low, close) <= 0 or volume <= 0:
            continue
        if low > min(open_price, close) or high < max(open_price, close) or low > high:
            continue

        traded_value = None
        if "TtlTrfVal" in row and str(row["TtlTrfVal"]).strip():
            try:
                traded_value = float(row["TtlTrfVal"])
            except (TypeError, ValueError, OverflowError):
                traded_value = None
        trades = None
        if "TtlNbOfTxsExctd" in row and str(row["TtlNbOfTxsExctd"]).strip():
            try:
                trades = int(float(row["TtlNbOfTxsExctd"]))
            except (TypeError, ValueError, OverflowError):
                trades = None

        parsed.append({
            "date": requested_text,
            "isin": isin,
            "symbol": str(row["TckrSymb"]).strip().upper(),
            "series": str(row["SctySrs"]).strip().upper(),
            "instrument_type": str(row.get("FinInstrmTp") or "").strip().upper(),
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "traded_value": traded_value,
            "trades": trades,
            "data_provider": "NSE_UDIFF_CM_BHAVCOPY",
            "source_url": source_url,
            "source_file_sha256": file_digest,
            "retrieved_at": retrieved,
        })

    keys = [(row["isin"], row["series"]) for row in parsed]
    if len(keys) != len(set(keys)):
        raise ValueError(f"Duplicate ISIN/series rows in NSE UDiFF file for {requested_text}")
    return parsed, {
        "status": "ok" if parsed else "no_target_rows",
        "requested_date": requested_text,
        "observed_dates": observed_dates[:5],
        "csv_file": csv_name,
        "source_file_sha256": file_digest,
        "rows": len(parsed),
        "target_isins_found": sorted({row["isin"] for row in parsed}),
    }


def request_udiff_archive(
    session: requests.Session,
    requested_date: date,
    limiter: RateLimiter,
    timeout: int = 45,
    max_retries: int = 3,
) -> tuple[bytes | None, str, str]:
    url = UDIFF_URL_TEMPLATE.format(ymd=requested_date.strftime("%Y%m%d"))
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/zip,application/octet-stream,*/*",
        "Referer": NSE_REPORTS_PAGE,
    }
    for attempt in range(max_retries):
        limiter.wait()
        try:
            response = session.get(url, headers=headers, timeout=timeout)
        except requests.RequestException as exc:
            if attempt + 1 >= max_retries:
                return None, "network_error:" + type(exc).__name__, url
            time.sleep(min(2 ** (attempt + 1), 12))
            continue
        if response.status_code == 404:
            return None, "no_file", url
        if response.status_code in {403, 429}:
            if attempt + 1 >= max_retries:
                raise NSEArchiveAccessError(
                    f"NSE archive access blocked after retries (HTTP {response.status_code}); stopped to avoid further requests"
                )
            time.sleep(min(2 ** (attempt + 1), 12))
            continue
        if response.status_code >= 500:
            if attempt + 1 >= max_retries:
                return None, f"http_{response.status_code}", url
            time.sleep(min(2 ** (attempt + 1), 12))
            continue
        if not response.ok:
            return None, f"http_{response.status_code}", url
        return response.content, "downloaded", url
    return None, "retry_exhausted", url


def collect_nse_udiff_archive(
    *,
    target_isins: list[str],
    from_date: str,
    to_date: str,
    output_dir: Path,
    session: requests.Session | None = None,
    limiter: RateLimiter | None = None,
) -> dict[str, Any]:
    start, end = validate_range(from_date, to_date)
    targets = normalize_isins(target_isins)
    session = session or requests.Session()
    limiter = limiter or RateLimiter()
    session.headers.update({"User-Agent": USER_AGENT})

    all_rows: list[dict[str, Any]] = []
    file_audits: list[dict[str, Any]] = []
    request_days = 0
    session_file_days = 0
    missing_file_days = 0
    stale_file_days = 0
    failed_file_days = 0

    cursor = start
    while cursor <= end:
        if cursor.weekday() < 5:
            request_days += 1
            try:
                blob, request_status, url = request_udiff_archive(session, cursor, limiter)
            except NSEArchiveAccessError as exc:
                failed_file_days += 1
                file_audits.append({
                    "requested_date": cursor.isoformat(),
                    "status": "access_blocked",
                    "error": str(exc),
                })
                break
            if blob is None:
                if request_status == "no_file":
                    missing_file_days += 1
                else:
                    failed_file_days += 1
                file_audits.append({
                    "requested_date": cursor.isoformat(),
                    "status": request_status,
                    "url": url,
                })
            else:
                try:
                    day_rows, audit = parse_udiff_bhavcopy(
                        blob, cursor, targets, url
                    )
                    audit["url"] = url
                    file_audits.append(audit)
                    if audit["status"] == "stale_copy":
                        stale_file_days += 1
                    else:
                        session_file_days += 1
                        all_rows.extend(day_rows)
                except Exception as exc:
                    failed_file_days += 1
                    file_audits.append({
                        "requested_date": cursor.isoformat(),
                        "status": "parse_error",
                        "url": url,
                        "error": type(exc).__name__ + ":" + str(exc)[:240],
                        "source_file_sha256": sha256(blob),
                    })
        if request_days and (request_days % 25 == 0 or cursor == end):
            print(
                f"NSE UDiFF archive progress: weekday files checked={request_days}; "
                f"valid session files={session_file_days}; "
                f"rows collected={len(all_rows)}; "
                f"ISINs found={len({row['isin'] for row in all_rows})}/{len(targets)}; "
                f"missing files={missing_file_days}; "
                f"stale copies rejected={stale_file_days}; "
                f"failed files={failed_file_days}",
                flush=True,
            )
        cursor += timedelta(days=1)

    frame = pd.DataFrame(all_rows, columns=OUTPUT_COLUMNS)
    if not frame.empty:
        frame = frame.sort_values(["isin", "date", "series"]).drop_duplicates(
            ["isin", "date", "series"], keep="last"
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    parquet_path = output_dir / "nse_udiff_candles.parquet"
    frame.to_parquet(parquet_path, index=False, compression="zstd")

    per_isin: dict[str, dict[str, Any]] = {}
    for isin in targets:
        subset = frame[frame["isin"] == isin] if not frame.empty else frame
        per_isin[isin] = {
            "rows": int(len(subset)),
            "first_date": str(subset["date"].min()) if not subset.empty else None,
            "last_date": str(subset["date"].max()) if not subset.empty else None,
            "symbols": sorted(set(subset["symbol"])) if not subset.empty else [],
            "series": sorted(set(subset["series"])) if not subset.empty else [],
        }

    found_isins = [isin for isin, info in per_isin.items() if info["rows"] > 0]
    manifest = {
        "schema_version": 1,
        "status": "observed" if all_rows else "no_target_rows",
        "data_provider": "NSE_UDIFF_CM_BHAVCOPY",
        "source_reports_page": NSE_REPORTS_PAGE,
        "source_url_template": UDIFF_URL_TEMPLATE,
        "source_format": "UDiFF CM Bhavcopy Final ZIP/CSV",
        "from_date": from_date,
        "to_date": to_date,
        "target_isins": targets,
        "target_isin_count": len(targets),
        "target_isins_with_rows": len(found_isins),
        "target_isins_without_rows": sorted(set(targets) - set(found_isins)),
        "rows": int(len(frame)),
        "requested_weekdays": request_days,
        "downloaded_session_files": session_file_days,
        "missing_or_unpublished_files": missing_file_days,
        "stale_previous_session_files": stale_file_days,
        "failed_or_unparseable_files": failed_file_days,
        "per_isin": per_isin,
        "training_eligible": False,
        "training_blocker": "Public NSE exchange rows are kept in a separate provenance layer and are not eligible for Athena's Upstox-only private-use training gate.",
        "candles_file": parquet_path.name,
        "candles_file_sha256": sha256(parquet_path.read_bytes()),
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "file_audits": file_audits,
    }
    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": manifest["status"],
        "target_isins": len(targets),
        "target_isins_with_rows": len(found_isins),
        "rows": len(frame),
        "downloaded_session_files": session_file_days,
        "missing_or_unpublished_files": missing_file_days,
        "stale_previous_session_files": stale_file_days,
        "failed_or_unparseable_files": failed_file_days,
        "manifest": str(manifest_path),
        "training_eligible": False,
    }, indent=2))
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-manifest", type=Path)
    parser.add_argument("--isins", default="", help="Comma-separated exact ISINs; overrides --input-manifest")
    parser.add_argument("--from-date", default="2024-11-12")
    parser.add_argument("--to-date", required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("build/nse-udiff-probe"))
    parser.add_argument("--min-interval", type=float, default=2.0)
    args = parser.parse_args()

    if args.isins.strip():
        targets = [value.strip() for value in args.isins.split(",") if value.strip()]
    elif args.input_manifest and args.input_manifest.is_file():
        source = json.loads(args.input_manifest.read_text(encoding="utf-8"))
        targets = source.get("current_instrument_master_misses", [])
    else:
        print("Provide --isins or an existing --input-manifest.", file=sys.stderr)
        return 2
    try:
        collect_nse_udiff_archive(
            target_isins=targets,
            from_date=args.from_date,
            to_date=args.to_date,
            output_dir=args.output_dir,
            limiter=RateLimiter(min_interval=args.min_interval),
        )
    except Exception as exc:
        print(f"NSE UDiFF archive collection failed: {type(exc).__name__}: {str(exc)[:240]}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
