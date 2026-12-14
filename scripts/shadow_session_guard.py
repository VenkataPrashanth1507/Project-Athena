"""Freshness guard for shadow rankings built from verified exchange sessions."""
from __future__ import annotations

from datetime import date


def is_recent_verified_session(
    today: date,
    session_date: date,
    *,
    maximum_age_days: int = 4,
) -> bool:
    """Accept recent verified sessions and fail closed on prolonged data gaps.

    Four calendar days cover a normal Friday-to-Monday gap and a one-day
    exchange holiday. Longer gaps require an explicitly larger window rather
    than silently reusing an old ranking snapshot.
    """
    if maximum_age_days < 0:
        raise ValueError("maximum_age_days must be non-negative")
    age_days = (today - session_date).days
    return 0 <= age_days <= maximum_age_days
