#!/usr/bin/env python3
"""Persist an immutable, research-only Athena challenger report."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def read_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def write_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False, default=str) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def persist(
    report_path: Path,
    output_dir: Path,
    readiness_path: Path | None = None,
    source_commit: str | None = None,
) -> dict[str, Any]:
    report_path = Path(report_path)
    output_dir = Path(output_dir)
    if not report_path.is_file():
        raise FileNotFoundError(f"Model challenger report not found: {report_path}")
    report = read_json(report_path)
    if report.get("schema_version") != 1:
        raise ValueError("Unsupported model challenger report schema")
    if not isinstance(report.get("walk_forward"), dict) or not isinstance(report.get("release_gate"), dict):
        raise ValueError("Model challenger report is missing walk-forward or release-gate evidence")
    if report.get("probabilities_allowed") is not False or report.get("predicted_returns_allowed") is not False:
        raise ValueError("Research-only challenger report must not publish probabilities or predicted returns")

    latest_fit = report.get("latest_fit") if isinstance(report.get("latest_fit"), dict) else {}
    walk_forward = report["walk_forward"]
    readiness: dict[str, Any] = {}
    if readiness_path and Path(readiness_path).is_file():
        readiness = read_json(Path(readiness_path))
    as_of = (
        latest_fit.get("asOf")
        or walk_forward.get("latest_session")
        or readiness.get("latestVerifiedSession")
        or readiness.get("lastSession")
        or (
            readiness.get("price_panel", {}).get("latest_session")
            if isinstance(readiness.get("price_panel"), dict) else None
        )
        or (readiness.get("manifest", {}).get("latest_verified_session") if isinstance(readiness.get("manifest"), dict) else None)
        or readiness.get("asOf")
    )
    if as_of is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(as_of)):
        raise ValueError("Model challenger asOf must be an ISO session date")

    candidates = latest_fit.get("candidates", [])
    if not isinstance(candidates, list) or len(candidates) > 5:
        raise ValueError("Research challenger must publish no more than five candidates")
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise ValueError("Model challenger candidate rows must be objects")
        if candidate.get("probability") is not None or candidate.get("predictedReturnPct") is not None:
            raise ValueError("Research challenger candidates cannot contain probabilities or predicted returns")

    digest = hashlib.sha256(report_path.read_bytes()).hexdigest()
    payload = {
        "schemaVersion": 1,
        "asOf": str(as_of) if as_of else None,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "source": "NSE Bhavcopy Small/Mid-cap EQ research challenger; training rights and release gates must be verified",
        "sourceReportSha256": digest,
        "sourceCommit": source_commit,
        "report": report,
        "trainingReadiness": readiness or {"status": "not_available"},
        "researchOnly": True,
        "probabilitiesAllowed": False,
        "predictedReturnsAllowed": False,
    }

    archive_status = "no_session_archive"
    if as_of:
        archive = output_dir / "daily" / f"{as_of}.json"
        if archive.exists():
            frozen = read_json(archive)
            if frozen.get("asOf") != str(as_of):
                raise ValueError("Existing immutable challenger archive has mismatched session date")
            archive_status = "preserved_existing_immutable_archive"
        else:
            write_atomic(archive, payload)
            archive_status = "created_new_immutable_archive"

    current = dict(payload)
    current["archiveStatus"] = archive_status
    write_atomic(output_dir / "current.json", current)
    return {
        "status": report.get("status"),
        "asOf": payload["asOf"],
        "trainingStarted": report.get("training_started") is True,
        "releaseReady": report["release_gate"].get("ready") is True,
        "candidateCount": len(candidates),
        "archiveStatus": archive_status,
        "sourceReportSha256": digest,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, default=Path("build/athena-audit/model_training_report.json"))
    parser.add_argument("--readiness", type=Path, default=Path("build/athena-audit/training_readiness.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("build/athena-audit/persisted"))
    parser.add_argument("--source-commit", default=None)
    args = parser.parse_args()
    result = persist(args.report, args.output_dir, args.readiness, args.source_commit)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
