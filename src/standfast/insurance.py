"""Insurance policies: cover bought for a period, honestly dated.

A policy is active, cancelled, or -- derived from its dates --
expired or not yet in force. Expiry is never stored: a policy
valid to 2026-12-31 covers that day and no later one, so cover
checks compare dates, not a status someone forgot to update.
Cancelling needs a reason and keeps the row for claims history.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_date_range,
    require_text,
)

POLICY_KINDS = ("public_liability", "employers_liability", "plant", "vehicle")
POLICY_STATUSES = ("active", "cancelled")


def policy_state(row: Row, as_of: date) -> str:
    """Derived state: cancelled, pending, active or expired."""
    if row["status"] == "cancelled":
        return "cancelled"
    if as_of.isoformat() < str(row["valid_from"]):
        return "pending"
    if as_of.isoformat() > str(row["valid_to"]):
        return "expired"
    return "active"


def _decorate(row: Row, as_of: date) -> Row:
    row["state"] = policy_state(row, as_of)
    row["days_remaining"] = (date.fromisoformat(str(row["valid_to"])) - as_of).days
    return row


def _policy_row(conn: sqlite3.Connection, policy_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM insurance_policies WHERE id = ?", (policy_id,))
    if row is None:
        raise NotFoundError(f"insurance policy {policy_id} does not exist", code="policy_not_found")
    return row


def create_policy(
    db: Database,
    *,
    actor: str,
    kind: str,
    insurer: str,
    policy_number: str,
    cover_limit_cents: int,
    valid_from: date,
    valid_to: date,
    excess_cents: int = 0,
    premium_cents: int = 0,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_kind = require_choice(kind, POLICY_KINDS, field="policy kind")
    clean_insurer = require_text(insurer, field="insurer")
    clean_number = require_text(policy_number, field="policy number", max_length=100)
    require_non_negative_cents(cover_limit_cents, field="cover limit")
    require_non_negative_cents(excess_cents, field="excess")
    require_non_negative_cents(premium_cents, field="premium")
    if cover_limit_cents == 0:
        raise ValidationError("cover limit must be positive", code="policy_cover_invalid")
    if excess_cents >= cover_limit_cents:
        raise ValidationError(
            "excess must stay below the cover limit", code="policy_excess_invalid"
        )
    require_date_range(valid_from, valid_to, start_field="valid from", end_field="valid to")
    with db.transaction() as conn:
        duplicate = fetch_one(
            conn,
            "SELECT id FROM insurance_policies WHERE insurer = ? AND policy_number = ?"
            " AND status = 'active' AND valid_from <= ? AND valid_to >= ?",
            (clean_insurer, clean_number, valid_to.isoformat(), valid_from.isoformat()),
        )
        if duplicate is not None:
            raise ConflictError(
                f"policy {clean_number} with {clean_insurer} already covers part of that period"
                f" as policy {duplicate['id']}",
                code="policy_duplicate",
            )
        cursor = conn.execute(
            "INSERT INTO insurance_policies (reference, kind, insurer, policy_number,"
            " cover_limit_cents, excess_cents, premium_cents, valid_from, valid_to,"
            " notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_kind,
                clean_insurer,
                clean_number,
                cover_limit_cents,
                excess_cents,
                premium_cents,
                valid_from.isoformat(),
                valid_to.isoformat(),
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        policy_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "insurance_policies", policy_id, "POL")
        db.audit(
            conn,
            actor=actor,
            action="policy.create",
            entity_type="insurance_policy",
            entity_id=policy_id,
            detail={"reference": reference, "kind": clean_kind, "insurer": clean_insurer},
        )
        return _decorate(_policy_row(conn, policy_id), date.today())


def get_policy(db: Database, policy_id: int, *, as_of: date | None = None) -> Row:
    with db.read() as conn:
        row = _decorate(_policy_row(conn, policy_id), as_of or date.today())
        claims = fetch_all(
            conn,
            "SELECT * FROM insurance_claims WHERE policy_id = ? ORDER BY id",
            (policy_id,),
        )
    row["claims"] = claims
    return row


def list_policies(
    db: Database,
    *,
    kind: str | None = None,
    state: str | None = None,
    as_of: date | None = None,
) -> list[Row]:
    effective = as_of or date.today()
    clauses: list[str] = []
    params: list[object] = []
    if kind is not None:
        clauses.append("kind = ?")
        params.append(require_choice(kind, POLICY_KINDS, field="policy kind"))
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            f"SELECT * FROM insurance_policies{where} ORDER BY valid_to, id",  # noqa: S608
            tuple(params),
        )
    decorated = [_decorate(row, effective) for row in rows]
    if state is not None:
        clean_state = require_choice(
            state, ("active", "pending", "expired", "cancelled"), field="policy state"
        )
        decorated = [row for row in decorated if row["state"] == clean_state]
    return decorated


def cancel_policy(db: Database, *, actor: str, policy_id: int, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    with db.transaction() as conn:
        row = _policy_row(conn, policy_id)
        if row["status"] == "cancelled":
            raise StateError(
                f"policy {row['reference']} is already cancelled",
                code="policy_already_cancelled",
            )
        open_claims = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM insurance_claims WHERE policy_id = ?"
            " AND status IN ('notified', 'assessed')",
            (policy_id,),
        )
        if open_claims is not None and int(open_claims["n"]) > 0:
            raise StateError(
                f"policy {row['reference']} has {open_claims['n']} open claim(s);"
                " settle or close them before cancelling",
                code="policy_open_claims",
            )
        conn.execute(
            "UPDATE insurance_policies SET status = 'cancelled', cancelled_by = ?,"
            " cancelled_at = ?, cancel_reason = ? WHERE id = ?",
            (actor, db.now_iso(), clean_reason, policy_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="policy.cancel",
            entity_type="insurance_policy",
            entity_id=policy_id,
            detail={"reference": row["reference"], "reason": clean_reason},
        )
        return _decorate(_policy_row(conn, policy_id), date.today())


def renew_policy(
    db: Database,
    *,
    actor: str,
    policy_id: int,
    valid_from: date,
    valid_to: date,
    premium_cents: int | None = None,
    cover_limit_cents: int | None = None,
    excess_cents: int | None = None,
) -> Row:
    """Renew as a new policy row; the old period stays of record."""
    with db.read() as conn:
        old = _policy_row(conn, policy_id)
    return create_policy(
        db,
        actor=actor,
        kind=str(old["kind"]),
        insurer=str(old["insurer"]),
        policy_number=str(old["policy_number"]),
        cover_limit_cents=(
            int(old["cover_limit_cents"]) if cover_limit_cents is None else cover_limit_cents
        ),
        valid_from=valid_from,
        valid_to=valid_to,
        excess_cents=int(old["excess_cents"]) if excess_cents is None else excess_cents,
        premium_cents=int(old["premium_cents"]) if premium_cents is None else premium_cents,
        notes=f"Renewal of {old['reference']}",
    )
