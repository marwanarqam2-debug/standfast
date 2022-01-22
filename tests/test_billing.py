from __future__ import annotations

from datetime import date

import pytest

from standfast.billing import (
    chargeable_weeks,
    damage_charge,
    deposit_balance,
    loss_charge,
    quote_hire,
)
from standfast.errors import ValidationError


@pytest.mark.parametrize(
    ("start", "end", "weeks"),
    [
        (date(2026, 1, 5), date(2026, 1, 5), 1),  # same day: one-week minimum
        (date(2026, 1, 5), date(2026, 1, 7), 1),
        (date(2026, 1, 5), date(2026, 1, 12), 1),  # Monday to Monday
        (date(2026, 1, 5), date(2026, 1, 13), 2),  # eight days
        (date(2026, 1, 5), date(2026, 2, 2), 4),
    ],
)
def test_chargeable_weeks(start: date, end: date, weeks: int) -> None:
    assert chargeable_weeks(start, end) == weeks


def test_chargeable_weeks_refuses_reversed_range() -> None:
    with pytest.raises(ValidationError):
        chargeable_weeks(date(2026, 1, 12), date(2026, 1, 5))


def test_quote_hire_totals() -> None:
    quote = quote_hire(
        [("TUBE-48-3M", 100, 85), ("BD-13", 40, 120)],
        start=date(2026, 1, 5),
        end=date(2026, 1, 19),
        deposit_cents=50000,
    )
    assert quote.weeks == 2
    assert quote.lines[0].amount_cents == 100 * 85 * 2
    assert quote.lines[1].amount_cents == 40 * 120 * 2
    assert quote.hire_total_cents == 17000 + 9600
    assert quote.total_due_cents == 26600 + 50000


def test_quote_hire_refuses_empty_and_bad_lines() -> None:
    with pytest.raises(ValidationError):
        quote_hire([], start=date(2026, 1, 5), end=date(2026, 1, 12))
    with pytest.raises(ValidationError):
        quote_hire([("X", 0, 100)], start=date(2026, 1, 5), end=date(2026, 1, 12))


def test_damage_loss_and_deposit() -> None:
    assert damage_charge(damaged_quantity=3, replacement_cost_cents=1800) == 5400
    assert loss_charge(lost_quantity=2, replacement_cost_cents=1800) == 3600
    assert deposit_balance(deposit_cents=10000, charges_cents=5400) == 4600
    assert deposit_balance(deposit_cents=10000, charges_cents=12000) == -2000
