"""Shared analytics helpers: date ranges, months, exact ratios.

Every analytics report takes an explicit date range and states its
denominators. Ratios are integer basis points (10000 = 100%) computed
half-up from integer counts, so a percentage in a report reconciles
exactly with the counts beside it -- no float drift.
"""

from __future__ import annotations

from datetime import date

from standfast.errors import ValidationError

MAX_RANGE_DAYS = 366 * 5


def require_range(
    date_from: date, date_to: date, *, max_days: int = MAX_RANGE_DAYS
) -> tuple[date, date]:
    """Validate an inclusive analytics date range."""
    if date_to < date_from:
        raise ValidationError(
            f"date-to ({date_to.isoformat()}) is before date-from ({date_from.isoformat()})",
            code="date_range_invalid",
        )
    if (date_to - date_from).days + 1 > max_days:
        raise ValidationError(
            f"date range is {(date_to - date_from).days + 1} days; at most {max_days} allowed",
            code="date_range_too_wide",
        )
    return date_from, date_to


def basis_points(numerator: int, denominator: int) -> int | None:
    """``numerator / denominator`` in basis points, half-up; None if no base."""
    if denominator <= 0:
        return None
    return (2 * numerator * 10_000 + denominator) // (2 * denominator)


def median(values: list[int]) -> float | None:
    """Median of a list of day counts; ``None`` when empty."""
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[middle])
    return (ordered[middle - 1] + ordered[middle]) / 2


def month_starts(date_from: date, date_to: date) -> list[date]:
    """First day of each month overlapping the inclusive range."""
    months = []
    year, month = date_from.year, date_from.month
    while (year, month) <= (date_to.year, date_to.month):
        months.append(date(year, month, 1))
        month += 1
        if month > 12:
            year, month = year + 1, 1
    return months


def month_label(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"
