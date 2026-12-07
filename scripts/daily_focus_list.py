"""Consensus Top-5 focus ranking from Athena's three shadow rankers.

This is a transparent research-prioritisation layer, not a trained probability
model, return forecast, or execution approval. It uses Reciprocal Rank Fusion
(RRF) to combine ordinal rankings without mixing incomparable raw score scales.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import re
from typing import Any

RANK_CONSTANT = 60
MAX_FOCUS_ITEMS = 5
MIN_RANKER_SUPPORT = 2
ELIGIBLE_CLASSES = {"Small Cap", "Mid Cap"}
ISIN_PATTERN = re.compile(r"INE[A-Z0-9]{9}")

SOURCES = (
    ("v2Top50", "rank", "V2"),
    ("v3Top50", "V3_RANK", "V3"),
    ("precisionFirstTop50", "PRECISION_RANK", "Precision-first"),
)


def _positive_rank(value: Any) -> int | None:
    try:
        rank = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return rank if rank > 0 else None


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def build_focus_list(
    shadow: dict[str, Any],
    *,
    max_items: int = MAX_FOCUS_ITEMS,
    min_ranker_support: int = MIN_RANKER_SUPPORT,
    rank_constant: int = RANK_CONSTANT,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Build up to five corroborated Small/Mid-cap EQ research candidates."""
    if not isinstance(shadow, dict) or shadow.get("status") != "shadow_rankings_only":
        return {
            "schemaVersion": 1,
            "status": "blocked_invalid_shadow_input",
            "candidates": [],
            "message": "A valid Athena shadow-ranking snapshot is required.",
        }
    as_of = _clean_text(shadow.get("asOf"))
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of):
        return {
            "schemaVersion": 1,
            "status": "blocked_invalid_shadow_date",
            "asOf": as_of or None,
            "candidates": [],
            "message": "Shadow snapshot has no valid ISO session date.",
        }
    if not 1 <= int(max_items) <= MAX_FOCUS_ITEMS:
        raise ValueError(f"max_items must be between 1 and {MAX_FOCUS_ITEMS}")
    if not 2 <= int(min_ranker_support) <= len(SOURCES):
        raise ValueError("min_ranker_support must be between 2 and the number of rankers")
    if int(rank_constant) < 1:
        raise ValueError("rank_constant must be a positive integer")

    # A valid zero-discovery result requires real ranking inputs. Missing ranker
    # payloads or three empty arrays are data failures, not evidence of no movers.
    available_rankers = [
        source_name for source_key, _rank_field, source_name in SOURCES
        if isinstance(shadow.get(source_key), list)
    ]
    if len(available_rankers) < 2:
        return {
            "schemaVersion": 1,
            "status": "blocked_incomplete_shadow_data",
            "discoveryStatus": "data_blocked",
            "noResearchDiscoveries": None,
            "asOf": as_of,
            "availableRankers": available_rankers,
            "candidates": [],
            "message": "Fewer than two independent ranker outputs are available; zero candidates cannot be interpreted as zero discoveries.",
        }

    # Use symbol+series as the join key and explicitly reject identity conflicts.
    records: dict[tuple[str, str], dict[str, Any]] = {}
    conflicts: set[tuple[str, str]] = set()
    source_rows = 0
    for source_key, rank_field, source_name in SOURCES:
        rows = shadow.get(source_key, [])
        if not isinstance(rows, list):
            continue
        for row in rows:
            source_rows += 1
            if not isinstance(row, dict):
                continue
            symbol = _clean_text(row.get("symbol") or row.get("SYMBOL")).upper()
            series = _clean_text(row.get("series") or row.get("SERIES")).upper()
            isin = _clean_text(row.get("isin") or row.get("ISIN")).upper()
            category = _clean_text(row.get("marketCapClass") or row.get("MARKET_CAP_CLASS"))
            rank = _positive_rank(row.get(rank_field))
            if (
                not symbol
                or series != "EQ"
                or not ISIN_PATTERN.fullmatch(isin)
                or category not in ELIGIBLE_CLASSES
                or rank is None
            ):
                continue
            key = (symbol, series)
            item = records.setdefault(
                key,
                {
                    "symbol": symbol,
                    "series": series,
                    "isin": isin,
                    "marketCapClass": category,
                    "engineRanks": {},
                    "evidenceFamilies": set(),
                    "evidenceFamilyCount": 0,
                    "candidateTier": None,
                    "features": {},
                },
            )
            if item["isin"] != isin or item["marketCapClass"] != category:
                conflicts.add(key)
                continue
            prior = item["engineRanks"].get(source_name)
            if prior is None or rank < prior:
                item["engineRanks"][source_name] = rank

            if source_name == "V2":
                families = row.get("evidenceFamilies", [])
                if isinstance(families, list):
                    item["evidenceFamilies"].update(
                        _clean_text(x) for x in families if _clean_text(x)
                    )
                tier = _clean_text(row.get("candidateTier"))
                if tier:
                    item["candidateTier"] = tier
            elif source_name == "Precision-first":
                try:
                    count = int(row.get("PRECISION_EVIDENCE_FAMILIES") or 0)
                except (TypeError, ValueError):
                    count = 0
                item["evidenceFamilyCount"] = max(item["evidenceFamilyCount"], count)
                for feature in ("RET1", "RET5", "RET20", "REL_VOL20", "REL_TURN20", "BREAK20"):
                    if row.get(feature) is not None:
                        item["features"][feature] = row.get(feature)

    if source_rows == 0:
        return {
            "schemaVersion": 1,
            "status": "blocked_incomplete_shadow_data",
            "discoveryStatus": "data_blocked",
            "noResearchDiscoveries": None,
            "asOf": as_of,
            "availableRankers": available_rankers,
            "sourceRowCount": 0,
            "candidates": [],
            "message": "Ranker files exist but contain no rows; this is a data-readiness failure, not a valid zero-discovery result.",
        }

    max_possible_rrf = len(SOURCES) / (rank_constant + 1)
    ranked: list[dict[str, Any]] = []
    rejected_support = 0
    rejected_evidence = 0
    for key, item in records.items():
        if key in conflicts:
            continue
        ranks = item["engineRanks"]
        support = len(ranks)
        if support < min_ranker_support:
            rejected_support += 1
            continue
        family_count = max(len(item["evidenceFamilies"]), item["evidenceFamilyCount"])
        if family_count < 2:
            rejected_evidence += 1
            continue
        rrf = sum(1.0 / (rank_constant + rank) for rank in ranks.values())
        consensus_score = 100.0 * rrf / max_possible_rrf
        ordered_ranks = sorted(ranks.values())
        mean_rank = sum(ordered_ranks) / len(ordered_ranks)
        top10_votes = sum(rank <= 10 for rank in ranks.values())
        confidence = (
            "High"
            if support == 3 and family_count >= 3 and top10_votes >= 2
            else "Medium"
        )
        risk_flags = []
        ret1 = item["features"].get("RET1")
        try:
            if ret1 is not None and float(ret1) >= 0.15:
                risk_flags.append(
                    "Prior-session move was at least 15%; continuation and exhaustion are both possible."
                )
        except (TypeError, ValueError):
            pass
        ranked.append(
            {
                "symbol": item["symbol"],
                "series": item["series"],
                "isin": item["isin"],
                "marketCapClass": item["marketCapClass"],
                "confidence": confidence,
                "consensusScore": round(consensus_score, 4),
                "rankerSupport": support,
                "engineRanks": dict(sorted(ranks.items())),
                "meanEngineRank": round(mean_rank, 2),
                "evidenceFamilyCount": family_count,
                "evidenceFamilies": sorted(item["evidenceFamilies"]),
                "candidateTier": item["candidateTier"],
                "riskFlags": risk_flags,
                "tradeabilityStatus": "not_evaluated_by_consensus_ranker",
                "predictedReturnPct": None,
                "probability": None,
            }
        )

    ranked.sort(
        key=lambda row: (
            -row["consensusScore"],
            -row["rankerSupport"],
            -row["evidenceFamilyCount"],
            row["meanEngineRank"],
            row["symbol"],
        )
    )
    candidates = ranked[: int(max_items)]
    for index, candidate in enumerate(candidates, start=1):
        candidate["rank"] = index

    status = "shortlist_ready" if candidates else "no_qualifying_candidates"
    return {
        "schemaVersion": 1,
        "status": status,
        "asOf": as_of,
        "generatedAt": generated_at or datetime.now(timezone.utc).isoformat(),
        "method": "equal-weight Reciprocal Rank Fusion (RRF)",
        "rankConstant": int(rank_constant),
        "maximumCandidates": int(max_items),
        "minimumRankerSupport": int(min_ranker_support),
        "minimumEvidenceFamilies": 2,
        "availableRankers": available_rankers,
        "discoveryStatus": "available" if candidates else "no_discoveries",
        "noResearchDiscoveries": not bool(candidates),
        "noQualifyingCandidates": not bool(candidates),  # Deprecated alias; refers to discovery only.
        "sourceRowCount": source_rows,
        "eligibleConsensusCount": len(ranked),
        "rejectedSingleRankerOrLess": rejected_support,
        "rejectedInsufficientEvidence": rejected_evidence,
        "identityConflictsExcluded": len(conflicts),
        "candidates": candidates,
        "noQualifyingCandidates": not bool(candidates),
        "limitations": [
            "Research-priority ranking only; the source rankers are related heuristic systems, not statistically independent votes.",
            "ConsensusScore is an RRF ranking score, not a probability, expected return or accuracy estimate.",
            "No candidate is tradeable by virtue of appearing here; the separate Trade Filter remains mandatory and fail-closed.",
            "No more than five names are returned, and the list is not padded when fewer qualify.",
        ],
    }
