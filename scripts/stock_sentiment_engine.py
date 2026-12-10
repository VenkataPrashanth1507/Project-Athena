#!/usr/bin/env python3
"""Build point-in-time VADER sentiment features for Athena's small/mid-cap universe.

This is a research-only feature builder. It consumes the official NSE disclosure
ledger and never turns missing news or uncertain issuer matches into neutral
company sentiment.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean, pstdev
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

try:
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
except ImportError:  # Permit import and unit tests without the optional runtime package.
    SentimentIntensityAnalyzer = None  # type: ignore[assignment,misc]

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EVENTS = ROOT / "data" / "catalysts" / "events.jsonl"
DEFAULT_UNIVERSE = ROOT / "dashboard" / "market_cap_universe.json"
DEFAULT_OUTPUT = ROOT / "data" / "sentiment"
IST = ZoneInfo("Asia/Kolkata")
VALID_MATCH_STATUSES = {
    "exact_company_name",
    "company_name_in_title",
    "single_symbol_token",
}
SYMBOL_RE = re.compile(r"^[A-Z0-9&.-]{1,30}$")
FEATURE_VERSION = "sentiment_v1"


def parse_timestamp(value: Any) -> datetime | None:
    """Parse an ISO timestamp into UTC. Naive values are rejected as ambiguous."""
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read an append-only JSONL event ledger and fail on malformed records."""
    path = Path(path)
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in {path} line {line_number}") from exc
        if not isinstance(row, dict):
            raise ValueError(f"Non-object event in {path} line {line_number}")
        rows.append(row)
    return rows


def load_universe(path: Path) -> dict[str, str]:
    """Load current NSE market-cap classifications; keep only Small/Mid Cap tickers."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Market-cap universe must be a JSON object keyed by ticker")
    universe: dict[str, str] = {}
    for raw_symbol, raw_class in payload.items():
        symbol = str(raw_symbol).strip().upper()
        market_cap_class = str(raw_class).strip()
        if SYMBOL_RE.fullmatch(symbol) and market_cap_class in {"Small Cap", "Mid Cap"}:
            universe[symbol] = market_cap_class
    if not universe:
        raise ValueError("Market-cap universe contains no Small/Mid Cap securities")
    return universe


def _article_text(event: dict[str, Any]) -> str:
    title = str(event.get("title") or "").strip()
    description = str(event.get("description") or "").strip()
    return " ".join(part for part in (title, description) if part).strip()


def _company_match(event: dict[str, Any]) -> tuple[str | None, str | None, str | None, str]:
    """Return a ticker only when issuer linkage is single and conservatively matched."""
    status = str(event.get("issuerMatchStatus") or "unmatched")
    issuers = event.get("issuers")
    if status not in VALID_MATCH_STATUSES or not isinstance(issuers, list) or len(issuers) != 1:
        return None, None, None, status
    issuer = issuers[0]
    if not isinstance(issuer, dict):
        return None, None, None, status
    symbol = str(issuer.get("symbol") or "").strip().upper()
    if not SYMBOL_RE.fullmatch(symbol):
        return None, None, None, status
    series = str(issuer.get("series") or "").strip().upper() or None
    if series not in (None, "EQ"):
        return None, None, None, "non_eq_series"
    isin = str(issuer.get("isin") or "").strip().upper() or None
    company_name = str(issuer.get("companyName") or "").strip() or None
    return symbol, isin, company_name, status


def _sentiment_label(compound: float) -> str:
    # Standard VADER compound thresholds.
    if compound >= 0.05:
        return "positive"
    if compound <= -0.05:
        return "negative"
    return "neutral"


def create_analyzer():
    if SentimentIntensityAnalyzer is None:
        raise RuntimeError(
            "vaderSentiment is not installed. Install project requirements before scoring."
        )
    return SentimentIntensityAnalyzer()


def score_events(
    events: list[dict[str, Any]],
    analyzer: Any | None = None,
) -> list[dict[str, Any]]:
    """Score available RSS text; preserve timestamps and issuer-match uncertainty."""
    analyzer = analyzer if analyzer is not None else create_analyzer()
    scored: list[dict[str, Any]] = []
    for event in events:
        text = _article_text(event)
        if not text:
            continue
        published_at = parse_timestamp(event.get("publishedAt"))
        collected_at = parse_timestamp(event.get("collectedAt"))
        if published_at is None or collected_at is None:
            # A missing timestamp makes the item unusable as a point-in-time feature.
            continue
        # First-observed time prevents a later RSS backfill from appearing in an
        # earlier historical forecast merely because its publication date is old.
        available_at = max(published_at, collected_at)
        values = analyzer.polarity_scores(text)
        compound = float(values["compound"])
        if not -1.0 <= compound <= 1.0:
            raise ValueError("VADER compound score must be within [-1, 1]")
        symbol, isin, company_name, match_status = _company_match(event)
        scored.append({
            "eventId": str(event.get("eventId") or hashlib.sha256(
                (text + str(event.get("sourceUrl") or "")).encode("utf-8")
            ).hexdigest()),
            "feedName": str(event.get("feedName") or "unknown"),
            "sourceHost": str(event.get("sourceHost") or "unknown"),
            "sourceUrl": str(event.get("sourceUrl") or ""),
            "title": str(event.get("title") or ""),
            "description": str(event.get("description") or ""),
            "eventCategory": str(event.get("eventCategory") or "other_disclosure"),
            "publishedAt": published_at.isoformat(),
            "collectedAt": collected_at.isoformat(),
            "availableAt": available_at.isoformat(),
            "companySymbol": symbol,
            "companyIsin": isin,
            "companyName": company_name,
            "issuerMatchStatus": match_status,
            "issuerMatchConfidence": (
                "high" if symbol and isin and match_status in {
                    "exact_company_name", "company_name_in_title"
                } else "medium" if symbol and match_status == "single_symbol_token"
                else "unresolved"
            ),
            "textScope": "rss_title_and_description",
            "textLength": len(text),
            "positive": float(values["pos"]),
            "negative": float(values["neg"]),
            "neutral": float(values["neu"]),
            "compound": compound,
            "sentimentLabel": _sentiment_label(compound),
        })
    return scored


def _dedupe_key(row: dict[str, Any]) -> str:
    url = str(row.get("sourceUrl") or "").strip()
    if url:
        parsed = urlsplit(url)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            tracking_keys = {"fbclid", "gclid", "mc_cid", "mc_eid"}
            query = [
                (key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True)
                if not key.lower().startswith("utm_") and key.lower() not in tracking_keys
            ]
            return urlunsplit((
                parsed.scheme.lower(), parsed.netloc.lower(), parsed.path,
                urlencode(sorted(query)), ""
            ))
    text = re.sub(r"\s+", " ", f"{row.get('title', '')} {row.get('description', '')}".lower()).strip()
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    # Identical boilerplate disclosure text from different issuers is not a
    # syndicated duplicate; keep the issuer identity in the fallback key.
    return f"{row.get('sourceHost', 'unknown')}:{row.get('companySymbol', '')}:{digest}"


def deduplicate_company_events(
    scored_events: list[dict[str, Any]],
    universe: dict[str, str],
    as_of: datetime,
) -> list[dict[str, Any]]:
    """Deduplicate syndicated items and retain only confidently linked universe members."""
    chosen: dict[str, dict[str, Any]] = {}
    for row in scored_events:
        symbol = row.get("companySymbol")
        if symbol not in universe:
            continue
        available_at = parse_timestamp(row.get("availableAt"))
        if available_at is None or available_at > as_of:
            continue
        key = _dedupe_key(row)
        current = chosen.get(key)
        # Prefer a confident issuer-linked record, then the earliest observation.
        rank = (
            0 if row.get("issuerMatchConfidence") == "high" else 1,
            available_at,
        )
        if current is None:
            chosen[key] = row
            continue
        current_available = parse_timestamp(current["availableAt"])
        current_rank = (
            0 if current.get("issuerMatchConfidence") == "high" else 1,
            current_available or datetime.max.replace(tzinfo=timezone.utc),
        )
        if rank < current_rank:
            chosen[key] = row
    return sorted(
        chosen.values(),
        key=lambda row: (row["availableAt"], row["companySymbol"], row["eventId"]),
    )


def _rounded(value: float | None, digits: int = 6) -> float | None:
    return None if value is None else round(float(value), digits)


def build_payload(
    scored_events: list[dict[str, Any]],
    universe: dict[str, str],
    as_of: datetime,
    feed_manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a complete per-ticker cross-section; no-news stocks remain explicitly null."""
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    as_of = as_of.astimezone(timezone.utc)
    local_date = as_of.astimezone(IST).date().isoformat()
    linked = deduplicate_company_events(scored_events, universe, as_of)
    window_24h = as_of - timedelta(hours=24)
    window_5d = as_of - timedelta(days=5)
    window_6d = as_of - timedelta(days=6)
    window_21d = as_of - timedelta(days=21)

    by_symbol: dict[str, list[dict[str, Any]]] = {symbol: [] for symbol in universe}
    for row in linked:
        by_symbol[row["companySymbol"]].append(row)

    stock_rows: list[dict[str, Any]] = []
    for symbol in sorted(universe):
        rows = by_symbol[symbol]
        rows_24h = [r for r in rows if parse_timestamp(r["availableAt"]) >= window_24h]
        rows_5d = [r for r in rows if parse_timestamp(r["availableAt"]) >= window_5d]
        rows_prior_5d = [
            r for r in rows
            if window_6d <= parse_timestamp(r["availableAt"]) < window_24h
        ]
        rows_prior_20d = [
            r for r in rows
            if window_21d <= parse_timestamp(r["availableAt"]) < window_24h
        ]
        scores_24h = [float(r["compound"]) for r in rows_24h]
        scores_5d = [float(r["compound"]) for r in rows_5d]
        prior_scores = [float(r["compound"]) for r in rows_prior_5d]
        baseline_daily_count = len(rows_prior_20d) / 20.0
        intensity_ratio = (
            len(rows_24h) / baseline_daily_count
            if baseline_daily_count > 0 else None
        )
        sentiment_delta = (
            mean(scores_24h) - mean(prior_scores)
            if scores_24h and prior_scores else None
        )
        latest = max(rows_5d, key=lambda r: r["availableAt"]) if rows_5d else None
        quality_order = {"high": 2, "medium": 1, "unresolved": 0}
        match_confidence = max(
            (r["issuerMatchConfidence"] for r in rows_5d),
            key=lambda value: quality_order.get(value, 0),
            default="none",
        )
        stock_rows.append({
            "symbol": symbol,
            "marketCapClass": universe[symbol],
            "companyIsinsObserved": sorted({
                r["companyIsin"] for r in rows_5d if r.get("companyIsin")
            }),
            "issuerMatchConfidence": match_confidence,
            "coverageStatus": "active_company_news" if rows_5d else "no_confident_company_news",
            "articleCount24h": len(rows_24h),
            "articleCount5d": len(rows_5d),
            "distinctSources5d": len({r["sourceHost"] for r in rows_5d}),
            "sentimentMean24h": _rounded(mean(scores_24h) if scores_24h else None),
            "sentimentMean5d": _rounded(mean(scores_5d) if scores_5d else None),
            "sentimentDelta24hVsPrior5d": _rounded(sentiment_delta),
            "sentimentDispersion5d": _rounded(pstdev(scores_5d) if scores_5d else None),
            "positiveShare5d": _rounded(
                sum(r["sentimentLabel"] == "positive" for r in rows_5d) / len(rows_5d)
                if rows_5d else None
            ),
            "negativeShare5d": _rounded(
                sum(r["sentimentLabel"] == "negative" for r in rows_5d) / len(rows_5d)
                if rows_5d else None
            ),
            "neutralShare5d": _rounded(
                sum(r["sentimentLabel"] == "neutral" for r in rows_5d) / len(rows_5d)
                if rows_5d else None
            ),
            "newsIntensityRatio24hVsPrior20dDailyAvg": _rounded(intensity_ratio),
            "baselinePrior20dDailyArticleCount": _rounded(baseline_daily_count),
            "latestArticlePublishedAt": latest["publishedAt"] if latest else None,
            "latestArticleAvailableAt": latest["availableAt"] if latest else None,
            "recentEvidence": [
                {
                    "title": row["title"],
                    "sourceHost": row["sourceHost"],
                    "sourceUrl": row["sourceUrl"],
                    "publishedAt": row["publishedAt"],
                    "availableAt": row["availableAt"],
                    "eventCategory": row["eventCategory"],
                    "compound": row["compound"],
                    "sentimentLabel": row["sentimentLabel"],
                }
                for row in sorted(rows_5d, key=lambda r: r["availableAt"], reverse=True)[:3]
            ],
        })

    feed_status = (feed_manifest or {}).get("feedStatus", {})
    feed_ok = sum(1 for item in feed_status.values() if item.get("status") == "ok")
    feed_failed = sum(1 for item in feed_status.values() if item.get("status") != "ok")
    manifest_updated_at = parse_timestamp((feed_manifest or {}).get("updatedAt"))
    manifest_matches_forecast_date = bool(
        manifest_updated_at
        and manifest_updated_at <= as_of
        and as_of - manifest_updated_at <= timedelta(hours=6)
        and manifest_updated_at.astimezone(IST).date().isoformat() == local_date
    )
    available_scored_events = [
        row for row in scored_events
        if (parse_timestamp(row.get("availableAt")) is not None
            and parse_timestamp(row.get("availableAt")) <= as_of)
    ]
    unresolved_events = sum(1 for row in available_scored_events if not row.get("companySymbol"))
    outside_universe_events = sum(
        1 for row in available_scored_events
        if row.get("companySymbol") and row.get("companySymbol") not in universe
    )
    company_rows = [row for row in stock_rows if row["coverageStatus"] == "active_company_news"]
    return {
        "schemaVersion": 1,
        "featureVersion": FEATURE_VERSION,
        "status": "available" if company_rows else "no_confident_company_news",
        "researchOnly": True,
        "forecastCutoff": as_of.isoformat(),
        "forecastDate": local_date,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "universe": {
            "smallMidCapSymbols": len(universe),
            "smallCapSymbols": sum(value == "Small Cap" for value in universe.values()),
            "midCapSymbols": sum(value == "Mid Cap" for value in universe.values()),
        },
        "coverage": {
            "symbolsWithCompanyNews5d": len(company_rows),
            "symbolsWithoutConfidentCompanyNews5d": len(stock_rows) - len(company_rows),
            "coveragePct5d": _rounded(100 * len(company_rows) / max(1, len(stock_rows)), 2),
            "scoredEventsAvailableByCutoff": len(available_scored_events),
            "unresolvedOrAmbiguousIssuerEvents": unresolved_events,
            "matchedOutsideSmallMidUniverseEvents": outside_universe_events,
            "deduplicatedCompanyLinkedArticlesInLedger": len(linked),
            "nseFeedsOk": feed_ok,
            "nseFeedsFailed": feed_failed,
        },
        "collection": {
            "nseFeedManifestUpdatedAt": (
                manifest_updated_at.isoformat() if manifest_updated_at else None
            ),
            "manifestMatchesForecastDate": manifest_matches_forecast_date,
            "dailySnapshotEligible": bool(manifest_matches_forecast_date and feed_ok > 0),
        },
        "methodology": {
            "scorer": "VADER",
            "sentimentLabelThresholds": {
                "positive": "compound >= 0.05",
                "negative": "compound <= -0.05",
                "neutral": "-0.05 < compound < 0.05",
            },
            "availabilityRule": "availableAt = max(publishedAt, collectedAt); both timestamps required",
            "issuerMatchRule": "single issuer with exact company name, company name in title, or single-symbol token match",
            "duplicateRule": "canonical source URL; otherwise normalized title/description plus source host",
            "textScope": "NSE RSS title and description only; full article bodies are not currently ingested",
            "missingNewsPolicy": "null sentiment features with no_confident_company_news; never impute neutral",
            "universeSource": "current dashboard/market_cap_universe.json; Small Cap and Mid Cap only",
        },
        "rows": stock_rows,
    }


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def build(
    events_path: Path = DEFAULT_EVENTS,
    universe_path: Path = DEFAULT_UNIVERSE,
    output_dir: Path = DEFAULT_OUTPUT,
    as_of: datetime | None = None,
    analyzer: Any | None = None,
) -> dict[str, Any]:
    events = load_jsonl(events_path)
    universe = load_universe(universe_path)
    scored = score_events(events, analyzer=analyzer)
    cutoff = as_of or datetime.now(timezone.utc)
    manifest_path = Path(events_path).parent / "manifest.json"
    manifest = None
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload = build_payload(scored, universe, cutoff, manifest)
    output_dir = Path(output_dir)
    _atomic_write(
        output_dir / "scored_events.jsonl",
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in scored),
    )
    serialized = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    _atomic_write(output_dir / "current.json", serialized)
    # Freeze the first after-close snapshot for the date. Re-runs may refresh
    # current.json, but cannot silently rewrite the historical observation.
    daily_path = output_dir / "daily" / f"{payload['forecastDate']}.json"
    if payload["collection"]["dailySnapshotEligible"] and not daily_path.exists():
        _atomic_write(daily_path, serialized)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=Path, default=DEFAULT_EVENTS)
    parser.add_argument("--universe", type=Path, default=DEFAULT_UNIVERSE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--as-of", type=str, default=None, help="Timezone-aware ISO timestamp")
    args = parser.parse_args()
    cutoff = parse_timestamp(args.as_of) if args.as_of else None
    if args.as_of and cutoff is None:
        parser.error("--as-of must be a timezone-aware ISO timestamp")
    payload = build(args.events, args.universe, args.output_dir, as_of=cutoff)
    print(json.dumps({
        "status": payload["status"],
        "forecastDate": payload["forecastDate"],
        "universeCount": payload["universe"]["smallMidCapSymbols"],
        "symbolsWithNews5d": payload["coverage"]["symbolsWithCompanyNews5d"],
        "coveragePct5d": payload["coverage"]["coveragePct5d"],
        "deduplicatedCompanyLinkedArticles": payload["coverage"]["deduplicatedCompanyLinkedArticlesInLedger"],
        "nseFeedsOk": payload["coverage"]["nseFeedsOk"],
        "nseFeedsFailed": payload["coverage"]["nseFeedsFailed"],
        "researchOnly": payload["researchOnly"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
