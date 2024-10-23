"""Testing, fleet and request ops reminders queue once."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component, create_customer
from standfast.fleet import record_licence
from standfast.notification_generators import run_ops_reminders
from standfast.notification_templates import install_default_templates, list_templates
from standfast.notifications import list_notifications
from standfast.requests import create_request
from standfast.settings import set_setting
from standfast.store import Database
from standfast.testing import create_regime
from standfast.workforce import create_crew

DAY = date(2026, 12, 25)


def _setup(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")


def test_component_test_due_reminder(db: Database, actor: str) -> None:
    _setup(db, actor)
    codes = {row["code"] for row in list_templates(db)}
    assert len(codes) == 25
    assert "component_test_due" in codes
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
    result = run_ops_reminders(db, actor=actor, as_of=DAY)
    again = run_ops_reminders(db, actor=actor, as_of=DAY)
    assert result["queued"] >= 1
    assert again["queued"] == 0
    queued = [row for row in list_notifications(db) if row["template_code"] == "component_test_due"]
    assert len(queued) == 1
    assert "TUBE-48-3M" in queued[0]["variables_json"]


def test_driver_licence_expiring_reminder(db: Database, actor: str) -> None:
    _setup(db, actor)
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Dee Driver", "driver")])
    record_licence(
        db,
        actor=actor,
        member_id=crew["members"][0]["id"],
        category="C",
        licence_number="LIC-2",
        issued_on=date(2020, 1, 1),
        expires_on=date(2027, 2, 1),
    )
    result = run_ops_reminders(db, actor=actor, as_of=DAY)
    again = run_ops_reminders(db, actor=actor, as_of=DAY)
    assert result["queued"] >= 1
    assert again["queued"] == 0
    queued = [
        row for row in list_notifications(db) if row["template_code"] == "driver_licence_expiring"
    ]
    assert len(queued) == 1
    assert "Dee Driver" in queued[0]["variables_json"]


def test_service_request_sla_reminder(db: Database, actor: str) -> None:
    _setup(db, actor)
    customer = create_customer(db, actor=actor, name="Acme Builders")
    create_request(
        db,
        actor=actor,
        customer_id=customer["id"],
        kind="repair",
        title="Bent guardrail",
        requested_on=date(2026, 12, 20),
    )
    result = run_ops_reminders(db, actor=actor, as_of=DAY)
    again = run_ops_reminders(db, actor=actor, as_of=DAY)
    assert result["queued"] >= 1
    assert again["queued"] == 0
    queued = [
        row for row in list_notifications(db) if row["template_code"] == "service_request_sla"
    ]
    assert len(queued) == 1
    assert "REQ-000001" in queued[0]["variables_json"]
    assert "SLA breached" in queued[0]["variables_json"]
