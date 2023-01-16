"""Seeded invariant sweeps: schedules and forecasts always reconcile."""

from __future__ import annotations

import itertools
import random
from datetime import date, timedelta

from standfast.depreciation import schedule
from standfast.forecast_math import forecast_series


def test_depreciation_schedules_always_sum_to_depreciable() -> None:
    rng = random.Random(20261224)  # noqa: S311 - seeded test data
    for _ in range(200):
        cost = rng.randrange(0, 1_000_000)
        residual = rng.randrange(0, cost + 1) if cost else 0
        life = rng.randrange(1, 240)
        method = rng.choice(["straight_line", "reducing_balance"])
        rows = schedule(
            acquired_on=date(2026, 1, 15),
            cost_cents=cost,
            residual_cents=residual,
            life_months=life,
            method=method,
            reducing_balance_bp=rng.randrange(1, 10_001) if method == "reducing_balance" else None,
        )
        assert len(rows) == life
        assert sum(int(row["amount_cents"]) for row in rows) == cost - residual
        assert rows[-1]["book_value_cents"] == residual
        books = [int(row["book_value_cents"]) for row in rows]
        assert all(later <= earlier for earlier, later in itertools.pairwise(books))
        assert all(book >= residual for book in books)
        assert all(int(row["amount_cents"]) >= 0 for row in rows)


def test_forecasts_never_negative_and_interval_ordered() -> None:
    rng = random.Random(42)  # noqa: S311 - seeded test data
    starts = [date(2025, 1, 6) + timedelta(weeks=index) for index in range(52)]
    future = [date(2026, 1, 5) + timedelta(weeks=index) for index in range(12)]
    for _ in range(100):
        values = [rng.randrange(0, 200) for _ in starts]
        rows = forecast_series(starts, values, future, window=rng.randrange(1, 27))
        for row in rows:
            assert row.point >= 0
            assert 0 <= row.lower <= row.point <= row.upper
