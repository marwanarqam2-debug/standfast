"""Hire billing arithmetic, in integer cents.

Scaffolding is hired by the week with a one-week minimum: a hire that
starts Monday and comes back Wednesday still bills one week, and a hire
kept eight days bills two. Chargeable days are counted from the start date
up to but not including the end date, so a Monday-to-Monday hire is
exactly one week. Damage is charged at replacement cost and loss at
replacement cost; the deposit is held against both.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from standfast.errors import ValidationError
from standfast.validate import require_date_range, require_non_negative_int

DAYS_PER_WEEK = 7


def chargeable_weeks(start: date, end: date) -> int:
    """Whole hire weeks between ``start`` and ``end``, minimum one."""
    require_date_range(start, end, start_field="start date", end_field="end date")
    days = (end - start).days
    return max(1, math.ceil(days / DAYS_PER_WEEK))


@dataclass(frozen=True)
class LineCharge:
    sku: str
    quantity: int
    weekly_rate_cents: int
    weeks: int
    amount_cents: int


@dataclass(frozen=True)
class HireQuote:
    weeks: int
    lines: tuple[LineCharge, ...]
    hire_total_cents: int
    deposit_cents: int

    @property
    def total_due_cents(self) -> int:
        return self.hire_total_cents + self.deposit_cents


def quote_hire(
    lines: list[tuple[str, int, int]],
    *,
    start: date,
    end: date,
    deposit_cents: int = 0,
) -> HireQuote:
    """Quote ``(sku, quantity, weekly_rate_cents)`` lines for a period."""
    if not lines:
        raise ValidationError("a hire quote needs at least one line", code="quote_no_lines")
    require_non_negative_int(deposit_cents, field="deposit")
    weeks = chargeable_weeks(start, end)
    charges: list[LineCharge] = []
    for sku, quantity, weekly_rate_cents in lines:
        if quantity <= 0:
            raise ValidationError(f"quantity for {sku} must be positive", code="int_not_positive")
        require_non_negative_int(weekly_rate_cents, field=f"weekly rate for {sku}")
        charges.append(
            LineCharge(
                sku=sku,
                quantity=quantity,
                weekly_rate_cents=weekly_rate_cents,
                weeks=weeks,
                amount_cents=quantity * weekly_rate_cents * weeks,
            )
        )
    return HireQuote(
        weeks=weeks,
        lines=tuple(charges),
        hire_total_cents=sum(charge.amount_cents for charge in charges),
        deposit_cents=deposit_cents,
    )


def damage_charge(*, damaged_quantity: int, replacement_cost_cents: int) -> int:
    require_non_negative_int(damaged_quantity, field="damaged quantity")
    require_non_negative_int(replacement_cost_cents, field="replacement cost")
    return damaged_quantity * replacement_cost_cents


def loss_charge(*, lost_quantity: int, replacement_cost_cents: int) -> int:
    require_non_negative_int(lost_quantity, field="lost quantity")
    require_non_negative_int(replacement_cost_cents, field="replacement cost")
    return lost_quantity * replacement_cost_cents


def deposit_balance(*, deposit_cents: int, charges_cents: int) -> int:
    """Deposit remaining after charges; negative means the customer owes."""
    require_non_negative_int(deposit_cents, field="deposit")
    require_non_negative_int(charges_cents, field="charges")
    return deposit_cents - charges_cents


def tax_cents(subtotal_cents: int, tax_rate_basis_points: int) -> int:
    """Tax on ``subtotal_cents``, rounded half up to the nearest cent.

    The rate is in basis points (2000 = 20%). Tax is charged once on
    the invoice subtotal, never per line: per-line rounding would make
    the tax depend on how the same charges happen to be split across
    lines, while subtotal rounding makes splitting a line tax-neutral.
    ``(subtotal * rate + 5000) // 10000`` is exact round-half-up for
    the non-negative amounts an invoice can carry, so a half cent
    always rounds the same way and never depends on binary floating
    point.
    """
    require_non_negative_int(subtotal_cents, field="subtotal")
    if tax_rate_basis_points < 0 or tax_rate_basis_points > 10_000:
        raise ValidationError(
            f"tax rate must be 0-10000 basis points (2000 = 20%): {tax_rate_basis_points}",
            code="tax_rate_invalid",
        )
    return (subtotal_cents * tax_rate_basis_points + 5_000) // 10_000
