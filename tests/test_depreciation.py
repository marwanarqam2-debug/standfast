from __future__ import annotations

from datetime import date

import pytest

from standfast.dates import add_month_starts, parse_period
from standfast.depreciation import schedule
from standfast.errors import ValidationError


def test_straight_line_final_month_absorbs_remainder() -> None:
    rows = schedule(
        acquired_on=date(2026, 1, 15),
        cost_cents=10_000,
        residual_cents=1_000,
        life_months=3,
        method="straight_line",
    )
    assert [row["period_month"] for row in rows] == ["2026-02", "2026-03", "2026-04"]
    assert [row["amount_cents"] for row in rows] == [3000, 3000, 3000]
    rows = schedule(
        acquired_on=date(2026, 1, 15),
        cost_cents=100,
        residual_cents=0,
        life_months=3,
        method="straight_line",
    )
    assert [row["amount_cents"] for row in rows] == [33, 33, 34]
    assert sum(int(row["amount_cents"]) for row in rows) == 100
    assert rows[-1]["book_value_cents"] == 0


def test_reducing_balance_never_below_residual() -> None:
    rows = schedule(
        acquired_on=date(2026, 1, 1),
        cost_cents=120_000,
        residual_cents=10_000,
        life_months=12,
        method="reducing_balance",
        reducing_balance_bp=2400,
    )
    # First month: 120000 * 2400 / 120000 = 2400.
    assert rows[0]["amount_cents"] == 2400
    assert rows[-1]["book_value_cents"] == 10_000
    assert sum(int(row["amount_cents"]) for row in rows) == 110_000
    assert all(int(row["book_value_cents"]) >= 10_000 for row in rows)


def test_schedule_validation_and_periods() -> None:
    with pytest.raises(ValidationError):
        schedule(
            acquired_on=date(2026, 1, 1),
            cost_cents=100,
            residual_cents=200,
            life_months=3,
            method="straight_line",
        )
    with pytest.raises(ValidationError):
        schedule(
            acquired_on=date(2026, 1, 1),
            cost_cents=100,
            residual_cents=0,
            life_months=3,
            method="reducing_balance",
        )
    assert parse_period("2026-02") == date(2026, 2, 1)
    with pytest.raises(ValidationError):
        parse_period("2026-13")
    with pytest.raises(ValidationError):
        parse_period("Feb 2026")
    assert add_month_starts(date(2026, 12, 15), 1) == date(2027, 1, 1)
    assert add_month_starts(date(2026, 1, 31), 13) == date(2027, 2, 1)
