"""Fuel log: odometer discipline and full-tank consumption."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_dispatch import seed

from standfast.errors import ConflictError, ValidationError
from standfast.fuel import fuel_report, list_fuel_logs, log_fuel
from standfast.store import Database


def test_fuel_log_and_consumption(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    vehicle_id = ids["vehicle_id"]
    log_fuel(
        db,
        actor=actor,
        vehicle_id=vehicle_id,
        logged_on=date(2026, 3, 1),
        odometer_km=10_000,
        litres_millilitres=50_000,
        cost_cents=7500,
        full_tank=True,
    )
    log_fuel(
        db,
        actor=actor,
        vehicle_id=vehicle_id,
        logged_on=date(2026, 3, 8),
        odometer_km=10_500,
        litres_millilitres=60_000,
        cost_cents=9000,
        full_tank=True,
    )
    report = fuel_report(db, vehicle_id=vehicle_id)
    assert report[0]["consumption"]["distance_km"] == 500
    assert report[0]["consumption"]["litres_per_100km"] == 12.0
    assert report[0]["consumption"]["cost_per_km_cents"] == 18.0
    assert len(list_fuel_logs(db)) == 2
    with pytest.raises(ConflictError):
        log_fuel(
            db,
            actor=actor,
            vehicle_id=vehicle_id,
            logged_on=date(2026, 3, 9),
            odometer_km=10_400,
            litres_millilitres=10_000,
            cost_cents=1500,
        )
    with pytest.raises(ValidationError):
        log_fuel(
            db,
            actor=actor,
            vehicle_id=vehicle_id,
            logged_on=date(2026, 3, 9),
            odometer_km=10_600,
            litres_millilitres=0,
            cost_cents=0,
        )


def test_fuel_monthly_report(db: Database, actor: str) -> None:
    from standfast.fuel import fuel_monthly_report

    ids = seed(db, actor)
    log_fuel(
        db,
        actor=actor,
        vehicle_id=ids["vehicle_id"],
        logged_on=date(2026, 3, 2),
        odometer_km=1000,
        litres_millilitres=40000,
        cost_cents=6000,
        full_tank=True,
    )
    rows = fuel_monthly_report(db, year=2026)
    assert len(rows) == 12
    march = rows[2]
    assert march["fills"] == 1 and march["cost_cents"] == 6000
    assert rows[0]["fills"] == 0 and rows[0]["cost_cents"] == 0
    with pytest.raises(ValidationError):
        fuel_monthly_report(db, year=1999)
