from __future__ import annotations

from datetime import date

import pytest

from standfast.analytics.core import audit_trail
from standfast.billing import tax_cents
from standfast.catalogue import create_component, create_customer
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.hire_invoicing import create_invoice_from_hire
from standfast.hire_returns import return_items
from standfast.hires import (
    add_line,
    cancel_hire,
    create_hire,
    dispatch_hire,
    reserve_hire,
)
from standfast.invoicing import (
    add_invoice_line,
    create_invoice,
    issue_invoice,
    remove_invoice_line,
    void_invoice,
)
from standfast.receivables import get_invoice, list_invoices
from standfast.store import Database


@pytest.fixture
def customer(db: Database, actor: str) -> int:
    row = create_customer(db, actor=actor, name="Acme Builders", credit_limit_cents=1_000_000)
    return int(row["id"])


def returned_hire(db: Database, actor: str, customer_id: int, *, deposit_cents: int = 5000) -> int:
    """10 tubes at 0.85/week for two weeks; 7 back, 2 damaged, 1 lost."""
    create_component(
        db,
        actor=actor,
        sku="TUBE-48-3M",
        name="Steel tube 3.0 m",
        category="tube",
        stock_total=100,
        weekly_hire_rate_cents=85,
        replacement_cost_cents=1800,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer_id,
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 19),
        deposit_cents=deposit_cents,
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
        returned=7,
        damaged=2,
        lost=1,
        return_date=date(2026, 1, 18),
    )
    return hire_id


def test_tax_rounds_half_up_on_the_subtotal() -> None:
    assert tax_cents(0, 2000) == 0
    assert tax_cents(10_000, 2000) == 2000
    assert tax_cents(1050, 500) == 53  # 52.5 rounds up, never to even
    assert tax_cents(1049, 500) == 52  # 52.45 rounds down
    assert tax_cents(1, 5000) == 1  # half a cent rounds up to a cent
    assert tax_cents(999, 2000) == 200  # 199.8
    with pytest.raises(ValidationError) as raised:
        tax_cents(100, 10_001)
    assert raised.value.code == "tax_rate_invalid"
    with pytest.raises(ValidationError):
        tax_cents(-1, 2000)


def test_tax_does_not_depend_on_how_lines_are_split(db, actor, customer) -> None:
    whole = create_invoice(db, actor=actor, customer_id=customer, tax_rate_basis_points=500)
    add_invoice_line(
        db,
        actor=actor,
        invoice_id=int(whole["id"]),
        description="Work",
        quantity=1,
        unit_price_cents=1050,
    )
    split = create_invoice(db, actor=actor, customer_id=customer, tax_rate_basis_points=500)
    for _ in range(2):
        add_invoice_line(
            db,
            actor=actor,
            invoice_id=int(split["id"]),
            description="Half the work",
            quantity=1,
            unit_price_cents=525,
        )
    whole_now = get_invoice(db, int(whole["id"]))
    split_now = get_invoice(db, int(split["id"]))
    # Per-line rounding would tax the split invoice 27 + 27 = 54.
    assert whole_now["tax_cents"] == split_now["tax_cents"] == 53
    assert whole_now["total_cents"] == split_now["total_cents"] == 1103


def test_manual_invoice_lifecycle_and_totals(db, actor, customer) -> None:
    invoice = create_invoice(db, actor=actor, customer_id=customer, tax_rate_basis_points=2000)
    assert invoice["reference"] == "INV-000001"
    assert invoice["status"] == "draft"
    assert invoice["payment_terms_days"] == 30  # snapshotted from the customer
    invoice_id = int(invoice["id"])

    with pytest.raises(ValidationError) as raised:
        issue_invoice(db, actor=actor, invoice_id=invoice_id, issued_on=date(2026, 2, 1))
    assert raised.value.code == "invoice_no_lines"

    add_invoice_line(
        db,
        actor=actor,
        invoice_id=invoice_id,
        description="Delivery and collection",
        quantity=2,
        unit_price_cents=4500,
        kind="transport",
    )
    invoice = add_invoice_line(
        db,
        actor=actor,
        invoice_id=invoice_id,
        description="Extra boards, weekly",
        quantity=10,
        weeks=3,
        unit_price_cents=120,
    )
    assert invoice["subtotal_cents"] == 9000 + 3600
    assert invoice["tax_cents"] == 2520
    assert invoice["total_cents"] == 15120
    assert invoice["balance_cents"] == 15120

    transport_line = invoice["lines"][0]
    invoice = remove_invoice_line(
        db, actor=actor, invoice_id=invoice_id, line_id=int(transport_line["id"])
    )
    assert invoice["subtotal_cents"] == 3600
    with pytest.raises(NotFoundError) as raised:
        remove_invoice_line(db, actor=actor, invoice_id=invoice_id, line_id=999)
    assert raised.value.code == "invoice_line_not_found"

    issued = issue_invoice(db, actor=actor, invoice_id=invoice_id, issued_on=date(2026, 2, 1))
    assert issued["status"] == "issued"
    assert issued["payment_state"] == "unpaid"
    assert issued["issued_on"] == "2026-02-01"
    assert issued["due_on"] == "2026-03-03"  # 30 days of terms
    assert issued["is_overdue"] is False

    # Lines lock at issue; issuing twice is a state error.
    with pytest.raises(StateError) as raised:
        add_invoice_line(
            db,
            actor=actor,
            invoice_id=invoice_id,
            description="Late extra",
            quantity=1,
            unit_price_cents=100,
        )
    assert raised.value.code == "invoice_lines_locked"
    with pytest.raises(StateError) as raised:
        issue_invoice(db, actor=actor, invoice_id=invoice_id)
    assert raised.value.code == "invoice_transition_invalid"

    # Overdue is derived from the due date, boundary-exact.
    assert get_invoice(db, invoice_id, as_of=date(2026, 3, 3))["status"] == "issued"
    overdue = get_invoice(db, invoice_id, as_of=date(2026, 3, 4))
    assert overdue["status"] == "overdue"
    assert overdue["payment_state"] == "unpaid"
    assert overdue["is_overdue"] is True
    assert [row["id"] for row in list_invoices(db, status="overdue", as_of=date(2026, 3, 4))] == [
        invoice_id
    ]

    voided = void_invoice(
        db, actor=actor, invoice_id=invoice_id, reason="Raised in error", voided_on=date(2026, 3, 5)
    )
    assert voided["status"] == "void"
    assert voided["balance_cents"] == 0
    assert voided["void_reason"] == "Raised in error"
    with pytest.raises(StateError):
        void_invoice(db, actor=actor, invoice_id=invoice_id, reason="Again")

    actions = [row["action"] for row in audit_trail(db, entity_type="invoice", limit=20)]
    for expected in ("invoice.create", "invoice.line_add", "invoice.issue", "invoice.void"):
        assert expected in actions


def test_invoice_validation_errors(db, actor, customer) -> None:
    with pytest.raises(NotFoundError) as raised:
        create_invoice(db, actor=actor, customer_id=999)
    assert raised.value.code == "customer_not_found"
    with pytest.raises(ValidationError) as raised:
        create_invoice(db, actor=actor, customer_id=customer, tax_rate_basis_points=-1)
    assert raised.value.code == "tax_rate_invalid"
    with pytest.raises(ValidationError) as raised:
        create_invoice(db, actor=actor, customer_id=customer, payment_terms_days=366)
    assert raised.value.code == "payment_terms_invalid"
    with pytest.raises(NotFoundError) as raised:
        get_invoice(db, 999)
    assert raised.value.code == "invoice_not_found"
    with pytest.raises(ValidationError) as raised:
        list_invoices(db, status="pending")
    assert raised.value.code == "status_invalid"

    invoice = create_invoice(db, actor=actor, customer_id=customer)
    invoice_id = int(invoice["id"])
    # Hire/damage/loss lines cannot be fabricated by hand.
    with pytest.raises(ValidationError) as raised:
        add_invoice_line(
            db,
            actor=actor,
            invoice_id=invoice_id,
            description="Damage",
            quantity=1,
            unit_price_cents=100,
            kind="damage",
        )
    assert raised.value.code == "invoice_line_kind_invalid"
    with pytest.raises(ValidationError):
        add_invoice_line(
            db,
            actor=actor,
            invoice_id=invoice_id,
            description="Work",
            quantity=0,
            unit_price_cents=100,
        )
    with pytest.raises(ValidationError):
        add_invoice_line(
            db,
            actor=actor,
            invoice_id=invoice_id,
            description="Work",
            quantity=1,
            unit_price_cents=-5,
        )
    with pytest.raises(ValidationError) as raised:
        void_invoice(db, actor=actor, invoice_id=invoice_id, reason="  ")
    assert raised.value.code == "text_blank"


def test_invoice_from_returned_hire_exact_cents(db, actor, customer) -> None:
    hire_id = returned_hire(db, actor, customer)
    invoice = create_invoice_from_hire(db, actor=actor, hire_id=hire_id, tax_rate_basis_points=2000)
    assert invoice["customer_id"] == customer
    assert invoice["hire_reference"] == "SF-000001"
    assert invoice["weeks"] == 2  # 5 Jan to 18 Jan actual return is 13 days
    by_kind = {line["kind"]: line for line in invoice["lines"]}
    assert by_kind["hire"]["quantity"] == 10
    assert by_kind["hire"]["weeks"] == 2
    assert by_kind["hire"]["unit_price_cents"] == 85
    assert by_kind["hire"]["amount_cents"] == 1700
    assert by_kind["damage"]["quantity"] == 2
    assert by_kind["damage"]["amount_cents"] == 3600
    assert by_kind["loss"]["quantity"] == 1
    assert by_kind["loss"]["amount_cents"] == 1800
    assert all(line["hire_line_id"] is not None for line in invoice["lines"])
    assert invoice["subtotal_cents"] == 7100
    assert invoice["tax_cents"] == 1420
    assert invoice["deposit_applied_cents"] == 5000
    assert invoice["total_cents"] == 3520

    # A second live invoice for the same hire would double-charge damage.
    with pytest.raises(ConflictError) as raised:
        create_invoice_from_hire(db, actor=actor, hire_id=hire_id)
    assert raised.value.code == "invoice_hire_already_invoiced"
    assert raised.value.exit_code == 1

    # Voiding frees the hire to be re-invoiced, deposit optional.
    void_invoice(db, actor=actor, invoice_id=int(invoice["id"]), reason="Wrong tax rate")
    again = create_invoice_from_hire(db, actor=actor, hire_id=hire_id, apply_deposit=False)
    assert again["deposit_applied_cents"] == 0
    assert again["total_cents"] == 7100


def test_invoice_from_hire_uses_expected_period_until_return(db, actor, customer) -> None:
    create_component(
        db,
        actor=actor,
        sku="BD-13",
        name="Scaffold board",
        category="board",
        stock_total=50,
        weekly_hire_rate_cents=60,
        replacement_cost_cents=900,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer,
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 26),
    )
    hire_id = int(hire["id"])
    add_line(db, actor=actor, hire_id=hire_id, sku="BD-13", quantity=20)

    # Draft hires promise nothing and cannot be billed.
    with pytest.raises(StateError) as raised:
        create_invoice_from_hire(db, actor=actor, hire_id=hire_id)
    assert raised.value.code == "invoice_hire_not_billable"

    reserve_hire(db, actor=actor, hire_id=hire_id)
    invoice = create_invoice_from_hire(db, actor=actor, hire_id=hire_id)
    assert invoice["weeks"] == 3
    assert invoice["total_cents"] == 20 * 60 * 3
    assert [line["kind"] for line in invoice["lines"]] == ["hire"]


def test_cancelled_hire_and_customer_mismatch_cannot_be_invoiced(db, actor, customer) -> None:
    other = create_customer(db, actor=actor, name="Other Builders")
    create_component(db, actor=actor, sku="BD-13", name="Board", category="board", stock_total=10)
    hire = create_hire(
        db,
        actor=actor,
        customer_id=customer,
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 12),
    )
    hire_id = int(hire["id"])
    add_line(db, actor=actor, hire_id=hire_id, sku="BD-13", quantity=5)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    with pytest.raises(ValidationError) as raised:
        create_invoice(db, actor=actor, customer_id=int(other["id"]), hire_id=hire_id)
    assert raised.value.code == "invoice_hire_customer_mismatch"

    cancel_hire(db, actor=actor, hire_id=hire_id)
    with pytest.raises(StateError) as raised:
        create_invoice_from_hire(db, actor=actor, hire_id=hire_id)
    assert raised.value.code == "invoice_hire_not_billable"
    with pytest.raises(NotFoundError) as raised:
        create_invoice_from_hire(db, actor=actor, hire_id=999)
    assert raised.value.code == "hire_not_found"


def test_deposit_larger_than_charges_is_a_refund_due(db, actor, customer) -> None:
    hire_id = returned_hire(db, actor, customer, deposit_cents=100_000)
    invoice = create_invoice_from_hire(db, actor=actor, hire_id=hire_id)
    assert invoice["subtotal_cents"] == 7100
    assert invoice["total_cents"] == 7100 - 100_000
    issued = issue_invoice(
        db, actor=actor, invoice_id=int(invoice["id"]), issued_on=date(2026, 1, 20)
    )
    # Nothing is owed; the negative balance is the refund due, uncapped.
    assert issued["status"] == "paid"
    assert issued["balance_cents"] == -92_900
    assert issued["is_overdue"] is False
