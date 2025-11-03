"""Governance documents: approval chain record."""

from __future__ import annotations

from datetime import date

from standfast.approvals import create_chain, decide_step
from standfast.catalogue import create_customer
from standfast.documents.core import DOCUMENT_KINDS, render_document
from standfast.documents.governance import approval_document
from standfast.store import Database


def test_approval_document(db: Database, actor: str) -> None:
    assert len(DOCUMENT_KINDS) == 28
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
