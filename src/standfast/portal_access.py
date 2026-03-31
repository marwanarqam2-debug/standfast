"""Portal access grants: who at a customer may see what, until when.

A pack definition (migration 44) is the customer's schedule; a
grant is a named contact's permission over a subset of the pack
sections for an inclusive date window. Expiry is derived with the
shared window rule, revocation is a stored decision with a reason,
and every check or grant-bound generation writes an access-log row
-- record only, nothing is sent and no login exists to check
against. The log is the evidence a person reviewed access before
a pack left the yard.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.dates import window_state
from standfast.errors import ConflictError, ValidationError
from standfast.portal_sections import PACK_SECTIONS, parse_sections
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, filtered_rows, require_row
from standfast.validate import (
    clean_email,
    optional_text,
    require_actor,
    require_choice,
    require_date_range,
    require_status,
    require_text,
)

GRANT_STATUSES = ("active", "revoked")
GRANT_STATES = ("pending", "active", "expired", "revoked")
ACCESS_ACTIONS = ("check", "generate")


def grant_state(row: Row, as_of: date) -> str:
    """Derived state: revoked, pending, active or expired."""
    if row["status"] == "revoked":
        return "revoked"
    return window_state(
        as_of,
        date.fromisoformat(str(row["valid_from"])),
        date.fromisoformat(str(row["valid_to"])),
    )


def _decorate(row: Row, as_of: date) -> Row:
    row["state"] = grant_state(row, as_of)
    row["section_list"] = str(row["sections"]).split(",")
    row["days_remaining"] = (date.fromisoformat(str(row["valid_to"])) - as_of).days
    return row


def grant_row(conn: sqlite3.Connection, grant_id: int) -> Row:
    return require_row(
        conn,
        "SELECT g.*, c.name AS customer_name FROM portal_access_grants g"
        " JOIN customers c ON c.id = g.customer_id WHERE g.id = ?",
        (grant_id,),
        f"portal access grant {grant_id} does not exist",
        code="portal_grant_not_found",
    )


def create_grant(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    contact_name: str,
    contact_email: str,
    sections: str,
    valid_from: date,
    valid_to: date,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_name = require_text(contact_name, field="contact name")
    email = clean_email(contact_email)
    if email is None:
        raise ValidationError("contact email is required", code="portal_grant_email_required")
    clean_sections = parse_sections(sections)
    require_date_range(valid_from, valid_to, start_field="valid from", end_field="valid to")
    with db.transaction() as conn:
        require_row(
            conn,
            "SELECT id, status FROM customers WHERE id = ?",
            (customer_id,),
            f"customer {customer_id} does not exist",
            code="customer_not_found",
        )
        overlap = fetch_all(
            conn,
            "SELECT id, reference FROM portal_access_grants"
            " WHERE customer_id = ? AND contact_email = ? AND status = 'active'"
            " AND valid_from <= ? AND valid_to >= ?",
            (customer_id, email, valid_to.isoformat(), valid_from.isoformat()),
        )
        if overlap:
            raise ConflictError(
                f"contact already has active grant {overlap[0]['reference']}"
                " overlapping this window; revoke it or choose another window",
                code="portal_grant_overlap",
            )
        cursor = conn.execute(
            "INSERT INTO portal_access_grants (reference, customer_id, contact_name,"
            " contact_email, sections, valid_from, valid_to, notes, granted_by,"
            " created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                customer_id,
                clean_name,
                email,
                ",".join(clean_sections),
                valid_from.isoformat(),
                valid_to.isoformat(),
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        grant_id = int(cursor.lastrowid or 0)
        assign_reference(conn, "portal_access_grants", grant_id, "PGRANT")
        db.audit(
            conn,
            actor,
            "portal.grant_create",
            "portal_access_grant",
            grant_id,
            {"customer_id": customer_id, "sections": clean_sections},
        )
        return _decorate(grant_row(conn, grant_id), valid_from)


def list_grants(
    db: Database,
    *,
    as_of: date,
    status: str | None = None,
    state: str | None = None,
    customer_id: int | None = None,
) -> list[Row]:
    if status is not None:
        require_choice(status, GRANT_STATUSES, field="grant status")
    if state is not None:
        require_choice(state, GRANT_STATES, field="grant state")
    rows = filtered_rows(
        db,
        "SELECT g.*, c.name AS customer_name FROM portal_access_grants g"
        " JOIN customers c ON c.id = g.customer_id",
        filters={"g.status = ?": status, "g.customer_id = ?": customer_id},
        suffix=" ORDER BY g.valid_to, g.id",
    )
    decorated = [_decorate(row, as_of) for row in rows]
    return [row for row in decorated if state is None or row["state"] == state]


def get_grant(db: Database, grant_id: int, *, as_of: date) -> Row:
    with db.read() as conn:
        grant = _decorate(grant_row(conn, grant_id), as_of)
        grant["access_log"] = fetch_all(
            conn,
            "SELECT * FROM portal_access_log WHERE grant_id = ? ORDER BY recorded_on DESC, id DESC",
            (grant_id,),
        )
    return grant


def revoke_grant(db: Database, *, actor: str, grant_id: int, reason: str, revoked_on: date) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="revoke reason")
    with db.transaction() as conn:
        grant = grant_row(conn, grant_id)
        require_status(
            grant,
            ("active",),
            f"grant {grant['reference']} is already revoked",
            code="portal_grant_transition_invalid",
        )
        conn.execute(
            "UPDATE portal_access_grants SET status = 'revoked', revoked_by = ?,"
            " revoked_on = ?, revoke_reason = ? WHERE id = ?",
            (actor, revoked_on.isoformat(), clean_reason, grant_id),
        )
        db.audit(
            conn,
            actor,
            "portal.grant_revoke",
            "portal_access_grant",
            grant_id,
            {"reason": clean_reason},
        )
        return _decorate(grant_row(conn, grant_id), revoked_on)


def permitted_sections(grant: Row, requested: list[str]) -> list[str]:
    """Requested sections the grant covers, in requested order."""
    allowed = set(str(grant["sections"]).split(","))
    return [name for name in requested if name in allowed]


def denial_reason(grant: Row, *, as_of: date, customer_id: int, sections: list[str]) -> str | None:
    """Why this grant does not cover the ask, or ``None`` if it does."""
    state = grant_state(grant, as_of)
    if state != "active":
        return f"grant {grant['reference']} is {state} on {as_of.isoformat()}"
    if int(grant["customer_id"]) != customer_id:
        return f"grant {grant['reference']} belongs to another customer"
    missing = [name for name in sections if name not in permitted_sections(grant, sections)]
    if missing:
        return (
            f"grant {grant['reference']} does not cover section(s) {', '.join(missing)}"
            f"; it covers {grant['sections']}"
        )
    return None


def record_access(
    db: Database,
    conn: sqlite3.Connection,
    *,
    actor: str,
    grant_id: int,
    action: str,
    outcome: str,
    recorded_on: date,
    sections: list[str] | None = None,
    detail: str | None = None,
    pack_id: int | None = None,
    generation_id: int | None = None,
) -> int:
    """Append one access-log row inside the caller's transaction."""
    cursor = conn.execute(
        "INSERT INTO portal_access_log (grant_id, pack_id, generation_id, action,"
        " outcome, sections, detail, recorded_on, recorded_by, recorded_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            grant_id,
            pack_id,
            generation_id,
            action,
            outcome,
            ",".join(sections) if sections else None,
            detail,
            recorded_on.isoformat(),
            actor,
            db.now_iso(),
        ),
    )
    return int(cursor.lastrowid or 0)


def check_access(
    db: Database,
    *,
    actor: str,
    grant_id: int,
    sections: str,
    as_of: date,
    customer_id: int | None = None,
) -> Row:
    """Check a grant against sections and log the outcome either way.

    A denied check is an answer, not an exception: the caller gets
    ``allowed`` false with the reason, and the log keeps both.
    """
    actor = require_actor(actor)
    requested = parse_sections(sections)
    with db.transaction() as conn:
        grant = grant_row(conn, grant_id)
        reason = denial_reason(
            grant,
            as_of=as_of,
            customer_id=customer_id if customer_id is not None else int(grant["customer_id"]),
            sections=requested,
        )
        outcome = "allowed" if reason is None else "denied"
        log_id = record_access(
            db,
            conn,
            actor=actor,
            grant_id=grant_id,
            action="check",
            outcome=outcome,
            recorded_on=as_of,
            sections=requested,
            detail=reason,
        )
        db.audit(
            conn,
            actor,
            "portal.access_check",
            "portal_access_grant",
            grant_id,
            {"outcome": outcome, "sections": requested},
        )
        decorated = _decorate(grant, as_of)
    return {
        "grant": decorated,
        "allowed": reason is None,
        "outcome": outcome,
        "reason": reason,
        "sections": requested,
        "permitted_sections": permitted_sections(decorated, requested),
        "access_log_id": log_id,
        "record_only": True,
    }


__all__ = [
    "ACCESS_ACTIONS",
    "GRANT_STATES",
    "GRANT_STATUSES",
    "PACK_SECTIONS",
    "check_access",
    "create_grant",
    "denial_reason",
    "get_grant",
    "grant_row",
    "grant_state",
    "list_grants",
    "permitted_sections",
    "record_access",
    "revoke_grant",
]
