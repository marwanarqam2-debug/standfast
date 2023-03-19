"""Subcontractor work orders: agree, start, sign off, cancel.

Completion is segregated: whoever issued the order cannot sign it
off, in the service and in the schema. The agreed price is frozen
at issue -- a variation is a new order, not an edited history --
because the three-way invoice match depends on it.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.subcontractors import _subcontractor_row, require_workable
from standfast.validate import require_actor, require_choice, require_text

WORK_ORDER_STATUSES = ("issued", "in_progress", "completed", "cancelled")


def _work_order_row(conn: sqlite3.Connection, work_order_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT w.*, s.name AS subcontractor_name, s.reference AS subcontractor_reference,"
        " j.reference AS job_reference, h.reference AS hire_reference"
        " FROM subcontractor_work_orders w"
        " JOIN subcontractors s ON s.id = w.subcontractor_id"
        " LEFT JOIN jobs j ON j.id = w.job_id"
        " LEFT JOIN hires h ON h.id = w.hire_id WHERE w.id = ?",
        (work_order_id,),
    )
    if row is None:
        raise NotFoundError(
            f"work order {work_order_id} does not exist", code="work_order_not_found"
        )
    return row


def issue_work_order(
    db: Database,
    *,
    actor: str,
    subcontractor_id: int,
    description: str,
    agreed_price_cents: int,
    scheduled_date: date,
    job_id: int | None = None,
    hire_id: int | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_description = require_text(description, field="description", max_length=1000)
    require_non_negative_cents(agreed_price_cents, field="agreed price")
    if agreed_price_cents == 0:
        raise ValidationError("agreed price must be positive", code="work_order_price_invalid")
    if job_id is None and hire_id is None:
        raise ValidationError(
            "a work order needs a job or a hire to charge against",
            code="work_order_link_required",
        )
    with db.transaction() as conn:
        subcontractor = _subcontractor_row(conn, subcontractor_id)
        require_workable(subcontractor, on_date=scheduled_date)
        if (
            job_id is not None
            and fetch_one(conn, "SELECT id FROM jobs WHERE id = ?", (job_id,)) is None
        ):
            raise NotFoundError(f"job {job_id} does not exist", code="job_not_found")
        if (
            hire_id is not None
            and fetch_one(conn, "SELECT id FROM hires WHERE id = ?", (hire_id,)) is None
        ):
            raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
        cursor = conn.execute(
            "INSERT INTO subcontractor_work_orders (reference, subcontractor_id, job_id,"
            " hire_id, description, agreed_price_cents, scheduled_date, issued_by,"
            " issued_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                subcontractor_id,
                job_id,
                hire_id,
                clean_description,
                agreed_price_cents,
                scheduled_date.isoformat(),
                actor,
                db.now_iso(),
            ),
        )
        work_order_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "subcontractor_work_orders", work_order_id, "SWO")
        db.audit(
            conn,
            actor=actor,
            action="work_order.issue",
            entity_type="subcontractor_work_order",
            entity_id=work_order_id,
            detail={
                "reference": reference,
                "subcontractor_id": subcontractor_id,
                "agreed_price_cents": agreed_price_cents,
            },
        )
        return _work_order_row(conn, work_order_id)


def get_work_order(db: Database, work_order_id: int) -> Row:
    with db.read() as conn:
        row = _work_order_row(conn, work_order_id)
        row["invoice"] = fetch_one(
            conn,
            "SELECT * FROM subcontractor_invoices WHERE work_order_id = ?",
            (work_order_id,),
        )
    return row


def list_work_orders(
    db: Database,
    *,
    status: str | None = None,
    subcontractor_id: int | None = None,
) -> list[Row]:
    clauses: list[str] = []
    params: list[object] = []
    if status is not None:
        clauses.append("w.status = ?")
        params.append(require_choice(status, WORK_ORDER_STATUSES, field="status"))
    if subcontractor_id is not None:
        clauses.append("w.subcontractor_id = ?")
        params.append(subcontractor_id)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT w.*, s.name AS subcontractor_name"  # noqa: S608
            " FROM subcontractor_work_orders w"
            f" JOIN subcontractors s ON s.id = w.subcontractor_id{where}"
            " ORDER BY w.scheduled_date, w.id",
            tuple(params),
        )


def start_work_order(db: Database, *, actor: str, work_order_id: int, started_on: date) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        order = _work_order_row(conn, work_order_id)
        if order["status"] != "issued":
            raise StateError(
                f"{order['reference']} is {order['status']}; only an issued order can start",
                code="work_order_state_invalid",
            )
        conn.execute(
            "UPDATE subcontractor_work_orders SET status = 'in_progress',"
            " started_on = ? WHERE id = ?",
            (started_on.isoformat(), work_order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="work_order.start",
            entity_type="subcontractor_work_order",
            entity_id=work_order_id,
            detail={"reference": order["reference"]},
        )
        return _work_order_row(conn, work_order_id)


def complete_work_order(db: Database, *, actor: str, work_order_id: int, completed_on: date) -> Row:
    """Sign off completion; the issuer cannot sign their own order."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        order = _work_order_row(conn, work_order_id)
        if order["status"] not in ("issued", "in_progress"):
            raise StateError(
                f"{order['reference']} is {order['status']}; only open work can be signed off",
                code="work_order_state_invalid",
            )
        if actor == order["issued_by"]:
            raise StateError(
                f"{order['reference']} was issued by {actor}; completion must be"
                " signed off by someone else",
                code="work_order_segregation",
            )
        if completed_on.isoformat() < str(order["scheduled_date"]):
            raise ValidationError(
                "completion cannot predate the scheduled date",
                code="work_order_dates_invalid",
            )
        conn.execute(
            "UPDATE subcontractor_work_orders SET status = 'completed',"
            " completed_on = ?, signed_off_by = ?, signed_off_at = ? WHERE id = ?",
            (completed_on.isoformat(), actor, db.now_iso(), work_order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="work_order.complete",
            entity_type="subcontractor_work_order",
            entity_id=work_order_id,
            detail={"reference": order["reference"], "signed_off_by": actor},
        )
        return _work_order_row(conn, work_order_id)


def cancel_work_order(db: Database, *, actor: str, work_order_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        order = _work_order_row(conn, work_order_id)
        if order["status"] not in ("issued", "in_progress"):
            raise StateError(
                f"{order['reference']} is {order['status']}; only open work can be cancelled",
                code="work_order_state_invalid",
            )
        conn.execute(
            "UPDATE subcontractor_work_orders SET status = 'cancelled',"
            " cancel_reason = ? WHERE id = ?",
            (clean_reason, work_order_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="work_order.cancel",
            entity_type="subcontractor_work_order",
            entity_id=work_order_id,
            detail={"reference": order["reference"], "reason": clean_reason},
        )
        return _work_order_row(conn, work_order_id)
