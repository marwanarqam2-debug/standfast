"""Tender-to-quote conversion: price a live or won tender once."""

from __future__ import annotations

from datetime import date

from standfast.errors import ConflictError, StateError
from standfast.quotes import create_quote
from standfast.store import Database, Row
from standfast.tenders import _tender_row
from standfast.validate import require_actor


def convert_tender_to_quote(
    db: Database,
    *,
    actor: str,
    tender_id: int,
    valid_until: date,
    hire_start_date: date,
    hire_end_date: date,
    deposit_cents: int = 0,
    tax_rate_basis_points: int = 0,
) -> Row:
    """Create the (single) draft quote pricing this tender.

    The hire period and quote validity are supplied explicitly --
    they are commercial decisions the tender record does not contain,
    so they are never invented from the deadline.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        tender = _tender_row(conn, tender_id)
        if tender["status"] not in ("draft", "submitted", "won"):
            raise StateError(
                f"tender {tender_id} is {tender['status']}; it cannot be quoted",
                code="tender_not_quotable",
            )
        if tender["converted_quote_id"] is not None:
            raise ConflictError(
                f"tender {tender_id} already converted to quote {tender['converted_quote_id']}",
                code="tender_already_converted",
            )
        quote = create_quote(
            db,
            actor=actor,
            customer_id=int(tender["customer_id"]),
            site_id=tender["site_id"],
            valid_until=valid_until,
            hire_start_date=hire_start_date,
            hire_end_date=hire_end_date,
            deposit_cents=deposit_cents,
            tax_rate_basis_points=tax_rate_basis_points,
            notes=f"From tender {tender['reference']}: {tender['title']}",
        )
        conn.execute(
            "UPDATE tenders SET converted_quote_id = ?, updated_by = ?, updated_at = ?"
            " WHERE id = ?",
            (quote["id"], actor, db.now_iso(), tender_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="tender.convert_to_quote",
            entity_type="tender",
            entity_id=tender_id,
            detail={"quote_id": quote["id"], "quote_reference": quote["reference"]},
        )
        result = _tender_row(conn, tender_id)
    result["quote"] = quote
    return result
