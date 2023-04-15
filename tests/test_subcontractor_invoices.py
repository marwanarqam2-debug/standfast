"""Subcontractor invoices: three-way match boundaries, payment flow."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_subcontractor_work import seed

from standfast.errors import ConflictError, StateError
from standfast.store import Database
from standfast.subcontractor_invoices import (
    approve_invoice,
    match_invoice,
    pay_invoice,
    receive_invoice,
    reject_invoice,
)
from standfast.subcontractor_reports import (
    subcontractor_expiry_report,
    subcontractor_spend_report,
)
from standfast.subcontractor_work import complete_work_order, issue_work_order


def _completed_order(db: Database, actor: str) -> int:
    sub_id, hire_id = seed(db, actor)
    order = issue_work_order(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        description="erect",
        agreed_price_cents=150_000,
        scheduled_date=date(2026, 2, 3),
        hire_id=hire_id,
    )
    complete_work_order(
        db, actor="pat", work_order_id=int(order["id"]), completed_on=date(2026, 2, 5)
    )
    return int(order["id"])


def _invoice(db: Database, actor: str, order_id: int, amount: int = 150_000) -> dict:
    return receive_invoice(
        db,
        actor=actor,
        work_order_id=order_id,
        their_reference="INV-9",
        amount_cents=amount,
        received_on=date(2026, 2, 10),
        due_on=date(2026, 3, 12),
    )


def test_match_approve_pay(db: Database, actor: str) -> None:
    order_id = _completed_order(db, actor)
    invoice = _invoice(db, actor, order_id)
    assert invoice["reference"] == "SIN-000001"
    with pytest.raises(ConflictError):
        _invoice(db, actor, order_id)
    matched = match_invoice(db, actor=actor, invoice_id=invoice["id"])
    assert matched["status"] == "matched"
    assert matched["match_variance_cents"] == 0
    with pytest.raises(StateError):
        approve_invoice(db, actor=actor, invoice_id=invoice["id"])
    approved = approve_invoice(db, actor="pat", invoice_id=invoice["id"])
    assert approved["status"] == "approved"
    paid = pay_invoice(db, actor=actor, invoice_id=invoice["id"], paid_on=date(2026, 3, 1))
    assert paid["status"] == "paid"


def test_variance_beyond_tolerance_disputes(db: Database, actor: str) -> None:
    order_id = _completed_order(db, actor)
    invoice = _invoice(db, actor, order_id, amount=155_000)
    disputed = match_invoice(db, actor=actor, invoice_id=invoice["id"], tolerance_cents=4_999)
    assert disputed["status"] == "disputed"
    assert disputed["match_variance_cents"] == 5_000
    matched = match_invoice(db, actor=actor, invoice_id=invoice["id"], tolerance_cents=5_000)
    assert matched["status"] == "matched"


def test_unsigned_work_disputes(db: Database, actor: str) -> None:
    sub_id, hire_id = seed(db, actor)
    order = issue_work_order(
        db,
        actor=actor,
        subcontractor_id=sub_id,
        description="erect",
        agreed_price_cents=150_000,
        scheduled_date=date(2026, 2, 3),
        hire_id=hire_id,
    )
    invoice = _invoice(db, actor, int(order["id"]))
    disputed = match_invoice(db, actor=actor, invoice_id=invoice["id"])
    assert disputed["status"] == "disputed"
    assert "not signed off" in disputed["dispute_reason"]
    rejected = reject_invoice(db, actor=actor, invoice_id=invoice["id"], reason="no sign-off")
    assert rejected["status"] == "rejected"


def test_spend_and_expiry_reports(db: Database, actor: str) -> None:
    order_id = _completed_order(db, actor)
    invoice = _invoice(db, actor, order_id)
    match_invoice(db, actor=actor, invoice_id=invoice["id"])
    approve_invoice(db, actor="pat", invoice_id=invoice["id"])
    pay_invoice(db, actor=actor, invoice_id=invoice["id"], paid_on=date(2026, 3, 1))
    rows = subcontractor_spend_report(db, year=2026)
    assert len(rows) == 1
    assert rows[0]["committed_cents"] == 150_000
    assert rows[0]["paid_cents"] == 150_000
    expiry = subcontractor_expiry_report(db, as_of=date(2026, 12, 15), within_days=30)
    assert [row["document"] for row in expiry] == ["insurance"]
