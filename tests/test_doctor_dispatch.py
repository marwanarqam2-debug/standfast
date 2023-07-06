"""Doctor checks for dispatch and site records."""

from __future__ import annotations

from datetime import date

from tests.test_dispatch import DAY, seed

from standfast.dispatch import plan_route
from standfast.doctor import doctor_report
from standfast.fuel import log_fuel
from standfast.store import Database


def _names(report: dict[str, object]) -> set[str]:
    checks = report["checks"]
    assert isinstance(checks, list)
    return {str(check["name"]) for check in checks}


def test_doctor_clean_with_route_and_fuel(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    plan_route(
        db,
        actor=actor,
        plan_date=DAY,
        yard_id=ids["yard_id"],
        delivery_ids=[ids["deliveries"][0]],
        vehicle_id=ids["vehicle_id"],
    )
    log_fuel(
        db,
        actor=actor,
        vehicle_id=ids["vehicle_id"],
        logged_on=date(2026, 1, 5),
        odometer_km=1000,
        litres_millilitres=40000,
        cost_cents=6000,
        full_tank=True,
    )
    report = doctor_report(db)
    assert report["problems"] == 0
    assert {
        "deliveries_routed_once",
        "route_stops_on_plan_date",
        "route_sequences_contiguous",
        "snags_on_hire_site",
        "inductions_do_not_overlap",
        "fuel_odometers_monotonic",
    } <= _names(report)


def test_doctor_flags_gapped_sequence(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    route = plan_route(
        db,
        actor=actor,
        plan_date=DAY,
        yard_id=ids["yard_id"],
        delivery_ids=ids["deliveries"],
    )
    with db.transaction() as conn:
        conn.execute(
            "UPDATE route_stops SET sequence = 7 WHERE route_plan_id = ? AND sequence = 2",
            (route["id"],),
        )
    report = doctor_report(db)
    assert report["status"] == "problems"
    flagged = {
        str(c["name"])
        for c in report["checks"]  # type: ignore[union-attr]
        if c["status"] == "problem"
    }
    assert "route_sequences_contiguous" in flagged


def test_doctor_flags_fuel_rollback_inserted_directly(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    log_fuel(
        db,
        actor=actor,
        vehicle_id=ids["vehicle_id"],
        logged_on=date(2026, 1, 5),
        odometer_km=1000,
        litres_millilitres=40000,
        cost_cents=6000,
    )
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO fuel_logs (vehicle_id, logged_on, odometer_km,"
            " litres_millilitres, cost_cents, full_tank, notes, created_by,"
            " created_at) VALUES (?, '2026-01-06', 900, 10000,"
            " 1500, 0, NULL, 'ops', '2026-01-06T00:00:00')",
            (ids["vehicle_id"],),
        )
    report = doctor_report(db)
    flagged = {
        str(c["name"])
        for c in report["checks"]  # type: ignore[union-attr]
        if c["status"] == "problem"
    }
    assert "fuel_odometers_monotonic" in flagged
