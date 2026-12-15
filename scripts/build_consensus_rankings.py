"""Build an auditable mean-rank consensus from Athena's released shadow rankers.

This is a separate aggregation layer. It does not modify any source ranker,
their candidate order, scores, thresholds, or the existing RRF Top-5 focus list.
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
)
ELIGIBLE_CLASSES = {"Small Cap", "Mid Cap"}
ISIN_PATTERN = re.compile(r"^INE[A-Z0-9]{9}$")
ML_CHALLENGERS = ("Ridge", "Extra Trees", "Random Forest", "Histogram Gradient Boosting")
MISSING_RANK_PENALTY = 51  # first censored ordinal position after a published Top 50
MIN_V3_FEATURE_COVERAGE = 0.75
MIN_PRECISION_FEATURE_COVERAGE = 0.75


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
            "schemaVersion": 2,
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
            "schemaVersion": 2,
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
    low_coverage_ranker_rows_excluded = {"V3": 0, "Precision-first": 0}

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
                    "v2DiscoveryScore": None,
                    "v3Score": None,
                    "precisionScore": None,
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
                for feature in ("RET1", "RET5", "RET20", "REL_VOL20", "REL_TURN20", "BREAK20"):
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
        evidence_count = max(
            len(item["v2EvidenceFamilies"]),
            item["precisionEvidenceFamilies"],
        )
        if support < 2:
            rejected_single += 1
            continue
        if evidence_count < 2:
            rejected_evidence += 1
            continue

        observed_rank_values = list(ranks.values())
        # Missing published Top-50 membership is censored, not an observed rank.
        # Penalise it at the first position outside the released range while
        # retaining the observed-rank mean separately for audit.
        censored_rank_values = [
            ranks.get(ranker_name, MISSING_RANK_PENALTY)
            for _, _, ranker_name in available
        ]
        mean_observed_rank = sum(observed_rank_values) / len(observed_rank_values)
        mean_rank = sum(censored_rank_values) / len(censored_rank_values)
        rank_std_dev = math.sqrt(
            sum((rank - mean_rank) ** 2 for rank in censored_rank_values)
            / len(censored_rank_values)
        )
        rank_range = max(censored_rank_values) - min(censored_rank_values)
        top10_votes = sum(rank <= 10 for rank in observed_rank_values)
        consensus.append({
            "symbol": item["symbol"],
            "series": item["series"],
            "isin": item["isin"],
            "marketCapClass": item["marketCapClass"],
            "v2Rank": ranks.get("V2"),
            "v3Rank": ranks.get("V3"),
            "precisionFirstRank": ranks.get("Precision-first"),
            "modelSupport": support,
            "modelCount": len(available),
            "modelCoveragePct": round(100.0 * support / len(available), 1),
            "meanRank": round(mean_rank, 3),
            "observedMeanRank": round(mean_observed_rank, 3),
            "missingRankCount": len(available) - support,
            "missingRankPenalty": MISSING_RANK_PENALTY,
            "rankStdDev": round(rank_std_dev, 3),
            "rankRange": rank_range,
            "top10Votes": top10_votes,
            "evidenceFamilyCount": evidence_count,
            "v2DiscoveryScore": item["v2DiscoveryScore"],
            "v3Score": item["v3Score"],
            "precisionScore": item["precisionScore"],
            "candidateTier": item["candidateTier"],
            "features": item["features"],
            "rankerCoverage": item["rankerCoverage"],
            "consensusLabel": "Full agreement" if support == len(available) else "Partial agreement",
        })

    consensus.sort(key=lambda row: (
        row["meanRank"],
        -row["modelSupport"],
        row["rankStdDev"],
        row["symbol"],
    ))
    for index, candidate in enumerate(consensus, start=1):
        candidate["cumulativeRank"] = index

    support_counts = {
        str(support): sum(1 for row in consensus if row["modelSupport"] == support)
        for support in range(2, len(available) + 1)
    }
    ranker_descriptions = {
        "V2": "Existing six-agent discovery ensemble; heuristic ranking, not a fitted prediction model.",
        "V3": "Athena 3.0 feature-percentile ranker; heuristic shadow ranking, not a fitted prediction model.",
        "Precision-first": "Evidence-family ranking heuristic; not fitted or probability-calibrated.",
    }
    universe = shadow.get("universe")
    universe_rows = universe.get("rows") if isinstance(universe, dict) else None
    return {
        "schemaVersion": 2,
        "consensusAlgorithmVersion": 2,
        "status": "available" if consensus else "no_qualifying_consensus_candidates",
        "asOf": as_of,
        "sourceRankingAlgorithmVersion": _text(shadow.get("rankingAlgorithmVersion")) or "legacy-v3.0",
        "generatedAt": _text(shadow.get("createdAt")) or None,
        "method": "Equal-weight ordinal aggregation across all active rankers; missing published Top-50 ranks are censored at 51. The penalty is a boundary, not an inferred actual rank.",
        "rankAggregation": {
            "reportedMeanRank": "censored composite of every active ranker",
            "observedMeanRank": "diagnostic only; excludes missing ranker outputs",
            "missingRankPenalty": MISSING_RANK_PENALTY,
            "missingRankInterpretation": "candidate not present in that ranker's published Top-50 output; exact ordinal rank is unknown",
        },
        "rankDirection": "ascending",
        "availableRankers": [
            {"name": name, "sourceKey": source_key, "description": ranker_descriptions[name]}
            for source_key, _, name in available
        ],
        "rankerCount": len(available),
        "universeRows": universe_rows,
        "sourceRowCount": source_row_count,
        "eligibleSourceRows": eligible_source_rows,
        "lowCoverageRankerRowsExcluded": low_coverage_ranker_rows_excluded,
        "rankerCoverageThresholds": {
            "V3_FEATURE_COVERAGE": MIN_V3_FEATURE_COVERAGE,
            "PRECISION_FEATURE_COVERAGE": MIN_PRECISION_FEATURE_COVERAGE,
            "minimumValidRankerSupport": 2,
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
            "Only the published V2, V3 and Precision-first top-50 ranking arrays are included; this is not a full-universe model rank for every security.",
            "Candidates require at least two active rankers and at least two existing independent evidence families, matching the existing focus-list corroboration gate.",
            "A missing rank means the candidate was not present in that ranker's published Top-50 output. The composite assigns a censored boundary penalty of 51 for ordering, not an inferred actual rank; observedMeanRank is retained separately for audit.",
            "Rank agreement is not a probability, forecast accuracy, expected return or proof of predictive independence.",
            "The four fitted ML challengers are not included because no released current-session model ranks are available.",
            "The existing Reciprocal Rank Fusion Top-5 focus list remains unchanged and is a separate research-prioritisation output.",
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
    suffix = "-v2-v3.1" if source_version == "athena-v3.1" else "-v2"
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
