"""Health/document edges: disputes component, snapshot-all skip,
accepted renewal document totals."""

from __future__ import annotations

from datetime import date

from tests.test_customer_health import issued
from tests.test_renewals import open_case, quote

from standfast.catalogue import create_customer
from standfast.customer_health import (
    customer_health,
    snapshot_all_health,
    snapshot_customer_health,
)
from standfast.documents.core import render_document
from standfast.documents.renewal import renewal_case_document
from standfast.renewals import accept_renewal_quote
from standfast.store import Database


def test_disputes_component_counts_open_share(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Disputed Co")
    customer_id = int(customer["id"])
    invoice_id = issued(db, actor, customer_id, issued_on=date(2026, 1, 1))
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO disputes (reference, customer_id, invoice_id, status,"
            " amount_cents, reason, opened_on, opened_by, created_at)"
            " VALUES ('DSP-OPEN', ?, ?, 'open', 1000, 'damage', '2026-01-02',"
            " 'sam', '2026-01-02T00:00:00+00:00')",
            (customer_id, invoice_id),
        )
        conn.execute(
            "INSERT INTO disputes (reference, customer_id, invoice_id, status,"
            " amount_cents, reason, opened_on, opened_by, created_at,"
            " resolved_on, resolved_by)"
            " VALUES ('DSP-DONE', ?, ?, 'rejected', 1000, 'damage', '2026-01-02',"
            " 'sam', '2026-01-02T00:00:00+00:00', '2026-02-01', 'jo')",
            (customer_id, invoice_id),
        )
    health = customer_health(db, customer_id, as_of=date(2026, 6, 1))
    assert health["components_bp"]["disputes"] == 5_000


def test_snapshot_all_skips_existing_same_day(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Snap Co")
    as_of = date(2026, 6, 1)
    snapshot_customer_health(db, actor=actor, customer_id=int(customer["id"]), as_of=as_of)
    result = snapshot_all_health(db, actor=actor, as_of=as_of)
    assert result["created"] == 0
    assert result["skipped_existing"] == 1
    replaced = snapshot_all_health(db, actor=actor, as_of=as_of, replace=True)
    assert replaced["created"] == 1


def test_accepted_renewal_document_totals(db: Database) -> None:
    case = open_case(db)
    offered = quote(db, int(case["id"]))
    accept_renewal_quote(
        db,
        actor="jo",
        case_id=int(case["id"]),
        quote_id=int(offered["id"]),
        decided_on=date(2026, 12, 1),
    )
    document = renewal_case_document(db, int(case["id"]), issued_on=date(2026, 12, 2))
    totals = {row["label"]: row["amount_cents"] for row in document["totals"]}
    assert totals == {"Expiring premium": 50_000, "Accepted premium": 55_000}
    text = render_document(document, format="text")
    assert "segregated" in text
