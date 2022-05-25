"""Crew eligibility: may this crew do this job kind on this date?

Eligibility is answered from the configured requirements (see
:mod:`standfast.certification_types`): for each active member, every
requirement matching the job kind and the member's role must be met
by a card covering the date -- issued on or before it, expiring on
or after it (or never), and not revoked on or before it. A card
revoked *after* the date still covered that date, so historical
answers stay true.

With no requirements configured every crew is eligible: enforcement
is opt-in by configuring the matrix, exactly as a reorder point of
zero means "not configured". Jobs already in the diary are never
re-checked retrospectively; the check runs when a job is scheduled
or rescheduled (see :mod:`standfast.jobs`), so existing bookings are
grandfathered and only new or moved work must comply.

Gaps are named, never just counted: each gap says who, which card,
and why -- ``missing``, ``expired`` (with the date it ran out),
``not_yet_valid`` or ``revoked``.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError, NotFoundError
from standfast.jobs import JOB_KINDS
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_choice


def _requirements_for(conn: sqlite3.Connection, job_kind: str) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT r.role, t.id AS type_id, t.code AS type_code, t.name AS type_name"
        " FROM certification_requirements r"
        " JOIN certification_types t ON t.id = r.certification_type_id"
        " WHERE r.job_kind IS NULL OR r.job_kind = ?"
        " ORDER BY t.code, r.role",
        (job_kind,),
    )


def _gap_reason(cards: list[Row], on_date: date) -> Row:
    """Why no card in ``cards`` covers ``on_date`` (none of them do)."""
    if not cards:
        return {"reason": "missing", "expires_on": None, "issued_on": None}
    covering_but_revoked = [
        card
        for card in cards
        if card["revoked_on"] is not None
        and date.fromisoformat(str(card["revoked_on"])) <= on_date
        and date.fromisoformat(str(card["issued_on"])) <= on_date
        and (card["expires_on"] is None or str(card["expires_on"]) >= on_date.isoformat())
    ]
    if covering_but_revoked:
        latest = max(covering_but_revoked, key=lambda card: str(card["revoked_on"]))
        return {
            "reason": "revoked",
            "expires_on": latest["expires_on"],
            "issued_on": latest["issued_on"],
        }
    future = [card for card in cards if str(card["issued_on"]) > on_date.isoformat()]
    expired = [
        card
        for card in cards
        if card["expires_on"] is not None and str(card["expires_on"]) < on_date.isoformat()
    ]
    if expired and (not future or len(expired) == len(cards)):
        latest = max(expired, key=lambda card: str(card["expires_on"]))
        return {
            "reason": "expired",
            "expires_on": latest["expires_on"],
            "issued_on": latest["issued_on"],
        }
    earliest = min(future, key=lambda card: str(card["issued_on"]))
    return {
        "reason": "not_yet_valid",
        "expires_on": earliest["expires_on"],
        "issued_on": earliest["issued_on"],
    }


def crew_eligibility_on(
    conn: sqlite3.Connection, crew_id: int, job_kind: str, on_date: date
) -> Row:
    """Eligibility inside an existing transaction (the diary check)."""
    crew = fetch_one(conn, "SELECT * FROM crews WHERE id = ?", (crew_id,))
    if crew is None:
        raise NotFoundError(f"crew {crew_id} does not exist", code="crew_not_found")
    requirements = _requirements_for(conn, job_kind)
    members = fetch_all(
        conn,
        "SELECT id, name, role FROM crew_members WHERE crew_id = ? AND active = 1 ORDER BY name",
        (crew_id,),
    )
    member_rows: list[Row] = []
    all_gaps: list[Row] = []
    for member in members:
        needed: dict[int, Row] = {}
        for requirement in requirements:
            if requirement["role"] is None or requirement["role"] == member["role"]:
                needed[int(requirement["type_id"])] = requirement
        gaps: list[Row] = []
        for type_id, requirement in sorted(
            needed.items(), key=lambda item: str(item[1]["type_code"])
        ):
            cards = fetch_all(
                conn,
                "SELECT issued_on, expires_on, revoked_on FROM crew_certifications"
                " WHERE member_id = ? AND certification_type_id = ?",
                (member["id"], type_id),
            )
            covers = any(
                str(card["issued_on"]) <= on_date.isoformat()
                and (card["expires_on"] is None or str(card["expires_on"]) >= on_date.isoformat())
                and (card["revoked_on"] is None or str(card["revoked_on"]) > on_date.isoformat())
                for card in cards
            )
            if covers:
                continue
            gap: Row = {
                "member_id": member["id"],
                "member_name": member["name"],
                "role": member["role"],
                "type_code": requirement["type_code"],
                "type_name": requirement["type_name"],
                **_gap_reason(cards, on_date),
            }
            gaps.append(gap)
            all_gaps.append(gap)
        member_rows.append(
            {
                "member_id": member["id"],
                "member_name": member["name"],
                "role": member["role"],
                "eligible": not gaps,
                "gaps": gaps,
            }
        )
    return {
        "crew_id": crew_id,
        "crew_name": crew["name"],
        "job_kind": job_kind,
        "on_date": on_date.isoformat(),
        "requirements_configured": bool(requirements),
        "eligible": not all_gaps,
        "members": member_rows,
        "gaps": all_gaps,
    }


def crew_eligibility(db: Database, *, crew_id: int, job_kind: str, on_date: date) -> Row:
    clean_kind = require_choice(job_kind, JOB_KINDS, field="job kind")
    with db.read() as conn:
        return crew_eligibility_on(conn, crew_id, clean_kind, on_date)


def check_crew_eligibility(
    conn: sqlite3.Connection, crew_id: int, job_kind: str, on_date: date
) -> None:
    """Refuse, naming every gap, if the crew may not do this job then."""
    result = crew_eligibility_on(conn, crew_id, job_kind, on_date)
    if result["eligible"]:
        return
    named = "; ".join(
        f"{gap['member_name']} ({gap['role']}) lacks {gap['type_code']}"
        + (
            f" (expired {gap['expires_on']})"
            if gap["reason"] == "expired"
            else f" ({gap['reason'].replace('_', ' ')})"
        )
        for gap in result["gaps"]
    )
    raise ConflictError(
        f"crew {result['crew_name']!r} is not eligible for a {job_kind} job "
        f"on {on_date.isoformat()}: {named}",
        code="crew_not_eligible",
    )
