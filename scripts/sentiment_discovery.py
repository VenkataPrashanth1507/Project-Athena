#!/usr/bin/env python3
"""Create a research-only full-universe sentiment discovery ranking.

The score is a cross-sectional feature rank, not a calibrated probability or
price-return forecast. It is emitted only when NSE-disclosure VADER and GDELT
media-tone snapshots refer to the same current Small/Mid Cap universe and date.
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_VADER = ROOT / "data" / "sentiment" / "current.json"
DEFAULT_GDELT = ROOT / "data" / "sentiment" / "gdelt_current.json"
DEFAULT_OUTPUT = ROOT / "data" / "sentiment_discovery"
FEATURE_VERSION = "sentiment_discovery_v1"
MIN_CROSS_SECTIONAL_COVERAGE = 25
MAX_SOURCE_SNAPSHOT_AGE = timedelta(hours=6)
MAX_GDELT_BATCH_AGE = timedelta(minutes=60)
MAX_NSE_MANIFEST_AGE = timedelta(hours=6)
IST = timezone(timedelta(hours=5, minutes=30))


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _percentile_ranks(
    values: dict[str, float | None], min_coverage: int = MIN_CROSS_SECTIONAL_COVERAGE
) -> dict[str, float | None]:
    """Average-tie ascending ranks; suppress unstable ranks on thin coverage."""
    available = sorted(
        ((symbol, value) for symbol, value in values.items() if value is not None),
        key=lambda item: item[1],
    )
    count = len(available)
    ranks: dict[str, float | None] = {symbol: None for symbol in values}
    if count < min_coverage:
        return ranks
    start = 0
    while start < count:
        end = start + 1
        while end < count and available[end][1] == available[start][1]:
            end += 1
        average_rank = ((start + 1) + end) / 2.0
        percentile = average_rank / count
        for index in range(start, end):
            ranks[available[index][0]] = percentile
        start = end
    return ranks


def _bounded_number(value: Any, lower: float, upper: float) -> float | None:
    number = _number(value)
    if number is None or not lower <= number <= upper:
        return None
    return number


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _source_snapshot_freshness(
    payload: dict[str, Any],
    label: str,
    forecast_date: str,
    evaluated_at: datetime,
) -> tuple[bool, dict[str, Any], str | None]:
    generated_at = _timestamp(payload.get("generatedAt"))
    if generated_at is None:
        return False, {"generatedAt": None, "ageSeconds": None, "fresh": False}, (
            f"{label} source snapshot has no valid timezone-aware generatedAt timestamp."
        )
    age = evaluated_at - generated_at
    details = {
        "generatedAt": generated_at.isoformat(),
        "ageSeconds": int(age.total_seconds()),
        "fresh": False,
    }
    if age < timedelta(0):
        return False, details, f"{label} source snapshot is future-dated."
    if age > MAX_SOURCE_SNAPSHOT_AGE:
        return False, details, f"{label} source snapshot is stale (older than six hours)."
    if generated_at.astimezone(IST).date().isoformat() != forecast_date:
        return False, details, f"{label} source snapshot generation date does not match its forecast date."
    details["fresh"] = True
    collection = payload.get("collection", {})
    if label == "GDELT":
        latest_batch = _timestamp(collection.get("latestAvailableBatchAt"))
        if latest_batch is None:
            return False, details, "GDELT snapshot is missing its latest available batch timestamp."
        batch_age = evaluated_at - latest_batch
        if batch_age < timedelta(0):
            return False, details, "GDELT latest available batch is future-dated."
        if batch_age > MAX_GDELT_BATCH_AGE:
            return False, details, "GDELT latest available batch is stale (older than 60 minutes)."
        if latest_batch > generated_at:
            return False, details, "GDELT latest available batch is later than its snapshot generation time."
        details["latestBatchAgeSeconds"] = int(batch_age.total_seconds())
    elif label == "NSE disclosure":
        manifest_time = _timestamp(collection.get("nseFeedManifestUpdatedAt"))
        if manifest_time is None:
            return False, details, "NSE disclosure snapshot is missing its collector-manifest timestamp."
        manifest_age = evaluated_at - manifest_time
        if manifest_age < timedelta(0):
            return False, details, "NSE disclosure collector manifest is future-dated."
        if manifest_age > MAX_NSE_MANIFEST_AGE:
            return False, details, "NSE disclosure collector manifest is stale (older than six hours)."
        if manifest_time.astimezone(IST).date().isoformat() != forecast_date:
            return False, details, "NSE disclosure collector-manifest date does not match its forecast date."
        details["collectorManifestAgeSeconds"] = int(manifest_age.total_seconds())
    return True, details, None


def _load_payload(path: Path, label: str) -> dict[str, Any]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{label} sentiment payload must be a JSON object")
    return payload


def _index_rows(payload: dict[str, Any], source: str) -> dict[str, dict[str, Any]]:
    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise ValueError(f"{source} payload is missing a rows list")
    indexed: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol") or "").strip().upper()
        if not symbol or symbol in indexed:
            raise ValueError(f"{source} payload contains blank or duplicate ticker identities")
        indexed[symbol] = row
    return indexed


def build_payload(
    vader_payload: dict[str, Any],
    gdelt_payload: dict[str, Any],
    generated_at: datetime | None = None,
    min_cross_sectional_coverage: int = MIN_CROSS_SECTIONAL_COVERAGE,
) -> dict[str, Any]:
    if min_cross_sectional_coverage < 2:
        raise ValueError("min_cross_sectional_coverage must be at least 2")
    generated = generated_at or datetime.now(timezone.utc)
    if generated.tzinfo is None:
        raise ValueError("generated_at must be timezone-aware")
    generated = generated.astimezone(timezone.utc)
    vader_date = vader_payload.get("forecastDate")
    gdelt_date = gdelt_payload.get("forecastDate")
    vader_rows = _index_rows(vader_payload, "VADER")
    gdelt_rows = _index_rows(gdelt_payload, "GDELT")
    if not vader_date or vader_date != gdelt_date:
        return {
            "schemaVersion": 1,
            "featureVersion": FEATURE_VERSION,
            "status": "blocked_misaligned_source_dates",
            "researchOnly": True,
            "forecastDate": None,
            "rows": [],
            "candidates": [],
            "confluenceCandidates": [],
            "coverage": {
                "tickerCount": 0,
                "tickersWithAnySentimentEvidence": 0,
                "twoSourceEvidenceCount": 0,
                "twoSourceRankedConfluenceCount": 0,
                "bullishCandidateCount": 0,
                "confluenceBullishCandidateCount": 0,
            },
            "collection": {"dailySnapshotEligible": False},
            "releaseControls": {
                "probabilities": None, "predictedReturns": None,
                "paperTradeEligible": False, "productionRankingChanged": False,
            },
            "blockers": ["VADER and GDELT snapshots do not refer to the same forecast date."],
        }
    if set(vader_rows) != set(gdelt_rows):
        return {
            "schemaVersion": 1,
            "featureVersion": FEATURE_VERSION,
            "status": "blocked_misaligned_universes",
            "researchOnly": True,
            "forecastDate": vader_date,
            "rows": [],
            "candidates": [],
            "confluenceCandidates": [],
            "coverage": {
                "tickerCount": 0,
                "tickersWithAnySentimentEvidence": 0,
                "twoSourceEvidenceCount": 0,
                "twoSourceRankedConfluenceCount": 0,
                "bullishCandidateCount": 0,
                "confluenceBullishCandidateCount": 0,
            },
            "collection": {"dailySnapshotEligible": False},
            "releaseControls": {
                "probabilities": None, "predictedReturns": None,
                "paperTradeEligible": False, "productionRankingChanged": False,
            },
            "blockers": ["VADER and GDELT ticker universes do not match exactly."],
        }

    universe_meta = vader_payload.get("universe", {})
    gdelt_universe_meta = gdelt_payload.get("universe", {})
    vader_eligible = vader_payload.get("collection", {}).get("dailySnapshotEligible") is True
    gdelt_eligible = gdelt_payload.get("collection", {}).get("dailySnapshotEligible") is True
    blockers = []
    snapshot_freshness = {}
    for label, source_payload in (("NSE disclosure", vader_payload), ("GDELT", gdelt_payload)):
        is_fresh, details, reason = _source_snapshot_freshness(
            source_payload, label, str(vader_date), generated
        )
        snapshot_freshness[label] = details
        if not is_fresh and reason:
            blockers.append(reason)
    if not vader_eligible:
        blockers.append("NSE disclosure feed snapshot is not eligible for a frozen daily ranking.")
    if not gdelt_eligible:
        blockers.append("GDELT English-stream snapshot is not eligible for a frozen daily ranking.")
    expected_vader_count = universe_meta.get("smallMidCapSymbols")
    expected_gdelt_count = gdelt_universe_meta.get("smallMidCapSymbols")
    if expected_vader_count != expected_gdelt_count:
        blockers.append("Source universe counts do not match.")
    if expected_vader_count != len(vader_rows):
        blockers.append("VADER rows do not cover the complete declared Small/Mid Cap universe.")
    if expected_gdelt_count != len(gdelt_rows):
        blockers.append("GDELT rows do not cover the complete declared Small/Mid Cap universe.")

    symbols = sorted(vader_rows)
    features: dict[str, dict[str, float | None]] = {}
    for symbol in symbols:
        v = vader_rows[symbol]
        g = gdelt_rows[symbol]
        features[symbol] = {
            "vaderLevel": _bounded_number(v.get("sentimentMean5d"), -1.0, 1.0),
            "vaderMomentum": _bounded_number(v.get("sentimentDelta24hVsPrior5d"), -2.0, 2.0),
            "vaderPositiveShare": _bounded_number(v.get("positiveShare5d"), 0.0, 1.0),
            "gdeltLevel": _bounded_number(g.get("meanDocumentTone5d"), -100.0, 100.0),
            "gdeltMomentum": _bounded_number(g.get("documentToneDelta24hVsPrior5d"), -200.0, 200.0),
            "gdeltPositiveShare": _bounded_number(g.get("positiveToneShare5d"), 0.0, 1.0),
        }

    rank_names = tuple(next(iter(features.values())).keys()) if features else ()
    ranks: dict[str, dict[str, float | None]] = {}
    for name in rank_names:
        ranks[name] = _percentile_ranks(
            {symbol: features[symbol][name] for symbol in symbols},
            min_coverage=min_cross_sectional_coverage,
        )

    rows = []
    for symbol in symbols:
        v = vader_rows[symbol]
        g = gdelt_rows[symbol]
        f = features[symbol]
        source_count = int(f["vaderLevel"] is not None) + int(f["gdeltLevel"] is not None)
        level_components = [
            ranks[name][symbol]
            for name in ("vaderLevel", "vaderPositiveShare", "gdeltLevel", "gdeltPositiveShare")
            if ranks[name][symbol] is not None
        ]
        momentum_components = [
            ranks[name][symbol]
            for name in ("vaderMomentum", "gdeltMomentum")
            if ranks[name][symbol] is not None
        ]
        level_rank = mean(level_components) if level_components else None
        momentum_rank = mean(momentum_components) if momentum_components else None
        score_components = []
        if level_rank is not None:
            score_components.append((0.6, level_rank))
        if momentum_rank is not None:
            score_components.append((0.4, momentum_rank))
        score = (
            sum(weight * value for weight, value in score_components)
            / sum(weight for weight, _ in score_components)
            if score_components else None
        )
        raw_levels = [
            value for value in (f["vaderLevel"], f["gdeltLevel"])
            if value is not None
        ]
        if not raw_levels:
            direction = "unavailable"
        elif min(raw_levels) > 0:
            direction = "bullish"
        elif max(raw_levels) < 0:
            direction = "bearish"
        elif min(raw_levels) < 0 < max(raw_levels):
            direction = "mixed"
        else:
            direction = "neutral"

        ranked_sources = {
            "nse_disclosure": any(
                ranks[name][symbol] is not None
                for name in ("vaderLevel", "vaderPositiveShare", "vaderMomentum")
            ),
            "gdelt_media": any(
                ranks[name][symbol] is not None
                for name in ("gdeltLevel", "gdeltPositiveShare", "gdeltMomentum")
            ),
        }
        ranked_source_count = sum(ranked_sources.values())
        coverage_status = (
            "two_source_evidence" if source_count == 2
            else "nse_disclosure_only" if f["vaderLevel"] is not None
            else "gdelt_media_only" if f["gdeltLevel"] is not None
            else "no_confident_sentiment"
        )
        rows.append({
            "symbol": symbol,
            "marketCapClass": v.get("marketCapClass", g.get("marketCapClass")),
            "coverageStatus": coverage_status,
            "sourceCount": source_count,
            "rankedSources": ranked_sources,
            "rankedSourceCount": ranked_source_count,
            "sentimentDirection": direction,
            "levelPercentile": round(level_rank, 6) if level_rank is not None else None,
            "momentumPercentile": round(momentum_rank, 6) if momentum_rank is not None else None,
            "discoveryScore": round(score, 6) if score is not None else None,
            "componentPercentiles": {
                name: round(ranks[name][symbol], 6) if ranks[name][symbol] is not None else None
                for name in rank_names
            },
            "vaderEvidence": {
                "mean5d": f["vaderLevel"],
                "momentum24hVsPrior5d": f["vaderMomentum"],
                "positiveShare5d": f["vaderPositiveShare"],
                "articleCount5d": int(v.get("articleCount5d") or 0),
                "distinctSources5d": int(v.get("distinctSources5d") or 0),
            },
            "gdeltEvidence": {
                "meanDocumentTone5d": f["gdeltLevel"],
                "momentum24hVsPrior5d": f["gdeltMomentum"],
                "positiveToneShare5d": f["gdeltPositiveShare"],
                "articleCount5d": int(g.get("articleCount5d") or 0),
                "distinctSources5d": int(g.get("distinctSources5d") or 0),
            },
        })

    ranked = sorted(
        (row for row in rows if row["discoveryScore"] is not None),
        key=lambda row: (-row["discoveryScore"], row["symbol"]),
    )
    for position, row in enumerate(ranked, 1):
        row["sentimentRank"] = position
    for row in rows:
        row.setdefault("sentimentRank", None)

    bullish = [
        row for row in ranked
        if row["sentimentDirection"] == "bullish"
        and row["discoveryScore"] is not None
        and row["discoveryScore"] >= 0.60
    ]
    confluence = [
        row for row in bullish if row["rankedSourceCount"] == 2
    ]
    status = (
        "research_only_available" if not blockers and ranked
        else "blocked_incomplete_sources" if blockers
        else "no_rankable_sentiment_evidence"
    )
    publish_candidates = bullish if not blockers and ranked else []
    publish_confluence = confluence if not blockers and ranked else []
    return {
        "schemaVersion": 1,
        "featureVersion": FEATURE_VERSION,
        "status": status,
        "researchOnly": True,
        "forecastDate": vader_date,
        "generatedAt": generated.astimezone(timezone.utc).isoformat(),
        "universe": universe_meta,
        "coverage": {
            "tickerCount": len(rows),
            "tickersWithAnySentimentEvidence": sum(row["sourceCount"] > 0 for row in rows),
            "twoSourceEvidenceCount": sum(row["sourceCount"] == 2 for row in rows),
            "twoSourceRankedConfluenceCount": sum(row["rankedSourceCount"] == 2 for row in rows),
            "bullishCandidateCount": len(bullish),
            "confluenceBullishCandidateCount": len(confluence),
        },
        "scoreDefinition": {
            "levelWeight": 0.60,
            "momentumWeight": 0.40,
            "levelComponents": ["vaderLevel", "vaderPositiveShare", "gdeltLevel", "gdeltPositiveShare"],
            "momentumComponents": ["vaderMomentum", "gdeltMomentum"],
            "componentScaling": "Cross-sectional percentile ranks within the same forecast-date universe; a component is suppressed when fewer than the minimum coverage count of tickers have that feature.",
            "minimumCrossSectionalCoverage": min_cross_sectional_coverage,
            "missingValuePolicy": "Unavailable components are omitted; a ticker with no sentiment evidence remains unranked.",
            "directionRule": "Bullish only when every available source-level mean is positive; bearish only when every available source-level mean is negative; conflicting signs are mixed.",
            "candidateRule": "Bullish direction and discoveryScore >= 0.60. This is a research screen, not a validated winner prediction.",
        },
        "collection": {
            "vaderSnapshotEligible": vader_eligible,
            "gdeltSnapshotEligible": gdelt_eligible,
            "sourceSnapshotFreshness": snapshot_freshness,
            "dailySnapshotEligible": not blockers,
        },
        "releaseControls": {
            "probabilities": None,
            "predictedReturns": None,
            "paperTradeEligible": False,
            "productionRankingChanged": False,
        },
        "blockers": blockers,
        "candidates": publish_candidates[:20],
        "confluenceCandidates": publish_confluence[:20],
        "rows": rows,
    }


def build(
    vader_path: Path = DEFAULT_VADER,
    gdelt_path: Path = DEFAULT_GDELT,
    output_dir: Path = DEFAULT_OUTPUT,
) -> dict[str, Any]:
    vader_payload = _load_payload(vader_path, "VADER")
    gdelt_payload = _load_payload(gdelt_path, "GDELT")
    payload = build_payload(vader_payload, gdelt_payload)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    current = output_dir / "sentiment_discovery_current.json"
    temp = current.with_suffix(".json.tmp")
    temp.write_text(serialized, encoding="utf-8")
    temp.replace(current)
    if payload["collection"]["dailySnapshotEligible"]:
        daily = output_dir / "sentiment_discovery_daily" / f"{payload['forecastDate']}.json"
        if not daily.exists():
            daily.parent.mkdir(parents=True, exist_ok=True)
            temp = daily.with_suffix(".json.tmp")
            temp.write_text(serialized, encoding="utf-8")
            temp.replace(daily)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vader", type=Path, default=DEFAULT_VADER)
    parser.add_argument("--gdelt", type=Path, default=DEFAULT_GDELT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    payload = build(args.vader, args.gdelt, args.output_dir)
    print(json.dumps({
        "status": payload["status"],
        "forecastDate": payload["forecastDate"],
        "tickerCount": payload["coverage"]["tickerCount"],
        "tickersWithAnySentimentEvidence": payload["coverage"]["tickersWithAnySentimentEvidence"],
        "bullishCandidateCount": payload["coverage"]["bullishCandidateCount"],
        "confluenceBullishCandidateCount": payload["coverage"]["confluenceBullishCandidateCount"],
        "dailySnapshotEligible": payload["collection"]["dailySnapshotEligible"],
        "releaseControls": payload["releaseControls"],
    }, indent=2))
    return 0 if payload["status"] == "research_only_available" else 1


if __name__ == "__main__":
    raise SystemExit(main())
