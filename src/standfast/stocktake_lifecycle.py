"""Stocktake submission, recounts and cancellation.

Submission is where variances are judged large or small. A variance
at or beyond the stocktake's units threshold -- or, when a value
threshold is configured, worth at least that much at replacement
cost -- must be recounted by a second counter before the stocktake
can move to review. The recount quantity becomes the line's final
quantity; the original count stays on the line so the disagreement
is visible in review. A recount that still shows a large variance is
accepted as final: two counters agreeing the shelf differs from the
system is the point of the exercise.
"""

from __future__ import annotations

from standfast.errors import ConflictError, NotFoundError, StateError
from standfast.stocktake import stocktake_line_rows, stocktake_row
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor, require_non_negative_int, require_text


def _needs_recount(stocktake: Row, line: Row) -> bool:
    variance = line["final_variance"]
    if variance is None or int(variance) == 0 or line["recount_quantity"] is not None:
        return False
    threshold_units = int(stocktake["recount_threshold_units"])
    if threshold_units == 0 or abs(int(variance)) >= threshold_units:
        return True
    threshold_value = int(stocktake["recount_threshold_value_cents"])
    return (
        threshold_value > 0
        and abs(int(variance)) * int(line["replacement_cost_cents"]) >= threshold_value
    )


def submit_stocktake(db: Database, *, actor: str, stocktake_id: int) -> Row:
    """Submit a fully counted stocktake for review.

    Every line must be counted -- an uncounted line is not a zero.
    Lines with a large variance are flagged for recount and the
    stocktake stays in counting until they are recounted and
    submitted again; the returned row's ``recount_lines`` and status
    say which happened.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        stocktake = stocktake_row(conn, stocktake_id)
        if stocktake["status"] not in ("open", "counting"):
            raise StateError(
                f"stocktake {stocktake['reference']} is {stocktake['status']} and "
                "cannot be submitted",
                code="stocktake_not_counting",
            )
        lines = stocktake_line_rows(conn, stocktake_id)
        uncounted = [line for line in lines if line["counted_quantity"] is None]
        if uncounted:
            raise StateError(
                f"stocktake {stocktake['reference']} has {len(uncounted)} uncounted "
                "line(s); count every line (zero is a count) before submitting",
                code="stocktake_uncounted_lines",
            )
        flagged = []
        for line in lines:
            required = _needs_recount(stocktake, line)
            if required and not line["recount_required"]:
                conn.execute(
                    "UPDATE stocktake_lines SET recount_required = 1, updated_at = ? WHERE id = ?",
                    (db.now_iso(), line["id"]),
                )
            if required:
                flagged.append(line)
        if flagged:
            if stocktake["status"] == "open":
                conn.execute(
                    "UPDATE stocktakes SET status = 'counting' WHERE id = ?", (stocktake_id,)
                )
            db.audit(
                conn,
                actor=actor,
                action="stocktake.recount_required",
                entity_type="stocktake",
                entity_id=stocktake_id,
                detail={
                    "reference": stocktake["reference"],
                    "recount_line_ids": [int(line["id"]) for line in flagged],
                },
            )
            row = stocktake_row(conn, stocktake_id)
            row["pending_recounts"] = len(flagged)
            return row
        conn.execute(
            "UPDATE stocktakes SET status = 'review', submitted_by = ?, submitted_at = ?"
            " WHERE id = ?",
            (actor, db.now_iso(), stocktake_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="stocktake.submit",
            entity_type="stocktake",
            entity_id=stocktake_id,
            detail={"reference": stocktake["reference"], "line_count": len(lines)},
        )
        row = stocktake_row(conn, stocktake_id)
        row["pending_recounts"] = 0
        return row


def record_recount(
    db: Database, *, actor: str, stocktake_id: int, line_id: int, quantity: int
) -> Row:
    """Recount one flagged line; the recounter is never the counter."""
    actor = require_actor(actor)
    require_non_negative_int(quantity, field="recount quantity")
    with db.transaction() as conn:
        stocktake = stocktake_row(conn, stocktake_id)
        if stocktake["status"] != "counting":
            raise StateError(
                f"stocktake {stocktake['reference']} is {stocktake['status']} and "
                "takes no recounts",
                code="stocktake_not_counting",
            )
        line = fetch_one(
            conn,
            "SELECT sl.*, c.sku, l.code AS location_code FROM stocktake_lines sl"
            " JOIN components c ON c.id = sl.component_id"
            " JOIN yard_locations l ON l.id = sl.location_id"
            " WHERE sl.id = ? AND sl.stocktake_id = ?",
            (line_id, stocktake_id),
        )
        if line is None:
            raise NotFoundError(
                f"stocktake line {line_id} does not exist on {stocktake['reference']}",
                code="stocktake_line_not_found",
            )
        if not line["recount_required"] or line["recount_quantity"] is not None:
            raise StateError(
                f"line {line_id} ({line['sku']} at {line['location_code']}) is not "
                "awaiting a recount",
                code="stocktake_recount_not_required",
            )
        if actor == line["counted_by"]:
            raise ConflictError(
                f"{actor} counted this line; a recount needs a second counter",
                code="stocktake_recount_same_counter",
            )
        conn.execute(
            "UPDATE stocktake_lines SET recount_quantity = ?, recount_by = ?,"
            " recount_at = ?, updated_at = ? WHERE id = ?",
            (quantity, actor, db.now_iso(), db.now_iso(), line_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="stocktake.recount",
            entity_type="stocktake",
            entity_id=stocktake_id,
            detail={
                "reference": stocktake["reference"],
                "line_id": line_id,
                "sku": line["sku"],
                "counted_quantity": line["counted_quantity"],
                "recount_quantity": quantity,
            },
        )
        updated = fetch_one(
            conn,
            "SELECT sl.*, c.sku, l.code AS location_code,"
            " COALESCE(sl.recount_quantity, sl.counted_quantity) AS final_quantity"
            " FROM stocktake_lines sl JOIN components c ON c.id = sl.component_id"
            " JOIN yard_locations l ON l.id = sl.location_id WHERE sl.id = ?",
            (line_id,),
        )
        assert updated is not None
        return {
            "stocktake_id": stocktake_id,
            "reference": stocktake["reference"],
            "line_id": line_id,
            "sku": updated["sku"],
            "location_code": updated["location_code"],
            "condition_pool": updated["condition_pool"],
            "expected_quantity": updated["expected_quantity"],
            "counted_quantity": updated["counted_quantity"],
            "counted_by": updated["counted_by"],
            "recount_quantity": updated["recount_quantity"],
            "recount_by": updated["recount_by"],
            "final_quantity": updated["final_quantity"],
        }


def cancel_stocktake(db: Database, *, actor: str, stocktake_id: int, reason: str) -> Row:
    """Cancel a live stocktake with a reason; no quantities change."""
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        stocktake = stocktake_row(conn, stocktake_id)
        if stocktake["status"] not in ("open", "counting", "review"):
            raise StateError(
                f"stocktake {stocktake['reference']} is {stocktake['status']} and "
                "cannot be cancelled",
                code="stocktake_not_cancellable",
            )
        conn.execute(
            "UPDATE stocktakes SET status = 'cancelled', cancelled_by = ?,"
            " cancelled_at = ?, cancel_reason = ? WHERE id = ?",
            (actor, db.now_iso(), clean_reason, stocktake_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="stocktake.cancel",
            entity_type="stocktake",
            entity_id=stocktake_id,
            detail={"reference": stocktake["reference"], "reason": clean_reason},
        )
        return stocktake_row(conn, stocktake_id)


def pending_recounts(db: Database, stocktake_id: int) -> list[Row]:
    """Flagged lines still awaiting a recount, for the count sheet."""
    with db.read() as conn:
        stocktake_row(conn, stocktake_id)
        return fetch_all(
            conn,
            "SELECT sl.id AS line_id, c.sku, l.code AS location_code,"
            " sl.condition_pool, sl.expected_quantity, sl.counted_quantity,"
            " sl.counted_by, sl.variance_quantity"
            " FROM stocktake_lines sl JOIN components c ON c.id = sl.component_id"
            " JOIN yard_locations l ON l.id = sl.location_id"
            " WHERE sl.stocktake_id = ? AND sl.recount_required = 1"
            " AND sl.recount_quantity IS NULL ORDER BY l.code, c.sku",
            (stocktake_id,),
        )
