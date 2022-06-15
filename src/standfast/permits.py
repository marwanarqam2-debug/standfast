"""Permits to work: issued, approved, expired, revoked.

A permit attaches to a hire, a site and/or a job -- at least one --
and says work of a kind (hot work, working at height, lifting...)
may proceed between its issue and expiry dates. The lifecycle is
``pending -> approved``, with ``cancelled`` and ``revoked`` as
terminal exits carrying a reason; ``expired`` is derived from the
expiry date, never stored, so a permit cannot be both approved and
quietly out of date.

A job flagged ``permit_required`` cannot start without an approved
permit covering its scheduled date that references the job itself or
its hire (see :func:`check_job_permit`). A site-only permit is a
record for the site file; it does not by itself authorise a job,
because it names no work. Jobs without the flag -- including every
job booked before migration 8 -- start exactly as before.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import optional_text, require_actor, require_choice, require_text

PERMIT_KINDS = (
    "working_at_height",
    "hot_work",
    "lifting",
    "electrical",
    "confined_space",
    "excavation",
    "other",
)
PERMIT_STATUSES = ("pending", "approved", "cancelled", "revoked", "expired")

PERMIT_SELECT = (
    "SELECT p.*, h.reference AS hire_reference, s.name AS site_name,"
    " j.reference AS job_reference FROM permits p"
    " LEFT JOIN hires h ON h.id = p.hire_id"
    " LEFT JOIN sites s ON s.id = p.site_id"
    " LEFT JOIN jobs j ON j.id = p.job_id"
)


def check_safety_context(
    conn: sqlite3.Connection,
    *,
    hire_id: int | None,
    site_id: int | None,
    job_id: int | None,
) -> Row | None:
    """Hire/site/job exist and agree with each other; returns the job."""
    job = None
    if job_id is not None:
        job = fetch_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
        if job is None:
            raise NotFoundError(f"job {job_id} does not exist", code="job_not_found")
        if hire_id is not None and job["hire_id"] != hire_id:
            raise ValidationError(
                f"job {job['reference']} is not on hire {hire_id}",
                code="safety_context_mismatch",
            )
        if site_id is not None and job["site_id"] != site_id:
            raise ValidationError(
                f"job {job['reference']} is not at site {site_id}",
                code="safety_context_mismatch",
            )
    hire = None
    if hire_id is not None:
        hire = fetch_one(conn, "SELECT * FROM hires WHERE id = ?", (hire_id,))
        if hire is None:
            raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
    if site_id is not None:
        site = fetch_one(conn, "SELECT * FROM sites WHERE id = ?", (site_id,))
        if site is None:
            raise NotFoundError(f"site {site_id} does not exist", code="site_not_found")
        if hire is not None and int(site["customer_id"]) != int(hire["customer_id"]):
            raise ValidationError(
                f"site {site_id} does not belong to hire {hire['reference']}'s customer",
                code="safety_context_mismatch",
            )
    return job


def derived_permit_status(row: Row, *, as_of: date) -> str:
    if (
        row["status"] == "approved"
        and row["expires_on"] is not None
        and str(row["expires_on"]) < as_of.isoformat()
    ):
        return "expired"
    return str(row["status"])


def _with_status(row: Row, as_of: date) -> Row:
    row["derived_status"] = derived_permit_status(row, as_of=as_of)
    return row


def permit_row(conn: sqlite3.Connection, permit_id: int) -> Row:
    row = fetch_one(conn, PERMIT_SELECT + " WHERE p.id = ?", (permit_id,))
    if row is None:
        raise NotFoundError(f"permit {permit_id} does not exist", code="permit_not_found")
    return row


def create_permit(
    db: Database,
    *,
    actor: str,
    kind: str,
    issued_on: date,
    expires_on: date | None = None,
    hire_id: int | None = None,
    site_id: int | None = None,
    job_id: int | None = None,
    external_reference: str | None = None,
    issued_by: str | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_kind = require_choice(kind, PERMIT_KINDS, field="permit kind")
    if hire_id is None and site_id is None and job_id is None:
        raise ValidationError(
            "a permit needs a hire, a site or a job (--hire-id, --site-id, --job-id)",
            code="permit_context_required",
        )
    if expires_on is not None and expires_on < issued_on:
        raise ValidationError(
            f"permit expiry {expires_on.isoformat()} is before issue {issued_on.isoformat()}",
            code="permit_expiry_before_issue",
        )
    with db.transaction() as conn:
        check_safety_context(conn, hire_id=hire_id, site_id=site_id, job_id=job_id)
        cursor = conn.execute(
            "INSERT INTO permits (reference, kind, hire_id, site_id, job_id,"
            " external_reference, issued_by, issued_on, expires_on, notes,"
            " created_by, created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_kind,
                hire_id,
                site_id,
                job_id,
                optional_text(external_reference, field="external reference", max_length=100),
                optional_text(issued_by, field="issued by", max_length=100),
                issued_on.isoformat(),
                expires_on.isoformat() if expires_on else None,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        permit_id = int(cursor.lastrowid or 0)
        reference = f"PERMIT-{permit_id:06d}"
        conn.execute("UPDATE permits SET reference = ? WHERE id = ?", (reference, permit_id))
        db.audit(
            conn,
            actor=actor,
            action="permit.create",
            entity_type="permit",
            entity_id=permit_id,
            detail={
                "reference": reference,
                "kind": clean_kind,
                "hire_id": hire_id,
                "site_id": site_id,
                "job_id": job_id,
                "issued_on": issued_on.isoformat(),
                "expires_on": expires_on.isoformat() if expires_on else None,
            },
        )
        return _with_status(permit_row(conn, permit_id), date.today())


def get_permit(db: Database, permit_id: int, *, as_of: date | None = None) -> Row:
    with db.read() as conn:
        return _with_status(permit_row(conn, permit_id), as_of or date.today())


def list_permits(
    db: Database,
    *,
    hire_id: int | None = None,
    site_id: int | None = None,
    job_id: int | None = None,
    kind: str | None = None,
    status: str | None = None,
    as_of: date | None = None,
) -> list[Row]:
    if kind is not None:
        kind = require_choice(kind, PERMIT_KINDS, field="permit kind")
    if status is not None:
        status = require_choice(status, PERMIT_STATUSES, field="permit status")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            PERMIT_SELECT + " WHERE (? IS NULL OR p.hire_id = ?)"
            " AND (? IS NULL OR p.site_id = ?)"
            " AND (? IS NULL OR p.job_id = ?)"
            " AND (? IS NULL OR p.kind = ?)"
            " ORDER BY p.issued_on, p.id",
            (hire_id, hire_id, site_id, site_id, job_id, job_id, kind, kind),
        )
    when = as_of or date.today()
    rows = [_with_status(row, when) for row in rows]
    if status is not None:
        rows = [row for row in rows if row["derived_status"] == status]
    return rows


def approve_permit(
    db: Database, *, actor: str, permit_id: int, approved_on: date | None = None
) -> Row:
    actor = require_actor(actor)
    when = approved_on or date.today()
    with db.transaction() as conn:
        row = permit_row(conn, permit_id)
        if row["status"] != "pending":
            raise StateError(
                f"permit {row['reference']} is {row['status']}; only pending "
                "permits can be approved",
                code="permit_transition_invalid",
            )
        if when < date.fromisoformat(str(row["issued_on"])):
            raise ValidationError(
                f"approval {when.isoformat()} is before issue {row['issued_on']}",
                code="permit_approval_before_issue",
            )
        if row["expires_on"] is not None and when > date.fromisoformat(str(row["expires_on"])):
            raise StateError(
                f"permit {row['reference']} expired on {row['expires_on']}; "
                "approving it now would authorise nothing",
                code="permit_expired",
            )
        conn.execute(
            "UPDATE permits SET status = 'approved', approved_by = ?, approved_on = ? WHERE id = ?",
            (actor, when.isoformat(), permit_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="permit.approve",
            entity_type="permit",
            entity_id=permit_id,
            detail={"reference": row["reference"], "approved_on": when.isoformat()},
        )
        return _with_status(permit_row(conn, permit_id), date.today())


def _close_permit(db: Database, *, actor: str, permit_id: int, status: str, reason: str) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="reason")
    with db.transaction() as conn:
        row = permit_row(conn, permit_id)
        allowed = ("pending",) if status == "cancelled" else ("pending", "approved")
        if row["status"] not in allowed:
            raise StateError(
                f"permit {row['reference']} is {row['status']} and cannot become {status}",
                code="permit_transition_invalid",
            )
        conn.execute(
            "UPDATE permits SET status = ?, cancel_reason = ? WHERE id = ?",
            (status, clean_reason, permit_id),
        )
        db.audit(
            conn,
            actor=actor,
            action=f"permit.{status}",
            entity_type="permit",
            entity_id=permit_id,
            detail={"reference": row["reference"], "reason": clean_reason},
        )
        return _with_status(permit_row(conn, permit_id), date.today())


def cancel_permit(db: Database, *, actor: str, permit_id: int, reason: str) -> Row:
    """Cancel a permit that was never approved."""
    return _close_permit(db, actor=actor, permit_id=permit_id, status="cancelled", reason=reason)


def revoke_permit(db: Database, *, actor: str, permit_id: int, reason: str) -> Row:
    """Revoke a pending or approved permit, e.g. conditions changed."""
    return _close_permit(db, actor=actor, permit_id=permit_id, status="revoked", reason=reason)


def permit_expiry_report(
    db: Database, *, as_of: date | None = None, within_days: int = 30
) -> list[Row]:
    """Approved permits expired or expiring within the window."""
    if within_days < 0:
        raise ValidationError("within days must not be negative", code="int_negative")
    when = as_of or date.today()
    horizon = when + timedelta(days=within_days)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            PERMIT_SELECT + " WHERE p.status = 'approved' AND p.expires_on IS NOT NULL"
            " AND p.expires_on <= ? ORDER BY p.expires_on, p.id",
            (horizon.isoformat(),),
        )
    for row in rows:
        expires = date.fromisoformat(str(row["expires_on"]))
        row["days_remaining"] = (expires - when).days
        row["derived_status"] = "expired" if expires < when else "expiring"
    return rows


def check_job_permit(conn: sqlite3.Connection, job: Row) -> None:
    """Refuse starting a permit-required job without cover on its date.

    Cover is an approved permit referencing the job or its hire,
    issued on or before the scheduled date and expiring on or after
    it (or open-ended). The refusal names what was found instead, so
    the fix -- approve it, renew it, attach it -- is obvious.
    """
    if not job["permit_required"]:
        return
    on_date = str(job["scheduled_date"])
    candidates = fetch_all(
        conn,
        "SELECT * FROM permits WHERE job_id = ? OR (? IS NOT NULL AND hire_id = ?) ORDER BY id",
        (job["id"], job["hire_id"], job["hire_id"]),
    )
    for permit in candidates:
        if (
            permit["status"] == "approved"
            and str(permit["issued_on"]) <= on_date
            and (permit["expires_on"] is None or str(permit["expires_on"]) >= on_date)
        ):
            return
    if not candidates:
        detail = "no permit references the job or its hire"
    else:
        detail = "; ".join(
            f"{permit['reference']} is "
            + (
                "expired"
                if permit["status"] == "approved"
                and permit["expires_on"] is not None
                and str(permit["expires_on"]) < on_date
                else str(permit["status"])
            )
            for permit in candidates
        )
    raise StateError(
        f"job {job['reference']} requires an approved permit covering {on_date}: {detail}",
        code="job_permit_required",
    )
