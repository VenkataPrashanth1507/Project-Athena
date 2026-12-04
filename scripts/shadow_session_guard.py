"""Freshness guard for shadow rankings built from verified exchange sessions."""
from __future__ import annotations

from datetime import date


def is_recent_verified_session(
    today: date,
    session_date: date,
    *,
    maximum_age_days: int = 7,
) -> bool:
    """Accept the latest completed exchange session on weekdays or weekends.

    The upstream research pipeline establishes whether a session is verified.
    This helper only checks that the supplied session is not future-dated and
    is within the permitted calendar-age window.
    """
    if maximum_age_days < 0:
        raise ValueError("maximum_age_days must be non-negative")
    age_days = (today - session_date).days
    return 0 <= age_days <= maximum_age_days
