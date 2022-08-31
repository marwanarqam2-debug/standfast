"""Hire/quote/invoice/statement documents from seeded records."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_analytics_revenue import seed

from standfast.documents.builders import (
    hire_contract_document,
    invoice_document,
    quote_document,
    statement_document,
)
from standfast.documents.core import render_html, render_text
from standfast.quotes import add_quote_line, create_quote
from standfast.store import Database


def test_hire_contract_document(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    document = hire_contract_document(db, ids["hire"], issued_on=date(2026, 1, 5))
    text = render_text(document)
    assert "Hire Contract Summary" in text
    assert "BOARD-225" in text and "44.00" in text  # hire total ex-tax
    assert "Deposit held: 10.00" in text
    assert "Acme" in text


def test_quote_and_invoice_documents(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    quote = create_quote(
        db,
        actor=actor,
        customer_id=ids["acme"],
        valid_until=date(2026, 2, 28),
        hire_start_date=date(2026, 3, 2),
        hire_end_date=date(2026, 3, 16),
        tax_rate_basis_points=2000,
        deposit_cents=500,
    )
    add_quote_line(db, actor=actor, quote_id=int(quote["id"]), sku="BOARD-225", quantity=10)
    text = render_text(quote_document(db, int(quote["id"]), issued_on=date(2026, 1, 10)))
    assert "Valid until: 2026-02-28" in text
    assert "Subtotal: 24.00" in text
    assert "Tax (20%): 4.80" in text
    assert "Total due including deposit: 33.80" in text

    invoice_text = render_text(invoice_document(db, 1, issued_on=date(2026, 2, 15)))
    assert "Deposit applied: -10.00" in invoice_text
    assert "Balance due: 22.80" in invoice_text
    assert "Payments received" in invoice_text
    assert "<table>" in render_html(invoice_document(db, 1))


def test_statement_document(db: Database, actor: str) -> None:
    ids = seed(db, actor)
    document = statement_document(db, ids["acme"], as_of=date(2026, 3, 31))
    text = render_text(document)
    assert "Statement of Account" in text
    assert "Balance due: 22.80" in text
    assert "invoice" in text and "payment" in text


def test_handover_certificate(db: Database, actor: str) -> None:
    from standfast.documents.operations import handover_certificate_document
    from standfast.errors import StateError
    from standfast.inspections import record_inspection

    ids = seed(db, actor)
    with pytest.raises(StateError):
        handover_certificate_document(db, hire_id=ids["hire"])
    inspection = record_inspection(
        db,
        actor=actor,
        hire_id=ids["hire"],
        inspected_on=date(2026, 1, 12),
        result="advisory",
        defects=[("Guardrail loose <b>bay 2</b>", "major")],
    )
    document = handover_certificate_document(db, hire_id=ids["hire"])
    text = render_text(document)
    assert "Handover Certificate" in text
    assert "Result: advisory" in text
    assert "Next inspection due: 2026-01-19" in text
    assert "Guardrail loose" in text
    assert "Signed (inspector)" in text
    by_id = handover_certificate_document(db, inspection_id=int(inspection["id"]))
    assert by_id["reference"] == document["reference"]
    assert "&lt;b&gt;" in render_html(document)
