"""Insurance claims: notified, assessed, settled, rejected, closed.

Money is exact: the insurer pays at most the amount claimed less
the excess the yard bears, and never more than the policy limit
less that excess. A claim must fall inside the policy period --
cover that had expired when the loss occurred pays nothing, and
recording it anyway would flatter the claims ratio.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.insurance import _policy_row
from standfast.money import require_non_negative_cents
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor, require_choice, require_text

CLAIM_STATUSES = ("notified", "assessed", "settled", "rejected", "closed")
OPEN_CLAIM_STATUSES = ("notified", "assessed")


def _claim_row(conn: sqlite3.Connection, claim_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT c.*, p.reference AS policy_reference, p.kind AS policy_kind,"
        " p.insurer, p.cover_limit_cents, p.excess_cents AS policy_excess_cents"
        " FROM insurance_claims c"
        " JOIN insurance_policies p ON p.id = c.policy_id WHERE c.id = ?",
        (claim_id,),
    )
    if row is None:
        raise NotFoundError(f"insurance claim {claim_id} does not exist", code="claim_not_found")
    row["net_recovery_cents"] = (
        int(row["amount_settled_cents"]) if row["amount_settled_cents"] is not None else None
    )
    return row


def _require_link(conn: sqlite3.Connection, table: str, row_id: int | None, label: str) -> None:
    if row_id is None:
        return
    found = fetch_one(conn, f"SELECT id FROM {table} WHERE id = ?", (row_id,))  # noqa: S608
    if found is None:
        raise NotFoundError(f"{label} {row_id} does not exist", code=f"{label}_not_found")


def notify_claim(
    db: Database,
    *,
    actor: str,
    policy_id: int,
    occurred_on: date,
    notified_on: date,
    description: str,
    amount_claimed_cents: int,
    incident_id: int | None = None,
    hire_id: int | None = None,
    job_id: int | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_description = require_text(description, field="claim description", max_length=1000)
    require_non_negative_cents(amount_claimed_cents, field="amount claimed")
    if amount_claimed_cents == 0:
        raise ValidationError("amount claimed must be positive", code="claim_amount_invalid")
    if notified_on < occurred_on:
        raise ValidationError(
            "a claim cannot be notified before it occurred", code="claim_dates_invalid"
        )
    with db.transaction() as conn:
        policy = _policy_row(conn, policy_id)
        if policy["status"] == "cancelled":
            raise StateError(
                f"policy {policy['reference']} is cancelled; no new claims",
                code="claim_policy_cancelled",
            )
        if not str(policy["valid_from"]) <= occurred_on.isoformat() <= str(policy["valid_to"]):
            raise ValidationError(
                f"loss on {occurred_on.isoformat()} falls outside policy"
                f" {policy['reference']} cover {policy['valid_from']} to"
                f" {policy['valid_to']}",
                code="claim_outside_cover",
            )
        _require_link(conn, "incidents", incident_id, "incident")
        _require_link(conn, "hires", hire_id, "hire")
        _require_link(conn, "jobs", job_id, "job")
        cursor = conn.execute(
            "INSERT INTO insurance_claims (reference, policy_id, incident_id, hire_id,"
            " job_id, occurred_on, notified_on, description, amount_claimed_cents,"
            " created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                policy_id,
                incident_id,
                hire_id,
                job_id,
                occurred_on.isoformat(),
                notified_on.isoformat(),
                clean_description,
                amount_claimed_cents,
                actor,
                db.now_iso(),
            ),
        )
        claim_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "insurance_claims", claim_id, "CLM")
        db.audit(
            conn,
            actor=actor,
            action="claim.notify",
            entity_type="insurance_claim",
            entity_id=claim_id,
            detail={
                "reference": reference,
                "policy_id": policy_id,
                "amount_claimed_cents": amount_claimed_cents,
            },
        )
        return _claim_row(conn, claim_id)


def get_claim(db: Database, claim_id: int) -> Row:
    with db.read() as conn:
        return _claim_row(conn, claim_id)


def list_claims(
    db: Database, *, status: str | None = None, policy_id: int | None = None
) -> list[Row]:
    clauses: list[str] = []
    params: list[object] = []
    if status is not None:
        clauses.append("c.status = ?")
        params.append(require_choice(status, CLAIM_STATUSES, field="claim status"))
    if policy_id is not None:
        clauses.append("c.policy_id = ?")
        params.append(policy_id)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT c.*, p.reference AS policy_reference, p.kind AS policy_kind"  # noqa: S608
            f" FROM insurance_claims c JOIN insurance_policies p ON p.id = c.policy_id{where}"
            " ORDER BY c.notified_on, c.id",
            tuple(params),
        )


def assess_claim(db: Database, *, actor: str, claim_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        claim = _claim_row(conn, claim_id)
        if claim["status"] != "notified":
            raise StateError(
                f"claim {claim['reference']} is {claim['status']}; only a notified"
                " claim can be assessed",
                code="claim_state_invalid",
            )
        conn.execute(
            "UPDATE insurance_claims SET status = 'assessed', assessed_by = ?,"
            " assessed_at = ? WHERE id = ?",
            (actor, db.now_iso(), claim_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="claim.assess",
            entity_type="insurance_claim",
            entity_id=claim_id,
            detail={"reference": claim["reference"]},
        )
        return _claim_row(conn, claim_id)


def settle_claim(
    db: Database,
    *,
    actor: str,
    claim_id: int,
    settled_on: date,
    amount_settled_cents: int,
    excess_applied_cents: int | None = None,
) -> Row:
    """Settle with the excess applied; defaults to the policy excess,
    capped at the amount claimed (a small loss is all excess)."""
    actor = require_actor(actor)
    require_non_negative_cents(amount_settled_cents, field="amount settled")
    if excess_applied_cents is not None:
        require_non_negative_cents(excess_applied_cents, field="excess applied")
    with db.transaction() as conn:
        claim = _claim_row(conn, claim_id)
        if claim["status"] not in OPEN_CLAIM_STATUSES:
            raise StateError(
                f"claim {claim['reference']} is {claim['status']}; only an open claim can settle",
                code="claim_state_invalid",
            )
        if settled_on.isoformat() < str(claim["notified_on"]):
            raise ValidationError(
                "settlement cannot predate notification", code="claim_dates_invalid"
            )
        claimed = int(claim["amount_claimed_cents"])
        excess = (
            min(int(claim["policy_excess_cents"]), claimed)
            if excess_applied_cents is None
            else excess_applied_cents
        )
        if excess > claimed:
            raise ValidationError(
                "excess applied cannot exceed the amount claimed",
                code="claim_excess_invalid",
            )
        if excess > int(claim["cover_limit_cents"]):
            raise ValidationError(
                "excess applied cannot exceed the cover limit",
                code="claim_excess_invalid",
            )
        payable_cap = min(claimed, int(claim["cover_limit_cents"])) - excess
        if amount_settled_cents > payable_cap:
            raise ValidationError(
                f"settlement exceeds what the policy can pay: claimed {claimed},"
                f" limit {claim['cover_limit_cents']}, excess {excess},"
                f" so at most {payable_cap} cents",
                code="claim_settlement_exceeds_cover",
            )
        conn.execute(
            "UPDATE insurance_claims SET status = 'settled', settled_on = ?,"
            " amount_settled_cents = ?, excess_applied_cents = ? WHERE id = ?",
            (settled_on.isoformat(), amount_settled_cents, excess, claim_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="claim.settle",
            entity_type="insurance_claim",
            entity_id=claim_id,
            detail={
                "reference": claim["reference"],
                "amount_settled_cents": amount_settled_cents,
                "excess_applied_cents": excess,
            },
        )
        return _claim_row(conn, claim_id)


def reject_claim(db: Database, *, actor: str, claim_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="rejection reason")
    with db.transaction() as conn:
        claim = _claim_row(conn, claim_id)
        if claim["status"] not in OPEN_CLAIM_STATUSES:
            raise StateError(
                f"claim {claim['reference']} is {claim['status']}; only an open"
                " claim can be rejected",
                code="claim_state_invalid",
            )
        conn.execute(
            "UPDATE insurance_claims SET status = 'rejected', rejection_reason = ? WHERE id = ?",
            (clean_reason, claim_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="claim.reject",
            entity_type="insurance_claim",
            entity_id=claim_id,
            detail={"reference": claim["reference"], "reason": clean_reason},
        )
        return _claim_row(conn, claim_id)


def close_claim(db: Database, *, actor: str, claim_id: int, closed_on: date) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        claim = _claim_row(conn, claim_id)
        if claim["status"] not in ("settled", "rejected"):
            raise StateError(
                f"claim {claim['reference']} is {claim['status']}; only a settled"
                " or rejected claim can close",
                code="claim_state_invalid",
            )
        if closed_on.isoformat() < str(claim["notified_on"]):
            raise ValidationError("closure cannot predate notification", code="claim_dates_invalid")
        conn.execute(
            "UPDATE insurance_claims SET status = 'closed', closed_on = ? WHERE id = ?",
            (closed_on.isoformat(), claim_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="claim.close",
            entity_type="insurance_claim",
            entity_id=claim_id,
            detail={"reference": claim["reference"]},
        )
        return _claim_row(conn, claim_id)
