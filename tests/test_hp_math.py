"""Amortisation exactness: sums, final remainder, settlement rebate."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import ValidationError
from standfast.hire_purchase_math import (
    amortisation_schedule,
    level_payment,
    settlement_figure,
)


def test_zero_interest_final_absorbs_remainder() -> None:
    rows = amortisation_schedule(
        financed_cents=10_001, term_months=3, interest_rate_bp=0, start_on=date(2026, 1, 15)
    )
    assert [row["amount_cents"] for row in rows] == [3334, 3334, 3333]
    assert sum(row["principal_cents"] for row in rows) == 10_001
    assert rows[-1]["balance_after_cents"] == 0
    assert all(row["interest_cents"] == 0 for row in rows)


def test_interest_schedule_sums_exactly() -> None:
    rows = amortisation_schedule(
        financed_cents=120_000, term_months=12, interest_rate_bp=1200, start_on=date(2026, 1, 31)
    )
    assert sum(row["principal_cents"] for row in rows) == 120_000
    assert rows[-1]["balance_after_cents"] == 0
    assert rows[0]["interest_cents"] == 1200  # 1% of 120000
    # Due dates clamp from the start date, not chained.
    assert rows[0]["due_on"] == "2026-02-28"
    assert rows[1]["due_on"] == "2026-03-31"
    payment = level_payment(120_000, 12, 1200)
    assert all(row["amount_cents"] == payment for row in rows[:-1])


def test_single_month_term() -> None:
    rows = amortisation_schedule(
        financed_cents=50_000, term_months=1, interest_rate_bp=600, start_on=date(2026, 5, 1)
    )
    assert rows == [
        {
            "instalment_no": 1,
            "due_on": "2026-06-01",
            "amount_cents": 50_250,
            "principal_cents": 50_000,
            "interest_cents": 250,
            "balance_after_cents": 0,
        }
    ]


def test_zero_financed_schedule_is_zeroes() -> None:
    rows = amortisation_schedule(
        financed_cents=0, term_months=6, interest_rate_bp=900, start_on=date(2026, 1, 1)
    )
    assert all(row["amount_cents"] == 0 for row in rows)
    assert level_payment(0, 6, 900) == 0


@pytest.mark.parametrize(
    ("financed", "term", "bp"),
    [(1000, 0, 0), (1000, 121, 0), (1000, 12, -1), (1000, 12, 10_001), (-5, 12, 0)],
)
def test_invalid_terms_refused(financed: int, term: int, bp: int) -> None:
    with pytest.raises(ValidationError):
        amortisation_schedule(
            financed_cents=financed,
            term_months=term,
            interest_rate_bp=bp,
            start_on=date(2026, 1, 1),
        )


def test_negative_amortisation_refused() -> None:
    # 100% annual over 120 months: payment rounds to the interest.
    with pytest.raises(ValidationError) as caught:
        amortisation_schedule(
            financed_cents=100, term_months=120, interest_rate_bp=10_000, start_on=date(2026, 1, 1)
        )
    assert caught.value.code == "hp_negative_amortisation"


def _schedule_with_paid(paid: list[int]) -> list[dict[str, object]]:
    rows = amortisation_schedule(
        financed_cents=120_000, term_months=12, interest_rate_bp=1200, start_on=date(2026, 1, 15)
    )
    for row, amount in zip(rows, paid, strict=False):
        row["paid_cents"] = amount
    for row in rows[len(paid) :]:
        row["paid_cents"] = 0
    return rows


def test_settlement_rebates_unearned_interest() -> None:
    rows = _schedule_with_paid([])
    figure = settlement_figure(rows, as_of=date(2026, 1, 15))
    assert figure["arrears_cents"] == 0
    assert figure["outstanding_principal_cents"] == 120_000
    assert figure["settlement_cents"] == 120_000
    assert figure["rebate_cents"] == figure["remaining_schedule_cents"] - 120_000


def test_settlement_with_arrears_includes_due_interest() -> None:
    rows = _schedule_with_paid([])
    figure = settlement_figure(rows, as_of=date(2026, 3, 20))  # two instalments due
    assert figure["arrears_cents"] == rows[0]["amount_cents"] + rows[1]["amount_cents"]
    assert figure["settlement_cents"] == figure["remaining_schedule_cents"] - figure["rebate_cents"]


def test_settlement_after_all_due_has_no_rebate() -> None:
    rows = _schedule_with_paid([])
    figure = settlement_figure(rows, as_of=date(2027, 6, 1))
    assert figure["rebate_cents"] == 0
    assert figure["settlement_cents"] == figure["remaining_schedule_cents"]
