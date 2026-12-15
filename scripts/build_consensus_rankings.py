"""Build an auditable two-family consensus from Athena's released shadow rankers.

V2 Discovery is one family; V3, Precision-first and Liquidity-aware form one
correlated Technical family. This remains an ordinal research ranking only.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SHADOW_PATH = ROOT / "data" / "shadow" / "current.json"
OUTPUT_PATH = ROOT / "dashboard" / "consensus_rankings.json"

RANKERS = (
    ("v2Top50", "rank", "V2"),
    ("v3Top50", "V3_RANK", "V3"),
    ("precisionFirstTop50", "PRECISION_RANK", "Precision-first"),
    ("liquidityAwareTop50", "LAF_RANK", "Liquidity-aware"),
)
ELIGIBLE_CLASSES = {"Small Cap", "Mid Cap"}
ISIN_PATTERN = re.compile(r"^INE[A-Z0-9]{9}$")
ML_CHALLENGERS = ("Ridge", "Extra Trees", "Random Forest", "Histogram Gradient Boosting")
MISSING_RANK_PENALTY = 51  # first censored ordinal position after a published Top 50
RANK_CONSTANT = 60
MAX_TWO_FAMILY_RRF = 2.0 / (RANK_CONSTANT + 1)
MIN_V3_FEATURE_COVERAGE = 0.75
MIN_PRECISION_FEATURE_COVERAGE = 0.75
MIN_LAF_FEATURE_COVERAGE = 0.80
MIN_LAF_MEDIAN_TURNOVER_CR = 0.25


def _text(value: Any) -> str:
    return str(value or "").strip()


def _rank(value: Any) -> int | None:
    try:
        rank = int(value)
        if float(value) != rank or rank < 1:
            return None
        return rank
    except (TypeError, ValueError, OverflowError):
        return None


def _number(value: Any) -> float | None:
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _normalise_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "symbol": _text(row.get("symbol") or row.get("SYMBOL")).upper(),
        "series": _text(row.get("series") or row.get("SERIES")).upper(),
        "isin": _text(row.get("isin") or row.get("ISIN")).upper(),
        "marketCapClass": _text(row.get("marketCapClass") or row.get("MARKET_CAP_CLASS")),
    }


def build_consensus_rankings(shadow: dict[str, Any]) -> dict[str, Any]:
    """Return every corroborated candidate ranked by arithmetic mean model rank."""
    if not isinstance(shadow, dict) or shadow.get("status") != "shadow_rankings_only":
        return {
            "schemaVersion": 3,
            "consensusAlgorithmVersion": 3,
            "status": "blocked_invalid_shadow_input",
            "asOf": None,
            "method": "version 2 censored mean rank; missing Top-50 outputs penalised at 51",
            "availableRankers": [],
            "rankerCount": 0,
            "candidates": [],
            "modelChallengers": [
                {"name": name, "status": "not_in_live_consensus", "rankAvailable": False}
                for name in ML_CHALLENGERS
            ],
            "limitations": ["A valid shadow-rankings-only snapshot is required."],
        }

    as_of = _text(shadow.get("asOf"))
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of):
        raise ValueError("Shadow snapshot requires a valid ISO asOf date")
    if shadow.get("predictedReturns") is not False or shadow.get("probabilities") is not False:
        raise ValueError("Unexpected shadow schema: this consensus layer only accepts rank-only snapshots")

    available = [
        (source_key, rank_field, name)
        for source_key, rank_field, name in RANKERS
        if isinstance(shadow.get(source_key), list)
    ]
    if not available:
        return {
            "schemaVersion": 3,
            "consensusAlgorithmVersion": 3,
            "status": "no_rankers_available",
            "asOf": as_of,
            "method": "equal-weight arithmetic mean of available ordinal ranks",
            "availableRankers": [],
            "rankerCount": 0,
            "candidates": [],
            "modelChallengers": [
                {"name": name, "status": "not_in_live_consensus", "rankAvailable": False}
                for name in ML_CHALLENGERS
            ],
            "limitations": ["No released shadow ranking arrays are available for this session."],
        }

    records: dict[tuple[str, str], dict[str, Any]] = {}
    conflicts: set[tuple[str, str]] = set()
    source_row_count = 0
    eligible_source_rows = 0
    low_coverage_ranker_rows_excluded = {"V3": 0, "Precision-first": 0, "Liquidity-aware": 0}

    for source_key, rank_field, ranker_name in available:
        for row in shadow[source_key]:
            source_row_count += 1
            if not isinstance(row, dict):
                continue
            identity = _normalise_row(row)
            symbol, series = identity["symbol"], identity["series"]
            isin, category = identity["isin"], identity["marketCapClass"]
            rank = _rank(row.get(rank_field))
            if (
                not symbol
                or series != "EQ"
                or not ISIN_PATTERN.fullmatch(isin)
                or category not in ELIGIBLE_CLASSES
                or rank is None
            ):
                continue
            key = (symbol, series)
            item = records.get(key)
            if item is None:
                item = {
                    **identity,
                    "ranks": {},
                    "v2EvidenceFamilies": set(),
                    "precisionEvidenceFamilies": 0,
                    "lafEvidenceFamilies": 0,
                    "v2DiscoveryScore": None,
                    "v3Score": None,
                    "precisionScore": None,
                    "liquidityAwareScore": None,
                    "medianTurnoverCr": None,
                    "liquidityGatePassed": None,
                    "candidateTier": None,
                    "features": {},
                    "rankerCoverage": {},
                }
                records[key] = item
            elif item["isin"] != isin or item["marketCapClass"] != category:
                conflicts.add(key)
                continue

            coverage = None
            if ranker_name == "V3":
                coverage = _number(row.get("V3_FEATURE_COVERAGE"))
                item["rankerCoverage"][ranker_name] = coverage
                if coverage is None or coverage < MIN_V3_FEATURE_COVERAGE:
                    low_coverage_ranker_rows_excluded[ranker_name] += 1
                    continue
            elif ranker_name == "Precision-first":
                coverage = _number(row.get("PRECISION_FEATURE_COVERAGE"))
                item["rankerCoverage"][ranker_name] = coverage
                if coverage is None or coverage < MIN_PRECISION_FEATURE_COVERAGE:
                    low_coverage_ranker_rows_excluded[ranker_name] += 1
                    continue
            elif ranker_name == "Liquidity-aware":
                coverage = _number(row.get("LAF_FEATURE_COVERAGE"))
                turnover = _number(row.get("MEDIAN_TURNOVER_CR"))
                liquidity_ok = row.get("LAF_LIQUIDITY_GATE_PASSED") is True
                item["rankerCoverage"][ranker_name] = coverage
                if turnover is not None:
                    item["medianTurnoverCr"] = turnover
                item["liquidityGatePassed"] = bool(liquidity_ok and turnover is not None and turnover >= MIN_LAF_MEDIAN_TURNOVER_CR)
                if (
                    coverage is None or coverage < MIN_LAF_FEATURE_COVERAGE
                    or not item["liquidityGatePassed"]
                ):
                    low_coverage_ranker_rows_excluded[ranker_name] += 1
                    continue

            eligible_source_rows += 1
            prior = item["ranks"].get(ranker_name)
            if prior is None or rank < prior:
                item["ranks"][ranker_name] = rank

            if ranker_name == "V2":
                families = row.get("evidenceFamilies", [])
                if isinstance(families, list):
                    item["v2EvidenceFamilies"].update(
                        _text(family) for family in families if _text(family)
                    )
                item["v2DiscoveryScore"] = _number(row.get("v2DiscoveryScore"))
                item["candidateTier"] = _text(row.get("candidateTier")) or item["candidateTier"]
            elif ranker_name == "V3":
                item["v3Score"] = _number(row.get("V3_SCORE"))
            elif ranker_name == "Precision-first":
                item["precisionScore"] = _number(row.get("PRECISION_SCORE"))
                item["precisionEvidenceFamilies"] = max(
                    item["precisionEvidenceFamilies"],
                    _rank(row.get("PRECISION_EVIDENCE_FAMILIES")) or 0,
                )
            elif ranker_name == "Liquidity-aware":
                item["liquidityAwareScore"] = _number(row.get("LAF_SCORE"))
                item["lafEvidenceFamilies"] = max(
                    item["lafEvidenceFamilies"],
                    _rank(row.get("LAF_EVIDENCE_FAMILIES")) or 0,
                )
                item["medianTurnoverCr"] = _number(row.get("MEDIAN_TURNOVER_CR"))
                item["liquidityGatePassed"] = row.get("LAF_LIQUIDITY_GATE_PASSED") is True

            # Preserve the available source features regardless of which
            # technical ranker supplied the row; missing values stay missing.
            for feature in (
                "RET1", "RET5", "RET20", "REL_VOL20", "REL_TURN20",
                "BREAK20", "CLOSE_LOCATION", "VOL_NORM_MOM", "MEDIAN_TURNOVER_CR",
            ):
                value = _number(row.get(feature))
                if value is not None:
                    item["features"][feature] = value

    consensus = []
    rejected_single = 0
    rejected_evidence = 0
    valid_union = 0

    for key, item in records.items():
        if key in conflicts:
            continue
        valid_union += 1
        ranks = item["ranks"]
        support = len(ranks)
        technical_names = [
            ranker_name for _, _, ranker_name in available
            if ranker_name in {"V3", "Precision-first", "Liquidity-aware"}
        ]
        technical_observed = [ranks[name] for name in technical_names if name in ranks]
        v2_rank = ranks.get("V2")
        technical_rank = None
        if technical_observed and technical_names:
            # The Technical family is one correlated evidence family. Top-50
            # omissions are censored within that family, not counted as new votes.
            technical_censored = [
                ranks.get(name, MISSING_RANK_PENALTY) for name in technical_names
            ]
            technical_rank = sum(technical_censored) / float(len(technical_censored))
        family_ranks = {}
        if v2_rank is not None:
            family_ranks["Discovery"] = float(v2_rank)
        if technical_rank is not None:
            family_ranks["Technical"] = float(technical_rank)
        family_support = len(family_ranks)
        evidence_count = max(
            len(item["v2EvidenceFamilies"]),
            item["precisionEvidenceFamilies"],
            item["lafEvidenceFamilies"],
        )
        if family_support < 2:
            rejected_single += 1
            continue
        if evidence_count < 2:
            rejected_evidence += 1
            continue

        mean_observed_rank = sum(ranks.values()) / float(len(ranks))
        family_rank_values = list(family_ranks.values())
        mean_rank = sum(family_rank_values) / float(len(family_rank_values))
        rank_std_dev = math.sqrt(
            sum((rank - mean_rank) ** 2 for rank in family_rank_values)
            / float(len(family_rank_values))
        )
        rank_range = max(family_rank_values) - min(family_rank_values)
        top10_votes = sum(rank <= 10 for rank in family_rank_values)
        # Match the published discovery focus exactly: reciprocal-rank fusion
        # of V2 Discovery plus one grouped Technical family.
        rrf_raw = sum(1.0 / (RANK_CONSTANT + rank) for rank in family_rank_values)
        consensus_score = 100.0 * rrf_raw / MAX_TWO_FAMILY_RRF
        consensus.append({
            "symbol": item["symbol"],
            "series": item["series"],
            "isin": item["isin"],
            "marketCapClass": item["marketCapClass"],
            "v2Rank": v2_rank,
            "v3Rank": ranks.get("V3"),
            "precisionFirstRank": ranks.get("Precision-first"),
            "liquidityAwareRank": ranks.get("Liquidity-aware"),
            "technicalFamilyRank": round(technical_rank, 3) if technical_rank is not None else None,
            "familyRanks": family_ranks,
            "independentFamilySupport": family_support,
            "independentFamilyCount": 2,
            "technicalRankerSupport": len(technical_observed),
            "technicalRankerCount": len(technical_names),
            "modelSupport": support,
            "modelCount": len(available),
            "modelCoveragePct": round(100.0 * support / len(available), 1),
            "meanRank": round(mean_rank, 3),
            "consensusScore": round(consensus_score, 4),
            "consensusScoreType": "Two-family RRF; not probability or expected return",
            "observedMeanRank": round(mean_observed_rank, 3),
            "missingRankCount": len(available) - support,
            "missingRankPenalty": MISSING_RANK_PENALTY,
            "technicalMissingRankCount": len(technical_names) - len(technical_observed),
            "rankStdDev": round(rank_std_dev, 3),
            "rankRange": rank_range,
            "top10Votes": top10_votes,
            "evidenceFamilyCount": evidence_count,
            "v2DiscoveryScore": item["v2DiscoveryScore"],
            "v3Score": item["v3Score"],
            "precisionScore": item["precisionScore"],
            "liquidityAwareScore": item["liquidityAwareScore"],
            "medianTurnoverCr": item["medianTurnoverCr"],
            "liquidityGatePassed": item["liquidityGatePassed"],
            "candidateTier": item["candidateTier"],
            "features": item["features"],
            "rankerCoverage": item["rankerCoverage"],
            "consensusLabel": "Full technical agreement" if len(technical_observed) == len(technical_names) else "Partial technical agreement",
        })

    consensus.sort(key=lambda row: (
        -row["consensusScore"],
        row["rankStdDev"],
        row["rankRange"],
        row["symbol"],
    ))
    for index, candidate in enumerate(consensus, start=1):
        candidate["cumulativeRank"] = index

    support_counts = {
        str(support): sum(1 for row in consensus if row["independentFamilySupport"] == support)
        for support in range(1, 3)
    }
    ranker_descriptions = {
        "V2": "Existing six-agent discovery ensemble; heuristic ranking, not a fitted prediction model.",
        "V3": "Feature-percentile technical baseline; part of the grouped technical evidence family.",
        "Precision-first": "Evidence-family ranking heuristic; correlated with V3 and counted inside the Technical family.",
        "Liquidity-aware": "V3.2 capped-relative-activity and absolute-liquidity challenger; grouped inside the Technical family.",
    }
    universe = shadow.get("universe")
    universe_rows = universe.get("rows") if isinstance(universe, dict) else None
    return {
        "schemaVersion": 3,
        "consensusAlgorithmVersion": 3,
        "status": "available" if consensus else "no_qualifying_consensus_candidates",
        "asOf": as_of,
        "sourceRankingAlgorithmVersion": _text(shadow.get("rankingAlgorithmVersion")) or "legacy-v3.0",
        "generatedAt": _text(shadow.get("createdAt")) or None,
        "method": "Two-family reciprocal-rank fusion, matching the daily focus list: V2 Discovery plus one grouped Technical family. Correlated technical rankers are not counted as separate votes.",
        "rankAggregation": {
            "reportedRank": "descending two-family RRF score, normalised to 0-100; matches daily focus ranking",
            "reportedMeanRank": "diagnostic equal-weight mean of the two family ranks",
            "observedMeanRank": "diagnostic raw ranker average; not used as the consensus rank",
            "rankConstant": RANK_CONSTANT,
            "maximumTwoFamilyRRF": MAX_TWO_FAMILY_RRF,
            "technicalFamilyRank": "mean technical rank; missing Top-50 ranks are censored at 51",
            "missingRankPenalty": MISSING_RANK_PENALTY,
            "missingRankInterpretation": "candidate not present in a technical ranker's published Top-50 output; exact ordinal rank is unknown",
            "independentFamilies": ["Discovery", "Technical"],
        },
        "rankDirection": "descending",
        "availableRankers": [
            {"name": name, "sourceKey": source_key, "description": ranker_descriptions[name]}
            for source_key, _, name in available
        ],
        "rankerCount": len(available),
        "independentFamilyCount": 2,
        "independentFamilies": ["Discovery", "Technical"],
        "statisticalIndependenceProven": False,
        "universeRows": universe_rows,
        "sourceRowCount": source_row_count,
        "eligibleSourceRows": eligible_source_rows,
        "lowCoverageRankerRowsExcluded": low_coverage_ranker_rows_excluded,
        "rankerCoverageThresholds": {
            "V3_FEATURE_COVERAGE": MIN_V3_FEATURE_COVERAGE,
            "PRECISION_FEATURE_COVERAGE": MIN_PRECISION_FEATURE_COVERAGE,
            "LAF_FEATURE_COVERAGE": MIN_LAF_FEATURE_COVERAGE,
            "LAF_MIN_MEDIAN_TURNOVER_CR": MIN_LAF_MEDIAN_TURNOVER_CR,
            "minimumIndependentFamilySupport": 2,
        },
        "eligibleUnionCount": valid_union,
        "consensusCandidateCount": len(consensus),
        "rejectedSingleRanker": rejected_single,
        "rejectedInsufficientEvidence": rejected_evidence,
        "identityConflictsExcluded": len(conflicts),
        "supportCounts": support_counts,
        "singleRankerOnlyCount": rejected_single,
        "candidates": consensus,
        "modelChallengers": [
            {
                "name": name,
                "status": "not_in_live_consensus",
                "rankAvailable": False,
                "reason": "No released, audited current-session rank is present in the shadow snapshot. This model is excluded rather than assigned an inferred rank.",
            }
            for name in ML_CHALLENGERS
        ],
        "predictionStatus": {
            "predictedReturnsAvailable": False,
            "calibratedProbabilitiesAvailable": False,
            "historicalValidation": shadow.get("historicalValidation"),
        },
        "limitations": [
            "Only published V2, V3, Precision-first and Liquidity-aware top-50 arrays contribute ranker positions; full-universe features are preserved separately for diagnostics.",
            "Candidates require both V2 Discovery and the grouped Technical family; the V3, Precision-first and Liquidity-aware outputs are not treated as independent votes.",
            "The Technical-family rank uses the mean of the available technical ranks and a censored boundary of 51 for missing Top-50 outputs.",
            "The Liquidity-aware challenger applies a 0.25 crore median-turnover floor. This is a research screen, not execution-grade liquidity certification.",
            "Rank agreement is not a probability, forecast accuracy, expected return or proof of predictive independence.",
            "The four fitted ML challengers are not included because no released current-session model ranks are available.",
            "The versioned RRF Top-5 focus is a separate research-prioritisation output; entry-quality review is maintained in a separate queue.",
            "Discovery and Technical are distinct software evidence families, not statistically independent observations."
            "The independent fail-closed Trade Filter remains mandatory; consensus rank does not grant tradeability.",
        ],
    }


def persist_consensus_archive(result: dict[str, Any], root: Path = ROOT) -> tuple[dict[str, Any], str]:
    """Persist the first consensus output for a session and never rewrite it."""
    as_of = _text(result.get("asOf"))
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of):
        raise ValueError("Cannot archive consensus without a valid session date")
    directory = Path(root) / "data" / "consensus" / "daily"
    directory.mkdir(parents=True, exist_ok=True)
    source_version = _text(result.get("sourceRankingAlgorithmVersion"))
    suffix = "-v2-v3.2" if source_version == "athena-v3.2" else "-v2-v3.1" if source_version == "athena-v3.1" else "-v2"
    destination = directory / f"{as_of}{suffix}.json"
    if destination.exists():
        frozen = json.loads(destination.read_text(encoding="utf-8"))
        if frozen.get("asOf") != as_of or not isinstance(frozen.get("candidates"), list):
            raise ValueError(f"Existing consensus archive is invalid for {as_of}")
        return frozen, "preserved_existing_immutable_archive"
    temporary = destination.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(destination)
    return result, "created_new_immutable_archive"


def main() -> int:
    if not SHADOW_PATH.is_file():
        raise SystemExit(f"Shadow ranking input not found: {SHADOW_PATH}")
    try:
        shadow = json.loads(SHADOW_PATH.read_text(encoding="utf-8"))
        result = build_consensus_rankings(shadow)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise SystemExit(f"Cannot build consensus ranking: {type(exc).__name__}: {exc}") from exc
    if result["status"] in {"blocked_invalid_shadow_input", "no_rankers_available"}:
        raise SystemExit("Cannot publish consensus ranking: " + result["status"])
    frozen_result, archive_status = persist_consensus_archive(result)
    frozen_result["archiveStatus"] = archive_status
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = OUTPUT_PATH.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(frozen_result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(OUTPUT_PATH)
    print(json.dumps({
        "status": frozen_result["status"],
        "asOf": frozen_result["asOf"],
        "archiveStatus": archive_status,
        "availableRankers": [row["name"] for row in frozen_result["availableRankers"]],
        "consensusCandidateCount": frozen_result["consensusCandidateCount"],
        "singleRankerOnlyCount": frozen_result["singleRankerOnlyCount"],
        "mlChallengersWithoutRanks": len(frozen_result["modelChallengers"]),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
