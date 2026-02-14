"""Calendar arithmetic with one home.

Two different "add months" rules were growing in separate modules --
certifications clamp the day to the target month's length, depreciation
works in whole calendar months -- and hire-purchase due dates need the
clamping rule again. The rules live here, named for what they do, so
nobody has to guess which ``add_months`` they imported.
"""

from __future__ import annotations

import calendar
from datetime import date, datetime

from standfast.errors import ValidationError


def add_months(day: date, months: int) -> date:
    """``day`` plus calendar months, clamping to the month's length.

    31 January plus one month is 28/29 February, not 3 March: due
    dates and card expiries stay in the month they belong to.
    """
    index = (day.year * 12 + (day.month - 1)) + months
    year, month = divmod(index, 12)
    month += 1
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last))


def add_month_starts(day: date, months: int) -> date:
    """First of the month ``months`` after ``day``'s month."""
    total = day.year * 12 + (day.month - 1) + months
    return date(total // 12, total % 12 + 1, 1)


def month_label(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def parse_period(text: str) -> date:
    """Parse a ``YYYY-MM`` period into its first day, refusing junk."""
    parts = text.strip().split("-")
    if len(parts) != 2 or len(parts[0]) != 4 or len(parts[1]) != 2:
        raise ValidationError(f"period must be YYYY-MM: {text!r}", code="period_invalid")
    try:
        return date(int(parts[0]), int(parts[1]), 1)
    except ValueError:
        raise ValidationError(f"period must be YYYY-MM: {text!r}", code="period_invalid") from None


def parse_datetime(text: str, *, field: str = "datetime") -> datetime:
    """Parse an ISO ``YYYY-MM-DDTHH:MM`` datetime, refusing the rest.

    Seconds and offsets are refused rather than truncated: gate-log
    times are wall-clock yard times, stored and compared as naive
    local datetimes, and silently dropping an offset would move a
    movement by hours.
    """
    cleaned = text.strip()
    if len(cleaned) != 16 or cleaned[10] != "T":
        raise ValidationError(
            f"{field} must be an ISO datetime (YYYY-MM-DDTHH:MM): {text!r}",
            code="datetime_invalid",
        )
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        raise ValidationError(
            f"{field} must be an ISO datetime (YYYY-MM-DDTHH:MM): {text!r}",
            code="datetime_invalid",
        ) from None
    if parsed.tzinfo is not None or parsed.second or parsed.microsecond:
        raise ValidationError(
            f"{field} must be a plain local datetime to the minute: {text!r}",
            code="datetime_invalid",
        )
    return parsed


def format_datetime(value: datetime) -> str:
    """Canonical stored form: ``YYYY-MM-DDTHH:MM``, sorts chronologically."""
    return value.strftime("%Y-%m-%dT%H:%M")


def age_bucket(days: int, edges: tuple[tuple[str, int | None], ...]) -> str:
    """The ageing bucket ``days`` falls in, from ordered edges.

    Each edge is ``(label, max_days)``; the first edge whose
    ``max_days`` is ``None`` or at least ``days`` wins. Every
    ageing report used to spell its own if/elif ladder with its
    own boundary convention; the boundaries stay with the caller
    as data, the ladder lives here. Edges must end with a
    ``None`` catch-all so no age falls through unnamed.
    """
    for label, max_days in edges:
        if max_days is None or days <= max_days:
            return label
    raise AssertionError(f"age_bucket edges lack a catch-all: {edges!r}")


def window_state(
    as_of: date,
    valid_from: date | None,
    valid_to: date | None,
    *,
    before: str = "pending",
    inside: str = "active",
    after: str = "expired",
) -> str:
    """Where ``as_of`` sits in an inclusive validity window.

    Both ends are inclusive -- cover valid to 31 December covers
    that day -- and either end may be open (``None``). Every
    derived expiry state used to spell this comparison its own
    way; the labels stay with the caller, the boundary rule here.
    """
    if valid_from is not None and as_of < valid_from:
        return before
    if valid_to is not None and as_of > valid_to:
        return after
    return inside
