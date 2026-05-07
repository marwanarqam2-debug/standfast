"""Hire extension requests: ask, decide, apply exactly once.

Extending a hire used to be an immediate variation by whoever
took the customer's call. A request separates the three steps:

* **Ask** -- staff record who at the customer asked, to when, and
  why. The request snapshots the hire's current expected end, the
  weekly total at the snapshotted line rates, the extra
  chargeable weeks and the exact extension charge, plus what
  re-resolving today's price lists on the requested date would
  charge instead (the variance in basis points, ``null`` when the
  snapshotted weekly total is zero). The snapshotted rates are
  what an applied extension actually bills at; the re-resolved
  figure is stated for the decision, never silently substituted.
* **Decide** -- approval or rejection by someone other than
  whoever recorded the request. Approval re-runs the stock and
  credit rechecks and refuses, naming the failure, rather than
  approving an extension the yard cannot honour; the outcomes are
  stored on the request either way at creation and refreshed at
  decision.
* **Apply** -- an approved request moves the hire's expected end
  exactly once, through the same variation path (and credit
  check) as a direct extension. If the hire's end has moved since
  the request was recorded the request is stale and refuses: the
  date approved is the date applied, or nothing is.

Stock recheck, stated plainly: availability is committed by hire
status, not by date window, so keeping units longer cannot
double-promise them. What it can do is keep units the fleet no
longer physically covers (damage, loss and quarantine shrink the
fleet under a live hire), so the recheck verifies every line's
outstanding quantity against the physical fleet -- owned minus
damaged, lost and quarantined, plus cross-hired units in hand --
and names any shortfall by SKU.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.extension_checks import credit_ok, pricing, stock_shortfalls
from standfast.hire_variations import extend_hire
from standfast.hires import hire_row
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, filtered_rows, require_row
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_segregated,
    require_status,
    require_text,
)

REQUEST_STATUSES = ("pending", "approved", "rejected", "withdrawn", "applied")
REQUEST_STATES = (*REQUEST_STATUSES, "expired")
_EXTENDABLE = ("draft", "reserved", "on_hire")


def _request_row(conn: sqlite3.Connection, request_id: int) -> Row:
    return require_row(
        conn,
        "SELECT r.*, h.reference AS hire_reference, h.status AS hire_status,"
        " h.customer_id, c.name AS customer_name"
        " FROM hire_extension_requests r"
        " JOIN hires h ON h.id = r.hire_id"
        " JOIN customers c ON c.id = h.customer_id"
        " WHERE r.id = ?",
        (request_id,),
        f"hire extension request {request_id} does not exist",
        code="extension_request_not_found",
    )


def _present(row: Row, as_of: date) -> Row:
    """Derived state: a pending request past its expiry is expired."""
    expired = (
        row["status"] == "pending"
        and row["expires_on"] is not None
        and str(row["expires_on"]) < as_of.isoformat()
    )
    row["derived_status"] = "expired" if expired else row["status"]
    row["days_pending"] = (
        (as_of - date.fromisoformat(str(row["requested_on"]))).days
        if row["status"] == "pending"
        else None
    )
    return row


def create_extension_request(
    db: Database,
    *,
    actor: str,
    hire_id: int,
    requested_by: str,
    requested_on: date,
    requested_end: date,
    reason: str,
    expires_on: date | None = None,
    notes: str | None = None,
) -> Row:
    """Record a customer's extension request against a live hire."""
    actor = require_actor(actor)
    clean_by = require_text(requested_by, field="requested by")
    clean_reason = require_text(reason, field="reason", max_length=500)
    clean_notes = optional_text(notes, field="notes")
    if expires_on is not None and expires_on < requested_on:
        raise ValidationError(
            f"expires on {expires_on} is before requested on {requested_on}",
            code="extension_expiry_before_request",
        )
    with db.transaction() as conn:
        hire = hire_row(conn, hire_id)
        require_status(
            hire,
            _EXTENDABLE,
            code="hire_extend_locked",
            label="hire",
            tail=" and cannot be extended",
        )
        current_end = date.fromisoformat(str(hire["expected_end_date"]))
        if requested_end <= current_end:
            raise ValidationError(
                f"requested end {requested_end} must be after current expected "
                f"end {current_end}; shortening is an early return, not an extension",
                code="hire_extension_not_later",
            )
        pending = fetch_all(
            conn,
            "SELECT reference FROM hire_extension_requests"
            " WHERE hire_id = ? AND status = 'pending'",
            (hire_id,),
        )
        if pending:
            raise ConflictError(
                f"hire {hire['reference']} already has pending extension "
                f"request {pending[0]['reference']}",
                code="extension_request_pending_exists",
            )
        priced = pricing(conn, hire, requested_on=requested_on, requested_end=requested_end)
        cursor = conn.execute(
            "INSERT INTO hire_extension_requests (reference, hire_id, requested_by,"
            " recorded_by, requested_on, current_expected_end, requested_end,"
            " expires_on, reason, extra_weeks, weekly_total_cents,"
            " extension_charge_cents, reresolved_weekly_total_cents,"
            " rate_variance_bp, credit_ok, stock_ok, notes, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                hire_id,
                clean_by,
                actor,
                requested_on.isoformat(),
                current_end.isoformat(),
                requested_end.isoformat(),
                expires_on.isoformat() if expires_on else None,
                clean_reason,
                priced["extra_weeks"],
                priced["weekly_total_cents"],
                priced["extension_charge_cents"],
                priced["reresolved_weekly_total_cents"],
                priced["rate_variance_bp"],
                1 if credit_ok(conn, hire, requested_end) else 0,
                0 if stock_shortfalls(conn, hire_id) else 1,
                clean_notes,
                db.now_iso(),
            ),
        )
        request_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "hire_extension_requests", request_id, "EXT")
        db.audit(
            conn,
            actor,
            "hire_extension.create",
            "hire_extension_request",
            request_id,
            {
                "reference": reference,
                "hire_reference": hire["reference"],
                "requested_by": clean_by,
                "from": current_end.isoformat(),
                "to": requested_end.isoformat(),
                "extension_charge_cents": priced["extension_charge_cents"],
            },
        )
        return _present(_request_row(conn, request_id), requested_on)


def get_extension_request(db: Database, request_id: int, *, as_of: date) -> Row:
    with db.read() as conn:
        return _present(_request_row(conn, request_id), as_of)


def list_extension_requests(
    db: Database,
    *,
    as_of: date,
    status: str | None = None,
    state: str | None = None,
    hire_id: int | None = None,
    customer_id: int | None = None,
) -> list[Row]:
    clean_status = choice_or_none(status, REQUEST_STATUSES, field="status")
    clean_state = choice_or_none(state, REQUEST_STATES, field="state")
    rows = filtered_rows(
        db,
        "SELECT r.*, h.reference AS hire_reference, h.status AS hire_status,"
        " h.customer_id, c.name AS customer_name"
        " FROM hire_extension_requests r"
        " JOIN hires h ON h.id = r.hire_id"
        " JOIN customers c ON c.id = h.customer_id",
        filters={
            "r.status = ?": clean_status,
            "r.hire_id = ?": hire_id,
            "h.customer_id = ?": customer_id,
        },
        suffix=" ORDER BY r.requested_on, r.id",
    )
    presented = [_present(row, as_of) for row in rows]
    if clean_state is not None:
        presented = [row for row in presented if row["derived_status"] == clean_state]
    return presented


def _decide(
    db: Database,
    *,
    actor: str,
    request_id: int,
    decided_on: date,
    approve: bool,
    decision_reason: str | None,
) -> Row:
    actor = require_actor(actor)
    clean_reason = optional_text(decision_reason, field="decision reason", max_length=500)
    if not approve and clean_reason is None:
        raise ValidationError(
            "rejecting an extension request needs a decision reason",
            code="extension_rejection_reason_required",
        )
    with db.transaction() as conn:
        request = _request_row(conn, request_id)
        require_status(
            request,
            ("pending",),
            code="extension_request_transition_invalid",
            label="extension request",
            tail=" and cannot be decided",
        )
        require_segregated(
            actor,
            request["recorded_by"],
            f"extension request {request['reference']} was recorded by "
            f"{request['recorded_by']}; the decision must come from someone else",
            code="extension_decision_segregated",
        )
        if (
            request["expires_on"] is not None
            and str(request["expires_on"]) < decided_on.isoformat()
        ):
            raise StateError(
                f"extension request {request['reference']} expired on "
                f"{request['expires_on']}; record a fresh request",
                code="extension_request_expired",
            )
        hire = hire_row(conn, int(request["hire_id"]))
        requested_end = date.fromisoformat(str(request["requested_end"]))
        credit_passes = credit_ok(conn, hire, requested_end)
        shortfalls = stock_shortfalls(conn, int(request["hire_id"]))
        if approve and not credit_passes:
            raise ConflictError(
                f"extension request {request['reference']} would take hire "
                f"{hire['reference']} past the customer credit limit; "
                "reject it or raise the limit first",
                code="extension_credit_check_failed",
            )
        if approve and shortfalls:
            named = ", ".join(f"{item['sku']} short {item['shortfall']}" for item in shortfalls)
            raise ConflictError(
                f"extension request {request['reference']} cannot be honoured "
                f"from the physical fleet: {named}",
                code="extension_stock_check_failed",
            )
        status = "approved" if approve else "rejected"
        conn.execute(
            "UPDATE hire_extension_requests SET status = ?, decided_by = ?,"
            " decided_on = ?, decision_reason = ?, credit_ok = ?, stock_ok = ?"
            " WHERE id = ?",
            (
                status,
                actor,
                decided_on.isoformat(),
                clean_reason,
                1 if credit_passes else 0,
                0 if shortfalls else 1,
                request_id,
            ),
        )
        db.audit(
            conn,
            actor,
            f"hire_extension.{status}",
            "hire_extension_request",
            request_id,
            {"reference": request["reference"], "reason": clean_reason},
        )
        return _present(_request_row(conn, request_id), decided_on)


def approve_extension_request(
    db: Database,
    *,
    actor: str,
    request_id: int,
    decided_on: date,
    decision_reason: str | None = None,
) -> Row:
    return _decide(
        db,
        actor=actor,
        request_id=request_id,
        decided_on=decided_on,
        approve=True,
        decision_reason=decision_reason,
    )


def reject_extension_request(
    db: Database,
    *,
    actor: str,
    request_id: int,
    decided_on: date,
    decision_reason: str,
) -> Row:
    return _decide(
        db,
        actor=actor,
        request_id=request_id,
        decided_on=decided_on,
        approve=False,
        decision_reason=decision_reason,
    )


def withdraw_extension_request(
    db: Database, *, actor: str, request_id: int, withdrawn_on: date, reason: str
) -> Row:
    """Withdraw a pending request; only its recorder may withdraw it."""
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="reason", max_length=500)
    with db.transaction() as conn:
        request = _request_row(conn, request_id)
        require_status(
            request,
            ("pending",),
            code="extension_request_transition_invalid",
            label="extension request",
            tail=" and cannot be withdrawn",
        )
        if actor != str(request["recorded_by"]):
            raise ConflictError(
                f"extension request {request['reference']} was recorded by "
                f"{request['recorded_by']}; only they may withdraw it",
                code="extension_withdraw_not_recorder",
            )
        conn.execute(
            "UPDATE hire_extension_requests SET status = 'withdrawn',"
            " decided_by = ?, decided_on = ?, decision_reason = ? WHERE id = ?",
            (actor, withdrawn_on.isoformat(), clean_reason, request_id),
        )
        db.audit(
            conn,
            actor,
            "hire_extension.withdrawn",
            "hire_extension_request",
            request_id,
            {"reference": request["reference"], "reason": clean_reason},
        )
        return _present(_request_row(conn, request_id), withdrawn_on)


def apply_extension_request(db: Database, *, actor: str, request_id: int, applied_on: date) -> Row:
    """Apply an approved request exactly once, rechecking stock/credit."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        request = _request_row(conn, request_id)
        require_status(
            request,
            ("approved",),
            code="extension_request_transition_invalid",
            label="extension request",
            tail=" and cannot be applied",
        )
        hire = hire_row(conn, int(request["hire_id"]))
        if str(hire["expected_end_date"]) != str(request["current_expected_end"]):
            raise ConflictError(
                f"hire {hire['reference']} now ends {hire['expected_end_date']}, "
                f"not the {request['current_expected_end']} extension request "
                f"{request['reference']} was approved from; record a fresh request",
                code="extension_request_stale",
            )
        shortfalls = stock_shortfalls(conn, int(request["hire_id"]))
        if shortfalls:
            named = ", ".join(f"{item['sku']} short {item['shortfall']}" for item in shortfalls)
            raise ConflictError(
                f"extension request {request['reference']} cannot be honoured "
                f"from the physical fleet: {named}",
                code="extension_stock_check_failed",
            )
        requested_end = date.fromisoformat(str(request["requested_end"]))
        if not credit_ok(conn, hire, requested_end):
            raise ConflictError(
                f"extension request {request['reference']} would take hire "
                f"{hire['reference']} past the customer credit limit",
                code="extension_credit_check_failed",
            )
        extend_hire(
            db,
            actor=actor,
            hire_id=int(request["hire_id"]),
            new_expected_end=requested_end,
            reason=f"extension request {request['reference']}: {request['reason']}",
        )
        conn.execute(
            "UPDATE hire_extension_requests SET status = 'applied',"
            " applied_by = ?, applied_on = ?, credit_ok = 1, stock_ok = 1"
            " WHERE id = ?",
            (actor, applied_on.isoformat(), request_id),
        )
        db.audit(
            conn,
            actor,
            "hire_extension.applied",
            "hire_extension_request",
            request_id,
            {
                "reference": request["reference"],
                "hire_reference": hire["reference"],
                "to": requested_end.isoformat(),
                "extension_charge_cents": request["extension_charge_cents"],
            },
        )
        return _present(_request_row(conn, request_id), applied_on)
