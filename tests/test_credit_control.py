from __future__ import annotations

from datetime import date

import pytest

from standfast.analytics.core import customer_exposure
from standfast.catalogue import create_component, create_customer, set_customer_status
from standfast.errors import ConflictError, ValidationError
from standfast.hire_invoicing import create_invoice_from_hire
from standfast.hire_returns import return_items
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.invoicing import add_invoice_line, create_invoice, issue_invoice, void_invoice
from standfast.payments import record_payment
from standfast.store import Database


def seed_component(db: Database, actor: str) -> None:
    create_component(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        name="Steel tube 3.0 m",
        category="tube",
        stock_total=500,
        weekly_hire_rate_cents=100,
        replacement_cost_cents=1800,
    )


def draft_hire(db: Database, actor: str, customer_id: int, quantity: int) -> int:
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=date(2026, 2, 2),
        expected_end_date=date(2026, 2, 9),
    )
    add_line(db, actor=actor, hire_id=int(hire["id"]), sku="TUBE-48-3M", quantity=quantity)
    return int(hire["id"])


def manual_invoice(db: Database, actor: str, customer_id: int, amount_cents: int) -> int:
    invoice = create_invoice(db, actor=actor, customer_id=customer_id, payment_terms_days=30)
    add_invoice_line(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        description="Previous hire",
        quantity=1,
        unit_price_cents=amount_cents,
    )
    return int(invoice["id"])


def test_unpaid_invoices_consume_credit_headroom(db, actor) -> None:
    seed_component(db, actor)
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=10_000)
    customer_id = int(customer["id"])
    invoice_id = manual_invoice(db, actor, customer_id, 9500)
    issue_invoice(db, actor=actor, invoice_id=invoice_id, issued_on=date(2026, 1, 5))

    # The hire alone (10 x 100 x 1 week) fits the limit; with 9500 owed
    # it does not.
    hire_id = draft_hire(db, actor, customer_id, quantity=10)
    with pytest.raises(ConflictError) as raised:
        reserve_hire(db, actor=actor, hire_id=hire_id)
    assert raised.value.code == "credit_limit_exceeded"
    assert "9500" in raised.value.message

    # Paying down to 8999 owed leaves room for the 1000 hire.
    record_payment(
        db, actor=actor, invoice_id=invoice_id, amount_cents=501, paid_on=date(2026, 1, 20)
    )
    reserved = reserve_hire(db, actor=actor, hire_id=hire_id)
    assert reserved["status"] == "reserved"


def test_draft_and_void_invoices_do_not_block_reservation(db, actor) -> None:
    seed_component(db, actor)
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=2000)
    customer_id = int(customer["id"])

    draft_id = manual_invoice(db, actor, customer_id, 999_999)
    hire_id = draft_hire(db, actor, customer_id, quantity=10)
    assert reserve_hire(db, actor=actor, hire_id=hire_id)["status"] == "reserved"

    issue_invoice(db, actor=actor, invoice_id=draft_id, issued_on=date(2026, 1, 5))
    second_hire = draft_hire(db, actor, customer_id, quantity=10)
    with pytest.raises(ConflictError) as raised:
        reserve_hire(db, actor=actor, hire_id=second_hire)
    assert raised.value.code == "credit_limit_exceeded"

    void_invoice(db, actor=actor, invoice_id=draft_id, reason="Raised in error")
    assert reserve_hire(db, actor=actor, hire_id=second_hire)["status"] == "reserved"


def test_refund_due_does_not_create_credit_headroom(db, actor) -> None:
    seed_component(db, actor)
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=1000)
    customer_id = int(customer["id"])
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 12),
        deposit_cents=100_000,
    )
    hire_id = int(hire["id"])
    add_line(db, actor=actor, hire_id=hire_id, sku="TUBE-48-3M", quantity=10)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    dispatch_hire(db, actor=actor, hire_id=hire_id)
    return_items(
        db,
        actor=actor,
        hire_id=hire_id,
        sku="TUBE-48-3M",
        returned=10,
        return_date=date(2026, 1, 11),
    )
    invoice = create_invoice_from_hire(db, actor=actor, hire_id=hire_id)
    assert invoice["total_cents"] == 1000 - 100_000
    issue_invoice(db, actor=actor, invoice_id=int(invoice["id"]), issued_on=date(2026, 1, 12))

    # The yard owes this customer a large refund, but that is not a
    # credit line: a hire over the limit is still refused.
    big_hire = draft_hire(db, actor, customer_id, quantity=20)
    with pytest.raises(ConflictError) as raised:
        reserve_hire(db, actor=actor, hire_id=big_hire)
    assert raised.value.code == "credit_limit_exceeded"


def test_customer_exposure_report(db, actor) -> None:
    seed_component(db, actor)
    acme = create_customer(
        db, actor=actor, name="Acme", credit_limit_cents=10_000, payment_terms_days=14
    )
    acme_id = int(acme["id"])
    assert acme["payment_terms_days"] == 14
    create_customer(db, actor=actor, name="No Limit Ltd")

    hire_id = draft_hire(db, actor, acme_id, quantity=10)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    invoice_id = manual_invoice(db, actor, acme_id, 6000)
    issue_invoice(db, actor=actor, invoice_id=invoice_id, issued_on=date(2026, 1, 5))
    record_payment(
        db, actor=actor, invoice_id=invoice_id, amount_cents=1000, paid_on=date(2026, 1, 20)
    )
    manual_invoice(db, actor, acme_id, 2500)  # stays draft

    exposure = {row["customer_name"]: row for row in customer_exposure(db, as_of=date(2026, 3, 1))}
    row = exposure["Acme"]
    assert row["credit_limit_cents"] == 10_000
    assert row["payment_terms_days"] == 14
    assert row["live_hires"] == 1
    assert row["live_hire_value_cents"] == 1000
    assert row["unpaid_invoice_count"] == 1
    assert row["unpaid_balance_cents"] == 5000
    assert row["overdue_balance_cents"] == 5000  # due 4 Feb, still open 1 Mar
    assert row["draft_invoice_count"] == 1
    assert row["draft_invoice_total_cents"] == 2500
    assert row["total_exposure_cents"] == 6000
    assert row["credit_headroom_cents"] == 4000
    assert row["over_credit_limit"] is False

    no_limit = exposure["No Limit Ltd"]
    assert no_limit["total_exposure_cents"] == 0
    assert no_limit["credit_headroom_cents"] is None
    assert no_limit["over_credit_limit"] is False


def test_exposure_flags_over_limit_customer(db, actor) -> None:
    customer = create_customer(db, actor=actor, name="Acme", credit_limit_cents=1000)
    invoice_id = manual_invoice(db, actor, int(customer["id"]), 1500)
    issue_invoice(db, actor=actor, invoice_id=invoice_id, issued_on=date(2026, 1, 5))
    row = customer_exposure(db, as_of=date(2026, 1, 6))[0]
    assert row["total_exposure_cents"] == 1500
    assert row["credit_headroom_cents"] == -500
    assert row["over_credit_limit"] is True
    assert row["overdue_balance_cents"] == 0


def test_customer_terms_validation_and_invoice_snapshot(db, actor) -> None:
    with pytest.raises(ValidationError) as raised:
        create_customer(db, actor=actor, name="Slow", payment_terms_days=366)
    assert raised.value.code == "payment_terms_invalid"
    customer = create_customer(db, actor=actor, name="Prompt", payment_terms_days=7)
    invoice = create_invoice(db, actor=actor, customer_id=int(customer["id"]))
    assert invoice["payment_terms_days"] == 7
    overridden = create_invoice(
        db, actor=actor, customer_id=int(customer["id"]), payment_terms_days=0
    )
    assert overridden["payment_terms_days"] == 0


def test_customer_cannot_close_with_unpaid_invoices(db, actor) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    customer_id = int(customer["id"])
    invoice_id = manual_invoice(db, actor, customer_id, 3000)
    issue_invoice(db, actor=actor, invoice_id=invoice_id, issued_on=date(2026, 1, 5))
    with pytest.raises(ConflictError) as raised:
        set_customer_status(db, actor=actor, customer_id=customer_id, status="closed")
    assert raised.value.code == "customer_has_unpaid_invoices"

    record_payment(
        db, actor=actor, invoice_id=invoice_id, amount_cents=3000, paid_on=date(2026, 1, 20)
    )
    closed = set_customer_status(db, actor=actor, customer_id=customer_id, status="closed")
    assert closed["status"] == "closed"
