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
from fractions import Fraction

from standfast.dates import add_month_starts, month_label
from standfast.errors import ValidationError
from standfast.money import round_half_up
from standfast.store import Row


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
        period = add_month_starts(acquired_on, index)
        if index == life_months:
            amount = book - residual_cents
        elif method == "straight_line":
            amount = round_half_up(Fraction(depreciable, life_months))
            amount = min(amount, book - residual_cents)
        elif method == "reducing_balance":
            if reducing_balance_bp is None:
                raise ValidationError("reducing balance needs a rate", code="asset_rate_required")
            amount = round_half_up(Fraction(book * reducing_balance_bp, 120_000))
            amount = min(amount, book - residual_cents)
        else:
            raise ValidationError(f"unknown depreciation method: {method!r}", code="asset_method")
        book -= amount
        rows.append(
            {"period_month": month_label(period), "amount_cents": amount, "book_value_cents": book}
        )
    return rows


def schedule_for_asset(asset: Row) -> list[dict[str, int | str]]:
    """Schedule for a stored asset row.

    The depreciation run and the forecast report both unpacked the
    same asset columns into :func:`schedule`; the unpacking (exact
    types, nullable reducing-balance rate) lives here once.
    """
    return schedule(
        acquired_on=date.fromisoformat(str(asset["acquired_on"])),
        cost_cents=int(asset["cost_cents"]),
        residual_cents=int(asset["residual_cents"]),
        life_months=int(asset["life_months"]),
        method=str(asset["method"]),
        reducing_balance_bp=(
            int(asset["reducing_balance_bp"]) if asset["reducing_balance_bp"] is not None else None
        ),
    )
