"""Versioned Top-5 Small/Mid-cap discovery and separate entry-quality review.

This is a transparent research-ranking layer, not a trained probability model,
return forecast or execution approval. V2 Discovery is combined with one grouped
Technical family; correlated technical rankers are not counted as separate votes.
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
    ("liquidityAwareTop50", "LAF_RANK", "Liquidity-aware"),
)
TECHNICAL_RANKERS = ("V3", "Precision-first", "Liquidity-aware")
MIN_LAF_FEATURE_COVERAGE = 0.80
MIN_LAF_MEDIAN_TURNOVER_CR = 0.25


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
            "schemaVersion": 3,
            "focusContractVersion": 3,
            "status": "blocked_invalid_shadow_input",
            "candidates": [],
            "message": "A valid Athena shadow-ranking snapshot is required.",
        }
    as_of = _clean_text(shadow.get("asOf"))
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of):
        return {
            "schemaVersion": 3,
            "focusContractVersion": 3,
            "status": "blocked_invalid_shadow_date",
            "asOf": as_of or None,
            "candidates": [],
            "message": "Shadow snapshot has no valid ISO session date.",
        }
    if not 1 <= int(max_items) <= MAX_FOCUS_ITEMS:
        raise ValueError(f"max_items must be between 1 and {MAX_FOCUS_ITEMS}")
    if int(min_ranker_support) != 2:
        raise ValueError("V3.2 requires both distinct evidence families; min_ranker_support is fixed at 2")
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
            "schemaVersion": 3,
            "focusContractVersion": 3,
            "status": "blocked_incomplete_shadow_data",
            "discoveryStatus": "data_blocked",
            "noResearchDiscoveries": None,
            "asOf": as_of,
            "availableRankers": available_rankers,
            "candidates": [],
            "message": "Fewer than two ranker outputs are present; zero candidates cannot be interpreted as zero discoveries.",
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
                    "lafEvidenceFamilyCount": 0,
                    "candidateTier": None,
                    "features": {},
                    "featureCoverageSources": {},
                },
            )
            if item["isin"] != isin or item["marketCapClass"] != category:
                conflicts.add(key)
                continue
            # Preserve any observed risk features even when this row fails
            # a ranker's coverage/liquidity gate. Partial data must never earn
            # a rank, but it can still explain why entry review is blocked.
            for feature in (
                "RET1", "RET5", "RET20", "REL_VOL20", "REL_TURN20",
                "BREAK20", "CLOSE_LOCATION", "VOL_NORM_MOM", "VOLATILITY20", "MEDIAN_TURNOVER_CR",
            ):
                value = row.get(feature)
                if value is not None and feature not in item["features"]:
                    item["features"][feature] = value
                    item["featureCoverageSources"][feature] = source_name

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
                coverage = row.get("PRECISION_FEATURE_COVERAGE")
                try:
                    if coverage is None or float(coverage) < 0.75:
                        item["engineRanks"].pop(source_name, None)
                        continue
                    count = int(row.get("PRECISION_EVIDENCE_FAMILIES") or 0)
                except (TypeError, ValueError, OverflowError):
                    item["engineRanks"].pop(source_name, None)
                    continue
                item["evidenceFamilyCount"] = max(item["evidenceFamilyCount"], count)
            if source_name == "V3":
                coverage = row.get("V3_FEATURE_COVERAGE")
                try:
                    if coverage is None or float(coverage) < 0.75:
                        item["engineRanks"].pop(source_name, None)
                        continue
                except (TypeError, ValueError, OverflowError):
                    item["engineRanks"].pop(source_name, None)
                    continue
            if source_name == "Liquidity-aware":
                coverage = row.get("LAF_FEATURE_COVERAGE")
                turnover = row.get("MEDIAN_TURNOVER_CR")
                if row.get("LAF_LIQUIDITY_GATE_PASSED") is not True:
                    item["engineRanks"].pop(source_name, None)
                    continue
                try:
                    if coverage is None or float(coverage) < MIN_LAF_FEATURE_COVERAGE:
                        item["engineRanks"].pop(source_name, None)
                        continue
                    if turnover is None or float(turnover) < MIN_LAF_MEDIAN_TURNOVER_CR:
                        item["engineRanks"].pop(source_name, None)
                        continue
                    laf_families = int(row.get("LAF_EVIDENCE_FAMILIES") or 0)
                except (TypeError, ValueError, OverflowError):
                    item["engineRanks"].pop(source_name, None)
                    continue
                item["lafEvidenceFamilyCount"] = max(item["lafEvidenceFamilyCount"], laf_families)


    # Expand discovery beyond the published Top-50 lists using the frozen
    # point-in-time cross-section. These rows carry full-universe V3 and
    # Precision-first ranks; they are not promoted as three independent votes.
    full_universe = shadow.get("featureUniverse")
    full_universe_identities: dict[tuple[str, str], tuple[str, str]] = {}
    full_universe_ranked_symbols: set[tuple[str, str]] = set()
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
            laf_rank = _positive_rank(row.get("LAF_RANK"))
            if (
                not symbol or series != "EQ"
                or not ISIN_PATTERN.fullmatch(isin)
                or category not in ELIGIBLE_CLASSES
            ):
                continue

            # The denominator is the complete valid Small/Mid EQ identity
            # universe. Rank availability is a separate feature-coverage
            # outcome and must not silently shrink the universe denominator.
            key = (symbol, series)
            identity = (isin, category)
            prior_identity = full_universe_identities.get(key)
            if prior_identity is not None and prior_identity != identity:
                conflicts.add(key)
                continue
            full_universe_identities[key] = identity

            existing_item = records.get(key)
            if existing_item is not None and (
                existing_item["isin"] != isin
                or existing_item["marketCapClass"] != category
            ):
                conflicts.add(key)
                continue

            has_engine_rank = any(
                rank is not None for rank in (v3_rank, precision_rank, laf_rank)
            )
            if has_engine_rank:
                full_universe_ranked_symbols.add(key)
            else:
                # Keep low-coverage identities in the denominator, but never
                # turn an unranked row into a discovery or a candidate.
                continue

            if key not in records:
                full_universe_added_symbols.add(key)
            item = records.setdefault(
                key,
                {
                    "symbol": symbol, "series": series, "isin": isin,
                    "marketCapClass": category, "engineRanks": {},
                    "evidenceFamilies": set(), "evidenceFamilyCount": 0,
                    "lafEvidenceFamilyCount": 0,
                    "candidateTier": None, "features": {},
                    "featureCoverageSources": {},
                },
            )
            if v3_rank is not None:
                item["engineRanks"].setdefault("V3", v3_rank)
            if precision_rank is not None:
                item["engineRanks"].setdefault("Precision-first", precision_rank)
            if laf_rank is not None and row.get("LAF_LIQUIDITY_GATE_PASSED") is True:
                item["engineRanks"].setdefault("Liquidity-aware", laf_rank)
                try:
                    item["lafEvidenceFamilyCount"] = max(
                        item["lafEvidenceFamilyCount"],
                        int(row.get("LAF_EVIDENCE_FAMILIES") or 0),
                    )
                except (TypeError, ValueError, OverflowError):
                    pass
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
                ("MEDIAN_TURNOVER_CR", "MEDIAN_TURNOVER_CR"),
            ):
                value = row.get(source_key)
                if value is not None:
                    item["features"].setdefault(feature, value)
                    item["featureCoverageSources"].setdefault(feature, "Full-universe snapshot")

    # Conflicting or duplicate symbol/series identities are excluded from both
    # the ranked set and the denominator; exact duplicate rows count only once.
    full_universe_valid_rows = len(set(full_universe_identities) - conflicts)
    full_universe_ranked_rows = len(full_universe_ranked_symbols - conflicts)
    full_universe_unranked_rows = full_universe_valid_rows - full_universe_ranked_rows

    if source_rows == 0 and full_universe_ranked_rows == 0:
        return {
            "schemaVersion": 3,
            "focusContractVersion": 3,
            "status": "blocked_incomplete_shadow_data",
            "discoveryStatus": "data_blocked",
            "noResearchDiscoveries": None,
            "asOf": as_of,
            "availableRankers": available_rankers,
            "sourceRowCount": 0,
            "candidates": [],
            "message": "Ranker files and the full-universe feature snapshot contain no rankable rows; this is a data-readiness failure, not a valid zero-discovery result.",
        }

    available_technical = [
        name for name in available_rankers if name in TECHNICAL_RANKERS
    ]
    if "V2" not in available_rankers or not available_technical:
        return {
            "schemaVersion": 3,
            "focusContractVersion": 3,
            "status": "blocked_incomplete_shadow_data",
            "discoveryStatus": "data_blocked",
            "noResearchDiscoveries": None,
            "asOf": as_of,
            "availableRankers": available_rankers,
            "candidates": [],
            "message": "Both the V2 Discovery family and at least one Technical-family ranker are required.",
        }

    max_possible_rrf = 2.0 / (rank_constant + 1)
    ranked: list[dict[str, Any]] = []
    technical_only: list[dict[str, Any]] = []
    rejected_support = 0
    rejected_evidence = 0
    for key, item in records.items():
        if key in conflicts:
            continue
        ranks = item["engineRanks"]
        v2_rank = ranks.get("V2")
        technical_observed = [ranks[name] for name in available_technical if name in ranks]
        technical_rank = None
        if technical_observed:
            technical_rank = sum(
                ranks.get(name, 51) for name in available_technical
            ) / float(len(available_technical))

        if v2_rank is None or technical_rank is None:
            rejected_support += 1
            if v2_rank is None and technical_rank is not None:
                technical_entry = assess_entry_confirmation(item["features"])
                technical_only.append({
                    "symbol": item["symbol"], "series": item["series"],
                    "isin": item["isin"], "marketCapClass": item["marketCapClass"],
                    "technicalFamilyRank": round(technical_rank, 3),
                    "technicalRankerSupport": len(technical_observed),
                    "technicalRankerCount": len(available_technical),
                    "engineRanks": dict(sorted(ranks.items())),
                    "features": dict(item["features"]),
                    "featureCoverageSources": dict(item["featureCoverageSources"]),
                    "evidenceFamilyCount": max(
                        len(item["evidenceFamilies"]),
                        item["evidenceFamilyCount"],
                        item["lafEvidenceFamilyCount"],
                    ),
                    **technical_entry,
                    "tradeabilityStatus": "Research only · entry confirmation and Trade Filter not passed",
                    "discoveryStatus": "technical_only_unconfirmed",
                    "probability": None, "predictedReturnPct": None,
                })
            continue

        family_count = max(
            len(item["evidenceFamilies"]),
            item["evidenceFamilyCount"],
            item["lafEvidenceFamilyCount"],
        )
        if family_count < 2:
            rejected_evidence += 1
            continue

        # V2 is the Discovery family. V3/PF/Liquidity-aware are correlated and
        # averaged into a single Technical family before reciprocal-rank fusion.
        rrf = (
            1.0 / (rank_constant + v2_rank)
            + 1.0 / (rank_constant + technical_rank)
        )
        consensus_score = 100.0 * rrf / max_possible_rrf
        family_ranks = {"V2 Discovery": float(v2_rank), "Technical": float(technical_rank)}
        mean_rank = sum(family_ranks.values()) / 2.0
        score = round(consensus_score, 4)
        entry = assess_entry_confirmation(item["features"], consensus_score=score)
        technical_support = len(technical_observed)
        agreement = "2/2 evidence families (" + str(1 + technical_support) + "/" + str(1 + len(available_technical)) + " rankers)"
        ranked.append({
            "symbol": item["symbol"],
            "series": item["series"],
            "isin": item["isin"],
            "marketCapClass": item["marketCapClass"],
            "confidence": "Not predictive",
            "rankerAgreement": agreement,
            "consensusScore": score,
            "scoreType": "Grouped two-family RRF score; not a probability or expected return",
            "rankerSupport": 2,
            "independentFamilySupport": 2,
            "rankerVotes": 1 + technical_support,
            "rankerCount": 1 + len(available_technical),
            "familyRanks": family_ranks,
            "engineRanks": dict(sorted(ranks.items())),
            "technicalFamilyRank": round(technical_rank, 3),
            "technicalRankerSupport": technical_support,
            "technicalRankerCount": len(available_technical),
            "meanEngineRank": round(mean_rank, 2),
            "evidenceFamilyCount": family_count,
            "evidenceFamilies": sorted(item["evidenceFamilies"]),
            "candidateTier": item["candidateTier"],
            "features": dict(item["features"]),
            "featureCoverageSources": dict(item["featureCoverageSources"]),
            **entry,
            "tradeabilityStatus": "Research only · entry confirmation and Trade Filter not passed",
            "predictedReturnPct": None,
            "predictedClosePrice": None,
            "probability": None,
        })

    # Discovery ranking and entry-quality ranking are separate outputs.
    ranked.sort(
        key=lambda row: (
            -row["consensusScore"],
            -row["technicalRankerSupport"],
            -row["evidenceFamilyCount"],
            row["meanEngineRank"],
            row["symbol"],
        )
    )
    for index, candidate in enumerate(ranked, start=1):
        candidate["consensusRank"] = index

    entry_ordered = sorted(
        ranked,
        key=lambda row: (
            -(row["entryOpportunityScore"] if row["entryOpportunityScore"] is not None else -1.0),
            -row["consensusScore"],
            row["symbol"],
        ),
    )
    for index, candidate in enumerate(entry_ordered, start=1):
        candidate["entryOpportunityRank"] = index

    risk_blocked = [
        row for row in entry_ordered
        if str(row.get("entryStatus", "")).startswith("blocked_")
    ]
    entry_qualified = [
        row for row in entry_ordered
        if not str(row.get("entryStatus", "")).startswith("blocked_")
    ]
    candidates = ranked[: int(max_items)]
    entry_qualified_candidates = entry_qualified[: int(max_items)]
    risk_blocked_candidates = risk_blocked[:20]
    for index, candidate in enumerate(candidates, start=1):
        candidate["rank"] = index
    for index, candidate in enumerate(entry_qualified_candidates, start=1):
        candidate["entryQualifiedRank"] = index
    for index, candidate in enumerate(risk_blocked_candidates, start=1):
        candidate["riskReviewRank"] = index
    technical_only.sort(
        key=lambda row: (
            row["technicalFamilyRank"],
            -row["technicalRankerSupport"],
            row["symbol"],
        )
    )
    technical_only = technical_only[:20]

    status = "shortlist_ready" if candidates else "no_qualifying_candidates"
    has_discoveries = bool(ranked)
    return {
        "schemaVersion": 3,
        "focusContractVersion": 3,
        "status": status,
        "asOf": as_of,
        "generatedAt": generated_at or datetime.now(timezone.utc).isoformat(),
        "method": "two-family mean-ranked RRF for discovery; separate entry-quality queue",
        "independentFamilies": ["V2 Discovery", "Technical (V3/PF/Liquidity-aware grouped)"],
        "statisticalIndependenceProven": False,
        "entryScoringVersion": ENTRY_SCORING_VERSION,
        "rankConstant": int(rank_constant),
        "maximumCandidates": int(max_items),
        "minimumIndependentFamilySupport": 2,
        "minimumEvidenceFamilies": 2,
        "availableRankers": available_rankers,
        "discoveryStatus": "available" if has_discoveries else "no_discoveries",
        "noResearchDiscoveries": not has_discoveries,
        "noQualifyingCandidates": not has_discoveries,  # Deprecated alias; refers to discovery only.
        "sourceRowCount": source_rows,
        "fullUniverseRowCount": full_universe_valid_rows,
        "fullUniverseRankedRowCount": full_universe_ranked_rows,
        "fullUniverseUnrankedRowCount": full_universe_unranked_rows,
        "fullUniverseCandidatesAdded": len(full_universe_added_symbols),
        "eligibleConsensusCount": len(ranked),
        "entryQualifiedCandidateCount": len(entry_qualified),
        "riskBlockedCandidateCount": len(risk_blocked),
        "rejectedSingleRankerOrLess": rejected_support,
        "rejectedInsufficientEvidence": rejected_evidence,
        "identityConflictsExcluded": len(conflicts),
        "rankedCandidates": ranked,
        "candidates": candidates,
        "entryQualifiedCandidates": entry_qualified_candidates,
        "technicalOnlyDiscoveries": technical_only,
        "riskBlockedCandidates": risk_blocked_candidates,
        "limitations": [
            "Discovery rank combines V2 Discovery with one grouped Technical family; V3, Precision-first and Liquidity-aware are correlated and do not count as independent votes.",
            "ConsensusScore is an ordinal research-priority score, not a probability, expected return or accuracy estimate.",
            "The main Top-5 is the strongest corroborated discovery list; entryQualifiedCandidates is a separate risk-screened queue, not trade approval.",
            "V2 Discovery and Technical are distinct software evidence families, not statistically independent observations."
            "Entry confirmation remains blocked when daily context is incomplete or late-extension/event-volume risks are present; no daily ranking can approve an entry.",
            "No candidate is tradeable by virtue of appearing here; the separate Trade Filter remains mandatory and fail-closed.",
            "Liquidity-aware ranking requires 0.25 crore median 20-session turnover; low-liquidity discoveries remain separately visible as technical-only or risk-reviewed.",
            "No more than five names are returned in each primary queue, and lists are not padded when fewer qualify.",
        ],
    }
