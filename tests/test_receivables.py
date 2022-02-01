from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.invoicing import add_invoice_line, create_invoice, issue_invoice, void_invoice
from standfast.payments import issue_credit_note, record_payment
from standfast.receivables import (
    ageing_report,
    customer_statement,
    get_invoice,
    overdue_invoices,
)
from standfast.store import Database


@pytest.fixture
def customer(db: Database, actor: str) -> int:
    return int(create_customer(db, actor=actor, name="Acme Builders")["id"])


def issued_invoice(
    db: Database,
    actor: str,
    customer_id: int,
    *,
    amount_cents: int,
    issued_on: date = date(2026, 2, 1),
    terms_days: int = 30,
) -> int:
    invoice = create_invoice(
        db, actor=actor, customer_id=customer_id, payment_terms_days=terms_days
    )
    invoice_id = int(invoice["id"])
    add_invoice_line(
        db,
        actor=actor,
        invoice_id=invoice_id,
        description="Scaffold hire",
        quantity=1,
        unit_price_cents=amount_cents,
    )
    issue_invoice(db, actor=actor, invoice_id=invoice_id, issued_on=issued_on)
    return invoice_id


def test_partial_then_full_payment_transitions(db, actor, customer) -> None:
    invoice_id = issued_invoice(db, actor, customer, amount_cents=10_000)
    part = record_payment(
        db,
        actor=actor,
        invoice_id=invoice_id,
        amount_cents=4000,
        paid_on=date(2026, 2, 10),
        method="card",
        reference="CARD-991",
    )
    assert part["status"] == "part_paid"
    assert part["payment_state"] == "part_paid"
    assert part["paid_cents"] == 4000
    assert part["balance_cents"] == 6000
    assert part["payment"]["method"] == "card"
    assert part["payment"]["reference"] == "CARD-991"

    # Past the due date a part-paid invoice reads overdue, state retained.
    late = get_invoice(db, invoice_id, as_of=date(2026, 3, 10))
    assert late["status"] == "overdue"
    assert late["payment_state"] == "part_paid"

    full = record_payment(
        db, actor=actor, invoice_id=invoice_id, amount_cents=6000, paid_on=date(2026, 3, 11)
    )
    assert full["status"] == "paid"
    assert full["balance_cents"] == 0
    assert full["is_overdue"] is False

    shown = get_invoice(db, invoice_id)
    assert [payment["amount_cents"] for payment in shown["payments"]] == [4000, 6000]

    with pytest.raises(ConflictError) as raised:
        record_payment(db, actor=actor, invoice_id=invoice_id, amount_cents=1)
    assert raised.value.code == "payment_not_due"


def test_overpayment_is_refused_not_held_as_credit(db, actor, customer) -> None:
    invoice_id = issued_invoice(db, actor, customer, amount_cents=5000)
    with pytest.raises(ConflictError) as raised:
        record_payment(db, actor=actor, invoice_id=invoice_id, amount_cents=5001)
    assert raised.value.code == "payment_exceeds_balance"
    assert raised.value.exit_code == 1
    # Nothing was recorded; the balance is untouched.
    assert get_invoice(db, invoice_id)["balance_cents"] == 5000
    assert get_invoice(db, invoice_id)["payments"] == []

    record_payment(db, actor=actor, invoice_id=invoice_id, amount_cents=4999)
    with pytest.raises(ConflictError) as raised:
        record_payment(db, actor=actor, invoice_id=invoice_id, amount_cents=2)
    assert raised.value.code == "payment_exceeds_balance"


def test_payment_validation_and_state_rules(db, actor, customer) -> None:
    draft = create_invoice(db, actor=actor, customer_id=customer)
    add_invoice_line(
        db,
        actor=actor,
        invoice_id=int(draft["id"]),
        description="Work",
        quantity=1,
        unit_price_cents=1000,
    )
    with pytest.raises(StateError) as raised:
        record_payment(db, actor=actor, invoice_id=int(draft["id"]), amount_cents=1000)
    assert raised.value.code == "invoice_not_payable"
    with pytest.raises(StateError) as raised:
        issue_credit_note(
            db, actor=actor, invoice_id=int(draft["id"]), amount_cents=100, reason="Oops"
        )
    assert raised.value.code == "invoice_not_payable"

    void_invoice(db, actor=actor, invoice_id=int(draft["id"]), reason="Not needed")
    with pytest.raises(StateError) as raised:
        record_payment(db, actor=actor, invoice_id=int(draft["id"]), amount_cents=1000)
    assert raised.value.code == "invoice_not_payable"

    invoice_id = issued_invoice(db, actor, customer, amount_cents=2000)
    with pytest.raises(ValidationError) as raised:
        record_payment(db, actor=actor, invoice_id=invoice_id, amount_cents=0)
    assert raised.value.code == "payment_amount_invalid"
    with pytest.raises(ValidationError) as raised:
        record_payment(db, actor=actor, invoice_id=invoice_id, amount_cents=100, method="barter")
    assert raised.value.code == "method_invalid"
    with pytest.raises(ValidationError) as raised:
        record_payment(
            db, actor=actor, invoice_id=invoice_id, amount_cents=100, paid_on=date(2026, 1, 31)
        )
    assert raised.value.code == "payment_before_issue"
    with pytest.raises(NotFoundError) as raised:
        record_payment(db, actor=actor, invoice_id=999, amount_cents=100)
    assert raised.value.code == "invoice_not_found"


def test_credit_notes_settle_and_block_voiding(db, actor, customer) -> None:
    invoice_id = issued_invoice(db, actor, customer, amount_cents=8000)
    credited = issue_credit_note(
        db,
        actor=actor,
        invoice_id=invoice_id,
        amount_cents=3000,
        reason="Boards short-delivered",
        issued_on=date(2026, 2, 5),
    )
    assert credited["status"] == "part_paid"
    assert credited["credited_cents"] == 3000
    assert credited["balance_cents"] == 5000
    assert credited["credit_note"]["reference"] == "CN-000001"

    # Money has moved: voiding is no longer an option.
    with pytest.raises(StateError) as raised:
        void_invoice(db, actor=actor, invoice_id=invoice_id, reason="Start again")
    assert raised.value.code == "invoice_void_has_payments"

    with pytest.raises(ConflictError) as raised:
        issue_credit_note(
            db, actor=actor, invoice_id=invoice_id, amount_cents=5001, reason="Too much"
        )
    assert raised.value.code == "credit_note_exceeds_balance"
    with pytest.raises(ValidationError) as raised:
        issue_credit_note(db, actor=actor, invoice_id=invoice_id, amount_cents=0, reason="Zero")
    assert raised.value.code == "credit_note_amount_invalid"
    with pytest.raises(ValidationError):
        issue_credit_note(db, actor=actor, invoice_id=invoice_id, amount_cents=100, reason=" ")
    with pytest.raises(ValidationError) as raised:
        issue_credit_note(
            db,
            actor=actor,
            invoice_id=invoice_id,
            amount_cents=100,
            reason="Backdated",
            issued_on=date(2026, 1, 15),
        )
    assert raised.value.code == "credit_note_before_issue"

    settled = issue_credit_note(
        db, actor=actor, invoice_id=invoice_id, amount_cents=5000, reason="Goodwill write-off"
    )
    assert settled["status"] == "paid"
    assert settled["balance_cents"] == 0
    with pytest.raises(ConflictError) as raised:
        issue_credit_note(
            db, actor=actor, invoice_id=invoice_id, amount_cents=1, reason="More goodwill"
        )
    assert raised.value.code == "credit_note_not_due"


def test_ageing_bucket_boundaries(db, actor, customer) -> None:
    as_of = date(2026, 4, 1)
    # (due date via zero terms, amount) -- days overdue at as_of in comments.
    cases = [
        (date(2026, 4, 2), 100),  # not yet due: current
        (date(2026, 4, 1), 200),  # due today: current, not overdue
        (date(2026, 3, 31), 400),  # 1 day
        (date(2026, 3, 2), 800),  # 30 days: top of 1-30
        (date(2026, 3, 1), 1600),  # 31 days
        (date(2026, 1, 31), 3200),  # 60 days: top of 31-60
        (date(2026, 1, 30), 6400),  # 61 days
        (date(2026, 1, 1), 12800),  # 90 days: top of 61-90
        (date(2025, 12, 31), 25600),  # 91 days: 90+
    ]
    for due, amount in cases:
        issued_invoice(db, actor, customer, amount_cents=amount, issued_on=due, terms_days=0)
    # Settled, draft and void invoices carry no open balance.
    settled = issued_invoice(
        db, actor, customer, amount_cents=999, issued_on=date(2025, 12, 1), terms_days=0
    )
    record_payment(db, actor=actor, invoice_id=settled, amount_cents=999, paid_on=date(2025, 12, 2))
    draft = create_invoice(db, actor=actor, customer_id=customer)
    add_invoice_line(
        db,
        actor=actor,
        invoice_id=int(draft["id"]),
        description="Not issued",
        quantity=1,
        unit_price_cents=777,
    )
    voided = issued_invoice(
        db, actor, customer, amount_cents=555, issued_on=date(2025, 12, 1), terms_days=0
    )
    void_invoice(db, actor=actor, invoice_id=voided, reason="Duplicate")

    report = ageing_report(db, as_of=as_of)
    buckets = {bucket["bucket"]: bucket for bucket in report["buckets"]}
    assert buckets["current"] == {"bucket": "current", "invoice_count": 2, "balance_cents": 300}
    assert buckets["1-30"]["invoice_count"] == 2
    assert buckets["1-30"]["balance_cents"] == 1200
    assert buckets["31-60"]["balance_cents"] == 4800
    assert buckets["61-90"]["balance_cents"] == 19200
    assert buckets["90+"] == {"bucket": "90+", "invoice_count": 1, "balance_cents": 25600}
    assert report["invoice_count"] == 9
    assert report["total_balance_cents"] == 51100

    overdue = overdue_invoices(db, as_of=as_of)
    assert [invoice["days_overdue"] for invoice in overdue] == [91, 90, 61, 60, 31, 30, 1]
    assert overdue[0]["ageing_bucket"] == "90+"

    other = int(create_customer(db, actor=actor, name="Other")["id"])
    assert ageing_report(db, as_of=as_of, customer_id=other)["total_balance_cents"] == 0
    assert overdue_invoices(db, as_of=as_of, customer_id=other) == []
    with pytest.raises(NotFoundError) as raised:
        ageing_report(db, as_of=as_of, customer_id=999)
    assert raised.value.code == "customer_not_found"


def test_customer_statement_running_balance(db, actor, customer) -> None:
    first = issued_invoice(
        db, actor, customer, amount_cents=10_000, issued_on=date(2026, 2, 1), terms_days=30
    )
    second = issued_invoice(
        db, actor, customer, amount_cents=6000, issued_on=date(2026, 2, 15), terms_days=30
    )
    record_payment(
        db,
        actor=actor,
        invoice_id=first,
        amount_cents=10_000,
        paid_on=date(2026, 2, 20),
        reference="BANK-1",
    )
    issue_credit_note(
        db,
        actor=actor,
        invoice_id=second,
        amount_cents=1000,
        reason="Damaged board credit",
        issued_on=date(2026, 2, 18),
    )
    # Draft and void invoices never reach the statement.
    draft = create_invoice(db, actor=actor, customer_id=customer)
    add_invoice_line(
        db,
        actor=actor,
        invoice_id=int(draft["id"]),
        description="Pending",
        quantity=1,
        unit_price_cents=1234,
    )

    statement = customer_statement(db, customer)
    assert statement["customer_name"] == "Acme Builders"
    assert [(entry["kind"], entry["running_balance_cents"]) for entry in statement["entries"]] == [
        ("invoice", 10_000),
        ("invoice", 16_000),
        ("credit_note", 15_000),
        ("payment", 5000),
    ]
    assert statement["total_invoiced_cents"] == 16_000
    assert statement["total_paid_cents"] == 10_000
    assert statement["total_credited_cents"] == 1000
    assert statement["balance_cents"] == 5000
    assert statement["open_invoice_count"] == 1
    payment_entry = statement["entries"][-1]
    assert payment_entry["reference"] == "BANK-1"
    assert payment_entry["invoice_reference"] == "INV-000001"

    # As it stood before the payment landed.
    earlier = customer_statement(db, customer, as_of=date(2026, 2, 19))
    assert earlier["balance_cents"] == 15_000
    assert earlier["open_invoice_count"] == 2
    assert earlier["as_of"] == "2026-02-19"

    with pytest.raises(NotFoundError) as raised:
        customer_statement(db, 999)
    assert raised.value.code == "customer_not_found"
