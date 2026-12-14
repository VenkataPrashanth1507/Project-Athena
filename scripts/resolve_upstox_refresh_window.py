#!/usr/bin/env python3
"""Resolve an Upstox-only incremental refresh window in India local time.

This deliberately does not depend on the NSE archive manifest. The Upstox
collector requests a calendar-date range and accepts only candles returned by
the provider. A no-candle result is handled as a no-op by the workflow, so the
corpus watermark is not advanced over an unverified session.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
DEFAULT_MANIFEST = Path(__file__).resolve().parents[1] / "data" / "upstox" / "manifest.json"
REFRESH_CUTOFF = time(18, 0)
ALLOWED_STATUSES = {"complete", "complete_with_exclusions"}


def completed_through_date(now: datetime) -> date:
    """Use today after the post-close publication buffer, otherwise yesterday."""
    local = now.replace(tzinfo=IST) if now.tzinfo is None else now.astimezone(IST)
    return local.date() if local.timetz().replace(tzinfo=None) >= REFRESH_CUTOFF else local.date() - timedelta(days=1)


def resolve_refresh_window(manifest: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Return an Upstox-only append range or a safe no-op decision."""
    if manifest.get("provider") != "Upstox":
        raise ValueError("Existing corpus provider is not Upstox")
    if manifest.get("rights_mode") != "private_personal_use_only":
        raise ValueError("Existing Upstox private-use rights provenance is invalid")
    if manifest.get("status") not in ALLOWED_STATUSES:
        raise ValueError("Existing Upstox corpus is not in a complete collection state")
    previous = date.fromisoformat(str(manifest["to_date"]))
    target = completed_through_date(now)
    if target <= previous:
        return {
            "skip": True,
            "reason": f"Upstox corpus already covers the latest eligible date (corpus_through={previous}, target={target})",
            "previous_to_date": previous.isoformat(),
            "target_date": target.isoformat(),
        }
    return {
        "skip": False,
        "from_date": (previous + timedelta(days=1)).isoformat(),
        "to_date": target.isoformat(),
        "previous_to_date": previous.isoformat(),
        "target_date": target.isoformat(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args()
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        result = resolve_refresh_window(manifest, datetime.now(IST))
    except Exception as exc:
        print(f"Could not resolve Upstox refresh range: {type(exc).__name__}: {str(exc)}", file=__import__("sys").stderr)
        return 2

    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as output:
            output.write(f"skip={'true' if result['skip'] else 'false'}\n")
            for key in ("from_date", "to_date", "previous_to_date", "target_date", "reason"):
                if key in result:
                    output.write(f"{key}={result[key]}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
