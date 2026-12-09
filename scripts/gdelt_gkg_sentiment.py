#!/usr/bin/env python3
"""Collect point-in-time GDELT GKG article tone and map it to NSE Small/Mid Caps.

GDELT's GKG V2.1 stream provides source-document tone and organization entities.
The collector stores only source metadata, entity match, timestamps and numeric
GDELT measures; it does not download or persist publisher article bodies.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import time
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean, pstdev
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests

from catalyst_intelligence import load_security_master, HEADERS

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_UNIVERSE = ROOT / "dashboard" / "market_cap_universe.json"
DEFAULT_OUTPUT = ROOT / "data" / "sentiment"
GDELT_ROOT = "https://data.gdeltproject.org/gdeltv2"
IST_OFFSET = timezone(timedelta(hours=5, minutes=30))
GKG_COLUMN_COUNT = 27
GKG_ORGANIZATIONS_V1 = 13
GKG_ORGANIZATIONS_V2 = 14
GKG_TONE = 15
LEGAL_SUFFIXES = {
    "LIMITED", "LTD", "PRIVATE", "PVT", "PUBLIC", "PLC", "INC",
    "INCORPORATED", "CORPORATION", "CORP", "COMPANY", "CO",
    "LLP", "LLC", "SA", "AG", "NV",
}
STAMP_RE = re.compile(r"(\d{14})(?:\.translation)?\.gkg\.csv\.zip$", re.I)
FEATURE_VERSION = "gdelt_gkg_tone_v1"
SOURCE_ATTRIBUTION = "Data from the GDELT Project (https://www.gdeltproject.org/)."
MAX_GDELT_BATCH_AGE = timedelta(minutes=60)


def parse_gdelt_stamp(value: str) -> datetime | None:
    try:
        return datetime.strptime(value[:14], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def normalize_org_name(value: str) -> str:
    """Normalize legal suffixes/punctuation while retaining meaningful name tokens."""
    text = re.sub(r"[^A-Z0-9]+", " ", str(value or "").upper())
    tokens = [token for token in text.split() if token not in LEGAL_SUFFIXES]
    return " ".join(tokens).strip()


def load_universe(path: Path) -> dict[str, str]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Market-cap universe must be a JSON object keyed by ticker")
    universe = {
        str(symbol).strip().upper(): str(market_cap).strip()
        for symbol, market_cap in payload.items()
        if str(market_cap).strip() in {"Small Cap", "Mid Cap"}
    }
    if not universe:
        raise ValueError("No Small/Mid Cap tickers found in current universe")
    return universe


def build_company_alias_map(
    universe: dict[str, str],
    security_master: dict[str, dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Map normalized NSE EQ issuer names to unique current-universe securities."""
    aliases: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for security in security_master.values():
        symbol = str(security.get("symbol") or "").strip().upper()
        isin = str(security.get("isin") or "").strip().upper()
        series = str(security.get("series") or "").strip().upper()
        company_name = str(security.get("companyName") or "").strip()
        key = normalize_org_name(company_name)
        if symbol not in universe or series != "EQ" or not isin or not key:
            continue
        aliases[key][isin] = {
            "symbol": symbol,
            "isin": isin,
            "companyName": company_name,
            "marketCapClass": universe[symbol],
        }
    return {key: list(securities.values()) for key, securities in aliases.items()}


def extract_organization_names(v1_field: str, v2_field: str) -> list[str]:
    """Prefer offset-aware GKG 2.1 organizations; fall back to V1 organization names."""
    raw = str(v2_field or "").strip()
    if raw:
        names = []
        for item in raw.split(";"):
            item = item.strip()
            if not item:
                continue
            # V2EnhancedOrganizations entries are NAME,character_offset.
            # rsplit preserves commas that are part of the organization name.
            name = item.rsplit(",", 1)[0].strip()
            if name:
                names.append(name)
        return list(dict.fromkeys(names))
    return list(dict.fromkeys(
        part.strip() for part in str(v1_field or "").split(";") if part.strip()
    ))


def parse_tone_field(value: str) -> tuple[float, float | None, float | None, int | None] | None:
    parts = [part.strip() for part in str(value or "").split(",")]
    if not parts or not parts[0]:
        return None
    try:
        tone = float(parts[0])
    except ValueError:
        return None
    if not math.isfinite(tone) or not -100.0 <= tone <= 100.0:
        return None

    def parse_optional(index: int) -> float | None:
        try:
            result = float(parts[index])
            return result if math.isfinite(result) else None
        except (IndexError, ValueError):
            return None

    word_count = None
    if len(parts) >= 7:
        try:
            candidate = int(float(parts[6]))
            word_count = candidate if candidate >= 0 else None
        except ValueError:
            word_count = None
    return tone, parse_optional(1), parse_optional(2), word_count


def canonical_url(value: str) -> str:
    parsed = urlsplit(str(value or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    tracking = {"fbclid", "gclid", "mc_cid", "mc_eid"}
    query = [
        (key, val) for key, val in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in tracking
    ]
    return urlunsplit((
        parsed.scheme.lower(), parsed.netloc.lower(), parsed.path,
        urlencode(sorted(query)), ""
    ))


def map_organizations_to_security(
    organization_names: list[str],
    alias_map: dict[str, list[dict[str, Any]]],
) -> tuple[dict[str, Any] | None, str | None]:
    """Link only when exactly one unique NSE security is found in the document."""
    matches: dict[str, dict[str, Any]] = {}
    matched_names: list[str] = []
    for organization in organization_names:
        key = normalize_org_name(organization)
        candidates = alias_map.get(key, [])
        if len(candidates) == 1:
            security = candidates[0]
            matches[security["isin"]] = security
            matched_names.append(organization)
        elif len(candidates) > 1:
            return None, "ambiguous_company_name_alias"
    if len(matches) == 1:
        security = next(iter(matches.values()))
        return {
            **security,
            "matchedEntityNames": sorted(set(matched_names)),
        }, None
    if len(matches) > 1:
        return None, "multiple_small_mid_cap_issuers_in_document"
    return None, "no_small_mid_cap_issuer_match"


def parse_gkg_line(
    fields: list[str],
    stream: str,
    alias_map: dict[str, list[dict[str, Any]]],
) -> dict[str, Any] | None:
    if len(fields) < GKG_COLUMN_COUNT:
        return None
    record_id = fields[0].strip()
    if len(record_id) < 14 or not record_id[:14].isdigit():
        return None
    seen_at = parse_gdelt_stamp(record_id[:14])
    try:
        published_at = datetime.strptime(fields[1].strip(), "%Y%m%d%H%M%S").replace(
            tzinfo=timezone.utc
        )
    except (ValueError, IndexError):
        return None
    if seen_at is None or published_at > seen_at:
        return None

    article_url = canonical_url(fields[4])
    if not article_url:
        return None
    tone_values = parse_tone_field(fields[GKG_TONE])
    if tone_values is None:
        return None
    tone, positive, negative, word_count = tone_values

    organization_names = extract_organization_names(
        fields[GKG_ORGANIZATIONS_V1], fields[GKG_ORGANIZATIONS_V2]
    )
    security, match_error = map_organizations_to_security(organization_names, alias_map)
    if security is None:
        return None
    source = fields[3].strip() or urlsplit(article_url).hostname or "unknown"
    event_id = record_id + ":" + security["isin"]
    return {
        "eventId": event_id,
        "gkgRecordId": record_id,
        "stream": stream,
        "sourceCommonName": source,
        "sourceHost": urlsplit(article_url).hostname or source,
        "sourceUrl": article_url,
        "publishedAt": published_at.isoformat(),
        "seenAt": seen_at.isoformat(),
        "availableAt": max(published_at, seen_at).isoformat(),
        "companySymbol": security["symbol"],
        "companyIsin": security["isin"],
        "companyName": security["companyName"],
        "marketCapClass": security["marketCapClass"],
        "matchedEntityNames": security["matchedEntityNames"],
        "documentTone": tone,
        "positiveScore": positive,
        "negativeScore": negative,
        "wordCount": word_count,
        "toneMethod": "GDELT GKG V1.5TONE document-level tone",
    }


def parse_gkg_zip(
    payload: bytes,
    stream: str,
    alias_map: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        members = [name for name in archive.namelist() if not name.endswith("/")]
        if len(members) != 1:
            raise ValueError("Expected exactly one GKG data file in the ZIP")
        with archive.open(members[0]) as raw:
            text = io.TextIOWrapper(raw, encoding="utf-8", errors="replace", newline="")
            reader = csv.reader(text, delimiter="\t")
            for fields in reader:
                row = parse_gkg_line(fields, stream, alias_map)
                if row is not None:
                    rows.append(row)
    return rows


def latest_gkg_batch(session: requests.Session, stream: str, timeout: int = 30) -> datetime:
    filename = "lastupdate.txt" if stream == "english" else "lastupdate-translation.txt"
    response = session.get(f"{GDELT_ROOT}/{filename}", timeout=(10, timeout))
    response.raise_for_status()
    for line in response.text.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        match = STAMP_RE.search(parts[2])
        if match:
            stamp = parse_gdelt_stamp(match.group(1))
            if stamp is not None:
                return stamp
    raise ValueError(f"No GKG ZIP URL found in {filename}")


def gkg_url(stream: str, stamp: datetime) -> str:
    filename = stamp.strftime("%Y%m%d%H%M%S")
    if stream == "translation":
        filename += ".translation"
    return f"{GDELT_ROOT}/{filename}.gkg.csv.zip"


def _floor_15m(value: datetime) -> datetime:
    value = value.astimezone(timezone.utc).replace(second=0, microsecond=0)
    return value.replace(minute=(value.minute // 15) * 15)


def collect(
    universe_path: Path = DEFAULT_UNIVERSE,
    output_dir: Path = DEFAULT_OUTPUT,
    bootstrap_hours: int = 8,
    max_slots_per_stream: int = 320,
    include_translation: bool = False,
    timeout: int = 60,
    session: requests.Session | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    if bootstrap_hours < 1 or max_slots_per_stream < 1:
        raise ValueError("bootstrap_hours and max_slots_per_stream must be positive")
    current = (now or datetime.now(timezone.utc))
    if current.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    current = current.astimezone(timezone.utc)

    universe = load_universe(universe_path)
    client = session or requests.Session()
    client.headers.update(HEADERS)
    by_name, _ = load_security_master(client)
    alias_map = build_company_alias_map(universe, by_name)

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    events_path = output_dir / "gdelt_events.jsonl"
    manifest_path = output_dir / "gdelt_manifest.json"

    existing_ids: set[str] = set()
    if events_path.exists():
        for line_number, line in enumerate(events_path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                existing_ids.add(str(json.loads(line)["eventId"]))
            except (json.JSONDecodeError, KeyError) as exc:
                raise ValueError(f"Invalid GDELT event ledger at line {line_number}") from exc

    prior_manifest = {}
    if manifest_path.is_file():
        prior_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    stream_state = prior_manifest.get("streams", {})
    status: dict[str, Any] = {}
    fresh_rows: list[dict[str, Any]] = []
    streams = ("english", "translation") if include_translation else ("english",)
    for stream in streams:
        try:
            latest = latest_gkg_batch(client, stream, timeout=30)
        except (requests.RequestException, ValueError) as exc:
            status[stream] = {
                "status": "error",
                "downloadedSlots": 0,
                "matchedCompanyArticles": 0,
                "errors": [{"error": type(exc).__name__}],
            }
            continue
        last_processed = parse_gdelt_stamp(
            str(stream_state.get(stream, {}).get("lastProcessedBatch") or "")
        )
        coverage_start = parse_gdelt_stamp(
            str(stream_state.get(stream, {}).get("coverageStartBatch") or "")
        )
        if coverage_start is None and last_processed is not None:
            # Older manifests did not track contiguous lookback. Fail closed
            # by treating the earliest provable point as the warm-up start.
            coverage_start = last_processed
        if last_processed is None:
            start = _floor_15m(latest - timedelta(hours=bootstrap_hours))
        else:
            start = last_processed + timedelta(minutes=15)
        if start > latest:
            slots: list[datetime] = []
        else:
            total_slots = int((latest - start).total_seconds() // 900) + 1
            if total_slots > max_slots_per_stream:
                raise ValueError(
                    f"{stream} backlog is {total_slots} slots, above the safe cap "
                    f"{max_slots_per_stream}; refusing an unbounded bootstrap"
                )
            slots = [start + timedelta(minutes=15 * i) for i in range(total_slots)]

        last_good = last_processed
        missing_slot = None
        errors: list[dict[str, str]] = []
        stream_rows = 0
        downloaded_slots = 0
        for slot in slots:
            url = gkg_url(stream, slot)
            try:
                response = client.get(url, timeout=(10, timeout))
                if response.status_code == 404:
                    missing_slot = slot.strftime("%Y%m%d%H%M%S")
                    errors.append({"batch": missing_slot, "error": "not_yet_available"})
                    break
                response.raise_for_status()
                parsed = parse_gkg_zip(response.content, stream, alias_map)
                fresh = [row for row in parsed if row["eventId"] not in existing_ids]
                fresh_rows.extend(fresh)
                existing_ids.update(row["eventId"] for row in fresh)
                stream_rows += len(fresh)
                downloaded_slots += 1
                last_good = slot
                if coverage_start is None:
                    coverage_start = slot
                # GDELT publishes at 15-minute cadence; keep downloads polite.
                time.sleep(0.1)
            except (requests.RequestException, zipfile.BadZipFile, ValueError) as exc:
                missing_slot = slot.strftime("%Y%m%d%H%M%S")
                errors.append({"batch": missing_slot, "error": type(exc).__name__})
                break

        status[stream] = {
            "latestAvailableBatch": latest.strftime("%Y%m%d%H%M%S"),
            "lastProcessedBatch": last_good.strftime("%Y%m%d%H%M%S") if last_good else None,
            "coverageStartBatch": coverage_start.strftime("%Y%m%d%H%M%S") if coverage_start else None,
            "downloadedSlots": downloaded_slots,
            "matchedCompanyArticles": stream_rows,
            "firstUnavailableOrFailedBatch": missing_slot,
            "errors": errors,
            "status": "partial" if errors else "ok",
        }
        stream_state[stream] = {
            "lastProcessedBatch": last_good.strftime("%Y%m%d%H%M%S") if last_good else None,
            "coverageStartBatch": coverage_start.strftime("%Y%m%d%H%M%S") if coverage_start else None,
        }

    if fresh_rows:
        with events_path.open("a", encoding="utf-8") as handle:
            for row in fresh_rows:
                handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    manifest = {
        "schemaVersion": 1,
        "featureVersion": FEATURE_VERSION,
        "updatedAt": current.isoformat(),
        "provider": "GDELT Project",
        "sourceAttribution": SOURCE_ATTRIBUTION,
        "streams": stream_state,
        "streamStatus": status,
        "newCompanyLinkedRecords": len(fresh_rows),
        "ledgerRecordCount": len(existing_ids),
        "issuerMatchPolicy": "Exact normalized organization-name match to one current NSE EQ Small/Mid Cap security; multi-issuer documents excluded.",
        "timestampPolicy": "publishedAt from GKG V2.1DATE; seenAt from GKGRECORDID batch timestamp; availableAt=max(publishedAt,seenAt).",
        "storagePolicy": "No publisher article body or headline is stored; only source URL/name, entity match, timestamps, GDELT tone and numeric document measures.",
    }
    temp = manifest_path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(manifest_path)
    return manifest


def build_payload(
    events: list[dict[str, Any]],
    universe: dict[str, str],
    as_of: datetime,
    manifest: dict[str, Any],
) -> dict[str, Any]:
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    cutoff = as_of.astimezone(timezone.utc)
    by_symbol: dict[str, list[dict[str, Any]]] = {symbol: [] for symbol in universe}
    deduped: dict[str, dict[str, Any]] = {}
    for row in events:
        symbol = str(row.get("companySymbol") or "").upper()
        if symbol not in universe:
            continue
        available_at = parse_iso(row.get("availableAt"))
        if available_at is None or available_at > cutoff:
            continue
        url = canonical_url(str(row.get("sourceUrl") or ""))
        if not url:
            continue
        current = deduped.get(url)
        preference = (0 if row.get("stream") == "english" else 1, available_at)
        if current is None:
            deduped[url] = row
        else:
            current_at = parse_iso(current["availableAt"]) or datetime.max.replace(tzinfo=timezone.utc)
            current_preference = (
                0 if current.get("stream") == "english" else 1, current_at
            )
            if preference < current_preference:
                deduped[url] = row

    for row in deduped.values():
        by_symbol[str(row["companySymbol"])].append(row)

    local_date = cutoff.astimezone(IST_OFFSET).date().isoformat()
    previous_24h = cutoff - timedelta(hours=24)
    previous_5d = cutoff - timedelta(days=5)
    prior_start = cutoff - timedelta(days=6)

    stock_rows = []
    for symbol in sorted(universe):
        rows = by_symbol[symbol]
        rows_24h = [r for r in rows if parse_iso(r["availableAt"]) >= previous_24h]
        rows_5d = [r for r in rows if parse_iso(r["availableAt"]) >= previous_5d]
        prior_5d = [
            r for r in rows
            if prior_start <= parse_iso(r["availableAt"]) < previous_24h
        ]
        tones_24h = [float(r["documentTone"]) for r in rows_24h]
        tones_5d = [float(r["documentTone"]) for r in rows_5d]
        prior_tones = [float(r["documentTone"]) for r in prior_5d]
        recent = max(rows_5d, key=lambda r: r["availableAt"]) if rows_5d else None
        stock_rows.append({
            "symbol": symbol,
            "marketCapClass": universe[symbol],
            "coverageStatus": "media_news_available" if rows_5d else "no_confident_media_news",
            "articleCount24h": len(rows_24h),
            "articleCount5d": len(rows_5d),
            "distinctSources5d": len({r["sourceHost"] for r in rows_5d}),
            "meanDocumentTone24h": round(mean(tones_24h), 6) if tones_24h else None,
            "meanDocumentTone5d": round(mean(tones_5d), 6) if tones_5d else None,
            "documentToneDelta24hVsPrior5d": (
                round(mean(tones_24h) - mean(prior_tones), 6)
                if tones_24h and prior_tones else None
            ),
            "documentToneDispersion5d": round(pstdev(tones_5d), 6) if tones_5d else None,
            "positiveToneShare5d": (
                round(sum(tone > 0 for tone in tones_5d) / len(tones_5d), 6)
                if tones_5d else None
            ),
            "negativeToneShare5d": (
                round(sum(tone < 0 for tone in tones_5d) / len(tones_5d), 6)
                if tones_5d else None
            ),
            "meanWordCount5d": (
                round(mean([int(r["wordCount"]) for r in rows_5d if r.get("wordCount") is not None]), 2)
                if any(r.get("wordCount") is not None for r in rows_5d) else None
            ),
            "latestArticlePublishedAt": recent["publishedAt"] if recent else None,
            "latestArticleAvailableAt": recent["availableAt"] if recent else None,
            "recentEvidence": [
                {
                    "source": r["sourceCommonName"],
                    "sourceUrl": r["sourceUrl"],
                    "publishedAt": r["publishedAt"],
                    "availableAt": r["availableAt"],
                    "documentTone": r["documentTone"],
                    "wordCount": r["wordCount"],
                    "toneProvider": "GDELT",
                }
                for r in sorted(rows_5d, key=lambda item: item["availableAt"], reverse=True)[:3]
            ],
        })

    stream_status = manifest.get("streamStatus", {})
    english = stream_status.get("english", {})
    translated = stream_status.get("translation", {})
    manifest_time = parse_iso(manifest.get("updatedAt"))
    coverage_start = parse_gdelt_stamp(
        str(english.get("coverageStartBatch")
            or manifest.get("streams", {}).get("english", {}).get("coverageStartBatch")
            or "")
    )
    six_day_lookback_complete = bool(
        coverage_start and coverage_start <= cutoff - timedelta(days=6)
    )
    latest_batch = parse_gdelt_stamp(str(english.get("latestAvailableBatch") or ""))
    latest_batch_age = cutoff - latest_batch if latest_batch else None
    latest_batch_fresh = bool(
        latest_batch_age is not None
        and timedelta(0) <= latest_batch_age <= MAX_GDELT_BATCH_AGE
    )
    fresh_manifest = bool(
        manifest_time and manifest_time <= cutoff
        and cutoff - manifest_time <= timedelta(hours=6)
        and manifest_time.astimezone(IST_OFFSET).date().isoformat() == local_date
        and english.get("status") == "ok"
        and int(english.get("downloadedSlots", 0)) > 0
        and latest_batch_fresh
        and latest_batch is not None
        and manifest_time is not None
        and latest_batch <= manifest_time
        and six_day_lookback_complete
    )
    covered = [row for row in stock_rows if row["coverageStatus"] == "media_news_available"]
    return {
        "schemaVersion": 1,
        "featureVersion": FEATURE_VERSION,
        "status": "available" if covered else "no_confident_media_news",
        "researchOnly": True,
        "sourceAttribution": SOURCE_ATTRIBUTION,
        "forecastDate": local_date,
        "forecastCutoff": cutoff.isoformat(),
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "universe": {
            "smallMidCapSymbols": len(universe),
            "smallCapSymbols": sum(value == "Small Cap" for value in universe.values()),
            "midCapSymbols": sum(value == "Mid Cap" for value in universe.values()),
        },
        "coverage": {
            "symbolsWithMediaNews5d": len(covered),
            "symbolsWithoutConfidentMediaNews5d": len(stock_rows) - len(covered),
            "coveragePct5d": round(100 * len(covered) / max(1, len(stock_rows)), 2),
            "deduplicatedCompanyArticles": len(deduped),
            "englishBatchesDownloaded": int(english.get("downloadedSlots", 0)),
            "translationBatchesDownloaded": int(translated.get("downloadedSlots", 0)),
        },
        "collection": {
            "manifestUpdatedAt": manifest_time.isoformat() if manifest_time else None,
            "manifestFreshForForecastDate": bool(
                manifest_time and manifest_time <= cutoff
                and cutoff - manifest_time <= timedelta(hours=6)
                and manifest_time.astimezone(IST_OFFSET).date().isoformat() == local_date
            ),
            "historyCoverageStartAt": coverage_start.isoformat() if coverage_start else None,
            "latestAvailableBatchAt": latest_batch.isoformat() if latest_batch else None,
            "latestBatchAgeSeconds": (
                int(latest_batch_age.total_seconds()) if latest_batch_age is not None else None
            ),
            "latestBatchFresh": latest_batch_fresh,
            "latestBatchMaxAgeSeconds": int(MAX_GDELT_BATCH_AGE.total_seconds()),
            "sixDayLookbackComplete": six_day_lookback_complete,
            "dailySnapshotEligible": fresh_manifest,
        },
        "methodology": {
            "source": "GDELT Global Knowledge Graph 2.1",
            "tone": "GDELT V1.5TONE document-level average tone, range [-100, 100]; common values usually [-10, 10].",
            "entityLink": "V2EnhancedOrganizations/V1Organizations exact normalized NSE EQ issuer-name match.",
            "multiIssuerRule": "Exclude documents matching more than one unique current Small/Mid Cap ISIN.",
            "timestampRule": "V2.1DATE is publisher date; first 14 digits of GKGRECORDID provide GDELT batch/seen time; availableAt=max(publishedAt,seenAt).",
            "textStorage": "No publisher article body or headline is retained.",
            "missingNewsPolicy": "No confident company-linked media item means null features, not neutral tone.",
        },
        "rows": stock_rows,
    }


def build(
    universe_path: Path = DEFAULT_UNIVERSE,
    output_dir: Path = DEFAULT_OUTPUT,
    as_of: datetime | None = None,
) -> dict[str, Any]:
    output_dir = Path(output_dir)
    event_path = output_dir / "gdelt_events.jsonl"
    manifest_path = output_dir / "gdelt_manifest.json"
    events = []
    if event_path.exists():
        for line_number, line in enumerate(event_path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Malformed GDELT event ledger at line {line_number}") from exc
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    payload = build_payload(events, load_universe(universe_path), as_of or datetime.now(timezone.utc), manifest)
    current_path = output_dir / "gdelt_current.json"
    temp = current_path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temp.replace(current_path)
    daily_path = output_dir / "gdelt_daily" / f"{payload['forecastDate']}.json"
    if payload["collection"]["dailySnapshotEligible"] and not daily_path.exists():
        daily_path.parent.mkdir(parents=True, exist_ok=True)
        temp = daily_path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        temp.replace(daily_path)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe", type=Path, default=DEFAULT_UNIVERSE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--bootstrap-hours", type=int, default=8)
    parser.add_argument("--max-slots-per-stream", type=int, default=320)
    parser.add_argument(
        "--include-translation",
        action="store_true",
        help="Also ingest the separate GDELT translingual stream; increases download volume.",
    )
    parser.add_argument("--skip-collect", action="store_true")
    args = parser.parse_args()

    if not args.skip_collect:
        manifest = collect(
            args.universe, args.output_dir,
            bootstrap_hours=args.bootstrap_hours,
            max_slots_per_stream=args.max_slots_per_stream,
            include_translation=args.include_translation,
        )
    else:
        manifest = None
    payload = build(args.universe, args.output_dir)
    print(json.dumps({
        "status": payload["status"],
        "forecastDate": payload["forecastDate"],
        "universeCount": payload["universe"]["smallMidCapSymbols"],
        "symbolsWithMediaNews5d": payload["coverage"]["symbolsWithMediaNews5d"],
        "coveragePct5d": payload["coverage"]["coveragePct5d"],
        "englishBatchesDownloaded": payload["coverage"]["englishBatchesDownloaded"],
        "translationBatchesDownloaded": payload["coverage"]["translationBatchesDownloaded"],
        "dailySnapshotEligible": payload["collection"]["dailySnapshotEligible"],
        "sixDayLookbackComplete": payload["collection"]["sixDayLookbackComplete"],
        "historyCoverageStartAt": payload["collection"]["historyCoverageStartAt"],
        "sourceAttribution": payload["sourceAttribution"],
    }, indent=2))
    return 0 if manifest is not None and payload["collection"]["dailySnapshotEligible"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
