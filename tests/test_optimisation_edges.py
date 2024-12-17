"""Optimisation edges: bounds refused, empty fleet, archive guards."""

from __future__ import annotations

from datetime import date
from fractions import Fraction

import pytest

from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.optimisation import (
    apply_run,
    archive_run,
    cycle_stock,
    demand_stats,
    get_run,
    list_runs,
    run_optimisation,
    safety_stock,
    service_z,
)
from standfast.store import Database

AS_OF = date(2026, 3, 2)


def test_service_z_bounds() -> None:
    assert service_z(5000) == Fraction(0)
    assert service_z(9999) == Fraction(3719, 1000)
    for bad in (4999, 10000, 0, -1):
        with pytest.raises(ValidationError):
            service_z(bad)


def test_stats_and_stock_edges() -> None:
    mean, variance = demand_stats([0, 0, 0])
    assert mean == 0 and variance == 0
    assert safety_stock(Fraction(0), Fraction(0), lead_days=14, z=service_z(9500)) == 0
    assert cycle_stock(Fraction(0), lead_days=14, review_days=7) == 0
    # Variance 25 -> sigma 5; z(9500)=1.645, lead 7d = 1 week:
    # ceil(1.645 * 5 * 1) = ceil(8.225) = 9.
    assert safety_stock(Fraction(0), Fraction(25), lead_days=7, z=service_z(9500)) == 9


def test_empty_fleet_run(db: Database, actor: str) -> None:
    run = run_optimisation(db, actor=actor, as_of=AS_OF)
    assert run["lines"] == []
    assert run["total_capital_cents"] == 0
    applied = apply_run(db, actor=actor, run_id=int(run["id"]))
    assert applied["purchase_orders"] == []
    assert applied["unplaced_lines"] == []
    with pytest.raises(StateError):
        archive_run(db, actor=actor, run_id=int(run["id"]))


def test_run_not_found_and_filters(db: Database, actor: str) -> None:
    with pytest.raises(NotFoundError):
        get_run(db, 999)
    run = run_optimisation(db, actor=actor, as_of=AS_OF)
    archive_run(db, actor=actor, run_id=int(run["id"]))
    assert [row["status"] for row in list_runs(db, status="archived")] == ["archived"]
    assert list_runs(db, status="draft") == []
    with pytest.raises(ValidationError):
        list_runs(db, status="bogus")
    with pytest.raises(StateError):
        apply_run(db, actor=actor, run_id=int(run["id"]))
