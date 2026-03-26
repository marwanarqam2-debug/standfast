"""API methods for portal grants, telematics and design templates."""

from __future__ import annotations

from tests.test_api import rpc

from standfast.api import list_methods
from standfast.catalogue import create_customer
from standfast.designs import finalise_design, save_design
from standfast.store import Database
from standfast.workforce import create_vehicle

NAMES = (
    "portal_grant.create",
    "portal_grant.list",
    "portal_grant.get",
    "portal_grant.revoke",
    "portal_grant.check",
    "portal_grant.expiring",
    "portal_grant.access_log",
    "portal_grant.access_summary",
    "telematics.ping_record",
    "telematics.import_csv",
    "telematics.list",
    "telematics.journeys",
    "telematics.idle",
    "telematics.summary",
    "design_template.create",
    "design_template.list",
    "design_template.get",
    "design_template.instantiate",
    "design_template.archive",
    "design_template.usage",
)


def test_round34_methods_registered() -> None:
    methods = {row["method"]: row for row in list_methods()}
    for name in NAMES:
        assert name in methods, name
    assert methods["portal_grant.create"]["mutating"] is True
    assert methods["portal_grant.list"]["mutating"] is False
    assert methods["telematics.ping_record"]["mutating"] is True
    assert methods["telematics.journeys"]["mutating"] is False
    assert methods["design_template.instantiate"]["mutating"] is True


def test_portal_grant_api(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme", email="a@example.com")
    status, envelope = rpc(
        db,
        "portal_grant.create",
        {
            "customer_id": customer["id"],
            "contact_name": "Jo",
            "contact_email": "jo@example.com",
            "sections": "hires,invoices",
            "valid_from": "2026-01-01",
            "valid_to": "2026-12-31",
        },
    )
    assert status == 200, envelope
    grant_id = envelope["result"]["id"]
    status, envelope = rpc(
        db,
        "portal_grant.check",
        {"id": grant_id, "as_of": "2026-06-01", "sections": "hires"},
    )
    assert status == 200, envelope
    assert envelope["result"]["allowed"] is True
    status, envelope = rpc(db, "portal_grant.access_summary", {"as_of": "2026-06-01"})
    assert status == 200, envelope
    assert envelope["result"]["log_entries"] == 1
    assert envelope["result"]["denied"] == 0


def test_telematics_and_template_api(db: Database, actor: str) -> None:
    vehicle = create_vehicle(db, actor=actor, registration="AB12 CDE", capacity_kg=1000)
    status, envelope = rpc(
        db,
        "telematics.ping_record",
        {
            "vehicle_id": vehicle["id"],
            "recorded_at": "2026-06-01T08:00",
            "odometer_km": 1000,
            "latitude": "51.500000",
            "longitude": "-0.120000",
        },
    )
    assert status == 200, envelope
    status, envelope = rpc(db, "telematics.summary", {"as_of": "2026-06-02"})
    assert status == 200, envelope
    assert envelope["result"]["vehicles"][0]["pings"] == 1

    design = save_design(
        db,
        actor=actor,
        name="Base",
        kind="birdcage",
        spec={"length_m": "6", "width_m": "4", "height_m": "6", "load_class_name": "light"},
    )
    finalise_design(db, actor=actor, design_id=int(design["id"]))
    status, envelope = rpc(
        db,
        "design_template.create",
        {"name": "Standard birdcage", "design_id": design["id"]},
    )
    assert status == 200, envelope
    template_id = envelope["result"]["id"]
    status, envelope = rpc(
        db,
        "design_template.instantiate",
        {"id": template_id, "name": "Copy", "overrides": {"height_m": "8"}},
    )
    assert status == 200, envelope
    assert envelope["result"]["design"]["status"] == "draft"
    status, envelope = rpc(db, "design_template.usage", {})
    assert status == 200, envelope
    assert envelope["result"]["total_uses"] == 1
