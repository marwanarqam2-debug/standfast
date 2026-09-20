"""Doctor testing/fleet/request checks."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component, create_customer
from standfast.doctor import doctor_report
from standfast.fleet import record_inspection, record_licence
from standfast.requests import create_request
from standfast.store import Database
from standfast.testing import create_regime, record_test
from standfast.workforce import create_crew, create_vehicle

DAY = date(2026, 12, 25)


def _problems(db: Database) -> set[str]:
    report = doctor_report(db)
    return {c["name"] for c in report["checks"] if c["status"] == "problem"}


def test_doctor_testing_checks_clean_then_dirty(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        name="Steel tube",
        category="tube",
        stock_total=100,
    )
    regime = create_regime(
        db,
        actor=actor,
        code="VIS-TUBE",
        name="Visual tube",
        kind="visual",
        method="visual inspection",
        interval_days=180,
        category="tube",
    )
    record_test(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        quantity_tested=10,
        quantity_failed=2,
        tester="pat",
        tested_on=DAY,
        regime_id=regime["id"],
    )
    report = doctor_report(db)
    assert len(report["checks"]) == 101
    assert _problems(db) == set()
    with db.transaction() as conn:
        conn.execute("UPDATE component_tests SET kind = 'load'")
    assert "component_test_regime_consistency" in _problems(db)


def test_doctor_fleet_checks_clean_then_dirty(db: Database, actor: str) -> None:
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Dee Driver", "driver")])
    vehicle = create_vehicle(db, actor=actor, registration="SF24 AAA", kind="truck")
    record_inspection(
        db,
        actor=actor,
        vehicle_id=vehicle["id"],
        inspector="pat",
        inspected_on=DAY,
        defects=[("brakes", "critical", "pedal")],
    )
    record_licence(
        db,
        actor=actor,
        member_id=crew["members"][0]["id"],
        category="C",
        licence_number="LIC-2",
        issued_on=date(2020, 1, 1),
        expires_on=date(2030, 1, 1),
    )
    assert _problems(db) == set()
    with db.transaction() as conn:
        conn.execute("UPDATE vehicle_inspections SET result = 'pass'")
        conn.execute("UPDATE crew_members SET role = 'scaffolder'")
    problems = _problems(db)
    assert "vehicle_inspection_results" in problems
    assert "driver_licence_holders" in problems


def test_doctor_request_checks_clean_then_dirty(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    create_request(
        db,
        actor=actor,
        customer_id=customer["id"],
        kind="repair",
        title="Fix",
        requested_on=DAY,
    )
    assert _problems(db) == set()
    with db.transaction() as conn:
        conn.execute("UPDATE service_requests SET sla_due_on = '2027-01-01'")
        conn.execute("UPDATE service_requests SET status = 'scheduled'")
    problems = _problems(db)
    assert "service_request_sla_dates" in problems
    assert "service_request_conversions" in problems
