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

from entry_confirmation import ENTRY_SCORING_VERSION, assess_entry_confirmation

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
                "featureCoverageSources": {},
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
            if source_name == "Precision-first":
                try:
                    count = int(row.get("PRECISION_EVIDENCE_FAMILIES") or 0)
                except (TypeError, ValueError):
                    count = 0
                item["evidenceFamilyCount"] = max(item["evidenceFamilyCount"], count)

            # Carry every feature actually emitted by the rankers into the
            # entry-quality layer. Missing values stay missing; they are never
            # inferred from other fields or filled with zero.
            for feature in (
                "RET1", "RET5", "RET20", "REL_VOL20", "REL_TURN20",
                "BREAK20", "CLOSE_LOCATION", "VOL_NORM_MOM", "VOLATILITY20",
            ):
                value = row.get(feature)
                if value is not None:
                    item["features"][feature] = value
                    item["featureCoverageSources"][feature] = source_name

    # Expand discovery beyond the published Top-50 lists using the frozen
    # point-in-time cross-section. These rows carry full-universe V3 and
    # Precision-first ranks; they are not promoted as three independent votes.
    full_universe = shadow.get("featureUniverse")
    full_universe_valid_rows = 0
    full_universe_added_symbols = set()
    if isinstance(full_universe, list):
        for row in full_universe:
            if not isinstance(row, dict):
                continue
            symbol = _clean_text(row.get("SYMBOL")).upper()
            series = _clean_text(row.get("SERIES")).upper()
            isin = _clean_text(row.get("ISIN")).upper()
            category = _clean_text(row.get("MARKET_CAP_CLASS"))
            v3_rank = _positive_rank(row.get("V3_RANK"))
            precision_rank = _positive_rank(row.get("PRECISION_RANK"))
            if (
                not symbol or series != "EQ"
                or not ISIN_PATTERN.fullmatch(isin)
                or category not in ELIGIBLE_CLASSES
                or v3_rank is None or precision_rank is None
            ):
                continue
            full_universe_valid_rows += 1
            key = (symbol, series)
            if key not in records:
                full_universe_added_symbols.add(key)
            item = records.setdefault(
                key,
                {
                    "symbol": symbol, "series": series, "isin": isin,
                    "marketCapClass": category, "engineRanks": {},
                    "evidenceFamilies": set(), "evidenceFamilyCount": 0,
                    "candidateTier": None, "features": {},
                    "featureCoverageSources": {},
                },
            )
            if item["isin"] != isin or item["marketCapClass"] != category:
                conflicts.add(key)
                continue
            item["engineRanks"].setdefault("V3", v3_rank)
            item["engineRanks"].setdefault("Precision-first", precision_rank)
            try:
                item["evidenceFamilyCount"] = max(
                    item["evidenceFamilyCount"],
                    int(row.get("PRECISION_EVIDENCE_FAMILIES") or 0),
                )
            except (TypeError, ValueError, OverflowError):
                pass
            for source_key, feature in (
                ("RET1", "RET1"), ("RET5", "RET5"), ("RET20", "RET20"),
                ("REL_VOL20", "REL_VOL20"), ("REL_TURN20", "REL_TURN20"),
                ("BREAK20", "BREAK20"), ("CLOSE_LOCATION", "CLOSE_LOCATION"),
                ("VOL_NORM_MOM", "VOL_NORM_MOM"), ("VOLATILITY20", "VOLATILITY20"),
            ):
                value = row.get(source_key)
                if value is not None:
                    item["features"].setdefault(feature, value)
                    item["featureCoverageSources"].setdefault(feature, "Full-universe snapshot")

    if source_rows == 0 and full_universe_valid_rows == 0:
        return {
            "schemaVersion": 1,
            "status": "blocked_incomplete_shadow_data",
            "discoveryStatus": "data_blocked",
            "noResearchDiscoveries": None,
            "asOf": as_of,
            "availableRankers": available_rankers,
            "sourceRowCount": 0,
            "candidates": [],
            "message": "Ranker files and the full-universe feature snapshot contain no rows; this is a data-readiness failure, not a valid zero-discovery result.",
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
        score = round(consensus_score, 4)
        entry = assess_entry_confirmation(item["features"], consensus_score=score)
        agreement = f"{support}/{len(SOURCES)} rankers"
        ranked.append(
            {
                "symbol": item["symbol"],
                "series": item["series"],
                "isin": item["isin"],
                "marketCapClass": item["marketCapClass"],
                # Agreement is descriptive. It is deliberately not called
                # confidence because the rankers share feature families.
                "confidence": "Not predictive",
                "rankerAgreement": agreement,
                "consensusScore": score,
                "scoreType": "Uncalibrated Reciprocal Rank Fusion score; not a probability or expected return",
                "rankerSupport": support,
                "engineRanks": dict(sorted(ranks.items())),
                "meanEngineRank": round(mean_rank, 2),
                "evidenceFamilyCount": family_count,
                "evidenceFamilies": sorted(item["evidenceFamilies"]),
                "candidateTier": item["candidateTier"],
                "features": dict(item["features"]),
                "featureCoverageSources": dict(item["featureCoverageSources"]),
                **entry,
                "tradeabilityStatus": "Research only · entry confirmation and Trade Filter not passed",
                "paperTradeEligible": False,
                "predictedReturnPct": None,
                "predictedClosePrice": None,
                "probability": None,
            }
        )

    # Preserve raw RRF order as the discovery audit trail. The visible focus
    # and risk-review queues are ordered by the separate entry-opportunity score.
    ranked.sort(
        key=lambda row: (
            -row["consensusScore"],
            -row["rankerSupport"],
            -row["evidenceFamilyCount"],
            row["meanEngineRank"],
            row["symbol"],
        )
    )
    for index, candidate in enumerate(ranked, start=1):
        candidate["consensusRank"] = index

    ranked.sort(
        key=lambda row: (
            -(row["entryOpportunityScore"] if row["entryOpportunityScore"] is not None else -1.0),
            -row["consensusScore"],
            -row["rankerSupport"],
            row["meanEngineRank"],
            row["symbol"],
        )
    )
    for index, candidate in enumerate(ranked, start=1):
        candidate["entryOpportunityRank"] = index

    # A blocked late-extension or incomplete-context candidate remains a
    # discovery, but it must not occupy one of the five primary focus slots.
    # Keep it visible in a separate review queue rather than silently deleting it.
    risk_blocked = [
        row for row in ranked
        if str(row.get("entryStatus", "")).startswith("blocked_")
    ]
    entry_qualified = [
        row for row in ranked
        if not str(row.get("entryStatus", "")).startswith("blocked_")
    ]
    candidates = entry_qualified[: int(max_items)]
    risk_blocked_candidates = risk_blocked[:20]
    for index, candidate in enumerate(candidates, start=1):
        candidate["rank"] = index
    for index, candidate in enumerate(risk_blocked_candidates, start=1):
        candidate["riskReviewRank"] = index

    status = "shortlist_ready" if candidates else "no_qualifying_candidates"
    has_discoveries = bool(ranked)
    return {
        "schemaVersion": 2,
        "focusContractVersion": 2,
        "status": status,
        "asOf": as_of,
        "generatedAt": generated_at or datetime.now(timezone.utc).isoformat(),
        "method": "equal-weight Reciprocal Rank Fusion (RRF) for discovery; separate entry-opportunity score for visible ordering",
        "entryScoringVersion": ENTRY_SCORING_VERSION,
        "rankConstant": int(rank_constant),
        "maximumCandidates": int(max_items),
        "minimumRankerSupport": int(min_ranker_support),
        "minimumEvidenceFamilies": 2,
        "availableRankers": available_rankers,
        "discoveryStatus": "available" if has_discoveries else "no_discoveries",
        "noResearchDiscoveries": not has_discoveries,
        "noQualifyingCandidates": not has_discoveries,  # Deprecated alias; refers to discovery only.
        "sourceRowCount": source_rows,
        "fullUniverseRowCount": full_universe_valid_rows,
        "fullUniverseCandidatesAdded": len(full_universe_added_symbols),
        "eligibleConsensusCount": len(ranked),
        "entryQualifiedCandidateCount": len(entry_qualified),
        "riskBlockedCandidateCount": len(risk_blocked),
        "rejectedSingleRankerOrLess": rejected_support,
        "rejectedInsufficientEvidence": rejected_evidence,
        "identityConflictsExcluded": len(conflicts),
        "rankedCandidates": ranked,
        "candidates": candidates,
        "riskBlockedCandidates": risk_blocked_candidates,
        "limitations": [
            "Research-priority ranking only; the source rankers are related heuristic systems, not statistically independent votes.",
            "ConsensusScore is an RRF ranking score, not a probability, expected return or accuracy estimate.",
            "The visible focus ordering uses entryOpportunityScore, a graduated rule-based overextension and context penalty; it is not a trained prediction or an expected-return estimate.",
            "Entry confirmation remains blocked when daily context is incomplete or late-extension/event-volume risks are present; no daily ranking can approve an entry.",
            "No candidate is tradeable by virtue of appearing here; the separate Trade Filter remains mandatory and fail-closed.",
            "No more than five names are returned, and the list is not padded when fewer qualify.",
        ],
    }
