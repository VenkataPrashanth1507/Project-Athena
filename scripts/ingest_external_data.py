#!/usr/bin/env python3
"""Immutable intake for externally supplied public or licensed Athena datasets.

Files are copied byte-for-byte into data/raw/external. Metadata, SHA-256 and
licence-evidence links are retained. This importer never makes a dataset
training-eligible; normalization, source rights review and TDG are separate.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INCOMING = ROOT / "data" / "incoming"
DEFAULT_RAW = ROOT / "data" / "raw" / "external"
DEFAULT_REPORT = ROOT / "data" / "external" / "ingestion_manifest.json"
ALLOWED_EXTENSIONS = {".csv", ".gz", ".zip", ".xlsx", ".xls", ".parquet", ".json", ".pdf", ".txt"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_source(value: str) -> str:
    cleaned = "".join(ch.lower() if ch.isalnum() or ch in "-_" else "_" for ch in value.strip())
    cleaned = cleaned.strip("_")
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError("Invalid source_name")
    return cleaned


def _read_metadata(path: Path) -> dict[str, Any]:
    metadata_path = path.with_name(path.name + ".metadata.json")
    if not metadata_path.is_file():
        raise FileNotFoundError(f"Required metadata sidecar is missing: {metadata_path.name}")
    value = json.loads(metadata_path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Metadata sidecar must contain a JSON object")
    required = ("source_name", "source_url", "retrieved_at_utc", "usage_scope")
    missing = [key for key in required if not str(value.get(key) or "").strip()]
    if missing:
        raise ValueError("Metadata sidecar missing required fields: " + ", ".join(missing))
    if path.suffix.lower() not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Unsupported input file extension: {path.suffix}")
    return value


def _verify_evidence(incoming_root: Path, metadata: dict[str, Any]) -> tuple[bool, dict[str, Any] | None]:
    relative = metadata.get("licence_evidence_path")
    if not relative:
        return False, None
    candidate = (incoming_root / str(relative)).resolve()
    if incoming_root.resolve() not in candidate.parents or not candidate.is_file():
        return False, {"path": str(relative), "status": "missing_or_outside_incoming"}
    return True, {
        "path": str(relative),
        "sha256": sha256_file(candidate),
        "bytes": candidate.stat().st_size,
    }


def ingest(incoming_dir: Path = DEFAULT_INCOMING, raw_dir: Path = DEFAULT_RAW,
           report_path: Path = DEFAULT_REPORT) -> dict[str, Any]:
    incoming_dir = incoming_dir.resolve()
    raw_dir = raw_dir.resolve()
    report_path = report_path.resolve()
    raw_dir.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)

    files = sorted(
        path for path in incoming_dir.rglob("*")
        if path.is_file()
        and not path.name.endswith(".metadata.json")
        and path.suffix.lower() in ALLOWED_EXTENSIONS
        and "licences" not in path.relative_to(incoming_dir).parts
    ) if incoming_dir.is_dir() else []

    entries, errors = [], []
    for source_path in files:
        relative = source_path.relative_to(incoming_dir)
        try:
            metadata = _read_metadata(source_path)
            source = _safe_source(str(metadata["source_name"]))
            raw_hash = sha256_file(source_path)
            expected_hash = metadata.get("expected_sha256")
            if expected_hash and str(expected_hash).lower() != raw_hash:
                raise ValueError("SHA-256 does not match expected_sha256 in metadata")
            evidence_present, evidence = _verify_evidence(incoming_dir, metadata)
            rights_reviewed = metadata.get("usage_rights_reviewed") is True
            training_permitted = metadata.get("training_use_permitted") is True
            licence_reference_present = bool(str(metadata.get("licence_reference") or "").strip())
            rights_verified = evidence_present and rights_reviewed and training_permitted and licence_reference_present
            destination_dir = raw_dir / source
            destination_dir.mkdir(parents=True, exist_ok=True)
            destination = destination_dir / source_path.name
            if destination.exists():
                if sha256_file(destination) != raw_hash:
                    destination = destination_dir / f"{source_path.stem}_{raw_hash[:12]}{source_path.suffix}"
            if destination.exists():
                if sha256_file(destination) != raw_hash:
                    raise ValueError("Destination already exists with different bytes")
                stored = "already_present_identical"
            else:
                shutil.copy2(source_path, destination)
                stored = "copied_immutable_original"
            if sha256_file(destination) != raw_hash:
                raise ValueError("Post-copy SHA-256 verification failed")

            entries.append({
                "input_path": relative.as_posix(),
                "source_name": str(metadata["source_name"]),
                "source_url": str(metadata["source_url"]),
                "retrieved_at_utc": str(metadata["retrieved_at_utc"]),
                "published_at": metadata.get("published_at"),
                "effective_from": metadata.get("effective_from"),
                "effective_to": metadata.get("effective_to"),
                "file_type": source_path.suffix.lower(),
                "raw_path": destination.relative_to(ROOT).as_posix() if ROOT in destination.parents else str(destination),
                "sha256": raw_hash,
                "bytes": source_path.stat().st_size,
                "storage_status": stored,
                "licence_reference": metadata.get("licence_reference"),
                "usage_scope": str(metadata["usage_scope"]),
                "training_use_permitted_attested": training_permitted,
                "usage_rights_reviewed_attested": rights_reviewed,
                "licence_evidence": evidence,
                "source_usage_rights_verified": rights_verified,
                "training_eligible": False,
                "next_step": "Normalize and validate schema, point-in-time coverage and source rights; run TDG before model use.",
            })
        except Exception as exc:
            errors.append({
                "input_path": relative.as_posix(),
                "error_type": type(exc).__name__,
                "error": str(exc),
                "status": "not_ingested",
            })

    report = {
        "schema_version": 1,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "status": "complete" if files and not errors else ("partial" if entries or errors else "empty"),
        "files_seen": len(files),
        "files_ingested": len(entries),
        "files_rejected": len(errors),
        "training_started": False,
        "training_eligible_files": 0,
        "entries": entries,
        "errors": errors,
        "policy": {
            "original_files_preserved": True,
            "raw_files_are_never_modified": True,
            "metadata_is_required": True,
            "licence_evidence_and_manual_rights_review_are_required_for_rights_attestation": True,
            "ingestion_does_not_bypass_tdG": True,
            "no_synthetic_history_or_backfilling": True,
        },
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "files_seen": report["files_seen"],
        "files_ingested": report["files_ingested"],
        "files_rejected": report["files_rejected"],
        "report": str(report_path),
    }, indent=2))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--incoming", type=Path, default=DEFAULT_INCOMING)
    parser.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args()
    ingest(args.incoming, args.raw, args.report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
