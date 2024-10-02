"""KPIs for quarantine, fleet and service requests."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component, create_customer
from standfast.fleet import record_inspection
from standfast.kpi import KPI_KEYS, capture_snapshot
from standfast.requests import complete_request, create_request
from standfast.store import Database
from standfast.testing import create_regime, record_test
from standfast.workforce import create_vehicle

DAY = date(2026, 12, 25)


def test_round23_kpis_capture(db: Database, actor: str) -> None:
    assert len(KPI_KEYS) == 35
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
    vehicle = create_vehicle(db, actor=actor, registration="SF24 AAA", kind="truck")
    record_inspection(
        db,
        actor=actor,
        vehicle_id=vehicle["id"],
        inspector="pat",
        inspected_on=DAY,
        defects=[("brakes", "critical", "pedal")],
    )
    customer = create_customer(db, actor=actor, name="Acme Builders")
    met = create_request(
        db,
        actor=actor,
        customer_id=customer["id"],
        kind="repair",
        title="Met",
        requested_on=date(2026, 12, 20),
    )
    complete_request(db, actor=actor, request_id=met["id"], completed_on=date(2026, 12, 22))
    create_request(
        db,
        actor=actor,
        customer_id=customer["id"],
        kind="repair",
        title="Breached",
        requested_on=date(2026, 12, 1),
    )
    snapshot = capture_snapshot(db, actor=actor, as_of=DAY)
    values = {key: row["value"] for key, row in snapshot["values"].items()}
    assert values["units_quarantined"] == 2
    assert values["vehicles_out_of_service"] == 1
    assert values["requests_open"] == 1
    assert values["requests_sla_breached"] == 1
    assert values["request_sla_attainment_bp"] == 5000
