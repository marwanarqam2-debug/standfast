"""Governance documents: approval chain record."""

from __future__ import annotations

from datetime import date

from standfast.approvals import create_chain, decide_step
from standfast.catalogue import create_customer
from standfast.documents.core import DOCUMENT_KINDS, render_document
from standfast.documents.governance import approval_document
from standfast.store import Database


def test_approval_document(db: Database, actor: str) -> None:
    assert len(DOCUMENT_KINDS) == 30
    customer = create_customer(db, actor=actor, name="Acme")
    chain = create_chain(
        db,
        actor=actor,
        subject_kind="credit_limit",
        subject_id=int(customer["id"]),
        title="Raise limit",
        steps=["role:manager"],
        requested_on=date(2026, 12, 27),
        expires_on=date(2027, 1, 10),
        amount_cents=500_000,
    )
    decide_step(
        db,
        actor="jo",
        chain_id=int(chain["id"]),
        decision="approve",
        decided_on=date(2026, 12, 28),
        as_role="manager",
    )
    document = approval_document(db, int(chain["id"]))
    assert document["kind"] == "approval"
    text = render_document(document, format="text")
    assert "Raise limit" in text
    assert "jo" in text


def test_data_quality_document(db: Database, actor: str) -> None:
    from standfast.data_quality import create_rule, run_rules
    from standfast.documents.governance import data_quality_document

    assert len(DOCUMENT_KINDS) == 30
    create_customer(db, actor=actor, name="No Email Ltd")
    create_rule(
        db,
        actor=actor,
        code="customer-email",
        name="Email",
        check_kind="customer_missing_email",
        severity="error",
    )
    run = run_rules(db, actor=actor, run_on=date(2026, 12, 27))
    document = data_quality_document(db, int(run["id"]))
    assert document["kind"] == "data_quality"
    text = render_document(document, format="text")
    assert "customer-email" in text


def test_roster_document(db: Database, actor: str) -> None:
    from standfast.documents.governance import roster_document
    from standfast.roster import create_period

    assert len(DOCUMENT_KINDS) == 30
    period = create_period(
        db,
        actor=actor,
        name="Week 1",
        starts_on=date(2027, 1, 4),
        ends_on=date(2027, 1, 10),
    )
    document = roster_document(db, int(period["id"]))
    assert document["kind"] == "roster"
    assert "Week 1" in render_document(document, format="text")
