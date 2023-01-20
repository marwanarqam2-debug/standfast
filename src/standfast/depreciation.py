"""Depreciation schedules with exact cent allocation.

Depreciation starts the month after acquisition and runs for
``life_months`` months. Straight line spreads the depreciable amount
(cost - residual) evenly, rounded half-up per month, with the final
month absorbing the remainder so the schedule sums to the cent.
Reducing balance charges ``reducing_balance_bp`` per year (monthly
charge = book value x bp / 120000, half-up), never below residual,
and the final month charges whatever remains down to residual.
"""

from __future__ import annotations

from datetime import date

from standfast.errors import ValidationError


def month_label(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def add_months(day: date, months: int) -> date:
    """First of the month ``months`` after ``day``'s month."""
    total = day.year * 12 + (day.month - 1) + months
    return date(total // 12, total % 12 + 1, 1)


def parse_period(text: str) -> date:
    """Parse a ``YYYY-MM`` period into its first day, refusing junk."""
    parts = text.strip().split("-")
    if len(parts) != 2 or len(parts[0]) != 4 or len(parts[1]) != 2:
        raise ValidationError(f"period must be YYYY-MM: {text!r}", code="period_invalid")
    try:
        return date(int(parts[0]), int(parts[1]), 1)
    except ValueError:
        raise ValidationError(f"period must be YYYY-MM: {text!r}", code="period_invalid") from None


def _half_up(numerator: int, denominator: int) -> int:
    return (2 * numerator + denominator) // (2 * denominator)


def schedule(
    *,
    acquired_on: date,
    cost_cents: int,
    residual_cents: int,
    life_months: int,
    method: str,
    reducing_balance_bp: int | None = None,
) -> list[dict[str, int | str]]:
    """The full schedule: period, charge and book value after it."""
    if life_months <= 0:
        raise ValidationError("life months must be positive", code="asset_life_invalid")
    if residual_cents > cost_cents:
        raise ValidationError("residual cannot exceed cost", code="asset_residual_invalid")
    depreciable = cost_cents - residual_cents
    rows: list[dict[str, int | str]] = []
    book = cost_cents
    for index in range(1, life_months + 1):
        period = add_months(acquired_on, index)
        if index == life_months:
            amount = book - residual_cents
        elif method == "straight_line":
            amount = _half_up(depreciable, life_months)
            amount = min(amount, book - residual_cents)
        elif method == "reducing_balance":
            if reducing_balance_bp is None:
                raise ValidationError("reducing balance needs a rate", code="asset_rate_required")
            amount = _half_up(book * reducing_balance_bp, 120_000)
            amount = min(amount, book - residual_cents)
        else:
            raise ValidationError(f"unknown depreciation method: {method!r}", code="asset_method")
        book -= amount
        rows.append(
            {"period_month": month_label(period), "amount_cents": amount, "book_value_cents": book}
        )
    return rows
