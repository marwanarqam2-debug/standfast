"""Hire-purchase amortisation: exact cents, documented rounding.

The financed balance (cash price minus deposit) is repaid in equal
monthly instalments at a fixed annual rate in basis points. The
monthly rate is ``bp / 120000`` as an exact ``Fraction``; the level
payment is the annuity formula evaluated exactly and rounded
half-up to a cent. Each month's interest is the opening balance
times the monthly rate, rounded half-up; principal is the rest of
the payment. The final instalment absorbs every rounding remainder:
its principal is whatever balance remains, so principal sums to the
financed amount and the closing balance is exactly zero.

Early settlement: the customer pays arrears (instalments already
due and unpaid, interest included -- that interest is earned) plus
the principal of instalments not yet due. The rebate is the
interest of the not-yet-due instalments, which is unearned. No
partial-month interest accrues between due dates; that favours the
customer and keeps the figure explainable from the schedule.
"""

from __future__ import annotations

from datetime import date
from fractions import Fraction
from typing import Any

from standfast.dates import add_months
from standfast.errors import ValidationError
from standfast.money import round_half_up

MAX_TERM_MONTHS = 120
MAX_RATE_BP = 10_000


def monthly_rate(interest_rate_bp: int) -> Fraction:
    return Fraction(interest_rate_bp, 120_000)


def level_payment(financed_cents: int, term_months: int, interest_rate_bp: int) -> int:
    """The equal monthly payment, half-up to a cent (final may differ)."""
    if financed_cents == 0:
        return 0
    rate = monthly_rate(interest_rate_bp)
    if rate == 0:
        return round_half_up(Fraction(financed_cents, term_months))
    factor = (1 + rate) ** term_months
    exact = financed_cents * rate * factor / (factor - 1)
    return round_half_up(exact)


def amortisation_schedule(
    *,
    financed_cents: int,
    term_months: int,
    interest_rate_bp: int,
    start_on: date,
) -> list[dict[str, Any]]:
    """Instalment rows: due one month after ``start_on``, then monthly.

    Due dates clamp to month length (31 January start, February due
    28th, March back to 31st) because each is computed from the
    start date, not chained from the previous due date.
    """
    if term_months < 1 or term_months > MAX_TERM_MONTHS:
        raise ValidationError(
            f"term must be 1-{MAX_TERM_MONTHS} months: {term_months}", code="hp_term_invalid"
        )
    if interest_rate_bp < 0 or interest_rate_bp > MAX_RATE_BP:
        raise ValidationError(
            f"interest rate must be 0-{MAX_RATE_BP} basis points: {interest_rate_bp}",
            code="hp_rate_invalid",
        )
    if financed_cents < 0:
        raise ValidationError("financed amount must not be negative", code="hp_financed_invalid")
    payment = level_payment(financed_cents, term_months, interest_rate_bp)
    rate = monthly_rate(interest_rate_bp)
    first_interest = round_half_up(financed_cents * rate)
    if first_interest > 0 and payment <= first_interest:
        raise ValidationError(
            "instalment does not cover the first month's interest; "
            "shorten the term or lower the rate",
            code="hp_negative_amortisation",
        )
    rows: list[dict[str, Any]] = []
    balance = financed_cents
    for number in range(1, term_months + 1):
        interest = round_half_up(balance * rate)
        principal = balance if number == term_months else min(payment - interest, balance)
        amount = principal + interest
        balance -= principal
        rows.append(
            {
                "instalment_no": number,
                "due_on": add_months(start_on, number).isoformat(),
                "amount_cents": amount,
                "principal_cents": principal,
                "interest_cents": interest,
                "balance_after_cents": balance,
            }
        )
    return rows


def settlement_figure(schedule: list[dict[str, Any]], *, as_of: date) -> dict[str, int]:
    """Arrears, outstanding principal, rebate and settlement total.

    ``schedule`` rows carry ``due_on``, ``amount_cents``,
    ``principal_cents``, ``interest_cents`` and ``paid_cents``.
    Payments allocate oldest-first, so a due row's unpaid part is
    arrears and a future row is normally untouched; a customer who
    paid ahead has already covered future principal, which the
    arithmetic respects by netting paid amounts row by row.
    """
    arrears = 0
    future_principal = 0
    rebate = 0
    remaining = 0
    for row in schedule:
        unpaid = int(row["amount_cents"]) - int(row["paid_cents"])
        remaining += unpaid
        if date.fromisoformat(str(row["due_on"])) <= as_of:
            arrears += unpaid
        else:
            # Paid-ahead amounts cover interest first within the row,
            # mirroring allocation order, so unearned interest is
            # what remains of the row's interest after its payments.
            paid = int(row["paid_cents"])
            interest_unpaid = max(int(row["interest_cents"]) - paid, 0)
            rebate += interest_unpaid
            future_principal += unpaid - interest_unpaid
    return {
        "arrears_cents": arrears,
        "outstanding_principal_cents": future_principal,
        "rebate_cents": rebate,
        "remaining_schedule_cents": remaining,
        "settlement_cents": arrears + future_principal,
    }
