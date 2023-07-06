"""Site operations: inductions, access items, toolbox talks, diary.

An induction is a named person cleared for a named site until a
date; job scheduling can ask whether every crew member is inducted
for the job's site on the job date, and the answer names the gaps.
Access items (keys, fobs, passes) are tracked out and back so a
lost key is a record, not a rumour.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_date_range,
    require_text,
)


def _require_site(conn: sqlite3.Connection, site_id: int) -> Row:
    site = fetch_one(conn, "SELECT * FROM sites WHERE id = ?", (site_id,))
    if site is None:
        raise NotFoundError(f"site {site_id} does not exist", code="site_not_found")
    return site


def _require_member(conn: sqlite3.Connection, member_id: int) -> Row:
    member = fetch_one(conn, "SELECT * FROM crew_members WHERE id = ?", (member_id,))
    if member is None:
        raise NotFoundError(f"crew member {member_id} does not exist", code="member_not_found")
    return member


def _induction_state(row: Row, as_of: date) -> str:
    if row["revoked_on"]:
        return "revoked"
    if as_of.isoformat() < str(row["inducted_on"]):
        return "not_yet_valid"
    if as_of.isoformat() > str(row["expires_on"]):
        return "expired"
    return "valid"


def record_induction(
    db: Database,
    *,
    actor: str,
    site_id: int,
    member_id: int,
    inducted_on: date,
    expires_on: date,
    inducted_by: str,
    reference: str | None = None,
) -> Row:
    actor = require_actor(actor)
    require_date_range(
        inducted_on, expires_on, start_field="inducted date", end_field="expiry date"
    )
    clean_by = require_text(inducted_by, field="inducted by")
    with db.transaction() as conn:
        _require_site(conn, site_id)
        member = _require_member(conn, member_id)
        if not member["active"]:
            raise StateError(f"{member['name']} is inactive", code="member_inactive")
        overlap = fetch_one(
            conn,
            "SELECT id FROM site_inductions WHERE site_id = ? AND member_id = ?"
            " AND revoked_on IS NULL AND inducted_on <= ? AND expires_on >= ?",
            (site_id, member_id, expires_on.isoformat(), inducted_on.isoformat()),
        )
        if overlap is not None:
            raise ConflictError(
                f"{member['name']} already has an induction covering that period"
                f" (#{overlap['id']})",
                code="induction_overlap",
            )
        cursor = conn.execute(
            "INSERT INTO site_inductions (site_id, member_id, inducted_on,"
            " expires_on, inducted_by, reference, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                site_id,
                member_id,
                inducted_on.isoformat(),
                expires_on.isoformat(),
                clean_by,
                optional_text(reference, field="reference", max_length=100),
                actor,
                db.now_iso(),
            ),
        )
        induction_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="site.induction.record",
            entity_type="site_induction",
            entity_id=induction_id,
            detail={"site_id": site_id, "member_id": member_id},
        )
    return get_induction(db, induction_id, as_of=inducted_on)


def get_induction(db: Database, induction_id: int, *, as_of: date | None = None) -> Row:
    effective = as_of or date.today()
    with db.read() as conn:
        row = fetch_one(
            conn,
            "SELECT i.*, s.name AS site_name, m.name AS member_name"
            " FROM site_inductions i JOIN sites s ON s.id = i.site_id"
            " JOIN crew_members m ON m.id = i.member_id WHERE i.id = ?",
            (induction_id,),
        )
    if row is None:
        raise NotFoundError(f"induction {induction_id} does not exist", code="induction_not_found")
    row["state"] = _induction_state(row, effective)
    row["as_of"] = effective.isoformat()
    return row


def list_inductions(
    db: Database,
    *,
    site_id: int | None = None,
    member_id: int | None = None,
    as_of: date | None = None,
) -> list[Row]:
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT i.*, s.name AS site_name, m.name AS member_name"
            " FROM site_inductions i JOIN sites s ON s.id = i.site_id"
            " JOIN crew_members m ON m.id = i.member_id"
            " WHERE (? IS NULL OR i.site_id = ?) AND (? IS NULL OR i.member_id = ?)"
            " ORDER BY s.name, m.name, i.expires_on",
            (site_id, site_id, member_id, member_id),
        )
    for row in rows:
        row["state"] = _induction_state(row, effective)
    return rows


def revoke_induction(
    db: Database, *, actor: str, induction_id: int, revoked_on: date, reason: str
) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="revoke reason")
    with db.transaction() as conn:
        row = fetch_one(conn, "SELECT * FROM site_inductions WHERE id = ?", (induction_id,))
        if row is None:
            raise NotFoundError(
                f"induction {induction_id} does not exist", code="induction_not_found"
            )
        if row["revoked_on"]:
            raise StateError("induction is already revoked", code="induction_revoked")
        if revoked_on.isoformat() < str(row["inducted_on"]):
            raise ValidationError(
                "revocation cannot predate the induction", code="induction_revoke_date"
            )
        conn.execute(
            "UPDATE site_inductions SET revoked_on = ?, revoke_reason = ? WHERE id = ?",
            (revoked_on.isoformat(), clean_reason, induction_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="site.induction.revoke",
            entity_type="site_induction",
            entity_id=induction_id,
            detail={"reason": clean_reason},
        )
    return get_induction(db, induction_id, as_of=revoked_on)


def induction_gaps(
    db: Database, *, site_id: int, member_ids: list[int], on_date: date
) -> list[Row]:
    """Members without a valid induction for the site on the date."""
    gaps: list[Row] = []
    with db.read() as conn:
        site = _require_site(conn, site_id)
        for member_id in member_ids:
            member = _require_member(conn, member_id)
            valid = fetch_one(
                conn,
                "SELECT id FROM site_inductions WHERE site_id = ? AND member_id = ?"
                " AND revoked_on IS NULL AND inducted_on <= ? AND expires_on >= ?",
                (site_id, member_id, on_date.isoformat(), on_date.isoformat()),
            )
            if valid is None:
                latest = fetch_one(
                    conn,
                    "SELECT MAX(expires_on) AS expires FROM site_inductions"
                    " WHERE site_id = ? AND member_id = ? AND revoked_on IS NULL",
                    (site_id, member_id),
                )
                gaps.append(
                    {
                        "member_id": member_id,
                        "member_name": member["name"],
                        "site_id": site_id,
                        "site_name": site["name"],
                        "on_date": on_date.isoformat(),
                        "latest_expiry": latest["expires"] if latest else None,
                        "reason": (
                            "induction expired"
                            if latest and latest["expires"]
                            else "never inducted for this site"
                        ),
                    }
                )
    return gaps


def check_crew_inducted(db: Database, *, site_id: int, crew_id: int, on_date: date) -> Row:
    """Is every active member of the crew inducted for the site?"""
    with db.read() as conn:
        members = fetch_all(
            conn,
            "SELECT id FROM crew_members WHERE crew_id = ? AND active = 1 ORDER BY name",
            (crew_id,),
        )
    gaps = induction_gaps(
        db, site_id=site_id, member_ids=[int(m["id"]) for m in members], on_date=on_date
    )
    return {
        "site_id": site_id,
        "crew_id": crew_id,
        "on_date": on_date.isoformat(),
        "crew_size": len(members),
        "inducted": not gaps,
        "gaps": gaps,
    }


def induction_expiry_report(db: Database, *, as_of: date, within_days: int = 30) -> list[Row]:
    if within_days < 0:
        raise ValidationError("within days cannot be negative", code="within_days_invalid")
    rows = list_inductions(db, as_of=as_of)
    horizon = date.fromordinal(as_of.toordinal() + within_days)
    return [
        row
        for row in rows
        if row["state"] == "valid" and str(row["expires_on"]) <= horizon.isoformat()
    ]


def check_job_induction(
    conn: sqlite3.Connection,
    *,
    site_id: int | None,
    crew_id: int | None,
    on_date: date,
) -> None:
    """Opt-in scheduling gate: refuse uninducted crew when enabled.

    Off by default (``sites.require_inductions`` = 0) so existing
    diaries are grandfathered exactly as certification requirements
    are; switching it on makes new and moved work comply, naming
    every member without a valid induction for the site that day.
    """
    if site_id is None or crew_id is None:
        return
    setting = fetch_one(conn, "SELECT value FROM settings WHERE key = 'sites.require_inductions'")
    if setting is None or str(setting["value"]) != "1":
        return
    members = fetch_all(
        conn,
        "SELECT m.id, m.name FROM crew_members m WHERE m.crew_id = ?"
        " AND m.active = 1 AND NOT EXISTS ("
        "  SELECT 1 FROM site_inductions i WHERE i.site_id = ?"
        "  AND i.member_id = m.id AND i.revoked_on IS NULL"
        "  AND i.inducted_on <= ? AND i.expires_on >= ?)"
        " ORDER BY m.name",
        (crew_id, site_id, on_date.isoformat(), on_date.isoformat()),
    )
    if members:
        names = ", ".join(str(m["name"]) for m in members)
        raise ConflictError(
            f"crew members without a valid induction for site {site_id}"
            f" on {on_date.isoformat()}: {names}",
            code="induction_required",
        )


def renew_induction(
    db: Database,
    *,
    actor: str,
    induction_id: int,
    expires_on: date,
    inducted_by: str,
) -> Row:
    """Renew an induction from the day after it expires.

    Renewing early never shortens cover: the new period starts the
    day after the current expiry (or today, if it already lapsed),
    so there is no gap and no overlap for the overlap rule to refuse.
    """
    actor = require_actor(actor)
    current = get_induction(db, induction_id)
    if current["revoked_on"]:
        raise StateError("a revoked induction cannot be renewed", code="induction_revoked")
    start = max(
        date.fromisoformat(str(current["expires_on"])) + timedelta(days=1),
        date.today(),
    )
    if expires_on < start:
        raise ValidationError(
            f"renewal expiry {expires_on.isoformat()} is before the new"
            f" period starts {start.isoformat()}",
            code="induction_renewal_date",
        )
    return record_induction(
        db,
        actor=actor,
        site_id=int(current["site_id"]),
        member_id=int(current["member_id"]),
        inducted_on=start,
        expires_on=expires_on,
        inducted_by=inducted_by,
    )
