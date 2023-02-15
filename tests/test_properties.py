"""Seeded property tests: invariants over generated inputs.

No hypothesis dependency: a fixed-seed ``random.Random`` generates
the cases, so failures reproduce exactly and CI needs no new
packages. Each test states an invariant that must hold for *every*
input in the generated space, not a handful of examples.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import Decimal

from standfast.billing import chargeable_weeks, quote_hire, tax_cents
from standfast.design_kinds import compute_design
from standfast.money import format_money, parse_money

SEED = 20261224
CASES = 400


def _rng(offset: int) -> random.Random:
    # Seeded test-case generation, not cryptography.
    return random.Random(SEED + offset)  # noqa: S311


def test_money_round_trip_is_exact() -> None:
    rng = _rng(0)
    for _ in range(CASES):
        cents = rng.randrange(0, 10_000_000)
        assert parse_money(format_money(cents)) == cents


def test_chargeable_weeks_monotonic_and_bounded() -> None:
    rng = _rng(1)
    start = date(2026, 1, 5)
    previous = 0
    for days in sorted(rng.randrange(0, 400) for _ in range(CASES)):
        weeks = chargeable_weeks(start, start + timedelta(days=days))
        assert weeks >= previous  # longer hire never bills fewer weeks
        assert weeks >= 1  # one-week minimum
        # Weeks cover the days, and one week less would not (past min).
        assert weeks * 7 >= days
        if days > 7:
            assert (weeks - 1) * 7 < days
        previous = weeks


def test_tax_is_split_line_invariant() -> None:
    rng = _rng(2)
    for _ in range(CASES):
        subtotal = rng.randrange(0, 1_000_000)
        rate = rng.randrange(0, 10_001)
        whole = tax_cents(subtotal, rate)
        # Splitting the subtotal changes tax by at most the rounding
        # of the parts; charging on the whole is the defined rule.
        split = rng.randrange(0, subtotal + 1) if subtotal else 0
        parts = tax_cents(split, rate) + tax_cents(subtotal - split, rate)
        assert abs(whole - parts) <= 1
        assert whole >= 0


def test_quote_hire_total_is_sum_of_lines() -> None:
    rng = _rng(3)
    for _ in range(100):
        lines = [
            (f"SKU-{i}", rng.randrange(1, 50), rng.randrange(0, 10_000))
            for i in range(rng.randrange(1, 6))
        ]
        start = date(2026, 3, 2)
        end = start + timedelta(days=rng.randrange(0, 90))
        quote = quote_hire(lines, start=start, end=end, deposit_cents=rng.randrange(0, 5000))
        assert quote.hire_total_cents == sum(qty * rate * quote.weeks for _, qty, rate in lines)
        assert quote.total_due_cents == quote.hire_total_cents + quote.deposit_cents


def test_design_quantities_grow_with_size() -> None:
    rng = _rng(4)
    for _ in range(60):
        length = Decimal(rng.randrange(2, 30))
        small = compute_design(
            "birdcage", {"length_m": str(length), "width_m": "4", "height_m": "6"}
        )
        big = compute_design(
            "birdcage", {"length_m": str(length + 4), "width_m": "4", "height_m": "6"}
        )
        assert big.total_components > small.total_components
        assert big.total_weight_kg > small.total_weight_kg
        assert big.quantity("standards") >= small.quantity("standards")


def test_cantilever_ballast_covers_moment() -> None:
    rng = _rng(5)
    for _ in range(100):
        projection = Decimal(rng.randrange(5, 31)) / 10
        width = Decimal(rng.randrange(6, 60)) / 10
        back_span = Decimal(rng.randrange(10, 60)) / 10
        result = compute_design(
            "cantilever",
            {
                "projection_m": str(projection),
                "width_m": str(width),
                "back_span_m": str(back_span),
            },
        )
        provided = result.extras["ballast_provided_kg"]
        required = result.extras["required_ballast_kg"]
        assert isinstance(provided, int) and isinstance(required, float)
        assert provided >= required
        assert provided - required < 25  # less than one block of slack
