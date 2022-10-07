from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_component, create_customer
from standfast.errors import StateError
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.invoicing import add_invoice_line, create_invoice, issue_invoice
from standfast.notification_generators import (
    queue_invoice_issued,
    run_due_reminders,
    run_dunning,
)
from standfast.notification_templates import (
    install_default_templates,
)
from standfast.notifications import (
    list_notifications,
    set_contact_preferences,
)
from standfast.payments import record_payment
from standfast.quote_lifecycle import send_quote
from standfast.quotes import add_quote_line, create_quote
from standfast.store import Database


def make_invoice(
    db: Database, actor: str, customer_id: int, *, issued: date, terms: int = 0
) -> int:
    invoice = create_invoice(db, actor=actor, customer_id=customer_id, payment_terms_days=terms)
    add_invoice_line(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        kind="manual",
        description="Hire",
        quantity=1,
        unit_price_cents=10000,
    )
    issue_invoice(db, actor=actor, invoice_id=int(invoice["id"]), issued_on=issued)
    return int(invoice["id"])


def test_invoice_issued_and_dunning_idempotent(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    customer = create_customer(db, actor=actor, name="Acme", email="a@example.com")
    invoice_id = make_invoice(db, actor, int(customer["id"]), issued=date(2026, 1, 1))
    result = queue_invoice_issued(db, actor=actor, invoice_id=invoice_id)
    assert result["queued"] == 1
    assert queue_invoice_issued(db, actor=actor, invoice_id=invoice_id)["already_queued"] == 1
    # 20 days overdue: 7- and 14-day stages queue, 30 does not.
    result = run_dunning(db, actor=actor, as_of=date(2026, 1, 21))
    assert result["queued"] == 2
    result = run_dunning(db, actor=actor, as_of=date(2026, 1, 21))
    assert result["queued"] == 0
    assert result["already_queued"] == 2
    # 31 days: only the 30-day stage is new.
    assert run_dunning(db, actor=actor, as_of=date(2026, 2, 1))["queued"] == 1
    # Paid in full: no further stages.
    record_payment(
        db,
        actor=actor,
        invoice_id=invoice_id,
        amount_cents=10000,
        paid_on=date(2026, 2, 2),
    )
    assert run_dunning(db, actor=actor, as_of=date(2026, 3, 1))["queued"] == 0


def test_dunning_opt_out_and_no_recipient(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    opted_out = create_customer(db, actor=actor, name="Opt", email="o@example.com")
    set_contact_preferences(
        db, actor=actor, customer_id=int(opted_out["id"]), notifications_opt_out=True
    )
    make_invoice(db, actor, int(opted_out["id"]), issued=date(2026, 1, 1))
    no_email = create_customer(db, actor=actor, name="NoEmail")
    make_invoice(db, actor, int(no_email["id"]), issued=date(2026, 1, 1))
    result = run_dunning(db, actor=actor, as_of=date(2026, 1, 21))
    assert result["queued"] == 0
    assert result["skipped_opt_out"] == 2  # two stages, counted per stage
    assert result["skipped_no_recipient"] == 2
    assert list_notifications(db) == []


def test_invoice_issued_refuses_draft(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    customer = create_customer(db, actor=actor, name="Acme", email="a@example.com")
    invoice = create_invoice(db, actor=actor, customer_id=int(customer["id"]))
    with pytest.raises(StateError):
        queue_invoice_issued(db, actor=actor, invoice_id=int(invoice["id"]))


def test_due_reminders_inspection_and_quote(db: Database, actor: str) -> None:
    install_default_templates(db, actor=actor)
    customer = create_customer(db, actor=actor, name="Acme", email="a@example.com")
    create_component(
        db,
        actor=actor,
        sku="TUBE-48",
        name="Tube",
        category="tube",
        stock_total=50,
        weekly_hire_rate_cents=1000,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 2, 2),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-48", quantity=5)
    reserve_hire(db, actor=actor, hire_id=int(hire["id"]))
    dispatch_hire(db, actor=actor, hire_id=int(hire["id"]))
    quote = create_quote(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        valid_until=date(2026, 1, 10),
        hire_start_date=date(2026, 2, 1),
        hire_end_date=date(2026, 2, 15),
    )
    add_quote_line(db, actor=actor, quote_id=int(quote["id"]), sku="TUBE-48", quantity=5)
    send_quote(db, actor=actor, quote_id=int(quote["id"]), sent_on=date(2026, 1, 5))
    result = run_due_reminders(db, actor=actor, as_of=date(2026, 1, 5), within_days=7)
    # Inspection due from hire start (never inspected) + quote expiring.
    assert result["queued"] == 2
    templates = {n["template_code"] for n in list_notifications(db)}
    assert templates == {"inspection_due", "quote_expiring"}
    again = run_due_reminders(db, actor=actor, as_of=date(2026, 1, 5), within_days=7)
    assert again["queued"] == 0
    assert again["already_queued"] == 2
