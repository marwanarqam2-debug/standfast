"""Approval delegations: dated, scoped, revocable authority.

A delegation lets a named approver hand their step authority to
someone else for a stated window -- leave cover, not a permanent
transfer. It may be scoped to one subject kind; unscoped covers
all three. Overlapping delegations from one delegator to
different delegates for the same scope are refused, because two
people both holding the same authority makes the audit trail
ambiguous about who was expected to act. Revocation is by the
delegator or whoever recorded the delegation, with a reason,
and takes effect immediately: decisions already made under it
stand, later ones are refused.
"""

from __future__ import annotations

from datetime import date

from standfast.approvals import SUBJECT_KINDS
from standfast.errors import ConflictError, NotFoundError, StateError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    choice_or_none,
    require_actor,
    require_date_not_before,
    require_text,
)


def create_delegation(
    db: Database,
    *,
    actor: str,
    delegator: str,
    delegate: str,
    starts_on: date,
    ends_on: date,
    reason: str,
    subject_kind: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_delegator = require_text(delegator, field="delegator", max_length=100)
    clean_delegate = require_text(delegate, field="delegate", max_length=100)
    clean_reason = require_text(reason, field="delegation reason")
    clean_kind = choice_or_none(subject_kind, SUBJECT_KINDS, field="approval subject kind")
    if clean_delegate == clean_delegator:
        raise ConflictError("a delegation to oneself delegates nothing", code="delegation_to_self")
    require_date_not_before(
        ends_on,
        starts_on.isoformat(),
        f"delegation ends {ends_on.isoformat()} before it starts {starts_on.isoformat()}",
        code="delegation_window_invalid",
    )
    with db.transaction() as conn:
        overlap = fetch_one(
            conn,
            "SELECT * FROM approval_delegations WHERE delegator = ?"
            " AND revoked_on IS NULL AND starts_on <= ? AND ends_on >= ?"
            " AND (subject_kind IS NULL OR ? IS NULL OR subject_kind = ?)"
            " ORDER BY id",
            (
                clean_delegator,
                ends_on.isoformat(),
                starts_on.isoformat(),
                clean_kind,
                clean_kind,
            ),
        )
        if overlap is not None:
            raise ConflictError(
                f"{clean_delegator} already delegates to {overlap['delegate']}"
                f" for {overlap['starts_on']} to {overlap['ends_on']}"
                f" ({overlap['subject_kind'] or 'all subjects'});"
                " revoke it before delegating again",
                code="delegation_overlap",
            )
        cursor = conn.execute(
            "INSERT INTO approval_delegations (delegator, delegate, subject_kind,"
            " starts_on, ends_on, reason, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_delegator,
                clean_delegate,
                clean_kind,
                starts_on.isoformat(),
                ends_on.isoformat(),
                clean_reason,
                actor,
                db.now_iso(),
            ),
        )
        delegation_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "approval.delegation_create",
            "approval_delegation",
            delegation_id,
            {
                "delegator": clean_delegator,
                "delegate": clean_delegate,
                "subject_kind": clean_kind,
                "starts_on": starts_on.isoformat(),
                "ends_on": ends_on.isoformat(),
            },
        )
        row = fetch_one(conn, "SELECT * FROM approval_delegations WHERE id = ?", (delegation_id,))
        assert row is not None
        return row


def list_delegations(
    db: Database,
    *,
    delegate: str | None = None,
    delegator: str | None = None,
    as_of: date | None = None,
) -> list[Row]:
    when = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT * FROM approval_delegations"
            " WHERE (? IS NULL OR delegate = ?) AND (? IS NULL OR delegator = ?)"
            " ORDER BY starts_on, id",
            (delegate, delegate, delegator, delegator),
        )
    for row in rows:
        row["is_active"] = row["revoked_on"] is None and str(
            row["starts_on"]
        ) <= when.isoformat() <= str(row["ends_on"])
    return rows


def revoke_delegation(
    db: Database, *, actor: str, delegation_id: int, reason: str, revoked_on: date
) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="revoke reason")
    with db.transaction() as conn:
        row = fetch_one(conn, "SELECT * FROM approval_delegations WHERE id = ?", (delegation_id,))
        if row is None:
            raise NotFoundError(
                f"approval delegation {delegation_id} does not exist",
                code="delegation_not_found",
            )
        if row["revoked_on"] is not None:
            raise StateError(
                f"delegation {delegation_id} was already revoked on {row['revoked_on']}",
                code="delegation_already_revoked",
            )
        if actor not in (row["delegator"], row["created_by"]):
            raise ConflictError(
                "only the delegator or whoever recorded the delegation can revoke it",
                code="delegation_revoke_not_owner",
            )
        require_date_not_before(
            revoked_on,
            row["starts_on"],
            f"revoked {revoked_on.isoformat()} before the delegation starts {row['starts_on']}",
            code="delegation_revoked_before_start",
        )
        conn.execute(
            "UPDATE approval_delegations SET revoked_by = ?, revoked_on = ?,"
            " revoke_reason = ? WHERE id = ?",
            (actor, revoked_on.isoformat(), clean_reason, delegation_id),
        )
        db.audit(
            conn,
            actor,
            "approval.delegation_revoke",
            "approval_delegation",
            delegation_id,
            {"delegator": row["delegator"], "delegate": row["delegate"]},
        )
        updated = fetch_one(
            conn, "SELECT * FROM approval_delegations WHERE id = ?", (delegation_id,)
        )
        assert updated is not None
        return updated
