"""Accepting and rejecting intake orders.

Acceptance is the moment an external request becomes internal
work: a draft hire or draft quote, created through the ordinary
domain services (so pricing, customer state and site rules are the
same as a hand-typed order) inside the same transaction that marks
the intake order accepted. If any line fails, nothing is created
and the order stays pending for a human to look at -- a half-built
hire quoting half an order is worse than none.

Accepting a batch decides each pending order in its own
transaction and reports per-order outcomes: one bad order does not
block its neighbours, and the partial answer carries exit code 1.
"""

from __future__ import annotations

from datetime import date

from standfast.errors import StandfastError
from standfast.hires import add_line, create_hire
from standfast.intake import get_order, require_pending_order
from standfast.quotes import add_quote_line, create_quote
from standfast.settings import default_tax_rate_basis_points
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor, require_text


def accept_order(db: Database, *, actor: str, order_id: int) -> Row:
    """Create the draft hire/quote for a pending order, atomically."""
    actor = require_actor(actor)
    tax_rate = default_tax_rate_basis_points(db)
    with db.transaction() as conn:
        order = require_pending_order(conn, order_id)
        start = date.fromisoformat(str(order["start_date"]))
        end = date.fromisoformat(str(order["end_date"]))
        hire_id: int | None = None
        quote_id: int | None = None
        if order["kind"] == "hire":
            hire = create_hire(
                db,
                actor=actor,
                customer_id=int(order["customer_id"]),
                site_id=order["site_id"],
                start_date=start,
                expected_end_date=end,
                deposit_cents=int(order["deposit_cents"] or 0),
                notes=order["notes"],
            )
            hire_id = int(hire["id"])
            for line in order["lines"]:
                add_line(
                    db,
                    actor=actor,
                    hire_id=hire_id,
                    sku=str(line["sku"]),
                    quantity=int(line["quantity"]),
                    weekly_rate_cents=line["weekly_rate_cents"],
                )
        else:
            quote = create_quote(
                db,
                actor=actor,
                customer_id=int(order["customer_id"]),
                site_id=order["site_id"],
                valid_until=date.fromisoformat(str(order["valid_until"])),
                hire_start_date=start,
                hire_end_date=end,
                deposit_cents=int(order["deposit_cents"] or 0),
                tax_rate_basis_points=tax_rate,
                notes=order["notes"],
            )
            quote_id = int(quote["id"])
            for line in order["lines"]:
                add_quote_line(
                    db,
                    actor=actor,
                    quote_id=quote_id,
                    sku=str(line["sku"]),
                    quantity=int(line["quantity"]),
                    weekly_rate_cents=line["weekly_rate_cents"],
                )
        conn.execute(
            "UPDATE intake_orders SET status = 'accepted', hire_id = ?, quote_id = ?,"
            " decided_by = ?, decided_at = ? WHERE id = ?",
            (hire_id, quote_id, actor, db.now_iso(), order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="intake.accept",
            entity_type="intake_order",
            entity_id=order_id,
            detail={
                "idempotency_key": order["idempotency_key"],
                "kind": order["kind"],
                "hire_id": hire_id,
                "quote_id": quote_id,
            },
        )
    return get_order(db, order_id)


def reject_order(db: Database, *, actor: str, order_id: int, reason: str) -> Row:
    """Reject a pending order with a recorded reason."""
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="reject reason")
    with db.transaction() as conn:
        order = require_pending_order(conn, order_id)
        conn.execute(
            "UPDATE intake_orders SET status = 'rejected', reject_reason = ?,"
            " decided_by = ?, decided_at = ? WHERE id = ?",
            (clean_reason, actor, db.now_iso(), order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="intake.reject",
            entity_type="intake_order",
            entity_id=order_id,
            detail={"idempotency_key": order["idempotency_key"], "reason": clean_reason},
        )
    return get_order(db, order_id)


def accept_batch(db: Database, *, actor: str, batch_id: int) -> Row:
    """Accept every pending order in a batch, one transaction each."""
    actor = require_actor(actor)
    with db.read() as conn:
        pending = fetch_all(
            conn,
            "SELECT id FROM intake_orders WHERE batch_id = ? AND status = 'pending'"
            " ORDER BY row_number, id",
            (batch_id,),
        )
    results: list[Row] = []
    for row in pending:
        order_id = int(row["id"])
        try:
            accepted = accept_order(db, actor=actor, order_id=order_id)
        except StandfastError as exc:
            results.append({"id": order_id, "status": "failed", "error": exc.as_dict()})
        else:
            results.append(
                {
                    "id": order_id,
                    "status": "accepted",
                    "hire_id": accepted["hire_id"],
                    "quote_id": accepted["quote_id"],
                    "hire_reference": accepted["hire_reference"],
                    "quote_reference": accepted["quote_reference"],
                }
            )
    failed = sum(1 for result in results if result["status"] == "failed")
    return {
        "batch_id": batch_id,
        "attempted": len(results),
        "accepted": len(results) - failed,
        "failed": failed,
        "results": results,
        "exit_code": 1 if failed else 0,
    }
