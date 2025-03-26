"""Disputes: lifecycle, segregation, credit/write-off, dunning pause."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.audit_analytics import segregation_report
from standfast.catalogue import create_customer
from standfast.disputes import (
    add_evidence,
    dispute_ageing,
    dispute_summary,
    get_dispute,
    list_disputes,
    open_dispute,
    reject_dispute,
    resolve_credit,
    resolve_writeoff,
    start_review,
    withdraw_dispute,
)
from standfast.documents.core import render_text
from standfast.documents.dispute import dispute_document
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.invoicing import add_invoice_line, create_invoice, issue_invoice
from standfast.notification_generators import run_dunning
from standfast.notification_templates import install_default_templates
from standfast.receivables import get_invoice
from standfast.store import Database

ISSUED = date(2026, 12, 1)


@pytest.fixture
def invoice(db: Database, actor: str) -> dict:
    customer = create_customer(
        db, actor=actor, name="Acme", email="acme@example.com", payment_terms_days=7
    )
    row = create_invoice(db, actor=actor, customer_id=int(customer["id"]))
    add_invoice_line(
        db,
        actor=actor,
        invoice_id=int(row["id"]),
        description="Hire charges",
        quantity=1,
        unit_price_cents=100_000,
    )
    return issue_invoice(db, actor=actor, invoice_id=int(row["id"]), issued_on=ISSUED)


def test_open_validates_amount_and_link(db: Database, actor: str, invoice: dict) -> None:
    with pytest.raises(ValidationError):
        open_dispute(db, actor=actor, amount_cents=100, reason="x", opened_on=ISSUED)
    with pytest.raises(ConflictError) as raised:
        open_dispute(
            db,
            actor=actor,
            invoice_id=int(invoice["id"]),
            amount_cents=100_001,
            reason="too much",
            opened_on=date(2026, 12, 2),
        )
    assert raised.value.code == "dispute_exceeds_balance"
    dispute = open_dispute(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        amount_cents=40_000,
        reason="damaged boards charged twice",
        opened_on=date(2026, 12, 2),
    )
    assert dispute["reference"] == "DSP-000001"
    assert dispute["customer_name"] == "Acme"
    assert dispute["status"] == "open"


def test_evidence_review_and_segregated_credit(db: Database, actor: str, invoice: dict) -> None:
    dispute = open_dispute(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        amount_cents=40_000,
        reason="query",
        opened_on=date(2026, 12, 2),
    )
    add_evidence(
        db, actor=actor, dispute_id=int(dispute["id"]), kind="customer_message", body="see photo"
    )
    assert start_review(db, actor=actor, dispute_id=int(dispute["id"]))["status"] == "under_review"
    with pytest.raises(ConflictError) as raised:
        resolve_credit(
            db, actor=actor, dispute_id=int(dispute["id"]), resolved_on=date(2026, 12, 5)
        )
    assert raised.value.code == "dispute_resolution_segregated"
    resolved = resolve_credit(
        db, actor="pat", dispute_id=int(dispute["id"]), resolved_on=date(2026, 12, 5)
    )
    assert resolved["status"] == "resolved_credit"
    assert resolved["credit_note_id"] is not None
    after = get_invoice(db, int(invoice["id"]), as_of=date(2026, 12, 5))
    assert after["balance_cents"] == 60_000
    with pytest.raises(StateError):
        add_evidence(db, actor=actor, dispute_id=int(dispute["id"]), kind="note", body="late")
    assert len(get_dispute(db, int(dispute["id"]))["evidence"]) == 1


def test_writeoff_reject_withdraw(db: Database, actor: str, invoice: dict) -> None:
    first = open_dispute(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        amount_cents=10_000,
        reason="goodwill",
        opened_on=date(2026, 12, 2),
    )
    resolved = resolve_writeoff(
        db, actor="pat", dispute_id=int(first["id"]), resolved_on=date(2026, 12, 3)
    )
    assert resolved["status"] == "resolved_writeoff"
    assert get_invoice(db, int(invoice["id"]), as_of=date(2026, 12, 3))["balance_cents"] == 90_000
    second = open_dispute(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        amount_cents=5_000,
        reason="query",
        opened_on=date(2026, 12, 3),
    )
    rejected = reject_dispute(
        db, actor="pat", dispute_id=int(second["id"]), resolved_on=date(2026, 12, 4)
    )
    assert rejected["credit_note_id"] is None
    third = open_dispute(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        amount_cents=1_000,
        reason="query",
        opened_on=date(2026, 12, 4),
    )
    with pytest.raises(ConflictError):
        withdraw_dispute(
            db, actor="pat", dispute_id=int(third["id"]), resolved_on=date(2026, 12, 4)
        )
    withdrawn = withdraw_dispute(
        db, actor=actor, dispute_id=int(third["id"]), resolved_on=date(2026, 12, 4)
    )
    assert withdrawn["status"] == "withdrawn"
    assert len(list_disputes(db, invoice_id=int(invoice["id"]))) == 3


def test_dunning_pauses_while_disputed(db: Database, actor: str, invoice: dict) -> None:
    install_default_templates(db, actor=actor)
    # due 2026-12-08; on 2026-12-20 it is 12 days overdue (7-day stage)
    result = run_dunning(db, actor=actor, as_of=date(2026, 12, 20))
    assert result["queued"] == 1
    assert result["paused_disputed"] == 0
    dispute = open_dispute(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        amount_cents=40_000,
        reason="query",
        opened_on=date(2026, 12, 20),
    )
    # 14-day stage falls due while disputed: paused, not queued
    result = run_dunning(db, actor=actor, as_of=date(2026, 12, 23))
    assert result["queued"] == 0
    assert result["paused_disputed"] == 1
    reject_dispute(db, actor="pat", dispute_id=int(dispute["id"]), resolved_on=date(2026, 12, 23))
    result = run_dunning(db, actor=actor, as_of=date(2026, 12, 23))
    assert result["queued"] == 1  # the missed 14-day stage queues now
    assert result["paused_disputed"] == 0


def test_ageing_buckets(db: Database, actor: str, invoice: dict) -> None:
    open_dispute(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        amount_cents=40_000,
        reason="query",
        opened_on=date(2026, 12, 2),
    )
    ageing = dispute_ageing(db, as_of=date(2026, 12, 20))
    assert ageing["open_count"] == 1
    assert ageing["open_amount_cents"] == 40_000
    assert ageing["buckets"]["8_30"]["count"] == 1
    assert ageing["buckets"]["8_30"]["disputes"][0]["age_days"] == 18


def test_summary_uphold_rate(db: Database, actor: str, invoice: dict) -> None:
    empty = dispute_summary(db, as_of=date(2026, 12, 20))
    assert empty["uphold_rate_bp"] is None
    first = open_dispute(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        amount_cents=10_000,
        reason="query",
        opened_on=date(2026, 12, 2),
    )
    resolve_credit(db, actor="pat", dispute_id=int(first["id"]), resolved_on=date(2026, 12, 3))
    second = open_dispute(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        amount_cents=5_000,
        reason="query",
        opened_on=date(2026, 12, 3),
    )
    reject_dispute(db, actor="pat", dispute_id=int(second["id"]), resolved_on=date(2026, 12, 4))
    open_dispute(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        amount_cents=1_000,
        reason="query",
        opened_on=date(2026, 12, 10),
    )
    summary = dispute_summary(db, as_of=date(2026, 12, 20))
    assert summary["uphold_rate_bp"] == 5000
    assert summary["decided_count"] == 2
    assert summary["open_amount_cents"] == 1_000
    assert summary["oldest_open"]["age_days"] == 10


def test_segregation_report_covers_disputes(db: Database, actor: str, invoice: dict) -> None:
    dispute = open_dispute(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        amount_cents=1_000,
        reason="query",
        opened_on=date(2026, 12, 2),
    )
    resolve_credit(db, actor="pat", dispute_id=int(dispute["id"]), resolved_on=date(2026, 12, 3))
    findings = [row for row in segregation_report(db) if row["entity_type"] == "dispute"]
    assert findings == []


def test_dispute_document(db: Database, actor: str, invoice: dict) -> None:
    dispute = open_dispute(
        db,
        actor=actor,
        invoice_id=int(invoice["id"]),
        amount_cents=40_000,
        reason="boards charged twice",
        opened_on=date(2026, 12, 2),
    )
    add_evidence(db, actor=actor, dispute_id=int(dispute["id"]), kind="note", body="photo")
    document = dispute_document(db, int(dispute["id"]), issued_on=date(2026, 12, 3))
    assert document["kind"] == "dispute"
    text = render_text(document)
    assert "400.00" in text
    assert "boards charged twice" in text
