#!/usr/bin/env python3
"""Reconcile NSE cash-equity archive coverage against official holidays and special sessions."""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
CALENDAR_PATH = ROOT / "data" / "calendar" / "nse_cash_equity_calendar.json"
MANIFEST_PATH = ROOT / "data" / "manifest.json"
IST = ZoneInfo("Asia/Kolkata")


def _date_range(start: date, end: date):
    cursor = start
    while cursor <= end:
        yield cursor
        cursor += timedelta(days=1)


def reconcile(root: Path = ROOT, now: datetime | None = None) -> dict:
    root = Path(root).resolve()
    calendar = json.loads((root / "data/calendar/nse_cash_equity_calendar.json").read_text(encoding="utf-8"))
    manifest_path = root / "data/manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sessions = manifest.get("sessions", {})
    actual = set(sessions)
    if not actual:
        raise ValueError("NSE manifest contains no verified sessions")

    holidays = {item["date"]: item for item in calendar.get("holidays", [])}
    special = {item["date"]: item for item in calendar.get("specialSessions", [])}
    first_session, latest_session = min(actual), max(actual)
    coverage_end = calendar.get("coverageEnd", "")
    if latest_session > coverage_end:
        raise ValueError(
            f"Official NSE holiday calendar ends at {coverage_end}; update calendar before validating {latest_session}"
        )

    expected = set()
    start, end = date.fromisoformat(first_session), date.fromisoformat(latest_session)
    for current in _date_range(start, end):
        iso = current.isoformat()
        if iso in special:
            expected.add(iso)
        elif current.weekday() < 5 and iso not in holidays:
            expected.add(iso)

    missing = sorted(expected - actual)
    unexpected = sorted(actual - expected)

    now = now or datetime.now(IST)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    local_date = now.astimezone(IST).date()
    before_archive_cutoff = now.astimezone(IST).time() < time(20, 30)

    holiday_dates = manifest.setdefault("holiday_dates", {})
    not_yet_published = manifest.setdefault("not_yet_published_dates", {})
    unresolved = []
    classified_holidays = []

    for key in ("failed_dates", "unavailable_dates"):
        records = manifest.setdefault(key, {})
        for date_key, record in list(records.items()):
            if date_key in holidays and date_key not in special:
                holiday_dates[date_key] = {
                    "classification": "official_nse_non_trading_day",
                    "name": holidays[date_key].get("name"),
                    "original_record_type": key,
                    "original_record": record,
                    "calendar_source_urls": [
                        source["url"] for source in calendar.get("sources", [])
                        if int(source["year"]) == int(date_key[:4])
                    ],
                }
                del records[date_key]
                classified_holidays.append(date_key)
            elif date_key > local_date.isoformat() or (
                date_key == local_date.isoformat() and before_archive_cutoff
            ):
                not_yet_published[date_key] = {
                    "classification": "not_yet_published_or_not_yet_completed",
                    "original_record_type": key,
                    "original_record": record,
                    "checked_at_ist": now.astimezone(IST).isoformat(),
                }
                del records[date_key]
            else:
                unresolved.append({"date": date_key, "record_type": key, "record": record})

    manifest["calendarAudit"] = {
        "status": "complete" if not missing and not unexpected and not unresolved else "incomplete",
        "calendarVersion": calendar.get("schemaVersion"),
        "segment": calendar.get("segment"),
        "checkedAtIST": now.astimezone(IST).isoformat(),
        "coverageStart": first_session,
        "coverageEnd": latest_session,
        "expectedSessions": len(expected),
        "actualSessions": len(actual),
        "missingSessions": missing,
        "unexpectedSessions": unexpected,
        "specialSessionsExpected": sorted(d for d in special if first_session <= d <= latest_session),
        "specialSessionsPresent": sorted(d for d in special if d in actual),
        "officialHolidayDatesClassified": sorted(set(classified_holidays)),
        "notYetPublishedDates": sorted(not_yet_published),
        "unresolvedFetchDates": unresolved,
        "calendarSources": [source["url"] for source in calendar.get("sources", [])],
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    result = manifest["calendarAudit"]
    print(json.dumps(result, indent=2))
    if missing or unexpected or unresolved:
        raise SystemExit(2)
    return result


if __name__ == "__main__":
    reconcile()
