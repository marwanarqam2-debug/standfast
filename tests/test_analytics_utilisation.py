"""Utilisation analytics: series, fleet, crew and vehicle."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_analytics_revenue import seed

from standfast.analytics.utilisation import (
    crew_utilisation,
    fleet_utilisation,
    hire_utilisation_series,
    vehicle_utilisation,
)
from standfast.errors import ValidationError
from standfast.jobs import complete_job, schedule_job, start_job
from standfast.store import Database
from standfast.workforce import create_crew, create_vehicle

# 2026-01-05 is a Monday; hire runs Jan 5 -> Jan 19 (end exclusive),
# 10 boards + 20 tubes = 30 units out for 14 days.
FROM = date(2026, 1, 5)
TO = date(2026, 1, 18)


def test_series_units_out_per_day(db: Database, actor: str) -> None:
    seed(db, actor)
    report = hire_utilisation_series(db, date_from=date(2026, 1, 4), date_to=date(2026, 1, 20))
    by_date = {row["date"]: row for row in report["days"]}
    assert by_date["2026-01-04"]["units_out"] == 0
    assert by_date["2026-01-05"]["units_out"] == 30
    assert by_date["2026-01-18"]["units_out"] == 30
    assert by_date["2026-01-19"]["units_out"] == 0  # end exclusive
    assert report["serviceable_stock"] == 300
    assert by_date["2026-01-05"]["utilisation_basis_points"] == 1000
    assert report["peak_units_out"] == 30
    with pytest.raises(ValidationError):
        hire_utilisation_series(db, date_from=date(2026, 1, 1), date_to=date(2027, 2, 1))


def test_fleet_utilisation_unit_days(db: Database, actor: str) -> None:
    seed(db, actor)
    report = fleet_utilisation(db, date_from=FROM, date_to=TO)
    by_sku = {row["sku"]: row for row in report["components"]}
    assert by_sku["BOARD-225"]["unit_days"] == 10 * 14
    assert by_sku["BOARD-225"]["utilisation_basis_points"] == 1000  # 140/(100*14)
    assert by_sku["TUBE-48"]["unit_days"] == 20 * 14
    assert by_sku["TUBE-48"]["utilisation_basis_points"] == 1000  # 280/(200*14)
    assert report["utilisation_basis_points"] == 1000
    categories = {row["category"]: row for row in report["categories"]}
    assert categories["board"]["unit_days"] == 140


def test_crew_and_vehicle_utilisation(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    crew = create_crew(
        db, actor=actor, name="Alpha", members=[("Jo", "supervisor"), ("Al", "scaffolder")]
    )
    create_crew(db, actor=actor, name="Idle")
    vehicle = create_vehicle(db, actor=actor, registration="AB12 CDE", capacity_kg=3500)
    job = schedule_job(
        db,
        actor=actor,
        kind="erect",
        scheduled_date=date(2026, 1, 5),
        start_time="08:00",
        end_time="12:00",
        hire_id=ids["hire"],
        crew_id=int(crew["id"]),
        vehicle_id=int(vehicle["id"]),
    )
    start_job(db, actor=actor, job_id=int(job["id"]))
    complete_job(db, actor=actor, job_id=int(job["id"]))
    schedule_job(
        db,
        actor=actor,
        kind="inspect",
        scheduled_date=date(2026, 1, 6),
        start_time="09:00",
        end_time="10:30",
        hire_id=ids["hire"],
        crew_id=int(crew["id"]),
        vehicle_id=int(vehicle["id"]),
    )
    # Mon Jan 5 .. Sun Jan 11: 5 weekdays * 480 = 2400 capacity minutes.
    crews = crew_utilisation(db, date_from=FROM, date_to=date(2026, 1, 11))
    assert crews["capacity_minutes"] == 2400
    by_name = {row["crew_name"]: row for row in crews["crews"]}
    assert by_name["Alpha"]["booked_minutes"] == 240 + 90
    assert by_name["Alpha"]["completed_minutes"] == 240
    assert by_name["Alpha"]["active_members"] == 2
    assert by_name["Alpha"]["utilisation_basis_points"] == round(330 / 2400 * 10000)
    assert by_name["Idle"]["booked_minutes"] == 0
    vehicles = vehicle_utilisation(db, date_from=FROM, date_to=date(2026, 1, 11))
    truck = vehicles["vehicles"][0]
    assert truck["registration"] == "AB12 CDE"
    assert truck["job_minutes"] == 330 and truck["job_count"] == 2
    assert truck["delivery_count"] == 0
    with pytest.raises(ValidationError):
        crew_utilisation(db, date_from=FROM, date_to=TO, minutes_per_day=0)
