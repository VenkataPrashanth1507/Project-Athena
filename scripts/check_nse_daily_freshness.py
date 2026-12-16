#!/usr/bin/env python3
"""Fail-closed check that the NSE archive reaches the latest expected cash session.

This check does not fetch data. It prevents a scheduled research build from
publishing a stale snapshot when the verified archive has not been updated.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
IST = ZoneInfo("Asia/Kolkata")
DEFAULT_CALENDAR = ROOT / "data" / "calendar" / "nse_cash_equity_calendar.json"
DEFAULT_MANIFEST = ROOT / "data" / "manifest.json"
DEFAULT_OUTPUT = ROOT / "build" / "nse-freshness" / "freshness.json"


def _as_date(value: str, label: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be an ISO date; received {value!r}") from exc


def latest_expected_session(
    now: datetime,
    calendar: dict,
    publish_cutoff: time = time(17, 30),
) -> date:
    """Return the most recent expected cash session after the conservative archive-availability cutoff (IST)."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    local_now = now.astimezone(IST)
    start = _as_date(calendar.get("coverageStart"), "calendar.coverageStart")
    end = _as_date(calendar.get("coverageEnd"), "calendar.coverageEnd")
    if local_now.date() > end:
        raise ValueError(f"NSE trading calendar ends on {end}; update it before checking {local_now.date()}.")
    if local_now.date() < start:
        raise ValueError(f"NSE trading calendar starts on {start}; cannot check {local_now.date()}.")

    holiday_rows = [item for item in calendar.get("holidays", []) if isinstance(item, dict)]
    holidays = {_as_date(item["date"], "holiday.date") for item in holiday_rows if item.get("date")}
    special_closures = {
        _as_date(item["date"], "special closure.date")
        for item in holiday_rows if item.get("date") and item.get("specialClosure") is True
    }
    special_sessions = {
        _as_date(item["date"], "special session.date")
        for item in calendar.get("specialSessions", [])
        if isinstance(item, dict) and item.get("date")
    }
    special_sessions.update(
        _as_date(item["date"], "holiday special session.date")
        for item in holiday_rows if item.get("date") and item.get("specialSession") is True
    )

    anchor = local_now.date() if local_now.timetz().replace(tzinfo=None) >= publish_cutoff else local_now.date() - timedelta(days=1)
    cursor = min(anchor, end)
    while cursor >= start:
        # Explicit special sessions override weekend and normal-holiday rules.
        if cursor in special_sessions:
            return cursor
        if cursor.weekday() < 5 and cursor not in holidays and cursor not in special_closures:
            return cursor
        cursor -= timedelta(days=1)
    raise ValueError(f"No expected NSE cash session found between {start} and {anchor}.")


def build_freshness_report(
    manifest: dict,
    calendar: dict,
    now: datetime | None = None,
    publish_cutoff: time = time(17, 30),
) -> dict:
    now = now or datetime.now(IST)
    expected = latest_expected_session(now, calendar, publish_cutoff)
    sessions = manifest.get("sessions")
    if not isinstance(sessions, dict) or not sessions:
        latest = None
        status = "blocked_no_verified_sessions"
        reason = "The NSE manifest contains no verified sessions."
    else:
        latest = max(_as_date(value, "manifest session") for value in sessions)
        if latest == expected:
            status = "fresh"
            reason = "The verified archive reaches the latest expected NSE cash session."
        elif latest < expected:
            status = "stale"
            reason = f"Archive ends on {latest}; latest expected NSE cash session is {expected}. No fresh rankings may be published."
        else:
            status = "future_dated"
            reason = f"Archive ends on {latest}, after expected session {expected}. Refusing future-dated data."

    return {
        "schemaVersion": 1,
        "status": status,
        "checkedAt": now.astimezone(IST).isoformat(),
        "timezone": "Asia/Kolkata",
        "publishCutoffLocal": publish_cutoff.strftime("%H:%M"),
        "expectedLatestSession": expected.isoformat(),
        "latestVerifiedArchiveSession": latest.isoformat() if latest else None,
        "verifiedSessionCount": len(sessions) if isinstance(sessions, dict) else 0,
        "reason": reason,
        "dataFetchPerformed": False,
        "note": "Freshness gate only. It does not scrape NSE or fetch data. Stale archives stop dashboard/ranking publication.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calendar", type=Path, default=DEFAULT_CALENDAR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--now", help="Optional timezone-aware ISO timestamp for reproducible checks")
    parser.add_argument("--publish-cutoff", default="17:30", help="Asia/Kolkata archive cutoff after the NSE cash-market close (HH:MM)")
    args = parser.parse_args()

    try:
        cutoff = time.fromisoformat(args.publish_cutoff)
        now = datetime.fromisoformat(args.now) if args.now else datetime.now(IST)
        calendar = json.loads(args.calendar.read_text(encoding="utf-8"))
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        report = build_freshness_report(manifest, calendar, now=now, publish_cutoff=cutoff)
    except Exception as exc:
        report = {
            "schemaVersion": 1,
            "status": "error",
            "checkedAt": datetime.now(IST).isoformat(),
            "reason": f"{type(exc).__name__}: {str(exc)}",
            "dataFetchPerformed": False,
        }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("status") == "fresh" else 1


if __name__ == "__main__":
    raise SystemExit(main())
