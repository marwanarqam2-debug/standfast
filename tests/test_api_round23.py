"""API methods for requests, testing and fleet."""

from __future__ import annotations

from datetime import date

from tests.test_api import rpc

from standfast.api import list_methods
from standfast.catalogue import create_component, create_customer
from standfast.fleet import record_inspection
from standfast.requests import create_request
from standfast.store import Database
from standfast.testing import create_regime
from standfast.workforce import create_vehicle

DAY = date(2026, 12, 25)


def test_read_methods_registered() -> None:
    methods = {row["method"]: row for row in list_methods()}
    for name in (
        "requests.list",
        "requests.get",
        "testing.due",
        "testing.overdue",
        "fleet.defects",
        "fleet.licences",
    ):
        assert methods[name]["mutating"] is False


def test_request_and_fleet_read_methods(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    request = create_request(
        db,
        actor=actor,
        customer_id=customer["id"],
        kind="repair",
        title="Bent guardrail",
        requested_on=DAY,
    )
    status, envelope = rpc(db, "requests.list", {"as_of": "2026-12-26"})
    assert status == 200
    assert envelope["result"][0]["reference"] == "REQ-000001"
    status, envelope = rpc(db, "requests.get", {"id": request["id"]})
    assert status == 200
    assert envelope["result"]["sla_due_on"] == "2026-12-28"
    vehicle = create_vehicle(db, actor=actor, registration="SF24 AAA", kind="truck")
    record_inspection(
        db,
        actor=actor,
        vehicle_id=vehicle["id"],
        inspector="pat",
        inspected_on=DAY,
        defects=[("brakes", "critical", "pedal")],
    )
    status, envelope = rpc(db, "fleet.defects", {"as_of": "2026-12-26"})
    assert status == 200
    assert envelope["result"][0]["out_of_service"] is True
    status, envelope = rpc(db, "fleet.licences", {"as_of": "2026-12-26"})
    assert status == 200
    assert envelope["result"] == []


def test_testing_due_method(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        name="Steel tube",
        category="tube",
        stock_total=100,
    )
    create_regime(
        db,
        actor=actor,
        code="VIS-TUBE",
        name="Visual tube",
        kind="visual",
        method="visual inspection",
        interval_days=180,
        category="tube",
    )
    status, envelope = rpc(db, "testing.overdue", {"as_of": "2026-12-25"})
    assert status == 200
    assert envelope["result"][0]["sku"] == "TUBE-48-3M"
    assert envelope["result"][0]["state"] == "never_tested"


def test_request_create_and_convert_methods(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    status, envelope = rpc(
        db,
        "requests.create",
        {
            "customer_id": customer["id"],
            "kind": "repair",
            "title": "Bent guardrail",
            "requested_on": "2026-12-25",
        },
    )
    assert status == 200
    request_id = envelope["result"]["id"]
    status, envelope = rpc(
        db, "requests.convert", {"id": request_id, "scheduled_date": "2026-12-28"}
    )
    assert status == 200
    assert envelope["result"]["status"] == "scheduled"
    assert envelope["result"]["job_reference"]
    # Second conversion is a domain error with its stable code.
    status, envelope = rpc(
        db, "requests.convert", {"id": request_id, "scheduled_date": "2026-12-29"}
    )
    assert status != 200
    assert envelope["error"]["data"]["code"] == "request_transition_invalid"
