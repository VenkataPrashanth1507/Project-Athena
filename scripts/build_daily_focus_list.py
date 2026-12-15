"""Build an immutable daily Top-5 focus-list archive from Athena shadow rankings."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from daily_focus_list import build_focus_list  # noqa: E402


def _version_suffix(ranking_algorithm_version: str | None) -> str:
    return "-v3.2" if ranking_algorithm_version == "athena-v3.2" else "-v3.1" if ranking_algorithm_version == "athena-v3.1" else ""


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT.resolve()))
    except ValueError:
        return str(path.resolve())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=ROOT / "data" / "shadow" / "current.json")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data" / "focus")
    parser.add_argument("--feature-input", type=Path, default=None,
                        help="Exact-date full-universe feature sidecar; defaults to data/shadow/features/daily/<asOf>.json")
    args = parser.parse_args()

    if not args.input.is_file():
        raise SystemExit(f"Shadow input not found: {args.input}")
    try:
        shadow = json.loads(args.input.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Cannot read valid shadow JSON: {type(exc).__name__}") from exc

    # Immutable shadow archives predate inline feature-universe support. Join
    # the matching immutable sidecar by exact session date; never use the
    # latest sidecar for an older forecast snapshot.
    ranking_version = str(shadow.get("rankingAlgorithmVersion") or "legacy-v3.0")
    version_suffix = _version_suffix(ranking_version)
    feature_path = args.feature_input or (
        ROOT / "data" / "shadow" / "features" / "daily"
        / f"{shadow.get('asOf', '')}{version_suffix}.json"
    )
    if feature_path.is_file():
        try:
            feature_payload = json.loads(feature_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SystemExit(f"Cannot read valid feature sidecar: {type(exc).__name__}") from exc
        if (
            feature_payload.get("asOf") != shadow.get("asOf")
            or not isinstance(feature_payload.get("rows"), list)
            or len(feature_payload["rows"]) != int(feature_payload.get("rowCount", -1))
        ):
            raise SystemExit("Feature sidecar date or row-count integrity check failed.")
        # Historical backfills use today's ranker code and are useful for
        # diagnostics, but cannot be treated as the exact published ranking.
        # Only same-run frozen ranks may influence the live focus shortlist.
        rank_comparable = feature_payload.get("rankComparableToPublished")
        if rank_comparable is None:
            # Backward-compatible provenance check for sidecars created before
            # the explicit boolean was added. Historical NSE reconstructions
            # have a different source string and remain excluded.
            rank_comparable = (
                "same verified point-in-time dashboard cross-section"
                in str(feature_payload.get("source") or "")
            )
        if rank_comparable is True:
            shadow["featureUniverse"] = feature_payload["rows"]
            shadow["featureUniverseRows"] = len(feature_payload["rows"])
            shadow["featureUniverseRankComparable"] = True

    result = build_focus_list(shadow, generated_at=datetime.now(timezone.utc).isoformat())
    if result["status"].startswith("blocked_"):
        raise SystemExit(result["message"])

    # Keep the full frozen ranking in a separate sidecar so the compact focus
    # pointer remains small while performance evaluation can compare every row.
    ranked_candidates = result.pop("rankedCandidates", None)
    if not isinstance(ranked_candidates, list) or not ranked_candidates:
        raise SystemExit("Full entry-opportunity ranking is missing; refusing an incomplete ranking archive.")

    as_of = result["asOf"]
    archive_dir = args.output_dir / "daily"
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive = archive_dir / f"{as_of}{version_suffix}.json"
    current = args.output_dir / "current.json"
    args.output_dir.mkdir(parents=True, exist_ok=True)

    if archive.exists():
        try:
            frozen = json.loads(archive.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SystemExit("Existing immutable archive is unreadable; refusing to overwrite it.") from exc
        if frozen.get("asOf") != as_of:
            raise SystemExit("Existing focus-list archive has a mismatched session date.")
        archive_status = "preserved_existing_immutable_archive"
    else:
        archive_status = "created_new_immutable_archive"
        temporary = archive.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        temporary.replace(archive)

    ranking_dir = args.output_dir / "rankings" / "daily"
    ranking_dir.mkdir(parents=True, exist_ok=True)
    ranking_archive = ranking_dir / f"{as_of}{version_suffix}.json"
    ranking_fields = (
        "symbol", "series", "isin", "marketCapClass",
        "consensusRank", "entryOpportunityRank", "consensusScore",
        "entryOpportunityScore", "riskPenaltyPoints", "entryStatus",
        "riskFlags", "rankerSupport", "engineRanks", "evidenceFamilyCount",
        "candidateTier",
    )
    compact_ranked_candidates = [
        {field: row.get(field) for field in ranking_fields}
        for row in ranked_candidates if isinstance(row, dict)
    ]
    ranking_payload = {
        "schemaVersion": 2 if version_suffix else 1,
        "asOf": as_of,
        "rankingAlgorithmVersion": ranking_version,
        "generatedAt": result.get("generatedAt"),
        "entryScoringVersion": result.get("entryScoringVersion"),
        "rankCount": len(compact_ranked_candidates),
        "rankedCandidates": compact_ranked_candidates,
        "rankBasis": "Frozen same-session V2/V3/Precision-first outputs plus exact-date feature sidecar where available",
        "featureUniverseRankComparable": shadow.get("featureUniverseRankComparable") is True,
    }
    if ranking_archive.exists():
        try:
            frozen_ranking = json.loads(ranking_archive.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SystemExit("Existing ranking archive is unreadable; refusing to overwrite it.") from exc
        if (
            frozen_ranking.get("asOf") != as_of
            or frozen_ranking.get("entryScoringVersion") != result.get("entryScoringVersion")
            or frozen_ranking.get("rankCount") != len(frozen_ranking.get("rankedCandidates", []))
        ):
            raise SystemExit("Existing ranking archive failed date/version/integrity checks.")
        ranking_archive_status = "preserved_existing_immutable_archive"
    elif archive_status == "created_new_immutable_archive":
        temporary = ranking_archive.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(ranking_payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        temporary.replace(ranking_archive)
        ranking_archive_status = "created_new_immutable_archive"
    else:
        # Never backfill a frozen date from today's ranker code: that would
        # silently rewrite the historical prediction being evaluated.
        ranking_archive_status = "not_created_legacy_focus_archive"

    # The daily archive remains byte-for-byte immutable. The mutable current
    # pointer is rebuilt from the latest validated shadow snapshot using the
    # current schema/entry-risk logic, so an old archive schema cannot break CI
    # or pin the live pointer to obsolete annotations.
    current_payload = dict(result)
    current_payload["rankingAlgorithmVersion"] = ranking_version
    current_payload["archiveStatus"] = archive_status
    current_payload["archiveAsOf"] = as_of
    current_payload["rankingArchiveStatus"] = ranking_archive_status
    current_payload["rankingArchive"] = (
        _display_path(ranking_archive)
        if ranking_archive_status != "not_created_legacy_focus_archive" else None
    )
    current_tmp = current.with_suffix(".json.tmp")
    current_tmp.write_text(
        json.dumps(current_payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    current_tmp.replace(current)
    print(json.dumps({
        "status": current_payload["status"],
        "asOf": as_of,
        "candidateCount": len(current_payload["candidates"]),
        "archive": _display_path(archive),
        "current": _display_path(current),
        "archiveStatus": archive_status,
        "rankingArchive": _display_path(ranking_archive),
        "rankingArchiveStatus": ranking_archive_status,
        "rankingCount": len(ranked_candidates),
        "currentContractVersion": current_payload.get("focusContractVersion", 1),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
