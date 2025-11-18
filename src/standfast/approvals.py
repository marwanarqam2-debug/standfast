"""Approval chains: multi-step, segregated, expiring approvals.

A chain approves one subject -- a purchase order, a proposed
customer discount, or a proposed credit limit -- through steps
decided strictly in order. Each step names a required role or a
named approver. Three segregation rules hold on every decision:
the requester never decides their own chain, no actor decides
two steps of one chain, and a named step is decided by that
person or by someone they delegated to for the decision date
(see :mod:`standfast.approval_delegations`). Role steps are
decided by an actor stating that role; actor identity here is
attribution, as everywhere in Standfast, and the stated role is
recorded on the step so the decision can be audited.

The subject amount is snapshotted at request time: a purchase
order chain carries the order total, and sending later refuses
if the total has grown past the approved amount. Discount and
credit-limit chains carry the proposed value and change nothing
until :func:`standfast.approval_apply.apply_chain` runs, so an
approval can be granted before it takes effect and the two
events are audited separately.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_choice,
    require_date_not_before,
    require_segregated,
    require_status,
    require_text,
)

SUBJECT_KINDS = ("purchase_order", "price_discount", "credit_limit")
APPROVAL_ROLES = ("supervisor", "manager", "director", "finance")
CHAIN_STATUSES = ("pending", "approved", "rejected", "cancelled", "expired")
DECISIONS = ("approve", "reject")
MAX_STEPS = 8

_SELECT = (
    "SELECT c.*, "
    " (SELECT COUNT(*) FROM approval_steps s WHERE s.chain_id = c.id) AS step_count,"
    " (SELECT COUNT(*) FROM approval_steps s WHERE s.chain_id = c.id"
    "   AND s.status = 'approved') AS approved_step_count,"
    " (SELECT MIN(s.step_number) FROM approval_steps s WHERE s.chain_id = c.id"
    "   AND s.status = 'pending') AS current_step"
    " FROM approval_chains c"
)


def chain_row(conn: sqlite3.Connection, chain_id: int) -> Row:
    row = fetch_one(conn, _SELECT + " WHERE c.id = ?", (chain_id,))
    if row is None:
        raise NotFoundError(
            f"approval chain {chain_id} does not exist", code="approval_chain_not_found"
        )
    row["steps"] = fetch_all(
        conn,
        "SELECT * FROM approval_steps WHERE chain_id = ? ORDER BY step_number",
        (chain_id,),
    )
    return row


def parse_step_spec(spec: str) -> tuple[str | None, str | None]:
    """One step spec: ``role:manager`` or ``named:jo``."""
    cleaned = spec.strip()
    kind, _, value = cleaned.partition(":")
    value = value.strip()
    if kind == "role" and value:
        return require_choice(value, APPROVAL_ROLES, field="approval role"), None
    if kind == "named" and value:
        return None, require_text(value, field="named approver", max_length=100)
    raise ValidationError(
        f"step spec must be role:<role> or named:<actor>: {spec!r}",
        code="approval_step_spec_invalid",
    )


def _subject(
    conn: sqlite3.Connection,
    subject_kind: str,
    subject_id: int,
    amount_cents: int | None,
    amount_bp: int | None,
) -> tuple[str, int | None, int | None]:
    """Validate the subject and snapshot its amount."""
    if subject_kind == "purchase_order":
        order = fetch_one(conn, "SELECT * FROM purchase_orders WHERE id = ?", (subject_id,))
        if order is None:
            raise NotFoundError(
                f"purchase order {subject_id} does not exist",
                code="purchase_order_not_found",
            )
        require_status(
            order,
            ("draft",),
            f"purchase order {order['reference']} is {order['status']};"
            " approval is sought while it is a draft",
            code="approval_subject_not_draft",
        )
        total = int(order["total_cents"])
        if amount_cents is not None and amount_cents != total:
            raise ValidationError(
                f"amount {amount_cents} does not match purchase order total {total};"
                " the chain snapshots the order total",
                code="approval_amount_mismatch",
            )
        if amount_bp is not None:
            raise ValidationError(
                "a purchase order chain takes no basis-point amount",
                code="approval_amount_mismatch",
            )
        return str(order["reference"]), total, None
    customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (subject_id,))
    if customer is None:
        raise NotFoundError(f"customer {subject_id} does not exist", code="customer_not_found")
    require_status(
        customer,
        ("active", "on_hold"),
        f"customer {customer['name']} is closed; no approval can change it",
        code="approval_subject_closed",
    )
    if subject_kind == "price_discount":
        if amount_bp is None or amount_cents is not None:
            raise ValidationError(
                "a price discount chain needs amount_bp and no amount_cents",
                code="approval_amount_mismatch",
            )
        if not 0 <= amount_bp <= 10_000:
            raise ValidationError(
                f"discount must be 0-10000 basis points: {amount_bp}",
                code="discount_invalid",
            )
        return str(customer["name"]), None, amount_bp
    if amount_cents is None or amount_bp is not None:
        raise ValidationError(
            "a credit limit chain needs amount_cents and no amount_bp",
            code="approval_amount_mismatch",
        )
    require_non_negative_cents(amount_cents, field="credit limit")
    return str(customer["name"]), amount_cents, None


def create_chain(
    db: Database,
    *,
    actor: str,
    subject_kind: str,
    subject_id: int,
    title: str,
    steps: list[str],
    requested_on: date,
    expires_on: date,
    amount_cents: int | None = None,
    amount_bp: int | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_kind = require_choice(subject_kind, SUBJECT_KINDS, field="approval subject kind")
    clean_title = require_text(title, field="approval title")
    if not steps:
        raise ValidationError(
            "an approval chain needs at least one step", code="approval_steps_required"
        )
    if len(steps) > MAX_STEPS:
        raise ValidationError(
            f"an approval chain has at most {MAX_STEPS} steps: {len(steps)} given",
            code="approval_steps_too_many",
        )
    parsed = [parse_step_spec(spec) for spec in steps]
    require_date_not_before(
        expires_on,
        requested_on.isoformat(),
        f"expiry {expires_on.isoformat()} is before requested {requested_on.isoformat()}",
        code="approval_expiry_before_request",
    )
    with db.transaction() as conn:
        subject_reference, snap_cents, snap_bp = _subject(
            conn, clean_kind, subject_id, amount_cents, amount_bp
        )
        live = fetch_one(
            conn,
            "SELECT reference FROM approval_chains WHERE subject_kind = ?"
            " AND subject_id = ? AND status = 'pending'",
            (clean_kind, subject_id),
        )
        if live is not None:
            raise ConflictError(
                f"{clean_kind} {subject_reference} already has pending"
                f" approval chain {live['reference']}",
                code="approval_chain_already_pending",
            )
        cursor = conn.execute(
            "INSERT INTO approval_chains (reference, subject_kind, subject_id,"
            " subject_reference, title, amount_cents, amount_bp, requested_by,"
            " requested_on, expires_on, notes, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_kind,
                subject_id,
                subject_reference,
                clean_title,
                snap_cents,
                snap_bp,
                actor,
                requested_on.isoformat(),
                expires_on.isoformat(),
                optional_text(notes, field="notes"),
                db.now_iso(),
            ),
        )
        chain_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "approval_chains", chain_id, "APR")
        for number, (role, named) in enumerate(parsed, 1):
            conn.execute(
                "INSERT INTO approval_steps (chain_id, step_number, required_role,"
                " named_approver, created_at) VALUES (?, ?, ?, ?, ?)",
                (chain_id, number, role, named, db.now_iso()),
            )
        db.audit(
            conn,
            actor,
            "approval.create",
            "approval_chain",
            chain_id,
            {
                "reference": reference,
                "subject_kind": clean_kind,
                "subject_reference": subject_reference,
                "amount_cents": snap_cents,
                "amount_bp": snap_bp,
                "steps": len(parsed),
                "expires_on": expires_on.isoformat(),
            },
        )
        return chain_row(conn, chain_id)


def get_chain(db: Database, chain_id: int) -> Row:
    with db.read() as conn:
        return chain_row(conn, chain_id)


def list_chains(
    db: Database,
    *,
    status: str | None = None,
    subject_kind: str | None = None,
    requested_by: str | None = None,
    as_of: date | None = None,
) -> list[Row]:
    clean_status = choice_or_none(status, CHAIN_STATUSES, field="approval status")
    clean_kind = choice_or_none(subject_kind, SUBJECT_KINDS, field="approval subject kind")
    when = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            _SELECT + " WHERE (? IS NULL OR c.status = ?)"
            " AND (? IS NULL OR c.subject_kind = ?)"
            " AND (? IS NULL OR c.requested_by = ?)"
            " ORDER BY c.expires_on, c.id",
            (
                clean_status,
                clean_status,
                clean_kind,
                clean_kind,
                requested_by,
                requested_by,
            ),
        )
    for row in rows:
        row["is_expired"] = row["status"] == "pending" and str(row["expires_on"]) < when.isoformat()
        row["days_to_expiry"] = (date.fromisoformat(str(row["expires_on"])) - when).days
    return rows


def _delegation_for(
    conn: sqlite3.Connection, *, delegate: str, delegator: str, kind: str, on: date
) -> Row | None:
    return fetch_one(
        conn,
        "SELECT * FROM approval_delegations WHERE delegate = ? AND delegator = ?"
        " AND revoked_on IS NULL AND starts_on <= ? AND ends_on >= ?"
        " AND (subject_kind IS NULL OR subject_kind = ?) ORDER BY id",
        (delegate, delegator, on.isoformat(), on.isoformat(), kind),
    )


def decide_step(
    db: Database,
    *,
    actor: str,
    chain_id: int,
    decision: str,
    decided_on: date,
    as_role: str | None = None,
    notes: str | None = None,
) -> Row:
    """Decide the current step; steps are decided strictly in order."""
    actor = require_actor(actor)
    clean_decision = require_choice(decision, DECISIONS, field="approval decision")
    clean_role = choice_or_none(as_role, APPROVAL_ROLES, field="approval role")
    with db.transaction() as conn:
        chain = chain_row(conn, chain_id)
        require_status(
            chain,
            ("pending",),
            f"approval chain {chain['reference']} is {chain['status']} and cannot be decided",
            code="approval_chain_not_pending",
        )
        require_date_not_before(
            decided_on,
            chain["requested_on"],
            f"decided {decided_on.isoformat()} before requested {chain['requested_on']}",
            code="approval_decided_before_request",
        )
        if decided_on.isoformat() > str(chain["expires_on"]):
            raise StateError(
                f"approval chain {chain['reference']} expired on"
                f" {chain['expires_on']}; it can no longer be decided",
                code="approval_chain_expired",
            )
        require_segregated(
            actor,
            chain["requested_by"],
            "the requester cannot decide their own approval chain",
            code="approval_segregation",
        )
        steps: list[Row] = chain["steps"]
        prior_deciders = {str(s["decided_by"]) for s in steps if s["decided_by"]}
        if actor in prior_deciders:
            raise ConflictError(
                f"{actor} already decided a step of chain {chain['reference']};"
                " no actor decides two steps of one chain",
                code="approval_segregation",
            )
        step = next(s for s in steps if s["status"] == "pending")
        delegated_from: str | None = None
        if step["named_approver"] is not None:
            named = str(step["named_approver"])
            if actor != named:
                delegation = _delegation_for(
                    conn,
                    delegate=actor,
                    delegator=named,
                    kind=str(chain["subject_kind"]),
                    on=decided_on,
                )
                if delegation is None:
                    raise ConflictError(
                        f"step {step['step_number']} of {chain['reference']} is for"
                        f" {named}; {actor} holds no delegation from them"
                        f" covering {decided_on.isoformat()}",
                        code="approval_not_named_approver",
                    )
                delegated_from = named
            if clean_role is not None:
                raise ValidationError(
                    "a named step is decided as that person, not as a role",
                    code="approval_role_not_applicable",
                )
        else:
            if clean_role != step["required_role"]:
                raise ConflictError(
                    f"step {step['step_number']} of {chain['reference']} needs role"
                    f" {step['required_role']}; stated role is {clean_role or 'none'}",
                    code="approval_role_required",
                )
        new_step_status = "approved" if clean_decision == "approve" else "rejected"
        conn.execute(
            "UPDATE approval_steps SET status = ?, decided_by = ?, decided_on = ?,"
            " decided_as_role = ?, delegated_from = ?, decision_notes = ? WHERE id = ?",
            (
                new_step_status,
                actor,
                decided_on.isoformat(),
                clean_role,
                delegated_from,
                optional_text(notes, field="decision notes"),
                step["id"],
            ),
        )
        remaining = [s for s in steps if s["status"] == "pending" and s["id"] != step["id"]]
        chain_status = "pending"
        if clean_decision == "reject":
            chain_status = "rejected"
        elif not remaining:
            chain_status = "approved"
        if chain_status != "pending":
            conn.execute(
                "UPDATE approval_chains SET status = ?, decided_on = ? WHERE id = ?",
                (chain_status, decided_on.isoformat(), chain_id),
            )
        db.audit(
            conn,
            actor,
            f"approval.{clean_decision}",
            "approval_chain",
            chain_id,
            {
                "reference": chain["reference"],
                "step_number": step["step_number"],
                "chain_status": chain_status,
                "decided_as_role": clean_role,
                "delegated_from": delegated_from,
            },
        )
        return chain_row(conn, chain_id)


def cancel_chain(
    db: Database, *, actor: str, chain_id: int, reason: str, cancelled_on: date
) -> Row:
    """Only the requester withdraws a pending chain."""
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        chain = chain_row(conn, chain_id)
        require_status(
            chain,
            ("pending",),
            f"approval chain {chain['reference']} is {chain['status']} and cannot be cancelled",
            code="approval_chain_not_pending",
        )
        if actor != chain["requested_by"]:
            raise ConflictError(
                f"only the requester {chain['requested_by']} can cancel chain {chain['reference']}",
                code="approval_cancel_not_requester",
            )
        require_date_not_before(
            cancelled_on,
            chain["requested_on"],
            f"cancelled {cancelled_on.isoformat()} before requested {chain['requested_on']}",
            code="approval_cancelled_before_request",
        )
        conn.execute(
            "UPDATE approval_chains SET status = 'cancelled', cancelled_by = ?,"
            " cancelled_on = ?, cancel_reason = ? WHERE id = ?",
            (actor, cancelled_on.isoformat(), clean_reason, chain_id),
        )
        db.audit(
            conn,
            actor,
            "approval.cancel",
            "approval_chain",
            chain_id,
            {"reference": chain["reference"], "reason": clean_reason},
        )
        return chain_row(conn, chain_id)


def expire_chains(db: Database, *, actor: str, as_of: date) -> Row:
    """Sweep pending chains past expiry to ``expired``."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        rows = fetch_all(
            conn,
            "SELECT id, reference FROM approval_chains"
            " WHERE status = 'pending' AND expires_on < ? ORDER BY id",
            (as_of.isoformat(),),
        )
        for row in rows:
            conn.execute("UPDATE approval_chains SET status = 'expired' WHERE id = ?", (row["id"],))
            db.audit(
                conn,
                actor,
                "approval.expire",
                "approval_chain",
                int(row["id"]),
                {"reference": row["reference"], "as_of": as_of.isoformat()},
            )
    return {
        "as_of": as_of.isoformat(),
        "expired_count": len(rows),
        "expired_references": [row["reference"] for row in rows],
    }
