"""Resolve dates that cinema sites print without a year."""
from __future__ import annotations

import datetime as dt
from typing import Optional


def nearest_date(month: int, day: int, today: dt.date) -> Optional[dt.date]:
    """Return the month/day occurrence closest to today, or None if invalid.

    Schedules only cover the weeks around today, so the closest year is right on
    both sides of New Year (January seen in December, December seen in January).
    """
    candidates = []
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            candidates.append(dt.date(year, month, day))
        except ValueError:
            continue
    return min(candidates, key=lambda d: abs((d - today).days), default=None)
