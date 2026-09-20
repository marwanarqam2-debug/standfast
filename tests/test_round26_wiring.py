"""Round-26 wiring: export, doctor, metrics, notifications, API."""

from __future__ import annotations

from datetime import date

from tests.test_api import rpc

from standfast.analytics.metrics import collect_metrics
from standfast.capacity import create_plan
from standfast.catalogue import create_component, create_customer
from standfast.data_export import export_json
from standfast.disputes import open_dispute
from standfast.doctor import doctor_report
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.invoicing import add_invoice_line, create_invoice, issue_invoice
from standfast.notification_commercial import (
    run_dispute_reminders,
)
from standfast.notification_operations import (
    run_capacity_reminders,
    run_tag_reminders,
)
from standfast.notification_templates import install_default_templates, list_templates
from standfast.scaffold_tags import create_tag
from standfast.settings import set_setting
from standfast.store import Database
from standfast.yard_stock import put_away
from standfast.yards import create_location, create_yard

DAY = date(2026, 12, 20)


def seed(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme", email="acme@example.com")
    create_component(db, actor=actor, sku="TUBE-1", name="Tube", category="tube", stock_total=200)
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 12, 1),
        expected_end_date=date(2027, 2, 1),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-1", quantity=5)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    dispatch_hire(db, actor=actor, hire_id=int(hire["id"]))
    create_tag(db, actor=actor, hire_id=int(hire["id"]), label="North", issued_on=date(2026, 12, 3))
    north = create_yard(db, actor=actor, name="North")
    bay = create_location(db, actor=actor, yard_id=int(north["id"]), code="A1", capacity_units=100)
    put_away(db, actor=actor, sku="TUBE-1", location_id=int(bay["id"]), quantity=90)
    create_plan(db, actor=actor, name="Winter", as_of=DAY, growth_bp=2000)
    invoice = create_invoice(db, actor=actor, customer_id=int(customer["id"]))
    add_invoice_line(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        description="Hire",
        quantity=1,
        unit_price_cents=100_000,
    )
    issue_invoice(db, actor=actor, invoice_id=int(invoice["id"]), issued_on=date(2026, 12, 1))
    open_dispute(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        amount_cents=40_000,
        reason="query",
        opened_on=date(2026, 12, 2),
    )


def test_export_includes_round26(db: Database, actor: str) -> None:
    seed(db, actor)
    envelope = export_json(db, actor=actor)
    assert len(envelope["counts"]) == 180
    for entity in (
        "scaffold_tags",
        "scaffold_tag_history",
        "capacity_plans",
        "capacity_plan_lines",
        "disputes",
        "dispute_evidence",
    ):
        assert entity in envelope["counts"]
    assert envelope["counts"]["scaffold_tags"] == 1
    assert envelope["entities"]["scaffold_tags"][0]["history"][0]["kind"] == "red"
    assert envelope["entities"]["capacity_plans"][0]["lines"]
    again = export_json(db, actor=actor)
    assert again["entities"] == envelope["entities"]
    assert "audit_log" not in envelope["counts"]


def test_doctor_round26_checks(db: Database, actor: str) -> None:
    seed(db, actor)
    report = doctor_report(db)
    assert len(report["checks"]) == 101
    codes = {check["name"] for check in report["checks"]}
    assert {
        "scaffold_tag_history_current",
        "capacity_line_arithmetic",
        "dispute_resolution_coherence",
    } <= codes
    failing = [check for check in report["checks"] if check["status"] != "ok"]
    assert failing == []


def test_metrics_round26_sections(db: Database, actor: str) -> None:
    seed(db, actor)
    metrics = collect_metrics(db, as_of=DAY)
    assert metrics["scaffold_tags"]["red_tags"] == 1
    assert metrics["capacity"]["draft_overflow_units"] == 8
    assert metrics["disputes"]["open_disputes"] == 1
    assert metrics["disputes"]["open_amount_cents"] == 40_000


def test_notifications_round26(db: Database, actor: str) -> None:
    seed(db, actor)
    install_default_templates(db, actor=actor)
    assert len(list_templates(db)) == 55
    set_setting(db, actor=actor, key="company.email", value="ops@example.invalid")
    tags = run_tag_reminders(db, actor=actor, as_of=DAY)
    assert tags["queued"] == 1
    again = run_tag_reminders(db, actor=actor, as_of=DAY)
    assert again["queued"] == 0
    assert again["already_queued"] == 1
    capacity = run_capacity_reminders(db, actor=actor, as_of=DAY)
    assert capacity["queued"] == 1
    disputes = run_dispute_reminders(db, actor=actor, as_of=DAY)
    assert disputes["queued"] == 1  # 18 days open: 14-day stage only


def test_api_round26_methods(db: Database, actor: str) -> None:
    seed(db, actor)
    status, envelope = rpc(db, "tag.list", {"kind": "red"})
    assert status == 200 and len(envelope["result"]) == 1
    status, envelope = rpc(db, "tag.report", {"as_of": "2026-12-20"})
    assert status == 200 and envelope["result"]["active_by_kind"]["red"] == 1
    status, envelope = rpc(db, "capacity.overflow", {"id": 1})
    assert status == 200 and envelope["result"]["total_overflow_units"] == 8
    status, envelope = rpc(db, "dispute.ageing", {"as_of": "2026-12-20"})
    assert status == 200 and envelope["result"]["open_amount_cents"] == 40_000
    status, envelope = rpc(
        db,
        "dispute.open",
        {
            "invoice_id": 1,
            "amount_cents": 1000,
            "reason": "second query",
            "opened_on": "2026-12-20",
        },
        actor=actor,
    )
    assert status == 200 and envelope["result"]["reference"] == "DSP-000002"
