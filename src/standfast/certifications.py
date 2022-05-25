"""Crew certification cards: grant, renew, revoke, derived status.

Expiry arithmetic is calendar months, documented here because the
boundaries are where cards are won and lost:

* ``add_months`` clamps the day to the target month's length, so
  31 January plus one month is 28 February (29 in a leap year), and
  29 February plus twelve months is 28 February the next year.
* A card issued on ``D`` with validity ``M`` months is valid through
  the day *before* the ``M``-month anniversary: issued 15 January
  2026 for 12 months, it expires at the end of 14 January 2027. The
  anniversary itself needs the renewed card. Month-end issue follows
  the clamp first: issued 31 January for one month, the anniversary
  clamps to 28 February and the last valid day is 27 February.
* An explicit ``expires_on`` (the date printed on the card) always
  wins over the computed one; it must not precede the issue date.
* A type with no validity never expires unless a date is printed.

Status is derived as of a date, never stored: ``revoked``,
``not_yet_valid``, ``expired``, ``expiring`` (within 30 days,
inclusive) or ``valid``. Renewal creates a new card linked to the
old one; the old card keeps covering the dates it covered, so
historical eligibility answers stay true.
"""

from __future__ import annotations

import calendar
import sqlite3
from datetime import date, timedelta

from standfast.certification_types import certification_type_by_code
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import optional_text, require_actor, require_text

EXPIRING_WITHIN_DAYS = 30

CERT_SELECT = (
    "SELECT c.*, t.code AS type_code, t.name AS type_name,"
    " t.validity_months AS validity_months, m.name AS member_name,"
    " m.role AS member_role, m.crew_id AS crew_id, cr.name AS crew_name"
    " FROM crew_certifications c"
    " JOIN certification_types t ON t.id = c.certification_type_id"
    " JOIN crew_members m ON m.id = c.member_id"
    " JOIN crews cr ON cr.id = m.crew_id"
)


def add_months(day: date, months: int) -> date:
    """``day`` plus calendar months, clamping to the month's length."""
    index = (day.year * 12 + (day.month - 1)) + months
    year, month = divmod(index, 12)
    month += 1
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last))


def expiry_for(issued_on: date, validity_months: int | None) -> date | None:
    """Last valid day for a card, or ``None`` if it never expires."""
    if validity_months is None:
        return None
    return add_months(issued_on, validity_months) - timedelta(days=1)


def derived_status(row: Row, *, as_of: date) -> str:
    if row["revoked_on"] is not None:
        return "revoked"
    if date.fromisoformat(str(row["issued_on"])) > as_of:
        return "not_yet_valid"
    if row["expires_on"] is None:
        return "valid"
    expires = date.fromisoformat(str(row["expires_on"]))
    if expires < as_of:
        return "expired"
    if expires <= as_of + timedelta(days=EXPIRING_WITHIN_DAYS):
        return "expiring"
    return "valid"


def member_row(conn: sqlite3.Connection, member_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT m.*, cr.name AS crew_name FROM crew_members m"
        " JOIN crews cr ON cr.id = m.crew_id WHERE m.id = ?",
        (member_id,),
    )
    if row is None:
        raise NotFoundError(f"crew member {member_id} does not exist", code="crew_member_not_found")
    return row


def certification_row(conn: sqlite3.Connection, certification_id: int) -> Row:
    row = fetch_one(conn, CERT_SELECT + " WHERE c.id = ?", (certification_id,))
    if row is None:
        raise NotFoundError(
            f"certification {certification_id} does not exist",
            code="certification_not_found",
        )
    return row


def _with_status(row: Row, as_of: date) -> Row:
    row["status"] = derived_status(row, as_of=as_of)
    return row


def grant_certification(
    db: Database,
    *,
    actor: str,
    member_id: int,
    code: str,
    issued_on: date,
    expires_on: date | None = None,
    issuer: str | None = None,
    reference: str | None = None,
    category: str | None = None,
    notes: str | None = None,
    renewed_from_id: int | None = None,
) -> Row:
    actor = require_actor(actor)
    if expires_on is not None and expires_on < issued_on:
        raise ValidationError(
            f"expiry {expires_on.isoformat()} is before issue {issued_on.isoformat()}",
            code="certification_expiry_before_issue",
        )
    clean_reference = optional_text(reference, field="reference", max_length=100)
    with db.transaction() as conn:
        member = member_row(conn, member_id)
        if not member["active"]:
            raise StateError(
                f"{member['name']} is not an active crew member",
                code="crew_member_inactive",
            )
        type_row = certification_type_by_code(conn, code)
        if type_row["status"] != "active":
            raise StateError(
                f"certification type {type_row['code']} is inactive; "
                "reactivate it before granting cards",
                code="certification_type_inactive",
            )
        if clean_reference is not None:
            duplicate = fetch_one(
                conn,
                "SELECT id FROM crew_certifications WHERE member_id = ?"
                " AND certification_type_id = ? AND reference = ?",
                (member_id, type_row["id"], clean_reference),
            )
            if duplicate is not None:
                raise ConflictError(
                    f"{member['name']} already holds {type_row['code']} "
                    f"reference {clean_reference}",
                    code="certification_reference_exists",
                )
        if expires_on is None:
            expires_on = expiry_for(issued_on, type_row["validity_months"])
        cursor = conn.execute(
            "INSERT INTO crew_certifications (member_id, certification_type_id,"
            " issued_on, expires_on, issuer, reference, category, renewed_from_id,"
            " notes, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                member_id,
                type_row["id"],
                issued_on.isoformat(),
                expires_on.isoformat() if expires_on else None,
                optional_text(issuer, field="issuer", max_length=100),
                clean_reference,
                optional_text(category, field="category", max_length=50),
                renewed_from_id,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        certification_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="certification.grant" if renewed_from_id is None else "certification.renew",
            entity_type="crew_certification",
            entity_id=certification_id,
            detail={
                "member_id": member_id,
                "member": member["name"],
                "code": type_row["code"],
                "issued_on": issued_on.isoformat(),
                "expires_on": expires_on.isoformat() if expires_on else None,
                "renewed_from_id": renewed_from_id,
            },
        )
        return _with_status(certification_row(conn, certification_id), date.today())


def renew_certification(
    db: Database,
    *,
    actor: str,
    certification_id: int,
    issued_on: date,
    expires_on: date | None = None,
    issuer: str | None = None,
    reference: str | None = None,
    category: str | None = None,
    notes: str | None = None,
) -> Row:
    """Renew a card: a new card for the same member and type, linked back.

    The old card is not edited -- it covered the dates it covered --
    and a revoked card cannot be renewed, only re-granted afresh.
    """
    actor = require_actor(actor)
    with db.read() as conn:
        old = certification_row(conn, certification_id)
    if old["revoked_on"] is not None:
        raise StateError(
            f"certification {certification_id} was revoked on {old['revoked_on']}; "
            "grant a new card instead of renewing",
            code="certification_revoked",
        )
    return grant_certification(
        db,
        actor=actor,
        member_id=int(old["member_id"]),
        code=str(old["type_code"]),
        issued_on=issued_on,
        expires_on=expires_on,
        issuer=issuer if issuer is not None else old["issuer"],
        reference=reference,
        category=category if category is not None else old["category"],
        notes=notes,
        renewed_from_id=certification_id,
    )


def revoke_certification(
    db: Database,
    *,
    actor: str,
    certification_id: int,
    revoked_on: date,
    reason: str,
) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="revoke reason")
    with db.transaction() as conn:
        row = certification_row(conn, certification_id)
        if row["revoked_on"] is not None:
            raise StateError(
                f"certification {certification_id} is already revoked",
                code="certification_revoked",
            )
        if revoked_on < date.fromisoformat(str(row["issued_on"])):
            raise ValidationError(
                f"revocation {revoked_on.isoformat()} is before issue {row['issued_on']}",
                code="certification_revoke_before_issue",
            )
        conn.execute(
            "UPDATE crew_certifications SET revoked_on = ?, revoke_reason = ? WHERE id = ?",
            (revoked_on.isoformat(), clean_reason, certification_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="certification.revoke",
            entity_type="crew_certification",
            entity_id=certification_id,
            detail={
                "member": row["member_name"],
                "code": row["type_code"],
                "revoked_on": revoked_on.isoformat(),
                "reason": clean_reason,
            },
        )
        return _with_status(certification_row(conn, certification_id), date.today())


def get_certification(db: Database, certification_id: int, *, as_of: date | None = None) -> Row:
    with db.read() as conn:
        return _with_status(certification_row(conn, certification_id), as_of or date.today())


def list_certifications(
    db: Database,
    *,
    member_id: int | None = None,
    crew_id: int | None = None,
    code: str | None = None,
    status: str | None = None,
    as_of: date | None = None,
) -> list[Row]:
    """Cards with derived status; ``status`` filters after derivation."""
    if status is not None and status not in (
        "valid",
        "expiring",
        "expired",
        "not_yet_valid",
        "revoked",
    ):
        raise ValidationError(
            f"status must be valid, expiring, expired, not_yet_valid or revoked: {status!r}",
            code="certification_status_invalid",
        )
    clean_code = None
    if code is not None:
        with db.read() as conn:
            clean_code = str(certification_type_by_code(conn, code)["code"])
    with db.read() as conn:
        if member_id is not None:
            member_row(conn, member_id)
        rows = fetch_all(
            conn,
            CERT_SELECT + " WHERE (? IS NULL OR c.member_id = ?)"
            " AND (? IS NULL OR m.crew_id = ?)"
            " AND (? IS NULL OR t.code = ?)"
            " ORDER BY m.name, t.code, c.issued_on",
            (member_id, member_id, crew_id, crew_id, clean_code, clean_code),
        )
    when = as_of or date.today()
    rows = [_with_status(row, when) for row in rows]
    if status is not None:
        rows = [row for row in rows if row["status"] == status]
    return rows
