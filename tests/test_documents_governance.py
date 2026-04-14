"""Governance documents: approval chain record."""

from __future__ import annotations

from datetime import date

from standfast.approvals import create_chain, decide_step
from standfast.catalogue import create_customer
from standfast.documents.core import DOCUMENT_KINDS, render_document
from standfast.documents.governance import approval_document
from standfast.store import Database


def test_approval_document(db: Database, actor: str) -> None:
    assert len(DOCUMENT_KINDS) == 36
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

    assert len(DOCUMENT_KINDS) == 36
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

    assert len(DOCUMENT_KINDS) == 36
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


def test_governance_documents_via_cli(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme", "--credit-limit", "1000")[0] == 0
    code, out, err = cli(
        "approval",
        "create",
        "--subject-kind",
        "credit_limit",
        "--subject-id",
        "1",
        "--title",
        "Raise",
        "--step",
        "role:manager",
        "--requested-on",
        "2026-12-27",
        "--expires-on",
        "2027-01-10",
        "--amount-cents",
        "5000",
    )
    assert code == 0, err
    code, out, err = cli("document", "approval", "1")
    assert code == 0, err
    assert "Raise" in out
    assert cli("data-quality", "install-standard")[0] == 0
    cli("data-quality", "run", "--run-on", "2026-12-27")
    code, out, err = cli("document", "data-quality", "1")
    assert code == 0, err
    assert "Data quality run" in out
    code, _, err = cli(
        "roster",
        "period-create",
        "--name",
        "Week 1",
        "--starts-on",
        "2027-01-04",
        "--ends-on",
        "2027-01-10",
    )
    assert code == 0, err
    code, out, err = cli("document", "roster", "1")
    assert code == 0, err
    assert "Week 1" in out
    code, _, _ = cli("document", "approval", "999")
    assert code == 1
