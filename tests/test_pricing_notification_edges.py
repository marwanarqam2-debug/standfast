"""Edge and refusal paths for pricing, notifications and variations."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.hire_variations import extend_hire, vary_line_quantity
from standfast.hires import add_line, cancel_hire, create_hire
from standfast.notification_generators import queue_invoice_issued, run_due_reminders
from standfast.notification_templates import (
    install_default_templates,
    update_template,
)
from standfast.notifications import (
    queue_manual_notification,
    recipient_for,
    render_notification,
    set_contact_preferences,
)
from standfast.pricing import (
    create_price_list,
    list_price_lists,
    remove_price_list_item,
    set_price_list_item,
    set_price_list_status,
    update_price_list_validity,
)
from standfast.pricing_resolve import preview_rate, set_duration_discount
from standfast.store import Database


def seed(db: Database, actor: str) -> int:
    customer = create_customer(db, actor=actor, name="Acme")
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=50,
        weekly_hire_rate_cents=1000,
    )
    return int(customer["id"])


def test_pricing_refusals(db: Database, actor: str) -> None:
    seed(db, actor)
    price_list = create_price_list(db, actor=actor, name="Trade")
    list_id = int(price_list["id"])
    with pytest.raises(NotFoundError):
        set_price_list_item(
            db, actor=actor, price_list_id=list_id, sku="NOPE-1", weekly_rate_cents=1
        )
    with pytest.raises(ValidationError):
        list_price_lists(db, status="bogus")
    with pytest.raises(ValidationError):
        set_duration_discount(db, actor=actor, min_weeks=4, discount_basis_points=10001)
    with pytest.raises(NotFoundError):
        preview_rate(db, customer_id=1, sku="NOPE-1", on_date=date(2026, 1, 5), weeks=1)
    set_price_list_status(db, actor=actor, price_list_id=list_id, status="archived")
    with pytest.raises(ConflictError):
        remove_price_list_item(db, actor=actor, price_list_id=list_id, sku="TUBE-48")
    with pytest.raises(ConflictError):
        update_price_list_validity(
            db, actor=actor, price_list_id=list_id, valid_from=date(2026, 1, 1)
        )


def test_notification_refusals(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    # No templates installed and no email recorded.
    with pytest.raises(ConflictError):
        queue_manual_notification(
            db,
            actor=actor,
            template_code="quote_expiring",
            customer_id=customer_id,
            variables={},
        )
    with pytest.raises(NotFoundError):
        queue_manual_notification(
            db,
            actor=actor,
            template_code="quote_expiring",
            customer_id=999,
            variables={},
        )
    with pytest.raises(NotFoundError):
        set_contact_preferences(db, actor=actor, customer_id=999, contact_channel="sms")
    with pytest.raises(NotFoundError):
        update_template(db, actor=actor, code="missing", subject="x")
    with pytest.raises(NotFoundError):
        queue_invoice_issued(db, actor=actor, invoice_id=999)
    assert recipient_for({"email": None, "phone": "123", "address": None}, "sms") == "123"
    assert recipient_for({"email": None, "phone": None, "address": "1 Way"}, "letter") == "1 Way"
    assert recipient_for({"email": None}, "email") is None


def test_render_sent_notification_refused(db: Database, actor: str) -> None:
    from standfast.notifications import cancel_notification

    install_default_templates(db, actor=actor)
    customer = create_customer(db, actor=actor, name="Acme", email="a@example.com")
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
    cancel_notification(
        db, actor=actor, notification_id=int(queued["id"]), reason="no longer needed"
    )
    with pytest.raises(StateError):
        render_notification(db, actor=actor, notification_id=int(queued["id"]))


def test_variation_refusals(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 19),
    )
    hire_id = int(hire["id"])
    add_line(db, actor=actor, hire_id=hire_id, sku="TUBE-48", quantity=10)
    with pytest.raises(ValidationError):
        vary_line_quantity(db, actor=actor, hire_id=hire_id, sku="TUBE-48", quantity=-1, reason="x")
    with pytest.raises(NotFoundError):
        vary_line_quantity(db, actor=actor, hire_id=hire_id, sku="BOARD-1", quantity=1, reason="x")
    cancel_hire(db, actor=actor, hire_id=hire_id)
    with pytest.raises(StateError):
        extend_hire(
            db,
            actor=actor,
            hire_id=hire_id,
            new_expected_end=date(2026, 2, 1),
            reason="x",
        )


def test_delivery_reminder_generator(db: Database, actor: str) -> None:
    from tests.test_deliveries import DAY, plan, seed_hire

    from standfast.catalogue import update_customer

    install_default_templates(db, actor=actor)
    hire_id = seed_hire(db, actor)
    update_customer(db, actor=actor, customer_id=1, email="a@example.com")
    plan(db, actor, hire_id=hire_id)
    result = run_due_reminders(db, actor=actor, as_of=DAY, within_days=7)
    assert result["queued"] >= 1
    again = run_due_reminders(db, actor=actor, as_of=DAY, within_days=7)
    assert again["queued"] == 0
