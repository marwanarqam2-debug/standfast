from __future__ import annotations

import pytest

from standfast.catalogue import create_customer
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.notification_templates import (
    create_template,
    install_default_templates,
    list_templates,
    render_template,
    retire_template,
)
from standfast.notifications import (
    cancel_notification,
    get_notification,
    list_notifications,
    mark_sent,
    queue_notification,
    render_notification,
    set_contact_preferences,
)
from standfast.store import Database


def test_render_template_escaping_and_variable_checks() -> None:
    subject, body = render_template(
        "Hi {name}",
        "Dear {name}, total {total}",
        {"name": "<script>x</script>", "total": "$5"},
        escape_html=True,
    )
    assert "<script>" not in body
    assert "&lt;script&gt;" in body
    assert subject.startswith("Hi &lt;")
    with pytest.raises(ValidationError):
        render_template("Hi {name}", "x", {})
    with pytest.raises(ValidationError):
        render_template("Hi", "x", {"extra": 1})
    with pytest.raises(ValidationError):
        render_template("Hi {name.first}", "x", {"name": "a"})


def test_templates_install_idempotent(db: Database, actor: str) -> None:
    first = install_default_templates(db, actor=actor)
    assert len(first["installed"]) == 20
    second = install_default_templates(db, actor=actor)
    assert second["installed"] == []
    assert len(list_templates(db)) == 18
    with pytest.raises(ConflictError):
        create_template(db, actor=actor, code="invoice_issued", body="x")
    create_template(db, actor=actor, code="custom", channel="sms", body="Hi {name}")
    retire_template(db, actor=actor, code="custom")
    with pytest.raises(NotFoundError):
        retire_template(db, actor=actor, code="custom")


def queue_one(db: Database, actor: str) -> int:
    install_default_templates(db, actor=actor)
    customer = create_customer(db, actor=actor, name="Acme <b>", email="a@example.com")
    with db.transaction() as conn:
        row = queue_notification(
            conn,
            db,
            actor=actor,
            template_code="invoice_issued",
            customer_id=int(customer["id"]),
            recipient="a@example.com",
            channel="email",
            variables={
                "invoice_reference": "INV-1",
                "company_name": "Standfast",
                "customer_name": "Acme <b>",
                "total": "$10.00",
                "due_on": "2026-02-01",
            },
            dedupe_key="invoice:1:issued",
            entity_type="invoice",
            entity_id=1,
        )
        assert row is not None
        duplicate = queue_notification(
            conn,
            db,
            actor=actor,
            template_code="invoice_issued",
            customer_id=int(customer["id"]),
            recipient="a@example.com",
            channel="email",
            variables={
                "invoice_reference": "INV-1",
                "company_name": "Standfast",
                "customer_name": "Acme <b>",
                "total": "$10.00",
                "due_on": "2026-02-01",
            },
            dedupe_key="invoice:1:issued",
        )
        assert duplicate is None
        return int(row["id"])


def test_outbox_lifecycle(db: Database, actor: str) -> None:
    notification_id = queue_one(db, actor)
    assert get_notification(db, notification_id)["status"] == "queued"
    with pytest.raises(StateError):
        mark_sent(db, actor=actor, notification_id=notification_id)
    rendered = render_notification(
        db, actor=actor, notification_id=notification_id, escape_html=True
    )
    assert rendered["status"] == "rendered"
    assert "<b>" not in rendered["body"]
    sent = mark_sent(db, actor=actor, notification_id=notification_id)
    assert sent["status"] == "sent"
    assert sent["sent_by"] == actor
    with pytest.raises(StateError):
        cancel_notification(db, actor=actor, notification_id=notification_id, reason="late")
    assert len(list_notifications(db, status="sent")) == 1


def test_cancel_and_contact_preferences(db: Database, actor: str) -> None:
    notification_id = queue_one(db, actor)
    cancelled = cancel_notification(
        db, actor=actor, notification_id=notification_id, reason="wrong invoice"
    )
    assert cancelled["cancel_reason"] == "wrong invoice"
    customer_id = int(cancelled["customer_id"])
    updated = set_contact_preferences(
        db,
        actor=actor,
        customer_id=customer_id,
        contact_channel="sms",
        notifications_opt_out=True,
    )
    assert updated["contact_channel"] == "sms"
    assert updated["notifications_opt_out"] == 1
    with pytest.raises(ValidationError):
        set_contact_preferences(db, actor=actor, customer_id=customer_id, contact_channel="fax")


def test_template_update_and_manual_queue(db: Database, actor: str) -> None:
    from standfast.notification_templates import update_template
    from standfast.notifications import queue_manual_notification

    install_default_templates(db, actor=actor)
    customer = create_customer(db, actor=actor, name="Acme", email="a@example.com")
    updated = update_template(
        db, actor=actor, code="quote_expiring", subject="Quote {quote_reference} soon"
    )
    assert updated["subject"] == "Quote {quote_reference} soon"
    with pytest.raises(ValidationError):
        update_template(db, actor=actor, code="quote_expiring")
    queued = queue_manual_notification(
        db,
        actor=actor,
        template_code="quote_expiring",
        customer_id=int(customer["id"]),
        variables={
            "quote_reference": "Q-1",
            "company_name": "Standfast",
            "customer_name": "Acme",
            "valid_until": "2026-02-01",
        },
    )
    assert queued["status"] == "queued"
    assert queued["recipient"] == "a@example.com"
    set_contact_preferences(
        db, actor=actor, customer_id=int(customer["id"]), notifications_opt_out=True
    )
    with pytest.raises(ConflictError):
        queue_manual_notification(
            db,
            actor=actor,
            template_code="quote_expiring",
            customer_id=int(customer["id"]),
            variables={
                "quote_reference": "Q-2",
                "company_name": "Standfast",
                "customer_name": "Acme",
                "valid_until": "2026-02-01",
            },
        )


def test_outbox_summary(db: Database, actor: str) -> None:
    from standfast.notifications import outbox_summary

    notification_id = queue_one(db, actor)
    summary = outbox_summary(db)
    assert summary["by_status"]["queued"] == 1
    assert summary["pending_by_channel"] == {"email": 1}
    render_notification(db, actor=actor, notification_id=notification_id)
    mark_sent(db, actor=actor, notification_id=notification_id)
    summary = outbox_summary(db)
    assert summary["pending"] == 0
    assert summary["by_status"]["sent"] == 1


def test_ops_reminders_idempotent_and_counted(db: Database) -> None:
    from datetime import date

    from standfast.notification_generators import run_ops_reminders
    from standfast.settings import set_setting
    from standfast.timesheets import create_timesheet
    from standfast.workforce import add_crew_member, create_crew

    install_default_templates(db, actor="sam")
    crew = create_crew(db, actor="sam", name="Alpha")
    crew = add_crew_member(db, actor="sam", crew_id=int(crew["id"]), name="Jo")
    create_timesheet(
        db,
        actor="sam",
        member_id=int(crew["members"][0]["id"]),
        week_start=date(2026, 12, 7),
    )
    # No company email: counted, not queued.
    result = run_ops_reminders(db, actor="sam", as_of=date(2026, 12, 21))
    assert result["queued"] == 0
    assert result["skipped_no_recipient"] == 1
    set_setting(db, actor="sam", key="company.email", value="ops@example.com")
    result = run_ops_reminders(db, actor="sam", as_of=date(2026, 12, 21))
    assert result["queued"] == 1
    again = run_ops_reminders(db, actor="sam", as_of=date(2026, 12, 21))
    assert again["queued"] == 0
    assert again["already_queued"] == 1


def test_ops_reminders_transfer_ageing(db: Database) -> None:
    from datetime import date

    from standfast.catalogue import create_component
    from standfast.notification_generators import run_ops_reminders
    from standfast.settings import set_setting
    from standfast.transfers import create_transfer, dispatch_transfer
    from standfast.yard_stock import put_away
    from standfast.yards import create_location, create_yard

    install_default_templates(db, actor="sam")
    set_setting(db, actor="sam", key="company.email", value="ops@example.com")
    north = create_yard(db, actor="sam", name="North")
    south = create_yard(db, actor="sam", name="South")
    bay = create_location(db, actor="sam", yard_id=int(north["id"]), code="A1")
    create_component(
        db,
        actor="sam",
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=10,
        weekly_hire_rate_cents=85,
        replacement_cost_cents=100,
    )
    put_away(db, actor="sam", sku="TUBE-1", location_id=int(bay["id"]), quantity=10)
    order = create_transfer(
        db,
        actor="sam",
        from_yard_id=int(north["id"]),
        to_yard_id=int(south["id"]),
        lines=[("TUBE-1", int(bay["id"]), 4, "serviceable")],
    )
    dispatch_transfer(db, actor="sam", order_id=int(order["id"]))
    # Dispatched "today" in test time; eight days later it is ageing.
    from datetime import datetime, timezone

    as_of = datetime.now(timezone.utc).date().toordinal() + 8
    result = run_ops_reminders(db, actor="sam", as_of=date.fromordinal(as_of))
    assert result["queued"] == 1
    again = run_ops_reminders(db, actor="sam", as_of=date.fromordinal(as_of))
    assert again["already_queued"] == 1


def test_ops_reminders_subcontractor_and_cross_hire(db: Database) -> None:
    from datetime import date

    from standfast.catalogue import create_component
    from standfast.cross_hire import create_cross_hire, receive_cross_hire
    from standfast.notification_generators import run_ops_reminders
    from standfast.settings import set_setting
    from standfast.subcontractors import create_subcontractor

    install_default_templates(db, actor="sam")
    create_subcontractor(
        db,
        actor="sam",
        name="Acme Scaffolds",
        trade="erect",
        insurance_expires_on=date(2026, 3, 1),
    )
    create_subcontractor(
        db,
        actor="sam",
        name="Covered Co",
        trade="dismantle",
        insurance_expires_on=date(2027, 3, 1),
    )
    create_component(
        db,
        actor="sam",
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=5,
        weekly_hire_rate_cents=1000,
        replacement_cost_cents=5000,
    )
    order = create_cross_hire(
        db,
        actor="sam",
        supplier_name="Rival",
        sku="TUBE-48",
        quantity=4,
        weekly_rate_cents=600,
        period_from=date(2026, 2, 2),
        period_to=date(2026, 2, 16),
    )
    receive_cross_hire(
        db,
        actor="sam",
        order_id=int(order["id"]),
        quantity=4,
        received_on=date(2026, 2, 2),
    )
    # No company email: both counted, neither queued.
    result = run_ops_reminders(db, actor="sam", as_of=date(2026, 2, 20))
    assert result["queued"] == 0
    assert result["skipped_no_recipient"] == 2
    set_setting(db, actor="sam", key="company.email", value="ops@example.com")
    result = run_ops_reminders(db, actor="sam", as_of=date(2026, 2, 20))
    assert result["queued"] == 2
    again = run_ops_reminders(db, actor="sam", as_of=date(2026, 2, 20))
    assert again["queued"] == 0
    assert again["already_queued"] == 2
