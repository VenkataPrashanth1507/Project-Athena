"""Build an immutable daily Top-5 focus-list archive from Athena shadow rankings."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from daily_focus_list import build_focus_list  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=ROOT / "data" / "shadow" / "current.json")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data" / "focus")
    args = parser.parse_args()

    if not args.input.is_file():
        raise SystemExit(f"Shadow input not found: {args.input}")
    shadow = json.loads(args.input.read_text(encoding="utf-8"))
    result = build_focus_list(shadow, generated_at=datetime.now(timezone.utc).isoformat())
    if result["status"].startswith("blocked_"):
        raise SystemExit(result["message"])

    as_of = result["asOf"]
    archive_dir = args.output_dir / "daily"
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive = archive_dir / f"{as_of}.json"
    current = args.output_dir / "current.json"
    args.output_dir.mkdir(parents=True, exist_ok=True)

    if archive.exists():
        frozen = json.loads(archive.read_text(encoding="utf-8"))
        if frozen.get("asOf") != as_of:
            raise SystemExit("Existing focus-list archive has a mismatched session date.")
        payload = frozen
        archive_status = "preserved_existing_immutable_archive"
    else:
        payload = result
        archive_status = "created_new_immutable_archive"
        temporary = archive.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\\n",
            encoding="utf-8",
        )
        temporary.replace(archive)

    current_tmp = current.with_suffix(".json.tmp")
    current_tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\\n",
        encoding="utf-8",
    )
    current_tmp.replace(current)
    print(json.dumps({
        "status": payload["status"],
        "asOf": as_of,
        "candidateCount": len(payload["candidates"]),
        "archive": str(archive.relative_to(ROOT)),
        "current": str(current.relative_to(ROOT)),
        "archiveStatus": archive_status,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
